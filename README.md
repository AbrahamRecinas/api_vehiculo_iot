# API Grúa RC IoT — Fase 4.3 (Control, Monitoreo y Administración B2B2C)

![Python](https://img.shields.io/badge/Python-3.10+-blue.svg)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg)
![MySQL](https://img.shields.io/badge/MySQL-8.4-4479A1.svg)
![AWS RDS](https://img.shields.io/badge/AWS_RDS-Amazon_RDS-FF9900.svg)
![JWT](https://img.shields.io/badge/Auth-JWT_HS256_%2B_bcrypt-6f42c1.svg)

Backend modular en **FastAPI + MySQL 8.4 (Amazon RDS) + WebSockets (WSS)** para la plataforma IoT de la **Grúa RC de 12 funciones físicas** (ESP8266 + 74HC595 + optoacopladores). Conserva intactos los módulos **4.1 (Control)** y **4.2 (Monitoreo)** y los amplía con el módulo **4.3 (Administración comercial B2B2C, RBAC + BOLA, modelos vs. unidades, comandos temporizados, editor de demos privadas, pruebas exclusivas de invitados, soporte temporal y auditoría)**.

Desarrollado por **Abraham Falcon Recinas**.

---

## Arquitectura de Negocio B2B2C

- **Fábrica (`ADMIN`):** gestiona modelos comerciales (`modelos` + `modelo_capacidades`), fabrica unidades (`vehiculos`) con clonación automática de los 14 comandos base continuos (`duracion_ms IS NULL`), administra clientes (`usuarios`), asigna/reasigna propietarios, define demos `FABRICA`, consulta métricas (`/api/admin/dashboard`) y revisa la bitácora (`auditoria`). No puede operar unidades con propietario (`id_propietario IS NOT NULL`, incluso en exhibición de tienda) salvo que exista una autorización temporal vigente en `autorizaciones_soporte`, y nunca puede editar ni eliminar demos `PRIVADA` (`403`).
- **Tienda / Comprador (`USUARIO`):** gestiona exclusivamente sus unidades asignadas («Mis Vehículos»), ejecuta comandos base (solo lectura/protegidos), crea/edita/elimina **movimientos temporizados propios** (`duracion_ms` `1..10000 ms` sobre capacidades con `permite_temporizado = 1`), diseña y reordena **demos `PRIVADA`**, otorga/revoca soporte temporal al `ADMIN` (en estado `VENDIDO`) y alterna el **Modo Exhibición en mostrador** (`VENDIDO <-> EXHIBICION`). Al retomar control o desactivar exhibición, cualquier sesión de invitado activa se detiene (`DETENER 12`) y cierra (`CANCELADA`).
- **Cliente final (`INVITADO`):** explora el catálogo público (`/api/public/modelos`, `/api/public/exhibicion`) y reserva exclusivamente una unidad en `EXHIBICION` por tiempo limitado (`POST /api/invitados/sesiones`, control de concurrencia `409 Conflict` mediante `uq_sesion_activa_por_vehiculo`). Solo ejecuta comandos con `permitido_invitado = 1` más `DETENER (12)`, sin acceso a historial ni demos. Al vencer, finalizar o desconectar WSS, el servidor emite `DETENER (12)` y libera la unidad.

---

## Matriz de Roles y Permisos (RBAC + BOLA)

| Recurso / Operación | `ADMIN` (Fábrica) | `USUARIO` (Tienda) | `INVITADO` (Prueba) |
| --- | :---: | :---: | :---: |
| `GET /api/health`, `/api/public/*` | Público | Público | Público |
| Dashboard, Modelos, Capacidades, Usuarios, Auditoría | CRUD completo | `403` | `403` |
| Crear/actualizar/baja unidades y asignar propietario | Sí | `403` | `403` |
| Operar/Monitorear unidad propia de empresa (`DISPONIBLE`/`EXHIBICION`) | Sí | `403` | `403` (salvo reserva activa en `EXHIBICION`) |
| Operar/Monitorear unidad de cliente (`id_propietario != NULL`) | `403` (`200` solo con soporte vigente) | Sí (solo propietario) | Solo si unidad en `EXHIBICION` y reserva propia |
| Comandos base (`duracion_ms IS NULL`) | CRUD | Solo lectura/ejecución (`403` editar/borrar) | Solo si `permitido_invitado = 1` + `DETENER (12)` |
| Comandos temporizados (`1..10000 ms`) | CRUD (si sin propietario o soporte) | CRUD en sus unidades | Solo ejecución si `permitido_invitado = 1` |
| Demos `FABRICA` | CRUD + ejecutar | Solo lectura + ejecutar | `403` |
| Demos `PRIVADA` | `403` editar/borrar (lectura/ejecución solo con soporte) | CRUD + reordenar + ejecutar | `403` |
| Alternar `VENDIDO <-> EXHIBICION` (`/modo-exhibicion`) | `403` (usa `/actualizar`) | Sí (sus unidades) | `403` |
| Otorgar/Revocar soporte temporal | Solo lectura historial | Sí (en estado `VENDIDO`) | `403` |

---

## Diagrama Entidad–Relación (`vehiculo_iot` · 14 tablas y 29 SPs)

```mermaid
erDiagram
    modelos ||--o{ modelo_capacidades : define
    modelos ||--o{ vehiculos : instancia
    usuarios ||--o{ vehiculos : posee
    vehiculos ||--o{ comandos : contiene
    vehiculos ||--|| estado_vehiculo : mantiene
    vehiculos ||--o{ historial_comandos : registra
    comandos ||--o{ historial_comandos : referencia
    vehiculos ||--o{ demos : agrupa
    demos ||--o{ demo_movimientos : compone
    comandos ||--o{ demo_movimientos : ejecuta
    vehiculos ||--o{ vehiculo_propietarios_historial : traza
    vehiculos ||--o{ autorizaciones_soporte : autoriza
    vehiculos ||--o{ sesiones_invitado : reserva
    usuarios ||--o{ tokens_revocados : revoca
    usuarios ||--o{ auditoria : audita
```

El DDL de referencia limpio (sin credenciales ni datos) se encuentra en [sql/schema_vehiculo_iot_v4.3.sql](sql/schema_vehiculo_iot_v4.3.sql).

---

## Estructura del Proyecto

```text
api_vehiculo_iot/
├── main.py                        # FastAPI app, lifespan (watcher de sesiones), CORS y routers
├── database.py                    # Pool MySQLConnectionPool (autocommit=True, pool_reset_session=False)
├── ws_manager.py                  # Gestor separado de sockets navegadores vs dispositivos ESP8266
├── core/
│   ├── config.py                  # Variables de entorno (.env)
│   ├── deps.py                    # Dependencias JWT (get_current_user, require_roles)
│   └── security.py                # bcrypt (rounds=12), JWT HS256, DEVICE_WS_TOKEN, sanitización
├── schemas/                       # Contratos Pydantic v2 por dominio
├── services/                      # auth_service, authz_service, db_services, invitado_service, auditoria_service
├── routers/                       # api_health, api_auth, api_modelos, api_usuarios, api_vehiculos, api_invitados, api_soporte, api_auditoria, ws_rutas
├── scripts/seed_passwords_local.py
└── sql/schema_vehiculo_iot_v4.3.sql
```

---

## Endpoints REST Principales

| Módulo | Endpoints |
| --- | --- |
| **Salud** | `GET /api/health` (público: estado independiente `api` + `rds` + latencia) |
| **Autenticación** | `POST /api/auth/login`, `POST /api/auth/refresh`, `POST /api/auth/logout`, `GET /api/auth/me` |
| **Catálogo Público e Invitados** | `GET /api/public/modelos`, `GET /api/public/exhibicion`, `POST /api/invitados/sesiones`, `GET /api/invitados/sesiones/actual`, `POST /api/invitados/sesiones/cerrar`, `POST /api/invitados/sesiones/{id}/cancelar` |
| **Modelos y Capacidades** | `GET/POST /api/modelos/`, `POST /api/modelos/{id}/actualizar`, `POST /api/modelos/{id}/eliminar`, `GET/POST /api/modelos/{id}/capacidades`, `POST /api/modelos/capacidades/{id}/actualizar`, `POST /api/modelos/capacidades/{id}/eliminar` |
| **Unidades y Control/Monitoreo** | `GET/POST /api/vehiculos/`, `GET /api/vehiculos/{id}`, `POST /api/vehiculos/{id}/actualizar`, `POST /api/vehiculos/{id}/eliminar`, `POST /api/vehiculos/{id}/asignar-propietario`, `POST /api/vehiculos/{id}/modo-exhibicion`, `GET /api/vehiculos/{id}/propietarios-historial`, `GET /api/vehiculos/{id}/estado`, `GET /api/vehiculos/{id}/historial` (máx. 10), `POST /api/vehiculos/{id}/movimiento` |
| **Comandos y Demos** | `GET/POST /api/vehiculos/{id}/comandos`, `POST /api/vehiculos/comandos/{id}/actualizar`, `POST /api/vehiculos/comandos/{id}/eliminar`, `GET/POST /api/vehiculos/{id}/demos`, `POST /api/vehiculos/demos/{id}/actualizar`, `POST /api/vehiculos/demos/{id}/eliminar`, `GET/POST /api/vehiculos/demos/{id}/movimientos`, `POST /api/vehiculos/demos/{id}/movimientos/reordenar`, `POST /api/vehiculos/{id}/demo`, `POST /api/vehiculos/{id}/demo/cancelar` |
| **Soporte Temporal** | `GET /api/vehiculos/{id}/soporte`, `POST /api/vehiculos/{id}/soporte/otorgar`, `POST /api/soporte/{id}/revocar` |
| **Usuarios y Auditoría** | `GET/POST /api/usuarios/`, `POST /api/usuarios/{id}/actualizar`, `POST /api/usuarios/{id}/desactivar`, `GET /api/admin/dashboard`, `GET /api/auditoria` |

---

## Canales WebSocket (WSS)

1. **Navegadores:** `wss://grua-abraham.duckdns.org/ws/vehiculo/{id_vehiculo}?token=<JWT_ACCESS>`
   - Valida JWT (`tokens_revocados` + `token_version`) y autorización RBAC/BOLA/soporte/sesión de invitado (`4401` / `4403` / `4404`).
   - Emite `ESTADO_INICIAL`, `MOVIMIENTO_INDIVIDUAL`, `INICIO_DEMO`, `MOVIMIENTO_DEMO`, `FIN_DEMO`, `DEMO_CANCELADA`, `ESTADO_DISPOSITIVO`, `SESION_INVITADO_ESTADO` / `SESION_INVITADO_EXPIRADA`.
2. **Dispositivo físico ESP8266:** `wss://grua-abraham.duckdns.org/ws/dispositivo/{id_vehiculo}?token=<DEVICE_WS_TOKEN>` (o cabecera `X-Device-Token: <DEVICE_WS_TOKEN>`)
   - Refleja de forma fidedigna `estado_vehiculo.conectado` (`true`/`false`) en RDS y notifica `ESTADO_DISPOSITIVO` a los navegadores.
   - Recibe el contrato JSON congelado con `codigo` físico (`1..14`) y `duracion_ms` (`0` = continuo; `1..10000` = temporizado) y responde `PONG` ante heartbeats `PING`.

---

## Instalación y Ejecución

### Local (contra `vehiculo_iot_test`)
```bash
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # Configurar RDS, DB_NAME=vehiculo_iot_test, JWT_SECRET_KEY y DEVICE_WS_TOKEN
python scripts/seed_passwords_local.py
uvicorn main:app --host 127.0.0.1 --port 8000
```
Documentación interactiva: `http://127.0.0.1:8000/docs`.

### Producción (AWS EC2 + Nginx TLS + Amazon RDS)
1. Configurar `.env` en EC2 con `DB_NAME=vehiculo_iot`, `JWT_SECRET_KEY` (mín. 48 bytes aleatorios), `DEVICE_WS_TOKEN` único, `CORS_ORIGINS=https://grua-abraham.duckdns.org` y `CORS_ORIGIN_REGEX=^https://[a-zA-Z0-9-]+\.github\.io$`.
2. Ejecutar Uvicorn detrás de Nginx (TLS + proxy upgrade WebSocket para `/ws/`):
```bash
uvicorn main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips="127.0.0.1"
```
> **Seguridad:** nunca subir `.env`, contraseñas, tokens ni dumps con datos privados a Git.
