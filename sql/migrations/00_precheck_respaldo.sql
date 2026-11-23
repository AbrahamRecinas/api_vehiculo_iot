-- ============================================================================
-- 00_precheck_respaldo.sql
-- Pre-verificación NO DESTRUCTIVA previa a la migración Fase 4.3 en Amazon RDS
-- ============================================================================
-- PASO 0 (Ejecutar desde terminal antes de aplicar 01..04):
--   1. Crear Snapshot manual en la consola de AWS RDS.
--   2. Exportar respaldo lógico completo compatible con Amazon RDS (sin GTID lock):
--
--      mysqldump -h <RDS_HOST> -P 3306 -u <DB_USER> -p \
--        --set-gtid-purged=OFF \
--        --skip-lock-tables \
--        --single-transaction \
--        --routines \
--        --triggers \
--        --databases vehiculo_iot > backup_vehiculo_iot_pre_v4.3.sql
--
--   3. Verificar que el archivo de respaldo tenga tamaño > 0 y contenga los SPs.
-- ============================================================================

SELECT DATABASE() AS base_activa, VERSION() AS version_mysql, CURRENT_TIMESTAMP AS fecha_precheck;

-- 1. Inventario actual de tablas (esperado en 4.1/4.2: 6 tablas)
SELECT TABLE_NAME, TABLE_ROWS, ENGINE
  FROM INFORMATION_SCHEMA.TABLES
 WHERE TABLE_SCHEMA = DATABASE()
 ORDER BY TABLE_NAME;

-- 2. Inventario actual de procedimientos almacenados (esperado en 4.1/4.2: 21 SPs)
SELECT ROUTINE_NAME, CREATED, LAST_ALTERED
  FROM INFORMATION_SCHEMA.ROUTINES
 WHERE ROUTINE_SCHEMA = DATABASE()
   AND ROUTINE_TYPE = 'PROCEDURE'
 ORDER BY ROUTINE_NAME;

-- 3. Línea base del historial que DEBE preservarse íntegro (ej. id_historial = 1274+)
SELECT
    COUNT(*)               AS total_historial,
    MIN(id_historial)      AS min_id_historial,
    MAX(id_historial)      AS max_id_historial
  FROM historial_comandos;

-- 4. Conteo base de las 6 tablas existentes
SELECT 'vehiculos'          AS tabla, COUNT(*) AS registros FROM vehiculos
UNION ALL
SELECT 'comandos'           AS tabla, COUNT(*) AS registros FROM comandos
UNION ALL
SELECT 'demos'              AS tabla, COUNT(*) AS registros FROM demos
UNION ALL
SELECT 'demo_movimientos'   AS tabla, COUNT(*) AS registros FROM demo_movimientos
UNION ALL
SELECT 'estado_vehiculo'    AS tabla, COUNT(*) AS registros FROM estado_vehiculo
UNION ALL
SELECT 'historial_comandos' AS tabla, COUNT(*) AS registros FROM historial_comandos;
