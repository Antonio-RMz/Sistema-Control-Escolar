-- =====================================================================================
-- Modalidad online BGNE: tablas, columnas y plan de bloques
-- Fecha: 2026-12-02
--
-- Sin esto, el módulo "Alumnos online" responde "Ocurrió un error interno"
-- (Table 'tb_online_planes' doesn't exist).
--
-- Junta en un solo script lo que hacían fase1_modalidad_online.sql, migrar_online_78_semanas.py
-- y migrar_online_grupos.py, y deja el plan igual que en escuelabti_dev.
--
-- SEGURO DE EJECUTAR EN PRODUCCIÓN:
--   * Solo crea tablas y agrega columnas que falten; no borra ni modifica datos existentes.
--   * Se puede ejecutar más de una vez: revisa cada tabla y columna antes de crearla, y el plan
--     solo se siembra si todavía no tiene bloques.
--   * Compatible con MySQL 8 (no usa ADD COLUMN IF NOT EXISTS, que solo existe en MariaDB).
-- =====================================================================================


-- -------------------------------------------------------------------------------------
-- 1. Columnas en tablas existentes (solo se agregan si faltan)
-- -------------------------------------------------------------------------------------

-- tb_alumnos.modalidad_estudio
SET @t = 'tb_alumnos', @c = 'modalidad_estudio', @d = "ENUM('PRESENCIAL','ONLINE') NOT NULL DEFAULT 'PRESENCIAL'";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

-- tb_alumnos.dia_pago
SET @t = 'tb_alumnos', @c = 'dia_pago', @d = "ENUM('LUNES','MARTES','MIERCOLES','JUEVES','VIERNES','SABADO','DOMINGO') NOT NULL DEFAULT 'SABADO'";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

-- tb_alumnos.moodle_user_id
SET @t = 'tb_alumnos', @c = 'moodle_user_id', @d = "INT NULL";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

-- tb_alumnos.moodle_username
SET @t = 'tb_alumnos', @c = 'moodle_username', @d = "VARCHAR(100) NULL";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

-- tb_alumnos.moodle_password
SET @t = 'tb_alumnos', @c = 'moodle_password', @d = "VARCHAR(100) NULL";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

-- tb_alumnos.semana_actual_pagada
SET @t = 'tb_alumnos', @c = 'semana_actual_pagada', @d = "INT NOT NULL DEFAULT 0";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

-- tb_alumnos.fecha_proximo_pago
SET @t = 'tb_alumnos', @c = 'fecha_proximo_pago', @d = "DATE NULL";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

-- tb_alumnos.trimestre_inicio_online
SET @t = 'tb_alumnos', @c = 'trimestre_inicio_online', @d = "INT NULL DEFAULT 1 COMMENT 'Trimestre en que inició modalidad online'";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

-- tb_alumnos.semanas_totales_pagadas
SET @t = 'tb_alumnos', @c = 'semanas_totales_pagadas', @d = "INT NULL DEFAULT 0 COMMENT 'Total acumulado de semanas pagadas'";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

-- tb_alumnos.semana_inicio_online
SET @t = 'tb_alumnos', @c = 'semana_inicio_online', @d = "SMALLINT NULL COMMENT 'Semana global (1-78) en la que entra a online'";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

-- tb_grupos.id_plan_online
SET @t = 'tb_grupos', @c = 'id_plan_online', @d = "INT NULL COMMENT 'Plan de bloques online (BGNE). NULL = plan base'";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

-- tb_materias.id_curso_moodle
SET @t = 'tb_materias', @c = 'id_curso_moodle', @d = "INT NULL COMMENT 'ID del curso correspondiente en Moodle'";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

-- tb_materias.mes_bloque
SET @t = 'tb_materias', @c = 'mes_bloque', @d = "TINYINT NULL COMMENT 'Mes o bloque en modalidad online (1, 2, 3)'";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

-- tb_materias.par_materia_orden
SET @t = 'tb_materias', @c = 'par_materia_orden', @d = "TINYINT NULL DEFAULT 1 COMMENT '1 = Primera materia del mes, 2 = Segunda materia del mes'";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;


-- -------------------------------------------------------------------------------------
-- 2. Pagos online
-- -------------------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS tb_alumno_pagos (
    id                          INT AUTO_INCREMENT PRIMARY KEY,
    id_alumno                   INT NOT NULL,
    fecha_pago                  DATE NOT NULL,
    folio_ticket                VARCHAR(60) NOT NULL,
    semana_cubierta             INT NOT NULL,
    semanas_pagadas             INT DEFAULT 1 COMMENT 'Cantidad de semanas pagadas en esta exhibicion',
    id_nivel_academico          INT NULL COMMENT 'Trimestre o nivel academico cubierto',
    mes_bloque                  INT NULL COMMENT 'Mes cubierto (1, 2, 3)',
    monto                       DECIMAL(10,2) DEFAULT 0.00,
    metodo_pago                 VARCHAR(50) NOT NULL DEFAULT 'EFECTIVO',
    observaciones               TEXT NULL,
    registrado_por              VARCHAR(100) NULL,
    sincronizado_moodle         TINYINT(1) NOT NULL DEFAULT 0,
    fecha_sincronizacion_moodle DATETIME NULL,
    created_at                  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    semana_desde                SMALLINT NULL COMMENT 'Primera semana global cubierta',
    semana_hasta                SMALLINT NULL COMMENT 'Última semana global cubierta',
    KEY idx_alumno (id_alumno),
    KEY idx_folio (folio_ticket),
    CONSTRAINT fk_pagos_alumno FOREIGN KEY (id_alumno) REFERENCES tb_alumnos (idAlumno) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Si tb_alumno_pagos ya existía con una versión anterior, se completan sus columnas
SET @t = 'tb_alumno_pagos', @c = 'semanas_pagadas', @d = "INT DEFAULT 1 COMMENT 'Cantidad de semanas pagadas en esta exhibicion'";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

SET @t = 'tb_alumno_pagos', @c = 'id_nivel_academico', @d = "INT NULL COMMENT 'Trimestre o nivel academico cubierto'";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

SET @t = 'tb_alumno_pagos', @c = 'mes_bloque', @d = "INT NULL COMMENT 'Mes cubierto (1, 2, 3)'";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

SET @t = 'tb_alumno_pagos', @c = 'registrado_por', @d = "VARCHAR(100) NULL";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

SET @t = 'tb_alumno_pagos', @c = 'sincronizado_moodle', @d = "TINYINT(1) NOT NULL DEFAULT 0";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

SET @t = 'tb_alumno_pagos', @c = 'fecha_sincronizacion_moodle', @d = "DATETIME NULL";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

SET @t = 'tb_alumno_pagos', @c = 'semana_desde', @d = "SMALLINT NULL COMMENT 'Primera semana global cubierta'";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

SET @t = 'tb_alumno_pagos', @c = 'semana_hasta', @d = "SMALLINT NULL COMMENT 'Última semana global cubierta'";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;


-- -------------------------------------------------------------------------------------
-- 3. Plan de bloques online y semanas pagadas por alumno
-- -------------------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS tb_online_planes (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    nombre      VARCHAR(120) NOT NULL,
    descripcion VARCHAR(255) NULL,
    activo      TINYINT(1) NOT NULL DEFAULT 1,
    created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS tb_online_plan_bloques (
    id        INT AUTO_INCREMENT PRIMARY KEY,
    id_plan   INT NOT NULL,
    trimestre TINYINT NOT NULL COMMENT '1 a 6',
    bloque    TINYINT NOT NULL COMMENT '1 a 3',
    semanas   TINYINT NOT NULL COMMENT 'Duración del bloque; los 3 bloques del trimestre suman 13',
    UNIQUE KEY uk_plan_trim_bloque (id_plan, trimestre, bloque),
    CONSTRAINT fk_opb_plan FOREIGN KEY (id_plan) REFERENCES tb_online_planes (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS tb_online_bloque_cursos (
    id               INT AUTO_INCREMENT PRIMARY KEY,
    id_plan_bloque   INT NOT NULL,
    orden            TINYINT NOT NULL DEFAULT 1,
    nombre           VARCHAR(200) NOT NULL,
    moodle_course_id INT NULL COMMENT 'ID del curso en Moodle',
    UNIQUE KEY uk_bloque_orden (id_plan_bloque, orden),
    CONSTRAINT fk_obc_bloque FOREIGN KEY (id_plan_bloque) REFERENCES tb_online_plan_bloques (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS tb_online_curso_materias (
    id_bloque_curso INT NOT NULL,
    id_materia      INT NOT NULL,
    PRIMARY KEY (id_bloque_curso, id_materia),
    CONSTRAINT fk_ocm_curso FOREIGN KEY (id_bloque_curso) REFERENCES tb_online_bloque_cursos (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS tb_alumno_semanas_online (
    id                    INT AUTO_INCREMENT PRIMARY KEY,
    id_alumno             INT NOT NULL,
    semana_global         SMALLINT NOT NULL COMMENT '1 a 78',
    id_pago               INT NULL,
    fecha_pago            DATE NOT NULL,
    estatus               ENUM('EN_ESPERA','HABILITADA') NOT NULL DEFAULT 'EN_ESPERA',
    fecha_habilitada      DATETIME NULL,
    fecha_limite          DATETIME NULL COMMENT '6 días naturales desde el desbloqueo, 23:59:59',
    fecha_limite_original DATETIME NULL,
    prorroga_por          VARCHAR(100) NULL,
    prorroga_fecha        DATETIME NULL,
    moodle_sincronizado   TINYINT(1) NOT NULL DEFAULT 0,
    moodle_error          VARCHAR(255) NULL,
    created_at            DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at            DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uk_alumno_semana (id_alumno, semana_global),
    KEY idx_estatus (estatus, moodle_sincronizado),
    KEY idx_pago (id_pago)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;


-- -------------------------------------------------------------------------------------
-- 4. Plan "BGNE Online" (5 + 4 + 4 semanas por trimestre), igual que en escuelabti_dev.
--    Solo se siembra si el plan todavía no tiene bloques.
--    El ID del curso de Moodle se toma de tb_materias.id_curso_moodle si ya estaba capturado;
--    si no, se captura después en Alumnos online > Grupos y bloques.
-- -------------------------------------------------------------------------------------

INSERT INTO tb_online_planes (nombre, descripcion)
SELECT 'BGNE Online', '6 trimestres de 13 semanas (78 semanas). Bloques 5 + 4 + 4.'
FROM DUAL WHERE NOT EXISTS (SELECT 1 FROM tb_online_planes);

SET @plan = (SELECT id FROM tb_online_planes ORDER BY id LIMIT 1);
SET @sembrar = (SELECT COUNT(*) = 0 FROM tb_online_plan_bloques WHERE id_plan = @plan);

-- Trimestre, bloque, curso (orden dentro del bloque) e ID de materia.
-- Dos materias con el mismo orden comparten un curso de Moodle (curso fusionado).
DROP TEMPORARY TABLE IF EXISTS tmp_online_mapa;
CREATE TEMPORARY TABLE tmp_online_mapa (trimestre TINYINT, bloque TINYINT, orden TINYINT, id_materia INT);
INSERT INTO tmp_online_mapa VALUES
    (1,1,1,10), (1,1,2,9),  (1,1,2,12), (1,2,1,13), (1,2,2,11), (1,3,1,8),  (1,3,2,14),
    (2,1,1,17), (2,1,2,20), (2,2,1,16), (2,2,1,19), (2,2,2,18), (2,3,1,15), (2,3,2,21),
    (3,1,1,27), (3,1,2,24), (3,2,1,23), (3,2,1,26), (3,2,2,22), (3,3,1,28), (3,3,2,25),
    (4,1,1,34), (4,1,2,32), (4,2,1,30), (4,2,1,33), (4,2,2,35), (4,3,1,31), (4,3,2,29),
    (5,1,1,36), (5,1,2,40), (5,2,1,37), (5,2,2,38), (5,3,1,41), (5,3,2,39),
    (6,1,1,44), (6,1,2,42), (6,2,1,43), (6,2,2,46), (6,3,1,47), (6,3,2,45);

INSERT INTO tb_online_plan_bloques (id_plan, trimestre, bloque, semanas)
SELECT @plan, t.n, b.n, IF(b.n = 1, 5, 4)
FROM (SELECT 1 AS n UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4 UNION ALL SELECT 5 UNION ALL SELECT 6) t
CROSS JOIN (SELECT 1 AS n UNION ALL SELECT 2 UNION ALL SELECT 3) b
WHERE @sembrar = 1;

INSERT INTO tb_online_bloque_cursos (id_plan_bloque, orden, nombre, moodle_course_id)
SELECT pb.id, mp.orden,
       LEFT(GROUP_CONCAT(TRIM(m.nombreMateria) ORDER BY m.id SEPARATOR ' / '), 200),
       IF(COUNT(DISTINCT IF(m.id_curso_moodle > 1, m.id_curso_moodle, NULL)) = 1,
          MAX(IF(m.id_curso_moodle > 1, m.id_curso_moodle, NULL)), NULL)
FROM tmp_online_mapa mp
JOIN tb_materias m ON m.id = mp.id_materia
JOIN tb_online_plan_bloques pb ON pb.id_plan = @plan AND pb.trimestre = mp.trimestre AND pb.bloque = mp.bloque
WHERE @sembrar = 1
GROUP BY pb.id, mp.orden;

INSERT INTO tb_online_curso_materias (id_bloque_curso, id_materia)
SELECT bc.id, mp.id_materia
FROM tmp_online_mapa mp
JOIN tb_materias m ON m.id = mp.id_materia
JOIN tb_online_plan_bloques pb ON pb.id_plan = @plan AND pb.trimestre = mp.trimestre AND pb.bloque = mp.bloque
JOIN tb_online_bloque_cursos bc ON bc.id_plan_bloque = pb.id AND bc.orden = mp.orden
WHERE @sembrar = 1;

DROP TEMPORARY TABLE IF EXISTS tmp_online_mapa;


-- -------------------------------------------------------------------------------------
-- Verificación
--   * Deben salir 18 bloques (6 trimestres x 3) y 36 cursos.
--   * Revisa que los nombres de materia correspondan: si una materia no existe en esta base,
--     su curso no aparece.
-- -------------------------------------------------------------------------------------

SELECT pb.trimestre, pb.bloque, pb.semanas, bc.orden AS curso, bc.nombre, bc.moodle_course_id,
       GROUP_CONCAT(cm.id_materia ORDER BY cm.id_materia) AS materias
FROM tb_online_plan_bloques pb
LEFT JOIN tb_online_bloque_cursos bc ON bc.id_plan_bloque = pb.id
LEFT JOIN tb_online_curso_materias cm ON cm.id_bloque_curso = bc.id
GROUP BY pb.id, bc.id
ORDER BY pb.trimestre, pb.bloque, bc.orden;
