# Modelo de datos: Notificaciones de pedidos

**Plan**: [plan.md](plan.md) | **Reglas**: [contracts/notification-rules.md](contracts/notification-rules.md)

## Base del tenant (`Migration20260101000003`)

### `notification_event`

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid | PK |
| `type` | varchar(32) | `order.created`, `order.status_changed`, `order.cancelled`, `ingestion.failed`, `channel.test` |
| `dedupe_key` | varchar(255) | Único. `history:{id}`, `ingestion:{channel}:{reason}:{hour}` o `test:{uuid}` |
| `order_id` | text | Nulo en `ingestion.failed` y `channel.test` |
| `from_status`, `to_status` | varchar(64) | Nulos si no aplican |
| `catalog_version` | integer | Versión del pedido, para el label |
| `payload` | jsonb | Canal de venta, motivo y contador; sin datos de contacto |
| `occurred_at` | timestamptz | Momento del hecho |
| `processed_at` | timestamptz | Nulo hasta crear los envíos |

`order_status_history` es solo de agregado y no se modifica. La migración no crea eventos para el
historial previo, para no notificar pedidos viejos.

### `notification_delivery`

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid | PK |
| `event_id` | uuid | FK a `notification_event`, borrado en cascada |
| `recipient_type` | varchar(16) | `consumer` o `merchant` |
| `recipient_id` | varchar(64) | Consumidor o `panel_user`; en una prueba, el usuario que la pidió |
| `channel` | varchar(16) | `in_app`, `email`, `sms`, `telegram` o `none` |
| `status` | varchar(16) | Ver estados |
| `attempts` | integer | Intentos iniciados, de 0 a 6 |
| `attempt_started_at` | timestamptz | Inicio del intento en curso. Con valor, el próximo envío repite ese intento; nulo, inicia otro |
| `next_attempt_at` | timestamptz | Próximo intento o consulta |
| `lease_until` | timestamptz | Arriendo del dispatcher |
| `expires_at` | timestamptz | `occurred_at` + 24 h |
| `destination_masked` | varchar(128) | Por ejemplo, `j***@mail.com` |
| `reason` | varchar(64) | Código del resultado |
| `created_at`, `updated_at` | timestamptz | |

Único: `(event_id, recipient_type, recipient_id, channel)`. Índice parcial en `next_attempt_at` para
`pending` y `sent`. Índice en `(created_at, id)` para la consulta de envíos.

**Estados**

```text
pending ──> sent ──> delivered
   │          ├────> pending    (fallo temporal, quedan intentos)
   │          └────> failed     (permanente o intentos agotados)
   ├──> expired      (24 h o estado superado)
   ├──> suspended    (el gateway rechazó por suspensión)
   └──> failed       (rechazo permanente del gateway)

none ──> disabled     (evento desactivado por preferencia)
none ──> unavailable  (sin canal disponible)
```

Son finales `delivered`, `failed`, `expired`, `suspended`, `disabled` y `unavailable`. Las filas con
canal `none` se crean ya cerradas, para que toda transición tenga un resultado (SC-002). Un envío
`sent` no vence: se consulta su resultado hasta 24 h y luego se cierra como `failed` con
`RESULT_UNKNOWN`, sin reintentar, para no duplicarlo.

### `notification_consumer`

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid | PK |
| `identity_key` | char(64) | Único. SHA-256 del identificador según D10 |
| `email`, `phone` | varchar | Últimos valores válidos; opcionales |
| `telegram_linked_at` | timestamptz | Nulo si no vinculó, o si el chat dejó de funcionar |
| `telegram_link_requested_at` | timestamptz | Último enlace pedido; mientras tenga valor se consulta la vinculación |
| `created_at`, `updated_at` | timestamptz | |

`"order"` suma `notification_consumer_id` (uuid, nulo en pedidos previos; se completa al ingerir o al
primer uso).

### `notification_consumer_preference`

PK `(consumer_id, event_type)`. `channels` es un arreglo de canales; vacío significa desactivado. Sin
fila rige el valor por defecto. Acepta solo los tres eventos `order.*`.

### `notification_channel`

PK `channel`. Columnas `is_configured`, `is_enabled`, `config_public` (jsonb con datos no secretos,
como remitente o nombre del bot), `updated_by`, `updated_at`. No existe ninguna columna para valores
secretos. `in_app` se siembra configurado y habilitado.

### `panel_user_notification_preference`

PK `panel_user_id`, FK a `panel_user` con borrado en cascada. `email_enabled` es falso por defecto. El
aviso en la aplicación está siempre activo; SPEC-006 agrega si suena.

### `tracking_link`

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid | PK, incluido en el token |
| `order_id` | text | Único |
| `consumer_id` | uuid | FK |
| `version` | integer | Aumenta al revocar y emitir otro |
| `revoked_at` | timestamptz | Nulo si está activo |
| `expires_at` | timestamptz | Se fija en el cierre + 30 días; nulo mientras el pedido está abierto |

El cierre es la llegada a un estado con `is_terminal` en el catálogo del pedido.

## Base de plataforma (Alembic `0005`)

### `notification_tenants`

| Columna | Tipo | Regla |
|---|---|---|
| `tenant_id` | uuid | PK y FK a `tenants` |
| `token_hash` | char(64) | Único. SHA-256 del token del gateway |
| `suspended_at`, `reactivated_at` | timestamptz | Los escribe el ciclo de vida del tenant |
| `created_at`, `updated_at` | timestamptz | |

### `notification_credential_audit`

Solo de agregado: `id`, `tenant_id`, `channel`, `action` (`created`, `replaced`, `deleted`, `tested`),
`actor_id`, `result`, `occurred_at`. Nunca contiene valores.

## Identificadores en Novu

| Recurso | Identificador |
|---|---|
| Context | `tenant: {tenant_id}` |
| Integración | `{tenant_id}-{channel}` |
| Suscriptor de pedido | `{tenant_id}:o:{order_id}` |
| Suscriptor de consumidor | `{tenant_id}:c:{consumer_id}` |
| Suscriptor del comerciante | `{tenant_id}:u:{panel_user_id}` |
| Email de plataforma | `platform-email` |
| Transacción | `{delivery_id}:{attempt}` |

El gateway construye estos valores; los tenants solo envían los identificadores locales.

## Retención

Un job diario elimina eventos cerrados, con sus envíos, a los 90 días, y vacía `email` y `phone` de
consumidores sin pedidos abiertos ni enlaces vigentes. Las preferencias se conservan.
