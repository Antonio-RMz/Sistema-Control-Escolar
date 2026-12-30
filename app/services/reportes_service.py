"""
Reportes generales (módulo Reportes de SIGEA).

Cada reporte regresa la misma forma, para que el front los pinte igual y se exporten a Excel igual:
    {success, titulo, subtitulo, columnas: [{clave, titulo, tipo}], filas: [...], resumen: [{titulo, valor}], avisos: [...]}
tipo de columna: texto | numero | porcentaje | fecha.

Reglas:
  - Calificaciones en escala 0-10; aprobado con 6 o más.
  - Materias de un grupo: las de su horario (sin prehorario) del nivel actual del grupo; las clases
    combinadas cuentan como sus materias.
  - Alumnos de un grupo: los ligados por tb_alumnos.idGrupo; en grupo activo solo los ACTIVO.
"""
import datetime
import io
import json

from app.config.conexion import get_connection
from app.services import materias_combinadas
from app.services.calificaciones_service import CalificacionesService

PLANTELES = {2: 'BTI', 3: 'BGNE'}
APROBATORIA = 6.0
PERIODOS_BTI = {'p1': ('parcial1', '1er parcial'), 'p2': ('parcial2', '2do parcial'),
                'p3': ('parcial3', '3er parcial'), 'semestral': ('semestral', 'Semestral'),
                'final': ('calificacion', 'Calificación final')}


class ReporteError(Exception):
    def __init__(self, mensaje, status=400):
        super().__init__(mensaje)
        self.status = status


# ---------------------------------------------------------------------------- utilidades

def _col(clave, titulo, tipo='texto'):
    return {'clave': clave, 'titulo': titulo, 'tipo': tipo}


def _pct(parte, total):
    return round(parte * 100.0 / total, 1) if total else None


def _num(v):
    try:
        return float(v) if v is not None and v != '' else None
    except (TypeError, ValueError):
        return None


def _fecha(v):
    if not v:
        return None
    if isinstance(v, datetime.datetime):
        return v.date()
    if isinstance(v, datetime.date):
        return v
    return datetime.date.fromisoformat(str(v)[:10])


def _iso(v):
    d = _fecha(v)
    return d.isoformat() if d else None


def _plantel(params, requerido=True):
    v = params.get('plantel')
    if not v:
        if requerido:
            raise ReporteError('Elige el plantel.')
        return None
    try:
        p = int(v)
    except ValueError:
        raise ReporteError('Plantel no válido.')
    if p not in PLANTELES:
        raise ReporteError('Plantel no válido.')
    return p


def _rango(params, dias_defecto=30):
    hoy = datetime.date.today()
    try:
        hasta = _fecha(params.get('hasta')) or hoy
        desde = _fecha(params.get('desde')) or (hasta - datetime.timedelta(days=dias_defecto - 1))
    except ValueError:
        raise ReporteError('Formato de fecha inválido (use AAAA-MM-DD).')
    if desde > hasta:
        raise ReporteError('La fecha inicial es posterior a la final.')
    if (hasta - desde).days > 400:
        raise ReporteError('El rango máximo es de un año.')
    return desde, hasta


def _nombre(f, pref=''):
    return ' '.join(x for x in [f.get(pref + 'nombre'), f.get(pref + 'apPaterno'), f.get(pref + 'apMaterno')] if x).strip()


def _nombre_docente(f):
    return ' '.join(x for x in [f.get('nombreDocente'), f.get('apPaternoDocente'), f.get('apMaternoDocente')] if x).strip()


def _grupo(cur, id_grupo):
    cur.execute("""
        SELECT g.id, g.clave, g.fechaInicio, g.fechaFin, g.id_centroTrabajo, g.statusGrupo, g.modalidadHorario,
               g.id_nivel_academico, n.nombre AS nivel
        FROM tb_grupos g LEFT JOIN tb_niveles_academicos n ON n.id = g.id_nivel_academico
        WHERE g.id = %s
    """, (id_grupo,))
    g = cur.fetchone()
    if not g:
        raise ReporteError('No se encontró el grupo.', 404)
    return g


def _grupos_plantel(cur, plantel, solo_activos=True):
    cur.execute(f"""
        SELECT g.id, g.clave, g.fechaInicio, g.fechaFin, g.id_centroTrabajo, g.statusGrupo, g.modalidadHorario,
               g.id_nivel_academico, n.nombre AS nivel
        FROM tb_grupos g LEFT JOIN tb_niveles_academicos n ON n.id = g.id_nivel_academico
        WHERE g.id_centroTrabajo = %s {"AND g.statusGrupo = 'ACTIVO'" if solo_activos else ''}
        ORDER BY g.clave
    """, (plantel,))
    return cur.fetchall() or []


def _materias_grupo(cur, grupo):
    """Materias del horario del grupo (nivel actual, sin prehorario) con su docente."""
    cur.execute("""
        SELECT DISTINCT h.id_materia AS idMateria, m.nombreMateria, m.orden, h.id_docente,
               d.nombreDocente, d.apPaternoDocente, d.apMaternoDocente
        FROM tb_horarios h
        JOIN tb_materias m ON m.id = h.id_materia
        LEFT JOIN tb_docentes d ON d.idDocente = h.id_docente
        WHERE h.id_grupo = %s AND COALESCE(h.es_prehorario, 0) = 0
          AND (m.id_nivel_academico IS NULL OR m.id_nivel_academico = %s)
        ORDER BY m.orden, m.nombreMateria
    """, (grupo['id'], grupo['id_nivel_academico']))
    filas = materias_combinadas.desglosar(cur, list(cur.fetchall() or []))
    vistas, salida = set(), []
    for f in filas:
        if int(f['idMateria']) in vistas:
            continue
        vistas.add(int(f['idMateria']))
        salida.append({'id': int(f['idMateria']), 'nombre': f['nombreMateria'], 'id_docente': f.get('id_docente'),
                       'docente': _nombre_docente(f) or 'Sin docente'})
    return salida


def _alumnos_grupo(cur, grupo):
    cur.execute(f"""
        SELECT a.idAlumno, a.nombre, a.apPaterno, a.apMaterno, a.numeroControl, a.statusAlumno
        FROM tb_alumnos a
        WHERE a.idGrupo = %s{CalificacionesService.filtro_status_alumnos(grupo)}
        ORDER BY a.apPaterno, a.apMaterno, a.nombre
    """, (grupo['id'],))
    return cur.fetchall() or []


def _calificaciones(cur, ids_alumnos, ids_materias):
    """{(idAlumno, idMateria): fila de tb_calificaciones}"""
    if not ids_alumnos or not ids_materias:
        return {}
    pa = ', '.join(['%s'] * len(ids_alumnos))
    pm = ', '.join(['%s'] * len(ids_materias))
    cur.execute(f"""
        SELECT idAlumno, idMateria, calificacion, parcial1, parcial2, parcial3, semestral, extraordinario, tipoAcreditacion
        FROM tb_calificaciones WHERE idAlumno IN ({pa}) AND idMateria IN ({pm})
    """, list(ids_alumnos) + list(ids_materias))
    return {(int(r['idAlumno']), int(r['idMateria'])): r for r in cur.fetchall() or []}


def _es_equivalencia(c):
    return str((c or {}).get('tipoAcreditacion') or '').upper() == 'EQUIVALENCIA'


def _valor_periodo(c, periodo, es_bgne):
    """Calificación del periodo; en BGNE 'final' usa calificacion (o parcial1 en registros anteriores) y el extraordinario si lo hay."""
    if not c or _es_equivalencia(c):
        return None
    if es_bgne or periodo == 'final':
        ext = _num(c.get('extraordinario'))
        if ext is not None:
            return ext
        v = _num(c.get('calificacion'))
        return v if v is not None else (_num(c.get('parcial1')) if es_bgne else None)
    return _num(c.get(PERIODOS_BTI[periodo][0]))


def _calificacion_vigente(c, es_bgne):
    """Para riesgo: la final si ya hay; en BTI, si no, el promedio de los parciales capturados."""
    if not c or _es_equivalencia(c):
        return None
    final = _valor_periodo(c, 'final', es_bgne)
    if final is not None or es_bgne:
        return final
    parciales = [v for v in (_num(c.get('parcial1')), _num(c.get('parcial2')), _num(c.get('parcial3'))) if v is not None]
    return round(sum(parciales) / len(parciales), 1) if parciales else None


# ---------------------------------------------------------------------------- reportes

def matricula(params):
    plantel = _plantel(params)
    incluir_terminados = str(params.get('terminados') or '') in ('1', 'true', 'si')
    con = get_connection()
    cur = con.cursor()
    try:
        grupos = _grupos_plantel(cur, plantel, solo_activos=not incluir_terminados)
        cur.execute("""
            SELECT a.idGrupo, a.statusAlumno, COALESCE(a.modalidad_estudio, 'PRESENCIAL') AS modalidad, COUNT(*) AS n
            FROM tb_alumnos a JOIN tb_grupos g ON g.id = a.idGrupo
            WHERE g.id_centroTrabajo = %s
            GROUP BY a.idGrupo, a.statusAlumno, COALESCE(a.modalidad_estudio, 'PRESENCIAL')
        """, (plantel,))
        conteo = {}
        for r in cur.fetchall() or []:
            c = conteo.setdefault(int(r['idGrupo']), {'ACTIVO': 0, 'INACTIVO': 0, 'CERTIFICADO': 0, 'ONLINE': 0, 'total': 0})
            st = str(r['statusAlumno'] or 'INACTIVO').upper()
            c[st if st in c else 'INACTIVO'] += int(r['n'])
            if str(r['modalidad']).upper() == 'ONLINE' and st == 'ACTIVO':
                c['ONLINE'] += int(r['n'])
            c['total'] += int(r['n'])
        filas, tot = [], {'ACTIVO': 0, 'INACTIVO': 0, 'CERTIFICADO': 0, 'ONLINE': 0, 'total': 0}
        for g in grupos:
            c = conteo.get(int(g['id']), {'ACTIVO': 0, 'INACTIVO': 0, 'CERTIFICADO': 0, 'ONLINE': 0, 'total': 0})
            for k in tot:
                tot[k] += c[k]
            filas.append({'grupo': g['clave'], 'nivel': g['nivel'] or '', 'modalidad': g['modalidadHorario'] or '',
                          'estatus_grupo': 'Activo' if g['statusGrupo'] == 'ACTIVO' else 'Terminado',
                          'activos': c['ACTIVO'], 'online': c['ONLINE'], 'inactivos': c['INACTIVO'],
                          'certificados': c['CERTIFICADO'], 'total': c['total']})
        return {
            'titulo': f'Matrícula por grupo · {PLANTELES[plantel]}',
            'columnas': [_col('grupo', 'Grupo'), _col('nivel', 'Nivel'), _col('modalidad', 'Modalidad'),
                         _col('estatus_grupo', 'Grupo'), _col('activos', 'Activos', 'numero'),
                         _col('online', 'De ellos online', 'numero'), _col('inactivos', 'Inactivos', 'numero'),
                         _col('certificados', 'Certificados', 'numero'), _col('total', 'Total', 'numero')],
            'filas': filas,
            'resumen': [{'titulo': 'Grupos', 'valor': len(filas)}, {'titulo': 'Alumnos activos', 'valor': tot['ACTIVO']},
                        {'titulo': 'Online activos', 'valor': tot['ONLINE']}, {'titulo': 'Inactivos', 'valor': tot['INACTIVO']},
                        {'titulo': 'Certificados', 'valor': tot['CERTIFICADO']}],
        }
    finally:
        cur.close()
        con.close()


def altas_bajas(params):
    plantel = _plantel(params)
    desde, hasta = _rango(params, 90)
    ini, fin = datetime.datetime.combine(desde, datetime.time.min), datetime.datetime.combine(hasta, datetime.time.max)
    con = get_connection()
    cur = con.cursor()
    try:
        filas = []
        cur.execute("""
            SELECT a.idAlumno, a.nombre, a.apPaterno, a.apMaterno, a.numeroControl, a.createAt AS fecha, a.createBy AS usuario,
                   g.clave AS grupo
            FROM tb_alumnos a LEFT JOIN tb_grupos g ON g.id = a.idGrupo
            WHERE g.id_centroTrabajo = %s AND a.createAt BETWEEN %s AND %s
        """, (plantel, ini, fin))
        for r in cur.fetchall() or []:
            filas.append({'fecha': _iso(r['fecha']), 'movimiento': 'Alta', 'alumno': _nombre(r),
                          'numeroControl': r['numeroControl'] or '', 'grupo': r['grupo'] or '',
                          'detalle': 'Alta del alumno', 'usuario': r['usuario'] or ''})
        cur.execute("""
            SELECT h.created_at AS fecha, h.cambios, h.usuario, a.nombre, a.apPaterno, a.apMaterno, a.numeroControl,
                   g.clave AS grupo
            FROM tb_alumnos_historial h
            JOIN tb_alumnos a ON a.idAlumno = h.id_alumno
            LEFT JOIN tb_grupos g ON g.id = a.idGrupo
            WHERE h.tipo = 'ESTATUS' AND g.id_centroTrabajo = %s AND h.created_at BETWEEN %s AND %s
        """, (plantel, ini, fin))
        for r in cur.fetchall() or []:
            cambios = r['cambios']
            if isinstance(cambios, (str, bytes)):
                try:
                    cambios = json.loads(cambios)
                except ValueError:
                    cambios = []
            for c in cambios or []:
                antes, despues = str(c.get('antes') or '').upper(), str(c.get('despues') or '').upper()
                if despues == 'INACTIVO':
                    mov = 'Baja'
                elif antes == 'INACTIVO' and despues == 'ACTIVO':
                    mov = 'Reingreso'
                elif despues == 'CERTIFICADO':
                    mov = 'Egreso'
                else:
                    continue
                filas.append({'fecha': _iso(r['fecha']), 'movimiento': mov, 'alumno': _nombre(r),
                              'numeroControl': r['numeroControl'] or '', 'grupo': r['grupo'] or '',
                              'detalle': f"{antes.title() or '—'} → {despues.title()}", 'usuario': r['usuario'] or ''})
        filas.sort(key=lambda f: (f['fecha'] or '', f['alumno']), reverse=True)
        cuenta = lambda m: sum(1 for f in filas if f['movimiento'] == m)
        return {
            'titulo': f'Altas y bajas · {PLANTELES[plantel]}',
            'subtitulo': f'Del {desde.isoformat()} al {hasta.isoformat()}',
            'columnas': [_col('fecha', 'Fecha', 'fecha'), _col('movimiento', 'Movimiento'), _col('alumno', 'Alumno'),
                         _col('numeroControl', 'No. control'), _col('grupo', 'Grupo'), _col('detalle', 'Detalle'),
                         _col('usuario', 'Registró')],
            'filas': filas,
            'resumen': [{'titulo': 'Altas', 'valor': cuenta('Alta')}, {'titulo': 'Bajas', 'valor': cuenta('Baja')},
                        {'titulo': 'Reingresos', 'valor': cuenta('Reingreso')}, {'titulo': 'Egresos', 'valor': cuenta('Egreso')}],
            'avisos': ['Las bajas y reingresos salen del historial del alumno; los cambios hechos antes de que existiera el historial no aparecen.'],
        }
    finally:
        cur.close()
        con.close()


def calificaciones_grupo(params):
    if not params.get('grupo'):
        raise ReporteError('Elige el grupo.')
    con = get_connection()
    cur = con.cursor()
    try:
        grupo = _grupo(cur, int(params['grupo']))
        es_bgne = int(grupo['id_centroTrabajo'] or 0) == 3
        periodo = 'final' if es_bgne else (params.get('periodo') or 'p1')
        if periodo not in PERIODOS_BTI:
            raise ReporteError('Periodo no válido.')
        materias = _materias_grupo(cur, grupo)
        alumnos = _alumnos_grupo(cur, grupo)
        califs = _calificaciones(cur, [a['idAlumno'] for a in alumnos], [m['id'] for m in materias])
        columnas = [_col('alumno', 'Alumno'), _col('numeroControl', 'No. control')]
        columnas += [_col(f"m{m['id']}", m['nombre'], 'numero') for m in materias]
        columnas += [_col('promedio', 'Promedio', 'numero'), _col('reprobadas', 'Reprobadas', 'numero')]
        filas, promedios, reprob_total, por_materia = [], [], 0, {m['id']: [] for m in materias}
        for a in alumnos:
            fila = {'alumno': _nombre(a), 'numeroControl': a['numeroControl'] or ''}
            valores = []
            for m in materias:
                c = califs.get((int(a['idAlumno']), m['id']))
                v = 'EQUIV.' if _es_equivalencia(c) else _valor_periodo(c, periodo, es_bgne)
                fila[f"m{m['id']}"] = v
                if isinstance(v, float):
                    valores.append(v)
                    por_materia[m['id']].append(v)
            fila['promedio'] = round(sum(valores) / len(valores), 1) if valores else None
            fila['reprobadas'] = sum(1 for v in valores if v < APROBATORIA)
            reprob_total += 1 if fila['reprobadas'] else 0
            if fila['promedio'] is not None:
                promedios.append(fila['promedio'])
            filas.append(fila)
        nombre_periodo = 'Calificación final' if es_bgne else PERIODOS_BTI[periodo][1]
        resumen = [{'titulo': 'Alumnos', 'valor': len(alumnos)},
                   {'titulo': 'Promedio del grupo', 'valor': round(sum(promedios) / len(promedios), 1) if promedios else '—'},
                   {'titulo': 'Alumnos con reprobadas', 'valor': reprob_total}]
        menor = [(m['nombre'], round(sum(por_materia[m['id']]) / len(por_materia[m['id']]), 1))
                 for m in materias if por_materia[m['id']]]
        if menor:
            peor = min(menor, key=lambda x: x[1])
            resumen.append({'titulo': 'Materia con menor promedio', 'valor': f'{peor[0]} ({peor[1]})'})
        return {
            'titulo': f"Calificaciones · {grupo['clave']}",
            'subtitulo': f"{nombre_periodo}{' · ' + grupo['nivel'] if grupo.get('nivel') else ''}",
            'columnas': columnas, 'filas': filas, 'resumen': resumen,
            'resaltar_menor_a': APROBATORIA,
        }
    finally:
        cur.close()
        con.close()


def _avance(cur, plantel, periodo):
    """Por grupo × materia: alumnos, cuántos tienen calificación del periodo y docente."""
    es_bgne = plantel == 3
    if es_bgne:
        periodo = 'final'
    if periodo not in PERIODOS_BTI:
        raise ReporteError('Periodo no válido.')
    salida = []
    for g in _grupos_plantel(cur, plantel):
        materias = _materias_grupo(cur, g)
        alumnos = _alumnos_grupo(cur, g)
        ids = [a['idAlumno'] for a in alumnos]
        califs = _calificaciones(cur, ids, [m['id'] for m in materias])
        cierre = None
        if not es_bgne and periodo in ('p1', 'p2', 'p3', 'semestral'):
            cur.execute(f"SELECT {periodo}_fecha_fin AS fin FROM tb_grupo_periodos_captura "
                        f"WHERE id_grupo = %s AND id_nivel_academico = %s", (g['id'], g['id_nivel_academico']))
            r = cur.fetchone()
            cierre = _fecha(r['fin']) if r and r.get('fin') else None
        for m in materias:
            capt, equiv = 0, 0
            for i in ids:
                c = califs.get((int(i), m['id']))
                if _es_equivalencia(c):
                    equiv += 1
                elif _valor_periodo(c, periodo, es_bgne) is not None:
                    capt += 1
            esperados = len(ids) - equiv
            salida.append({'grupo': g['clave'], 'materia': m['nombre'], 'id_docente': m['id_docente'],
                           'docente': m['docente'], 'alumnos': esperados, 'capturadas': capt,
                           'faltan': max(0, esperados - capt), 'avance': _pct(capt, esperados) if esperados else None,
                           'cierre': cierre})
    return salida, periodo


def _estado_captura(f, hoy):
    if not f['alumnos']:
        return 'Sin alumnos'
    if f['faltan'] == 0:
        return 'Completa'
    vencida = f['cierre'] and f['cierre'] < hoy
    if f['capturadas'] == 0:
        return 'Vencida, sin captura' if vencida else 'Sin captura'
    return 'Vencida, incompleta' if vencida else 'En proceso'


def avance_captura(params):
    plantel = _plantel(params)
    con = get_connection()
    cur = con.cursor()
    try:
        filas, periodo = _avance(cur, plantel, params.get('periodo') or 'p1')
        hoy = datetime.date.today()
        for f in filas:
            f['estado'] = _estado_captura(f, hoy)
            f['cierre'] = _iso(f['cierre'])
        completas = sum(1 for f in filas if f['estado'] == 'Completa')
        tot_alumnos = sum(f['alumnos'] for f in filas)
        tot_capt = sum(f['capturadas'] for f in filas)
        return {
            'titulo': f'Avance de captura · {PLANTELES[plantel]}',
            'subtitulo': 'Calificación final' if plantel == 3 else PERIODOS_BTI[periodo][1],
            'columnas': [_col('grupo', 'Grupo'), _col('materia', 'Materia'), _col('docente', 'Docente'),
                         _col('alumnos', 'Alumnos', 'numero'), _col('capturadas', 'Capturadas', 'numero'),
                         _col('faltan', 'Faltan', 'numero'), _col('avance', 'Avance', 'porcentaje'),
                         _col('cierre', 'Cierre', 'fecha'), _col('estado', 'Estado')],
            'filas': filas,
            'resumen': [{'titulo': 'Materias', 'valor': len(filas)}, {'titulo': 'Completas', 'valor': completas},
                        {'titulo': 'Pendientes', 'valor': len(filas) - completas},
                        {'titulo': 'Avance general', 'valor': f"{_pct(tot_capt, tot_alumnos) or 0}%"}],
        }
    finally:
        cur.close()
        con.close()


def entrega_calificaciones(params):
    plantel = _plantel(params)
    con = get_connection()
    cur = con.cursor()
    try:
        materias, periodo = _avance(cur, plantel, params.get('periodo') or 'p1')
        hoy = datetime.date.today()
        por_doc = {}
        for f in materias:
            d = por_doc.setdefault(f['id_docente'] or 0, {'docente': f['docente'], 'materias': 0, 'completas': 0,
                                                          'en_proceso': 0, 'sin_captura': 0, 'vencidas': 0,
                                                          'pendientes': []})
            estado = _estado_captura(f, hoy)
            if estado == 'Sin alumnos':
                continue
            d['materias'] += 1
            if estado == 'Completa':
                d['completas'] += 1
                continue
            if estado.startswith('Vencida'):
                d['vencidas'] += 1
            if 'sin captura' in estado.lower():
                d['sin_captura'] += 1
            else:
                d['en_proceso'] += 1
            d['pendientes'].append(f"{f['grupo']} {f['materia']}")
        filas = []
        for d in por_doc.values():
            if not d['materias']:
                continue
            estado = 'Al día' if d['completas'] == d['materias'] else ('Con vencidas' if d['vencidas'] else 'Pendiente')
            filas.append({'docente': d['docente'], 'materias': d['materias'], 'completas': d['completas'],
                          'en_proceso': d['en_proceso'], 'sin_captura': d['sin_captura'], 'vencidas': d['vencidas'],
                          'avance': _pct(d['completas'], d['materias']), 'estado': estado,
                          'pendientes': '; '.join(d['pendientes'])})
        filas.sort(key=lambda f: (f['avance'] or 0, f['docente']))
        return {
            'titulo': f'Entrega de calificaciones · {PLANTELES[plantel]}',
            'subtitulo': 'Calificación final' if plantel == 3 else PERIODOS_BTI[periodo][1],
            'columnas': [_col('docente', 'Docente'), _col('materias', 'Materias', 'numero'),
                         _col('completas', 'Completas', 'numero'), _col('en_proceso', 'En proceso', 'numero'),
                         _col('sin_captura', 'Sin captura', 'numero'), _col('vencidas', 'Vencidas', 'numero'),
                         _col('avance', 'Entregado', 'porcentaje'), _col('estado', 'Estado'),
                         _col('pendientes', 'Pendientes')],
            'filas': filas,
            'resumen': [{'titulo': 'Docentes', 'valor': len(filas)},
                        {'titulo': 'Al día', 'valor': sum(1 for f in filas if f['estado'] == 'Al día')},
                        {'titulo': 'Con vencidas', 'valor': sum(1 for f in filas if f['vencidas'])}],
            'avisos': ['Una materia está completa cuando todos sus alumnos tienen calificación del periodo (las equivalencias no cuentan). '
                       'Vencida: ya pasó la fecha de cierre del periodo y falta captura.'],
        }
    finally:
        cur.close()
        con.close()


def riesgo(params):
    from app.services.metricas_service import MetricasService, UMBRAL_ASISTENCIA
    plantel = _plantel(params)
    datos = MetricasService.get_metricas(plantel, params.get('grupo') or None)
    if isinstance(datos, tuple):   # error: (dict, status)
        datos = datos[0]
    if not datos.get('success', True):
        raise ReporteError(datos.get('error') or 'No se pudo calcular la asistencia.')
    por_alumno = {}
    for r in datos.get('riesgo') or []:
        por_alumno[int(r['idAlumno'])] = {'alumno': r['nombre'], 'numeroControl': r['numeroControl'] or '',
                                         'grupo': r['grupo'], 'asistencia': r['porcentaje_asistencia'],
                                         'faltas': r['faltas_sin_justificar'], 'reprobadas': 0, 'materias': []}
    con = get_connection()
    cur = con.cursor()
    try:
        grupos = _grupos_plantel(cur, plantel)
        if params.get('grupo'):
            grupos = [g for g in grupos if int(g['id']) == int(params['grupo'])]
        es_bgne = plantel == 3
        for g in grupos:
            materias = _materias_grupo(cur, g)
            alumnos = _alumnos_grupo(cur, g)
            califs = _calificaciones(cur, [a['idAlumno'] for a in alumnos], [m['id'] for m in materias])
            for a in alumnos:
                malas = []
                for m in materias:
                    v = _calificacion_vigente(califs.get((int(a['idAlumno']), m['id'])), es_bgne)
                    if v is not None and v < APROBATORIA:
                        malas.append(f"{m['nombre']} ({v:g})")
                if not malas:
                    continue
                al = por_alumno.setdefault(int(a['idAlumno']), {
                    'alumno': _nombre(a), 'numeroControl': a['numeroControl'] or '', 'grupo': g['clave'],
                    'asistencia': None, 'faltas': None, 'reprobadas': 0, 'materias': []})
                al['reprobadas'] = len(malas)
                al['materias'] = malas
    finally:
        cur.close()
        con.close()
    filas = []
    for al in por_alumno.values():
        motivos = []
        if al['asistencia'] is not None and al['asistencia'] < UMBRAL_ASISTENCIA:
            motivos.append('Asistencia')
        if al['reprobadas']:
            motivos.append('Calificaciones')
        filas.append({'alumno': al['alumno'], 'numeroControl': al['numeroControl'], 'grupo': al['grupo'],
                      'motivo': ' y '.join(motivos), 'asistencia': al['asistencia'], 'faltas': al['faltas'],
                      'reprobadas': al['reprobadas'], 'materias': '; '.join(al['materias'])})
    filas.sort(key=lambda f: (-len(f['motivo'].split(' y ')), -(f['reprobadas'] or 0), f['asistencia'] if f['asistencia'] is not None else 101))
    return {
        'titulo': f'Alumnos en riesgo · {PLANTELES[plantel]}',
        'subtitulo': 'Periodo en curso de cada grupo',
        'columnas': [_col('alumno', 'Alumno'), _col('numeroControl', 'No. control'), _col('grupo', 'Grupo'),
                     _col('motivo', 'Motivo'), _col('asistencia', 'Asistencia', 'porcentaje'),
                     _col('faltas', 'Faltas', 'numero'), _col('reprobadas', 'Materias reprobadas', 'numero'),
                     _col('materias', 'Materias')],
        'filas': filas,
        'resumen': [{'titulo': 'Alumnos en riesgo', 'valor': len(filas)},
                    {'titulo': 'Por asistencia', 'valor': sum(1 for f in filas if 'Asistencia' in f['motivo'])},
                    {'titulo': 'Por calificaciones', 'valor': sum(1 for f in filas if f['reprobadas'])}],
        'avisos': [f'Riesgo por asistencia: menos de {UMBRAL_ASISTENCIA:g}% en el periodo en curso (pase general). '
                   'Riesgo por calificaciones: alguna materia menor a 6 (final, o promedio de parciales capturados en BTI).'],
    }


def asistencia_docente(params):
    desde, hasta = _rango(params, 30)
    id_docente = params.get('docente')
    con = get_connection()
    cur = con.cursor()
    try:
        filtro, vals = '', [desde, hasta]
        if id_docente:
            filtro, vals = ' AND a.id_docente = %s', vals + [int(id_docente)]
        cur.execute(f"""
            SELECT a.id_docente, d.nombreDocente, d.apPaternoDocente, d.apMaternoDocente, a.estado, a.horas_trabajadas
            FROM tb_asistencias_docentes a JOIN tb_docentes d ON d.idDocente = a.id_docente
            WHERE a.fecha BETWEEN %s AND %s{filtro}
        """, vals)
        por_doc = {}
        for r in cur.fetchall() or []:
            d = por_doc.setdefault(int(r['id_docente']), {'docente': _nombre_docente(r), 'dias': 0, 'completos': 0,
                                                          'retardos': 0, 'advertencias': 0, 'faltas': 0, 'horas': 0.0})
            d['dias'] += 1
            est = str(r['estado'] or '').lower()
            if 'falta' in est:
                d['faltas'] += 1
            elif 'retardo' in est or 'parcial' in est:
                d['retardos'] += 1
            elif 'advert' in est:
                d['advertencias'] += 1
            else:
                d['completos'] += 1
            h = r['horas_trabajadas']
            if isinstance(h, datetime.timedelta):
                d['horas'] += h.total_seconds() / 3600
            else:
                d['horas'] += _num(h) or 0
        filas = []
        for d in por_doc.values():
            asistio = d['dias'] - d['faltas']
            filas.append({**d, 'horas': round(d['horas'], 1), 'asistencia': _pct(asistio, d['dias'])})
        filas.sort(key=lambda f: (f['asistencia'] if f['asistencia'] is not None else 101, f['docente']))
        return {
            'titulo': 'Asistencia docente',
            'subtitulo': f'Checador, del {desde.isoformat()} al {hasta.isoformat()}',
            'columnas': [_col('docente', 'Docente'), _col('dias', 'Días con registro', 'numero'),
                         _col('completos', 'Completos', 'numero'), _col('retardos', 'Retardos', 'numero'),
                         _col('advertencias', 'Advertencias', 'numero'), _col('faltas', 'Faltas', 'numero'),
                         _col('horas', 'Horas trabajadas', 'numero'), _col('asistencia', 'Asistencia', 'porcentaje')],
            'filas': filas,
            'resumen': [{'titulo': 'Docentes', 'valor': len(filas)},
                        {'titulo': 'Retardos', 'valor': sum(f['retardos'] for f in filas)},
                        {'titulo': 'Faltas', 'valor': sum(f['faltas'] for f in filas)}],
            'avisos': ['Sale de los archivos del checador cargados en Asistencia Docente; solo cuenta los días que ya se cargaron.'],
        }
    finally:
        cur.close()
        con.close()


def pase_lista_docente(params):
    plantel = _plantel(params)
    desde, hasta = _rango(params, 30)
    hoy = datetime.date.today()
    hasta = min(hasta, hoy)
    con = get_connection()
    cur = con.cursor()
    try:
        grupos = {int(g['id']): g for g in _grupos_plantel(cur, plantel)}
        if not grupos:
            return {'titulo': 'Pase de lista docente', 'columnas': [], 'filas': [], 'resumen': []}
        ph = ', '.join(['%s'] * len(grupos))
        cur.execute(f"""
            SELECT DISTINCT h.id_grupo, h.id_materia, h.id_docente, h.diaSemana, m.nombreMateria,
                   d.nombreDocente, d.apPaternoDocente, d.apMaternoDocente
            FROM tb_horarios h
            JOIN tb_materias m ON m.id = h.id_materia
            LEFT JOIN tb_docentes d ON d.idDocente = h.id_docente
            JOIN tb_grupos g ON g.id = h.id_grupo
            WHERE h.id_grupo IN ({ph}) AND COALESCE(h.es_prehorario, 0) = 0
              AND (m.id_nivel_academico IS NULL OR m.id_nivel_academico = g.id_nivel_academico)
        """, list(grupos))
        clases = {}
        for r in cur.fetchall() or []:
            k = (int(r['id_grupo']), int(r['id_materia']), r['id_docente'])
            c = clases.setdefault(k, {'dias': set(), 'materia': r['nombreMateria'], 'docente': _nombre_docente(r) or 'Sin docente'})
            c['dias'].add(int(r['diaSemana']))
        # Días sin clase del grupo (inhábil / suspensión)
        from app.services.asistencias_alumnos_service import AsistenciasAlumnosService as AAS
        sin_clase = {}
        for gid in grupos:
            esp = AAS.get_dias_especiales(cur, gid, desde, hasta)
            sin_clase[gid] = {f for f, d in esp.items() if d['tipo'] in AAS.TIPOS_SIN_CLASE}
        filtro_doc = AAS.filtro_pase_docente(cur)
        cur.execute(f"""
            SELECT id_grupo, id_materia, id_docente, COUNT(DISTINCT fecha) AS n
            FROM tb_asistencias_alumnos
            WHERE id_grupo IN ({ph}) AND fecha BETWEEN %s AND %s{filtro_doc}
            GROUP BY id_grupo, id_materia, id_docente
        """, list(grupos) + [desde, hasta])
        con_pase = {(int(r['id_grupo']), int(r['id_materia']), r['id_docente']): int(r['n']) for r in cur.fetchall() or []}
        filas = []
        for (gid, mid, did), c in clases.items():
            g = grupos[gid]
            ini = max(desde, _fecha(g['fechaInicio']) or desde)
            fin = min(hasta, _fecha(g['fechaFin']) or hasta)
            programadas, dia = 0, ini
            while dia <= fin:
                if dia.isoweekday() in c['dias'] and dia not in sin_clase[gid] and dia.isoformat() not in sin_clase[gid]:
                    programadas += 1
                dia += datetime.timedelta(days=1)
            if not programadas:
                continue
            pases = min(con_pase.get((gid, mid, did), 0), programadas)
            filas.append({'docente': c['docente'], 'grupo': g['clave'], 'materia': c['materia'],
                          'programadas': programadas, 'con_pase': pases, 'sin_pase': programadas - pases,
                          'cumplimiento': _pct(pases, programadas)})
        filas.sort(key=lambda f: (f['cumplimiento'] or 0, f['docente'], f['grupo']))
        tot_p = sum(f['programadas'] for f in filas)
        tot_c = sum(f['con_pase'] for f in filas)
        return {
            'titulo': f'Pase de lista docente · {PLANTELES[plantel]}',
            'subtitulo': f'Del {desde.isoformat()} al {hasta.isoformat()}',
            'columnas': [_col('docente', 'Docente'), _col('grupo', 'Grupo'), _col('materia', 'Materia'),
                         _col('programadas', 'Clases programadas', 'numero'), _col('con_pase', 'Con pase', 'numero'),
                         _col('sin_pase', 'Sin pase', 'numero'), _col('cumplimiento', 'Cumplimiento', 'porcentaje')],
            'filas': filas,
            'resumen': [{'titulo': 'Clases programadas', 'valor': tot_p}, {'titulo': 'Con pase', 'valor': tot_c},
                        {'titulo': 'Cumplimiento', 'valor': f"{_pct(tot_c, tot_p) or 0}%"}],
            'avisos': ['Cuenta un día por materia aunque haya varios módulos seguidos. No cuenta días inhábiles ni suspensiones. '
                       'Solo el pase de lista del docente (no el pase general).'],
        }
    finally:
        cur.close()
        con.close()


def _online():
    from app.services.online_service import OnlineService
    datos, _ = OnlineService.listar_alumnos()
    return [a for a in datos.get('alumnos') or [] if str(a.get('statusAlumno') or '').upper() == 'ACTIVO']


def adeudos_online(params):
    filas = []
    for a in _online():
        e = a.get('estado') or {}
        atraso = int(e.get('atraso') or 0)
        filas.append({'alumno': a['nombreCompleto'], 'numeroControl': a.get('numeroControl') or '',
                      'grupo': a.get('grupo') or '', 'estado': 'Al corriente' if atraso == 0 else f'Atrasado {atraso}',
                      'atraso': atraso, 'pagadas': int(e.get('semanas_pagadas') or 0),
                      'adelantadas': int(e.get('semanas_adelantadas') or 0),
                      'proximo_pago': e.get('fecha_proximo_pago'), 'dia_pago': (e.get('dia_pago') or '').title(),
                      'aviso': e.get('aviso') or ''})
    filas.sort(key=lambda f: (-f['atraso'], f['alumno']))
    return {
        'titulo': 'Adeudos y pagos · Alumnos online',
        'columnas': [_col('alumno', 'Alumno'), _col('numeroControl', 'No. control'), _col('grupo', 'Grupo'),
                     _col('estado', 'Estado'), _col('atraso', 'Unidades de atraso', 'numero'),
                     _col('pagadas', 'Unidades pagadas', 'numero'), _col('adelantadas', 'Por adelantado', 'numero'),
                     _col('proximo_pago', 'Próximo pago', 'fecha'), _col('dia_pago', 'Día de cobro'), _col('aviso', 'Aviso')],
        'filas': filas,
        'resumen': [{'titulo': 'Alumnos online', 'valor': len(filas)},
                    {'titulo': 'Al corriente', 'valor': sum(1 for f in filas if f['atraso'] == 0)},
                    {'titulo': 'Con adeudo', 'valor': sum(1 for f in filas if f['atraso'] > 0)},
                    {'titulo': 'Unidades adeudadas', 'valor': sum(f['atraso'] for f in filas)}],
    }


def avance_online(params):
    filas = []
    for a in _online():
        e = a.get('estado') or {}
        u = e.get('ubicacion') or {}
        p = e.get('ubicacion_pagada') or {}
        cursos = u.get('cursos') or []
        filas.append({'alumno': a['nombreCompleto'], 'numeroControl': a.get('numeroControl') or '',
                      'grupo': a.get('grupo') or '',
                      'trimestre': u.get('trimestre'), 'bloque': u.get('bloque'),
                      'unidad': f"{u['semana_bloque']} de {u['unidades']}" if u.get('semana_bloque') else '',
                      'materias': '; '.join((c.get('nombre') if isinstance(c, dict) else str(c)) for c in cursos),
                      'pagado_hasta': (f"T{p['trimestre']} B{p['bloque']} U{p['semana_bloque']}" if p.get('semana_bloque') else ''),
                      'semana': e.get('semana_calendario'), 'aviso': e.get('aviso') or ''})
    filas.sort(key=lambda f: (f['grupo'], f['alumno']))
    return {
        'titulo': 'Avance por bloque · Alumnos online',
        'columnas': [_col('alumno', 'Alumno'), _col('numeroControl', 'No. control'), _col('grupo', 'Grupo'),
                     _col('trimestre', 'Trimestre', 'numero'), _col('bloque', 'Bloque', 'numero'),
                     _col('unidad', 'Unidad'), _col('materias', 'Materias del bloque'),
                     _col('pagado_hasta', 'Pagado hasta'), _col('aviso', 'Aviso')],
        'filas': filas,
        'resumen': [{'titulo': 'Alumnos online', 'valor': len(filas)}],
    }


REPORTES = {
    'matricula': matricula,
    'altas_bajas': altas_bajas,
    'calificaciones_grupo': calificaciones_grupo,
    'avance_captura': avance_captura,
    'entrega_calificaciones': entrega_calificaciones,
    'riesgo': riesgo,
    'asistencia_docente': asistencia_docente,
    'pase_lista_docente': pase_lista_docente,
    'adeudos_online': adeudos_online,
    'avance_online': avance_online,
}


class ReportesService:

    @staticmethod
    def generar(clave, params):
        fn = REPORTES.get(clave)
        if not fn:
            return {'success': False, 'error': 'Reporte no encontrado.'}, 404
        try:
            datos = fn(params or {})
        except ReporteError as e:
            return {'success': False, 'error': str(e)}, e.status
        datos.setdefault('subtitulo', '')
        datos.setdefault('avisos', [])
        datos.setdefault('resumen', [])
        return {'success': True, **datos}, 200

    @staticmethod
    def opciones(plantel=None):
        """Grupos (activos y terminados) y docentes activos para los filtros."""
        con = get_connection()
        cur = con.cursor()
        try:
            vals, filtro = [], ''
            if plantel:
                filtro, vals = 'WHERE id_centroTrabajo = %s', [int(plantel)]
            cur.execute(f"SELECT id, clave, id_centroTrabajo, statusGrupo FROM tb_grupos {filtro} "
                        f"ORDER BY statusGrupo = 'ACTIVO' DESC, clave", vals)
            grupos = [{'id': g['id'], 'clave': g['clave'], 'plantel': g['id_centroTrabajo'],
                       'activo': g['statusGrupo'] == 'ACTIVO'} for g in cur.fetchall() or []]
            cur.execute("SELECT idDocente, nombreDocente, apPaternoDocente, apMaternoDocente FROM tb_docentes "
                        "WHERE statusDocente = 'ACTIVO' ORDER BY nombreDocente, apPaternoDocente")
            docentes = [{'id': d['idDocente'], 'nombre': _nombre_docente(d)} for d in cur.fetchall() or []]
            return {'success': True, 'grupos': grupos, 'docentes': docentes}, 200
        finally:
            cur.close()
            con.close()

    @staticmethod
    def excel(clave, params):
        datos, status = ReportesService.generar(clave, params)
        if status != 200:
            return datos, status
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter
        wb = Workbook()
        ws = wb.active
        ws.title = 'Reporte'
        ws.append([datos['titulo']])
        ws['A1'].font = Font(bold=True, size=13)
        fila_actual = 1
        if datos.get('subtitulo'):
            ws.append([datos['subtitulo']])
            fila_actual += 1
        ws.append([])
        fila_actual += 1
        for r in datos['resumen']:
            ws.append([r['titulo'], r['valor']])
            fila_actual += 1
        ws.append([])
        fila_actual += 1
        cols = datos['columnas']
        ws.append([c['titulo'] for c in cols])
        fila_actual += 1
        relleno = PatternFill('solid', fgColor='1F4E79')
        for i in range(1, len(cols) + 1):
            celda = ws.cell(row=fila_actual, column=i)
            celda.font = Font(bold=True, color='FFFFFF')
            celda.fill = relleno
            celda.alignment = Alignment(wrap_text=True, vertical='center')
        for f in datos['filas']:
            fila = []
            for c in cols:
                v = f.get(c['clave'])
                if c['tipo'] == 'porcentaje' and isinstance(v, (int, float)):
                    v = v / 100.0
                fila.append(v)
            ws.append(fila)
            for i, c in enumerate(cols, start=1):
                if c['tipo'] == 'porcentaje':
                    ws.cell(row=ws.max_row, column=i).number_format = '0.0%'
        for i, c in enumerate(cols, start=1):
            largo = max([len(str(c['titulo']))] + [len(str(f.get(c['clave']) or '')) for f in datos['filas'][:300]])
            ws.column_dimensions[get_column_letter(i)].width = min(60, max(10, largo + 2))
        ws.freeze_panes = ws.cell(row=fila_actual + 1, column=1)
        if datos.get('avisos'):
            ws.append([])
            for a in datos['avisos']:
                ws.append([a])
        buf = io.BytesIO()
        wb.save(buf)
        nombre = f"reporte_{clave}_{datetime.date.today().isoformat()}.xlsx"
        return buf.getvalue(), nombre
