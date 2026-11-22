from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import BackgroundTasks, HTTPException
import jwt

from core.config import settings
from core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    verify_password,
)
from database import get_db_connection
from services import db_services
from services.auditoria_service import registrar_auditoria


@dataclass
class CurrentUser:
    id_usuario: int
    nombre: str
    correo: str
    rol: str
    activo: bool
    token_version: int
    jti: str
    token_type: str
    exp: int
    id_sesion_invitado: Optional[int] = None
    id_vehiculo_invitado: Optional[int] = None
    identificador_invitado: Optional[str] = None


def is_token_revoked(jti: str) -> bool:
    row = db_services.query_one(
        "SELECT 1 AS revocado FROM tokens_revocados WHERE jti = %s LIMIT 1",
        (jti,),
    )
    return row is not None


def revoke_token(
    *,
    jti: str,
    id_usuario: int,
    tipo_token: str,
    motivo: str,
    exp_timestamp: int,
) -> None:
    exp_dt = datetime.fromtimestamp(int(exp_timestamp), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    tipo = "REFRESH" if tipo_token == "REFRESH" else "ACCESS"
    db_services.execute_write(
        """
        INSERT IGNORE INTO tokens_revocados (jti, id_usuario, tipo_token, motivo, fecha_expiracion)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (jti, id_usuario, tipo, motivo[:100], exp_dt),
    )


def revoke_tokens_batch(entries: list[tuple[str, int, str, str, int]]) -> None:
    """Revoca uno o varios tokens (ACCESS + REFRESH) en una sola sentencia atómica y un solo round-trip a RDS."""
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
                datetime.fromtimestamp(int(exp_timestamp), tz=timezone.utc).strftime(
                    "%Y-%m-%d %H:%M:%S"
                ),
            ]
        )
    conn = get_db_connection()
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


def _schedule_audit(
    background_tasks: Optional[BackgroundTasks],
    **kwargs: Any,
) -> None:
    if background_tasks is not None:
        background_tasks.add_task(registrar_auditoria, **kwargs)
    else:
        registrar_auditoria(**kwargs)


def authenticate_user(
    correo: str,
    password: str,
    *,
    background_tasks: Optional[BackgroundTasks] = None,
) -> dict[str, Any]:
    correo_norm = correo.strip().lower()
    user = db_services.query_one(
        """
        SELECT id_usuario, nombre, correo, password_hash, rol, activo, token_version
          FROM usuarios
         WHERE LOWER(correo) = %s
         LIMIT 1
        """,
        (correo_norm,),
    )

    if not user or not verify_password(password, user["password_hash"]):
        registrar_auditoria(
            id_actor=user["id_usuario"] if user else None,
            rol_actor=user["rol"] if user else "SISTEMA",
            accion="LOGIN",
            recurso_tipo="AUTH",
            recurso_id=correo_norm,
            resultado="DENEGADO",
            detalle={"motivo": "credenciales_invalidas"},
        )
        raise HTTPException(status_code=401, detail="Correo o contraseña incorrectos.")

    if not bool(user["activo"]):
        registrar_auditoria(
            id_actor=user["id_usuario"],
            rol_actor=user["rol"],
            accion="LOGIN",
            recurso_tipo="AUTH",
            recurso_id=user["id_usuario"],
            resultado="DENEGADO",
            detalle={"motivo": "usuario_inactivo"},
        )
        raise HTTPException(status_code=401, detail="La cuenta de usuario está desactivada.")

    if user["rol"] == "INVITADO":
        # Permite iniciar sesión en el catálogo de exhibición sin acceso a unidades hasta reservar sesión exclusiva
        access_token, _, _ = create_access_token(
            id_usuario=int(user["id_usuario"]),
            rol="INVITADO",
            token_version=int(user["token_version"]),
            expires_seconds=1800,
        )
        _schedule_audit(
            background_tasks,
            id_actor=int(user["id_usuario"]),
            rol_actor="INVITADO",
            accion="LOGIN",
            recurso_tipo="AUTH",
            recurso_id=int(user["id_usuario"]),
            resultado="EXITO",
            detalle={"correo": user["correo"], "alcance": "catalogo_exhibicion"},
        )
        return {
            "access_token": access_token,
            "refresh_token": None,
            "token_type": "bearer",
            "expires_in": 1800,
            "usuario": {
                "id_usuario": int(user["id_usuario"]),
                "nombre": user["nombre"],
                "correo": user["correo"],
                "rol": "INVITADO",
                "activo": bool(user["activo"]),
            },
        }

    access_token, _, _ = create_access_token(
        id_usuario=int(user["id_usuario"]),
        rol=user["rol"],
        token_version=int(user["token_version"]),
    )
    refresh_token, _, _ = create_refresh_token(
        id_usuario=int(user["id_usuario"]),
        rol=user["rol"],
        token_version=int(user["token_version"]),
    )

    _schedule_audit(
        background_tasks,
        id_actor=int(user["id_usuario"]),
        rol_actor=user["rol"],
        accion="LOGIN",
        recurso_tipo="AUTH",
        recurso_id=int(user["id_usuario"]),
        resultado="EXITO",
        detalle={"correo": user["correo"]},
    )

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": settings.JWT_ACCESS_EXPIRE_MINUTES * 60,
        "usuario": {
            "id_usuario": int(user["id_usuario"]),
            "nombre": user["nombre"],
            "correo": user["correo"],
            "rol": user["rol"],
            "activo": bool(user["activo"]),
        },
    }


def validate_token_and_load_user(token: str, *, expected_type: str = "ACCESS") -> CurrentUser:
    try:
        payload = decode_token(token)
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="El token ha expirado.")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Token inválido.")

    if payload.get("type") != expected_type:
        raise HTTPException(status_code=401, detail="Tipo de token no válido para esta operación.")

    jti = str(payload["jti"])
    try:
        user_id = int(payload["sub"])
        token_tv = int(payload["tv"])
    except (TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Token con identidad inválida.")

    # Una sola consulta a RDS valida revocación (tokens_revocados) + estado/rol/token_version del usuario
    user = db_services.query_one(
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
    if not user:
        raise HTTPException(status_code=401, detail="Usuario no encontrado o inactivo.")

    if bool(user["token_revocado"]):
        raise HTTPException(status_code=401, detail="Token revocado.")

    if not bool(user["activo"]):
        raise HTTPException(status_code=401, detail="Usuario no encontrado o inactivo.")

    if int(user["token_version"]) != token_tv:
        raise HTTPException(status_code=401, detail="Sesión invalidada por cambio de credenciales.")

    rol_real = str(user["rol"])
    if rol_real != payload.get("rol"):
        raise HTTPException(status_code=401, detail="El rol del token no coincide con el usuario.")

    id_sesion = payload.get("id_sesion")
    id_vehiculo_inv = payload.get("id_vehiculo")
    identificador_inv = payload.get("identificador_invitado")

    if rol_real == "INVITADO" and id_sesion is not None:
        if not id_vehiculo_inv:
            raise HTTPException(status_code=401, detail="Token de invitado sin unidad asociada.")
        sesion = db_services.query_one(
            """
            SELECT id_sesion, id_vehiculo, estado, fecha_expiracion,
                   TIMESTAMPDIFF(SECOND, CURRENT_TIMESTAMP, fecha_expiracion) AS segundos_restantes
              FROM sesiones_invitado
             WHERE id_sesion = %s
             LIMIT 1
            """,
            (int(id_sesion),),
        )
        if not sesion or sesion["estado"] != "ACTIVA" or int(sesion["segundos_restantes"] or 0) <= 0:
            raise HTTPException(status_code=401, detail="La sesión de invitado expiró o fue finalizada.")

    return CurrentUser(
        id_usuario=int(user["id_usuario"]),
        nombre=user["nombre"],
        correo=user["correo"],
        rol=rol_real,
        activo=bool(user["activo"]),
        token_version=int(user["token_version"]),
        jti=jti,
        token_type=expected_type,
        exp=int(payload["exp"]),
        id_sesion_invitado=int(id_sesion) if id_sesion is not None else None,
        id_vehiculo_invitado=int(id_vehiculo_inv) if id_vehiculo_inv is not None else None,
        identificador_invitado=str(identificador_inv) if identificador_inv is not None else None,
    )


def refresh_access_token(refresh_token: str) -> dict[str, Any]:
    user = validate_token_and_load_user(refresh_token, expected_type="REFRESH")
    if user.rol == "INVITADO":
        raise HTTPException(status_code=403, detail="Las sesiones de invitado no admiten renovación.")

    access_token, _, _ = create_access_token(
        id_usuario=user.id_usuario,
        rol=user.rol,
        token_version=user.token_version,
    )
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_in": settings.JWT_ACCESS_EXPIRE_MINUTES * 60,
    }


def logout_user(
    current_user: CurrentUser,
    refresh_token: Optional[str] = None,
    *,
    background_tasks: Optional[BackgroundTasks] = None,
) -> None:
    tokens_a_revocar: list[tuple[str, int, str, str, int]] = [
        (
            current_user.jti,
            current_user.id_usuario,
            "ACCESS",
            "LOGOUT_USUARIO",
            current_user.exp,
        )
    ]

    if refresh_token:
        try:
            ref_payload = decode_token(refresh_token)
            if (
                ref_payload.get("type") == "REFRESH"
                and int(ref_payload.get("sub", -1)) == current_user.id_usuario
            ):
                tokens_a_revocar.append(
                    (
                        str(ref_payload["jti"]),
                        current_user.id_usuario,
                        "REFRESH",
                        "LOGOUT_USUARIO",
                        int(ref_payload["exp"]),
                    )
                )
        except Exception:
            pass

    # Revoca ACCESS + REFRESH en una sola conexión y un solo commit
    revoke_tokens_batch(tokens_a_revocar)

    _schedule_audit(
        background_tasks,
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="LOGOUT",
        recurso_tipo="AUTH",
        recurso_id=current_user.id_usuario,
        resultado="EXITO",
        detalle={"jti": current_user.jti},
    )
