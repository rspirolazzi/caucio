# Contrato: avisos de los canales

**Modelo**: [../data-model.md](../data-model.md) | **Origen**: [../research.md](../research.md)

## Recorrido

```text
Rappi      → Traefik → channel-gateway → Convoy → n8n (rappi-v1)     → Medusa
PedidosYa  → Traefik →                   Convoy → n8n (pedidosya-v1) → Medusa
```

## Rappi

**Dirección**: `POST /webhooks/{comercio}/rappi/{suceso}`, con `{suceso}` en `new-order`, `order-event-cancel`,
`order-other-event` o `ping`. Una por suceso, porque el cuerpo de un pedido nuevo no dice cuál es.

| Orden | Regla | Respuesta |
|---|---|---|
| 1 | Comercio, canal o suceso desconocido, o sin conexión | `404` |
| 2 | Cuerpo mayor a 1 MB | `413` |
| 3 | Firma sobre `{t}.{cuerpo original}`, comparada en tiempo constante | `401` si falla |
| 4 | `t` con más de 5 minutos de diferencia | `401` |
| 5 | Local distinto del conectado | `403` |
| 6 | `ping`: ver abajo | `200` |
| 7 | Se entrega a Convoy | `200` si lo recibió, `503` si no |

Lo que recibe Convoy, firmado con una clave propia de ese source:

```json
{ "event_id": "rappi:392625:new_order", "event": "new_order", "sent_at": "…", "payload": {} }
```

**`ping`** responde `{"status":"OK"}` si el comercio está activo, el canal habilitado y Convoy contesta. Si no,
`{"status":"UNAVAILABLE"}`: Rappi toma como no disponible todo valor distinto de `OK`. La ruta sigue publicada con el comercio
suspendido, para poder decirlo. Con el comercio suspendido o el canal deshabilitado, los pedidos responden `503`.

| Suceso de Rappi | Estado |
|---|---|
| Pedido nuevo | `CREATED` |
| `taken_visible_order` | `IN_PREPARATION` |
| `ready_for_pick_up` | `READY` |
| `hand_to_domiciliary` | `IN_TRANSIT` |
| `close_order` | `DELIVERED` |
| Cualquiera de los 10 sucesos de cancelación documentados | `CANCELLED` |
| `replace_storekeeper`, `domiciliary_in_store`, `arrive` | Sin cambio, sin alerta |
| Otro | Sin cambio, con la alerta de mapeo que ya existe |

Al consultar un pedido: `REJECTED` → `CANCELLED` y `TIMEOUT` → `FAILED`.

## PedidosYa

**Dirección**: `POST /webhooks/{comercio}/pedidosya`. Firma y repetidos los resuelve Convoy (research D1 y D3). La plantilla
rechaza con `403` un `client.store_id` o `client.chain_id` distinto del conectado.

| Estado | Resultado |
|---|---|
| `RECEIVED` | `CREATED` |
| `READY_FOR_PICKUP` | `READY` |
| `DISPATCHED` | `IN_TRANSIT` |
| `CANCELLED`, `CANCELED` | `CANCELLED` |
| `ACCEPTED`, al consultar | `IN_PREPARATION` |
| `DELIVERED`, que una sola página menciona | `DELIVERED` |
| Otro | Sin cambio, con alerta |

## Datos del pedido

| Dato | Rappi | PedidosYa |
|---|---|---|
| `external_order_id` | `order_detail.order_id` | `order_id` |
| Código de retiro | No informa | `order_code` |
| Quién reparte | `delivery` → canal; `marketplace` → comercio; `pickup` → comprador | `LOGISTICS_DELIVERY` → canal; `VENDOR_DELIVERY` → comercio; `PICKUP` → comprador |
| Hora programada | No admite | `promised_for`, si `isPreorder` |
| Total | `totals.total_order` | `payment.order_total` |
| Importe a cobrar | `totals.total_to_pay`, si es mayor que 0 | `payment.collect_at_pickup`, si es mayor que 0 |
| Opciones | `items[].subitems` | No informa |
| Comentario del producto | `items[].comments` | `items[].instructions` |
| Tiempo sugerido | `cooking_time`, `min_…`, `max_…` | Diferencia con `promised_for` |
| Moneda | La del país | La del país |
| Comprador | Solo si se informa | Solo lo que no está oculto |

## Entrada en Medusa

`POST /internal/orders` conserva su forma y agrega, todos opcionales: `channel_contract`, `respond_by`, `fulfilment`,
`partial` y `items[].channel_item`.

- Un pedido que llega ya cerrado, o vencido sin que nadie lo aceptara, se guarda, pero no crea el aviso de pedido nuevo.
- `partial: true` marca un suceso sin el pedido completo. Si el pedido no existe, se guarda en `channel_early_event` y responde
  `202`. Si existe, se aplica.
- `status` nulo con `mapping_missing: false` significa "sin cambio": guarda `raw_status` y conserva `channel_status`.
- Si cambian los productos o el total de un pedido ya aceptado, se actualizan y se crea el aviso `order.modified`.

## Ejemplos versionados

`automation/n8n/channels/{canal}/fixtures/`: un archivo por ejemplo publicado y por fila de estas tablas, con el resultado
esperado al lado. Todos los datos de personas son inventados.
