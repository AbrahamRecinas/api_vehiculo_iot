-- ============================================================================
-- 99_rollback_entorno_pruebas.sql
-- PLAN DE REVERSIÓN EXCLUSIVO PARA ENTORNOS DE PRUEBAS (NUNCA EN PRODUCCIÓN)
-- ============================================================================
-- ADVERTENCIA CRÍTICA SOBRE MYSQL 8.4 (InnoDB):
--   En MySQL, las sentencias DDL (`CREATE TABLE`, `ALTER TABLE`, `DROP TABLE`,
--   `DROP PROCEDURE`) ejecutan un COMMIT IMPLÍCITO automático y NO se pueden
--   revertir con `ROLLBACK;` dentro de una transacción.
--
--   En PRODUCCIÓN (`vehiculo_iot`), el único mecanismo oficial de rollback ante
--   un fallo en ventana de mantenimiento es restaurar el Snapshot de Amazon RDS
--   o el respaldo lógico generado en `00_precheck_respaldo.sql`.
--
--   Este script se provee únicamente para limpiar/reiniciar `vehiculo_iot_test`
--   en caso de repetir ensayos de migración desde cero.
-- ============================================================================

-- Verificación de seguridad: abortar manualmente si DATABASE() = 'vehiculo_iot'
SELECT
    DATABASE() AS base_actual,
    IF(DATABASE() = 'vehiculo_iot', 'DETENTE: ESTAS EN PRODUCCION', 'Entorno de pruebas') AS advertencia;

-- Descomentar SOLO en entorno de pruebas aislado (`vehiculo_iot_test`):
/*
SET FOREIGN_KEY_CHECKS = 0;

DROP PROCEDURE IF EXISTS `sp_actualizar_comando_v2`;
DROP PROCEDURE IF EXISTS `sp_asignar_propietario_vehiculo`;
DROP PROCEDURE IF EXISTS `sp_cerrar_sesion_invitado`;
DROP PROCEDURE IF EXISTS `sp_crear_comando_v2`;
DROP PROCEDURE IF EXISTS `sp_iniciar_sesion_invitado`;
DROP PROCEDURE IF EXISTS `sp_otorgar_autorizacion_soporte`;
DROP PROCEDURE IF EXISTS `sp_registrar_auditoria`;
DROP PROCEDURE IF EXISTS `sp_revocar_autorizacion_soporte`;

DROP TABLE IF EXISTS `auditoria`;
DROP TABLE IF EXISTS `tokens_revocados`;
DROP TABLE IF EXISTS `sesiones_invitado`;
DROP TABLE IF EXISTS `autorizaciones_soporte`;
DROP TABLE IF EXISTS `vehiculo_propietarios_historial`;
DROP TABLE IF EXISTS `modelo_capacidades`;
DROP TABLE IF EXISTS `modelos`;
DROP TABLE IF EXISTS `usuarios`;

SET FOREIGN_KEY_CHECKS = 1;
*/
