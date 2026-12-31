# Contrato: pedidos, eventos del canal y avisos

**API**: [user-panel.openapi.yaml](user-panel.openapi.yaml) | **Modelo**: [../data-model.md](../data-model.md)

## Cambio de estado por una persona

1. La aplicación manda el estado que mostraba (`from_status`), el elegido y una clave nueva por cada intención. Un
   reintento repite la misma clave.
2. Si esa clave ya se aplicó, responde el pedido actual sin repetir nada.
3. Si el pedido ya no está en `from_status`: `409 ORDER_CHANGED`. La aplicación muestra el actual y no reenvía.
4. Solo valen los pasos de la versión del pedido. `next_states` ya viene filtrado por ellos y por el rol.
5. Nada de esto se informa al canal de venta, salvo en los pedidos de un canal conectado (SPEC-007). En ellos, salir de `CREATED` y
   cancelar solo se hace con una acción del canal: `409 CHANNEL_ACTION_REQUIRED`. Ver
   [channel-actions.md](../../008-channel-integrations/contracts/channel-actions.md).
6. La clave se comprueba antes que `from_status`: un reintento que llega tarde encuentra el pedido ya movido y no es un
   conflicto. `from_status` y `to_status` iguales: `422 INVALID_REQUEST`.

## Evento del canal

Reemplaza, para `POST /internal/orders`, la validación de SPEC-003 (`contracts/state-catalog-rules.md`).

| Orden | Regla |
|---|---|
| 1 | Si el estado recibido fue reemplazado en la versión del pedido, se usa el que lo reemplaza |
| 2 | Si no existe en esa versión: `422 INVALID_STATE_TRANSITION`, sin cambios |
| 3 | Si el pedido es nuevo, se crea en `CREATED` y se aplica la regla 4 |
| 4 | Más adelante en el flujo, o `CANCELLED` o `FAILED` con el pedido abierto: avanza con una sola entrada |
| 5 | Igual, más atrás o con el pedido cerrado: conserva el estado |
| 6 | En todos los casos aceptados se guardan los datos del pedido, `raw_status` y `channel_status` |

La respuesta conserva su forma y agrega `status_applied`: si el pedido está en el estado informado. Es falso en la regla 5 si difiere, y sin mapeo. Los eventos
repetidos siguen sin duplicar nada. Un dato que el evento no trae conserva su valor.

Ejemplos sobre el flujo base:

| Pedido en | El canal informa | Queda en | ¿El detalle muestra la diferencia? |
|---|---|---|---|
| `READY` | `IN_PREPARATION` | `READY` | Sí |
| `IN_PREPARATION` | `IN_TRANSIT` | `IN_TRANSIT` | No |
| `DELIVERED` | `CANCELLED` | `DELIVERED` | Sí |
| `CANCELLED` | `READY` | `CANCELLED` | Sí |
| No existe | `READY` | `READY`, con dos entradas en el historial | No |

`needs_review` es verdadero si el canal informó un estado que no se reconoce, o uno distinto del actual que sea
`CANCELLED` o `FAILED`, o si el pedido se cerró así y el canal sigue avanzando. Una diferencia común, como la primera
fila, se ve solo en el detalle, para no marcar pedidos normales.

## Avisos

- Se crean con el hecho, en la misma transacción, para cada `admin` y `write` vigente. No dependen del servicio de
  notificaciones.
- Tipos: `order.created`, `order.cancelled` e `ingestion.failed`, más los de los canales conectados, en
  [channel-actions.md](../../008-channel-integrations/contracts/channel-actions.md#avisos-nuevos). `ingestion.failed` se agrupa por canal, causa y hora, y su
  cantidad puede crecer sin generar otro aviso.
- Un aviso propio, por ejemplo cancelar un pedido, nace leído para su autor.
- `up_to` marca como leídos hasta ese aviso inclusive. Uno que entre mientras tanto sigue sin leer.
- En la primera consulta después de abrir la aplicación no suena nada: lo pendiente aparece solo en el contador.
