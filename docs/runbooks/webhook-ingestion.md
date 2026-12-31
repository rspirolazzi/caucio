# Runbook — Ingesta de webhooks de pedidos

**Alcance:** SPEC-002. Aplica a operadores administradores y al equipo de operación del control
plane `apps/admin-api`. Rappi y PedidosYa conectados con sus claves reales usan otro camino y otra firma:
[channel-integrations.md](channel-integrations.md). Lo que sigue vale para el formato de prueba y los demás canales.

## 1. Topología

```text
Canal (firma) ──POST──> https://webhooks.{dominio}/webhooks/{slug}/{canal}
                               │ Traefik: Host + Path + replacePath
                               ▼
                     Convoy source (HMAC, idempotencia, source_url generado)
                               │ subscription con override de reintentos
                               ▼
                     n8n: /webhook/webhooks/{slug}/{canal}
                       valida slug/canal → valida firma Convoy → normaliza
                               │ credencial header del tenant
                               ▼
                     Medusa del tenant: POST /internal/orders
                               │
                               ▼
                     order + order_ingestion_alert (tenant DB)
```

- La URL pública no es la URL nativa del source de Convoy: Convoy no permite personalizar la URL del
  source. Traefik publica el alias y reescribe al path generado por Convoy.
- Convoy es la primera barrera de firma y deduplicación; n8n vuelve a validar la firma del endpoint
  antes de normalizar y antes de llamar a Medusa.
- Convoy mantiene los eventos y entregas; la plataforma no tiene un event store propio. Las lecturas
  administrativas consultan Convoy y Medusa.

## 2. Alta y configuración

1. Verificar que el tenant esté `active` y que el canal esté seleccionado.
2. Levantar el perfil `integrations` de Compose (Convoy, n8n, Traefik) y cargar
   `CONVOY_BASE_URL`, `CONVOY_PERSONAL_API_KEY`, `CONVOY_ORGANISATION_ID`, `N8N_BASE_URL`,
   `N8N_API_KEY`, `N8N_WEBHOOK_BASE_URL`, `WEBHOOKS_HOST` y `TRAEFIK_DYNAMIC_DIR`.
3. Provisionar el tenant. El worker usa el proyecto Convoy compartido `platform-ingestion` (lo crea la
   primera vez) y agrega, por canal: source HTTP, endpoint con URL de n8n, subscription y workflow de
   n8n, más una `ChannelSourceConfig` en `pending_credentials`. La credencial de n8n es una por tenant.
   Los nombres empiezan con el slug del tenant.
4. Cargar el secreto del canal en la pestaña **Canales** del [Panel Admin](admin-panel.md#canales). La API
   equivalente usa la sesión de un operador administrador; el token fijo vale solo con `APP_ENV=local`:

```http
PUT /admin/tenants/{tenant_id}/channels/{channel}/source-config
Cookie: <sesión del operador>
Origin: <ADMIN_PANEL_BASE_URL>
Content-Type: application/json

{"hmac_secret": "<secreto-entregado-por-el-canal>"}
```

El secreto se guarda en el gestor de secretos con nombre
`channel_hmac_secret:{tenant_id}:{channel}` y se aplica al source de Convoy. La API encola la
publicación de la ruta al worker (`admin_api.sync_ingress_routes`), único escritor de Traefik; la
ruta aparece cuando el worker la publica y desaparece en `disable`, suspensión o rollback. La
respuesta marca `hmac_secret_configured=true` y nunca devuelve el valor. Rotar el secreto es
idempotente: repetir el `PUT` reemplaza el valor, actualiza Convoy y borra el secreto anterior.

5. Verificar `GET .../source-config`: `status=configured`, `webhook_url` y `verifier` deben coincidir
   con el contrato del canal. Si el canal no está seleccionado, la operación devuelve 404.

### Operaciones de canal

- `POST .../source-config/disable`: marca `disabled` y retira el archivo de Traefik. Convoy conserva
  el source y los datos; no se borran.
- `POST .../source-config/enable`: exige un HMAC configurado, marca `configured` y republica la
  ruta.
- Un tenant `suspended` (SPEC-008) no debe recibir tráfico: la reconciliación de rutas elimina los
  archivos dinámicos, pero no borra recursos ni datos. La reactivación
  republica solo los canales `configured`.
- El canal debe estar seleccionado; no se crea `ChannelSourceConfig` para un canal no seleccionado.

## 3. Firma, idempotencia y reintentos

- La firma del canal se verifica en Convoy en el ingreso, antes de encolar. El perfil de prueba usa
  `X-Test-Signature`, HMAC-SHA256 hexadecimal, idempotencia `request.body.event_id` y estados de
  prueba. Los de Rappi y PedidosYa están en `services/ingestion/channel_profiles.py`, con el nombre `<canal>-v1`.
- Convoy se crea con firma de proyecto `X-Convoy-Signature`, `SHA256`, `hex` (simple o avanzada
  `t=<unix>,v1=<hex>`). El workflow valida HMAC-SHA256 del body crudo (o de
  `{timestamp},{body}` para firma avanzada) con el secreto del endpoint
  (`convoy_endpoint_secret:{channel}`), acepta múltiples `v*` por rotación y tolera ±300 segundos;
  responde 400 antes de normalizar si no coincide.
- La deduplicación funcional es por `event_id` en Convoy y por la unicidad de negocio
  `(channel, external_order_id)` en Medusa. Un evento nuevo del mismo pedido actualiza el pedido
  existente; no crea uno nuevo.
- Política por defecto: `type=exponential`, `duration=30` segundos, `retry_count=5` (incluye el
  intento inicial). El backoff esperado es 30s, 1m, 2m, 4m y 8m con jitter; la política efectiva se
  guarda en `channel_source_configs.retry_policy` y se aplica como override de la subscription.
- Un 4xx de validación de n8n/Medusa es definitivo y no se reintenta. Un 5xx o una falla de red de
  Medusa hace fallar el workflow y Convoy reintenta según la política. Al agotarse, la entrega queda
  `failed` con `attempts`, `last_error` y `event_id` consultables.
- El endpoint de Medusa es idempotente por `(channel, external_order_id)`: reintentar la misma
  entrega no duplica el pedido.

- Los sources configurados antes del 2026-12-24 contra un Convoy real no recibieron su HMAC: Convoy
  rechazaba la actualización. Repetir el `PUT .../source-config` o ejecutar
  `admin_api.reconcile_ingestion_tenants`.

## 4. Observabilidad

Endpoints administrativos:

- `GET /admin/tenants/{tenant_id}/webhook-metrics?channel=&from=&to=`: `received`, `delivered`,
  `failed`, `discarded`, `retried` y `last_error` por canal, agregados desde Convoy. Cuenta lo recibido en el
  período, aunque se haya entregado después, y sin los repetidos. `truncated` indica que solo se leyeron los 1000
  más recientes de ese canal.
- `GET /admin/tenants/{tenant_id}/webhook-deliveries?channel=&status=&event_id=&from=&to=&cursor=&limit=`:
  entregas normalizadas desde Convoy, las más recientes primero.
- `GET /admin/tenants/{tenant_id}/ingestion-alerts?channel=&resolved=&cursor=&limit=`: alertas de
  mapeo faltante leídas del Medusa del tenant.

Sin fechas, Convoy v26.11.1 solo devuelve los últimos siete días. La plataforma siempre las envía.

Los logs estructurados de la ingesta incluyen `tenant_id`, `channel`, `event_id`, `attempt` y
`correlation_id` cuando existe, y redactan tokens, HMAC, payloads completos con PII y secretos. No se
debe pegar un payload completo en un incidente; usar los IDs y el event_id.

### Alertas de mapeo faltante

Un estado desconocido produce `canonical_status=CREATED`, `status_mapping_missing=true` y una fila
en `order_ingestion_alert` con unicidad `(order_id, event_id, raw_status)`. Un evento posterior con
un estado válido actualiza el pedido y conserva el último estado canónico válido. La alerta no se
resuelve automáticamente; requiere revisión del perfil del canal. Para consultarla:

```http
GET /admin/tenants/{tenant_id}/ingestion-alerts?channel=rappi&resolved=false
```

## 5. Fallos y recuperación

1. **Webhook no llega a Convoy**: verificar DNS/hosts de `WEBHOOKS_HOST`, Traefik en el puerto 80 y
   la existencia de `webhook-{slug}-{channel}.yaml`. Si el tenant/canal no tiene ruta, revisar
   `status` (pending/disabled), el tenant (`suspended`) y la reconciliación.
2. **Convoy rechaza la firma**: revisar el header del perfil y el secreto rotado; no hay log del
   secreto. Reconfigurar con `PUT .../source-config`.
3. **n8n responde 403**: el path del webhook no coincide con slug/canal. Verificar el workflow y el
   `webhook_path` del recurso.
4. **n8n responde 400**: `X-Convoy-Signature` inválida o timestamp fuera de tolerancia. Verificar
   que el secreto del endpoint no se haya perdido, que el proyecto use firma `SHA256`/`hex`, que el
   reloj esté sincronizado y que el workflow se haya regenerado por reconciliación.
5. **n8n/Medusa 5xx**: Convoy reintenta. Si se agota, consultar entregas por `event_id` y
   `last_error`; corregir la causa y reintentar la entrega desde Convoy. El reintento no duplica el
   pedido.
6. **Medusa no disponible**: verificar el contenedor, el healthcheck y el token interno del tenant.
   El token es por tenant y se inyecta como secreto; no usar el token de otro tenant.
7. **Tenant previo (SPEC-001) sin source configs**: ejecutar
   `admin_api.reconcile_ingestion_tenants` o el task de reconciliación programado. Es idempotente:
   no duplica proyectos, workflows ni credenciales y publica rutas solo para canales `configured`.
8. **Ruta no aparece tras configurar**: el worker es el único escritor de Traefik. Verificar la
   cola `licensing`, el log `ingress_route_sync_failed`, el volumen `traefik-dynamic` en
   `admin-license-worker` y el archivo `webhook-{slug}-{channel}.yaml`. El task
   `admin_api.sync_ingress_routes` reintenta hasta 5 veces; si el canal no está `configured` o el
   tenant está `suspended`, la ruta se retira intencionalmente.
9. **Limpiar un intento fallido**: el rollback elimina la ruta dinámica, la `ChannelSourceConfig`, el
   secreto HMAC y los recursos Convoy/n8n. Si el cleanup falla, reintentar el cleanup del intento.

## 6. Reconciliación

- `admin_api.reconcile_ingestion_tenants` (beat cada hora) recorre tenants `active`, asegura
  credenciales/workflows/endpoints/sources/subscriptions y reconstruye `ChannelSourceConfig` y
  rutas. También retira rutas de tenants no activos.
- `admin_api.sync_ingress_routes` reconcilia las rutas de un tenant puntual. La atiende
  `admin-license-worker`, para no esperar detrás de un alta.
- Los canales con un cambio sin terminar no se tocan: los completa su propia tarea. Agregar y quitar canales
  está en el [runbook del panel](admin-panel.md#canales).
- La configuración no duplica: las búsquedas son por nombre de proyecto/workflow/endpoint y la
  `ChannelSourceConfig` tiene unicidad por `(tenant_id, channel)`.
- Antes de habilitar la ingesta productiva de tenants previos, ejecutar la reconciliación y
  configurar el HMAC por canal.

## 7. Seguridad

- La URL pública no tiene autenticación implícita; la autenticación es la firma HMAC del canal y,
  en la segunda capa, la firma Convoy→n8n.
- Los secretos no se guardan en la base de plataforma ni se devuelven en respuestas; solo se
  persisten referencias. Los workflows de n8n usan una credencial de header para el token interno de
  Medusa.
- Los tokens internos de Medusa son por tenant; nunca reutilizar el de otro tenant. El `401` no
  devuelve el token esperado.
- Evitar payloads completos con PII en logs, tickets e incidentes.
