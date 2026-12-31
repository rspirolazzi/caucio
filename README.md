# Plataforma Omnicanal de Pedidos Ecommerce LATAM

Monorepo de la plataforma. La implementación actual cubre el **control plane de alta de tenants**
(SPEC-001), la **ingesta de webhooks de pedidos** (SPEC-002), los **estados del pedido** (SPEC-003) y
las **notificaciones** (SPEC-004), cuya bandeja en la aplicación espera Novu 3.22.0, y las **licencias y
suspensión** de comercios (SPEC-008). El **Panel Admin** (SPEC-005) permite a los operadores dar de alta
comercios, consultarlos, suspenderlos, cambiarles el plan, y manejar sus canales y usuarios; también revisar la
entrada de pedidos y la actividad. El **Panel Usuario** (SPEC-006) es la aplicación web y de Android con la que cada
comercio sigue sus pedidos, cambia su estado y administra su equipo, sus avisos y sus estados.

## Componentes

- [`apps/admin-api`](apps/admin-api/README.md): API FastAPI, worker Celery, modelos y migraciones de
  la base de plataforma; incluye source config, métricas, entregas y alertas de ingesta.
- [`apps/medusa-tenant`](apps/medusa-tenant/README.md): imagen Medusa 2.x por tenant, migración de
  estados canónicos, ingesta interna de pedidos y endpoints internos de usuario/alertas.
- [`apps/admin-panel`](apps/admin-panel/README.md): interfaz Next.js del Panel Admin.
- [`apps/user-panel`](apps/user-panel/README.md): aplicación Expo del Panel Usuario, para web y Android.
- `apps/tracking-page`: página pública donde el consumidor sigue su pedido y elige sus avisos.
- [`apps/channel-simulator`](apps/channel-simulator/README.md): hace de Rappi y PedidosYa en pruebas y demos.
- [`automation/novu`](automation/novu): bootstrap de workflows y prueba previa de Novu.
- [`infra/compose`](infra/compose/docker-compose.yml): PostgreSQL de plataforma y de tenants, Redis,
  API y dos workers; el perfil `integrations` agrega Convoy, n8n, Novu, Keygate, Traefik, los dos paneles, la página de seguimiento y sus bases. `admin-worker` es el
  único servicio con socket de Docker.
- [`automation/n8n/templates`](automation/n8n/templates): registro versionado de plantillas de
  workflows por canal, con el pipeline de firma/normalización/Medusa.
- [`specs/001-tenant-provisioning`](specs/001-tenant-provisioning/spec.md): especificación, plan,
  tareas y contratos del alta de tenants.
- [`specs/002-webhook-ingestion`](specs/002-webhook-ingestion/spec.md): especificación, plan,
  tareas, contratos y quickstart de la ingesta de webhooks.
- [`specs/003-order-state-management`](specs/003-order-state-management/spec.md) y
  [`specs/004-order-notifications`](specs/004-order-notifications/spec.md): estados y notificaciones.
- [`specs/005-license-suspension`](specs/005-license-suspension/spec.md): licencias, planes y suspensión
  (SPEC-008).
- [`specs/006-admin-panel`](specs/006-admin-panel/spec.md): Panel Admin (SPEC-005).
- [`specs/007-user-panel`](specs/007-user-panel/spec.md): Panel Usuario (SPEC-006).
- [`docs`](docs/TECHNICAL_DOCUMENT.md): documento técnico y runbooks operativos.

## Puesta en marcha

Requisitos: Python 3.12, Docker Engine y Docker Compose. Cada proyecto Python usa su propio `.venv`.

```bash
cd apps/admin-api
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
cd ../..
cp apps/admin-api/.env.example apps/admin-api/.env
# completar los CHANGE_ME
docker compose --env-file apps/admin-api/.env \
  -f infra/compose/docker-compose.yml up --build -d
docker compose --env-file apps/admin-api/.env \
  -f infra/compose/docker-compose.yml exec admin-fastapi alembic upgrade head
```

La API queda en `http://localhost:8000`. Para abrir el Panel Admin, ver su
[runbook](docs/runbooks/admin-panel.md#puesta-en-marcha). La guía de validación completa del alta está en
[`specs/001-tenant-provisioning/quickstart.md`](specs/001-tenant-provisioning/quickstart.md).

Para levantar Convoy, n8n y Traefik del perfil de integración, cargar las variables
`CONVOY_*`, `N8N_*`, `WEBHOOKS_HOST` y `TRAEFIK_DYNAMIC_DIR` en `apps/admin-api/.env` y ejecutar:

```bash
docker compose --env-file apps/admin-api/.env \
  -f infra/compose/docker-compose.yml --profile integrations up --build -d
```

La guía de ingesta y su runbook están en
[`specs/002-webhook-ingestion/quickstart.md`](specs/002-webhook-ingestion/quickstart.md) y
[`docs/runbooks/webhook-ingestion.md`](docs/runbooks/webhook-ingestion.md).

## Documentación

- [README de admin-api](apps/admin-api/README.md)
- [README de medusa-tenant](apps/medusa-tenant/README.md)
- [Runbook de provisioning](docs/runbooks/tenant-provisioning.md)
- [Runbook de notificaciones](docs/runbooks/notifications.md)
- [Runbook de licencias y suspensión](docs/runbooks/license-suspension.md)
- [Runbook del Panel Usuario](docs/runbooks/user-panel.md)
- [Documento técnico](docs/TECHNICAL_DOCUMENT.md)
- [Constitución del proyecto](.specify/memory/constitution.md)
