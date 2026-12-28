# Contrato: acceso, permisos y actividad

**API**: [admin-panel.openapi.yaml](admin-panel.openapi.yaml) | **Modelo**: [../data-model.md](../data-model.md)

## Ingreso

`POST /auth/login` recibe `email`, `password` y `code`, que puede ser el código de la app o uno de
recuperación.

| Situación | Respuesta |
|---|---|
| Todo correcto | `200`, `stage: active` |
| Contraseña temporal vigente o segundo factor sin configurar | `200`, `stage: setup`. No necesita `code` |
| Cualquier dato incorrecto, código faltante o repetido, cuenta inexistente, desactivada o bloqueada, contraseña temporal vencida | `401 INVALID_CREDENTIALS`, siempre igual |

- Suma un fallo todo intento rechazado sobre una cuenta activa y no bloqueada. Al quinto seguido se bloquea 15
  minutos. Durante el bloqueo no se evalúa nada.
- El texto en pantalla es uno solo: los datos no son correctos o el acceso está bloqueado por unos minutos.

## Configuración inicial

1. `POST /auth/setup/password`: de 12 a 128 caracteres, distinta de la temporal y del correo.
2. `POST /auth/setup/mfa`: devuelve el secreto y su dirección `otpauth://`. Exige haber cambiado la contraseña.
   Repetirlo invalida el secreto anterior.
3. `POST /auth/setup/mfa/confirm`: valida un código, devuelve los 10 códigos de recuperación una única vez y
   cambia la cookie por una sesión `active`.

En `setup`, cualquier otra ruta responde `403 SETUP_REQUIRED`.

## Sesión

- Cookie `caucio_admin_session`; con HTTPS, `__Host-caucio_admin_session`. `HttpOnly`, `SameSite=Strict`,
  `Path=/`.
- Vence a los 30 minutos sin actividad y a las 12 horas. Una solicitud con `X-Background-Request: 1` no cuenta
  como actividad.
- Sin sesión válida: `401 UNAUTHORIZED`. Una operación que modifica con un `Origin` distinto del panel, o sin
  él: `403 INVALID_ORIGIN`.
- Toda respuesta de `/auth` y `/admin` lleva `Cache-Control: no-store`.

## Permisos

| Rutas | `read` | `admin` |
|---|---|---|
| Consultas de `/admin` | Sí | Sí |
| `POST /admin/tenants/{id}/health-checks` | Sí | Sí |
| Todo lo demás de `/admin` | `403 FORBIDDEN` | Sí |

## Operadores

- Crear y restablecer devuelven una contraseña temporal una única vez. Vence a los 7 días.
- Quitar o desactivar al último administrador activo: `409 LAST_ADMIN`. Vale también sobre uno mismo.
  Restablecerlo responde lo mismo: se recupera desde el servidor.
- Cambiar el rol, desactivar o restablecer cierra las sesiones de esa cuenta.
- Desde el servidor:

  ```text
  python -m admin_api.scripts.operators create-admin --email <correo>
  python -m admin_api.scripts.operators reset-access --email <correo>
  ```

  `create-admin` se rechaza si ya hay un administrador activo. Los dos quedan en la actividad con autor
  `server`.

## Contraseñas temporales

Las genera la plataforma, con al menos 80 bits y sin caracteres que se confundan. Valen para operadores y para
usuarios de comercios. Solo aparecen en la respuesta que las crea: ni en registros, ni en la base, ni en la
actividad.

## Actividad

1. La acción se guarda antes de ejecutarse. Si no se puede guardar, no se ejecuta y responde `503`.
2. Al terminar se completa el resultado: `2xx` es `succeeded`, `202` es `accepted`, `4xx` es `rejected` y `5xx`
   es `failed`.
3. Una acción `accepted` muestra el estado actual de su operación. Una acción sin resultado se muestra como
   "sin confirmar".
4. Se registran las acciones que modifican, los ingresos, los intentos fallidos, los bloqueos, los cierres de
   sesión y la configuración inicial. También los rechazos por permiso.
5. Un comercio inexistente se registra con `tenant_id` nulo.
6. Los nombres de los campos aceptados están en una lista fija. Ningún dato enviado por el operador se copia.
