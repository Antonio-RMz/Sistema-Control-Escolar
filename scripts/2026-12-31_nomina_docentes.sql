-- =====================================================================================
-- Nómina de docentes por quincena
-- Fecha: 2026-12-31
--
-- La nómina se calcula con las horas REALES del biométrico (separadas en BGNE y BTI según la
-- clave del grupo de cada clase, solo para mostrarlas) por la tarifa por hora del docente:
--
--   tb_docentes_tarifas            Precio por hora del docente (uno solo, vale para BGNE y BTI).
--   tb_nomina_docentes_ajustes     EXTRA (se suma) y GAST (se resta) del docente en una quincena.
--   tb_asistencias_docentes.marcajes
--                                  Horas que marcó el docente en el biométrico ese día. Es la misma
--                                  columna de scripts/2026-11-27_asistencias_docentes_marcajes.sql:
--                                  sin ella no se sabe a qué clase llegó y la nómina sale en ceros.
--
-- SEGURO DE EJECUTAR EN PRODUCCIÓN:
--   * Solo crea dos tablas nuevas y agrega una columna nullable. No borra ni modifica datos.
--   * Se puede ejecutar más de una vez.
--   * Las quincenas importadas antes de agregar "marcajes" hay que volver a importarlas.
-- =====================================================================================

CREATE TABLE IF NOT EXISTS tb_docentes_tarifas (
    id_docente   INT            NOT NULL,
    tarifa       DECIMAL(10,2)  NOT NULL DEFAULT 0.00 COMMENT 'Pago por hora del docente (BGNE y BTI)',
    updated_by   VARCHAR(100)   NULL,
    updated_at   DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id_docente)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS tb_nomina_docentes_ajustes (
    id            INT UNSIGNED   NOT NULL AUTO_INCREMENT,
    id_docente    INT            NOT NULL,
    fecha_inicio  DATE           NOT NULL,
    fecha_fin     DATE           NOT NULL,
    extra         DECIMAL(10,2)  NOT NULL DEFAULT 0.00 COMMENT 'Se suma al pago',
    gastos        DECIMAL(10,2)  NOT NULL DEFAULT 0.00 COMMENT 'Se resta del pago bruto',
    nota          VARCHAR(255)   NULL,
    updated_by    VARCHAR(100)   NULL,
    updated_at    DATETIME       NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_nomina_ajuste (id_docente, fecha_inicio, fecha_fin)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

DROP PROCEDURE IF EXISTS agregar_columna_marcajes;
DELIMITER //
CREATE PROCEDURE agregar_columna_marcajes()
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tb_asistencias_docentes' AND COLUMN_NAME = 'marcajes'
    ) THEN
        ALTER TABLE tb_asistencias_docentes ADD COLUMN marcajes VARCHAR(500) NULL DEFAULT NULL;
    END IF;
END //
DELIMITER ;

CALL agregar_columna_marcajes();

DROP PROCEDURE agregar_columna_marcajes;

-- Verificación
SHOW TABLES LIKE 'tb_docentes_tarifas';
SHOW TABLES LIKE 'tb_nomina_docentes_ajustes';
SHOW COLUMNS FROM tb_asistencias_docentes LIKE 'marcajes';
