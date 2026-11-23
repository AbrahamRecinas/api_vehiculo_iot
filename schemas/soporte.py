from typing import Optional
from pydantic import BaseModel, Field


class SoporteOtorgarRequest(BaseModel):
    motivo: str = Field(..., min_length=3, max_length=255)
    duracion_minutos: int = Field(default=30, ge=1, le=1440)
    id_admin_autorizado: Optional[int] = Field(default=None, ge=1)
