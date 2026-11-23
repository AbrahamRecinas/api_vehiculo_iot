-- ============================================================================
-- 03_migracion_datos_iniciales.sql
-- Pobla catálogo base de modelos, 14 capacidades físicas y vincula unidades
-- existentes sin modificar IDs ni tocar `historial_comandos`.
-- Idempotente (INSERT IGNORE / UPDATE condicionado).
-- ============================================================================

SET NAMES utf8mb4;

-- 1. Modelo comercial oficial de la Grúa RC 12 funciones
INSERT IGNORE INTO `modelos` (`codigo_modelo`, `nombre_comercial`, `descripcion`, `url_imagen`, `activo`)
VALUES (
    'MOD-GRUA-12F',
    'Grúa RC IoT 12 Funciones',
    'Grúa de control remoto de 12 canales físicos con ESP8266, 74HC595 y optoacopladores.',
    './assets/img/modelo-grua.svg',
    1
);

SET @id_modelo_grua := (SELECT `id_modelo` FROM `modelos` WHERE `codigo_modelo` = 'MOD-GRUA-12F' LIMIT 1);

-- 2. Las 14 capacidades físicas base del modelo (código físico 1..14 congelado)
INSERT IGNORE INTO `modelo_capacidades`
    (`id_modelo`, `codigo_fisico`, `nombre_base`, `descripcion`, `permite_temporizado`, `permitido_invitado_default`, `activo`)
VALUES
    (@id_modelo_grua, 1,  'Avanzar',              'Desplazamiento hacia adelante',              1, 1, 1),
    (@id_modelo_grua, 2,  'Retroceder',           'Desplazamiento hacia atrás',                 1, 1, 1),
    (@id_modelo_grua, 3,  'Girar izquierda',      'Rotación de plataforma a la izquierda',      1, 1, 1),
    (@id_modelo_grua, 4,  'Girar derecha',        'Rotación de plataforma a la derecha',        1, 1, 1),
    (@id_modelo_grua, 5,  'Alzar pala',           'Elevación del brazo / pala mecánica',        1, 1, 1),
    (@id_modelo_grua, 6,  'Bajar pala',           'Descenso del brazo / pala mecánica',         1, 1, 1),
    (@id_modelo_grua, 7,  'Diagonal derecha',     'Avance en diagonal hacia la derecha',        1, 1, 1),
    (@id_modelo_grua, 8,  'Diagonal izquierda',   'Avance en diagonal hacia la izquierda',      1, 1, 1),
    (@id_modelo_grua, 9,  'Luces',                'Activación/desactivación de luces LED',      0, 1, 1),
    (@id_modelo_grua, 10, 'Sonido',               'Activación de claxon / sonido',              0, 1, 1),
    (@id_modelo_grua, 11, 'Demo fábrica',         'Disparo de rutina de demostración fábrica',  0, 0, 1),
    (@id_modelo_grua, 12, 'Detener',              'Paro general de emergencia (prioridad abs)', 0, 1, 1),
    (@id_modelo_grua, 13, 'Encender',             'Encendido principal de electrónica',         0, 0, 1),
    (@id_modelo_grua, 14, 'Apagar',               'Apagado principal de electrónica',           0, 0, 1);

-- 3. Vincular la Unidad #1 existente al modelo oficial si aún no tiene id_modelo
UPDATE `vehiculos`
   SET `id_modelo` = @id_modelo_grua
 WHERE `id_vehiculo` = 1
   AND `id_modelo` IS NULL;

-- 4. Asegurar consistencia de comandos base heredados de 4.1/4.2
UPDATE `comandos`
   SET `codigo_fisico` = `codigo`
 WHERE `codigo_fisico` <= 0 AND `codigo` > 0;

UPDATE `comandos` c
  JOIN `vehiculos` v ON v.`id_vehiculo` = c.`id_vehiculo`
  JOIN `modelo_capacidades` mc ON mc.`id_modelo` = v.`id_modelo` AND mc.`codigo_fisico` = c.`codigo_fisico`
   SET c.`permitido_invitado` = mc.`permitido_invitado_default`
 WHERE c.`duracion_ms` IS NULL
   AND c.`codigo_fisico` IN (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12);

-- 5. Nota de cuentas iniciales de producción:
--    NO se insertan contraseñas en texto plano ni hashes débiles en este script.
--    Crea las cuentas reales de ADMIN y sistema INVITADO usando hashes bcrypt (coste 12)
--    generados localmente con `core.security.hash_password(...)` o `scripts/seed_passwords_local.py`.
