# Constitución — Plataforma Omnicanal de Pedidos Ecommerce LATAM

**Estado:** Vigente

## Principios rectores

### I. Aislamiento por cliente

Cada cliente (tenant) tiene su propia instancia de Medusa y su propia base de datos. Los estados
personalizados son configuración de esa instancia, no una tabla compartida. Ninguna consulta,
migración o workflow DEBE leer o escribir datos de otro tenant.

Convoy y n8n comparten un único proyecto entre todos los tenants, así que allí el aislamiento lo da la
plataforma y no el servicio. Por eso:

- Cada tenant y canal DEBE tener su propio source, endpoint, subscription y workflow, con sus propios
  secretos. Ningún secreto de canal, de endpoint ni token de Medusa se comparte entre tenants.
- Toda lectura de eventos y entregas DEBE filtrarse por el source o el endpoint del tenant. Un registro
  sin dueño identificable NO DEBE mostrarse a nadie.
- Suspender, dar de baja o deshacer el alta de un tenant DEBE afectar solo a sus objetos. El proyecto
  compartido NUNCA se elimina por la operación de un tenant.
- Las claves que abren el proyecto compartido son solo del operador. NO DEBEN entregarse a un tenant ni
  guardarse como secreto de un tenant.

**Razón:** el aislamiento limita el impacto de incidentes y cambios, permite suspender o migrar una
instancia sin afectar a otras y evita filtraciones de datos entre clientes.

### II. Compartir lo stateless/multi-tenant, aislar lo stateful

Convoy, n8n, Keygate, el Panel Admin y el frontend del Panel Usuario son globales. Solo el backend
de Medusa y su base de datos son por cliente. Esta división DEBE mantenerse; revertirla requiere una
enmienda a esta Constitución.

**Razón:** los servicios sin estado o multi-tenant se operan una sola vez y reducen el costo de
infraestructura, mientras que los datos de negocio permanecen aislados por cliente.

### III. La verdad del estado del pedido vive en el OMS (Medusa)

Medusa es la única fuente de verdad del estado del pedido; n8n nunca la reemplaza. n8n normaliza el
payload y envía la solicitud de alta o actualización, y el mapeo de estados nativos de cada canal
hacia los canónicos se hace en n8n. Medusa persiste, valida y expone el estado final.

**Razón:** una única fuente de verdad evita divergencias entre sistemas, simplifica la auditoría y
permite reconstruir la trazabilidad de cada pedido.

### IV. Idempotencia atómica en base de datos

La idempotencia se garantiza con un constraint único sobre `(channel, external_order_id)` en la
base de datos de Medusa, no en el orquestador. Convoy deduplica por `event_id` y reintenta con
backoff, pero la garantía última es de la base de datos.

**Razón:** los webhooks pueden llegar duplicados o en paralelo; la restricción en la base de datos
es la única forma de garantizar una única orden ante concurrencia.

### V. Propiedad exclusiva de la orquestación

Ningún cliente edita ni crea workflows en n8n: el operador es dueño absoluto de la orquestación.
Los workflows se gestionan como templates versionados y se clonan por tenant y canal en la
instancia compartida de n8n. El cliente no accede a n8n.

**Razón:** mantener la orquestación bajo control del operador asegura integraciones consistentes,
evita roturas por cambios no revisados y protege las credenciales de los canales.

### VI. Baja por impago = suspensión reversible

La baja por impago es una suspensión reversible, nunca un borrado de datos. Suspende la licencia en
Keygate, desactiva las subscriptions del tenant en Convoy, pausa sus workflows en n8n y bloquea el
acceso al Panel Usuario y al Medusa Admin del tenant. No se eliminan contenedores, bases de datos ni datos.
La reactivación revierte la suspensión sin reprovisionar.

**Razón:** el cliente puede regularizar su situación y retomar la operación; los datos deben
conservarse para cumplir obligaciones y evitar pérdidas irreversibles.

### VII. Idioma: código en inglés, documentación en español

Todo el código y los artefactos técnicos se escriben en inglés: variables, funciones, clases,
tablas, columnas, endpoints, ramas, commits, nombres de workflows, contenedores, variables de
entorno, mensajes de log, códigos de error y comentarios. La documentación funcional y de
arquitectura se escribe en español. Los textos visibles al usuario se mantienen en archivos de
traducción (`es-AR.json`, `es-CL.json`, etc.) desde el inicio; el código que los consume permanece
en inglés. El alcance completo está en la sección 2.1.

**Razón:** el inglés es el idioma común del código y de los partners técnicos; el español es el
idioma de negocio, documentación y usuarios finales. La separación con i18n desde el inicio evita
retrabajo al abrir nuevos mercados.

### VIII. Gestión de secretos (NO NEGOCIABLE)

Ningún secreto, contraseña, token, API key, credencial de base de datos o certificado puede existir
en el código fuente, en archivos de configuración versionados, en documentación, en tests, en
commits ni en capturas. Todos los secretos se inyectan por variables de entorno o por un gestor de
secretos. Los archivos `.env` no se versionan y cada servicio DEBE tener un `.env.example` con las
claves requeridas y valores placeholder no sensibles. Las reglas operativas completas están en la
sección 2.3.

**Razón:** una filtración de credenciales compromete a todos los tenants y a los canales externos;
la inyección y rotación controladas son requisitos de seguridad operativa.

## Restricciones de arquitectura, idioma, seguridad y entorno de desarrollo

### 2.1 Alcance del idioma

| Categoría | Idioma | Ejemplos |
|---|---|---|
| Código fuente | Inglés | variables, funciones, clases, módulos, tipos, tests |
| Esquema de base de datos | Inglés | tablas, columnas, constraints, índices, migraciones |
| API (rutas, payloads, errores) | Inglés | `/api/v1/orders`, `order_status`, `INVALID_SIGNATURE` |
| Configuración e infraestructura | Inglés | contenedores, variables de entorno, workflows n8n, slugs de tenant, objetos de Convoy |
| Logs y trazas | Inglés | mensajes estructurados, códigos de error |
| Commits y ramas | Inglés | `feat/tenant-provisioning`, `fix/webhook-dedupe` |
| Documentación funcional y de arquitectura | Español | Constitución, Documento Técnico, ADRs, runbooks, manuales |
| UI visible al usuario | Español (con i18n desde el día uno) | textos del Panel Admin y Panel Usuario |

Los strings visibles viven en archivos de traducción (`es-AR.json`, `es-CL.json`, etc.) desde el
inicio. El código que consume esos strings sigue en inglés; solo el contenido de los archivos de
traducción está en español.

### 2.2 Implicancia en el stack

- **Medusa**: nombres de entidades, campos y estados canónicos en inglés (`CREATED`,
  `IN_PREPARATION`, `READY`, `IN_TRANSIT`, `DELIVERED`, `CANCELLED`, `FAILED`). El label visible en
  español sale de i18n, no del valor en base de datos. Los estados custom se guardan con clave en
  inglés y label en español.
- **n8n**: nombres de workflows, nodos y variables en inglés (`ingest-pedidosya-order`,
  `normalize-order-payload`). Las descripciones visibles en el Panel Admin pueden estar en español,
  pero el identificador es en inglés.
- **Convoy**: nombres de proyecto, sources, endpoints y subscriptions en inglés, con el slug del tenant
  y el canal (`platform-ingestion`, `<slug>-pedidosya-source`, `<slug>-pedidosya-endpoint`).
- **Keygate**: nombres de planes y entitlements en inglés (`plan-starter`, `plan-pro`); las
  descripciones visibles pueden estar en español.
- **Expo (Panel Usuario)**: código y nombres de componentes en inglés; strings visibles vía i18n en
  español.

### 2.3 Gestión de secretos — reglas operativas

- **Nunca** en código, tests, documentación, commits ni capturas.
- **`.env` por servicio** para desarrollo local. **`.env.example`** obligatorio en el repo con todas
  las claves requeridas y valores placeholder (`CHANGE_ME`, `your-api-key-here`, etc.).
- **`.gitignore`** DEBE incluir `.env`, `.env.*`, `*.pem`, `*.key`, `secrets/` y `credentials/`.
  Solo se versiona `.env.example`.
- **Producción**: Docker secrets (MVP) o un gestor de secretos (Vault, Kubernetes Secrets) cuando
  se escale. El orquestador de provisioning inyecta los secretos por tenant en el contenedor de
  Medusa sin escribirlos en el código ni en la imagen.
- **Rotación**: los secretos de canales (Rappi, PedidosYa, etc.) y de infraestructura (DB, Redis,
  JWT) DEBEN poder rotarse sin redeploy de código.
- **Auditoría**: todo acceso a secretos en producción queda registrado.
- El Panel Admin nunca persiste secretos de tenant en su propia base de datos en texto plano; solo
  guarda referencias al gestor de secretos.

Jerarquía por entorno:

| Entorno | Mecanismo |
|---|---|
| Local / desarrollo | `.env` no versionado + `.env.example` versionado |
| Staging | Docker secrets o `.env` montado por el orquestador |
| Producción (MVP) | Docker secrets |
| Producción (escala) | Vault / Kubernetes Secrets |

### 2.4 Entorno de desarrollo y contenedores

- **Entorno virtual de Python**: cada proyecto Python DEBE generar y usar su propio entorno virtual
  `.venv` en la raíz del proyecto. No se permite un entorno global ni compartido entre proyectos. El
  directorio `.venv/` NO DEBE versionarse en git y DEBE figurar en `.gitignore`.
- **Contenedores Docker**: cada proyecto de la plataforma DEBE incluir las definiciones de
  contenedores Docker necesarias para levantarlo de forma reproducible en desarrollo y pruebas.
  La única excepción es la compilación de la APK (Android), que se ejecuta fuera de Docker.

**Razón:** los entornos virtuales y los contenedores reproducibles aíslan dependencias, reducen las
diferencias entre máquinas y hacen repetible el arranque y las pruebas. La compilación de la APK se
mantiene fuera de Docker como excepción explícita del proyecto.

## Alcance funcional del MVP

### 3.1 Visión

Plataforma multi-cliente que centraliza pedidos provenientes de canales de ecommerce y delivery
(PedidosYa, Rappi, Mercado Libre, Glovo, Uber Eats, Cabify) en una sola operación, con un panel de
administración para el operador de plataforma y un panel de usuario para cada cliente final.

El producto apunta al mercado hispanohablante de Argentina, Chile, Perú y Bolivia.

### 3.2 Paneles

#### Panel Admin (control plane, uso interno del operador)

- Alta, modificación y baja de clientes (tenants).
- Configuración de fuentes por cliente (credenciales, secrets, canales activos).
- Selección de workflows template por canal.
- Generación de usuarios del Panel Usuario (hasta 3 por organización).
- Visibilidad de estado de provisioning y salud de instancias.
- Baja por impago: **botón manual** (sin Stripe por ahora). Keygate se usa únicamente para
  generación y suspensión de licencias.
- Impersonation: **Fase 2** (fuera del MVP).

#### Panel Usuario (cliente final, Expo — Web + Android + iOS)

- Ve pedidos, clientes (compradores), detalle del pedido y estados.
- Puede administrar sus propios estados (custom) y preferencias de notificación.
- **No controla stock ni precios.**
- Roles: **admin, write, lectura**.
- Hasta 3 usuarios por organización.
- Notificaciones para el comerciante: **Expo (in-app) y/o email**.

### 3.3 Fuentes activas en el MVP

| Canal | Estado MVP | Tipo de integración | Nota |
|---|---|---|---|
| PedidosYa | Activo (sin credenciales aún → sandbox/mocks) | Webhook + API Partner | — |
| Rappi | Activo (sin credenciales aún) | Webhook order lifecycle | Onboarding no self-serve |
| Mercado Libre | Activo (sin credenciales aún) | API Órdenes/Envíos | OAuth en Fase 2 |
| Glovo | Activo (sin credenciales aún) | Webhook Partner API | — |
| Uber Eats | Activo (sin credenciales aún) | Webhook Marketplace | Requiere aprobación de Uber |
| Cabify | Activo si se confirma que expone pedidos/journeys | Webhook Journey States | Uso logístico, no e-commerce clásico |
| CSV | **Fuera de MVP** | — | Se evalúa en Fase 2 |
| Mercado Pago | **Fuera de MVP** como fuente independiente | — | Se evalúa en Fase 2 |

Todas las fuentes arrancan sin credenciales reales. El desarrollo del MVP se hace con sandbox,
mocks y payloads de ejemplo hasta obtener las credenciales de cada partner.

### 3.4 Estados canónicos

Los 5 estados base más los transversales se definen en la **migración de Medusa**:

1. **CREATED** — Creado
2. **IN_PREPARATION** — En preparación
3. **READY** — Listo / Preparado
4. **IN_TRANSIT** — En viaje / Enviado
5. **DELIVERED** — Entregado

Transversales: **CANCELLED**, **FAILED**.

Cada cliente puede agregar o quitar estados custom **también desde migración**. Medusa guarda
`status` canónico + `raw_status` + `channel`. El mapeo de estados nativos de cada canal hacia los
canónicos se hace en n8n.

### 3.5 Reportes iniciales

#### Panel Admin (operador)

1. **Clientes activos / suspendidos por período** (altas, bajas, churn).
2. **Volumen de pedidos por cliente y canal** (comparativa entre tenants).
3. **Salud de ingesta**: webhooks recibidos, fallidos, reintentos y latencia por canal y por
   tenant.
4. **Consumo por tenant**: uso de workflows, ejecuciones n8n, almacenamiento y llamadas a APIs
   externas (para facturación/capacidad).
5. **Estado de provisioning**: instancias creadas, fallidas, tiempo de alta.

#### Panel Usuario (cliente final)

1. **Pedidos por estado** (embudo: creado → preparación → listo → viaje → entregado) en el período
   seleccionado.
2. **Pedidos por canal de origen** (cuánto viene de Rappi, PedidosYa, ML, etc.).
3. **Tiempos promedio por etapa** (cuánto tarda en prepararse, en enviarse, en entregarse).
4. **Tasa de cancelación / fallidos** por canal y por período.
5. **Historial de pedidos con trazabilidad de cambios de estado** (quién, cuándo, desde qué canal).

Los reportes se actualizan en **tiempo real** (WebSocket) cuando el dato lo permite; los agregados
históricos pueden resolverse por consulta bajo demanda.

### 3.6 Notificaciones

#### Consumidor final (quien compró)

- **Canales**: WebSocket/Inbox (tiempo real), SMS, email y Telegram.
- **Configuración**: la hace el cliente comerciante desde su Panel Usuario, cargando sus propias
  credenciales de proveedor (Twilio, proveedor WS, bot de Telegram, SMTP).
- **Telegram** es gratuito y se usa como canal de pruebas en desarrollo.
- Las preferencias de canal y evento son por usuario final.

#### Comerciante (usuario del Panel)

- **Canales**: notificaciones in-app vía Expo y/o email.
- No usa las credenciales del consumidor final.

#### Infraestructura

- **Novu** como infraestructura de notificaciones multi-tenant.
- Cada comerciante (tenant) tiene sus credenciales de proveedor configuradas en Novu.
- Las preferencias de notificación, del consumidor final y de los usuarios del comerciante, se guardan
  en la base de datos de la instancia Medusa del tenant, no en Novu.

### 3.7 Modelo comercial y ciclo de vida

- Alta de cliente → licencia en Keygate (plan + entitlements) → provisioning completo → cliente
  operativo.
- **Stripe no se usa en el MVP**; la baja por impago se ejecuta manualmente desde el Panel Admin.
- Keygate se usa para generación y suspensión de licencias.
- Impago → suspensión de licencia → el Panel Admin ejecuta la baja controlada (Convoy, n8n, acceso
  al Panel Usuario y al Medusa Admin del tenant) sin borrar datos.
- Reactivación posible si el cliente regulariza.

### 3.8 Fuera del alcance inicial

- Edición de workflows por parte de clientes.
- Marketplace de integraciones de terceros.
- Multi-tenant lógico dentro de una misma instancia de Medusa.
- Facturación automática completa (Stripe queda para Fase 2).
- Impersonation en el Panel Admin (Fase 2).
- CSV y Mercado Pago como fuentes independientes (Fase 2).
- OAuth de Mercado Libre (Fase 2).
- Control de stock y precios en el Panel Usuario.

## Gobernanza

### Precedencia

Esta Constitución es la norma de mayor jerarquía del proyecto. Todo documento técnico, spec, plan,
tarea, ADR, runbook y cambio de código DEBE ser consistente con ella. Ante un conflicto, prevalece
esta Constitución. El Documento Técnico de referencia se mantiene en `docs/TECHNICAL_DOCUMENT.md` y
DEBE reflejarla.

### Procedimiento de enmienda

1. **Propuesta**: describir el cambio y su motivación en un cambio sobre este archivo.
2. **Análisis de impacto**: identificar principios y secciones afectadas, y los documentos, specs,
   templates o planes que deben actualizarse.
3. **Aprobación**: la enmienda DEBE ser aprobada por el operador de la plataforma (responsable del
   proyecto).
4. **Registro**: actualizar la versión y las fechas en la línea de versión; el cambio revisado DEBE
   incluir un Sync Impact Report temporal que se retira antes del commit final.
5. **Propagación**: actualizar en el mismo cambio la documentación afectada (Documento Técnico,
   ADRs y runbooks).

### Versionado

Se usa SemVer `MAJOR.MINOR.PATCH`:

- **MAJOR**: eliminación o redefinición incompatible de principios, secciones o reglas de
  gobernanza.
- **MINOR**: incorporación de un principio, sección o restricción, o expansión material de la
  guía existente.
- **PATCH**: aclaraciones, correcciones de redacción o refinamientos no semánticos.

Las fechas se registran en formato ISO `YYYY-MM-DD`.

### Cumplimiento

Toda propuesta, revisión (PR), spec, plan y tarea DEBE verificar el cumplimiento de esta
Constitución. Un cambio que la incumpla no puede integrarse sin una enmienda aprobada o una
excepción temporal documentada con aprobación del operador y un plan de remediación. La complejidad
añadida (nuevos servicios, componentes o dependencias) DEBE justificarse frente a los principios de
aislamiento y simplicidad. Las excepciones permanentes requieren enmienda.

### Entrega

Al finalizar cada spec DEBE hacerse un commit con sus cambios y abrirse un PR hacia `main`. Integrar el
PR es decisión del operador de la plataforma.

**Versión**: 2.1.0 | **Ratificada**: 2026-12-22 | **Última enmienda**: 2026-12-28
