from typing import Optional
from fastapi import APIRouter, Body, Depends

from core.deps import get_current_user
from schemas.auth import LoginRequest, LogoutRequest, RefreshRequest, TokenResponse
from services import auth_service, authz_service
from services.auth_service import CurrentUser

router = APIRouter(prefix="/api/auth", tags=["Autenticación"])


@router.post("/login", response_model=TokenResponse)
def login(req: LoginRequest):
    """Autentica a un usuario (ADMIN o USUARIO) mediante bcrypt y emite JWT con jti y token_version."""
    return auth_service.authenticate_user(req.correo, req.password)


@router.post("/refresh")
def refresh(req: RefreshRequest):
    """Emite un nuevo access_token validando que el refresh_token no esté revocado ni vencido."""
    return auth_service.refresh_access_token(req.refresh_token)


@router.post("/logout")
def logout(
    req: Optional[LogoutRequest] = Body(default=None),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Revoca el token actual (y refresh_token opcional) registrándolo en `tokens_revocados`."""
    auth_service.logout_user(current_user, req.refresh_token if req else None)
    return {"mensaje": "Sesión cerrada y token revocado correctamente."}


@router.get("/me")
def me(current_user: CurrentUser = Depends(get_current_user)):
    """Devuelve el perfil verificado del usuario autenticado desde el JWT y RDS."""
    resp = {
        "id_usuario": current_user.id_usuario,
        "nombre": current_user.nombre,
        "correo": current_user.correo,
        "rol": current_user.rol,
        "activo": current_user.activo,
    }
    if current_user.rol == "INVITADO" and current_user.id_sesion_invitado:
        resp["sesion_invitado"] = authz_service.get_active_guest_session(
            current_user.id_sesion_invitado
        )
    return resp
