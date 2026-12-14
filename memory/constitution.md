# Constitución — VisionAI Studio 3

Principios no negociables. Cada uno está anclado a una lección evidenciada del
proyecto v2 (archivado intacto en `C:\Users\aenri\vision_ai_v2_archived`).
Toda spec o plan que contradiga la constitución se corrige, o se enmienda la
constitución primero con motivo escrito.

## 1. Git desde el primer commit
Evidencia: el v2 vivió del 11 al 13 dic 2026 sin control de versiones; su
historial eran copias manuales (`app_backup_*.py`, ~2.700 líneas muertas dentro
del paquete). Regla: ningún cambio sin commit; fase completada = tests verdes +
commit. Prohibido crear archivos `*_backup*`.

## 2. La GUI no contiene lógica
Evidencia: `app.py` del v2 llegó a 2.061 líneas mezclando UI, hilos, modelos y
sistema de archivos. Regla: el núcleo (librería) es independiente de la GUI; la
GUI es una capa fina que invoca la API del núcleo. Ningún archivo > 400 líneas.

## 3. Los datos del usuario son sagrados
Evidencia: `gallery/` (caras registradas) y las fotos originales son datos
irrecuperables. Regla: la app jamás mueve, renombra ni borra archivos del
usuario sin su acción explícita. La organización por defecto es **virtual**
(catálogo SQLite; los archivos permanecen en su sitio); la exportación física
(`salida/`) es opcional y solo copia. El borrado (duplicados, revisión) mueve a
la **papelera de la app** con retención de 30 días; el vaciado definitivo exige
confirmación explícita adicional. La galería registrada se migra y verifica con
hashes; nunca se destruye. (Enmienda E2, 2026-12-13: el usuario aprobó la
semántica de papelera D-2; sustituye al "solo copia a salida/" estricto,
conservando el espíritu: nada se pierde sin acción explícita y todo es
recuperable.)

## 4. Diseño aprobado antes de código
Evidencia: 3 iteraciones de rediseño de UI rechazadas el 13 dic consumieron el
día entero. Regla: antes de escribir código de GUI se presentan varias
propuestas de diseño (mockups) y el usuario elige explícitamente. Sin
aprobación, no hay GUI.

## 5. 100% local — runtime offline
Evidencia: promesa del producto ("tus archivos nunca salen de tu PC"). Regla:
en ejecución, cero red: ninguna llamada a nube ni API externa (incluidos
modelos de decisión tipo Jev). Toda la inferencia corre en la GPU local.
Única excepción: la descarga de pesos de modelos en el setup es un paso único,
iniciado por el usuario, con checksum registrado y verificado en arranques
posteriores. (Enmienda E1, 2026-12-13: el análisis de diseño verificó que los
pesos SigLIP2 no están en caché del host; sin esta excepción, la propia
constitución prohibiría el upgrade DD-1.)

## 6. Modelos con evidencia
Evidencia: el v2 usó CLIP ViT-B-32 (modelo de 2023) sin evaluar alternativas.
Regla: toda elección de modelo se registra como decisión de diseño (DD-n) con
fuente actual; toda mejora se mide contra la salida del v2 en el mismo set.

## 7. Entorno aislado y reproducible
Evidencia: el PYTHONPATH global del host contamina cualquier venv; el v2 no
tenía `requirements.txt`. Regla: venv dedicado Python 3.12, todo comando con
prefijo `PYTHONPATH=`, dependencias fijadas en `requirements.txt`.

## 8. Tests como puerta de fase
Evidencia: el v2 tenía un único test E2E que se rompía con cada rediseño.
Regla: cada fase cierra con sus tests verdes; los refactorings deben mantenerlos
verdes. Los criterios de aceptación (A-n) de la spec son medibles, no opinables.

## 9. Español
UI, documentación, comentarios y mensajes de commit en español (preferencia
explícita del usuario).
