import asyncio
from datetime import datetime
import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from core.deps import get_current_user
from core.security import verify_device_ws_token
from schemas.demos import DemoRequest
from services import auth_service, authz_service, db_services, invitado_service
from services.auditoria_service import registrar_auditoria
from services.auth_service import CurrentUser
from ws_manager import manager

router = APIRouter(tags=["WebSocket y DEMO"])

# Control de simultaneidad y cancelación de DEMOs por vehículo
demos_activas: dict[int, asyncio.Task] = {}


async def cancelar_demo_si_activa(id_vehiculo: int) -> bool:
    """Cancela una DEMO activa (usado por prioridad absoluta de DETENER)."""
    tarea = demos_activas.get(id_vehiculo)
    if tarea and not tarea.done():
        tarea.cancel()
        return True
    return False


# ==============================================================================
# WEBSOCKET NAVEGADORES (JWT + RBAC + BOLA + Soporte + Invitado — sin bloqueo)
# ==============================================================================
@router.websocket("/ws/vehiculo/{id_vehiculo}")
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
            auth_service.validate_token_and_load_user,
            raw_token,
            expected_type="ACCESS",
        )
    except HTTPException as exc:
        await websocket.accept()
        await websocket.close(code=4401, reason=str(exc.detail)[:120])
        return

    try:
        vehiculo = await run_in_threadpool(
            authz_service.assert_vehicle_operational_access,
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

    client = await manager.connect_browser(
        websocket,
        id_vehiculo=id_vehiculo,
        id_usuario=current_user.id_usuario,
        rol=current_user.rol,
        id_sesion_invitado=current_user.id_sesion_invitado,
        identificador_invitado=current_user.identificador_invitado,
    )

    if current_user.rol == "INVITADO":
        await run_in_threadpool(
            registrar_auditoria,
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
            db_services.ejecutar_sp_lectura,
            "sp_obtener_estado",
            (id_vehiculo,),
        )
        estado_item = estado_actual[0] if estado_actual else None
        if estado_item is not None:
            estado_item["conectado"] = manager.is_device_connected(id_vehiculo)

        mensaje_inicial = {
            "evento": "ESTADO_INICIAL",
            "id_vehiculo": id_vehiculo,
            "estado": estado_item,
            "dispositivo_conectado": manager.is_device_connected(id_vehiculo),
            "timestamp": datetime.now().isoformat(),
        }
        await websocket.send_text(json.dumps(mensaje_inicial, default=str, ensure_ascii=False))

        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect_browser(websocket, id_vehiculo)
        if (
            client.rol == "INVITADO"
            and client.id_sesion_invitado is not None
            and not manager.has_other_guest_socket(id_vehiculo, client.id_sesion_invitado)
        ):
            try:
                await invitado_service.cerrar_sesion_invitado(
                    id_sesion=client.id_sesion_invitado,
                    id_vehiculo=id_vehiculo,
                    estado_final="CANCELADA",
                    actor_id=client.id_usuario,
                    actor_rol="INVITADO",
                    motivo="DESCONEXION_WSS",
                )
            except Exception:
                pass


# ==============================================================================
# WEBSOCKET DISPOSITIVO FÍSICO ESP8266 (DEVICE_WS_TOKEN + conectado real)
# ==============================================================================
@router.websocket("/ws/dispositivo/{id_vehiculo}")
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

    vehiculo = await run_in_threadpool(
        db_services.query_one,
        "SELECT id_vehiculo, activo FROM vehiculos WHERE id_vehiculo = %s LIMIT 1",
        (id_vehiculo,),
    )
    if not vehiculo or not bool(vehiculo["activo"]):
        await websocket.accept()
        await websocket.close(code=4404, reason="Unidad no encontrada o inactiva")
        return

    await manager.connect_device(websocket, id_vehiculo)
    try:
        await run_in_threadpool(db_services.actualizar_conectado_dispositivo, id_vehiculo, True)
    except Exception:
        pass

    await manager.broadcast_to_vehiculo(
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
        sigue_conectado = manager.disconnect_device(websocket, id_vehiculo)
        if not sigue_conectado:
            try:
                await run_in_threadpool(db_services.actualizar_conectado_dispositivo, id_vehiculo, False)
            except Exception:
                pass
            await manager.broadcast_to_vehiculo(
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


# ==============================================================================
# EJECUCIÓN Y CANCELACIÓN DE DEMOS (sin bloquear el event loop)
# ==============================================================================
@router.post("/api/vehiculos/{id_vehiculo}/demo", status_code=202)
async def iniciar_demo(
    id_vehiculo: int,
    req: DemoRequest,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Inicia la secuencia DEMO validando RBAC/propiedad/soporte y exclusividad por vehículo."""
    vehiculo, demo = await run_in_threadpool(
        authz_service.assert_demo_execute_access,
        current_user,
        id_vehiculo,
        req.id_demo,
    )

    if id_vehiculo in demos_activas and not demos_activas[id_vehiculo].done():
        raise HTTPException(status_code=409, detail="Ya hay una DEMO en ejecución para este vehículo.")

    movimientos = await run_in_threadpool(db_services.obtener_movimientos_demo, req.id_demo)
    if not movimientos:
        raise HTTPException(status_code=404, detail="La DEMO no tiene movimientos configurados.")

    if current_user.rol == "USUARIO":
        await invitado_service.cerrar_sesion_activa_por_vehiculo(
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
        registrar_auditoria,
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="INICIAR_DEMO",
        recurso_tipo="DEMO",
        recurso_id=req.id_demo,
        resultado="EXITO",
        detalle=detalle_demo,
    )

    tarea = asyncio.create_task(ejecutar_secuencia_demo(id_vehiculo, req.id_demo, movimientos))
    demos_activas[id_vehiculo] = tarea
    return {"mensaje": "DEMO iniciada en segundo plano vía WebSocket.", "id_demo": req.id_demo}


@router.post("/api/vehiculos/{id_vehiculo}/demo/cancelar")
async def cancelar_demo(
    id_vehiculo: int,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Cancela una DEMO en ejecución, emite DETENER (12) al hardware y avisa por WSS."""
    vehiculo = await run_in_threadpool(
        authz_service.assert_vehicle_operational_access,
        current_user,
        id_vehiculo,
        accion="CANCELAR_DEMO",
        allow_guest=True,
    )

    tarea = demos_activas.get(id_vehiculo)
    if not tarea or tarea.done():
        raise HTTPException(status_code=400, detail="No hay ninguna DEMO activa para cancelar.")

    tarea.cancel()
    await invitado_service.emitir_detener_hardware(
        id_vehiculo,
        motivo="CANCELACION_DEMO",
        registrar_historial=False,
    )
    await manager.broadcast_to_vehiculo(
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
        registrar_auditoria,
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="CANCELAR_DEMO",
        recurso_tipo="VEHICULO",
        recurso_id=id_vehiculo,
        resultado="EXITO",
        detalle=detalle_cancel,
    )
    return {"mensaje": "Solicitud de cancelación de DEMO enviada y hardware detenido."}


async def ejecutar_secuencia_demo(id_vehiculo: int, id_demo: int, movimientos: list):
    try:
        await manager.broadcast_to_vehiculo(
            id_vehiculo,
            {
                "evento": "INICIO_DEMO",
                "id_vehiculo": id_vehiculo,
                "id_demo": id_demo,
                "timestamp": datetime.now().isoformat(),
            },
        )

        for mov in movimientos:
            id_cmd = int(mov["id_comando"])
            codigo_fisico = int(mov.get("codigo_fisico") or mov.get("codigo") or id_cmd)
            codigo_logico = int(mov.get("codigo") or codigo_fisico)
            duracion_ms = int(mov["duracion_ms"])
            pausa_ms = int(mov["pausa_ms"])

            await run_in_threadpool(
                db_services.actualizar_estado_simple,
                id_vehiculo,
                id_cmd,
                conectado=manager.is_device_connected(id_vehiculo),
            )

            await manager.broadcast_to_vehiculo(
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

            tiempo_espera = (duracion_ms + pausa_ms) / 1000.0
            await asyncio.sleep(tiempo_espera)

        await invitado_service.emitir_detener_hardware(
            id_vehiculo,
            motivo="FIN_DEMO",
            registrar_historial=False,
        )
        await manager.broadcast_to_vehiculo(
            id_vehiculo,
            {
                "evento": "FIN_DEMO",
                "id_vehiculo": id_vehiculo,
                "id_demo": id_demo,
                "timestamp": datetime.now().isoformat(),
            },
        )
    except asyncio.CancelledError:
        await manager.broadcast_to_vehiculo(
            id_vehiculo,
            {
                "evento": "DEMO_CANCELADA",
                "id_vehiculo": id_vehiculo,
                "id_demo": id_demo,
                "timestamp": datetime.now().isoformat(),
            },
        )
    finally:
        demos_activas.pop(id_vehiculo, None)
