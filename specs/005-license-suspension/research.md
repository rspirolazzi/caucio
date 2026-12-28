# Investigación: Licencias y suspensión de comercios

**Fecha**: 2026-12-26 | **Plan**: [plan.md](plan.md)

Cada hallazgo indica cómo se comprobó:

- **Probado**: ejecutado contra un Keygate 0.1.23 descartable, la misma imagen instalada.
- **Probado en T003**: ejecutado contra Convoy v26.11.1, n8n 3.7.5 y Medusa 2.25.3 descartables. El
  detalle está en `docs/runbooks/license-suspension.md`.
- **Leído**: en el código fuente del servicio o en este repositorio.

## D1. Keygate cubre las tres operaciones

| Operación | Llamada (`/api/v1/admin`) | Resultado *(probado)* |
|---|---|---|
| Suspender | `POST /licenses/{id}/suspend` | `200`. Repetida o revocada: `409 LICENSE_NOT_SUSPENDABLE` |
| Reactivar | `POST /licenses/{id}/reinstate` | `200` con `usable`. Repetida o revocada: `400` |
| Cambiar de plan | `POST /licenses/{id}/change-plan` | `200`. Acepta una licencia suspendida y la deja suspendida. Al mismo plan: `200` sin efectos |
| Consultar | `GET /licenses/{id}` | Estado, plan y `entitlements` en una sola respuesta |
| Listar planes | `GET /plans?product_id=` | Planes con sus `entitlements`. Exige una clave con permiso `admin` |

- **Decisión**: suspender y reactivar leen primero el estado y llaman solo si hace falta.
- **Razón**: Keygate responde con error a una repetición, y FR-020 exige que no lo sea.
- **Revocada**: no se puede reactivar. La reactivación se rechaza antes de empezar si Keygate responde
  que la licencia está revocada. Suspender un comercio con la licencia ya inutilizable da el paso por
  cumplido, porque el derecho de uso ya no existe.

## D2. El límite vive en Keygate como entitlement

- **Decisión**: cada plan tiene un entitlement entero `max_sources`. El código `starter` corresponde al
  slug `plan-starter`, según la Constitución 2.2. Un comando crea los planes y entitlements que falten y
  nunca modifica los existentes.
- **Razón**: cumple FR-003; cambiar un límite no toca el código.
- **Si Keygate no responde**: el alta y el cambio de plan se rechazan con `503`, porque lo necesitan de
  todos modos. Habilitar un canal usa el último límite conocido, guardado en `tenants.max_sources`. Así
  una caída no frena a un comercio activo (FR-025).
- **Alternativas**: límites en la configuración de `admin-api` (incumple FR-003); solo la copia local
  (no refleja un límite cambiado).

## D3. Problemas del código actual que esta funcionalidad corrige

1. **Una sola licencia para todos.** `KEYGATE_PLAN_ID` da el mismo plan a cualquier comercio. Se elimina;
   el plan se busca por slug. *Leído.*
2. **La clave de licencia puede llegar al comercio.** Al crear una licencia, Keygate envía la clave al
   correo indicado si tiene SMTP configurado, y ese correo permite entrar a su portal. Hoy se le pasa el
   del primer usuario del comercio, lo que incumple FR-007. También avisaría cada suspensión. Se usa un
   correo del operador, `KEYGATE_LICENSE_EMAIL`. *Leído.*
3. **Se reutiliza una licencia revocada.** Un alta fallida revoca su licencia. El reintento busca por
   comercio y toma la primera que encuentra, aunque esté revocada. Se ignoran las revocadas. *Probado que
   Keygate la sigue listando; leído el resto.*
4. **`PUT source-config` habilita un canal desactivado.** Guardar el secreto lo deja `configured`, así que
   permitiría superar el límite. Pasa por el mismo control. *Leído.*

## D4. En Convoy se pausa el endpoint, no la subscription

- **Hallazgo**: `PUT /subscriptions/{id}/toggle_status` responde bien y no hace nada; quedó por
  compatibilidad. *Probado en T003.*
- **Decisión**: pausar el endpoint de cada canal con `PUT /endpoints/{id}/pause` y volver con
  `POST /endpoints/{id}/activate`, siempre después de leer su estado.
- **Razón**: cada canal tiene un endpoint y una subscription propios, así que el efecto es el que pide el
  principio VI. La lectura previa es obligatoria: `pause` **alterna** el estado, y repetirla reactivaría
  el endpoint. `activate` rechaza uno que ya está activo.
- **Un endpoint pausado no frena lo que ya estaba en cola**: descarta los eventos nuevos, pero los
  programados y los reintentos se envían igual. *Probado en T003.* El corte de esos casos lo dan D5 y D6.
- **Recuperación**: una entrega descartada o fallida se puede reenviar, solo con el endpoint activo.
  *Probado en T003.*
- **Alternativa**: borrar las subscriptions y recrearlas (cambia identificadores y no es una pausa).

## D5. n8n: desactivar los workflows

- **Decisión**: `POST /workflows/{id}/deactivate` y `activate` por cada canal, con los identificadores de
  `channel_source_configs`.
- **Efecto**: un reintento de Convoy recibe un error. La entrega queda registrada como fallida y se puede
  recuperar. Si le quedan reintentos cuando el comercio vuelve, se entrega sola; si no, el operador la
  reenvía con el procedimiento del runbook.
- **Repetición**: n8n la acepta y conserva la dirección del webhook. El cambio tarda unas décimas de
  segundo en aplicarse. *Probado en T003.*

## D6. El acceso se bloquea dentro del Medusa del comercio

- **Decisión**: una fila de estado en la base del comercio y un middleware global que la consulta en cada
  solicitud. `admin-api` la cambia por un endpoint interno.
- **Razón**: alcanza a las sesiones abiertas sin invalidar tokens (FR-010), permite explicar el motivo
  (FR-011) y no depende de por dónde se publique la instancia. `panel_user` ya se consulta igual en cada
  solicitud.
- **Respuestas**: a una persona, `403 TENANT_SUSPENDED`. A n8n, `503`: el workflow trata un `4xx` como
  rechazo definitivo y perdería un pedido que estaba en curso; con `503` queda como entrega fallida.
- **Orden en Medusa**: en `/admin`, la autenticación corre antes que el middleware propio; en `/auth`, el
  middleware corre antes que el login. Sin sesión se ve `401`; con sesión, `403`. *Probado en T003.*
- **Panel de Medusa**: los archivos estáticos de `/app` siguen respondiendo; las consultas de datos, no.
- **Alternativas**: detener el contenedor (no puede explicar nada, impide al operador leer los pedidos y
  demora la reactivación); cambiar `JWT_SECRET` (obliga a recrear el contenedor); quitar la ruta de
  Traefik (hoy no existe, ver abajo).
- **Hallazgo lateral**: Traefik solo lee archivos y no las etiquetas de los contenedores, así que hoy el
  Medusa de un comercio no tiene dirección pública. Lo debe resolver SPEC-006.

## D7. Dos estados nuevos del comercio

- **Decisión**: agregar `suspending` y `reactivating`.
- **Razón**: FR-017 y FR-021 impiden mostrar `active` o `suspended` con pasos pendientes. Además, la
  reconciliación horaria reactiva los workflows y publica las rutas de todo comercio `active`: si el
  estado no cambia al empezar, desharía una suspensión incompleta.
- **Alternativa**: mantener `active` con una marca aparte (cada consulta tendría que recordarla).

## D8. Ejecución en un worker propio, con bloqueo por comercio

- **Decisión**: cola `licensing` y servicio `admin-license-worker`, con la misma imagen y sin acceso a
  Docker. La operación y la reconciliación toman un bloqueo de PostgreSQL por comercio en una conexión
  dedicada, que se libera si el proceso muere.
- **Razón**: el worker actual procesa una tarea por vez. Un alta tarda minutos y la suspensión esperaría
  detrás, lo que incumple SC-001. Con dos workers, la reconciliación podría reactivar un workflow recién
  pausado; el bloqueo lo evita.
- **Requisitos**: el cliente de Docker no debe crearse sin usarlo, porque falla sin el socket. El gestor
  de secretos debe ser compartido: `SECRET_STORE=docker` no sirve para este worker. *Probado en T003.*
- **Alternativas**: ejecutar en la solicitud HTTP (la API no tiene el volumen de rutas y una caída
  dejaría la operación sin dueño); subir la concurrencia del worker (varias altas seguidas la agotan).

## D9. El cambio de plan se resuelve en la misma solicitud

- **Decisión**: sin worker. Bloquea la fila del comercio, cuenta los canales, llama a Keygate, guarda el
  plan y audita.
- **Razón**: tiene una sola llamada externa, así que no hay pasos parciales. Si falla, nada cambia y se
  repite el pedido. Si el proceso muere entre Keygate y el guardado, la consulta muestra la diferencia
  (FR-026) y repetir el cambio la resuelve.
- **Concurrencia**: habilitar un canal toma el mismo bloqueo, para que no supere el límite a la vez que
  se baja el plan.

## D10. Auditoría en la base de plataforma

- **Decisión**: tabla propia de solo agregado, con un trigger de PostgreSQL que rechaza `UPDATE` y
  `DELETE`.
- **Razón**: el registro de Keygate muestra la clave de API, no a la persona, y no conoce los rechazos.
- **Fuera del registro**: pedidos con formato inválido (`422`) o de un comercio inexistente.

## D11. Versiones fijas

- **Decisión**: fijar `ghcr.io/tabloy/keygate:0.1.23` y `getconvoy/convoy:v26.11.1`, que hoy usan
  `latest`. Las dos etiquetas existen. *Probado.*
- **Razón**: D1 y D4 dependen de comportamientos sin garantía entre versiones.
