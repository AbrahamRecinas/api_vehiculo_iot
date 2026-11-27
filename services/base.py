from abc import ABC, abstractmethod
from typing import Any, Optional


class BaseService(ABC):
    """
    Contrato base abstracto para los servicios de dominio.
    Estandariza la inyección de dependencias protegidas (`_auditoria`) y la identidad del servicio.
    """

    def __init__(self, auditoria_service: Optional[Any] = None) -> None:
        self._auditoria = auditoria_service

    @property
    @abstractmethod
    def nombre_servicio(self) -> str:
        """Nombre lógico del servicio de dominio."""
