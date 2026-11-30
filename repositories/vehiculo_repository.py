from typing import Any, Dict, List, Optional

from repositories.base import BaseRepository


class VehiculoRepository(BaseRepository):
    """Repositorio concreto para la tabla `vehiculos` y su estado operativo/historial."""

    @property
    def tabla_principal(self) -> str:
        return "vehiculos"

    def obtener_por_id_sp(self, id_vehiculo: int) -> Optional[Dict[str, Any]]:
        rows = self._call_sp_read("sp_obtener_vehiculo", (id_vehiculo,))
        return rows[0] if rows else None

    def obtener_modelo_id(self, id_vehiculo: int) -> Optional[int]:
        row = self._query_one(
            "SELECT id_modelo FROM vehiculos WHERE id_vehiculo = %s LIMIT 1",
            (id_vehiculo,),
        )
        return row.get("id_modelo") if row else None

    def obtener_nombre(self, id_vehiculo: int) -> Optional[str]:
        row = self._query_one(
            "SELECT nombre FROM vehiculos WHERE id_vehiculo = %s LIMIT 1",
            (id_vehiculo,),
        )
        return row.get("nombre") if row else None

    def obtener_estado_basico(self, id_vehiculo: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            "SELECT id_vehiculo, activo, estado_comercial FROM vehiculos WHERE id_vehiculo = %s LIMIT 1",
            (id_vehiculo,),
        )

    def listar_activos_por_modelo(self, id_modelo: int) -> List[Dict[str, Any]]:
        return self._query_all(
            "SELECT id_vehiculo FROM vehiculos WHERE id_modelo = %s AND activo = 1",
            (id_modelo,),
        )

    def listar_por_propietario(self, id_propietario: int) -> List[Dict[str, Any]]:
        return self._query_all(
            """
            SELECT v.*, m.codigo_modelo, m.nombre_comercial,
                   EXISTS(
                       SELECT 1 FROM autorizaciones_soporte a
                        WHERE a.id_vehiculo = v.id_vehiculo
                          AND a.estado = 'ACTIVA'
                          AND a.fecha_expiracion > CURRENT_TIMESTAMP
                   ) AS soporte_activo,
                   EXISTS(
                       SELECT 1 FROM sesiones_invitado s
                        WHERE s.vehiculo_activo_lock = v.id_vehiculo
                          AND s.estado = 'ACTIVA'
                          AND s.fecha_expiracion > CURRENT_TIMESTAMP
                   ) AS sesion_invitado_activa
              FROM vehiculos v
         LEFT JOIN modelos m ON m.id_modelo = v.id_modelo
             WHERE v.id_propietario = %s AND v.activo = 1
             ORDER BY v.id_vehiculo ASC
            """,
            (id_propietario,),
        )

    def listar_admin(
        self,
        *,
        id_admin: int,
        estado_comercial: Optional[str] = None,
        id_modelo: Optional[int] = None,
        solo_activos: Optional[bool] = None,
    ) -> List[Dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if estado_comercial:
            clauses.append("v.estado_comercial = %s")
            params.append(estado_comercial.upper())
        if id_modelo is not None:
            clauses.append("v.id_modelo = %s")
            params.append(id_modelo)
        if solo_activos is True:
            clauses.append("v.activo = 1")
        elif solo_activos is False:
            clauses.append("v.activo = 0")

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return self._query_all(
            f"""
            SELECT v.*, m.codigo_modelo, m.nombre_comercial,
                   u.nombre AS propietario_nombre, u.correo AS propietario_correo,
                   EXISTS(
                       SELECT 1 FROM autorizaciones_soporte a
                        WHERE a.id_vehiculo = v.id_vehiculo
                          AND a.estado = 'ACTIVA'
                          AND a.fecha_expiracion > CURRENT_TIMESTAMP
                          AND (a.id_admin_autorizado IS NULL OR a.id_admin_autorizado = %s)
                   ) AS soporte_activo
              FROM vehiculos v
         LEFT JOIN modelos m ON m.id_modelo = v.id_modelo
         LEFT JOIN usuarios u ON u.id_usuario = v.id_propietario
              {where_sql}
             ORDER BY v.id_vehiculo ASC
            """,
            tuple([id_admin] + params),
        )

    def crear_con_capacidades(
        self,
        *,
        nombre: str,
        modelo_texto: Optional[str],
        descripcion: Optional[str],
        microcontrolador: Optional[str],
        id_modelo: Optional[int],
        numero_serie: Optional[str],
        estado_comercial: str,
    ) -> tuple[Optional[int], int]:
        comandos_clonados = 0
        nuevo_id: Optional[int] = None
        with self._transaction(dictionary=True) as (_conn, cursor):
            cursor.callproc(
                "sp_crear_vehiculo",
                (nombre, modelo_texto, descripcion, microcontrolador),
            )
            for res in cursor.stored_results():
                rows = res.fetchall()
                if rows:
                    first_row = rows[0]
                    nuevo_id = int(
                        first_row["id_vehiculo"] if isinstance(first_row, dict) else first_row[0]
                    )

            cursor.execute(
                """
                UPDATE vehiculos
                   SET id_modelo = %s,
                       numero_serie = %s,
                       estado_comercial = %s
                 WHERE id_vehiculo = %s
                """,
                (id_modelo, numero_serie, estado_comercial, nuevo_id),
            )

            if id_modelo is not None and nuevo_id is not None:
                cursor.execute(
                    """
                    SELECT codigo_fisico, nombre_base, descripcion, permitido_invitado_default
                      FROM modelo_capacidades
                     WHERE id_modelo = %s AND activo = 1
                     ORDER BY codigo_fisico ASC
                    """,
                    (id_modelo,),
                )
                capacidades = cursor.fetchall()
                for cap in capacidades:
                    cf = int(cap["codigo_fisico"])
                    cursor.execute(
                        """
                        INSERT INTO comandos
                            (id_vehiculo, nombre, codigo, descripcion, activo, codigo_fisico, duracion_ms, permitido_invitado)
                        VALUES (%s, %s, %s, %s, 1, %s, NULL, %s)
                        """,
                        (
                            nuevo_id,
                            cap["nombre_base"],
                            cf,
                            cap["descripcion"],
                            cf,
                            1 if cap["permitido_invitado_default"] else 0,
                        ),
                    )
                    comandos_clonados += 1
        return nuevo_id, comandos_clonados

    def actualizar_con_sp(
        self,
        *,
        id_vehiculo: int,
        nombre: str,
        modelo_texto: Optional[str],
        descripcion: Optional[str],
        microcontrolador: Optional[str],
        activo: bool,
        id_modelo: Optional[int],
        numero_serie: Optional[str],
        estado_comercial: str,
    ) -> None:
        with self._transaction(dictionary=False) as (_conn, cursor):
            cursor.callproc(
                "sp_actualizar_vehiculo",
                (
                    id_vehiculo,
                    nombre,
                    modelo_texto,
                    descripcion,
                    microcontrolador,
                    1 if activo else 0,
                ),
            )
            for res in cursor.stored_results():
                res.fetchall()

            cursor.execute(
                """
                UPDATE vehiculos
                   SET id_modelo = %s,
                       numero_serie = %s,
                       estado_comercial = %s
                 WHERE id_vehiculo = %s
                """,
                (id_modelo, numero_serie, estado_comercial, id_vehiculo),
            )

    def eliminar_sp(self, id_vehiculo: int) -> Optional[Dict[str, Any]]:
        return self._call_sp_write_row("sp_eliminar_vehiculo", (id_vehiculo,))

    def asignar_propietario_sp(
        self,
        *,
        id_vehiculo: int,
        id_nuevo_propietario: Optional[int],
        estado_objetivo: Optional[str],
        id_admin: int,
        motivo: Optional[str],
    ) -> Any:
        return self._call_sp_write(
            "sp_asignar_propietario_vehiculo",
            (id_vehiculo, id_nuevo_propietario, estado_objetivo, id_admin, motivo),
        )

    def actualizar_estado_comercial(
        self,
        *,
        id_vehiculo: int,
        id_propietario: int,
        nuevo_estado: str,
    ) -> int:
        _, affected = self._execute_write(
            "UPDATE vehiculos SET estado_comercial = %s WHERE id_vehiculo = %s AND id_propietario = %s",
            (nuevo_estado, id_vehiculo, id_propietario),
        )
        return affected

    def obtener_historial_propietarios(self, id_vehiculo: int) -> List[Dict[str, Any]]:
        return self._query_all(
            """
            SELECT h.id_asignacion, h.id_vehiculo,
                   h.id_usuario_anterior, ua.nombre AS nombre_anterior, ua.correo AS correo_anterior,
                   h.id_usuario_nuevo, un.nombre AS nombre_nuevo, un.correo AS correo_nuevo,
                   h.asignado_por, up.nombre AS asignado_por_nombre,
                   h.motivo, h.fecha_asignacion
              FROM vehiculo_propietarios_historial h
         LEFT JOIN usuarios ua ON ua.id_usuario = h.id_usuario_anterior
         LEFT JOIN usuarios un ON un.id_usuario = h.id_usuario_nuevo
         LEFT JOIN usuarios up ON up.id_usuario = h.asignado_por
             WHERE h.id_vehiculo = %s
             ORDER BY h.fecha_asignacion DESC, h.id_asignacion DESC
            """,
            (id_vehiculo,),
        )

    def obtener_estado_sp(self, id_vehiculo: int) -> List[Dict[str, Any]]:
        return self._call_sp_read("sp_obtener_estado", (id_vehiculo,))

    def obtener_estado_comando_actual(self, id_vehiculo: int) -> Optional[Dict[str, Any]]:
        return self._query_one(
            """
            SELECT e.id_comando, c.codigo_fisico
              FROM estado_vehiculo e
              JOIN comandos c ON c.id_comando = e.id_comando
             WHERE e.id_vehiculo = %s
             LIMIT 1
            """,
            (id_vehiculo,),
        )

    def obtener_historial_limitado(self, id_vehiculo: int) -> List[Dict[str, Any]]:
        resultados = self._call_sp_read("sp_obtener_historial", (id_vehiculo,))
        return resultados[:10]

    def procesar_movimiento_individual(
        self,
        id_vehiculo: int,
        id_comando: int,
        *,
        conectado: bool = False,
        origen: str = "API_POST",
    ) -> int:
        with self._transaction(dictionary=False) as (_conn, cursor):
            cursor.callproc("sp_actualizar_estado", [id_vehiculo, id_comando, bool(conectado)])
            for res in cursor.stored_results():
                res.fetchall()

            cursor.callproc("sp_registrar_historial", [id_vehiculo, id_comando, origen])
            for res in cursor.stored_results():
                res.fetchall()

            cursor.execute("SELECT LAST_INSERT_ID()")
            row = cursor.fetchone()
            return int(row[0]) if row and row[0] else 0

    def actualizar_estado_simple(
        self,
        id_vehiculo: int,
        id_comando: int,
        *,
        conectado: bool = False,
    ) -> None:
        conn = self._get_connection()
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

    def actualizar_conectado_dispositivo(self, id_vehiculo: int, conectado: bool) -> None:
        self._execute_write(
            """
            INSERT INTO estado_vehiculo (id_vehiculo, id_comando, conectado)
            VALUES (%s, NULL, %s)
            ON DUPLICATE KEY UPDATE
                conectado = VALUES(conectado),
                fecha_actualizacion = CURRENT_TIMESTAMP
            """,
            (id_vehiculo, 1 if conectado else 0),
        )
