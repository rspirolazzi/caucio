# Runbook — Gestión de estados del pedido (SPEC-003)

## Alcance

El catálogo de estados, sus transiciones y el historial viven en la base Medusa de cada tenant. La
base de plataforma no duplica el catálogo; solo conserva el request de provisioning y la referencia
al Medusa del tenant. n8n conserva la tabla de mapeo de estados nativos y su versión.

## Modelo operativo

- `order_state_catalog_version`: versiones inmutables; una sola activa por tenant.
- `order_state_definition`: estados de cada versión (`kind=canonical|custom`, label en español,
  `is_terminal`, posición, `replaces_code`).
- `order_state_transition`: aristas derivadas del flujo ordenado y de los cierres `CANCELLED`/`FAILED`.
- `order_status_history`: historial append-only con actor, canal, versión, evento y timestamp.
- `order.state_catalog_version`: versión fijada al crear el pedido.
- `order.mapping_version`: última versión de la tabla de mapeo recibida desde n8n.

La versión 1 es el flujo canónico y se crea en `Migration20260101000002.ts`. Las versiones custom se
crean en el provisioning, desde `POST /admin/tenants/{tenant_id}/order-states` o desde el
[Panel Usuario](user-panel.md#estados-del-pedido), que también permite quitarlos.

## Provisioning

`POST /admin/tenants` acepta `order_states`:

```json
{
  "name": "Cliente Demo",
  "country_code": "AR",
  "plan_code": "starter",
  "channels": ["rappi"],
  "order_states": [
    {"code": "PREPARADO", "label": "Preparado", "action": "add", "after": "IN_PREPARATION"}
  ]
}
```

El worker ejecuta `order_state_catalog` después de `medusa_bootstrap`, usando el token interno del
tenant y una clave de idempotencia derivada del intento. Si el catálogo custom es inválido o Medusa
no está disponible, el tenant no se activa.

## API administrativa

```http
GET  /admin/tenants/{tenant_id}/order-states?version=
GET  /admin/tenants/{tenant_id}/order-states/versions
POST /admin/tenants/{tenant_id}/order-states
Idempotency-Key: <clave>
Content-Type: application/json

{
  "base_version": 2,
  "states": [
    {"code": "LISTO", "label": "Listo", "action": "replace", "replaces_code": "READY"}
  ],
  "notes": "Reemplazo de READY"
}
```

- `base_version` debe ser la versión activa; si cambió, la API devuelve
  `409 STATE_CATALOG_VERSION_CONFLICT`.
- Las claves repetidas devuelven `409 STATE_KEY_CONFLICT`.
- `CREATED`, `CANCELLED` y `FAILED` no se reemplazan; devuelve
  `422 STATE_REPLACEMENT_NOT_ALLOWED`.
- Un reemplazo de `DELIVERED` es un cierre terminal.
- La versión anterior se conserva inactiva e inmutable; los pedidos existentes siguen en su versión.

## API interna de Medusa

Todas las rutas requieren `X-Internal-Token` del tenant:

- `GET /internal/order-states` (versión activa o `?version=`).
- `GET /internal/order-states/versions`.
- `POST /internal/order-states`.
- `POST /internal/orders/{id}/transitions`.
- `GET /internal/orders/{id}/status-history`.
- `POST /internal/orders` (ingesta; aplica el estado informado y `mapping_version`).

Una transición manual recibe `to_status`, `actor` (`type=user|system`, `id`), `channel` e
`idempotency_key`. Los roles `admin` y `write` pueden transitar; `read` recibe `403 FORBIDDEN`. El
sistema de ingesta se registra con `changed_by_type=system`.

## Ingesta y mapeo

1. n8n normaliza el payload y aplica `status_map` del `ChannelSourceProfile`.
2. Emite `mapping_version` (versión de la tabla) y `mapping_missing`.
3. Medusa crea el pedido en `CREATED`, registra la creación y avanza hasta el estado informado, aunque saltee pasos.
4. Si el canal informa un estado anterior o el pedido ya está cerrado, el pedido conserva el suyo y la
   respuesta trae `status_applied: false`. El Panel Usuario muestra la diferencia.
5. Si falta el mapeo, no intenta transición, conserva el último estado y registra la alerta.
6. Un pedido existente usa la versión fijada al pedido, no la activa. Si el estado no existe en ella, no
   crea ni modifica nada y devuelve `422 INVALID_STATE_TRANSITION`.

## Verificaciones

- `GET /internal/order-states` debe devolver versión 1 activa al crear un tenant.
- Crear un pedido sin estado explícito y verificar `CREATED`, historial de creación y
  `state_catalog_version`.
- Ejecutar una transición válida y una inválida; la inválida no debe cambiar estado ni historial.
- Confirmar que `UPDATE`/`DELETE` directos sobre `order_status_history` fallan por el trigger.
- Confirmar que un tenant no ve el catálogo de otro.

## Operación y diagnóstico

- **`STATE_CATALOG_VERSION_CONFLICT`**: la versión activa cambió; consultar el catálogo y reintentar
  con el `base_version` actual.
- **`INVALID_STATE_TRANSITION`**: revisar el flujo y la versión del pedido; no reintentar el mismo
  evento sin corregir el mapeo o el flujo.
- **`STATE_KEY_CONFLICT`**: clave custom duplicada o colisión con una definición activa.
- **`MEDUSA_UNAVAILABLE`**: verificar el health del tenant y el token interno.
- Un historial no debe editarse ni borrarse; una falla del trigger indica una operación manual
  indebida.
- La base de plataforma no guarda definiciones, estados ni historial de los pedidos.

## Rollback y suspensión

- El rollback del provisioning elimina la base del tenant y, con ella, catálogo, historial y
  versión.
- La suspensión no borra catálogo ni historial; solo corta el acceso operativo.
- No se editan versiones históricas. Para cambiar el flujo se crea una versión nueva.

## Validación ejecutada

- `apps/admin-api`: **101 passed, 4 skipped** (testcontainers omitidos cuando el proceso no accede al
  daemon; la migración se validó manualmente en PostgreSQL 16).
- `ruff check src tests`: OK.
- `mypy src`: OK (69 archivos).
- `tsc --noEmit`: OK.
- `medusa build`: OK.
- Contratos OpenAPI de SPEC-001, SPEC-002 y SPEC-003: válidos.
- 5 tenants × 6 canales con catálogo custom: consulta administrativa por debajo de 5 s.
- Historial: prueba de servicio con 1000 filas y páginas de 200; p95 por debajo de 2 s.
- Imágenes `admin-api:local` y `medusa-tenant:local` construidas; `docker compose config` válido con
  el archivo de ejemplo y un `.env` local temporal.
- Smoke real T061: **no ejecutado**. El stack local está en `INTEGRATIONS_MODE=fake` y no tiene
  contenedores reales de Keygate, Convoy, n8n ni Traefik; faltan además las credenciales de
  bootstrap (por ejemplo `CONVOY_PERSONAL_API_KEY`/`CONVOY_ORGANISATION_ID`).
- Runtime Medusa real: el intento contra una base temporal permitió detectar y corregir el TLS
  interno por defecto del OMS (`DATABASE_SSL=false` y `databaseDriverOptions` en `medusa-config.ts`;
  el provisioner lo inyecta en el contenedor). El runtime supera el chequeo inicial de conexión y
  avanza con las migraciones de módulos, pero éstas todavía fallan con
  `MikroORM failed to connect to the database`; requiere diagnóstico del stack real. El smoke de la
  API interna de estados no se considera evidencia del pipeline completo.
  Ver el detalle en [`docs/TECHNICAL_DOCUMENT.md`](../TECHNICAL_DOCUMENT.md) y en el historial de
  validación del PR.
