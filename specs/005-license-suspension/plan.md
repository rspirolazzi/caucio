# Plan de Implementación: Licencias y suspensión de comercios

**Rama**: `005-license-suspension` | **Fecha**: 2026-12-26 | **Spec**: [spec.md](spec.md)

**Entrada**: [spec.md](spec.md) — SPEC-008. Depende de SPEC-001 (alta y licencia), SPEC-002 (canales y
rutas) y SPEC-004 (pausa de avisos).

## Resumen

`admin-api` agrega las operaciones para suspender, reactivar y cambiar de plan. Suspender y reactivar son
operaciones con pasos guardados: un worker propio los ejecuta sobre Keygate, Traefik, Convoy, n8n y el
Medusa del comercio, y el operador reintenta los que fallen. El cambio de plan se resuelve en la misma
solicitud.

Los límites se definen en Keygate y se controlan en el alta, al habilitar un canal y al cambiar de plan.
El acceso se bloquea dentro del Medusa del comercio, lo que alcanza a las sesiones abiertas.

Las decisiones están en [research.md](research.md), el modelo en [data-model.md](data-model.md), los
contratos en [contracts/](contracts/) y la validación en [quickstart.md](quickstart.md).

## Contexto Técnico

**Lenguaje/Versión**: Python 3.12 (`admin-api`); Node.js 22 LTS y TypeScript 5 (Medusa 2.25.3).

**Dependencias principales**: las existentes, sin agregar ninguna. Keygate 0.1.23 y Convoy v26.11.1 pasan
a versión fija.

**Almacenamiento**: PostgreSQL de plataforma para operaciones, pasos y auditoría; PostgreSQL del comercio
para el bloqueo de acceso.

**Testing**: pytest, respx y adaptadores falsos; PostgreSQL real para el trigger, el índice único y el
bloqueo por comercio; pruebas Node para el middleware; smoke contra Keygate, Convoy, n8n y Medusa reales.

**Target Platform**: Linux con Docker Compose.

**Project Type**: servicio web multi-tenant con workers y un runtime por comercio.

**Performance Goals**: 95 % de las suspensiones y reactivaciones en menos de 1 minuto (SC-001); cortes
efectivos un minuto después de completada la suspensión (SC-002).

**Constraints**: ningún dato se borra; una caída de Keygate no afecta a los comercios activos; la clave de
licencia no sale de la plataforma; una operación por comercio a la vez.

**Scale/Scope**: MVP de hasta 5 comercios, 6 canales y 2 planes.

## Chequeo de Constitución

*GATE: evaluado antes de Fase 0 y después de Fase 1.*

| Principio / restricción | Resultado | Evidencia |
|---|---|---|
| I. Aislamiento por cliente | PASS | Cada paso usa solo los identificadores guardados del comercio. El proyecto compartido no se toca. |
| II. Stateless global, stateful aislado | PASS | El estado de la operación es de plataforma; el bloqueo vive en la base del comercio. |
| III. Medusa es la verdad del estado | PASS | No se cambia ningún pedido. |
| IV. Idempotencia en base de datos | PASS | Índice único por comercio. No cambia la de pedidos. |
| V. Orquestación del operador | PASS | Solo se activan y desactivan los workflows existentes. |
| VI. Suspensión reversible | PASS, con una aclaración | Cumple los cuatro cortes sin borrar nada. Ver abajo. |
| VII. Idioma | PASS | Código y API en inglés; textos de usuario por código de error. |
| VIII. Secretos | PASS | La clave de licencia queda en el gestor de secretos y deja de enviarse al correo del comercio. |
| 2.2 Nombres de Keygate | PASS | `plan-starter` y `plan-pro`. |
| 2.4 Docker y `.venv` | PASS | El worker nuevo usa la imagen existente. |
| 3.7 Modelo comercial | PASS | Suspensión manual, sin Stripe. |

**Resultado del gate**: PASS, sin excepciones.

**Aclaración sobre el principio VI**: pide desactivar las subscriptions en Convoy. En la versión instalada
esa llamada no hace nada, así que se pausa el endpoint propio de cada una, con el mismo efecto. Conviene
ajustar esa redacción con una enmienda PATCH, que debe aprobar el operador. El plan no depende de ella.

## Cambios en funcionalidades existentes

- **SPEC-001**: el alta valida plan y cantidad de canales antes de crear nada, emite la licencia del plan
  elegido y usa un correo del operador. No reutiliza licencias revocadas. Se elimina `KEYGATE_PLAN_ID` y
  se agrega `KEYGATE_LICENSE_EMAIL`. La clave de API de Keygate necesita el permiso `admin`.
- **SPEC-002**: habilitar un canal, o guardar el secreto de uno desactivado, respeta el límite. Con una
  operación pendiente, los cambios de canales se rechazan. La reconciliación toma el bloqueo del
  comercio. Su modelo de datos dice que los canales pasan a `disabled` al suspender: se corrige, porque
  conservan su estado.
- **SPEC-004**: `suspend_tenant` y `reactivate_tenant` se llaman desde estas operaciones, sin cambios.
- **Estados del comercio**: la API agrega `suspending` y `reactivating`.
- **Documento Técnico y runbooks**: secuencia real, reenvío de pedidos pendientes y una licencia revocada.

## Estructura del Proyecto

### Documentación (esta funcionalidad)

```text
specs/005-license-suspension/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── checklists/requirements.md
├── contracts/
│   ├── license-operations.md
│   ├── license-admin.openapi.yaml
│   └── medusa-access.openapi.yaml
└── tasks.md              # Fase 2 (/speckit-tasks), no creado aquí
```

### Código fuente (raíz del repositorio)

```text
apps/admin-api/src/admin_api/
├── api/v1/admin_licenses.py
├── domain/licensing.py
├── schemas/licensing.py
├── services/licensing/
│   ├── plans.py             # límites y canales habilitados
│   ├── operations.py        # aceptación, reintento y consulta
│   ├── runner.py            # ejecución de los pasos
│   ├── plan_change.py
│   ├── audit.py
│   └── locks.py             # bloqueo por comercio
├── integrations/{keygate,convoy,n8n,medusa,protocols,fakes}.py
├── services/ingestion/{source_config,reconciliation}.py
├── services/provisioning/{intake,orchestrator,rollback}.py
├── workers/license_tasks.py
├── scripts/bootstrap_keygate_plans.py
└── db/migrations/versions/0006_create_license_operations.py

apps/medusa-tenant/src/
├── api/middlewares.ts
├── api/internal/access/route.ts
├── lib/tenant-access.ts
└── migrations/Migration20260101000004.ts

infra/compose/docker-compose.yml   # admin-license-worker y versiones fijas
docs/runbooks/license-suspension.md
```

**Structure Decision**: se extienden los dos proyectos existentes, con un módulo `licensing` al lado de
`provisioning`, `ingestion` y `notifications`. No hace falta un proyecto nuevo.

## Seguimiento de Complejidad

| Desvío o complejidad | Por qué se necesita | Alternativa más simple descartada |
|---|---|---|
| Worker y cola propios | El worker actual atiende de a una tarea y un alta tarda minutos: la suspensión no cumpliría SC-001. | Usar la cola actual: espera detrás de cada alta. |
| Bloqueo por comercio | Con dos workers, la reconciliación podría reactivar lo recién pausado. | Confiar en el estado: puede cambiar mientras la reconciliación trabaja. |
| Estados `suspending` y `reactivating` | FR-017, FR-021 y la reconciliación horaria. | Una marca aparte: cada consulta debería recordarla. |
| Pasos guardados en tablas propias | Reintentar solo lo pendiente y mostrarlo (FR-021). | Reusar las tablas del alta: sus reglas de limpieza no aplican. |

## Riesgos que se validan primero

**Resuelto en T003 (2026-12-26)**: los cuatro puntos se probaron y el diseño se mantiene. Los resultados
están en `docs/runbooks/license-suspension.md`.

1. Convoy: un endpoint pausado descarta lo nuevo, `activate` lo recupera y una entrega fallida se reenvía.
2. n8n: desactivar y reactivar un workflow conserva su dirección de webhook, y repetir la llamada no falla.
3. Medusa: el middleware global alcanza `/auth`, `/admin` e `/internal`.
4. El worker nuevo arranca sin acceso a Docker y lee el token interno del comercio. Depende del gestor de
   secretos: con `SECRET_STORE=docker` un proceso no puede leer lo que guardó otro.

Un fallo en 1 obliga a revisar D4; en 3, D6; en 4, D8.

## Re-evaluación post-diseño

Los contratos y el modelo mantienen todos los principios en PASS, sin excepciones.

**Fuera de alcance de este plan**: pantallas (SPEC-005 y SPEC-006), publicar el Medusa de cada comercio
(SPEC-006), emitir una licencia nueva cuando la vigente fue revocada por fuera, y reenviar solos los
pedidos que agotaron sus reintentos.
