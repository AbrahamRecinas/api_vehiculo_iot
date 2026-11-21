"""
Utilidad LOCAL para reemplazar los hashes placeholder ($2b$12$REEMP...)
de los 3 usuarios de prueba en la base de pruebas `vehiculo_iot_test`.

Uso recomendado (sin dejar contraseñas en código ni en Git):
  python scripts/seed_passwords_local.py

O por variables de entorno locales / argumentos CLI:
  python scripts/seed_passwords_local.py --admin-pass "..." --user-pass "..." --guest-pass "..."
"""

import argparse
import getpass
import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.config import settings
from core.security import hash_password
from database import get_db_connection

TEST_USERS = [
    ("admin@test.local", "admin_pass", "SEED_ADMIN_PASSWORD", "Administrador (admin@test.local)"),
    ("cliente@test.local", "user_pass", "SEED_USER_PASSWORD", "Usuario comprador (cliente@test.local)"),
    ("invitado@test.local", "guest_pass", "SEED_GUEST_PASSWORD", "Invitado (invitado@test.local)"),
]


def resolve_password(cli_val: str | None, env_name: str, label: str) -> str:
    if cli_val:
        return cli_val
    env_val = os.getenv(env_name)
    if env_val:
        return env_val
    while True:
        pwd = getpass.getpass(f"Nueva contraseña para {label} (mín. 8 caracteres): ")
        if len(pwd) >= 8:
            return pwd
        print("La contraseña debe tener al menos 8 caracteres.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Inicializa hashes bcrypt reales para los 3 usuarios de prueba en vehiculo_iot_test."
    )
    parser.add_argument("--admin-pass", dest="admin_pass", default=None)
    parser.add_argument("--user-pass", dest="user_pass", default=None)
    parser.add_argument("--guest-pass", dest="guest_pass", default=None)
    parser.add_argument(
        "--allow-non-test",
        action="store_true",
        help="Permite ejecutar contra una BD distinta a vehiculo_iot_test (usar con precaución).",
    )
    args = parser.parse_args()

    if settings.DB_NAME != "vehiculo_iot_test" and not args.allow_non_test:
        print(
            f"ABORTADO: DB_NAME actual es '{settings.DB_NAME}'. "
            "Este script protege producción; configure DB_NAME=vehiculo_iot_test o pase --allow-non-test."
        )
        sys.exit(1)

    updates = []
    for correo, attr_name, env_name, label in TEST_USERS:
        pwd = resolve_password(getattr(args, attr_name), env_name, label)
        updates.append((hash_password(pwd), correo))

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        conn.start_transaction()
        for pwd_hash, correo in updates:
            cursor.execute(
                """
                UPDATE usuarios
                   SET password_hash = %s,
                       token_version = token_version + 1
                 WHERE correo = %s
                """,
                (pwd_hash, correo),
            )
            if cursor.rowcount == 0:
                print(f"[AVISO] Usuario no encontrado en {settings.DB_NAME}: {correo}")
            else:
                print(f"[OK] Hash bcrypt actualizado para {correo} en {settings.DB_NAME}")
        conn.commit()
    except Exception as exc:
        conn.rollback()
        print(f"[ERROR] No se pudieron actualizar los hashes: {exc}")
        sys.exit(1)
    finally:
        cursor.close()
        conn.close()


if __name__ == "__main__":
    main()
