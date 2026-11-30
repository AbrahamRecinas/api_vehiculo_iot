from typing import Any, Dict, List, Optional

from repositories.base import BaseRepository


class ComandoRepository(BaseRepository):
    """Repositorio concreto para la tabla `comandos` y sus procedimientos almacenados."""

    @property
    def tabla_principal(self) -> str:
        return "comandos"

    def listar_por_vehiculo_sp(self, id_vehiculo: int) -> List[Dict[str, Any]]:
        return self._call_sp_read("sp_obtener_comandos_vehiculo", (id_vehiculo,))

    def obtener_por_id(self, id_comando: int) -> Optional[Dict[str, Any]]:
        return self._query_one("SELECT * FROM comandos WHERE id_comando = %s LIMIT 1", (id_comando,))

    def obtener_resumen_ejecucion(self, id_comando: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            """
            SELECT id_comando, id_vehiculo, nombre, codigo, descripcion, activo,
                   codigo_fisico, duracion_ms, permitido_invitado
              FROM comandos
             WHERE id_comando = %s
             LIMIT 1
            """,
            (id_comando,),
        )

    def obtener_estado_minimo(self, id_comando: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            "SELECT id_comando, nombre, codigo, codigo_fisico, duracion_ms, activo FROM comandos WHERE id_comando = %s LIMIT 1",
            (id_comando,),
        )

    def obtener_comando_base(self, id_vehiculo: int, codigo_fisico: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            """
            SELECT id_comando, nombre, activo
              FROM comandos
             WHERE id_vehiculo = %s
               AND codigo_fisico = %s
               AND duracion_ms IS NULL
             LIMIT 1
            """,
            (id_vehiculo, codigo_fisico),
        )

    def resolver_id_por_codigo_fisico(self, id_vehiculo: int, codigo_fisico: int) -> Optional[int]:
        row = self._query_one(
            """
            SELECT id_comando
              FROM comandos
             WHERE id_vehiculo = %s
               AND codigo_fisico = %s
             ORDER BY (duracion_ms IS NULL) DESC, activo DESC, id_comando ASC
             LIMIT 1
            """,
            (id_vehiculo, codigo_fisico),
        )
        return int(row["id_comando"]) if row else None

    def siguiente_codigo_logico(self, id_vehiculo: int) -> int:
        row = self._query_one(
            "SELECT COALESCE(MAX(codigo), 99) AS max_cod FROM comandos WHERE id_vehiculo = %s",
            (id_vehiculo,),
        )
        max_cod = int(row["max_cod"]) if row and row.get("max_cod") is not None else 99
        return max(100, max_cod + 1)

    def obtener_comando_detener(self, id_vehiculo: int) -> Optional[Dict[str, Any]]:
        row = self._query_one(
            """
            SELECT id_comando, id_vehiculo, nombre, codigo, codigo_fisico, duracion_ms, activo
              FROM comandos
             WHERE id_vehiculo = %s
               AND codigo_fisico = 12
               AND activo = 1
             ORDER BY (duracion_ms IS NULL) DESC, id_comando ASC
             LIMIT 1
            """,
            (id_vehiculo,),
        )
        if row:
            return row
        return self._query_one(
            """
            SELECT id_comando, id_vehiculo, nombre, codigo, codigo_fisico, duracion_ms, activo
              FROM comandos
             WHERE id_vehiculo = %s
               AND codigo = 12
             ORDER BY id_comando ASC
             LIMIT 1
            """,
            (id_vehiculo,),
        )

    def crear_v2_sp(
        self,
        *,
        id_vehiculo: int,
        nombre: str,
        codigo_logico: int,
        descripcion: Optional[str],
        codigo_fisico: int,
        duracion_ms: Optional[int],
        permitido_invitado: int,
    ) -> int:
        nuevo_id = self._call_sp_write(
            "sp_crear_comando_v2",
            (
                id_vehiculo,
                nombre,
                codigo_logico,
                descripcion,
                codigo_fisico,
                duracion_ms,
                permitido_invitado,
            ),
        )
        return int(nuevo_id)

    def actualizar_v2_sp(
        self,
        *,
        id_comando: int,
        nombre: str,
        codigo_logico: int,
        descripcion: Optional[str],
        activo: bool,
        codigo_fisico: int,
        duracion_ms: Optional[int],
        permitido_invitado: int,
    ) -> Any:
        return self._call_sp_write(
            "sp_actualizar_comando_v2",
            (
                id_comando,
                nombre,
                codigo_logico,
                descripcion,
                1 if activo else 0,
                codigo_fisico,
                duracion_ms,
                permitido_invitado,
            ),
        )

    def eliminar_sp(self, id_comando: int) -> Any:
        return self._call_sp_write("sp_eliminar_comando", (id_comando,))
