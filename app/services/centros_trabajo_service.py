import re

from app.config.conexion import get_connection


class CentrosTrabajoService:
    @staticmethod
    def get_centros_trabajo():
        conexion = get_connection()
        cursor = conexion.cursor()
        try:
            query = """
                SELECT 
                    c.id, 
                    c.clave, 
                    c.nombre, 
                    c.direccion, 
                    c.telefono, 
                    c.correo,
                    c.idPrograma, 
                    p.nombrePrograma,
                    c.idTipoPeriodo, 
                    tp.nombrePeriodo
                FROM tb_centrotrabajo c
                LEFT JOIN tb_programas p ON p.id = c.idPrograma
                LEFT JOIN tb_tipoperiodo tp ON tp.id = c.idTipoPeriodo
                ORDER BY c.id ASC
            """
            cursor.execute(query)
            return cursor.fetchall()
        finally:
            cursor.close()
            conexion.close()

    @staticmethod
    def get_by_id(id_cct):
        conexion = get_connection()
        cursor = conexion.cursor()
        try:
            query = """
                SELECT 
                    c.id, 
                    c.clave, 
                    c.nombre, 
                    c.direccion, 
                    c.telefono, 
                    c.correo,
                    c.idPrograma, 
                    p.nombrePrograma,
                    c.idTipoPeriodo, 
                    tp.nombrePeriodo
                FROM tb_centrotrabajo c
                LEFT JOIN tb_programas p ON p.id = c.idPrograma
                LEFT JOIN tb_tipoperiodo tp ON tp.id = c.idTipoPeriodo
                WHERE c.id = %s
            """
            cursor.execute(query, (id_cct,))
            return cursor.fetchone()
        finally:
            cursor.close()
            conexion.close()

    # ---------------------------------------------------------------- alta y edición (ADMIN)

    CAMPOS = ("clave", "nombre", "direccion", "telefono", "correo", "idPrograma", "idTipoPeriodo")

    @staticmethod
    def validar(data, cursor, id_actual=None):
        """Limpia y valida los datos. Devuelve (datos, error)."""
        d = {k: (" ".join(str(data.get(k)).split()) if data.get(k) not in (None, "") else None)
             for k in CentrosTrabajoService.CAMPOS}
        if not d["clave"] or not re.match(r"^[A-Za-z0-9-]{3,50}$", d["clave"]):
            return None, "La clave del centro de trabajo es obligatoria (letras, números o guion, de 3 a 50)."
        d["clave"] = d["clave"].upper()
        if not d["nombre"] or len(d["nombre"]) > 255:
            return None, "El nombre es obligatorio (hasta 255 caracteres)."
        if d["direccion"] and len(d["direccion"]) > 255:
            return None, "La dirección puede tener hasta 255 caracteres."
        if d["telefono"]:
            d["telefono"] = re.sub(r"\D", "", d["telefono"])
            if len(d["telefono"]) != 10:
                return None, "El teléfono debe tener 10 dígitos."
        if d["correo"] and (len(d["correo"]) > 100 or not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", d["correo"])):
            return None, "El correo no es válido."
        for campo, tabla, texto in (("idPrograma", "tb_programas", "programa"),
                                    ("idTipoPeriodo", "tb_tipoperiodo", "tipo de periodo")):
            if not d[campo] or not str(d[campo]).isdigit():
                return None, f"Elige el {texto}."
            cursor.execute(f"SELECT id FROM {tabla} WHERE id = %s", (int(d[campo]),))
            if not cursor.fetchone():
                return None, f"El {texto} elegido no existe."
            d[campo] = int(d[campo])
        cursor.execute("SELECT id FROM tb_centrotrabajo WHERE UPPER(clave) = %s AND id <> %s", (d["clave"], id_actual or 0))
        if cursor.fetchone():
            return None, "Ya existe un centro de trabajo con esa clave."
        return d, None

    @staticmethod
    def create_centro_trabajo(data, usuario="SISTEMA"):
        """Devuelve (respuesta, status)."""
        conexion = get_connection()
        cursor = conexion.cursor()
        try:
            d, error = CentrosTrabajoService.validar(data, cursor)
            if error:
                return {"success": False, "error": error}, 400
            cursor.execute(
                "INSERT INTO tb_centrotrabajo (clave, nombre, direccion, telefono, correo, idPrograma, idTipoPeriodo, createBy, createAt) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())",
                tuple(d[k] for k in CentrosTrabajoService.CAMPOS) + (usuario,),
            )
            conexion.commit()
            return {"success": True, "mensaje": "Centro de trabajo creado correctamente", "id": cursor.lastrowid}, 200
        finally:
            cursor.close()
            conexion.close()

    @staticmethod
    def update_centro_trabajo(id_cct, data, usuario="SISTEMA"):
        """Devuelve (respuesta, status)."""
        conexion = get_connection()
        cursor = conexion.cursor()
        try:
            cursor.execute("SELECT id FROM tb_centrotrabajo WHERE id = %s", (id_cct,))
            if not cursor.fetchone():
                return {"success": False, "error": "Centro de trabajo no encontrado"}, 404
            d, error = CentrosTrabajoService.validar(data, cursor, id_actual=id_cct)
            if error:
                return {"success": False, "error": error}, 400
            cursor.execute(
                "UPDATE tb_centrotrabajo SET clave=%s, nombre=%s, direccion=%s, telefono=%s, correo=%s, idPrograma=%s, "
                "idTipoPeriodo=%s, updateBy=%s, updateAt=NOW() WHERE id=%s",
                tuple(d[k] for k in CentrosTrabajoService.CAMPOS) + (usuario, id_cct),
            )
            conexion.commit()
            return {"success": True, "mensaje": "Centro de trabajo actualizado"}, 200
        finally:
            cursor.close()
            conexion.close()

    @staticmethod
    def catalogos():
        """Programas y tipos de periodo para el formulario."""
        conexion = get_connection()
        cursor = conexion.cursor()
        try:
            cursor.execute("SELECT id, nombrePrograma AS nombre, duracionPrograma AS duracion FROM tb_programas ORDER BY id")
            programas = cursor.fetchall()
            cursor.execute("SELECT id, nombrePeriodo AS nombre FROM tb_tipoperiodo ORDER BY id")
            periodos = cursor.fetchall()
            return {"programas": programas, "tipos_periodo": periodos}
        finally:
            cursor.close()
            conexion.close()
