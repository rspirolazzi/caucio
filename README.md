# Plataforma Omnicanal de Pedidos Ecommerce LATAM

Monorepo de la plataforma. La implementación actual cubre el **control plane de alta de tenants**
(SPEC-001) y la **ingesta de webhooks de pedidos** (SPEC-002): API administrativa, worker de
provisioning, rollback, reintentos, runtime Medusa por tenant, ruteo Convoy/n8n/Traefik y
configuración de canales. El Panel Admin (SPEC-005), los estados custom (SPEC-003) y la compilación
de la APK (SPEC-006) no forman parte de esta entrega.

## Componentes

- [`apps/admin-api`](apps/admin-api/README.md): API FastAPI, worker Celery, modelos y migraciones de
  la base de plataforma; incluye source config, métricas, entregas y alertas de ingesta.
- [`apps/medusa-tenant`](apps/medusa-tenant/README.md): imagen Medusa 2.x por tenant, migración de
  estados canónicos, ingesta interna de pedidos y endpoints internos de usuario/alertas.
- [`infra/compose`](infra/compose/docker-compose.yml): PostgreSQL de plataforma y de tenants, Redis,
  API y worker; el perfil `integrations` agrega Convoy, n8n, Traefik y sus bases. El worker es el
  único servicio con socket de Docker.
- [`automation/n8n/templates`](automation/n8n/templates): registro versionado de plantillas de
  workflows por canal, con el pipeline de firma/normalización/Medusa.
- [`specs/001-tenant-provisioning`](specs/001-tenant-provisioning/spec.md): especificación, plan,
  tareas y contratos del alta de tenants.
- [`specs/002-webhook-ingestion`](specs/002-webhook-ingestion/spec.md): especificación, plan,
  tareas, contratos y quickstart de la ingesta de webhooks.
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

La API queda en `http://localhost:8000`. La guía de validación completa del alta está en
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
- [Documento técnico](docs/TECHNICAL_DOCUMENT.md)
- [Constitución del proyecto](.specify/memory/constitution.md)
