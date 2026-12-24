"""
Tickets: reportes de errores del sistema.

El equipo de QA levanta el ticket (qué falla, en qué módulo, a quién afecta, prioridad y capturas). El admin lo
atiende: lo pasa a EN_PROCESO, lo marca RESUELTO o NO_PROCEDE y puede cambiar la prioridad. Cuando está RESUELTO,
QA lo vuelve a probar: si quedó, lo cierra; si sigue fallando, lo reabre. Todo queda en el historial.

Quién puede hacer qué lo valida Laravel (permiso "tickets" y solo ADMIN para estatus/prioridad); aquí se validan
los datos y las transiciones. Las imágenes viven en el almacenamiento privado de Laravel; aquí solo su ruta.
"""
from app.config.conexion import get_connection
from app.services.alumnos_service import get_mexico_now

PRIORIDADES = {"BAJA": "Baja", "MEDIA": "Media", "ALTA": "Alta", "CRITICA": "Crítica"}
ESTATUS = {"ABIERTO": "Abierto", "EN_PROCESO": "En proceso", "RESUELTO": "Resuelto", "CERRADO": "Cerrado",
           "NO_PROCEDE": "No procede"}
# Estatus que pone el admin (CERRADO lo pone QA al verificar; ABIERTO al reabrir)
ESTATUS_ADMIN = ("ABIERTO", "EN_PROCESO", "RESUELTO", "NO_PROCEDE")
MODULOS = {
    "ALUMNOS": "Alumnos", "ONLINE": "Alumnos online", "DOCENTES": "Docentes", "GRUPOS": "Grupos",
    "CALIFICACIONES": "Captura de calificaciones", "KARDEX": "Kárdex", "HORARIOS": "Horarios",
    "ASISTENCIAS": "Asistencias", "IMPRIMIR": "Imprimir / formatos", "MATERIAS": "Materias y planes",
    "GENERACIONES": "Generaciones", "PERSONAL": "Personal y permisos", "ESTADOS_CUENTA": "Estados de cuenta",
    "MOODLE": "Moodle", "OTRO": "Otro",
}
MAX_IMAGENES = 6


class TicketError(Exception):
    def __init__(self, mensaje, status=400):
        super().__init__(mensaje)
        self.status = status


def _ahora():
    # Hora de México sin zona (la columna es DATETIME)
    return get_mexico_now().replace(tzinfo=None, microsecond=0)


def _fecha(v):
    return v.strftime("%Y-%m-%d %H:%M") if v else None


def _texto(data, campo, maximo, requerido=False, nombre=None):
    valor = str(data.get(campo) or "").strip()
    if requerido and not valor:
        raise TicketError(f"Escribe {nombre or campo}.")
    if len(valor) > maximo:
        raise TicketError(f"{(nombre or campo).capitalize()} no puede pasar de {maximo} caracteres.")
    return valor or None


def _imagenes_validas(imagenes):
    """Metadatos que manda Laravel después de guardar cada archivo."""
    salida = []
    for img in imagenes or []:
        ruta = str((img or {}).get("ruta") or "").strip()
        if not ruta.startswith("tickets/") or ".." in ruta:
            raise TicketError("Ruta de imagen no válida.")
        salida.append({
            "ruta": ruta[:255],
            "nombre_original": str(img.get("nombre_original") or "")[:200] or None,
            "mime": str(img.get("mime") or "")[:50] or None,
            "tamano": int(img.get("tamano") or 0) or None,
        })
    return salida


def _guardar_imagenes(cur, id_ticket, imagenes, usuario, ahora, id_historial=None):
    for img in imagenes:
        cur.execute("""
            INSERT INTO tb_ticket_imagenes (id_ticket, id_historial, ruta, nombre_original, mime, tamano, subido_por, creado_en)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """, (id_ticket, id_historial, img["ruta"], img["nombre_original"], img["mime"], img["tamano"], usuario, ahora))


def _historial(cur, id_ticket, tipo, usuario, nombre, ahora, texto=None, anterior=None, nuevo=None):
    cur.execute("""
        INSERT INTO tb_ticket_historial (id_ticket, tipo, texto, valor_anterior, valor_nuevo, usuario, usuario_nombre, creado_en)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
    """, (id_ticket, tipo, texto, anterior, nuevo, usuario, nombre, ahora))
    return cur.lastrowid


def _ticket(cur, id_ticket, bloquear=False):
    cur.execute(f"SELECT * FROM tb_tickets WHERE id = %s{' FOR UPDATE' if bloquear else ''}", (id_ticket,))
    t = cur.fetchone()
    if not t:
        raise TicketError("El ticket no existe.", 404)
    return t


_COLUMNAS_DETALLE = {"ok": False}


def _tiene_columnas_detalle(cur):
    """pasos y esperado los agrega scripts/2026-12-24_tickets_pasos_esperado.sql; sin ellas todo va en descripcion."""
    if not _COLUMNAS_DETALLE["ok"]:
        cur.execute("SHOW COLUMNS FROM tb_tickets WHERE Field IN ('pasos', 'esperado')")
        _COLUMNAS_DETALLE["ok"] = len(cur.fetchall()) == 2
    return _COLUMNAS_DETALLE["ok"]


def _fila(t):
    return {
        "id": t["id"], "folio": f"T-{t['id']:04d}", "titulo": t["titulo"], "descripcion": t.get("descripcion"),
        "pasos": t.get("pasos"), "esperado": t.get("esperado"),
        "modulo": t["modulo"], "modulo_txt": MODULOS.get(t["modulo"], t["modulo"]), "afectado": t.get("afectado"),
        "prioridad": t["prioridad"], "estatus": t["estatus"],
        "reportado_por": t["reportado_por"], "reportado_nombre": t.get("reportado_nombre") or t["reportado_por"],
        "creado_en": _fecha(t["creado_en"]), "actualizado_en": _fecha(t["actualizado_en"]),
        "resuelto_en": _fecha(t.get("resuelto_en")), "cerrado_en": _fecha(t.get("cerrado_en")),
    }


class TicketsService:

    @staticmethod
    def catalogos():
        return {"prioridades": PRIORIDADES, "estatus": ESTATUS, "modulos": MODULOS, "max_imagenes": MAX_IMAGENES}

    @staticmethod
    def listar(filtros):
        where, vals = [], []
        estatus = str(filtros.get("estatus") or "").upper()
        if estatus == "PENDIENTES":
            where.append("t.estatus IN ('ABIERTO', 'EN_PROCESO')")
        elif estatus in ESTATUS:
            where.append("t.estatus = %s")
            vals.append(estatus)
        if str(filtros.get("prioridad") or "").upper() in PRIORIDADES:
            where.append("t.prioridad = %s")
            vals.append(filtros["prioridad"].upper())
        if str(filtros.get("modulo") or "").upper() in MODULOS:
            where.append("t.modulo = %s")
            vals.append(filtros["modulo"].upper())
        q = str(filtros.get("q") or "").strip()
        if q:
            folio = q.upper().replace("T-", "")
            where.append("(t.titulo LIKE %s OR t.descripcion LIKE %s OR t.afectado LIKE %s OR t.reportado_nombre LIKE %s"
                         + (" OR t.id = %s" if folio.isdigit() else "") + ")")
            vals += [f"%{q}%"] * 4 + ([int(folio)] if folio.isdigit() else [])

        con = get_connection()
        cur = con.cursor()
        try:
            cur.execute(f"""
                SELECT t.id, t.titulo, t.modulo, t.afectado, t.prioridad, t.estatus, t.reportado_por, t.reportado_nombre,
                       t.creado_en, t.actualizado_en, t.resuelto_en, t.cerrado_en,
                       (SELECT COUNT(*) FROM tb_ticket_imagenes i WHERE i.id_ticket = t.id) AS num_imagenes,
                       (SELECT COUNT(*) FROM tb_ticket_historial h WHERE h.id_ticket = t.id AND h.tipo = 'COMENTARIO') AS num_comentarios
                FROM tb_tickets t
                {('WHERE ' + ' AND '.join(where)) if where else ''}
                ORDER BY FIELD(t.estatus, 'ABIERTO', 'EN_PROCESO', 'RESUELTO', 'NO_PROCEDE', 'CERRADO'),
                         FIELD(t.prioridad, 'CRITICA', 'ALTA', 'MEDIA', 'BAJA'), t.id DESC
                LIMIT 500
            """, vals)
            tickets = []
            for t in cur.fetchall():
                fila = _fila(t)
                fila.update({"num_imagenes": int(t["num_imagenes"]), "num_comentarios": int(t["num_comentarios"])})
                fila.pop("descripcion", None)
                tickets.append(fila)
            # Conteos por estatus, sin filtros, para los botones de la pantalla
            cur.execute("SELECT estatus, COUNT(*) AS n FROM tb_tickets GROUP BY estatus")
            conteo = {e: 0 for e in ESTATUS}
            for r in cur.fetchall():
                conteo[r["estatus"]] = int(r["n"])
            conteo["PENDIENTES"] = conteo["ABIERTO"] + conteo["EN_PROCESO"]
            conteo["TODOS"] = sum(conteo[e] for e in ESTATUS)
            return {"success": True, "tickets": tickets, "conteo": conteo, "catalogos": TicketsService.catalogos()}, 200
        finally:
            cur.close()
            con.close()

    @staticmethod
    def detalle(id_ticket):
        con = get_connection()
        cur = con.cursor()
        try:
            t = _fila(_ticket(cur, id_ticket))
            cur.execute("SELECT id, id_historial, nombre_original, mime, tamano, subido_por, creado_en FROM tb_ticket_imagenes "
                        "WHERE id_ticket = %s ORDER BY id", (id_ticket,))
            imagenes = [{**i, "creado_en": _fecha(i["creado_en"])} for i in cur.fetchall()]
            cur.execute("SELECT id, tipo, texto, valor_anterior, valor_nuevo, usuario, usuario_nombre, creado_en "
                        "FROM tb_ticket_historial WHERE id_ticket = %s ORDER BY id", (id_ticket,))
            historial = []
            for h in cur.fetchall():
                historial.append({**h, "usuario_nombre": h["usuario_nombre"] or h["usuario"], "creado_en": _fecha(h["creado_en"]),
                                  "imagenes": [i["id"] for i in imagenes if i["id_historial"] == h["id"]]})
            t["imagenes"] = [i for i in imagenes if not i["id_historial"]]
            t["historial"] = historial
            return {"success": True, "ticket": t, "catalogos": TicketsService.catalogos()}, 200
        finally:
            cur.close()
            con.close()

    @staticmethod
    def crear(data, usuario, nombre):
        titulo = _texto(data, "titulo", 150, True, "el título")
        pasos = _texto(data, "pasos", 5000, True, "los pasos para reproducir el error")
        esperado = _texto(data, "esperado", 5000, nombre="qué esperabas que pasara")
        descripcion = _texto(data, "descripcion", 5000, True, "qué pasó")
        afectado = _texto(data, "afectado", 150, nombre="el grupo o alumno afectado")
        modulo = str(data.get("modulo") or "").upper()
        if modulo not in MODULOS:
            raise TicketError("Elige el módulo donde ocurre el error.")
        prioridad = str(data.get("prioridad") or "MEDIA").upper()
        if prioridad not in PRIORIDADES:
            raise TicketError("Prioridad no válida.")
        imagenes = _imagenes_validas(data.get("imagenes"))
        if len(imagenes) > MAX_IMAGENES:
            raise TicketError(f"Máximo {MAX_IMAGENES} imágenes por reporte.")

        con = get_connection()
        cur = con.cursor()
        try:
            ahora = _ahora()
            if _tiene_columnas_detalle(cur):
                cur.execute("""
                    INSERT INTO tb_tickets (titulo, pasos, esperado, descripcion, modulo, afectado, prioridad, estatus,
                                            reportado_por, reportado_nombre, creado_en, actualizado_en)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, 'ABIERTO', %s, %s, %s, %s)
                """, (titulo, pasos, esperado, descripcion, modulo, afectado, prioridad, usuario, nombre, ahora, ahora))
            else:
                # Sin las columnas nuevas, los tres apartados se guardan juntos para no perder nada
                partes = [("Pasos", pasos), ("Qué esperaba", esperado), ("Qué pasó", descripcion)]
                junto = "\n\n".join(f"{k}:\n{v}" for k, v in partes if v)[:5000]
                cur.execute("""
                    INSERT INTO tb_tickets (titulo, descripcion, modulo, afectado, prioridad, estatus, reportado_por, reportado_nombre,
                                            creado_en, actualizado_en)
                    VALUES (%s, %s, %s, %s, %s, 'ABIERTO', %s, %s, %s, %s)
                """, (titulo, junto, modulo, afectado, prioridad, usuario, nombre, ahora, ahora))
            id_ticket = cur.lastrowid
            _historial(cur, id_ticket, "CREADO", usuario, nombre, ahora, nuevo="ABIERTO")
            _guardar_imagenes(cur, id_ticket, imagenes, usuario, ahora)
            con.commit()
            return {"success": True, "id": id_ticket, "folio": f"T-{id_ticket:04d}",
                    "message": f"Reporte T-{id_ticket:04d} registrado."}, 201
        except Exception:
            con.rollback()
            raise
        finally:
            cur.close()
            con.close()

    @staticmethod
    def comentar(id_ticket, data, usuario, nombre):
        texto = _texto(data, "texto", 5000, nombre="el comentario")
        imagenes = _imagenes_validas(data.get("imagenes"))
        if not texto and not imagenes:
            raise TicketError("Escribe un comentario o agrega una imagen.")
        con = get_connection()
        cur = con.cursor()
        try:
            _ticket(cur, id_ticket, bloquear=True)
            cur.execute("SELECT COUNT(*) AS n FROM tb_ticket_imagenes WHERE id_ticket = %s", (id_ticket,))
            if cur.fetchone()["n"] + len(imagenes) > MAX_IMAGENES * 3:
                raise TicketError("El ticket ya tiene demasiadas imágenes.")
            ahora = _ahora()
            id_h = _historial(cur, id_ticket, "COMENTARIO", usuario, nombre, ahora, texto=texto)
            _guardar_imagenes(cur, id_ticket, imagenes, usuario, ahora, id_h)
            cur.execute("UPDATE tb_tickets SET actualizado_en = %s WHERE id = %s", (ahora, id_ticket))
            con.commit()
            return {"success": True, "message": "Comentario agregado."}, 201
        except Exception:
            con.rollback()
            raise
        finally:
            cur.close()
            con.close()

    @staticmethod
    def _mover(id_ticket, nuevo, usuario, nombre, texto, permitidos_desde=None):
        con = get_connection()
        cur = con.cursor()
        try:
            t = _ticket(cur, id_ticket, bloquear=True)
            anterior = t["estatus"]
            if anterior == nuevo:
                raise TicketError(f"El ticket ya está {ESTATUS[nuevo].lower()}.")
            if permitidos_desde and anterior not in permitidos_desde:
                raise TicketError(f"El ticket está {ESTATUS[anterior].lower()}; esta acción no aplica.")
            ahora = _ahora()
            campos = ["estatus = %s", "actualizado_en = %s"]
            vals = [nuevo, ahora]
            if nuevo == "RESUELTO":
                campos.append("resuelto_en = %s")
                vals.append(ahora)
            if nuevo in ("CERRADO", "NO_PROCEDE"):
                campos.append("cerrado_en = %s")
                vals.append(ahora)
            if nuevo in ("ABIERTO", "EN_PROCESO"):
                campos.append("cerrado_en = NULL")
            cur.execute(f"UPDATE tb_tickets SET {', '.join(campos)} WHERE id = %s", [*vals, id_ticket])
            _historial(cur, id_ticket, "ESTATUS", usuario, nombre, ahora, texto=texto, anterior=anterior, nuevo=nuevo)
            con.commit()
            return {"success": True, "estatus": nuevo, "message": f"Ticket {ESTATUS[nuevo].lower()}."}, 200
        except Exception:
            con.rollback()
            raise
        finally:
            cur.close()
            con.close()

    @staticmethod
    def cambiar_estatus(id_ticket, data, usuario, nombre):
        """Solo ADMIN (lo valida Laravel)."""
        nuevo = str(data.get("estatus") or "").upper()
        if nuevo not in ESTATUS_ADMIN:
            raise TicketError("Estatus no válido.")
        texto = _texto(data, "texto", 5000, nombre="el comentario")
        if nuevo in ("RESUELTO", "NO_PROCEDE") and not texto:
            raise TicketError("Escribe qué se hizo (o por qué no procede), para que QA sepa qué revisar.")
        return TicketsService._mover(id_ticket, nuevo, usuario, nombre, texto)

    @staticmethod
    def verificar(id_ticket, data, usuario, nombre):
        """QA vuelve a probar un ticket RESUELTO: lo cierra si quedó o lo reabre si sigue fallando."""
        resultado = str(data.get("resultado") or "").upper()
        texto = _texto(data, "texto", 5000, nombre="el comentario")
        if resultado == "CERRAR":
            return TicketsService._mover(id_ticket, "CERRADO", usuario, nombre, texto, permitidos_desde=("RESUELTO",))
        if resultado == "REABRIR":
            if not texto:
                raise TicketError("Escribe qué sigue fallando.")
            return TicketsService._mover(id_ticket, "ABIERTO", usuario, nombre, texto, permitidos_desde=("RESUELTO",))
        raise TicketError("Resultado no válido.")

    @staticmethod
    def cambiar_prioridad(id_ticket, data, usuario, nombre):
        """Solo ADMIN (lo valida Laravel)."""
        nueva = str(data.get("prioridad") or "").upper()
        if nueva not in PRIORIDADES:
            raise TicketError("Prioridad no válida.")
        con = get_connection()
        cur = con.cursor()
        try:
            t = _ticket(cur, id_ticket, bloquear=True)
            if t["prioridad"] == nueva:
                raise TicketError(f"La prioridad ya es {PRIORIDADES[nueva].lower()}.")
            ahora = _ahora()
            cur.execute("UPDATE tb_tickets SET prioridad = %s, actualizado_en = %s WHERE id = %s", (nueva, ahora, id_ticket))
            _historial(cur, id_ticket, "PRIORIDAD", usuario, nombre, ahora, anterior=t["prioridad"], nuevo=nueva)
            con.commit()
            return {"success": True, "prioridad": nueva, "message": "Prioridad actualizada."}, 200
        except Exception:
            con.rollback()
            raise
        finally:
            cur.close()
            con.close()

    @staticmethod
    def imagen(id_imagen):
        """Ruta del archivo para que Laravel lo sirva."""
        con = get_connection()
        cur = con.cursor()
        try:
            cur.execute("SELECT id, id_ticket, ruta, nombre_original, mime FROM tb_ticket_imagenes WHERE id = %s", (id_imagen,))
            img = cur.fetchone()
            if not img:
                raise TicketError("La imagen no existe.", 404)
            return {"success": True, "imagen": img}, 200
        finally:
            cur.close()
            con.close()
