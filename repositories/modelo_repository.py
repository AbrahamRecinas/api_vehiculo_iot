from typing import Any, Dict, List, Optional

from repositories.base import BaseRepository


class ModeloRepository(BaseRepository):
    """Repositorio concreto para `modelos` y `modelo_capacidades`."""

    @property
    def tabla_principal(self) -> str:
        return "modelos"

    def listar(self, *, solo_activos: bool = False) -> List[Dict[str, Any]]:
        if solo_activos:
            return self._query_all("SELECT * FROM modelos WHERE activo = 1 ORDER BY id_modelo ASC")
        return self._query_all("SELECT * FROM modelos ORDER BY id_modelo ASC")

    def listar_publicos(self) -> List[Dict[str, Any]]:
        return self._query_all(
            """
            SELECT id_modelo, codigo_modelo, nombre_comercial, descripcion, url_imagen, capacidades_json
              FROM modelos
             WHERE activo = 1
             ORDER BY id_modelo ASC
            """
        )

    def obtener_por_id(self, id_modelo: int) -> Optional[Dict[str, Any]]:
        return self._query_one("SELECT * FROM modelos WHERE id_modelo = %s LIMIT 1", (id_modelo,))

    def obtener_resumen_activo(self, id_modelo: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            "SELECT id_modelo, nombre_comercial, activo FROM modelos WHERE id_modelo = %s LIMIT 1",
            (id_modelo,),
        )

    def crear(
        self,
        *,
        codigo_modelo: str,
        nombre_comercial: str,
        descripcion: Optional[str],
        url_imagen: Optional[str],
        capacidades_json_str: Optional[str],
        activo: bool,
    ) -> int:
        nuevo_id, _ = self._execute_write(
            """
            INSERT INTO modelos (codigo_modelo, nombre_comercial, descripcion, url_imagen, capacidades_json, activo)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                codigo_modelo,
                nombre_comercial,
                descripcion,
                url_imagen,
                capacidades_json_str,
                1 if activo else 0,
            ),
        )
        return int(nuevo_id)

    def actualizar(
        self,
        *,
        id_modelo: int,
        codigo_modelo: str,
        nombre_comercial: str,
        descripcion: Optional[str],
        url_imagen: Optional[str],
        capacidades_json_str: Optional[str],
        activo: bool,
    ) -> int:
        _, affected = self._execute_write(
            """
            UPDATE modelos
               SET codigo_modelo = %s,
                   nombre_comercial = %s,
                   descripcion = %s,
                   url_imagen = %s,
                   capacidades_json = %s,
                   activo = %s
             WHERE id_modelo = %s
            """,
            (
                codigo_modelo,
                nombre_comercial,
                descripcion,
                url_imagen,
                capacidades_json_str,
                1 if activo else 0,
                id_modelo,
            ),
        )
        return affected

    def tiene_referencias(self, id_modelo: int) -> bool:
        ref_veh = self._query_one("SELECT 1 FROM vehiculos WHERE id_modelo = %s LIMIT 1", (id_modelo,))
        if ref_veh:
            return True
        ref_demo = self._query_one("SELECT 1 FROM demos WHERE id_modelo = %s LIMIT 1", (id_modelo,))
        return ref_demo is not None

    def desactivar(self, id_modelo: int) -> None:
        self._execute_write("UPDATE modelos SET activo = 0 WHERE id_modelo = %s", (id_modelo,))

    def eliminar_fisico(self, id_modelo: int) -> None:
        self._execute_write("DELETE FROM modelos WHERE id_modelo = %s", (id_modelo,))

    def listar_capacidades(self, id_modelo: int, *, solo_activas: bool = False) -> List[Dict[str, Any]]:
        if solo_activas:
            return self._query_all(
                "SELECT * FROM modelo_capacidades WHERE id_modelo = %s AND activo = 1 ORDER BY codigo_fisico ASC",
                (id_modelo,),
            )
        return self._query_all(
            "SELECT * FROM modelo_capacidades WHERE id_modelo = %s ORDER BY codigo_fisico ASC",
            (id_modelo,),
        )

    def listar_capacidades_publicas(self, id_modelo: int) -> List[Dict[str, Any]]:
        return self._query_all(
            """
            SELECT codigo_fisico, nombre_base, descripcion, permite_temporizado, permitido_invitado_default
              FROM modelo_capacidades
             WHERE id_modelo = %s AND activo = 1
             ORDER BY codigo_fisico ASC
            """,
            (id_modelo,),
        )

    def obtener_capacidades_estado(self, id_modelo: int) -> List[Dict[str, Any]]:
        return self._query_all(
            """
            SELECT id_capacidad, codigo_fisico, nombre_base, permite_temporizado, activo
              FROM modelo_capacidades
             WHERE id_modelo = %s
            """,
            (id_modelo,),
        )

    def obtener_capacidad_por_id(self, id_capacidad: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            "SELECT id_capacidad, id_modelo, codigo_fisico FROM modelo_capacidades WHERE id_capacidad = %s LIMIT 1",
            (id_capacidad,),
        )

    def crear_capacidad(
        self,
        *,
        id_modelo: int,
        codigo_fisico: int,
        nombre_base: str,
        descripcion: Optional[str],
        permite_temporizado: bool,
        permitido_invitado_default: bool,
        activo: bool,
    ) -> int:
        nuevo_id, _ = self._execute_write(
            """
            INSERT INTO modelo_capacidades
                (id_modelo, codigo_fisico, nombre_base, descripcion, permite_temporizado, permitido_invitado_default, activo)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                id_modelo,
                codigo_fisico,
                nombre_base,
                descripcion,
                1 if permite_temporizado else 0,
                1 if permitido_invitado_default else 0,
                1 if activo else 0,
            ),
        )
        return int(nuevo_id)

    def actualizar_capacidad(
        self,
        *,
        id_capacidad: int,
        codigo_fisico: int,
        nombre_base: str,
        descripcion: Optional[str],
        permite_temporizado: bool,
        permitido_invitado_default: bool,
        activo: bool,
    ) -> int:
        _, affected = self._execute_write(
            """
            UPDATE modelo_capacidades
               SET codigo_fisico = %s,
                   nombre_base = %s,
                   descripcion = %s,
                   permite_temporizado = %s,
                   permitido_invitado_default = %s,
                   activo = %s
             WHERE id_capacidad = %s
            """,
            (
                codigo_fisico,
                nombre_base,
                descripcion,
                1 if permite_temporizado else 0,
                1 if permitido_invitado_default else 0,
                1 if activo else 0,
                id_capacidad,
            ),
        )
        return affected

    def eliminar_capacidad(self, id_capacidad: int) -> None:
        self._execute_write("DELETE FROM modelo_capacidades WHERE id_capacidad = %s", (id_capacidad,))
