---
description: "Lista de tareas para implementar licencias y suspensión de comercios"
---

# Tareas: Licencias y suspensión de comercios

**Entrada**: Documentos de diseño en `/specs/005-license-suspension/`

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
- Runtime por comercio: `apps/medusa-tenant/src/`, probado desde pytest con
  `apps/admin-api/tests/node_helpers.py`.
- "Reglas" se refiere a `specs/005-license-suspension/contracts/license-operations.md`, "API" a
  `license-admin.openapi.yaml` y "Acceso" a `medusa-access.openapi.yaml`, de la misma carpeta.

---

## Fase 1: Setup y smoke

**Propósito**: fijar versiones y confirmar lo que el diseño solo leyó en el código.

- [X] T001 Fijar `ghcr.io/tabloy/keygate:0.1.23` y `getconvoy/convoy:v26.11.1` en `infra/compose/docker-compose.yml`, en todos los servicios que hoy usan `latest` de esas imágenes.
- [X] T002 [P] En `apps/admin-api/.env.example` y `apps/admin-api/src/admin_api/core/config.py`: eliminar `KEYGATE_PLAN_ID`, agregar `KEYGATE_LICENSE_EMAIL` (correo del operador) y aclarar que `KEYGATE_API_TOKEN` necesita el permiso `admin`. Quitar su uso en `apps/admin-api/src/admin_api/integrations/factory.py`. Avisar al operador qué cambiar en su `.env`, sin editarlo. *Se adelantaron de T037 la búsqueda del plan por slug y el correo del operador, para no dejar el alta sin plan.*
- [X] T003 Probar con instancias descartables, separadas del stack del usuario, y registrar los resultados en `docs/runbooks/license-suspension.md`: (a) Convoy: un endpoint pausado descarta lo nuevo, `activate` lo recupera y una entrega fallida se reenvía; (b) n8n: desactivar y reactivar conserva la dirección del webhook y repetir la llamada no falla; (c) Medusa: un middleware global alcanza `/auth`, `/admin` e `/internal`; (d) un worker sin Docker lee el token interno de un comercio con el gestor de secretos configurado. **Punto de control**: si falla (a), revisar D4 en `specs/005-license-suspension/research.md`; si falla (b), D5; si falla (c), D6; si falla (d), D8. *Hecho: el diseño se mantiene.*

**Checkpoint**: supuestos confirmados, o diseño corregido.

---

## Fase 2: Foundational (prerrequisitos bloqueantes)

**Propósito**: datos, auditoría, bloqueo por comercio y adaptadores que usan todas las historias.

**⚠️ CRÍTICO**: ninguna historia puede comenzar hasta completar esta fase.

### Pruebas

- [X] T004 [P] Crear `apps/admin-api/tests/integration/test_license_migration.py` con PostgreSQL real: estados nuevos aceptados, una sola operación sin terminar por comercio, `UPDATE` y `DELETE` rechazados en `license_audit_log`, y `downgrade` y `upgrade` sin errores.
- [X] T005 [P] Crear `apps/admin-api/tests/unit/test_license_adapters.py` con respx: operaciones de Keygate de D1 (repetidas, revocada, inexistente, inaccesible), pausa y activación de un endpoint de Convoy leyendo antes su estado, workflows de n8n y acceso de Medusa. Ningún error incluye secretos.
- [X] T006 [P] Crear `apps/admin-api/tests/integration/test_license_locks.py` con PostgreSQL real: dos procesos del mismo comercio no corren a la vez, dos comercios sí, y el bloqueo se libera si se corta la conexión.

### Implementación

- [X] T007 Agregar `SUSPENDING` y `REACTIVATING` a `apps/admin-api/src/admin_api/domain/tenant.py` y crear `apps/admin-api/src/admin_api/domain/licensing.py` con `license_operations` (`action` `suspend` o `reactivate`; `status` `queued`, `running`, `incomplete` o `succeeded`; `reason` varchar(500)), `license_operation_steps` (`step_key` varchar(32) único por operación; `status` `pending`, `succeeded` o `failed`; `error_code` varchar(64)) y `license_audit_log` (`action` `issue`, `suspend`, `reactivate`, `change_plan` o `revoke`; `outcome` `requested`, `succeeded`, `incomplete`, `rejected` o `failed`), según `specs/005-license-suspension/data-model.md`. Registrarlos en `apps/admin-api/src/admin_api/db/models.py`.
- [X] T008 Crear `apps/admin-api/src/admin_api/db/migrations/versions/0006_create_license_operations.py`: tablas de T007, control de `tenants.status` ampliado, `tenants.max_sources` (integer, nulo, mayor o igual a 0), índice único parcial en `tenant_id` donde `status <> 'succeeded'` y trigger de solo agregado.
- [X] T009 [P] Agregar a `apps/admin-api/src/admin_api/core/errors.py` los códigos de API: `INVALID_TENANT_STATUS`, `LICENSE_OPERATION_IN_PROGRESS`, `LICENSE_OPERATION_INCOMPLETE`, `LICENSE_OPERATION_NOT_RETRYABLE`, `LICENSE_OPERATION_NOT_FOUND`, `LICENSE_REVOKED`, `PLAN_SOURCE_LIMIT_EXCEEDED`, `PLAN_NOT_FOUND`, `PLAN_LIMIT_MISSING` y `LICENSE_SERVICE_UNAVAILABLE`.
- [X] T010 [P] Crear `apps/admin-api/src/admin_api/schemas/licensing.py` con los esquemas de API; `reason` tiene de 3 a 500 caracteres sin contar los espacios de los extremos.
- [X] T011 Ampliar `apps/admin-api/src/admin_api/integrations/protocols.py` e implementar en la misma carpeta: `keygate.py` (leer licencia y planes, suspender, reactivar y cambiar plan), `convoy.py` (pausar y activar un endpoint, siempre leyendo antes su estado), `n8n.py` (desactivar y activar) y `medusa.py` (leer y cambiar el acceso). Agregar los equivalentes con fallos simulables en `fakes.py`.
- [X] T012 [P] Crear `apps/admin-api/src/admin_api/services/licensing/__init__.py` e implementar `apps/admin-api/src/admin_api/services/licensing/locks.py`: bloqueo de PostgreSQL por comercio en una conexión dedicada, sin efecto en SQLite.
- [X] T013 [P] Implementar `apps/admin-api/src/admin_api/services/licensing/audit.py`: solo agrega y acepta en `details` únicamente `from_plan`, `to_plan`, `failed_steps`, `error_code` y `excess_sources`.
- [X] T014 Agregar la cola `licensing` a `apps/admin-api/src/admin_api/workers/celery_app.py` y el servicio `admin-license-worker` a `infra/compose/docker-compose.yml`: misma imagen, solo esa cola, volumen de rutas de Traefik y sin socket de Docker. En `apps/admin-api/src/admin_api/integrations/factory.py`, el cliente de Docker no debe crearse si no se usa. Corregir también los tres problemas de Compose de `docs/runbooks/license-suspension.md`: permiso de `admin-worker` sobre el socket, dueño de `traefik-dynamic` en `apps/admin-api/Dockerfile` y volumen de rutas en `admin-fastapi`; probarlo con los contenedores reales. *Dos diferencias, probadas en los contenedores: `admin-worker` corre como `root`, porque el socket de Docker Desktop solo admite a ese usuario, y `admin-fastapi` no recibe el volumen, porque nunca escribe rutas y le alcanza con no crear el cliente de Docker.*

**Checkpoint**: la base acepta operaciones y los adaptadores funcionan con fakes.

---

## Fase 3: Historia de Usuario 1 — Suspender un comercio (Prioridad: P1) 🎯 MVP

**Objetivo**: una sola acción corta pedidos, accesos, flujos y avisos sin borrar nada.

**Prueba independiente**: con dos comercios activos, suspender uno y verificar que no recibe pedidos, no
deja entrar a nadie, no envía avisos y conserva sus datos, mientras el otro sigue igual.

### Pruebas de US1

- [X] T015 [P] [US1] Crear `apps/admin-api/tests/contract/test_license_suspend.py` según API y la tabla de aceptación de las Reglas: `202` con `Location`, `422` sin motivo, `200` si ya está suspendido, `409` en `provisioning` y `provisioning_failed`, `403` sin `platform_admin`, consulta de la operación y rechazos auditados.
- [X] T016 [P] [US1] Crear `apps/admin-api/tests/integration/test_tenant_suspension.py`: orden de los pasos, resto de los cortes aplicados si uno falla, comercio en `suspending` hasta terminar, avisos pausados al aceptar, segundo comercio intacto, canales sin cambios y licencia ya revocada tomada como cumplida.
- [X] T017 [P] [US1] Crear `apps/admin-api/tests/contract/test_medusa_access.py` con cada fila de la tabla de Acceso: sesión ya abierta, login, `X-Actor-Id`, n8n con `503`, lectura del operador, `/public` con `404`, estado ilegible con `503` y mensaje sin el motivo.
- [X] T018 [P] [US1] Ampliar `apps/admin-api/tests/integration/test_reconciliation.py`: la reconciliación no publica rutas ni activa workflows de un comercio en `suspending`, `suspended` o `reactivating`, tampoco si el estado cambia mientras ella espera el bloqueo.

### Implementación de US1

- [X] T019 [P] [US1] Crear `apps/medusa-tenant/src/migrations/Migration20260101000004.ts` con `tenant_access`: `id` booleano siempre verdadero, `suspended` no nulo y falso por defecto, `updated_at`, y su única fila.
- [X] T020 [US1] Implementar `apps/medusa-tenant/src/lib/tenant-access.ts`, `apps/medusa-tenant/src/api/internal/access/route.ts` (`GET` y `PUT` idempotentes) y el middleware global en `apps/medusa-tenant/src/api/middlewares.ts`, según Acceso. Agregar el mensaje a `apps/medusa-tenant/src/i18n/es-AR.json`.
- [X] T021 [US1] Implementar `apps/admin-api/src/admin_api/services/licensing/operations.py`: aceptación en una transacción que bloquea la fila del comercio, crea operación y pasos, cambia el estado, audita y llama a `suspend_tenant` de `apps/admin-api/src/admin_api/services/notifications/lifecycle.py`; consulta de una operación.
- [X] T022 [US1] Implementar `apps/admin-api/src/admin_api/services/licensing/runner.py`: toma el bloqueo, vuelve a leer el estado, ejecuta los pasos de suspensión de las Reglas, intenta todos y cierra como `succeeded` o `incomplete`.
- [X] T023 [US1] Crear `apps/admin-api/src/admin_api/workers/license_tasks.py` con la tarea que ejecuta una operación, y registrarla en `apps/admin-api/src/admin_api/workers/celery_app.py`.
- [X] T024 [US1] Crear `apps/admin-api/src/admin_api/api/v1/admin_licenses.py` con `POST /suspend`, `GET /license-operations/{operation_id}` y `GET /license` (estado de la licencia, `unavailable` si Keygate no responde), y registrarlo en `apps/admin-api/src/admin_api/main.py`.
- [X] T025 [US1] En `apps/admin-api/src/admin_api/services/ingestion/reconciliation.py`, tomar el bloqueo del comercio y releer su estado antes de tocar rutas o workflows; en `apps/admin-api/src/admin_api/services/ingestion/source_config.py`, rechazar cambios de canales en `suspending` y `reactivating`.

**Checkpoint**: se puede suspender un comercio y ver el resultado de cada paso.

---

## Fase 4: Historia de Usuario 2 — Reactivar un comercio (Prioridad: P1)

**Objetivo**: el comercio vuelve a operar con la misma configuración.

**Prueba independiente**: suspender y reactivar un comercio con un canal desactivado; entra un pedido sin
configurar nada y ese canal sigue desactivado.

### Pruebas de US2

- [X] T026 [P] [US2] Crear `apps/admin-api/tests/contract/test_license_reactivate.py`: `202`, `200` si ya está activo, `409 LICENSE_REVOKED`, `409` con una operación en curso o incompleta, y aceptación si Keygate no responde a la consulta previa.
- [X] T027 [P] [US2] Crear `apps/admin-api/tests/integration/test_tenant_reactivation.py`: orden inverso, corte en el primer fallo, nunca `active` con pasos pendientes ni sin `health_check`, canal desactivado sin cambios y ningún aviso de hechos ocurridos durante la suspensión.

### Implementación de US2

- [X] T028 [US2] Agregar a `apps/admin-api/src/admin_api/services/ingestion/source_config.py` una publicación de rutas explícita para la reactivación, limitada a canales `configured` y al seguimiento, porque la actual exige un comercio `active`.
- [X] T029 [US2] Ampliar `apps/admin-api/src/admin_api/services/licensing/operations.py` y `runner.py` con la reactivación: consulta previa de la licencia, pasos inversos, `health_check` y cierre en una transacción que pasa a `active`, llama a `reactivate_tenant` y audita. En `apps/admin-api/src/admin_api/services/notifications/ingestion_failures.py`, no informar las entregas que fallaron antes de la reactivación.
- [X] T030 [US2] Agregar `POST /reactivate` a `apps/admin-api/src/admin_api/api/v1/admin_licenses.py`.

**Checkpoint**: la suspensión es reversible de punta a punta.

---

## Fase 5: Historia de Usuario 3 — Límites del plan (Prioridad: P1)

**Objetivo**: ningún comercio tiene más canales habilitados que los de su plan.

**Prueba independiente**: pedir un alta `starter` con 3 canales y una `pro` con 6; las dos se rechazan sin
crear nada.

### Pruebas de US3

- [X] T031 [P] [US3] Crear `apps/admin-api/tests/contract/test_plan_limits.py` con la tabla de límites de las Reglas: alta en el límite y por encima, plan inexistente, plan sin `max_sources`, Keygate caído, habilitar un canal, guardar el secreto de uno desactivado y habilitar uno ya habilitado. Un rechazo no deja filas ni recursos.
- [X] T032 [P] [US3] Crear `apps/admin-api/tests/integration/test_license_issuing.py`: licencia del plan elegido, correo del operador y nunca el del comercio, licencia revocada no reutilizada en un reintento, `issue` y `revoke` auditados y clave ausente de registros y respuestas.
- [X] T033 [P] [US3] Crear `apps/admin-api/tests/unit/test_bootstrap_keygate_plans.py`: crea lo que falta, repetirlo no cambia nada y no modifica un límite editado.

### Implementación de US3

- [X] T034 [P] [US3] Crear `apps/admin-api/src/admin_api/scripts/__init__.py` y `apps/admin-api/src/admin_api/scripts/bootstrap_keygate_plans.py`: `plan-starter` con `max_sources` 2 y `plan-pro` con 5.
- [X] T035 [US3] Implementar `apps/admin-api/src/admin_api/services/licensing/plans.py`: plan por slug `plan-{code}`, límite vigente, último límite conocido como respaldo y conteo de canales que no están `disabled`.
- [X] T036 [US3] Validar plan y límite en `apps/admin-api/src/admin_api/services/provisioning/intake.py` antes de crear nada y guardar `max_sources`. Si se repite un alta ya aceptada con la misma clave de idempotencia, devolver el resultado guardado sin consultar Keygate.
- [X] T037 [US3] Corregir `ensure_license` en `apps/admin-api/src/admin_api/integrations/keygate.py` y su uso en `apps/admin-api/src/admin_api/services/provisioning/orchestrator.py`: ignorar las licencias revocadas (el plan y el correo ya se corrigieron en T002). Auditar `issue` ahí y `revoke` en `apps/admin-api/src/admin_api/services/provisioning/rollback.py`.
- [X] T038 [US3] Aplicar el límite en `apps/admin-api/src/admin_api/services/ingestion/source_config.py` al habilitar un canal y al guardar el secreto de uno `disabled`, con la fila del comercio bloqueada.
- [X] T039 [US3] Completar `GET /license` en `apps/admin-api/src/admin_api/api/v1/admin_licenses.py` con `max_sources` y `enabled_sources`.

**Checkpoint**: las tres historias P1 están completas.

---

## Fase 6: Historia de Usuario 4 — Cambiar de plan (Prioridad: P2)

**Objetivo**: pasar un comercio a otro plan sin cortar sus pedidos.

**Prueba independiente**: pasar de `starter` a `pro` y habilitar un tercer canal; con 4 canales, volver a
`starter` se rechaza con `excess: 2`.

### Pruebas de US4

- [X] T040 [P] [US4] Crear `apps/admin-api/tests/contract/test_plan_change.py`: suba, baja permitida, baja rechazada sin tocar canales, mismo plan, comercio suspendido que sigue suspendido, operación sin terminar, Keygate caído sin cambios y auditoría de cada caso.
- [X] T041 [P] [US4] Crear `apps/admin-api/tests/integration/test_plan_change_concurrency.py` con PostgreSQL real: habilitar un canal y bajar el plan a la vez nunca deja al comercio por encima del límite.

### Implementación de US4

- [X] T042 [US4] Implementar `apps/admin-api/src/admin_api/services/licensing/plan_change.py` según D9 de `specs/005-license-suspension/research.md`.
- [X] T043 [US4] Agregar `PUT /plan` a `apps/admin-api/src/admin_api/api/v1/admin_licenses.py`.

**Checkpoint**: el plan se cambia sin interrumpir la operación.

---

## Fase 7: Historia de Usuario 5 — Retomar y auditar (Prioridad: P2)

**Objetivo**: completar una operación a medias y ver quién hizo cada cambio.

**Prueba independiente**: suspender con n8n detenido, levantarlo, reintentar y verificar que corre solo
ese paso y que el historial muestra todo.

### Pruebas de US5

- [X] T044 [P] [US5] Crear `apps/admin-api/tests/contract/test_license_operations.py`: reintento solo de una operación `incomplete`, `409` en los demás casos, historial paginado del más nuevo al más viejo y ausencia de secretos y de textos de los servicios.
- [X] T045 [P] [US5] Crear `apps/admin-api/tests/integration/test_license_recovery.py`: reintento de los pasos pendientes más `health_check`, recuperación de una operación abandonada sin ejecutarla dos veces y suspensión y reactivación simultáneas con una sola aceptada.
- [X] T046 [P] [US5] Crear `apps/admin-api/tests/contract/test_license_mismatch.py`: estado, plan o licencia distintos en Keygate se informan sin cambiar nada, no se compara el estado durante una operación y Keygate caído responde `200`.

### Implementación de US5

- [X] T047 [US5] Agregar el reintento a `apps/admin-api/src/admin_api/services/licensing/operations.py` y `POST /license-operations/{operation_id}/retry` a `apps/admin-api/src/admin_api/api/v1/admin_licenses.py`, guardando `last_requested_by`.
- [X] T048 [US5] Agregar a `apps/admin-api/src/admin_api/workers/license_tasks.py` la tarea periódica que vuelve a encolar operaciones `queued` o `running` abandonadas, y programarla en `apps/admin-api/src/admin_api/workers/celery_app.py`.
- [X] T049 [US5] Agregar `GET /license-audit` a `apps/admin-api/src/admin_api/api/v1/admin_licenses.py`. *`mismatches` ya se calcula desde T024, porque devolverlo siempre vacío habría sido engañoso; falta su prueba completa, T046.*

**Checkpoint**: ninguna operación queda a medias sin poder retomarse.

---

## Fase 8: Polish y aspectos transversales

- [X] T050 [P] Agregar a `apps/admin-api/src/admin_api/core/metrics.py` la cantidad y duración de operaciones por acción y resultado, sin etiquetas de comercio, y registrarlas desde `apps/admin-api/src/admin_api/services/licensing/runner.py`.
- [X] T051 [P] Completar `docs/runbooks/license-suspension.md`: puesta en marcha, suspender, reactivar, reintentar, reenviar pedidos pendientes (entregas `Failure` y `Discarded`, con el endpoint ya activo), licencia revocada y diferencias con Keygate. Incluir cómo actualizar los contenedores Medusa ya creados, que necesitan la imagen nueva para poder bloquearse.
- [X] T052 [P] Actualizar `docs/TECHNICAL_DOCUMENT.md`, `SPECS.md`, `README.md`, `apps/admin-api/README.md` y `apps/medusa-tenant/README.md`.
- [X] T053 [P] Corregir `specs/002-webhook-ingestion/data-model.md`, que dice que los canales pasan a `disabled` al suspender, y agregar los estados nuevos a `specs/001-tenant-provisioning/data-model.md` y `specs/001-tenant-provisioning/contracts/`.
- [X] T054 Ejecutar la sección 1 de `specs/005-license-suspension/quickstart.md` completa y construir las imágenes de `infra/compose/docker-compose.yml`; las suites de SPEC-001 a 004 no deben perder cobertura.
- [X] T055 Auditar secretos en `apps/admin-api/src/admin_api/services/licensing/` y `apps/admin-api/src/admin_api/integrations/keygate.py`: la clave de licencia no aparece en respuestas, registros, errores ni auditoría.
- [X] T056 Ejecutar las secciones 2 a 6 de `specs/005-license-suspension/quickstart.md` con Keygate, Convoy, n8n y Medusa reales. Medir SC-001 con al menos 20 operaciones, incluida una durante un alta, y registrar la evidencia en `docs/runbooks/license-suspension.md`.

---

## Dependencias y orden de ejecución

```text
Setup (T001–T003) → Foundational (T004–T014) ─┬─> US1 ──> US2 ──> US5
                                              └─> US3 ──> US4
US1 a US5 → Polish
```

- **T003 es un punto de control**: puede cambiar el diseño antes de escribir el resto.
- **US1 y US3** son independientes, salvo dos archivos compartidos: `source_config.py` y
  `admin_licenses.py`. T039 amplía el endpoint que crea T024.
- **US2** usa la aceptación y la ejecución de US1.
- **US4** usa el conteo y los planes de US3, y `admin_licenses.py` de US1.
- **US5** retoma operaciones de US1 y US2.
- **T054 a T056**: al final, en ese orden.

### Dentro de cada historia

Pruebas primero, luego servicios, rutas e integración.

### Ejemplos de trabajo en paralelo

- **Foundational**: T004, T005 y T006 juntas; luego T009, T010 y T012.
- **US1**: T015 a T018 juntas; T019 junto con T021.
- **US2**: T026 y T027 juntas.
- **US3**: T031, T032 y T033 juntas; T034 junto con T035.
- **US4**: T040 y T041 juntas.
- **US5**: T044, T045 y T046 juntas.
- **Polish**: T050 a T053.

---

## Estrategia de implementación

### MVP: US1 y US2

1. Completar Setup y resolver el punto de control T003.
2. Completar Foundational.
3. Completar US1 y US2, porque una suspensión que no se puede revertir incumple la Constitución.
4. **Detenerse y validar** la sección 4 del quickstart.

### Entrega incremental

Después del MVP: US3, que también es P1 y corrige la emisión de licencias; luego US5 y US4. Antes de
operar con un comercio real hacen falta US3, por la clave de licencia, y US5, para retomar fallos.

---

## Notas

- No se cierra una tarea sin ejecutar su prueba o validación.
- T004, T006, T041 y parte de T045 necesitan PostgreSQL real: levantar
  `infra/compose/docker-compose.test.yml` y definir `TEST_POSTGRES_URL`.
- T003 y T056 no deben tocar los contenedores de Keygate que ya usa el operador.
