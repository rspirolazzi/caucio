# Especificación de Funcionalidad: Notificaciones de pedidos

**Rama de funcionalidad**: `004-order-notifications`

**Creado**: 2026-12-23

**Estado**: Borrador

**Entrada**: SPEC-004 "Sistema de notificaciones (Novu)" de [SPECS.md](../../SPECS.md), interpretada
junto con la [Constitución](../../.specify/memory/constitution.md) y el
[Documento Técnico](../../docs/TECHNICAL_DOCUMENT.md).

**Alcance de esta especificación**: define qué eventos de un pedido se notifican, a quién, por qué
canal, con qué credenciales y preferencias, y qué ocurre cuando un envío falla. Cubre al consumidor
final (quien compró) y al comerciante (usuarios del tenant). No define la interfaz del Panel Usuario
(SPEC-006) ni el proceso de suspensión del tenant (SPEC-008).

## Clarifications

### Session 2026-12-23

- Q: ¿Cómo accede el consumidor final a su bandeja y a sus preferencias? → A: Con un enlace personal incluido en los avisos, sin registro ni cuenta; el comerciante puede compartirlo si el pedido no tiene datos de contacto.
- Q: ¿Qué pasa con las notificaciones si el tenant está suspendido por impago? → A: Se pausan todas; lo ocurrido durante la suspensión no se envía al reactivar.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia de usuario 1 — Aviso al consumidor final cuando cambia su pedido (Prioridad: P1)

Como consumidor final, quiero recibir un aviso como "Tu pedido está en camino" cuando cambia el
estado de mi pedido, para saber qué pasa con mi compra sin tener que preguntar.

**Por qué esta prioridad**: es el valor central de la funcionalidad. Con un solo canal configurado
ya entrega un resultado útil.

**Prueba independiente**: con un tenant que tiene un canal configurado y un pedido con datos de
contacto, cambiar el estado del pedido y verificar que el consumidor recibe un único aviso con el
estado nuevo y la identidad del comerciante.

**Escenarios de aceptación**:

1. **Dado** un pedido con un consumidor contactable, **cuando** se acepta una transición de estado,
   **entonces** el consumidor recibe un aviso con la referencia del pedido y el label en español del
   estado nuevo.
2. **Dado** un consumidor sin preferencias y conectado a la bandeja en tiempo real, **cuando** cambia
   el estado, **entonces** el aviso llega por la bandeja.
3. **Dado** un consumidor sin preferencias y no conectado, **cuando** cambia el estado, **entonces**
   el aviso se envía por email.
4. **Dado** un pedido en un estado custom del tenant, **cuando** se notifica, **entonces** el aviso
   usa el label definido por ese tenant.
5. **Dado** una transición rechazada o un evento de ingesta repetido, **cuando** se procesa,
   **entonces** no se envía ningún aviso nuevo.
6. **Dado** un pedido sin datos de contacto, **cuando** cambia su estado, **entonces** el cambio se
   completa con normalidad y queda registrado que no había un canal disponible.

---

### Historia de usuario 2 — Credenciales de envío propias del comerciante (Prioridad: P1)

Como comerciante con rol `admin`, quiero cargar mis credenciales de SMS, email, Telegram y bandeja en
tiempo real, para que los avisos a mis compradores salgan con mi identidad.

**Por qué esta prioridad**: los avisos al consumidor usan las credenciales del comerciante; sin ellas
la historia 1 no puede enviar por canales externos.

**Prueba independiente**: cargar credenciales de un canal en dos tenants, enviar un aviso de prueba
desde cada uno y verificar que cada envío usa la identidad propia y que ningún valor guardado puede
volver a leerse.

**Escenarios de aceptación**:

1. **Dado** un usuario `admin`, **cuando** guarda las credenciales de un canal, **entonces** el canal
   queda configurado para su tenant y el valor secreto no vuelve a mostrarse.
2. **Dado** un usuario `write` o `read`, **cuando** intenta crear, cambiar o borrar credenciales,
   **entonces** la operación se rechaza por falta de permiso.
3. **Dado** un canal sin credenciales, **cuando** un consumidor consulta sus opciones, **entonces**
   ese canal no se le ofrece.
4. **Dado** un canal recién configurado, **cuando** el `admin` solicita un envío de prueba,
   **entonces** obtiene un resultado de éxito o un motivo de fallo comprensible, sin secretos.
5. **Dado** un canal con credenciales reemplazadas, **cuando** se produce el siguiente aviso,
   **entonces** se usan las credenciales nuevas sin intervención del operador.

---

### Historia de usuario 3 — Avisos operativos al comerciante (Prioridad: P2)

Como comerciante, quiero enterarme de un pedido nuevo, un pedido cancelado o un fallo de ingesta,
para actuar a tiempo.

**Por qué esta prioridad**: mejora la operación diaria del comerciante, pero no depende de los avisos
al consumidor ni los bloquea.

**Prueba independiente**: crear y cancelar un pedido y provocar un fallo de ingesta; verificar que
los usuarios `admin` y `write` del tenant reciben los tres avisos y el usuario `read` ninguno.

**Escenarios de aceptación**:

1. **Dado** un tenant con usuarios `admin`, `write` y `read`, **cuando** ingresa un pedido nuevo o se
   cancela uno, **entonces** los usuarios `admin` y `write` reciben un aviso en la aplicación y el
   usuario `read` no.
2. **Dado** un fallo de ingesta definitivo, **cuando** se registra, **entonces** los usuarios `admin`
   y `write` reciben un aviso con el canal de origen y el motivo, sin secretos ni datos del
   comprador.
3. **Dado** un usuario que activó el email, **cuando** ocurre un evento operativo, **entonces**
   recibe el aviso en la aplicación y por email; los demás usuarios no cambian.
4. **Dado** un tenant sin credenciales propias, **cuando** ocurre un evento operativo, **entonces** el
   comerciante recibe igualmente el aviso, porque se envía con el proveedor de la plataforma.

---

### Historia de usuario 4 — Preferencias del consumidor final (Prioridad: P2)

Como consumidor final, quiero elegir qué eventos me notifican y por qué canal, para recibir solo lo
que me interesa.

**Por qué esta prioridad**: el comportamiento por defecto ya entrega valor; las preferencias lo
ajustan y permiten dejar de recibir avisos.

**Prueba independiente**: elegir un canal para un evento y desactivar otro evento; provocar ambos y
verificar que solo llega el primero, por el canal elegido.

**Escenarios de aceptación**:

1. **Dado** un consumidor identificado, **cuando** elige canales para los avisos de pedido creado,
   cambio de estado o cancelación, **entonces** los avisos siguientes respetan esa elección.
2. **Dado** un consumidor que desactivó un evento, **cuando** ese evento ocurre, **entonces** no
   recibe ningún aviso.
3. **Dado** una persona que compra a dos comerciantes, **cuando** cambia sus preferencias con uno,
   **entonces** las preferencias con el otro no cambian.
4. **Dado** un canal elegido que el comerciante deja de tener configurado, **cuando** ocurre el
   evento, **entonces** se aplica el comportamiento por defecto con los canales disponibles.
5. **Dado** un consumidor, **cuando** quiere gestionar sus preferencias, **entonces** abre el
   enlace personal incluido en sus avisos y las cambia sin registrarse.
6. **Dado** un enlace alterado, vencido o revocado, **cuando** alguien lo abre, **entonces** no ve
   datos del pedido ni del consumidor.
7. **Dado** un pedido sin datos de contacto, **cuando** un usuario `admin` o `write` pide su enlace,
   **entonces** lo obtiene para compartirlo con el comprador.

---

### Historia de usuario 5 — Fallos de envío aislados y trazables (Prioridad: P2)

Como comerciante, quiero que un proveedor caído no afecte a mis pedidos ni a los demás canales, y
poder ver qué avisos no llegaron.

**Por qué esta prioridad**: protege la operación de fallos externos y permite dar soporte.

**Prueba independiente**: dejar un canal sin respuesta, provocar un aviso por dos canales y verificar
que el otro llega, que el fallido se reintenta y que su resultado queda registrado.

**Escenarios de aceptación**:

1. **Dado** un aviso por dos canales, **cuando** uno falla, **entonces** el otro se entrega igual.
2. **Dado** un fallo temporal, **cuando** se detecta, **entonces** el envío se reintenta con esperas
   crecientes hasta un máximo y, si se agota, queda registrado como fallido con su motivo.
3. **Dado** un fallo permanente, como un destinatario inválido o credenciales rechazadas, **cuando**
   se detecta, **entonces** no se reintenta y queda registrado.
4. **Dado** que el sistema de notificaciones no está disponible, **cuando** cambia el estado de un
   pedido, **entonces** el cambio se guarda y el aviso se envía al recuperarse el servicio, mientras
   siga vigente.

---

### Casos límite

- El canal de venta no informa email ni teléfono, o informa un dato enmascarado o inválido.
- El consumidor no está conectado y el tenant no tiene email configurado.
- Un pedido cambia de estado varias veces en segundos: cada aviso corresponde a una transición y no
  debe presentar como actual un estado anterior.
- Un pedido se cancela: cuenta como cancelación y no genera además un aviso de cambio de estado.
- Un pedido se crea: la asignación del estado inicial no genera además un aviso de cambio de estado.
- La misma transición se procesa dos veces por un reintento.
- El consumidor se conecta o desconecta mientras se decide el canal.
- El consumidor bloquea el bot de Telegram o nunca lo vinculó.
- Las credenciales vencen o son revocadas por el proveedor después de guardadas.
- Un usuario del comerciante pierde su rol o es revocado entre el evento y el envío.
- Muchos fallos de ingesta iguales ocurren en poco tiempo.
- El consumidor reenvía su enlace a otra persona, o lo abre después de su vencimiento.
- El tenant se suspende con avisos pendientes o en reintento.

## Requisitos *(obligatorio)*

### Requisitos funcionales

**Eventos**

- **FR-001**: Toda transición de estado aceptada DEBE originar un evento de notificación con tenant,
  pedido, consumidor (si se conoce), estado anterior, estado nuevo y momento.
- **FR-002**: El sistema DEBE distinguir los eventos `order.created`, `order.status_changed` y
  `order.cancelled`. Cada hecho DEBE originar un solo tipo de evento.
- **FR-003**: Un mismo evento DEBE producir como máximo un aviso por destinatario y canal, aunque se
  procese más de una vez.
- **FR-004**: La demora o el fallo de una notificación NO DEBE impedir, demorar ni revertir el cambio
  del pedido. Los eventos pendientes DEBEN conservarse durante una indisponibilidad.

**Avisos al consumidor final**

- **FR-005**: El sistema DEBE poder avisar al consumidor por bandeja en tiempo real, SMS, email y
  Telegram, usando solo canales configurados por el tenant y para los que exista un destino válido.
- **FR-006**: Sin preferencias guardadas, `order.status_changed` y `order.cancelled` DEBEN avisarse
  por la bandeja si el consumidor está conectado y, si no, por email. `order.created` DEBE estar
  desactivado por defecto.
- **FR-007**: El sistema NO DEBE usar SMS ni Telegram si el consumidor no los eligió.
- **FR-008**: Si no hay un canal disponible, el sistema DEBE registrar el aviso como no enviado con
  su motivo, sin tratarlo como un error del pedido.
- **FR-009**: Los avisos DEBEN identificar al comerciante y al pedido, y mostrar el label en español
  del estado según el catálogo con el que se creó el pedido.
- **FR-010**: Los textos de los avisos DEBEN ser comunes a todos los tenants y mantenerse en archivos
  de traducción.

**Preferencias**

- **FR-011**: El consumidor DEBE poder activar o desactivar cada evento y elegir sus canales entre los
  disponibles del tenant, incluida la opción de no recibir ningún aviso.
- **FR-012**: Las preferencias DEBEN guardarse por consumidor y tenant, y aplicarse a los eventos
  posteriores al cambio.
- **FR-013**: El consumidor DEBE acceder a su bandeja y a sus preferencias mediante un
  enlace personal incluido en cada aviso, sin registro ni contraseña. El enlace solo DEBE permitir
  ver y modificar lo propio dentro de ese tenant.

**Credenciales**

- **FR-014**: Solo el rol `admin` del tenant DEBE poder crear, reemplazar, probar o eliminar
  credenciales de canales.
- **FR-015**: Las credenciales DEBEN almacenarse como secretos asociados al tenant. NO DEBEN volver a
  mostrarse ni aparecer en registros, errores o avisos; solo se informa si el canal está configurado
  y cuándo se modificó.
- **FR-016**: Un canal sin credenciales NO DEBE ofrecerse al consumidor ni usarse para enviar.
- **FR-017**: Las credenciales DEBEN poder rotarse sin interrumpir el servicio, y cada alta, cambio o
  baja DEBE quedar auditada con actor y momento.

**Avisos al comerciante**

- **FR-018**: `order.created`, `order.cancelled` y los fallos definitivos de ingesta DEBEN generar un
  aviso en la aplicación para cada usuario `admin` y `write` activo del tenant.
- **FR-019**: Cada usuario DEBE poder elegir recibir también esos avisos por email. Por defecto, el
  aviso en la aplicación está activo y el email desactivado.
- **FR-020**: Los avisos al comerciante DEBEN enviarse con el proveedor de la plataforma y nunca con
  las credenciales cargadas para el consumidor.
- **FR-021**: Los fallos de ingesta repetidos por la misma causa DEBEN agruparse para no generar un
  aviso por cada repetición.

**Entrega, aislamiento y ciclo de vida**

- **FR-022**: Cada canal DEBE procesarse de forma independiente: el fallo de uno no bloquea a otros.
- **FR-023**: Los fallos temporales DEBEN reintentarse con esperas crecientes y un máximo de
  intentos; los permanentes NO DEBEN reintentarse.
- **FR-024**: El sistema DEBE registrar por cada aviso el evento, tipo de destinatario, canal,
  resultado, intentos y motivo de fallo, sin secretos y con los datos de contacto enmascarados. Los
  usuarios `admin` del tenant DEBEN poder consultarlo.
- **FR-025**: Credenciales, preferencias, destinatarios y registros DEBEN estar aislados por tenant.
- **FR-026**: Un aviso pendiente DEBE descartarse, y registrarse como vencido, si pasaron más de 24
  horas o si el pedido ya avanzó a otro estado.
- **FR-027**: Mientras un tenant está suspendido, el sistema NO DEBE enviar avisos al
  consumidor ni al comerciante, incluidos los pendientes y en reintento. Esos avisos DEBEN
  registrarse como pausados por suspensión y NO DEBEN enviarse al reactivar. Las credenciales y
  preferencias DEBEN conservarse.

**Enlace personal del consumidor**

- **FR-028**: El enlace NO DEBE ser adivinable ni contener datos personales legibles, DEBE poder
  revocarse y DEBE vencer 30 días después del cierre del pedido. Un enlace inválido no revela datos.
- **FR-029**: Los usuarios `admin` y `write` DEBEN poder obtener el enlace de un pedido para
  compartirlo con el comprador.

### Entidades clave

- **Evento de notificación**: hecho notificable de un pedido o de la ingesta, con tenant, tipo,
  momento e identidad única.
- **Consumidor final**: comprador de un pedido dentro de un tenant, con datos de contacto opcionales.
- **Preferencia del consumidor**: elección de canales por evento, por consumidor y tenant.
- **Enlace personal**: acceso del consumidor a su pedido, bandeja y preferencias, con vencimiento y
  posibilidad de revocación.
- **Canal del tenant**: medio de envío configurado por el comerciante, con su condición y una
  referencia a sus credenciales.
- **Preferencia del usuario del comerciante**: elección individual de recibir avisos por email.
- **Aviso**: mensaje para un destinatario por un canal, originado por un evento.
- **Registro de entrega**: resultado, intentos y motivo de fallo de un aviso.

## Criterios de éxito *(obligatorio)*

### Resultados medibles

- **SC-001**: El 95 % de los avisos por bandeja llega al consumidor conectado en menos de 2 segundos
  desde el cambio de estado.
- **SC-002**: El 100 % de las transiciones aceptadas termina con un resultado registrado: entregado,
  fallido, vencido, desactivado por preferencia, pausado por suspensión o sin canal disponible.
- **SC-003**: El 0 % de los eventos reprocesados genera avisos duplicados.
- **SC-004**: Con un proveedor caído, el 100 % de los cambios de estado se completa y el 100 % de los
  avisos por los demás canales se envía.
- **SC-005**: El 0 % de las credenciales guardadas puede leerse desde consultas, registros o mensajes
  de error.
- **SC-006**: En pruebas con al menos dos tenants, el 0 % de los avisos usa credenciales,
  preferencias o destinatarios de otro tenant.
- **SC-007**: El 95 % de los avisos en la aplicación para el comerciante está disponible en menos de
  5 segundos desde el evento.
- **SC-008**: Un comerciante con sus credenciales a mano configura y prueba un canal en menos de 5
  minutos.
- **SC-009**: El 100 % de los cambios de preferencias se respeta desde el evento siguiente.
- **SC-010**: El 0 % de los avisos se envía mientras el tenant está suspendido o, tras reactivarlo,
  por hechos ocurridos durante la suspensión.
- **SC-011**: El 0 % de los enlaces inválidos, vencidos o revocados muestra datos de un pedido.

## Fuera de alcance

- Notificaciones push nativas de iOS y Android más allá de los avisos en la aplicación (Fase 2).
- Plantillas de mensajes personalizables por el comerciante (Fase 2).
- Mensajes promocionales o campañas.
- Conversación o respuestas del consumidor a los avisos.
- Interfaz visual del Panel Usuario (SPEC-006); aquí se definen las capacidades que consume.
- Suspensión y reactivación del tenant (SPEC-008); aquí se define solo su efecto en los avisos.
- Avisos al operador de la plataforma.
- Registro, inicio de sesión o historial unificado de compras del consumidor final.

## Supuestos

- La Constitución fija Novu como infraestructura de notificaciones multi-tenant. La forma de
  integrarla (API o SDK) es una decisión técnica que se resuelve en el plan.
- El mecanismo concreto de custodia de credenciales también se resuelve en el plan. La fuente pide un
  gestor de secretos y la Constitución (3.6) ubica las credenciales en Novu; el plan debe conciliar
  ambas sin incumplir FR-015.
- Los datos de contacto provienen del pedido ingerido por SPEC-002, donde email y teléfono son
  opcionales. No se buscan en otras fuentes.
- Telegram requiere que el consumidor vincule su cuenta antes de recibir avisos.
- El SMS y Telegram requieren elección explícita para evitar costos al comerciante y contactos no
  esperados.
- La fuente solo define el canal por defecto del cambio de estado. Se aplica el mismo a la
  cancelación, por ser información crítica, y se desactiva el aviso de pedido creado porque el canal
  de venta ya suele confirmarlo.
- Telegram se usa como canal de pruebas en desarrollo.
- El plazo de 24 horas para descartar avisos es un valor inicial razonable.
- Los registros de entrega se conservan 90 días.
- Quien tenga el enlace puede ver ese pedido; el vencimiento y la revocación limitan ese riesgo.
- La página que abre el enlace es parte de esta entrega, porque el Panel Usuario (SPEC-006) es solo
  del comerciante. Los avisos en la aplicación del comerciante se muestran en SPEC-006.
- "Conectado" significa que el consumidor tiene abierta la página de su enlace.

## Dependencias

- **SPEC-001**: tenant, su instancia del OMS y sus usuarios y roles.
- **SPEC-002**: pedido, datos de contacto del comprador y fallos de ingesta.
- **SPEC-003**: transiciones aceptadas, catálogo versionado y labels de estados.
- **SPEC-006**: consume credenciales, preferencias, avisos y registros en el Panel Usuario.
- **SPEC-008**: informa la suspensión y la reactivación del tenant.
