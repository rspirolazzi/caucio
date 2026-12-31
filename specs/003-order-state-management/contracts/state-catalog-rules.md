# Contrato de catálogo y transiciones de estados

**Spec**: [spec.md](../spec.md)
**Modelo**: [data-model.md](../data-model.md)
**Decisión de investigación**: [research.md](../research.md)

Este contrato define las reglas de negocio que comparten la API administrativa, la API interna de
Medusa y el motor de ingestión. Los endpoints concretos están en
[admin-order-states.openapi.yaml](admin-order-states.openapi.yaml) y
[medusa-order-states.openapi.yaml](medusa-order-states.openapi.yaml).

## Versiones del catálogo

- Cada tenant tiene un catálogo de estados versionado en su propia base Medusa.
- La versión 1 es la versión base creada por la migración e incluye los siete estados canónicos.
- Una versión nueva se crea a partir de `base_version` (la versión activa que el operador consultó),
  se guarda con sus propias definiciones y aristas y queda activa. La versión anterior pasa a
  inactiva pero permanece inmutable.
- Cada `order` guarda la versión con la que fue creado. Las validaciones de transición usan esa
  versión.
- Los cambios de catálogo aplican solo a pedidos nuevos; los pedidos existentes conservan versión,
  estado e historial.
- Las versiones no se editan ni se borran. Un cambio de definiciones crea una versión nueva.

## Definiciones de estado

- `code`: clave en inglés, estable, única dentro de la versión.
- `label`: label visible en español. Para estados canónicos se resuelve desde i18n; para custom se
  guarda el texto.
- `kind`: `canonical` o `custom`.
- `is_terminal`: `true` para `DELIVERED`, `CANCELLED` y `FAILED`. Los custom de flujo son no
  terminales, salvo un reemplazo de `DELIVERED`, que es un cierre exitoso terminal.
- `position`/`sort_order`: posición en el flujo activo.
- `replaces_code`: solo para un custom de reemplazo, y debe referenciar un canónico intermedio o
  `DELIVERED`.

### Operaciones permitidas

- **Adicional**: un estado custom se inserta después de un estado existente (`after`). Es no
  terminal.
- **Reemplazo**: un estado custom sustituye a un canónico intermedio o `DELIVERED`
  (`replaces_code`). El
  reemplazo es por tenant. El canónico reemplazado no aparece como estado activo de la versión
  nueva.
- No se reemplazan `CREATED`, `CANCELLED` ni `FAILED`.
- No se permiten reemplazos encadenados de custom a custom.
- **Quitar** (`remove`): saca un estado custom. Si era un reemplazo, el canónico vuelve a su lugar. Los
  canónicos no se quitan.

### Cambios desde el Panel Usuario

- Cada versión cambia un solo estado y queda con el `id` de quien lo hizo en `created_by`.
- La persona escribe solo el nombre. La clave la genera Medusa: `CUSTOM_1`, `CUSTOM_2`…, sin reutilizar
  números de ninguna versión, porque los pedidos anteriores conservan sus estados.
- La vista previa usa la misma función que guarda, y no guarda nada.
- Un nombre que ya usa otro estado del flujo se rechaza con `STATE_KEY_CONFLICT`, sin distinguir
  mayúsculas.

## Aristas

El grafo se deriva del flujo ordenado de la versión:

- `estado_i -> estado_{i+1}` para cada par consecutivo del flujo activo.
- Todo estado no terminal tiene aristas a `CANCELLED` y `FAILED`.
- Los estados terminales no tienen aristas salientes.
- Al insertar un custom entre `A` y `B`, la arista `A -> B` se reemplaza por `A -> custom` y
  `custom -> B`.
- Al reemplazar un canónico intermedio o `DELIVERED`, el custom ocupa su posición y se reconstruyen
  las aristas adyacentes.

El flujo base de la versión 1 es:

```text
CREATED -> IN_PREPARATION -> READY -> IN_TRANSIT -> DELIVERED
```

con cierres `CANCELLED` y `FAILED` desde los estados no terminales.

## Validación de transiciones

- `from_status` es el estado actual del pedido y `to_status` el estado deseados.
- La arista se busca en la versión fijada al pedido; no en la versión activa.
- Estas reglas valen para las personas. Lo que informa un canal de venta sigue
  [Evento del canal](../../007-user-panel/contracts/orders.md#evento-del-canal), de SPEC-006.
- En un pedido de un canal conectado, aceptar, rechazar y cancelar esperan la confirmación del canal:
  [channel-actions.md](../../008-channel-integrations/contracts/channel-actions.md), de SPEC-007.
- `from_status == to_status` es un no-op idempotente: no se agrega historial.
- Una arista inexistente devuelve `422 INVALID_STATE_TRANSITION`, no modifica el pedido y no agrega
  historial.
- Todo cambio aceptado registra `from_status`, `to_status`, `changed_by`, `changed_by_type`,
  `channel`, `timestamp`, `catalog_version` y, cuando corresponde, `event_id` o `idempotency_key`.
- El estado de un pedido existente no se reescribe cuando cambia el catálogo.

## Alta de pedido

- Un pedido nuevo se crea con `CREATED` y su versión de catálogo activa.
- Se registra la entrada de creación (`from_status = null`, `to_status = CREATED`).
- Si el evento trae otro estado canónico, el pedido avanza hasta él con una sola entrada, aunque
  saltee pasos. Si no existe en la versión, no se crea el pedido y se responde
  `INVALID_STATE_TRANSITION`.
- Si `mapping_missing` es verdadero, el pedido conserva el último estado válido, se actualiza la
  alerta de mapeo y no se agrega una transición de estado.
- El pedido guarda `mapping_version` de la tabla de mapeo usada.

## Historial y actores

- El historial es de solo agregado; `UPDATE`/`DELETE` están prohibidos por trigger.
- `changed_by_type` es `system` para ingestión o `user` para una transición manual.
- `admin` y `write` pueden iniciar transiciones; `read` solo consulta catálogo e historial. El rol
  se valida contra `panel_user`; no se confía en el rol del body.
- El backend autenticado del Panel Usuario presenta el actor; el endpoint interno de Medusa recibe
  el `actor.id` y valida el rol.

## Idempotencia

- Ingestión: unicidad de historial por `(order_id, event_id, to_status)` y conservación de
  `last_event_id` en el pedido.
- Transición manual: `(order_id, idempotency_key)` cuando se envía la clave.
- La repetición del mismo evento o de la misma transición no genera una segunda fila de historial
  ni un segundo cambio de estado.

## Errores

| Código | HTTP | Cuándo |
|---|---|---|
| `INVALID_STATE_TRANSITION` | 422 | La arista `from -> to` no existe en la versión del pedido, o un canal informa un estado que no existe en ella |
| `INVALID_STATE_CATALOG` | 422 | La versión base no existe o el catálogo solicitado es inválido |
| `STATE_REPLACEMENT_NOT_ALLOWED` | 422 | Se intenta reemplazar `CREATED`, `CANCELLED` o `FAILED`, o un reemplazo encadenado |
| `STATE_KEY_CONFLICT` | 409 | Clave duplicada o colisión en la versión. En el Panel Usuario, también nombre repetido |
| `STATE_CATALOG_VERSION_CONFLICT` | 409 | `base_version` no es la versión activa esperada |
| `STATE_NOT_FOUND` | 404 | Versión o estado inexistente |
| `FORBIDDEN` | 403 | El rol del actor no puede iniciar la transición |
| `UNAUTHORIZED` | 401 | Token interno ausente o inválido |

Los errores se devuelven como `application/problem+json` con `type`, `title`, `status`, `detail` y
`code`.
