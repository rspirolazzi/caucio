# Investigación: Panel Admin

**Fecha**: 2026-12-27 | **Plan**: [plan.md](plan.md)

Cada hallazgo sale de leer este repositorio, salvo que diga *Probado*. Lo que falta comprobar contra
servicios reales está en "Riesgos que se validan primero" del plan.

## D1. Interfaz: Next.js en un proyecto nuevo, `apps/admin-panel`

- **Decisión**: Next.js 16 con App Router, servido por su propio proceso, sin acceso a bases ni secretos.
  El navegador llama a la API en el mismo dominio, en `/api`.
- **Razón**: SPECS.md (RF-005.1) y el Documento Técnico ya fijan Next.js. Un solo dominio permite una
  cookie que JavaScript no puede leer y evita CORS.
- **Servidor en vez de archivos estáticos**: Next inserta scripts en la página. Con un servidor llevan un
  valor único por respuesta y la política de seguridad no necesita permitir scripts arbitrarios.
- *Probado*: el valor llega a todos los scripts si cada página se genera en la solicitud. La misma política bloquea
  los atributos `style`, así que los estilos van en CSS.
- **TypeScript 5.9** en este proyecto: `openapi-typescript` 7 lo exige y la página de seguimiento usa el 7.
- **Alternativas**: Vite con React, como la página de seguimiento (más liviano, pero contradice los
  documentos); un kit de componentes (la marca ya tiene sus tokens y hay pocas pantallas).

## D2. Dependencias de la interfaz

| Paquete | Para qué | Por qué no hacerlo a mano |
|---|---|---|
| `swr` | Consultas y actualización periódica | Evita pedidos repetidos y datos viejos entre pantallas |
| `uqr` | Código QR del segundo factor | El secreto no puede enviarse a un servicio externo |
| `@fontsource-variable/*` | Fuentes de la marca | Se sirven desde el panel, sin llamar a Google |
| `openapi-typescript` (desarrollo) | Tipos desde el contrato real de la API | Un campo cambiado rompe la compilación y no la pantalla |
| Vitest, Testing Library | Pruebas de componentes | Vitest ya se usa en el repositorio |
| Playwright con axe | Recorridos completos y accesibilidad | FR-039 y SC-004 solo se comprueban en un navegador |

## D3. Avance por consulta periódica, no por WebSocket

- **Decisión**: consultar cada 2 segundos mientras haya algo en curso, y detenerse al terminar o al ocultar
  la pestaña.
- **Razón**: cumple los 5 segundos de SC-003 con las consultas que ya existen. Un WebSocket agregaría un
  canal, su autenticación y su reconexión para pocos operadores.
- Estas consultas llevan el encabezado `X-Background-Request: 1`, que la API no cuenta como actividad
  (FR-006).

## D4. Sesión propia guardada en el servidor

- **Decisión**: una cookie con un valor aleatorio de 256 bits, `HttpOnly`, `SameSite=Strict` y `Secure`. En
  la base se guarda solo su SHA-256. Cada solicitud lee la sesión y el operador.
- **Razón**: desactivar a alguien o cambiar su rol tiene efecto en la acción siguiente (FR-007). Un JWT
  seguiría valiendo hasta vencer.
- **Solicitudes falsas desde otros sitios**: además de `SameSite`, toda operación que modifica exige que el
  encabezado `Origin` sea el del panel.
- **`Secure`**: se omite solo si la dirección configurada es `http` y `APP_ENV=local`. Fuera de local, la
  API no arranca con una dirección `http`.

## D5. Un solo formulario de ingreso

- **Decisión**: correo, contraseña y código se envían juntos. Todo error responde igual: `401
  INVALID_CREDENTIALS`, también con la cuenta bloqueada o inexistente. Si la cuenta no existe, se calcula una
  contraseña de descarte para que tarde lo mismo.
- **Razón**: pedir el código en un segundo paso revelaría que la contraseña era correcta, y FR-005 lo
  prohíbe.
- **Primer ingreso**: con contraseña temporal y sin segundo factor, se abre una sesión de configuración de 15
  minutos que solo permite cambiar la contraseña y configurar el segundo factor.

## D6. Contraseñas y segundo factor sin dependencias nuevas

- **Contraseñas**: `scrypt` de Python, N=2^16, r=8, p=2, con 64 MB por cálculo. *Probado*: 0,43 s en esta
  máquina. Se calcula fuera del hilo principal y de a dos a la vez, para acotar la memoria.
- **Código temporal**: RFC 6238, 6 dígitos, 30 segundos, tolerancia de un período. Son unas 20 líneas que se
  prueban con los valores de la norma. Se guarda el último período usado para no aceptar dos veces el mismo
  código.
- **Secreto del segundo factor**: se guarda cifrado con Fernet, de `cryptography`, que ya está instalado. La
  clave, `OPERATOR_MFA_ENCRYPTION_KEY`, viene del entorno y admite varios valores para rotarla.
- **Por qué no en el gestor de secretos**: con `SECRET_STORE=docker` un proceso no puede leer lo que guardó
  antes de reiniciarse, y nadie podría entrar después de un reinicio.
- **Códigos de recuperación**: 10, de 80 bits, guardados como SHA-256. Reemplazan al código una sola vez.
- **Alternativas**: Argon2id (preferible en abstracto, pero agrega un paquete compilado; `scrypt` es una
  opción aceptada); `pyotp` (ahorra pocas líneas).

## D7. Se elimina el modo OIDC y se limita el token de desarrollo

- **Hallazgo**: la API acepta `AUTH_MODE=oidc` o un token fijo de desarrollo. Ninguno pasa por el segundo
  factor.
- **Decisión**: `AUTH_MODE` acepta `session`, el valor por defecto, y `dev`, solo con `APP_ENV=local`. Se
  elimina el código de OIDC.
- **Razón**: FR-002 no admite una entrada sin segundo factor. No hay proveedor instalado ni pruebas de OIDC.
- **Efecto**: en producción, los comandos de los runbooks con token dejan de servir. Las acciones pasan al
  panel; las que quedan fuera usan una sesión.

## D8. Permisos en un solo lugar

- **Decisión**: una dependencia común de todos los routers de `/admin`. Las consultas piden cualquier rol; el
  resto pide `admin`. Única excepción: comprobar la salud (FR-015), que no modifica el comercio.
- **Comprobación**: una prueba recorre todas las rutas registradas. Cada una debe responder `401` sin sesión y
  `403` con rol de lectura si modifica. Una ruta nueva sin permiso hace fallar la prueba.

## D9. Actividad registrada antes de actuar

- **Decisión**: la misma dependencia guarda la acción, sin resultado, en una transacción propia antes de
  ejecutarla. Al responder se completa el resultado, una sola vez. Un trigger rechaza cualquier otro cambio.
- **Razón**: si el proceso muere, queda constancia de quién lo intentó. Registrar al final perdería justo ese
  caso, y repetirlo en cada servicio permite olvidar uno.
- **Operaciones largas**: se registra `accepted` con una referencia. El resultado final se lee de la operación
  al consultar.
- **Sin textos libres**: un correo desconocido en el ingreso no se guarda, porque puede ser una contraseña
  escrita en el campo equivocado.
- El historial de licencias (SPEC-008) no cambia. El autor pasa a ser el correo del operador.

## D10. Agregar y quitar canales

- **Hallazgo**: `reconciliation._ensure_source_for_channel` ya crea y repara todo lo de un canal, y cada
  llamada puede repetirse.
- **Agregar**: la solicitud reserva el canal en `tenant_channels`, con la fila del comercio bloqueada y el
  límite comprobado. Un worker ejecuta esa función.
- **Quitar**: la solicitud borra la fila de `tenant_channels` y deja la configuración `disabled`, así la
  reconciliación no lo recrea y el lugar se libera. El worker retira la ruta, borra lo de Convoy y n8n, los
  secretos y la configuración.
- **Una tabla, sin tabla de pasos**: a diferencia de una suspensión, reintentar repite todo sin riesgo. Alcanza
  con guardar el paso que falló.
- **Cola**: `licensing`. La de altas atiende de a una y puede demorar minutos, lo que incumple SC-006. Ese
  worker necesita montar las plantillas de n8n, que hoy no tiene.
- **`sync_ingress_routes` pasa a la misma cola**: hoy, desactivar un canal durante un alta tarda hasta que esa
  alta termina.
- **Suspender con un cambio pendiente**: se permite, porque el corte tiene prioridad. El cambio espera, y si
  encuentra el comercio inactivo queda `incomplete` para reintentar.
- **Suspensión y canal a medio quitar**: los pasos de licencia ignoran las configuraciones sin fila en
  `tenant_channels`. Si no, una reactivación fallaría al activar un endpoint borrado.
- *Probado*: borrar y recrear un canal no afecta a los demás. Convoy sigue tratando como duplicado un pedido ya
  recibido por el canal anterior.
- **Historial**: los pedidos y sus estados quedan en Medusa. Las cantidades de entrega vienen de Convoy y dejan
  de verse para el canal quitado.

## D11. Los usuarios del comercio viven en Medusa

- **Hallazgo**: la plataforma muestra una copia hecha en el alta. Cuando el comerciante administre sus usuarios
  (SPEC-006), esa copia será falsa.
- **Decisión**: leer y modificar `panel_user` en el Medusa del comercio. `panel_users` sale del detalle.
- **Límite de 3**: se controla en una transacción de esa base, con bloqueo. Vale también para SPEC-006 y para
  dos operadores a la vez (SC-009).
- **Revocar**: marca `revoked_at` en lugar de borrar, para conservar la autoría de los cambios de estado. Volver
  a crear el mismo correo reutiliza la fila.
- **Hallazgo**: `must_change_password` se guarda y nadie lo comprueba. Ahora los dos lugares que resuelven a la
  persona rechazan a quien tenga una contraseña temporal o esté revocado.
- **Hallazgo**: no hay ingreso para usuarios del comercio. Se agrega solo la operación interna que valida la
  contraseña temporal y la cambia; SPEC-006 pondrá la pantalla y el límite de intentos.
- **Hallazgo**: el alta guarda las contraseñas iniciales en el gestor de secretos y nadie las lee. Se deja de
  guardarlas; el operador genera una nueva cuando la va a entregar.

## D12. Cambio de nombre

- **Hallazgo**: el nombre que ven los consumidores en avisos y seguimiento sale de `MERCHANT_NAME`, una variable
  del contenedor. Cambiarla exige reemplazarlo, con unos 20 segundos sin servicio.
- **Decisión**: guardar el nombre en la base del comercio y usar la variable solo si falta. Se escribe primero en
  Medusa y después en la plataforma; si falla, se repite sin riesgo.
- **Suspendidos**: el bloqueo de acceso de Medusa deja pasar esa operación interna, porque la especificación
  permite el cambio.

## D13. Dos operadores a la vez

- **Decisión**: los cambios de nombre, plan, rol y secreto envían el valor que el operador veía
  (`expected_…`). Si ya cambió, la API responde `409 STALE_DATA` y el panel muestra el actual.
- **Razón**: una versión general del comercio produciría conflictos por cambios sin relación, como una
  comprobación de salud.

## D14. Listado

- **Decisión**: páginas numeradas de 25, con total. La búsqueda compara el nombre y también el identificador,
  que ya está sin acentos. Los canales se cuentan en la misma consulta.
- **Razón**: 500 comercios no justifican un índice de texto ni un buscador.
- **Planes**: nueva consulta `GET /admin/plans`, para que el formulario muestre el límite real de Keygate.

## D15. Ingesta: dos correcciones

- **Hallazgo**: una entrega descartada por Convoy se informa como fallida, y no hay cantidad de descartadas. Se
  separan los dos resultados; el aviso de fallos de SPEC-004 sigue contando ambos.
- **Hallazgo**: las cantidades se calculan sobre un máximo de páginas y no avisan si faltan datos. Se filtra por
  fecha en Convoy y la respuesta indica `truncated`.
- `last_error` contiene texto de otro servicio: el panel no lo muestra.

## D16. Publicación

- **Decisión**: Traefik publica en `ADMIN_PANEL_HOST` el panel y, en `/api`, solo `/admin/` y `/auth/`. El resto
  de la API (`/internal`, `/metrics`, documentación) no se publica. El ingreso admite 10 intentos por minuto y
  dirección.
- **TLS**: el Traefik de este repositorio solo escucha en el puerto 80. En producción hace falta HTTPS delante;
  sin él, la API no arranca.
- **Primer administrador y recuperación**: un comando dentro del contenedor de la API, que muestra la contraseña
  temporal una vez.
