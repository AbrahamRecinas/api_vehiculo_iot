from datetime import datetime
import json
from typing import Optional

from fastapi import Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from controllers.base import BaseController
from core.config import settings
from core.deps import get_current_user
from core.security import verify_device_ws_token
from schemas.demos import DemoRequest
from services.auditoria_service import AuditoriaService, auditoria_service
from services.auth_service import AuthService, CurrentUser, auth_service
from services.authz_service import AuthzService, authz_service
from services.demo_service import DemoService, demo_service
from services.invitado_service import InvitadoService, invitado_service
from services.vehiculo_service import VehiculoService, vehiculo_service
from ws_manager import ConnectionManager, manager


class WebSocketController(BaseController):
    """Controlador OOP para canales WebSocket en tiempo real y disparo/cancelación de DEMOs."""

    def __init__(
        self,
        auth_svc: Optional[AuthService] = None,
        authz_svc: Optional[AuthzService] = None,
        vehiculo_svc: Optional[VehiculoService] = None,
        demo_svc: Optional[DemoService] = None,
        invitado_svc: Optional[InvitadoService] = None,
        auditoria: Optional[AuditoriaService] = None,
        ws_manager: Optional[ConnectionManager] = None,
    ) -> None:
        self._auth = auth_svc or auth_service
        self._authz = authz_svc or authz_service
        self._vehiculo = vehiculo_svc or vehiculo_service
        self._demo = demo_svc or demo_service
        self._invitado = invitado_svc or invitado_service
        self._auditoria = auditoria or auditoria_service
        self._ws_manager = ws_manager or manager
        super().__init__(prefix="", tags=["WebSocket y DEMO"])

    def _register_routes(self) -> None:
        @self._router.websocket("/ws/vehiculo/{id_vehiculo}")
        async def websocket_endpoint(
            websocket: WebSocket,
            id_vehiculo: int,
            token: Optional[str] = Query(default=None),
        ):
            raw_token = token
            if not raw_token:
                auth_header = websocket.headers.get("authorization", "")
                if auth_header.lower().startswith("bearer "):
                    raw_token = auth_header[7:].strip()

            if not raw_token:
                await websocket.accept()
                await websocket.close(code=4401, reason="Token JWT requerido")
                return

            try:
                current_user = await run_in_threadpool(
                    self._auth.validate_token_and_load_user,
                    raw_token,
                    expected_type="ACCESS",
                )
            except HTTPException as exc:
                await websocket.accept()
                await websocket.close(code=4401, reason=str(exc.detail)[:120])
                return

            try:
                vehiculo = await run_in_threadpool(
                    self._authz.assert_vehicle_operational_access,
                    current_user,
                    id_vehiculo,
                    accion="CONECTAR_WSS",
                    allow_guest=True,
                )
            except HTTPException as exc:
                code = 4404 if exc.status_code == 404 else 4403
                await websocket.accept()
                await websocket.close(code=code, reason=str(exc.detail)[:120])
                return

            client = await self._ws_manager.connect_browser(
                websocket,
                id_vehiculo=id_vehiculo,
                id_usuario=current_user.id_usuario,
                rol=current_user.rol,
                id_sesion_invitado=current_user.id_sesion_invitado,
                identificador_invitado=current_user.identificador_invitado,
            )

            if current_user.rol == "INVITADO":
                await run_in_threadpool(
                    self._auditoria.registrar,
                    id_actor=current_user.id_usuario,
                    rol_actor="INVITADO",
                    accion="CONECTAR_WSS",
                    recurso_tipo="VEHICULO",
                    recurso_id=id_vehiculo,
                    resultado="EXITO",
                    detalle={
                        "id_vehiculo": id_vehiculo,
                        "vehiculo": vehiculo.get("nombre"),
                        "id_sesion": current_user.id_sesion_invitado,
                        "identificador": current_user.identificador_invitado,
                    },
                )

            try:
                estado_actual = await run_in_threadpool(
                    self._vehiculo.obtener_estado_ws_inicial,
                    id_vehiculo,
                )
                estado_item = estado_actual[0] if estado_actual else None
                if estado_item is not None:
                    estado_item["conectado"] = self._ws_manager.is_device_connected(id_vehiculo)

                mensaje_inicial = {
                    "evento": "ESTADO_INICIAL",
                    "id_vehiculo": id_vehiculo,
                    "estado": estado_item,
                    "dispositivo_conectado": self._ws_manager.is_device_connected(id_vehiculo),
                    "timestamp": datetime.now().isoformat(),
                }
                await websocket.send_text(json.dumps(mensaje_inicial, default=str, ensure_ascii=False))

                while True:
                    raw_msg = await websocket.receive_text()
                    txt = raw_msg.strip()
                    if not txt:
                        continue
                    if txt.upper() == "PING":
                        await websocket.send_text(
                            json.dumps(
                                {
                                    "evento": "PONG",
                                    "id_vehiculo": id_vehiculo,
                                    "timestamp": datetime.now().isoformat(),
                                },
                                ensure_ascii=False,
                            )
                        )
                        continue

                    try:
                        data = json.loads(txt)
                    except Exception:
                        continue
                    if not isinstance(data, dict):
                        continue

                    if str(data.get("evento", "")).upper() == "PING":
                        await websocket.send_text(
                            json.dumps(
                                {
                                    "evento": "PONG",
                                    "id_vehiculo": id_vehiculo,
                                    "timestamp": datetime.now().isoformat(),
                                },
                                ensure_ascii=False,
                            )
                        )
                        continue

                    if "id_comando" in data or "codigo_fisico" in data or "codigo" in data:
                        try:
                            res = await run_in_threadpool(
                                self._vehiculo.ejecutar_comando_ws_sync,
                                current_user,
                                id_vehiculo,
                                data,
                                conectado=self._ws_manager.is_device_connected(id_vehiculo),
                            )
                        except HTTPException as exc:
                            await websocket.send_text(
                                json.dumps(
                                    {
                                        "evento": "ERROR_COMANDO",
                                        "code": getattr(exc, "code", "ACCESO_DENEGADO"),
                                        "detail": str(exc.detail),
                                        "id_vehiculo": id_vehiculo,
                                        "id_comando": data.get("id_comando"),
                                        "timestamp": datetime.now().isoformat(),
                                    },
                                    ensure_ascii=False,
                                )
                            )
                            continue

                        if "__revoke__" in res:
                            reason = str(res["__revoke__"])
                            try:
                                await websocket.send_text(
                                    json.dumps(
                                        {
                                            "evento": "ACCESO_REVOCADO",
                                            "code": 4403,
                                            "motivo": reason,
                                            "id_vehiculo": id_vehiculo,
                                            "timestamp": datetime.now().isoformat(),
                                        },
                                        ensure_ascii=False,
                                    )
                                )
                            except Exception:
                                pass
                            await websocket.close(code=4403, reason=reason[:120])
                            break

                        if res["codigo_fisico"] == settings.DETENER_CODIGO_FISICO:
                            await self._demo.cancelar_demo_si_activa(id_vehiculo)
                        await self._ws_manager.broadcast_to_vehiculo(id_vehiculo, res["evento"])
            except WebSocketDisconnect:
                pass
            finally:
                self._ws_manager.disconnect_browser(websocket, id_vehiculo)
                if (
                    client.rol == "INVITADO"
                    and client.id_sesion_invitado is not None
                    and not self._ws_manager.has_other_guest_socket(id_vehiculo, client.id_sesion_invitado)
                ):
                    try:
                        await self._invitado.cerrar_sesion_invitado(
                            id_sesion=client.id_sesion_invitado,
                            id_vehiculo=id_vehiculo,
                            estado_final="CANCELADA",
                            actor_id=client.id_usuario,
                            actor_rol="INVITADO",
                            motivo="DESCONEXION_WSS",
                        )
                    except Exception:
                        pass

        @self._router.websocket("/ws/dispositivo/{id_vehiculo}")
        async def websocket_dispositivo_endpoint(
            websocket: WebSocket,
            id_vehiculo: int,
            token: Optional[str] = Query(default=None),
        ):
            candidate = token or websocket.headers.get("x-device-token")
            if not verify_device_ws_token(candidate):
                await websocket.accept()
                await websocket.close(code=4401, reason="Token de dispositivo inválido")
                return

            activo = await run_in_threadpool(self._vehiculo.verificar_vehiculo_dispositivo, id_vehiculo)
            if not activo:
                await websocket.accept()
                await websocket.close(code=4404, reason="Unidad no encontrada o inactiva")
                return

            await self._ws_manager.connect_device(websocket, id_vehiculo)
            try:
                await run_in_threadpool(self._vehiculo.set_dispositivo_conectado, id_vehiculo, True)
            except Exception:
                pass

            await self._ws_manager.broadcast_to_vehiculo(
                id_vehiculo,
                {
                    "evento": "ESTADO_DISPOSITIVO",
                    "id_vehiculo": id_vehiculo,
                    "conectado": True,
                    "timestamp": datetime.now().isoformat(),
                },
                include_devices=False,
                include_browsers=True,
            )

            await websocket.send_text(
                json.dumps(
                    {
                        "evento": "CONECTADO_DISPOSITIVO",
                        "id_vehiculo": id_vehiculo,
                        "timestamp": datetime.now().isoformat(),
                    },
                    ensure_ascii=False,
                )
            )

            try:
                while True:
                    raw_msg = await websocket.receive_text()
                    txt = raw_msg.strip()
                    is_ping = txt.upper() == "PING"
                    if not is_ping and txt.startswith("{"):
                        try:
                            parsed = json.loads(txt)
                            is_ping = str(parsed.get("evento", "")).upper() == "PING"
                        except Exception:
                            is_ping = False
                    if is_ping:
                        await websocket.send_text(
                            json.dumps(
                                {
                                    "evento": "PONG",
                                    "id_vehiculo": id_vehiculo,
                                    "timestamp": datetime.now().isoformat(),
                                },
                                ensure_ascii=False,
                            )
                        )
            except WebSocketDisconnect:
                pass
            finally:
                sigue_conectado = self._ws_manager.disconnect_device(websocket, id_vehiculo)
                if not sigue_conectado:
                    try:
                        await run_in_threadpool(self._vehiculo.set_dispositivo_conectado, id_vehiculo, False)
                    except Exception:
                        pass
                    await self._ws_manager.broadcast_to_vehiculo(
                        id_vehiculo,
                        {
                            "evento": "ESTADO_DISPOSITIVO",
                            "id_vehiculo": id_vehiculo,
                            "conectado": False,
                            "timestamp": datetime.now().isoformat(),
                        },
                        include_devices=False,
                        include_browsers=True,
                    )

        @self._router.post("/api/vehiculos/{id_vehiculo}/demo", status_code=202)
        async def iniciar_demo(
            id_vehiculo: int,
            req: DemoRequest,
            current_user: CurrentUser = Depends(get_current_user),
        ):
            """Inicia la secuencia DEMO validando RBAC/propiedad/soporte y exclusividad por vehículo."""
            return await self._demo.iniciar_demo_http(id_vehiculo, req.id_demo, current_user)

        @self._router.post("/api/vehiculos/{id_vehiculo}/demo/cancelar")
        async def cancelar_demo(
            id_vehiculo: int,
            current_user: CurrentUser = Depends(get_current_user),
        ):
            """Cancela una DEMO en ejecución, emite DETENER (12) al hardware y avisa por WSS."""
            return await self._demo.cancelar_demo_http(id_vehiculo, current_user)
