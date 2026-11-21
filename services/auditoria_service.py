import json
import logging
from typing import Any, Optional

from core.security import sanitize_audit_detail
from services import db_services

logger = logging.getLogger(__name__)

ROLES_VALIDOS = {"ADMIN", "USUARIO", "INVITADO", "SISTEMA"}
RESULTADOS_VALIDOS = {"EXITO", "DENEGADO", "ERROR"}


def registrar_auditoria(
    *,
    id_actor: Optional[int],
    rol_actor: str,
    accion: str,
    recurso_tipo: str,
    recurso_id: Optional[Any] = None,
    resultado: str = "EXITO",
    detalle: Optional[dict[str, Any]] = None,
) -> None:
    """Registra un evento en `auditoria` mediante `sp_registrar_auditoria` sin almacenar secretos."""
    rol = rol_actor if rol_actor in ROLES_VALIDOS else "SISTEMA"
    res = resultado if resultado in RESULTADOS_VALIDOS else "ERROR"
    rec_id = str(recurso_id)[:64] if recurso_id is not None else None
    detalle_json = (
        json.dumps(sanitize_audit_detail(detalle), ensure_ascii=False, default=str)
        if detalle is not None
        else None
    )
    try:
        db_services.ejecutar_sp_escritura(
            "sp_registrar_auditoria",
            (id_actor, rol, accion[:80], recurso_tipo[:50], rec_id, res, detalle_json),
        )
    except Exception as exc:
        logger.warning("No se pudo registrar auditoría (%s): %s", accion, exc)
