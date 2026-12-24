-- =====================================================================================
-- Tickets: el reporte se captura en tres apartados
--
--   tb_tickets.pasos        Pasos para reproducir el error (obligatorio desde el formulario)
--   tb_tickets.esperado     Qué se esperaba que pasara (opcional)
--   tb_tickets.descripcion  Qué pasó en realidad (ya existía)
--
-- Se puede correr varias veces: solo agrega lo que falta. Si no se corre, la API guarda los tres
-- apartados juntos en descripcion.
-- =====================================================================================

SET @s = (SELECT IF(COUNT(*) = 0, 'ALTER TABLE `tb_tickets` ADD COLUMN `pasos` TEXT NULL COMMENT ''Pasos para reproducir el error'' AFTER `titulo`', 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tb_tickets' AND COLUMN_NAME = 'pasos');
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

SET @s = (SELECT IF(COUNT(*) = 0, 'ALTER TABLE `tb_tickets` ADD COLUMN `esperado` TEXT NULL COMMENT ''Qué se esperaba que pasara'' AFTER `pasos`', 'DO 0') FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tb_tickets' AND COLUMN_NAME = 'esperado');
PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;
