# Modelo de Datos — Alta de tenant (provisioning)

**Fecha**: 2026-12-22
**Spec**: [spec.md](spec.md)
**Plan**: [plan.md](plan.md)

Este modelo describe el estado de control que necesita el orquestador de provisioning. El dominio
de negocio (pedidos, estados, usuarios del Panel Usuario y credenciales de usuarios) permanece en la
instancia Medusa de cada tenant. La base de plataforma no almacena secretos ni valores de
credenciales.

## Límites de almacenamiento

- **Base de plataforma**: tenants, canales seleccionados, intentos, pasos, referencias a recursos,
  referencias a secretos y snapshots de salud. Es estado de control multi-tenant.
- **Base de cada tenant (Medusa)**: usuarios del Panel Usuario, roles, estados del pedido y datos de
  negocio. Un tenant, una base y un rol de base.
- **Keygate, Convoy y n8n**: conservan sus propios objetos (customer/licencia, fuentes y
  subscriptions, workflows y credencial). La plataforma guarda solo sus identificadores y referencias.
- **Gestor de secretos**: conserva los valores generados. La base de plataforma guarda únicamente
  referencias.

## Relaciones

```text
tenants 1 ─── N tenant_channels
tenants 1 ─── N provisioning_attempts
provisioning_attempts 1 ─── N provisioning_steps
provisioning_attempts 1 ─── N tenant_resources
provisioning_attempts 1 ─── N secret_references
tenants 1 ─── N tenant_health_checks
```

`tenant_resources` y `secret_references` pertenecen al intento que los creó. El intento más reciente
de un tenant es el que la API expone como intento actual. Los registros de intentos anteriores se
conservan para auditoría y trazabilidad.

## Entidades de la base de plataforma

### `tenants`

| Campo | Tipo | Reglas |
|---|---|---|
| `id` | UUID | PK; se expone como `tenant_id` en la API. |
| `slug` | varchar(48) | NOT NULL; único globalmente; `^[a-z0-9]([a-z0-9-]*[a-z0-9])?$`; longitud 3–48. |
| `name` | varchar(255) | NOT NULL; obligatorio; puede repetirse entre tenants. |
| `country_code` | char(2) | NOT NULL; uno de `AR`, `CL`, `PE`, `BO`. |
| `plan_code` | varchar(64) | NOT NULL; código de plan validado contra Keygate antes de crear el tenant (SPEC-008). |
| `status` | enum | `provisioning`, `active`, `provisioning_failed`, `suspending`, `suspended`, `reactivating` (los tres de SPEC-008). |
| `created_by` | varchar(255) | Subject del operador autenticado que inició el alta. |
| `created_at` | timestamptz | NOT NULL. |
| `updated_at` | timestamptz | NOT NULL. |

Restricciones: `UNIQUE (slug)`; `CHECK (country_code IN ('AR','CL','PE','BO'))`. El nombre no es
único; si dos nombres producen el mismo slug, el alta se rechaza con `TENANT_SLUG_CONFLICT`.

### `tenant_channels`

Representa los canales seleccionados para el tenant. La existencia de la fila significa que el canal
fue seleccionado; la columna `credential_status` permite mostrar que aún faltan credenciales.

| Campo | Tipo | Reglas |
|---|---|---|
| `tenant_id` | UUID | FK a `tenants.id`; NOT NULL. |
| `channel` | enum | `pedidosya`, `rappi`, `mercado_libre`, `glovo`, `uber_eats`, `cabify`. |
| `credential_status` | enum | `pending_credentials` (inicial), `configured` (cuando un flujo posterior carga credenciales). |
| `created_at` | timestamptz | NOT NULL. |
| `updated_at` | timestamptz | NOT NULL. |

Restricciones: `PRIMARY KEY (tenant_id, channel)`. El alta exige al menos una fila.

### `provisioning_attempts`

| Campo | Tipo | Reglas |
|---|---|---|
| `id` | UUID | PK; se expone como `attempt_id` y es el `provisioning_id` del intento. |
| `tenant_id` | UUID | FK a `tenants.id`; NOT NULL. |
| `idempotency_key` | varchar(128) | NOT NULL; UNIQUE; venía en el header `Idempotency-Key`. |
| `request_hash` | char(64) | NOT NULL; SHA-256 del JSON canónico de la solicitud. |
| `request_snapshot` | jsonb | NOT NULL; copia de la solicitud necesaria para reintentar (nombre, país, plan, canales y usuarios iniciales). No contiene secretos. |
| `status` | enum | `queued`, `running`, `succeeded`, `failed`. |
| `cleanup_status` | enum | `not_required`, `pending`, `running`, `succeeded`, `failed`. |
| `current_step` | varchar(64) | Paso en ejecución; nulo si no está corriendo. |
| `failed_step` | varchar(64) | Paso que falló; nulo si no falló. |
| `error_code` | varchar(64) | Código de error en inglés; nulo si no falló. |
| `error_message` | text | Mensaje saneado; nunca contiene secretos. |
| `triggered_by` | varchar(255) | Subject del operador que inició este intento. |
| `created_at` | timestamptz | NOT NULL. |
| `started_at` | timestamptz | Inicio de ejecución. |
| `finished_at` | timestamptz | Fin de la ejecución de provisioning (no necesariamente de la limpieza). |
| `cleanup_started_at` | timestamptz | Inicio de la limpieza. |
| `cleanup_finished_at` | timestamptz | Fin de la limpieza. |
| `updated_at` | timestamptz | NOT NULL. |

Restricciones e índices:

- `UNIQUE (idempotency_key)`.
- Índice parcial único de intento bloqueante por tenant: como máximo una fila por `tenant_id` con
  `status IN ('queued','running')` o con `cleanup_status IN ('pending','running','failed')`.
  Un intento con limpieza fallida sigue bloqueando un alta nueva hasta que la limpieza se reintente y
  termine.
- Índice por `(tenant_id, created_at)`.
- Un intento `succeeded` debe tener `cleanup_status = 'not_required'`; un intento `failed` debe tener
  una limpieza `pending`, `running`, `succeeded` o `failed`.

Un intento nuevo de retry se crea solo cuando el intento anterior falló y su limpieza terminó. El
retry copia el `request_snapshot`, no cambia los datos del tenant y usa una nueva `idempotency_key`.

### `provisioning_steps`

| Campo | Tipo | Reglas |
|---|---|---|
| `id` | UUID | PK. |
| `attempt_id` | UUID | FK a `provisioning_attempts.id`; NOT NULL. |
| `step_key` | varchar(64) | Identificador en inglés del paso; por ejemplo `keygate_customer`, `convoy_project`, `n8n_credential`, `medusa_instance`, `initial_users`, `notifications_setup`, `health_check`. |
| `step_order` | smallint | Orden de ejecución. |
| `status` | enum | `pending`, `running`, `succeeded`, `failed`, `skipped`, `rolled_back`, `rollback_failed`. |
| `started_at` | timestamptz | Nulo hasta iniciar. |
| `finished_at` | timestamptz | Nulo hasta finalizar. |
| `error_code` | varchar(64) | Código en inglés si el paso falló. |
| `error_message` | text | Mensaje saneado; nunca contiene secretos. |
| `attempts` | smallint | Cantidad de intentos acotados del paso. |
| `updated_at` | timestamptz | NOT NULL. |

Restricciones: `UNIQUE (attempt_id, step_key)`; índice por `(attempt_id, step_order)`.

### `tenant_resources`

Cada fila representa un recurso externo del tenant y es la unidad de idempotencia y rollback.

| Campo | Tipo | Reglas |
|---|---|---|
| `id` | UUID | PK. |
| `tenant_id` | UUID | FK a `tenants.id`; NOT NULL. |
| `attempt_id` | UUID | FK a `provisioning_attempts.id`; NOT NULL. |
| `resource_type` | varchar(64) | Tipo de recurso; ver la tabla siguiente. |
| `resource_key` | varchar(128) | Clave lógica única dentro del tenant y tipo; por ejemplo `project`, `source:rappi`, `workflow:rappi`, `user:admin@example.com`. |
| `external_id` | varchar(255) | Identificador en el sistema proveedor; nulo mientras se crea. |
| `status` | enum | `creating`, `ready`, `deleting`, `deleted`, `delete_failed`. |
| `metadata` | jsonb | Datos operativos del proveedor; no puede contener secretos ni contraseñas. |
| `created_at` | timestamptz | NOT NULL. |
| `updated_at` | timestamptz | NOT NULL. |

Restricciones e índices:

- `UNIQUE (attempt_id, resource_type, resource_key)` — evita duplicados dentro de un intento.
- Índice parcial único `(tenant_id, resource_type, resource_key)` para filas con
  `status IN ('creating','ready','deleting')`: un tenant no puede tener dos recursos activos del
  mismo tipo y clave aunque provengan de intentos distintos.
- Los recursos en `deleted` se conservan como historial del intento. El intento siguiente crea filas
  propias; el índice parcial no bloquea esos registros históricos.

Tipos de recurso previstos:

| `resource_type` | `resource_key` de ejemplo | Cuándo se crea |
|---|---|---|
| `keygate_customer` | `customer` | Paso de Keygate. |
| `keygate_license` | `license:<plan_code>` | Paso de Keygate. |
| `convoy_project` | `project` | Paso de Convoy. Referencia al proyecto compartido: el rollback no lo elimina. |
| `convoy_source` | `source:<channel>` | Un source por canal seleccionado. |
| `convoy_endpoint` | `endpoint` | Endpoint del tenant en Convoy. |
| `convoy_subscription` | `subscription:<channel>` | Una subscription por canal. |
| `n8n_credential` | `credential` | Paso de n8n. |
| `n8n_workflow` | `workflow:<channel>` | Un workflow plantilla clonado por canal. |
| `tenant_db` | `database` | Paso de PostgreSQL/Medusa. |
| `tenant_db_role` | `app_role` | Paso de PostgreSQL/Medusa. |
| `medusa_instance` | `instance` | Paso de Medusa. |
| `panel_user` | `user:<email>` | Usuario inicial del Panel Usuario. |
| `proxy_route` | `medusa_admin` | Ruta de subdominio del tenant. |
| `notifications` | `gateway` | Paso `notifications_setup` (SPEC-004). |
| `redis_index` | `redis_db_index` | Asignación del DB index de Redis. |

El campo `metadata` puede incluir versión de plantilla, nombre del contenedor o nombre de la base;
nunca valores de secretos. Las referencias cruzadas que expone la API (`keygate_customer_id`,
`convoy_project_id`, `n8n_credential_id`, `medusa_instance_id`) se derivan de estas filas.

### `secret_references`

| Campo | Tipo | Reglas |
|---|---|---|
| `id` | UUID | PK. |
| `tenant_id` | UUID | FK a `tenants.id`; NOT NULL. |
| `attempt_id` | UUID | FK a `provisioning_attempts.id`; NOT NULL. |
| `secret_name` | varchar(128) | Nombre lógico; por ejemplo `tenant_db_password`, `medusa_jwt_secret`, `medusa_cookie_secret`, `keygate_license_key`, `notifications_gateway_token`, `tracking_link_secret`. |
| `store_reference` | varchar(255) | Nombre/ubicación en el gestor de secretos; nunca el valor. |
| `version` | integer | Versión de la referencia. |
| `status` | enum | `active`, `deleted`. |
| `created_at` | timestamptz | NOT NULL. |
| `updated_at` | timestamptz | NOT NULL. |

Restricciones: `UNIQUE (attempt_id, secret_name)`. Las filas se marcan como `deleted` al limpiar el
intento; no se almacena el valor ni un hash reversible.

### `tenant_health_checks`

| Campo | Tipo | Reglas |
|---|---|---|
| `id` | UUID | PK. |
| `tenant_id` | UUID | FK a `tenants.id`; NOT NULL. |
| `attempt_id` | UUID | FK a `provisioning_attempts.id`; NOT NULL. |
| `component` | enum | `keygate`, `convoy`, `n8n`, `medusa`. |
| `status` | enum | `healthy`, `unhealthy`. |
| `checked_at` | timestamptz | NOT NULL. |
| `latency_ms` | integer | Latencia de la verificación; opcional. |
| `error_code` | varchar(64) | Código en inglés si corresponde. |

La API expone el último registro por componente para cada tenant y para el intento actual. Los
healthchecks globales también se ejecutan antes de activar el tenant. Los endpoints son los definidos
en el Documento Técnico: Medusa `/health`, Convoy `/health`, n8n `/healthz` y Keygate `/health`.

## Entidades que viven fuera de la base de plataforma

- **Usuario del Panel Usuario**: entidad de la identidad de Medusa del tenant. Atributos de negocio:
  email, rol (`admin`, `write`, `read`), estado y obligación de cambio de contraseña. La base de
  plataforma guarda una referencia en `tenant_resources` (`panel_user`); no guarda la contraseña, su hash ni el token de Medusa. Desde SPEC-005 el estado puede ser
  `pending`, `active` o `revoked`, el detalle del tenant ya no incluye los usuarios y se leen siempre de su base.
- **Licencia**: entidad de Keygate. Incluye plan, entitlements y estado. La plataforma guarda la
  referencia (`keygate_license`) y la referencia al secreto de la licencia si el proveedor la
  devuelve.
- **Componentes del tenant**: la base Medusa, el contenedor Medusa, los objetos de Convoy, los
  de n8n y la ruta del proxy se representan en `tenant_resources` con sus referencias
  externas. El estado de negocio de cada componente permanece en el proveedor.

## Transiciones de estado

### Tenant

```text
(alta) -> provisioning -> active
                     └-> provisioning_failed -> provisioning (retry) -> active
```

- `provisioning`: el intento está encolado o ejecutándose.
- `active`: todos los pasos terminaron y los healthchecks finales pasaron.
- `provisioning_failed`: al menos un paso falló. Se registra de inmediato, sin esperar el rollback, y
  el tenant permanece en este estado mientras la limpieza sigue en segundo plano.
- `suspending`, `suspended` y `reactivating`: los usa la suspensión manual de SPEC-008; no se producen en
  esta funcionalidad. Ver [`005-license-suspension`](../005-license-suspension/data-model.md).

No se permite el alta de un tenant con un slug existente. Un retry solo pasa por `provisioning`; no
se vuelve a crear la fila del tenant.

### Intento y limpieza

```text
queued -> running -> succeeded
                 └-> failed (cleanup_status: pending -> running -> succeeded | failed)
```

- `failed` es terminal para el provisioning; la limpieza tiene su propio estado.
- Un intento `failed` con `cleanup_status` `pending`, `running` o `failed` bloquea un intento nuevo
  del mismo tenant.
- El reintento de limpieza recoge la misma fila de intento y reintenta la liberación de recursos; no
  crea un attempt nuevo.
- Un reintento de provisioning solo se admite cuando la limpieza del intento fallido está
  `succeeded` o `not_required`. El reintento hace una transición del tenant a `provisioning` y crea
  un intento nuevo.

### Paso

```text
pending -> running -> succeeded
                   ├-> failed
                   └-> skipped
```

Los estados `rolled_back` y `rollback_failed` se usan en el historial de pasos cuando la limpieza
intenta revertir un paso ya ejecutado. Los detalles por recurso de la limpieza se registran en
`tenant_resources.status`.

## Reglas de validación e idempotencia

| Regla | Implementación |
|---|---|
| Nombre y país obligatorios. | Validación de request; `country_code` restringido a los cuatro mercados del MVP. |
| Al menos un canal de la lista permitida. | Validación de request; `tenant_channels` requiere al menos una fila. |
| Máximo tres usuarios iniciales. | Validación de request; cada usuario requiere email válido y rol `admin`, `write` o `read`; emails únicos dentro del request. |
| Slug único y derivado del nombre. | Normalización NFKD a ASCII, minúsculas, separadores a `-`, recorte a 48 caracteres; colisión -> `409 TENANT_SLUG_CONFLICT`. |
| Replay de la misma solicitud. | `idempotency_key` único; si la clave existe con el mismo `request_hash`, se devuelve el intento/tenant original; con otro hash -> `409 IDEMPOTENCY_KEY_REUSED`. |
| Un solo intento bloqueante por tenant. | Índice parcial único de `provisioning_attempts`. |
| Recurso externo único por tenant y tipo. | Clave lógica + índice parcial único de recursos activos; adaptadores find-or-create. |
| Canal no seleccionado no provisionado. | El paso de Convoy/n8n itera solo sobre `tenant_channels`; el adaptador no crea fuentes para canales ausentes. |
| Canal sin credenciales. | El alta crea la configuración de canal con `credential_status = pending_credentials`; no accede a credenciales. |
| Plan inválido. | Se valida en Keygate antes de crear el tenant (SPEC-008); la solicitud se rechaza. |
| Reintento sin duplicar. | La limpieza debe terminar antes del retry; los adaptadores son idempotentes y los nombres de recurso se derivan del slug/canal. |

## Convenciones de nombres y asignación

- **Slug**: derivado del nombre, ASCII en minúsculas, 3–48 caracteres, único globalmente.
- **Base del tenant**: `medusa_<slug con guiones reemplazados por guiones bajos>` en el servidor de
  tenants; el nombre nunca supera 63 caracteres.
- **Contenedor Medusa**: `medusa-backend-<slug>`.
- **Convoy**: proyecto compartido `platform-ingestion`; sources, endpoints y subscriptions empiezan con
  `<slug>-<channel>`.
- **n8n**: credencial `medusa-<slug>`; workflows `<slug>-<channel>-workflow`.
- **DB index de Redis**: entero asignado del rango disponible (1–15 reservando 0 para la
  plataforma). Si no hay índices disponibles, el provisioning falla con un error explícito y se
  propone pasar a key prefix en una etapa posterior.
- **Referencia externa de Keygate**: `tenant_id`.
- **Nombre de recurso en el gestor de secretos**: se construye con slug, attempt y nombre lógico; el
  valor nunca se incluye en el nombre.
- **Host público de Medusa Admin**: `{slug}.{platform_domain}`.

## Seguridad y retención

- La base de plataforma no almacena valores de secretos, contraseñas, hashes de contraseñas ni
  tokens. Los `request_snapshot` pueden contener emails y roles de usuarios iniciales, pero no
  contraseñas.
- Los logs y mensajes de error se sanean; no se registran credenciales, cabeceras de autorización ni
  cuerpos de secretos.
- El rollback borra o revoca los recursos externos y los secretos creados en el intento. Los
  registros de plataforma se conservan con estado `deleted` cuando corresponde, para auditoría y
  para evitar recreaciones accidentales.
- No se define purga de tenants en esta funcionalidad. La baja definitiva y la suspensión pertenecen
  a otras especificaciones.
- Los datos de negocio y los usuarios del Panel Usuario permanecen en la base Medusa del tenant, no
  en la base de plataforma.

## Fuera del modelo

No se modelan en esta funcionalidad: pedidos, estados custom, notificaciones, preferencias de
consumidor, credenciales de canales, facturación, impersonation, ni la baja por impago. La
actualización de datos del tenant y la baja definitiva se rigen por el alcance clarificado de la
especificación.
