# Runbook: Panel Admin

Puesta en marcha y operación del panel del operador (SPEC-005, `specs/006-admin-panel`). El panel está en
desarrollo: por ahora se puede entrar con segundo factor y consultar los comercios. Las altas y los cambios se
hacen todavía con la API.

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

## Operadores

El primer administrador se crea en el servidor. No hay cuenta ni contraseña predeterminada:

```bash
docker compose --env-file apps/admin-api/.env -f infra/compose/docker-compose.yml \
  exec admin-fastapi python -m admin_api.scripts.operators create-admin --email <correo>
```

Muestra una sola vez una contraseña temporal, que vence a los 7 días. Con ella se entra dejando vacío el código;
el panel pide una contraseña propia, configura la app autenticadora y muestra 10 códigos de recuperación.
`create-admin` se rechaza si ya hay un administrador activo.

| Problema | Qué hacer |
|---|---|
| Perdió el teléfono | Entrar con un código de recuperación. Cada uno sirve una vez |
| Perdió la contraseña, o el teléfono y los códigos | `reset-access --email <correo>`, con el mismo comando. Cierra sus sesiones y empieza de nuevo la configuración |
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

## Publicación

El servicio `admin-panel` está en el perfil `integrations` y no publica puertos. Los workers escriben la ruta
de Traefik al arrancar, así que un cambio en `ADMIN_PANEL_HOST` necesita reiniciarlos. Solo se publican
`/api/admin/` y `/api/auth/`; el resto de la dirección es la interfaz. El ingreso admite 10 intentos por
minuto y dirección.

## Permisos y registro de actividad

Todas las rutas de `/admin` pasan por `authorize_operator`. El rol de lectura no puede cambiar nada, y cada
acción se guarda en `operator_activity` **antes** de ejecutarse: si no se puede guardar, responde `503` y no
se ejecuta. Una acción sin resultado significa que el proceso se cortó y hay que comprobar qué llegó a hacer.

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

## Comprobado con servicios reales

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
