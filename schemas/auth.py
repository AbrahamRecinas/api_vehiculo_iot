from typing import Literal, Optional
from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    correo: str = Field(..., min_length=3, max_length=150)
    password: str = Field(..., min_length=1, max_length=72)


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
