# Modelo de datos: Licencias y suspensión de comercios

**Plan**: [plan.md](plan.md) | **Reglas**: [contracts/license-operations.md](contracts/license-operations.md)

## Base de plataforma (migración `0006`)

### Cambios en `tenants`

| Columna | Cambio |
|---|---|
| `status` | Se agregan `suspending` y `reactivating` al control de valores |
| `max_sources` | integer, nulo, mayor o igual a 0. Último límite conocido del plan. Solo se usa si Keygate no responde |

### `license_operations`

Una suspensión o una reactivación. El cambio de plan no usa esta tabla.

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid | PK |
| `tenant_id` | uuid | FK a `tenants`, sin borrado en cascada |
| `action` | varchar(16) | `suspend` o `reactivate` |
| `status` | varchar(16) | `queued`, `running`, `incomplete` o `succeeded` |
| `reason` | varchar(500) | Obligatorio en `suspend`, de 3 a 500 caracteres sin contar espacios de los extremos |
| `requested_by` | varchar(255) | Operador que la pidió |
| `last_requested_by` | varchar(255) | Operador del último intento |
| `created_at`, `updated_at` | timestamptz | |
| `finished_at` | timestamptz | Nulo hasta `succeeded` |

Índice único parcial en `tenant_id` donde `status <> 'succeeded'`: garantiza una operación por comercio
(FR-022). Índice en `(tenant_id, created_at)`.

```text
queued ──> running ──> succeeded
              └──────> incomplete ──> queued   (reintento del operador)
```

Una operación `queued` o `running` sin novedades por 2 minutos se vuelve a encolar sin cambiar de estado.

### `license_operation_steps`

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid | PK |
| `operation_id` | uuid | FK a `license_operations`, borrado en cascada |
| `step_key` | varchar(32) | Ver las reglas. Único por operación |
| `step_order` | integer | Orden de ejecución |
| `status` | varchar(16) | `pending`, `succeeded` o `failed` |
| `attempts` | integer | Desde 0 |
| `error_code` | varchar(64) | Nulo si no falló. Sin textos de los servicios |
| `finished_at` | timestamptz | Nulo si está pendiente |

### `license_audit_log`

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid | PK |
| `tenant_id` | uuid | FK a `tenants`, sin borrado en cascada |
| `operation_id` | uuid | FK a `license_operations`. Nulo si no aplica |
| `action` | varchar(16) | `issue`, `suspend`, `reactivate`, `change_plan` o `revoke` |
| `outcome` | varchar(16) | `requested`, `succeeded`, `incomplete`, `rejected` o `failed` |
| `actor` | varchar(255) | Operador. En `issue` y `revoke`, quien pidió el alta |
| `reason` | varchar(500) | Nulo si no corresponde |
| `details` | json | Solo `from_plan`, `to_plan`, `failed_steps`, `error_code`, `excess_sources` |
| `occurred_at` | timestamptz | |

Un trigger rechaza `UPDATE` y `DELETE`. Índice en `(tenant_id, occurred_at)`.

## Base del comercio (`Migration20260101000004`)

### `tenant_access`

| Columna | Tipo | Regla |
|---|---|---|
| `id` | boolean | PK, siempre verdadero: una sola fila |
| `suspended` | boolean | No nulo, falso por defecto |
| `updated_at` | timestamptz | |

La migración crea la fila. No guarda el motivo: el comercio no debe verlo.

## Datos que no se duplican

- **Estado de la licencia**: se consulta en Keygate. La plataforma no guarda una copia.
- **Identificador de la licencia**: ya está en `tenant_resources` (`keygate_license`).
- **Avisos**: `notification_tenants.suspended_at` y `reactivated_at`, de SPEC-004.
- **Estado previo de los canales**: `channel_source_configs.status` no cambia al suspender, y por eso no
  hay nada que restaurar (FR-016).

## Canales habilitados

Cuenta cada fila de `tenant_channels`, salvo las que tienen `channel_source_configs.status = 'disabled'`.
Un canal sin credenciales cuenta.

## Ciclo de vida del comercio

```text
active ──> suspending ──> suspended ──> reactivating ──> active
```

| Estado | Rutas públicas | Reconciliación | Cambio de plan | Canales |
|---|---|---|---|---|
| `active` | Publicadas | Sí | Sí | Habilitar y deshabilitar |
| `suspending`, `reactivating` | Según el paso | No | No | Bloqueados |
| `suspended` | Retiradas | No | Sí | Habilitar y deshabilitar, sin publicar |
| `provisioning`, `provisioning_failed` | Sin cambios de SPEC-001 | No | No | Sin cambios |
