---
description: "Lista de tareas para implementar el alta y el provisioning de tenants"
---

# Tareas: Alta de tenant (provisioning)

**Entrada**: Documentos de diseño en `/specs/001-tenant-provisioning/`

**Prerrequisitos**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/](contracts/) y [quickstart.md](quickstart.md)

**Pruebas**: Se incluyen tareas de prueba porque el plan técnico define la estrategia de pruebas y
cada historia de usuario tiene una prueba independiente. Las pruebas de cada historia se escriben
antes de su implementación y deben fallar primero.

**Organización**: Las tareas se agrupan por historia de usuario para que cada una se pueda
implementar, probar y validar de forma independiente.

## Formato: `[ID] [P?] [Story] Descripción`

- **[P]**: puede ejecutarse en paralelo con otras tareas; usa archivos distintos y no depende de una
  tarea incompleta.
- **[Story]**: `[US1]`, `[US2]` o `[US3]` para las fases de historia de usuario.
- Las tareas de Setup, Foundational y Polish no llevan etiqueta de historia.
- Cada descripción incluye la ruta exacta del archivo o directorio afectado.

## Convenciones de rutas

- Control plane Python: `apps/admin-api/src/admin_api/`.
- Pruebas del control plane: `apps/admin-api/tests/`.
- Runtime Medusa por tenant: `apps/medusa-tenant/`.
- Contenedores locales: `infra/compose/`.
- Plantillas de workflows: `automation/n8n/templates/`.
- Documentación de la funcionalidad: `specs/001-tenant-provisioning/`.

---

## Fase 1: Setup (Infraestructura compartida)

**Propósito**: inicializar el monorepo, las herramientas, los contenedores y la estructura de los
dos proyectos propios de esta funcionalidad.

- [X] T001 Crear la estructura base del monorepo `apps/admin-api/`, `apps/medusa-tenant/`, `infra/compose/` y `automation/n8n/templates/`, y el `.gitignore` raíz con `.env`, `.env.*`, `.venv/`, `__pycache__/`, `*.pem`, `*.key`, `secrets/` y `credentials/`
- [X] T002 Inicializar `apps/admin-api/pyproject.toml` con Python 3.12, las dependencias del plan y extras de desarrollo; crear el paquete `apps/admin-api/src/admin_api/` y el entorno local `apps/admin-api/.venv` con `python -m venv .venv` e instalar el proyecto en editable con `pip install -e '.[dev]'`
- [X] T003 [P] Crear `apps/admin-api/.env.example` con todas las claves requeridas y placeholders no sensibles: base de plataforma, base admin de tenants, Redis, OIDC/JWKS, `AUTH_MODE`, `DEV_BEARER_TOKEN`, URLs y tokens de Keygate, Convoy, n8n y Medusa, `INTEGRATIONS_MODE`, `SECRET_STORE`, `PLATFORM_DOMAIN`, `MEDUSA_IMAGE`, intervalos de healthcheck y broker de Celery
- [X] T004 [P] Inicializar `apps/medusa-tenant/` con Node 22 y Medusa 2.x: `apps/medusa-tenant/package.json`, `apps/medusa-tenant/src/`, `apps/medusa-tenant/.env.example` y `apps/medusa-tenant/Dockerfile`, dejando el punto de entrada para migraciones y bootstrap
- [X] T005 [P] Crear `apps/admin-api/Dockerfile` para Python 3.12 con usuario no root e instalación sin `.venv`, y `apps/admin-api/.dockerignore` excluyendo `.venv/`, `.env`, `secrets/`, `credentials/` y archivos de test
- [X] T006 [P] Crear `infra/compose/docker-compose.yml` y `infra/compose/docker-compose.test.yml` con `postgres-platform`, `postgres-tenants`, `redis`, `admin-fastapi` y `admin-worker`; el worker usa la misma imagen y es el único servicio con `/var/run/docker.sock`, nunca `admin-fastapi`
- [X] T007 [P] Configurar en `apps/admin-api/pyproject.toml` y `apps/admin-api/tests/` las herramientas de lint, formato, tipos y pytest (`ruff`, `mypy`, markers `contract`/`integration` y `apps/admin-api/tests/conftest.py` base) sin agregar lógica de negocio

**Checkpoint**: el esqueleto del proyecto, los contenedores y las herramientas están listos.

---

## Fase 2: Foundational (Prerrequisitos bloqueantes)

**Propósito**: infraestructura, modelos, contratos y servicios base que deben existir antes de
implementar cualquier historia de usuario.

**⚠️ CRÍTICO**: ninguna historia de usuario puede comenzar hasta completar esta fase.

- [X] T008 Implementar la base de plataforma en `apps/admin-api/src/admin_api/db/base.py`, `apps/admin-api/src/admin_api/db/session.py`, `apps/admin-api/alembic.ini` y `apps/admin-api/src/admin_api/db/migrations/env.py`, con engine/sesión async, metadata declarativa y migraciones Alembic
- [X] T009 Crear los modelos de `apps/admin-api/src/admin_api/domain/tenant.py` y `apps/admin-api/src/admin_api/domain/channels.py`, y la migración `apps/admin-api/src/admin_api/db/migrations/versions/0001_create_tenants_and_channels.py`, con estas reglas exactas: `tenants.id UUID PK`; `slug varchar(48) NOT NULL` único globalmente, regex `^[a-z0-9]([a-z0-9-]*[a-z0-9])?$`, longitud 3–48; `name varchar(255) NOT NULL`; `country_code char(2) NOT NULL CHECK (country_code IN ('AR','CL','PE','BO'))`; `plan_code varchar(64) NOT NULL`; `status` enum `provisioning|active|provisioning_failed|suspended`; `created_by varchar(255)`; `created_at` y `updated_at NOT NULL`; `tenant_channels` con `PRIMARY KEY (tenant_id, channel)`, `channel` enum `pedidosya|rappi|mercado_libre|glovo|uber_eats|cabify`, `credential_status` enum `pending_credentials|configured`, timestamps
- [X] T010 Crear los modelos de `apps/admin-api/src/admin_api/domain/provisioning.py` y la migración `apps/admin-api/src/admin_api/db/migrations/versions/0002_create_provisioning_attempts.py` para `provisioning_attempts` y `provisioning_steps` con estas reglas exactas: `id UUID PK`; `tenant_id UUID FK NOT NULL`; `idempotency_key varchar(128) NOT NULL UNIQUE`; `request_hash char(64) NOT NULL`; `request_snapshot jsonb NOT NULL`; `status` enum `queued|running|succeeded|failed`; `cleanup_status` enum `not_required|pending|running|succeeded|failed`; `current_step varchar(64)`; `failed_step varchar(64)`; `error_code varchar(64)`; `error_message text`; `triggered_by varchar(255)`; timestamps `created_at`, `started_at`, `finished_at`, `cleanup_started_at`, `cleanup_finished_at`, `updated_at`; índice parcial único por `tenant_id` para `status IN ('queued','running')` o `cleanup_status IN ('pending','running','failed')`; `provisioning_steps` con `step_key varchar(64)`, `step_order smallint`, `status` enum `pending|running|succeeded|failed|skipped|rolled_back|rollback_failed`, `attempts smallint`, timestamps, `UNIQUE (attempt_id, step_key)` e índice `(attempt_id, step_order)`
- [X] T011 Crear los modelos de `apps/admin-api/src/admin_api/domain/provisioning.py` y la migración `apps/admin-api/src/admin_api/db/migrations/versions/0003_create_tenant_resources.py` para `tenant_resources`, `secret_references` y `tenant_health_checks`: `tenant_resources` con `resource_type varchar(64)`, `resource_key varchar(128)`, `external_id varchar(255)`, `status` enum `creating|ready|deleting|deleted|delete_failed`, `metadata jsonb`, `UNIQUE (attempt_id, resource_type, resource_key)` e índice parcial único `(tenant_id, resource_type, resource_key)` para `status IN ('creating','ready','deleting')`; `secret_references` con `secret_name varchar(128)`, `store_reference varchar(255)`, `version integer`, `status` enum `active|deleted`, `UNIQUE (attempt_id, secret_name)`; `tenant_health_checks` con `component` enum `keygate|convoy|n8n|medusa`, `status` enum `healthy|unhealthy`, `checked_at`, `latency_ms integer` y `error_code varchar(64)`; todas con `tenant_id`/`attempt_id` y timestamps donde corresponda
- [X] T012 Implementar en `apps/admin-api/src/admin_api/domain/provisioning.py` y `apps/admin-api/src/admin_api/domain/channels.py` los enums de estado y las guardas de transición: no pasar a `active` sin healthchecks; registrar `provisioning_failed` de inmediato y mantenerlo durante la limpieza; permitir retry solo desde `provisioning_failed` con limpieza terminada; orden de pasos, estados de intento, limpieza, paso y recurso
- [X] T013 Implementar `apps/admin-api/src/admin_api/services/provisioning/idempotency.py` con normalización de slug (NFKD a ASCII, minúsculas, separadores a `-`, 3–48 y regex), hash SHA-256 del JSON canónico, replay por `Idempotency-Key` y detección de clave reutilizada con otro payload
- [X] T014 Implementar `apps/admin-api/src/admin_api/core/config.py` con pydantic-settings para DB/Redis, OIDC/JWKS, modo dev, URLs y claves de integración, `INTEGRATIONS_MODE`, almacén de secretos, dominio de plataforma, imagen Medusa y timeouts de healthcheck; fallar al arranque si faltan claves obligatorias
- [X] T015 Implementar el esqueleto FastAPI en `apps/admin-api/src/admin_api/main.py`, `apps/admin-api/src/admin_api/api/deps.py` y `apps/admin-api/src/admin_api/core/errors.py`: registro de routers, `GET /health`, dependencias de sesión y principal, y respuestas `application/problem+json` (RFC 9457) con códigos en inglés para 401/403/404/409/422/500/503
- [X] T016 Implementar `apps/admin-api/src/admin_api/core/logging.py` y middleware en `apps/admin-api/src/admin_api/main.py` con logs estructurados en inglés y contexto `tenant_id`, `provisioning_id`, `step` y `correlation_id`; redactar `Authorization`, secretos y contraseñas
- [X] T017 Implementar autenticación del operador en `apps/admin-api/src/admin_api/core/security.py` y `apps/admin-api/src/admin_api/api/deps.py`: JWT bearer validado contra OIDC/JWKS, permiso `platform_admin`, modo dev explícito por configuración y respuestas 401/403 sin filtrar tokens
- [X] T018 Configurar `apps/admin-api/src/admin_api/workers/celery_app.py` y `apps/admin-api/src/admin_api/workers/provisioning_tasks.py` con broker/resultado Redis, cola `provisioning`, `acks_late`, `task_reject_on_worker_lost` y tarea skeleton idempotente por `attempt_id`
- [X] T019 Definir en `apps/admin-api/src/admin_api/integrations/protocols.py` el `ProvisioningContext` y los protocolos `KeygateAdapter`, `ConvoyAdapter`, `N8nAdapter`, `MedusaAdapter`, `PostgresAdmin`, `DockerRuntime`, `SecretStore` y `HealthProbe`, incluyendo `ExternalRef`, `HealthResult`, `ContainerSpec`, `SecretRef` y `UserSpec`
- [X] T020 Implementar en `apps/admin-api/tests/fakes/` adaptadores falsos configurables (fallo por paso, latencia y duplicados) y en `apps/admin-api/tests/conftest.py` fixtures de PostgreSQL/Redis con testcontainers, cliente API, principal de operador y aislamiento de secretos

**Checkpoint**: modelos, API base, autenticación, cola, contratos y fakes están listos; las historias
pueden comenzar.

---

## Fase 3: Historia de Usuario 1 — Alta completa de un tenant operable (Prioridad: P1) 🎯 MVP

**Objetivo**: un operador crea un tenant con al menos un canal y el sistema lo provisiona hasta
`active`, con licencia, usuarios iniciales, componentes referenciados y healthchecks superados.

**Prueba independiente**: crear un tenant con adaptadores falsos, verificar la respuesta 201 en menos
de 5 segundos, seguir el intento hasta `active`, verificar recursos y ausencia de secretos en DB y
logs. No requiere US2 ni US3.

### Pruebas de la Historia de Usuario 1

- [X] T021 [P] [US1] Agregar en `apps/admin-api/tests/contract/test_admin_tenants.py` pruebas de contrato para `POST /admin/tenants`, `GET /admin/tenants/{tenant_id}`, `GET .../provisioning-attempts` y `GET .../{attempt_id}`: 201, `Location`, `Idempotent-Replayed`, 409 de slug/idempotencia, 422 `Problem`, 401/403 y validación contra `contracts/admin-api.openapi.yaml`
- [X] T022 [P] [US1] Agregar en `apps/admin-api/tests/unit/test_tenant_intake.py` pruebas unitarias de slug, colisión de slug, replay de idempotencia, request hash, país, roles, máximo tres usuarios iniciales y redacción de secretos
- [X] T023 [P] [US1] Agregar en `apps/admin-api/tests/integration/test_provisioning_happy_path.py` la prueba con adaptadores falsos y PostgreSQL/Redis reales: alta, encolado, pipeline, activación, licencia, canales, usuarios iniciales, referencias, healthchecks y ausencia de secretos; incluir el caso de healthcheck fallido que no activa el tenant

### Implementación de la Historia de Usuario 1

- [X] T024 [US1] Implementar en `apps/admin-api/src/admin_api/schemas/tenants.py`, `apps/admin-api/src/admin_api/schemas/provisioning.py` y `apps/admin-api/src/admin_api/schemas/errors.py` los schemas Pydantic del contrato: `name` 1–255; `country_code` `AR|CL|PE|BO`; `plan_code` 1–64; `channels` mínimo 1, único y del enum; `initial_users` máximo 3, único, email válido y rol `admin|write|read`; y los modelos de tenant, intento, pasos, recursos, health, `Problem` y `FieldError`
- [X] T025 [US1] Implementar en `apps/admin-api/src/admin_api/services/provisioning/intake.py` la creación transaccional de tenant, `tenant_channels`, `provisioning_attempts` y `request_snapshot`; slug único; replay por `Idempotency-Key` y `request_hash`; rechazo 409 de clave reutilizada o intento bloqueante; sin llamadas externas en el request
- [X] T026 [US1] Implementar en `apps/admin-api/src/admin_api/api/v1/admin_tenants.py` y registrar en `apps/admin-api/src/admin_api/main.py` los endpoints `POST /admin/tenants`, `GET /admin/tenants/{tenant_id}`, `GET .../provisioning-attempts` y `GET .../{attempt_id}`; `Idempotency-Key` obligatorio en POST; 201 con `Location` e `Idempotent-Replayed`; errores del contrato; encolar el primer intento
- [X] T027 [US1] Implementar en `apps/admin-api/src/admin_api/services/provisioning/queries.py` el read model de `TenantDetail` y `ProvisioningAttemptDetail`: canales, `component_references`, `panel_users`, health más reciente, intento actual e historial, pasos y recursos; nunca exponer secretos
- [X] T028 [P] [US1] Implementar `apps/admin-api/src/admin_api/integrations/keygate.py` con `ensure_customer`, `ensure_license` y `health`; referencia externa `tenant_id`; plan validado por Keygate; licencia guardada como referencia a secreto; timeouts y errores transitorios/permanentes
- [X] T029 [P] [US1] Implementar `apps/admin-api/src/admin_api/integrations/convoy.py` con `ensure_project` (`owner_id = tenant_id`), `ensure_source`, `ensure_endpoint`, `ensure_subscription` y `health`; idempotencia por clave, solo canales seleccionados y sin credenciales de canal en el alta
- [X] T030 [P] [US1] Implementar `apps/admin-api/src/admin_api/integrations/n8n.py` y el registro `automation/n8n/templates/`: probe de capacidad de proyectos, `ensure_project`, `ensure_workflow` desde plantilla versionada y `health`; fallar con `N8N_PROJECTS_UNAVAILABLE` y registrar la versión de la plantilla en metadatos
- [X] T031 [P] [US1] Implementar `apps/admin-api/src/admin_api/integrations/postgres_admin.py` y `apps/admin-api/src/admin_api/services/provisioning/allocation.py`: crear/verificar rol y base `medusa_<slug>`, contraseña en SecretStore, conexión por PgBouncer en modo `session`, health; asignar DB index de Redis 1–15 y persistir `redis_index` o fallar explícitamente
- [X] T032 [P] [US1] Implementar `apps/admin-api/src/admin_api/integrations/secrets.py` con adaptador de Docker secrets (y modo local/test) para `put`, `read`, `delete` y `health`; generar y nombrar los secretos `tenant_db_password`, `medusa_jwt_secret`, `medusa_cookie_secret`, `keygate_license_key` e `initial_user_password:<external_user_id>`; nunca escribir valores en DB ni logs
- [X] T033 [P] [US1] Implementar `apps/admin-api/src/admin_api/integrations/docker_runtime.py`: `ensure_container` con nombre `medusa-backend-<slug>`, imagen, red interna, `--memory=512m --cpus=1`, variables no secretas, referencias a secretos, etiquetas Traefik para `{slug}.{platform_domain}`, `remove_container`, `get_status` y `wait_healthy`; idempotente y con Docker socket solo en el worker
- [X] T034 [P] [US1] Implementar `apps/admin-api/src/admin_api/integrations/medusa.py`: `ensure_instance`, `run_bootstrap` (migraciones y estados canónicos), `ensure_initial_users` con roles `admin|write|read`, contraseña temporal en SecretStore, `must_change_password` y `health`; registrar referencias y no duplicar usuarios en reintentos
- [X] T035 [P] [US1] Implementar `apps/medusa-tenant/src/migrations/` y el bootstrap del runtime: estados canónicos `CREATED`, `IN_PREPARATION`, `READY`, `IN_TRANSIT`, `DELIVERED`, `CANCELLED`, `FAILED` con claves en inglés y labels en español vía i18n, estado inicial `CREATED`, extensión de roles `admin|write|read` y `must_change_password`; ejecutar migraciones antes de exponer `/health`
- [X] T036 [US1] Implementar en `apps/admin-api/src/admin_api/services/provisioning/orchestrator.py` y `steps.py` el pipeline feliz: persistir pasos, secretos, base/rol/Redis, Keygate, Convoy, n8n, Medusa, usuarios y healthchecks; activar el tenant solo tras todas las verificaciones; usar operaciones idempotentes y registrar `tenant_resources` y `secret_references`
- [X] T037 [P] [US1] Implementar `apps/admin-api/src/admin_api/services/provisioning/health.py` con `HealthProbe` para Keygate `/health`, Convoy `/health`, n8n `/healthz` y Medusa `/health`; polling configurable, timeout, persistencia en `tenant_health_checks` y gate final de activación
- [X] T038 [US1] Implementar `apps/admin-api/src/admin_api/workers/provisioning_tasks.py` con la tarea `provision_tenant` que carga el intento, lo marca `running`, ejecuta el orquestador y persiste estados; idempotente ante reentrega y sin marcar `active` sin healthchecks
- [X] T039 [US1] Implementar en `apps/admin-api/src/admin_api/services/provisioning/orchestrator.py` y `apps/admin-api/src/admin_api/workers/provisioning_tasks.py` el límite de error básico: ante cualquier fallo de paso o healthcheck marcar el tenant `provisioning_failed` de inmediato, registrar `failed_step`/`error_code`, dejar `cleanup_status = pending` y no marcar `active`; el rollback completo se implementa en US3
- [X] T040 [US1] Agregar en `apps/admin-api/src/admin_api/services/provisioning/steps.py` y `apps/admin-api/src/admin_api/workers/provisioning_tasks.py` logs estructurados por paso con `tenant_id`, `provisioning_id`, `step` y estado, sin secretos; cubrir la ruta de error básica

**Checkpoint**: US1 funciona y se puede validar de forma independiente.

---

## Fase 4: Historia de Usuario 2 — Provisionar solo los canales seleccionados (Prioridad: P2)

**Objetivo**: el alta prepara fuentes y workflows únicamente para los canales elegidos y muestra el
estado de credenciales pendientes sin bloquear el provisioning.

**Prueba independiente**: crear dos tenants con subconjuntos de canales distintos y verificar que
cada uno tiene solo los recursos de sus canales; un canal sin credenciales no impide la activación.

- [X] T041 [P] [US2] Agregar en `apps/admin-api/tests/integration/test_channel_selection.py` y `apps/admin-api/tests/contract/test_channel_selection.py` pruebas con dos tenants y subconjuntos distintos: solo los canales seleccionados tienen sources/subscriptions y workflows; los no seleccionados no aparecen en el detalle; un canal sin credenciales completa el alta y queda `pending_credentials`
- [X] T042 [US2] Añadir en `apps/admin-api/src/admin_api/schemas/tenants.py`, `apps/admin-api/src/admin_api/services/provisioning/intake.py` y `apps/admin-api/src/admin_api/core/errors.py` la validación de selección de canales: al menos uno, únicos y valores del enum de seis canales; devolver 422 con `VALIDATION_ERROR` y detalle por campo para lista vacía o canal inválido
- [X] T043 [US2] Agregar en `apps/admin-api/src/admin_api/services/provisioning/steps.py`, `apps/admin-api/src/admin_api/integrations/convoy.py` e `apps/admin-api/src/admin_api/integrations/n8n.py` una guarda explícita para que solo se provisionen canales presentes en `tenant_channels`; no consultar credenciales de canal y no crear recursos para canales no seleccionados
- [X] T044 [US2] Exponer en `apps/admin-api/src/admin_api/services/provisioning/queries.py` y `apps/admin-api/src/admin_api/schemas/provisioning.py` los canales seleccionados con `credential_status` (`pending_credentials|configured`); asegurar que el detalle no muestre canales no seleccionados y que el alta no requiera credenciales
- [X] T045 [US2] Implementar en `apps/admin-api/src/admin_api/integrations/n8n.py` y `automation/n8n/templates/` el mapeo de template por canal, el registro de la versión usada en `tenant_resources.metadata` y la clonación de workflows solo para los canales seleccionados

**Checkpoint**: las historias US1 y US2 funcionan de forma independiente.

---

## Fase 5: Historia de Usuario 3 — Recuperación ante fallos sin recursos huérfanos (Prioridad: P3)

**Objetivo**: un fallo deja al tenant en `provisioning_failed` de inmediato, ejecuta el rollback en
segundo plano, permite reintentar la limpieza y el alta sin duplicar recursos.

**Prueba independiente**: inducir fallos en cada paso, verificar la limpieza y el reintento; confirmar
que no quedan recursos huérfanos ni duplicados.

- [X] T046 [P] [US3] Agregar en `apps/admin-api/tests/integration/test_provisioning_failure.py` pruebas de fallo en cada paso: tenant `provisioning_failed` inmediato, limpieza pendiente/en curso/completada, recursos eliminados sin huérfanos, reintento de limpieza, retry de provisioning, idempotencia y ausencia de secretos
- [X] T047 [P] [US3] Agregar en `apps/admin-api/tests/contract/test_provisioning_retry.py` pruebas de contrato para `POST /admin/tenants/{tenant_id}/provisioning-attempts` (201/409) y `POST .../cleanup-retries` (202/409), con códigos `Problem` y estados de limpieza
- [X] T048 [P] [US3] Agregar en `apps/admin-api/tests/unit/test_rollback.py` pruebas de orden de rollback, idempotencia, transiciones de limpieza, un solo intento bloqueante y tolerancia a recursos ya eliminados
- [X] T049 [US3] Extender el manejo de fallos en `apps/admin-api/src/admin_api/services/provisioning/orchestrator.py` para encolar la limpieza en `apps/admin-api/src/admin_api/workers/provisioning_tasks.py`: marcar tenant `provisioning_failed` antes de la limpieza, intento `failed` con `cleanup_status = pending`, registrar paso/error y no esperar el rollback
- [X] T050 [US3] Implementar en `apps/admin-api/src/admin_api/services/provisioning/rollback.py` el rollback en orden inverso con operaciones idempotentes: liberar recursos, secretos, base/rol, contenedor, usuarios iniciales y DB index; actualizar `tenant_resources.status`, `secret_references.status`, `cleanup_status` y tolerar recursos ausentes o limpieza parcial
- [X] T051 [P] [US3] Implementar en `apps/admin-api/src/admin_api/integrations/keygate.py` `revoke_license` y `delete_customer` para el rollback; tolerar recursos ausentes y no usar estas operaciones para la baja por impago
- [X] T052 [P] [US3] Implementar en `apps/admin-api/src/admin_api/integrations/convoy.py` `delete_project` para el rollback, eliminando proyecto y recursos hijos de forma idempotente
- [X] T053 [P] [US3] Implementar en `apps/admin-api/src/admin_api/integrations/n8n.py` `delete_project` y la limpieza de workflows del tenant en el rollback, sin tocar proyectos de otros tenants
- [X] T054 [P] [US3] Implementar en `apps/admin-api/src/admin_api/integrations/medusa.py` y `apps/admin-api/src/admin_api/integrations/docker_runtime.py` la eliminación de usuarios iniciales, contenedor y ruta asociada en el rollback; tolerar instancias ausentes
- [X] T055 [P] [US3] Implementar en `apps/admin-api/src/admin_api/integrations/postgres_admin.py` y `apps/admin-api/src/admin_api/integrations/secrets.py` la eliminación de base, rol, contraseña y secretos referenciados en el rollback; tolerar recursos ausentes y registrar referencias eliminadas
- [X] T056 [US3] Implementar en `apps/admin-api/src/admin_api/workers/provisioning_tasks.py` y `apps/admin-api/src/admin_api/services/provisioning/rollback.py` la tarea de limpieza en segundo plano con transiciones `pending → running → succeeded|failed`, reintentos y sin crear un intento nuevo
- [X] T057 [US3] Implementar en `apps/admin-api/src/admin_api/api/v1/admin_tenants.py` y `apps/admin-api/src/admin_api/services/provisioning/intake.py` el endpoint y servicio de retry `POST /admin/tenants/{tenant_id}/provisioning-attempts`: validar tenant `provisioning_failed` y limpieza completada, copiar el snapshot, crear intento nuevo con `Idempotency-Key`, estado `provisioning` y encolar; 409 para estados no permitidos
- [X] T058 [US3] Implementar `POST /admin/tenants/{tenant_id}/provisioning-attempts/{attempt_id}/cleanup-retries` en `apps/admin-api/src/admin_api/api/v1/admin_tenants.py` y `apps/admin-api/src/admin_api/services/provisioning/intake.py`: solo permitir limpieza `failed`, reiniciar a `pending`/`running`, encolar y devolver 202; no crear intento ni recursos nuevos
- [X] T059 [US3] Ampliar `apps/admin-api/src/admin_api/services/provisioning/queries.py` y los schemas para exponer `cleanup_status`, `retryable`, `failed_step`, `error_code` y el detalle de recursos/secretos referenciados (nunca valores) en el intento actual y el historial
- [X] T060 [US3] Aplicar en `apps/admin-api/src/admin_api/services/provisioning/intake.py` y `apps/admin-api/src/admin_api/domain/provisioning.py` las guardas de concurrencia e idempotencia: un solo intento bloqueante por tenant, limpieza pendiente/en curso/fallida bloquea retry, violaciones de índice único devuelven 409 y la reentrega es segura
- [X] T061 [US3] Configurar en `apps/admin-api/src/admin_api/workers/celery_app.py` y `apps/admin-api/src/admin_api/workers/provisioning_tasks.py` `acks_late`, rechazo ante pérdida de worker, reintentos acotados de tareas y recuperación de intentos atascados en `running` al reiniciar el worker

**Checkpoint**: todas las historias se pueden validar de forma independiente.

---

## Fase 6: Polish y preocupaciones transversales

**Propósito**: observabilidad, documentación, pruebas adicionales, seguridad y validación final.

- [X] T062 [P] Agregar en `apps/admin-api/src/admin_api/core/metrics.py` y en API/worker las métricas Prometheus de intentos, duración por paso, fallos y limpieza; completar el logging estructurado con los campos definidos en `research.md`
- [X] T063 [P] Agregar en `apps/admin-api/tests/contract/test_providers.py` pruebas de contrato de los adaptadores contra servidores HTTP falsos con `respx`, y en `apps/admin-api/tests/unit/test_log_redaction.py` pruebas de redacción de secretos
- [X] T064 [P] Verificar y ajustar `.gitignore`, `apps/admin-api/.dockerignore` e `infra/compose/docker-compose.yml`: `.venv` no se versiona ni se copia a imágenes, solo el worker tiene Docker socket, ningún secreto queda en imágenes o repositorio y `.env.example` está versionado
- [X] T065 [P] Actualizar `apps/admin-api/README.md`, `apps/medusa-tenant/README.md` y `apps/admin-api/.env.example` con instalación, `.venv`, Docker, variables, seguridad y operación local
- [X] T066 [P] Ejecutar todos los escenarios de [quickstart.md](quickstart.md) (archivo `specs/001-tenant-provisioning/quickstart.md`) en modo fake y corregir diferencias de comandos, respuestas o configuración
- [X] T067 [P] Ejecutar `pytest`, `ruff` y `mypy` en `apps/admin-api` con el `.venv` local, corregir hallazgos y validar la conformidad del OpenAPI
- [X] T068 [P] Agregar en `apps/admin-api/tests/integration/test_provisioning_performance.py` la verificación de `POST /admin/tenants` en menos de 5 segundos, timeouts de healthcheck y comportamiento con el límite de 5 tenants
- [X] T069 [P] Actualizar `docs/TECHNICAL_DOCUMENT.md` y crear `docs/runbooks/tenant-provisioning.md` con el flujo de alta, rollback, reintentos, secretos y operación

---

## Dependencias y orden de ejecución

### Dependencias entre fases

- **Setup (Fase 1)**: no depende de nada; puede comenzar de inmediato.
- **Foundational (Fase 2)**: depende de Setup y bloquea todas las historias.
- **US1 (Fase 3)**: depende de Foundational; no depende de US2 ni US3.
- **US2 (Fase 4)**: depende de US1 porque modifica `apps/admin-api/src/admin_api/services/provisioning/steps.py`,
  `apps/admin-api/src/admin_api/integrations/convoy.py`, `apps/admin-api/src/admin_api/integrations/n8n.py`, `apps/admin-api/src/admin_api/services/provisioning/queries.py` y schemas
  creados en US1. Las pruebas T041 pueden escribirse antes.
- **US3 (Fase 5)**: depende de US1 porque extiende el orquestador, el worker, el read model y los
  adaptadores; las tareas de eliminación T051–T055 pueden desarrollarse en paralelo después de
  Foundational.
- **Polish (Fase 6)**: depende de las historias que se quieran entregar.

### Dependencias entre historias

- **US1 (P1)**: puede comenzar después de Foundational; es el MVP.
- **US2 (P2)**: se apoya en US1 para la selección de canales y la visibilidad; no debe ejecutarse
  en paralelo sobre los mismos archivos sin coordinación.
- **US3 (P3)**: se apoya en US1/T039 para el estado fallido y el worker; no debe ejecutarse en
  paralelo sobre los mismos archivos sin coordinación.

### Dentro de cada historia

1. Escribir primero las pruebas de la historia y verificar que fallan.
2. Implementar modelos/esquemas y servicios antes de los endpoints.
3. Implementar adaptadores antes de integrarlos al orquestador.
4. Implementar el orquestador antes de la tarea Celery y de la limpieza.
5. Cerrar la historia con su checkpoint de prueba independiente.

## Oportunidades de paralelización

- **Setup**: T003, T004, T005, T006 y T007 pueden ejecutarse en paralelo después de T001–T002.
- **Foundational**: T013, T014, T016, T017 y T019 son archivos independientes y pueden avanzar en
  paralelo; T020 depende de T019.
- **US1**: las pruebas T021, T022 y T023 pueden escribirse en paralelo. Los adaptadores T028–T035
  son archivos distintos y pueden implementarse en paralelo; el orquestador T036 espera a que estén
  disponibles.
- **US2**: la prueba T041 puede escribirse en paralelo con las tareas de US1; la implementación
  T042–T045 comparte archivos y debe secuenciarse.
- **US3**: las pruebas T046–T048 pueden escribirse en paralelo; las eliminaciones T051–T055 son
  archivos distintos y pueden implementarse en paralelo; T049–T050 y T056–T061 integran y deben
  coordinarse con el orquestador.
- **Polish**: T062–T065 y T068–T069 son archivos distintos; T066 y T067 requieren que la
  implementación esté completa.

## Ejemplos de ejecución paralela

### User Story 1

```text
En paralelo:
- T021 Contrato de endpoints
- T022 Unit tests de intake
- T023 Integración happy path
Luego, en paralelo:
- T028 KeygateAdapter
- T029 ConvoyAdapter
- T030 N8nAdapter
- T031 PostgresAdmin y Redis
- T032 SecretStore
- T033 DockerRuntime
- T035 medusa-tenant image
```

### User Story 3

```text
En paralelo, después de Foundational:
- T051 Keygate cleanup
- T052 Convoy cleanup
- T053 n8n cleanup
- T054 Medusa/Docker cleanup
- T055 PostgreSQL/SecretStore cleanup
```

## Estrategia de implementación

### MVP primero (Historia de Usuario 1)

1. Completar Fase 1 (Setup).
2. Completar Fase 2 (Foundational).
3. Implementar Fase 3 (US1).
4. Detenerse y validar US1 de forma independiente.
5. Demostrar el alta y la activación con adaptadores falsos o sandbox.

El MVP de US1 deja el marcado básico de fallos (T039), pero no el rollback completo ni los reintentos
de US3. No debe exponerse a operación real sin completar US3.

### Entrega incremental

1. Setup + Foundational: base lista.
2. US1: alta y provisioning feliz; validar y demostrar.
3. US2: selección de canales endurecida; validar y demostrar.
4. US3: rollback, limpieza y reintentos; validar y demostrar.
5. Polish: observabilidad, documentación y verificación final.

### Equipo en paralelo

1. El equipo completa Setup + Foundational.
2. Un desarrollador toma US1.
3. Después de US1, US2 y US3 pueden avanzar en paralelo solo si se coordina la propiedad de
   `apps/admin-api/src/admin_api/services/provisioning/orchestrator.py`, `apps/admin-api/src/admin_api/services/provisioning/intake.py`,
   `apps/admin-api/src/admin_api/services/provisioning/queries.py`, `apps/admin-api/src/admin_api/workers/provisioning_tasks.py` e
   `apps/admin-api/src/admin_api/api/v1/admin_tenants.py`.
4. Cada historia se valida con su prueba independiente antes de integrar.

## Notas

- `[P]` indica tareas paralelizables; no indica que se puedan omitir.
- Las tareas de prueba deben fallar antes de implementar el comportamiento correspondiente.
- Los archivos de test y los adaptadores falsos usan las dependencias de desarrollo ya configuradas.
- Los secretos nunca se incluyen en argumentos, logs, metadatos de recursos ni respuestas.
- Cada historia debe poder validarse sin implementar las siguientes.
- No se crea frontend del Panel Admin (SPEC-005), Panel Usuario (Expo) ni compilación de APK.
