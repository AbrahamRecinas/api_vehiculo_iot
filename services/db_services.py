from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from repositories.base import BaseRepository
from repositories.comando_repository import ComandoRepository
from repositories.demo_repository import DemoRepository
from repositories.vehiculo_repository import VehiculoRepository


class DatabaseGateway(BaseRepository):
    """
    Fachada retrocompatible sobre BaseRepository y repositorios concretos
    para conservar cualquier importación externa previa de `services.db_services`.
    """

    def __init__(self) -> None:
        super().__init__()
        self._vehiculos = VehiculoRepository()
        self._comandos = ComandoRepository()
        self._demos = DemoRepository()

    @property
    def tabla_principal(self) -> str:
        return "vehiculos"

    def query_all(self, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
        return self._query_all(sql, params)

    def query_one(self, sql: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
        return self._query_one(sql, params)

    def execute_write(self, sql: str, params: tuple = ()) -> tuple[int, int]:
        return self._execute_write(sql, params)

    def ejecutar_sp_lectura(self, sp_name: str, params: tuple = ()) -> List[Dict[str, Any]]:
        return self._call_sp_read(sp_name, params)

    def ejecutar_sp_escritura(self, sp_name: str, params: tuple = ()) -> Any:
        return self._call_sp_write(sp_name, params)

    def ejecutar_sp_escritura_fila(self, sp_name: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
        return self._call_sp_write_row(sp_name, params)


_gateway = DatabaseGateway()


def translate_mysql_error(exc: Exception, *, sqlstate_45000_status: int = 400) -> HTTPException:
    return BaseRepository.translate_mysql_error(exc, sqlstate_45000_status=sqlstate_45000_status)


def query_all(sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
    return _gateway.query_all(sql, params)


def query_one(sql: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
    return _gateway.query_one(sql, params)


def execute_write(sql: str, params: tuple = ()) -> tuple[int, int]:
    return _gateway.execute_write(sql, params)


def ejecutar_sp_lectura(sp_name: str, params: tuple = ()) -> List[Dict[str, Any]]:
    return _gateway.ejecutar_sp_lectura(sp_name, params)


def ejecutar_sp_escritura(sp_name: str, params: tuple = ()) -> Any:
    return _gateway.ejecutar_sp_escritura(sp_name, params)


def ejecutar_sp_escritura_fila(sp_name: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
    return _gateway.ejecutar_sp_escritura_fila(sp_name, params)


def obtener_historial_limitado(id_vehiculo: int) -> List[Dict[str, Any]]:
    return _gateway._vehiculos.obtener_historial_limitado(id_vehiculo)


def procesar_movimiento_individual(
    id_vehiculo: int,
    id_comando: int,
    *,
    conectado: bool = False,
    origen: str = "API_POST",
) -> int:
    return _gateway._vehiculos.procesar_movimiento_individual(
        id_vehiculo,
        id_comando,
        conectado=conectado,
        origen=origen,
    )


def obtener_movimientos_demo(id_demo: int) -> List[Dict[str, Any]]:
    return _gateway._demos.obtener_movimientos_sp(id_demo)


def actualizar_estado_simple(
    id_vehiculo: int,
    id_comando: int,
    *,
    conectado: bool = False,
) -> None:
    _gateway._vehiculos.actualizar_estado_simple(id_vehiculo, id_comando, conectado=conectado)


def actualizar_conectado_dispositivo(id_vehiculo: int, conectado: bool) -> None:
    _gateway._vehiculos.actualizar_conectado_dispositivo(id_vehiculo, conectado)


def obtener_comando_detener(id_vehiculo: int) -> Optional[Dict[str, Any]]:
    return _gateway._comandos.obtener_comando_detener(id_vehiculo)


def reordenar_movimientos_demo(id_demo: int, orden_ids: List[int]) -> List[Dict[str, Any]]:
    return _gateway._demos.reordenar_movimientos(id_demo, orden_ids)
