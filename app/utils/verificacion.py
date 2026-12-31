"""
Códigos de verificación de 6 dígitos que se mandan por correo (ligar correo, cambiar contraseña).

Se guardan en archivos (data/verificaciones/<cuenta>_<proposito>.json) solo como hash, con:
- vigencia de 10 minutos,
- máximo 5 intentos,
- 60 segundos de espera para pedir otro.
"""
import hashlib
import hmac
import json
import os
import secrets
import time

VIGENCIA = 10 * 60
ESPERA_REENVIO = 60
MAX_INTENTOS = 5


def _carpeta():
    carpeta = os.getenv("VERIFICACIONES_DIR") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data", "verificaciones"
    )
    os.makedirs(carpeta, exist_ok=True)
    return carpeta


def _ruta(cuenta, proposito):
    return os.path.join(_carpeta(), f"{cuenta}_{proposito}.json")


def _hash(codigo, sal):
    llave = (os.getenv("API_TOKEN") or "sigea-verificacion").encode()
    return hmac.new(llave, f"{sal}:{codigo}".encode(), hashlib.sha256).hexdigest()


def _leer(cuenta, proposito):
    try:
        with open(_ruta(cuenta, proposito), encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return None


def _guardar(cuenta, proposito, datos):
    ruta = _ruta(cuenta, proposito)
    with open(ruta + ".tmp", "w", encoding="utf-8") as f:
        json.dump(datos, f)
    os.replace(ruta + ".tmp", ruta)


def borrar(cuenta, proposito):
    try:
        os.remove(_ruta(cuenta, proposito))
    except FileNotFoundError:
        pass


def segundos_para_reenviar(cuenta, proposito):
    d = _leer(cuenta, proposito)
    if not d:
        return 0
    return max(0, int(d.get("enviado", 0) + ESPERA_REENVIO - time.time()))


def nuevo(cuenta, proposito, correo):
    """Genera y guarda un código nuevo. Devuelve el código en claro (solo para mandarlo por correo)."""
    codigo = f"{secrets.randbelow(1_000_000):06d}"
    sal = secrets.token_hex(8)
    _guardar(cuenta, proposito, {"hash": _hash(codigo, sal), "sal": sal, "correo": correo,
                                 "expira": time.time() + VIGENCIA, "intentos": 0, "enviado": time.time()})
    return codigo


def verificar(cuenta, proposito, codigo):
    """
    Revisa el código. Devuelve (ok, mensaje_error, correo).
    Si es correcto se borra (un solo uso).
    """
    d = _leer(cuenta, proposito)
    if not d:
        return False, "Primero pide el código de verificación.", None
    if time.time() > d.get("expira", 0):
        borrar(cuenta, proposito)
        return False, "El código venció. Pide uno nuevo.", None
    if d.get("intentos", 0) >= MAX_INTENTOS:
        borrar(cuenta, proposito)
        return False, "Demasiados intentos. Pide un código nuevo.", None
    codigo = "".join(ch for ch in str(codigo or "") if ch.isdigit())
    if len(codigo) != 6 or not hmac.compare_digest(_hash(codigo, d["sal"]), d["hash"]):
        d["intentos"] = d.get("intentos", 0) + 1
        _guardar(cuenta, proposito, d)
        quedan = MAX_INTENTOS - d["intentos"]
        return False, f"El código no es correcto. Te quedan {quedan} intento(s).", None
    borrar(cuenta, proposito)
    return True, None, d.get("correo")
