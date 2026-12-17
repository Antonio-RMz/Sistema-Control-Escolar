"""Documentos que entrega el alumno al inscribirse: si dejó el original y cuántas copias.

Trabaja con el cursor de quien llama, para guardarse en la misma transacción que el alumno.
"""
import pymysql

TIPOS = (
    "ACTA_NACIMIENTO",
    "CURP",
    "CERTIFICADO_SECUNDARIA",
    "INE_TUTOR",
    "EQUIVALENCIA",
    "CERTIFICADO_PARCIAL",
    "CERTIFICADO_ORIGINAL",
    "FOTOGRAFIAS",
)
SIN_ORIGINAL = ("FOTOGRAFIAS",)   # solo se cuenta la cantidad
MAX_COPIAS = 99
TABLA_NO_EXISTE = 1146

AVISO_SIN_TABLA = "Los documentos no se guardaron: falta ejecutar scripts/2026-12-17_alumno_documentos.sql."


def normalizar(documentos):
    """{tipo: {original, copias}} → {tipo: (original 0/1, copias)}. Los tipos que no vienen no se tocan."""
    if not isinstance(documentos, dict):
        raise ValueError("Los documentos del alumno no tienen el formato esperado.")
    limpio = {}
    for tipo, d in documentos.items():
        if tipo not in TIPOS or not isinstance(d, dict):
            raise ValueError(f"Documento no reconocido: {tipo}.")
        try:
            copias = int(d.get("copias") or 0)
        except (TypeError, ValueError):
            raise ValueError("El número de copias debe ser un número entero.")
        if not 0 <= copias <= MAX_COPIAS:
            raise ValueError(f"El número de copias debe estar entre 0 y {MAX_COPIAS}.")
        original = 1 if d.get("original") is True and tipo not in SIN_ORIGINAL else 0
        limpio[tipo] = (original, copias)
    return limpio


def leer(cursor, id_alumno):
    """Todos los tipos con lo entregado, o None si la tabla todavía no existe."""
    try:
        cursor.execute("SELECT tipo, original, copias FROM tb_alumno_documentos WHERE idAlumno = %s", (id_alumno,))
    except pymysql.err.ProgrammingError as e:
        if e.args[0] == TABLA_NO_EXISTE:
            return None
        raise
    filas = {f["tipo"]: f for f in cursor.fetchall()}
    return {
        t: {"original": bool(filas[t]["original"]) if t in filas else False,
            "copias": int(filas[t]["copias"]) if t in filas else 0}
        for t in TIPOS
    }


def guardar(cursor, id_alumno, documentos, usuario, fecha):
    """Guarda lo ya normalizado. Devuelve un aviso si la tabla no existe; si no, None."""
    actuales = leer(cursor, id_alumno)
    if actuales is None:
        return AVISO_SIN_TABLA if any(o or c for o, c in documentos.values()) else None
    for tipo, (original, copias) in documentos.items():
        if (int(actuales[tipo]["original"]), actuales[tipo]["copias"]) == (original, copias):
            continue   # sin cambios: conservar quién y cuándo lo capturó
        if not original and not copias:
            cursor.execute("DELETE FROM tb_alumno_documentos WHERE idAlumno = %s AND tipo = %s", (id_alumno, tipo))
            continue
        cursor.execute("""
            INSERT INTO tb_alumno_documentos (idAlumno, tipo, original, copias, updateBy, updateAt)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE original = VALUES(original), copias = VALUES(copias),
                                    updateBy = VALUES(updateBy), updateAt = VALUES(updateAt)
        """, (id_alumno, tipo, original, copias, usuario, fecha))
    return None
