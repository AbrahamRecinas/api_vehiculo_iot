import asyncio
from datetime import datetime
import json
import logging
from typing import Any, Dict, Optional
import uuid

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from core.config import settings
from core.security import create_access_token
from repositories.base import BaseRepository
from repositories.comando_repository import ComandoRepository
from repositories.invitado_repository import InvitadoRepository
from repositories.modelo_repository import ModeloRepository
from repositories.usuario_repository import UsuarioRepository
from repositories.vehiculo_repository import VehiculoRepository
from services.auditoria_service import AuditoriaService, auditoria_service
from services.auth_service import AuthService, CurrentUser, auth_service
from services.authz_service import AuthzService, authz_service
from services.base import BaseService
from ws_manager import ConnectionManager, manager

logger = logging.getLogger(__name__)


class InvitadoService(BaseService):
    """Servicio de dominio para catálogo público de exhibición, sesiones de invitado y freno DETENER."""

    def __init__(
        self,
        invitado_repo: Optional[InvitadoRepository] = None,
        modelo_repo: Optional[ModeloRepository] = None,
        vehiculo_repo: Optional[VehiculoRepository] = None,
        comando_repo: Optional[ComandoRepository] = None,
        usuario_repo: Optional[UsuarioRepository] = None,
        auth_svc: Optional[AuthService] = None,
        authz_svc: Optional[AuthzService] = None,
        auditoria: Optional[AuditoriaService] = None,
        ws_manager: Optional[ConnectionManager] = None,
    ) -> None:
        super().__init__(auditoria_service=auditoria or auditoria_service)
        self._invitado_repo = invitado_repo or InvitadoRepository()
        self._modelo_repo = modelo_repo or ModeloRepository()
        self._vehiculo_repo = vehiculo_repo or VehiculoRepository()
        self._comando_repo = comando_repo or ComandoRepository()
        self._usuario_repo = usuario_repo or UsuarioRepository()
        self._auth = auth_svc or auth_service
        self._authz = authz_svc or authz_service
        self._ws_manager = ws_manager or manager

    @property
    def nombre_servicio(self) -> str:
        return "invitado_service"

    def _persistir_detener_sync(
        self,
        id_vehiculo: int,
        *,
        conectado: bool,
        registrar_historial: bool,
        origen: str,
    ) -> Optional[Dict[str, Any]]:
        cmd_detener = self._comando_repo.obtener_comando_detener(id_vehiculo)
        id_comando = int(cmd_detener["id_comando"]) if cmd_detener else None
        if id_comando is not None:
            try:
                if registrar_historial:
                    self._vehiculo_repo.procesar_movimiento_individual(
                        id_vehiculo,
                        id_comando,
                        conectado=conectado,
                        origen=origen,
                    )
                else:
                    self._vehiculo_repo.actualizar_estado_simple(
                        id_vehiculo,
                        id_comando,
                        conectado=conectado,
                    )
            except Exception as exc:
                logger.warning("No se pudo persistir estado DETENER para vehículo %s: %s", id_vehiculo, exc)
        return cmd_detener

    async def emitir_detener_hardware(
        self,
        id_vehiculo: int,
        *,
        motivo: str = "DETENER_AUTOMATICO",
        registrar_historial: bool = False,
        origen: str = "SISTEMA",
    ) -> None:
        """Emite comando físico DETENER (código 12) con prioridad absoluta sin bloquear el event loop."""
        conectado = self._ws_manager.is_device_connected(id_vehiculo)
        cmd_detener = await run_in_threadpool(
            self._persistir_detener_sync,
            id_vehiculo,
            conectado=conectado,
            registrar_historial=registrar_historial,
            origen=origen,
        )
        id_comando = int(cmd_detener["id_comando"]) if cmd_detener else None

        payload = {
            "tipo": "MOVIMIENTO_INDIVIDUAL",
            "evento": "MOVIMIENTO_INDIVIDUAL",
            "id_vehiculo": id_vehiculo,
            "id_comando": id_comando or settings.DETENER_CODIGO_FISICO,
            "codigo": settings.DETENER_CODIGO_FISICO,
            "codigo_fisico": settings.DETENER_CODIGO_FISICO,
            "codigo_logico": int(cmd_detener["codigo"]) if cmd_detener else settings.DETENER_CODIGO_FISICO,
            "comando": cmd_detener["nombre"] if cmd_detener else "DETENER",
            "duracion_ms": 0,
            "motivo": motivo,
            "timestamp": datetime.now().isoformat(),
        }
        await self._ws_manager.broadcast_to_vehiculo(id_vehiculo, payload)

    def catalogo_publico_modelos(self) -> list[dict[str, Any]]:
        modelos = self._modelo_repo.listar_publicos()
        for m in modelos:
            if isinstance(m.get("capacidades_json"), str):
                try:
                    m["capacidades_json"] = json.loads(m["capacidades_json"])
                except Exception:
                    pass
            m["capacidades"] = self._modelo_repo.listar_capacidades_publicas(m["id_modelo"])
        return modelos

    def catalogo_publico_exhibicion(self) -> list[dict[str, Any]]:
        self._invitado_repo.expirar_vencidas()
        unidades = self._invitado_repo.listar_exhibicion_publica()
        resultado: list[dict[str, Any]] = []
        for u in unidades:
            ocupada = u["sesion_activa_id"] is not None
            resultado.append(
                {
                    "id_vehiculo": int(u["id_vehiculo"]),
                    "nombre": u["nombre"],
                    "modelo": u["modelo"],
                    "descripcion": u["descripcion"],
                    "id_modelo": u["id_modelo"],
                    "codigo_modelo": u["codigo_modelo"],
                    "nombre_comercial": u["nombre_comercial"],
                    "url_imagen": u["url_imagen"],
                    "disponible_ahora": not ocupada,
                    "ocupado_hasta": u["ocupado_hasta"] if ocupada else None,
                    "segundos_ocupacion": int(u["segundos_ocupacion"] or 0) if ocupada else 0,
                    "dispositivo_conectado": self._ws_manager.is_device_connected(int(u["id_vehiculo"])),
                }
            )
        return resultado

    def _resolve_guest_account(self, current_user: Optional[CurrentUser]) -> Dict[str, Any]:
        if current_user is not None and current_user.rol == "INVITADO":
            row = self._usuario_repo.obtener_por_id(current_user.id_usuario)
            if row and bool(row["activo"]):
                return row

        row = self._usuario_repo.obtener_invitado_sistema()
        if not row:
            raise HTTPException(
                status_code=503,
                detail="No hay una cuenta de sistema INVITADO activa configurada.",
            )
        return row

    def iniciar_sesion_invitado(
        self,
        *,
        id_vehiculo: int,
        duracion_limite_seg: int,
        identificador_invitado: Optional[str] = None,
        current_user: Optional[CurrentUser] = None,
    ) -> Dict[str, Any]:
        guest_user = self._resolve_guest_account(current_user)
        identificador = (identificador_invitado or f"guest-{uuid.uuid4().hex[:12]}").strip()[:64]
        vehiculo_nombre = self._vehiculo_repo.obtener_nombre(id_vehiculo)

        try:
            id_sesion = self._invitado_repo.iniciar_sesion_sp(
                id_vehiculo=id_vehiculo,
                identificador=identificador,
                id_usuario_invitado=int(guest_user["id_usuario"]),
                duracion_limite_seg=duracion_limite_seg,
            )
        except Exception as exc:
            self._auditoria.registrar(
                id_actor=int(guest_user["id_usuario"]),
                rol_actor="INVITADO",
                accion="INICIAR_SESION_INVITADO",
                recurso_tipo="VEHICULO",
                recurso_id=id_vehiculo,
                resultado="DENEGADO",
                detalle={
                    "id_vehiculo": id_vehiculo,
                    "vehiculo": vehiculo_nombre,
                    "identificador": identificador,
                    "error": type(exc).__name__,
                },
            )
            raise BaseRepository.translate_mysql_error(exc, sqlstate_45000_status=409)

        sesion = self._invitado_repo.obtener_sesion_detalle(int(id_sesion))

        access_token, _, _ = create_access_token(
            id_usuario=int(guest_user["id_usuario"]),
            rol="INVITADO",
            token_version=int(guest_user["token_version"]),
            expires_seconds=int(duracion_limite_seg),
            extra_claims={
                "id_sesion": int(id_sesion),
                "id_vehiculo": int(id_vehiculo),
                "identificador_invitado": identificador,
            },
        )

        self._auditoria.registrar(
            id_actor=int(guest_user["id_usuario"]),
            rol_actor="INVITADO",
            accion="INICIAR_SESION_INVITADO",
            recurso_tipo="SESION_INVITADO",
            recurso_id=int(id_sesion),
            resultado="EXITO",
            detalle={
                "id_vehiculo": id_vehiculo,
                "vehiculo": vehiculo_nombre,
                "id_sesion": int(id_sesion),
                "identificador": identificador,
                "duracion_limite_seg": duracion_limite_seg,
            },
        )

        return {
            "id_sesion": int(id_sesion),
            "id_vehiculo": int(id_vehiculo),
            "identificador_invitado": identificador,
            "estado": sesion["estado"] if sesion else "ACTIVA",
            "duracion_limite_seg": int(duracion_limite_seg),
            "segundos_restantes": int(sesion["segundos_restantes"]) if sesion else int(duracion_limite_seg),
            "fecha_inicio": sesion["fecha_inicio"] if sesion else None,
            "fecha_expiracion": sesion["fecha_expiracion"] if sesion else None,
            "access_token": access_token,
            "token_type": "bearer",
            "usuario": {
                "id_usuario": int(guest_user["id_usuario"]),
                "nombre": guest_user["nombre"],
                "correo": guest_user["correo"],
                "rol": "INVITADO",
                "activo": True,
            },
        }

    def obtener_sesion_actual(self, current_user: CurrentUser) -> Dict[str, Any]:
        if not current_user.id_sesion_invitado:
            raise HTTPException(status_code=404, detail="No existe una sesión de invitado activa.")
        sesion = self._authz.get_active_guest_session(current_user.id_sesion_invitado)
        if not sesion:
            raise HTTPException(status_code=401, detail="La sesión de invitado ha expirado.")
        return sesion

    def _cerrar_sesion_en_bd_sync(
        self,
        id_sesion: int,
        estado_final: str,
        revoke_current_user: Optional[CurrentUser],
    ) -> bool:
        try:
            fila = self._invitado_repo.cerrar_sesion_sp(int(id_sesion), estado_final)
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc, sqlstate_45000_status=400)

        cerrada = bool(fila and int(fila.get("filas_actualizadas") or 0) > 0)

        if revoke_current_user is not None:
            try:
                self._auth.revoke_token(
                    jti=revoke_current_user.jti,
                    id_usuario=revoke_current_user.id_usuario,
                    tipo_token="ACCESS",
                    motivo=f"CIERRE_INVITADO_{estado_final}",
                    exp_timestamp=revoke_current_user.exp,
                )
            except Exception:
                pass

        return cerrada

    async def cerrar_sesion_invitado(
        self,
        *,
        id_sesion: int,
        id_vehiculo: int,
        estado_final: str = "FINALIZADA",
        actor_id: Optional[int] = None,
        actor_rol: str = "INVITADO",
        motivo: str = "CIERRE_USUARIO",
        revoke_current_user: Optional[CurrentUser] = None,
    ) -> bool:
        cerrada = await run_in_threadpool(
            self._cerrar_sesion_en_bd_sync,
            id_sesion,
            estado_final,
            revoke_current_user,
        )

        if cerrada:
            await self.emitir_detener_hardware(
                id_vehiculo,
                motivo=f"SESION_INVITADO_{estado_final}",
                registrar_historial=False,
            )
            await self._ws_manager.broadcast_to_vehiculo(
                id_vehiculo,
                {
                    "evento": "SESION_INVITADO_EXPIRADA" if estado_final == "EXPIRADA" else "SESION_INVITADO_ESTADO",
                    "id_vehiculo": id_vehiculo,
                    "id_sesion": int(id_sesion),
                    "estado": estado_final,
                    "motivo": motivo,
                    "timestamp": datetime.now().isoformat(),
                },
                include_devices=False,
                include_browsers=True,
            )
            await self._ws_manager.close_guest_sockets(
                id_vehiculo,
                int(id_sesion),
                code=4401,
                reason=f"Sesión {estado_final.lower()}",
            )
            meta_sesion = await run_in_threadpool(
                self._invitado_repo.obtener_meta_sesion_vehiculo,
                int(id_sesion),
            )
            resolved_actor_id = actor_id
            if resolved_actor_id is None and actor_rol == "INVITADO" and meta_sesion:
                resolved_actor_id = meta_sesion.get("id_usuario_invitado")
            await run_in_threadpool(
                self._auditoria.registrar,
                id_actor=resolved_actor_id,
                rol_actor=actor_rol,
                accion="CERRAR_SESION_INVITADO",
                recurso_tipo="SESION_INVITADO",
                recurso_id=int(id_sesion),
                resultado="EXITO",
                detalle={
                    "id_vehiculo": id_vehiculo,
                    "vehiculo": meta_sesion.get("vehiculo_nombre") if meta_sesion else None,
                    "id_sesion": int(id_sesion),
                    "identificador": meta_sesion.get("identificador_invitado") if meta_sesion else None,
                    "estado_final": estado_final,
                    "motivo": motivo,
                },
            )

        return cerrada

    async def cerrar_sesion_actual(self, current_user: CurrentUser) -> dict[str, str]:
        if not current_user.id_sesion_invitado or not current_user.id_vehiculo_invitado:
            await run_in_threadpool(self._auth.logout_user, current_user, None)
            return {"mensaje": "Sesión de invitado cerrada correctamente."}

        await self.cerrar_sesion_invitado(
            id_sesion=current_user.id_sesion_invitado,
            id_vehiculo=current_user.id_vehiculo_invitado,
            estado_final="FINALIZADA",
            actor_id=current_user.id_usuario,
            actor_rol="INVITADO",
            motivo="CIERRE_SOLICITADO_INVITADO",
            revoke_current_user=current_user,
        )
        return {"mensaje": "Sesión de invitado finalizada y comando DETENER emitido."}

    async def cancelar_sesion_admin(self, id_sesion: int, current_user: CurrentUser) -> dict[str, str]:
        sesion = await run_in_threadpool(self._invitado_repo.obtener_sesion_basica, id_sesion)
        if not sesion:
            raise HTTPException(status_code=404, detail="Sesión de invitado no encontrada.")
        if sesion["estado"] != "ACTIVA":
            raise HTTPException(status_code=409, detail="La sesión ya no se encuentra ACTIVA.")

        await self.cerrar_sesion_invitado(
            id_sesion=id_sesion,
            id_vehiculo=int(sesion["id_vehiculo"]),
            estado_final="CANCELADA",
            actor_id=current_user.id_usuario,
            actor_rol="ADMIN",
            motivo="CANCELADA_POR_ADMIN",
        )
        return {"mensaje": "Sesión de invitado cancelada por administración y unidad detenida."}

    async def cerrar_sesion_activa_por_vehiculo(
        self,
        id_vehiculo: int,
        *,
        actor_id: Optional[int],
        actor_rol: str,
        motivo: str = "TIENDA_RETOMO_CONTROL",
    ) -> bool:
        activa = await run_in_threadpool(
            self._invitado_repo.obtener_sesion_activa_por_vehiculo,
            id_vehiculo,
        )
        if not activa:
            return False
        return await self.cerrar_sesion_invitado(
            id_sesion=int(activa["id_sesion"]),
            id_vehiculo=id_vehiculo,
            estado_final="CANCELADA",
            actor_id=actor_id,
            actor_rol=actor_rol,
            motivo=motivo,
        )

    async def expirar_sesiones_vencidas_loop(self) -> None:
        while True:
            try:
                vencidas = await run_in_threadpool(self._invitado_repo.obtener_sesiones_vencidas)
                for s in vencidas:
                    await self.cerrar_sesion_invitado(
                        id_sesion=int(s["id_sesion"]),
                        id_vehiculo=int(s["id_vehiculo"]),
                        estado_final="EXPIRADA",
                        actor_id=s["id_usuario_invitado"],
                        actor_rol="SISTEMA",
                        motivo="TIEMPO_AGOTADO",
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("Watcher de sesiones invitado: %s", exc)
            await asyncio.sleep(10)


invitado_service = InvitadoService()


async def emitir_detener_hardware(
    id_vehiculo: int,
    *,
    motivo: str = "DETENER_AUTOMATICO",
    registrar_historial: bool = False,
    origen: str = "SISTEMA",
) -> None:
    await invitado_service.emitir_detener_hardware(
        id_vehiculo,
        motivo=motivo,
        registrar_historial=registrar_historial,
        origen=origen,
    )


def iniciar_sesion_invitado(
    *,
    id_vehiculo: int,
    duracion_limite_seg: int,
    identificador_invitado: Optional[str] = None,
    current_user: Optional[CurrentUser] = None,
) -> Dict[str, Any]:
    return invitado_service.iniciar_sesion_invitado(
        id_vehiculo=id_vehiculo,
        duracion_limite_seg=duracion_limite_seg,
        identificador_invitado=identificador_invitado,
        current_user=current_user,
    )


async def cerrar_sesion_invitado(**kwargs: Any) -> bool:
    return await invitado_service.cerrar_sesion_invitado(**kwargs)


async def cerrar_sesion_activa_por_vehiculo(
    id_vehiculo: int,
    *,
    actor_id: Optional[int],
    actor_rol: str,
    motivo: str = "TIENDA_RETOMO_CONTROL",
) -> bool:
    return await invitado_service.cerrar_sesion_activa_por_vehiculo(
        id_vehiculo,
        actor_id=actor_id,
        actor_rol=actor_rol,
        motivo=motivo,
    )


async def expirar_sesiones_vencidas_loop() -> None:
    await invitado_service.expirar_sesiones_vencidas_loop()
