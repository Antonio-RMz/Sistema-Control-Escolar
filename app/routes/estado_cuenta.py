"""Estado de cuenta BGNE: calendario de trimestres y lo que el alumno debería llevar pagado hoy."""
from flask import Blueprint, jsonify, request

from app.services.estado_cuenta_service import EstadoCuentaService
from app.services.online_service import OnlineError
from app.utils.seguridad import error_interno

estado_cuenta_bp = Blueprint("estado_cuenta", __name__)


@estado_cuenta_bp.route("/estado-cuenta/calendario", methods=["GET"])
def calendario_alumno():
    try:
        resultado, status = EstadoCuentaService.calendario(
            id_alumno=request.args.get("id_alumno"),
            numero_control=request.args.get("numero_control"),
        )
        return jsonify(resultado), status
    except OnlineError as e:
        return jsonify({"success": False, "message": str(e)}), e.status
    except Exception as e:
        return error_interno(e, "estado_cuenta")
