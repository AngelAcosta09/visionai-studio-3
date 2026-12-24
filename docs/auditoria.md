# Auditoría técnica · VisionAI Studio 3

> [!NOTE]
> **Estado actualizado (23 de diciembre de 2026):** Todos los hallazgos listados en esta auditoría (**P01, P02, F01, F02, F03, R01, U01, C01 y C02**) fueron corregidos y cubiertos con pruebas automatizadas en `tests/test_auditoria_fixes.py`, `tests/test_rust_parity.py`, `tests/test_optimizaciones_rendimiento.py` y `tests/test_mejoras_ux_rostros_video.py`. Se conserva íntegro el informe original debajo como trazabilidad técnica.

**22 de diciembre de 2026** · [Base `eb422cc`](https://github.com/AngelAcosta09/visionai-studio-3/tree/eb422ccc41eb5df07a03b0d9efc37d9361a0cfdc) · [Versión local en revisión](https://github.com/AngelAcosta09/visionai-studio-3/tree/revision/visionai-3)

**Decisión recomendada: no integrar todavía la rama de revisión.** El borrado definitivo requiere una corrección también en la base. En la rama, la paginación por temática y varias acciones del visor no funcionan como en la versión anterior. Esta auditoría documenta los hallazgos; no cambia la aplicación ni rebaja los requisitos de las pruebas.

## Prioridades

| Prioridad | Hallazgo | Dónde | Condición para cerrar |
| --- | --- | --- | --- |
| P0 · pérdida de datos | P01. El borrado puede eliminar un archivo de reemplazo | Ambas | Si cambia el original, no se elimina y se pide revisión. |
| P0 · alcance del borrado | P02. La lista, la confirmación y el conjunto borrado pueden diferir | Revisión | El alcance confirmado coincide con los IDs y versiones que se eliminan. |
| P1 · función | F01. «Cargar más» en Temática no añade las tarjetas | Revisión | Se ven todos los IDs exactamente una vez y se mantiene la posición de lectura. |
| P1 · función | F02. Etiquetas y sugerencias desaparecen del visor | Revisión | Cada flujo se puede completar desde la UI o se documenta su retirada y alternativa. |
| P1 · confianza | F03. Se puede iniciar una descarga al cargar el clasificador | Ambas | Un arranque sin modelos no inicia descargas sin consentimiento. |
| P2 · rendimiento | R01. Cada página temática vuelve a ordenar todo el resultado | Revisión | La segunda página reutiliza el orden si no cambió el catálogo. |
| P2 · interacción | U01. Foco fuera del visor y confirmación destructiva preseleccionada | Ver detalle | Recorrido seguro con Tab, Mayús+Tab, Enter y Escape. |
| P2 · fiabilidad | C01. La GUI alternativa pierde el error original | Revisión | Un fallo de indexación muestra el motivo sin una segunda excepción. |
| P3 · mantenimiento | C02. Contratos y dependencias difíciles de verificar | Revisión | Pruebas de comportamiento, configuración portable y validación del módulo nativo. |

## Papelera

**P01 — confirmado con archivos desechables en ambas versiones.** Se registró un archivo temporal indicando tamaño y fecha, se envió a la papelera del catálogo y se sustituyó su contenido por otro de tamaño distinto antes del borrado. La API informó un borrado correcto, sin fallidos, y el reemplazo dejó de existir. Se repitió contra una copia limpia de la base. **No usar Borrar ni Vaciar con originales.** Restaurar una referencia no recupera bytes ya eliminados.

En `gui_web/api_organizacion.py:50–76` (base: `gui_web/api.py:1298–1332`) se consultan ID, ruta y estado; no se verifica que el contenido siga siendo el que se confirmó. Además, entrar en `with Catalog(...)` gestiona el cierre, no reserva por sí solo una transacción de escritura (`core/catalog.py:228–235`). La carrera con una restauración simultánea es un riesgo de diseño, no una carrera reproducida en esta auditoría.

**Propuesta:** suspender el borrado físico ante identidad dudosa, conservar la fila y mostrar el motivo. Registrar la identidad del original al enviarlo a la papelera; volver a comprobar estado, identidad y alcance al confirmar. Separar recuperación de fallos de disco y de SQLite: el rollback de una base no restaura un archivo. Probar reemplazo, restauración concurrente, disco no disponible y fallo de persistencia. No considerar un nombre de ruta como prueba de identidad.

**P02 — confirmado parcialmente, sin ejecutar un vaciado.** Con 501 filas de papelera, la vista mostró 500. Tras modificar el catálogo temporal desde otra conexión después del arranque, la primera confirmación seguía diciendo «0 archivos». Se canceló el diálogo. El código pide 500 filas, usa el contador previo y luego envía `null` para que el backend vuelva a enumerar *todo* al ejecutar (`web/app.js:1283–1302,3079–3088`; `api_organizacion.py:55–58`). No se puede revisar el conjunto completo en la lista. Paginar y mostrar «mostrados / total», confirmar una instantánea concreta y cancelar si cambia. Probar 0, 1, 500 y 501 elementos, incluida una modificación entre confirmaciones.

## Galería y diseño de interacción

**F01 — reproducido en Edge.** Con 601 filas activas, orden Temática, se registraron **600 tarjetas de 601**. Al pulsar «Cargar más», el estado pasó a 601 elementos, pero el DOM siguió con 600. La vista genera `#grid-tematicas` y el paginador busca `#grid` (`web/app.js:878–881,950–953,993–1021`). La selección global usa `S.items`, así que podría incluir elementos invisibles. Añadir a la sección temática correspondiente, actualizar contadores solo tras renderizar y preservar el orden de miniaturas existentes. Probar fronteras de página y cambios de sección, también con carga tardía.

**F02 — reproducido en la comparación visual y en Node.** En la base, al abrir una ilustración aparecen Etiquetas, Añadir etiqueta y Sugerencias de biblioteca. En revisión se ven Temática y Restauración, pero no esas acciones. `abrirVisor` aún espera `sugerencias_biblioteca` y construye `sugerenciasHtml` y `etiquetasHtml`; ninguno se incorpora a `visor.innerHTML` (`web/app.js:1810–1828,1866–1877,1901–1943`). También quedan manejadores de etiquetas sin botones en `#selMenu`. Decidir si las temáticas reemplazan el flujo. Si no, devolver las acciones en un panel secundario accesible sin retrasar la foto. Si se retiran, eliminar peticiones y manejadores muertos y explicar cómo editar etiquetas existentes.

**U01 — teclado.** En ambas versiones, abrir una foto dejó el foco en la miniatura; tras Tab seguía fuera de `#visor`, pese a `aria-modal="true"`. En la revisión, el diálogo de vaciado dio el foco a `dlgOk` (`web/app.js:138–148`). Dar foco inicial a Cerrar o Cancelar según contexto, mantenerlo en el diálogo y devolverlo al origen al cerrar. Mostrar por separado acciones reversibles y permanentes. Verificar los flujos en WebView2 y con lector de pantalla antes de cerrar el hallazgo.

| Referencia | En revisión |
| --- | --- |
| ![Galería de referencia](assets/galeria.png) | ![Galería con acciones rápidas y temáticas](assets/revision.png) |

Las capturas usan los recursos de cada versión, Edge sin interfaz y la API Python real conectada mediante un adaptador de prueba. Se usaron 14 ilustraciones públicas del propio repositorio y catálogos temporales. No son capturas de la ventana nativa. La barra de acciones de la revisión facilita añadir carpetas; conviene probarla a escala de Windows del 125 % y 150 % antes de añadir más botones.

## Rendimiento medido

**R01 — `Api.listar`, milisegundos por página de 40 elementos.** Windows, Python 3.12.3, NumPy 2.5.5, `OPENBLAS_NUM_THREADS=1`, sin extensión Rust. Un grupo sin categoría, un vector DINO de 384 componentes por fila, `default_rng(7)`, SQLite temporal en disco. Mediana de cinco consultas tras descartar una de calentamiento por combinación. Se verificaron el tamaño de página y el total. No incluye inferencia, transferencia al visor ni renderizado.

| Filas | Recientes · primera | Recientes · segunda | Temática · primera | Temática · segunda |
| ---: | ---: | ---: | ---: | ---: |
| 600 | 2,55 | 2,65 | 19,94 | 20,93 |
| 1.200 | 2,46 | 2,46 | 50,27 | 49,68 |
| 2.400 | 2,42 | 2,40 | 148,03 | 159,31 |

`gui_web/api.py:761–805` obtiene todas las filas y ambos lotes de vectores, ordena y después recorta. `engines/rust_bridge.py:219–233` compara cada vecino con la matriz entera. Un único grupo grande penaliza más que muchos pequeños. La medida no debe extrapolarse a toda biblioteca.

1. Guardar el orden de IDs por catálogo, filtros y generación; consultar detalles solo de la página. Invalidar ante cambios de vectores, temáticas, papelera o catálogo. Probar empates, filas sin vectores y grupos que cruzan páginas.
2. Cargar CLIP solo donde falte el conjunto DINO necesario. Comparar la secuencia completa de IDs antes y después; la mejora no debe reordenar fotos ya visibles.
3. Para favoritos, 1.000 IDs generaron 1.000 `COMMIT` por llamada en tres ejecuciones (30,84 / 31,37 / 29,13 ms). `api_organizacion.py:14–20` llama a `Catalog.set_favorite` por ID y este confirma cada fila. Evaluar una transacción por lote con recuento efectivo y rollback. No trasladar ese patrón directamente al borrado físico.

**Medición auxiliar:** `find_phash_pairs` sin Rust tardó 34,3 / 138,0 / 549,8 / 2.231,7 ms para 750 / 1.500 / 3.000 / 6.000 huellas sintéticas (medianas de cinco pasadas, distancia 6, sin pares devueltos). Es el coste de la función aislada del puente, no del flujo completo de duplicados. El benchmark incluido compara Python consigo mismo cuando Rust no está activo. No se midió aceleración nativa.

## Código, privacidad y mantenimiento

- **F03.** `engines/classify.py:61–81,168–179` puede llamar a `snapshot_download` desde `Classifier.load` si faltan pesos. Es evidencia de código, no de envío de fotografías. Separar preparación y carga local, mostrar el estado por modelo, probar con red bloqueada y retirar la ruta absoluta heredada de `config.py:20–24` a favor de configuración local.
- **C01.** En `gui/app.py:142–157` el callback diferido referencia `exc` después del `except`. Al simular un error al abrir el catálogo y ejecutar el callback posteriormente se obtuvo `NameError`. Capturar el mensaje antes de programarlo y probar el cierre del catálogo tanto en éxito como en error. Afecta a la alternativa customtkinter, no demuestra fallo de la GUI principal.
- **C02.** Ruff 0.17.8, `ruff check src tests benchmarks --select F,E9`, informó 21 diagnósticos, no 21 errores de ejecución. Dos avisos sobre `local` en `core/organize.py` requieren revisar la vida del cierre y `del local` tras finalizar los hilos; no se reprodujo un fallo por esa causa. Evitar arreglos automáticos masivos. Separar paginación, visor y reproducción de `app.js` por responsabilidades, manteniendo pruebas del puente. Añadir verificación compilada de Rust y comparar resultados con Python antes de declarar paridad.

## Verificación y límites

| Comprobación | Base `eb422cc` | Rama de revisión |
| --- | --- | --- |
| pytest, Windows | 285 pasaron, 5 omitidas | 309 pasaron, 2 omitidas |
| Node 26.12.1 | 118 de 118 | 107 de 118, 11 fallos |
| Configuración + SQLite, entorno mínimo | 25 de 25 | 25 de 25 |
| API con datos temporales | Galería y visor en Edge | Galería, visor, paginación, papelera y `smoke_gui_web.py` |

La base se extrajo con `git archive` sin pesos SigLIP 2 locales, de ahí sus cinco omisiones. En revisión faltó la extensión Rust y una prueba requería distinguir mayúsculas en el sistema de archivos. Las suites no contienen exactamente los mismos casos. Los resultados son locales; no equivalen a una ejecución de GitHub Actions.

**Desglose de los 11 fallos Node:** cuatro del visor (etiquetas y sugerencias), dos del menú de selección, dos de contratos de filtros y análisis, dos de arranque y uno de HLS. Los dos de arranque alcanzan `document.body.classList` sin `body` en el entorno simulado; en Edge sí arrancó. El doble de HLS no define `ErrorTypes`, que sí existe en hls.js 1.5.13. Probar reintentos y respaldo MP4 con el contrato real. Los desajustes de texto o navegación requieren validar la intención antes de actualizar pruebas. No se verificó reproducción audiovisual nativa ni se evaluó la precisión de los modelos.

[Comandos para repetir las pruebas](../CONTRIBUTING.md) · [Guía y precauciones](../README_es.md)
