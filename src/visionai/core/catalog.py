"""Catálogo SQLite (T16c; adelantado a F2 porque FAC-5/6 necesitan `face_links`
y correcciones deshacibles).

Persistencia de: archivos, personas, vínculos faciales con estado
(auto/accepted/rechaced), correcciones (deshacer), etiquetas automáticas y
manuales (ETQ), álbumes (ALB), favoritos y papelera reversible (DEC-5). Además
caché de embeddings (NFR-1: no recalcular lo ya procesado).

Regla del plan: `core/` NO importa `gui/`. Solo stdlib + config + numpy.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import numpy as np

_SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    hash TEXT,
    width INTEGER,
    height INTEGER,
    mtime REAL,
    added_at REAL,
    is_video INTEGER NOT NULL DEFAULT 0,
    in_trash INTEGER NOT NULL DEFAULT 0,
    trash_at REAL,
    favorite INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS persons (
    id INTEGER PRIMARY KEY,
    name TEXT,
    created_at REAL
);
CREATE TABLE IF NOT EXISTS face_links (
    id INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES files(id),
    bbox TEXT NOT NULL,
    person_id INTEGER REFERENCES persons(id),
    state TEXT NOT NULL DEFAULT 'auto',
    created_at REAL,
    UNIQUE(file_id, bbox)
);
CREATE TABLE IF NOT EXISTS corrections (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    file_id INTEGER,
    person_id INTEGER,
    payload TEXT,
    created_at REAL
);
CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS file_tags (
    file_id INTEGER NOT NULL REFERENCES files(id),
    tag_id INTEGER NOT NULL REFERENCES tags(id),
    PRIMARY KEY (file_id, tag_id)
);
CREATE TABLE IF NOT EXISTS albums (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    cover_file_id INTEGER,
    created_at REAL
);
CREATE TABLE IF NOT EXISTS album_files (
    album_id INTEGER NOT NULL REFERENCES albums(id),
    file_id INTEGER NOT NULL REFERENCES files(id),
    PRIMARY KEY (album_id, file_id)
);
CREATE TABLE IF NOT EXISTS embeddings (
    file_id INTEGER NOT NULL REFERENCES files(id),
    kind TEXT NOT NULL,
    blob BLOB,
    PRIMARY KEY (file_id, kind)
);
CREATE TABLE IF NOT EXISTS analyses (
    file_id INTEGER PRIMARY KEY REFERENCES files(id),
    hash TEXT,
    category TEXT,
    top3 TEXT,
    auto_tags TEXT,
    decision TEXT,
    reasons TEXT,
    quality TEXT,
    n_faces INTEGER,
    face_labels TEXT,
    analyzed_at REAL
);
"""


class Catalog:
    """Acceso SQLite del catálogo. Un archivo por conexión; usar como contexto."""

    def __init__(self, ruta: str | Path) -> None:
        self.ruta = Path(ruta)
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(str(self.ruta))
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys = ON")
        self.con.executescript(_SCHEMA)
        self.con.commit()

    # --- ciclo de vida -------------------------------------------------------
    def close(self) -> None:
        self.con.close()

    def __enter__(self) -> "Catalog":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # --- archivos ------------------------------------------------------------
    def add_file(self, ruta: str | Path, *, is_video: bool = False, width: int | None = None,
                 height: int | None = None, mtime: float | None = None, hash: str | None = None) -> int:
        """Inserta o actualiza (por ruta) un archivo; devuelve su id."""
        ruta = str(Path(ruta))
        row = self.con.execute("SELECT id FROM files WHERE path = ?", (ruta,)).fetchone()
        if row:
            fid = row["id"]
            self.con.execute(
                "UPDATE files SET is_video=?, width=?, height=?, mtime=?, hash=COALESCE(?, hash) WHERE id=?",
                (int(is_video), width, height, mtime, hash, fid))
            self.con.commit()
            return fid
        cur = self.con.execute(
            "INSERT INTO files(path, hash, width, height, mtime, added_at, is_video) VALUES(?,?,?,?,?,?,?)",
            (ruta, hash, width, height, mtime, time.time(), int(is_video)))
        self.con.commit()
        return int(cur.lastrowid)

    def get_file(self, file_id: int):
        return self.con.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()

    def get_file_by_path(self, ruta: str | Path):
        return self.con.execute("SELECT * FROM files WHERE path = ?", (str(Path(ruta)),)).fetchone()

    def list_files(self, *, in_trash: bool = False, limit: int | None = None):
        sql = "SELECT * FROM files WHERE in_trash = ? ORDER BY id"
        args: list = [int(in_trash)]
        if limit:
            sql += " LIMIT ?"
            args.append(int(limit))
        return self.con.execute(sql, args).fetchall()

    def set_favorite(self, file_id: int, favorite: bool) -> None:
        self.con.execute("UPDATE files SET favorite = ? WHERE id = ?", (int(favorite), file_id))
        self.con.commit()

    # --- papelera reversible (DEC-5) ----------------------------------------
    def trash_file(self, file_id: int) -> None:
        self.con.execute("UPDATE files SET in_trash = 1, trash_at = ? WHERE id = ?", (time.time(), file_id))
        self.con.commit()

    def restore_file(self, file_id: int) -> None:
        self.con.execute("UPDATE files SET in_trash = 0, trash_at = NULL WHERE id = ?", (file_id,))
        self.con.commit()

    def list_trash(self):
        return self.con.execute("SELECT * FROM files WHERE in_trash = 1 ORDER BY trash_at").fetchall()

    def purge_trashed(self) -> list[int]:
        """Vaciado definitivo (borra filas y sus vínculos). La confirmación
        explícita la exige la capa GUI/CLI (DEC-5); aquí es la operación baja."""
        ids = [r["id"] for r in self.list_trash()]
        for fid in ids:
            for tabla in ("face_links", "file_tags", "album_files", "embeddings", "corrections", "analyses"):
                self.con.execute(f"DELETE FROM {tabla} WHERE file_id = ?", (fid,))
            self.con.execute("DELETE FROM files WHERE id = ?", (fid,))
        self.con.commit()
        return ids

    # --- personas (FAC-2/3) --------------------------------------------------
    def create_person(self, name: str | None = None) -> int:
        cur = self.con.execute("INSERT INTO persons(name, created_at) VALUES(?, ?)", (name, time.time()))
        self.con.commit()
        return int(cur.lastrowid)

    def get_person_by_name(self, name: str):
        return self.con.execute("SELECT * FROM persons WHERE name = ?", (name,)).fetchone()

    def list_persons(self):
        return self.con.execute("SELECT * FROM persons ORDER BY id").fetchall()

    def rename_person(self, person_id: int, name: str) -> None:
        self.con.execute("UPDATE persons SET name = ? WHERE id = ?", (name, person_id))
        self.con.commit()

    def delete_person(self, person_id: int) -> None:
        self.con.execute("UPDATE face_links SET person_id = NULL WHERE person_id = ?", (person_id,))
        self.con.execute("DELETE FROM persons WHERE id = ?", (person_id,))
        self.con.commit()

    # --- vínculos faciales (FAC-1..6) ---------------------------------------
    def add_face_link(self, file_id: int, bbox, person_id: int | None = None, state: str = "auto") -> int:
        bbox_json = json.dumps([int(v) for v in bbox])
        cur = self.con.execute(
            "INSERT OR IGNORE INTO face_links(file_id, bbox, person_id, state, created_at) VALUES(?,?,?,?,?)",
            (file_id, bbox_json, person_id, state, time.time()))
        self.con.commit()
        if cur.rowcount:
            return int(cur.lastrowid)
        row = self.con.execute("SELECT id FROM face_links WHERE file_id = ? AND bbox = ?", (file_id, bbox_json)).fetchone()
        return int(row["id"]) if row else -1

    def links_for_file(self, file_id: int):
        return self.con.execute("SELECT * FROM face_links WHERE file_id = ?", (file_id,)).fetchall()

    def set_link_person(self, link_id: int, person_id: int | None, state: str) -> None:
        self.con.execute("UPDATE face_links SET person_id = ?, state = ? WHERE id = ?", (person_id, state, link_id))
        self.con.commit()

    def links_for_person(self, person_id: int):
        return self.con.execute("SELECT * FROM face_links WHERE person_id = ?", (person_id,)).fetchall()

    # --- correcciones deshacibles (FAC-5/6, ETQ) ----------------------------
    def record_correction(self, kind: str, *, file_id: int | None = None,
                          person_id: int | None = None, payload: dict | None = None) -> int:
        cur = self.con.execute(
            "INSERT INTO corrections(kind, file_id, person_id, payload, created_at) VALUES(?,?,?,?,?)",
            (kind, file_id, person_id, json.dumps(payload) if payload is not None else None, time.time()))
        self.con.commit()
        return int(cur.lastrowid)

    def undo_last(self, kind: str | None = None):
        sql = "SELECT * FROM corrections" + (" WHERE kind = ?" if kind else "") + " ORDER BY id DESC LIMIT 1"
        row = self.con.execute(sql, (kind,) if kind else ()).fetchone()
        if row is None:
            return None
        out = {
            "kind": row["kind"],
            "file_id": row["file_id"],
            "person_id": row["person_id"],
            "payload": json.loads(row["payload"]) if row["payload"] else None,
        }
        self.con.execute("DELETE FROM corrections WHERE id = ?", (row["id"],))
        self.con.commit()
        return out

    # --- etiquetas (ETQ) -----------------------------------------------------
    def get_or_create_tag(self, name: str, kind: str = "manual") -> int:
        row = self.con.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()
        if row:
            return int(row["id"])
        cur = self.con.execute("INSERT INTO tags(name, kind) VALUES(?, ?)", (name, kind))
        self.con.commit()
        return int(cur.lastrowid)

    def tag_file(self, file_id: int, tag_id: int) -> None:
        self.con.execute("INSERT OR IGNORE INTO file_tags(file_id, tag_id) VALUES(?, ?)", (file_id, tag_id))
        self.con.commit()

    def untag_file(self, file_id: int, tag_id: int) -> None:
        self.con.execute("DELETE FROM file_tags WHERE file_id = ? AND tag_id = ?", (file_id, tag_id))
        self.con.commit()

    def tags_for_file(self, file_id: int):
        return self.con.execute(
            "SELECT t.* FROM tags t JOIN file_tags ft ON ft.tag_id = t.id WHERE ft.file_id = ?", (file_id,)).fetchall()

    def all_tags(self):
        return self.con.execute("SELECT * FROM tags ORDER BY name").fetchall()

    def clear_auto_tags(self) -> None:
        """En rescan solo se recalculan las automáticas; las manuales se conservan (ETQ-2)."""
        self.con.execute("DELETE FROM file_tags WHERE tag_id IN (SELECT id FROM tags WHERE kind = 'auto')")
        self.con.execute("DELETE FROM tags WHERE kind = 'auto'")
        self.con.commit()

    # --- álbumes (ALB) -------------------------------------------------------
    def create_album(self, name: str) -> int:
        cur = self.con.execute("INSERT INTO albums(name, created_at) VALUES(?, ?)", (name, time.time()))
        self.con.commit()
        return int(cur.lastrowid)

    def rename_album(self, album_id: int, name: str) -> None:
        self.con.execute("UPDATE albums SET name = ? WHERE id = ?", (name, album_id))
        self.con.commit()

    def delete_album(self, album_id: int) -> None:
        """Borrar un álbum NUNCA borra fotos (ALB-1): disuelve las pertenencias."""
        self.con.execute("DELETE FROM album_files WHERE album_id = ?", (album_id,))
        self.con.execute("DELETE FROM albums WHERE id = ?", (album_id,))
        self.con.commit()

    def add_to_album(self, album_id: int, file_id: int) -> None:
        self.con.execute("INSERT OR IGNORE INTO album_files(album_id, file_id) VALUES(?, ?)", (album_id, file_id))
        self.con.commit()

    def remove_from_album(self, album_id: int, file_id: int) -> None:
        self.con.execute("DELETE FROM album_files WHERE album_id = ? AND file_id = ?", (album_id, file_id))
        self.con.commit()

    def album_file_ids(self, album_id: int) -> list[int]:
        return [r["file_id"] for r in self.con.execute("SELECT file_id FROM album_files WHERE album_id = ?", (album_id,))]

    def list_albums(self):
        return self.con.execute("SELECT * FROM albums ORDER BY name").fetchall()

    def set_album_cover(self, album_id: int, file_id: int) -> None:
        self.con.execute("UPDATE albums SET cover_file_id = ? WHERE id = ?", (file_id, album_id))
        self.con.commit()

    # --- caché de embeddings (NFR-1) ----------------------------------------
    def store_embedding(self, file_id: int, kind: str, vec) -> None:
        blob = np.asarray(vec, dtype=np.float32).tobytes()
        self.con.execute("INSERT OR REPLACE INTO embeddings(file_id, kind, blob) VALUES(?,?,?)", (file_id, kind, blob))
        self.con.commit()

    def get_embedding(self, file_id: int, kind: str):
        row = self.con.execute("SELECT blob FROM embeddings WHERE file_id = ? AND kind = ?", (file_id, kind)).fetchone()
        if row is None or row["blob"] is None:
            return None
        return np.frombuffer(row["blob"], dtype=np.float32)

    # --- análisis por archivo (resume ORG-5/T16b) ----------------------------
    def store_analysis(self, file_id: int, *, hash: str, category, top3, auto_tags,
                       decision: str, reasons, quality: dict, n_faces: int, face_labels) -> None:
        self.con.execute(
            """INSERT OR REPLACE INTO analyses(file_id, hash, category, top3, auto_tags,
               decision, reasons, quality, n_faces, face_labels, analyzed_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (file_id, hash, category, json.dumps(top3), json.dumps(auto_tags), decision,
             json.dumps(reasons), json.dumps(quality), n_faces, json.dumps(face_labels), time.time()))
        self.con.commit()

    def get_analysis(self, file_id: int):
        return self.con.execute("SELECT * FROM analyses WHERE file_id = ?", (file_id,)).fetchone()