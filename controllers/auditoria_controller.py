from typing import Optional

from fastapi import Depends, Query

from controllers.base import BaseController
from core.deps import require_roles
from services.auditoria_service import AuditoriaService, auditoria_service
from services.auth_service import CurrentUser


class AuditoriaController(BaseController):
    """Controlador OOP para consulta de eventos de auditoría y métricas del dashboard administrativo."""

    def __init__(self, auditoria_svc: Optional[AuditoriaService] = None) -> None:
        self._auditoria = auditoria_svc or auditoria_service
        super().__init__(prefix="/api", tags=["Auditoría y Dashboard (ADMIN)"])

    def _register_routes(self) -> None:
        @self._router.get("/auditoria/")
        def consultar_auditoria(
            fecha_desde: Optional[str] = Query(default=None, description="ISO date/datetime YYYY-MM-DD"),
            fecha_hasta: Optional[str] = Query(default=None, description="ISO date/datetime YYYY-MM-DD"),
            id_actor: Optional[int] = Query(default=None, ge=1),
            rol_actor: Optional[str] = Query(default=None),
            accion: Optional[str] = Query(default=None),
            recurso_tipo: Optional[str] = Query(default=None),
            resultado: Optional[str] = Query(default=None),
            limit: int = Query(default=50, ge=1, le=200),
            offset: int = Query(default=0, ge=0),
            current_user: CurrentUser = Depends(require_roles("ADMIN")),
        ):
            return self._auditoria.listar(
                fecha_desde=fecha_desde,
                fecha_hasta=fecha_hasta,
                id_actor=id_actor,
                rol_actor=rol_actor,
                accion=accion,
                recurso_tipo=recurso_tipo,
                resultado=resultado,
                limit=limit,
                offset=offset,
            )

        @self._router.get("/admin/dashboard")
        def obtener_dashboard_admin(
            current_user: CurrentUser = Depends(require_roles("ADMIN")),
        ):
            """Métricas agregadas reales desde RDS y estado vivo de canales de dispositivo."""
            return self._auditoria.obtener_dashboard()
