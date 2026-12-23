# Spec Maestro — Plataforma Omnicanal de Pedidos Ecommerce LATAM

**Versión:** 1.0
**Estado:** Borrador para `/spec-clarify`
**Referencias:**
- `docs/CONSTITUTION.md` (v1.3)
- `docs/TECHNICAL_DOCUMENT.md` (v1.2)

**Cómo usar este documento:**
Cada sección `SPEC-XXX` es una capacidad independiente. El flujo SDD es:
1. `/spec-specify` toma una sección y genera su spec detallada.
2. `/spec-clarify` resuelve los marcadores `[NEEDS CLARIFICATION]` de esa sección.
3. `/spec-plan` y `/spec-tasks` derivan el plan y las tareas.
4. `/spec-implement` ejecuta.

Las secciones ya están redactadas con el nivel de detalle suficiente para que
`/spec-clarify` solo tenga que responder las preguntas abiertas y
`/spec-implement` pueda generar tareas sin volver a analizar el negocio.

---

## SPEC-001: Tenant Provisioning (Alta de cliente)

**Prioridad:** P0 — Bloqueante para todo lo demás
**Dependencias:** Keygate, Convoy, n8n, Medusa, Docker runtime

### Contexto
El operador de plataforma necesita dar de alta un nuevo cliente (tenant) y que
todos los recursos queden configurados y operativos en una sola acción, sin
intervención manual sobre cada componente.

### Historias de usuario

**US-001.1 — Alta completa de tenant**
Como operador de plataforma, quiero crear un tenant indicando su nombre, país,
plan y canales activos, y que el sistema provisione automáticamente:
- Un proyecto en Convoy con sus sources y subscriptions.
- Un proyecto en n8n con los workflows template de sus canales.
- Una instancia de Medusa con su base de datos, migraciones y estados canónicos.
- Un customer y una licencia en Keygate.
- Hasta 3 usuarios del Panel Usuario (roles admin/write/read).

**Criterios de aceptación:**
- AC-001.1: El endpoint `POST /admin/tenants` devuelve `201` con `tenant_id`
  y estado `provisioning` en menos de 5 segundos.
- AC-001.2: El tenant pasa a `active` solo cuando todos los healthchecks
  responden OK.
- AC-001.3: Si cualquier paso falla, se ejecuta rollback idempotente y el
  tenant queda en `provisioning_failed` con el paso fallido registrado.
- AC-001.4: Los IDs cruzados (`keygate_customer_id`, `convoy_project_id`,
  `n8n_project_id`, `medusa_instance_id`) quedan persistidos en la DB de
  plataforma.
- AC-001.5: Los secretos generados (DB password, JWT secret de Medusa) se
  almacenan en el gestor de secretos y nunca se escriben en logs ni en la DB
  de plataforma en texto plano.

**US-001.2 — Selección de canales en el alta**
Como operador, quiero seleccionar qué canales activa el tenant (PedidosYa,
Rappi, Mercado Libre, Glovo, Uber Eats, Cabify) y que solo se configuren esos
sources y workflows.

**Criterios de aceptación:**
- AC-001.6: Solo se crean sources/subscriptions en Convoy para los canales
  seleccionados.
- AC-001.7: Solo se clonan los workflows template correspondientes a los
  canales seleccionados.
- AC-001.8: Los canales no seleccionados no aparecen como fuentes activas en
  el Panel Usuario del tenant.

**US-001.3 — Rollback ante fallo**
Como operador, quiero que si el provisioning falla a mitad de camino, el
sistema no deje recursos huérfanos.

**Criterios de aceptación:**
- AC-001.9: Un `provisioning_id` único por intento permite verificar si ya
  existe una instancia creada antes de crear otra.
- AC-001.10: El rollback destruye contenedor Medusa, DB del tenant, proyecto
  Convoy y proyecto n8n creados en ese intento.
- AC-001.11: El tenant queda en `provisioning_failed` y puede reintentarse
  manualmente desde el Panel Admin.

### Requisitos funcionales

- RF-001.1: El orquestador debe exponer `POST /admin/tenants`, `GET
  /admin/tenants/{id}`, `PATCH /admin/tenants/{id}`, `DELETE /admin/tenants/{id}`.
- RF-001.2: El provisioning debe ser **idempotente**: reintentar con el mismo
  `provisioning_id` no debe duplicar recursos.
- RF-001.3: El orquestador debe registrar cada paso con `tenant_id` y
  `provisioning_id` en logs estructurados.
- RF-001.4: Los healthchecks deben ser HTTP/TCP contra Medusa `/health`,
  Convoy `/health`, n8n `/healthz` y Keygate `/health`.

### Fuera de alcance
- Impersonation (Fase 2).
- Stripe (Fase 2).
- Provisioning de CSV o Mercado Pago (Fase 2).

### Preguntas abiertas
- `[NEEDS CLARIFICATION]` ¿El alta debe permitir cargar las credenciales de
  canales en el mismo paso o se hace en un paso posterior de "configuración de
  fuentes"? (Recomendación: paso posterior, para no bloquear el provisioning
  si el cliente aún no tiene credenciales.)
- `[NEEDS CLARIFICATION]` ¿El nombre del tenant debe ser único globalmente o
  solo dentro de un país? (Afecta el slug del subdominio.)
- `[NEEDS CLARIFICATION]` ¿Qué política de contraseñas para los 3 usuarios
  iniciales? ¿Se genera una temporal y se fuerza cambio en primer login?
- `[NEEDS CLARIFICATION]` ¿El rollback debe ser síncrono (el endpoint espera
  a que termine) o asíncrono (devuelve `202` y el operador sigue el estado)?

---

## SPEC-002: Ingesta de webhooks (Convoy → n8n → Medusa)

**Prioridad:** P0
**Dependencias:** SPEC-001 (tenant con proyecto Convoy y n8n)

### Contexto
Los pedidos entran por webhooks de los canales. Convoy recibe, valida firma,
deduplica y rutea por `owner_id`; n8n normaliza el payload; Medusa persiste el
pedido con `external_order_id` único.

### Historias de usuario

**US-002.1 — Recepción y ruteo por tenant**
Como sistema, quiero que un webhook de Rappi para el tenant A llegue
únicamente al workflow de n8n del tenant A y nunca al de otro tenant.

**Criterios de aceptación:**
- AC-002.1: El webhook URL incluye el tenant slug
  (`/webhooks/{tenant_slug}/rappi`) y el primer nodo de n8n valida que el slug
  corresponde al proyecto del tenant.
- AC-002.2: Convoy rutea por `owner_id` = `tenant_id`; un evento con
  `owner_id` desconocido devuelve `404` y se registra en logs.
- AC-002.3: Un mismo `event_id` recibido dos veces se deduplica en Convoy y
  solo se entrega una vez a n8n.

**US-002.2 — Normalización a modelo común de pedido**
Como sistema, quiero que cualquier payload de canal se transforme en un
`Order` con campos comunes: `channel`, `external_order_id`, `status`
(canónico), `raw_status`, `customer`, `items`, `total`, `currency`,
`created_at`, `updated_at`.

**Criterios de aceptación:**
- AC-002.4: El workflow de n8n mapea los estados nativos del canal a los 5
  estados canónicos (`CREATED`, `IN_PREPARATION`, `READY`, `IN_TRANSIT`,
  `DELIVERED`) más `CANCELLED`/`FAILED`.
- AC-002.5: Medusa persiste `status` canónico + `raw_status` + `channel`.
- AC-002.6: Si el mapeo de estado no existe para un `raw_status` desconocido,
  el pedido se guarda con `status = CREATED` y se emite una alerta de mapeo
  faltante.
- AC-002.7: La constraint única `(channel, external_order_id)` impide
  duplicados a nivel DB; un intento de inserción duplicada devuelve conflicto
  y no crea un segundo pedido.

**US-002.3 — Reintentos y trazabilidad**
Como operador, quiero ver en Convoy los webhooks fallidos, reintentados y
exitosos por tenant y por canal.

**Criterios de aceptación:**
- AC-002.8: Convoy reintenta con backoff exponencial hasta N intentos
  configurables por source.
- AC-002.9: El Panel Admin muestra por tenant: `received`, `delivered`,
  `failed`, `retried` por canal.
- AC-002.10: Cada entrega fallida queda asociada a un `event_id` y un
  `tenant_id` consultable.

### Requisitos funcionales
- RF-002.1: Convoy debe tener un source por canal y un endpoint por tenant
  (o un endpoint compartido con routing por `owner_id`, según decisión de
  `[NEEDS CLARIFICATION]`).
- RF-002.2: n8n debe tener un workflow template por canal, clonado al proyecto
  del tenant.
- RF-002.3: La normalización debe ser **stateless** y no decidir estados
  finales; solo llama a la API de Medusa.

### Fuera de alcance
- Polling de fuentes sin webhook (SPEC-007, Fase 2).
- CSV (Fase 2).
- Mercado Pago como fuente independiente (Fase 2).

### Preguntas abiertas
- `[NEEDS CLARIFICATION]` ¿Un endpoint de Convoy por tenant o un endpoint
  compartido con `owner_id` en el payload? (La doc de Convoy soporta ambos;
  el compartido simplifica el alta pero requiere que el `owner_id` venga en
  cada evento.)
- `[NEEDS CLARIFICATION]` ¿Cuántos reintentos y con qué backoff por defecto
  para cada canal?
- `[NEEDS CLARIFICATION]` ¿Qué hacer si el payload de un canal no trae
  `external_order_id`? ¿Se rechaza el evento o se genera uno sintético?
- `[NEEDS CLARIFICATION]` ¿La validación de firma HMAC se hace en Convoy, en
  n8n o en ambos?

---

## SPEC-003: Gestión de estados del pedido

**Prioridad:** P0
**Dependencias:** SPEC-002 (pedido persistido en Medusa)

### Contexto
Cada tenant puede tener estados custom (Cliente A: creado → preparación →
enviado; Cliente B: creado → preparación → preparado → enviado → recibido).
Los estados canónicos viven en la migración de Medusa; los custom también.

### Historias de usuario

**US-003.1 — Estados canónicos en migración**
Como sistema, quiero que los 5 estados canónicos + cancelado/fallido existan
en la migración inicial de cada instancia Medusa.

**Criterios de aceptación:**
- AC-003.1: La migración de Medusa crea los estados `CREATED`,
  `IN_PREPARATION`, `READY`, `IN_TRANSIT`, `DELIVERED`, `CANCELLED`,
  `FAILED` con sus labels en español vía i18n.
- AC-003.2: El estado inicial de todo pedido nuevo es `CREATED`.

**US-003.2 — Estados custom por tenant**
Como operador, quiero que al dar de alta un tenant pueda definir estados
adicionales (ej. "preparado", "recibido") que se agregan a su instancia
Medusa.

**Criterios de aceptación:**
- AC-003.3: Los estados custom se agregan vía migración específica del tenant
  y no afectan a otros tenants.
- AC-003.4: Un estado custom puede ser **adicional** (se suma al flujo base)
  o **reemplazo** (sustituye un estado canónico en el flujo de ese tenant),
  según decisión de `[NEEDS CLARIFICATION]`.
- AC-003.5: El Panel Admin muestra el catálogo de estados disponibles por
  tenant.

**US-003.3 — Transiciones de estado válidas**
Como sistema, quiero que solo se permitan transiciones de estado definidas
(ej. `CREATED → IN_PREPARATION → READY → IN_TRANSIT → DELIVERED`), y que una
transición inválida se rechace.

**Criterios de aceptación:**
- AC-003.6: Medusa rechaza una transición no permitida con `422` y un código
  de error en inglés (`INVALID_STATE_TRANSITION`).
- AC-003.7: Toda transición registra `from_status`, `to_status`, `changed_by`
  (usuario o sistema), `channel` y `timestamp`.
- AC-003.8: La trazabilidad de cambios es consultable desde el Panel Usuario.

**US-003.4 — Mapeo de estados nativos → canónicos**
Como sistema, quiero que el mapeo de `raw_status` de cada canal a `status`
canónico se haga en n8n y que Medusa guarde ambos.

**Criterios de aceptación:**
- AC-003.9: El workflow de n8n de cada canal tiene una tabla de mapeo
  explícita y versionada.
- AC-003.10: Medusa expone `GET /orders/{id}/status-history` con el historial
  de transiciones.

### Requisitos funcionales
- RF-003.1: Los estados canónicos se definen en una migración base de Medusa,
  reutilizable por todos los tenants.
- RF-003.2: Los estados custom se definen en una migración por tenant
  generada en el provisioning o en una modificación posterior.
- RF-003.3: El mapeo de estados nativos vive en n8n, no en Medusa.

### Fuera de alcance
- Estados calculados automáticamente por reglas de negocio (ej. "en viaje" si
  el carrier reporta pickup) — Fase 2.
- Máquina de estados configurable por el usuario desde la UI — Fase 2.

### Preguntas abiertas
- `[NEEDS CLARIFICATION]` ¿Los estados custom se agregan como **adicionales**
  o pueden **reemplazar** un estado canónico? (La conversación mencionó "podrían
  ser ambas cosas"; hay que definir si el reemplazo es por tenant o por flujo.)
- `[NEEDS CLARIFICATION]` ¿Qué pasa con un pedido que ya está en `READY`
  cuando el tenant agrega un estado custom "preparado" entre `IN_PREPARATION`
  y `READY`? ¿Se migran los pedidos existentes o solo aplica a nuevos?
- `[NEEDS CLARIFICATION]` ¿Los estados custom tienen labels solo en español
  o también clave en inglés para la API? (La Constitución dice clave en inglés
  y label en español; confirmar.)
- `[NEEDS CLARIFICATION]` ¿Quién puede hacer transiciones de estado? ¿Solo
  roles `admin` y `write`, o también `read` puede disparar alguna?

---

## SPEC-004: Sistema de notificaciones (Novu)

**Prioridad:** P1
**Dependencias:** SPEC-003 (eventos de cambio de estado)

### Contexto
El consumidor final recibe notificaciones por WebSocket/Inbox, SMS, email y
Telegram, configuradas por el comerciante con sus propias credenciales. El
comerciante recibe notificaciones por Expo y/o email.

### Historias de usuario

**US-004.1 — Configuración de credenciales por el comerciante**
Como comerciante (usuario del Panel Usuario), quiero cargar mis credenciales
de Twilio, proveedor de WebSocket, bot de Telegram y SMTP para que las
notificaciones al consumidor final salgan con mi identidad.

**Criterios de aceptación:**
- AC-004.1: El Panel Usuario tiene una sección "Notificaciones" donde el rol
  `admin` carga credenciales por proveedor.
- AC-004.2: Las credenciales se almacenan en el gestor de secretos y se
  referencian por `tenant_id`; nunca se muestran en texto plano después de
  guardadas.
- AC-004.3: Si un proveedor no está configurado, el canal correspondiente no
  se ofrece como opción al consumidor final.

**US-004.2 — Notificación al consumidor final por cambio de estado**
Como consumidor final, quiero recibir "Tu pedido está en camino" por el canal
que yo elija (WebSocket, SMS, email, Telegram) cuando el estado de mi pedido
cambia.

**Criterios de aceptación:**
- AC-004.4: Cada cambio de estado en Medusa dispara un evento
  `order.status_changed` hacia Novu con `tenant_id`, `order_id`,
  `customer_id`, `new_status`, `old_status`.
- AC-004.5: Novu resuelve el canal según las preferencias del consumidor
  final y las credenciales del comerciante.
- AC-004.6: La notificación por WebSocket/Inbox llega en menos de 2 segundos
  desde el cambio de estado.
- AC-004.7: Si un canal falla (ej. SMS con Twilio caído), Novu reintenta y
  registra el fallo; no bloquea los demás canales.

**US-004.3 — Preferencias del consumidor final**
Como consumidor final, quiero elegir qué eventos me notifican y por qué canal.

**Criterios de aceptación:**
- AC-004.8: El consumidor final puede configurar preferencias por evento
  (`order.created`, `order.status_changed`, `order.cancelled`) y por canal.
- AC-004.9: Las preferencias se persisten por `customer_id` y `tenant_id`.
- AC-004.10: Por defecto, `order.status_changed` se notifica por WebSocket si
  el consumidor está conectado; si no, por email.

**US-004.4 — Notificación al comerciante**
Como comerciante, quiero recibir notificaciones de eventos operativos
(pedido nuevo, pedido cancelado, fallo de ingesta) por Expo y/o email.

**Criterios de aceptación:**
- AC-004.11: Los eventos `order.created` y `order.cancelled` generan una
  notificación in-app para los usuarios con rol `admin` y `write`.
- AC-004.12: El comerciante puede elegir recibir también por email.
- AC-004.13: Las notificaciones al comerciante no usan las credenciales del
  consumidor final; usan el proveedor configurado a nivel plataforma.

### Requisitos funcionales
- RF-004.1: Novu debe estar configurado con **Contexts** por tenant para
  aislar credenciales y preferencias.
- RF-004.2: Los eventos se publican desde Medusa o desde un subscriber de
  Medusa hacia Novu.
- RF-004.3: Telegram es el canal de pruebas en desarrollo (gratuito).

### Fuera de alcance
- Notificaciones push nativas (iOS/Android) más allá de Expo — Fase 2.
- Plantillas de mensajes personalizables por el comerciante — Fase 2.

### Preguntas abiertas
- `[NEEDS CLARIFICATION]` ¿Novu se integra vía API HTTP o vía SDK? (La doc de
  Novu soporta ambos; definir según el stack de Medusa.)
- `[NEEDS CLARIFICATION]` ¿Las credenciales de Twilio/Telegram se guardan en
  Novu directamente o en tu gestor de secretos y Novu las referencia?
- `[NEEDS CLARIFICATION]` ¿El consumidor final tiene una cuenta en la app para
  gestionar preferencias, o las preferencias se manejan por un link mágico en
  el SMS/email?
- `[NEEDS CLARIFICATION]` ¿Qué pasa con las notificaciones si el tenant está
  suspendido por impago? ¿Se pausan también o se dejan activas?

---

## SPEC-005: Panel Admin (control plane)

**Prioridad:** P0
**Dependencias:** SPEC-001 (provisioning), SPEC-008 (licencias)

### Contexto
Panel interno del operador para gestionar tenants, fuentes, workflows,
usuarios, licencias y salud de la plataforma.

### Historias de usuario

**US-005.1 — Listado y detalle de tenants**
Como operador, quiero ver todos los tenants con su estado (`active`,
`suspended`, `provisioning`, `provisioning_failed`) y detalles de cada uno.

**Criterios de aceptación:**
- AC-005.1: El listado muestra `name`, `country`, `plan`, `status`,
  `created_at`, `channels_active`.
- AC-005.2: El detalle muestra los IDs cruzados (`convoy_project_id`,
  `n8n_project_id`, `medusa_instance_id`, `keygate_customer_id`).
- AC-005.3: El detalle muestra el estado de salud de cada componente
  (healthcheck más reciente).

**US-005.2 — Alta y modificación de tenant**
Como operador, quiero dar de alta un tenant y modificar sus datos (nombre,
plan, canales) sin re-provisionar todo.

**Criterios de aceptación:**
- AC-005.4: La modificación de canales agrega/elimina sources en Convoy y
  workflows en n8n sin tocar Medusa.
- AC-005.5: La modificación de plan actualiza la licencia en Keygate.

**US-005.3 — Suspensión manual por impago**
Como operador, quiero suspender un tenant manualmente (botón) y que se
ejecute la secuencia de baja controlada.

**Criterios de aceptación:**
- AC-005.6: El botón "Suspender" ejecuta: Keygate suspende licencia → Convoy
  desactiva proyecto → n8n pausa workflows → login bloqueado en Panel Usuario
  y Medusa Admin.
- AC-005.7: El tenant queda en `suspended`; no se borran datos.
- AC-005.8: Existe un botón "Reactivar" que revierte la secuencia sin
  re-provisionar.

**US-005.4 — Gestión de usuarios del Panel Usuario**
Como operador, quiero crear hasta 3 usuarios por tenant con roles
`admin`, `write`, `read`.

**Criterios de aceptación:**
- AC-005.9: El alta de usuario genera credenciales temporales y fuerza cambio
  de contraseña en primer login.
- AC-005.10: No se puede crear un cuarto usuario; el sistema devuelve `422`
  con `MAX_USERS_REACHED`.
- AC-005.11: El operador puede revocar un usuario sin afectar a los demás.

### Requisitos funcionales
- RF-005.1: El Panel Admin es una app Next.js que consume la API FastAPI.
- RF-005.2: Todas las acciones destructivas (suspender, revocar usuario)
  requieren confirmación explícita.
- RF-005.3: El Panel Admin muestra el estado de provisioning en tiempo real
  (polling o WebSocket).

### Fuera de alcance
- Impersonation (Fase 2).
- Stripe (Fase 2).
- Facturación automática (Fase 2).

### Preguntas abiertas
- `[NEEDS CLARIFICATION]` ¿El Panel Admin tiene autenticación propia o usa el
  mismo proveedor de identidad que el Panel Usuario? (Recomendación: propio,
  con MFA obligatorio para operadores.)
- `[NEEDS CLARIFICATION]` ¿Los operadores pueden tener roles (super-admin,
  soporte, solo lectura) o todos ven todo?
- `[NEEDS CLARIFICATION]` ¿El listado de tenants debe paginar y filtrar por
  país/plan/estado desde el MVP?
- `[NEEDS CLARIFICATION]` ¿La suspensión manual requiere un motivo obligatorio
  registrado en auditoría?

---

## SPEC-006: Panel Usuario (Expo — Web/Android/iOS)

**Prioridad:** P0
**Dependencias:** SPEC-003 (estados), SPEC-004 (notificaciones)

### Contexto
App Expo para el cliente comerciante. Ve pedidos, clientes, detalle, estados;
administra estados custom y preferencias de notificación; roles admin/write/read.

### Historias de usuario

**US-006.1 — Listado de pedidos con filtros**
Como usuario del Panel, quiero ver los pedidos de mi organización filtrados
por estado, canal y fecha.

**Criterios de aceptación:**
- AC-006.1: El listado muestra `external_order_id`, `channel`, `status`,
  `customer`, `total`, `created_at`.
- AC-006.2: Los filtros por estado y canal funcionan en tiempo real (sin
  recargar la pantalla).
- AC-006.3: Un usuario con rol `read` ve el listado pero no puede cambiar
  estados.

**US-006.2 — Detalle de pedido y cambio de estado**
Como usuario con rol `write` o `admin`, quiero abrir un pedido y cambiar su
estado a uno permitido.

**Criterios de aceptación:**
- AC-006.4: El detalle muestra `raw_status`, `status` canónico, historial de
  transiciones, items y datos del cliente.
- AC-006.5: El cambio de estado solo ofrece transiciones válidas según la
  máquina de estados del tenant.
- AC-006.6: El cambio de estado dispara la notificación al consumidor final
  (SPEC-004).

**US-006.3 — Administración de estados custom**
Como usuario `admin`, quiero agregar o quitar estados custom de mi
organización.

**Criterios de aceptación:**
- AC-006.7: Solo el rol `admin` ve la sección de administración de estados.
- AC-006.8: Al agregar un estado custom, se crea la migración correspondiente
  en la instancia Medusa del tenant.
- AC-006.9: El cambio se refleja en el flujo de transiciones de nuevos
  pedidos; los pedidos existentes no se re-mapean automáticamente (ver
  `[NEEDS CLARIFICATION]` de SPEC-003).

**US-006.4 — Gestión de usuarios de la organización**
Como usuario `admin`, quiero invitar hasta 2 usuarios adicionales (total 3)
con roles `admin`, `write` o `read`.

**Criterios de aceptación:**
- AC-006.10: La invitación envía un email con link de activación.
- AC-006.11: No se puede superar el límite de 3 usuarios activos.
- AC-006.12: Un usuario `admin` puede cambiar el rol de otro usuario o
  revocarlo.

**US-006.5 — Preferencias de notificación del comerciante**
Como usuario, quiero elegir recibir notificaciones por Expo y/o email.

**Criterios de aceptación:**
- AC-006.13: La preferencia es por usuario, no por organización.
- AC-006.14: Por defecto, notificaciones in-app activas y email desactivado.

### Requisitos funcionales
- RF-006.1: La app Expo consume la API de Medusa del tenant (no una API
  centralizada).
- RF-006.2: La autenticación usa el proveedor de identidad de Medusa o uno
  propio con JWT por tenant.
- RF-006.3: Los strings visibles están en archivos i18n en español; el código
  en inglés.

### Fuera de alcance
- Control de stock y precios (explícitamente fuera del MVP).
- Edición de workflows (el cliente no toca n8n).
- Reportes avanzados más allá de los 5 definidos (SPEC-009).

### Preguntas abiertas
- `[NEEDS CLARIFICATION]` ¿La app Expo usa el mismo backend Medusa del tenant
  o hay una API BFF (Backend For Frontend) en FastAPI que agrega datos de
  Convoy/n8n?
- `[NEEDS CLARIFICATION]` ¿El login es por email/password, magic link o SSO
  con el proveedor de identidad del comerciante?
- `[NEEDS CLARIFICATION]` ¿La app debe funcionar offline (cache local de
  pedidos) o siempre requiere conexión?
- `[NEEDS CLARIFICATION]` ¿Las notificaciones in-app usan WebSocket directo
  contra Medusa o pasan por Novu?

---

## SPEC-007: Integraciones por canal (Sources)

**Prioridad:** P1 — Se puede empezar con mocks y activar por canal
**Dependencias:** SPEC-002 (pipeline de ingesta)

### Contexto
Cada canal tiene su propio contrato de webhook, estados nativos y requisitos
de onboarding. El MVP arranca sin credenciales reales; el desarrollo se hace
con sandbox/mocks hasta obtener aprobación de cada partner.

### Sub-especificaciones por canal

#### SPEC-007.1 — PedidosYa
- **Tipo**: Webhook + API Partner.
- **Onboarding**: Partner Portal, credenciales propias.
- **Estados nativos a mapear**: `RECEIVED`, cambios de estado y
  cancelaciones.
- **Criterios de aceptación**:
  - AC-007.1: El workflow de n8n acepta el payload de PedidosYa y lo
    normaliza a `Order`.
  - AC-007.2: El mapeo de estados cubre al menos `RECEIVED`,
    `IN_PREPARATION`, `IN_TRANSIT`, `DELIVERED`, `CANCELLED`.
  - AC-007.3: El workflow está probado con payloads de ejemplo documentados.

#### SPEC-007.2 — Rappi
- **Tipo**: Webhook order lifecycle.
- **Onboarding**: no self-serve; requiere aprobación comercial.
- **Estados nativos**: `WEBHOOK`, `READY`, `SENT`, `TAKEN`, `REJECTED`,
  `TIMEOUT`.
- **Criterios de aceptación**:
  - AC-007.4: El workflow mapea `READY → READY`, `SENT → IN_TRANSIT`,
    `TAKEN → IN_TRANSIT`, `REJECTED/TIMEOUT → CANCELLED/FAILED`.
  - AC-007.5: `WEBHOOK` se trata como evento de creación → `CREATED`.

#### SPEC-007.3 — Mercado Libre
- **Tipo**: API Órdenes/Envíos.
- **Onboarding**: credenciales de app ML; **OAuth en Fase 2** (descartado
  para MVP).
- **Estados nativos**: `pending`, `handling`, `ready_to_ship`, `shipped`,
  `delivered`, `not_delivered`, `cancelled`.
- **Criterios de aceptación**:
  - AC-007.6: El mapeo cubre los 7 estados nativos a los canónicos.
  - AC-007.7: El workflow maneja `not_delivered` como `FAILED` con
    `raw_status = not_delivered`.

#### SPEC-007.4 — Glovo
- **Tipo**: Webhook Partner API.
- **Estados nativos**: `RECEIVED`, `READY_FOR_PICKUP`, `DISPATCHED`,
  `CANCELLED`.
- **Criterios de aceptación**:
  - AC-007.8: `RECEIVED → CREATED`, `READY_FOR_PICKUP → READY`,
    `DISPATCHED → IN_TRANSIT`, `CANCELLED → CANCELLED`.

#### SPEC-007.5 — Uber Eats
- **Tipo**: Webhook Marketplace API.
- **Onboarding**: requiere aprobación escrita de Uber y acuerdo de licencia.
- **Estados nativos**: `orders.notification`, cancelaciones, ciclo de
  fulfillment.
- **Criterios de aceptación**:
  - AC-007.9: El workflow procesa `orders.notification` y extrae el estado
    de fulfillment.
  - AC-007.10: Los eventos de cancelación se mapean a `CANCELLED`.

#### SPEC-007.6 — Cabify
- **Tipo**: Webhook Journey States (logístico, no e-commerce clásico).
- **Estados nativos**: `hire → hired → arrived → pick up → drop off →
  terminated`.
- **Criterios de aceptación**:
  - AC-007.11: El mapeo trata el journey como un pedido logístico:
    `hire/hired → CREATED`, `arrived/pick up → IN_TRANSIT`,
    `drop off/terminated → DELIVERED`.
  - AC-007.12: Dedupe por `journey_id + state` con `event_date` para desempate.
- **Pregunta abierta**:
  - `[NEEDS CLARIFICATION]` ¿Cabify realmente expone pedidos/journeys como
    fuente, o solo tracking? Si no expone pedidos, se saca del MVP.

### Requisitos funcionales transversales
- RF-007.1: Cada canal tiene un workflow template en n8n versionado.
- RF-007.2: Cada canal tiene una tabla de mapeo de estados documentada.
- RF-007.3: Cada canal tiene un set de payloads de ejemplo para tests.
- RF-007.4: El rate limiting se configura por workflow y por tenant en n8n.

### Preguntas abiertas
- `[NEEDS CLARIFICATION]` ¿Qué canales tienen prioridad para el primer
  cliente real? (Define el orden de implementación de los workflows.)
- `[NEEDS CLARIFICATION]` ¿Los payloads de ejemplo se guardan en el repo como
  fixtures o se generan con un mock server?
- `[NEEDS CLARIFICATION]` ¿Hay un límite de tasa conocido para Rappi/Uber Eats
  que debamos documentar por defecto?
- `[NEEDS CLARIFICATION]` ¿Los workflows de polling (fuentes sin webhook) se
  implementan en el MVP o quedan para Fase 2?

---

## SPEC-008: Licenciamiento y suspensión (Keygate)

**Prioridad:** P1
**Dependencias:** SPEC-001 (alta de tenant)

### Contexto
Keygate gestiona planes, entitlements y el ciclo de vida de la licencia. En
el MVP no hay Stripe; la suspensión es manual desde el Panel Admin.

### Historias de usuario

**US-008.1 — Generación de licencia en el alta**
Como sistema, quiero crear un customer y una licencia en Keygate cuando se
provisiona un tenant.

**Criterios de aceptación:**
- AC-008.1: El alta crea un customer en Keygate con `tenant_id` como
  referencia externa.
- AC-008.2: La licencia se emite según el plan seleccionado (`starter`,
  `pro`, etc.) con sus entitlements.
- AC-008.3: El `license_key` se guarda referenciado en la DB de plataforma,
  nunca en texto plano.

**US-008.2 — Suspensión manual**
Como operador, quiero suspender la licencia de un tenant desde el Panel Admin.

**Criterios de aceptación:**
- AC-008.4: La suspensión en Keygate se ejecuta vía API y deja audit trail.
- AC-008.5: La suspensión dispara la secuencia de baja controlada
  (Convoy, n8n, acceso a paneles).

**US-008.3 — Reactivación**
Como operador, quiero reactivar una licencia suspendida sin re-provisionar.

**Criterios de aceptación:**
- AC-008.6: La reactivación revierte los pasos de la suspensión en orden
  inverso.
- AC-008.7: El tenant vuelve a `active` y los workflows se reanudan.

### Requisitos funcionales
- RF-008.1: Keygate se usa solo para licencias; no hay integración con Stripe
  en el MVP.
- RF-008.2: Los planes y entitlements se definen en Keygate y se mapean a
  features de la plataforma.
- RF-008.3: Toda acción sobre licencias queda auditada con `tenant_id`,
  `action`, `actor`, `timestamp`.

### Fuera de alcance
- Stripe y cobro automático (Fase 2).
- Licencias de prueba con expiración automática (Fase 2).

### Preguntas abiertas
- `[NEEDS CLARIFICATION]` ¿Qué entitlements concretos tiene cada plan?
  (¿Cantidad de canales? ¿Cantidad de pedidos? ¿Solo features?)
- `[NEEDS CLARIFICATION]` ¿La suspensión de Keygate debe ser automática al
  detectar impago de Stripe en Fase 2, o siempre manual?
- `[NEEDS CLARIFICATION]` ¿El `license_key` se entrega al cliente o queda
  solo como referencia interna del operador?

---

## SPEC-009: Reportes (Admin y Usuario)

**Prioridad:** P1
**Dependencias:** SPEC-002 (pedidos persistidos), SPEC-003 (estados)

### Contexto
5 reportes para el Panel Admin y 5 para el Panel Usuario, con actualización
en tiempo real cuando el dato lo permite.

### Reportes del Panel Admin

**US-009.1 — Clientes activos/suspendidos por período**
- AC-009.1: Muestra altas, bajas y churn en el período seleccionado.
- AC-009.2: Desglose por país y plan.

**US-009.2 — Volumen de pedidos por cliente y canal**
- AC-009.3: Comparativa entre tenants en el período.
- AC-009.4: Filtrable por canal.

**US-009.3 — Salud de ingesta**
- AC-009.5: Webhooks recibidos, entregados, fallidos y reintentados por
  canal y tenant.
- AC-009.6: Latencia promedio de normalización por canal.

**US-009.4 — Consumo por tenant**
- AC-009.7: Ejecuciones n8n, almacenamiento y llamadas a APIs externas por
  tenant (para capacidad/facturación).
- AC-009.8: Datos exportables a CSV.

**US-009.5 — Estado de provisioning**
- AC-009.9: Instancias creadas, fallidas y tiempo promedio de alta.
- AC-009.10: Alertas si un provisioning supera un umbral de tiempo.

### Reportes del Panel Usuario

**US-009.6 — Pedidos por estado (embudo)**
- AC-009.11: Embudo `CREATED → IN_PREPARATION → READY → IN_TRANSIT →
  DELIVERED` en el período.
- AC-009.12: Actualización en tiempo real vía WebSocket.

**US-009.7 — Pedidos por canal de origen**
- AC-009.13: Distribución por Rappi, PedidosYa, ML, etc.

**US-009.8 — Tiempos promedio por etapa**
- AC-009.14: Tiempo promedio en cada transición de estado.
- AC-009.15: Comparativa entre canales.

**US-009.9 — Tasa de cancelación / fallidos**
- AC-009.16: Porcentaje de `CANCELLED` y `FAILED` por canal y período.
- AC-009.17: Drill-down a los pedidos que componen la tasa.

**US-009.10 — Historial con trazabilidad**
- AC-009.18: Listado de pedidos con todos los cambios de estado, quién,
  cuándo y desde qué canal.
- AC-009.19: Exportable a CSV.

### Requisitos funcionales
- RF-009.1: Los reportes del Panel Usuario solo muestran datos del tenant
  autenticado.
- RF-009.2: Los reportes del Panel Admin agregan datos de todos los tenants
  con filtros por tenant.
- RF-009.3: Los agregados históricos se calculan por consulta; los datos en
  tiempo real usan WebSocket.

### Preguntas abiertas
- `[NEEDS CLARIFICATION]` ¿Los reportes se calculan en tiempo real contra
  Medusa o se pre-agregan en una tabla de métricas?
- `[NEEDS CLARIFICATION]` ¿Qué período máximo se puede consultar (30 días,
  90 días, 1 año)?
- `[NEEDS CLARIFICATION]` ¿Los exports CSV son síncronos o asíncronos con
  notificación cuando están listos?

---

## Apéndice A: Resumen de `[NEEDS CLARIFICATION]` para `/spec-clarify`

| Spec | Pregunta abierta | Impacto |
|---|---|---|
| SPEC-001 | ¿Credenciales en el alta o en paso posterior? | UX del provisioning |
| SPEC-001 | ¿Nombre de tenant único global o por país? | Slug de subdominio |
| SPEC-001 | ¿Política de contraseñas para usuarios iniciales? | Seguridad |
| SPEC-001 | ¿Rollback síncrono o asíncrono? | Diseño del endpoint |
| SPEC-002 | ¿Un endpoint Convoy por tenant o compartido? | Arquitectura de ingesta |
| SPEC-002 | ¿Reintentos y backoff por canal? | Resiliencia |
| SPEC-002 | ¿Qué hacer sin `external_order_id`? | Integridad de datos |
| SPEC-002 | ¿Validación HMAC en Convoy, n8n o ambos? | Seguridad |
| SPEC-003 | ¿Estados custom adicionales o reemplazo? | Modelo de datos |
| SPEC-003 | ¿Migración de pedidos existentes al agregar estado? | Integridad |
| SPEC-003 | ¿Labels solo español o clave inglés + label? | i18n |
| SPEC-003 | ¿Quién puede transicionar estados? | RBAC |
| SPEC-004 | ¿Novu por API o SDK? | Integración |
| SPEC-004 | ¿Credenciales en Novu o en gestor propio? | Seguridad |
| SPEC-004 | ¿Cuenta del consumidor final o link mágico? | UX |
| SPEC-004 | ¿Notificaciones pausadas si tenant suspendido? | Ciclo de vida |
| SPEC-005 | ¿Auth propia del Panel Admin o compartida? | Seguridad |
| SPEC-005 | ¿Roles de operadores? | RBAC |
| SPEC-005 | ¿Paginación/filtros desde MVP? | UX |
| SPEC-005 | ¿Motivo obligatorio en suspensión? | Auditoría |
| SPEC-006 | ¿API BFF en FastAPI o Medusa directo? | Arquitectura frontend |
| SPEC-006 | ¿Método de login? | Autenticación |
| SPEC-006 | ¿Funciona offline? | UX |
| SPEC-006 | ¿Notificaciones in-app por WebSocket o Novu? | Arquitectura |
| SPEC-007 | ¿Canales prioritarios para el primer cliente? | Roadmap |
| SPEC-007 | ¿Fixtures en repo o mock server? | Testing |
| SPEC-007 | ¿Límites de tasa conocidos? | Rate limiting |
| SPEC-007 | ¿Polling en MVP o Fase 2? | Alcance |
| SPEC-008 | ¿Entitlements concretos por plan? | Modelo comercial |
| SPEC-008 | ¿Suspensión automática en Fase 2? | Automatización |
| SPEC-008 | ¿`license_key` visible al cliente? | Seguridad |
| SPEC-009 | ¿Cálculo en tiempo real o pre-agregado? | Performance |
| SPEC-009 | ¿Período máximo de consulta? | Performance |
| SPEC-009 | ¿Exports síncronos o asíncronos? | UX |

---

## Apéndice B: Orden recomendado de ejecución SDD

1. **SPEC-001** → `/spec-specify` → `/spec-clarify` → `/spec-plan` →
   `/spec-tasks` → `/spec-implement`
2. **SPEC-002** (depende de SPEC-001)
3. **SPEC-003** (depende de SPEC-002)
4. **SPEC-005** (depende de SPEC-001 y SPEC-008)
5. **SPEC-008** (depende de SPEC-001)
6. **SPEC-004** (depende de SPEC-003)
7. **SPEC-006** (depende de SPEC-003 y SPEC-004)
8. **SPEC-007** (por canal, según prioridad del primer cliente)
9. **SPEC-009** (depende de SPEC-002 y SPEC-003)

Cada spec se puede ejecutar en una rama distinta (`spec/001-tenant-provisioning`,
`spec/002-webhook-ingestion`, etc.) para mantener el contexto aislado, como
recomienda el flujo de Spec Kit[reference:3].