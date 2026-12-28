# Quickstart: validación de licencias y suspensión

Guía para comprobar SPEC-008 una vez implementada. Contratos en [contracts/](contracts/), estados en
[data-model.md](data-model.md).

## Requisitos

- Docker con Compose y el `.venv` de `apps/admin-api`.
- En `apps/admin-api/.env`: `KEYGATE_API_TOKEN` con permiso `admin`, `KEYGATE_PRODUCT_ID` y
  `KEYGATE_LICENSE_EMAIL`, con un correo del operador. Quitar `KEYGATE_PLAN_ID`.

## 1. Pruebas automáticas

```bash
docker compose -p foodintegration-test -f infra/compose/docker-compose.test.yml up -d --wait
```

```bash
cd apps/admin-api
export TEST_POSTGRES_URL=postgresql://postgres:postgres_test@localhost:55433/postgres
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m ruff check src tests
.venv/Scripts/python -m mypy src
```

```bash
cd apps/medusa-tenant && npx tsc --noEmit
```

Esperado: todo pasa. Sin `TEST_POSTGRES_URL` se omiten el trigger de auditoría, el índice único y el
bloqueo por comercio. En Linux, el intérprete es `.venv/bin/python`.

## 2. Preparar los planes

```bash
docker compose --env-file apps/admin-api/.env \
  -f infra/compose/docker-compose.yml --profile integrations up --build -d
docker compose --env-file apps/admin-api/.env -f infra/compose/docker-compose.yml \
  exec admin-fastapi python -m admin_api.scripts.bootstrap_keygate_plans
```

Esperado: `plan-starter` con `max_sources` 2 y `plan-pro` con 5. Repetirlo no cambia nada. Si se modifica
un valor en Keygate, el comando no lo pisa.

## 3. Límites (historia 3)

| Prueba | Esperado |
|---|---|
| Alta `starter` con 2 canales | Se acepta; en Keygate la licencia es `plan-starter`, con el correo del operador |
| Alta `starter` con 3, `pro` con 6 | `409 PLAN_SOURCE_LIMIT_EXCEEDED`; no existe el comercio |
| Alta con plan `gold` | `422 PLAN_NOT_FOUND` |
| Alta con Keygate detenido | `503`; no existe el comercio |
| Habilitar un canal de más | `409`, también al guardar su secreto |
| Subir `max_sources` en Keygate y repetir | Se acepta sin reiniciar nada |

## 4. Suspender y reactivar (historias 1 y 2)

Con dos comercios activos, A y B, y pedidos en ambos. A tiene además un canal desactivado.

1. Guardar conteos de pedidos, usuarios e historial de A. Abrir una sesión en A.
2. `POST /admin/tenants/{A}/suspend` sin motivo: `422`. Con motivo: `202`.
3. Consultar la operación hasta `succeeded`, en menos de 1 minuto.

| Comprobación con A suspendido | Esperado |
|---|---|
| Webhook de A | `404`, sin pedido nuevo |
| Webhook de B | Entra con normalidad |
| Sesión abierta y login nuevo en A | `403 TENANT_SUSPENDED`, sin el motivo |
| Seguimiento de un pedido de A | No disponible |
| Avisos de A | No sale ninguno |
| Endpoints de A en Convoy y workflows en n8n | Pausados e inactivos; los de B, activos |
| Conteos de A | Iguales al paso 1 |
| Suspender otra vez | `200`, sin operación nueva |
| Esperar o forzar la reconciliación horaria | A sigue suspendido |

4. `POST /admin/tenants/{A}/reactivate` y esperar `succeeded`: A figura `active`, el mismo webhook entra,
   la sesión funciona, el canal desactivado sigue desactivado y no salen avisos de la suspensión.

## 5. Cambio de plan (historia 4)

| Prueba | Esperado |
|---|---|
| `starter` a `pro` mientras entran pedidos | `200`; ningún pedido perdido; se habilita un tercer canal |
| `pro` con 4 canales a `starter` | `409` con `excess: 2`; los 4 siguen activos |
| Cambio con el comercio suspendido | `200`; sigue suspendido, también en Keygate |

## 6. Fallos, concurrencia e historial (historia 5)

| Prueba | Esperado |
|---|---|
| Detener n8n y suspender | Operación `incomplete` con solo `n8n_workflows` fallido; comercio en `suspending` |
| Levantar n8n y reintentar | Corre solo ese paso; comercio `suspended` |
| Detener Convoy y reactivar | `incomplete`; el comercio no figura `active` |
| Suspender y reactivar a la vez | Una se acepta; la otra recibe `409` |
| Matar el worker en medio de una operación | Se retoma sola |
| Suspender la licencia a mano en Keygate | `mismatches: [license_status]`; el comercio sigue `active` y recibe pedidos |
| Detener Keygate | Los pedidos siguen entrando; la licencia figura `unavailable` |
| Dejar un pedido en reintento, suspender y reactivar | No se crea durante la suspensión; se entrega después o se reenvía con el runbook, una sola vez |
| Historial | Cada acción con autor, fecha, motivo y resultado, también las rechazadas |
| `UPDATE` o `DELETE` sobre `license_audit_log` | La base lo rechaza |
| Buscar la clave de licencia en registros y respuestas | Ninguna aparición |

Registrar los resultados en `docs/runbooks/license-suspension.md`.
