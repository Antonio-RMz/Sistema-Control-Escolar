from flask import Blueprint, Response, jsonify, request

from app.services.nomina_docentes_service import NominaDocentesService
from app.utils.seguridad import error_interno

nomina_docentes_bp = Blueprint("nomina_docentes", __name__)


def _usuario():
    return (request.headers.get("X-Usuario") or "")[:100] or None


@nomina_docentes_bp.route("/nomina-docentes", methods=["GET"])
def get_nomina():
    """
    Nómina de docentes del periodo con horas reales del biométrico (BGNE y BTI), tarifas, EXTRA y GAST
    ---
    parameters:
      - {name: fecha_inicio, in: query, type: string, required: true, description: AAAA-MM-DD}
      - {name: fecha_fin, in: query, type: string, required: true, description: AAAA-MM-DD}
    responses:
      200: {description: Operación exitosa}
      400: {description: Fechas inválidas o falta el script de la base}
    """
    try:
        return jsonify(NominaDocentesService.calcular(request.args.get("fecha_inicio"), request.args.get("fecha_fin")))
    except ValueError as ve:
        return jsonify({"error": str(ve)}), 400
    except Exception as e:
        return error_interno(e, "nomina docentes")


@nomina_docentes_bp.route("/nomina-docentes/excel", methods=["GET"])
def get_nomina_excel():
    """
    Nómina de docentes del periodo en Excel (.xlsx)
    ---
    parameters:
      - {name: fecha_inicio, in: query, type: string, required: true}
      - {name: fecha_fin, in: query, type: string, required: true}
    responses:
      200: {description: Archivo xlsx}
    """
    try:
        datos, nombre = NominaDocentesService.excel(request.args.get("fecha_inicio"), request.args.get("fecha_fin"))
        return Response(datos, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{nombre}"'})
    except ValueError as ve:
        return jsonify({"error": str(ve)}), 400
    except Exception as e:
        return error_interno(e, "excel nomina docentes")


@nomina_docentes_bp.route("/nomina-docentes/tarifas/<int:id_docente>", methods=["PUT"])
def put_tarifa(id_docente):
    """
    Tarifa por hora del docente (una sola para BGNE y BTI)
    ---
    parameters:
      - {name: body, in: body, required: true, schema: {type: object, properties: {tarifa: {type: number}}}}
    responses:
      200: {description: Guardado}
    """
    try:
        return jsonify(NominaDocentesService.guardar_tarifa(id_docente, request.get_json(silent=True) or {}, _usuario()))
    except ValueError as ve:
        return jsonify({"error": str(ve)}), 400
    except LookupError as le:
        return jsonify({"error": str(le)}), 404
    except Exception as e:
        return error_interno(e, "tarifas docente")


@nomina_docentes_bp.route("/nomina-docentes/ajustes/<int:id_docente>", methods=["PUT"])
def put_ajuste(id_docente):
    """
    EXTRA y GAST del docente en un periodo
    ---
    parameters:
      - {name: body, in: body, required: true, schema: {type: object, properties: {fecha_inicio: {type: string}, fecha_fin: {type: string}, extra: {type: number}, gastos: {type: number}, nota: {type: string}}}}
    responses:
      200: {description: Guardado}
    """
    try:
        return jsonify(NominaDocentesService.guardar_ajuste(id_docente, request.get_json(silent=True) or {}, _usuario()))
    except ValueError as ve:
        return jsonify({"error": str(ve)}), 400
    except LookupError as le:
        return jsonify({"error": str(le)}), 404
    except Exception as e:
        return error_interno(e, "ajuste nomina docente")
