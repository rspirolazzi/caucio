# Plan de Implementación: Gestión de estados del pedido

**Rama**: `003-order-state-management` | **Fecha**: 2026-12-23 | **Spec**: [spec.md](spec.md)

**Entrada**: [spec.md](spec.md) — SPEC-003 "Gestión de estados del pedido". Depende de SPEC-001
(provisioning del tenant) y SPEC-002 (pedido persistido, canal, `raw_status` y alerta de mapeo).

## Resumen

Implementar en el Medusa de cada tenant un catálogo de estados versionado, con los siete estados
canónicos en la versión base y estados custom (adicionales o de reemplazo) creados al provisionar o
en una modificación posterior. Cada pedido queda asociado a la versión de catálogo vigente al
crearse; los cambios de catálogo solo aplican a pedidos nuevos y los existentes conservan su
versión, estado e historial. Un motor de transiciones valida las aristas de la versión del pedido,
rechaza las no permitidas con `422 INVALID_STATE_TRANSITION`, registra cada cambio en un historial
append-only con actor, canal, timestamp y versión, y expone catálogo, transición e historial por las
APIs internas de Medusa. La API administrativa consulta y crea versiones de catálogo por tenant;
los roles `admin` y `write` pueden transitar y `read` solo consulta. El mapeo de estados nativos
sigue en n8n, ahora con tabla explícita y versionada, y Medusa conserva `raw_status`, estado
canónico y `mapping_version`.

La implementación se apoya en Medusa como única fuente de verdad del estado y en las bases por
tenant. El detalle de decisiones está en [research.md](research.md), el modelo en
[data-model.md](data-model.md), las reglas y contratos en [contracts/](contracts/) y la validación en
[quickstart.md](quickstart.md). No se implementa UI de paneles, APK, notificaciones ni reportes.

## Contexto Técnico

**Lenguaje/Versión**: Python 3.12 para el control plane (`admin-api` con FastAPI, Pydantic 2 y
SQLAlchemy 2 async); Node.js 22 LTS y Medusa 2.x para el runtime por tenant; workflows de n8n
versionados.

**Dependencias principales**: FastAPI, SQLAlchemy 2, Alembic, httpx, Pydantic 2, structlog,
pytest, pytest-asyncio, testcontainers y respx; Medusa 2.x con MikroORM/PostgreSQL; n8n con
proyectos y credenciales; PostgreSQL 16. No se agregan servicios nuevos: se extienden
`apps/medusa-tenant`, `apps/admin-api` y las plantillas de n8n.

**Almacenamiento**: PostgreSQL 16 de plataforma para tenants, provisioning y el
`request_snapshot` (que incorpora `order_states`). PostgreSQL 16 de cada tenant para
`order_state_catalog_version`, `order_state_definition`, `order_state_transition`,
`order_status_history`, la base `order_status` y los campos de `order`. n8n conserva la tabla de
mapeo; Medusa guarda el `mapping_version` recibido.

**Testing**: pytest con pytest-asyncio, respx y adaptadores falsos para la API administrativa;
pruebas Node con type stripping para el servicio TypeScript de Medusa; pruebas de integración
PostgreSQL para migración, backfill, trigger y concurrencia; prueba del nodo n8n con
`mapping_version`; regresión de SPEC-001/SPEC-002. Los fixtures testcontainers se omiten si el
proceso de pytest no accede al daemon de Docker.

**Target Platform**: Linux con Docker Engine y Docker Compose; Medusa por tenant y control plane
multi-tenant. Las APIs internas de Medusa viven en la red interna de la plataforma.

**Project Type**: aplicación web de control con worker y runtime Medusa por tenant, más workflows de
n8n. No incluye frontend ni APK.

**Performance Goals**: el 95 % de las consultas de historial de un pedido responden en menos de 2
segundos; el catálogo por tenant está disponible en el Panel Admin dentro de los 5 segundos
posteriores a la consulta (SC-005/SC-006 del spec). La validación y aplicación de una transición es
una operación transaccional acotada al pedido y su historial; no se fija throughput contractual.

**Constraints**: Medusa es la única fuente de verdad; el catálogo y el historial no se duplican en
la base de plataforma; la base y el runtime son por tenant; el historial es append-only; las reglas
de estados y transiciones se versionan por tenant; los cambios de catálogo aplican solo a pedidos
nuevos; `CREATED`, `CANCELLED` y `FAILED` no se reemplazan; un reemplazo de `DELIVERED` es un cierre
terminal; el mapeo de estados nativos sigue en n8n; los
roles `admin`/`write` y `read` se validan contra `panel_user`; los labels visibles son en español y
las claves en inglés; no se generan archivos de migración de código por tenant; no se agregan
servicios, secretos ni tablas de plataforma para el catálogo.

**Scale/Scope**: MVP de hasta 5 tenants y 6 canales, con siete estados canónicos, estados custom por
tenant y pedidos de SPEC-002. La versión de catálogo es una secuencia por tenant; el historial
acumula una fila por transición (más la entrada de creación). El número de versiones custom no está
limitado por el MVP; la API acota el tamaño de la solicitud (`maxItems: 100`).

## Chequeo de Constitución

*GATE: debe pasar antes de Fase 0 y re-evaluarse después de Fase 1.*

| Principio / restricción | Resultado | Evidencia |
|---|---|---|
| I. Aislamiento de tenants | PASS | Catálogo, definiciones, aristas e historial en la base Medusa de cada tenant; API administrativa con `tenant_id` y token del tenant; no hay estado de catálogo en la base de plataforma. |
| II. Compartir stateless / aislar stateful | PASS | El control plane sigue stateless; Medusa y su base siguen siendo por tenant. |
| III. Medusa es la verdad del estado | PASS | El motor de transiciones, el catálogo y el historial viven en Medusa; n8n solo mapea y envía. |
| IV. Workflows versionados | PASS | La tabla de mapeo del canal forma parte del perfil versionado y del workflow; el `mapping_version` viaja en el pedido. |
| V. Control del operador | PASS | La API administrativa permite consultar/crear versiones; no hay máquina de estados configurable por el usuario final. |
| VI. Suspensión reversible | PASS | No se borran catálogo ni historial al suspender; el borrado del tenant en rollback elimina la base completa. |
| VII. Idioma | PASS | Tablas, columnas, códigos de estado y errores en inglés; labels visibles en español; documentación en español. |
| VIII. Secretos | PASS | No se agregan secretos; se reutiliza el token interno por tenant. La API administrativa lo lee del gestor de secretos. |
| IX. Docker y `.venv` | PASS | Se extienden los proyectos existentes; no se crean proyectos Python nuevos. |

No hay violaciones que justifiquen `Complexity Tracking`.

## Cambios necesarios en SPEC-001

- `TenantCreateRequest` (contrato de `specs/001-tenant-provisioning/contracts/admin-api.openapi.yaml`)
  incorpora el bloque opcional `order_states` con la misma forma de `StateChange` que el catálogo.
- El request se conserva en `provisioning_attempts.request_snapshot`; el hash de idempotencia y la
  respuesta de alta no cambian de semántica.
- El plan de pasos de provisioning agrega `order_state_catalog` después de `medusa_bootstrap` y antes
  de `initial_users`/`health_check`/`activate_tenant`. Es idempotente por intento y falla el alta si
  Medusa rechaza el catálogo.
- La API administrativa suma `GET/POST /admin/tenants/{tenant_id}/order-states` y
  `GET .../order-states/versions`, consumidos por el Panel Admin (SPEC-005).
- La API administrativa reutiliza la resolución de instancia/token de Medusa de SPEC-002; no crea
  un nuevo gestor de secretos.

## Cambios necesarios en SPEC-002

- `POST /internal/orders` recibe `mapping_version`; la ingesta crea el pedido en `CREATED`, aplica la
  transición del primer evento y devuelve `422 INVALID_STATE_TRANSITION` si no es alcanzable. El
  contrato
  [medusa-order-ingestion.openapi.yaml](../../specs/002-webhook-ingestion/contracts/medusa-order-ingestion.openapi.yaml)
  se actualiza con el campo y el error.
- `order_ingestion` usa el motor de transiciones y el historial; el comportamiento de
  `mapping_missing` (conservar último estado y alerta) se mantiene.
- Las plantillas n8n parametrizan `status_map` desde `ChannelSourceProfile` y emiten
  `mapping_version`; dejan de hardcodear la tabla.
- `ChannelSourceProfile` usa `profile_version` como versión de la tabla de mapeo; los perfiles
  reales siguen en SPEC-007.
- La migración `Migration20260101000002.ts` agrega `state_catalog_version`/`mapping_version` a
  `order`, crea las tablas de catálogo/historial, siembra la versión 1 y backfillea.
- La API administrativa expone catálogo/historial para el Panel Admin; el Panel Usuario consume el
  historial y las transiciones a través de su backend autenticado (SPEC-006).

## Estructura del Proyecto

### Documentación (esta funcionalidad)

```text
specs/003-order-state-management/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── state-catalog-rules.md
│   ├── admin-order-states.openapi.yaml
│   ├── medusa-order-states.openapi.yaml
│   └── n8n-state-mapping.md
└── tasks.md              # Fase 2 (/speckit-tasks), no creado aquí
```

### Código fuente (raíz del repositorio)

```text
apps/medusa-tenant/src/
├── migrations/
│   └── Migration20260101000002.ts
├── services/
│   ├── order-state-catalog.ts
│   ├── order-state-transitions.ts
│   └── order-ingestion.ts
├── api/internal/
│   ├── order-states/route.ts
│   ├── order-states/versions/route.ts
│   └── orders/
│       ├── route.ts
│       ├── [id]/transitions/route.ts
│       └── [id]/status-history/route.ts
├── i18n/es-AR.json
└── lib/internal-auth.ts

apps/admin-api/src/admin_api/
├── api/v1/admin_order_states.py
├── schemas/order_states.py
├── schemas/tenants.py
├── services/ingestion/order_states.py
├── services/ingestion/channel_profiles.py
├── integrations/medusa.py
├── integrations/n8n.py
└── services/provisioning/{steps.py,orchestrator.py}

automation/n8n/templates/*.json
apps/admin-api/tests/{unit,contract,integration}/
specs/002-webhook-ingestion/contracts/medusa-order-ingestion.openapi.yaml
specs/001-tenant-provisioning/contracts/admin-api.openapi.yaml
```

**Structure Decision**: se mantiene el monorepo existente. El catálogo, las transiciones y el
historial se implementan en `apps/medusa-tenant`; la orquestación y las APIs administrativas en
`apps/admin-api`; el mapeo en las plantillas de `automation/n8n/templates`. No se crean servicios ni
proyectos nuevos.

## Seguimiento de Complejidad

No hay violaciones de la Constitución que justifiquen un registro de complejidad.

## Salidas de diseño

- [research.md](research.md): decisiones D1–D12, alternativas, riesgos y fuentes.
- [data-model.md](data-model.md): entidades, columnas, relaciones, backfill, trigger y reglas de
  idempotencia.
- [contracts/state-catalog-rules.md](contracts/state-catalog-rules.md): versiones, operaciones,
  aristas, actores, errores e idempotencia.
- [contracts/admin-order-states.openapi.yaml](contracts/admin-order-states.openapi.yaml): catálogo
  por tenant para el Panel Admin.
- [contracts/medusa-order-states.openapi.yaml](contracts/medusa-order-states.openapi.yaml): catálogo,
  transiciones e historial internos del tenant.
- [contracts/n8n-state-mapping.md](contracts/n8n-state-mapping.md): tabla versionada y
  `mapping_version`.
- [quickstart.md](quickstart.md): escenarios de validación end-to-end.

**Re-evaluación post-diseño**: el diseño mantiene los principios I–IX de la Constitución. No se
introduce estado de catálogo en la plataforma, no se duplica la verdad del OMS y no se agregan
servicios o secretos. La única extensión de la API administrativa es de lectura/escritura de
catálogo y la única extensión de la API de ingesta es `mapping_version` + validación de transición.

**Fuera de alcance de este plan**: UI de paneles, APK, notificaciones (SPEC-004), reportes
(SPEC-009), perfiles reales por partner (SPEC-007) y la máquina de estados configurable por el
usuario final.
