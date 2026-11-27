from dataclasses import dataclass
from datetime import datetime
import json
from typing import Dict, List, Optional, Set

from fastapi import WebSocket


@dataclass
class BrowserConnection:
    websocket: WebSocket
    id_vehiculo: int
    id_usuario: int
    rol: str
    id_sesion_invitado: Optional[int] = None
    identificador_invitado: Optional[str] = None


class ConnectionManager:
    """
    Gestiona por separado los canales WebSocket de navegadores (`_operadores`)
    y dispositivos físicos ESP8266 (`_dispositivos`), encapsulando el estado en memoria.
    """

    def __init__(self) -> None:
        self._operadores: Dict[int, List[BrowserConnection]] = {}
        self._dispositivos: Dict[int, List[WebSocket]] = {}

    @property
    def browser_connections(self) -> Dict[int, List[BrowserConnection]]:
        """Acceso controlado retrocompatible al mapa de conexiones de navegadores."""
        return self._operadores

    @property
    def device_connections(self) -> Dict[int, List[WebSocket]]:
        """Acceso controlado retrocompatible al mapa de dispositivos ESP8266 conectados."""
        return self._dispositivos

    # ------------------------------------------------------------------
    # Navegadores (/ws/vehiculo/{id_vehiculo})
    # ------------------------------------------------------------------
    async def connect_browser(
        self,
        websocket: WebSocket,
        *,
        id_vehiculo: int,
        id_usuario: int,
        rol: str,
        id_sesion_invitado: Optional[int] = None,
        identificador_invitado: Optional[str] = None,
    ) -> BrowserConnection:
        await websocket.accept()
        client = BrowserConnection(
            websocket=websocket,
            id_vehiculo=id_vehiculo,
            id_usuario=id_usuario,
            rol=rol,
            id_sesion_invitado=id_sesion_invitado,
            identificador_invitado=identificador_invitado,
        )
        self._operadores.setdefault(id_vehiculo, []).append(client)
        return client

    def disconnect_browser(self, websocket: WebSocket, id_vehiculo: int) -> Optional[BrowserConnection]:
        conns = self._operadores.get(id_vehiculo)
        if not conns:
            return None
        removed: Optional[BrowserConnection] = None
        remaining: List[BrowserConnection] = []
        for c in conns:
            if c.websocket is websocket and removed is None:
                removed = c
            else:
                remaining.append(c)
        if remaining:
            self._operadores[id_vehiculo] = remaining
        else:
            self._operadores.pop(id_vehiculo, None)
        return removed

    def has_other_guest_socket(self, id_vehiculo: int, id_sesion_invitado: int) -> bool:
        for c in self._operadores.get(id_vehiculo, []):
            if c.id_sesion_invitado == id_sesion_invitado:
                return True
        return False

    async def close_guest_sockets(
        self,
        id_vehiculo: int,
        id_sesion_invitado: int,
        *,
        code: int = 4401,
        reason: str = "Sesión de invitado finalizada",
    ) -> None:
        conns = list(self._operadores.get(id_vehiculo, []))
        for c in conns:
            if c.id_sesion_invitado == id_sesion_invitado:
                self.disconnect_browser(c.websocket, id_vehiculo)
                try:
                    await c.websocket.close(code=code, reason=reason[:120])
                except Exception:
                    pass

    async def close_matching_browsers(
        self,
        *,
        id_vehiculo: Optional[int] = None,
        id_usuario: Optional[int] = None,
        roles: Optional[Set[str]] = None,
        exclude_user_id: Optional[int] = None,
        code: int = 4403,
        error_code: Optional[str] = None,
        reason: str = "Acceso revocado",
    ) -> List[int]:
        """Desconecta en vivo navegadores que perdieron permisos y devuelve los id_vehiculo afectados."""
        target_vids = (
            [id_vehiculo] if id_vehiculo is not None else list(self._operadores.keys())
        )
        affected: List[int] = []
        now_iso = datetime.now().isoformat()

        for vid in target_vids:
            for c in list(self._operadores.get(vid, [])):
                if id_usuario is not None and c.id_usuario != id_usuario:
                    continue
                if roles is not None and c.rol not in roles:
                    continue
                if exclude_user_id is not None and c.id_usuario == exclude_user_id:
                    continue

                self.disconnect_browser(c.websocket, vid)
                if vid not in affected:
                    affected.append(vid)
                try:
                    await c.websocket.send_text(
                        json.dumps(
                            {
                                "evento": "ACCESO_REVOCADO",
                                "code": code,
                                "error_code": error_code or str(code),
                                "motivo": reason,
                                "id_vehiculo": vid,
                                "timestamp": now_iso,
                            },
                            ensure_ascii=False,
                        )
                    )
                except Exception:
                    pass
                try:
                    await c.websocket.close(code=code, reason=reason[:120])
                except Exception:
                    pass

        return affected

    async def broadcast_comandos_actualizados(
        self,
        id_vehiculo: int,
        comandos: List[dict],
        *,
        detener_codigo_fisico: int = 12,
        motivo: str = "",
    ) -> None:
        """Envía a los operadores conectados la lista actualizada de comandos (filtrada para INVITADO)."""
        conns = list(self._operadores.get(id_vehiculo, []))
        if not conns:
            return

        now_iso = datetime.now().isoformat()
        inactive_bases = {
            int(c.get("codigo_fisico") or c.get("codigo") or 0)
            for c in (comandos or [])
            if (c.get("duracion_ms") is None or int(c.get("duracion_ms") or 0) == 0)
            and not bool(c.get("activo"))
            and int(c.get("codigo_fisico") or c.get("codigo") or 0) != detener_codigo_fisico
        }
        annotated_cmds = []
        for c in comandos or []:
            cf = int(c.get("codigo_fisico") or c.get("codigo") or 0)
            item = dict(c)
            if "capacidad_activa" not in item:
                item["capacidad_activa"] = True
            if "base_activa" not in item:
                item["base_activa"] = (cf == detener_codigo_fisico) or (
                    bool(item["capacidad_activa"]) and (cf not in inactive_bases)
                )
            annotated_cmds.append(item)

        full_payload = json.dumps(
            {
                "evento": "COMANDOS_ACTUALIZADOS",
                "id_vehiculo": id_vehiculo,
                "comandos": annotated_cmds,
                "motivo": motivo,
                "timestamp": now_iso,
            },
            default=str,
            ensure_ascii=False,
        )
        guest_cmds = [
            c
            for c in annotated_cmds
            if bool(c.get("permitido_invitado"))
            or int(c.get("codigo_fisico") or c.get("codigo") or 0) == detener_codigo_fisico
        ]
        guest_payload = json.dumps(
            {
                "evento": "COMANDOS_ACTUALIZADOS",
                "id_vehiculo": id_vehiculo,
                "comandos": guest_cmds,
                "motivo": motivo,
                "timestamp": now_iso,
            },
            default=str,
            ensure_ascii=False,
        )

        dead_browsers: List[WebSocket] = []
        for client in conns:
            msg = guest_payload if client.rol == "INVITADO" else full_payload
            try:
                await client.websocket.send_text(msg)
            except Exception:
                dead_browsers.append(client.websocket)
        for ws in dead_browsers:
            self.disconnect_browser(ws, id_vehiculo)

    async def broadcast_demos_actualizadas(self, id_vehiculo: int, *, motivo: str = "") -> None:
        await self.broadcast_to_vehiculo(
            id_vehiculo,
            {
                "evento": "DEMOS_ACTUALIZADAS",
                "id_vehiculo": id_vehiculo,
                "motivo": motivo,
                "timestamp": datetime.now().isoformat(),
            },
            include_devices=False,
            include_browsers=True,
        )

    # ------------------------------------------------------------------
    # Dispositivos físicos ESP8266 (/ws/dispositivo/{id_vehiculo})
    # ------------------------------------------------------------------
    async def connect_device(self, websocket: WebSocket, id_vehiculo: int) -> None:
        await websocket.accept()
        self._dispositivos.setdefault(id_vehiculo, []).append(websocket)

    def disconnect_device(self, websocket: WebSocket, id_vehiculo: int) -> bool:
        conns = self._dispositivos.get(id_vehiculo)
        if not conns:
            return False
        remaining = [ws for ws in conns if ws is not websocket]
        if remaining:
            self._dispositivos[id_vehiculo] = remaining
            return True
        self._dispositivos.pop(id_vehiculo, None)
        return False

    def is_device_connected(self, id_vehiculo: int) -> bool:
        return bool(self._dispositivos.get(id_vehiculo))

    def browser_count(self, id_vehiculo: int) -> int:
        return len(self._operadores.get(id_vehiculo, []))

    # ------------------------------------------------------------------
    # Broadcast tolerante a desconexiones
    # ------------------------------------------------------------------
    async def broadcast_to_vehiculo(
        self,
        id_vehiculo: int,
        message: dict,
        *,
        include_devices: bool = True,
        include_browsers: bool = True,
    ) -> None:
        payload_text = json.dumps(message, default=str, ensure_ascii=False)

        if include_devices:
            dead_devices: List[WebSocket] = []
            for ws in list(self._dispositivos.get(id_vehiculo, [])):
                try:
                    await ws.send_text(payload_text)
                except Exception:
                    dead_devices.append(ws)
            for ws in dead_devices:
                self.disconnect_device(ws, id_vehiculo)

        if include_browsers:
            dead_browsers: List[WebSocket] = []
            for client in list(self._operadores.get(id_vehiculo, [])):
                try:
                    await client.websocket.send_text(payload_text)
                except Exception:
                    dead_browsers.append(client.websocket)
            for ws in dead_browsers:
                self.disconnect_browser(ws, id_vehiculo)


manager = ConnectionManager()
