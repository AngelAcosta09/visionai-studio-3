# Interfaz para Agentes — Saturn (VisionAI Studio 3)

Saturn expone **tres vías locales y deterministas** para que cualquier agente de IA o script de automatización utilice la aplicación sin problemas, 100 % en local y respetando las reglas de seguridad (solo carpetas vinculadas, papelera reversible por defecto, firma SHA-256 obligatoria para borrado físico).

El entorno `.venv` incluye `visionai_src.pth` (y el repositorio cuenta con `pyproject.toml`), por lo que **no hace falta configurar `PYTHONPATH`**. Tanto la CLI como el servidor MCP fuerzan **UTF-8** en `stdin`/`stdout`/`stderr` (evitando fallos `cp1252` en Windows con nombres cirílicos o CJK) y devuelven errores estructurados en JSON con `traceback`.

---

## 1. Servidor MCP local (`stdio`, arranque instantáneo, sin dependencias externas)

Compatible con Antigravity, Claude Code, Cursor, Codex, Hermes y cualquier cliente MCP (JSON-RPC 2.0). `initialize`, `ping` y `tools/list` responden en milisegundos con carga perezosa de `Api` hasta el primer `tools/call`:

```json
{
  "mcpServers": {
    "visionai-studio-3": {
      "command": "C:\\Users\\aenri\\visionai_v3\\.venv\\Scripts\\python.exe",
      "args": ["-m", "visionai.agent", "mcp"]
    }
  }
}
```

### Herramientas MCP disponibles (`tools/list`)
- **Estado, búsqueda e IA semántica**: `visionai_status`, `visionai_list_media`, `visionai_semantic_search` (lenguaje natural con SigLIP 2 100 % local), `visionai_tematica_set` (asignar/quitar temática en lote), `visionai_file_detail`
- **Carpetas vinculadas (Rust)**: `visionai_folders_list` (con `resumen.directos` y `resumen.recursivo`), `visionai_folders_sync` (sincronizar cambios externos del disco), `visionai_folder_create`, `visionai_folder_rename`, `visionai_folder_move`, `visionai_folder_group`, `visionai_files_move`, `visionai_extract_to_parent`
- **Duplicados**: `visionai_duplicates_within_folder` (dentro de la misma carpeta), `visionai_duplicates_folder_vs_others` (de una carpeta en el resto), `visionai_duplicates_get` (paginado con `offset`, `limit`, `tipo`)
- **Personas y álbumes**: `visionai_persons_list`, `visionai_persons_assign` (fotos, vídeos, carpetas y selección opcional de `link_ids`/tiempos sin sustituir otras personas), `visionai_persons_remove` (quitar personas en 1 transacción atómica por archivo o carpeta, o marcar `no_son_personas=true`), `visionai_persons_set_only` (fijar persona(s) exactas en lote), `visionai_persons_merge`, `visionai_albums_list`, `visionai_albums_manage`
- **Lotes, mantenimiento, papelera segura y deshacer**: `visionai_batch` (múltiples llamadas en 1 turno), `visionai_catalog_optimize` (poda personas huérfanas, índices redundantes y compacta WAL), `visionai_trash_move`, `visionai_trash_restore`, `visionai_trash_snapshot`, `visionai_trash_purge_disk` (requiere `firma`), `visionai_undo` (deshace rostros, papelera, favoritos, etiquetas y temáticas)

---

## 2. CLI JSON (`python -m visionai.agent`)

Ideal para agentes que ejecutan comandos en terminal:

```powershell
# Descubrir todas las herramientas y sus esquemas JSON
.\.venv\Scripts\python.exe -m visionai.agent capabilities

# Consultar estado general
.\.venv\Scripts\python.exe -m visionai.agent call visionai_status

# Listar carpetas vinculadas en Rust (incluye directos y recursivo)
.\.venv\Scripts\python.exe -m visionai.agent call visionai_folders_list --args '{"ruta": ""}'

# Quitar todas las personas de una carpeta entera en una sola transacción atómica
.\.venv\Scripts\python.exe -m visionai.agent call visionai_persons_remove --args '{"rutas_carpetas": ["F:\\Ejemplo"], "todas": true}'

# Consultar duplicados paginados (50 por página, solo exactos)
.\.venv\Scripts\python.exe -m visionai.agent call visionai_duplicates_get --args '{"offset": 0, "limit": 50, "tipo": "exacto"}'

# Ejecutar varias operaciones en un solo lote
.\.venv\Scripts\python.exe -m visionai.agent call visionai_batch --args '{"calls": [{"name": "visionai_status"}, {"name": "visionai_persons_list"}]}'
```

---

## 3. Puente en vivo en la GUI (`window.VisionAIAgent`)

Cuando la ventana WebView está abierta, cualquier agente de interfaz puede inspeccionar y controlar la app de forma estructurada:

```js
window.VisionAIAgent.capabilities();
window.VisionAIAgent.getState();
await window.VisionAIAgent.navigate("carpetas");
await window.VisionAIAgent.openFolder("F:\\Ejemplo");
window.VisionAIAgent.selectFolders(["F:\\Ejemplo\\Sub1"]);
await window.VisionAIAgent.runAction("fm-sacar-dirs");
```
