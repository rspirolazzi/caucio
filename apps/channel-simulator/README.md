# Simulador de canales

Hace de Rappi y de PedidosYa según su documentación pública, para probar y mostrar la plataforma sin acceso real. Guarda todo en
memoria y no comparte código con `admin-api`. **Nunca junto a comercios reales**: con `APP_ENV=production` la plataforma no
arranca si está configurado.

Contrato: [simulator.md](../../specs/008-channel-integrations/contracts/simulator.md).

## Encenderlo

1. En `apps/admin-api/.env`, para que reemplace el ambiente de prueba de cada canal:

   ```dotenv
   CHANNEL_SANDBOX_RAPPI_URL=http://channel-simulator:8000
   CHANNEL_SANDBOX_PEDIDOSYA_URL=http://channel-simulator:8000
   ```

2. Agregar `--profile simulator` al `docker compose` de siempre.

La página queda en `http://simulator.localhost`, y también en `http://127.0.0.1:8090`, solo desde este equipo. La primera la publica
`admin-worker` al arrancar, mientras alguna de las dos variables tenga valor. No tiene contraseña: quien llegue a Traefik puede usarla.

## Recorrido

1. **Crear local.** En PedidosYa, pegar la dirección de avisos que muestra el Panel Admin en ese canal del comercio.
2. Copiar los datos en **Conectar**, en el Panel Admin. Se muestran una sola vez.
3. **Crear pedido.** Aparece en el Panel Usuario en unos segundos.
4. Aceptarlo y prepararlo en el Panel Usuario. **Lo que pidió la plataforma** muestra cada solicitud y su resultado.
5. Con los botones del pedido, hacer lo que haría el canal: repartidor en el local, retirado, entregado, un producto más o cancelado.
   Solo aparecen los que ese pedido permite.
6. **Provocar** una falla y repetir.

## Fallas

Por canal, una cantidad de veces o hasta apagarlas. Varias pueden estar activas a la vez.

| Falla | Qué tiene que pasar |
|---|---|
| Demorar, responder `500` o `429` | El Panel Usuario muestra el envío pendiente, y se confirma solo al reintentar |
| Perder la respuesta | Se confirma sola, y el canal la aplicó una sola vez |
| Rechazar las claves | Se avisa en los dos paneles. Los pedidos siguen entrando |
| Repetir avisos | Un solo pedido |
| Desordenar avisos | El aviso espera 30 segundos al siguiente del mismo pedido. Crear y cancelar enseguida: queda Cancelado. Salen casi juntos, así que a veces el pedido entra primero y se ven los dos avisos |

Las cuatro primeras afectan aceptar, rechazar, listo y en camino. No las consultas, que la plataforma hace todo el tiempo.

Sin pedirlo, como en los canales:

- Rappi permite una consulta de pedidos cada 45 segundos por cuenta, y PedidosYa 60 solicitudes por minuto. El resto recibe `429`.
- Rappi vence los pedidos sin responder a los 4 minutos.
- Rappi controla cada local una vez por minuto. Si la plataforma no contesta `OK`, lo apaga y no le manda pedidos hasta que conteste.

## Configuración

| Variable del compose | Para qué |
|---|---|
| `SIMULATOR_RAPPI_EXPIRY_SECONDS` | Cuánto espera Rappi una respuesta. 240 |
| `SIMULATOR_RAPPI_PING_SECONDS` | Cada cuánto controla los locales. 60; con 0, nunca |

La página usa la misma API de control, en `/control/`: `stores`, `orders`, `failures`, `received` y `sent`.

## Desarrollo

```bash
pip install -e ".[dev]"
```

```bash
python -m pytest -q
```
