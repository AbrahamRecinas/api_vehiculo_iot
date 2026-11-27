from typing import Any, Optional

from fastapi import HTTPException

from repositories.base import BaseRepository
from repositories.soporte_repository import SoporteRepository
from repositories.usuario_repository import UsuarioRepository
from schemas.soporte import SoporteOtorgarRequest
from services.auditoria_service import AuditoriaService, auditoria_service
from services.auth_service import CurrentUser
from services.authz_service import AuthzService, authz_service
from services.base import BaseService
from services.demo_service import DemoService, demo_service
from services.invitado_service import InvitadoService, invitado_service
from ws_manager import ConnectionManager, manager


class SoporteService(BaseService):
    """Servicio de dominio para autorizaciones temporales de soporte sobre unidades vendidas."""

    def __init__(
        self,
        soporte_repo: Optional[SoporteRepository] = None,
        usuario_repo: Optional[UsuarioRepository] = None,
        authz_svc: Optional[AuthzService] = None,
        demo_svc: Optional[DemoService] = None,
        invitado_svc: Optional[InvitadoService] = None,
        auditoria: Optional[AuditoriaService] = None,
        ws_manager: Optional[ConnectionManager] = None,
    ) -> None:
        super().__init__(auditoria_service=auditoria or auditoria_service)
        self._soporte_repo = soporte_repo or SoporteRepository()
        self._usuario_repo = usuario_repo or UsuarioRepository()
        self._authz = authz_svc or authz_service
        self._demo = demo_svc or demo_service
        self._invitado = invitado_svc or invitado_service
        self._ws_manager = ws_manager or manager

    @property
    def nombre_servicio(self) -> str:
        return "soporte_service"

    def listar_autorizaciones(self, id_vehiculo: int, current_user: CurrentUser) -> list[dict[str, Any]]:
        vehiculo = self._authz.assert_vehicle_read_access(
            current_user, id_vehiculo, accion="VER_SOPORTE"
        )
        if current_user.rol == "USUARIO" and int(vehiculo.get("id_propietario") or 0) != current_user.id_usuario:
            raise HTTPException(
                status_code=403,
                detail="No tienes acceso al historial de soporte de esta unidad.",
            )

        self._soporte_repo.expirar_vencidas(id_vehiculo)
        return self._soporte_repo.listar_por_vehiculo(id_vehiculo)

    def otorgar_autorizacion(
        self,
        id_vehiculo: int,
        req: SoporteOtorgarRequest,
        current_user: CurrentUser,
    ) -> dict[str, Any]:
        vehiculo = self._authz.get_vehiculo_or_404(id_vehiculo)
        if int(vehiculo.get("id_propietario") or 0) != current_user.id_usuario:
            self._auditoria.registrar(
                id_actor=current_user.id_usuario,
                rol_actor=current_user.rol,
                accion="OTORGAR_SOPORTE",
                recurso_tipo="VEHICULO",
                recurso_id=id_vehiculo,
                resultado="DENEGADO",
                detalle={"motivo": "no_es_propietario"},
            )
            raise HTTPException(
                status_code=403,
                detail="Solo el propietario actual de la unidad puede otorgar autorización de soporte.",
            )

        if vehiculo.get("estado_comercial") != "VENDIDO":
            raise HTTPException(
                status_code=400,
                detail="Solo las unidades en estado VENDIDO requieren autorización de soporte.",
            )

        if req.id_admin_autorizado is not None:
            if not self._usuario_repo.obtener_admin_activo(req.id_admin_autorizado):
                raise HTTPException(status_code=400, detail="El administrador indicado no existe o está inactivo.")

        try:
            id_autorizacion = self._soporte_repo.otorgar_sp(
                id_vehiculo=id_vehiculo,
                id_propietario=current_user.id_usuario,
                id_admin_autorizado=req.id_admin_autorizado,
                motivo=req.motivo.strip(),
                duracion_minutos=req.duracion_minutos,
            )
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc, sqlstate_45000_status=400)

        registro = self._soporte_repo.obtener_por_id(int(id_autorizacion))

        self._auditoria.registrar(
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="OTORGAR_SOPORTE",
            recurso_tipo="AUTORIZACION_SOPORTE",
            recurso_id=int(id_autorizacion),
            resultado="EXITO",
            detalle={
                "id_vehiculo": id_vehiculo,
                "duracion_minutos": req.duracion_minutos,
                "id_admin_autorizado": req.id_admin_autorizado,
            },
        )

        return {
            "mensaje": "Autorización de soporte otorgada correctamente.",
            "id_autorizacion": int(id_autorizacion),
            "autorizacion": registro,
        }

    async def revocar_autorizacion(
        self,
        id_autorizacion: int,
        current_user: CurrentUser,
    ) -> dict[str, str]:
        aut = self._soporte_repo.obtener_con_dueno(id_autorizacion)
        if not aut:
            raise HTTPException(status_code=404, detail="Autorización de soporte no encontrada.")

        if int(aut.get("dueno_actual") or 0) != current_user.id_usuario:
            self._auditoria.registrar(
                id_actor=current_user.id_usuario,
                rol_actor=current_user.rol,
                accion="REVOCAR_SOPORTE",
                recurso_tipo="AUTORIZACION_SOPORTE",
                recurso_id=id_autorizacion,
                resultado="DENEGADO",
                detalle={"motivo": "no_es_propietario"},
            )
            raise HTTPException(
                status_code=403,
                detail="Solo el propietario actual de la unidad puede revocar esta autorización.",
            )

        fila = self._soporte_repo.revocar_sp(id_autorizacion, current_user.id_usuario)
        actualizadas = int(fila.get("filas_actualizadas") or 0) if fila else 0
        if actualizadas == 0:
            raise HTTPException(status_code=409, detail="La autorización ya no se encuentra ACTIVA.")

        id_vehiculo = int(aut["id_vehiculo"])
        cerrados = 0
        for c in list(self._ws_manager.browser_connections.get(id_vehiculo, [])):
            if c.rol == "ADMIN" and not self._authz.has_active_support(id_vehiculo, c.id_usuario):
                res = await self._ws_manager.close_matching_browsers(
                    id_vehiculo=id_vehiculo,
                    id_usuario=c.id_usuario,
                    roles={"ADMIN"},
                    code=4403,
                    error_code="SOPORTE_REVOCADO",
                    reason="Autorización de soporte revocada por el propietario",
                )
                cerrados += len(res)
        if cerrados > 0:
            await self._demo.cancelar_demo_si_activa(id_vehiculo)
            await self._invitado.emitir_detener_hardware(
                id_vehiculo,
                motivo="SOPORTE_REVOCADO",
                registrar_historial=False,
            )

        self._auditoria.registrar(
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="REVOCAR_SOPORTE",
            recurso_tipo="AUTORIZACION_SOPORTE",
            recurso_id=id_autorizacion,
            resultado="EXITO",
            detalle={"id_vehiculo": id_vehiculo},
        )
        return {"mensaje": "Autorización de soporte revocada correctamente."}


soporte_service = SoporteService()
