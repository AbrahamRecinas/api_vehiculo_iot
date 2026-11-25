import asyncio
from datetime import datetime
import logging
from typing import Any, Dict, Optional
import uuid

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from core.config import settings
from core.security import create_access_token
from services import db_services
from services.auditoria_service import registrar_auditoria
from services.auth_service import CurrentUser, revoke_token
from ws_manager import manager

logger = logging.getLogger(__name__)


def _persistir_detener_sync(
    id_vehiculo: int,
    *,
    conectado: bool,
    registrar_historial: bool,
    origen: str,
) -> Optional[Dict[str, Any]]:
    cmd_detener = db_services.obtener_comando_detener(id_vehiculo)
    id_comando = int(cmd_detener["id_comando"]) if cmd_detener else None
    if id_comando is not None:
        try:
            if registrar_historial:
                db_services.procesar_movimiento_individual(
                    id_vehiculo,
                    id_comando,
                    conectado=conectado,
                    origen=origen,
                )
            else:
                db_services.actualizar_estado_simple(
                    id_vehiculo,
                    id_comando,
                    conectado=conectado,
                )
        except Exception as exc:
            logger.warning("No se pudo persistir estado DETENER para vehículo %s: %s", id_vehiculo, exc)
    return cmd_detener


async def emitir_detener_hardware(
    id_vehiculo: int,
    *,
    motivo: str = "DETENER_AUTOMATICO",
    registrar_historial: bool = False,
    origen: str = "SISTEMA",
) -> None:
    """Emite comando físico DETENER (código 12) con prioridad absoluta sin bloquear el event loop."""
    conectado = manager.is_device_connected(id_vehiculo)
    cmd_detener = await run_in_threadpool(
        _persistir_detener_sync,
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
    await manager.broadcast_to_vehiculo(id_vehiculo, payload)


def _resolve_guest_account(current_user: Optional[CurrentUser]) -> Dict[str, Any]:
    if current_user is not None and current_user.rol == "INVITADO":
        row = db_services.query_one(
            "SELECT id_usuario, nombre, correo, rol, activo, token_version FROM usuarios WHERE id_usuario = %s LIMIT 1",
            (current_user.id_usuario,),
        )
        if row and bool(row["activo"]):
            return row

    row = db_services.query_one(
        """
        SELECT id_usuario, nombre, correo, rol, activo, token_version
          FROM usuarios
         WHERE rol = 'INVITADO' AND activo = 1
         ORDER BY id_usuario ASC
         LIMIT 1
        """
    )
    if not row:
        raise HTTPException(
            status_code=503,
            detail="No hay una cuenta de sistema INVITADO activa configurada.",
        )
    return row


def iniciar_sesion_invitado(
    *,
    id_vehiculo: int,
    duracion_limite_seg: int,
    identificador_invitado: Optional[str] = None,
    current_user: Optional[CurrentUser] = None,
) -> Dict[str, Any]:
    guest_user = _resolve_guest_account(current_user)
    identificador = (identificador_invitado or f"guest-{uuid.uuid4().hex[:12]}").strip()[:64]
    veh_row = db_services.query_one(
        "SELECT nombre FROM vehiculos WHERE id_vehiculo = %s LIMIT 1",
        (id_vehiculo,),
    )
    vehiculo_nombre = veh_row["nombre"] if veh_row else None

    try:
        id_sesion = db_services.ejecutar_sp_escritura(
            "sp_iniciar_sesion_invitado",
            (id_vehiculo, identificador, int(guest_user["id_usuario"]), duracion_limite_seg),
        )
    except Exception as exc:
        registrar_auditoria(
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
        raise db_services.translate_mysql_error(exc, sqlstate_45000_status=409)

    sesion = db_services.query_one(
        """
        SELECT id_sesion, id_vehiculo, identificador_invitado, id_usuario_invitado,
               fecha_inicio, fecha_expiracion, duracion_limite_seg, estado,
               GREATEST(0, TIMESTAMPDIFF(SECOND, CURRENT_TIMESTAMP, fecha_expiracion)) AS segundos_restantes
          FROM sesiones_invitado
         WHERE id_sesion = %s
         LIMIT 1
        """,
        (int(id_sesion),),
    )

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

    registrar_auditoria(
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


def _cerrar_sesion_en_bd_sync(
    id_sesion: int,
    estado_final: str,
    revoke_current_user: Optional[CurrentUser],
) -> bool:
    try:
        fila = db_services.ejecutar_sp_escritura_fila(
            "sp_cerrar_sesion_invitado",
            (int(id_sesion), estado_final),
        )
    except Exception as exc:
        raise db_services.translate_mysql_error(exc, sqlstate_45000_status=400)

    cerrada = bool(fila and int(fila.get("filas_actualizadas") or 0) > 0)

    if revoke_current_user is not None:
        try:
            revoke_token(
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
        _cerrar_sesion_en_bd_sync,
        id_sesion,
        estado_final,
        revoke_current_user,
    )

    if cerrada:
        await emitir_detener_hardware(
            id_vehiculo,
            motivo=f"SESION_INVITADO_{estado_final}",
            registrar_historial=False,
        )
        await manager.broadcast_to_vehiculo(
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
        await manager.close_guest_sockets(
            id_vehiculo,
            int(id_sesion),
            code=4401,
            reason=f"Sesión {estado_final.lower()}",
        )
        meta_sesion = await run_in_threadpool(
            db_services.query_one,
            """
            SELECT s.id_usuario_invitado, s.identificador_invitado, v.nombre AS vehiculo_nombre
              FROM sesiones_invitado s
              JOIN vehiculos v ON v.id_vehiculo = s.id_vehiculo
             WHERE s.id_sesion = %s
             LIMIT 1
            """,
            (int(id_sesion),),
        )
        resolved_actor_id = actor_id
        if resolved_actor_id is None and actor_rol == "INVITADO" and meta_sesion:
            resolved_actor_id = meta_sesion.get("id_usuario_invitado")
        await run_in_threadpool(
            registrar_auditoria,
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


async def cerrar_sesion_activa_por_vehiculo(
    id_vehiculo: int,
    *,
    actor_id: Optional[int],
    actor_rol: str,
    motivo: str = "TIENDA_RETOMO_CONTROL",
) -> bool:
    """Si existe una sesión de invitado ACTIVA en esta unidad, envía DETENER, la cancela y cierra su WSS."""
    activa = await run_in_threadpool(
        db_services.query_one,
        """
        SELECT id_sesion, id_vehiculo
          FROM sesiones_invitado
         WHERE vehiculo_activo_lock = %s AND estado = 'ACTIVA'
         LIMIT 1
        """,
        (id_vehiculo,),
    )
    if not activa:
        return False
    return await cerrar_sesion_invitado(
        id_sesion=int(activa["id_sesion"]),
        id_vehiculo=id_vehiculo,
        estado_final="CANCELADA",
        actor_id=actor_id,
        actor_rol=actor_rol,
        motivo=motivo,
    )


async def expirar_sesiones_vencidas_loop() -> None:
    """Vigila en segundo plano reservas vencidas usando threadpool (nunca bloquea el event loop)."""
    while True:
        try:
            vencidas = await run_in_threadpool(
                db_services.query_all,
                """
                SELECT id_sesion, id_vehiculo, id_usuario_invitado
                  FROM sesiones_invitado
                 WHERE estado = 'ACTIVA'
                   AND fecha_expiracion <= CURRENT_TIMESTAMP
                """,
            )
            for s in vencidas:
                await cerrar_sesion_invitado(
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
