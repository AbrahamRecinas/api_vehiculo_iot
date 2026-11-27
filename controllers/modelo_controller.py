from typing import Optional

from fastapi import Depends

from controllers.base import BaseController
from core.deps import get_current_user, require_roles
from schemas.modelos import CapacidadCreate, CapacidadUpdate, ModeloCreate, ModeloUpdate
from services.auth_service import CurrentUser
from services.modelo_service import ModeloService, modelo_service


class ModeloController(BaseController):
    """Controlador OOP para catálogo de modelos y capacidades físicas de fábrica."""

    def __init__(self, modelo_svc: Optional[ModeloService] = None) -> None:
        self._modelo = modelo_svc or modelo_service
        super().__init__(prefix="/api/modelos", tags=["Modelos y Capacidades"])

    def _register_routes(self) -> None:
        @self._router.get("/")
        def listar_modelos(current_user: CurrentUser = Depends(get_current_user)):
            return self._modelo.listar_modelos(current_user)

        @self._router.get("/{id_modelo}")
        def obtener_modelo(id_modelo: int, current_user: CurrentUser = Depends(get_current_user)):
            return self._modelo.obtener_modelo(id_modelo, current_user)

        @self._router.post("/", status_code=201)
        def crear_modelo(
            req: ModeloCreate,
            current_user: CurrentUser = Depends(require_roles("ADMIN")),
        ):
            return self._modelo.crear_modelo(req, current_user)

        @self._router.post("/{id_modelo}/actualizar")
        def actualizar_modelo(
            id_modelo: int,
            req: ModeloUpdate,
            current_user: CurrentUser = Depends(require_roles("ADMIN")),
        ):
            return self._modelo.actualizar_modelo(id_modelo, req, current_user)

        @self._router.post("/{id_modelo}/eliminar")
        def eliminar_modelo(
            id_modelo: int,
            current_user: CurrentUser = Depends(require_roles("ADMIN")),
        ):
            return self._modelo.eliminar_modelo(id_modelo, current_user)

        @self._router.get("/{id_modelo}/capacidades")
        def listar_capacidades_modelo(
            id_modelo: int,
            current_user: CurrentUser = Depends(get_current_user),
        ):
            return self._modelo.listar_capacidades(id_modelo, current_user)

        @self._router.post("/{id_modelo}/capacidades", status_code=201)
        async def crear_capacidad(
            id_modelo: int,
            req: CapacidadCreate,
            current_user: CurrentUser = Depends(require_roles("ADMIN")),
        ):
            return await self._modelo.crear_capacidad(id_modelo, req, current_user)

        @self._router.post("/capacidades/{id_capacidad}/actualizar")
        async def actualizar_capacidad(
            id_capacidad: int,
            req: CapacidadUpdate,
            current_user: CurrentUser = Depends(require_roles("ADMIN")),
        ):
            return await self._modelo.actualizar_capacidad(id_capacidad, req, current_user)

        @self._router.post("/capacidades/{id_capacidad}/eliminar")
        async def eliminar_capacidad(
            id_capacidad: int,
            current_user: CurrentUser = Depends(require_roles("ADMIN")),
        ):
            return await self._modelo.eliminar_capacidad(id_capacidad, current_user)
