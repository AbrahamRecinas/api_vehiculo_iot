from typing import Literal, Optional
from pydantic import BaseModel, Field

EstadoComercial = Literal["DISPONIBLE", "VENDIDO", "EXHIBICION", "INACTIVO"]


class VehiculoBase(BaseModel):
    nombre: str = Field(..., min_length=1, max_length=80)
    modelo: Optional[str] = Field(default=None, max_length=80)
    descripcion: Optional[str] = Field(default=None, max_length=255)
    microcontrolador: Optional[str] = Field(default=None, max_length=50)
    id_modelo: Optional[int] = Field(default=None, ge=1)
    numero_serie: Optional[str] = Field(default=None, max_length=64)
    estado_comercial: EstadoComercial = "DISPONIBLE"


class VehiculoUpdate(VehiculoBase):
    activo: bool = True


class AsignarPropietarioRequest(BaseModel):
    id_nuevo_propietario: Optional[int] = Field(default=None, ge=1)
    nuevo_estado_comercial: Optional[EstadoComercial] = None
    motivo: Optional[str] = Field(default="Asignación administrativa", max_length=255)


class ModoExhibicionRequest(BaseModel):
    habilitar: bool
    motivo: Optional[str] = Field(default=None, max_length=255)
