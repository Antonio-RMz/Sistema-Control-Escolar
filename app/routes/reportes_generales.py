"""Reportes generales del módulo Reportes de SIGEA (ver app/services/reportes_service.py)."""
from flask import Blueprint, Response, jsonify, request

from app.services.reportes_service import ReportesService
from app.utils.seguridad import error_interno

reportes_generales_bp = Blueprint("reportes_generales", __name__)


@reportes_generales_bp.route("/reportes/datos/opciones", methods=["GET"])
def opciones_reportes():
    """Grupos y docentes para los filtros de los reportes."""
    try:
        datos, status = ReportesService.opciones(request.args.get("plantel", type=int))
        return jsonify(datos), status
    except Exception as e:
        return error_interno(e, "opciones de reportes")


@reportes_generales_bp.route("/reportes/datos/<clave>", methods=["GET"])
def generar_reporte(clave):
    """Reporte en JSON: columnas, filas, resumen y avisos. Filtros por query string (plantel, grupo, desde, hasta, periodo, docente)."""
    try:
        datos, status = ReportesService.generar(clave, request.args.to_dict())
        return jsonify(datos), status
    except Exception as e:
        return error_interno(e, f"reporte {clave}")


@reportes_generales_bp.route("/reportes/datos/<clave>/excel", methods=["GET"])
def excel_reporte(clave):
    try:
        contenido, nombre = ReportesService.excel(clave, request.args.to_dict())
        if isinstance(contenido, dict):
            return jsonify(contenido), nombre
        return Response(contenido, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{nombre}"'})
    except Exception as e:
        return error_interno(e, f"excel reporte {clave}")
