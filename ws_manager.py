from dataclasses import dataclass
from typing import Dict, List, Optional
import json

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
    """Gestiona por separado clientes WebSocket de navegador y dispositivos físicos (ESP8266)."""

    def __init__(self):
        self.browser_connections: Dict[int, List[BrowserConnection]] = {}
        self.device_connections: Dict[int, List[WebSocket]] = {}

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
        self.browser_connections.setdefault(id_vehiculo, []).append(client)
        return client

    def disconnect_browser(self, websocket: WebSocket, id_vehiculo: int) -> Optional[BrowserConnection]:
        conns = self.browser_connections.get(id_vehiculo)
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
            self.browser_connections[id_vehiculo] = remaining
        else:
            self.browser_connections.pop(id_vehiculo, None)
        return removed

    def has_other_guest_socket(self, id_vehiculo: int, id_sesion_invitado: int) -> bool:
        for c in self.browser_connections.get(id_vehiculo, []):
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
        conns = list(self.browser_connections.get(id_vehiculo, []))
        for c in conns:
            if c.id_sesion_invitado == id_sesion_invitado:
                self.disconnect_browser(c.websocket, id_vehiculo)
                try:
                    await c.websocket.close(code=code, reason=reason)
                except Exception:
                    pass

    # ------------------------------------------------------------------
    # Dispositivos físicos ESP8266 (/ws/dispositivo/{id_vehiculo})
    # ------------------------------------------------------------------
    async def connect_device(self, websocket: WebSocket, id_vehiculo: int) -> None:
        await websocket.accept()
        self.device_connections.setdefault(id_vehiculo, []).append(websocket)

    def disconnect_device(self, websocket: WebSocket, id_vehiculo: int) -> bool:
        conns = self.device_connections.get(id_vehiculo)
        if not conns:
            return False
        remaining = [ws for ws in conns if ws is not websocket]
        if remaining:
            self.device_connections[id_vehiculo] = remaining
            return True
        self.device_connections.pop(id_vehiculo, None)
        return False

    def is_device_connected(self, id_vehiculo: int) -> bool:
        return bool(self.device_connections.get(id_vehiculo))

    def browser_count(self, id_vehiculo: int) -> int:
        return len(self.browser_connections.get(id_vehiculo, []))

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
            for ws in list(self.device_connections.get(id_vehiculo, [])):
                try:
                    await ws.send_text(payload_text)
                except Exception:
                    dead_devices.append(ws)
            for ws in dead_devices:
                self.disconnect_device(ws, id_vehiculo)

        if include_browsers:
            dead_browsers: List[WebSocket] = []
            for client in list(self.browser_connections.get(id_vehiculo, [])):
                try:
                    await client.websocket.send_text(payload_text)
                except Exception:
                    dead_browsers.append(client.websocket)
            for ws in dead_browsers:
                self.disconnect_browser(ws, id_vehiculo)


manager = ConnectionManager()
