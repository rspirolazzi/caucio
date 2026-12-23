# medusa-tenant — Runtime Medusa por tenant

Imagen Medusa 2.x que el control plane crea una vez por tenant. Contiene la extensión de estados
canónicos del pedido y las tablas de identidad de usuarios del Panel Usuario que utiliza el
provisioning.

## Contenido

- `medusa-config.ts`: configuración de Medusa. Acepta `DATABASE_URL` o las variables
  `DATABASE_HOST`, `DATABASE_PORT`, `DATABASE_NAME`, `DATABASE_USER` y `DATABASE_PASSWORD` que inyecta
  el orquestador.
- `src/migrations/Migration20260101000000.ts`: crea `order_status` con los estados canónicos
  `CREATED`, `IN_PREPARATION`, `READY`, `IN_TRANSIT`, `DELIVERED`, `CANCELLED` y `FAILED`; agrega
  `canonical_status`, `raw_status` y `channel` a `order`; extiende `user` con `panel_role` y
  `must_change_password`; crea `panel_user`.
- `src/migrations/Migration20260101000001.ts`: agrega la identidad externa del pedido
  (`external_order_id`, total, moneda, cliente, fechas, `status_mapping_missing`,
  `last_event_id`), el índice único `(channel, external_order_id)` y `order_ingestion_alert` con
  unicidad `(order_id, event_id, raw_status)`.
- `src/services/order-ingestion.ts`: upsert por `(channel, external_order_id)` usando el módulo
  Order de Medusa para la creación/actualización y SQL para los campos de canal; conserva el último
  estado canónico válido, normaliza `mapping_missing` y crea alertas idempotentes.
- `src/api/internal/orders/route.ts`: `POST /internal/orders` con token interno del tenant, 201 en
  creación, 200 en actualización, 401 sin token y 422 para payload inválido.
- `src/api/internal/orders/alerts/route.ts`: `GET /internal/orders/alerts` con filtros
  `channel`/`resolved`, `limit` y `next_cursor`.
- `src/lib/internal-auth.ts`: comparación del header `X-Internal-Token` contra el secreto inyectado
  por tenant; nunca devuelve el valor esperado.
- `src/api/health/route.ts`: endpoint `/health` que usa el healthcheck del worker.
- `src/api/internal/panel-users/route.ts`: alta idempotente de usuarios iniciales con rol
  `admin|write|read` y contraseña temporal hasheada.
- `src/api/internal/panel-users/[email]/route.ts`: eliminación de un usuario inicial durante el
  rollback.
- `src/i18n/es-AR.json`: labels en español de los estados canónicos. La clave canónica permanece en
  inglés.

## Contrato de ejecución

El contenedor no debe exponerse directamente; el worker lo publica en la red interna de la
plataforma. La ruta pública de Medusa Admin se publica mediante etiquetas de Traefik con el slug y
el dominio de la plataforma. El runtime debe arrancar después de las migraciones; el healthcheck se
expone cuando el bootstrap terminó.

Variables relevantes:

```text
DATABASE_HOST, DATABASE_PORT, DATABASE_NAME, DATABASE_USER, DATABASE_PASSWORD
DATABASE_SSL=false
REDIS_URL
JWT_SECRET, COOKIE_SECRET
MEDUSA_INTERNAL_TOKEN
MEDUSA_BACKEND_URL
```

`DATABASE_PASSWORD`, `JWT_SECRET`, `COOKIE_SECRET` y `MEDUSA_INTERNAL_TOKEN` se inyectan desde el
gestor de secretos. El token interno es único por tenant y protege las rutas `/internal/*`
(`panel-users`, `orders` y `orders/alerts`). El n8n del tenant lo consume mediante una credencial
de header; no se guarda en la base de plataforma ni en el workflow.

## Desarrollo y build

```bash
cd apps/medusa-tenant
npm install
npm run db:migrate
npm run dev
```

Para construir la imagen que usa el control plane:

```bash
docker build -t medusa-tenant:local apps/medusa-tenant
```

El proyecto no tiene un `.venv` porque no es un proyecto Python. El contenedor es la unidad de
ejecución de cada tenant.

## Ingesta de pedidos y SPEC-003

El contrato de la API interna está en
[`specs/002-webhook-ingestion/contracts/medusa-order-ingestion.openapi.yaml`](../../specs/002-webhook-ingestion/contracts/medusa-order-ingestion.openapi.yaml).
La normalización de payloads de canal ocurre en n8n; Medusa valida el modelo común, crea el pedido
en `CREATED`, aplica la transición contra el catálogo versionado del pedido, preserva el estado
válido anterior cuando falta el mapeo y registra una alerta. La tabla `order_status` y la versión 1
son la base; los estados custom se agregan como versiones nuevas del catálogo.

El upsert se apoya en la restricción única parcial `(channel, external_order_id)`. Un mismo número
de pedido en canales distintos es un pedido distinto. Los ítems se sincronizan con el módulo Order
de Medusa; los campos de canal se actualizan en la misma transacción lógica del request.

## Límites actuales

Los estados custom se agregan como versiones de datos del catálogo (no con una migración de código
por tenant); no se editan workflows de n8n desde este runtime. La autenticación del Panel Usuario se
definirá sobre `panel_user` en la especificación del panel, no en este provisioning. La lectura de
alertas usa `limit` y devuelve `next_cursor: null` en esta entrega.

## Catálogo versionado de estados (SPEC-003)

La migración `Migration20260101000002.ts` implementa el catálogo versionado en la base de cada
tenant. Agrega `order_state_catalog_version`, `order_state_definition`, `order_state_transition` y
`order_status_history`, suma `order.state_catalog_version` y `order.mapping_version`, siembra la
versión 1 con los siete estados canónicos, backfillea pedidos existentes y crea el trigger
append-only del historial.

- `GET /internal/order-states` y `GET /internal/order-states/versions` leen el catálogo.
- `POST /internal/order-states` crea una versión custom desde `base_version`; es idempotente por
  `client_request_id`.
- `POST /internal/orders/{id}/transitions` valida y aplica una transición contra la versión fijada al
  pedido.
- `GET /internal/orders/{id}/status-history` devuelve el historial cronológico.
- `POST /internal/orders` crea el pedido en `CREATED`, valida la primera transición antes de crear y
  devuelve `422 INVALID_STATE_TRANSITION` cuando no es alcanzable.

Los estados custom son adicionales o reemplazos por tenant; `CREATED`, `CANCELLED` y `FAILED` no se
reemplazan. Un reemplazo de `DELIVERED` es un cierre terminal. Los pedidos existentes conservan su
versión e historial. Los roles `admin` y `write` pueden transitar; `read` solo consulta.

La implementación ya no requiere una migración de código por tenant para los estados custom: son
versiones de datos del catálogo. Los perfiles reales de mapeo de los partners siguen en SPEC-007; el
perfil `test-v1` se parametriza en n8n y Medusa conserva `mapping_version`.
