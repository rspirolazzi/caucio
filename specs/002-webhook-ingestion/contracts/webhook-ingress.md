# Contrato de ingreso de webhooks

**Fecha**: 2026-12-23  
**Spec**: [spec.md](../spec.md)  
**Plan**: [plan.md](../plan.md)

Este contrato define la URL pública que se entrega a cada canal, la entrega interna a n8n y las
reglas de rechazo. La autenticidad no se deriva de la URL: se valida la firma del canal en Convoy y,
en el salto interno, la firma de Convoy hacia n8n.

## URL pública

```text
POST https://webhooks.{platform_domain}/webhooks/{tenant_slug}/{channel}
Content-Type: application/json
```

- `tenant_slug`: identificador público único del tenant.
- `channel`: `pedidosya`, `rappi`, `mercado_libre`, `glovo`, `uber_eats` o `cabify`.
- La ruta se publica solo para un tenant activo y un canal seleccionado con la verificación
  configurada.
- La URL se configura en el canal; no contiene secretos. El secreto de firma lo tiene el operador y
  se carga en el gestor de secretos.
- La URL pública es un alias de Traefik. El request se reenvía, sin modificar cuerpo ni firma, al
  source HTTP de Convoy del tenant/canal. Convoy es quien valida HMAC, deduplica y despacha.
- El host y el path son estables; la URL generada del source de Convoy es interna y no se expone al
  canal.

## Firma e idempotencia

- El perfil del canal define el header, el hash y el encoding del HMAC. Convoy valida la firma del
  payload antes de aceptar el evento.
- El perfil del canal define las ubicaciones del `event_id` (por ejemplo `request.body.event_id`).
  Convoy calcula la clave de idempotencia y registra duplicados sin generar una nueva entrega.
- La deduplicación de ingreso no reemplaza la unicidad del pedido en Medusa:
  `(channel, external_order_id)` sigue siendo la garantía permanente.
- La URL pública no debe usarse como autenticación; un request sin firma válida se rechaza aunque
  la ruta exista.

## Respuestas esperadas

| Código | Significado | Efecto |
|---|---|---|
| `2xx` | Evento aceptado; también para un duplicado de `event_id` | Convoy confirma al canal. No se repite la entrega. |
| `400` | Firma inválida, payload malformado o estructura inválida | No se entrega a n8n ni se crea pedido. |
| `404` | Tenant/canal inexistente, no seleccionado, suspendido o sin verificación configurada | No se entrega ni se crea pedido. |
| `413` | Payload por encima del límite configurado | No se entrega. |
| `429` | Límite de ingesta excedido | El canal puede reintentar según su política. |
| `503` | Servicio de ingesta no disponible | No se crea pedido; el canal puede reintentar. |

La respuesta exacta de un evento aceptado puede ser personalizada por el source, pero debe ser
2xx. Los rechazos por firma o validación no deben generar entregas a n8n. Los errores no incluyen
secretos ni el cuerpo completo del pedido.

## Entrega interna a n8n

```text
POST https://n8n.{platform_domain}/webhook/webhooks/{tenant_slug}/{channel}
Content-Type: application/json
```

- Convoy invoca este endpoint con la URL del webhook del workflow del tenant/canal.
- Convoy firma la entrega con el secreto del endpoint. El workflow verifica `X-Convoy-Signature`
  antes de normalizar.
- El workflow valida que el path contenga el `tenant_slug` y el `channel` inyectados en su
  configuración. Si no coinciden, responde `403` y no llama a Medusa.
- El workflow no expone esta URL a los canales; solo Convoy la conoce.
- El workflow devuelve:
  - `2xx` cuando el pedido fue persistido por Medusa;
  - `4xx` cuando el payload es inválido o falta `external_order_id`;
  - `5xx` cuando Medusa o una dependencia falla de forma transitoria, para que Convoy reintente.

La ruta `/webhooks/{tenant_slug}/{channel}` se usa en los dos saltos con hosts distintos: el host
público `webhooks.{platform_domain}` y el host interno `n8n.{platform_domain}`. El primer nodo de
n8n es la validación de coherencia; el ruteo por tenant y el `owner_id` de Convoy son la primera
barrera.

## Datos mínimos del evento

El evento debe permitir extraer:

- `event_id` para deduplicación (su ubicación la define el perfil del canal);
- el payload del pedido con el identificador externo (`external_order_id`), el estado nativo y los
  campos que el perfil de canal sepa normalizar;
- la firma y, cuando el canal lo provea, la marca de tiempo de firma.

El workflow normaliza el estado nativo y envía a Medusa el modelo común definido en
[data-model.md](../data-model.md). La ausencia de `external_order_id` es un rechazo de validación y
no un pedido con ID sintético.

## Trazabilidad y privacidad

- Los logs de ingreso incluyen `tenant_id`, `channel`, `event_id` y `correlation_id`, sin el cuerpo
  completo del pedido.
- Los payloads originales permanecen en Convoy según su política de retención; los logs de
  plataforma no los copian.
- Los errores de canal deben preservar el `event_id` cuando existe, para que el operador pueda
  correlacionarlos con la entrega en Convoy.

## Relación con el perfil de canal

Los valores concretos de header, algoritmo, encoding, ubicación de `event_id` y política de
reintentos por canal pertenecen a SPEC-007. Este contrato define el punto de extensión
(`ChannelSourceProfile`) y exige que el perfil exista antes de configurar la verificación y la ruta
productiva. Las pruebas usan un perfil de prueba con el mismo contrato.
