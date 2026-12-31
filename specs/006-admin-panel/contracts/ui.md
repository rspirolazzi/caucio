# Contrato: pantallas del Panel Admin

**API**: [admin-panel.openapi.yaml](admin-panel.openapi.yaml), más las operaciones existentes de
[altas](../../001-tenant-provisioning/contracts/), [ingesta](../../002-webhook-ingestion/contracts/),
[estados](../../003-order-state-management/contracts/) y [licencias](../../005-license-suspension/contracts/).
**Marca**: [brand/brand.md](../../../brand/brand.md)

| Ruta | Contenido | Historia |
|---|---|---|
| `/login`, `/setup` | Ingreso y configuración inicial | 1 |
| `/tenants` | Listado, búsqueda, filtros y páginas. Los filtros quedan en la dirección | 2 |
| `/tenants/new` | Alta | 3 |
| `/tenants/{id}` | Resumen: datos, avance del alta, salud y referencias | 2, 3 |
| `/tenants/{id}/license` | Plan, suspensión, reactivación, pasos e historial | 4 |
| `/tenants/{id}/channels` | Canales, conexión real o formato de prueba, dirección, plantilla, secreto y cambios | 5 |
| `/tenants/{id}/users` | Usuarios y contraseñas temporales | 6 |
| `/tenants/{id}/ingestion` | Cantidades, entregas y alertas | 7 |
| `/tenants/{id}/order-states` | Estados de pedido, solo consulta | 2 |
| `/operators` | Operadores | 8 |
| `/activity` | Actividad, con filtros por comercio, autor y fecha | 8 |

## Reglas comunes

1. **Permisos**: con rol de lectura no se muestran acciones. La API las rechaza de todos modos.
2. **Confirmaciones**: nombran lo afectado, explican la consecuencia y el botón dice la acción, por ejemplo
   "Suspender Pizzería Sur". Nunca "Aceptar". Se piden para suspender, reactivar, quitar, desactivar o desconectar un canal,
   revocar un usuario y desactivar o restablecer un operador.
3. **Suspender** exige motivo y escribir el nombre del comercio.
4. **Envíos**: el botón se desactiva mientras espera. El alta usa una clave de idempotencia que se conserva
   hasta tener respuesta.
5. **Avance**: consulta cada 2 segundos mientras haya algo en curso. Se detiene al terminar o al ocultar la
   pestaña, y se retoma al volver.
6. **Sesión vencida**: el ingreso aparece encima de la página, sin perder lo escrito. La acción no se repite
   sola.
7. **Datos no disponibles**: cada sección falla por separado, dice qué servicio no respondió y ofrece
   reintentar. Nunca muestra ceros ni listas vacías en su lugar.
8. **Errores**: el texto sale del código de error, en español, con qué hacer. Debajo va la referencia
   (`X-Correlation-ID`). Un código desconocido usa un texto general. No se muestra `detail`, `error_message` ni
   `last_error`.
9. **Datos cambiados** (`409 STALE_DATA`): se avisa, se muestra el valor actual y no se reenvía.
10. **Contraseñas temporales, secretos y códigos de recuperación**: viven solo en la memoria de esa pantalla. Al
    cerrarla no se pueden recuperar, y se avisa antes.
11. **Estados**: ícono y texto, nunca solo color. Los canales usan el chip neutro de la marca.
12. **Teclado**: todo se opera con teclado, el foco es visible y los diálogos lo retienen y lo devuelven.
13. **Textos**: en `src/i18n/es-AR.json`. Una prueba verifica que cada código de error de la API tenga el suyo.

14. **Cuenta propia**: cambiarse el rol o desactivarse avisa que la sesión se cierra y lleva al ingreso.
    Restablecer el acceso propio no se ofrece. Las acciones sobre el único administrador activo tampoco, y se
    explica por qué.

## Seguridad de la página

`Content-Security-Policy` con un valor único por respuesta para los scripts, `connect-src 'self'` y
`frame-ancestors 'none'`. No se usan atributos `style`, porque esa política los bloquea. Además,
`Referrer-Policy: no-referrer` y `X-Content-Type-Options: nosniff`. Nada se
guarda en `localStorage` ni `sessionStorage`.
