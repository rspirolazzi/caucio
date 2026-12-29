# Contrato: publicación, ingreso y permisos

**API**: [user-panel.openapi.yaml](user-panel.openapi.yaml) | **Modelo**: [../data-model.md](../data-model.md)

## Publicación (Traefik)

En `USER_PANEL_HOST`, por prioridad:

| Ruta | Destino | Límite por dirección |
|---|---|---|
| `POST /api/{comercio}/session` y `PUT /api/{comercio}/me/password` | `/panel/…` de su Medusa | 10 por minuto |
| `/api/{comercio}/…` | `/panel/…` de su Medusa | 600 por minuto |
| `/api/…` sin comercio conocido | nginx de la aplicación | 10 por minuto |
| Todo lo demás | nginx de la aplicación | Sin límite |

- La ruta se escribe al dar de alta y en la sincronización de cada hora, así que llega también a los comercios
  existentes. Se mantiene durante la suspensión y se borra al deshacer un alta.
- Ninguna combinación de `..`, dobles barras o caracteres codificados llega a `/internal`, `/admin`, `/store` ni `/auth`.
- Para un comercio desconocido, nginx responde `401 INVALID_CREDENTIALS` al ingreso y `401 UNAUTHORIZED` al resto.
- `GET /config.json`, servido por nginx, informa el contacto de soporte. No tiene secretos.

## Ingreso

| Situación | Respuesta |
|---|---|
| Datos correctos | `200` |
| Contraseña temporal vigente | `200` con `must_change_password: true` |
| Datos correctos, comercio suspendido | `403 TENANT_SUSPENDED`, sin crear sesión |
| Dato incorrecto; cuenta inexistente, revocada o bloqueada; contraseña temporal vencida | `401 INVALID_CREDENTIALS`, siempre igual |

- Suma un fallo todo rechazo sobre una cuenta vigente y no bloqueada, también al cambiar la contraseña. Durante el
  bloqueo no se evalúa nada.
- Se calculan como máximo dos contraseñas a la vez por comercio.
- La contraseña nueva tiene de 12 a 128 caracteres y es distinta de la actual y del correo.

## Sesión

- Web: cookie `caucio_panel_session`, `HttpOnly`, `SameSite=Strict`, `Path=/api/{comercio}` y `Secure` si la dirección
  es `https`. La respuesta trae `token: null`.
- Android: `token` en la respuesta y después `Authorization: Bearer`.
- Una solicitud con cookie que modifica y tiene un `Origin` distinto de `USER_PANEL_BASE_URL`, o no lo tiene, responde
  `403 INVALID_ORIGIN`. El ingreso web también lo exige.
- `X-Background-Request: 1` indica una consulta automática, que no cuenta como uso.
- Toda respuesta lleva `Cache-Control: no-store` y `X-Correlation-ID`.

## Orden de los controles

1. Sesión válida; si no, `401 UNAUTHORIZED`.
2. Comercio activo; si no, `403 TENANT_SUSPENDED`. Quien no tiene sesión no se entera de la suspensión.
3. `Origin`, si corresponde.
4. Contraseña temporal ya cambiada; si no, `403 PASSWORD_CHANGE_REQUIRED`.
5. Rol, según `x-minimum-role`; si no, `403 FORBIDDEN`.
6. Datos de la solicitud.

La suspensión se comprueba en el control global de SPEC-008, que sigue bloqueando todo lo que no esté en su lista.

## Usuarios

- Mismas reglas que SPEC-005: hasta 3, contraseña temporal visible una vez y vencimiento a los 7 días.
- Revocar o bajar de rol al único `admin`, también si es uno mismo: `409 LAST_ADMIN`. Quien todavía no cambió su
  contraseña temporal no cuenta como `admin`, porque puede no ingresar nunca. El operador no tiene esta regla.
- El límite lo cuenta la base de cada comercio, así que vale para cambios simultáneos con el Panel Admin.

## Configuración

| Variable | Dónde | Regla |
|---|---|---|
| `USER_PANEL_HOST` | `admin-api` | Nombre del dominio. Vacío: no se publica |
| `USER_PANEL_BASE_URL` | `admin-api` y cada Medusa | Fuera de local debe ser `https` |
| `SUPPORT_CONTACT` | Contenedor de la aplicación | Texto que se muestra al suspender |
| `EXPO_PUBLIC_API_URL` | Compilación de Android | Dirección fija en el instalable |
