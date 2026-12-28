# Contrato: reglas de las operaciones de licencia

**API**: [license-admin.openapi.yaml](license-admin.openapi.yaml) |
**Modelo**: [../data-model.md](../data-model.md)

## Pasos

La reactivación usa el orden inverso.

| Suspensión | `step_key` | Suspender | Reactivar | Ya está hecho si |
|---|---|---|---|---|
| 1 | `keygate_license` | `suspend` | `reinstate` | La licencia ya tiene el estado buscado. Al suspender, también si está revocada, vencida o cancelada |
| 2 | `ingress_routes` | Retira las rutas de canales y la de seguimiento | Publica las de canales `configured` y la de seguimiento | Se reescriben siempre |
| 3 | `convoy_endpoints` | Pausa el endpoint de cada canal | Lo activa | El endpoint ya tiene el estado buscado. Al suspender, `inactive` también vale |
| 4 | `n8n_workflows` | Desactiva cada workflow | Lo activa | n8n acepta la repetición |
| 5 | `medusa_access` | Bloquea el acceso | Lo libera | El endpoint es idempotente |
| 6 | `health_check` | No se usa | Keygate, Convoy, n8n y Medusa responden | Se repite siempre |

`health_check` va siempre al final de la reactivación.

## Ejecución

1. **Al aceptar**, en una transacción que bloquea la fila del comercio: crea la operación y sus pasos,
   pasa el comercio a `suspending` o `reactivating`, audita `requested` y, al suspender, pausa los avisos.
   Los avisos se cortan en ese momento.
2. **Al suspender**, se intentan todos los pasos aunque alguno falle.
3. **Al reactivar**, se detiene en el primer fallo, para no recibir pedidos en un comercio que no los
   puede procesar.
4. **Al terminar sin pendientes**, en una transacción: `suspended` o `active`, operación `succeeded` y
   auditoría. Al reactivar, también reanuda los avisos.
5. **Con pendientes**: operación `incomplete`, auditoría con los pasos fallidos, y el comercio sigue en
   `suspending` o `reactivating`.
6. **Reintentar** ejecuta solo los pasos que no terminaron, más `health_check`.
7. Una tarea periódica vuelve a encolar las operaciones `queued` o `running` abandonadas: sin novedades
   por 2 minutos. Si alguna seguía en curso, el segundo mensaje no hace nada.
8. Solo se reintenta una operación `incomplete`. En curso, `409 LICENSE_OPERATION_IN_PROGRESS`; terminada,
   `409 LICENSE_OPERATION_NOT_RETRYABLE`. Los reintentos y sus rechazos también se auditan.

## Aceptación

| Estado del comercio | Suspender | Reactivar | Cambiar de plan |
|---|---|---|---|
| `active` | `202` | `200`, sin efectos | `200` |
| `suspended` | `200`, sin efectos | `202` | `200`, sigue suspendido |
| `suspending` | `202` con la misma operación si está en curso. `409 LICENSE_OPERATION_INCOMPLETE` si quedó incompleta | `409` | `409` |
| `reactivating` | `409` | Igual que suspender en `suspending` | `409` |
| Otros | `409 INVALID_TENANT_STATUS` | `409 INVALID_TENANT_STATUS` | `409 INVALID_TENANT_STATUS` |

Con una operación en curso, el `409` es `LICENSE_OPERATION_IN_PROGRESS`; si quedó incompleta,
`LICENSE_OPERATION_INCOMPLETE`. Una reactivación con la licencia revocada se rechaza con
`409 LICENSE_REVOKED`. Si Keygate no responde en esa consulta previa, la operación se acepta y el paso
queda pendiente.

El cambio de plan se rechaza con `409 LICENSE_REVOKED` si la licencia está revocada y con
`409 LICENSE_MISSING` si no existe en Keygate. Pedir el plan vigente responde `200` sin efectos ni
auditoría; si Keygate tiene otro, lo corrige.

## Cambios de canal sin terminar

Desde SPEC-005 un canal puede estar a medio agregar o quitar. Los pasos de suspender y reactivar lo ignoran: no
esperan recursos que quizás no existan ni vuelven a publicar su dirección. El cambio se rechaza con el comercio
suspendido y se reintenta al reactivarlo. Las dos operaciones usan el mismo bloqueo por comercio.

## Límite de canales

| Momento | Regla | Si Keygate no responde |
|---|---|---|
| Alta | Canales pedidos ≤ límite | `503`, sin crear nada |
| Habilitar, o guardar el secreto de un canal desactivado | Habilitados + 1 ≤ límite | Usa `tenants.max_sources` |
| Cambio de plan | Habilitados ≤ límite nuevo | `503`, sin cambios |

- Exceso: `409 PLAN_SOURCE_LIMIT_EXCEEDED`, con `limit`, `requested` y `excess`.
- Plan inexistente o inactivo: `422 PLAN_NOT_FOUND`.
- Plan sin `max_sources`: `503 PLAN_LIMIT_MISSING`. Nunca se interpreta como ilimitado.
- Repetir la habilitación de un canal ya habilitado no cuenta de nuevo.
- Un comercio que quedó por encima porque bajó el límite sigue operando. No puede habilitar más canales.

## Diferencias con Keygate

`GET /license` compara estado y plan. Informa `license_status`, `license_plan` o `license_missing` en
`mismatches` y no corrige nada. Durante `suspending` y `reactivating` no compara el estado. Si Keygate no
responde, el estado es `unavailable` y la consulta igual contesta `200`.

## Secretos y textos

- La clave de licencia no aparece en respuestas, registros, auditoría ni errores.
- El motivo lo ven solo los operadores.
- El consumidor ve el seguimiento como no disponible, igual que hoy con una ruta retirada.
