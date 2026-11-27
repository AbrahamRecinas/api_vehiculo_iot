# API Grúa RC IoT — Backend POO (FastAPI + AWS RDS + WSS)

![Python](https://img.shields.io/badge/Python-3.10+-blue.svg)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg)
![MySQL](https://img.shields.io/badge/MySQL-8.4-4479A1.svg)
![AWS RDS](https://img.shields.io/badge/AWS_RDS-Amazon_RDS-FF9900.svg)
![JWT](https://img.shields.io/badge/Auth-JWT_HS256_%2B_bcrypt-6f42c1.svg)

Backend orientado a objetos en **FastAPI + MySQL 8.4 (Amazon RDS) + WebSockets (WSS)** para el control, monitoreo y administración comercial B2B2C de la **Grúa RC IoT de 12 funciones físicas** (ESP8266 + 74HC595 + optoacopladores).

Desarrollado por **Abraham Falcon Recinas**.

---

## Arquitectura POO en Capas

El sistema aplica los cuatro pilares de la Programación Orientada a Objetos (`Controller -> Service -> Domain -> Repository`) ensamblados desde `GruaIoTApplication` en [main.py](main.py):

- **Abstracción (`abc.ABC`):** contratos base en `BaseController`, `BaseService`, `BaseRepository`, `ComandoBase` y `ActorOperacion`.
- **Encapsulamiento:** el acceso a MySQL (`MySQLPoolManager` y repositorios), las conexiones WSS activas (`ConnectionManager._operadores` / `_dispositivos`) y las rutinas en curso (`DemoService._demos_activas`) quedan protegidos fuera de los controladores.
- **Herencia:** 9 controladores heredan de `BaseController`, 10 servicios de `BaseService`, 8 repositorios de `BaseRepository` y 9 excepciones de dominio de `AppDomainException`.
- **Polimorfismo:**
  - `ComandoFactory.desde_registro()` instancia `ComandoEmergencia` (paro físico `12` protegido e indeleble), `ComandoContinuo` o `ComandoTemporizado`, resolviendo `puede_desactivarse()`, `validar_ejecucion()` y `construir_trama_hardware()`.
  - `ActorFactory.desde_usuario()` instancia `AdminActor`, `PropietarioActor` o `InvitadoActor` para reglas de acceso RBAC/BOLA.
  - `AppDomainException.to_http_response()` genera respuestas JSON homogéneas con la cabecera `X-Error-Code`.

```mermaid
classDiagram
    class GruaIoTApplication
    class BaseController {
        <<abstract>>
        #_router: APIRouter
        #_register_routes()*
    }
    class BaseService {
        <<abstract>>
        #_auditoria
        +nombre_servicio()* str
    }
    class BaseRepository {
        <<abstract>>
        +tabla_principal()* str
        #_transaction()
    }
    class ComandoBase {
        <<abstract>>
        +puede_desactivarse()* bool
        +validar_ejecucion()*
        +construir_trama_hardware()* dict
    }
    class ActorOperacion {
        <<abstract>>
        +puede_operar_unidad()* bool
        +obtener_origen_comando()* str
    }
    class AppDomainException {
        +to_http_response() JSONResponse
    }

    GruaIoTApplication o-- BaseController
    BaseController --> BaseService
    BaseService --> BaseRepository
    BaseService ..> ComandoBase
    BaseService ..> ActorOperacion
    BaseService ..> AppDomainException
    ComandoBase <|-- ComandoEmergencia
    ComandoBase <|-- ComandoContinuo
    ComandoContinuo <|-- ComandoTemporizado
    ActorOperacion <|-- AdminActor
    ActorOperacion <|-- PropietarioActor
    ActorOperacion <|-- InvitadoActor
```

---

## Estructura del Proyecto

```text
api_vehiculo_iot/
├── main.py                      # GruaIoTApplication (inyección de dependencias, CORS, lifespan)
├── database.py                  # MySQLPoolManager (pool thread-safe hacia Amazon RDS)
├── ws_manager.py                # ConnectionManager (canales /ws/vehiculo y /ws/dispositivo)
├── core/                        # config.py, deps.py, exceptions.py, rate_limit.py, security.py
├── domain/                      # comandos.py (ComandoBase + Factory), actores.py (ActorOperacion + Factory)
├── repositories/                # base.py + 8 repositorios concretos SQL/SP (uno por entidad)
├── services/                    # base.py + 10 servicios de dominio POO (uno por entidad)
├── controllers/                 # base.py + 9 controladores FastAPI HTTP/WSS (sin SQL directo)
├── schemas/                     # Contratos Pydantic v2 por dominio
├── tests/                       # test_oop_architecture.py (validación de los 4 pilares POO)
├── scripts/seed_passwords_local.py
└── sql/                         # DDL v4.3 y migraciones incrementales
```

---

## Roles y Reglas de Negocio (RBAC + BOLA)

| Rol | Alcance y permisos clave |
| --- | --- |
| **`ADMIN` (Fábrica)** | Gestiona modelos, capacidades, clientes, unidades propias (`DISPONIBLE`/`EXHIBICION`/`INACTIVO`), comandos base, demos `FABRICA`, dashboard y auditoría. Solo opera unidades vendidas con autorización temporal vigente en `autorizaciones_soporte` y no edita demos `PRIVADA` (`403`). |
| **`USUARIO` (Tienda / Propietario)** | Opera solo sus unidades asignadas, crea movimientos temporizados (`1..10000 ms`), gestiona demos `PRIVADA`, otorga/revoca soporte técnico y alterna `VENDIDO <-> EXHIBICION` (`/modo-exhibicion`). |
| **`INVITADO` (Exhibición)** | Consulta el catálogo público (`/api/public/*`) y reserva exclusivamente una unidad en `EXHIBICION` (`POST /api/invitados/sesiones`, `409 Conflict` si está ocupada). Solo ejecuta comandos permitidos + `DETENER (12)`. |

**Regla física de seguridad:** el paro de emergencia `DETENER` (`codigo_fisico = 12`) está protegido frente a desactivación, eliminación o remapeo (`HTTP 400 · DETENER_PROTEGIDO`), nunca se bloquea por rate limiting y cancela cualquier demo en curso.

---

## Modelo de Datos (Amazon RDS MySQL 8.4 · 14 tablas y 29 SPs)

```mermaid
erDiagram
    modelos ||--o{ modelo_capacidades : define
    modelos ||--o{ vehiculos : instancia
    usuarios ||--o{ vehiculos : posee
    vehiculos ||--o{ comandos : contiene
    vehiculos ||--|| estado_vehiculo : mantiene
    vehiculos ||--o{ historial_comandos : registra
    vehiculos ||--o{ demos : agrupa
    demos ||--o{ demo_movimientos : compone
    vehiculos ||--o{ autorizaciones_soporte : autoriza
    vehiculos ||--o{ sesiones_invitado : reserva
    usuarios ||--o{ auditoria : audita
```

El esquema completo de referencia está en [sql/schema_vehiculo_iot_v4.3.sql](sql/schema_vehiculo_iot_v4.3.sql).

---

## Superficie API y WebSockets

- **Salud:** `GET /api/health`
- **Autenticación (`/api/auth`):** `providers`, `login`, `register`, `google`, `refresh`, `logout`, `me`
- **Público e Invitados (`/api`):** `/public/modelos`, `/public/exhibicion`, `/invitados/sesiones`, `/invitados/sesiones/actual`, `/invitados/sesiones/cerrar`, `/invitados/sesiones/{id}/cancelar`
- **Modelos (`/api/modelos`):** CRUD de modelos y `/capacidades`
- **Vehículos (`/api/vehiculos`):** CRUD, `/asignar-propietario`, `/modo-exhibicion`, `/estado`, `/historial`, `/movimiento`, `/comandos`, `/demos`, `/movimientos` y `/demo` (`/cancelar`)
- **Soporte, Usuarios y Auditoría:** `/api/vehiculos/{id}/soporte*`, `/api/soporte/{id}/revocar`, `/api/usuarios/*`, `/api/admin/dashboard`, `/api/auditoria/`
- **WebSockets:**
  - Navegadores: `wss://<host>/ws/vehiculo/{id_vehiculo}?token=<JWT>`
  - ESP8266: `wss://<host>/ws/dispositivo/{id_vehiculo}?token=<DEVICE_WS_TOKEN>`

---

## Instalación, Pruebas y Ejecución

```bash
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # Configurar RDS, DB_NAME=vehiculo_iot_test, JWT_SECRET_KEY y DEVICE_WS_TOKEN
python scripts/seed_passwords_local.py
python tests/test_oop_architecture.py
uvicorn main:app --host 127.0.0.1 --port 8000
```

En producción detrás de Nginx con TLS y proxy WebSocket:
```bash
uvicorn main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips="127.0.0.1"
```

> **Seguridad:** nunca subir `.env`, contraseñas, tokens ni dumps con datos privados a Git.
