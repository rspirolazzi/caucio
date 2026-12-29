# Modelo de datos: Panel Usuario

**Plan**: [plan.md](plan.md) | **Reglas**: [contracts/](contracts/)

Todo vive en la base de cada comercio (migración `Migration20260101000006`). La base de plataforma no cambia.

## Tablas nuevas

### `panel_session`

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid | PK |
| `panel_user_id` | uuid | FK a `panel_user`, borrado en cascada |
| `token_hash` | char(64) | Único. SHA-256 del valor entregado |
| `client` | varchar(16) | `web` o `android` |
| `created_at` | timestamptz | |
| `last_used_at` | timestamptz | Se actualiza como máximo una vez por minuto, y no en consultas automáticas |
| `expires_at` | timestamptz | 30 días desde el ingreso |
| `revoked_at` | timestamptz | Nulo mientras vale |

Vale si no está revocada ni vencida, se usó en los últimos 7 días y su usuario no está revocado. El rol y la contraseña
temporal se leen de `panel_user` en cada solicitud. Las que dejaron de valer hace más de 30 días se borran.

| Hecho | Sesiones que se cierran |
|---|---|
| Cerrar sesión | Esa |
| Cerrar todas | Todas las de la persona |
| Cambiar la propia contraseña | Las demás de la persona |
| Generar una contraseña temporal o revocar, también desde el Panel Admin | Todas las de la persona |
| Cambiar el rol | Ninguna: el rol nuevo vale desde la acción siguiente |

### `panel_activity`

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid | PK |
| `occurred_at` | timestamptz | Índice descendente |
| `actor_id` | uuid | `panel_user`. Sin FK, para no depender de su borrado |
| `action` | varchar(64) | De una lista fija, ver abajo |
| `target` | varchar(128) | Identificador del usuario, canal o versión. Nunca un correo ni un secreto |
| `result` | varchar(16) | `succeeded`, `rejected` o `failed` |
| `error_code` | varchar(64) | Nulo si salió bien |
| `correlation_id` | varchar(64) | La referencia que ve la persona |

Solo agregado: un trigger impide modificar, y borrar antes de 365 días.

Acciones: `session.created`, `session.rejected`, `session.closed`, `session.all_closed`, `account.locked`,
`password.changed`, `user.created`, `user.role_changed`, `user.revoked`, `user.password_reset`,
`order_states.changed`, `channel.credentials_saved`, `channel.credentials_deleted`, `channel.enabled`,
`channel.disabled`, `channel.tested`.

Un intento con un correo inexistente no se guarda, para que nadie pueda llenar la tabla desde afuera. Queda en los
registros del servicio, sin el correo.

## Cambios en tablas existentes

| Tabla | Columna | Tipo | Regla |
|---|---|---|---|
| `panel_user` | `failed_attempts` | integer | Desde 0. Vuelve a 0 con un ingreso correcto, al bloquear o al cambiar la contraseña |
| `panel_user` | `locked_until` | timestamptz | 15 minutos después del quinto fallo seguido. Nulo al generar otra contraseña |
| `panel_user_notification_preference` | `sound_enabled` | boolean | Falso por defecto |
| `notification_delivery` | `read_at` | timestamptz | Solo en avisos `in_app` del comerciante |
| `order` | `channel_status` | varchar(64) | Último estado canónico informado por el canal, ya traducido. Nulo si no se reconoce |
| `order` | `channel_moved_after_close` | boolean | El canal informó otro avance con el pedido ya cancelado o fallido. Se usa en `needs_review` |

- `external_currency` pasa a quedar nula si el canal no la informa.
- Los productos guardan en sus metadatos `options` y `price_missing`.
- Los avisos `in_app` del comerciante que estaban pendientes pasan a entregados, sin leer.

**Índices nuevos**: pedidos por (`created_at` desc, `id`), por (`canonical_status`, `created_at` desc) y por
`notification_consumer_id`; envíos por (`recipient_id`, `created_at` desc) para el comerciante en `in_app`.

## Estados

### Acceso de una persona

```text
sin sesión --ingreso correcto--> activa
sin sesión --ingreso con contraseña temporal vigente--> debe cambiarla --cambio--> activa
activa --cierre, 7 días sin uso, 30 días, revocación, otra contraseña--> sin sesión
5 fallos seguidos --> bloqueada 15 minutos --> sin sesión
```

Mientras debe cambiarla solo puede cambiarla, consultar su cuenta y cerrar la sesión. El resto responde
`403 PASSWORD_CHANGE_REQUIRED`.

### Estado del pedido según quién lo cambia

| Situación, en la versión del pedido | Persona | Canal |
|---|---|---|
| El mismo estado | No cambia nada | No cambia nada |
| Un paso permitido | Avanza | Avanza |
| Más adelante, salteando pasos | `422 INVALID_STATE_TRANSITION` | Avanza directo, con una entrada |
| Más atrás | `422 INVALID_STATE_TRANSITION` | Conserva el estado y guarda `channel_status` |
| El pedido ya está cerrado | `422 INVALID_STATE_TRANSITION` | Conserva el estado y guarda `channel_status` |
| Otro lo cambió mientras se miraba | `409 ORDER_CHANGED` | No aplica |
| Estado inexistente en la versión, después de traducirlo | `422` | `422` |

"Más adelante" compara posiciones del flujo. Cancelado y fallido se alcanzan desde cualquier estado abierto.

La diferencia se muestra cuando `channel_status` no es nulo y no coincide con el estado actual.

## Reglas entre filas

- **Hasta 3 usuarios** y **nunca sin `admin`** por acción de un comerciante: con `panel_user` bloqueada para escritura,
  como en SPEC-005. El operador sí puede revocar al único `admin`.
- **Una transición por envío**: la clave que manda la aplicación es única por pedido (`uq_order_status_history_idempotency`).
- **Aviso y hecho**: se guardan en la misma transacción, para cada `admin` y `write` vigente en ese momento.
- Con el comercio suspendido no se crean avisos entregados: quedan como `suspended`, igual que en SPEC-004.
