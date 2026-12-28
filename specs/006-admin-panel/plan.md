# Plan de Implementación: Panel Admin

**Rama**: `006-admin-panel` | **Fecha**: 2026-12-27 | **Spec**: [spec.md](spec.md)

**Entrada**: [spec.md](spec.md) — SPEC-005. Depende de SPEC-001 (altas), SPEC-002 (ingesta), SPEC-003
(estados) y SPEC-008 (licencias).

## Resumen

Se agrega `apps/admin-panel`, una aplicación Next.js sin acceso a bases ni secretos, que usa la API existente en
el mismo dominio. `admin-api` incorpora lo que falta: cuentas de operador con segundo factor, dos roles,
actividad, listado, cambio de nombre, alta y baja de canales, y salud a pedido. Los usuarios de cada comercio
pasan a leerse y modificarse en su Medusa.

El permiso y el registro de cada acción se resuelven en un solo lugar para todas las rutas. Agregar y quitar un
canal son operaciones de segundo plano que se pueden reintentar.

Las decisiones están en [research.md](research.md), el modelo en [data-model.md](data-model.md), los contratos en
[contracts/](contracts/) y la validación en [quickstart.md](quickstart.md).

## Contexto Técnico

**Lenguaje/Versión**: Python 3.12 (`admin-api`); Node.js 22 LTS con TypeScript 5.9 (`admin-panel`); TypeScript 5
(Medusa 2.25.3).

**Dependencias principales**: `admin-api` no agrega ninguna. `admin-panel`: Next.js 16, React 19, SWR, uqr y las
fuentes de la marca. Desarrollo: openapi-typescript, Vitest, Testing Library y Playwright con axe.

**Almacenamiento**: PostgreSQL de plataforma para operadores, sesiones, actividad y cambios de canal; PostgreSQL
del comercio para sus usuarios y su nombre.

**Testing**: pytest con PostgreSQL real para triggers, índices y concurrencia; pruebas Node para Medusa; Vitest
para componentes; Playwright contra la API con integraciones falsas; smoke con servicios reales.

**Target Platform**: Linux con Docker Compose; navegadores de escritorio actuales.

**Project Type**: aplicación web, servicio con workers y un runtime por comercio.

**Performance Goals**: listado en menos de 2 s con 500 comercios (SC-002); avance visible en menos de 5 s
(SC-003); cambio de canal en menos de 2 minutos (SC-006), todos en el 95 % de los casos.

**Constraints**: ninguna entrada sin segundo factor; ningún secreto visible después de su única entrega; los
canales que no cambian no se interrumpen.

**Scale/Scope**: hasta 5 comercios en el MVP, probado con 500 en el listado; pocos operadores; 12 pantallas y 25
operaciones nuevas de la API.

## Chequeo de Constitución

*GATE: evaluado antes de Fase 0 y después de Fase 1.*

| Principio / restricción | Resultado | Evidencia |
|---|---|---|
| I. Aislamiento por cliente | PASS | Quitar un canal borra solo objetos con el nombre de ese comercio y canal. La ingesta se filtra por su source y endpoint. |
| II. Stateless global, stateful aislado | PASS | El panel es global. Los usuarios del comercio quedan solo en su base. |
| III. Medusa es la verdad del estado | PASS | El panel consulta los estados y no cambia pedidos. |
| IV. Idempotencia en base de datos | PASS | Volver a agregar un canal conserva la clave única de pedidos. |
| V. Orquestación del operador | PASS | Los workflows salen de las plantillas. El panel no los edita. |
| VI. Suspensión reversible | PASS | Usa las operaciones de SPEC-008. |
| VII. Idioma | PASS | Código en inglés; textos en `es-AR.json`. |
| VIII. Secretos | PASS | Contraseñas y códigos con hash; segundo factor cifrado con una clave del entorno; secretos de canal en el gestor. |
| 2.4 Docker y `.venv` | PASS | El panel tiene su Dockerfile. |
| 3.2 Panel Admin | PASS, con una aclaración | Cubre sus funciones. Ver abajo. |

**Resultado del gate**: PASS, sin excepciones.

**Aclaración sobre 3.2**: pide elegir la plantilla por canal. Hay una sola por canal, así que se asigna sola y el
panel muestra su versión.

## Cambios en funcionalidades existentes

- **Acceso a la API**: se elimina `AUTH_MODE=oidc`. El token de desarrollo vale solo con `APP_ENV=local`. Variables
  nuevas: `ADMIN_PANEL_BASE_URL`, `ADMIN_PANEL_HOST` y `OPERATOR_MFA_ENCRYPTION_KEY`.
- **SPEC-001**: el detalle deja de incluir `panel_users`. El alta no guarda las contraseñas iniciales; si se repite
  el paso, reemplaza la contraseña de los usuarios ya creados. La limpieza revoca por identificador.
- **SPEC-002**: se separan entregas fallidas y descartadas, y se informa si las cantidades están incompletas.
  `sync_ingress_routes` pasa a la cola `licensing`.
- **SPEC-003 y SPEC-004**: los usuarios revocados o con contraseña temporal no pueden cambiar estados; los revocados
  no reciben avisos. El nombre del comercio se lee de su base.
- **SPEC-008**: los pasos ignoran un canal a medio quitar. Su worker monta las plantillas de n8n.
- **Medusa**: los contenedores existentes necesitan la imagen nueva. Hasta entonces el panel informa que esa
  instancia está desactualizada. El procedimiento ya está en `docs/runbooks/license-suspension.md`.
- **Documentos**: Documento Técnico, SPECS.md, los README y un runbook nuevo, `admin-panel.md`.

## Estructura del Proyecto

### Documentación (esta funcionalidad)

```text
specs/006-admin-panel/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── checklists/requirements.md
├── contracts/
│   ├── admin-panel.openapi.yaml
│   ├── medusa-panel-users.openapi.yaml
│   ├── operator-access.md
│   ├── channel-changes.md
│   └── ui.md
└── tasks.md              # Fase 2 (/speckit-tasks), no creado aquí
```

### Código fuente (raíz del repositorio)

```text
apps/admin-panel/
├── src/
│   ├── app/              # (auth)/ y (panel)/, según contracts/ui.md
│   ├── components/
│   ├── lib/api/          # cliente, tipos generados y códigos de error
│   ├── i18n/es-AR.json
│   └── proxy.ts          # política de seguridad con valor único
├── tests/                # Vitest
├── e2e/                  # Playwright y axe
└── Dockerfile

apps/admin-api/src/admin_api/
├── api/deps.py                      # sesión, permiso y registro de la acción
├── api/v1/{auth,admin_operators,admin_activity,admin_channels,admin_tenant_users}.py
├── api/v1/admin_tenants.py          # listado, nombre, salud y planes
├── core/{security,config}.py
├── domain/{operators,activity,channel_changes}.py
├── schemas/{operators,activity,channel_changes,tenant_users}.py
├── services/operators/{passwords,totp,sessions,accounts}.py
├── services/activity.py
├── services/channels/{changes,runner}.py
├── services/tenants/{listing,profile,users,health}.py
├── services/{ingestion,licensing,provisioning}/…
├── integrations/{convoy,convoy_read,n8n,keygate,medusa,traefik,protocols,fakes}.py
├── workers/channel_tasks.py
├── scripts/operators.py
└── db/migrations/versions/0007_create_admin_panel.py

apps/medusa-tenant/src/
├── api/internal/panel-users/…
├── api/internal/merchant-profile/route.ts
├── lib/{panel-actor,panel-users,merchant-profile,tenant-access}.ts
├── services/{order-state-transitions,notifications/…}.ts
└── migrations/Migration20260101000005.ts

infra/compose/docker-compose.yml     # admin-panel, variables y plantillas
docs/runbooks/admin-panel.md
```

**Structure Decision**: un proyecto nuevo para la interfaz, porque usa otro lenguaje y se publica aparte. La lógica
queda en `admin-api`, con módulos al lado de los existentes.

## Seguimiento de Complejidad

| Desvío o complejidad | Por qué se necesita | Alternativa más simple descartada |
|---|---|---|
| Proyecto Next.js nuevo | Es la interfaz pedida, y ya estaba decidida en SPECS.md | Páginas servidas por FastAPI: mal soporte para avance en vivo y formularios largos |
| Cuentas y sesiones propias | Decisión de la especificación | Proveedor externo: descartado por el operador |
| Actividad en dos momentos | Un proceso interrumpido no debe borrar el rastro (SC-008) | Registrar al final: pierde ese caso |
| Tabla `channel_changes` | Mostrar y reintentar un cambio incompleto (FR-027) | Reusar `license_operations`: cambia el estado del comercio y admite una sola operación |
| Playwright | Accesibilidad y recorridos completos (FR-039, SC-004) | Solo pruebas de componentes: no ven foco, cookies ni política de seguridad |

## Riesgos que se validan primero

Se prueban con servicios descartables antes de construir sobre ellos:

1. **Convoy**: se puede borrar y volver a crear lo de un solo canal con el mismo nombre, el borrado no afecta a los
   demás, y los filtros por fecha funcionan. Si falla: D10 y D15.
2. **n8n**: un workflow recreado conserva su dirección de webhook. Si falla: D10.
3. **Next.js detrás de Traefik**: el valor único de la política de seguridad llega a todos los scripts, y la cookie
   funciona en `http://admin.localhost`. Si falla: D1 y D4.
4. **TypeScript 5.9, Next.js 16 y openapi-typescript** funcionan juntos. Si falla: D2.
5. **Worker de licencias**: crea un workflow con las plantillas montadas y sin acceso a Docker. Si falla: D10.

## Orden recomendado

1. Riesgos y base común: migraciones, sesión, permisos, actividad y proyecto del panel.
2. Historias P1: ingreso, listado, alta y licencias. Con esto el panel ya es útil.
3. Historias P2: canales, usuarios e ingesta.
4. Historia P3: operadores.
5. Accesibilidad, smoke completo, runbook y documentos.

## Re-evaluación post-diseño

Los contratos y el modelo mantienen todos los principios en PASS, sin excepciones.

**Fuera de este plan**: que un operador cambie su propia contraseña sin ayuda (la restablece otro administrador o
el servidor); la pantalla de ingreso del comerciante (SPEC-006); configurar HTTPS en el servidor de producción; y
un comando para actualizar los contenedores Medusa existentes.
