# Contrato: respuestas al canal

**API**: [channel-gateway.openapi.yaml](channel-gateway.openapi.yaml) | **Modelo**: [../data-model.md](../data-model.md)

## Qué admite cada canal

| Acción | Rappi | PedidosYa, reparte el canal | PedidosYa, reparte el comercio |
|---|---|---|---|
| `accept` | `PUT /orders/{id}/take/{minutos}` | Solo en la plataforma | `ACCEPTED` con `accepted_for` |
| `reject` | `PUT /orders/{id}/reject` | `CANCELLED` | `CANCELLED` |
| `cancel` | No se ofrece | `CANCELLED`, hasta Listo | `CANCELLED`, hasta En tránsito |
| `ready` | `POST /orders/{id}/ready-for-pickup` | `READY_FOR_PICKUP` | No tiene |
| `dispatched` | No tiene | No tiene | `DISPATCHED` |

- Un retiro en el local (`PICKUP`) de PedidosYa se trata según su `transport_type`.
- PedidosYa exige enviar los productos en cada cambio: van como llegaron, con `IN_CART`. Nunca `NOT_FOUND`: con todos así,
  cancela el pedido.
- Un rechazo de Rappi con productos los **desactiva en Rappi**, y solo Soporte de Rappi puede volver a activarlos.
- Un pedido de Rappi sin sucesos que ya no espera respuesta se informa como `NOT_OFFERED`: Rappi no dice si se rechazó o venció.
- Una decisión que el canal no tiene se confirma en el momento con `notified: false`.
- Un aviso que el canal no tiene no se crea. Si solo el canal sabe quién reparte (`customer`), se crean los dos y
  `channel-gateway` lo pregunta: el que no corresponde queda con `notified: false`.

## Motivos

| Rappi | Texto | ¿Pide productos? |
|---|---|---|
| `ITEM_OUT_OF_STOCK` | Sin stock | Sí |
| `ITEM_NOT_FOUND` | El producto no existe | Sí |
| `ITEM_WRONG_PRICE` | Precio incorrecto | Sí |
| `ORDER_MISSING_ADDRESS_INFORMATION` | Falta la dirección | No |
| `ORDER_MISSING_INFORMATION` | Faltan datos | No |
| `ORDER_TOTAL_INCORRECT` | Total incorrecto | No |
| `OTHER` (se envía sin `cancel_type`) | No podemos prepararlo ahora | No |

| PedidosYa | Texto |
|---|---|
| `ITEM_UNAVAILABLE` | Sin stock |
| `TOO_BUSY` | Demasiados pedidos |
| `CLOSED` | Local cerrado |
| `LATE_DELIVERY` | No llegamos a tiempo |
| `NO_PICKER` | Sin personal |
| `UNABLE_TO_FIND` | No encontramos el producto |

`WILL_NOT_WORK_WITH_PLATFORM` no se ofrece. No hay texto libre: podría llevar datos del comprador al canal.

## Resultado de cada intento

| El canal responde | Resultado | Medusa |
|---|---|---|
| Correcto | `confirmed` | Confirma y cambia el estado |
| Ya estaba así | `confirmed` | Igual |
| Rechaza la acción y el pedido está en otro estado | `refused`, con ese estado | Cierra la acción y aplica el estado como un aviso |
| `400` a `ready` con el pedido activo en Rappi | `confirmed`, `notified: false` | Confirma |
| `401` o `403`, también con un token nuevo | `credentials_rejected` | Reintenta, y la conexión queda marcada |
| `429` | `retry`, con la espera pedida | Reintenta |
| `5xx`, sin respuesta o resultado desconocido | `retry` | Reintenta, consultando antes el pedido |
| Sin conexión | `not_connected` | `failed` |

Con `not_connected`, ese pedido vuelve a cambiar de estado solo en la plataforma, para que no quede trabado. La persona ve que
el canal no se entera.

Cada llamada al canal espera hasta 4 segundos. Orden de envío: respuestas a pedidos nuevos, cancelaciones, el resto.

## Avisos nuevos

Con el mecanismo actual, para `admin` y `write`:

| Tipo | Cuándo |
|---|---|
| `order.expiring` | Queda un tercio del plazo o menos, una vez por pedido. Solo en la aplicación |
| `order.modified` | El canal cambió productos o total después de aceptado, con el pedido abierto. Solo en la aplicación |
| `channel.action_failed` | Una acción quedó `failed` o `refused` |
| `channel.credentials_rejected` | El canal rechazó las claves. Una vez por hora y por canal |

La plataforma lo pide con `POST /internal/notifications/credentials-rejected`. Para desconectar un canal consulta
`GET /internal/orders/open`, que cuenta los pedidos sin terminar.

## Comparación

`POST /internal/orders/compare` con `{"channel", "order_ids"}`, hasta 5.000. Responde, sin datos del comprador:

| Campo | Contenido |
|---|---|
| `known` | De esos pedidos, los que ya están: `order_id`, `raw_status` y `updated_at` |
| `quiet` | Hasta 50 pedidos conectados y abiertos sin novedades en 10 minutos, con lo mismo y `quiet_seconds` |
