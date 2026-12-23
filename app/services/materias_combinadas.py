"""
Materias combinadas del BGNE.

En el horario hay clases que juntan dos materias en una misma hora (p. ej. "GEOGRAFIA/INTRO. A CIENCIAS S."),
pero en el kárdex siguen siendo materias distintas, cada una con su calificación:
  * la materia combinada (su id) guarda la calificación de la primera materia (GEOGRAFIA);
  * las demás materias se capturan con su propio id del catálogo (INTRODUCCION C. SOCIALES I).
En la captura de calificaciones la clase combinada se muestra desglosada, con el mismo docente.
El catálogo y los horarios no cambian (la modalidad en línea sigue usando la materia combinada).
"""

# nombre normalizado de la combinada -> (nombre de la materia que guarda su id, nombres normalizados de las otras)
COMBINADAS = {
    "GEOGRAFIA INTRO A CIENCIAS S": ("GEOGRAFIA", ("INTRODUCCION C SOCIALES I", "INTRODUCCION A CIENCIAS SOCIALES I")),
}


def _norm(nombre):
    from app.services.calificaciones_service import normalize_subject_name
    return normalize_subject_name(nombre)


def nombre_propio(nombre):
    """Si `nombre` es una materia combinada, el nombre de la materia cuya calificación guarda; si no, None."""
    combinada = COMBINADAS.get(_norm(nombre))
    return combinada[0] if combinada else None


def _materias_mismo_nivel(cursor, id_materia):
    cursor.execute("SELECT idCentroTrabajo, id_nivel_academico FROM tb_materias WHERE id = %s", (id_materia,))
    base = cursor.fetchone()
    if not base:
        return []
    cursor.execute("""
        SELECT id, nombreMateria, clave, id_nivel_academico, orden
        FROM tb_materias
        WHERE idCentroTrabajo <=> %s AND id_nivel_academico <=> %s
          AND (estatusMateria = 'ACTIVA' OR estatusMateria IS NULL)
        ORDER BY COALESCE(orden, id), id
    """, (base['idCentroTrabajo'], base['id_nivel_academico']))
    return cursor.fetchall()


def componentes(cursor, id_materia, nombre):
    """Las otras materias del catálogo que incluye la combinada `id_materia` (vacío si no es combinada)."""
    combinada = COMBINADAS.get(_norm(nombre))
    if not combinada:
        return []
    otras = combinada[1]
    vistas, resultado = set(), []
    for m in _materias_mismo_nivel(cursor, id_materia):
        n = _norm(m['nombreMateria'])
        if m['id'] != id_materia and n in otras and n not in vistas:
            vistas.add(n)
            resultado.append(m)
    return resultado


def padres(cursor, id_materia):
    """Ids de las materias combinadas que incluyen a `id_materia` (para heredar su horario y su prórroga)."""
    cursor.execute("SELECT nombreMateria FROM tb_materias WHERE id = %s", (id_materia,))
    fila = cursor.fetchone()
    if not fila:
        return []
    n = _norm(fila['nombreMateria'])
    claves = [k for k, (_, otras) in COMBINADAS.items() if n in otras]
    if not claves:
        return []
    return [m['id'] for m in _materias_mismo_nivel(cursor, id_materia)
            if m['id'] != id_materia and _norm(m['nombreMateria']) in claves]


def desglosar(cursor, filas, campo_id='idMateria', campo_nombre='nombreMateria'):
    """Reemplaza cada clase combinada de `filas` por sus materias: la combinada toma el nombre de su materia
    y se agrega una fila (copia, mismo docente) por cada otra materia, salvo que ya venga en `filas`."""
    ids = {int(f[campo_id]) for f in filas if f.get(campo_id) is not None}
    resultado = []
    for f in filas:
        propio = nombre_propio(f.get(campo_nombre)) if f.get(campo_id) is not None else None
        if not propio:
            resultado.append(f)
            continue
        resultado.append({**f, campo_nombre: propio})
        for comp in componentes(cursor, int(f[campo_id]), f.get(campo_nombre)):
            if comp['id'] in ids:
                continue
            ids.add(comp['id'])
            nueva = {**f, campo_id: comp['id'], campo_nombre: comp['nombreMateria']}
            if 'claveMateria' in nueva:
                nueva['claveMateria'] = comp['clave']
            if 'clave_materia' in nueva:
                nueva['clave_materia'] = comp['clave']
            if 'ordenMateria' in nueva:
                nueva['ordenMateria'] = comp['orden'] if comp['orden'] is not None else comp['id']
            resultado.append(nueva)
    return resultado
