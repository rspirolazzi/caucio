# Especificación de Funcionalidad: Panel Admin

**Rama de funcionalidad**: `006-admin-panel`

**Creado**: 2026-12-27

**Estado**: Borrador

**Entrada**: SPEC-005 "Panel Admin (control plane)" de [SPECS.md](../../SPECS.md), interpretada junto con
la [Constitución](../../.specify/memory/constitution.md) 2.0.0 (sección 3.2) y el
[Documento Técnico](../../docs/TECHNICAL_DOCUMENT.md).

**Alcance de esta especificación**: define el panel web interno con el que el operador administra los
comercios, sus canales, sus usuarios y sus licencias, y el acceso de los operadores a ese panel. Reúne en
pantallas lo que ya existe (alta, ingesta, licencias) y agrega lo que falta: listado de comercios,
modificación de datos y canales, gestión de usuarios y cuentas de operador. No define el Panel Usuario
(SPEC-006) ni los reportes (SPEC-009).

El número de carpeta (006) es correlativo y no coincide con el número de SPECS.md (SPEC-005).

## Clarifications

### Session 2026-12-27

- Q: ¿Cómo entran los operadores? → A: Con cuentas propias de la plataforma: correo, contraseña y un
  segundo factor obligatorio con una app autenticadora.
- Q: ¿Qué roles tienen los operadores? → A: Dos: administrador, que puede hacer todo, y lectura, que solo
  consulta.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia de usuario 1 — Entrar al panel de forma segura (Prioridad: P1)

Como operador, quiero entrar con mi propia cuenta y un segundo factor, para que nadie más pueda
administrar los comercios.

**Por qué esta prioridad**: el panel puede cortar el servicio de cualquier comercio. No puede publicarse
sin un acceso seguro.

**Prueba independiente**: crear el primer operador, entrar, configurar el segundo factor y verificar que
sin sesión, sin segundo factor o con rol de lectura no se puede cambiar nada.

**Escenarios de aceptación**:

1. **Dada** una instalación nueva, **cuando** quien administra el servidor crea el primer operador,
   **entonces** esa cuenta tiene rol administrador y una contraseña temporal.
2. **Dado** un operador que entra por primera vez, **cuando** usa su contraseña temporal, **entonces**
   debe cambiarla y configurar el segundo factor antes de ver cualquier dato.
3. **Dado** un operador con la cuenta configurada, **cuando** ingresa contraseña y código correctos,
   **entonces** accede al panel.
4. **Dado** un dato de acceso incorrecto, **cuando** intenta entrar, **entonces** se rechaza sin revelar
   cuál falló ni si la cuenta existe.
5. **Dado** un operador de lectura, **cuando** intenta una acción que modifica algo, por la pantalla o por
   fuera de ella, **entonces** se rechaza.
6. **Dado** un operador con la sesión abierta, **cuando** otro administrador lo desactiva, **entonces** su
   próxima acción se rechaza.

---

### Historia de usuario 2 — Ver los comercios y su estado (Prioridad: P1)

Como operador, quiero ver todos los comercios y el detalle de cada uno, para saber qué está funcionando y
qué necesita atención.

**Por qué esta prioridad**: hoy no hay ninguna forma de listar los comercios. Es la entrada a todas las
demás tareas.

**Prueba independiente**: con comercios en distintos estados, filtrarlos, abrir uno y comparar sus datos
con los reales.

**Escenarios de aceptación**:

1. **Dados** varios comercios, **cuando** se abre el listado, **entonces** cada uno muestra nombre, país,
   plan, estado, fecha de alta y cantidad de canales activos.
2. **Dado** el listado, **cuando** se filtra por país, plan o estado, o se busca por nombre, **entonces**
   muestra solo los que coinciden.
3. **Dado** un comercio, **cuando** se abre su detalle, **entonces** muestra sus canales, usuarios,
   licencia, referencias en cada servicio y la última comprobación de salud con su fecha.
4. **Dado** un comercio con un componente caído, **cuando** el operador pide comprobar su salud,
   **entonces** ve qué componente falla.
5. **Dado** un filtro sin coincidencias o una plataforma sin comercios, **cuando** se abre el listado,
   **entonces** se explica la situación y se ofrece el paso siguiente.

---

### Historia de usuario 3 — Dar de alta un comercio y seguir su avance (Prioridad: P1)

Como operador, quiero dar de alta un comercio desde un formulario y ver cómo avanza, para no usar
herramientas técnicas.

**Por qué esta prioridad**: es el inicio de la relación con cada cliente.

**Prueba independiente**: completar el alta, seguir los pasos hasta `active`, provocar una falla en otra
alta y reintentarla desde el panel.

**Escenarios de aceptación**:

1. **Dado** el formulario de alta, **cuando** se completan nombre, país, plan, canales y usuarios
   iniciales, **entonces** se crea el comercio y se muestra el avance paso a paso.
2. **Dado** un plan elegido, **cuando** se seleccionan más canales que los permitidos, **entonces** el
   formulario indica el límite y no permite enviar.
3. **Dada** un alta en curso, **cuando** cambia de paso, **entonces** la pantalla se actualiza sola.
4. **Dada** un alta fallida, **cuando** se abre el comercio, **entonces** muestra el paso que falló, un
   motivo entendible y las opciones de reintentar el alta o la limpieza, según corresponda.
5. **Dado** un doble clic o un corte de red al enviar, **cuando** se repite el envío, **entonces** se crea
   un solo comercio.
6. **Dado** un comercio que ya opera, **cuando** se cambia su nombre, **entonces** el nombre nuevo se ve en
   todo el panel, su identificador público no cambia y los pedidos siguen entrando.

---

### Historia de usuario 4 — Suspender, reactivar y cambiar de plan (Prioridad: P1)

Como operador, quiero manejar la licencia de un comercio con botones, para actuar rápido y con la
seguridad de no equivocarme de comercio.

**Por qué esta prioridad**: es la herramienta de cobro del MVP. La operación ya existe, pero sin pantalla.

**Prueba independiente**: suspender un comercio, reactivarlo y cambiar su plan desde el panel, y retomar
una operación incompleta.

**Escenarios de aceptación**:

1. **Dado** un comercio activo, **cuando** se pulsa "Suspender", **entonces** se explican las
   consecuencias y se exige un motivo y una confirmación con el nombre del comercio.
2. **Dada** una suspensión confirmada, **cuando** se ejecuta, **entonces** se ve el avance y, al terminar,
   el comercio figura como suspendido.
3. **Dado** un comercio suspendido, **cuando** se confirma "Reactivar", **entonces** vuelve a operar sin
   configurar nada.
4. **Dada** una operación incompleta, **cuando** se abre el comercio, **entonces** se ven los pasos
   pendientes y un botón para reintentar.
5. **Dado** un cambio de plan que supera el límite nuevo, **cuando** se confirma, **entonces** se informa
   cuántos canales hay que desactivar y no cambia nada.
6. **Dado** un comercio con cambios de licencia, **cuando** se abre su historial, **entonces** muestra
   autor, fecha, motivo y resultado de cada uno.
7. **Dada** una licencia modificada por fuera de la plataforma, **cuando** se abre el comercio,
   **entonces** se muestra la diferencia.

---

### Historia de usuario 5 — Administrar los canales de un comercio (Prioridad: P2)

Como operador, quiero agregar, quitar, configurar y pausar los canales de un comercio que ya opera, para
acompañar sus cambios sin darlo de alta de nuevo.

**Por qué esta prioridad**: hoy los canales quedan fijos en el alta. El comercio puede operar con ellos,
pero no crecer.

**Prueba independiente**: agregar un canal a un comercio activo, cargar su secreto, recibir un pedido,
quitarlo y verificar que los demás canales no se interrumpieron.

**Escenarios de aceptación**:

1. **Dado** un comercio por debajo de su límite, **cuando** se agrega un canal, **entonces** queda
   pendiente de credenciales y muestra la dirección que hay que registrar en ese canal.
2. **Dado** un canal pendiente, **cuando** se carga su secreto, **entonces** empieza a recibir pedidos y el
   secreto no vuelve a mostrarse.
3. **Dado** un canal configurado, **cuando** se desactiva y se vuelve a activar, **entonces** conserva su
   configuración.
4. **Dado** un canal, **cuando** se confirma quitarlo, **entonces** deja de recibir pedidos, se elimina su
   configuración y los pedidos ya recibidos se conservan.
5. **Dado** un comercio en su límite, **cuando** se intenta agregar un canal, **entonces** se rechaza e
   informa el límite.
6. **Dado** cualquier cambio en un canal, **cuando** se aplica, **entonces** los demás canales siguen
   recibiendo pedidos.
7. **Dado** un servicio que no responde, **cuando** se agrega o se quita un canal, **entonces** se ve que
   quedó incompleto y se puede reintentar.

---

### Historia de usuario 6 — Administrar los usuarios de un comercio (Prioridad: P2)

Como operador, quiero crear y revocar los usuarios de un comercio y entregarles su acceso, para que puedan
entrar a su panel.

**Por qué esta prioridad**: hoy el alta genera contraseñas temporales que nadie puede entregar. Cobra
valor completo con el Panel Usuario (SPEC-006).

**Prueba independiente**: crear usuarios hasta el límite, verificar que el cuarto se rechaza, comprobar
que una contraseña temporal funciona y revocar un usuario sin afectar al resto.

**Escenarios de aceptación**:

1. **Dado** un comercio con menos de 3 usuarios, **cuando** se crea uno con correo y rol, **entonces** se
   muestra su contraseña temporal una sola vez.
2. **Dado** un comercio con 3 usuarios, **cuando** se intenta crear otro, **entonces** se rechaza e informa
   el límite.
3. **Dado** un usuario creado en el alta o que perdió su acceso, **cuando** se le genera una contraseña
   nueva, **entonces** la anterior deja de servir y la nueva se muestra una sola vez.
4. **Dado** un usuario con contraseña temporal, **cuando** entra por primera vez, **entonces** debe
   cambiarla antes de operar.
5. **Dado** un usuario con la sesión abierta, **cuando** se confirma su revocación, **entonces** su próxima
   acción se rechaza, los demás no se ven afectados y queda un lugar libre.
6. **Dado** un usuario `read`, **cuando** se cambia su rol a `write`, **entonces** el permiso nuevo se aplica
   desde su próxima acción.

---

### Historia de usuario 7 — Revisar la entrada de pedidos (Prioridad: P2)

Como operador, quiero ver si los pedidos de un comercio están entrando bien, para detectar un problema
antes de que el comercio reclame.

**Por qué esta prioridad**: la información ya existe, pero hoy solo se consulta con herramientas técnicas.

**Prueba independiente**: enviar pedidos correctos, rechazados y con un estado desconocido, y encontrarlos
en el panel.

**Escenarios de aceptación**:

1. **Dado** un comercio, **cuando** se abre su ingesta, **entonces** muestra por canal los pedidos
   recibidos, entregados, fallidos y descartados del período elegido.
2. **Dada** la lista de entregas, **cuando** se filtra por canal o resultado, **entonces** muestra las que
   coinciden, sin datos personales de los compradores.
3. **Dado** un estado que la plataforma no reconoce, **cuando** llega en un pedido, **entonces** aparece
   una alerta con el canal y el valor recibido.
4. **Dado** un servicio de ingesta caído, **cuando** se abre la sección, **entonces** se informa que el
   dato no está disponible, sin mostrar ceros, y el resto del panel funciona.

---

### Historia de usuario 8 — Administrar a los operadores (Prioridad: P3)

Como administrador, quiero crear operadores, cambiar su rol y desactivarlos, para controlar quién accede.

**Por qué esta prioridad**: con el primer operador ya se puede trabajar. Hace falta cuando crece el equipo.

**Prueba independiente**: crear un operador de lectura, cambiarlo a administrador, desactivarlo e intentar
desactivar al último administrador.

**Escenarios de aceptación**:

1. **Dado** un administrador, **cuando** crea un operador con correo y rol, **entonces** se muestra su
   contraseña temporal una sola vez.
2. **Dado** un operador que perdió su contraseña o su segundo factor, **cuando** un administrador
   restablece su acceso, **entonces** se cierran sus sesiones y debe configurarlo de nuevo.
3. **Dado** un único administrador activo, **cuando** se intenta desactivarlo o pasarlo a lectura,
   **entonces** se rechaza.
4. **Dada** cualquier acción hecha en el panel, **cuando** un operador abre la actividad, **entonces** ve
   quién la hizo, cuándo, sobre qué comercio y con qué resultado.

### Casos límite

- La sesión vence con un formulario a medio completar: se avisa y se vuelve al mismo lugar después de
  entrar. La acción no se ejecuta sola.
- Dos operadores cambian el mismo comercio a la vez: ninguno pisa al otro sin saberlo. El segundo recibe un
  aviso y ve los datos actuales.
- El operador cierra la pantalla durante un alta o una suspensión: la operación sigue y el avance se ve al
  volver.
- Se intenta suspender un comercio cuyo alta no terminó: la acción no está disponible y se explica por qué.
- Se intenta cambiar canales o crear usuarios en un comercio suspendido: se rechaza hasta reactivarlo. El
  cambio de nombre o de plan sí se permite.
- Se quita un canal con pedidos todavía sin entregar: la confirmación indica cuántos son.
- Se intenta quitar el único canal de un comercio: se rechaza y se ofrece desactivarlo.
- Se vuelve a agregar un canal que se había quitado: se trata como nuevo y hay que cargar su secreto. Los
  pedidos anteriores siguen visibles y no se duplican.
- Se revoca al único usuario `admin` de un comercio: se permite, con un aviso de que nadie podrá
  administrarlo.
- Se pierde la contraseña temporal antes de entregarla: no se puede recuperar; se genera otra.
- El único administrador pierde su segundo factor: quien administra el servidor puede restablecerlo sin
  borrar nada.
- Se repiten contraseñas o códigos incorrectos: la cuenta se bloquea por un tiempo y queda registrado.

## Requisitos *(obligatorio)*

### Requisitos funcionales

**Acceso de operadores**

- **FR-001**: El sistema DEBE tener cuentas propias para los operadores, separadas de las cuentas de los
  comercios. Una cuenta de comercio NO DEBE dar acceso al Panel Admin.
- **FR-002**: El acceso DEBE exigir correo, contraseña y un código de una app autenticadora. El segundo
  factor NO DEBE poder omitirse ni desactivarse.
- **FR-003**: Un operador con contraseña temporal DEBE cambiarla y configurar el segundo factor antes de
  acceder a cualquier dato.
- **FR-004**: Al configurar el segundo factor, el sistema DEBE entregar códigos de recuperación de un solo
  uso, mostrados una única vez.
- **FR-005**: El sistema DEBE bloquear una cuenta durante 15 minutos después de 5 intentos fallidos
  seguidos, contando contraseñas y códigos. Los mensajes NO DEBEN revelar si una cuenta existe.
- **FR-006**: La sesión DEBE cerrarse tras 30 minutos sin actividad y, en todos los casos, a las 12 horas.
  La actualización automática de una pantalla NO DEBE contar como actividad.
- **FR-007**: Cerrar sesión, desactivar una cuenta, cambiar su rol o restablecer su acceso DEBE tener
  efecto desde la acción siguiente, incluso en sesiones ya abiertas.
- **FR-008**: El primer administrador DEBE crearse desde el servidor durante la instalación. NO DEBE existir
  una cuenta ni una contraseña predeterminada.

**Roles y operadores**

- **FR-009**: Cada operador DEBE tener un rol: `administrador`, con todas las acciones, o `lectura`, que
  solo consulta.
- **FR-010**: Los permisos DEBEN comprobarse en cada acción y no solo ocultando botones.
- **FR-011**: Un administrador DEBE poder crear, desactivar y volver a activar operadores, cambiar su rol y
  restablecer su acceso.
- **FR-012**: El sistema NO DEBE permitir quedar sin ningún administrador activo.

**Listado y detalle de comercios**

- **FR-013**: El listado DEBE mostrar nombre, país, plan, estado, fecha de alta y canales activos, con
  páginas, búsqueda por nombre y filtros combinables por país, plan y estado.
- **FR-014**: El detalle DEBE mostrar los datos del comercio, sus canales, usuarios, licencia, historial de
  altas, referencias en cada servicio y la última salud conocida de cada componente con su fecha.
- **FR-015**: El operador DEBE poder pedir una comprobación de salud en el momento, sin modificar el
  comercio.
- **FR-016**: El detalle DEBE mostrar, solo como consulta, los estados de pedido del comercio.

**Alta y modificación**

- **FR-017**: Un administrador DEBE poder dar de alta un comercio con nombre, país, plan, canales y hasta 3
  usuarios iniciales, ver el avance de cada paso y reintentar un alta o una limpieza fallida.
- **FR-018**: Un administrador DEBE poder cambiar el nombre visible de un comercio. El identificador
  público y el país NO DEBEN cambiar después del alta.
- **FR-019**: Los cambios de nombre, plan, canales y usuarios NO DEBEN repetir el alta ni interrumpir la
  entrada de pedidos de los canales que no se modifican.

**Licencia**

- **FR-020**: Un administrador DEBE poder suspender, reactivar, cambiar el plan y reintentar operaciones
  incompletas desde el panel, con las reglas ya definidas para licencias.
- **FR-021**: El panel DEBE mostrar plan, uso del límite, estado de la licencia, diferencias con el servicio
  de licencias e historial. NO DEBE mostrar la clave de licencia.

**Canales**

- **FR-022**: Un administrador DEBE poder agregar un canal disponible a un comercio activo y quitar uno
  existente, dentro del límite del plan.
- **FR-023**: Quitar un canal DEBE eliminar su configuración y sus secretos y conservar los pedidos y su
  historial. Un comercio DEBE conservar al menos un canal.
- **FR-024**: Un administrador DEBE poder cargar o cambiar el secreto de un canal, activarlo y desactivarlo.
- **FR-025**: El panel DEBE mostrar la dirección que hay que registrar en cada canal y permitir copiarla.
- **FR-026**: Cada canal DEBE recibir la versión vigente de la plantilla de su tipo. El panel DEBE mostrar
  qué plantilla usa.
- **FR-027**: Agregar o quitar un canal DEBE poder reintentarse sin duplicar recursos si un servicio falla.

**Usuarios del comercio**

- **FR-028**: Un administrador DEBE poder crear usuarios de un comercio con rol `admin`, `write` o `read`,
  cambiar su rol, revocarlos y generarles una contraseña temporal nueva.
- **FR-029**: Un comercio NO DEBE tener más de 3 usuarios, contando los que todavía no entraron. Un usuario
  revocado NO DEBE contar.
- **FR-030**: Toda contraseña temporal DEBE mostrarse una única vez, solo al administrador que la generó,
  vencer a los 7 días si no se usa y exigir su cambio en el primer acceso.
- **FR-031**: Revocar un usuario DEBE cerrar sus sesiones y NO DEBE afectar a los demás ni borrar el
  registro de lo que hizo.

**Ingesta**

- **FR-032**: El panel DEBE mostrar por comercio y canal las cantidades de pedidos por resultado, la lista
  de entregas con filtros y las alertas de estados desconocidos.
- **FR-033**: Estas vistas NO DEBEN mostrar datos personales de compradores, contenido de los pedidos ni
  secretos.

**Uso del panel**

- **FR-034**: Suspender, quitar o desactivar un canal, revocar un usuario y desactivar un operador DEBEN
  exigir una confirmación que nombre lo afectado y explique la consecuencia. Suspender DEBE exigir además
  escribir el nombre del comercio.
- **FR-035**: El avance de altas y operaciones DEBE actualizarse sin recargar la página.
- **FR-036**: Repetir un envío NO DEBE producir efectos duplicados.
- **FR-037**: Los errores DEBEN explicarse en español, decir qué hacer e incluir una referencia para
  buscarlos en los registros. NO DEBEN mostrar detalles internos.
- **FR-038**: Si un servicio no responde, el panel DEBE indicar qué dato falta y seguir mostrando el resto.
- **FR-039**: Los textos visibles DEBEN estar en español y en archivos de traducción. Los estados DEBEN
  distinguirse con texto y no solo con color, y todas las acciones DEBEN poder hacerse con teclado.

**Auditoría**

- **FR-040**: Toda acción que modifique algo, los accesos, los intentos fallidos y la generación de
  contraseñas temporales DEBEN registrarse con autor, fecha, comercio si corresponde y resultado. El
  registro NO DEBE poder editarse ni incluir secretos.
- **FR-041**: Los operadores DEBEN poder consultar esa actividad y filtrarla por comercio, autor y fecha.

### Entidades clave

- **Operador**: persona que administra la plataforma; tiene correo, rol, estado y segundo factor. No
  pertenece a ningún comercio.
- **Sesión de operador**: acceso vigente de un operador; tiene inicio, última actividad y vencimiento.
- **Comercio (tenant)**: cliente de la plataforma; tiene nombre, país, plan, estado, canales y usuarios.
- **Canal del comercio**: fuente de pedidos; tiene estado, dirección de recepción, plantilla y secreto
  guardado aparte.
- **Usuario del comercio**: persona que accede al Panel Usuario; tiene correo, rol y estado.
- **Cambio de canal**: operación de agregar o quitar; tiene autor, pasos y resultado.
- **Registro de actividad**: constancia inalterable de cada acción de un operador.

## Criterios de éxito *(obligatorio)*

### Resultados medibles

- **SC-001**: Un operador completa el formulario de alta de un comercio en menos de 3 minutos, sin usar
  otra herramienta.
- **SC-002**: Con 500 comercios cargados, un operador encuentra uno por nombre o filtro en menos de 10
  segundos y cada página del listado aparece en menos de 2 segundos en el 95 % de los casos.
- **SC-003**: Los cambios de avance de un alta o de una operación se ven en menos de 5 segundos.
- **SC-004**: El 100 % de las acciones de administración definidas aquí se hace desde el panel, sin
  consola ni llamadas técnicas. Se exceptúan la creación y la recuperación del primer administrador.
- **SC-005**: El 100 % de los intentos de modificar algo sin sesión, sin segundo factor o con rol de lectura
  se rechaza, también por fuera de las pantallas.
- **SC-006**: Agregar o quitar un canal termina en menos de 2 minutos en el 95 % de los casos y no pierde
  ningún pedido de los demás canales.
- **SC-007**: Ninguna contraseña, clave de licencia ni secreto de canal aparece en pantalla después de su
  única entrega, ni en los registros.
- **SC-008**: El 100 % de las acciones que modifican algo tiene autor, fecha y resultado en la actividad.
- **SC-009**: Ningún comercio supera los 3 usuarios ni el límite de canales de su plan, aunque dos
  operadores actúen a la vez.

## Fuera de alcance

- Entrar al panel de un comercio en su nombre (Fase 2).
- Stripe y facturación automática (Fase 2).
- Baja definitiva y borrado de los datos de un comercio.
- Reportes, comparativas entre comercios y exportaciones (SPEC-009).
- Pantallas del Panel Usuario, incluida la de cambio de contraseña del comerciante (SPEC-006).
- Ver o modificar pedidos y datos de compradores.
- Edición de flujos y de sus plantillas.
- Edición de los estados de pedido desde el panel. La operación técnica existente se mantiene.
- Credenciales reales de cada canal y su validación con el proveedor (SPEC-007).
- Credenciales de avisos del comercio, que las carga el propio comerciante (SPEC-006).
- Acceso con proveedores externos y envío de credenciales por correo.
- Aplicación móvil del Panel Admin.

## Supuestos

- El panel es de uso interno, para un equipo pequeño, y se usa en un navegador de escritorio actual.
- Los operadores entregan las contraseñas temporales por un medio propio. No se envían por correo porque
  el correo de la plataforma es opcional.
- Quitar un canal es distinto de desactivarlo: desactivar es una pausa que conserva la configuración;
  quitar libera el canal y borra su secreto.
- Hay una sola plantilla por canal, así que la "selección de plantilla" de la Constitución se resuelve sola
  al elegir el canal. Se agregará una opción cuando exista más de una.
- El operador consulta los estados de pedido y el comerciante los administra desde su panel (SPEC-006).
- Los límites de sesión, bloqueo y vencimiento son valores iniciales comunes para un panel interno y pueden
  ajustarse.
- La actividad se conserva sin límite de tiempo en el MVP.
- El historial de licencias ya existente se mantiene y se muestra en el panel.

## Dependencias

- **SPEC-001**: alta, reintentos, limpieza y comprobación de salud.
- **SPEC-002**: canales, secretos, métricas, entregas y alertas.
- **SPEC-003**: catálogo de estados de pedido.
- **SPEC-008**: suspensión, reactivación, plan, límites e historial.
- **SPEC-006**: pantalla donde el comerciante entra y cambia su contraseña temporal. Hasta que exista, el
  cambio obligatorio se comprueba sin interfaz.
- **Manual de marca**: [brand/brand.md](../../brand/brand.md).
