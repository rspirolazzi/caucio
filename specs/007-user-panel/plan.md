# Plan de Implementación: Panel Usuario

**Rama**: `007-user-panel` | **Fecha**: 2026-12-28 | **Spec**: [spec.md](spec.md)

**Entrada**: [spec.md](spec.md) — SPEC-006. Depende de SPEC-002 a SPEC-005 y SPEC-008.

## Resumen

Se agrega `apps/user-panel`, una aplicación Expo para web y Android que habla directo con el Medusa de cada comercio.
Medusa incorpora `/panel`: ingreso propio, pedidos, compradores, avisos, usuarios, estados y canales, sobre los
servicios que ya existen. Traefik publica solo esas rutas.

Dos cambios van más allá de las pantallas. Los avisos del comerciante se guardan junto con el hecho y no esperan a Novu.
Los eventos del canal dejan de rechazarse cuando el comercio ya cambió el estado del pedido.

Las decisiones están en [research.md](research.md), el modelo en [data-model.md](data-model.md), los contratos en
[contracts/](contracts/) y la validación en [quickstart.md](quickstart.md).

## Contexto Técnico

**Lenguaje/Versión**: TypeScript 6.0 con Expo SDK 58, React Native 0.88 y React 19.3 (`user-panel`); TypeScript 5 con
Medusa 2.25.3; Python 3.12 (`admin-api`).

**Dependencias principales**: `user-panel`: Expo Router, React Native Web, SWR, `expo-secure-store`, `expo-audio`,
`expo-clipboard`, `expo-build-properties` y las fuentes de la marca. Desarrollo: `jest-expo`, Testing Library,
Playwright con axe y openapi-typescript. Medusa y `admin-api` no agregan ninguna.

**Almacenamiento**: PostgreSQL de cada comercio. La base de plataforma no cambia.

**Testing**: pytest con PostgreSQL real para Medusa y Traefik, como hasta ahora; Jest para componentes; Playwright para
la web; recorrido manual en emulador para Android.

**Target Platform**: navegadores actuales de escritorio y celular; Android. iOS preparado, sin validar.

**Project Type**: aplicación móvil y web, más un runtime por comercio.

**Performance Goals**: pedido nuevo visible en menos de 5 s (SC-002); lista, búsqueda y cambio de estado en menos de 2 s
con 10.000 pedidos (SC-003, SC-004), todos en el 95 % de los casos.

**Constraints**: ningún dato de compradores guardado en el equipo; nada interno publicado; contenedor de 512 MB por
comercio.

**Scale/Scope**: hasta 5 comercios en el MVP, 3 personas y 500 pedidos por día cada uno; 12 pantallas y 31 operaciones.

## Chequeo de Constitución

*GATE: evaluado antes de Fase 0 y después de Fase 1.*

| Principio / restricción | Resultado | Evidencia |
|---|---|---|
| I. Aislamiento por cliente | PASS | Cada solicitud llega solo al Medusa de su comercio. La sesión vive en su base. |
| II. Stateless global, stateful aislado | PASS | La aplicación es global y no guarda estado en el servidor. |
| III. Medusa es la verdad del estado | PASS | Medusa valida toda transición. El evento del canal se concilia ahí, no en n8n. |
| IV. Idempotencia en base de datos | PASS | Clave única por envío; se conservan las de la ingesta. |
| V. Orquestación del operador | PASS | El comerciante no ve ni edita workflows. |
| VI. Suspensión reversible | PASS | `/panel` pasa por el control de SPEC-008. |
| VII. Idioma | PASS | Código y claves en inglés o neutras; textos en `es-AR.json`. |
| VIII. Secretos | PASS | Contraseñas y sesiones con hash. Las credenciales siguen en el gestor. |
| 2.4 Docker | PASS | La web tiene su Dockerfile. La APK es la excepción prevista. |
| 3.2 Panel Usuario | PASS, con una aclaración | Ver abajo. |
| 3.6 Notificaciones | PASS | Avisos en Expo y correo. Novu sigue haciendo todos los envíos. |

**Resultado del gate**: PASS, sin excepciones. No hace falta enmendar la Constitución.

**Aclaración sobre 3.2**: pide web, Android e iOS. Por decisión del operador, iOS queda preparado y se valida cuando haya
una Mac y una cuenta de Apple.

## Cambios en funcionalidades existentes

- **SPEC-002 y SPEC-003**: cambia la regla de los eventos del canal ([contracts/orders.md](contracts/orders.md)). Se
  guardan opciones, precio faltante y moneda faltante. Se actualizan sus contratos, el runbook y las pruebas que exigían
  el rechazo.
- **SPEC-003**: se agrega quitar un estado propio.
- **SPEC-004**: los avisos del comerciante en la aplicación nacen entregados y ya no pasan por Novu. Su sesión de bandeja
  (`/me/inbox-session`, parte de T033 y T048) deja de ser necesaria. La bandeja del comprador sigue esperando.
- **SPEC-005**: generar una contraseña o revocar cierra las sesiones de esa persona.
- **SPEC-008**: el control global reconoce `/panel`. Quien no tiene sesión no se entera de la suspensión.
- **SPEC-001**: el alta publica la ruta y pasa `USER_PANEL_BASE_URL` al Medusa. Deshacerla borra la ruta.
- **Comercios existentes**: necesitan la imagen nueva de Medusa y su contenedor recreado, con el procedimiento de
  `docs/runbooks/license-suspension.md`.
- **Documentos**: Documento Técnico, SPECS.md, los README y un runbook nuevo, `user-panel.md`.

## Estructura del Proyecto

### Documentación (esta funcionalidad)

```text
specs/007-user-panel/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── checklists/requirements.md
├── contracts/
│   ├── user-panel.openapi.yaml
│   ├── access.md
│   ├── orders.md
│   └── ui.md
└── tasks.md              # Fase 2 (/speckit-tasks), no creado aquí
```

### Código fuente (raíz del repositorio)

```text
apps/user-panel/
├── src/
│   ├── app/              # rutas, según contracts/ui.md
│   ├── components/
│   ├── lib/              # cliente, tipos generados, sesión, consultas y errores
│   └── i18n/es-AR.json
├── tests/                # Jest
├── e2e/                  # Playwright y axe
├── app.config.ts
├── nginx.conf
└── Dockerfile            # solo la web

apps/medusa-tenant/src/
├── api/panel/…           # rutas del contrato
├── lib/{panel-session,panel-routes,panel-activity}.ts
├── lib/{panel-users,passwords,tenant-access}.ts
├── services/panel/{orders,customers,notices}.ts
├── services/{order-ingestion,order-state-catalog,order-state-transitions}.ts
├── services/notifications/{events,dispatcher,merchant-preferences}.ts
└── migrations/Migration20260101000006.ts

apps/admin-api/src/admin_api/
├── integrations/{traefik,protocols,fakes}.py
├── services/provisioning/{orchestrator,rollback}.py
├── services/ingestion/reconciliation.py
├── workers/celery_app.py
└── core/config.py

infra/compose/docker-compose.yml     # user-panel y variables
docs/runbooks/user-panel.md
```

**Structure Decision**: un proyecto nuevo para la aplicación. Su API va en Medusa, al lado de los servicios que usa, y
separada de `/internal`.

## Seguimiento de Complejidad

| Desvío o complejidad | Por qué se necesita | Alternativa más simple descartada |
|---|---|---|
| Proyecto Expo nuevo | Es la interfaz que fija la Constitución | Página web sola: no cubre Android |
| Sesiones propias en cada Medusa | Cortar el acceso en la acción siguiente (FR-006) | JWT: vale hasta vencer |
| Dos formas de entregar la sesión | La cookie es lo más seguro en la web; Android no la necesita | Solo `Authorization`: en la web quedaría al alcance de un script |
| Reglas distintas para personas y canales | Hoy se perderían eventos y pedidos reales (research D7) | Una sola regla: rechaza a los canales que saltan pasos |
| Tabla `panel_activity` | FR-037 | Solo registros del servicio: se pierden al recrear el contenedor |

## Riesgos que se validan primero

1. **Traefik y Medusa**: la ruta publicada no alcanza nada fuera de `/panel` con direcciones manipuladas, y la cookie con
   `Path` funciona. Si falla: D1 y D3.
2. **Android**: `prebuild` y Gradle compilan en esta máquina, y el emulador llega al entorno local. Si falla: compilar en
   otro equipo, o publicar el entorno en la red local.
3. **Medusa**: las rutas `/panel` leen y escriben cookies, y dos ingresos simultáneos entran en 512 MB. Si falla: D4.
4. **Conciliación del canal**: los casos de `contracts/orders.md` con pedidos reales, antes de tocar pantallas.

Ya comprobado: exportación web, política de scripts, tipos desde el contrato y consultas con 10.000 pedidos.

## Orden recomendado

1. Riesgos y base común: migración, sesión, permisos, publicación y proyecto de la aplicación.
2. Historias P1: ingreso, lista y cambio de estado, con la conciliación del canal. Con esto el comercio ya opera.
3. Historias P2: avisos, equipo y avisos a compradores.
4. Historias P3: estados propios y compradores.
5. Recorrido en Android, accesibilidad, rendimiento, runbook y documentos.

## Re-evaluación post-diseño

Los contratos y el modelo mantienen todos los principios en PASS, sin excepciones.

**Fuera de este plan**: publicar en tiendas, validar iOS, configurar HTTPS en producción y firmar la APK con una clave
definitiva. Para las pruebas se usa una clave local que no se versiona.
