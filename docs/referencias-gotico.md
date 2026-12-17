# Referencias — Temática gótica (VisionAI Studio 3)

Fecha: 17 dic 2026 · Propósito: material de referencia para el tema **Gótico**
(mockup 5 y lote 3 · IV) y para la decisión **DD-8** (elección de diseño).
Fuentes localizadas por búsqueda web y extraídas el 17 dic 2026.

## Fuentes

| # | Fuente | Qué aporta | URL |
|---|--------|-----------|-----|
| 1 | StyleKit — Gothic UI Style | Tokens canónicos: violeta profundo `#2d1b4e`, sangre `#8b1a1a`, near-black `#0a0a0a`, **oro `#c9a227`**, violeta medio `#4a2d6e`. Reglas "sagradas": bordes de oro al 20–60 % de opacidad para definición estructural, arcos apuntados, tracking ancho en texto importante, transiciones lentas (~700 ms) "feel de velas". Prohibiciones: colores brillantes/alegres, elementos redondos/juveniles, sans-serif moderna en títulos, minimalismo sin ornamento, secciones blancas. | https://www.stylekit.top/en/styles/gothic |
| 2 | StyleShift — Gothic | Filosofía: "black is not presence of absence — it is presence" (la oscuridad es el estado del ánimum, todo lo demás es luz emergiendo). Ornamento arquitectónico (arcos, rosetones, tracería, espinas), no botánico. Blackletter solo display. Pairings tipográficos: **UnifrakturMaguntia + Crimson Text** (definitivo), Cinzel Decorative + EB Garamond, MedievalSharp + Sorts Mill Goudy, Pirata One + Crimson Text. Cuatro sub-paletas: **Cathedral** (violeta-negro + carmesí), **Velvet** (negros cálidos, rojos profundos), **Crypt** (piedra fría, plata), **Relic** (oro envejecido + pergamino — el manuscrito iluminado). Errores comunes ver infra. | https://styleshift.design/styles/gothic |
| 3 | daisyUI Trends — Gothic / Neo-Gothic UI | Layout: composiciones **axiales altas**, encuadre apuntado, ritmo vertical de catedral, contenido dentro de portales/nichos/sistemas de bordes ornamentales. **Densidad media**: ornamento concentrado en entradas y títulos; las zonas de lectura oscuras, tranquilas y espaciosas. Paleta: negro, azul noche, oxblood, pergamino + metales fríos y **tonos joya pequeños** (vidrio teñido). Blackletter/display dramático solo en títulos cortos; nav y cuerpo en serif legible. | https://trends.daisyui.com/trend/gothic-neo-gothic/ |
| 4 | Chris Lemke — Gothic Design Reference | Rasgos nucleares traducidos a UI: verticalidad dramática (proporciones altas y estrechas que ecoan la nave), **vidrio teñido como colorwork** (panelas de zafiro/rubí/esmeralda/ámbar sobre "plomo" oscuro), anclaje atmosférico oscuro (casi-negro, gris piedra, azul noche) para que lo iluminado "brille desde dentro", metáfora de arbotantes = **estructuras de soporte visibles** (líneas de grid expuestas, soportes de sidebar), manuscrito iluminado (capitulares ornamentales, bordes de viña, oro). | https://chrislemke.github.io/website_designs/designs/Gothic.html |
| 5 | gothic-ui-kit (MaximilianWik, GitHub) | Sistema gótico autocontenido: paleta `--black #0D0D0D · --stone #1A1A2E · --blood #6B0F1A · --gold #C9A84C · --bone #E8E2D0 · --ash #7D7873`; tipografía **Cinzel** (display) + **IM Fell English** (cuerpo); inventario de ornamentos SVG (esquina de tracería, rosetón 12 Mulliones, cuatrofol, portcullis como toggle móvil, cadena de diamantes, almenas como franja, texturas de piedra/pergamino/vidrio tileables 512 px); **glow de oro como señal universal de hover/focus** (`drop-shadow(0 0 20px rgba(201,168,76,.45))`); botones de arco apuntado, tarjetas con esquinas de tracería + cabecera de arco de vidrio teñido, checkbox de manuscrito iluminado. | https://github.com/MaximilianWik/gothic-ui-kit |
| 6 | sanctuary-ds/tokens (GitHub) | Design system de vidrio teñido en OKLCH: ejes **flavor** (`lauds` alba, `vespers` atardecer, `compline` noche, `matins` noche profunda), **accent** (ruby, ember, amber, gilt, verdure, viridian, azure, cobalt, indigo, amethyst, murrey, rose) y **glazing** (`pot-metal` sólido, `flashed` translúcido brillante, `grisaille` solo línea). Útil como vocabulario de acentos categoriales. | https://github.com/sanctuary-ds/tokens |
| 7 | @zevop/theme-gothic (npm) | Precedente de tema gótico **dark-only** en design system real: superficies azul-gris profundas, titulares display distressado, **acentos categoriales pastel que brillan sobre el oscuro como paneles iluminados**. Confirma el patrón "oscuridad + acento luminoso" para categorías/álbumes. | https://npmjs.com/package/@zevop/theme-gothic |

## Principios sintetizados

1. **La oscuridad es lienzo, no vacío.** Fondo near-black con undertone cálido o
   violeta (nunca negro neutro puro); el contenido iluminado debe "brillar desde
   dentro" (claroscuro de nave).
2. **Paleta canónica**: violeta profundo `#2d1b4e` + sangre `#8b1a1a` + near-black
   como base; **oro `#c9a227` para todo foco luminoso**; texto cuerpo en
   blanco-roto cálido (hueso/pergamino `#E8E2D0`), nunca blanco puro.
   Sub-paletas: Cathedral (clásica), Velvet (romántica cálida), Crypt (fría),
   **Relic** (oro + pergamino → nuestra variante clara "manuscrito iluminado").
3. **Tipografía**: blackletter o serif dramática SOLO en títulos cortos
   (masthead, H1); cuerpo y nav en serif clásica legible (Crimson Text,
   EB Garamond, IM Fell); tracking ancho/extra-ancho en texto importante;
   line-height generoso para compensar la densidad de la serif.
4. **Verticalidad y arco apuntado**: composiciones axiales altas y estrechas
   (eco de la nave), marcos y divisores apuntados, ritmo "hacia arriba";
   el círculo solo aparece como rosetón subdividido, nunca plano.
5. **Ornamento con propósito y dosificado**: tracería, rosetones, cuatrofoles,
   cadenas de diamantes, almenas; **bordes de oro al 20–60 % de opacidad** para
   definición estructural; ornamento concentrado en entradas/cabeceras, zonas
   de lectura tranquilas (densidad media — la catedral tiene aire entre elementos).
6. **Vidrio teñido como acento categorical**: tonos joya (rubí, zafiro,
   esmeralda, ámbar) en piezas pequeñas sobre "plomo" oscuro → mapeo natural a
   colores de álbum/categoría; el resto de la UI se queda en el trío
   violeta/oro/sangre.
7. **Manuscrito iluminado** (variante clara/Relic): capitulares ornamentales
   (drop caps), bordes de viña, oro sobre pergamino oscuro, marginalia (❦),
   "biblioteca de monasterio a medianoche".
8. **Interacción**: glow de oro como señal universal de hover/focus;
   transiciones lentas (~700 ms) "de velas"; esquinas **0 px — nada de
   border-radius suave** (la suavidad contradice la estética; nuestro mockup
   usa radio 8 px como concesión a la legibilidad Windows).
9. **Estructura visible**: metafora de arbotantes — grids y soportes expuestos
   (líneas de estructura visibles en sidebar/margen) como lenguaje de ingeniería.
10. **Crimson por rareza**: el rojo sangre funciona por escasez — reservado a
    títulos principales y UNA excepción de acento (peligro/badges), nunca en
    borders+links+botones a la vez.

## Anti-patrones (errores comunes documentados)

- Blackletter en cuerpo de texto → ilegible; siempre pairing con serif legible.
- Demasiado rojo → paleta monótona; el carmesí trabaja por rareza.
- Confundir oscuro con ilegible → el cuerpo debe mantener contraste
  (hueso cálido sobre near-black es legible y atmosférico a la vez).
- Clichés de Halloween (murciélagos, calaveras, sangre goteando, telarañas):
  el gótico real es **arquitectónico y tipográfico**, estructural, no ilustrativo.
- Ignorar el espacio blanco → apretar contenido contradice el principio de
  catedral (altura y aire entre elementos estructurales).

## Mapeo al mockup 5 · Gótico (estado 17 dic 2026)

**Ya alineado con las referencias:** oro `#c9a227` exacto; sangre `#8b1a1a`
exacta (peligro/badges); fondo `#120B1A` con undertone violeta-cálido (nunca
negro puro); texto hueso `#EDE4D0`; serifa Palatino small-caps en titulares y
nav; bordes/filetes de oro; transición "vela" 550 ms (familia de las 700 ms
canónicas); marginalia ❦ en secciones; variante clara = manuscrito iluminado
con doble filete (lectura "Relic"); textura de piedra en oscuro y pergamino en
claro; grid estricto (eco de estructura visible).

**Mejoras candidatas** (para aplicar si el usuario eligiera Gótica en DD-8):

1. **Masthead en blackletter** solo para el título de la app ("VisionAI" en la
   barra de título o el logo): UnifrakturMaguntia / Pirata One — requiere
   fuente empaquetada (ver restricción offline abajo).
2. **Arcos apuntados** como motivo de encuadre: cabecera de las tarjetas del
   panel derecho o de la vista de detalle (clip-path o SVG), divisor de
   sección con rosetón/cuatrofol en el centro (estilo gothic-ui-kit).
3. **Glow de oro en hover/focus** (`drop-shadow`/`box-shadow` dorado suave)
   como señal de interacción universal del tema.
4. **Acentos joya de vidrio teñido** para álbumes/categorías (rubí, zafiro,
   esmeralda, ámbar en piezas pequeñas sobre plomo oscuro).
5. **Drop cap iluminada** en el informe de organización (ORG-4) y en la
   cabecera de la vista de detalle.
6. **Tracking ancho** en títulos de sección y labels (`.card h3`, `.sec-head`).
7. **Cadenas de diamantes / almenas** como divisores horizontales sutiles
   (ornamento en entradas, no en lectura).

**Restricción offline (constitución #5):** las fuentes blackletter no son
del sistema Windows. Si se adoptan, deben empaquetarse en el repo (o
descargarse en setup con checksum, como los pesos de modelos) — nunca
`@import` de Google Fonts en runtime. Palatino Linotype sí es fuente de
sistema (Windows) y ya es la base actual.

## Siguiente paso

Estas referencias alimentan la decisión **DD-8** (spec 001): el usuario elige
la dirección de diseño (Aurora, Gótica refinada con este material, u otra
combinación) antes de escribir código de GUI (constitución #4).
