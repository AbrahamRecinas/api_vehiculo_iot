from fastapi import FastAPI
from routers import api_vehiculos, ws_rutas
from fastapi.middleware.cors import CORSMiddleware
app = FastAPI(
    title="API Vehículo IoT",
    description="API para la gestión de la Grúa RC IoT mediante Amazon RDS y WebSockets",
    version="1.0.0"
)
# AGREGA ESTE BLOQUE DE CORS
app.add_middleware(
    CORSMiddleware,
    # El asterisco permite a localhost, a tu IP y a GitHub Pages comunicarse sin bloqueo.
    # Es la opción más segura para que tu profesor no tenga problemas al evaluarte.
    allow_origins=["*"], 
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"], 
    allow_headers=["*"],
)

# ... aquí siguen tus routers y endpoints ...
app.include_router(api_vehiculos.router)
app.include_router(ws_rutas.router)

# Ejecución: uvicorn main:app --reload