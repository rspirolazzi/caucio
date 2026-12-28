# Contrato de configuración Convoy → n8n

**Fecha**: 2026-12-23  
**Spec**: [spec.md](../spec.md)  
**Plan**: [plan.md](../plan.md)

Esta configuración se crea o reconcilia por tenant y canal. Los nombres usan el slug del tenant y
el canal; todas las operaciones son idempotentes. La API de Convoy se invoca con la API key
personal de la organización, que es solo del operador.

## Comportamiento de la API de Convoy

Comprobado con la imagen `getconvoy/convoy:latest` el 2026-12-24:

- Las listas ignoran el filtro `name`: hay que paginar y comparar el nombre.
- Las actualizaciones responden `202`. La de un source exige `name` y `type`.
- El hash del verificador debe ir en mayúsculas (`SHA256`).
- Los reintentos de una suscripción (`retry_config`, con `duration` como `"30s"`) se ignoran al crearla;
  solo se guardan al actualizarla.
- Los reintentos de una suscripción se guardan, pero la edición sin licencia no los aplica: usa siempre los del
  proyecto. `retry_count` incluye el primer intento.
- `server` solo recibe los webhooks. Los entrega y reintenta un segundo proceso, `agent` (`convoy-agent` en
  Compose). Sin él, el canal recibe `200` y el pedido nunca llega.
- Sin licencia se admiten 2 proyectos. El siguiente responde `400`.
- Los eventos se filtran con `sourceId` (`source_id` se ignora). Las entregas se filtran con `endpointId`;
  con `sourceId` responden `400`.
- Borrar algo que ya no existe responde `404`, salvo un endpoint, que responde `400`.

## Comportamiento de la API de n8n

Comprobado con n8n Community 3.7.5 el 2026-12-24:

- No hay proyectos: `GET /projects` responde `403`.
- `POST /workflows` solo acepta `name`, `nodes`, `connections` y `settings`. Con `active` responde `400`.
- Se actualiza con `PUT`; `PATCH` responde `405`.
- El filtro `name` devuelve coincidencias parciales: hay que comparar el nombre exacto.
- Un workflow publicado no se puede borrar. Hay que desactivarlo y reintentar mientras responda `409`.

## Proyecto Convoy

- Uno para todos los tenants, tipo `incoming`.
- Nombre: `platform-ingestion`. El primer alta lo crea.
- Nunca se elimina por la baja o el rollback de un tenant.
- Se crea con la API key personal y el `orgID` de la organización.
- La respuesta incluye una API key del proyecto. Se descarta: abre los datos de todos los tenants y nada la
  necesita.
- Configuración base:
  - `strategy.type = exponential`;
  - `strategy.duration = 30` (segundos);
  - `strategy.retry_count = 5` (incluye el intento inicial);
  - `signature.header = X-Convoy-Signature`;
  - `signature.versions = [{ hash: SHA256, encoding: hex }]`;
  - `replay_attacks_prevention_enabled = true`;
  - `add_event_id_trace_headers = true`.

La política de reintentos del proyecto es el valor por defecto. Cada suscripción de canal puede
sobrescribirla con el valor de `ChannelSourceProfile.retry_policy`, pero hoy no tiene efecto (ver arriba).
Los dos valores son iguales, así que el comportamiento es el esperado.

## Source HTTP

- Uno por tenant/canal.
- Nombre: `{tenant_slug}-{channel}-source`.
- Tipo: `http`.
- Verificador: `hmac` con el header, hash y encoding del perfil del canal y el secreto HMAC del
  tenant/canal. El secreto se obtiene del gestor de secretos y no se guarda en la base de
  plataforma.
- `idempotency_keys`: las ubicaciones definidas por el perfil (por ejemplo
  `request.body.event_id`). La deduplicación es por source: dos tenants pueden usar el mismo
  `event_id`.
- La respuesta entrega `uid` y `url`. La URL generada se guarda en
  `channel_source_configs.source_url` y se usa como destino del alias público; no se publica al
  canal.
- Hasta que el secreto HMAC esté configurado, el source no se considera operativo y no se publica
  la ruta pública del canal.

## Endpoint de entrega a n8n

- Uno por tenant/canal.
- Nombre: `{tenant_slug}-{channel}-endpoint`.
- `owner_id = tenant_id`.
- URL: `https://n8n.{platform_domain}/webhook/webhooks/{tenant_slug}/{channel}`.
- Secreto: un secreto generado por tenant/canal, guardado en el gestor y referenciado desde
  `channel_source_configs.endpoint_secret_ref`. Convoy lo usa para firmar la entrega a n8n; n8n lo
  verifica.
- El endpoint es la única URL de salida de la entrega de Convoy; la URL pública del canal no es el
  endpoint.

## Suscripción

- Una por tenant/canal.
- Nombre: `{tenant_slug}-{channel}-subscription`.
- `source_id` y `endpoint_id` del canal.
- Política de reintentos efectiva del canal, si se sobrescribe la del proyecto.
- No se comparten suscripciones entre canales.

## URL pública y alias Traefik

La URL generada por Convoy no contiene el slug ni el canal. La URL pública:

```text
https://webhooks.{platform_domain}/webhooks/{tenant_slug}/{channel}
```

se implementa con una ruta dinámica de Traefik que reescribe el path al del source (`source_url`) y
envía el request crudo a Convoy. La ruta se crea solo cuando la configuración está `configured`. Su
nombre y su archivo son `webhook-{tenant_slug}-{channel}` y
`webhook-{tenant_slug}-{channel}.yaml`. El administrador de rutas es el worker; las rutas se
reconstruyen desde `channel_source_configs` y se eliminan en rollback o suspensión.

## Workflow de n8n

- Una instancia para todos los tenants; un workflow por tenant y canal.
- Nombre: `{tenant_slug}-{channel}-workflow`.
- Ruta del webhook: `/webhooks/{tenant_slug}/{channel}`.
- El workflow se crea a partir de una plantilla versionada y recibe los parámetros de ruta, slug,
  canal, URL de Medusa y credenciales. La versión de la plantilla se registra en el recurso.
- Primer nodo de código: verifica que el path y los parámetros de ruta correspondan al slug y al
  canal inyectados. Un desvío devuelve `403` y no llama a Medusa.
- Verificación de Convoy: comprueba `X-Convoy-Signature` con el secreto del endpoint, en formato
  simple (hex) o avanzado `t=<unix>,v1=<hex>` con `{timestamp},{payload}`, tolerancia de 300 s y
  soporte de múltiples `v*` por rotación. Una firma inválida devuelve `400`.
- Normalización: transforma el payload del canal al modelo común y determina si el estado nativo
  tiene mapeo. No decide el estado final; Medusa valida y persiste.
- Estado desconocido: envía `status` nulo y `mapping_missing = true`. Medusa guarda `CREATED` si
  el pedido es nuevo, conserva el último estado válido si ya existe y registra la alerta.
- Llamada a Medusa: `POST http://medusa-backend-{tenant_slug}:9000/internal/orders` con el token
  interno del tenant en `X-Internal-Token`. La credencial de n8n se crea por tenant.
- Respuesta: `2xx` solo si Medusa persistió el pedido; `4xx` para validación; `5xx` para falla
  transitoria de Medusa, para que Convoy reintente. El webhook usa respuesta explícita, no
  `onReceived`.

## Perfil de canal

El perfil (`ChannelSourceProfile`) es el punto de extensión de SPEC-007. Contiene, como mínimo:

| Campo | Uso |
|---|---|
| `channel` | Canal seleccionado. |
| `verifier` | Header, hash y encoding del HMAC. |
| `idempotency_keys` | Ubicaciones del `event_id`. |
| `retry_policy` | `type`, `duration`, `retry_count` por defecto del canal. |
| `n8n_template` | Ruta de la plantilla versionada. |
| `status_map` | Mapa de estados nativos a canónicos, si aplica. |
| `required_fields` | Campos mínimos del payload, si aplica. |

El perfil no contiene secretos. El secreto HMAC se asocia por tenant/canal y se referencia desde la
configuración de source. Los perfiles reales de los seis canales se incorporan con SPEC-007; esta
funcionalidad prueba el mecanismo con un perfil de prueba.

## Reconciliación y errores

- Crear source/endpoint/suscripción es idempotente: se busca por nombre/ID y se actualiza si es
  necesario.
- Un tenant o canal existente que no tenga la configuración nueva se reconcilia con las mismas
  operaciones. La reconciliación no duplica objetos.
- La baja y el rollback eliminan los objetos del tenant por nombre exacto, también los que no quedaron
  registrados. No tocan los de otros tenants.
- Un fallo de configuración deja el canal en `pending_credentials` o `disabled`; no se publica una
  ruta que acepte tráfico sin verificación.
