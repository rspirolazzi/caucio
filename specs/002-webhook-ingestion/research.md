# Investigación (Fase 0) — Ingesta de webhooks de pedidos

**Fecha**: 2026-12-23  
**Spec**: [spec.md](spec.md)  
**Plan**: [plan.md](plan.md)

## Contexto

SPEC-001 dejó creada la base multi-tenant: un proyecto y una base de datos Medusa por tenant, un
source y endpoint de Convoy, workflows plantilla clonados por canal, una migración de
estados canónicos y las referencias cruzadas. También dejó adaptadores y plantillas mínimas.

Esta funcionalidad completa el camino de datos: webhook del canal, validación y deduplicación en
Convoy, normalización en n8n y persistencia en Medusa. La implementación actual todavía tiene
brechas que este plan debe cerrar:

- el `ConvoyAdapter` crea un único endpoint por tenant y no le asigna URL de destino;
- las plantillas de n8n usan una ruta de webhook fija, no validan el tenant y no llaman a Medusa;
- la migración de Medusa no tiene `external_order_id` ni la unicidad `(channel, external_order_id)`;
- no existe una API interna de Medusa para hacer upsert de pedidos normalizados;
- las plantillas de n8n no tienen el canal de retorno hacia Medusa ni una credencial por tenant;
- no existe una ruta pública estable `/webhooks/{tenant_slug}/{channel}` delante del source de
  Convoy;
- no hay una operación de administración para configurar el secreto HMAC de un canal ni una lectura
  de métricas de entrega para el Panel Admin.

Las decisiones de esta fase parten de la [spec.md](spec.md) clarificada, la
[Constitución](../../.specify/memory/constitution.md), el
[Documento Técnico](../../docs/TECHNICAL_DOCUMENT.md) y la documentación pública de Convoy. No quedan
decisiones abiertas de aclaración en la especificación.

## Decisiones

### D1 — URL pública estable y alias de ingreso

**Decisión**: la URL pública que se configura en el canal será
`https://webhooks.{platform_domain}/webhooks/{tenant_slug}/{channel}`. Esa ruta se publica en
Traefik mediante el file provider y se reescribe a la URL del source HTTP generado por Convoy para
ese tenant y canal. Traefik no valida firma, no deduplica ni normaliza: solo reenvía el request
crudo, con método, headers y cuerpo, al source de Convoy. Convoy sigue siendo el punto de ingreso
que valida la firma, deduplica y enruta.

**Razón**: Convoy genera la URL de sus sources HTTP y la API de creación de source no permite
personalizarla (ver [Sources](https://www.getconvoy.io/docs/product-manual/sources.md) y
[Create a source](https://www.getconvoy.io/docs/api-reference/sources/create-a-source.md)). La
especificación exige una URL estable con slug y canal. Traefik ya es el borde de la plataforma según
el Documento Técnico y su file provider permite publicar la ruta por tenant/canal sin agregar una
aplicación de negocio en el camino de datos. La ruta es un alias de ruteo, no un segundo gateway.

**Alternativas consideradas**:

- Exponer directamente la URL generada por Convoy: no cumple el contrato de URL con slug/canal y
  expone una URL opaca que no se puede describir al operador.
- Crear un microservicio de ingreso propio delante de Convoy: duplicaría el gateway, agregaría un
  nuevo runtime y concentraría tráfico de todos los tenants en un componente de la aplicación; se
  descarta.
- Usar la ruta de n8n como URL pública: el canal dejaría de pasar por Convoy y se perderían la
  validación de firma, la deduplicación de ingreso y los reintentos que exige la arquitectura.
- Editar Convoy para aceptar paths personalizados: agrega una dependencia no soportada y complica
  upgrades; no se adopta.

**Consecuencia**: la URL del source de Convoy se guarda junto al tenant y el canal. El worker de
provisioning/ingesta escribe una configuración dinámica de Traefik por tenant/canal. La ruta se
publica solo cuando el source tiene su verificación configurada; se elimina en rollback o baja
controlada. El host y el directorio dinámico son configuración de plataforma. El detalle del
contrato está en [contracts/webhook-ingress.md](contracts/webhook-ingress.md).

### D2 — Topología de Convoy: proyecto, source, endpoint y suscripción

> **Revisada el 2026-12-24** (Constitución 2.0.0): hay un solo proyecto para todos los tenants y no se guarda
> su API key, porque Convoy sin licencia admite 2 proyectos. El límite de aislamiento pasa a ser el source
> y el endpoint de cada tenant/canal. Lo que sigue es la decisión original.

**Decisión**: cada tenant tiene un proyecto de Convoy de tipo `incoming` con su API key de
proyecto. Dentro del proyecto se crea un source por canal seleccionado, un endpoint por tenant y
canal que apunta al webhook de n8n de ese canal, y una suscripción source→endpoint por canal. El
`owner_id` de cada endpoint es el `tenant_id`. El endpoint de destino se crea con URL HTTPS de n8n
y su propio secreto de firma saliente. La API key personal de Convoy se usa solo para operaciones de
organización (crear/buscar proyectos); las operaciones del proyecto usan la API key del proyecto.

**Razón**: el proyecto por tenant es el límite de aislamiento de Convoy. Un endpoint por canal es
necesario porque cada canal tiene su propio workflow de n8n con su propia ruta y su propia
configuración de mapeo; el endpoint de Convoy debe apuntar a esa ruta concreta. El `owner_id`
mantiene la agrupación lógica y el ruteo por tenant que exige la spec. La API pública permite crear
endpoints con URL y secreto, y las suscripciones pueden sobrescribir la política de reintentos
([Create a project](https://www.getconvoy.io/docs/api-reference/projects/create-a-project.md),
[Create an endpoint](https://www.getconvoy.io/docs/api-reference/endpoints/create-an-endpoint.md)).

**Alternativas consideradas**:

- Un endpoint por tenant para todos los canales: no permite apuntar cada canal al workflow de n8n
  correcto sin un router adicional; fue el modelo inicial de SPEC-001 y se refina en este plan.
- Un endpoint compartido global: debilita el aislamiento por proyecto y el ruteo por `owner_id`.
- Un proyecto de Convoy global con etiquetas: contradice el principio de aislamiento por cliente.
- Un source por tenant con `provider` configurado para todos los canales: impide tener verificación
  y claves de idempotencia distintas por canal.

**Consecuencia**: SPEC-001 debe adaptar la creación de endpoints de "uno por tenant" a "uno por
tenant/canal". El `ConvoyAdapter` conserva la API key de proyecto en el gestor de secretos y las
referencias de proyecto/endpoint/source en `tenant_resources` y en la configuración de fuentes. La
suscripción configura la política de reintentos del canal. El detalle está en
[contracts/convoy-n8n-config.md](contracts/convoy-n8n-config.md).

### D3 — Firma, deduplicación y reintentos en Convoy

**Decisión**: la validación de firma se configura en el source HTTP de Convoy con el verificador
HMAC del canal (header, hash y encoding definidos por el perfil del canal). El secreto HMAC es un
secreto por tenant/canal; no se guarda en la base de plataforma ni en la definición del workflow.
Convoy calcula la clave de idempotencia a partir de las ubicaciones configuradas para el canal (por
ejemplo `request.body.event_id`) y deduplica dentro del proyecto. La política por defecto del
proyecto es `strategy.type=exponential`, `duration=30`, `retry_count=5`; la suscripción de cada
canal puede sobrescribirla. `retry_count` incluye el intento inicial, por lo que cinco intentos
corresponden a un intento inicial y cuatro reintentos.

**Razón**: Convoy es el gateway de ingesta y ya implementa firma HMAC, idempotencia por source y
reintentos exponenciales con jitter
([Signatures](https://www.getconvoy.io/docs/product-manual/signatures.md),
[Idempotency](https://www.getconvoy.io/docs/product-manual/idempotency.md),
[Retry Schedule](https://www.getconvoy.io/docs/glossary/retry-schedule.md)). La spec clarifica que
la firma se valida antes de encolar y que el pedido se actualiza sin duplicarse; hacerlo en Convoy
evita que un evento no autenticado llegue a n8n o Medusa.

**Alternativas consideradas**:

- Validar la firma en n8n: el payload no autenticado ya habría entrado a la automatización del
  tenant; no cumple la clarificación.
- Validar la firma en ambos: agrega latencia y complejidad sin una ventaja de seguridad.
- Configurar los reintentos por endpoint: la API de Convoy documenta la política por proyecto y
  permite override por suscripción; se usa la suscripción por canal.
- Deduplicar solo por la unicidad del pedido: la unicidad evita pedidos duplicados, pero no evita
  entregas duplicadas ni reintentos innecesarios; Convoy debe deduplicar en el ingreso.

**Consecuencia**: el perfil de canal debe declarar la ubicación del `event_id` y el verificador
HMAC. Los canales sin ese perfil no se habilitan para ingesta productiva. Los reintentos de Convoy
se activan solo si n8n devuelve un error; el workflow de n8n no debe responder 2xx si Medusa no
persistió el pedido.

### D4 — n8n: proyecto, workflow y normalización

> **Revisada el 2026-12-24** (Constitución 2.0.0): sin proyecto de n8n por tenant, porque la edición Community no los
> ofrece. El resto de la decisión sigue vigente.

**Decisión**: cada tenant mantiene un proyecto de n8n. Por cada canal seleccionado se clona una
plantilla versionada en un workflow propio. La ruta del webhook del workflow es
`/webhooks/{tenant_slug}/{channel}`. Un primer nodo de código valida que el path y los parámetros de
ruta coincidan con el `tenant_slug` y el `channel` inyectados en el workflow; si no coinciden,
responde 403 y no llama a Medusa. Un segundo nodo verifica la firma de Convoy si el endpoint tiene
secreto. Luego normaliza el payload al modelo común, marca `mapping_missing` cuando no encuentra un
estado nativo y llama a la API interna de Medusa. El workflow responde usando un nodo de respuesta
explícito: 2xx si Medusa persistió, 4xx para un payload inválido y 5xx para una falla transitoria,
de modo que Convoy reintente.

**Razón**: cumple la propiedad exclusiva de la orquestación: los workflows son plantillas del
operador y el cliente no los edita. La normalización es sin estado y no decide el estado final;
Medusa es la fuente de verdad. La validación de path es la defensa en profundidad que exige la spec
además del ruteo de Convoy. La respuesta de error es necesaria para que los reintentos de Convoy
tengan efecto sobre fallas de Medusa.

**Alternativas consideradas**:

- Un único workflow por tenant que reciba todos los canales: no puede tener el mapeo y la ruta
  propios de cada canal; agrega un router y difumina la versión por canal.
- Responder 2xx apenas se recibe el webhook (modo `onReceived`) y procesar después: Convoy no
  detecta fallas de Medusa y no reintenta; el pedido puede perderse.
- Dejar que n8n decida el estado final: contradice la Constitución y SPEC-003.
- Guardar el mapping de estados en la base de plataforma: el mapeo es parte de la plantilla
  versionada del canal y debe operar dentro del tenant.

**Consecuencia**: las plantillas de n8n incorporan placeholders para la ruta, el slug, el canal, la
URL de Medusa y la credencial; el `N8nAdapter` los sustituye al clonar y calcula la versión de
plantilla que queda en `tenant_resources.metadata`. La credencial de Medusa se crea por tenant. El
contenido de negocio del mapeo de cada canal pertenece a SPEC-007; esta funcionalidad entrega el
mecanismo de plantilla y el pipeline. El detalle está en
[contracts/convoy-n8n-config.md](contracts/convoy-n8n-config.md).

### D5 — Medusa: API interna de pedidos y unicidad

**Decisión**: el runtime de Medusa expone `POST /internal/orders` con autenticación por token
interno del tenant. La operación hace upsert por `(channel, external_order_id)` dentro de la base
del tenant. La unicidad se garantiza con una restricción única en la base y un `INSERT ... ON
CONFLICT`; el intento de actualizar un pedido existente no crea otro. La migración agrega
`external_order_id` y la restricción, y conserva las columnas de estado canónico, `raw_status` y
`channel` ya creadas por SPEC-001. La API recibe el estado canónico mapeado por n8n; si el mapeo
falta, `status` viaja nulo y la API aplica `CREATED` solo si el pedido es nuevo, conserva el último
estado válido si ya existe y registra una alerta de mapeo faltante en la base del tenant.

**Razón**: la Constitución exige la idempotencia atómica en la base del OMS, no en el orquestador.
La combinación `(channel, external_order_id)` es la identidad; el mismo `external_order_id` en otro
canal es un pedido distinto. El upsert permite las actualizaciones de estado y la convivencia de
reintentos sin duplicar. La decisión de estados y los estados custom siguen siendo de SPEC-003. La
API interna es el único camino de escritura del pipeline de ingesta; el Medusa Admin y el Panel
Usuario no se modifican en esta funcionalidad.

**Alternativas consideradas**:

- Crear un pedido nuevo siempre y rechazar duplicados: impediría las actualizaciones de estado que
  llegan por webhooks.
- Resolver la idempotencia solo en n8n: no resiste concurrencia ni reintentos de Convoy; viola el
  principio de idempotencia en base de datos.
- Usar una tabla de pedidos separada de Medusa: contradice la verdad única del OMS.
- Persistir el pedido crudo y normalizar en reportes: aleja la normalización del OMS y duplica
  responsabilidades.

**Consecuencia**: se agrega una migración de Medusa y un módulo/servicio de ingesta dentro del
runtime. La API se prueba con contratos y con una base Medusa real en integración. La alerta de
mapeo se guarda en el tenant, junto al pedido, y se expone por una lectura interna; el Panel Admin
la consulta a través del control plane. El detalle está en
[contracts/medusa-order-ingestion.openapi.yaml](contracts/medusa-order-ingestion.openapi.yaml) y
[data-model.md](data-model.md).

### D6 — Configuración de fuentes y secretos

**Decisión**: los datos de verificación, idempotencia y reintento de cada canal se describen en un
perfil de canal (`ChannelSourceProfile`) mantenido por SPEC-007. Un perfil contiene el header,
hash y encoding del HMAC, las ubicaciones del `event_id`, la política de reintentos y la plantilla
de n8n. Para esta funcionalidad se usa un perfil de prueba con el mismo contrato; los perfiles
reales de los seis canales se incorporan con SPEC-007. El secreto HMAC de cada tenant/canal se
guarda en el gestor de secretos y se referencia en `channel_source_configs`. La configuración se
aplica mediante una operación administrativa de backend; la UI del Panel Admin (SPEC-005) queda
fuera. El source se crea en estado pendiente y no se publica la ruta pública hasta que la
verificación esté configurada. También se generan/permanecen en el gestor de secretos
el secreto del endpoint de Convoy y el token interno de Medusa por tenant.

**Razón**: la firma HMAC y la idempotencia son propiedades del canal, no del tenant; el secreto y
la referencia son del tenant/canal. La Constitución exige que los secretos vivan en el gestor de
secretos y que el Panel Admin solo guarde referencias. La carga de credenciales desde la UI está
fuera de esta spec, pero la ingesta productiva necesita una operación de backend que permita
configurarla y probarla.

**Alternativas consideradas**:

- Exigir el secreto durante el alta: contradice SPEC-001, donde los canales pueden quedar sin
  credenciales.
- Crear el source con un verificador HMAC generado por la plataforma: el canal no conoce ese
  secreto y no podrá firmar; no sirve.
- Publicar el source sin verificación: permitiría eventos no autenticados; no cumple la spec.
- Incluir la UI de credenciales en esta funcionalidad: pertenece a SPEC-005 y ampliaría el alcance.

**Consecuencia**: `channel_source_configs` registra el perfil, el secreto referenciado, el source,
la URL pública, la ruta y el estado. La API administrativa de configuración de source queda
disponible para el Panel Admin y para las pruebas; no incluye interfaz. El secreto nunca se
devuelve en respuestas ni se registra.

### D7 — Observabilidad, métricas y alertas

**Decisión**: las métricas de ingesta (`received`, `delivered`, `failed`, `retried`) y el detalle de
entregas se leen de Convoy (eventos, event deliveries y delivery attempts), usando la API key del
proyecto del tenant. El control plane expone endpoints de lectura administrativos por tenant y
canal; no se duplica el historial de entregas en una tabla propia. Las alertas de mapeo faltante
viven en la base Medusa del tenant y se leen a través de la API interna del tenant. El Panel Admin
(SPEC-005) consume estas lecturas; su UI no se implementa aquí.

**Razón**: Convoy ya es la fuente de verdad de la recepción, entrega y reintentos; duplicarla
agregaría consistencia eventual y almacenamiento. Las alertas de mapeo son datos del pedido del
tenant y deben permanecer en su OMS aislado; el control plane las consulta con el token interno del
tenant. Esta separación mantiene a Medusa como fuente de verdad del pedido y a Convoy como fuente
de verdad de la entrega.

**Alternativas consideradas**:

- Crear una tabla de eventos de webhook en la base de plataforma: duplica el historial de Convoy,
  agrega PII y necesita reconciliación.
- Guardar las alertas en la base de plataforma: saca datos del tenant de su OMS y complica la
  reclamación de aislamiento.
- Exponer Métricas solo por Prometheus: el Panel Admin necesita detalle por tenant/canal; Prometheus
  no reemplaza la consulta de eventos fallidos por tenant.
- Implementar el panel en esta funcionalidad: fuera de alcance.

**Consecuencia**: se agrega un lector de Convoy en el control plane y endpoints de lectura para
métricas/entregas; se agrega una lectura interna de alertas en Medusa. Los count se definen en
[data-model.md](data-model.md). La retención de eventos y alertas queda sujeta a las políticas de
Convoy y de la base del tenant; las trazas de administración no incluyen secretos.

### D8 — Ciclo de vida de las rutas de ingreso

**Decisión**: el administrador de rutas (`TraefikRouteWriter`) es el único que escribe las rutas
dinámicas de `/webhooks/{tenant_slug}/{channel}`. La ruta se crea cuando el source existe y la
verificación y la URL pública están configuradas; se actualiza si cambia el source; se elimina al
hacer rollback del provisioning o al desactivar el tenant/canal. Los archivos se escriben de forma
atómica en el directorio del file provider y el worker es el único proceso que los modifica.

**Razón**: la ruta es la materialización de un source de Convoy; su ciclo de vida debe acompañar el
del recurso tenant. Que el worker sea el único escritor evita carreras y permite que el archivo
sea reconstruible desde la base de control. La escritura atómica evita que Traefik lea un archivo a
medias.

**Alternativas consideradas**:

- Configurar la ruta manualmente por tenant: no es reproducible ni escalable.
- Publicar la ruta desde la API: la API no tiene el socket ni el volumen de Traefik; agrega
  privilegios y acoplamiento.
- Guardar las rutas en la base de Convoy: no existe esa capacidad en la API de sources; la URL es
  generada.

**Consecuencia**: el worker monta el volumen de configuración dinámica de Traefik. La ruta se
reconstruye en el arranque desde `channel_source_configs`. El rollback y la suspensión usan el
mismo administrador. El detalle de la configuración está en
[contracts/webhook-ingress.md](contracts/webhook-ingress.md).

### D9 — Estrategia de pruebas

**Decisión**: se prueban por separado los contratos de Convoy, n8n y Medusa con `respx`; la
idempotencia y los estados de la base de Medusa con pruebas de integración sobre PostgreSQL; la
generación de rutas, la lectura de métricas y la API de alertas con pruebas de contrato; y el
pipeline completo con adaptadores falsos y, cuando el entorno lo permite, con Convoy/n8n/Medusa
locales en Compose. Las pruebas de firmas HMAC, deduplicación y reintentos usan el perfil de prueba
y no credenciales reales.

**Razón**: no hay credenciales de partners. Los tests de contrato detectan respuestas
incompatibles de Convoy/n8n; las pruebas de DB verifican la unicidad que es la garantía última; las
pruebas de integración verifican la costura entre componentes. La prueba local real es un smoke
test opcional para no volver frágil el CI.

**Alternativas consideradas**:

- Solo pruebas unitarias: no detectan el contrato de Convoy/n8n ni la unicidad real.
- Levantar todos los servicios reales en cada prueba: lento y frágil.
- Probar solo con fakes: no detecta el comportamiento de la base Medusa ni las rutas Traefik.

**Consecuencia**: las pruebas de integración usan testcontainers para PostgreSQL (y Redis si el
flujo lo requiere) y un fixture de Convoy/n8n con `respx`; la prueba de humo real se documenta en
el quickstart. El plan detalla la estructura de tests en la Fase de tareas.

### D10 — Cambios necesarios en SPEC-001

**Decisión**: esta funcionalidad requiere refinar el provisioning existente en cinco puntos:

1. Crear un endpoint de Convoy por tenant/canal en lugar de uno por tenant; su URL es el webhook
   de n8n del canal y su `owner_id` es el tenant.
2. Crear un proyecto de Convoy `incoming` compartido y usar siempre la API key personal de la
   plataforma.
3. Generar y guardar los secretos de verificación de source, endpoint de Convoy y token interno de
   Medusa por tenant/canal.
4. Crear la credencial de n8n para el token interno de Medusa y parametrizar el workflow con la
   ruta, el slug, el canal y la URL de Medusa.
5. Reconciliar los tenants activos creados antes de esta funcionalidad: endpoints por canal,
   workflows parametrizados, credenciales, source configs y rutas.

**Razón**: sin estos cambios el pipeline no puede validar firma, autenticar la escritura en Medusa
ni enrutar cada canal a su workflow. Se mantiene la idempotencia de los adaptadores y la
compatibilidad con los recursos existentes.

**Alternativas consideradas**:

- Crear un pipeline paralelo que ignore los recursos de SPEC-001: duplica Configuraciones y rompe
  la trazabilidad de tenants existentes.
- Exigir un re-provisioning manual de todos los tenants: no es operable y pierde el historial.
- Mantener el endpoint único por tenant y enrutar en n8n por algún header: agrega un router y
  debilita la validación por canal.

**Consecuencia**: la implementación de SPEC-002 toca el orquestador y los adaptadores de SPEC-001
de forma compatible; los recursos nuevos se registran con claves que no colisionan y la
reconciliación es idempotente.

### D11 — Rendimiento, escala y límites

**Decisión**: la expectativa funcional es que el 99% de los webhooks válidos reciba confirmación de
Convoy en menos de 2 segundos; el procesamiento de n8n y Medusa puede ser posterior y se recupera
por reintentos. El MVP mantiene el objetivo de 5 tenants y 6 canales. No se fija un throughput
contractual por tenant en esta especificación; los límites de tamaño de payload, concurrencia de
n8n y retención de trazas se configuran en la plataforma y se validan en el plan de pruebas.

**Razón**: coincide con SC-009 y la arquitectura de Convoy; fijar un throughput sin datos de
tráfico de partners sería una invención. La capacidad de Convoy y de n8n se mide en operación.

**Alternativas consideradas**:

- Fijar un número de pedidos por minuto sin tráfico conocido: crea una promesa no verificable.
- Bloquear el request del canal hasta que Medusa persista: aumenta la latencia y reduce la
  disponibilidad percibida; Convoy ya desacopla.
- Replicar todo en la base de plataforma para escalar: contradice la verdad del OMS y agrega
  consistencia.

**Consecuencia**: las métricas de latencia y reintentos se observan en Convoy; los límites se
documentan en el quickstart y se ajustan en la implementación sin cambiar el contrato funcional.

### D12 — Seguridad y privacidad

**Decisión**: la URL pública no es un secreto; la autenticidad se garantiza con la firma del canal
en Convoy. Los secretos de canal, los tokens internos de Medusa, los secretos de endpoint y las API
keys de proyecto viven en el gestor de secretos y nunca en el código, la base de plataforma en
texto plano, los logs ni las respuestas. Los logs incluyen tenant/canal/event_id/correlation_id pero
no cuerpos completos con datos personales. La firma de Convoy hacia n8n y el token interno de
Medusa protegen los saltos internos. Se debe cumplir la política de retención de payloads y trazas
de la plataforma.

**Razón**: cumple los principios VII y VIII de la Constitución y la clarificación de validación de
firma en el ingreso. La URL con slug no debe usarse como mecanismo de autenticación.

**Alternativas consideradas**:

- Considerar el slug/canal como autenticación: cualquiera que conozca la URL podría enviar
  eventos; no cumple la spec.
- Registrar el payload completo para depuración: expone PII en logs y agrava el impacto de una
  brecha.
- Usar un token interno global para todos los Medusa: un workflow de un tenant podría alcanzar a
  otro si conoce la URL; se prefiere un token por tenant.

**Consecuencia**: los adaptadores aceptan referencias de secreto, no valores, en las estructuras
públicas. Las pruebas validan que las respuestas y logs no contienen secretos. La rotación de
secretos de canal y de endpoint se realiza en el gestor y se re-aplica al source/endpoint.

## Riesgos y mitigaciones

| Riesgo | Mitigación |
|---|---|
| La API de Convoy genera la URL del source y no permite personalizarla. | Se usa el alias de Traefik con path rewrite; la URL pública estable se mantiene. |
| Los tenants comparten el proyecto de Convoy y la instancia de n8n. | Lecturas filtradas por source/endpoint y bajas por nombre exacto, con pruebas de ambos. |
| Un endpoint por canal y una suscripción por canal aumentan la cantidad de objetos en Convoy. | Se mantienen los nombres derivados de slug/canal; el volumen es el de canales seleccionados. |
| La llamada de n8n a Medusa puede fallar y Convoy no enterarse si n8n responde 2xx antes de tiempo. | El workflow usa respuesta explícita y devuelve 5xx en fallos de Medusa; Convoy reintenta. |
| Los secretos de canal no están cargados en el MVP. | El source queda pendiente/deshabilitado sin ruta pública hasta configurar el secreto; la operación de backend permite cargarlo. |
| La reconciliación de tenants existentes duplica endpoints o credenciales. | Claves lógicas idempotentes, búsqueda por nombre/ID y ejecución repetible. |
| La base Medusa tiene estados custom o reglas de transición de SPEC-003. | La API de ingesta solo valida y persiste el estado mapeado; las transiciones se rigen por SPEC-003. |
| Las rutas de Traefik y la configuración de Convoy pueden divergir. | `channel_source_configs` es la fuente de control; el worker reconstruye/y reconcilia rutas al arrancar y en cada cambio. |
| No hay un throughput contractual definido. | Se observan latencias y reintentos en Convoy; se fija un límite operativo en la implementación y no se promete un SLA no medido. |

## Fuentes

- [SPECS.md](../../SPECS.md) — SPEC-002 y orden de ejecución.
- [Constitución](../../.specify/memory/constitution.md) — aislamiento, OMS, idempotencia, n8n,
  secretos e idioma.
- [Documento Técnico](../../docs/TECHNICAL_DOCUMENT.md) — topología, ingesta, proxy y observabilidad.
- [spec.md](spec.md) — requisitos y clarificaciones.
- [Convoy — Sources](https://www.getconvoy.io/docs/product-manual/sources.md).
- [Convoy — Create a source](https://www.getconvoy.io/docs/api-reference/sources/create-a-source.md).
- [Convoy — Create a project](https://www.getconvoy.io/docs/api-reference/projects/create-a-project.md).
- [Convoy — Create an endpoint](https://www.getconvoy.io/docs/api-reference/endpoints/create-an-endpoint.md).
- [Convoy — Idempotency](https://www.getconvoy.io/docs/product-manual/idempotency.md).
- [Convoy — Retry Schedule](https://www.getconvoy.io/docs/glossary/retry-schedule.md).
- [Convoy — Receive webhook events](https://www.getconvoy.io/docs/guides/receiving-webhook-example.md).
- Medusa 2.x `@medusajs/order` — modelo `Order` y relación con `order_item`/`order_summary` (inspección
  de la imagen `medusa-tenant:local` construida en SPEC-001).
