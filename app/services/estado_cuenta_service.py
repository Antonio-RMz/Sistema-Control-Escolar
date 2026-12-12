"""
Estado de cuenta de alumnos BGNE: cuánto debería llevar pagado un alumno al día de hoy según el calendario
de su grupo (6 trimestres de 13 clases y un examen por trimestre).

Lo pagado ("tiene") no está en esta base de datos: sale del estado de cuenta .QRP que exporta caja y lo
compara Laravel. Aquí solo se calcula el calendario y lo debido.
"""
import datetime

from app.config.conexion import get_connection
from app.services.online_service import (
    SEMANAS_TRIMESTRE, TOTAL_SEMANAS, OnlineError, _Contexto, _iso, clase_fin_trimestre, clase_inicio_trimestre,
    hoy, inicio_semana, semana_calendario,
)

TRIMESTRES = TOTAL_SEMANAS // SEMANAS_TRIMESTRE  # 6
COSTO_EXAMEN = 240


def _trimestre_inicio(al):
    """Trimestre en que empezó a pagar: el de su alta online, el de su nivel de ingreso o el 1."""
    if al.get("semana_inicio_online"):
        return max(1, min(TRIMESTRES, (int(al["semana_inicio_online"]) - 1) // SEMANAS_TRIMESTRE + 1))
    for campo in ("trimestre_inicio_online", "numeroNivelIngreso"):
        try:
            t = int(al.get(campo) or 0)
        except (TypeError, ValueError):
            t = 0
        if 1 <= t <= TRIMESTRES:
            return t
    return 1


def calcular_calendario(grupo, t_ini, f=None):
    """
    Trimestres del grupo y lo que el alumno debería tener pagado el día `f`:
      - clases: una por semana cuyo día de clase ya llegó, incluida la de hoy (en presencial se paga
        el mismo día de la clase), contando desde el inicio de su primer trimestre;
      - exámenes: uno por cada trimestre ya terminado (después de su última clase).
    """
    f = f or hoy()
    off = 1 if grupo["dia_clase"] == "DOMINGO" else 0
    semana_ini = (t_ini - 1) * SEMANAS_TRIMESTRE + 1

    g_hoy = semana_calendario(grupo, f)
    g_due = g_hoy if f >= inicio_semana(grupo, g_hoy) + datetime.timedelta(days=off) else g_hoy - 1
    clases_debidas = max(0, min(TOTAL_SEMANAS, g_due) - semana_ini + 1)

    trimestres, examenes_debidos = [], 0
    for t in range(1, TRIMESTRES + 1):
        ini, fin = clase_inicio_trimestre(grupo, t), clase_fin_trimestre(grupo, t)
        aplica = t >= t_ini
        terminado = f > fin
        if aplica and terminado:
            examenes_debidos += 1
        trimestres.append({
            "trimestre": t,
            "inicio": _iso(ini),
            "fin": _iso(fin),
            "clases": SEMANAS_TRIMESTRE,
            "examen": COSTO_EXAMEN,
            "aplica": aplica,
            "estado": "TERMINADO" if terminado else ("EN_CURSO" if f >= ini else "POR_INICIAR"),
        })

    aplican = TRIMESTRES - t_ini + 1
    return {
        "trimestre_inicio": t_ini,
        "trimestres": trimestres,
        "total": {"clases": aplican * SEMANAS_TRIMESTRE, "examenes": aplican, "importe_examenes": aplican * COSTO_EXAMEN},
        "deberia_tener": {"clases": clases_debidas, "examenes": examenes_debidos,
                          "importe_examenes": examenes_debidos * COSTO_EXAMEN},
        "fecha_corte": _iso(f),
        "costo_examen": COSTO_EXAMEN,
    }


class EstadoCuentaService:

    _SELECT_ALUMNO = """
        SELECT a.idAlumno, a.nombre, a.apPaterno, a.apMaterno, a.numeroControl, a.statusAlumno, a.idGrupo,
               a.modalidad_estudio, a.trimestre_inicio_online, a.semana_inicio_online,
               nei.numero AS numeroNivelIngreso
        FROM tb_alumnos a
        LEFT JOIN tb_niveles_academicos nei ON nei.id = a.id_nivel_ingreso
    """

    @staticmethod
    def calendario(id_alumno=None, numero_control=None):
        """Calendario del alumno por idAlumno (el que eligen en el buscador) o por número de control
        (el que trae el reporte .QRP). Muchos alumnos no tienen número de control capturado, por eso
        el buscador usa el id."""
        id_alumno = str(id_alumno or "").strip()
        numero_control = str(numero_control or "").strip()
        if id_alumno and not id_alumno.isdigit():
            raise OnlineError("El alumno indicado no es válido.", 400)
        if not id_alumno and not numero_control:
            raise OnlineError("Indica el alumno o su número de control.", 400)

        con = get_connection()
        cur = con.cursor()
        try:
            if id_alumno:
                cur.execute(EstadoCuentaService._SELECT_ALUMNO + " WHERE a.idAlumno = %s", (int(id_alumno),))
                al = cur.fetchone()
                if not al:
                    raise OnlineError("No se encontró al alumno elegido.", 404)
            else:
                cur.execute(EstadoCuentaService._SELECT_ALUMNO + " WHERE a.numeroControl = %s LIMIT 2", (numero_control,))
                filas = cur.fetchall()
                if not filas:
                    raise OnlineError(f"No hay ningún alumno con el número de control {numero_control}.", 404)
                if len(filas) > 1:
                    raise OnlineError(f"Hay más de un alumno con el número de control {numero_control}; corrígelo en Alumnos.", 409)
                al = filas[0]

            grupo = _Contexto(cur).grupo(al.get("idGrupo"))
            if not grupo:
                raise OnlineError("El alumno no tiene grupo asignado.", 422)
            if not grupo["es_bgne"]:
                raise OnlineError(f"El grupo {grupo['clave']} no es BGNE: el estado de cuenta por trimestres solo aplica a BGNE.", 422)
            if not grupo["fecha_inicio"]:
                raise OnlineError(f"El grupo {grupo['clave']} no tiene fecha de inicio.", 422)

            nombre = " ".join(p for p in (al.get("nombre"), al.get("apPaterno"), al.get("apMaterno")) if p)
            return {
                "success": True,
                "alumno": {
                    "idAlumno": al["idAlumno"],
                    "nombre": nombre,
                    "numeroControl": al.get("numeroControl") or "",
                    "statusAlumno": al.get("statusAlumno"),
                    "modalidad": al.get("modalidad_estudio"),
                    "grupo": grupo["clave"],
                    "dia_clase": grupo["dia_clase"],
                },
                "calendario": calcular_calendario(grupo, _trimestre_inicio(al)),
            }, 200
        finally:
            cur.close()
            con.close()
