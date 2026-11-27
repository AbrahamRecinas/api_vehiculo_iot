from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from starlette.concurrency import run_in_threadpool

from core.config import settings
from core.deps import get_current_user, require_roles
from core.exceptions import CodedHTTPException
from core.rate_limit import get_client_ip, rate_limiter
from database import get_db_connection
from routers.ws_rutas import cancelar_demo_si_activa
from schemas.comandos import ComandoBase, ComandoUpdate, MovimientoRequest
from schemas.demos import DemoBase, DemoUpdate, MovimientoDemoBase, ReordenarMovimientosRequest
from schemas.vehiculos import (
    AsignarPropietarioRequest,
    ModoExhibicionRequest,
    VehiculoBase,
    VehiculoUpdate,
)
from services import authz_service, db_services, invitado_service
from services.auditoria_service import registrar_auditoria
from services.auth_service import CurrentUser
from ws_manager import manager

router = APIRouter(prefix="/api/vehiculos", tags=["Vehículos, Comandos y Demos"])


def _sanitize_vehiculo_for_guest(v: dict) -> dict:
    return {
        "id_vehiculo": v["id_vehiculo"],
        "nombre": v["nombre"],
        "modelo": v["modelo"],
        "descripcion": v["descripcion"],
        "id_modelo": v["id_modelo"],
        "estado_comercial": v["estado_comercial"],
        "activo": v["activo"],
        "dispositivo_conectado": manager.is_device_connected(int(v["id_vehiculo"])),
    }


def _next_logical_codigo(id_vehiculo: int) -> int:
    row = db_services.query_one(
        "SELECT COALESCE(MAX(codigo), 99) AS max_cod FROM comandos WHERE id_vehiculo = %s",
        (id_vehiculo,),
    )
    return max(100, int(row["max_cod"] or 99) + 1)


# ==============================================================================
# HISTORIAL Y MOVIMIENTO INDIVIDUAL (CONTROL + MONITOREO)
# ==============================================================================
@router.get("/{id_vehiculo}/historial")
def obtener_historial(
    id_vehiculo: int,
    current_user: CurrentUser = Depends(get_current_user),
):
    """Consulta el historial y devuelve COMO MÁXIMO los 10 movimientos más recientes."""
    authz_service.assert_vehicle_operational_access(
        current_user,
        id_vehiculo,
        accion="CONSULTAR_HISTORIAL",
        allow_guest=False,
    )
    try:
        registros = db_services.obtener_historial_limitado(id_vehiculo)
        return {"id_vehiculo": id_vehiculo, "historial": registros}
    except Exception as exc:
        raise db_services.translate_mysql_error(exc)


@router.post("/{id_vehiculo}/movimiento", status_code=201)
async def registrar_movimiento(
    id_vehiculo: int,
    req: MovimientoRequest,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
):
    """
    Ejecuta un movimiento individual (manual continuo o temporizado):
    - Valida RBAC + BOLA + soporte/invitado + comando activo del vehículo.
    - Rate limiting 60 req/min por IP/usuario; DETENER (código físico 12) NUNCA se bloquea por seguridad física.
    - Si es DETENER (código físico 12), cancela cualquier DEMO activa con prioridad absoluta.
    - Registra el `id_comando` lógico en `historial_comandos` y emite el payload WSS congelado.
    """
    vehiculo, comando = await run_in_threadpool(
        authz_service.assert_command_execution_allowed,
        current_user,
        id_vehiculo,
        req.id_comando,
    )

    codigo_fisico = int(comando["codigo_fisico"])
    if codigo_fisico != settings.DETENER_CODIGO_FISICO:
        rate_limiter.check(
            scope="vehiculo_movimiento",
            key=f"{get_client_ip(request)}:{current_user.id_usuario}",
            max_requests=60,
            window_seconds=60,
        )
    codigo_logico = int(comando["codigo"])
    duracion_ms = int(comando["duracion_ms"]) if comando["duracion_ms"] is not None else 0

    if current_user.rol == "USUARIO":
        # Si la tienda retoma control sobre su unidad en exhibición, cerrar sesión de invitado activa
        await invitado_service.cerrar_sesion_activa_por_vehiculo(
            id_vehiculo,
            actor_id=current_user.id_usuario,
            actor_rol="USUARIO",
            motivo="TIENDA_RETOMO_CONTROL",
        )

    if codigo_fisico == settings.DETENER_CODIGO_FISICO:
        await cancelar_demo_si_activa(id_vehiculo)

    origen = "INVITADO" if current_user.rol == "INVITADO" else "API_POST"
    conectado = manager.is_device_connected(id_vehiculo)

    try:
        id_historial = await run_in_threadpool(
            db_services.procesar_movimiento_individual,
            id_vehiculo,
            req.id_comando,
            conectado=conectado,
            origen=origen,
        )
    except Exception as exc:
        raise db_services.translate_mysql_error(exc)

    timestamp = datetime.now().isoformat()
    # Contrato WSS congelado (compatible con Frontend 4.2 + futuro ESP8266)
    evento = {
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
        "timestamp": timestamp,
    }
    await manager.broadcast_to_vehiculo(id_vehiculo, evento)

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
        detalle_mov = {
            "id_vehiculo": id_vehiculo,
            "vehiculo": vehiculo.get("nombre"),
            "id_comando": int(comando["id_comando"]),
            "comando": comando["nombre"],
            "codigo_fisico": codigo_fisico,
            "duracion_ms": duracion_ms,
        }
        if current_user.rol == "INVITADO":
            detalle_mov["id_sesion"] = current_user.id_sesion_invitado
            detalle_mov["identificador"] = current_user.identificador_invitado
        await run_in_threadpool(
            registrar_auditoria,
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
        "id_comando": int(comando["id_comando"]),
        "codigo_fisico": codigo_fisico,
        "duracion_ms": duracion_ms,
        "id_historial": id_historial or None,
    }


# ==============================================================================
# VEHÍCULOS (CRUD + ASIGNACIÓN DE PROPIETARIO)
# ==============================================================================
@router.get("/")
def obtener_vehiculos(
    estado_comercial: Optional[str] = Query(default=None),
    id_modelo: Optional[int] = Query(default=None, ge=1),
    solo_activos: Optional[bool] = Query(default=None),
    current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
):
    if current_user.rol == "USUARIO":
        rows = db_services.query_all(
            """
            SELECT v.*, m.codigo_modelo, m.nombre_comercial,
                   EXISTS(
                       SELECT 1 FROM autorizaciones_soporte a
                        WHERE a.id_vehiculo = v.id_vehiculo
                          AND a.estado = 'ACTIVA'
                          AND a.fecha_expiracion > CURRENT_TIMESTAMP
                   ) AS soporte_activo,
                   EXISTS(
                       SELECT 1 FROM sesiones_invitado s
                        WHERE s.vehiculo_activo_lock = v.id_vehiculo
                          AND s.estado = 'ACTIVA'
                          AND s.fecha_expiracion > CURRENT_TIMESTAMP
                   ) AS sesion_invitado_activa
              FROM vehiculos v
         LEFT JOIN modelos m ON m.id_modelo = v.id_modelo
             WHERE v.id_propietario = %s AND v.activo = 1
             ORDER BY v.id_vehiculo ASC
            """,
            (current_user.id_usuario,),
        )
        for r in rows:
            r["soporte_activo"] = bool(r["soporte_activo"])
            r["sesion_invitado_activa"] = bool(r["sesion_invitado_activa"])
            r["dispositivo_conectado"] = manager.is_device_connected(int(r["id_vehiculo"]))
        return rows

    # ADMIN: listado completo con filtros opcionales
    clauses: list[str] = []
    params: list = []
    if estado_comercial:
        clauses.append("v.estado_comercial = %s")
        params.append(estado_comercial.upper())
    if id_modelo is not None:
        clauses.append("v.id_modelo = %s")
        params.append(id_modelo)
    if solo_activos is True:
        clauses.append("v.activo = 1")
    elif solo_activos is False:
        clauses.append("v.activo = 0")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = db_services.query_all(
        f"""
        SELECT v.*, m.codigo_modelo, m.nombre_comercial,
               u.nombre AS propietario_nombre, u.correo AS propietario_correo,
               EXISTS(
                   SELECT 1 FROM autorizaciones_soporte a
                    WHERE a.id_vehiculo = v.id_vehiculo
                      AND a.estado = 'ACTIVA'
                      AND a.fecha_expiracion > CURRENT_TIMESTAMP
                      AND (a.id_admin_autorizado IS NULL OR a.id_admin_autorizado = %s)
               ) AS soporte_activo
          FROM vehiculos v
     LEFT JOIN modelos m ON m.id_modelo = v.id_modelo
     LEFT JOIN usuarios u ON u.id_usuario = v.id_propietario
          {where_sql}
         ORDER BY v.id_vehiculo ASC
        """,
        tuple([current_user.id_usuario] + params),
    )
    for r in rows:
        r["soporte_activo"] = bool(r["soporte_activo"])
        r["dispositivo_conectado"] = manager.is_device_connected(int(r["id_vehiculo"]))
    return rows


@router.get("/{id_vehiculo}")
def obtener_vehiculo(
    id_vehiculo: int,
    current_user: CurrentUser = Depends(get_current_user),
):
    vehiculo = authz_service.assert_vehicle_read_access(
        current_user, id_vehiculo, accion="VER_VEHICULO"
    )
    if current_user.rol == "INVITADO":
        return _sanitize_vehiculo_for_guest(vehiculo)

    vehiculo["dispositivo_conectado"] = manager.is_device_connected(id_vehiculo)
    if authz_service.is_owned_unit(vehiculo):
        vehiculo["soporte_activo"] = (
            authz_service.has_active_support(id_vehiculo, current_user.id_usuario)
            if current_user.rol == "ADMIN"
            else bool(
                db_services.query_one(
                    """
                    SELECT 1 FROM autorizaciones_soporte
                     WHERE id_vehiculo = %s AND estado = 'ACTIVA' AND fecha_expiracion > CURRENT_TIMESTAMP
                     LIMIT 1
                    """,
                    (id_vehiculo,),
                )
            )
        )
    else:
        vehiculo["soporte_activo"] = False
    return vehiculo


@router.post("/", status_code=201)
def crear_vehiculo(
    req: VehiculoBase,
    current_user: CurrentUser = Depends(require_roles("ADMIN")),
):
    modelo_texto = req.modelo
    if req.id_modelo is not None:
        m = db_services.query_one(
            "SELECT id_modelo, nombre_comercial, activo FROM modelos WHERE id_modelo = %s LIMIT 1",
            (req.id_modelo,),
        )
        if not m:
            raise HTTPException(status_code=400, detail="El modelo indicado no existe.")
        if not bool(m["activo"]):
            raise CodedHTTPException(
                400,
                "No se puede crear una unidad sobre un modelo inactivo.",
                code="MODELO_INACTIVO",
                extra={"id_modelo": req.id_modelo},
            )
        if not modelo_texto:
            modelo_texto = m["nombre_comercial"]

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    comandos_clonados = 0
    try:
        conn.start_transaction()
        cursor.callproc(
            "sp_crear_vehiculo",
            (req.nombre.strip(), modelo_texto, req.descripcion, req.microcontrolador),
        )
        nuevo_id = None
        for res in cursor.stored_results():
            rows = res.fetchall()
            if rows:
                first_row = rows[0]
                nuevo_id = int(
                    first_row["id_vehiculo"] if isinstance(first_row, dict) else first_row[0]
                )

        cursor.execute(
            """
            UPDATE vehiculos
               SET id_modelo = %s,
                   numero_serie = %s,
                   estado_comercial = %s
             WHERE id_vehiculo = %s
            """,
            (
                req.id_modelo,
                req.numero_serie.strip() if req.numero_serie else None,
                req.estado_comercial,
                nuevo_id,
            ),
        )

        # Fabricación automática: clonar comandos base activos desde modelo_capacidades
        if req.id_modelo is not None and nuevo_id is not None:
            cursor.execute(
                """
                SELECT codigo_fisico, nombre_base, descripcion, permitido_invitado_default
                  FROM modelo_capacidades
                 WHERE id_modelo = %s AND activo = 1
                 ORDER BY codigo_fisico ASC
                """,
                (req.id_modelo,),
            )
            capacidades = cursor.fetchall()
            for cap in capacidades:
                cf = int(cap["codigo_fisico"])
                cursor.execute(
                    """
                    INSERT INTO comandos
                        (id_vehiculo, nombre, codigo, descripcion, activo, codigo_fisico, duracion_ms, permitido_invitado)
                    VALUES (%s, %s, %s, %s, 1, %s, NULL, %s)
                    """,
                    (
                        nuevo_id,
                        cap["nombre_base"],
                        cf,
                        cap["descripcion"],
                        cf,
                        1 if cap["permitido_invitado_default"] else 0,
                    ),
                )
                comandos_clonados += 1

        conn.commit()
    except Exception as exc:
        conn.rollback()
        raise db_services.translate_mysql_error(exc)
    finally:
        cursor.close()
        conn.close()

    registrar_auditoria(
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


def _actualizar_vehiculo_db_sync(
    id_vehiculo: int,
    req: VehiculoUpdate,
) -> dict:
    actual = authz_service.get_vehiculo_or_404(id_vehiculo)

    modelo_texto = req.modelo
    if req.id_modelo is not None:
        m = db_services.query_one(
            "SELECT id_modelo, nombre_comercial, activo FROM modelos WHERE id_modelo = %s LIMIT 1",
            (req.id_modelo,),
        )
        if not m:
            raise HTTPException(status_code=400, detail="El modelo indicado no existe.")
        if not bool(m["activo"]) and req.id_modelo != actual.get("id_modelo"):
            raise CodedHTTPException(
                400,
                "No se puede asignar una unidad a un modelo inactivo.",
                code="MODELO_INACTIVO",
                extra={"id_modelo": req.id_modelo},
            )
        if not modelo_texto:
            modelo_texto = m["nombre_comercial"]

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        conn.start_transaction()
        cursor.callproc(
            "sp_actualizar_vehiculo",
            (
                id_vehiculo,
                req.nombre.strip(),
                modelo_texto,
                req.descripcion,
                req.microcontrolador,
                1 if req.activo else 0,
            ),
        )
        for res in cursor.stored_results():
            res.fetchall()

        cursor.execute(
            """
            UPDATE vehiculos
               SET id_modelo = %s,
                   numero_serie = %s,
                   estado_comercial = %s
             WHERE id_vehiculo = %s
            """,
            (
                req.id_modelo,
                req.numero_serie.strip() if req.numero_serie else None,
                req.estado_comercial,
                id_vehiculo,
            ),
        )
        conn.commit()
    except Exception as exc:
        conn.rollback()
        raise db_services.translate_mysql_error(exc)
    finally:
        cursor.close()
        conn.close()

    return authz_service.get_vehiculo_or_404(id_vehiculo)


@router.post("/{id_vehiculo}/actualizar")
async def actualizar_vehiculo(
    id_vehiculo: int,
    req: VehiculoUpdate,
    current_user: CurrentUser = Depends(require_roles("ADMIN")),
):
    sesion_cancelada = False
    unidad_desactivada = (not req.activo) or req.estado_comercial == "INACTIVO"
    if req.estado_comercial != "EXHIBICION" or not req.activo:
        sesion_cancelada = await invitado_service.cerrar_sesion_activa_por_vehiculo(
            id_vehiculo,
            actor_id=current_user.id_usuario,
            actor_rol="ADMIN",
            motivo=f"ADMIN_CAMBIO_ESTADO_{req.estado_comercial}",
        )

    actualizado = await run_in_threadpool(_actualizar_vehiculo_db_sync, id_vehiculo, req)

    if unidad_desactivada:
        await cancelar_demo_si_activa(id_vehiculo)
        await invitado_service.emitir_detener_hardware(
            id_vehiculo,
            motivo="UNIDAD_DESACTIVADA",
            registrar_historial=False,
        )
        await manager.close_matching_browsers(
            id_vehiculo=id_vehiculo,
            code=4410,
            error_code="UNIDAD_INACTIVA",
            reason="Unidad desactivada por administración.",
        )

    await run_in_threadpool(
        registrar_auditoria,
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


@router.post("/{id_vehiculo}/eliminar")
async def eliminar_vehiculo(
    id_vehiculo: int,
    current_user: CurrentUser = Depends(require_roles("ADMIN")),
):
    await run_in_threadpool(authz_service.get_vehiculo_or_404, id_vehiculo)
    await invitado_service.cerrar_sesion_activa_por_vehiculo(
        id_vehiculo,
        actor_id=current_user.id_usuario,
        actor_rol="ADMIN",
        motivo="ADMIN_BAJA_VEHICULO",
    )
    await cancelar_demo_si_activa(id_vehiculo)
    await invitado_service.emitir_detener_hardware(
        id_vehiculo,
        motivo="UNIDAD_DADA_DE_BAJA",
        registrar_historial=False,
    )
    await manager.close_matching_browsers(
        id_vehiculo=id_vehiculo,
        code=4410,
        error_code="UNIDAD_INACTIVA",
        reason="Unidad dada de baja por administración.",
    )
    try:
        fila = await run_in_threadpool(db_services.ejecutar_sp_escritura_fila, "sp_eliminar_vehiculo", (id_vehiculo,))
    except Exception as exc:
        raise db_services.translate_mysql_error(exc)

    modo_baja = fila.get("modo_baja", "BAJA_LOGICA") if fila else "BAJA_LOGICA"
    mensaje = fila.get("mensaje", "Vehículo procesado.") if fila else "Vehículo procesado."

    await run_in_threadpool(
        registrar_auditoria,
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
    id_vehiculo: int,
    req: AsignarPropietarioRequest,
    id_admin: int,
) -> dict:
    authz_service.get_vehiculo_or_404(id_vehiculo)

    if req.id_nuevo_propietario is not None:
        cliente = db_services.query_one(
            "SELECT id_usuario, rol, activo FROM usuarios WHERE id_usuario = %s LIMIT 1",
            (req.id_nuevo_propietario,),
        )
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
        db_services.ejecutar_sp_escritura(
            "sp_asignar_propietario_vehiculo",
            (
                id_vehiculo,
                req.id_nuevo_propietario,
                estado_objetivo,
                id_admin,
                req.motivo,
            ),
        )
    except Exception as exc:
        raise db_services.translate_mysql_error(exc)

    return authz_service.get_vehiculo_or_404(id_vehiculo)


@router.post("/{id_vehiculo}/asignar-propietario")
async def asignar_propietario_vehiculo(
    id_vehiculo: int,
    req: AsignarPropietarioRequest,
    current_user: CurrentUser = Depends(require_roles("ADMIN")),
):
    """Asigna o reasigna el propietario de una unidad mediante `sp_asignar_propietario_vehiculo`."""
    actualizado = await run_in_threadpool(
        _asignar_propietario_db_sync, id_vehiculo, req, current_user.id_usuario
    )

    sesion_cancelada = False
    if actualizado.get("estado_comercial") != "EXHIBICION":
        sesion_cancelada = await invitado_service.cerrar_sesion_activa_por_vehiculo(
            id_vehiculo,
            actor_id=current_user.id_usuario,
            actor_rol="ADMIN",
            motivo="ADMIN_ASIGNO_PROPIETARIO",
        )

    nuevo_prop_id = actualizado.get("id_propietario")
    closed_users = await manager.close_matching_browsers(
        id_vehiculo=id_vehiculo,
        roles={"USUARIO"},
        exclude_user_id=int(nuevo_prop_id) if nuevo_prop_id is not None else None,
        code=4403,
        error_code="PROPIETARIO_CAMBIADO",
        reason="La unidad cambió de propietario.",
    )
    closed_admins = (
        await manager.close_matching_browsers(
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
        await cancelar_demo_si_activa(id_vehiculo)
        await invitado_service.emitir_detener_hardware(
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


@router.post("/{id_vehiculo}/modo-exhibicion")
async def cambiar_modo_exhibicion_tienda(
    id_vehiculo: int,
    req: ModoExhibicionRequest,
    current_user: CurrentUser = Depends(require_roles("USUARIO")),
):
    """
    Permite a la tienda (USUARIO propietario) alternar una unidad propia entre VENDIDO y EXHIBICION.
    - También normaliza unidades propias activas que hayan quedado en DISPONIBLE tras asignación.
    - Al pasar a VENDIDO, si existe sesión de invitado activa emite DETENER (12),
      cierra la sesión vía sp_cerrar_sesion_invitado(..., 'CANCELADA') y cierra su WSS.
    - ADMIN continúa bloqueado (403) en unidades con id_propietario IS NOT NULL salvo soporte activo.
    """
    vehiculo = await run_in_threadpool(
        authz_service.assert_vehicle_read_access,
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
        sesion_cancelada = await invitado_service.cerrar_sesion_activa_por_vehiculo(
            id_vehiculo,
            actor_id=current_user.id_usuario,
            actor_rol="USUARIO",
            motivo=req.motivo or "TIENDA_DESACTIVO_EXHIBICION",
        )
        await manager.close_matching_browsers(
            id_vehiculo=id_vehiculo,
            roles={"INVITADO"},
            code=4403,
            error_code="EXHIBICION_DESHABILITADA",
            reason="Modo exhibición desactivado por el propietario.",
        )

    _, affected = await run_in_threadpool(
        db_services.execute_write,
        "UPDATE vehiculos SET estado_comercial = %s WHERE id_vehiculo = %s AND id_propietario = %s",
        (nuevo_estado, id_vehiculo, current_user.id_usuario),
    )

    actualizado = await run_in_threadpool(authz_service.get_vehiculo_or_404, id_vehiculo)
    if actualizado.get("estado_comercial") != nuevo_estado:
        raise HTTPException(
            status_code=500,
            detail="No se pudo confirmar la actualización de estado_comercial en la base de datos.",
        )

    await run_in_threadpool(
        registrar_auditoria,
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


@router.get("/{id_vehiculo}/propietarios-historial")
def obtener_historial_propietarios(
    id_vehiculo: int,
    current_user: CurrentUser = Depends(require_roles("ADMIN")),
):
    authz_service.get_vehiculo_or_404(id_vehiculo)
    return db_services.query_all(
        """
        SELECT h.id_asignacion, h.id_vehiculo,
               h.id_usuario_anterior, ua.nombre AS nombre_anterior, ua.correo AS correo_anterior,
               h.id_usuario_nuevo, un.nombre AS nombre_nuevo, un.correo AS correo_nuevo,
               h.asignado_por, up.nombre AS asignado_por_nombre,
               h.motivo, h.fecha_asignacion
          FROM vehiculo_propietarios_historial h
     LEFT JOIN usuarios ua ON ua.id_usuario = h.id_usuario_anterior
     LEFT JOIN usuarios un ON un.id_usuario = h.id_usuario_nuevo
     LEFT JOIN usuarios up ON up.id_usuario = h.asignado_por
         WHERE h.id_vehiculo = %s
         ORDER BY h.fecha_asignacion DESC, h.id_asignacion DESC
        """,
        (id_vehiculo,),
    )


# ==============================================================================
# ESTADO OPERATIVO
# ==============================================================================
@router.get("/{id_vehiculo}/estado")
def obtener_estado(
    id_vehiculo: int,
    current_user: CurrentUser = Depends(get_current_user),
):
    authz_service.assert_vehicle_operational_access(
        current_user,
        id_vehiculo,
        accion="CONSULTAR_ESTADO",
        allow_guest=True,
    )
    rows = db_services.ejecutar_sp_lectura("sp_obtener_estado", (id_vehiculo,))
    conectado_real = manager.is_device_connected(id_vehiculo)
    for row in rows:
        row["conectado"] = conectado_real
    return rows


# ==============================================================================
# COMANDOS (Base protegidos vs Temporizados personalizados v2)
# ==============================================================================
def _anotar_base_activa_comandos(rows: list[dict], detener_codigo_fisico: int) -> list[dict]:
    inactive_bases = {
        int(r.get("codigo_fisico") or r.get("codigo") or 0)
        for r in (rows or [])
        if (r.get("duracion_ms") is None or int(r.get("duracion_ms") or 0) == 0)
        and not bool(r.get("activo"))
        and int(r.get("codigo_fisico") or r.get("codigo") or 0) != detener_codigo_fisico
    }
    annotated: list[dict] = []
    for r in rows or []:
        cf = int(r.get("codigo_fisico") or r.get("codigo") or 0)
        item = dict(r)
        item["base_activa"] = (cf == detener_codigo_fisico) or (cf not in inactive_bases)
        annotated.append(item)
    return annotated


@router.get("/{id_vehiculo}/comandos")
def obtener_comandos(
    id_vehiculo: int,
    current_user: CurrentUser = Depends(get_current_user),
):
    authz_service.assert_vehicle_read_access(
        current_user, id_vehiculo, accion="VER_COMANDOS"
    )
    rows = db_services.ejecutar_sp_lectura("sp_obtener_comandos_vehiculo", (id_vehiculo,))
    annotated = _anotar_base_activa_comandos(rows, settings.DETENER_CODIGO_FISICO)
    if current_user.rol == "INVITADO":
        return [
            r
            for r in annotated
            if bool(r.get("permitido_invitado"))
            or int(r.get("codigo_fisico") or r.get("codigo") or 0) == settings.DETENER_CODIGO_FISICO
        ]
    return annotated


@router.post("/{id_vehiculo}/comandos", status_code=201)
async def crear_comando(
    id_vehiculo: int,
    req: ComandoBase,
    current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
):
    await run_in_threadpool(
        authz_service.assert_vehicle_read_access,
        current_user,
        id_vehiculo,
        accion="CREAR_COMANDO",
    )

    if current_user.rol == "USUARIO":
        if req.duracion_ms is None or req.duracion_ms <= 0:
            await run_in_threadpool(
                registrar_auditoria,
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
        codigo_logico = req.codigo if req.codigo is not None else await run_in_threadpool(_next_logical_codigo, id_vehiculo)
        codigo_fisico = req.codigo_fisico
        permitido_invitado = 1 if req.permitido_invitado else 0
    else:
        if req.codigo is None:
            codigo_logico = await run_in_threadpool(_next_logical_codigo, id_vehiculo)
        else:
            codigo_logico = req.codigo
        codigo_fisico = req.codigo_fisico if req.codigo_fisico is not None else codigo_logico
        permitido_invitado = 1 if req.permitido_invitado else 0

    if req.duracion_ms is not None and req.duracion_ms > 0 and codigo_fisico != settings.DETENER_CODIGO_FISICO:
        base_cmd = await run_in_threadpool(
            db_services.query_one,
            "SELECT id_comando, nombre, activo FROM comandos WHERE id_vehiculo = %s AND codigo_fisico = %s AND duracion_ms IS NULL LIMIT 1",
            (id_vehiculo, codigo_fisico),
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
            db_services.ejecutar_sp_escritura,
            "sp_crear_comando_v2",
            (
                id_vehiculo,
                req.nombre.strip(),
                codigo_logico,
                req.descripcion,
                codigo_fisico,
                req.duracion_ms,
                permitido_invitado,
            ),
        )
    except Exception as exc:
        raise db_services.translate_mysql_error(exc, sqlstate_45000_status=400)

    comandos_actuales = await run_in_threadpool(
        db_services.ejecutar_sp_lectura, "sp_obtener_comandos_vehiculo", (id_vehiculo,)
    )
    await manager.broadcast_comandos_actualizados(
        id_vehiculo,
        comandos_actuales,
        detener_codigo_fisico=settings.DETENER_CODIGO_FISICO,
        motivo="COMANDO_CREADO",
    )

    await run_in_threadpool(
        registrar_auditoria,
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


@router.post("/comandos/{id_comando}/actualizar")
async def actualizar_comando(
    id_comando: int,
    req: ComandoUpdate,
    current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
):
    existente = await run_in_threadpool(authz_service.get_comando_or_404, id_comando)
    id_vehiculo = int(existente["id_vehiculo"])
    await run_in_threadpool(
        authz_service.assert_vehicle_read_access,
        current_user,
        id_vehiculo,
        accion="ACTUALIZAR_COMANDO",
    )

    if current_user.rol == "USUARIO":
        if existente.get("duracion_ms") is None:
            await run_in_threadpool(
                registrar_auditoria,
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
        codigo_logico = req.codigo if req.codigo is not None else int(existente["codigo"])
        codigo_fisico = req.codigo_fisico if req.codigo_fisico is not None else int(existente["codigo_fisico"])
        permitido_invitado = 1 if req.permitido_invitado else 0
    else:
        codigo_logico = req.codigo if req.codigo is not None else int(existente["codigo"])
        codigo_fisico = req.codigo_fisico if req.codigo_fisico is not None else int(existente["codigo_fisico"])
        permitido_invitado = 1 if req.permitido_invitado else 0

    if authz_service.is_detener_base_command(existente):
        if (
            (not req.activo)
            or codigo_fisico != settings.DETENER_CODIGO_FISICO
            or (req.duracion_ms is not None and req.duracion_ms > 0)
        ):
            raise CodedHTTPException(
                400,
                "El paro de emergencia (DETENER, código 12) no puede desactivarse por seguridad.",
                code="DETENER_PROTEGIDO",
                extra={"id_comando": id_comando},
            )

    if req.activo and req.duracion_ms is not None and req.duracion_ms > 0 and codigo_fisico != settings.DETENER_CODIGO_FISICO:
        base_cmd = await run_in_threadpool(
            db_services.query_one,
            "SELECT id_comando, nombre, activo FROM comandos WHERE id_vehiculo = %s AND codigo_fisico = %s AND duracion_ms IS NULL LIMIT 1",
            (id_vehiculo, codigo_fisico),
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
            db_services.ejecutar_sp_escritura,
            "sp_actualizar_comando_v2",
            (
                id_comando,
                req.nombre.strip(),
                codigo_logico,
                req.descripcion,
                1 if req.activo else 0,
                codigo_fisico,
                req.duracion_ms,
                permitido_invitado,
            ),
        )
    except Exception as exc:
        raise db_services.translate_mysql_error(exc, sqlstate_45000_status=400)

    if not req.activo:
        estado_actual = await run_in_threadpool(
            db_services.query_one,
            """
            SELECT e.id_comando, c.codigo_fisico
              FROM estado_vehiculo e
              JOIN comandos c ON c.id_comando = e.id_comando
             WHERE e.id_vehiculo = %s
             LIMIT 1
            """,
            (id_vehiculo,),
        )
        debe_frenar = False
        if estado_actual:
            if int(estado_actual["id_comando"]) == id_comando:
                debe_frenar = True
            elif existente.get("duracion_ms") is None and int(estado_actual.get("codigo_fisico") or 0) == codigo_fisico:
                debe_frenar = True
        if debe_frenar:
            await invitado_service.emitir_detener_hardware(
                id_vehiculo,
                motivo="COMANDO_DESHABILITADO",
                registrar_historial=False,
            )

    comandos_actuales = await run_in_threadpool(
        db_services.ejecutar_sp_lectura, "sp_obtener_comandos_vehiculo", (id_vehiculo,)
    )
    await manager.broadcast_comandos_actualizados(
        id_vehiculo,
        comandos_actuales,
        detener_codigo_fisico=settings.DETENER_CODIGO_FISICO,
        motivo="COMANDO_ACTUALIZADO",
    )

    await run_in_threadpool(
        registrar_auditoria,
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


@router.post("/comandos/{id_comando}/eliminar")
async def eliminar_comando(
    id_comando: int,
    current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
):
    existente = await run_in_threadpool(authz_service.get_comando_or_404, id_comando)
    id_vehiculo = int(existente["id_vehiculo"])
    await run_in_threadpool(
        authz_service.assert_vehicle_read_access,
        current_user,
        id_vehiculo,
        accion="ELIMINAR_COMANDO",
    )

    if authz_service.is_detener_base_command(existente):
        raise CodedHTTPException(
            400,
            "El paro de emergencia (DETENER, código 12) no puede eliminarse por seguridad.",
            code="DETENER_PROTEGIDO",
            extra={"id_comando": id_comando},
        )

    if current_user.rol == "USUARIO" and existente.get("duracion_ms") is None:
        await run_in_threadpool(
            registrar_auditoria,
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
        await run_in_threadpool(db_services.ejecutar_sp_escritura, "sp_eliminar_comando", (id_comando,))
    except Exception as exc:
        raise db_services.translate_mysql_error(exc)

    comandos_actuales = await run_in_threadpool(
        db_services.ejecutar_sp_lectura, "sp_obtener_comandos_vehiculo", (id_vehiculo,)
    )
    await manager.broadcast_comandos_actualizados(
        id_vehiculo,
        comandos_actuales,
        detener_codigo_fisico=settings.DETENER_CODIGO_FISICO,
        motivo="COMANDO_ELIMINADO",
    )

    await run_in_threadpool(
        registrar_auditoria,
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="ELIMINAR_COMANDO",
        recurso_tipo="COMANDO",
        recurso_id=id_comando,
        resultado="EXITO",
        detalle={"id_vehiculo": id_vehiculo, "nombre": existente["nombre"]},
    )
    return {"mensaje": "Comando eliminado correctamente."}


# ==============================================================================
# DEMOS (FABRICA vs PRIVADA)
# ==============================================================================
@router.get("/{id_vehiculo}/demos")
def obtener_demos(
    id_vehiculo: int,
    current_user: CurrentUser = Depends(get_current_user),
):
    if current_user.rol == "INVITADO":
        authz_service.assert_vehicle_operational_access(
            current_user, id_vehiculo, accion="VER_DEMOS", allow_guest=True
        )
        return db_services.query_all(
            """
            SELECT d.*
              FROM demos d
             WHERE d.id_vehiculo = %s
               AND d.activo = 1
               AND d.tipo = 'FABRICA'
               AND NOT EXISTS (
                   SELECT 1
                     FROM demo_movimientos dm
                     JOIN comandos c ON c.id_comando = dm.id_comando
                    WHERE dm.id_demo = d.id_demo
                      AND (c.activo = 0 OR (c.permitido_invitado = 0 AND c.codigo_fisico <> %s))
               )
             ORDER BY d.id_demo ASC
            """,
            (id_vehiculo, settings.DETENER_CODIGO_FISICO),
        )

    vehiculo = authz_service.assert_vehicle_read_access(
        current_user, id_vehiculo, accion="VER_DEMOS"
    )
    todas = db_services.ejecutar_sp_lectura("sp_obtener_demos", (id_vehiculo,))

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

    # ADMIN: en unidades con propietario (VENDIDO o EXHIBICION de tienda), no listar demos PRIVADA salvo soporte vigente
    if authz_service.is_owned_unit(vehiculo):
        tiene_soporte = authz_service.has_active_support(id_vehiculo, current_user.id_usuario)
        if not tiene_soporte:
            return [d for d in todas if d["tipo"] == "FABRICA"]
        return todas

    # Para unidades DISPONIBLE/EXHIBICION/INACTIVO, el ADMIN ve demos FABRICA
    return [d for d in todas if d["tipo"] == "FABRICA"]


@router.post("/{id_vehiculo}/demos", status_code=201)
async def crear_demo(
    id_vehiculo: int,
    req: DemoBase,
    current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
):
    vehiculo = await run_in_threadpool(
        authz_service.assert_vehicle_read_access,
        current_user,
        id_vehiculo,
        accion="CREAR_DEMO",
    )

    if current_user.rol == "ADMIN":
        if req.tipo == "PRIVADA":
            await run_in_threadpool(
                registrar_auditoria,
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
        id_modelo = req.id_modelo if req.id_modelo is not None else vehiculo.get("id_modelo")
        try:
            nuevo_id = await run_in_threadpool(
                db_services.ejecutar_sp_escritura,
                "sp_crear_demo",
                (id_vehiculo, req.nombre.strip(), req.descripcion),
            )
            if id_modelo is not None:
                await run_in_threadpool(
                    db_services.execute_write,
                    "UPDATE demos SET id_modelo = %s WHERE id_demo = %s",
                    (id_modelo, int(nuevo_id)),
                )
        except Exception as exc:
            raise db_services.translate_mysql_error(exc)
        tipo_final = "FABRICA"
    else:
        if req.tipo == "FABRICA":
            await run_in_threadpool(
                registrar_auditoria,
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
        try:
            nuevo_id, _ = await run_in_threadpool(
                db_services.execute_write,
                """
                INSERT INTO demos (id_vehiculo, nombre, descripcion, activo, tipo, id_propietario, id_modelo)
                VALUES (%s, %s, %s, 1, 'PRIVADA', %s, %s)
                """,
                (
                    id_vehiculo,
                    req.nombre.strip(),
                    req.descripcion,
                    current_user.id_usuario,
                    vehiculo.get("id_modelo"),
                ),
            )
        except Exception as exc:
            raise db_services.translate_mysql_error(exc)
        tipo_final = "PRIVADA"

    await manager.broadcast_demos_actualizadas(id_vehiculo, motivo="DEMO_CREADA")
    await run_in_threadpool(
        registrar_auditoria,
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="CREAR_DEMO",
        recurso_tipo="DEMO",
        recurso_id=nuevo_id,
        resultado="EXITO",
        detalle={"id_vehiculo": id_vehiculo, "tipo": tipo_final, "nombre": req.nombre},
    )
    return {"mensaje": "Demo creada correctamente.", "id_demo": int(nuevo_id), "tipo": tipo_final}


@router.post("/demos/{id_demo}/actualizar")
async def actualizar_demo(
    id_demo: int,
    req: DemoUpdate,
    current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
):
    demo, _ = await run_in_threadpool(
        authz_service.assert_demo_write_access,
        current_user,
        id_demo,
        accion="ACTUALIZAR_DEMO",
    )
    try:
        await run_in_threadpool(
            db_services.ejecutar_sp_escritura,
            "sp_actualizar_demo",
            (id_demo, req.nombre.strip(), req.descripcion, 1 if req.activo else 0),
        )
    except Exception as exc:
        raise db_services.translate_mysql_error(exc)

    id_vehiculo = int(demo["id_vehiculo"])
    if not req.activo:
        if await cancelar_demo_si_activa(id_vehiculo):
            await invitado_service.emitir_detener_hardware(
                id_vehiculo,
                motivo="DEMO_DESACTIVADA",
                registrar_historial=False,
            )
    await manager.broadcast_demos_actualizadas(id_vehiculo, motivo="DEMO_ACTUALIZADA")

    await run_in_threadpool(
        registrar_auditoria,
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="ACTUALIZAR_DEMO",
        recurso_tipo="DEMO",
        recurso_id=id_demo,
        resultado="EXITO",
        detalle={"tipo": demo["tipo"], "activo": req.activo},
    )
    return {"mensaje": "Demo actualizada correctamente."}


@router.post("/demos/{id_demo}/eliminar")
async def eliminar_demo(
    id_demo: int,
    current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
):
    demo, _ = await run_in_threadpool(
        authz_service.assert_demo_write_access,
        current_user,
        id_demo,
        accion="ELIMINAR_DEMO",
    )
    id_vehiculo = int(demo["id_vehiculo"])
    try:
        await run_in_threadpool(db_services.ejecutar_sp_escritura, "sp_eliminar_demo", (id_demo,))
    except Exception as exc:
        raise db_services.translate_mysql_error(exc)

    if await cancelar_demo_si_activa(id_vehiculo):
        await invitado_service.emitir_detener_hardware(
            id_vehiculo,
            motivo="DEMO_ELIMINADA",
            registrar_historial=False,
        )
    await manager.broadcast_demos_actualizadas(id_vehiculo, motivo="DEMO_ELIMINADA")

    await run_in_threadpool(
        registrar_auditoria,
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="ELIMINAR_DEMO",
        recurso_tipo="DEMO",
        recurso_id=id_demo,
        resultado="EXITO",
        detalle={"tipo": demo["tipo"], "id_vehiculo": demo["id_vehiculo"]},
    )
    return {"mensaje": "Demo eliminada correctamente."}


# ==============================================================================
# MOVIMIENTOS DE DEMO (validación de comando por vehículo + reordenamiento)
# ==============================================================================
@router.get("/demos/{id_demo}/movimientos")
def obtener_movimientos_demo_http(
    id_demo: int,
    current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
):
    authz_service.assert_demo_read_access(current_user, id_demo)
    return db_services.ejecutar_sp_lectura("sp_obtener_movimientos_demo", (id_demo,))


@router.post("/demos/{id_demo}/movimientos", status_code=201)
def agregar_movimiento_demo(
    id_demo: int,
    req: MovimientoDemoBase,
    current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
):
    demo, _ = authz_service.assert_demo_write_access(
        current_user, id_demo, accion="AGREGAR_MOVIMIENTO_DEMO"
    )
    # Validación obligatoria antes del SP: id_comando debe pertenecer al mismo vehículo y estar activo
    authz_service.assert_command_belongs_to_demo_vehicle(current_user, demo, req.id_comando)

    try:
        db_services.ejecutar_sp_escritura(
            "sp_agregar_movimiento_demo",
            (id_demo, req.id_comando, req.orden, req.duracion_ms, req.pausa_ms),
        )
    except Exception as exc:
        raise db_services.translate_mysql_error(exc)

    registrar_auditoria(
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="AGREGAR_MOVIMIENTO_DEMO",
        recurso_tipo="DEMO",
        recurso_id=id_demo,
        resultado="EXITO",
        detalle={"id_comando": req.id_comando, "orden": req.orden, "duracion_ms": req.duracion_ms},
    )
    return {"mensaje": "Movimiento de demo agregado correctamente."}


@router.post("/demos/{id_demo}/movimientos/reordenar")
def reordenar_movimientos_demo(
    id_demo: int,
    req: ReordenarMovimientosRequest,
    current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
):
    """Reordena atómicamente pasos de una demo con desplazamiento positivo (+10000) evitando colisiones."""
    authz_service.assert_demo_write_access(
        current_user, id_demo, accion="REORDENAR_MOVIMIENTOS_DEMO"
    )
    try:
        movimientos = db_services.reordenar_movimientos_demo(id_demo, req.orden_ids)
    except Exception as exc:
        raise db_services.translate_mysql_error(exc)

    registrar_auditoria(
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="REORDENAR_MOVIMIENTOS_DEMO",
        recurso_tipo="DEMO",
        recurso_id=id_demo,
        resultado="EXITO",
        detalle={"orden_ids": req.orden_ids},
    )
    return {"mensaje": "Pasos de demo reordenados correctamente.", "movimientos": movimientos}


@router.post("/movimientos_demo/{id_demo_movimiento}/actualizar")
def actualizar_movimiento_demo(
    id_demo_movimiento: int,
    req: MovimientoDemoBase,
    current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
):
    mov = authz_service.get_demo_movimiento_or_404(id_demo_movimiento)
    demo, _ = authz_service.assert_demo_write_access(
        current_user, int(mov["id_demo"]), accion="ACTUALIZAR_MOVIMIENTO_DEMO"
    )
    # Validación obligatoria antes del SP: id_comando debe pertenecer al mismo vehículo y estar activo
    authz_service.assert_command_belongs_to_demo_vehicle(current_user, demo, req.id_comando)

    try:
        db_services.ejecutar_sp_escritura(
            "sp_actualizar_movimiento_demo",
            (id_demo_movimiento, req.id_comando, req.orden, req.duracion_ms, req.pausa_ms),
        )
    except Exception as exc:
        raise db_services.translate_mysql_error(exc)

    registrar_auditoria(
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="ACTUALIZAR_MOVIMIENTO_DEMO",
        recurso_tipo="DEMO_MOVIMIENTO",
        recurso_id=id_demo_movimiento,
        resultado="EXITO",
        detalle={"id_demo": mov["id_demo"], "id_comando": req.id_comando, "orden": req.orden},
    )
    return {"mensaje": "Movimiento de demo actualizado correctamente."}


@router.post("/movimientos_demo/{id_demo_movimiento}/eliminar")
def eliminar_movimiento_demo(
    id_demo_movimiento: int,
    current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
):
    mov = authz_service.get_demo_movimiento_or_404(id_demo_movimiento)
    authz_service.assert_demo_write_access(
        current_user, int(mov["id_demo"]), accion="ELIMINAR_MOVIMIENTO_DEMO"
    )
    try:
        db_services.ejecutar_sp_escritura("sp_eliminar_movimiento_demo", (id_demo_movimiento,))
    except Exception as exc:
        raise db_services.translate_mysql_error(exc)

    registrar_auditoria(
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="ELIMINAR_MOVIMIENTO_DEMO",
        recurso_tipo="DEMO_MOVIMIENTO",
        recurso_id=id_demo_movimiento,
        resultado="EXITO",
        detalle={"id_demo": mov["id_demo"]},
    )
    return {"mensaje": "Movimiento de demo eliminado correctamente."}
