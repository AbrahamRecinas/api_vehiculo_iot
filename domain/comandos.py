from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Optional

from core.config import settings
from core.exceptions import (
    AccesoDenegadoError,
    ComandoInactivoError,
    DetenerProtegidoError,
)


class ComandoBase(ABC):
    """
    Entidad abstracta de dominio que encapsula las reglas de seguridad, validación
    y construcción de tramas hardware de un comando del vehículo.
    """

    def __init__(
        self,
        *,
        id_comando: int,
        id_vehiculo: int,
        nombre: str,
        codigo_logico: int,
        codigo_fisico: int,
        activo: bool,
        permitido_invitado: bool,
        duracion_ms: Optional[int] = None,
        descripcion: Optional[str] = None,
    ) -> None:
        self._id_comando = int(id_comando)
        self._id_vehiculo = int(id_vehiculo)
        self._nombre = str(nombre)
        self._codigo_logico = int(codigo_logico)
        self._codigo_fisico = int(codigo_fisico)
        self._activo = bool(activo)
        self._permitido_invitado = bool(permitido_invitado)
        self._duracion_ms = int(duracion_ms) if duracion_ms is not None else None
        self._descripcion = descripcion

    @property
    def id_comando(self) -> int:
        return self._id_comando

    @property
    def id_vehiculo(self) -> int:
        return self._id_vehiculo

    @property
    def nombre(self) -> str:
        return self._nombre

    @property
    def codigo_logico(self) -> int:
        return self._codigo_logico

    @property
    def codigo_fisico(self) -> int:
        return self._codigo_fisico

    @property
    def activo(self) -> bool:
        return self._activo

    @property
    def permitido_invitado(self) -> bool:
        return self._permitido_invitado

    @property
    def duracion_ms(self) -> Optional[int]:
        return self._duracion_ms

    @property
    def descripcion(self) -> Optional[str]:
        return self._descripcion

    @abstractmethod
    def puede_desactivarse(self) -> bool:
        """Indica si el comando puede marcarse como inactivo."""

    @abstractmethod
    def puede_eliminarse(self) -> bool:
        """Indica si el comando puede eliminarse del catálogo del vehículo."""

    @abstractmethod
    def es_protegido_para_usuario(self) -> bool:
        """Indica si un usuario estándar tiene bloqueada su edición/eliminación directa."""

    @abstractmethod
    def validar_ejecucion(
        self,
        *,
        rol_actor: str,
        base_activa: bool = True,
        capacidad_activa: bool = True,
        nombre_base: Optional[str] = None,
        nombre_capacidad: Optional[str] = None,
        id_comando_base: Optional[int] = None,
        detail_override: Optional[str] = None,
    ) -> None:
        """Valida polimórficamente si el comando puede despacharse en este instante."""

    @abstractmethod
    def construir_trama_hardware(
        self,
        *,
        id_vehiculo: int,
        origen: str,
        id_historial: Optional[int] = None,
        timestamp: Optional[str] = None,
    ) -> dict[str, Any]:
        """Construye el payload congelado WebSocket para navegadores y ESP8266."""

    def validar_actualizacion(
        self,
        *,
        activo: bool,
        codigo_fisico: int,
        duracion_ms: Optional[int],
    ) -> None:
        """Reglas de modificación del comando (sobrescrito por ComandoEmergencia)."""
        return None


class ComandoEmergencia(ComandoBase):
    """Comando crítico DETENER (código físico 12 base): inmutable, indelebile y siempre ejecutable."""

    def puede_desactivarse(self) -> bool:
        return False

    def puede_eliminarse(self) -> bool:
        return False

    def es_protegido_para_usuario(self) -> bool:
        return True

    def validar_actualizacion(
        self,
        *,
        activo: bool,
        codigo_fisico: int,
        duracion_ms: Optional[int],
    ) -> None:
        if (
            (not activo)
            or codigo_fisico != settings.DETENER_CODIGO_FISICO
            or (duracion_ms is not None and duracion_ms > 0)
        ):
            raise DetenerProtegidoError(
                "El paro de emergencia (DETENER, código 12) no puede desactivarse por seguridad.",
                extra={"id_comando": self._id_comando},
            )

    def validar_ejecucion(
        self,
        *,
        rol_actor: str,
        base_activa: bool = True,
        capacidad_activa: bool = True,
        nombre_base: Optional[str] = None,
        nombre_capacidad: Optional[str] = None,
        id_comando_base: Optional[int] = None,
        detail_override: Optional[str] = None,
    ) -> None:
        # Regla absoluta de seguridad física: el freno de emergencia jamás se bloquea.
        return None

    def construir_trama_hardware(
        self,
        *,
        id_vehiculo: int,
        origen: str,
        id_historial: Optional[int] = None,
        timestamp: Optional[str] = None,
    ) -> dict[str, Any]:
        return {
            "tipo": "MOVIMIENTO_INDIVIDUAL",
            "evento": "MOVIMIENTO_INDIVIDUAL",
            "id_historial": id_historial or None,
            "id_vehiculo": id_vehiculo,
            "id_comando": self._id_comando,
            "codigo": settings.DETENER_CODIGO_FISICO,
            "codigo_fisico": settings.DETENER_CODIGO_FISICO,
            "codigo_logico": self._codigo_logico,
            "comando": self._nombre,
            "duracion_ms": 0,
            "origen": origen,
            "timestamp": timestamp or datetime.now().isoformat(),
        }


class ComandoContinuo(ComandoBase):
    """Comando físico base continuo (`duracion_ms` nulo, distinto de DETENER)."""

    def puede_desactivarse(self) -> bool:
        return True

    def puede_eliminarse(self) -> bool:
        return True

    def es_protegido_para_usuario(self) -> bool:
        return True

    def _validar_capacidad_y_estado_propio(
        self,
        *,
        capacidad_activa: bool,
        nombre_capacidad: Optional[str],
        detail_override: Optional[str],
    ) -> None:
        if not capacidad_activa:
            cap_name = nombre_capacidad or self._nombre or f"CMD {self._codigo_fisico}"
            raise ComandoInactivoError(
                detail_override or f"La capacidad física '{cap_name}' está deshabilitada en el modelo.",
                extra={
                    "id_comando": self._id_comando,
                    "codigo_fisico": self._codigo_fisico,
                    "comando": cap_name,
                    "origen": "MODELO_CAPACIDAD",
                },
            )
        if not self._activo:
            nombre_cmd = self._nombre or f"CMD {self._codigo_fisico}"
            raise ComandoInactivoError(
                detail_override or f"El movimiento '{nombre_cmd}' está deshabilitado por el administrador.",
                extra={
                    "id_comando": self._id_comando,
                    "codigo_fisico": self._codigo_fisico,
                    "comando": nombre_cmd,
                },
            )

    def _validar_permiso_invitado(self, rol_actor: str) -> None:
        if (
            rol_actor == "INVITADO"
            and not self._permitido_invitado
            and self._codigo_fisico != settings.DETENER_CODIGO_FISICO
        ):
            raise AccesoDenegadoError(
                "Este comando no está habilitado para sesiones de invitado.",
                code="COMANDO_NO_PERMITIDO_INVITADO",
                extra={"id_comando": self._id_comando},
            )

    def validar_ejecucion(
        self,
        *,
        rol_actor: str,
        base_activa: bool = True,
        capacidad_activa: bool = True,
        nombre_base: Optional[str] = None,
        nombre_capacidad: Optional[str] = None,
        id_comando_base: Optional[int] = None,
        detail_override: Optional[str] = None,
    ) -> None:
        self._validar_capacidad_y_estado_propio(
            capacidad_activa=capacidad_activa,
            nombre_capacidad=nombre_capacidad,
            detail_override=detail_override,
        )
        self._validar_permiso_invitado(rol_actor)

    def construir_trama_hardware(
        self,
        *,
        id_vehiculo: int,
        origen: str,
        id_historial: Optional[int] = None,
        timestamp: Optional[str] = None,
    ) -> dict[str, Any]:
        return {
            "tipo": "MOVIMIENTO_INDIVIDUAL",
            "evento": "MOVIMIENTO_INDIVIDUAL",
            "id_historial": id_historial or None,
            "id_vehiculo": id_vehiculo,
            "id_comando": self._id_comando,
            "codigo": self._codigo_fisico,
            "codigo_fisico": self._codigo_fisico,
            "codigo_logico": self._codigo_logico,
            "comando": self._nombre,
            "duracion_ms": 0,
            "origen": origen,
            "timestamp": timestamp or datetime.now().isoformat(),
        }


class ComandoTemporizado(ComandoContinuo):
    """Movimiento personalizado con duración acotada (`duracion_ms > 0`) asociado a un comando base."""

    def es_protegido_para_usuario(self) -> bool:
        return False

    def validar_ejecucion(
        self,
        *,
        rol_actor: str,
        base_activa: bool = True,
        capacidad_activa: bool = True,
        nombre_base: Optional[str] = None,
        nombre_capacidad: Optional[str] = None,
        id_comando_base: Optional[int] = None,
        detail_override: Optional[str] = None,
    ) -> None:
        # Para código físico 12 con duración, respetar seguridad física salvo que el comando mismo esté inactivo
        if self._codigo_fisico != settings.DETENER_CODIGO_FISICO:
            self._validar_capacidad_y_estado_propio(
                capacidad_activa=capacidad_activa,
                nombre_capacidad=nombre_capacidad,
                detail_override=detail_override,
            )
            if not base_activa:
                base_label = nombre_base or self._nombre or f"CMD {self._codigo_fisico}"
                extra_info: dict[str, Any] = {
                    "id_comando": self._id_comando,
                    "codigo_fisico": self._codigo_fisico,
                    "comando": base_label,
                }
                if id_comando_base is not None:
                    extra_info["id_comando_base"] = int(id_comando_base)
                raise ComandoInactivoError(
                    detail_override
                    or f"El movimiento base '{base_label}' está deshabilitado por el administrador.",
                    extra=extra_info,
                )
        self._validar_permiso_invitado(rol_actor)

    def construir_trama_hardware(
        self,
        *,
        id_vehiculo: int,
        origen: str,
        id_historial: Optional[int] = None,
        timestamp: Optional[str] = None,
    ) -> dict[str, Any]:
        return {
            "tipo": "MOVIMIENTO_INDIVIDUAL",
            "evento": "MOVIMIENTO_INDIVIDUAL",
            "id_historial": id_historial or None,
            "id_vehiculo": id_vehiculo,
            "id_comando": self._id_comando,
            "codigo": self._codigo_fisico,
            "codigo_fisico": self._codigo_fisico,
            "codigo_logico": self._codigo_logico,
            "comando": self._nombre,
            "duracion_ms": int(self._duracion_ms or 0),
            "origen": origen,
            "timestamp": timestamp or datetime.now().isoformat(),
        }


class ComandoFactory:
    """Fábrica polimórfica que instancia la subclase adecuada según los metadatos de RDS."""

    @classmethod
    def desde_registro(
        cls,
        row: dict[str, Any],
        *,
        detener_codigo_fisico: Optional[int] = None,
    ) -> ComandoBase:
        detener_cf = (
            detener_codigo_fisico
            if detener_codigo_fisico is not None
            else settings.DETENER_CODIGO_FISICO
        )
        cf = int(row.get("codigo_fisico") or row.get("codigo") or 0)
        codigo_log = int(row.get("codigo") or cf)
        duracion_raw = row.get("duracion_ms")
        duracion = int(duracion_raw) if duracion_raw is not None and int(duracion_raw) > 0 else None

        kwargs = {
            "id_comando": int(row["id_comando"]),
            "id_vehiculo": int(row.get("id_vehiculo") or 0),
            "nombre": str(row.get("nombre") or f"CMD {cf}"),
            "codigo_logico": codigo_log,
            "codigo_fisico": cf,
            "activo": bool(row.get("activo", True)),
            "permitido_invitado": bool(row.get("permitido_invitado", False)),
            "duracion_ms": duracion,
            "descripcion": row.get("descripcion"),
        }

        if duracion is not None:
            return ComandoTemporizado(**kwargs)
        if cf == detener_cf:
            return ComandoEmergencia(**kwargs)
        return ComandoContinuo(**kwargs)
