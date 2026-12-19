from flask import Blueprint, jsonify, request
from app.services.calificaciones_service import CalificacionesService

calificaciones_bp = Blueprint("calificaciones", __name__)

@calificaciones_bp.route("/alumnos/<int:idAlumno>/kardex", methods=["GET"])
@calificaciones_bp.route("/calificaciones/kardex/<int:idAlumno>", methods=["GET"])
def get_kardex(idAlumno):
    """
    Get kardex
    ---
    parameters:
      - name: idAlumno
        in: path
        type: integer
        required: true
        description: Parámetro idAlumno
      - name: id_materia
        in: query
        type: string
        required: false
        description: Parámetro id_materia
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            calificaciones:
              type: string
            user:
              type: string
    responses:
      200:
        description: Operación exitosa
      500:
        description: Error interno del servidor
    """
    try:
        resultado = CalificacionesService.get_kardex_alumno(idAlumno)
        if "error" in resultado:
            return jsonify(resultado), 404 if resultado["error"] == "Alumno no encontrado" else 500
        return jsonify({"success": True, "data": resultado})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@calificaciones_bp.route("/alumnos/<int:idAlumno>/calificaciones", methods=["POST"])
@calificaciones_bp.route("/calificaciones/alumno/<int:idAlumno>", methods=["POST"])
def save_calificaciones(idAlumno):
    """
    Save calificaciones
    ---
    parameters:
      - name: idAlumno
        in: path
        type: integer
        required: true
        description: Parámetro idAlumno
      - name: id_materia
        in: query
        type: string
        required: false
        description: Parámetro id_materia
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            calificaciones:
              type: string
            user:
              type: string
    responses:
      200:
        description: Operación exitosa
      500:
        description: Error interno del servidor
    """
    try:
        data = request.json or {}
        calificaciones = data.get("calificaciones") or (data if isinstance(data, list) else [])
        user = data.get("user", "SISTEMA") if isinstance(data, dict) else "SISTEMA"

        resultado = CalificacionesService.guardar_calificaciones_alumno(idAlumno, calificaciones, user)
        if not resultado or "error" in resultado:
            return jsonify(resultado or {"error": "Error desconocido al procesar las calificaciones"}), 500
        return jsonify(resultado)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@calificaciones_bp.route("/grupos/<int:idGrupo>/calificaciones-materia", methods=["GET"])
def get_calificaciones_grupo_materia(idGrupo):
    """
    Get calificaciones grupo materia
    ---
    parameters:
      - name: idGrupo
        in: path
        type: integer
        required: true
        description: Parámetro idGrupo
      - name: id_materia
        in: query
        type: string
        required: false
        description: Parámetro id_materia
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            calificaciones:
              type: string
            user:
              type: string
    responses:
      200:
        description: Operación exitosa
      500:
        description: Error interno del servidor
    """
    try:
        id_materia = request.args.get("id_materia")
        id_docente = request.args.get("id_docente")
        rol = request.args.get("rol")
        resultado = CalificacionesService.get_calificaciones_grupo_materia(idGrupo, id_materia, id_docente, rol)
        if "error" in resultado:
            return jsonify(resultado), 500
        return jsonify({"success": True, "data": resultado})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@calificaciones_bp.route("/grupos/<int:idGrupo>/calificaciones-materia/<int:idMateria>", methods=["POST"])
def save_calificaciones_grupo_materia(idGrupo, idMateria):
    """
    Save calificaciones grupo materia
    ---
    parameters:
      - name: idGrupo
        in: path
        type: integer
        required: true
        description: Parámetro idGrupo
      - name: idMateria
        in: path
        type: integer
        required: true
        description: Parámetro idMateria
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            calificaciones:
              type: string
            user:
              type: string
    responses:
      200:
        description: Operación exitosa
      500:
        description: Error interno del servidor
    """
    try:
        data = request.json or {}
        calificaciones = data.get("calificaciones") or (data if isinstance(data, list) else [])
        user = data.get("user", "SISTEMA") if isinstance(data, dict) else "SISTEMA"
        id_docente = data.get("id_docente")
        rol = data.get("rol")
        finalizar = data.get("finalizar", False)
        # BTI: conceptos con porcentaje del parcial abierto {periodo, conceptos, puntajes}
        criterios = data.get("criterios") if isinstance(data, dict) else None

        resultado = CalificacionesService.guardar_calificaciones_grupo_materia(
            idGrupo, idMateria, calificaciones, user, id_docente=id_docente, rol=rol, finalizar=finalizar,
            criterios=criterios if isinstance(criterios, dict) else None
        )
        if not resultado or "error" in resultado:
            return jsonify(resultado or {"error": "Error desconocido al procesar las calificaciones"}), 500
        return jsonify(resultado)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@calificaciones_bp.route("/grupos/<int:idGrupo>/calificaciones-materia/<int:idMateria>/detalle-periodo", methods=["GET"])
def get_detalle_periodo(idGrupo, idMateria):
    """Conceptos, puntajes y observaciones capturados en un periodo (solo lectura, para la administración)."""
    try:
        resultado = CalificacionesService.get_detalle_periodo(idGrupo, idMateria, request.args.get("periodo"))
        if "error" in resultado:
            return jsonify(resultado), 400
        return jsonify({"success": True, "data": resultado})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@calificaciones_bp.route("/grupos/<int:idGrupo>/check-captura-permission/<int:idMateria>", methods=["GET"])
def check_captura_permission(idGrupo, idMateria):
    try:
        id_docente = request.args.get("id_docente")
        rol = request.args.get("rol")
        resultado = CalificacionesService.check_captura_permission(idGrupo, idMateria, id_docente, rol)
        return jsonify(resultado)
    except Exception as e:
        return jsonify({"error": str(e), "allowed": False}), 500


@calificaciones_bp.route("/grupos/<int:idGrupo>/asistencias-semestre", methods=["GET"])
def get_asistencias_grupo_semestre(idGrupo):
    try:
        id_nivel = request.args.get("id_nivel_academico")
        parcial = request.args.get("parcial")
        if parcial:
            # BTI: asistencias de un parcial (1, 2 o 3)
            if parcial not in ("1", "2", "3"):
                return jsonify({"error": "El parcial debe ser 1, 2 o 3."}), 400
            resultado = CalificacionesService.get_asistencias_grupo_parcial(idGrupo, id_nivel, int(parcial))
        else:
            resultado = CalificacionesService.get_asistencias_grupo_semestre(idGrupo, id_nivel)
        if "error" in resultado:
            return jsonify(resultado), 404 if resultado["error"] == "Grupo no encontrado" else 500
        return jsonify(resultado), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@calificaciones_bp.route("/grupos/<int:idGrupo>/asistencias-semestre", methods=["POST"])
def save_asistencias_grupo_semestre(idGrupo):
    try:
        body = request.get_json(silent=True) or {}
        id_nivel = body.get("id_nivel_academico")
        asistencias = body.get("asistencias") or []
        user = body.get("user") or "SISTEMA"

        # Asistencias: enteros >= 0 y nunca más que las clases impartidas
        def entero(v):
            if v is None or str(v).strip() == "":
                return None
            n = int(str(v).strip())  # ValueError si no es entero
            if n < 0:
                raise ValueError("negativo")
            return n
        for item in asistencias:
            try:
                tot = entero(item.get("total_asistencias"))
                asist = entero(item.get("asistencias"))
            except (ValueError, TypeError):
                return jsonify({"error": "Las clases y asistencias deben ser números enteros mayores o iguales a 0."}), 400
            if asist is not None and (tot is None or asist > tot):
                return jsonify({"error": f"Alumno {item.get('idAlumno')}: las asistencias no pueden ser más que las clases impartidas."}), 400

        parcial = body.get("parcial")
        if parcial not in (None, ""):
            # BTI: se guarda el parcial y se recalcula el total del semestre (P1 + P2 + P3)
            if str(parcial) not in ("1", "2", "3"):
                return jsonify({"error": "El parcial debe ser 1, 2 o 3."}), 400
            if not id_nivel:
                return jsonify({"error": "Falta el semestre (id_nivel_academico)."}), 400
            resultado = CalificacionesService.guardar_asistencias_grupo_parcial(idGrupo, id_nivel, int(parcial), asistencias, user)
        else:
            resultado = CalificacionesService.guardar_asistencias_grupo_semestre(idGrupo, id_nivel, asistencias, user)
        if "error" in resultado:
            return jsonify(resultado), 404 if resultado["error"] == "Grupo no encontrado" else 500
        return jsonify(resultado), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500

