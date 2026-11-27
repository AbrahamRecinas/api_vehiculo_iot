from controllers.websocket_controller import WebSocketController
from services.demo_service import cancelar_demo_si_activa, demo_service, ejecutar_secuencia_demo

controller = WebSocketController()
router = controller.router
demos_activas = demo_service.demos_activas

__all__ = [
    "cancelar_demo_si_activa",
    "controller",
    "demos_activas",
    "ejecutar_secuencia_demo",
    "router",
]
