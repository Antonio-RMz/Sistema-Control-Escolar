-- =====================================================================================
-- Grupos: modalidad de estudio (PRESENCIAL u ONLINE)
--
--   tb_grupos.modalidad_estudio   ONLINE = grupo BGNE cuyos alumnos cursan todos en línea (Moodle y pagos por
--                                 semana). No sustituye a modalidadHorario, que sigue guardando el día y turno
--                                 (SABADO MAÑANA, DOMINGO MAÑANA...), del que dependen asistencias y actas.
--
-- Se puede correr varias veces: solo agrega lo que falta. Los grupos existentes quedan como PRESENCIAL.
-- =====================================================================================

SET @t = 'tb_grupos', @c = 'modalidad_estudio', @d = "VARCHAR(20) NOT NULL DEFAULT 'PRESENCIAL' COMMENT 'PRESENCIAL u ONLINE' AFTER `modalidadHorario`";
SET @s = (SELECT IF(COUNT(*) = 0, CONCAT('ALTER TABLE `', @t, '` ADD COLUMN `', @c, '` ', @d), 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = @t AND COLUMN_NAME = @c);
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;
