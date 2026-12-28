# admin-panel — Interfaz del Panel Admin

Aplicación Next.js con la que los operadores administran la plataforma (SPEC-005). No tiene lógica propia ni base de
datos: todo pasa por [`admin-api`](../admin-api/README.md), que decide los permisos y registra cada acción.

## Estructura

- `src/app/`: páginas. `(auth)` es el ingreso y `(panel)` lo demás.
- `src/components/`: pantallas y piezas compartidas.
- `src/lib/api/`: cliente de la API. `schema.d.ts` se genera; no se edita a mano.
- `src/i18n/es-AR.json`: todos los textos.
- `src/proxy.ts`: política de seguridad, con un valor distinto en cada respuesta.
- `tests/`: pruebas de componentes. `e2e/`: recorridos en un navegador, con accesibilidad.

## Desarrollo

Requisitos: Node.js 22 y `admin-api` en `http://127.0.0.1:8000`, con su `.venv` para generar los tipos.

```bash
npm ci
npm run dev
```

Se abre en `http://localhost:3100`. Para que la API acepte cambios desde ahí, `ADMIN_PANEL_BASE_URL` tiene que ser esa
dirección.

| Comando | Qué hace |
|---|---|
| `npm run typecheck` | Comprueba los tipos |
| `npm test` | Pruebas de componentes |
| `npm run e2e` | Recorridos completos, contra la API con integraciones falsas |
| `npm run api:types` | Vuelve a generar los tipos. Hace falta después de cambiar la API |

## Reglas

- No se guarda nada en el navegador ni se escribe en su consola: `tests/no-storage.test.ts` lo comprueba.
- No se usan atributos `style`: la política de seguridad los bloquea.
- Cada código de error de la API necesita su texto en `es-AR.json`.

La puesta en marcha con Docker, los operadores y los problemas comunes están en el
[runbook](../../docs/runbooks/admin-panel.md).
