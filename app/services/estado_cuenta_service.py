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

    @staticmethod
    def calendario_por_numero_control(numero_control):
        numero_control = str(numero_control or "").strip()
        if not numero_control:
            raise OnlineError("Indica el número de control del alumno.", 400)

        con = get_connection()
        cur = con.cursor()
        try:
            cur.execute("""
                SELECT a.idAlumno, a.nombre, a.apPaterno, a.apMaterno, a.numeroControl, a.statusAlumno, a.idGrupo,
                       a.modalidad_estudio, a.trimestre_inicio_online, a.semana_inicio_online,
                       nei.numero AS numeroNivelIngreso
                FROM tb_alumnos a
                LEFT JOIN tb_niveles_academicos nei ON nei.id = a.id_nivel_ingreso
                WHERE a.numeroControl = %s
                LIMIT 2
            """, (numero_control,))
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
                    "numeroControl": al["numeroControl"],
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
