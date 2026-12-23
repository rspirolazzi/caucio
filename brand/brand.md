# Manual de marca — Caucio

**Versión:** 1.0
**Estado:** Vigente
**Relacionado:** `docs/CONSTITUTION.md`, `docs/TECHNICAL_DOCUMENT.md`

---

## 1. Concepto de marca

**Caucio** deriva de *cauce*: el lecho por donde corre el agua. La idea
visual es **varios hilos (canales) que confluyen en un solo cauce**. Ese es
el isotipo: líneas que entran desde distintos puntos y se unen en un único
flujo.

- **Atributos:** técnico, confiable, fluido, profesional, cercano.
- **Tono de voz:** directo, sin tecnicismos innecesarios, verbos en
  imperativo en la UI, frases cortas.
- **Slogan oficial:** *Todos tus pedidos, fundidos en un solo Caucio.*

---

## 2. Paleta de color

### 2.1 Colores primarios

| Token | Nombre | Hex | Uso |
|---|---|---|---|
| `--caucio-ink` | Ink | `#0A1F33` | Texto principal, headers, fondos oscuros |
| `--caucio-primary` | Cauce | `#0B4F6C` | Marca, botones primarios, links, isotipo |
| `--caucio-accent` | Flujo | `#00BFA6` | Acento gráfico, highlights, estados activos, gradiente |
| `--caucio-flow` | Gradiente | `linear-gradient(135deg, #0B4F6C 0%, #00BFA6 100%)` | Hero, splash, fondos de marca |

**Regla de uso del acento:** `#00BFA6` es un color **gráfico**, no de texto
sobre blanco. Para texto sobre accent, usar `--caucio-ink` (`#0A1F33`).
Nunca poner texto blanco sobre `#00BFA6` (contraste insuficiente).

### 2.2 Neutros

| Token | Hex | Uso |
|---|---|---|
| `--neutral-50` | `#F7F9FC` | Fondo de app, cards |
| `--neutral-100` | `#EEF2F7` | Fondo de secciones, hover suave |
| `--neutral-200` | `#DDE4EC` | Bordes, divisores |
| `--neutral-400` | `#98A2B3` | Texto secundario, placeholders |
| `--neutral-600` | `#475467` | Texto de cuerpo en fondos claros |
| `--neutral-900` | `#101828` | Texto principal en fondos claros |

### 2.3 Colores semánticos de estado del pedido

Los 7 estados canónicos definidos en la Constitución. **Siempre acompañar el
color con ícono + label** (nunca solo color) para accesibilidad.

| Estado | Token | Hex | Ícono sugerido |
|---|---|---|---|
| `CREATED` | `--state-created` | `#3B82F6` | Círculo con punto |
| `IN_PREPARATION` | `--state-preparation` | `#F59E0B` | Reloj / engranaje |
| `READY` | `--state-ready` | `#8B5CF6` | Check en caja |
| `IN_TRANSIT` | `--state-transit` | `#06B6D4` | Flecha / camión |
| `DELIVERED` | `--state-delivered` | `#10B981` | Check |
| `CANCELLED` | `--state-cancelled` | `#EF4444` | X |
| `FAILED` | `--state-failed` | `#B91C1C` | Alerta |

### 2.4 Canales (chips neutros)

**No imitar los colores de marca de los partners** (Rappi, PedidosYa, Mercado
Libre, Glovo, Uber Eats, Cabify). Sus colores están registrados y su uso no
autorizado puede traer problemas legales. Usar un chip neutro:

| Chip | Fondo | Texto |
|---|---|---|
| Canal | `--neutral-100` | `--neutral-600` |

Con el nombre del canal en texto y, opcionalmente, un ícono genérico.

---

## 3. Tipografía

Fuentes open source (Google Fonts), sin costo de licencia:

| Rol | Fuente | Peso | Uso |
|---|---|---|---|
| **Display / wordmark** | **Space Grotesk** | 600–700 | Logo, títulos, hero |
| **UI / cuerpo** | **Inter** | 400–600 | Toda la interfaz, tablas, formularios |
| **Mono** | **JetBrains Mono** | 400–500 | IDs de pedido, logs, código |

**Escala tipográfica (rem):** 12 / 14 / 16 / 18 / 24 / 32 / 40 / 56. Base 16 px.

**Fallback stack:**

```css
--font-display: "Space Grotesk", "Inter", system-ui, sans-serif;
--font-ui: "Inter", system-ui, -apple-system, sans-serif;
--font-mono: "JetBrains Mono", ui-monospace, monospace;
```

## 4. Logo
### 4.1 Isotipo (símbolo)

**Concepto**: un círculo (el cauce) que contiene una figura de convergencia:
dos líneas que entran desde la izquierda y se unen en un punto que sale hacia
la derecha. Representa canales que confluyen en un solo flujo.

Archivo: `brand/logo/isotipo.svg`

### 4.2 Wordmark

`caucio` en minúsculas, Space Grotesk 700, tracking ligeramente negativo
(-0.02em).

> Nota de producción: el logo.svg incluido usa <text> con fallback a Inter/system-ui. Para producción, convertir el wordmark a paths con una herramienta como svgo + opentype.js, o desde Figma/Illustrator, para que no dependa de la fuente instalada en el cliente.

## 4.3 Lockups
| Variante | Composición | Uso
| :--- | :--- | :---
| Principal horizontal | Isotipo + `caucio` a la derecha | Header web, panel, email
| Vertical | Isotipo arriba + `caucio` abajo | Splash, redes, merchandising
| Solo isotipo | Sin wordmark | Favicon, app icon, avatar

**Con slogan**:
[caucio]
Todos tus pedidos, fundidos en un solo Caucio.

## 4.4 Espacio de resguardo y tamaños mínimos

- **Espacio de resguardo**: igual al alto de la "c" del wordmark, en los cuatro lados.
- **Tamaño mínimo digital**: 24 px de alto para el isotipo; 80 px de ancho para el lockup horizontal.
- **Tamaño mínimo impreso**: 10 mm de alto.

## 4.5 Variantes de color

| Variante | Uso
| :--- | :---
| Positivo (ink + primary + accent sobre blanco) | Principal
| Negativo (blanco sobre ink o primary) | Fondos oscuros
| Monocromo (todo ink o todo blanco) | Impresión, favicon, sellos
| Gradiente (flow) | Hero, splash, fondos de marca

**Negativo** — `brand/logo/isotipo-negativo.svg`

**Monocromo** — `brand/logo/isotipo-mono.svg`

**Lockup vertical** — `brand/logo/lockup-vertical.svg`

## 4.6 Usos incorrectos

- ❌ No rotar, estirar ni distorsionar el isotipo.
- ❌ No cambiar los colores del isotipo por los de un partner.
- ❌ No poner el logo sobre fondos con bajo contraste (ej. accent #00BFA6 con logo blanco).
- ❌ No agregar sombras, biseles ni efectos 3D.
- ❌ No reescribir el wordmark en otra tipografía.
- ❌ No usar el slogan como parte del logo principal (va debajo, separado).

# 5. Aplicaciones
| Aplicación | Especificación
| :--- | :---
| App icon (Expo) | Cuadrado redondeado (border-radius: 22%), fondo --caucio-ink, isotipo en --caucio-accent + --caucio-primary
| Favicon | Isotipo monocromo sobre transparente, 32×32 y 16×16
| Splash Expo | Fondo --caucio-flow (gradiente), isotipo blanco centrado, slogan en blanco debajo
| Header del Panel | Lockup horizontal negativo sobre --caucio-ink
| Email transaccional | Lockup horizontal positivo sobre blanco, ancho 160 px
| Dashboard | Fondo --neutral-50, sidebar --caucio-ink, acentos --caucio-accent
| Estados de pedido | Chip con --state-* de fondo al 12% de opacidad + texto --state-* + ícono

# 6. Accesibilidad
- Texto principal: `--neutral-900` sobre `--neutral-50` → contraste > 12:1 ✅
- Texto blanco sobre `--caucio-primary` **(#0B4F6C)**: contraste ~10:1 ✅
- Texto blanco sobre `--caucio-accent` **(#00BFA6)**: contraste ~2.2:1 ❌ — no usar
- Texto `--caucio-ink` sobre `--caucio-accent`: contraste ~7:1 ✅ — usar esta combinación cuando el acento sea fondo
- Estados: nunca comunicar solo por color; siempre ícono + label textual.
- Foco visible: outline de 2 px en `--caucio-accent` con offset de 2 px.

# 7. Tokens CSS
Archivo: `brand/tokens/tokens.css`

# 8. Slogan
**Oficial**:
> Todos tus pedidos, fundidos en un solo Caucio.

**Variante de apoyo (landing)**:
> Todos tus pedidos, en un solo cauce. Caucio.

El slogan no tiene verbos conjugados ("fundidos" es participio, no varía entre voseo y neutro), así que es idéntico en Argentina, Chile, Perú y Bolivia. Va en un archivo común de marca, no en los archivos por país. Los CTAs con verbos sí requieren variantes por país (`es-AR.json`, `es-CL.json`, `es-PE.json`, `es-BO.json`).
