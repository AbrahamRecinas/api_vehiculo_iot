-- ============================================================================
-- 02_alter_tablas_existentes.sql
-- Ampliación NO DESTRUCTIVA e IDEMPOTENTE de las 6 tablas existentes de 4.1/4.2:
--   vehiculos, comandos, demos, demo_movimientos, estado_vehiculo, historial_comandos
-- Preserva 100% de los registros previos (incluidos los 1,274+ de historial_comandos).
-- Sin cláusula DEFINER y sin DROP TABLE.
-- ============================================================================

SET NAMES utf8mb4;

DROP PROCEDURE IF EXISTS `sp_tmp_migrar_columnas_v43`;

DELIMITER $$

CREATE PROCEDURE `sp_tmp_migrar_columnas_v43`()
BEGIN
    DECLARE v_db VARCHAR(64) DEFAULT DATABASE();

    -- ------------------------------------------------------------------------
    -- 1. VEHICULOS: id_modelo, numero_serie, id_propietario, estado_comercial, fecha_baja
    -- ------------------------------------------------------------------------
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'vehiculos' AND COLUMN_NAME = 'id_modelo') THEN
        ALTER TABLE `vehiculos` ADD COLUMN `id_modelo` int DEFAULT NULL;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'vehiculos' AND COLUMN_NAME = 'numero_serie') THEN
        ALTER TABLE `vehiculos` ADD COLUMN `numero_serie` varchar(64) DEFAULT NULL;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'vehiculos' AND COLUMN_NAME = 'id_propietario') THEN
        ALTER TABLE `vehiculos` ADD COLUMN `id_propietario` int DEFAULT NULL;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'vehiculos' AND COLUMN_NAME = 'estado_comercial') THEN
        ALTER TABLE `vehiculos` ADD COLUMN `estado_comercial` enum('DISPONIBLE','VENDIDO','EXHIBICION','INACTIVO') NOT NULL DEFAULT 'DISPONIBLE';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'vehiculos' AND COLUMN_NAME = 'fecha_baja') THEN
        ALTER TABLE `vehiculos` ADD COLUMN `fecha_baja` timestamp NULL DEFAULT NULL;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.STATISTICS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'vehiculos' AND INDEX_NAME = 'uq_vehiculo_numero_serie') THEN
        ALTER TABLE `vehiculos` ADD UNIQUE KEY `uq_vehiculo_numero_serie` (`numero_serie`);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.STATISTICS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'vehiculos' AND INDEX_NAME = 'idx_vehiculo_modelo') THEN
        ALTER TABLE `vehiculos` ADD KEY `idx_vehiculo_modelo` (`id_modelo`);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.STATISTICS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'vehiculos' AND INDEX_NAME = 'idx_vehiculo_propietario') THEN
        ALTER TABLE `vehiculos` ADD KEY `idx_vehiculo_propietario` (`id_propietario`);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.STATISTICS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'vehiculos' AND INDEX_NAME = 'idx_vehiculo_estado_comercial') THEN
        ALTER TABLE `vehiculos` ADD KEY `idx_vehiculo_estado_comercial` (`estado_comercial`);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'vehiculos' AND CONSTRAINT_NAME = 'fk_vehiculo_modelo') THEN
        ALTER TABLE `vehiculos` ADD CONSTRAINT `fk_vehiculo_modelo` FOREIGN KEY (`id_modelo`) REFERENCES `modelos` (`id_modelo`) ON DELETE RESTRICT ON UPDATE CASCADE;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'vehiculos' AND CONSTRAINT_NAME = 'fk_vehiculo_propietario') THEN
        ALTER TABLE `vehiculos` ADD CONSTRAINT `fk_vehiculo_propietario` FOREIGN KEY (`id_propietario`) REFERENCES `usuarios` (`id_usuario`) ON DELETE SET NULL ON UPDATE CASCADE;
    END IF;

    -- ------------------------------------------------------------------------
    -- 2. COMANDOS: codigo_fisico (= codigo), duracion_ms (NULL = base), permitido_invitado
    -- ------------------------------------------------------------------------
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'comandos' AND COLUMN_NAME = 'codigo_fisico') THEN
        ALTER TABLE `comandos` ADD COLUMN `codigo_fisico` int NOT NULL DEFAULT 1;
        UPDATE `comandos` SET `codigo_fisico` = `codigo` WHERE `codigo` > 0;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'comandos' AND COLUMN_NAME = 'duracion_ms') THEN
        ALTER TABLE `comandos` ADD COLUMN `duracion_ms` int unsigned DEFAULT NULL;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'comandos' AND COLUMN_NAME = 'permitido_invitado') THEN
        ALTER TABLE `comandos` ADD COLUMN `permitido_invitado` tinyint(1) NOT NULL DEFAULT 0;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.STATISTICS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'comandos' AND INDEX_NAME = 'idx_comando_vehiculo_fisico') THEN
        ALTER TABLE `comandos` ADD KEY `idx_comando_vehiculo_fisico` (`id_vehiculo`,`codigo_fisico`);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.STATISTICS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'comandos' AND INDEX_NAME = 'idx_comando_invitado') THEN
        ALTER TABLE `comandos` ADD KEY `idx_comando_invitado` (`id_vehiculo`,`permitido_invitado`,`activo`);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'comandos' AND CONSTRAINT_NAME = 'chk_comando_codigo_fisico') THEN
        ALTER TABLE `comandos` ADD CONSTRAINT `chk_comando_codigo_fisico` CHECK (`codigo_fisico` > 0);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'comandos' AND CONSTRAINT_NAME = 'chk_comando_duracion_ms') THEN
        ALTER TABLE `comandos` ADD CONSTRAINT `chk_comando_duracion_ms` CHECK (`duracion_ms` IS NULL OR `duracion_ms` <= 10000);
    END IF;

    -- ------------------------------------------------------------------------
    -- 3. DEMOS: tipo (FABRICA / PRIVADA), id_propietario, id_modelo
    -- ------------------------------------------------------------------------
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'demos' AND COLUMN_NAME = 'tipo') THEN
        ALTER TABLE `demos` ADD COLUMN `tipo` enum('FABRICA','PRIVADA') NOT NULL DEFAULT 'FABRICA';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'demos' AND COLUMN_NAME = 'id_propietario') THEN
        ALTER TABLE `demos` ADD COLUMN `id_propietario` int DEFAULT NULL;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'demos' AND COLUMN_NAME = 'id_modelo') THEN
        ALTER TABLE `demos` ADD COLUMN `id_modelo` int DEFAULT NULL;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.STATISTICS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'demos' AND INDEX_NAME = 'idx_demo_tipo_modelo') THEN
        ALTER TABLE `demos` ADD KEY `idx_demo_tipo_modelo` (`tipo`,`id_modelo`);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.STATISTICS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'demos' AND INDEX_NAME = 'idx_demo_propietario') THEN
        ALTER TABLE `demos` ADD KEY `idx_demo_propietario` (`id_propietario`);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'demos' AND CONSTRAINT_NAME = 'fk_demo_modelo') THEN
        ALTER TABLE `demos` ADD CONSTRAINT `fk_demo_modelo` FOREIGN KEY (`id_modelo`) REFERENCES `modelos` (`id_modelo`) ON DELETE RESTRICT ON UPDATE CASCADE;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'demos' AND CONSTRAINT_NAME = 'fk_demo_propietario') THEN
        ALTER TABLE `demos` ADD CONSTRAINT `fk_demo_propietario` FOREIGN KEY (`id_propietario`) REFERENCES `usuarios` (`id_usuario`) ON DELETE RESTRICT ON UPDATE RESTRICT;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'demos' AND CONSTRAINT_NAME = 'chk_demo_tipo_propietario') THEN
        ALTER TABLE `demos` ADD CONSTRAINT `chk_demo_tipo_propietario` CHECK ((`tipo` = 'FABRICA' AND `id_propietario` IS NULL) OR (`tipo` = 'PRIVADA' AND `id_propietario` IS NOT NULL));
    END IF;

    -- ------------------------------------------------------------------------
    -- 4. DEMO_MOVIMIENTOS: restricciones de rango y orden > 0
    -- ------------------------------------------------------------------------
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'demo_movimientos' AND CONSTRAINT_NAME = 'chk_demo_mov_orden') THEN
        ALTER TABLE `demo_movimientos` ADD CONSTRAINT `chk_demo_mov_orden` CHECK (`orden` > 0);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'demo_movimientos' AND CONSTRAINT_NAME = 'chk_demo_mov_duracion_ms') THEN
        ALTER TABLE `demo_movimientos` ADD CONSTRAINT `chk_demo_mov_duracion_ms` CHECK (`duracion_ms` > 0 AND `duracion_ms` <= 10000);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'demo_movimientos' AND CONSTRAINT_NAME = 'chk_demo_mov_pausa_ms') THEN
        ALTER TABLE `demo_movimientos` ADD CONSTRAINT `chk_demo_mov_pausa_ms` CHECK (`pausa_ms` <= 10000);
    END IF;

    -- ------------------------------------------------------------------------
    -- 5. HISTORIAL_COMANDOS: índice compuesto para consulta rápida de últimos 10
    -- ------------------------------------------------------------------------
    IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.STATISTICS WHERE TABLE_SCHEMA = v_db AND TABLE_NAME = 'historial_comandos' AND INDEX_NAME = 'idx_historial_vehiculo_fecha_id') THEN
        ALTER TABLE `historial_comandos` ADD KEY `idx_historial_vehiculo_fecha_id` (`id_vehiculo`,`fecha_hora` DESC,`id_historial` DESC);
    END IF;
END$$

DELIMITER ;

CALL `sp_tmp_migrar_columnas_v43`();
DROP PROCEDURE IF EXISTS `sp_tmp_migrar_columnas_v43`;
