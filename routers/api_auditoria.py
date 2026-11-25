import json
from typing import Optional
from fastapi import APIRouter, Depends, Query

from core.deps import require_roles
from services import db_services
from services.auth_service import CurrentUser
from ws_manager import manager

router = APIRouter(prefix="/api", tags=["Auditoría y Dashboard (ADMIN)"])


@router.get("/auditoria/")
def consultar_auditoria(
    fecha_desde: Optional[str] = Query(default=None, description="ISO date/datetime YYYY-MM-DD"),
    fecha_hasta: Optional[str] = Query(default=None, description="ISO date/datetime YYYY-MM-DD"),
    id_actor: Optional[int] = Query(default=None, ge=1),
    rol_actor: Optional[str] = Query(default=None),
    accion: Optional[str] = Query(default=None),
    recurso_tipo: Optional[str] = Query(default=None),
    resultado: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: CurrentUser = Depends(require_roles("ADMIN")),
):
    where_clauses: list[str] = []
    params: list = []

    if fecha_desde:
        where_clauses.append("a.fecha_hora >= %s")
        params.append(fecha_desde)
    if fecha_hasta:
        # Si envían solo fecha YYYY-MM-DD, incluir hasta el final del día
        fh = f"{fecha_hasta} 23:59:59" if len(fecha_hasta) == 10 else fecha_hasta
        where_clauses.append("a.fecha_hora <= %s")
        params.append(fh)
    if id_actor is not None:
        where_clauses.append("a.id_actor = %s")
        params.append(id_actor)
    if rol_actor:
        where_clauses.append("a.rol_actor = %s")
        params.append(rol_actor.upper())
    if accion:
        where_clauses.append("a.accion LIKE %s")
        params.append(f"%{accion.strip().upper()}%")
    if recurso_tipo:
        where_clauses.append("a.recurso_tipo = %s")
        params.append(recurso_tipo.upper())
    if resultado:
        where_clauses.append("a.resultado = %s")
        params.append(resultado.upper())

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    count_row = db_services.query_one(
        f"SELECT COUNT(*) AS total FROM auditoria a {where_sql}",
        tuple(params),
    )
    total = int(count_row["total"]) if count_row else 0

    rows = db_services.query_all(
        f"""
        SELECT a.id_auditoria, a.fecha_hora, a.id_actor,
               u.nombre AS nombre_actor, u.correo AS correo_actor,
               a.rol_actor, a.accion, a.recurso_tipo, a.recurso_id,
               v.id_vehiculo AS vehiculo_id, v.nombre AS vehiculo_nombre,
               a.resultado, a.detalle_json
          FROM auditoria a
     LEFT JOIN usuarios u ON u.id_usuario = a.id_actor
     LEFT JOIN vehiculos v
            ON v.id_vehiculo = CASE
                WHEN a.recurso_tipo = 'VEHICULO' AND a.recurso_id REGEXP '^[0-9]+$'
                    THEN CAST(a.recurso_id AS UNSIGNED)
                WHEN JSON_VALID(a.detalle_json)
                 AND JSON_UNQUOTE(JSON_EXTRACT(a.detalle_json, '$.id_vehiculo')) REGEXP '^[0-9]+$'
                    THEN CAST(JSON_UNQUOTE(JSON_EXTRACT(a.detalle_json, '$.id_vehiculo')) AS UNSIGNED)
                ELSE NULL
            END
          {where_sql}
         ORDER BY a.fecha_hora DESC, a.id_auditoria DESC
         LIMIT %s OFFSET %s
        """,
        tuple(params + [limit, offset]),
    )

    for r in rows:
        if isinstance(r.get("detalle_json"), str):
            try:
                r["detalle_json"] = json.loads(r["detalle_json"])
            except Exception:
                pass

    return {"total": total, "limit": limit, "offset": offset, "items": rows}


@router.get("/admin/dashboard")
def obtener_dashboard_admin(
    current_user: CurrentUser = Depends(require_roles("ADMIN")),
):
    """Métricas agregadas reales desde RDS y estado vivo de canales de dispositivo."""
    modelos_kpi = db_services.query_one(
        "SELECT COUNT(*) AS total, SUM(activo = 1) AS activos FROM modelos"
    )
    vehiculos_estados = db_services.query_all(
        """
        SELECT estado_comercial, COUNT(*) AS cantidad
          FROM vehiculos
         GROUP BY estado_comercial
        """
    )
    usuarios_kpi = db_services.query_all(
        """
        SELECT rol, COUNT(*) AS total, SUM(activo = 1) AS activos
          FROM usuarios
         GROUP BY rol
        """
    )
    sesiones_activas = db_services.query_all(
        """
        SELECT s.id_sesion, s.id_vehiculo, v.nombre AS vehiculo_nombre,
               s.identificador_invitado, s.fecha_inicio, s.fecha_expiracion,
               GREATEST(0, TIMESTAMPDIFF(SECOND, CURRENT_TIMESTAMP, s.fecha_expiracion)) AS segundos_restantes
          FROM sesiones_invitado s
          JOIN vehiculos v ON v.id_vehiculo = s.id_vehiculo
         WHERE s.estado = 'ACTIVA' AND s.fecha_expiracion > CURRENT_TIMESTAMP
         ORDER BY s.fecha_expiracion ASC
        """
    )
    soportes_activos = db_services.query_all(
        """
        SELECT a.id_autorizacion, a.id_vehiculo, v.nombre AS vehiculo_nombre,
               a.id_propietario, u.nombre AS propietario_nombre,
               a.motivo, a.fecha_expiracion,
               GREATEST(0, TIMESTAMPDIFF(SECOND, CURRENT_TIMESTAMP, a.fecha_expiracion)) AS segundos_restantes
          FROM autorizaciones_soporte a
          JOIN vehiculos v ON v.id_vehiculo = a.id_vehiculo
          JOIN usuarios u ON u.id_usuario = a.id_propietario
         WHERE a.estado = 'ACTIVA' AND a.fecha_expiracion > CURRENT_TIMESTAMP
         ORDER BY a.fecha_expiracion ASC
        """
    )
    ultimos_eventos = db_services.query_all(
        """
        SELECT a.id_auditoria, a.fecha_hora, a.id_actor,
               u.nombre AS nombre_actor,
               a.rol_actor, a.accion, a.recurso_tipo, a.recurso_id,
               v.id_vehiculo AS vehiculo_id, v.nombre AS vehiculo_nombre,
               a.resultado, a.detalle_json
          FROM auditoria a
     LEFT JOIN usuarios u ON u.id_usuario = a.id_actor
     LEFT JOIN vehiculos v
            ON v.id_vehiculo = CASE
                WHEN a.recurso_tipo = 'VEHICULO' AND a.recurso_id REGEXP '^[0-9]+$'
                    THEN CAST(a.recurso_id AS UNSIGNED)
                WHEN JSON_VALID(a.detalle_json)
                 AND JSON_UNQUOTE(JSON_EXTRACT(a.detalle_json, '$.id_vehiculo')) REGEXP '^[0-9]+$'
                    THEN CAST(JSON_UNQUOTE(JSON_EXTRACT(a.detalle_json, '$.id_vehiculo')) AS UNSIGNED)
                ELSE NULL
            END
         ORDER BY a.fecha_hora DESC, a.id_auditoria DESC
         LIMIT 10
        """
    )
    for ev in ultimos_eventos:
        if isinstance(ev.get("detalle_json"), str):
            try:
                ev["detalle_json"] = json.loads(ev["detalle_json"])
            except Exception:
                pass

    por_estado = {row["estado_comercial"]: int(row["cantidad"]) for row in vehiculos_estados}
    dispositivos_conectados = [
        vid for vid, conns in manager.device_connections.items() if conns
    ]

    return {
        "modelos": {
            "total": int(modelos_kpi["total"] or 0) if modelos_kpi else 0,
            "activos": int(modelos_kpi["activos"] or 0) if modelos_kpi else 0,
        },
        "vehiculos_por_estado": {
            "DISPONIBLE": por_estado.get("DISPONIBLE", 0),
            "EXHIBICION": por_estado.get("EXHIBICION", 0),
            "VENDIDO": por_estado.get("VENDIDO", 0),
            "INACTIVO": por_estado.get("INACTIVO", 0),
            "total": sum(por_estado.values()),
        },
        "usuarios_por_rol": [
            {
                "rol": r["rol"],
                "total": int(r["total"] or 0),
                "activos": int(r["activos"] or 0),
            }
            for r in usuarios_kpi
        ],
        "sesiones_invitado_activas": sesiones_activas,
        "autorizaciones_soporte_activas": soportes_activos,
        "dispositivos_conectados_ids": dispositivos_conectados,
        "ultimos_eventos_auditoria": ultimos_eventos,
    }
