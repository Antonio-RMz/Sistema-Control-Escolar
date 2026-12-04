-- =====================================================================================
-- Online: orden especial por alumno (alumnos que ya cursaban online antes del sistema)
--
--   tb_alumnos.online_orden_bloques   Orden de los bloques por trimestre cuando el alumno NO sigue el del plan
--                                     de su grupo. JSON: {"1": [2, 3, 1]} = en el 1er trimestre cursa el bloque 2,
--                                     luego el 3 y al final el 1. NULL = orden normal.
--   tb_alumnos.online_desfase_semanas Semanas que su calendario va detrás (+) o delante (-) del de su grupo.
--                                     Se calcula al migrarlo para que quede al corriente con lo que ya pagó.
--
-- Se puede correr varias veces: solo agrega lo que falta.
-- =====================================================================================

SET @t = 'tb_alumnos', @c = 'online_orden_bloques', @d = "VARCHAR(120) NULL COMMENT 'Orden especial de bloques por trimestre (JSON)'";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

SET @t = 'tb_alumnos', @c = 'online_desfase_semanas', @d = "SMALLINT NOT NULL DEFAULT 0 COMMENT 'Semanas de desfase contra el calendario del grupo'";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;
