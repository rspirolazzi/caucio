# Runbook: licencias y suspensión de comercios

Suspender, reactivar, cambiar de plan y consultar el historial de un comercio (SPEC-008). Lo hace un
operador administrador, desde la pestaña "Licencia" del [Panel Admin](admin-panel.md) o por la API.

## Puesta en marcha

1. Completar las variables de Keygate de la sección siguiente. `KEYGATE_LICENSE_SIGNING_KEY` debe tener 64
   caracteres hexadecimales (`openssl rand -hex 32`); con otro largo Keygate no arranca.
2. Reconstruir las imágenes, también la de Medusa, y levantar el perfil `integrations`.
3. Ejecutar `alembic upgrade head` en `admin-fastapi`, hasta la migración `0006`.
4. Crear los planes con `bootstrap_keygate_plans`.
5. Comprobar que corren `admin-worker` y `admin-license-worker`: el primero agenda la recuperación de
   operaciones y el segundo las ejecuta.
6. Si ya había comercios, actualizar sus contenedores como se indica abajo.

### Actualizar los contenedores Medusa ya creados

Un contenedor creado con una imagen anterior no conoce el bloqueo, y al suspender falla el paso
`medusa_access`. La tarea `admin_api.enable_notifications` reemplaza el contenedor por uno de la imagen
actual y conserva base, secretos y pedidos. Cada comercio queda fuera de servicio unos 20 segundos.

- Un comercio anterior a SPEC-004 lo toma la tarea directamente. Ver la sección 5 del
  [runbook de notificaciones](notifications.md).
- Uno con las notificaciones ya habilitadas se saltea. No hay un comando para ese caso: hay que marcar
  antes su registro en la base de plataforma y después ejecutar la tarea.

```sql
UPDATE tenant_resources SET status = 'deleted'
 WHERE tenant_id = '<tenant_id>' AND resource_type = 'notifications';
```

Hacerlo con el comercio `active`: la tarea ignora los demás estados.

## Configuración de Keygate

En `apps/admin-api/.env`:

| Variable | Valor |
|---|---|
| `KEYGATE_API_TOKEN` | Clave de API con permiso `admin`. Con menos permisos no se pueden leer los planes |
| `KEYGATE_PRODUCT_ID` | Producto que contiene los planes |
| `KEYGATE_LICENSE_EMAIL` | Correo del operador. Keygate le envía las claves de licencia; no usar nunca el de un comercio |

`KEYGATE_PLAN_ID` ya no se usa y se puede borrar. El plan se busca por su slug: `starter` usa
`plan-starter` y `pro` usa `plan-pro`.

Para crear los que falten, dentro del contenedor de la API:

```bash
python -m admin_api.scripts.bootstrap_keygate_plans
```

Deja `plan-starter` con `max_sources` 2 y `plan-pro` con 5. Se puede repetir: nunca cambia un plan ni un
límite que ya existe. Termina con error si un plan está inactivo o su límite no es un número.

## Límite de canales

El límite de cada plan es el entitlement `max_sources` de Keygate. Se cambia ahí y vale desde la próxima
solicitud, sin reiniciar nada. Cuentan todos los canales del comercio menos los desactivados, tengan o no
credenciales. Se controla en el alta, al habilitar un canal y al guardar el secreto de uno desactivado.

| Respuesta | Causa |
|---|---|
| `409 PLAN_SOURCE_LIMIT_EXCEEDED` | Hay más canales que los permitidos. Informa `limit`, `requested` y `excess` |
| `422 PLAN_NOT_FOUND` | El plan no existe o está inactivo |
| `503 PLAN_LIMIT_MISSING` | El plan no tiene un `max_sources` válido. Nunca se toma como ilimitado |
| `503 LICENSE_SERVICE_UNAVAILABLE` | Keygate no responde, rechaza la clave o falta `KEYGATE_PRODUCT_ID` |

- Con Keygate caído no hay altas. Habilitar un canal usa el último límite leído para ese comercio.
- Bajar un límite no corta nada: un comercio que quedó por encima sigue operando, pero no puede habilitar
  más canales.
- Emitir una licencia, y revocarla si falla el alta, queda en `license_audit_log`. El reintento emite una
  nueva y no reutiliza la revocada.

Comprobado (T031–T039, 2026-12-27) contra Keygate 0.1.23 real: el comando de planes, un límite editado y
la licencia nueva después de una revocada. El límite se probó con servicios simulados, y dos solicitudes
simultáneas, sobre PostgreSQL.

## Cambiar de plan

`PUT /admin/tenants/{tenant_id}/plan` con `{"plan_code": "pro"}`. Vale para un comercio `active` o
`suspended`, que sigue en ese estado. Se resuelve en la misma solicitud y no toca canales, rutas ni
workflows: los pedidos siguen entrando.

| Respuesta | Qué hacer |
|---|---|
| `200` | Plan aplicado. Si ya era el vigente, no cambia nada ni queda en la auditoría |
| `409 PLAN_SOURCE_LIMIT_EXCEEDED` | Desactivar tantos canales como indica `excess` y repetir. Nunca se desactivan solos |
| `409 STALE_DATA` | El plan ya no era el indicado en `expected_plan_code`, que es opcional. Consultar el actual |
| `409 LICENSE_OPERATION_IN_PROGRESS` o `LICENSE_OPERATION_INCOMPLETE` | Hay una suspensión o reactivación sin terminar |
| `409 LICENSE_REVOKED` o `LICENSE_MISSING` | La licencia está revocada o no existe en Keygate |
| `503 LICENSE_SERVICE_UNAVAILABLE` | Keygate no confirmó. La plataforma no guardó nada; repetir el pedido |

Si Keygate aplicó el cambio pero su respuesta se perdió, `GET /license` muestra `license_plan` en
`mismatches`. Repetir el pedido lo corrige. Los rechazos y fallos también quedan en la auditoría.

Comprobado (T040–T043, 2026-12-27) contra Keygate 0.1.23 real, con los demás servicios simulados: subir,
bajar, repetir, corregir una diferencia, exceso de canales, comercio suspendido y licencia revocada.
Sobre PostgreSQL, bajar el plan y habilitar un canal a la vez nunca supera el límite.

## Suspender un comercio

`POST /admin/tenants/{tenant_id}/suspend` con `{"reason": "..."}`. El motivo es obligatorio y solo lo ven
los operadores. Responde `202` con la dirección de la operación en `Location`; consultarla hasta que
figure `succeeded`. `GET /admin/tenants/{tenant_id}/license` muestra el estado, el plan y las diferencias
con Keygate.

- Los avisos se cortan al aceptar el pedido. El resto lo hace `admin-license-worker`, que debe estar
  corriendo.
- Si un servicio falla, los demás cortes se aplican igual. La operación queda `incomplete`, con el paso
  fallido y su código, y el comercio sigue en `suspending`.
- Durante una operación no se pueden cambiar los canales del comercio. Una vez suspendido, sí.
- Si la cola no responde, el pedido devuelve `503` pero la operación quedó aceptada. Arranca sola cuando
  la cola vuelve; repetir el pedido la envía antes.
- Si la licencia ya no existe en Keygate, el paso `keygate_license` falla con
  `KEYGATE_LICENSE_NOT_FOUND`.

En el [Panel Usuario](user-panel.md), quien tiene una sesión abierta ve el aviso de suspensión con `SUPPORT_CONTACT`, y vuelve
solo a su pantalla cuando se reactiva. Quien intenta entrar solo se entera si su contraseña es correcta.

## Reactivar un comercio

`POST /admin/tenants/{tenant_id}/reactivate`, con `{"reason": "..."}` opcional. Responde y se consulta
igual que la suspensión.

- Los pasos van en orden inverso y se detienen en el primer fallo. Después se comprueba que Keygate,
  Convoy, n8n y Medusa respondan. El comercio pasa a `active` y vuelven sus avisos solo si todo terminó.
- El código de `health_check` nombra el componente que falló, por ejemplo `N8N_UNHEALTHY`.
- Cada canal vuelve como estaba: uno desactivado sigue sin ruta.
- No se avisa nada de lo ocurrido durante la suspensión, tampoco las entregas que fallaron. Ver
  "Reenviar pedidos pendientes".
- Con la licencia revocada, el pedido se rechaza con `409 LICENSE_REVOKED`.
- Las rutas se publican antes de restablecer la licencia. Si falla `keygate_license` o `health_check`, el
  comercio ya puede recibir pedidos aunque siga en `reactivating`. Puede pasar con una licencia vencida o
  borrada, porque la consulta previa solo rechaza las revocadas.

## Reenviar pedidos pendientes

Los pedidos que llegan durante la suspensión se rechazan con `404` y no se guardan: los tiene que volver a
mandar el canal. Los que Convoy ya había aceptado antes del corte no se pierden:

| Estado de la entrega en Convoy | Qué hacer después de reactivar |
|---|---|
| `Retry` | Nada: se entrega sola en su próximo reintento |
| `Failure` | Agotó los reintentos. Reenviarla |
| `Discarded` | Llegó con el endpoint pausado. Reenviarla |

1. Esperar a que el comercio figure `active`. Con el endpoint pausado, Convoy rechaza el reenvío.
2. Buscar las entregas en Convoy, filtrando por el endpoint `{slug}-{canal}-endpoint`.
3. Reenviar cada una desde la interfaz de Convoy, o con
   `PUT /api/v1/projects/{project_id}/eventdeliveries/{delivery_id}/resend`.

Reenviar dos veces no duplica el pedido: Medusa lo identifica por canal y número externo.

## Licencia revocada y diferencias con Keygate

Los cambios hechos a mano en Keygate no afectan al comercio, que sigue operando. `GET /license` los
muestra en `mismatches`:

| Diferencia | Significado | Qué hacer |
|---|---|---|
| `license_status` | Keygate y la plataforma no coinciden en si está activa | Corregir el estado en Keygate, o suspender el comercio si esa era la intención |
| `license_plan` | El plan es otro | Repetir `PUT /plan` con el plan correcto |
| `license_missing` | La licencia no está en Keygate | No se puede suspender ni reactivar por completo hasta reponerla |

- Una licencia revocada no se recupera: Keygate no lo permite. Ese comercio no se puede reactivar ni
  cambiar de plan, y la plataforma no emite otra licencia para un comercio ya creado.
- Con Keygate caído, `license.status` es `unavailable`. Los pedidos siguen entrando, y no se puede dar de
  alta ni cambiar de plan.

## Reintentar una operación incompleta

`GET /admin/tenants/{tenant_id}/license` muestra en `current_operation` qué pasos fallaron y su código.
Resolver la causa y llamar a
`POST /admin/tenants/{tenant_id}/license-operations/{operation_id}/retry`, sin cuerpo.

- Corre solo lo que no terminó. Una reactivación sigue desde el paso que falló y termina con
  `health_check`.
- Se puede repetir tantas veces como haga falta. Mientras está en curso responde
  `409 LICENSE_OPERATION_IN_PROGRESS`; si ya terminó, `409 LICENSE_OPERATION_NOT_RETRYABLE`.
- Una operación no se puede cancelar. Para volver a activar un comercio en `suspending`, primero hay que
  completar la suspensión.
- Si el worker se cae, no hay que hacer nada: cada minuto se vuelven a encolar las operaciones
  sin novedades por 2 minutos. Las agenda `admin-worker` y las ejecuta `admin-license-worker`: los dos
  tienen que estar corriendo. En la prueba terminó unos dos minutos y medio después de la caída.
- n8n responde `/healthz` antes de tener lista su API, y mientras tanto el paso falla con
  `N8N_REQUEST_FAILED`. Esperar a que responda `/healthz/readiness` antes de reintentar.

## Ver el historial

`GET /admin/tenants/{tenant_id}/license-audit` lista cada acción con autor, fecha, motivo y resultado, de
la más nueva a la más vieja. Acepta `limit` (1 a 200, 50 por defecto) y `cursor`, con el `next_cursor` de
la página anterior. Incluye rechazos y fallos. No incluye la clave de licencia ni textos de los servicios,
y PostgreSQL impide editarlo.

Comprobado (T044–T049, 2026-12-27) con servicios simulados: reintento de cada paso de las dos
operaciones, reintentos simultáneos, y suspensión y reactivación a la vez sobre PostgreSQL.

## Métrica

`admin_api_license_operation_duration_seconds` es un histograma con `action` y `outcome`; su cuenta es la
cantidad de ejecuciones y nunca nombra al comercio. **La registra el worker, que todavía no expone
`/metrics`**: por ahora la duración se consulta en el evento `license_operation_finished` de sus registros,
campo `duration_seconds`.

## Prueba completa con servicios reales (T056, 2026-12-27)

Todos los servicios de `infra/compose/docker-compose.yml` en un proyecto aparte y descartable, con las
imágenes recién construidas: Keygate 0.1.23, Convoy v26.11.1, n8n 3.7.5, Traefik v3.1, PostgreSQL, Redis,
la API, los dos workers y cinco comercios con Medusa 2.25.3. Novu se reemplazó por un servicio de prueba
que cuenta los avisos.

**Tiempos (SC-001).** 32 operaciones sobre dos comercios a la vez, todas durante el alta de un tercero:

| | Cantidad | Mediana | Máximo |
|---|---|---|---|
| Suspender | 16 | 0,64 s | 1,86 s |
| Reactivar | 16 | 0,65 s | 2,49 s |

Con un servicio detenido, la operación queda `incomplete` a los 16 o 17 segundos.

| Prueba | Resultado |
|---|---|
| Límites: `starter` con 3, `pro` con 6, plan inexistente, Keygate detenido | `409`, `409`, `422` y `503`, sin crear el comercio |
| Suspender A con B activo | Webhook de A `404`; B recibe y guarda. Sesión abierta y login `403`, sin el motivo. Seguimiento `404` |
| Servicios de A suspendido | Licencia suspendida, endpoints pausados y workflows inactivos; los de B, activos |
| Datos de A | Mismos pedidos, usuarios, historial y enlaces. Ningún aviso |
| Reconciliación horaria, forzada | A sigue suspendido |
| Reactivar A | Vuelven el mismo webhook, la sesión y el seguimiento; el canal desactivado sigue desactivado |
| Tres cambios de plan con pedidos entrando | 7 webhooks aceptados y 7 pedidos guardados |
| Bajar a `starter` con 4 canales | `409`, `excess` 2, los 4 siguen activos |
| Cambiar de plan suspendido | `200`; sigue suspendido, también en Keygate |
| n8n detenido al suspender | Falla solo `n8n_workflows`; el reintento corre solo ese paso |
| Convoy detenido al reactivar | `incomplete` y el comercio no figura `active`; el reintento lo completa |
| Suspender y reactivar a la vez, 6 veces | Se acepta una sola; ninguna operación queda abierta |
| Worker muerto a mitad de un paso | Se retoma sola a los 152 s, sin repetir lo terminado |
| Licencia suspendida a mano en Keygate | `mismatches: [license_status]`; sigue recibiendo pedidos |
| Keygate detenido | Los pedidos siguen entrando; licencia `unavailable`; cambio de plan `503` |
| Pedido en `Retry` durante la suspensión | No se crea; se entrega solo al reactivar, una vez |
| Evento `Discarded` | No se crea solo; reenviado, crea un pedido |
| Historial | Autor y fecha en cada acción, también las rechazadas. `UPDATE` y `DELETE` rechazados por la base |
| Secretos (T055) | Las claves de licencia, HMAC y tokens reales no aparecen en respuestas, registros de la API y los workers, ni tablas de la plataforma |

Sin probar: el envío real por Novu, y la carga con muchos comercios o muchos pedidos simultáneos.

### Comprobado (T019–T025, 2026-12-26)

En un contenedor Medusa 2.25.3 descartable, con el adaptador de la plataforma: con el acceso bloqueado,
una sesión abierta (token y cookie) y un login nuevo reciben `403`, un pedido recibe `503` y no se crea,
el seguimiento responde `404` y el operador puede seguir leyendo. El bloqueo se conserva al reiniciar, y
al liberarlo vuelven a funcionar la misma sesión y los pedidos. Si no se puede leer el estado, responde
`503`.

## Pruebas previas (T003, 2026-12-26)

Servicios reales en una red propia y descartable: Convoy v26.11.1, n8n 3.7.5 y la imagen
`medusa-tenant:local` con Medusa 2.25.3.

### Convoy

| Prueba | Resultado |
|---|---|
| Desactivar la subscription | Responde `202` y no hace nada: el endpoint sigue activo y entrega |
| Pausar el endpoint | Los eventos nuevos se aceptan con `200` y quedan `Discarded`, sin entregar |
| Repetir la pausa | **Lo vuelve a activar**. Hay que leer el estado antes |
| `activate` sobre uno activo | `400`. Sobre uno pausado, `202` y vuelve a entregar |
| Entrega en reintento con el endpoint pausado | Se intenta igual. Llega si el workflow responde |
| Reintentos agotados | `Failure`. El endpoint sigue activo |
| Reenviar una entrega con el endpoint pausado | `400`: primero hay que activarlo |
| Reenviar una `Failure` o una `Discarded` con el endpoint activo | Se entrega |
| Reenviar una en estado `Retry` | `400`: se entrega sola en su próximo reintento |

Consecuencias: pausar el endpoint no alcanza y hace falta también desactivar el workflow. Un evento que
Convoy aceptó justo al suspender se puede recuperar después, aunque figure `Discarded`.

### n8n

Repetir `activate` o `deactivate` responde `200`. La dirección del webhook se conserva. El cambio tarda
unas décimas de segundo en aplicarse; en ese lapso el webhook todavía responde.

### Medusa

Un middleware global en `src/api/middlewares.ts` alcanza `/auth`, `/admin`, `/internal` y `/public`, y
corta de inmediato un token emitido antes. Sin sesión, `/admin` responde `401` antes de llegar a él.

- `/store` sin clave pública responde `400` antes del middleware. No entrega datos.
- `/app`, los archivos del panel de Medusa, sigue respondiendo `200`. Son estáticos: ninguna consulta de
  datos funciona.

### Worker sin Docker

Con `SECRET_STORE=local` y el volumen compartido, otro contenedor lee el token interno del comercio. Con
`SECRET_STORE=docker` no se puede, porque solo lo conoce el proceso que lo guardó.

### Adaptadores (T011, 2026-12-26)

El código de la plataforma se ejecutó contra Keygate 0.1.23, Convoy v26.11.1 y n8n 3.7.5 reales:
suspender, reactivar, pausar y activar se pueden repetir sin error ni efectos, el cambio de plan funciona
con la licencia suspendida, y un plan inactivo se trata como inexistente. Guardar de nuevo el endpoint de
un canal pausado no lo reactiva. El acceso de Medusa se probó solo con respuestas simuladas: su endpoint
se crea en la Historia 1.

## Problemas de Compose, corregidos en T014

Afectaban al modo real (`INTEGRATIONS_MODE=sandbox` o `production`), no al simulado:

| Problema | Corrección |
|---|---|
| `admin-worker` corría como `app`, sin permiso sobre el socket de Docker, y no podía crear el contenedor de un comercio | Corre como `root`. En Docker Desktop solo ese usuario puede escribir en el socket |
| El volumen `traefik-dynamic` pertenecía a `root` y no se podían escribir las rutas | La imagen crea esa carpeta con el usuario `app`. Un volumen que ya existe y está vacío toma ese dueño al arrancar |
| `admin-fastapi` fallaba al preparar los adaptadores por no tener el socket | El cliente de Docker se crea recién al usarlo |

`admin-worker` es el único servicio que corre como `root`. No agrega un riesgo nuevo, porque quien puede
usar el socket ya controla el equipo, pero refuerza la regla de no montarlo en ningún otro.

Comprobado con los contenedores reales en un proyecto aparte: `admin-worker` crea y borra un contenedor,
los dos workers escriben la misma ruta y leen los mismos secretos, `admin-license-worker` atiende solo la
cola `licensing` sin Docker, y la API responde en modo real. El alta completa se comprobó en T056.

Para aplicarlo hay que reconstruir las imágenes y ejecutar la migración `0006`.

Las validaciones anteriores del alta se hicieron con un contenedor de prueba con permisos de `root`, por
eso no lo detectaron.
