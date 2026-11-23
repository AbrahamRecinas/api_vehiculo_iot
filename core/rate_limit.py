"""
Limitador de tasa (Rate Limiting) ligero y thread-safe con ventana deslizante en memoria.
Respeta X-Forwarded-For detrás de Nginx y devuelve HTTP 429 Too Many Requests + Retry-After.
"""

from collections import deque
import math
import threading
import time
from typing import Callable

from fastapi import HTTPException, Request


def get_client_ip(request: Request) -> str:
    """Obtiene la IP real del cliente respetando X-Forwarded-For detrás de Nginx."""
    xff = request.headers.get("x-forwarded-for", "").strip()
    if xff:
        first_ip = xff.split(",")[0].strip()
        if first_ip:
            return first_ip
    real_ip = request.headers.get("x-real-ip", "").strip()
    if real_ip:
        return real_ip
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


class SlidingWindowRateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], deque[float]] = {}

    def check(
        self,
        *,
        scope: str,
        key: str,
        max_requests: int,
        window_seconds: int = 60,
    ) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        bucket_key = (scope, key)

        with self._lock:
            bucket = self._buckets.get(bucket_key)
            if bucket is None:
                bucket = deque()
                self._buckets[bucket_key] = bucket

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= max_requests:
                retry_after = max(1, int(math.ceil(bucket[0] + window_seconds - now)))
                raise HTTPException(
                    status_code=429,
                    detail=(
                        f"Has superado el límite de peticiones permitidas ({max_requests}/{window_seconds}s). "
                        f"Intenta nuevamente en {retry_after} segundos."
                    ),
                    headers={"Retry-After": str(retry_after)},
                )

            bucket.append(now)

            # Limpieza oportunista para evitar crecimiento indefinido en memoria
            if len(self._buckets) > 4096:
                stale = [k for k, q in self._buckets.items() if not q or q[-1] <= cutoff]
                for k in stale:
                    self._buckets.pop(k, None)

    def reset(self) -> None:
        """Limpia los contadores en memoria (útil para pruebas automatizadas)."""
        with self._lock:
            self._buckets.clear()


rate_limiter = SlidingWindowRateLimiter()


def rate_limit_by_ip(scope: str, max_requests: int, window_seconds: int = 60) -> Callable[[Request], None]:
    """Dependencia FastAPI que limita peticiones por IP real y ruta."""

    def _dependency(request: Request) -> None:
        ip = get_client_ip(request)
        rate_limiter.check(
            scope=scope,
            key=ip,
            max_requests=max_requests,
            window_seconds=window_seconds,
        )

    return _dependency
