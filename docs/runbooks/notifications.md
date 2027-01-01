# Runbook — Notificaciones (Novu)

**Alcance:** SPEC-004. Cubre la instalación de Novu Community, su prueba previa, el gateway, las
credenciales, los avisos al consumidor y al comerciante, el respaldo, las métricas y qué hacer ante una
caída. Requiere Novu 3.23.0 o posterior.

## 1. Instalación local

Desde la raíz del repositorio, con las variables `NOVU_*` de `apps/admin-api/.env.example` definidas en
`apps/admin-api/.env`:

1. Levantar los servicios:

   ```powershell
   docker compose --env-file apps/admin-api/.env -f infra/compose/docker-compose.yml --profile integrations up -d --wait novu-api novu-worker novu-ws novu-dashboard
   ```

2. Crear la primera cuenta en `http://localhost:4000`. Copiar la clave y el identificador del entorno
   `Development` a `NOVU_SECRET_KEY` y `NOVU_APPLICATION_IDENTIFIER`.
3. Definir `NOVU_DISABLE_USER_REGISTRATION=true` y repetir el paso 1.
4. Ejecutar el bootstrap. Se puede repetir sin duplicar nada:

   ```powershell
   apps/admin-api/.venv/Scripts/python automation/novu/bootstrap.py --env-file apps/admin-api/.env
   ```

El bootstrap crea los cuatro workflows, **exige HMAC en la bandeja** y, si `PLATFORM_SMTP_HOST` tiene
valor, crea la integración `platform-email`.

`NOVU_TOKEN_SIGNING_KEYS` es la clave con la que Novu firma los accesos a la bandeja; `.env.example` trae el comando para
generarla. En el dashboard, **API Keys → Signed subscriber tokens** permite exigir siempre un token firmado. Es un paso
manual, porque Novu no lo ofrece por API, y suma una barrera: sin él ya se rechaza a quien no presente firma ni token.

Los servicios de Novu usan cerca de 2,4 GB de memoria.

## 2. Configuración que no se debe cambiar

| Configuración | Motivo |
|---|---|
| `IS_API_IDEMPOTENCY_ENABLED=true` | Novu la trae desactivada. Repetir solo el `transactionId` envía dos veces. |
| HMAC en la integración de bandeja | Novu no lo exige por defecto: sin él, cualquiera que conozca un `subscriberId` abre esa bandeja. |
| `NOVU_SAFE_OUTBOUND_ALLOW` vacío en producción | Novu bloquea proveedores en direcciones privadas. |
| `NOVU_STORE_ENCRYPTION_KEY` respaldada junto con MongoDB | Sin ella no se pueden leer las credenciales guardadas. |

## 3. Prueba previa

Ejecutar antes del primer despliegue y después de cada actualización de Novu. Requiere
`NOVU_SAFE_OUTBOUND_ALLOW=novu-smoke-mailpit` en `api` y `worker`.

```powershell
docker run -d --rm --name novu-smoke-mailpit --network platform -p 127.0.0.1:8025:8025 axllent/mailpit
```

```powershell
apps/admin-api/.venv/Scripts/python automation/novu/smoke.py --env-file apps/admin-api/.env
```

```powershell
docker stop novu-smoke-mailpit
```

### Resultados: Novu 3.21.0, 2026-12-23

| Prueba | Resultado |
|---|---|
| Trigger con context `tenant` | Pasa: Community lo acepta |
| Email con integración inexistente o inactiva y una primaria activa | Pasa: falla y la primaria no envía |
| SMS con integración inexistente y una primaria activa | Pasa: falla y la primaria no se usa |
| Dos tenants, cada uno con su integración | Pasa: cada correo sale solo por la propia |
| Mensajes por `transactionId` | Pasa: devuelve estado, `errorId` y `errorText` |
| Repetir `Idempotency-Key` con el mismo contenido | Pasa: un solo correo |
| Repetir `Idempotency-Key` con otro contenido | Responde `422` |
| Repetir `transactionId` sin `Idempotency-Key` | **Envía dos correos** |
| `isOnline` al conectar y desconectar | Pasa: cambia a verdadero y vuelve a falso |
| Registrar un `chat_id` de Telegram por API | Pasa el registro. **Falta probar un envío con un bot real** |
| Token de suscriptor | **No disponible**: el endpoint responde `404` |

**Tokens de suscriptor.** Desde la 3.23.0 funcionan en Community; los resultados están más abajo.

**Integración inexistente.** No genera ningún mensaje, así que `GET /v1/messages` devuelve una lista
vacía. El motivo está en `GET /v1/notifications?transactionId=...` (`jobs[].executionDetails`).

**Email inválido.** Novu responde `201` al trigger y descarta el envío: no crea mensaje ni ejecución.
El gateway debe validar el email antes de enviarlo.

**Campos opcionales.** Un aviso `in_app` con `redirect` vacío o un correo sin asunto son aceptados y
luego fallan con `Bridge execution failed`. Por eso el enlace viaja en `data.action_url` y el gateway
rechaza un correo sin asunto con `422`.

**Estado prematuro.** Novu guarda el mensaje como `sent` antes de que el proveedor responda y lo cambia a
`error` cerca de un segundo después. Un envío solo cuenta como entregado si su paso figura como
`completed` en `GET /v1/notifications`.

**Aislamiento.** Novu no ofrece una segunda barrera: con una integración explícita ignora sus
condiciones por context. No enviar avisos a Novu por fuera del gateway.

### Resultados: Novu 3.23.0, 2026-12-31

`smoke.py` pasa completo. Cambia respecto de la 3.21.0:

| Prueba | Resultado |
|---|---|
| Token de suscriptor | Pasa: abre solo su pedido. Uno alterado o vencido responde `401` |
| `subscriberId` sin firma o con una incorrecta | Pasa: `400` |
| Repetir `transactionId` sin `Idempotency-Key` | Varía: en una corrida salió un correo y en otra dos. La clave sigue siendo necesaria |

La conexión en vivo se prueba aparte, con `@novu/js` y tokens que vencen durante la prueba. Tarda unos 80 segundos:

```powershell
node --env-file=apps/admin-api/.env automation/novu/inbox-smoke.mjs
```

Llegaron 15 de 15 avisos, con mediana de 124 ms y p95 de 380 ms, en la máquina local y sin carga. Ninguno llegó a otro
pedido y la conexión siguió después de vencer el primer token. En una corrida anterior, con la máquina ocupada, un aviso
tardó 2,5 s.

**Texto escapado.** Novu guarda el cuerpo de la bandeja como HTML (`&` pasa a `&amp;`). El texto original viaja en
`data.text` y la página muestra ese. No usar `disableOutputSanitization`: los avisos sin asunto fallan.

**Conexión que no se cierra.** Si `novu-ws` se detiene de golpe, Novu deja `isOnline` en verdadero sin límite para las
páginas que se cerraron mientras tanto. Por eso `admin-api` cuenta a alguien como conectado solo si además tiene un acceso
vigente, que dura 5 minutos y la página renueva. Lo guarda en Redis; sin Redis, los avisos salen por email.

## 4. Gateway

Los tenants envían avisos por `admin-api`, en `/internal/notifications`, con el encabezado
`X-Notifications-Token`. El tenant sale del token; la plataforma guarda solo su hash. Las rutas
`/internal/` no deben publicarse en internet: solo se usan dentro de la red `platform`.

El alta registra cada tenant nuevo en el paso `notifications_setup`. El rollback revoca su token y borra
sus integraciones de Novu.

## 5. Habilitar tenants existentes

Los tenants creados antes del gateway no tienen token. La tarea `admin_api.enable_notifications` genera
sus secretos, los registra y **reemplaza sus contenedores uno por vez**: cada tenant queda fuera de
servicio mientras arranca el nuevo. No está programada. Antes de ejecutarla, publicar la imagen de
Medusa con la migración de notificaciones y aplicar `alembic upgrade head`.

```powershell
docker compose --env-file apps/admin-api/.env -f infra/compose/docker-compose.yml exec admin-worker celery -A admin_api.workers.celery_app call admin_api.enable_notifications
```

El resultado queda en el registro de `admin-worker`:

| Resultado | Significado | Acción |
|---|---|---|
| `enabled` | Contenedor nuevo y sano | Ninguna |
| `skipped` | No se pudo leer un secreto o falta un dato. El contenedor no se tocó | Revisar el código de error |
| `failed` | El contenedor nuevo falló. Se restauró el anterior y la tarea se detuvo | Corregir la causa y repetir |

Repetirla solo procesa los tenants pendientes. Si se interrumpe, el contenedor anterior queda detenido con
el sufijo `-previous`; al repetir la tarea se conserva hasta que el nuevo esté sano.

## 6. Credenciales del comerciante

Un usuario `admin` las administra en el [Panel Usuario](user-panel.md#avisos-a-compradores) o en
`/internal/notifications/channels` de su Medusa. El valor
pasa por el gateway y queda solo en Novu, en la integración `{tenant_id}-{canal}`.

- **Rotar:** guardar las credenciales nuevas sobre las anteriores. El siguiente aviso ya las usa. Un canal
  deshabilitado sigue deshabilitado.
- **SMTP:** con el puerto 465, `secure` va en verdadero. Con 587, en falso: la conexión pasa a TLS si el
  servidor lo ofrece.
- **Probar:** se hace un solo intento y se espera su resultado hasta 10 segundos. Para Telegram, el destino
  es el `chat_id` de una conversación ya iniciada con el bot.

| Motivo de una prueba fallida | Qué revisar |
|---|---|
| `CREDENTIALS_REJECTED` | Usuario, contraseña o token |
| `INVALID_RECIPIENT` | Destino de la prueba |
| `PROVIDER_UNAVAILABLE` | Host y puerto, o caída del proveedor |
| `PROVIDER_REJECTED` | Otro rechazo del proveedor, o un host en una red privada |

Cada alta, reemplazo, baja y prueba queda en `notification_credential_audit`, sin valores. En una prueba,
`accepted` significa que Novu la aceptó; el resultado final está en `notification_delivery` del tenant.
Mientras el tenant está suspendido no se pueden cambiar credenciales.

## 7. Avisos al consumidor y página de seguimiento

Cada cambio de estado guarda un evento en la misma transacción. Después, el Medusa del tenant crea los
envíos y los manda al gateway. Un job por minuto retoma lo que quedó pendiente.

| Estado de `notification_delivery` | Significado |
|---|---|
| `pending` | Sin enviar o a la espera de un reintento; `next_attempt_at` dice cuándo |
| `sent` | Novu lo aceptó. Se consulta el resultado a los pocos segundos y luego una vez por minuto |
| `delivered` | El proveedor lo aceptó o quedó en la bandeja. No prueba que se haya leído |
| `failed` | Rechazo permanente o intentos agotados. `RESULT_UNKNOWN`: pasaron 24 horas sin conocer el resultado y no se repite, para no duplicarlo |
| `expired` | Pasaron 24 horas (`TTL_EXCEEDED`) o el pedido ya cambió otra vez (`SUPERSEDED`) |
| `unavailable` | El pedido no tiene contacto válido o el comercio no tiene un canal habilitado |
| `suspended`, `disabled` | Tenant suspendido, o evento desactivado (`order.created` por defecto) |

**Reintentos.** Un fallo temporal del proveedor se reintenta a 1, 5, 15, 60 y 240 minutos; uno desconocido,
dos veces. Si el gateway o Novu no responden, se repite el mismo intento cada minuto sin consumir otro. Un
rechazo permanente, como `CREDENTIALS_REJECTED`, no se reintenta: corregir las credenciales sirve para los
avisos siguientes.

**Qué no llegó.** Un `admin` lo consulta en `GET /internal/notifications/deliveries`, con los filtros
`status`, `order_id` y `delivery_id`. El destino figura enmascarado.

**Página.** Con `TRACKING_HOST` vacío no se publica nada y los avisos salen sin enlace. El worker escribe
las rutas de Traefik:

- `tracking-page.yaml`: la página, común a todos los tenants.
- `tracking-{slug}.yaml`: tres operaciones, cada una con su límite por minuto y por dirección. Se crea en
  el alta y se corrige en la reconciliación, cada hora.

| Operación en `/api/{slug}/tracking` | Límite |
|---|---|
| `GET` | 60 |
| `PUT /preferences` | 20 |
| `POST /telegram-link` | 6 |

Al suspender o reactivar un tenant, la propia operación retira o publica la ruta. Ver
[license-suspension.md](license-suspension.md).

Si Traefik queda detrás de otro proxy, todas las solicitudes llegan con la misma dirección y comparten el
límite. En ese caso, configurar `forwardedHeaders.trustedIPs` y `ipStrategy` antes de publicar.

| La página muestra | Causa |
|---|---|
| "Este enlace no está disponible" | Token inválido, vencido o revocado (`410`), o ruta sin publicar (`404`) |
| "No pudimos cargar el pedido" | Medusa no responde o se superó el límite (`429`) |
| "No pudimos generar el enlace de Telegram" | Token del bot inválido, Novu sin URL HTTPS pública o límite superado. Buscar `notification_telegram_link_failed` en `admin-api` |

**Preferencias.** El consumidor las cambia en la misma página, por comercio, y valen desde el evento
siguiente. Sin elección, `order.created` no se avisa; los demás aparecen en la página si está abierta y, si no,
salen por email.

**Avisos en la página.** Pide un acceso a `POST /api/{slug}/tracking/inbox-session`, que solo sirve para ese pedido, y se
conecta a Novu por el mismo host, en `/novu`. Traefik publica solo tres direcciones de Novu: `POST /novu/v1/inbox/session`,
`GET /novu/v1/inbox/notifications` y `/novu/socket.io/`. Si algo de esto falla, la página sigue mostrando el pedido, sin la
sección de avisos. Al revocar el enlace o suspender el comercio no se emiten accesos nuevos: el último vence en 5 minutos.

**Telegram.** Para vincular un chat, Telegram tiene que llegar a Novu. `NOVU_PUBLIC_API_URL` debe ser una
dirección HTTPS pública que publique `POST /v1/integrations/{integración}/{entorno}/webhook`; con
`http://localhost:3000` la vinculación falla y el resto de los canales funciona. El bot no puede usar otro
webhook: Novu lo reemplaza. Si el consumidor bloquea el bot, el envío falla con `INVALID_RECIPIENT`, se
borra la vinculación y los avisos vuelven al email.

**Compartir o revocar el enlace.** Un `admin` o `write` usa `POST` y `DELETE` en
`/internal/notifications/orders/{order_id}/tracking-link`. Después de revocar, los avisos salen sin
enlace hasta que alguien pida otro con `POST`; el anterior no vuelve a funcionar. Un enlace vencido no se
renueva (`410`).

## 8. Avisos al comerciante

Los usuarios `admin` y `write` reciben en la aplicación los pedidos nuevos, las cancelaciones y los
fallos definitivos de ingesta. No hace falta ninguna credencial del comerciante. Los guarda el Medusa de su
comercio junto con el hecho, sin pasar por Novu: ver [Panel Usuario](user-panel.md#avisos).

**Email.** Está desactivado por defecto y cada persona lo activa para sí misma en Mi
cuenta, o con `PUT /internal/notifications/me/preferences` y `{"email_enabled": true}`. Sale por la integración
`platform-email`: completar `PLATFORM_SMTP_*` y ejecutar el bootstrap. Sin ella, esos emails fallan.

**Fallos de ingesta.** `admin-worker` ejecuta `admin_api.report_ingestion_failures` cada minuto. Lee en
Convoy las entregas agotadas de las últimas 6 horas y las informa al Medusa de cada tenant activo, con un
aviso por canal, motivo y hora.

| Síntoma | Causa |
|---|---|
| `ingestion_failures_not_reported` con `CONVOY_UNAVAILABLE` | Convoy no responde; la corrida se corta y la siguiente lo reintenta |
| El mismo evento con `INGESTION_FAILURE_NOT_REPORTED` | El Medusa del tenant rechazó el informe; con una imagen anterior a esta función responde `404` |
| Un envío `failed` / `RECIPIENT_REVOKED` | La persona perdió el rol o fue eliminada antes del envío |

Prueba del 2026-12-24 con Convoy, Medusa y Novu reales: tres webhooks agotados y dos corridas de la tarea
generaron un solo aviso, dos entregas en la aplicación (entonces por Novu) y un email de la plataforma.

## 9. Puesta en marcha

1. Definir las variables `NOVU_*`, `PLATFORM_SMTP_*`, `TRACKING_HOST` y `TRACKING_BASE_URL`. En
   producción, `TRACKING_BASE_URL` va con HTTPS y `NOVU_SAFE_OUTBOUND_ALLOW` queda vacía.
2. Instalar Novu y ejecutar el bootstrap (sección 1) y la prueba previa (sección 3).
3. Construir `medusa-tenant` y el resto de las imágenes, y aplicar `alembic upgrade head`.
4. Levantar `admin-fastapi`, `admin-worker`, `tracking-page` y `user-panel`.
5. Habilitar los tenants existentes (sección 5). Los nuevos quedan listos en el alta.
6. Comprobar que `/internal/` no responde desde internet.

## 10. Respaldo y restauración

Las credenciales de los comerciantes existen solo en Novu: cifradas en MongoDB con
`NOVU_STORE_ENCRYPTION_KEY`. **La base y la clave se respaldan y restauran juntas**; una sin la otra
obliga a cada comerciante a cargar sus credenciales otra vez. Guardar la clave en el gestor de secretos,
en un lugar distinto del respaldo de la base.

```powershell
docker compose --env-file apps/admin-api/.env -f infra/compose/docker-compose.yml exec novu-mongodb sh -c 'mongodump --quiet --username "$MONGO_INITDB_ROOT_USERNAME" --password "$MONGO_INITDB_ROOT_PASSWORD" --archive=/tmp/novu.archive --gzip'
```

```powershell
docker compose --env-file apps/admin-api/.env -f infra/compose/docker-compose.yml cp novu-mongodb:/tmp/novu.archive ./novu.archive
```

Para restaurar: detener `novu-api` y `novu-worker`, copiar el archivo al contenedor, ejecutar
`mongorestore --drop` con los mismos parámetros y levantar los servicios con la clave original. Después,
probar un canal de un comerciante. El archivo contiene contactos: borrarlo del contenedor y de la máquina
local una vez guardado.

El Redis de Novu solo tiene trabajos en curso. Si se pierde, los envíos `sent` sin resultado se cierran a
las 24 horas como `RESULT_UNKNOWN`.

## 11. Rotación

| Secreto | Cómo | Efecto |
|---|---|---|
| Credenciales de un comerciante | Sección 6 | Ninguno |
| `NOVU_SECRET_KEY` | Regenerarla en el dashboard de Novu y recrear `admin-fastapi` y `admin-worker` | Mientras tanto los avisos esperan y se repite el mismo intento |
| `NOVU_TOKEN_SIGNING_KEYS` | Reemplazarla y recrear `novu-api` | Los accesos abiertos dejan de servir; la página pide otro |
| `NOVU_STORE_ENCRYPTION_KEY` | No cambiarla: Novu no vuelve a cifrar lo guardado | Se pierden todas las credenciales |
| Token del gateway o secreto de enlaces de un tenant | No hay una operación para rotarlos | Cambiar el segundo invalida todos los enlaces enviados |

## 12. Caídas y suspensión

| Situación | Qué pasa | Qué hacer |
|---|---|---|
| Proveedor de un comerciante caído | Su canal reintenta hasta 5 veces en unas 5 horas; los demás canales y comerciantes siguen | Nada, o avisar al comerciante |
| Novu o el gateway caídos | Los pedidos avanzan igual; los avisos esperan sin gastar intentos | Levantar el servicio. Al volver sale solo el último estado de cada pedido; lo de más de 24 horas vence |
| Tenant suspendido | El gateway responde `409` y los avisos quedan `suspended` | Nada: no se envían al reactivar, para no mandar avisos viejos |

## 13. Registros, métricas y retención

| Dato | Dónde |
|---|---|
| Intentos por canal y resultado | `admin_api_notification_attempts_total` en `GET /metrics` de `admin-api` |
| Demora desde el evento hasta que Novu lo acepta | `admin_api_notification_latency_seconds` |
| Cuánto espera cada tenant | Evento `notification_pending` del Medusa del tenant, con `pending` y `oldest_seconds`. Solo aparece si hay algo |
| Resultado de cada envío | Evento `notification_delivery`, con `tenant_id`, `delivery_id`, canal, estado, intento y motivo |

Resultados: `accepted`, `rejected` y `unavailable` al enviar; `delivered`, `failed_transient`,
`failed_unknown` y `failed_permanent` al leer la respuesta del proveedor. `/metrics` tampoco debe publicarse.

El job `notification-retention` corre a las 06:30 UTC en cada tenant y registra cuánto borró:

- Eventos cerrados de más de 90 días, con sus envíos.
- Email y teléfono de quien no tiene pedidos abiertos, enlaces vigentes ni avisos pendientes. Las
  preferencias se conservan y un pedido nuevo trae el contacto otra vez.

**No alcanza a Novu ni a los pedidos.** Novu conserva el contacto de cada suscriptor y el texto de los
avisos, y el pedido conserva los datos del comprador que informó el canal.

## 14. Validación de la Fase 8 (2026-12-24)

**Reales:** el código de alta, PostgreSQL, Docker, cinco Medusa con la imagen de producción, Convoy, Novu 3.21.0,
Traefik, la página de seguimiento y un servidor de correo de prueba. **Simulados:** Keygate y n8n; el simulador de
n8n reenvía al Medusa lo que entrega Convoy. Solo A y B usaron Convoy real, por el límite de 2 proyectos que había entonces (ver la sección 15).

| # | Resultado |
|---|---|
| 1, 2, 3, 5, 6 | Pasan |
| 4 | Pasa desde el 2026-12-31, con Novu 3.23.0 (ver la sección 16) |
| 7 | **Sin probar:** requiere un bot real de Telegram |
| 8 | Pasa con la bandeja en lugar de Telegram; el email salió al volver el SMTP |
| 9 | Pasa: la transición tardó 31 ms con la API de Novu detenida |
| 10, 11, 13, 14, 15 | Pasan |
| 12 | Pasa: 6 entregas agotadas, un aviso agrupado para `admin` y otro para `write` |

**Rendimiento** con 5 tenants, 50 pedidos nuevos a 2 por segundo y 100 transiciones a 4 por segundo:

| Destinatario | Avisos | Mediana | p95 | Máximo | Objetivo (p95) |
|---|---|---|---|---|---|
| Consumidor | 100 | 0,15 s | 0,18 s | 0,37 s | 2 s |
| Comerciante | 100 | 0,21 s | 0,31 s | 0,39 s | 5 s |

Se mide hasta que Novu crea el mensaje, no hasta que se ve en pantalla. En una ráfaga de 100 pedidos en pocos
segundos, Novu procesó cerca de 10 avisos por segundo y la mediana subió a 16 s: con un solo `novu-worker`, un
pico así no cumple el objetivo.

**Auditoría:** el contenedor del tenant no tiene ninguna variable de Novu; las rutas internas y `/metrics` no
responden por Traefik; los registros de Traefik, `admin-api` y Medusa no contienen claves, tokens, emails ni
teléfonos. Las etiquetas de Traefik del tenant excluyen `/internal` y `/public`.

Errores que solo aparecieron con servicios reales, ya corregidos:

- Compose no tenía `convoy-agent`: los webhooks se aceptaban y nunca se entregaban.
- Medusa no compila carpetas llamadas `test`: la prueba de un canal pasó a `/channels/{channel}/test-message`.

Pendiente antes de producción: Compose publica en todas las interfaces los puertos de PostgreSQL, Redis, Convoy,
Keygate y n8n. `admin-api` y Novu solo escuchan en `127.0.0.1`.

## 15. Validación del proyecto compartido (2026-12-24)

**Reales:** el código de alta, PostgreSQL, Docker, Medusa con la imagen de producción, Convoy sin licencia y n8n
Community 3.7.5. **Simulados:** Keygate y Novu. Tres tenants dados de alta a la vez, con slugs que empiezan
igual, y dos canales cada uno.

- Un solo proyecto de Convoy, y objetos propios para cada tenant y canal.
- Con el mismo `event_id` y número de pedido en los tres, cada Medusa recibió solo su pedido. El webhook pasó por
  Convoy y por el workflow real de n8n, que verificó la firma.
- La firma de un tenant no sirve en otro, y n8n rechaza una llamada sin la firma de Convoy.
- Métricas y entregas muestran solo lo propio.
- Al borrar un tenant, los otros dos conservan todo y siguen recibiendo pedidos. Repetir el borrado no falla.

**A tener en cuenta:** con la máquina muy cargada, n8n tardó más de 20 segundos en responder y las tres altas
fallaron con `N8N_UNAVAILABLE`. El alta no reintenta sola: hay que limpiar el intento y repetirla.

## 16. Validación de los avisos en la página (2026-12-31)

Con la demo local y Novu 3.23.0, actualizada desde la 3.21.0 sin perder datos, y la página abierta en un navegador:

| Caso | Resultado |
|---|---|
| Página abierta y cambio de estado | El aviso aparece solo entre 0,8 y 1,1 s después, sin email |
| Página cerrada y cambio de estado | Sale el email |
| Reinicio de `novu-ws` con la página abierta | Se reconecta sola y el aviso siguiente llega |
| `novu-ws` detenido de golpe y página cerrada | Sale el email, aunque Novu siga informando `isOnline` |
| Página abierta más de 5 minutos | Renueva el acceso sola a los 4 minutos y sigue recibiendo avisos |
| Otras direcciones de Novu por el host de seguimiento | `404` |
