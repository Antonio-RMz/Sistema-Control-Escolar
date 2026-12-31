"""
Envío de correos de la API (códigos de verificación y avisos de seguridad).

Configuración en .env:
    SMTP_HOST=smtp.gmail.com
    SMTP_PORT=587
    SMTP_USUARIO=cuenta@gmail.com
    SMTP_PASSWORD=<contraseña de aplicación de Google, 16 letras>
    SMTP_REMITENTE=SIGEA <cuenta@gmail.com>     (opcional; por defecto SMTP_USUARIO)
    SMTP_SEGURIDAD=starttls | ssl                (opcional; starttls en 587, ssl en 465)

Para desarrollo: SMTP_MODO=log escribe los correos en logs/correos.log en vez de enviarlos.
Nunca usar SMTP_MODO=log en QA ni producción: el código quedaría en un archivo.
"""
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, parseaddr
from logging.handlers import RotatingFileHandler

from app.utils.seguridad import log

_LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "logs")
_bitacora_correos = logging.getLogger("correos")
if not _bitacora_correos.handlers:
    os.makedirs(_LOG_DIR, exist_ok=True)
    _h = RotatingFileHandler(os.path.join(_LOG_DIR, "correos.log"), maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    _h.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    _bitacora_correos.addHandler(_h)
    _bitacora_correos.setLevel(logging.INFO)
    _bitacora_correos.propagate = False


class CorreoNoConfigurado(Exception):
    pass


def modo():
    return (os.getenv("SMTP_MODO") or "smtp").strip().lower()


def configurado():
    """True si se pueden mandar correos (o si está en modo log de desarrollo)."""
    return modo() == "log" or bool(os.getenv("SMTP_HOST") and os.getenv("SMTP_USUARIO") and os.getenv("SMTP_PASSWORD"))


def enviar(destino, asunto, texto, html=None):
    """Envía un correo. Lanza CorreoNoConfigurado si falta configuración y otras excepciones si el envío falla."""
    if modo() == "log":
        _bitacora_correos.info("PARA=%s ASUNTO=%s\n%s\n", destino, asunto, texto)
        return
    if not configurado():
        raise CorreoNoConfigurado("El envío de correos no está configurado en el servidor.")

    usuario = os.getenv("SMTP_USUARIO")
    nombre, direccion = parseaddr(os.getenv("SMTP_REMITENTE") or usuario)
    msg = EmailMessage()
    msg["From"] = formataddr((nombre or "SIGEA", direccion or usuario))
    msg["To"] = destino
    msg["Subject"] = asunto
    msg.set_content(texto)
    if html:
        msg.add_alternative(html, subtype="html")

    host = os.getenv("SMTP_HOST")
    puerto = int(os.getenv("SMTP_PORT") or 587)
    seguridad = (os.getenv("SMTP_SEGURIDAD") or ("ssl" if puerto == 465 else "starttls")).lower()
    contexto = ssl.create_default_context()
    if seguridad == "ssl":
        with smtplib.SMTP_SSL(host, puerto, context=contexto, timeout=20) as s:
            s.login(usuario, os.getenv("SMTP_PASSWORD"))
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, puerto, timeout=20) as s:
            s.starttls(context=contexto)
            s.login(usuario, os.getenv("SMTP_PASSWORD"))
            s.send_message(msg)
    log.info("Correo enviado a %s: %s", destino, asunto)


def ocultar(correo):
    """ma***@gmail.com, para mostrar sin exponer el correo completo."""
    if not correo or "@" not in correo:
        return ""
    local, dominio = correo.split("@", 1)
    return (local[:2] + "***" if len(local) > 2 else local[:1] + "***") + "@" + dominio
