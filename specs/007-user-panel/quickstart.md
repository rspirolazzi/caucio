# Quickstart: validación del Panel Usuario

Guía para comprobar SPEC-006 una vez implementada. Reglas en [contracts/](contracts/), estados en
[data-model.md](data-model.md).

## Requisitos

- Lo pedido en el [quickstart del Panel Admin](../006-admin-panel/quickstart.md), con un comercio dado de alta.
- En `apps/admin-api/.env`: `USER_PANEL_HOST=app.localhost`, `USER_PANEL_BASE_URL=http://app.localhost` y
  `SUPPORT_CONTACT`.
- Para Android: JDK 17, el SDK de Android y un emulador.

## 1. Pruebas automáticas

Cada bloque es independiente. La API necesita `docker-compose.test.yml` levantado.

```bash
cd apps/admin-api && .venv/Scripts/python -m pytest -q
```

```bash
cd apps/medusa-tenant && npx tsc --noEmit
```

```bash
cd apps/user-panel && npm ci && npx tsc --noEmit && npm test && npm run build:web && npm run e2e
```

Esperado: todo pasa. Incluye la que recorre `/panel` sin sesión y con cada rol (SC-005), la que compara los tipos con el
contrato y la que exige un texto por código de error.

## 2. Compilar Android

```bash
cd apps/user-panel && npm run build:android
```

Genera `dist/caucio.apk`. Se instala con `adb install`. Queda fuera de Docker, según la Constitución 2.4.

## 3. Ingreso (historia 1)

| Prueba | Esperado |
|---|---|
| Entrar con la contraseña temporal | Pide una propia antes de mostrar datos |
| Comercio, correo o contraseña incorrectos | El mismo mensaje |
| Cinco fallos y después los datos correctos | Rechazado durante 15 minutos |
| Cerrar y volver a abrir | Recuerda el comercio y no pide entrar |
| Revocar desde el Panel Admin con la sesión abierta | La acción siguiente vuelve al ingreso |
| Usar la sesión de un comercio en la dirección de otro | `401` |
| Pedir `/api/{comercio}/internal/orders` y `/api/{comercio}/..%2finternal/orders` | `401` o `404`, nunca datos |
| Suspender el comercio | Aviso de suspensión con el contacto. Sin sesión, `401` |

## 4. Pedidos y estados (historias 2 y 3)

| Prueba | Esperado |
|---|---|
| Enviar un pedido con la lista abierta | Aparece en menos de 5 segundos, sin perder filtros ni posición |
| Buscar "perez" con un comprador "Pérez" | Lo encuentra |
| Avanzar un pedido desde la lista | Máximo 3 toques, historial con autor y un aviso al comprador |
| Doble toque o reenvío con la misma clave | Una sola entrada |
| Dos personas a la vez, estados distintos | Una recibe el aviso de que cambió |
| Pasarlo a "Listo" y que el canal informe "En preparación" | Sigue en "Listo", evento aceptado |
| Primer evento de un pedido en "Listo" | El pedido se crea |
| Cancelación del canal sobre un pedido entregado | Sigue entregado y se marca para revisar |
| Entrar como `read` | Sin acciones; por API, `403` |

## 5. Avisos (historia 4)

Detener el servicio de notificaciones, crear y cancelar un pedido. Esperado: los dos avisos aparecen igual (SC-008).
Marcar uno como leído con una persona no lo cambia para otra. El correo sale al volver el servicio, si está activado.

## 6. Administración (historias 5 a 8)

| Prueba | Esperado |
|---|---|
| Agregar un cuarto usuario | Rechazado, informa el límite |
| Dos altas a la vez con un solo lugar, una desde cada panel | Entra una |
| Quitarse el rol siendo el único `admin` | Rechazado |
| Cargar el correo y enviar una prueba | Resultado en pantalla; el secreto no vuelve a mostrarse |
| Agregar "Empacado" entre "En preparación" y "Listo" | Vista previa correcta; solo pedidos nuevos |
| Con ese estado, el canal informa "Listo" | El pedido avanza |
| Dos personas cambian el flujo a la vez | La segunda recibe el flujo actual |
| Buscar un comprador con dos pedidos | Muestra ambos |

## 7. Android y sin conexión

Repetir las secciones 3 a 6 en el emulador. Después:

| Prueba | Esperado |
|---|---|
| Activar el modo avión con un pedido abierto | Sigue visible, con la hora, sin acciones |
| Cerrar y abrir sin conexión | No muestra pedidos |
| `adb shell run-as` sobre los datos de la aplicación | Sin pedidos, correos ni sesión legible (SC-010) |
| Recorrer lista y detalle con TalkBack | Todo tiene nombre y orden |

## 8. Rendimiento

Con 10.000 pedidos en un comercio descartable: lista, filtro, búsqueda y cambio de estado en menos de 2 s, y pedido nuevo
visible en menos de 5 s, ambos en el 95 % de los casos (SC-002 a SC-004).

La evidencia se registra en `docs/runbooks/user-panel.md`.
