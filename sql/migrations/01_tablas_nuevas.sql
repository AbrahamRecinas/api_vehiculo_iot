-- ============================================================================
-- 01_tablas_nuevas.sql
-- Crea de forma idempotente (CREATE TABLE IF NOT EXISTS) las 8 tablas nuevas
-- de Fase 4.3 sin modificar ni eliminar ninguna tabla existente.
-- ============================================================================

SET NAMES utf8mb4;

-- 1. usuarios (cuentas ADMIN, USUARIO e INVITADO — compatible con Google Sign-In sin columnas extra)
CREATE TABLE IF NOT EXISTS `usuarios` (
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

-- 2. modelos (catálogo comercial de modelos de fábrica)
CREATE TABLE IF NOT EXISTS `modelos` (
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

-- 3. modelo_capacidades (funciones físicas 1..14 soportadas por cada modelo)
CREATE TABLE IF NOT EXISTS `modelo_capacidades` (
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

-- 4. vehiculo_propietarios_historial (trazabilidad de ventas y reasignaciones)
CREATE TABLE IF NOT EXISTS `vehiculo_propietarios_historial` (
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

-- 5. autorizaciones_soporte (soporte temporal otorgado por el propietario al ADMIN)
CREATE TABLE IF NOT EXISTS `autorizaciones_soporte` (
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

-- 6. sesiones_invitado (reservas exclusivas con candado determinístico uq_sesion_activa_por_vehiculo)
CREATE TABLE IF NOT EXISTS `sesiones_invitado` (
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

-- 7. tokens_revocados (revocación persistente de ACCESS y REFRESH por jti)
CREATE TABLE IF NOT EXISTS `tokens_revocados` (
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

-- 8. auditoria (bitácora estructurada de eventos críticos de seguridad y negocio)
CREATE TABLE IF NOT EXISTS `auditoria` (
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
