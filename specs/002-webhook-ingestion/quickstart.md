# Quickstart de validación — Ingesta de webhooks de pedidos

**Fecha**: 2026-12-23  
**Spec**: [spec.md](spec.md)  
**Contratos**: [contracts/webhook-ingress.md](contracts/webhook-ingress.md),
[contracts/convoy-n8n-config.md](contracts/convoy-n8n-config.md),
[contracts/admin-webhooks.openapi.yaml](contracts/admin-webhooks.openapi.yaml) y
[contracts/medusa-order-ingestion.openapi.yaml](contracts/medusa-order-ingestion.openapi.yaml)

Esta guía valida la funcionalidad una vez implementada. No contiene la implementación completa; los
pasos usan los contratos y comandos objetivo del plan. La prueba local usa el perfil de canal de
prueba; los perfiles reales de los seis canales se incorporan con SPEC-007.

## Prerrequisitos

- Linux con Docker Engine y Docker Compose.
- El stack de plataforma con `admin-api`, PostgreSQL de plataforma, PostgreSQL de tenants y Redis.
- Las dependencias globales de ingesta: Convoy, n8n y Traefik con file provider
  (para el alias público), o el perfil local de integración definido en el plan de tareas.
- La imagen `medusa-tenant:local` construida.
- Python 3.12 y `apps/admin-api/.venv` para ejecutar las pruebas del proyecto Python.
- El token fijo de desarrollo (`DEV_BEARER_TOKEN`). Solo vale con `APP_ENV=local` y `AUTH_MODE=dev`; los operadores usan
  el [Panel Admin](../006-admin-panel/quickstart.md).
- Un perfil de canal de prueba con:
  - header `X-Test-Signature`;
  - HMAC-SHA256 en hex sobre el cuerpo crudo;
  - `idempotency_keys = ["request.body.event_id"]`;
  - mapeo de estados de prueba (`created`, `in_preparation`, `ready`, `in_transit`, `delivered`,
    `cancelled`, `failed`).
- No se usan credenciales reales de Rappi, PedidosYa, Glovo, Uber Eats, Mercado Libre ni Cabify.

## Puesta en marcha

Si el stack no está levantado:

```bash
cd apps/admin-api
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
cd ../..
cp apps/admin-api/.env.example apps/admin-api/.env
# completar los CHANGE_ME, las URLs de Convoy/n8n/Traefik y el modo de integración real
# (INTEGRATIONS_MODE=sandbox o production)
docker compose --env-file apps/admin-api/.env \
  -f infra/compose/docker-compose.yml --profile integrations up --build -d
docker compose --env-file apps/admin-api/.env \
  -f infra/compose/docker-compose.yml exec admin-fastapi alembic upgrade head
```

El perfil `integrations` levanta Convoy, n8n, Traefik y sus PostgreSQL. Completar
`CONVOY_PERSONAL_API_KEY`, `CONVOY_ORGANISATION_ID`, `N8N_API_KEY` y `N8N_WEBHOOK_BASE_URL` después
del bootstrap de Convoy y de crear el API key de n8n. `WEBHOOKS_HOST` debe resolver al puerto 80 de
Traefik (agregar `127.0.0.1 webhooks.localhost` a `hosts` si se usa el valor por defecto). El
stack base de SPEC-001 sigue funcionando sin este perfil.

La API queda en `http://localhost:8000`. Para la integración con Medusa, construir la imagen si no
existe:

```bash
docker build -t medusa-tenant:local apps/medusa-tenant
```

Variables de trabajo:

```bash
export API_URL="http://localhost:8000"
export ADMIN_TOKEN="<token-de-desarrollo>"
```

El perfil de integración debe tener configurados el proyecto de Convoy, el source/endpoint del
tenant y la ruta de n8n; el provisioning de SPEC-001 más los cambios descritos en el plan los crean.

## 1. Crear un tenant y verificar sus canales

Crear un tenant con un canal (por ejemplo `rappi`) y un usuario inicial:

```bash
export IDEMPOTENCY_KEY="$(uuidgen)"
curl -sS -X POST "$API_URL/admin/tenants" \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: $IDEMPOTENCY_KEY" \
  -d '{
    "name": "Cliente Webhook Demo",
    "country_code": "AR",
    "plan_code": "starter",
    "channels": ["rappi"],
    "initial_users": [
      {"email": "admin@cliente-webhook.example", "role": "admin"}
    ]
  }'
```

Esperar a que el tenant llegue a `active`. Consultar:

```bash
curl -sS "$API_URL/admin/tenants/$TENANT_ID" \
  -H "Authorization: Bearer $ADMIN_TOKEN"
```

Resultado esperado:

- `status = active`;
- el canal `rappi` aparece en el detalle;
- `channels[].webhook_url` es
  `https://webhooks.{platform_domain}/webhooks/{tenant_slug}/rappi`;
- el canal puede estar todavía en `pending_credentials`; el alta no exige credenciales.

## 2. Configurar el secreto HMAC del canal

En el perfil local, el valor de prueba es un secreto de desarrollo (no real). Para producción se
inyecta desde el gestor de secretos. Configurar el canal mediante la API administrativa:

```bash
export CHANNEL_HMAC_SECRET="<secreto-de-prueba-no-real>"
curl -sS -X PUT \
  "$API_URL/admin/tenants/$TENANT_ID/channels/rappi/source-config" \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d "{\"hmac_secret\": \"$CHANNEL_HMAC_SECRET\"}"
```

Resultado esperado:

- `status = configured`;
- `hmac_secret_configured = true`;
- `webhook_url` permanece estable;
- el source de Convoy queda con verificador HMAC y la API encola la publicación de la ruta al
  worker; la ruta aparece cuando `admin_api.sync_ingress_routes` la escribe (reintenta si Traefik
  falla);
- la respuesta no contiene el secreto.
- `GET /admin/tenants/{tenant_id}/channels/rappi/source-config` devuelve la configuración sin el
  valor del secreto.

## 3. Enviar un webhook válido y verificar el pedido

Definir el cuerpo y firmarlo con HMAC-SHA256 en hex sobre el cuerpo crudo. El ejemplo usa el perfil
de prueba y el cuerpo normalizado de prueba:

```bash
export TENANT_SLUG="cliente-webhook-demo"
export WEBHOOK_URL="https://webhooks.{platform_domain}/webhooks/$TENANT_SLUG/rappi"
cat > /tmp/rappi-order.json <<'JSON'
{
  "event_id": "evt-rappi-0001",
  "order": {
    "external_order_id": "RAPPI-1001",
    "status": "in_preparation",
    "customer": {
      "external_id": "cust-01",
      "name": "Cliente Demo",
      "email": "cliente@example.com"
    },
    "items": [
      {
        "external_item_id": "item-01",
        "title": "Producto Demo",
        "quantity": 1,
        "unit_price": 1000,
        "total": 1000
      }
    ],
    "total": 1000,
    "currency": "ARS",
    "created_at": "2026-12-23T10:00:00Z",
    "updated_at": "2026-12-23T10:05:00Z"
  }
}
JSON
export SIGNATURE="$(openssl dgst -sha256 -hmac "$CHANNEL_HMAC_SECRET" -hex /tmp/rappi-order.json | sed 's/^.*= //')"
curl -sS -o /tmp/webhook-response.json -w '%{http_code}\n' \
  -X POST "$WEBHOOK_URL" \
  -H "Content-Type: application/json" \
  -H "X-Test-Signature: $SIGNATURE" \
  --data-binary @/tmp/rappi-order.json
```

Resultado esperado:

- Convoy acepta el evento con 2xx;
- el source deduplica por `event_id`;
- el endpoint de Convoy entrega el evento al workflow de n8n del tenant/canal;
- n8n valida slug/canal y firma de Convoy, normaliza el pedido y llama a Medusa;
- Medusa crea un pedido con:
  - `channel = rappi`;
  - `external_order_id = RAPPI-1001`;
  - `canonical_status = IN_PREPARATION`;
  - `raw_status = in_preparation`;
  - cliente, ítems, total, moneda y fechas;
- la alerta de mapeo faltante no se crea para este estado conocido.

Verificar en la base del tenant (el nombre se deriva del slug; usar el rol administrador de
`postgres-tenants` con el `.env`):

```bash
docker compose --env-file apps/admin-api/.env \
  -f infra/compose/docker-compose.yml exec -T postgres-tenants \
  psql -U postgres -d medusa_cliente_webhook_demo \
  -c "SELECT id, channel, external_order_id, canonical_status, raw_status FROM \"order\" WHERE external_order_id = 'RAPPI-1001';"
```

La consulta anterior es de diagnóstico; el Panel Usuario/Admin consume el pedido según las specs
correspondientes.

## 4. Deduplicación y actualización

### 4.1 Mismo `event_id`

Reenviar exactamente el mismo cuerpo y firma. Resultado esperado:

- Convoy responde 2xx como duplicado;
- no se crea una nueva entrega a n8n;
- no se crea un segundo pedido;
- la consulta del pedido sigue devolviendo una fila.

### 4.2 Nuevo evento para el mismo pedido

Cambiar `event_id` a `evt-rappi-0002`, cambiar `order.status` a `ready` y firmar de nuevo. Enviar al
mismo `WEBHOOK_URL`. Resultado esperado:

- el pedido existente se actualiza: `canonical_status = READY`, `raw_status = ready`;
- no se crea un segundo pedido;
- `external_updated_at` refleja el nuevo evento;
- la identidad `(channel, external_order_id)` se mantiene única.

Para probar la actualización parcial, quitar `customer` o `items` del segundo cuerpo y verificar que
los valores previos se conservan.

## 5. Rechazos y aislamiento

### 5.1 Firma inválida

Enviar el mismo cuerpo con un header de firma incorrecto. Resultado esperado:

- 4xx de Convoy;
- no llega a n8n;
- no se crea ni actualiza un pedido;
- queda registro en Convoy/observabilidad con `event_id` cuando la firma permite extraerlo.

### 5.2 Tenant o canal inexistente

Enviar a `/webhooks/no-existe/rappi` o a `/webhooks/$TENANT_SLUG/glovo`. Resultado esperado:

- 404;
- no se entrega a n8n;
- no se crea pedido.

### 5.3 Tenant suspendido

Suspender el tenant según SPEC-008 o marcar el canal `disabled` en el entorno de prueba. Resultado
esperado:

- la ruta pública se retira;
- la URL responde 404;
- no se crea pedido nuevo;
- la reactivación restaura la ruta sin reconstruir el tenant.

### 5.4 Validación del path de n8n

Invocar directamente la URL interna de n8n con un slug/canal que no corresponda al workflow (por
ejemplo cambiar el slug en el path). Resultado esperado:

- el primer nodo de n8n responde 403;
- no se llama a Medusa;
- no se crea pedido.

### 5.5 `external_order_id` ausente

Enviar un cuerpo firmado sin `external_order_id`. Resultado esperado:

- n8n devuelve 4xx y no llama a Medusa;
- Convoy registra la entrega fallida;
- no se crea pedido;
- no se genera un identificador sintético.

## 6. Mapeo faltante y alertas

Enviar un evento nuevo con `status = "estado_desconocido"` y `external_order_id = "RAPPI-2002"`.
Resultado esperado:

- el pedido nuevo se guarda con `canonical_status = CREATED`;
- `status_mapping_missing = true`;
- se crea una alerta de mapeo faltante;
- la alerta se puede consultar en:

```bash
curl -sS "$API_URL/admin/tenants/$TENANT_ID/ingestion-alerts?channel=rappi" \
  -H "Authorization: Bearer $ADMIN_TOKEN"
```

Para un pedido ya existente (`RAPPI-1001`), enviar un estado desconocido y verificar que conserva su
último `canonical_status` válido y aun así registra la alerta. Un reintento del mismo `event_id` no
duplica la alerta.

## 7. Reintentos y falla de Medusa

1. Detener temporalmente el contenedor del tenant (o hacer que la API interna de Medusa devuelva
   500 en el entorno de prueba).
2. Enviar un evento válido nuevo.
3. Resultado esperado:
   - n8n devuelve 5xx a Convoy;
   - Convoy registra la entrega fallida y reintenta con la política del canal (5 intentos, espera
     exponencial base 30 segundos);
   - el pedido no queda persistido mientras Medusa no responda.
4. Restaurar Medusa.
5. Resultado esperado:
   - el reintento de Convoy entrega el mismo evento;
   - n8n normaliza y Medusa persiste el pedido una sola vez;
   - la entrega queda exitosa y los intentos son visibles en la lectura de entregas.

Verificar en Convoy:

```bash
curl -sS "$API_URL/admin/tenants/$TENANT_ID/webhook-metrics?channel=rappi" \
  -H "Authorization: Bearer $ADMIN_TOKEN"
curl -sS "$API_URL/admin/tenants/$TENANT_ID/webhook-deliveries?channel=rappi&event_id=evt-rappi-0003" \
  -H "Authorization: Bearer $ADMIN_TOKEN"
```

Los conteos de `received`, `delivered`, `failed` y `retried` deben reflejar las entregas del
período. El detalle de una entrega fallida debe incluir `event_id`, `channel`, `attempts` y
`last_error`.

## 8. Aislamiento entre tenants

Crear un segundo tenant con el mismo canal y el mismo `external_order_id` de prueba en su propio
flujo. Enviar un evento al segundo tenant. Resultado esperado:

- el pedido se crea en la base del segundo tenant, no en la del primero;
- el primer tenant no ve ni modifica el pedido del segundo;
- un evento del segundo no llega al workflow del primero;
- el `owner_id`, el source y el endpoint de Convoy son distintos, aunque comparten el proyecto.

## 9. Pruebas automatizadas

```bash
cd apps/admin-api
source .venv/bin/activate
pytest -q
pytest -q -m contract
pytest -q -m integration
```

La suite debe cubrir como mínimo:

- configuración de Convoy (source con HMAC, endpoint por canal, suscripción y reintentos);
- perfil de canal y generación de la ruta pública;
- workflow de n8n parametrizado y validación de slug/canal;
- _upsert_ de pedidos en Medusa, unicidad `(channel, external_order_id)`, actualización y
  alertas;
- deduplicación por `event_id`, rechazo de firma inválida y validación de payload;
- reintentos y lectura de métricas/entregas;
- ausencia de secretos en respuestas y logs;
- aislamiento entre tenants.

Las pruebas de integración usan testcontainers para PostgreSQL y adaptadores falsos/HTTP con
`respx`; la prueba de humo con Convoy/n8n/Medusa reales en Compose es opcional y no forma parte del
CI regular.

## 10. Seguridad y no exposición de secretos

- Verificar que `GET` de source-config no devuelve el HMAC.
- Verificar que los logs de API, worker, n8n, Convoy y Medusa no contienen secretos ni cuerpos
  completos de pedidos.
- Verificar que `channel_source_configs.hmac_secret_ref` es una referencia y no el valor.
- Verificar que la URL pública no contiene tokens y que la firma es obligatoria.
- Verificar que el token interno de Medusa es por tenant y que la API interna rechaza un token
  ausente o de otro tenant.
- Verificar que el `.env` está ignorado y que solo `.env.example` se versiona.

## Checklist de aceptación

- [ ] Un webhook válido de un tenant activo y canal seleccionado llega solo a su workflow.
- [ ] Un tenant/canal desconocido o no seleccionado responde 404.
- [ ] Una firma inválida se rechaza antes de n8n.
- [ ] Un mismo `event_id` no produce una segunda entrega ni un segundo pedido.
- [ ] Un pedido nuevo se persiste con canal, `external_order_id`, estado canónico, `raw_status`,
      cliente, ítems, total, moneda y fechas.
- [ ] Un evento nuevo del mismo pedido lo actualiza sin crear otro.
- [ ] Un `external_order_id` ausente se rechaza sin generar un ID sintético.
- [ ] Un estado nativo desconocido deja `CREATED` en un pedido nuevo, conserva el estado de uno
      existente y registra una alerta.
- [ ] Los reintentos de Convoy se agotan y el fallo queda visible.
- [ ] Las métricas `received`/`delivered`/`failed`/`retried` y las entregas fallidas se consultan
      por tenant y canal.
- [ ] No se filtran secretos ni payloads completos con PII en logs ni respuestas.
- [ ] El panel y la APK no forman parte de esta validación.

## Fuera de alcance de esta guía

La UI del Panel Admin (SPEC-005), el Panel Usuario (SPEC-006), los contratos y perfiles reales de
cada canal (SPEC-007), la suspensión/licenciamiento (SPEC-008), los reportes (SPEC-009), las
notificaciones (SPEC-004), los estados custom (SPEC-003) y la compilación de APK no se validan en
esta funcionalidad.
