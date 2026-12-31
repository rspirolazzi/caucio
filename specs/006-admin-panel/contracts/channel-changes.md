# Contrato: agregar, quitar y conectar canales

**API**: [admin-panel.openapi.yaml](admin-panel.openapi.yaml) | **Modelo**: [../data-model.md](../data-model.md)

## Aceptación

Una transacción con la fila del comercio bloqueada. Responde `202` con el cambio.

| Condición | Respuesta |
|---|---|
| Comercio `suspended` | `409 TENANT_SUSPENDED` |
| Operación de licencia en curso o incompleta | `409 LICENSE_OPERATION_IN_PROGRESS` o `409 LICENSE_OPERATION_INCOMPLETE` |
| Otro estado distinto de `active` | `409 INVALID_TENANT_STATUS` |
| Cambio del mismo canal sin terminar | El mismo cambio si la acción es igual. Quitar un `add` en `incomplete` lo pasa a `cancelled` y se acepta. En los demás casos, `409 CHANNEL_CHANGE_UNFINISHED` |
| Agregar uno que ya está | `409 CHANNEL_ALREADY_ADDED` |
| Agregar por encima del plan | `409 PLAN_SOURCE_LIMIT_EXCEEDED`, con el mismo cálculo que al habilitar |
| Quitar uno que no está | `404 CHANNEL_NOT_SELECTED` |
| Quitar el único | `409 LAST_CHANNEL` |
| Conectar o desconectar con un `connect` en `incomplete` | Lo pasa a `cancelled` y se acepta |

Lo propio de conectar está en [panels.md](../../008-channel-integrations/contracts/panels.md).

## Pasos

| Acción | `step_key` | Qué hace |
|---|---|---|
| Agregar | `n8n_workflow` | Crea el workflow de la plantilla vigente |
| Agregar | `convoy_objects` | Crea endpoint, source y subscription |
| Agregar | `source_config` | Guarda la configuración en `pending_credentials` |
| Quitar | `channel_registration` | Solo si está conectado: le pide al canal que no envíe más |
| Quitar | `ingress_route` | Retira la ruta pública |
| Quitar | `convoy_objects` | Borra subscription, source y endpoint de ese canal |
| Quitar | `n8n_workflow` | Desactiva y borra el workflow |
| Quitar | `source_config` | Borra los secretos del canal, su conexión y su configuración |
| Conectar | `credentials` | Vuelve a comprobar claves y local, y prepara el formato real con su clave de firma |
| Conectar | `n8n_workflow`, `convoy_objects`, `source_config` | Pasa el workflow y el source al formato real |
| Conectar | `ingress_route` | Publica la ruta y deja el canal en `configured` |
| Conectar | `channel_registration` | En Rappi, registra los avisos y guarda sus claves de firma |
| Desconectar | `channel_registration`, `ingress_route` | Le pide al canal que no envíe más y retira la ruta |
| Desconectar | `n8n_workflow`, `convoy_objects`, `source_config` | Vuelve al formato de prueba, sin secreto |
| Desconectar | `credentials` | Borra las claves y la conexión |

Si el canal rechaza las claves al desconectar o quitar, se sigue igual: no hay forma de avisarle. Si no contesta, queda
`incomplete` para reintentar.

## Ejecución

1. En la cola `licensing`, con el bloqueo del comercio que ya usan las licencias y la reconciliación.
2. Si el comercio no está `active`, queda `incomplete` con `TENANT_NOT_ACTIVE`, sin tocar nada.
3. Se detiene en el primer fallo y queda `incomplete`, con el paso y el código.
4. Reintentar repite todos los pasos. Cada uno acepta que lo suyo ya esté hecho.
5. Un cambio `queued` o `running` sin novedades por 2 minutos se vuelve a encolar.
6. Los objetos se buscan por su nombre, que incluye comercio y canal, así que también se borra lo que un `add`
   dejó a medias. Los demás canales no se tocan.
7. Durante un `add` sin terminar, el canal cuenta para el límite, se muestra "en preparación" y no admite cargar
   el secreto. Si queda `incomplete`, se puede reintentar o quitar.

## Antes de quitar

`GET /admin/tenants/{id}/channels/{channel}/removal-impact` devuelve cuántas entregas aceptadas siguen
pendientes (`Scheduled`, `Processing` o `Retry` en Convoy). Se perderían al quitar el canal.
Si Convoy no responde, `pending_deliveries` es nulo y el panel avisa
que no se pudo comprobar.

## Volver a agregar

La dirección pública es la misma y el secreto debe cargarse otra vez. Los pedidos anteriores no se duplican: los
protege la clave única de Medusa.

Convoy también recuerda los pedidos del canal anterior y no entrega una repetición, aunque el original se haya
descartado al quitar el canal. Por eso la confirmación muestra las entregas pendientes: después no se recuperan
reenviándolas.
