import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from controllers import (
    AuditoriaController,
    AuthController,
    BaseController,
    HealthController,
    InvitadoController,
    ModeloController,
    SoporteController,
    UsuarioController,
    VehiculoController,
    WebSocketController,
)
from core.config import settings
from core.exceptions import AppDomainException
from repositories import (
    AuditoriaRepository,
    ComandoRepository,
    DemoRepository,
    InvitadoRepository,
    ModeloRepository,
    SoporteRepository,
    UsuarioRepository,
    VehiculoRepository,
)
from services import (
    AuditoriaService,
    AuthService,
    AuthzService,
    ComandoService,
    DemoService,
    InvitadoService,
    ModeloService,
    SoporteService,
    UsuarioService,
    VehiculoService,
)
from ws_manager import ConnectionManager, manager


class GruaIoTApplication:
    """
    Ensamblador orientado a objetos de la aplicación FastAPI.
    Construye e inyecta repositorios -> servicios -> controladores, configura
    CORS, el manejador polimórfico de `AppDomainException` y el ciclo de vida.
    """

    def __init__(self, ws_manager: ConnectionManager = manager) -> None:
        self._ws_manager = ws_manager
        self._repositories = self._build_repositories()
        self._services = self._build_services()
        self._controllers: list[BaseController] = self._build_controllers()
        self._app = self._create_app()

    @property
    def app(self) -> FastAPI:
        return self._app

    @property
    def controllers(self) -> list[BaseController]:
        return list(self._controllers)

    @property
    def services(self) -> dict[str, object]:
        return dict(self._services)

    def _build_repositories(self) -> dict[str, object]:
        return {
            "vehiculos": VehiculoRepository(),
            "modelos": ModeloRepository(),
            "comandos": ComandoRepository(),
            "demos": DemoRepository(),
            "usuarios": UsuarioRepository(),
            "soporte": SoporteRepository(),
            "auditoria": AuditoriaRepository(),
            "invitados": InvitadoRepository(),
        }

    def _build_services(self) -> dict[str, object]:
        r = self._repositories
        auditoria_svc = AuditoriaService(repo=r["auditoria"], ws_manager=self._ws_manager)
        auth_svc = AuthService(
            usuario_repo=r["usuarios"],
            invitado_repo=r["invitados"],
            auditoria=auditoria_svc,
        )
        authz_svc = AuthzService(
            vehiculo_repo=r["vehiculos"],
            modelo_repo=r["modelos"],
            comando_repo=r["comandos"],
            demo_repo=r["demos"],
            soporte_repo=r["soporte"],
            invitado_repo=r["invitados"],
            auditoria=auditoria_svc,
        )
        invitado_svc = InvitadoService(
            invitado_repo=r["invitados"],
            modelo_repo=r["modelos"],
            vehiculo_repo=r["vehiculos"],
            comando_repo=r["comandos"],
            usuario_repo=r["usuarios"],
            auth_svc=auth_svc,
            authz_svc=authz_svc,
            auditoria=auditoria_svc,
            ws_manager=self._ws_manager,
        )
        demo_svc = DemoService(
            demo_repo=r["demos"],
            vehiculo_repo=r["vehiculos"],
            comando_repo=r["comandos"],
            authz_svc=authz_svc,
            invitado_svc=invitado_svc,
            auditoria=auditoria_svc,
            ws_manager=self._ws_manager,
        )
        comando_svc = ComandoService(
            comando_repo=r["comandos"],
            vehiculo_repo=r["vehiculos"],
            authz_svc=authz_svc,
            invitado_svc=invitado_svc,
            auditoria=auditoria_svc,
            ws_manager=self._ws_manager,
        )
        vehiculo_svc = VehiculoService(
            vehiculo_repo=r["vehiculos"],
            modelo_repo=r["modelos"],
            comando_repo=r["comandos"],
            usuario_repo=r["usuarios"],
            soporte_repo=r["soporte"],
            authz_svc=authz_svc,
            invitado_svc=invitado_svc,
            demo_svc=demo_svc,
            auditoria=auditoria_svc,
            ws_manager=self._ws_manager,
        )
        modelo_svc = ModeloService(
            modelo_repo=r["modelos"],
            vehiculo_repo=r["vehiculos"],
            comando_repo=r["comandos"],
            authz_svc=authz_svc,
            invitado_svc=invitado_svc,
            auditoria=auditoria_svc,
            ws_manager=self._ws_manager,
        )
        usuario_svc = UsuarioService(
            usuario_repo=r["usuarios"],
            demo_svc=demo_svc,
            invitado_svc=invitado_svc,
            auditoria=auditoria_svc,
            ws_manager=self._ws_manager,
        )
        soporte_svc = SoporteService(
            soporte_repo=r["soporte"],
            usuario_repo=r["usuarios"],
            authz_svc=authz_svc,
            demo_svc=demo_svc,
            invitado_svc=invitado_svc,
            auditoria=auditoria_svc,
            ws_manager=self._ws_manager,
        )
        return {
            "auditoria": auditoria_svc,
            "auth": auth_svc,
            "authz": authz_svc,
            "invitado": invitado_svc,
            "demo": demo_svc,
            "comando": comando_svc,
            "vehiculo": vehiculo_svc,
            "modelo": modelo_svc,
            "usuario": usuario_svc,
            "soporte": soporte_svc,
        }

    def _build_controllers(self) -> list[BaseController]:
        s = self._services
        return [
            HealthController(),
            AuthController(auth_svc=s["auth"], authz_svc=s["authz"]),
            InvitadoController(invitado_svc=s["invitado"]),
            ModeloController(modelo_svc=s["modelo"]),
            UsuarioController(usuario_svc=s["usuario"]),
            SoporteController(soporte_svc=s["soporte"]),
            AuditoriaController(auditoria_svc=s["auditoria"]),
            VehiculoController(
                vehiculo_svc=s["vehiculo"],
                comando_svc=s["comando"],
                demo_svc=s["demo"],
            ),
            WebSocketController(
                auth_svc=s["auth"],
                authz_svc=s["authz"],
                vehiculo_svc=s["vehiculo"],
                demo_svc=s["demo"],
                invitado_svc=s["invitado"],
                auditoria=s["auditoria"],
                ws_manager=self._ws_manager,
            ),
        ]

    def _create_app(self) -> FastAPI:
        invitado_svc: InvitadoService = self._services["invitado"]  # type: ignore[assignment]

        @asynccontextmanager
        async def lifespan(_app: FastAPI):
            watcher_task = asyncio.create_task(invitado_svc.expirar_sesiones_vencidas_loop())
            try:
                yield
            finally:
                watcher_task.cancel()
                try:
                    await watcher_task
                except asyncio.CancelledError:
                    pass

        fastapi_app = FastAPI(
            title="API Vehículo IoT — Fase 4.3",
            description=(
                "API modular para Control, Monitoreo y Administración de la Grúa RC IoT "
                "(FastAPI + Amazon RDS MySQL 8.4 + WebSockets WSS + JWT/RBAC/BOLA)."
            ),
            version="4.3.0",
            lifespan=lifespan,
        )

        fastapi_app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.CORS_ORIGINS,
            allow_origin_regex=settings.CORS_ORIGIN_REGEX,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["*"],
            expose_headers=["X-Error-Code", "Retry-After"],
        )

        @fastapi_app.exception_handler(AppDomainException)
        async def domain_exception_handler(_request, exc: AppDomainException):
            return exc.to_http_response()

        for controller in self._controllers:
            fastapi_app.include_router(controller.router)

        return fastapi_app


application = GruaIoTApplication()
app = application.app

# Ejecución local: uvicorn main:app --reload
