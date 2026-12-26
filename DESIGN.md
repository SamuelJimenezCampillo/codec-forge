# Sistema de diseño de Codec Forge

Este documento es la referencia visual del proyecto. Cualquier cambio de
interfaz se apoya en él y en los tokens de `static/style.css`. Si algo no se
puede hacer con los tokens, primero se añade el token; no se escriben colores,
medidas ni sombras a mano en un componente.

## 1. Filosofía visual

Codec Forge es una herramienta de trabajo, no una página de marketing. La
interfaz ordena tres preguntas: *qué hay en la biblioteca*, *qué se está
convirtiendo* y *qué merece la pena convertir*. Por eso:

- La densidad importa, pero la jerarquía manda: una cifra importante se lee
  antes que su etiqueta.
- El color tiene significado (códec, estado, ahorro). El acento se reserva
  para la acción principal y el estado activo.
- Cada vista se usa de pie o sentado, con ratón o con el dedo. En móvil los
  controles son más altos y la información secundaria se recoge o se desliza,
  nunca se recorta.
- El sistema soporta once opciones de tema (Automático + diez paletas: tres
  claras y siete oscuras) desde el mismo juego de variables. Un tema nuevo
  solo redefine color base.

## 2. Sistema elegido y por qué

No se copia ninguno de los cuatro sistemas; se combinan los principios que
encajan con este producto:

- **IBM Carbon** — densidad de herramienta, semántica de datos (códecs y
  estados con color constante), tablas con cabecera fija y una cuadrícula de
  8 px. Es la base estructural.
- **Microsoft Fluent 2** — escala de espaciado de 4 px, campos formados por
  etiqueta + control que no se separan al envolver, estados de interacción
  explícitos. Es la base de composición de formularios y controles.
- **Google Material Design 3** — roles semánticos de color (superficie,
  primario, ok/aviso/peligro) y superficies/elevación por capas en lugar de
  sombras decorativas. Es la base del color.
- **Apple Human Interface Guidelines** — jerarquía tipográfica sobria, foco en
  la acción principal, transiciones breves y objetivos táctiles cómodos cuando
  el puntero es un dedo. Es la capa de contención.

Se descarta lo que no encaja: tipografía de marca propia, componentes con
elevación a base de sombras grandes, animaciones de transición de pantalla y
controles *filled* de Material que chocarían con la densidad de una tabla.

## 3. Tokens

Fuente única: bloque `:root` al principio de `static/style.css`. Los temas
(`[data-theme="..."]`) solo cambian el bloque de color base; los temas claros
llevan `[data-tone="light"]`, que ajusta los semánticos y las sombras.

### Color base (tema `dark`; `light` entre paréntesis)

| Token | Valor | Uso |
| --- | --- | --- |
| `--bg` | `#0b0f14` (`#f4f7fb`) | fondo de la aplicación |
| `--panel` | `#131a22` (`#ffffff`) | tarjetas, superficies de primer nivel |
| `--panel2` | `#1a232d` (`#eef2f7`) | superficies interactivas, transiciones |
| `--line` | `#243040` (`#d3dbe5`) | bordes |
| `--txt` | `#e6edf3` (`#111a24`) | texto principal |
| `--dim` | `#8b9bb0` (`#5b6b7f`) | texto secundario |
| `--accent` | `#4f9cf9` (`#1d6fd6`) | acción principal, foco |
| `--av1` / `--h265` / `--h264` / `--other` | cian, verde, ámbar, rojo | código de códec y estado |
| `--bar-bg` / `--log-bg` / `--log-txt` | superficies de barra y log | paneles de detalle |
| `--panel3` / `--jobline` | fondos de chip y separador de trabajo | lista de trabajos |
| `--scrim` | velo de fondo de los modales | `.modal` |

### Roles semánticos (usar estos en componentes)

`--text-primary`, `--text-secondary`, `--surface-1..3`, `--border`,
`--border-soft`, `--primary`, `--ok`, `--warn`, `--danger`, `--info`,
`--on-accent`. Los alias `--acc` y `--bad` se conservan para el código
heredado. **Prohibido** escribir `#a855f7`, `#f59e0b`, `#34d399`, etc. en un
componente nuevo: equivalen a `--violet`, `--h264`, `--h265`.

### Tipografía

`system-ui` primero (`--font-sans`); monoespaciada del sistema para logs y
cifras (`--font-mono`). Escala: `--text-2xs` 10.5, `--text-xs` 11, `--text-sm`
12, `--text-md` 12.5, `--text-base` 13, `--text-lg` 14 (base del `body`),
`--text-xl` 15.5, `--text-2xl` 18, `--text-display` 26. Interlineado:
`--leading-tight` 1.2 para títulos y `--leading-normal` 1.45 para texto.
No se usan tamaños intermedios arbitrarios; si falta uno, se añade a la escala.

### Espaciado y cuadrícula

Base de **4 px**: `--space-1` 4, `--space-2` 8, `--space-3` 12, `--space-4`
16, `--space-5` 20, `--space-6` 24, `--space-8` 32, `--space-10` 40,
`--space-12` 48. Los márgenes laterales del contenido en móvil son 16 px
(`--space-4`); en escritorio 18 px (`--gutter-x`), herencia de las vistas
existentes que no se ha movido para no alterar la densidad. La columna de
contenido se limita a `--content-max` **1100 px** y se centra a partir de
1200 px; el pie y la barra de selección la acompañan. Las pestañas y la
cabecera ocupan todo el ancho.

### Radios, elevación, movimiento y capas

- Radios: `--radius-xs` 6, `--radius-sm` 8 (botones, chips), `--radius` 12
  (tarjetas), `--radius-md` 10, `--radius-lg` 14, `--radius-xl` 16,
  `--radius-pill` 999.
- Sombras: `--shadow-sm`, `--shadow`, `--shadow-lg`; el velo de modal es
  `--scrim` (más suave en tema claro); el anillo de foco es
  `--ring` (3 px del acento al 30 %).
- Movimiento: `--dur-fast` 140 ms, `--dur-base` 180 ms, `--dur-slow` 320 ms,
  `--ease` `cubic-bezier(.2,.8,.25,1)`. Respeta `prefers-reduced-motion`.
- Capas: `--z-sticky` 5, `--z-bottom` 15, `--z-selection` 18, `--z-top` 20,
  `--z-menu` 30, `--z-toast` 40, `--z-modal` 50, `--z-confirm` 70,
  `--z-tip` 300.

### Rupturas

Se usan literales en las `@media` (CSS no admite variables en la condición):
**560** (móvil compacto), **620** (formularios en columna), **700**, **820**
(navegación y tabla deslizantes), **900** (Ajustes en una columna), **1000**
(cabecera), **1100** y **1200** (centrado de contenido). Referencias de
auditoría: escritorio 1440, tablet 768, móvil 390 px.

## 4. Componentes y estados

- **Botón** (`.btn`): primario con acento y `--on-accent`; fantasma y
  `tiny` para acciones secundarias; `danger` para borrar; `tune` violeta para
  ajustar. Todos con radio 8 y transición `--dur-fast`. En `pointer: coarse`
  la altura mínima es 36 px.
- **Pestañas** (`.tab`): indicador deslizante; en ≤820 px la barra se
  desliza dentro de su carril con `scroll-snap` y no ensancha la página.
- **Chip y filtro** (`.chip`, `.chipfilter`): estado activo por color +
  borde; el texto siempre está presente.
- **Campo** (`.field`): etiqueta y control inseparables; `.setrow` pasa a
  columna en ≤620 px con `align-items: stretch` para que los controles no
  desborden.
- **Tabla**: cabecera fija en escritorio; la biblioteca se desliza en su caja
  en ≤820 px con `min-width` 720 para no comprimir columnas. En Pendientes móvil
  se muestran Carpeta, Archivos, Tamaño y Tiempo; Ahorro y Coste son
  secundarias y se ocultan.
- **Barra de selección**: fija abajo; en ≤560 px se compacta a tres filas y
  oculta "Nuevo perfil" y "Limpiar" (están en sus vistas), para no tapar la
  lista.
- **Estados de trabajo**: `--ok`, `--warn`, `--danger` con texto además de
  color; el botón de pausa dibuja su icono con máscara CSS (sin emoji).
- **Foco**: contorno de 2 px con `outline-offset: 2px` en controles; los
  campos conservan su anillo propio.

## 5. Responsive

- **Escritorio (≥1200)**: contenido centrado a 1100 px; cabecera en tres
  zonas (marca, pestañas, acciones).
- **Tablet (701–1000)**: cabecera en dos filas (marca + acciones, pestañas);
  ahorra ~100 px de alto. Ajustes en una columna.
- **Móvil (≤700)**: cabecera en tres filas (marca + Rescanear, pestañas en
  carril, búsqueda a lo ancho cuando existe). En Pendientes los campos van en
  filas completas.
- **≤560**: barra de selección y pie compactos.

## 6. Accesibilidad

Contraste medido (WCAG 2.x, texto normal):

- Oscuro: texto/fondo 16,27; secundario/panel 6,19; texto sobre acento 6,69;
  aviso sobre panel 10,5; éxito 9,11; info 9,7; peligro 6,33.
- Claro: texto/fondo 16,33; secundario/blanco 5,45; blanco sobre acento 4,89;
  aviso 5,02; éxito 5,48; peligro 6,47; violeta 6,98; cian 5,36.

Todo par cumple AA (≥4,5) para texto normal. Los estados usan texto además de
color. Los iconos de carpeta, pausa y audio son máscaras SVG (no dependen de
una fuente emoji). Los `label` enlazan con su control; `.field` evita
separarlos al envolver. Los objetivos táctiles crecen con `pointer: coarse`.
Pendiente: revisión con lector de pantalla real y zoom 200 %.

## 7. Auditoría y verificación

`scripts/design_audit.py` (CDP, sin Playwright) captura las siete vistas a
1440×900, 768×1024 y 390×844, mide `scrollWidth` frente a `innerWidth`, lista
elementos que se salen y celdas de la tabla, y guarda `auditoria.json`.
Devuelve 1 si hay desbordes. Con `--theme` aplica un tema desde Ajustes y
**restaura el del usuario** al terminar (el selector guarda al instante).

Resultado de la última pasada: **21 capturas, 0 desbordamientos**
(`auditoria.json`). Las capturas finales están en
`/opt/data/cache/scratch/audit_final/` (tema Océano, 21 PNG); las revisiones
visuales se hicieron con `vision_analyze` sobre las vistas home, lib, pending,
queue, tests, presets y settings en los tres anchos, más Ajustes y Pendientes
en tema claro.

Problemas detectados y corregidos durante la auditoría:

1. En móvil la página se ensanchaba a 594–662 px por el índice de Ajustes, la
   barra de pestañas, la tabla de biblioteca y la de pendientes.
2. `.setrow` en columna no estiraba sus hijos y la rejilla de temas tomaba su
   ancho máximo (624 px dentro de 316).
3. En ≤820 la cabecera ocultaba la columna 8 y el resto de celdas se
   desplazaba, por el desfase de una columna entre «Creado» y «Compartido».
4. La cabecera fija de Pendientes se anclaba a mitad de la tabla al meterla
   en una caja con scroll propio.
5. En móvil la barra de selección medía 154 px y tapaba media lista; el pie
   partía en dos líneas.
6. Los iconos emoji de carpeta, pausa y audio salían como tofu en entornos sin
   fuente emoji; ahora son máscaras SVG.
7. Botones con colores fijos (#05121f, #f59e0b, #a855f7…) ilegibles en temas
   claros; ahora usan `--on-accent` y los semánticos.
8. Foco: `outline:none` sustituido por contorno visible en todos los controles.

## 8. Reglas para futuras modificaciones

1. Antes de tocar interfaz, leer este documento y el bloque de tokens.
2. Usar tokens; si falta uno, añadirlo a `:root` y documentarlo aquí.
3. Nada de espacios que no sean múltiplos de 4 px salvo los márgenes
   heredados (18 px) y la escala tipográfica.
4. Colores crudos solo dentro de `:root` y de los bloques de tema.
5. Un componente nuevo se construye con los existentes (botón, chip, campo,
   tarjeta); no se duplica CSS.
6. Después de un cambio, ejecutar `scripts/design_audit.py` en los tres anchos
   y revisar las capturas de las vistas afectadas (no basta con que compile).
7. En móvil no se oculta información primaria; lo secundario se acorta, se
   desliza o se mueve a su vista, y se documenta aquí.
8. No se cambia un tema para arreglar un componente: se arregla el rol
   semántico.
