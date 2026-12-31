"""
Identidad de la institución que administra la cuenta ADMIN: nombre, color principal y logos de la plataforma.

Se guarda en archivos (como las fotos de perfil), no en la base:
- data/institucion/identidad.json  → nombre, nombre_corto, color_primario, versiones de logos, quién y cuándo.
- data/institucion/logo_<tipo>.<ext> → logos. Tipos: "menu" (menú lateral, fondo de color) e
  "institucion" (pantalla de inicio de sesión y encabezado).

Los documentos oficiales (boletas, kárdex, actas, constancias) NO usan esto: conservan sus logos y colores.
"""
import json
import os
import re

from flask import Blueprint, Response, jsonify, request

from app.utils.bitacora import ahora_mexico
from app.utils.seguridad import error_interno, usuario_solicitante

institucion_bp = Blueprint("institucion", __name__)

DEFECTO = {
    "nombre": "INFORMÁTICA Y COMPUTACIÓN EMPRESARIAL S.C.",
    "nombre_corto": "ICE",
    "color_primario": "#26687B",
}
_TIPOS_LOGO = ("menu", "institucion")
_LOGO_MAX_BYTES = 1024 * 1024
_FIRMAS = {
    b"\x89PNG\r\n\x1a\n": ("png", "image/png"),
    b"\xff\xd8\xff": ("jpg", "image/jpeg"),
}
_MIME = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _carpeta():
    carpeta = os.getenv("INSTITUCION_DIR") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data", "institucion"
    )
    os.makedirs(carpeta, exist_ok=True)
    return carpeta


def _ruta_json():
    return os.path.join(_carpeta(), "identidad.json")


def _leer():
    datos = dict(DEFECTO)
    try:
        with open(_ruta_json(), encoding="utf-8") as f:
            datos.update({k: v for k, v in json.load(f).items() if v not in (None, "")})
    except FileNotFoundError:
        pass
    datos["logos"] = {t: _version_logo(t) for t in _TIPOS_LOGO}
    return datos


def _escribir(cambios):
    actual = {}
    try:
        with open(_ruta_json(), encoding="utf-8") as f:
            actual = json.load(f)
    except FileNotFoundError:
        pass
    actual.update(cambios)
    actual["actualizado_por"] = usuario_solicitante()
    actual["actualizado_en"] = ahora_mexico().isoformat(sep=" ", timespec="seconds")
    temporal = _ruta_json() + ".tmp"
    with open(temporal, "w", encoding="utf-8") as f:
        json.dump(actual, f, ensure_ascii=False, indent=2)
    os.replace(temporal, _ruta_json())


def _logo_actual(tipo):
    for ext in _MIME:
        ruta = os.path.join(_carpeta(), f"logo_{tipo}.{ext}")
        if os.path.isfile(ruta):
            return ruta
    return None


def _version_logo(tipo):
    ruta = _logo_actual(tipo)
    return int(os.path.getmtime(ruta)) if ruta else None


def _tipo_imagen(datos):
    if datos[:4] == b"RIFF" and datos[8:12] == b"WEBP":
        return "webp", "image/webp"
    for firma, tipo in _FIRMAS.items():
        if datos.startswith(firma):
            return tipo
    return None


def _luminancia(hexa):
    canales = []
    for i in (1, 3, 5):
        c = int(hexa[i:i + 2], 16) / 255
        canales.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    r, g, b = canales
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contraste_con_blanco(hexa):
    return 1.05 / (_luminancia(hexa) + 0.05)


# ---------------------------------------------------------------- identidad

@institucion_bp.route("/institucion", methods=["GET"])
def obtener_identidad():
    """
    Nombre, color principal y versiones de los logos (null = se usa el de fábrica).
    ---
    responses:
      200: {description: "data: {nombre, nombre_corto, color_primario, logos: {menu, institucion}, actualizado_por, actualizado_en}"}
    """
    try:
        return jsonify({"success": True, "data": _leer(), "defecto": DEFECTO})
    except Exception as e:
        return error_interno(e, "obtener identidad")


@institucion_bp.route("/institucion", methods=["PUT"])
def guardar_identidad():
    """
    Guarda nombre, nombre corto y color principal. El color debe dejar leer texto blanco encima (contraste 4.5:1).
    ---
    parameters:
      - name: body
        in: body
        schema:
          properties:
            nombre: {type: string}
            nombre_corto: {type: string}
            color_primario: {type: string, description: "#RRGGBB"}
    responses:
      200: {description: Guardado}
      400: {description: Datos inválidos}
    """
    try:
        body = request.get_json(silent=True) or {}
        nombre = " ".join(str(body.get("nombre") or "").split())
        corto = " ".join(str(body.get("nombre_corto") or "").split())
        color = str(body.get("color_primario") or "").strip().upper()

        if not 3 <= len(nombre) <= 150:
            return jsonify({"success": False, "error": "El nombre debe tener entre 3 y 150 caracteres."}), 400
        if len(corto) > 30:
            return jsonify({"success": False, "error": "El nombre corto puede tener hasta 30 caracteres."}), 400
        if not _HEX.match(color):
            return jsonify({"success": False, "error": "El color debe tener el formato #RRGGBB."}), 400
        if contraste_con_blanco(color) < 4.5:
            return jsonify({"success": False, "error": "El color es muy claro: el texto blanco del menú y los botones no se leería. Elige un tono más oscuro."}), 400

        _escribir({"nombre": nombre, "nombre_corto": corto, "color_primario": color})
        return jsonify({"success": True, "data": _leer()})
    except Exception as e:
        return error_interno(e, "guardar identidad")


# ---------------------------------------------------------------- logos

@institucion_bp.route("/institucion/logo/<tipo>", methods=["GET"])
def obtener_logo(tipo):
    """
    Logo subido (bytes). 404 si no hay y se usa el de fábrica.
    ---
    parameters:
      - {name: tipo, in: path, type: string, required: true, description: "menu | institucion"}
    """
    if tipo not in _TIPOS_LOGO:
        return jsonify({"error": "Tipo de logo inválido"}), 400
    try:
        ruta = _logo_actual(tipo)
        if not ruta:
            return jsonify({"error": "Sin logo"}), 404
        with open(ruta, "rb") as f:
            datos = f.read()
        return Response(datos, mimetype=_MIME[ruta.rsplit(".", 1)[1]])
    except Exception as e:
        return error_interno(e, "obtener logo")


@institucion_bp.route("/institucion/logo/<tipo>", methods=["PUT"])
def guardar_logo(tipo):
    """
    Sube un logo (multipart, campo "logo"; PNG, JPG o WEBP de hasta 1 MB).
    ---
    consumes: [multipart/form-data]
    parameters:
      - {name: tipo, in: path, type: string, required: true}
      - {name: logo, in: formData, type: file, required: true}
    """
    if tipo not in _TIPOS_LOGO:
        return jsonify({"success": False, "error": "Tipo de logo inválido"}), 400
    try:
        archivo = request.files.get("logo")
        if not archivo:
            return jsonify({"success": False, "error": "No se recibió la imagen."}), 400
        datos = archivo.read(_LOGO_MAX_BYTES + 1)
        if len(datos) > _LOGO_MAX_BYTES:
            return jsonify({"success": False, "error": "La imagen pesa demasiado (máximo 1 MB)."}), 400
        tipo_img = _tipo_imagen(datos)
        if not tipo_img:
            return jsonify({"success": False, "error": "El logo debe ser una imagen PNG, JPG o WEBP."}), 400

        anterior = _logo_actual(tipo)
        destino = os.path.join(_carpeta(), f"logo_{tipo}.{tipo_img[0]}")
        temporal = destino + ".tmp"
        with open(temporal, "wb") as f:
            f.write(datos)
        os.replace(temporal, destino)
        if anterior and anterior != destino:
            os.remove(anterior)
        _escribir({})  # deja registro de quién y cuándo
        return jsonify({"success": True, "data": _leer()})
    except Exception as e:
        return error_interno(e, "guardar logo")


@institucion_bp.route("/institucion/logo/<tipo>", methods=["DELETE"])
def quitar_logo(tipo):
    """Quita el logo subido y vuelve el de fábrica."""
    if tipo not in _TIPOS_LOGO:
        return jsonify({"success": False, "error": "Tipo de logo inválido"}), 400
    try:
        ruta = _logo_actual(tipo)
        if ruta:
            os.remove(ruta)
        _escribir({})
        return jsonify({"success": True, "data": _leer()})
    except Exception as e:
        return error_interno(e, "quitar logo")
