from typing import Callable, Optional
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from services.auditoria_service import auditoria_service
from services.auth_service import CurrentUser, auth_service

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> CurrentUser:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=401,
            detail="Autenticación requerida (Bearer token).",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return auth_service.validate_token_and_load_user(credentials.credentials, expected_type="ACCESS")


def get_optional_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> Optional[CurrentUser]:
    if credentials is None or not credentials.credentials:
        return None
    try:
        return auth_service.validate_token_and_load_user(credentials.credentials, expected_type="ACCESS")
    except HTTPException:
        return None


def require_roles(*allowed_roles: str) -> Callable[[CurrentUser], CurrentUser]:
    allowed = set(allowed_roles)

    def _checker(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.rol not in allowed:
            auditoria_service.registrar(
                id_actor=user.id_usuario,
                rol_actor=user.rol,
                accion="ACCESO_ROL_DENEGADO",
                recurso_tipo="RBAC",
                recurso_id=",".join(sorted(allowed)),
                resultado="DENEGADO",
                detalle={"rol_actual": user.rol, "roles_requeridos": sorted(allowed)},
            )
            raise HTTPException(
                status_code=403,
                detail="No tienes permisos suficientes para realizar esta operación.",
            )
        return user

    return _checker
