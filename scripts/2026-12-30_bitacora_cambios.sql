-- Bitácora de cambios: cada petición que modifica datos (POST/PUT/PATCH/DELETE) con éxito.
-- La llena app/utils/bitacora.py (after_request); se consulta en GET /bitacora.
CREATE TABLE IF NOT EXISTS tb_bitacora (
    id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    fecha       DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
    usuario     VARCHAR(100)    NOT NULL DEFAULT 'desconocido',
    nombre      VARCHAR(150)    NULL,
    rol         VARCHAR(40)     NULL,
    modulo      VARCHAR(60)     NOT NULL,
    accion      VARCHAR(150)    NOT NULL,
    metodo      VARCHAR(10)     NOT NULL,
    ruta        VARCHAR(255)    NOT NULL,
    entidad     VARCHAR(80)     NULL,
    estado      SMALLINT        NOT NULL,
    ip          VARCHAR(45)     NULL,
    detalle     MEDIUMTEXT      NULL COMMENT 'JSON: datos enviados, sin contraseñas ni archivos',
    cambios     MEDIUMTEXT      NULL COMMENT 'JSON: [{alumno, materia, campo, antes, despues}] en calificaciones',
    PRIMARY KEY (id),
    KEY idx_bitacora_fecha (fecha),
    KEY idx_bitacora_usuario (usuario, fecha),
    KEY idx_bitacora_modulo (modulo, fecha)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
