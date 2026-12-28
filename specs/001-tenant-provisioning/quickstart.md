# Quickstart de validación — Alta de tenant (provisioning)

**Fecha**: 2026-12-22
**Spec**: [spec.md](spec.md)
**Contratos**: [contracts/admin-api.openapi.yaml](contracts/admin-api.openapi.yaml) y
[contracts/provisioning-adapters.md](contracts/provisioning-adapters.md)

Esta guía describe cómo validar la funcionalidad una vez implementada. No contiene la implementación
completa: los pasos usan los comandos y contratos objetivo del plan. En modo local se pueden usar
adaptadores falsos; la prueba real con Keygate, Convoy, n8n y Medusa requiere sus endpoints y
credenciales en `.env`.

## Prerrequisitos

- Linux con Docker Engine y Docker Compose.
- Python 3.12 para el desarrollo del proyecto `admin-api`.
- Acceso de lectura/escritura al checkout del repositorio.
- El token fijo de desarrollo (`DEV_BEARER_TOKEN`). Solo vale con `APP_ENV=local` y `AUTH_MODE=dev`; los operadores usan
  el [Panel Admin](../006-admin-panel/quickstart.md).
- Para el modo sandbox: URLs y credenciales de los servicios globales; para el modo fake no se
  requieren credenciales de partners.

No se usan credenciales reales de canales en esta funcionalidad. La compilación de APK y el Panel
Admin (Next.js) no forman parte de esta prueba.

## Puesta en marcha local

1. Crear el entorno virtual del proyecto Python (no se versiona):

```bash
cd apps/admin-api
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
cd ../..
```

2. Preparar la configuración local a partir del ejemplo versionado:

```bash
cp apps/admin-api/.env.example apps/admin-api/.env
```

Completar las variables locales sin commitear el `.env`. Las claves esperadas incluyen las de la
base de plataforma, el servidor de tenants, Redis, autenticación del operador, endpoints de los
servicios globales, almacenamiento de secretos y parámetros de healthchecks. El `.env.example` debe
documentar todas las claves con placeholders no sensibles.

3. Levantar el stack con Docker (cumple la regla de contenedores del proyecto):

```bash
docker compose --env-file apps/admin-api/.env \
  -f infra/compose/docker-compose.yml up --build -d
```

El compose lee los valores de interpolación (contraseñas de las bases y usuarios) desde
`apps/admin-api/.env`; por eso se pasa `--env-file`. Levanta la API, el worker, PostgreSQL de
plataforma, PostgreSQL de tenants y Redis. En la versión local Medusa usa `postgres-tenants`
directamente; producción debe configurar PgBouncer en modo `session` y apuntar las variables de
`TENANT_DB_PGBOUNCER_*` al servicio correspondiente.

4. Aplicar las migraciones de la base de plataforma y verificar el estado:

```bash
docker compose --env-file apps/admin-api/.env \
  -f infra/compose/docker-compose.yml exec admin-fastapi alembic upgrade head
docker compose --env-file apps/admin-api/.env -f infra/compose/docker-compose.yml ps
```

La API queda disponible en `http://localhost:8000`. La API debe figurar `healthy` y el worker
`running`. Para la integración real con Medusa, construir antes la imagen del runtime:
`docker build -t medusa-tenant:local apps/medusa-tenant`. El perfil local puede usar adaptadores
falsos para los servicios globales.

Si se prefiere ejecutar la API fuera de Docker para desarrollo, usar el `.venv` creado en el paso 1
y arrancar los procesos de API y worker por separado; los servicios de PostgreSQL y Redis siguen
levantados con el compose y las URLs del `.env` deben apuntar a `localhost`. La suite de pruebas del
proyecto usa SQLite y adaptadores falsos, por lo que no necesita el stack de Docker completo.

## Autenticación del operador

Los operadores entran con su cuenta en el Panel Admin (SPEC-005). Para esta guía, con `APP_ENV=local` y
`AUTH_MODE=dev`, la API acepta también `Authorization: Bearer` con el `DEV_BEARER_TOKEN` del `.env`. Fuera de
`local` ese token no existe. El quickstart asume que `ADMIN_TOKEN` está definido en la
sesión:

```bash
export ADMIN_TOKEN="<token-de-desarrollo>"
export API_URL="http://localhost:8000"
```

Un request sin token debe fallar con `401`; un token sin el permiso debe fallar con `403`.

## Escenarios de validación

### 1. Alta exitosa y activación

Generar un `Idempotency-Key` y crear un tenant con canales y un usuario inicial:

```bash
export IDEMPOTENCY_KEY="$(uuidgen)"
curl -sS -X POST "$API_URL/admin/tenants" \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: $IDEMPOTENCY_KEY" \
  -d '{
    "name": "Cliente Demo",
    "country_code": "AR",
    "plan_code": "starter",
    "channels": ["rappi", "pedidosya"],
    "initial_users": [
      {"email": "admin@cliente-demo.example", "role": "admin"}
    ]
  }'
```

Resultado esperado: `201` en menos de 5 segundos, con `tenant_id`, `slug`, `status = provisioning`
y `current_attempt.attempt_id`. Luego consultar:

```bash
curl -sS "$API_URL/admin/tenants/$TENANT_ID" \
  -H "Authorization: Bearer $ADMIN_TOKEN"
```

En modo fake el intento debe completar y el tenant pasar a `active`. Verificar en la respuesta:

- Los canales seleccionados existen con su estado de credenciales.
- `component_references` contiene las referencias cruzadas.
- `health` informa componentes sanos.
- La licencia y los usuarios iniciales figuran como recursos; ninguna contraseña aparece en la
  respuesta.

### 2. Idempotencia del alta

Repetir exactamente el mismo request con el mismo `Idempotency-Key` y el mismo payload. Resultado
esperado: el mismo `tenant_id` y el mismo intento; no se crea un segundo tenant ni recursos
duplicados. Repetir la clave con otro payload debe devolver `409` con `IDEMPOTENCY_KEY_REUSED`.

### 3. Validaciones de entrada

Probar los siguientes casos:

- `channels: []` o ausente: `422` con `VALIDATION_ERROR`.
- Cuatro usuarios iniciales: `422` con `MAX_INITIAL_USERS_EXCEEDED`.
- Rol fuera de `admin`, `write` o `read`: `422`.
- Mismo `name` en dos altas: el slug derivado colisiona y la segunda devuelve
  `409 TENANT_SLUG_CONFLICT`.
- País fuera de `AR`, `CL`, `PE` o `BO`: `422`.

### 4. Selección de canales

Crear un tenant con un subconjunto de canales y otro con un subconjunto distinto. Verificar que cada
tenant solo tiene fuentes, workflows y canales seleccionados; los canales no seleccionados no
aparecen en el detalle. Un canal seleccionado sin credenciales debe quedar
`pending_credentials` y no bloquear la activación.

### 5. Fallo de un paso y rollback en segundo plano

En el perfil fake, activar una falla inyectada en un paso (por ejemplo, el paso de Convoy) y crear
un tenant. Resultado esperado:

- El tenant pasa a `provisioning_failed` sin esperar a que termine la limpieza.
- El intento tiene `failed_step` y `cleanup_status` `pending` o `running`.
- Al consultar el detalle, la limpieza aparece en curso y luego `succeeded`.
- Los recursos creados en ese intento quedan eliminados o marcados como `deleted`; no hay recursos
  huérfanos.
- La respuesta de error y los logs no contienen secretos.

### 6. Reintento manual después de la limpieza

Con el tenant en `provisioning_failed` y la limpieza en `succeeded`, crear un intento nuevo:

```bash
curl -sS -X POST "$API_URL/admin/tenants/$TENANT_ID/provisioning-attempts" \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Idempotency-Key: $(uuidgen)"
```

Resultado esperado: `201` con un `attempt_id` nuevo, sin duplicar recursos, y el tenant vuelve a
`provisioning`. Al completarse, debe pasar a `active`. Si se intenta antes de terminar la limpieza,
la respuesta debe ser `409` con un código que indique limpieza en curso o pendiente.

### 7. Reintento de limpieza

En el perfil fake, provocar un fallo de limpieza. Verificar que el intento queda con
`cleanup_status = failed` y que el reintento:

```bash
curl -sS -X POST \
  "$API_URL/admin/tenants/$TENANT_ID/provisioning-attempts/$ATTEMPT_ID/cleanup-retries" \
  -H "Authorization: Bearer $ADMIN_TOKEN"
```

devuelve `202` y completa la liberación sin crear recursos nuevos. Un segundo reintento mientras la
limpieza ya está en curso debe devolver `409`.

### 8. Seguridad y no exposición de secretos

- Revisar los logs de API y worker: no deben aparecer contraseñas de base, JWT/cookie secrets,
  claves de licencia ni contraseñas temporales.
- Verificar en la base de plataforma que las tablas de secretos contienen referencias, no valores.
- Confirmar que `.env` está ignorado por git y que solo `.env.example` está versionado.
- Confirmar que el contenedor de la API no tiene acceso al socket de Docker y que el worker sí.
- Confirmar que la imagen Docker del control plane no contiene el `.venv` local.

### 9. Pruebas automatizadas

```bash
cd apps/admin-api
source .venv/bin/activate
pytest -q
pytest -q -m contract
pytest -q -m integration
```

La suite debe cubrir como mínimo el pipeline feliz, los conflictos de validación y duplicado, la
idempotencia, el fallo con rollback en segundo plano, el reintento de limpieza, el reintento del
alta y la ausencia de secretos en logs y errores.

## Modos de integración

| Modo | Uso | Servicios externos |
|---|---|---|
| `fake` | Desarrollo y CI | Adaptadores falsos; PostgreSQL y Redis reales. |
| `sandbox` | Validación con tus credenciales de partner | Keygate, Convoy, n8n y Medusa en sandbox/local. |
| `production` | Operación real | Servicios globales reales y Docker secrets. |

Los modos se seleccionan por variables de entorno. No se versiona ningún valor real. La prueba de
integración real con Medusa es opcional y puede ejecutarse como smoke test fuera del CI regular.

## Checklist de aceptación

- [ ] El alta responde en menos de 5 segundos con tenant y estado `provisioning`.
- [ ] Un alta válida llega a `active` solo después de superar los healthchecks.
- [ ] Un fallo deja `provisioning_failed` y una limpieza trazable.
- [ ] El reintento no duplica recursos y puede volver a `active`.
- [ ] Los canales no seleccionados no se provisionan.
- [ ] Los secretos no aparecen en logs, respuestas de error ni base de plataforma.
- [ ] Los endpoints rechazan solicitudes sin autenticación o sin permiso.
- [ ] El `.venv` local existe en desarrollo y no se versiona; los contenedores no lo copian.
- [ ] La compilación de APK no se ejecuta en esta validación.

## Fuera de alcance de esta guía

La UI del Panel Admin (SPEC-005), el Panel Usuario (Expo), la carga de credenciales de canales, la
suspensión por impago, los estados custom y la compilación de APK no se validan en esta
funcionalidad.
