from typing import Any, Optional

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from core.config import settings
from core.exceptions import ModeloInactivoError
from core.rate_limit import get_client_ip, rate_limiter
from domain.actores import ActorFactory
from domain.comandos import ComandoFactory
from repositories.base import BaseRepository
from repositories.comando_repository import ComandoRepository
from repositories.modelo_repository import ModeloRepository
from repositories.soporte_repository import SoporteRepository
from repositories.usuario_repository import UsuarioRepository
from repositories.vehiculo_repository import VehiculoRepository
from schemas.comandos import MovimientoRequest
from schemas.vehiculos import (
    AsignarPropietarioRequest,
    ModoExhibicionRequest,
    VehiculoBase,
    VehiculoUpdate,
)
from services.auditoria_service import AuditoriaService, auditoria_service
from services.auth_service import CurrentUser
from services.authz_service import AuthzService, authz_service
from services.base import BaseService
from services.demo_service import DemoService, demo_service
from services.invitado_service import InvitadoService, invitado_service
from ws_manager import ConnectionManager, manager


class VehiculoService(BaseService):
    """Servicio de dominio para el ciclo de vida, operación, historial y propiedad de vehículos IoT."""

    def __init__(
        self,
        vehiculo_repo: Optional[VehiculoRepository] = None,
        modelo_repo: Optional[ModeloRepository] = None,
        comando_repo: Optional[ComandoRepository] = None,
        usuario_repo: Optional[UsuarioRepository] = None,
        soporte_repo: Optional[SoporteRepository] = None,
        authz_svc: Optional[AuthzService] = None,
        invitado_svc: Optional[InvitadoService] = None,
        demo_svc: Optional[DemoService] = None,
        auditoria: Optional[AuditoriaService] = None,
        ws_manager: Optional[ConnectionManager] = None,
    ) -> None:
        super().__init__(auditoria_service=auditoria or auditoria_service)
        self._vehiculo_repo = vehiculo_repo or VehiculoRepository()
        self._modelo_repo = modelo_repo or ModeloRepository()
        self._comando_repo = comando_repo or ComandoRepository()
        self._usuario_repo = usuario_repo or UsuarioRepository()
        self._soporte_repo = soporte_repo or SoporteRepository()
        self._authz = authz_svc or authz_service
        self._invitado = invitado_svc or invitado_service
        self._demo = demo_svc or demo_service
        self._ws_manager = ws_manager or manager

    @property
    def nombre_servicio(self) -> str:
        return "vehiculo_service"

    def _sanitize_vehiculo_for_guest(self, v: dict[str, Any]) -> dict[str, Any]:
        return {
            "id_vehiculo": v["id_vehiculo"],
            "nombre": v["nombre"],
            "modelo": v["modelo"],
            "descripcion": v["descripcion"],
            "id_modelo": v["id_modelo"],
            "estado_comercial": v["estado_comercial"],
            "activo": v["activo"],
            "dispositivo_conectado": self._ws_manager.is_device_connected(int(v["id_vehiculo"])),
        }

    def obtener_historial(self, id_vehiculo: int, current_user: CurrentUser) -> dict[str, Any]:
        self._authz.assert_vehicle_operational_access(
            current_user,
            id_vehiculo,
            accion="CONSULTAR_HISTORIAL",
            allow_guest=False,
        )
        try:
            registros = self._vehiculo_repo.obtener_historial_limitado(id_vehiculo)
            return {"id_vehiculo": id_vehiculo, "historial": registros}
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

    async def registrar_movimiento(
        self,
        id_vehiculo: int,
        req: MovimientoRequest,
        request: Request,
        current_user: CurrentUser,
    ) -> dict[str, Any]:
        vehiculo, comando = await run_in_threadpool(
            self._authz.assert_command_execution_allowed,
            current_user,
            id_vehiculo,
            req.id_comando,
        )

        cmd_obj = ComandoFactory.desde_registro(comando)
        actor = ActorFactory.desde_usuario(current_user)
        codigo_fisico = cmd_obj.codigo_fisico

        if codigo_fisico != settings.DETENER_CODIGO_FISICO:
            rate_limiter.check(
                scope="vehiculo_movimiento",
                key=f"{get_client_ip(request)}:{current_user.id_usuario}",
                max_requests=60,
                window_seconds=60,
            )

        duracion_ms = int(cmd_obj.duracion_ms or 0)

        if current_user.rol == "USUARIO":
            await self._invitado.cerrar_sesion_activa_por_vehiculo(
                id_vehiculo,
                actor_id=current_user.id_usuario,
                actor_rol="USUARIO",
                motivo="TIENDA_RETOMO_CONTROL",
            )

        if codigo_fisico == settings.DETENER_CODIGO_FISICO:
            await self._demo.cancelar_demo_si_activa(id_vehiculo)

        origen = actor.obtener_origen_comando()
        conectado = self._ws_manager.is_device_connected(id_vehiculo)

        try:
            id_historial = await run_in_threadpool(
                self._vehiculo_repo.procesar_movimiento_individual,
                id_vehiculo,
                req.id_comando,
                conectado=conectado,
                origen=origen,
            )
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        evento = cmd_obj.construir_trama_hardware(
            id_vehiculo=id_vehiculo,
            origen=origen,
            id_historial=id_historial or None,
        )
        await self._ws_manager.broadcast_to_vehiculo(id_vehiculo, evento)

        accion_audit = None
        if codigo_fisico == settings.DETENER_CODIGO_FISICO and req.es_emergencia:
            accion_audit = "PARO_EMERGENCIA_DETENER"
        elif current_user.rol == "INVITADO":
            accion_audit = (
                "DETENER_VEHICULO"
                if codigo_fisico == settings.DETENER_CODIGO_FISICO
                else "EJECUTAR_COMANDO"
            )

        if accion_audit:
            detalle_mov: dict[str, Any] = {
                "id_vehiculo": id_vehiculo,
                "vehiculo": vehiculo.get("nombre"),
                "id_comando": cmd_obj.id_comando,
                "comando": cmd_obj.nombre,
                "codigo_fisico": codigo_fisico,
                "duracion_ms": duracion_ms,
            }
            if current_user.rol == "INVITADO":
                detalle_mov.update(actor.obtener_identificador_auditoria())
            await run_in_threadpool(
                self._auditoria.registrar,
                id_actor=current_user.id_usuario,
                rol_actor=current_user.rol,
                accion=accion_audit,
                recurso_tipo="VEHICULO",
                recurso_id=id_vehiculo,
                resultado="EXITO",
                detalle=detalle_mov,
            )

        return {
            "mensaje": "Movimiento registrado y notificado exitosamente.",
            "id_vehiculo": id_vehiculo,
            "id_comando": cmd_obj.id_comando,
            "codigo_fisico": codigo_fisico,
            "duracion_ms": duracion_ms,
            "id_historial": id_historial or None,
        }

    def listar_vehiculos(
        self,
        current_user: CurrentUser,
        *,
        estado_comercial: Optional[str] = None,
        id_modelo: Optional[int] = None,
        solo_activos: Optional[bool] = None,
    ) -> list[dict[str, Any]]:
        if current_user.rol == "USUARIO":
            rows = self._vehiculo_repo.listar_por_propietario(current_user.id_usuario)
            for r in rows:
                r["soporte_activo"] = bool(r["soporte_activo"])
                r["sesion_invitado_activa"] = bool(r["sesion_invitado_activa"])
                r["dispositivo_conectado"] = self._ws_manager.is_device_connected(int(r["id_vehiculo"]))
            return rows

        rows = self._vehiculo_repo.listar_admin(
            id_admin=current_user.id_usuario,
            estado_comercial=estado_comercial,
            id_modelo=id_modelo,
            solo_activos=solo_activos,
        )
        for r in rows:
            r["soporte_activo"] = bool(r["soporte_activo"])
            r["dispositivo_conectado"] = self._ws_manager.is_device_connected(int(r["id_vehiculo"]))
        return rows

    def obtener_vehiculo(self, id_vehiculo: int, current_user: CurrentUser) -> dict[str, Any]:
        vehiculo = self._authz.assert_vehicle_read_access(
            current_user, id_vehiculo, accion="VER_VEHICULO"
        )
        if current_user.rol == "INVITADO":
            return self._sanitize_vehiculo_for_guest(vehiculo)

        vehiculo["dispositivo_conectado"] = self._ws_manager.is_device_connected(id_vehiculo)
        if self._authz.is_owned_unit(vehiculo):
            vehiculo["soporte_activo"] = (
                self._authz.has_active_support(id_vehiculo, current_user.id_usuario)
                if current_user.rol == "ADMIN"
                else self._soporte_repo.tiene_soporte_activo_vehiculo(id_vehiculo)
            )
        else:
            vehiculo["soporte_activo"] = False
        return vehiculo

    def crear_vehiculo(self, req: VehiculoBase, current_user: CurrentUser) -> dict[str, Any]:
        modelo_texto = req.modelo
        if req.id_modelo is not None:
            m = self._modelo_repo.obtener_resumen_activo(req.id_modelo)
            if not m:
                raise HTTPException(status_code=400, detail="El modelo indicado no existe.")
            if not bool(m["activo"]):
                raise ModeloInactivoError(
                    "No se puede crear una unidad sobre un modelo inactivo.",
                    extra={"id_modelo": req.id_modelo},
                )
            if not modelo_texto:
                modelo_texto = m["nombre_comercial"]

        try:
            nuevo_id, comandos_clonados = self._vehiculo_repo.crear_con_capacidades(
                nombre=req.nombre.strip(),
                modelo_texto=modelo_texto or "",
                descripcion=req.descripcion,
                microcontrolador=req.microcontrolador,
                id_modelo=req.id_modelo,
                numero_serie=req.numero_serie.strip() if req.numero_serie else None,
                estado_comercial=req.estado_comercial,
            )
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        self._auditoria.registrar(
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="CREAR_VEHICULO",
            recurso_tipo="VEHICULO",
            recurso_id=nuevo_id,
            resultado="EXITO",
            detalle={
                "nombre": req.nombre,
                "id_modelo": req.id_modelo,
                "numero_serie": req.numero_serie,
                "estado_comercial": req.estado_comercial,
                "comandos_clonados": comandos_clonados,
            },
        )
        return {
            "mensaje": (
                f"Vehículo creado correctamente con {comandos_clonados} comandos base clonados."
                if comandos_clonados
                else "Vehículo creado correctamente."
            ),
            "id_vehiculo": nuevo_id,
            "comandos_clonados": comandos_clonados,
        }

    def _actualizar_vehiculo_db_sync(self, id_vehiculo: int, req: VehiculoUpdate) -> dict[str, Any]:
        actual = self._authz.get_vehiculo_or_404(id_vehiculo)

        modelo_texto = req.modelo
        if req.id_modelo is not None:
            m = self._modelo_repo.obtener_resumen_activo(req.id_modelo)
            if not m:
                raise HTTPException(status_code=400, detail="El modelo indicado no existe.")
            if not bool(m["activo"]) and req.id_modelo != actual.get("id_modelo"):
                raise ModeloInactivoError(
                    "No se puede asignar una unidad a un modelo inactivo.",
                    extra={"id_modelo": req.id_modelo},
                )
            if not modelo_texto:
                modelo_texto = m["nombre_comercial"]

        try:
            self._vehiculo_repo.actualizar_con_sp(
                id_vehiculo=id_vehiculo,
                nombre=req.nombre.strip(),
                modelo_texto=modelo_texto or "",
                descripcion=req.descripcion,
                microcontrolador=req.microcontrolador,
                activo=req.activo,
                id_modelo=req.id_modelo,
                numero_serie=req.numero_serie.strip() if req.numero_serie else None,
                estado_comercial=req.estado_comercial,
            )
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        return self._authz.get_vehiculo_or_404(id_vehiculo)

    async def actualizar_vehiculo(
        self,
        id_vehiculo: int,
        req: VehiculoUpdate,
        current_user: CurrentUser,
    ) -> dict[str, Any]:
        sesion_cancelada = False
        unidad_desactivada = (not req.activo) or req.estado_comercial == "INACTIVO"
        if req.estado_comercial != "EXHIBICION" or not req.activo:
            sesion_cancelada = await self._invitado.cerrar_sesion_activa_por_vehiculo(
                id_vehiculo,
                actor_id=current_user.id_usuario,
                actor_rol="ADMIN",
                motivo=f"ADMIN_CAMBIO_ESTADO_{req.estado_comercial}",
            )

        actualizado = await run_in_threadpool(self._actualizar_vehiculo_db_sync, id_vehiculo, req)

        if unidad_desactivada:
            await self._demo.cancelar_demo_si_activa(id_vehiculo)
            await self._invitado.emitir_detener_hardware(
                id_vehiculo,
                motivo="UNIDAD_DESACTIVADA",
                registrar_historial=False,
            )
            await self._ws_manager.close_matching_browsers(
                id_vehiculo=id_vehiculo,
                code=4410,
                error_code="UNIDAD_INACTIVA",
                reason="Unidad desactivada por administración.",
            )

        await run_in_threadpool(
            self._auditoria.registrar,
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="ACTUALIZAR_VEHICULO",
            recurso_tipo="VEHICULO",
            recurso_id=id_vehiculo,
            resultado="EXITO",
            detalle={
                "nombre": req.nombre,
                "id_modelo": req.id_modelo,
                "estado_comercial": actualizado["estado_comercial"],
                "activo": bool(actualizado["activo"]),
                "sesion_invitado_cancelada": sesion_cancelada,
            },
        )
        return {
            "mensaje": "Vehículo actualizado correctamente.",
            "sesion_invitado_cancelada": sesion_cancelada,
            "vehiculo": actualizado,
        }

    async def eliminar_vehiculo(self, id_vehiculo: int, current_user: CurrentUser) -> dict[str, Any]:
        await run_in_threadpool(self._authz.get_vehiculo_or_404, id_vehiculo)
        await self._invitado.cerrar_sesion_activa_por_vehiculo(
            id_vehiculo,
            actor_id=current_user.id_usuario,
            actor_rol="ADMIN",
            motivo="ADMIN_BAJA_VEHICULO",
        )
        await self._demo.cancelar_demo_si_activa(id_vehiculo)
        await self._invitado.emitir_detener_hardware(
            id_vehiculo,
            motivo="UNIDAD_DADA_DE_BAJA",
            registrar_historial=False,
        )
        await self._ws_manager.close_matching_browsers(
            id_vehiculo=id_vehiculo,
            code=4410,
            error_code="UNIDAD_INACTIVA",
            reason="Unidad dada de baja por administración.",
        )
        try:
            fila = await run_in_threadpool(self._vehiculo_repo.eliminar_sp, id_vehiculo)
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        modo_baja = fila.get("modo_baja", "BAJA_LOGICA") if fila else "BAJA_LOGICA"
        mensaje = fila.get("mensaje", "Vehículo procesado.") if fila else "Vehículo procesado."

        await run_in_threadpool(
            self._auditoria.registrar,
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="ELIMINAR_VEHICULO",
            recurso_tipo="VEHICULO",
            recurso_id=id_vehiculo,
            resultado="EXITO",
            detalle={"modo_baja": modo_baja},
        )
        return {"mensaje": mensaje, "modo_baja": modo_baja}

    def _asignar_propietario_db_sync(
        self,
        id_vehiculo: int,
        req: AsignarPropietarioRequest,
        id_admin: int,
    ) -> dict[str, Any]:
        self._authz.get_vehiculo_or_404(id_vehiculo)

        if req.id_nuevo_propietario is not None:
            cliente = self._usuario_repo.obtener_para_asignacion_propietario(req.id_nuevo_propietario)
            if not cliente or not bool(cliente["activo"]):
                raise HTTPException(status_code=400, detail="El propietario indicado no existe o está inactivo.")
            if cliente["rol"] != "USUARIO":
                raise HTTPException(
                    status_code=400,
                    detail="Solo se pueden asignar unidades a cuentas con rol USUARIO (comprador).",
                )

        estado_objetivo = req.nuevo_estado_comercial
        if req.id_nuevo_propietario is not None and not estado_objetivo:
            estado_objetivo = "VENDIDO"

        try:
            self._vehiculo_repo.asignar_propietario_sp(
                id_vehiculo=id_vehiculo,
                id_nuevo_propietario=req.id_nuevo_propietario,
                estado_objetivo=estado_objetivo,
                id_admin=id_admin,
                motivo=req.motivo,
            )
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        return self._authz.get_vehiculo_or_404(id_vehiculo)

    async def asignar_propietario(
        self,
        id_vehiculo: int,
        req: AsignarPropietarioRequest,
        current_user: CurrentUser,
    ) -> dict[str, Any]:
        actualizado = await run_in_threadpool(
            self._asignar_propietario_db_sync, id_vehiculo, req, current_user.id_usuario
        )

        sesion_cancelada = False
        if actualizado.get("estado_comercial") != "EXHIBICION":
            sesion_cancelada = await self._invitado.cerrar_sesion_activa_por_vehiculo(
                id_vehiculo,
                actor_id=current_user.id_usuario,
                actor_rol="ADMIN",
                motivo="ADMIN_ASIGNO_PROPIETARIO",
            )

        nuevo_prop_id = actualizado.get("id_propietario")
        closed_users = await self._ws_manager.close_matching_browsers(
            id_vehiculo=id_vehiculo,
            roles={"USUARIO"},
            exclude_user_id=int(nuevo_prop_id) if nuevo_prop_id is not None else None,
            code=4403,
            error_code="PROPIETARIO_CAMBIADO",
            reason="La unidad cambió de propietario.",
        )
        closed_admins = (
            await self._ws_manager.close_matching_browsers(
                id_vehiculo=id_vehiculo,
                roles={"ADMIN"},
                code=4403,
                error_code="PROPIETARIO_CAMBIADO",
                reason="Unidad asignada a propietario — requiere autorización de soporte.",
            )
            if nuevo_prop_id is not None
            else []
        )
        if closed_users or closed_admins:
            await self._demo.cancelar_demo_si_activa(id_vehiculo)
            await self._invitado.emitir_detener_hardware(
                id_vehiculo,
                motivo="CAMBIO_PROPIETARIO",
                registrar_historial=False,
            )

        return {
            "mensaje": "Asignación de propietario realizada correctamente.",
            "id_vehiculo": id_vehiculo,
            "id_propietario": actualizado["id_propietario"],
            "estado_comercial": actualizado["estado_comercial"],
            "sesion_invitado_cancelada": sesion_cancelada,
            "vehiculo": actualizado,
        }

    async def cambiar_modo_exhibicion(
        self,
        id_vehiculo: int,
        req: ModoExhibicionRequest,
        current_user: CurrentUser,
    ) -> dict[str, Any]:
        vehiculo = await run_in_threadpool(
            self._authz.assert_vehicle_read_access,
            current_user,
            id_vehiculo,
            accion="CAMBIAR_MODO_EXHIBICION",
        )

        estado_actual = vehiculo.get("estado_comercial")
        if not bool(vehiculo.get("activo")) or estado_actual == "INACTIVO":
            raise HTTPException(
                status_code=400,
                detail="No se puede cambiar el estado comercial de una unidad inactiva.",
            )

        if estado_actual not in ("VENDIDO", "EXHIBICION", "DISPONIBLE"):
            raise HTTPException(
                status_code=400,
                detail=f"Estado comercial no válido para cambio de exhibición: {estado_actual}.",
            )

        nuevo_estado = "EXHIBICION" if req.habilitar else "VENDIDO"
        sesion_cancelada = False

        if not req.habilitar:
            sesion_cancelada = await self._invitado.cerrar_sesion_activa_por_vehiculo(
                id_vehiculo,
                actor_id=current_user.id_usuario,
                actor_rol="USUARIO",
                motivo=req.motivo or "TIENDA_DESACTIVO_EXHIBICION",
            )
            await self._ws_manager.close_matching_browsers(
                id_vehiculo=id_vehiculo,
                roles={"INVITADO"},
                code=4403,
                error_code="EXHIBICION_DESHABILITADA",
                reason="Modo exhibición desactivado por el propietario.",
            )

        affected = await run_in_threadpool(
            self._vehiculo_repo.actualizar_estado_comercial,
            id_vehiculo=id_vehiculo,
            id_propietario=current_user.id_usuario,
            nuevo_estado=nuevo_estado,
        )

        actualizado = await run_in_threadpool(self._authz.get_vehiculo_or_404, id_vehiculo)
        if actualizado.get("estado_comercial") != nuevo_estado:
            raise HTTPException(
                status_code=500,
                detail="No se pudo confirmar la actualización de estado_comercial en la base de datos.",
            )

        await run_in_threadpool(
            self._auditoria.registrar,
            id_actor=current_user.id_usuario,
            rol_actor="USUARIO",
            accion="CAMBIAR_MODO_EXHIBICION",
            recurso_tipo="VEHICULO",
            recurso_id=id_vehiculo,
            resultado="EXITO",
            detalle={
                "estado_anterior": estado_actual,
                "estado_nuevo": nuevo_estado,
                "filas_actualizadas": affected,
                "sesion_invitado_cancelada": sesion_cancelada,
                "motivo": req.motivo,
            },
        )

        msg = (
            "Unidad habilitada en modo EXHIBICION para pruebas de invitados en mostrador."
            if req.habilitar
            else (
                "Modo exhibición desactivado (VENDIDO). Sesión de invitado activa detenida y cerrada."
                if sesion_cancelada
                else "Modo exhibición desactivado; unidad actualizada a estado VENDIDO."
            )
        )
        return {
            "mensaje": msg,
            "id_vehiculo": id_vehiculo,
            "estado_comercial": actualizado["estado_comercial"],
            "sesion_invitado_cancelada": sesion_cancelada,
            "vehiculo": actualizado,
        }

    def obtener_historial_propietarios(self, id_vehiculo: int) -> list[dict[str, Any]]:
        self._authz.get_vehiculo_or_404(id_vehiculo)
        return self._vehiculo_repo.obtener_historial_propietarios(id_vehiculo)

    def obtener_estado(self, id_vehiculo: int, current_user: CurrentUser) -> list[dict[str, Any]]:
        self._authz.assert_vehicle_operational_access(
            current_user,
            id_vehiculo,
            accion="CONSULTAR_ESTADO",
            allow_guest=True,
        )
        rows = self._vehiculo_repo.obtener_estado_sp(id_vehiculo)
        conectado_real = self._ws_manager.is_device_connected(id_vehiculo)
        for row in rows:
            row["conectado"] = conectado_real
        return rows

    def obtener_estado_ws_inicial(self, id_vehiculo: int) -> list[dict[str, Any]]:
        return self._vehiculo_repo.obtener_estado_sp(id_vehiculo)

    def verificar_vehiculo_dispositivo(self, id_vehiculo: int) -> bool:
        vehiculo = self._vehiculo_repo.obtener_estado_basico(id_vehiculo)
        return bool(vehiculo and bool(vehiculo["activo"]))

    def set_dispositivo_conectado(self, id_vehiculo: int, conectado: bool) -> None:
        self._vehiculo_repo.actualizar_conectado_dispositivo(id_vehiculo, conectado)

    def ejecutar_comando_ws_sync(
        self,
        current_user: CurrentUser,
        id_vehiculo: int,
        data: dict[str, Any],
        *,
        conectado: bool,
    ) -> dict[str, Any]:
        user_row = self._usuario_repo.obtener_estado_sesion_ws(current_user.id_usuario)
        if (
            not user_row
            or not bool(user_row["activo"])
            or str(user_row["rol"]) != current_user.rol
            or int(user_row["token_version"]) != current_user.token_version
        ):
            return {"__revoke__": "Tu cuenta fue desactivada o tus permisos cambiaron."}

        raw_cmd_id = data.get("id_comando")
        id_comando_target: Optional[int] = int(raw_cmd_id) if raw_cmd_id is not None else None
        if id_comando_target is None:
            raw_cf = data.get("codigo_fisico") if data.get("codigo_fisico") is not None else data.get("codigo")
            if raw_cf is None:
                raise HTTPException(status_code=400, detail="Comando WebSocket sin id_comando ni codigo_fisico.")
            id_comando_target = self._comando_repo.resolver_id_por_codigo_fisico(id_vehiculo, int(raw_cf))
            if id_comando_target is None:
                raise HTTPException(status_code=404, detail="Comando no encontrado.")

        vehiculo, comando = self._authz.assert_command_execution_allowed(
            current_user,
            id_vehiculo,
            id_comando_target,
        )
        cmd_obj = ComandoFactory.desde_registro(comando)
        actor = ActorFactory.desde_usuario(current_user)
        codigo_fisico = cmd_obj.codigo_fisico
        duracion_ms = int(cmd_obj.duracion_ms or 0)
        origen = actor.obtener_origen_comando(via_ws=True)

        id_historial = self._vehiculo_repo.procesar_movimiento_individual(
            id_vehiculo,
            cmd_obj.id_comando,
            conectado=conectado,
            origen=origen,
        )

        es_emergencia = bool(data.get("es_emergencia"))
        accion_audit = None
        if codigo_fisico == settings.DETENER_CODIGO_FISICO and es_emergencia:
            accion_audit = "PARO_EMERGENCIA_DETENER"
        elif current_user.rol == "INVITADO":
            accion_audit = (
                "DETENER_VEHICULO"
                if codigo_fisico == settings.DETENER_CODIGO_FISICO
                else "EJECUTAR_COMANDO"
            )
        if accion_audit:
            detalle_mov: dict[str, Any] = {
                "id_vehiculo": id_vehiculo,
                "vehiculo": vehiculo.get("nombre"),
                "id_comando": cmd_obj.id_comando,
                "comando": cmd_obj.nombre,
                "codigo_fisico": codigo_fisico,
                "duracion_ms": duracion_ms,
                "canal": "WSS",
            }
            if current_user.rol == "INVITADO":
                detalle_mov.update(actor.obtener_identificador_auditoria())
            self._auditoria.registrar(
                id_actor=current_user.id_usuario,
                rol_actor=current_user.rol,
                accion=accion_audit,
                recurso_tipo="VEHICULO",
                recurso_id=id_vehiculo,
                resultado="EXITO",
                detalle=detalle_mov,
            )

        return {
            "codigo_fisico": codigo_fisico,
            "evento": cmd_obj.construir_trama_hardware(
                id_vehiculo=id_vehiculo,
                origen=origen,
                id_historial=id_historial or None,
            ),
        }


vehiculo_service = VehiculoService()
