# Modelo de Datos — Ingesta de webhooks de pedidos

**Fecha**: 2026-12-23  
**Spec**: [spec.md](spec.md)  
**Plan**: [plan.md](plan.md)

Este modelo describe los datos de control que necesita la ingesta y los datos de pedido que
persiste cada tenant. La base de plataforma conserva metadatos de configuración y referencias; los
pedidos, clientes, alertas de mapeo y datos de negocio viven en la base Medusa del tenant. Convoy
conserva el historial de eventos y entregas, y n8n conserva los workflows. La plataforma no los
duplica.

## Límites de almacenamiento

- **Base de plataforma**: `channel_source_configs`, `tenant_channels`, `tenant_resources`,
  `secret_references`, `provisioning_attempts` y las referencias cruzadas de Convoy, n8n y Medusa.
  Es configuración de control multi-tenant.
- **Base de cada tenant (Medusa)**: pedidos, ítems, clientes, estados canónicos, alertas de mapeo y
  datos de negocio. Un tenant, una base y un rol.
- **Convoy**: un proyecto compartido, sources por tenant/canal, endpoints por tenant/canal, suscripciones,
  eventos, event deliveries y delivery attempts. La plataforma guarda identificadores y URLs, no el
  historial de entregas.
- **n8n**: una instancia compartida, un workflow por tenant/canal y una credencial por tenant. La plataforma
  guarda el id del workflow y la versión de plantilla; no guarda el contenido operativo de las
  ejecuciones.
- **Traefik**: configuración dinámica derivada de `channel_source_configs`; las rutas se pueden
  reconstruir desde la base de control.
- **Gestor de secretos**: valores de HMAC de canal, secreto de endpoint
  Convoy, token interno de Medusa y API keys de plataforma. La base guarda solo referencias.

## Relaciones

```text
tenants 1 ─── N channel_source_configs
tenants 1 ─── N tenant_channels
tenants 1 ─── N tenant_resources
tenants 1 ─── N secret_references
channel_source_configs 1 ─── 1 source de Convoy
channel_source_configs 1 ─── 1 endpoint de Convoy (tenant/canal)
channel_source_configs 1 ─── 1 suscripción de Convoy
channel_source_configs 1 ─── 1 workflow de n8n
channel_source_configs 1 ─── 1 ruta dinámica de Traefik

Medusa tenant:
orders 1 ─── N order_items
orders 1 ─── N order_ingestion_alerts
orders N ─── 1 order_status (canonical_status referencia el código)
```

## Entidades de la base de plataforma

### `channel_source_configs`

Representa la configuración de ingesta de un canal de un tenant. Es la fuente de control para la ruta
pública, el source de Convoy, el endpoint de destino y la referencia al secreto de firma.

| Campo | Tipo | Reglas |
|---|---|---|
| `id` | UUID | PK. |
| `tenant_id` | UUID | FK a `tenants.id`; NOT NULL. |
| `channel` | enum | Uno de los canales seleccionados del tenant. |
| `convoy_project_id` | varchar(255) | Proyecto de Convoy, compartido; NOT NULL. |
| `source_id` | varchar(255) | ID del source HTTP en Convoy; NOT NULL. |
| `source_url` | varchar(1024) | URL generada por Convoy para el source; NOT NULL. |
| `public_url` | varchar(1024) | URL pública estable con slug y canal; NOT NULL. |
| `route_name` | varchar(255) | Nombre de la ruta dinámica de Traefik; NOT NULL. |
| `endpoint_id` | varchar(255) | Endpoint de Convoy que entrega al workflow de n8n; NOT NULL. |
| `subscription_id` | varchar(255) | Suscripción source→endpoint; NOT NULL. |
| `n8n_workflow_id` | varchar(255) | Workflow de n8n del canal; NOT NULL. |
| `hmac_secret_ref` | varchar(255) | Referencia al secreto HMAC del canal; nulo hasta configurar. |
| `endpoint_secret_ref` | varchar(255) | Referencia al secreto del endpoint de Convoy; NOT NULL. |
| `verifier_profile` | jsonb | Header, hash y encoding del verificador; versión del perfil. No contiene el secreto. |
| `verifier_profile_version` | varchar(64) | Versión del perfil de canal usado. |
| `idempotency_key_locations` | jsonb | Ubicaciones del `event_id` en el evento (por ejemplo `request.body.event_id`). |
| `retry_policy` | jsonb | Política efectiva del canal (`type`, `duration`, `retry_count`). |
| `status` | enum | `pending_credentials`, `configured`, `disabled`. |
| `configured_at` | timestamptz | Nulo hasta completar la verificación. |
| `created_at` | timestamptz | NOT NULL. |
| `updated_at` | timestamptz | NOT NULL. |

Restricciones:

- `UNIQUE (tenant_id, channel)`.
- `UNIQUE (source_id)` y `UNIQUE (endpoint_id)`: un source y un endpoint pertenecen a una sola
  configuración.
- `status = 'configured'` requiere `hmac_secret_ref` no nulo y `configured_at` no nulo.
- La URL pública se deriva del slug del tenant y del canal; no se almacena una URL arbitraria.
- Un tenant suspendido conserva la fila y el estado de cada canal; solo se retiran sus rutas (SPEC-008).

### `tenant_channels`

La tabla de SPEC-001 se conserva. La existencia de la fila indica que el canal fue seleccionado y
`credential_status` refleja si la ingesta está habilitada. La configuración fina de source, ruta y
secreto está en `channel_source_configs`.

| Campo | Tipo | Reglas |
|---|---|---|
| `tenant_id` | UUID | FK a `tenants.id`; NOT NULL. |
| `channel` | enum | Canal seleccionado. |
| `credential_status` | enum | `pending_credentials`, `configured`. |
| `created_at` / `updated_at` | timestamptz | NOT NULL. |

`credential_status = configured` requiere una fila `channel_source_configs` con
`status = configured`. El alta no exige este valor; los canales seleccionados sin credenciales
quedan en `pending_credentials`.

### `tenant_resources` y `secret_references`

Se conservan los modelos de SPEC-001 con estas extensiones:

- Nuevos recursos de Convoy por canal:
  - `convoy_endpoint` con `resource_key = endpoint:<channel>`;
  - `convoy_source` con `resource_key = source:<channel>`;
  - `convoy_subscription` con `resource_key = subscription:<channel>`.
- Cada tenant tiene una fila `convoy_project` con `resource_key = project`, y todas apuntan al mismo
  proyecto compartido.
- Los `convoy_workflow` de n8n conservan la referencia y la versión de la plantilla; el workflow
  contiene la ruta `/webhooks/{tenant_slug}/{channel}` y los parámetros de Medusa.
- La metadata de recursos puede incluir URL generada, nombre de workflow, versión de plantilla,
  nombre de contenedor o nombre de base; nunca secretos.
- Los nuevos nombres de secreto previstos son:
  - `medusa_internal_token`;
  - `channel_hmac_secret:<channel>`;
  - `convoy_endpoint_secret:<channel>`.

`secret_references` mantiene `UNIQUE (attempt_id, secret_name)`. Los secretos de canal configurados
después del provisioning se referencian desde `channel_source_configs.hmac_secret_ref` y su valor
vive en el gestor de secretos; no se copian a la base de plataforma. El secreto del endpoint se
referencia desde `channel_source_configs.endpoint_secret_ref`.

### `tenant_channels` y la API de lectura

La API de detalle del tenant expone, por canal, la configuración visible:

- `channel`;
- `credential_status`;
- `webhook_url`: la URL pública con slug y canal;
- `ingestion_status`: `pending_credentials`, `configured` o `disabled`.

No expone `source_id`, `endpoint_id`, secretos ni URLs internas de Convoy/n8n en respuestas de
operador no privilegiado. La API administrativa (sesión de operador) puede exponer las referencias
técnicas necesarias para el diagnóstico.

## Entidades de la base del tenant (Medusa)

### `order` — campos de ingesta

La migración de SPEC-001 creó `order_status`, `order.canonical_status`, `order.raw_status` y
`order.channel`. Esta funcionalidad agrega:

| Campo | Tipo | Reglas |
|---|---|---|
| `external_order_id` | varchar(255) | Identificador del pedido en el canal; nulo para pedidos nativos de Medusa. |
| `external_total` | numeric(14,2) | Total normalizado del pedido; opcional si el canal no lo informa. |
| `external_currency` | char(3) | Moneda ISO 4217 normalizada; debe coincidir con `order.currency_code` cuando existe. |
| `external_customer` | jsonb | Snapshot normalizado del cliente informado por el canal; sin secretos. |
| `external_created_at` | timestamptz | Fecha de creación informada por el canal; opcional. |
| `external_updated_at` | timestamptz | Fecha de última actualización informada por el canal; opcional. |
| `status_mapping_missing` | boolean | Verdadero si el último evento no encontró mapeo de estado. |
| `last_event_id` | varchar(255) | Último `event_id` aplicado; permite trazabilidad y defensa ante reintentos. |

Restricciones:

- `UNIQUE (channel, external_order_id)` para pedidos con `external_order_id` no nulo; es la
  garantía atómica de no duplicidad.
- `channel` es obligatorio para pedidos ingestados y pertenece a los canales de la plataforma.
- `canonical_status` referencia un código de `order_status`; su valor se valida en la API y en la
  base.
- `currency_code` de Medusa y `external_currency` deben ser consistentes; la API rechaza una
  moneda desconocida cuando el canal la informa.
- Las actualizaciones de un pedido existente no crean una fila nueva; actualizan los campos
  presentes y `external_updated_at`.
- Los campos opcionales ausentes en una actualización no borran los valores ya conocidos.
- La identidad del pedido es `(channel, external_order_id)`. El `order.id` de Medusa es estable y
  se expone en la respuesta de la API interna.

`customer` se normaliza a `order.email`, `order.customer_id` (cuando se crea/encuentra un cliente)
y `external_customer` para el snapshot. `items` se normalizan a las líneas de pedido de Medusa;
`total` y `currency` se guardan en los campos anteriores y en la estructura de totales de Medusa.
Los estados canónicos y el `raw_status` se rigen por la tabla `order_status` de SPEC-001.

### `order_ingestion_alert`

Registra una alerta de mapeo faltante asociada a un pedido del tenant.

| Campo | Tipo | Reglas |
|---|---|---|
| `id` | UUID | PK. |
| `order_id` | varchar(255) | FK lógica a `order.id` de la base del tenant; NOT NULL. |
| `channel` | enum | Canal del evento. |
| `external_order_id` | varchar(255) | Identificador externo del pedido. |
| `event_id` | varchar(255) | Evento que originó la alerta. |
| `raw_status` | varchar(128) | Estado nativo no mapeado. |
| `canonical_status` | varchar(64) | Estado aplicado (`CREATED` para pedido nuevo; el conservado para uno existente). |
| `detected_at` | timestamptz | NOT NULL. |
| `resolved_at` | timestamptz | Nulo mientras la alerta está abierta. |

Restricciones: `UNIQUE (order_id, event_id, raw_status)`. Un reintento del mismo evento no genera
una alerta duplicada. La alerta se puede resolver cuando SPEC-007 incorpora el mapeo; la gestión de
resolución pertenece al Panel Admin (SPEC-005) y a la evolución de la plantilla del canal.

### `order_status`

Se conserva la tabla de SPEC-001 con los códigos canónicos `CREATED`, `IN_PREPARATION`, `READY`,
`IN_TRANSIT`, `DELIVERED`, `CANCELLED` y `FAILED`. La API de ingesta solo acepta un código existente
cuando el mapeo está presente. Las reglas de transición, los estados custom y el historial se rigen
por SPEC-003; esta funcionalidad no las redefine.

## Entidades fuera de la base de plataforma

### Convoy

- **Proyecto** (`incoming`): uno para todos los tenants. El límite de aislamiento es el source y el
  endpoint de cada tenant/canal.
- **Source HTTP**: uno por tenant/canal. Tiene URL generada, verificador HMAC, ubicaciones de
  idempotencia y referencia a la configuración de canal.
- **Endpoint**: uno por tenant/canal. URL HTTPS del webhook de n8n del canal, `owner_id` =
  `tenant_id`, secreto de firma hacia n8n.
- **Suscripción**: una por tenant/canal, source→endpoint; puede sobrescribir la política de
  reintentos.
- **Evento**: evento recibido y deduplicado por el source. Es la fuente de `received`.
- **Event delivery**: entrega del evento a un endpoint; tiene estado y cantidad de intentos. Es la
  fuente de `delivered`, `failed` y `retried`.
- **Delivery attempt**: cada intento individual; la API de lectura puede exponer el último error.
- **Event ID / idempotency**: el source usa la clave configurada; Convoy registra duplicados y no
  genera nuevas entregas.

### n8n

- **Proyecto**: uno por tenant; propiedad del operador.
- **Workflow**: uno por tenant/canal; nombre `{slug}-{channel}-workflow`, ruta
  `/webhooks/{tenant_slug}/{channel}`, versión de plantilla.
- **Credenciales**: una credencial de header para la API interna de Medusa (`X-Internal-Token`) y
  el secreto de verificación de Convoy. Se asocian al workflow del tenant.
- **Ejecución**: no se persiste en la base de plataforma; los errores se reflejan en la entrega de
  Convoy y en la traza de la plataforma.

### Traefik

- **Ruta dinámica**: una por tenant/canal publicada, con `Host` y `Path` y reescritura al source de
  Convoy. El archivo se deriva de `channel_source_configs`.
- **Servicio de Convoy**: destino del rewrite; no se expone la URL generada del source en la URL
  pública del canal.

## Modelo de lectura y métricas

La lectura de entregas se construye a partir de Convoy, no de una copia propia:

| Métrica | Definición |
|---|---|
| `received` | Cantidad de eventos del proyecto del tenant para el canal y rango solicitados. |
| `delivered` | Cantidad de event deliveries con estado exitoso. |
| `failed` | Cantidad de event deliveries que agotaron sus reintentos (`Failure`). |
| `discarded` | Cantidad de event deliveries descartadas con el endpoint detenido (`Discarded`). |
| `truncated` | Hay más datos de los que se leyeron y las cantidades son un mínimo. |
| `retried` | Cantidad de event deliveries con más de un intento. |
| `last_error` | Último error informado por Convoy para una entrega fallida. |

Las métricas se devuelven por tenant y canal. El detalle incluye `event_id`, `channel`, estado de la
entrega, número de intentos y marcas de tiempo. Las alertas de mapeo se leen desde el Medusa del
tenant y se consultan por la API administrativa a través de la API interna del tenant. No se guardan
cuerpos de pedido en la base de plataforma.

## Transiciones de estado

### Configuración de canal

```text
pending_credentials -> configured -> disabled -> configured
```

- `pending_credentials`: el canal está seleccionado y el source existe, pero no hay verificación
  HMAC configurada; la ruta pública no se publica.
- `configured`: secreto de verificación guardado, source actualizado, ruta publicada y endpoint
  operativo.
- `disabled`: canal deshabilitado por un operador; la ruta se retira. Habilitarlo vuelve a `configured`
  sin recrear el tenant. Suspender un tenant no cambia este estado.

### Evento y entrega (Convoy)

```text
recibido -> deduplicado (sin nueva entrega)
        -> entregado
        -> fallido -> reintento -> entregado | fallido agotado
```

Convoy mantiene la máquina real de reintentos; la plataforma solo la lee. `retry_count` incluye el
intento inicial; por defecto son cinco intentos con espera exponencial base 30 segundos.

### Pedido

```text
(no existe) -> creado (CREATED)
             -> actualizado (estado canónico / raw_status / datos)
```

El pedido no se borra al recibir una actualización. Las transiciones entre estados canónicos, los
estados custom y el historial pertenecen a SPEC-003. Un evento con un estado desconocido deja el
pedido nuevo en `CREATED` y conserva el último estado conocido en un pedido existente, con una
alerta de mapeo faltante.

### Alerta de mapeo

```text
abierta -> resuelta
```

La alerta se abre cuando no existe mapeo para el `raw_status`; se resuelve cuando SPEC-007 o la
plantilla del canal incorpora el mapeo y el operador lo confirma. El detalle de resolución y la UI
pertenecen a SPEC-005/SPEC-007.

## Reglas de validación e idempotencia

| Regla | Implementación |
|---|---|
| Firma del canal válida | Convoy verifica HMAC en el source; un evento inválido no llega a n8n. |
| Tenant/canal válidos y activos | La ruta pública solo existe para una configuración `configured`; el workflow valida también slug y canal. |
| Canal no seleccionado | No hay configuración/ruta para ese canal; la URL responde 404. |
| Tenant suspendido | Sus rutas se retiran y sus canales conservan su estado; la reactivación republica solo las de los `configured`. |
| `event_id` duplicado | El source de Convoy deduplica según las ubicaciones del perfil; no se genera una segunda entrega. |
| Pedido duplicado | Restricción única `(channel, external_order_id)` en Medusa; el upsert no crea un segundo pedido. |
| Evento nuevo de pedido existente | Upsert que actualiza estado/datos; no crea otro pedido. |
| Mismo `external_order_id` en otro canal | Clave compuesta distinta; dos pedidos independientes. |
| `external_order_id` ausente | La API interna y el workflow de n8n rechazan el evento con validación; no se usan IDs sintéticos. |
| Payload o estado nativo inválido | El workflow rechaza o marca `mapping_missing`; no se decide un estado final fuera de la tabla canónica. |
| Campos opcionales ausentes en una actualización | La API conserva los valores preexistentes. |
| Eventos concurrentes del mismo pedido | La restricción única resuelve la carrera; existe un solo pedido. |
| Reintento de un evento ya entregado | La identidad del pedido evita duplicados; n8n es idempotente. |
| Reintento de una configuración de source | La API de Convoy y las claves lógicas hacen la operación idempotente. |
| Secreto de canal ausente | No se publica la ruta; los eventos productivos no se aceptan. |

## Convenciones de nombres

- **Proyecto Convoy**: `platform-ingestion`, tipo `incoming`, compartido.
- **Source**: `{slug}-{channel}-source`.
- **Endpoint**: `{slug}-{channel}-endpoint`.
- **Suscripción**: `{slug}-{channel}-subscription`.
- **Workflow n8n**: `{slug}-{channel}-workflow`.
- **Ruta n8n**: `/webhooks/{tenant_slug}/{channel}`.
- **URL pública**: `https://webhooks.{platform_domain}/webhooks/{tenant_slug}/{channel}`.
- **Credencial n8n de Medusa**: `medusa-{slug}`.
- **Ruta dinámica Traefik**: `webhook-{slug}-{channel}`.
- **Archivo dinámico**: `webhook-{slug}-{channel}.yaml`.
- **Secretos**: `medusa_internal_token`,
  `channel_hmac_secret:<channel>`, `convoy_endpoint_secret:<channel>`.

## Seguridad y retención

- La base de plataforma no guarda valores de HMAC, tokens internos, secretos de endpoint ni API keys
  de proyecto. Guarda referencias y metadatos.
- Los logs no incluyen cuerpos completos de pedidos, direcciones, teléfonos ni secretos. Incluyen
  `tenant_id`, `channel`, `event_id` y `correlation_id` para trazabilidad.
- El payload original permanece en Convoy según su política de retención; Medusa conserva los
  campos del pedido y el snapshot normalizado del cliente. Las alertas no contienen PII.
- La URL pública no autentica; la firma HMAC del canal y el token interno de Medusa son los
  controles de autenticidad. La firma de Convoy hacia n8n protege el salto interno.
- La rotación del secreto HMAC o del token interno requiere actualizar el gestor, el source o el
  contenedor y la credencial de n8n sin reconstruir el tenant.
- Los payloads con PII se protegen en la base del tenant; el Panel Admin solo recibe metadatos
  agregados y las alertas sin el cuerpo.

## Fuera del modelo

No se modelan en esta funcionalidad: reglas de transición entre estados canónicos ni estados custom
(SPEC-003), preferencias de notificación (SPEC-004), interfaz del Panel Admin o Panel Usuario
(SPEC-005/006), contratos específicos de payload y firma de cada canal (SPEC-007), suspensión y
licenciamiento (SPEC-008), reportes (SPEC-009), facturación, impersonation ni compilación de APK.
