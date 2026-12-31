---
description: "Lista de tareas para implementar las integraciones por canal"
---

# Tareas: Integraciones por canal

**Entrada**: Documentos de diseño en `/specs/008-channel-integrations/`

**Prerrequisitos**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/](contracts/) y [quickstart.md](quickstart.md)

**Pruebas**: se incluyen porque cada historia define una prueba independiente y el plan fija la estrategia de testing. Se
escriben antes de la implementación y deben fallar primero.

**Organización**: por historia de usuario, para implementar y validar cada una por separado.

## Formato: `[ID] [P?] [Story] Descripción`

- **[P]**: puede ejecutarse en paralelo; usa archivos distintos y no depende de una tarea incompleta.
- **[Story]**: `[US1]` a `[US6]`. Setup, Foundational y Polish no llevan etiqueta.

## Convenciones de rutas

- Plataforma y `channel-gateway`: `apps/admin-api/src/admin_api/`; sus pruebas, en `apps/admin-api/tests/`.
- Runtime por comercio: `apps/medusa-tenant/src/`, probado desde pytest con `apps/admin-api/tests/node_helpers.py`.
- Traductores: `automation/n8n/channels/`, probados con `node --test`.
- Contratos, todos en `specs/008-channel-integrations/contracts/`: "Avisos" es `channel-events.md`, "Acciones" es
  `channel-actions.md`, "Gateway" es `channel-gateway.openapi.yaml`, "Paneles" es `panels.md` y "Simulador" es `simulator.md`.
  "Modelo" es `specs/008-channel-integrations/data-model.md`. D1 a D14 están en
  `specs/008-channel-integrations/research.md`.

---

## Fase 1: Setup y comprobaciones

**Propósito**: confirmar lo que el diseño supone y preparar la configuración y el proyecto nuevo.

- [X] T001 Probar con servicios descartables, separados de la demo, y registrar los resultados en `docs/runbooks/channel-integrations.md`: (a) Convoy v26.11.1 valida `X-DH-Signature`, combina `order_id`, `status` y `sys.updated_at` como identificador, descarta el repetido y acepta el mismo pedido con otra fecha; (b) entrega a n8n el cuerpo con sus acentos, decimales y números grandes intactos; (c) n8n ejecuta un traductor insertado en la plantilla con el mismo resultado que Node. **Punto de control**: si falla (a) o (b), PedidosYa también entra por `channel-gateway` y se corrige D1; si falla (c), D4. *Los tres pasan. Se encontró una falla que ya existía: las plantillas rechazan pedidos con importes como `184.10`. Ya está corregida en las seis.*
- [X] T002 [P] Agregar a `apps/admin-api/src/admin_api/core/config.py` y a `apps/admin-api/.env.example` `CHANNEL_SANDBOX_RAPPI_URL`, `CHANNEL_SANDBOX_PEDIDOSYA_URL`, la dirección interna de `channel-gateway` y el plazo para responder por canal (Rappi 4 minutos; PedidosYa sin plazo). Con `APP_ENV=production` y alguna `CHANNEL_SANDBOX_*` definida, no arranca. Probarlo en `apps/admin-api/tests/unit/test_security_config.py`. Avisar al operador qué agregar en su `.env`, sin editarlo.
- [X] T003 [P] Crear `apps/channel-simulator/` con FastAPI: `apps/channel-simulator/pyproject.toml` con versiones fijas, `apps/channel-simulator/src/channel_simulator/main.py`, `apps/channel-simulator/Dockerfile`, `apps/channel-simulator/.dockerignore` y `apps/channel-simulator/tests/`. No importa nada de `admin_api`.

**Checkpoint**: supuestos confirmados, o diseño corregido.

---

## Fase 2: Foundational (prerrequisitos bloqueantes)

**Propósito**: datos, clientes de los canales, servicio de entrada y simulador mínimo que usan todas las historias.

**⚠️ CRÍTICO**: ninguna historia puede comenzar hasta completar esta fase.

### Pruebas

- [X] T004 [P] Crear `apps/admin-api/tests/integration/test_channel_connection_migration.py` con PostgreSQL real: `channel_connections` según Modelo, únicos (`tenant_id`, `channel`) y (`channel`, `environment`, `store_id`), `chain_id` obligatorio solo en PedidosYa, `channel_changes.action` con `connect` y `disconnect`, y `down` y `up` sin errores.
- [X] T005 [P] Crear `apps/admin-api/tests/integration/test_channel_action_migration.py` con PostgreSQL real: tablas y columnas del comercio según Modelo, los dos índices únicos parciales de `channel_action`, la clave primaria de `channel_early_event`, los pedidos existentes con `channel_contract` nulo, y `down` y `up` sin errores.
- [X] T006 [P] Crear `apps/admin-api/tests/unit/test_channel_clients.py` con respuestas simuladas por httpx: obtención y renovación del token de cada canal, encabezado propio de cada uno, espera de 4 segundos, traducción de cada fila de "Resultado de cada intento" de Acciones, y ningún mensaje ni registro con claves, tokens o cuerpo.
- [X] T007 [P] Crear `apps/admin-api/tests/unit/test_channel_limits.py`: 45 segundos entre consultas de pedidos de Rappi, 60 solicitudes por minuto en PedidosYa, la recuperación usa como máximo la mitad, y las respuestas a pedidos nuevos no esperan por ella.

### Implementación

- [X] T008 Crear `apps/admin-api/src/admin_api/domain/connections.py` y `apps/admin-api/src/admin_api/db/migrations/versions/0008_channel_connections.py` según Modelo: `environment` varchar(16) `sandbox` o `production`; `country` char(2); `store_id` y `chain_id` varchar(64); `credentials_ref` y `webhook_secrets_ref` varchar(255); `status` varchar(24) `connecting`, `connected` o `credentials_rejected`; `error_code` varchar(64). Agregar `connect` y `disconnect` a `apps/admin-api/src/admin_api/domain/channel_changes.py`.
- [X] T009 [P] Crear `apps/medusa-tenant/src/migrations/Migration20260101000007.ts` según Modelo: en `order`, `channel_contract` (varchar(32) nulo), `respond_by` (timestamptz nulo) y `fulfilment` (jsonb nulo); `channel_action` (`kind` y `status` varchar(16); `idempotency_key` varchar(128) única por pedido; `reason` y `error_code` varchar(64); `notified` boolean; `attempts` desde 0) con sus dos índices únicos parciales; y `channel_early_event` con clave (`channel`, `external_order_id`, `event_id`).
- [X] T010 [P] Definir los formatos en `apps/admin-api/src/admin_api/services/ingestion/channel_profiles.py`: `get_channel_profile` recibe el formato, con `test-v1` para todos los canales, `rappi-v1` (firma interna, `event_id`) y `pedidosya-v1` (`X-DH-Signature`, los tres datos de D3). Actualizar a quienes lo llaman, para que ninguna reconciliación devuelva un canal conectado al formato de prueba.
- [X] T011 Crear `apps/admin-api/src/admin_api/integrations/channels/base.py`, `rappi.py` y `pedidosya.py` en esa carpeta: direcciones fijas por país y ambiente, token en memoria, aceptar, rechazar, cancelar, listo, despachado, consultar un pedido, listar pedidos y comprobar el local, según Acciones. Incluir los límites en Redis en `apps/admin-api/src/admin_api/integrations/channels/limits.py`.
- [X] T012 Implementar `apps/admin-api/src/admin_api/services/connections/credentials.py`: leer la conexión y sus claves del gestor, y marcar `credentials_rejected` cuando el canal las rechaza también con un token nuevo.
- [X] T013 Crear `apps/admin-api/src/admin_api/gateway_main.py` con salud, métricas y registros como los de `admin-api`, y el servicio `channel-gateway` en `infra/compose/docker-compose.yml`, con el volumen de secretos y sin puertos publicados. Rechazar al arrancar `SECRET_STORE=docker`.
- [X] T014 [P] Implementar en `apps/channel-simulator/src/channel_simulator/rappi.py` y `pedidosya.py` de la misma carpeta el ciclo mínimo de Simulador: token, local, crear un pedido, avisar con firma real, consultar, listar, aceptar, rechazar, cancelar, listo y despachado, con las reglas de cada canal y el vencimiento de Rappi. Control por `/control/`. Pruebas en `apps/channel-simulator/tests/test_channels.py`, con los ejemplos de firma de la documentación.
- [X] T015 Agregar el perfil `simulator` a `infra/compose/docker-compose.yml` y crear `apps/admin-api/src/admin_api/scripts/connect_test_channel.py`, que guarda la conexión de un comercio con el simulador y registra ahí sus avisos, hasta que exista la pantalla de US4. T022 y T024 le suman el workflow y la ruta. Se niega con `APP_ENV=production`.

**Checkpoint**: el simulador emite avisos firmados y la plataforma sabe hablar con él.

---

## Fase 3: Historia de Usuario 1 — Recibir los pedidos reales de mi canal (Prioridad: P1) 🎯 MVP

**Objetivo**: los pedidos de Rappi y PedidosYa llegan completos a la lista.

**Prueba independiente**: enviar desde el simulador un pedido de cada canal, con opciones y comentarios, y ver lo mismo en la
lista y el detalle.

### Pruebas de US1

- [X] T016 [P] [US1] Crear los ejemplos en `automation/n8n/channels/rappi/fixtures/` y `automation/n8n/channels/pedidosya/fixtures/`: los publicados por cada canal y uno por cada fila de Avisos, con su resultado esperado y datos de personas inventados. Probarlos en `automation/n8n/channels/channels.test.js`: estados, sucesos sin efecto, sucesos desconocidos, datos ocultos como ausentes, precios con decimales y local ajeno (SC-007).
- [X] T017 [P] [US1] Crear `apps/admin-api/tests/contract/test_channel_gateway_webhooks.py` según Avisos: las siete reglas en orden y su respuesta, firma con el cuerpo original, `t` fuera de 5 minutos, local ajeno, tamaño máximo, Convoy caído, y `ping` con el comercio activo, suspendido, con el canal deshabilitado y con Convoy caído. Ningún registro con el cuerpo.
- [X] T018 [P] [US1] Crear `apps/admin-api/tests/integration/test_channel_orders.py` con PostgreSQL real: `channel_contract`, `respond_by` y `fulfilment` guardados, suceso anterior a su pedido aplicado al crearlo y sin aviso de pedido nuevo si ya estaba cancelado, suceso sin efecto que conserva `channel_status`, pedido modificado, comprador oculto que no crea consumidor ni avisos, y pedidos de prueba que no cambian.
- [X] T019 [P] [US1] Crear `apps/admin-api/tests/unit/test_channel_workflows.py`: la plantilla de cada formato con el traductor insertado es válida, conserva la validación de comercio y de firma de Convoy, y no contiene claves. En todas las plantillas, incluidas las de prueba, la firma se acepta con `184.10`, `2.0`, acentos escapados y un cuerpo con saltos de línea, y se rechaza si cambia un dato.
- [X] T020 [P] [US1] Ampliar `apps/user-panel/e2e/orders.spec.ts` y `apps/user-panel/tests/orders.test.tsx`: código de retiro, quién reparte, hora programada, importe a cobrar, comentarios y opciones, y su ausencia sin dejar huecos.

### Implementación de US1

- [X] T021 [US1] Escribir los traductores `automation/n8n/channels/rappi/normalize.js` y `automation/n8n/channels/pedidosya/normalize.js` según "Datos del pedido" y las tablas de estados de Avisos.
- [X] T022 [US1] Crear `automation/n8n/templates/rappi-v1.json` y `automation/n8n/templates/pedidosya-v1.json`, e insertar el traductor al crear el workflow en `apps/admin-api/src/admin_api/integrations/n8n.py`. La versión de la plantilla incluye al traductor. Conservar la verificación de la firma de Convoy sobre el texto original, como en las plantillas de prueba. Llevar `automation/n8n/channels/` a la imagen o al volumen que hoy usan las plantillas, y actualizar `automation/n8n/templates/README.md`.
- [X] T023 [US1] Implementar `apps/admin-api/src/admin_api/api/gateway/webhooks.py` según Avisos: firma, local, `ping` y entrega a Convoy con el identificador de D3.
- [X] T024 [US1] Publicar `/webhooks/{comercio}/rappi/{suceso}` hacia `channel-gateway` en `apps/admin-api/src/admin_api/integrations/traefik.py`, solo para un Rappi conectado, y conservarla con el comercio suspendido en `apps/admin-api/src/admin_api/services/ingestion/reconciliation.py`. `/internal` no queda publicado. Ampliar `apps/admin-api/tests/integration/test_ingress_routing.py`.
- [X] T025 [US1] Aplicar en `apps/medusa-tenant/src/services/order-ingestion.ts` los campos nuevos de "Entrada en Medusa" de Avisos: suceso parcial, sin efecto, vencimiento, entrega y modificación. Actualizar `apps/medusa-tenant/src/api/internal/orders/route.ts` y `specs/002-webhook-ingestion/contracts/medusa-order-ingestion.openapi.yaml`.
- [X] T026 [US1] Borrar a los 7 días los sucesos sin pedido, con su alerta, en `apps/medusa-tenant/src/jobs/notification-retention.ts`.
- [X] T027 [US1] Agregar `scheduled_for`, `respond_by` y `fulfilment` a `apps/medusa-tenant/src/services/panel/orders.ts` y a `specs/007-user-panel/contracts/user-panel.openapi.yaml`, y regenerar los tipos de `apps/user-panel`.
- [X] T028 [US1] Mostrar los datos de entrega en `apps/user-panel/src/components/orders/order-detail.tsx` y `apps/user-panel/src/components/orders/order-row.tsx`, según el punto 9 de las pantallas de Paneles.

**Checkpoint**: un pedido de cada canal del simulador se ve completo en menos de 10 segundos.

---

## Fase 4: Historia de Usuario 2 — Aceptar o rechazar un pedido (Prioridad: P1)

**Objetivo**: responder desde el Panel Usuario, y que el canal lo reciba una sola vez.

**Prueba independiente**: aceptar un pedido y rechazar otro en cada canal, y comprobar en el simulador una sola respuesta.

### Pruebas de US2

- [X] T029 [P] [US2] Crear `apps/admin-api/tests/contract/test_channel_gateway_actions.py` según Gateway y Acciones: `accept` y `reject` de cada canal y reparto, el comercio sale del token, consulta previa si `attempt` es mayor que 1, `400` de un pedido ya procesado, claves rechazadas, límite con `Retry-After`, sin conexión y suspendido.
- [X] T030 [P] [US2] Crear `apps/admin-api/tests/integration/test_channel_actions.py` con PostgreSQL real: confirmación y cambio de estado en una transacción con su autor, estado propio que reemplaza a En preparación, dos personas a la vez, clave repetida, vencimiento, respuesta perdida, reintentos de Modelo, caída del proceso con la acción tomada, aviso del canal que llega antes que la respuesta, `refused` que aplica lo que informa el canal y `not_connected`.
- [X] T031 [P] [US2] Crear `apps/admin-api/tests/contract/test_user_panel_channel_actions.py`: todos los errores de Paneles, tiempos y motivos por canal, productos obligatorios según el motivo, rol de lectura, `next_states` sin lo que decide el canal y `409 CHANNEL_ACTION_REQUIRED` en `/transitions`. Un pedido de prueba funciona como antes.
- [X] T032 [P] [US2] Crear `apps/user-panel/e2e/channel-actions.spec.ts`: aceptar desde la lista en 3 toques o menos, cambiar el tiempo, rechazar con motivo y productos, "Avisando a…", falla y reintento, respuesta de otra persona, cuenta regresiva, vencido, rol de lectura y revisión con axe.

### Implementación de US2

- [X] T033 [P] [US2] Crear `apps/medusa-tenant/src/services/channel-actions/rules.ts` con lo que admite cada canal y reparto, y los motivos de Acciones.
- [X] T034 [US2] Implementar `apps/admin-api/src/admin_api/services/connections/actions.py` y `apps/admin-api/src/admin_api/api/gateway/actions.py` según Gateway, con la autenticación por token que ya existe en `apps/admin-api/src/admin_api/services/notifications/gateway.py`.
- [X] T035 [US2] Crear `apps/medusa-tenant/src/services/channel-actions/store.ts`, `gateway-client.ts` y `dispatcher.ts` en la misma carpeta: guardar, tomar con reserva, enviar, confirmar junto con la transición y reintentar, según Modelo y el orden de envío de Acciones. Repasar lo pendiente en `apps/medusa-tenant/src/jobs/channel-action-dispatch.ts`. Pasar la dirección del servicio al contenedor desde el aprovisionamiento.
- [X] T036 [US2] Exigir la acción del canal en `apps/medusa-tenant/src/services/order-state-transitions.ts` y `apps/medusa-tenant/src/services/panel/orders.ts` para salir de Creado y para cancelar, y exponer `channel_options`, `channel_action` y `channel_history` (FR-030).
- [X] T037 [US2] Crear las rutas de `apps/medusa-tenant/src/api/panel/orders/[order_id]/channel-actions/` y agregarlas a `specs/007-user-panel/contracts/user-panel.openapi.yaml`, con sus tipos y los textos de error en `apps/user-panel/src/i18n/es-AR.json`.
- [X] T038 [US2] Crear `apps/user-panel/src/components/orders/accept-order.tsx`, `reject-order.tsx` y `response-timer.tsx` en la misma carpeta, y usarlos en la fila y en `order-actions.tsx`, según los puntos 1 a 7 de las pantallas de Paneles. Consultar cada segundo mientras se envía.
- [X] T039 [US2] Agregar los avisos `order.expiring` y `channel.action_failed` a `apps/medusa-tenant/src/services/notifications/events.ts` y `content.ts`, y su texto en `apps/user-panel`. El de vencimiento sale una vez por pedido, al quedar un tercio. Consultar el canal al vencer y cerrar como Fallido según D13.

**Checkpoint**: se responde un pedido de cada canal y el simulador recibe una sola respuesta.

---

## Fase 5: Historia de Usuario 3 — Que el canal y mi panel digan lo mismo (Prioridad: P1)

**Objetivo**: el resto del ciclo se informa en los dos sentidos, sin cargar nada dos veces.

**Prueba independiente**: llevar un pedido de cada canal hasta el final, alternando el panel y el simulador, y comparar los
estados en cada paso.

### Pruebas de US3

- [X] T040 [P] [US3] Crear `apps/admin-api/tests/integration/test_channel_notices.py` con PostgreSQL real: `ready` y `dispatched` al cruzar cada posición, estados propios intermedios sin aviso, cambios del canal que no se devuelven, uno solo de cada tipo, falla que no frena el pedido, reintentos agotados con su aviso y reintento a mano.
- [X] T041 [P] [US3] Ampliar `apps/admin-api/tests/contract/test_channel_gateway_actions.py` con `ready`, `dispatched` y `cancel` por canal y reparto, y el `400` de Rappi a un pedido que ya está listo.
- [X] T042 [P] [US3] Ampliar `apps/user-panel/e2e/channel-actions.spec.ts`: cancelar solo mientras se puede, negativa del canal sin cambiar el pedido, quién canceló y por qué, aviso pendiente y fallido, y Entregado a mano en PedidosYa.

### Implementación de US3

- [X] T043 [US3] Implementar `ready`, `dispatched` y `cancel` en `apps/admin-api/src/admin_api/services/connections/actions.py`, con D8.
- [X] T044 [US3] Crear los avisos al canal desde `apps/medusa-tenant/src/services/order-state-transitions.ts`, en la transacción del cambio y solo si lo hizo una persona, con los plazos de Modelo en `apps/medusa-tenant/src/services/channel-actions/dispatcher.ts`.
- [X] T045 [US3] Ofrecer y procesar la cancelación en `apps/medusa-tenant/src/services/panel/orders.ts` según `rules.ts`, y agregar el aviso `order.modified` en `apps/medusa-tenant/src/services/notifications/events.ts` y `content.ts`.
- [X] T046 [US3] Mostrar en `apps/user-panel/src/components/orders/order-actions.tsx` y `order-detail.tsx` el estado del último aviso, el reintento, quién canceló y los puntos 8 y 10 de las pantallas de Paneles.
- [X] T047 [US3] Recorrer con servicios reales y el simulador la sección 4 del quickstart, con un pedido de cada tipo, y registrar los tiempos en `docs/runbooks/channel-integrations.md`.

**Checkpoint**: el ciclo completo funciona de punta a punta con un comercio preparado.

---

## Fase 6: Historia de Usuario 4 — Conectar el canal de un comercio (Prioridad: P2)

**Objetivo**: el operador conecta, comprueba, reemplaza y desconecta sin tocar los servicios.

**Prueba independiente**: conectar un comercio al simulador, primero con datos incorrectos y después con los correctos.

### Pruebas de US4

- [X] T048 [P] [US4] Crear `apps/admin-api/tests/contract/test_channel_connections.py`: operaciones, campos y errores de Paneles, claves que nunca vuelven en una respuesta, registro de actividad, dos operadores a la vez y permisos en `apps/admin-api/tests/contract/test_admin_permissions.py`.
- [X] T049 [P] [US4] Crear `apps/admin-api/tests/integration/test_channel_connect.py`: cada paso repetible después de una falla, formato de prueba rechazado en un canal conectado, cambio de ambiente que exige todo de nuevo, claves anteriores borradas, desconexión con pedidos abiertos, y suspensión, reactivación, quitar el canal y baja que respetan la conexión.
- [X] T050 [P] [US4] Crear `apps/admin-panel/e2e/channel-connection.spec.ts`: los campos de cada canal, dirección para copiar, error que conserva lo escrito salvo las claves, ambiente siempre visible, reemplazar, desconectar con pedidos abiertos y revisión con axe.

### Implementación de US4

- [X] T051 [US4] Implementar en `apps/admin-api/src/admin_api/services/connections/connect.py` la comprobación de claves y local, el registro de los avisos de Rappi con sus claves de firma, y la desconexión, que da de baja esos avisos.
- [X] T052 [US4] Agregar `connect` y `disconnect` a `apps/admin-api/src/admin_api/services/channels/changes.py` y `runner.py`: claves, workflow, source de Convoy, ruta y registro en el canal, en ese orden. Hacer que quitar el canal y deshacer un alta desconecten primero.
- [X] T053 [US4] Crear `apps/admin-api/src/admin_api/api/v1/admin_connections.py` y sus esquemas según Paneles, y responder `409 CHANNEL_CONNECTED` en `apps/admin-api/src/admin_api/api/v1/admin_webhooks.py`. Actualizar el contrato en `specs/006-admin-panel/contracts/` y regenerar los tipos de `apps/admin-panel`.
- [X] T054 [US4] Crear `apps/admin-panel/src/components/tenants/channel-connection.tsx` y mostrar el formato y el ambiente en `channels-screen.tsx` y `channel-status.tsx`, según Paneles. Las claves quedan solo en la memoria de la pantalla.
- [X] T055 [US4] Avisar claves rechazadas (FR-023): al comercio con `channel.credentials_rejected`, una vez por hora, desde `apps/admin-api/src/admin_api/services/connections/credentials.py`; al operador, en Canales y en la ficha del comercio.

**Checkpoint**: un operador conecta un canal en menos de 10 minutos, sin el script de T015.

---

## Fase 7: Historia de Usuario 5 — No perder pedidos por un corte (Prioridad: P2)

**Objetivo**: lo que llegó durante un corte aparece al volver.

**Prueba independiente**: detener la recepción, generar pedidos en el simulador, volver a encenderla y verlos aparecer.

### Pruebas de US5

- [X] T056 [P] [US5] Crear `apps/admin-api/tests/integration/test_channel_reconciliation.py`: pedido faltante que entra con el mismo identificador que su aviso, ya recibido que no se duplica, vencido que aparece cerrado, estado distinto que avanza sin retroceder, varias páginas de PedidosYa, límites respetados, una conexión con falla que no frena a las demás, y comercios suspendidos o deshabilitados sin consultar.

### Implementación de US5

- [X] T057 [US5] Implementar `apps/admin-api/src/admin_api/services/connections/reconciliation.py` según D9: consulta por canal, entrega firmada al source de Convoy y avance de `reconciled_until` solo si Convoy recibió todo.
- [X] T058 [US5] Agregar a `apps/medusa-tenant/src/api/internal/orders/` la consulta de pedidos abiertos y conectados sin novedades en 10 minutos, y usarla para pedir a Rappi los sucesos de cada uno.
- [X] T059 [US5] Crear `apps/admin-api/src/admin_api/workers/channel_tasks.py` y programarla en `apps/admin-api/src/admin_api/workers/celery_app.py`: Rappi cada 60 segundos y PedidosYa cada 2 minutos, sin superponerse y descartando las ejecuciones atrasadas.

**Checkpoint**: después de un corte de 10 minutos, lo que el canal aún informa aparece en menos de 5.

---

## Fase 8: Historia de Usuario 6 — Probar sin depender del canal (Prioridad: P2)

**Objetivo**: el operador recorre y muestra todo con una página, incluidas las fallas.

**Prueba independiente**: hacer todo el recorrido de un pedido en la demo local usando solo el simulador.

### Pruebas de US6

- [X] T060 [P] [US6] Crear `apps/channel-simulator/tests/test_failures.py`: demora, `500`, respuesta perdida después de aplicar, `429`, claves rechazadas, avisos repetidos y desordenados, límites por canal y `PING` que apaga el local.
- [X] T061 [P] [US6] Crear `apps/channel-simulator/tests/test_page.py`: crear local y pedido, avanzarlo, provocar cada falla y ver lo recibido sin claves.

### Implementación de US6

- [X] T062 [US6] Implementar las fallas, los límites y el `PING` por minuto de Simulador en `apps/channel-simulator/src/channel_simulator/failures.py` y en los dos canales.
- [X] T063 [US6] Crear la página en `apps/channel-simulator/src/channel_simulator/page.py` y sus plantillas, en español, y publicarla en `http://simulator.localhost` solo con el perfil `simulator`.
- [X] T064 [US6] Borrar `apps/admin-api/src/admin_api/scripts/connect_test_channel.py`, que ya reemplaza la pantalla de US4, y describir el recorrido en `apps/channel-simulator/README.md`.

**Checkpoint**: el ciclo y las fallas se recorren sin escribir comandos.

---

## Fase 9: Polish y verificación final

**Propósito**: carga, privacidad, documentación y validación completa.

- [X] T065 [P] Crear `apps/admin-api/src/admin_api/scripts/channel_load.py` con 1.000 pedidos, avisos repetidos y desordenados y fallas al azar, y la comparación final entre el simulador y Medusa (SC-004).
- [X] T066 [P] Crear `apps/admin-api/tests/integration/test_channel_privacy.py`: ninguna clave, token, dato de comprador ni cuerpo en registros, errores, actividad o métricas de `channel-gateway`, `admin-api` y Medusa (SC-008).
- [X] T067 [P] Agregar métricas de avisos, acciones por resultado, tiempo de confirmación y recuperación, sin identificadores de pedido, y documentar qué mirar en `docs/runbooks/channel-integrations.md`.
- [X] T068 [P] Completar `docs/runbooks/channel-integrations.md`: conexión de cada canal, rotación de claves, diagnóstico por código, comercios existentes y dudas pendientes del acceso real. Actualizar `docs/runbooks/webhook-ingestion.md`, `docs/TECHNICAL_DOCUMENT.md`, `SPECS.md`, `specs/007-user-panel/contracts/orders.md`, `specs/003-order-state-management/contracts/state-catalog-rules.md` y los README.
- [X] T069 Ejecutar la sección 1 de `specs/008-channel-integrations/quickstart.md` completa y construir las imágenes de `infra/compose/docker-compose.yml`. Las suites de las SPEC anteriores no deben perder cobertura.
- [X] T070 Ejecutar las secciones 2 a 7 de `specs/008-channel-integrations/quickstart.md` con servicios reales y el simulador. Medir SC-001 a SC-006, la memoria de `channel-gateway` y del simulador (150 MB cada uno), y repetir las pantallas nuevas en Android si el equipo tiene memoria libre. Registrar la evidencia, y lo que no se pueda, en `docs/runbooks/channel-integrations.md`.
- [X] T071 Revisar secretos, hacer commit y abrir el PR a `main`, según la regla de entrega de `.specify/memory/constitution.md`. Actualizar la demo local en `.local-secrets/demo/` solo con la confirmación del operador.

---

## Dependencias y orden de ejecución

```text
Setup (T001–T003) → Foundational (T004–T015) → US1 → US2 → US3 ─┬─> US4 → US6 (T064)
                                                                ├─> US5
                                                                └─> US6
                                                US1 a US6 → Polish
```

- **T001 es un punto de control**: puede cambiar el diseño antes de escribir el resto.
- **US2 necesita US1**, y **US3 usa las acciones de US2**.
- **US4, US5 y US6** son independientes entre sí, salvo T064, que espera a US4, y los archivos compartidos.
- **T069 a T071**: al final, en ese orden.

### Dentro de cada historia

Pruebas primero, luego servicios, rutas y pantallas.

### Ejemplos de trabajo en paralelo

- **Setup**: T002, T003.
- **Foundational**: T004 a T007; después T009, T010 y T014.
- **US1**: T016 a T020.
- **US2**: T029 a T033.
- **US3**: T040 a T042.
- **US4**: T048 a T050.
- **US6**: T060, T061.
- **Polish**: T065 a T068.

---

## Estrategia de implementación

### MVP: US1 a US3

US1 sola ya muestra pedidos con el formato real, pero en Rappi vencen si nadie los responde. El primer punto útil para un
comercio es el final de US3.

1. Completar Setup y resolver el punto de control.
2. Completar Foundational.
3. Completar US1, US2 y US3.
4. **Detenerse y validar** la sección 4 del quickstart.

### Entrega incremental

Después del MVP: US4, US5 y US6. El PR a `main` se abre al terminar la especificación completa.

---

## Notas

- No se cierra una tarea sin ejecutar su prueba o validación.
- Las pruebas que piden PostgreSQL real necesitan `infra/compose/docker-compose.test.yml` y `TEST_POSTGRES_URL`.
- Las comprobaciones con servicios reales no tocan la demo ni otros contenedores del operador.
- Todo se valida contra el simulador. Con un canal real, la sección 8 del quickstart queda pendiente hasta tener acceso.
