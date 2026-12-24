from flask import Blueprint, jsonify, request
from app.services.notificaciones_service import NotificacionesService

notificaciones_bp = Blueprint("notificaciones", __name__)

@notificaciones_bp.route("/notificaciones", methods=["GET"])
def get_notificaciones():
    """
    Obtener lista de avisos y tareas pendientes
    """
    try:
        res = NotificacionesService.obtener_avisos_y_pendientes()
        if "error" in res:
            return jsonify({"error": res["error"]}), 500
        return jsonify(res)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@notificaciones_bp.route("/notificaciones/resolver", methods=["POST"])
def resolver_notificacion():
    """
    Marcar una advertencia como resuelta o ignorada (no es alerta)
    """
    try:
        data = request.json or {}
        tipo = data.get("tipo")
        id_referencia = data.get("id_referencia")
        accion = data.get("accion", "resuelto")  # 'resuelto' o 'ignorar'
        subtipo = data.get("subtipo", "general")
        motivo = data.get("motivo")
        usuario = data.get("usuario")

        if not tipo or id_referencia is None:
            return jsonify({"error": "Parámetros incompletos (tipo, id_referencia)"}), 400

        res = NotificacionesService.resolver_alerta(
            tipo=tipo,
            id_referencia=int(id_referencia),
            accion=accion,
            subtipo=subtipo,
            motivo=motivo,
            usuario=usuario
        )

        if "error" in res:
            return jsonify({"error": res["error"]}), 500
        return jsonify(res)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@notificaciones_bp.route("/notificaciones/resolver-lote", methods=["POST"])
def resolver_notificaciones_lote():
    """
    Resolver u omitir varias advertencias a la vez.
    Body: {"alertas": [{"tipo", "id_referencia", "subtipo"}], "accion", "motivo", "usuario"}
    """
    try:
        data = request.json or {}
        accion = data.get("accion", "resuelto")
        alertas = data.get("alertas")

        if accion not in NotificacionesService.ACCIONES_RESOLUCION:
            return jsonify({"error": "Acción no válida"}), 400
        if not isinstance(alertas, list) or not alertas:
            return jsonify({"error": "No se seleccionó ninguna alerta"}), 400
        if len(alertas) > NotificacionesService.MAX_LOTE:
            return jsonify({"error": f"Máximo {NotificacionesService.MAX_LOTE} alertas por operación"}), 400

        limpias, vistas = [], set()
        for al in alertas:
            if not isinstance(al, dict):
                return jsonify({"error": "Formato de alerta no válido"}), 400
            tipo = al.get("tipo")
            subtipo = str(al.get("subtipo") or "general")[:50]
            try:
                id_ref = int(al.get("id_referencia"))
            except (TypeError, ValueError):
                return jsonify({"error": "id_referencia no válido"}), 400
            if tipo not in NotificacionesService.TIPOS_RESOLUBLES:
                return jsonify({"error": f"Tipo de alerta no válido: {tipo}"}), 400
            clave = (tipo, id_ref, subtipo)
            if clave in vistas:
                continue
            vistas.add(clave)
            limpias.append({"tipo": tipo, "id_referencia": id_ref, "subtipo": subtipo})

        motivo = (data.get("motivo") or "").strip()[:255] or None
        res = NotificacionesService.resolver_lote(
            limpias, accion=accion, motivo=motivo, usuario=data.get("usuario")
        )
        if "error" in res:
            return jsonify({"error": res["error"]}), 500
        return jsonify(res)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@notificaciones_bp.route("/notificaciones/reactivar", methods=["POST"])
def reactivar_notificacion():
    """
    Reactivar una advertencia previamente resuelta u omitida
    """
    try:
        data = request.json or {}
        tipo = data.get("tipo")
        id_referencia = data.get("id_referencia")
        subtipo = data.get("subtipo", "general")

        if not tipo or id_referencia is None:
            return jsonify({"error": "Parámetros incompletos (tipo, id_referencia)"}), 400

        res = NotificacionesService.reactivar_alerta(
            tipo=tipo,
            id_referencia=int(id_referencia),
            subtipo=subtipo
        )

        if "error" in res:
            return jsonify({"error": res["error"]}), 500
        return jsonify(res)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@notificaciones_bp.route("/notificaciones/limpiar", methods=["POST"])
def limpiar_notificaciones():
    """
    Limpiar / archivar alertas resueltas u omitidas
    """
    try:
        res = NotificacionesService.limpiar_resueltas()
        if "error" in res:
            return jsonify({"error": res["error"]}), 500
        return jsonify(res)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

