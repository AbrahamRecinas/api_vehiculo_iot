from typing import Any, Dict, List, Optional
from fastapi import HTTPException
import mysql.connector

from database import get_db_connection


def translate_mysql_error(exc: Exception, *, sqlstate_45000_status: int = 400) -> HTTPException:
    if isinstance(exc, HTTPException):
        return exc

    if isinstance(exc, mysql.connector.Error):
        errno = getattr(exc, "errno", None)
        sqlstate = getattr(exc, "sqlstate", None)
        raw_msg = getattr(exc, "msg", None) or str(exc)

        if errno == 1062:
            lower = raw_msg.lower()
            if "uq_sesion_activa_por_vehiculo" in lower:
                return HTTPException(
                    status_code=409,
                    detail="La unidad ya tiene una sesión de invitado activa en este momento.",
                )
            if "uq_demo_orden" in lower:
                return HTTPException(
                    status_code=409,
                    detail="Ya existe un paso con ese orden en la demo.",
                )
            if "uq_usuario_correo" in lower:
                return HTTPException(
                    status_code=409,
                    detail="El correo electrónico ya está registrado.",
                )
            if "uq_vehiculo_numero_serie" in lower:
                return HTTPException(
                    status_code=409,
                    detail="El número de serie del vehículo ya está registrado.",
                )
            if "uq_modelo_codigo" in lower or "uq_modelo_nombre" in lower:
                return HTTPException(
                    status_code=409,
                    detail="El código o nombre comercial del modelo ya existe.",
                )
            if "uq_comando_codigo" in lower or "uq_comando_nombre" in lower:
                return HTTPException(
                    status_code=409,
                    detail="Ya existe un comando con ese código o nombre en esta unidad.",
                )
            if "uq_modelo_codigo_fisico" in lower:
                return HTTPException(
                    status_code=409,
                    detail="Ya existe una capacidad registrada con ese código físico en el modelo.",
                )
            return HTTPException(status_code=409, detail="Conflicto de unicidad en la base de datos.")

        if sqlstate == "45000" or errno == 1644:
            return HTTPException(status_code=sqlstate_45000_status, detail=raw_msg)

        if errno == 1451:
            lower = raw_msg.lower()
            if "fk_mov_comando" in lower or "demo_movimientos" in lower:
                return HTTPException(
                    status_code=409,
                    detail="No se puede eliminar este comando porque está siendo utilizado en los pasos de una demo.",
                )
            return HTTPException(
                status_code=409,
                detail="No es posible eliminar el recurso porque tiene registros asociados.",
            )

        if errno == 1452:
            return HTTPException(
                status_code=400,
                detail="Referencia inválida: el recurso relacionado no existe.",
            )

        if errno == 3819:
            return HTTPException(
                status_code=422,
                detail="Los datos no cumplen las restricciones de validación de la base de datos.",
            )

    return HTTPException(status_code=500, detail="Error interno al operar con la base de datos.")


def query_all(sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(sql, params)
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()


def query_one(sql: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(sql, params)
        return cursor.fetchone()
    finally:
        cursor.close()
        conn.close()


def execute_write(sql: str, params: tuple = ()) -> tuple[int, int]:
    """Ejecuta INSERT/UPDATE/DELETE parametrizado. Retorna (lastrowid, rowcount)."""
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(sql, params)
        last_id = cursor.lastrowid
        affected = cursor.rowcount
        conn.commit()
        return last_id, affected
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()


def ejecutar_sp_lectura(sp_name: str, params: tuple = ()) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.callproc(sp_name, params)
        resultados: List[Dict[str, Any]] = []
        for result in cursor.stored_results():
            resultados.extend(result.fetchall())
        return resultados
    finally:
        cursor.close()
        conn.close()


def ejecutar_sp_escritura(sp_name: str, params: tuple = ()) -> Any:
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.callproc(sp_name, params)
        inserted_id = None
        for result in cursor.stored_results():
            rows = result.fetchall()
            if rows:
                primera_fila = list(rows[0])
                inserted_id = primera_fila[0]
        conn.commit()
        return inserted_id
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()


def ejecutar_sp_escritura_fila(sp_name: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.callproc(sp_name, params)
        primera_fila: Optional[Dict[str, Any]] = None
        for result in cursor.stored_results():
            rows = result.fetchall()
            if rows and primera_fila is None:
                primera_fila = rows[0]
        conn.commit()
        return primera_fila
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()


def obtener_historial_limitado(id_vehiculo: int) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.callproc("sp_obtener_historial", [id_vehiculo])
        resultados: List[Dict[str, Any]] = []
        for result in cursor.stored_results():
            resultados.extend(result.fetchall())
        # Regla de negocio: devolver únicamente los 10 más recientes
        return resultados[:10]
    finally:
        cursor.close()
        conn.close()


def procesar_movimiento_individual(
    id_vehiculo: int,
    id_comando: int,
    *,
    conectado: bool = False,
    origen: str = "API_POST",
) -> int:
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        conn.start_transaction()
        cursor.callproc("sp_actualizar_estado", [id_vehiculo, id_comando, bool(conectado)])
        for res in cursor.stored_results():
            res.fetchall()

        cursor.callproc("sp_registrar_historial", [id_vehiculo, id_comando, origen])
        for res in cursor.stored_results():
            res.fetchall()

        cursor.execute("SELECT LAST_INSERT_ID()")
        row = cursor.fetchone()
        id_historial = int(row[0]) if row and row[0] else 0

        conn.commit()
        return id_historial
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()


def obtener_movimientos_demo(id_demo: int) -> List[Dict[str, Any]]:
    return ejecutar_sp_lectura("sp_obtener_movimientos_demo", (id_demo,))


def actualizar_estado_simple(
    id_vehiculo: int,
    id_comando: int,
    *,
    conectado: bool = False,
) -> None:
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.callproc("sp_actualizar_estado", [id_vehiculo, id_comando, bool(conectado)])
        for res in cursor.stored_results():
            res.fetchall()
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()


def actualizar_conectado_dispositivo(id_vehiculo: int, conectado: bool) -> None:
    """Actualiza el flag real `conectado` del dispositivo físico sin sobrescribir `id_comando`."""
    sql = """
        INSERT INTO estado_vehiculo (id_vehiculo, id_comando, conectado)
        VALUES (%s, NULL, %s)
        ON DUPLICATE KEY UPDATE
            conectado = VALUES(conectado),
            fecha_actualizacion = CURRENT_TIMESTAMP
    """
    execute_write(sql, (id_vehiculo, 1 if conectado else 0))


def obtener_comando_detener(id_vehiculo: int) -> Optional[Dict[str, Any]]:
    row = query_one(
        """
        SELECT id_comando, id_vehiculo, nombre, codigo, codigo_fisico, duracion_ms, activo
          FROM comandos
         WHERE id_vehiculo = %s
           AND codigo_fisico = 12
           AND activo = 1
         ORDER BY (duracion_ms IS NULL) DESC, id_comando ASC
         LIMIT 1
        """,
        (id_vehiculo,),
    )
    if row:
        return row
    return query_one(
        """
        SELECT id_comando, id_vehiculo, nombre, codigo, codigo_fisico, duracion_ms, activo
          FROM comandos
         WHERE id_vehiculo = %s
           AND codigo = 12
         ORDER BY id_comando ASC
         LIMIT 1
        """,
        (id_vehiculo,),
    )


def reordenar_movimientos_demo(id_demo: int, orden_ids: List[int]) -> List[Dict[str, Any]]:
    """
    Reordena atómicamente los pasos de una demo evitando colisiones en `uq_demo_orden`
    y respetando `CHECK (orden > 0)` mediante un desplazamiento positivo temporal (+10000).
    """
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        conn.start_transaction()
        cursor.execute(
            "SELECT id_demo_movimiento FROM demo_movimientos WHERE id_demo = %s FOR UPDATE",
            (id_demo,),
        )
        existentes = [int(r["id_demo_movimiento"]) for r in cursor.fetchall()]
        if not existentes:
            conn.rollback()
            raise HTTPException(status_code=404, detail="La demo no tiene movimientos registrados.")

        if set(orden_ids) != set(existentes) or len(orden_ids) != len(existentes):
            conn.rollback()
            raise HTTPException(
                status_code=400,
                detail="La lista orden_ids debe incluir exactamente todos los pasos actuales de la demo.",
            )

        # Desplazamiento positivo temporal (+10000) para cumplir CHECK (orden > 0) y liberar 1..N
        cursor.execute(
            "UPDATE demo_movimientos SET orden = orden + 10000 WHERE id_demo = %s",
            (id_demo,),
        )

        for nuevo_orden, id_mov in enumerate(orden_ids, start=1):
            cursor.execute(
                "UPDATE demo_movimientos SET orden = %s WHERE id_demo_movimiento = %s AND id_demo = %s",
                (nuevo_orden, id_mov, id_demo),
            )

        conn.commit()
    except HTTPException:
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()

    return obtener_movimientos_demo(id_demo)
