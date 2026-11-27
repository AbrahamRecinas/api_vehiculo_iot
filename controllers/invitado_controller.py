from typing import Optional

from fastapi import Depends

from controllers.base import BaseController
from core.deps import get_optional_user, require_roles
from core.rate_limit import rate_limit_by_ip
from schemas.invitados import SesionInvitadoCreate
from services.auth_service import CurrentUser
from services.invitado_service import InvitadoService, invitado_service


class InvitadoController(BaseController):
    """Controlador OOP para catálogo público de exhibición y sesiones exclusivas de invitado."""

    def __init__(self, invitado_svc: Optional[InvitadoService] = None) -> None:
        self._invitado = invitado_svc or invitado_service
        super().__init__(prefix="/api", tags=["Catálogo Público e Invitados"])

    def _register_routes(self) -> None:
        @self._router.get("/public/modelos")
        def catalogo_publico_modelos():
            """Catálogo público de modelos activos (sin datos privados ni inventario de compradores)."""
            return self._invitado.catalogo_publico_modelos()

        @self._router.get("/public/exhibicion")
        def catalogo_publico_exhibicion():
            """
            Lista unidades activas en estado EXHIBICION y su disponibilidad real para prueba exclusiva,
            sin exponer datos de compradores ni unidades DISPONIBLE/VENDIDO/INACTIVO.
            """
            return self._invitado.catalogo_publico_exhibicion()

        @self._router.post(
            "/invitados/sesiones",
            status_code=201,
            dependencies=[Depends(rate_limit_by_ip("invitado_sesiones", max_requests=10, window_seconds=60))],
        )
        def solicitar_sesion_invitado(
            req: SesionInvitadoCreate,
            current_user: Optional[CurrentUser] = Depends(get_optional_user),
        ):
            """
            Reserva de forma exclusiva una unidad en EXHIBICION mediante `sp_iniciar_sesion_invitado`.
            Mapea colisión en `uq_sesion_activa_por_vehiculo` (MySQL 1062) y SQLSTATE 45000 a HTTP 409 Conflict.
            """
            return self._invitado.iniciar_sesion_invitado(
                id_vehiculo=req.id_vehiculo,
                duracion_limite_seg=req.duracion_limite_seg,
                identificador_invitado=req.identificador_invitado,
                current_user=current_user,
            )

        @self._router.get("/invitados/sesiones/actual")
        def obtener_sesion_invitado_actual(
            current_user: CurrentUser = Depends(require_roles("INVITADO")),
        ):
            return self._invitado.obtener_sesion_actual(current_user)

        @self._router.post("/invitados/sesiones/cerrar")
        async def cerrar_sesion_invitado_actual(
            current_user: CurrentUser = Depends(require_roles("INVITADO")),
        ):
            """Emite DETENER (12), cierra la sesión exclusiva en RDS y revoca el token del invitado."""
            return await self._invitado.cerrar_sesion_actual(current_user)

        @self._router.post("/invitados/sesiones/{id_sesion}/cancelar")
        async def cancelar_sesion_invitado_admin(
            id_sesion: int,
            current_user: CurrentUser = Depends(require_roles("ADMIN")),
        ):
            """Permite al administrador cancelar una sesión de invitado activa y detener la unidad."""
            return await self._invitado.cancelar_sesion_admin(id_sesion, current_user)
