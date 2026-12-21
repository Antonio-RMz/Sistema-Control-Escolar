"""Histórico de certificados de Informática emitidos."""
from flask import Blueprint, jsonify, request

from app.services.certificados_inf_service import CertificadoInfError, CertificadosInfService
from app.utils.seguridad import error_interno

certificados_inf_bp = Blueprint("certificados_inf", __name__)


def _responder(funcion, *args, status=200):
    try:
        return jsonify(funcion(*args)), status
    except CertificadoInfError as e:
        return jsonify({"success": False, "message": str(e)}), e.status
    except Exception as e:
        return error_interno(e, "certificados_inf")


@certificados_inf_bp.route("/certificados-inf", methods=["POST"])
def registrar_certificado():
    return _responder(CertificadosInfService.registrar, request.get_json(silent=True), status=201)


@certificados_inf_bp.route("/certificados-inf", methods=["GET"])
def listar_certificados():
    return _responder(CertificadosInfService.listar, request.args.get("search", ""),
                      request.args.get("limit", 20), request.args.get("offset", 0))


@certificados_inf_bp.route("/certificados-inf/<int:id_certificado>", methods=["GET"])
def obtener_certificado(id_certificado):
    return _responder(CertificadosInfService.obtener, id_certificado)
