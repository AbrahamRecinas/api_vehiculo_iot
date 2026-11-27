from typing import Any, Dict, Optional

from fastapi import HTTPException

from core.config import settings
from core.exceptions import (
    AccesoDenegadoError,
    DemoInactivaError,
    RecursoNoEncontradoError,
    UnidadInactivaError,
)
from domain.actores import ActorFactory, ActorOperacion
from domain.comandos import ComandoEmergencia, ComandoFactory
from repositories.comando_repository import ComandoRepository
from repositories.demo_repository import DemoRepository
from repositories.invitado_repository import InvitadoRepository
from repositories.modelo_repository import ModeloRepository
from repositories.soporte_repository import SoporteRepository
from repositories.vehiculo_repository import VehiculoRepository
from services.auditoria_service import AuditoriaService, auditoria_service
from services.auth_service import CurrentUser
from services.base import BaseService


class AuthzService(BaseService):
    """
    Servicio central de autorización (RBAC + BOLA + Soporte + Invitado + Estado activo).
    Orquesta las jerarquías polimórficas `ActorOperacion` y `ComandoBase` sobre los repositorios.
    """

    def __init__(
        self,
        vehiculo_repo: Optional[VehiculoRepository] = None,
        modelo_repo: Optional[ModeloRepository] = None,
        comando_repo: Optional[ComandoRepository] = None,
        demo_repo: Optional[DemoRepository] = None,
        soporte_repo: Optional[SoporteRepository] = None,
        invitado_repo: Optional[InvitadoRepository] = None,
        auditoria: Optional[AuditoriaService] = None,
    ) -> None:
        super().__init__(auditoria_service=auditoria or auditoria_service)
        self._vehiculo_repo = vehiculo_repo or VehiculoRepository()
        self._modelo_repo = modelo_repo or ModeloRepository()
        self._comando_repo = comando_repo or ComandoRepository()
        self._demo_repo = demo_repo or DemoRepository()
        self._soporte_repo = soporte_repo or SoporteRepository()
        self._invitado_repo = invitado_repo or InvitadoRepository()

    @property
    def nombre_servicio(self) -> str:
        return "authz_service"

    def _deny(
        self,
        user: CurrentUser,
        *,
        accion: str,
        recurso_tipo: str,
        recurso_id: Any,
        detail: str,
        extra: Optional[dict[str, Any]] = None,
    ) -> None:
        self._auditoria.registrar(
            id_actor=user.id_usuario,
            rol_actor=user.rol,
            accion=accion,
            recurso_tipo=recurso_tipo,
            recurso_id=recurso_id,
            resultado="DENEGADO",
            detalle={"motivo": detail, **(extra or {})},
        )
        raise AccesoDenegadoError(detail, extra=extra)

    def _raise_unit_inactive(
        self,
        user: CurrentUser,
        *,
        id_vehiculo: int,
        accion: str,
    ) -> None:
        self._auditoria.registrar(
            id_actor=user.id_usuario,
            rol_actor=user.rol,
            accion=accion,
            recurso_tipo="VEHICULO",
            recurso_id=id_vehiculo,
            resultado="DENEGADO",
            detalle={"motivo": "unidad_inactiva"},
        )
        raise UnidadInactivaError(
            "La unidad está inactiva y no puede operarse.",
            extra={"id_vehiculo": id_vehiculo},
        )

    @staticmethod
    def resolve_actor(user: CurrentUser) -> ActorOperacion:
        return ActorFactory.desde_usuario(user)

    @staticmethod
    def is_owned_unit(vehiculo: Dict[str, Any]) -> bool:
        return vehiculo.get("estado_comercial") == "VENDIDO" or vehiculo.get("id_propietario") is not None

    @staticmethod
    def is_detener_base_command(comando: Dict[str, Any]) -> bool:
        cmd_obj = ComandoFactory.desde_registro(
            {
                "id_comando": comando.get("id_comando") or 0,
                **comando,
            }
        )
        return isinstance(cmd_obj, ComandoEmergencia)

    def get_vehiculo_or_404(self, id_vehiculo: int) -> Dict[str, Any]:
        vehiculo = self._vehiculo_repo.obtener_por_id_sp(id_vehiculo)
        if not vehiculo:
            raise RecursoNoEncontradoError("Vehículo no encontrado.")
        return vehiculo

    def get_comando_or_404(self, id_comando: int) -> Dict[str, Any]:
        row = self._comando_repo.obtener_por_id(id_comando)
        if not row:
            raise RecursoNoEncontradoError("Comando no encontrado.")
        return row

    def get_demo_or_404(self, id_demo: int) -> Dict[str, Any]:
        row = self._demo_repo.obtener_por_id(id_demo)
        if not row:
            raise RecursoNoEncontradoError("Demo no encontrada.")
        return row

    def get_demo_movimiento_or_404(self, id_demo_movimiento: int) -> Dict[str, Any]:
        row = self._demo_repo.obtener_movimiento_por_id(id_demo_movimiento)
        if not row:
            raise RecursoNoEncontradoError("Movimiento de demo no encontrado.")
        return row

    def has_active_support(self, id_vehiculo: int, id_admin: int) -> bool:
        return self._soporte_repo.tiene_soporte_activo(id_vehiculo, id_admin)

    def get_active_guest_session(self, id_sesion: int) -> Optional[Dict[str, Any]]:
        return self._invitado_repo.obtener_sesion_activa(id_sesion)

    def get_model_capability_state(
        self,
        id_modelo: Optional[int],
    ) -> tuple[bool, set[int], dict[int, dict[str, Any]]]:
        if id_modelo is None:
            return False, set(), {}
        caps = self._modelo_repo.obtener_capacidades_estado(id_modelo)
        if not caps:
            return False, set(), {}
        cap_map: dict[int, dict[str, Any]] = {}
        activos: set[int] = set()
        for c in caps:
            cf = int(c["codigo_fisico"])
            cap_map[cf] = c
            if bool(c.get("activo")):
                activos.add(cf)
        return True, activos, cap_map

    def annotate_commands_effective_state(self, id_vehiculo: int, rows: list[dict]) -> list[dict]:
        id_modelo = self._vehiculo_repo.obtener_modelo_id(id_vehiculo)
        has_caps, active_caps, _ = self.get_model_capability_state(id_modelo)

        inactive_bases = {
            int(r.get("codigo_fisico") or r.get("codigo") or 0)
            for r in (rows or [])
            if (r.get("duracion_ms") is None or int(r.get("duracion_ms") or 0) == 0)
            and not bool(r.get("activo"))
            and int(r.get("codigo_fisico") or r.get("codigo") or 0) != settings.DETENER_CODIGO_FISICO
        }

        annotated: list[dict] = []
        for r in rows or []:
            cf = int(r.get("codigo_fisico") or r.get("codigo") or 0)
            cap_activa = (
                cf == settings.DETENER_CODIGO_FISICO
                or (not has_caps)
                or (cf in active_caps)
            )
            base_activa = (cf == settings.DETENER_CODIGO_FISICO) or (
                cap_activa and (cf not in inactive_bases)
            )
            item = dict(r)
            item["capacidad_activa"] = cap_activa
            item["base_activa"] = base_activa
            annotated.append(item)
        return annotated

    def _evaluar_contexto_comando(
        self,
        comando: Dict[str, Any],
        id_vehiculo: int,
    ) -> tuple[bool, bool, Optional[str], Optional[str], Optional[int]]:
        cf = int(comando.get("codigo_fisico") or comando.get("codigo") or 0)
        if cf == settings.DETENER_CODIGO_FISICO:
            return True, True, None, None, None

        id_modelo = self._vehiculo_repo.obtener_modelo_id(id_vehiculo)
        has_caps, active_caps, cap_map = self.get_model_capability_state(id_modelo)
        capacidad_activa = (not has_caps) or (cf in active_caps)
        cap_info = cap_map.get(cf)
        nombre_capacidad = str(cap_info.get("nombre_base")) if cap_info and cap_info.get("nombre_base") else None

        base_activa = True
        nombre_base: Optional[str] = None
        id_comando_base: Optional[int] = None
        if comando.get("duracion_ms") is not None:
            base = self._comando_repo.obtener_comando_base(id_vehiculo, cf)
            if base:
                base_activa = bool(base["activo"])
                nombre_base = str(base["nombre"])
                id_comando_base = int(base["id_comando"])

        return capacidad_activa, base_activa, nombre_capacidad, nombre_base, id_comando_base

    def assert_command_and_base_active(
        self,
        comando: Dict[str, Any],
        id_vehiculo: int,
        *,
        rol_actor: str = "ADMIN",
        detail_override: Optional[str] = None,
    ) -> None:
        cmd_obj = ComandoFactory.desde_registro(comando)
        cap_activa, base_activa, nombre_cap, nombre_base, id_base = self._evaluar_contexto_comando(
            comando, id_vehiculo
        )
        cmd_obj.validar_ejecucion(
            rol_actor=rol_actor,
            base_activa=base_activa,
            capacidad_activa=cap_activa,
            nombre_base=nombre_base,
            nombre_capacidad=nombre_cap,
            id_comando_base=id_base,
            detail_override=detail_override,
        )

    def assert_vehicle_read_access(
        self,
        user: CurrentUser,
        id_vehiculo: int,
        *,
        accion: str = "VER_VEHICULO",
    ) -> Dict[str, Any]:
        vehiculo = self.get_vehiculo_or_404(id_vehiculo)
        actor = self.resolve_actor(user)
        sesion_activa = False
        if user.rol == "INVITADO" and user.id_sesion_invitado:
            sesion_activa = self.get_active_guest_session(user.id_sesion_invitado) is not None

        if not actor.puede_leer_unidad(vehiculo, sesion_invitado_activa=sesion_activa):
            detail = (
                "No tienes permiso para acceder a esta unidad."
                if user.rol == "USUARIO"
                else (
                    "Solo puedes acceder a la unidad reservada durante tu sesión activa de invitado."
                    if user.rol == "INVITADO"
                    else "Rol no autorizado."
                )
            )
            self._deny(
                user,
                accion=accion,
                recurso_tipo="VEHICULO",
                recurso_id=id_vehiculo,
                detail=detail,
            )
        return vehiculo

    def assert_vehicle_operational_access(
        self,
        user: CurrentUser,
        id_vehiculo: int,
        *,
        accion: str = "OPERAR_VEHICULO",
        allow_guest: bool = True,
    ) -> Dict[str, Any]:
        vehiculo = self.get_vehiculo_or_404(id_vehiculo)
        unidad_inactiva = (not bool(vehiculo.get("activo"))) or vehiculo.get("estado_comercial") == "INACTIVO"
        actor = self.resolve_actor(user)

        if user.rol == "ADMIN":
            if unidad_inactiva:
                self._raise_unit_inactive(user, id_vehiculo=id_vehiculo, accion=accion)
            tiene_soporte = (
                self.has_active_support(id_vehiculo, user.id_usuario)
                if self.is_owned_unit(vehiculo)
                else False
            )
            if not actor.puede_operar_unidad(vehiculo, tiene_soporte=tiene_soporte):
                self._deny(
                    user,
                    accion=accion,
                    recurso_tipo="VEHICULO",
                    recurso_id=id_vehiculo,
                    detail="Unidad vendida — requiere autorización temporal de soporte del propietario.",
                )
            return vehiculo

        if user.rol == "USUARIO":
            if int(vehiculo.get("id_propietario") or 0) != user.id_usuario:
                self._deny(
                    user,
                    accion=accion,
                    recurso_tipo="VEHICULO",
                    recurso_id=id_vehiculo,
                    detail="No tienes autorización para controlar o monitorear una unidad ajena.",
                )
            if unidad_inactiva:
                self._raise_unit_inactive(user, id_vehiculo=id_vehiculo, accion=accion)
            return vehiculo

        if user.rol == "INVITADO":
            if not allow_guest:
                self._deny(
                    user,
                    accion=accion,
                    recurso_tipo="VEHICULO",
                    recurso_id=id_vehiculo,
                    detail="Operación no permitida para el rol INVITADO.",
                )
            sesion_activa = (
                self.get_active_guest_session(user.id_sesion_invitado) is not None
                if user.id_sesion_invitado
                else False
            )
            if (
                user.id_vehiculo_invitado != id_vehiculo
                or not user.id_sesion_invitado
                or vehiculo.get("estado_comercial") != "EXHIBICION"
                or not sesion_activa
            ):
                self._deny(
                    user,
                    accion=accion,
                    recurso_tipo="VEHICULO",
                    recurso_id=id_vehiculo,
                    detail="No cuentas con una sesión de invitado vigente sobre esta unidad.",
                )
            if unidad_inactiva:
                self._raise_unit_inactive(user, id_vehiculo=id_vehiculo, accion=accion)
            return vehiculo

        self._deny(
            user,
            accion=accion,
            recurso_tipo="VEHICULO",
            recurso_id=id_vehiculo,
            detail="Rol no autorizado.",
        )
        return vehiculo

    def assert_command_execution_allowed(
        self,
        user: CurrentUser,
        id_vehiculo: int,
        id_comando: int,
    ) -> tuple[Dict[str, Any], Dict[str, Any]]:
        vehiculo = self.assert_vehicle_operational_access(
            user,
            id_vehiculo,
            accion="EJECUTAR_COMANDO",
            allow_guest=True,
        )
        comando = self._comando_repo.obtener_resumen_ejecucion(id_comando)
        if not comando:
            raise RecursoNoEncontradoError("Comando no encontrado.")
        if int(comando["id_vehiculo"]) != id_vehiculo:
            self._deny(
                user,
                accion="EJECUTAR_COMANDO",
                recurso_tipo="COMANDO",
                recurso_id=id_comando,
                detail="El comando no pertenece al vehículo especificado.",
            )

        try:
            self.assert_command_and_base_active(comando, id_vehiculo, rol_actor=user.rol)
        except AccesoDenegadoError as exc:
            self._auditoria.registrar(
                id_actor=user.id_usuario,
                rol_actor=user.rol,
                accion="EJECUTAR_COMANDO",
                recurso_tipo="COMANDO",
                recurso_id=id_comando,
                resultado="DENEGADO",
                detalle={"motivo": str(exc.detail)},
            )
            raise

        return vehiculo, comando

    def assert_demo_read_access(
        self,
        user: CurrentUser,
        id_demo: int,
    ) -> tuple[Dict[str, Any], Dict[str, Any]]:
        demo = self.get_demo_or_404(id_demo)
        vehiculo = self.get_vehiculo_or_404(int(demo["id_vehiculo"]))

        if user.rol == "INVITADO":
            self._deny(
                user,
                accion="VER_DEMO",
                recurso_tipo="DEMO",
                recurso_id=id_demo,
                detail="El rol INVITADO no tiene acceso a demos.",
            )

        if user.rol == "ADMIN":
            if demo["tipo"] == "PRIVADA":
                if not self.is_owned_unit(vehiculo) or not self.has_active_support(
                    int(vehiculo["id_vehiculo"]), user.id_usuario
                ):
                    self._deny(
                        user,
                        accion="VER_DEMO",
                        recurso_tipo="DEMO",
                        recurso_id=id_demo,
                        detail="No puedes consultar demos privadas sin una autorización de soporte vigente.",
                    )
            return demo, vehiculo

        if user.rol == "USUARIO":
            if int(vehiculo.get("id_propietario") or 0) != user.id_usuario or not bool(vehiculo.get("activo")):
                self._deny(
                    user,
                    accion="VER_DEMO",
                    recurso_tipo="DEMO",
                    recurso_id=id_demo,
                    detail="No tienes acceso a demos de una unidad ajena.",
                )
            if demo["tipo"] == "PRIVADA" and int(demo.get("id_propietario") or 0) != user.id_usuario:
                self._deny(
                    user,
                    accion="VER_DEMO",
                    recurso_tipo="DEMO",
                    recurso_id=id_demo,
                    detail="No tienes permiso para ver esta demo privada.",
                )
            return demo, vehiculo

        self._deny(user, accion="VER_DEMO", recurso_tipo="DEMO", recurso_id=id_demo, detail="Rol no autorizado.")
        return demo, vehiculo

    def assert_demo_write_access(
        self,
        user: CurrentUser,
        id_demo: int,
        *,
        accion: str = "EDITAR_DEMO",
    ) -> tuple[Dict[str, Any], Dict[str, Any]]:
        demo = self.get_demo_or_404(id_demo)
        vehiculo = self.get_vehiculo_or_404(int(demo["id_vehiculo"]))

        if user.rol == "ADMIN":
            if demo["tipo"] != "FABRICA":
                self._deny(
                    user,
                    accion=accion,
                    recurso_tipo="DEMO",
                    recurso_id=id_demo,
                    detail="El administrador no puede editar ni eliminar demos PRIVADA de compradores.",
                )
            return demo, vehiculo

        if user.rol == "USUARIO":
            if int(vehiculo.get("id_propietario") or 0) != user.id_usuario or not bool(vehiculo.get("activo")):
                self._deny(
                    user,
                    accion=accion,
                    recurso_tipo="DEMO",
                    recurso_id=id_demo,
                    detail="No tienes permiso para modificar demos de una unidad ajena.",
                )
            if demo["tipo"] != "PRIVADA" or int(demo.get("id_propietario") or 0) != user.id_usuario:
                self._deny(
                    user,
                    accion=accion,
                    recurso_tipo="DEMO",
                    recurso_id=id_demo,
                    detail="Solo puedes modificar tus propias demos PRIVADA; las demos de FABRICA son de solo lectura.",
                )
            return demo, vehiculo

        self._deny(user, accion=accion, recurso_tipo="DEMO", recurso_id=id_demo, detail="Rol no autorizado.")
        return demo, vehiculo

    def assert_demo_execute_access(
        self,
        user: CurrentUser,
        id_vehiculo: int,
        id_demo: int,
    ) -> tuple[Dict[str, Any], Dict[str, Any]]:
        vehiculo = self.assert_vehicle_operational_access(
            user,
            id_vehiculo,
            accion="EJECUTAR_DEMO",
            allow_guest=True,
        )
        demo = self.get_demo_or_404(id_demo)
        if int(demo["id_vehiculo"]) != id_vehiculo:
            self._deny(
                user,
                accion="EJECUTAR_DEMO",
                recurso_tipo="DEMO",
                recurso_id=id_demo,
                detail="La demo seleccionada no pertenece a este vehículo.",
                extra={"id_vehiculo": id_vehiculo},
            )
        if not bool(demo["activo"]):
            raise DemoInactivaError(
                "La demo seleccionada está inactiva.",
                extra={"id_demo": id_demo},
            )

        pasos = self._demo_repo.obtener_pasos_con_comandos(id_demo)
        for paso in pasos:
            self.assert_command_and_base_active(
                paso,
                id_vehiculo,
                rol_actor="ADMIN",
                detail_override=f"La demo no puede ejecutarse porque el movimiento '{paso['nombre']}' está deshabilitado.",
            )

        if user.rol == "INVITADO":
            if demo["tipo"] != "FABRICA":
                self._deny(
                    user,
                    accion="EJECUTAR_DEMO",
                    recurso_tipo="DEMO",
                    recurso_id=id_demo,
                    detail="El rol INVITADO solo puede ejecutar demos de fábrica.",
                    extra={"id_vehiculo": id_vehiculo},
                )
            if self._demo_repo.tiene_paso_restringido_invitado(id_demo, settings.DETENER_CODIGO_FISICO):
                self._deny(
                    user,
                    accion="EJECUTAR_DEMO",
                    recurso_tipo="DEMO",
                    recurso_id=id_demo,
                    detail="Esta demo incluye comandos no habilitados para sesiones de invitado.",
                    extra={"id_vehiculo": id_vehiculo},
                )
        elif user.rol == "USUARIO":
            if demo["tipo"] == "PRIVADA" and int(demo.get("id_propietario") or 0) != user.id_usuario:
                self._deny(
                    user,
                    accion="EJECUTAR_DEMO",
                    recurso_tipo="DEMO",
                    recurso_id=id_demo,
                    detail="No tienes permiso para ejecutar una demo privada ajena.",
                )
        elif user.rol == "ADMIN":
            if demo["tipo"] == "PRIVADA":
                if not self.is_owned_unit(vehiculo) or not self.has_active_support(id_vehiculo, user.id_usuario):
                    self._deny(
                        user,
                        accion="EJECUTAR_DEMO",
                        recurso_tipo="DEMO",
                        recurso_id=id_demo,
                        detail="No puedes ejecutar demos privadas sin soporte vigente.",
                    )
        return vehiculo, demo

    def assert_command_belongs_to_demo_vehicle(
        self,
        user: CurrentUser,
        demo: Dict[str, Any],
        id_comando: int,
    ) -> Dict[str, Any]:
        comando = self.get_comando_or_404(id_comando)
        if int(comando["id_vehiculo"]) != int(demo["id_vehiculo"]):
            self._deny(
                user,
                accion="VALIDAR_COMANDO_DEMO",
                recurso_tipo="COMANDO",
                recurso_id=id_comando,
                detail="El comando seleccionado no pertenece al mismo vehículo que la demo.",
            )
        if not bool(comando["activo"]):
            raise HTTPException(status_code=400, detail="El comando seleccionado está inactivo.")
        return comando


authz_service = AuthzService()


def is_owned_unit(vehiculo: Dict[str, Any]) -> bool:
    return AuthzService.is_owned_unit(vehiculo)


def is_detener_base_command(comando: Dict[str, Any]) -> bool:
    return AuthzService.is_detener_base_command(comando)


def get_vehiculo_or_404(id_vehiculo: int) -> Dict[str, Any]:
    return authz_service.get_vehiculo_or_404(id_vehiculo)


def get_comando_or_404(id_comando: int) -> Dict[str, Any]:
    return authz_service.get_comando_or_404(id_comando)


def get_demo_or_404(id_demo: int) -> Dict[str, Any]:
    return authz_service.get_demo_or_404(id_demo)


def get_demo_movimiento_or_404(id_demo_movimiento: int) -> Dict[str, Any]:
    return authz_service.get_demo_movimiento_or_404(id_demo_movimiento)


def has_active_support(id_vehiculo: int, id_admin: int) -> bool:
    return authz_service.has_active_support(id_vehiculo, id_admin)


def get_active_guest_session(id_sesion: int) -> Optional[Dict[str, Any]]:
    return authz_service.get_active_guest_session(id_sesion)


def get_model_capability_state(id_modelo: Optional[int]):
    return authz_service.get_model_capability_state(id_modelo)


def annotate_commands_effective_state(id_vehiculo: int, rows: list[dict]) -> list[dict]:
    return authz_service.annotate_commands_effective_state(id_vehiculo, rows)


def assert_command_and_base_active(
    comando: Dict[str, Any],
    id_vehiculo: int,
    *,
    detail_override: Optional[str] = None,
) -> None:
    authz_service.assert_command_and_base_active(comando, id_vehiculo, detail_override=detail_override)


def assert_vehicle_read_access(user: CurrentUser, id_vehiculo: int, *, accion: str = "VER_VEHICULO"):
    return authz_service.assert_vehicle_read_access(user, id_vehiculo, accion=accion)


def assert_vehicle_operational_access(
    user: CurrentUser,
    id_vehiculo: int,
    *,
    accion: str = "OPERAR_VEHICULO",
    allow_guest: bool = True,
):
    return authz_service.assert_vehicle_operational_access(
        user, id_vehiculo, accion=accion, allow_guest=allow_guest
    )


def assert_command_execution_allowed(user: CurrentUser, id_vehiculo: int, id_comando: int):
    return authz_service.assert_command_execution_allowed(user, id_vehiculo, id_comando)


def assert_demo_read_access(user: CurrentUser, id_demo: int):
    return authz_service.assert_demo_read_access(user, id_demo)


def assert_demo_write_access(user: CurrentUser, id_demo: int, *, accion: str = "EDITAR_DEMO"):
    return authz_service.assert_demo_write_access(user, id_demo, accion=accion)


def assert_demo_execute_access(user: CurrentUser, id_vehiculo: int, id_demo: int):
    return authz_service.assert_demo_execute_access(user, id_vehiculo, id_demo)


def assert_command_belongs_to_demo_vehicle(user: CurrentUser, demo: Dict[str, Any], id_comando: int):
    return authz_service.assert_command_belongs_to_demo_vehicle(user, demo, id_comando)
