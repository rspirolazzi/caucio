# Quickstart: validación de notificaciones

Guía para comprobar SPEC-004 de punta a punta una vez implementada. Contratos en
[contracts/](contracts/), estados en [data-model.md](data-model.md).

## Requisitos

- Docker con Compose y el `.venv` de `apps/admin-api`.
- Un bot de Telegram de pruebas y un buzón SMTP de pruebas.
- Variables nuevas en `apps/admin-api/.env`, con sus placeholders en `.env.example`: `NOVU_BASE_URL`,
  `NOVU_SECRET_KEY`, `NOVU_APPLICATION_IDENTIFIER`, `NOVU_PUBLIC_API_URL`, `NOVU_PUBLIC_WS_URL`,
  `NOVU_JWT_SECRET`, `NOVU_STORE_ENCRYPTION_KEY` (32 caracteres), credenciales de su MongoDB,
  `PLATFORM_SMTP_*`, `TRACKING_HOST` y `TRACKING_BASE_URL`.

## 1. Pruebas automáticas

```bash
cd apps/admin-api
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m ruff check src tests
.venv/Scripts/python -m mypy src
```

```bash
cd apps/medusa-tenant && npx tsc --noEmit
cd apps/tracking-page && npm test && npm run build
```

Esperado: todo pasa y la suite previa de SPEC-001 a 003 no cambia de resultado. En Linux, el
intérprete es `.venv/bin/python`.

## 2. Levantar el stack

```bash
docker compose --env-file apps/admin-api/.env \
  -f infra/compose/docker-compose.yml --profile integrations up --build -d
```

La primera vez, crear la organización en el dashboard de Novu, copiar la clave al `.env`, desactivar
el registro de usuarios y ejecutar el bootstrap de workflows. Repetir el bootstrap no debe duplicar
nada.

## 3. Smoke previo de Novu

Ejecutar antes de implementar el resto. Registrar los resultados en `docs/runbooks/notifications.md`.

| Prueba | Esperado |
|---|---|
| Trigger con context `tenant` | Aceptado; si no, el diseño sigue sin contexts |
| Email con `integrationIdentifier` inexistente y una integración primaria activa | Falla y la primaria no envía |
| Mensajes por `transactionId` | Devuelve estado y error |
| Repetir el mismo `Idempotency-Key` | Un solo mensaje |
| Token de suscriptor y bandeja conectada | `isOnline` pasa a verdadero |
| Vincular Telegram sin URL pública | Funciona, o se registra el `chat_id` por API |

## 4. Escenarios

Usar dos tenants, A y B, provisionados según el
[quickstart de SPEC-001](../001-tenant-provisioning/quickstart.md).

| # | Acción | Esperado | Cubre |
|---|---|---|---|
| 1 | Cargar SMTP en A y pedir una prueba | Llega con el remitente de A; ninguna respuesta ni log contiene la clave | Historia 2, SC-005, SC-008 |
| 2 | Repetir como `write` | `403` | FR-014 |
| 3 | Pasar un pedido a `IN_PREPARATION` sin la página abierta | Un email con el label en español y el enlace | Historia 1 |
| 4 | Abrir el enlace y avanzar el pedido | Aviso en la bandeja en menos de 2 s y ningún email | SC-001 |
| 5 | Reenviar el mismo evento de ingesta | Ningún aviso nuevo | SC-003 |
| 6 | Avanzar un pedido sin contacto | La transición se guarda y queda `unavailable` | FR-008 |
| 7 | Elegir Telegram en la página y avanzar | Llega solo por Telegram | Historia 4 |
| 8 | Dejar inaccesible el SMTP con email y Telegram elegidos | Telegram llega; email se reintenta | Historia 5, SC-004 |
| 9 | Detener Novu, avanzar el pedido y reiniciar Novu | La transición no se demora y el aviso llega después | FR-004 |
| 10 | Avanzar dos estados con Novu detenido | Solo se envía el último; el otro queda `expired` | FR-026 |
| 11 | Cancelar un pedido | Un aviso de cancelación al consumidor y uno a cada `admin` y `write` | Historia 3 |
| 12 | Agotar una entrega de Convoy varias veces | Un solo aviso agrupado al comerciante | FR-021 |
| 13 | Pedir a A un pedido o enlace de B | `404` o `410`, sin datos | SC-006 |
| 14 | Revocar el enlace o alterar el token | `410` | SC-011 |
| 15 | Suspender A, avanzar un pedido y reactivar | Ningún aviso, ni durante ni después; queda `suspended` | SC-010 |

## 5. Rendimiento

Con 5 tenants y 100 transiciones con la página abierta, medir desde `occurred_at` hasta la recepción:
p95 menor a 2 s para el consumidor y a 5 s para el comerciante. La medición no debe durar más de un
minuto.

## 6. Limpieza

Eliminar los tenants de prueba y comprobar que Novu no conserva integraciones con su identificador.
Revocar el bot y las credenciales de prueba.
