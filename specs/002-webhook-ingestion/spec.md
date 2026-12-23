# Especificación de Funcionalidad: Ingesta de webhooks de pedidos

**Rama de funcionalidad**: `002-webhook-ingestion`

**Creado**: 2026-12-23

**Estado**: Borrador

**Entrada**: SPEC-002 "Ingesta de webhooks" de [SPECS.md](../../SPECS.md), interpretada junto con
la [Constitución](../../.specify/memory/constitution.md) y el
[Documento Técnico](../../docs/TECHNICAL_DOCUMENT.md).

**Alcance de esta especificación**: recepción, autenticación, deduplicación, enrutamiento,
normalización y persistencia de pedidos provenientes de webhooks de los canales seleccionados de un
tenant. Incluye los reintentos y la trazabilidad operativa de esas entregas. No define las reglas
de transición de estados ni los estados custom (SPEC-003), los contratos específicos de cada canal
(SPEC-007), las interfaces del Panel Admin o del Panel Usuario (SPEC-005 y SPEC-006), las
notificaciones (SPEC-004), la suspensión (SPEC-008) ni los reportes (SPEC-009).

## Clarifications

### Session 2026-12-23

- Q: ¿La plataforma debe recibir los webhooks en una URL propia por tenant y canal, o en una URL
  compartida que identifique al tenant en el evento? → A: URL propia por tenant y canal, con el
  tenant en la ruta y enrutamiento exclusivo.
- Q: ¿Dónde se debe validar la autenticidad del webhook: en el punto de ingreso antes de encolarlo,
  dentro de la automatización del tenant, o en ambos? → A: En el punto de ingreso, antes de
  encolarlo; un evento no autenticado no llega a la automatización del tenant.
- Q: ¿Qué debe hacer la plataforma cuando llega un webhook nuevo de un pedido que ya existe para ese
  tenant y canal, con el mismo `external_order_id`? → A: Actualizar el pedido existente (estado
  canónico, `raw_status` y los datos presentes en el evento) sin crear otro pedido.
- Q: ¿Qué debe hacer la plataforma si un webhook válido no incluye `external_order_id`? → A:
  Rechazar el evento con un error de validación y no crear el pedido.
- Q: ¿Cuántos intentos y con qué espera debe reintentar la plataforma, por defecto, una entrega
  fallida de un canal? → A: 5 intentos con espera exponencial de 30s, 1m, 2m, 4m y 8m, con
  variación aleatoria; configurable por canal.

## Escenarios de usuario y pruebas (obligatorio)

### Historia de usuario 1 — Recepción y ruteo por tenant (Prioridad: P1)

Como operador de la plataforma, quiero que cada webhook de un tenant y un canal se reciba por una
dirección dedicada y se enrute únicamente a la automatización de ese tenant, para garantizar
aislamiento entre clientes y evitar entregas cruzadas.

**Por qué es prioritaria**: ninguna orden puede considerarse confiable si un evento puede llegar al
tenant equivocado. El aislamiento por cliente es el primer principio de la plataforma y es
requisito para habilitar cualquier procesamiento posterior.

**Prueba independiente**: se puede probar con dos tenants que tengan el mismo canal: se envía un
webhook válido al del tenant A y se verifica que solo la automatización de A lo recibe; un
tenant/canal desconocido responde 404; un mismo `event_id` no se entrega dos veces. No requiere
validar la normalización del pedido ni los reintentos.

**Escenarios de aceptación**:

1. **Dado** un tenant activo con el canal Rappi seleccionado, **cuando** llega un webhook válido a
   `/webhooks/{tenant_slug}/rappi`, **entonces** la plataforma lo acepta y lo entrega únicamente a
   la automatización de ese tenant.
2. **Dado** un webhook con un tenant o canal inexistente en la URL, **cuando** llega, **entonces**
   la plataforma responde 404, no lo entrega y registra el intento.
3. **Dado** un tenant que no tiene seleccionado el canal de la URL, **cuando** llega un webhook,
   **entonces** la plataforma lo rechaza con 404, no lo entrega y registra el intento.
4. **Dado** un `event_id` ya recibido dentro de la ventana de deduplicación, **cuando** se recibe de
   nuevo, **entonces** la plataforma lo acepta como duplicado y no realiza una segunda entrega.
5. **Dado** un webhook con firma inválida o ausente, **cuando** llega, **entonces** la plataforma
   lo rechaza con 4xx, no lo entrega y no crea un pedido.
6. **Dado** un tenant suspendido, **cuando** llega un webhook a su URL, **entonces** la plataforma
   lo rechaza y no lo entrega, respetando el ciclo de suspensión de SPEC-008.
7. **Dado** un evento cuyo identificador de tenant no coincide con la URL o con el origen del
   canal, **cuando** llega, **entonces** la plataforma lo rechaza con 404, no lo entrega y lo
   registra.
8. **Dado** un canal seleccionado que todavía no tiene un secreto de validación configurado,
   **cuando** llega un webhook productivo, **entonces** la plataforma lo rechaza con un error de
   configuración y no crea un pedido.

---

### Historia de usuario 2 — Normalización y persistencia en un modelo común de pedido (Prioridad: P2)

Como usuario del tenant, quiero que los pedidos que entran por los canales seleccionados se guarden
con un modelo común y un estado canónico, para poder consultarlos y operarlos sin depender del
formato particular de cada canal.

**Por qué es prioritaria**: la recepción solo tiene valor cuando el evento se convierte en un pedido
consultable. Un modelo común y un estado canónico permiten que el Panel Usuario, los reportes y la
gestión de estados trabajen sobre una misma representación.

**Prueba independiente**: se pueden enviar payloads de ejemplo de dos canales seleccionados y
verificar que cada pedido queda guardado en el gestor de pedidos del tenant con
`channel`, `external_order_id`, `status` canónico, `raw_status`, cliente, ítems, total, moneda y
fechas; que un estado nativo desconocido se resuelve según la regla documentada; y que un mismo
`external_order_id` del mismo canal no crea un segundo pedido.

**Escenarios de aceptación**:

1. **Dado** un webhook válido con los campos comunes del pedido, **cuando** se procesa, **entonces**
   el pedido queda guardado en el gestor de pedidos del tenant con canal, identificador externo de
   pedido, estado canónico, estado nativo, cliente, ítems, total, moneda, fecha de creación y fecha
   de última actualización.
2. **Dado** un estado nativo que tiene un mapeo definido para el canal, **cuando** se procesa el
   pedido, **entonces** el gestor de pedidos guarda el estado canónico correspondiente y conserva
   el estado nativo original en `raw_status`.
3. **Dado** un estado nativo sin mapeo, **cuando** el pedido es nuevo, **entonces** el pedido se
   guarda con estado canónico `CREATED` y se registra una alerta de mapeo faltante; si el pedido ya
   existía, se conserva su último estado canónico válido y se registra la misma alerta.
4. **Dado** un pedido ya existente del mismo canal y con el mismo `external_order_id`, **cuando**
   llega un evento nuevo (por ejemplo, un cambio de estado), **entonces** el pedido existente se
   actualiza y no se crea un segundo pedido.
5. **Dado** dos pedidos con el mismo `external_order_id` pero de canales distintos, **cuando** se
   procesan, **entonces** se guardan como dos pedidos independientes.
6. **Dado** un webhook sin `external_order_id`, **cuando** se procesa, **entonces** la plataforma lo
   rechaza con un error de validación, registra el intento y no lo convierte en un pedido.
7. **Dado** un evento de actualización que omite campos opcionales (por ejemplo, cliente o ítems),
   **cuando** se procesa, **entonces** los valores previamente conocidos del pedido se conservan.
8. **Dado** dos eventos concurrentes para el mismo pedido, **cuando** ambos compiten por
   persistirlo, **entonces** existe exactamente un pedido y no se duplica.
9. **Dado** un tenant A y un tenant B, **cuando** se procesa un evento de A, **entonces** el pedido
   resultante solo es accesible y modificable en el espacio de A.

---

### Historia de usuario 3 — Reintentos y trazabilidad de entregas fallidas (Prioridad: P3)

Como operador de la plataforma, quiero que las entregas que fallan se reintenten y queden trazables
por tenant, canal y evento, para detectar oportunamente incidentes y evitar pedidos perdidos.

**Por qué es prioritaria**: las integraciones externas y la automatización del tenant pueden fallar
de forma transitoria. Sin reintentos controlados y sin trazabilidad, un pedido puede perderse o
quedar en un estado incierto sin que el operador pueda diagnosticarlo.

**Prueba independiente**: se puede inducir un fallo transitorio en la entrega de un webhook, contar
los intentos y el tiempo entre ellos, verificar que el evento queda fallido al agotar la política y
que un reintento exitoso produce un solo pedido. También se puede verificar que la información de
entregas por tenant y canal está disponible para el Panel Admin.

**Escenarios de aceptación**:

1. **Dado** un webhook válido y una falla transitoria al entregarlo, **cuando** esa entrega falla,
   **entonces** la plataforma lo reintenta con espera creciente hasta agotar la cantidad de intentos
   configurada para el canal.
2. **Dado** un evento cuyos reintentos se agotaron, **cuando** el operador consulta la trazabilidad,
   **entonces** el evento aparece como fallido con `event_id`, tenant, canal, cantidad de intentos,
   último error y marcas de tiempo.
3. **Dado** un evento que falla en un intento y luego se entrega correctamente, **cuando** el
   reintento termina, **entonces** el pedido resulta guardado una sola vez.
4. **Dado** un reintento del mismo evento que llega después de una entrega exitosa, **cuando** se
   procesa, **entonces** no se crea un pedido duplicado.
5. **Dado** que existen entregas recibidas, entregadas, fallidas y reintentadas, **cuando** el
   Panel Admin consulta un tenant y un canal, **entonces** la información está disponible para
   mostrar esos conteos por tenant y por canal.
6. **Dado** un fallo persistente, **cuando** se agota la política de reintentos, **entonces** el
   evento deja de reintentarse automáticamente y permanece visible como fallido.

---

### Casos límite

- **Tenant o canal inexistente en la URL**: se responde 404 y no se entrega.
- **Canal no seleccionado para el tenant**: se responde 404 y no se entrega.
- **Tenant suspendido**: no se entrega; la suspensión y reactivación se rigen por SPEC-008.
- **Firma inválida, ausente o con un secreto no configurado**: se rechaza con 4xx y no se crea
  pedido.
- **`event_id` duplicado**: no se realiza una segunda entrega ni se crea un segundo pedido.
- **Mismo `external_order_id` en el mismo canal con un evento nuevo**: se actualiza el pedido
  existente; no se crea otro.
- **Mismo `external_order_id` en canales distintos**: son dos pedidos distintos.
- **`external_order_id` ausente**: se rechaza el evento; no se genera un identificador sintético.
- **`event_id` ausente**: se rechaza el evento; no se puede garantizar la deduplicación.
- **Payload malformado o con campos obligatorios faltantes**: se rechaza con 4xx y no se crea
  pedido.
- **Estado nativo desconocido**: se registra la alerta de mapeo faltante y se aplica la regla de
  estado documentada.
- **Evento fuera de orden**: no crea un pedido nuevo; la transición del estado existente se rige por
  SPEC-003.
- **Eventos concurrentes para el mismo pedido**: se persiste exactamente un pedido.
- **Falla transitoria en la entrega**: se reintenta según la política del canal.
- **Reintentos agotados**: el evento queda fallido y visible; no se reintenta indefinidamente.
- **Reintento de un evento ya entregado**: no duplica el pedido.
- **Secreto de validación o credencial del canal ausente**: el evento productivo se rechaza; el
  canal no se considera habilitado para ingesta.
- **Evento con más de un pedido**: no forma parte del alcance; se rechaza y se registra.
- **Retención de traza vencida**: la consulta histórica puede no estar disponible, pero la
  unicidad del pedido y su estado actual se mantienen.

## Requisitos (obligatorio)

### Requisitos funcionales

- **FR-001**: El sistema DEBE exponer una dirección de ingesta por cada combinación de tenant activo
  y canal seleccionado.
- **FR-002**: La dirección de ingesta DEBE identificar al tenant y al canal; la dirección pública
  del tenant DEBE ser única globalmente.
- **FR-003**: El sistema DEBE validar que el tenant existe, está activo y tiene el canal de la
  dirección seleccionado antes de aceptar el evento. Un tenant o canal desconocido, no seleccionado
  o suspendido DEBE rechazarse con 404, registrarse y no entregarse.
- **FR-004**: El sistema DEBE entregar cada evento únicamente a la automatización del tenant
  identificado por la dirección. Un evento de un tenant NO DEBE poder entregarse ni escribir en la
  automatización de otro tenant.
- **FR-005**: El sistema DEBE validar la autenticidad del origen mediante la firma del canal antes de
  encolar el evento. Una firma inválida o ausente DEBE rechazarse con 4xx; el evento no DEBE llegar
  a la automatización del tenant ni crear un pedido. Si el canal no tiene un secreto configurado, el
  evento productivo DEBE rechazarse.
- **FR-006**: El sistema DEBE exigir un `event_id` para cada webhook y deduplicar los eventos
  repetidos dentro de la ventana de deduplicación del canal. Un duplicado NO DEBE generar una
  segunda entrega ni un segundo pedido.
- **FR-007**: El sistema DEBE normalizar los eventos de los canales seleccionados a un modelo común
  de pedido con, al menos: `channel`, `external_order_id`, `status` canónico, `raw_status`,
  `customer`, `items`, `total`, `currency`, `created_at` y `updated_at`.
- **FR-008**: El sistema DEBE mapear los estados nativos de cada canal a los estados canónicos
  `CREATED`, `IN_PREPARATION`, `READY`, `IN_TRANSIT`, `DELIVERED`, `CANCELLED` y `FAILED`, y
  conservar el estado nativo en `raw_status`.
- **FR-009**: Si no existe un mapeo para un estado nativo, el sistema DEBE registrar una alerta de
  mapeo faltante. Si el pedido es nuevo, DEBE guardarse con estado canónico `CREATED`; si el pedido
  ya existía, DEBE conservar su último estado canónico válido.
- **FR-010**: El sistema DEBE persistir cada pedido en el gestor de pedidos aislado de su tenant,
  con el estado canónico, el estado nativo, el canal y los datos del modelo común.
- **FR-011**: La combinación de `channel` y `external_order_id` DEBE ser única dentro del tenant.
  Un intento de crear un pedido que ya existe NO DEBE crear un segundo pedido.
- **FR-012**: Un evento nuevo para un pedido existente del mismo canal y con el mismo
  `external_order_id` DEBE actualizar el estado canónico, el `raw_status` y los datos presentes en
  el evento, sin crear un pedido nuevo.
- **FR-013**: El mismo `external_order_id` en canales distintos DEBE representar dos pedidos
  independientes.
- **FR-014**: El sistema DEBE rechazar los webhooks sin `external_order_id` con un error de
  validación y NO DEBE generar un identificador sintético.
- **FR-015**: La normalización DEBE ser sin estado: no DEBE almacenar estado propio ni decidir el
  estado final del pedido. El gestor de pedidos del tenant DEBE ser la fuente de verdad.
- **FR-016**: El sistema DEBE reintentar las entregas fallidas con espera creciente hasta la
  cantidad de intentos configurada por canal. Por defecto DEBE realizar cinco intentos con esperas
  de 30 segundos, 1, 2, 4 y 8 minutos, con variación aleatoria.
- **FR-017**: Al agotarse los reintentos, el evento DEBE quedar en estado fallido, dejar de
  reintentarse automáticamente y permanecer visible para el operador con `event_id`, tenant, canal,
  cantidad de intentos, último error y marcas de tiempo.
- **FR-018**: El sistema DEBE registrar cada recepción, entrega y reintento con su resultado y sus
  marcas de tiempo, de forma que el operador pueda reconstruir la trazabilidad de un evento.
- **FR-019**: El sistema DEBE exponer la información necesaria para que el Panel Admin muestre, por
  tenant y por canal, las cantidades de eventos recibidos, entregados, fallidos y reintentados.
- **FR-020**: El sistema DEBE rechazar con 4xx los webhooks malformados o con campos obligatorios
  faltantes, registrar el intento y no crear un pedido.
- **FR-021**: En una actualización, los campos opcionales ausentes NO DEBEN borrar los valores
  previamente conocidos del pedido.
- **FR-022**: El sistema DEBE respetar el estado de suspensión del tenant: un tenant suspendido NO
  DEBE recibir entregas nuevas.
- **FR-023**: El sistema DEBE registrar los eventos y entregas con identificadores de tenant,
  canal, evento y correlación, sin incluir secretos ni el payload completo con datos personales en
  los registros operativos.
- **FR-024**: El sistema DEBE confirmar la recepción al emisor sin esperar a que el pedido quede
  persistido; el emisor DEBE recibir una respuesta 2xx cuando el evento fue aceptado para
  procesamiento.
- **FR-025**: El sistema DEBE usar plantillas de automatización versionadas y propiedad del
  operador. El cliente NO DEBE crear ni editar la automatización que procesa sus webhooks.
- **FR-026**: El sistema DEBE aplicar la deduplicación de eventos de forma idempotente: repetir un
  webhook ya procesado NO DEBE producir efectos adicionales sobre pedidos ni entregas.
- **FR-027**: El sistema DEBE impedir que dos eventos concurrentes del mismo pedido generen dos
  pedidos, incluso si ambos llegan antes de que el primero termine de procesarse.

### Entidades clave

- **Tenant**: cliente de la plataforma; incluye su identificador público único, estado y canales
  seleccionados. Es la raíz de aislamiento de la ingesta.
- **Canal habilitado**: canal de un tenant que fue seleccionado durante su alta y que tiene la
  configuración de ingesta, la firma y la política de reintentos asociadas.
- **Evento de webhook**: recepción concreta de un canal; incluye `event_id`, tenant, canal, fecha de
  recepción, resultado de la validación de firma, estado de procesamiento, cantidad de intentos y
  último error. No incluye secretos.
- **Pedido**: orden de negocio de un tenant; incluye canal, `external_order_id`, estado canónico,
  `raw_status`, cliente, ítems, total, moneda y fechas de creación y actualización.
- **Entrega o intento**: cada envío de un evento a la automatización del tenant; incluye número de
  intento, resultado, error, duración y marca de tiempo.
- **Mapeo de estado**: relación entre el estado nativo de un canal y un estado canónico, con la
  versión de la plantilla que lo define. Un estado nativo sin mapeo genera una alerta.
- **Política de reintentos**: cantidad máxima de intentos y esquema de espera creciente configurados
  para un canal.
- **Alerta de mapeo faltante**: registro operativo que identifica el canal, el estado nativo, el
  `event_id` y el momento en que se detectó la ausencia de mapeo.

## Criterios de éxito (obligatorio)

### Resultados medibles

- **SC-001**: El 100% de los webhooks válidos de un tenant activo y un canal seleccionado se entrega
  únicamente a la automatización de ese tenant; se registran 0 entregas cruzadas entre tenants.
- **SC-002**: El 100% de los eventos repetidos con el mismo `event_id` produce 0 entregas exitosas
  adicionales y 0 pedidos duplicados.
- **SC-003**: El 100% de los pedidos nuevos con un mapeo de estado conocido se guarda con estado
  canónico, `raw_status`, canal y los campos del modelo común.
- **SC-004**: El 100% de los webhooks sin `external_order_id` se rechaza y produce 0 pedidos.
- **SC-005**: El 100% de los estados nativos sin mapeo produce una alerta de mapeo faltante; los
  pedidos nuevos quedan con `CREATED` y los existentes conservan su último estado válido.
- **SC-006**: El 100% de los fallos transitorios dentro de la ventana de reintentos produce un
  pedido una sola vez o queda visible como fallido al agotar la política; se registran 0 pedidos
  perdidos dentro de esa ventana.
- **SC-007**: El 100% de las entregas fallidas es consultable por `event_id`, tenant, canal y
  cantidad de intentos.
- **SC-008**: El 100% de los eventos aceptados puede rastrearse desde su recepción hasta su
  resultado final, sin secretos ni payloads completos con datos personales en los registros.
- **SC-009**: El 99% de los webhooks válidos recibe confirmación de recepción en menos de 2
  segundos, sin esperar a que el pedido termine de persistirse.
- **SC-010**: El 100% de los pedidos existentes que reciben un evento nuevo del mismo canal y
  `external_order_id` se actualiza sin generar un segundo pedido; bajo eventos concurrentes del
  mismo pedido se persiste exactamente un pedido.

## Fuera de alcance

- Polling de fuentes sin webhook y fuentes CSV o Mercado Pago como fuentes independientes (SPEC-007,
  Fase 2).
- OAuth de Mercado Libre y contratos específicos de payload o firma de cada canal (SPEC-007).
- Reglas de transición entre estados canónicos, estados custom e historial de cambios (SPEC-003).
- Notificaciones al consumidor final o al comerciante (SPEC-004).
- Construcción o evolución de la interfaz del Panel Admin (SPEC-005) y del Panel Usuario
  (SPEC-006).
- Carga y administración de credenciales y secretos de canales desde el Panel Admin (SPEC-005 y
  SPEC-007).
- Suspensión, reactivación y su relación con licencias (SPEC-008).
- Reportes y tableros agregados (SPEC-009).
- Provocación de pedidos desde el Panel Usuario, control de stock o precios.
- Compilación de la APK y publicación en tiendas.

## Supuestos

- **Dirección de ingesta por tenant y canal**: decisión confirmada en la sesión de clarificación del
  2026-12-23: se usa una dirección distinta por cada combinación de tenant y canal, con el
  identificador público del tenant y el canal en la ruta. La alternativa de una dirección compartida
  para todos los tenants queda descartada. La prueba de aceptación principal usa
  `/webhooks/{tenant_slug}/{channel}`.
- **Validación de firma en el punto de ingreso**: decisión confirmada en la sesión de clarificación
  del 2026-12-23: la autenticidad del webhook se valida en la pasarela de ingesta antes de
  encolarlo; la automatización del tenant no es responsable de autenticar al emisor. La ausencia de
  un secreto configurado para el canal impide la ingesta productiva.
- **Eventos sin `external_order_id`**: decisión confirmada en la sesión de clarificación del
  2026-12-23: se rechazan con error de validación. No se generan identificadores sintéticos porque
  romperían la deduplicación y la trazabilidad del pedido.
- **Política de reintentos**: decisión confirmada en la sesión de clarificación del 2026-12-23: el
  valor por defecto es de cinco intentos con esperas de 30 segundos, 1, 2, 4 y 8 minutos, con
  variación aleatoria; la cantidad es configurable por canal. Los reintentos se detienen al agotar
  el máximo o al obtener una respuesta definitiva.
- **Ventana de deduplicación**: la deduplicación por `event_id` cubre al menos la ventana de
  reintentos del canal. La unicidad permanente del pedido (`channel`, `external_order_id`) es la
  garantía última contra duplicados.
- **Actualización de pedidos**: decisión confirmada en la sesión de clarificación del 2026-12-23:
  un evento nuevo del mismo canal y `external_order_id` actualiza el pedido existente con el estado
  canónico, el `raw_status` y los datos presentes en el evento. La creación y la actualización
  comparten la misma identidad de pedido.
- **Estados y transiciones**: esta especificación define el mapeo de estados nativos a canónicos y
  su persistencia. Las reglas de transición, los estados custom y el historial pertenecen a
  SPEC-003. Un evento fuera de orden no crea un pedido nuevo.
- **Estado nativo desconocido**: un pedido nuevo se guarda con `CREATED`; uno existente conserva su
  último estado canónico válido. Ambos casos generan una alerta de mapeo faltante.
- **Un pedido por evento**: el alcance cubre un pedido por webhook. Un evento que contenga varios
  pedidos se rechaza y se registra como caso no soportado.
- **Tenants y canales provenientes de SPEC-001**: el tenant cuenta con su proyecto de ingesta, su
  automatización y los canales seleccionados creados por el provisioning. La ausencia de
  credenciales del canal no impide el alta, pero sí la ingesta productiva de ese canal.
- **Aislamiento de datos**: el gestor de pedidos de cada tenant es independiente; un evento de un
  tenant no puede consultar ni modificar datos de otro. Esta especificación no redefine ese
  aislamiento.
- **Orquestación propiedad del operador**: las plantillas de automatización están versionadas y las
  administra el operador; el cliente no las edita ni crea flujos propios.
- **Trazabilidad y privacidad**: las trazas de eventos y entregas se conservan al menos durante la
  ventana de reintentos del canal. Los registros operativos no contienen secretos ni payloads
  completos con datos personales; el payload necesario para diagnóstico se protege según la
  política de retención y acceso de la plataforma.
- **Interfaces de usuario**: la información de trazabilidad y los conteos por tenant y canal deben
  estar disponibles para el Panel Admin; su presentación corresponde a SPEC-005. El consumo de
  pedidos por parte del cliente corresponde a SPEC-006.
- **Alertas operativas**: las alertas de mapeo faltante y las entregas agotadas son registros
  operativos consultables. El canal de notificación al operador se define en SPEC-004 y SPEC-009.
- **Suspensión**: un tenant suspendido no recibe entregas nuevas. La suspensión es reversible y no
  borra pedidos; su operación se rige por SPEC-008.
- **Durabilidad y consistencia**: la recepción del evento y la creación o actualización del pedido
  deben ser idempotentes y tolerantes a reintentos. La garantía última de no duplicidad es la
  identidad única del pedido en el gestor de pedidos del tenant.
- **Canales MVP**: la ingesta debe funcionar para los canales habilitados de SPEC-001
  (PedidosYa, Rappi, Mercado Libre, Glovo, Uber Eats y Cabify). Los detalles de cada fuente se
  definen en SPEC-007.
