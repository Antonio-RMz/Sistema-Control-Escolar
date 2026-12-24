from app.config.conexion import get_connection
from app.services.grupos_service import tiene_modalidad_estudio
import pymysql
import datetime
from datetime import timedelta


class HorariosService:
    @staticmethod
    def create_horario_grupo(data):
        conexion = get_connection()
        cursor = conexion.cursor()
        try:
            id_grupo = data.get("id_grupo")
            diaSemana = data.get("diaSemana")
            horaInicio = data.get("horaInicio") or data.get("horainicio")
            horaFin = data.get("horaFin") or data.get("horafin")
            id_docente = data.get("id_docente")
            aula = data.get("aula")
            es_prehorario = data.get("es_prehorario", 0)
            # Soporta tanto un arreglo de IDs en 'materias' como una sola materia 'id_materia'
            materias = data.get("materias", [])
            if not materias:
                if data.get("id_materia"):
                    materias = [data.get("id_materia")]

            if not materias or not id_docente:
                return {"error": "Faltan datos de la materia o docente"}, 400

            # Un grupo con modalidad de estudio ONLINE estudia en Moodle: no lleva horario de clases
            if tiene_modalidad_estudio(cursor):
                cursor.execute("SELECT modalidad_estudio FROM tb_grupos WHERE id = %s", (id_grupo,))
                fila = cursor.fetchone()
                valor = (fila.get("modalidad_estudio") if isinstance(fila, dict) else fila[0]) if fila else None
                if str(valor or "").upper() == "ONLINE":
                    return {"error": "Este grupo es online: sus alumnos estudian en Moodle y no lleva horario de clases."}, 400

            query = "INSERT INTO tb_horarios (id_grupo, id_materia, id_docente, diaSemana, horaInicio, horaFin, aula, es_prehorario) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
            
            # Insertar todas las materias para el mismo docente de forma atómica
            for id_materia in materias:
                cursor.execute(
                    query,
                    (
                        id_grupo,
                        id_materia,
                        id_docente,
                        diaSemana,
                        horaInicio,
                        horaFin,
                        aula,
                        es_prehorario
                    )
                )
            conexion.commit()
            return {"mensaje": "Horario de grupo creado correctamente"}
        except Exception as e:
            conexion.rollback()
            raise e
        finally:
            cursor.close()
            conexion.close()

    @staticmethod
    def get_asignaciones():
        """Docente, materia y día de cada clase de todos los grupos (misma consulta que hacía Laravel)."""
        conexion = get_connection()
        cursor = conexion.cursor(pymysql.cursors.DictCursor)
        try:
            cursor.execute("""
                SELECT h.id_grupo, h.id_docente, h.id_materia, m.nombreMateria, h.diaSemana
                FROM tb_horarios h
                JOIN tb_materias m ON h.id_materia = m.id
            """)
            return cursor.fetchall()
        finally:
            cursor.close()
            conexion.close()

    @staticmethod
    def getHorariosGrupo(id_grupo, agrupado=False, es_prehorario=0):
        conexion = get_connection()
        cursor = conexion.cursor(pymysql.cursors.DictCursor)
        try:
            sql = """
                SELECT
                    h.id_horario AS id,
                    h.id_grupo,
                    h.id_materia,
                    h.id_docente,
                    h.diaSemana,
                    h.aula,
                    TIME_FORMAT(h.horaInicio, '%%H:%%i:%%s') AS horaInicio,
                    TIME_FORMAT(h.horaFin, '%%H:%%i:%%s') AS horaFin,
                    m.nombreMateria AS materia_nombre,
                    CONCAT_WS(' ', d.nombreDocente, COALESCE(d.apPaternoDocente, ''), COALESCE(d.apMaternoDocente, '')) AS docente_nombre,
                    m.id_nivel_academico AS id_nivel_materia,
                    d.colorDocente AS docente_color
                FROM tb_horarios h
                LEFT JOIN tb_materias m ON h.id_materia = m.id
                LEFT JOIN tb_docentes d ON h.id_docente = d.idDocente
                WHERE h.id_grupo = %s AND h.es_prehorario = %s
                ORDER BY h.diaSemana, h.horaInicio
            """
            cursor.execute(sql, (id_grupo, es_prehorario))
            horarios = cursor.fetchall()

            if not agrupado:
                return horarios

            # Agrupar por día, rango de hora, docente y aula
            grouped = {}
            for h in horarios:
                key = (h["diaSemana"], h["horaInicio"], h["horaFin"], h["id_docente"], h["aula"])
                if key not in grouped:
                    grouped[key] = {
                        "diaSemana": h["diaSemana"],
                        "horaInicio": h["horaInicio"],
                        "horaFin": h["horaFin"],
                        "id_docente": h["id_docente"],
                        "docente_nombre": h["docente_nombre"],
                        "docente_color": h.get("docente_color") or "#FFFFFF",
                        "aula": h["aula"],
                        "clases": []
                    }
                grouped[key]["clases"].append({
                    "id_horario": h["id"],
                    "id_materia": h["id_materia"],
                    "materia_nombre": h["materia_nombre"],
                    "id_docente": h["id_docente"],
                    "docente_nombre": h["docente_nombre"],
                    "docente_color": h.get("docente_color") or "#FFFFFF",
                    "id_nivel_materia": h["id_nivel_materia"],
                    "aula": h["aula"]
                })

            return list(grouped.values())
        finally:
            cursor.close()
            conexion.close()

    @staticmethod
    def validacionHorario(id_grupo, id_materia, id_docente, diaSemana, horaInicio, horaFin, es_prehorario=0,
                          aula=None, exclude_ids=None):
        conexion = get_connection()
        cursor = conexion.cursor(pymysql.cursors.DictCursor)
        try:
            day_map = {
                "lunes": 1, "martes": 2, "miercoles": 3, "miércoles": 3,
                "jueves": 4, "viernes": 5, "sabado": 6, "sábado": 6,
                "domingo": 7
            }
            if isinstance(diaSemana, str):
                dia_semana_val = day_map.get(diaSemana.lower(), diaSemana)
            else:
                dia_semana_val = diaSemana

                        # Omitir validacion de conflictos si el grupo ya finalizo (es registro historico)
            # o si la materia que se programa no pertenece al nivel (trimestre/semestre) activo actual del grupo
            cursor.execute("SELECT id_nivel_academico, (fechaFin IS NOT NULL AND fechaFin < CURRENT_DATE) AS finalizado FROM tb_grupos WHERE id = %s", (id_grupo,))
            grupo_info = cursor.fetchone()

            cursor.execute("SELECT id_nivel_academico FROM tb_materias WHERE id = %s", (id_materia,))
            materia_info = cursor.fetchone()

            if grupo_info and materia_info:
                if grupo_info.get('finalizado') == 1:
                    return {
                        "success": True,
                        "mensaje": "Grupo finalizado. Omitiendo validacion de empalmes para registros historicos."
                    }
                materia_lvl = materia_info.get('id_nivel_academico')
                grupo_lvl = grupo_info.get('id_nivel_academico')
                if materia_lvl is not None and grupo_lvl is not None and int(materia_lvl) != int(grupo_lvl):
                    return {
                        "success": True,
                        "mensaje": "La materia no pertenece al nivel activo actual del grupo. Omitiendo validacion."
                    }

                        # If exclude_ids is provided, parse it to ensure it is a list of integers
            exclude_list = []
            if exclude_ids:
                if isinstance(exclude_ids, list):
                    exclude_list = [int(x) for x in exclude_ids if x is not None]
                elif isinstance(exclude_ids, (int, str)):
                    exclude_list = [int(exclude_ids)]

            exclude_clause = ""
            params_check = [id_docente, dia_semana_val, horaInicio]
            if exclude_list:
                exclude_clause = f" AND h.id_horario NOT IN ({','.join(['%s'] * len(exclude_list))}) "
                params_check.extend(exclude_list)
            params_check.append(id_grupo)

            # Validar empalmes
            # Si estamos validando un pre-horario (es_prehorario=1):
            # El docente está ocupado si tiene otro pre-horario asignado en esa hora
            # O si tiene una clase en un grupo regular activo que aún no termina (g.fechaFin >= CURRENT_DATE).
            # Si estamos validando un horario regular (es_prehorario=0):
            # El docente está ocupado si tiene otro horario regular asignado en esa hora.
            if int(es_prehorario) == 1:
                sql_check = f"""
                    SELECT 
                        h.id_grupo,
                        h.diaSemana,
                        h.horaInicio,
                        h.horaFin,
                        g.clave AS grupo_clave,
                        m.nombreMateria AS materia_nombre
                    FROM tb_horarios h
                    JOIN tb_grupos g ON h.id_grupo = g.id
                    JOIN tb_materias m ON h.id_materia = m.id
                    WHERE h.id_docente = %s
                    AND h.diaSemana = %s
                    AND h.horaInicio = %s
                    {exclude_clause}
                    AND h.id_grupo != %s
                    AND m.id_nivel_academico = g.id_nivel_academico
                    AND (g.fechaFin IS NULL OR g.fechaFin >= CURRENT_DATE) AND (h.es_prehorario = 1 OR h.es_prehorario = 0)
                """
            else:
                sql_check = f"""
                    SELECT 
                        h.id_grupo,
                        h.diaSemana,
                        h.horaInicio,
                        h.horaFin,
                        g.clave AS grupo_clave,
                        m.nombreMateria AS materia_nombre
                    FROM tb_horarios h
                    JOIN tb_grupos g ON h.id_grupo = g.id
                    JOIN tb_materias m ON h.id_materia = m.id
                    WHERE h.id_docente = %s
                    AND h.diaSemana = %s
                    AND h.horaInicio = %s
                    {exclude_clause}
                    AND h.id_grupo != %s
                    AND h.es_prehorario = 0
                    AND m.id_nivel_academico = g.id_nivel_academico
                    AND (g.fechaFin IS NULL OR g.fechaFin >= CURRENT_DATE)
                """

            cursor.execute(sql_check, tuple(params_check))
            existe_empalme = cursor.fetchone()
            
            if existe_empalme:
                def format_time(t):
                    if t is None:
                        return ""
                    s = str(t)
                    if "day" in s:
                        s = s.split(",")[-1].strip()
                    parts = s.split(":")
                    if len(parts) >= 2:
                        return f"{parts[0]}:{parts[1]}"
                    return s

                day_names = {
                    1: "Lunes", 2: "Martes", 3: "Miércoles", 4: "Jueves",
                    5: "Viernes", 6: "Sábado", 7: "Domingo"
                }
                dia_val = existe_empalme.get('diaSemana')
                dia_nombre = day_names.get(dia_val, str(dia_val))
                h_inicio = format_time(existe_empalme.get('horaInicio'))
                h_fin = format_time(existe_empalme.get('horaFin'))

                return {
                    "success": False,
                    "grupo_clave": existe_empalme['grupo_clave'],
                    "materia_nombre": existe_empalme['materia_nombre'],
                    "dia_nombre": dia_nombre,
                    "hora_inicio": h_inicio,
                    "hora_fin": h_fin,
                    "mensaje": f"El docente ya tiene una clase asignada en el grupo '{existe_empalme['grupo_clave']}' con la materia '{existe_empalme['materia_nombre']}' el día {dia_nombre} de {h_inicio} a {h_fin}."
                }

            # Validar empalmes de aula
            if aula:
                def format_time(t):
                    if t is None:
                        return ""
                    s = str(t)
                    if "day" in s:
                        s = s.split(",")[-1].strip()
                    parts = s.split(":")
                    if len(parts) >= 2:
                        return f"{parts[0]}:{parts[1]}"
                    return s

                exclude_clause_aula = ""
                params_aula = [aula, dia_semana_val, horaInicio]
                if exclude_list:
                    exclude_clause_aula = f" AND h.id_horario NOT IN ({','.join(['%s'] * len(exclude_list))}) "
                    params_aula.extend(exclude_list)
                params_aula.append(id_grupo)

                if int(es_prehorario) == 1:
                    sql_aula = f"""
                        SELECT 
                            h.id_grupo,
                            h.diaSemana,
                            h.horaInicio,
                            h.horaFin,
                            g.clave AS grupo_clave,
                            m.nombreMateria AS materia_nombre
                        FROM tb_horarios h
                        JOIN tb_grupos g ON h.id_grupo = g.id
                        JOIN tb_materias m ON h.id_materia = m.id
                        WHERE h.aula = %s
                        AND h.diaSemana = %s
                        AND h.horaInicio = %s
                        {exclude_clause_aula}
                        AND h.id_grupo != %s
                        AND m.id_nivel_academico = g.id_nivel_academico
                        AND (g.fechaFin IS NULL OR g.fechaFin >= CURRENT_DATE) AND (h.es_prehorario = 1 OR h.es_prehorario = 0)
                    """
                else:
                    sql_aula = f"""
                        SELECT 
                            h.id_grupo,
                            h.diaSemana,
                            h.horaInicio,
                            h.horaFin,
                            g.clave AS grupo_clave,
                            m.nombreMateria AS materia_nombre
                        FROM tb_horarios h
                        JOIN tb_grupos g ON h.id_grupo = g.id
                        JOIN tb_materias m ON h.id_materia = m.id
                        WHERE h.aula = %s
                        AND h.diaSemana = %s
                        AND h.horaInicio = %s
                        {exclude_clause_aula}
                        AND h.id_grupo != %s
                        AND h.es_prehorario = 0
                        AND m.id_nivel_academico = g.id_nivel_academico
                        AND (g.fechaFin IS NULL OR g.fechaFin >= CURRENT_DATE)
                    """

                cursor.execute(sql_aula, tuple(params_aula))
                existe_empalme_aula = cursor.fetchone()
                if existe_empalme_aula:
                    day_names = {
                        1: "Lunes", 2: "Martes", 3: "Miércoles", 4: "Jueves",
                        5: "Viernes", 6: "Sábado", 7: "Domingo"
                    }
                    dia_val = existe_empalme_aula.get('diaSemana')
                    dia_nombre = day_names.get(dia_val, str(dia_val))
                    h_inicio = format_time(existe_empalme_aula.get('horaInicio'))
                    h_fin = format_time(existe_empalme_aula.get('horaFin'))
                    return {
                        "success": False,
                        "grupo_clave": existe_empalme_aula['grupo_clave'],
                        "materia_nombre": existe_empalme_aula['materia_nombre'],
                        "dia_nombre": dia_nombre,
                        "hora_inicio": h_inicio,
                        "hora_fin": h_fin,
                        "mensaje": f"El aula '{aula}' ya está ocupada por el grupo '{existe_empalme_aula['grupo_clave']}' con la materia '{existe_empalme_aula['materia_nombre']}' el día {dia_nombre} de {h_inicio} a {h_fin}."
                    }

            return {
                "success": True,
                "mensaje": "El docente y el aula están disponibles para ese horario."
            }

            
        finally:
            cursor.close()
            conexion.close()

    @staticmethod
    def deleteHorarioGrupo(id_horario):
        conexion = get_connection()
        cursor = conexion.cursor()
        try:
            cursor.execute("DELETE FROM tb_horarios WHERE id_horario = %s", (id_horario,))
            conexion.commit()
            return {"mensaje": "Horario de grupo eliminado correctamente"}
        finally:
            cursor.close()
            conexion.close()

    @staticmethod
    def getHorariosDocente(id_docente):
        conexion = get_connection()
        cursor = conexion.cursor(pymysql.cursors.DictCursor)
        try:
            sql = """
                SELECT
                    h.id_horario AS id,
                    h.id_grupo,
                    g.clave AS grupo_clave,
                    g.id_centroTrabajo,
                    ct.nombre AS centro_nombre,
                    h.id_materia,
                    h.diaSemana,
                    h.aula,
                    TIME_FORMAT(h.horaInicio, '%%H:%%i:%%s') AS horaInicio,
                    TIME_FORMAT(h.horaFin, '%%H:%%i:%%s') AS horaFin,
                    m.nombreMateria AS materia_nombre,
                    na.nombre AS nivel_nombre,
                    CONCAT_WS(' ', d.nombreDocente, COALESCE(d.apPaternoDocente, ''), COALESCE(d.apMaternoDocente, '')) AS docente_nombre,
                    d.colorDocente AS docente_color
                FROM tb_horarios h
                JOIN tb_grupos g ON h.id_grupo = g.id
                LEFT JOIN tb_centrotrabajo ct ON g.id_centroTrabajo = ct.id
                LEFT JOIN tb_materias m ON h.id_materia = m.id
                LEFT JOIN tb_docentes d ON h.id_docente = d.idDocente
                LEFT JOIN tb_niveles_academicos na ON g.id_nivel_academico = na.id
                WHERE h.id_docente = %s
                  AND g.fechaFin >= CURDATE()
                  AND h.es_prehorario = 0
                  AND (m.id_nivel_academico IS NULL OR m.id_nivel_academico = g.id_nivel_academico)
                ORDER BY g.id_centroTrabajo, h.diaSemana, h.horaInicio
            """
            cursor.execute(sql, (id_docente,))
            return cursor.fetchall()
        finally:
            cursor.close()
            conexion.close()

