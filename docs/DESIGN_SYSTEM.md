# Sistema de Diseño y Pautas Oficiales — Saturn

Este documento define las reglas visuales, tokens semánticos y contratos de accesibilidad obligatorios para toda la interfaz web/nativa de Saturn (`src/visionai/gui_web/web/`). Estas reglas están verificadas automáticamente por `tests/test_design_system.py`.

---

## 1. Contrato cerrado de Tokens Semánticos

Todo tema integrado ([app.css](../src/visionai/gui_web/web/app.css), [themes.css](../src/visionai/gui_web/web/css/themes.css)) o personalizado (`themes/custom/`) debe definir el conjunto completo en modo oscuro y modo claro:

- **Superficies:** `--page`, `--app-bg`, `--glass`, `--glass-strong`, `--glass-soft`, `--track`.
- **Texto e iconos:** `--tx` (primario), `--mu` (secundario), `--ic` (iconos), `--ph` (placeholder).
- **Bordes y elevación:** `--bd`, `--bd-soft`, `--inset`, `--sh-card`, `--sh-win`, `--sh-acc`.
- **Acentos y estados:** `--acc1`, `--acc2`, `--acc-ink`, `--link`, `--green`, `--badge`, `--danger`.
- **Scrollbars:** `--sb`, `--sb-hi`.

**Reglas estrictas:**
- **Prohibido** usar variables no declaradas sin fallback (p. ej. `--bg`, `--fg`, `--pill`).
- **Prohibido** usar `[data-mode="dark"]`: Saturn usa `body:not(.light)` para oscuro y `body.light` para claro.
- Evitar colores literales (`#fff`, `#000`) en controles compartidos salvo capas sobre fotografía/vídeo.

---

## 2. Contraste WCAG 2.1 AA en los 10 modos (5 temas × claro/oscuro)

- Texto normal (`--tx` y `--mu` sobre `--app-bg`): **≥ 4,5:1**.
- Iconos y bordes interactivos (`--ic` sobre `--app-bg`): **≥ 3,0:1**.
- Texto sobre botones primarios (`--acc-ink` sobre `--acc1` y `--acc2`): **≥ 4,5:1**.

---

## 3. Escala tipográfica oficial (7 pasos)

```css
--fs-2xs: 11px;  /* badges, atajos kbd, presets XS–XL (mínimo absoluto interactivo) */
--fs-xs:  12px;  /* chips, pills, pies de tarjeta, metadatos */
--fs-sm:  13px;  /* texto principal de UI, menú lateral, botones */
--fs-md:  14px;  /* entradas de búsqueda, subtítulos destacados */
--fs-lg:  16px;  /* títulos de diálogo y tarjetas */
--fs-xl:  22px;  /* títulos de vista (.greet h1) */
--fs-2xl: 26px;  /* métricas principales en Informe */
```

Todo contador, tamaño en píxeles, porcentaje o tiempo usa `font-variant-numeric: tabular-nums`.

---

## 4. Ritmo espacial (base 4 px) y 5 radios de borde

```css
--sp-1: 4px;   --sp-2: 8px;   --sp-3: 12px;
--sp-4: 16px;  --sp-5: 20px;  --sp-6: 24px;

--r-xs: 6px;     /* badges internos, migas, atajos */
--r-sm: 10px;    /* inputs, botones compactos, opciones de menú */
--r-md: 12px;    /* miniaturas .ph, paneles secundarios */
--r-lg: 16px;    /* tarjetas .glass, diálogos, popovers */
--r-pill: 999px; /* pills, chips, .icon-btn, sliders */
```

---

## 5. Arquitectura de capas `z-index` (8 niveles)

```css
--z-base:     1;   /* contenido normal y overlays dentro de tarjetas */
--z-sticky:   20;  /* cabeceras pegajosas y barras de selección internas */
--z-topbar:   40;  /* barra superior .topbar y panel derecho flotante <= 1080px */
--z-floating: 60;  /* .selbar, .btn-top, tira colapsable .prog */
--z-popover:  80;  /* menús desplegables .dd-menu */
--z-modal:    200; /* .scrim (#visor y diálogos modales) */
--z-toast:    300; /* #toast */
--z-critical: 500; /* login/desconexión remota, drag ghost y bordes de ventana */
```

Los diálogos y el visor (`--z-modal`) siempre están por encima de las barras flotantes y del progreso (`--z-floating`).

---

## 6. Anatomía unificada de controles

- **Alturas estándar:** `--ctl-h-xs: 26px` (controles compactos / presets), `--ctl-h-sm: 32px` (`.chip`, `.pill`, `.btn.sm`), `--ctl-h-md: 36px` (`.btn`, `.icon-btn`).
- **Móvil (`body.modo-movil`):** objetivo táctil mínimo **40×40 px**.
- **Barra de tamaño (`.galeria-tam`):** grupo compacto alineado a la derecha con toggle `Cuadrícula` (icono SVG + texto), divisor vertical `1 px`, control segmentado `XS–XL` de ancho uniforme (`min-width: 30px`) y slider sobrio (`thumb: 14px`) con lectura `tabular-nums`.

---

## 7. 4 Breakpoints oficiales

- `<= 640px`: móvil compacto.
- `<= 768px`: móvil / tablet vertical (navegación compacta, visor apilado).
- `<= 1080px`: escritorio estrecho (panel derecho como cajón superpuesto).
- `max-height: 680px`: pantallas bajas (barra superior y visor compactos).

---

## 8. Accesibilidad: foco, teclado y movimiento

- Todos los elementos interactivos heredan el anillo global `:focus-visible` (`outline: 2px solid var(--acc1); outline-offset: 2px`).
- Los campos con contenedor propio (`.search`, `.pers-busq-inp`) muestran foco en el contenedor vía `:focus-within`.
- `@media (prefers-reduced-motion: reduce)` detiene animaciones, transiciones y desplazamiento suave globalmente.

---

## 9. Verificación automática

Ejecuta `pytest tests/test_design_system.py` tras cualquier cambio de CSS o tema para validar automáticamente:
1. Cero variables CSS indefinidas sin fallback.
2. Cero selectores muertos `[data-mode=...]`.
3. Contraste WCAG AA (`>= 4,5:1`) en texto principal, secundario y botones primarios de todos los temas.
4. Presencia de los tokens oficiales (`--fs-*`, `--sp-*`, `--r-*`, `--z-*`), `:focus-visible` global, `prefers-reduced-motion` y breakpoints oficiales.
