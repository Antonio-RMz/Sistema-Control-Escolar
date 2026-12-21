"""Histórico de certificados de Informática (formato DGCFT): un renglón por cada emisión.

El front (Laravel) arma el certificado y asigna el folio; aquí solo se registra y se consulta.
"""
import datetime
import json
import re

import pymysql

from app.config.conexion import get_connection

TABLA_NO_EXISTE = 1146
AVISO_SIN_TABLA = ("El histórico de certificados no está disponible: falta ejecutar "
                   "scripts/2026-12-21_certificados_informatica.sql.")
MAX_ASIGNATURAS = 20


class CertificadoInfError(Exception):
    def __init__(self, mensaje, status=400):
        super().__init__(mensaje)
        self.status = status


def _ahora_mexico():
    try:
        from zoneinfo import ZoneInfo
        return datetime.datetime.now(ZoneInfo("America/Mexico_City")).replace(tzinfo=None)
    except Exception:
        return datetime.datetime.utcnow() - datetime.timedelta(hours=6)


def _texto(data, campo, maximo, requerido=True):
    v = str(data.get(campo) or "").strip()
    if requerido and not v:
        raise CertificadoInfError(f"Falta el dato: {campo}.")
    if len(v) > maximo:
        raise CertificadoInfError(f"El dato {campo} es muy largo.")
    return v or None


def _fecha(data, campo):
    v = str(data.get(campo) or "").strip()[:10]
    try:
        return datetime.date.fromisoformat(v)
    except ValueError:
        raise CertificadoInfError(f"La fecha {campo} no es válida.")


def _entero(data, campo, minimo, maximo):
    try:
        v = int(data.get(campo))
    except (TypeError, ValueError):
        raise CertificadoInfError(f"El dato {campo} no es válido.")
    if not minimo <= v <= maximo:
        raise CertificadoInfError(f"El dato {campo} está fuera de rango.")
    return v


def _normalizar(data):
    if not isinstance(data, dict):
        raise CertificadoInfError("Datos del certificado no válidos.")
    folio = _texto(data, "folio", 12)
    if not re.fullmatch(r"\d{7,12}", folio):
        raise CertificadoInfError("El folio no es válido.")
    asignaturas = data.get("asignaturas")
    if not isinstance(asignaturas, list) or not 1 <= len(asignaturas) <= MAX_ASIGNATURAS:
        raise CertificadoInfError("Las asignaturas del certificado no son válidas.")
    limpias = []
    for a in asignaturas:
        if not isinstance(a, dict):
            raise CertificadoInfError("Las asignaturas del certificado no son válidas.")
        nombre = _texto(a, "nombre", 60)
        limpias.append({"nombre": nombre, "calificacion": _entero(a, "calificacion", 6, 10)})
    return {
        "folio": folio,
        "idAlumno": _entero(data, "id_alumno", 1, 2_147_483_647),
        "curso": _texto(data, "curso", 30),
        "carrera": _texto(data, "carrera", 100),
        "nombreAlumno": _texto(data, "nombre_alumno", 255),
        "matricula": _texto(data, "matricula", 30),
        "asignaturas": json.dumps(limpias, ensure_ascii=False),
        "totalAsignaturas": _entero(data, "total_asignaturas", len(limpias), MAX_ASIGNATURAS),
        "promedio": _entero(data, "promedio", 6, 10),
        "fechaInicio": _fecha(data, "fecha_inicio"),
        "fechaFin": _fecha(data, "fecha_fin"),
        "fechaExpedicion": _fecha(data, "fecha_expedicion"),
        "libro": _texto(data, "libro", 8, requerido=False),
        "emitidoPor": _texto(data, "emitido_por", 255, requerido=False),
    }


def _serializar(row):
    for k in ("fechaInicio", "fechaFin", "fechaExpedicion"):
        if row.get(k):
            row[k] = row[k].isoformat()
    if row.get("emitidoAt"):
        row["emitidoAt"] = row["emitidoAt"].strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(row.get("asignaturas"), str):
        row["asignaturas"] = json.loads(row["asignaturas"])
    return row


class CertificadosInfService:

    @staticmethod
    def registrar(data):
        registro = _normalizar(data)
        registro["emitidoAt"] = _ahora_mexico()
        conexion = get_connection()
        try:
            with conexion.cursor() as cursor:
                columnas = ", ".join(registro)
                marcas = ", ".join(["%s"] * len(registro))
                cursor.execute(f"INSERT INTO tb_certificados_inf ({columnas}) VALUES ({marcas})",
                               list(registro.values()))   # columnas de una lista fija
                nuevo = cursor.lastrowid
            conexion.commit()
            return {"success": True, "id": nuevo}
        except pymysql.err.ProgrammingError as e:
            conexion.rollback()
            if e.args and e.args[0] == TABLA_NO_EXISTE:
                raise CertificadoInfError(AVISO_SIN_TABLA, 503)
            raise
        finally:
            conexion.close()

    @staticmethod
    def listar(search="", limit=20, offset=0):
        try:
            limit = max(1, min(int(limit), 100))
            offset = max(0, int(offset))
        except (TypeError, ValueError):
            limit, offset = 20, 0
        where, valores = "", []
        search = (search or "").strip()
        if search:
            like = f"%{search}%"
            where = "WHERE c.folio LIKE %s OR c.nombreAlumno LIKE %s OR c.matricula LIKE %s"
            valores = [like, like, like]
        conexion = get_connection()
        try:
            with conexion.cursor(pymysql.cursors.DictCursor) as cursor:
                cursor.execute(f"SELECT COUNT(*) AS total FROM tb_certificados_inf c {where}", valores)
                total = cursor.fetchone()["total"]
                # emision: 1 = primera vez que se emitió ese folio; 2, 3… = reimpresiones
                cursor.execute(f"""
                    SELECT c.id, c.folio, c.idAlumno, c.curso, c.carrera, c.nombreAlumno, c.matricula,
                           c.promedio, c.fechaExpedicion, c.emitidoPor, c.emitidoAt, c.emision
                    FROM (
                        SELECT t.*, ROW_NUMBER() OVER (PARTITION BY t.folio ORDER BY t.id) AS emision
                        FROM tb_certificados_inf t
                    ) c {where}
                    ORDER BY c.emitidoAt DESC, c.id DESC
                    LIMIT %s OFFSET %s
                """, valores + [limit, offset])
                datos = [_serializar(r) for r in cursor.fetchall()]
            return {"success": True, "data": datos, "total": total}
        except pymysql.err.ProgrammingError as e:
            if e.args and e.args[0] == TABLA_NO_EXISTE:
                raise CertificadoInfError(AVISO_SIN_TABLA, 503)
            raise
        finally:
            conexion.close()

    @staticmethod
    def obtener(id_certificado):
        conexion = get_connection()
        try:
            with conexion.cursor(pymysql.cursors.DictCursor) as cursor:
                cursor.execute("SELECT * FROM tb_certificados_inf WHERE id = %s", (id_certificado,))
                row = cursor.fetchone()
            if not row:
                raise CertificadoInfError("El certificado no existe.", 404)
            return {"success": True, "data": _serializar(row)}
        except pymysql.err.ProgrammingError as e:
            if e.args and e.args[0] == TABLA_NO_EXISTE:
                raise CertificadoInfError(AVISO_SIN_TABLA, 503)
            raise
        finally:
            conexion.close()
