from typing import Any, Dict, List, Optional

from repositories.base import BaseRepository


class SoporteRepository(BaseRepository):
    """Repositorio concreto para la tabla `autorizaciones_soporte`."""

    @property
    def tabla_principal(self) -> str:
        return "autorizaciones_soporte"

    def expirar_vencidas(self, id_vehiculo: int) -> None:
        self._execute_write(
            """
            UPDATE autorizaciones_soporte
               SET estado = 'EXPIRADA'
             WHERE id_vehiculo = %s
               AND estado = 'ACTIVA'
               AND fecha_expiracion <= CURRENT_TIMESTAMP
            """,
            (id_vehiculo,),
        )

    def listar_por_vehiculo(self, id_vehiculo: int) -> List[Dict[str, Any]]:
        return self._query_all(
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

    def tiene_soporte_activo(self, id_vehiculo: int, id_admin: int) -> bool:
        row = self._query_one(
            """
            SELECT id_autorizacion
              FROM autorizaciones_soporte
             WHERE id_vehiculo = %s
               AND estado = 'ACTIVA'
               AND fecha_expiracion > CURRENT_TIMESTAMP
               AND (id_admin_autorizado IS NULL OR id_admin_autorizado = %s)
             LIMIT 1
            """,
            (id_vehiculo, id_admin),
        )
        return row is not None

    def tiene_soporte_activo_vehiculo(self, id_vehiculo: int) -> bool:
        row = self._query_one(
            """
            SELECT 1 FROM autorizaciones_soporte
             WHERE id_vehiculo = %s AND estado = 'ACTIVA' AND fecha_expiracion > CURRENT_TIMESTAMP
             LIMIT 1
            """,
            (id_vehiculo,),
        )
        return row is not None

    def obtener_por_id(self, id_autorizacion: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            "SELECT * FROM autorizaciones_soporte WHERE id_autorizacion = %s LIMIT 1",
            (id_autorizacion,),
        )

    def obtener_con_dueno(self, id_autorizacion: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            """
            SELECT a.id_autorizacion, a.id_vehiculo, a.id_propietario, a.estado, v.id_propietario AS dueno_actual
              FROM autorizaciones_soporte a
              JOIN vehiculos v ON v.id_vehiculo = a.id_vehiculo
             WHERE a.id_autorizacion = %s
             LIMIT 1
            """,
            (id_autorizacion,),
        )

    def otorgar_sp(
        self,
        *,
        id_vehiculo: int,
        id_propietario: int,
        id_admin_autorizado: Optional[int],
        motivo: str,
        duracion_minutos: int,
    ) -> int:
        nuevo_id = self._call_sp_write(
            "sp_otorgar_autorizacion_soporte",
            (id_vehiculo, id_propietario, id_admin_autorizado, motivo, duracion_minutos),
        )
        return int(nuevo_id)

    def revocar_sp(self, id_autorizacion: int, id_propietario: int) -> Optional[Dict[str, Any]]:
        return self._call_sp_write_row(
            "sp_revocar_autorizacion_soporte",
            (id_autorizacion, id_propietario),
        )
