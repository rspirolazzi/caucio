# Especificación de Funcionalidad: Licencias y suspensión de comercios

**Rama de funcionalidad**: `005-license-suspension`

**Creado**: 2026-12-24

**Estado**: Borrador

**Entrada**: SPEC-008 "Licenciamiento y suspensión (Keygate)" de [SPECS.md](../../SPECS.md), interpretada
junto con la [Constitución](../../.specify/memory/constitution.md) 2.0.0 (principio VI y sección 3.7) y
el [Documento Técnico](../../docs/TECHNICAL_DOCUMENT.md).

**Alcance de esta especificación**: define qué incluye el plan de cada comercio y cómo el operador
emite su licencia, la suspende por falta de pago, la reactiva y la cambia de plan. No define la pantalla
del Panel Admin (SPEC-005) ni la del Panel Usuario (SPEC-006): entrega las operaciones que van a usar.

El número de carpeta (005) es correlativo y no coincide con el número de SPECS.md (SPEC-008).

## Clarifications

### Session 2026-12-24

- Q: ¿Qué limita el plan de cada comercio? → A: La cantidad de sources (canales): `starter` hasta 2 y `pro` hasta 5.
- Q: ¿Se incluye el cambio de plan de un comercio que ya opera? → A: Sí.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia de usuario 1 — Suspender un comercio que no paga (Prioridad: P1)

Como operador, quiero suspender un comercio con una sola acción, para cortar el servicio sin perder
ningún dato suyo.

**Por qué esta prioridad**: es la única herramienta de cobro del MVP. Sin ella, un comercio que no paga
sigue operando.

**Prueba independiente**: suspender un comercio activo con pedidos y verificar que no entran pedidos
nuevos, que no puede acceder nadie, que no salen avisos y que sus datos siguen completos.

**Escenarios de aceptación**:

1. **Dado** un comercio activo, **cuando** el operador lo suspende indicando un motivo, **entonces** su
   licencia queda suspendida, sus canales dejan de recibir pedidos, su acceso queda bloqueado y el
   comercio figura como `suspended`.
2. **Dado** un operador que no indica el motivo, **cuando** pide la suspensión, **entonces** se rechaza y
   el comercio sigue activo.
3. **Dado** un comercio suspendido, **cuando** un canal envía un pedido, **entonces** se rechaza, queda
   registrado y no se crea el pedido.
4. **Dado** un usuario del comercio con la sesión abierta, **cuando** se suspende el comercio,
   **entonces** su próxima acción se rechaza y no puede volver a entrar.
5. **Dado** un comercio suspendido, **cuando** se revisan sus pedidos, usuarios, credenciales y
   configuración, **entonces** están iguales que antes.
6. **Dado** otro comercio activo, **cuando** se suspende el primero, **entonces** el otro sigue
   recibiendo pedidos sin cortes.
7. **Dado** un comercio ya suspendido, **cuando** se repite la suspensión, **entonces** el resultado es
   el mismo y no se produce ningún efecto nuevo.

---

### Historia de usuario 2 — Reactivar un comercio que regularizó (Prioridad: P1)

Como operador, quiero reactivar un comercio suspendido, para que vuelva a operar enseguida y con la
misma configuración.

**Por qué esta prioridad**: sin ella la suspensión no sería reversible, como exige la Constitución.

**Prueba independiente**: suspender y reactivar un comercio, enviar un pedido y verificar que entra sin
volver a configurar nada.

**Escenarios de aceptación**:

1. **Dado** un comercio suspendido, **cuando** el operador lo reactiva, **entonces** vuelve a `active`,
   recibe pedidos y sus usuarios entran con las credenciales de siempre.
2. **Dado** un canal que el operador había desactivado antes de la suspensión, **cuando** se reactiva el
   comercio, **entonces** ese canal sigue desactivado.
3. **Dado** un comercio reactivado, **cuando** se revisan los avisos, **entonces** no se envía ninguno
   por hechos ocurridos durante la suspensión.
4. **Dado** un comercio activo, **cuando** se pide su reactivación, **entonces** no cambia nada.

---

### Historia de usuario 3 — Respetar los límites del plan (Prioridad: P1)

Como operador, quiero que cada comercio use solo los canales que incluye su plan, para que el plan
contratado se cumpla sin controles manuales.

**Por qué esta prioridad**: hoy el plan es solo un nombre. Sin límites no hay diferencia entre lo que
paga un comercio y otro.

**Prueba independiente**: intentar dar de alta un comercio `starter` con 3 canales y uno `pro` con 6;
los dos se rechazan antes de crear nada.

**Escenarios de aceptación**:

1. **Dado** el plan `starter`, **cuando** se da de alta un comercio con 1 o 2 canales, **entonces** se
   acepta y su licencia corresponde a ese plan.
2. **Dado** el plan `starter`, **cuando** se pide el alta con 3 canales, **entonces** se rechaza
   informando el límite y la cantidad pedida, sin crear ningún recurso.
3. **Dado** el plan `pro`, **cuando** se pide el alta con 5 canales, **entonces** se acepta; con 6 se
   rechaza.
4. **Dado** un comercio en el límite, **cuando** se activa un canal más, **entonces** se rechaza.
5. **Dado** un plan que no existe, **cuando** se pide el alta, **entonces** se rechaza.

---

### Historia de usuario 4 — Cambiar de plan (Prioridad: P2)

Como operador, quiero cambiar el plan de un comercio que ya opera, para acompañar su crecimiento o su
ajuste sin darlo de alta de nuevo.

**Por qué esta prioridad**: aporta valor comercial, pero un comercio puede operar con su plan inicial.

**Prueba independiente**: pasar un comercio de `starter` a `pro` mientras recibe pedidos, activar un
tercer canal y verificar que ningún pedido se perdió.

**Escenarios de aceptación**:

1. **Dado** un comercio `starter`, **cuando** pasa a `pro`, **entonces** su límite sube a 5 de inmediato
   y sus pedidos siguen entrando durante el cambio.
2. **Dado** un comercio `pro` con 4 canales activos, **cuando** se pide pasarlo a `starter`,
   **entonces** se rechaza informando cuántos canales hay que desactivar, y no se desactiva ninguno solo.
3. **Dado** un comercio `pro` con 2 canales activos, **cuando** pasa a `starter`, **entonces** se acepta.
4. **Dado** un comercio suspendido, **cuando** se cambia su plan, **entonces** se acepta y sigue
   suspendido.

---

### Historia de usuario 5 — Retomar una operación que quedó a medias y auditarla (Prioridad: P2)

Como operador, quiero saber en qué paso falló una operación y poder retomarla, y ver quién hizo cada
cambio, para no dejar un comercio a medio suspender ni discutir sin pruebas.

**Por qué esta prioridad**: la operación atraviesa varios servicios y alguno puede no responder.

**Prueba independiente**: suspender con uno de los servicios detenido, ver el paso pendiente, levantar
el servicio, reintentar y verificar el resultado y el historial.

**Escenarios de aceptación**:

1. **Dado** un servicio que no responde, **cuando** se suspende un comercio, **entonces** el resto de los
   cortes se aplica igual, el operador ve qué paso falta y el comercio no figura como completamente
   suspendido.
2. **Dada** una operación incompleta, **cuando** se reintenta, **entonces** se completan solo los pasos
   pendientes.
3. **Dado** un servicio que no responde durante la reactivación, **cuando** la operación queda
   incompleta, **entonces** el comercio no figura como `active` hasta terminarla.
4. **Dado** un comercio con cambios de licencia, **cuando** el operador consulta su historial,
   **entonces** ve cada acción con su autor, fecha, motivo y resultado.

### Casos límite

- Llega un pedido en el mismo momento de la suspensión: se crea completo o se rechaza y queda
  registrado; nunca queda a medias ni se pierde sin registro.
- Hay pedidos aceptados que todavía no se procesaron al suspender: no se entregan durante la suspensión
  y quedan registrados para recuperarlos después de reactivar.
- Hay pedidos en curso al suspender: conservan su estado y no avanzan hasta la reactivación.
- Un consumidor final abre el seguimiento de un pedido de un comercio suspendido: ve que no está
  disponible, sin mención a la falta de pago.
- Dos operadores suspenden y reactivan el mismo comercio a la vez: se ejecuta una operación por vez y la
  segunda se rechaza con un mensaje claro.
- Se pide suspender un comercio cuyo alta no terminó o falló: se rechaza.
- La licencia se modificó por fuera de la plataforma: la plataforma muestra la diferencia y no cambia el
  estado del comercio por su cuenta.
- El servicio de licencias no responde: los comercios activos siguen operando con normalidad.
- Se baja el límite de un plan y un comercio queda por encima: sigue operando, pero no puede activar más
  canales.

## Requisitos *(obligatorio)*

### Requisitos funcionales

**Planes y licencia**

- **FR-001**: El sistema DEBE ofrecer dos planes: `starter`, con hasta 2 sources activos, y `pro`, con
  hasta 5.
- **FR-002**: El alta DEBE emitir una licencia del plan elegido, asociada al identificador del comercio.
- **FR-003**: Los límites de cada plan DEBEN definirse en el servicio de licencias y poder cambiarse sin
  modificar el código.
- **FR-004**: El sistema DEBE rechazar un plan inexistente o una cantidad de canales mayor que la del
  plan, antes de crear cualquier recurso.
- **FR-005**: Para el límite DEBEN contar los canales habilitados, tengan o no credenciales cargadas. Un
  canal desactivado NO DEBE contar.
- **FR-006**: El límite DEBE aplicarse en el alta, al habilitar un canal y al cambiar de plan.
- **FR-007**: La clave de licencia DEBE ser de uso interno del operador. NO DEBE mostrarse al comercio,
  aparecer en registros ni guardarse en texto plano.

**Suspensión**

- **FR-008**: Un operador autorizado DEBE poder suspender un comercio `active` con un motivo obligatorio.
- **FR-009**: La suspensión DEBE suspender la licencia, cortar la entrada de pedidos, pausar los flujos y
  los avisos, y bloquear el acceso de los usuarios del comercio a sus paneles.
- **FR-010**: El bloqueo DEBE alcanzar a las sesiones ya abiertas.
- **FR-011**: Un usuario bloqueado DEBE ver que la cuenta está suspendida y que debe contactar al
  operador, sin más detalles.
- **FR-012**: La suspensión NO DEBE borrar ni modificar pedidos, usuarios, credenciales, historial ni
  configuración, ni eliminar la instancia del comercio.
- **FR-013**: Los pedidos que lleguen durante la suspensión DEBEN rechazarse y registrarse. NO DEBEN
  crearse al reactivar.
- **FR-014**: La suspensión y la reactivación DEBEN afectar solo al comercio indicado.

**Reactivación**

- **FR-015**: Un operador autorizado DEBE poder reactivar un comercio suspendido sin volver a darlo de
  alta ni cargar credenciales.
- **FR-016**: La reactivación DEBE deshacer los pasos en orden inverso y dejar cada canal como estaba
  antes de la suspensión.
- **FR-017**: El comercio DEBE figurar como `active` solo cuando todos los pasos terminaron y sus
  componentes responden.

**Cambio de plan**

- **FR-018**: Un operador autorizado DEBE poder cambiar el plan de un comercio `active` o `suspended` sin
  interrumpir sus pedidos.
- **FR-019**: El sistema DEBE rechazar un cambio que deje al comercio por encima del límite nuevo e
  informar cuántos canales sobran. NO DEBE desactivar canales por su cuenta.

**Ejecución y auditoría**

- **FR-020**: Suspender, reactivar y cambiar de plan DEBEN poder repetirse sin efectos duplicados.
- **FR-021**: Si un paso de la suspensión falla, el sistema DEBE intentar los demás. En todos los casos
  DEBE mostrar los pasos pendientes y permitir reintentarlos.
- **FR-022**: El sistema DEBE ejecutar una sola operación de licencia por comercio a la vez.
- **FR-023**: Cada acción sobre una licencia, incluidas las rechazadas y fallidas, DEBE registrarse con
  comercio, acción, autor, fecha, motivo si corresponde y resultado. El registro NO DEBE poder editarse
  ni incluir secretos.
- **FR-024**: El operador DEBE poder consultar el plan, el uso del límite, el estado de la licencia y el
  historial de un comercio.
- **FR-025**: Una caída del servicio de licencias NO DEBE interrumpir a los comercios activos.
- **FR-026**: Si el estado de la licencia no coincide con el del comercio, el sistema DEBE mostrarlo al
  operador y NO DEBE corregirlo solo.

### Entidades clave

- **Plan**: oferta comercial; tiene nombre y cantidad máxima de sources.
- **Licencia**: derecho de uso de un comercio; tiene plan, estado y referencia externa. Un comercio tiene
  una sola vigente.
- **Comercio (tenant)**: agrega a su ciclo de vida el paso de `active` a `suspended` y su vuelta.
- **Operación de licencia**: suspensión, reactivación o cambio de plan; tiene autor, motivo, pasos con su
  resultado y estado general.
- **Registro de auditoría**: constancia inalterable de cada acción sobre una licencia.

## Criterios de éxito *(obligatorio)*

### Resultados medibles

- **SC-001**: El operador suspende o reactiva un comercio con una sola acción y ve el resultado en menos
  de 1 minuto en el 95 % de los casos.
- **SC-002**: Un minuto después de completada la suspensión, el 100 % de los pedidos nuevos y de los
  intentos de acceso de ese comercio se rechaza.
- **SC-003**: El 100 % de los pedidos, usuarios, credenciales y configuraciones se conserva después de
  suspender y reactivar.
- **SC-004**: Un comercio reactivado recibe su primer pedido sin ninguna configuración manual en el 100 %
  de los casos.
- **SC-005**: Ningún pedido de otros comercios se pierde ni se demora por una suspensión, una
  reactivación o un cambio de plan.
- **SC-006**: Ningún comercio puede tener más canales habilitados que los de su plan mediante las
  operaciones de la plataforma.
- **SC-007**: El 100 % de las operaciones interrumpidas por la caída de un servicio se completa con un
  reintento una vez recuperado.
- **SC-008**: El 100 % de las acciones sobre licencias tiene autor, fecha y resultado en el historial.

## Fuera de alcance

- Cobro automático, Stripe y suspensión automática por falta de pago (Fase 2).
- Licencias de prueba o con vencimiento (Fase 2).
- Baja definitiva y borrado de datos de un comercio.
- Límites por cantidad de pedidos, usuarios o funciones.
- Aviso previo al comercio de que va a ser suspendido.
- Agregar a un comercio un canal que no tenía en el alta (SPEC-005).
- Pantallas del Panel Admin (SPEC-005) y del Panel Usuario (SPEC-006).

## Supuestos

- "Source" y "canal" son equivalentes: cada comercio tiene un source por canal.
- Hay 6 canales y `pro` admite 5, así que ningún plan incluye los 6. Es una decisión comercial.
- La suspensión es inmediata, sin período de gracia. El operador decide cuándo aplicarla.
- El motivo es obligatorio porque la acción corta el servicio de un cliente. Es un texto breve.
- Los pedidos rechazados durante la suspensión siguen en el canal de origen y el comercio los atiende
  allí. Este rechazo ya está definido en SPEC-002.
- El límite de 3 usuarios por comercio es el mismo en todos los planes.
- Cualquier operador con el permiso de administración actual puede ejecutar estas acciones. Los roles de
  operador se definen en SPEC-005.
- No hay comercios en producción, así que no hace falta migrar licencias existentes.

## Dependencias

- **SPEC-001**: alta del comercio, que ya emite una licencia.
- **SPEC-002**: canales, rutas públicas y rechazo de pedidos de un comercio suspendido.
- **SPEC-004**: pausa y reanudación de avisos, ya construida.
- **SPEC-005 y SPEC-006**: van a usar estas operaciones en sus pantallas.
- **Keygate**: servicio de licencias. Hay que comprobar en el plan que la edición instalada permite
  suspender, reactivar y cambiar de plan una licencia, y definir límites por plan.
