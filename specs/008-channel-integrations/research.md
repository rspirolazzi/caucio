# Investigación: Integraciones por canal

**Fecha**: 2026-12-29 | **Plan**: [plan.md](plan.md)

Los datos de cada canal salen de su documentación pública, leída el 2026-12-29 y enlazada al final. Los de la plataforma
salen de leer este repositorio. Nada se probó todavía contra un canal real: lo que falta confirmar está en "Dudas que solo
resuelve el acceso real".

## Qué exige cada canal

| Tema | Rappi | PedidosYa |
|---|---|---|
| Avisos | Uno por tipo de suceso, cada uno con su dirección y su clave | El pedido completo en cada cambio |
| Firma | `Rappi-Signature: t=…,sign=…`, HMAC-SHA256 de `t.cuerpo` | `X-DH-Signature`, HMAC-SHA256 hexadecimal del cuerpo |
| Identificador del aviso | No tiene | No tiene |
| Acceso | OAuth2, token de una semana en `x-authorization` | OAuth2, token de 2 horas, hasta 50 pedidos de token por minuto |
| Aceptar | `PUT …/take/{minutos}` | Solo si reparte el comercio, con `accepted_for` |
| Rechazar | `PUT …/reject`, solo antes de aceptar | `CANCELLED` con motivo |
| Cancelar después | No se puede | Hasta avisar listo o despachado |
| Listo | Opcional. Puede ser automático | Solo si reparte PedidosYa |
| Despachado | No tiene | Solo si reparte el comercio |
| Entregado | `close_order` | No lo informa |
| Tiempo para responder | 4 minutos | No documentado |
| Límites | 45 s entre consultas de pedidos; 98 % de solicitudes correctas | 60 solicitudes por minuto |
| Control de disponibilidad | `PING` cada minuto; si no se responde `OK`, apaga el local | No tiene |

## D1. Rappi entra por un servicio propio; PedidosYa, directo por Convoy

- **Decisión**: un servicio nuevo, `channel-gateway`, recibe los avisos de Rappi, comprueba la firma, responde el `PING` y
  pasa el resto al source de Convoy de ese comercio. PedidosYa sigue el camino actual.
- **Razón**: Convoy calcula el HMAC solo sobre el cuerpo, y Rappi firma también la hora. Además, Convoy contesta siempre lo
  mismo, y el `PING` necesita una respuesta que dependa del estado del comercio. PedidosYa usa una firma que Convoy ya valida.
- **Descartado**: dejar el source de Rappi sin firma y validar en n8n. Cualquiera podría llenar Convoy con avisos falsos, y el
  `PING` seguiría sin resolverse. También se descartó pasar los dos canales por el servicio: suma un punto de falla sin
  necesidad.

## D2. `channel-gateway` es otro proceso con la imagen de `admin-api`

- **Decisión**: mismo código e imagen, con otro punto de entrada y su propio contenedor. Atiende los avisos de Rappi desde
  afuera, y las respuestas de cada Medusa desde adentro. Traefik publica solo la primera parte.
- **Razón**: Rappi apaga el local si un `PING` no se contesta. Reiniciar `admin-api` no debe apagar a todos los comercios. No
  se agrega otro lenguaje ni otra base.
- Guarda los tokens de los canales en memoria y lee las claves del gestor de secretos. `SECRET_STORE=docker` no sirve, porque
  solo lo lee el proceso que guardó el valor: es la misma limitación que ya tienen las suspensiones.

## D3. Identificador del aviso

- **Rappi**: `rappi:{pedido}:{suceso}`, armado por el servicio. Un suceso repetido del mismo pedido no aporta nada: ninguno
  cambia el estado dos veces.
- **PedidosYa**: Convoy combina `order_id`, `status` y `sys.updated_at`. La fecha distingue una modificación de productos de
  una repetición.
- La garantía final sigue en la base del comercio, por la clave única del pedido y por el historial (Constitución, IV).

## D4. n8n sigue normalizando, con código que se puede probar

- **Decisión**: una plantilla por canal y formato: `rappi-v1` y `pedidosya-v1`, además de las de prueba. La función que
  traduce vive en un archivo JavaScript aparte, que se inserta en la plantilla al crear el workflow.
- **Razón**: la Constitución fija que el mapeo se hace en n8n. Hoy ese código está escrito dentro del JSON y no se puede probar
  solo. Con el archivo aparte, los ejemplos publicados se comprueban en segundos (SC-007).
- **Firma de Convoy, corregida al probarla**: Convoy firma el JSON sin espacios y las plantillas lo rearmaban, lo que
  rechazaba pedidos válidos con importes como `184.10`. Ahora se compara contra el texto original ([runbook](../../docs/runbooks/channel-integrations.md)).

## D5. El estado se confirma en el canal antes de cambiar en Medusa

- **Decisión**: aceptar, rechazar y cancelar se guardan como acción pendiente en la base del comercio. El estado cambia, en la
  misma transacción que la confirma, cuando el canal contesta. Listo y Despachado cambian el estado enseguida y se informan
  después.
- **Razón**: FR-012. Medusa sigue siendo la única verdad: la acción pendiente no es un estado nuevo.
- Cancelar un pedido ya aceptado también espera, porque el canal puede negarse y el pedido no debe cambiar (historia 3,
  escenario 5).
- **Descartado**: agregar estados como "aceptando" al catálogo. Afectaría a todos los comercios y a sus estados propios.

## D6. Quién llama al canal

- **Decisión**: el Medusa del comercio guarda y reintenta sus acciones, y se las pide a `channel-gateway` con el token propio
  que ya usa para las notificaciones. El servicio conoce las claves y las reglas de la API del canal.
- **Razón**: es el mecanismo que ya funciona en SPEC-004. Las claves no salen de la plataforma y las acciones sobreviven a
  cualquier reinicio. Hacerlo desde n8n sumaría varios segundos y dejaría las claves en otro servicio.

## D7. Una respuesta perdida no se repite a ciegas

- **Decisión**: si no se sabe si el canal aplicó una acción, primero se consulta el pedido en el canal. Si ya está como se
  quería, se da por confirmada. Si no, se repite.
- **Razón**: ningún canal documenta una clave de idempotencia. Rappi responde `400` a un pedido ya procesado, y el 98 % de
  aciertos que exige desaconseja insistir.

## D8. Listo en Rappi

- La referencia dice que es solo para retiro en el local y la guía dice que depende de la configuración. Un `400` se trata como
  "no hace falta", no como una falla, después de comprobar que el pedido sigue activo.

## D9. Recuperación

- **Decisión**: una tarea periódica consulta los pedidos y los entrega al mismo source de Convoy, con la misma forma y el mismo
  identificador que un aviso. Rappi cada 60 segundos, PedidosYa cada 2 minutos.
- **Razón**: pasa por las mismas reglas, y lo que ya llegó se descarta como repetido. Una segunda vía directa a Medusa
  duplicaría la normalización.
- Rappi solo devuelve pedidos sin responder. Para los demás se consulta el historial de sucesos de cada pedido abierto sin
  novedades en 10 minutos. En PedidosYa, igual: se consulta cada uno de esos pedidos.
- Antes de entregar se le pregunta al comercio qué tiene, con `POST /internal/orders/compare`. Así Convoy recibe solo lo que
  falta, y no cientos de repetidos por hora. Si el comercio no contesta se entrega todo, y Convoy descarta lo repetido.
- **Cambio de identificador**: Convoy descarta lo que ya recibió, aunque n8n haya fallado hasta el último intento. Por eso, lo
  que sigue faltando se entrega con otro identificador: cada 2 minutos durante la primera media hora y después cada media hora.
  En Rappi se agrega un número. En PedidosYa se escribe la misma fecha con más decimales.
- Un pedido sin novedades se consulta cada 3 minutos, y cada vez menos cuanto más viejo. Después de 7 días, no más.
- Las respuestas a pedidos nuevos usan el límite completo; la recuperación, como máximo la mitad.

## D10. Un suceso anterior a su pedido

- **Decisión**: si llega un cambio de un pedido desconocido, el comercio lo guarda aparte y lo aplica al crearse el pedido.
- **Razón**: hoy crearía un pedido vacío y un aviso de "pedido nuevo" por algo ya cancelado. Rechazarlo para que Convoy
  reintente lo pierde al agotar los intentos.

## D11. Conectar y desconectar

- **Decisión**: se comprueban las claves y el local, y después corre como un cambio de canal más, con sus pasos, reintentos y
  bloqueo, junto a agregar y quitar.
- En Rappi se registran solos los avisos y se guardan las claves de firma que devuelve. En PedidosYa el operador carga la
  dirección en Partner Portal y copia la clave de firma.
- El ambiente es parte de la conexión. Cambiarlo exige cargar todo de nuevo.
- Las direcciones de cada canal son una lista fija por país y ambiente. El operador no escribe ninguna: así un dato equivocado
  no manda las claves a otro lado.

## D12. Simulador

- **Decisión**: un proyecto aparte, `apps/channel-simulator`, en memoria y con una página simple. Reemplaza al ambiente de
  prueba mediante dos variables. Con `APP_ENV=production` la plataforma no arranca si están definidas.
- **Razón**: al no formar parte de ninguna imagen de producción, no hay nada que desactivar (FR-027).

## D13. Vencimiento

- Rappi: 4 minutos desde que se creó el pedido. PedidosYa no documenta ninguno, así que no se muestra una cuenta regresiva ni
  se inventa un plazo. Ambos son valores de configuración por canal.
- Pasado el plazo, se consulta el canal. Solo si informa el vencimiento, o si Rappi ya no ofrece el pedido ni registra que se
  aceptó, queda Fallido.

## D14. Pedidos anteriores

- Cada pedido guarda con qué formato nació. Los del formato de prueba siguen como hoy, aunque el canal ya esté conectado.

## Dudas que solo resuelve el acceso real

| Duda | Qué se asume | Si es distinto |
|---|---|---|
| Qué API de PedidosYa corresponde a un restaurante | La de tiendas, la única pública | Cambian la plantilla y el cliente de PedidosYa |
| Si PedidosYa pone un límite de tiempo | Que no hay uno publicado | Se carga el valor en la configuración |
| Cómo informa Rappi un vencimiento | Se detecta consultando | Se agrega el suceso a la tabla |
| Si Rappi reintenta un aviso no recibido | Que no | Nada: la recuperación ya lo cubre |
| Si PedidosYa acepta `ACCEPTED` con los productos sin cambios | Que sí, enviándolos como llegaron | Cambia el cliente |
| Si se pueden registrar avisos de Rappi que ya existen | Se cambian la dirección y la clave | Lo resuelve el operador con Rappi |

## Fuentes

- Rappi: [avisos](https://dev-portal.dev.rappi.com/webhook-events/), [pedidos](https://dev-portal.dev.rappi.com/managing-user-orders/),
  [referencia](https://dev-portal.dev.rappi.com/api/), [acceso](https://dev-portal.dev.rappi.com/authentication-process/),
  [países](https://dev-portal.dev.rappi.com/getting-started/), [exigencias](https://dev-portal.dev.rappi.com/integration-standards/) y
  [preguntas frecuentes](https://dev-portal.dev.rappi.com/frequently-asked-questions/).
- PedidosYa: [referencia](https://developer.pedidosya.com/api-specifications),
  [integración](https://developer.pedidosya.com/en/documentation/pos-partner-picking-how-to-integrate),
  [preguntas frecuentes](https://developer.pedidosya.com/en/documentation/pos-partner-picking-faq) y
  [ambiente de prueba](https://developer.pedidosya.com/en/documentation/sandbox-sandbox-testing).
- Convoy: [firmas](https://raw.githubusercontent.com/frain-dev/convoy/main/pkg/verifier/verifier.go) e
  [ingreso](https://raw.githubusercontent.com/frain-dev/convoy/main/api/ingest.go), en su rama principal. La versión instalada
  (v26.11.1) se comprobó en T001.
