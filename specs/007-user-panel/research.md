# Investigación: Panel Usuario

**Fecha**: 2026-12-28 | **Plan**: [plan.md](plan.md)

Cada hallazgo sale de leer este repositorio, salvo que diga *Probado*. Lo que falta comprobar está en "Riesgos que se
validan primero" del plan.

## D1. La aplicación habla directo con el Medusa de su comercio

- **Decisión**: Traefik publica, en el dominio de la aplicación, `/api/{comercio}/…` hacia `/panel/…` del Medusa de ese
  comercio. Es el mismo mecanismo que ya usa el seguimiento. No hay un servicio intermedio.
- **Razón**: SPECS.md pide consumir el Medusa del comercio y no una API central. Los datos de un comercio no pasan por
  un proceso compartido, y una caída de `admin-api` no frena la operación.
- **Qué queda sin publicar**: `/internal`, `/admin`, `/store` y `/auth` de Medusa no tienen ruta (FR-011).
- **Comercio inexistente**: una ruta general responde lo mismo que un ingreso incorrecto. Puede distinguirse por el
  tiempo de respuesta. Se acepta: el identificador ya aparece en las direcciones de seguimiento.
- **Comercio suspendido**: la ruta sigue publicada, para poder explicar la situación.
- **Alternativa**: un intermediario en FastAPI. Agrega un salto, concentra los datos de todos los comercios y repite los
  permisos en dos lugares.

## D2. Rutas nuevas en `/panel`, sobre los servicios que ya existen

- **Decisión**: `/panel` identifica a la persona por su sesión y llama a los mismos servicios que `/internal`. No se
  reutilizan las rutas internas.
- **Razón**: `/internal` confía en un token compartido y en el encabezado `X-Actor-Id`. Publicarlas permitiría hacerse
  pasar por cualquiera.
- Un solo envoltorio comprueba sesión, contraseña temporal, rol y origen. Una prueba recorre todas las rutas de `/panel`
  sin sesión y con cada rol (SC-005).

## D3. Sesión guardada en el servidor, no JWT

- **Decisión**: un valor aleatorio de 256 bits; en la base solo su SHA-256. La web lo recibe en una cookie `HttpOnly`,
  `SameSite=Strict`, con `Path=/api/{comercio}`. Android lo recibe en la respuesta y lo guarda en el almacenamiento
  protegido (`expo-secure-store`).
- **Razón**: revocar, cambiar el rol o la contraseña debe valer en la acción siguiente (FR-006). Un JWT vale hasta
  vencer. Es el mismo criterio que SPEC-005. SPECS.md mencionaba JWT como opción.
- **Otros sitios**: con cookie, toda operación que modifica exige `Origin` igual a `USER_PANEL_BASE_URL`. Con
  `Authorization` no hace falta, porque ningún navegador lo agrega solo.
- **Medusa Auth**: descartado. Los usuarios viven en `panel_user`, con contraseñas `scrypt` propias.

## D4. Bloqueo y límite de intentos

- 5 fallos seguidos bloquean 15 minutos, contados en `panel_user`. Traefik limita además los intentos por dirección de
  origen. Todo rechazo es `401 INVALID_CREDENTIALS` y, si la cuenta no existe, se calcula una contraseña de descarte.
- Cada cálculo usa 32 MB y el contenedor tiene 512 MB: se hacen de a dos a la vez, y el resto espera.
- Una persona ajena podría bloquear una cuenta conociendo comercio y correo. Se acepta: dura 15 minutos y el operador o
  el `admin` lo levantan generando otra contraseña.

## D5. Actualización por consulta cada 3 segundos

- **Decisión**: la aplicación repite la consulta que está en pantalla y el contador de avisos. El servidor responde
  `304` si nada cambió.
- **Razón**: cumple los 5 segundos de SC-002 con hasta 3 personas por comercio. Una conexión permanente necesitaría un
  cliente distinto en Android, reconexión propia y otra configuración en Traefik.
- **Descartado**: pedir "lo cambiado desde tal hora". Una transacción larga puede guardar una fecha anterior a la última
  consultada, y ese cambio no se vería nunca.
- Llevan `X-Background-Request: 1`, que no cuenta como uso (FR-005). En Android se detienen al pasar a segundo plano. En
  la web siguen con la pestaña oculta, para poder sonar, aunque el navegador puede espaciarlas.

## D6. Avisos: la lista sale de los envíos que ya se registran

- **Hallazgo**: por cada pedido nuevo, cancelación y fallo de recepción ya se crea un envío `in_app` por persona, que
  espera a la bandeja de Novu. Lo crea el despachador **después** de consultar al servicio de notificaciones, así que
  con ese servicio caído no habría aviso.
- **Decisión**: crear ese registro en la misma transacción que el hecho, ya entregado, y agregarle `read_at`. La lista
  del Panel Usuario lo lee. El despachador se ocupa solo de los correos.
- **Resultado**: cumple FR-022 y SC-008 sin otra tabla, y conserva los 90 días y el registro de SPEC-004.
- El aviso de una cancelación queda leído para quien la hizo.
- **Constitución 3.6**: pide avisos "in-app vía Expo y/o email", y Novu como infraestructura de notificaciones. Los
  avisos se ven en Expo y Novu sigue enviando todo lo que sale de la plataforma. **No hace falta enmendarla.** Sí se
  ajusta SPEC-004: la bandeja del comerciante ya no espera a Novu 3.22.0; la del comprador, sí.

## D7. Los eventos del canal no deben perderse cuando el comercio cambia el estado

- **Hallazgo**: la ingesta usa las mismas reglas que una persona. Si el evento no corresponde a un paso permitido,
  Medusa responde 422 y no guarda **nada** del evento. Hoy pasa poco porque nadie cambia estados a mano. Con este panel
  pasaría a diario:

  | Situación | Hoy |
  |---|---|
  | El comercio pasó el pedido a "Listo" y el canal informa "En preparación" | Evento rechazado |
  | El canal salta pasos, de "En preparación" a "En viaje" | Evento rechazado |
  | El primer evento de un pedido ya dice "Listo" | **El pedido no se crea** |
  | El comercio agregó un estado entre "En preparación" y "Listo", y el canal informa "Listo" | Evento rechazado |
  | El comercio reemplazó "Listo" por uno propio | Todo evento "Listo" se rechaza |

- **Decisión**, solo para eventos del canal:
  1. Un estado reemplazado se traduce al propio que lo reemplaza, en la versión del pedido.
  2. Si el informado está más adelante, el pedido avanza directo, con una sola entrada en el historial. No se inventan
     pasos intermedios.
  3. Si está más atrás o el pedido ya se cerró, el pedido **conserva su estado**. Se guardan los demás datos y lo que
     informó el canal, y la aplicación muestra la diferencia.
- Las personas siguen limitadas a los pasos permitidos. Un estado inexistente se sigue rechazando.
- **Cambia una regla de SPEC-003** (`contracts/state-catalog-rules.md`) y su prueba. No toca la Constitución: Medusa
  sigue validando y siendo la única verdad del estado.
- **Alternativa**: dejarlo como está y avisar. Descartada: se perderían pedidos y cancelaciones reales.

## D8. Datos del pedido que hoy se pierden

- `options` de cada producto ("sin cebolla") llega en el contrato de ingesta, pero no se guarda. Un precio faltante se
  guarda como 0, y una moneda faltante, como USD.
- **Decisión**: guardar opciones y precio informado en los datos del producto, y dejar la moneda nula. Los pedidos
  anteriores no se corrigen.

## D9. Lista, búsqueda y compradores

- **Orden y filtro de fechas**: por recepción (`created_at`). La fecha del canal puede faltar o venir atrasada, y se
  muestra en el detalle.
- **Páginas**: de a 50, por posición y no por número, para que un pedido nuevo no repita filas. La actualización
  automática pide de una vez lo ya cargado, hasta 200. Lo más viejo se actualiza al abrirlo.
- **Búsqueda**: por fragmento, sin distinguir mayúsculas ni acentos, sobre número y comprador. *Probado* con
  10.000 pedidos de ejemplo en PostgreSQL 16: unos 25 ms sin un índice especial, 4 ms la lista de compradores y 1 ms la
  de pedidos.
- **El texto buscado va en el encabezado `X-Search`** y no en la dirección de la API ni en la de la pantalla. Traefik y
  Medusa registran las direcciones y el navegador las guarda en su historial, y puede ser el dato de un comprador. Se
  acepta perderlo al recargar.
- **Compradores**: se agrupan por `notification_consumer`, que ya distingue por canal. La misma persona en dos canales
  aparece dos veces: unirlas podría mezclar a personas distintas. Un pedido sin identificador, correo ni teléfono no
  crea comprador, y se encuentra por la búsqueda de pedidos.
- El documento de identidad no se muestra: ninguna tarea lo necesita.

## D10. Estados propios

- Falta quitar un estado: se agrega la acción `remove` al servicio versionado. Quitar un reemplazo devuelve el original.
- **Claves**: `CUSTOM_1`, `CUSTOM_2`…, sin reutilizar números de versiones anteriores. Cumplen el patrón vigente y no
  exigen traducir el nombre.
- La vista previa la calcula el servidor con la misma función que guarda.

## D11. Aplicación: Expo SDK 58, una sola base de código

- **Decisión**: `apps/user-panel` con Expo 58, Expo Router y React Native Web. La web se exporta como archivos
  estáticos y los sirve nginx. Android se compila en esta máquina con `expo prebuild` y Gradle, sin EAS.
- **Razón**: la Constitución fija Expo y excluye a la APK de Docker. No hace falta una cuenta externa.
- *Probado*: el proyecto se crea y exporta la web en 25 s, y `openapi-typescript` 7 genera los tipos de este contrato con
  TypeScript 6, el que trae Expo.
- **Entorno**: Node 24, JDK 17, SDK de Android 35 a 37 e imágenes de emulador ya están instalados. Falta crear un
  emulador.
- **Dependencias propias**: `swr` para consultas (ya se usa), `expo-secure-store` para la sesión, `expo-audio` para el
  sonido, `expo-clipboard` para copiar y `expo-build-properties` para permitir `http` solo en la compilación local. La
  hoja de compartir viene con React Native.
- **Sin conexión**: se detecta cuando una consulta falla, no con un paquete aparte. Un equipo puede tener red y no
  llegar al servidor.
- **Pruebas**: Jest con `jest-expo` y Testing Library para componentes; Playwright con axe para la web; lista manual en
  emulador para Android. Automatizar Android agregaría una herramienta para pocos recorridos.

## D12. Seguridad de la aplicación

- **Web**: `script-src 'self'`, sin scripts en la página, `connect-src 'self'` y `frame-ancestors 'none'`.
- *Probado* en un navegador con la exportación de Expo 58: los scripts funcionan con esa política. Los estilos no:
  React Native Web los agrega en la página, y al bloquearlos se rompe el diseño. Por eso `style-src` admite
  `'unsafe-inline'`. No permite ejecutar código, y los datos del canal se muestran siempre como texto.
- Toda respuesta de `/panel` lleva `Cache-Control: no-store`. La aplicación guarda en el equipo solo el identificador
  del comercio y, en Android, la sesión.
- Android: `allowBackup` desactivado y `http` prohibido fuera de la compilación local.

## D13. Registro de acciones

- **Decisión**: una tabla de solo agregado en la base del comercio, `panel_activity`, para ingresos, bloqueos y cambios
  de usuarios, estados y credenciales. El cambio y su registro se guardan juntos.
- Los envíos de credenciales pasan por otro servicio: se registra el resultado al terminar.
- No tiene pantalla en esta entrega. Se consulta según el runbook.
