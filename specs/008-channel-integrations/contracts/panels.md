# Contrato: cambios en los dos paneles

Al implementar, las operaciones se agregan a los contratos de los que salen los tipos:
[user-panel.openapi.yaml](../../007-user-panel/contracts/user-panel.openapi.yaml) y el de
[SPEC-005](../../006-admin-panel/contracts/).

## Panel Usuario: API

### `OrderSummary` y `OrderDetail`

| Campo | En | Contenido |
|---|---|---|
| `respond_by` | Los dos | Vencimiento, solo si está sin responder |
| `scheduled_for` | Los dos | Hora programada |
| `can_answer` | Los dos | Esta persona puede aceptarlo o rechazarlo ahora |
| `channel_action` | Los dos | Última acción: `id`, `kind`, `status`, `notified`, `minutes`, `reason`, `author`, `error_code`, fechas y `can_retry` |
| `fulfilment` | Detalle | Ver [modelo](../data-model.md) |
| `channel_options` | Detalle | Qué puede decidir esta persona: `accept`, `reject` y `cancel`, con tiempos y motivos. Nulo si no hay conexión real |
| `channel_history` | Detalle | Acciones anteriores, con autor, hora y resultado |

`next_states` deja de ofrecer lo que se decide con el canal: salir de Creado, y Cancelado en cualquier momento.

### Operaciones

| Operación | Regla |
|---|---|
| `POST /orders/{id}/channel-actions` | `write`. `kind` (`accept`, `reject` o `cancel`), `idempotency_key`, y `minutes`, `reason` o `item_ids`. Responde `202` con el pedido |
| `POST /orders/{id}/channel-actions/{action_id}/retry` | `write`. Solo una `failed` que siga teniendo sentido. `202` |

| Error | Cuándo |
|---|---|
| `409 CHANNEL_ACTION_REQUIRED` | `/transitions` sobre algo que se decide con el canal |
| `409 CHANNEL_ACTION_PENDING` | Ya hay una decisión en camino. La aplicación muestra cuál y de quién |
| `409 CHANNEL_ACTION_NOT_ALLOWED` | El canal ya no lo permite |
| `409 ORDER_CHANGED` | El pedido ya se respondió |
| `410 ORDER_EXPIRED` | Venció |
| `404 CHANNEL_ACTION_NOT_FOUND` | Reintentar una acción que ese pedido no tiene |
| `422 INVALID_REQUEST` | Tiempo fuera de rango, motivo ajeno al canal o faltan productos |

## Panel Usuario: pantallas

1. **Lista**: un pedido sin responder muestra lo que falta ("Quedan 2:10"). Con un tercio o menos, cambia de color y de texto,
   y suena si el sonido está activado. Primero van los que vencen.
2. **Aceptar** está en la fila y en el detalle. Desde la fila son 2 toques: Aceptar y confirmar el tiempo sugerido.
3. **Tiempo**: botones de menos y más, dentro del rango del canal. No aparece si el canal no lo usa.
4. **Rechazar**: motivo, productos si hacen falta y confirmación. Dice que no se puede deshacer y, en Rappi, que muchos rechazos
   pueden apagar el local. Si se eligen productos, avisa antes de confirmar que Rappi los desactiva y que solo su Soporte puede
   volver a activarlos.
5. **Enviando**: "Avisando a Rappi…". Se consulta cada segundo hasta la respuesta. Ningún otro cambio está disponible.
6. **Falló**: qué pasó, qué hacer y Reintentar. Nunca solo un ícono.
7. **Solo en la plataforma**: si PedidosYa no recibe la aceptación, dice "Aceptado. PedidosYa no necesita este aviso".
8. **Entregado** en PedidosYa: el botón aclara que el canal no lo informa.
9. **Detalle**: código de retiro grande, quién reparte, importe a cobrar destacado, hora programada y comentarios antes que los
   productos.
10. El texto que pedía cancelar también en el canal deja de verse en los pedidos conectados.
11. **Listo y En tránsito** no esperan al canal. El detalle dice si ya lo sabe, si se sigue intentando o si falló, con Reintentar.
12. **Cancelar** aparece junto a los demás cambios solo mientras el canal lo admite, y pide un motivo. Si el canal se niega, el
    pedido no cambia y se explica por qué.
13. **Cancelado**: quién lo canceló y el motivo, sea una persona del comercio o alguien en el canal.
14. "El canal informa otro estado" se ve en un pedido conectado solo si hay que revisarlo: quedarse atrás no es una diferencia.

## Panel Admin: API

En `/admin/tenants/{tenant_id}/channels/{channel}/connection`:

| Operación | Regla |
|---|---|
| `GET` | Datos sin claves, dirección para cargar en el canal, estado, última comprobación y cambio en curso |
| `PUT` | Comprueba claves y local, y encola la conexión. `202`. Lleva `expected_configured_at` |
| `POST …/check` | Vuelve a comprobar las guardadas |
| `DELETE` | Desconecta y vuelve al formato de prueba. `202` |

| Campo | Rappi | PedidosYa |
|---|---|---|
| Comunes | `environment`, `country`, `store_id`, `client_id`, `client_secret` | Igual |
| Propios | — | `chain_id`, `webhook_secret` (12 caracteres o más) |

| Error | Cuándo |
|---|---|
| `422 CHANNEL_CREDENTIALS_REJECTED` | El canal no acepta las claves |
| `422 CHANNEL_STORE_NOT_FOUND` | Las claves no alcanzan a ese local |
| `409 CHANNEL_STORE_IN_USE` | Otro comercio ya lo usa. No dice cuál |
| `409 CHANNEL_CONNECTED` | Cargar un secreto de prueba en un canal conectado |
| `409 CHANNEL_NOT_CONNECTED` | Comprobar o desconectar un canal sin conexión |
| `409 CHANNEL_ORDERS_OPEN` | Desconectar con pedidos abiertos, sin `confirm_open_orders` |
| `409 TENANT_INSTANCE_OUTDATED`, `503 TENANT_INSTANCE_UNAVAILABLE` | No se pudieron contar los pedidos abiertos. Con `confirm_open_orders` se desconecta igual |
| `409 STALE_DATA`, `409 CHANNEL_CHANGE_UNFINISHED` | Como en los demás cambios |
| `503 CHANNEL_UNAVAILABLE` | El canal no contesta. No se guarda nada |

- `client_id` se trata como una clave: tampoco vuelve en una respuesta.
- `POST …/check` responde `200` también si el canal rechaza las claves o no encuentra el local: queda en `status` y `error_code`.
- Reemplazar otro local u otro ambiente quita los avisos de Rappi del anterior. Si no se puede, `channel-gateway` rechaza ese local.

## Panel Admin: pantalla

- En Canales, cada uno dice **Formato de prueba**, **Conectado: prueba** o **Conectado: producción**, siempre con texto.
- **Conectar** muestra qué datos pide, dónde se consiguen y, en PedidosYa, la dirección para cargar en Partner Portal.
- Las claves se cargan y no se vuelven a ver. Reemplazar exige cargar todas. Un error conserva lo demás.
- Claves rechazadas: aviso en el canal y en la ficha del comercio.
