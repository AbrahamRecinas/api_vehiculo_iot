import json
from fastapi import APIRouter, Depends, HTTPException
from starlette.concurrency import run_in_threadpool

from core.config import settings
from core.deps import get_current_user, require_roles
from core.exceptions import CodedHTTPException
from schemas.modelos import CapacidadCreate, CapacidadUpdate, ModeloCreate, ModeloUpdate
from services import authz_service, db_services, invitado_service
from services.auditoria_service import registrar_auditoria
from services.auth_service import CurrentUser
from ws_manager import manager

router = APIRouter(prefix="/api/modelos", tags=["Modelos y Capacidades"])


def _normalize_modelo(row: dict) -> dict:
    if isinstance(row.get("capacidades_json"), str):
        try:
            row["capacidades_json"] = json.loads(row["capacidades_json"])
        except Exception:
            pass
    return row


@router.get("/")
def listar_modelos(current_user: CurrentUser = Depends(get_current_user)):
    if current_user.rol == "ADMIN":
        rows = db_services.query_all("SELECT * FROM modelos ORDER BY id_modelo ASC")
    else:
        rows = db_services.query_all("SELECT * FROM modelos WHERE activo = 1 ORDER BY id_modelo ASC")
    return [_normalize_modelo(r) for r in rows]


@router.get("/{id_modelo}")
def obtener_modelo(id_modelo: int, current_user: CurrentUser = Depends(get_current_user)):
    row = db_services.query_one("SELECT * FROM modelos WHERE id_modelo = %s LIMIT 1", (id_modelo,))
    if not row or (current_user.rol != "ADMIN" and not bool(row["activo"])):
        raise HTTPException(status_code=404, detail="Modelo no encontrado.")
    capacidades = db_services.query_all(
        """
        SELECT * FROM modelo_capacidades
         WHERE id_modelo = %s
           AND (%s = 1 OR activo = 1)
         ORDER BY codigo_fisico ASC
        """,
        (id_modelo, 1 if current_user.rol == "ADMIN" else 0),
    )
    modelo = _normalize_modelo(row)
    modelo["capacidades"] = capacidades
    return modelo


@router.post("/", status_code=201)
def crear_modelo(
    req: ModeloCreate,
    current_user: CurrentUser = Depends(require_roles("ADMIN")),
):
    cap_json = json.dumps(req.capacidades_json, ensure_ascii=False) if req.capacidades_json is not None else None
    try:
        nuevo_id, _ = db_services.execute_write(
            """
            INSERT INTO modelos (codigo_modelo, nombre_comercial, descripcion, url_imagen, capacidades_json, activo)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                req.codigo_modelo.strip(),
                req.nombre_comercial.strip(),
                req.descripcion,
                req.url_imagen,
                cap_json,
                1 if req.activo else 0,
            ),
        )
    except Exception as exc:
        raise db_services.translate_mysql_error(exc)

    registrar_auditoria(
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="CREAR_MODELO",
        recurso_tipo="MODELO",
        recurso_id=nuevo_id,
        resultado="EXITO",
        detalle={"codigo_modelo": req.codigo_modelo, "nombre_comercial": req.nombre_comercial},
    )
    return {"mensaje": "Modelo creado correctamente.", "id_modelo": nuevo_id}


@router.post("/{id_modelo}/actualizar")
def actualizar_modelo(
    id_modelo: int,
    req: ModeloUpdate,
    current_user: CurrentUser = Depends(require_roles("ADMIN")),
):
    existente = db_services.query_one("SELECT id_modelo FROM modelos WHERE id_modelo = %s LIMIT 1", (id_modelo,))
    if not existente:
        raise HTTPException(status_code=404, detail="Modelo no encontrado.")

    cap_json = json.dumps(req.capacidades_json, ensure_ascii=False) if req.capacidades_json is not None else None
    try:
        db_services.execute_write(
            """
            UPDATE modelos
               SET codigo_modelo = %s,
                   nombre_comercial = %s,
                   descripcion = %s,
                   url_imagen = %s,
                   capacidades_json = %s,
                   activo = %s
             WHERE id_modelo = %s
            """,
            (
                req.codigo_modelo.strip(),
                req.nombre_comercial.strip(),
                req.descripcion,
                req.url_imagen,
                cap_json,
                1 if req.activo else 0,
                id_modelo,
            ),
        )
    except Exception as exc:
        raise db_services.translate_mysql_error(exc)

    registrar_auditoria(
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="ACTUALIZAR_MODELO",
        recurso_tipo="MODELO",
        recurso_id=id_modelo,
        resultado="EXITO",
        detalle={"codigo_modelo": req.codigo_modelo, "activo": req.activo},
    )
    return {"mensaje": "Modelo actualizado correctamente."}


@router.post("/{id_modelo}/eliminar")
def eliminar_modelo(
    id_modelo: int,
    current_user: CurrentUser = Depends(require_roles("ADMIN")),
):
    existente = db_services.query_one("SELECT id_modelo FROM modelos WHERE id_modelo = %s LIMIT 1", (id_modelo,))
    if not existente:
        raise HTTPException(status_code=404, detail="Modelo no encontrado.")

    ref_veh = db_services.query_one("SELECT 1 FROM vehiculos WHERE id_modelo = %s LIMIT 1", (id_modelo,))
    ref_demo = db_services.query_one("SELECT 1 FROM demos WHERE id_modelo = %s LIMIT 1", (id_modelo,))

    if ref_veh or ref_demo:
        db_services.execute_write("UPDATE modelos SET activo = 0 WHERE id_modelo = %s", (id_modelo,))
        modo = "BAJA_LOGICA"
        mensaje = "El modelo tiene unidades o demos asociadas; se aplicó baja lógica (activo=0)."
    else:
        try:
            db_services.execute_write("DELETE FROM modelos WHERE id_modelo = %s", (id_modelo,))
        except Exception as exc:
            raise db_services.translate_mysql_error(exc)
        modo = "ELIMINACION_FISICA"
        mensaje = "Modelo eliminado correctamente."

    registrar_auditoria(
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="ELIMINAR_MODELO",
        recurso_tipo="MODELO",
        recurso_id=id_modelo,
        resultado="EXITO",
        detalle={"modo_baja": modo},
    )
    return {"mensaje": mensaje, "modo_baja": modo}


# ==============================================================================
# CAPACIDADES DE MODELO (modelo_capacidades)
# ==============================================================================
@router.get("/{id_modelo}/capacidades")
def listar_capacidades_modelo(
    id_modelo: int,
    current_user: CurrentUser = Depends(get_current_user),
):
    modelo = db_services.query_one("SELECT id_modelo, activo FROM modelos WHERE id_modelo = %s LIMIT 1", (id_modelo,))
    if not modelo or (current_user.rol != "ADMIN" and not bool(modelo["activo"])):
        raise HTTPException(status_code=404, detail="Modelo no encontrado.")

    if current_user.rol == "ADMIN":
        return db_services.query_all(
            "SELECT * FROM modelo_capacidades WHERE id_modelo = %s ORDER BY codigo_fisico ASC",
            (id_modelo,),
        )
    return db_services.query_all(
        "SELECT * FROM modelo_capacidades WHERE id_modelo = %s AND activo = 1 ORDER BY codigo_fisico ASC",
        (id_modelo,),
    )


async def _propagar_cambio_capacidad(
    id_modelo: int,
    codigos_afectados: set[int],
    *,
    deshabilitada: bool,
    motivo: str,
) -> None:
    vehiculos = await run_in_threadpool(
        db_services.query_all,
        "SELECT id_vehiculo FROM vehiculos WHERE id_modelo = %s AND activo = 1",
        (id_modelo,),
    )
    for v in vehiculos or []:
        vid = int(v["id_vehiculo"])
        if deshabilitada and codigos_afectados:
            estado_actual = await run_in_threadpool(
                db_services.query_one,
                """
                SELECT c.codigo_fisico
                  FROM estado_vehiculo e
                  JOIN comandos c ON c.id_comando = e.id_comando
                 WHERE e.id_vehiculo = %s
                 LIMIT 1
                """,
                (vid,),
            )
            cf_actual = int(estado_actual.get("codigo_fisico") or 0) if estado_actual else 0
            if cf_actual in codigos_afectados and cf_actual != settings.DETENER_CODIGO_FISICO:
                await invitado_service.emitir_detener_hardware(
                    vid,
                    motivo=motivo,
                    registrar_historial=False,
                )

        if manager.browser_count(vid) > 0:
            raw_cmds = await run_in_threadpool(
                db_services.ejecutar_sp_lectura, "sp_obtener_comandos_vehiculo", (vid,)
            )
            annotated = await run_in_threadpool(
                authz_service.annotate_commands_effective_state, vid, raw_cmds
            )
            await manager.broadcast_comandos_actualizados(
                vid,
                annotated,
                detener_codigo_fisico=settings.DETENER_CODIGO_FISICO,
                motivo=motivo,
            )


@router.post("/{id_modelo}/capacidades", status_code=201)
async def crear_capacidad(
    id_modelo: int,
    req: CapacidadCreate,
    current_user: CurrentUser = Depends(require_roles("ADMIN")),
):
    modelo = await run_in_threadpool(
        db_services.query_one, "SELECT id_modelo FROM modelos WHERE id_modelo = %s LIMIT 1", (id_modelo,)
    )
    if not modelo:
        raise HTTPException(status_code=404, detail="Modelo no encontrado.")

    try:
        nuevo_id, _ = await run_in_threadpool(
            db_services.execute_write,
            """
            INSERT INTO modelo_capacidades
                (id_modelo, codigo_fisico, nombre_base, descripcion, permite_temporizado, permitido_invitado_default, activo)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                id_modelo,
                req.codigo_fisico,
                req.nombre_base.strip(),
                req.descripcion,
                1 if req.permite_temporizado else 0,
                1 if req.permitido_invitado_default else 0,
                1 if req.activo else 0,
            ),
        )
    except Exception as exc:
        raise db_services.translate_mysql_error(exc)

    await _propagar_cambio_capacidad(
        id_modelo,
        {int(req.codigo_fisico)},
        deshabilitada=not bool(req.activo),
        motivo="CAPACIDAD_MODELO_CREADA",
    )

    await run_in_threadpool(
        registrar_auditoria,
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="CREAR_CAPACIDAD_MODELO",
        recurso_tipo="MODELO_CAPACIDAD",
        recurso_id=nuevo_id,
        resultado="EXITO",
        detalle={"id_modelo": id_modelo, "codigo_fisico": req.codigo_fisico, "nombre_base": req.nombre_base},
    )
    return {"mensaje": "Capacidad creada correctamente.", "id_capacidad": nuevo_id}


@router.post("/capacidades/{id_capacidad}/actualizar")
async def actualizar_capacidad(
    id_capacidad: int,
    req: CapacidadUpdate,
    current_user: CurrentUser = Depends(require_roles("ADMIN")),
):
    existente = await run_in_threadpool(
        db_services.query_one,
        "SELECT id_capacidad, id_modelo, codigo_fisico FROM modelo_capacidades WHERE id_capacidad = %s LIMIT 1",
        (id_capacidad,),
    )
    if not existente:
        raise HTTPException(status_code=404, detail="Capacidad no encontrada.")

    prev_cf = int(existente["codigo_fisico"])
    if prev_cf == settings.DETENER_CODIGO_FISICO:
        if (not req.activo) or req.codigo_fisico != settings.DETENER_CODIGO_FISICO:
            raise CodedHTTPException(
                400,
                "El paro de emergencia (DETENER, código 12) no puede desactivarse ni modificarse por seguridad.",
                code="DETENER_PROTEGIDO",
                extra={"id_capacidad": id_capacidad, "codigo_fisico": prev_cf},
            )

    try:
        await run_in_threadpool(
            db_services.execute_write,
            """
            UPDATE modelo_capacidades
               SET codigo_fisico = %s,
                   nombre_base = %s,
                   descripcion = %s,
                   permite_temporizado = %s,
                   permitido_invitado_default = %s,
                   activo = %s
             WHERE id_capacidad = %s
            """,
            (
                req.codigo_fisico,
                req.nombre_base.strip(),
                req.descripcion,
                1 if req.permite_temporizado else 0,
                1 if req.permitido_invitado_default else 0,
                1 if req.activo else 0,
                id_capacidad,
            ),
        )
    except Exception as exc:
        raise db_services.translate_mysql_error(exc)

    id_modelo = int(existente["id_modelo"])
    deshabilitada = (not bool(req.activo)) or (req.codigo_fisico != prev_cf)
    await _propagar_cambio_capacidad(
        id_modelo,
        {prev_cf, int(req.codigo_fisico)},
        deshabilitada=deshabilitada,
        motivo="CAPACIDAD_MODELO_ACTUALIZADA",
    )

    await run_in_threadpool(
        registrar_auditoria,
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


@router.post("/capacidades/{id_capacidad}/eliminar")
async def eliminar_capacidad(
    id_capacidad: int,
    current_user: CurrentUser = Depends(require_roles("ADMIN")),
):
    existente = await run_in_threadpool(
        db_services.query_one,
        "SELECT id_capacidad, id_modelo, codigo_fisico FROM modelo_capacidades WHERE id_capacidad = %s LIMIT 1",
        (id_capacidad,),
    )
    if not existente:
        raise HTTPException(status_code=404, detail="Capacidad no encontrada.")

    cf = int(existente["codigo_fisico"])
    if cf == settings.DETENER_CODIGO_FISICO:
        raise CodedHTTPException(
            400,
            "El paro de emergencia (DETENER, código 12) no puede eliminarse por seguridad.",
            code="DETENER_PROTEGIDO",
            extra={"id_capacidad": id_capacidad, "codigo_fisico": cf},
        )

    try:
        await run_in_threadpool(
            db_services.execute_write,
            "DELETE FROM modelo_capacidades WHERE id_capacidad = %s",
            (id_capacidad,),
        )
    except Exception as exc:
        raise db_services.translate_mysql_error(exc)

    id_modelo = int(existente["id_modelo"])
    await _propagar_cambio_capacidad(
        id_modelo,
        {cf},
        deshabilitada=True,
        motivo="CAPACIDAD_MODELO_ELIMINADA",
    )

    await run_in_threadpool(
        registrar_auditoria,
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="ELIMINAR_CAPACIDAD_MODELO",
        recurso_tipo="MODELO_CAPACIDAD",
        recurso_id=id_capacidad,
        resultado="EXITO",
        detalle={"id_modelo": id_modelo, "codigo_fisico": cf},
    )
    return {"mensaje": "Capacidad eliminada correctamente."}
