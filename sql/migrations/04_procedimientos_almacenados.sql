-- ============================================================================
-- 04_procedimientos_almacenados.sql
-- Recrea de forma idempotente los 29 procedimientos almacenados de Fase 4.3
-- SIN clausula DEFINER (compatible con Amazon RDS MySQL 8.4).
-- ============================================================================

SET NAMES utf8mb4;
DELIMITER 

-- SP: sp_actualizar_comando
DROP PROCEDURE IF EXISTS sp_actualizar_comando$$
CREATE PROCEDURE `sp_actualizar_comando`(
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
DROP PROCEDURE IF EXISTS sp_actualizar_comando_v2$$
CREATE PROCEDURE `sp_actualizar_comando_v2`(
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
DROP PROCEDURE IF EXISTS sp_actualizar_demo$$
CREATE PROCEDURE `sp_actualizar_demo`(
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
DROP PROCEDURE IF EXISTS sp_actualizar_estado$$
CREATE PROCEDURE `sp_actualizar_estado`(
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
DROP PROCEDURE IF EXISTS sp_actualizar_movimiento_demo$$
CREATE PROCEDURE `sp_actualizar_movimiento_demo`(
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
DROP PROCEDURE IF EXISTS sp_actualizar_vehiculo$$
CREATE PROCEDURE `sp_actualizar_vehiculo`(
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
DROP PROCEDURE IF EXISTS sp_agregar_movimiento_demo$$
CREATE PROCEDURE `sp_agregar_movimiento_demo`(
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
DROP PROCEDURE IF EXISTS sp_asignar_propietario_vehiculo$$
CREATE PROCEDURE `sp_asignar_propietario_vehiculo`(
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
DROP PROCEDURE IF EXISTS sp_cerrar_sesion_invitado$$
CREATE PROCEDURE `sp_cerrar_sesion_invitado`(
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
DROP PROCEDURE IF EXISTS sp_crear_comando$$
CREATE PROCEDURE `sp_crear_comando`(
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
DROP PROCEDURE IF EXISTS sp_crear_comando_v2$$
CREATE PROCEDURE `sp_crear_comando_v2`(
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
DROP PROCEDURE IF EXISTS sp_crear_demo$$
CREATE PROCEDURE `sp_crear_demo`(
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
DROP PROCEDURE IF EXISTS sp_crear_vehiculo$$
CREATE PROCEDURE `sp_crear_vehiculo`(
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
DROP PROCEDURE IF EXISTS sp_eliminar_comando$$
CREATE PROCEDURE `sp_eliminar_comando`(IN p_id_comando INT)
BEGIN
    DELETE FROM `comandos` WHERE `id_comando` = p_id_comando;
END

-- SP: sp_eliminar_demo
DROP PROCEDURE IF EXISTS sp_eliminar_demo$$
CREATE PROCEDURE `sp_eliminar_demo`(IN p_id_demo INT)
BEGIN
    DELETE FROM `demos` WHERE `id_demo` = p_id_demo;
END

-- SP: sp_eliminar_movimiento_demo
DROP PROCEDURE IF EXISTS sp_eliminar_movimiento_demo$$
CREATE PROCEDURE `sp_eliminar_movimiento_demo`(IN p_id_demo_movimiento INT)
BEGIN
    DELETE FROM `demo_movimientos` WHERE `id_demo_movimiento` = p_id_demo_movimiento;
END

-- SP: sp_eliminar_vehiculo
DROP PROCEDURE IF EXISTS sp_eliminar_vehiculo$$
CREATE PROCEDURE `sp_eliminar_vehiculo`(IN p_id_vehiculo INT)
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
DROP PROCEDURE IF EXISTS sp_iniciar_sesion_invitado$$
CREATE PROCEDURE `sp_iniciar_sesion_invitado`(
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
DROP PROCEDURE IF EXISTS sp_obtener_comandos_vehiculo$$
CREATE PROCEDURE `sp_obtener_comandos_vehiculo`(IN p_id_vehiculo INT)
BEGIN
    SELECT * FROM `comandos`
     WHERE `id_vehiculo` = p_id_vehiculo
     ORDER BY `codigo`;
END

-- SP: sp_obtener_demos
DROP PROCEDURE IF EXISTS sp_obtener_demos$$
CREATE PROCEDURE `sp_obtener_demos`(IN p_id_vehiculo INT)
BEGIN
    SELECT * FROM `demos`
     WHERE `id_vehiculo` = p_id_vehiculo
     ORDER BY `id_demo`;
END

-- SP: sp_obtener_estado
DROP PROCEDURE IF EXISTS sp_obtener_estado$$
CREATE PROCEDURE `sp_obtener_estado`(IN p_id_vehiculo INT)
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
DROP PROCEDURE IF EXISTS sp_obtener_historial$$
CREATE PROCEDURE `sp_obtener_historial`(IN p_id_vehiculo INT)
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
DROP PROCEDURE IF EXISTS sp_obtener_movimientos_demo$$
CREATE PROCEDURE `sp_obtener_movimientos_demo`(IN p_id_demo INT)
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
DROP PROCEDURE IF EXISTS sp_obtener_vehiculo$$
CREATE PROCEDURE `sp_obtener_vehiculo`(IN p_id_vehiculo INT)
BEGIN
    SELECT * FROM `vehiculos` WHERE `id_vehiculo` = p_id_vehiculo;
END

-- SP: sp_obtener_vehiculos
DROP PROCEDURE IF EXISTS sp_obtener_vehiculos$$
CREATE PROCEDURE `sp_obtener_vehiculos`()
BEGIN
    SELECT * FROM `vehiculos` ORDER BY `id_vehiculo`;
END

-- SP: sp_otorgar_autorizacion_soporte
DROP PROCEDURE IF EXISTS sp_otorgar_autorizacion_soporte$$
CREATE PROCEDURE `sp_otorgar_autorizacion_soporte`(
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
DROP PROCEDURE IF EXISTS sp_registrar_auditoria$$
CREATE PROCEDURE `sp_registrar_auditoria`(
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
DROP PROCEDURE IF EXISTS sp_registrar_historial$$
CREATE PROCEDURE `sp_registrar_historial`(
    IN p_id_vehiculo INT,
    IN p_id_comando INT,
    IN p_origen VARCHAR(30)
)
BEGIN
    INSERT INTO `historial_comandos`(`id_vehiculo`, `id_comando`, `origen`)
    VALUES(p_id_vehiculo, p_id_comando, p_origen);
END

-- SP: sp_revocar_autorizacion_soporte
DROP PROCEDURE IF EXISTS sp_revocar_autorizacion_soporte$$
CREATE PROCEDURE `sp_revocar_autorizacion_soporte`(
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
