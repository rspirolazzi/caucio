# Quickstart: validación de las integraciones por canal

Guía para comprobar SPEC-007 una vez implementada. Reglas en [contracts/](contracts/), estados en
[data-model.md](data-model.md).

## Requisitos

- Lo pedido en el [quickstart del Panel Usuario](../007-user-panel/quickstart.md), con un comercio que tenga Rappi y PedidosYa.
- `SECRET_STORE=local` con el volumen compartido.
- En el entorno: `CHANNEL_SANDBOX_RAPPI_URL` y `CHANNEL_SANDBOX_PEDIDOSYA_URL`, con la dirección del simulador.

## 1. Pruebas automáticas

Cada bloque es independiente. La API necesita `docker-compose.test.yml` levantado.

```bash
cd apps/admin-api && .venv/Scripts/python -m pytest -q
```

```bash
cd automation/n8n && node --test
```

```bash
cd apps/channel-simulator && .venv/Scripts/python -m pytest -q
```

```bash
cd apps/medusa-tenant && npx tsc --noEmit
```

```bash
cd apps/user-panel && npx tsc --noEmit && npm test && npm run build:web && npm run e2e
```

```bash
cd apps/admin-panel && npx tsc --noEmit && npm test && npm run e2e
```

Esperado: todo pasa. `node --test` interpreta todos los ejemplos publicados (SC-007).

## 2. Levantar con el simulador

```bash
docker compose -f infra/compose/docker-compose.yml --profile simulator up -d --build
```

Con `APP_ENV=production` y las mismas variables, `admin-api` y `channel-gateway` deben negarse a arrancar.

## 3. Conectar (historia 4)

| Prueba | Esperado |
|---|---|
| Claves equivocadas | `CHANNEL_CREDENTIALS_REJECTED`. No se guarda nada |
| Local ajeno a esas claves | `CHANNEL_STORE_NOT_FOUND` |
| Datos correctos | Conectado: prueba, en menos de 10 minutos en total (SC-006) |
| Enviar el formato de prueba a ese canal | Rechazado |
| El mismo local en otro comercio | `CHANNEL_STORE_IN_USE` |
| Suspender el comercio | El simulador muestra el local de Rappi apagado. Al reactivar, vuelve |

## 4. Ciclo completo (historias 1 a 3)

Un pedido de cada tipo: Rappi, PedidosYa con su reparto y PedidosYa con reparto del comercio.

| Prueba | Esperado |
|---|---|
| Crear el pedido | En la lista en menos de 10 s, con todo lo que envió el simulador |
| Aceptar desde la lista | 3 toques o menos. Confirmado en menos de 5 s |
| Dos personas aceptan y rechazan a la vez | El simulador recibe una sola respuesta |
| Marcar Listo o En tránsito | El simulador recibe el aviso que corresponde, una vez |
| Retirar y entregar desde el simulador | El pedido avanza solo. En PedidosYa, Entregado se marca a mano |
| Rechazar otro, con motivo | El simulador recibe el motivo. Queda Cancelado |
| Cancelar uno aceptado | En Rappi no se ofrece. En PedidosYa, solo antes de Listo |
| Dejar vencer uno de Rappi | Avisa al quedar un tercio. Queda Fallido y no se puede aceptar |
| Comercio con un estado propio entre medio | Ningún aviso de más al canal |

## 5. Fallas (historias 3, 5 y 6)

| Prueba | Esperado |
|---|---|
| Perder la respuesta de una aceptación | Se confirma sola. El simulador la aplicó una vez |
| Responder `500` a Listo durante 2 minutos | El pedido avanza, el aviso queda pendiente y después se confirma |
| Rechazar las claves | Se avisa en los dos paneles. Los pedidos siguen entrando |
| Cancelación antes que el pedido | Al llegar el pedido, queda Cancelado y sin aviso de pedido nuevo |
| Detener la recepción 10 minutos y volver | Los pedidos que el canal todavía informa aparecen en menos de 5 minutos |
| Reiniciar `admin-api` | El `PING` sigue respondiendo |

## 6. Carga (SC-004)

El script de carga crea 1.000 pedidos con avisos repetidos, desordenados y fallas al azar, y compara al final el simulador con
Medusa. Esperado: mismos pedidos y estados, y ninguna acción aplicada dos veces.

## 7. Privacidad (SC-008)

Con un comprador de nombre y teléfono inconfundibles, y las claves del simulador, buscar esos valores en los registros de todos
los contenedores: ningún resultado.

## 8. Con el canal real

Cuando exista el acceso, repetir 3 y 4 en el ambiente de prueba del canal, resolver las dudas de
[research.md](research.md) y anotar las diferencias en el runbook. Hasta entonces la conexión está construida, no certificada.
