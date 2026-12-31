"""
Correo de seguridad de la cuenta de administrador (tb_users.email + email_verified_at).

- Ligar correo: el admin escribe su correo (p. ej. su Gmail) y su contraseña actual; le llega un código;
  al confirmarlo el correo queda verificado.
- Con correo verificado, cambiar la contraseña exige un código que llega a ese correo
  (PUT /perfil/usuarios/<id>/password en perfil.py) y después se avisa por correo del cambio.
- Si se cambia el correo ligado, también se avisa al correo anterior.

Solo cuentas ADMIN de tb_users. Laravel manda el id tomado de la sesión.
"""
import re

from flask import Blueprint, jsonify, request

from app.config.conexion import get_connection
from app.utils import correo as mail
from app.utils import verificacion
from app.utils.seguridad import auditar, error_interno, verificar_password, log

seguridad_cuenta_bp = Blueprint("seguridad_cuenta", __name__)

_CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")


def _cuenta_admin(cursor, id_cuenta):
    cursor.execute("SELECT id, name, usuario, email, email_verified_at, rol, password FROM tb_users WHERE id = %s AND activo = 1",
                   (id_cuenta,))
    u = cursor.fetchone()
    if not u:
        return None, (jsonify({"success": False, "error": "Cuenta no encontrada"}), 404)
    if u["rol"] != "admin":
        return None, (jsonify({"success": False, "error": "Solo el administrador tiene correo de seguridad."}), 403)
    return u, None


def correo_verificado(u):
    return u.get("email") if u.get("email") and u.get("email_verified_at") else None


def _mensaje_codigo(nombre, codigo, para_que):
    texto = (f"Hola {nombre or ''},\n\n"
             f"Tu código para {para_que} en SIGEA es: {codigo}\n\n"
             f"Vence en {verificacion.VIGENCIA // 60} minutos. Si no fuiste tú, ignora este correo y cambia tu contraseña.\n")
    html = (f"<p>Hola {nombre or ''},</p><p>Tu código para {para_que} en SIGEA es:</p>"
            f"<p style=\"font-size:28px;font-weight:700;letter-spacing:6px;font-family:monospace\">{codigo}</p>"
            f"<p>Vence en {verificacion.VIGENCIA // 60} minutos. Si no fuiste tú, ignora este correo y cambia tu contraseña.</p>")
    return texto, html


def _enviar_codigo(id_cuenta, proposito, destino, nombre, para_que):
    """Genera y manda el código. Devuelve una respuesta de error o None."""
    espera = verificacion.segundos_para_reenviar(id_cuenta, proposito)
    if espera:
        return jsonify({"success": False, "error": f"Espera {espera} segundos para pedir otro código."}), 429
    if not mail.configurado():
        return jsonify({"success": False, "error": "El envío de correos no está configurado en el servidor. Avisa a sistemas."}), 503
    codigo = verificacion.nuevo(id_cuenta, proposito, destino)
    texto, html = _mensaje_codigo(nombre, codigo, para_que)
    try:
        mail.enviar(destino, f"Código de verificación SIGEA: {codigo}", texto, html)
    except Exception as e:
        verificacion.borrar(id_cuenta, proposito)
        log.exception("No se pudo mandar el código a %s: %s", destino, e)
        return jsonify({"success": False, "error": "No se pudo mandar el correo. Revisa el correo o intenta más tarde."}), 502
    return None


@seguridad_cuenta_bp.route("/perfil/usuarios/<int:id_cuenta>/seguridad", methods=["GET"])
def estado_seguridad(id_cuenta):
    """
    Correo ligado y si el servidor puede mandar correos.
    ---
    responses:
      200: {description: "data: {correo, verificado, correo_oculto, envio_configurado}"}
    """
    conexion = None
    try:
        conexion = get_connection()
        u, falla = _cuenta_admin(conexion.cursor(), id_cuenta)
        if falla:
            return falla
        verificado = correo_verificado(u)
        return jsonify({"success": True, "data": {
            "correo": verificado, "verificado": bool(verificado), "correo_oculto": mail.ocultar(verificado),
            "envio_configurado": mail.configurado(),
        }})
    except Exception as e:
        return error_interno(e, "estado seguridad")
    finally:
        if conexion:
            conexion.close()


@seguridad_cuenta_bp.route("/perfil/usuarios/<int:id_cuenta>/correo/codigo", methods=["POST"])
def pedir_codigo_correo(id_cuenta):
    """
    Paso 1 para ligar (o cambiar) el correo: pide la contraseña actual y manda un código al correo nuevo.
    ---
    parameters:
      - name: body
        in: body
        schema: {properties: {correo: {type: string}, actual: {type: string}}}
    responses:
      200: {description: Código enviado}
      401: {description: Contraseña incorrecta}
      429: {description: Esperar para reenviar}
      503: {description: Correo no configurado}
    """
    conexion = None
    try:
        data = request.get_json(silent=True) or {}
        destino = str(data.get("correo") or "").strip().lower()
        if not _CORREO.match(destino) or len(destino) > 255:
            return jsonify({"success": False, "error": "Escribe un correo válido."}), 400
        conexion = get_connection()
        u, falla = _cuenta_admin(conexion.cursor(), id_cuenta)
        if falla:
            return falla
        if not verificar_password(data.get("actual"), u["password"]):
            return jsonify({"success": False, "error": "La contraseña actual no es correcta."}), 401
        if correo_verificado(u) == destino:
            return jsonify({"success": False, "error": "Ese correo ya está ligado a tu cuenta."}), 400
        falla = _enviar_codigo(id_cuenta, "correo", destino, u["name"], "ligar este correo a tu cuenta")
        if falla:
            return falla
        return jsonify({"success": True, "data": {"correo_oculto": mail.ocultar(destino), "vigencia_min": verificacion.VIGENCIA // 60}})
    except Exception as e:
        return error_interno(e, "pedir codigo correo")
    finally:
        if conexion:
            conexion.close()


@seguridad_cuenta_bp.route("/perfil/usuarios/<int:id_cuenta>/correo/confirmar", methods=["POST"])
def confirmar_correo(id_cuenta):
    """
    Paso 2: con el código correcto el correo queda ligado y verificado.
    ---
    parameters:
      - name: body
        in: body
        schema: {properties: {codigo: {type: string}}}
    """
    conexion = None
    try:
        data = request.get_json(silent=True) or {}
        conexion = get_connection()
        cursor = conexion.cursor()
        u, falla = _cuenta_admin(cursor, id_cuenta)
        if falla:
            return falla
        ok, error, destino = verificacion.verificar(id_cuenta, "correo", data.get("codigo"))
        if not ok:
            return jsonify({"success": False, "error": error}), 400
        anterior = correo_verificado(u)
        cursor.execute("UPDATE tb_users SET email = %s, email_verified_at = NOW(), updated_at = NOW() WHERE id = %s",
                       (destino, id_cuenta))
        conexion.commit()
        auditar("perfil.correo_ligado", id=id_cuenta, correo=mail.ocultar(destino))
        if anterior and anterior != destino:
            try:
                mail.enviar(anterior, "SIGEA: se cambió el correo de seguridad",
                            f"Hola {u['name'] or ''},\n\nEl correo de seguridad de tu cuenta de SIGEA se cambió a {mail.ocultar(destino)}.\n"
                            "Si no fuiste tú, avisa de inmediato a sistemas.\n")
            except Exception as e:
                log.warning("No se pudo avisar al correo anterior: %s", e)
        return jsonify({"success": True, "data": {"correo": destino, "correo_oculto": mail.ocultar(destino)}})
    except Exception as e:
        if conexion:
            conexion.rollback()
        return error_interno(e, "confirmar correo")
    finally:
        if conexion:
            conexion.close()


@seguridad_cuenta_bp.route("/perfil/usuarios/<int:id_cuenta>/password/codigo", methods=["POST"])
def pedir_codigo_password(id_cuenta):
    """
    Manda al correo ligado el código para cambiar la contraseña (pide la contraseña actual).
    ---
    parameters:
      - name: body
        in: body
        schema: {properties: {actual: {type: string}}}
    """
    conexion = None
    try:
        data = request.get_json(silent=True) or {}
        conexion = get_connection()
        u, falla = _cuenta_admin(conexion.cursor(), id_cuenta)
        if falla:
            return falla
        destino = correo_verificado(u)
        if not destino:
            return jsonify({"success": False, "error": "Primero liga un correo a tu cuenta."}), 400
        if not verificar_password(data.get("actual"), u["password"]):
            return jsonify({"success": False, "error": "La contraseña actual no es correcta."}), 401
        falla = _enviar_codigo(id_cuenta, "password", destino, u["name"], "cambiar tu contraseña")
        if falla:
            return falla
        return jsonify({"success": True, "data": {"correo_oculto": mail.ocultar(destino), "vigencia_min": verificacion.VIGENCIA // 60}})
    except Exception as e:
        return error_interno(e, "pedir codigo password")
    finally:
        if conexion:
            conexion.close()
