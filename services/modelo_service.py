import json
from typing import Any, Optional

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from core.config import settings
from core.exceptions import DetenerProtegidoError
from repositories.base import BaseRepository
from repositories.comando_repository import ComandoRepository
from repositories.modelo_repository import ModeloRepository
from repositories.vehiculo_repository import VehiculoRepository
from schemas.modelos import CapacidadCreate, CapacidadUpdate, ModeloCreate, ModeloUpdate
from services.auditoria_service import AuditoriaService, auditoria_service
from services.auth_service import CurrentUser
from services.authz_service import AuthzService, authz_service
from services.base import BaseService
from services.invitado_service import InvitadoService, invitado_service
from ws_manager import ConnectionManager, manager


class ModeloService(BaseService):
    """Servicio de dominio para modelos de grúa y sus capacidades físicas de fábrica."""

    def __init__(
        self,
        modelo_repo: Optional[ModeloRepository] = None,
        vehiculo_repo: Optional[VehiculoRepository] = None,
        comando_repo: Optional[ComandoRepository] = None,
        authz_svc: Optional[AuthzService] = None,
        invitado_svc: Optional[InvitadoService] = None,
        auditoria: Optional[AuditoriaService] = None,
        ws_manager: Optional[ConnectionManager] = None,
    ) -> None:
        super().__init__(auditoria_service=auditoria or auditoria_service)
        self._modelo_repo = modelo_repo or ModeloRepository()
        self._vehiculo_repo = vehiculo_repo or VehiculoRepository()
        self._comando_repo = comando_repo or ComandoRepository()
        self._authz = authz_svc or authz_service
        self._invitado = invitado_svc or invitado_service
        self._ws_manager = ws_manager or manager

    @property
    def nombre_servicio(self) -> str:
        return "modelo_service"

    @staticmethod
    def _normalize_modelo(row: dict[str, Any]) -> dict[str, Any]:
        if isinstance(row.get("capacidades_json"), str):
            try:
                row["capacidades_json"] = json.loads(row["capacidades_json"])
            except Exception:
                pass
        return row

    def listar_modelos(self, current_user: CurrentUser) -> list[dict[str, Any]]:
        rows = self._modelo_repo.listar(solo_activos=(current_user.rol != "ADMIN"))
        return [self._normalize_modelo(r) for r in rows]

    def obtener_modelo(self, id_modelo: int, current_user: CurrentUser) -> dict[str, Any]:
        row = self._modelo_repo.obtener_por_id(id_modelo)
        if not row or (current_user.rol != "ADMIN" and not bool(row["activo"])):
            raise HTTPException(status_code=404, detail="Modelo no encontrado.")
        capacidades = self._modelo_repo.listar_capacidades(
            id_modelo, solo_activas=(current_user.rol != "ADMIN")
        )
        modelo = self._normalize_modelo(row)
        modelo["capacidades"] = capacidades
        return modelo

    def crear_modelo(self, req: ModeloCreate, current_user: CurrentUser) -> dict[str, Any]:
        cap_json = (
            json.dumps(req.capacidades_json, ensure_ascii=False)
            if req.capacidades_json is not None
            else None
        )
        try:
            nuevo_id = self._modelo_repo.crear(
                codigo_modelo=req.codigo_modelo.strip(),
                nombre_comercial=req.nombre_comercial.strip(),
                descripcion=req.descripcion,
                url_imagen=req.url_imagen,
                capacidades_json_str=cap_json,
                activo=req.activo,
            )
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        self._auditoria.registrar(
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="CREAR_MODELO",
            recurso_tipo="MODELO",
            recurso_id=nuevo_id,
            resultado="EXITO",
            detalle={"codigo_modelo": req.codigo_modelo, "nombre_comercial": req.nombre_comercial},
        )
        return {"mensaje": "Modelo creado correctamente.", "id_modelo": nuevo_id}

    def actualizar_modelo(
        self,
        id_modelo: int,
        req: ModeloUpdate,
        current_user: CurrentUser,
    ) -> dict[str, str]:
        if not self._modelo_repo.obtener_por_id(id_modelo):
            raise HTTPException(status_code=404, detail="Modelo no encontrado.")

        cap_json = (
            json.dumps(req.capacidades_json, ensure_ascii=False)
            if req.capacidades_json is not None
            else None
        )
        try:
            self._modelo_repo.actualizar(
                id_modelo=id_modelo,
                codigo_modelo=req.codigo_modelo.strip(),
                nombre_comercial=req.nombre_comercial.strip(),
                descripcion=req.descripcion,
                url_imagen=req.url_imagen,
                capacidades_json_str=cap_json,
                activo=req.activo,
            )
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        self._auditoria.registrar(
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="ACTUALIZAR_MODELO",
            recurso_tipo="MODELO",
            recurso_id=id_modelo,
            resultado="EXITO",
            detalle={"codigo_modelo": req.codigo_modelo, "activo": req.activo},
        )
        return {"mensaje": "Modelo actualizado correctamente."}

    def eliminar_modelo(self, id_modelo: int, current_user: CurrentUser) -> dict[str, str]:
        if not self._modelo_repo.obtener_por_id(id_modelo):
            raise HTTPException(status_code=404, detail="Modelo no encontrado.")

        if self._modelo_repo.tiene_referencias(id_modelo):
            self._modelo_repo.desactivar(id_modelo)
            modo = "BAJA_LOGICA"
            mensaje = "El modelo tiene unidades o demos asociadas; se aplicó baja lógica (activo=0)."
        else:
            try:
                self._modelo_repo.eliminar_fisico(id_modelo)
            except Exception as exc:
                raise BaseRepository.translate_mysql_error(exc)
            modo = "ELIMINACION_FISICA"
            mensaje = "Modelo eliminado correctamente."

        self._auditoria.registrar(
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="ELIMINAR_MODELO",
            recurso_tipo="MODELO",
            recurso_id=id_modelo,
            resultado="EXITO",
            detalle={"modo_baja": modo},
        )
        return {"mensaje": mensaje, "modo_baja": modo}

    def listar_capacidades(self, id_modelo: int, current_user: CurrentUser) -> list[dict[str, Any]]:
        modelo = self._modelo_repo.obtener_resumen_activo(id_modelo)
        if not modelo or (current_user.rol != "ADMIN" and not bool(modelo["activo"])):
            raise HTTPException(status_code=404, detail="Modelo no encontrado.")
        return self._modelo_repo.listar_capacidades(
            id_modelo, solo_activas=(current_user.rol != "ADMIN")
        )

    async def _propagar_cambio_capacidad(
        self,
        id_modelo: int,
        codigos_afectados: set[int],
        *,
        deshabilitada: bool,
        motivo: str,
    ) -> None:
        vehiculos = await run_in_threadpool(
            self._vehiculo_repo.listar_activos_por_modelo,
            id_modelo,
        )
        for v in vehiculos or []:
            vid = int(v["id_vehiculo"])
            if deshabilitada and codigos_afectados:
                estado_actual = await run_in_threadpool(
                    self._vehiculo_repo.obtener_estado_comando_actual,
                    vid,
                )
                cf_actual = int(estado_actual.get("codigo_fisico") or 0) if estado_actual else 0
                if cf_actual in codigos_afectados and cf_actual != settings.DETENER_CODIGO_FISICO:
                    await self._invitado.emitir_detener_hardware(
                        vid,
                        motivo=motivo,
                        registrar_historial=False,
                    )

            if self._ws_manager.browser_count(vid) > 0:
                raw_cmds = await run_in_threadpool(
                    self._comando_repo.listar_por_vehiculo_sp, vid
                )
                annotated = await run_in_threadpool(
                    self._authz.annotate_commands_effective_state, vid, raw_cmds
                )
                await self._ws_manager.broadcast_comandos_actualizados(
                    vid,
                    annotated,
                    detener_codigo_fisico=settings.DETENER_CODIGO_FISICO,
                    motivo=motivo,
                )

    async def crear_capacidad(
        self,
        id_modelo: int,
        req: CapacidadCreate,
        current_user: CurrentUser,
    ) -> dict[str, Any]:
        modelo = await run_in_threadpool(self._modelo_repo.obtener_resumen_activo, id_modelo)
        if not modelo:
            raise HTTPException(status_code=404, detail="Modelo no encontrado.")

        try:
            nuevo_id = await run_in_threadpool(
                self._modelo_repo.crear_capacidad,
                id_modelo=id_modelo,
                codigo_fisico=req.codigo_fisico,
                nombre_base=req.nombre_base.strip(),
                descripcion=req.descripcion,
                permite_temporizado=req.permite_temporizado,
                permitido_invitado_default=req.permitido_invitado_default,
                activo=req.activo,
            )
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        await self._propagar_cambio_capacidad(
            id_modelo,
            {int(req.codigo_fisico)},
            deshabilitada=not bool(req.activo),
            motivo="CAPACIDAD_MODELO_CREADA",
        )

        await run_in_threadpool(
            self._auditoria.registrar,
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="CREAR_CAPACIDAD_MODELO",
            recurso_tipo="MODELO_CAPACIDAD",
            recurso_id=nuevo_id,
            resultado="EXITO",
            detalle={
                "id_modelo": id_modelo,
                "codigo_fisico": req.codigo_fisico,
                "nombre_base": req.nombre_base,
            },
        )
        return {"mensaje": "Capacidad creada correctamente.", "id_capacidad": nuevo_id}

    async def actualizar_capacidad(
        self,
        id_capacidad: int,
        req: CapacidadUpdate,
        current_user: CurrentUser,
    ) -> dict[str, str]:
        existente = await run_in_threadpool(self._modelo_repo.obtener_capacidad_por_id, id_capacidad)
        if not existente:
            raise HTTPException(status_code=404, detail="Capacidad no encontrada.")

        prev_cf = int(existente["codigo_fisico"])
        if prev_cf == settings.DETENER_CODIGO_FISICO:
            if (not req.activo) or req.codigo_fisico != settings.DETENER_CODIGO_FISICO:
                raise DetenerProtegidoError(
                    "El paro de emergencia (DETENER, código 12) no puede desactivarse ni modificarse por seguridad.",
                    extra={"id_capacidad": id_capacidad, "codigo_fisico": prev_cf},
                )

        try:
            await run_in_threadpool(
                self._modelo_repo.actualizar_capacidad,
                id_capacidad=id_capacidad,
                codigo_fisico=req.codigo_fisico,
                nombre_base=req.nombre_base.strip(),
                descripcion=req.descripcion,
                permite_temporizado=req.permite_temporizado,
                permitido_invitado_default=req.permitido_invitado_default,
                activo=req.activo,
            )
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        id_modelo = int(existente["id_modelo"])
        deshabilitada = (not bool(req.activo)) or (req.codigo_fisico != prev_cf)
        await self._propagar_cambio_capacidad(
            id_modelo,
            {prev_cf, int(req.codigo_fisico)},
            deshabilitada=deshabilitada,
            motivo="CAPACIDAD_MODELO_ACTUALIZADA",
        )

        await run_in_threadpool(
            self._auditoria.registrar,
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="ACTUALIZAR_CAPACIDAD_MODELO",
            recurso_tipo="MODELO_CAPACIDAD",
            recurso_id=id_capacidad,
            resultado="EXITO",
            detalle={
                "id_modelo": id_modelo,
                "codigo_fisico": req.codigo_fisico,
                "activo": req.activo,
            },
        )
        return {"mensaje": "Capacidad actualizada correctamente."}

    async def eliminar_capacidad(
        self,
        id_capacidad: int,
        current_user: CurrentUser,
    ) -> dict[str, str]:
        existente = await run_in_threadpool(self._modelo_repo.obtener_capacidad_por_id, id_capacidad)
        if not existente:
            raise HTTPException(status_code=404, detail="Capacidad no encontrada.")

        cf = int(existente["codigo_fisico"])
        if cf == settings.DETENER_CODIGO_FISICO:
            raise DetenerProtegidoError(
                "El paro de emergencia (DETENER, código 12) no puede eliminarse por seguridad.",
                extra={"id_capacidad": id_capacidad, "codigo_fisico": cf},
            )

        try:
            await run_in_threadpool(self._modelo_repo.eliminar_capacidad, id_capacidad)
        except Exception as exc:
            raise BaseRepository.translate_mysql_error(exc)

        id_modelo = int(existente["id_modelo"])
        await self._propagar_cambio_capacidad(
            id_modelo,
            {cf},
            deshabilitada=True,
            motivo="CAPACIDAD_MODELO_ELIMINADA",
        )

        await run_in_threadpool(
            self._auditoria.registrar,
            id_actor=current_user.id_usuario,
            rol_actor=current_user.rol,
            accion="ELIMINAR_CAPACIDAD_MODELO",
            recurso_tipo="MODELO_CAPACIDAD",
            recurso_id=id_capacidad,
            resultado="EXITO",
            detalle={"id_modelo": id_modelo, "codigo_fisico": cf},
        )
        return {"mensaje": "Capacidad eliminada correctamente."}


modelo_service = ModeloService()
