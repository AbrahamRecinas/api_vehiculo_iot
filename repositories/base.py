from abc import ABC, abstractmethod
from contextlib import contextmanager
from typing import Any, Callable, Dict, Iterator, List, Optional

from fastapi import HTTPException
import mysql.connector

from database import get_db_connection


class BaseRepository(ABC):
    """
    Clase base abstracta de persistencia para Amazon RDS MySQL.
    Encapsula la obtención de conexiones, manejo transaccional, ejecución de SPs
    y traducción homogénea de errores de integridad SQL.
    """

    def __init__(self, connection_factory: Callable[[], Any] = get_db_connection) -> None:
        self._connection_factory = connection_factory

    @property
    @abstractmethod
    def tabla_principal(self) -> str:
        """Nombre de la tabla principal gestionada por el repositorio concreto."""

    def _get_connection(self):
        return self._connection_factory()

    @contextmanager
    def _transaction(self, *, dictionary: bool = True) -> Iterator[tuple[Any, Any]]:
        conn = self._get_connection()
        cursor = conn.cursor(dictionary=dictionary)
        try:
            conn.start_transaction()
            yield conn, cursor
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            cursor.close()
            conn.close()

    def _query_all(self, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
        conn = self._get_connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(sql, params)
            return cursor.fetchall()
        finally:
            cursor.close()
            conn.close()

    def _query_one(self, sql: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
        conn = self._get_connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(sql, params)
            return cursor.fetchone()
        finally:
            cursor.close()
            conn.close()

    def _execute_write(self, sql: str, params: tuple = ()) -> tuple[int, int]:
        """Ejecuta INSERT/UPDATE/DELETE parametrizado. Retorna (lastrowid, rowcount)."""
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(sql, params)
            last_id = cursor.lastrowid
            affected = cursor.rowcount
            conn.commit()
            return last_id, affected
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
            conn.close()

    def _call_sp_read(self, sp_name: str, params: tuple = ()) -> List[Dict[str, Any]]:
        conn = self._get_connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.callproc(sp_name, params)
            resultados: List[Dict[str, Any]] = []
            for result in cursor.stored_results():
                resultados.extend(result.fetchall())
            return resultados
        finally:
            cursor.close()
            conn.close()

    def _call_sp_write(self, sp_name: str, params: tuple = ()) -> Any:
        conn = self._get_connection()
        cursor = conn.cursor()
        try:
            cursor.callproc(sp_name, params)
            inserted_id = None
            for result in cursor.stored_results():
                rows = result.fetchall()
                if rows:
                    primera_fila = list(rows[0])
                    inserted_id = primera_fila[0]
            conn.commit()
            return inserted_id
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
            conn.close()

    def _call_sp_write_row(self, sp_name: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
        conn = self._get_connection()
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.callproc(sp_name, params)
            primera_fila: Optional[Dict[str, Any]] = None
            for result in cursor.stored_results():
                rows = result.fetchall()
                if rows and primera_fila is None:
                    primera_fila = rows[0]
            conn.commit()
            return primera_fila
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
            conn.close()

    @staticmethod
    def translate_mysql_error(exc: Exception, *, sqlstate_45000_status: int = 400) -> HTTPException:
        if isinstance(exc, HTTPException):
            return exc

        if isinstance(exc, mysql.connector.Error):
            errno = getattr(exc, "errno", None)
            sqlstate = getattr(exc, "sqlstate", None)
            raw_msg = getattr(exc, "msg", None) or str(exc)

            if errno == 1062:
                lower = raw_msg.lower()
                if "uq_sesion_activa_por_vehiculo" in lower:
                    return HTTPException(
                        status_code=409,
                        detail="La unidad ya tiene una sesión de invitado activa en este momento.",
                    )
                if "uq_demo_orden" in lower:
                    return HTTPException(
                        status_code=409,
                        detail="Ya existe un paso con ese orden en la demo.",
                    )
                if "uq_usuario_correo" in lower:
                    return HTTPException(
                        status_code=409,
                        detail="El correo electrónico ya está registrado.",
                    )
                if "uq_vehiculo_numero_serie" in lower:
                    return HTTPException(
                        status_code=409,
                        detail="El número de serie del vehículo ya está registrado.",
                    )
                if "uq_modelo_codigo" in lower or "uq_modelo_nombre" in lower:
                    return HTTPException(
                        status_code=409,
                        detail="El código o nombre comercial del modelo ya existe.",
                    )
                if "uq_comando_codigo" in lower or "uq_comando_nombre" in lower:
                    return HTTPException(
                        status_code=409,
                        detail="Ya existe un comando con ese código o nombre en esta unidad.",
                    )
                if "uq_modelo_codigo_fisico" in lower:
                    return HTTPException(
                        status_code=409,
                        detail="Ya existe una capacidad registrada con ese código físico en el modelo.",
                    )
                return HTTPException(status_code=409, detail="Conflicto de unicidad en la base de datos.")

            if sqlstate == "45000" or errno == 1644:
                return HTTPException(status_code=sqlstate_45000_status, detail=raw_msg)

            if errno == 1451:
                lower = raw_msg.lower()
                if "fk_mov_comando" in lower or "demo_movimientos" in lower:
                    return HTTPException(
                        status_code=409,
                        detail="No se puede eliminar este comando porque está siendo utilizado en los pasos de una demo.",
                    )
                return HTTPException(
                    status_code=409,
                    detail="No es posible eliminar el recurso porque tiene registros asociados.",
                )

            if errno == 1452:
                return HTTPException(
                    status_code=400,
                    detail="Referencia inválida: el recurso relacionado no existe.",
                )

            if errno == 3819:
                return HTTPException(
                    status_code=422,
                    detail="Los datos no cumplen las restricciones de validación de la base de datos.",
                )

        return HTTPException(status_code=500, detail="Error interno al operar con la base de datos.")
