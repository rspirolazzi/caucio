---
description: "Lista de tareas para implementar el Panel Admin"
---

# Tareas: Panel Admin

**Entrada**: Documentos de diseño en `/specs/006-admin-panel/`

**Prerrequisitos**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/](contracts/) y [quickstart.md](quickstart.md)

**Pruebas**: se incluyen porque cada historia define una prueba independiente y el plan fija la
estrategia de testing. Se escriben antes de la implementación y deben fallar primero.

**Organización**: por historia de usuario, para implementar y validar cada una por separado.

## Formato: `[ID] [P?] [Story] Descripción`

- **[P]**: puede ejecutarse en paralelo; usa archivos distintos y no depende de una tarea incompleta.
- **[Story]**: `[US1]` a `[US8]`. Setup, Foundational y Polish no llevan etiqueta.

## Convenciones de rutas

- Control plane: `apps/admin-api/src/admin_api/`; sus pruebas, en `apps/admin-api/tests/`.
- Interfaz: `apps/admin-panel/`, con pruebas de componentes en `tests/` y recorridos en `e2e/`.
- Runtime por comercio: `apps/medusa-tenant/src/`, probado desde pytest con
  `apps/admin-api/tests/node_helpers.py`.
- Contratos, todos en `specs/006-admin-panel/contracts/`: "API" es `admin-panel.openapi.yaml`, "Medusa" es
  `medusa-panel-users.openapi.yaml`, "Acceso" es `operator-access.md`, "Canales" es `channel-changes.md` y
  "Pantallas" es `ui.md`. "Modelo" es `specs/006-admin-panel/data-model.md`. D1 a D16 están en `specs/006-admin-panel/research.md`.

---

## Fase 1: Setup y comprobaciones

**Propósito**: crear el proyecto de la interfaz y confirmar lo que el diseño todavía no probó.

- [X] T001 Crear `apps/admin-panel/` con Next.js 16, React 19, TypeScript 5.9 y las dependencias de D2 en `apps/admin-panel/package.json`, con versiones fijas y `package-lock.json`. Incluir `apps/admin-panel/tsconfig.json`, `apps/admin-panel/next.config.ts` (salida `standalone` y, solo en desarrollo, `/api` reenviado a `admin-api`), `apps/admin-panel/vitest.config.ts`, `apps/admin-panel/playwright.config.ts` y los comandos `dev`, `build`, `test`, `e2e` y `api:types`. Agregar lo generado a `.gitignore`. *Hecho; `api:types` usa `apps/admin-api/src/admin_api/scripts/export_openapi.py` y el puerto de desarrollo es el 3100, porque Novu usa el 3000.*
- [X] T002 [P] Agregar a `apps/admin-api/src/admin_api/core/config.py` y a `apps/admin-api/.env.example`: `ADMIN_PANEL_BASE_URL`, `ADMIN_PANEL_HOST` y `OPERATOR_MFA_ENCRYPTION_KEY` (una o más claves separadas por comas). Avisar al operador qué agregar en su `.env`, sin editarlo.
- [X] T003 Probar con instancias descartables, separadas del stack del usuario, y registrar los resultados en `docs/runbooks/admin-panel.md`: (a) Convoy: borrar y recrear con el mismo nombre lo de un solo canal, sin afectar a otro, y filtrar entregas por fecha; (b) n8n: un workflow recreado conserva la dirección de su webhook; (c) Next.js detrás de Traefik: el valor único de la política de seguridad llega a todos los scripts y la cookie funciona en `http://admin.localhost`; (d) `openapi-typescript`, Next.js y TypeScript 5.9 compilan juntos; (e) el worker de licencias crea un workflow con las plantillas montadas y sin acceso a Docker. **Punto de control**: si falla (a), revisar D10 y D15 en `specs/006-admin-panel/research.md`; si falla (b) o (e), D10; si falla (c), D1 y D4; si falla (d), D2. *Hecho: el diseño se mantiene. Detalle nuevo de Convoy en `specs/006-admin-panel/contracts/channel-changes.md`, "Volver a agregar".*

**Checkpoint**: supuestos confirmados, o diseño corregido.

---

## Fase 2: Foundational (prerrequisitos bloqueantes)

**Propósito**: datos, sesión, permisos, registro de actividad y base visual que usan todas las historias.

**⚠️ CRÍTICO**: ninguna historia puede comenzar hasta completar esta fase.

### Pruebas

- [X] T004 [P] Crear `apps/admin-api/tests/integration/test_admin_panel_migration.py` con PostgreSQL real: correo de operador único, un solo cambio de canal sin terminar por comercio y canal, `operator_activity` rechaza `DELETE` y todo `UPDATE` que no complete una vez el resultado, y `downgrade` y `upgrade` sin errores.
- [X] T005 [P] Crear `apps/admin-api/tests/unit/test_operator_crypto.py`: contraseñas con `scrypt`, valores de prueba de RFC 6238, tolerancia de un período, código repetido rechazado, secreto cifrado y rotación de clave, y códigos de recuperación.
- [X] T006 [P] Crear `apps/admin-api/tests/contract/test_admin_permissions.py`, que recorre todas las rutas `/admin` registradas: `401` sin sesión, `403 FORBIDDEN` con rol `read` en toda operación que modifica salvo `checkTenantHealth`, `403 SETUP_REQUIRED` con sesión `setup`, `403 INVALID_ORIGIN` sin `Origin` válido y `Cache-Control: no-store`.
- [X] T007 [P] Crear `apps/admin-api/tests/integration/test_operator_sessions.py`: vence a los 30 minutos sin actividad y a las 12 horas, `X-Background-Request: 1` no la prolonga, y desactivar o cambiar el rol tiene efecto en la solicitud siguiente.
- [X] T008 [P] Crear `apps/admin-api/tests/integration/test_operator_activity.py` con PostgreSQL real: la acción se guarda antes de ejecutarse, `503` sin ejecutar si no se puede guardar, resultado según el código de respuesta, "sin confirmar" si el proceso se corta, rechazos por permiso incluidos y ningún secreto guardado.
- [X] T009 [P] Crear `apps/admin-api/tests/unit/test_security_config.py`: la API no arranca fuera de `APP_ENV=local` con `AUTH_MODE=dev`, con una dirección `http` o sin clave de cifrado, y rechaza `AUTH_MODE=oidc`.

### Implementación

- [X] T010 Crear `apps/admin-api/src/admin_api/domain/operators.py`, `apps/admin-api/src/admin_api/domain/activity.py` y `apps/admin-api/src/admin_api/domain/channel_changes.py` según Modelo: `operators` (`email` varchar(255) único en minúsculas; `role` `admin` o `read`; `status` `active` o `disabled`), `operator_sessions` (`token_hash` char(64) único; `stage` `setup` o `active`), `operator_recovery_codes` (`code_hash` char(64) único por operador), `operator_activity` (`action` varchar(64); `outcome` `succeeded`, `accepted`, `rejected`, `failed` o nulo) y `channel_changes` (`action` `add` o `remove`; `status` `queued`, `running`, `incomplete`, `succeeded` o `cancelled`; `failed_step` varchar(32); `error_code` varchar(64)). Agregar `template_version` varchar(64) nulo a `channel_source_configs` y registrarlos en `apps/admin-api/src/admin_api/db/models.py`.
- [X] T011 Crear `apps/admin-api/src/admin_api/db/migrations/versions/0007_create_admin_panel.py` con esas tablas, sus índices, el índice único parcial de `channel_changes` donde `status` no es `succeeded` ni `cancelled`, y el trigger de `operator_activity`.
- [X] T012 [P] Crear `apps/medusa-tenant/src/migrations/Migration20260101000005.ts`: `panel_user.password_expires_at` y `panel_user.revoked_at` (timestamptz, nulos) y `merchant_profile` con una sola fila (`name` varchar(255) nulo, `updated_at`).
- [X] T013 [P] Implementar `apps/admin-api/src/admin_api/services/operators/passwords.py` (`scrypt` N=2^16, r=8, p=2, fuera del hilo principal y de a dos a la vez; contraseñas temporales de al menos 80 bits, sin caracteres que se confundan) y `apps/admin-api/src/admin_api/services/operators/totp.py` (6 dígitos, 30 segundos, secreto cifrado con Fernet y 10 códigos de recuperación), según D6.
- [X] T014 [P] Agregar a `apps/admin-api/src/admin_api/core/errors.py` los códigos de API, Acceso y Canales. Corregir `apps/admin-api/src/admin_api/core/logging.py` si algún campo nuevo (`code`, `recovery_codes`, `otpauth_uri`) no queda oculto en los registros.
- [X] T015 Implementar `apps/admin-api/src/admin_api/services/operators/sessions.py`: crear, leer, revocar y borrar sesiones según Modelo. Guarda solo el SHA-256 y actualiza `last_activity_at` como máximo una vez por minuto.
- [X] T016 Implementar `apps/admin-api/src/admin_api/services/activity.py`: guardar la acción en una transacción propia y completarla una sola vez, con una lista fija de campos aceptados.
- [X] T017 Reescribir `apps/admin-api/src/admin_api/core/security.py` y `apps/admin-api/src/admin_api/api/deps.py`: sesión por cookie, control de `Origin`, permiso por rol y registro de actividad en una sola dependencia, aplicada a todos los routers de `/admin` en `apps/admin-api/src/admin_api/main.py`. Eliminar OIDC y limitar el token de desarrollo a `APP_ENV=local`, según D4, D7 y D8. Quitar OIDC de `apps/admin-api/.env.example` y adaptar `apps/admin-api/tests/conftest.py` para que las pruebas existentes sigan pasando.
- [X] T018 [P] Crear la base visual: `apps/admin-panel/src/app/layout.tsx` y `apps/admin-panel/src/app/globals.css` con los tokens de `brand/tokens/tokens.css` y las fuentes locales; componentes de botón, campo, tabla, estado, aviso, diálogo y texto para copiar en `apps/admin-panel/src/components/`; y `apps/admin-panel/src/i18n/es-AR.json`. Estados con ícono y texto, foco visible y diálogos que retienen y devuelven el foco. Probarlos en `apps/admin-panel/tests/components.test.tsx`.
- [X] T019 Crear el cliente en `apps/admin-panel/src/lib/api/`: tipos generados desde FastAPI en `schema.d.ts`, errores por código con referencia, consulta periódica de 2 segundos que se detiene al terminar o al ocultar la pestaña y lleva `X-Background-Request: 1`. Probar en `apps/admin-panel/tests/api.test.ts` que los tipos estén al día y que cada código de `apps/admin-api/src/admin_api/core/errors.py` tenga su texto.
- [X] T020 [P] Implementar `apps/admin-panel/src/proxy.ts` con los encabezados de seguridad de Pantallas y un valor único por respuesta para los scripts.
- [X] T021 Crear `apps/admin-panel/Dockerfile` y publicar el panel: servicio `admin-panel` y variables en `infra/compose/docker-compose.yml`, y rutas en `apps/admin-api/src/admin_api/integrations/traefik.py` con `/api/admin/` y `/api/auth/` hacia la API, el resto hacia el panel, y 10 intentos de ingreso por minuto y dirección. Probar en `apps/admin-api/tests/unit/test_admin_panel_routes.py` que `/internal`, `/metrics` y la documentación no se publican, tampoco con direcciones como `/api/admin/../metrics`.

**Checkpoint**: la API exige sesión y registra cada acción; el panel vacío se abre detrás de Traefik.

---

## Fase 3: Historia de Usuario 1 — Entrar al panel de forma segura (Prioridad: P1) 🎯 MVP

**Objetivo**: cada operador entra con su cuenta y un segundo factor obligatorio.

**Prueba independiente**: crear el primer operador, entrar, configurar el segundo factor y verificar que sin
sesión, sin segundo factor o con rol de lectura no se puede cambiar nada.

### Pruebas de US1

- [X] T022 [P] [US1] Crear `apps/admin-api/tests/contract/test_operator_login.py` según Acceso: respuesta idéntica en todos los rechazos, bloqueo de 15 minutos al quinto fallo, código y código de recuperación de un solo uso, contraseña temporal vencida, y correo desconocido que no se guarda.
- [X] T023 [P] [US1] Crear `apps/admin-api/tests/contract/test_operator_setup.py`: orden de los pasos, contraseña de 12 a 128 caracteres distinta de la temporal y del correo, códigos mostrados una vez y cookie nueva al terminar.
- [X] T024 [P] [US1] Crear `apps/admin-api/tests/integration/test_operator_scripts.py`: `create-admin` se rechaza si ya hay un administrador activo, `reset-access` recupera al único administrador y cierra sus sesiones, y ambos quedan en la actividad con autor `server`.
- [X] T025 [P] [US1] Crear `apps/admin-panel/e2e/access.spec.ts` y su base en `apps/admin-panel/e2e/fixtures.ts`, contra la API con integraciones falsas: primer ingreso completo, sesión vencida con un formulario a medias, cierre de sesión y revisión con axe.

### Implementación de US1

- [X] T026 [US1] Implementar `apps/admin-api/src/admin_api/services/operators/accounts.py`: ingreso con tiempo parejo si la cuenta no existe, fallos y bloqueo, cambio de contraseña, segundo factor y restablecimiento de acceso.
- [X] T027 [US1] Crear `apps/admin-api/src/admin_api/schemas/operators.py` y `apps/admin-api/src/admin_api/api/v1/auth.py` con las seis operaciones `/auth` de API, y registrarlas en `apps/admin-api/src/admin_api/main.py`. Ingresos, fallos, bloqueos y cierres quedan en la actividad.
- [X] T028 [P] [US1] Crear `apps/admin-api/src/admin_api/scripts/operators.py` con `create-admin` y `reset-access`. La contraseña temporal se imprime una sola vez.
- [X] T029 [US1] Crear `apps/admin-panel/src/app/(auth)/login/page.tsx` y `apps/admin-panel/src/app/(auth)/setup/page.tsx`, con el QR generado en el navegador, el secreto como texto y el aviso antes de cerrar los códigos de recuperación.
- [X] T030 [US1] Crear `apps/admin-panel/src/app/(panel)/layout.tsx`: navegación, operador y rol, cierre de sesión, acciones ocultas para `read` e ingreso encima de la página cuando la sesión vence, sin perder lo escrito ni repetir la acción.

**Checkpoint**: se entra con segundo factor y nada se modifica sin permiso.

---

## Fase 4: Historia de Usuario 2 — Ver los comercios y su estado (Prioridad: P1)

**Objetivo**: encontrar un comercio y ver todo lo que importa de él.

**Prueba independiente**: con comercios en distintos estados, filtrarlos, abrir uno y comparar sus datos con
los reales.

### Pruebas de US2

- [X] T031 [P] [US2] Crear `apps/admin-api/tests/contract/test_tenant_listing.py`: filtros combinados, búsqueda con y sin acentos, caracteres `%` y `_` tomados como texto, páginas, total, canales activos y totales, y `GET /admin/plans`.
- [X] T032 [P] [US2] Crear `apps/admin-api/tests/contract/test_tenant_health.py`: comprobación permitida a `read`, resultado con componentes caídos, última salud por componente, `409` si el alta no terminó y ningún cambio en el comercio.
- [X] T033 [P] [US2] Crear `apps/admin-api/tests/contract/test_medusa_panel_users.py` con la lista de usuarios de Medusa: estados `pending`, `active` y `revoked`, sin contraseñas ni hashes; y, desde la plataforma, `503` si la instancia no responde y `409 TENANT_INSTANCE_OUTDATED` si es anterior.
- [X] T034 [P] [US2] Crear `apps/admin-panel/e2e/tenants.spec.ts`: filtros en la dirección, listado vacío, sin coincidencias, una sección caída con el resto visible y revisión con axe.

### Implementación de US2

- [X] T035 [P] [US2] Implementar `apps/admin-api/src/admin_api/services/tenants/listing.py`, que cuenta los canales en la misma consulta, y `list_plans` en `apps/admin-api/src/admin_api/integrations/keygate.py`, `apps/admin-api/src/admin_api/integrations/protocols.py` y `apps/admin-api/src/admin_api/integrations/fakes.py`.
- [X] T036 [P] [US2] Implementar `apps/admin-api/src/admin_api/services/tenants/health.py` y corregir `apps/admin-api/src/admin_api/services/provisioning/queries.py` para que lea solo la última comprobación de cada componente.
- [X] T037 [P] [US2] Crear `apps/medusa-tenant/src/lib/panel-users.ts` y el `GET` de `apps/medusa-tenant/src/api/internal/panel-users/route.ts`.
- [X] T038 [US2] Crear `apps/admin-api/src/admin_api/schemas/tenant_users.py`, `apps/admin-api/src/admin_api/services/tenants/users.py` y `apps/admin-api/src/admin_api/api/v1/admin_tenant_users.py` con la consulta de usuarios, y el método correspondiente en `apps/admin-api/src/admin_api/integrations/medusa.py`, `apps/admin-api/src/admin_api/integrations/protocols.py` y `apps/admin-api/src/admin_api/integrations/fakes.py`.
- [X] T039 [US2] Agregar listado, planes y salud a `apps/admin-api/src/admin_api/api/v1/admin_tenants.py` y `apps/admin-api/src/admin_api/schemas/tenants.py`. Quitar `panel_users` del detalle.
- [X] T040 [US2] Crear `apps/admin-panel/src/app/(panel)/tenants/page.tsx` con el listado.
- [X] T041 [US2] Crear `apps/admin-panel/src/app/(panel)/tenants/[id]/layout.tsx`, `page.tsx` (datos, canales, licencia, altas, referencias y salud), `users/page.tsx` en modo consulta y `order-states/page.tsx`, en la misma carpeta. Cada sección falla por separado.

**Checkpoint**: se encuentra y consulta cualquier comercio.

---

## Fase 5: Historia de Usuario 3 — Dar de alta un comercio y seguir su avance (Prioridad: P1)

**Objetivo**: crear, seguir, reintentar y renombrar un comercio sin herramientas técnicas.

**Prueba independiente**: completar el alta, seguir los pasos hasta `active`, provocar una falla en otra alta y
reintentarla desde el panel.

### Pruebas de US3

- [X] T042 [P] [US3] Crear `apps/admin-api/tests/contract/test_tenant_rename.py`: `409 STALE_DATA`, permitido con el comercio suspendido, identificador sin cambios, y si Medusa falla la plataforma conserva el nombre anterior y se puede repetir.
- [X] T043 [P] [US3] Crear `apps/admin-api/tests/contract/test_medusa_merchant_profile.py`: guardar el nombre, usarlo en avisos y seguimiento, y volver a `MERCHANT_NAME` si falta.
- [X] T044 [P] [US3] Ampliar `apps/admin-api/tests/integration/test_provisioning_happy_path.py` y `apps/admin-api/tests/integration/test_provisioning_failure.py`: ninguna contraseña inicial en el gestor de secretos, y repetir el paso de usuarios no los duplica.
- [X] T045 [P] [US3] Crear `apps/admin-panel/e2e/provisioning.spec.ts`: límite del plan, doble clic y corte de red con un solo comercio, avance sin recargar, fallo con reintento, cambio de nombre y revisión con axe.

### Implementación de US3

- [X] T046 [P] [US3] Crear `apps/medusa-tenant/src/lib/merchant-profile.ts` y `apps/medusa-tenant/src/api/internal/merchant-profile/route.ts`, usarlo en `apps/medusa-tenant/src/services/notifications/dispatcher.ts` y `apps/medusa-tenant/src/services/notifications/tracking.ts`, y permitir esa ruta con el comercio suspendido en `apps/medusa-tenant/src/lib/tenant-access.ts`.
- [X] T047 [US3] Implementar `apps/admin-api/src/admin_api/services/tenants/profile.py` y `PATCH /admin/tenants/{tenant_id}` en `apps/admin-api/src/admin_api/api/v1/admin_tenants.py`, con su método en `apps/admin-api/src/admin_api/integrations/medusa.py`, `apps/admin-api/src/admin_api/integrations/protocols.py` y `apps/admin-api/src/admin_api/integrations/fakes.py`. Escribe primero en Medusa.
- [X] T048 [P] [US3] Dejar de guardar las contraseñas iniciales en `apps/admin-api/src/admin_api/services/provisioning/orchestrator.py`.
- [X] T049 [P] [US3] Crear `apps/admin-panel/src/app/(panel)/tenants/new/page.tsx`: hasta 3 usuarios, límite del plan elegido y clave de idempotencia que se conserva hasta tener respuesta.
- [X] T050 [US3] Agregar a `apps/admin-panel/src/app/(panel)/tenants/[id]/page.tsx` el avance por pasos, el motivo de la falla en español, los reintentos de alta y limpieza, y el cambio de nombre con aviso de datos cambiados.

**Checkpoint**: un comercio se crea y se corrige desde el panel.

---

## Fase 6: Historia de Usuario 4 — Suspender, reactivar y cambiar de plan (Prioridad: P1)

**Objetivo**: manejar la licencia con botones, sin equivocarse de comercio.

**Prueba independiente**: suspender un comercio, reactivarlo y cambiar su plan desde el panel, y retomar una
operación incompleta.

### Pruebas de US4

- [X] T051 [P] [US4] Ampliar `apps/admin-api/tests/contract/test_plan_change.py`: `expected_plan_code` distinto del actual responde `409 STALE_DATA` sin cambiar nada.
- [X] T052 [P] [US4] Crear `apps/admin-panel/e2e/license.spec.ts`: motivo y nombre exigidos, avance, reactivación, reintento, canales sobrantes, diferencias con Keygate, acción no disponible durante un alta y revisión con axe.

### Implementación de US4

- [X] T053 [US4] Agregar `expected_plan_code` a `apps/admin-api/src/admin_api/schemas/licensing.py`, `apps/admin-api/src/admin_api/api/v1/admin_licenses.py` y `apps/admin-api/src/admin_api/services/licensing/plan_change.py`.
- [X] T054 [US4] Crear `apps/admin-panel/src/app/(panel)/tenants/[id]/license/page.tsx`: plan, uso, estado, diferencias, acciones, pasos con reintento e historial, sin la clave de licencia.

**Checkpoint**: las cuatro historias P1 funcionan y el panel ya es útil.

---

## Fase 7: Historia de Usuario 5 — Administrar los canales de un comercio (Prioridad: P2)

**Objetivo**: agregar, quitar, configurar y pausar canales sin afectar a los demás.

**Prueba independiente**: agregar un canal a un comercio activo, cargar su secreto, recibir un pedido, quitarlo
y verificar que los demás canales no se interrumpieron.

### Pruebas de US5

- [X] T055 [P] [US5] Crear `apps/admin-api/tests/contract/test_channel_changes.py` con cada fila de la tabla de aceptación de Canales, el reintento, la cancelación de un `add` incompleto y las entregas pendientes, nulas si Convoy no responde.
- [X] T056 [P] [US5] Crear `apps/admin-api/tests/integration/test_channel_changes.py`: pasos en orden, fallo en cada uno y reintento sin duplicar, comercio no activo que queda `incomplete`, retomar cambios abandonados, los demás canales sin cambios y ningún secreto restante después de quitar.
- [X] T057 [P] [US5] Crear `apps/admin-api/tests/integration/test_channel_change_concurrency.py` con PostgreSQL real: dos altas con un solo lugar libre, dos bajas que dejarían al comercio sin canales, y alta de canal junto con baja de plan.
- [X] T058 [P] [US5] Ampliar `apps/admin-api/tests/integration/test_tenant_suspension.py` y `apps/admin-api/tests/integration/test_tenant_reactivation.py`: suspender y reactivar con un canal a medio quitar termina bien.
- [X] T059 [P] [US5] Ampliar `apps/admin-api/tests/contract/test_channel_source_config.py`: `expected_configured_at`, secreto rechazado durante un `add` y corte de ruta que no espera a un alta en curso.
- [X] T060 [P] [US5] Crear `apps/admin-panel/e2e/channels.spec.ts`: agregar, copiar la dirección, cargar el secreto, desactivar, quitar con aviso de pendientes, reintentar y revisión con axe.

### Implementación de US5

- [X] T061 [P] [US5] Agregar a `apps/admin-api/src/admin_api/integrations/convoy.py`, `apps/admin-api/src/admin_api/integrations/n8n.py`, `apps/admin-api/src/admin_api/integrations/protocols.py` y `apps/admin-api/src/admin_api/integrations/fakes.py` el borrado de un solo canal, que acepta que ya no exista, y la consulta de entregas pendientes en `apps/admin-api/src/admin_api/integrations/convoy_read.py`.
- [X] T062 [US5] Implementar `apps/admin-api/src/admin_api/services/channels/changes.py`: aceptación en una transacción con la fila del comercio bloqueada, consulta, reintento y cancelación.
- [X] T063 [US5] Implementar `apps/admin-api/src/admin_api/services/channels/runner.py` con los pasos de Canales, bajo el bloqueo del comercio, reutilizando el alta de un canal de `apps/admin-api/src/admin_api/services/ingestion/reconciliation.py`. Guardar `template_version`, también en los canales existentes al reconciliar.
- [X] T064 [US5] Crear `apps/admin-api/src/admin_api/workers/channel_tasks.py` con la ejecución y la recuperación de cambios sin novedades por 2 minutos, y registrarla en `apps/admin-api/src/admin_api/workers/celery_app.py`. Pasar `sync_ingress_routes` a la cola `licensing` y montar las plantillas de n8n en `admin-license-worker`, en `infra/compose/docker-compose.yml`.
- [X] T065 [P] [US5] Ignorar en `apps/admin-api/src/admin_api/services/licensing/runner.py` las configuraciones sin fila en `tenant_channels`, según D10.
- [X] T066 [US5] Crear `apps/admin-api/src/admin_api/schemas/channel_changes.py` y `apps/admin-api/src/admin_api/api/v1/admin_channels.py`, y registrarlo en `apps/admin-api/src/admin_api/main.py`. Agregar `template_version` por canal a `apps/admin-api/src/admin_api/schemas/tenants.py` y `expected_configured_at` a `apps/admin-api/src/admin_api/services/ingestion/source_config.py` y `apps/admin-api/src/admin_api/api/v1/admin_webhooks.py`.
- [X] T067 [US5] Crear `apps/admin-panel/src/app/(panel)/tenants/[id]/channels/page.tsx` según Pantallas. El secreto se borra de la pantalla al guardarlo.

**Checkpoint**: los canales cambian sin interrumpir a los demás.

---

## Fase 8: Historia de Usuario 6 — Administrar los usuarios de un comercio (Prioridad: P2)

**Objetivo**: entregar, cambiar y revocar accesos del comercio.

**Prueba independiente**: crear usuarios hasta el límite, verificar que el cuarto se rechaza, comprobar que una
contraseña temporal funciona y revocar un usuario sin afectar al resto.

### Pruebas de US6

- [X] T068 [P] [US6] Ampliar `apps/admin-api/tests/contract/test_medusa_panel_users.py` con el resto de Medusa: recuperar un correo revocado, máximo de 3, vencimiento a los 7 días, `change-password` con la misma respuesta en todos los rechazos y revocación repetible.
- [X] T069 [P] [US6] Crear `apps/admin-api/tests/integration/test_panel_user_concurrency.py` con PostgreSQL real: dos altas simultáneas con un solo lugar libre crean un solo usuario.
- [X] T070 [P] [US6] Ampliar `apps/admin-api/tests/integration/test_order_state_transitions.py` y `apps/admin-api/tests/integration/test_merchant_notifications.py`: `403 PASSWORD_CHANGE_REQUIRED` con contraseña temporal, revocado sin permisos ni avisos, y autoría anterior conservada.
- [X] T071 [P] [US6] Crear `apps/admin-api/tests/contract/test_tenant_users.py` con las operaciones de usuarios de API: contraseña mostrada una vez y ausente de registros y actividad, `409` con el comercio suspendido y `409 STALE_DATA` al cambiar un rol.
- [X] T072 [P] [US6] Crear `apps/admin-panel/e2e/tenant-users.spec.ts`: contraseña mostrada una vez, límite, aviso al revocar al único `admin` y revisión con axe.

### Implementación de US6

- [X] T073 [US6] Completar `apps/medusa-tenant/src/lib/panel-users.ts` y las rutas de Medusa en `apps/medusa-tenant/src/api/internal/panel-users/`: crear, cambiar rol, revocar, contraseña temporal y cambio de contraseña. El límite de 3 se controla con un bloqueo de la transacción.
- [X] T074 [US6] Exigir `revoked_at` nulo y contraseña ya cambiada en `apps/medusa-tenant/src/lib/panel-actor.ts` y `apps/medusa-tenant/src/services/order-state-transitions.ts`, y `revoked_at` nulo en `apps/medusa-tenant/src/services/notifications/recipients.ts` y `apps/medusa-tenant/src/services/notifications/dispatcher.ts`.
- [X] T075 [P] [US6] Adaptar `apps/admin-api/src/admin_api/integrations/medusa.py`, `apps/admin-api/src/admin_api/integrations/protocols.py`, `apps/admin-api/src/admin_api/integrations/fakes.py` y la limpieza de `apps/admin-api/src/admin_api/services/provisioning/rollback.py`: el alta reemplaza la contraseña de los usuarios ya creados y la limpieza revoca por identificador.
- [X] T076 [US6] Completar `apps/admin-api/src/admin_api/services/tenants/users.py`, `apps/admin-api/src/admin_api/schemas/tenant_users.py` y `apps/admin-api/src/admin_api/api/v1/admin_tenant_users.py` con las operaciones de API.
- [X] T077 [US6] Agregar las acciones a `apps/admin-panel/src/app/(panel)/tenants/[id]/users/page.tsx`. La contraseña vive solo en la memoria de la pantalla y se avisa antes de cerrarla.

**Checkpoint**: los accesos se entregan y se cortan desde el panel.

---

## Fase 9: Historia de Usuario 7 — Revisar la entrada de pedidos (Prioridad: P2)

**Objetivo**: detectar problemas de ingesta antes que el comercio.

**Prueba independiente**: enviar pedidos correctos, rechazados y con un estado desconocido, y encontrarlos en el
panel.

### Pruebas de US7

- [X] T078 [P] [US7] Ampliar `apps/admin-api/tests/contract/test_admin_webhook_reads.py`: fallidas y descartadas separadas, filtro por fecha en Convoy, `truncated`, y ningún dato de compradores.
- [X] T079 [P] [US7] Ampliar `apps/admin-api/tests/unit/test_ingestion_failure_notifications.py`: el aviso de fallos de SPEC-004 sigue contando los dos resultados.
- [X] T080 [P] [US7] Crear `apps/admin-panel/e2e/ingestion.spec.ts`: período, filtros, alertas, cantidades incompletas, Convoy caído sin ceros y revisión con axe.

### Implementación de US7

- [X] T081 [US7] Separar los resultados, filtrar por fecha e informar `truncated` en `apps/admin-api/src/admin_api/integrations/convoy_read.py` y `apps/admin-api/src/admin_api/services/ingestion/delivery_queries.py`, con sus campos en `apps/admin-api/src/admin_api/schemas/ingestion.py`, según D15.
- [X] T082 [US7] Crear `apps/admin-panel/src/app/(panel)/tenants/[id]/ingestion/page.tsx`, sin mostrar `last_error`.

**Checkpoint**: los problemas de ingesta se ven sin herramientas técnicas.

---

## Fase 10: Historia de Usuario 8 — Administrar a los operadores (Prioridad: P3)

**Objetivo**: controlar quién accede y revisar qué hizo cada uno.

**Prueba independiente**: crear un operador de lectura, cambiarlo a administrador, desactivarlo e intentar
desactivar al último administrador.

### Pruebas de US8

- [X] T083 [P] [US8] Crear `apps/admin-api/tests/contract/test_admin_operators.py`: contraseña mostrada una vez, sesiones cerradas al cambiar rol, desactivar o restablecer, `409 STALE_DATA`, `409 OPERATOR_ALREADY_EXISTS` y `409 LAST_ADMIN` también sobre uno mismo.
- [X] T084 [P] [US8] Crear `apps/admin-api/tests/integration/test_last_admin.py` con PostgreSQL real: dos bajas simultáneas no dejan a la plataforma sin administradores.
- [X] T085 [P] [US8] Crear `apps/admin-api/tests/contract/test_admin_activity.py`: filtros por comercio, autor y fecha, páginas estables, estado actual de una operación `accepted` y "sin confirmar".
- [X] T086 [P] [US8] Crear `apps/admin-panel/e2e/operators.spec.ts`: alta, cambio de rol, último administrador, actividad con filtros y revisión con axe.

### Implementación de US8

- [X] T087 [US8] Completar `apps/admin-api/src/admin_api/services/operators/accounts.py` con alta, rol, estado y control del último administrador, y crear `apps/admin-api/src/admin_api/api/v1/admin_operators.py`, registrado en `apps/admin-api/src/admin_api/main.py`.
- [X] T088 [P] [US8] Agregar la consulta a `apps/admin-api/src/admin_api/services/activity.py` y crear `apps/admin-api/src/admin_api/schemas/activity.py` y `apps/admin-api/src/admin_api/api/v1/admin_activity.py`, registrado en `apps/admin-api/src/admin_api/main.py`.
- [X] T089 [P] [US8] Crear `apps/admin-panel/src/app/(panel)/operators/page.tsx`.
- [X] T090 [P] [US8] Crear `apps/admin-panel/src/app/(panel)/activity/page.tsx`.

**Checkpoint**: todas las historias funcionan por separado.

---

## Fase 11: Polish y aspectos transversales

- [X] T091 [P] Agregar a `apps/admin-api/src/admin_api/core/metrics.py` ingresos, bloqueos y cambios de canal por resultado, sin correos ni comercios, y registrarlos desde los servicios correspondientes.
- [X] T092 [P] Completar `docs/runbooks/admin-panel.md`: puesta en marcha, primer administrador, recuperación, HTTPS, rotación de la clave de cifrado, cambios de canal incompletos, actualización de los contenedores Medusa y borrado de los secretos `initial_user_password:*`. Reemplazar en los demás archivos de `docs/runbooks/` los comandos que dependían del token.
- [X] T093 [P] Actualizar `docs/TECHNICAL_DOCUMENT.md`, `SPECS.md`, `README.md`, `apps/admin-api/README.md` y `apps/medusa-tenant/README.md`, y crear `apps/admin-panel/README.md`.
- [X] T094 [P] Actualizar los contratos y modelos de `specs/001-tenant-provisioning/`, `specs/002-webhook-ingestion/`, `specs/003-order-state-management/` y `specs/005-license-suspension/` con los cambios que lista `specs/006-admin-panel/plan.md`.
- [X] T095 Crear `apps/admin-api/tests/integration/test_tenant_listing_performance.py` con 500 comercios y PostgreSQL real: cada página en menos de 2 segundos en el 95 % de los casos (SC-002).
- [X] T096 Ejecutar la sección 1 de `specs/006-admin-panel/quickstart.md` completa y construir las imágenes de `infra/compose/docker-compose.yml`; las suites de las SPEC anteriores no deben perder cobertura.
- [X] T097 Auditar secretos en `apps/admin-api/src/admin_api/services/operators/`, `apps/admin-api/src/admin_api/services/activity.py`, `apps/admin-api/src/admin_api/services/tenants/users.py` y `apps/admin-panel/src/`: contraseñas, códigos y secretos no aparecen en registros, errores, actividad ni almacenamiento del navegador (SC-007).
- [X] T098 Ejecutar las secciones 2 a 8 de `specs/006-admin-panel/quickstart.md` con los servicios reales. Medir SC-001, SC-003 y SC-006, este último con al menos 20 cambios de canal y uno durante un alta. Registrar la evidencia en `docs/runbooks/admin-panel.md`.

---

## Dependencias y orden de ejecución

```text
Setup (T001–T003) → Foundational (T004–T021) → US1 → US2 ─┬─> US3 ──> US6
                                                          ├─> US4
                                                          ├─> US5
                                                          └─> US7
                                                   US1 ───> US8
US1 a US8 → Polish
```

- **T003 es un punto de control**: puede cambiar el diseño antes de escribir el resto.
- **US2** usa el ingreso y la navegación de US1, y crea la página del comercio que amplían US3 a US7.
- **US3, US4, US5 y US7** son independientes entre sí, salvo archivos compartidos: los adaptadores de
  `apps/admin-api/src/admin_api/integrations/` y `apps/admin-panel/src/i18n/es-AR.json`.
- **US6** amplía la consulta de usuarios de US2 y toca el paso de usuarios del alta que cambia US3.
- **US8** necesita solo US1, y amplía `accounts.py`.
- **T096 a T098**: al final, en ese orden.

### Dentro de cada historia

Pruebas primero, luego servicios, rutas y pantallas.

### Ejemplos de trabajo en paralelo

- **Foundational**: T004 a T009 juntas; luego T012, T013, T014, T018 y T020.
- **US1**: T022 a T025 juntas.
- **US2**: T031 a T034 juntas; T035, T036 y T037 juntas.
- **US3**: T042 a T045 juntas; T046 junto con T048 y T049.
- **US4**: T051 y T052 juntas.
- **US5**: T055 a T060 juntas; T061 junto con T065.
- **US6**: T068 a T072 juntas; T074 junto con T075.
- **US7**: T078 a T080 juntas.
- **US8**: T083 a T086 juntas; T088, T089 y T090 juntas.
- **Polish**: T091 a T094.

---

## Estrategia de implementación

### MVP: US1 a US4

1. Completar Setup y resolver el punto de control T003.
2. Completar Foundational.
3. Completar US1 y US2: el panel ya permite entrar y consultar.
4. Completar US3 y US4: alta y licencias sin herramientas técnicas.
5. **Detenerse y validar** las secciones 2 a 4 del quickstart.

### Entrega incremental

Después del MVP: US5, US6 y US7, en ese orden, y por último US8. Antes de dar acceso a un segundo operador hace
falta US8; hasta entonces hay una sola cuenta.

---

## Notas

- No se cierra una tarea sin ejecutar su prueba o validación.
- Las tareas que piden PostgreSQL real necesitan `infra/compose/docker-compose.test.yml` y `TEST_POSTGRES_URL`.
- T003 y T098 no deben tocar los contenedores ni volúmenes que ya usa el operador.
- Desde T017 la API exige sesión fuera de `APP_ENV=local`: antes de T028 no hay forma de entrar en otro
  entorno.
