from typing import Optional
from pydantic import BaseModel, Field


class SesionInvitadoCreate(BaseModel):
    id_vehiculo: int = Field(..., ge=1)
    duracion_limite_seg: int = Field(default=300, ge=30, le=3600)
    identificador_invitado: Optional[str] = Field(default=None, min_length=1, max_length=64)
