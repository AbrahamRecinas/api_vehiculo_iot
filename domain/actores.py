from abc import ABC, abstractmethod
from typing import Any, Optional


class ActorOperacion(ABC):
    """
    Entidad abstracta que encapsula el contexto de identidad y las políticas
    polimórficas de autorización según el rol del actor en la plataforma IoT.
    """

    def __init__(self, user: Any) -> None:
        self._user = user

    @property
    def id_usuario(self) -> int:
        return int(self._user.id_usuario)

    @property
    def rol(self) -> str:
        return str(self._user.rol)

    @property
    def nombre(self) -> str:
        return str(self._user.nombre)

    @property
    def correo(self) -> str:
        return str(self._user.correo)

    @property
    def id_sesion_invitado(self) -> Optional[int]:
        return getattr(self._user, "id_sesion_invitado", None)

    @property
    def id_vehiculo_invitado(self) -> Optional[int]:
        return getattr(self._user, "id_vehiculo_invitado", None)

    @property
    def identificador_invitado(self) -> Optional[str]:
        return getattr(self._user, "identificador_invitado", None)

    @abstractmethod
    def puede_leer_unidad(
        self,
        vehiculo: dict[str, Any],
        *,
        sesion_invitado_activa: bool = False,
    ) -> bool:
        """Determina si el actor puede consultar los datos y catálogo de una unidad."""

    @abstractmethod
    def puede_operar_unidad(
        self,
        vehiculo: dict[str, Any],
        *,
        tiene_soporte: bool = False,
        sesion_invitado_activa: bool = False,
        allow_guest: bool = True,
    ) -> bool:
        """Determina si el actor puede controlar o abrir WebSocket sobre una unidad activa."""

    @abstractmethod
    def puede_gestionar_comando_base(self) -> bool:
        """Indica si el actor puede crear, editar o eliminar comandos físicos base."""

    @abstractmethod
    def puede_crear_demo_tipo(self, tipo: str) -> bool:
        """Indica si el actor puede crear una demo del tipo indicado (`FABRICA` o `PRIVADA`)."""

    @abstractmethod
    def obtener_origen_comando(self, *, via_ws: bool = False) -> str:
        """Devuelve la etiqueta `origen` persistida en `historial_comandos` y tramas WSS."""

    @abstractmethod
    def obtener_identificador_auditoria(self) -> dict[str, Any]:
        """Devuelve metadatos adicionales del actor para trazabilidad en `auditoria`."""


class AdminActor(ActorOperacion):
    """Administrador: gestiona flota sin propietario y unidades vendidas únicamente con soporte activo."""

    def puede_leer_unidad(
        self,
        vehiculo: dict[str, Any],
        *,
        sesion_invitado_activa: bool = False,
    ) -> bool:
        return True

    def puede_operar_unidad(
        self,
        vehiculo: dict[str, Any],
        *,
        tiene_soporte: bool = False,
        sesion_invitado_activa: bool = False,
        allow_guest: bool = True,
    ) -> bool:
        unidad_inactiva = (not bool(vehiculo.get("activo"))) or vehiculo.get("estado_comercial") == "INACTIVO"
        if unidad_inactiva:
            return False
        es_propia_cliente = vehiculo.get("estado_comercial") == "VENDIDO" or vehiculo.get("id_propietario") is not None
        if es_propia_cliente:
            return bool(tiene_soporte)
        return True

    def puede_gestionar_comando_base(self) -> bool:
        return True

    def puede_crear_demo_tipo(self, tipo: str) -> bool:
        return tipo == "FABRICA"

    def obtener_origen_comando(self, *, via_ws: bool = False) -> str:
        return "API_POST"

    def obtener_identificador_auditoria(self) -> dict[str, Any]:
        return {"rol": "ADMIN", "id_usuario": self.id_usuario}


class PropietarioActor(ActorOperacion):
    """Cliente comprador/tienda (`USUARIO`): solo opera sus unidades propias y demos privadas."""

    def puede_leer_unidad(
        self,
        vehiculo: dict[str, Any],
        *,
        sesion_invitado_activa: bool = False,
    ) -> bool:
        return int(vehiculo.get("id_propietario") or 0) == self.id_usuario and bool(vehiculo.get("activo"))

    def puede_operar_unidad(
        self,
        vehiculo: dict[str, Any],
        *,
        tiene_soporte: bool = False,
        sesion_invitado_activa: bool = False,
        allow_guest: bool = True,
    ) -> bool:
        unidad_inactiva = (not bool(vehiculo.get("activo"))) or vehiculo.get("estado_comercial") == "INACTIVO"
        if unidad_inactiva:
            return False
        return int(vehiculo.get("id_propietario") or 0) == self.id_usuario

    def puede_gestionar_comando_base(self) -> bool:
        return False

    def puede_crear_demo_tipo(self, tipo: str) -> bool:
        return tipo == "PRIVADA"

    def obtener_origen_comando(self, *, via_ws: bool = False) -> str:
        return "API_POST"

    def obtener_identificador_auditoria(self) -> dict[str, Any]:
        return {"rol": "USUARIO", "id_usuario": self.id_usuario}


class InvitadoActor(ActorOperacion):
    """Operador invitado temporal: restringido a su reserva exclusiva en modo `EXHIBICION`."""

    def puede_leer_unidad(
        self,
        vehiculo: dict[str, Any],
        *,
        sesion_invitado_activa: bool = False,
    ) -> bool:
        return (
            self.id_vehiculo_invitado == int(vehiculo.get("id_vehiculo") or 0)
            and self.id_sesion_invitado is not None
            and bool(sesion_invitado_activa)
        )

    def puede_operar_unidad(
        self,
        vehiculo: dict[str, Any],
        *,
        tiene_soporte: bool = False,
        sesion_invitado_activa: bool = False,
        allow_guest: bool = True,
    ) -> bool:
        if not allow_guest:
            return False
        unidad_inactiva = (not bool(vehiculo.get("activo"))) or vehiculo.get("estado_comercial") == "INACTIVO"
        if unidad_inactiva:
            return False
        return (
            self.id_vehiculo_invitado == int(vehiculo.get("id_vehiculo") or 0)
            and self.id_sesion_invitado is not None
            and vehiculo.get("estado_comercial") == "EXHIBICION"
            and bool(sesion_invitado_activa)
        )

    def puede_gestionar_comando_base(self) -> bool:
        return False

    def puede_crear_demo_tipo(self, tipo: str) -> bool:
        return False

    def obtener_origen_comando(self, *, via_ws: bool = False) -> str:
        return "INVITADO"

    def obtener_identificador_auditoria(self) -> dict[str, Any]:
        info: dict[str, Any] = {}
        if self.id_sesion_invitado is not None:
            info["id_sesion"] = self.id_sesion_invitado
        if self.identificador_invitado is not None:
            info["identificador"] = self.identificador_invitado
        return info


class ActorFactory:
    """Fábrica polimórfica de actores de operación según el rol del usuario autenticado."""

    @classmethod
    def desde_usuario(cls, current_user: Any) -> ActorOperacion:
        rol = str(getattr(current_user, "rol", "")).upper()
        if rol == "ADMIN":
            return AdminActor(current_user)
        if rol == "USUARIO":
            return PropietarioActor(current_user)
        if rol == "INVITADO":
            return InvitadoActor(current_user)
        raise ValueError(f"Rol de actor no soportado: {rol}")
