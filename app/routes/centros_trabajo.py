from flask import Blueprint, jsonify, request
from app.services.centros_trabajo_service import CentrosTrabajoService
from app.utils.seguridad import error_interno, usuario_solicitante

centros_trabajo_bp = Blueprint("centros_trabajo", __name__)


@centros_trabajo_bp.route("/centroTrabajo", methods=["GET"])
def get_centro_trabajo():
    """
    Get centro trabajo
    ---
    parameters:
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            clave:
              type: string
            nombre:
              type: string
    responses:
      200:
        description: Operación exitosa
      500:
        description: Error interno del servidor
    """
    try:
        return jsonify(CentrosTrabajoService.get_centros_trabajo())
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@centros_trabajo_bp.route("/centroTrabajo/<int:id_cct>", methods=["GET"])
def get_centro_trabajo_by_id(id_cct):
    """
    Get centro trabajo by id
    ---
    parameters:
      - name: id_cct
        in: path
        type: integer
        required: true
        description: Parámetro id_cct
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            clave:
              type: string
            nombre:
              type: string
    responses:
      200:
        description: Operación exitosa
      500:
        description: Error interno del servidor
    """
    try:
        cct = CentrosTrabajoService.get_by_id(id_cct)
        if not cct:
            return jsonify({"error": "Centro de trabajo no encontrado"}), 404
        return jsonify(cct)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@centros_trabajo_bp.route("/createCentroTrabajo", methods=["POST"])
def create_centro_trabajo():
    """
    Create centro trabajo
    ---
    parameters:
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            clave:
              type: string
            nombre:
              type: string
    responses:
      200:
        description: Operación exitosa
      500:
        description: Error interno del servidor
    """
    try:
        data = request.get_json(silent=True) or {}
        resultado, estado = CentrosTrabajoService.create_centro_trabajo(data, usuario_solicitante())
        return jsonify(resultado), estado
    except Exception as e:
        return error_interno(e, "crear centro de trabajo")


@centros_trabajo_bp.route("/centroTrabajo/<int:id_cct>", methods=["PUT"])
def update_centro_trabajo(id_cct):
    """
    Editar centro de trabajo (clave, nombre, dirección, teléfono, correo, programa, tipo de periodo)
    ---
    parameters:
      - {name: id_cct, in: path, type: integer, required: true}
      - {name: body, in: body, required: true, schema: {type: object}}
    responses:
      200: {description: Actualizado}
      400: {description: Datos inválidos}
      404: {description: No existe}
    """
    try:
        data = request.get_json(silent=True) or {}
        resultado, estado = CentrosTrabajoService.update_centro_trabajo(id_cct, data, usuario_solicitante())
        return jsonify(resultado), estado
    except Exception as e:
        return error_interno(e, "editar centro de trabajo")


@centros_trabajo_bp.route("/centroTrabajo/catalogos", methods=["GET"])
def catalogos_centro_trabajo():
    """Programas y tipos de periodo para el formulario de centros de trabajo."""
    try:
        return jsonify({"success": True, "data": CentrosTrabajoService.catalogos()})
    except Exception as e:
        return error_interno(e, "catalogos centro de trabajo")
