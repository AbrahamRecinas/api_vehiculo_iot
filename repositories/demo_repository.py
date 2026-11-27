from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from repositories.base import BaseRepository


class DemoRepository(BaseRepository):
    """Repositorio concreto para `demos` y `demo_movimientos`."""

    @property
    def tabla_principal(self) -> str:
        return "demos"

    def listar_por_vehiculo_sp(self, id_vehiculo: int) -> List[Dict[str, Any]]:
        return self._call_sp_read("sp_obtener_demos", (id_vehiculo,))

    def listar_para_invitado(self, id_vehiculo: int, detener_codigo_fisico: int) -> List[Dict[str, Any]]:
        return self._query_all(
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
            (id_vehiculo, detener_codigo_fisico),
        )

    def obtener_por_id(self, id_demo: int) -> Optional[Dict[str, Any]]:
        return self._query_one("SELECT * FROM demos WHERE id_demo = %s LIMIT 1", (id_demo,))

    def obtener_estado_activo(self, id_demo: int) -> Optional[bool]:
        row = self._query_one("SELECT activo FROM demos WHERE id_demo = %s LIMIT 1", (id_demo,))
        if not row:
            return None
        return bool(row["activo"])

    def crear_fabrica_sp(
        self,
        *,
        id_vehiculo: int,
        nombre: str,
        descripcion: Optional[str],
        id_modelo: Optional[int],
    ) -> int:
        nuevo_id = self._call_sp_write("sp_crear_demo", (id_vehiculo, nombre, descripcion))
        if id_modelo is not None:
            self._execute_write(
                "UPDATE demos SET id_modelo = %s WHERE id_demo = %s",
                (id_modelo, int(nuevo_id)),
            )
        return int(nuevo_id)

    def crear_privada(
        self,
        *,
        id_vehiculo: int,
        nombre: str,
        descripcion: Optional[str],
        id_propietario: int,
        id_modelo: Optional[int],
    ) -> int:
        nuevo_id, _ = self._execute_write(
            """
            INSERT INTO demos (id_vehiculo, nombre, descripcion, activo, tipo, id_propietario, id_modelo)
            VALUES (%s, %s, %s, 1, 'PRIVADA', %s, %s)
            """,
            (id_vehiculo, nombre, descripcion, id_propietario, id_modelo),
        )
        return int(nuevo_id)

    def actualizar_sp(
        self,
        *,
        id_demo: int,
        nombre: str,
        descripcion: Optional[str],
        activo: bool,
    ) -> Any:
        return self._call_sp_write(
            "sp_actualizar_demo",
            (id_demo, nombre, descripcion, 1 if activo else 0),
        )

    def eliminar_sp(self, id_demo: int) -> Any:
        return self._call_sp_write("sp_eliminar_demo", (id_demo,))

    def obtener_movimientos_sp(self, id_demo: int) -> List[Dict[str, Any]]:
        return self._call_sp_read("sp_obtener_movimientos_demo", (id_demo,))

    def obtener_pasos_con_comandos(self, id_demo: int) -> List[Dict[str, Any]]:
        return self._query_all(
            """
            SELECT dm.id_demo_movimiento, dm.orden,
                   c.id_comando, c.nombre, c.codigo, c.codigo_fisico, c.duracion_ms, c.activo
              FROM demo_movimientos dm
              JOIN comandos c ON c.id_comando = dm.id_comando
             WHERE dm.id_demo = %s
             ORDER BY dm.orden ASC
            """,
            (id_demo,),
        )

    def tiene_paso_restringido_invitado(self, id_demo: int, detener_codigo_fisico: int) -> bool:
        row = self._query_one(
            """
            SELECT dm.id_demo_movimiento
              FROM demo_movimientos dm
              JOIN comandos c ON c.id_comando = dm.id_comando
             WHERE dm.id_demo = %s
               AND (c.activo = 0 OR (c.permitido_invitado = 0 AND c.codigo_fisico <> %s))
             LIMIT 1
            """,
            (id_demo, detener_codigo_fisico),
        )
        return row is not None

    def obtener_movimiento_por_id(self, id_demo_movimiento: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            "SELECT * FROM demo_movimientos WHERE id_demo_movimiento = %s LIMIT 1",
            (id_demo_movimiento,),
        )

    def existe_paso(self, id_demo_movimiento: int) -> bool:
        row = self._query_one(
            "SELECT id_demo_movimiento FROM demo_movimientos WHERE id_demo_movimiento = %s LIMIT 1",
            (id_demo_movimiento,),
        )
        return row is not None

    def agregar_movimiento_sp(
        self,
        *,
        id_demo: int,
        id_comando: int,
        orden: int,
        duracion_ms: int,
        pausa_ms: int,
    ) -> Any:
        return self._call_sp_write(
            "sp_agregar_movimiento_demo",
            (id_demo, id_comando, orden, duracion_ms, pausa_ms),
        )

    def actualizar_movimiento_sp(
        self,
        *,
        id_demo_movimiento: int,
        id_comando: int,
        orden: int,
        duracion_ms: int,
        pausa_ms: int,
    ) -> Any:
        return self._call_sp_write(
            "sp_actualizar_movimiento_demo",
            (id_demo_movimiento, id_comando, orden, duracion_ms, pausa_ms),
        )

    def eliminar_movimiento_sp(self, id_demo_movimiento: int) -> Any:
        return self._call_sp_write("sp_eliminar_movimiento_demo", (id_demo_movimiento,))

    def reordenar_movimientos(self, id_demo: int, orden_ids: List[int]) -> List[Dict[str, Any]]:
        """
        Reordena atómicamente los pasos de una demo evitando colisiones en `uq_demo_orden`
        y respetando `CHECK (orden > 0)` mediante desplazamiento positivo temporal (+10000).
        """
        with self._transaction(dictionary=True) as (_conn, cursor):
            cursor.execute(
                "SELECT id_demo_movimiento FROM demo_movimientos WHERE id_demo = %s FOR UPDATE",
                (id_demo,),
            )
            existentes = [int(r["id_demo_movimiento"]) for r in cursor.fetchall()]
            if not existentes:
                raise HTTPException(status_code=404, detail="La demo no tiene movimientos registrados.")

            if set(orden_ids) != set(existentes) or len(orden_ids) != len(existentes):
                raise HTTPException(
                    status_code=400,
                    detail="La lista orden_ids debe incluir exactamente todos los pasos actuales de la demo.",
                )

            cursor.execute(
                "UPDATE demo_movimientos SET orden = orden + 10000 WHERE id_demo = %s",
                (id_demo,),
            )
            for nuevo_orden, id_mov in enumerate(orden_ids, start=1):
                cursor.execute(
                    "UPDATE demo_movimientos SET orden = %s WHERE id_demo_movimiento = %s AND id_demo = %s",
                    (nuevo_orden, id_mov, id_demo),
                )
        return self.obtener_movimientos_sp(id_demo)
