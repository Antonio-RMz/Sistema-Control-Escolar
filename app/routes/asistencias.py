import os
from flask import Blueprint, request, jsonify
from app.services.asistencias_service import AsistenciasService

asistencias_bp = Blueprint("asistencias", __name__)

ALLOWED_EXTENSIONS = {"xlsx", "xls"}

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

@asistencias_bp.route("/asistencias/upload", methods=["POST"])
def upload_asistencias():
    """
    Upload asistencias
    ---
    responses:
      200:
        description: Operación exitosa
      500:
        description: Error interno del servidor
    """
    try:
        # Verificar si el archivo está en la petición
        if "file" not in request.files:
            return jsonify({"error": "No se envió ningún archivo bajo la clave 'file'"}), 400
        
        file = request.files["file"]
        
        # Si el usuario no selecciona un archivo, el navegador puede enviar un archivo vacío sin nombre
        if file.filename == "":
            return jsonify({"error": "No se seleccionó ningún archivo"}), 400
        
        if not file or not allowed_file(file.filename):
            return jsonify({"error": "Formato de archivo no permitido. Solo se aceptan archivos Excel (.xlsx, .xls)"}), 400
        
        import datetime
        from werkzeug.utils import secure_filename
        
        # Formatear el nombre del archivo: YYYYMMDD_HHMMSS_nombre_original.xlsx
        now = datetime.datetime.now()
        timestamp = now.strftime("%Y%m%d_%H%M%S")
        original_name = secure_filename(file.filename)
        if not original_name:
            original_name = "archivo_biometrico.xlsx"
            
        filename = f"{timestamp}_{original_name}"
        
        # Directorio de almacenamiento
        upload_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "uploads")
        os.makedirs(upload_dir, exist_ok=True)
        
        file_path = os.path.join(upload_dir, filename)
        file.save(file_path)
        
        # Procesar e importar el archivo recién guardado
        resumen = {}
        with open(file_path, "rb") as f:
            AsistenciasService.procesar_excel(f, resumen)

        # Si no se guardó ningún día, el import no sirvió: decirlo en vez de responder "éxito"
        if not resumen.get("registros"):
            if not resumen.get("ids_leidos"):
                motivo = (f"No se encontró ningún bloque 'ID:' en la hoja '{resumen.get('hoja')}'. "
                          "Exporta el 'Reporte de Asistencia' (eventos) del biométrico.")
            elif not resumen.get("docentes") and not resumen.get("personal"):
                motivo = ("Ningún ID del biométrico está ligado a un docente o personal. "
                          "Captura el ID biométrico en el docente.")
            else:
                motivo = (f"Los docentes encontrados no tienen clases registradas en el periodo "
                          f"{resumen.get('periodo')}.")
            return jsonify({
                "error": f"No se guardó ninguna asistencia. {motivo}",
                "filename": filename,
                **resumen
            }), 422

        return jsonify({
            "mensaje": "Archivo recibido y procesado correctamente",
            "filename": filename,
            **resumen
        }), 200
        
    except ValueError as ve:
        return jsonify({"error": str(ve)}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@asistencias_bp.route("/asistencias", methods=["GET"])
def get_asistencias():
    """
    Get asistencias
    ---
    parameters:
      - name: fecha_inicio
        in: query
        type: string
        required: false
        description: Parámetro fecha_inicio
      - name: fecha_fin
        in: query
        type: string
        required: false
        description: Parámetro fecha_fin
      - name: id_docente
        in: query
        type: string
        required: false
        description: Parámetro id_docente
    responses:
      200:
        description: Operación exitosa
      500:
        description: Error interno del servidor
    """
    try:
        fecha_inicio = request.args.get("fecha_inicio")
        fecha_fin = request.args.get("fecha_fin")
        id_docente = request.args.get("id_docente")
        
        if not fecha_inicio or not fecha_fin:
            return jsonify({"error": "Faltan parámetros fecha_inicio o fecha_fin"}), 400
            
        resultado = AsistenciasService.get_asistencias(fecha_inicio, fecha_fin, id_docente)
        
        import datetime
        import decimal
        for r in resultado:
            for k, v in list(r.items()):
                if isinstance(v, (datetime.timedelta, datetime.date, datetime.datetime)):
                    r[k] = str(v)
                elif isinstance(v, decimal.Decimal):
                    r[k] = float(v)
                    
        return jsonify(resultado)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@asistencias_bp.route("/asistencias/detalle_docente", methods=["GET"])
def get_detalle_asistencia_docente():
    """
    Detalle de asistencia de un docente en un día: sus clases con la hora de llegada y salida de cada una
    ---
    parameters:
      - name: id_docente
        in: query
        type: integer
        required: true
      - name: fecha
        in: query
        type: string
        required: true
        description: YYYY-MM-DD
    responses:
      200:
        description: Operación exitosa
      400:
        description: Parámetros faltantes o inválidos
      500:
        description: Error interno del servidor
    """
    try:
        id_docente = request.args.get("id_docente")
        fecha = request.args.get("fecha")
        if not id_docente or not fecha:
            return jsonify({"error": "Faltan parámetros id_docente o fecha"}), 400
        return jsonify(AsistenciasService.get_detalle_asistencia_docente(id_docente, fecha))
    except ValueError as ve:
        return jsonify({"error": str(ve)}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@asistencias_bp.route("/clear_asistencias", methods=["DELETE"])
def clear_asistencias():
    """
    Clear asistencias
    ---
    parameters:
      - name: id_materia
        in: query
        type: string
        required: false
        description: Parámetro id_materia
      - name: id_docente
        in: query
        type: string
        required: false
        description: Parámetro id_docente
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            id_grupo:
              type: string
            id_materia:
              type: string
            id_docente:
              type: string
    responses:
      200:
        description: Operación exitosa
      500:
        description: Error interno del servidor
    """
    from app.config.conexion import get_connection
    import pymysql
    conexion = get_connection()
    cursor = conexion.cursor()
    try:
        cursor.execute("DELETE FROM tb_asistencias_docentes")
        conexion.commit()
        return jsonify({"success": True, "message": "Datos de asistencia limpiados correctamente."})
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        cursor.close()
        conexion.close()


@asistencias_bp.route("/asistencias/alumnos/grupo/<int:id_grupo>", methods=["GET"])
def get_asistencias_alumnos_grupo(id_grupo):
    """
    Get asistencias alumnos grupo
    ---
    parameters:
      - name: id_grupo
        in: path
        type: integer
        required: true
        description: Parámetro id_grupo
      - name: id_materia
        in: query
        type: string
        required: false
        description: Parámetro id_materia
      - name: id_docente
        in: query
        type: string
        required: false
        description: Parámetro id_docente
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            id_grupo:
              type: string
            id_materia:
              type: string
            id_docente:
              type: string
            asistencias:
              type: string
            id_alumno:
              type: string
    responses:
      200:
        description: Operación exitosa
      500:
        description: Error interno del servidor
    """
    try:
        id_materia = request.args.get("id_materia", type=int)
        id_docente = request.args.get("id_docente", type=int)
        from app.services.asistencias_alumnos_service import AsistenciasAlumnosService
        resultado = AsistenciasAlumnosService.get_asistencias_grupo(id_grupo, id_materia, id_docente)
        return jsonify(resultado)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@asistencias_bp.route("/asistencias/alumnos/guardar", methods=["POST"])
def guardar_asistencias_alumnos():
    """
    Guardar asistencias alumnos
    ---
    parameters:
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            id_grupo:
              type: string
            id_materia:
              type: string
            id_docente:
              type: string
            asistencias:
              type: string
            id_alumno:
              type: string
            fecha_inicio:
              type: string
            fecha_fin:
              type: string
            motivo:
              type: string
    responses:
      200:
        description: Operación exitosa
      500:
        description: Error interno del servidor
    """
    try:
        data = request.json
        id_grupo = data.get("id_grupo")
        raw_materia = data.get("id_materia")
        id_materia = None
        if raw_materia is not None and str(raw_materia).lower() != 'general':
            try:
                id_materia = int(raw_materia)
            except (ValueError, TypeError):
                id_materia = None
        id_docente = int(data.get("id_docente")) if data.get("id_docente") is not None else None
        asistencias_list = data.get("asistencias", [])
        
        if not id_grupo:
            return jsonify({"error": "Falta el parámetro id_grupo"}), 400
            
        from app.services.asistencias_alumnos_service import AsistenciasAlumnosService
        resultado = AsistenciasAlumnosService.guardar_asistencias(id_grupo, asistencias_list, id_materia, id_docente)
        if isinstance(resultado, tuple):
            return jsonify(resultado[0]), resultado[1]
        return jsonify(resultado)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@asistencias_bp.route("/asistencias/alumnos/dia-especial", methods=["POST"])
def guardar_dia_especial_grupo():
    """
    Marca un día del calendario del grupo como INHABIL, SUSPENSION (motivo obligatorio) o EN_LINEA.
    Con tipo vacío o NORMAL quita la marca. aplicar_plantel=true lo aplica a todos los grupos
    activos del mismo plantel cuyo calendario incluye la fecha.
    ---
    parameters:
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            id_grupo:
              type: integer
            fecha:
              type: string
            tipo:
              type: string
            motivo:
              type: string
            registrado_por:
              type: string
            aplicar_plantel:
              type: boolean
    responses:
      200:
        description: Operación exitosa
      400:
        description: Datos inválidos
    """
    try:
        data = request.json or {}
        id_grupo = data.get("id_grupo")
        fecha = data.get("fecha")
        if not id_grupo or not fecha:
            return jsonify({"error": "id_grupo y fecha son requeridos"}), 400
        from app.services.asistencias_alumnos_service import AsistenciasAlumnosService
        resultado = AsistenciasAlumnosService.guardar_dia_especial(
            int(id_grupo), fecha, data.get("tipo"), data.get("motivo"),
            data.get("registrado_por"), bool(data.get("aplicar_plantel")),
        )
        if isinstance(resultado, tuple):
            return jsonify(resultado[0]), resultado[1]
        return jsonify(resultado)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@asistencias_bp.route("/asistencias/alumnos/reabrir", methods=["POST"])
def reabrir_asistencias_alumnos():
    """
    Reabrir permiso de pase de lista para docente
    """
    try:
        data = request.json or {}
        id_grupo = data.get("id_grupo")
        fecha = data.get("fecha")
        id_materia = data.get("id_materia")
        autorizado_por = data.get("autorizado_por")
        habilitar = data.get("habilitar", True)

        if not id_grupo or not fecha:
            return jsonify({"error": "id_grupo y fecha son requeridos"}), 400

        from app.services.asistencias_alumnos_service import AsistenciasAlumnosService
        resultado = AsistenciasAlumnosService.reabrir_pase(id_grupo, fecha, id_materia, autorizado_por, habilitar)
        return jsonify(resultado)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@asistencias_bp.route("/asistencias/alumnos/justificar", methods=["POST"])
def justificar_falta_alumno():
    """
    Justificar falta alumno
    ---
    parameters:
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            id_alumno:
              type: string
            fecha_inicio:
              type: string
            fecha_fin:
              type: string
            motivo:
              type: string
    responses:
      200:
        description: Operación exitosa
      500:
        description: Error interno del servidor
    """
    try:
        data = request.json
        id_alumno = data.get("id_alumno")
        fecha_inicio = data.get("fecha_inicio")
        fecha_fin = data.get("fecha_fin")
        motivo = data.get("motivo")
        
        if not id_alumno or not fecha_inicio or not fecha_fin:
            return jsonify({"error": "Faltan parámetros requeridos (id_alumno, fecha_inicio, fecha_fin)"}), 400
            
        from app.services.justificaciones_service import JustificacionesService
        resultado = JustificacionesService.crear_justificacion(id_alumno, fecha_inicio, fecha_fin, motivo)
        return jsonify(resultado)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@asistencias_bp.route("/asistencias/alumnos/hoy", methods=["GET"])
def get_asistencias_hoy():
    """
    Get asistencias hoy
    ---
    responses:
      200:
        description: Operación exitosa
      500:
        description: Error interno del servidor
    """
    from app.config.conexion import get_connection
    import datetime
    conexion = get_connection()
    cursor = conexion.cursor()
    try:
        hoy = datetime.date.today().strftime("%Y-%m-%d")
        cursor.execute("SELECT DISTINCT id_grupo FROM tb_asistencias_alumnos WHERE fecha = %s", (hoy,))
        rows = cursor.fetchall()
        grupo_ids = [r['id_grupo'] for r in rows if r.get('id_grupo') is not None]
        return jsonify(grupo_ids)
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        cursor.close()
        conexion.close()


@asistencias_bp.route("/asistencias/personal", methods=["GET"])
def get_asistencias_personal():
    """
    Get staff (personal) attendance logs and hours totals
    """
    try:
        fecha_inicio = request.args.get("fecha_inicio")
        fecha_fin = request.args.get("fecha_fin")
        id_personal = request.args.get("id_personal")
        
        if not fecha_inicio or not fecha_fin:
            return jsonify({"error": "Faltan parámetros fecha_inicio o fecha_fin"}), 400
            
        resultado = AsistenciasService.get_asistencias_personal(fecha_inicio, fecha_fin, id_personal)
        
        import datetime
        import decimal
        # Convert daily logs
        for r in resultado["asistencias"]:
            for k, v in list(r.items()):
                if isinstance(v, (datetime.timedelta, datetime.date, datetime.datetime)):
                    r[k] = str(v)
                elif isinstance(v, decimal.Decimal):
                    r[k] = float(v)
                    
        # Convert summaries
        for r in resultado["resumen"]:
            for k, v in list(r.items()):
                if isinstance(v, (datetime.timedelta, datetime.date, datetime.datetime)):
                    r[k] = str(v)
                elif isinstance(v, decimal.Decimal):
                    r[k] = float(v)

        return jsonify(resultado)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@asistencias_bp.route("/clear_asistencias_personal", methods=["DELETE"])
def clear_asistencias_personal():
    """
    Clear all staff attendance logs
    """
    from app.config.conexion import get_connection
    conexion = get_connection()
    cursor = conexion.cursor()
    try:
        cursor.execute("DELETE FROM tb_asistencias_personal")
        conexion.commit()
        return jsonify({"success": True, "message": "Datos de asistencia de personal limpiados correctamente."})
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        cursor.close()
        conexion.close()


@asistencias_bp.route("/reportes/asistencias/grupo/<int:id_grupo>", methods=["GET"])
def get_reporte_grupo(id_grupo):
    """
    Reporte estadístico de asistencias para un grupo
    """
    try:
        from app.services.asistencias_alumnos_service import AsistenciasAlumnosService
        resultado = AsistenciasAlumnosService.get_reporte_grupo(id_grupo)
        if isinstance(resultado, tuple):
            return jsonify(resultado[0]), resultado[1]
        return jsonify(resultado)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@asistencias_bp.route("/reportes/asistencias/bti/grupo/<int:id_grupo>", methods=["GET"])
def get_reporte_bti_grupo(id_grupo):
    """
    Reporte estadístico BTI del grupo (unidad = día): resumen, cobertura del pase de lista y
    estadísticas por alumno. Filtros opcionales: ?desde=AAAA-MM-DD&hasta=AAAA-MM-DD
    """
    try:
        from app.services.reportes_asistencias_bti_service import ReportesAsistenciasBtiService
        resultado = ReportesAsistenciasBtiService.get_reporte_grupo(
            id_grupo, request.args.get("desde"), request.args.get("hasta"), request.args.get("parcial")
        )
        if isinstance(resultado, tuple):
            return jsonify(resultado[0]), resultado[1]
        return jsonify(resultado)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@asistencias_bp.route("/reportes/asistencias/bti/grupo/<int:id_grupo>/excel", methods=["GET"])
def get_reporte_bti_grupo_excel(id_grupo):
    """
    Reporte BTI del grupo en Excel (.xlsx): resumen, alumnos, por día y faltas/justificantes.
    Mismos filtros que el reporte: ?desde&hasta o ?parcial=1..3
    """
    try:
        from flask import Response
        from app.services.reportes_asistencias_bti_service import ReportesAsistenciasBtiService
        resultado = ReportesAsistenciasBtiService.excel_grupo(
            id_grupo, request.args.get("desde"), request.args.get("hasta"), request.args.get("parcial")
        )
        if isinstance(resultado[0], dict):
            return jsonify(resultado[0]), resultado[1]
        datos, nombre = resultado
        return Response(datos, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{nombre}"'})
    except Exception as e:
        from app.utils.seguridad import error_interno
        return error_interno(e, "excel reporte asistencias BTI")


@asistencias_bp.route("/reportes/asistencias/bti/grupo/<int:id_grupo>/alumno/<int:id_alumno>", methods=["GET"])
def get_reporte_bti_alumno(id_grupo, id_alumno):
    """
    Reporte BTI de un alumno: resumen de boleta (asistencias, faltas y justificadas), faltas
    con fecha de justificación e historial diario (incluye días sin pase de lista).
    """
    try:
        from app.services.reportes_asistencias_bti_service import ReportesAsistenciasBtiService
        resultado = ReportesAsistenciasBtiService.get_reporte_alumno(
            id_grupo, id_alumno, request.args.get("desde"), request.args.get("hasta"), request.args.get("parcial")
        )
        if isinstance(resultado, tuple):
            return jsonify(resultado[0]), resultado[1]
        return jsonify(resultado)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@asistencias_bp.route("/reportes/asistencias/grupo/<int:id_grupo>/alumno/<int:id_alumno>", methods=["GET"])
def get_historial_alumno(id_grupo, id_alumno):
    """
    Historial detallado cronológico de asistencias para un alumno en un grupo
    """
    try:
        from app.services.asistencias_alumnos_service import AsistenciasAlumnosService
        resultado = AsistenciasAlumnosService.get_historial_alumno(id_grupo, id_alumno)
        if isinstance(resultado, tuple):
            return jsonify(resultado[0]), resultado[1]
        return jsonify(resultado)
    except Exception as e:
        return jsonify({"error": str(e)}), 500
