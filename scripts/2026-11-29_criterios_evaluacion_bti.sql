-- =====================================================================================
-- Conceptos de evaluación con porcentaje por parcial (BTI)
-- Fecha: 2026-11-29
--
-- En BTI el docente ya no captura directamente la calificación de los parciales 1, 2 y 3:
-- define los conceptos del parcial con su porcentaje (ej. Examen 70%, Tareas 20%, Actividades 10%;
-- deben sumar 100%) y captura lo que obtuvo cada alumno de cada porcentaje (Examen 60%: de 0 a 60).
-- El sistema suma lo obtenido (sobre 100), lo pasa a escala de 10 y lo guarda como el parcial
-- (85 → 8: .5 se queda abajo; 86 → 9).
--
--   tb_eval_criterios   Conceptos de un parcial de una materia en un grupo (orden, concepto, porcentaje)
--   tb_eval_puntajes    Lo que obtuvo cada alumno en cada concepto (de 0 a su porcentaje)
--
-- SEGURO DE EJECUTAR EN PRODUCCIÓN:
--   * Solo crea dos tablas nuevas; no toca datos existentes ni tb_calificaciones.
--   * Se puede ejecutar más de una vez (CREATE TABLE IF NOT EXISTS).
--   * La API funciona antes y después; antes de ejecutarlo, la captura de BTI sigue siendo directa.
-- =====================================================================================

CREATE TABLE IF NOT EXISTS tb_eval_criterios (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    id_grupo    INT          NOT NULL,
    id_materia  INT          NOT NULL,
    periodo     VARCHAR(10)  NOT NULL COMMENT 'p1, p2 o p3',
    orden       TINYINT      NOT NULL COMMENT 'Posición de la columna (0, 1, 2…)',
    concepto    VARCHAR(80)  NOT NULL,
    porcentaje  DECIMAL(5,2) NOT NULL,
    id_docente  INT          NULL COMMENT 'Docente que lo definió o modificó por última vez',
    created_at  TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at  TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_criterio (id_grupo, id_materia, periodo, orden)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS tb_eval_puntajes (
    id_criterio INT          NOT NULL,
    idAlumno    INT          NOT NULL,
    puntaje     DECIMAL(5,2) NULL COMMENT 'De 0 al porcentaje del concepto; NULL = sin capturar',
    updated_at  TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id_criterio, idAlumno),
    CONSTRAINT fk_eval_puntaje_criterio FOREIGN KEY (id_criterio) REFERENCES tb_eval_criterios (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Verificación: deben aparecer las dos tablas
SHOW TABLES LIKE 'tb_eval_%';
