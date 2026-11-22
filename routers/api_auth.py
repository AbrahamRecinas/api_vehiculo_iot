from typing import Optional
from fastapi import APIRouter, BackgroundTasks, Body, Depends

from core.deps import get_current_user
from schemas.auth import LoginRequest, LogoutRequest, RefreshRequest, TokenResponse
from services import auth_service, authz_service
from services.auth_service import CurrentUser

router = APIRouter(prefix="/api/auth", tags=["Autenticación"])


@router.post("/login", response_model=TokenResponse)
def login(req: LoginRequest, background_tasks: BackgroundTasks):
    """Autentica a un usuario (ADMIN, USUARIO o INVITADO) mediante bcrypt y emite JWT."""
    return auth_service.authenticate_user(req.correo, req.password, background_tasks=background_tasks)


@router.post("/refresh")
def refresh(req: RefreshRequest):
    """Emite un nuevo access_token validando que el refresh_token no esté revocado ni vencido."""
    return auth_service.refresh_access_token(req.refresh_token)


@router.post("/logout")
def logout(
    background_tasks: BackgroundTasks,
    req: Optional[LogoutRequest] = Body(default=None),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Revoca ACCESS y REFRESH en una sola transacción y audita en segundo plano."""
    auth_service.logout_user(
        current_user,
        req.refresh_token if req else None,
        background_tasks=background_tasks,
    )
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
