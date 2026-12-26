"""Registro unificado de herramientas para agentes (CLI y servidor MCP local).

Reglas de seguridad:
- 100 % local (sin red externa).
- Todas las operaciones de carpetas/archivos respetan estrictamente las carpetas vinculadas.
- Borrar desde Carpetas/Galería siempre envía a la Papelera interna reversible.
- El borrado físico en disco (`visionai_trash_purge_disk`) exige explícitamente
  la firma SHA-256 viva obtenida mediante `visionai_trash_snapshot`.
"""
from __future__ import annotations

import traceback
from typing import Any

TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "visionai_status",
        "description": "Devuelve el estado global de la biblioteca: totales, espacio en disco, carpetas vinculadas, personas, álbumes y papelera.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "visionai_list_media",
        "description": "Busca o lista fotos y vídeos del catálogo con filtros opcionales (texto, carpeta, persona, álbum, temática, favorito, tipo, orden).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "q": {"type": "string", "description": "Texto de búsqueda"},
                "carpeta": {"type": "string", "description": "Ruta de carpeta vinculada"},
                "carpeta_recursiva": {"type": "boolean", "default": True},
                "persona_id": {"type": "integer"},
                "album_id": {"type": "integer"},
                "categoria": {"type": "string"},
                "favorito": {"type": "boolean"},
                "video": {"type": "boolean"},
                "imagen": {"type": "boolean"},
                "orden": {"type": "string", "enum": ["recientes", "antiguas", "nombre", "anadidos", "peso", "peso_asc", "tematica"]},
                "limite": {"type": "integer", "default": 50},
                "offset": {"type": "integer", "default": 0},
            },
        },
    },
    {
        "name": "visionai_semantic_search",
        "description": "Busca fotos y vídeos por descripción en lenguaje natural usando SigLIP 2 100 % local sobre los embeddings CLIP del catálogo.",
        "inputSchema": {
            "type": "object",
            "required": ["consulta"],
            "properties": {
                "consulta": {"type": "string", "description": "Descripción visual (ej. 'playa al atardecer', 'perro en el parque')"},
                "video": {"type": "boolean"},
                "imagen": {"type": "boolean"},
                "favorito": {"type": "boolean"},
                "persona_id": {"type": "integer"},
                "album_id": {"type": "integer"},
                "categoria": {"type": "string"},
                "limite": {"type": "integer", "default": 60, "minimum": 1, "maximum": 400},
            },
        },
    },
    {
        "name": "visionai_tematica_set",
        "description": "Asigna una temática (`tematica`) o la quita (`quitar=true`) a uno o varios archivos/carpetas en una sola operación deshacible.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_ids": {"type": "array", "items": {"type": "integer"}},
                "rutas_archivos": {"type": "array", "items": {"type": "string"}},
                "rutas_carpetas": {"type": "array", "items": {"type": "string"}},
                "tematica": {"type": "string"},
                "quitar": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "visionai_file_detail",
        "description": "Devuelve metadatos detallados, rostros (con link_id y time_ms), álbumes y temática de un archivo por `file_id` o `ruta`.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_id": {"type": "integer"},
                "ruta": {"type": "string"},
            },
        },
    },
    {
        "name": "visionai_folders_list",
        "description": "Lista carpetas vinculadas (ruta vacía) o el contenido multimedia (solo fotos, vídeos y subcarpetas vinculadas) usando Rust. Incluye resumen separado de hijos directos (`resumen.directos`) y totales recursivos (`resumen.recursivo`).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ruta": {"type": "string", "default": ""},
                "orden": {"type": "string", "enum": ["nombre", "tamano", "fecha", "tipo"], "default": "nombre"},
                "desc": {"type": "boolean", "default": False},
                "tipo": {"type": "string", "enum": ["todo", "fotos", "videos"], "default": "todo"},
                "query": {"type": "string", "default": ""},
            },
        },
    },
    {
        "name": "visionai_folder_create",
        "description": "Crea una subcarpeta nueva en disco dentro de una carpeta vinculada.",
        "inputSchema": {
            "type": "object",
            "required": ["padre", "nombre"],
            "properties": {
                "padre": {"type": "string"},
                "nombre": {"type": "string"},
            },
        },
    },
    {
        "name": "visionai_folder_rename",
        "description": "Renombra una carpeta vinculada en disco vía Rust y sincroniza todas las rutas en SQLite.",
        "inputSchema": {
            "type": "object",
            "required": ["ruta", "nuevo_nombre"],
            "properties": {
                "ruta": {"type": "string"},
                "nuevo_nombre": {"type": "string"},
            },
        },
    },
    {
        "name": "visionai_folder_move",
        "description": "Mueve una o varias carpetas vinculadas dentro de otra carpeta vinculada en disco y sincroniza SQLite.",
        "inputSchema": {
            "type": "object",
            "required": ["rutas", "destino"],
            "properties": {
                "rutas": {"type": "array", "items": {"type": "string"}},
                "destino": {"type": "string"},
            },
        },
    },
    {
        "name": "visionai_folder_group",
        "description": "Crea una nueva carpeta grupo en disco y mueve dentro 2 o más carpetas vinculadas seleccionadas.",
        "inputSchema": {
            "type": "object",
            "required": ["rutas", "nombre_grupo"],
            "properties": {
                "rutas": {"type": "array", "items": {"type": "string"}, "minItems": 2},
                "nombre_grupo": {"type": "string"},
                "padre_destino": {"type": "string", "default": ""},
            },
        },
    },
    {
        "name": "visionai_files_move",
        "description": "Mueve fotos/vídeos (por `rutas` o `file_ids`) a otra carpeta vinculada en disco y sincroniza SQLite.",
        "inputSchema": {
            "type": "object",
            "required": ["destino"],
            "properties": {
                "rutas": {"type": "array", "items": {"type": "string"}},
                "file_ids": {"type": "array", "items": {"type": "integer"}},
                "destino": {"type": "string"},
            },
        },
    },
    {
        "name": "visionai_extract_to_parent",
        "description": "Saca fotos, vídeos y/o carpetas un nivel arriba (a la carpeta padre de su contenedor) en disco y sincroniza SQLite.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "rutas_archivos": {"type": "array", "items": {"type": "string"}},
                "rutas_carpetas": {"type": "array", "items": {"type": "string"}},
                "file_ids": {"type": "array", "items": {"type": "integer"}},
            },
        },
    },
    {
        "name": "visionai_duplicates_within_folder",
        "description": "Busca duplicados DENTRO de la misma carpeta (sin mezclar con el resto de la biblioteca).",
        "inputSchema": {
            "type": "object",
            "required": ["carpeta"],
            "properties": {
                "carpeta": {"type": "string"},
                "incluir_subcarpetas": {"type": "boolean", "default": True},
                "forzar_reanalisis": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "visionai_duplicates_folder_vs_others",
        "description": "Busca copias duplicadas de los archivos de `carpeta_origen` en el resto de carpetas vinculadas (protegiendo `carpeta_origen`).",
        "inputSchema": {
            "type": "object",
            "required": ["carpeta_origen"],
            "properties": {
                "carpeta_origen": {"type": "string"},
                "recursiva": {"type": "boolean", "default": True},
                "incluir_visuales": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "visionai_duplicates_get",
        "description": "Devuelve los grupos de duplicados cargados con paginación y filtro por tipo (`offset`, `limit`, `tipo`), evitando payloads gigantes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "offset": {"type": "integer", "default": 0, "minimum": 0},
                "limit": {"type": "integer", "default": 50, "minimum": 0, "description": "Grupos por página (0 = todos)."},
                "tipo": {"type": "string", "enum": ["todos", "exacto", "similar"], "default": "todos"},
            },
        },
    },
    {
        "name": "visionai_persons_list",
        "description": "Lista todas las personas detectadas o creadas con sus conteos de fotos y vídeos.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "visionai_persons_assign",
        "description": "Marca fotos, vídeos o carpetas enteras con una persona existente (`person_id`) o nueva (`nombre_nueva`) sin sustituir otras personas nombradas. Opcionalmente acepta `link_ids` para asignar tiempos concretos en un vídeo (o `[]` para asociar sin tiempos).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_ids": {"type": "array", "items": {"type": "integer"}},
                "rutas_archivos": {"type": "array", "items": {"type": "string"}},
                "rutas_carpetas": {"type": "array", "items": {"type": "string"}},
                "person_id": {"type": "integer"},
                "nombre_nueva": {"type": "string"},
                "link_ids": {"type": "array", "items": {"type": "integer"}, "description": "IDs concretos de face_links (tiempos de vídeo); [] para asociar sin reclamar tiempos."},
                "fusionar_previas": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "visionai_persons_remove",
        "description": "Quita personas de uno o varios archivos/carpetas en una sola transacción atómica deshacible (poda automáticamente las personas que queden vacías). También permite marcar `no_son_personas=true` para descartar esas personas globalmente.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_ids": {"type": "array", "items": {"type": "integer"}},
                "rutas_archivos": {"type": "array", "items": {"type": "string"}},
                "rutas_carpetas": {"type": "array", "items": {"type": "string"}},
                "person_ids": {"type": "array", "items": {"type": "integer"}, "description": "Personas a quitar (opcional si `todas=true`)."},
                "todas": {"type": "boolean", "default": False, "description": "Quita todas las personas asignadas en los archivos/carpetas indicados."},
                "no_son_personas": {"type": "boolean", "default": False, "description": "Si true con `person_ids`, marca esas personas como «no son personas» en toda la biblioteca."},
            },
        },
    },
    {
        "name": "visionai_persons_set_only",
        "description": "Fija exactamente qué persona(s) aparecen en uno o varios archivos/carpetas en una sola transacción atómica, rechazando cualquier otra detección sobrante (deshacible).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_ids": {"type": "array", "items": {"type": "integer"}},
                "rutas_archivos": {"type": "array", "items": {"type": "string"}},
                "rutas_carpetas": {"type": "array", "items": {"type": "string"}},
                "person_ids": {"type": "array", "items": {"type": "integer"}},
                "nombres_nuevos": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
    {
        "name": "visionai_persons_merge",
        "description": "Fusiona una persona origen dentro de una persona destino (deshacible).",
        "inputSchema": {
            "type": "object",
            "required": ["origen_id", "destino_id"],
            "properties": {
                "origen_id": {"type": "integer"},
                "destino_id": {"type": "integer"},
            },
        },
    },
    {
        "name": "visionai_albums_list",
        "description": "Lista todos los álbumes virtuales.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "visionai_albums_manage",
        "description": "Crea un álbum (`accion='crear'`), añade archivos (`accion='anadir'`), renombra (`accion='renombrar'`) o cambia su foto de portada (`accion='portada'`).",
        "inputSchema": {
            "type": "object",
            "required": ["accion"],
            "properties": {
                "accion": {"type": "string", "enum": ["crear", "anadir", "renombrar", "portada"]},
                "nombre": {"type": "string"},
                "album_id": {"type": "integer"},
                "file_id": {"type": "integer"},
                "file_ids": {"type": "array", "items": {"type": "integer"}},
            },
        },
    },
    {
        "name": "visionai_trash_move",
        "description": "Envía archivos o carpetas a la Papelera interna reversible de VisionAI (NO borra nada del disco).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_ids": {"type": "array", "items": {"type": "integer"}},
                "rutas_archivos": {"type": "array", "items": {"type": "string"}},
                "rutas_carpetas": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
    {
        "name": "visionai_trash_restore",
        "description": "Restaura archivos desde la Papelera interna al catálogo.",
        "inputSchema": {
            "type": "object",
            "required": ["file_ids"],
            "properties": {
                "file_ids": {"type": "array", "items": {"type": "integer"}},
            },
        },
    },
    {
        "name": "visionai_trash_snapshot",
        "description": "Devuelve el conteo actual, IDs y firma SHA-256 viva de la Papelera (necesaria antes de cualquier borrado físico).",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "visionai_trash_purge_disk",
        "description": "Borra PERMANENTEMENTE del disco archivos que ya estén en la Papelera; requiere `firma` obtenida de `visionai_trash_snapshot`.",
        "inputSchema": {
            "type": "object",
            "required": ["ids", "firma"],
            "properties": {
                "ids": {"type": "array", "items": {"type": "integer"}},
                "firma": {"type": "string"},
            },
        },
    },
    {
        "name": "visionai_batch",
        "description": "Ejecuta varias herramientas VisionAI en lote dentro de una sola llamada MCP/CLI (evita múltiples round-trips).",
        "inputSchema": {
            "type": "object",
            "required": ["calls"],
            "properties": {
                "calls": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["name"],
                        "properties": {
                            "name": {"type": "string"},
                            "arguments": {"type": "object", "default": {}},
                        },
                    },
                },
                "stop_on_error": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "visionai_folders_sync",
        "description": "Sincroniza cambios externos en disco (archivos o subcarpetas creadas/borradas/renombradas fuera de la app) para una carpeta vinculada concreta o todas las raíces vinculadas.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ruta": {"type": "string", "default": "", "description": "Carpeta vinculada a sincronizar (vacío = todas las raíces vinculadas)."},
                "incluir_raices": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "visionai_catalog_optimize",
        "description": "Optimiza el catálogo SQLite: poda personas anónimas huérfanas, elimina índices redundantes, compacta el WAL y recorta informes sobredimensionados sin tocar archivos en disco.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "visionai_undo",
        "description": "Deshace la última acción reversible del catálogo (rostros/personas, papelera, favoritos, etiquetas o temáticas).",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


def _resolver_file_ids(api, p: dict[str, Any]) -> list[int]:
    ids = [int(i) for i in (p.get("file_ids") or []) if str(i).strip() != ""]
    if p.get("rutas_archivos") or p.get("rutas_carpetas"):
        res_ids = api.gestor_resolver_ids(
            rutas_archivos=list(p.get("rutas_archivos") or []),
            rutas_carpetas=list(p.get("rutas_carpetas") or []),
        )
        if res_ids.get("ok"):
            ids = list(dict.fromkeys(ids + [int(x) for x in res_ids.get("ids") or []]))
    return list(dict.fromkeys(ids))


def dispatch_tool(api, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    """Ejecuta una herramienta declarada en `TOOL_SPECS` sobre una instancia de `Api`."""
    p = dict(args or {})

    if name == "visionai_status":
        est = api.estado()
        raices = api.gestor_raices()
        return {"ok": True, "estado": est, "carpetas_vinculadas": raices.get("vinculadas", []), "discos": raices.get("discos", [])}

    if name == "visionai_list_media":
        return api.listar(p)

    if name == "visionai_semantic_search":
        consulta = str(p.get("consulta") or p.get("query") or "").strip()
        lim = int(p.get("limite") or 60)
        filtros = {k: v for k, v in p.items() if k not in ("consulta", "query", "limite")}
        return api.buscar_semantica(consulta, filtros=filtros, limite=lim)

    if name == "visionai_tematica_set":
        ids = _resolver_file_ids(api, p)
        if not ids:
            return {"ok": False, "mensaje": "Indica `file_ids`, `rutas_archivos` o `rutas_carpetas`."}
        if bool(p.get("quitar", False)):
            return api.tematica_quitar(ids)
        tema = str(p.get("tematica") or "").strip()
        if not tema:
            return {"ok": False, "mensaje": "Indica `tematica` o `quitar=true`."}
        return api.tematica_asignar(ids, tema)

    if name == "visionai_file_detail":
        if p.get("file_id") is not None:
            return api.detalle(int(p["file_id"]))
        if p.get("ruta"):
            return api.gestor_detalle(str(p["ruta"]))
        return {"ok": False, "mensaje": "Indica `file_id` o `ruta`."}

    if name == "visionai_folders_list":
        return api.gestor_listar(
            ruta=str(p.get("ruta") or ""),
            orden=str(p.get("orden") or "nombre"),
            desc=bool(p.get("desc", False)),
            tipo=str(p.get("tipo") or "todo"),
            query=str(p.get("query") or ""),
        )

    if name == "visionai_folder_create":
        return api.gestor_crear_carpeta(str(p.get("padre") or ""), str(p.get("nombre") or ""))

    if name == "visionai_folder_rename":
        return api.gestor_renombrar_carpeta(str(p.get("ruta") or ""), str(p.get("nuevo_nombre") or ""))

    if name == "visionai_folder_move":
        return api.gestor_mover_carpetas(list(p.get("rutas") or []), str(p.get("destino") or ""))

    if name == "visionai_folder_group":
        return api.gestor_agrupar_carpetas(
            list(p.get("rutas") or []),
            str(p.get("nombre_grupo") or ""),
            str(p.get("padre_destino") or ""),
        )

    if name == "visionai_files_move":
        dest = str(p.get("destino") or "")
        if p.get("file_ids"):
            return api.gestor_mover_por_ids(list(p["file_ids"]), dest)
        return api.gestor_mover_archivos(list(p.get("rutas") or []), dest)

    if name == "visionai_extract_to_parent":
        return api.gestor_sacar_de_carpeta(
            rutas_archivos=list(p.get("rutas_archivos") or []),
            rutas_carpetas=list(p.get("rutas_carpetas") or []),
            file_ids=list(p.get("file_ids") or []),
        )

    if name == "visionai_duplicates_within_folder":
        return api.duplicados_dentro_carpeta(
            str(p.get("carpeta") or ""),
            incluir_subcarpetas=bool(p.get("incluir_subcarpetas", True)),
            forzar_reanalisis=bool(p.get("forzar_reanalisis", False)),
        )

    if name == "visionai_duplicates_folder_vs_others":
        return api.gestor_duplicados_carpeta(
            str(p.get("carpeta_origen") or ""),
            carpetas_destino=None,
            recursiva=bool(p.get("recursiva", True)),
            incluir_visuales=bool(p.get("incluir_visuales", True)),
        )

    if name == "visionai_duplicates_get":
        raw = api.duplicados()
        todos_grupos = list(raw.get("grupos") or [])
        tipo = str(p.get("tipo") or "todos").strip().lower()
        if tipo in ("exacto", "similar"):
            filtrados = [g for g in todos_grupos if g.get("tipo") == tipo]
        else:
            filtrados = todos_grupos
        offset = max(0, int(p.get("offset", 0) or 0))
        limit_raw = p.get("limit", 50)
        limit = 50 if limit_raw is None else max(0, int(limit_raw))
        pagina = filtrados[offset:] if limit == 0 else filtrados[offset:offset + limit]
        has_more = (limit > 0) and (offset + len(pagina) < len(filtrados))
        bytes_rec = sum(
            int(m.get("bytes") or 0)
            for g in filtrados
            for m in (g.get("miembros") or [])
            if not m.get("mejor")
        )
        out = {
            "ok": True,
            "fuente": raw.get("fuente"),
            "carpeta_origen": raw.get("carpeta_origen"),
            "incluir_subcarpetas": raw.get("incluir_subcarpetas", True),
            "tipo": tipo,
            "total_grupos": len(todos_grupos),
            "total_filtrados": len(filtrados),
            "offset": offset,
            "limit": limit,
            "has_more": has_more,
            "next_offset": (offset + len(pagina)) if has_more else None,
            "bytes_recuperables": bytes_rec,
            "grupos": pagina,
        }
        if raw.get("mensaje"):
            out["mensaje"] = raw["mensaje"]
        return out

    if name == "visionai_persons_list":
        return {"ok": True, "personas": api.personas_lista()}

    if name == "visionai_persons_assign":
        ids = _resolver_file_ids(api, p)
        if not ids:
            return {"ok": False, "mensaje": "No se encontraron archivos para asociar."}
        link_ids = p.get("link_ids") if "link_ids" in p else None
        fusionar_previas = bool(p.get("fusionar_previas", False))
        if p.get("nombre_nueva"):
            return api.caras_crear_y_asociar(ids, str(p["nombre_nueva"]), fusionar_previas, link_ids)
        if p.get("person_id") is not None:
            return api.caras_asociar(ids, int(p["person_id"]), fusionar_previas, link_ids)
        return {"ok": False, "mensaje": "Indica `person_id` o `nombre_nueva`."}

    if name == "visionai_persons_remove":
        person_ids = [int(x) for x in (p.get("person_ids") or []) if str(x).strip() != ""]
        if bool(p.get("no_son_personas", False)):
            if not person_ids:
                return {"ok": False, "mensaje": "Indica `person_ids` cuando `no_son_personas=true`."}
            return api.personas_rechazar(person_ids)
        ids = _resolver_file_ids(api, p)
        if not ids:
            return {"ok": False, "mensaje": "Indica `file_ids`, `rutas_archivos` o `rutas_carpetas`."}
        todas = bool(p.get("todas", False))
        if not person_ids and not todas:
            return {"ok": False, "mensaje": "Indica `person_ids` o activa `todas=true`."}
        return api.caras_rechazar_personas_lote(ids, person_ids=person_ids or None, todas=todas)

    if name == "visionai_persons_set_only":
        ids = _resolver_file_ids(api, p)
        if not ids:
            return {"ok": False, "mensaje": "No se encontraron archivos para actualizar."}
        return api.caras_fijar_personas(
            ids,
            person_ids=list(p.get("person_ids") or []),
            nombres_nuevos=list(p.get("nombres_nuevos") or []),
        )

    if name == "visionai_persons_merge":
        return api.persona_fusionar(int(p["origen_id"]), int(p["destino_id"]))

    if name == "visionai_albums_list":
        return {"ok": True, "albumes": api.albums_lista()}

    if name == "visionai_albums_manage":
        acc = str(p.get("accion") or "")
        if acc == "crear":
            return api.album_crear(str(p.get("nombre") or ""))
        if acc == "anadir":
            return api.album_anadir(int(p["album_id"]), list(p.get("file_ids") or []))
        if acc == "renombrar":
            return api.album_renombrar(int(p["album_id"]), str(p.get("nombre") or ""))
        if acc == "portada":
            return api.album_portada(int(p["album_id"]), int(p["file_id"]))
        return {"ok": False, "mensaje": f"Acción de álbum desconocida: {acc}"}

    if name == "visionai_trash_move":
        if p.get("rutas_carpetas"):
            return api.gestor_papelera_carpetas(list(p["rutas_carpetas"]))
        if p.get("rutas_archivos"):
            return api.gestor_papelera_archivos(list(p["rutas_archivos"]))
        if p.get("file_ids"):
            return api.papelera(list(p["file_ids"]))
        return {"ok": False, "mensaje": "Indica `file_ids`, `rutas_archivos` o `rutas_carpetas`."}

    if name == "visionai_trash_restore":
        return api.restaurar(list(p.get("file_ids") or []))

    if name == "visionai_trash_snapshot":
        return api.papelera_instantanea()

    if name == "visionai_trash_purge_disk":
        if not p.get("firma"):
            return {"ok": False, "mensaje": "Falta `firma` de confirmación (obtenla primero con `visionai_trash_snapshot`)."}
        return api.papelera_borrar(list(p.get("ids") or []), str(p["firma"]))

    if name == "visionai_batch":
        calls = list(p.get("calls") or [])
        stop_on_error = bool(p.get("stop_on_error", False))
        resultados = []
        ok_count = 0
        err_count = 0
        for idx, item in enumerate(calls):
            sub_name = str((item or {}).get("name") or "")
            sub_args = (item or {}).get("arguments") or {}
            if sub_name == "visionai_batch":
                sub_res: dict[str, Any] = {"ok": False, "mensaje": "No se permite anidar `visionai_batch`."}
                sub_ok = False
            else:
                try:
                    sub_res = dispatch_tool(api, sub_name, sub_args)
                    sub_ok = not (isinstance(sub_res, dict) and sub_res.get("ok") is False)
                except Exception as exc:
                    sub_res = {
                        "ok": False,
                        "error": f"{type(exc).__name__}: {exc}",
                        "traceback": traceback.format_exc(),
                    }
                    sub_ok = False
            if sub_ok:
                ok_count += 1
            else:
                err_count += 1
            resultados.append({"index": idx, "name": sub_name, "ok": sub_ok, "result": sub_res})
            if not sub_ok and stop_on_error:
                break
        return {
            "ok": err_count == 0,
            "total": len(calls),
            "executed": len(resultados),
            "ok_count": ok_count,
            "error_count": err_count,
            "results": resultados,
        }

    if name == "visionai_folders_sync":
        return api.gestor_sincronizar_vista(
            ruta=str(p.get("ruta") or ""),
            incluir_raices=bool(p.get("incluir_raices", False)),
        )

    if name == "visionai_catalog_optimize":
        return api.catalogo_optimizar()

    if name == "visionai_undo":
        return api.deshacer()

    return {"ok": False, "mensaje": f"Herramienta desconocida: {name}"}
