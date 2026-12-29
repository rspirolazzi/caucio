# Runbook: Panel Admin

Puesta en marcha y operación del panel del operador (SPEC-005, `specs/006-admin-panel`). Desde el panel se
administran comercios, licencias, canales, usuarios y operadores. La consola solo hace falta para crear o
recuperar al primer administrador.

## Puesta en marcha

1. Completar las variables de [Configuración](#configuración) en `apps/admin-api/.env`.
2. Levantar los servicios y aplicar las migraciones, hasta la `0007`:

   ```bash
   docker compose --env-file apps/admin-api/.env \
     -f infra/compose/docker-compose.yml --profile integrations up --build -d
   docker compose --env-file apps/admin-api/.env -f infra/compose/docker-compose.yml \
     exec admin-fastapi alembic upgrade head
   ```

3. Crear el primer administrador, como indica [Operadores](#operadores), y entrar en `ADMIN_PANEL_BASE_URL`.

Si la plataforma ya tenía comercios, además:

4. Actualizar sus contenedores con la imagen nueva de Medusa:
   [procedimiento](license-suspension.md#actualizar-los-contenedores-medusa-ya-creados). Hasta entonces el panel
   avisa que esa instancia tiene una versión anterior. Después, generar una contraseña nueva a cada usuario.
5. Borrar las contraseñas iniciales que guardaban las versiones anteriores. Ya no se usan. Se puede repetir:

   ```bash
   docker compose --env-file apps/admin-api/.env -f infra/compose/docker-compose.yml \
     exec admin-fastapi python -m admin_api.scripts.delete_initial_passwords
   ```

## Configuración

En `apps/admin-api/.env`:

| Variable | Valor |
|---|---|
| `ADMIN_PANEL_HOST` | Nombre público del panel. En desarrollo, `admin.localhost` |
| `ADMIN_PANEL_BASE_URL` | Dirección completa que abre el operador. Solo puede ser `http` con `APP_ENV=local` |
| `OPERATOR_MFA_ENCRYPTION_KEY` | Clave que cifra el segundo factor. `.env.example` indica cómo generarla |

Guardar una copia de `OPERATOR_MFA_ENCRYPTION_KEY` junto con la de la base: sin ella, todos los operadores
tienen que configurar de nuevo su segundo factor.

La API no arranca con `APP_ENV` distinto de `local` si falta la clave, si la dirección no es `https` o si
`AUTH_MODE` es `dev`. Con `AUTH_MODE=dev` se acepta además el token fijo de `DEV_BEARER_TOKEN`. Ya no hay
ingreso con `oidc`: esas variables se pueden borrar.

### HTTPS

Fuera de `local` el panel necesita HTTPS: con él, la cookie se llama `__Host-caucio_admin_session` y el navegador
solo la envía cifrada. El Traefik de `infra/compose` escucha en el puerto 80, sin certificado. En producción hay
que terminar HTTPS delante, o agregarle un punto de entrada con certificado, y publicar ahí `ADMIN_PANEL_HOST`.
Esa configuración depende del servidor y no está incluida.

El límite de ingresos es por dirección de origen. Detrás de otro proxy, Traefik ve la dirección del proxy y todos
comparten el límite, salvo que se configure `forwardedHeaders.trustedIPs`.

### Rotar la clave del segundo factor

1. Generar otra y ponerla primero, separada por una coma: `OPERATOR_MFA_ENCRYPTION_KEY=NUEVA,ANTERIOR`.
2. Recrear `admin-fastapi`. Lo nuevo se cifra con la primera y lo anterior se sigue leyendo.
3. No quitar la anterior mientras haya operadores que configuraron su acceso con ella: no se vuelve a cifrar solo.
   Para retirarla, restablecer antes el acceso de cada uno.

Si la clave se filtró, restablecer el acceso de todos los operadores y dejar solo la nueva.

## Operadores

El primer administrador se crea en el servidor. No hay cuenta ni contraseña predeterminada:

```bash
docker compose --env-file apps/admin-api/.env -f infra/compose/docker-compose.yml \
  exec admin-fastapi python -m admin_api.scripts.operators create-admin --email <correo>
```

Muestra una sola vez una contraseña temporal, que vence a los 7 días. Con ella se entra dejando vacío el código;
el panel pide una contraseña propia, configura la app autenticadora y muestra 10 códigos de recuperación.
`create-admin` se rechaza si ya hay un administrador activo.

Los demás operadores se crean en **Operadores**, que también cambia roles, desactiva, vuelve a activar y
restablece accesos. Cualquiera de esos cambios cierra las sesiones de la cuenta.

- Siempre queda un administrador activo: el último no se puede desactivar, pasar a lectura ni restablecer
  desde el panel (`LAST_ADMIN`). Si perdió su acceso, se recupera con `reset-access` en el servidor.
- Un administrador recién creado ya cuenta como activo, aunque no haya configurado su acceso. Antes de
  desactivar a los demás, comprobar que pudo ingresar.
- Restablecer el acceso propio no se ofrece: lo hace otro administrador.

| Problema | Qué hacer |
|---|---|
| Perdió el teléfono | Entrar con un código de recuperación. Cada uno sirve una vez |
| Perdió la contraseña, o el teléfono y los códigos | Otro administrador restablece su acceso en **Operadores**. Si no hay otro: `reset-access --email <correo>`, con el mismo comando. Cierra sus sesiones y empieza de nuevo la configuración |
| Los datos son correctos y no entra | Puede estar bloqueado: 5 fallos seguidos bloquean 15 minutos y quedan en `operator_activity` como `lockAccount`. `reset-access` también desbloquea |
| No se aceptan los códigos de ningún operador | Revisar la hora del servidor. Si el registro dice `operator_second_factor_not_decrypted`, cambió `OPERATOR_MFA_ENCRYPTION_KEY` |

El panel responde lo mismo en todos los casos, para no revelar qué dato falló. La sesión vence a los 30 minutos
sin actividad y a las 12 horas; si pasa con una página abierta, el ingreso aparece encima y no se pierde lo
escrito.

## Consulta de comercios

Cada sección se lee por separado: si un servicio no responde, solo falla la suya y se puede reintentar. Debajo del
error va la referencia para buscar en los registros (`X-Correlation-ID`).

| Lo que muestra | Qué significa |
|---|---|
| "Keygate no respondió" en la licencia | El plan y el último límite salen de la plataforma. El estado real no se conoce |
| "La instancia del comercio tiene una versión anterior" en los usuarios | Su Medusa se creó con una imagen anterior a esta función y hay que actualizarla |
| "La instancia del comercio no respondió" | Revisar el contenedor `medusa-backend-<identificador>` |
| "Todavía no está disponible" | El alta no terminó o falló |

"Comprobar ahora" consulta Keygate, Convoy, n8n y Medusa al mismo tiempo, con un máximo de 5 segundos cada uno. No
modifica el comercio, está disponible con rol de lectura y guarda el resultado en `tenant_health_checks`.

## Alta y cambio de nombre

El formulario muestra el límite de cada plan según Keygate y no deja elegir más canales. Un plan sin
`max_sources` válido aparece desactivado. Si se corta la conexión al enviar, repetir el envío **desde el mismo
formulario** no crea otro comercio: usa la misma clave de idempotencia.

"Avance del alta" se actualiza solo cada 2 segundos. Si un paso falla, muestra cuál, qué revisar y el código para
buscar en los registros. Primero se borra lo que se había creado y después se puede reintentar:

| Botón | Cuándo aparece |
|---|---|
| "Reintentar la limpieza" | No se pudo borrar todo. Bloquea el alta hasta que termine bien |
| "Reintentar el alta" | La limpieza terminó. Crea otro intento con los mismos datos |

El alta genera una contraseña al azar para cada usuario inicial y **no la guarda en ningún lado**. Los usuarios
quedan pendientes hasta que se les genere una contraseña temporal.

El nombre que ven los consumidores está en `merchant_profile`, en la base del comercio. `MERCHANT_NAME`, del
contenedor, solo se usa mientras ese valor falte. El cambio se escribe primero en Medusa: si falla, la plataforma
conserva el nombre anterior y se puede repetir. Se permite con el comercio suspendido. El identificador público no
cambia, así que tampoco las direcciones, la base ni el contenedor.

## Licencia

La pestaña "Licencia" de cada comercio tiene las acciones, el avance por pasos y el historial. Las causas y
soluciones de cada fallo están en el [runbook de licencias](license-suspension.md).

- **Suspender** pide un motivo y el nombre del comercio. **Reactivar** pide confirmar; el motivo es opcional.
- Mientras una operación no termina, los botones no responden y la página dice por qué. Se puede cerrar: al volver
  se ve cómo sigue.
- "Reintentar lo que falta" repite solo los pasos pendientes de una operación incompleta.
- **Cambiar plan** no deja elegir uno que no alcance para los canales en uso y dice cuántos hay que desactivar. Si
  otra persona cambió el plan antes, avisa y muestra el actual.
- Si el plan es distinto en Keygate, elegir de nuevo el plan correcto lo corrige.

## Canales

La pestaña "Canales" muestra de cada uno su estado, la dirección que hay que registrar y la versión de su
plantilla, y tiene las acciones y el historial de los que se agregaron o quitaron.

- **Agregar**: el canal ocupa su lugar en el plan enseguida y figura "En preparación" hasta que existe todo lo
  necesario. Después hay que registrar la dirección en el canal y cargar su secreto.
- **Cargar o cambiar el secreto**: lo guarda, activa el canal y no lo vuelve a mostrar. Si otra persona lo cambió
  antes, avisa y no lo pisa.
- **Desactivar** es una pausa: conserva la dirección y el secreto, y libera el lugar en el plan.
- **Quitar** borra la configuración y los secretos, y conserva los pedidos recibidos. Antes de confirmar dice
  cuántos pedidos sin entregar se pierden, o que no lo pudo comprobar. El único canal no se puede quitar.
- Con el comercio suspendido o una operación de licencia sin terminar no se cambia ningún canal.

Agregar y quitar los hace `admin-license-worker`, en general en menos de 2 minutos. Si un servicio falla, el
canal queda "Sin terminar" con el paso y el código. Reintentar repite todos los pasos sin duplicar nada; un canal
a medio agregar también se puede quitar. Al quitar, la dirección se cierra primero, y la sincronización de cada
hora la mantiene cerrada aunque ese paso haya fallado.

| Código | Qué hacer |
|---|---|
| `TENANT_NOT_ACTIVE` | El comercio se suspendió antes de que empezara el cambio. Reintentar al reactivarlo |
| `CONVOY_UNAVAILABLE`, `N8N_UNAVAILABLE` | Comprobar el servicio y reintentar |
| `N8N_TEMPLATE_NOT_FOUND` | `admin-license-worker` no tiene montada `automation/n8n/templates` |
| `N8N_CREDENTIAL_NOT_FOUND`, `CONVOY_PROJECT_NOT_FOUND` | El alta del comercio no dejó ese recurso. Revisar su último intento |
| `UNEXPECTED_ERROR` | Buscar `channel_change_step_failed` en los registros del worker, con el identificador del cambio |

Un cambio sin novedades por 2 minutos se vuelve a encolar solo.

## Usuarios del comercio

La pestaña "Usuarios" administra a las personas que usan el [Panel Usuario](user-panel.md). Se guardan solo en el Medusa de
cada comercio, con un máximo de 3 sin contar los revocados.

- **Agregar** pide correo y rol, y muestra una contraseña temporal **una sola vez**. Hay que entregarla por un
  medio seguro. Vence a los 7 días y se cambia en el primer acceso.
- **Nueva contraseña** reemplaza la actual. Sirve si se perdió, venció o nunca se entregó, como en los usuarios
  creados durante el alta.
- **Cambiar rol** vale desde la próxima acción. Si otra persona lo cambió antes, avisa y muestra el actual.
- **Revocar** corta el acceso y los avisos en el momento y conserva la autoría de lo que hizo. Si es el único
  administrador, avisa y lo permite. Volver a agregar el mismo correo lo recupera.
- Con el comercio suspendido no se cambia nada.

Si se corta la conexión al crear un usuario, puede haber quedado creado sin que se viera su contraseña: aparece en
la lista y se le genera otra.

Quien tiene una contraseña temporal elige la suya al entrar al Panel Usuario; antes de eso recibe
`403 PASSWORD_CHANGE_REQUIRED` en todo lo demás. Un `admin` del comercio puede hacer lo mismo que esta pestaña desde Equipo,
con el mismo límite, pero no puede dejar al comercio sin administración.

Los comercios creados con una imagen anterior de Medusa responden `TENANT_INSTANCE_OUTDATED` hasta actualizar su
contenedor. Después, sus usuarios necesitan una contraseña nueva: las anteriores dejan de servir.

## Entrada de pedidos

La pestaña "Entrada de pedidos" responde si los pedidos de un comercio están llegando. Sirve también con el comercio
suspendido y con rol de lectura. No muestra compradores, contenido de pedidos ni el texto de error de otros servicios.

| Resultado | Qué significa | Qué hacer |
|---|---|---|
| Entregado | Llegó al workflow del canal | Nada |
| En camino | Convoy lo aceptó y lo está entregando o reintentando | Esperar |
| Fallido | Se agotaron los reintentos | Revisar n8n y Medusa, y [reenviarlo](license-suspension.md) |
| Descartado | Llegó con la entrada del canal detenida, por ejemplo durante una suspensión | [Reenviarlo](license-suspension.md) si corresponde |

- Cada número cuenta un aviso del canal: un pedido nuevo o un cambio de estado. Los repetidos no se cuentan.
- "1000 o más" significa que había demasiados datos para leerlos todos. Con un período más corto el número es exacto.
- Las cantidades y la lista se congelan al abrir la página. "Actualizar" las vuelve a pedir.
- **Estados sin reconocer** sale del Medusa del comercio, por eso puede verse aunque Convoy no responda. El pedido
  conserva su último estado conocido. La solución es ampliar el [perfil del canal](webhook-ingestion.md). Estas
  alertas no se cierran solas.

## Publicación

El servicio `admin-panel` está en el perfil `integrations` y no publica puertos. Los workers escriben la ruta
de Traefik al arrancar, así que un cambio en `ADMIN_PANEL_HOST` necesita reiniciarlos. Solo se publican
`/api/admin/` y `/api/auth/`; el resto de la dirección es la interfaz. El ingreso admite 10 intentos por
minuto y dirección.

## Permisos y registro de actividad

Todas las rutas de `/admin` pasan por `authorize_operator`. El rol de lectura no puede cambiar nada, y cada
acción se guarda en `operator_activity` **antes** de ejecutarse: si no se puede guardar, responde `503` y no
se ejecuta. Una acción sin resultado significa que el proceso se cortó y hay que comprobar qué llegó a hacer.

**Actividad** la muestra con filtros por comercio, autor y día. En una suspensión, un canal o un alta, el
resultado es el de la operación en este momento, no el de la solicitud. `Sin confirmar` es la acción sin
resultado. La referencia es el `X-Correlation-ID` que se busca en los registros.

## Métricas

| Métrica | Qué cuenta |
|---|---|
| `admin_api_operator_logins_total` | Ingresos por `outcome`: `succeeded`, `setup` (falta configurar el acceso) o `rejected` |
| `admin_api_operator_locks_total` | Cuentas bloqueadas por fallos seguidos |
| `admin_api_channel_change_duration_seconds` | Duración de cada cambio de canal, con `action` y `outcome`. Su cuenta es la cantidad |

Ninguna nombra a un operador ni a un comercio. Las dos primeras están en `/metrics` de la API. **La de canales la
registra el worker, que todavía no expone `/metrics`**: por ahora se consulta en el evento
`channel_change_finished` de sus registros, campo `duration_seconds`.

Un aumento de `rejected` o de los bloqueos puede ser un intento de adivinar contraseñas: la actividad dice sobre
qué cuentas. Los correos que no existen quedan sin autor, porque alguien puede haber escrito su contraseña ahí.

## Desarrollo de la interfaz

En `apps/admin-panel`, con `admin-api` en `http://127.0.0.1:8000`:

```bash
npm ci
npm run dev
```

Se abre en `http://localhost:3100`, porque Novu ya usa el puerto 3000. Para que la API acepte cambios desde
ahí, `ADMIN_PANEL_BASE_URL` tiene que ser esa dirección. `ADMIN_API_URL` cambia la dirección
de la API. `npm run api:types` genera los tipos desde la API y necesita el `.venv` de `apps/admin-api`.

`npm run e2e` prueba los recorridos en un navegador. Compila el panel y levanta la API con integraciones falsas y
una base SQLite en `apps/admin-panel/.e2e`; usa los puertos 3101 y 8100 y no necesita Docker. La primera vez hay
que instalar el navegador con `npx playwright install chromium`, o indicar otro en `E2E_CHROMIUM_PATH`.
`operators.spec.ts` corre al final, porque desactiva a los demás administradores. Para correrlo solo:
`npx playwright test operators --no-deps`.

## Prueba completa con servicios reales (T098, 2026-12-28)

Los servicios de `infra/compose/docker-compose.yml` en un proyecto aparte y descartable, con las imágenes recién
construidas: Keygate 0.1.23, Convoy v26.11.1, n8n 3.7.5, Traefik v3.1, la API, los dos workers, el panel y cinco
comercios con Medusa 2.25.3. Los recorridos se hicieron en Chromium sobre `http://admin.localhost`. Novu se
reemplazó por un servicio de prueba.

| Medida | Objetivo | Resultado |
|---|---|---|
| Formulario de alta (SC-001) | Menos de 3 minutos | Un solo formulario, sin otra herramienta. **El tiempo de una persona no se midió**: el recorrido automático tarda 1 s |
| Página del listado con más de 500 comercios (SC-002) | Menos de 2 s en el 95 % | 20 páginas: mediana 0,16 s, máximo 0,90 s. La búsqueda sin acento tarda 0,06 s |
| Avance de un alta (SC-003) | Menos de 5 s | Se ve entre 0,2 y 1,3 s después (4 pasos medidos) |
| Agregar o quitar un canal (SC-006) | Menos de 2 minutos en el 95 % | 24 cambios, todos durante el alta de otro comercio: máximo 1,35 s al agregar y 2,62 s al quitar |
| Pedidos de los otros dos canales durante esos cambios | Ninguno perdido | 60 enviados y 60 guardados |

| Prueba | Resultado |
|---|---|
| Primer ingreso | Contraseña nueva, segundo factor y 10 códigos. Antes de terminar, la API responde `403` |
| Rechazos | Mismo mensaje y tiempos parecidos (0,5 s) con contraseña incorrecta o correo inexistente |
| 5 fallos y después los datos correctos | Rechazado, con 15 minutos de bloqueo |
| Repetir un código o un código de recuperación | Rechazado |
| 31 minutos sin uso, con una pantalla que se actualiza sola | La sesión vence. El ingreso aparece encima y se sigue en la misma página |
| `/api/internal`, `/api/metrics` y `/api/docs` por la dirección pública | `404` |
| Alta con doble clic | Un solo comercio |
| `starter` con 3 canales | El formulario no se envía |
| Alta con n8n detenido | Paso fallido con el texto en español; el reintento termina |
| Medusa detenido | Solo `medusa` figura caído |
| Cambiar el nombre con pedidos entrando | 14 enviados y 14 guardados. El seguimiento muestra el nombre nuevo |
| Cambiarlo desde dos ventanas | La segunda recibe `409` |
| Suspender y dar de alta solo con el teclado | Se completan |
| Quitar un canal con un pedido pendiente | Avisa 1 pendiente. Después: dirección `404`, nada suyo en Convoy ni en n8n, y sus pedidos siguen en Medusa |
| Volver a agregarlo | Entra un pedido nuevo. Uno anterior reenviado no se duplica |
| Quitar un canal con n8n detenido | Queda incompleto y la dirección ya está cerrada. Suspender y reactivar funciona; después el reintento lo completa |
| Dos canales a la vez con un solo lugar | Uno se rechaza |
| 3 usuarios a la vez con 2 lugares | Entran 2; el resto, `422 MAX_USERS_REACHED` |
| Contraseña temporal, revocación y comercio suspendido | `403` hasta cambiarla y después de revocar; el historial conserva su autor; suspendido no se cambia nada |
| Entrada de pedidos | Cuenta el entregado, el fallido y el estado sin reconocer, sin datos de compradores. Con Convoy detenido avisa que no hay datos |
| Rol de lectura, y desactivar con la sesión abierta | `403` al modificar; `401` en la siguiente acción |
| Dos administradores se desactivan a la vez | Queda uno |
| API cortada durante un alta | Queda "Sin confirmar" |
| `UPDATE` y `DELETE` sobre la actividad | Los rechaza la base |
| Secretos (SC-007) | Contraseñas, códigos, sesiones, licencias, HMAC y tokens (57 valores) no aparecen en respuestas, registros ni tablas de la plataforma |
| Accesibilidad | Sin problemas en axe en las pantallas recorridas, y sin bloqueos de la política de seguridad |

Sin probar: HTTPS, el envío real por Novu, agregar un canal con n8n detenido y actualizar un comercio creado con una
imagen anterior.

## Pruebas previas (T003, 2026-12-27)

El 2026-12-27, con instancias descartables de Convoy v26.11.1, n8n 3.7.5, Traefik 3.1 y Next.js 16.5.3. El
diseño se mantiene.

### Convoy: un solo canal

- Se puede borrar y volver a crear lo de un canal con el mismo nombre. La dirección interna cambia, la
  anterior rechaza los pedidos y los demás canales y comercios siguen recibiendo.
- Repetir un borrado responde `404`, o `400` en el caso del endpoint. Ya estaba previsto.
- Una entrega pendiente al borrar el canal queda `Discarded`. Antes de eso figura como `Scheduled`,
  `Processing` o `Retry`: esos tres estados son los que cuenta el aviso antes de quitar.
- **Un pedido repetido después de volver a agregar el canal no se entrega.** Convoy recuerda su clave aunque
  el canal sea nuevo y lo marca como duplicado; a los 15 minutos, lo máximo que se midió, seguía igual. No
  duplica nada, pero un pedido descartado al quitar el canal tampoco entra si el canal lo reenvía. Un pedido
  nuevo entra enseguida.
- Dos comercios pueden usar la misma clave a la vez: cada uno recibe el suyo.
- `startDate` y `endDate` filtran entregas y eventos.

### n8n: un solo canal

Un workflow borrado y recreado conserva la dirección de su webhook. Mientras no existe responde `404`, y los
demás no se afectan. Borrarlo tarda unos 4 segundos.

### Next.js detrás de Traefik

- El valor único de la política de seguridad cambia en cada respuesta y llega a todos los scripts. Para eso
  las páginas tienen que generarse en cada solicitud: el layout raíz llama a `connection()`.
- **No se pueden usar atributos `style` en las páginas**: el navegador los bloquea. Los estilos van en CSS.
- La cookie funciona en `http://admin.localhost` y JavaScript no puede leerla.
- El límite de 10 ingresos por minuto responde `429` desde el siguiente.
- `/api/internal`, `/api/metrics` y la documentación no llegan a la API.
- **Traefik no simplifica las direcciones con `..`**: `/api/admin/../internal/x` llega a la API tal cual. La API
  la rechaza con `404`, también con los puntos codificados.
- Con Docker Desktop, Traefik no detecta los cambios en una carpeta de Windows y hay que reiniciarlo. No
  afecta al stack, que usa un volumen de Docker.

### Tipos y worker

- `openapi-typescript` 7.13, Next.js 16.5 y TypeScript 5.9 compilan juntos con los tipos de la API actual.
- Un contenedor como el del worker de licencias, sin Docker y sin permisos de administrador, crea y borra un
  workflow con las plantillas montadas en modo lectura.
