"""
Nómina de docentes por quincena (script scripts/2026-12-31_nomina_docentes.sql).

Se paga lo que el biométrico confirma: por cada clase del horario se calcula qué parte cubrió el
docente según sus marcajes, y esas horas se separan en BGNE o BTI por la clave del grupo.

    IMPORTE   = (horas BGNE + horas BTI) × tarifa del docente
    PGO BRUTO = IMPORTE + EXTRA
    NETO      = PGO BRUTO − GAST

Las clases de cada día salen con las mismas reglas que el TOT de "Horas Laboradas" y el importador:
sin prehorarios, solo materias del nivel actual del grupo, y en BTI un módulo de ~50 min es 1 hora.
"""
import datetime
import io
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

import pymysql

from app.config.conexion import get_connection
from app.services.asistencias_service import _a_td

VENTANA = timedelta(minutes=45)     # marcajes que cuentan para un bloque de clases (igual que el importador)
TOLERANCIA = timedelta(minutes=5)   # llegar hasta 5 min tarde o salir 5 min antes no descuenta
MAX_DIAS = 62
CENTAVO = Decimal("0.01")

_DIAS_LETRA = ["L", "M", "M", "J", "V", "S", "D"]


def _dinero(v):
    return Decimal(str(v or 0)).quantize(CENTAVO, rounding=ROUND_HALF_UP)


def _fecha(v):
    if isinstance(v, datetime.datetime):
        return v.date()
    if isinstance(v, datetime.date):
        return v
    return datetime.datetime.strptime(str(v), "%Y-%m-%d").date()


def _horas(h):
    h = round(h, 2)
    return int(h) if float(h).is_integer() else h


def _es_bti(clave):
    return str(clave or "").upper().startswith("BTI")


def _horas_pagables(ini, fin, bti):
    """Duración de un módulo en horas; en BTI un módulo de 42 a 63 min cuenta como 1 hora (igual que el TOT)."""
    h = (fin - ini).total_seconds() / 3600.0
    if bti and 0.7 <= h <= 1.05:
        return 1.0
    return h


def _clases_del_dia(horarios, fecha):
    """Módulos del docente ese día: [(ini, fin, es_bti, horas_pagables)] sin repetir horario."""
    dia = fecha.weekday() + 1
    por_hora = {}
    for h in horarios:
        if h["diaSemana"] != dia or not (_fecha(h["fechaInicio"]) <= fecha <= _fecha(h["fechaFin"])):
            continue
        if h["id_nivel_materia"] is not None and h["id_nivel_materia"] != h["id_nivel_grupo"]:
            continue
        ini, fin = _a_td(h["horaInicio"]), _a_td(h["horaFin"])
        if ini is None or fin is None or fin <= ini:
            continue
        por_hora[(ini, fin)] = h   # mismo criterio que el TOT: una materia por horario
    clases = []
    for (ini, fin), h in sorted(por_hora.items()):
        bti = _es_bti(h["clave"])
        clases.append((ini, fin, bti, _horas_pagables(ini, fin, bti)))
    return clases


def _horas_reales(clases, marcajes):
    """
    Horas cubiertas por los marcajes, separadas en (bgne, bti).
    Clases seguidas o encimadas forman un bloque: basta con marcar al llegar y al salir del bloque.
    Cada módulo se paga en proporción a lo que cubre [primer marcaje, último marcaje] del bloque.
    """
    bloques = []
    for c in clases:
        if bloques and c[0] <= bloques[-1]["fin"]:
            bloques[-1]["fin"] = max(bloques[-1]["fin"], c[1])
            bloques[-1]["clases"].append(c)
        else:
            bloques.append({"ini": c[0], "fin": c[1], "clases": [c]})

    bgne = bti = 0.0
    for b in bloques:
        dentro = [t for t in marcajes if b["ini"] - VENTANA <= t <= b["fin"] + VENTANA]
        if len(dentro) < 2:
            continue   # sin marcaje de entrada y salida no hay horas confirmadas
        entrada, salida = dentro[0], dentro[-1]
        for ini, fin, es_bti, horas in b["clases"]:
            desde = ini if entrada <= ini + TOLERANCIA else entrada
            hasta = fin if salida >= fin - TOLERANCIA else salida
            cubierto = max(0.0, (min(fin, hasta) - max(ini, desde)).total_seconds())
            parte = horas * cubierto / (fin - ini).total_seconds()
            if es_bti:
                bti += parte
            else:
                bgne += parte
    return round(bgne, 2), round(bti, 2)


class NominaDocentesService:

    @staticmethod
    def _rango(fecha_inicio, fecha_fin):
        try:
            ini = datetime.datetime.strptime(fecha_inicio or "", "%Y-%m-%d").date()
            fin = datetime.datetime.strptime(fecha_fin or "", "%Y-%m-%d").date()
        except ValueError:
            raise ValueError("Las fechas deben tener el formato AAAA-MM-DD")
        if ini > fin:
            raise ValueError("La fecha de inicio debe ser anterior o igual a la de fin")
        if (fin - ini).days + 1 > MAX_DIAS:
            raise ValueError(f"El periodo no puede pasar de {MAX_DIAS} días")
        return ini, fin

    @staticmethod
    def _tablas_listas(cursor):
        cursor.execute("""
            SELECT TABLE_NAME FROM information_schema.TABLES
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME IN ('tb_docentes_tarifas', 'tb_nomina_docentes_ajustes')
        """)
        return len(cursor.fetchall()) == 2

    @staticmethod
    def calcular(fecha_inicio, fecha_fin):
        ini, fin = NominaDocentesService._rango(fecha_inicio, fecha_fin)
        fechas = [ini + timedelta(days=i) for i in range((fin - ini).days + 1)]

        conexion = get_connection()
        cursor = conexion.cursor(pymysql.cursors.DictCursor)
        try:
            if not NominaDocentesService._tablas_listas(cursor):
                raise ValueError("Falta ejecutar el script scripts/2026-12-31_nomina_docentes.sql en la base de datos")

            cursor.execute("""
                SELECT 1 FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tb_asistencias_docentes' AND COLUMN_NAME = 'marcajes'
            """)
            con_marcajes = cursor.fetchone() is not None

            cursor.execute("""
                SELECT d.idDocente AS id_docente,
                       TRIM(CONCAT_WS(' ', d.nombreDocente, d.apPaternoDocente, d.apMaternoDocente)) AS docente,
                       NULLIF(TRIM(d.idBiometrico), '') AS id_biometrico,
                       COALESCE(t.tarifa, 0) AS tarifa
                FROM tb_docentes d
                LEFT JOIN tb_docentes_tarifas t ON t.id_docente = d.idDocente
                WHERE d.statusDocente = 'ACTIVO'
                ORDER BY d.nombreDocente, d.apPaternoDocente, d.apMaternoDocente
            """)
            docentes = cursor.fetchall()

            cursor.execute("""
                SELECT h.id_docente, h.diaSemana, h.horaInicio, h.horaFin, g.clave,
                       g.fechaInicio, g.fechaFin,
                       g.id_nivel_academico AS id_nivel_grupo, m.id_nivel_academico AS id_nivel_materia
                FROM tb_horarios h
                JOIN tb_grupos g ON g.id = h.id_grupo
                LEFT JOIN tb_materias m ON m.id = h.id_materia
                WHERE g.fechaInicio <= %s AND g.fechaFin >= %s
                  AND (h.es_prehorario IS NULL OR h.es_prehorario = 0)
            """, (fin, ini))
            horarios = {}
            for h in cursor.fetchall():
                horarios.setdefault(h["id_docente"], []).append(h)

            cursor.execute(f"""
                SELECT id_docente, fecha{', marcajes' if con_marcajes else ''}
                FROM tb_asistencias_docentes WHERE fecha BETWEEN %s AND %s
            """, (ini, fin))
            asistencias = {}
            for a in cursor.fetchall():
                asistencias[(a["id_docente"], _fecha(a["fecha"]))] = a.get("marcajes")

            cursor.execute("""
                SELECT id_docente, extra, gastos, nota FROM tb_nomina_docentes_ajustes
                WHERE fecha_inicio = %s AND fecha_fin = %s
            """, (ini, fin))
            ajustes = {a["id_docente"]: a for a in cursor.fetchall()}
        finally:
            cursor.close()
            conexion.close()

        filas = []
        dias_sin_marcajes = 0
        tot = {k: Decimal("0") for k in ("importe", "extra", "gastos", "bruto", "neto")}
        tot_h = {"bgne": 0.0, "bti": 0.0, "programadas": 0.0}

        for d in docentes:
            dias = []
            h_bgne = h_bti = h_prog = 0.0
            for f in fechas:
                clases = _clases_del_dia(horarios.get(d["id_docente"], []), f)
                programadas = round(sum(c[3] for c in clases), 2)
                registro = (d["id_docente"], f) in asistencias
                marcajes_txt = asistencias.get((d["id_docente"], f))
                if clases and registro and marcajes_txt is None:
                    dias_sin_marcajes += 1
                marcajes = sorted(t for t in (_a_td(x) for x in (marcajes_txt or "").split(",") if x.strip())
                                  if t is not None)
                bgne, bti = _horas_reales(clases, marcajes) if clases else (0.0, 0.0)
                h_bgne += bgne
                h_bti += bti
                h_prog += programadas
                dias.append({"fecha": f.isoformat(), "bgne": _horas(bgne), "bti": _horas(bti),
                             "programadas": _horas(programadas), "con_registro": registro})

            aj = ajustes.get(d["id_docente"]) or {}
            extra, gastos = _dinero(aj.get("extra")), _dinero(aj.get("gastos"))
            if h_prog == 0 and h_bgne == 0 and h_bti == 0 and not extra and not gastos:
                continue   # sin clases ni ajustes en la quincena: no entra a la nómina

            tarifa = _dinero(d["tarifa"])
            h_bgne, h_bti = round(h_bgne, 2), round(h_bti, 2)
            importe = _dinero((Decimal(str(h_bgne)) + Decimal(str(h_bti))) * tarifa)
            bruto = importe + extra
            neto = bruto - gastos

            for k, v in (("importe", importe), ("extra", extra), ("gastos", gastos), ("bruto", bruto), ("neto", neto)):
                tot[k] += v
            tot_h["bgne"] += h_bgne
            tot_h["bti"] += h_bti
            tot_h["programadas"] += h_prog

            filas.append({
                "id_docente": d["id_docente"],
                "docente": d["docente"],
                "sin_biometrico": d["id_biometrico"] is None,
                "dias": dias,
                "horas_bgne": _horas(h_bgne),
                "horas_bti": _horas(h_bti),
                "horas_total": _horas(h_bgne + h_bti),
                "horas_programadas": _horas(h_prog),
                "tarifa": float(tarifa),
                "importe": float(importe),
                "extra": float(extra),
                "gastos": float(gastos),
                "nota": aj.get("nota") or "",
                "bruto": float(bruto),
                "neto": float(neto),
            })

        avisos = []
        if not asistencias:
            avisos.append("No hay asistencias del biométrico importadas en este periodo: todas las horas salen en 0.")
        if not con_marcajes:
            avisos.append("La base no guarda los marcajes del biométrico (falta el script de nómina): no se pueden confirmar horas.")
        elif dias_sin_marcajes:
            avisos.append(f"{dias_sin_marcajes} día(s) se importaron sin marcajes: vuelve a importar el biométrico de esta quincena.")
        sin_bio = [f["docente"] for f in filas if f["sin_biometrico"]]
        if sin_bio:
            avisos.append("Sin ID biométrico (nunca tendrán horas): " + ", ".join(sin_bio) + ".")
        sin_tarifa = [f["docente"] for f in filas if f["horas_total"] and not f["tarifa"]]
        if sin_tarifa:
            avisos.append("Con horas pero sin tarifa: " + ", ".join(sin_tarifa) + ".")

        return {
            "fecha_inicio": ini.isoformat(),
            "fecha_fin": fin.isoformat(),
            "fechas": [f.isoformat() for f in fechas],
            "docentes": filas,
            "totales": {
                "horas_bgne": _horas(tot_h["bgne"]),
                "horas_bti": _horas(tot_h["bti"]),
                "horas_total": _horas(tot_h["bgne"] + tot_h["bti"]),
                "horas_programadas": _horas(tot_h["programadas"]),
                **{k: float(v) for k, v in tot.items()},
            },
            "avisos": avisos,
        }

    @staticmethod
    def _monto(valor, nombre):
        try:
            m = _dinero(valor)
        except Exception:
            raise ValueError(f"{nombre} debe ser un número")
        if m < 0 or m > Decimal("999999.99"):
            raise ValueError(f"{nombre} debe estar entre 0 y 999,999.99")
        return m

    @staticmethod
    def guardar_tarifa(id_docente, datos, usuario=None):
        tarifa = NominaDocentesService._monto(datos.get("tarifa"), "La tarifa")
        conexion = get_connection()
        cursor = conexion.cursor()
        try:
            cursor.execute("SELECT 1 FROM tb_docentes WHERE idDocente = %s", (id_docente,))
            if not cursor.fetchone():
                raise LookupError("El docente no existe")
            cursor.execute("""
                INSERT INTO tb_docentes_tarifas (id_docente, tarifa, updated_by)
                VALUES (%s, %s, %s)
                ON DUPLICATE KEY UPDATE tarifa = VALUES(tarifa), updated_by = VALUES(updated_by)
            """, (id_docente, tarifa, usuario))
            conexion.commit()
            return {"id_docente": id_docente, "tarifa": float(tarifa)}
        finally:
            cursor.close()
            conexion.close()

    @staticmethod
    def guardar_ajuste(id_docente, datos, usuario=None):
        ini, fin = NominaDocentesService._rango(datos.get("fecha_inicio"), datos.get("fecha_fin"))
        extra = NominaDocentesService._monto(datos.get("extra"), "EXTRA")
        gastos = NominaDocentesService._monto(datos.get("gastos"), "GAST")
        nota = (str(datos.get("nota") or "").strip())[:255] or None
        conexion = get_connection()
        cursor = conexion.cursor()
        try:
            cursor.execute("SELECT 1 FROM tb_docentes WHERE idDocente = %s", (id_docente,))
            if not cursor.fetchone():
                raise LookupError("El docente no existe")
            cursor.execute("""
                INSERT INTO tb_nomina_docentes_ajustes (id_docente, fecha_inicio, fecha_fin, extra, gastos, nota, updated_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE extra = VALUES(extra), gastos = VALUES(gastos), nota = VALUES(nota),
                                        updated_by = VALUES(updated_by)
            """, (id_docente, ini, fin, extra, gastos, nota, usuario))
            conexion.commit()
            return {"id_docente": id_docente, "extra": float(extra), "gastos": float(gastos), "nota": nota or ""}
        finally:
            cursor.close()
            conexion.close()

    @staticmethod
    def excel(fecha_inicio, fecha_fin):
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter

        datos = NominaDocentesService.calcular(fecha_inicio, fecha_fin)
        fechas = [_fecha(f) for f in datos["fechas"]]

        wb = Workbook()
        ws = wb.active
        ws.title = "Nómina"

        delgado = Side(style="thin", color="999999")
        borde = Border(left=delgado, right=delgado, top=delgado, bottom=delgado)
        centro = Alignment(horizontal="center", vertical="center", wrap_text=True)
        negrita = Font(bold=True)
        fin_semana = PatternFill("solid", fgColor="DCE9F5")
        relleno_bgne = PatternFill("solid", fgColor="D9F0EF")
        relleno_bti = PatternFill("solid", fgColor="FCE3D6")
        relleno_total = PatternFill("solid", fgColor="F8D7F5")
        moneda = '"$"#,##0.00'
        horas = '0.00'

        n_dias = len(fechas)
        resumen = ["H. BGNE", "H. BTI", "H. TOTAL", "C", "IMPORTE", "EXTRA", "PGO. BRUTO", "GAST", "NETO"]
        ultima = 1 + n_dias + len(resumen)

        ws.cell(row=1, column=1, value=f"Nómina docente del {fechas[0]:%d/%m/%Y} al {fechas[-1]:%d/%m/%Y}").font = Font(bold=True, size=13)
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ultima)

        ws.cell(row=2, column=1, value="DOCENTE")
        ws.merge_cells(start_row=2, start_column=1, end_row=3, end_column=1)
        for i, f in enumerate(fechas):
            col = 2 + i
            ws.cell(row=2, column=col, value=_DIAS_LETRA[f.weekday()])
            ws.cell(row=3, column=col, value=f.day)
        for j, titulo in enumerate(resumen):
            col = 2 + n_dias + j
            ws.cell(row=2, column=col, value=titulo)
            ws.merge_cells(start_row=2, start_column=col, end_row=3, end_column=col)

        for fila in (2, 3):
            for col in range(1, ultima + 1):
                c = ws.cell(row=fila, column=col)
                c.font, c.alignment, c.border = negrita, centro, borde
                if 2 <= col < 2 + n_dias and fechas[col - 2].weekday() >= 5:
                    c.fill = fin_semana

        r = 4
        for d in datos["docentes"]:
            ws.cell(row=r, column=1, value=d["docente"])
            for i, dia in enumerate(d["dias"]):
                total = (dia["bgne"] or 0) + (dia["bti"] or 0)
                c = ws.cell(row=r, column=2 + i, value=total if total else None)
                c.number_format = horas
                if fechas[i].weekday() >= 5:
                    c.fill = fin_semana
            valores = [d["horas_bgne"], d["horas_bti"], d["horas_total"], d["tarifa"],
                       d["importe"], d["extra"], d["bruto"], d["gastos"], d["neto"]]
            for j, v in enumerate(valores):
                c = ws.cell(row=r, column=2 + n_dias + j, value=v)
                c.number_format = horas if j < 3 else moneda
                if j == 0:
                    c.fill = relleno_bgne
                elif j == 1:
                    c.fill = relleno_bti
            for col in range(1, ultima + 1):
                ws.cell(row=r, column=col).border = borde
                if col > 1:
                    ws.cell(row=r, column=col).alignment = Alignment(horizontal="center")
            r += 1

        t = datos["totales"]
        ws.cell(row=r, column=1, value="TOTAL")
        totales = {0: t["horas_bgne"], 1: t["horas_bti"], 2: t["horas_total"], 4: t["importe"],
                   5: t["extra"], 6: t["bruto"], 7: t["gastos"], 8: t["neto"]}
        for j, v in totales.items():
            c = ws.cell(row=r, column=2 + n_dias + j, value=v)
            c.number_format = horas if j < 3 else moneda
        for col in range(1, ultima + 1):
            c = ws.cell(row=r, column=col)
            c.fill, c.font, c.border = relleno_total, negrita, borde

        ws.column_dimensions["A"].width = 40
        for i in range(n_dias):
            ws.column_dimensions[get_column_letter(2 + i)].width = 6
        for j in range(len(resumen)):
            ws.column_dimensions[get_column_letter(2 + n_dias + j)].width = 12
        ws.freeze_panes = "B4"
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1
        ws.sheet_properties.pageSetUpPr.fitToPage = True

        if datos["avisos"]:
            r += 2
            for aviso in datos["avisos"]:
                ws.cell(row=r, column=1, value=aviso).font = Font(italic=True, color="9A3412")
                r += 1

        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue(), f"nomina_docentes_{fechas[0]:%Y%m%d}_{fechas[-1]:%Y%m%d}.xlsx"
