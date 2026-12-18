"""CLI de VisionAI 3 (T18). Capa fina: parsea argumentos y delega en `core/`,
`gallery` y los engines. `--json` emite un objeto estable (CLI-2).

Comandos: indexar, informe, tag-add, tag-rm, tags, album-create, album-add,
album-rm, albums, person-create, personas, face-index, face-register,
face-assign, face-reject, favorite, trash, restore, undo.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import config
from .core import catalog as catalog_mod
from .core.organize import Pipeline
from .core.report import build, render_text
from .gallery import FaceGallery

DEFAULT_CATALOG = config.SALIDA_DIR / "catalog.db"


def _catalog_path(args) -> Path:
    return Path(args.catalog) if getattr(args, "catalog", None) else DEFAULT_CATALOG


def _out(args, json_obj, text) -> None:
    if getattr(args, "json", False):
        print(json.dumps(json_obj, ensure_ascii=False))
    else:
        print(text)


# --- indexar / informe -------------------------------------------------------
def cmd_indexar(args) -> None:
    cat_path = _catalog_path(args)
    cat_path.parent.mkdir(parents=True, exist_ok=True)
    labels = [s.strip() for s in args.labels.split(",") if s.strip()] if args.labels else []
    with catalog_mod.Catalog(cat_path) as cat:
        pipe = Pipeline(cat, labels=labels, margen_minimo=args.margen)
        manifest = pipe.run(args.carpeta, export=args.export,
                            output_dir=args.salida, manifest_path=args.manifest)
    rep = build(manifest)
    _out(args, manifest, render_text(rep))


def cmd_informe(args) -> None:
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    rep = build(manifest)
    _out(args, rep.to_dict(), render_text(rep))


# --- etiquetas (ETQ) ---------------------------------------------------------
def cmd_tag_add(args) -> None:
    with catalog_mod.Catalog(_catalog_path(args)) as cat:
        tag_id = cat.get_or_create_tag(args.tag, kind="manual")
        cat.tag_file(args.file_id, tag_id)
    _out(args, {"ok": True, "file_id": args.file_id, "tag": args.tag},
         f"Etiqueta '{args.tag}' añadida al archivo {args.file_id}.")


def cmd_tag_rm(args) -> None:
    with catalog_mod.Catalog(_catalog_path(args)) as cat:
        tag_id = next((t["id"] for t in cat.all_tags() if t["name"] == args.tag), None)
        if tag_id is None:
            _out(args, {"ok": False, "motivo": "etiqueta inexistente"}, f"No existe la etiqueta '{args.tag}'.")
            return
        cat.untag_file(args.file_id, tag_id)
    _out(args, {"ok": True, "file_id": args.file_id, "tag": args.tag},
         f"Etiqueta '{args.tag}' quitada del archivo {args.file_id}.")


def cmd_tags(args) -> None:
    with catalog_mod.Catalog(_catalog_path(args)) as cat:
        tags = [{"id": t["id"], "name": t["name"], "kind": t["kind"]} for t in cat.all_tags()]
    _out(args, tags, "\n".join(f"{t['id']}: {t['name']} ({t['kind']})" for t in tags) or "(sin etiquetas)")


# --- álbumes (ALB) -----------------------------------------------------------
def cmd_album_create(args) -> None:
    with catalog_mod.Catalog(_catalog_path(args)) as cat:
        album_id = cat.create_album(args.nombre)
    _out(args, {"ok": True, "album_id": album_id, "nombre": args.nombre},
         f"Álbum '{args.nombre}' creado (id {album_id}).")


def cmd_album_add(args) -> None:
    with catalog_mod.Catalog(_catalog_path(args)) as cat:
        cat.add_to_album(args.album_id, args.file_id)
    _out(args, {"ok": True, "album_id": args.album_id, "file_id": args.file_id},
         f"Archivo {args.file_id} añadido al álbum {args.album_id}.")


def cmd_album_rm(args) -> None:
    with catalog_mod.Catalog(_catalog_path(args)) as cat:
        cat.remove_from_album(args.album_id, args.file_id)
    _out(args, {"ok": True, "album_id": args.album_id, "file_id": args.file_id},
         f"Archivo {args.file_id} quitado del álbum {args.album_id}.")


def cmd_albums(args) -> None:
    with catalog_mod.Catalog(_catalog_path(args)) as cat:
        albums = [{"id": a["id"], "name": a["name"]} for a in cat.list_albums()]
    _out(args, albums, "\n".join(f"{a['id']}: {a['name']}" for a in albums) or "(sin álbumes)")


# --- personas (FAC) ----------------------------------------------------------
def cmd_person_create(args) -> None:
    with catalog_mod.Catalog(_catalog_path(args)) as cat:
        person_id = cat.create_person(args.nombre)
    _out(args, {"ok": True, "person_id": person_id, "nombre": args.nombre},
         f"Persona '{args.nombre}' creada (id {person_id}).")


def cmd_personas(args) -> None:
    with catalog_mod.Catalog(_catalog_path(args)) as cat:
        persons = [{"id": p["id"], "name": p["name"]} for p in cat.list_persons()]
    _out(args, persons, "\n".join(f"{p['id']}: {p['name']}" for p in persons) or "(sin personas)")


# --- rostros (FAC-1..6) ------------------------------------------------------
def _gallery(args) -> FaceGallery:
    return FaceGallery(catalog_mod.Catalog(_catalog_path(args)))


def cmd_face_index(args) -> None:
    cat_path = _catalog_path(args)
    cat_path.parent.mkdir(parents=True, exist_ok=True)
    cat = catalog_mod.Catalog(cat_path)
    try:
        paths = Pipeline(cat).scan(args.carpeta)
        res = FaceGallery(cat).index_files(paths)
    finally:
        cat.close()
    _out(args, res, f"Rostros indexados: {res}")


def cmd_face_register(args) -> None:
    cat = catalog_mod.Catalog(_catalog_path(args))
    try:
        person_id = FaceGallery(cat).register_face(args.imagen, args.persona)
    finally:
        cat.close()
    _out(args, {"ok": True, "person_id": person_id},
         f"Rostro de {args.imagen} registrado como '{args.persona}' (id {person_id}).")


def cmd_face_assign(args) -> None:
    cat = catalog_mod.Catalog(_catalog_path(args))
    try:
        res = FaceGallery(cat).assign_to_person(args.file_ids, args.persona)
    finally:
        cat.close()
    _out(args, res, f"Asignados a la persona {args.persona}: {len(res)} vínculos.")


def cmd_face_reject(args) -> None:
    cat = catalog_mod.Catalog(_catalog_path(args))
    try:
        res = FaceGallery(cat).reject_from_person(args.file_ids, args.persona)
    finally:
        cat.close()
    _out(args, res, f"Rechazados de la persona {args.persona}: {len(res)} vínculos.")


# --- favoritos / papelera / deshacer ----------------------------------------
def cmd_favorite(args) -> None:
    with catalog_mod.Catalog(_catalog_path(args)) as cat:
        cat.set_favorite(args.file_id, args.on)
    _out(args, {"ok": True, "file_id": args.file_id, "favorite": args.on},
         f"Archivo {args.file_id}: favorito {'sí' if args.on else 'no'}.")


def cmd_trash(args) -> None:
    with catalog_mod.Catalog(_catalog_path(args)) as cat:
        cat.trash_file(args.file_id)
    _out(args, {"ok": True, "file_id": args.file_id, "trash": True},
         f"Archivo {args.file_id} movido a la papelera (30 días).")


def cmd_restore(args) -> None:
    with catalog_mod.Catalog(_catalog_path(args)) as cat:
        cat.restore_file(args.file_id)
    _out(args, {"ok": True, "file_id": args.file_id, "trash": False},
         f"Archivo {args.file_id} restaurado desde la papelera.")


def cmd_undo(args) -> None:
    with catalog_mod.Catalog(_catalog_path(args)) as cat:
        undone = cat.undo_last(args.kind)
    _out(args, {"ok": undone is not None, "deshcho": undone},
         "Nada que deshacer." if undone is None else f"Deshecho: {undone}")


# --- argparse ----------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="visionai", description="VisionAI 3 — organización local de fotos")
    sub = p.add_subparsers(dest="comando", required=True)

    p.add_argument("--catalog", default=None, help="Ruta del catálogo SQLite (antes del comando)")
    p.add_argument("--json", action="store_true", help="Salida en JSON")

    def add(name, func, help, *extras):
        sp = sub.add_parser(name, help=help)
        for a in extras:
            if isinstance(a, str):
                sp.add_argument(a)
            else:
                flag, kwargs = a
                sp.add_argument(flag, **kwargs)
        sp.set_defaults(func=func)
        return sp

    add("indexar", cmd_indexar, "Escanea y analiza una carpeta",
        "carpeta", ("--labels", {"default": ""}), ("--margen", {"type": float, "default": None}),
        ("--export", {"action": "store_true"}), ("--salida", {"default": str(config.SALIDA_DIR)}),
        ("--manifest", {"default": None}))
    add("informe", cmd_informe, "Informe a partir de un manifest", ("--manifest", {"required": True}))
    add("tag-add", cmd_tag_add, "Añadir etiqueta manual", ("file_id", {"type": int}), "tag")
    add("tag-rm", cmd_tag_rm, "Quitar etiqueta", ("file_id", {"type": int}), "tag")
    add("tags", cmd_tags, "Listar etiquetas")
    add("album-create", cmd_album_create, "Crear álbum", "nombre")
    add("album-add", cmd_album_add, "Añadir archivo a álbum", ("album_id", {"type": int}), ("file_id", {"type": int}))
    add("album-rm", cmd_album_rm, "Quitar archivo de álbum", ("album_id", {"type": int}), ("file_id", {"type": int}))
    add("albums", cmd_albums, "Listar álbumes")
    add("person-create", cmd_person_create, "Crear persona", "nombre")
    add("personas", cmd_personas, "Listar personas")
    add("face-index", cmd_face_index, "Indexar rostros de una carpeta", "carpeta")
    add("face-register", cmd_face_register, "Registrar un rostro como persona", "imagen", "persona")
    add("face-assign", cmd_face_assign, "Asignar archivos a una persona",
        ("file_ids", {"type": int, "nargs": "+"}), ("--persona", {"type": int, "required": True}))
    add("face-reject", cmd_face_reject, "Rechazar archivos de una persona",
        ("file_ids", {"type": int, "nargs": "+"}), ("--persona", {"type": int, "required": True}))
    add("favorite", cmd_favorite, "Marcar/desmarcar favorito", ("file_id", {"type": int}),
        ("--on", {"action": "store_true"}))
    add("trash", cmd_trash, "Mover a la papelera", ("file_id", {"type": int}))
    add("restore", cmd_restore, "Restaurar de la papelera", ("file_id", {"type": int}))
    add("undo", cmd_undo, "Deshacer la última corrección", ("--kind", {"default": None}))
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    args.func(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())