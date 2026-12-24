# Sistema extensible de temas de VisionAI Studio 3

VisionAI carga los temas desde un **registro único** sin tocar Python, HTML ni JavaScript:

1. **Temas integrados**: definidos en `registry.json` (`aurora`, `vaporwave`, `neu`, `hneu`, `glass`).
2. **Temas personalizados**: cualquier archivo `.json` dentro de `custom/` cuyo nombre **no** empiece por `_` se detecta automáticamente al arrancar o al pulsar **«Recargar temas»** en **Ajustes → Apariencia**.

## Cómo crear un tema nuevo en 30 segundos

1. Copia `custom/_plantilla_tema.json.example` a `custom/mi_tema.json`.
2. Cambia `id` (solo minúsculas, números, `-` o `_`, p. ej. `"cyber_amber"`), `nombre`, `descripcion`, `muestra` y los colores de `fondos` (`oscuro` y `claro`, usados también para teñir la barra de título nativa de Windows).
3. Ajusta los tokens CSS bajo `tokens.oscuro` y `tokens.claro` (y opcionalmente `css_extra` para efectos como scanlines, sombras neón o fuentes).
4. Pulsa **«Recargar temas»** en **Ajustes → Apariencia** (o reinicia la app). El nuevo tema aparecerá automáticamente en la barra superior, en Ajustes y se guardará entre sesiones.
