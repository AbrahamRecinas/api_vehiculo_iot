from typing import Any, Dict, Optional

from repositories.base import BaseRepository


class AuditoriaRepository(BaseRepository):
    """Repositorio concreto para la tabla `auditoria` y métricas del dashboard administrativo."""

    @property
    def tabla_principal(self) -> str:
        return "auditoria"

    def registrar_sp(
        self,
        *,
        id_actor: Optional[int],
        rol: str,
        accion: str,
        recurso_tipo: str,
        recurso_id: Optional[str],
        resultado: str,
        detalle_json: Optional[str],
    ) -> Any:
        return self._call_sp_write(
            "sp_registrar_auditoria",
            (id_actor, rol, accion, recurso_tipo, recurso_id, resultado, detalle_json),
        )

    def listar_eventos(
        self,
        *,
        fecha_desde: Optional[str] = None,
        fecha_hasta: Optional[str] = None,
        id_actor: Optional[int] = None,
        rol_actor: Optional[str] = None,
        accion: Optional[str] = None,
        recurso_tipo: Optional[str] = None,
        resultado: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[int, list[Dict[str, Any]]]:
        where_clauses: list[str] = []
        params: list[Any] = []

        if fecha_desde:
            where_clauses.append("a.fecha_hora >= %s")
            params.append(fecha_desde)
        if fecha_hasta:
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

        count_row = self._query_one(
            f"SELECT COUNT(*) AS total FROM auditoria a {where_sql}",
            tuple(params),
        )
        total = int(count_row["total"]) if count_row else 0

        rows = self._query_all(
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
        return total, rows

    def obtener_metricas_dashboard(self) -> Dict[str, Any]:
        modelos_kpi = self._query_one(
            "SELECT COUNT(*) AS total, SUM(activo = 1) AS activos FROM modelos"
        )
        vehiculos_estados = self._query_all(
            """
            SELECT estado_comercial, COUNT(*) AS cantidad
              FROM vehiculos
             GROUP BY estado_comercial
            """
        )
        usuarios_kpi = self._query_all(
            """
            SELECT rol, COUNT(*) AS total, SUM(activo = 1) AS activos
              FROM usuarios
             GROUP BY rol
            """
        )
        sesiones_activas = self._query_all(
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
        soportes_activos = self._query_all(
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
        ultimos_eventos = self._query_all(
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
        return {
            "modelos_kpi": modelos_kpi,
            "vehiculos_estados": vehiculos_estados,
            "usuarios_kpi": usuarios_kpi,
            "sesiones_activas": sesiones_activas,
            "soportes_activos": soportes_activos,
            "ultimos_eventos": ultimos_eventos,
        }
