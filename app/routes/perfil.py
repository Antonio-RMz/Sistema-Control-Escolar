"""
Perfil propio de la cuenta que inició sesión (Laravel manda el origen y el id tomados de la sesión).

Reglas:
- Foto: cualquier cuenta (usuarios, personal, docente). Se guarda como archivo, no en la base.
- Nombre: usuarios (tb_users) y personal. El de los docentes es oficial (actas, boletas)
  y solo lo corrige Control Escolar desde Docentes.
- Contraseña: solo una cuenta admin de tb_users puede cambiar la suya, dando la actual.
  Las de los demás las cambia el admin desde Gestión de personal / Docentes.
"""
import os
import re

from flask import Blueprint, Response, jsonify, request

from app.config.conexion import get_connection
from app.utils import correo, verificacion
from app.utils.seguridad import (
    auditar, error_interno, hash_password, log, validar_password_nueva, verificar_password,
)

perfil_bp = Blueprint("perfil", __name__)

_ORIGENES = ("usuarios", "personal", "docente")
_FOTO_MAX_BYTES = 400 * 1024
_FOTO_TIPOS = {  # firma de bytes -> (extensión, content-type)
    b"\xff\xd8\xff": ("jpg", "image/jpeg"),
    b"\x89PNG\r\n\x1a\n": ("png", "image/png"),
}
_NOMBRE_MIN, _NOMBRE_MAX = 3, 120
_NOMBRE_VALIDO = re.compile(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ .'-]+$")


def _carpeta_fotos():
    carpeta = os.getenv("PERFIL_FOTOS_DIR") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data", "perfil_fotos"
    )
    os.makedirs(carpeta, exist_ok=True)
    return carpeta


def _tipo_imagen(datos):
    if datos[:4] == b"RIFF" and datos[8:12] == b"WEBP":
        return "webp", "image/webp"
    for firma, tipo in _FOTO_TIPOS.items():
        if datos.startswith(firma):
            return tipo
    return None


def _foto_actual(origen, id_cuenta):
    """Ruta del archivo de foto de la cuenta, o None."""
    carpeta = _carpeta_fotos()
    for ext in ("webp", "jpg", "png"):
        ruta = os.path.join(carpeta, f"{origen}_{id_cuenta}.{ext}")
        if os.path.isfile(ruta):
            return ruta
    return None


def _origen_valido(origen):
    return origen in _ORIGENES


@perfil_bp.route("/perfil/<origen>/<int:id_cuenta>/foto", methods=["GET"])
def obtener_foto(origen, id_cuenta):
    """
    Foto de perfil (bytes de la imagen). ?info=1 solo dice si existe y su versión.
    ---
    parameters:
      - {name: origen, in: path, type: string, required: true, description: "usuarios | personal | docente"}
      - {name: id_cuenta, in: path, type: integer, required: true}
      - {name: info, in: query, type: integer, required: false}
    responses:
      200: {description: Imagen o info}
      404: {description: Sin foto}
    """
    try:
        if not _origen_valido(origen):
            return jsonify({"error": "Origen inválido"}), 400
        ruta = _foto_actual(origen, id_cuenta)
        if request.args.get("info"):
            version = int(os.path.getmtime(ruta)) if ruta else None
            return jsonify({"success": True, "data": {"existe": bool(ruta), "version": version}})
        if not ruta:
            return jsonify({"error": "Sin foto"}), 404
        with open(ruta, "rb") as f:
            datos = f.read()
        tipo = _tipo_imagen(datos)
        return Response(datos, mimetype=tipo[1] if tipo else "application/octet-stream")
    except Exception as e:
        return error_interno(e, "obtener foto perfil")


@perfil_bp.route("/perfil/<origen>/<int:id_cuenta>/foto", methods=["PUT"])
def guardar_foto(origen, id_cuenta):
    """
    Guardar foto de perfil (multipart, campo "foto"; JPG, PNG o WEBP de hasta 400 KB).
    Laravel la manda ya recortada y reducida.
    ---
    consumes: [multipart/form-data]
    parameters:
      - {name: origen, in: path, type: string, required: true}
      - {name: id_cuenta, in: path, type: integer, required: true}
      - {name: foto, in: formData, type: file, required: true}
    responses:
      200: {description: "Guardada: version"}
      400: {description: Imagen inválida}
    """
    try:
        if not _origen_valido(origen):
            return jsonify({"error": "Origen inválido"}), 400
        archivo = request.files.get("foto")
        if not archivo:
            return jsonify({"error": "No se recibió la imagen."}), 400
        datos = archivo.read(_FOTO_MAX_BYTES + 1)
        if len(datos) > _FOTO_MAX_BYTES:
            return jsonify({"error": "La imagen pesa demasiado (máximo 400 KB)."}), 400
        tipo = _tipo_imagen(datos)
        if not tipo:
            return jsonify({"error": "El archivo debe ser una imagen JPG, PNG o WEBP."}), 400

        anterior = _foto_actual(origen, id_cuenta)
        destino = os.path.join(_carpeta_fotos(), f"{origen}_{id_cuenta}.{tipo[0]}")
        temporal = destino + ".tmp"
        with open(temporal, "wb") as f:
            f.write(datos)
        os.replace(temporal, destino)
        if anterior and anterior != destino:
            os.remove(anterior)

        auditar("perfil.foto", origen=origen, id=id_cuenta)
        return jsonify({"success": True, "data": {"version": int(os.path.getmtime(destino))}})
    except Exception as e:
        return error_interno(e, "guardar foto perfil")


@perfil_bp.route("/perfil/<origen>/<int:id_cuenta>/foto", methods=["DELETE"])
def borrar_foto(origen, id_cuenta):
    """
    Quitar la foto de perfil
    ---
    parameters:
      - {name: origen, in: path, type: string, required: true}
      - {name: id_cuenta, in: path, type: integer, required: true}
    responses:
      200: {description: OK}
    """
    try:
        if not _origen_valido(origen):
            return jsonify({"error": "Origen inválido"}), 400
        ruta = _foto_actual(origen, id_cuenta)
        if ruta:
            os.remove(ruta)
            auditar("perfil.foto_quitada", origen=origen, id=id_cuenta)
        return jsonify({"success": True})
    except Exception as e:
        return error_interno(e, "borrar foto perfil")


@perfil_bp.route("/perfil/<origen>/<int:id_cuenta>/nombre", methods=["PUT"])
def cambiar_nombre(origen, id_cuenta):
    """
    Cambiar el nombre para mostrar (solo usuarios y personal; el de docentes es oficial)
    ---
    parameters:
      - {name: origen, in: path, type: string, required: true, description: "usuarios | personal"}
      - {name: id_cuenta, in: path, type: integer, required: true}
      - name: body
        in: body
        required: true
        schema: {type: object, properties: {nombre: {type: string}}}
    responses:
      200: {description: "OK: nombre guardado"}
      400: {description: Nombre inválido}
      403: {description: Docente}
      404: {description: No encontrada}
    """
    conexion = None
    try:
        if origen == "docente":
            return jsonify({"error": "El nombre del docente lo corrige Control Escolar."}), 403
        if origen not in ("usuarios", "personal"):
            return jsonify({"error": "Origen inválido"}), 400

        nombre = " ".join(str((request.get_json(silent=True) or {}).get("nombre") or "").split())
        if len(nombre) < _NOMBRE_MIN or len(nombre) > _NOMBRE_MAX:
            return jsonify({"error": f"El nombre debe tener entre {_NOMBRE_MIN} y {_NOMBRE_MAX} caracteres."}), 400
        if not _NOMBRE_VALIDO.match(nombre):
            return jsonify({"error": "El nombre solo puede llevar letras, espacios, puntos y guiones."}), 400

        conexion = get_connection()
        cursor = conexion.cursor()
        if origen == "usuarios":
            cursor.execute("SELECT name AS nombre FROM tb_users WHERE id = %s", (id_cuenta,))
        else:
            cursor.execute("SELECT nombre FROM tb_personal WHERE idPersonal = %s", (id_cuenta,))
        actual = cursor.fetchone()
        if not actual:
            return jsonify({"error": "Cuenta no encontrada"}), 404

        if origen == "usuarios":
            cursor.execute("UPDATE tb_users SET name = %s, updated_at = NOW() WHERE id = %s", (nombre, id_cuenta))
        else:
            cursor.execute("UPDATE tb_personal SET nombre = %s WHERE idPersonal = %s", (nombre, id_cuenta))
        conexion.commit()
        auditar("perfil.nombre", origen=origen, id=id_cuenta, antes=actual["nombre"], despues=nombre)
        return jsonify({"success": True, "data": {"nombre": nombre}})
    except Exception as e:
        if conexion:
            conexion.rollback()
        return error_interno(e, "cambiar nombre perfil")
    finally:
        if conexion:
            conexion.close()


@perfil_bp.route("/perfil/usuarios/<int:id_cuenta>/password", methods=["PUT"])
def cambiar_password_propia(id_cuenta):
    """
    El admin cambia su propia contraseña (pide la actual). Otras cuentas: 403.
    ---
    parameters:
      - {name: id_cuenta, in: path, type: integer, required: true}
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            actual: {type: string}
            password: {type: string}
    responses:
      200: {description: OK}
      400: {description: Contraseña nueva inválida}
      401: {description: Contraseña actual incorrecta}
      403: {description: No es admin}
      404: {description: No encontrada}
    """
    conexion = None
    try:
        data = request.get_json(silent=True) or {}
        conexion = get_connection()
        cursor = conexion.cursor()
        cursor.execute("SELECT id, name, rol, password, email, email_verified_at FROM tb_users WHERE id = %s AND activo = 1",
                       (id_cuenta,))
        u = cursor.fetchone()
        if not u:
            return jsonify({"error": "Cuenta no encontrada"}), 404
        if u["rol"] != "admin":
            return jsonify({"error": "Solo el administrador puede cambiar contraseñas."}), 403
        if not verificar_password(data.get("actual"), u["password"]):
            return jsonify({"error": "La contraseña actual no es correcta."}), 401

        nueva = data.get("password")
        error_pw = validar_password_nueva(nueva)
        if error_pw:
            return jsonify({"error": error_pw}), 400
        if verificar_password(nueva, u["password"]):
            return jsonify({"error": "La contraseña nueva debe ser distinta de la actual."}), 400

        # Con correo de seguridad ligado, el cambio exige el código que llegó a ese correo.
        correo_ligado = u["email"] if u.get("email") and u.get("email_verified_at") else None
        if correo_ligado:
            ok, error_codigo, _ = verificacion.verificar(id_cuenta, "password", data.get("codigo"))
            if not ok:
                return jsonify({"error": error_codigo, "requiere_codigo": True}), 400

        cursor.execute(
            "UPDATE tb_users SET password = %s, remember_token = NULL, updated_at = NOW() WHERE id = %s",
            (hash_password(nueva), id_cuenta),
        )
        conexion.commit()
        auditar("perfil.password", id=id_cuenta, con_codigo=bool(correo_ligado))
        if correo_ligado:
            try:
                correo.enviar(correo_ligado, "SIGEA: se cambió tu contraseña",
                              f"Hola {u['name'] or ''},\n\nLa contraseña de tu cuenta de SIGEA se acaba de cambiar.\n"
                              "Si no fuiste tú, avisa de inmediato a sistemas.\n")
            except Exception as e:
                log.warning("No se pudo mandar el aviso de cambio de contraseña: %s", e)
        return jsonify({"success": True})
    except Exception as e:
        if conexion:
            conexion.rollback()
        return error_interno(e, "cambiar password propia")
    finally:
        if conexion:
            conexion.close()
