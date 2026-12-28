# Modelo de datos: Panel Admin

**Plan**: [plan.md](plan.md) | **Reglas**: [contracts/](contracts/)

## Base de plataforma (migración `0007`)

### `operators`

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid | PK |
| `email` | varchar(255) | Único, en minúsculas. No cambia |
| `role` | varchar(16) | `admin` o `read` |
| `status` | varchar(16) | `active` o `disabled` |
| `password_hash` | varchar(255) | `scrypt` con sus parámetros |
| `must_change_password` | boolean | `true` con una contraseña temporal |
| `password_expires_at` | timestamptz | Solo con contraseña temporal: 7 días |
| `mfa_secret` | text | Cifrado. Nulo hasta empezar la configuración |
| `mfa_confirmed_at` | timestamptz | Nulo hasta el primer código correcto |
| `mfa_last_step` | bigint | Último período aceptado |
| `failed_attempts` | integer | Desde 0. Vuelve a 0 con un ingreso correcto o al bloquear |
| `locked_until` | timestamptz | 15 minutos después del quinto fallo seguido |
| `last_login_at`, `created_at`, `updated_at` | timestamptz | |

Siempre queda al menos un `admin` en `active` (FR-012). Se comprueba con las filas de los administradores
bloqueadas, para que dos bajas simultáneas no dejen ninguno. Las cuentas no se borran.

Restablecer el acceso: contraseña temporal nueva, `mfa_*` en nulo, códigos de recuperación borrados,
contador en 0 y sesiones revocadas.

### `operator_sessions`

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid | PK |
| `operator_id` | uuid | FK a `operators` |
| `token_hash` | char(64) | Único. SHA-256 del valor de la cookie |
| `stage` | varchar(16) | `setup` o `active` |
| `created_at` | timestamptz | |
| `last_activity_at` | timestamptz | Se actualiza como máximo una vez por minuto |
| `expires_at` | timestamptz | 12 horas; 15 minutos en `setup` |
| `revoked_at` | timestamptz | Nulo mientras vale |

Vale si no está revocada ni vencida, tuvo actividad en los últimos 30 minutos y su operador está `active`. Al
completar la configuración se revoca y se crea otra. Las vencidas hace más de 30 días se borran.

### `operator_recovery_codes`

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid | PK |
| `operator_id` | uuid | FK a `operators`, borrado en cascada |
| `code_hash` | char(64) | Único por operador |
| `used_at` | timestamptz | Se marca con una actualización condicionada: un solo uso |

### `operator_activity`

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid | PK |
| `occurred_at` | timestamptz | |
| `actor` | varchar(255) | Correo del operador, `server` para los comandos. Nulo si no se reconoció la cuenta |
| `action` | varchar(64) | Nombre de la operación, por ejemplo `suspendTenant` o `login` |
| `tenant_id` | uuid | FK a `tenants`. Nulo si no corresponde |
| `target_type`, `target_id` | varchar | `channel`, `panel_user` u `operator`, con su identificador |
| `outcome` | varchar(16) | `succeeded`, `accepted`, `rejected` o `failed`. Nulo hasta terminar |
| `error_code` | varchar(64) | Sin textos de los servicios |
| `reference_type`, `reference_id` | varchar, uuid | `license_operation`, `channel_change` o `provisioning_attempt` |
| `correlation_id` | varchar(64) | La referencia que ve el operador en un error |

Índices en `(occurred_at, id)`, `(tenant_id, occurred_at)` y `(actor, occurred_at)`. Un trigger rechaza el
borrado y toda actualización que no sea completar, una vez, `outcome`, `error_code`, `tenant_id` y la
referencia. `tenant_id` se completa solo en un alta, cuando recién se conoce.

### `channel_changes`

Agregar o quitar un canal.

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid | PK |
| `tenant_id` | uuid | FK a `tenants` |
| `channel` | varchar(32) | |
| `action` | varchar(16) | `add` o `remove` |
| `status` | varchar(16) | `queued`, `running`, `incomplete`, `succeeded` o `cancelled` |
| `failed_step` | varchar(32) | Ver [channel-changes.md](contracts/channel-changes.md) |
| `error_code` | varchar(64) | |
| `requested_by`, `last_requested_by` | varchar(255) | |
| `created_at`, `updated_at`, `finished_at` | timestamptz | |

Índice único parcial en `(tenant_id, channel)` donde `status` no es `succeeded` ni `cancelled`.

```text
queued ──> running ──> succeeded
              └──────> incomplete ──> queued     (reintento del operador)
                                └──> cancelled  (se quitó un canal que no terminó de agregarse)
```

### Cambios en lo existente

- `tenant_channels`: la fila se crea al aceptar un `add` y se borra al aceptar un `remove`.
- `channel_source_configs`: se borra al completar un `remove`. Agrega `template_version`, varchar(64) y nulo,
  que completa la reconciliación en los canales existentes.
- `secret_references`: el alta deja de crear `initial_user_password:*`. La migración no borra las existentes;
  el runbook indica cómo hacerlo.
- `tenant_health_checks`: cada comprobación a pedido agrega filas, asociadas al último intento de alta.

## Base de cada comercio (`Migration20260101000005`)

### `panel_user`

| Columna | Cambio |
|---|---|
| `password_expires_at` | timestamptz, nulo. Solo con contraseña temporal: 7 días |
| `revoked_at` | timestamptz, nulo. Los usuarios existentes quedan vigentes |

Estado que muestra el panel: `revoked` si tiene `revoked_at`; `pending` si debe cambiar la contraseña;
`active` en otro caso.

- Máximo 3 filas sin `revoked_at`, controlado con un bloqueo de la transacción.
- Toda lectura de personas exige `revoked_at` nulo: permisos, cambio de estados y destinatarios de avisos. Los
  avisos ya preparados para alguien revocado no se envían.
- Quien debe cambiar la contraseña recibe `403 PASSWORD_CHANGE_REQUIRED` en cualquier operación.

### `merchant_profile`

Una sola fila: `name` varchar(255), nulo, y `updated_at`. Si `name` es nulo se usa `MERCHANT_NAME`.
