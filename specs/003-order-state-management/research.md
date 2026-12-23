# Investigación (Fase 0) — Gestión de estados del pedido

## Contexto

SPEC-003 extiende el pedido ya persistido por SPEC-002 con un catálogo de estados por tenant, reglas
de transición, historial de cambios y un mapeo versionado de estados nativos de cada canal. La
Constitución fija tres restricciones determinantes:

- Medusa es la única fuente de verdad del estado del pedido.
- La base y el runtime de Medusa son por tenant; ningún tenant puede leer o escribir datos de otro.
- El código y los identificadores son en inglés; los labels visibles son en español.

La especificación ya resolvió las tres preguntas de negocio: los estados custom pueden ser
adicionales o reemplazo (el reemplazo es por tenant), los cambios de catálogo aplican solo a pedidos
nuevos y los roles `admin`/`write` pueden iniciar transiciones mientras `read` solo consulta.

## Decisiones

### D1 — Fuente de verdad y versionado del catálogo

**Decisión**: el catálogo de estados vive en la base Medusa de cada tenant y se organiza en versiones
inmutables. La versión 1 se crea en la migración base con los siete estados canónicos. Las versiones
siguientes incorporan los estados custom y se crean en el provisioning del tenant o mediante una
modificación posterior. El control plane no duplica las definiciones: la API administrativa actúa
como proxy autenticado contra el Medusa del tenant.

Cada `order` queda asociado a la versión de catálogo vigente en el momento de su creación. El motor
de transiciones usa siempre la versión fijada al pedido, no la versión activa actual.

**Razón**: Medusa es la fuente de verdad constitucional del estado; la definición pertenece al
tenant y debe seguir disponible para los pedidos históricos. El pinning cumple la clarificación de
que los pedidos existentes conservan estado e historial aunque el catálogo cambie.

**Alternativas consideradas**:

- Guardar el catálogo en la base de plataforma y copiarlo a Medusa: crear dos fuentes de verdad y
  una ventana de inconsistencia entre plataforma y tenant.
- Generar un archivo de migración de código por tenant: obliga a desplegar código por cada cliente,
  no permite modificaciones en caliente y complica el rollback. La versión de datos del catálogo es
  una migración lógica del tenant, generada en provisioning o en una modificación posterior.

### D2 — Modelo de versiones y pinning de pedidos

**Decisión**: se crean `order_state_catalog_version`, `order_state_definition` y
`order_state_transition`. La versión activa es única; cada versión tiene sus propias definiciones y
aristas de transición y referencia la `base_version` de la que se derivó. `order` agrega
`state_catalog_version` (por defecto 1) y `mapping_version`.

La migración base siembra la versión 1 con los siete estados canónicos y las aristas canónicas. Los
pedidos existentes se backfillean a la versión 1. Un cambio de catálogo crea una versión nueva y
marca la anterior como inactiva; no modifica las definiciones históricas.

**Razón**: el versionado es la forma determinista de cumplir “solo pedidos nuevos” sin perder la
trazabilidad de los pedidos que ya estaban en un estado posterior. También permite auditar qué flujo
y qué etiquetas estaban vigentes cuando ocurrió cada cambio.

**Alternativas consideradas**:

- Un único catálogo mutable: los pedidos existentes quedarían validados contra transiciones que no
  existían cuando se crearon y el historial perdería significado.
- Duplicar pedidos al cambiar el catálogo: costoso e incompatible con la identidad
  `(channel, external_order_id)`.

### D3 — Reglas del catálogo: adicionales, reemplazos y grafo de transiciones

**Decisión**: el catálogo se define como un flujo ordenado de estados de flujo más dos cierres
canónicos. Las operaciones permitidas sobre una versión base son:

- **Adicional**: insertar un estado custom después de un estado existente (`after`). El estado
  custom es no terminal.
- **Reemplazo**: sustituir un estado canónico intermedio o `DELIVERED` del flujo por un estado
  custom. El reemplazo es por tenant. El estado canónico reemplazado no forma parte del flujo
  activo de la nueva versión. Un custom que reemplaza `DELIVERED` es un cierre exitoso terminal; el
  resto de los custom es no terminal.
- `CREATED` no puede reemplazarse: es el estado inicial contractual de todo pedido nuevo.
- `CANCELLED` y `FAILED` no pueden reemplazarse: son los cierres de fallo canónicos. Un tenant que
  necesite otros cierres de fallo requiere una extensión futura del modelo, fuera de esta
  especificación.
- No se permiten reemplazos encadenados (un custom que reemplace a otro custom) en esta entrega.
- Las claves son únicas dentro de la versión y no pueden colisionar con claves canónicas o custom no
  reemplazadas.

El grafo de transiciones de una versión se deriva determinísticamente del orden de sus estados:

- Aristas entre estados consecutivos del flujo activo.
- Aristas de todo estado no terminal hacia `CANCELLED` y `FAILED`.
- Los estados terminales no tienen aristas salientes.
- La inserción de un custom reemplaza la arista `predecesor → sucesor` por
  `predecesor → custom` y `custom → sucesor`.
- El reemplazo de un canónico intermedio o `DELIVERED` sustituye al código original en la misma
  posición y
  reconstruye las aristas adyacentes.

**Razón**: el flujo ordenado y las reglas de cierre son suficientes para los casos de SPEC-003 y
evitan convertir la funcionalidad en una máquina de estados arbitraria, que está fuera de alcance.
El catálogo versionado permite validar la inserción sin efectos sobre versiones anteriores.

**Alternativas consideradas**:

- Permitir aristas arbitrarias por API: es una máquina de estados configurable por el operador,
  fuera de alcance y difícil de testear.
- Reemplazar también `CREATED` o los cierres: rompe los invariantes de estado inicial y de cierre
  del spec.

### D4 — Motor de transiciones y concurrencia

**Decisión**: las transiciones se validan y aplican en Medusa dentro de una transacción que bloquea
la fila del pedido (`SELECT … FOR UPDATE`). La secuencia es:

1. cargar el pedido y su `state_catalog_version`;
2. resolver la arista `from_status → to_status` en esa versión;
3. rechazar con `422 INVALID_STATE_TRANSITION` si no existe;
4. insertar una entrada en `order_status_history` y actualizar `order.canonical_status`;
5. confirmar la transacción.

Una transición al mismo estado es un no-op idempotente y no genera una entrada nueva. El estado
terminal no admite salida excepto que la versión del pedido defina una arista explícita. La
concurrencia se resuelve con el lock de la fila del pedido; el historial tiene unicidad por
`(order_id, event_id, to_status)` para eventos y por `(order_id, idempotency_key)` para
transiciones de usuario.

**Razón**: el pedido y su historial deben cambiar juntos o no cambiar. La validación contra la
versión del pedido cumple el pinning y evita que dos requests concurrentes acepten transiciones
incompatibles.

### D5 — Integración con la ingesta de SPEC-002

**Decisión**: `POST /internal/orders` valida primero la arista `CREATED → to_status` en la versión
activa antes de crear el pedido. Si no es válida, no se crea el pedido y se responde
`422 INVALID_STATE_TRANSITION`. Si es válida, el pedido se crea con `CREATED` como estado inicial y
se registra una entrada de creación (`from_status = null`, `to_status = CREATED`); la creación del
Order module de Medusa se hace antes de aplicar el estado/historial con SQL. La transición y su
entrada de historial se confirman en una transacción propia y, ante un fallo posterior al create, se
compensa eliminando el pedido recién creado. La idempotencia por `event_id` cubre los reintentos.

Para un pedido existente, el estado objetivo se valida contra la versión fijada al pedido. Si
`mapping_missing` es verdadero no se intenta transición: se conserva el último estado válido, se
actualizan `raw_status` y la alerta de mapeo, y no se agrega historial de estado. Si el evento repite
el estado actual, se actualizan solo los campos de ingesta que correspondan.

El payload suma `mapping_version`; Medusa lo guarda en `order.mapping_version` y no lo interpreta.
La constante `mapping_version` la produce n8n junto con la tabla usada.

**Razón**: es la única forma de cumplir simultáneamente “todo pedido nuevo empieza en CREATED”,
“solo transiciones definidas” y la idempotencia de SPEC-002. Un primer evento en un estado
inalcanzable desde CREATED es un evento inválido de negocio, no un estado inicial alternativo.

**Alternativas consideradas**:

- Crear un pedido con el estado mapeado sin pasar por CREATED: contradice el estado inicial.
- Crear el pedido en CREATED y dejarlo aunque el evento pida un estado inválido: el pedido quedaría
  creado con una respuesta de error y sin el estado solicitado, con semántica ambigua.
- Crear el pedido con el estado solicitado solo cuando el primer evento no es CREATED: crea dos
  reglas de inicialización y complica las pruebas.

### D6 — Historial append-only, actores y backfill

**Decisión**: `order_status_history` registra `order_id`, `from_status`, `to_status`, `changed_by`,
`changed_by_type` (`system` o `user`), `channel`, `event_id`, `idempotency_key`, `catalog_version`,
`reason`, `metadata` y `occurred_at`. El historial es inmutable: la API no ofrece edición ni borrado
y un trigger de PostgreSQL impide `UPDATE`/`DELETE`. La creación del pedido genera una entrada con
`from_status` nulo y `to_status = CREATED`.

La migración backfillea un registro inicial por cada pedido existente de SPEC-002, con
`changed_by = system`, el canal del pedido, la versión 1 y el timestamp disponible del pedido. El
backfill no inventa transiciones intermedias que no se observaron.

**Razón**: el historial es evidencia de auditoría. El trigger es la última línea de defensa contra
una operación accidental o un endpoint futuro que intente corregir una fila.

### D7 — Roles, actores y autenticación de transiciones

**Decisión**: las llamadas de servicio usan el token interno por tenant ya introducido en SPEC-002.
Las transiciones iniciadas por una persona llegan desde el backend autenticado del Panel Usuario;
el endpoint interno recibe un actor `{type, id}` y Medusa valida el rol contra `panel_user`:

- `admin` y `write` pueden iniciar transiciones;
- `read` solo puede consultar catálogo e historial y recibe `403 FORBIDDEN` ante una transición;
- el sistema de ingesta registra `changed_by_type = system`, sin rol de usuario.

El control plane usa `platform_admin` para las lecturas/escrituras administrativas de catálogo. La
autenticación de sesiones del Panel Usuario y el BFF que presenta el actor son responsabilidad de
SPEC-006; Medusa no confía en el rol enviado por el usuario final, lo busca en `panel_user`.

**Razón**: la regla de roles es de negocio y debe aplicarse en el OMS. El BFF autentica la sesión y
Medusa verifica que el actor exista y tenga el rol permitido.

**Alternativas consideradas**:

- Aceptar el rol en el body: un cliente podría declararse `admin`. Se rechaza.
- Delegar toda la autorización al Panel Usuario: el OMS quedaría sin control de la regra de
  transición.

### D8 — Administración del catálogo y provisioning

**Decisión**: `POST /admin/tenants` acepta un bloque opcional `order_states` con estados custom
para la versión inicial del tenant. El control plane valida y persiste el request en
`provisioning_attempts.request_snapshot`; el worker agrega el paso `order_state_catalog` después de
`medusa_bootstrap` y antes de la activación. El paso crea la versión custom en el Medusa del tenant
usando una clave de idempotencia derivada del intento.

Después del alta, `GET/POST /admin/tenants/{tenant_id}/order-states` permiten consultar el catálogo
vigente y crear una versión nueva. La API administrativa resuelve la instancia y el token interno
del tenant y llama a la API interna de Medusa.

**Razón**: el estado custom puede definirse en el alta o modificarse después, como pide el spec. No
se generan archivos de código por tenant; la versión custom es una migración de datos del catálogo
que vive en la base del tenant.

### D9 — Mapeo n8n versionado y `mapping_version`

**Decisión**: el `status_map` del `ChannelSourceProfile` y su `profile_version` constituyen la
tabla de mapeo del canal. El `N8nAdapter` parametriza la tabla en las plantillas (en lugar de la
constante hardcodeada) y el nodo de normalización emite `mapping_version`. Medusa persiste
`mapping_version` junto con `raw_status` y `canonical_status`.

El perfil de prueba actual (`test-v1`) se mantiene para el corte de SPEC-003; los perfiles reales de
los partners se definen en SPEC-007. Un `raw_status` desconocido sigue el comportamiento de
SPEC-002 (`mapping_missing = true`, conserva último estado y alerta) y no agrega una transición de
estado.

**Razón**: el mapeo pertenece a n8n según la Constitución; versionarlo permite saber con qué tabla
se interpretó un estado y cambiar un perfil sin reescribir el historial existente.

### D10 — Errores, contratos y superficies de API

**Decisión**: Medusa expone:

- `GET /internal/order-states` y `POST /internal/order-states` (catálogo y nueva versión);
- `GET /internal/orders/{id}/status-history`;
- `POST /internal/orders/{id}/transitions`;
- la actualización de `POST /internal/orders` con `mapping_version` y validación de transición.

La API administrativa expone `GET/POST /admin/tenants/{tenant_id}/order-states`; el catálogo
incluye versión activa, definiciones y aristas. Los errores de dominio usan códigos en inglés:
`INVALID_STATE_TRANSITION`, `INVALID_STATE_CATALOG`, `STATE_REPLACEMENT_NOT_ALLOWED`,
`STATE_KEY_CONFLICT`, `STATE_CATALOG_VERSION_CONFLICT`, `STATE_NOT_FOUND` y `FORBIDDEN`.

La consulta de historial satisface el contrato `GET /orders/{id}/status-history` de la fuente como
`GET /internal/orders/{id}/status-history` en el prefijo interno del runtime. El contrato HTTP se
documenta en `contracts/` y las reglas de catálogo en un documento complementario.

### D11 — Migración, backfill, rollback y suspensión

**Decisión**: la migración de Medusa `Migration20260101000002.ts` crea las tablas de catálogo,
transiciones e historial, siembra la versión 1, agrega los campos a `order`, backfillea los pedidos
existentes y crea el trigger de inmutabilidad. Es idempotente y no destruye datos. El rollback de
provisioning borra la base del tenant, con lo que el catálogo y el historial desaparecen junto con
ella; un tenant activo conserva su historial. La suspensión de SPEC-008 no borra catálogo ni
historial.

### D12 — Estrategia de pruebas y rendimiento

**Decisión**: se agregan pruebas unitarias de validación de catálogo y grafo, pruebas de contrato de
ambas APIs, pruebas de integración PostgreSQL de migración/backfill/trigger/concurrencia, pruebas
Node del servicio TypeScript de transiciones, pruebas Python de la API administrativa y una prueba
del nodo n8n con `mapping_version`, además de la regresión de SPEC-002. Las pruebas con container
son condicionales al daemon de Docker; las de migración se pueden ejecutar contra PostgreSQL 16 en
un contenedor. Los objetivos de la spec se verifican con SC-001..SC-010.

## Riesgos y mitigaciones

- **Primer evento no navegable**: un primer evento `READY` desde `CREATED` se rechaza por transición
  inválida. Mitigación: documentar y testear; el operador puede ajustar el flujo o el canal debe
  enviar un estado inicial alcanzable.
- **Reemplazos que rompen invariantes**: se prohíben `CREATED`, `CANCELLED` y `FAILED` como
  reemplazo; la API
  devuelve `STATE_REPLACEMENT_NOT_ALLOWED`.
- **Backfill incompleto**: la migración verifica que cada pedido tenga versión 1; los pedidos sin
  historial generan una entrada inicial, no transiciones inventadas.
- **Concurrencia**: el row lock y los índices únicos de historial evitan estados divergentes.
- **Autorización**: el rol se consulta en `panel_user` y no se confía en el body.
- **Cambio de catálogo con pedidos en vuelo**: el pedido toma su versión al crear; los eventos
  posteriores usan esa versión.
- **Mapeo de partner**: los perfiles reales se completan en SPEC-007; el mecanismo queda probado
  con el perfil de prueba.

## Fuentes

- [SPEC-003 — Gestión de estados del pedido](../../SPECS.md)
- [Constitución del proyecto](../../.specify/memory/constitution.md)
- [Documento Técnico](../../docs/TECHNICAL_DOCUMENT.md)
- [Especificación de Gestión de estados](spec.md)
- Medusa 2.x: Order module y migraciones de MikroORM; el detalle de implementación se valida en los
  contratos y pruebas del repositorio.
- PostgreSQL 16: triggers, transacciones, `SELECT ... FOR UPDATE` e índices únicos parciales.
