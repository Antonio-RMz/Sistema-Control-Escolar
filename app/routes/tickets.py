"""Tickets de errores del sistema. Laravel valida los permisos; aquí solo datos y transiciones."""
from flask import Blueprint, jsonify, request

from app.services.tickets_service import TicketError, TicketsService
from app.utils.seguridad import auditar, error_interno, usuario_solicitante

tickets_bp = Blueprint("tickets", __name__)


def _responder(fn, *args):
    try:
        resultado, status = fn(*args)
        return jsonify(resultado), status
    except TicketError as e:
        return jsonify({"success": False, "message": str(e)}), e.status
    except Exception as e:
        return error_interno(e, "tickets")


def _datos():
    return request.get_json(silent=True) or {}


def _quien(data):
    """Usuario (cabecera X-Usuario que pone Laravel) y su nombre para mostrar."""
    usuario = usuario_solicitante()
    nombre = str(data.get("usuario_nombre") or "").strip()[:150] or usuario
    return usuario, nombre


@tickets_bp.route("/tickets", methods=["GET"])
def listar_tickets():
    return _responder(TicketsService.listar, request.args.to_dict())


@tickets_bp.route("/tickets/<int:id_ticket>", methods=["GET"])
def detalle_ticket(id_ticket):
    return _responder(TicketsService.detalle, id_ticket)


@tickets_bp.route("/tickets", methods=["POST"])
def crear_ticket():
    data = _datos()
    auditar("ticket_crear", modulo=data.get("modulo"), prioridad=data.get("prioridad"))
    return _responder(TicketsService.crear, data, *_quien(data))


@tickets_bp.route("/tickets/<int:id_ticket>/comentarios", methods=["POST"])
def comentar_ticket(id_ticket):
    data = _datos()
    return _responder(TicketsService.comentar, id_ticket, data, *_quien(data))


@tickets_bp.route("/tickets/<int:id_ticket>/estatus", methods=["POST"])
def estatus_ticket(id_ticket):
    data = _datos()
    auditar("ticket_estatus", id_ticket=id_ticket, estatus=data.get("estatus"))
    return _responder(TicketsService.cambiar_estatus, id_ticket, data, *_quien(data))


@tickets_bp.route("/tickets/<int:id_ticket>/verificar", methods=["POST"])
def verificar_ticket(id_ticket):
    data = _datos()
    auditar("ticket_verificar", id_ticket=id_ticket, resultado=data.get("resultado"))
    return _responder(TicketsService.verificar, id_ticket, data, *_quien(data))


@tickets_bp.route("/tickets/<int:id_ticket>/prioridad", methods=["POST"])
def prioridad_ticket(id_ticket):
    data = _datos()
    auditar("ticket_prioridad", id_ticket=id_ticket, prioridad=data.get("prioridad"))
    return _responder(TicketsService.cambiar_prioridad, id_ticket, data, *_quien(data))


@tickets_bp.route("/tickets/imagenes/<int:id_imagen>", methods=["GET"])
def imagen_ticket(id_imagen):
    return _responder(TicketsService.imagen, id_imagen)
