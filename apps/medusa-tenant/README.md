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
  `channel`/`resolved` y `limit`, las más recientes primero.
- `src/lib/internal-auth.ts`: comparación del header `X-Internal-Token` contra el secreto inyectado
  por tenant; nunca devuelve el valor esperado.
- `src/api/health/route.ts`: endpoint `/health` que usa el healthcheck del worker.
- `src/api/internal/panel-users/`: usuarios del comercio con rol `admin|write|read`, hasta 3 sin contar los
  revocados. Crear, cambiar el rol, revocar, contraseña temporal y cambio de contraseña, según el
  [contrato](../../specs/006-admin-panel/contracts/medusa-panel-users.openapi.yaml).
- `src/lib/passwords.ts`: scrypt con 32 MB por cálculo, para que varios a la vez entren en la memoria del
  contenedor. Los hashes de versiones anteriores no se aceptan.
- `src/lib/panel-actor.ts`: resuelve a la persona en cada solicitud. Rechaza a quien fue revocado o no cambió
  su contraseña temporal.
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
TENANT_ID, TENANT_SLUG, MERCHANT_NAME
NOTIFICATIONS_GATEWAY_URL, NOTIFICATIONS_GATEWAY_TOKEN
TRACKING_BASE_URL, TRACKING_LINK_SECRET
USER_PANEL_BASE_URL
```

`DATABASE_PASSWORD`, `JWT_SECRET`, `COOKIE_SECRET`, `MEDUSA_INTERNAL_TOKEN`,
`NOTIFICATIONS_GATEWAY_TOKEN` y `TRACKING_LINK_SECRET` se inyectan desde el gestor de secretos. El token interno es único por tenant y protege las rutas `/internal/*`
(`panel-users`, `orders` y `orders/alerts`). El n8n del tenant lo consume mediante una credencial
de header; no se guarda en la base de plataforma ni en el workflow.

`MERCHANT_NAME` es el nombre inicial del comercio. El vigente está en `merchant_profile` y se cambia con
`PUT /internal/merchant-profile`, que funciona también con el tenant suspendido.

## Desarrollo y build

```bash
cd apps/medusa-tenant
npm install
npm run db:migrate
npm run dev
```

- `medusa db:migrate` solo ejecuta las migraciones de los módulos de Medusa. Las de `src/migrations` las
  aplica después `src/scripts/migrate.ts`, que registra cada una en la tabla `tenant_migrations`. El
  contenedor ejecuta los dos pasos en cada arranque.
- `@mikro-orm/*` debe tener la versión exacta que usa Medusa. Al actualizar Medusa, actualizar ambas;
  `tests/unit/test_medusa_build.py` de `apps/admin-api` falla si difieren.
- Generar `package-lock.json` con el npm de Node 22, el de la imagen. Con otra versión, `npm ci` puede
  rechazarlo.
- El primer arranque crea todo el esquema y tarda más de un minuto con 1 CPU; los siguientes, unos 20
  segundos.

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
en `CREATED`, avanza hasta el estado que informa el canal según el catálogo versionado del pedido, preserva el estado
válido anterior cuando falta el mapeo y registra una alerta. La tabla `order_status` y la versión 1
son la base; los estados custom se agregan como versiones nuevas del catálogo.

El upsert se apoya en la restricción única parcial `(channel, external_order_id)`. Un mismo número
de pedido en canales distintos es un pedido distinto. Los ítems se sincronizan con el módulo Order
de Medusa: se reconocen por `external_item_id` y el pedido queda con los del último evento que los
informe; los campos de canal se actualizan en la misma transacción lógica del request.

## Límites actuales

Los estados custom se agregan como versiones de datos del catálogo (no con una migración de código
por tenant); no se editan workflows de n8n desde este runtime. La lectura de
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
- `POST /internal/orders` crea el pedido en `CREATED` y lo avanza hasta el estado informado, aunque
  saltee pasos. Nunca lo hace retroceder: guarda la diferencia en `channel_status`. Devuelve
  `422 INVALID_STATE_TRANSITION` si el estado no existe en la versión del pedido.

Los estados custom son adicionales o reemplazos por tenant; `CREATED`, `CANCELLED` y `FAILED` no se
reemplazan. Un reemplazo de `DELIVERED` es un cierre terminal. Los pedidos existentes conservan su
versión e historial. Los roles `admin` y `write` pueden transitar; `read` solo consulta.

La implementación ya no requiere una migración de código por tenant para los estados custom: son
versiones de datos del catálogo. Los perfiles reales de mapeo de los partners siguen en SPEC-007; el
perfil `test-v1` se parametriza en n8n y Medusa conserva `mapping_version`.

## Notificaciones (SPEC-004)

`Migration20260101000003.ts` agrega los eventos, los envíos, los consumidores con sus preferencias, los
canales y los enlaces de seguimiento. Cada cambio de estado guarda su evento en la misma transacción y
`services/notifications/dispatcher.ts` crea los envíos y los manda al gateway de `admin-api`. Este
contenedor nunca recibe la clave de Novu ni guarda credenciales de proveedores.

| Rutas | Uso | Acceso |
|---|---|---|
| `/internal/notifications/channels` | Credenciales, estado y prueba de cada canal | `admin` |
| `/internal/notifications/deliveries` | Qué se envió y qué falló | `admin` |
| `/internal/notifications/me/preferences` | Email de avisos de cada persona | `admin`, `write` |
| `/internal/notifications/orders/{id}/tracking-link` | Enlace para el consumidor | `admin`, `write` |
| `/internal/notifications/ingestion-failures` | Informe de fallos de ingesta | Solo la plataforma |
| `/public/tracking` | Pedido, preferencias y Telegram del consumidor | Token del enlace |

| Job | Frecuencia | Función |
|---|---|---|
| `notification-dispatch` | Cada minuto | Retoma lo pendiente y registra cuánto espera |
| `notification-retention` | Diaria, 06:30 UTC | Borra lo cerrado hace más de 90 días, los contactos sin uso y, a los 7 días, los sucesos cuyo pedido nunca llegó (con alerta) |

La operación está en [`docs/runbooks/notifications.md`](../../docs/runbooks/notifications.md).

## Suspensión (SPEC-008)

`GET` y `PUT /internal/access` leen y cambian el estado de acceso, solo con el token interno.
`Migration20260101000004.ts` lo guarda en `tenant_access`, así que se conserva al reiniciar.

Un middleware global (`src/api/middlewares.ts`) lo consulta en cada pedido. Con el acceso bloqueado:

| Ruta | Respuesta |
|---|---|
| `/health`, `/internal/access` | Normal |
| `/public/*` | `404`, sin mencionar la suspensión |
| `/internal/*` de la plataforma | Se puede leer; las escrituras reciben `503` y Convoy las conserva |
| Lo demás, también con una sesión abierta | `403 TENANT_SUSPENDED` |

Si no puede leer el estado, responde `503`. Una ruta nueva queda bloqueada por defecto.

## Panel Usuario (SPEC-006)

`src/api/panel/` es la API de la aplicación del comerciante, según su
[contrato](../../specs/007-user-panel/contracts/user-panel.openapi.yaml). Es lo único que Traefik publica de este contenedor
en el dominio de la aplicación. `Migration20260101000006.ts` agrega las sesiones, la actividad y sus índices.

`Migration20260101000007.ts` agrega lo que usan los canales reales (SPEC-007): el plazo y la entrega del pedido, las acciones que
se le informan al canal y los sucesos que llegan antes que su pedido.

`src/services/channel-actions/` responde a los canales reales:

- `rules.ts`: qué admite cada canal, con sus tiempos y motivos.
- `store.ts`: guarda cada decisión. Hay una sola en curso por pedido.
- `dispatcher.ts`: la envía a `channel-gateway` (`CHANNEL_GATEWAY_URL`), reintenta, y revisa los vencimientos. Un job lo llama
  cada minuto; una decisión nueva, en el momento.

Con un canal conectado, salir de `CREATED` y cancelar solo se hacen así: `/transitions` responde `409 CHANNEL_ACTION_REQUIRED`,
también en `/internal`.

- Toda ruta se escribe con `panelRoute(rol, …)` de `src/lib/panel-routes.ts`, que comprueba la sesión, el origen y el rol.
  `tests/contract/test_user_panel_permissions.py` de `apps/admin-api` falla si una ruta no está en el contrato o no
  rechaza a quien debe.
- `src/services/panel/` tiene la lógica. Los cambios de estado, usuarios y canales usan los mismos servicios que `/internal`.
- Un error sin código conocido se registra solo con su nombre y una referencia, porque su texto puede traer datos.
- Traefik y Medusa registran las direcciones: ningún dato personal va en la consulta. La búsqueda usa `X-Search`.
