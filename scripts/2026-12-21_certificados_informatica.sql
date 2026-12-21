-- =====================================================================================
-- Histórico de certificados de Informática (formato DGCFT) emitidos
-- Fecha: 2026-12-21
--
-- Crea tb_certificados_inf: un renglón por cada vez que se genera un certificado,
-- con los datos tal como se imprimieron. Una reimpresión del mismo alumno y curso
-- conserva el folio y agrega otro renglón.
-- No tiene llave foránea a tb_alumnos a propósito: el histórico se conserva aunque
-- se borre el alumno (guarda su nombre y matrícula).
--
-- SEGURO DE EJECUTAR EN PRODUCCIÓN:
--   * Solo crea una tabla nueva; no modifica datos existentes.
--   * Se puede ejecutar más de una vez.
--   * Mientras no se ejecute, el sistema no deja generar certificados de Informática
--     (para que ninguno quede sin registrar).
-- =====================================================================================

CREATE TABLE IF NOT EXISTS tb_certificados_inf (
    id                INT AUTO_INCREMENT PRIMARY KEY,
    folio             VARCHAR(12)  NOT NULL,
    idAlumno          INT          NOT NULL,
    curso             VARCHAR(30)  NOT NULL COMMENT 'Clave del curso (config/plantel.php del front)',
    carrera           VARCHAR(100) NOT NULL COMMENT 'Texto impreso: CARRERA DE …',
    nombreAlumno      VARCHAR(255) NOT NULL,
    matricula         VARCHAR(30)  NOT NULL,
    asignaturas       JSON         NOT NULL COMMENT '[{"nombre": …, "calificacion": …}]',
    totalAsignaturas  TINYINT UNSIGNED NOT NULL,
    promedio          TINYINT UNSIGNED NOT NULL,
    fechaInicio       DATE         NOT NULL,
    fechaFin          DATE         NOT NULL,
    fechaExpedicion   DATE         NOT NULL,
    libro             VARCHAR(8)   NULL,
    emitidoPor        VARCHAR(255) NULL,
    emitidoAt         DATETIME     NOT NULL,
    KEY idx_cert_inf_folio (folio),
    KEY idx_cert_inf_alumno (idAlumno),
    KEY idx_cert_inf_emitido (emitidoAt)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
