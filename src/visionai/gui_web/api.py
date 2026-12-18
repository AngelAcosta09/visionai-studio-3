"""Puente real API<->JS para la GUI web (pywebview `js_api`).

Capa fina sobre core (catalog, organize, report), gallery y engines: ningún
método reimplementa lógica de dominio, solo traduce argumentos/valores a
datos JSON-serializables y orquesta hilos con progreso y cancelación
(ORG-3/GUI-2/GUI-3). Las operaciones pesadas (indexar, correcciones faciales,
análisis de duplicados) arrancan en un hilo y se consultan con `progreso()`.

Seguridad de datos (const. #3 / DEC-5): los originales NUNCA se mueven,
renombran ni borran; borrar = marcar en el catálogo (papelera reversible de
30 días); el vaciado definitivo exige confirmación explícita de la UI.
Exportación física opcional = solo copia (D-1). Cero red en ejecución
(const. #5): miniaturas locales, fuentes empaquetadas.
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import threading
import time
from pathlib import Path

import numpy as np

from .. import config
from ..core.catalog import Catalog
from ..core.organize import Pipeline
from ..core.report import build as build_informe
from ..gallery import FaceGallery
from . import thumbs

MANIFESTO_NOMBRE = "ultimo_manifest.json"
TEMAS_WEB = {"aurora": "Aurora", "vaporwave": "Vaporwave",
             "neu": "Neumorphism", "hneu": "Horror Neo"}
TEMAS_WEB_INV = {v: k for k, v in TEMAS_WEB.items()}
_ORDENES = {
    "recientes": "f.mtime DESC",
    "antiguas": "f.mtime ASC",
    "nombre": "f.path COLLATE NOCASE ASC",
    "anadidos": "f.added_at DESC",
}
_VIDEO_EXTS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}


class _SinPesos:
    """Stub honesto cuando faltan los pesos: evita reintentos lentos por
    archivo sin fingir capacidades que no existen."""

    def embed_media(self, ruta):  # noqa: ANN001 — firma compatible
        raise RuntimeError("pesos del clasificador no disponibles")

    def rostros(self, ruta):  # noqa: ANN001
        raise RuntimeError("pesos faciales no disponibles")


def _json_lista(texto):
    try:
        return json.loads(texto) if texto else []
    except (ValueError, TypeError):
        return []


class Api:
    """Objeto expuesto a JavaScript como `window.pywebview.api`."""

    def __init__(self, catalogo=None, salida=None, classifier=None,
                 face_engine=None, dialogo_carpeta=None, dialogo_archivo=None):
        self.salida = Path(salida) if salida else config.SALIDA_DIR
        if catalogo:
            self.ruta_catalogo = Path(catalogo)
        else:
            # D-1: el catálogo es cambiable; si los ajustes guardan uno, se usa
            guardado = self._leer_ajustes().get("catalogo")
            self.ruta_catalogo = Path(guardado) if guardado else config.SALIDA_DIR / "catalog.db"
        self._classifier = classifier
        self._face_engine = face_engine
        self._dialogo_carpeta = dialogo_carpeta   # callable() -> str | None
        self._dialogo_archivo = dialogo_archivo   # callable() -> str | None
        self._lock = threading.Lock()
        self._tarea = self._tarea_nueva()
        self._dups = None            # caché {"fuente", "grupos"} del análisis en vivo
        self._manifest_cache = None  # (mtime, dict|None)
        self._bytes_cache = None     # (ts, total|None)
        self._window = None         # lo inyecta app.py (diálogos nativos); privado:
                            # pywebview introspecciona attrs públicos del js_api y
                            # tocar window.native revienta con recursión COM

    # --- infraestructura ------------------------------------------------------
    @staticmethod
    def _tarea_nueva():
        return {"activa": False, "tipo": "", "hecho": 0, "total": 0,
                "mensaje": "", "error": None, "resultado": None, "cancelar": False}

    def _cat(self) -> Catalog:
        cat = Catalog(self.ruta_catalogo)
        cat.con.execute("PRAGMA busy_timeout = 15000")
        return cat

    def _ruta_manifiesto(self) -> Path:
        return self.salida / MANIFESTO_NOMBRE

    def _ruta_ajustes(self) -> Path:
        return self.salida / "gui_settings.json"

    def _dir_thumbs(self) -> Path:
        return self.salida / "thumbs"

    def _lanzar(self, tipo: str, fn, mensaje: str = "") -> dict:
        """Ejecuta `fn(reportar, cancelar)` en hilo; una tarea a la vez."""
        with self._lock:
            if self._tarea["activa"]:
                return {"ok": False, "mensaje": "Ya hay una tarea en curso; espera a que termine."}
            self._tarea = self._tarea_nueva()
            self._tarea.update(tipo=tipo, mensaje=mensaje, activa=True)

        def reportar(hecho, total, msg=None):
            with self._lock:
                self._tarea["hecho"], self._tarea["total"] = int(hecho), int(total)
                if msg:
                    self._tarea["mensaje"] = str(msg)

        def cancelar() -> bool:
            with self._lock:
                return bool(self._tarea["cancelar"])

        def wrap():
            try:
                resultado = fn(reportar, cancelar)
                with self._lock:
                    self._tarea["resultado"] = resultado
                    # NO llamar a cancelar() aquí: ya tiene el lock y no es reentrante
                    if not self._tarea["cancelar"]:
                        self._tarea["mensaje"] = "Completado"
            except Exception as exc:  # la UI muestra el error con honestidad
                with self._lock:
                    self._tarea["error"] = f"{type(exc).__name__}: {exc}"
            finally:
                with self._lock:
                    self._tarea["activa"] = False

        threading.Thread(target=wrap, daemon=True, name=f"tarea-{tipo}").start()
        return {"ok": True}

    # --- ajustes / preferencias ------------------------------------------------
    def _leer_ajustes(self) -> dict:
        try:
            data = json.loads(self._ruta_ajustes().read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _escribir_ajustes(self, **campos) -> None:
        data = self._leer_ajustes()
        data.update(campos)
        self.salida.mkdir(parents=True, exist_ok=True)
        self._ruta_ajustes().write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                        encoding="utf-8")

    def _ajustes_web(self) -> dict:
        data = self._leer_ajustes()
        return {
            "tema": TEMAS_WEB_INV.get(data.get("tema"), "aurora"),
            "modo": "claro" if data.get("modo") == "claro" else "oscuro",
            "ultima_carpeta": data.get("ultima_carpeta"),
            "etiquetas": data.get("etiquetas") or "",
        }

    def guardar_ajustes(self, tema, modo) -> dict:
        t = TEMAS_WEB.get(str(tema), "aurora")
        m = "claro" if str(modo) == "claro" else "oscuro"
        self._escribir_ajustes(tema=t, modo=m)
        return {"ok": True, "tema": tema if t == TEMAS_WEB.get(str(tema)) else "aurora", "modo": m}

    def usar_catalogo(self, ruta) -> dict:
        """Cambia el catálogo SQLite activo (D-1). La UI recarga después."""
        r = Path(str(ruta or "").strip())
        if not str(r):
            return {"ok": False, "mensaje": "Ruta de catálogo vacía."}
        with self._lock:
            if self._tarea["activa"]:
                return {"ok": False, "mensaje": "Espera a que termine la tarea en curso."}
            self.ruta_catalogo = r
        self._escribir_ajustes(catalogo=str(r))
        self._manifest_cache = None
        self._bytes_cache = None
        self._dups = None
        return {"ok": True, "ruta": str(r)}

    # --- estado ----------------------------------------------------------------
    def estado(self) -> dict:
        aj = self._ajustes_web()
        datos: dict = {"version": "3", "catalogo": str(self.ruta_catalogo),
                       "salida": str(self.salida), "tarea": self.progreso(),
                       "ajustes": aj, "modelos": self._estado_modelos(),
                       "manifest": self._estado_manifest(), "duplicados": 0,
                       "bytes_total": None}
        try:
            with self._cat() as cat:
                q = cat.con.execute
                datos["fotos"] = q("SELECT COUNT(*) n FROM files WHERE in_trash=0 AND is_video=0").fetchone()["n"]
                datos["videos"] = q("SELECT COUNT(*) n FROM files WHERE in_trash=0 AND is_video=1").fetchone()["n"]
                datos["papelera"] = q("SELECT COUNT(*) n FROM files WHERE in_trash=1").fetchone()["n"]
                datos["favoritos"] = q("SELECT COUNT(*) n FROM files WHERE in_trash=0 AND favorite=1").fetchone()["n"]
                datos["albumes"] = q("SELECT COUNT(*) n FROM albums").fetchone()["n"]
                datos["etiquetas"] = q("SELECT COUNT(*) n FROM tags").fetchone()["n"]
                datos["personas"] = q("SELECT COUNT(*) n FROM persons").fetchone()["n"]
        except sqlite3.Error:
            datos.update(fotos=0, videos=0, papelera=0, favoritos=0,
                         albumes=0, etiquetas=0, personas=0)
        dups = self._dups_estado()
        datos["duplicados"] = len(dups["grupos"]) if dups else 0
        datos["bytes_total"] = self._bytes_total()
        return datos

    def _estado_modelos(self) -> dict:
        def _hay(nombre):
            try:
                return bool(config.find_model(nombre))
            except Exception:
                return False
        return {"siglip2": _hay(config.SIGLIP2_ARCH), "buffalo": _hay(config.BUFFALO_L)}

    def _manifest(self):
        ruta = self._ruta_manifiesto()
        try:
            mtime = ruta.stat().st_mtime
        except OSError:
            return None
        if self._manifest_cache and self._manifest_cache[0] == mtime:
            return self._manifest_cache[1]
        try:
            data = json.loads(ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        self._manifest_cache = (mtime, data if isinstance(data, dict) else None)
        return self._manifest_cache[1]

    def _estado_manifest(self):
        man = self._manifest()
        if man is None:
            return None
        return {"carpeta": man.get("folder"), "total": man.get("total"),
                "finished_at": man.get("finished_at"), "duration_s": man.get("duration_s")}

    def _bytes_total(self):
        ahora = time.time()
        if self._bytes_cache and ahora - self._bytes_cache[0] < 30:
            return self._bytes_cache[1]
        total = 0
        try:
            with self._cat() as cat:
                for r in cat.list_files(in_trash=False):
                    try:
                        total += Path(r["path"]).stat().st_size
                    except OSError:
                        pass
        except sqlite3.Error:
            total = None
        self._bytes_cache = (ahora, total)
        return total

    # --- diálogos nativos -------------------------------------------------------
    def elegir_carpeta(self) -> dict:
        fn = self._dialogo_carpeta
        if fn is None and self._window is not None:
            fn = lambda: self._window.create_file_dialog(  # noqa: E731
                _folder_dialog_type(), directory=self._ajustes_web().get("ultima_carpeta") or "")
        if fn is None:
            return {"ok": False, "mensaje": "Diálogo no disponible; escribe la ruta manualmente."}
        try:
            res = fn()
            if isinstance(res, (list, tuple)):
                res = res[0] if res else None
            return {"ok": True, "ruta": str(res) if res else None}
        except Exception as exc:
            return {"ok": False, "mensaje": f"{type(exc).__name__}: {exc}"}

    def elegir_catalogo(self) -> dict:
        fn = self._dialogo_archivo
        if fn is None and self._window is not None:
            fn = lambda: self._window.create_file_dialog(  # noqa: E731
                _open_dialog_type(), directory=str(self.ruta_catalogo.parent),
                file_types=("Catálogo SQLite (*.db)", "Todos los archivos (*.*)"))
        if fn is None:
            return {"ok": False, "mensaje": "Diálogo no disponible."}
        try:
            res = fn()
            if isinstance(res, (list, tuple)):
                res = res[0] if res else None
            return {"ok": True, "ruta": str(res) if res else None}
        except Exception as exc:
            return {"ok": False, "mensaje": f"{type(exc).__name__}: {exc}"}

    # --- indexado ----------------------------------------------------------------
    def indexar(self, carpeta, etiquetas="", exportar=False) -> dict:
        carp = Path(str(carpeta or "").strip().strip('"'))
        if not carp.is_dir():
            return {"ok": False, "mensaje": f"La carpeta no existe: {carp}"}
        labels = [s.strip() for s in str(etiquetas or "").split(",") if s.strip()]
        exportar = bool(exportar)
        ts = time.strftime("%Y%m%d_%H%M%S")
        outdir = self.salida / f"organizado_{ts}"
        manifiesto = self._ruta_manifiesto()

        def fn(reportar, cancelar):
            classifier = self._classifier
            face_engine = self._face_engine
            if classifier is None and not self._estado_modelos()["siglip2"]:
                classifier = _SinPesos()
            if face_engine is None and not self._estado_modelos()["buffalo"]:
                face_engine = _SinPesos()
            with self._cat() as cat:
                pipe = Pipeline(cat, classifier=classifier, face_engine=face_engine, labels=labels)
                def prog(hecho, total):
                    reportar(hecho, total, f"{hecho} de {total} archivos")
                    return not cancelar()
                man = pipe.run(carp, on_progress=prog, export=exportar,
                               output_dir=str(outdir) if exportar else None,
                               manifest_path=str(manifiesto))
            self._manifest_cache = None
            self._bytes_cache = None
            self._escribir_ajustes(ultima_carpeta=str(carp), etiquetas=", ".join(labels))
            return {"total": man.get("total"), "organizadas": man.get("organized"),
                    "revision": man.get("revision"), "grupos": man.get("duplicate_groups"),
                    "errores": man.get("errors"), "duracion_s": man.get("duration_s"),
                    "copias": str(outdir) if exportar else None}

        return self._lanzar("indexar", fn, "Preparando indexado…")

    def progreso(self) -> dict:
        with self._lock:
            t = dict(self._tarea)
        t.pop("cancelar", None)
        return t

    def cancelar(self) -> dict:
        """Marca la tarea en curso como cancelada (ORG-3/GUI-3)."""
        with self._lock:
            if not self._tarea["activa"]:
                return {"ok": False, "mensaje": "No hay ninguna tarea en curso."}
            self._tarea["cancelar"] = True
        return {"ok": True, "mensaje": "Cancelando…"}

    # --- listado / facetas --------------------------------------------------------
    def listar(self, filtros=None) -> dict:
        f = filtros or {}
        where, args = ["f.in_trash = ?"], [1 if f.get("papelera") else 0]
        q = str(f.get("q") or "").strip()
        if q:
            like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(f.path LIKE ? ESCAPE '\\' "
                         "OR EXISTS(SELECT 1 FROM file_tags ft2 JOIN tags t2 ON t2.id=ft2.tag_id "
                         "  WHERE ft2.file_id=f.id AND t2.name LIKE ? ESCAPE '\\') "
                         "OR EXISTS(SELECT 1 FROM analyses a2 WHERE a2.file_id=f.id "
                         "  AND (a2.category LIKE ? ESCAPE '\\' OR a2.top3 LIKE ? ESCAPE '\\')))")
            args += [like] * 4
        if f.get("categoria"):
            where.append("EXISTS(SELECT 1 FROM analyses a WHERE a.file_id=f.id AND a.category=?)")
            args.append(str(f["categoria"]))
        if f.get("etiqueta"):
            where.append("EXISTS(SELECT 1 FROM file_tags ft JOIN tags t ON t.id=ft.tag_id "
                         "WHERE ft.file_id=f.id AND t.name=?)")
            args.append(str(f["etiqueta"]))
        if f.get("album_id"):
            where.append("EXISTS(SELECT 1 FROM album_files af WHERE af.file_id=f.id AND af.album_id=?)")
            args.append(int(f["album_id"]))
        if f.get("persona_id"):
            where.append("EXISTS(SELECT 1 FROM face_links fl WHERE fl.file_id=f.id "
                         "AND fl.person_id=? AND fl.state!='rejected')")
            args.append(int(f["persona_id"]))
        if f.get("favorito"):
            where.append("f.favorite=1")
        if f.get("video"):
            where.append("f.is_video=1")
        orden = _ORDENES.get(str(f.get("orden")), _ORDENES["recientes"])
        if f.get("papelera"):
            orden = "f.trash_at DESC"
        limite = max(1, min(int(f.get("limite") or 240), 1000))
        offset = max(int(f.get("offset") or 0), 0)
        sql = (f"SELECT f.*, a.category, a.decision, a.reasons, a.top3, a.auto_tags, "
               f"a.quality, a.n_faces, a.analyzed_at FROM files f "
               f"LEFT JOIN analyses a ON a.file_id=f.id "
               f"WHERE {' AND '.join(where)} ORDER BY {orden} LIMIT ? OFFSET ?")
        count_sql = (f"SELECT COUNT(*) n FROM files f WHERE {' AND '.join(where)}")
        with self._cat() as cat:
            total = int(cat.con.execute(count_sql, args).fetchone()["n"])
            rows = cat.con.execute(sql, args + [limite, offset]).fetchall()
            items = [self._item(cat, r) for r in rows]
            self._anotar_lote(cat, items)
        return {"items": items, "total": total}

    def _item(self, cat: Catalog, r) -> dict:
        return {
            "id": int(r["id"]), "nombre": Path(r["path"]).name, "ruta": r["path"],
            "mtime": r["mtime"], "trash_at": r["trash_at"], "added_at": r["added_at"],
            "video": bool(r["is_video"]), "favorito": bool(r["favorite"]),
            "ancho": r["width"], "alto": r["height"],
            "categoria": r["category"] if "category" in r.keys() else None,
            "decision": r["decision"] if "decision" in r.keys() else None,
            "reasons": _json_lista(r["reasons"]) if "reasons" in r.keys() else [],
            "top3": _json_lista(r["top3"]) if "top3" in r.keys() else [],
            "auto_tags": _json_lista(r["auto_tags"]) if "auto_tags" in r.keys() else [],
            "n_caras": int(r["n_faces"] or 0) if "n_faces" in r.keys() else 0,
            "etiquetas": [], "personas": [], "albums": [], "dup": None,
        }

    def _anotar_lote(self, cat: Catalog, items: list) -> None:
        if not items:
            return
        ids = [it["id"] for it in items]
        ph = ",".join("?" * len(ids))
        for fila in cat.con.execute(
                f"SELECT ft.file_id, t.id, t.name, t.kind FROM file_tags ft "
                f"JOIN tags t ON t.id=ft.tag_id WHERE ft.file_id IN ({ph})", ids):
            for it in items:
                if it["id"] == fila["file_id"]:
                    it["etiquetas"].append({"id": fila["id"], "nombre": fila["name"], "tipo": fila["kind"]})
        for fila in cat.con.execute(
                f"SELECT fl.file_id, p.id AS pid, p.name AS pname FROM face_links fl "
                f"LEFT JOIN persons p ON p.id=fl.person_id "
                f"WHERE fl.file_id IN ({ph}) AND fl.state!='rejected'", ids):
            for it in items:
                if it["id"] == fila["file_id"] and fila["pid"] is not None:
                    it["personas"].append({"id": fila["pid"], "nombre": fila["pname"] or f"Persona {fila['pid']}"})
        for fila in cat.con.execute(
                f"SELECT af.file_id, af.album_id, a.name FROM album_files af "
                f"JOIN albums a ON a.id=af.album_id WHERE af.file_id IN ({ph})", ids):
            for it in items:
                if it["id"] == fila["file_id"]:
                    it["albums"].append({"id": fila["album_id"], "nombre": fila["name"]})
        dups = self._dups_estado()
        if dups:
            mapa = {m["file_id"]: g for g in dups["grupos"] for m in g["miembros"] if m.get("file_id")}
            for it in items:
                g = mapa.get(it["id"])
                if g is not None:
                    it["dup"] = {"grupo": g["grupo"],
                                 "mejor": any(m.get("file_id") == it["id"] and m.get("mejor")
                                              for m in g["miembros"])}

    def facetas(self) -> dict:
        out = {"categorias": [], "etiquetas": [], "personas": []}
        with self._cat() as cat:
            for r in cat.con.execute(
                    "SELECT a.category c, COUNT(*) n FROM analyses a JOIN files f ON f.id=a.file_id "
                    "WHERE f.in_trash=0 AND a.category IS NOT NULL "
                    "GROUP BY a.category ORDER BY n DESC, c COLLATE NOCASE LIMIT 12"):
                out["categorias"].append({"nombre": r["c"], "n": int(r["n"])})
            for r in cat.con.execute(
                    "SELECT t.id, t.name, t.kind, COUNT(f.id) n FROM tags t "
                    "LEFT JOIN file_tags ft ON ft.tag_id=t.id "
                    "LEFT JOIN files f ON f.id=ft.file_id AND f.in_trash=0 "
                    "GROUP BY t.id ORDER BY n DESC, t.name COLLATE NOCASE LIMIT 12"):
                out["etiquetas"].append({"id": int(r["id"]), "nombre": r["name"],
                                         "tipo": r["kind"], "n": int(r["n"])})
            out["personas"] = self.personas_lista()
        return out

    # --- detalle / miniaturas ------------------------------------------------------
    def detalle(self, file_id: int) -> dict:
        fid = int(file_id)
        with self._cat() as cat:
            r = cat.con.execute(
                "SELECT f.*, a.category, a.decision, a.reasons, a.top3, a.auto_tags, "
                "a.quality, a.n_faces, a.analyzed_at FROM files f "
                "LEFT JOIN analyses a ON a.file_id=f.id WHERE f.id=?", (fid,)).fetchone()
            if r is None:
                return {"ok": False, "mensaje": "Ese archivo ya no está en el catálogo."}
            item = self._item(cat, r)
            self._anotar_lote(cat, [item])
            caras = []
            for l in cat.links_for_file(fid):
                nombre_persona = None
                if l["person_id"] is not None:
                    fila = cat.con.execute("SELECT name FROM persons WHERE id=?",
                                           (l["person_id"],)).fetchone()
                    nombre_persona = (fila["name"] if fila and fila["name"]
                                      else f"Persona {l['person_id']}")
                caras.append({"link_id": int(l["id"]), "bbox": json.loads(l["bbox"]),
                              "state": l["state"], "persona_id": l["person_id"],
                              "persona": nombre_persona})
            try:
                tamano = Path(r["path"]).stat().st_size
            except OSError:
                tamano = None
            grande = thumbs.data_uri(r["path"], fid, r["mtime"], 1280, self._dir_thumbs(),
                                     es_video=bool(r["is_video"]))
            similar = self._similares(cat, fid)
            quality = json.loads(r["quality"]) if r["quality"] else {}
        return {"ok": True, "item": item, "grande": grande, "caras": caras,
                "similar": similar, "tamano_bytes": tamano, "quality": quality}

    def _similares(self, cat: Catalog, fid: int, k: int = 6) -> list:
        emb = cat.get_embedding(fid, "clip")
        if emb is None:
            return []
        filas = cat.con.execute(
            "SELECT e.file_id, e.blob FROM embeddings e JOIN files f ON f.id=e.file_id "
            "WHERE e.kind='clip' AND f.in_trash=0 AND e.file_id != ?", (fid,)).fetchall()
        puntuados = []
        for fila in filas:
            vec = np.frombuffer(fila["blob"], dtype=np.float32)
            if vec.shape == emb.shape:
                puntuados.append((float(np.dot(emb, vec)), int(fila["file_id"])))
        puntuados.sort(reverse=True)
        out = []
        for _sim, otro in puntuados[:k]:
            row = cat.get_file(otro)
            if row is not None:
                out.append({"id": otro, "nombre": Path(row["path"]).name})
        return out

    def miniaturas(self, ids, tam=320) -> dict:
        out: dict = {}
        ids = [int(i) for i in (ids or [])][:200]
        if not ids:
            return out
        ph = ",".join("?" * len(ids))
        with self._cat() as cat:
            filas = {int(r["id"]): r for r in cat.con.execute(
                f"SELECT * FROM files WHERE id IN ({ph})", ids)}
        for i in ids:
            r = filas.get(i)
            if r is None:
                out[str(i)] = None
                continue
            out[str(i)] = thumbs.data_uri(r["path"], i, r["mtime"], int(tam),
                                          self._dir_thumbs(), es_video=bool(r["is_video"]))
        return out

    # --- acciones sobre archivos ----------------------------------------------------
    def favorito(self, ids, valor) -> dict:
        n = 0
        with self._cat() as cat:
            for fid in ids:
                cat.set_favorite(int(fid), bool(valor))
                n += 1
        return {"ok": True, "n": n}

    def papelera(self, ids) -> dict:
        n = 0
        with self._cat() as cat:
            for fid in ids:
                cat.trash_file(int(fid))
                n += 1
        return {"ok": True, "n": n, "mensaje": f"{n} archivo(s) en la papelera (recuperables 30 días)."}

    def restaurar(self, ids) -> dict:
        n = 0
        with self._cat() as cat:
            for fid in ids:
                cat.restore_file(int(fid))
                n += 1
        return {"ok": True, "n": n}

    def vaciar_papelera(self) -> dict:
        with self._cat() as cat:
            ids = cat.purge_trashed()
        self._bytes_cache = None
        return {"ok": True, "n": len(ids),
                "mensaje": f"{len(ids)} archivo(s) retirados del catálogo. Los originales en disco no se tocaron."}

    def deshacer(self) -> dict:
        with self._cat() as cat:
            corr = cat.undo_last()
            if corr is None:
                return {"ok": False, "mensaje": "No hay correcciones que deshacer."}
            payload = corr.get("payload") or {}
            cambios = payload.get("cambios", [])
            kind = corr.get("kind")
            if kind in ("face_assign", "face_reject"):
                for c in cambios:
                    cat.set_link_person(c["link_id"], c["prev_person_id"], c["prev_state"])
                msg = "Corrección facial deshecha."
            elif kind == "tag_batch":
                for c in cambios:
                    if c.get("prev"):
                        cat.tag_file(c["file_id"], c["tag_id"])
                    else:
                        cat.untag_file(c["file_id"], c["tag_id"])
                msg = f"Cambio de etiquetas «{payload.get('etiqueta', '')}» deshecho."
            else:
                return {"ok": False, "mensaje": f"Corrección no reconocida ({kind})."}
        return {"ok": True, "mensaje": msg}

    # --- etiquetas (ETQ) ---------------------------------------------------------------
    def etiquetas_lista(self) -> list:
        with self._cat() as cat:
            return [{"id": int(r["id"]), "nombre": r["name"], "tipo": r["kind"], "n": int(r["n"])}
                    for r in cat.con.execute(
                        "SELECT t.id, t.name, t.kind, COUNT(f.id) n FROM tags t "
                        "LEFT JOIN file_tags ft ON ft.tag_id=t.id "
                        "LEFT JOIN files f ON f.id=ft.file_id AND f.in_trash=0 "
                        "GROUP BY t.id ORDER BY n DESC, t.name COLLATE NOCASE")]

    def etiqueta_crear(self, nombre) -> dict:
        nombre = str(nombre or "").strip()
        if not nombre:
            return {"ok": False, "mensaje": "El nombre de la etiqueta está vacío."}
        with self._cat() as cat:
            tid = cat.get_or_create_tag(nombre, kind="manual")
        return {"ok": True, "id": tid, "nombre": nombre}

    def etiquetar(self, ids, etiqueta, quitar=False) -> dict:
        nombre = str(etiqueta or "").strip()
        ids = [int(i) for i in (ids or [])]
        if not nombre:
            return {"ok": False, "mensaje": "Indica una etiqueta."}
        if not ids:
            return {"ok": False, "mensaje": "No hay archivos seleccionados."}
        with self._cat() as cat:
            tag_id = cat.get_or_create_tag(nombre, kind="manual")
            cambios = []
            for fid in ids:
                prev = cat.con.execute("SELECT 1 FROM file_tags WHERE file_id=? AND tag_id=?",
                                       (fid, tag_id)).fetchone() is not None
                if quitar and prev:
                    cat.untag_file(fid, tag_id)
                    cambios.append({"file_id": fid, "tag_id": tag_id, "prev": True})
                elif not quitar and not prev:
                    cat.tag_file(fid, tag_id)
                    cambios.append({"file_id": fid, "tag_id": tag_id, "prev": False})
            if cambios:
                cat.record_correction("tag_batch",
                                      payload={"cambios": cambios, "etiqueta": nombre,
                                               "quitar": bool(quitar)})
        return {"ok": True, "n": len(cambios), "tag": nombre,
                "mensaje": (f"Etiqueta «{nombre}» quitada de {len(cambios)} archivo(s)."
                            if quitar else f"Etiqueta «{nombre}» añadida a {len(cambios)} archivo(s).")}

    # --- álbumes (ALB) -------------------------------------------------------------------
    def albums_lista(self) -> list:
        with self._cat() as cat:
            filas = cat.con.execute(
                "SELECT a.id, a.name, a.cover_file_id, COUNT(DISTINCT f.id) n, "
                "(SELECT af2.file_id FROM album_files af2 JOIN files f2 ON f2.id=af2.file_id "
                " WHERE af2.album_id=a.id AND f2.in_trash=0 ORDER BY af2.file_id LIMIT 1) AS primera "
                "FROM albums a LEFT JOIN album_files af ON af.album_id=a.id "
                "LEFT JOIN files f ON f.id=af.file_id AND f.in_trash=0 "
                "GROUP BY a.id ORDER BY a.name COLLATE NOCASE").fetchall()
        return [{"id": int(r["id"]), "nombre": r["name"], "n": int(r["n"]),
                 "portada_id": r["cover_file_id"] or r["primera"]} for r in filas]

    def album_crear(self, nombre) -> dict:
        nombre = str(nombre or "").strip()
        if not nombre:
            return {"ok": False, "mensaje": "El nombre del álbum está vacío."}
        try:
            with self._cat() as cat:
                aid = cat.create_album(nombre)
        except sqlite3.IntegrityError:
            return {"ok": False, "mensaje": f"Ya existe un álbum llamado «{nombre}»."}
        return {"ok": True, "id": aid, "nombre": nombre}

    def album_renombrar(self, album_id, nombre) -> dict:
        nombre = str(nombre or "").strip()
        if not nombre:
            return {"ok": False, "mensaje": "El nombre del álbum está vacío."}
        with self._cat() as cat:
            try:
                cat.rename_album(int(album_id), nombre)
            except sqlite3.IntegrityError:
                return {"ok": False, "mensaje": f"Ya existe un álbum llamado «{nombre}»."}
        return {"ok": True}

    def album_borrar(self, album_id) -> dict:
        with self._cat() as cat:
            cat.delete_album(int(album_id))
        return {"ok": True, "mensaje": "Álbum disuelto; las fotos no se tocaron."}

    def album_anadir(self, ids, album_id) -> dict:
        n = 0
        with self._cat() as cat:
            for fid in ids:
                cat.add_to_album(int(album_id), int(fid))
                n += 1
        return {"ok": True, "n": n}

    def album_quitar(self, ids, album_id) -> dict:
        with self._cat() as cat:
            for fid in ids:
                cat.remove_from_album(int(album_id), int(fid))
        return {"ok": True}

    def album_portada(self, album_id, file_id) -> dict:
        with self._cat() as cat:
            cat.set_album_cover(int(album_id), int(file_id))
        return {"ok": True}

    # --- personas / rostros (FAC) ----------------------------------------------------------
    def personas_lista(self) -> list:
        with self._cat() as cat:
            filas = cat.con.execute(
                "SELECT p.id, p.name, COUNT(fl.id) n, "
                "(SELECT fl2.file_id FROM face_links fl2 WHERE fl2.person_id=p.id "
                " AND fl2.state!='rejected' ORDER BY fl2.id LIMIT 1) AS portada "
                "FROM persons p LEFT JOIN face_links fl ON fl.person_id=p.id "
                "AND fl.state!='rejected' GROUP BY p.id ORDER BY p.id").fetchall()
        return [{"id": int(r["id"]), "nombre": r["name"] or f"Persona {r['id']}",
                 "anonyma": r["name"] is None, "n": int(r["n"]), "portada_id": r["portada"]}
                for r in filas]

    def persona_crear(self, nombre) -> dict:
        nombre = str(nombre or "").strip() or None
        with self._cat() as cat:
            if nombre:
                existente = cat.get_person_by_name(nombre)
                if existente:
                    return {"ok": True, "id": int(existente["id"]), "nombre": nombre}
            pid = cat.create_person(nombre)
        return {"ok": True, "id": pid, "nombre": nombre or f"Persona {pid}"}

    def persona_renombrar(self, person_id, nombre) -> dict:
        nombre = str(nombre or "").strip()
        if not nombre:
            return {"ok": False, "mensaje": "El nombre está vacío."}
        with self._cat() as cat:
            cat.rename_person(int(person_id), nombre)
        return {"ok": True}

    def persona_borrar(self, person_id) -> dict:
        with self._cat() as cat:
            cat.delete_person(int(person_id))
        return {"ok": True, "mensaje": "Persona eliminada; sus rostros quedaron sin asignar."}

    def agrupar_rostros(self) -> dict:
        def fn(reportar, cancelar):
            reportar(0, 1, "Agrupando rostros detectados…")
            with self._cat() as cat:
                personas = FaceGallery(cat, engine=self._face_engine).cluster()
            return {"personas": len(personas)}
        return self._lanzar("agrupar", fn, "Agrupando rostros…")

    def caras_asociar(self, ids, person_id) -> dict:
        ids = [int(i) for i in (ids or [])]
        pid = int(person_id)
        if not ids:
            return {"ok": False, "mensaje": "Selecciona primero fotos."}

        def fn(reportar, cancelar):
            with self._cat() as cat:
                gal = FaceGallery(cat, engine=self._face_engine)
                cambios = gal.assign_to_person(
                    ids, pid, progress=lambda h, t: reportar(h, t, f"{h} de {t} fotos"),
                    cancel=cancelar)
            return {"cambios": len(cambios)}
        return self._lanzar("caras", fn, "Asociando rostros…")

    def caras_crear_y_asociar(self, ids, nombre) -> dict:
        ids = [int(i) for i in (ids or [])]
        nombre = str(nombre or "").strip()
        if not ids or not nombre:
            return {"ok": False, "mensaje": "Selecciona fotos e indica un nombre."}

        def fn(reportar, cancelar):
            with self._cat() as cat:
                persona = cat.get_person_by_name(nombre)
                pid = int(persona["id"]) if persona else cat.create_person(nombre)
                gal = FaceGallery(cat, engine=self._face_engine)
                cambios = gal.assign_to_person(
                    ids, pid, progress=lambda h, t: reportar(h, t, f"{h} de {t} fotos"),
                    cancel=cancelar)
            return {"cambios": len(cambios), "person_id": pid}
        return self._lanzar("caras", fn, f"Creando «{nombre}» y asociando rostros…")

    def caras_rechazar(self, ids, person_id) -> dict:
        ids = [int(i) for i in (ids or [])]
        pid = int(person_id)
        if not ids:
            return {"ok": False, "mensaje": "Selecciona primero fotos."}

        def fn(reportar, cancelar):
            with self._cat() as cat:
                gal = FaceGallery(cat, engine=self._face_engine)
                cambios = gal.reject_from_person(
                    ids, pid, progress=lambda h, t: reportar(h, t, f"{h} de {t} fotos"),
                    cancel=cancelar)
            return {"cambios": len(cambios)}
        return self._lanzar("caras", fn, "Marcando rostros como «no pertenece»…")

    # --- duplicados (GAL-5 / DEC-2) ---------------------------------------------------------
    def _dups_estado(self):
        """Grupos de duplicados: del último manifest si existe, si no del
        análisis en vivo cacheado."""
        man = self._manifest()
        if man is not None:
            grupos: dict = {}
            for f in man.get("files", []):
                g = f.get("duplicate_group")
                if g is None:
                    continue
                score = (f.get("quality") or {}).get("score", 0.0)
                grupos.setdefault(g, []).append({
                    "file_id": f.get("file_id"), "path": f.get("path"),
                    "nombre": Path(f.get("path") or "").name,
                    "score": round(float(score or 0.0), 3),
                    "mejor": bool(f.get("is_best_of_group"))})
            if grupos:
                salida = [{"grupo": g, "miembros": m} for g, m in sorted(grupos.items())]
                for g in salida:
                    mejor = max(g["miembros"], key=lambda m: m["score"])
                    for m in g["miembros"]:
                        m["mejor"] = m is mejor
                return {"fuente": "manifest", "grupos": salida}
        return self._dups

    def duplicados(self) -> dict:
        estado = self._dups_estado()
        if estado is None:
            return {"fuente": None, "grupos": [],
                    "mensaje": "Aún no hay duplicados detectados. Ejecuta un indexado o analiza ahora."}
        return {"fuente": estado["fuente"], "grupos": estado["grupos"]}

    def duplicados_analizar(self) -> dict:
        def fn(reportar, cancelar):
            from ..engines import dedup  # import pesado, solo aquí
            with self._cat() as cat:
                pares = []
                for r in cat.list_files(in_trash=False):
                    if r["is_video"]:
                        continue
                    p = Path(r["path"])
                    if p.exists():
                        pares.append((int(r["id"]), p))
                reportar(0, len(pares), "Calculando hashes perceptuales…")
                if cancelar():
                    return {"grupos": 0}
                embs = {}
                for i, (fid, p) in enumerate(pares):
                    e = cat.get_embedding(fid, "clip")
                    if e is not None:
                        embs[str(p)] = e
                    if i % 25 == 0:
                        reportar(i, len(pares), "Preparando similitud…")
                        if cancelar():
                            return {"grupos": 0}
                rutas = [p for _, p in pares]
                grupos = dedup.find_duplicates(rutas, embeddings=embs or None)
                scores = {}
                for fid, _p in pares:
                    an = cat.get_analysis(fid)
                    scores[fid] = round(float(json.loads(an["quality"]).get("score", 0.0))
                                         if an and an["quality"] else 0.0, 3)
                salida = []
                for gi, g in enumerate(grupos):
                    miembros = []
                    for p in g:
                        row = cat.get_file_by_path(p)
                        if row is None:
                            continue
                        miembros.append({"file_id": int(row["id"]), "path": str(p),
                                         "nombre": p.name,
                                         "score": scores.get(int(row["id"]), 0.0)})
                    if len(miembros) >= 2:
                        mejor = max(miembros, key=lambda m: m["score"])
                        for m in miembros:
                            m["mejor"] = m is mejor
                        salida.append({"grupo": gi, "miembros": miembros})
            self._dups = {"fuente": "catalogo", "grupos": salida}
            return {"grupos": len(salida)}
        return self._lanzar("duplicados", fn, "Analizando duplicados…")

    # --- informe (ORG-4) --------------------------------------------------------------------
    def informe(self):
        man = self._manifest()
        if man is None:
            return None
        return build_informe(man).to_dict()

    # --- abrir en el sistema ----------------------------------------------------------------
    def abrir_archivo(self, ruta) -> dict:
        try:
            os.startfile(str(ruta))  # noqa: S606 — Windows
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "mensaje": f"No se pudo abrir: {exc}"}

    def mostrar_en_carpeta(self, ruta) -> dict:
        try:
            subprocess.Popen(["explorer", "/select,", str(ruta)])
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "mensaje": f"No se pudo abrir: {exc}"}

    def abrir_carpeta(self, ruta) -> dict:
        try:
            os.startfile(str(ruta))  # noqa: S606
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "mensaje": f"No se pudo abrir: {exc}"}


def _folder_dialog_type():
    import webview
    return getattr(getattr(webview, "FileDialog", None), "FOLDER",
                   getattr(webview, "FOLDER_DIALOG", 20))


def _open_dialog_type():
    import webview
    return getattr(getattr(webview, "FileDialog", None), "OPEN",
                   getattr(webview, "OPEN_DIALOG", 10))
