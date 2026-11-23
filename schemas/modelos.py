from typing import Any, Optional
from pydantic import BaseModel, Field


class ModeloCreate(BaseModel):
    codigo_modelo: str = Field(..., min_length=2, max_length=40)
    nombre_comercial: str = Field(..., min_length=2, max_length=100)
    descripcion: Optional[str] = Field(default=None, max_length=255)
    url_imagen: Optional[str] = Field(default=None, max_length=512)
    capacidades_json: Optional[Any] = None
    activo: bool = True


class ModeloUpdate(BaseModel):
    codigo_modelo: str = Field(..., min_length=2, max_length=40)
    nombre_comercial: str = Field(..., min_length=2, max_length=100)
    descripcion: Optional[str] = Field(default=None, max_length=255)
    url_imagen: Optional[str] = Field(default=None, max_length=512)
    capacidades_json: Optional[Any] = None
    activo: bool = True


class CapacidadCreate(BaseModel):
    codigo_fisico: int = Field(..., ge=1)
    nombre_base: str = Field(..., min_length=1, max_length=60)
    descripcion: Optional[str] = Field(default=None, max_length=255)
    permite_temporizado: bool = True
    permitido_invitado_default: bool = False
    activo: bool = True


class CapacidadUpdate(BaseModel):
    codigo_fisico: int = Field(..., ge=1)
    nombre_base: str = Field(..., min_length=1, max_length=60)
    descripcion: Optional[str] = Field(default=None, max_length=255)
    permite_temporizado: bool = True
    permitido_invitado_default: bool = False
    activo: bool = True
