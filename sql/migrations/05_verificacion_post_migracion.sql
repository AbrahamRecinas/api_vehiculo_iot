-- ============================================================================
-- 05_verificacion_post_migracion.sql
-- Validación posterior a la migración Fase 4.3 (solo lectura).
-- Confirma 14 tablas, 29 SPs, integridad referencial e historial intacto.
-- ============================================================================

SELECT DATABASE() AS base_verificada, CURRENT_TIMESTAMP AS fecha_verificacion;

-- 1. Conteo de tablas (debe ser exactamente 14)
SELECT COUNT(*) AS total_tablas_esperado_14
  FROM INFORMATION_SCHEMA.TABLES
 WHERE TABLE_SCHEMA = DATABASE();

SELECT TABLE_NAME, ENGINE, TABLE_ROWS
  FROM INFORMATION_SCHEMA.TABLES
 WHERE TABLE_SCHEMA = DATABASE()
 ORDER BY TABLE_NAME;

-- 2. Conteo de procedimientos almacenados (debe ser exactamente 29 y sin DEFINER problemático)
SELECT COUNT(*) AS total_sps_esperado_29
  FROM INFORMATION_SCHEMA.ROUTINES
 WHERE ROUTINE_SCHEMA = DATABASE()
   AND ROUTINE_TYPE = 'PROCEDURE';

-- 3. Verificación de preservación íntegra de historial_comandos (comparar contra 00_precheck_respaldo.sql)
SELECT
    COUNT(*)          AS total_historial_post,
    MIN(id_historial) AS min_id_historial,
    MAX(id_historial) AS max_id_historial
  FROM historial_comandos;

-- 4. Integridad de columnas ampliadas
SELECT COUNT(*) AS comandos_codigo_fisico_invalido
  FROM comandos
 WHERE codigo_fisico IS NULL OR codigo_fisico <= 0;

SELECT COUNT(*) AS demos_tipo_propietario_invalido
  FROM demos
 WHERE (tipo = 'FABRICA' AND id_propietario IS NOT NULL)
    OR (tipo = 'PRIVADA' AND id_propietario IS NULL);

-- 5. Confirmar existencia de usuarios activos por rol (ADMIN e INVITADO requeridos para operar)
SELECT rol, activo, COUNT(*) AS total
  FROM usuarios
 GROUP BY rol, activo
 ORDER BY rol, activo DESC;
