# Guía de Diseño — Galería VisionAI 3 · Lote 4

Fuentes investigadas (dic 2026): Akilima layer-game-ui, StyleKit (JRPG/Gothic/Japanese), designmd.app (Gothic/Vaporwave/Kawaii/ASCII-TUI), daisyUI trends (Gothic-neo-gothic, Kawaii UI, FUI/HUD, Vaporwave), designbycurio (Cyberpunk 2077), Anti-Boring vibestyle, chrislemke website_designs (Cyberpunk/Gothic), musicalbee design-ontology (Vaporwave), digitalheroesco (Vaporwave), Omoro (Vaporwave), Polaris Pixels (Kawaii), vocab.design (Kawaii UI), kaarwan/e2japan/wepage (principios japoneses), ratacat terminal-ui-design, awesome-tui-design, SmartCLI/ansi.murad.gg (ANSI/demoscene), ixdf/EducaWeb/group107/uxatlas/anima/uxmagic (reglas universales de UI), críticas reales de Diablo IV (Reddit r/diablo4 + foro Blizzard de un graphic designer), Vill8tion y Humble Studios (UI kits de fantasía).

---

## Parte 1 · Reglas globales de interfaz (valen para TODOS los temas)

1. **Un foco dominante por vista.** Jerarquía con tamaño, peso, color, posición y espacio; lo más grande/contrastado = lo más importante. Nada compite con el foco (EducaWeb, uxatlas).
2. **Rejilla de espaciado de 8 px.** Valores: 4, 8, 16, 24, 32, 48, 64, 80. Prohibidos valores one-off. Proximidad por relación: *tight* (misma unidad semántica), *medium* (mismo grupo), *wide* (secciones distintas) (group107, e2japan).
3. **Alineación a un grid común.** Todo elemento se alinea con algo; borde izquierdo fuerte para texto; datos (fechas, tamaños, estados) escanean en ejes predecibles (EducaWeb, group107).
4. **Repetición = tokens.** Color, escala tipográfica, espaciado, radio y sombra definidos una vez y reutilizados; la misma acción siempre se ve y behave igual (group107).
5. **Contraste medible.** Texto ≥ 4.5:1 (objetivo AAA ~18:1 en temas oscuros técnicos). El neón/brillo se reserva para información activa o crítica; el texto de cuerpo va off-white, nunca neón (fatiga) (handbook 32-ui-design-styles).
6. **Máximo 2 tipografías** (display + cuerpo) + monoespaciada solo para datos/cifras. Jerarquía por tamaño/peso, no por adornos. Crítica D4 confirmada: mezclar 3+ fuentes «quema los ojos» (wowhead/foros).
7. **Máximo 5 colores por tema**: base, superficie, texto, 1 acento, + semánticos (peligro/éxito). La importancia/rareza se marca con **borde de color**, no con fondo completo (lección Diablo IV: borders por rareza; fondos enteros = ruido).
8. **El espacio en blanco es diseño**, no resto. Ma (japonesa): secciones separadas 80–120 px, ancho de lectura 600–720 px, line-height 1.8–2.0 (StyleKit japanese).
9. **Disciplina de textura (regla nine-slice de Akilima): ornamento solo en esquinas y bordes; el centro queda plano o con textura uniforme.** Filigranas, remaches, gemas y biseles en las esquinas; madera/pergamino/cepillado en el centro. Un emblema centrado rompe la repetición del panel.
10. **Iconos legibles al tamaño real.** Menos elementos + trazos más gruesos; se diseña para el tamaño más pequeño (64 px), no para el grande (Akilima).
11. **Prohibido emoji como contenido en la UI.** Sistema de iconos SVG con gramática compartida (grosor de trazo, radio, paleta, dirección de luz) (designmd: «No emojis in UI — use icon system only»). El emoji de placeholder era LA falla estética del lote 3.
12. **Movimiento con intención.** Menús y selección: corte duro 75–120 ms (JRPG: imita mando, nunca ease suave). Atmósfera: transiciones lentas 600–700 ms (gótica: vela). Kawaii: bounce/squash con spring. Todo respeta prefers-reduced-motion.
13. **Estados visibles.** Hover, activo y focus siempre perceptibles; en paletas pastel el foco rompe la regla (ink más oscuro o anillo fuerte) porque no hay otro way de decir «mira aquí» (vocab.design).
14. **Densidad intencional.** Un dashboard denso y un zen single-focus son ambos válidos; la clave es la intencionalidad, no la intensidad (ratacat). Elegir por tema y no mezclar.
15. **La interfaz es diegética.** Debe pertenecer al mundo del tema (terminal del caballero, HUD del netrunner, códice del aventurero), no ser un overlay moderno con skins pegados (designbycurio: «no pegar amarillo brillante sobre un layout redondeado convencional»).

---

## Parte 2 · Puntos clave por temática

### I · Caballero ASCII (TUI/fósforo)
- **Layout**: sesión de terminal a pantalla completa: barra de estado arriba y abajo, menú-árbol a la izquierda con números de línea, salida con encabezados `##`.
- **Jerarquía por bold/dim/inverso** (video inverso = selección), nunca itálica (ratacat: soporte pobre).
- **Bordes box-drawing** ┌─┐│└┘ (single-line = clean/modern); cero radio.
- **Paleta**: negro absoluto + fósforo; único acento rojo sangre #e03030; texto #e8e4da; dim #8b8578. Claro = zine de papel.
- **Materiales**: ruido CRT (screen) + scanlines; papel de zine en claro. Textura solo en chrome.
- **Tipografía**: monoespaciada única; tamaños 11/12.5/14; cursor ▌ parpadeando.
- Referencias: tu captura original · ansi.murad.gg (CP437, disciplina 16 colores) · awesome-tui-design (minimal) · ratacat terminal-ui-design · designmd ASCII/TUI.

### II · Cyberpunk (HUD de centro de mando)
- **Layout**: centro de mando asimétrico: barra de comando arriba (chips de estado + barras segmentadas), riel de iconos fino a la izquierda, viewport central, **columna de telemetría a la derecha**, ticker abajo. Paneles de tamaños distintos = multi-monitor (chrislemke).
- **Tres niveles de señal**: crítico = hazard yellow #fee715, datos = cian #00f0ff, ambiental = dim violeta. Glow SOLO en activo/crítico (handbook).
- **Formas**: clip-path 45°, cero radio, L-brackets (Kiroshi), rejillas densas con separadores finos, padding 12–20 px.
- **Tipografía**: display angular en MAYÚSCULAS con tracking (Rajdhani/Orbitron como referencia; aquí monoespaciada del sistema), mono para cifras, tracking ancho solo en labels cortos. Cuidado: condensed ilegible a tamaños pequeños (Anti-Boring).
- **Materiales**: near-black/void + hormigón + hex-grid + circuitos. Texto off-white, no neón.
- Referencias: designbycurio (pantalla CP2077) · Anti-Boring (Oxanium 800/Barlow/Share Tech Mono) · daisyUI FUI-HUD · Spikesix handbook 30 · interfaceingame.

### III · Vaporwave (escritorio retro)
- **Layout**: escritorio Win95: barra de menú (Archivo/Editar/Ver), toolbar con botones biselados, y **el contenido vive dentro de ventanas retro** (borde bisel 2 px, barra de título 24 px, 3 botones cuadrados — directiva de musicalbee design-ontology).
- **Tipografía**: titulares UPPERCASE tracking +0.2–0.3em + línea de katakana al 50% del tamaño; solo pesos 400/700; tamaños 14/18/36/72; leading 1.1 display / 1.6 body.
- **Paleta (oscura)**: Night Violet #2A1B5C fondo, Neon Pink #FF71CE primario, Cyan #01CDFE acento, #B967FF secundario, Sun Yellow #FFFB96 highlight, Window Grey #C0C0D8. Texto sobre violeta ≥ 7:1. **El neón porta titulares/bordes/glow, no texto largo.**
- **Paleta (clara, Omoro)**: lavender #C3A6E0, mint #A0E4CB, salmon #F4A688, teal #00FFFF sobre near-white; «vaporwave es luz, no oscuridad»; sin rejilla formal: elementos flotan/solapan; damero/mármol en tileado; glitch/scanlines como textura poética.
- **Motion**: deriva lenta, degrade VHS, loop de atardecer; nunca bouncy rápido.
- Referencias: musicalbee design-ontology/vaporwave · digitalheroesco · daisyUI vaporwave · designmd vaporwave-45 · Omoro · vocab.design.

### IV · Gótica (catálogo axial) — RETIRADO el 17 dic 2026 (DD-12; el usuario lo rechazó: «ese diseño es pesimo»)
- **Layout**: composición axial alta y **simétrica bilateral**: masthead centrado (rosetón + título small-caps + lema latino), nav horizontal con hairlines doradas, página enmarcada por **borde de manuscrito** (doble filete + outline offset), secciones con divisor ornamental ❦, colofón al pie.
- **Verticalidad drives jerarquía**; apilar alto y estrecho; nada de expansión horizontal (StyleKit gothic).
- **Ornamento estructural**: tracery/filetes refuerzan grid y contención, nunca flotan (designmd). Simetría formal en headers y navs (chrislemke).
- **Paleta**: negro/violeta profundo #2d1b4e, sangre #8b1a1a, oro #c9a227 (bordes al 20–60% de opacidad para definición estructural), pergamino; jewel tones solo en vidrio. Claro = manuscrito iluminado (marfil + oro + oxblood) con **drop cap**.
- **Tipografía**: blackletter/dramático SOLO en títulos cortos; serif old-style legible para nav y cuerpo; tracking-wider en texto importante.
- **Prohibido**: pasteles alegres, formas redondas cute, sans moderna en títulos, sobre-simplificación, animación elástica, secciones blancas. Motion: vela 600–700 ms.
- **Miniaturas**: vidrieras lancet (arco apuntado) en grid estricto; icono dorado dentro del vidrio.
- Referencias: daisyUI gothic-neo-gothic · designmd gothic · StyleKit gothic (showcase + tokens) · chrislemke gothic.

### V · Anime (diario de stickers kawaii)
- **Layout**: diario/sticker book: app bar pegajosa con mascota-original de cara simple + búsqueda pill; tira horizontal «Hoy» con cards anchas; masonry de stickers; FAB redonda abajo-derecha; divisores suaves. Flujo centrado apilado, acciones esenciales grandes y libres de decoración alrededor (daisyUI kawaii).
- **Formas**: «radio mayor que la forma que encierra» — radius 20–28 px, controles chunky con **sombra dura de caramelo** (vocab.design). Todo redondeado: el radio es confianza (designmd).
- **Color**: 3–4 pasteles máx + 1 acento saturado; **una sola tinta oscura cálida (#4a3550) para TODO el texto** — pastel sobre pastel queda bajo el piso de contraste; los estados que deben notarse (error, focus) rompen la regla pastel (vocab.design). Evitar pastel-on-pastel para texto (Polaris).
- **Proporciones**: oversized head / tiny body; reducir detalle a esencia emocional; sparkles/estrellas con moderación (2–3 por vista, no más).
- **Motion**: bounce/squash con spring (stiffness ~120, damping ~20), blink lento; reduced-motion respetado.
- **Mascota**: personaje original propio con cara simple (nunca personajes con licencia) (Polaris).
- Referencias: Polaris Pixels kawaii · designmd kawaii (+kawaii-sweet-pastel) · daisyUI kawaii-ui · vocab.design kawaii-ui.

### VI · Japonesa (zōsho, libro con ma)
- **Layout**: página de libro con **nav vertical a la DERECHA** (writing-mode vertical-rl — lecturaRight→izquierda, fukinsei/asimetría intencional); contenido con ma generoso (secciones separadas 80+ px, ancho 600–760 px, line-height 1.8–2.0); meses como **sellos hanko** (cuadrado bermellón rotado -3°, kanji blanco); pausas visuales para que el ojo descanse (StyleKit japanese).
- **Principios**: ma (espacio negativo intencional, escala 4/8/16/32/64 sin valores one-off), wabi-sabi (paleta apagada, tipografía ligera, decoración mínima, sombras <1 px o ninguna), fukinsei (asimetría balanceada), kanso (simplicidad) (kaarwan, e2japan, wepage, stellae).
- **Paleta**: índigo + bermellón sobre washi crudo (claro #faf6f0-ish) / papel índigo teñido (oscuro); oro kintsugi solo en oscuro; separadores «hechos a mano» (líneas onduladas SVG, bordes dashed sutiles).
- **Materiales**: washi con fibras, seigaiha como banda estructural (no decorativa suelta), shoji como rejilla de panel, kintsugi dorado como costura.
- **Tipografía**: serif clásica; kanji correctos y verificables (書院/目録/好人/人々/重複/帳面); tracking amplio en títulos.
- Referencias: kaarwan (principios japoneses en UI) · e2japan design guide · wepage 7 principios · StyleKit japanese-aesthetic · stellae Japandi · mintlify JPN patterns.

### VII · Fantasía (códice de aventurero) ← reconstruida
- **Layout**: menú de juego: panel izquierdo de hierro/madera con **filigrana y remaches dorados SOLO en esquinas y bordes, centro plano** (regla nine-slice de Akilima), lista de menú 36 px con marcador ◆ dorado y selección al 18% de oro; medidor de disco **segmentado** (8 celdas, barra HP JRPG); main = pergamino/envejecido con title band small-caps + filete dorado + sello de cera.
- **Tokens JRPG** (StyleKit): oro #fbbf24 = único color brillante (títulos, selección, cifras clave); ventana = borde 2 px + anillo exterior 1 px al 20% + bevel inset (0 1px 0 white 20%, 0 -1px 0 black 35%); card = doble stroke; feedback de menú **corte duro 75–120 ms, nunca ease**; base 8 px; radio cards 8 px, botones 6 px.
- **Materiales** (Vill8tion/Humble): hierro oscuro pulido, oro, madera de roble envejecida, pergamino antiguo; ranuras de inventario = cuadros de roble/hierro con centro plano; botones de acción =runas talladas; windows con title band y botón de cierre.
- **Rareza = borde de color** (azul mágico, dorado raro, verde set, naranja legendario en Diablo; aquí oro/arcano/azul decorativos en álbumes) — NUNCA fondo completo (lección D4).
- **Tipografía**: ornamental serif small-caps para títulos (Cinzel/Trajan como referencia; Palatino local) + serif legible para cuerpo; máx 2 familias; blackletter solo si existe y en títulos muy cortos.
- **Iconografía**: dorado grabado, trazos gruesos, legible a 32 px; gemas en las esquinas de marcos de retrato/álbum (4px gold corner marks); sellos de cera y ribbons para piezas destacadas.
- **Prohibido** (síntesis de críticas D4): UI gigante, fuentes redondas/gordas, ornamento «quesito» forzado, 3+ tipografías, drop-shadows en todo, títulos de pestaña inconsistentes.
- Referencias: Akilima layer-game-ui · StyleKit JRPG · Lyra game-ui-design · Vill8tion Medieval Fantasy RPG UI Kit · Humble Studios Fantasy RPG UI · critiques D4 (Reddit r/diablo4, foro Blizzard graphic-designer, Wowhead fonts).

---

## Parte 3 · Aplicación en el Lote 4 (`docs/mockups-ui-4.html`)

| Tema | Layout (nuevo, desde cero) | Piezas firma |
|---|---|---|
| I Caballero | Sesión TUI full-bleed (estado arriba/abajo, árbol con números de línea, salida `##`) | video inverso en selección, cursor ▌, medidor segmentado ▮▮▮▯ |
| II Cyberpunk | Centro de mando asimétrico (command bar + riel de iconos + viewport + telemetría derecha + ticker) | L-brackets, clip 45°, barras segmentadas, glitch raro, 3 niveles de señal |
| III Vaporwave | Escritorio retro (menú + toolbar + contenido DENTRO de ventanas biseladas) | sol a rayas + grid, katakana, REC ●, dialog Win95, chrome text |
| IV Gótica (retirado, DD-12) | Catálogo axial simétrico (masthead rosetón + nav horizontal + página-borde de manuscrito + colofón) | lancets de vidriera, ❦, drop cap en claro, lema latino, vela |
| V Anime | Diario de stickers (app bar con mascota + tira «Hoy» + masonry stickers + FAB) | sombra dura caramelo, tinta única #4a3550, sparkles ≤3, bounce spring |
| VI Japonesa | Libro zōsho (header washi + nav vertical derecha + páginas con ma + hanko de mes) | seigaiha estructural, shoji, kintsugi, kanji reales, sombras <1 px |
| VII Fantasía | Códice de juego (menú hierro con remaches + main pergamino con title band) | ◆ selección 18% oro, ranuras de inventario, medidor segmentado, sello de cera, rareza por borde |

**Sistema de iconos SVG** (común, gramática compartida, 24×24, currentColor): sun, wave, mountain, paw, pizza, people, face, city, moon, star, flower, torii, play, heart, camera, forest, gem, book, key, candle, scroll, crown, shield, tag, copy, trash, search. Todos legibles a 26 px (trazos ≥1.7).

**Cambios vs Lote 3** (por qué se veía horrible):
1. Emoji como contenido → sistema de iconos SVG (regla 11).
2. Textura en todas partes → disciplina nine-slice: textura en chrome/paneles, centros planos (regla 9).
3. Mismo esqueleto sidebar×7 → layout propio por tema (regla 15).
4. Tipografía sin jerarquía → escala por rol + máx 2 familias (regla 6).
5. Colores salpicados → ≤5 por tema con semántica fija (regla 7).
6. Movimiento aleatorio → timings con intención por tema (regla 12).

**Regla de oro de la skill ui-ux-pro-max**: «buen diseño no es apilar特效, es resolver problemas. Primero usabilidad, después belleza» — y «consistencia > innovación».

---

## Parte 4 · Mockup 5 (R6): 7 estéticas sobre base «Nuvora» + chrome Windows

| Estética | Referencia | Tokens clave | Motion firma / modo |
|---|---|---|---|
| Aurora | Nuvora (usuario) | malla pastel #E9D8F2…#F4F0E7, cristal blur(20px) saturate(140%), acento #CBB6EA→#B79FE0 | drift 36 s · claro y oscuro |
| Vaporwave | StyleKit «Neon Retro» | #ff71ce #01cdfe #0d0221, mint #05ffa1, violeta #b967ff, sunlight #fffb96; Space Grotesk + JetBrains Mono; radios 4 px; labels mayúsculas 0.24em | glow fantasma a 2 colores (3 px), drift 600 ms, glitch 2 px al pulsar, scanlines + grid · **solo oscuro** |
| Liquid Glass | StyleKit Apple Liquid Glass | papel #F3F2ED / mar #25414A, tinta #202929, sage #557B79; cápsulas 999 px, radios 24–28 px; cristal solo en controles flotantes, glint 1 px | spring 420 ms, press 0.96 en 110 ms · **claro y oscuro** |
| Neumorphism | StyleKit Neumorphism | monocromo #e0e5ec, sombra #b8bcc2, brillo #ffffff, acento #5546E0 (oscurecido de #6d5dfc para pasar AA sobre el base); pesos ≤600 | hover reduce blur («la mano echa sombra»), press invierte a inset · **solo claro** |
| Flora | Dribbble «Flora Branch» | #040302 #FAFAF9 #512618 #946553 #D1BAB1 #A29F9E; Cormorant Garamond solo display | hairlines finas, grano .03 · **solo oscuro** |
| Gothic Art | Dribbble «Gothic Art» (Blacklead Studio) | #050404 #3E403D #4E2519 #B2442B #A68E69 #D3BC8F; Playfair Display (itálica en secciones) | filetes de oro viejo, editorial de arte · **solo oscuro** |
| Survival | Dribbble «RE: Code Veronica» | carbón #040302, crimson #6F0108/#C42130 (REC/badges), oliva #545331, salvia #43594F/#6A8B68, menta #C4DDCD; Cormorant + JetBrains Mono HUD | REC parpadeante, scanlines + viñeta de vigilancia · **solo oscuro** |

Regla R6: las estéticas de modo único desactivan el toggle claro/oscuro (la referencia manda; tensión con D-3 anotada en GUI-4 — la resuelve DD-8). «Gothic Art» NO es el antiguo tema «Gótico» (retirado, DD-12). Fuentes de las referencias vía Google Fonts solo en el mockup; en la app real se empaquetan offline (constitución #5).