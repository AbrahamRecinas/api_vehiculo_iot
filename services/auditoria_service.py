import json
import logging
from typing import Any, Optional

from core.security import sanitize_audit_detail
from repositories.auditoria_repository import AuditoriaRepository
from services.base import BaseService
from ws_manager import ConnectionManager, manager

logger = logging.getLogger(__name__)

ROLES_VALIDOS = {"ADMIN", "USUARIO", "INVITADO", "SISTEMA"}
RESULTADOS_VALIDOS = {"EXITO", "DENEGADO", "ERROR"}


class AuditoriaService(BaseService):
    """Servicio de dominio encargado del registro seguro, consulta filtrada y métricas de auditoría."""

    def __init__(
        self,
        repo: Optional[AuditoriaRepository] = None,
        ws_manager: Optional[ConnectionManager] = None,
    ) -> None:
        super().__init__(auditoria_service=self)
        self._repo = repo or AuditoriaRepository()
        self._ws_manager = ws_manager or manager

    @property
    def nombre_servicio(self) -> str:
        return "auditoria_service"

    @staticmethod
    def _parse_detalle_json(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        for r in rows:
            if isinstance(r.get("detalle_json"), str):
                try:
                    r["detalle_json"] = json.loads(r["detalle_json"])
                except Exception:
                    pass
        return rows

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
            self._repo.registrar_sp(
                id_actor=id_actor,
                rol=rol,
                accion=accion[:80],
                recurso_tipo=recurso_tipo[:50],
                recurso_id=rec_id,
                resultado=res,
                detalle_json=detalle_json,
            )
        except Exception as exc:
            logger.warning("No se pudo registrar auditoría (%s): %s", accion, exc)

    def listar(
        self,
        *,
        fecha_desde: Optional[str] = None,
        fecha_hasta: Optional[str] = None,
        id_actor: Optional[int] = None,
        rol_actor: Optional[str] = None,
        accion: Optional[str] = None,
        recurso_tipo: Optional[str] = None,
        resultado: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        total, rows = self._repo.listar_eventos(
            fecha_desde=fecha_desde,
            fecha_hasta=fecha_hasta,
            id_actor=id_actor,
            rol_actor=rol_actor,
            accion=accion,
            recurso_tipo=recurso_tipo,
            resultado=resultado,
            limit=limit,
            offset=offset,
        )
        self._parse_detalle_json(rows)
        return {"total": total, "limit": limit, "offset": offset, "items": rows}

    def obtener_dashboard(self) -> dict[str, Any]:
        metrics = self._repo.obtener_metricas_dashboard()
        modelos_kpi = metrics["modelos_kpi"]
        vehiculos_estados = metrics["vehiculos_estados"]
        usuarios_kpi = metrics["usuarios_kpi"]
        ultimos_eventos = self._parse_detalle_json(metrics["ultimos_eventos"])

        por_estado = {row["estado_comercial"]: int(row["cantidad"]) for row in vehiculos_estados}
        dispositivos_conectados = [
            vid for vid, conns in self._ws_manager.device_connections.items() if conns
        ]

        return {
            "modelos": {
                "total": int(modelos_kpi["total"] or 0) if modelos_kpi else 0,
                "activos": int(modelos_kpi["activos"] or 0) if modelos_kpi else 0,
            },
            "vehiculos_por_estado": {
                "DISPONIBLE": por_estado.get("DISPONIBLE", 0),
                "EXHIBICION": por_estado.get("EXHIBICION", 0),
                "VENDIDO": por_estado.get("VENDIDO", 0),
                "INACTIVO": por_estado.get("INACTIVO", 0),
                "total": sum(por_estado.values()),
            },
            "usuarios_por_rol": [
                {
                    "rol": r["rol"],
                    "total": int(r["total"] or 0),
                    "activos": int(r["activos"] or 0),
                }
                for r in usuarios_kpi
            ],
            "sesiones_invitado_activas": metrics["sesiones_activas"],
            "autorizaciones_soporte_activas": metrics["soportes_activos"],
            "dispositivos_conectados_ids": dispositivos_conectados,
            "ultimos_eventos_auditoria": ultimos_eventos,
        }


auditoria_service = AuditoriaService()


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
    auditoria_service.registrar(
        id_actor=id_actor,
        rol_actor=rol_actor,
        accion=accion,
        recurso_tipo=recurso_tipo,
        recurso_id=recurso_id,
        resultado=resultado,
        detalle=detalle,
    )
