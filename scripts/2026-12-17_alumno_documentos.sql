-- =====================================================================================
-- Documentos entregados por el alumno (original y copias)
-- Fecha: 2026-12-17
--
-- Crea tb_alumno_documentos: un renglón por alumno y tipo de documento entregado.
-- Los tipos válidos están en app/services/documentos_alumno_service.py.
-- En FOTOGRAFIAS no hay original: "copias" es la cantidad de fotos.
--
-- SEGURO DE EJECUTAR EN PRODUCCIÓN:
--   * Solo crea una tabla nueva; no modifica datos existentes.
--   * Se puede ejecutar más de una vez.
--   * La API funciona antes y después; antes de ejecutarlo no se pueden capturar documentos.
-- =====================================================================================

CREATE TABLE IF NOT EXISTS tb_alumno_documentos (
    idAlumno  INT NOT NULL,
    tipo      VARCHAR(40) NOT NULL,
    original  TINYINT(1) NOT NULL DEFAULT 0 COMMENT '1 = entregó el original',
    copias    TINYINT UNSIGNED NOT NULL DEFAULT 0 COMMENT 'Número de copias (o de fotos)',
    updateBy  VARCHAR(255) NULL,
    updateAt  DATETIME NULL,
    PRIMARY KEY (idAlumno, tipo),
    CONSTRAINT fk_alumno_documentos_alumno FOREIGN KEY (idAlumno)
        REFERENCES tb_alumnos (idAlumno) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
