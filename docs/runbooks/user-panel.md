# Panel Usuario

Aplicación del comerciante para web y Android (`apps/user-panel`). Habla directo con el Medusa de su comercio, en
`/api/{comercio}/` del dominio de la aplicación.

## Puesta en marcha

1. Completar las [variables](#variables) en `apps/admin-api/.env`.
2. Construir y levantar los servicios. La aplicación está en el perfil `integrations`:

   ```bash
   docker compose --env-file apps/admin-api/.env \
     -f infra/compose/docker-compose.yml --profile integrations up --build -d
   ```

3. Reemplazar el contenedor de cada comercio que ya existía por uno de la imagen nueva de Medusa:
   [procedimiento](license-suspension.md#actualizar-los-contenedores-medusa-ya-creados). Hacerlo **después** de completar
   las variables: cada contenedor recibe `USER_PANEL_BASE_URL` al crearse y, sin él, rechaza los cambios hechos desde la
   web con `INVALID_ORIGIN`. Las migraciones se aplican solas.
4. Desde el Panel Admin, generar una contraseña temporal para una cuenta `admin` de cada comercio y entregarla.

La ruta de cada comercio se publica con su alta y, para los anteriores, en la sincronización de cada hora. Para no
esperar:

```bash
docker compose --env-file apps/admin-api/.env -f infra/compose/docker-compose.yml \
  exec admin-worker celery -A admin_api.workers.celery_app call admin_api.reconcile_ingestion_tenants
```

## Variables

En `apps/admin-api/.env`:

| Variable | Para qué |
|---|---|
| `USER_PANEL_HOST` | Dominio de la aplicación. Vacío: no se publica |
| `USER_PANEL_BASE_URL` | Dirección completa, solo si no es `https://{USER_PANEL_HOST}`. Fuera de local debe ser `https` |
| `SUPPORT_CONTACT` | Contacto que ve un comercio suspendido |

## Comprobaciones previas (2026-12-28)

Con PostgreSQL, Redis, Traefik 3.1 y un Medusa descartables, y rutas de prueba en `/panel`:

| Comprobación | Resultado |
|---|---|
| Rutas internas de Medusa | 21 direcciones con `..`, dobles barras, barras invertidas y caracteres codificados, con el token interno correcto: ninguna llegó a `/internal`, `/admin`, `/store` ni `/auth` |
| Control | La misma ruta interna, pedida directo al contenedor, responde `200` |
| Cookie con `Path=/api/{comercio}` | Vuelve a ese comercio y no se envía a otro |
| 30 ingresos simultáneos, calculados de a dos | Todos responden. Pico de 281 MB de los 512 MB. El último espera 7 segundos |

Traefik 3.1 no resuelve los `..`: los pasa como están y es Medusa quien no los reconoce. Para no depender de eso, la ruta
publicada debe rechazar toda dirección con `..`, `//` o barras codificadas.

## Publicación

El worker escribe `user-panel.yaml` al arrancar, y `user-panel-{comercio}.yaml` con el alta de cada comercio. La
sincronización de cada hora vuelve a escribir la de los comercios activos y suspendidos; solo deshacer un alta la borra.

| Dirección | Destino | Límite por dirección IP |
|---|---|---|
| `POST /api/{comercio}/session`, `PUT /api/{comercio}/me/password` | `/panel` de su Medusa | 10 por minuto |
| `/api/{comercio}/…` | `/panel` de su Medusa | 600 por minuto |
| `/api/…` de un comercio que no existe | Contenedor `user-panel`, que responde 401 | 10 por minuto |
| El resto | Contenedor `user-panel` | — |

`/panel` tampoco sale por el dominio propio de cada comercio. Un comercio dado de alta antes de esta versión conserva las
etiquetas viejas de su contenedor hasta que se lo vuelve a crear con la imagen nueva.

### Comprobación de la base (2026-12-28)

Con Traefik 3.1, las dos imágenes y rutas de prueba en `/panel`, todo descartable:

| Comprobación | Resultado |
|---|---|
| Migración 6 en la imagen de Medusa | Aplicada |
| Sin sesión, sesión revocada, contraseña temporal, rol insuficiente, otro origen | `401`, `401`, `403`, `403`, `403` |
| Consulta repetida sin cambios | `304` |
| 10 direcciones manipuladas con el token interno correcto | Ninguna llega a `/internal` ni a `/admin` |
| 14 ingresos seguidos | 10 respondidos y 4 con `429`, también con otras mayúsculas o barra final |
| Comercio suspendido | `403` con sesión, `401` sin sesión |
| Aplicación web | Abre sin bloqueos de su política de seguridad |

## Ingreso

La persona escribe el identificador de su comercio (el que muestra el Panel Admin), su correo y su contraseña. El equipo
recuerda solo el comercio y, en Android, la sesión en el almacenamiento protegido del sistema.

| Situación | Qué hacer |
|---|---|
| "Los datos no son correctos o el acceso está bloqueado" | Es el mismo texto para todo rechazo. Revisar los datos o esperar 15 minutos |
| Cuenta bloqueada por 5 fallos seguidos | Esperar 15 minutos, o generarle otra contraseña temporal desde el Panel Admin |
| Contraseña olvidada, o temporal vencida a los 7 días | Generar otra desde el Panel Admin. Cierra todas las sesiones de esa cuenta |
| Teléfono perdido | "Cerrar todas las sesiones" en Mi cuenta |

La base de cada comercio guarda en `panel_activity` los ingresos, rechazos, bloqueos y cambios, con la referencia que ve
la persona. Los intentos sobre cuentas que no existen, están bloqueadas o fueron revocadas quedan solo en los registros
de su contenedor, como `panel_access_rejected`.

### Comprobación del ingreso (2026-12-28)

Con Traefik 3.1, las dos imágenes, dos comercios y todo descartable:

| Comprobación | Resultado |
|---|---|
| Primer ingreso en la web y en el emulador de Android | Pide otra contraseña y recién después entra |
| Volver a abrir la aplicación | Sigue adentro, en los dos |
| Cookie de la web | `HttpOnly`, `SameSite=Strict`, `Path=/api/{comercio}`. No sirve en el otro comercio (`401`) |
| Suspender, reactivar y revocar la cuenta con la aplicación abierta | Se ve solo, sin recargar |
| Clave equivocada, cuenta revocada y comercio inexistente | El mismo texto |
| Quinto fallo | Rechaza también la contraseña correcta y registra `account.locked` |

## Pedidos

La aplicación consulta los pedidos cada 3 segundos y responde `304` si nada cambió. Refresca hasta los 200 más recientes de
la lista; los anteriores se cargan al bajar. Los filtros quedan en la dirección, así que un enlace los conserva. Lo que se
busca no: puede ser el nombre o el teléfono de alguien, y las direcciones quedan en el historial del navegador y en los
registros de Traefik y de Medusa. Por eso viaja en el encabezado `X-Search` y se pierde al recargar.

| Lo que se ve | Causa y salida |
|---|---|
| "El canal informa otro estado" | El canal informó un paso anterior o el pedido ya estaba cerrado. El pedido conserva el suyo |
| "Revisar en el canal" | El canal lo canceló o falló, siguió avanzando después del cierre, o informó un estado sin mapeo. Este último se resuelve con [los mapeos](order-states.md) |
| "Importe no informado", "moneda no informada" | El canal no lo mandó. No se completa con un valor supuesto. Los pedidos anteriores a esta versión pueden mostrar `0` o `USD` |
| Un pedido recibido no aparece | Quitar los filtros y revisar la recepción en el Panel Admin, en Ingesta |

El documento de identidad del comprador no se muestra ni se busca.

### Cambiar el estado

Los roles `write` y `admin` ven los próximos estados de la versión con la que se creó el pedido. Cancelar y marcar como
fallido piden confirmación y no se deshacen. **El canal de venta no se entera** de ningún cambio hecho acá.

| Lo que se ve | Causa y salida |
|---|---|
| "El pedido ya había cambiado" | Otra persona o el canal lo movió. No se aplicó nada (`409 ORDER_CHANGED`): elegir de nuevo sobre el estado actual |
| "No pudimos confirmar el cambio" | No hubo respuesta. "Reintentar" repite la misma clave, así que nunca se aplica dos veces. Si había llegado, la pantalla se corrige sola |
| No hay botones | El rol es `read`, el pedido está cerrado o falta la conexión (en ese caso se ven apagados) |

Los botones descansan 0,6 segundos después de cada cambio, para que un doble toque no avance dos pasos.

### Comprobación de los pedidos (2026-12-29)

Con Traefik 3.1, las dos imágenes y todo descartable:

| Comprobación | Resultado |
|---|---|
| Pedido nuevo con la lista abierta | Aparece en 1,2 segundos, sin recargar |
| Consultas sin cambios | `304` |
| Primer evento en "Listo", y después uno de "En preparación" | Se crea en "Listo" y lo conserva. El detalle muestra la diferencia |
| Estado sin mapeo | El pedido no cambia y pide revisarlo en el canal |
| Emulador de Android: abrir un pedido y volver con el botón atrás | La lista queda en el mismo lugar |
| Avanzar un pedido con doble toque | Un solo paso, visible en 0,1 segundos. Otra persona lo ve en 3 |
| El canal mueve el pedido con la confirmación abierta | `409`, no se aplica y se explica el estado actual |
| Cambio aplicado cuya respuesta se pierde | La pantalla lo detecta sola. Una sola entrada en el historial |
| Emulador de Android: avanzar con doble toque, cerrar la confirmación con el botón atrás y cancelar | Un paso, y después cancelado |

## Avisos

Los roles `write` y `admin` se enteran de cada pedido nuevo, cancelación y fallo definitivo de recepción. El aviso se guarda
en la base del comercio junto con el hecho, así que no depende de Novu ni del correo, y dura 90 días. Cada persona marca los
suyos como leídos. Lo que hizo una persona nace leído para ella.

Correo y sonido vienen apagados y se activan en Mi cuenta.

| Lo que se ve | Causa y salida |
|---|---|
| No suena al volver a abrir la web | El navegador no deja sonar hasta que se toca la página una vez |
| No suena en Android | La aplicación está en segundo plano: solo avisa mientras está abierta en pantalla |
| "Avisos (n)" pero ningún cartel | Ya estaban al abrir la aplicación. Solo se anuncia lo que llega después |
| "No pudimos recibir novedades de…" | Se agotaron los intentos. Revisar la recepción en el Panel Admin, en Ingesta |
| Falta el aviso de un pedido | Llegó con el comercio suspendido: queda como `suspended` en `notification_delivery` y no se muestra |

### Comprobación de los avisos (2026-12-29)

Con Traefik 3.1, las dos imágenes, todo descartable y **el servicio de correo apagado**:

| Comprobación | Resultado |
|---|---|
| Pedido nuevo con la aplicación en Mi cuenta | Cartel, contador y sonido, 3 segundos después de guardarse |
| Abrirlo desde el cartel | Queda leído para esa persona y sin leer para la otra |
| Cancelar un pedido | Se avisa a la otra persona y no a quien lo canceló |
| Fallo de recepción y tres pedidos juntos | Un solo cartel, "4 avisos nuevos", y cada uno en la lista |
| Rol `read` | No ve la sección y no se le guarda ninguno |
| Emulador de Android | Cartel en Mi cuenta, abre el pedido, y al volver a la aplicación avisa lo que llegó mientras estaba en segundo plano. El reproductor se activa; el emulador no tiene salida de audio |

## Equipo

Un `admin` maneja las cuentas de su comercio en Equipo (en el celular, dentro de Más). Son las mismas cuentas, con el mismo
límite de 3, que ve el operador en el Panel Admin. Las quitadas no cuentan y se pueden volver a agregar.

| Lo que se ve | Causa y salida |
|---|---|
| "Es la única cuenta de administración activa" | El comercio no puede quedarse sin administración (`409 LAST_ADMIN`). Alguien con contraseña temporal no cuenta hasta que elige la suya. El operador sí puede quitarla desde el Panel Admin |
| Se perdió la contraseña temporal | No se guarda en ningún lado. "Generar contraseña" da otra, cierra las sesiones de esa cuenta y anula la anterior |
| "Venció la contraseña temporal" | Pasaron 7 días sin usarla. Generar otra |
| "Los datos cambiaron mientras los veías" | Otra persona o el operador cambió el rol (`409 STALE_DATA`). Revisar el actual y repetir |

Cada cambio, también el rechazado, queda en `panel_activity` con quién lo hizo y la referencia, sin correos ni contraseñas.

### Comprobación del equipo (2026-12-29)

Con Medusa, PostgreSQL y Traefik reales, y Chromium en 1200 y 375 px.

| Prueba | Resultado |
|---|---|
| Única cuenta de administración | Sin botones para cambiarla ni quitarla |
| Alta con contraseña temporal, e ingreso con ella en otro navegador | Pide elegir una propia y entra |
| Cuarta cuenta, desde el operador | `409 MAX_USERS_REACHED` |
| Quitar a alguien que está usando la aplicación | Ve "La sesión terminó" a los 2,3 s |
| La contraseña temporal, buscada en la base y en los registros de Medusa y Traefik | No aparece |

Pendiente: repetirlo en la aplicación de Android. La compilación se cortó por falta de memoria en la máquina.

## Avisos a compradores

Un `admin` carga las cuentas desde las que salen los avisos (correo por SMTP, SMS por Twilio y un bot de Telegram), las
prueba, las pausa y las elimina. Los datos van al gateway y de ahí a Novu: Medusa no los guarda ni los registra, y la
aplicación no los vuelve a mostrar. Los errores del proveedor están explicados en
[Credenciales del comerciante](notifications.md#6-credenciales-del-comerciante).

| Lo que se ve | Causa y salida |
|---|---|
| "La prueba salió, pero falta la confirmación" | El proveedor no respondió en 8 segundos. Mirar si llegó antes de repetirla |
| "El comprador no eligió recibir este tipo de aviso" | Normal en "Pedido recibido", que está apagado hasta que el comprador lo active |
| "El comprador no tiene un contacto válido o no hay una cuenta de envío activa" | Cargar o reanudar una cuenta. Los avisos anteriores no se reenvían |
| "El seguimiento de pedidos no está habilitado" | Faltan `TRACKING_BASE_URL` o `TRACKING_LINK_SECRET` en Medusa (`503 TRACKING_NOT_CONFIGURED`) |

Reemplazar los datos de una cuenta en pausa no la reanuda. El registro muestra hasta 200 avisos y solo los de compradores;
los de un pedido anterior se ven desde ese pedido, con "Ver sus avisos".

**Enlace de seguimiento**: con rol `write` o `admin` se obtiene, comparte y anula desde el pedido. Es el mismo que llega en
los avisos. Al anularlo deja de abrir, y los avisos siguientes salen sin enlace hasta que alguien pida uno nuevo.

### Comprobación de los avisos a compradores (2026-12-29)

Con Medusa, PostgreSQL y Traefik reales, y Chromium en 1200 y 375 px. El gateway fue un reemplazo que responde como el real.

| Prueba | Resultado |
|---|---|
| Carga de las tres cuentas | El esquema del gateway real acepta lo que recibió el reemplazo |
| Prueba correcta y rechazada | Se ve el resultado y el motivo |
| Cambio de estado de un pedido | Su aviso aparece como entregado, con el destino enmascarado |
| Enlace anulado y vuelto a pedir | El primero da `410`; el segundo es distinto y abre |
| Los datos de las cuentas, buscados en la base y en los registros de Medusa y Traefik | No aparecen |

Pendiente: un envío con Novu y proveedores reales desde esta pantalla, y la aplicación de Android.

## Estados del pedido

Un `admin` agrega pasos propios, pone uno en lugar de un estado original o quita los que agregó. Antes de guardar ve cómo
queda el flujo. Cada cambio crea una versión nueva y **vale solo para los pedidos nuevos**: los anteriores conservan sus
estados y sus pasos hasta cerrarse. Las reglas están en el
[contrato del catálogo](../../specs/003-order-state-management/contracts/state-catalog-rules.md).

| Lo que se ve | Causa y salida |
|---|---|
| "No se guardó tu cambio" | Otra persona guardó antes (`409 STATE_CATALOG_VERSION_CONFLICT`). La pantalla ya muestra el flujo actual: repetir el cambio si hace falta |
| "Ya hay un estado con ese nombre" | No distingue mayúsculas (`409 STATE_KEY_CONFLICT`) |
| Un pedido viejo sigue en un estado que se quitó | Es lo esperado |
| Los pedidos no pasan solos a un estado agregado | Los canales no lo conocen: lo marca el equipo. Un reemplazo sí se aplica cuando el canal informa el original |

Un estado no se puede renombrar: se quita y se agrega con otro nombre. Los compradores ven estos nombres en sus avisos y en
la página de seguimiento.

### Comprobación de los estados (2026-12-29)

Con Medusa, PostgreSQL y Traefik reales, y Chromium en 1200 y 375 px.

| Prueba | Resultado |
|---|---|
| Agregar "Control de calidad" y poner "Embalado" en lugar de "Listo" | Un pedido nuevo pasa por los dos. El canal informa "Listo" y queda en "Embalado" |
| Dos personas a la vez | La segunda ve que no se guardó y el flujo de la primera |
| Pedido anterior a los cambios | Conserva los estados originales |
| Quitar los estados con un pedido en "Control de calidad" | Lo conserva y avanza hasta "Entregado". El siguiente pedido usa los originales |

Pendiente: repetirlo en la aplicación de Android.

## Compradores

Todos los roles buscan por nombre, teléfono o correo y ven los pedidos de cada comprador. La búsqueda no distingue acentos
y acepta el teléfono con espacios o guiones. Desde un pedido, "Ver todos sus pedidos" lleva a su comprador.

| Lo que se ve | Causa |
|---|---|
| La misma persona aparece dos veces | Compró por dos canales. No se unen, porque podrían ser personas distintas |
| Un pedido no tiene comprador en la lista | El canal no informó identificador, correo ni teléfono; un nombre solo no alcanza. Buscarlo en Pedidos |
| El teléfono o el correo no es el del último pedido | Ese pedido no lo traía: se muestra el más reciente que se conoce |
| La búsqueda encuentra a alguien con otro contacto | También busca en los datos de sus pedidos anteriores |

Al abrir un comprador se ven sus 50 pedidos más recientes. El documento de identidad no se muestra ni se busca.

### Comprobación de los compradores (2026-12-29)

Con Medusa, PostgreSQL y Traefik reales, y Chromium en 1200 y 375 px, como usuario `read`.

| Prueba | Resultado |
|---|---|
| Seis pedidos: dos de una persona por Rappi, uno suyo por Glovo, uno de otra, uno sin datos y uno solo con nombre | Tres compradores |
| Buscar "nunez", "11 5555-0000", parte del correo y el documento | Encuentra los tres primeros. El documento no da resultados ni viaja en las respuestas |
| Abrir un comprador, un pedido suyo y volver | Correcto. Un pedido nuevo aparece solo |
| 10.000 pedidos de 4.000 compradores, en la prueba con PostgreSQL | Menos de 80 ms para listar, buscar o abrir |

Pendiente: repetirlo en la aplicación de Android.

## Registro de actividad

Está en `panel_activity`, en la base de cada comercio (`medusa_` más su identificador, con `_` en lugar de `-`). Solo admite
filas nuevas y se borra al año. Guarda identificadores, nunca correos, contraseñas ni datos de compradores.

```bash
docker compose --env-file apps/admin-api/.env -f infra/compose/docker-compose.yml \
  exec postgres-tenants psql -U postgres -d medusa_pizzeria_demo
```

```sql
-- Lo último, con el correo de quien lo hizo.
SELECT a.occurred_at, p.email, a.action, a.target, a.result, a.error_code
  FROM panel_activity a LEFT JOIN panel_user p ON p.id = a.actor_id
 ORDER BY a.occurred_at DESC LIMIT 50;

-- La operación de una referencia que pasó un comercio.
SELECT * FROM panel_activity WHERE correlation_id = '<referencia>';

-- Cuentas bloqueadas ahora.
SELECT email, locked_until FROM panel_user WHERE locked_until > now();
```

Para desbloquear una cuenta sin esperar, generarle otra contraseña temporal desde el Panel Admin. Los cambios de estado de
los pedidos no están acá, sino en `order_status_history`.

## Diagnóstico por código

La aplicación muestra un texto y una referencia. El código está en la respuesta, y la referencia en el encabezado
`X-Correlation-ID`. Los demás códigos se explican solos en pantalla.

| Código | Qué revisar |
|---|---|
| `INTERNAL_ERROR` | El evento `panel_request_failed` con esa referencia, en los registros del Medusa del comercio |
| `SERVICE_UNAVAILABLE` | Traefik no llega al contenedor del comercio: está detenido o arrancando |
| `ACCESS_STATE_UNAVAILABLE` | El Medusa no puede leer su base. Buscar `tenant_access_unreadable` |
| `UNAUTHORIZED` al ingresar, con datos correctos | El comercio no existe, o falta su ruta `user-panel-{comercio}.yaml` |
| `INVALID_ORIGIN` | La dirección del navegador no es la de `USER_PANEL_BASE_URL` que recibió el contenedor. Corregirla y reemplazarlo |
| `TOO_MANY_REQUESTS` | Pasó un límite de [Publicación](#publicación). Es por dirección IP: un local entero la comparte |
| `TENANT_SUSPENDED` | [Suspensión](license-suspension.md) |
| `ORDER_STATE_HISTORY_MISSING` | [Estados](order-states.md) |
| `TRACKING_NOT_CONFIGURED`, `PROVIDER_UNAVAILABLE`, `CREDENTIALS_REJECTED` | [Notificaciones](notifications.md) |

## Aplicación de Android

Requiere JDK 17 y el SDK de Android con `platform-tools`, `build-tools`, NDK 27.1 y CMake 3.31 o posterior. El CMake 3.22 que
React Native usa por defecto falla en Windows con rutas largas; el script elige el más nuevo.

```powershell
npm run build:android -- --url https://app.example.com
```

Deja `apps/user-panel/dist/caucio.apk` (52 MB), para teléfonos con Android 7 o posterior. La dirección queda fija dentro del
archivo: para cambiarla hay que compilar de nuevo. Una dirección `http` solo se acepta con `--local`. En esta máquina tarda
entre 9 y 30 minutos, según la memoria libre. No compilar a la vez que corren las pruebas: el equipo se queda sin memoria.

**Clave de firma**: la primera compilación la crea en `apps/user-panel/.signing/`, que no se versiona. Guardar una copia de
esa carpeta fuera del equipo: sin ella, los teléfonos no aceptan una versión nueva y hay que desinstalar la anterior.

### Probar en un emulador contra el entorno local

Android no resuelve los nombres `*.localhost`. El emulador usa el Traefik local como proxy, que recibe el nombre sin
necesidad de resolverlo. Con Traefik en el puerto 28080 y el APK compilado con `--local --url http://app.localhost:28080`:

```powershell
emulator -avd caucio
adb install -r apps/user-panel/dist/caucio.apk
adb reverse tcp:28080 tcp:28080
adb shell settings put global http_proxy 127.0.0.1:28080
```

Para quitar el proxy, `adb shell settings put global http_proxy :0`. Mientras está puesto, el emulador no tiene Internet.

`caucio` es un emulador con Android 36, 2 GB de memoria y dos procesadores, definido en `~/.android/avd/`.

### Versiones de las dependencias

`react-native-worklets`, `react-native-reanimated` y `react-native-gesture-handler` no se usan directamente, pero Expo Router
las trae. Van fijas en `package.json` en las versiones de Expo 58: si npm elige las últimas, Android no compila. Antes de
actualizar, ejecutar `npx expo install --check`.

## Validación final (2026-12-29)

Con Medusa, PostgreSQL y Traefik reales, Chromium y un comercio con 10.000 pedidos y 4.000 compradores. Los tiempos son los
que ve la persona, incluida la pantalla, e incluyen dos vueltas.

| Criterio | Resultado |
|---|---|
| SC-001 Primer ingreso | 4 s entre cargar los datos, cambiar la contraseña y ver los pedidos, hecho por un programa. Falta medirlo con una persona |
| SC-002 Pedido nuevo o cambio visible | 95 % en 3,3 s o menos. El peor, 7,1 s |
| SC-003 Lista, filtro y búsqueda | 95 % en 0,3 s, 0,2 s y 0,5 s |
| SC-004 Avanzar un pedido | 2 toques. 89 de 90 en menos de 0,9 s; uno tardó 10,6 s (ver abajo) |
| SC-005 Accesos indebidos | Las 31 operaciones rechazan a quien no corresponde |
| SC-006 Todas las tareas en escritorio, celular y Android | Completo en el navegador. En Android, parcial (ver abajo) |
| SC-007 Contraseñas | Ninguna en los registros de Traefik, Medusa y la aplicación, ni en claro en la base |
| SC-008 Avisos sin el servicio de correos | Aparecen. Ver [avisos](#comprobación-de-los-avisos-2026-12-29) |
| SC-009 Seis altas a la vez con dos lugares | Entran dos |
| SC-010 Datos en el equipo | Con el navegador cerrado, su perfil no tiene pedidos ni compradores |

Lo que se busca tampoco aparece en los registros de Traefik ni de Medusa.

**Sin explicar**: el cambio de 10,6 s ocurrió en la primera vuelta, con 0,2 GB de memoria libre en la máquina. Medusa registró
10 s en esa solicitud. No se repitió en otros 75 cambios, 60 de ellos después de reiniciar Medusa, en los que se vigilaron las
esperas de la base. Si aparece en producción, buscar en los registros de Medusa solicitudes con `duration` mayor a 5000.

**Pendiente**:

- Android: Equipo, Avisos a compradores, Estados y Compradores, y el recorrido con TalkBack. La compilación necesita varios GB
  libres y la máquina no los tenía. El último APK es anterior a esas pantallas: hay que compilar uno nuevo.
- El envío real de un mensaje de prueba desde la aplicación, con Novu y un proveedor.
- iOS.
