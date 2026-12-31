# admin-api — Control plane de provisioning

API FastAPI y worker Celery para el alta de tenants de la Plataforma Omnicanal. El servicio crea el
tenant, encola un intento, provisiona los recursos de la plataforma y expone el estado, el historial
y el reintento. Es también la API del Panel Admin, cuya interfaz está en [`apps/admin-panel`](../admin-panel/README.md).

## Estructura

- `src/admin_api/api/v1/admin_tenants.py`: endpoints administrativos.
- `src/admin_api/services/provisioning/`: intake, orquestador, consultas, asignación y rollback.
- `src/admin_api/integrations/`: adaptadores HTTP, PostgreSQL, Docker, secretos y fakes de desarrollo.
- `src/admin_api/workers/`: aplicación Celery y tareas de provisioning, limpieza y recuperación.
- `src/admin_api/db/migrations/`: migraciones Alembic de la base de plataforma.
- `tests/`: pruebas unitarias, de contrato e integración.

## Entorno local

Requisitos: Python 3.12, Docker Engine y Docker Compose. El repositorio usa un `.venv` por proyecto
Python; no se versiona. Los contenedores se levantan con Docker.

```bash
cd apps/admin-api
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
cd ../..
cp apps/admin-api/.env.example apps/admin-api/.env
```

Reemplazar todos los `CHANGE_ME` y completar, al menos, las contraseñas de las dos bases, el token de
operador de desarrollo y `N8N_TEMPLATE_DIR`. No commitear `.env`; `.env.example` documenta las claves
y usa placeholders.

Para levantar el stack:

```bash
docker compose --env-file apps/admin-api/.env \
  -f infra/compose/docker-compose.yml up --build -d
docker compose --env-file apps/admin-api/.env \
  -f infra/compose/docker-compose.yml exec admin-fastapi alembic upgrade head
```

La API queda en `http://localhost:8000`; `admin-worker` es el único servicio con acceso al socket de
Docker, y por eso corre como `root`. `admin-license-worker` atiende la cola `licensing`, sin Docker, para
que una suspensión, un cambio de canal o el corte de una ruta no esperen detrás de un alta. Los dos montan
`automation/n8n/templates` como registro de plantillas. El compose local usa
`--concurrency=1` para que el estado de los adaptadores fake sobreviva entre el provisioning y la
limpieza; en producción puede ajustarse según la carga.

El compose local conecta Medusa directamente contra `postgres-tenants`. En producción se configura
PgBouncer en modo `session` y se apuntan `TENANT_DB_PGBOUNCER_HOST`/`TENANT_DB_PGBOUNCER_PORT` al
servicio correspondiente. La conexión de Medusa usa esos valores.

Para la prueba real con Medusa hay que construir la imagen del runtime:

```bash
docker build -t medusa-tenant:local apps/medusa-tenant
```

## Modos de integración

- `INTEGRATIONS_MODE=fake`: adaptadores en memoria para desarrollo y pruebas; no requiere Keygate,
  Convoy, n8n, Medusa ni credenciales de partner. El worker puede simular fallos con
  `FAKE_FAILURE_STEP` y latencia por operación con `FAKE_LATENCY_SECONDS`.
- `INTEGRATIONS_MODE=sandbox` / `production`: adaptadores HTTP reales. Requieren los endpoints y
  tokens configurados y una instancia de cada servicio global.

El almacenamiento de secretos se selecciona con `SECRET_STORE`: `local` para desarrollo con
archivos protegidos bajo `secrets/`, `memory` para pruebas y `docker` para el MVP de producción.

## Ingesta de webhooks (SPEC-002)

La URL pública estable es `https://webhooks.{PLATFORM_DOMAIN}/webhooks/{slug}/{channel}`. Convoy
valida la firma del canal, deduplica por `event_id` y entrega al endpoint del canal en n8n; Traefik
publica un alias con `replacePath` al source generado por Convoy. El detalle de la topología, las
decisiones y los contratos está en
[`specs/002-webhook-ingestion`](../../specs/002-webhook-ingestion/spec.md).

La configuración se consulta y se aplica por tenant/canal:

```http
GET /admin/tenants/{tenant_id}/channels/{channel}/source-config
PUT /admin/tenants/{tenant_id}/channels/{channel}/source-config
Content-Type: application/json

{"hmac_secret": "<secreto-del-canal>"}
```

El `PUT` guarda el HMAC en el gestor de secretos, actualiza el source de Convoy, marca el canal como
`configured` y encola la publicación de la ruta; no devuelve el secreto. Con `expected_configured_at`, la fecha
que se estaba viendo, responde `409 STALE_DATA` si otra persona lo cambió antes. El worker es el único
escritor de Traefik. `POST .../disable` solicita el retiro de la ruta y `POST .../enable` la
republicación. Las lecturas administrativas están en:

- `GET /admin/tenants/{tenant_id}/webhook-metrics?channel=&from=&to=`
- `GET /admin/tenants/{tenant_id}/webhook-deliveries?channel=&status=&event_id=&from=&to=&cursor=&limit=`
- `GET /admin/tenants/{tenant_id}/ingestion-alerts?channel=&resolved=&limit=`

Los conteos y entregas se leen del proyecto compartido de Convoy, filtrados por el source y el endpoint
del tenant (no hay un event store de plataforma). Las alertas se leen del Medusa del tenant con su token interno. La
reconciliación de tenants activos existentes se ejecuta con la tarea Celery
`admin_api.reconcile_ingestion_tenants` y reconstruye source configs, endpoints por canal,
credenciales/workflows, secretos y rutas de forma idempotente. `admin_api.sync_ingress_routes`
reconcilia las rutas de un tenant.

Los canales de un comercio que ya opera se cambian con estas operaciones. Las reglas están en el
[contrato](../../specs/006-admin-panel/contracts/channel-changes.md):

| Operación, bajo `/admin/tenants/{tenant_id}` | Uso |
|---|---|
| `POST /channels`, `DELETE /channels/{channel}` | Aceptan el cambio y responden `202` |
| `GET /channel-changes`, `POST /channel-changes/{id}/retry` | Avance, historial y reintento |
| `GET /channels/{channel}/removal-impact` | Entregas pendientes que se perderían al quitarlo |

`services/channels/` los acepta y los ejecuta, y `workers/channel_tasks.py` los atiende en la cola `licensing`.
`services/connections/reconciliation.py` recupera los pedidos cuyo aviso se perdió. Corre en la cola `channels`, atendida por
`admin-channel-worker`, para que una suspensión no espere a un canal.
`gateway_main.py` es `channel-gateway`: recibe los avisos de Rappi y le habla a los canales por cada comercio, con la misma imagen en otro
proceso. La operación está en [`channel-integrations.md`](../../docs/runbooks/channel-integrations.md).

Los usuarios de un comercio viven en su Medusa, y `services/tenants/users.py` los cambia ahí en la misma solicitud.
La contraseña temporal sale una sola vez en la respuesta: no se guarda ni se registra.

| Operación, bajo `/admin/tenants/{tenant_id}/users` | Uso |
|---|---|
| `GET`, `POST` | Listar, y crear con contraseña temporal |
| `PATCH /{user_id}`, `DELETE /{user_id}` | Cambiar el rol y revocar |
| `POST /{user_id}/temporary-password` | Reemplazar la contraseña |

### Stack local con Convoy, n8n y Traefik

El perfil de Compose `integrations` agrega PostgreSQL de Convoy/n8n, Convoy, n8n y Traefik con file
provider:

```bash
docker compose --env-file apps/admin-api/.env \
  -f infra/compose/docker-compose.yml --profile integrations up --build -d
```

El perfil no reemplaza el modo `fake`; para usarlo se configuran `INTEGRATIONS_MODE=sandbox` (o
`production`) y las URLs/credenciales reales en `.env`. El worker sigue siendo el único servicio con
socket de Docker. Los dos workers comparten el volumen `traefik-dynamic`; el archivo
`webhook-{slug}-{channel}.yaml` se escribe de forma atómica y Traefik lo lee con file provider.
`WEBHOOKS_HOST` debe resolver al puerto 80 de Traefik (en local, `webhooks.localhost`).

Antes del primer uso del perfil `integrations`:

1. Iniciar el stack con el perfil y completar el bootstrap de Convoy para obtener un personal API
   key y el `organisationID`; cargar `CONVOY_PERSONAL_API_KEY` y `CONVOY_ORGANISATION_ID`.
2. Crear un API key de n8n en la UI y cargar `N8N_API_KEY`; configurar `N8N_WEBHOOK_BASE_URL` con
   una URL alcanzable por Convoy (`http://n8n:5678` en Compose).
3. No hace falta licencia: todos los tenants comparten un proyecto de Convoy (`platform-ingestion`) y la
   instancia de n8n. Convoy sin licencia admite 2 proyectos; si ya están ocupados por otros, el alta
   falla con `CONVOY_PROJECT_LIMIT`.
4. Ejecutar `alembic upgrade head` en la API.

El runbook operativo está en [`docs/runbooks/webhook-ingestion.md`](../../docs/runbooks/webhook-ingestion.md).

## Autenticación y contrato

Las rutas de `/admin` exigen la sesión de un operador (cookie del Panel Admin). El rol de lectura solo
consulta. Con `APP_ENV=local` y `AUTH_MODE=dev` se acepta también `Authorization: Bearer` con
`DEV_BEARER_TOKEN`. Ver el [runbook del panel](../../docs/runbooks/admin-panel.md).

Las consultas del panel están en [`specs/006-admin-panel/contracts`](../../specs/006-admin-panel/contracts/):
`GET /admin/tenants` (búsqueda, filtros y páginas), `GET /admin/plans`, `GET /admin/tenants/{tenant_id}/users` y
`POST /admin/tenants/{tenant_id}/health-checks`, que no modifica el comercio y admite el rol de lectura.
`PATCH /admin/tenants/{tenant_id}` cambia el nombre visible, primero en Medusa. `/admin/operators` administra a
los operadores y `GET /admin/activity` consulta lo que hicieron.

El contrato de referencia está en
[`specs/001-tenant-provisioning/contracts/admin-api.openapi.yaml`](../../specs/001-tenant-provisioning/contracts/admin-api.openapi.yaml).
Las operaciones de creación y reintento de provisioning requieren `Idempotency-Key`; la
baja definitiva de tenants queda fuera de este alcance.

## Pruebas

```bash
cd apps/admin-api
source .venv/bin/activate
pytest -q
pytest -q -m contract
pytest -q -m integration
ruff check .
mypy src
```

Las pruebas de integración usan SQLite en memoria para ejecutarse sin Docker. Los fixtures de
testcontainers para PostgreSQL y Redis se activan si hay un daemon de Docker disponible; si no, se
omiten. La suite cubre alta, idempotencia, autenticación, selección de canales, fallo, rollback,
reintentos, limpieza y ausencia de secretos en la base y en los logs.

Si pytest no puede acceder a Docker, las pruebas de PostgreSQL también corren contra un servidor ya
levantado. Cada prueba crea y borra su propia base:

```powershell
docker compose -f infra/compose/docker-compose.test.yml up -d --wait
$env:TEST_POSTGRES_URL = "postgresql://postgres:postgres_test@localhost:55433/postgres"
$env:TEST_REDIS_URL = "redis://127.0.0.1:56379/5"
```

`TEST_REDIS_URL` es para los límites de los canales: borra esa base de Redis, así que nunca debe ser la de la plataforma. Usar
`127.0.0.1`: en Windows, `localhost` tarda más que la espera de un segundo y las pruebas fallan. Sin la variable, se omiten.

Las pruebas de ingesta de SPEC-002 agregan contratos de Convoy/n8n/Medusa con `respx`, ejecución de
los nodos Code de las plantillas con Node.js y del servicio TypeScript de Medusa, pruebas de source
config/rutas/métricas/entregas/alertas con fakes y reconciliación. La prueba de PostgreSQL de la
migración de pedidos y los fixtures testcontainers se omiten si el proceso de pytest no puede
acceder al daemon de Docker. La prueba de humo real con Convoy/n8n/Traefik/Medusa es opcional y
requiere los tokens de bootstrap; los pasos están en el quickstart de SPEC-002.

Para el perfil local `integrations`, usar `SECRET_STORE=local` con el volumen compartido
`admin-secrets` (API y los dos workers) de modo que la API pueda guardar el HMAC y los
workers leerlo. En producción se requiere un gestor de secretos compartido o un servicio que
ejecute la actualización en el worker; el socket de Docker sigue estando solo en `admin-worker`.

## Seguridad

- Los secretos por tenant se generan en el worker y se referencian en `secret_references`; la base de
  plataforma no guarda valores. El HMAC del canal, el secreto del
  endpoint y el token interno de Medusa viven en el gestor de secretos.
- Los logs estructurados redactan claves sensibles.
- El contenedor de la API no monta el socket de Docker.
- Los `.env` y `.venv` están ignorados; los contenedores no copian el `.venv`.
- Las contraseñas temporales de los usuarios iniciales se generan con las operaciones de usuarios del comercio.

## Gestión de estados del pedido (SPEC-003)

`POST /admin/tenants` acepta `order_states` opcional con estados custom para aplicar durante el
provisioning. El intento conserva el request en `request_snapshot` y el worker ejecuta el paso
`order_state_catalog` después de `medusa_bootstrap`. El catálogo y el historial viven en el Medusa
del tenant; la base de plataforma no los duplica.

La API administrativa expone:

```http
GET  /admin/tenants/{tenant_id}/order-states?version=
GET  /admin/tenants/{tenant_id}/order-states/versions
POST /admin/tenants/{tenant_id}/order-states
```

El `POST` crea una versión inmutable con `base_version`, estados adicionales o de reemplazo y
`Idempotency-Key`. Los errores de dominio usan `STATE_CATALOG_VERSION_CONFLICT`,
`STATE_KEY_CONFLICT`, `STATE_REPLACEMENT_NOT_ALLOWED`, `INVALID_STATE_CATALOG` y `STATE_NOT_FOUND`.
El detalle está en [`specs/003-order-state-management`](../../specs/003-order-state-management/spec.md)
y el runbook en [`docs/runbooks/order-states.md`](../../docs/runbooks/order-states.md).

El mapeo de estados nativos sigue en n8n. `ChannelSourceProfile.status_map` y `profile_version` se
inyectan en la plantilla como `__STATUS_MAP__`/`__MAPPING_VERSION__`; el pedido guarda
`mapping_version`. Un `raw_status` desconocido conserva el último estado válido y no agrega una
transición.

## Notificaciones (SPEC-004)

`/internal/notifications` es el gateway entre los tenants y Novu. Identifica al tenant por su
`X-Notifications-Token`, del que solo guarda el hash, y construye los identificadores de Novu: un tenant
no puede usar los de otro. Es el único servicio que recibe `NOVU_SECRET_KEY`, junto con el worker. No
debe publicarse en internet.

- `services/notifications/`: gateway, credenciales de comerciantes, ciclo de vida, habilitación de tenants
  existentes y aviso de fallos de ingesta.
- `GET /metrics` agrega `admin_api_notification_attempts_total`, por canal y resultado, y
  `admin_api_notification_latency_seconds`.
- Los registros ocultan claves sensibles y, dentro de cualquier texto, los emails y los tokens de enlace.

La operación está en [`docs/runbooks/notifications.md`](../../docs/runbooks/notifications.md).

## Licencias y suspensión (SPEC-008)

| Endpoint, bajo `/admin/tenants/{tenant_id}` | Uso |
|---|---|
| `GET /license` | Estado, plan, canales, diferencias con Keygate y operación en curso |
| `POST /suspend`, `POST /reactivate` | Aceptan la operación y responden `202` |
| `GET /license-operations/{id}`, `POST .../retry` | Avance por paso y reintento |
| `PUT /plan` | Cambio de plan, en la misma solicitud |
| `GET /license-audit` | Historial |

- `services/licensing/`: límites, operaciones, ejecución por pasos, cambio de plan y auditoría.
- `workers/license_tasks.py`: cola `licensing`, atendida por `admin-license-worker`. `admin-worker` agenda
  cada minuto la recuperación de operaciones abandonadas.
- `python -m admin_api.scripts.delete_initial_passwords` borra las contraseñas iniciales que guardaban las versiones
  anteriores.
- `python -m admin_api.scripts.operators create-admin --email <correo>` crea el primer operador del Panel Admin, y
  `reset-access` recupera a uno que perdió su acceso.
- `python -m admin_api.scripts.bootstrap_keygate_plans` crea en Keygate los planes que falten.
- `python -m admin_api.scripts.channel_load` manda 1.000 pedidos del simulador a un comercio de prueba, con fallas, y compara los dos al final.
  Lleva unos 5 minutos. Las opciones están al principio del archivo.

La operación está en
[`docs/runbooks/license-suspension.md`](../../docs/runbooks/license-suspension.md).
