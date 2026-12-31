# Documento Técnico — Plataforma Omnicanal

**Versión:** 1.5
**Estado:** Vigente
**Depende de:** `.specify/memory/constitution.md` v1.5.0

---

## 1. Stack y responsabilidades

| Componente | Rol | Multi-tenant |
|---|---|---|
| Panel Admin (FastAPI + Next.js) | Control plane, orquestador de provisioning | Global |
| Keygate | Licencias, planes, suspensión manual | Global |
| Convoy | Gateway de webhooks, validación, dedupe, routing por owner_id | Global |
| n8n | Orquestación de ingesta y normalización | Global (workflows y credencial por tenant) |
| Medusa backend | OMS, estados, pedidos | 1 contenedor por cliente |
| Medusa Admin frontend | UI de gestión | 1 build compartido, ruteo por subdominio |
| PostgreSQL | Persistencia | 1 servidor plataforma + 1 servidor tenants (1 DB por cliente) |
| Redis | Colas, cache, event bus | 1 servidor, DB index por tenant |
| Novu | Notificaciones multicanal | Global |
| Expo | Panel Usuario (web y Android; iOS sin validar) | 1 app compartida, N organizaciones lógicas |

---

## 2. Topología para 5 clientes (un host)
┌─────────────────────────────────────────────────────────────┐
│ Reverse proxy (Traefik/Caddy) — TLS + routing por subdominio │
└─────────────────────────────────────────────────────────────┘
│
├── admin.tuempresa.com → Panel Admin (FastAPI + Next.js)
├── app.tuempresa.com → Panel Usuario (1 app para todos)
│ └─ /api/{comercio} → /panel del Medusa de ese comercio
├── clienteA.tuempresa.com → Medusa Admin (frontend compartido)
│ └─ /api → Medusa backend A
├── clienteB.tuempresa.com → Medusa Admin (mismo frontend)
│ └─ /api → Medusa backend B
└── webhooks.tuempresa.com → Convoy (ingesta)

Contenedores:
[Global] proxy, admin-fastapi, admin-next, convoy (api+worker+scheduler+socket),
n8n, keygate, novu (api+worker+ws+dashboard), tracking-page, user-panel, medusa-admin-frontend (1 solo)
[Global] postgres-plataforma → DBs: convoy, n8n, keygate
[Global] mongodb y redis propios de novu
[Global] postgres-tenants → DBs: medusa_a, medusa_b, medusa_c, medusa_d, medusa_e
[Global] redis → DB index 1..N por tenant
[Por cliente] medusa-backend-A, medusa-backend-B, ... (5 contenedores)

### 2.1 Estimación de recursos (5 clientes)

| Componente | RAM aprox. |
|---|---|
| PostgreSQL plataforma + tenants | 250–400 MB |
| Redis | 30–100 MB |
| Convoy (4 procesos Go) | 200–300 MB |
| Keygate | 50–100 MB |
| Novu (4 servicios, MongoDB y Redis) | 1.7–2.4 GB |
| Página de seguimiento (nginx) | 10 MB |
| Panel Usuario web (nginx) | 10 MB |
| n8n (modo normal) | 300–500 MB |
| Panel Admin (FastAPI + Next.js) | 250–400 MB |
| Medusa backend × 5 | 1.25–2 GB |
| Medusa Admin frontend compartido | 50–150 MB |
| Reverse proxy | 50 MB |
| **Total** | **~4.2–6.4 GB** |

Recomendación de host: **12 GB RAM / 4 vCPU** para 5 clientes con margen. Con 8 GB se opera al
límite. Novu es la causa del aumento: usa MongoDB en vez de PostgreSQL y no comparte su Redis.

### 2.2 Decisiones finas de performance

- **PostgreSQL**: dos servidores (plataforma y tenants), no uno ni cinco. Una
  DB por cliente en el servidor de tenants.
- **PgBouncer** delante de Postgres en modo **session** (para no romper
  prepared statements de MikroORM).
- **Redis**: un servidor, un DB index por tenant. Asignar `redis://redis:6379/1`
  a cliente A, `/2` a cliente B, etc. Si se superan los 16 DBs, pasar a key
  prefix o Redis por tenant.
- **Medusa Admin frontend**: un solo build compartido, ruteado por subdominio
  hacia el backend de cada cliente. Si el build embebe la URL del backend en
  tiempo de compilación, generar N builds estáticos (~50 MB cada uno), no N
  contenedores SSR.
- **Límites de recursos**: `--memory=512m --cpus=1` por Medusa backend,
  `--memory=1g` para Postgres.
- **n8n**: modo normal para 5 clientes; pasar a queue mode cuando aparezcan
  workflows lentos o timeouts de webhook.
- **Healthchecks y arranque ordenado**: el orquestador no marca un tenant como
  activo hasta que Medusa responde `/health` y las migraciones terminaron.

---

## 3. Provisioning (FastAPI)

Endpoint `POST /admin/tenants` ejecuta en orden:

1. Crear registro del tenant en DB de plataforma.
2. Keygate: emitir la licencia según el plan, con el `tenant_id` como referencia.
3. Convoy: crear sources + endpoints + subscriptions del tenant en el proyecto
   compartido (`owner_id = tenant_id`).
4. n8n: crear la credencial del tenant + clonar workflow templates de sus canales.
5. Medusa: crear contenedor + DB + migraciones + usuario admin (hasta 3) +
   seed de estados canónicos + estados custom del cliente.
6. Guardar IDs cruzados (`tenant_id` ↔ `keygate_id`, `convoy_project_id`,
   `n8n_credential_id`, `medusa_instance_id`).
7. Marcar tenant como `active` solo tras healthcheck exitoso.

**Rollback idempotente**: si un paso falla, destruir la instancia recién
creada, liberar namespace/contenedor y marcar `provisioning_failed`. Usar un
`provisioning_id` único por intento para evitar instancias huérfanas.

---

## 4. Baja por impago (FastAPI)

- **Disparo**: botón manual en Panel Admin (sin Stripe en MVP).
- **Secuencia** (detalle en la sección 16):
  1. Keygate: suspender licencia.
  2. Traefik: retirar las rutas de webhooks y de seguimiento del tenant.
  3. Convoy: pausar los endpoints del tenant.
  4. n8n: desactivar los workflows del tenant.
  5. Bloquear el acceso en el Medusa del tenant, también para las sesiones abiertas.
- **No se eliminan contenedores ni DBs**; se marca `suspended`.
- **Reactivación**: inverso de los pasos, sin re-provisionar.

---

## 5. Idempotencia y deduplicación

- Constraint único en Medusa: `(channel, external_order_id)`.
- Convoy deduplica por `event_id` y reintenta con backoff.
- n8n no decide estados finales; solo normaliza y llama a Medusa.
- Cabify: dedupe por `journey_id + state`, con `event_date` para desempate.
- La garantía de idempotencia vive en la base de datos, no en el orquestador.

---

## 6. Observabilidad mínima

- Logs estructurados por `tenant_id` en todos los servicios.
- Métricas: webhooks recibidos/fallidos por canal, latencia de normalización,
  ejecuciones n8n por tenant, salud de contenedores Medusa.
- Alertas: provisioning fallido, cola de Convoy creciendo, Medusa no healthy.

---

## 7. n8n multi-tenant

- Una **instancia n8n compartida** (edición Community, sin proyectos); el operador es dueño absoluto.
- Los clientes **no acceden a n8n** ni pueden editar/crear workflows.
- Workflows template por canal clonados por tenant y canal: `<slug>-<canal>-workflow`.
- Webhook URL con tenant slug validado en el primer nodo.
- Una credencial de Medusa por tenant (`medusa-<slug>`), que solo usan sus workflows.
- Una baja borra los objetos del tenant por nombre exacto; nunca los de otro.

---

## 8. Notificaciones con Novu

- Novu multi-tenant con **Contexts**: cada comerciante (tenant) tiene sus
  propias credenciales de proveedor (Twilio, Telegram, SMTP, proveedor WS).
- Las preferencias de notificación se guardan en la base de la instancia
  Medusa del tenant, que resuelve los canales antes de enviar.
- El consumidor final recibe WebSocket/SMS/email/Telegram según lo que el
  comerciante configure en su Panel Usuario.
- El comerciante recibe sus avisos en el Panel Usuario, desde su propia base y sin pasar por Novu, y por
  email si lo activa.
- El Medusa del tenant guarda cada evento junto con el cambio de estado y despacha los avisos por el
  gateway de `admin-api`. Solo el gateway conoce la clave de Novu.
- Novu guarda sus datos y las credenciales cifradas en **MongoDB**; no usa el PostgreSQL de la
  plataforma. El detalle está en `specs/004-order-notifications` y en
  [`docs/runbooks/notifications.md`](runbooks/notifications.md).
- **Telegram** es el canal de pruebas en desarrollo (gratuito).

---

## 9. Gestión de secretos

### 9.1 Reglas

- Ningún secreto en código, tests, documentación, commits ni capturas.
- `.env` por servicio para desarrollo local.
- `.env.example` obligatorio en el repo con todas las claves y valores
  placeholder (`CHANGE_ME`, `your-api-key-here`).
- `.gitignore` incluye `.env`, `.env.*`, `*.pem`, `*.key`, `secrets/`,
  `credentials/`. Solo se versiona `.env.example`.
- Producción: Docker secrets en MVP; Vault o Kubernetes Secrets al escalar.
- El orquestador inyecta secretos por tenant en el contenedor de Medusa sin
  escribirlos en código ni en la imagen.
- Rotación de secretos sin redeploy de código.
- Auditoría de accesos a secretos en producción.

### 9.2 Jerarquía por entorno

| Entorno | Mecanismo |
|---|---|
| Local / desarrollo | `.env` no versionado + `.env.example` versionado |
| Staging | Docker secrets o `.env` montado por el orquestador |
| Producción (MVP) | Docker secrets |
| Producción (escala) | Vault / Kubernetes Secrets |

### 9.3 Secretos por tenant

Los secretos de cada cliente (credenciales de canales, DB password, JWT
secret de su Medusa) se generan en el provisioning, se almacenan en el gestor
de secretos y se inyectan al contenedor en el arranque. El Panel Admin nunca
los persiste en su propia base de datos en texto plano; solo guarda
referencias.

---

## 10. Estrategia de ingesta: webhooks vs polling

- **Webhooks** (PedidosYa, Rappi, Glovo, Uber Eats, ML en su mayoría):
  entran por **Convoy → n8n → Medusa**.
- **`channel-gateway`** va delante de Convoy solo para Rappi: su firma incluye la hora y exige contestar un control del
  local, dos cosas que Convoy no hace. También es el único que le habla a los canales: Medusa le pide aceptar, rechazar o
  avisar, y nunca tiene sus claves. Es un proceso aparte de la API para que reiniciarla no apague locales.
- **Recuperación**: `admin-channel-worker` le pregunta a Rappi y PedidosYa qué pedidos tienen y entrega a Convoy los que
  faltan. No reemplaza al webhook. Ver [channel-integrations](runbooks/channel-integrations.md).
- **Polling** (fuentes que solo exponen consulta periódica): **no pasan por
  Convoy**. Se resuelven con un **Schedule Trigger en n8n** dentro del
  proyecto del tenant, que consulta la API, normaliza y llama a Medusa.
- Convoy es un gateway de ingesta push, no un poller.
- Si en el futuro se quiere centralizar trazabilidad, el workflow de polling
  puede hacer un `POST` a Convoy con el evento normalizado, pero es opcional.

---

## 11. Rate limiting

- **En n8n, por workflow y por tenant**: usar concurrencia de workflow y nodos
  `Wait` para respetar el límite de cada partner.
- **Un workflow de polling por fuente y por tenant**, con su propio límite.
- **Documentar el límite por partner en la configuración del tenant** (Panel
  Admin guarda el límite asignado; el workflow lo lee y ajusta frecuencia).
- **Convoy** maneja reintentos y backoff para webhooks salientes; para
  llamadas entrantes a APIs de partners, el límite vive en n8n.
- **Rappi y PedidosYa** son la excepción: n8n no los llama. El límite de cada cuenta se cuenta en Redis y lo comparten
  `channel-gateway` y la recuperación, que deja lugar a las respuestas de las personas.
- Ante `429` con `Retry-After`, el workflow respeta el header.

---

## 12. Decisiones abiertas (Fase 2)

- Impersonation en Panel Admin.
- Stripe como pasarela de cobro automático.
- CSV y Mercado Pago como fuentes independientes.
- OAuth de Mercado Libre (refresh token persistido por tenant en workflow
  programado de n8n; es de un solo uso).
- Confirmación de si Cabify expone pedidos/journeys como fuente logística.
- Estrategia de multi-tenancy de Convoy si se superan los 16 DB index de Redis
  o si se requiere aislamiento adicional.
- **Volumen del proyecto compartido de Convoy y n8n.** Todos los tenants comparten servicio, base y
  colas, así que un tenant con mucho tráfico puede demorar a los demás. Falta medir ese límite. Si hace
  falta separar, las opciones son contratar las licencias (un proyecto por tenant) o levantar otra
  instancia.
- Evaluación de Kubernetes + tenant-operator/Capsule/vCluster al superar
  ~20–50 clientes.

---

## 13. Control plane y provisioning implementado (SPEC-001)

La implementación de referencia del alta de tenants vive en `apps/admin-api` (FastAPI + worker
Celery) y `apps/medusa-tenant` (imagen Medusa por tenant). La interfaz está en `apps/admin-panel`
(sección 13.5). El Panel Usuario está en `apps/user-panel` (sección 17).

### 13.1 API, worker y estado

- El endpoint `POST /admin/tenants` crea el tenant y el intento en la base de plataforma, responde
  en menos de 5 segundos y encola el provisioning con Celery.
- El worker ejecuta los pasos de forma idempotente: secretos, Keygate, Convoy, n8n, base del
  tenant, instancia Medusa, bootstrap, usuarios iniciales, healthchecks y activación.
- El estado de control se guarda en `tenants`, `tenant_channels`, `provisioning_attempts`,
  `provisioning_steps`, `tenant_resources`, `secret_references` y `tenant_health_checks`.
- Las operaciones de creación y reintento exigen `Idempotency-Key`. La restricción única de
  `tenants.slug`, la de `provisioning_attempts.idempotency_key` y los índices parciales de intentos
  y recursos son la garantía de idempotencia.
- La API expone consulta de tenant, listado y detalle de intentos, reintento de provisioning y
  reintento de limpieza. El nombre, el plan, los canales y los usuarios se cambian después del alta; la
  baja definitiva queda fuera de alcance.
- El operador entra con la sesión del Panel Admin, con rol de administrador o de lectura; con
  `APP_ENV=local` también se acepta el token fijo de `AUTH_MODE=dev`.

### 13.2 Fallos, limpieza y reintentos

- Ante un fallo de paso, el tenant pasa a `provisioning_failed` de inmediato y el intento queda
  `failed` con `cleanup_status=pending`. El worker encola la limpieza en segundo plano.
- La limpieza recorre los recursos en orden inverso, revoca/elimina licencias, proyectos de
  Convoy/n8n, contenedor Medusa, usuarios iniciales, base y rol, secretos y asignaciones de Redis.
  Es idempotente y tolera recursos ya eliminados.
- El operador puede reintentar la limpieza de un intento con `cleanup_status=failed`. El retry de
  provisioning solo se admite cuando la limpieza terminó y crea un intento nuevo a partir del
  snapshot de la solicitud.
- Los intentos atascados en `running` pueden recuperarse con la tarea periódica
  `recover_stale_attempts`; Celery usa `acks_late`.

### 13.3 Secretos, usuarios y runtime

- Los secretos por tenant se generan en el worker y se guardan en el gestor configurado: uno
  que puedan leer la API y los dos workers en producción, archivos locales en desarrollo y memoria en pruebas. La base de plataforma
  solo guarda referencias.
- Medusa recibe la contraseña de base, JWT y cookie por inyección de secretos; el nombre de la base
  y del rol se derivan del slug. La imagen `apps/medusa-tenant` ejecuta migraciones antes de exponer
  `/health`.
- Los estados canónicos viven en la migración de Medusa; los labels en español están en
  `apps/medusa-tenant/src/i18n/es-AR.json`. Los estados custom quedan para una migración posterior
  del tenant.
- Los usuarios iniciales se crean en `panel_user` del tenant con rol `admin|write|read` y contraseña
  al azar que nadie recibe. El operador genera otra desde el Panel Admin cuando la va a entregar. Los usuarios
  se leen y se modifican siempre en esa base: la plataforma no guarda una copia.
- En el compose local Medusa conecta directamente contra `postgres-tenants`. En producción se
  configura PgBouncer en modo `session` y se apuntan `TENANT_DB_PGBOUNCER_HOST` y
  `TENANT_DB_PGBOUNCER_PORT` al servicio correspondiente.

### 13.4 Operación y referencias

- El modo `INTEGRATIONS_MODE=fake` usa adaptadores en memoria para desarrollo y pruebas; los modos
  `sandbox` y `production` usan Keygate, Convoy, n8n y Medusa reales.
- El runbook operativo está en [`docs/runbooks/tenant-provisioning.md`](runbooks/tenant-provisioning.md).
- Los README de los proyectos están en [`apps/admin-api/README.md`](../apps/admin-api/README.md) y
  [`apps/medusa-tenant/README.md`](../apps/medusa-tenant/README.md).
- La guía de validación de la funcionalidad está en
  [`specs/001-tenant-provisioning/quickstart.md`](../specs/001-tenant-provisioning/quickstart.md).

### 13.5 Panel Admin (SPEC-005)

- `apps/admin-panel` es una aplicación Next.js que solo usa la API pública de `admin-api`. Traefik publica las dos
  bajo el mismo nombre: `/api/admin` y `/api/auth` van a la API y el resto a la interfaz.
- Los operadores tienen cuentas propias con segundo factor obligatorio y dos roles, administrador y lectura. La
  sesión es una cookie que JavaScript no puede leer; en la base se guarda solo su hash.
- Cada cambio se registra en `operator_activity` antes de ejecutarse. La base rechaza modificar o borrar ese
  registro, y una acción interrumpida queda sin resultado.
- Agregar o quitar un canal es una operación en segundo plano (`channel_changes`) que cambia solo lo de ese canal
  en Traefik, Convoy y n8n. Si un servicio falla, queda incompleta y se puede reintentar.
- Los usuarios del comercio y su nombre se guardan en su Medusa; la plataforma no conserva las contraseñas.
- Operación, métricas y resultados de las pruebas: [`docs/runbooks/admin-panel.md`](runbooks/admin-panel.md).

## 14. Ingesta de webhooks de pedidos (SPEC-002)

### 14.1 Topología y decisión de URL

La URL pública es `https://webhooks.{PLATFORM_DOMAIN}/webhooks/{slug}/{channel}`. Convoy no permite
personalizar la URL generada de un source, por lo que la plataforma publica el alias en Traefik
(file provider) y reescribe con `replacePath` al path del source de Convoy. Convoy valida la firma
HMAC del canal en el ingreso, deduplica por `event_id` y entrega al endpoint n8n del tenant/canal.
El source, endpoint, subscription y workflow se crean por tenant y canal dentro de un único proyecto Convoy `incoming`
(`platform-ingestion`), compartido por todos los tenants: Convoy sin licencia admite 2 proyectos y n8n
Community ninguno. Las lecturas filtran por el source o el endpoint del tenant, y
la URL pública nunca se usa como URL del source.

### 14.2 Modelo de plataforma

`channel_source_configs` guarda por `(tenant_id, channel)` los IDs de Convoy/n8n, la URL pública, la
URL generada del source, el nombre de ruta, referencias de secretos HMAC/endpoint, perfil de
verificación, idempotencia, política de reintentos y estado
`pending_credentials|configured|disabled`. No guarda valores de secretos. El HMAC del canal, el secreto del endpoint y el token interno de Medusa viven en el gestor
de secretos; `medusa_internal_token` es único por tenant.

### 14.3 Pipeline n8n y Medusa

Las plantillas de `automation/n8n/templates` implementan: Webhook → validación de slug/canal →
verificación de `X-Convoy-Signature` → normalización al modelo común → `POST /internal/orders` en
Medusa con credencial de header del tenant → respuesta explícita. Un path desalineado devuelve 403,
una firma inválida 400 y un payload sin `external_order_id` 422. Un fallo de Medusa hace fallar el
workflow y Convoy reintenta; los 4xx definitivos no se reintentan.

Medusa persiste el pedido con unicidad `(channel, external_order_id)`, extiende el `order` con
campos de canal y crea alertas idempotentes en `order_ingestion_alert`. Un evento nuevo actualiza
el pedido; un estado desconocido produce `CREATED` y `status_mapping_missing=true`, preservando el
último estado canónico válido en actualizaciones posteriores.

### 14.4 Reintentos, lecturas y reconciliación

La política por defecto es `exponential`, `duration=30`, `retry_count=5` (incluye el intento
inicial) con override en la subscription. Las lecturas administrativas consultan Convoy con la API
key del proyecto; no existe un event store de plataforma. Las alertas se leen del Medusa del
tenant con su token interno. La reconciliación
(`admin_api.reconcile_ingestion_tenants`) y la publicación de rutas
(`admin_api.sync_ingress_routes`) son idempotentes y se ejecutan en el worker. El rollback retira
rutas y `ChannelSourceConfig` además de los recursos de Convoy/n8n.

### 14.5 Operación y seguridad

El runbook está en [`docs/runbooks/webhook-ingestion.md`](runbooks/webhook-ingestion.md). El perfil
`integrations` de Compose agrega Convoy, n8n, Traefik y sus bases; `admin-worker` conserva el único
socket de Docker. Las rutas dinámicas se escriben de forma atómica en `TRAEFIK_DYNAMIC_DIR` y se
retiran al deshabilitar/suspender el canal o tenant. Los logs estructurados incluyen
`tenant_id`, `channel`, `event_id`, `attempt` y `correlation_id`, y redactan tokens, HMAC, payloads
completos con PII y secretos. Los errores de API usan `application/problem+json` con códigos en
inglés.

## 15. Gestión de estados del pedido (SPEC-003)

El catálogo de estados vive en el Medusa de cada tenant y está versionado. La versión 1 contiene los
siete estados canónicos y se crea en `Migration20260101000002.ts`; las versiones custom se crean en
el provisioning, desde la API administrativa o desde el Panel Usuario. Cada pedido queda fijado a la versión vigente al
crearse y conserva estado e historial aunque el catálogo cambie.

Las transiciones se validan contra las aristas de la versión del pedido, con bloqueo de fila y
`422 INVALID_STATE_TRANSITION` para una arista inexistente. El historial
(`order_status_history`) es append-only y registra actor, tipo, canal, versión, evento o clave de
idempotencia y timestamp. La ingesta crea el pedido en `CREATED`, valida la primera transición antes
de crear y no aplica transiciones cuando falta el mapeo. n8n conserva la tabla de mapeo versionada y
emite `mapping_version`; Medusa solo la persiste. Los roles `admin`/`write` pueden transitar y
`read` solo consulta.

El contrato administrativo está en
[`specs/003-order-state-management/contracts/admin-order-states.openapi.yaml`](../specs/003-order-state-management/contracts/admin-order-states.openapi.yaml)
y la API interna en
[`specs/003-order-state-management/contracts/medusa-order-states.openapi.yaml`](../specs/003-order-state-management/contracts/medusa-order-states.openapi.yaml).
El runbook operativo es [`docs/runbooks/order-states.md`](runbooks/order-states.md).

## 16. Licencias y suspensión (SPEC-008)

La licencia vive en Keygate y la plataforma guarda solo su referencia. El límite de canales de cada plan
es el entitlement `max_sources`; se lee de Keygate en cada alta y al habilitar un canal.

Suspender y reactivar son operaciones asíncronas: la API responde `202` y las ejecuta
`admin-license-worker`, en una cola propia para no esperar detrás de un alta. Ese worker también agrega y quita
canales y sincroniza las rutas. `admin-channel-worker` recupera, también en su propia cola, los pedidos cuyo aviso se perdió.

| Orden al suspender | Paso | Efecto |
|---|---|---|
| 1 | `keygate_license` | Suspende la licencia |
| 2 | `ingress_routes` | Retira las rutas: los webhooks y el seguimiento responden `404` |
| 3 | `convoy_endpoints` | Pausa los endpoints del tenant |
| 4 | `n8n_workflows` | Desactiva sus workflows |
| 5 | `medusa_access` | Bloquea paneles, sesiones abiertas y escrituras internas |

- Al suspender, un paso que falla no frena los demás. Reactivar va en orden inverso, se detiene en el
  primer fallo y termina con `health_check`: el tenant pasa a `active` solo si todo respondió.
- Mientras tanto el tenant figura `suspending` o `reactivating`. Los avisos se cortan al aceptar la
  suspensión y vuelven con `active`.
- Una operación fallida queda `incomplete` y se reintenta desde lo que faltó. Una abandonada por la caída
  del worker se retoma sola.
- Un índice único impide dos operaciones abiertas del mismo tenant.
- `license_audit_log` registra cada acción, también las rechazadas. PostgreSQL impide modificarlo.
- `admin_api_license_operation_duration_seconds` mide cantidad y duración por acción y resultado. La
  registra el worker, que todavía no expone métricas; su duración también está en el evento
  `license_operation_finished`.

Los contratos están en [`specs/005-license-suspension/contracts`](../specs/005-license-suspension/contracts)
y la operación en [`docs/runbooks/license-suspension.md`](runbooks/license-suspension.md).

## 17. Panel Usuario (SPEC-006)

`apps/user-panel` es una sola aplicación Expo para la web y Android. No hay una API central: habla con el Medusa de cada
comercio, en `/api/{comercio}/` del mismo dominio, y Traefik solo publica `/panel` de ese contenedor.

- **Ingreso**: comercio, correo y contraseña. La sesión es opaca, dura 30 días o 7 sin uso, y se guarda como hash. En la web
  viaja en una cookie que JavaScript no lee, limitada a ese comercio; en Android, en el almacenamiento protegido. Cinco
  fallos bloquean la cuenta 15 minutos.
- **Permisos**: cada operación declara su rol mínimo en el
  [contrato](../specs/007-user-panel/contracts/user-panel.openapi.yaml) y se lee la cuenta en cada solicitud, así que un cambio
  de rol o una baja valen en el momento. Una prueba recorre las 31 operaciones.
- **Actualización**: consulta cada 3 segundos y recibe `304` si nada cambió.
- **Pedidos**: el canal avanza un pedido pero nunca lo hace retroceder ni reabre uno cerrado; la diferencia queda en
  `channel_status`. Un cambio de estado lleva el estado que veía la persona y una clave, para no pisar a otra ni repetirse.
- **Avisos**: se guardan en la misma transacción que el hecho, y no dependen de Novu.
- **Datos personales**: en el equipo quedan solo el comercio y, en Android, la sesión. Lo que se busca viaja en un
  encabezado, porque las direcciones se registran.
- **Registro**: `panel_activity`, en la base del comercio, guarda ingresos y cambios sin datos personales.

La operación está en [`docs/runbooks/user-panel.md`](runbooks/user-panel.md) y las decisiones en
[`specs/007-user-panel/research.md`](../specs/007-user-panel/research.md).
