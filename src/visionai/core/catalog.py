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
from contextlib import contextmanager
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
    time_ms INTEGER NOT NULL DEFAULT -1,
    person_id INTEGER REFERENCES persons(id),
    state TEXT NOT NULL DEFAULT 'auto',
    created_at REAL,
    UNIQUE(file_id, bbox, time_ms)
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
CREATE TABLE IF NOT EXISTS temas (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    created_at REAL
);
CREATE TABLE IF NOT EXISTS tema_files (
    tema_id INTEGER NOT NULL REFERENCES temas(id),
    file_id INTEGER NOT NULL REFERENCES files(id),
    PRIMARY KEY (tema_id, file_id)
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
CREATE TABLE IF NOT EXISTS library_analysis_suggestions (
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    label TEXT NOT NULL, score REAL NOT NULL, rank INTEGER NOT NULL,
    PRIMARY KEY(file_id, label)
);
CREATE TABLE IF NOT EXISTS dup_keeps (
    file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    hash TEXT,
    decided_at REAL NOT NULL
);
"""


class Catalog:
    """Acceso SQLite del catálogo. Un archivo por conexión; usar como contexto."""

    def __init__(self, ruta: str | Path) -> None:
        self.ruta = Path(ruta)
        self._indexando = False
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(str(self.ruta))
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys = ON")
        # busy_timeout ANTES que WAL: si otra conexión sostiene el lock, espera
        # en vez de reventar (indexado concurrente con varios workers).
        self.con.execute("PRAGMA busy_timeout = 15000")
        try:
            # WAL: lecturas y escrituras no se bloquean entre sí (persistente
            # en el fichero; las conexiones antiguas siguen funcionando).
            self.con.execute("PRAGMA journal_mode = WAL")
            # NORMAL es el pragma recomendado con WAL: commits rápidos sin
            # riesgo real (la durabilidad ante caída del SO la da el WAL).
            self.con.execute("PRAGMA synchronous = NORMAL")
            # Fase 1: 32 MB de caché de páginas y temporales en RAM.
            self.con.execute("PRAGMA cache_size = -32000")
            self.con.execute("PRAGMA temp_store = MEMORY")
        except sqlite3.DatabaseError:
            pass  # p. ej. fichero en red sin soporte WAL: seguimos en modo actual
        self.con.executescript(_SCHEMA)
        self._migrar()
        self.con.commit()

    def _migrar(self) -> None:
        """Migraciones idempotentes de esquema (v3 -> v3.2).

        Añade `files.size` (permite el resume rápido mtime+tamaño sin releer
        el fichero y el SUM de bytes sin estadísticas por archivo), `files.duration`
        (duración de vídeos en segundos, para mostrarla en la comparación de
        duplicados) e índices para los listados paginados de la galería.
        """
        cols = {r[1] for r in self.con.execute("PRAGMA table_info(files)")}
        if "size" not in cols:
            self.con.execute("ALTER TABLE files ADD COLUMN size INTEGER")
            self.con.commit()
        if "duration" not in cols:
            self.con.execute("ALTER TABLE files ADD COLUMN duration REAL")
            self.con.commit()
        cols_fl = {r[1] for r in self.con.execute("PRAGMA table_info(face_links)")}
        if "time_ms" not in cols_fl:
            # FAC-7: los rostros también viven en vídeos — la posición temporal
            # del fotograma (ms) pasa a formar parte de la unicidad (el mismo
            # rostro en distintos fotogramas ya no colisiona). Reconstrucción
            # transaccional que conserva los ids (los embeddings «face:<id>» y
            # las correcciones los referencian). time_ms = -1 marca las
            # detecciones de foto: comportamiento idéntico al anterior.
            self.con.execute("BEGIN IMMEDIATE")
            try:
                self.con.execute("""CREATE TABLE face_links_v32 (
                    id INTEGER PRIMARY KEY,
                    file_id INTEGER NOT NULL REFERENCES files(id),
                    bbox TEXT NOT NULL,
                    time_ms INTEGER NOT NULL DEFAULT -1,
                    person_id INTEGER REFERENCES persons(id),
                    state TEXT NOT NULL DEFAULT 'auto',
                    created_at REAL,
                    UNIQUE(file_id, bbox, time_ms))""")
                self.con.execute(
                    "INSERT INTO face_links_v32(id, file_id, bbox, time_ms, person_id, state, created_at) "
                    "SELECT id, file_id, bbox, -1, person_id, state, created_at FROM face_links")
                self.con.execute("DROP TABLE face_links")
                self.con.execute("ALTER TABLE face_links_v32 RENAME TO face_links")
                self.con.commit()
            except BaseException:
                self.con.rollback()
                raise
        for ddl in (
            "CREATE INDEX IF NOT EXISTS idx_files_trash_mtime ON files(in_trash, mtime)",
            "CREATE INDEX IF NOT EXISTS idx_files_trash_added ON files(in_trash, added_at)",
            "CREATE INDEX IF NOT EXISTS idx_files_trash_size ON files(in_trash, size)",
            # Fase 1: índices para las consultas frecuentes de caras/álbumes/temas.
            "CREATE INDEX IF NOT EXISTS idx_face_links_person ON face_links(person_id)",
            "CREATE INDEX IF NOT EXISTS idx_file_tags_tag ON file_tags(tag_id)",
            "CREATE INDEX IF NOT EXISTS idx_album_files_file ON album_files(file_id)",
            "CREATE INDEX IF NOT EXISTS idx_tema_files_file ON tema_files(file_id)",
            "CREATE INDEX IF NOT EXISTS idx_corrections_kind_file ON corrections(kind, file_id)",
            "CREATE INDEX IF NOT EXISTS idx_files_hash ON files(hash)",
        ):
            try:
                self.con.execute(ddl)
            except sqlite3.OperationalError:
                pass  # otra conexión concurrente ya creó el índice

    # --- ciclo de vida -------------------------------------------------------
    def close(self) -> None:
        self.con.close()

    def __enter__(self) -> "Catalog":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    @contextmanager
    def transaccion_indexado(self):
        """Una transacción breve para un lote ya analizado; rollback atómico.

        BEGIN IMMEDIATE (no diferido): reserva el lock de escritura AL abrir.
        Con `BEGIN` diferido, la primera lectura fija un snapshot y el primer
        INSERT intenta promoverlo a escritura; si otra conexión confirmó entre
        ambas, SQLite responde SQLITE_BUSY_SNAPSHOT — un error que busy_timeout
        NO reintenta (reintentar con el mismo snapshot volvería a fallar). En
        indexado concurrente eso perdía archivos en silencio: la fila nunca se
        persistía y la corrida terminaba «completada». Con IMMEDIATE la
        contienda se encola en busy_timeout y el snapshot ya no puede quedar
        obsoleto (nadie más escribe mientras lo sostenemos).
        """
        if self._indexando or self.con.in_transaction:
            raise RuntimeError("la conexión ya tiene una transacción activa")
        self._indexando = True
        try:
            self.con.execute("BEGIN IMMEDIATE")
            yield
            self.con.commit()
        except BaseException:
            self.con.rollback()
            raise
        finally:
            self._indexando = False

    def _commit_indexado(self):
        if not self._indexando:
            self.con.commit()

    # --- archivos ------------------------------------------------------------
    def add_file(self, ruta: str | Path, *, is_video: bool = False, width: int | None = None,
                 height: int | None = None, mtime: float | None = None, hash: str | None = None,
                 size: int | None = None, duration: float | None = None) -> int:
        """Inserta o actualiza (por ruta) un archivo; devuelve su id."""
        ruta = str(Path(ruta))
        row = self.con.execute("SELECT id FROM files WHERE path = ?", (ruta,)).fetchone()
        if row:
            fid = row["id"]
            self.con.execute(
                "UPDATE files SET is_video=?, width=?, height=?, mtime=?, size=COALESCE(?, size), "
                "hash=COALESCE(?, hash), duration=COALESCE(?, duration) WHERE id=?",
                (int(is_video), width, height, mtime, size, hash, duration, fid))
            self._commit_indexado()
            return fid
        cur = self.con.execute(
            "INSERT INTO files(path, hash, width, height, mtime, size, duration, added_at, is_video) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (ruta, hash, width, height, mtime, size, duration, time.time(), int(is_video)))
        self._commit_indexado()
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
        explícita la exige la capa GUI/CLI (DEC-5); aquí es la operación baja.

        dup_keeps: el vaciado retira TAMBIÉN las excepciones «conservar» de los
        ids purgados (borrado explícito + ON DELETE CASCADE del esquema). Es
        intencional y está cubierto por tests: purgado el archivo, la decisión
        sobre él no tiene objeto. Si algún día se quisiera conservar el
        HISTORIAL de decisiones más allá del vaciado, hay que separarlo aquí
        (p. ej. archivando dup_keeps en una tabla de histórico) — no borrarlo
        «por accidente» desde otro código. La papelera NO toca dup_keeps: un
        archivo en papelera sigue conservable/listable (in_trash=1) hasta que
        se purge."""
        ids = [r["id"] for r in self.list_trash()]
        for fid in ids:
            self.purge_file(fid)
        return ids

    def purge_file(self, file_id: int) -> None:
        """Retira la fila y sus vínculos de un id concreto (commit propio).
        Base de purge_trashed y del borrado permanente de la papelera
        (api.papelera_borrar, autorización explícita del usuario dic 2026).
        Mismo alcance que el vaciado completo, dup_keeps incluido: la
        decisión «conservar» sobre un archivo purgado no tiene objeto (ver
        purge_trashed)."""
        for tabla in ("face_links", "file_tags", "album_files", "tema_files", "embeddings",
                      "corrections", "analyses", "dup_keeps"):
            self.con.execute(f"DELETE FROM {tabla} WHERE file_id = ?", (file_id,))
        self.con.execute("DELETE FROM files WHERE id = ?", (file_id,))
        self.con.commit()

    # --- duplicados: decisiones «conservar» (excepciones persistentes) -------
    def dup_conservar(self, file_id: int, path: str = "", hash_: str | None = None) -> None:
        """Marca un archivo como «conservar» (no duplicado). La decisión persiste
        en el catálogo: futuros análisis/re-escaneos de duplicados lo excluyen
        hasta que el usuario lo reevalúe (dup_reevaluar)."""
        self.con.execute(
            "INSERT OR REPLACE INTO dup_keeps(file_id, path, hash, decided_at) VALUES(?,?,?,?)",
            (int(file_id), str(path), hash_, time.time()))
        self.con.commit()

    def dup_reevaluar(self, file_ids) -> int:
        """Retira las excepciones «conservar» de los ids dados; devuelve cuántas."""
        ids = [int(i) for i in file_ids]
        if not ids:
            return 0
        ph = ",".join("?" * len(ids))
        cur = self.con.execute(f"DELETE FROM dup_keeps WHERE file_id IN ({ph})", ids)
        self.con.commit()
        return cur.rowcount

    def dup_keep_ids(self) -> set:
        """{file_id} marcados «conservar» (se excluyen del análisis de duplicados)."""
        return {int(r["file_id"]) for r in self.con.execute("SELECT file_id FROM dup_keeps")}

    def dup_keep_hashes(self) -> set:
        """{hash} no vacíos de las excepciones «conservar» — respaldo de la
        exclusión por file_id: un re-indexado que reasigne ids (fila recreada)
        conserva el hash sha256 del contenido, que sigue identificando el
        mismo archivo. TRIM descarta también los hashes de espacios vacíos."""
        return {str(r[0]) for r in self.con.execute(
            "SELECT hash FROM dup_keeps "
            "WHERE hash IS NOT NULL AND TRIM(hash) != ''")}

    def dup_keeps_lista(self):
        """Excepciones conservadas con datos actuales del catálogo (LEFT JOIN:
        sobreviven a un vaciado del archivo)."""
        return self.con.execute(
            "SELECT k.file_id, k.path, k.hash, k.decided_at, f.in_trash "
            "FROM dup_keeps k LEFT JOIN files f ON f.id = k.file_id "
            "ORDER BY k.decided_at DESC").fetchall()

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

    def person_fusionar(self, origen_id: int, destino_id: int) -> dict:
        """Fusiona `origen` en `destino` (FAC-8): todos sus enlaces faciales
        pasan a destino y la persona origen desaparece. Transaccional y
        deshacible: registra la corrección «person_merge» con los estados
        previos de cada enlace y los nombres anteriores. Si destino es
        anónimo y origen tenía nombre, destino lo hereda.

        UNIQUE(file_id, bbox, time_ms) garantiza que dos personas no puedan
        poseer el mismo enlace: la reasignación nunca choca con constraints.
        """
        origen_id, destino_id = int(origen_id), int(destino_id)
        if origen_id == destino_id:
            raise ValueError("Una persona no puede fusionarse consigo misma.")
        p_or = self.con.execute("SELECT id, name FROM persons WHERE id=?", (origen_id,)).fetchone()
        p_de = self.con.execute("SELECT id, name FROM persons WHERE id=?", (destino_id,)).fetchone()
        if p_or is None or p_de is None:
            raise ValueError("Esa persona ya no existe.")
        cambios = [tuple(r) for r in self.con.execute(
            "SELECT id, person_id, state FROM face_links WHERE person_id=? ORDER BY id", (origen_id,))]
        nombre_nuevo_destino = p_de["name"]
        if not nombre_nuevo_destino and p_or["name"]:
            nombre_nuevo_destino = p_or["name"]
        self.con.execute("BEGIN IMMEDIATE")
        try:
            if nombre_nuevo_destino != p_de["name"]:
                self.con.execute("UPDATE persons SET name=? WHERE id=?", (nombre_nuevo_destino, destino_id))
            for lid, _pid, _st in cambios:
                self.con.execute("UPDATE face_links SET person_id=? WHERE id=?", (destino_id, lid))
            self.con.execute("DELETE FROM persons WHERE id=?", (origen_id,))
            payload = {
                "cambios": [{"link_id": lid, "prev_person_id": pid, "prev_state": st}
                            for lid, pid, st in cambios],
                "origen_id": origen_id, "origen_nombre": p_or["name"],
                "destino_id": destino_id,
                "destino_nombre_anterior": p_de["name"],
                "destino_nombre_nuevo": nombre_nuevo_destino,
            }
            self.con.execute(
                "INSERT INTO corrections(kind, file_id, person_id, payload, created_at) VALUES(?,?,?,?,?)",
                ("person_merge", None, destino_id, json.dumps(payload), time.time()))
            self.con.commit()
        except BaseException:
            self.con.rollback()
            raise
        return {"n_links": len(cambios), "nombre_destino": nombre_nuevo_destino}

    def person_fusionar_lote(self, destino_id: int, origen_ids) -> dict:
        """Fusiona varias personas en `destino_id` en una sola transacción y con
        una sola corrección «person_merge» (un único «Deshacer» las devuelve
        todas). Mismas garantías que person_fusionar: los estados previos de
        cada enlace se registran, el destino anónimo hereda el nombre del
        primer origen con nombre y UNIQUE(file_id, bbox, time_ms) evita choques
        al reasignar. Los archivos originales nunca se tocan."""
        destino_id = int(destino_id)
        origenes = [int(i) for i in (origen_ids or [])]
        if not origenes:
            raise ValueError("No hay personas origen que fusionar.")
        if destino_id in origenes:
            raise ValueError("La persona destino no puede repetirse en la selección.")
        p_de = self.con.execute("SELECT id, name FROM persons WHERE id=?", (destino_id,)).fetchone()
        if p_de is None:
            raise ValueError("Esa persona ya no existe.")
        ph = ",".join("?" * len(origenes))
        p_or = [dict(r) for r in self.con.execute(
            f"SELECT id, name FROM persons WHERE id IN ({ph}) ORDER BY id", origenes)]
        if len(p_or) != len(set(origenes)):
            raise ValueError("Alguna de las personas a fusionar ya no existe.")
        nombre_destino = p_de["name"]
        if not nombre_destino:
            for o in p_or:  # ORDER BY id: el primer origen con nombre gana
                if o["name"]:
                    nombre_destino = o["name"]
                    break
        self.con.execute("BEGIN IMMEDIATE")
        try:
            # los enlaces se releen DENTRO de la transacción: el estado vigente
            # en el momento del write es el que se preserva (FAC-8)
            cambios = [tuple(r) for r in self.con.execute(
                f"SELECT id, person_id, state FROM face_links WHERE person_id IN ({ph}) ORDER BY id",
                origenes)]
            if nombre_destino != p_de["name"]:
                self.con.execute("UPDATE persons SET name=? WHERE id=?", (nombre_destino, destino_id))
            for lid, _pid, _st in cambios:
                self.con.execute("UPDATE face_links SET person_id=? WHERE id=?", (destino_id, lid))
            for o in p_or:
                self.con.execute("DELETE FROM persons WHERE id=?", (o["id"],))
            payload = {
                "cambios": [{"link_id": lid, "prev_person_id": pid, "prev_state": st}
                            for lid, pid, st in cambios],
                "origenes": [{"id": o["id"], "nombre": o["name"]} for o in p_or],
                "destino_id": destino_id,
                "destino_nombre_anterior": p_de["name"],
                "destino_nombre_nuevo": nombre_destino,
            }
            self.con.execute(
                "INSERT INTO corrections(kind, file_id, person_id, payload, created_at) VALUES(?,?,?,?,?)",
                ("person_merge", None, destino_id, json.dumps(payload), time.time()))
            self.con.commit()
        except BaseException:
            self.con.rollback()
            raise
        return {"n_links": len(cambios), "n_origenes": len(p_or), "nombre_destino": nombre_destino}

    def face_reject_personas(self, person_ids) -> list[dict]:
        """Marca «no pertenece» (FAC-6) todos los enlaces asignados a varias
        personas en una sola transacción y con una sola corrección
        «face_reject» (un único «Deshacer» las devuelve). El rechazo persiste
        anti-rescan y no toca ningún archivo original. Los enlaces ya rechazados
        quedan con person_id NULL, así que una segunda pasada sobre las mismas
        personas es inofensiva (devuelve lista vacía)."""
        ids = sorted({int(i) for i in (person_ids or [])})
        if not ids:
            return []
        ph = ",".join("?" * len(ids))
        self.con.execute("BEGIN IMMEDIATE")
        try:
            cambios = [tuple(r) for r in self.con.execute(
                f"SELECT id, person_id, state FROM face_links WHERE person_id IN ({ph}) ORDER BY id", ids)]
            if cambios:
                self.con.execute(
                    f"UPDATE face_links SET person_id=NULL, state='rejected' WHERE person_id IN ({ph})", ids)
                self.con.execute(
                    "INSERT INTO corrections(kind, file_id, person_id, payload, created_at) VALUES(?,?,?,?,?)",
                    ("face_reject", None, None,
                     json.dumps({"cambios": [{"link_id": l, "prev_person_id": p, "prev_state": s}
                                             for l, p, s in cambios],
                                 "person_ids": ids}), time.time()))
            self.con.commit()
        except BaseException:
            self.con.rollback()
            raise
        return [{"link_id": l, "prev_person_id": p, "prev_state": s} for l, p, s in cambios]

    # --- vínculos faciales (FAC-1..6) ---------------------------------------
    def add_face_link(self, file_id: int, bbox, person_id: int | None = None, state: str = "auto",
                      time_ms: int = -1) -> int:
        bbox_json = json.dumps([int(v) for v in bbox])
        cur = self.con.execute(
            "INSERT OR IGNORE INTO face_links(file_id, bbox, time_ms, person_id, state, created_at) VALUES(?,?,?,?,?,?)",
            (file_id, bbox_json, int(time_ms), person_id, state, time.time()))
        self.con.commit()
        if cur.rowcount:
            return int(cur.lastrowid)
        row = self.con.execute("SELECT id FROM face_links WHERE file_id = ? AND bbox = ? AND time_ms = ?",
                               (file_id, bbox_json, int(time_ms))).fetchone()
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
        row = self.con.execute("SELECT id FROM tags WHERE name = ? AND kind = ?", (name, kind)).fetchone()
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

    # --- temas (categoría manual independiente, dic 2026) --------------------
    # Puramente manuales: los crea el usuario y les asigna fotos/vídeos desde
    # la galería; la IA no los toca. Independientes de álbumes y etiquetas a
    # propósito: cada categoría conserva su significado. Borrar un tema nunca
    # borra archivos (mismo principio que ALB-1).

    def create_tema(self, name: str) -> int:
        cur = self.con.execute("INSERT INTO temas(name, created_at) VALUES(?, ?)", (name, time.time()))
        self.con.commit()
        rowid = cur.lastrowid
        if rowid is None:  # un INSERT exitoso nunca deja rowid None; solo satisface al verificador de tipos
            raise sqlite3.DatabaseError("El catálogo no devolvió id para el tema")
        return int(rowid)

    def rename_tema(self, tema_id: int, name: str) -> None:
        self.con.execute("UPDATE temas SET name = ? WHERE id = ?", (name, tema_id))
        self.con.commit()

    def delete_tema(self, tema_id: int) -> None:
        """Borrar un tema NUNCA borra archivos: disuelve las pertenencias."""
        self.con.execute("DELETE FROM tema_files WHERE tema_id = ?", (tema_id,))
        self.con.execute("DELETE FROM temas WHERE id = ?", (tema_id,))
        self.con.commit()

    def add_to_tema(self, tema_id: int, file_id: int) -> None:
        self.con.execute("INSERT OR IGNORE INTO tema_files(tema_id, file_id) VALUES(?, ?)", (tema_id, file_id))
        self.con.commit()

    def in_tema(self, tema_id: int, file_id: int) -> bool:
        return self.con.execute("SELECT 1 FROM tema_files WHERE tema_id = ? AND file_id = ?",
                                (tema_id, file_id)).fetchone() is not None

    def remove_from_tema(self, tema_id: int, file_id: int) -> None:
        self.con.execute("DELETE FROM tema_files WHERE tema_id = ? AND file_id = ?", (tema_id, file_id))
        self.con.commit()

    def tema_file_ids(self, tema_id: int) -> list[int]:
        return [r["file_id"] for r in self.con.execute(
            "SELECT file_id FROM tema_files WHERE tema_id = ?", (tema_id,))]

    def list_temas(self):
        return self.con.execute("SELECT * FROM temas ORDER BY name").fetchall()

    # --- caché de embeddings (NFR-1) ----------------------------------------
    def store_embedding(self, file_id: int, kind: str, vec) -> None:
        blob = np.asarray(vec, dtype=np.float32).tobytes()
        self.con.execute("INSERT OR REPLACE INTO embeddings(file_id, kind, blob) VALUES(?,?,?)", (file_id, kind, blob))
        self._commit_indexado()

    def store_embedding_blob(self, file_id: int, kind: str, blob: bytes) -> None:
        """Guarda un blob serializado tal cual (p. ej. phash empaquetado a 8 bytes)."""
        self.con.execute("INSERT OR REPLACE INTO embeddings(file_id, kind, blob) VALUES(?,?,?)",
                         (file_id, kind, bytes(blob)))
        self.con.commit()

    def store_embeddings_lote(self, filas) -> None:
        """phash/vec en lote como una sola transacción: [(file_id, kind, blob), …]."""
        self.con.executemany("INSERT OR REPLACE INTO embeddings(file_id, kind, blob) VALUES(?,?,?)",
                             [(int(fid), str(kind), bytes(blob)) for fid, kind, blob in filas])
        self.con.commit()

    def embedding_lote(self, ids, kind: str) -> dict:
        """{file_id: np.ndarray} para varios archivos en consultas troceadas
        (evita el límite de variables de SQLite y las N consultas por archivo)."""
        out: dict = {}
        ids = [int(i) for i in ids]
        for i in range(0, len(ids), 4000):
            trozo = ids[i:i + 4000]
            ph = ",".join("?" * len(trozo))
            for r in self.con.execute(
                    f"SELECT file_id, blob FROM embeddings WHERE kind = ? AND file_id IN ({ph})",
                    [kind, *trozo]):
                if r["blob"]:
                    out[int(r["file_id"])] = np.frombuffer(r["blob"], dtype=np.float32)
        return out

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
        self._commit_indexado()

    def get_analysis(self, file_id: int):
        return self.con.execute("SELECT * FROM analyses WHERE file_id = ?", (file_id,)).fetchone()