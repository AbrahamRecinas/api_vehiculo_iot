import asyncio
from datetime import datetime
import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from core.config import settings
from core.deps import get_current_user
from core.exceptions import CodedHTTPException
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


def _execute_ws_browser_command_sync(
    current_user: CurrentUser,
    id_vehiculo: int,
    data: dict,
    *,
    conectado: bool,
) -> dict:
    user_row = db_services.query_one(
        "SELECT activo, rol, token_version FROM usuarios WHERE id_usuario = %s LIMIT 1",
        (current_user.id_usuario,),
    )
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
        cmd_match = db_services.query_one(
            """
            SELECT id_comando
              FROM comandos
             WHERE id_vehiculo = %s
               AND codigo_fisico = %s
             ORDER BY (duracion_ms IS NULL) DESC, activo DESC, id_comando ASC
             LIMIT 1
            """,
            (id_vehiculo, int(raw_cf)),
        )
        if not cmd_match:
            raise HTTPException(status_code=404, detail="Comando no encontrado.")
        id_comando_target = int(cmd_match["id_comando"])

    vehiculo, comando = authz_service.assert_command_execution_allowed(
        current_user,
        id_vehiculo,
        id_comando_target,
    )
    codigo_fisico = int(comando["codigo_fisico"])
    codigo_logico = int(comando["codigo"])
    duracion_ms = int(comando["duracion_ms"]) if comando["duracion_ms"] is not None else 0
    origen = "INVITADO" if current_user.rol == "INVITADO" else "API_POST"

    id_historial = db_services.procesar_movimiento_individual(
        id_vehiculo,
        int(comando["id_comando"]),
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
        detalle_mov = {
            "id_vehiculo": id_vehiculo,
            "vehiculo": vehiculo.get("nombre"),
            "id_comando": int(comando["id_comando"]),
            "comando": comando["nombre"],
            "codigo_fisico": codigo_fisico,
            "duracion_ms": duracion_ms,
            "canal": "WSS",
        }
        if current_user.rol == "INVITADO":
            detalle_mov["id_sesion"] = current_user.id_sesion_invitado
            detalle_mov["identificador"] = current_user.identificador_invitado
        registrar_auditoria(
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
        "evento": {
            "tipo": "MOVIMIENTO_INDIVIDUAL",
            "evento": "MOVIMIENTO_INDIVIDUAL",
            "id_historial": id_historial or None,
            "id_vehiculo": id_vehiculo,
            "id_comando": int(comando["id_comando"]),
            "codigo": codigo_fisico,
            "codigo_fisico": codigo_fisico,
            "codigo_logico": codigo_logico,
            "comando": comando["nombre"],
            "duracion_ms": duracion_ms,
            "origen": origen,
            "timestamp": datetime.now().isoformat(),
        },
    }


def _check_demo_step_runtime_state(
    id_vehiculo: int,
    id_demo: int,
    id_demo_movimiento: int,
    id_comando: int,
) -> tuple[bool, str, str, str]:
    vehiculo = db_services.query_one(
        "SELECT activo, estado_comercial FROM vehiculos WHERE id_vehiculo = %s LIMIT 1",
        (id_vehiculo,),
    )
    if not vehiculo or not bool(vehiculo["activo"]) or vehiculo.get("estado_comercial") == "INACTIVO":
        return False, "UNIDAD_INACTIVA", "", "La unidad fue desactivada y la rutina se detuvo."

    demo = db_services.query_one(
        "SELECT activo FROM demos WHERE id_demo = %s LIMIT 1",
        (id_demo,),
    )
    if not demo or not bool(demo["activo"]):
        return False, "DEMO_INACTIVA", "", "La rutina fue desactivada y se detuvo por seguridad."

    paso = db_services.query_one(
        "SELECT id_demo_movimiento FROM demo_movimientos WHERE id_demo_movimiento = %s LIMIT 1",
        (id_demo_movimiento,),
    )
    if not paso:
        return False, "DEMO_MODIFICADA", "", "La secuencia de la rutina fue modificada y se detuvo."

    comando = db_services.query_one(
        "SELECT id_comando, nombre, codigo, codigo_fisico, duracion_ms, activo FROM comandos WHERE id_comando = %s LIMIT 1",
        (id_comando,),
    )
    if not comando:
        return False, "COMANDO_INACTIVO", "", "Un movimiento de la rutina fue eliminado y se detuvo."

    try:
        authz_service.assert_command_and_base_active(
            comando,
            id_vehiculo,
            detail_override=f"La demo se detuvo porque '{comando['nombre']}' fue deshabilitado.",
        )
    except CodedHTTPException as exc:
        return False, exc.code, str(comando.get("nombre") or ""), str(exc.detail)

    return True, "", "", ""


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
                        _execute_ws_browser_command_sync,
                        current_user,
                        id_vehiculo,
                        data,
                        conectado=manager.is_device_connected(id_vehiculo),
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
                    await cancelar_demo_si_activa(id_vehiculo)
                await manager.broadcast_to_vehiculo(id_vehiculo, res["evento"])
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

        pasos_despachados = 0
        for mov in movimientos:
            id_cmd = int(mov["id_comando"])
            id_demo_mov = int(mov["id_demo_movimiento"])
            ok_paso, stop_code, stop_cmd_name, stop_detail = await run_in_threadpool(
                _check_demo_step_runtime_state,
                id_vehiculo,
                id_demo,
                id_demo_mov,
                id_cmd,
            )
            if not ok_paso:
                if pasos_despachados > 0:
                    await invitado_service.emitir_detener_hardware(
                        id_vehiculo,
                        motivo="DEMO_INTERRUMPIDA_ESTADO_INACTIVO",
                        registrar_historial=False,
                    )
                await manager.broadcast_to_vehiculo(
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
                await manager.broadcast_to_vehiculo(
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
            pasos_despachados += 1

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
