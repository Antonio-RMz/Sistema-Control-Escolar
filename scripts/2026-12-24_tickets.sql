-- =====================================================================================
-- Tickets: reportes de errores del sistema (los levanta el equipo de QA, los resuelve el admin)
--
--   tb_tickets            El reporte: qué falla, en qué módulo, a quién afecta, prioridad y estatus.
--                         Estatus: ABIERTO -> EN_PROCESO -> RESUELTO (QA lo verifica) -> CERRADO, o NO_PROCEDE.
--                         Prioridad: BAJA, MEDIA, ALTA, CRITICA.
--   tb_ticket_imagenes    Capturas de pantalla. El archivo vive en el almacenamiento privado de Laravel
--                         (storage/app/private/tickets/...); aquí solo la ruta y sus datos.
--                         id_historial: la imagen se subió junto con un comentario (NULL = con el reporte).
--   tb_ticket_historial   Comentarios y cambios (creado, estatus, prioridad), con quién y cuándo.
--
-- Las fechas se guardan en hora de México (las pone la API). Se puede correr varias veces.
-- =====================================================================================

CREATE TABLE IF NOT EXISTS tb_tickets (
    id INT NOT NULL AUTO_INCREMENT,
    titulo VARCHAR(150) NOT NULL,
    pasos TEXT NULL COMMENT 'Pasos para reproducir el error',
    esperado TEXT NULL COMMENT 'Qué se esperaba que pasara',
    descripcion TEXT NOT NULL COMMENT 'Qué pasó en realidad',
    modulo VARCHAR(30) NOT NULL,
    afectado VARCHAR(150) NULL COMMENT 'Grupo, alumno o docente afectado (texto libre)',
    prioridad VARCHAR(10) NOT NULL DEFAULT 'MEDIA',
    estatus VARCHAR(15) NOT NULL DEFAULT 'ABIERTO',
    reportado_por VARCHAR(100) NOT NULL COMMENT 'Usuario del sistema',
    reportado_nombre VARCHAR(150) NULL,
    creado_en DATETIME NOT NULL,
    actualizado_en DATETIME NOT NULL,
    resuelto_en DATETIME NULL,
    cerrado_en DATETIME NULL,
    PRIMARY KEY (id),
    KEY idx_tickets_estatus (estatus),
    KEY idx_tickets_modulo (modulo)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS tb_ticket_historial (
    id INT NOT NULL AUTO_INCREMENT,
    id_ticket INT NOT NULL,
    tipo VARCHAR(15) NOT NULL COMMENT 'CREADO, COMENTARIO, ESTATUS, PRIORIDAD',
    texto TEXT NULL,
    valor_anterior VARCHAR(15) NULL,
    valor_nuevo VARCHAR(15) NULL,
    usuario VARCHAR(100) NOT NULL,
    usuario_nombre VARCHAR(150) NULL,
    creado_en DATETIME NOT NULL,
    PRIMARY KEY (id),
    KEY idx_ticket_historial_ticket (id_ticket),
    CONSTRAINT fk_ticket_historial_ticket FOREIGN KEY (id_ticket) REFERENCES tb_tickets (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS tb_ticket_imagenes (
    id INT NOT NULL AUTO_INCREMENT,
    id_ticket INT NOT NULL,
    id_historial INT NULL,
    ruta VARCHAR(255) NOT NULL,
    nombre_original VARCHAR(200) NULL,
    mime VARCHAR(50) NULL,
    tamano INT NULL,
    subido_por VARCHAR(100) NOT NULL,
    creado_en DATETIME NOT NULL,
    PRIMARY KEY (id),
    KEY idx_ticket_imagenes_ticket (id_ticket),
    CONSTRAINT fk_ticket_imagenes_ticket FOREIGN KEY (id_ticket) REFERENCES tb_tickets (id) ON DELETE CASCADE,
    CONSTRAINT fk_ticket_imagenes_historial FOREIGN KEY (id_historial) REFERENCES tb_ticket_historial (id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
