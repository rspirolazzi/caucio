# Contrato: simulador de canales

`apps/channel-simulator`: FastAPI, en memoria, sin base. Imita lo que documentan Rappi y PedidosYa, no lo que supone la
plataforma: no comparte código con `admin-api`.

## Activación

- Perfil `simulator` de Docker Compose. Página en `http://simulator.localhost`, publicada mientras alguna de las dos variables tenga valor.
- Las dos variables llevan la misma dirección: `http://channel-simulator:8000`. Desde el equipo, `http://127.0.0.1:8090`.
- `CHANNEL_SANDBOX_RAPPI_URL` y `CHANNEL_SANDBOX_PEDIDOSYA_URL` reemplazan el ambiente de prueba de cada canal. No afectan a las
  conexiones de producción.
- Con `APP_ENV=production` y alguna de las dos definida, `admin-api` y `channel-gateway` no arrancan.

## Lo que imita

| Parte | Rappi | PedidosYa |
|---|---|---|
| Acceso | Token, `x-authorization` | Token, `Authorization` |
| Local | `stores-pa` | Pedidos del local |
| Avisos | Registro, clave por suceso y firma con hora | Dirección y clave cargadas en su página, firma del cuerpo |
| Pedidos | Lista de nuevos, sucesos, aceptar, rechazar, listo | Consultar, listar y cambiar |
| Reglas | Vence a los 4 minutos; `400` si ya se procesó; `PING` por minuto | Transiciones según quién reparte; no avisa las cancelaciones propias |
| Límites | 45 s entre consultas | 60 solicitudes por minuto |

El vencimiento y el intervalo del `PING` se pueden acortar para las pruebas. Un local de Rappi que no contesta `OK` queda apagado y
no recibe pedidos hasta que conteste.

## Página y API de control

`/control/…`, en JSON, con lo mismo que la página:

| Acción | Detalle |
|---|---|
| Crear local | Devuelve claves inventadas para cargar en el Panel Admin |
| Crear pedido | Canal, quién reparte, productos, programado y en efectivo |
| Avanzar pedido | Repartidor en el local, retirado, entregado, cancelado, modificado. Solo lo que el canal avisa: Rappi no informa modificaciones, y PedidosYa no informa el repartidor ni la entrega |
| Provocar fallas | Demorar, responder `500`, perder la respuesta después de aplicarla, `429`, rechazar claves, repetir o desordenar avisos |
| Ver recibido | Cada solicitud, con su resultado y sin claves |

Las fallas son por canal, una cantidad de veces o hasta apagarlas. Las cuatro primeras afectan solo lo que responde el comercio.
"Perder la respuesta" aplica el cambio y contesta `504`. Desordenar retiene un aviso hasta 30 segundos, a que salga antes el
siguiente del mismo pedido. Los formularios de la página solo se aceptan desde ella.

"Perder la respuesta" y "repetir" son las que comprueban SC-004.
