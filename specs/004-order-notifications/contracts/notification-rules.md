# Contrato: reglas de notificación

Comportamiento común a los tres contratos OpenAPI de esta carpeta.

## Eventos

| Hecho | Evento |
|---|---|
| Entrada de creación en el historial | `order.created` |
| Transición a `CANCELLED` | `order.cancelled` |
| Cualquier otra transición aceptada, incluidos `FAILED` y estados custom | `order.status_changed` |
| Entrega de Convoy agotada | `ingestion.failed` |
| Prueba pedida por un `admin` | `channel.test` |

Una respuesta idempotente no crea eventos. Un pedido que ingresa ya avanzado crea dos: creación y
cambio de estado.

## Destinatarios

| Evento | Consumidor | Comerciante |
|---|---|---|
| `order.created` | Solo si lo activó | `admin` y `write` |
| `order.status_changed` | Sí | No |
| `order.cancelled` | Sí | `admin` y `write` |
| `ingestion.failed` | No | `admin` y `write` |
| `channel.test` | No | Solo quien la pidió, por el canal probado |

Una prueba se envía en el momento, con un solo intento y sin reintentos. Su destino no se guarda, salvo
enmascarado.

El rol del comerciante se vuelve a comprobar antes de cada intento.

## Resolución de canales del consumidor

Un canal está **disponible** si está configurado, habilitado y tiene destino: email o teléfono válido,
Telegram vinculado o, para `in_app`, un pedido con enlace vigente.

1. Con preferencia vacía: un registro `none` / `disabled`.
2. Con preferencia: un envío por cada canal elegido y disponible. Si ninguno lo está, se sigue con el
   paso 3.
3. Sin preferencia, o sin canales elegidos disponibles: `in_app` si el consumidor está conectado; si
   no, `email`. `order.created` sin preferencia queda `disabled`.
4. Sin canal disponible: un registro `none` / `unavailable`.

El paso 3 nunca usa SMS ni Telegram. Si no se puede saber si está conectado, se considera que no.

Al guardar, un canal no disponible se rechaza con `422`, salvo que ya estuviera elegido para ese evento:
así vuelve a usarse si el comerciante lo repone. Si Telegram rechaza el chat (`INVALID_RECIPIENT`), la
vinculación se borra y rige el paso 3 hasta que el consumidor vincule otra vez.

## Resolución para el comerciante

Solo usuarios `admin` y `write`: siempre `in_app`, y además `email` si el usuario lo activó. El `in_app` se
guarda junto con el hecho, no pasa por Novu y lo muestra el Panel Usuario (SPEC-006). Por el gateway sale
solo el `email`. El rol se
comprueba antes de cada intento; si lo perdió, el envío queda `failed` / `RECIPIENT_REVOKED`. El gateway usa `platform-email`, nunca una
integración del tenant.

## Contenido

`content.ts` arma asunto y cuerpo desde `i18n`, con el nombre del comerciante, la referencia del pedido,
el label del estado según `catalog_version` y el enlace personal. Los valores se escapan para HTML en
email. Los avisos al comerciante no incluyen datos del comprador.

`ingestion.failed` se agrupa por canal de venta, motivo y hora UTC del fallo: un aviso por grupo. El
motivo es un código propio, nunca el texto del proveedor:

| Motivo | Estado en Convoy |
|---|---|
| `DELIVERY_EXHAUSTED` | `Failure`: se agotaron los reintentos |
| `DELIVERY_DISCARDED` | `Discarded`: el destino está desactivado |

## Vencimiento

Antes de cada intento, un envío pasa a `expired` si:

- pasaron 24 horas del evento (`TTL_EXCEEDED`), o
- es un `order.status_changed` y el pedido ya no está en `to_status` (`SUPERSEDED`).

## Intentos

| Resultado | Acción |
|---|---|
| Aceptado | `sent`; se consulta el resultado |
| Gateway o Novu inaccesible | Repetir el mismo intento, sin consumir otro |
| Fallo temporal: timeout del proveedor, 429, 5xx | Nuevo intento a 1, 5, 15, 60 y 240 minutos |
| Fallo desconocido | Como temporal, con máximo 2 reintentos |
| Fallo permanente | `failed` |
| `409 TENANT_SUSPENDED` | `suspended` |

## Códigos de motivo

`TTL_EXCEEDED`, `SUPERSEDED`, `TENANT_SUSPENDED`, `EVENT_DISABLED`, `NO_CHANNEL_AVAILABLE`,
`INVALID_RECIPIENT`, `CREDENTIALS_REJECTED`, `CHANNEL_NOT_CONFIGURED`, `RECIPIENT_REVOKED`,
`PROVIDER_UNAVAILABLE`, `PROVIDER_REJECTED`, `RESULT_UNKNOWN`.

## Registros y métricas

Los logs incluyen `tenant_id`, `event_id`, `delivery_id`, canal, estado, intento y motivo. Nunca
incluyen contacto sin enmascarar, credenciales, contenido ni tokens de enlace. Métricas: envíos por
canal y resultado, latencia desde el evento y cantidad de pendientes.
