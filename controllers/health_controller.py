from datetime import datetime, timezone

from controllers.base import BaseController
from database import ping_rds


class HealthController(BaseController):
    """Controlador OOP de salud y diagnóstico del sistema (`/api/health`)."""

    def __init__(self, ping_fn=ping_rds) -> None:
        self._ping_fn = ping_fn
        super().__init__(prefix="/api", tags=["Salud y Diagnóstico"])

    def _register_routes(self) -> None:
        @self._router.get("/health")
        def health_check():
            """
            Endpoint público de diagnóstico independiente:
            - Confirma disponibilidad de la API FastAPI en AWS.
            - Verifica disponibilidad real de Amazon RDS mediante SELECT 1 desde backend.
            """
            rds_info = self._ping_fn()
            return {
                "status": "ok" if rds_info["status"] == "online" else "degraded",
                "api": "online",
                "rds": rds_info,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
