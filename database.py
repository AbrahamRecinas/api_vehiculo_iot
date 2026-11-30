import threading
import time
from typing import Any, Optional

import mysql.connector
from mysql.connector import pooling
from mysql.connector.errors import PoolError

from core.config import settings


class MySQLPoolManager:
    """Encapsula de forma thread-safe el pool de conexiones contra Amazon RDS MySQL."""

    def __init__(self, *, pool_name: str = "iot_rds_pool", pool_size: int = 12) -> None:
        self._pool_name = pool_name
        self._pool_size = pool_size
        self._pool_lock = threading.Lock()
        self._pool: Optional[pooling.MySQLConnectionPool] = None

    def _get_or_create_pool(self) -> pooling.MySQLConnectionPool:
        if self._pool is None:
            with self._pool_lock:
                if self._pool is None:
                    self._pool = pooling.MySQLConnectionPool(
                        pool_name=self._pool_name,
                        pool_size=self._pool_size,
                        pool_reset_session=False,
                        autocommit=True,
                        host=settings.DB_HOST,
                        port=settings.DB_PORT,
                        user=settings.DB_USER,
                        password=settings.DB_PASSWORD,
                        database=settings.DB_NAME,
                        connection_timeout=10,
                    )
        return self._pool

    def get_connection(self):
        """Obtiene una conexión reutilizable del pool contra Amazon RDS, con reconexión segura."""
        try:
            pool = self._get_or_create_pool()
            conn = pool.get_connection()
            if not conn.is_connected():
                conn.reconnect(attempts=2, delay=0)
            return conn
        except PoolError:
            # Si el pool está momentáneamente saturado, abrir conexión directa
            return mysql.connector.connect(
                host=settings.DB_HOST,
                port=settings.DB_PORT,
                user=settings.DB_USER,
                password=settings.DB_PASSWORD,
                database=settings.DB_NAME,
                autocommit=True,
                connection_timeout=10,
            )

    def ping(self) -> dict[str, Any]:
        """Verifica conectividad real contra Amazon RDS mediante SELECT 1."""
        start = time.perf_counter()
        conn = None
        cursor = None
        try:
            conn = self.get_connection()
            cursor = conn.cursor()
            cursor.execute("SELECT 1")
            cursor.fetchone()
            latency_ms = round((time.perf_counter() - start) * 1000)
            return {
                "status": "online",
                "latency_ms": latency_ms,
            }
        except Exception as exc:
            latency_ms = round((time.perf_counter() - start) * 1000)
            return {
                "status": "offline",
                "latency_ms": latency_ms,
                "detail": type(exc).__name__,
            }
        finally:
            if cursor is not None:
                try:
                    cursor.close()
                except Exception:
                    pass
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass


_pool_manager = MySQLPoolManager()


def get_db_connection():
    return _pool_manager.get_connection()


def ping_rds() -> dict[str, Any]:
    return _pool_manager.ping()
