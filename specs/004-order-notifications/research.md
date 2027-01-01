# Investigación: Notificaciones de pedidos

**Fecha**: 2026-12-23 | **Plan**: [plan.md](plan.md)

La información de Novu proviene de su documentación pública y de su `docker-compose` Community,
consultados en esta fecha. No se probó contra una instancia; lo que requiere prueba está marcado.

## D1. Novu Community self-hosted, por API HTTP

- **Decisión**: Novu Community 3.23.0 con versión fija, en el perfil `integrations`. `admin-api` lo
  consume por HTTP con el `HttpAdapter` existente.
- **Razón**: sigue el patrón de Keygate, Convoy y n8n, y se prueba con respx. Resuelve la pregunta
  abierta "API o SDK".
- **Alternativas**: SDK de Python (otra dependencia para pocas operaciones); Novu Cloud (envía datos
  de compradores a un tercero y tiene costo).
- **Límites de Community**: sin webhooks salientes, sin traducciones, hasta 2 entornos, un solo
  miembro y marca de Novu en la bandeja. Almacena en MongoDB.

## D2. Evento transaccional en la base del tenant

- **Decisión**: insertar `notification_event` en la misma transacción que `order_status_history`, con
  unicidad por entrada de historial.
- **Razón**: no se pierde un evento confirmado ni existe uno de una transición revertida. Una caída
  de Novu no afecta al pedido (FR-004).
- **Alternativas**: event bus de Medusa (puede perder eventos entre el commit y la publicación);
  llamar a Novu en la transacción (acopla el pedido a un servicio externo).

## D3. Gateway con aislamiento por tenant

- **Decisión**: solo `admin-api` posee `NOVU_SECRET_KEY`. Cada tenant tiene un token propio, cuyo hash
  guarda la plataforma. El gateway construye todos los identificadores y nunca acepta uno recibido.
- **Razón**: la clave de Novu alcanza a todos los tenants del entorno. El hash permite autenticar sin
  leer secretos, algo que `DockerSecretStore` no permite entre procesos.
- **Selección de integración**: email y SMS usan `overrides.<canal>.integrationIdentifier` explícito.
  Si no existe o está inactiva, el paso falla sin usar la primaria. *Probado en Novu 3.21.0.*
- **No hay segunda barrera en Novu**: las condiciones por context no se aplican cuando el identificador
  es explícito (una integración con la condición de otro tenant envió igual). Además, la primera
  integración de un canal queda como primaria. El aislamiento depende solo de que el gateway construya
  los identificadores; sus pruebas de contrato lo cubren. *Probado en Novu 3.21.0.*
- **Telegram**: Novu ignora `overrides.chat.integrationIdentifier` y usa el chat vinculado al
  suscriptor. Como el suscriptor lleva el prefijo del tenant, el aislamiento se mantiene, pero la
  vinculación siempre debe crearse con la integración `{tenant_id}-telegram`. *Probado en Novu 3.21.0.*
- **Enlace de Telegram**: Novu registra el webhook del bot al crear el primer enlace y exige una
  `API_ROOT_URL` HTTPS pública; sin ella responde `400`. El enlace vale 10 minutos y un solo uso.
  *Probado en Novu 3.21.0 con la API de Telegram simulada.*
- **Alternativas**: solo condiciones por contexto (si ninguna coincide, email y SMS usan la
  integración primaria, que podría ser de otro); un entorno de Novu por tenant (Community admite 2).

## D4. Credenciales custodiadas por Novu

- **Decisión**: el valor viaja Medusa → gateway → Novu y se guarda solo ahí, cifrado con
  `STORE_ENCRYPTION_KEY`. El tenant conserva canal, estado, fechas y actor.
- **Razón**: concilia AC-004.2 con la Constitución 3.6: Novu actúa como almacén de secretos de estas
  credenciales. Una segunda copia agregaría exposición y problemas de sincronización.
- **Alternativas**: copia maestra en el gestor propio (duplica secretos; Docker secrets no se puede
  releer).
- **Consecuencia**: `STORE_ENCRYPTION_KEY` y MongoDB deben respaldarse juntos.

## D5. Un trigger por envío y reintentos propios

- **Decisión**: cuatro workflows de un paso: `deliver-in-app`, `deliver-email`, `deliver-sms` y
  `deliver-chat`. Cada fila de envío origina un trigger. Los fallos temporales se reintentan a 1, 5,
  15, 60 y 240 minutos (6 intentos en total).
- **Razón**: Novu documenta un solo intento por envío, incluso ante 429 o 503, y no hace failover.
- **Idempotencia**: `Idempotency-Key` y `transactionId` = `{delivery_id}:{attempt}`. Si la respuesta
  se pierde, se repite el mismo número de intento y se consulta el resultado antes de crear otro.
- **Alternativas**: un workflow con varios pasos (no permite reintentar un canal sin repetir los
  demás).

## D6. Resultado por consulta

- **Decisión**: consultar los mensajes por `transactionId` a los pocos segundos y luego cada minuto.
- **Razón**: Community no tiene webhooks salientes.
- **Semántica**: "entregado" significa aceptado por el proveedor o guardado en la bandeja. No prueba
  la lectura ni la llegada al dispositivo.
- **Clasificación**: destinatario inválido o credencial rechazada es permanente; timeout, 429 y 5xx
  son temporales; lo desconocido se reintenta como máximo 2 veces.
- **Estado prematuro**: el mensaje figura como `sent` antes de la respuesta del proveedor. Solo se informa
  `delivered` si el paso está `completed`. *Probado en Novu 3.21.0 con SMTP, Twilio y Telegram.*

## D7. Preferencias en la base del tenant

- **Decisión**: guardar preferencias en el tenant y resolver ahí los canales. Los workflows de Novu
  se crean como no editables por el suscriptor.
- **Razón**: lo establece la Constitución 1.5.0 (3.6); ver "Seguimiento de Complejidad" en [plan.md](plan.md).

## D8. Bandeja y conexión por pedido

- **Decisión**: dos suscriptores de Novu. `{tenant}:o:{order}` para la bandeja y `{tenant}:c:{consumer}`
  para email, SMS y Telegram. El estado conectado es `isOnline` del suscriptor del pedido.
- **Razón**: un enlace compartido solo expone ese pedido, y tener abierta la página de un pedido no
  cuenta como conexión para otro. Telegram se vincula una vez por consumidor.
- **Autenticación**: token de suscriptor de corta vida, emitido por el gateway tras validar el enlace.
  Community los admite con `IS_SUBSCRIBER_TOKENS_ENABLED=true` en `api` y `ws`, y `ws` necesita
  `API_ROOT_URL`. El 2026-12-24 se decidió esperar una versión que los trajera. *Probado en Novu 3.23.0 (2026-12-31).*
- **Vigencia**: 5 minutos, renovados por la página. Tras una caída de `novu-ws`, `isOnline` queda en verdadero para
  páginas ya cerradas y se perdería el email. Por eso conectado significa `isOnline` **y** un acceso vigente, guardado en
  el Redis de la plataforma.
- **Publicación**: Novu se sirve en `/novu`, en el host de seguimiento, para no abrir la CSP a otro origen. Solo tres rutas.
- **Alternativa descartada**: el gateway valida el enlace, abre la sesión en Novu con HMAC y entrega a
  la página solo el token de esa sesión, que dura 1 hora. La firma no sale del servidor, porque no
  vence. No depende de esa versión, pero la página usaría la API y el socket de Novu en lugar de `@novu/js`. Probado en 3.21.0 con un
  cliente de socket, no en un navegador.
- **Credenciales**: la bandeja la provee Novu y no necesita credenciales del comerciante. Queda
  disponible desde el alta y el `admin` puede desactivarla. Esto precisa el alcance de "credenciales
  de bandeja en tiempo real" de la historia 2.
- **Comerciante** (2026-12-29): su bandeja no usa Novu. La guarda su Medusa, así un aviso no se pierde si el
  servicio de notificaciones no responde. Ver D6 en `specs/007-user-panel/research.md`.
- **Alternativa**: un suscriptor por consumidor (el enlace de un pedido mostraría avisos de otros).

## D9. Enlace personal derivado

- **Decisión**: token `{link_id}.{HMAC-SHA256(secreto del tenant, link_id:version)}`, un enlace por
  pedido. Se revoca aumentando `version`. La URL es `https://{TRACKING_HOST}/{slug}#{token}`;
  `TRACKING_BASE_URL` la reemplaza cuando no hay TLS, como en desarrollo.
- **Razón**: puede regenerarse para cada aviso o para el comerciante sin guardar el token. El
  fragmento no se envía al servidor, por lo que no queda en registros de acceso; la página lo manda en
  un encabezado.
- **Alternativas**: token aleatorio con hash (no puede volver a mostrarse); JWT (no revocable sin
  estado, y más largo).

## D10. Identidad del consumidor

- **Decisión**: usar el primer dato disponible: canal e id externo, email, teléfono o el propio
  pedido. No se unifican identidades entre canales de venta.
- **Razón**: los datos son opcionales y pueden venir enmascarados; unir mal expondría pedidos ajenos.
- **Consecuencia**: una misma persona puede tener preferencias distintas en Rappi y PedidosYa.

## D11. Despacho sin servicio nuevo

- **Decisión**: despertar al dispatcher tras el commit y, como respaldo, un job por minuto. Las filas
  se toman con `FOR UPDATE SKIP LOCKED` y un arriendo de 2 minutos, mayor que el timeout del gateway.
- **Razón**: cumple los 2 s en el camino normal y se recupera tras un reinicio.
- **Alternativa**: broker por tenant (otro servicio para un volumen bajo).

## D12. Suspensión

- **Decisión**: el gateway rechaza con `409 TENANT_SUSPENDED` si el tenant está suspendido o si el
  evento es anterior a su última reactivación. El tenant cierra el envío como `suspended`.
- **Razón**: el control está fuera del contenedor del cliente. Comparar fechas cubre los eventos que
  no llegaron a intentarse durante la suspensión.

## D13. Fallos de ingesta

- **Decisión**: una tarea de Celery consulta cada minuto las entregas agotadas de Convoy y las publica
  en el Medusa del tenant. Se agrupan por canal, motivo y hora.
- **Razón**: esos fallos ocurren antes de Medusa. El mapeo faltante no se incluye: el pedido sí
  ingresa y ya tiene su alerta.
- **Detalle**: cada corrida relee las últimas 6 horas y repite lo ya informado. El tenant conserva un
  solo evento por grupo, así que no hace falta guardar qué se informó y una caída corta no pierde avisos.

## Riesgos

| Riesgo | Mitigación |
|---|---|
| Comportamiento distinto en Community | Smoke previo con las 5 verificaciones del plan |
| Novu agrega memoria y MongoDB al host | Perfil `integrations`; el modo `fake` cubre el desarrollo diario |
| Los canales de venta no informan contacto | El comerciante comparte el enlace (FR-029) |
| Contacto enmascarado por el marketplace | Validar formato; el rechazo del proveedor es permanente |
| API pública nueva | Respuestas mínimas, límite de solicitudes y rutas permitidas explícitas |

## Fuentes

- [Reintentos de entrega](https://docs.novu.co/platform/developer/delivery-retries)
- [Condiciones de integración](https://docs.novu.co/platform/integrations/integration-conditions)
- [Contexts](https://docs.novu.co/platform/concepts/contexts)
- [Preferencias](https://docs.novu.co/platform/concepts/preferences)
- [Self-hosted y Cloud](https://docs.novu.co/community/self-hosted-and-novu-cloud)
- [Despliegue con Docker](https://docs.novu.co/community/self-hosting-novu/deploy-with-docker)
- [Trigger de eventos](https://docs.novu.co/api-reference/events/trigger-event)
- [Listado de mensajes](https://docs.novu.co/api-reference/messages/list-all-messages)
- [Autenticación de suscriptores](https://docs.novu.co/platform/sdks/authenticate-subscribers)
- [Tokens en self-hosted](https://docs.novu.co/community/self-hosting-novu/subscriber-tokens)
- [Telegram](https://docs.novu.co/platform/integrations/chat/telegram)
