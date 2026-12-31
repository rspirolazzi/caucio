# Plantillas de n8n para ingesta de pedidos

Esta carpeta contiene una plantilla de prueba por canal (`pedidosya.json`, `rappi.json`,
`mercado_libre.json`, `glovo.json`, `uber_eats.json`, `cabify.json`) y las de los formatos reales
(`rappi-v1.json`, `pedidosya-v1.json`), que se usan al conectar el canal. El `N8nAdapter` crea un
workflow por tenant/canal en la instancia compartida de n8n, sustituye los placeholders y activa el
workflow. El hash del contenido original, con su traductor si lo tiene, se registra como
`template_version` en el recurso del workflow.

## Pipeline

1. **Webhook** (`POST /webhook/webhooks/{slug}/{channel}`) con `responseMode=responseNode` y
   `rawBody=true`.
2. **Validate tenant**: compara el path con `__TENANT_SLUG__`/`__CHANNEL__` y devuelve
   `path_valid`. Un path desalineado responde `403`. Conserva el archivo binario del Webhook, que
   tiene el body original.
3. **Verify Convoy signature**: calcula HMAC-SHA256 del body original, sin los espacios que están
   fuera de los textos (así lo firma Convoy), con el secreto del endpoint. Nunca se rearma el JSON:
   cambiaría números como `184.10`. Lo compara en tiempo constante con `X-Convoy-Signature`. Acepta firma simple (hex, opcionalmente
   con prefijo `sha256=`/`v1=`) y firma avanzada `t=<unix>,v1=<hex>` (concatenación
   `{timestamp},{payload}`, múltiples `v*` por rotación y tolerancia de 300 segundos). Una firma
   inválida responde `400` antes de normalizar o llamar a Medusa. El proyecto Convoy se crea con
   `signature.header=X-Convoy-Signature`, `hash=SHA256`, `encoding=hex`.
4. **Normalize order**: mapea el payload del canal al modelo común, aplica el `status_map`, marca
   `mapping_missing` si el estado no está mapeado y rechaza eventos sin `event_id` o
   `external_order_id` con `422`.
5. **Upsert Medusa**: `POST (__MEDUSA_BASE_URL__)/internal/orders` con la credencial de header del
   tenant. El token interno de Medusa no se incluye en el JSON. El nodo usa
   `onError=continueErrorOutput` y la salida de error responde 500 para que Convoy reintente.
6. **Respond success / 500**: devuelve la respuesta de Medusa en el camino feliz. El nodo HTTP usa
   `onError=continueErrorOutput`; la salida de error responde 500 explícitamente para que Convoy
   reintente. Los rechazos de validación son respuestas explícitas 4xx y no se reintentan.

## Placeholders

| Placeholder | Valor |
| --- | --- |
| `__TENANT_SLUG__` | slug del tenant |
| `__CHANNEL__` | canal |
| `__WEBHOOK_PATH__` | `webhooks/{slug}/{channel}` |
| `__MEDUSA_BASE_URL__` | `http://medusa-backend-{slug}:9000` |
| `__MEDUSA_CREDENTIAL_ID__` | ID de la credencial `httpHeaderAuth` del tenant |
| `__CONVOY_ENDPOINT_SECRET__` | secreto del endpoint Convoy del tenant/canal |
| `__TRANSLATOR__` | contenido de `../channels/{canal}/normalize.js` (solo formatos reales) |
| `__CONNECTION__` | local, cadena, moneda y minutos para responder (solo formatos reales) |

## Formatos reales

Cambian dos nodos de la plantilla de prueba:

- **Normalize order** lleva el traductor del canal, que está en `automation/n8n/channels/{canal}/normalize.js` para poder
  probarlo sin n8n. Sus ejemplos están en `fixtures/`. Pruebas:
  `node --test automation/n8n/channels/channels.test.js`.
- En PedidosYa, el rechazo de un pedido de otro local o cadena responde `403` en lugar de `422`. En Rappi eso lo decide antes
  `channel-gateway`.

El worker necesita las dos carpetas, `templates` y `channels`, una al lado de la otra.

El secreto del endpoint Convoy se sustituye en el workflow del tenant en n8n; no se guarda en la
base de plataforma, logs ni respuestas de la API administrativa. El token interno de Medusa se
gestiona como credencial de n8n (`medusa-{slug}`) y el workflow solo referencia su ID.

## Dependencia de `crypto` en n8n

El nodo `Verify Convoy signature` usa `require("crypto")`. n8n restringe `require` en el Code node;
el stack de Compose habilita `NODE_FUNCTION_ALLOW_BUILTIN=crypto` y
`N8N_RUNNERS_ALLOWED_BUILT_IN_MODULES=crypto`. En una instalación propia hay que aplicar esas
variables al proceso de n8n y, si se usan task runners, al runner. Si la política de la instalación
no permite habilitar `crypto`, se debe reemplazar la verificación por un nodo Crypto/HTTP equivalente
antes de habilitar el canal.

## Perfil de prueba

El `ChannelSourceProfile` de prueba, el de todo canal sin conectar, usa:

- header `X-Test-Signature`;
- HMAC-SHA256 en hexadecimal;
- idempotencia por `request.body.event_id`;
- estados `created`, `in_preparation`, `ready`, `in_transit`, `delivered`, `cancelled`, `failed`;
- reintentos `exponential`, `duration=30`, `retry_count=5`;
- firma de Convoy `X-Convoy-Signature` con hash `SHA256` y encoding `hex` (simple o avanzada).

Rappi y PedidosYa tienen además su formato real en `services/ingestion/channel_profiles.py`. Los otros
cuatro canales solo tienen el de prueba.

## Convenciones de versión

- El hash SHA-256 del contenido de la plantilla (12 caracteres) es la versión que se guarda en el
  workflow y en `tenant_resources.metadata`.
- Un cambio de plantilla debe acompañarse de una prueba de contrato de normalización y de una
  reconciliación de workflows existentes.
- No se editan workflows de n8n desde el runtime Medusa.

## Mapeo versionado (SPEC-003)

El nodo `Normalize order` usa la tabla inyectada por `N8nAdapter` (`__STATUS_MAP__`) y emite
`mapping_version` (`__MAPPING_VERSION__`) en el pedido normalizado. La tabla y su versión provienen
de `ChannelSourceProfile` (`status_map` y `profile_version`); los workflows no tienen una tabla
hardcodeada por tenant. Un cambio de versión se refleja en una nueva versión del workflow y no
reescribe pedidos existentes.
