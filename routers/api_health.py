from datetime import datetime, timezone
from fastapi import APIRouter

from database import ping_rds

router = APIRouter(prefix="/api", tags=["Salud y Diagnóstico"])


@router.get("/health")
def health_check():
    """
    Endpoint público de diagnóstico independiente:
    - Confirma disponibilidad de la API FastAPI en AWS.
    - Verifica disponibilidad real de Amazon RDS mediante SELECT 1 desde backend.
    """
    rds_info = ping_rds()
    return {
        "status": "ok" if rds_info["status"] == "online" else "degraded",
        "api": "online",
        "rds": rds_info,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
