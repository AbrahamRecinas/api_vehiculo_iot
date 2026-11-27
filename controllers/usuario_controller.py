from typing import Optional

from fastapi import Depends

from controllers.base import BaseController
from core.deps import require_roles
from schemas.usuarios import UsuarioCreate, UsuarioUpdate
from services.auth_service import CurrentUser
from services.usuario_service import UsuarioService, usuario_service


class UsuarioController(BaseController):
    """Controlador OOP para gestión de usuarios, clientes y cuentas del sistema (ADMIN)."""

    def __init__(self, usuario_svc: Optional[UsuarioService] = None) -> None:
        self._usuario = usuario_svc or usuario_service
        super().__init__(prefix="/api/usuarios", tags=["Usuarios y Clientes (ADMIN)"])

    def _register_routes(self) -> None:
        @self._router.get("/")
        def listar_usuarios(current_user: CurrentUser = Depends(require_roles("ADMIN"))):
            return self._usuario.listar_usuarios()

        @self._router.get("/{id_usuario}")
        def obtener_usuario(id_usuario: int, current_user: CurrentUser = Depends(require_roles("ADMIN"))):
            return self._usuario.obtener_usuario(id_usuario)

        @self._router.post("/", status_code=201)
        def crear_usuario(
            req: UsuarioCreate,
            current_user: CurrentUser = Depends(require_roles("ADMIN")),
        ):
            return self._usuario.crear_usuario(req, current_user)

        @self._router.post("/{id_usuario}/actualizar")
        async def actualizar_usuario(
            id_usuario: int,
            req: UsuarioUpdate,
            current_user: CurrentUser = Depends(require_roles("ADMIN")),
        ):
            return await self._usuario.actualizar_usuario(id_usuario, req, current_user)

        @self._router.post("/{id_usuario}/desactivar")
        async def desactivar_usuario(
            id_usuario: int,
            current_user: CurrentUser = Depends(require_roles("ADMIN")),
        ):
            return await self._usuario.desactivar_usuario(id_usuario, current_user)
