"""
Consulta de la bitácora de cambios (tabla tb_bitacora, la llena app/utils/bitacora.py).
Solo lectura. En el front solo la ve ADMIN.
"""
import json
from datetime import date, datetime, timedelta

from flask import Blueprint, jsonify, request

from app.config.conexion import get_connection
from app.utils.bitacora import ahora_mexico
from app.utils.seguridad import error_interno

bitacora_bp = Blueprint("bitacora", __name__)

_POR_PAGINA = 50
_MAX_DIAS = 400


def _fecha(valor, defecto):
    if not valor:
        return defecto
    return datetime.strptime(valor, "%Y-%m-%d").date()


def _iso(valor):
    return valor.isoformat(sep=" ") if isinstance(valor, datetime) else (str(valor) if valor else None)


def _filtros():
    """WHERE y parámetros a partir de la query. Lanza ValueError con mensaje para el usuario."""
    hoy = ahora_mexico().date()  # no date.today(): el servidor puede estar en UTC
    try:
        desde = _fecha(request.args.get("desde"), hoy - timedelta(days=6))
        hasta = _fecha(request.args.get("hasta"), hoy)
    except ValueError:
        raise ValueError("Las fechas deben tener el formato AAAA-MM-DD.")
    if desde > hasta:
        raise ValueError("La fecha inicial no puede ser mayor que la final.")
    if (hasta - desde).days > _MAX_DIAS:
        raise ValueError(f"El rango no puede ser mayor a {_MAX_DIAS} días.")

    where = ["fecha >= %s", "fecha < %s"]
    params = [desde, hasta + timedelta(days=1)]
    usuario = (request.args.get("usuario") or "").strip()
    if usuario:
        where.append("usuario = %s")
        params.append(usuario)
    modulo = (request.args.get("modulo") or "").strip()
    if modulo:
        where.append("modulo = %s")
        params.append(modulo)
    if request.args.get("solo_cambios") == "1":
        where.append("cambios IS NOT NULL")
    q = (request.args.get("q") or "").strip()
    if q:
        like = f"%{q[:100]}%"
        where.append("(accion LIKE %s OR nombre LIKE %s OR usuario LIKE %s OR ruta LIKE %s OR detalle LIKE %s OR cambios LIKE %s)")
        params += [like] * 6
    return " AND ".join(where), params, desde, hasta


_MAX_CAMBIOS_LISTA = 200


def _fila_lista(r):
    """Fila de la lista con el desglose de lo que cambió (alumno, materia, campo, antes, después)."""
    try:
        cambios = json.loads(r.pop("cambios")) if r.get("cambios") else []
    except ValueError:
        cambios = []
    alumnos = {c.get("alumno") for c in cambios if c.get("alumno")}
    return {**r, "fecha": _iso(r["fecha"]), "con_cambios": bool(cambios), "total_cambios": len(cambios),
            "cambios": [{k: c.get(k) for k in ("alumno", "materia", "tipo", "campo", "antes", "despues")}
                        for c in cambios[:_MAX_CAMBIOS_LISTA]],
            "alumno": next(iter(alumnos)) if len(alumnos) == 1 else None}


@bitacora_bp.route("/bitacora", methods=["GET"])
def listar_bitacora():
    """
    Movimientos de la bitácora, más recientes primero, paginados de 50 en 50.
    ---
    parameters:
      - {name: desde, in: query, type: string, description: "AAAA-MM-DD (por defecto hace 7 días)"}
      - {name: hasta, in: query, type: string, description: "AAAA-MM-DD (por defecto hoy)"}
      - {name: usuario, in: query, type: string}
      - {name: modulo, in: query, type: string}
      - {name: q, in: query, type: string, description: "Busca en acción, usuario, ruta y datos"}
      - {name: solo_cambios, in: query, type: string, description: "1 = solo los que tienen antes y después"}
      - {name: pagina, in: query, type: integer}
    responses:
      200: {description: "filas, total, pagina, paginas, modulos, usuarios"}
      400: {description: Filtros inválidos}
    """
    conexion = None
    try:
        try:
            where, params, desde, hasta = _filtros()
        except ValueError as e:
            return jsonify({"success": False, "error": str(e)}), 400
        try:
            pagina = max(1, int(request.args.get("pagina") or 1))
        except ValueError:
            pagina = 1

        conexion = get_connection()
        cur = conexion.cursor()
        cur.execute(f"SELECT COUNT(*) AS total FROM tb_bitacora WHERE {where}", params)
        total = cur.fetchone()["total"]
        cur.execute(
            "SELECT id, fecha, usuario, nombre, rol, modulo, accion, metodo, entidad, ip, "
            "cambios "
            f"FROM tb_bitacora WHERE {where} ORDER BY fecha DESC, id DESC LIMIT %s OFFSET %s",
            params + [_POR_PAGINA, (pagina - 1) * _POR_PAGINA],
        )
        filas = [_fila_lista(r) for r in cur.fetchall()]

        # Opciones de los filtros (en el rango de fechas, sin los demás filtros)
        rango = [desde, hasta + timedelta(days=1)]
        cur.execute("SELECT DISTINCT modulo FROM tb_bitacora WHERE fecha >= %s AND fecha < %s ORDER BY modulo", rango)
        modulos = [r["modulo"] for r in cur.fetchall()]
        cur.execute(
            "SELECT usuario, MAX(nombre) AS nombre FROM tb_bitacora WHERE fecha >= %s AND fecha < %s "
            "GROUP BY usuario ORDER BY usuario", rango)
        usuarios = [{"usuario": r["usuario"], "nombre": r["nombre"]} for r in cur.fetchall()]

        return jsonify({
            "success": True, "filas": filas, "total": total, "pagina": pagina,
            "paginas": max(1, -(-total // _POR_PAGINA)), "por_pagina": _POR_PAGINA,
            "desde": desde.isoformat(), "hasta": hasta.isoformat(),
            "modulos": modulos, "usuarios": usuarios,
        })
    except Exception as e:
        if "tb_bitacora" in str(e) and "exist" in str(e):
            return jsonify({"success": False, "error": "La bitácora aún no está instalada (falta la tabla tb_bitacora)."}), 503
        return error_interno(e, "listar_bitacora")
    finally:
        if conexion:
            conexion.close()


@bitacora_bp.route("/bitacora/<int:id_registro>", methods=["GET"])
def detalle_bitacora(id_registro):
    """
    Un movimiento completo: datos enviados y, en calificaciones, el antes y después.
    ---
    parameters:
      - {name: id_registro, in: path, type: integer, required: true}
    responses:
      200: {description: "data: {..., detalle, cambios}"}
      404: {description: No existe}
    """
    conexion = None
    try:
        conexion = get_connection()
        cur = conexion.cursor()
        cur.execute("SELECT * FROM tb_bitacora WHERE id = %s", (id_registro,))
        r = cur.fetchone()
        if not r:
            return jsonify({"success": False, "error": "No existe ese registro."}), 404

        def cargar(texto):
            try:
                return json.loads(texto) if texto else None
            except ValueError:
                return texto
        r["fecha"] = _iso(r["fecha"])
        r["detalle"] = cargar(r["detalle"])
        r["cambios"] = cargar(r["cambios"]) or []
        return jsonify({"success": True, "data": r})
    except Exception as e:
        return error_interno(e, "detalle_bitacora")
    finally:
        if conexion:
            conexion.close()
