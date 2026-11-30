from pathlib import Path
import re
import sys
from types import SimpleNamespace
import unittest

API_ROOT = Path(__file__).resolve().parent.parent
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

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
from core.exceptions import (
    AccesoDenegadoError,
    AccesoRevocadoError,
    AppDomainException,
    CodedHTTPException,
    ComandoInactivoError,
    ConflictoDominioError,
    DemoInactivaError,
    DetenerProtegidoError,
    ModeloInactivoError,
    RecursoNoEncontradoError,
    UnidadInactivaError,
)
from database import MySQLPoolManager
from domain import (
    ActorFactory,
    ActorOperacion,
    AdminActor,
    ComandoBase,
    ComandoContinuo,
    ComandoEmergencia,
    ComandoFactory,
    ComandoTemporizado,
    InvitadoActor,
    PropietarioActor,
)
from main import GruaIoTApplication, RepositoryRegistry, ServiceRegistry, app
from repositories import (
    AuditoriaRepository,
    BaseRepository,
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
    BaseService,
    ComandoService,
    DemoService,
    InvitadoService,
    ModeloService,
    SoporteService,
    UsuarioService,
    VehiculoService,
)
from ws_manager import ConnectionManager


class TestOOPArchitecture(unittest.TestCase):
    """Valida los 4 pilares de la POO (Abstracción, Encapsulamiento, Herencia y Polimorfismo)."""

    def test_abstraction_prevents_direct_instantiation(self) -> None:
        with self.assertRaises(TypeError):
            BaseRepository()  # type: ignore[abstract]
        with self.assertRaises(TypeError):
            BaseService()  # type: ignore[abstract]
        with self.assertRaises(TypeError):
            BaseController()  # type: ignore[abstract]
        with self.assertRaises(TypeError):
            ComandoBase(  # type: ignore[abstract]
                id_comando=1,
                id_vehiculo=1,
                nombre="TEST",
                codigo_logico=1,
                codigo_fisico=1,
                activo=True,
                permitido_invitado=True,
            )
        with self.assertRaises(TypeError):
            ActorOperacion(SimpleNamespace(id_usuario=1, rol="ADMIN", nombre="A", correo="a@x.com"))  # type: ignore[abstract]

    def test_encapsulation_and_controller_sql_isolation(self) -> None:
        cmd = ComandoFactory.desde_registro(
            {
                "id_comando": 1,
                "id_vehiculo": 1,
                "nombre": "AVANZAR",
                "codigo": 1,
                "codigo_fisico": 1,
                "activo": 1,
                "permitido_invitado": 1,
                "duracion_ms": None,
            }
        )
        with self.assertRaises(AttributeError):
            cmd.codigo_fisico = 99  # type: ignore[misc]

        ws = ConnectionManager()
        self.assertIsInstance(ws.browser_connections, dict)
        self.assertIsInstance(ws.device_connections, dict)
        with self.assertRaises(AttributeError):
            ws.browser_connections = {}  # type: ignore[misc]

        pool_mgr = MySQLPoolManager()
        self.assertTrue(hasattr(pool_mgr, "_pool"))
        self.assertTrue(hasattr(pool_mgr, "_pool_lock"))

        # Verificar que no existen capas puente redundantes y que ningún controlador ejecuta SQL directo
        self.assertFalse((API_ROOT / "routers").exists(), "La carpeta puente routers/ debe haberse eliminado")
        self.assertFalse((API_ROOT / "models").exists(), "La carpeta puente models/ debe haberse eliminado")
        self.assertFalse(
            (API_ROOT / "services" / "db_services.py").exists(),
            "El módulo puente db_services.py debe haberse eliminado",
        )

        sql_pattern = re.compile(r"\b(SELECT\s+.+\s+FROM|INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM)\b", re.IGNORECASE)
        for py_file in (API_ROOT / "controllers").glob("*.py"):
            content = py_file.read_text(encoding="utf-8")
            self.assertNotIn("db_services", content, f"controllers/{py_file.name} no debe importar db_services")
            self.assertNotIn("mysql.connector", content, f"controllers/{py_file.name} no debe importar mysql.connector")
            self.assertIsNone(
                sql_pattern.search(content),
                f"Se detectó SQL directo inesperado en controllers/{py_file.name}",
            )

    def test_inheritance_hierarchies(self) -> None:
        for repo_cls in (
            VehiculoRepository,
            ModeloRepository,
            ComandoRepository,
            DemoRepository,
            UsuarioRepository,
            SoporteRepository,
            AuditoriaRepository,
            InvitadoRepository,
        ):
            self.assertTrue(issubclass(repo_cls, BaseRepository))
            self.assertTrue(bool(repo_cls().tabla_principal))

        for svc_cls in (
            AuditoriaService,
            AuthService,
            AuthzService,
            InvitadoService,
            DemoService,
            ComandoService,
            VehiculoService,
            ModeloService,
            UsuarioService,
            SoporteService,
        ):
            self.assertTrue(issubclass(svc_cls, BaseService))

        for ctrl_cls in (
            HealthController,
            AuthController,
            AuditoriaController,
            InvitadoController,
            ModeloController,
            UsuarioController,
            SoporteController,
            VehiculoController,
            WebSocketController,
        ):
            self.assertTrue(issubclass(ctrl_cls, BaseController))

        for exc_cls in (
            DetenerProtegidoError,
            ComandoInactivoError,
            UnidadInactivaError,
            ModeloInactivoError,
            DemoInactivaError,
            AccesoRevocadoError,
            AccesoDenegadoError,
            RecursoNoEncontradoError,
            ConflictoDominioError,
        ):
            self.assertTrue(issubclass(exc_cls, AppDomainException))
        self.assertIs(CodedHTTPException, AppDomainException)

    def test_command_polymorphism_and_detener_protection(self) -> None:
        detener = ComandoFactory.desde_registro(
            {
                "id_comando": 12,
                "id_vehiculo": 1,
                "nombre": "DETENER",
                "codigo": 12,
                "codigo_fisico": 12,
                "activo": 1,
                "permitido_invitado": 0,
                "duracion_ms": None,
            }
        )
        self.assertIsInstance(detener, ComandoEmergencia)
        self.assertFalse(detener.puede_desactivarse())
        self.assertFalse(detener.puede_eliminarse())
        self.assertTrue(detener.es_protegido_para_usuario())
        with self.assertRaises(DetenerProtegidoError):
            detener.validar_actualizacion(activo=False, codigo_fisico=12, duracion_ms=None)
        detener.validar_ejecucion(rol_actor="INVITADO", base_activa=False, capacidad_activa=False)
        trama_detener = detener.construir_trama_hardware(id_vehiculo=1, origen="SISTEMA")
        self.assertEqual(trama_detener["codigo_fisico"], 12)
        self.assertEqual(trama_detener["duracion_ms"], 0)

        continuo = ComandoFactory.desde_registro(
            {
                "id_comando": 1,
                "id_vehiculo": 1,
                "nombre": "AVANZAR",
                "codigo": 1,
                "codigo_fisico": 1,
                "activo": 1,
                "permitido_invitado": 1,
                "duracion_ms": None,
            }
        )
        self.assertIsInstance(continuo, ComandoContinuo)
        self.assertTrue(continuo.puede_desactivarse())
        self.assertTrue(continuo.puede_eliminarse())
        self.assertTrue(continuo.es_protegido_para_usuario())
        with self.assertRaises(ComandoInactivoError):
            continuo.validar_ejecucion(rol_actor="USUARIO", capacidad_activa=False)

        temporizado = ComandoFactory.desde_registro(
            {
                "id_comando": 105,
                "id_vehiculo": 1,
                "nombre": "AVANZAR_1500",
                "codigo": 105,
                "codigo_fisico": 1,
                "activo": 1,
                "permitido_invitado": 0,
                "duracion_ms": 1500,
            }
        )
        self.assertIsInstance(temporizado, ComandoTemporizado)
        self.assertFalse(temporizado.es_protegido_para_usuario())
        with self.assertRaises(ComandoInactivoError):
            temporizado.validar_ejecucion(rol_actor="USUARIO", base_activa=False, nombre_base="AVANZAR")
        with self.assertRaises(AccesoDenegadoError):
            temporizado.validar_ejecucion(rol_actor="INVITADO", base_activa=True, capacidad_activa=True)
        trama_temp = temporizado.construir_trama_hardware(id_vehiculo=1, origen="API_POST", id_historial=55)
        self.assertEqual(trama_temp["codigo_fisico"], 1)
        self.assertEqual(trama_temp["duracion_ms"], 1500)
        self.assertEqual(trama_temp["id_historial"], 55)

    def test_exception_polymorphic_responses(self) -> None:
        err = DetenerProtegidoError("Protegido", extra={"id_comando": 12})
        resp = err.to_http_response()
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.headers.get("X-Error-Code"), "DETENER_PROTEGIDO")
        ws_payload = err.to_ws_payload()
        self.assertEqual(ws_payload["code"], "DETENER_PROTEGIDO")
        self.assertEqual(ws_payload["id_comando"], 12)

    def test_actor_polymorphism(self) -> None:
        admin = ActorFactory.desde_usuario(
            SimpleNamespace(id_usuario=1, rol="ADMIN", nombre="Admin", correo="a@x.com")
        )
        prop = ActorFactory.desde_usuario(
            SimpleNamespace(id_usuario=10, rol="USUARIO", nombre="Cli", correo="c@x.com")
        )
        inv = ActorFactory.desde_usuario(
            SimpleNamespace(
                id_usuario=99,
                rol="INVITADO",
                nombre="Inv",
                correo="inv@x.com",
                id_sesion_invitado=5,
                id_vehiculo_invitado=1,
                identificador_invitado="guest-1",
            )
        )
        self.assertIsInstance(admin, AdminActor)
        self.assertIsInstance(prop, PropietarioActor)
        self.assertIsInstance(inv, InvitadoActor)

        veh_vendido = {"id_vehiculo": 2, "activo": 1, "estado_comercial": "VENDIDO", "id_propietario": 10}
        veh_exh = {"id_vehiculo": 1, "activo": 1, "estado_comercial": "EXHIBICION", "id_propietario": None}

        self.assertTrue(admin.puede_gestionar_comando_base())
        self.assertFalse(prop.puede_gestionar_comando_base())
        self.assertFalse(inv.puede_gestionar_comando_base())

        self.assertTrue(admin.puede_crear_demo_tipo("FABRICA"))
        self.assertFalse(admin.puede_crear_demo_tipo("PRIVADA"))
        self.assertTrue(prop.puede_crear_demo_tipo("PRIVADA"))
        self.assertFalse(prop.puede_crear_demo_tipo("FABRICA"))
        self.assertFalse(inv.puede_crear_demo_tipo("FABRICA"))

        self.assertFalse(admin.puede_operar_unidad(veh_vendido, tiene_soporte=False))
        self.assertTrue(admin.puede_operar_unidad(veh_vendido, tiene_soporte=True))
        self.assertTrue(prop.puede_operar_unidad(veh_vendido))
        self.assertFalse(prop.puede_operar_unidad(veh_exh))
        self.assertTrue(inv.puede_operar_unidad(veh_exh, sesion_invitado_activa=True))
        self.assertFalse(inv.puede_operar_unidad(veh_vendido, sesion_invitado_activa=True))
        self.assertEqual(inv.obtener_origen_comando(), "INVITADO")

    def test_application_assembler_exposes_fastapi_instance(self) -> None:
        assembled = GruaIoTApplication()
        self.assertEqual(len(assembled.controllers), 9)
        self.assertIsInstance(assembled.repositories, RepositoryRegistry)
        self.assertIsInstance(assembled.service_registry, ServiceRegistry)
        self.assertEqual(len(assembled.services), 10)
        self.assertIs(app.router is not None, True)

        class DummyService(BaseService):
            @property
            def nombre_servicio(self) -> str:
                return "dummy"

        dummy = DummyService()
        # _NullAuditoria evita errores si no se inyecta AuditoriaService en pruebas aisladas
        dummy._auditoria.registrar(
            id_actor=None,
            rol_actor="SISTEMA",
            accion="TEST_NULL_AUDITORIA",
            recurso_tipo="TEST",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
