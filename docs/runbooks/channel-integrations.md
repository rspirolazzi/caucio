# Runbook: integraciones por canal

Conexión real con Rappi y PedidosYa (SPEC-007). Construida y probada con un simulador, todavía sin acceso real. Diseño en
[specs/008-channel-integrations](../../specs/008-channel-integrations/plan.md).

## Simulador

Reemplaza a Rappi y PedidosYa en pruebas y demos, con una página en `http://simulator.localhost`. Cómo encenderlo, el recorrido y las
fallas están en su [README](../../apps/channel-simulator/README.md). Nunca junto a comercios reales: con `APP_ENV=production` la
plataforma no arranca si sus variables tienen valor.

- Al reiniciarlo pierde los locales: hay que crear otros y volver a conectar.
- Al conectar, ese canal deja de aceptar los avisos del formato de prueba.
- Si la página no abre, revisar que `admin-worker` haya arrancado después de cargar las variables. Mientras tanto sirve
  `http://127.0.0.1:8090`.
- Recién conectado, un local puede verse **Apagado por Rappi** hasta un minuto: Traefik tarda unos 2 segundos en cargar la ruta, y el
  control puede llegar antes. Vuelve solo en el siguiente. Si sigue apagado, revisar `channel-gateway`, Convoy y que el comercio esté activo.

## Conectar un comercio

En el Panel Admin, en Canales del comercio, con rol de administrador. El canal ya tiene que estar agregado.

| Canal | Datos | Después de guardar |
|---|---|---|
| Rappi | País, número del local, `client_id` y `client_secret` | La plataforma registra los avisos en Rappi |
| PedidosYa | País, cadena, local, `client_id`, `client_secret` y clave de los avisos | Antes hay que cargar en Partner Portal la dirección que muestra el diálogo, con esa misma clave |

1. Nada se guarda si el canal rechaza las claves, no encuentra el local o no contesta.
2. El resto lo hace `admin-license-worker`, en unos segundos. Si queda sin terminar, se puede reintentar, conectar con otros datos o
   desconectar.
3. Las claves van al gestor de secretos y no se vuelven a ver. Reemplazar exige cargar todas.
4. Pasar de prueba a producción es reemplazar la conexión: pide todos los datos otra vez.

### Cambiar las claves

1. Generar las nuevas en el canal sin dar de baja las actuales.
2. En Canales, **Reemplazar conexión** con todos los datos. En PedidosYa, cargar en Partner Portal la clave nueva de los avisos en ese
   momento: hasta que coincidan, Convoy rechaza sus avisos y los recupera la pasada siguiente.
3. Comprobar que diga **Conectado** y que entre un pedido, y recién entonces dar de baja las anteriores en el canal.

La plataforma borra las claves anteriores al terminar. Si una clave se filtró, darla de baja primero: los pedidos siguen entrando
mientras tanto.

### Comercios existentes

- Siguen con el formato de prueba hasta que se conecte cada canal. Los pedidos anteriores terminan con las reglas de antes.
- Su contenedor de Medusa tiene que ser de esta versión, y recibe `CHANNEL_GATEWAY_URL` al recrearse. Sin eso, los pedidos entran pero
  no se le puede responder al canal: aparece `CHANNEL_UNAVAILABLE`.
- Conectar primero un comercio y seguirlo unos días.

### Si no se puede conectar

| Código | Causa y arreglo |
|---|---|
| `CHANNEL_CREDENTIALS_REJECTED` | El canal no acepta las claves. Revisar país, ambiente y que no falten caracteres |
| `CHANNEL_STORE_NOT_FOUND` | Las claves sirven, pero no alcanzan ese local. Pedirle al canal que lo asocie |
| `CHANNEL_STORE_IN_USE` | Otro comercio ya tiene ese local |
| `CHANNEL_UNAVAILABLE` | El canal no contestó. Reintentar |

**Desconectar** quita los avisos de Rappi, retira la ruta, borra las claves y vuelve al formato de prueba. En PedidosYa hay que quitar la
dirección en Partner Portal. Con pedidos abiertos pide confirmación: esos pedidos siguen solo en la plataforma.

**Claves rechazadas**: el canal lo muestra en Canales y en el resumen del comercio, y las personas del comercio reciben un aviso, una vez
por hora. Los pedidos siguen entrando, pero no se le puede avisar al canal. Se arregla con Reemplazar conexión.

La documentación de Rappi no dice qué pasa al registrar un aviso que ya existe. Reintentar lo registra otra vez y guarda la clave nueva.
Falta comprobarlo con una cuenta real.

## Recepción de pedidos

| Canal | Dirección pública | Camino |
|---|---|---|
| Rappi | `/webhooks/{comercio}/rappi/{new-order, order-event-cancel, order-other-event, ping}` | `channel-gateway` → Convoy → n8n → Medusa |
| PedidosYa | `/webhooks/{comercio}/pedidosya` | Convoy → n8n → Medusa |

`channel-gateway` comprueba la firma, su hora y el local de cada aviso de Rappi, y lo vuelve a firmar para Convoy.

| Respuesta a Rappi | Causa |
|---|---|
| `401` | Firma incorrecta, o de hace más de 5 minutos. Si pasa con todos, revisar la hora del servidor |
| `403` | El aviso es de otro local |
| `404` | El comercio no tiene Rappi conectado |
| `422` | El aviso no tiene la forma documentada |
| `503` | Comercio suspendido, canal deshabilitado, Convoy caído o claves que no se pudieron leer |
| `ping` con `UNAVAILABLE` | Lo mismo que `503`. Rappi puede apagar el local |

La ruta de un Rappi conectado **no se quita al suspender** el comercio ni al deshabilitar el canal: Rappi sigue preguntando, y hay
que contestarle que no está disponible. La de PedidosYa sí se quita.

Un suceso que llega antes que su pedido se guarda en `channel_early_event` y se aplica al crearlo. Si el pedido no llega en 7
días se borra, y el comercio recibe la alerta de problemas de recepción con el motivo `ORDER_NOT_RECEIVED`: hay que buscar ese
pedido en el canal.

## Respuestas al canal

Aceptar o rechazar guarda la decisión en `channel_action`, en la base del comercio, y responde enseguida. Medusa se la pide a
`channel-gateway`, que habla con el canal. El estado del pedido cambia **solo cuando el canal confirma**, junto con su autor.

| `status` | Significado |
|---|---|
| `pending`, `sending` | En camino. El pedido no admite otro cambio |
| `confirmed` | El canal la recibió. Con `notified = false`, el canal no necesita ese aviso |
| `refused` | El canal no la aceptó. Se aplicó el estado que informó |
| `failed` | No se pudo avisar. La persona recibe un aviso y puede reintentar |
| `obsolete` | Venció, o el pedido cambió antes en el canal |

- Se reintenta a 1, 2 y 5 segundos, y después cada 10, durante 2 minutos o hasta el vencimiento. Desde el segundo intento se
  consulta el pedido antes de repetir: así un corte no produce dos respuestas.
- Si Medusa se detiene con una respuesta tomada, otro intento la toma a los 40 segundos.
- Al vencer un pedido se le pregunta al canal cómo quedó, una vez por minuto durante un día.

### Listo, En tránsito y cancelar

Cuando una persona pasa el pedido por Listo o por En tránsito se guarda un aviso (`ready` o `dispatched`) con el cambio. El
pedido **no espera** al canal. Un estado propio intermedio no avisa, y un cambio que informó el canal no se le devuelve.

| | Rappi | PedidosYa, reparte el canal | PedidosYa, reparte el comercio |
|---|---|---|---|
| Aviso | Listo | Listo | En tránsito |
| Cancelar | No se puede | Hasta Listo | Hasta En tránsito |

- Un aviso se reintenta a los 10 y 30 segundos, y a 1, 5 y 15 minutos. Después queda `failed`, con aviso y Reintentar.
- Cancelar funciona como una respuesta: el pedido cambia solo si el canal lo confirma.
- Si el canal cambia productos o total de un pedido aceptado, las personas reciben "cambió el pedido".

| `error_code` | Qué hacer |
|---|---|
| `CHANNEL_UNAVAILABLE` | Revisar que `channel-gateway` funcione y que Medusa tenga `CHANNEL_GATEWAY_URL` |
| `CHANNEL_RATE_LIMITED` | Esperar. El canal limitó los pedidos |
| `CHANNEL_CREDENTIALS_REJECTED` | Reemplazar la conexión con las claves vigentes |
| `CHANNEL_NOT_CONNECTED` | El canal ya no está conectado. Ese pedido vuelve a cambiar de estado solo en la plataforma |
| `TENANT_SUSPENDED` | El comercio está suspendido |

Los comercios creados antes de esta versión reciben `CHANNEL_GATEWAY_URL` al recrear su contenedor.

## Recuperación después de un corte

`admin-channel-worker` compara lo que informa cada canal con lo que tiene el comercio, y entrega a Convoy lo que falta. Lo agenda
`admin-worker`: Rappi cada 60 segundos y PedidosYa cada 2 minutos. Los dos tienen que estar corriendo.

| Falta | Rappi | PedidosYa |
|---|---|---|
| Un pedido | Solo si sigue esperando respuesta, hasta 4 minutos después de creado | De las últimas 24 horas |
| Un cambio de un pedido abierto | Si pasó 10 minutos sin novedades | Igual |

**No se puede recuperar** un pedido de Rappi que venció, se canceló o se aceptó en otra aplicación durante el corte sin haber
llegado nunca: Rappi ya no lo informa. Hay que verlo en su aplicación.

- Un pedido que llega ya cerrado, o vencido sin que nadie lo aceptara, aparece en la lista, sin el aviso de pedido nuevo.
- No se consulta a comercios suspendidos ni a canales deshabilitados o sin terminar de conectar. Con claves rechazadas se prueba cada
  10 minutos, y si el canal las acepta el estado se corrige solo.
- PedidosYa usa hasta 30 de sus 60 solicitudes por minuto. Rappi permite una consulta cada 45 segundos por cuenta: si varios comercios
  comparten las mismas claves, se turnan y la recuperación tarda más.

| Registro | Significado |
|---|---|
| `channel_orders_recovered` | Se entregaron avisos que faltaban. Si se repite sin un corte, revisar por qué no llegan los del canal |
| `channel_not_reconciled` | Falló un comercio. Los demás siguen. `error_code` dice la causa |
| `channel_orders_not_compared` | El Medusa del comercio no contestó, o es anterior a esta versión |
| `channel_recovery_without_time` | No alcanzaron los 50 segundos. La próxima pasada sigue con otros comercios |

`reconciled_until`, en `channel_connections`, dice hasta cuándo no falta nada. Si se atrasa, hay algo que no llega.

## channel-gateway

Recibe los avisos de los canales y les responde. Usa la imagen de `admin-api`, no publica puertos y monta el volumen de secretos
en solo lectura.

- No arranca con `SECRET_STORE=docker`: no podría leer las claves que guardó otro servicio.
- Usa Redis para respetar los límites de cada canal. Sin Redis, las respuestas a los pedidos salen igual y la recuperación espera.

## Métricas

Ninguna nombra a un comercio, un local ni un pedido. Para saber de quién se trata, buscar en los registros por `tenant_id`.

| Métrica | Qué cuenta | Qué mirar |
|---|---|---|
| `admin_api_channel_notices_total` | Avisos de Rappi por `event` y `outcome` | `unavailable` en `ping`: Rappi va a apagar locales. `rejected` en aumento: claves de firma u hora del servidor |
| `admin_api_channel_actions_total` | Cada intento de avisarle al canal, por `kind` y `outcome` | `outcome` es `confirmed`, `refused` o el código del error. Ver [Respuestas al canal](#respuestas-al-canal) |
| `admin_api_channel_confirmation_seconds` | Desde que la persona decidió hasta que el canal confirmó, con todos los intentos | El 95 % debería estar debajo de 5 s. Si alguien usó Reintentar, incluye esa espera |
| `admin_api_channel_recoveries_total` | Pasadas de la recuperación por comercio: `completed`, `limited` o `failed` | `failed` sostenido: ver `channel_not_reconciled` |
| `admin_api_channel_recovered_notices_total` | Avisos que no habían llegado | Si crece sin un corte, los del canal no están llegando |

Las tres primeras están en `/metrics` de `channel-gateway`, que solo se ve desde la red interna y no debe publicarse. **Las de la
recuperación las cuenta `admin-channel-worker`, que todavía no expone `/metrics`**: por ahora se consultan en sus registros, con los
sucesos de la tabla de [Recuperación](#recuperación-después-de-un-corte).

Los avisos de PedidosYa entran directo a Convoy y no se cuentan acá: están en `GET /admin/tenants/{tenant_id}/webhook-metrics`.

## Dudas que solo resuelve el acceso real

| Duda | Qué supone la plataforma |
|---|---|
| Qué API de PedidosYa corresponde a un restaurante | La de tiendas, la única pública |
| Si PedidosYa pone un límite para responder | Que no. La pantalla no muestra una cuenta regresiva |
| Cómo informa Rappi un vencimiento | Que no avisa: se le pregunta |
| Si Rappi repite un aviso que no se recibió | Que no: lo cubre la recuperación |
| Si PedidosYa acepta la confirmación con los productos como llegaron | Que sí |
| Qué pasa al registrar en Rappi un aviso que ya existe | Que cambia la dirección y la clave |

Con el acceso, repetir las secciones 3 y 4 del [quickstart](../../specs/008-channel-integrations/quickstart.md) en el ambiente de prueba
del canal y anotar acá cada diferencia. Hasta entonces la conexión está construida, no certificada.

## Comprobaciones previas

Hechas el 2026-12-29 con servicios descartables, separados de la demo: Convoy v26.11.1 y n8n 3.7.5.

### Plataforma y simulador

Hecha el 2026-12-30 con contenedores descartables. En los dos canales: se conecta el comercio, el aviso de un pedido llega
con la firma correcta y la plataforma consulta y acepta ese pedido. `channel-gateway` arranca, y se niega con
`SECRET_STORE=docker` o con el simulador en `APP_ENV=production`.

La documentación de Rappi explica su firma pero no publica un resultado de ejemplo: se comprobó la regla, no contra un aviso real.

### Recepción de punta a punta

Hecha el 2026-12-30 con contenedores descartables: simulador, Traefik, `channel-gateway`, Convoy, n8n y Medusa. Keygate y Novu
fueron simulados.

| Caso | Resultado |
|---|---|
| Rappi, reparte el comercio y se cobra al entregar | Completo en 4,1 s |
| PedidosYa, programado | Completo en 3,6 s |
| Rappi, comprador oculto | Completo en 2,6 s, sin datos inventados |
| Cancelado por el canal | Cancelado en 2,0 s (Rappi) y 2,8 s (PedidosYa) |
| `ping` con el comercio activo y suspendido | `OK` y `UNAVAILABLE` |
| Pedido de Rappi con el comercio suspendido | `503` |
| `/internal` desde afuera | `404` |

Rappi no informa código de retiro ni comentario general del pedido: ahí no aparecen.

### Respuestas de punta a punta

Hecha el 2026-12-30 con los mismos contenedores, respondiendo desde la API del comercio. El simulador cuenta lo que recibe.

| Caso | Resultado |
|---|---|
| Aceptar en Rappi, y en PedidosYa cuando reparte el comercio | En preparación en 0,2 s. Una respuesta |
| Aceptar en PedidosYa cuando reparte el canal | En preparación, sin avisar: el canal no lo necesita |
| Rechazar en los dos canales | Cancelado en 0,2 s. Una respuesta |
| Cuatro personas aceptan a la vez | Una respuesta. Las otras tres reciben `409` |
| `channel-gateway` caído 4 s al aceptar | Sigue en Creado, y al volver se confirma en 4,6 s. Una respuesta |

### Ciclo completo

Hecho el 2026-12-30 con los mismos contenedores, alternando la API del comercio y el simulador.

| Caso | Resultado |
|---|---|
| Rappi hasta Entregado | Listo se avisa en 0,2 s. Retirado y entregado llegan solos en 3 a 4 s |
| PedidosYa, reparte el canal | Listo se avisa en 0,1 s. Retirado llega en 5 s. Entregado se marca a mano |
| PedidosYa, reparte el comercio | Listo no se avisa. En tránsito se avisa en 0,1 s |
| Cancelar un aceptado en PedidosYa | Cancelado en 0,2 a 0,6 s. Una cancelación en el simulador |
| Cancelar en Rappi, o en PedidosYa después de Listo | No se ofrece, y la API responde `409` |
| Cancelar desde el canal | Cancelado en unos 3 s, con quién y por qué |
| `channel-gateway` caído al marcar Listo | El pedido avanza igual. El aviso se confirma solo, 13 s después de volver |

Ningún aviso llegó dos veces, y los cambios del canal no se le devolvieron. Falta probar así un pedido modificado: el simulador
todavía no lo genera.

### Conectar, reemplazar y desconectar

Hecho el 2026-12-30 con los mismos contenedores, por la API del Panel Admin y contra el simulador. La cola de trabajos no
participó: el guion ejecutó cada cambio.

| Caso | Resultado |
|---|---|
| Claves incorrectas, o local que no existe | Se rechaza y no se guarda nada, en los dos canales |
| Conectar | 0,4 a 0,6 s. El primer pedido llega en 3,0 s (Rappi) y 2,4 s (PedidosYa) |
| Cargar un secreto de prueba en un canal conectado | `409` |
| Reemplazar el local | Llegan los pedidos del nuevo y ya no los del anterior |
| Desconectar con pedidos abiertos | Pide confirmación en los dos canales. Confirmado en Rappi, no entra ningún pedido más |
| Rappi, conectar otra vez | El pedido llega en 3,6 s |
| El canal deja de aceptar las claves | Se ve en el estado, y el comercio recibe un solo aviso por canal |
| Desconectar Rappi con esas claves | Termina igual, con una advertencia en el registro |

En una pasada anterior, un aviso de Rappi enviado después de reemplazar el local tardó más de 10 s en ser atendido y se perdió. No
se repitió en 18 reemplazos seguidos, con 144 avisos `ping` contestados en menos de 0,4 s, y no se encontró la causa.

### Cortes

Hecho el 2026-12-30 con los mismos contenedores y `admin-channel-worker` con su agenda real, contra el simulador.

| Corte | Resultado |
|---|---|
| Todo abajo 10 minutos: entrada, Convoy y worker | Los 4 pedidos que el canal todavía informaba aparecieron en 8 s. El cancelado, ya cerrado |
| Solo la entrada, 10 minutos | Los 4 llegaron durante el corte: la recuperación no usa la entrada |
| Cancelaciones perdidas de pedidos ya recibidos | 86 s después de volver. El guion adelantó los 10 minutos sin novedades |
| n8n abajo 4 minutos | Los 3 pedidos en 39 s |

Ningún pedido quedó duplicado. No se probó con muchos comercios a la vez ni con los canales reales.

### Recorrido con la página del simulador

Hecho el 2026-12-30 con los mismos contenedores. Lo que hace el canal se hizo solo con la página, publicada por Traefik. Conectar y
responder, por las API de los dos paneles.

| Caso | Resultado |
|---|---|
| Ciclo de un pedido de cada canal | Cada paso se ve en la plataforma en menos de 5 s |
| `500` tres veces, `429`, respuesta perdida o demora, en los dos canales | Se confirma solo en 1 a 15 s. El canal lo aplicó una sola vez en los 8 casos |
| Claves rechazadas | La acción queda pendiente, se ve en el estado del canal y los pedidos siguen entrando |
| Aviso repetido | Un solo pedido |
| Cancelación antes que el pedido, 8 veces | Queda Cancelado en 2 a 4 s |
| Detener `channel-gateway` | El local de Rappi se apaga en el siguiente control, y vuelve solo |

La primera pasada encontró un error: si los dos primeros avisos de un pedido llegaban a la vez, uno fallaba y Convoy lo reintentaba
recién a los 37 s. Ahora se aplica en el momento. El simulador usó 44 MB y `channel-gateway`, 100 MB.

### Carga

Hecha el 2026-12-30 con los mismos contenedores, un solo comercio y `python -m admin_api.scripts.channel_load`. Hubo avisos repetidos y
desordenados, errores `500` y `429`, respuestas perdidas, demoras y cancelaciones.

| | 1.000 pedidos, 4 por segundo | 200 pedidos, 1 por segundo |
|---|---|---|
| Perdidos, duplicados o con otro estado | 0 | 0 |
| Acciones que el canal aplicó dos veces | 0 | 0 |
| Hasta verlo en la lista (95 %) | **21,7 s** | 4,1 s |
| Hasta la confirmación del canal (95 %) | 1,8 s | **7,2 s** |

- **El límite es n8n.** Con unos 11 avisos por segundo no contesta a tiempo: Convoy corta y reintenta, y por eso un pedido tarda más de
  10 s. No se pierde nada. n8n atiende a todos los comercios, así que ese ritmo es el de toda la plataforma: antes de llegar a él hay
  que darle más capacidad.
- Los 7,2 s se deben a las fallas pedidas al simulador, una cada dos o tres pedidos, y a sus reintentos. Sin fallas, la mediana es menor
  a 1 s.
- En la carga de 1.000, la comparación marcó 29 pedidos de PedidosYa con entrega del comercio, listos en la plataforma y aceptados en el
  canal. Es lo esperado, porque ese aviso no existe: se corrigió la comparación y se repitió sobre los mismos pedidos.
- Memoria máxima: simulador 66 MB y `channel-gateway` 113 MB, de un límite de 150. n8n usó 692 MB.
- Ninguna clave ni dato de un comprador reconocible apareció en los registros de los contenedores.

La primera pasada encontró un error: el Medusa de cada comercio abría un grupo de conexiones por archivo, 28 en total, y con 4 pedidos por
segundo agotaba las 100 de PostgreSQL. Fallaban las pantallas y un pedido no llegó a entrar. Ahora hay uno solo, de 10 conexiones
(`src/lib/pool.ts`), además del que usa Medusa. Con muchos comercios en el mismo PostgreSQL sigue haciendo falta PgBouncer.

### Sin comprobar

- Rappi y PedidosYa reales: falta el acceso de partner. Ver [Dudas](#dudas-que-solo-resuelve-el-acceso-real).
- Las pantallas nuevas en Android: el equipo no tenía memoria libre para el emulador. Se probaron en el navegador, también con el ancho
  de un teléfono.
- La carga con varios comercios a la vez.
- El tiempo de SC-006 con una persona. Conectar por la API tarda segundos.

### Convoy con PedidosYa

El source valida `X-DH-Signature` y usa `order_id`, `status` y `sys.updated_at` como identificador.

| Aviso | Resultado |
|---|---|
| Firma correcta | `200`, entregado |
| El mismo, repetido | `200`, no se entrega otra vez |
| El mismo pedido con otra fecha, o con otro estado | `200`, entregado |
| Firma incorrecta, sin firma o con la del formato de prueba | `400`, no se guarda |
| Sin `sys.updated_at` | `200`, entregado |

El cuerpo llega a n8n byte por byte igual: acentos, emojis, escapes, `184.10`, `2.0`, `1.0e2` y números de más de 16 cifras.

### La firma de Convoy en n8n

**Convoy no firma los bytes que envía**, sino el mismo JSON sin los espacios que están fuera de los textos. Las plantillas
rearmaban el JSON con `JSON.stringify`, que además reescribe los números: `184.10` pasa a `184.1` y `2.0` a `2`. Un pedido válido
con esos importes se rechazaba con `CONVOY_SIGNATURE_INVALID`.

Corregido el 2026-12-29 en las seis plantillas:

1. El nodo que valida el comercio conserva el archivo binario del Webhook (`binary: $input.first().binary`).
2. La firma se calcula sobre ese texto original, quitando solo los espacios que están fuera de los textos.

Comprobado en los seis canales: con las plantillas anteriores, `184.10` no llegaba a ninguno; con las nuevas llega a todos,
también con saltos de línea. Un importe cambiado, una firma vencida y un aviso sin firma siguen dando `400`.

Los comercios activos reciben la corrección sin hacer nada: el worker de aprovisionamiento actualiza sus workflows cada hora.
Los pedidos rechazados antes no se recuperan solos: hay que reenviarlos desde Convoy.

### Traductor insertado en la plantilla

Una función con acentos, comillas, acentos graves, `${…}` y barras invertidas dio en n8n el mismo resultado que en Node. Se
inserta con `json.dumps`, nunca pegando texto.

JavaScript pierde precisión con números de más de 16 cifras. Los dos canales documentan sus identificadores como texto, así que no
los afecta.
