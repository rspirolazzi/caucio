# user-panel — Aplicación del comerciante

Aplicación Expo del Panel Usuario (SPEC-006), con el mismo código para la web y Android. Habla directo con el Medusa de
cada comercio ([`medusa-tenant`](../medusa-tenant/README.md#panel-usuario-spec-006)), que decide los permisos.

## Estructura

- `src/app/`: pantallas, según su dirección. `[tenant]` es el comercio.
- `src/components/`: piezas de cada sección y compartidas.
- `src/lib/api/`: cliente de la API. `schema.d.ts` se genera del contrato; no se edita a mano.
- `src/lib/storage.ts` y `storage.web.ts`: lo único que queda en el equipo.
- `src/i18n/es-AR.json`: todos los textos.
- `tests/`: pruebas de piezas y funciones. `e2e/`: recorridos en un navegador contra una API de prueba, con accesibilidad.
- `nginx.conf` y `config.sh`: cómo se sirve la web y su política de seguridad.

## Desarrollo

Requisito: Node.js 22.

| Comando | Qué hace |
|---|---|
| `npm ci` | Instala las dependencias |
| `npm run typecheck` | Comprueba los tipos |
| `npm test` | Pruebas de piezas y funciones |
| `npm run build:web` | Genera la web en `dist/web` |
| `npm run e2e` | Genera la web y hace los recorridos completos |
| `npm run api:types` | Vuelve a generar los tipos. Hace falta después de cambiar el contrato |
| `npm run build:android -- --url https://…` | Genera `dist/caucio.apk`. Ver el [runbook](../../docs/runbooks/user-panel.md#aplicación-de-android) |

La web llama a `/api/` de su propio dominio, así que para usarla con datos reales hay que abrirla detrás de Traefik.

## Reglas

- No se guardan pedidos, compradores ni contraseñas, ni se escribe en la consola: `tests/no-storage.test.ts` lo comprueba.
- Las direcciones y los títulos no llevan datos de compradores, porque el navegador los recuerda.
- Cada código de error de la API necesita su texto en `es-AR.json`.
- Una falla nunca se muestra como una lista vacía, y los estados se distinguen con texto además del color.

La puesta en marcha, Android y los problemas comunes están en el [runbook](../../docs/runbooks/user-panel.md).
