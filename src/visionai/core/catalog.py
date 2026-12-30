"""Catálogo SQLite (T16c; adelantado a F2 porque FAC-5/6 necesitan `face_links`
y correcciones deshacibles).

Persistencia de: archivos, personas, vínculos faciales con estado
(auto/accepted/rechaced), correcciones (deshacer), etiquetas automáticas y
manuales (ETQ), álbumes (ALB), favoritos y papelera reversible (DEC-5). Además
caché de embeddings (NFR-1: no recalcular lo ya procesado).

Regla del plan: `core/` NO importa `gui/`. Solo stdlib + config + numpy.
"""
from __future__ import annotations

import hashlib
import json
import os
from contextlib import contextmanager
import sqlite3
import threading
import time
from pathlib import Path

_HASH_TRASH_MAX_BYTES = 4 * 1024 * 1024  # 4 MiB: huella instantánea para fotos al enviar a papelera
_MIGRATED_DBS: set[tuple[str, int, int]] = set()
_MIGRATED_LOCK = threading.Lock()


def dir_path_de(ruta: str | Path) -> str:
    """Carpeta padre normalizada de `ruta` para índices SQLite O(log N)."""
    d = os.path.dirname(str(ruta))
    if not d:
        return ""
    limpia = d.rstrip("\\/")
    if not limpia:
        limpia = d
    elif len(limpia) == 2 and limpia[1] == ":":
        # Unidad raíz de Windows (p. ej. "F:"): mantener consistente
        limpia = limpia
    return os.path.normcase(limpia)


def _huella_disco_archivo(ruta: str, hash_existente: str | None = None) -> tuple[int | None, int | None, str | None]:
    """Captura (mtime_ns, size, sha256) del archivo en disco al entrar en papelera.

    Evita bloqueos en vídeos grandes: si el archivo ya tiene hash en catálogo se
    reutiliza; si no y pesa ≤ 4 MiB se calcula SHA-256 al vuelo (<2 ms).
    """
    try:
        st = os.stat(ruta)
    except OSError:
        return None, None, (hash_existente.strip() if isinstance(hash_existente, str) and hash_existente.strip() else None)
    mtime_ns = int(st.st_mtime_ns)
    size = int(st.st_size)
    digest = hash_existente.strip() if isinstance(hash_existente, str) and hash_existente.strip() else None
    if digest is None and size <= _HASH_TRASH_MAX_BYTES:
        try:
            h = hashlib.sha256()
            with open(ruta, "rb") as fh:
                for bloque in iter(lambda: fh.read(1 << 16), b""):
                    h.update(bloque)
            digest = h.hexdigest()
        except OSError:
            digest = None
    return mtime_ns, size, digest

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
    favorite INTEGER NOT NULL DEFAULT 0,
    blur18 INTEGER NOT NULL DEFAULT 0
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
CREATE TABLE IF NOT EXISTS custom_tematicas (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    created_at REAL
);
CREATE TABLE IF NOT EXISTS file_tematica_override (
    file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
    tematica TEXT,
    updated_at REAL
);
CREATE TABLE IF NOT EXISTS linked_folders (
    path TEXT PRIMARY KEY,
    added_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS excluded_folders (
    path TEXT PRIMARY KEY,
    excluded_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS enhanced_links (
    file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
    parent_file_id INTEGER REFERENCES files(id) ON DELETE SET NULL,
    profile TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS file_revisado (
    file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
    reviewed_at REAL NOT NULL
);
"""


class Catalog:
    """Acceso SQLite del catálogo. Un archivo por conexión; usar como contexto."""

    def __init__(self, ruta: str | Path, *, check_same_thread: bool = True) -> None:
        self.ruta = Path(ruta)
        self._indexando = False
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(str(self.ruta), check_same_thread=bool(check_same_thread))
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
            # Caché de páginas de 64 MB, temporales en RAM y lectura mmap de 256 MB.
            self.con.execute("PRAGMA cache_size = -65536")
            self.con.execute("PRAGMA temp_store = MEMORY")
            self.con.execute("PRAGMA mmap_size = 268435456")
        except sqlite3.DatabaseError:
            pass  # p. ej. fichero en red sin soporte WAL: seguimos en modo actual
        # Evitar re-ejecutar executescript(_SCHEMA) + _migrar() en cada apertura
        # de conexión del mismo archivo físico de BD (acelera arranque y peticiones).
        db_key = None
        try:
            st = os.stat(self.ruta)
            if st.st_size > 0:
                db_key = (os.path.abspath(self.ruta), int(st.st_ino), int(st.st_ctime_ns))
        except OSError:
            db_key = None
        with _MIGRATED_LOCK:
            ya_migrada = db_key is not None and db_key in _MIGRATED_DBS
        if not ya_migrada:
            self.con.executescript(_SCHEMA)
            self._migrar()
            self.con.commit()
            try:
                st2 = os.stat(self.ruta)
                if st2.st_size > 0:
                    key2 = (os.path.abspath(self.ruta), int(st2.st_ino), int(st2.st_ctime_ns))
                    with _MIGRATED_LOCK:
                        _MIGRATED_DBS.add(key2)
            except OSError:
                pass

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
        if "trash_mtime_ns" not in cols:
            self.con.execute("ALTER TABLE files ADD COLUMN trash_mtime_ns INTEGER")
            self.con.commit()
        if "trash_size" not in cols:
            self.con.execute("ALTER TABLE files ADD COLUMN trash_size INTEGER")
            self.con.commit()
        if "trash_hash" not in cols:
            self.con.execute("ALTER TABLE files ADD COLUMN trash_hash TEXT")
            self.con.commit()
        if "dir_path" not in cols:
            self.con.execute("ALTER TABLE files ADD COLUMN dir_path TEXT")
            self.con.commit()
        if "blur18" not in cols:
            # B01: marca manual «+18» (blur de presentación; nunca toca el archivo en disco).
            self.con.execute("ALTER TABLE files ADD COLUMN blur18 INTEGER NOT NULL DEFAULT 0")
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
        cols_p = {r[1] for r in self.con.execute("PRAGMA table_info(persons)")}
        if "cover_file_id" not in cols_p:
            self.con.execute("ALTER TABLE persons ADD COLUMN cover_file_id INTEGER")
            self.con.commit()
        if "cover_bbox" not in cols_p:
            self.con.execute("ALTER TABLE persons ADD COLUMN cover_bbox TEXT")
            self.con.commit()
        self.con.execute(
            "CREATE TABLE IF NOT EXISTS file_revisado ("
            "file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE, "
            "reviewed_at REAL NOT NULL)"
        )
        for ddl in (
            "CREATE INDEX IF NOT EXISTS idx_files_trash_mtime_id ON files(in_trash, mtime, id)",
            "CREATE INDEX IF NOT EXISTS idx_files_trash_added ON files(in_trash, added_at)",
            "CREATE INDEX IF NOT EXISTS idx_files_trash_size_id ON files(in_trash, size, id)",
            # Fase 1: índices para las consultas frecuentes de caras/álbumes.
            "CREATE INDEX IF NOT EXISTS idx_face_links_person_state ON face_links(person_id, state, id)",
            "CREATE INDEX IF NOT EXISTS idx_face_links_person_file ON face_links(person_id, state, file_id)",
            "CREATE INDEX IF NOT EXISTS idx_face_links_state_file ON face_links(state, file_id)",
            "CREATE INDEX IF NOT EXISTS idx_file_tags_tag ON file_tags(tag_id)",
            "CREATE INDEX IF NOT EXISTS idx_album_files_file ON album_files(file_id)",
            "CREATE INDEX IF NOT EXISTS idx_corrections_kind_file ON corrections(kind, file_id)",
            "CREATE INDEX IF NOT EXISTS idx_files_hash ON files(hash)",
            # Fase 5.3: índices para orden «Temática» y overrides anti-rescan.
            "CREATE INDEX IF NOT EXISTS idx_analyses_category ON analyses(category)",
            "CREATE INDEX IF NOT EXISTS idx_override_tematica ON file_tematica_override(tematica)",
            # Optimización de filtros frecuentes de galería, papelera y embeddings por tipo.
            "CREATE INDEX IF NOT EXISTS idx_files_trash_video_mtime ON files(in_trash, is_video, mtime)",
            "CREATE INDEX IF NOT EXISTS idx_files_trash_fav_mtime ON files(in_trash, favorite, mtime)",
            "CREATE INDEX IF NOT EXISTS idx_files_trash_at ON files(in_trash, trash_at)",
            "CREATE INDEX IF NOT EXISTS idx_files_trash_dir_mtime ON files(in_trash, dir_path, mtime)",
            "CREATE INDEX IF NOT EXISTS idx_embeddings_kind_file ON embeddings(kind, file_id)",
        ):
            try:
                self.con.execute(ddl)
            except sqlite3.OperationalError:
                pass  # otra conexión concurrente ya creó el índice

    def ensure_fts(self) -> bool:
        """Crea y sincroniza bajo demanda el índice FTS5 trigram sobre `files.path`.

        Acelera búsquedas parciales (`len(q) >= 3`) de ~150 ms a <10 ms en
        bibliotecas de 100k+ archivos, manteniéndose sincronizado mediante
        triggers SQLite. Devuelve False si el build de SQLite carece de FTS5.
        """
        if getattr(self, "_fts_ready", False):
            return True
        try:
            existe = self.con.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='files_fts'"
            ).fetchone() is not None
            if not existe:
                self.con.executescript(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5(
                        path,
                        tokenize='trigram'
                    );
                    CREATE TRIGGER IF NOT EXISTS files_fts_ai AFTER INSERT ON files BEGIN
                        INSERT INTO files_fts(rowid, path) VALUES (new.id, COALESCE(new.path, ''));
                    END;
                    CREATE TRIGGER IF NOT EXISTS files_fts_ad AFTER DELETE ON files BEGIN
                        DELETE FROM files_fts WHERE rowid = old.id;
                    END;
                    CREATE TRIGGER IF NOT EXISTS files_fts_au AFTER UPDATE OF path ON files BEGIN
                        DELETE FROM files_fts WHERE rowid = old.id;
                        INSERT INTO files_fts(rowid, path) VALUES (new.id, COALESCE(new.path, ''));
                    END;
                    """
                )
                self.con.execute(
                    "INSERT INTO files_fts(rowid, path) SELECT id, COALESCE(path, '') FROM files"
                )
                self.con.commit()
            else:
                # Si la tabla existía vacía pese a haber filas (p. ej. restauración parcial), repoblar.
                n_files = int(self.con.execute("SELECT COUNT(*) FROM files").fetchone()[0])
                if n_files > 0:
                    tiene_alguna = self.con.execute("SELECT 1 FROM files_fts LIMIT 1").fetchone() is not None
                    if not tiene_alguna:
                        self.con.execute(
                            "INSERT INTO files_fts(rowid, path) SELECT id, COALESCE(path, '') FROM files"
                        )
                        self.con.commit()
            self._fts_ready = True
            return True
        except sqlite3.OperationalError:
            self._fts_ready = False
            return False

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

    def ensure_dir_paths(self) -> int:
        """Rellena `dir_path` una sola vez para filas heredadas sin él (O(1) si ya está completo)."""
        falta = self.con.execute("SELECT 1 FROM files WHERE dir_path IS NULL LIMIT 1").fetchone()
        if falta is None:
            return 0
        total = 0
        cur = self.con.execute("SELECT id, path FROM files WHERE dir_path IS NULL")
        while True:
            lote = cur.fetchmany(4000)
            if not lote:
                break
            datos = [(dir_path_de(r["path"]), int(r["id"])) for r in lote]
            with self.con:
                self.con.executemany("UPDATE files SET dir_path = ? WHERE id = ?", datos)
            total += len(datos)
        return total

    # --- archivos ------------------------------------------------------------
    def add_file(self, ruta: str | Path, *, is_video: bool = False, width: int | None = None,
                 height: int | None = None, mtime: float | None = None, hash: str | None = None,
                 size: int | None = None, duration: float | None = None) -> int:
        """Inserta o actualiza (por ruta) un archivo; devuelve su id."""
        ruta = str(Path(ruta))
        dpath = dir_path_de(ruta)
        row = self.con.execute("SELECT id FROM files WHERE path = ?", (ruta,)).fetchone()
        if row:
            fid = row["id"]
            self.con.execute(
                "UPDATE files SET is_video=?, width=?, height=?, mtime=?, size=COALESCE(?, size), "
                "hash=COALESCE(?, hash), duration=COALESCE(?, duration), dir_path=COALESCE(dir_path, ?) WHERE id=?",
                (int(is_video), width, height, mtime, size, hash, duration, dpath, fid))
            self._commit_indexado()
            return fid
        cur = self.con.execute(
            "INSERT INTO files(path, hash, width, height, mtime, size, duration, added_at, is_video, dir_path) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (ruta, hash, width, height, mtime, size, duration, time.time(), int(is_video), dpath))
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

    def set_favorites(self, file_ids, favorite: bool) -> int:
        """Actualiza `favorite` en lote dentro de una sola transacción (R01)."""
        ids = [int(i) for i in (file_ids or [])]
        if not ids:
            return 0
        val = int(bool(favorite))
        self.con.execute("BEGIN IMMEDIATE")
        try:
            for i in range(0, len(ids), 500):
                lote = ids[i:i + 500]
                ph = ",".join("?" * len(lote))
                self.con.execute(f"UPDATE files SET favorite = ? WHERE id IN ({ph})", [val, *lote])
            self.con.commit()
        except BaseException:
            self.con.rollback()
            raise
        return len(ids)

    def set_blur18(self, file_ids, activo: bool) -> int:
        """Marca/desmarca la marca «+18» en lote (B01), una sola transacción.

        Solo presentación: el archivo en disco y sus originales nunca se tocan.
        Devuelve cuántos ids se tocaron (los inexistentes no fallan: el UPDATE
        simplemente no los afecta).
        """
        ids = [int(i) for i in (file_ids or [])]
        if not ids:
            return 0
        val = int(bool(activo))
        self.con.execute("BEGIN IMMEDIATE")
        try:
            for i in range(0, len(ids), 500):
                lote = ids[i:i + 500]
                ph = ",".join("?" * len(lote))
                self.con.execute(f"UPDATE files SET blur18 = ? WHERE id IN ({ph})", [val, *lote])
            self.con.commit()
        except BaseException:
            self.con.rollback()
            raise
        return len(ids)

    # --- papelera reversible (DEC-5) ----------------------------------------
    def trash_file(self, file_id: int) -> None:
        self.trash_files([file_id])

    def trash_files(self, file_ids) -> int:
        """Envía uno o varios archivos a la papelera en una sola transacción,
        guardando su huella en disco (mtime_ns, size, hash) para verificar
        identidad antes de cualquier borrado permanente posterior (P01)."""
        ids = [int(i) for i in (file_ids or [])]
        if not ids:
            return 0
        ahora = time.time()
        # Leer rutas/hashes y tomar huella fuera de la transacción de escritura
        filas: dict[int, tuple[str, str | None]] = {}
        for i in range(0, len(ids), 500):
            lote = ids[i:i + 500]
            ph = ",".join("?" * len(lote))
            for r in self.con.execute(f"SELECT id, path, hash FROM files WHERE id IN ({ph})", lote):
                filas[int(r["id"])] = (r["path"], r["hash"])
        huellas = {
            fid: _huella_disco_archivo(ruta, h)
            for fid, (ruta, h) in filas.items()
        }
        self.con.execute("BEGIN IMMEDIATE")
        try:
            for fid in ids:
                mtime_ns, size, digest = huellas.get(fid, (None, None, None))
                self.con.execute(
                    "UPDATE files SET in_trash = 1, trash_at = ?, "
                    "trash_mtime_ns = ?, trash_size = ?, trash_hash = ? WHERE id = ?",
                    (ahora, mtime_ns, size, digest, fid),
                )
            self.con.commit()
        except BaseException:
            self.con.rollback()
            raise
        return len(ids)

    def restore_file(self, file_id: int) -> None:
        self.restore_files([file_id])

    def restore_files(self, file_ids) -> int:
        """Restaura archivos de la papelera en una sola transacción (R01)."""
        ids = [int(i) for i in (file_ids or [])]
        if not ids:
            return 0
        self.con.execute("BEGIN IMMEDIATE")
        try:
            for i in range(0, len(ids), 500):
                lote = ids[i:i + 500]
                ph = ",".join("?" * len(lote))
                self.con.execute(
                    f"UPDATE files SET in_trash = 0, trash_at = NULL, "
                    f"trash_mtime_ns = NULL, trash_size = NULL, trash_hash = NULL "
                    f"WHERE id IN ({ph})",
                    lote,
                )
            self.con.commit()
        except BaseException:
            self.con.rollback()
            raise
        return len(ids)

    def list_trash(self):
        return self.con.execute("SELECT * FROM files WHERE in_trash = 1 ORDER BY trash_at").fetchall()

    def trash_snapshot(self) -> dict:
        """Instantánea exacta de la papelera actual para confirmar vaciados (P02)."""
        filas = self.con.execute(
            "SELECT id, trash_at, trash_size, trash_mtime_ns, trash_hash, size "
            "FROM files WHERE in_trash = 1 ORDER BY id"
        ).fetchall()
        ids = [int(r["id"]) for r in filas]
        total_bytes = 0
        h = hashlib.sha256()
        for r in filas:
            sz = r["trash_size"] if r["trash_size"] is not None else r["size"]
            if sz:
                total_bytes += int(sz)
            h.update(f"{r['id']}|{r['trash_at']}|{r['trash_size']}|{r['trash_mtime_ns']}|{r['trash_hash']}\n".encode())
        return {"total": len(ids), "ids": ids, "bytes": total_bytes, "firma": h.hexdigest()}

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
        ids = [int(r["id"]) for r in self.list_trash()]
        if ids:
            self.purge_files_lote(ids)
        return ids

    def purge_files_lote(self, file_ids) -> int:
        """Retira en una sola transacción todas las filas indicadas y sus vínculos."""
        ids = [int(i) for i in dict.fromkeys(file_ids or [])]
        if not ids:
            return 0
        existentes = {
            r[0] for r in self.con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        tablas_dep = [
            t for t in (
                "face_links", "file_tags", "album_files", "tema_files",
                "embeddings", "corrections", "analyses", "dup_keeps",
                "file_tematica_override", "enhanced_links",
                "library_analysis_suggestions", "library_analysis_state",
                "duplicate_fingerprints",
            )
            if t in existentes
        ]
        tiene_enhanced = "enhanced_links" in existentes
        tiene_persons = "persons" in existentes and "face_links" in existentes

        self.con.execute("BEGIN IMMEDIATE")
        try:
            for i in range(0, len(ids), 900):
                trozo = ids[i:i + 900]
                ph = ",".join("?" * len(trozo))
                if "albums" in existentes:
                    self.con.execute(
                        f"UPDATE albums SET cover_file_id = NULL WHERE cover_file_id IN ({ph})",
                        trozo,
                    )
                if tiene_enhanced:
                    self.con.execute(
                        f"UPDATE enhanced_links SET parent_file_id = NULL WHERE parent_file_id IN ({ph})",
                        trozo,
                    )
                for tabla in tablas_dep:
                    self.con.execute(f"DELETE FROM {tabla} WHERE file_id IN ({ph})", trozo)
                self.con.execute(f"DELETE FROM files WHERE id IN ({ph})", trozo)
            if tiene_persons:
                self.con.execute(
                    "DELETE FROM persons WHERE name IS NULL "
                    "AND NOT EXISTS(SELECT 1 FROM face_links fl WHERE fl.person_id = persons.id)"
                )
            self.con.commit()
        except BaseException:
            self.con.rollback()
            raise
        return len(ids)

    def purge_file(self, file_id: int) -> None:
        """Retira la fila y sus vínculos de un id concreto (commit propio)."""
        self.purge_files_lote([int(file_id)])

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
        p_or = self.con.execute(
            "SELECT id, name, cover_file_id, cover_bbox FROM persons WHERE id=?", (origen_id,)
        ).fetchone()
        p_de = self.con.execute(
            "SELECT id, name, cover_file_id, cover_bbox FROM persons WHERE id=?", (destino_id,)
        ).fetchone()
        if p_or is None or p_de is None:
            raise ValueError("Esa persona ya no existe.")
        cambios = [tuple(r) for r in self.con.execute(
            "SELECT id, person_id, state FROM face_links WHERE person_id=? ORDER BY id", (origen_id,))]
        nombre_nuevo_destino = p_de["name"]
        if not nombre_nuevo_destino and p_or["name"]:
            nombre_nuevo_destino = p_or["name"]
        cover_file_nuevo = p_de["cover_file_id"]
        cover_bbox_nuevo = p_de["cover_bbox"]
        if cover_file_nuevo is None and p_or["cover_file_id"] is not None:
            cover_file_nuevo = p_or["cover_file_id"]
            cover_bbox_nuevo = p_or["cover_bbox"]
        self.con.execute("BEGIN IMMEDIATE")
        try:
            if (
                nombre_nuevo_destino != p_de["name"]
                or cover_file_nuevo != p_de["cover_file_id"]
                or cover_bbox_nuevo != p_de["cover_bbox"]
            ):
                self.con.execute(
                    "UPDATE persons SET name=?, cover_file_id=?, cover_bbox=? WHERE id=?",
                    (nombre_nuevo_destino, cover_file_nuevo, cover_bbox_nuevo, destino_id),
                )
            for lid, _pid, _st in cambios:
                self.con.execute("UPDATE face_links SET person_id=? WHERE id=?", (destino_id, lid))
            self.con.execute("DELETE FROM persons WHERE id=?", (origen_id,))
            payload = {
                "cambios": [{"link_id": lid, "prev_person_id": pid, "prev_state": st}
                            for lid, pid, st in cambios],
                "origen_id": origen_id, "origen_nombre": p_or["name"],
                "origen_cover_file_id": p_or["cover_file_id"],
                "origen_cover_bbox": p_or["cover_bbox"],
                "destino_id": destino_id,
                "destino_nombre_anterior": p_de["name"],
                "destino_nombre_nuevo": nombre_nuevo_destino,
                "destino_cover_file_id_anterior": p_de["cover_file_id"],
                "destino_cover_bbox_anterior": p_de["cover_bbox"],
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
        p_de = self.con.execute(
            "SELECT id, name, cover_file_id, cover_bbox FROM persons WHERE id=?", (destino_id,)
        ).fetchone()
        if p_de is None:
            raise ValueError("Esa persona ya no existe.")
        ph = ",".join("?" * len(origenes))
        p_or = [dict(r) for r in self.con.execute(
            f"SELECT id, name, cover_file_id, cover_bbox FROM persons WHERE id IN ({ph}) ORDER BY id",
            origenes,
        )]
        if len(p_or) != len(set(origenes)):
            raise ValueError("Alguna de las personas a fusionar ya no existe.")
        nombre_destino = p_de["name"]
        if not nombre_destino:
            for o in p_or:  # ORDER BY id: el primer origen con nombre gana
                if o["name"]:
                    nombre_destino = o["name"]
                    break
        cover_file_nuevo = p_de["cover_file_id"]
        cover_bbox_nuevo = p_de["cover_bbox"]
        if cover_file_nuevo is None:
            for o in p_or:
                if o.get("cover_file_id") is not None:
                    cover_file_nuevo = o["cover_file_id"]
                    cover_bbox_nuevo = o.get("cover_bbox")
                    break
        self.con.execute("BEGIN IMMEDIATE")
        try:
            # los enlaces se releen DENTRO de la transacción: el estado vigente
            # en el momento del write es el que se preserva (FAC-8)
            cambios = [tuple(r) for r in self.con.execute(
                f"SELECT id, person_id, state FROM face_links WHERE person_id IN ({ph}) ORDER BY id",
                origenes)]
            if (
                nombre_destino != p_de["name"]
                or cover_file_nuevo != p_de["cover_file_id"]
                or cover_bbox_nuevo != p_de["cover_bbox"]
            ):
                self.con.execute(
                    "UPDATE persons SET name=?, cover_file_id=?, cover_bbox=? WHERE id=?",
                    (nombre_destino, cover_file_nuevo, cover_bbox_nuevo, destino_id),
                )
            for lid, _pid, _st in cambios:
                self.con.execute("UPDATE face_links SET person_id=? WHERE id=?", (destino_id, lid))
            for o in p_or:
                self.con.execute("DELETE FROM persons WHERE id=?", (o["id"],))
            payload = {
                "cambios": [{"link_id": lid, "prev_person_id": pid, "prev_state": st}
                            for lid, pid, st in cambios],
                "origenes": [{
                    "id": o["id"],
                    "nombre": o["name"],
                    "cover_file_id": o.get("cover_file_id"),
                    "cover_bbox": o.get("cover_bbox"),
                } for o in p_or],
                "destino_id": destino_id,
                "destino_nombre_anterior": p_de["name"],
                "destino_nombre_nuevo": nombre_destino,
                "destino_cover_file_id_anterior": p_de["cover_file_id"],
                "destino_cover_bbox_anterior": p_de["cover_bbox"],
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

    def peek_last_correction(self, kind: str | None = None) -> dict | None:
        """Lee la última corrección SIN borrarla (para deshacer atómicamente)."""
        sql = "SELECT * FROM corrections" + (" WHERE kind = ?" if kind else "") + " ORDER BY id DESC LIMIT 1"
        row = self.con.execute(sql, (kind,) if kind else ()).fetchone()
        if row is None:
            return None
        return {
            "id": int(row["id"]),
            "kind": row["kind"],
            "file_id": row["file_id"],
            "person_id": row["person_id"],
            "payload": json.loads(row["payload"]) if row["payload"] else None,
        }

    def undo_last(self, kind: str | None = None):
        out = self.peek_last_correction(kind)
        if out is None:
            return None
        cid = out.pop("id")
        self.con.execute("DELETE FROM corrections WHERE id = ?", (cid,))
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

    def add_to_album(self, album_id: int, file_id: int) -> bool:
        cur = self.con.execute(
            "INSERT OR IGNORE INTO album_files(album_id, file_id) VALUES(?, ?)",
            (album_id, file_id),
        )
        self.con.commit()
        return bool(cur.rowcount)

    def set_person_cover(self, person_id: int, file_id: int, bbox=None) -> bool:
        """Fija la foto de presentación (y opcionalmente la caja facial) de una persona."""
        bbox_json = json.dumps([int(v) for v in bbox]) if (bbox and len(bbox) == 4) else None
        cur = self.con.execute(
            "UPDATE persons SET cover_file_id = ?, cover_bbox = ? WHERE id = ?",
            (int(file_id), bbox_json, int(person_id)),
        )
        self.con.commit()
        return bool(cur.rowcount)

    def mark_files_reviewed(self, file_ids, reviewed: bool = True) -> int:
        """Marca o desmarca archivos como revisados/etiquetados para el Modo Etiquetar."""
        ids = sorted({int(i) for i in (file_ids or [])})
        if not ids:
            return 0
        now = time.time()
        if reviewed:
            self.con.executemany(
                "INSERT OR REPLACE INTO file_revisado(file_id, reviewed_at) VALUES(?, ?)",
                [(fid, now) for fid in ids],
            )
        else:
            ph = ",".join("?" * len(ids))
            self.con.execute(f"DELETE FROM file_revisado WHERE file_id IN ({ph})", ids)
        self.con.commit()
        return len(ids)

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

    # --- temáticas editables + override anti-rescan (Fase 5.3) ---------------
    def create_tematica(self, name: str) -> int:
        cur = self.con.execute(
            "INSERT INTO custom_tematicas(name, created_at) VALUES(?, ?)",
            (name, time.time()),
        )
        self.con.commit()
        return int(cur.lastrowid)

    def list_custom_tematicas(self):
        return self.con.execute("SELECT * FROM custom_tematicas ORDER BY name COLLATE NOCASE").fetchall()

    def rename_tematica(self, old_name: str, new_name: str) -> int:
        """Renombra una temática (propia o detectada por IA) preservando anti-rescan."""
        ahora = time.time()
        self.con.execute("BEGIN IMMEDIATE")
        try:
            existe_custom = self.con.execute(
                "SELECT id FROM custom_tematicas WHERE name = ?", (old_name,)
            ).fetchone()
            if existe_custom:
                self.con.execute("UPDATE custom_tematicas SET name = ? WHERE name = ?", (new_name, old_name))
            else:
                self.con.execute(
                    "INSERT OR IGNORE INTO custom_tematicas(name, created_at) VALUES(?, ?)",
                    (new_name, ahora),
                )
            # Archivos cuya temática efectiva era old_name: pasan a override new_name
            afectados = [
                int(r["id"])
                for r in self.con.execute(
                    "SELECT f.id FROM files f "
                    "LEFT JOIN analyses a ON a.file_id = f.id "
                    "LEFT JOIN file_tematica_override o ON o.file_id = f.id "
                    "WHERE (CASE WHEN o.file_id IS NOT NULL THEN o.tematica ELSE a.category END) = ?",
                    (old_name,),
                )
            ]
            for fid in afectados:
                self.con.execute(
                    "INSERT OR REPLACE INTO file_tematica_override(file_id, tematica, updated_at) "
                    "VALUES(?, ?, ?)",
                    (fid, new_name, ahora),
                )
            self.con.commit()
        except BaseException:
            self.con.rollback()
            raise
        return len(afectados)

    def delete_tematica(self, name: str) -> int:
        """Elimina una temática y pasa sus archivos a «Sin clasificar» (override NULL).
        NUNCA borra archivos del catálogo ni del disco."""
        ahora = time.time()
        self.con.execute("BEGIN IMMEDIATE")
        try:
            self.con.execute("DELETE FROM custom_tematicas WHERE name = ?", (name,))
            afectados = [
                int(r["id"])
                for r in self.con.execute(
                    "SELECT f.id FROM files f "
                    "LEFT JOIN analyses a ON a.file_id = f.id "
                    "LEFT JOIN file_tematica_override o ON o.file_id = f.id "
                    "WHERE (CASE WHEN o.file_id IS NOT NULL THEN o.tematica ELSE a.category END) = ?",
                    (name,),
                )
            ]
            for fid in afectados:
                self.con.execute(
                    "INSERT OR REPLACE INTO file_tematica_override(file_id, tematica, updated_at) "
                    "VALUES(?, NULL, ?)",
                    (fid, ahora),
                )
            self.con.commit()
        except BaseException:
            self.con.rollback()
            raise
        return len(afectados)

    def set_files_tematica(self, file_ids, tematica: str | None) -> list[dict]:
        """Asigna o quita (None) la temática de un lote con override anti-rescan y Deshacer."""
        ids = [int(i) for i in (file_ids or [])]
        if not ids:
            return []
        ahora = time.time()
        cambios: list[dict] = []
        self.con.execute("BEGIN IMMEDIATE")
        try:
            if tematica is not None:
                self.con.execute(
                    "INSERT OR IGNORE INTO custom_tematicas(name, created_at) VALUES(?, ?)",
                    (tematica, ahora),
                )
            for fid in ids:
                prev = self.con.execute(
                    "SELECT tematica FROM file_tematica_override WHERE file_id = ?", (fid,)
                ).fetchone()
                cambios.append({
                    "file_id": fid,
                    "had_override": prev is not None,
                    "prev_tematica": prev["tematica"] if prev is not None else None,
                })
                self.con.execute(
                    "INSERT OR REPLACE INTO file_tematica_override(file_id, tematica, updated_at) "
                    "VALUES(?, ?, ?)",
                    (fid, tematica, ahora),
                )
            self.con.execute(
                "INSERT INTO corrections(kind, file_id, person_id, payload, created_at) VALUES(?,?,?,?,?)",
                ("tematica_override", None, None,
                 json.dumps({"tematica": tematica, "cambios": cambios}), ahora),
            )
            self.con.commit()
        except BaseException:
            self.con.rollback()
            raise
        return cambios

    def restore_file_tematica_override(self, file_id: int, had_override: bool,
                                       prev_tematica: str | None) -> None:
        if had_override:
            self.con.execute(
                "INSERT OR REPLACE INTO file_tematica_override(file_id, tematica, updated_at) "
                "VALUES(?, ?, ?)",
                (int(file_id), prev_tematica, time.time()),
            )
        else:
            self.con.execute("DELETE FROM file_tematica_override WHERE file_id = ?", (int(file_id),))
        self.con.commit()

    # --- caché de embeddings (NFR-1) ----------------------------------------
    def store_embedding(self, file_id: int, kind: str, vec) -> None:
        import numpy as np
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
        import numpy as np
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
        import numpy as np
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

    # --- carpetas vinculadas / desvincular (solo SQLite, sin tocar disco) ----
    @staticmethod
    def _norm_folder(ruta: str | Path) -> str:
        s = str(ruta).strip().strip('"').strip()
        # En Windows, Path("F:").resolve() resuelve al cwd de la unidad F en vez de F:\
        if len(s) == 2 and s[1] == ":" and s[0].isalpha():
            s = s + os.sep
        p = Path(s)
        try:
            p = p.resolve()
        except OSError:
            pass
        return os.path.normpath(str(p))

    @staticmethod
    def _en_carpeta(ruta_archivo: str, carpeta_norm: str) -> bool:
        a = os.path.normcase(os.path.normpath(str(ruta_archivo)))
        c = os.path.normcase(os.path.normpath(str(carpeta_norm)))
        if a == c:
            return True
        pref = c if c.endswith(os.sep) else (c + os.sep)
        return a.startswith(pref)

    def register_linked_folder(self, ruta: str | Path) -> str:
        """Registra una carpeta raíz vinculada en el catálogo (idempotente)."""
        norm = self._norm_folder(ruta)
        self.con.execute(
            "INSERT OR IGNORE INTO linked_folders(path, added_at) VALUES(?, ?)",
            (norm, time.time()),
        )
        # Si el usuario vuelve a añadir explícitamente una carpeta excluida, quitar su exclusión
        norm_c = os.path.normcase(norm)
        for row in self.con.execute("SELECT path FROM excluded_folders").fetchall():
            if os.path.normcase(self._norm_folder(row["path"])) == norm_c:
                self.con.execute("DELETE FROM excluded_folders WHERE path = ?", (row["path"],))
        self._commit_indexado()
        return norm

    def list_excluded_folders(self) -> list[dict]:
        """Devuelve las subcarpetas desvinculadas que se omiten en sincronizaciones."""
        filas = self.con.execute(
            "SELECT path, excluded_at FROM excluded_folders ORDER BY path COLLATE NOCASE ASC"
        ).fetchall()
        return [
            {"ruta": str(r["path"]), "excluded_at": float(r["excluded_at"] or 0.0)}
            for r in filas
        ]

    def add_excluded_folder(self, ruta: str | Path) -> str:
        """Registra una subcarpeta como excluida para no reimportarla al sincronizar."""
        norm = self._norm_folder(ruta)
        self.con.execute(
            "INSERT OR REPLACE INTO excluded_folders(path, excluded_at) VALUES(?, ?)",
            (norm, time.time()),
        )
        self._commit_indexado()
        return norm

    def remove_excluded_folder(self, ruta: str | Path) -> bool:
        """Elimina una subcarpeta de la lista de exclusiones."""
        norm_c = os.path.normcase(self._norm_folder(ruta))
        quitada = False
        for row in self.con.execute("SELECT path FROM excluded_folders").fetchall():
            if os.path.normcase(self._norm_folder(row["path"])) == norm_c:
                self.con.execute("DELETE FROM excluded_folders WHERE path = ?", (row["path"],))
                quitada = True
        if quitada:
            self._commit_indexado()
        return quitada

    def list_subfolders_tree(
        self,
        raiz: str | Path | None = None,
        padre: str | Path | None = None,
        filtro: str = "",
        limite: int = 200,
    ) -> dict:
        """Lista subcarpetas del catálogo con conteos recursivos (O(carpetas) vía dir_path).

        - Si se indica `filtro`, busca subcarpetas a cualquier profundidad cuyo
          nombre o ruta contenga el texto (insensible a mayúsculas).
        - Si no hay `filtro`, devuelve los hijos directos de `padre` (o de `raiz`
          si `padre` es None), incluyendo carpetas intermedias con archivos en
          niveles más profundos y marcando `tiene_hijos` para navegación en árbol.
        """
        self.ensure_dir_paths()
        raiz_norm = self._norm_folder(raiz) if raiz else None
        raiz_c = os.path.normcase(raiz_norm) if raiz_norm else None
        padre_obj = self._norm_folder(padre) if padre else raiz_norm
        padre_c = os.path.normcase(padre_obj) if padre_obj else None
        q = str(filtro or "").strip().casefold()
        lim = max(1, min(int(limite or 200), 1000))

        filas = self.con.execute(
            "SELECT dir_path, MIN(path) AS muestra, "
            "SUM(CASE WHEN is_video = 0 THEN 1 ELSE 0 END) AS fotos, "
            "SUM(CASE WHEN is_video = 1 THEN 1 ELSE 0 END) AS videos, "
            "COUNT(*) AS total, SUM(COALESCE(size, 0)) AS bytes "
            "FROM files WHERE in_trash = 0 GROUP BY dir_path"
        ).fetchall()

        nodos: dict[str, dict] = {}
        hijos_por_padre: dict[str, set[str]] = {}

        for r in filas:
            muestra = str(r["muestra"] or "")
            ruta_dir = os.path.dirname(os.path.normpath(muestra)) if muestra else str(r["dir_path"] or "")
            if not ruta_dir:
                continue
            ruta_dir = self._norm_folder(ruta_dir)
            if raiz_norm and not self._en_carpeta(ruta_dir, raiz_norm):
                continue
            fotos = int(r["fotos"] or 0)
            videos = int(r["videos"] or 0)
            total = int(r["total"] or 0)
            b = int(r["bytes"] or 0)

            actual = ruta_dir
            while True:
                act_c = os.path.normcase(actual)
                if raiz_c and act_c == raiz_c:
                    break
                p_dir = os.path.dirname(actual)
                p_norm = self._norm_folder(p_dir) if p_dir else ""
                p_c = os.path.normcase(p_norm) if p_norm else ""
                if not p_norm or p_c == act_c:
                    # Raíz de unidad (ej. F:\): no listar como subcarpeta propia
                    break
                nom = os.path.basename(actual.rstrip("\\/")) or actual
                nodo = nodos.get(act_c)
                if nodo is None:
                    nodos[act_c] = {
                        "ruta": actual,
                        "nombre": nom,
                        "padre": p_norm,
                        "fotos": fotos,
                        "videos": videos,
                        "total": total,
                        "bytes": b,
                    }
                else:
                    nodo["fotos"] += fotos
                    nodo["videos"] += videos
                    nodo["total"] += total
                    nodo["bytes"] += b
                hijos_por_padre.setdefault(p_c, set()).add(act_c)
                if raiz_c and p_c == raiz_c:
                    break
                actual = p_norm

        items: list[dict] = []
        if q:
            for act_c, nodo in nodos.items():
                if q in nodo["nombre"].casefold() or q in nodo["ruta"].casefold():
                    item = dict(nodo)
                    item["tiene_hijos"] = bool(hijos_por_padre.get(act_c))
                    items.append(item)
        elif padre_c is not None:
            for hijo_c in hijos_por_padre.get(padre_c, ()):
                nodo = nodos.get(hijo_c)
                if nodo is None:
                    continue
                item = dict(nodo)
                item["tiene_hijos"] = bool(hijos_por_padre.get(hijo_c))
                items.append(item)
        else:
            for act_c, nodo in nodos.items():
                item = dict(nodo)
                item["tiene_hijos"] = bool(hijos_por_padre.get(act_c))
                items.append(item)

        items.sort(key=lambda x: (-x["total"], x["nombre"].casefold(), x["ruta"].casefold()))
        total_coinc = len(items)
        return {
            "raiz": raiz_norm,
            "padre": padre_obj,
            "total": total_coinc,
            "truncado": total_coinc > lim,
            "subcarpetas": items[:lim],
        }

    def list_linked_folders(self) -> list[dict]:
        """Devuelve las carpetas vinculadas (registradas + inferidas de filas
        existentes) con conteo de fotos y vídeos activos (agregado O(carpetas) por dir_path)."""
        self.ensure_dir_paths()
        registradas = [
            r["path"] for r in self.con.execute(
                "SELECT path FROM linked_folders ORDER BY added_at ASC, path COLLATE NOCASE ASC"
            ).fetchall()
        ]
        grupos_dir = self.con.execute(
            "SELECT dir_path, MIN(path) AS muestra, "
            "SUM(CASE WHEN in_trash=0 AND is_video=0 THEN 1 ELSE 0 END) AS fotos, "
            "SUM(CASE WHEN in_trash=0 AND is_video=1 THEN 1 ELSE 0 END) AS videos, "
            "SUM(CASE WHEN in_trash=1 THEN 1 ELSE 0 END) AS papelera, "
            "COUNT(*) AS total "
            "FROM files GROUP BY dir_path"
        ).fetchall()

        # Ordenar registradas de más específica a más general para asignar cada
        # directorio a la raíz registrada más cercana sin contar dos veces.
        reg_norm = [self._norm_folder(r) for r in registradas]
        reg_sorted = sorted(
            dict.fromkeys(reg_norm),
            key=lambda s: len(os.path.normcase(s)),
            reverse=True,
        )
        conteos: dict[str, dict] = {
            r: {"ruta": r, "archivos": 0, "fotos": 0, "videos": 0, "papelera": 0, "registrada": True}
            for r in dict.fromkeys(reg_norm)
        }
        sin_cubrir: list[tuple[str, int, int, int, int]] = []
        for g in grupos_dir:
            muestra = str(g["muestra"] or "")
            p_dir = os.path.dirname(os.path.normpath(muestra)) if muestra else str(g["dir_path"] or "")
            if not p_dir:
                p_dir = muestra
            p_check = muestra or p_dir
            tot = int(g["total"] or 0)
            fotos = int(g["fotos"] or 0)
            vids = int(g["videos"] or 0)
            pap = int(g["papelera"] or 0)
            asignada = None
            for r in reg_sorted:
                if self._en_carpeta(p_check, r):
                    asignada = r
                    break
            if asignada is not None:
                c = conteos[asignada]
                c["archivos"] += tot
                c["fotos"] += fotos
                c["videos"] += vids
                c["papelera"] += pap
            else:
                sin_cubrir.append((p_dir, tot, fotos, vids, pap))

        # Catálogos anteriores a linked_folders: inferir raíces limpias por cubo
        # (unidad + carpeta superior, o C:\Users\<usuario>\<carpeta>) y ajustar
        # al commonpath real de cada grupo.
        if sin_cubrir:
            cubos: dict[tuple, list[tuple[str, int, int, int, int]]] = {}
            for item in sin_cubrir:
                p_norm = os.path.normpath(item[0])
                partes = Path(p_norm).parts
                if len(partes) >= 4 and partes[1].lower() == "users":
                    clave = tuple(x.lower() for x in partes[:4])
                elif len(partes) >= 2:
                    clave = tuple(x.lower() for x in partes[:2])
                else:
                    clave = (partes[0].lower(),) if partes else ("",)
                cubos.setdefault(clave, []).append(item)
            for grupo in cubos.values():
                padres = [os.path.normpath(x[0]) for x in grupo]
                try:
                    raiz = os.path.commonpath(padres)
                except ValueError:
                    raiz = padres[0]
                c = conteos.setdefault(
                    raiz,
                    {"ruta": raiz, "archivos": 0, "fotos": 0, "videos": 0, "papelera": 0, "registrada": False},
                )
                for _pd, tot, fotos, vids, pap in grupo:
                    c["archivos"] += tot
                    c["fotos"] += fotos
                    c["videos"] += vids
                    c["papelera"] += pap

        # Ocultar carpetas registradas con 0 archivos solo si ya no existen en disco
        salida = [
            v for v in conteos.values()
            if v["archivos"] > 0 or (v["registrada"] and Path(v["ruta"]).is_dir())
        ]
        salida.sort(key=lambda x: (-x["archivos"], x["ruta"].casefold()))
        return salida

    def unlink_folder(self, ruta: str | Path) -> dict:
        """Desvincula una carpeta del catálogo SQLite SIN tocar los archivos en disco.

        Elimina únicamente las filas de `files` (y sus registros asociados en
        tablas dependientes) cuya ruta esté bajo `ruta`. Los originales en el
        sistema de archivos jamás se modifican ni se borran (const. #3).
        """
        self.ensure_dir_paths()
        norm = self._norm_folder(ruta)
        norm_c = os.path.normcase(norm)
        dp_base = os.path.normcase(norm.rstrip("\\/")) or norm_c
        dp_esc = dp_base.replace("|", "||").replace("%", "|%").replace("_", "|_")
        filas = self.con.execute(
            "SELECT id, path FROM files WHERE dir_path = ? OR dir_path LIKE ? ESCAPE '|'",
            (dp_base, dp_esc + os.sep + "%"),
        ).fetchall()
        ids = [int(r["id"]) for r in filas if self._en_carpeta(r["path"], norm)]
        linked_all = [r["path"] for r in self.con.execute("SELECT path FROM linked_folders").fetchall()]
        linked = [
            lp for lp in linked_all
            if self._en_carpeta(lp, norm)
            or os.path.normcase(self._norm_folder(lp)) == norm_c
        ]
        linked_keep = [lp for lp in linked_all if lp not in linked]
        # Si la carpeta desvinculada es subcarpeta estricta de otra carpeta raíz aún vinculada,
        # guardarla en excluded_folders para que la sincronización con disco no la vuelva a añadir.
        es_subcarpeta_excluida = any(
            self._en_carpeta(norm, self._norm_folder(lp))
            and norm_c != os.path.normcase(self._norm_folder(lp))
            for lp in linked_keep
        )
        excl_a_limpiar = [
            r["path"] for r in self.con.execute("SELECT path FROM excluded_folders").fetchall()
            if self._en_carpeta(r["path"], norm)
        ]

        tablas = (
            "face_links", "file_tags", "album_files", "embeddings",
            "corrections", "analyses", "dup_keeps", "file_tematica_override",
            "enhanced_links",
            "library_analysis_suggestions", "library_analysis_state",
            "duplicate_fingerprints",
        )
        existentes = {
            r[0] for r in self.con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        tablas_activas = [t for t in tablas if t in existentes]
        if "tema_files" in existentes:
            tablas_activas.append("tema_files")
        tiene_enhanced = "enhanced_links" in existentes
        tiene_persons = "persons" in existentes and "face_links" in existentes

        self.con.execute("BEGIN IMMEDIATE")
        try:
            for i in range(0, len(ids), 900):
                trozo = ids[i:i + 900]
                ph = ",".join("?" * len(trozo))
                self.con.execute(
                    f"UPDATE albums SET cover_file_id = NULL WHERE cover_file_id IN ({ph})",
                    trozo,
                )
                if tiene_enhanced:
                    self.con.execute(
                        f"UPDATE enhanced_links SET parent_file_id = NULL WHERE parent_file_id IN ({ph})",
                        trozo,
                    )
                for tabla in tablas_activas:
                    self.con.execute(f"DELETE FROM {tabla} WHERE file_id IN ({ph})", trozo)
                self.con.execute(f"DELETE FROM files WHERE id IN ({ph})", trozo)
            for lp in linked:
                self.con.execute("DELETE FROM linked_folders WHERE path = ?", (lp,))
            for ep in excl_a_limpiar:
                self.con.execute("DELETE FROM excluded_folders WHERE path = ?", (ep,))
            if es_subcarpeta_excluida:
                self.con.execute(
                    "INSERT OR REPLACE INTO excluded_folders(path, excluded_at) VALUES(?, ?)",
                    (norm, time.time()),
                )
            if ids and tiene_persons:
                # Retirar personas anónimas que quedaron sin ningún rostro tras desvincular
                self.con.execute(
                    "DELETE FROM persons WHERE name IS NULL "
                    "AND NOT EXISTS(SELECT 1 FROM face_links fl WHERE fl.person_id = persons.id)"
                )
            self.con.commit()
        except BaseException:
            self.con.rollback()
            raise
        return {"carpeta": norm, "eliminados": len(ids), "excluida": es_subcarpeta_excluida}

    # --- copias restauradas / Mejorar IA (v4, originales intactos) -----------
    def link_enhanced_file(self, file_id: int, parent_file_id: int | None, profile: str) -> None:
        self.con.execute(
            "INSERT OR REPLACE INTO enhanced_links(file_id, parent_file_id, profile, created_at) "
            "VALUES(?, ?, ?, ?)",
            (int(file_id), int(parent_file_id) if parent_file_id is not None else None,
             str(profile), time.time()),
        )
        self._commit_indexado()

    def list_enhanced_for(self, parent_file_id: int):
        return self.con.execute(
            "SELECT e.file_id, e.profile, e.created_at, f.path, f.width, f.height "
            "FROM enhanced_links e JOIN files f ON f.id = e.file_id "
            "WHERE e.parent_file_id = ? AND f.in_trash = 0 ORDER BY e.created_at DESC",
            (int(parent_file_id),),
        ).fetchall()

    # --- mantenimiento y optimización del catálogo (R4 / I2) -----------------
    _INDICES_REDUNDANTES = (
        "idx_face_links_person",
        "idx_files_trash_mtime",
        "idx_files_trash_size",
    )

    def _tamano_bd_bytes(self) -> int:
        total = 0
        for suf in ("", "-wal", "-shm"):
            p = Path(str(self.ruta) + suf)
            try:
                if p.is_file():
                    total += int(p.stat().st_size)
            except OSError:
                pass
        return total

    def optimizar_catalogo(self) -> dict:
        """Poda personas anónimas huérfanas, elimina índices redundantes y
        compacta el WAL/estadísticas SQLite sin tocar ningún archivo original."""
        bytes_antes = self._tamano_bd_bytes()
        indices_eliminados = 0
        existentes = {
            r[0] for r in self.con.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            ).fetchall()
        }
        for idx in self._INDICES_REDUNDANTES:
            if idx in existentes:
                self.con.execute(f"DROP INDEX IF EXISTS {idx}")
                indices_eliminados += 1
        if indices_eliminados:
            self.con.commit()

        huerfanas = [
            int(r[0]) for r in self.con.execute(
                "SELECT p.id FROM persons p "
                "WHERE p.name IS NULL AND NOT EXISTS("
                "  SELECT 1 FROM face_links fl "
                "  WHERE fl.person_id = p.id AND fl.state != 'rejected'"
                ")"
            ).fetchall()
        ]
        if huerfanas:
            self.con.execute("BEGIN IMMEDIATE")
            try:
                for i in range(0, len(huerfanas), 900):
                    lote = huerfanas[i:i + 900]
                    ph = ",".join("?" * len(lote))
                    self.con.execute(
                        f"UPDATE face_links SET person_id = NULL WHERE person_id IN ({ph})",
                        lote,
                    )
                    self.con.execute(
                        f"DELETE FROM persons WHERE id IN ({ph})",
                        lote,
                    )
                self.con.commit()
            except BaseException:
                self.con.rollback()
                raise

        try:
            self.con.execute("PRAGMA optimize")
            self.con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.DatabaseError:
            pass

        bytes_despues = self._tamano_bd_bytes()
        return {
            "personas_podadas": len(huerfanas),
            "indices_eliminados": indices_eliminados,
            "bytes_antes": bytes_antes,
            "bytes_despues": bytes_despues,
            "bytes_liberados": max(0, bytes_antes - bytes_despues),
        }