---
description: "Lista de tareas para implementar la gestión de estados del pedido"
---

# Tareas: Gestión de estados del pedido

**Entrada**: Documentos de diseño en `/specs/003-order-state-management/`

**Prerrequisitos**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/](contracts/) y [quickstart.md](quickstart.md)

**Pruebas**: se incluyen tareas de prueba porque cada historia define una prueba independiente y el
plan D12 exige TDD. Las pruebas de cada historia se escriben antes de su implementación y deben
fallar primero.

**Organización**: las tareas se agrupan por historia de usuario para que cada una se pueda
implementar, probar y validar de forma independiente.

## Formato: `[ID] [P?] [Story] Descripción`

- **[P]**: puede ejecutarse en paralelo con otras tareas; usa archivos distintos y no depende de una
  tarea incompleta.
- **[Story]**: `[US1]`, `[US2]`, `[US3]` o `[US4]`.
- Las tareas de Setup, Foundational y Polish no llevan etiqueta de historia.
- Cada descripción incluye la ruta exacta del archivo o directorio afectado.

## Convenciones de rutas

- Control plane Python: `apps/admin-api/src/admin_api/`.
- Pruebas del control plane: `apps/admin-api/tests/`.
- Runtime Medusa por tenant: `apps/medusa-tenant/`.
- Plantillas de workflows: `automation/n8n/templates/`.
- Contratos y documentación: `specs/003-order-state-management/` y `docs/`.

---

## Fase 1: Setup (Infraestructura compartida)

**Propósito**: preparar contratos, fixtures y soporte de pruebas compartido. No se recrea el
monorepo ni se agregan servicios.

- [X] T001 [P] Actualizar el contrato de alta de `specs/001-tenant-provisioning/contracts/admin-api.openapi.yaml` para agregar `order_states` opcional en `TenantCreateRequest`, con la forma `StateChange` de `specs/003-order-state-management/contracts/admin-order-states.openapi.yaml`; documentar que el worker aplica los estados custom durante el provisioning.
- [X] T002 [P] Actualizar `specs/002-webhook-ingestion/contracts/medusa-order-ingestion.openapi.yaml` con `mapping_version` en `OrderUpsertRequest`, la creación inicial en `CREATED`, la validación de transición y la respuesta `422 INVALID_STATE_TRANSITION`.
- [X] T003 [P] Agregar fixtures y fakes de catálogo/definiciones/transiciones/historial y actores `panel_user` en `apps/admin-api/tests/fakes/` y `apps/admin-api/tests/conftest.py`; extender `apps/admin-api/tests/node_helpers.py` para ejecutar el servicio TypeScript de estados y transiciones.

**Checkpoint**: contratos, fixtures y helpers listos.

---

## Fase 2: Foundational (Prerrequisitos bloqueantes)

**Propósito**: modelo, migración, servicios base y adaptadores que necesitan todas las historias.

**⚠️ CRÍTICO**: ninguna historia puede comenzar hasta completar esta fase.

- [X] T004 [P] Crear las pruebas de migración, seed de la versión 1, backfill de pedidos existentes y trigger append-only en `apps/admin-api/tests/integration/test_order_state_migration.py` (PostgreSQL 16 con testcontainers; SQLite como fallback).
- [X] T005 [P] Crear las pruebas unitarias del catálogo base y del grafo de transiciones en `apps/admin-api/tests/unit/test_order_state_catalog.py`: siete canónicos, aristas base, cierres `CANCELLED`/`FAILED`, inserción y reemplazo.
- [X] T006 Implementar `apps/medusa-tenant/src/migrations/Migration20260101000002.ts`: crear `order_state_catalog_version` (`version` PK, `base_version` nullable, `is_active` único parcial, `source` base/custom, `created_by`, `created_at`, `notes`), `order_state_definition` (`catalog_version`, `code`, `label_key`, `label`, `kind`, `is_terminal`, `sort_order`, `replaces_code`, PK compuesta), `order_state_transition` (`catalog_version`, `from_code`, `to_code`) y `order_status_history`; agregar `order.state_catalog_version` (default 1) y `order.mapping_version`; sembrar la versión 1 con los siete canónicos; backfillear pedidos existentes; crear el trigger `BEFORE UPDATE OR DELETE` del historial.
- [X] T007 [P] Implementar `apps/medusa-tenant/src/services/order-state-catalog.ts` con tipos, lectura de versión activa/por versión, definiciones y aristas, resolución de labels canónicos desde `apps/medusa-tenant/src/i18n/es-AR.json`, y validaciones de claves únicas y catálogo base.
- [X] T008 [P] Implementar `apps/medusa-tenant/src/services/order-state-transitions.ts` el constructor/validador del grafo: aristas consecutivas del flujo, cierres desde no terminales, inserción after, reemplazo de canónico intermedio o `DELIVERED` (terminal), prohibición de reemplazar `CREATED`/`CANCELLED`/`FAILED` y de cadenas.
- [X] T009 [P] Extender `apps/admin-api/src/admin_api/schemas/tenants.py` y `apps/admin-api/src/admin_api/services/provisioning/intake.py` con `order_states` opcional en `TenantCreateRequest` y su persistencia en `provisioning_attempts.request_snapshot`.
- [X] T010 [P] Extender `apps/admin-api/src/admin_api/integrations/medusa.py` con métodos internos autenticados para leer/crear catálogo, consultar historial y ejecutar transiciones; reutilizar el token interno por tenant y la resolución de instancia existente.
- [X] T011 [P] Crear el router `apps/admin-api/src/admin_api/api/v1/admin_order_states.py` y registrarlo en `apps/admin-api/src/admin_api/main.py`, con autenticación `platform_admin` y errores `Problem`; dejar los handlers de catálogo para US1/US2.
- [X] T012 [P] Crear los DTOs `apps/admin-api/src/admin_api/schemas/order_states.py` (`StateDefinition`, `StateChange`, `OrderStateCatalog`, `CatalogVersionRequest`, `CatalogVersionList`) alineados a `contracts/admin-order-states.openapi.yaml`.

**Checkpoint**: migración, servicios base, plataforma y clientes internos listos; US1 puede comenzar.

---

## Fase 3: Historia de Usuario 1 — Catálogo canónico disponible en cada tenant (Prioridad: P1) 🎯 MVP

**Objetivo**: cada tenant tiene los siete estados canónicos con labels en español, la versión 1
activa y todo pedido nuevo en `CREATED`.

**Prueba independiente**: provisionar un tenant, consultar el catálogo base y crear un pedido sin
estado explícito; debe quedar en `CREATED` con versión 1.

### Pruebas de la Historia de Usuario 1

> **NOTA: escribir primero y verificar que fallan.**

- [X] T013 [P] [US1] Test de contrato de `GET /admin/tenants/{tenant_id}/order-states` y `GET /admin/tenants/{tenant_id}/order-states/versions` en `apps/admin-api/tests/contract/test_admin_order_states.py`: versión 1, `source=base`, `active=true`, labels en español, 401/403/404.
- [X] T014 [P] [US1] Test de contrato de `GET /internal/order-states` y `GET /internal/order-states/versions` en `apps/admin-api/tests/contract/test_medusa_order_states.py`: siete estados, label keys, aristas base, token interno.
- [X] T015 [P] [US1] Test de integración de catálogo base y estado inicial en `apps/admin-api/tests/integration/test_order_state_catalog.py`: tenant nuevo con versión 1; pedido nuevo sin estado explícito en `CREATED` y `state_catalog_version=1`.

### Implementación de la Historia de Usuario 1

- [X] T016 [US1] Implementar `GET /internal/order-states` y `GET /internal/order-states/versions` en `apps/medusa-tenant/src/api/internal/order-states/route.ts` y `apps/medusa-tenant/src/api/internal/order-states/versions/route.ts`, usando `order-state-catalog.ts` y el guard `internal-auth.ts`.
- [X] T017 [US1] Implementar `GET /admin/tenants/{tenant_id}/order-states` y `GET .../order-states/versions` en `apps/admin-api/src/admin_api/api/v1/admin_order_states.py`, usando `MedusaAdapter` y los DTOs de `schemas/order_states.py`.
- [X] T018 [P] [US1] Resolver labels canónicos y `position`/`kind` en `apps/medusa-tenant/src/services/order-state-catalog.ts` a partir de `order_status` y `apps/medusa-tenant/src/i18n/es-AR.json`; el catálogo base debe devolver los labels visibles en español.
- [X] T019 [US1] Ajustar la creación de pedido en `apps/medusa-tenant/src/services/order-ingestion.ts` para que todo pedido nuevo use `canonical_status='CREATED'`, `state_catalog_version` = versión activa y el campo `mapping_version` permanezca nulo hasta la ingesta versionada de US4.

**Checkpoint**: catálogo canónico y estado inicial verificables de forma independiente.

---

## Fase 4: Historia de Usuario 2 — Estados custom aislados por tenant (Prioridad: P1)

**Objetivo**: el operador puede agregar o reemplazar estados para un tenant, con versión nueva,
labels propios, aislamiento y pinning de pedidos.

**Prueba independiente**: configurar dos tenants con estados custom distintos y verificar que cada
uno ve solo los suyos, que el `base_version` conflictúa si cambió y que los pedidos existentes
conservan su versión.

### Pruebas de la Historia de Usuario 2

- [X] T020 [P] [US2] Test de contrato de `POST /admin/tenants/{tenant_id}/order-states` en `apps/admin-api/tests/contract/test_admin_order_states.py`: crear versión custom, `base_version`, `action=add/replace`, conflicto 409, claves inválidas 409/422 y reemplazo no permitido.
- [X] T021 [P] [US2] Test de contrato de `POST /internal/order-states` en `apps/admin-api/tests/contract/test_medusa_order_states.py`: `client_request_id` idempotente, versión nueva activa, versión anterior inmutable.
- [X] T022 [P] [US2] Test de integración de estados custom en `apps/admin-api/tests/integration/test_order_state_catalog.py`: `PREPARADO` adicional, `LISTO` reemplazando `READY`, aislamiento de dos tenants, labels en español y versión de pedidos nuevos/existentes.
- [X] T023 [P] [US2] Test unitario de validaciones de catálogo custom en `apps/admin-api/tests/unit/test_order_state_catalog.py`: colisiones de clave, reemplazo de `CREATED`/`CANCELLED`/`FAILED`, cadena de reemplazos y aristas generadas.
- [X] T024 [P] [US2] Test de integración del provisioning con `order_states` en `apps/admin-api/tests/integration/test_order_state_catalog.py`: request_snapshot, paso `order_state_catalog`, idempotencia por intento y fallo que impide activar el tenant.

### Implementación de la Historia de Usuario 2

- [X] T025 [US2] Implementar `createOrderStateCatalogVersion` en `apps/medusa-tenant/src/services/order-state-catalog.ts`: validar `base_version` activa, `action=add|replace`, `after`/`replaces_code`, keys únicas, restricciones de `CREATED`/`CANCELLED`/`FAILED`/cadenas, reemplazo terminal de `DELIVERED`, insertar la versión con `source=custom`, desactivar la anterior en la misma transacción, generar aristas y soportar idempotencia por `client_request_id`.
- [X] T026 [US2] Implementar `POST /internal/order-states` en `apps/medusa-tenant/src/api/internal/order-states/route.ts`, con token interno, `CreateCatalogVersionRequest`, 201 en creación y 200 en replay idempotente.
- [X] T027 [US2] Implementar `POST /admin/tenants/{tenant_id}/order-states` en `apps/admin-api/src/admin_api/api/v1/admin_order_states.py` y el método correspondiente de `MedusaAdapter`, con `Idempotency-Key` y errores 409/422.
- [X] T028 [US2] Agregar el paso `order_state_catalog` a `apps/admin-api/src/admin_api/services/provisioning/orchestrator.py` y `steps.py` después de `medusa_bootstrap`; aplicar `request_snapshot.order_states` con idempotencia por intento y fallar el alta si el catálogo es inválido.
- [X] T029 [US2] Asegurar en `apps/medusa-tenant/src/services/order-ingestion.ts` que los pedidos nuevos tomen la versión activa del catálogo y que un cambio posterior no modifique la versión de pedidos existentes.

**Checkpoint**: custom states, versiones, aislamiento y provisioning verificables de forma independiente.

---

## Fase 5: Historia de Usuario 3 — Transiciones válidas y trazabilidad (Prioridad: P1)

**Objetivo**: solo se permiten transiciones definidas para la versión del pedido, las inválidas se
rechazan sin efectos y cada cambio queda en un historial append-only con actor y canal.

**Prueba independiente**: sobre un pedido existente, ejecutar una transición válida y una inválida;
la primera deja historial, la segunda devuelve `INVALID_STATE_TRANSITION` sin cambios; verificar
roles y el historial por pedido.

### Pruebas de la Historia de Usuario 3

- [X] T030 [P] [US3] Test de contrato de `POST /internal/orders/{order_id}/transitions` en `apps/admin-api/tests/contract/test_medusa_order_states.py`: transición válida, `INVALID_STATE_TRANSITION` 422, `idempotency_key`, actor `read` 403 y actor inexistente.
- [X] T031 [P] [US3] Test de contrato de `GET /internal/orders/{order_id}/status-history` en `apps/admin-api/tests/contract/test_medusa_order_states.py`: orden cronológico, paginación, campos de actor y versión, 404.
- [X] T032 [P] [US3] Test de integración de transiciones e historial en `apps/admin-api/tests/integration/test_order_state_transitions.py`: creación `null -> CREATED`, transición válida, inválida, mismo estado no-op, bloqueo concurrente, `read` 403 y `changed_by` usuario/sistema.
- [X] T033 [P] [US3] Test de integración de ingesta en `apps/admin-api/tests/integration/test_order_ingestion.py`: primer evento crea `CREATED` y luego transiciona; primer estado inalcanzable devuelve 422 y no crea; `mapping_missing` no cambia estado; pedido existente pinneado; backfill de historial.

### Implementación de la Historia de Usuario 3

- [X] T034 [US3] Implementar el motor de transición en `apps/medusa-tenant/src/services/order-state-transitions.ts`: cargar pedido y versión, bloquear fila con `SELECT ... FOR UPDATE`, validar la arista, no-op al mismo estado, insertar historial, actualizar `canonical_status`, idempotencia y error `INVALID_STATE_TRANSITION`.
- [X] T035 [US3] Implementar `POST /internal/orders/{order_id}/transitions` en `apps/medusa-tenant/src/api/internal/orders/[id]/transitions/route.ts`; validar actor, rol `admin`/`write` contra `panel_user`, `read` 403, canal por defecto `panel` e `idempotency_key`.
- [X] T036 [US3] Implementar `GET /internal/orders/{order_id}/status-history` en `apps/medusa-tenant/src/api/internal/orders/[id]/status-history/route.ts`, con orden cronológico, `limit` 1..200 y cursor.
- [X] T037 [US3] Integrar el motor en `apps/medusa-tenant/src/services/order-ingestion.ts`: creación en `CREATED`, entrada de creación, prevalidación de la primera transición, transición e historial en la misma transacción lógica, no-op de estado repetido, `mapping_missing` sin transición y compensación si falla la persistencia posterior al create.
- [X] T038 [US3] Actualizar `apps/medusa-tenant/src/api/internal/orders/route.ts` para traducir `INVALID_STATE_TRANSITION` a 422 con `Problem` y no devolver 500 ante una transición de negocio inválida.
- [X] T039 [US3] Extender `apps/medusa-tenant/src/lib/internal-auth.ts` (o un helper adyacente) para resolver el actor `user` en `panel_user` y aplicar la matriz `admin`/`write`/`read`; el sistema de ingesta no depende de `panel_user`.
- [X] T040 [US3] Agregar logs estructurados y campos de auditoría en `apps/medusa-tenant/src/services/order-state-transitions.ts` y las rutas internas (`tenant`/order, `channel`, `event_id`, `changed_by`, `catalog_version`), sin secretos ni payloads completos con PII.

**Checkpoint**: transiciones, historial, roles e ingesta verificables de forma independiente.

---

## Fase 6: Historia de Usuario 4 — Mapeo versionado de estados nativos a canónicos (Prioridad: P2)

**Objetivo**: la tabla de mapeo de cada canal es explícita y versionada, viaja en el payload y Medusa
conserva `raw_status`, estado canónico y `mapping_version`; un desconocido no inventa estado.

**Prueba independiente**: procesar payloads de dos canales con estados nativos distintos, verificar
el estado canónico, el `raw_status`, el `mapping_version` y que un `raw_status` desconocido conserve
el último estado válido sin agregar transición.

### Pruebas de la Historia de Usuario 4

- [X] T041 [P] [US4] Test de contrato de la parametrización de `N8nAdapter` en `apps/admin-api/tests/contract/test_n8n_state_mapping.py`: `status_map` y `mapping_version` en el workflow y el payload normalizado.
- [X] T042 [P] [US4] Test de integración del mapeo versionado en `apps/admin-api/tests/integration/test_n8n_state_mapping.py`: dos canales, `mapping_version` en el pedido, `mapping_missing` sin transición y cambio de versión de la tabla.
- [X] T043 [P] [US4] Test de regresión de mapeo en `apps/admin-api/tests/integration/test_webhook_retries.py` y `tests/unit/test_order_normalization.py`: un `raw_status` desconocido mantiene `mapping_missing` y no genera historial de estado.
- [X] T044 [P] [US4] Test de que la versión de workflow registrada en `tenant_resources.metadata` incluye la versión de la tabla de mapeo y que su cambio no reescribe pedidos existentes.

### Implementación de la Historia de Usuario 4

- [X] T045 [US4] Extender `apps/admin-api/src/admin_api/services/ingestion/channel_profiles.py` para exponer explícitamente `status_map` y la versión de tabla de mapeo (usar `profile_version` como versión contractual); dejar documentada la extensión de perfiles reales en SPEC-007.
- [X] T046 [US4] Extender `apps/admin-api/src/admin_api/integrations/n8n.py` para sustituir la tabla de mapeo y la versión en el workflow (soporte de placeholder JSON) y registrar la versión de mapeo en los metadatos del workflow.
- [X] T047 [US4] Actualizar las seis plantillas `automation/n8n/templates/*.json`: reemplazar la tabla hardcodeada del nodo `Normalize order` por la tabla inyectada y emitir `mapping_version` en el objeto `order`.
- [X] T048 [US4] Extender `apps/medusa-tenant/src/services/order-ingestion.ts` y `apps/medusa-tenant/src/api/internal/orders/route.ts` para aceptar, validar y guardar `mapping_version` en `order`; conservar la respuesta y la idempotencia de SPEC-002.
- [X] T049 [US4] Ajustar `apps/medusa-tenant/src/services/order-ingestion.ts` para que un `raw_status` desconocido no intente transición de estado y mantenga el comportamiento de alerta de SPEC-002.

**Checkpoint**: cada canal tiene una tabla de mapeo versionada y Medusa conserva la trazabilidad.

---

## Fase 7: Polish y preocupaciones transversales

**Propósito**: documentación, validación integral, seguridad, rendimiento y limpieza.

- [X] T050 [P] Actualizar `apps/medusa-tenant/README.md` con catálogo versionado, transiciones, historial, migración `0002`, roles y límites.
- [X] T051 [P] Actualizar `apps/admin-api/README.md` con `order_states` en el alta, APIs `admin_order_states`, roles y provisioning.
- [X] T052 [P] Actualizar `docs/TECHNICAL_DOCUMENT.md` y crear `docs/runbooks/order-states.md` con el flujo de estados, versiones, backfill, trigger, roles y procedimientos de fallo.
- [X] T053 [P] Actualizar `automation/n8n/templates/README.md` y los contratos de mapeo con la tabla versionada, `mapping_version` y la extensión SPEC-007.
- [X] T054 [P] Actualizar `specs/003-order-state-management/quickstart.md` y los README con los comandos y resultados finales de validación.
- [X] T055 Ejecutar `pytest -q`, `ruff check src tests`, `mypy src` y la validación OpenAPI de `specs/003-order-state-management/contracts/*.yaml`, `specs/001-tenant-provisioning/contracts/admin-api.openapi.yaml` y `specs/002-webhook-ingestion/contracts/medusa-order-ingestion.openapi.yaml` desde `apps/admin-api`.
- [X] T056 Validar `apps/medusa-tenant/src/migrations/Migration20260101000002.ts` contra PostgreSQL 16, incluyendo seed, backfill, trigger y consulta de historial; ejecutar `apps/admin-api/tests/integration/test_order_state_migration.py` con testcontainers o el SQL manual documentado.
- [X] T057 Construir `medusa-tenant:local` y `admin-api:local`, y validar `docker compose config` con `infra/compose/docker-compose.yml`.
- [X] T058 Auditar seguridad y consistencia en `apps/admin-api/src/admin_api/core/logging.py`, `apps/medusa-tenant/src/services/order-state-transitions.ts` y `apps/medusa-tenant/src/api/internal/orders/`: roles `admin`/`write`/`read`, aislamiento por tenant, inmutabilidad del historial y ausencia de secretos/tokens/PII en logs, historial y `metadata`.
- [X] T059 Ejecutar el smoke de rendimiento/escala (5 tenants, 6 canales, catálogo e historial con las metas SC-005/SC-006) según `specs/003-order-state-management/quickstart.md` y documentar resultados y límites.
- [X] T060 Limpiar temporales y secretos de prueba, revisar `git diff`, actualizar `specs/003-order-state-management/tasks.md` y `.gitignore`, y hacer el commit final.
- [ ] T061 [P] Ejecutar el quickstart real de `specs/003-order-state-management/quickstart.md` con Convoy/n8n/Medusa/Traefik si el entorno y las credenciales están disponibles; documentar la evidencia y las diferencias encontradas.

---

## Dependencias y orden de ejecución

### Dependencias de fases

- **Setup (Fase 1)**: no tiene dependencias; T001–T003 pueden ejecutarse en paralelo.
- **Foundational (Fase 2)**: depende de Setup y bloquea las cuatro historias.
- **US1 (Fase 3)**: depende de Foundational; entrega el catálogo base y el estado inicial.
- **US2 (Fase 4)**: depende de Foundational y de la base de US1; los endpoints de creación de versión necesitan el catálogo base.
- **US3 (Fase 5)**: depende de Foundational y de US1/US2 para validar transiciones de estados custom y el pinning.
- **US4 (Fase 6)**: depende de Foundational; se puede avanzar en paralelo con US2/US3 en las plantillas y el adapter, pero la integración de `mapping_version` en la ingesta se completa después de US3.
- **Polish (Fase 7)**: depende de las historias que se quieran entregar.

### Dependencias entre historias

- **US1 (P1)**: no depende de otras historias; es el MVP del catálogo.
- **US2 (P1)**: se apoya en US1; sus pruebas de aislamiento y versionado pueden ejecutarse con el catálogo base.
- **US3 (P1)**: requiere US1 y US2; puede validar transiciones canónicas y luego custom.
- **US4 (P2)**: su núcleo de mapeo es independiente, pero la prueba end-to-end del pedido requiere US3.

### Dentro de cada historia

- Las pruebas se escriben antes que la implementación y deben fallar primero.
- Modelos/migraciones antes que servicios; servicios antes que endpoints; endpoints antes de la
  integración.
- Las tareas marcadas `[P]` usan archivos distintos y no dependen de una tarea incompleta de su
  misma fase.

### Oportunidades de paralelización

- T001, T002 y T003 pueden ejecutarse en paralelo.
- En Foundational, T004, T005, T007, T008, T009, T010, T011 y T012 pueden avanzar en paralelo;
  T006 (migración) es la dependencia estructural.
- Los tests de cada historia están marcados `[P]`.
- T050–T054 son documentación en archivos distintos y pueden ejecutarse en paralelo.

---

## Estrategia de implementación

### MVP mínimo (solo US1)

1. Completar Setup y Foundational.
2. Completar US1 (catálogo canónico + estado inicial).
3. **DETENERSE Y VALIDAR** el catálogo base, los labels y el pedido inicial en `CREATED`.

### Entrega incremental

1. Setup + Foundational.
2. US1: catálogo base y estado inicial.
3. US2: estados custom, versiones y provisioning.
4. US3: transiciones, roles e historial.
5. US4: mapeo versionado.
6. Polish: documentación, validación y limpieza.

### Orden sugerido para una sola persona

T001 → T002 → T003 → T004 → T005 → T006 → T007 → T008 → T009 → T010 → T011 → T012 →
T013–T019 (US1) → T020–T029 (US2) → T030–T040 (US3) → T041–T049 (US4) → T050–T061 (Polish).

---

## Notas

- `[P]` significa archivos distintos y sin dependencia de una tarea incompleta.
- `[US1]`, `[US2]`, `[US3]` y `[US4]` mapean las tareas a las historias de [spec.md](spec.md).
- La base de plataforma no guarda el catálogo; el catálogo y el historial viven en el Medusa del
  tenant.
- Las pruebas con testcontainers/PostgreSQL se omiten si el proceso de pytest no accede al daemon de
  Docker; T056 cubre la validación manual.
- No se incluye UI de Panel Admin/Panel Usuario, APK, notificaciones, reportes ni perfiles reales de
  partners.
- No se cierra una tarea sin ejecutar su prueba o validación correspondiente; T061 es el smoke real
  opcional y no bloquea la entrega de código.
