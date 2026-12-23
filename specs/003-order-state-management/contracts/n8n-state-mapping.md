# Contrato de mapeo de estados en n8n

**Spec**: [spec.md](../spec.md)
**Modelo**: [data-model.md](../data-model.md)
**Decisión**: [research.md](../research.md)

El mapeo de un `raw_status` de canal a un estado canónico vive en la automatización de ingesta del
tenant, no en Medusa. Esta funcionalidad lo hace explícito y versionado, y conserva el rastro de la
versión usada.

## Tabla de mapeo

Cada canal tiene una tabla explícita y versionada:

```json
{
  "version": "test-v1",
  "status_map": {
    "created": "CREATED",
    "in_preparation": "IN_PREPARATION",
    "ready": "READY",
    "in_transit": "IN_TRANSIT",
    "delivered": "DELIVERED",
    "cancelled": "CANCELLED",
    "failed": "FAILED"
  }
}
```

- `version` identifica la tabla; se emite como `mapping_version` en el payload normalizado.
- `status_map` es la única fuente de conversión de `raw_status` a estado canónico.
- La tabla de prueba `test-v1` se usa hasta que SPEC-007 defina los perfiles reales de los seis
  canales.
- Un cambio de tabla crea una versión nueva y se refleja en el workflow versionado; no reescribe
  pedidos ni historiales existentes.

## Flujo en el workflow

1. El nodo `Normalize order` lee `order.status` y busca la entrada en la tabla vigente.
2. Emite `status` con el valor canónico o `null`.
3. Emite `mapping_missing = true` cuando no hay entrada.
4. Emite `mapping_version` de la tabla.
5. El nodo HTTP envía los tres campos a `POST /internal/orders` de Medusa.

```json
{
  "event_id": "evt-rappi-0001",
  "channel": "rappi",
  "external_order_id": "RAPPI-1001",
  "status": "IN_PREPARATION",
  "raw_status": "in_preparation",
  "mapping_version": "test-v1",
  "mapping_missing": false
}
```

## Mapeo faltante

- Si `raw_status` no está en la tabla, `status = null` y `mapping_missing = true`.
- Medusa no inventa un estado final: conserva el último estado canónico válido, actualiza
  `raw_status` y registra/actualiza la alerta de mapeo de SPEC-002.
- El pedido nuevo con mapeo faltante queda en `CREATED`.
- El evento no genera una transición de estado ni una entrada de historial solo por el mapeo
  faltante.

## Versionado y trazabilidad

- El pedido guarda `mapping_version` como último valor recibido.
- La versión de la tabla no sustituye la versión del catálogo de estados: `state_catalog_version`
  fija las aristas válidas del pedido; `mapping_version` documenta con qué tabla se interpretó el
  `raw_status`.
- La tabla se parametriza en el workflow desde `ChannelSourceProfile`; no se hardcodea una tabla
  distinta por tenant fuera del perfil.
- El cambio de versión es parte de la versión del workflow y debe quedar registrado en el recurso
  del workflow del tenant.

## Límites

- El contenido de los perfiles reales de PedidosYa, Rappi, Mercado Libre, Glovo, Uber Eats y Cabify
  pertenece a SPEC-007.
- Medusa no implementa ni interpreta `status_map`; solo recibe el resultado y la versión.
- El detalle de la integración de cada partner no forma parte de este contrato.
