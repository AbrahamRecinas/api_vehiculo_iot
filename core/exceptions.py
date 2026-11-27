from typing import Any, Optional
from fastapi import HTTPException


class CodedHTTPException(HTTPException):
    """HTTPException con código de dominio estructurado para manejo determinista en clientes."""

    def __init__(
        self,
        status_code: int,
        detail: str,
        *,
        code: str,
        extra: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
    ) -> None:
        super().__init__(status_code=status_code, detail=detail, headers=headers)
        self.code = code
        self.extra = extra or {}
