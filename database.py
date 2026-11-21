import time
from typing import Any
import mysql.connector

from core.config import settings


def get_db_connection():
    return mysql.connector.connect(
        host=settings.DB_HOST,
        port=settings.DB_PORT,
        user=settings.DB_USER,
        password=settings.DB_PASSWORD,
        database=settings.DB_NAME,
        connection_timeout=8,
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
