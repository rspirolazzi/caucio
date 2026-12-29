# Especificación de Funcionalidad: Panel Usuario

**Rama de funcionalidad**: `007-user-panel`

**Creado**: 2026-12-28

**Estado**: Borrador

**Entrada**: SPEC-006 "Panel Usuario (Expo — Web/Android/iOS)" de [SPECS.md](../../SPECS.md), interpretada junto
con la [Constitución](../../.specify/memory/constitution.md) 2.1.0 (sección 3.2) y el
[Documento Técnico](../../docs/TECHNICAL_DOCUMENT.md).

**Alcance de esta especificación**: define la aplicación con la que el comerciante trabaja todos los días: entrar,
ver sus pedidos, cambiarles el estado, recibir avisos y administrar sus usuarios, sus estados y los avisos a sus
compradores. Reúne en pantallas capacidades que ya existen (SPEC-003, SPEC-004 y SPEC-005) y agrega lo que falta: el
ingreso, el listado de pedidos y la lista de avisos. No define los reportes (SPEC-009).

El número de carpeta (007) es correlativo y no coincide con el número de SPECS.md (SPEC-006).

## Clarifications

### Session 2026-12-28

- Q: ¿Qué plataformas entran en la primera entrega? → A: Web y Android. iOS queda preparado, pero no se valida ni se
  publica todavía.
- Q: ¿Cómo recibe su acceso un usuario invitado? → A: Con una contraseña temporal que se muestra una vez y entrega el
  administrador del comercio. No se envía por correo.
- Q: ¿Qué pasa sin conexión? → A: Se mantiene en pantalla lo último que se vio, con un aviso, y no se permiten cambios.
  No se guardan datos de compradores en el equipo.
- Q: ¿De dónde salen los avisos dentro de la aplicación? → A: De una lista propia del comercio, sin esperar la bandeja
  de Novu.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia de usuario 1 — Entrar a mi comercio (Prioridad: P1)

Como usuario de un comercio, quiero entrar con mi cuenta y crear mi propia contraseña, para que solo mi equipo vea
nuestros pedidos.

**Por qué esta prioridad**: sin un ingreso seguro no se puede mostrar ningún pedido. Hoy el comerciante no tiene cómo
usar la contraseña temporal que recibe.

**Prueba independiente**: entrar con una contraseña temporal, cambiarla, cerrar sesión y volver a entrar; verificar
que la cuenta no sirve en otro comercio y que revocarla corta el acceso.

**Escenarios de aceptación**:

1. **Dado** un usuario con contraseña temporal, **cuando** entra por primera vez, **entonces** debe elegir una propia
   antes de ver cualquier dato.
2. **Dado** un usuario activo, **cuando** ingresa comercio, correo y contraseña correctos, **entonces** ve los
   pedidos de ese comercio y de ningún otro.
3. **Dado** cualquier dato incorrecto, **cuando** intenta entrar, **entonces** se rechaza sin revelar cuál falló ni si
   el comercio o la cuenta existen.
4. **Dado** un equipo donde ya se ingresó, **cuando** se vuelve a abrir la aplicación, **entonces** recuerda el
   comercio y, si la sesión sigue vigente, no pide entrar de nuevo.
5. **Dado** un usuario con la sesión abierta, **cuando** se lo revoca o cambia su rol, **entonces** el cambio vale
   desde su próxima acción.
6. **Dado** un comercio suspendido, **cuando** uno de sus usuarios entra o tiene la sesión abierta, **entonces** ve que
   el servicio está suspendido y a quién contactar, sin acceder a los datos.

---

### Historia de usuario 2 — Ver mis pedidos (Prioridad: P1)

Como usuario de un comercio, quiero ver en una sola lista los pedidos de todos mis canales, para saber qué hay que
preparar sin mirar varias aplicaciones.

**Por qué esta prioridad**: es la razón de ser del producto para el comerciante.

**Prueba independiente**: enviar pedidos por dos canales, verlos aparecer sin recargar, filtrarlos y abrir uno.

**Escenarios de aceptación**:

1. **Dados** pedidos de varios canales, **cuando** se abre la lista, **entonces** cada uno muestra número, canal,
   estado, comprador, total con su moneda y fecha, con los más nuevos primero.
2. **Dada** la lista abierta, **cuando** entra un pedido nuevo o cambia uno, **entonces** se actualiza sola y sin
   perder la posición ni los filtros.
3. **Dada** la lista, **cuando** se filtra por estado, canal o fechas, o se busca por número o comprador,
   **entonces** muestra solo los que coinciden.
4. **Dado** un pedido, **cuando** se abre, **entonces** muestra productos, total, datos del comprador, estado actual,
   estado informado por el canal e historial con quién hizo cada cambio y cuándo.
5. **Dado** un pedido cuyo canal informó un estado que no se reconoce, **cuando** se abre, **entonces** se avisa que
   hay que revisarlo en el canal.
6. **Dado** un comercio sin pedidos o un filtro sin coincidencias, **cuando** se abre la lista, **entonces** se explica
   la situación.

---

### Historia de usuario 3 — Cambiar el estado de un pedido (Prioridad: P1)

Como usuario `write` o `admin`, quiero avanzar un pedido con un toque, para que mi equipo y el comprador sepan cómo va.

**Por qué esta prioridad**: junto con la lista, completa el trabajo diario y es lo que dispara los avisos al comprador.

**Prueba independiente**: llevar un pedido de creado a entregado, cancelar otro, e intentar lo mismo con un usuario
`read`.

**Escenarios de aceptación**:

1. **Dado** un pedido abierto, **cuando** un usuario `write` o `admin` lo mira, **entonces** se le ofrecen solo los
   estados permitidos desde el actual.
2. **Dado** un estado elegido, **cuando** se confirma el cambio, **entonces** se ve al instante, queda en el historial
   con su autor y se avisa al comprador según sus preferencias.
3. **Dada** una cancelación, **cuando** se la elige, **entonces** se pide confirmar y se explica que no se puede
   deshacer y que **el canal de venta no se entera**: hay que cancelarlo también ahí.
4. **Dado** un usuario `read`, **cuando** abre un pedido, **entonces** no ve acciones, y un intento por otra vía se
   rechaza.
5. **Dado** un pedido que otra persona o el canal acaba de cambiar, **cuando** se intenta un cambio que ya no
   corresponde, **entonces** no se aplica, se explica y se muestra el estado actual.
6. **Dado** un doble toque o un corte de red, **cuando** se repite el envío, **entonces** el cambio se aplica una sola
   vez.

---

### Historia de usuario 4 — Enterarme de lo importante (Prioridad: P2)

Como usuario `write` o `admin`, quiero que la aplicación me avise de un pedido nuevo, una cancelación o un problema de
recepción, para actuar a tiempo.

**Por qué esta prioridad**: la lista ya se actualiza sola; los avisos ayudan cuando nadie la está mirando.

**Prueba independiente**: crear y cancelar un pedido y provocar un fallo de recepción; ver los tres avisos, marcarlos
como leídos y activar el correo.

**Escenarios de aceptación**:

1. **Dada** la aplicación abierta en cualquier pantalla, **cuando** entra un pedido, **entonces** aparece un aviso
   visible, suena si el usuario lo permitió y aumenta el contador de no leídos.
2. **Dado** un aviso de un pedido, **cuando** se lo toca, **entonces** abre ese pedido y queda leído solo para esa
   persona.
3. **Dado** un fallo de recepción, **cuando** se registra, **entonces** el aviso indica el canal y qué hacer, sin datos
   técnicos ni del comprador.
4. **Dado** un usuario, **cuando** activa los avisos por correo o el sonido, **entonces** el cambio vale solo para él.
   Al empezar, los avisos en la aplicación están activos y el correo no.
5. **Dado** un usuario `read`, **cuando** ocurre un evento, **entonces** no recibe avisos.

---

### Historia de usuario 5 — Administrar a mi equipo (Prioridad: P2)

Como usuario `admin`, quiero agregar, cambiar y quitar a las personas de mi comercio, para no depender del operador de
la plataforma.

**Por qué esta prioridad**: el operador ya puede hacerlo, así que el comercio opera sin esto, pero con demoras.

**Prueba independiente**: agregar usuarios hasta el límite, entrar con uno, cambiar su rol, revocarlo e intentar quitar
al último administrador.

**Escenarios de aceptación**:

1. **Dado** un comercio con menos de 3 usuarios, **cuando** el `admin` agrega uno con correo y rol, **entonces** ve su
   contraseña temporal una sola vez.
2. **Dado** un comercio con 3 usuarios, **cuando** intenta agregar otro, **entonces** se rechaza e informa el límite.
3. **Dado** un usuario que perdió su contraseña, **cuando** el `admin` genera otra, **entonces** la anterior deja de
   servir y se cierran sus sesiones.
4. **Dado** el único `admin` del comercio, **cuando** intenta revocarse o cambiar su propio rol, **entonces** se
   rechaza.
5. **Dado** un usuario `write` o `read`, **cuando** usa la aplicación, **entonces** no ve esta sección ni puede usarla
   por otra vía.

---

### Historia de usuario 6 — Configurar los avisos a mis compradores (Prioridad: P2)

Como usuario `admin`, quiero cargar mis cuentas de correo, SMS y Telegram y ver qué avisos no llegaron, para que mis
compradores reciban novedades con mi nombre.

**Por qué esta prioridad**: sin credenciales, los compradores no reciben avisos. Hoy solo se cargan con herramientas
técnicas.

**Prueba independiente**: configurar el correo, enviarse una prueba, cambiar un pedido y encontrar el envío; repetir
con datos incorrectos.

**Escenarios de aceptación**:

1. **Dado** un canal de aviso sin configurar, **cuando** el `admin` carga sus datos, **entonces** queda configurado y
   los valores secretos no vuelven a mostrarse.
2. **Dado** un canal configurado, **cuando** se envía una prueba, **entonces** se informa si salió bien o un motivo
   entendible.
3. **Dado** un canal configurado, **cuando** se lo pausa, reemplaza o elimina, **entonces** el cambio vale desde el
   aviso siguiente.
4. **Dados** avisos enviados, **cuando** el `admin` abre el registro, **entonces** ve pedido, canal, resultado y motivo
   de cada fallo, con el destino enmascarado.
5. **Dado** un pedido, **cuando** un usuario `write` o `admin` pide su enlace de seguimiento, **entonces** puede
   copiarlo o compartirlo, y anularlo.

---

### Historia de usuario 7 — Adaptar los estados a mi forma de trabajar (Prioridad: P3)

Como usuario `admin`, quiero agregar o quitar estados propios, para que la aplicación siga los pasos reales de mi
negocio.

**Por qué esta prioridad**: los estados base alcanzan para operar.

**Prueba independiente**: agregar un estado, crear un pedido que pase por él, quitarlo y comprobar que los pedidos
anteriores no cambian.

**Escenarios de aceptación**:

1. **Dado** el flujo del comercio, **cuando** el `admin` agrega un estado con nombre y posición, **entonces** ve cómo
   queda el flujo antes de guardar.
2. **Dado** un cambio guardado, **cuando** entra un pedido nuevo, **entonces** usa el flujo nuevo; los existentes
   siguen con el que tenían.
3. **Dado** un estado propio, **cuando** el `admin` lo quita, **entonces** se avisa que solo afecta a los pedidos
   nuevos.
4. **Dado** un cambio hecho a la vez por otra persona, **cuando** se intenta guardar, **entonces** no se pisa el ajeno:
   se avisa y se muestra el flujo actual.

---

### Historia de usuario 8 — Consultar a mis compradores (Prioridad: P3)

Como usuario de un comercio, quiero buscar a un comprador y ver sus pedidos, para responderle rápido cuando se comunica.

**Por qué esta prioridad**: buscar en la lista de pedidos ya resuelve la mayoría de los casos.

**Prueba independiente**: con dos pedidos del mismo comprador, encontrarlo por nombre y ver ambos.

**Escenarios de aceptación**:

1. **Dados** compradores identificados, **cuando** se abre la sección, **entonces** muestra nombre, contacto,
   cantidad de pedidos y fecha del último.
2. **Dado** un comprador, **cuando** se lo abre, **entonces** muestra sus pedidos en ese comercio.
3. **Dado** un pedido que llegó sin datos del comprador, **cuando** se lista, **entonces** figura en pedidos y no crea
   un comprador vacío.

### Casos límite

- La misma persona trabaja en dos comercios con el mismo correo: son cuentas separadas, con contraseñas separadas.
- Se corta la conexión con un pedido abierto: sigue visible, se avisa desde cuándo no se actualiza y las acciones se
  deshabilitan. Al volver, se actualiza solo.
- Se cierra y se vuelve a abrir la aplicación sin conexión: no muestra pedidos, porque no se guardan en el equipo.
- La sesión vence con un formulario a medio completar: se vuelve al mismo lugar después de entrar y la acción no se
  ejecuta sola.
- El comercio se suspende mientras alguien trabaja: la próxima acción se rechaza y se muestra el aviso de suspensión.
- Entran muchos pedidos juntos: se agrupan en un solo aviso visible, y cada uno queda en la lista de avisos.
- El operador revoca o cambia el rol de una persona al mismo tiempo que el `admin`: ninguno pisa al otro sin saberlo.
- El operador revocó al único `admin`: los demás siguen con su rol y el comercio debe pedir otro al operador.
- Un pedido está en un estado propio que ya se quitó: conserva su nombre y sus pasos hasta cerrarse.
- Se pierde el teléfono con la sesión abierta: la persona o el `admin` pueden cerrar todas sus sesiones.
- El Medusa del comercio no responde: se informa y se reintenta. No se muestran listas vacías como si no hubiera
  pedidos.
- Un pedido llega sin total, sin productos o sin comprador: se muestra lo que hay y se indica lo que falta.

## Requisitos *(obligatorio)*

### Requisitos funcionales

**Ingreso y sesión**

- **FR-001**: La aplicación DEBE pedir comercio, correo y contraseña. DEBE recordar el comercio en ese equipo y permitir
  abrirla desde un enlace que ya lo indique.
- **FR-002**: Una cuenta DEBE servir solo para su comercio. Una cuenta de operador NO DEBE servir para entrar, ni al
  revés.
- **FR-003**: Un usuario con contraseña temporal DEBE elegir una propia antes de acceder a cualquier dato.
- **FR-004**: El sistema DEBE bloquear una cuenta 15 minutos después de 5 intentos fallidos seguidos y limitar los
  intentos por origen. Los mensajes NO DEBEN revelar si un comercio o una cuenta existen.
- **FR-005**: La sesión DEBE cerrarse a los 7 días sin uso y, en todos los casos, a los 30 días. La actualización
  automática NO DEBE contar como uso.
- **FR-006**: Cerrar sesión, revocar, cambiar el rol o generar otra contraseña DEBE tener efecto desde la acción
  siguiente, también en otros equipos.
- **FR-007**: Un usuario DEBE poder cambiar su contraseña y cerrar todas sus sesiones.
- **FR-008**: Con el comercio suspendido, la aplicación NO DEBE mostrar ni modificar datos. DEBE explicar la situación.

**Permisos y aislamiento**

- **FR-009**: Los permisos DEBEN comprobarse en cada acción y no solo ocultando botones:

  | Acción | `read` | `write` | `admin` |
  |---|---|---|---|
  | Ver pedidos, historial y compradores | Sí | Sí | Sí |
  | Cambiar estados y compartir el enlace de seguimiento | No | Sí | Sí |
  | Recibir avisos | No | Sí | Sí |
  | Administrar usuarios, estados y avisos a compradores | No | No | Sí |

- **FR-010**: Un usuario NO DEBE poder leer ni modificar datos de otro comercio, aunque altere la solicitud.
- **FR-011**: Lo que se publique para esta aplicación NO DEBE exponer las operaciones internas de la plataforma ni la
  administración de Medusa.

**Pedidos**

- **FR-012**: La lista DEBE mostrar número, canal, estado, comprador, total con moneda y fecha; ordenar por los más
  nuevos, cargarse por partes, y permitir combinar filtros por estado, canal y fechas con una búsqueda por número o
  comprador.
- **FR-013**: La lista y el pedido abierto DEBEN actualizarse sin intervención, conservando posición y filtros.
- **FR-014**: El detalle DEBE mostrar productos, total, datos del comprador, estado, estado informado por el canal e
  historial con autor, origen y fecha.
- **FR-015**: Solo DEBEN ofrecerse los estados permitidos por el flujo con el que se creó el pedido.
- **FR-016**: Cancelar o marcar como fallido DEBE exigir confirmación. La aplicación DEBE aclarar que un cambio de
  estado no se informa al canal de venta.
- **FR-017**: Un cambio de estado DEBE aplicarse una sola vez aunque se repita el envío, y NO DEBE pisar un cambio más
  nuevo sin avisar.
- **FR-018**: Las fechas DEBEN mostrarse en la hora del equipo y los importes en la moneda del pedido.

**Avisos al comerciante**

- **FR-019**: La aplicación DEBE mostrar una lista de avisos de pedidos nuevos, cancelaciones y fallos de recepción,
  con contador de no leídos. Cada persona DEBE tener su propio estado de lectura.
- **FR-020**: Con la aplicación abierta, un aviso nuevo DEBE verse en cualquier pantalla y sonar si la persona lo
  permitió.
- **FR-021**: Cada persona DEBE poder activar o desactivar el correo y el sonido solo para sí misma. El correo DEBE
  empezar desactivado.
- **FR-022**: La lista NO DEBE depender del servicio que envía correos y mensajes. Los avisos DEBEN conservarse 90 días.

**Usuarios del comercio**

- **FR-023**: El `admin` DEBE poder agregar usuarios con rol, cambiar su rol, revocarlos, volver a agregarlos y generar
  una contraseña temporal, con las mismas reglas que el Panel Admin: máximo 3 sin contar revocados, contraseña visible
  una sola vez y vencimiento a los 7 días.
- **FR-024**: Un comercio NO DEBE quedar sin `admin` por una acción de sus propios usuarios.

**Avisos a compradores**

- **FR-025**: El `admin` DEBE poder cargar, reemplazar, probar, pausar y eliminar las credenciales de correo, SMS y
  Telegram. Los valores secretos NO DEBEN volver a mostrarse.
- **FR-026**: El `admin` DEBE poder consultar los envíos con filtro por resultado y pedido, con destinos enmascarados y
  motivos en español.
- **FR-027**: Los usuarios `write` y `admin` DEBEN poder copiar, compartir y anular el enlace de seguimiento de un
  pedido.

**Estados propios**

- **FR-028**: El `admin` DEBE poder agregar un estado con nombre y posición, elegir si reemplaza a uno base y quitarlo,
  viendo el flujo resultante antes de guardar.
- **FR-029**: Los cambios DEBEN aplicarse solo a pedidos nuevos y guardarse como una versión nueva con autor y fecha.
  Los pedidos existentes NO DEBEN modificarse.
- **FR-030**: La persona NO DEBE tener que escribir claves técnicas; el sistema las genera
  en inglés o neutras, como exige la Constitución, y solo muestra el nombre en español.

**Compradores**

- **FR-031**: Los usuarios DEBEN poder listar y buscar compradores por nombre, correo o teléfono y ver sus pedidos en el
  comercio.

**Uso de la aplicación**

- **FR-032**: La misma aplicación DEBE funcionar en navegadores de escritorio y de celular y como aplicación de
  Android, con las mismas funciones. El código DEBE quedar preparado para iOS.
- **FR-033**: Sin conexión, DEBE conservar en pantalla lo último visto, indicar desde cuándo no se actualiza e impedir
  cambios. Al volver, DEBE actualizarse sola.
- **FR-034**: El equipo NO DEBE guardar pedidos, compradores ni contraseñas. La sesión DEBE guardarse en el
  almacenamiento protegido de cada plataforma.
- **FR-035**: Los errores DEBEN explicarse en español, decir qué hacer e incluir una referencia para soporte, sin
  detalles internos.
- **FR-036**: Los textos DEBEN estar en español, en archivos de traducción, y respetar el manual de marca. Los estados
  DEBEN distinguirse con texto y no solo con color. La versión web DEBE poder usarse con teclado y la de Android con
  lector de pantalla.

**Registro**

- **FR-037**: Los ingresos, los bloqueos y los cambios de usuarios, estados y credenciales DEBEN registrarse con autor,
  fecha y resultado, sin secretos. Los cambios de estado de un pedido ya quedan en su historial.

### Entidades clave

- **Usuario del comercio**: persona con correo, rol y estado, que pertenece a un único comercio.
- **Sesión**: acceso vigente de una persona en un equipo; tiene inicio, último uso y vencimiento.
- **Pedido**: compra recibida de un canal, con comprador, productos, total, estado actual y estado informado.
- **Historial del pedido**: secuencia inalterable de cambios, con autor y origen.
- **Comprador**: persona que hizo uno o más pedidos en ese comercio.
- **Aviso**: hecho que el comerciante debe conocer; tiene tipo, pedido o canal, fecha y lectura por persona.
- **Preferencias de la persona**: correo y sonido.
- **Flujo de estados del comercio**: versión vigente de estados y pasos permitidos.
- **Canal de aviso a compradores**: correo, SMS o Telegram, con su condición y sin sus secretos.

## Criterios de éxito *(obligatorio)*

### Resultados medibles

- **SC-001**: Un usuario con su contraseña temporal entra, la cambia y ve sus pedidos en menos de 2 minutos, sin ayuda.
- **SC-002**: Un pedido nuevo o un cambio aparece en la lista abierta en menos de 5 segundos en el 95 % de los casos.
- **SC-003**: Con 10.000 pedidos, la lista, un filtro o una búsqueda aparecen en menos de 2 segundos en el 95 % de los
  casos.
- **SC-004**: Avanzar el estado de un pedido desde la lista requiere como máximo 3 toques y se confirma en menos de 2
  segundos en el 95 % de los casos.
- **SC-005**: El 100 % de los intentos de leer o modificar datos de otro comercio, sin sesión o con un rol insuficiente
  se rechaza, también por fuera de las pantallas.
- **SC-006**: El 100 % de las tareas de esta especificación se completa en un navegador de escritorio, uno de celular y
  un equipo Android.
- **SC-007**: Ninguna contraseña ni credencial aparece después de su única entrega, ni en los registros, ni guardada en
  el equipo.
- **SC-008**: El 100 % de los avisos aparece en la lista aunque el servicio de correos y mensajes esté detenido.
- **SC-009**: Ningún comercio supera los 3 usuarios ni queda sin `admin` por acciones simultáneas de sus usuarios.
- **SC-010**: Al cerrar la aplicación o la sesión, no queda ningún pedido ni dato de compradores guardado en el equipo.

## Fuera de alcance

- Publicar en Google Play y en App Store. Android se entrega como archivo instalable.
- Validar en iOS.
- Avisos del sistema con la aplicación cerrada (push), que siguen en Fase 2.
- Informar cambios de estado a los canales de venta (SPEC-007 definirá qué permite cada uno).
- Crear o editar pedidos, cobrar, y controlar stock o precios.
- Reportes, gráficos y exportaciones (SPEC-009).
- Definir libremente los pasos permitidos entre estados: se derivan de la posición de cada uno.
- Administrar canales de venta, plan o licencia: lo hace el operador.
- Recuperar la contraseña por correo, enlaces de acceso, segundo factor y proveedores externos.
- Trabajar sin conexión.
- Bandeja en tiempo real del comprador, que sigue esperando a Novu (SPEC-004).

## Supuestos

- El comercio se identifica al entrar porque la misma aplicación sirve a todos y la plataforma no guarda una copia de los
  usuarios de cada uno. El identificador es el que ya se ve en el Panel Admin.
- Quien pierde su contraseña la pide al `admin`; si el `admin` la pierde, al operador.
- La sesión dura más que la de los operadores porque la aplicación suele quedar abierta en el mostrador o la cocina. Los
  plazos son valores iniciales.
- El segundo factor no es obligatorio para comerciantes en el MVP: solo acceden a su propio comercio.
- "En tiempo real" significa menos de 5 segundos. El plan elige el mecanismo.
- La lista propia de avisos reemplaza el uso de Novu para mostrar avisos **dentro de la aplicación del comerciante**.
  Novu sigue enviando los correos al comerciante y todos los avisos al comprador. El plan debe comprobar si esto exige
  enmendar la sección 3.6 de la Constitución y ajustar SPEC-004.
- El contacto que se muestra al suspender es uno solo para toda la plataforma y lo configura el operador.
- Los datos del comprador son los que informa cada canal, y pueden faltar.
- La Constitución pide que los estados propios se apliquen "desde migración". Se usa el mecanismo versionado que ya
  existe en SPEC-003; la aplicación no crea otro.
- Un comercio típico recibe hasta 500 pedidos por día.

## Dependencias

- **SPEC-002**: pedidos, datos del comprador y fallos de recepción.
- **SPEC-003**: flujo de estados, transiciones, historial y versiones.
- **SPEC-004**: credenciales, envíos, enlace de seguimiento, preferencias y eventos que originan los avisos.
- **SPEC-005**: usuarios del comercio, contraseñas temporales y límites.
- **SPEC-008**: suspensión y reactivación.
- **Manual de marca**: [brand/brand.md](../../brand/brand.md).
