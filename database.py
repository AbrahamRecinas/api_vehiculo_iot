import threading
import time
from typing import Any
import mysql.connector
from mysql.connector import pooling

from core.config import settings

_pool_lock = threading.Lock()
_connection_pool: pooling.MySQLConnectionPool | None = None


def _get_or_create_pool() -> pooling.MySQLConnectionPool:
    global _connection_pool
    if _connection_pool is None:
        with _pool_lock:
            if _connection_pool is None:
                _connection_pool = pooling.MySQLConnectionPool(
                    pool_name="iot_rds_pool",
                    pool_size=12,
                    pool_reset_session=False,
                    autocommit=True,
                    host=settings.DB_HOST,
                    port=settings.DB_PORT,
                    user=settings.DB_USER,
                    password=settings.DB_PASSWORD,
                    database=settings.DB_NAME,
                    connection_timeout=10,
                )
    return _connection_pool


def get_db_connection():
    """Obtiene una conexión reutilizable del pool contra Amazon RDS, con reconexión segura."""
    try:
        pool = _get_or_create_pool()
        conn = pool.get_connection()
        if not conn.is_connected():
            conn.reconnect(attempts=2, delay=0)
        return conn
    except pooling.PoolError:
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


def ping_rds() -> dict[str, Any]:
    """Verifica conectividad real contra Amazon RDS mediante SELECT 1."""
    start = time.perf_counter()
    conn = None
    cursor = None
    try:
        conn = get_db_connection()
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
