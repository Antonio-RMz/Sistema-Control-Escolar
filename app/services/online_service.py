"""
Modalidad online BGNE: 78 semanas (6 trimestres x 13), calendario del GRUPO del alumno, cola FIFO de pagos.

Reglas:
  - Solo aplica a grupos BGNE (id_centroTrabajo = 3). Un grupo puede ser mixto: el alumno se queda en su grupo y
    lo que cambia es tb_alumnos.modalidad_estudio (PRESENCIAL / ONLINE).
  - Fuente única de fechas: tb_grupos.fechaInicio. El trimestre N inicia en fechaInicio + 13 * (N - 1) semanas
    (misma regla que PeriodoAcademicoService). Las semanas del calendario inician en sábado: para grupos de domingo
    la semana empieza el sábado anterior a la clase.
  - El alumno entra a online en el inicio de un trimestre (semana_inicio_online = (T - 1) * 13 + 1). Solo se permite
    cuando el trimestre en curso del grupo ya concluyó (después de su última clase) o durante la primera semana
    del trimestre que inicia.
  - Cada semana pagada se asigna a la semana pendiente más antigua (FIFO); las pagadas son consecutivas desde
    semana_inicio_online. Se habilita en cuanto su fecha de inicio llegó; si se pagó por adelantado queda EN_ESPERA
    y la habilita el proceso de los sábados 07:00.
  - Fecha límite de entrega: 6 días naturales desde el desbloqueo, 23:59:59 (desde la fecha de pago o, si se pagó
    por adelantado, desde el día de cobro del alumno en esa semana: sábado → viernes, domingo → sábado).
  - Semáforo (sin bajas ni suspensiones automáticas): semanas cuyo día de cobro ya pasó menos semanas pagadas.
    0 verde, 1 amarillo (baja), 2 naranja (preventiva), 3 o más rojo (máxima).
"""
import datetime
import json
import os
from concurrent.futures import ThreadPoolExecutor

from app.config.conexion import get_connection
from app.services import materias_combinadas
from app.services.alumnos_service import get_mexico_now
from app.services.moodle_service import MoodleService, nombre_grupo_unidad

CCT_BGNE = 3
SEMANAS_TRIMESTRE = 13
TOTAL_SEMANAS = 78
DIAS_COBRO = ("SABADO", "DOMINGO")
METODOS_PAGO = ("EFECTIVO", "TRANSFERENCIA", "DEPOSITO", "TARJETA")
SEMAFORO = [
    (0, "VERDE", "Al corriente"),
    (1, "AMARILLO", "Alerta baja"),
    (2, "NARANJA", "Alerta preventiva"),
    (3, "ROJO", "Alerta máxima"),
]


class OnlineError(Exception):
    def __init__(self, mensaje, status=400):
        super().__init__(mensaje)
        self.status = status


# ---------------------------------------------------------------------------- utilidades

def hoy():
    return get_mexico_now().date()


def ahora():
    return get_mexico_now().replace(tzinfo=None, microsecond=0)


def _fecha(v):
    if v is None or v == "":
        return None
    if isinstance(v, datetime.datetime):
        return v.date()
    if isinstance(v, datetime.date):
        return v
    try:
        return datetime.date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _iso(v):
    return v.isoformat(sep=" ") if isinstance(v, datetime.datetime) else (v.isoformat() if isinstance(v, datetime.date) else v)


def dia_cobro(al):
    d = str(al.get("dia_pago") or "SABADO").upper()
    return d if d in DIAS_COBRO else "SABADO"


def offset_cobro(al):
    """Días desde el sábado de inicio de semana hasta el día de cobro del alumno."""
    return 1 if dia_cobro(al) == "DOMINGO" else 0


def semana_inicio_alumno(al):
    s = al.get("semana_inicio_online")
    if s:
        return int(s)
    t = max(1, min(6, int(al.get("trimestre_inicio_online") or 1)))
    return (t - 1) * SEMANAS_TRIMESTRE + 1


def semaforo(atraso):
    nivel = min(3, max(0, int(atraso)))
    _, color, texto = SEMAFORO[nivel]
    return {"nivel": nivel, "color": color, "texto": texto}


# ---------------------------------------------------------------------------- plan de bloques

def plan_base_id(cur):
    cur.execute("SELECT id FROM tb_online_planes WHERE activo = 1 ORDER BY id LIMIT 1")
    r = cur.fetchone()
    return r["id"] if r else None


def cargar_plan(cur, id_plan):
    cur.execute("SELECT * FROM tb_online_planes WHERE id = %s", (id_plan,))
    plan = cur.fetchone()
    if not plan:
        raise OnlineError("El plan de bloques online no existe.", 404)
    cur.execute("SELECT * FROM tb_online_plan_bloques WHERE id_plan = %s ORDER BY trimestre, bloque", (id_plan,))
    bloques = cur.fetchall()
    ids = [b["id"] for b in bloques] or [0]
    cur.execute(f"SELECT * FROM tb_online_bloque_cursos WHERE id_plan_bloque IN ({','.join(['%s'] * len(ids))}) ORDER BY id_plan_bloque, orden", ids)
    cursos = cur.fetchall()
    ids_c = [c["id"] for c in cursos] or [0]
    cur.execute(f"""
        SELECT cm.id_bloque_curso, m.id, m.nombreMateria
        FROM tb_online_curso_materias cm JOIN tb_materias m ON m.id = cm.id_materia
        WHERE cm.id_bloque_curso IN ({','.join(['%s'] * len(ids_c))}) ORDER BY m.id
    """, ids_c)
    materias = cur.fetchall()
    for c in cursos:
        c["materias"] = []
        for m in materias:
            if m["id_bloque_curso"] != c["id"]:
                continue
            nombre = (m["nombreMateria"] or "").strip()
            # Clase combinada del horario (GEOGRAFIA/INTRO. A CIENCIAS S.): en el curso solo cuenta como GEOGRAFIA,
            # porque INTRODUCCION C. SOCIALES I ya viene como su propia materia. El nombre guardado se corrige al mostrarlo.
            propio = materias_combinadas.nombre_propio(nombre)
            if propio:
                c["nombre"] = (c["nombre"] or "").replace(nombre, propio)
                nombre = propio
            c["materias"].append({"id": m["id"], "nombre": nombre})
    for b in bloques:
        b["cursos"] = [c for c in cursos if c["id_plan_bloque"] == b["id"]]
    plan["bloques"] = bloques
    plan["errores"] = validar_bloques(bloques)
    plan["mapa"] = mapa_semanas(bloques) if not plan["errores"] else None
    return plan


def validar_bloques(bloques):
    errores = []
    for t in range(1, 7):
        del_t = [b for b in bloques if int(b["trimestre"]) == t]
        if len(del_t) != 3:
            errores.append(f"El trimestre {t} debe tener 3 bloques (tiene {len(del_t)}).")
            continue
        suma = sum(int(b["semanas"]) for b in del_t)
        if suma != SEMANAS_TRIMESTRE:
            errores.append(f"Los bloques del trimestre {t} suman {suma} semanas; deben sumar {SEMANAS_TRIMESTRE}.")
    return errores


def mapa_semanas(bloques, orden=None):
    """
    Lista de 78 posiciones: semana global → trimestre, bloque y semana dentro del bloque.
    Cada semana es una unidad de los cursos del bloque: `semana_bloque` = unidad, `unidades` = total del bloque.
    `orden` ({trimestre: [bloques]}) cambia el orden de los bloques dentro de un trimestre (orden especial del alumno).
    """
    mapa = []
    for b in sorted(bloques, key=lambda x: clave_bloque(x, orden)):
        cursos = [c["nombre"] for c in sorted(b.get("cursos") or [], key=lambda c: int(c["orden"]))]
        for s in range(1, int(b["semanas"]) + 1):
            mapa.append({"semana": len(mapa) + 1, "trimestre": int(b["trimestre"]), "bloque": int(b["bloque"]),
                         "semana_bloque": s, "unidades": int(b["semanas"]), "cursos": cursos, "id_plan_bloque": b["id"]})
    return mapa


def clave_bloque(b, orden=None):
    """Llave para ordenar los bloques: (trimestre, lugar del bloque en ese trimestre)."""
    t, n = int(b["trimestre"]), int(b["bloque"])
    seq = (orden or {}).get(t)
    return (t, seq.index(n) if seq and n in seq else n)


def leer_orden(valor):
    """Orden especial guardado en tb_alumnos.online_orden_bloques → {trimestre: [bloques]} (solo los válidos)."""
    try:
        datos = json.loads(valor) if isinstance(valor, str) and valor.strip() else (valor or {})
    except ValueError:
        return {}
    orden = {}
    for t, seq in (datos.items() if isinstance(datos, dict) else []):
        try:
            t, seq = int(t), [int(x) for x in seq]
        except (TypeError, ValueError):
            continue
        if 1 <= t <= 6 and sorted(seq) == [1, 2, 3] and seq != [1, 2, 3]:
            orden[t] = seq
    return orden


def posicion(pos):
    """Datos de una posición del mapa para la interfaz (unidad N de M de los cursos del bloque)."""
    return pos and {k: pos[k] for k in ("trimestre", "bloque", "semana_bloque", "unidades", "cursos")}


# ---------------------------------------------------------------------------- calendario del grupo

def preparar_grupo(g, id_plan_base):
    """Agrega al registro de tb_grupos los datos de calendario online."""
    fi = _fecha(g.get("fechaInicio"))
    g["es_bgne"] = int(g.get("id_centroTrabajo") or 0) == CCT_BGNE
    g["fecha_clase"] = fi
    # Sábado en que inicia la semana 1 (para grupos de domingo, el sábado anterior)
    g["fecha_inicio"] = fi - datetime.timedelta(days=(fi.weekday() - 5) % 7) if fi else None
    g["dia_clase"] = "DOMINGO" if fi and fi.weekday() == 6 else "SABADO"
    g["id_plan"] = g.get("id_plan_online") or id_plan_base
    return g


def problema_calendario(grupo):
    if not grupo:
        return "El alumno no tiene grupo asignado"
    if not grupo["es_bgne"]:
        return f"El grupo {grupo['clave']} no es BGNE (la modalidad online solo aplica a BGNE)"
    if not grupo["fecha_inicio"]:
        return f"El grupo {grupo['clave']} no tiene fecha de inicio"
    if not grupo["id_plan"]:
        return "No hay plan de bloques online configurado"
    return None


def inicio_semana(grupo, g):
    return grupo["fecha_inicio"] + datetime.timedelta(days=7 * (int(g) - 1))


def fecha_cobro_semana(grupo, g, al):
    """Día de cobro del alumno en la semana `g` del calendario: ese día se abre la unidad si la pagó por adelantado."""
    return inicio_semana(grupo, g) + datetime.timedelta(days=offset_cobro(al))


def semana_calendario(grupo, fecha):
    return (fecha - grupo["fecha_inicio"]).days // 7 + 1


def clase_inicio_trimestre(grupo, t):
    return grupo["fecha_clase"] + datetime.timedelta(weeks=SEMANAS_TRIMESTRE * (t - 1))


def clase_fin_trimestre(grupo, t):
    """Última clase del trimestre (misma regla que PeriodoAcademicoService: inicio + 12 semanas)."""
    return clase_inicio_trimestre(grupo, t) + datetime.timedelta(weeks=SEMANAS_TRIMESTRE - 1)


def fecha_limite(fecha_pago, grupo, g, al):
    """6 días naturales desde el desbloqueo (pago, o día de cobro si se pagó por adelantado), a las 23:59:59."""
    base = max(_fecha(fecha_pago), inicio_semana(grupo, g) + datetime.timedelta(days=offset_cobro(al)))
    return datetime.datetime.combine(base + datetime.timedelta(days=6), datetime.time(23, 59, 59))


def ventana_cambio(grupo, f=None):
    """
    ¿Se puede pasar hoy a online? Solo al concluir el trimestre en curso del grupo (después de su última clase)
    o durante la primera semana del trimestre que inicia. Regresa {permitido, trimestre, semana_inicio, inicio, mensaje}.
    """
    f = f or hoy()
    err = problema_calendario(grupo)
    if err:
        return {"permitido": False, "mensaje": err + "."}
    g = semana_calendario(grupo, f)
    if g > TOTAL_SEMANAS:
        return {"permitido": False, "mensaje": f"El grupo {grupo['clave']} ya concluyó sus 6 trimestres."}

    def ok(t, nota):
        return {"permitido": True, "trimestre": t, "semana_inicio": (t - 1) * SEMANAS_TRIMESTRE + 1,
                "inicio": _iso(clase_inicio_trimestre(grupo, t)), "mensaje": nota}

    if g < 1:
        return ok(1, f"El grupo aún no inicia; empezará en online el 1° trimestre el {clase_inicio_trimestre(grupo, 1):%d/%m/%Y}.")
    t_cur = (g - 1) // SEMANAS_TRIMESTRE + 1
    sem_t = (g - 1) % SEMANAS_TRIMESTRE + 1
    if sem_t == 1:
        return ok(t_cur, f"El {t_cur}° trimestre del grupo inició el {clase_inicio_trimestre(grupo, t_cur):%d/%m/%Y}; empieza desde su semana 1.")
    fin = clase_fin_trimestre(grupo, t_cur)
    if f > fin:
        if t_cur >= 6:
            return {"permitido": False, "mensaje": f"El grupo {grupo['clave']} concluyó el 6° trimestre."}
        return ok(t_cur + 1, f"El {t_cur}° trimestre concluyó el {fin:%d/%m/%Y}; empezará el {t_cur + 1}° trimestre el {clase_inicio_trimestre(grupo, t_cur + 1):%d/%m/%Y}.")
    if t_cur >= 6:
        return {"permitido": False, "mensaje": f"El grupo {grupo['clave']} cursa su último trimestre (semana {sem_t} de 13); ya no hay un trimestre siguiente para iniciar en online."}
    return {"permitido": False, "trimestre": t_cur + 1, "inicio": _iso(clase_inicio_trimestre(grupo, t_cur + 1)),
            "abre": _iso(fin + datetime.timedelta(days=1)),
            "mensaje": f"El grupo {grupo['clave']} cursa el {t_cur}° trimestre (semana {sem_t} de 13), que concluye el {fin:%d/%m/%Y}. "
                       f"El cambio a online se permite a partir del {fin + datetime.timedelta(days=1):%d/%m/%Y} para iniciar el "
                       f"{t_cur + 1}° trimestre el {clase_inicio_trimestre(grupo, t_cur + 1):%d/%m/%Y}."}


class _Contexto:
    """Cache de grupos y planes durante una operación."""

    def __init__(self, cur):
        self.cur = cur
        self.grupos = {}
        self.planes = {}
        self.base = plan_base_id(cur)

    def grupo(self, id_grupo):
        if not id_grupo:
            return None
        if id_grupo not in self.grupos:
            self.cur.execute("""
                SELECT id, clave, fechaInicio, fechaFin, id_centroTrabajo, modalidadHorario, id_nivel_academico,
                       statusGrupo, id_plan_online
                FROM tb_grupos WHERE id = %s
            """, (id_grupo,))
            g = self.cur.fetchone()
            self.grupos[id_grupo] = preparar_grupo(g, self.base) if g else None
        return self.grupos[id_grupo]

    def plan(self, id_plan):
        if not id_plan:
            return None
        if id_plan not in self.planes:
            self.planes[id_plan] = cargar_plan(self.cur, id_plan)
        return self.planes[id_plan]

    def calendario(self, al):
        """
        (grupo, plan, problema) del alumno. Si el alumno tiene orden especial, el plan trae su propio mapa de semanas;
        si tiene desfase, el grupo trae su calendario recorrido. Todo lo demás usa estos dos sin saber de excepciones.
        """
        grupo = self.grupo(al.get("idGrupo"))
        err = problema_calendario(grupo)
        if err:
            return grupo, None, err
        plan = self.plan(grupo["id_plan"])
        if not plan["mapa"]:
            return grupo, plan, "El plan de bloques está incompleto: " + " ".join(plan["errores"])
        orden = leer_orden(al.get("online_orden_bloques"))
        if orden:
            llave = (grupo["id_plan"], json.dumps(orden, sort_keys=True))
            if llave not in self.planes:
                self.planes[llave] = dict(plan, mapa=mapa_semanas(plan["bloques"], orden), orden=orden,
                                          bloques=sorted(plan["bloques"], key=lambda b: clave_bloque(b, orden)))
            plan = self.planes[llave]
        desfase = int(al.get("online_desfase_semanas") or 0)
        if desfase:
            delta = datetime.timedelta(weeks=desfase)
            grupo = dict(grupo, fecha_inicio=grupo["fecha_inicio"] + delta, fecha_clase=grupo["fecha_clase"] + delta,
                         fecha_clase_grupo=grupo["fecha_clase"], desfase=desfase)
        return grupo, plan, None


# ---------------------------------------------------------------------------- estado del alumno

def calcular_estado(al, grupo, plan, pagadas, problema=None, f=None):
    """Situación del alumno en el calendario de su grupo. `pagadas` = número de semanas pagadas."""
    f = f or hoy()
    ini = semana_inicio_alumno(al)
    pagadas = int(pagadas or 0)
    est = {
        "semana_inicio": ini,
        "trimestre_inicio": (ini - 1) // SEMANAS_TRIMESTRE + 1,
        "semanas_pagadas": pagadas,
        "ultima_semana_pagada": ini + pagadas - 1 if pagadas else None,
        "dia_pago": dia_cobro(al),
        "configurado": problema is None and bool(grupo and plan and plan.get("mapa")),
    }
    if not est["configurado"]:
        est.update({"semana_calendario": None, "ubicacion": None, "ubicacion_pagada": None, "fin_trimestre": None,
                    "semanas_vencidas": 0, "atraso": 0, "semanas_adelantadas": 0, "proxima_liberacion": None,
                    "semaforo": semaforo(0), "siguiente_semana": None, "fecha_proximo_pago": None,
                    "aviso": problema or "Calendario no disponible"})
        return est

    off = offset_cobro(al)
    g_hoy = semana_calendario(grupo, f)
    # Última semana cuyo día de cobro ya pasó (se debe a partir del día siguiente al cobro)
    g_due = g_hoy if f > inicio_semana(grupo, g_hoy) + datetime.timedelta(days=off) else g_hoy - 1
    vencidas = max(0, min(TOTAL_SEMANAS, g_due) - ini + 1)
    atraso = max(0, vencidas - pagadas)
    siguiente = ini + pagadas if ini + pagadas <= TOTAL_SEMANAS else None
    ubic = plan["mapa"][g_hoy - 1] if 1 <= g_hoy <= TOTAL_SEMANAS else None
    ult = est["ultima_semana_pagada"]
    # Pagadas por adelantado: su día de cobro aún no llega (se abren solas ese día)
    g_abre = g_hoy if f >= fecha_cobro_semana(grupo, g_hoy, al) else g_hoy - 1
    abiertas_hasta = max(min(TOTAL_SEMANAS, g_abre), ini - 1)
    adelantadas = max(0, ult - abiertas_hasta) if ult else 0
    est.update({
        "semana_calendario": g_hoy,
        "ubicacion": posicion(ubic),
        "ubicacion_pagada": posicion(plan["mapa"][ult - 1]) if ult and 1 <= ult <= TOTAL_SEMANAS else None,
        "fin_trimestre": _iso(clase_fin_trimestre(grupo, ubic["trimestre"])) if ubic else None,
        "semanas_vencidas": vencidas,
        "atraso": atraso,
        "semanas_adelantadas": adelantadas,
        "proxima_liberacion": _iso(fecha_cobro_semana(grupo, abiertas_hasta + 1, al)) if adelantadas else None,
        "semaforo": semaforo(atraso),
        "siguiente_semana": siguiente,
        "fecha_proximo_pago": _iso(inicio_semana(grupo, siguiente) + datetime.timedelta(days=off)) if siguiente else None,
        "aviso": "Concluyó las 78 semanas" if siguiente is None else ("El grupo aún no inicia" if g_hoy < 1 else None),
    })
    return est


_COLS_EXCEPCION = {"ok": False}


def tiene_excepcion(cur):
    """True si ya se corrió scripts/2026-12-03_online_orden_especial.sql (se cachea solo cuando ya existe)."""
    if not _COLS_EXCEPCION["ok"]:
        cur.execute("""
            SELECT COUNT(*) AS n FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tb_alumnos'
              AND COLUMN_NAME IN ('online_orden_bloques', 'online_desfase_semanas')
        """)
        _COLS_EXCEPCION["ok"] = int(cur.fetchone()["n"]) == 2
    return _COLS_EXCEPCION["ok"]


def cols_excepcion(cur):
    if tiene_excepcion(cur):
        return "a.online_orden_bloques, a.online_desfase_semanas"
    return "NULL AS online_orden_bloques, 0 AS online_desfase_semanas"


def excepcion_info(grupo, plan):
    """Resumen del orden especial para las pantallas (None si sigue el calendario normal de su grupo)."""
    orden = (plan or {}).get("orden") or {}
    desfase = int((grupo or {}).get("desfase") or 0)
    if not orden and not desfase:
        return None
    return {"orden": {str(t): seq for t, seq in orden.items()}, "desfase": desfase}


def _id_alumno_por_moodle(cur, moodle_user_id=None, username=None):
    """idAlumno del alumno online dueño de la cuenta de Moodle (por id o por username)."""
    uid = str(moodle_user_id or "").strip()
    uname = str(username or "").strip().lower()
    if not uid.isdigit() and not uname:
        raise OnlineError("Indica moodle_user_id o username.", 400)
    if uid.isdigit():
        cur.execute("SELECT idAlumno FROM tb_alumnos WHERE moodle_user_id = %s AND modalidad_estudio = 'ONLINE' LIMIT 1", (int(uid),))
    else:
        cur.execute("SELECT idAlumno FROM tb_alumnos WHERE LOWER(moodle_username) = %s AND modalidad_estudio = 'ONLINE' LIMIT 1", (uname,))
    row = cur.fetchone()
    if not row:
        raise OnlineError("Alumno online no encontrado.", 404)
    return row["idAlumno"]


def _alumno(cur, id_alumno, bloquear=False):
    cur.execute(f"""
        SELECT a.idAlumno, a.nombre, a.apPaterno, a.apMaterno, a.numeroControl, a.correoAlumno, a.celularAlumno,
               a.statusAlumno, a.modalidad_estudio, a.dia_pago, a.idGrupo, a.moodle_user_id, a.moodle_username,
               a.trimestre_inicio_online, a.semana_inicio_online, {cols_excepcion(cur)}
        FROM tb_alumnos a WHERE a.idAlumno = %s {'FOR UPDATE' if bloquear else ''}
    """, (id_alumno,))
    al = cur.fetchone()
    if not al:
        raise OnlineError("Alumno no encontrado.", 404)
    return al


def _contar_pagadas(cur, id_alumno):
    cur.execute("SELECT COUNT(*) AS n FROM tb_alumno_semanas_online WHERE id_alumno = %s", (id_alumno,))
    return int(cur.fetchone()["n"])


def _actualizar_resumen_alumno(cur, al, grupo, plan):
    """Mantiene las columnas de resumen que leen otras pantallas."""
    est = calcular_estado(al, grupo, plan, _contar_pagadas(cur, al["idAlumno"]))
    cur.execute("""
        UPDATE tb_alumnos SET semanas_totales_pagadas = %s, semana_actual_pagada = %s, fecha_proximo_pago = %s
        WHERE idAlumno = %s
    """, (est["semanas_pagadas"], est["ultima_semana_pagada"] or 0, est["fecha_proximo_pago"], al["idAlumno"]))
    return est


def _nombre(al):
    return " ".join(x for x in [al.get("nombre"), al.get("apPaterno"), al.get("apMaterno")] if x).strip()


# ---------------------------------------------------------------------------- Moodle del alumno

def username_moodle(al):
    nc = (al.get("numeroControl") or "").strip().lower()
    return nc or f"alu{al['idAlumno']}"


def asegurar_usuario_moodle(cur, al, password=None):
    """Crea (o encuentra) la cuenta de Moodle del alumno y la guarda. Regresa (moodle_user_id, error)."""
    if al.get("moodle_user_id"):
        return int(al["moodle_user_id"]), None
    username = (al.get("moodle_username") or username_moodle(al)).lower()
    password = (password or "").strip() or f"Bti.{username}*"
    res = MoodleService.crear_usuario(username, password, al.get("nombre"),
                                      f"{al.get('apPaterno') or ''} {al.get('apMaterno') or ''}".strip(), al.get("correoAlumno"))
    if res.get("success"):
        cur.execute("UPDATE tb_alumnos SET moodle_user_id = %s, moodle_username = %s WHERE idAlumno = %s",
                    (res["moodle_user_id"], username, al["idAlumno"]))
        if res.get("is_new"):
            cur.execute("UPDATE tb_alumnos SET moodle_password = %s WHERE idAlumno = %s", (password, al["idAlumno"]))
        al["moodle_user_id"], al["moodle_username"] = res["moodle_user_id"], username
        return int(res["moodle_user_id"]), None
    return None, str(res.get("error") or "No se pudo crear la cuenta de Moodle.")[:250]


def _sincronizar_moodle(con, cur, al, plan):
    """Aplica en Moodle las semanas HABILITADAS que aún no se sincronizan. Regresa lista de errores."""
    cur.execute("""
        SELECT id, semana_global FROM tb_alumno_semanas_online
        WHERE id_alumno = %s AND estatus = 'HABILITADA' AND moodle_sincronizado = 0 ORDER BY semana_global
    """, (al["idAlumno"],))
    filas = cur.fetchall()
    if not filas:
        return []

    user_id, err_user = asegurar_usuario_moodle(cur, al)
    errores = []
    # Una llamada por bloque: basta la semana más alta del bloque (los grupos de Moodle son acumulativos)
    por_bloque = {}
    for fila in filas:
        pos = plan["mapa"][int(fila["semana_global"]) - 1]
        por_bloque.setdefault(pos["id_plan_bloque"], []).append((fila, pos))

    for id_bloque, items in por_bloque.items():
        semana_max = max(p["semana_bloque"] for _, p in items)
        bloque = next(b for b in plan["bloques"] if b["id"] == id_bloque)
        error = err_user
        if not error and not bloque["cursos"]:
            error = f"El bloque {bloque['bloque']} del trimestre {bloque['trimestre']} no tiene cursos configurados."
        if not error:
            # Se intentan todos los cursos del bloque: si uno falla, los demás sí se abren.
            # Cada error empieza con el nombre del curso (el detalle del alumno lo muestra por materia).
            fallas = []
            for curso in bloque["cursos"]:
                if not curso.get("moodle_course_id"):
                    fallas.append(f"{curso['nombre']}: no tiene curso de Moodle.")
                    continue
                ok, e = MoodleService.habilitar_unidad_en_curso(user_id, int(curso["moodle_course_id"]), semana_max,
                                                                  int(bloque["semanas"]))
                if not ok:
                    fallas.append(f"{curso['nombre']}: {e}")
            error = " | ".join(fallas) or None
        ids = [f["id"] for f, _ in items]
        marcas = ",".join(["%s"] * len(ids))
        if error:
            cur.execute(f"UPDATE tb_alumno_semanas_online SET moodle_error = %s WHERE id IN ({marcas})", [str(error)[:255], *ids])
            errores.append(str(error))
        else:
            cur.execute(f"UPDATE tb_alumno_semanas_online SET moodle_sincronizado = 1, moodle_error = NULL WHERE id IN ({marcas})", ids)
        con.commit()
    return errores


def modo_prueba():
    """ONLINE_MODO_PRUEBA=1 (solo QA): cada pago abre su unidad de inmediato, sin esperar la fecha del calendario."""
    return (os.getenv("ONLINE_MODO_PRUEBA") or "").strip() == "1"


def habilitar_alumno(con, cur, id_alumno, ctx=None):
    """Habilita las semanas pagadas cuya fecha ya llegó y las aplica en Moodle. Regresa resumen."""
    ctx = ctx or _Contexto(cur)
    al = _alumno(cur, id_alumno)
    grupo, plan, problema = ctx.calendario(al)
    if problema:
        return {"idAlumno": id_alumno, "habilitadas": [], "errores_moodle": [problema + "."]}

    f = hoy()
    cur.execute("""
        SELECT id, semana_global, fecha_pago FROM tb_alumno_semanas_online
        WHERE id_alumno = %s AND estatus = 'EN_ESPERA' ORDER BY semana_global
    """, (id_alumno,))
    habilitadas = []
    for fila in cur.fetchall():
        g = int(fila["semana_global"])
        # Lo pagado por adelantado se abre el día de cobro del alumno en esa semana (sábado o domingo)
        if fecha_cobro_semana(grupo, g, al) > f and not modo_prueba():
            break
        limite = fecha_limite(fila["fecha_pago"], grupo, g, al)
        cur.execute("""
            UPDATE tb_alumno_semanas_online
            SET estatus = 'HABILITADA', fecha_habilitada = %s, fecha_limite = %s, fecha_limite_original = %s
            WHERE id = %s AND estatus = 'EN_ESPERA'
        """, (ahora(), limite, limite, fila["id"]))
        habilitadas.append(g)
    con.commit()
    errores = _sincronizar_moodle(con, cur, al, plan)
    return {"idAlumno": id_alumno, "habilitadas": habilitadas, "errores_moodle": errores}


def _pagos_reales(cur, id_alumno):
    """Pagos capturados en el sistema (sin contar el movimiento de migración)."""
    cur.execute("SELECT COUNT(*) AS n FROM tb_alumno_pagos WHERE id_alumno = %s AND metodo_pago <> 'MIGRACION'", (id_alumno,))
    return int(cur.fetchone()["n"])


def _vista_migracion(cur, ctx, al, grupo):
    """Datos para migrar a un alumno que ya cursaba online: bloques de cada trimestre y en qué trimestre va su grupo."""
    if problema_calendario(grupo):
        return None
    plan = ctx.plan(grupo["id_plan"])
    g = semana_calendario(grupo, hoy())
    puede, motivo = True, None
    if not tiene_excepcion(cur):
        puede, motivo = False, "Falta correr en la base de datos el script scripts/2026-12-03_online_orden_especial.sql."
    elif _pagos_reales(cur, al["idAlumno"]):
        puede, motivo = False, "El alumno ya tiene pagos registrados en el sistema."
    return {
        "permitido": puede, "mensaje": motivo,
        "trimestre_grupo": (g - 1) // SEMANAS_TRIMESTRE + 1 if 1 <= g <= TOTAL_SEMANAS else None,
        "bloques": [{"trimestre": int(b["trimestre"]), "bloque": int(b["bloque"]), "semanas": int(b["semanas"]),
                     "cursos": [c["nombre"] for c in b["cursos"]]} for b in plan["bloques"]],
    }


# ---------------------------------------------------------------------------- servicio público

class OnlineService:

    # -------------------------------------------------------------- alumnos

    @staticmethod
    def listar_alumnos(search=""):
        con = get_connection()
        cur = con.cursor()
        try:
            where, vals = ["a.modalidad_estudio = 'ONLINE'"], []
            if search:
                where.append("(CONCAT_WS(' ', a.nombre, a.apPaterno, a.apMaterno) LIKE %s OR a.numeroControl LIKE %s)")
                vals += [f"%{search}%", f"%{search}%"]
            cur.execute(f"""
                SELECT a.idAlumno, a.nombre, a.apPaterno, a.apMaterno, a.numeroControl, a.correoAlumno, a.celularAlumno,
                       a.statusAlumno, a.dia_pago, a.moodle_user_id, a.moodle_username, a.trimestre_inicio_online,
                       a.semana_inicio_online, a.idGrupo, {cols_excepcion(cur)},
                       (SELECT COUNT(*) FROM tb_alumno_semanas_online s WHERE s.id_alumno = a.idAlumno) AS pagadas,
                       (SELECT COUNT(*) FROM tb_alumno_semanas_online s WHERE s.id_alumno = a.idAlumno AND s.estatus = 'EN_ESPERA') AS en_espera,
                       (SELECT COUNT(*) FROM tb_alumno_semanas_online s WHERE s.id_alumno = a.idAlumno AND s.estatus = 'HABILITADA' AND s.moodle_sincronizado = 0) AS sin_sincronizar
                FROM tb_alumnos a
                WHERE {' AND '.join(where)}
                ORDER BY a.apPaterno, a.apMaterno, a.nombre
            """, vals)
            filas = cur.fetchall()
            ctx = _Contexto(cur)
            salida = []
            for al in filas:
                grupo, plan, problema = ctx.calendario(al)
                est = calcular_estado(al, grupo, plan, al["pagadas"], problema)
                est["en_espera"] = int(al["en_espera"])
                est["sin_sincronizar"] = int(al["sin_sincronizar"])
                salida.append({
                    "idAlumno": al["idAlumno"],
                    "nombreCompleto": _nombre(al),
                    "nombre": al["nombre"],
                    "numeroControl": al["numeroControl"],
                    "correoAlumno": al["correoAlumno"],
                    "celularAlumno": al["celularAlumno"],
                    "statusAlumno": al["statusAlumno"],
                    "moodle_username": al["moodle_username"],
                    "tiene_moodle": bool(al["moodle_user_id"]),
                    "idGrupo": al["idGrupo"],
                    "grupo": grupo["clave"] if grupo else None,
                    "grupo_inicio": _iso(grupo.get("fecha_clase_grupo") or grupo["fecha_clase"]) if grupo else None,
                    "orden_especial": excepcion_info(grupo, plan),
                    "estado": est,
                })
            return {"success": True, "alumnos": salida}, 200
        finally:
            cur.close()
            con.close()

    @staticmethod
    def detalle_alumno(id_alumno):
        con = get_connection()
        cur = con.cursor()
        try:
            al = _alumno(cur, id_alumno)
            ctx = _Contexto(cur)
            grupo, plan, problema = ctx.calendario(al)
            cur.execute("SELECT * FROM tb_alumno_semanas_online WHERE id_alumno = %s ORDER BY semana_global", (id_alumno,))
            filas = {int(r["semana_global"]): r for r in cur.fetchall()}
            est = calcular_estado(al, grupo, plan, len(filas), problema)

            semanas = []
            if est["configurado"]:
                f = hoy()
                off = offset_cobro(al)
                for pos in plan["mapa"]:
                    g = pos["semana"]
                    ini = inicio_semana(grupo, g)
                    r = filas.get(g)
                    if g < est["semana_inicio"]:
                        estado = "NO_APLICA"
                    elif r:
                        estado = r["estatus"]
                    elif f > ini + datetime.timedelta(days=off):
                        estado = "ADEUDO"
                    else:
                        estado = "PENDIENTE"
                    semanas.append({
                        **pos, "inicio": _iso(ini), "estado": estado,
                        "se_abre": _iso(fecha_cobro_semana(grupo, g, al)),
                        "fecha_pago": _iso(r["fecha_pago"]) if r else None,
                        "fecha_habilitada": _iso(r["fecha_habilitada"]) if r else None,
                        "fecha_limite": _iso(r["fecha_limite"]) if r else None,
                        "moodle_sincronizado": bool(r["moodle_sincronizado"]) if r else None,
                        "moodle_error": r["moodle_error"] if r else None,
                    })

            cur.execute("""
                SELECT id, fecha_pago, folio_ticket, semana_desde, semana_hasta, semanas_pagadas, monto, metodo_pago,
                       observaciones, registrado_por, created_at
                FROM tb_alumno_pagos WHERE id_alumno = %s ORDER BY created_at DESC, id DESC
            """, (id_alumno,))
            pagos = [{k: (_iso(v) if isinstance(v, (datetime.date, datetime.datetime)) else (float(v) if k == "monto" and v is not None else v))
                      for k, v in p.items()} for p in cur.fetchall()]

            return {
                "success": True,
                "alumno": {
                    "idAlumno": al["idAlumno"], "nombreCompleto": _nombre(al), "numeroControl": al["numeroControl"],
                    "moodle_username": al["moodle_username"], "tiene_moodle": bool(al["moodle_user_id"]),
                    "dia_pago": dia_cobro(al),
                },
                "grupo": grupo and {"id": grupo["id"], "clave": grupo["clave"],
                                    "fecha_inicio": _iso(grupo.get("fecha_clase_grupo") or grupo["fecha_clase"]),
                                    "dia_clase": grupo["dia_clase"]},
                "orden_especial": excepcion_info(grupo, plan),
                "plan_bloques": plan and [{"id": b["id"], "trimestre": b["trimestre"], "bloque": b["bloque"], "semanas": b["semanas"],
                                           "cursos": [c["nombre"] for c in b["cursos"]]} for b in plan["bloques"]],
                "estado": est,
                "semanas": semanas,
                "pagos": pagos,
            }, 200
        finally:
            cur.close()
            con.close()

    @staticmethod
    def mi_situacion_moodle(moodle_user_id=None, username=None):
        """Resumen para la tarjeta 'Mi situación actual' en Moodle (en unidades, sin semanas)."""
        con = get_connection()
        cur = con.cursor()
        try:
            id_alumno = _id_alumno_por_moodle(cur, moodle_user_id, username)
            al = _alumno(cur, id_alumno)
            ctx = _Contexto(cur)
            grupo, plan, problema = ctx.calendario(al)
            cur.execute("SELECT COUNT(*) AS n FROM tb_alumno_semanas_online WHERE id_alumno = %s", (id_alumno,))
            pagadas = int(cur.fetchone()["n"])
            est = calcular_estado(al, grupo, plan, pagadas, problema)

            ubic = est.get("ubicacion") or est.get("ubicacion_pagada")
            materias_activas = []
            moodle_base = (os.getenv("MOODLE_URL") or "https://moodle.btinteramericano.com").strip().rstrip("/")
            if ubic and plan and plan.get("bloques"):
                bloque_obj = next(
                    (b for b in plan["bloques"] if int(b["trimestre"]) == int(ubic["trimestre"]) and int(b["bloque"]) == int(ubic["bloque"])),
                    None,
                )
                if bloque_obj:
                    for c in sorted(bloque_obj.get("cursos") or [], key=lambda x: int(x.get("orden") or 0)):
                        cid = c.get("moodle_course_id")
                        materias_activas.append({
                            "nombre": c["nombre"],
                            "moodle_course_id": cid,
                            "url": f"{moodle_base}/course/view.php?id={cid}" if cid else None,
                        })

            atraso = int(est.get("atraso") or 0)
            texto_colegiatura = "Al corriente" if atraso == 0 else f"Atrasado: {atraso} {'unidad' if atraso == 1 else 'unidades'}"

            # Sin historial de pagos: el alumno no lo ve en Moodle
            return {
                "success": True,
                "alumno": {"nombre": _nombre(al), "numeroControl": al["numeroControl"]},
                "colegiatura": {
                    "estado": texto_colegiatura,
                    "color": est["semaforo"]["color"],
                    "atraso_unidades": atraso,
                    # Solo cuántas: el alumno no ve semanas ni a qué materias llega lo adelantado
                    "adelantadas_unidades": int(est.get("semanas_adelantadas") or 0),
                    "fecha_proximo_pago": est.get("fecha_proximo_pago"),
                },
                "avance": ubic and {
                    "trimestre": ubic["trimestre"],
                    "bloque": ubic["bloque"],
                    "unidad_actual": ubic["semana_bloque"],
                    "total_unidades": ubic["unidades"],
                },
                "materias_activas": materias_activas,
            }, 200
        finally:
            cur.close()
            con.close()

    # -------------------------------------------------------------- pagos

    @staticmethod
    def _semanas_de_pago(al, grupo, plan, pagadas, n, fecha_pago):
        desde = semana_inicio_alumno(al) + pagadas
        restantes = TOTAL_SEMANAS - desde + 1
        if restantes <= 0:
            raise OnlineError("El alumno ya tiene pagadas todas sus semanas.")
        if n < 1 or n > restantes:
            raise OnlineError(f"El número de semanas debe ser entre 1 y {restantes}.")
        f = hoy()
        detalle = []
        for g in range(desde, desde + n):
            ini_g = inicio_semana(grupo, g)
            abre = fecha_cobro_semana(grupo, g, al)
            pos = plan["mapa"][g - 1]
            inmediata = abre <= f or modo_prueba()
            detalle.append({
                "semana": g, "trimestre": pos["trimestre"], "bloque": pos["bloque"], "semana_bloque": pos["semana_bloque"],
                "unidades": pos["unidades"], "cursos": pos["cursos"],
                "inicio": _iso(ini_g),
                "se_habilita": _iso(f) if inmediata else _iso(abre),
                "inmediata": inmediata,
                "fecha_limite": _iso(fecha_limite(fecha_pago, grupo, g, al)),
            })
        return detalle

    @staticmethod
    def _preparar(cur, id_alumno, bloquear=False):
        al = _alumno(cur, id_alumno, bloquear)
        if (al.get("modalidad_estudio") or "") != "ONLINE":
            raise OnlineError("El alumno no está en modalidad online.")
        ctx = _Contexto(cur)
        grupo, plan, problema = ctx.calendario(al)
        if problema:
            raise OnlineError(problema + ".")
        return al, grupo, plan, ctx

    @staticmethod
    def vista_previa_pago(id_alumno, semanas, fecha_pago=None):
        con = get_connection()
        cur = con.cursor()
        try:
            al, grupo, plan, _ = OnlineService._preparar(cur, id_alumno)
            pagadas = _contar_pagadas(cur, id_alumno)
            fp = _fecha(fecha_pago) or hoy()
            detalle = OnlineService._semanas_de_pago(al, grupo, plan, pagadas, int(semanas), fp)
            return {"success": True, "semanas": detalle, "estado": calcular_estado(al, grupo, plan, pagadas)}, 200
        finally:
            cur.close()
            con.close()

    @staticmethod
    def registrar_pago(id_alumno, data, usuario="SISTEMA"):
        con = get_connection()
        cur = con.cursor()
        try:
            al, grupo, plan, ctx = OnlineService._preparar(cur, id_alumno, bloquear=True)
            try:
                n = int(data.get("semanas") or data.get("semanas_pagadas") or 1)
                monto = float(data.get("monto") or 0)
            except (TypeError, ValueError):
                raise OnlineError("Semanas o monto inválidos.")
            if monto <= 0:
                raise OnlineError("El monto debe ser mayor a cero.")
            fp = _fecha(data.get("fecha_pago")) or hoy()
            if fp > hoy():
                raise OnlineError("La fecha del pago no puede ser futura.")
            metodo = str(data.get("metodo_pago") or "EFECTIVO").upper()
            if metodo not in METODOS_PAGO:
                raise OnlineError("Método de pago no válido.")
            folio = str(data.get("folio_ticket") or "").strip()[:60]
            if not folio:
                raise OnlineError("Escribe el folio del ticket del pago.")

            pagadas = _contar_pagadas(cur, id_alumno)
            detalle = OnlineService._semanas_de_pago(al, grupo, plan, pagadas, n, fp)
            desde, hasta = detalle[0]["semana"], detalle[-1]["semana"]

            cur.execute("""
                INSERT INTO tb_alumno_pagos
                    (id_alumno, fecha_pago, folio_ticket, semana_cubierta, semanas_pagadas, id_nivel_academico, mes_bloque,
                     semana_desde, semana_hasta, monto, metodo_pago, observaciones, registrado_por)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (id_alumno, fp, folio, desde, n, detalle[0]["trimestre"], detalle[0]["bloque"], desde, hasta, monto, metodo,
                  (data.get("observaciones") or "").strip() or None, usuario))
            id_pago = cur.lastrowid
            for d in detalle:
                cur.execute("""
                    INSERT INTO tb_alumno_semanas_online (id_alumno, semana_global, id_pago, fecha_pago, estatus)
                    VALUES (%s, %s, %s, %s, 'EN_ESPERA')
                """, (id_alumno, d["semana"], id_pago, fp))
            con.commit()

            resultado = habilitar_alumno(con, cur, id_alumno, ctx)
            sin_error = 0 if resultado["errores_moodle"] else 1
            cur.execute("UPDATE tb_alumno_pagos SET sincronizado_moodle = %s, fecha_sincronizacion_moodle = IF(%s, NOW(), NULL) WHERE id = %s",
                        (sin_error, sin_error, id_pago))
            est = _actualizar_resumen_alumno(cur, al, grupo, plan)
            con.commit()
            return {
                "success": True,
                "pago": {"id": id_pago, "folio_ticket": folio, "semana_desde": desde, "semana_hasta": hasta,
                         "semanas": n, "monto": monto, "fecha_pago": _iso(fp)},
                "semanas": detalle,
                "habilitadas_hoy": resultado["habilitadas"],
                "errores_moodle": resultado["errores_moodle"],
                "estado": est,
            }, 201
        except Exception:
            con.rollback()
            raise
        finally:
            cur.close()
            con.close()

    # -------------------------------------------------------------- proceso de los sábados

    @staticmethod
    def habilitar_pendientes():
        """Habilita las semanas pagadas por adelantado cuya fecha llegó y reintenta las que fallaron en Moodle."""
        con = get_connection()
        cur = con.cursor()
        try:
            cur.execute("""
                SELECT DISTINCT s.id_alumno FROM tb_alumno_semanas_online s
                JOIN tb_alumnos a ON a.idAlumno = s.id_alumno AND a.modalidad_estudio = 'ONLINE'
                WHERE s.estatus = 'EN_ESPERA' OR s.moodle_sincronizado = 0
            """)
            ids = [r["id_alumno"] for r in cur.fetchall()]
            ctx = _Contexto(cur)
            resumen = {"alumnos": len(ids), "semanas_habilitadas": 0, "con_error": []}
            for id_alumno in ids:
                try:
                    r = habilitar_alumno(con, cur, id_alumno, ctx)
                    al = _alumno(cur, id_alumno)
                    grupo, plan, problema = ctx.calendario(al)
                    if not problema:
                        _actualizar_resumen_alumno(cur, al, grupo, plan)
                        con.commit()
                    resumen["semanas_habilitadas"] += len(r["habilitadas"])
                    if r["errores_moodle"]:
                        resumen["con_error"].append({"idAlumno": id_alumno, "errores": r["errores_moodle"]})
                except Exception as e:  # un alumno no detiene a los demás
                    con.rollback()
                    resumen["con_error"].append({"idAlumno": id_alumno, "errores": [str(e)]})
            return {"success": True, **resumen}, 200
        finally:
            cur.close()
            con.close()

    # -------------------------------------------------------------- actividades en Moodle

    @staticmethod
    def actividades_alumno(id_alumno):
        """
        Por cada materia que el alumno ya tiene abierta: sus unidades con las actividades de Moodle,
        si las entregó y su calificación. Se consulta a Moodle en el momento (no se guarda).
        """
        con = get_connection()
        cur = con.cursor()
        try:
            al = _alumno(cur, id_alumno)
            grupo, plan, problema = _Contexto(cur).calendario(al)
            if problema:
                raise OnlineError(problema + ".")
            if not al.get("moodle_user_id"):
                raise OnlineError("El alumno todavía no tiene cuenta de Moodle.")
            if not MoodleService.configurado():
                raise OnlineError("Moodle no está configurado (MOODLE_URL / MOODLE_TOKEN).", 503)
            cur.execute("SELECT semana_global, estatus FROM tb_alumno_semanas_online "
                        "WHERE id_alumno = %s AND estatus IN ('HABILITADA', 'EN_ESPERA')", (id_alumno,))
            abiertas = {}
            # Pagadas por adelantado (EN_ESPERA): bloque -> {unidad: fecha en que se abre (día de cobro del alumno)}
            en_espera = {}
            for r in cur.fetchall():
                g = int(r["semana_global"])
                if 1 <= g <= len(plan["mapa"]):
                    pos = plan["mapa"][g - 1]
                    if r["estatus"] == "HABILITADA":
                        abiertas[pos["id_plan_bloque"]] = max(abiertas.get(pos["id_plan_bloque"], 0), int(pos["semana_bloque"]))
                    else:
                        en_espera.setdefault(pos["id_plan_bloque"], {})[int(pos["semana_bloque"])] = \
                            _iso(fecha_cobro_semana(grupo, g, al))
        finally:
            cur.close()
            con.close()

        # Materias en el orden en que el alumno cursa los bloques (respeta su orden especial)
        vistos, trabajos = [], []
        for pos in plan["mapa"]:
            if (pos["id_plan_bloque"] in abiertas or pos["id_plan_bloque"] in en_espera) and pos["id_plan_bloque"] not in vistos:
                vistos.append(pos["id_plan_bloque"])
        for id_bloque in vistos:
            b = next(x for x in plan["bloques"] if x["id"] == id_bloque)
            for c in sorted(b["cursos"], key=lambda c: int(c["orden"])):
                trabajos.append((b, c))

        uid = int(al["moodle_user_id"])

        def consultar(trabajo):
            b, c = trabajo
            total, n = int(b["semanas"]), abiertas.get(b["id"], 0)
            espera = en_espera.get(b["id"], {})
            fila = {"trimestre": b["trimestre"], "bloque": b["bloque"], "curso": c["nombre"],
                    "moodle_course_id": c.get("moodle_course_id"), "total_unidades": total, "unidades_abiertas": n,
                    "unidades": [], "sin_unidad": [], "avisos": [], "error": None}
            if not c.get("moodle_course_id"):
                fila["error"] = "No tiene curso de Moodle capturado."
                return fila
            ok, datos = MoodleService.actividades_por_unidad(int(c["moodle_course_id"]), uid)
            if not ok:
                fila["error"] = str(datos)
                return fila
            # se_abre: la unidad ya está pagada pero se abre hasta esa fecha
            fila["unidades"] = [{"unidad": u, "abierta": u <= n, "se_abre": None if u <= n else espera.get(u),
                                 "actividades": datos["unidades"].get(u, [])}
                                for u in range(1, total + 1)]
            fila["sin_unidad"] = datos["sin_unidad"]
            fila["avisos"] = datos["avisos"]
            return fila

        with ThreadPoolExecutor(max_workers=6) as ex:
            cursos = list(ex.map(consultar, trabajos))
        return {"success": True, "moodle_username": al.get("moodle_username"), "cursos": cursos}, 200

    @staticmethod
    def mis_calificaciones_moodle(moodle_user_id=None, username=None):
        """
        Lo mismo que actividades_alumno, pero para que el alumno lo vea en Moodle: solo actividades
        visibles de unidades abiertas, sin avisos ni errores internos de Moodle.
        """
        con = get_connection()
        cur = con.cursor()
        try:
            id_alumno = _id_alumno_por_moodle(cur, moodle_user_id, username)
        finally:
            cur.close()
            con.close()

        datos, status = OnlineService.actividades_alumno(id_alumno)

        def actividad(a):
            return {k: a.get(k) for k in ("nombre", "tipo", "url", "entrega", "fecha_entrega",
                                          "calificacion", "calificacion_max", "calificacion_txt", "tiene_comentarios")}

        cursos = []
        for c in datos["cursos"]:
            cursos.append({
                "curso": c["curso"],
                "trimestre": c["trimestre"],
                "bloque": c["bloque"],
                "moodle_course_id": c["moodle_course_id"],
                "total_unidades": c["total_unidades"],
                "unidades_abiertas": c["unidades_abiertas"],
                "disponible": not c["error"],
                "unidades": [{
                    "unidad": u["unidad"],
                    "abierta": u["abierta"],
                    "se_abre": u.get("se_abre"),
                    "actividades": [actividad(a) for a in u["actividades"] if a.get("visible")] if u["abierta"] else [],
                } for u in c["unidades"]],
            })
        return {"success": True, "cursos": cursos}, status

    # -------------------------------------------------------------- Moodle manual

    @staticmethod
    def sincronizar_moodle(id_alumno):
        """Crea la cuenta si falta y vuelve a aplicar en Moodle todas las semanas habilitadas."""
        con = get_connection()
        cur = con.cursor()
        try:
            al, grupo, plan, ctx = OnlineService._preparar(cur, id_alumno)
            _, err = asegurar_usuario_moodle(cur, al)
            con.commit()
            if err:
                return {"success": False, "message": err}, 502
            cur.execute("UPDATE tb_alumno_semanas_online SET moodle_sincronizado = 0 WHERE id_alumno = %s AND estatus = 'HABILITADA'", (id_alumno,))
            con.commit()
            r = habilitar_alumno(con, cur, id_alumno, ctx)
            ok = not r["errores_moodle"]
            return {"success": ok, "moodle_username": al.get("moodle_username"), "habilitadas": r["habilitadas"],
                    "message": "Moodle sincronizado." if ok else " ".join(r["errores_moodle"])}, (200 if ok else 502)
        finally:
            cur.close()
            con.close()

    @staticmethod
    def suspension_manual(id_alumno, suspender):
        con = get_connection()
        cur = con.cursor()
        try:
            al = _alumno(cur, id_alumno)
            if not al.get("moodle_user_id"):
                return {"success": False, "message": "El alumno no tiene cuenta de Moodle."}, 400
            ok, err = MoodleService.suspender_usuario(int(al["moodle_user_id"]), suspender)
            if not ok:
                return {"success": False, "message": err}, 502
            return {"success": True, "message": "Cuenta de Moodle suspendida." if suspender else "Cuenta de Moodle reactivada."}, 200
        finally:
            cur.close()
            con.close()

    # -------------------------------------------------------------- cambio de modalidad

    @staticmethod
    def vista_integracion(id_alumno):
        """Qué pasaría si hoy se pasa al alumno a online: trimestre, fecha de inicio o motivo por el que no se puede."""
        con = get_connection()
        cur = con.cursor()
        try:
            al = _alumno(cur, id_alumno)
            ctx = _Contexto(cur)
            grupo = ctx.grupo(al.get("idGrupo"))
            v = ventana_cambio(grupo)
            pagadas = _contar_pagadas(cur, id_alumno)
            if v["permitido"] and pagadas:
                v = {"permitido": False, "mensaje": "El alumno ya tiene semanas online pagadas; no se puede reiniciar su calendario."}
            return {
                "success": True,
                "alumno": {"idAlumno": al["idAlumno"], "nombreCompleto": _nombre(al), "numeroControl": al["numeroControl"],
                           "modalidad_estudio": al["modalidad_estudio"], "moodle_username": al.get("moodle_username") or username_moodle(al)},
                "grupo": grupo and {"id": grupo["id"], "clave": grupo["clave"], "dia_clase": grupo["dia_clase"]},
                "ventana": v,
                "migracion": _vista_migracion(cur, ctx, al, grupo),
            }, 200
        finally:
            cur.close()
            con.close()

    @staticmethod
    def verificar_usuario_moodle(username):
        """¿Existe este usuario en Moodle? Para confirmar la cuenta de un alumno antes de migrarlo."""
        username = str(username or "").strip().lower()
        if not username:
            raise OnlineError("Escribe el usuario de Moodle.")
        if not MoodleService.configurado():
            raise OnlineError("Moodle no está configurado (MOODLE_URL / MOODLE_TOKEN).")
        u = MoodleService.buscar_usuario(username)
        if not u:
            return {"success": True, "existe": False, "username": username}, 200
        return {"success": True, "existe": True, "username": username, "id": u.get("id"),
                "nombre": u.get("fullname") or " ".join(x for x in [u.get("firstname"), u.get("lastname")] if x),
                "correo": u.get("email"), "suspendido": bool(u.get("suspended"))}, 200

    @staticmethod
    def migrar_alumno(id_alumno, data, usuario="SISTEMA"):
        """
        Alumno que ya cursaba online antes del sistema (se le habilitaban las semanas a mano). Sin esperar la ventana
        de cambio: se indica el trimestre que cursa, con qué bloque empezó ese trimestre y cuántas unidades lleva
        pagadas. Esas unidades se registran como un solo movimiento "MIGRACION" ($0, ya abiertas) y su calendario se
        recorre (desfase) para que quede al corriente: no sale atrasado ni con pagos adelantados. Se puede repetir
        para corregir mientras el alumno no tenga pagos reales en el sistema.
        """
        con = get_connection()
        cur = con.cursor()
        try:
            if not tiene_excepcion(cur):
                raise OnlineError("Falta correr en la base de datos el script scripts/2026-12-03_online_orden_especial.sql.")
            al = _alumno(cur, id_alumno, bloquear=True)
            ctx = _Contexto(cur)
            grupo = ctx.grupo(al.get("idGrupo"))
            err = problema_calendario(grupo)
            if err:
                raise OnlineError(err + ".")
            plan = ctx.plan(grupo["id_plan"])
            if not plan["mapa"]:
                raise OnlineError("El plan de bloques está incompleto: " + " ".join(plan["errores"]))
            if _pagos_reales(cur, id_alumno):
                raise OnlineError("El alumno ya tiene pagos registrados en el sistema; la migración solo es para quien aún no tiene pagos.")

            try:
                t = int(data.get("trimestre") or 0)
                bloque_inicio = int(data.get("bloque_inicio") or 1)
                n = int(data.get("unidades_pagadas") or 0)
            except (TypeError, ValueError):
                raise OnlineError("Trimestre, bloque o unidades inválidos.")
            if not 1 <= t <= 6:
                raise OnlineError("El trimestre debe ser del 1 al 6.")
            if bloque_inicio not in (1, 2, 3):
                raise OnlineError("El bloque con el que empezó debe ser 1, 2 o 3.")
            ini = (t - 1) * SEMANAS_TRIMESTRE + 1
            if not 0 <= n <= TOTAL_SEMANAS - ini + 1:
                raise OnlineError(f"Las unidades pagadas deben ser entre 0 y {TOTAL_SEMANAS - ini + 1}.")
            dia = str(data.get("dia_pago") or grupo["dia_clase"]).upper()
            if dia not in DIAS_COBRO:
                raise OnlineError("El día de cobro debe ser sábado o domingo.")

            # Cuenta de Moodle: si ya tiene, se usa la suya y NUNCA se crea otra; si no, se crea como en la integración normal
            usuario_moodle = str(data.get("moodle_username") or "").strip().lower()
            tiene_cuenta = str(data.get("tiene_cuenta_moodle") or "").strip().lower() in ("1", "true", "si", "sí")
            if tiene_cuenta:
                if not usuario_moodle:
                    raise OnlineError("Escribe el usuario con el que el alumno ya entra a Moodle.")
                if not MoodleService.configurado():
                    raise OnlineError("Moodle no está configurado (MOODLE_URL / MOODLE_TOKEN).")
                existente = MoodleService.buscar_usuario(usuario_moodle)
                if not existente:
                    raise OnlineError(f"No existe en Moodle el usuario «{usuario_moodle}». Revisa con qué usuario entra el alumno; no se creó ninguna cuenta.")
                cur.execute("UPDATE tb_alumnos SET moodle_user_id = %s, moodle_username = %s WHERE idAlumno = %s",
                            (existente["id"], usuario_moodle, id_alumno))
                al["moodle_user_id"], al["moodle_username"] = existente["id"], usuario_moodle
            else:
                _, err_moodle = asegurar_usuario_moodle(cur, al, data.get("moodle_password"))
                if err_moodle:
                    con.rollback()
                    raise OnlineError(f"No se pudo crear la cuenta en Moodle: {err_moodle}. El alumno no fue migrado.")

            orden = {} if bloque_inicio == 1 else {t: [(bloque_inicio - 1 + i) % 3 + 1 for i in range(3)]}
            # Desfase: que sus unidades vencidas (día de cobro ya pasado) sean exactamente las que lleva pagadas
            f = hoy()
            off = 1 if dia == "DOMINGO" else 0
            g_hoy = semana_calendario(grupo, f)
            g_due = g_hoy if f > inicio_semana(grupo, g_hoy) + datetime.timedelta(days=off) else g_hoy - 1
            desfase = g_due - ini + 1 - n

            # Si se corrige una migración anterior, se reemplaza
            cur.execute("""
                DELETE s FROM tb_alumno_semanas_online s JOIN tb_alumno_pagos p ON p.id = s.id_pago
                WHERE p.id_alumno = %s AND p.metodo_pago = 'MIGRACION'
            """, (id_alumno,))
            cur.execute("DELETE FROM tb_alumno_pagos WHERE id_alumno = %s AND metodo_pago = 'MIGRACION'", (id_alumno,))
            cur.execute("""
                UPDATE tb_alumnos SET modalidad_estudio = 'ONLINE', dia_pago = %s, semana_inicio_online = %s,
                    trimestre_inicio_online = %s, online_orden_bloques = %s, online_desfase_semanas = %s
                WHERE idAlumno = %s
            """, (dia, ini, t, json.dumps({str(k): v for k, v in orden.items()}) if orden else None, desfase, id_alumno))
            al.update({"modalidad_estudio": "ONLINE", "dia_pago": dia, "semana_inicio_online": ini, "trimestre_inicio_online": t,
                       "online_orden_bloques": json.dumps(orden) if orden else None, "online_desfase_semanas": desfase})
            grupo_al, plan_al, _ = ctx.calendario(al)

            id_pago = None
            if n:
                pos = plan_al["mapa"][ini - 1]
                cur.execute("""
                    INSERT INTO tb_alumno_pagos
                        (id_alumno, fecha_pago, folio_ticket, semana_cubierta, semanas_pagadas, id_nivel_academico, mes_bloque,
                         semana_desde, semana_hasta, monto, metodo_pago, observaciones, registrado_por)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 0, 'MIGRACION', %s, %s)
                """, (id_alumno, f, f"MIGRACION-{f:%Y%m%d}", ini, n, pos["trimestre"], pos["bloque"], ini, ini + n - 1,
                      " ".join(x for x in ["Unidades pagadas antes del sistema.", (data.get("observaciones") or "").strip()] if x),
                      usuario))
                id_pago = cur.lastrowid
                for g in range(ini, ini + n):
                    cur.execute("""
                        INSERT INTO tb_alumno_semanas_online (id_alumno, semana_global, id_pago, fecha_pago, estatus, fecha_habilitada)
                        VALUES (%s, %s, %s, %s, 'HABILITADA', %s)
                    """, (id_alumno, g, id_pago, f, ahora()))
            con.commit()

            resultado = habilitar_alumno(con, cur, id_alumno, ctx)
            if id_pago:
                sin_error = 0 if resultado["errores_moodle"] else 1
                cur.execute("UPDATE tb_alumno_pagos SET sincronizado_moodle = %s, fecha_sincronizacion_moodle = IF(%s, NOW(), NULL) WHERE id = %s",
                            (sin_error, sin_error, id_pago))
            est = _actualizar_resumen_alumno(cur, al, grupo_al, plan_al)
            con.commit()
            cur.execute("SELECT moodle_username, moodle_password FROM tb_alumnos WHERE idAlumno = %s", (id_alumno,))
            cred = cur.fetchone()
            return {
                "success": True,
                "message": "Alumno migrado a online.",
                "grupo": grupo["clave"],
                "trimestre": t,
                "orden": orden.get(t),
                "desfase": desfase,
                "unidades_pagadas": n,
                "errores_moodle": resultado["errores_moodle"],
                "moodle": {"username": cred["moodle_username"], "password": cred["moodle_password"]},
                "estado": est,
            }, 200
        except Exception:
            con.rollback()
            raise
        finally:
            cur.close()
            con.close()

    @staticmethod
    def cambiar_modalidad_online(id_alumno, data):
        con = get_connection()
        cur = con.cursor()
        try:
            al = _alumno(cur, id_alumno, bloquear=True)
            ctx = _Contexto(cur)
            grupo = ctx.grupo(al.get("idGrupo"))
            v = ventana_cambio(grupo)
            if not v["permitido"]:
                raise OnlineError(v["mensaje"])
            plan = ctx.plan(grupo["id_plan"])
            if not plan["mapa"]:
                raise OnlineError("El plan de bloques está incompleto: " + " ".join(plan["errores"]))
            if _contar_pagadas(cur, id_alumno):
                raise OnlineError("El alumno ya tiene semanas online pagadas; no se puede reiniciar su calendario.")
            dia = str(data.get("dia_pago") or grupo["dia_clase"]).upper()
            if dia not in DIAS_COBRO:
                raise OnlineError("El día de cobro debe ser sábado o domingo.")

            # Validar y crear la cuenta en Moodle PRIMERO: si falla, no se toca el alumno
            moodle_user_id, err_moodle = asegurar_usuario_moodle(cur, al, data.get("moodle_password"))
            if err_moodle:
                con.rollback()
                raise OnlineError(f"No se pudo crear la cuenta en Moodle: {err_moodle}. El alumno no fue integrado a la modalidad online.")

            al["dia_pago"] = dia
            al["semana_inicio_online"] = v["semana_inicio"]
            cur.execute("""
                UPDATE tb_alumnos SET modalidad_estudio = 'ONLINE', dia_pago = %s,
                    semana_inicio_online = %s, trimestre_inicio_online = %s
                WHERE idAlumno = %s
            """, (dia, v["semana_inicio"], v["trimestre"], id_alumno))

            est = _actualizar_resumen_alumno(cur, al, grupo, plan)
            con.commit()
            cur.execute("SELECT moodle_username, moodle_password FROM tb_alumnos WHERE idAlumno = %s", (id_alumno,))
            cred = cur.fetchone()
            return {
                "success": True,
                "message": "Alumno integrado a modalidad online exitosamente.",
                "grupo": grupo["clave"],
                "trimestre": v["trimestre"],
                "inicio_trimestre": v["inicio"],
                "moodle": {"ok": True, "error": None, "username": cred["moodle_username"], "password": cred["moodle_password"]},
                "estado": est,
            }, 200
        except Exception:
            con.rollback()
            raise
        finally:
            cur.close()
            con.close()

    @staticmethod
    def cambiar_modalidad_presencial(id_alumno):
        """Regresa a presencial (mismo grupo) y suspende la cuenta de Moodle (decisión del administrativo, no por adeudo)."""
        con = get_connection()
        cur = con.cursor()
        try:
            al = _alumno(cur, id_alumno)
            cur.execute("UPDATE tb_alumnos SET modalidad_estudio = 'PRESENCIAL' WHERE idAlumno = %s", (id_alumno,))
            con.commit()
            aviso = None
            if al.get("moodle_user_id"):
                ok, err = MoodleService.suspender_usuario(int(al["moodle_user_id"]), True)
                aviso = None if ok else err
            return {"success": True, "mensaje": "Alumno retornado a modalidad presencial.", "aviso_moodle": aviso}, 200
        finally:
            cur.close()
            con.close()

    # -------------------------------------------------------------- configuración

    @staticmethod
    def listar_grupos():
        """Grupos BGNE activos con su calendario (para configuración y consulta)."""
        con = get_connection()
        cur = con.cursor()
        try:
            ctx = _Contexto(cur)
            cur.execute("""
                SELECT g.id,
                       SUM(a.modalidad_estudio = 'ONLINE') AS online, SUM(COALESCE(a.modalidad_estudio, 'PRESENCIAL') <> 'ONLINE') AS presencial
                FROM tb_grupos g LEFT JOIN tb_alumnos a ON a.idGrupo = g.id
                WHERE g.id_centroTrabajo = %s AND g.statusGrupo = 'ACTIVO'
                GROUP BY g.id
            """, (CCT_BGNE,))
            conteos = {r["id"]: r for r in cur.fetchall()}
            f = hoy()
            salida = []
            for id_grupo, c in conteos.items():
                g = ctx.grupo(id_grupo)
                fila = {"id": g["id"], "clave": g["clave"], "fecha_inicio": _iso(g["fecha_clase"]), "fecha_fin": _iso(_fecha(g["fechaFin"])),
                        "dia_clase": g["dia_clase"], "id_plan_online": g["id_plan_online"], "id_plan": g["id_plan"],
                        "alumnos_online": int(c["online"] or 0), "alumnos_presencial": int(c["presencial"] or 0)}
                if g["fecha_inicio"]:
                    sem = semana_calendario(g, f)
                    fila["semana_actual"] = sem
                    fila["trimestre_actual"] = (sem - 1) // SEMANAS_TRIMESTRE + 1 if 1 <= sem <= TOTAL_SEMANAS else None
                    fila["inicio_trimestres"] = {t: _iso(clase_inicio_trimestre(g, t)) for t in range(1, 7)}
                    if fila["trimestre_actual"]:
                        fila["fin_trimestre"] = _iso(clase_fin_trimestre(g, fila["trimestre_actual"]))
                fila["ventana"] = ventana_cambio(g, f)
                salida.append(fila)
            salida.sort(key=lambda x: x.get("fecha_inicio") or "", reverse=True)
            return {"success": True, "grupos": salida}, 200
        finally:
            cur.close()
            con.close()

    @staticmethod
    def asignar_plan_grupo(id_grupo, id_plan):
        con = get_connection()
        cur = con.cursor()
        try:
            g = _Contexto(cur).grupo(id_grupo)
            if not g or not g["es_bgne"]:
                raise OnlineError("Grupo BGNE no encontrado.", 404)
            id_plan = int(id_plan) if str(id_plan or "").strip() else None
            if id_plan:
                cargar_plan(cur, id_plan)
            cur.execute("""
                SELECT COUNT(*) AS n FROM tb_alumno_semanas_online s JOIN tb_alumnos a ON a.idAlumno = s.id_alumno
                WHERE a.idGrupo = %s
            """, (id_grupo,))
            if cur.fetchone()["n"] and (id_plan or None) != (g["id_plan_online"] or None):
                raise OnlineError("El grupo ya tiene alumnos online con semanas pagadas; no se puede cambiar su plan de bloques.")
            cur.execute("UPDATE tb_grupos SET id_plan_online = %s WHERE id = %s", (id_plan, id_grupo))
            con.commit()
            return {"success": True, "message": "Plan del grupo actualizado."}, 200
        finally:
            cur.close()
            con.close()

    @staticmethod
    def listar_planes():
        con = get_connection()
        cur = con.cursor()
        try:
            cur.execute("SELECT id FROM tb_online_planes ORDER BY id")
            planes = []
            for r in cur.fetchall():
                p = cargar_plan(cur, r["id"])
                p.pop("mapa", None)
                planes.append({k: _iso(v) for k, v in p.items() if k != "bloques"} | {"bloques": p["bloques"]})
            return {"success": True, "planes": planes}, 200
        finally:
            cur.close()
            con.close()

    @staticmethod
    def actualizar_bloques(id_plan, bloques):
        """bloques = [{id, semanas}]. Los 3 bloques de cada trimestre deben sumar 13."""
        con = get_connection()
        cur = con.cursor()
        try:
            actual = cargar_plan(cur, id_plan)["bloques"]
            cambios = {int(b["id"]): int(b["semanas"]) for b in (bloques or []) if b.get("id") is not None}
            for b in actual:
                if b["id"] in cambios:
                    if not 1 <= cambios[b["id"]] <= SEMANAS_TRIMESTRE:
                        raise OnlineError("Cada bloque debe durar entre 1 y 13 semanas.")
                    b["semanas"] = cambios[b["id"]]
            errores = validar_bloques(actual)
            if errores:
                raise OnlineError(" ".join(errores))
            for b in actual:
                if b["id"] in cambios:
                    cur.execute("UPDATE tb_online_plan_bloques SET semanas = %s WHERE id = %s AND id_plan = %s", (b["semanas"], b["id"], id_plan))
            con.commit()
            return {"success": True, "message": "Duración de bloques guardada."}, 200
        except Exception:
            con.rollback()
            raise
        finally:
            cur.close()
            con.close()

    @staticmethod
    def actualizar_curso(id_curso, data):
        con = get_connection()
        cur = con.cursor()
        try:
            cur.execute("SELECT id FROM tb_online_bloque_cursos WHERE id = %s", (id_curso,))
            if not cur.fetchone():
                raise OnlineError("Curso no encontrado.", 404)
            campos, vals = [], []
            if "moodle_course_id" in data:
                v = data.get("moodle_course_id")
                try:
                    v = int(v) if str(v or "").strip() else None
                except ValueError:
                    raise OnlineError("El ID de curso de Moodle debe ser un número.")
                if v is not None and v <= 1:
                    raise OnlineError("El ID de curso de Moodle debe ser mayor a 1.")
                campos.append("moodle_course_id = %s")
                vals.append(v)
            if str(data.get("nombre") or "").strip():
                campos.append("nombre = %s")
                vals.append(str(data["nombre"]).strip()[:200])
            if not campos:
                raise OnlineError("No hay cambios.")
            cur.execute(f"UPDATE tb_online_bloque_cursos SET {', '.join(campos)} WHERE id = %s", [*vals, id_curso])
            con.commit()
            # Con el ID guardado, se crean en Moodle los grupos Unidad_1..N que falten. Si Moodle falla,
            # el ID queda guardado igual y se informa el error (el pago también crea los que falten).
            moodle_error = None
            cur.execute("""
                SELECT c.moodle_course_id, b.semanas FROM tb_online_bloque_cursos c
                JOIN tb_online_plan_bloques b ON b.id = c.id_plan_bloque WHERE c.id = %s
            """, (id_curso,))
            c = cur.fetchone()
            if c and c["moodle_course_id"]:
                ok, res = MoodleService.asegurar_grupos_unidad(int(c["moodle_course_id"]), int(c["semanas"]))
                if not ok:
                    moodle_error = str(res)[:250]
            return {"success": True, "message": "Curso actualizado.", "moodle_error": moodle_error}, 200
        finally:
            cur.close()
            con.close()

    @staticmethod
    def preparar_grupos_curso(id_curso):
        """Crea en Moodle los grupos Unidad_1..Unidad_N del curso (N = unidades de su bloque)."""
        con = get_connection()
        cur = con.cursor()
        try:
            cur.execute("""
                SELECT c.nombre, c.moodle_course_id, b.semanas FROM tb_online_bloque_cursos c
                JOIN tb_online_plan_bloques b ON b.id = c.id_plan_bloque WHERE c.id = %s
            """, (id_curso,))
            c = cur.fetchone()
            if not c:
                raise OnlineError("Curso no encontrado.", 404)
            if not c["moodle_course_id"]:
                raise OnlineError("Primero captura el ID del curso de Moodle.")
            ok, grupos = MoodleService.asegurar_grupos_unidad(int(c["moodle_course_id"]), int(c["semanas"]))
            if not ok:
                return {"success": False, "message": str(grupos)}, 502
            nombres = [nombre_grupo_unidad(u) for u in range(1, int(c["semanas"]) + 1)]
            return {"success": True, "message": f"Grupos listos en el curso {c['moodle_course_id']}: {', '.join(nombres)}."}, 200
        finally:
            cur.close()
            con.close()
