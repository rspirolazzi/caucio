# Modelo de datos: Integraciones por canal

**Plan**: [plan.md](plan.md) | **Reglas**: [contracts/](contracts/)

## Base de plataforma (migración `0008`)

### `channel_connections`

Una por comercio y canal. Sin fila, el canal usa el formato de prueba.

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid | PK |
| `tenant_id`, `channel` | uuid, varchar(32) | Únicos juntos. `channel` solo `rappi` o `pedidosya` |
| `environment` | varchar(16) | `sandbox` o `production` |
| `country` | char(2) | De la lista de países del canal |
| `store_id` | varchar(64) | Local que representa. Único por canal y ambiente |
| `chain_id` | varchar(64) | Solo PedidosYa, obligatorio |
| `credentials_ref` | varchar(255) | Referencia al gestor. Nunca el valor |
| `webhook_secrets_ref` | varchar(255) | Clave de firma. En Rappi, una por suceso |
| `status` | varchar(24) | `connecting`, `connected`, `credentials_rejected` |
| `checked_at` | timestamptz | Última comprobación |
| `error_code` | varchar(64) | Nulo si salió bien |
| `reconciled_until` | timestamptz | Hasta dónde no falta ningún pedido. No avanza si Convoy no recibió todo o si algo entregado todavía no apareció |
| `configured_at`, `created_at`, `updated_at` | timestamptz | `configured_at` evita pisar el cambio de otro operador |

`store_id` único impide que dos comercios reciban el mismo local.

### Cambios

- `channel_changes.action` agrega `connect` y `disconnect`. Se conserva un solo cambio sin terminar por canal.
- `channel_source_configs` no cambia de forma: `verifier_profile_version` pasa a `rappi-v1` o `pedidosya-v1`.

Con `connecting`, los pedidos que ya estaban siguen avisándole al canal: las claves se comprobaron antes de guardarlas.

## Base de cada comercio (migración `Migration20260101000007`)

### Columnas nuevas en `order`

| Columna | Tipo | Regla |
|---|---|---|
| `channel_contract` | varchar(32) | `rappi-v1`, `pedidosya-v1` o nulo. Se fija al crear y no cambia |
| `respond_by` | timestamptz | Vencimiento para responder. Nulo si el canal no tiene |
| `fulfilment` | jsonb | Ver abajo |

`fulfilment`, siempre con lo que el canal informó y nada más:

| Campo | Contenido |
|---|---|
| `pickup_code` | Código de retiro |
| `delivery_by` | `channel`, `merchant` o `customer` (retira el comprador) |
| `scheduled_for` | Hora programada |
| `comments` | Comentario del pedido. El de cada producto va en sus `options` |
| `collect_amount` | Importe a cobrar al entregar |
| `discounts`, `charges` | Nombre e importe de cada uno |
| `minutes` | Tiempo sugerido, mínimo y máximo |
| `cancelled_by`, `cancel_reason` | Quién canceló y el motivo original |

Los productos guardan en sus metadatos `channel_item`, con lo que PedidosYa pide devolver: identificador y precio original.

### `channel_action`

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid | PK |
| `order_id` | text | FK a `order` |
| `kind` | varchar(16) | `accept`, `reject`, `cancel`, `ready` o `dispatched` |
| `status` | varchar(16) | Ver abajo |
| `requested_by`, `requested_by_type` | varchar | Persona que la decidió |
| `idempotency_key` | varchar(128) | Única por pedido |
| `minutes` | integer | Solo `accept` |
| `reason` | varchar(64) | Solo `reject` y `cancel`. De la lista del canal |
| `item_ids` | jsonb | Productos con problema, si el motivo los exige |
| `notified` | boolean | Falso si el canal no tiene esa acción y solo se aplicó acá |
| `attempts` | integer | Desde 0 |
| `next_attempt_at`, `locked_until` | timestamptz | Reintento y reserva |
| `expires_at` | timestamptz | Deja de reintentarse |
| `error_code` | varchar(64) | Código propio. Nunca el texto del canal |
| `created_at`, `finished_at` | timestamptz | |

- **Una sola decisión a la vez**: índice único por `order_id` donde `kind` es `accept`, `reject` o `cancel` y el estado es
  `pending` o `sending`.
- **Un solo aviso de cada tipo**: índice único por (`order_id`, `kind`) donde `kind` es `ready` o `dispatched`.

### `channel_early_event`

Sucesos de un pedido que todavía no llegó.

| Columna | Tipo | Regla |
|---|---|---|
| `channel`, `external_order_id`, `event_id` | varchar | Clave primaria |
| `payload` | jsonb | El suceso ya normalizado, sin datos de compradores |
| `received_at` | timestamptz | Se borra a los 7 días. Si nadie lo usó, genera la alerta que ya existe |

## Estados

### Acción

```text
pending --se toma--> sending --el canal confirma--> confirmed
                       |------ el canal se niega --> refused
                       |------ falla temporal -----> pending
                       |------ sin más intentos ---> failed --reintentar--> pending
pending --vence o el canal informa otra cosa------> obsolete
```

| Tipo | Efecto en el pedido al confirmar | Reintentos |
|---|---|---|
| `accept` | Creado → En preparación | 1, 2, 5 y después cada 10 s, hasta `respond_by` o 2 minutos |
| `reject` | Creado → Cancelado | Igual |
| `cancel` | Abierto → Cancelado | Igual, hasta 2 minutos |
| `ready`, `dispatched` | Ninguno: ya cambió | 10 s, 30 s, 1, 5 y 15 minutos, hasta 25 minutos |

- La confirmación y el cambio de estado van en la misma transacción, con la persona como autora. En Preparación se traduce al
  estado propio que lo reemplace, como hace la ingesta.
- Si un aviso del canal movió el pedido antes, la acción se confirma sin repetir el cambio.
- `ready` y `dispatched` se confirman solos si el canal ya informó ese estado o uno posterior, y quedan `obsolete` si el pedido
  se cierra.
- `refused` consulta el canal y aplica lo que informe, con las reglas de un aviso.

### Conexión

```text
sin conexión --claves y local correctos--> connecting --pasos terminados--> connected
connected --el canal rechaza las claves--> credentials_rejected --otras claves o comprobación correcta--> connected
cualquiera --desconectar--> sin conexión
```

`credentials_rejected` no corta la recepción.

## Reglas entre filas

- Un pedido con `channel_contract` nulo nunca crea acciones: funciona como hasta ahora.
- `ready` se crea cuando una persona cruza la posición de Listo en el flujo, y `dispatched` la de En tránsito. Un estado propio
  intermedio no crea nada, y un cambio que vino del canal tampoco. Solo se crea el que ese canal y ese reparto usan.
- Un suceso sin efecto sobre el estado conserva `channel_status`. Hoy lo borraría.
- Datos ocultos (`***`, vacíos o con asteriscos) se guardan como ausentes, y no crean un comprador.
