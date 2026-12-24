# Contribuir a VisionAI Studio 3

Crea una rama desde `main` y limita cada solicitud de cambios a un objetivo claro. Consulta la [auditoría técnica](docs/auditoria.md) para el histórico de hallazgos resueltos y criterios de calidad.

## Estructura

| Directorio | Responsabilidad |
| :--- | :--- |
| `src/visionai/engines/` | Decodificación, inferencia GPU y puente Rust. Nunca importa `core/` ni la GUI. |
| `src/visionai/core/` | Catálogo SQLite WAL, registro, sincronización de disco, duplicados, análisis facial e informes. Nunca importa la GUI. |
| `src/visionai/gui_web/` | Ventana pywebview, API modular, servidor multimedia loopback, registro de temas y frontend (`web/js/`, `web/themes/`). |
| `rust/visionai_rust/` | Extensión nativa PyO3/Rayon (escaneo, EXIF/dimensiones, SHA-256, miniaturas SIMD y pHash). |
| `src/visionai/gui/` | Interfaz alternativa de escritorio. |
| `src/visionai/cli.py` | Comandos de consola y salida JSON. |
| `tests/` | Pruebas de Python, paridad Rust y contratos del frontend. |

## Verificación local

Instala las [dependencias](README.md#primeros-pasos) y Node.js 26. Ejecuta en CMD desde la raíz. Crea siempre los archivos de prueba bajo `tmp_path` o en un directorio temporal nuevo; nunca apuntes una prueba a una biblioteca personal.

```bat
set "PYTHONPATH="
.venv\Scripts\python.exe -m pytest -q -ra
.venv\Scripts\python.exe scripts\smoke_gui_web.py
node --check src/visionai/gui_web/web/app.js
node --test tests/*.test.cjs
```

Las pruebas de integración pueden omitir casos por falta de pesos, extensiones o características del sistema de archivos. Registra las omisiones junto a los resultados. El script de humo ejercita la API, no la ventana de WebView2. Para una comprobación ligera sin descargar PyTorch:

```bat
uv run --isolated --no-project --python 3.12 --with pytest==9.2.0 --with numpy==2.5.5 python -m pytest -q tests/test_smoke.py tests/test_catalog.py
```

## Criterios de revisión

1. Reproduce el defecto con una prueba que falle antes del cambio. No elimines una aserción para ocultar una regresión.
2. Usa consultas parametrizadas y limita las transacciones de escritura. Conserva correcciones manuales, historial y originales. Si cambia el esquema, prueba un catálogo anterior y documenta la recuperación.
3. Para UI, comprueba teclado, foco, modo claro y oscuro, carga tardía y más de una página de resultados. Las capturas deben usar solo datos de demostración.
4. Para rendimiento, informa tamaño, equipo, ruta CPU/GPU, caché fría o caliente y mediana de varias ejecuciones. Verifica primero que los resultados sean equivalentes.
5. Antes del envío, usa `git diff --cached --check` y revisa los archivos incluidos. No subas entornos, pesos, catálogos ni herramientas de autenticación.

Las incidencias de seguridad se tratan por separado: [SECURITY.md](SECURITY.md).
