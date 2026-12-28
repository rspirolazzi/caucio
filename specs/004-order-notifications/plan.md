# Plan de Implementación: Notificaciones de pedidos

**Rama**: `004-order-notifications` | **Fecha**: 2026-12-23 | **Spec**: [spec.md](spec.md)

**Entrada**: [spec.md](spec.md) — SPEC-004. Depende de SPEC-001 (tenant, usuarios y secretos),
SPEC-002 (pedido, contacto y fallos de ingesta) y SPEC-003 (transiciones e historial).

## Resumen

El Medusa de cada tenant registra un evento de notificación en la misma transacción que la entrada de
`order_status_history` y decide destinatarios, canales, textos, vencimiento y reintentos. Los envíos
pasan por un **gateway** en `admin-api`, el único componente con la clave de Novu: autentica al
tenant, bloquea a los suspendidos y fuerza la integración propia de ese tenant. Novu, self-hosted y
global, custodia las credenciales de proveedor, entrega los mensajes y mantiene la bandeja en tiempo
real.

Cada envío es un trigger de Novu de un solo canal. Esto aísla los fallos por canal y permite
reintentar desde el tenant, porque Novu hace un único intento por envío.

El consumidor abre un enlace personal a una página estática global, que consume una API pública
acotada de su tenant. Las decisiones están en [research.md](research.md), el modelo en
[data-model.md](data-model.md), los contratos en [contracts/](contracts/) y la validación en
[quickstart.md](quickstart.md).

## Contexto Técnico

**Lenguaje/Versión**: Python 3.12 (`admin-api`); Node.js 22 LTS y TypeScript 5 (Medusa 2.x y página
de seguimiento).

**Dependencias principales**: las existentes (FastAPI, SQLAlchemy 2, httpx, Celery, Medusa 2.x,
`pg`). Se agregan Novu Community 3.22.0 como servicio y, solo en la página, Vite y `@novu/js`. Novu se
consume por API HTTP con el `HttpAdapter` existente, sin SDK de servidor.

**Almacenamiento**: PostgreSQL del tenant para eventos, envíos, consumidores, preferencias, enlaces y
metadatos de canales. PostgreSQL de plataforma para el registro del gateway y la auditoría de
credenciales. Novu usa MongoDB y Redis propios.

**Testing**: pytest, respx y adaptadores falsos para el gateway; pruebas Node con type stripping para
los servicios de Medusa, como en SPEC-003; testcontainers para la migración; Vitest para la página;
smoke manual contra Novu y un bot de Telegram.

**Target Platform**: Linux con Docker Compose; navegadores actuales para la página.

**Project Type**: servicio web multi-tenant con worker, runtime por tenant y una página estática.

**Performance Goals**: 95 % de los avisos por bandeja en menos de 2 s (SC-001) y 95 % de los del
comerciante en menos de 5 s (SC-007), medidos desde el commit de la transición.

**Constraints**: un fallo de notificaciones nunca revierte un pedido; la clave de Novu no llega a
ningún contenedor de tenant; ningún envío usa una integración ajena ni la primaria por omisión; las
credenciales no se devuelven ni se registran; los reintentos caben en la vigencia de 24 h.

**Scale/Scope**: MVP de hasta 5 tenants y 6 canales de venta; 4 canales de aviso, 5 tipos de evento
(incluido el envío de prueba) y 4 workflows de Novu.

## Chequeo de Constitución

*GATE: evaluado antes de Fase 0 y después de Fase 1.*

| Principio / restricción | Resultado | Evidencia |
|---|---|---|
| I. Aislamiento por cliente | PASS | Datos en la base del tenant; el gateway deriva el tenant del token, nunca del cuerpo, y antepone el tenant a cada identificador de Novu. |
| II. Stateless global, stateful aislado | PASS | Novu, gateway y página son globales. Las preferencias y el historial de envíos viven en el tenant. |
| III. Medusa es la verdad del estado | PASS | Los eventos nacen de transiciones aceptadas; Novu no decide estados. |
| IV. Idempotencia en base de datos | PASS | Restricciones únicas por hecho y por evento, destinatario y canal. |
| V. Orquestación del operador | PASS | Los workflows de Novu son plantillas versionadas; el comerciante no accede a Novu. |
| VI. Suspensión reversible | PASS | El gateway corta los envíos sin borrar datos ni credenciales. |
| VII. Idioma | PASS | Código en inglés; textos en archivos de traducción. |
| VIII. Secretos | PASS | Credenciales solo en Novu, cifradas; la base guarda una referencia. Clave y tokens por entorno o gestor de secretos. |
| 2.4 Docker y `.venv` | PASS | Novu y la página tienen definición Docker; no hay proyectos Python nuevos. |
| 3.6 Notificaciones | PASS | Credenciales en Novu y preferencias en la base del tenant, según la Constitución 1.5.0. |

**Resultado del gate**: PASS, sin excepciones. La Constitución 1.5.0, aprobada el 2026-12-23, ubica las
preferencias en la base del tenant.

## Cambios en funcionalidades existentes

- **SPEC-001**: `prepare_secrets` genera `notifications_gateway_token` y `tracking_link_secret`; un
  paso nuevo `notifications_setup`, posterior a `initial_users`, registra el tenant en el gateway y
  publica su ruta de seguimiento. El rollback elimina ambas cosas y sus integraciones de Novu. Los
  tenants existentes se actualizan con una tarea que recrea el contenedor con las variables nuevas.
- **SPEC-002**: una tarea periódica detecta entregas agotadas en Convoy y las informa al tenant.
- **SPEC-003**: `insertCreationHistory` y `applyTransitionWithClient` insertan el evento en la misma
  transacción. No cambian sus contratos ni respuestas.
- **SPEC-008** (futura): deberá llamar a las operaciones de suspensión y reactivación del registro del
  gateway. Hasta entonces se cubren con pruebas y con `tenants.status`.
- **Documento Técnico**: la sección de topología ubica a Novu en `postgres-plataforma`; usa MongoDB.
  Se corrige durante la implementación.

## Estructura del Proyecto

### Documentación (esta funcionalidad)

```text
specs/004-order-notifications/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── checklists/requirements.md
├── contracts/
│   ├── notification-rules.md
│   ├── gateway.openapi.yaml
│   ├── medusa-notifications.openapi.yaml
│   └── public-tracking.openapi.yaml
└── tasks.md              # Fase 2 (/speckit-tasks), no creado aquí
```

### Código fuente (raíz del repositorio)

```text
apps/medusa-tenant/src/
├── migrations/Migration20260101000003.ts
├── services/notifications/
│   ├── events.ts            # inserción transaccional
│   ├── recipients.ts        # consumidores y usuarios del comerciante
│   ├── channel-resolution.ts
│   ├── content.ts           # textos desde i18n
│   ├── dispatcher.ts        # envío, reintentos, vencimiento y resultados
│   ├── gateway-client.ts
│   └── tracking-links.ts
├── jobs/notification-dispatch.ts
├── api/internal/notifications/
├── api/public/tracking/
└── i18n/es-AR.json

apps/admin-api/src/admin_api/
├── api/internal/notifications.py
├── domain/notifications.py
├── schemas/notifications.py
├── integrations/novu.py
├── services/notifications/{gateway,credentials,lifecycle,ingestion_failures}.py
├── workers/notification_tasks.py
└── db/migrations/versions/0005_create_notification_gateway.py

apps/tracking-page/          # página estática global (Vite + @novu/js, servida por nginx)
automation/novu/workflows/   # 4 workflows versionados
infra/compose/docker-compose.yml
docs/runbooks/notifications.md
```

**Structure Decision**: se extienden los dos proyectos existentes. Se agrega `apps/tracking-page`
porque el consumidor no tiene ninguna interfaz y el Panel Usuario es del comerciante. Es una página
estática y global, según el principio II.

## Seguimiento de Complejidad

| Desvío o complejidad | Por qué se necesita | Alternativa más simple descartada |
|---|---|---|
| Preferencias en la base del tenant (Constitución 1.5.0, 3.6) | Los valores por defecto distinguen "nunca eligió" de "eligió", dependen de la conexión y exigen elección explícita para SMS y Telegram. Además son datos de cada tenant (principio I). | Guardarlas en Novu: consultar otra API en cada decisión, sin esa distinción, y datos de todos los tenants en un almacén común. |
| Gateway en `admin-api` | La clave de Novu da acceso a todos los tenants de su entorno. | Darla a cada Medusa: un contenedor comprometido expondría a todos los clientes. |
| Reintentos propios | Novu intenta cada envío una sola vez. | Confiar en Novu: incumple FR-023. |
| Novu suma MongoDB y varios contenedores | Novu está fijado por la Constitución y MongoDB es su almacenamiento. | Ninguna sin enmienda. |
| Proyecto `apps/tracking-page` | La spec incluye la página del consumidor. | Servirla desde cada Medusa: repite el frontend por tenant y mezcla responsabilidades. |

## Riesgos que se validan primero

La implementación debe empezar con un smoke contra Novu Community 3.22.0, porque la documentación
consultada no confirma todo para esa edición:

1. Contexts, disponibles o no en la edición Community.
2. Trigger con `integrationIdentifier` inexistente: debe fallar y no usar la integración primaria.
3. `isOnline` y consulta de mensajes por `transactionId`.
4. Tokens de suscriptor para la bandeja, documentados desde 3.22.0 y desactivados por defecto.
5. Vinculación de Telegram en una instalación local sin URL pública.

El diseño no depende del punto 1: el aislamiento se apoya en identificadores por tenant. Un fallo en
los puntos 2 a 4 obliga a revisar D3, D6 o D8 antes de seguir.

## Re-evaluación post-diseño

Los contratos y el modelo mantienen todos los principios en PASS, sin excepciones.

**Fuera de alcance de este plan**: UI del Panel Usuario (SPEC-006), proceso de suspensión (SPEC-008),
push nativo, plantillas editables y avisos al operador.
