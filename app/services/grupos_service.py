from app.config.conexion import get_connection
import datetime

_COLUMNA_MODALIDAD_ESTUDIO = False


def tiene_modalidad_estudio(cursor):
    """La columna tb_grupos.modalidad_estudio llega con scripts/2026-12-24_grupos_modalidad_estudio.sql.
    Mientras no se corra, los grupos funcionan igual y todos cuentan como PRESENCIAL."""
    global _COLUMNA_MODALIDAD_ESTUDIO
    if not _COLUMNA_MODALIDAD_ESTUDIO:
        cursor.execute("SHOW COLUMNS FROM tb_grupos LIKE 'modalidad_estudio'")
        _COLUMNA_MODALIDAD_ESTUDIO = cursor.fetchone() is not None
    return _COLUMNA_MODALIDAD_ESTUDIO


def normalizar_modalidad_estudio(valor):
    """ONLINE: todos los alumnos del grupo cursan en línea. Cualquier otro valor es PRESENCIAL."""
    return "ONLINE" if str(valor or "").strip().upper() == "ONLINE" else "PRESENCIAL"

class GruposService:
    @staticmethod
    # para obtener todos los grupos con búsqueda y paginación
    def get_all(page=1, limit=50, search="", id_centro_trabajo=None, id_nivel_academico=None, id_generacion=None, status_grupo=None, modalidad_horario=None, dia=None, id_docente=None, modalidad_estudio=None):
        conexion = get_connection()
        cursor = conexion.cursor()
        try:
            # Validaciones de entrada para consistencia
            if page < 1:
                page = 1
            if limit < 1:
                limit = 50
            if limit > 200:
                limit = 200

            offset = (page - 1) * limit
            where_clauses = []
            params = []

            if id_docente:
                where_clauses.append("""
                    EXISTS (
                        SELECT 1 
                        FROM tb_horarios h
                        JOIN tb_materias m ON h.id_materia = m.id
                        WHERE h.id_grupo = g.id
                          AND h.id_docente = %s
                          AND (g.id_nivel_academico IS NULL OR m.id_nivel_academico IS NULL OR m.id_nivel_academico = g.id_nivel_academico)
                    )
                """)
                params.append(id_docente)

            if search and id_docente:
                # Docentes no conocen las claves: también se busca por alumno del grupo (nombre o número de control).
                # Cada palabra debe aparecer en el nombre completo del alumno.
                palabras = search.split()
                cond_nombre = " AND ".join(
                    ["CONCAT_WS(' ', a.nombre, a.apPaterno, a.apMaterno) LIKE %s"] * len(palabras))
                where_clauses.append(f"""
                    (g.clave LIKE %s OR EXISTS (
                        -- Alumno activo cuyo grupo actual es este (como en la captura) o inscrito activo en él
                        SELECT 1 FROM tb_alumnos a
                        WHERE a.statusAlumno = 'ACTIVO'
                          AND (a.idGrupo = g.id OR EXISTS (
                                SELECT 1 FROM tb_alumnogrupo ag
                                WHERE ag.idAlumno = a.idAlumno AND ag.idGrupo = g.id AND ag.estado = 'ACTIVO'))
                          AND (a.numeroControl LIKE %s OR ({cond_nombre}))
                    ))
                """)
                params.extend([f"%{search}%", f"%{search}%", *[f"%{p}%" for p in palabras]])
            elif search:
                where_clauses.append("g.clave LIKE %s")
                params.append(f"%{search}%")
            if id_centro_trabajo:
                where_clauses.append("g.id_centroTrabajo = %s")
                params.append(id_centro_trabajo)
            if id_nivel_academico:
                where_clauses.append("g.id_nivel_academico = %s")
                params.append(id_nivel_academico)
            if id_generacion:
                where_clauses.append("g.idGeneracion = %s")
                params.append(id_generacion)
            if status_grupo:
                where_clauses.append("g.statusGrupo = %s")
                params.append(status_grupo)
            con_modalidad_estudio = tiene_modalidad_estudio(cursor)
            if modalidad_estudio and con_modalidad_estudio:
                where_clauses.append("g.modalidad_estudio = %s")
                params.append(normalizar_modalidad_estudio(modalidad_estudio))
            elif normalizar_modalidad_estudio(modalidad_estudio) == "ONLINE":
                where_clauses.append("1 = 0")
            if modalidad_horario:
                modalidad_upper = str(modalidad_horario).strip().upper()
                if "MATUTINO" in modalidad_upper:
                    where_clauses.append("""(
                        g.modalidadHorario LIKE %s 
                        OR g.modalidadHorario LIKE %s 
                        OR g.modalidadHorario LIKE %s
                    )""")
                    params.extend(["%MATUTINO%", "%MAÑANA%", "%MANANA%"])
                elif "VESPERTINO" in modalidad_upper:
                    where_clauses.append("""(
                        g.modalidadHorario LIKE %s 
                        OR g.modalidadHorario LIKE %s
                    )""")
                    params.extend(["%VESPERTINO%", "%TARDE%"])
                else:
                    where_clauses.append("g.modalidadHorario LIKE %s")
                    params.append(f"%{modalidad_horario}%")
            if dia:
                dia_upper = str(dia).strip().upper()
                if any(x in dia_upper for x in ["LUNES", "VIERNES", "ESCOLARIZADO", "LV"]):
                    where_clauses.append("""(
                        gd.dia LIKE %s OR gd.dia LIKE %s OR gd.dia = %s
                        OR g.clave LIKE %s OR g.clave LIKE %s 
                        OR c.nombre LIKE %s OR c.nombre LIKE %s
                    )""")
                    params.extend([
                        "%LUNES%", "%VIERNES%", "LUNES-VIERNES",
                        "BTI%", "%LV%",
                        "%BTI%", "%COMPUTACION%"
                    ])
                elif "SAB" in dia_upper or dia_upper == "S":
                    where_clauses.append("""(
                        gd.dia LIKE %s OR gd.dia = %s
                        OR ((g.clave LIKE %s OR g.clave LIKE %s) AND g.clave NOT LIKE %s AND g.clave NOT LIKE %s)
                    )""")
                    params.extend([
                        "%SAB%", "SABADO",
                        "%S", "%SAB%", "%LV%", "BTI%"
                    ])
                elif "DOM" in dia_upper or dia_upper == "D":
                    where_clauses.append("""(
                        gd.dia LIKE %s OR gd.dia = %s
                        OR ((g.clave LIKE %s OR g.clave LIKE %s) AND g.clave NOT LIKE %s)
                    )""")
                    params.extend([
                        "%DOM%", "DOMINGO",
                        "%D", "%DOM%", "BTI%"
                    ])
                else:
                    where_clauses.append("(gd.dia LIKE %s OR g.clave LIKE %s)")
                    params.extend([f"%{dia}%", f"%{dia}%"])

            where = (" WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

            # Obtener el total para la paginación
            sql_total = f"""
                SELECT COUNT(DISTINCT g.id) AS total 
                FROM tb_grupos g 
                LEFT JOIN tb_centrotrabajo c ON g.id_centroTrabajo = c.id
                LEFT JOIN tb_grupodias gd ON g.id = gd.idGrupo
                {where}
            """
            cursor.execute(sql_total, params)
            total = cursor.fetchone()["total"]

            # Obtener los datos paginados
            col_modalidad_estudio = "g.modalidad_estudio" if con_modalidad_estudio else "'PRESENCIAL'"
            sql_datos = f"""
                SELECT 
                    g.id, 
                    g.clave, 
                    g.fechaCreacion, 
                    g.fechaInicio, 
                    g.fechaFin,
                    g.id_centroTrabajo, 
                    c.nombre AS nombreCentroTrabajo,
                    g.id_tipoPeriodo, 
                    tp.nombrePeriodo,
                    g.id_planEstudios, 
                    g.id_nivel_academico,
                    n.nombre AS nombre_nivel,
                    g.idGeneracion,
                    gen.nombreGeneracion,
                    gen.generacion AS numeroGeneracion,
                    g.modalidadHorario,
                    {col_modalidad_estudio} AS modalidad_estudio,
                    g.statusGrupo,
                    IFNULL(GROUP_CONCAT(gd.dia), '') AS diasClase,
                    (SELECT COUNT(*) FROM tb_alumnogrupo WHERE idGrupo = g.id AND estado = 'ACTIVO') AS alumnos_count,
                    (SELECT aula FROM tb_horarios WHERE id_grupo = g.id LIMIT 1) AS aula
                FROM tb_grupos g
                LEFT JOIN tb_centrotrabajo c ON g.id_centroTrabajo = c.id
                LEFT JOIN tb_tipoperiodo tp ON g.id_tipoPeriodo = tp.id
                LEFT JOIN tb_niveles_academicos n ON g.id_nivel_academico = n.id
                LEFT JOIN tb_generaciones gen ON g.idGeneracion = gen.id
                LEFT JOIN tb_grupodias gd ON g.id = gd.idGrupo
                {where}
                GROUP BY g.id
                ORDER BY g.id DESC
                LIMIT %s OFFSET %s
            """
            cursor.execute(sql_datos, params + [limit, offset])
            data = cursor.fetchall()
            
            for row in data:
                dias_str = row.get("diasClase")
                dias_list = dias_str.split(",") if dias_str else []
                if not dias_list:
                    modalidad = (row.get("modalidadHorario") or "").upper()
                    if "SABADO" in modalidad or "SÁBADO" in modalidad:
                        dias_list = ["SABADO"]
                    elif "DOMINGO" in modalidad:
                        dias_list = ["DOMINGO"]
                    elif "MATUTINO" in modalidad or "VESPERTINO" in modalidad:
                        dias_list = ["LUNES-VIERNES"]
                    else:
                        clave = (row.get("clave") or "").upper()
                        if clave.endswith("S"):
                            dias_list = ["SABADO"]
                        elif clave.endswith("D"):
                            dias_list = ["DOMINGO"]
                        elif "LV" in clave or "BTI" in clave:
                            dias_list = ["LUNES-VIERNES"]
                        else:
                            if row.get("id_centroTrabajo") == 2:
                                dias_list = ["LUNES-VIERNES"]
                            else:
                                dias_list = ["SABADO"]
                row["diasClase"] = dias_list
                
                try:
                    from app.services.periodos_academico import PeriodoAcademicoService
                    res_nivel = PeriodoAcademicoService.calcularNivelGrupo(row["id"])
                    if res_nivel:
                        if res_nivel.get("cambiado"):
                            try:
                                PeriodoAcademicoService.actualizarNivelGrupo(row["id"])
                            except Exception as ex_act:
                                print(f"Error actualizando nivel en BD para grupo {row['id']}:", ex_act)

                        nuevo_nivel = res_nivel.get("id_nivel_academico")
                        if nuevo_nivel:
                            row["id_nivel_academico"] = nuevo_nivel
                            if nuevo_nivel <= 6:
                                row["nombre_nivel"] = f"{nuevo_nivel}er Trimestre" if nuevo_nivel in [1, 3] else (f"{nuevo_nivel}do Trimestre" if nuevo_nivel == 2 else f"{nuevo_nivel}to Trimestre")
                            else:
                                sem_n = nuevo_nivel - 6
                                row["nombre_nivel"] = f"{sem_n}er Semestre" if sem_n in [1, 3] else (f"{sem_n}do Semestre" if sem_n == 2 else f"{sem_n}to Semestre")

                        # Convert to string to ensure clean JSON serialization in Flask
                        row["fechaInicioNivel"] = str(res_nivel.get("fechaInicioNivel")) if res_nivel.get("fechaInicioNivel") else None
                        row["fechaFinNivel"] = str(res_nivel.get("fechaFinNivel")) if res_nivel.get("fechaFinNivel") else None
                except Exception as ex:
                    print("Error al calcular nivel del grupo:", ex)

            if id_docente:
                grupos_validos = []
                for row in data:
                    nivel_grp = row.get("id_nivel_academico")
                    cursor.execute("""
                        SELECT 1 
                        FROM tb_horarios h
                        JOIN tb_materias m ON h.id_materia = m.id
                        WHERE h.id_grupo = %s 
                          AND h.id_docente = %s
                          AND (m.id_nivel_academico IS NULL OR %s IS NULL OR m.id_nivel_academico = %s)
                        LIMIT 1
                    """, (row["id"], id_docente, nivel_grp, nivel_grp))
                    if cursor.fetchone():
                        grupos_validos.append(row)
                data = grupos_validos
                if len(data) < total:
                    total = len(data)

            return {
                "page": page,
                "limit": limit,
                "total": total,
                "total_pages": (total + limit - 1) // limit if limit > 0 else 1,
                "search": search,
                "data": data,
            }
        finally:
            cursor.close()
            conexion.close()

    # para crear los grupos
    @staticmethod
    def create(data):
        conexion = get_connection()
        cursor = conexion.cursor()
        try:
            fecha_inicio_str = data.get("fechaInicio")
            fecha_fin = data.get("fechaFin")
            duracion_semanas = data.get("duracionSemanas")
            
            if duracion_semanas and fecha_inicio_str:
                # Calcular fechaFin sumando semanas
                fecha_inicio_dt = datetime.datetime.strptime(fecha_inicio_str, "%Y-%m-%d")
                fecha_fin_dt = fecha_inicio_dt + datetime.timedelta(weeks=int(duracion_semanas))
                fecha_fin = fecha_fin_dt.strftime("%Y-%m-%d")

            query = """
                INSERT INTO tb_grupos (
                    clave, fechaCreacion, fechaInicio, fechaFin, 
                    id_centroTrabajo, id_tipoPeriodo, id_planEstudios, modalidadHorario, id_nivel_academico,statusGrupo
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """
            values = (
                data.get("clave"),
                data.get("fechaCreacion"),
                fecha_inicio_str,
                fecha_fin,
                data.get("id_centroTrabajo"),
                data.get("id_tipoPeriodo"),
                data.get("id_planEstudios"),
                data.get("modalidadHorario"),
                data.get("id_nivel_academico"),
                data.get("statusGrupo")
            )
            cursor.execute(query, values)
            
            id_grupo = cursor.lastrowid
            if tiene_modalidad_estudio(cursor):
                cursor.execute("UPDATE tb_grupos SET modalidad_estudio = %s WHERE id = %s",
                               (normalizar_modalidad_estudio(data.get("modalidad_estudio")), id_grupo))
            
            # Guardar los días de clase si vienen en el payload
            dias_clase = data.get("diasClase", [])
            if dias_clase:
                query_dias = "INSERT INTO tb_grupodias (idGrupo, dia) VALUES (%s, %s)"
                for dia in dias_clase:
                    cursor.execute(query_dias, (id_grupo, dia))
                    
            conexion.commit()
            return {"mensaje": "Grupo creado correctamente", "idGrupo": id_grupo}
        except Exception as e:
            conexion.rollback()
            return {"error": str(e)}
        finally:
            cursor.close()
            conexion.close()
#para obtener los alumnos por grupo
    @staticmethod
    def get_alumnos_by_grupo(id_grupo):
        conexion = get_connection()
        cursor = conexion.cursor()
        try:
            query = """
                SELECT a.*
                FROM tb_alumnos a
                INNER JOIN tb_alumnogrupo ag 
                    ON a.idAlumno = ag.idAlumno
                WHERE ag.idGrupo = %s AND a.statusAlumno = 'ACTIVO'
            """
            cursor.execute(query, (id_grupo,))
            return cursor.fetchall()
        finally:
            cursor.close()
            conexion.close()
   #para actualizar los datos de un grupo
    @staticmethod
    def update(id_grupo, data):
        conexion = get_connection()
        cursor = conexion.cursor()
        try:
            fecha_inicio_str = data.get("fechaInicio")
            fecha_fin = data.get("fechaFin")

            query = """
                UPDATE tb_grupos 
                SET
                    clave = %s,
                    fechaCreacion = %s,
                    fechaInicio = %s,
                    fechaFin = %s,
                    id_centroTrabajo = %s,
                    id_tipoPeriodo = %s,
                    id_planEstudios = %s,
                    modalidadHorario = %s,
                    id_nivel_academico = %s,
                    statusGrupo = %s
                WHERE id = %s
            """
            values = (
                data.get("clave"),
                data.get("fechaCreacion"),
                fecha_inicio_str,
                fecha_fin,
                data.get("id_centroTrabajo"),
                data.get("id_tipoPeriodo"),
                data.get("id_planEstudios"),
                data.get("modalidadHorario"),
                data.get("id_nivel_academico"),
                data.get("statusGrupo"),
                id_grupo
            )
            cursor.execute(query, values)
            if "modalidad_estudio" in data and tiene_modalidad_estudio(cursor):
                cursor.execute("UPDATE tb_grupos SET modalidad_estudio = %s WHERE id = %s",
                               (normalizar_modalidad_estudio(data.get("modalidad_estudio")), id_grupo))
            
            # Actualizar días de clase si vienen en el payload
            dias_clase = data.get("diasClase", [])
            if dias_clase:
                cursor.execute("DELETE FROM tb_grupodias WHERE idGrupo = %s", (id_grupo,))
                query_dias = "INSERT INTO tb_grupodias (idGrupo, dia) VALUES (%s, %s)"
                for dia in dias_clase:
                    cursor.execute(query_dias, (id_grupo, dia))

            conexion.commit()
            return {"mensaje": "Grupo actualizado correctamente", "idGrupo": id_grupo}
        except Exception as e:
            conexion.rollback()
            return {"error": str(e)}
        finally:
            cursor.close()
            conexion.close()

    @staticmethod
    #para obtener la informacion de un solo grupo
    def get_grupo(id_grupo):
        import pymysql
        conexion = get_connection()
        cursor = conexion.cursor(pymysql.cursors.DictCursor)
        try:
            query = """
                SELECT g.*, n.nombre AS nombre_nivel
                FROM tb_grupos g
                LEFT JOIN tb_niveles_academicos n ON g.id_nivel_academico = n.id
                WHERE g.id = %s
            """
            cursor.execute(query, (id_grupo,))
            grupo = cursor.fetchone()
            
            if grupo:
                try:
                    from app.services.periodos_academico import PeriodoAcademicoService
                    periodo_info = PeriodoAcademicoService.calcularNivelGrupo(id_grupo)
                    if periodo_info:
                        # Convertir fechas a string para serialización JSON segura
                        grupo["fechaInicioNivel"] = periodo_info["fechaInicioNivel"].strftime("%Y-%m-%d") if isinstance(periodo_info["fechaInicioNivel"], datetime.date) else periodo_info["fechaInicioNivel"]
                        grupo["fechaFinNivel"] = periodo_info["fechaFinNivel"].strftime("%Y-%m-%d") if isinstance(periodo_info["fechaFinNivel"], datetime.date) else periodo_info["fechaFinNivel"]
                except Exception as e:
                    print(f"Error calculating level period: {e}")
                    
            return grupo
        finally:
            cursor.close()
            conexion.close()

    @staticmethod
    def delete(id_grupo):
        conexion = get_connection()
        cursor = conexion.cursor()
        try:
            # 1. Desvincular alumnos en tb_alumnos (poner idGrupo = NULL)
            cursor.execute("UPDATE tb_alumnos SET idGrupo = NULL WHERE idGrupo = %s", (id_grupo,))
            # 2. Eliminar días del grupo
            cursor.execute("DELETE FROM tb_grupodias WHERE idGrupo = %s", (id_grupo,))
            # 3. Eliminar relación alumno-grupo en tb_alumnogrupo
            cursor.execute("DELETE FROM tb_alumnogrupo WHERE idGrupo = %s", (id_grupo,))
            # 4. Eliminar horarios del grupo
            cursor.execute("DELETE FROM tb_horarios WHERE id_grupo = %s", (id_grupo,))
            # 5. Eliminar el grupo
            cursor.execute("DELETE FROM tb_grupos WHERE id = %s", (id_grupo,))
            
            conexion.commit()
            return {"mensaje": "Grupo eliminado correctamente", "idGrupo": id_grupo}
        except Exception as e:
            conexion.rollback()
            return {"error": str(e)}
        finally:
            cursor.close()
            conexion.close()
    