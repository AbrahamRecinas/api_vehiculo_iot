from typing import Optional

from fastapi import Depends, Query, Request

from controllers.base import BaseController
from core.deps import get_current_user, require_roles
from schemas.comandos import ComandoBase, ComandoUpdate, MovimientoRequest
from schemas.demos import DemoBase, DemoUpdate, MovimientoDemoBase, ReordenarMovimientosRequest
from schemas.vehiculos import (
    AsignarPropietarioRequest,
    ModoExhibicionRequest,
    VehiculoBase,
    VehiculoUpdate,
)
from services.auth_service import CurrentUser
from services.comando_service import ComandoService, comando_service
from services.demo_service import DemoService, demo_service
from services.vehiculo_service import VehiculoService, vehiculo_service


class VehiculoController(BaseController):
    """Controlador OOP para vehículos, movimientos individuales, comandos, demos y pasos de demo."""

    def __init__(
        self,
        vehiculo_svc: Optional[VehiculoService] = None,
        comando_svc: Optional[ComandoService] = None,
        demo_svc: Optional[DemoService] = None,
    ) -> None:
        self._vehiculo = vehiculo_svc or vehiculo_service
        self._comando = comando_svc or comando_service
        self._demo = demo_svc or demo_service
        super().__init__(prefix="/api/vehiculos", tags=["Vehículos, Comandos y Demos"])

    def _register_routes(self) -> None:
        # Historial y movimiento individual
        @self._router.get("/{id_vehiculo}/historial")
        def obtener_historial(
            id_vehiculo: int,
            current_user: CurrentUser = Depends(get_current_user),
        ):
            """Consulta el historial y devuelve COMO MÁXIMO los 10 movimientos más recientes."""
            return self._vehiculo.obtener_historial(id_vehiculo, current_user)

        @self._router.post("/{id_vehiculo}/movimiento", status_code=201)
        async def registrar_movimiento(
            id_vehiculo: int,
            req: MovimientoRequest,
            request: Request,
            current_user: CurrentUser = Depends(get_current_user),
        ):
            """
            Ejecuta un movimiento individual (manual continuo o temporizado):
            - Valida RBAC + BOLA + soporte/invitado + comando activo del vehículo.
            - Rate limiting 60 req/min por IP/usuario; DETENER (código físico 12) NUNCA se bloquea por seguridad física.
            - Si es DETENER (código físico 12), cancela cualquier DEMO activa con prioridad absoluta.
            - Registra el `id_comando` lógico en `historial_comandos` y emite el payload WSS congelado.
            """
            return await self._vehiculo.registrar_movimiento(id_vehiculo, req, request, current_user)

        # Vehículos CRUD + propiedad + exhibición + estado
        @self._router.get("/")
        def obtener_vehiculos(
            estado_comercial: Optional[str] = Query(default=None),
            id_modelo: Optional[int] = Query(default=None, ge=1),
            solo_activos: Optional[bool] = Query(default=None),
            current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
        ):
            return self._vehiculo.listar_vehiculos(
                current_user,
                estado_comercial=estado_comercial,
                id_modelo=id_modelo,
                solo_activos=solo_activos,
            )

        @self._router.get("/{id_vehiculo}")
        def obtener_vehiculo(
            id_vehiculo: int,
            current_user: CurrentUser = Depends(get_current_user),
        ):
            return self._vehiculo.obtener_vehiculo(id_vehiculo, current_user)

        @self._router.post("/", status_code=201)
        def crear_vehiculo(
            req: VehiculoBase,
            current_user: CurrentUser = Depends(require_roles("ADMIN")),
        ):
            return self._vehiculo.crear_vehiculo(req, current_user)

        @self._router.post("/{id_vehiculo}/actualizar")
        async def actualizar_vehiculo(
            id_vehiculo: int,
            req: VehiculoUpdate,
            current_user: CurrentUser = Depends(require_roles("ADMIN")),
        ):
            return await self._vehiculo.actualizar_vehiculo(id_vehiculo, req, current_user)

        @self._router.post("/{id_vehiculo}/eliminar")
        async def eliminar_vehiculo(
            id_vehiculo: int,
            current_user: CurrentUser = Depends(require_roles("ADMIN")),
        ):
            return await self._vehiculo.eliminar_vehiculo(id_vehiculo, current_user)

        @self._router.post("/{id_vehiculo}/asignar-propietario")
        async def asignar_propietario_vehiculo(
            id_vehiculo: int,
            req: AsignarPropietarioRequest,
            current_user: CurrentUser = Depends(require_roles("ADMIN")),
        ):
            """Asigna o reasigna el propietario de una unidad mediante `sp_asignar_propietario_vehiculo`."""
            return await self._vehiculo.asignar_propietario(id_vehiculo, req, current_user)

        @self._router.post("/{id_vehiculo}/modo-exhibicion")
        async def cambiar_modo_exhibicion_tienda(
            id_vehiculo: int,
            req: ModoExhibicionRequest,
            current_user: CurrentUser = Depends(require_roles("USUARIO")),
        ):
            """Permite a la tienda (USUARIO propietario) alternar una unidad propia entre VENDIDO y EXHIBICION."""
            return await self._vehiculo.cambiar_modo_exhibicion(id_vehiculo, req, current_user)

        @self._router.get("/{id_vehiculo}/propietarios-historial")
        def obtener_historial_propietarios(
            id_vehiculo: int,
            current_user: CurrentUser = Depends(require_roles("ADMIN")),
        ):
            return self._vehiculo.obtener_historial_propietarios(id_vehiculo)

        @self._router.get("/{id_vehiculo}/estado")
        def obtener_estado(
            id_vehiculo: int,
            current_user: CurrentUser = Depends(get_current_user),
        ):
            return self._vehiculo.obtener_estado(id_vehiculo, current_user)

        # Comandos
        @self._router.get("/{id_vehiculo}/comandos")
        def obtener_comandos(
            id_vehiculo: int,
            current_user: CurrentUser = Depends(get_current_user),
        ):
            return self._comando.listar_comandos(id_vehiculo, current_user)

        @self._router.post("/{id_vehiculo}/comandos", status_code=201)
        async def crear_comando(
            id_vehiculo: int,
            req: ComandoBase,
            current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
        ):
            return await self._comando.crear_comando(id_vehiculo, req, current_user)

        @self._router.post("/comandos/{id_comando}/actualizar")
        async def actualizar_comando(
            id_comando: int,
            req: ComandoUpdate,
            current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
        ):
            return await self._comando.actualizar_comando(id_comando, req, current_user)

        @self._router.post("/comandos/{id_comando}/eliminar")
        async def eliminar_comando(
            id_comando: int,
            current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
        ):
            return await self._comando.eliminar_comando(id_comando, current_user)

        # Demos
        @self._router.get("/{id_vehiculo}/demos")
        def obtener_demos(
            id_vehiculo: int,
            current_user: CurrentUser = Depends(get_current_user),
        ):
            return self._demo.listar_demos(id_vehiculo, current_user)

        @self._router.post("/{id_vehiculo}/demos", status_code=201)
        async def crear_demo(
            id_vehiculo: int,
            req: DemoBase,
            current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
        ):
            return await self._demo.crear_demo(id_vehiculo, req, current_user)

        @self._router.post("/demos/{id_demo}/actualizar")
        async def actualizar_demo(
            id_demo: int,
            req: DemoUpdate,
            current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
        ):
            return await self._demo.actualizar_demo(id_demo, req, current_user)

        @self._router.post("/demos/{id_demo}/eliminar")
        async def eliminar_demo(
            id_demo: int,
            current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
        ):
            return await self._demo.eliminar_demo(id_demo, current_user)

        # Movimientos de demo
        @self._router.get("/demos/{id_demo}/movimientos")
        def obtener_movimientos_demo_http(
            id_demo: int,
            current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
        ):
            return self._demo.listar_movimientos(id_demo, current_user)

        @self._router.post("/demos/{id_demo}/movimientos", status_code=201)
        def agregar_movimiento_demo(
            id_demo: int,
            req: MovimientoDemoBase,
            current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
        ):
            return self._demo.agregar_movimiento(id_demo, req, current_user)

        @self._router.post("/demos/{id_demo}/movimientos/reordenar")
        def reordenar_movimientos_demo(
            id_demo: int,
            req: ReordenarMovimientosRequest,
            current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
        ):
            """Reordena atómicamente pasos de una demo con desplazamiento positivo (+10000) evitando colisiones."""
            return self._demo.reordenar_movimientos(id_demo, req.orden_ids, current_user)

        @self._router.post("/movimientos_demo/{id_demo_movimiento}/actualizar")
        def actualizar_movimiento_demo(
            id_demo_movimiento: int,
            req: MovimientoDemoBase,
            current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
        ):
            return self._demo.actualizar_movimiento(id_demo_movimiento, req, current_user)

        @self._router.post("/movimientos_demo/{id_demo_movimiento}/eliminar")
        def eliminar_movimiento_demo(
            id_demo_movimiento: int,
            current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
        ):
            return self._demo.eliminar_movimiento(id_demo_movimiento, current_user)
