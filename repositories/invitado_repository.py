from typing import Any, Dict, List, Optional

from repositories.base import BaseRepository


class InvitadoRepository(BaseRepository):
    """Repositorio concreto para `sesiones_invitado` y consultas de exhibición pública."""

    @property
    def tabla_principal(self) -> str:
        return "sesiones_invitado"

    def expirar_vencidas(self) -> None:
        self._execute_write(
            """
            UPDATE sesiones_invitado
               SET estado = 'EXPIRADA', fecha_cierre = fecha_expiracion
             WHERE estado = 'ACTIVA' AND fecha_expiracion <= CURRENT_TIMESTAMP
            """
        )

    def listar_exhibicion_publica(self) -> List[Dict[str, Any]]:
        return self._query_all(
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

    def obtener_sesion_activa(self, id_sesion: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            """
            SELECT id_sesion, id_vehiculo, identificador_invitado, id_usuario_invitado,
                   fecha_inicio, fecha_expiracion, duracion_limite_seg, estado,
                   GREATEST(0, TIMESTAMPDIFF(SECOND, CURRENT_TIMESTAMP, fecha_expiracion)) AS segundos_restantes
              FROM sesiones_invitado
             WHERE id_sesion = %s
               AND estado = 'ACTIVA'
               AND fecha_expiracion > CURRENT_TIMESTAMP
             LIMIT 1
            """,
            (id_sesion,),
        )

    def obtener_sesion_detalle(self, id_sesion: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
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

    def obtener_sesion_para_validacion(self, id_sesion: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            """
            SELECT id_sesion, id_vehiculo, estado, fecha_expiracion,
                   TIMESTAMPDIFF(SECOND, CURRENT_TIMESTAMP, fecha_expiracion) AS segundos_restantes
              FROM sesiones_invitado
             WHERE id_sesion = %s
             LIMIT 1
            """,
            (int(id_sesion),),
        )

    def obtener_sesion_basica(self, id_sesion: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            "SELECT id_sesion, id_vehiculo, estado FROM sesiones_invitado WHERE id_sesion = %s LIMIT 1",
            (id_sesion,),
        )

    def obtener_sesion_activa_por_vehiculo(self, id_vehiculo: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            """
            SELECT id_sesion, id_vehiculo
              FROM sesiones_invitado
             WHERE vehiculo_activo_lock = %s AND estado = 'ACTIVA'
             LIMIT 1
            """,
            (id_vehiculo,),
        )

    def obtener_meta_sesion_vehiculo(self, id_sesion: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            """
            SELECT s.id_usuario_invitado, s.identificador_invitado, v.nombre AS vehiculo_nombre
              FROM sesiones_invitado s
              JOIN vehiculos v ON v.id_vehiculo = s.id_vehiculo
             WHERE s.id_sesion = %s
             LIMIT 1
            """,
            (int(id_sesion),),
        )

    def obtener_sesiones_vencidas(self) -> List[Dict[str, Any]]:
        return self._query_all(
            """
            SELECT id_sesion, id_vehiculo, id_usuario_invitado
              FROM sesiones_invitado
             WHERE estado = 'ACTIVA'
               AND fecha_expiracion <= CURRENT_TIMESTAMP
            """
        )

    def iniciar_sesion_sp(
        self,
        *,
        id_vehiculo: int,
        identificador: str,
        id_usuario_invitado: int,
        duracion_limite_seg: int,
    ) -> int:
        id_sesion = self._call_sp_write(
            "sp_iniciar_sesion_invitado",
            (id_vehiculo, identificador, id_usuario_invitado, duracion_limite_seg),
        )
        return int(id_sesion)

    def cerrar_sesion_sp(self, id_sesion: int, estado_final: str) -> Optional[Dict[str, Any]]:
        return self._call_sp_write_row(
            "sp_cerrar_sesion_invitado",
            (int(id_sesion), estado_final),
        )
