# Quickstart: validación del Panel Admin

Guía para comprobar SPEC-005 una vez implementada. Reglas en [contracts/](contracts/), estados en
[data-model.md](data-model.md).

## Requisitos

- Docker con Compose, Node.js 22 y el `.venv` de `apps/admin-api`.
- En `apps/admin-api/.env`: `APP_ENV=local`, `ADMIN_PANEL_HOST=admin.localhost`,
  `ADMIN_PANEL_BASE_URL=http://admin.localhost` y `OPERATOR_MFA_ENCRYPTION_KEY`, generada con:

  ```bash
  python -c "import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
  ```

- Una app autenticadora.

## 1. Pruebas automáticas

```bash
docker compose -p foodintegration-test -f infra/compose/docker-compose.test.yml up -d --wait
```

```bash
cd apps/admin-api
export TEST_POSTGRES_URL=postgresql://postgres:postgres_test@localhost:55433/postgres
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m ruff check src tests
.venv/Scripts/python -m mypy src
```

```bash
cd apps/admin-panel && npm ci && npx tsc --noEmit && npm test && npm run build && npm run e2e
cd ../medusa-tenant && npx tsc --noEmit
```

Esperado: todo pasa. Incluye la prueba que recorre todas las rutas sin sesión y con rol de lectura (SC-005), la que
compara los tipos del panel con la API y la que exige un texto por cada código de error.

## 2. Primer ingreso (historia 1)

```bash
docker compose --env-file apps/admin-api/.env \
  -f infra/compose/docker-compose.yml --profile integrations up --build -d
docker compose --env-file apps/admin-api/.env -f infra/compose/docker-compose.yml \
  exec admin-fastapi python -m admin_api.scripts.operators create-admin --email operador@example.com
```

| Prueba | Esperado |
|---|---|
| Entrar en `http://admin.localhost` con la contraseña temporal | Pide contraseña nueva y segundo factor, y muestra 10 códigos una vez |
| Abrir `/tenants` antes de terminar | No muestra datos |
| Repetir `create-admin` | Se rechaza |
| Contraseña incorrecta, código incorrecto, correo inexistente | El mismo mensaje y tiempos parecidos |
| Cinco fallos y después los datos correctos | Sigue rechazado durante 15 minutos |
| El mismo código dos veces, o un código de recuperación dos veces | La segunda se rechaza |
| Dejar abierta una pantalla con avance durante 30 minutos | La sesión vence |
| `curl http://admin.localhost/api/internal/...` y `/api/metrics` | `404` |

## 3. Comercios (historias 2 y 3)

| Prueba | Esperado |
|---|---|
| 500 comercios de prueba; buscar por nombre sin acento y filtrar | Resultado en menos de 2 s; la dirección conserva el filtro |
| Alta `starter` con 3 canales | El formulario no deja enviar |
| Alta válida, con doble clic | Un solo comercio; el avance se actualiza solo |
| Alta con n8n detenido | Paso fallido, texto en español y botón para reintentar |
| Detener el Medusa de un comercio y comprobar su salud | Solo `medusa` figura caído |
| Cambiar el nombre mientras entran pedidos | Ninguno se pierde; el seguimiento muestra el nombre nuevo |
| Cambiar el nombre desde dos ventanas | La segunda recibe el aviso de datos cambiados |

## 4. Licencias (historia 4)

Suspender (motivo y nombre del comercio), reactivar, cambiar de plan y reintentar con Convoy detenido. Resultados
esperados en el [quickstart de SPEC-008](../005-license-suspension/quickstart.md), ahora desde el panel.

## 5. Canales (historia 5)

Con un comercio `pro` que recibe pedidos por dos canales durante toda la prueba:

1. Agregar un tercero: menos de 2 minutos, también durante el alta de otro comercio.
2. Cargar su secreto y enviar un pedido firmado a la dirección mostrada: entra. El secreto no vuelve a aparecer.
3. Desactivarlo y activarlo: conserva la configuración.
4. Detener el Medusa del comercio, enviar un pedido e intentar quitar el canal: la confirmación indica 1 pendiente.
5. Quitarlo: la dirección responde `404`, no quedan objetos suyos en Convoy ni en n8n, y los pedidos siguen en
   Medusa.
6. Volver a agregarlo: un pedido nuevo entra y uno anterior reenviado no se duplica.
7. Repetir 1 y 5 con n8n detenido: queda incompleto y se completa al reintentar.
8. Dos altas de canal simultáneas con un solo lugar libre: una se rechaza.
9. Quitar un canal con n8n detenido, suspender y reactivar: la reactivación termina y después el cambio se completa.

Esperado: los dos canales originales no pierden ningún pedido.

## 6. Usuarios (historia 6)

| Prueba | Esperado |
|---|---|
| Crear hasta 3 y un cuarto | `MAX_USERS_REACHED`; también con dos solicitudes simultáneas |
| `change-password` con la contraseña temporal | El usuario pasa a `active`. Antes, toda acción suya responde `403` |
| Generar otra contraseña | La anterior deja de servir |
| Revocar | Su próxima acción responde `403`; el historial conserva su autoría; se libera un lugar |
| Comercio suspendido | Crear y modificar usuarios se rechaza |

## 7. Ingesta, operadores y actividad (historias 7 y 8)

1. Enviar un pedido correcto, uno con un estado desconocido y uno con el workflow desactivado. Las cantidades, la
   lista y la alerta coinciden, sin datos de compradores.
2. Detener Convoy: la sección avisa que no hay datos y el resto funciona.
3. Crear un operador de lectura: no ve acciones, y la API las rechaza. Desactivarlo con la sesión abierta: su
   próxima acción se rechaza.
4. Desactivar al último administrador: se rechaza, también con dos solicitudes simultáneas.
5. Matar la API durante una acción: queda en la actividad como "sin confirmar".
6. `UPDATE` y `DELETE` sobre `operator_activity`: el trigger los rechaza.
7. Buscar las contraseñas, secretos y códigos usados en los registros y en las tablas de plataforma: ninguno.

## 8. Accesibilidad

`npm run e2e` incluye axe en todas las pantallas. A mano: completar un alta y una suspensión usando solo el teclado.
