# Investigación (Fase 0) — Alta de tenant (provisioning)

**Fecha**: 2026-12-22
**Spec**: [spec.md](spec.md)
**Plan**: [plan.md](plan.md)

## Contexto

El repositorio todavía no tiene código de aplicación. Esta funcionalidad crea el primer componente
del control plane: la API administrativa y el orquestador de provisioning de tenants. Las decisiones
se derivan de [SPECS.md](../../SPECS.md) (SPEC-001), la
[Constitución](../../.specify/memory/constitution.md) y el
[Documento Técnico](../../docs/TECHNICAL_DOCUMENT.md). No hay credenciales reales de canales; el
desarrollo y las pruebas usan adaptadores falsos o sandboxes.

No quedan decisiones abiertas pendientes de aclaración en el plan. Las decisiones siguientes
resuelven los puntos técnicos relevantes.

## Decisiones

### D1 — Orquestación asíncrona con API y worker separados

**Decisión**: La API FastAPI valida, persiste el tenant y el intento de provisioning, y encola un
trabajo en Celery usando Redis. Un worker Celery independiente ejecuta el pipeline. La API no
ejecuta adaptadores externos ni tiene acceso al socket de Docker.

**Razón**: el alta debe responder en menos de 5 segundos y la ejecución puede tardar minutos. La
cola desacopla ambos procesos, permite reintentos controlados y sobrevive a reinicios. Aislar el
socket de Docker en el worker reduce la superficie de privilegios de la API.

**Alternativas consideradas**:

- `BackgroundTasks` de FastAPI: se pierde el trabajo si el proceso se reinicia; no sirve para un
  provisioning con rollback.
- Ejecución síncrona en el request: incumple el límite de 5 segundos y bloquea la API.
- Temporal u otro motor de workflows: agrega infraestructura pesada para el MVP; el stack ya tiene
  Redis y el flujo cabe en un pipeline idempotente.
- Orquestar desde n8n: la Constitución reserva n8n para la ingesta; el control plane es el
  orquestador de provisioning y n8n no debe ser la fuente de verdad.

**Consecuencia**: Celery se configura con `acks_late` y las tareas son idempotentes. Cada paso se
persiste en la base antes y después de ejecutarse para poder retomar o auditar el intento.

### D2 — Idempotencia y estado en la base de plataforma

**Decisión**: La base de plataforma contiene `tenants`, `provisioning_attempts`,
`provisioning_steps`, `tenant_resources` y `secret_references`. Las restricciones únicas de
`tenants.slug` y `provisioning_attempts.idempotency_key` se complementan con claves de recurso por
tenant. Los adaptadores exponen operaciones `ensure`/find-or-create y el rollback es idempotente.
El `POST` de alta exige un header `Idempotency-Key`; un mismo request repetido con la misma clave y
el mismo payload devuelve el intento original, y una clave reutilizada con otro payload devuelve
`409`.

**Razón**: la idempotencia es una garantía de base de datos, no una convención del orquestador. Los
reintentos de red, los workers reiniciados y los eventos duplicados no pueden generar dos tenants
ni dos recursos.

**Alternativas consideradas**:

- Mantener el estado solo en memoria del worker: se pierde con un reinicio.
- Confiar únicamente en una comprobación de la aplicación: dos requests concurrentes pueden pasar
  la comprobación.
- No persistir referencias de recursos: el rollback no puede ser selectivo ni reanudable.

**Consecuencia**: un tenant solo puede tener un intento activo o una limpieza pendiente. Las
restricciones se definen en [data-model.md](data-model.md) y los códigos de error en
[contracts/admin-api.openapi.yaml](contracts/admin-api.openapi.yaml).

### D3 — Aislamiento del runtime del tenant

**Decisión**: cada tenant recibe una base PostgreSQL propia y un rol propio en el servidor de
tenants, un contenedor Medusa propio, una asignación de DB index de Redis y una ruta de subdominio
en el proxy de la plataforma. La base de plataforma solo guarda el nombre lógico de la base, el
índice de Redis, el nombre del contenedor y las referencias externas, nunca los datos de negocio.
La conexión de Medusa pasa por PgBouncer en modo `session` y el contenedor se limita a
`--memory=512m --cpus=1`.

**Razón**: cumple el aislamiento por cliente de la Constitución y la topología del Documento
Técnico. Facilita el rollback y mantiene separada la base de control de las bases de negocio.

**Alternativas consideradas**:

- Una base compartida con separación lógica: contradice el principio de aislamiento.
- Un servidor PostgreSQL por tenant: excede la estimación de recursos del MVP.
- Un Redis por tenant: innecesario para el volumen previsto; se asigna un DB index por tenant y se
  documenta el límite de índices disponibles.

**Consecuencia**: el aprovisionamiento de base, rol, índice de Redis y contenedor se registra como
recursos del tenant para que el rollback pueda eliminarlos en orden inverso.

### D4 — Secretos generados por tenant

**Decisión**: los secretos se manejan mediante una interfaz `SecretStore`. En el MVP de producción
se usa Docker secrets (Swarm o secret files de Compose según el modo de despliegue); en desarrollo
local se usan `.env` no versionados con `.env.example` versionado; en pruebas se usa un adaptador
en memoria. El provisioning genera el secreto de la base del tenant, los secretos JWT/cookie de
Medusa, la licencia de Keygate y las contraseñas temporales de los usuarios iniciales. La base de
plataforma solo guarda el nombre/la referencia del secreto y la versión.

**Razón**: cumple la regla VIII de la Constitución. Los secretos generados nunca se escriben en
logs, respuestas de error, archivos versionados ni en la base de plataforma en texto plano.

**Alternativas consideradas**:

- Variables de entorno globales para todos los tenants: mezclan credenciales y dificultan la
  rotación.
- Almacenamiento cifrado en la base de plataforma: el MVP define Docker secrets como mecanismo.
- Vault o Kubernetes Secrets: queda para la etapa de escala.

**Consecuencia**: el worker debe poder crear y eliminar secretos en el runtime; la API no accede al
socket de Docker. La entrega de la contraseña temporal al usuario inicial se delega al flujo de
gestión de usuarios del Panel Admin (SPEC-005), que podrá revelar la referencia una sola vez. Esta
funcionalidad no expone valores de secretos por la API.

### D5 — Bootstrap de Medusa, estados y usuarios

**Decisión**: `apps/medusa-tenant` es una imagen Medusa 2.x con una migración versionada que define
los estados canónicos y el soporte de roles de usuario del Panel Usuario (`admin`, `write`, `read`).
El contenedor ejecuta las migraciones antes de exponer `/health`; el orquestador solo lo marca
`active` cuando `/health` responde y el bootstrap terminó. Los usuarios iniciales se crean en la
identidad de Medusa del tenant; la base de plataforma conserva referencias y un snapshot de la
solicitud para reintentos, no credenciales. Los estados custom quedan fuera de esta funcionalidad.

**Razón**: la Constitución y SPEC-003 definen los estados canónicos en la migración de Medusa. Los
usuarios del Panel Usuario pertenecen al tenant y su identidad debe permanecer en su instancia.

**Alternativas consideradas**:

- Sembrar estados desde la API en cada arranque: menos auditable y contradice la definición por
  migración.
- Usuarios en una tabla global del control plane: duplica la fuente de verdad y debilita el
  aislamiento.
- Estados custom en este alta: fuera de alcance según la especificación y SPEC-003.

**Consecuencia**: el runtime de Medusa es un proyecto con su propio Dockerfile. Las contraseñas
temporales se generan y se guardan como secretos referenciados; el usuario queda con cambio
obligatorio en el primer acceso.

### D6 — Recursos de Convoy y n8n

> **Revisada el 2026-12-24** (Constitución 2.0.0): todos los tenants comparten un proyecto de Convoy y la
> instancia de n8n, sin proyectos. Motivo: Convoy sin licencia admite 2 proyectos y n8n Community ninguno.
> Cada tenant conserva source, endpoint, subscription, workflow, credencial y secretos propios. Lo que
> sigue es la decisión original.

**Decisión**: para cada canal seleccionado se crea o reutiliza un source, un endpoint del tenant y
una subscription en Convoy con `owner_id = tenant_id`; en n8n se crea o reutiliza un proyecto del
tenant y se clonan los workflows plantilla del registro
`automation/n8n/templates/{channel}`. Todos los nombres usan el slug del tenant y el canal. Los
adaptadores son idempotentes y el rollback elimina los recursos en orden inverso.

**Razón**: cumple la arquitectura de proyectos por tenant y la propiedad exclusiva de la
orquestación. El provisioning deja las integraciones listas sin requerir credenciales de canal.

**Alternativas consideradas**:

- Un endpoint compartido de Convoy: el Documento Técnico describe endpoints por tenant; se adopta
  ese diseño y se mantiene el `owner_id` para el ruteo.
- Etiquetas o carpetas de n8n en lugar de proyectos: debilita el aislamiento del Documento Técnico.
- Compartir un proyecto n8n entre tenants: prohibido por la Constitución.

**Consecuencia**: el adaptador de n8n debe verificar que la instancia exponga la capacidad de
proyectos; si no la expone, el paso falla con un error claro en lugar de degradar silenciosamente.
El contenido específico de los workflows por canal se define en SPEC-007; esta funcionalidad
gestiona el registro y la clonación.

### D7 — Contrato de la API administrativa y autenticación del operador

**Decisión**: se expone una API REST versionada por el contrato de
[contracts/admin-api.openapi.yaml](contracts/admin-api.openapi.yaml), bajo `/admin/tenants`. Los
errores usan `application/problem+json` (RFC 9457) con códigos en inglés. Las operaciones que crean
un intento (alta y reintento de provisioning) requieren `Idempotency-Key`; las lecturas y el reintento
de limpieza no lo requieren y son idempotentes por estado. La autenticación del
operador se valida como JWT bearer contra un proveedor OIDC/JWKS y exige el permiso
`platform_admin`. El proveedor de identidad y la UI del Panel Admin (SPEC-005) quedan fuera de esta
funcionalidad, pero el contrato de autorización se aplica desde el primer día. En desarrollo y
pruebas se acepta un token de desarrollo explícitamente habilitado.

**Razón**: la especificación exige un operador autenticado con permisos de administración y la
futura UI del Panel Admin consumirá la API. Un contrato estable y errores con códigos permiten
pruebas y una integración segura.

**Alternativas consideradas**:

- Implementar la UI del Panel Admin en esta funcionalidad: pertenece a SPEC-005 y ampliaría el
  alcance.
- Autenticación por API key: menos adecuada para un panel interno con roles y auditoría.
- Esperar a que exista un proveedor de identidad para exponer la API: retrasa el bloqueante P0.

**Consecuencia**: las pruebas usan un principal de operador inyectado y el contrato OpenAPI se
valida en CI. El provider OIDC concreto se configura por ambiente.

### D8 — Fallo inmediato, rollback en segundo plano y reintentos

**Decisión**: cuando un paso falla, el worker marca el tenant `provisioning_failed`, registra el
paso fallido y encola la limpieza; el intento queda `failed` con `cleanup_status` `pending`,
`running`, `succeeded` o `failed`. El reintento del alta crea un attempt nuevo solo cuando la
limpieza terminó. El reintento de la limpieza se expone como una operación separada y no crea
recursos nuevos. Los reintentos automáticos de un paso son acotados y solo para errores
transitorios; agotados, el paso falla y se ejecuta el rollback.

**Razón**: cumple la decisión de clarificación de que el fallo se informa de inmediato y la limpieza
sigue en segundo plano, sin dejar recursos huérfanos ni duplicar trabajo.

**Alternativas consideradas**:

- Bloquear el alta hasta terminar la limpieza: el operador tendría que esperar y la API no cumple
  su tiempo de respuesta percibido.
- Recrear el tenant con un `POST` nuevo tras un fallo: choca con la unicidad del slug y pierde el
  historial.
- Reintentos ilimitados del alta: puede multiplicar recursos y ocultar fallos permanentes.

**Consecuencia**: la consulta del intento muestra estado de provisioning y de limpieza por
separado; un `409` explica si hay un intento activo o una limpieza pendiente.

### D9 — Acceso del tenant a través del proxy de la plataforma

**Decisión**: el contenedor Medusa del tenant se crea con las etiquetas del proxy Traefik de la
plataforma para publicar el host `{slug}.{platform_domain}` y su ruta de API. El frontend compartido
de Medusa Admin y la terminación TLS son dependencias de plataforma y quedan fuera del alcance de
esta funcionalidad.

**Razón**: el Documento Técnico ya establece un reverse proxy con ruteo por subdominio. Usar el
Docker provider evita escribir configuración manual del proxy y mantiene el provisioning
reproducible.

**Alternativas consideradas**:

- Editar manualmente la configuración del proxy en cada alta: no es idempotente ni escalable.
- Exponer el contenedor en un puerto público por tenant: expone la red interna y complica TLS.
- Caddy con archivos de configuración: también es viable, pero Traefik se integra directamente con
  las etiquetas de los contenedores y reduce el acoplamiento del orquestador.

**Consecuencia**: el `DockerRuntime` incluye las etiquetas de ruteo al crear el contenedor del
tenant; el rollback elimina el contenedor y, con él, la ruta.

### D10 — Observabilidad y auditoría mínimas

**Decisión**: logs estructurados en inglés con `tenant_id`, `provisioning_id`, `step` y
`correlation_id`; nunca se registran secretos ni contraseñas. Se exponen métricas de intentos,
duración por paso, fallos por paso y limpieza. Las acciones de alta, reintento y reintento de
limpieza dejan auditoría en la base y en los logs. Los healthchecks usan los endpoints definidos en
el Documento Técnico: Medusa `/health`, Convoy `/health`, n8n `/healthz` y Keygate `/health`.

**Razón**: el Documento Técnico exige logs por tenant y métricas de salud/provisioning; la
Constitución exige logs en inglés y acceso auditado a secretos.

**Alternativas consideradas**:

- Solo logs de texto sin tenant: impide diagnosticar por cliente.
- Métricas por tenant con etiquetas de alta cardinalidad: se evita; las métricas usan límites
  acotados y los detalles quedan en logs.

### D11 — Estrategia de pruebas con sandbox y adaptadores falsos

**Decisión**: pruebas unitarias del estado, validaciones e idempotencia; pruebas de contrato del
OpenAPI y de cada adaptador; pruebas de integración con testcontainers para PostgreSQL y Redis y
adaptadores falsos para Keygate, Convoy, n8n, Medusa y Docker. La prueba de integración con Medusa
real es una prueba de humo opcional que no corre en CI regular. Se documentan payloads de ejemplo
para el futuro SPEC-007.

**Razón**: no hay credenciales ni sandboxes disponibles para todos los partners. Los adaptadores
aislan los detalles externos y permiten probar el pipeline, el rollback y los reintentos de forma
determinista.

**Alternativas consideradas**:

- Levantar todos los servicios reales en cada prueba: lento, frágil y sin credenciales.
- Solo pruebas unitarias: no detecta errores de contrato, de persistencia ni de Docker.
- Compartir un entorno sandbox de partners en CI: no es reproducible ni controlable.

### D12 — Entorno Python, contenedores y alcance de build

**Decisión**: `apps/admin-api` es el único proyecto Python de esta funcionalidad. Su entorno local
se crea con `python -m venv .venv` en la raíz del proyecto y se ignora en git; la imagen Docker
instala las dependencias sin copiar `.venv`. `apps/admin-api` y `apps/medusa-tenant` tienen
Dockerfile; `infra/compose` levanta API, worker, PostgreSQL, Redis y stubs locales. No se compila
una APK en esta funcionalidad.

**Razón**: aplica las reglas 2.4 de la Constitución y evita contaminar imágenes con entornos
locales.

**Alternativas consideradas**:

- Usar el Python global del host: prohibido por la regla del entorno virtual.
- Ejecutar sin contenedores: prohibido por la regla de contenedores.
- Incluir el frontend Expo/APK en este plan: fuera de alcance.

## Riesgos y mitigaciones

| Riesgo | Mitigación |
|---|---|
| El worker con socket de Docker tiene privilegios altos. | Solo el worker monta el socket; la API no lo ve. Se documenta como riesgo operativo y se recomienda un proxy de socket o un agente de runtime en una etapa posterior. |
| Los tenants comparten el proyecto de Convoy y la instancia de n8n. | Toda lectura filtra por el source o endpoint del tenant y toda baja borra por nombre exacto; hay pruebas de ambos. |
| Las APIs de Keygate, Convoy, n8n o Medusa cambian entre versiones. | Adaptadores con interfaz estable, versiones fijadas y pruebas de contrato; el paso falla ante respuestas incompatibles. |
| El modo de despliegue no soporta Docker secrets. | El contrato `SecretStore` abstrae el mecanismo; local usa `.env` y producción debe habilitar Docker secrets. Se valida en el arranque del worker. |
| La entrega de contraseñas temporales no tiene un canal definido. | Se guardan como secretos referenciados y la entrega se delega al Panel Admin (SPEC-005). No se exponen en logs ni en la API de provisioning. |
| El contenido de los workflows por canal aún pertenece a SPEC-007. | El registro de plantillas es un contrato; esta funcionalidad clona plantillas registradas y las pruebas usan fixtures. |
| El host único puede saturarse con 5 tenants. | Límites de CPU/memoria por contenedor, healthchecks y métricas; el Documento Técnico ya estima 8 GB/4 vCPU. |

## Fuentes internas

- [SPECS.md](../../SPECS.md) — SPEC-001 y flujo SDD.
- [Constitución](../../.specify/memory/constitution.md) — principios, secretos y reglas de entorno.
- [Documento Técnico](../../docs/TECHNICAL_DOCUMENT.md) — topología, provisioning, secretos y
  observabilidad.
- [spec.md](spec.md) — requisitos clarificados.
