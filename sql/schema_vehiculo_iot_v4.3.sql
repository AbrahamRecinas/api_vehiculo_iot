-- ============================================================================
-- DDL de referencia - Fase 4.3 (14 tablas y 29 procedimientos almacenados)
-- Generado por introspeccion de solo lectura sobre vehiculo_iot_test
-- Sin credenciales, sin DEFINER y sin datos privados.
-- ============================================================================

SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 0;

-- ----------------------------------------------------------------------------
-- TABLAS (14)
-- ----------------------------------------------------------------------------

-- Tabla: auditoria
CREATE TABLE `auditoria` (
  `id_auditoria` bigint NOT NULL AUTO_INCREMENT,
  `fecha_hora` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `id_actor` int DEFAULT NULL,
  `rol_actor` enum('ADMIN','USUARIO','INVITADO','SISTEMA') NOT NULL,
  `accion` varchar(80) NOT NULL,
  `recurso_tipo` varchar(50) NOT NULL,
  `recurso_id` varchar(64) DEFAULT NULL,
  `resultado` enum('EXITO','DENEGADO','ERROR') NOT NULL,
  `detalle_json` json DEFAULT NULL,
  PRIMARY KEY (`id_auditoria`),
  KEY `idx_auditoria_fecha` (`fecha_hora` DESC),
  KEY `idx_auditoria_actor_fecha` (`id_actor`,`fecha_hora` DESC),
  KEY `idx_auditoria_recurso` (`recurso_tipo`,`recurso_id`),
  KEY `idx_auditoria_accion` (`accion`),
  CONSTRAINT `fk_auditoria_actor` FOREIGN KEY (`id_actor`) REFERENCES `usuarios` (`id_usuario`) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Tabla: autorizaciones_soporte
CREATE TABLE `autorizaciones_soporte` (
  `id_autorizacion` bigint NOT NULL AUTO_INCREMENT,
  `id_vehiculo` int NOT NULL,
  `id_propietario` int NOT NULL,
  `id_admin_autorizado` int DEFAULT NULL,
  `motivo` varchar(255) NOT NULL,
  `estado` enum('ACTIVA','REVOCADA','EXPIRADA','FINALIZADA') NOT NULL DEFAULT 'ACTIVA',
  `fecha_inicio` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `fecha_expiracion` timestamp NOT NULL,
  `fecha_revocacion` timestamp NULL DEFAULT NULL,
  `revocado_por` int DEFAULT NULL,
  PRIMARY KEY (`id_autorizacion`),
  KEY `idx_soporte_vehiculo_estado` (`id_vehiculo`,`estado`,`fecha_expiracion`),
  KEY `idx_soporte_propietario` (`id_propietario`),
  KEY `idx_soporte_admin` (`id_admin_autorizado`),
  KEY `idx_soporte_revocado_por` (`revocado_por`),
  CONSTRAINT `fk_soporte_admin` FOREIGN KEY (`id_admin_autorizado`) REFERENCES `usuarios` (`id_usuario`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_soporte_propietario` FOREIGN KEY (`id_propietario`) REFERENCES `usuarios` (`id_usuario`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_soporte_revocado_por` FOREIGN KEY (`revocado_por`) REFERENCES `usuarios` (`id_usuario`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_soporte_vehiculo` FOREIGN KEY (`id_vehiculo`) REFERENCES `vehiculos` (`id_vehiculo`) ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `chk_soporte_fechas` CHECK ((`fecha_expiracion` > `fecha_inicio`))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Tabla: comandos
CREATE TABLE `comandos` (
  `id_comando` int NOT NULL AUTO_INCREMENT,
  `id_vehiculo` int NOT NULL,
  `nombre` varchar(60) NOT NULL,
  `codigo` int NOT NULL,
  `descripcion` varchar(255) DEFAULT NULL,
  `activo` tinyint(1) NOT NULL DEFAULT '1',
  `codigo_fisico` int NOT NULL,
  `duracion_ms` int unsigned DEFAULT NULL,
  `permitido_invitado` tinyint(1) NOT NULL DEFAULT '0',
  PRIMARY KEY (`id_comando`),
  UNIQUE KEY `uq_comando_codigo` (`id_vehiculo`,`codigo`),
  UNIQUE KEY `uq_comando_nombre` (`id_vehiculo`,`nombre`),
  KEY `idx_comando_vehiculo_fisico` (`id_vehiculo`,`codigo_fisico`),
  KEY `idx_comando_invitado` (`id_vehiculo`,`permitido_invitado`,`activo`),
  CONSTRAINT `fk_comando_vehiculo` FOREIGN KEY (`id_vehiculo`) REFERENCES `vehiculos` (`id_vehiculo`) ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `chk_comando_codigo_fisico` CHECK ((`codigo_fisico` > 0)),
  CONSTRAINT `chk_comando_duracion_ms` CHECK (((`duracion_ms` is null) or (`duracion_ms` <= 10000)))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Tabla: demo_movimientos
CREATE TABLE `demo_movimientos` (
  `id_demo_movimiento` int NOT NULL AUTO_INCREMENT,
  `id_demo` int NOT NULL,
  `id_comando` int NOT NULL,
  `orden` int NOT NULL,
  `duracion_ms` int unsigned NOT NULL,
  `pausa_ms` int unsigned NOT NULL DEFAULT '0',
  PRIMARY KEY (`id_demo_movimiento`),
  UNIQUE KEY `uq_demo_orden` (`id_demo`,`orden`),
  KEY `fk_mov_comando` (`id_comando`),
  CONSTRAINT `fk_mov_comando` FOREIGN KEY (`id_comando`) REFERENCES `comandos` (`id_comando`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_mov_demo` FOREIGN KEY (`id_demo`) REFERENCES `demos` (`id_demo`) ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `chk_demo_mov_duracion_ms` CHECK (((`duracion_ms` > 0) and (`duracion_ms` <= 10000))),
  CONSTRAINT `chk_demo_mov_orden` CHECK ((`orden` > 0)),
  CONSTRAINT `chk_demo_mov_pausa_ms` CHECK ((`pausa_ms` <= 10000))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Tabla: demos
CREATE TABLE `demos` (
  `id_demo` int NOT NULL AUTO_INCREMENT,
  `id_vehiculo` int NOT NULL,
  `nombre` varchar(80) NOT NULL,
  `descripcion` varchar(255) DEFAULT NULL,
  `activo` tinyint(1) NOT NULL DEFAULT '1',
  `tipo` enum('FABRICA','PRIVADA') NOT NULL DEFAULT 'FABRICA',
  `id_propietario` int DEFAULT NULL,
  `id_modelo` int DEFAULT NULL,
  PRIMARY KEY (`id_demo`),
  KEY `fk_demo_vehiculo` (`id_vehiculo`),
  KEY `idx_demo_tipo_modelo` (`tipo`,`id_modelo`),
  KEY `idx_demo_propietario` (`id_propietario`),
  KEY `fk_demo_modelo` (`id_modelo`),
  CONSTRAINT `fk_demo_modelo` FOREIGN KEY (`id_modelo`) REFERENCES `modelos` (`id_modelo`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_demo_propietario` FOREIGN KEY (`id_propietario`) REFERENCES `usuarios` (`id_usuario`) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT `fk_demo_vehiculo` FOREIGN KEY (`id_vehiculo`) REFERENCES `vehiculos` (`id_vehiculo`) ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `chk_demo_tipo_propietario` CHECK ((((`tipo` = _utf8mb4'FABRICA') and (`id_propietario` is null)) or ((`tipo` = _utf8mb4'PRIVADA') and (`id_propietario` is not null))))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Tabla: estado_vehiculo
CREATE TABLE `estado_vehiculo` (
  `id_estado` int NOT NULL AUTO_INCREMENT,
  `id_vehiculo` int NOT NULL,
  `id_comando` int DEFAULT NULL,
  `fecha_actualizacion` timestamp NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  `conectado` tinyint(1) NOT NULL DEFAULT '0',
  PRIMARY KEY (`id_estado`),
  UNIQUE KEY `id_vehiculo` (`id_vehiculo`),
  KEY `fk_estado_comando` (`id_comando`),
  CONSTRAINT `fk_estado_comando` FOREIGN KEY (`id_comando`) REFERENCES `comandos` (`id_comando`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_estado_vehiculo` FOREIGN KEY (`id_vehiculo`) REFERENCES `vehiculos` (`id_vehiculo`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Tabla: historial_comandos
CREATE TABLE `historial_comandos` (
  `id_historial` bigint NOT NULL AUTO_INCREMENT,
  `id_vehiculo` int NOT NULL,
  `id_comando` int DEFAULT NULL,
  `fecha_hora` timestamp NULL DEFAULT CURRENT_TIMESTAMP,
  `origen` varchar(30) NOT NULL DEFAULT 'MANUAL',
  PRIMARY KEY (`id_historial`),
  KEY `fk_historial_vehiculo` (`id_vehiculo`),
  KEY `fk_historial_comando` (`id_comando`),
  KEY `idx_historial_vehiculo_fecha_id` (`id_vehiculo`,`fecha_hora` DESC,`id_historial` DESC),
  CONSTRAINT `fk_historial_comando` FOREIGN KEY (`id_comando`) REFERENCES `comandos` (`id_comando`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_historial_vehiculo` FOREIGN KEY (`id_vehiculo`) REFERENCES `vehiculos` (`id_vehiculo`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Tabla: modelo_capacidades
CREATE TABLE `modelo_capacidades` (
  `id_capacidad` int NOT NULL AUTO_INCREMENT,
  `id_modelo` int NOT NULL,
  `codigo_fisico` int NOT NULL,
  `nombre_base` varchar(60) NOT NULL,
  `descripcion` varchar(255) DEFAULT NULL,
  `permite_temporizado` tinyint(1) NOT NULL DEFAULT '1',
  `permitido_invitado_default` tinyint(1) NOT NULL DEFAULT '0',
  `activo` tinyint(1) NOT NULL DEFAULT '1',
  PRIMARY KEY (`id_capacidad`),
  UNIQUE KEY `uq_modelo_codigo_fisico` (`id_modelo`,`codigo_fisico`),
  KEY `idx_capacidad_modelo_activo` (`id_modelo`,`activo`),
  CONSTRAINT `fk_capacidad_modelo` FOREIGN KEY (`id_modelo`) REFERENCES `modelos` (`id_modelo`) ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT `chk_capacidad_codigo_fisico` CHECK ((`codigo_fisico` > 0))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Tabla: modelos
CREATE TABLE `modelos` (
  `id_modelo` int NOT NULL AUTO_INCREMENT,
  `codigo_modelo` varchar(40) NOT NULL,
  `nombre_comercial` varchar(100) NOT NULL,
  `descripcion` varchar(255) DEFAULT NULL,
  `url_imagen` varchar(512) DEFAULT NULL,
  `capacidades_json` json DEFAULT NULL,
  `activo` tinyint(1) NOT NULL DEFAULT '1',
  `fecha_creacion` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `fecha_actualizacion` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id_modelo`),
  UNIQUE KEY `uq_modelo_codigo` (`codigo_modelo`),
  UNIQUE KEY `uq_modelo_nombre` (`nombre_comercial`),
  KEY `idx_modelo_activo` (`activo`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Tabla: sesiones_invitado
CREATE TABLE `sesiones_invitado` (
  `id_sesion` bigint NOT NULL AUTO_INCREMENT,
  `id_vehiculo` int NOT NULL,
  `identificador_invitado` varchar(64) NOT NULL,
  `id_usuario_invitado` int DEFAULT NULL,
  `fecha_inicio` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `fecha_expiracion` timestamp NOT NULL,
  `fecha_cierre` timestamp NULL DEFAULT NULL,
  `duracion_limite_seg` int unsigned NOT NULL DEFAULT '300',
  `estado` enum('ACTIVA','EXPIRADA','FINALIZADA','CANCELADA') NOT NULL DEFAULT 'ACTIVA',
  `vehiculo_activo_lock` int GENERATED ALWAYS AS (if((`estado` = _utf8mb4'ACTIVA'),`id_vehiculo`,NULL)) STORED,
  PRIMARY KEY (`id_sesion`),
  UNIQUE KEY `uq_sesion_activa_por_vehiculo` (`vehiculo_activo_lock`),
  KEY `idx_sesion_vehiculo_estado` (`id_vehiculo`,`estado`),
  KEY `idx_sesion_expiracion` (`estado`,`fecha_expiracion`),
  KEY `idx_sesion_identificador` (`identificador_invitado`),
  KEY `idx_sesion_usuario_inv` (`id_usuario_invitado`),
  CONSTRAINT `fk_sesion_usuario_inv` FOREIGN KEY (`id_usuario_invitado`) REFERENCES `usuarios` (`id_usuario`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_sesion_vehiculo` FOREIGN KEY (`id_vehiculo`) REFERENCES `vehiculos` (`id_vehiculo`) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT `chk_sesion_duracion_limite` CHECK ((`duracion_limite_seg` between 30 and 3600)),
  CONSTRAINT `chk_sesion_fechas` CHECK ((`fecha_expiracion` > `fecha_inicio`))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Tabla: tokens_revocados
CREATE TABLE `tokens_revocados` (
  `id_revocacion` bigint NOT NULL AUTO_INCREMENT,
  `jti` char(36) NOT NULL,
  `id_usuario` int NOT NULL,
  `tipo_token` enum('ACCESS','REFRESH') NOT NULL DEFAULT 'REFRESH',
  `motivo` varchar(100) DEFAULT NULL,
  `fecha_revocacion` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `fecha_expiracion` timestamp NOT NULL,
  PRIMARY KEY (`id_revocacion`),
  UNIQUE KEY `uq_token_jti` (`jti`),
  KEY `idx_token_usuario` (`id_usuario`),
  KEY `idx_token_expiracion` (`fecha_expiracion`),
  CONSTRAINT `fk_token_usuario` FOREIGN KEY (`id_usuario`) REFERENCES `usuarios` (`id_usuario`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Tabla: usuarios
CREATE TABLE `usuarios` (
  `id_usuario` int NOT NULL AUTO_INCREMENT,
  `nombre` varchar(100) NOT NULL,
  `correo` varchar(150) NOT NULL,
  `password_hash` varchar(255) NOT NULL,
  `rol` enum('ADMIN','USUARIO','INVITADO') NOT NULL DEFAULT 'USUARIO',
  `activo` tinyint(1) NOT NULL DEFAULT '1',
  `token_version` int unsigned NOT NULL DEFAULT '1',
  `fecha_registro` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `fecha_actualizacion` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id_usuario`),
  UNIQUE KEY `uq_usuario_correo` (`correo`),
  KEY `idx_usuario_rol_activo` (`rol`,`activo`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Tabla: vehiculo_propietarios_historial
CREATE TABLE `vehiculo_propietarios_historial` (
  `id_asignacion` bigint NOT NULL AUTO_INCREMENT,
  `id_vehiculo` int NOT NULL,
  `id_usuario_anterior` int DEFAULT NULL,
  `id_usuario_nuevo` int DEFAULT NULL,
  `asignado_por` int DEFAULT NULL,
  `motivo` varchar(255) DEFAULT NULL,
  `fecha_asignacion` timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id_asignacion`),
  KEY `idx_vph_vehiculo_fecha` (`id_vehiculo`,`fecha_asignacion` DESC),
  KEY `idx_vph_usuario_nuevo` (`id_usuario_nuevo`),
  KEY `idx_vph_usuario_anterior` (`id_usuario_anterior`),
  KEY `idx_vph_asignado_por` (`asignado_por`),
  CONSTRAINT `fk_vph_asignado_por` FOREIGN KEY (`asignado_por`) REFERENCES `usuarios` (`id_usuario`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_vph_usuario_anterior` FOREIGN KEY (`id_usuario_anterior`) REFERENCES `usuarios` (`id_usuario`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_vph_usuario_nuevo` FOREIGN KEY (`id_usuario_nuevo`) REFERENCES `usuarios` (`id_usuario`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `fk_vph_vehiculo` FOREIGN KEY (`id_vehiculo`) REFERENCES `vehiculos` (`id_vehiculo`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Tabla: vehiculos
CREATE TABLE `vehiculos` (
  `id_vehiculo` int NOT NULL AUTO_INCREMENT,
  `nombre` varchar(80) NOT NULL,
  `modelo` varchar(80) DEFAULT NULL,
  `descripcion` varchar(255) DEFAULT NULL,
  `microcontrolador` varchar(50) DEFAULT NULL,
  `fecha_registro` timestamp NULL DEFAULT CURRENT_TIMESTAMP,
  `activo` tinyint(1) NOT NULL DEFAULT '1',
  `id_modelo` int DEFAULT NULL,
  `numero_serie` varchar(64) DEFAULT NULL,
  `id_propietario` int DEFAULT NULL,
  `estado_comercial` enum('DISPONIBLE','VENDIDO','EXHIBICION','INACTIVO') NOT NULL DEFAULT 'DISPONIBLE',
  `fecha_baja` timestamp NULL DEFAULT NULL,
  PRIMARY KEY (`id_vehiculo`),
  UNIQUE KEY `uq_vehiculo_numero_serie` (`numero_serie`),
  KEY `idx_vehiculo_modelo` (`id_modelo`),
  KEY `idx_vehiculo_propietario` (`id_propietario`),
  KEY `idx_vehiculo_estado_comercial` (`estado_comercial`),
  CONSTRAINT `fk_vehiculo_modelo` FOREIGN KEY (`id_modelo`) REFERENCES `modelos` (`id_modelo`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_vehiculo_propietario` FOREIGN KEY (`id_propietario`) REFERENCES `usuarios` (`id_usuario`) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

SET FOREIGN_KEY_CHECKS = 1;

-- ----------------------------------------------------------------------------
-- PROCEDIMIENTOS ALMACENADOS (29)
-- ----------------------------------------------------------------------------

DELIMITER 

-- SP: sp_actualizar_comando
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_actualizar_comando`(
    IN p_id_comando INT,
    IN p_nombre VARCHAR(60),
    IN p_codigo INT,
    IN p_descripcion VARCHAR(255),
    IN p_activo BOOLEAN
)
BEGIN
    UPDATE `comandos`
       SET `nombre` = p_nombre, `codigo` = p_codigo,
           `descripcion` = p_descripcion, `activo` = p_activo
     WHERE `id_comando` = p_id_comando;
END

-- SP: sp_actualizar_comando_v2
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_actualizar_comando_v2`(
    IN p_id_comando INT,
    IN p_nombre VARCHAR(60),
    IN p_codigo INT,
    IN p_descripcion VARCHAR(255),
    IN p_activo BOOLEAN,
    IN p_codigo_fisico INT,
    IN p_duracion_ms INT UNSIGNED,
    IN p_permitido_invitado TINYINT(1)
)
BEGIN
    DECLARE v_id_modelo INT DEFAULT NULL;
    DECLARE v_permite_temp TINYINT(1) DEFAULT 1;
    DECLARE v_existe_cap INT DEFAULT 0;

    SELECT v.`id_modelo` INTO v_id_modelo
      FROM `comandos` c
      JOIN `vehiculos` v ON v.`id_vehiculo` = c.`id_vehiculo`
     WHERE c.`id_comando` = p_id_comando;

    IF v_id_modelo IS NOT NULL THEN
        SELECT COUNT(*), COALESCE(MAX(`permite_temporizado`), 0)
          INTO v_existe_cap, v_permite_temp
          FROM `modelo_capacidades`
         WHERE `id_modelo` = v_id_modelo AND `codigo_fisico` = p_codigo_fisico AND `activo` = 1;

        IF v_existe_cap = 0 THEN
            SIGNAL SQLSTATE '45000'
              SET MESSAGE_TEXT = 'codigo_fisico incompatible con las capacidades del modelo de la unidad.';
        END IF;

        IF p_duracion_ms IS NOT NULL AND p_duracion_ms > 0 AND v_permite_temp = 0 THEN
            SIGNAL SQLSTATE '45000'
              SET MESSAGE_TEXT = 'Esta capacidad física no admite ejecución temporizada (duracion_ms).';
        END IF;
    END IF;

    UPDATE `comandos`
       SET `nombre` = p_nombre, `codigo` = p_codigo, `descripcion` = p_descripcion,
           `activo` = p_activo, `codigo_fisico` = p_codigo_fisico,
           `duracion_ms` = IF(p_duracion_ms = 0, NULL, p_duracion_ms),
           `permitido_invitado` = COALESCE(p_permitido_invitado, 0)
     WHERE `id_comando` = p_id_comando;
END

-- SP: sp_actualizar_demo
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_actualizar_demo`(
    IN p_id_demo INT,
    IN p_nombre VARCHAR(80),
    IN p_descripcion VARCHAR(255),
    IN p_activo BOOLEAN
)
BEGIN
    UPDATE `demos`
       SET `nombre` = p_nombre, `descripcion` = p_descripcion, `activo` = p_activo
     WHERE `id_demo` = p_id_demo;
END

-- SP: sp_actualizar_estado
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_actualizar_estado`(
    IN p_id_vehiculo INT,
    IN p_id_comando INT,
    IN p_conectado BOOLEAN
)
BEGIN
    INSERT INTO `estado_vehiculo`(`id_vehiculo`, `id_comando`, `conectado`)
    VALUES(p_id_vehiculo, p_id_comando, p_conectado)
    ON DUPLICATE KEY UPDATE
      `id_comando` = VALUES(`id_comando`),
      `conectado` = VALUES(`conectado`),
      `fecha_actualizacion` = CURRENT_TIMESTAMP;
END

-- SP: sp_actualizar_movimiento_demo
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_actualizar_movimiento_demo`(
    IN p_id_demo_movimiento INT,
    IN p_id_comando INT,
    IN p_orden INT,
    IN p_duracion_ms INT,
    IN p_pausa_ms INT
)
BEGIN
    UPDATE `demo_movimientos`
       SET `id_comando` = p_id_comando, `orden` = p_orden,
           `duracion_ms` = p_duracion_ms, `pausa_ms` = p_pausa_ms
     WHERE `id_demo_movimiento` = p_id_demo_movimiento;
END

-- SP: sp_actualizar_vehiculo
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_actualizar_vehiculo`(
    IN p_id_vehiculo INT,
    IN p_nombre VARCHAR(80),
    IN p_modelo VARCHAR(80),
    IN p_descripcion VARCHAR(255),
    IN p_microcontrolador VARCHAR(50),
    IN p_activo BOOLEAN
)
BEGIN
    UPDATE `vehiculos`
       SET `nombre` = p_nombre, `modelo` = p_modelo, `descripcion` = p_descripcion,
           `microcontrolador` = p_microcontrolador, `activo` = p_activo
     WHERE `id_vehiculo` = p_id_vehiculo;
END

-- SP: sp_agregar_movimiento_demo
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_agregar_movimiento_demo`(
    IN p_id_demo INT,
    IN p_id_comando INT,
    IN p_orden INT,
    IN p_duracion_ms INT,
    IN p_pausa_ms INT
)
BEGIN
    INSERT INTO `demo_movimientos`(`id_demo`, `id_comando`, `orden`, `duracion_ms`, `pausa_ms`)
    VALUES(p_id_demo, p_id_comando, p_orden, p_duracion_ms, p_pausa_ms);
END

-- SP: sp_asignar_propietario_vehiculo
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_asignar_propietario_vehiculo`(
    IN p_id_vehiculo INT,
    IN p_id_nuevo_propietario INT,
    IN p_nuevo_estado_comercial VARCHAR(20),
    IN p_asignado_por INT,
    IN p_motivo VARCHAR(255)
)
BEGIN
    DECLARE v_propietario_anterior INT DEFAULT NULL;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    START TRANSACTION;

    SELECT `id_propietario` INTO v_propietario_anterior
      FROM `vehiculos` WHERE `id_vehiculo` = p_id_vehiculo FOR UPDATE;

    UPDATE `vehiculos`
       SET `id_propietario` = p_id_nuevo_propietario,
           `estado_comercial` = COALESCE(p_nuevo_estado_comercial,
                                         IF(p_id_nuevo_propietario IS NOT NULL, 'VENDIDO', 'DISPONIBLE'))
     WHERE `id_vehiculo` = p_id_vehiculo;

    INSERT INTO `vehiculo_propietarios_historial`
      (`id_vehiculo`, `id_usuario_anterior`, `id_usuario_nuevo`, `asignado_por`, `motivo`)
    VALUES
      (p_id_vehiculo, v_propietario_anterior, p_id_nuevo_propietario, p_asignado_por, p_motivo);

    UPDATE `autorizaciones_soporte`
       SET `estado` = 'REVOCADA',
           `fecha_revocacion` = CURRENT_TIMESTAMP,
           `revocado_por` = p_asignado_por
     WHERE `id_vehiculo` = p_id_vehiculo AND `estado` = 'ACTIVA';

    INSERT INTO `auditoria`
      (`id_actor`, `rol_actor`, `accion`, `recurso_tipo`, `recurso_id`, `resultado`, `detalle_json`)
    VALUES
      (p_asignado_por, 'ADMIN', 'ASIGNAR_PROPIETARIO', 'VEHICULO', CAST(p_id_vehiculo AS CHAR), 'EXITO',
       JSON_OBJECT('id_usuario_anterior', v_propietario_anterior, 'id_usuario_nuevo', p_id_nuevo_propietario, 'motivo', p_motivo));

    COMMIT;
END

-- SP: sp_cerrar_sesion_invitado
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_cerrar_sesion_invitado`(
    IN p_id_sesion BIGINT,
    IN p_estado_final VARCHAR(20)
)
BEGIN
    IF p_estado_final NOT IN ('FINALIZADA', 'CANCELADA', 'EXPIRADA') THEN
        SIGNAL SQLSTATE '45000'
          SET MESSAGE_TEXT = 'Estado de cierre inválido. Use FINALIZADA, CANCELADA o EXPIRADA.';
    END IF;

    UPDATE `sesiones_invitado`
       SET `estado` = p_estado_final, `fecha_cierre` = CURRENT_TIMESTAMP
     WHERE `id_sesion` = p_id_sesion AND `estado` = 'ACTIVA';

    SELECT ROW_COUNT() AS `filas_actualizadas`;
END

-- SP: sp_crear_comando
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_crear_comando`(
    IN p_id_vehiculo INT,
    IN p_nombre VARCHAR(60),
    IN p_codigo INT,
    IN p_descripcion VARCHAR(255)
)
BEGIN
    INSERT INTO `comandos`
      (`id_vehiculo`, `nombre`, `codigo`, `descripcion`, `codigo_fisico`, `duracion_ms`, `permitido_invitado`)
    VALUES
      (p_id_vehiculo, p_nombre, p_codigo, p_descripcion, p_codigo, NULL, 0);
    SELECT LAST_INSERT_ID() AS `id_comando`;
END

-- SP: sp_crear_comando_v2
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_crear_comando_v2`(
    IN p_id_vehiculo INT,
    IN p_nombre VARCHAR(60),
    IN p_codigo INT,
    IN p_descripcion VARCHAR(255),
    IN p_codigo_fisico INT,
    IN p_duracion_ms INT UNSIGNED,
    IN p_permitido_invitado TINYINT(1)
)
BEGIN
    DECLARE v_id_modelo INT DEFAULT NULL;
    DECLARE v_permite_temp TINYINT(1) DEFAULT 1;
    DECLARE v_existe_cap INT DEFAULT 0;

    SELECT `id_modelo` INTO v_id_modelo FROM `vehiculos` WHERE `id_vehiculo` = p_id_vehiculo;

    IF v_id_modelo IS NOT NULL THEN
        SELECT COUNT(*), COALESCE(MAX(`permite_temporizado`), 0)
          INTO v_existe_cap, v_permite_temp
          FROM `modelo_capacidades`
         WHERE `id_modelo` = v_id_modelo AND `codigo_fisico` = p_codigo_fisico AND `activo` = 1;

        IF v_existe_cap = 0 THEN
            SIGNAL SQLSTATE '45000'
              SET MESSAGE_TEXT = 'codigo_fisico incompatible con las capacidades del modelo de la unidad.';
        END IF;

        IF p_duracion_ms IS NOT NULL AND p_duracion_ms > 0 AND v_permite_temp = 0 THEN
            SIGNAL SQLSTATE '45000'
              SET MESSAGE_TEXT = 'Esta capacidad física no admite ejecución temporizada (duracion_ms).';
        END IF;
    END IF;

    INSERT INTO `comandos`
      (`id_vehiculo`, `nombre`, `codigo`, `descripcion`, `codigo_fisico`, `duracion_ms`, `permitido_invitado`)
    VALUES
      (p_id_vehiculo, p_nombre, p_codigo, p_descripcion, p_codigo_fisico,
       IF(p_duracion_ms = 0, NULL, p_duracion_ms), COALESCE(p_permitido_invitado, 0));

    SELECT LAST_INSERT_ID() AS `id_comando`;
END

-- SP: sp_crear_demo
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_crear_demo`(
    IN p_id_vehiculo INT,
    IN p_nombre VARCHAR(80),
    IN p_descripcion VARCHAR(255)
)
BEGIN
    INSERT INTO `demos`(`id_vehiculo`, `nombre`, `descripcion`)
    VALUES(p_id_vehiculo, p_nombre, p_descripcion);
    SELECT LAST_INSERT_ID() AS `id_demo`;
END

-- SP: sp_crear_vehiculo
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_crear_vehiculo`(
    IN p_nombre VARCHAR(80),
    IN p_modelo VARCHAR(80),
    IN p_descripcion VARCHAR(255),
    IN p_microcontrolador VARCHAR(50)
)
BEGIN
    INSERT INTO `vehiculos`(`nombre`, `modelo`, `descripcion`, `microcontrolador`)
    VALUES(p_nombre, p_modelo, p_descripcion, p_microcontrolador);
    SELECT LAST_INSERT_ID() AS `id_vehiculo`;
END

-- SP: sp_eliminar_comando
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_eliminar_comando`(IN p_id_comando INT)
BEGIN
    DELETE FROM `comandos` WHERE `id_comando` = p_id_comando;
END

-- SP: sp_eliminar_demo
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_eliminar_demo`(IN p_id_demo INT)
BEGIN
    DELETE FROM `demos` WHERE `id_demo` = p_id_demo;
END

-- SP: sp_eliminar_movimiento_demo
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_eliminar_movimiento_demo`(IN p_id_demo_movimiento INT)
BEGIN
    DELETE FROM `demo_movimientos` WHERE `id_demo_movimiento` = p_id_demo_movimiento;
END

-- SP: sp_eliminar_vehiculo
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_eliminar_vehiculo`(IN p_id_vehiculo INT)
BEGIN
    DECLARE v_tiene_historial INT DEFAULT 0;
    DECLARE v_tiene_asignaciones INT DEFAULT 0;
    DECLARE v_tiene_sesiones INT DEFAULT 0;
    DECLARE v_tiene_soporte INT DEFAULT 0;

    SELECT EXISTS(SELECT 1 FROM `historial_comandos` WHERE `id_vehiculo` = p_id_vehiculo LIMIT 1)
      INTO v_tiene_historial;
    SELECT EXISTS(SELECT 1 FROM `vehiculo_propietarios_historial` WHERE `id_vehiculo` = p_id_vehiculo LIMIT 1)
      INTO v_tiene_asignaciones;
    SELECT EXISTS(SELECT 1 FROM `sesiones_invitado` WHERE `id_vehiculo` = p_id_vehiculo LIMIT 1)
      INTO v_tiene_sesiones;
    SELECT EXISTS(SELECT 1 FROM `autorizaciones_soporte` WHERE `id_vehiculo` = p_id_vehiculo LIMIT 1)
      INTO v_tiene_soporte;

    IF v_tiene_historial = 1 OR v_tiene_asignaciones = 1 OR v_tiene_sesiones = 1 OR v_tiene_soporte = 1 THEN
        UPDATE `vehiculos`
           SET `activo` = 0,
               `estado_comercial` = 'INACTIVO',
               `fecha_baja` = COALESCE(`fecha_baja`, CURRENT_TIMESTAMP)
         WHERE `id_vehiculo` = p_id_vehiculo;

        SELECT 'BAJA_LOGICA' AS `modo_baja`,
               'La unidad conserva historial y no puede eliminarse físicamente.' AS `mensaje`;
    ELSE
        DELETE FROM `vehiculos` WHERE `id_vehiculo` = p_id_vehiculo;
        SELECT 'ELIMINACION_FISICA' AS `modo_baja`,
               'Unidad sin historial eliminada.' AS `mensaje`;
    END IF;
END

-- SP: sp_iniciar_sesion_invitado
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_iniciar_sesion_invitado`(
    IN p_id_vehiculo INT,
    IN p_identificador_invitado VARCHAR(64),
    IN p_id_usuario_invitado INT,
    IN p_duracion_seg INT UNSIGNED
)
BEGIN
    DECLARE v_estado_comercial VARCHAR(20);
    DECLARE v_activo TINYINT(1);

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    START TRANSACTION;

    SELECT `estado_comercial`, `activo` INTO v_estado_comercial, v_activo
      FROM `vehiculos` WHERE `id_vehiculo` = p_id_vehiculo FOR UPDATE;

    IF v_activo <> 1 OR v_estado_comercial <> 'EXHIBICION' THEN
        SIGNAL SQLSTATE '45000'
          SET MESSAGE_TEXT = 'La unidad no está activa en modo EXHIBICION para pruebas de invitado.';
    END IF;

    UPDATE `sesiones_invitado`
       SET `estado` = 'EXPIRADA', `fecha_cierre` = `fecha_expiracion`
     WHERE `id_vehiculo` = p_id_vehiculo AND `estado` = 'ACTIVA' AND `fecha_expiracion` <= CURRENT_TIMESTAMP;

    INSERT INTO `sesiones_invitado`
      (`id_vehiculo`, `identificador_invitado`, `id_usuario_invitado`,
       `fecha_inicio`, `fecha_expiracion`, `duracion_limite_seg`, `estado`)
    VALUES
      (p_id_vehiculo, p_identificador_invitado, p_id_usuario_invitado,
       CURRENT_TIMESTAMP, TIMESTAMPADD(SECOND, p_duracion_seg, CURRENT_TIMESTAMP), p_duracion_seg, 'ACTIVA');

    SELECT LAST_INSERT_ID() AS `id_sesion`;

    COMMIT;
END

-- SP: sp_obtener_comandos_vehiculo
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_obtener_comandos_vehiculo`(IN p_id_vehiculo INT)
BEGIN
    SELECT * FROM `comandos`
     WHERE `id_vehiculo` = p_id_vehiculo
     ORDER BY `codigo`;
END

-- SP: sp_obtener_demos
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_obtener_demos`(IN p_id_vehiculo INT)
BEGIN
    SELECT * FROM `demos`
     WHERE `id_vehiculo` = p_id_vehiculo
     ORDER BY `id_demo`;
END

-- SP: sp_obtener_estado
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_obtener_estado`(IN p_id_vehiculo INT)
BEGIN
    SELECT e.`id_vehiculo`, v.`nombre` AS `vehiculo`,
           e.`id_comando`, c.`nombre` AS `comando`, c.`codigo`,
           e.`conectado`, e.`fecha_actualizacion`,
           c.`codigo_fisico`, c.`duracion_ms`
      FROM `estado_vehiculo` e
      JOIN `vehiculos` v ON v.`id_vehiculo` = e.`id_vehiculo`
 LEFT JOIN `comandos` c ON c.`id_comando` = e.`id_comando`
     WHERE e.`id_vehiculo` = p_id_vehiculo;
END

-- SP: sp_obtener_historial
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_obtener_historial`(IN p_id_vehiculo INT)
BEGIN
    SELECT h.`id_historial`, h.`id_vehiculo`,
           c.`nombre` AS `comando`, c.`codigo`,
           h.`fecha_hora`, h.`origen`,
           c.`codigo_fisico`, c.`duracion_ms`
      FROM `historial_comandos` h
 LEFT JOIN `comandos` c ON c.`id_comando` = h.`id_comando`
     WHERE h.`id_vehiculo` = p_id_vehiculo
     ORDER BY h.`fecha_hora` DESC, h.`id_historial` DESC;
END

-- SP: sp_obtener_movimientos_demo
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_obtener_movimientos_demo`(IN p_id_demo INT)
BEGIN
    SELECT dm.`id_demo_movimiento`, dm.`orden`,
           dm.`id_comando`, c.`nombre` AS `comando`, c.`codigo`,
           dm.`duracion_ms`, dm.`pausa_ms`,
           c.`codigo_fisico`
      FROM `demo_movimientos` dm
      JOIN `comandos` c ON c.`id_comando` = dm.`id_comando`
     WHERE dm.`id_demo` = p_id_demo
     ORDER BY dm.`orden`;
END

-- SP: sp_obtener_vehiculo
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_obtener_vehiculo`(IN p_id_vehiculo INT)
BEGIN
    SELECT * FROM `vehiculos` WHERE `id_vehiculo` = p_id_vehiculo;
END

-- SP: sp_obtener_vehiculos
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_obtener_vehiculos`()
BEGIN
    SELECT * FROM `vehiculos` ORDER BY `id_vehiculo`;
END

-- SP: sp_otorgar_autorizacion_soporte
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_otorgar_autorizacion_soporte`(
    IN p_id_vehiculo INT,
    IN p_id_propietario INT,
    IN p_id_admin_autorizado INT,
    IN p_motivo VARCHAR(255),
    IN p_duracion_minutos INT UNSIGNED
)
BEGIN
    DECLARE v_dueno_real INT DEFAULT NULL;

    SELECT `id_propietario` INTO v_dueno_real
      FROM `vehiculos`
     WHERE `id_vehiculo` = p_id_vehiculo AND `estado_comercial` = 'VENDIDO';

    IF v_dueno_real IS NULL OR v_dueno_real <> p_id_propietario THEN
        SIGNAL SQLSTATE '45000'
          SET MESSAGE_TEXT = 'Solo el propietario actual de una unidad VENDIDO puede autorizar soporte.';
    END IF;

    INSERT INTO `autorizaciones_soporte`
      (`id_vehiculo`, `id_propietario`, `id_admin_autorizado`, `motivo`, `estado`, `fecha_inicio`, `fecha_expiracion`)
    VALUES
      (p_id_vehiculo, p_id_propietario, p_id_admin_autorizado, p_motivo, 'ACTIVA',
       CURRENT_TIMESTAMP, TIMESTAMPADD(MINUTE, p_duracion_minutos, CURRENT_TIMESTAMP));

    SELECT LAST_INSERT_ID() AS `id_autorizacion`;
END

-- SP: sp_registrar_auditoria
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_registrar_auditoria`(
    IN p_id_actor INT,
    IN p_rol_actor VARCHAR(20),
    IN p_accion VARCHAR(80),
    IN p_recurso_tipo VARCHAR(50),
    IN p_recurso_id VARCHAR(64),
    IN p_resultado VARCHAR(20),
    IN p_detalle_json JSON
)
BEGIN
    INSERT INTO `auditoria`
      (`id_actor`, `rol_actor`, `accion`, `recurso_tipo`, `recurso_id`, `resultado`, `detalle_json`)
    VALUES
      (p_id_actor, p_rol_actor, p_accion, p_recurso_tipo, p_recurso_id, p_resultado, p_detalle_json);
END

-- SP: sp_registrar_historial
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_registrar_historial`(
    IN p_id_vehiculo INT,
    IN p_id_comando INT,
    IN p_origen VARCHAR(30)
)
BEGIN
    INSERT INTO `historial_comandos`(`id_vehiculo`, `id_comando`, `origen`)
    VALUES(p_id_vehiculo, p_id_comando, p_origen);
END

-- SP: sp_revocar_autorizacion_soporte
CREATE DEFINER=`admin`@`%` PROCEDURE `sp_revocar_autorizacion_soporte`(
    IN p_id_autorizacion BIGINT,
    IN p_id_actor INT
)
BEGIN
    UPDATE `autorizaciones_soporte`
       SET `estado` = 'REVOCADA',
           `fecha_revocacion` = CURRENT_TIMESTAMP,
           `revocado_por` = p_id_actor
     WHERE `id_autorizacion` = p_id_autorizacion AND `estado` = 'ACTIVA';

    SELECT ROW_COUNT() AS `filas_actualizadas`;
END

DELIMITER ;
