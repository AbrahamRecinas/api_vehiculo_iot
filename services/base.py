from abc import ABC, abstractmethod
from typing import Any, Optional, Protocol


class AuditoriaProtocol(Protocol):
    """Contrato estructural para registro de eventos de auditoría."""

    def registrar(
        self,
        *,
        id_actor: Optional[int],
        rol_actor: str,
        accion: str,
        recurso_tipo: str,
        recurso_id: Optional[Any] = None,
        resultado: str = "EXITO",
        detalle: Optional[dict[str, Any]] = None,
    ) -> None: ...


class _NullAuditoria:
    """Implementación Null Object para desacoplar pruebas unitarias sin base de datos."""

    def registrar(
        self,
        *,
        id_actor: Optional[int],
        rol_actor: str,
        accion: str,
        recurso_tipo: str,
        recurso_id: Optional[Any] = None,
        resultado: str = "EXITO",
        detalle: Optional[dict[str, Any]] = None,
    ) -> None:
        return None


class BaseService(ABC):
    """
    Contrato base abstracto para los servicios de dominio.
    Estandariza la inyección de dependencias protegidas (`_auditoria`) y la identidad del servicio.
    """

    def __init__(self, auditoria_service: Optional[AuditoriaProtocol] = None) -> None:
        self._auditoria: AuditoriaProtocol = (
            auditoria_service if auditoria_service is not None else _NullAuditoria()
        )

    @property
    @abstractmethod
    def nombre_servicio(self) -> str:
        """Nombre lógico del servicio de dominio."""
