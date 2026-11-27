from typing import Optional

from fastapi import Depends

from controllers.base import BaseController
from core.deps import require_roles
from schemas.soporte import SoporteOtorgarRequest
from services.auth_service import CurrentUser
from services.soporte_service import SoporteService, soporte_service


class SoporteController(BaseController):
    """Controlador OOP para autorizaciones temporales de soporte técnico."""

    def __init__(self, soporte_svc: Optional[SoporteService] = None) -> None:
        self._soporte = soporte_svc or soporte_service
        super().__init__(prefix="/api", tags=["Autorizaciones de Soporte"])

    def _register_routes(self) -> None:
        @self._router.get("/vehiculos/{id_vehiculo}/soporte")
        def listar_autorizaciones_soporte(
            id_vehiculo: int,
            current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
        ):
            return self._soporte.listar_autorizaciones(id_vehiculo, current_user)

        @self._router.post("/vehiculos/{id_vehiculo}/soporte/otorgar", status_code=201)
        def otorgar_autorizacion_soporte(
            id_vehiculo: int,
            req: SoporteOtorgarRequest,
            current_user: CurrentUser = Depends(require_roles("USUARIO")),
        ):
            return self._soporte.otorgar_autorizacion(id_vehiculo, req, current_user)

        @self._router.post("/soporte/{id_autorizacion}/revocar")
        async def revocar_autorizacion_soporte(
            id_autorizacion: int,
            current_user: CurrentUser = Depends(require_roles("USUARIO")),
        ):
            return await self._soporte.revocar_autorizacion(id_autorizacion, current_user)
