"""
Bitácora de cambios (tabla tb_bitacora, script scripts/2026-12-30_bitacora_cambios.sql).

Cada petición que modifica datos (POST/PUT/PATCH/DELETE) y termina bien queda registrada:
quién (cabeceras X-Usuario, X-Usuario-Nombre y X-Usuario-Rol que pone Laravel), qué módulo y acción,
cuándo, desde qué IP y los datos enviados (sin contraseñas ni archivos).
En calificaciones además se guarda el antes y después de cada valor que cambió.

Solo lee y agrega registros: si la tabla no existe o algo falla, la petición sigue normal.
"""
import datetime
import json
import re
from decimal import Decimal
from urllib.parse import unquote

from flask import g, request

from app.config.conexion import get_connection
from app.utils.seguridad import log

_METODOS = ("POST", "PUT", "PATCH", "DELETE")

# Peticiones POST que no cambian datos o que no aportan a la bitácora
_EXCLUIDAS = (
    re.compile(r"^/(usuarios|docentes|personal)/login$"),
    re.compile(r"^/validacionHorario$"),
    re.compile(r"^/reportes/"),
    re.compile(r"^/apidocs|^/flasgger_static|^/apispec"),
)

# (método o None, patrón de ruta, módulo, acción). Gana la primera que coincide.
_REGLAS = [
    (None, r"^/alumnos/\d+/calificaciones$|^/calificaciones/alumno/\d+$", "Calificaciones", "Calificaciones del alumno"),
    (None, r"^/grupos/\d+/calificaciones-materia/\d+$", "Calificaciones", "Captura de calificaciones por materia"),
    (None, r"^/grupos/\d+/asistencias-semestre$", "Calificaciones", "Asistencias del semestre o parcial"),
    (None, r"^/permisos-captura", "Calificaciones", "Permisos y fechas de captura"),
    (None, r"^/online/alumnos/\d+/pagos$|^/alumnos/\d+/pagos$", "Pagos", "Registro de pago"),
    (None, r"^/online/alumnos/\d+/moodle", "Online", "Moodle del alumno"),
    (None, r"^/online/alumnos/\d+/migrar$", "Online", "Migración de alumno"),
    (None, r"^/(online/)?alumnos/\d+/modalidad-online$", "Alumnos", "Cambio a modalidad online"),
    (None, r"^/alumnos/\d+/modalidad-presencial$", "Alumnos", "Cambio a modalidad presencial"),
    (None, r"^/online/habilitar-semanas$", "Online", "Habilitar semanas"),
    (None, r"^/online/", "Online", None),
    (None, r"^/alumnos/\d+/historial$", "Alumnos", "Historial del alumno"),
    (None, r"^/importar-alumnos-hoja$", "Alumnos", "Importación de alumnos"),
    ("DELETE", r"^/deleteAlumno/", "Alumnos", "Eliminar alumno"),
    ("PUT", r"^/updateAlumno/", "Alumnos", "Editar alumno"),
    (None, r"^/createAlumnoGrupo$", "Alumnos", "Asignar alumnos a grupo"),
    (None, r"^/(crealumnos|alumnos)$", "Alumnos", "Alta de alumno"),
    (None, r"^/asistencias/alumnos/justificar$", "Asistencias", "Justificante"),
    (None, r"^/asistencias/alumnos/dia-especial$", "Asistencias", "Día especial (inhábil o suspensión)"),
    (None, r"^/asistencias/alumnos/reabrir$", "Asistencias", "Reabrir pase de lista"),
    (None, r"^/asistencias/alumnos/guardar$", "Asistencias", "Pase de lista"),
    (None, r"^/asistencias/upload$", "Asistencias", "Carga del checador"),
    (None, r"^/clear_asistencias_personal$", "Asistencias", "Borrar asistencias del personal"),
    (None, r"^/clear_asistencias$", "Asistencias", "Borrar asistencias de docentes"),
    (None, r"^/nomina-docentes/tarifas/\d+$", "Nómina", "Tarifa por hora del docente"),
    (None, r"^/nomina-docentes/ajustes/\d+$", "Nómina", "EXTRA y GAST de la quincena"),
    (None, r"^/docentes/\d+/credenciales$", "Docentes", "Usuario y contraseña del docente"),
    (None, r"^/(createDocentes|updateDocente|deleteDocente)", "Docentes", None),
    (None, r"^/(createGrupos|updateGrupo|deleteGrupo)", "Grupos", None),
    (None, r"^/(createHorarioGrupo|deleteHorarioGrupo)", "Horarios", None),
    (None, r"^/materias/\d+/moodle-curso$", "Materias", "Curso de Moodle de la materia"),
    (None, r"^/(createMateria|updateMateria|deleteMateria)", "Materias", None),
    (None, r"^/(createGeneraciones|generaciones)", "Generaciones", None),
    (None, r"^/createPlanEstudios", "Planes de estudio", None),
    (None, r"^/(createCentroTrabajo|centroTrabajo)", "Centros de trabajo", None),
    (None, r"^/institucion/logo/", "Configuración", "Logo de la plataforma"),
    (None, r"^/institucion$", "Configuración", "Nombre y color de la institución"),
    (None, r"^/createCursoExtra", "Cursos extra", None),
    (None, r"^/createTipoPeriodo", "Tipos de periodo", None),
    (None, r"^/certificados-inf", "Certificados", None),
    (None, r"^/reportes-indisciplina", "Indisciplina", None),
    (None, r"^/notificaciones/", "Avisos", None),
    (None, r"^/tickets", "Tickets", None),
    (None, r"^/perfil/[^/]+/\d+/foto$", "Perfil", "Foto de perfil"),
    (None, r"^/perfil/[^/]+/\d+/nombre$", "Perfil", "Nombre de la cuenta"),
    (None, r"^/perfil/usuarios/\d+/correo/codigo$", "Cuentas", "Pidió código para ligar correo"),
    (None, r"^/perfil/usuarios/\d+/correo/confirmar$", "Cuentas", "Ligó correo de seguridad"),
    (None, r"/password/codigo$", "Cuentas", "Pidió código para cambiar contraseña"),
    (None, r"/password$", "Cuentas", "Cambio de contraseña"),
    (None, r"^/(usuarios|personal)", "Cuentas", None),
]
_REGLAS = [(m, re.compile(p), mod, acc) for m, p, mod, acc in _REGLAS]

_VERBO = {"POST": "Crear o guardar", "PUT": "Editar", "PATCH": "Editar", "DELETE": "Eliminar"}

# Llaves que nunca se guardan (contraseñas, tokens, archivos en base64)
_SENSIBLES = re.compile(r"pass|contra|token|secret|foto|imagen|archivo|base64|firma|^actual$|codigo|code|clave_acceso|credencial", re.I)

_CAMPOS_CALIF = ("calificacion", "parcial1", "parcial2", "parcial3", "semestral", "extraordinario")
_NOMBRE_CAMPO = {"calificacion": "Calificación", "parcial1": "Parcial 1", "parcial2": "Parcial 2",
                 "parcial3": "Parcial 3", "semestral": "Semestral", "extraordinario": "Extraordinario"}

_MAX_DETALLE = 60_000


def ahora_mexico():
    """Hora de México sin zona: el servidor y MySQL pueden estar en UTC (igual que en alumnos_service)."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.datetime.now(ZoneInfo("America/Mexico_City")).replace(tzinfo=None)
    except Exception:
        return datetime.datetime.utcnow() - datetime.timedelta(hours=6)


def _clasificar(metodo, ruta):
    for m, patron, modulo, accion in _REGLAS:
        if (m is None or m == metodo) and patron.search(ruta):
            return modulo, accion or _VERBO.get(metodo, metodo)
    segmento = ruta.strip("/").split("/")[0] or "General"
    return segmento[:60], _VERBO.get(metodo, metodo)


def _limpiar(valor, nivel=0):
    """Copia de los datos enviados sin llaves sensibles y recortada para que quepa."""
    if nivel > 6:
        return "…"
    if isinstance(valor, dict):
        return {k: ("(oculto)" if _SENSIBLES.search(str(k)) else _limpiar(v, nivel + 1)) for k, v in valor.items()}
    if isinstance(valor, list):
        recortada = [_limpiar(v, nivel + 1) for v in valor[:200]]
        if len(valor) > 200:
            recortada.append(f"… y {len(valor) - 200} más")
        return recortada
    if isinstance(valor, str) and len(valor) > 500:
        return valor[:500] + "…"
    return valor


def _datos_enviados():
    datos = request.get_json(silent=True)
    if datos is None and request.form:
        datos = request.form.to_dict()
    datos = _limpiar(datos) if datos is not None else {}
    if request.files:
        archivos = [f.filename for f in request.files.values() if f and f.filename]
        if archivos:
            datos = {"datos": datos, "archivos": archivos} if datos else {"archivos": archivos}
    if request.args:
        datos = {"datos": datos, "parametros": _limpiar(request.args.to_dict())} if datos else {"parametros": _limpiar(request.args.to_dict())}
    return datos


def _json(valor):
    def defecto(o):
        if isinstance(o, Decimal):
            return float(o)
        return o.isoformat() if hasattr(o, "isoformat") else str(o)
    texto = json.dumps(valor, ensure_ascii=False, default=defecto)
    if len(texto) > _MAX_DETALLE:
        texto = json.dumps({"recortado": True, "inicio": texto[:_MAX_DETALLE]}, ensure_ascii=False)
    return texto


# ---------------------------------------------------------------- calificaciones: antes y después

def _alcance_calificaciones():
    """(idMateria o None, [idAlumno]) que toca la petición de calificaciones, o None si no aplica."""
    va = request.view_args or {}
    datos = request.get_json(silent=True)
    if datos is None:
        return None
    items = datos.get("calificaciones") if isinstance(datos, dict) else datos
    items = items if isinstance(items, list) else []
    if "idMateria" in va and "idGrupo" in va:
        alumnos = sorted({int(i["idAlumno"]) for i in items if isinstance(i, dict) and str(i.get("idAlumno") or "").isdigit()})
        return (int(va["idMateria"]), alumnos) if alumnos else None
    if "idAlumno" in va:
        return (None, [int(va["idAlumno"])])
    return None


def _leer_calificaciones(cursor, alcance):
    id_materia, alumnos = alcance
    marcas = ",".join(["%s"] * len(alumnos))
    sql = (f"SELECT idAlumno, idMateria, tipoAcreditacion, {', '.join(_CAMPOS_CALIF)} "
           f"FROM tb_calificaciones WHERE idAlumno IN ({marcas})")
    params = list(alumnos)
    if id_materia is not None:
        sql += " AND idMateria = %s"
        params.append(id_materia)
    cursor.execute(sql, params)
    return {(r["idAlumno"], r["idMateria"], (r["tipoAcreditacion"] or "ORDINARIO").upper()): r for r in cursor.fetchall()}


def _num(v):
    if v is None or v == "":
        return None
    try:
        f = float(v)
        return int(f) if f.is_integer() else round(f, 2)
    except (TypeError, ValueError):
        return str(v)


def _diferencias(cursor, antes, despues):
    cambios = []
    for clave in sorted(set(antes) | set(despues), key=str):
        a, d = antes.get(clave) or {}, despues.get(clave) or {}
        for campo in _CAMPOS_CALIF:
            va, vd = _num(a.get(campo)), _num(d.get(campo))
            if va != vd:
                cambios.append({"idAlumno": clave[0], "idMateria": clave[1], "tipo": clave[2],
                                "campo": _NOMBRE_CAMPO[campo], "antes": va, "despues": vd})
    if not cambios:
        return []
    # Nombres para que se entienda sin buscar ids
    alumnos = sorted({c["idAlumno"] for c in cambios})
    materias = sorted({c["idMateria"] for c in cambios})
    cursor.execute(
        "SELECT idAlumno, TRIM(CONCAT_WS(' ', nombre, apPaterno, apMaterno)) AS nombre "
        f"FROM tb_alumnos WHERE idAlumno IN ({','.join(['%s'] * len(alumnos))})", alumnos)
    n_alumno = {r["idAlumno"]: r["nombre"] for r in cursor.fetchall()}
    cursor.execute(
        f"SELECT id, nombreMateria FROM tb_materias WHERE id IN ({','.join(['%s'] * len(materias))})", materias)
    n_materia = {r["id"]: r["nombreMateria"] for r in cursor.fetchall()}
    for c in cambios:
        c["alumno"] = n_alumno.get(c["idAlumno"]) or f"Alumno {c['idAlumno']}"
        c["materia"] = n_materia.get(c["idMateria"]) or f"Materia {c['idMateria']}"
    return cambios


# ---------------------------------------------------------------- registro

def _aplica():
    if request.method not in _METODOS:
        return False
    return not any(p.search(request.path) for p in _EXCLUIDAS)


def _respuesta_con_error(respuesta):
    if respuesta.status_code >= 400:
        return True
    if respuesta.is_json:
        cuerpo = respuesta.get_json(silent=True)
        if isinstance(cuerpo, dict):
            return cuerpo.get("success") is False or (bool(cuerpo.get("error")) and not cuerpo.get("success"))
    return False


def registrar_bitacora(app):
    @app.before_request
    def _bitacora_antes():
        g.bitacora_antes = None
        if not _aplica() or not request.path.count("calificaciones"):
            return None
        try:
            alcance = _alcance_calificaciones()
            if alcance:
                conexion = get_connection()
                try:
                    g.bitacora_alcance = alcance
                    g.bitacora_antes = _leer_calificaciones(conexion.cursor(), alcance)
                finally:
                    conexion.close()
        except Exception as e:  # la bitácora nunca debe frenar la petición
            log.warning("Bitácora: no se pudo leer calificaciones previas: %s", e)
        return None

    @app.after_request
    def _bitacora_despues(respuesta):
        if not _aplica() or _respuesta_con_error(respuesta):
            return respuesta
        try:
            modulo, accion = _clasificar(request.method, request.path)
            va = request.view_args or {}
            entidad = ", ".join(f"{k}={v}" for k, v in va.items())[:80] or None
            conexion = get_connection()
            try:
                cursor = conexion.cursor()
                cambios = None
                if g.get("bitacora_antes") is not None:
                    despues = _leer_calificaciones(cursor, g.bitacora_alcance)
                    cambios = _diferencias(cursor, g.bitacora_antes, despues)
                cursor.execute(
                    "INSERT INTO tb_bitacora (fecha, usuario, nombre, rol, modulo, accion, metodo, ruta, entidad, estado, ip, detalle, cambios) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        ahora_mexico(),
                        (request.headers.get("X-Usuario") or "desconocido")[:100],
                        unquote(request.headers.get("X-Usuario-Nombre") or "")[:150] or None,
                        (request.headers.get("X-Usuario-Rol") or "")[:40] or None,
                        modulo, accion[:150], request.method, request.path[:255], entidad,
                        respuesta.status_code,
                        (request.headers.get("X-Usuario-IP") or request.remote_addr or "")[:45] or None,
                        _json(_datos_enviados()),
                        _json(cambios) if cambios else None,
                    ),
                )
                conexion.commit()
            finally:
                conexion.close()
        except Exception as e:
            log.warning("Bitácora: no se pudo registrar %s %s: %s", request.method, request.path, e)
        return respuesta
