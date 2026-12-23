# Plan de Implementación: Ingesta de webhooks de pedidos

**Rama**: `002-webhook-ingestion` | **Fecha**: 2026-12-23 | **Spec**: [spec.md](spec.md)

**Entrada**: [spec.md](spec.md) — SPEC-002 "Ingesta de webhooks". Depende de la implementación de
SPEC-001.

## Resumen

Implementar el pipeline `canal → Convoy → n8n → Medusa` para los canales seleccionados de cada
tenant. La plataforma publica una URL estable
`https://webhooks.{platform_domain}/webhooks/{tenant_slug}/{channel}` mediante una ruta dinámica de
Traefik que reenvía el request crudo al source HTTP generado por Convoy. Convoy valida la firma del
canal, deduplica por `event_id`, aplica la política de reintentos y entrega el evento a un endpoint
por tenant/canal cuyo destino es el workflow de n8n del canal. El workflow valida el slug y el
canal, normaliza el payload, mapea el estado nativo y llama a una API interna de Medusa. Medusa hace
_upsert_ del pedido con unicidad `(channel, external_order_id)` y conserva la verdad del estado. El
control plane expone lecturas administrativas de métricas/entregas de Convoy y de alertas de mapeo
del tenant; el Panel Admin (SPEC-005) consume esas lecturas. No se implementa UI ni APK.

La implementación refina el provisioning de SPEC-001: un endpoint de Convoy por tenant/canal en
lugar de uno por tenant, API key de proyecto por tenant, secreto HMAC por canal, token interno de
Medusa por tenant, credenciales de n8n y reconciliación de tenants existentes. El detalle de las
decisiones está en [research.md](research.md), el modelo en [data-model.md](data-model.md) y los
contratos en [contracts/](contracts/).

## Contexto Técnico

**Lenguaje/Versión**: Python 3.12 para el control plane (`admin-api` con FastAPI, Pydantic 2,
SQLAlchemy 2 async y Celery); Node.js 22 LTS y Medusa 2.x para el runtime por tenant; workflows de
n8n (JSON versionado) y configuración de Convoy/Traefik.

**Dependencias principales**: FastAPI, Uvicorn, Pydantic 2, pydantic-settings, SQLAlchemy 2,
Alembic, asyncpg/psycopg, Celery 5 + Redis, httpx, Docker SDK, PyJWT/JWKS, structlog,
prometheus-client, pytest, pytest-asyncio, testcontainers y respx. Servicios globales: Convoy
(API v1 con API key personal de organización y API key por proyecto), n8n con proyectos y
credenciales por proyecto, Traefik con file provider, PostgreSQL, Redis y Docker Engine. Convoy
expone sources HTTP con verificador HMAC e idempotencia, endpoints con URL/owner_id/secreto y
suscripciones con override de reintentos; la API de source no permite personalizar su URL, por lo
que el alias de Traefik es una decisión de diseño.

**Almacenamiento**: PostgreSQL 16 de plataforma para el estado de control, incluida la tabla
`channel_source_configs` (configuración de source, ruta, endpoint, workflow y referencias de
secretos). PostgreSQL 16 de tenants con la base Medusa por tenant. Convoy conserva proyectos,
sources, endpoints, suscripciones, eventos, event deliveries y delivery attempts. n8n conserva
proyectos, workflows y credenciales. Traefik conserva la configuración dinámica de rutas. Redis se
usa para Celery/resultados y para las colas de n8n/Convoy según su despliegue. Los secretos viven
en el gestor de secretos; la base de plataforma solo guarda referencias.

**Testing**: pytest con pytest-asyncio y `respx` para contratos de Convoy, n8n y Medusa; pruebas de
unidad para perfiles, normalización/mapeo, generación de rutas y validaciones; pruebas de
integración con testcontainers PostgreSQL para la unicidad y el upsert; adaptadores falsos para el
pipeline del control plane; prueba local de humo con Convoy/n8n/Traefik/Medusa cuando el entorno
está disponible. La prueba real con partners no forma parte del CI.

**Target Platform**: servidor Linux con Docker Engine y Docker Compose. El MVP mantiene el objetivo
de 5 tenants y 6 canales. Convoy, n8n y Traefik son globales; el runtime Medusa y su base son por
tenant. La URL pública se publica con TLS en el borde de la plataforma.

**Project Type**: aplicación web de control y worker de background, más workflows de n8n y runtime
de Medusa por tenant. No incluye frontend ni compilación de APK.

**Performance Goals**: el 99% de los webhooks válidos debe recibir confirmación de Convoy en menos
de 2 segundos; el procesamiento de n8n/Medusa puede ser posterior y se recupera por reintentos. El
control plane no participa del camino de datos salvo la configuración y las lecturas. La suite de
pruebas debe verificar los tiempos de respuesta del ingreso y la consistencia ante reintentos. No
se fija un throughput contractual por tenant en esta especificación.

**Constraints**: la URL pública debe incluir slug y canal; Convoy genera la URL de su source y no la
permite personalizar; se requiere un endpoint por tenant/canal para apuntar a cada workflow; la
firma del canal se valida en Convoy antes de encolar; la firma de Convoy hacia n8n y el token
interno de Medusa son por tenant; el pedido se identifica de forma única por
`(channel, external_order_id)`; `external_order_id` ausente se rechaza; un pedido existente se
actualiza; n8n no decide el estado final; los workflows son propiedad del operador; los secretos no
se escriben en la base de plataforma, logs ni respuestas; el alta no exige credenciales de canal.
`apps/admin-api` es el único proyecto Python de esta funcionalidad: mantiene su `.venv` local
ignorado y su Dockerfile. `apps/medusa-tenant` mantiene su Dockerfile. No hay compilación de APK.

**Scale/Scope**: MVP de hasta 5 tenants, 6 canales, un workflow de n8n y un endpoint de Convoy por
tenant/canal. Los tenants activos se reconcilian una vez si fueron creados antes de esta
funcionalidad. Los límites de tamaño de payload, concurrencia y retención se configuran en la
plataforma y se validan en la implementación; no se promete un throughput no medido.

## Chequeo de Constitución

*GATE: debe pasar antes de la Fase 0 y se re-evalúa después de la Fase 1.*

| Principio / regla | Cumplimiento en este plan | Estado |
|---|---|---|
| I. Aislamiento por cliente | El pedido, sus ítems, cliente y alertas viven en la base Medusa del tenant. El control plane solo guarda configuración, referencias y metadatos. Cada tenant tiene proyecto de Convoy, endpoint, workflow de n8n y ruta propios; no se comparten proyectos entre tenants. | PASS |
| II. Compartir lo stateless, aislar lo stateful | Convoy, n8n y Traefik son globales/stateless; el backend Medusa y su base son por tenant. La tabla de control `channel_source_configs` es multi-tenant y no contiene datos de negocio. | PASS |
| III. Verdad del estado en Medusa | n8n normaliza y mapea, pero no decide el estado final; la API interna de Medusa valida, hace upsert y conserva la verdad del pedido. Las reglas de transición y estados custom pertenecen a SPEC-003. | PASS |
| IV. Idempotencia atómica en base de datos | Restricción única `(channel, external_order_id)` en la base Medusa; Convoy deduplica por `event_id`; el upsert y las claves lógicas de recursos de Convoy son idempotentes. | PASS |
| V. Propiedad exclusiva de n8n | Los workflows son plantillas versionadas del operador; el cliente no los crea ni edita. El proyecto de n8n es por tenant y las credenciales se crean desde el control plane. | PASS |
| VI. Baja por impago reversible | La ingesta respeta la suspensión: retira rutas y deshabilita canales sin borrar pedidos ni el tenant. La reactivación restaura la ruta. La suspensión se rige por SPEC-008. | PASS |
| VII. Idioma | Código, tablas, rutas, payloads, errores, workflows, logs y secretos lógicos en inglés; documentación en español; labels de UI futuros vía i18n. | PASS |
| VIII. Gestión de secretos | HMAC de canal, API key de proyecto Convoy, secreto de endpoint, token interno de Medusa y credenciales de n8n se manejan como referencias; los valores viven en el gestor de secretos. No se escriben en la base de plataforma, logs ni respuestas. | PASS |
| 2.4 Entorno de desarrollo y contenedores | `apps/admin-api` mantiene su `.venv` local ignorado; `apps/admin-api` y `apps/medusa-tenant` tienen Dockerfile; el conjunto se levanta con Compose. Convoy/n8n/Traefik son servicios globales de plataforma. No hay compilación de APK. | PASS |
| Gobernanza | El plan no contradice la Constitución. La ruta Traefik es una configuración de borde, no un nuevo servicio de negocio; las lecturas administrativas se basan en Convoy y en la API interna del tenant. | PASS |

**Resultado pre-Fase 0**: PASS. No hay violaciones que justifiquen registro en Complexity Tracking.

**Resultado post-Fase 1**: PASS. El modelo de datos, los contratos, el quickstart y las decisiones
mantienen el aislamiento, la idempotencia, la verdad del OMS, la propiedad de n8n y la gestión de
secretos.

## Cambios necesarios en SPEC-001

La funcionalidad se apoya en los recursos que crea SPEC-001, pero necesita que el provisioning
actual los extienda de forma compatible:

1. **Endpoint de Convoy por canal**: el provisioning actual crea un único endpoint por tenant. Se
   cambia a `endpoint:<channel>` con URL del webhook de n8n del canal y `owner_id = tenant_id`.
2. **Proyecto de Convoy `incoming` y API key de proyecto**: el proyecto se crea con el tipo y la
   configuración de retry; la API key de proyecto se guarda en el gestor de secretos y se usa para
   las operaciones del proyecto. La API key personal solo se usa a nivel de organización.
3. **Secretos por tenant/canal**: se agregan `channel_hmac_secret:<channel>`,
   `convoy_endpoint_secret:<channel>`, `convoy_project_api_key` y `medusa_internal_token`. Los
   existentes se conservan.
4. **Workflows de n8n y credenciales**: los workflows se crean con la ruta
   `/webhooks/{tenant_slug}/{channel}`, los parámetros del tenant y una credencial de header para
   la API interna de Medusa. La plantilla se versiona en el recurso.
5. **Reconciliación**: los tenants activos anteriores a esta funcionalidad se reconcilian con una
   tarea idempotente que completa endpoints por canal, workflows, credenciales, source configs,
   rutas y secretos de Medusa. No se re-provisiona el tenant ni se pierde el historial.
6. **Detalle de tenant y API de administración**: el detalle de canal expone `webhook_url` e
   `ingestion_status`; se agregan los endpoints administrativos de source config, métricas,
   entregas y alertas.

Estos cambios se implementan en el mismo repositorio y se cubren con pruebas de regresión de
SPEC-001.

## Estructura del Proyecto

### Documentación (esta funcionalidad)

```text
specs/002-webhook-ingestion/
├── plan.md                 # Este archivo
├── research.md             # Decisiones de la Fase 0
├── data-model.md           # Modelo de datos de la Fase 1
├── quickstart.md           # Guía de validación de la Fase 1
├── contracts/
│   ├── webhook-ingress.md
│   ├── convoy-n8n-config.md
│   ├── admin-webhooks.openapi.yaml
│   └── medusa-order-ingestion.openapi.yaml
└── checklists/
    └── requirements.md
```

`tasks.md` se genera en la fase siguiente y no forma parte de este plan.

### Código fuente (raíz del repositorio)

```text
apps/
├── admin-api/
│   ├── .venv/                              # local, ignorado
│   ├── .env.example                        # Convoy org/key, n8n, Traefik, webhook host
│   ├── src/admin_api/
│   │   ├── api/v1/
│   │   │   ├── admin_tenants.py            # detalle de canal con webhook_url
│   │   │   └── admin_webhooks.py           # source config, métricas, entregas, alertas
│   │   ├── core/
│   │   │   ├── config.py                   # nuevos endpoints/identificadores
│   │   │   └── errors.py
│   │   ├── db/migrations/versions/         # 0004 channel_source_configs
│   │   ├── domain/
│   │   │   └── ingestion.py                # ChannelSourceConfig, enums
│   │   ├── integrations/
│   │   │   ├── convoy.py                   # proyecto, source, endpoint, subscription, retry
│   │   │   ├── convoy_read.py              # eventos/entregas/attempts
│   │   │   ├── n8n.py                      # templates parametrizados y credenciales
│   │   │   ├── medusa.py                   # token interno/tenant y lecturas
│   │   │   └── traefik.py                  # TraefikRouteWriter
│   │   ├── schemas/
│   │   │   └── ingestion.py
│   │   ├── services/
│   │   │   ├── provisioning/
│   │   │   │   ├── orchestrator.py         # endpoints por canal, secretos, rutas
│   │   │   │   ├── steps.py
│   │   │   │   └── rollback.py
│   │   │   └── ingestion/
│   │   │       ├── source_config.py        # configuración HMAC/ruta/source
│   │   │       ├── channel_profiles.py     # contrato de perfiles de canal
│   │   │       ├── delivery_queries.py     # métricas y entregas desde Convoy
│   │   │       └── reconciliation.py       # tenants existentes
│   │   └── workers/
│   │       └── ingestion_tasks.py          # reconciliación de rutas/configs
│   └── tests/
│       ├── unit/
│       ├── contract/
│       └── integration/
├── medusa-tenant/
│   ├── src/migrations/                      # external_order_id, unique, alertas
│   ├── src/api/internal/orders/route.ts     # upsert y alertas
│   ├── src/api/internal/orders/alerts/route.ts
│   └── src/services/order-ingestion.ts      # upsert y mapeo dentro del tenant
infra/
└── compose/
    ├── docker-compose.yml                   # Traefik file provider y servicios de ingesta
    └── docker-compose.test.yml
automation/
└── n8n/
    ├── templates/                           # pipeline y placeholders por canal
    └── README.md
```

**Decisión de estructura**: no se agrega una aplicación de negocio nueva. El control plane
(`admin-api`) gestiona la configuración y la lectura; `admin-worker` es el único que escribe las
rutas dinámicas de Traefik; `apps/medusa-tenant` incorpora la API interna de pedidos y la migración;
`automation/n8n/templates` contiene los workflows versionados que el orquestador clona. La ruta
pública es una configuración de borde de Traefik, no un nuevo gateway. La UI del Panel Admin
(SPEC-005), el Panel Usuario (SPEC-006) y la APK no se modifican. `apps/admin-api` conserva su
`.venv` local y su Dockerfile; `apps/medusa-tenant` conserva su Dockerfile.

## Seguimiento de Complejidad

No se identificaron violaciones de la Constitución que requieran justificación. Se agregan una
tabla de control (`channel_source_configs`), una API interna en Medusa, una ruta dinámica de
Traefik y lecturas administrativas sobre Convoy. Ninguna de esas piezas duplica el estado de
negocio ni introduce un servicio de negocio nuevo; se justifican en [research.md](research.md)
(D1, D2, D5, D7 y D8).

## Salidas de diseño

- [research.md](research.md): decisiones D1–D12, alternativas, riesgos y fuentes.
- [data-model.md](data-model.md): entidades de plataforma, Medusa, Convoy, n8n y Traefik; reglas de
  idempotencia y transiciones.
- [contracts/webhook-ingress.md](contracts/webhook-ingress.md): URL pública, respuestas y salto
  interno a n8n.
- [contracts/convoy-n8n-config.md](contracts/convoy-n8n-config.md): proyecto, source, endpoint,
  suscripción, plantilla de n8n y perfil de canal.
- [contracts/admin-webhooks.openapi.yaml](contracts/admin-webhooks.openapi.yaml): API
  administrativa de source config, métricas, entregas y alertas.
- [contracts/medusa-order-ingestion.openapi.yaml](contracts/medusa-order-ingestion.openapi.yaml):
  API interna de pedidos y alertas del tenant.
- [quickstart.md](quickstart.md): escenarios de validación end-to-end.
