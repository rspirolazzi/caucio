# Especificación de Funcionalidad: Alta de tenant (provisioning)

**Rama de funcionalidad**: `001-tenant-provisioning`

**Creado**: 2026-12-22

**Estado**: Borrador

**Entrada**: SPEC-001 "Tenant Provisioning (Alta de cliente)" de [SPECS.md](../../SPECS.md),
interpretada junto con la Constitución de la plataforma y el
[Documento Técnico](../../docs/TECHNICAL_DOCUMENT.md).

**Alcance de esta especificación**: alta y ciclo de provisioning de un tenant nuevo: inicio,
ejecución, verificación de salud, recuperación ante fallos y reintento. La configuración de
credenciales posterior al alta, la suspensión por impago, la actualización y la baja definitiva de
un tenant existente quedan fuera de esta especificación.

## Clarifications

### Session 2026-12-22

- Q: ¿Esta especificación debe cubrir solo el alta y provisioning de tenants o también la
  actualización y la baja definitiva mencionadas en RF-001.1 (PATCH y DELETE)? → A: Solo alta y
  provisioning; actualización y baja definitiva quedan fuera de esta especificación.
- Q: ¿Las credenciales de los canales deben cargarse durante el alta o en un paso posterior de
  configuración de fuentes? → A: Después del alta; el alta no solicita credenciales y los canales
  pueden quedar pendientes.
- Q: ¿El identificador público del tenant (slug de subdominio y URL de webhooks) debe ser único
  globalmente o solo dentro de cada país? → A: Único globalmente.
- Q: Ante un fallo durante el alta, ¿el operador debe esperar a que termine el rollback para conocer
  el resultado o el fallo se informa de inmediato y el rollback se completa en segundo plano? → A:
  El fallo se informa de inmediato y el rollback se completa en segundo plano; el operador puede
  seguir la limpieza por el estado del intento.
- Q: ¿Qué política de contraseña deben tener los usuarios iniciales del Panel Usuario que crea el
  alta? → A: El sistema genera una contraseña temporal con cambio obligatorio en el primer acceso.

## Escenarios de usuario y pruebas (obligatorio)

### Historia de usuario 1 — Alta completa de un tenant operable (Prioridad: P1)

Como operador de la plataforma, quiero crear un tenant indicando su nombre, país, plan y canales
activos, para que la plataforma prepare todas sus capacidades y el cliente pueda empezar a operar
sin configuración manual por componente.

**Por qué es prioritaria**: es la capacidad que desbloquea el resto del producto. Sin un tenant
provisionado no pueden existir fuentes de ingesta, pedidos, accesos al Panel Usuario ni licencias.

**Prueba independiente**: se puede probar creando un tenant con al menos un canal seleccionado y
verificando que, al finalizar, queda en estado activo, con su licencia, sus usuarios iniciales, sus
canales configurados y sus componentes saludables. No requiere ejecutar las historias 2 ni 3.

**Escenarios de aceptación**:

1. **Dado** un operador con un nombre, país, plan y al menos un canal válidos, **cuando** solicita
   el alta, **entonces** el sistema confirma la recepción en menos de 5 segundos con el
   identificador del tenant en estado `provisioning`.
2. **Dado** un alta aceptada, **cuando** todos los componentes quedan configurados y superan sus
   verificaciones de salud, **entonces** el tenant pasa a `active` y el operador puede ver las
   referencias cruzadas de sus componentes.
3. **Dado** un alta aceptada, **cuando** un componente no supera su verificación de salud,
   **entonces** el tenant no pasa a `active`.
4. **Dado** un alta exitosa, **cuando** el operador consulta el detalle, **entonces** la licencia,
   los usuarios iniciales solicitados (hasta tres) y los canales seleccionados están disponibles.
5. **Dado** un alta que genera secretos, **cuando** finaliza, **entonces** los secretos quedan
   referenciados en el gestor de secretos y no aparecen en los registros ni en la base de datos de
   plataforma en texto plano.
6. **Dado** un operador sin permisos de administración de plataforma, **cuando** intenta iniciar un
   alta, **entonces** el sistema rechaza la solicitud.
7. **Dado** un alta en curso, **cuando** el operador consulta la trazabilidad, **entonces** cada paso
   registrado incluye el tenant y el intento, sin secretos.
8. **Dado** una solicitud con datos obligatorios faltantes o inválidos, **cuando** el operador la
   envía, **entonces** el sistema la rechaza con un mensaje claro por cada dato inválido.

---

### Historia de usuario 2 — Provisionar solo los canales seleccionados (Prioridad: P2)

Como operador de la plataforma, quiero elegir qué canales activa el tenant, para que solo se
preparen las integraciones de esos canales y no se expongan fuentes no contratadas.

**Por qué es prioritaria**: alinea lo provisionado con el plan contratado, evita configurar
integraciones no habilitadas y reduce la superficie de exposición del tenant.

**Prueba independiente**: se puede probar creando dos tenants con selecciones de canales distintas y
verificando que cada uno solo tiene configuradas y visibles las integraciones que seleccionó.

**Escenarios de aceptación**:

1. **Dado** un alta con una selección de canales, **cuando** el provisioning termina, **entonces**
   solo los canales seleccionados tienen configuración de ingesta y workflows de automatización.
2. **Dado** un canal no seleccionado, **cuando** el tenant consulta sus fuentes activas en el Panel
   Usuario, **entonces** ese canal no aparece.
3. **Dado** un canal seleccionado sin credenciales cargadas, **cuando** el alta finaliza, **entonces**
   el provisioning se completa y el canal queda pendiente de credenciales.

---

### Historia de usuario 3 — Recuperación ante fallos sin recursos huérfanos (Prioridad: P3)

Como operador de la plataforma, quiero que si el alta falla a mitad de camino la plataforma limpie
lo creado en ese intento y me permita reintentar, para no dejar recursos huérfanos ni ocupar
capacidad por tenants incompletos.

**Por qué es prioritaria**: un provisioning multi-componente puede fallar parcialmente; sin rollback
quedan recursos huérfanos, costos innecesarios y riesgos de seguridad o de datos inconsistentes.

**Prueba independiente**: se puede probar induciendo un fallo en un paso del provisioning y
verificando que los recursos creados en ese intento se liberan, que el tenant queda en
`provisioning_failed` con el paso fallido identificado y que un reintento no duplica recursos.

**Escenarios de aceptación**:

1. **Dado** un provisioning en curso, **cuando** cualquier paso falla, **entonces** el sistema marca
   el tenant como `provisioning_failed`, registra el paso fallido y ejecuta el rollback de los
   recursos creados en ese intento en segundo plano, sin bloquear al operador.
2. **Dado** un intento fallido, **cuando** el sistema recibe la misma solicitud con el mismo
   identificador de intento, **entonces** no crea recursos duplicados.
3. **Dado** un tenant en `provisioning_failed` con la limpieza completada, **cuando** el operador
   reintenta el alta tras corregir la causa, **entonces** el provisioning puede completarse y el
   tenant llega a `active`.
4. **Dado** que el rollback no puede completarse para algún recurso, **cuando** el operador consulta
   el estado, **entonces** ve la limpieza pendiente y un reintento del rollback no crea recursos
   nuevos.

---

### Casos límite

- **Nombre o identificador duplicado**: el alta se rechaza y se informa el conflicto; no se inicia
  ningún provisioning.
- **Solicitudes simultáneas para el mismo tenant**: solo una puede quedar en curso; la otra recibe
  un conflicto o referencia al intento existente.
- **Solicitud repetida durante un alta en curso**: no se crea un segundo intento ni recursos nuevos.
- **Sin canales seleccionados**: el alta se rechaza.
- **Más de tres usuarios iniciales**: el alta se rechaza.
- **Canal seleccionado sin credenciales**: el alta se completa y el canal queda pendiente de
  credenciales.
- **Componente no disponible o verificación de salud con tiempo de espera agotado**: el tenant no
  pasa a `active`; se registra el paso fallido y se ejecuta el rollback.
- **Verificación de salud fallida después de crear el recurso**: el recurso se incluye en el
  rollback.
- **Rollback interrumpido o reintentado**: debe ser seguro repetirlo y no debe dejar recursos
  huérfanos.
- **Operador reintenta antes de que termine la limpieza**: el reintento espera o rechaza hasta que
  la limpieza sea segura; no duplica recursos.
- **Gestor de secretos no disponible**: el alta falla, se ejecuta el rollback y ningún secreto se
  persiste en texto plano.
- **Alta que supera el tiempo esperado**: el operador sigue viendo el estado en curso y no se inicia
  automáticamente un alta paralela.

## Requisitos (obligatorio)

### Requisitos funcionales

- **FR-001**: El operador DEBE poder iniciar el alta de un tenant indicando nombre, país, plan,
  canales activos y hasta tres usuarios iniciales con rol `admin`, `write` o `read`.
- **FR-002**: El sistema DEBE confirmar la recepción de la solicitud en menos de 5 segundos con el
  identificador del tenant y el estado `provisioning`.
- **FR-003**: Tras aceptar el alta, el sistema DEBE ejecutar el provisioning automáticamente, sin
  requerir intervención manual sobre cada componente.
- **FR-004**: El sistema DEBE preparar la recepción de webhooks solo para los canales activos
  seleccionados, con el ruteo asociado al tenant. Los canales no seleccionados NO DEBEN aparecer
  como fuentes activas en el Panel Usuario.
- **FR-005**: El sistema DEBE crear un espacio de automatización del tenant con los workflows
  plantilla de los canales activos seleccionados.
- **FR-006**: El sistema DEBE crear una instancia dedicada de gestión de pedidos para el tenant, con
  sus datos aislados de los demás tenants y los estados canónicos inicializados.
- **FR-007**: El sistema DEBE crear un cliente y una licencia en el gestor de licencias, asociados al
  plan seleccionado y a sus entitlements.
- **FR-008**: El provisioning DEBE crear hasta tres usuarios iniciales del Panel Usuario. Un cuarto
  usuario DEBE rechazarse; el sistema DEBE generar una contraseña temporal para cada usuario inicial
  y exigir su cambio en el primer acceso.
- **FR-009**: El tenant DEBE permanecer en estado `provisioning` hasta que todos sus componentes
  estén configurados y superen las verificaciones de salud; solo entonces DEBE pasar a `active`.
- **FR-010**: El sistema DEBE persistir y exponer las referencias cruzadas de los componentes
  provisionados de cada tenant.
- **FR-011**: El provisioning DEBE ser idempotente por identificador de intento: repetir la misma
  solicitud NO DEBE crear recursos duplicados.
- **FR-012**: Si cualquier paso falla, el sistema DEBE marcar el tenant como `provisioning_failed` de
  inmediato y registrar el paso fallido, sin esperar a que termine el rollback. El rollback de los
  recursos creados en ese intento DEBE ejecutarse en segundo plano.
- **FR-013**: El rollback DEBE ser idempotente y NO DEBE dejar recursos huérfanos.
- **FR-014**: El operador DEBE poder reintentar manualmente un alta fallida desde el Panel Admin. El
  reintento DEBE iniciar un intento nuevo sin duplicar recursos existentes.
- **FR-015**: El operador DEBE poder consultar el estado y el detalle de un tenant, incluidos los
  componentes en curso, el paso fallido si existe, el estado de la limpieza (rollback) y el estado
  de salud más reciente.
- **FR-016**: El sistema DEBE registrar cada alta y cada paso con el tenant y el intento en
  registros estructurados, sin incluir secretos.
- **FR-017**: Los secretos generados durante el alta DEBEN almacenarse en el gestor de secretos y
  nunca escribirse en registros, respuestas de error ni en la base de datos de plataforma en texto
  plano.
- **FR-018**: El identificador público del tenant DEBE ser único globalmente; el alta DEBE rechazar
  un identificador duplicado o un nombre que colisione con otro tenant.
- **FR-019**: El alta DEBE aceptar canales activos sin credenciales; esos canales quedan pendientes
  de credenciales y NO DEBEN bloquear el provisioning.
- **FR-020**: El alta DEBE rechazarse si no se selecciona al menos un canal activo.
- **FR-021**: El alta DEBE rechazarse si se solicitan más de tres usuarios iniciales.
- **FR-022**: El alta DEBE validar los datos obligatorios y devolver un mensaje claro para cada dato
  inválido o faltante.
- **FR-023**: El inicio del alta y el reintento DEBEN requerir un operador autenticado con permisos
  de administración de plataforma.

### Entidades clave

- **Tenant**: cliente de la plataforma; incluye nombre, país, plan, estado, identificador público,
  canales activos y sus datos administrativos.
- **Intento de provisioning**: ejecución concreta de un alta; incluye identificador único, tenant
  asociado, estado, paso actual o fallido, marcas de tiempo y operador que lo inició.
- **Usuario del Panel Usuario**: usuario inicial o posterior del tenant; incluye rol
  (`admin`, `write`, `read`) y pertenencia al tenant.
- **Licencia**: derecho de uso del tenant; incluye plan, entitlements, estado y referencia externa.
- **Componente provisionado**: recursos asignados al tenant (ingesta de webhooks, automatización,
  instancia de gestión de pedidos y licencia), con sus referencias y estado de salud. No incluye
  valores de secretos.
- **Secreto referenciado**: referencia a una credencial almacenada en el gestor de secretos; nunca
  contiene el valor en texto plano.

## Criterios de éxito (obligatorio)

### Resultados medibles

- **SC-001**: El operador recibe la confirmación de un alta válida en menos de 5 segundos.
- **SC-002**: El 100% de los tenants llega a `active` solo después de que todos sus componentes
  superan las verificaciones de salud.
- **SC-003**: El 100% de las altas exitosas termina con una licencia y los usuarios iniciales
  solicitados disponibles, sin pasos manuales sobre componentes individuales.
- **SC-004**: El 100% de los fallos de provisioning deja al tenant en `provisioning_failed` con el
  paso fallido identificado y sin recursos huérfanos tras completar el rollback.
- **SC-005**: Repetir una solicitud con el mismo identificador de intento produce 0 recursos
  duplicados.
- **SC-006**: El 100% de los tenants provisionados con una selección de canales queda con exactamente
  esos canales activos.
- **SC-007**: Ningún secreto generado durante el alta aparece en registros, mensajes de error ni en
  la base de datos de plataforma en texto plano (0 casos).
- **SC-008**: El 100% de las altas fallidas puede reintentarse desde el Panel Admin sin duplicar
  recursos y, tras corregir la causa, alcanzar el estado `active`.

## Fuera de alcance

- Impersonation en el Panel Admin (Fase 2).
- Stripe y facturación automática (Fase 2).
- Provisioning de CSV o Mercado Pago como fuentes independientes (Fase 2).
- Carga de credenciales de canales dentro del alta; se realiza en un paso posterior.
- Suspensión por impago y reactivación (se rigen por las especificaciones de administración y
  licenciamiento).
- Estados custom del tenant (SPEC-003).
- Notificaciones al consumidor final o al comerciante (SPEC-004).
- Actualización y baja definitiva de tenants existentes.

## Supuestos

- El provisioning es asíncrono: la solicitud responde en menos de 5 segundos con estado
  `provisioning`, y la finalización se consulta después. El rollback se ejecuta en segundo plano
  dentro del mismo proceso de provisioning y el fallo se informa sin esperar a que termine.
- Las credenciales de los canales no se solicitan en el alta; se cargan en un paso posterior de
  configuración de fuentes. La falta de credenciales no impide completar el alta.
- El identificador público del tenant es único globalmente; el nombre visible puede repetirse entre
  países. El identificador se deriva del nombre y se valida durante el alta.
- El sistema genera una contraseña temporal para cada usuario inicial y exige su cambio en el primer
  acceso.
- El límite de tres usuarios se aplica por tenant; el alta puede crear menos usuarios de los
  solicitados y la gestión posterior se realiza desde el Panel Admin o el Panel Usuario.
- La arquitectura vigente de la plataforma, los estados canónicos y la separación de componentes
  globales y por tenant son los definidos por la Constitución; esta especificación no los redefine.
- Los componentes globales de la plataforma y la infraestructura de ejecución están operativos y
  accesibles durante el provisioning.
- Los canales se provisionan con o sin credenciales; los canales no seleccionados no se configuran.
- La baja por impago es una suspensión reversible y no forma parte de este alta; no se eliminan
  datos del tenant en una suspensión.
- La actualización y la baja definitiva de tenants existentes, mencionadas en RF-001.1 de
  [SPECS.md](../../SPECS.md), se especifican en el ciclo de administración de tenants y no en este
  flujo.
