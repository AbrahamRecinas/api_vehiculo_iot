from typing import Any, Optional

from fastapi import HTTPException

from core.security import hash_password
from repositories.base import BaseRepository
from repositories.usuario_repository import UsuarioRepository
from schemas.usuarios import UsuarioCreate, UsuarioUpdate
from services.auditoria_service import AuditoriaService, auditoria_service
from services.auth_service import CurrentUser
from services.base import BaseService
from services.demo_service import DemoService, demo_service
from services.invitado_service import InvitadoService, invitado_service
from ws_manager import ConnectionManager, manager


class UsuarioService(BaseService):
    """Servicio de dominio para administración de usuarios, clientes y revocación de cuentas."""

    def __init__(
        self,
        usuario_repo: Optional[UsuarioRepository] = None,
        demo_svc: Optional[DemoService] = None,
        invitado_svc: Optional[InvitadoService] = None,
        auditoria: Optional[AuditoriaService] = None,
        ws_manager: Optional[ConnectionManager] = None,
    ) -> None:
        super().__init__(auditoria_service=auditoria or auditoria_service)
        self._usuario_repo = usuario_repo or UsuarioRepository()
        self._demo = demo_svc or demo_service
        self._invitado = invitado_svc or invitado_service
        self._ws_manager = ws_manager or manager

    @property
    def nombre_servicio(self) -> str:
        return "usuario_service"

    def listar_usuarios(self) -> list[dict[str, Any]]:
        return self._usuario_repo.listar()

    def obtener_usuario(self, id_usuario: int) -> dict[str, Any]:
        row = self._usuario_repo.obtener_por_id(id_usuario)
        if not row:
            raise HTTPException(status_code=404, detail="Usuario no encontrado.")
        return row

    def crear_usuario(self, req: UsuarioCreate, current_user: CurrentUser) -> dict[str, Any]:
        if req.rol == "INVITADO":
            if self._usuario_repo.obtener_invitado_existente():
                raise HTTPException(
                    status_code=400,
                    detail="Ya existe la cuenta de sistema INVITADO configurada.",
                )

        correo_norm = req.correo.strip().lower()
        pwd_hash = hash_password(req.password)
        try:
            nuevo_id = self._usuario_repo.crear(
                nombre=req.nombre.strip(),
                correo_norm=correo_norm,
                password_hash=pwd_hash,
                rol=req.rol,
                activo=req.activo,
            )
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        self._auditoria.registrar(
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="CREAR_USUARIO",
            recurso_tipo="USUARIO",
            recurso_id=nuevo_id,
            resultado="EXITO",
            detalle={"correo": correo_norm, "rol": req.rol, "activo": req.activo},
        )
        return {"mensaje": "Usuario creado correctamente.", "id_usuario": nuevo_id}

    async def actualizar_usuario(
        self,
        id_usuario: int,
        req: UsuarioUpdate,
        current_user: CurrentUser,
    ) -> dict[str, str]:
        existente = self._usuario_repo.obtener_por_id(id_usuario)
        if not existente:
            raise HTTPException(status_code=404, detail="Usuario no encontrado.")

        if id_usuario == current_user.id_usuario and (not req.activo or req.rol != "ADMIN"):
            raise HTTPException(
                status_code=400,
                detail="No puedes desactivarte o quitarte el rol ADMIN a tu propia cuenta.",
            )

        if existente["rol"] == "INVITADO" and (not req.activo or req.rol != "INVITADO"):
            raise HTTPException(
                status_code=400,
                detail="La cuenta de sistema INVITADO es requerida para las sesiones de exhibición y no puede desactivarse ni cambiar de rol.",
            )

        if existente["rol"] != "INVITADO" and req.rol == "INVITADO":
            raise HTTPException(
                status_code=400,
                detail="No puedes reasignar el rol de sistema INVITADO a otra cuenta.",
            )

        correo_norm = req.correo.strip().lower()
        invalidar_tokens = (
            (not req.activo)
            or (req.rol != existente["rol"])
            or (req.password is not None)
        )
        bump_tv = 1 if invalidar_tokens else 0

        try:
            pwd_hash = hash_password(req.password) if req.password else None
            self._usuario_repo.actualizar(
                id_usuario=id_usuario,
                nombre=req.nombre.strip(),
                correo_norm=correo_norm,
                rol=req.rol,
                activo=req.activo,
                bump_tv=bump_tv,
                password_hash=pwd_hash,
            )
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        if (not req.activo) or (req.rol != existente["rol"]):
            affected_vids = await self._ws_manager.close_matching_browsers(
                id_usuario=id_usuario,
                code=4403,
                error_code="USUARIO_INACTIVO" if not req.activo else "ROL_CAMBIADO",
                reason="Tu cuenta fue desactivada o tus permisos cambiaron.",
            )
            for vid in affected_vids:
                await self._demo.cancelar_demo_si_activa(vid)
                await self._invitado.emitir_detener_hardware(
                    vid,
                    motivo="USUARIO_REVOCADO",
                    registrar_historial=False,
                )

        self._auditoria.registrar(
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="ACTUALIZAR_USUARIO",
            recurso_tipo="USUARIO",
            recurso_id=id_usuario,
            resultado="EXITO",
            detalle={
                "correo": correo_norm,
                "rol": req.rol,
                "activo": req.activo,
                "tokens_invalidados": invalidar_tokens,
            },
        )
        return {"mensaje": "Usuario actualizado correctamente."}

    async def desactivar_usuario(self, id_usuario: int, current_user: CurrentUser) -> dict[str, str]:
        if id_usuario == current_user.id_usuario:
            raise HTTPException(status_code=400, detail="No puedes desactivar tu propia cuenta.")

        existente = self._usuario_repo.obtener_basico_para_baja(id_usuario)
        if not existente:
            raise HTTPException(status_code=404, detail="Usuario no encontrado.")

        if existente["rol"] == "INVITADO":
            raise HTTPException(
                status_code=400,
                detail="La cuenta de sistema INVITADO está protegida y no puede desactivarse.",
            )

        self._usuario_repo.desactivar(id_usuario)
        affected_vids = await self._ws_manager.close_matching_browsers(
            id_usuario=id_usuario,
            code=4403,
            error_code="USUARIO_INACTIVO",
            reason="Tu cuenta fue desactivada por administración.",
        )
        for vid in affected_vids:
            await self._demo.cancelar_demo_si_activa(vid)
            await self._invitado.emitir_detener_hardware(
                vid,
                motivo="USUARIO_DESACTIVADO",
                registrar_historial=False,
            )

        self._auditoria.registrar(
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="DESACTIVAR_USUARIO",
            recurso_tipo="USUARIO",
            recurso_id=id_usuario,
            resultado="EXITO",
            detalle={"activo": False},
        )
        return {"mensaje": "Usuario desactivado y sesiones activas invalidadas."}


usuario_service = UsuarioService()
