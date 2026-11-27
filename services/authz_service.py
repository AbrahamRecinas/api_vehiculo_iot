from typing import Any, Dict, Optional
from fastapi import HTTPException

from core.config import settings
from core.exceptions import CodedHTTPException
from services import db_services
from services.auditoria_service import registrar_auditoria
from services.auth_service import CurrentUser


def _deny(
    user: CurrentUser,
    *,
    accion: str,
    recurso_tipo: str,
    recurso_id: Any,
    detail: str,
    extra: Optional[dict[str, Any]] = None,
) -> None:
    registrar_auditoria(
        id_actor=user.id_usuario,
        rol_actor=user.rol,
        accion=accion,
        recurso_tipo=recurso_tipo,
        recurso_id=recurso_id,
        resultado="DENEGADO",
        detalle={"motivo": detail, **(extra or {})},
    )
    raise HTTPException(status_code=403, detail=detail)


def get_vehiculo_or_404(id_vehiculo: int) -> Dict[str, Any]:
    rows = db_services.ejecutar_sp_lectura("sp_obtener_vehiculo", (id_vehiculo,))
    if not rows:
        raise HTTPException(status_code=404, detail="Vehículo no encontrado.")
    return rows[0]


def has_active_support(id_vehiculo: int, id_admin: int) -> bool:
    row = db_services.query_one(
        """
        SELECT id_autorizacion
          FROM autorizaciones_soporte
         WHERE id_vehiculo = %s
           AND estado = 'ACTIVA'
           AND fecha_expiracion > CURRENT_TIMESTAMP
           AND (id_admin_autorizado IS NULL OR id_admin_autorizado = %s)
         LIMIT 1
        """,
        (id_vehiculo, id_admin),
    )
    return row is not None


def get_active_guest_session(id_sesion: int) -> Optional[Dict[str, Any]]:
    return db_services.query_one(
        """
        SELECT id_sesion, id_vehiculo, identificador_invitado, id_usuario_invitado,
               fecha_inicio, fecha_expiracion, duracion_limite_seg, estado,
               GREATEST(0, TIMESTAMPDIFF(SECOND, CURRENT_TIMESTAMP, fecha_expiracion)) AS segundos_restantes
          FROM sesiones_invitado
         WHERE id_sesion = %s
           AND estado = 'ACTIVA'
           AND fecha_expiracion > CURRENT_TIMESTAMP
         LIMIT 1
        """,
        (id_sesion,),
    )


def assert_vehicle_read_access(
    user: CurrentUser,
    id_vehiculo: int,
    *,
    accion: str = "VER_VEHICULO",
) -> Dict[str, Any]:
    vehiculo = get_vehiculo_or_404(id_vehiculo)

    if user.rol == "ADMIN":
        return vehiculo

    if user.rol == "USUARIO":
        if int(vehiculo.get("id_propietario") or 0) != user.id_usuario or not bool(vehiculo.get("activo")):
            _deny(
                user,
                accion=accion,
                recurso_tipo="VEHICULO",
                recurso_id=id_vehiculo,
                detail="No tienes permiso para acceder a esta unidad.",
            )
        return vehiculo

    if user.rol == "INVITADO":
        if (
            user.id_vehiculo_invitado != id_vehiculo
            or not user.id_sesion_invitado
            or not get_active_guest_session(user.id_sesion_invitado)
        ):
            _deny(
                user,
                accion=accion,
                recurso_tipo="VEHICULO",
                recurso_id=id_vehiculo,
                detail="Solo puedes acceder a la unidad reservada durante tu sesión activa de invitado.",
            )
        return vehiculo

    _deny(
        user,
        accion=accion,
        recurso_tipo="VEHICULO",
        recurso_id=id_vehiculo,
        detail="Rol no autorizado.",
    )
    return vehiculo


def is_owned_unit(vehiculo: Dict[str, Any]) -> bool:
    """Verdadero si la unidad pertenece a un comprador/tienda (VENDIDO o id_propietario asignado)."""
    return vehiculo.get("estado_comercial") == "VENDIDO" or vehiculo.get("id_propietario") is not None


def _raise_unit_inactive(
    user: CurrentUser,
    *,
    id_vehiculo: int,
    accion: str,
) -> None:
    registrar_auditoria(
        id_actor=user.id_usuario,
        rol_actor=user.rol,
        accion=accion,
        recurso_tipo="VEHICULO",
        recurso_id=id_vehiculo,
        resultado="DENEGADO",
        detalle={"motivo": "unidad_inactiva"},
    )
    raise CodedHTTPException(
        403,
        "La unidad está inactiva y no puede operarse.",
        code="UNIDAD_INACTIVA",
        extra={"id_vehiculo": id_vehiculo},
    )


def is_detener_base_command(comando: Dict[str, Any]) -> bool:
    cf = int(comando.get("codigo_fisico") or comando.get("codigo") or 0)
    return cf == settings.DETENER_CODIGO_FISICO and comando.get("duracion_ms") is None


def get_model_capability_state(id_modelo: Optional[int]) -> tuple[bool, set[int], dict[int, dict[str, Any]]]:
    """Devuelve (tiene_capacidades, codigos_fisicos_activos, mapa_codigo_a_capacidad)."""
    if id_modelo is None:
        return False, set(), {}
    caps = db_services.query_all(
        """
        SELECT id_capacidad, codigo_fisico, nombre_base, permite_temporizado, activo
          FROM modelo_capacidades
         WHERE id_modelo = %s
        """,
        (id_modelo,),
    )
    if not caps:
        return False, set(), {}
    cap_map: dict[int, dict[str, Any]] = {}
    activos: set[int] = set()
    for c in caps:
        cf = int(c["codigo_fisico"])
        cap_map[cf] = c
        if bool(c.get("activo")):
            activos.add(cf)
    return True, activos, cap_map


def annotate_commands_effective_state(id_vehiculo: int, rows: list[dict]) -> list[dict]:
    """Anota cada comando con `capacidad_activa` (según modelo) y `base_activa` (modelo + comando base)."""
    veh = db_services.query_one(
        "SELECT id_modelo FROM vehiculos WHERE id_vehiculo = %s LIMIT 1",
        (id_vehiculo,),
    )
    id_modelo = veh.get("id_modelo") if veh else None
    has_caps, active_caps, _ = get_model_capability_state(id_modelo)

    inactive_bases = {
        int(r.get("codigo_fisico") or r.get("codigo") or 0)
        for r in (rows or [])
        if (r.get("duracion_ms") is None or int(r.get("duracion_ms") or 0) == 0)
        and not bool(r.get("activo"))
        and int(r.get("codigo_fisico") or r.get("codigo") or 0) != settings.DETENER_CODIGO_FISICO
    }

    annotated: list[dict] = []
    for r in rows or []:
        cf = int(r.get("codigo_fisico") or r.get("codigo") or 0)
        cap_activa = (
            cf == settings.DETENER_CODIGO_FISICO
            or (not has_caps)
            or (cf in active_caps)
        )
        base_activa = (cf == settings.DETENER_CODIGO_FISICO) or (
            cap_activa and (cf not in inactive_bases)
        )
        item = dict(r)
        item["capacidad_activa"] = cap_activa
        item["base_activa"] = base_activa
        annotated.append(item)
    return annotated


def assert_command_and_base_active(
    comando: Dict[str, Any],
    id_vehiculo: int,
    *,
    detail_override: Optional[str] = None,
) -> None:
    cf = int(comando.get("codigo_fisico") or comando.get("codigo") or 0)
    if cf == settings.DETENER_CODIGO_FISICO:
        return

    veh = db_services.query_one(
        "SELECT id_modelo FROM vehiculos WHERE id_vehiculo = %s LIMIT 1",
        (id_vehiculo,),
    )
    id_modelo = veh.get("id_modelo") if veh else None
    has_caps, active_caps, cap_map = get_model_capability_state(id_modelo)
    if has_caps and cf not in active_caps:
        cap_info = cap_map.get(cf)
        cap_name = str(
            (cap_info.get("nombre_base") if cap_info else None)
            or comando.get("nombre")
            or f"CMD {cf}"
        )
        raise CodedHTTPException(
            400,
            detail_override or f"La capacidad física '{cap_name}' está deshabilitada en el modelo.",
            code="COMANDO_INACTIVO",
            extra={
                "id_comando": int(comando["id_comando"]),
                "codigo_fisico": cf,
                "comando": cap_name,
                "origen": "MODELO_CAPACIDAD",
            },
        )

    nombre_cmd = str(comando.get("nombre") or f"CMD {cf}")
    if not bool(comando.get("activo")):
        raise CodedHTTPException(
            400,
            detail_override or f"El movimiento '{nombre_cmd}' está deshabilitado por el administrador.",
            code="COMANDO_INACTIVO",
            extra={
                "id_comando": int(comando["id_comando"]),
                "codigo_fisico": cf,
                "comando": nombre_cmd,
            },
        )

    if comando.get("duracion_ms") is not None:
        base = db_services.query_one(
            """
            SELECT id_comando, nombre, activo
              FROM comandos
             WHERE id_vehiculo = %s
               AND codigo_fisico = %s
               AND duracion_ms IS NULL
             LIMIT 1
            """,
            (id_vehiculo, cf),
        )
        if base and not bool(base["activo"]):
            raise CodedHTTPException(
                400,
                detail_override
                or f"El movimiento base '{base['nombre']}' está deshabilitado por el administrador.",
                code="COMANDO_INACTIVO",
                extra={
                    "id_comando": int(comando["id_comando"]),
                    "id_comando_base": int(base["id_comando"]),
                    "codigo_fisico": cf,
                    "comando": base["nombre"],
                },
            )


def assert_vehicle_operational_access(
    user: CurrentUser,
    id_vehiculo: int,
    *,
    accion: str = "OPERAR_VEHICULO",
    allow_guest: bool = True,
) -> Dict[str, Any]:
    """
    Valida autorización operativa (CONTROL / MONITOREO / WSS) según matriz estricta:
    - ADMIN: unidades activas de la empresa; unidades con propietario SOLO con autorización ACTIVA en autorizaciones_soporte.
    - USUARIO: solo sus unidades propias activas.
    - INVITADO: solo su unidad reservada activa en EXHIBICION (si allow_guest=True).
    """
    vehiculo = get_vehiculo_or_404(id_vehiculo)
    unidad_inactiva = (not bool(vehiculo.get("activo"))) or vehiculo.get("estado_comercial") == "INACTIVO"

    if user.rol == "ADMIN":
        if unidad_inactiva:
            _raise_unit_inactive(user, id_vehiculo=id_vehiculo, accion=accion)
        if is_owned_unit(vehiculo):
            if not has_active_support(id_vehiculo, user.id_usuario):
                _deny(
                    user,
                    accion=accion,
                    recurso_tipo="VEHICULO",
                    recurso_id=id_vehiculo,
                    detail="Unidad vendida — requiere autorización temporal de soporte del propietario.",
                )
        return vehiculo

    if user.rol == "USUARIO":
        if int(vehiculo.get("id_propietario") or 0) != user.id_usuario:
            _deny(
                user,
                accion=accion,
                recurso_tipo="VEHICULO",
                recurso_id=id_vehiculo,
                detail="No tienes autorización para controlar o monitorear una unidad ajena.",
            )
        if unidad_inactiva:
            _raise_unit_inactive(user, id_vehiculo=id_vehiculo, accion=accion)
        return vehiculo

    if user.rol == "INVITADO":
        if not allow_guest:
            _deny(
                user,
                accion=accion,
                recurso_tipo="VEHICULO",
                recurso_id=id_vehiculo,
                detail="Operación no permitida para el rol INVITADO.",
            )
        if (
            user.id_vehiculo_invitado != id_vehiculo
            or not user.id_sesion_invitado
            or vehiculo.get("estado_comercial") != "EXHIBICION"
            or not get_active_guest_session(user.id_sesion_invitado)
        ):
            _deny(
                user,
                accion=accion,
                recurso_tipo="VEHICULO",
                recurso_id=id_vehiculo,
                detail="No cuentas con una sesión de invitado vigente sobre esta unidad.",
            )
        if unidad_inactiva:
            _raise_unit_inactive(user, id_vehiculo=id_vehiculo, accion=accion)
        return vehiculo

    _deny(
        user,
        accion=accion,
        recurso_tipo="VEHICULO",
        recurso_id=id_vehiculo,
        detail="Rol no autorizado.",
    )
    return vehiculo


def assert_command_execution_allowed(
    user: CurrentUser,
    id_vehiculo: int,
    id_comando: int,
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    vehiculo = assert_vehicle_operational_access(
        user,
        id_vehiculo,
        accion="EJECUTAR_COMANDO",
        allow_guest=True,
    )
    comando = db_services.query_one(
        """
        SELECT id_comando, id_vehiculo, nombre, codigo, descripcion, activo,
               codigo_fisico, duracion_ms, permitido_invitado
          FROM comandos
         WHERE id_comando = %s
         LIMIT 1
        """,
        (id_comando,),
    )
    if not comando:
        raise HTTPException(status_code=404, detail="Comando no encontrado.")
    if int(comando["id_vehiculo"]) != id_vehiculo:
        _deny(
            user,
            accion="EJECUTAR_COMANDO",
            recurso_tipo="COMANDO",
            recurso_id=id_comando,
            detail="El comando no pertenece al vehículo especificado.",
        )

    assert_command_and_base_active(comando, id_vehiculo)

    if user.rol == "INVITADO":
        permitido = (
            bool(comando["permitido_invitado"])
            or int(comando["codigo_fisico"]) == settings.DETENER_CODIGO_FISICO
        )
        if not permitido:
            _deny(
                user,
                accion="EJECUTAR_COMANDO",
                recurso_tipo="COMANDO",
                recurso_id=id_comando,
                detail="Este comando no está habilitado para sesiones de invitado.",
            )

    return vehiculo, comando


def get_comando_or_404(id_comando: int) -> Dict[str, Any]:
    row = db_services.query_one("SELECT * FROM comandos WHERE id_comando = %s LIMIT 1", (id_comando,))
    if not row:
        raise HTTPException(status_code=404, detail="Comando no encontrado.")
    return row


def get_demo_or_404(id_demo: int) -> Dict[str, Any]:
    row = db_services.query_one("SELECT * FROM demos WHERE id_demo = %s LIMIT 1", (id_demo,))
    if not row:
        raise HTTPException(status_code=404, detail="Demo no encontrada.")
    return row


def get_demo_movimiento_or_404(id_demo_movimiento: int) -> Dict[str, Any]:
    row = db_services.query_one(
        "SELECT * FROM demo_movimientos WHERE id_demo_movimiento = %s LIMIT 1",
        (id_demo_movimiento,),
    )
    if not row:
        raise HTTPException(status_code=404, detail="Movimiento de demo no encontrado.")
    return row


def assert_demo_read_access(user: CurrentUser, id_demo: int) -> tuple[Dict[str, Any], Dict[str, Any]]:
    demo = get_demo_or_404(id_demo)
    vehiculo = get_vehiculo_or_404(int(demo["id_vehiculo"]))

    if user.rol == "INVITADO":
        _deny(
            user,
            accion="VER_DEMO",
            recurso_tipo="DEMO",
            recurso_id=id_demo,
            detail="El rol INVITADO no tiene acceso a demos.",
        )

    if user.rol == "ADMIN":
        if demo["tipo"] == "PRIVADA":
            if not is_owned_unit(vehiculo) or not has_active_support(int(vehiculo["id_vehiculo"]), user.id_usuario):
                _deny(
                    user,
                    accion="VER_DEMO",
                    recurso_tipo="DEMO",
                    recurso_id=id_demo,
                    detail="No puedes consultar demos privadas sin una autorización de soporte vigente.",
                )
        return demo, vehiculo

    if user.rol == "USUARIO":
        if int(vehiculo.get("id_propietario") or 0) != user.id_usuario or not bool(vehiculo.get("activo")):
            _deny(
                user,
                accion="VER_DEMO",
                recurso_tipo="DEMO",
                recurso_id=id_demo,
                detail="No tienes acceso a demos de una unidad ajena.",
            )
        if demo["tipo"] == "PRIVADA" and int(demo.get("id_propietario") or 0) != user.id_usuario:
            _deny(
                user,
                accion="VER_DEMO",
                recurso_tipo="DEMO",
                recurso_id=id_demo,
                detail="No tienes permiso para ver esta demo privada.",
            )
        return demo, vehiculo

    _deny(user, accion="VER_DEMO", recurso_tipo="DEMO", recurso_id=id_demo, detail="Rol no autorizado.")
    return demo, vehiculo


def assert_demo_write_access(user: CurrentUser, id_demo: int, *, accion: str = "EDITAR_DEMO") -> tuple[Dict[str, Any], Dict[str, Any]]:
    demo = get_demo_or_404(id_demo)
    vehiculo = get_vehiculo_or_404(int(demo["id_vehiculo"]))

    if user.rol == "ADMIN":
        if demo["tipo"] != "FABRICA":
            _deny(
                user,
                accion=accion,
                recurso_tipo="DEMO",
                recurso_id=id_demo,
                detail="El administrador no puede editar ni eliminar demos PRIVADA de compradores.",
            )
        return demo, vehiculo

    if user.rol == "USUARIO":
        if int(vehiculo.get("id_propietario") or 0) != user.id_usuario or not bool(vehiculo.get("activo")):
            _deny(
                user,
                accion=accion,
                recurso_tipo="DEMO",
                recurso_id=id_demo,
                detail="No tienes permiso para modificar demos de una unidad ajena.",
            )
        if demo["tipo"] != "PRIVADA" or int(demo.get("id_propietario") or 0) != user.id_usuario:
            _deny(
                user,
                accion=accion,
                recurso_tipo="DEMO",
                recurso_id=id_demo,
                detail="Solo puedes modificar tus propias demos PRIVADA; las demos de FABRICA son de solo lectura.",
            )
        return demo, vehiculo

    _deny(user, accion=accion, recurso_tipo="DEMO", recurso_id=id_demo, detail="Rol no autorizado.")
    return demo, vehiculo


def assert_demo_execute_access(
    user: CurrentUser,
    id_vehiculo: int,
    id_demo: int,
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    vehiculo = assert_vehicle_operational_access(
        user,
        id_vehiculo,
        accion="EJECUTAR_DEMO",
        allow_guest=True,
    )
    demo = get_demo_or_404(id_demo)
    if int(demo["id_vehiculo"]) != id_vehiculo:
        _deny(
            user,
            accion="EJECUTAR_DEMO",
            recurso_tipo="DEMO",
            recurso_id=id_demo,
            detail="La demo seleccionada no pertenece a este vehículo.",
            extra={"id_vehiculo": id_vehiculo},
        )
    if not bool(demo["activo"]):
        raise CodedHTTPException(
            400,
            "La demo seleccionada está inactiva.",
            code="DEMO_INACTIVA",
            extra={"id_demo": id_demo},
        )

    pasos = db_services.query_all(
        """
        SELECT dm.id_demo_movimiento, dm.orden,
               c.id_comando, c.nombre, c.codigo, c.codigo_fisico, c.duracion_ms, c.activo
          FROM demo_movimientos dm
          JOIN comandos c ON c.id_comando = dm.id_comando
         WHERE dm.id_demo = %s
         ORDER BY dm.orden ASC
        """,
        (id_demo,),
    )
    for paso in pasos:
        assert_command_and_base_active(
            paso,
            id_vehiculo,
            detail_override=f"La demo no puede ejecutarse porque el movimiento '{paso['nombre']}' está deshabilitado.",
        )

    if user.rol == "INVITADO":
        if demo["tipo"] != "FABRICA":
            _deny(
                user,
                accion="EJECUTAR_DEMO",
                recurso_tipo="DEMO",
                recurso_id=id_demo,
                detail="El rol INVITADO solo puede ejecutar demos de fábrica.",
                extra={"id_vehiculo": id_vehiculo},
            )
        restringido = db_services.query_one(
            """
            SELECT dm.id_demo_movimiento
              FROM demo_movimientos dm
              JOIN comandos c ON c.id_comando = dm.id_comando
             WHERE dm.id_demo = %s
               AND (c.activo = 0 OR (c.permitido_invitado = 0 AND c.codigo_fisico <> %s))
             LIMIT 1
            """,
            (id_demo, settings.DETENER_CODIGO_FISICO),
        )
        if restringido:
            _deny(
                user,
                accion="EJECUTAR_DEMO",
                recurso_tipo="DEMO",
                recurso_id=id_demo,
                detail="Esta demo incluye comandos no habilitados para sesiones de invitado.",
                extra={"id_vehiculo": id_vehiculo},
            )
    elif user.rol == "USUARIO":
        if demo["tipo"] == "PRIVADA" and int(demo.get("id_propietario") or 0) != user.id_usuario:
            _deny(
                user,
                accion="EJECUTAR_DEMO",
                recurso_tipo="DEMO",
                recurso_id=id_demo,
                detail="No tienes permiso para ejecutar una demo privada ajena.",
            )
    elif user.rol == "ADMIN":
        if demo["tipo"] == "PRIVADA":
            if not is_owned_unit(vehiculo) or not has_active_support(id_vehiculo, user.id_usuario):
                _deny(
                    user,
                    accion="EJECUTAR_DEMO",
                    recurso_tipo="DEMO",
                    recurso_id=id_demo,
                    detail="No puedes ejecutar demos privadas sin soporte vigente.",
                )
    return vehiculo, demo


def assert_command_belongs_to_demo_vehicle(
    user: CurrentUser,
    demo: Dict[str, Any],
    id_comando: int,
) -> Dict[str, Any]:
    """Verificación obligatoria previa a sp_agregar_movimiento_demo / sp_actualizar_movimiento_demo."""
    comando = get_comando_or_404(id_comando)
    if int(comando["id_vehiculo"]) != int(demo["id_vehiculo"]):
        _deny(
            user,
            accion="VALIDAR_COMANDO_DEMO",
            recurso_tipo="COMANDO",
            recurso_id=id_comando,
            detail="El comando seleccionado no pertenece al mismo vehículo que la demo.",
        )
    if not bool(comando["activo"]):
        raise HTTPException(status_code=400, detail="El comando seleccionado está inactivo.")
    return comando
