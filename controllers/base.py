from abc import ABC, abstractmethod
from collections.abc import Sequence
from enum import Enum
from typing import Optional

from fastapi import APIRouter


class BaseController(ABC):
    """
    Controlador base abstracto de presentación HTTP/WebSocket.
    Encapsula el `APIRouter` de FastAPI y exige la definición explícita de rutas mediante `_register_routes()`.
    """

    def __init__(self, *, prefix: str = "", tags: Optional[Sequence[str | Enum]] = None) -> None:
        resolved_tags: Optional[list[str | Enum]] = list(tags) if tags is not None else None
        self._router = APIRouter(prefix=prefix, tags=resolved_tags)
        self._register_routes()

    @property
    def router(self) -> APIRouter:
        return self._router

    @abstractmethod
    def _register_routes(self) -> None:
        """Registra los endpoints del controlador sobre `self._router`."""
