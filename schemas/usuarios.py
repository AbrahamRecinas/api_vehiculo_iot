from typing import Literal, Optional
from pydantic import BaseModel, Field

RolUsuario = Literal["ADMIN", "USUARIO", "INVITADO"]


class UsuarioCreate(BaseModel):
    nombre: str = Field(..., min_length=2, max_length=100)
    correo: str = Field(..., min_length=3, max_length=150)
    password: str = Field(..., min_length=8, max_length=72)
    rol: RolUsuario = "USUARIO"
    activo: bool = True


class UsuarioUpdate(BaseModel):
    nombre: str = Field(..., min_length=2, max_length=100)
    correo: str = Field(..., min_length=3, max_length=150)
    rol: RolUsuario
    activo: bool = True
    password: Optional[str] = Field(default=None, min_length=8, max_length=72)
