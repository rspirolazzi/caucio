---
description: "Lista de tareas para implementar la ingesta de webhooks de pedidos"
---

# Tareas: Ingesta de webhooks de pedidos

**Entrada**: Documentos de diseño en `/specs/002-webhook-ingestion/`

**Prerrequisitos**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/](contracts/) y [quickstart.md](quickstart.md)

**Pruebas**: Se incluyen tareas de prueba porque el plan define la estrategia de pruebas y cada
historia tiene una prueba independiente. Las pruebas de cada historia se escriben antes de su
implementación y deben fallar primero.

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
- Plantillas de workflows: `automation/n8n/templates/`.
- Contenedores locales: `infra/compose/`.
- Documentación de la funcionalidad: `specs/002-webhook-ingestion/`.

---

## Fase 1: Setup (Infraestructura compartida)

**Propósito**: preparar la configuración, la infraestructura local y los fixtures compartidos por
la ingesta. `apps/admin-api` ya existe y conserva su `.venv`; esta fase no recrea el monorepo.

- [X] T001 [P] Extender `apps/admin-api/src/admin_api/core/config.py` y `apps/admin-api/.env.example` con: `CONVOY_ORGANISATION_ID`, `CONVOY_PERSONAL_API_KEY`, `CONVOY_BASE_URL`, `N8N_BASE_URL`, `N8N_WEBHOOK_BASE_URL`, `WEBHOOKS_HOST`, `TRAEFIK_DYNAMIC_DIR`, `MEDUSA_INTERNAL_TOKEN_HEADER`, reintentos por defecto (`retry_count=5`, `duration=30`, `type=exponential`) y timeouts de Convoy/n8n/Traefik; no agregar secretos reales ni versionar `.env`
- [X] T002 [P] Agregar al stack local `infra/compose/docker-compose.yml` los servicios/volúmenes de Convoy, n8n y Traefik con file provider: montar `TRAEFIK_DYNAMIC_DIR` en Traefik y `admin-worker`, publicar el host de webhooks, definir las URLs internas de Convoy/n8n y documentar las variables en `apps/admin-api/.env.example`; mantener `admin-worker` como único servicio con socket de Docker
- [X] T003 [P] Extender `apps/admin-api/tests/fakes/` y `apps/admin-api/tests/conftest.py` con fakes de Convoy (proyecto, source con HMAC/idempotencia, endpoint por canal, subscription, eventos/deliveries), n8n (proyecto, credencial, workflow parametrizado), Traefik (archivos dinámicos) y Medusa (API interna de pedidos/alertas); incluir fixtures de token interno por tenant y de `ChannelSourceConfig`
- [X] T004 [P] Crear el contrato `ChannelSourceProfile` y un perfil de prueba en `apps/admin-api/src/admin_api/services/ingestion/channel_profiles.py` con `channel`, `verifier` (`header`, `hash`, `encoding`), `idempotency_keys`, `retry_policy`, `n8n_template`, `status_map` y `required_fields`; la prueba debe usar header `X-Test-Signature`, HMAC-SHA256 hex, `request.body.event_id` y mapeo de estados de prueba, sin secretos reales

**Checkpoint**: la configuración, el stack local, los fakes y el contrato de perfiles están listos.

---

## Fase 2: Foundational (Prerrequisitos bloqueantes)

**Propósito**: modelos, migraciones, adaptadores y esqueletos que necesitan todas las historias.

**⚠️ CRÍTICO**: ninguna historia de usuario puede comenzar hasta completar esta fase.

- [X] T005 [P] Crear el modelo `ChannelSourceConfig` y los enums de estado en `apps/admin-api/src/admin_api/domain/ingestion.py` e importarlo en `apps/admin-api/src/admin_api/db/models.py`; el modelo debe exponer `id`, `tenant_id`, `channel`, `convoy_project_id`, `source_id`, `source_url`, `public_url`, `route_name`, `endpoint_id`, `subscription_id`, `n8n_workflow_id`, `hmac_secret_ref`, `endpoint_secret_ref`, `verifier_profile`, `verifier_profile_version`, `idempotency_key_locations`, `retry_policy`, `status` (`pending_credentials|configured|disabled`), `configured_at`, `created_at` y `updated_at`
- [X] T006 Crear la migración `apps/admin-api/src/admin_api/db/migrations/versions/0004_create_channel_source_configs.py` para `channel_source_configs` con las reglas exactas de [data-model.md](data-model.md): `UNIQUE (tenant_id, channel)`, `UNIQUE (source_id)`, `UNIQUE (endpoint_id)`, FKs a `tenants`, `status` enum `pending_credentials|configured|disabled` y la regla `status = 'configured'` requiere `hmac_secret_ref` y `configured_at` no nulos
- [X] T007 Implementar en `apps/admin-api/src/admin_api/services/ingestion/source_config.py` el servicio de configuración de source: crear/obtener/actualizar `ChannelSourceConfig`, mantener la referencia del secreto HMAC, reflejar el estado `pending_credentials|configured|disabled` y exponer el `webhook_url` derivado de `PLATFORM_DOMAIN` y del slug; no almacenar el valor del secreto
- [X] T008 [P] Extender `apps/admin-api/src/admin_api/integrations/protocols.py`, `convoy.py` y el fake de Convoy para: crear proyecto `incoming` con `orgID` y API key personal, persistir la API key de proyecto como secreto, crear source HTTP con `verifier` HMAC y `idempotency_keys`, guardar la URL generada, crear endpoint por tenant/canal con URL HTTPS, `owner_id = tenant_id` y secreto, crear subscription con override de reintentos y consultar/actualizar sources y endpoints
- [X] T009 [P] Extender `apps/admin-api/src/admin_api/integrations/n8n.py` y su fake para: crear/obtener proyecto, crear credencial de header por tenant, parametrizar workflows con `webhook_path`, `tenant_slug`, `channel`, URL de Medusa y referencia de credencial, activar el workflow y obtener la URL del webhook; conservar la verificación de capacidad de proyectos y el error `N8N_PROJECTS_UNAVAILABLE`
- [X] T010 [P] Implementar `apps/admin-api/src/admin_api/integrations/traefik.py` (`TraefikRouteWriter`) con escritura atómica de `webhook-{slug}-{channel}.yaml`, ruta `Host(webhooks.{domain}) && Path(/webhooks/{slug}/{channel})`, reescritura al path del source de Convoy, borrado idempotente y fake de pruebas; la operación no debe tocar el request ni validar firma
- [X] T011 [P] Agregar al provisioning la generación de un token interno Medusa por tenant (`medusa_internal_token`) en el gestor de secretos, su inyección en el contenedor Medusa y su uso por `MedusaAdapter`; actualizar `secret_references` y el fake de Medusa para aceptar y validar el token por tenant
- [X] T012 [P] Implementar en `apps/admin-api/src/admin_api/schemas/ingestion.py` los DTOs de source config, métricas, entregas y alertas según [contracts/admin-webhooks.openapi.yaml](contracts/admin-webhooks.openapi.yaml), y los DTOs de configuración de ingesta de `TenantDetail`; no exponer secretos ni IDs internos en respuestas no privilegiadas
- [X] T013 [P] Actualizar `automation/n8n/templates/*.json` con el esqueleto de pipeline: nodo Webhook con path placeholder, respuesta explícita, nodo de validación de slug/canal, verificación de firma de Convoy y nodos de normalización/HTTP/alertas vacíos o marcados para las historias siguientes; el `N8nAdapter` debe sustituir placeholders y guardar la versión de plantilla
- [X] T014 [P] Crear el router `apps/admin-api/src/admin_api/api/v1/admin_webhooks.py` y registrarlo en `apps/admin-api/src/admin_api/main.py` con autenticación `platform_admin`, dependencias de sesión y errores `Problem`; dejar los handlers de source config y lecturas para las historias correspondientes

**Checkpoint**: modelos, migraciones, adaptadores de Convoy/n8n/Traefik, token Medusa, schemas, plantillas y router están listos.

---

## Fase 3: Historia de Usuario 1 — Recepción y ruteo por tenant (Prioridad: P1) 🎯 MVP

**Objetivo**: un webhook firmado de un tenant/canal llega solo a su workflow, un tenant/canal
desconocido o suspendido se rechaza, y un `event_id` repetido no se entrega dos veces.

**Prueba independiente**: crear dos tenants con el mismo canal, configurar el source de uno, enviar
un webhook firmado y verificar que solo su workflow lo recibe; un tenant/canal desconocido devuelve
404; el mismo `event_id` no produce una segunda entrega. No requiere normalización ni pedidos.

### Pruebas de la Historia de Usuario 1

- [X] T015 [P] [US1] Test de contrato de `GET/PUT /admin/tenants/{tenant_id}/channels/{channel}/source-config` en `apps/admin-api/tests/contract/test_channel_source_config.py`: estados, `webhook_url`, secreto nunca devuelto, 404/409/503 y autorización
- [X] T016 [P] [US1] Test de contrato de la configuración Convoy/n8n en `apps/admin-api/tests/contract/test_convoy_ingestion.py` con `respx`: proyecto `incoming`, source con HMAC e idempotencia, endpoint por canal con `owner_id` y URL de n8n, subscription y retry override
- [X] T017 [P] [US1] Test unitario/integración de rutas en `apps/admin-api/tests/unit/test_ingress_routes.py` y `apps/admin-api/tests/integration/test_ingress_routing.py`: generación del alias Traefik, path rewrite, ruta ausente para pendiente/no seleccionado/suspendido y respuesta 404
- [X] T018 [P] [US1] Test de integración del primer nodo de n8n en `apps/admin-api/tests/integration/test_n8n_path_validation.py`: el workflow acepta el path correcto, rechaza slug/canal desalineados con 403 y rechaza firma de Convoy inválida antes de llamar a Medusa

### Implementación de la Historia de Usuario 1

- [X] T019 [US1] Extender `apps/admin-api/src/admin_api/services/provisioning/orchestrator.py`, `steps.py` y `rollback.py` para crear por cada canal seleccionado un proyecto Convoy `incoming` (o reutilizarlo), una `ChannelSourceConfig` en estado `pending_credentials`, el source HTTP con perfil/HMAC si existe y la API key de proyecto como secreto; el alta sigue funcionando sin credenciales de canal
- [X] T020 [US1] Extender el provisioning para crear un endpoint Convoy por tenant/canal con URL al webhook de n8n del canal, `owner_id = tenant_id`, secreto de endpoint y subscription por canal; registrar los recursos con `resource_key` `endpoint:<channel>`, `source:<channel>` y `subscription:<channel>`
- [X] T021 [US1] Implementar en el worker/provisioning la publicación y retirada de la ruta Traefik desde `channel_source_configs`, con reconstrucción desde la base y borrado en rollback; la ruta se publica solo con `status = configured` y se retira al deshabilitar/suspender
- [X] T022 [US1] Implementar `GET/PUT /admin/tenants/{tenant_id}/channels/{channel}/source-config` en `apps/admin-api/src/admin_api/api/v1/admin_webhooks.py` y el servicio `source_config.py`: guardar/rotar el HMAC en el gestor de secretos, actualizar el source de Convoy, publicar la ruta, actualizar `credential_status` y devolver la configuración sin el secreto
- [X] T023 [US1] Implementar en `apps/admin-api/src/admin_api/services/ingestion/source_config.py` la aplicación atómica de la configuración: `channel_source_configs.hmac_secret_ref`, `verifier_profile`, `idempotency_key_locations`, `retry_policy`, `public_url`, `route_name`, `status = configured` y `configured_at`; una falla de Convoy/Traefik deja el estado anterior o `pending_credentials` y no publica tráfico parcial
- [X] T024 [US1] Extender `apps/admin-api/src/admin_api/schemas/tenants.py` y `services/provisioning/queries.py` para exponer por canal `webhook_url` e `ingestion_status` (`pending_credentials|configured|disabled`) y las referencias administrativas necesarias, sin exponer secretos
- [X] T025 [US1] Implementar en `apps/admin-api/src/admin_api/services/ingestion/source_config.py` las operaciones `disable`/`enable` de canal y su efecto en rutas y estado; el tenant suspendido (SPEC-008) no recibe entregas y no se borran datos
- [X] T026 [US1] Implementar en `automation/n8n/templates/*.json` el primer nodo de código que valida el path/slug/canal contra las variables inyectadas, la verificación de `X-Convoy-Signature` con el secreto del endpoint y la respuesta 403/400 sin llamar a Medusa
- [X] T027 [US1] Implementar en `apps/admin-api/src/admin_api/services/ingestion/reconciliation.py` y la tarea Celery de `workers/ingestion_tasks.py` la reconciliación idempotente de tenants activos previos: source configs, endpoints por canal, workflows parametrizados, credenciales, rutas y secretos; no duplicar proyectos ni workflows
- [X] T028 [US1] Agregar a `apps/admin-api/src/admin_api/core/errors.py` y `api/v1/admin_webhooks.py` los códigos y mapeos de error de source config (`CHANNEL_NOT_SELECTED`, `SOURCE_CONFIG_CONFLICT`, `CONVOY_UNAVAILABLE`, `TRAEFIK_ROUTE_FAILED`) y logs estructurados con `tenant_id`, `channel` y `correlation_id` sin secretos

**Checkpoint**: la URL pública, el source de Convoy, el endpoint por canal, el primer nodo de n8n y la reconciliación funcionan; US1 es válida de forma independiente.

---

## Fase 4: Historia de Usuario 2 — Normalización y persistencia en un modelo común de pedido (Prioridad: P2)

**Objetivo**: los webhooks válidos se normalizan a un modelo común, se persisten en el Medusa del
tenant con unicidad `(channel, external_order_id)`, se actualizan sin duplicar y dejan una alerta
mapeo faltante cuando corresponde.

**Prueba independiente**: enviar payloads de ejemplo de dos canales, verificar el pedido con canal,
`external_order_id`, estado canónico, `raw_status`, cliente, ítems, total, moneda y fechas; un
mismo pedido con un evento nuevo se actualiza; un `external_order_id` ausente se rechaza; un estado
desconocido produce `CREATED` y alerta. No requiere los reintentos y lectura de US3.

### Pruebas de la Historia de Usuario 2

- [X] T029 [P] [US2] Test de contrato de la API interna de Medusa en `apps/admin-api/tests/contract/test_medusa_order_ingestion.py`: request/response de `POST /internal/orders`, `GET /internal/orders/alerts`, token interno, estados y alertas
- [X] T030 [P] [US2] Test de integración de persistencia en `apps/admin-api/tests/integration/test_order_ingestion.py` con PostgreSQL/testcontainers: migración, restricción única `(channel, external_order_id)`, upsert, actualización parcial, mismo ID en otro canal y alerta de mapeo faltante
- [X] T031 [P] [US2] Test de normalización/mapeo en `apps/admin-api/tests/unit/test_order_normalization.py`: modelo común, tabla de estados, estado desconocido, `mapping_missing`, rechazo sin `external_order_id` y campos opcionales
- [X] T032 [P] [US2] Test de integración del pipeline en `apps/admin-api/tests/integration/test_order_ingestion_pipeline.py` con fakes de Convoy/n8n/Medusa: webhook firmado, entrega al workflow, normalización y pedido único
- [X] T033 [P] [US2] Test de contrato de credenciales de n8n en `apps/admin-api/tests/contract/test_n8n_order_credentials.py` con `respx`: credencial por tenant, URL de Medusa, token interno y respuesta del workflow

### Implementación de la Historia de Usuario 2

- [X] T034 [US2] Agregar la migración de Medusa `apps/medusa-tenant/src/migrations/Migration20260101000001.ts` con: `order.external_order_id varchar(255)`, `order.external_total numeric(14,2)`, `order.external_currency char(3)`, `order.external_customer jsonb`, `order.external_created_at timestamptz`, `order.external_updated_at timestamptz`, `order.status_mapping_missing boolean`, `order.last_event_id varchar(255)`, restricción única `(channel, external_order_id)` para pedidos con `external_order_id` no nulo y tabla `order_ingestion_alert` con `UNIQUE (order_id, event_id, raw_status)`
- [X] T035 [US2] Implementar `apps/medusa-tenant/src/services/order-ingestion.ts` con el upsert por `(channel, external_order_id)`, validación de canal/estado canónico/`external_order_id`, actualización de campos presentes sin borrar los conocidos, manejo de `status_mapping_missing` y creación idempotente de alertas
- [X] T036 [US2] Implementar `apps/medusa-tenant/src/api/internal/orders/route.ts` con `POST /internal/orders`: validación del token interno del tenant, request/response del contrato, 201 en creación y 200 en actualización, 400/401/422/500 y sin respuesta con secretos
- [X] T037 [US2] Implementar `apps/medusa-tenant/src/api/internal/orders/alerts/route.ts` con `GET /internal/orders/alerts`, filtros por canal/resuelto, paginación y token interno; devolver las alertas de mapeo del tenant
- [X] T038 [US2] Implementar la autenticación por token interno en las rutas internas de Medusa (`apps/medusa-tenant/src/api/internal/`): comparar contra el token inyectado por tenant, responder 401 sin filtrar el valor y permitir el bypass explícito solo en pruebas locales
- [X] T039 [US2] Implementar en las plantillas `automation/n8n/templates/*.json` la normalización al modelo común, el mapeo de estados del perfil, la marca `mapping_missing` y el rechazo sin `external_order_id`; la lógica debe ser stateless y no decidir el estado final
- [X] T040 [US2] Implementar en las plantillas de n8n la llamada HTTP a `POST http://medusa-backend-{slug}:9000/internal/orders` con la credencial de header del tenant y la URL parametrizada; el workflow debe usar la credencial y no incluir el token en el JSON
- [X] T041 [US2] Implementar en n8n/Medusa la ruta de estado desconocido y alertas: pedido nuevo `CREATED`, pedido existente conserva el último estado válido, `status_mapping_missing = true` y alerta idempotente; actualizar los tests y fixtures de mapeo
- [X] T042 [US2] Actualizar `automation/n8n/templates/*.json` y `automation/n8n/templates/README.md` con los perfiles/mapeos de prueba y la extensión por canal de SPEC-007; versionar la plantilla y registrar la versión en `tenant_resources.metadata`
- [X] T043 [US2] Extender el provisioning y `N8nAdapter` para crear la credencial de header por tenant con el token interno de Medusa y asociarla al workflow del canal; actualizar el fake de n8n y el rollback para eliminar la credencial al limpiar el tenant

**Checkpoint**: el pipeline completo webhook→n8n→Medusa persiste, actualiza y alerta correctamente; US2 es válida de forma independiente.

---

## Fase 5: Historia de Usuario 3 — Reintentos y trazabilidad de entregas fallidas (Prioridad: P3)

**Objetivo**: las entregas fallidas se reintentan con la política configurada, se agotan y quedan
trazables por tenant/canal/evento; el operador consulta métricas, entregas y alertas.

**Prueba independiente**: inducir una falla transitoria en Medusa, verificar los reintentos y la
entrega exitosa con un solo pedido; agotar los intentos y verificar que la entrega fallida es
consultable por `event_id`, tenant y canal. No requiere el panel UI.

### Pruebas de la Historia de Usuario 3

- [X] T044 [P] [US3] Test de contrato de la política de reintentos en `apps/admin-api/tests/contract/test_convoy_retries.py` con `respx`: proyecto con `retry_count=5`, `duration=30`, `type=exponential`, override por suscripción y configuración por canal
- [X] T045 [P] [US3] Test de contrato de `GET /admin/tenants/{tenant_id}/webhook-metrics` y `/webhook-deliveries` en `apps/admin-api/tests/contract/test_admin_webhook_reads.py` con `respx` y los conteos/definiciones de [data-model.md](data-model.md)
- [X] T046 [P] [US3] Test de contrato de `GET /admin/tenants/{tenant_id}/ingestion-alerts` en `apps/admin-api/tests/contract/test_ingestion_alerts.py`: lectura de alertas del Medusa del tenant con token interno, filtros y paginación
- [X] T047 [P] [US3] Test de integración de falla/reintento en `apps/admin-api/tests/integration/test_webhook_retries.py`: falla transitoria de Medusa, reintento de Convoy, un solo pedido tras recuperar, agotamiento y visibilidad del fallo

### Implementación de la Historia de Usuario 3

- [X] T048 [US3] Configurar en `ConvoyAdapter`, `services/provisioning/orchestrator.py` y el fake la política de reintentos por defecto del proyecto y el override por suscripción de cada canal; persistir la política efectiva en `channel_source_configs.retry_policy` y respetar el perfil del canal
- [X] T049 [US3] Implementar `apps/admin-api/src/admin_api/integrations/convoy_read.py` para leer eventos, event deliveries y delivery attempts del proyecto del tenant con su API key de proyecto, normalizando `received`, `delivered`, `failed`, `retried`, `attempts` y `last_error`
- [X] T050 [US3] Implementar en `apps/admin-api/src/admin_api/api/v1/admin_webhooks.py` y `services/ingestion/delivery_queries.py` el endpoint `GET /admin/tenants/{tenant_id}/webhook-metrics` con filtros por canal/rango y conciliación de conteos desde Convoy
- [X] T051 [US3] Implementar `GET /admin/tenants/{tenant_id}/webhook-deliveries` con filtros por canal, estado, `event_id`, cursor y límite; devolver `event_id`, `tenant_id`, `channel`, `status`, `attempts`, `last_error` y timestamps
- [X] T052 [US3] Implementar `GET /admin/tenants/{tenant_id}/ingestion-alerts` leyendo las alertas de mapeo del Medusa del tenant con su token interno y el `MedusaAdapter`, con filtros por canal/resuelto y paginación
- [X] T053 [US3] Asegurar en `automation/n8n/templates/*.json` que el workflow devuelva 5xx cuando Medusa falla de forma transitoria y 4xx cuando el payload/validación es definitiva; verificar que Convoy reinterpreta y reintenta solo los 5xx sin duplicar pedidos
- [X] T054 [US3] Implementar la visibilidad de fallos agotados: persistir en la lectura de Convoy el estado final, el último error, los intentos y la relación `event_id`/tenant/canal; no reintentar indefinidamente
- [X] T055 [US3] Extender los logs estructurados de ingesta en `apps/admin-api/src/admin_api/core/logging.py`, n8n y Medusa con `tenant_id`, `channel`, `event_id`, `attempt` y `correlation_id`, redactando tokens, HMAC, payloads completos con PII y secretos
- [X] T056 [US3] Agregar los schemas de lectura/paginación y la documentación OpenAPI de los endpoints de `admin_webhooks.py`; validar que los errores usan `application/problem+json` y códigos en inglés
- [X] T057 [US3] Actualizar `apps/admin-api/tests/fakes/` y `apps/admin-api/tests/conftest.py` para los escenarios de reintento, fallo agotado, métricas, entregas y alertas; asegurar que la suite de US3 corre de forma aislada

**Checkpoint**: los reintentos, la trazabilidad y las lecturas administrativas funcionan; US3 es válida de forma independiente.

---

## Fase 6: Polish y preocupaciones transversales

**Propósito**: documentación, validación integral, seguridad, rendimiento y limpieza.

- [X] T058 [P] Actualizar `apps/admin-api/README.md` con la configuración de Convoy/n8n/Traefik, la API de source config, la lectura de métricas/entregas/alertas, la reconciliación y el comando de pruebas
- [X] T059 [P] Actualizar `apps/medusa-tenant/README.md` con la migración de ingesta, la API interna de pedidos/alertas, el token por tenant y su relación con SPEC-003
- [X] T060 [P] Actualizar `docs/TECHNICAL_DOCUMENT.md` y agregar `docs/runbooks/webhook-ingestion.md` con la topología Convoy→n8n→Medusa, URL pública, reintentos, HMAC, secretos, observabilidad y procedimientos de fallo/reconciliación
- [X] T061 [P] Documentar en `automation/n8n/templates/README.md` el contrato de plantillas, placeholders, validación de slug/canal, credenciales, versión y la extensión de perfiles por canal de SPEC-007
- [X] T062 [P] Actualizar el `README.md` raíz y `apps/admin-api/.env.example` con las variables de Convoy/n8n/Traefik, URLs públicas, credenciales no sensibles y referencias a los nuevos runbooks
- [X] T063 Ejecutar la validación integral en `apps/admin-api/pyproject.toml`, `apps/admin-api/src/admin_api/db/migrations/` y `apps/medusa-tenant/src/migrations/`: `pytest -q`, `ruff check .`, `mypy src`, `openapi-spec-validator` sobre `specs/002-webhook-ingestion/contracts/`, `docker compose config` y migraciones; corregir todo lo encontrado
- [X] T064 Verificar en `apps/admin-api/src/admin_api/core/logging.py`, `apps/medusa-tenant/src/api/internal/` y `specs/002-webhook-ingestion/contracts/` que ningún HMAC/token/API key aparece en base, logs, respuestas ni tests; URL pública sin autenticación implícita; payloads completos con PII fuera de logs; tokens internos aislados por tenant
- [ ] T065 Validar rendimiento/escala en `infra/compose/docker-compose.yml` y `specs/002-webhook-ingestion/quickstart.md`: 5 tenants, 6 canales y 99% de webhooks válidos con confirmación de Convoy en menos de 2 segundos en el entorno local de integración; documentar resultados y límites
- [ ] T066 Ejecutar todos los escenarios de `specs/002-webhook-ingestion/quickstart.md` en el perfil de integración y corregir las diferencias entre contratos, tests y guía
- [X] T067 Revisar la reconciliación de tenants previos, eliminar archivos temporales/secretos de prueba, verificar que `.venv` no se copia a imágenes y que las imágenes `admin-api`, `medusa-tenant` y los servicios de integración se construyen correctamente

**Checkpoint**: documentación, pruebas, seguridad, rendimiento y operación están cerrados.

---

## Estado de validación

- Suite local de `apps/admin-api`: **82 passed, 3 skipped**. Los 3 skipped son los fixtures
  testcontainers/PostgreSQL opcionales (el proceso de pytest no accede al named pipe de Docker) y la
  prueba de migración de pedidos que depende de ese fixture. La migración se validó manualmente
  contra PostgreSQL 16 aplicando el SQL de `Migration20260101000001.ts` y ejecutando un upsert y una
  alerta.
- `ruff check src tests`, `mypy src` y `openapi-spec-validator` sobre los dos contratos: OK.
- `docker compose config` con el perfil `integrations`: OK.
- Imágenes `admin-api:local` y `medusa-tenant:local`: build OK.
- T065 (benchmark de 5 tenants / 6 canales / 99% de webhooks con Convoy real en menos de 2 s) y
  T066 (smoke completo del quickstart contra Convoy/n8n/Traefik/Medusa reales) **no se ejecutaron**
  en este entorno: requieren bootstrap de Convoy, API key de n8n con proyecto y credenciales de los
  servicios de integración. La guía y el perfil de Compose están listos; la prueba de humo real
  sigue siendo la validación opcional indicada al final de [quickstart.md](quickstart.md). No se
  declaran como ejecutadas para no presentar un resultado no observado.

## Dependencias y orden de ejecución

### Dependencias de fases

- **Setup (Fase 1)**: no tiene dependencias; puede empezar ya.
- **Foundational (Fase 2)**: depende de Setup; bloquea las tres historias.
- **US1 (Fase 3)**: comienza tras Foundational; no depende de US2/US3.
- **US2 (Fase 4)**: comienza tras Foundational y se apoya en el ruteo de US1 para la prueba end-to-end; puede desarrollarse después de US1 o en paralelo si los contratos se mantienen.
- **US3 (Fase 5)**: comienza tras Foundational; para el flujo completo necesita US1/US2, pero sus pruebas de lectura/reintentos pueden usar fakes.
- **Polish (Fase 6)**: depende de las historias que se quieran entregar.

### Dependencias entre historias

- **US1 (P1)**: no depende de historias de usuario.
- **US2 (P2)**: depende de US1 para el ruteo end-to-end; internamente la API de Medusa puede probarse con contrato.
- **US3 (P3)**: depende de US1/US2 para el flujo real; las lecturas desde Convoy y alertas pueden probarse con fakes.

### Dentro de cada historia

- Las pruebas se escriben antes que la implementación y deben fallar primero.
- Modelos/migraciones antes que servicios; servicios antes que endpoints; endpoints antes que la
  integración de la historia.
- Las tareas de una historia no deben romper las historias anteriores.

### Oportunidades de paralización

- T001, T002, T003 y T004 pueden ejecutarse en paralelo.
- T005, T008, T009, T010, T011, T012 y T013 pueden ejecutarse en paralelo dentro de Foundational
  (T006 depende de T005; T007 de T005/T006).
- T015, T016, T017 y T018 (pruebas de US1) pueden ejecutarse en paralelo.
- T029, T030, T031, T032 y T033 (pruebas de US2) pueden ejecutarse en paralelo.
- T044, T045, T046 y T047 (pruebas de US3) pueden ejecutarse en paralelo.
- Las tareas de documentación T058–T062 pueden ejecutarse en paralelo.

---

## Ejemplo de paralelización: Historia de Usuario 1

```bash
# Lanzar las pruebas de US1 en paralelo:
# - tests/contract/test_channel_source_config.py
# - tests/contract/test_convoy_ingestion.py
# - tests/unit/test_ingress_routes.py
# - tests/integration/test_n8n_path_validation.py

# Lanzar la configuración de Convoy y Traefik en paralelo:
# - integrations/convoy.py
# - integrations/traefik.py
```

## Ejemplo de paralelización: Historia de Usuario 2

```bash
# Pruebas en paralelo:
# - tests/contract/test_medusa_order_ingestion.py
# - tests/integration/test_order_ingestion.py
# - tests/unit/test_order_normalization.py
# - tests/integration/test_order_ingestion_pipeline.py
# - tests/contract/test_n8n_order_credentials.py

# Componentes independientes:
# - apps/medusa-tenant/src/migrations/
# - automation/n8n/templates/
# - apps/admin-api/src/admin_api/services/ingestion/source_config.py (si no se modificó en US1)
```

## Ejemplo de paralelización: Historia de Usuario 3

```bash
# Pruebas en paralelo:
# - tests/contract/test_convoy_retries.py
# - tests/contract/test_admin_webhook_reads.py
# - tests/contract/test_ingestion_alerts.py
# - tests/integration/test_webhook_retries.py

# Lecturas independientes:
# - integrations/convoy_read.py
# - app API de métricas/entregas
# - lectura de alertas vía Medusa
```

---

## Estrategia de implementación

### MVP mínimo (solo US1)

1. Completar Fase 1 (Setup).
2. Completar Fase 2 (Foundational).
3. Completar Fase 3 (US1).
4. **DETENERSE Y VALIDAR**: URL pública, firma, deduplicación, ruteo por tenant y rechazos.
5. Recién entonces avanzar a la persistencia.

### Entrega incremental

1. Setup + Foundational → base lista.
2. US1 → webhooks enrutados y aislados (MVP de recepción).
3. US2 → pedidos normalizados y persistidos.
4. US3 → reintentos, métricas, entregas y alertas consultables.
5. Polish → documentación y validación integral.

### Equipo paralelo

1. El equipo completa Setup + Foundational.
2. Una persona toma US1 (Convoy/Traefik/n8n routing).
3. Otra toma el contrato de Medusa y la normalización de US2; la integración se hace al cerrar US1.
4. Otra toma el lector de Convoy y la lectura de alertas de US3.
5. Integrar y validar cada historia por separado antes de continuar.

---

## Notas

- `[P]` significa archivos distintos y sin dependencia de una tarea incompleta.
- `[US1]`, `[US2]` y `[US3]` mapean las tareas a las historias de [spec.md](spec.md).
- Las pruebas de US1 usan perfiles/fakes; las de US2/3 usan PostgreSQL/testcontainers y
  adaptadores falsos/HTTP con `respx`; la prueba de humo con Convoy/n8n/Traefik/Medusa reales es
  opcional y se documenta en [quickstart.md](quickstart.md).
- Las tareas marcadas como de Medusa viven en `apps/medusa-tenant` y no modifican el Panel Admin,
  el Panel Usuario ni la APK.
- El contrato de Convoy no permite personalizar la URL del source; la URL pública se implementa en
  Traefik (T010, T021) y no se debe intentar cambiar en Convoy.
- Los perfiles reales de los seis canales pertenecen a SPEC-007; T004/T042 usan un perfil de prueba
  con el mismo contrato.
- La reconciliación de tenants previos (T027) debe ser idempotente y ejecutarse antes de habilitar
  la ingesta productiva de esos tenants.
- No se cierran tareas de esta lista sin ejecutar las pruebas correspondientes y sin verificar que
  no se filtran secretos ni PII.
