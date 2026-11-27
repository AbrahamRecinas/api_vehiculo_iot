from fastapi import APIRouter, Depends, HTTPException

from core.deps import require_roles
from routers.ws_rutas import cancelar_demo_si_activa
from schemas.soporte import SoporteOtorgarRequest
from services import authz_service, db_services, invitado_service
from services.auditoria_service import registrar_auditoria
from services.auth_service import CurrentUser
from ws_manager import manager

router = APIRouter(prefix="/api", tags=["Autorizaciones de Soporte"])


@router.get("/vehiculos/{id_vehiculo}/soporte")
def listar_autorizaciones_soporte(
    id_vehiculo: int,
    current_user: CurrentUser = Depends(require_roles("ADMIN", "USUARIO")),
):
    vehiculo = authz_service.assert_vehicle_read_access(
        current_user, id_vehiculo, accion="VER_SOPORTE"
    )
    if current_user.rol == "USUARIO" and int(vehiculo.get("id_propietario") or 0) != current_user.id_usuario:
        raise HTTPException(status_code=403, detail="No tienes acceso al historial de soporte de esta unidad.")

    # Marcar automáticamente expiradas vencidas para mantener estado honesto
    db_services.execute_write(
        """
        UPDATE autorizaciones_soporte
           SET estado = 'EXPIRADA'
         WHERE id_vehiculo = %s
           AND estado = 'ACTIVA'
           AND fecha_expiracion <= CURRENT_TIMESTAMP
        """,
        (id_vehiculo,),
    )

    return db_services.query_all(
        """
        SELECT a.id_autorizacion, a.id_vehiculo, a.id_propietario, a.id_admin_autorizado,
               u.nombre AS nombre_admin_autorizado,
               a.motivo, a.estado, a.fecha_inicio, a.fecha_expiracion,
               a.fecha_revocacion, a.revocado_por,
               GREATEST(0, TIMESTAMPDIFF(SECOND, CURRENT_TIMESTAMP, a.fecha_expiracion)) AS segundos_restantes
          FROM autorizaciones_soporte a
     LEFT JOIN usuarios u ON u.id_usuario = a.id_admin_autorizado
         WHERE a.id_vehiculo = %s
         ORDER BY a.id_autorizacion DESC
        """,
        (id_vehiculo,),
    )


@router.post("/vehiculos/{id_vehiculo}/soporte/otorgar", status_code=201)
def otorgar_autorizacion_soporte(
    id_vehiculo: int,
    req: SoporteOtorgarRequest,
    current_user: CurrentUser = Depends(require_roles("USUARIO")),
):
    vehiculo = authz_service.get_vehiculo_or_404(id_vehiculo)
    if int(vehiculo.get("id_propietario") or 0) != current_user.id_usuario:
        registrar_auditoria(
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="OTORGAR_SOPORTE",
            recurso_tipo="VEHICULO",
            recurso_id=id_vehiculo,
            resultado="DENEGADO",
            detalle={"motivo": "no_es_propietario"},
        )
        raise HTTPException(
            status_code=403,
            detail="Solo el propietario actual de la unidad puede otorgar autorización de soporte.",
        )

    if vehiculo.get("estado_comercial") != "VENDIDO":
        raise HTTPException(
            status_code=400,
            detail="Solo las unidades en estado VENDIDO requieren autorización de soporte.",
        )

    if req.id_admin_autorizado is not None:
        admin_row = db_services.query_one(
            "SELECT id_usuario FROM usuarios WHERE id_usuario = %s AND rol = 'ADMIN' AND activo = 1 LIMIT 1",
            (req.id_admin_autorizado,),
        )
        if not admin_row:
            raise HTTPException(status_code=400, detail="El administrador indicado no existe o está inactivo.")

    try:
        id_autorizacion = db_services.ejecutar_sp_escritura(
            "sp_otorgar_autorizacion_soporte",
            (
                id_vehiculo,
                current_user.id_usuario,
                req.id_admin_autorizado,
                req.motivo.strip(),
                req.duracion_minutos,
            ),
        )
    except Exception as exc:
        raise db_services.translate_mysql_error(exc, sqlstate_45000_status=400)

    registro = db_services.query_one(
        "SELECT * FROM autorizaciones_soporte WHERE id_autorizacion = %s LIMIT 1",
        (int(id_autorizacion),),
    )

    registrar_auditoria(
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="OTORGAR_SOPORTE",
        recurso_tipo="AUTORIZACION_SOPORTE",
        recurso_id=int(id_autorizacion),
        resultado="EXITO",
        detalle={
            "id_vehiculo": id_vehiculo,
            "duracion_minutos": req.duracion_minutos,
            "id_admin_autorizado": req.id_admin_autorizado,
        },
    )

    return {
        "mensaje": "Autorización de soporte otorgada correctamente.",
        "id_autorizacion": int(id_autorizacion),
        "autorizacion": registro,
    }


@router.post("/soporte/{id_autorizacion}/revocar")
async def revocar_autorizacion_soporte(
    id_autorizacion: int,
    current_user: CurrentUser = Depends(require_roles("USUARIO")),
):
    aut = db_services.query_one(
        """
        SELECT a.id_autorizacion, a.id_vehiculo, a.id_propietario, a.estado, v.id_propietario AS dueno_actual
          FROM autorizaciones_soporte a
          JOIN vehiculos v ON v.id_vehiculo = a.id_vehiculo
         WHERE a.id_autorizacion = %s
         LIMIT 1
        """,
        (id_autorizacion,),
    )
    if not aut:
        raise HTTPException(status_code=404, detail="Autorización de soporte no encontrada.")

    if int(aut.get("dueno_actual") or 0) != current_user.id_usuario:
        registrar_auditoria(
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="REVOCAR_SOPORTE",
            recurso_tipo="AUTORIZACION_SOPORTE",
            recurso_id=id_autorizacion,
            resultado="DENEGADO",
            detalle={"motivo": "no_es_propietario"},
        )
        raise HTTPException(
            status_code=403,
            detail="Solo el propietario actual de la unidad puede revocar esta autorización.",
        )

    fila = db_services.ejecutar_sp_escritura_fila(
        "sp_revocar_autorizacion_soporte",
        (id_autorizacion, current_user.id_usuario),
    )
    actualizadas = int(fila.get("filas_actualizadas") or 0) if fila else 0
    if actualizadas == 0:
        raise HTTPException(status_code=409, detail="La autorización ya no se encuentra ACTIVA.")

    id_vehiculo = int(aut["id_vehiculo"])
    cerrados = 0
    for c in list(manager.browser_connections.get(id_vehiculo, [])):
        if c.rol == "ADMIN" and not authz_service.has_active_support(id_vehiculo, c.id_usuario):
            res = await manager.close_matching_browsers(
                id_vehiculo=id_vehiculo,
                id_usuario=c.id_usuario,
                roles={"ADMIN"},
                code=4403,
                error_code="SOPORTE_REVOCADO",
                reason="Autorización de soporte revocada por el propietario",
            )
            cerrados += len(res)
    if cerrados > 0:
        await cancelar_demo_si_activa(id_vehiculo)
        await invitado_service.emitir_detener_hardware(
            id_vehiculo,
            motivo="SOPORTE_REVOCADO",
            registrar_historial=False,
        )

    registrar_auditoria(
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="REVOCAR_SOPORTE",
        recurso_tipo="AUTORIZACION_SOPORTE",
        recurso_id=id_autorizacion,
        resultado="EXITO",
        detalle={"id_vehiculo": id_vehiculo},
    )
    return {"mensaje": "Autorización de soporte revocada correctamente."}
