from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from repositories.base import BaseRepository

USER_SAFE_COLS = (
    "id_usuario, nombre, correo, rol, activo, token_version, fecha_registro, fecha_actualizacion"
)


class UsuarioRepository(BaseRepository):
    """Repositorio concreto para `usuarios` y `tokens_revocados`."""

    @property
    def tabla_principal(self) -> str:
        return "usuarios"

    def listar(self) -> List[Dict[str, Any]]:
        return self._query_all(f"SELECT {USER_SAFE_COLS} FROM usuarios ORDER BY id_usuario ASC")

    def obtener_por_id(self, id_usuario: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            f"SELECT {USER_SAFE_COLS} FROM usuarios WHERE id_usuario = %s LIMIT 1",
            (id_usuario,),
        )

    def obtener_estado_sesion_ws(self, id_usuario: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            "SELECT activo, rol, token_version FROM usuarios WHERE id_usuario = %s LIMIT 1",
            (id_usuario,),
        )

    def obtener_por_correo_auth(self, correo_norm: str) -> Optional[Dict[str, Any]]:
        return self._query_one(
            """
            SELECT id_usuario, nombre, correo, password_hash, rol, activo, token_version
              FROM usuarios
             WHERE LOWER(correo) = %s
             LIMIT 1
            """,
            (correo_norm,),
        )

    def obtener_por_correo_publico(self, correo_norm: str) -> Optional[Dict[str, Any]]:
        return self._query_one(
            """
            SELECT id_usuario, nombre, correo, rol, activo, token_version
              FROM usuarios
             WHERE LOWER(correo) = %s
             LIMIT 1
            """,
            (correo_norm,),
        )

    def obtener_invitado_sistema(self) -> Optional[Dict[str, Any]]:
        return self._query_one(
            """
            SELECT id_usuario, nombre, correo, rol, activo, token_version
              FROM usuarios
             WHERE rol = 'INVITADO' AND activo = 1
             ORDER BY id_usuario ASC
             LIMIT 1
            """
        )

    def obtener_invitado_existente(self) -> Optional[Dict[str, Any]]:
        return self._query_one("SELECT id_usuario FROM usuarios WHERE rol = 'INVITADO' LIMIT 1")

    def obtener_para_asignacion_propietario(self, id_usuario: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            "SELECT id_usuario, rol, activo FROM usuarios WHERE id_usuario = %s LIMIT 1",
            (id_usuario,),
        )

    def obtener_admin_activo(self, id_admin: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            "SELECT id_usuario FROM usuarios WHERE id_usuario = %s AND rol = 'ADMIN' AND activo = 1 LIMIT 1",
            (id_admin,),
        )

    def obtener_basico_para_baja(self, id_usuario: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            "SELECT id_usuario, rol FROM usuarios WHERE id_usuario = %s LIMIT 1",
            (id_usuario,),
        )

    def crear(
        self,
        *,
        nombre: str,
        correo_norm: str,
        password_hash: str,
        rol: str,
        activo: bool,
    ) -> int:
        nuevo_id, _ = self._execute_write(
            """
            INSERT INTO usuarios (nombre, correo, password_hash, rol, activo)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (nombre, correo_norm, password_hash, rol, 1 if activo else 0),
        )
        return int(nuevo_id)

    def crear_con_token_version(
        self,
        *,
        nombre: str,
        correo_norm: str,
        password_hash: str,
        rol: str = "USUARIO",
        activo: bool = True,
        token_version: int = 1,
    ) -> int:
        nuevo_id, _ = self._execute_write(
            """
            INSERT INTO usuarios (nombre, correo, password_hash, rol, activo, token_version)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (nombre, correo_norm, password_hash, rol, 1 if activo else 0, token_version),
        )
        return int(nuevo_id)

    def actualizar(
        self,
        *,
        id_usuario: int,
        nombre: str,
        correo_norm: str,
        rol: str,
        activo: bool,
        bump_tv: int,
        password_hash: Optional[str] = None,
    ) -> None:
        if password_hash is not None:
            self._execute_write(
                """
                UPDATE usuarios
                   SET nombre = %s,
                       correo = %s,
                       rol = %s,
                       activo = %s,
                       password_hash = %s,
                       token_version = token_version + %s
                 WHERE id_usuario = %s
                """,
                (nombre, correo_norm, rol, 1 if activo else 0, password_hash, bump_tv, id_usuario),
            )
        else:
            self._execute_write(
                """
                UPDATE usuarios
                   SET nombre = %s,
                       correo = %s,
                       rol = %s,
                       activo = %s,
                       token_version = token_version + %s
                 WHERE id_usuario = %s
                """,
                (nombre, correo_norm, rol, 1 if activo else 0, bump_tv, id_usuario),
            )

    def desactivar(self, id_usuario: int) -> None:
        self._execute_write(
            "UPDATE usuarios SET activo = 0, token_version = token_version + 1 WHERE id_usuario = %s",
            (id_usuario,),
        )

    # ------------------------------------------------------------------
    # Tokens revocados (`tokens_revocados`)
    # ------------------------------------------------------------------
    def esta_token_revocado(self, jti: str) -> bool:
        row = self._query_one(
            "SELECT 1 AS revocado FROM tokens_revocados WHERE jti = %s LIMIT 1",
            (jti,),
        )
        return row is not None

    def validar_token_usuario(self, jti: str, user_id: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            """
            SELECT u.id_usuario, u.nombre, u.correo, u.rol, u.activo, u.token_version,
                   EXISTS(
                       SELECT 1 FROM tokens_revocados tr WHERE tr.jti = %s
                   ) AS token_revocado
              FROM usuarios u
             WHERE u.id_usuario = %s
             LIMIT 1
            """,
            (jti, user_id),
        )

    def revocar_token(
        self,
        *,
        jti: str,
        id_usuario: int,
        tipo_token: str,
        motivo: str,
        exp_timestamp: int,
    ) -> None:
        exp_dt = datetime.fromtimestamp(int(exp_timestamp), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        tipo = "REFRESH" if tipo_token == "REFRESH" else "ACCESS"
        self._execute_write(
            """
            INSERT IGNORE INTO tokens_revocados (jti, id_usuario, tipo_token, motivo, fecha_expiracion)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (jti, id_usuario, tipo, motivo[:100], exp_dt),
        )

    def revocar_tokens_lote(self, entries: list[tuple[str, int, str, str, int]]) -> None:
        if not entries:
            return
        placeholders = ", ".join(["(%s, %s, %s, %s, %s)"] * len(entries))
        params: list[Any] = []
        for (jti, id_usuario, tipo_token, motivo, exp_timestamp) in entries:
            params.extend(
                [
                    jti,
                    id_usuario,
                    "REFRESH" if tipo_token == "REFRESH" else "ACCESS",
                    motivo[:100],
                    datetime.fromtimestamp(int(exp_timestamp), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                ]
            )
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                f"INSERT IGNORE INTO tokens_revocados (jti, id_usuario, tipo_token, motivo, fecha_expiracion) "
                f"VALUES {placeholders}",
                tuple(params),
            )
            if not conn.autocommit:
                conn.commit()
        except Exception:
            if not conn.autocommit:
                conn.rollback()
            raise
        finally:
            cursor.close()
            conn.close()
