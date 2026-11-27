from typing import Any, Optional

from fastapi import HTTPException
from fastapi.responses import JSONResponse


class AppDomainException(HTTPException):
    """
    Excepción base de dominio con representación polimórfica HTTP (`X-Error-Code`) y WebSocket.
    Mantiene retrocompatibilidad total con `CodedHTTPException`.
    """

    default_status_code: int = 400
    default_code: str = "ERROR_DOMINIO"

    def __init__(
        self,
        status_code: Optional[int] = None,
        detail: str = "Error de dominio.",
        *,
        code: Optional[str] = None,
        extra: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
    ) -> None:
        resolved_status = status_code if status_code is not None else self.default_status_code
        resolved_code = code or self.default_code
        super().__init__(status_code=resolved_status, detail=detail, headers=headers)
        self._code = resolved_code
        self._extra: dict[str, Any] = dict(extra or {})

    @property
    def code(self) -> str:
        return self._code

    @property
    def extra(self) -> dict[str, Any]:
        return dict(self._extra)

    def to_http_response(self) -> JSONResponse:
        """Serializa la excepción de dominio en una respuesta HTTP con cabecera X-Error-Code."""
        headers = dict(self.headers or {})
        headers["X-Error-Code"] = self._code
        return JSONResponse(
            status_code=self.status_code,
            content={"detail": self.detail, "code": self._code, **self._extra},
            headers=headers,
        )

    def to_ws_payload(self) -> dict[str, Any]:
        """Serializa la excepción de dominio para notificación estructurada vía WebSocket."""
        return {
            "tipo": "ERROR",
            "evento": "ERROR",
            "code": self._code,
            "mensaje": str(self.detail),
            **self._extra,
        }


class DetenerProtegidoError(AppDomainException):
    default_status_code = 400
    default_code = "DETENER_PROTEGIDO"

    def __init__(
        self,
        detail: str = "El paro de emergencia (DETENER, código 12) no puede desactivarse por seguridad.",
        *,
        extra: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
    ) -> None:
        super().__init__(400, detail, code="DETENER_PROTEGIDO", extra=extra, headers=headers)


class ComandoInactivoError(AppDomainException):
    default_status_code = 400
    default_code = "COMANDO_INACTIVO"

    def __init__(
        self,
        detail: str = "El movimiento solicitado está deshabilitado.",
        *,
        extra: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
    ) -> None:
        super().__init__(400, detail, code="COMANDO_INACTIVO", extra=extra, headers=headers)


class UnidadInactivaError(AppDomainException):
    default_status_code = 403
    default_code = "UNIDAD_INACTIVA"

    def __init__(
        self,
        detail: str = "La unidad está inactiva y no puede operarse.",
        *,
        extra: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
    ) -> None:
        super().__init__(403, detail, code="UNIDAD_INACTIVA", extra=extra, headers=headers)


class ModeloInactivoError(AppDomainException):
    default_status_code = 400
    default_code = "MODELO_INACTIVO"

    def __init__(
        self,
        detail: str = "El modelo seleccionado está inactivo.",
        *,
        extra: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
    ) -> None:
        super().__init__(400, detail, code="MODELO_INACTIVO", extra=extra, headers=headers)


class DemoInactivaError(AppDomainException):
    default_status_code = 400
    default_code = "DEMO_INACTIVA"

    def __init__(
        self,
        detail: str = "La demo seleccionada está inactiva.",
        *,
        extra: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
    ) -> None:
        super().__init__(400, detail, code="DEMO_INACTIVA", extra=extra, headers=headers)


class AccesoRevocadoError(AppDomainException):
    default_status_code = 401
    default_code = "ACCESO_REVOCADO"

    def __init__(
        self,
        detail: str = "Tu sesión o permiso de acceso fue revocado.",
        *,
        code: str = "ACCESO_REVOCADO",
        extra: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
    ) -> None:
        super().__init__(401, detail, code=code, extra=extra, headers=headers)


class AccesoDenegadoError(AppDomainException):
    default_status_code = 403
    default_code = "ACCESO_DENEGADO"

    def __init__(
        self,
        detail: str = "No tienes permisos suficientes para realizar esta operación.",
        *,
        code: str = "ACCESO_DENEGADO",
        extra: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
    ) -> None:
        super().__init__(403, detail, code=code, extra=extra, headers=headers)


class RecursoNoEncontradoError(AppDomainException):
    default_status_code = 404
    default_code = "RECURSO_NO_ENCONTRADO"

    def __init__(
        self,
        detail: str = "Recurso no encontrado.",
        *,
        code: str = "RECURSO_NO_ENCONTRADO",
        extra: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
    ) -> None:
        super().__init__(404, detail, code=code, extra=extra, headers=headers)


class ConflictoDominioError(AppDomainException):
    default_status_code = 409
    default_code = "CONFLICTO_DOMINIO"

    def __init__(
        self,
        detail: str = "Conflicto de estado en la operación solicitada.",
        *,
        code: str = "CONFLICTO_DOMINIO",
        extra: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
    ) -> None:
        super().__init__(409, detail, code=code, extra=extra, headers=headers)


# Alias retrocompatible para todos los callers previos
CodedHTTPException = AppDomainException
