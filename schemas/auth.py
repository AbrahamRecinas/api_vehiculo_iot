from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    correo: str = Field(..., min_length=3, max_length=150)
    password: str = Field(..., min_length=1, max_length=72)


class RegisterRequest(BaseModel):
    """Registro público de compradores: ignora cualquier campo extra (ej. rol)."""

    model_config = ConfigDict(extra="ignore")

    nombre: str = Field(..., min_length=2, max_length=100)
    correo: str = Field(..., min_length=5, max_length=150, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(..., min_length=8, max_length=72)


class GoogleLoginRequest(BaseModel):
    credential: str = Field(..., min_length=20)


class AuthProvidersResponse(BaseModel):
    google_enabled: bool
    google_client_id: Optional[str] = None


class RefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=10)


class LogoutRequest(BaseModel):
    refresh_token: Optional[str] = None


class UsuarioPublico(BaseModel):
    id_usuario: int
    nombre: str
    correo: str
    rol: Literal["ADMIN", "USUARIO", "INVITADO"]
    activo: bool = True


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: Optional[str] = None
    token_type: str = "bearer"
    expires_in: int
    usuario: UsuarioPublico
