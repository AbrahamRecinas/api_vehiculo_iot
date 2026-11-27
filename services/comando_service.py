from typing import Any, Optional

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from core.config import settings
from core.exceptions import CodedHTTPException, DetenerProtegidoError
from domain.comandos import ComandoFactory
from repositories.base import BaseRepository
from repositories.comando_repository import ComandoRepository
from repositories.vehiculo_repository import VehiculoRepository
from schemas.comandos import ComandoBase as ComandoCreateSchema, ComandoUpdate
from services.auditoria_service import AuditoriaService, auditoria_service
from services.auth_service import CurrentUser
from services.authz_service import AuthzService, authz_service
from services.base import BaseService
from services.invitado_service import InvitadoService, invitado_service
from ws_manager import ConnectionManager, manager


class ComandoService(BaseService):
    """Servicio de dominio para el catálogo de comandos (base protegidos vs temporizados v2)."""

    def __init__(
        self,
        comando_repo: Optional[ComandoRepository] = None,
        vehiculo_repo: Optional[VehiculoRepository] = None,
        authz_svc: Optional[AuthzService] = None,
        invitado_svc: Optional[InvitadoService] = None,
        auditoria: Optional[AuditoriaService] = None,
        ws_manager: Optional[ConnectionManager] = None,
    ) -> None:
        super().__init__(auditoria_service=auditoria or auditoria_service)
        self._comando_repo = comando_repo or ComandoRepository()
        self._vehiculo_repo = vehiculo_repo or VehiculoRepository()
        self._authz = authz_svc or authz_service
        self._invitado = invitado_svc or invitado_service
        self._ws_manager = ws_manager or manager

    @property
    def nombre_servicio(self) -> str:
        return "comando_service"

    def listar_comandos(self, id_vehiculo: int, current_user: CurrentUser) -> list[dict[str, Any]]:
        self._authz.assert_vehicle_read_access(
            current_user, id_vehiculo, accion="VER_COMANDOS"
        )
        rows = self._comando_repo.listar_por_vehiculo_sp(id_vehiculo)
        annotated = self._authz.annotate_commands_effective_state(id_vehiculo, rows)
        if current_user.rol == "INVITADO":
            return [
                r
                for r in annotated
                if bool(r.get("permitido_invitado"))
                or int(r.get("codigo_fisico") or r.get("codigo") or 0) == settings.DETENER_CODIGO_FISICO
            ]
        return annotated

    async def _difundir_comandos_actualizados(self, id_vehiculo: int, *, motivo: str) -> None:
        comandos_actuales = await run_in_threadpool(
            self._comando_repo.listar_por_vehiculo_sp, id_vehiculo
        )
        comandos_anotados = await run_in_threadpool(
            self._authz.annotate_commands_effective_state, id_vehiculo, comandos_actuales
        )
        await self._ws_manager.broadcast_comandos_actualizados(
            id_vehiculo,
            comandos_anotados,
            detener_codigo_fisico=settings.DETENER_CODIGO_FISICO,
            motivo=motivo,
        )

    async def crear_comando(
        self,
        id_vehiculo: int,
        req: ComandoCreateSchema,
        current_user: CurrentUser,
    ) -> dict[str, Any]:
        await run_in_threadpool(
            self._authz.assert_vehicle_read_access,
            current_user,
            id_vehiculo,
            accion="CREAR_COMANDO",
        )

        if current_user.rol == "USUARIO":
            if req.duracion_ms is None or req.duracion_ms <= 0:
                await run_in_threadpool(
                    self._auditoria.registrar,
                    id_actor=current_user.id_usuario,
                    rol_actor=current_user.rol,
                    accion="CREAR_COMANDO_BASE",
                    recurso_tipo="VEHICULO",
                    recurso_id=id_vehiculo,
                    resultado="DENEGADO",
                    detalle={"motivo": "usuario_no_puede_crear_comando_base"},
                )
                raise HTTPException(
                    status_code=403,
                    detail="Los comandos físicos base están protegidos. Solo puedes crear movimientos temporizados (duracion_ms entre 1 y 10000 ms).",
                )
            if req.codigo_fisico is None:
                raise HTTPException(
                    status_code=422,
                    detail="Debes especificar codigo_fisico para crear un movimiento personalizado temporizado.",
                )
            codigo_logico = (
                req.codigo
                if req.codigo is not None
                else await run_in_threadpool(self._comando_repo.siguiente_codigo_logico, id_vehiculo)
            )
            codigo_fisico = req.codigo_fisico
            permitido_invitado = 1 if req.permitido_invitado else 0
        else:
            codigo_logico = (
                req.codigo
                if req.codigo is not None
                else await run_in_threadpool(self._comando_repo.siguiente_codigo_logico, id_vehiculo)
            )
            codigo_fisico = req.codigo_fisico if req.codigo_fisico is not None else codigo_logico
            permitido_invitado = 1 if req.permitido_invitado else 0

        if req.duracion_ms is not None and req.duracion_ms > 0 and codigo_fisico != settings.DETENER_CODIGO_FISICO:
            base_cmd = await run_in_threadpool(
                self._comando_repo.obtener_comando_base, id_vehiculo, codigo_fisico
            )
            if base_cmd and not bool(base_cmd["activo"]):
                raise CodedHTTPException(
                    400,
                    f"No puedes crear un movimiento temporizado sobre '{base_cmd['nombre']}' porque está deshabilitado.",
                    code="COMANDO_INACTIVO",
                    extra={"codigo_fisico": codigo_fisico, "comando": base_cmd["nombre"]},
                )

        try:
            nuevo_id = await run_in_threadpool(
                self._comando_repo.crear_v2_sp,
                id_vehiculo=id_vehiculo,
                nombre=req.nombre.strip(),
                codigo_logico=codigo_logico,
                descripcion=req.descripcion,
                codigo_fisico=codigo_fisico,
                duracion_ms=req.duracion_ms,
                permitido_invitado=permitido_invitado,
            )
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc, sqlstate_45000_status=400)

        await self._difundir_comandos_actualizados(id_vehiculo, motivo="COMANDO_CREADO")

        await run_in_threadpool(
            self._auditoria.registrar,
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="CREAR_COMANDO",
            recurso_tipo="COMANDO",
            recurso_id=nuevo_id,
            resultado="EXITO",
            detalle={
                "id_vehiculo": id_vehiculo,
                "codigo": codigo_logico,
                "codigo_fisico": codigo_fisico,
                "duracion_ms": req.duracion_ms,
            },
        )
        return {
            "mensaje": "Comando creado correctamente.",
            "id_comando": int(nuevo_id),
            "codigo": codigo_logico,
            "codigo_fisico": codigo_fisico,
            "duracion_ms": req.duracion_ms,
        }

    async def actualizar_comando(
        self,
        id_comando: int,
        req: ComandoUpdate,
        current_user: CurrentUser,
    ) -> dict[str, str]:
        existente = await run_in_threadpool(self._authz.get_comando_or_404, id_comando)
        id_vehiculo = int(existente["id_vehiculo"])
        await run_in_threadpool(
            self._authz.assert_vehicle_read_access,
            current_user,
            id_vehiculo,
            accion="ACTUALIZAR_COMANDO",
        )

        cmd_obj = ComandoFactory.desde_registro(existente)

        if current_user.rol == "USUARIO":
            if cmd_obj.es_protegido_para_usuario():
                await run_in_threadpool(
                    self._auditoria.registrar,
                    id_actor=current_user.id_usuario,
                    rol_actor=current_user.rol,
                    accion="ACTUALIZAR_COMANDO_BASE",
                    recurso_tipo="COMANDO",
                    recurso_id=id_comando,
                    resultado="DENEGADO",
                    detalle={"motivo": "comando_base_protegido"},
                )
                raise HTTPException(
                    status_code=403,
                    detail="Los comandos físicos base están protegidos y no pueden editarse.",
                )
            if req.duracion_ms is None or req.duracion_ms <= 0:
                raise HTTPException(
                    status_code=403,
                    detail="Un movimiento personalizado del usuario debe conservar una duracion_ms válida (1 a 10000 ms).",
                )

        codigo_logico = req.codigo if req.codigo is not None else cmd_obj.codigo_logico
        codigo_fisico = req.codigo_fisico if req.codigo_fisico is not None else cmd_obj.codigo_fisico
        permitido_invitado = 1 if req.permitido_invitado else 0

        # Validación polimórfica (ComandoEmergencia lanza DetenerProtegidoError)
        cmd_obj.validar_actualizacion(
            activo=req.activo,
            codigo_fisico=codigo_fisico,
            duracion_ms=req.duracion_ms,
        )

        if req.activo and req.duracion_ms is not None and req.duracion_ms > 0 and codigo_fisico != settings.DETENER_CODIGO_FISICO:
            base_cmd = await run_in_threadpool(
                self._comando_repo.obtener_comando_base, id_vehiculo, codigo_fisico
            )
            if base_cmd and not bool(base_cmd["activo"]):
                raise CodedHTTPException(
                    400,
                    f"No puedes activar un movimiento temporizado mientras '{base_cmd['nombre']}' esté deshabilitado.",
                    code="COMANDO_INACTIVO",
                    extra={"codigo_fisico": codigo_fisico, "comando": base_cmd["nombre"]},
                )

        try:
            await run_in_threadpool(
                self._comando_repo.actualizar_v2_sp,
                id_comando=id_comando,
                nombre=req.nombre.strip(),
                codigo_logico=codigo_logico,
                descripcion=req.descripcion,
                activo=req.activo,
                codigo_fisico=codigo_fisico,
                duracion_ms=req.duracion_ms,
                permitido_invitado=permitido_invitado,
            )
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc, sqlstate_45000_status=400)

        if not req.activo:
            estado_actual = await run_in_threadpool(
                self._vehiculo_repo.obtener_estado_comando_actual, id_vehiculo
            )
            debe_frenar = False
            if estado_actual:
                if int(estado_actual["id_comando"]) == id_comando:
                    debe_frenar = True
                elif existente.get("duracion_ms") is None and int(estado_actual.get("codigo_fisico") or 0) == codigo_fisico:
                    debe_frenar = True
            if debe_frenar:
                await self._invitado.emitir_detener_hardware(
                    id_vehiculo,
                    motivo="COMANDO_DESHABILITADO",
                    registrar_historial=False,
                )

        await self._difundir_comandos_actualizados(id_vehiculo, motivo="COMANDO_ACTUALIZADO")

        await run_in_threadpool(
            self._auditoria.registrar,
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="ACTUALIZAR_COMANDO",
            recurso_tipo="COMANDO",
            recurso_id=id_comando,
            resultado="EXITO",
            detalle={
                "id_vehiculo": id_vehiculo,
                "codigo_fisico": codigo_fisico,
                "duracion_ms": req.duracion_ms,
                "activo": req.activo,
            },
        )
        return {"mensaje": "Comando actualizado correctamente."}

    async def eliminar_comando(
        self,
        id_comando: int,
        current_user: CurrentUser,
    ) -> dict[str, str]:
        existente = await run_in_threadpool(self._authz.get_comando_or_404, id_comando)
        id_vehiculo = int(existente["id_vehiculo"])
        await run_in_threadpool(
            self._authz.assert_vehicle_read_access,
            current_user,
            id_vehiculo,
            accion="ELIMINAR_COMANDO",
        )

        cmd_obj = ComandoFactory.desde_registro(existente)
        if not cmd_obj.puede_eliminarse():
            raise DetenerProtegidoError(
                "El paro de emergencia (DETENER, código 12) no puede eliminarse por seguridad.",
                extra={"id_comando": id_comando},
            )

        if current_user.rol == "USUARIO" and cmd_obj.es_protegido_para_usuario():
            await run_in_threadpool(
                self._auditoria.registrar,
                id_actor=current_user.id_usuario,
                rol_actor=current_user.rol,
                accion="ELIMINAR_COMANDO_BASE",
                recurso_tipo="COMANDO",
                recurso_id=id_comando,
                resultado="DENEGADO",
                detalle={"motivo": "comando_base_protegido"},
            )
            raise HTTPException(
                status_code=403,
                detail="Los comandos físicos base están protegidos y no pueden eliminarse.",
            )

        try:
            await run_in_threadpool(self._comando_repo.eliminar_sp, id_comando)
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        await self._difundir_comandos_actualizados(id_vehiculo, motivo="COMANDO_ELIMINADO")

        await run_in_threadpool(
            self._auditoria.registrar,
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="ELIMINAR_COMANDO",
            recurso_tipo="COMANDO",
            recurso_id=id_comando,
            resultado="EXITO",
            detalle={"id_vehiculo": id_vehiculo, "nombre": existente["nombre"]},
        )
        return {"mensaje": "Comando eliminado correctamente."}


comando_service = ComandoService()
