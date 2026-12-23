# Especificación de Funcionalidad: Gestión de estados del pedido

**Rama de funcionalidad**: `003-order-state-management`

**Creado**: 2026-12-23

**Estado**: Borrador

**Entrada**: SPEC-003 "Gestión de estados del pedido" de [SPECS.md](../../SPECS.md), interpretada
junto con la [Constitución](../../.specify/memory/constitution.md) y el
[Documento Técnico](../../docs/TECHNICAL_DOCUMENT.md).

**Alcance de esta especificación**: define el catálogo de estados canónicos y custom por tenant, las
transiciones válidas, el historial de cambios y el mapeo versionado de estados nativos de cada canal
a estados canónicos. No define la interfaz visual de los paneles (SPEC-005/006), las notificaciones
(SPEC-004), los reportes (SPEC-009) ni los perfiles de estados nativos de cada partner (SPEC-007).

## Clarifications

### Session 2026-12-23

- Q: ¿Los estados custom pueden reemplazar estados canónicos o solo agregarse, y si pueden reemplazar, el reemplazo se define por tenant o por flujo? → A: Ambos; el reemplazo se define por tenant.
- Q: Al agregar un estado custom entre estados existentes, ¿qué debe pasar con los pedidos que ya están en un estado posterior: se migran, conservan su estado actual, o se rechaza el cambio de catálogo? → A: Solo pedidos nuevos; los pedidos existentes conservan su versión de catálogo, estado e historial.
- Q: Además del sistema de ingesta, ¿qué roles de usuario pueden ejecutar transiciones de estado: solo admin y write, también read, o solo admin? → A: admin y write; read solo consulta.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia de usuario 1 — Catálogo canónico disponible en cada tenant (Prioridad: P1)

Como operador de la plataforma, quiero que toda instancia del OMS de un tenant tenga los siete
estados canónicos disponibles desde su creación y que todo pedido nuevo nazca en `CREATED`, para que
todos los tenants compartan un lenguaje común de estados y ningún pedido quede sin estado.

**Por qué esta prioridad**: es la base de las transiciones, del historial y de los estados custom.
Sin el catálogo canónico y el estado inicial no hay flujo de estados que validar.

**Prueba independiente**: provisionar un tenant nuevo, consultar su catálogo de estados y crear un
pedido sin indicar estado; debe tener los siete estados canónicos y el pedido debe quedar en
`CREATED`.

**Escenarios de aceptación**:

1. **Dado** un tenant recién provisionado, **cuando** se consulta su catálogo de estados, **entonces**
   están disponibles `CREATED`, `IN_PREPARATION`, `READY`, `IN_TRANSIT`, `DELIVERED`, `CANCELLED` y
   `FAILED`, cada uno con su label visible en español.
2. **Dado** un pedido nuevo, **cuando** se persiste sin un estado explícito, **entonces** su estado
   inicial es `CREATED`.
3. **Dado** un tenant sin estados custom, **cuando** el Panel Admin consulta su catálogo, **entonces**
   ve exactamente los siete estados canónicos y ningún estado de otro tenant.

---

### Historia de usuario 2 — Estados custom aislados por tenant (Prioridad: P1)

Como operador de la plataforma, quiero definir estados adicionales para un tenant (por ejemplo
"preparado" o "recibido") sin afectar a otros tenants, para que cada cliente refleje su operación
real sin cambiar el flujo base de los demás.

**Por qué esta prioridad**: los estados custom son el valor diferencial de esta funcionalidad y
dependen de que el catálogo canónico y las reglas de transición existan.

**Prueba independiente**: configurar dos tenants con estados custom distintos y verificar que cada
uno ve y usa solo los suyos, mientras el flujo canónico de los demás permanece igual.

**Escenarios de aceptación**:

1. **Dado** el tenant A, **cuando** el operador agrega el estado custom "preparado" entre
   `IN_PREPARATION` y `READY`, **entonces** el catálogo y el flujo de A lo incluyen y el catálogo de
   B no se modifica.
2. **Dado** un estado custom de un tenant, **cuando** se consulta su definición, **entonces** tiene
   una clave en inglés y un label en español, y una posición explícita en el flujo del tenant.
3. **Dado** un estado custom declarado como reemplazo por el tenant, **cuando** se configura el flujo
   del tenant, **entonces** el estado custom ocupa el lugar del estado canónico reemplazado dentro
   de ese tenant, sin afectar a los demás.
4. **Dado** un cambio de estados custom en el tenant A, **cuando** finaliza la operación, **entonces**
   el catálogo de B y los pedidos de B no se ven afectados.

---

### Historia de usuario 3 — Transiciones válidas y trazabilidad (Prioridad: P1)

Como sistema y como usuario con rol `admin` o `write` del tenant, quiero que solo se permitan
transiciones definidas y que cada cambio registre quién lo hizo, desde qué estado, a qué estado, por
qué canal y cuándo,
para mantener la integridad del pedido y poder auditar su recorrido.

**Por qué esta prioridad**: una transición inválida modifica la operación del negocio y una
trazabilidad incompleta impide investigar quién cambió un pedido. Es un requisito de integridad del
MVP.

**Prueba independiente**: sobre un pedido en un estado conocido, intentar una transición permitida y
una no permitida; la primera debe aceptarse y registrarse, la segunda debe rechazarse sin modificar
el pedido ni el historial.

**Escenarios de aceptación**:

1. **Dado** un pedido en `CREATED`, **cuando** se solicita una transición permitida a
   `IN_PREPARATION`, **entonces** se acepta y se registra una entrada con `from_status`,
   `to_status`, `changed_by`, `channel` y `timestamp`.
2. **Dado** un pedido en un estado sin transición permitida al estado solicitado, **cuando** se
   intenta la transición, **entonces** se rechaza con el código `INVALID_STATE_TRANSITION`, el
   estado del pedido no cambia y no se agrega una entrada al historial.
3. **Dado** un pedido con varias transiciones, **cuando** un usuario autorizado consulta su
   historial, **entonces** obtiene las entradas en orden cronológico con todos los campos
   registrados, sin posibilidad de editarlas o eliminarlas.
4. **Dado** un cambio originado por la ingesta automática, **cuando** se registra la transición,
   **entonces** `changed_by` identifica al sistema y `channel` identifica el canal de origen. Si el
   cambio lo origina un usuario, `changed_by` lo identifica a él.
5. **Dado** un usuario con rol `read`, **cuando** intenta iniciar una transición, **entonces** se
   rechaza por falta de permiso, el estado no cambia y no se agrega historial.

---

### Historia de usuario 4 — Mapeo versionado de estados nativos a canónicos (Prioridad: P2)

Como sistema, quiero que la conversión de `raw_status` de cada canal a estado canónico se resuelva
con una tabla explícita y versionada en la automatización de ingesta, y que el OMS conserve ambos
valores, para adaptar los canales sin modificar el OMS y poder rastrear el estado original.

**Por qué esta prioridad**: completa el flujo de estados con la realidad heterogénea de los canales.
Depende de que el catálogo y el historial estén definidos; los perfiles reales de cada partner se
incorporan con SPEC-007.

**Prueba independiente**: procesar payloads de ejemplo de dos canales con estados nativos distintos
y verificar que cada uno produce el estado canónico esperado, conserva el estado nativo y registra
la versión de la tabla usada.

**Escenarios de aceptación**:

1. **Dado** un evento con un `raw_status` conocido, **cuando** se procesa, **entonces** se obtiene
   el estado canónico definido por la tabla activa del canal y el `raw_status` original se conserva.
2. **Dado** un `raw_status` desconocido para el perfil del canal, **cuando** se procesa, **entonces**
   no se inventa un estado final: se marca el mapeo faltante y se conserva el último estado válido,
   de acuerdo con el comportamiento de SPEC-002.
3. **Dado** un cambio en la tabla de mapeo de un canal, **cuando** se procesan eventos nuevos,
   **entonces** la nueva versión se aplica a los nuevos eventos y los pedidos e historiales
   existentes no se reescriben.
4. **Dado** un pedido persistido, **cuando** se consulta, **entonces** están disponibles tanto su
   estado canónico como su `raw_status` y la versión de mapeo aplicada.

---

### Casos límite

- Se agrega un estado custom "preparado" entre `IN_PREPARATION` y `READY` cuando ya existen pedidos
  en `READY`: los pedidos existentes conservan su versión de catálogo, estado e historial; el nuevo
  estado solo aplica a pedidos nuevos.
- Se reemplaza un estado canónico cuando ya existen pedidos en ese estado o en estados posteriores:
  los pedidos existentes conservan su versión y su estado; el reemplazo aplica a pedidos nuevos, y
  el catálogo y el historial no quedan inconsistentes.
- Se intenta reemplazar `CREATED` o un estado de cierre: la validez de esa operación depende de la
  semántica de reemplazo acordada.
- Se desactiva o elimina un estado custom que ya fue usado por pedidos o que es origen/destino de
  transiciones.
- Se intenta crear un estado custom con una clave ya usada dentro del tenant, con una clave de otro
  tenant o con una clave que choque con un estado canónico.
- Un evento trae un `raw_status` vacío, desconocido o con mayúsculas/espacios distintos.
- Un pedido en `CANCELLED` o `FAILED` recibe una transición posterior.
- Dos transiciones concurrentes sobre el mismo pedido o la misma transición repetida por un
  reintento.
- Un actor sin permiso intenta cambiar el estado; un pedido no existe o no pertenece al tenant.
- El historial se consulta para un pedido que no tiene transiciones o con un orden de timestamps
  igual.
- Falla la definición de estados custom durante el provisioning de un tenant.
- Una versión de la tabla de mapeo se revierte o se reemplaza mientras hay eventos en vuelo.
- Un pedido importado antes de agregar un estado custom conserva la versión de catálogo con la que
  fue creado, aunque el estado ya no forme parte del flujo vigente para pedidos nuevos.

## Requisitos *(obligatorio)*

### Requisitos funcionales

- **FR-001**: Cada tenant DEBE disponer de los siete estados canónicos `CREATED`,
  `IN_PREPARATION`, `READY`, `IN_TRANSIT`, `DELIVERED`, `CANCELLED` y `FAILED` desde la creación de
  su instancia del OMS, con labels en español.
- **FR-002**: La definición de los estados canónicos DEBE ser común y reutilizable; no puede variar
  entre tenants.
- **FR-003**: Todo pedido nuevo DEBE tener `CREATED` como estado inicial.
- **FR-004**: El operador DEBE poder definir estados custom para un tenant al provisionarlo o en una
  modificación posterior.
- **FR-005**: Un estado custom DEBE tener una clave en inglés, un label en español y una posición
  explícita en el flujo del tenant.
- **FR-006**: Un estado custom DEBE poder ser adicional o reemplazar un estado canónico del flujo del
  tenant. El reemplazo DEBE definirse por tenant, no por flujo individual.
- **FR-007**: Las definiciones de estados custom DEBEN ser propias de cada tenant y no pueden
  afectar a otro tenant.
- **FR-008**: Cada tenant DEBE tener un flujo de transiciones permitidas; solo las transiciones
  definidas para ese flujo son válidas.
- **FR-009**: Una transición no permitida DEBE rechazarse con el código
  `INVALID_STATE_TRANSITION` y no debe modificar ni el estado del pedido ni su historial.
- **FR-010**: Toda transición aceptada DEBE registrar `from_status`, `to_status`, `changed_by`,
  `channel` y `timestamp`.
- **FR-011**: `changed_by` DEBE distinguir a un usuario de un sistema. Solo los roles `admin` y
  `write` pueden iniciar transiciones; `read` solo consulta el catálogo y el historial.
- **FR-012**: El historial de estados DEBE ser de solo agregado: las entradas no se editan ni se
  eliminan y se conservan con el tenant.
- **FR-013**: El historial DEBE ser consultable por pedido en orden cronológico y estar disponible
  para el Panel Usuario y para los usuarios autorizados del tenant.
- **FR-014**: El catálogo de estados disponibles DEBE estar disponible por tenant para el Panel
  Admin, incluyendo los estados canónicos y los custom.
- **FR-015**: La conversión de `raw_status` a estado canónico DEBE resolverse en la automatización
  de ingesta por canal, con una tabla explícita y versionada; el OMS no debe contener esa lógica de
  mapeo.
- **FR-016**: El OMS DEBE conservar el estado canónico y el `raw_status` de cada pedido, y permitir
  identificar la versión de la tabla de mapeo aplicada.
- **FR-017**: Un estado nativo desconocido DEBE seguir el comportamiento de mapeo faltante de
  SPEC-002 y no DEBE inventar un estado final nuevo.
- **FR-018**: Cada pedido DEBE quedar asociado a la versión del catálogo vigente cuando se creó. Los
  cambios de catálogo DEBEN aplicar solo a pedidos nuevos; los pedidos existentes conservan su
  versión, estado e historial y no se reescriben.
- **FR-019**: Los estados custom DEBEN poder modificarse sin afectar otros tenants, y cada cambio
  DEBE quedar identificado y versionado.
- **FR-020**: Las claves de estado DEBEN ser únicas dentro de cada tenant; una colisión con un estado
  canónico solo es válida si la semántica de reemplazo acordada lo permite.
- **FR-021**: Los estados `CANCELLED` y `FAILED` DEBEN actuar como cierres sin transiciones salientes
  salvo que el flujo del tenant defina lo contrario.
- **FR-022**: El catálogo de estados y las reglas de transición DEBEN ser consultables para que los
  paneles y la automatización operen con la definición vigente del tenant.
- **FR-023**: La definición de estados custom DEBE integrarse al ciclo de vida del tenant: un fallo
  en su generación durante el provisioning no debe dejar al tenant activo con una definición
  incompleta.
- **FR-024**: Los cambios de estado originados por la ingesta DEBEN seguir siendo idempotentes y
  trazables por `event_id`, `channel` y pedido.

### Entidades clave

- **Estado canónico**: estado compartido por todos los tenants, con clave en inglés, label en
  español y posición base en el flujo.
- **Estado custom de tenant**: estado propio de un tenant, con clave, label, tipo
  adicional/reemplazo, posición y vigencia.
- **Flujo de transiciones del tenant**: conjunto de orígenes y destinos permitidos para los estados
  vigentes del tenant.
- **Transición de estado**: cambio aceptado de un pedido desde un estado a otro, con actor, canal y
  momento.
- **Historial de estados**: secuencia cronológica e inmutable de transiciones de un pedido.
- **Perfil de mapeo de estados del canal**: tabla explícita y versionada de `raw_status` a estado
  canónico para un canal.
- **Pedido**: pedido ya persistido por SPEC-002, con estado canónico, `raw_status`, canal y tenant.
- **Catálogo de estados del tenant**: vista de estados canónicos y custom disponibles para un
  tenant.

## Criterios de éxito *(obligatorio)*

### Resultados medibles

- **SC-001**: El 100 % de los pedidos nuevos de cualquier tenant comienzan en `CREATED`.
- **SC-002**: El 100 % de las transiciones aceptadas generan exactamente una entrada de historial
  con `from_status`, `to_status`, `changed_by`, `channel` y `timestamp`.
- **SC-003**: El 100 % de las transiciones no permitidas se rechazan con `INVALID_STATE_TRANSITION`
  sin cambiar el estado del pedido ni agregar historial.
- **SC-004**: El 0 % de los estados custom de un tenant están disponibles para otro tenant.
- **SC-005**: El 100 % de los tenants con estados custom muestran su catálogo completo en el Panel
  Admin dentro de los 5 segundos posteriores a la consulta.
- **SC-006**: El 95 % de las consultas de historial de un pedido responden en menos de 2 segundos y
  el 100 % devuelve las entradas en orden cronológico con los campos completos.
- **SC-007**: El 100 % de los payloads de prueba de cada canal con un `raw_status` cubierto por su
  tabla vigente se convierten al estado canónico esperado, conservando el `raw_status`.
- **SC-008**: El 100 % de los pedidos existentes permanece consultable y conserva su versión de
  catálogo, su estado y su historial después de un cambio de catálogo, sin ser reescrito
  silenciosamente.
- **SC-009**: El 100 % de las modificaciones de estados custom de un tenant se reflejan solo en ese
  tenant y quedan identificadas en su definición vigente.
- **SC-010**: El 100 % de los pedidos con un `raw_status` desconocido quedan marcados como mapeo
  faltante y no reciben un estado final inventado.

## Fuera de alcance

- Estados calculados automáticamente por reglas de negocio (por ejemplo "en viaje" si el carrier
  reporta un pickup).
- Máquina de estados configurable por el usuario desde la UI del Panel Usuario.
- Notificaciones al cambiar de estado (SPEC-004).
- Reportes y tableros de estados (SPEC-009).
- Implementación visual de los paneles Admin y Usuario (SPEC-005/006); esta especificación define
  las capacidades y datos que consumen.
- Los perfiles reales de estados nativos de PedidosYa, Rappi, Mercado Libre, Glovo, Uber Eats y
  Cabify (SPEC-007); esta especificación define el mecanismo de mapeo versionado.
- La migración masiva de pedidos históricos entre versiones de catálogo; los pedidos existentes
  conservan la versión de origen.

## Supuestos

- Los siete estados canónicos son los de la Constitución y del catálogo base de Medusa: cinco de
  flujo (`CREATED` → `IN_PREPARATION` → `READY` → `IN_TRANSIT` → `DELIVERED`) y dos de cierre
  (`CANCELLED`, `FAILED`).
- La clave de un estado es en inglés y su label visible es en español, de acuerdo con la
  Constitución. La duda de la fuente sobre labels queda resuelta por la Constitución.
- `CANCELLED` y `FAILED` son terminales por defecto; un tenant puede definir transiciones salientes
  explícitas si su flujo lo requiere.
- El historial es de solo agregado y se conserva mientras exista el tenant.
- Los cambios de catálogo se realizan por el operador de plataforma con permiso administrativo;
  `admin` y `write` pueden iniciar transiciones y `read` solo consulta el catálogo y el historial.
- Los estados custom pueden definirse al provisionar el tenant o en una modificación posterior, y
  requieren una nueva definición vigente para su instancia OMS.
- Los estados custom pueden ser adicionales o reemplazar un estado canónico; el reemplazo se define
  a nivel de tenant.
- Cada pedido conserva la versión del catálogo con la que fue creado; los cambios de catálogo
  aplican solo a pedidos nuevos y no reescriben el estado ni el historial existentes.
- Las tablas de mapeo de estados nativos son propiedad de la automatización de ingesta del tenant y
  su contenido específico por partner se completa en SPEC-007.
- El Panel Admin y el Panel Usuario consumen catálogo e historial; sus interfaces se implementan en
  SPEC-005/006 sobre las capacidades que define esta especificación.
- Las notificaciones de cambio de estado se implementan en SPEC-004 a partir de las transiciones
  registradas; no forman parte de esta entrega.
- SPEC-001 provee el tenant y su instancia OMS; SPEC-002 provee el pedido persistido y el
  comportamiento de mapeo faltante.

## Dependencias

- **SPEC-001**: provisioning del tenant y su instancia Medusa.
- **SPEC-002**: pedido persistido, `raw_status`, canal, idempotencia y alerta de mapeo faltante.
- **SPEC-004**: consume las transiciones para notificaciones.
- **SPEC-005/006**: consumen catálogo e historial para los paneles.
- **SPEC-007**: define los perfiles de estados nativos por partner.
- **SPEC-009**: reportes sobre estados e historial.


