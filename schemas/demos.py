from typing import Literal, Optional
from pydantic import BaseModel, Field, field_validator


class DemoBase(BaseModel):
    nombre: str = Field(..., min_length=1, max_length=80)
    descripcion: Optional[str] = Field(default=None, max_length=255)
    tipo: Optional[Literal["FABRICA", "PRIVADA"]] = None
    id_modelo: Optional[int] = Field(default=None, ge=1)


class DemoUpdate(BaseModel):
    nombre: str = Field(..., min_length=1, max_length=80)
    descripcion: Optional[str] = Field(default=None, max_length=255)
    activo: bool = True


class MovimientoDemoBase(BaseModel):
    id_comando: int = Field(..., ge=1)
    orden: int = Field(..., ge=1)
    duracion_ms: int = Field(..., ge=1, le=10000)
    pausa_ms: int = Field(default=0, ge=0, le=10000)


class ReordenarMovimientosRequest(BaseModel):
    orden_ids: list[int] = Field(..., min_length=1)

    @field_validator("orden_ids")
    @classmethod
    def validate_unique_positive(cls, v: list[int]) -> list[int]:
        if any(i < 1 for i in v):
            raise ValueError("Todos los IDs de movimientos deben ser enteros positivos.")
        if len(set(v)) != len(v):
            raise ValueError("La lista orden_ids no puede contener IDs duplicados.")
        return v


class DemoRequest(BaseModel):
    id_demo: int = Field(..., ge=1)
