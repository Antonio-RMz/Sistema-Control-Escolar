import os
import re
import datetime
from datetime import timedelta
import pandas as pd
import pymysql
from app.config.conexion import get_connection


def str_from_td(td):
    if td is None:
        return "00:00:00"
    tot_sec = int(td.total_seconds())
    hrs = tot_sec // 3600
    mins = (tot_sec % 3600) // 60
    secs = tot_sec % 60
    return f"{hrs:02d}:{mins:02d}:{secs:02d}"

def _a_td(valor):
    """time / timedelta / 'HH:MM[:SS]' → timedelta (None si no se puede)."""
    if valor is None:
        return None
    if isinstance(valor, timedelta):
        return valor
    if isinstance(valor, datetime.time):
        return timedelta(hours=valor.hour, minutes=valor.minute, seconds=valor.second)
    try:
        partes = [int(p) for p in str(valor).strip().split(':')]
        return timedelta(hours=partes[0], minutes=partes[1] if len(partes) > 1 else 0,
                         seconds=partes[2] if len(partes) > 2 else 0)
    except (ValueError, IndexError):
        return None


class AsistenciasService:
    @staticmethod
    def _tiene_columna_marcajes(cursor):
        cursor.execute("""
            SELECT 1 FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tb_asistencias_docentes' AND COLUMN_NAME = 'marcajes'
        """)
        return cursor.fetchone() is not None

    @staticmethod
    def get_detalle_asistencia_docente(id_docente, fecha_str):
        """Clases del docente en ese día con la hora a la que llegó y salió de cada una (según los marcajes
        del biométrico guardados al importar). Usa las mismas clases que el TOT del día."""
        try:
            datetime.datetime.strptime(fecha_str, "%Y-%m-%d")
        except ValueError:
            raise ValueError("La fecha debe tener el formato YYYY-MM-DD")

        from app.services.docentes_service import DocentesService
        clases_raw = DocentesService.get_detalle_horas_docente(id_docente, fecha_str)

        conexion = get_connection()
        cursor = conexion.cursor(pymysql.cursors.DictCursor)
        try:
            con_marcajes = AsistenciasService._tiene_columna_marcajes(cursor)
            cursor.execute(f"""
                SELECT TIME_FORMAT(hora_entrada, '%%H:%%i') AS hora_entrada, TIME_FORMAT(hora_salida, '%%H:%%i') AS hora_salida,
                       horas_trabajadas, estado, observaciones{', marcajes' if con_marcajes else ''}
                FROM tb_asistencias_docentes WHERE id_docente = %s AND fecha = %s
            """, (id_docente, fecha_str))
            registro = cursor.fetchone()
        finally:
            cursor.close()
            conexion.close()

        marcajes_txt = (registro or {}).get('marcajes')
        # Sin registro del biométrico ese día (no marcó): sus clases se muestran sin llegada ni salida.
        # Con registro pero marcajes NULL: se importó antes de guardar marcajes (hay que reimportar).
        sin_registro = registro is None
        tiene_marcajes = sin_registro or marcajes_txt is not None
        marcajes = sorted(t for t in (_a_td(x) for x in (marcajes_txt or '').split(',') if x.strip()) if t is not None)

        # Una fila por horario (las materias que comparten hora y grupo van juntas), como el detalle del TOT
        filas = {}
        for c in clases_raw:
            clave = (c['hora_inicio'], c['hora_fin'], c['grupo'])
            if clave not in filas:
                # horas: duración del módulo como en el TOT (en BTI un módulo de 50 min cuenta como 1 h)
                filas[clave] = {'grupo': c['grupo'], 'aula': c.get('aula'), 'materias': [],
                                'hora_inicio': c['hora_inicio'][:5], 'hora_fin': c['hora_fin'][:5],
                                'horas': float(c.get('duracion') or 0)}
            filas[clave]['materias'].append(c['materia'])

        # Módulos seguidos de la misma materia y grupo son una sola clase (como en el importador):
        # 07:30-08:20 + 08:20-09:10 → 07:30-09:10
        unidas = []
        for f in sorted(filas.values(), key=lambda x: x['hora_inicio']):
            prev = unidas[-1] if unidas else None
            if prev and prev['grupo'] == f['grupo'] and prev['materias'] == f['materias'] and prev['hora_fin'] == f['hora_inicio']:
                prev['hora_fin'] = f['hora_fin']
                prev['horas'] += f['horas']
            else:
                unidas.append(f)

        TOL = timedelta(minutes=5)      # mismo margen que el importador para retardo / salida anticipada
        VENTANA = timedelta(minutes=45)  # mismo margen que el importador para asociar marcajes a una clase
        clases = []
        for f in unidas:
            ini, fin = _a_td(f['hora_inicio']), _a_td(f['hora_fin'])
            # Llegada: el marcaje más cercano al inicio, entre 45 min antes y el fin de la clase
            entradas = [t for t in marcajes if ini - VENTANA <= t < fin]
            llegada = min(entradas, key=lambda t: abs(t - ini)) if entradas else None
            # Salida: el marcaje más cercano al fin, después de la llegada y hasta 45 min después del fin
            salidas = [t for t in marcajes if (llegada or ini) < t <= fin + VENTANA]
            salida = min(salidas, key=lambda t: abs(t - fin)) if salidas else None

            if not tiene_marcajes:
                estado = None
            elif llegada is None:
                estado = 'Sin marcaje'
            else:
                notas = []
                if llegada > ini + TOL:
                    notas.append(f"Retardo de {int((llegada - ini).total_seconds() // 60)} min")
                if salida is None:
                    notas.append('Sin marcaje de salida')
                elif salida < fin - TOL:
                    notas.append(f"Salida anticipada de {int((fin - salida).total_seconds() // 60)} min")
                estado = '; '.join(notas) or 'A tiempo'

            f.update({'llegada': str_from_td(llegada)[:5] if llegada is not None else None,
                      'salida': str_from_td(salida)[:5] if salida is not None else None,
                      'estado': estado})
            clases.append(f)

        if registro and registro.get('horas_trabajadas') is not None:
            h = float(registro['horas_trabajadas'])
            registro['horas_trabajadas'] = int(h) if h.is_integer() else h

        return {
            'fecha': fecha_str,
            'clases': clases,
            'marcajes': [str_from_td(t)[:5] for t in marcajes],
            # False: el día se importó antes de guardar marcajes (hay que reimportar el biométrico)
            'tiene_marcajes': tiene_marcajes,
            'sin_registro': sin_registro,
            'registro': {k: registro[k] for k in ('hora_entrada', 'hora_salida', 'horas_trabajadas', 'estado', 'observaciones')}
                        if registro else None,
        }

    @staticmethod
    def procesar_excel(file_stream, resumen=None):
        # resumen (dict opcional): se llena con el periodo leído, los IDs del biométrico
        # que no están ligados a ningún docente o personal y cuántos días se guardaron
        if resumen is None:
            resumen = {}
        # 1. Leer el archivo Excel en memoria usando pandas
        xls = pd.ExcelFile(file_stream)
        sheet_name = None
        # Buscar primero hojas que tengan "asistencia" en su nombre
        for name in xls.sheet_names:
            if "asistencia" in name.lower():
                sheet_name = name
                break
        # Si no se encuentra, buscar hojas con "reporte"
        if not sheet_name:
            for name in xls.sheet_names:
                if "reporte" in name.lower():
                    sheet_name = name
                    break
        if not sheet_name:
            sheet_name = xls.sheet_names[0]
            
        df = pd.read_excel(xls, sheet_name=sheet_name, header=None)

        # 2. Buscar el Periodo de fechas
        period_str = None
        for r in range(min(10, len(df))):
            for c in range(len(df.columns)):
                val = str(df.iloc[r, c])
                if "Periodo:" in val:
                    # Intentar buscar las fechas en la misma celda
                    dates = re.findall(r'\d{4}-\d{2}-\d{2}', val)
                    if len(dates) == 2:
                        period_str = val
                        break
                    # Si no, buscar en las celdas adyacentes de la misma fila
                    row_vals = []
                    for next_c in range(c, min(c + 4, len(df.columns))):
                        cell_val = df.iloc[r, next_c]
                        if not pd.isna(cell_val):
                            row_vals.append(str(cell_val).strip())
                    combined_str = " ".join(row_vals)
                    dates_combined = re.findall(r'\d{4}-\d{2}-\d{2}', combined_str)
                    if len(dates_combined) == 2:
                        period_str = combined_str
                        break
                    
                    # Fallback general
                    period_str = val
                    break
            if period_str:
                break

        if not period_str:
            raise ValueError("No se encontró el periodo del reporte (ej. 'Periodo: 2026-08-01 ~ 2026-08-06') en el archivo Excel")

        dates = re.findall(r'\d{4}-\d{2}-\d{2}', period_str)
        if len(dates) == 2:
            start_date = datetime.datetime.strptime(dates[0], "%Y-%m-%d").date()
            end_date = datetime.datetime.strptime(dates[1], "%Y-%m-%d").date()
        else:
            raise ValueError(f"No se pudo extraer el rango de fechas del periodo: {period_str}")

        # 3. Procesar las filas por docente
        conexion = get_connection()
        cursor = conexion.cursor(pymysql.cursors.DictCursor)
        registros_procesados = 0
        resumen.update({
            'periodo': f"{start_date:%Y-%m-%d} ~ {end_date:%Y-%m-%d}",
            'hoja': sheet_name,
            'ids_leidos': 0,
            'sin_mapeo': [],
            'docentes': 0,
            'personal': 0,
        })
        # Los marcajes del día se guardan si ya se ejecutó scripts/2026-11-27_asistencias_docentes_marcajes.sql
        guarda_marcajes = AsistenciasService._tiene_columna_marcajes(cursor)

        try:
            r = 0
            while r < len(df):
                val_col0 = str(df.iloc[r, 0]).strip()
                if "ID:" in val_col0 or val_col0 == "ID":
                    # 1. Buscar de forma dinámica el ID del docente en la fila
                    teacher_id_raw = None
                    for c_idx in range(len(df.columns)):
                        val_cell = str(df.iloc[r, c_idx]).strip()
                        if "ID:" in val_cell or val_cell.lower() == "id":
                            for next_c in range(c_idx + 1, len(df.columns)):
                                val_next = df.iloc[r, next_c]
                                if not pd.isna(val_next) and str(val_next).strip() != "":
                                    teacher_id_raw = val_next
                                    break
                            break

                    if not teacher_id_raw:
                        r += 1
                        continue

                    try:
                        teacher_id = int(float(str(teacher_id_raw).strip()))
                    except ValueError:
                        try:
                            clean_str = str(teacher_id_raw).split('.')[0]
                            id_clean = "".join(re.findall(r'\d+', clean_str))
                            teacher_id = int(id_clean)
                        except ValueError:
                            teacher_id = None

                    if not teacher_id:
                        r += 1
                        continue

                    # 2. Buscar de forma dinámica el nombre del docente en la fila
                    teacher_name = ""
                    for c_idx in range(len(df.columns)):
                        val_cell = str(df.iloc[r, c_idx]).strip()
                        if "Nombre:" in val_cell or val_cell.lower() == "nombre":
                            for next_c in range(c_idx + 1, len(df.columns)):
                                val_next = df.iloc[r, next_c]
                                if not pd.isna(val_next) and str(val_next).strip() != "":
                                    teacher_name = str(val_next).strip()
                                    break
                            break

                    # 2. Buscar si existe en tb_docentes o en tb_personal
                    cursor.execute("SELECT idDocente FROM tb_docentes WHERE idBiometrico = %s", (str(teacher_id),))
                    row_docente = cursor.fetchone()

                    cursor.execute("SELECT idPersonal, es_servicio_social FROM tb_personal WHERE idBiometrico = %s", (str(teacher_id),))
                    row_personal = cursor.fetchone()

                    resumen['ids_leidos'] += 1
                    if not row_docente and not row_personal:
                        resumen['sin_mapeo'].append({'id': teacher_id, 'nombre': teacher_name})
                        # Si no hay mapeo de biométrico registrado en la base de datos, lo ignoramos
                        r += 2
                        continue

                    if row_docente:
                        resumen['docentes'] += 1
                    else:
                        resumen['personal'] += 1

                    # La siguiente fila contiene los tiempos de asistencia diarios
                    r_times = r + 1
                    if r_times < len(df):
                        max_days = (end_date - start_date).days + 1

                        teacher_schedules = []
                        if row_docente:
                            db_teacher_id = row_docente['idDocente']
                            # Obtener los horarios de este docente registrados en el sistema
                            cursor.execute("""
                                SELECT
                                    h.diaSemana,
                                    h.horaInicio,
                                    h.horaFin,
                                    h.id_grupo,
                                    h.id_materia,
                                    g.fechaInicio,
                                    g.fechaFin,
                                    g.id_tipoPeriodo,
                                    g.id_nivel_academico AS id_nivel_grupo,
                                    m.id_nivel_academico AS id_nivel_materia
                                FROM tb_horarios h
                                JOIN tb_grupos g ON h.id_grupo = g.id
                                LEFT JOIN tb_materias m ON h.id_materia = m.id
                                WHERE h.id_docente = %s
                                  -- Los prehorarios son borradores: no generan bloques de clase
                                  AND (h.es_prehorario IS NULL OR h.es_prehorario = 0)
                            """, (db_teacher_id,))
                            teacher_schedules = cursor.fetchall()

                        for col_idx in range(min(max_days, len(df.columns))):
                            cell_value = df.iloc[r_times, col_idx]
                            
                            # Cada columna es un día contado desde el inicio del periodo
                            # (en una quincena 16-31 la columna 0 es el día 16, no el 1)
                            date_val = start_date + timedelta(days=col_idx)
                            if date_val > end_date:
                                break

                            # Parsear marcajes del Excel para este día
                            cell_str = str(cell_value).strip() if not pd.isna(cell_value) else ""
                            
                            # Extraer marcajes usando expresión regular para tolerar cualquier tipo de concatenación sin delimitadores
                            times = re.findall(r'\d{2}:\d{2}', cell_str)
                            times = sorted(list(set(times)))

                            # Convertir los marcajes en objetos timedelta
                            check_tds = []
                            for t in times:
                                try:
                                    parts = t.split(':')
                                    h_val = int(parts[0])
                                    m_val = int(parts[1])
                                    check_tds.append(timedelta(hours=h_val, minutes=m_val))
                                except:
                                    continue
                            check_tds.sort()

                            if row_docente:
                                # Mapeo de día de la semana
                                db_weekday = date_val.weekday() + 1

                                # Filtrar y deduplicar horarios del docente activos para esta fecha
                                slots_dia = []
                                for s in teacher_schedules:
                                    h_fecha_inicio = s['fechaInicio']
                                    h_fecha_fin = s['fechaFin']
                                    if isinstance(h_fecha_inicio, datetime.datetime):
                                        h_fecha_inicio = h_fecha_inicio.date()
                                    if isinstance(h_fecha_fin, datetime.datetime):
                                        h_fecha_fin = h_fecha_fin.date()
                                        
                                    if s['diaSemana'] == db_weekday and h_fecha_inicio <= date_val <= h_fecha_fin:
                                        g_nivel_db = s.get('id_nivel_grupo')
                                        m_nivel_id = s.get('id_nivel_materia')

                                        # Misma regla que el TOT de Horas Laboradas y "Horario del docente":
                                        # solo las materias del nivel actual del grupo
                                        if m_nivel_id is None or m_nivel_id == g_nivel_db:
                                            slots_dia.append(s)

                                # Agrupar por (horaInicio, horaFin) para deduplicar materias en el mismo horario
                                slots_dia_map = {}
                                for s in slots_dia:
                                    key = (s['horaInicio'], s['horaFin'])
                                    slots_dia_map[key] = s
                                slots_dia_dedup = list(slots_dia_map.values())

                                # Si el docente no tiene clases este día en el sistema, no lo registramos
                                if not slots_dia_dedup:
                                    continue

                                # Agrupar los horarios en bloques contiguos de clase
                                modulos = []
                                for s in slots_dia_dedup:
                                    modulos.append((_a_td(s['horaInicio']), _a_td(s['horaFin']),
                                                    (s.get('id_grupo'), s.get('id_materia'))))
                                modulos.sort(key=lambda x: x[0])

                                # Módulos seguidos de la misma materia y grupo son una sola clase:
                                # no se exige marcaje en el cambio de módulo (ej. 07:30-08:20 + 08:20-09:10)
                                class_intervals = []
                                for start_td, end_td, clave in modulos:
                                    if class_intervals and class_intervals[-1][2] == clave and class_intervals[-1][1] == start_td:
                                        class_intervals[-1] = (class_intervals[-1][0], end_td, clave)
                                    else:
                                        class_intervals.append((start_td, end_td, clave))
                                class_intervals = [(a, b) for a, b, _ in class_intervals]
                                
                                blocks = []
                                for start, end in class_intervals:
                                    if not blocks:
                                        blocks.append([start, end])
                                    else:
                                        prev_start, prev_end = blocks[-1]
                                        if start <= prev_end:
                                            blocks[-1][1] = max(prev_end, end)
                                        else:
                                            blocks.append([start, end])

                                # Evaluar marcajes para cada bloque e intersecciones
                                real_minutos = 0.0
                                primer_marcaje_del_dia = None
                                ultimo_marcaje_del_dia = None
                                
                                all_missing_transitions = []
                                has_checks_any_block = False
                                retardos_lista = []
                                salidas_anticipadas_lista = []
                                bloques_sin_marcajes = []

                                for B_start, B_end in blocks:
                                    # Ventana de tolerancia: +/- 45 minutos del bloque
                                    block_checks = [t for t in check_tds if (B_start - timedelta(minutes=45)) <= t <= (B_end + timedelta(minutes=45))]
                                    
                                    if not block_checks:
                                        bloques_sin_marcajes.append((B_start, B_end))
                                        continue
                                    
                                    has_checks_any_block = True
                                    t_in = block_checks[0]
                                    t_out = block_checks[-1]
                                    
                                    if primer_marcaje_del_dia is None or t_in < primer_marcaje_del_dia:
                                        primer_marcaje_del_dia = t_in
                                    if ultimo_marcaje_del_dia is None or t_out > ultimo_marcaje_del_dia:
                                        ultimo_marcaje_del_dia = t_out
                                        
                                    # Calcular intersección
                                    start_eff = max(B_start, t_in)
                                    end_eff = min(B_end, t_out)
                                    block_minutos = max(0.0, (end_eff - start_eff).total_seconds() / 60.0)
                                    real_minutos += block_minutos
                                    
                                    # Evaluar retardo (> 5 minutos)
                                    if t_in > (B_start + timedelta(minutes=5)):
                                        delay_mins = int((t_in - B_start).total_seconds() // 60)
                                        retardos_lista.append(f"{delay_mins} min")
                                        
                                    # Evaluar salida anticipada (> 5 minutos)
                                    if t_out < (B_end - timedelta(minutes=5)):
                                        early_mins = int((B_end - t_out).total_seconds() // 60)
                                        salidas_anticipadas_lista.append(f"{early_mins} min")

                                    # Verificar marcajes en cada límite de clase dentro de este bloque
                                    block_boundaries = set()
                                    for start_td, end_td in class_intervals:
                                        if B_start <= start_td and end_td <= B_end:
                                            block_boundaries.add(start_td)
                                            block_boundaries.add(end_td)
                                    block_boundaries = sorted(list(block_boundaries))
                                    
                                    for b in block_boundaries:
                                        has_check = any((b - timedelta(minutes=15)) <= t <= (b + timedelta(minutes=15)) for t in check_tds)
                                        if not has_check:
                                            all_missing_transitions.append(b)

                                if not has_checks_any_block:
                                    hora_entrada_str = "00:00:00"
                                    hora_salida_str = "00:00:00"
                                    horas_trabajadas = 0.0
                                    estado = "Falta"
                                    observaciones = "No se registraron marcajes en las ventanas de clase del día."
                                else:
                                    hora_entrada_str = str_from_td(primer_marcaje_del_dia)
                                    hora_salida_str = str_from_td(ultimo_marcaje_del_dia)
                                    horas_trabajadas = round(real_minutos / 60.0, 2)
                                    
                                    # Clasificar estado y observaciones
                                    if bloques_sin_marcajes:
                                        estado = "Parcial/Retardo"
                                        missing_blocks_strs = [f"{str_from_td(bs)[:5]}-{str_from_td(be)[:5]}" for bs, be in bloques_sin_marcajes]
                                        observaciones = f"Faltó a bloque(s) de clase: {', '.join(missing_blocks_strs)}."
                                    elif all_missing_transitions:
                                        estado = "Advertencia"
                                        missing_strs = [str_from_td(b)[:5] for b in all_missing_transitions]
                                        observaciones = f"No registró por hora: faltan marcajes intermedios en transición(es) de las {', '.join(missing_strs)}."
                                    elif retardos_lista or salidas_anticipadas_lista:
                                        estado = "Parcial/Retardo"
                                        obs_parts = []
                                        if retardos_lista:
                                            obs_parts.append(f"Retardo de {', '.join(retardos_lista)}")
                                        if salidas_anticipadas_lista:
                                            obs_parts.append(f"Salida anticipada de {', '.join(salidas_anticipadas_lista)}")
                                        observaciones = "; ".join(obs_parts)
                                    else:
                                        estado = "Completo"
                                        observaciones = "Asistencia completa."

                                # Guardar en la base de datos
                                valores = [db_teacher_id, date_val.strftime("%Y-%m-%d"), hora_entrada_str, hora_salida_str,
                                           horas_trabajadas, estado, observaciones]
                                if guarda_marcajes:
                                    # Marcajes del día ("11:58,13:00,...") para ver la llegada a cada clase
                                    valores.append(",".join(str_from_td(t)[:5] for t in check_tds))   # '' = importado sin marcajes
                                    cursor.execute("""
                                        INSERT INTO tb_asistencias_docentes
                                            (id_docente, fecha, hora_entrada, hora_salida, horas_trabajadas, estado, observaciones, marcajes)
                                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                                        ON DUPLICATE KEY UPDATE
                                            hora_entrada = VALUES(hora_entrada),
                                            hora_salida = VALUES(hora_salida),
                                            horas_trabajadas = VALUES(horas_trabajadas),
                                            estado = VALUES(estado),
                                            observaciones = VALUES(observaciones),
                                            marcajes = VALUES(marcajes)
                                    """, valores)
                                else:
                                    cursor.execute("""
                                        INSERT INTO tb_asistencias_docentes
                                            (id_docente, fecha, hora_entrada, hora_salida, horas_trabajadas, estado, observaciones)
                                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                                        ON DUPLICATE KEY UPDATE
                                            hora_entrada = VALUES(hora_entrada),
                                            hora_salida = VALUES(hora_salida),
                                            horas_trabajadas = VALUES(horas_trabajadas),
                                            estado = VALUES(estado),
                                            observaciones = VALUES(observaciones)
                                    """, valores)
                                registros_procesados += 1

                            elif row_personal:
                                # CAMINO PERSONAL: Registrar horas sin horario estricto
                                # Si no hay marcajes en todo el día, no registramos nada para evitar falsas faltas
                                if not check_tds:
                                    continue

                                if len(check_tds) >= 2:
                                    primer_marcaje_del_dia = check_tds[0]
                                    ultimo_marcaje_del_dia = check_tds[-1]
                                    
                                    hora_entrada_str = str_from_td(primer_marcaje_del_dia)
                                    hora_salida_str = str_from_td(ultimo_marcaje_del_dia)
                                    # Horas trabajadas = diferencia entre último y primer marcaje
                                    horas_trabajadas = round((ultimo_marcaje_del_dia - primer_marcaje_del_dia).total_seconds() / 3600.0, 2)
                                    estado = "Completo"
                                    
                                    if row_personal.get("es_servicio_social"):
                                        observaciones = f"Servicio Social: {horas_trabajadas} horas registradas."
                                    else:
                                        observaciones = "Asistencia personal completa."
                                else:
                                    # Solo hay 1 marcaje
                                    hora_entrada_str = str_from_td(check_tds[0])
                                    hora_salida_str = "00:00:00"
                                    horas_trabajadas = 0.0
                                    estado = "Incompleto"
                                    observaciones = "Marcaje incompleto: solo registra un marcaje en el día."

                                # Guardar en la base de datos
                                cursor.execute("""
                                    INSERT INTO tb_asistencias_personal 
                                        (id_personal, fecha, hora_entrada, hora_salida, horas_trabajadas, estado, observaciones)
                                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                                    ON DUPLICATE KEY UPDATE
                                        hora_entrada = VALUES(hora_entrada),
                                        hora_salida = VALUES(hora_salida),
                                        horas_trabajadas = VALUES(horas_trabajadas),
                                        estado = VALUES(estado),
                                        observaciones = VALUES(observaciones)
                                """, (row_personal['idPersonal'], date_val.strftime("%Y-%m-%d"), hora_entrada_str, hora_salida_str, horas_trabajadas, estado, observaciones))
                                registros_procesados += 1

                    r += 2
                else:
                    r += 1
            
            conexion.commit()
            resumen['registros'] = registros_procesados
            return registros_procesados

        except Exception as e:
            conexion.rollback()
            raise e
        finally:
            cursor.close()
            conexion.close()

    @staticmethod
    def get_asistencias(fecha_inicio_str, fecha_fin_str, id_docente=None):
        import datetime
        try:
            datetime.datetime.strptime(fecha_inicio_str, "%Y-%m-%d")
            datetime.datetime.strptime(fecha_fin_str, "%Y-%m-%d")
        except ValueError:
            raise ValueError("Las fechas deben tener el formato YYYY-MM-DD")

        conexion = get_connection()
        cursor = conexion.cursor(pymysql.cursors.DictCursor)
        try:
            sql = """
                SELECT 
                    a.id,
                    a.id_docente,
                    CONCAT(d.nombreDocente, ' ', COALESCE(d.apPaternoDocente, ''), ' ', COALESCE(d.apMaternoDocente, '')) AS docente,
                    DATE_FORMAT(a.fecha, '%%Y-%%m-%%d') AS fecha,
                    TIME_FORMAT(a.hora_entrada, '%%H:%%i:%%s') AS hora_entrada,
                    TIME_FORMAT(a.hora_salida, '%%H:%%i:%%s') AS hora_salida,
                    a.horas_trabajadas,
                    a.estado,
                    a.observaciones
                FROM tb_asistencias_docentes a
                JOIN tb_docentes d ON a.id_docente = d.idDocente
                WHERE a.fecha BETWEEN %s AND %s
            """
            params = [fecha_inicio_str, fecha_fin_str]
            if id_docente:
                sql += " AND a.id_docente = %s"
                params.append(id_docente)

            sql += " ORDER BY a.fecha DESC, docente ASC"
            cursor.execute(sql, params)
            
            rows = cursor.fetchall()
            for r in rows:
                if r['horas_trabajadas'] is not None:
                    h_val = float(r['horas_trabajadas'])
                    r['horas_trabajadas'] = int(h_val) if h_val.is_integer() else h_val

            return rows
        finally:
            cursor.close()
            conexion.close()

    @staticmethod
    def get_asistencias_personal(fecha_inicio_str, fecha_fin_str, id_personal=None):
        import datetime
        try:
            datetime.datetime.strptime(fecha_inicio_str, "%Y-%m-%d")
            datetime.datetime.strptime(fecha_fin_str, "%Y-%m-%d")
        except ValueError:
            raise ValueError("Las fechas deben tener el formato YYYY-MM-DD")

        conexion = get_connection()
        cursor = conexion.cursor(pymysql.cursors.DictCursor)
        try:
            # 1. Obtener los registros diarios de asistencia
            sql = """
                SELECT 
                    ap.id,
                    ap.id_personal,
                    p.nombre AS personal,
                    p.rol,
                    p.es_servicio_social,
                    p.horas_objetivo,
                    DATE_FORMAT(ap.fecha, '%%Y-%%m-%%d') AS fecha,
                    TIME_FORMAT(ap.hora_entrada, '%%H:%%i:%%s') AS hora_entrada,
                    TIME_FORMAT(ap.hora_salida, '%%H:%%i:%%s') AS hora_salida,
                    ap.horas_trabajadas,
                    ap.estado,
                    ap.observaciones
                FROM tb_asistencias_personal ap
                JOIN tb_personal p ON ap.id_personal = p.idPersonal
                WHERE ap.fecha BETWEEN %s AND %s
            """
            params = [fecha_inicio_str, fecha_fin_str]
            if id_personal:
                sql += " AND ap.id_personal = %s"
                params.append(id_personal)

            sql += " ORDER BY ap.fecha DESC, personal ASC"
            cursor.execute(sql, params)
            rows = cursor.fetchall()
            for r in rows:
                if r['horas_trabajadas'] is not None:
                    h_val = float(r['horas_trabajadas'])
                    r['horas_trabajadas'] = int(h_val) if h_val.is_integer() else h_val

            # 2. Obtener el resumen acumulado por persona (en el rango y total histórico)
            sql_resumen = """
                SELECT 
                    p.idPersonal,
                    p.nombre,
                    p.rol,
                    p.es_servicio_social,
                    p.horas_objetivo,
                    COALESCE(SUM(CASE WHEN ap.fecha BETWEEN %s AND %s THEN ap.horas_trabajadas ELSE 0 END), 0) AS horas_periodo,
                    COALESCE(SUM(ap.horas_trabajadas), 0) AS horas_totales
                FROM tb_personal p
                LEFT JOIN tb_asistencias_personal ap ON p.idPersonal = ap.id_personal
                WHERE 1=1
            """
            params_resumen = [fecha_inicio_str, fecha_fin_str]
            if id_personal:
                sql_resumen += " AND p.idPersonal = %s"
                params_resumen.append(id_personal)
            
            sql_resumen += " GROUP BY p.idPersonal"
            cursor.execute(sql_resumen, params_resumen)
            resumen = cursor.fetchall()
            
            for r in resumen:
                # Formatear números
                h_p = float(r['horas_periodo'])
                r['horas_periodo'] = int(h_p) if h_p.is_integer() else h_p
                
                h_t = float(r['horas_totales'])
                r['horas_totales'] = int(h_t) if h_t.is_integer() else h_t
                
                if r['horas_objetivo'] is not None:
                    obj = int(r['horas_objetivo'])
                    r['horas_restantes'] = max(0, obj - r['horas_totales'])
                    r['porcentaje_progreso'] = round((r['horas_totales'] / obj) * 100, 1) if obj > 0 else 0
                else:
                    r['horas_restantes'] = None
                    r['porcentaje_progreso'] = None

            return {
                "asistencias": rows,
                "resumen": resumen
            }
        finally:
            cursor.close()
            conexion.close()
