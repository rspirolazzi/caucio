---
description: "Lista de tareas para implementar el Panel Usuario"
---

# Tareas: Panel Usuario

**Entrada**: Documentos de diseño en `/specs/007-user-panel/`

**Prerrequisitos**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/](contracts/) y [quickstart.md](quickstart.md)

**Pruebas**: se incluyen porque cada historia define una prueba independiente y el plan fija la
estrategia de testing. Se escriben antes de la implementación y deben fallar primero.

**Organización**: por historia de usuario, para implementar y validar cada una por separado.

## Formato: `[ID] [P?] [Story] Descripción`

- **[P]**: puede ejecutarse en paralelo; usa archivos distintos y no depende de una tarea incompleta.
- **[Story]**: `[US1]` a `[US8]`. Setup, Foundational y Polish no llevan etiqueta.

## Convenciones de rutas

- Runtime por comercio: `apps/medusa-tenant/src/`, probado desde pytest con `apps/admin-api/tests/node_helpers.py`.
- Aplicación: `apps/user-panel/`, con pruebas de componentes en `tests/` y recorridos web en `e2e/`.
- Control plane: `apps/admin-api/src/admin_api/`; sus pruebas, en `apps/admin-api/tests/`.
- Contratos, todos en `specs/007-user-panel/contracts/`: "API" es `user-panel.openapi.yaml`, "Acceso" es `access.md`,
  "Pedidos" es `orders.md` y "Pantallas" es `ui.md`. "Modelo" es `specs/007-user-panel/data-model.md`. D1 a D13 están
  en `specs/007-user-panel/research.md`.
- Toda ruta de `/panel` usa el envoltorio de T017 y declara su rol según API.

---

## Fase 1: Setup y comprobaciones

**Propósito**: crear el proyecto de la aplicación y confirmar lo que el diseño todavía no probó.

- [X] T001 Crear `apps/user-panel/` con Expo SDK 58, Expo Router y TypeScript 6.0 en `apps/user-panel/package.json`, con las dependencias de D11 en versiones fijas y `package-lock.json`, sin las de la plantilla que no se usan. Incluir `apps/user-panel/app.config.ts` (nombre Caucio, web de una sola página, `allowBackup` desactivado, `http` permitido solo en la compilación local, configuración de iOS sin validar), `apps/user-panel/tsconfig.json`, `apps/user-panel/jest.config.js`, `apps/user-panel/playwright.config.ts` y los comandos `start`, `build:web`, `build:android`, `test`, `e2e` y `api:types`. Agregar a `.gitignore` lo generado, incluidas las carpetas `android/` e `ios/` y las claves de firma. *Se suman tres dependencias que trae Expo Router, fijas en las versiones de Expo 58, porque las últimas no compilan en Android.*
- [X] T002 [P] Agregar `USER_PANEL_HOST` y `USER_PANEL_BASE_URL` a `apps/admin-api/src/admin_api/core/config.py` y a `apps/admin-api/.env.example`, con la regla de Acceso: fuera de `APP_ENV=local` la dirección debe ser `https`. Agregar `SUPPORT_CONTACT` a `apps/admin-api/.env.example`. Probarlo en `apps/admin-api/tests/unit/test_security_config.py`. Avisar al operador qué agregar en su `.env`, sin editarlo.
- [X] T003 [P] Probar con servicios descartables, separados de la demo, y registrar los resultados en `docs/runbooks/user-panel.md`: (a) Traefik publica `/panel` de un Medusa y ninguna dirección con `..`, dobles barras o caracteres codificados llega a `/internal`, `/admin`, `/store` ni `/auth`; (b) una ruta de Medusa lee y escribe una cookie con `Path=/api/{comercio}`; (c) varios ingresos simultáneos, calculados de a dos, entran en un contenedor de 512 MB. **Punto de control**: si falla (a), revisar D1; (b), D3; (c), D4. *Los tres pasan. Pico de 281 MB con 30 ingresos simultáneos.*
- [X] T004 Compilar la aplicación vacía para Android con `expo prebuild` y Gradle, mediante `apps/user-panel/scripts/build-android.mjs`, que deja `apps/user-panel/dist/caucio.apk` firmada con una clave local sin versionar. Crear un emulador, instalarla y comprobar que llega a un servidor `http` de esta máquina con el nombre `USER_PANEL_HOST`. Registrar el procedimiento en `docs/runbooks/user-panel.md`. **Punto de control**: si falla, aplicar la alternativa del riesgo 2 de `specs/007-user-panel/plan.md` antes de seguir. *El emulador no resuelve `*.localhost`: usa el Traefik local como proxy.*

**Checkpoint**: supuestos confirmados, o diseño corregido.

---

## Fase 2: Foundational (prerrequisitos bloqueantes)

**Propósito**: datos, sesión, permisos, publicación y base visual que usan todas las historias.

**⚠️ CRÍTICO**: ninguna historia puede comenzar hasta completar esta fase.

### Pruebas

- [X] T005 [P] Crear `apps/admin-api/tests/integration/test_user_panel_migration.py` con PostgreSQL real: tablas, columnas e índices de Modelo, `token_hash` único, `panel_activity` rechaza `UPDATE` y el `DELETE` antes de 365 días, los avisos `in_app` pendientes del comerciante pasan a `delivered` sin leer y los del comprador no cambian, y `down` y `up` sin errores.
- [X] T006 [P] Crear `apps/admin-api/tests/integration/test_user_panel_sessions.py` con PostgreSQL real: vence a los 7 días sin uso y a los 30 días, `X-Background-Request: 1` no la prolonga, el último uso se guarda como máximo una vez por minuto, y cada hecho de la tabla de cierres de Modelo cierra esas sesiones y no otras.
- [X] T007 [P] Crear `apps/admin-api/tests/contract/test_user_panel_permissions.py`, que recorre todas las rutas de `apps/medusa-tenant/src/api/panel/` y las compara con API: ninguna falta ni sobra; `401` sin sesión, `403 FORBIDDEN` con un rol menor al declarado, `403 PASSWORD_CHANGE_REQUIRED` con contraseña temporal salvo en las rutas `any`, `403 INVALID_ORIGIN` con cookie y sin `Origin` válido, y `Cache-Control: no-store` y `X-Correlation-ID` en toda respuesta. Las rutas que todavía no existen quedan en una lista de pendientes que cada historia reduce.
- [X] T008 [P] Ampliar `apps/admin-api/tests/contract/test_medusa_access.py`: con el comercio suspendido, `/panel` responde `403 TENANT_SUSPENDED` a una sesión válida y `401 UNAUTHORIZED` a quien no la tiene, y `POST /panel/session` llega a su ruta. Todo lo demás se comporta como antes.
- [X] T009 [P] Crear `apps/admin-api/tests/unit/test_user_panel_routes.py`: prioridades y límites de Acceso, comercio desconocido hacia la aplicación, nada fuera de `/panel` y archivo válido para Traefik.
- [X] T010 [P] Crear `apps/admin-api/tests/integration/test_user_panel_publication.py`: el alta publica la ruta, la suspensión la conserva, deshacer el alta la borra y la sincronización de cada hora la agrega a un comercio que ya existía.

### Implementación

- [X] T011 Crear `apps/medusa-tenant/src/migrations/Migration20260101000006.ts` según Modelo: `panel_session` (`token_hash` char(64) único; `client` varchar(16) `web` o `android`), `panel_activity` (`action` varchar(64); `target` varchar(128); `result` varchar(16) `succeeded`, `rejected` o `failed`; `error_code` y `correlation_id` varchar(64)) con su trigger, `panel_user.failed_attempts` (integer, 0) y `panel_user.locked_until` (timestamptz nulo), `panel_user_notification_preference.sound_enabled` (boolean, falso), `notification_delivery.read_at` (timestamptz nulo), `order.channel_status` (varchar(64) nulo), los índices nuevos y el pase a entregados de los avisos `in_app` pendientes del comerciante.
- [X] T012 [P] Implementar `apps/medusa-tenant/src/lib/panel-activity.ts`: registrar una acción de la lista fija de Modelo, dentro de la transacción de quien la llama, sin correos ni secretos.
- [X] T013 [P] Limitar a dos cálculos simultáneos `apps/medusa-tenant/src/lib/passwords.ts` y agregarle la generación de contraseñas temporales, con el mismo alfabeto y largo que `apps/admin-api/src/admin_api/services/operators/passwords.py`.
- [X] T014 Implementar `apps/medusa-tenant/src/lib/panel-session.ts`: crear, leer, tocar, cerrar y borrar sesiones según Modelo, y leer la cookie o `Authorization`. Guarda solo el SHA-256. Cerrar las sesiones de la persona en `setTemporaryPassword` y `revokePanelUser` de `apps/medusa-tenant/src/lib/panel-users.ts`, y volver a 0 los fallos y el bloqueo al generar una contraseña.
- [X] T015 Agregar `/panel` a `apps/medusa-tenant/src/lib/tenant-access.ts` según el orden de controles de Acceso, sin aflojar el bloqueo de lo que no está en la lista.
- [X] T016 Borrar las sesiones que dejaron de valer hace más de 30 días y la actividad de más de 365, en el trabajo diario `apps/medusa-tenant/src/jobs/notification-retention.ts`.
- [X] T017 Implementar `apps/medusa-tenant/src/lib/panel-routes.ts`: envoltorio único con sesión, `Origin`, contraseña temporal, rol, encabezados, errores con código y referencia, lectura estricta del cuerpo y de los cursores.
- [X] T018 [P] Publicar la aplicación y `/api/{comercio}/` en `apps/admin-api/src/admin_api/integrations/traefik.py`, con sus métodos en `apps/admin-api/src/admin_api/integrations/protocols.py` y `apps/admin-api/src/admin_api/integrations/fakes.py`. Escribir la ruta de la aplicación al arrancar en `apps/admin-api/src/admin_api/workers/celery_app.py`. Rechazar en Traefik toda dirección con `..`, `//` o barras codificadas: la versión 3.1 no las resuelve (ver `docs/runbooks/user-panel.md`). *Sin `protocols.py`: Traefik no tiene protocolo ahí. Las barras codificadas las rechaza Medusa, porque Traefik las recibe ya decodificadas.*
- [X] T019 Publicar la ruta de cada comercio desde `apps/admin-api/src/admin_api/services/provisioning/orchestrator.py` y `apps/admin-api/src/admin_api/services/ingestion/reconciliation.py`, borrarla en `apps/admin-api/src/admin_api/services/provisioning/rollback.py` y pasar `USER_PANEL_BASE_URL` al contenedor de Medusa. La sincronización incluye a los comercios suspendidos. *Se agregó: el dominio propio de cada comercio ya no expone `/panel`, que por ahí no tenía límite de intentos.*
- [X] T020 [P] Crear la base visual en `apps/user-panel/src/components/` con los tokens de `brand/tokens/` y las fuentes locales: botón, campo, estado, chip de canal, aviso, diálogo, lista y texto para copiar. Estados con texto, foco visible, objetivos de 44 px y nombres para lector de pantalla. Crear `apps/user-panel/src/i18n/es-AR.json`. Probar en `apps/user-panel/tests/components.test.tsx`.
- [X] T021 Crear el cliente en `apps/user-panel/src/lib/`: tipos generados desde API en `api/schema.d.ts`, errores por código con referencia, sesión (cookie en la web, almacenamiento protegido en Android) y consultas cada 3 segundos con `If-None-Match` y `X-Background-Request: 1`, que en Android se detienen en segundo plano. Detecta la falta de conexión tras dos fallos y desactiva las acciones. Probar en `apps/user-panel/tests/api.test.tsx` que los tipos estén al día y que cada código que devuelve `/panel` tenga su texto.
- [X] T022 [P] Crear en `apps/user-panel/e2e/server.ts` un servidor de prueba en memoria, escrito con los tipos generados, y la base de los recorridos en `apps/user-panel/e2e/fixtures.ts`.
- [X] T023 Crear `apps/user-panel/Dockerfile` y `apps/user-panel/nginx.conf`: archivos de la web, encabezados de D12, `config.json` con `SUPPORT_CONTACT`, y las respuestas de Acceso para un comercio desconocido. Agregar el servicio `user-panel` y sus variables a `infra/compose/docker-compose.yml`.

**Checkpoint**: `/panel` exige sesión y rol, y la aplicación vacía se abre detrás de Traefik.

---

## Fase 3: Historia de Usuario 1 — Entrar a mi comercio (Prioridad: P1) 🎯 MVP

**Objetivo**: cada persona entra con su cuenta y ve solo su comercio.

**Prueba independiente**: entrar con una contraseña temporal, cambiarla, cerrar sesión y volver a entrar; la cuenta no sirve
en otro comercio y revocarla corta el acceso.

### Pruebas de US1

- [X] T024 [P] [US1] Crear `apps/admin-api/tests/contract/test_user_panel_login.py` según Acceso: rechazo idéntico en todos los casos, bloqueo de 15 minutos al quinto fallo, contraseña temporal vencida, `token` solo para Android, atributos de la cookie, suspensión informada solo con datos correctos, y una sesión que no sirve en otro comercio ni como operador.
- [X] T025 [P] [US1] Crear `apps/admin-api/tests/contract/test_user_panel_password.py`: contraseña de 12 a 128 caracteres, distinta de la actual y del correo, cierre de las demás sesiones, fallos que cuentan para el bloqueo y registro en `panel_activity` sin correos ni secretos.
- [X] T026 [P] [US1] Crear `apps/user-panel/e2e/access.spec.ts`: primer ingreso con cambio obligatorio, comercio recordado, sesión vencida con un formulario a medias, suspensión con el contacto, cierre de sesión y revisión con axe.

### Implementación de US1

- [X] T027 [US1] Implementar en `apps/medusa-tenant/src/services/panel/access.ts` el ingreso con tiempo parejo si la cuenta no existe, los fallos, el bloqueo y el cambio de contraseña, con su registro.
- [X] T028 [US1] Crear las rutas `session`, `sessions`, `me` y `me/password` en `apps/medusa-tenant/src/api/panel/`, según API.
- [X] T029 [US1] Crear `apps/user-panel/src/app/index.tsx`, `apps/user-panel/src/app/[tenant]/login.tsx` y `apps/user-panel/src/app/[tenant]/password.tsx`. Solo el comercio queda guardado en el equipo. *(Android guarda también la sesión, en el almacenamiento protegido. Los formularios y el armazón están en `src/components/access/`.)*
- [X] T030 [US1] Crear `apps/user-panel/src/app/[tenant]/_layout.tsx`: navegación por rol, abajo en pantallas angostas y al costado desde 900 px, aviso de sin conexión, pantalla de suspensión e ingreso que vuelve al mismo lugar sin repetir la acción.
- [X] T031 [US1] Crear `apps/user-panel/src/app/[tenant]/account.tsx` con el cambio de contraseña y el cierre de una o todas las sesiones.

**Checkpoint**: se entra desde la web y Android, y nada se ve sin sesión.

---

## Fase 4: Historia de Usuario 2 — Ver mis pedidos (Prioridad: P1)

**Objetivo**: una sola lista con los pedidos de todos los canales, siempre al día.

**Prueba independiente**: enviar pedidos por dos canales, verlos aparecer sin recargar, filtrarlos y abrir uno.

### Pruebas de US2

- [X] T032 [P] [US2] Crear `apps/admin-api/tests/integration/test_channel_status_reconciliation.py` con PostgreSQL real: todas las reglas y ejemplos de "Evento del canal" en Pedidos, con estados agregados y reemplazados, evento repetido, evento simultáneo con un cambio de una persona, y un solo aviso al comprador por avance. Cambiar en `apps/admin-api/tests/contract/test_medusa_order_ingestion.py` el caso que exigía rechazar un primer evento `READY`.
- [X] T033 [P] [US2] Ampliar `apps/admin-api/tests/integration/test_order_items.py`: se guardan las opciones, un precio faltante no se muestra como 0 y una moneda faltante queda nula.
- [X] T034 [P] [US2] Crear `apps/admin-api/tests/contract/test_user_panel_orders.py` con PostgreSQL real: filtros combinados, búsqueda sin acentos, `%` y `_` tomados como texto, páginas sin repetidos cuando entra un pedido, `304` sin cambios, detalle con historial y autor revocado, datos faltantes, sin documento de identidad, y `needs_review` según Pedidos.
- [X] T035 [P] [US2] Crear `apps/user-panel/e2e/orders.spec.ts`: pedido nuevo sin mover la lista, filtros en la dirección, lista vacía, sin coincidencias, error que no parece lista vacía, sin conexión y vuelta, y revisión con axe.

### Implementación de US2

- [X] T036 [US2] Implementar la conciliación en `apps/medusa-tenant/src/services/order-ingestion.ts` y `apps/medusa-tenant/src/services/order-state-transitions.ts`, solo para eventos del canal. Guardar `channel_status`, opciones, precio y moneda, y agregar `status_applied` a la respuesta de `apps/medusa-tenant/src/api/internal/orders/route.ts`. Las personas siguen limitadas a los pasos permitidos.
- [X] T037 [P] [US2] Actualizar la regla en `specs/002-webhook-ingestion/contracts/medusa-order-ingestion.openapi.yaml`, `specs/003-order-state-management/contracts/state-catalog-rules.md`, `specs/003-order-state-management/data-model.md`, `docs/runbooks/order-states.md` y `apps/medusa-tenant/README.md`.
- [X] T038 [US2] Implementar `apps/medusa-tenant/src/services/panel/orders.ts`: lista por posición, filtros, búsqueda y detalle, según D9.
- [X] T039 [US2] Crear las rutas `orders`, `orders/filters` y `orders/[order_id]` en `apps/medusa-tenant/src/api/panel/`, según API.
- [X] T040 [US2] Crear `apps/user-panel/src/app/[tenant]/orders/index.tsx` con lista, filtros, búsqueda y "3 pedidos nuevos" sin mover el contenido. Actualiza hasta 200 pedidos cargados. *(La lista está en `src/components/orders/order-list.tsx` y la dibuja `orders/_layout.tsx`, para que no pierda el lugar al abrir un pedido.)*
- [X] T041 [US2] Crear `apps/user-panel/src/app/[tenant]/orders/[id].tsx` con productos y opciones, comprador, estado del canal e historial. Desde 900 px se ve junto a la lista.

**Checkpoint**: los pedidos de todos los canales se ven y se actualizan solos.

---

## Fase 5: Historia de Usuario 3 — Cambiar el estado de un pedido (Prioridad: P1)

**Objetivo**: avanzar o cerrar un pedido sin errores ni repeticiones.

**Prueba independiente**: llevar un pedido de creado a entregado, cancelar otro, e intentar lo mismo con un usuario
`read`.

### Pruebas de US3

- [X] T042 [P] [US3] Crear `apps/admin-api/tests/integration/test_user_panel_transitions.py` con PostgreSQL real: próximos estados por versión y rol, `409 ORDER_CHANGED` sin cambios, misma clave aplicada una vez, dos personas a la vez con un solo resultado, autor en el historial y un aviso al comprador.
- [X] T043 [P] [US3] Crear `apps/user-panel/e2e/transitions.spec.ts`: avance en 3 toques como máximo desde la lista, confirmación de cancelar con el nombre del canal, doble toque, pedido cambiado por otra persona, corte de red durante el envío y rol `read` sin acciones.

### Implementación de US3

- [X] T044 [US3] Agregar a `transitionOrder`, en `apps/medusa-tenant/src/services/order-state-transitions.ts`, el estado que la persona estaba viendo, comprobado con el pedido bloqueado y después de la clave de repetición.
- [X] T045 [US3] Crear la ruta `orders/[order_id]/transitions` en `apps/medusa-tenant/src/api/panel/`, que responde el detalle actualizado.
- [X] T046 [US3] Agregar las acciones a `apps/user-panel/src/app/[tenant]/orders/[id].tsx`: próximo estado, cierres con confirmación y una clave por intención que se conserva al reintentar.

**Checkpoint**: **MVP**: el comercio puede operar sus pedidos.

---

## Fase 6: Historia de Usuario 4 — Enterarme de lo importante (Prioridad: P2)

**Objetivo**: avisos dentro de la aplicación que no dependen de otros servicios.

**Prueba independiente**: crear y cancelar un pedido y provocar un fallo de recepción; ver los tres avisos, marcarlos como
leídos y activar el correo.

### Pruebas de US4

- [X] T047 [P] [US4] Crear `apps/admin-api/tests/integration/test_user_panel_notices.py` con PostgreSQL real: aviso guardado junto con el hecho y con el servicio de notificaciones caído, para cada `admin` y `write` vigente y nunca para `read`, leído para su propio autor, `suspended` con el comercio suspendido, fallo repetido que solo suma, lectura por persona, `up_to` que no marca lo que entra después, y conservación de 90 días.
- [X] T048 [P] [US4] Adaptar `apps/admin-api/tests/integration/test_merchant_notifications.py`: el despachador envía solo los correos del comerciante.
- [X] T049 [P] [US4] Crear `apps/user-panel/e2e/notices.spec.ts` y `apps/user-panel/tests/notices.test.tsx`: aviso visible en cualquier pantalla, varios agrupados, contador, abrir el pedido, sonido solo si se activó y nunca al abrir la aplicación, y anuncio para lector de pantalla.

### Implementación de US4

- [X] T050 [US4] Crear los avisos `in_app` del comerciante dentro de `insertOrderEvent` y `recordIngestionFailure`, en `apps/medusa-tenant/src/services/notifications/events.ts`, y quitarlos de `apps/medusa-tenant/src/services/notifications/dispatcher.ts`.
- [X] T051 [P] [US4] Agregar `sound_enabled` a `apps/medusa-tenant/src/services/notifications/merchant-preferences.ts`.
- [X] T052 [US4] Implementar `apps/medusa-tenant/src/services/panel/notices.ts` y crear las rutas `notices`, `notices/read` y `me/preferences` en `apps/medusa-tenant/src/api/panel/`, según API y "Avisos" en Pedidos.
- [X] T053 [US4] Crear `apps/user-panel/src/app/[tenant]/notices.tsx`, el aviso visible y el contador en `apps/user-panel/src/components/notices.tsx`, y el sonido con `expo-audio`. Agregar correo y sonido, con prueba, a `apps/user-panel/src/app/[tenant]/account.tsx`.
- [X] T054 [P] [US4] Actualizar `specs/004-order-notifications/`: la bandeja del comerciante ya no usa Novu, y `me/inbox-session` se elimina de su contrato y de T033 y T048 en `specs/004-order-notifications/tasks.md`.

**Checkpoint**: los avisos aparecen aunque el servicio de correos esté detenido.

---

## Fase 7: Historia de Usuario 5 — Administrar a mi equipo (Prioridad: P2)

**Objetivo**: el `admin` maneja su equipo sin pedirle ayuda al operador.

**Prueba independiente**: agregar usuarios hasta el límite, entrar con uno, cambiar su rol, revocarlo e intentar quitar al
último administrador.

### Pruebas de US5

- [X] T055 [P] [US5] Crear `apps/admin-api/tests/contract/test_user_panel_users.py`: contraseña visible una sola vez, `MAX_USERS_REACHED`, `USER_ALREADY_EXISTS`, `STALE_DATA`, volver a agregar a un revocado, `LAST_ADMIN` también sobre uno mismo, y registro de cada acción sin correos ni contraseñas.
- [X] T056 [P] [US5] Ampliar `apps/admin-api/tests/integration/test_panel_user_concurrency.py`: dos altas simultáneas con un solo lugar, una desde cada panel, y dos `admin` que se quitan a la vez. El operador sí puede revocar al único `admin`.
- [X] T057 [P] [US5] Crear `apps/user-panel/e2e/users.spec.ts`: alta con contraseña para copiar y aviso antes de cerrarla, límite, cambio de rol, revocación con confirmación y sección invisible para `write` y `read`.

### Implementación de US5

- [X] T058 [US5] Agregar a `apps/medusa-tenant/src/lib/panel-users.ts` la regla del último `admin`, solo para acciones del comerciante y con la tabla bloqueada.
- [X] T059 [US5] Crear las rutas `users`, `users/[user_id]` y `users/[user_id]/temporary-password` en `apps/medusa-tenant/src/api/panel/`, según API.
- [X] T060 [US5] Crear `apps/user-panel/src/app/[tenant]/settings/users.tsx`.

**Checkpoint**: el comercio administra su equipo dentro del límite.

---

## Fase 8: Historia de Usuario 6 — Configurar los avisos a mis compradores (Prioridad: P2)

**Objetivo**: cargar las cuentas de envío y ver qué no llegó, sin herramientas técnicas.

**Prueba independiente**: configurar el correo, enviarse una prueba, cambiar un pedido y encontrar el envío; repetir con
datos incorrectos.

### Pruebas de US6

- [X] T061 [P] [US6] Crear `apps/admin-api/tests/contract/test_user_panel_channels.py`: cargar, reemplazar, pausar, probar y eliminar, sin secretos en respuestas, errores ni `panel_activity`; envíos solo de compradores, con destino enmascarado; y enlace de seguimiento para `write`, con uno nuevo después de anularlo.
- [X] T062 [P] [US6] Crear `apps/user-panel/e2e/channels.spec.ts`: carga de cada canal, prueba correcta y fallida, registro filtrado, secretos que no vuelven a mostrarse, y copiar, compartir y anular el enlace.

### Implementación de US6

- [X] T063 [US6] Crear las rutas `notification-channels`, sus subrutas y `deliveries` en `apps/medusa-tenant/src/api/panel/`, sobre `apps/medusa-tenant/src/services/notifications/channels.ts`, `apps/medusa-tenant/src/services/notifications/channel-test.ts` y `apps/medusa-tenant/src/services/notifications/deliveries.ts`. Los envíos se limitan a `recipient_type = 'consumer'`.
- [X] T064 [P] [US6] Crear la ruta `orders/[order_id]/tracking-link` en `apps/medusa-tenant/src/api/panel/`, sobre `apps/medusa-tenant/src/services/notifications/tracking-links.ts`.
- [X] T065 [US6] Crear `apps/user-panel/src/app/[tenant]/settings/channels.tsx` con un formulario por canal y el registro de envíos, y agregar el enlace a `apps/user-panel/src/app/[tenant]/orders/[id].tsx`, con la hoja de compartir o la copia.

**Checkpoint**: un comercio configura y prueba un canal por su cuenta.

---

## Fase 9: Historia de Usuario 7 — Adaptar los estados a mi forma de trabajar (Prioridad: P3)

**Objetivo**: estados propios que no rompen los eventos de los canales.

**Prueba independiente**: agregar un estado, crear un pedido que pase por él, quitarlo y comprobar que los pedidos
anteriores no cambian.

### Pruebas de US7

- [X] T066 [P] [US7] Ampliar `apps/admin-api/tests/unit/test_order_state_catalog.py` y `apps/admin-api/tests/integration/test_order_state_catalog.py`: quitar un estado propio, quitar un reemplazo que devuelve el original, no quitar los originales, claves `CUSTOM_n` sin reutilizar números de otras versiones, vista previa que no guarda nada, `409` si otra persona cambió el flujo, y pedidos anteriores intactos.
- [X] T067 [P] [US7] Crear `apps/user-panel/e2e/states.spec.ts`: agregar, reemplazar y quitar con vista previa, aviso de que solo afecta a pedidos nuevos y conflicto con otra persona.

### Implementación de US7

- [X] T068 [US7] Agregar la acción `remove`, la generación de claves y la vista previa a `apps/medusa-tenant/src/services/order-state-catalog.ts` y `apps/medusa-tenant/src/services/order-state-types.ts`, según D10. Actualizar `specs/003-order-state-management/contracts/state-catalog-rules.md`.
- [X] T069 [US7] Crear las rutas `order-states` y `order-states/preview` en `apps/medusa-tenant/src/api/panel/`, con el autor real y su registro.
- [X] T070 [US7] Crear `apps/user-panel/src/app/[tenant]/settings/states.tsx`.

**Checkpoint**: el flujo sigue la operación del comercio y los canales siguen avanzando pedidos.

---

## Fase 10: Historia de Usuario 8 — Consultar a mis compradores (Prioridad: P3)

**Objetivo**: encontrar a un comprador y ver sus pedidos.

**Prueba independiente**: con dos pedidos del mismo comprador, encontrarlo por nombre y ver ambos.

### Pruebas de US8

- [X] T071 [P] [US8] Crear `apps/admin-api/tests/contract/test_user_panel_customers.py` con PostgreSQL real: agrupados por comprador y canal, contacto del último pedido, búsqueda sin acentos por nombre, correo y teléfono, pedidos sin datos que no crean compradores, y sin documento de identidad.
- [X] T072 [P] [US8] Crear `apps/user-panel/e2e/customers.spec.ts`: buscar, abrir, ir a un pedido y volver.

### Implementación de US8

- [X] T073 [US8] Implementar `apps/medusa-tenant/src/services/panel/customers.ts` y crear las rutas `customers` y `customers/[customer_id]` en `apps/medusa-tenant/src/api/panel/`.
- [X] T074 [US8] Crear `apps/user-panel/src/app/[tenant]/customers/index.tsx` y `apps/user-panel/src/app/[tenant]/customers/[id].tsx`, y enlazarlos desde el detalle del pedido.

**Checkpoint**: las ocho historias funcionan por separado.

---

## Fase 11: Polish y verificación final

**Propósito**: documentación, rendimiento, Android y validación completa.

- [X] T075 [P] Vaciar la lista de pendientes de `apps/admin-api/tests/contract/test_user_panel_permissions.py` y comprobar que las 31 operaciones de API están cubiertas (SC-005).
- [X] T076 [P] Crear `apps/user-panel/tests/no-storage.test.ts`: la aplicación solo guarda el comercio y, en Android, la sesión en el almacenamiento protegido (FR-034).
- [X] T077 [P] Crear `apps/admin-api/tests/integration/test_user_panel_performance.py` con 10.000 pedidos y PostgreSQL real: lista, filtro, búsqueda y cambio de estado en menos de 2 segundos en el 95 % de los casos (SC-003, SC-004).
- [X] T078 [P] Completar `docs/runbooks/user-panel.md`: publicación, variables, actualización de comercios existentes, bloqueos, consulta de `panel_activity`, compilación de Android y diagnóstico por código de error.
- [X] T079 [P] Actualizar `docs/TECHNICAL_DOCUMENT.md`, `SPECS.md`, `docs/runbooks/admin-panel.md`, `docs/runbooks/notifications.md`, `docs/runbooks/license-suspension.md`, `apps/medusa-tenant/README.md` y crear `apps/user-panel/README.md`.
- [X] T080 Ejecutar la sección 1 de `specs/007-user-panel/quickstart.md` completa y construir las imágenes de `infra/compose/docker-compose.yml`. Las suites de las SPEC anteriores no deben perder cobertura.
- [X] T081 Auditar secretos y datos personales en `apps/medusa-tenant/src/api/panel/`, `apps/medusa-tenant/src/lib/panel-session.ts`, `apps/medusa-tenant/src/lib/panel-activity.ts` y `apps/user-panel/src/`: nada en registros, errores, actividad ni en el equipo (SC-007, SC-010).
- [ ] T082 Ejecutar las secciones 2 a 8 de `specs/007-user-panel/quickstart.md` con servicios reales y con la APK en el emulador, incluido TalkBack. Medir SC-001 a SC-004 y comprobar SC-006, SC-008 y SC-009. Registrar la evidencia en `docs/runbooks/user-panel.md`. **Parcial**: falta Android para las historias 5 a 8 y TalkBack, por falta de memoria en el equipo. La evidencia y lo pendiente están en el runbook.
- [ ] T083 Actualizar las imágenes y el Medusa de la demo local en `.local-secrets/demo/`, previa confirmación del operador, para que pueda probar el panel. Revisar secretos, hacer commit y abrir el PR a `main`, según la regla de entrega de `.specify/memory/constitution.md`. **Parcial**: commit y PR hechos; la demo espera la confirmación.

---

## Dependencias y orden de ejecución

```text
Setup (T001–T004) → Foundational (T005–T023) → US1 → US2 ─┬─> US3
                                                          ├─> US4
                                                          ├─> US6
                                                          ├─> US7
                                                          └─> US8
                                                   US1 ───> US5
US1 a US8 → Polish
```

- **T003 y T004 son puntos de control**: pueden cambiar el diseño antes de escribir el resto.
- **US2** incluye la conciliación de los eventos del canal, que US3 y US7 necesitan para no perder pedidos.
- **US3 a US8** son independientes entre sí, salvo archivos compartidos: `apps/user-panel/src/i18n/es-AR.json`, el
  detalle del pedido, la cuenta y la lista de rutas pendientes.
- **T080 a T083**: al final, en ese orden.

### Dentro de cada historia

Pruebas primero, luego servicios, rutas y pantallas.

### Ejemplos de trabajo en paralelo

- **Setup**: T002, T003.
- **Foundational**: T005, T006, T007, T008, T009, T010, T012, T013, T018, T020, T022.
- **US1**: T024, T025, T026.
- **US2**: T032, T033, T034, T035, T037.
- **US3**: T042, T043.
- **US4**: T047, T048, T049, T051, T054.
- **US5**: T055, T056, T057.
- **US6**: T061, T062, T064.
- **US7**: T066, T067.
- **US8**: T071, T072.
- **Polish**: T075, T076, T077, T078, T079.

---

## Estrategia de implementación

### MVP: US1 a US3

1. Completar Setup y resolver los puntos de control.
2. Completar Foundational.
3. Completar US1, US2 y US3: el comercio entra, ve sus pedidos y los avanza.
4. **Detenerse y validar** las secciones 3 y 4 del quickstart.

### Entrega incremental

Después del MVP: US4, US5 y US6, y por último US7 y US8. El PR a `main` se abre al terminar la especificación completa.

---

## Notas

- No se cierra una tarea sin ejecutar su prueba o validación.
- Las pruebas que piden PostgreSQL real necesitan `infra/compose/docker-compose.test.yml` y `TEST_POSTGRES_URL`.
- Las comprobaciones con servicios reales no tocan la demo ni otros contenedores del operador.
- Android se comprueba en el emulador al cerrar cada historia P1, para no descubrir diferencias al final.
