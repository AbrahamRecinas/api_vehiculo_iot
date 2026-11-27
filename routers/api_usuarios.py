from fastapi import APIRouter, Depends, HTTPException

from core.deps import require_roles
from core.security import hash_password
from routers.ws_rutas import cancelar_demo_si_activa
from schemas.usuarios import UsuarioCreate, UsuarioUpdate
from services import db_services, invitado_service
from services.auditoria_service import registrar_auditoria
from services.auth_service import CurrentUser
from ws_manager import manager

router = APIRouter(prefix="/api/usuarios", tags=["Usuarios y Clientes (ADMIN)"])

USER_SAFE_COLS = "id_usuario, nombre, correo, rol, activo, token_version, fecha_registro, fecha_actualizacion"


@router.get("/")
def listar_usuarios(current_user: CurrentUser = Depends(require_roles("ADMIN"))):
    return db_services.query_all(f"SELECT {USER_SAFE_COLS} FROM usuarios ORDER BY id_usuario ASC")


@router.get("/{id_usuario}")
def obtener_usuario(id_usuario: int, current_user: CurrentUser = Depends(require_roles("ADMIN"))):
    row = db_services.query_one(
        f"SELECT {USER_SAFE_COLS} FROM usuarios WHERE id_usuario = %s LIMIT 1",
        (id_usuario,),
    )
    if not row:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")
    return row


@router.post("/", status_code=201)
def crear_usuario(
    req: UsuarioCreate,
    current_user: CurrentUser = Depends(require_roles("ADMIN")),
):
    if req.rol == "INVITADO":
        invitado_existente = db_services.query_one(
            "SELECT id_usuario FROM usuarios WHERE rol = 'INVITADO' LIMIT 1"
        )
        if invitado_existente:
            raise HTTPException(
                status_code=400,
                detail="Ya existe la cuenta de sistema INVITADO configurada.",
            )

    correo_norm = req.correo.strip().lower()
    pwd_hash = hash_password(req.password)
    try:
        nuevo_id, _ = db_services.execute_write(
            """
            INSERT INTO usuarios (nombre, correo, password_hash, rol, activo)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (req.nombre.strip(), correo_norm, pwd_hash, req.rol, 1 if req.activo else 0),
        )
    except Exception as exc:
        raise db_services.translate_mysql_error(exc)

    registrar_auditoria(
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="CREAR_USUARIO",
        recurso_tipo="USUARIO",
        recurso_id=nuevo_id,
        resultado="EXITO",
        detalle={"correo": correo_norm, "rol": req.rol, "activo": req.activo},
    )
    return {"mensaje": "Usuario creado correctamente.", "id_usuario": nuevo_id}


@router.post("/{id_usuario}/actualizar")
async def actualizar_usuario(
    id_usuario: int,
    req: UsuarioUpdate,
    current_user: CurrentUser = Depends(require_roles("ADMIN")),
):
    existente = db_services.query_one(
        f"SELECT {USER_SAFE_COLS} FROM usuarios WHERE id_usuario = %s LIMIT 1",
        (id_usuario,),
    )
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
        if req.password:
            pwd_hash = hash_password(req.password)
            db_services.execute_write(
                """
                UPDATE usuarios
                   SET nombre = %s,
                       correo = %s,
                       rol = %s,
                       activo = %s,
                       password_hash = %s,
                       token_version = token_version + %s
                 WHERE id_usuario = %s
                """,
                (req.nombre.strip(), correo_norm, req.rol, 1 if req.activo else 0, pwd_hash, bump_tv, id_usuario),
            )
        else:
            db_services.execute_write(
                """
                UPDATE usuarios
                   SET nombre = %s,
                       correo = %s,
                       rol = %s,
                       activo = %s,
                       token_version = token_version + %s
                 WHERE id_usuario = %s
                """,
                (req.nombre.strip(), correo_norm, req.rol, 1 if req.activo else 0, bump_tv, id_usuario),
            )
    except Exception as exc:
        raise db_services.translate_mysql_error(exc)

    if (not req.activo) or (req.rol != existente["rol"]):
        affected_vids = await manager.close_matching_browsers(
            id_usuario=id_usuario,
            code=4403,
            error_code="USUARIO_INACTIVO" if not req.activo else "ROL_CAMBIADO",
            reason="Tu cuenta fue desactivada o tus permisos cambiaron.",
        )
        for vid in affected_vids:
            await cancelar_demo_si_activa(vid)
            await invitado_service.emitir_detener_hardware(
                vid,
                motivo="USUARIO_REVOCADO",
                registrar_historial=False,
            )

    registrar_auditoria(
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


@router.post("/{id_usuario}/desactivar")
async def desactivar_usuario(
    id_usuario: int,
    current_user: CurrentUser = Depends(require_roles("ADMIN")),
):
    if id_usuario == current_user.id_usuario:
        raise HTTPException(status_code=400, detail="No puedes desactivar tu propia cuenta.")

    existente = db_services.query_one("SELECT id_usuario, rol FROM usuarios WHERE id_usuario = %s LIMIT 1", (id_usuario,))
    if not existente:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")

    if existente["rol"] == "INVITADO":
        raise HTTPException(
            status_code=400,
            detail="La cuenta de sistema INVITADO está protegida y no puede desactivarse.",
        )

    db_services.execute_write(
        "UPDATE usuarios SET activo = 0, token_version = token_version + 1 WHERE id_usuario = %s",
        (id_usuario,),
    )
    affected_vids = await manager.close_matching_browsers(
        id_usuario=id_usuario,
        code=4403,
        error_code="USUARIO_INACTIVO",
        reason="Tu cuenta fue desactivada por administración.",
    )
    for vid in affected_vids:
        await cancelar_demo_si_activa(vid)
        await invitado_service.emitir_detener_hardware(
            vid,
            motivo="USUARIO_DESACTIVADO",
            registrar_historial=False,
        )

    registrar_auditoria(
        id_actor=current_user.id_usuario,
        rol_actor=current_user.rol,
        accion="DESACTIVAR_USUARIO",
        recurso_tipo="USUARIO",
        recurso_id=id_usuario,
        resultado="EXITO",
        detalle={"activo": False},
    )
    return {"mensaje": "Usuario desactivado y sesiones activas invalidadas."}
