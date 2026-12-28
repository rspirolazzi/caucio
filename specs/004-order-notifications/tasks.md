---
description: "Lista de tareas para implementar las notificaciones de pedidos"
---

# Tareas: Notificaciones de pedidos

**Entrada**: Documentos de diseño en `/specs/004-order-notifications/`

**Prerrequisitos**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/](contracts/) y [quickstart.md](quickstart.md)

**Pruebas**: se incluyen porque cada historia define una prueba independiente y el plan fija la
estrategia de testing. Se escriben antes de la implementación y deben fallar primero.

**Organización**: por historia de usuario, para implementar y validar cada una por separado.

## Formato: `[ID] [P?] [Story] Descripción`

- **[P]**: puede ejecutarse en paralelo; usa archivos distintos y no depende de una tarea incompleta.
- **[Story]**: `[US1]` a `[US5]`. Setup, Foundational y Polish no llevan etiqueta.

## Convenciones de rutas

- Control plane: `apps/admin-api/src/admin_api/`; sus pruebas, en `apps/admin-api/tests/`.
- Runtime por tenant: `apps/medusa-tenant/src/`. Sus servicios se prueban desde pytest con
  `apps/admin-api/tests/node_helpers.py`.
- Página del consumidor: `apps/tracking-page/`.
- "Reglas" se refiere a `specs/004-order-notifications/contracts/notification-rules.md`.

---

## Fase 1: Setup y smoke de Novu

**Propósito**: levantar Novu y confirmar los supuestos del diseño antes de escribir el resto.

- [X] T001 Agregar a `infra/compose/docker-compose.yml`, en el perfil `integrations`, `novu-mongodb` (`mongo:8.0.17`), `novu-redis`, `novu-api`, `novu-worker`, `novu-ws` y `novu-dashboard` (`ghcr.io/novuhq/novu/*:3.22.0`) con healthchecks y volúmenes, `IS_SUBSCRIBER_TOKENS_ENABLED=true` en `api` y `ws`, y `API_ROOT_URL` en `ws`. *Hecho con 3.21.0 y los tokens desactivados: 3.22.0 no está publicada.*
- [X] T002 [P] Agregar a `apps/admin-api/.env.example` y a `apps/admin-api/src/admin_api/core/config.py` las variables `NOVU_*`, `PLATFORM_SMTP_*` y `TRACKING_HOST` listadas en `specs/004-order-notifications/quickstart.md`, con placeholders y `SecretStr` para los secretos.
- [X] T003 [P] Crear los cuatro workflows de un paso en `automation/novu/workflows/` (`deliver-in-app.json`, `deliver-email.json`, `deliver-sms.json`, `deliver-chat.json`): solo muestran asunto y cuerpo recibidos, y sus preferencias no son editables por el suscriptor.
- [X] T004 Crear `automation/novu/bootstrap.py`, idempotente: crea o actualiza los workflows de `automation/novu/workflows/` y la integración `platform-email` a partir de las variables de entorno.
- [ ] T005 Ejecutar las seis pruebas de la sección 3 de `specs/004-order-notifications/quickstart.md` contra Novu Community y registrar los resultados en `docs/runbooks/notifications.md`. **Punto de control**: si falla el aislamiento por `integrationIdentifier`, `isOnline`, la consulta por `transactionId` o los tokens de suscriptor, detenerse y revisar D3, D6 o D8 en `specs/004-order-notifications/research.md`. *Ejecutado el 2026-12-23: pasan todas salvo los tokens de suscriptor. Se decidió esperar Novu 3.22.0; se cierra al repetir la prueba con esa versión.*

**Checkpoint**: Novu operativo y supuestos confirmados, o diseño corregido.

---

## Fase 2: Foundational (prerrequisitos bloqueantes)

**Propósito**: eventos transaccionales, gateway aislado por tenant y alta del tenant en notificaciones.

**⚠️ CRÍTICO**: ninguna historia puede comenzar hasta completar esta fase.

### Pruebas

- [X] T006 [P] Crear `apps/admin-api/tests/integration/test_notification_migration.py`: tablas, unicidad de `dedupe_key` y de `(event_id, recipient_type, recipient_id, channel)`, canal `in_app` sembrado y ningún evento para el historial previo.
- [X] T007 [P] Crear `apps/admin-api/tests/unit/test_notification_events.py`: tipo de evento por transición, un solo evento por hecho, ninguno en respuestas idempotentes o transiciones rechazadas, y reversión del evento si se revierte la transición.
- [X] T008 [P] Crear `apps/admin-api/tests/contract/test_notification_gateway.py` según `specs/004-order-notifications/contracts/gateway.openapi.yaml`: token inválido, tenant derivado del token, identificadores con prefijo, `integrationIdentifier` siempre explícito, `409 TENANT_SUSPENDED` y repetición del mismo intento.
- [X] T009 [P] Crear `apps/admin-api/tests/unit/test_novu_adapter.py` con respx: trigger con `Idempotency-Key` y `transactionId` iguales a `{delivery_id}:{attempt}`, consulta de resultado, `isOnline` y errores normalizados sin secretos.
- [X] T010 [P] Crear `apps/admin-api/tests/integration/test_notification_provisioning.py`: el alta registra el tenant, repetirla no duplica nada, el rollback limpia y un evento anterior a `reactivated_at` se rechaza.

### Implementación

- [X] T011 Implementar `apps/medusa-tenant/src/migrations/Migration20260101000003.ts` con las tablas de `specs/004-order-notifications/data-model.md`: `notification_event` (`dedupe_key` varchar(255) único), `notification_delivery` (`channel` en `in_app`, `email`, `sms`, `telegram`, `none`; `status` en `pending`, `sent`, `delivered`, `failed`, `expired`, `suspended`, `disabled`, `unavailable`; `attempts` de 0 a 6), `notification_consumer` (`identity_key` char(64) único), `notification_consumer_preference` (PK `consumer_id, event_type`), `notification_channel` (PK `channel`, sin columnas de secretos), `panel_user_notification_preference` (`email_enabled` falso por defecto), `tracking_link` (`order_id` único) y `"order".notification_consumer_id` nulo.
- [X] T012 Implementar `apps/medusa-tenant/src/services/notifications/events.ts` con la inserción sobre el `PoolClient` de la transacción y `ON CONFLICT (dedupe_key) DO NOTHING`; llamarla desde `insertCreationHistory` y `applyTransitionWithClient` en `apps/medusa-tenant/src/services/order-state-transitions.ts`, solo cuando se inserta una fila nueva de historial.
- [X] T013 [P] Crear `apps/admin-api/src/admin_api/domain/notifications.py` y `apps/admin-api/src/admin_api/db/migrations/versions/0005_create_notification_gateway.py` con `notification_tenants` (`token_hash` char(64) único, `suspended_at`, `reactivated_at`) y `notification_credential_audit` (`action` en `created`, `replaced`, `deleted`, `tested`); registrar los modelos en `apps/admin-api/src/admin_api/db/models.py`.
- [X] T014 [P] Crear `apps/admin-api/src/admin_api/schemas/notifications.py` con los esquemas de `specs/004-order-notifications/contracts/gateway.openapi.yaml`; los campos `writeOnly` usan `SecretStr`.
- [ ] T015 [P] Implementar `apps/admin-api/src/admin_api/integrations/novu.py` sobre `HttpAdapter`: trigger, mensajes por transacción, suscriptores, `isOnline`, tokens de suscriptor, integraciones y vinculación de Telegram. Agregar el fake en `apps/admin-api/src/admin_api/integrations/fakes.py` y construir ambos en `apps/admin-api/src/admin_api/integrations/factory.py`. *Hecho salvo los tokens de suscriptor, que esperan Novu 3.22.0.*
- [X] T016 Implementar `apps/admin-api/src/admin_api/services/notifications/gateway.py`: autenticar por hash, bloquear suspendidos y eventos anteriores a `reactivated_at`, construir todos los identificadores, elegir la integración explícita (`{tenant_id}-{channel}`, o `platform-email` para `merchant`, salvo en `channel.test`) y clasificar resultados según las Reglas.
- [X] T017 Crear `apps/admin-api/src/admin_api/api/internal/notifications.py` con `POST /deliveries`, la consulta de intentos y `GET /orders/{order_id}/presence`; registrarlo en `apps/admin-api/src/admin_api/main.py` y agregar sus campos sensibles a la redacción de `apps/admin-api/src/admin_api/core/logging.py`.
- [X] T018 Implementar `apps/admin-api/src/admin_api/services/notifications/lifecycle.py` con registro, baja, suspensión y reactivación de un tenant; la baja elimina sus integraciones de Novu. Dejar documentadas las dos últimas como punto de entrada de SPEC-008.
- [X] T019 Extender `apps/admin-api/src/admin_api/services/provisioning/steps.py`, `orchestrator.py` y `rollback.py` de la misma carpeta: `prepare_secrets` genera `notifications_gateway_token` y `tracking_link_secret`, el contenedor los recibe con la URL interna del gateway, y `notifications_setup` corre después de `initial_users`.
- [X] T020 [P] Implementar `apps/medusa-tenant/src/services/notifications/gateway-client.ts` con timeout, encabezado `X-Notifications-Token` y errores tipados: inaccesible, suspendido, rechazo permanente y rechazo temporal.
- [X] T021 Agregar en `apps/admin-api/src/admin_api/workers/notification_tasks.py` la tarea que habilita notificaciones en tenants existentes: genera secretos, registra el tenant y recrea su contenedor, uno por vez y de forma idempotente. Registrarla en `apps/admin-api/src/admin_api/workers/celery_app.py`.

**Checkpoint**: cada transición deja un evento y el gateway envía de forma aislada.

---

## Fase 3: Historia de Usuario 1 — Aviso al consumidor final (Prioridad: P1) 🎯 MVP

**Objetivo**: el consumidor recibe un único aviso por cada cambio, en la bandeja si está conectado o
por email si no lo está, con un enlace a su pedido.

**Prueba independiente**: con el fake de Novu, cambiar el estado de un pedido con contacto y verificar
un único envío con el label correcto; repetir con la página conectada, sin contacto y con un evento
duplicado.

### Pruebas de US1

- [X] T022 [P] [US1] Crear `apps/admin-api/tests/unit/test_notification_channel_resolution.py` con la tabla de casos sin preferencia de las Reglas: conectado, no conectado, conexión desconocida, sin email, `order.created` desactivado y nunca SMS ni Telegram.
- [X] T023 [P] [US1] Crear `apps/admin-api/tests/unit/test_notification_content.py`: label canónico y custom según `catalog_version`, comerciante, referencia, enlace y escape de HTML.
- [X] T024 [P] [US1] Crear `apps/admin-api/tests/unit/test_tracking_links.py`: token estable, alterado, vencido, revocado y vencimiento a 30 días del cierre.
- [X] T025 [P] [US1] Crear `apps/admin-api/tests/integration/test_notification_dispatch.py`: un envío por evento, dos dispatchers concurrentes sin duplicar, pedido sin contacto en `unavailable`, tenant suspendido en `suspended` y transición intacta si el gateway falla.
- [ ] T026 [P] [US1] Crear `apps/admin-api/tests/contract/test_public_tracking.py` según `specs/004-order-notifications/contracts/public-tracking.openapi.yaml` para `GET /tracking` y `POST /tracking/inbox-session`: mismo `410` en todo enlace inválido, sin datos de contacto y sin acceso a otro pedido. *Hecho para `GET /tracking`; `inbox-session` espera Novu 3.22.0.*

### Implementación de US1

- [X] T027 [P] [US1] Ampliar `apps/medusa-tenant/src/services/notifications/recipients.ts` (la validación y el enmascarado ya existen por US2): `identity_key` según D10, validación de email y teléfono E.164, enmascarado y alta del consumidor. Asociarlo al pedido en `apps/medusa-tenant/src/services/order-ingestion.ts` y, para pedidos previos, en el primer uso.
- [X] T028 [P] [US1] Implementar `apps/medusa-tenant/src/services/notifications/tracking-links.ts` según D9, con comparación en tiempo constante; fijar `expires_at` al llegar a un estado `is_terminal`.
- [X] T029 [P] [US1] Implementar `apps/medusa-tenant/src/services/notifications/content.ts` y agregar los textos de los eventos `order.*` a `apps/medusa-tenant/src/i18n/es-AR.json`.
- [X] T030 [US1] Implementar `apps/medusa-tenant/src/services/notifications/channel-resolution.ts` con los pasos 3 y 4 de las Reglas, dejando la preferencia como entrada opcional.
- [X] T031 [US1] Implementar `apps/medusa-tenant/src/services/notifications/dispatcher.ts`: tomar eventos y envíos con `FOR UPDATE SKIP LOCKED` y arriendo, crear los envíos, enviar un intento y registrar `sent`, `suspended` o `failed`.
- [X] T032 [US1] Crear `apps/medusa-tenant/src/jobs/notification-dispatch.ts` (cada minuto) y despertar al dispatcher tras el commit en `apps/medusa-tenant/src/services/order-ingestion.ts` y en `transitionOrder` de `apps/medusa-tenant/src/services/order-state-transitions.ts`, sin esperar su resultado.
- [ ] T033 [US1] Agregar `POST /inbox-sessions` a `apps/admin-api/src/admin_api/api/internal/notifications.py`, con token de corta vida limitado al suscriptor indicado y al context del tenant.
- [ ] T034 [US1] Crear `apps/medusa-tenant/src/api/public/tracking/route.ts` y `apps/medusa-tenant/src/api/public/tracking/inbox-session/route.ts`, autenticadas con `X-Tracking-Token`. *Hecha `tracking`; `inbox-session` espera Novu 3.22.0.*
- [ ] T035 [US1] Crear `apps/tracking-page/` (`package.json`, `vite.config.ts`, `src/`, `Dockerfile` con nginx): leer slug y token del fragmento, mostrar estado, recorrido y bandeja con `@novu/js`, y un mensaje único para enlaces no disponibles. Textos en `apps/tracking-page/src/i18n/es-AR.json` y pruebas con Vitest en `apps/tracking-page/tests/`. *Hecho salvo la bandeja, que espera Novu 3.22.0; mientras tanto, la página se actualiza cada 30 segundos.*
- [ ] T036 [US1] Publicar la página, la API pública y las rutas de bandeja de Novu: agregar `tracking-page` a `infra/compose/docker-compose.yml` y extender `apps/admin-api/src/admin_api/integrations/traefik.py` con la ruta `/api/{slug}/tracking` por tenant, límite de solicitudes y retiro al suspender. Cubrirlo en `apps/admin-api/tests/unit/test_ingress_routes.py`. *Hecho salvo las rutas de bandeja de Novu, que esperan la 3.22.0.*

**Checkpoint**: US1 funciona con la bandeja; el email real requiere las credenciales de US2. *Sin la
3.22.0 funciona por email.*

---

## Fase 4: Historia de Usuario 2 — Credenciales propias del comerciante (Prioridad: P1)

**Objetivo**: un `admin` configura, prueba, rota y elimina las credenciales de sus canales sin que el
valor vuelva a mostrarse.

**Prueba independiente**: configurar un canal en dos tenants, enviar una prueba desde cada uno y
verificar que usan integraciones distintas y que ningún valor aparece en respuestas, logs ni base.

### Pruebas de US2

- [X] T037 [P] [US2] Crear `apps/admin-api/tests/contract/test_notification_credentials.py`: alta, reemplazo y baja en el gateway, auditoría sin valores, y ausencia del secreto en respuestas, logs y errores de Novu.
- [X] T038 [P] [US2] Crear `apps/admin-api/tests/contract/test_medusa_notification_channels.py` según `specs/004-order-notifications/contracts/medusa-notifications.openapi.yaml`: solo `admin`, `403` para `write` y `read`, `in_app` sin credenciales, prueba de envío y aislamiento entre dos tenants.

### Implementación de US2

- [X] T039 [US2] Implementar `apps/admin-api/src/admin_api/services/notifications/credentials.py`: crear o actualizar la integración `{tenant_id}-{channel}` y, si Novu la marca como primaria, dejarlo registrado (ver D3: las condiciones no aíslan), eliminarla y auditar cada operación.
- [X] T040 [US2] Agregar `PUT` y `DELETE /channels/{channel}/credentials` a `apps/admin-api/src/admin_api/api/internal/notifications.py`.
- [X] T041 [P] [US2] Crear `apps/medusa-tenant/src/lib/panel-actor.ts`, que resuelve `X-Actor-Id` contra `panel_user` y exige el rol permitido por cada operación.
- [X] T042 [US2] Crear `apps/medusa-tenant/src/services/notifications/channels.ts` y las rutas `apps/medusa-tenant/src/api/internal/notifications/channels/route.ts`, `[channel]/route.ts` y `[channel]/credentials/route.ts`: pasan el secreto al gateway y guardan solo `config_public`, actor y fecha.
- [X] T043 [US2] Crear `apps/medusa-tenant/src/api/internal/notifications/channels/[channel]/test-message/route.ts`: evento `channel.test`, un solo intento inmediato y destino guardado solo enmascarado.

**Checkpoint**: US1 y US2 entregan avisos reales por email con la identidad del comerciante.

---

## Fase 5: Historia de Usuario 3 — Avisos operativos al comerciante (Prioridad: P2)

**Objetivo**: los usuarios `admin` y `write` se enteran de pedidos nuevos, cancelaciones y fallos de
ingesta en la aplicación y, si lo eligen, por email.

**Prueba independiente**: provocar los tres eventos en un tenant sin credenciales propias y verificar
los avisos por rol y preferencia.

### Pruebas de US3

- [X] T044 [P] [US3] Crear `apps/admin-api/tests/integration/test_merchant_notifications.py`: destinatarios por rol, email solo para quien lo activó, uso de `platform-email`, usuario revocado antes del envío y ausencia de datos del comprador en fallos de ingesta.
- [X] T045 [P] [US3] Crear `apps/admin-api/tests/unit/test_ingestion_failure_notifications.py`: solo entregas agotadas, agrupación por canal, motivo y hora, y sin repetición entre ejecuciones.

### Implementación de US3

- [X] T046 [US3] Extender `apps/medusa-tenant/src/services/notifications/recipients.ts` y `dispatcher.ts` de la misma carpeta con los destinatarios `merchant`, verificando el rol antes de cada intento.
- [X] T047 [P] [US3] Agregar los textos del comerciante a `apps/medusa-tenant/src/services/notifications/content.ts` y `apps/medusa-tenant/src/i18n/es-AR.json`.
- [ ] T048 [P] [US3] Crear `apps/medusa-tenant/src/api/internal/notifications/me/preferences/route.ts` y `apps/medusa-tenant/src/api/internal/notifications/me/inbox-session/route.ts`. *Parcial (2026-12-24): la ruta de preferencias está hecha; `inbox-session` espera Novu 3.22.0.*
- [X] T049 [P] [US3] Crear `apps/medusa-tenant/src/api/internal/notifications/ingestion-failures/route.ts`, solo con token interno, con `dedupe_key` `ingestion:{channel}:{reason}:{hour}`.
- [X] T050 [US3] Implementar `apps/admin-api/src/admin_api/services/notifications/ingestion_failures.py` y su tarea por minuto en `apps/admin-api/src/admin_api/workers/notification_tasks.py`: leer entregas agotadas de Convoy por tenant activo y publicarlas en su Medusa.

**Checkpoint**: US3 funciona sin credenciales del comerciante. Su pantalla llega con SPEC-006.

---

## Fase 6: Historia de Usuario 4 — Preferencias del consumidor final (Prioridad: P2)

**Objetivo**: desde su enlace, el consumidor elige eventos y canales, y vincula Telegram.

**Prueba independiente**: elegir un canal para un evento y desactivar otro; provocar ambos y verificar
que solo llega el primero, por el canal elegido.

### Pruebas de US4

- [X] T051 [P] [US4] Ampliar `apps/admin-api/tests/unit/test_notification_channel_resolution.py` con los casos con preferencia: lista vacía, varios canales, canal que dejó de estar disponible y vuelta al valor por defecto.
- [X] T052 [P] [US4] Crear `apps/admin-api/tests/contract/test_tracking_preferences.py`: guardar, `422` por canal no disponible, independencia entre tenants, vinculación de Telegram, y obtención y revocación del enlace por `admin` y `write` pero no por `read`.

### Implementación de US4

- [X] T053 [US4] Implementar `apps/medusa-tenant/src/services/notifications/preferences.ts` y conectar los pasos 1 y 2 de las Reglas en `apps/medusa-tenant/src/services/notifications/channel-resolution.ts`.
- [X] T054 [US4] Agregar `POST /telegram-links` y `GET /telegram-links/{consumer_id}` a `apps/admin-api/src/admin_api/api/internal/notifications.py`; actualizar `telegram_linked_at` desde `apps/medusa-tenant/src/services/notifications/telegram.ts`.
- [X] T055 [US4] Crear `apps/medusa-tenant/src/api/public/tracking/preferences/route.ts` y `apps/medusa-tenant/src/api/public/tracking/telegram-link/route.ts`.
- [X] T056 [P] [US4] Crear `apps/medusa-tenant/src/api/internal/notifications/orders/[order_id]/tracking-link/route.ts` con `POST` y `DELETE`.
- [X] T057 [US4] Agregar a `apps/tracking-page/src/` la sección de preferencias y la vinculación de Telegram, con pruebas en `apps/tracking-page/tests/`. La página no ofrece `in_app` hasta tener la bandeja (Novu 3.22.0).

**Checkpoint**: el consumidor controla qué recibe y por dónde.

---

## Fase 7: Historia de Usuario 5 — Fallos aislados y trazables (Prioridad: P2)

**Objetivo**: un proveedor caído no afecta pedidos ni otros canales, y el `admin` ve qué no llegó.

**Prueba independiente**: dejar un canal sin respuesta con dos canales elegidos y verificar que el otro
llega, que el fallido se reintenta y que su resultado queda registrado.

### Pruebas de US5

- [X] T058 [P] [US5] Crear `apps/admin-api/tests/integration/test_notification_retries.py` con reloj controlado: esperas de 1, 5, 15, 60 y 240 minutos, 6 intentos como máximo, 2 reintentos ante un fallo desconocido, fallo permanente, gateway inaccesible sin consumir intento, `TTL_EXCEEDED`, `SUPERSEDED` y `RESULT_UNKNOWN`.
- [X] T059 [P] [US5] Crear `apps/admin-api/tests/contract/test_notification_deliveries.py`: filtros, paginación, destino enmascarado y acceso solo de `admin`.

### Implementación de US5

- [X] T060 [US5] Agregar a `apps/medusa-tenant/src/services/notifications/dispatcher.ts` los reintentos y el vencimiento de las Reglas, comprobado antes de cada intento.
- [X] T061 [US5] Agregar a `apps/medusa-tenant/src/services/notifications/dispatcher.ts` la consulta del resultado de los envíos `sent`: a los pocos segundos, luego cada minuto y cierre a las 24 horas.
- [X] T062 [US5] Crear `apps/medusa-tenant/src/api/internal/notifications/deliveries/route.ts` con cursor, siguiendo el patrón de `listStatusHistory`.

**Checkpoint**: las cinco historias funcionan de forma independiente.

---

## Fase 8: Polish y preocupaciones transversales

- [X] T063 [P] Crear `apps/medusa-tenant/src/jobs/notification-retention.ts` con la retención de 90 días y la limpieza de contactos de `specs/004-order-notifications/data-model.md`, y su prueba en `apps/admin-api/tests/integration/test_notification_retention.py`.
- [X] T064 [P] Agregar a `apps/admin-api/src/admin_api/core/metrics.py` y a los logs de `apps/medusa-tenant/src/services/notifications/dispatcher.ts` las métricas y campos de las Reglas; ampliar `apps/admin-api/tests/unit/test_log_redaction.py` con credenciales, contactos y tokens de enlace.
- [X] T065 [P] Completar `docs/runbooks/notifications.md`: puesta en marcha, respaldo conjunto de MongoDB y `STORE_ENCRYPTION_KEY`, rotación, proveedor caído y suspensión.
- [X] T066 [P] Actualizar `docs/TECHNICAL_DOCUMENT.md` (Novu usa MongoDB, contenedores y memoria), `README.md`, `apps/admin-api/README.md` y `apps/medusa-tenant/README.md`.
- [X] T067 [P] Actualizar `specs/001-tenant-provisioning/contracts/` y `specs/001-tenant-provisioning/data-model.md` con el paso `notifications_setup` y los dos secretos nuevos.
- [X] T068 Ejecutar la sección 1 de `specs/004-order-notifications/quickstart.md` completa y construir las imágenes de `infra/compose/docker-compose.yml`; las suites de SPEC-001 a 003 no deben cambiar de resultado.
- [X] T069 Auditar secretos y aislamiento en `apps/admin-api/src/admin_api/services/notifications/` y `apps/medusa-tenant/src/api/public/`: el contenedor del tenant no recibe `NOVU_SECRET_KEY` y ninguna ruta interna queda publicada.
- [ ] T070 Ejecutar los 15 escenarios y la medición de rendimiento de `specs/004-order-notifications/quickstart.md` con el stack real, y registrar la evidencia en `docs/runbooks/notifications.md`. *Parcial (2026-12-24): pasan 13 de los 15 escenarios y el rendimiento, con la evidencia en la sección 14 del runbook. Faltan el 4 (bandeja, espera Novu 3.22.0) y el 7 (Telegram con un bot real). Keygate y n8n se simularon.*
- [X] T071 (reabierta el 2026-12-24 por la enmienda 2.0.0) Retirar el Sync Impact Report de `.specify/memory/constitution.md`, como pide su procedimiento de enmienda, antes del commit final.

---

## Dependencias y orden de ejecución

```text
Setup (T001–T005) → Foundational (T006–T021) → US1 ─┬─> US3
                                                   ├─> US4
                                                   └─> US5
                                  Foundational ────> US2
US1 a US5 → Polish
```

- **T005 es un punto de control**: solo queda pendiente la prueba de tokens de suscriptor.
- **Esperan Novu 3.22.0**: T033, la ruta `inbox-session` de T034 y T048, la bandeja de T035 y el
  método de tokens de T015. El resto de esas tareas y todas las demás pueden avanzar.
- **Mientras tanto**: sin bandeja, el aviso al consumidor sale por email, así que conviene hacer US2
  antes que US1. Los avisos al comerciante (US3) ya se envían, pero verlos en la
  aplicación también espera la bandeja y SPEC-006.
- **Cuando se publique**: `NOVU_VERSION=3.22.0` y `NOVU_SUBSCRIBER_TOKENS_ENABLED=true`, repetir la
  prueba previa de `docs/runbooks/notifications.md` y cerrar T005.
- **US1**: solo requiere Foundational; con el fake de Novu se prueba completa.
- **US2**: solo requiere Foundational. Es necesaria para que US1 envíe emails reales.
- **US3, US4 y US5**: usan el dispatcher de US1. Los canales SMS y Telegram de US4 requieren US2.
- **T068 a T071**: al final, en ese orden.

### Dentro de cada historia

Pruebas primero, luego servicios, rutas e integración. US3, US4 y US5 modifican `dispatcher.ts`,
`recipients.ts` o `internal/notifications.py`; si las hacen personas distintas, coordinar esos archivos.

### Ejemplos de trabajo en paralelo

- **Foundational**: T006 a T010 juntas; luego T013, T014, T015 y T020.
- **US1**: T022 a T026 juntas; luego T027, T028 y T029.
- **US2**: T037 y T038 juntas; T041 junto con T039.
- **US3**: T044 y T045 juntas; luego T047, T048 y T049.
- **US4**: T051 y T052 juntas; T056 junto con T053.
- **US5**: T058 y T059 juntas.
- **Polish**: T063 a T067.

---

## Estrategia de implementación

### MVP: US1 y US2

1. Completar Setup y resolver el punto de control T005.
2. Completar Foundational.
3. Completar US2 y validar el email con la identidad del comerciante.
4. Completar US1 y validarla por email; la bandeja se agrega con Novu 3.22.0.
5. **Detenerse y validar** los escenarios 1 a 6 del quickstart.

Ambas son P1. Sin la bandeja, US1 necesita las credenciales de US2 para enviar avisos reales.

### Entrega incremental

Después del MVP, el orden recomendado es US5, US4 y US3: sin US5 un fallo temporal pierde el aviso.

---

## Notas

- No se cierra una tarea sin ejecutar su prueba o validación.
- Las pruebas con testcontainers se omiten si pytest no accede a Docker. T006, T025 y T058 dependen de
  PostgreSQL real: levantar `infra/compose/docker-compose.test.yml` y definir `TEST_POSTGRES_URL` (ver
  `apps/admin-api/README.md`).
- SPEC-006 aporta las pantallas del comerciante y SPEC-008 el botón de suspensión.
