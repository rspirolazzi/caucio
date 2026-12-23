# Plan de Implementación: Alta de tenant (provisioning)

**Rama**: `001-tenant-provisioning` | **Fecha**: 2026-12-22 | **Spec**: [spec.md](spec.md)

**Entrada**: [spec.md](spec.md) — SPEC-001 "Tenant Provisioning (Alta de cliente)".

## Resumen

Implementar el alta de tenants como una operación asíncrona del control plane. La API FastAPI
valida la solicitud, persiste el tenant y el intento de provisioning y encola el trabajo. Un worker
Celery ejecuta un pipeline idempotente que crea los recursos en Keygate, Convoy, n8n, PostgreSQL y
Medusa, configura el runtime del tenant y verifica salud. Si todo responde, el tenant pasa a
`active`; si un paso falla, el tenant pasa de inmediato a `provisioning_failed` y el rollback se
ejecuta en segundo plano. La API expone consulta de estado, historial de intentos y reintentos
manuales. La UI del Panel Admin (SPEC-005) consumirá los contratos definidos aquí; no se implementa
en esta funcionalidad.

## Contexto Técnico

**Lenguaje/Versión**: Python 3.12 para el control plane (FastAPI + Pydantic 2 + SQLAlchemy 2 async);
Node.js 22 LTS y Medusa 2.x para la imagen del runtime por tenant.

**Dependencias principales**: FastAPI, Uvicorn, Pydantic 2, pydantic-settings, SQLAlchemy 2,
Alembic, asyncpg/psycopg, Celery 5 + Redis, httpx, Docker SDK for Python, PyJWT con validación
JWKS, structlog, prometheus-client, pytest, pytest-asyncio, testcontainers y respx. Servicios
globales de plataforma: Keygate, Convoy, n8n, PostgreSQL, Redis, Docker Engine y proxy Traefik
(Docker provider).

**Almacenamiento**: PostgreSQL 16 para la base de plataforma (tenants, intentos, pasos, referencias
de recursos y referencias de secretos). PostgreSQL 16 separado para tenants, con una base y un rol
por tenant; Medusa se conecta a través de PgBouncer en modo `session`. Redis para la cola y el
resultado de Celery y para el DB index asignado a cada tenant. Los secretos se almacenan en el
gestor de secretos (Docker secrets en el MVP) y se inyectan a los contenedores; la base de
plataforma solo guarda referencias. En desarrollo local se usan archivos `.env` no versionados y
`.env.example`.

**Testing**: pytest con pytest-asyncio, httpx (transporte ASGI) y respx para contratos HTTP;
testcontainers para PostgreSQL y Redis; adaptadores falsos (Keygate, Convoy, n8n, Medusa y runtime
Docker) para pruebas de orquestación; pruebas de contrato sobre el OpenAPI y sobre las interfaces
de adaptadores. La prueba de integración real con un contenedor Medusa es opcional y se marca como
prueba de humo fuera de CI.

**Target Platform**: servidor Linux con Docker Engine y Docker Compose. El MVP apunta a un solo host
(estimación de referencia: 5 clientes, 8 GB RAM / 4 vCPU). Los contenedores de tenant se ejecutan
con `--memory=512m --cpus=1`; el runtime del tenant corre en la red interna de la plataforma.

**Project Type**: aplicación web de control (API administrativa) más worker de background y runtime
de tenant containerizado. No incluye frontend en esta funcionalidad.

**Performance Goals**: `POST /admin/tenants` responde en menos de 5 segundos (solo valida,
persiste y encola). Las verificaciones de salud se sondean con un intervalo configurable
(por defecto 2 segundos) y un timeout por componente (por defecto 120 segundos). El provisioning no
bloquea el request HTTP. Las operaciones de adaptadores tienen timeouts y reintentos acotados antes
de declarar un paso fallido. No hay SLA contractual de duración total del provisioning; se mide como
métrica operativa.

**Constraints**: una base y un contenedor Medusa por tenant; una asignación de DB index de Redis por
tenant; mínimo un canal activo; máximo tres usuarios iniciales; el slug es único globalmente; los
secretos nunca se escriben en la base de plataforma, logs ni respuestas de error; la idempotencia
se garantiza en la base de datos y en las claves de recurso; el rollback es idempotente y se ejecuta
en segundo plano; la actualización y la baja definitiva de tenants quedan fuera de alcance; la
suspensión por impago no se implementa aquí. `apps/admin-api` es el único proyecto Python de esta
funcionalidad: genera su `.venv` para desarrollo local y un Dockerfile para ejecutarse en
contenedores. `apps/medusa-tenant` también tiene Dockerfile. La compilación de APK no forma parte de
esta funcionalidad.

**Scale/Scope**: MVP de hasta 5 tenants en un host, 6 canales, hasta 3 usuarios iniciales por
tenant, un rol de operador (`platform_admin`) y un worker de provisioning. Los intentos y pasos se
historian en la base de plataforma; no se implementa paginación en el MVP porque el volumen de
tenants es bajo.

## Chequeo de Constitución

*GATE: debe pasar antes de la Fase 0 y se re-evalúa después de la Fase 1.*

| Principio / regla | Cumplimiento en este plan | Estado |
|---|---|---|
| I. Aislamiento por cliente | La base de plataforma guarda solo datos de control (tenant, intento, pasos, referencias y snapshot de la solicitud). Los datos de negocio, las credenciales y los estados del pedido viven en la base Medusa de cada tenant; los usuarios se crean en la identidad de Medusa. Un contenedor y una base por tenant. | PASS |
| II. Compartir lo stateless, aislar lo stateful | El control plane (`admin-fastapi`/`admin-worker`), Keygate, Convoy y n8n son globales; el backend Medusa y su base son por tenant. | PASS |
| III. Verdad del estado en Medusa | n8n solo se provisiona con workflows plantilla y no guarda estado del pedido; el runtime Medusa es el OMS del tenant. | PASS |
| IV. Idempotencia atómica en base de datos | Constraints únicos en `tenants.slug`, `provisioning_attempts.idempotency_key` y claves de recurso; adaptadores `ensure`/find-or-create; rollback idempotente. | PASS |
| V. Propiedad exclusiva de n8n | El operador crea el proyecto y clona plantillas; el cliente no recibe acceso ni credenciales de n8n. | PASS |
| VI. Baja por impago reversible | No se implementa suspensión ni borrado de tenants en esta funcionalidad; el rollback solo elimina recursos creados en un intento fallido. | PASS |
| VII. Idioma | Código, tablas, rutas, payloads, errores y logs en inglés; documentación y mensajes funcionales en español; strings de UI futuros vía i18n. | PASS |
| VIII. Gestión de secretos | `SecretStore` abstracto; Docker secrets en MVP; valores generados por tenant (DB, JWT, cookie, licencia, contraseña temporal) nunca en la base de plataforma ni en logs; `.env.example` versionado y `.env` ignorado. | PASS |
| 2.4 Entorno de desarrollo y contenedores | `apps/admin-api/.venv` local e ignorado; Dockerfiles para `admin-api` y `medusa-tenant`; `infra/compose` levanta el conjunto. No hay compilación de APK en esta funcionalidad. | PASS |
| Gobernanza | El plan no contradice la Constitución. El worker es la única pieza con acceso al socket de Docker y se separa de la API. | PASS |

**Resultado pre-Fase 0**: PASS. No hay violaciones que justifiquen registro en Complexity Tracking.

**Resultado post-Fase 1**: PASS. El modelo de datos, los contratos y el quickstart mantienen el
aislamiento, la idempotencia, el manejo de secretos y la regla de entornos de desarrollo.

## Estructura del Proyecto

### Documentación (esta funcionalidad)

```text
specs/001-tenant-provisioning/
├── plan.md                 # Este archivo
├── research.md             # Decisiones de la Fase 0
├── data-model.md           # Modelo de datos de la Fase 1
├── quickstart.md           # Guía de validación de la Fase 1
├── contracts/
│   ├── admin-api.openapi.yaml
│   └── provisioning-adapters.md
└── checklists/
    └── requirements.md
```

`tasks.md` se genera en la fase siguiente y no forma parte de este plan.

### Código fuente (raíz del repositorio)

```text
.gitignore                              # .env, .env.*, .venv/, secrets/, credentials/
apps/
├── admin-api/
│   ├── .venv/                          # entorno local, ignorado en git
│   ├── .env.example                    # claves locales, sin valores reales
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── src/admin_api/
│   │   ├── main.py
│   │   ├── api/v1/admin_tenants.py
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   ├── errors.py
│   │   │   ├── logging.py
│   │   │   └── security.py
│   │   ├── db/
│   │   │   ├── base.py
│   │   │   ├── session.py
│   │   │   └── migrations/
│   │   ├── domain/
│   │   │   ├── channels.py
│   │   │   ├── provisioning.py
│   │   │   └── tenant.py
│   │   ├── schemas/
│   │   │   ├── errors.py
│   │   │   ├── provisioning.py
│   │   │   └── tenants.py
│   │   ├── services/provisioning/
│   │   │   ├── orchestrator.py
│   │   │   ├── steps.py
│   │   │   ├── rollback.py
│   │   │   ├── health.py
│   │   │   └── idempotency.py
│   │   ├── integrations/
│   │   │   ├── keygate.py
│   │   │   ├── convoy.py
│   │   │   ├── n8n.py
│   │   │   ├── medusa.py
│   │   │   ├── postgres_admin.py
│   │   │   ├── docker_runtime.py
│   │   │   └── secrets.py
│   │   └── workers/
│   │       ├── celery_app.py
│   │       └── provisioning_tasks.py
│   └── tests/
│       ├── unit/
│       ├── contract/
│       └── integration/
├── medusa-tenant/
│   ├── .env.example                    # claves locales del runtime, sin valores reales
│   ├── Dockerfile
│   ├── package.json
│   ├── src/
│   │   ├── migrations/                  # estados canónicos y extensión de usuarios
│   │   └── ...
│   └── tests/
infra/
└── compose/
    ├── docker-compose.yml               # API, worker, PostgreSQL, Redis y stubs locales
    └── docker-compose.test.yml
automation/
└── n8n/
    └── templates/                       # plantillas de workflow por canal
```

**Decisión de estructura**: monorepo con dos aplicaciones propias para esta funcionalidad.
`apps/admin-api` es el control plane FastAPI y el worker; es el único proyecto Python y su entorno
`.venv` se crea localmente y se ignora en git. `apps/medusa-tenant` contiene la imagen Medusa 2.x
con las migraciones de estados canónicos y el soporte de roles de usuario del Panel Usuario; se
ejecuta como un contenedor por tenant. `infra/compose` levanta el conjunto para desarrollo y
pruebas. `automation/n8n/templates` es el registro de plantillas que el adaptador de n8n clona; el
contenido específico de cada canal pertenece a SPEC-007. Los servicios del control plane se exponen
como `admin-fastapi` y `admin-worker`, usando el mismo código e imagen; el runtime por tenant se
construye desde `apps/medusa-tenant`. El Panel Admin (Next.js, SPEC-005), el Panel Usuario (Expo) y
la compilación de APK no se modifican.

## Seguimiento de Complejidad

No se identificaron violaciones de la Constitución que requieran justificación. La separación del
worker respecto de la API agrega un componente de infraestructura, pero es necesaria para que la API
no tenga acceso al socket de Docker y para que el provisioning sobreviva a reinicios. Se mantiene
como decisión de diseño documentada en [research.md](research.md).
