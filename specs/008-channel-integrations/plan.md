# Plan de Implementación: Integraciones por canal

**Rama**: `feat/spec-007-channel-integrations` | **Fecha**: 2026-12-29 | **Spec**: [spec.md](spec.md)

**Entrada**: [spec.md](spec.md) — SPEC-007. Depende de SPEC-002, SPEC-003, SPEC-005, SPEC-006 y SPEC-008.

## Resumen

Rappi y PedidosYa se conectan en los dos sentidos. Hacia adentro, sus avisos pasan por Convoy y n8n como hasta ahora, con una
plantilla propia por canal. Hacia afuera, el Medusa de cada comercio guarda lo que decidió la persona y un servicio nuevo,
`channel-gateway`, se lo dice al canal.

Ese servicio también recibe los avisos de Rappi, porque Convoy no sabe comprobar su firma ni responder su control de
disponibilidad. Un simulador aparte reemplaza a los canales hasta tener acceso.

Las decisiones están en [research.md](research.md), el modelo en [data-model.md](data-model.md), los contratos en
[contracts/](contracts/) y la validación en [quickstart.md](quickstart.md).

## Contexto Técnico

**Lenguaje/Versión**: Python 3.12 (`admin-api`, `channel-gateway`, simulador); TypeScript 5 con Medusa 2.25.3; JavaScript en
n8n; Next.js y Expo SDK 58 en los paneles.

**Dependencias principales**: ninguna nueva en los proyectos existentes. El simulador usa FastAPI y httpx.

**Almacenamiento**: PostgreSQL de plataforma (una tabla) y de cada comercio (dos tablas y tres columnas). Redis para los límites
de cada canal.

**Testing**: pytest con PostgreSQL real; `node --test` para los traductores; Jest y Playwright para los paneles; el simulador
para el recorrido completo.

**Target Platform**: contenedores Linux; navegadores y Android para el Panel Usuario.

**Project Type**: servicios y dos aplicaciones ya existentes, más un simulador.

**Performance Goals**: pedido visible en menos de 10 s (SC-001) y respuesta confirmada en menos de 5 s (SC-002), en el 95 % de los
casos; recuperación en menos de 5 minutos (SC-005).

**Constraints**: Rappi da 4 minutos para responder, pide 45 s entre consultas y 98 % de solicitudes correctas; PedidosYa, 60
solicitudes por minuto. Las claves no salen de la plataforma.

**Scale/Scope**: hasta 5 comercios en el MVP, 2 canales, 500 pedidos por día cada uno.

## Chequeo de Constitución

*GATE: evaluado antes de Fase 0 y después de Fase 1.*

| Principio / restricción | Resultado | Evidencia |
|---|---|---|
| I. Aislamiento por cliente | PASS | Source, workflow, claves y local propios por comercio y canal. El comercio sale siempre del token, nunca del pedido |
| II. Stateless global, stateful aislado | PASS | `channel-gateway` es global y no guarda pedidos. Las acciones viven en la base del comercio |
| III. Medusa es la verdad del estado | PASS | El estado cambia solo en Medusa. n8n traduce los avisos |
| IV. Idempotencia en base de datos | PASS | Se conserva la clave del pedido. Índices únicos para las acciones |
| V. Orquestación del operador | PASS | Plantillas versionadas. El comerciante no carga claves ni ve workflows |
| VI. Suspensión reversible | PASS | Suspender apaga la disponibilidad y conserva la conexión |
| VII. Idioma | PASS | Código en inglés, textos en los archivos de idioma |
| VIII. Secretos | PASS | En el gestor, rotables, nunca visibles ni en registros |
| Canales con sandbox o mocks | PASS | Simulador, hasta tener acceso |

**Resultado del gate**: PASS, sin excepciones. No hace falta enmendar la Constitución.

**Aclaración sobre III**: el mapeo se hace en n8n también al recuperar pedidos, porque la recuperación entra por el mismo camino.
`channel-gateway` solo interpreta el estado de un pedido puntual para saber si una acción ya se aplicó, y Medusa decide.

## Cambios en funcionalidades existentes

- **SPEC-002**: Rappi entra por `channel-gateway`. Los perfiles dependen del canal y del formato. `POST /internal/orders` suma
  campos opcionales, y un suceso sin efecto deja de borrar `channel_status`.
- **SPEC-003**: con el canal conectado, salir de Creado y cancelar pasan por la acción del canal. `/transitions` los rechaza.
- **SPEC-004**: cuatro avisos nuevos. No se notifica a compradores con datos ocultos.
- **SPEC-005**: conexión del canal en la pantalla de Canales, y sus pasos entre los cambios de canal.
- **SPEC-006**: aceptar, rechazar y datos de entrega. Cambia la regla "nada de esto se informa al canal de venta".
- **SPEC-008**: la ruta de Rappi sigue publicada con el comercio suspendido, para informar que no está disponible.
- **Comercios existentes**: necesitan la imagen nueva de Medusa y su contenedor recreado. Los canales siguen en formato de prueba
  hasta conectarlos.
- **Documentos**: Documento Técnico, SPECS.md, los README y dos runbooks: `webhook-ingestion.md` y uno nuevo,
  `channel-integrations.md`.

## Estructura del Proyecto

### Documentación (esta funcionalidad)

```text
specs/008-channel-integrations/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── checklists/requirements.md
├── contracts/
│   ├── channel-events.md
│   ├── channel-actions.md
│   ├── channel-gateway.openapi.yaml
│   ├── panels.md
│   └── simulator.md
└── tasks.md
```

### Código fuente (raíz del repositorio)

```text
apps/admin-api/src/admin_api/
├── gateway_main.py                        # entrada de channel-gateway
├── api/gateway/{webhooks,actions}.py
├── api/v1/admin_connections.py
├── domain/connections.py
├── integrations/channels/{base,rappi,pedidosya}.py
├── services/connections/{credentials,connect,actions,reconciliation}.py
├── services/ingestion/channel_profiles.py # perfiles por formato
├── services/channels/runner.py            # connect y disconnect
├── integrations/{n8n,traefik,fakes}.py
├── workers/channel_tasks.py
└── db/migrations/versions/0008_….py

automation/n8n/
├── templates/{rappi-v1,pedidosya-v1}.json
└── channels/{rappi,pedidosya}/            # traductor, fixtures y pruebas

apps/medusa-tenant/src/
├── services/channel-actions/{rules,store,dispatcher,gateway-client}.ts
├── services/{order-ingestion,order-state-transitions}.ts
├── services/panel/orders.ts
├── services/notifications/{events,content}.ts
├── api/panel/orders/[order_id]/channel-actions/…
├── jobs/channel-action-dispatch.ts
└── migrations/Migration20260101000007.ts

apps/user-panel/src/components/orders/     # aceptar, rechazar, plazo y entrega
apps/admin-panel/src/components/tenants/   # conexión del canal
apps/channel-simulator/                    # proyecto nuevo
infra/compose/docker-compose.yml           # channel-gateway y perfil simulator
docs/runbooks/channel-integrations.md
```

**Structure Decision**: el código de los canales va en `admin-api`, que ya maneja Convoy, n8n y los secretos, con otro punto de
entrada. El simulador es un proyecto aparte para que no llegue a producción.

## Seguimiento de Complejidad

| Desvío o complejidad | Por qué se necesita | Alternativa más simple descartada |
|---|---|---|
| Servicio `channel-gateway` | Firma y `PING` de Rappi; reiniciar `admin-api` no debe apagar locales | Rutas en `admin-api`: cada reinicio apaga a todos |
| Acciones guardadas y reintentadas | FR-012 a FR-015 | Llamar al canal en la misma solicitud: una respuesta perdida deja el pedido en duda |
| `channel_early_event` | Los avisos llegan desordenados | Que Convoy reintente: se pierde al agotar los intentos |
| Simulador como proyecto | No hay acceso a ningún canal, y FR-027 | Respuestas fijas en las pruebas: no sirven para la demo ni para el ciclo completo |

## Riesgos que se validan primero

1. **Convoy**: combinar tres datos de PedidosYa como identificador, y conservar los números y acentos del cuerpo. La versión
   instalada debe comportarse como el código leído. Si falla: PedidosYa también entra por `channel-gateway`.
2. **n8n**: insertar el traductor en la plantilla y que corra igual que en las pruebas.
3. **Acción y aviso a la vez**: el canal informa la aceptación antes de contestarla. Una sola transición, con la persona como
   autora de la acción.
4. **Tiempo**: aceptar confirmado en menos de 5 s con el ciclo de envío y consulta reales.
5. **Memoria**: el equipo de desarrollo tiene poco margen. `channel-gateway` y el simulador deben entrar en 150 MB cada uno.

## Orden recomendado

1. Riesgos y base común: migraciones, clientes de canal, simulador mínimo y `channel-gateway`.
2. Historia 1: recibir. Conexión creada por un script de prueba.
3. Historia 2: aceptar y rechazar.
4. Historia 3: resto del ciclo. Con esto funciona de punta a punta.
5. Historia 4: conexión desde el Panel Admin.
6. Historia 5: recuperación.
7. Historia 6: página y fallas del simulador. Una parte ya existe desde el punto 1.
8. Carga, privacidad, accesibilidad, documentos y revisión final.

## Re-evaluación post-diseño

Los contratos y el modelo mantienen todos los principios en PASS, sin excepciones.

**Fuera de este plan**: el trámite de acceso, la validación con los canales reales y los demás canales.
