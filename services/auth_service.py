from dataclasses import dataclass
import secrets
from typing import Any, Optional

from fastapi import BackgroundTasks, HTTPException
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
import jwt

from core.config import settings
from core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from repositories.base import BaseRepository
from repositories.invitado_repository import InvitadoRepository
from repositories.usuario_repository import UsuarioRepository
from services.auditoria_service import AuditoriaService, auditoria_service
from services.base import BaseService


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


class AuthService(BaseService):
    """Servicio de dominio de autenticación, emisión/validación JWT, Google Sign-In y revocación."""

    def __init__(
        self,
        usuario_repo: Optional[UsuarioRepository] = None,
        invitado_repo: Optional[InvitadoRepository] = None,
        auditoria: Optional[AuditoriaService] = None,
    ) -> None:
        super().__init__(auditoria_service=auditoria or auditoria_service)
        self._usuario_repo = usuario_repo or UsuarioRepository()
        self._invitado_repo = invitado_repo or InvitadoRepository()

    @property
    def nombre_servicio(self) -> str:
        return "auth_service"

    def _schedule_audit(
        self,
        background_tasks: Optional[BackgroundTasks],
        **kwargs: Any,
    ) -> None:
        if background_tasks is not None:
            background_tasks.add_task(self._auditoria.registrar, **kwargs)
        else:
            self._auditoria.registrar(**kwargs)

    @staticmethod
    def _issue_session_payload(user: dict[str, Any]) -> dict[str, Any]:
        uid = int(user["id_usuario"])
        rol = str(user["rol"])
        tv = int(user.get("token_version") or 1)

        if rol == "INVITADO":
            access_token, _, _ = create_access_token(
                id_usuario=uid,
                rol="INVITADO",
                token_version=tv,
                expires_seconds=1800,
            )
            return {
                "access_token": access_token,
                "refresh_token": None,
                "token_type": "bearer",
                "expires_in": 1800,
                "usuario": {
                    "id_usuario": uid,
                    "nombre": user["nombre"],
                    "correo": user["correo"],
                    "rol": "INVITADO",
                    "activo": bool(user["activo"]),
                },
            }

        access_token, _, _ = create_access_token(id_usuario=uid, rol=rol, token_version=tv)
        refresh_token, _, _ = create_refresh_token(id_usuario=uid, rol=rol, token_version=tv)
        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "expires_in": settings.JWT_ACCESS_EXPIRE_MINUTES * 60,
            "usuario": {
                "id_usuario": uid,
                "nombre": user["nombre"],
                "correo": user["correo"],
                "rol": rol,
                "activo": bool(user["activo"]),
            },
        }

    def get_providers(self) -> dict[str, Any]:
        cid = settings.GOOGLE_CLIENT_ID
        return {
            "google_enabled": bool(cid),
            "google_client_id": cid or None,
        }

    def is_token_revoked(self, jti: str) -> bool:
        return self._usuario_repo.esta_token_revocado(jti)

    def revoke_token(
        self,
        *,
        jti: str,
        id_usuario: int,
        tipo_token: str,
        motivo: str,
        exp_timestamp: int,
    ) -> None:
        self._usuario_repo.revocar_token(
            jti=jti,
            id_usuario=id_usuario,
            tipo_token=tipo_token,
            motivo=motivo,
            exp_timestamp=exp_timestamp,
        )

    def revoke_tokens_batch(self, entries: list[tuple[str, int, str, str, int]]) -> None:
        self._usuario_repo.revocar_tokens_lote(entries)

    def authenticate_user(
        self,
        correo: str,
        password: str,
        *,
        background_tasks: Optional[BackgroundTasks] = None,
    ) -> dict[str, Any]:
        correo_norm = correo.strip().lower()
        user = self._usuario_repo.obtener_por_correo_auth(correo_norm)

        if not user or not verify_password(password, user["password_hash"]):
            self._auditoria.registrar(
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
            self._auditoria.registrar(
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
            self._schedule_audit(
                background_tasks,
                id_actor=int(user["id_usuario"]),
                rol_actor="INVITADO",
                accion="LOGIN",
                recurso_tipo="AUTH",
                recurso_id=int(user["id_usuario"]),
                resultado="EXITO",
                detalle={"correo": user["correo"], "alcance": "catalogo_exhibicion"},
            )
            return self._issue_session_payload(user)

        self._schedule_audit(
            background_tasks,
            id_actor=int(user["id_usuario"]),
            rol_actor=user["rol"],
            accion="LOGIN",
            recurso_tipo="AUTH",
            recurso_id=int(user["id_usuario"]),
            resultado="EXITO",
            detalle={"correo": user["correo"]},
        )
        return self._issue_session_payload(user)

    def register_public_user(
        self,
        nombre: str,
        correo: str,
        password: str,
        *,
        background_tasks: Optional[BackgroundTasks] = None,
    ) -> dict[str, Any]:
        nombre_limpio = nombre.strip()
        correo_norm = correo.strip().lower()
        if len(nombre_limpio) < 2:
            raise HTTPException(status_code=422, detail="El nombre debe tener al menos 2 caracteres.")

        existente = self._usuario_repo.obtener_por_correo_publico(correo_norm)
        if existente:
            raise HTTPException(
                status_code=409,
                detail="Ya existe una cuenta registrada con ese correo electrónico.",
            )

        pwd_hash = hash_password(password)
        try:
            nuevo_id = self._usuario_repo.crear_con_token_version(
                nombre=nombre_limpio,
                correo_norm=correo_norm,
                password_hash=pwd_hash,
                rol="USUARIO",
                activo=True,
                token_version=1,
            )
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        user_row = {
            "id_usuario": int(nuevo_id),
            "nombre": nombre_limpio,
            "correo": correo_norm,
            "rol": "USUARIO",
            "activo": True,
            "token_version": 1,
        }
        self._schedule_audit(
            background_tasks,
            id_actor=int(nuevo_id),
            rol_actor="USUARIO",
            accion="REGISTRO_USUARIO",
            recurso_tipo="AUTH",
            recurso_id=int(nuevo_id),
            resultado="EXITO",
            detalle={"correo": correo_norm, "origen": "registro_publico"},
        )
        return self._issue_session_payload(user_row)

    @staticmethod
    def verify_google_id_token(credential: str) -> dict[str, Any]:
        client_id = settings.GOOGLE_CLIENT_ID
        if not client_id:
            raise HTTPException(
                status_code=503,
                detail="El inicio de sesión con Google no está configurado en este servidor.",
            )

        try:
            idinfo = google_id_token.verify_oauth2_token(
                credential,
                google_requests.Request(),
                client_id,
            )
        except Exception:
            raise HTTPException(
                status_code=401,
                detail="Token de Google inválido, expirado o manipulado.",
            )

        if not isinstance(idinfo, dict):
            raise HTTPException(status_code=401, detail="Token de Google inválido.")

        if idinfo.get("aud") != client_id:
            raise HTTPException(status_code=401, detail="El token de Google no corresponde a esta aplicación.")

        if idinfo.get("email_verified") is not True:
            raise HTTPException(status_code=401, detail="La cuenta de Google no tiene el correo verificado.")

        email = str(idinfo.get("email") or "").strip().lower()
        if not email:
            raise HTTPException(status_code=401, detail="El token de Google no incluye un correo válido.")

        return {
            "email": email,
            "name": str(idinfo.get("name") or email.split("@")[0]).strip()[:100],
            "sub": str(idinfo.get("sub") or ""),
        }

    def authenticate_google_user(
        self,
        credential: str,
        *,
        background_tasks: Optional[BackgroundTasks] = None,
    ) -> dict[str, Any]:
        ginfo = self.verify_google_id_token(credential)
        correo_norm = ginfo["email"]
        nombre_google = ginfo["name"] or correo_norm.split("@")[0]

        user = self._usuario_repo.obtener_por_correo_publico(correo_norm)
        if not user:
            pwd_hash = hash_password(secrets.token_urlsafe(32))
            try:
                nuevo_id = self._usuario_repo.crear_con_token_version(
                    nombre=nombre_google,
                    correo_norm=correo_norm,
                    password_hash=pwd_hash,
                    rol="USUARIO",
                    activo=True,
                    token_version=1,
                )
            except Exception as exc:
                raise BaseRepository.translate_mysql_error(exc)

            user_row = {
                "id_usuario": int(nuevo_id),
                "nombre": nombre_google,
                "correo": correo_norm,
                "rol": "USUARIO",
                "activo": True,
                "token_version": 1,
            }
            self._schedule_audit(
                background_tasks,
                id_actor=int(nuevo_id),
                rol_actor="USUARIO",
                accion="REGISTRO_GOOGLE",
                recurso_tipo="AUTH",
                recurso_id=int(nuevo_id),
                resultado="EXITO",
                detalle={"correo": correo_norm, "proveedor": "google"},
            )
            return self._issue_session_payload(user_row)

        if not bool(user["activo"]):
            self._auditoria.registrar(
                id_actor=int(user["id_usuario"]),
                rol_actor=str(user["rol"]),
                accion="LOGIN_GOOGLE",
                recurso_tipo="AUTH",
                recurso_id=int(user["id_usuario"]),
                resultado="DENEGADO",
                detalle={"correo": correo_norm, "motivo": "usuario_inactivo"},
            )
            raise HTTPException(
                status_code=403,
                detail="La cuenta de usuario está desactivada.",
            )

        self._schedule_audit(
            background_tasks,
            id_actor=int(user["id_usuario"]),
            rol_actor=str(user["rol"]),
            accion="LOGIN_GOOGLE",
            recurso_tipo="AUTH",
            recurso_id=int(user["id_usuario"]),
            resultado="EXITO",
            detalle={"correo": correo_norm, "proveedor": "google"},
        )
        return self._issue_session_payload(user)

    def validate_token_and_load_user(self, token: str, *, expected_type: str = "ACCESS") -> CurrentUser:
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

        user = self._usuario_repo.validar_token_usuario(jti, user_id)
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
            sesion = self._invitado_repo.obtener_sesion_para_validacion(int(id_sesion))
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

    def refresh_access_token(self, refresh_token: str) -> dict[str, Any]:
        user = self.validate_token_and_load_user(refresh_token, expected_type="REFRESH")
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
        self,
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

        self.revoke_tokens_batch(tokens_a_revocar)
        self._schedule_audit(
            background_tasks,
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="LOGOUT",
            recurso_tipo="AUTH",
            recurso_id=current_user.id_usuario,
            resultado="EXITO",
            detalle={"jti": current_user.jti},
        )


auth_service = AuthService()


def is_token_revoked(jti: str) -> bool:
    return auth_service.is_token_revoked(jti)


def revoke_token(**kwargs: Any) -> None:
    auth_service.revoke_token(**kwargs)


def revoke_tokens_batch(entries: list[tuple[str, int, str, str, int]]) -> None:
    auth_service.revoke_tokens_batch(entries)


def authenticate_user(correo: str, password: str, *, background_tasks: Optional[BackgroundTasks] = None):
    return auth_service.authenticate_user(correo, password, background_tasks=background_tasks)


def register_public_user(
    nombre: str,
    correo: str,
    password: str,
    *,
    background_tasks: Optional[BackgroundTasks] = None,
):
    return auth_service.register_public_user(nombre, correo, password, background_tasks=background_tasks)


def verify_google_id_token(credential: str):
    return auth_service.verify_google_id_token(credential)


def authenticate_google_user(credential: str, *, background_tasks: Optional[BackgroundTasks] = None):
    return auth_service.authenticate_google_user(credential, background_tasks=background_tasks)


def validate_token_and_load_user(token: str, *, expected_type: str = "ACCESS") -> CurrentUser:
    return auth_service.validate_token_and_load_user(token, expected_type=expected_type)


def refresh_access_token(refresh_token: str):
    return auth_service.refresh_access_token(refresh_token)


def logout_user(
    current_user: CurrentUser,
    refresh_token: Optional[str] = None,
    *,
    background_tasks: Optional[BackgroundTasks] = None,
) -> None:
    auth_service.logout_user(current_user, refresh_token, background_tasks=background_tasks)
