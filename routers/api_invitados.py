import json
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from starlette.concurrency import run_in_threadpool

from core.deps import get_optional_user, require_roles
from core.rate_limit import rate_limit_by_ip
from schemas.invitados import SesionInvitadoCreate
from services import auth_service, authz_service, db_services, invitado_service
from services.auth_service import CurrentUser
from ws_manager import manager

router = APIRouter(prefix="/api", tags=["Catálogo Público e Invitados"])


@router.get("/public/modelos")
def catalogo_publico_modelos():
    """Catálogo público de modelos activos (sin datos privados ni inventario de compradores)."""
    modelos = db_services.query_all(
        """
        SELECT id_modelo, codigo_modelo, nombre_comercial, descripcion, url_imagen, capacidades_json
          FROM modelos
         WHERE activo = 1
         ORDER BY id_modelo ASC
        """
    )
    for m in modelos:
        if isinstance(m.get("capacidades_json"), str):
            try:
                m["capacidades_json"] = json.loads(m["capacidades_json"])
            except Exception:
                pass
        m["capacidades"] = db_services.query_all(
            """
            SELECT codigo_fisico, nombre_base, descripcion, permite_temporizado, permitido_invitado_default
              FROM modelo_capacidades
             WHERE id_modelo = %s AND activo = 1
             ORDER BY codigo_fisico ASC
            """,
            (m["id_modelo"],),
        )
    return modelos


@router.get("/public/exhibicion")
def catalogo_publico_exhibicion():
    """
    Lista unidades activas en estado EXHIBICION y su disponibilidad real para prueba exclusiva,
    sin exponer datos de compradores ni unidades DISPONIBLE/VENDIDO/INACTIVO.
    """
    # Expirar sesiones vencidas para reflejar disponibilidad real inmediata
    db_services.execute_write(
        """
        UPDATE sesiones_invitado
           SET estado = 'EXPIRADA', fecha_cierre = fecha_expiracion
         WHERE estado = 'ACTIVA' AND fecha_expiracion <= CURRENT_TIMESTAMP
        """
    )

    unidades = db_services.query_all(
        """
        SELECT v.id_vehiculo, v.nombre, v.modelo, v.descripcion, v.id_modelo,
               m.codigo_modelo, m.nombre_comercial, m.url_imagen,
               s.id_sesion AS sesion_activa_id,
               s.fecha_expiracion AS ocupado_hasta,
               GREATEST(0, TIMESTAMPDIFF(SECOND, CURRENT_TIMESTAMP, s.fecha_expiracion)) AS segundos_ocupacion
          FROM vehiculos v
     LEFT JOIN modelos m ON m.id_modelo = v.id_modelo
     LEFT JOIN sesiones_invitado s
            ON s.vehiculo_activo_lock = v.id_vehiculo
           AND s.estado = 'ACTIVA'
           AND s.fecha_expiracion > CURRENT_TIMESTAMP
         WHERE v.activo = 1
           AND v.estado_comercial = 'EXHIBICION'
           AND (v.id_modelo IS NULL OR m.activo = 1)
         ORDER BY v.id_vehiculo ASC
        """
    )

    resultado = []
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
                "dispositivo_conectado": manager.is_device_connected(int(u["id_vehiculo"])),
            }
        )
    return resultado


@router.post(
    "/invitados/sesiones",
    status_code=201,
    dependencies=[Depends(rate_limit_by_ip("invitado_sesiones", max_requests=10, window_seconds=60))],
)
def solicitar_sesion_invitado(
    req: SesionInvitadoCreate,
    current_user: Optional[CurrentUser] = Depends(get_optional_user),
):
    """
    Reserva de forma exclusiva una unidad en EXHIBICION mediante `sp_iniciar_sesion_invitado`.
    Mapea colisión en `uq_sesion_activa_por_vehiculo` (MySQL 1062) y SQLSTATE 45000 a HTTP 409 Conflict.
    """
    return invitado_service.iniciar_sesion_invitado(
        id_vehiculo=req.id_vehiculo,
        duracion_limite_seg=req.duracion_limite_seg,
        identificador_invitado=req.identificador_invitado,
        current_user=current_user,
    )


@router.get("/invitados/sesiones/actual")
def obtener_sesion_invitado_actual(
    current_user: CurrentUser = Depends(require_roles("INVITADO")),
):
    if not current_user.id_sesion_invitado:
        raise HTTPException(status_code=404, detail="No existe una sesión de invitado activa.")
    sesion = authz_service.get_active_guest_session(current_user.id_sesion_invitado)
    if not sesion:
        raise HTTPException(status_code=401, detail="La sesión de invitado ha expirado.")
    return sesion


@router.post("/invitados/sesiones/cerrar")
async def cerrar_sesion_invitado_actual(
    current_user: CurrentUser = Depends(require_roles("INVITADO")),
):
    """Emite DETENER (12), cierra la sesión exclusiva en RDS y revoca el token del invitado."""
    if not current_user.id_sesion_invitado or not current_user.id_vehiculo_invitado:
        # Invitado autenticado solo en catálogo: revocar token limpiamente
        await run_in_threadpool(auth_service.logout_user, current_user, None)
        return {"mensaje": "Sesión de invitado cerrada correctamente."}

    await invitado_service.cerrar_sesion_invitado(
        id_sesion=current_user.id_sesion_invitado,
        id_vehiculo=current_user.id_vehiculo_invitado,
        estado_final="FINALIZADA",
        actor_id=current_user.id_usuario,
        actor_rol="INVITADO",
        motivo="CIERRE_SOLICITADO_INVITADO",
        revoke_current_user=current_user,
    )
    return {"mensaje": "Sesión de invitado finalizada y comando DETENER emitido."}


@router.post("/invitados/sesiones/{id_sesion}/cancelar")
async def cancelar_sesion_invitado_admin(
    id_sesion: int,
    current_user: CurrentUser = Depends(require_roles("ADMIN")),
):
    """Permite al administrador cancelar una sesión de invitado activa y detener la unidad."""
    sesion = await run_in_threadpool(
        db_services.query_one,
        "SELECT id_sesion, id_vehiculo, estado FROM sesiones_invitado WHERE id_sesion = %s LIMIT 1",
        (id_sesion,),
    )
    if not sesion:
        raise HTTPException(status_code=404, detail="Sesión de invitado no encontrada.")
    if sesion["estado"] != "ACTIVA":
        raise HTTPException(status_code=409, detail="La sesión ya no se encuentra ACTIVA.")

    await invitado_service.cerrar_sesion_invitado(
        id_sesion=id_sesion,
        id_vehiculo=int(sesion["id_vehiculo"]),
        estado_final="CANCELADA",
        actor_id=current_user.id_usuario,
        actor_rol="ADMIN",
        motivo="CANCELADA_POR_ADMIN",
    )
    return {"mensaje": "Sesión de invitado cancelada por administración y unidad detenida."}
