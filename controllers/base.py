from abc import ABC, abstractmethod
from typing import Optional

from fastapi import APIRouter


class BaseController(ABC):
    """
    Controlador base abstracto de presentación HTTP/WebSocket.
    Encapsula el `APIRouter` de FastAPI y exige la definición explícita de rutas mediante `_register_routes()`.
    """

    def __init__(self, *, prefix: str = "", tags: Optional[list[str]] = None) -> None:
        self._router = APIRouter(prefix=prefix, tags=tags or [])
        self._register_routes()

    @property
    def router(self) -> APIRouter:
        return self._router

    @abstractmethod
    def _register_routes(self) -> None:
        """Registra los endpoints del controlador sobre `self._router`."""
