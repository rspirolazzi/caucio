# Contratos de adaptadores de provisioning

**Fecha**: 2026-12-22, actualizado el 2026-12-24
**Spec**: [../spec.md](../spec.md)

Estos contratos definen la frontera entre el orquestador y los sistemas externos. Cada adaptador se
implementa contra la API del servicio correspondiente y se prueba con un servidor falso que respeta
este contrato. Las interfaces son internas del worker; la API administrativa expone únicamente el
contrato de [admin-api.openapi.yaml](admin-api.openapi.yaml).

## Reglas generales

- Todas las operaciones son **idempotentes** o exponen un `ensure` que busca antes de crear. Un
  reintento con los mismos datos no debe crear un segundo recurso.
- Los adaptadores reciben un contexto `ProvisioningContext` con `tenant_id`, `attempt_id`, `slug`,
  `plan_code`, `channels` y un `trace_id`. No escriben directamente en la base de plataforma; el
  orquestador persiste los resultados.
- Los valores de secretos nunca se incluyen en logs, errores, excepciones ni respuestas de la API.
  Cuando un adaptador necesita un secreto, recibe una referencia o un objeto en memoria, no un
  string que se imprima.
- Los errores se clasifican como transitorios o permanentes. Los transitorios se reintentan con
  backoff acotado; agotados, el paso falla y se dispara el rollback. Los permanentes fallan en el
  primer intento.
- Los adaptadores no deciden el estado final del pedido ni crean estados custom. No son dueños de la
  fuente de verdad del OMS.
- Si un recurso existente pertenece al tenant y coincide con la clave lógica, el adaptador lo
  reutiliza y devuelve su identificador; si pertenece a otro tenant, falla con conflicto.
- Cada método declara si es de lectura, de creación/asociación o de eliminación. Las eliminaciones
  deben tolerar que el recurso ya no exista.

## `KeygateAdapter`

| Método | Resultado | Notas |
|---|---|---|
| `ensure_customer(tenant)` | `ExternalRef` | Crea o encuentra el customer con referencia externa `tenant_id`. |
| `ensure_license(customer_ref, plan_code)` | `ExternalRef` | Crea o encuentra la licencia del plan; devuelve también la referencia al secreto de la licencia si existe. |
| `revoke_license(license_ref)` | `void` | Revoca la licencia creada en un intento fallido. No se usa para la baja por impago. |
| `delete_customer(customer_ref)` | `void` | Elimina el customer si ya no tiene licencias activas. |
| `health()` | `HealthResult` | Consulta `/health`. |

La licencia solo se revoca durante el rollback de un provisioning fallido. La suspensión por impago
es una operación distinta, fuera de esta funcionalidad.

## `ConvoyAdapter`

| Método | Resultado | Notas |
|---|---|---|
| `ensure_project()` | `ExternalRef` | Proyecto `platform-ingestion`, uno para todos los tenants. No admite dos llamadas a la vez: el provisioning usa un bloqueo de PostgreSQL. |
| `ensure_source(project_ref, channel)` | `ExternalRef` | Source por canal; credenciales de canal no se solicitan aquí. |
| `ensure_endpoint(project_ref, channel)` | `ExternalRef` | Endpoint por canal con `owner_id = tenant_id`. |
| `ensure_subscription(source_ref, endpoint_ref)` | `ExternalRef` | Subscription por canal seleccionado. |
| `list_events(source_id)`, `list_event_deliveries(endpoint_id)` | lista | El filtro es obligatorio: el proyecto tiene los datos de todos los tenants. |
| `delete_tenant(project_ref, slug)` | `void` | Rollback: elimina subscriptions, sources y endpoints del tenant por nombre exacto. Nunca el proyecto. |
| `health()` | `HealthResult` | Consulta `/health`. |

El adaptador crea recursos solo para los canales seleccionados en `tenant_channels`.

Convoy ignora el nombre al filtrar sus listas, así que cada `ensure` recorre todas las páginas y compara el
nombre exacto. Tomar el primer resultado modificaría recursos de otro tenant.

## `N8nAdapter`

| Método | Resultado | Notas |
|---|---|---|
| `ensure_credential(tenant)` | `ExternalRef` | Credencial `medusa-<slug>`, una por tenant. |
| `ensure_workflow(channel, template, credential_ref)` | `ExternalRef` | Clona una plantilla versionada, `<slug>-<channel>-workflow`, y la activa. |
| `delete_tenant(slug)` | `void` | Rollback: despublica y elimina los workflows y la credencial del tenant por nombre exacto. |
| `health()` | `HealthResult` | Consulta `/healthz`. |

El registro de plantillas se lee de `automation/n8n/templates/{channel}`. El contenido funcional de
cada plantilla pertenece a SPEC-007; el adaptador debe registrar la versión usada en los metadatos
del recurso.

## `MedusaAdapter` y runtime del tenant

El aprovisionamiento del tenant se divide en operaciones de base de datos y operaciones del runtime.
El orquestador las compone en los pasos de PostgreSQL/Medusa.

### `PostgresAdmin`

| Método | Resultado | Notas |
|---|---|---|
| `ensure_role(role_name, password_secret_ref)` | `void` | Rol de aplicación con permisos solo sobre la base del tenant. |
| `ensure_database(database_name, owner_role_ref)` | `void` | Base en el servidor de tenants. |
| `delete_database(database_name)` | `void` | Tolerante a que la base no exista. |
| `delete_role(role_name)` | `void` | Solo en el rollback. |
| `health()` | `HealthResult` | Verificación de conexión administrativa. |

Los nombres se derivan del slug según [../data-model.md](../data-model.md). La conexión de Medusa usa
PgBouncer en modo `session`.

### `MedusaAdapter`

| Método | Resultado | Notas |
|---|---|---|
| `ensure_instance(runtime_spec)` | `ExternalRef` | Crea/reutiliza el contenedor del tenant con la imagen Medusa, variables, secretos y etiquetas de proxy. |
| `run_bootstrap(instance_ref)` | `void` | Ejecuta migraciones y seed de estados canónicos; es idempotente. El contenedor no expone `/health` hasta terminar. |
| `ensure_initial_users(instance_ref, users)` | `UserRef[]` | Crea los usuarios iniciales en la identidad de Medusa con roles `admin`, `write` o `read`; deja `must_change_password`. |
| `delete_initial_users(instance_ref, users)` | `void` | Elimina los usuarios creados en un intento fallido. |
| `health(instance_ref)` | `HealthResult` | Consulta `/health` del tenant. |
| `delete_instance(instance_ref)` | `void` | Elimina el contenedor; el rollback lo invoca antes de borrar la base. |

El `runtime_spec` incluye imagen, nombre de contenedor, red interna, límites de recursos
(`--memory=512m --cpus=1`), variables de entorno no secretas, referencias a secretos y etiquetas de
Traefik para `{slug}.{platform_domain}`. El adaptador nunca recibe el valor de un secreto en un
campo que se registre.

Los roles `admin`, `write` y `read` y el flag `must_change_password` forman parte de la extensión de
usuarios de `apps/medusa-tenant`. El alta les pone una contraseña al azar
que nadie recibe ni se guarda; la que se entrega la genera el Panel Admin (SPEC-005).

## `DockerRuntime`

| Método | Resultado | Notas |
|---|---|---|
| `ensure_container(spec)` | `ExternalRef` | Crea o reutiliza un contenedor con nombre determinista; no crea duplicados. |
| `remove_container(name_or_ref)` | `void` | Tolerante a que el contenedor ya no exista. |
| `get_container_status(name_or_ref)` | `ContainerStatus` | Estado y salud básica del contenedor. |
| `wait_healthy(name_or_ref, timeout)` | `HealthResult` | Espera la verificación HTTP del servicio. |

El `spec` incluye las etiquetas del proxy. La API administrativa no tiene acceso a este adaptador ni
al socket de Docker; solo el worker lo monta.

## `SecretStore`

| Método | Resultado | Notas |
|---|---|---|
| `put(name, value)` | `SecretRef` | Crea o actualiza un secreto en Docker secrets (MVP) o en el adaptador de desarrollo. |
| `read(ref)` | `str` | Uso interno del worker; el resultado nunca se registra. |
| `delete(ref)` | `void` | Tolerante a que el secreto ya no exista. |
| `health()` | `HealthResult` | Verificación del gestor de secretos. |

Nombres de secretos previstos: `tenant_db_password`, `medusa_jwt_secret`, `medusa_cookie_secret`,
`keygate_license_key`, `notifications_gateway_token` y `tracking_link_secret`. Las contraseñas de los usuarios
iniciales no se guardan. Las referencias se persisten en
`secret_references`; los valores no.

## `HealthProbe`

| Método | Resultado | Notas |
|---|---|---|
| `check_component(component, tenant_context?)` | `HealthResult` | Keygate `/health`, Convoy `/health`, n8n `/healthz`, Medusa `/health`. |
| `check_all(tenant_context)` | `HealthResult[]` | Verificación final que habilita la activación. |

Los resultados se registran en `tenant_health_checks`. Un componente `unhealthy` impide pasar el
tenant a `active` y dispara el rollback.

## Paso `notifications_setup` (SPEC-004)

Se ejecuta después de `initial_users` y antes de `health_check`:

1. Registra el hash de `notifications_gateway_token` en `notification_tenants`.
2. Publica en Traefik la página de seguimiento y las rutas públicas del tenant.

`prepare_secrets` genera `notifications_gateway_token` y `tracking_link_secret`, y `medusa_instance` los
inyecta como `NOTIFICATIONS_GATEWAY_TOKEN` y `TRACKING_LINK_SECRET`. El contenedor no recibe la clave de
Novu. El rollback borra las integraciones del tenant en Novu, revoca su token y retira sus rutas.

## Errores de provisioning

Los códigos se registran en `provisioning_attempts.error_code` y en el paso fallido. Ejemplos:

| Código | Significado | Transitorio |
|---|---|---|
| `KEYGATE_UNAVAILABLE` | Keygate no responde o devuelve 5xx. | Sí |
| `KEYGATE_PLAN_INVALID` | El plan no existe o no admite la operación. | No |
| `CONVOY_PROJECT_LIMIT` | La licencia de Convoy no admite más proyectos. | No |
| `MEDUSA_MIGRATION_FAILED` | El bootstrap de Medusa falló. | No |
| `MEDUSA_HEALTH_TIMEOUT` | El tenant no llegó a health en el timeout. | Sí |
| `DOCKER_RUNTIME_ERROR` | Error del motor Docker. | Sí/No según causa |
| `SECRET_STORE_UNAVAILABLE` | No se pudo leer/escribir un secreto. | Sí |
| `CLEANUP_INCOMPLETE` | Quedó al menos un recurso sin liberar. | Sí |

Los mensajes asociados se escriben en inglés y se sanean. Los adaptadores no incluyen cuerpos de
respuesta que puedan contener secretos o credenciales.

## Pruebas de contrato

Para cada adaptador se prueba:

1. Creación inicial de un recurso.
2. Reintento con los mismos datos: devuelve el mismo `ExternalRef` y no duplica.
3. Conflicto de propiedad: un recurso de otro tenant produce un error permanente.
4. Eliminación y reintento de eliminación.
5. Error transitorio seguido de éxito dentro del presupuesto de reintentos.
6. Error permanente: no se reintenta y se propaga un código en inglés.
7. Redacción de secretos en logs y errores.
8. Healthcheck en estado sano y no sano.
