import asyncio
from datetime import datetime
from typing import Any, Optional

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from core.config import settings
from core.exceptions import CodedHTTPException
from domain.actores import ActorFactory
from repositories.base import BaseRepository
from repositories.comando_repository import ComandoRepository
from repositories.demo_repository import DemoRepository
from repositories.vehiculo_repository import VehiculoRepository
from schemas.demos import DemoBase, DemoUpdate, MovimientoDemoBase
from services.auditoria_service import AuditoriaService, auditoria_service
from services.auth_service import CurrentUser
from services.authz_service import AuthzService, authz_service
from services.base import BaseService
from services.invitado_service import InvitadoService, invitado_service
from ws_manager import ConnectionManager, manager


class DemoService(BaseService):
    """
    Servicio de dominio para demos (`FABRICA` / `PRIVADA`), sus movimientos
    y el motor asíncrono de ejecución/cancelación en tiempo real por vehículo.
    """

    def __init__(
        self,
        demo_repo: Optional[DemoRepository] = None,
        vehiculo_repo: Optional[VehiculoRepository] = None,
        comando_repo: Optional[ComandoRepository] = None,
        authz_svc: Optional[AuthzService] = None,
        invitado_svc: Optional[InvitadoService] = None,
        auditoria: Optional[AuditoriaService] = None,
        ws_manager: Optional[ConnectionManager] = None,
    ) -> None:
        super().__init__(auditoria_service=auditoria or auditoria_service)
        self._demo_repo = demo_repo or DemoRepository()
        self._vehiculo_repo = vehiculo_repo or VehiculoRepository()
        self._comando_repo = comando_repo or ComandoRepository()
        self._authz = authz_svc or authz_service
        self._invitado = invitado_svc or invitado_service
        self._ws_manager = ws_manager or manager
        self._demos_activas: dict[int, asyncio.Task] = {}

    @property
    def nombre_servicio(self) -> str:
        return "demo_service"

    @property
    def demos_activas(self) -> dict[int, asyncio.Task]:
        return self._demos_activas

    async def cancelar_demo_si_activa(self, id_vehiculo: int) -> bool:
        """Cancela una DEMO activa (usado por prioridad absoluta de DETENER y revocaciones)."""
        tarea = self._demos_activas.get(id_vehiculo)
        if tarea and not tarea.done():
            tarea.cancel()
            return True
        return False

    # ------------------------------------------------------------------
    # CRUD Demos y Movimientos
    # ------------------------------------------------------------------
    def listar_demos(self, id_vehiculo: int, current_user: CurrentUser) -> list[dict[str, Any]]:
        if current_user.rol == "INVITADO":
            self._authz.assert_vehicle_operational_access(
                current_user, id_vehiculo, accion="VER_DEMOS", allow_guest=True
            )
            return self._demo_repo.listar_para_invitado(id_vehiculo, settings.DETENER_CODIGO_FISICO)

        vehiculo = self._authz.assert_vehicle_read_access(
            current_user, id_vehiculo, accion="VER_DEMOS"
        )
        todas = self._demo_repo.listar_por_vehiculo_sp(id_vehiculo)

        if current_user.rol == "USUARIO":
            return [
                d
                for d in todas
                if bool(d.get("activo"))
                and (
                    d["tipo"] == "FABRICA"
                    or (d["tipo"] == "PRIVADA" and int(d.get("id_propietario") or 0) == current_user.id_usuario)
                )
            ]

        if self._authz.is_owned_unit(vehiculo):
            tiene_soporte = self._authz.has_active_support(id_vehiculo, current_user.id_usuario)
            if not tiene_soporte:
                return [d for d in todas if d["tipo"] == "FABRICA"]
            return todas

        return [d for d in todas if d["tipo"] == "FABRICA"]

    async def crear_demo(
        self,
        id_vehiculo: int,
        req: DemoBase,
        current_user: CurrentUser,
    ) -> dict[str, Any]:
        vehiculo = await run_in_threadpool(
            self._authz.assert_vehicle_read_access,
            current_user,
            id_vehiculo,
            accion="CREAR_DEMO",
        )
        actor = ActorFactory.desde_usuario(current_user)

        if not actor.puede_crear_demo_tipo(req.tipo):
            if current_user.rol == "ADMIN":
                await run_in_threadpool(
                    self._auditoria.registrar,
                    id_actor=current_user.id_usuario,
                    rol_actor=current_user.rol,
                    accion="CREAR_DEMO_PRIVADA",
                    recurso_tipo="VEHICULO",
                    recurso_id=id_vehiculo,
                    resultado="DENEGADO",
                    detalle={"motivo": "admin_no_puede_crear_demos_privadas"},
                )
                raise HTTPException(
                    status_code=403,
                    detail="El administrador solo puede gestionar demos de tipo FABRICA.",
                )
            await run_in_threadpool(
                self._auditoria.registrar,
                id_actor=current_user.id_usuario,
                rol_actor=current_user.rol,
                accion="CREAR_DEMO_FABRICA",
                recurso_tipo="VEHICULO",
                recurso_id=id_vehiculo,
                resultado="DENEGADO",
                detalle={"motivo": "usuario_solo_puede_crear_demos_privadas"},
            )
            raise HTTPException(
                status_code=403,
                detail="Solo puedes crear demos de tipo PRIVADA en tus unidades.",
            )

        if current_user.rol == "ADMIN":
            id_modelo = req.id_modelo if req.id_modelo is not None else vehiculo.get("id_modelo")
            try:
                nuevo_id = await run_in_threadpool(
                    self._demo_repo.crear_fabrica_sp,
                    id_vehiculo=id_vehiculo,
                    nombre=req.nombre.strip(),
                    descripcion=req.descripcion,
                    id_modelo=id_modelo,
                )
            except Exception as exc:
                raise BaseRepository.translate_mysql_error(exc)
            tipo_final = "FABRICA"
        else:
            try:
                nuevo_id = await run_in_threadpool(
                    self._demo_repo.crear_privada,
                    id_vehiculo=id_vehiculo,
                    nombre=req.nombre.strip(),
                    descripcion=req.descripcion,
                    id_propietario=current_user.id_usuario,
                    id_modelo=vehiculo.get("id_modelo"),
                )
            except Exception as exc:
                raise BaseRepository.translate_mysql_error(exc)
            tipo_final = "PRIVADA"

        await self._ws_manager.broadcast_demos_actualizadas(id_vehiculo, motivo="DEMO_CREADA")
        await run_in_threadpool(
            self._auditoria.registrar,
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="CREAR_DEMO",
            recurso_tipo="DEMO",
            recurso_id=nuevo_id,
            resultado="EXITO",
            detalle={"id_vehiculo": id_vehiculo, "tipo": tipo_final, "nombre": req.nombre},
        )
        return {"mensaje": "Demo creada correctamente.", "id_demo": int(nuevo_id), "tipo": tipo_final}

    async def actualizar_demo(
        self,
        id_demo: int,
        req: DemoUpdate,
        current_user: CurrentUser,
    ) -> dict[str, str]:
        demo, _ = await run_in_threadpool(
            self._authz.assert_demo_write_access,
            current_user,
            id_demo,
            accion="ACTUALIZAR_DEMO",
        )
        try:
            await run_in_threadpool(
                self._demo_repo.actualizar_sp,
                id_demo=id_demo,
                nombre=req.nombre.strip(),
                descripcion=req.descripcion,
                activo=req.activo,
            )
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        id_vehiculo = int(demo["id_vehiculo"])
        if not req.activo:
            if await self.cancelar_demo_si_activa(id_vehiculo):
                await self._invitado.emitir_detener_hardware(
                    id_vehiculo,
                    motivo="DEMO_DESACTIVADA",
                    registrar_historial=False,
                )
        await self._ws_manager.broadcast_demos_actualizadas(id_vehiculo, motivo="DEMO_ACTUALIZADA")

        await run_in_threadpool(
            self._auditoria.registrar,
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="ACTUALIZAR_DEMO",
            recurso_tipo="DEMO",
            recurso_id=id_demo,
            resultado="EXITO",
            detalle={"tipo": demo["tipo"], "activo": req.activo},
        )
        return {"mensaje": "Demo actualizada correctamente."}

    async def eliminar_demo(
        self,
        id_demo: int,
        current_user: CurrentUser,
    ) -> dict[str, str]:
        demo, _ = await run_in_threadpool(
            self._authz.assert_demo_write_access,
            current_user,
            id_demo,
            accion="ELIMINAR_DEMO",
        )
        id_vehiculo = int(demo["id_vehiculo"])
        try:
            await run_in_threadpool(self._demo_repo.eliminar_sp, id_demo)
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        if await self.cancelar_demo_si_activa(id_vehiculo):
            await self._invitado.emitir_detener_hardware(
                id_vehiculo,
                motivo="DEMO_ELIMINADA",
                registrar_historial=False,
            )
        await self._ws_manager.broadcast_demos_actualizadas(id_vehiculo, motivo="DEMO_ELIMINADA")

        await run_in_threadpool(
            self._auditoria.registrar,
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="ELIMINAR_DEMO",
            recurso_tipo="DEMO",
            recurso_id=id_demo,
            resultado="EXITO",
            detalle={"tipo": demo["tipo"], "id_vehiculo": demo["id_vehiculo"]},
        )
        return {"mensaje": "Demo eliminada correctamente."}

    def listar_movimientos(self, id_demo: int, current_user: CurrentUser) -> list[dict[str, Any]]:
        self._authz.assert_demo_read_access(current_user, id_demo)
        return self._demo_repo.obtener_movimientos_sp(id_demo)

    def agregar_movimiento(
        self,
        id_demo: int,
        req: MovimientoDemoBase,
        current_user: CurrentUser,
    ) -> dict[str, str]:
        demo, _ = self._authz.assert_demo_write_access(
            current_user, id_demo, accion="AGREGAR_MOVIMIENTO_DEMO"
        )
        self._authz.assert_command_belongs_to_demo_vehicle(current_user, demo, req.id_comando)
        try:
            self._demo_repo.agregar_movimiento_sp(
                id_demo=id_demo,
                id_comando=req.id_comando,
                orden=req.orden,
                duracion_ms=req.duracion_ms,
                pausa_ms=req.pausa_ms,
            )
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        self._auditoria.registrar(
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="AGREGAR_MOVIMIENTO_DEMO",
            recurso_tipo="DEMO",
            recurso_id=id_demo,
            resultado="EXITO",
            detalle={"id_comando": req.id_comando, "orden": req.orden, "duracion_ms": req.duracion_ms},
        )
        return {"mensaje": "Movimiento de demo agregado correctamente."}

    def reordenar_movimientos(
        self,
        id_demo: int,
        orden_ids: list[int],
        current_user: CurrentUser,
    ) -> dict[str, Any]:
        self._authz.assert_demo_write_access(
            current_user, id_demo, accion="REORDENAR_MOVIMIENTOS_DEMO"
        )
        try:
            movimientos = self._demo_repo.reordenar_movimientos(id_demo, orden_ids)
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        self._auditoria.registrar(
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="REORDENAR_MOVIMIENTOS_DEMO",
            recurso_tipo="DEMO",
            recurso_id=id_demo,
            resultado="EXITO",
            detalle={"orden_ids": orden_ids},
        )
        return {"mensaje": "Pasos de demo reordenados correctamente.", "movimientos": movimientos}

    def actualizar_movimiento(
        self,
        id_demo_movimiento: int,
        req: MovimientoDemoBase,
        current_user: CurrentUser,
    ) -> dict[str, str]:
        mov = self._authz.get_demo_movimiento_or_404(id_demo_movimiento)
        demo, _ = self._authz.assert_demo_write_access(
            current_user, int(mov["id_demo"]), accion="ACTUALIZAR_MOVIMIENTO_DEMO"
        )
        self._authz.assert_command_belongs_to_demo_vehicle(current_user, demo, req.id_comando)
        try:
            self._demo_repo.actualizar_movimiento_sp(
                id_demo_movimiento=id_demo_movimiento,
                id_comando=req.id_comando,
                orden=req.orden,
                duracion_ms=req.duracion_ms,
                pausa_ms=req.pausa_ms,
            )
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        self._auditoria.registrar(
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="ACTUALIZAR_MOVIMIENTO_DEMO",
            recurso_tipo="DEMO_MOVIMIENTO",
            recurso_id=id_demo_movimiento,
            resultado="EXITO",
            detalle={"id_demo": mov["id_demo"], "id_comando": req.id_comando, "orden": req.orden},
        )
        return {"mensaje": "Movimiento de demo actualizado correctamente."}

    def eliminar_movimiento(
        self,
        id_demo_movimiento: int,
        current_user: CurrentUser,
    ) -> dict[str, str]:
        mov = self._authz.get_demo_movimiento_or_404(id_demo_movimiento)
        self._authz.assert_demo_write_access(
            current_user, int(mov["id_demo"]), accion="ELIMINAR_MOVIMIENTO_DEMO"
        )
        try:
            self._demo_repo.eliminar_movimiento_sp(id_demo_movimiento)
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        self._auditoria.registrar(
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="ELIMINAR_MOVIMIENTO_DEMO",
            recurso_tipo="DEMO_MOVIMIENTO",
            recurso_id=id_demo_movimiento,
            resultado="EXITO",
            detalle={"id_demo": mov["id_demo"]},
        )
        return {"mensaje": "Movimiento de demo eliminado correctamente."}

    # ------------------------------------------------------------------
    # Motor asíncrono de ejecución de DEMOs en tiempo real
    # ------------------------------------------------------------------
    def _check_demo_step_runtime_state(
        self,
        id_vehiculo: int,
        id_demo: int,
        id_demo_movimiento: int,
        id_comando: int,
    ) -> tuple[bool, str, str, str]:
        vehiculo = self._vehiculo_repo.obtener_estado_basico(id_vehiculo)
        if not vehiculo or not bool(vehiculo["activo"]) or vehiculo.get("estado_comercial") == "INACTIVO":
            return False, "UNIDAD_INACTIVA", "", "La unidad fue desactivada y la rutina se detuvo."

        demo_activa = self._demo_repo.obtener_estado_activo(id_demo)
        if not demo_activa:
            return False, "DEMO_INACTIVA", "", "La rutina fue desactivada y se detuvo por seguridad."

        if not self._demo_repo.existe_paso(id_demo_movimiento):
            return False, "DEMO_MODIFICADA", "", "La secuencia de la rutina fue modificada y se detuvo."

        comando = self._comando_repo.obtener_estado_minimo(id_comando)
        if not comando:
            return False, "COMANDO_INACTIVO", "", "Un movimiento de la rutina fue eliminado y se detuvo."

        try:
            self._authz.assert_command_and_base_active(
                comando,
                id_vehiculo,
                detail_override=f"La demo se detuvo porque '{comando['nombre']}' fue deshabilitado.",
            )
        except CodedHTTPException as exc:
            return False, exc.code, str(comando.get("nombre") or ""), str(exc.detail)

        return True, "", "", ""

    async def iniciar_demo_http(
        self,
        id_vehiculo: int,
        id_demo: int,
        current_user: CurrentUser,
    ) -> dict[str, Any]:
        vehiculo, demo = await run_in_threadpool(
            self._authz.assert_demo_execute_access,
            current_user,
            id_vehiculo,
            id_demo,
        )

        if id_vehiculo in self._demos_activas and not self._demos_activas[id_vehiculo].done():
            raise HTTPException(status_code=409, detail="Ya hay una DEMO en ejecución para este vehículo.")

        movimientos = await run_in_threadpool(self._demo_repo.obtener_movimientos_sp, id_demo)
        if not movimientos:
            raise HTTPException(status_code=404, detail="La DEMO no tiene movimientos configurados.")

        if current_user.rol == "USUARIO":
            await self._invitado.cerrar_sesion_activa_por_vehiculo(
                id_vehiculo,
                actor_id=current_user.id_usuario,
                actor_rol="USUARIO",
                motivo="TIENDA_INICIO_DEMO",
            )

        detalle_demo = {
            "id_vehiculo": id_vehiculo,
            "vehiculo": vehiculo.get("nombre"),
            "nombre_demo": demo.get("nombre"),
            "tipo_demo": demo["tipo"],
            "pasos": len(movimientos),
        }
        if current_user.rol == "INVITADO":
            detalle_demo["id_sesion"] = current_user.id_sesion_invitado
            detalle_demo["identificador"] = current_user.identificador_invitado

        await run_in_threadpool(
            self._auditoria.registrar,
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="INICIAR_DEMO",
            recurso_tipo="DEMO",
            recurso_id=id_demo,
            resultado="EXITO",
            detalle=detalle_demo,
        )

        tarea = asyncio.create_task(self.ejecutar_secuencia_demo(id_vehiculo, id_demo, movimientos))
        self._demos_activas[id_vehiculo] = tarea
        return {"mensaje": "DEMO iniciada en segundo plano vía WebSocket.", "id_demo": id_demo}

    async def cancelar_demo_http(
        self,
        id_vehiculo: int,
        current_user: CurrentUser,
    ) -> dict[str, str]:
        vehiculo = await run_in_threadpool(
            self._authz.assert_vehicle_operational_access,
            current_user,
            id_vehiculo,
            accion="CANCELAR_DEMO",
            allow_guest=True,
        )

        tarea = self._demos_activas.get(id_vehiculo)
        if not tarea or tarea.done():
            raise HTTPException(status_code=400, detail="No hay ninguna DEMO activa para cancelar.")

        tarea.cancel()
        await self._invitado.emitir_detener_hardware(
            id_vehiculo,
            motivo="CANCELACION_DEMO",
            registrar_historial=False,
        )
        await self._ws_manager.broadcast_to_vehiculo(
            id_vehiculo,
            {
                "evento": "FIN_DEMO",
                "id_vehiculo": id_vehiculo,
                "cancelada": True,
                "timestamp": datetime.now().isoformat(),
            },
        )

        detalle_cancel = {
            "id_vehiculo": id_vehiculo,
            "vehiculo": vehiculo.get("nombre"),
            "motivo": "cancelacion_manual",
        }
        if current_user.rol == "INVITADO":
            detalle_cancel["id_sesion"] = current_user.id_sesion_invitado
            detalle_cancel["identificador"] = current_user.identificador_invitado

        await run_in_threadpool(
            self._auditoria.registrar,
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="CANCELAR_DEMO",
            recurso_tipo="VEHICULO",
            recurso_id=id_vehiculo,
            resultado="EXITO",
            detalle=detalle_cancel,
        )
        return {"mensaje": "Solicitud de cancelación de DEMO enviada y hardware detenido."}

    async def ejecutar_secuencia_demo(self, id_vehiculo: int, id_demo: int, movimientos: list) -> None:
        try:
            await self._ws_manager.broadcast_to_vehiculo(
                id_vehiculo,
                {
                    "evento": "INICIO_DEMO",
                    "id_vehiculo": id_vehiculo,
                    "id_demo": id_demo,
                    "timestamp": datetime.now().isoformat(),
                },
            )

            pasos_despachados = 0
            for mov in movimientos:
                id_cmd = int(mov["id_comando"])
                id_demo_mov = int(mov["id_demo_movimiento"])
                ok_paso, stop_code, stop_cmd_name, stop_detail = await run_in_threadpool(
                    self._check_demo_step_runtime_state,
                    id_vehiculo,
                    id_demo,
                    id_demo_mov,
                    id_cmd,
                )
                if not ok_paso:
                    if pasos_despachados > 0:
                        await self._invitado.emitir_detener_hardware(
                            id_vehiculo,
                            motivo="DEMO_INTERRUMPIDA_ESTADO_INACTIVO",
                            registrar_historial=False,
                        )
                    await self._ws_manager.broadcast_to_vehiculo(
                        id_vehiculo,
                        {
                            "evento": "DEMO_INTERRUMPIDA",
                            "code": stop_code,
                            "id_vehiculo": id_vehiculo,
                            "id_demo": id_demo,
                            "comando": stop_cmd_name or None,
                            "detail": stop_detail,
                            "timestamp": datetime.now().isoformat(),
                        },
                        include_devices=False,
                        include_browsers=True,
                    )
                    await self._ws_manager.broadcast_to_vehiculo(
                        id_vehiculo,
                        {
                            "evento": "FIN_DEMO",
                            "id_vehiculo": id_vehiculo,
                            "id_demo": id_demo,
                            "interrumpida": True,
                            "timestamp": datetime.now().isoformat(),
                        },
                        include_devices=False,
                        include_browsers=True,
                    )
                    return

                codigo_fisico = int(mov.get("codigo_fisico") or mov.get("codigo") or id_cmd)
                codigo_logico = int(mov.get("codigo") or codigo_fisico)
                duracion_ms = int(mov["duracion_ms"])
                pausa_ms = int(mov["pausa_ms"])

                await run_in_threadpool(
                    self._vehiculo_repo.actualizar_estado_simple,
                    id_vehiculo,
                    id_cmd,
                    conectado=self._ws_manager.is_device_connected(id_vehiculo),
                )

                await self._ws_manager.broadcast_to_vehiculo(
                    id_vehiculo,
                    {
                        "evento": "MOVIMIENTO_DEMO",
                        "id_vehiculo": id_vehiculo,
                        "id_demo": id_demo,
                        "orden": int(mov["orden"]),
                        "id_comando": id_cmd,
                        "codigo": codigo_fisico,
                        "codigo_fisico": codigo_fisico,
                        "codigo_logico": codigo_logico,
                        "comando": mov.get("comando", mov.get("nombre")),
                        "duracion_ms": duracion_ms,
                        "pausa_ms": pausa_ms,
                        "timestamp": datetime.now().isoformat(),
                    },
                )
                pasos_despachados += 1

                tiempo_espera = (duracion_ms + pausa_ms) / 1000.0
                await asyncio.sleep(tiempo_espera)

            await self._invitado.emitir_detener_hardware(
                id_vehiculo,
                motivo="FIN_DEMO",
                registrar_historial=False,
            )
            await self._ws_manager.broadcast_to_vehiculo(
                id_vehiculo,
                {
                    "evento": "FIN_DEMO",
                    "id_vehiculo": id_vehiculo,
                    "id_demo": id_demo,
                    "timestamp": datetime.now().isoformat(),
                },
            )
        except asyncio.CancelledError:
            await self._ws_manager.broadcast_to_vehiculo(
                id_vehiculo,
                {
                    "evento": "DEMO_CANCELADA",
                    "id_vehiculo": id_vehiculo,
                    "id_demo": id_demo,
                    "timestamp": datetime.now().isoformat(),
                },
            )
        finally:
            self._demos_activas.pop(id_vehiculo, None)


demo_service = DemoService()


async def cancelar_demo_si_activa(id_vehiculo: int) -> bool:
    return await demo_service.cancelar_demo_si_activa(id_vehiculo)


async def ejecutar_secuencia_demo(id_vehiculo: int, id_demo: int, movimientos: list) -> None:
    await demo_service.ejecutar_secuencia_demo(id_vehiculo, id_demo, movimientos)
