# Runbook — Alta y provisioning de tenants

**Alcance:** SPEC-001 / control plane `apps/admin-api`. Aplica a operadores de plataforma con
rol de administrador. La baja por impago, la actualización de tenants y la UI del Panel Admin no
forman parte de este runbook.

## 1. Antes de operar

- Verificar que el stack de control plane, PostgreSQL de plataforma, PostgreSQL de tenants, Redis y
  el worker estén saludables.
- Verificar que Keygate, Convoy, n8n y el motor de contenedores estén disponibles en modo sandbox o
  producción. En modo fake no se requieren credenciales de partners.
- Confirmar que la API responde y que el operador tiene el rol de administrador.
- Convoy y n8n comparten un proyecto entre todos los tenants. **No borrar a mano el proyecto
  `platform-ingestion` de Convoy:** detiene la ingesta de todos.

## 2. Alta normal

1. El operador inicia `POST /admin/tenants` con nombre, país, plan, canales y hasta tres usuarios
   iniciales.
2. La API crea el tenant en estado `provisioning`, crea el intento y responde en menos de 5 segundos
   con `tenant_id` y el intento en `queued`.
3. El worker ejecuta los pasos: preparación de secretos, Keygate, Convoy, n8n, base del tenant,
   contenedor Medusa, bootstrap de Medusa, usuarios iniciales, healthchecks y activación.
4. El tenant pasa a `active` solo cuando todos los componentes superan los healthchecks.
5. El operador puede seguir el avance con `GET /admin/tenants/{tenant_id}` y
   `GET /admin/tenants/{tenant_id}/provisioning-attempts/{attempt_id}`.

## 3. Seguimiento de estados

- `provisioning`: intento encolado o en ejecución.
- `active`: todos los pasos terminaron y los healthchecks finales pasaron.
- `provisioning_failed`: algún paso falló. El fallo se registra de inmediato; la limpieza puede
  seguir en segundo plano.
- El intento muestra `failed_step`, `error_code`, `cleanup_status` y el detalle de pasos y recursos.
- `cleanup_status=succeeded` habilita el reintento del provisioning; `cleanup_status=failed` requiere
  reintentar la limpieza.

## 4. Fallo durante el provisioning

1. No reintentar el provisioning mientras la limpieza esté pendiente, en curso o fallida.
2. Revisar el intento y el paso fallido; para problemas de configuración global, corregir el servicio
   externo (por ejemplo, un plan inválido en Keygate o una API key vencida de n8n).
3. Cuando la limpieza esté `succeeded`, ejecutar el reintento de provisioning con una nueva
   `Idempotency-Key`:

   ```http
   POST /admin/tenants/{tenant_id}/provisioning-attempts
   Idempotency-Key: <uuid-nueva>
   ```

4. El reintento crea un intento nuevo y copia la solicitud original. No se reutiliza el intento
   fallido.
5. El mismo request repetido con la misma `Idempotency-Key` devuelve el intento original; no crear
   una clave nueva para un reintento de red.

## 5. Limpieza fallida

1. Consultar el intento y confirmar `cleanup_status=failed`.
2. Revisar los recursos con `status=delete_failed` y el estado del sistema externo.
3. Corregir la causa y reintentar la limpieza:

   ```http
   POST /admin/tenants/{tenant_id}/provisioning-attempts/{attempt_id}/cleanup-retries
   ```

4. La limpieza es idempotente; no crea un intento nuevo ni recursos nuevos.
5. Cuando termine con `cleanup_status=succeeded`, el tenant puede reintentarse con el flujo del
   punto 4.

## 6. Secretos y acceso

- Los secretos por tenant están en el gestor de secretos; la base de plataforma solo guarda
  referencias. No copiar valores a tickets, logs o capturas.
- Las contraseñas temporales de los usuarios iniciales se generan y entregan desde el
  [Panel Admin](admin-panel.md#usuarios-del-comercio). No se expone la contraseña por la API de provisioning.
- Los logs del worker incluyen `tenant_id`, `provisioning_id` y paso; no deben incluir tokens,
  contraseñas ni cabeceras de autorización.
- `admin-worker` es el único componente con socket de Docker, y corre como `root` para usarlo. No montar
  el socket en la API ni en `admin-license-worker`.

## 7. Observabilidad

- Logs estructurados en inglés con identificadores de tenant e intento.
- Métricas Prometheus de intentos, duración y fallos por paso, y de limpieza.
- Healthchecks: Keygate `/health`, Convoy `/health`, n8n `/healthz` y Medusa `/health`.
- Si un tenant no alcanza `active`, revisar primero el intento y después el healthcheck del
  componente que falló. No marcar un tenant como activo manualmente.

## 8. Operación de los canales

- El alta crea la configuración de Convoy y los workflows plantilla de n8n solo para los canales
  seleccionados. Los canales sin credenciales quedan en `pending_credentials` y no bloquean la
  activación.
- El contenido funcional de los workflows por canal se define en SPEC-007. El registro versionado
  se encuentra en `automation/n8n/templates`.
- Los clientes no acceden a n8n ni editan workflows.

## 9. Qué no hacer

- No editar tablas de tenant desde la base de plataforma.
- No borrar contenedores, bases ni filas de auditoría manualmente como forma de “limpiar” un fallo;
  usar la limpieza controlada y sus reintentos.
- No reducir la suspensión por impago a un borrado de datos: la suspensión es reversible.
- No reenviar el alta con un slug ya existente; el conflicto es intencional.
