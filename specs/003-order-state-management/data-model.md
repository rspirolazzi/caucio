# Modelo de Datos — Gestión de estados del pedido

## Límites de almacenamiento

- **Base de plataforma**: no duplica el catálogo de estados. Solo conserva el tenant, el intento de
  provisioning, su `request_snapshot` con los `order_states` iniciales y los recursos. La API
  administrativa consulta el Medusa del tenant para el catálogo.
- **Base Medusa del tenant**: es la fuente de verdad del catálogo versionado, las definiciones, las
  aristas de transición, el estado del pedido y el historial. Cada tenant tiene su propia base.
- **n8n**: conserva el workflow y la tabla de mapeo de estados nativos; el `mapping_version` viaja
  en el payload de normalización.
- **Panel Admin/Panel Usuario**: son consumidores de las APIs de este spec; su interfaz no forma
  parte del modelo.

## Relaciones

```text
order_state_catalog_version 1 ──< order_state_definition
order_state_catalog_version 1 ──< order_state_transition
order_state_catalog_version 1 ──< order (state_catalog_version)
order 1 ──< order_status_history
order 1 ──< order_ingestion_alert        (existente de SPEC-002)
panel_user 1 ──< order_status_history     (lógica, changed_by/type)
```

- Una versión tiene definiciones y aristas; las versiones no se modifican una vez creadas.
- Un pedido referencia exactamente una versión de catálogo.
- Un pedido tiene un historial de solo agregado.
- El actor de una transición de usuario se resuelve contra `panel_user` del tenant.

## Entidades de la base del tenant (Medusa)

### `order_status` — catálogo canónico base (existente)

Se conserva la tabla creada por `Migration20260101000000.ts`:

| Columna | Tipo | Regla |
|---|---|---|
| `code` | varchar(64) PK | `CREATED`, `IN_PREPARATION`, `READY`, `IN_TRANSIT`, `DELIVERED`, `CANCELLED`, `FAILED` |
| `label_key` | varchar(128) | clave i18n; el label visible sale de `es-AR.json` |
| `is_terminal` | boolean | `DELIVERED`, `CANCELLED`, `FAILED` |
| `sort_order` | integer | orden base |

Esta tabla sigue siendo la definición canónica base. La versión 1 de `order_state_catalog_version`
copia sus definiciones; las versiones custom referencian las claves canónicas y agregan sus propios
labels.

### `order_state_catalog_version`

| Columna | Tipo | Regla |
|---|---|---|
| `version` | integer PK | secuencia por tenant; empieza en 1 |
| `base_version` | integer nullable | versión de la que se derivó; null para la versión 1 |
| `is_active` | boolean NOT NULL | una sola versión activa por tenant; índice único parcial |
| `source` | varchar(16) | `base` o `custom` |
| `created_by` | varchar(255) | `system` o actor de plataforma |
| `created_at` | timestamptz | default `now()` |
| `notes` | text nullable | motivo/cambio |

- La versión 1 (`base`) se crea en la migración; representa el flujo canónico.
- Crear una versión nueva marca la anterior `is_active = false` y la nueva `is_active = true` en la
  misma transacción.
- Las versiones históricas no se editan ni se borran.
- `version` es la identidad que se guarda en `order.state_catalog_version` y en el historial.

### `order_state_definition`

| Columna | Tipo | Regla |
|---|---|---|
| `catalog_version` | integer FK | parte de la PK; referencia `order_state_catalog_version` |
| `code` | varchar(64) | parte de la PK; clave en inglés |
| `label_key` | varchar(128) nullable | obligatorio para `kind = canonical` |
| `label` | varchar(128) nullable | obligatorio para `kind = custom`; texto en español |
| `kind` | varchar(16) | `canonical` o `custom` |
| `is_terminal` | boolean | los custom son `false`, salvo el reemplazo de `DELIVERED`, que es un cierre terminal; los cierres canónicos `true` |
| `sort_order` | integer | posición en el flujo activo |
| `replaces_code` | varchar(64) nullable | solo para custom de reemplazo; referencia un canónico intermedio o `DELIVERED` |

- PK: `(catalog_version, code)`.
- Un custom de reemplazo ocupa la posición del canónico reemplazado. El canónico reemplazado no se
  incluye como definición activa de esa versión; las versiones anteriores sí lo conservan.
- No se permiten cadenas de reemplazo (`replaces_code` debe ser un canónico intermedio o
  `DELIVERED`).
- `label_key` de canónicos se resuelve con `apps/medusa-tenant/src/i18n/es-AR.json`; los labels
  custom son texto explícito.
- No se puede definir un custom con `code` igual a `CREATED`, `CANCELLED` ni `FAILED`.
- La validación del catálogo rechaza claves duplicadas o colisiones dentro de la versión.

### `order_state_transition`

| Columna | Tipo | Regla |
|---|---|---|
| `catalog_version` | integer FK | versión de la arista |
| `from_code` | varchar(64) | estado origen de la versión |
| `to_code` | varchar(64) | estado destino de la versión |

- PK: `(catalog_version, from_code, to_code)`.
- Las aristas se derivan de forma determinista del flujo ordenado (ver “Generación de aristas”).
- Un estado terminal no tiene aristas salientes; todos los no terminales tienen aristas a
  `CANCELLED` y `FAILED`.
- Las aristas son inmutables por versión; un cambio de flujo crea una versión nueva.

### `order` — cambios de estado y mapeo

Además de los campos de SPEC-002 (`canonical_status`, `raw_status`, `channel`,
`status_mapping_missing`, `last_event_id`, `external_*`):

| Columna | Tipo | Regla |
|---|---|---|
| `state_catalog_version` | integer NOT NULL | FK lógica a `order_state_catalog_version.version`; default 1 |
| `mapping_version` | varchar(64) nullable | versión de la tabla de mapeo usada por n8n; default null para pedidos históricos |

- El `canonical_status` de un pedido pertenece a su `state_catalog_version`.
- Un pedido nuevo toma la versión activa en el momento de la creación.
- Los pedidos existentes de SPEC-002 se backfillean a `state_catalog_version = 1`.
- La unicidad `(channel, external_order_id)` de SPEC-002 se mantiene.

### `order_status_history`

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid PK | default `gen_random_uuid()` |
| `order_id` | text NOT NULL | referencia `order.id` |
| `from_status` | varchar(64) nullable | nulo solo en la entrada de creación |
| `to_status` | varchar(64) NOT NULL | estado destino |
| `changed_by` | varchar(255) NOT NULL | email/id del usuario o `system` |
| `changed_by_type` | varchar(16) NOT NULL | `system` o `user` |
| `channel` | varchar(64) NOT NULL | canal de origen o `panel` para una acción de usuario |
| `event_id` | varchar(255) nullable | evento de ingesta que originó el cambio |
| `idempotency_key` | varchar(255) nullable | clave de una transición de usuario |
| `catalog_version` | integer NOT NULL | versión usada para validar |
| `reason` | text nullable | motivo operativo opcional |
| `metadata` | jsonb nullable | datos de auditoría sin secretos |
| `occurred_at` | timestamptz NOT NULL | default `now()` |

- El historial es de solo agregado. Un trigger `BEFORE UPDATE OR DELETE` rechaza modificaciones.
- Un pedido nuevo tiene una fila inicial `from_status = null`, `to_status = CREATED`,
  `changed_by_type = system`.
- La transición del primer evento, si corresponde, es una fila adicional.
- Una transición al mismo estado no crea fila.
- Un `mapping_missing` no crea transición; la alerta de mapeo de SPEC-002 sigue siendo el registro
  de ese caso.
- Unicidad parcial:
  - `(order_id, event_id, to_status)` cuando `event_id IS NOT NULL`;
  - `(order_id, idempotency_key)` cuando `idempotency_key IS NOT NULL`.
- El historial conserva la versión que lo validó aunque la versión activa cambie.

### `panel_user` y roles (existente)

Un usuario revocado o con contraseña temporal no puede cambiar estados (SPEC-005): recibe `403`.

`panel_user.role` es `admin`, `write` o `read`. Las transiciones de usuario consultan ese rol:

- `admin` y `write`: pueden iniciar transiciones;
- `read`: solo consulta catálogo e historial;
- `system`: actor de la ingesta, sin `panel_user`.

### `order_ingestion_alert` (existente de SPEC-002)

Sin cambios de esquema. El campo `canonical_status` sigue siendo el estado conservado; si el evento
no cambia el estado, la alerta conserva el último estado válido.

## Entidades de la base de plataforma

### `provisioning_attempts.request_snapshot`

No se crean tablas nuevas. El snapshot existente incorpora el bloque `order_states` del request de
alta. Ejemplo de forma solicitada (el contrato lo formaliza):

```json
{
  "order_states": [
    {"code": "PREPARADO", "label": "Preparado", "action": "add", "after": "IN_PREPARATION"},
    {"code": "LISTO", "label": "Listo", "action": "replace", "replaces_code": "READY"}
  ]
}
```

- El worker usa el snapshot para crear la versión custom en el Medusa del tenant.
- La base de plataforma no guarda las definiciones completas como tabla de consulta; el catálogo
  autoritativo se lee del tenant.

### Recursos del tenant

No se agregan tipos de recurso. El catálogo vive en la base del tenant y se elimina con ella en el
rollback de provisioning.

## Entidades fuera de la base

### n8n

- `status_map`: tabla explícita de `raw_status` a estado canónico, definida por
  `ChannelSourceProfile` y versionada.
- `mapping_version`: versión emitida en el payload normalizado.
- El mapeo sigue en n8n, no en Medusa. La versión se conserva en el pedido.

### Medusa API interna

- `OrderStateCatalog`: versión, estados y aristas.
- `StatusHistoryEntry`: la fila de `order_status_history`.
- `TransitionResult`: pedido, estado resultante y entrada de historial.
- `PanelUser`: consulta del rol del actor.

### Panel Admin y Panel Usuario

- El Panel Admin consume `GET/POST /admin/tenants/{tenant_id}/order-states`.
- El Panel Usuario consume el historial y las transiciones a través del backend autenticado del
  tenant (SPEC-006). La UI no forma parte de este modelo.

## Generación de aristas

Versión 1, flujo canónico:

```text
CREATED -> IN_PREPARATION -> READY -> IN_TRANSIT -> DELIVERED
CREATED, IN_PREPARATION, READY, IN_TRANSIT -> CANCELLED
CREATED, IN_PREPARATION, READY, IN_TRANSIT -> FAILED
```

`DELIVERED`, `CANCELLED` y `FAILED` son terminales.

Ejemplo de versión con `PREPARADO` adicional después de `IN_PREPARATION`:

```text
CREATED -> IN_PREPARATION -> PREPARADO -> READY -> IN_TRANSIT -> DELIVERED
```

Ejemplo de versión con `LISTO` reemplazando `READY`:

```text
CREATED -> IN_PREPARATION -> LISTO -> IN_TRANSIT -> DELIVERED
```

- Las aristas a `CANCELLED` y `FAILED` se generan desde todos los estados no terminales de la
  versión.
- Los cierres de fallo `CANCELLED`/`FAILED` no se reemplazan. `DELIVERED` puede reemplazarse por un
  custom terminal.
- `CREATED` no se reemplaza y sigue siendo el estado inicial.

## Reglas de validación e idempotencia

### Alta de pedido desde ingesta

Reglas vigentes: [Evento del canal](../007-user-panel/contracts/orders.md#evento-del-canal), de SPEC-006.

1. Si el evento trae un estado canónico distinto de `CREATED`, comprueba que exista en la versión
   activa, o que tenga un reemplazo, **antes** de crear el pedido.
2. Si no existe, no crea el pedido y devuelve `INVALID_STATE_TRANSITION` (422).
3. Si es válida, crea el pedido con `canonical_status = CREATED` y
   `state_catalog_version = versión activa`.
4. Inserta la fila inicial de historial (`null -> CREATED`).
5. Si había un estado objetivo, inserta la segunda fila de historial y actualiza el estado.
6. Si `mapping_missing` es verdadero, no aplica transición; crea/actualiza la alerta y conserva
   `CREATED` o el último estado válido.
7. La transición y el historial se confirman juntos; un fallo posterior a la creación del Order
   module se compensa eliminando el pedido recién creado.

### Actualización de pedido existente

1. Carga el pedido y su `state_catalog_version` con bloqueo de fila.
2. Si `status` es nulo o igual a `canonical_status`, no crea transición.
3. Si `mapping_missing` es verdadero, no cambia el estado y registra la alerta.
4. `422 INVALID_STATE_TRANSITION` si el estado no existe en la versión fijada; no cambia nada.
5. Si está más adelante o es un cierre, y el pedido sigue abierto, avanza aunque saltee pasos. Si no,
   conserva el estado y guarda el informado en `channel_status`.
6. Aplica la transición y el historial en la misma transacción.

### Transición manual de usuario

1. Requiere el token interno del tenant y un actor `user` con `id` válido.
2. Busca el actor en `panel_user`; `admin`/`write` activos autorizados, los demás `403`.
3. Valida el `to_status` contra la versión fijada al pedido.
4. Inserta la entrada de historial con `changed_by`, canal `panel` y `idempotency_key`.
5. Actualiza el estado y confirma.

### Catálogo

1. La versión base 1 es inmutable.
2. Una versión nueva referencia la versión anterior como base lógica; no modifica sus filas.
3. Las claves de estado son únicas en la versión.
4. `CREATED`, `CANCELLED` y `FAILED` no se reemplazan.
5. Los estados custom son no terminales, salvo el reemplazo de `DELIVERED`, que es un cierre
   exitoso terminal.
6. Errores: `INVALID_STATE_CATALOG`, `STATE_REPLACEMENT_NOT_ALLOWED`, `STATE_KEY_CONFLICT`,
   `STATE_CATALOG_VERSION_CONFLICT` (409).

## Migración y backfill

`apps/medusa-tenant/src/migrations/Migration20260101000002.ts`:

1. Crea `order_state_catalog_version`, `order_state_definition`, `order_state_transition` y
   `order_status_history`.
2. Siembra la versión 1 con los siete canónicos y sus aristas.
3. Agrega `order.state_catalog_version` (default 1) y `order.mapping_version`.
4. Backfillea los pedidos existentes a la versión 1.
5. Crea una entrada de historial inicial por pedido existente, sin inventar transiciones
   intermedias.
6. Crea el trigger de inmutabilidad del historial.
7. Es idempotente y no elimina datos.

## Convenciones de nombres

- Tablas, columnas y códigos de estado en inglés.
- Claves de estado canónicas y custom en inglés (`PREPARADO` como clave de ejemplo).
- Labels custom en español; labels canónicos vía i18n.
- `changed_by_type` en inglés (`system`, `user`).
- Errores en inglés.
- Documentación y labels visibles en español.

## Seguridad y retención

- El historial es append-only y no se borra al suspender; el borrado del tenant en rollback elimina
  la base completa.
- Los actores no se confían desde el body: el rol se valida contra `panel_user`.
- El token interno del tenant sigue siendo el único acceso a las rutas `/internal/*`; el backend del
  Panel Usuario autentica la sesión y presenta el actor.
- No se guardan secretos, tokens ni payloads completos con PII en el historial ni en `metadata`.

## Fuera del modelo

- La UI del Panel Admin/Panel Usuario.
- La máquina de estados configurable por el usuario final.
- Estado calculado automáticamente por reglas de negocio.
- Los perfiles reales de estados nativos de los seis partners (SPEC-007).
- El detalle de los estados de cada tenant en la base de plataforma.
