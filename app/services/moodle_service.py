"""
Cliente de los web services REST de Moodle.

Configuración (.env de la API):
    MOODLE_URL    URL base de Moodle (https://moodle.ejemplo.com) o el endpoint completo .../webservice/rest/server.php
    MOODLE_TOKEN  Token del usuario de servicio. Sin token no se llama a Moodle.
    MOODLE_ROLE_ONLINE_ID  (opcional) rol de sistema "Estudiante Online" que se asigna al crear la cuenta.

Funciones de Moodle que debe tener autorizadas el servicio:
    core_user_create_users, core_user_get_users_by_field, core_user_update_users,
    enrol_manual_enrol_users, core_group_get_course_groups, core_group_create_groups,
    core_group_add_group_members, core_role_assign_roles (solo si se usa MOODLE_ROLE_ONLINE_ID)
  Para ver entregas y calificaciones de cada alumno (pestaña Actividades):
    core_course_get_contents, gradereport_user_get_grade_items, mod_assign_get_submissions
"""
import datetime
import json
import logging
import os
import re
import urllib.parse
import urllib.request

from dotenv import load_dotenv

load_dotenv()
log = logging.getLogger("api")

ROL_ESTUDIANTE = 5
_RUTA_REST = "/webservice/rest/server.php"


def _endpoint():
    url = (os.getenv("MOODLE_URL") or "").strip().rstrip("/")
    if not url:
        return ""
    return url if url.endswith(_RUTA_REST) else url + _RUTA_REST


def nombre_grupo_unidad(unidad):
    return f"Unidad_{int(unidad)}"


# Módulos que no son actividades del alumno (material de lectura, etiquetas, carpetas…)
_NO_ACTIVIDAD = {"label", "resource", "url", "page", "folder", "book", "imscp", "subsection", "qbank"}
_TIPOS = {"assign": "Tarea", "quiz": "Cuestionario", "forum": "Foro", "workshop": "Taller", "lesson": "Lección",
          "h5pactivity": "H5P", "glossary": "Glosario", "wiki": "Wiki", "choice": "Consulta", "feedback": "Encuesta",
          "data": "Base de datos", "lti": "Herramienta externa", "scorm": "SCORM"}
# "Unidad 3", "UNIDAD III", "Módulo 3", "Semana 3"… (número arábigo o romano hasta X)
_RE_UNIDAD = re.compile(r"(?:unidad|semana|m[oó]dulo|tema|bloque|parcial)\s*[:.#-]?\s*(\d+|[ivx]+)(?![a-z])", re.IGNORECASE)
_ROMANOS = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}


def _numero_unidad(texto):
    m = _RE_UNIDAD.search(texto or "")
    if not m:
        return None
    v = m.group(1).lower()
    return int(v) if v.isdigit() else _ROMANOS.get(v)


def _grupos_en_restriccion(nodo):
    """Ids de grupo que aparecen en el JSON de restricciones de una sección."""
    if isinstance(nodo, dict):
        ids = [nodo["id"]] if nodo.get("type") == "group" and nodo.get("id") else []
        for v in nodo.values():
            ids += _grupos_en_restriccion(v)
        return ids
    if isinstance(nodo, list):
        return [i for v in nodo for i in _grupos_en_restriccion(v)]
    return []


def _unidad_de_seccion(seccion, unidad_por_grupo):
    """Unidad a la que pertenece una sección: por su restricción de grupo Unidad_N, o por su nombre ("Unidad 3")."""
    try:
        restr = json.loads(seccion.get("availability") or "null")
    except (TypeError, ValueError):
        restr = None
    unidades = [unidad_por_grupo[g] for g in _grupos_en_restriccion(restr) if g in unidad_por_grupo]
    if unidades:
        return min(unidades)
    return _numero_unidad(seccion.get("name"))


def _fecha(epoch):
    return datetime.datetime.fromtimestamp(int(epoch)).isoformat(timespec="minutes") if epoch else None


def _hay_comentario(gi):
    """True si la calificación trae retroalimentación con texto (el HTML vacío de los editores no cuenta)."""
    if not gi or gi.get("gradeishidden"):
        return False
    texto = re.sub(r"<[^>]+>", " ", str(gi.get("feedback") or ""))
    texto = texto.replace("&nbsp;", " ").replace("\u00a0", " ")
    return bool(texto.strip())


def _num(v):
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return None


class MoodleService:
    @staticmethod
    def configurado():
        return bool(_endpoint() and (os.getenv("MOODLE_TOKEN") or "").strip())

    @staticmethod
    def _call(wsfunction, params=None):
        """Llama a un web service. Regresa (ok, datos | mensaje_de_error)."""
        if not MoodleService.configurado():
            return False, "Moodle no está configurado (MOODLE_URL / MOODLE_TOKEN)."
        payload = {"wstoken": os.getenv("MOODLE_TOKEN").strip(), "wsfunction": wsfunction, "moodlewsrestformat": "json"}
        payload.update(params or {})
        req = urllib.request.Request(_endpoint(), data=urllib.parse.urlencode(payload).encode("utf-8"), method="POST")
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
        req.add_header("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                cuerpo = resp.read().decode("utf-8")
            datos = json.loads(cuerpo) if cuerpo.strip() else None
        except Exception as e:
            log.warning("Moodle %s sin respuesta: %s", wsfunction, e)
            return False, f"Sin conexión con Moodle ({wsfunction})."
        if isinstance(datos, dict) and datos.get("exception"):
            log.warning("Moodle %s error: %s", wsfunction, datos)
            return False, f"{wsfunction}: {datos.get('message') or datos.get('errorcode')}"
        return True, datos

    # ------------------------------------------------------------ usuarios

    @staticmethod
    def buscar_usuario(username):
        ok, datos = MoodleService._call("core_user_get_users_by_field", {"field": "username", "values[0]": username})
        if ok and isinstance(datos, list) and datos:
            return datos[0]
        return None

    @staticmethod
    def crear_usuario(username, password, firstname, lastname, email=None):
        """Crea la cuenta o, si ya existe, regresa la existente y asegura el rol online. {'success', 'moodle_user_id', 'is_new', 'error'}"""
        username = username.lower().strip()
        existente = MoodleService.buscar_usuario(username)
        if existente:
            ok_rol, err_rol = MoodleService.asignar_rol_online(existente["id"])
            res = {"success": True, "moodle_user_id": existente["id"], "username": username, "is_new": False}
            if not ok_rol:
                res["aviso_rol"] = err_rol
            return res

        correo = (email or "").strip().lower() or f"{username}@btinteramericano.edu.mx"
        ok, datos = MoodleService._call("core_user_create_users", {
            "users[0][username]": username,
            "users[0][password]": password,
            "users[0][firstname]": (firstname or "Alumno").strip(),
            "users[0][lastname]": (lastname or "Online").strip(),
            "users[0][email]": correo,
            "users[0][auth]": "manual",
            "users[0][lang]": "es_mx",
        })
        if ok and isinstance(datos, list) and datos and "id" in datos[0]:
            ok_rol, err_rol = MoodleService.asignar_rol_online(datos[0]["id"])
            res = {"success": True, "moodle_user_id": datos[0]["id"], "username": username, "is_new": True}
            if not ok_rol:
                res["aviso_rol"] = err_rol
            return res
        return {"success": False, "moodle_user_id": None, "username": username, "error": datos if not ok else "Moodle no regresó el ID del usuario."}

    @staticmethod
    def asignar_rol_online(moodle_user_id):
        rol = (os.getenv("MOODLE_ROLE_ONLINE_ID") or "").strip()
        if not rol.isdigit():
            return True, None
        ok, datos = MoodleService._call("core_role_assign_roles", {
            "assignments[0][roleid]": int(rol), "assignments[0][userid]": moodle_user_id, "assignments[0][contextid]": 1,
        })
        if not ok:
            log.warning("Moodle: no se pudo asignar rol online %s al usuario %s: %s", rol, moodle_user_id, datos)
            return False, datos
        return True, None

    @staticmethod
    def suspender_usuario(moodle_user_id, suspender=True):
        return MoodleService._call("core_user_update_users", {
            "users[0][id]": moodle_user_id, "users[0][suspended]": 1 if suspender else 0,
        })

    # ------------------------------------------------------------ cursos y grupos

    @staticmethod
    def matricular_en_curso(moodle_user_id, course_id, role_id=ROL_ESTUDIANTE):
        """Matriculación manual (si ya está matriculado, Moodle no hace nada). Regresa (ok, error)."""
        if not moodle_user_id or not course_id:
            return False, "Falta el usuario o el curso de Moodle."
        ok, datos = MoodleService._call("enrol_manual_enrol_users", {
            "enrolments[0][roleid]": role_id,
            "enrolments[0][userid]": moodle_user_id,
            "enrolments[0][courseid]": course_id,
        })
        # Moodle inscribe y después intenta mandar el mensaje de bienvenida del curso; si ese correo falla
        # responde con error aunque la inscripción ya quedó. Se sigue: si no quedó, agregarlo al grupo fallará.
        if not ok and "Message was not sent" in str(datos):
            log.warning("Moodle: curso %s sin mensaje de bienvenida para el usuario %s; se continúa.", course_id, moodle_user_id)
            return True, None
        return ok, (None if ok else datos)

    @staticmethod
    def grupos_del_curso(course_id):
        ok, datos = MoodleService._call("core_group_get_course_groups", {"courseid": course_id})
        if not ok:
            return False, datos
        return True, {g.get("name"): g.get("id") for g in (datos or []) if isinstance(g, dict)}

    @staticmethod
    def asegurar_grupos_unidad(course_id, hasta_unidad, existentes=None):
        """Crea los grupos Unidad_1..Unidad_N que falten. Regresa (ok, {nombre: id} | error)."""
        if existentes is None:
            ok, existentes = MoodleService.grupos_del_curso(course_id)
            if not ok:
                return False, existentes
        grupos = dict(existentes)
        for u in range(1, int(hasta_unidad) + 1):
            nombre = nombre_grupo_unidad(u)
            if nombre in grupos:
                continue
            ok, datos = MoodleService._call("core_group_create_groups", {
                "groups[0][courseid]": course_id,
                "groups[0][name]": nombre,
                "groups[0][description]": f"Alumnos online con la unidad {u} pagada.",
            })
            if not ok or not (isinstance(datos, list) and datos and "id" in datos[0]):
                return False, datos if not ok else f"No se pudo crear el grupo {nombre}."
            grupos[nombre] = datos[0]["id"]
        return True, grupos

    @staticmethod
    def habilitar_unidad_en_curso(moodle_user_id, course_id, unidad, total_unidades=None):
        """
        Matricula al alumno en el curso y lo agrega a los grupos Unidad_1..Unidad_N (acumulativo),
        así ve cada sección de unidad restringida por grupo hasta la unidad N. Crea de una vez los grupos de
        todas las unidades del bloque (total_unidades) para poder restringir cada sección. Regresa (ok, error).
        """
        # Primero los grupos: así existen (y se pueden usar en las restricciones) aunque la inscripción falle.
        ok, grupos = MoodleService.asegurar_grupos_unidad(course_id, max(int(unidad), int(total_unidades or 0)))
        if not ok:
            return False, grupos
        ok, err = MoodleService.matricular_en_curso(moodle_user_id, course_id)
        if not ok:
            return False, err
        params = {}
        for i, u in enumerate(range(1, int(unidad) + 1)):
            params[f"members[{i}][groupid]"] = grupos[nombre_grupo_unidad(u)]
            params[f"members[{i}][userid]"] = moodle_user_id
        ok, datos = MoodleService._call("core_group_add_group_members", params)
        return ok, (None if ok else datos)

    # ------------------------------------------------------------ entregas y calificaciones

    @staticmethod
    def actividades_por_unidad(course_id, moodle_user_id):
        """
        Actividades del curso agrupadas por unidad, con la entrega y la calificación del alumno.
        La unidad de cada sección sale de su restricción por grupo (Unidad_N) o de su nombre ("Unidad 3").
        Regresa (ok, {"unidades": {n: [actividad]}, "sin_unidad": [actividad], "avisos": [...]} | error).
        """
        ok, secciones = MoodleService._call("core_course_get_contents", {"courseid": course_id})
        if not ok:
            return False, secciones
        ok_g, grupos = MoodleService.grupos_del_curso(course_id)
        unidad_por_grupo = {}
        if ok_g:
            for nombre, gid in grupos.items():
                m = re.fullmatch(r"Unidad_(\d+)", nombre or "")
                if m:
                    unidad_por_grupo[gid] = int(m.group(1))

        avisos = []
        # Calificaciones del alumno por actividad (cmid)
        notas = {}
        ok_n, datos = MoodleService._call("gradereport_user_get_grade_items", {"courseid": course_id, "userid": moodle_user_id})
        if ok_n:
            for ug in (datos or {}).get("usergrades") or []:
                for gi in ug.get("gradeitems") or []:
                    if gi.get("cmid"):
                        notas[int(gi["cmid"])] = gi
        else:
            avisos.append(f"Calificaciones: {datos}")

        actividades, asignaciones = [], {}
        for s in secciones or []:
            unidad = _unidad_de_seccion(s, unidad_por_grupo)
            for m in s.get("modules") or []:
                if m.get("modname") in _NO_ACTIVIDAD or m.get("deletioninprogress"):
                    continue
                gi = notas.get(int(m["id"])) or {}
                act = {
                    "unidad": unidad, "seccion": s.get("name"), "cmid": m["id"], "nombre": m.get("name"),
                    "tipo": _TIPOS.get(m.get("modname"), m.get("modname")), "url": m.get("url"),
                    "visible": bool(m.get("visible", 1)),
                    "entrega": None, "fecha_entrega": None,
                    "calificacion": _num(gi.get("graderaw")), "calificacion_max": _num(gi.get("grademax")),
                    "calificacion_txt": gi.get("gradeformatted") if gi.get("graderaw") is not None else None,
                    "fecha_calificacion": _fecha(gi.get("gradedategraded")),
                    # Solo si hay comentario del profesor (el texto no se manda); no cuenta si la calificación está oculta
                    "tiene_comentarios": _hay_comentario(gi),
                }
                if m.get("modname") == "assign" and m.get("instance"):
                    asignaciones[int(m["instance"])] = act
                actividades.append(act)

        # Entregas de las tareas: una sola llamada por curso
        if asignaciones:
            params = {f"assignmentids[{i}]": a for i, a in enumerate(asignaciones)}
            ok_e, datos = MoodleService._call("mod_assign_get_submissions", params)
            if ok_e:
                for a in (datos or {}).get("assignments") or []:
                    act = asignaciones.get(int(a.get("assignmentid") or 0))
                    if not act:
                        continue
                    act["entrega"] = "SIN_ENTREGAR"
                    for sub in a.get("submissions") or []:
                        if int(sub.get("userid") or 0) != int(moodle_user_id):
                            continue
                        estado = sub.get("status")
                        act["entrega"] = {"submitted": "ENTREGADA", "draft": "BORRADOR"}.get(estado, "SIN_ENTREGAR")
                        if act["entrega"] != "SIN_ENTREGAR":
                            act["fecha_entrega"] = _fecha(sub.get("timemodified"))
            else:
                avisos.append(f"Entregas: {datos}")

        unidades, sin_unidad = {}, []
        for act in actividades:
            (unidades.setdefault(act["unidad"], []) if act["unidad"] else sin_unidad).append(act)
        return True, {"unidades": unidades, "sin_unidad": sin_unidad, "avisos": avisos}
