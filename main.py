import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from core.config import settings
from core.exceptions import CodedHTTPException
from routers import (
    api_auditoria,
    api_auth,
    api_health,
    api_invitados,
    api_modelos,
    api_soporte,
    api_usuarios,
    api_vehiculos,
    ws_rutas,
)
from services.invitado_service import expirar_sesiones_vencidas_loop


@asynccontextmanager
async def lifespan(app: FastAPI):
    watcher_task = asyncio.create_task(expirar_sesiones_vencidas_loop())
    try:
        yield
    finally:
        watcher_task.cancel()
        try:
            await watcher_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="API Vehículo IoT — Fase 4.3",
    description=(
        "API modular para Control, Monitoreo y Administración de la Grúa RC IoT "
        "(FastAPI + Amazon RDS MySQL 8.4 + WebSockets WSS + JWT/RBAC/BOLA)."
    ),
    version="4.3.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_origin_regex=settings.CORS_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


@app.exception_handler(CodedHTTPException)
async def coded_http_exception_handler(_request, exc: CodedHTTPException):
    headers = dict(exc.headers or {})
    headers["X-Error-Code"] = exc.code
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "code": exc.code, **exc.extra},
        headers=headers,
    )

app.include_router(api_health.router)
app.include_router(api_auth.router)
app.include_router(api_invitados.router)
app.include_router(api_modelos.router)
app.include_router(api_usuarios.router)
app.include_router(api_soporte.router)
app.include_router(api_auditoria.router)
app.include_router(api_vehiculos.router)
app.include_router(ws_rutas.router)

# Ejecución local: uvicorn main:app --reload
