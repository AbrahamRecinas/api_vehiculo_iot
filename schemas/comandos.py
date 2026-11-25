from typing import Optional
from pydantic import BaseModel, Field, field_validator


class ComandoBase(BaseModel):
    nombre: str = Field(..., min_length=1, max_length=60)
    codigo: Optional[int] = Field(default=None, ge=1)
    descripcion: Optional[str] = Field(default=None, max_length=255)
    codigo_fisico: Optional[int] = Field(default=None, ge=1)
    duracion_ms: Optional[int] = Field(default=None, ge=1, le=10000)
    permitido_invitado: bool = False

    @field_validator("duracion_ms", mode="before")
    @classmethod
    def normalize_zero_duration(cls, v):
        if v == 0 or v == "":
            return None
        return v


class ComandoUpdate(ComandoBase):
    activo: bool = True


class MovimientoRequest(BaseModel):
    id_comando: int = Field(..., ge=1)
    es_emergencia: bool = False
