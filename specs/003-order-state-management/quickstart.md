# Quickstart de validación — Gestión de estados del pedido

**Fecha**: 2026-12-23
**Spec**: [spec.md](spec.md)
**Contratos**: [state-catalog-rules.md](contracts/state-catalog-rules.md),
[admin-order-states.openapi.yaml](contracts/admin-order-states.openapi.yaml),
[medusa-order-states.openapi.yaml](contracts/medusa-order-states.openapi.yaml) y
[n8n-state-mapping.md](contracts/n8n-state-mapping.md)

Esta guía valida el catálogo versionado, las transiciones, el historial y el mapeo versionado una
vez implementados. Usa el perfil de estados de prueba; los perfiles reales de los partners se
incorporan con SPEC-007.

## Prerrequisitos

- Stack de plataforma con `admin-api`, PostgreSQL de plataforma, PostgreSQL de tenants, Redis y
  `medusa-tenant`.
- Un tenant activo con un Medusa sano y su token interno.
- El token fijo de desarrollo (`DEV_BEARER_TOKEN`). Solo vale con `APP_ENV=local` y `AUTH_MODE=dev`; los operadores usan
  el [Panel Admin](../006-admin-panel/quickstart.md).
- Una base de datos de tenant accesible para validar migraciones, trigger e historial.
- Para la prueba de mapeo, un workflow n8n del tenant con la tabla de estados versionada.
- Python 3.12 y `apps/admin-api/.venv`.

## Puesta en marcha

Aplicar la migración base y la de estados en el Medusa del tenant:

```bash
docker run --rm \
  -e DATABASE_URL="<database-url-del-tenant>" \
  medusa-tenant:local \
  sh -c "medusa db:migrate --execute-safe-links && node src/scripts/migrate.js"
```

En un tenant nuevo, el provisioning aplica las migraciones y crea la versión 1 del catálogo. En un
tenant existente de SPEC-002, la migración `Migration20260101000002.ts` crea las tablas, siembra la
versión 1, agrega `state_catalog_version`/`mapping_version` a `order` y backfillea los pedidos.

Verificar el catálogo base:

```http
GET /internal/order-states
Authorization: X-Internal-Token: <token-interno-del-tenant>
```

Resultado esperado:

- `version = 1`, `source = base`, `active = true`;
- siete estados canónicos con label en español;
- aristas canónicas `CREATED → IN_PREPARATION → READY → IN_TRANSIT → DELIVERED` y cierres
  `CANCELLED`/`FAILED` desde los no terminales.

## 1. Provisionar un tenant con estados custom

Enviar el alta con `order_states` (el request de `SPEC-001` suma este bloque opcional):

```json
{
  "name": "Cliente Estados Demo",
  "country_code": "AR",
  "plan_code": "starter",
  "channels": ["rappi"],
  "order_states": [
    {"code": "PREPARADO", "label": "Preparado", "action": "add", "after": "IN_PREPARATION"}
  ]
}
```

Resultado esperado:

- el tenant queda `active` solo si la versión custom se aplicó;
- `GET /internal/order-states` devuelve `version = 2`, `base_version = 1`, `source = custom`,
  con `PREPARADO` entre `IN_PREPARATION` y `READY`;
- los pedidos nuevos toman la versión 2.

Si la definición custom falla (clave repetida, reemplazo no permitido o Medusa no disponible), el
provisioning no activa el tenant.

## 2. Consultar y crear una versión custom posterior

El Panel Admin consume:

```http
GET /admin/tenants/{tenant_id}/order-states
Authorization: Bearer <token-platform-admin>
```

Para agregar otro estado o reemplazar un canónico intermedio o `DELIVERED` (cierre terminal):

```http
POST /admin/tenants/{tenant_id}/order-states
Authorization: Bearer <token-platform-admin>
Content-Type: application/json
Idempotency-Key: 8f1e...

{
  "base_version": 2,
  "states": [
    {"code": "LISTO", "label": "Listo", "action": "replace", "replaces_code": "READY"}
  ],
  "notes": "Reemplazo de READY por LISTO para el tenant"
}
```

Resultado esperado:

- se crea `version = 3`, `base_version = 2`, `source = custom`, activa;
- la versión 2 sigue existiendo e inmutable;
- los pedidos existentes conservan su versión;
- si `base_version` no es la activa, se responde `409 STATE_CATALOG_VERSION_CONFLICT`.

## 3. Ingesta de un pedido nuevo

Enviar un evento normalizado con `mapping_version`:

```bash
cat > /tmp/order-state.json <<'JSON'
{
  "event_id": "evt-state-0001",
  "channel": "rappi",
  "external_order_id": "RAPPI-STATE-1",
  "status": "IN_PREPARATION",
  "raw_status": "in_preparation",
  "mapping_version": "test-v1",
  "mapping_missing": false
}
JSON

curl -sS -X POST "$MEDUSA_URL/internal/orders" \
  -H "X-Internal-Token: $MEDUSA_INTERNAL_TOKEN" \
  -H "Content-Type: application/json" \
  --data-binary @/tmp/order-state.json
```

Resultado esperado:

- `201` con `status = IN_PREPARATION`;
- el pedido tiene `state_catalog_version = 3`, `mapping_version = test-v1`;
- el historial tiene una entrada de creación `null → CREATED` y una transición
  `CREATED → IN_PREPARATION`.

Un primer evento `status = READY` sobre un pedido nuevo no es alcanzable desde `CREATED` en el
flujo base: no se crea el pedido y se responde `422 INVALID_STATE_TRANSITION`. El evento queda en
Convoy para diagnóstico; no se persiste un pedido a medias.

## 4. Transición válida, inválida e historial

```http
POST /internal/orders/{order_id}/transitions
X-Internal-Token: <token-interno-del-tenant>
Content-Type: application/json

{
  "to_status": "PREPARADO",
  "actor": {"type": "user", "id": "<panel-user-id>"},
  "channel": "panel",
  "idempotency_key": "ui-transition-1"
}
```

Resultado esperado con actor `admin`/`write`:

- `200` con el estado resultante y `history_id`;
- una nueva entrada con `from_status`, `to_status`, `changed_by`, `changed_by_type = user`,
  `channel = panel`, `catalog_version = 3` y timestamp.

Probar una arista no definida, por ejemplo `PREPARADO → DELIVERED`:

- `422 INVALID_STATE_TRANSITION`;
- el estado del pedido y el historial no cambian.

Probar con un actor `read`:

- `403 FORBIDDEN`;
- no hay cambio de estado ni historial.

Consultar el historial:

```http
GET /internal/orders/{order_id}/status-history?limit=50
X-Internal-Token: <token-interno-del-tenant>
```

Debe devolver las entradas en orden cronológico, incluyendo `from_status` nulo en la creación y la
versión de catálogo de cada cambio.

## 5. Pedidos existentes y versiones

Antes de crear la versión 3, un pedido existente en `READY` conserva su `state_catalog_version = 2`
y su historial. Después de la versión 3:

- las transiciones del pedido se validan contra la versión 2;
- los pedidos nuevos usan la versión 3;
- no se reescribe `canonical_status` de los existentes;
- el historial de un pedido permanece íntegro.

Verificar que el trigger de historial rechaza una modificación directa:

```sql
UPDATE order_status_history SET to_status = 'FAILED' WHERE id = '<history-id>';
DELETE FROM order_status_history WHERE id = '<history-id>';
```

Ambas operaciones deben fallar.

## 6. Mapeo versionado en n8n

1. Verificar que el `ChannelSourceProfile` del canal declara `status_map` y `version`.
2. Verificar que el workflow normalizado emite `mapping_version` y `mapping_missing`.
3. Enviar un `raw_status` desconocido y verificar:
   - `status = null`, `mapping_missing = true`, `mapping_version` presente;
   - no se agrega transición de estado;
   - se conserva el último estado válido y se registra/actualiza la alerta de mapeo.
4. Cambiar la versión de la tabla de mapeo y verificar que el nuevo workflow emite la versión nueva
   sin reescribir pedidos existentes.

## 7. Pruebas automatizadas

```bash
cd apps/admin-api
.venv/Scripts/python -m pytest -q \
  tests/unit/test_order_state_catalog.py \
  tests/unit/test_order_normalization.py \
  tests/integration/test_order_state_transitions.py \
  tests/contract/test_admin_order_states.py \
  tests/contract/test_medusa_order_states.py \
  tests/contract/test_medusa_order_ingestion.py \
  tests/contract/test_n8n_state_mapping.py \
  tests/integration/test_n8n_state_mapping.py \
  tests/integration/test_order_state_migration.py

.venv/Scripts/python -m ruff check src tests
.venv/Scripts/python -m mypy src
```

La prueba de la migración se ejecuta contra PostgreSQL 16; si el entorno de pytest no accede al
daemon de Docker, se omite y se valida manualmente con el SQL de la migración. La migración también
se valida en un contenedor PostgreSQL 16 con el SQL extraído de
`apps/medusa-tenant/src/migrations/Migration20260101000002.ts`.

## Criterios de salida

- `SC-001..SC-010` del spec verificados.
- Catálogo base y custom aislados por tenant.
- Transición inválida rechazada sin efectos.
- Historial inmutable y backfill de pedidos existentes.
- Mapeo versionado registrado en el pedido.
- Ningún secreto, token o payload con PII en logs, historial o respuestas.
