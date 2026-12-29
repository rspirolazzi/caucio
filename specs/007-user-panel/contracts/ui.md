# Contrato: pantallas del Panel Usuario

**API**: [user-panel.openapi.yaml](user-panel.openapi.yaml) | **Marca**: [brand/brand.md](../../../brand/brand.md)

Las direcciones empiezan con el comercio: `http://app.localhost/pizzeria-demo/orders`.

| Ruta | Contenido | Rol | Historia |
|---|---|---|---|
| `/`, `/{comercio}/login` | Ingreso, con el comercio recordado | — | 1 |
| `/{comercio}/password` | Contraseña nueva obligatoria | — | 1 |
| `/{comercio}/orders` | Lista, filtros y búsqueda | Todos | 2 |
| `/{comercio}/orders/{id}` | Detalle, historial, próximo estado y enlace | Todos | 2, 3, 6 |
| `/{comercio}/customers`, `/{id}` | Compradores y sus pedidos | Todos | 8 |
| `/{comercio}/notices` | Avisos | `write` | 4 |
| `/{comercio}/account` | Contraseña, correo, sonido y sesiones | Todos | 1, 4 |
| `/{comercio}/settings/users` | Equipo | `admin` | 5 |
| `/{comercio}/settings/channels` | Avisos a compradores y su registro | `admin` | 6 |
| `/{comercio}/settings/states` | Estados propios | `admin` | 7 |

En pantallas angostas la navegación va abajo: Pedidos, Compradores, Avisos y Más (`/{comercio}/more`), que reúne la
configuración y la cuenta. Quien no configura nada ve Mi cuenta en su lugar. Desde 900 px va al costado, y la lista
y el detalle se ven juntos.

## Reglas comunes

1. **Avanzar un pedido** desde la lista: abrirlo, tocar el próximo estado y, si es un cierre, confirmar. Son 3 toques
   como máximo (SC-004).
2. **Cancelar y marcar como fallido** exigen confirmar. El texto dice que no se puede deshacer y que hay que hacerlo
   también en el canal, por su nombre.
3. **Confirmaciones**: nombran lo afectado y el botón dice la acción, nunca "Aceptar".
4. **Actualización**: cada 3 segundos, sin mover la lista. Si alguien bajó y entran pedidos, aparece "3 pedidos nuevos"
   en lugar de correr el contenido.
5. **Sin conexión**: tras dos consultas fallidas aparece "Sin conexión. Actualizado a las 14:32" y se desactivan las
   acciones. Al volver, se actualiza sola.
6. **Error de carga**: nunca se muestra como una lista vacía.
7. **Sesión vencida**: se pide ingresar y se vuelve al mismo lugar, conservando lo escrito. La acción no se repite sola.
8. **Suspensión**: una pantalla única con el contacto de soporte. Los datos dejan de verse.
9. **Errores**: el texto sale del código, en español, con qué hacer y la referencia. Una prueba exige un texto para cada
   código.
10. **Contraseñas temporales y credenciales**: solo en la memoria de esa pantalla. Se avisa antes de cerrarla.
11. **Avisos en pantalla**: uno a la vez. Varios pedidos juntos dicen "4 pedidos nuevos". El sonido se activa desde la
    cuenta, donde se puede probar.
12. **Estados y canales**: siempre con texto. Los canales usan el chip neutro de la marca.
13. **Compartir enlace**: hoja de compartir en Android y en navegadores que la tengan; si no, copiar.
14. **Datos en el equipo**: solo el comercio y, en Android, la sesión. Nada de pedidos en `localStorage`, archivos ni
    caché.
15. **Accesibilidad**: todo con teclado en la web, foco visible, nombres para lector de pantalla y objetivos táctiles de
    44 px. Los avisos nuevos se anuncian.
16. **Fechas e importes**: en la hora del equipo y en la moneda del pedido. Sin moneda, solo el número y "moneda no
    informada".
