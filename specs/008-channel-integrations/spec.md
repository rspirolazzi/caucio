# Especificación de Funcionalidad: Integraciones por canal

**Rama de funcionalidad**: `feat/spec-007-channel-integrations`

**Creado**: 2026-12-29

**Estado**: Borrador

**Entrada**: SPEC-007 "Integraciones por canal (Sources)" de [SPECS.md](../../SPECS.md), interpretada junto con la
[Constitución](../../.specify/memory/constitution.md), el [Documento Técnico](../../docs/TECHNICAL_DOCUMENT.md) y la
documentación pública de [Rappi](https://dev-portal.dev.rappi.com/managing-user-orders/) y
[PedidosYa](https://developer.pedidosya.com/api-specifications), consultada el 2026-12-29.

**Alcance de esta especificación**: conecta la plataforma con Rappi y PedidosYa en los dos sentidos. Recibe sus pedidos en
su formato real y les informa lo que el comercio decide: aceptar, rechazar o avisar que está listo. Hasta ahora los pedidos
llegan en un formato de prueba y el canal no recibe ninguna respuesta. Mercado Libre, Glovo y Uber Eats siguen con el
formato de prueba. Cabify queda fuera.

El número de carpeta (008) es correlativo y no coincide con el número de SPECS.md (SPEC-007).

## Clarifications

### Session 2026-12-29

- Q: ¿Qué canales se conectan primero? → A: Rappi y PedidosYa. Los demás conservan el formato de prueba. Cabify sale del
  alcance: transporta envíos y no origina pedidos.
- Q: ¿Quién acepta los pedidos nuevos? → A: Una persona del comercio, desde el Panel Usuario. La plataforma se lo informa al
  canal. No hay aceptación automática.
- Q: ¿Hay acceso como socio a algún canal? → A: Todavía no. Se construye y prueba contra un simulador basado en la
  documentación oficial. La validación con el canal real es un paso aparte, cuando exista el acceso.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia de usuario 1 — Recibir los pedidos reales de mi canal (Prioridad: P1)

Como usuario de un comercio, quiero que los pedidos de Rappi y PedidosYa aparezcan en mi lista con todo lo necesario para
prepararlos, para no mirar la tableta de cada canal.

**Por qué esta prioridad**: sin entender el formato real de los canales, la plataforma no puede usarse con pedidos de verdad.

**Prueba independiente**: enviar desde el simulador un pedido de cada canal, con opciones y comentarios, y ver que la lista
y el detalle muestran lo mismo que se envió.

**Escenarios de aceptación**:

1. **Dado** un comercio con Rappi o PedidosYa conectado, **cuando** el canal envía un pedido nuevo, **entonces** aparece como
   Creado con productos, cantidades, opciones elegidas, comentarios, total y moneda.
2. **Dado** ese pedido, **cuando** se abre, **entonces** muestra además el código de retiro, si lo reparte el canal o el
   comercio, si es para una hora programada y cuánto hay que cobrar al entregar, cuando el canal lo informa.
3. **Dado** un pedido con los datos del comprador ocultos por el canal, **cuando** se muestra, **entonces** figura sin datos
   de comprador, y no se agrupa con otros pedidos ni se le envían avisos.
4. **Dado** el mismo aviso enviado más de una vez, **cuando** llega, **entonces** no se duplica el pedido ni el cambio.
5. **Dado** un aviso con una firma incorrecta o de otro local, **cuando** llega, **entonces** se rechaza y no crea nada.
6. **Dado** un aviso que no se puede interpretar, **cuando** llega, **entonces** el operador lo ve en la entrada de pedidos
   con el motivo, y puede volver a procesarlo cuando se corrige.

---

### Historia de usuario 2 — Aceptar o rechazar un pedido (Prioridad: P1)

Como usuario de un comercio, quiero aceptar o rechazar un pedido desde el Panel Usuario, para que el canal lo sepa sin que yo
toque su tableta.

**Por qué esta prioridad**: en Rappi, un pedido que nadie responde vence y la venta se pierde.

**Prueba independiente**: aceptar un pedido y rechazar otro en cada canal, y comprobar en el simulador que recibió cada
respuesta una sola vez.

**Escenarios de aceptación**:

1. **Dado** un pedido nuevo, **cuando** una persona con permiso lo acepta, **entonces** el canal recibe la aceptación y el
   pedido pasa a En preparación.
2. **Dado** un pedido nuevo, **cuando** lo rechaza eligiendo un motivo, **entonces** el canal recibe el rechazo con ese
   motivo y el pedido pasa a Cancelado.
3. **Dado** un canal que permite indicar el tiempo de preparación, **cuando** se acepta, **entonces** la persona puede
   cambiar el tiempo sugerido.
4. **Dada** una aceptación o un rechazo, **cuando** el canal todavía no lo confirmó, **entonces** el pedido se muestra como
   "enviando" y no pasa a En preparación ni a Cancelado.
5. **Dado** un pedido que ya venció o que el comprador canceló, **cuando** se intenta aceptar, **entonces** la persona ve que
   ya no está disponible y el pedido queda Cancelado o Fallido, según lo que informe el canal.
6. **Dadas** dos personas que responden el mismo pedido a la vez, **cuando** ambas confirman, **entonces** el canal recibe una
   sola respuesta y la segunda persona ve lo que decidió la primera.
7. **Dado** un pedido sin responder, **cuando** se acerca su vencimiento, **entonces** la aplicación lo destaca, con sonido si
   está activado, y muestra cuánto falta.
8. **Dado** un usuario de solo lectura, **cuando** abre un pedido nuevo, **entonces** no puede aceptarlo ni rechazarlo.

---

### Historia de usuario 3 — Que el canal y mi panel digan lo mismo (Prioridad: P1)

Como usuario de un comercio, quiero que marcar un pedido como listo le avise al canal, y que lo que pasa en el canal se vea en
mi panel, para no cargar nada dos veces.

**Por qué esta prioridad**: completa el ciclo del pedido. Sin esto, el repartidor llega tarde o el panel queda desactualizado.

**Prueba independiente**: llevar un pedido de cada canal hasta el final, alternando acciones en el panel y en el simulador, y
comparar los estados en cada paso.

**Escenarios de aceptación**:

1. **Dado** un pedido en preparación, **cuando** se marca Listo, **entonces** el canal lo recibe, si admite ese aviso.
2. **Dado** un pedido de PedidosYa que reparte el comercio, **cuando** se marca En tránsito, **entonces** el canal recibe que
   fue despachado.
3. **Dado** un pedido de Rappi, **cuando** el repartidor lo retira y después lo entrega, **entonces** pasa solo a En tránsito y
   a Entregado.
4. **Dado** un pedido abierto, **cuando** el canal informa una cancelación, **entonces** pasa a Cancelado, muestra quién lo
   canceló y el motivo, y genera un aviso.
5. **Dado** un pedido que el comercio quiere cancelar, **cuando** el canal ya no lo permite, **entonces** la acción no se ofrece
   o se rechaza explicando por qué, y el pedido no cambia.
6. **Dado** un comercio con estados propios, **cuando** un pedido avanza a uno de ellos, **entonces** el canal recibe solo el
   aviso equivalente que conoce, una única vez.
7. **Dado** un aviso al canal que falla, **cuando** el canal vuelve a responder, **entonces** se envía sin que nadie intervenga;
   si se agotan los intentos, el pedido lo muestra y genera un aviso.

---

### Historia de usuario 4 — Conectar el canal de un comercio (Prioridad: P2)

Como operador de la plataforma, quiero cargar los datos de acceso de un comercio en Rappi o PedidosYa y comprobar que
funcionan, para habilitarlo sin tocar los servicios.

**Por qué esta prioridad**: cada comercio nuevo pasa por acá, pero para probar las historias anteriores alcanza con un
comercio preparado de antemano.

**Prueba independiente**: conectar un comercio con el simulador, primero con datos incorrectos y después con los correctos.

**Escenarios de aceptación**:

1. **Dado** un comercio con el canal habilitado, **cuando** el operador abre su conexión, **entonces** ve qué datos pide ese
   canal, dónde se obtienen y qué dirección hay que cargar del lado del canal.
2. **Dados** los datos completos, **cuando** los guarda, **entonces** se comprueban contra el canal y ve si la conexión quedó
   lista o qué falló. Las claves no se vuelven a mostrar.
3. **Dado** un canal conectado, **cuando** el operador elige entre ambiente de prueba y producción, **entonces** los datos de
   uno no sirven en el otro, y siempre se ve cuál está activo.
4. **Dado** un canal conectado, **cuando** el canal rechaza las claves más tarde, **entonces** el operador y el comercio lo ven,
   y los pedidos siguen entrando si el canal los envía.
5. **Dado** un comercio suspendido o un canal desactivado, **cuando** el canal consulta si el local está disponible,
   **entonces** la respuesta es que no, para que no reciba pedidos que nadie va a ver.

---

### Historia de usuario 5 — No perder pedidos por un corte (Prioridad: P2)

Como usuario de un comercio, quiero que los pedidos que llegaron durante un corte aparezcan cuando vuelve el servicio, para no
enterarme por un reclamo.

**Por qué esta prioridad**: protege ventas, pero es una red de seguridad sobre un ciclo que ya funciona.

**Prueba independiente**: detener la recepción, generar pedidos en el simulador, volver a encenderla y verificar que aparecen.

**Escenarios de aceptación**:

1. **Dado** un corte en la recepción, **cuando** se recupera, **entonces** los pedidos que el canal todavía informa como
   abiertos aparecen sin duplicarse.
2. **Dado** un pedido recuperado que ya venció, **cuando** aparece, **entonces** figura cerrado y no se puede aceptar.
3. **Dado** un pedido abierto cuyo estado difiere del que informa el canal, **cuando** se compara, **entonces** avanza según las
   mismas reglas que un aviso normal.

---

### Historia de usuario 6 — Probar sin depender del canal (Prioridad: P2)

Como operador de la plataforma, quiero un simulador que se comporte como Rappi y PedidosYa, para probar una conexión de punta a
punta antes de tener acceso real.

**Por qué esta prioridad**: hoy no hay acceso a ningún canal. Es la única forma de validar esta funcionalidad y de mostrarla.

**Prueba independiente**: hacer todo el recorrido de un pedido en la demo local usando solo el simulador.

**Escenarios de aceptación**:

1. **Dado** el simulador, **cuando** se crea un pedido, **entonces** la plataforma lo recibe con el mismo formato y firma que
   documenta el canal.
2. **Dado** ese pedido, **cuando** el comercio responde, **entonces** el simulador muestra lo recibido y aplica las reglas del
   canal, incluidos el vencimiento y las acciones que no permite.
3. **Dado** el simulador, **cuando** se le pide fallar, demorarse, repetir un aviso o rechazar las claves, **entonces** lo hace.
4. **Dada** una instalación de producción, **cuando** se la revisa, **entonces** el simulador no está disponible.

### Casos límite

- El aviso de cancelación llega antes que el del pedido: no se pierde, y el pedido queda Cancelado cuando aparece.
- El canal confirma una acción pero la respuesta se pierde: el reintento no la aplica dos veces y el pedido refleja lo que quedó
  en el canal.
- PedidosYa no informa la entrega: el pedido queda En tránsito hasta que una persona lo marca Entregado.
- PedidosYa no admite una aceptación si reparte con sus propios repartidores: aceptar solo cambia el estado en la plataforma, y
  la persona no ve un error.
- Rappi puede pasar un pedido a listo por su cuenta: el aviso del comercio no debe fallar ni repetirse.
- Un pedido modificado por el canal después de aceptado: se actualizan productos y total, y se avisa al comercio.
- Un pedido programado para otra hora: se distingue de los inmediatos, y su aceptación vence según las reglas del canal.
- Un motivo de cancelación o evento desconocido: se conserva tal como llegó y genera la alerta que ya existe.
- Más pedidos que los que el canal permite consultar o responder por minuto: se espera y reintenta, con las respuestas a
  pedidos nuevos primero.
- Un comercio con pedidos abiertos en el formato de prueba pasa al formato real: esos pedidos se conservan.

## Requisitos *(obligatorio)*

### Requisitos funcionales

**Recepción**

- **FR-001**: El sistema DEBE interpretar los avisos de pedido, cambio de estado y cancelación de Rappi y PedidosYa en el
  formato que documenta cada canal.
- **FR-002**: El sistema DEBE verificar la autenticidad de cada aviso con el método documentado por el canal, y rechazar los que
  no la cumplan o tengan un local distinto del conectado.
- **FR-003**: Cuando un canal no identifica sus avisos, el sistema DEBE detectar los repetidos por pedido y suceso.
- **FR-004**: El pedido DEBE conservar opciones de cada producto, comentarios, código de retiro, quién reparte, hora programada,
  importe a cobrar, descuentos y cargos, cuando el canal los informa.
- **FR-005**: Los datos de comprador que el canal oculta DEBEN tratarse como ausentes, no como datos.
- **FR-006**: El sistema DEBE conservar el estado o suceso original del canal junto con el estado de la plataforma.

**Correspondencia de estados**

- **FR-007**: Los sucesos de Rappi DEBEN corresponder así: pedido nuevo → Creado; aceptado por el local → En preparación; listo
  para retirar → Listo; entregado al repartidor → En tránsito; recibido por el comprador → Entregado; rechazado o cualquier
  cancelación → Cancelado; vencido sin respuesta → Fallido. Los cambios de repartidor no cambian el estado.
- **FR-008**: Los estados de PedidosYa DEBEN corresponder así: recibido → Creado; listo para retirar → Listo; despachado → En
  tránsito; cancelado → Cancelado.
- **FR-009**: Un aviso del canal NO DEBE hacer retroceder ni reabrir un pedido, igual que hoy.

**Respuestas al canal**

- **FR-010**: Las personas con permiso de escritura DEBEN poder aceptar un pedido Creado, o rechazarlo con un motivo de los que
  admite el canal.
- **FR-011**: El sistema DEBE informar al canal la aceptación, el rechazo, que el pedido está listo, que fue despachado y la
  cancelación, en los casos en que ese canal y ese tipo de reparto lo admiten.
- **FR-012**: La aceptación y el rechazo DEBEN considerarse hechos solo cuando el canal los confirma, o de inmediato si el canal
  no tiene esa acción. Los demás avisos no bloquean el cambio de estado.
- **FR-013**: Cada acción DEBE aplicarse una sola vez en el canal, aunque se repita el pedido de la persona o haya reintentos.
- **FR-014**: Una respuesta que falla por un problema temporal DEBE reintentarse sola. La aceptación deja de reintentarse cuando
  vence el pedido.
- **FR-015**: Cada pedido DEBE mostrar si su último aviso al canal está pendiente, confirmado o fallido, y permitir reintentar
  uno fallido.
- **FR-016**: Un cambio de estado que provino del canal NO DEBE volver a enviarse a ese canal.
- **FR-017**: El sistema DEBE mostrar el tiempo que queda para responder un pedido nuevo y advertir cuando quede un tercio o
  menos.
- **FR-018**: Cancelar un pedido desde el panel DEBE ofrecerse solo mientras el canal lo permite.
- **FR-019**: El sistema NO DEBE aceptar ni rechazar pedidos por su cuenta.

**Conexión**

- **FR-020**: El operador DEBE poder cargar, comprobar, reemplazar y quitar los datos de acceso de cada comercio y canal, en
  ambiente de prueba o de producción.
- **FR-021**: Las claves DEBEN guardarse como los demás secretos de la plataforma, no volver a mostrarse y no compartirse entre
  comercios.
- **FR-022**: El sistema DEBE responder las consultas de disponibilidad del canal, e informar que el local no está disponible si
  el comercio está suspendido, el canal desactivado o la recepción de pedidos no funciona.
- **FR-023**: Si el canal rechaza las claves, el sistema DEBE avisar al operador y al comercio.
- **FR-024**: Los canales sin conexión real DEBEN seguir funcionando con el formato de prueba, y ese formato NO DEBE aceptarse en
  un canal conectado.

**Recuperación y prueba**

- **FR-025**: El sistema DEBE comparar periódicamente, y después de un corte, los pedidos abiertos con los que informa el canal,
  e incorporar los que falten.
- **FR-026**: El sistema DEBE respetar los límites de uso documentados por cada canal.
- **FR-027**: DEBE existir un simulador de Rappi y PedidosYa, disponible solo fuera de producción.
- **FR-028**: Cada canal DEBE tener ejemplos de avisos y su tabla de correspondencia versionados junto con el proyecto, sin datos
  reales de personas.
- **FR-029**: Ningún registro DEBE contener claves ni datos de compradores.
- **FR-030**: Las aceptaciones, rechazos y avisos al canal DEBEN quedar en el historial del pedido, con su autor y resultado.

### Entidades principales

- **Conexión de canal**: datos de acceso de un comercio en un canal, local que representa, ambiente, estado y última
  comprobación. Una por comercio y canal.
- **Aviso del canal**: lo que el canal informó, con su suceso original, el pedido y si ya se procesó.
- **Respuesta al canal**: acción enviada por un pedido, quién la decidió, motivo o tiempo indicado, estado y cantidad de
  intentos.
- **Pedido**: suma los datos de preparación y entrega, y el vencimiento para responder.
- **Motivo de rechazo**: opciones que admite cada canal, con su texto en español.

## Criterios de éxito *(obligatorio)*

### Resultados medibles

- **SC-001**: El 95 % de los pedidos enviados por el canal aparece en la lista en menos de 10 segundos.
- **SC-002**: Una persona acepta un pedido desde la lista en 3 toques o menos, y ve la confirmación en menos de 5 segundos en el
  95 % de los casos en que el canal responde.
- **SC-003**: Un pedido de cada canal completa todo su ciclo sin usar la aplicación del canal, salvo la entrega de PedidosYa,
  que se marca a mano.
- **SC-004**: Con 1.000 pedidos, avisos repetidos, desordenados y fallas temporales, no hay pedidos perdidos ni duplicados, y
  ninguna acción se aplica dos veces.
- **SC-005**: Después de un corte de 10 minutos, todos los pedidos que el canal aún informa aparecen en menos de 5 minutos.
- **SC-006**: Un operador con los datos a mano conecta un canal en menos de 10 minutos, sin tocar los servicios.
- **SC-007**: Todos los ejemplos publicados por cada canal se interpretan sin errores.
- **SC-008**: Ninguna clave ni dato de comprador aparece en los registros, y ningún comercio recibe pedidos de otro.

## Supuestos

- Cada comercio tiene un solo local por canal. Varias sucursales quedan para más adelante.
- Cada comercio obtiene sus claves de Rappi y PedidosYa, o autoriza a la plataforma a gestionarlas. La plataforma no tramita el
  alta como socio.
- Rappi configura el aviso de "listo" en automático de forma predeterminada. La plataforma funciona con ambos modos.
- El tiempo para responder es el que documenta cada canal: 4 minutos en Rappi. PedidosYa no publica ninguno, así que no se
  muestra una cuenta regresiva hasta confirmarlo con el acceso real.
- Se usa la API de tiendas de PedidosYa, que es la que tiene documentación pública y ambiente de pruebas propio. PedidosYa tiene
  otra para restaurantes, que se acuerda caso por caso: cuál corresponde se confirma al pedir el acceso, y puede cambiar el
  formato.
- Con los datos ocultos por PedidosYa, sus compradores no reciben avisos de la plataforma ni figuran en Compradores.
- Quedan fuera: menú, precios, stock, abrir o cerrar el local, cambiar productos de un pedido, aceptación automática y los demás
  canales.
- La validación con cada canal real depende de su aprobación. Hasta entonces, la conexión se considera construida, no
  certificada.
- Depende de la ingesta (SPEC-002), los estados (SPEC-003), la suspensión (SPEC-008) y los dos paneles (SPEC-005 y SPEC-006), ya
  implementados.
