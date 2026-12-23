"""Mixin de acciones sobre archivos, papelera, etiquetas, álbumes y temáticas (Fase 7)."""
from __future__ import annotations

import os
import sqlite3
import time

_TEMATICA_EXPR = "CASE WHEN o.file_id IS NOT NULL THEN o.tematica ELSE a.category END"


class ApiOrganizacionMixin:
    """Favoritos, papelera, deshacer, etiquetas, álbumes y temáticas editables."""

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
        self._bytes_extra = {}
        self._dups = None
        self._sim_cache = None
        self._keeps = None
        self._keeps_hashes = None
        return {"ok": True, "n": len(ids),
                "mensaje": f"{len(ids)} archivo(s) retirados del catálogo. Los originales en disco no se tocaron."}

    def papelera_borrar(self, ids=None) -> dict:
        """Borrado PERMANENTE del disco (autorización explícita del usuario)."""
        ids = None if ids is None else [int(i) for i in ids]
        borrados: list[int] = []
        fallidos: list[dict] = []
        with self._cat() as cat:
            if ids is None:
                ids = [r["id"] for r in cat.list_trash()]
            for fid in ids:
                fila = cat.con.execute(
                    "SELECT id, path, in_trash FROM files WHERE id = ?", (fid,)).fetchone()
                if fila is None:
                    fallidos.append({"id": fid, "ruta": "", "motivo": "no_existe"})
                    continue
                if not fila["in_trash"]:
                    fallidos.append({"id": fid, "ruta": fila["path"],
                                     "motivo": "no_en_papelera"})
                    continue
                try:
                    os.remove(fila["path"])
                except FileNotFoundError:
                    pass
                except OSError as e:
                    fallidos.append({"id": fid, "ruta": fila["path"], "motivo": str(e)})
                    continue
                cat.purge_file(fid)
                borrados.append(fid)
        if borrados:
            self._bytes_cache = None
            self._bytes_extra = {}
            self._dups = None
            self._sim_cache = None
            self._keeps = None
            self._keeps_hashes = None
        if fallidos:
            msg = (f"{len(borrados)} archivo(s) borrado(s) permanentemente del disco; "
                   f"{len(fallidos)} con fallo (se conservan en la papelera).")
        else:
            msg = f"{len(borrados)} archivo(s) borrado(s) permanentemente del disco."
        return {"ok": True, "borrados": borrados, "fallidos": fallidos, "mensaje": msg}

    def deshacer(self) -> dict:
        with self._cat() as cat:
            row = cat.con.execute("SELECT kind FROM corrections ORDER BY id DESC LIMIT 1").fetchone()
            if row is None:
                return {"ok": False, "mensaje": "No hay correcciones que deshacer."}
            kind = row["kind"]
            if kind not in ("face_assign", "face_reject", "tag_batch", "person_merge", "tematica_override"):
                return {"ok": False, "mensaje": f"Corrección no reconocida ({kind})."}
            corr = cat.undo_last(kind)
            payload = corr.get("payload") or {}
            cambios = payload.get("cambios", [])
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
            elif kind == "tematica_override":
                for c in cambios:
                    cat.restore_file_tematica_override(
                        c["file_id"], bool(c.get("had_override")), c.get("prev_tematica"))
                msg = "Cambio de temática deshecho."
            else:
                origenes = payload.get("origenes")
                if not origenes:
                    origenes = [{"id": payload.get("origen_id"), "nombre": payload.get("origen_nombre")}]
                for o in origenes:
                    if o.get("id") is None:
                        continue
                    cat.con.execute("INSERT OR IGNORE INTO persons(id, name, created_at) VALUES(?,?,?)",
                                    (o["id"], o.get("nombre"), time.time()))
                cat.con.execute("UPDATE persons SET name=? WHERE id=?",
                                (payload.get("destino_nombre_anterior"), payload.get("destino_id")))
                for c in cambios:
                    cat.set_link_person(c["link_id"], c["prev_person_id"], c["prev_state"])
                cat.con.commit()
                msg = "Fusión de personas deshecha."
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

    # --- temáticas editables (Fase 5.3) -----------------------------------------------------
    def galeria_indice_tematicas(self, filtros=None) -> dict:
        """Índice de temáticas para el orden «Temática» (barra de salto rápido)."""
        f = dict(filtros or {})
        f.pop("papelera", None)
        where, args = self._construir_filtros_listar(f)
        with self._cat() as cat:
            customs = {r["name"] for r in cat.list_custom_tematicas()}
            filas = cat.con.execute(
                f"SELECT COALESCE(NULLIF(TRIM({_TEMATICA_EXPR}), ''), '') AS t, COUNT(*) n "
                f"FROM files f "
                f"LEFT JOIN analyses a ON a.file_id=f.id "
                f"LEFT JOIN file_tematica_override o ON o.file_id=f.id "
                f"WHERE {' AND '.join(where)} "
                f"GROUP BY t",
                args,
            ).fetchall()
        conteos: dict[str, int] = {r["t"]: int(r["n"]) for r in filas}
        nombres = sorted(
            {k for k in conteos if k} | customs,
            key=lambda s: s.casefold(),
        )
        out = [{"nombre": n, "n": conteos.get(n, 0), "custom": n in customs} for n in nombres]
        if conteos.get("", 0) > 0:
            out.append({"nombre": "", "n": conteos[""], "custom": False})
        return {"ok": True, "tematicas": out}

    def tematica_crear(self, nombre) -> dict:
        nombre = str(nombre or "").strip()
        if not nombre:
            return {"ok": False, "mensaje": "El nombre de la temática está vacío."}
        try:
            with self._cat() as cat:
                tid = cat.create_tematica(nombre)
        except sqlite3.IntegrityError:
            return {"ok": False, "mensaje": f"Ya existe una temática llamada «{nombre}»."}
        return {"ok": True, "id": tid, "nombre": nombre}

    def tematica_renombrar(self, nombre_actual, nombre_nuevo) -> dict:
        actual = str(nombre_actual or "").strip()
        nuevo = str(nombre_nuevo or "").strip()
        if not actual or not nuevo:
            return {"ok": False, "mensaje": "Indica el nombre actual y el nuevo nombre."}
        if actual == nuevo:
            return {"ok": True, "n": 0, "nombre": nuevo}
        try:
            with self._cat() as cat:
                n = cat.rename_tematica(actual, nuevo)
        except sqlite3.IntegrityError:
            return {"ok": False, "mensaje": f"Ya existe una temática llamada «{nuevo}»."}
        return {"ok": True, "n": n, "nombre": nuevo}

    def tematica_borrar(self, nombre) -> dict:
        nombre = str(nombre or "").strip()
        if not nombre:
            return {"ok": False, "mensaje": "No se puede borrar «Sin clasificar»."}
        with self._cat() as cat:
            n = cat.delete_tematica(nombre)
        return {"ok": True, "n": n, "mensaje": f"Temática «{nombre}» eliminada; los archivos pasaron a Sin clasificar."}

    def tematica_asignar(self, ids, nombre) -> dict:
        ids = [int(i) for i in (ids or [])]
        nombre = str(nombre or "").strip()
        if not ids:
            return {"ok": False, "mensaje": "No hay archivos seleccionados."}
        if not nombre:
            return {"ok": False, "mensaje": "El nombre de la temática está vacío."}
        with self._cat() as cat:
            cambios = cat.set_files_tematica(ids, nombre)
        return {"ok": True, "n": len(cambios), "nombre": nombre}

    def tematica_quitar(self, ids) -> dict:
        ids = [int(i) for i in (ids or [])]
        if not ids:
            return {"ok": False, "mensaje": "No hay archivos seleccionados."}
        with self._cat() as cat:
            cambios = cat.set_files_tematica(ids, None)
        return {"ok": True, "n": len(cambios)}

    # --- carpetas vinculadas / desvincular (sin tocar disco) -----------------
    def carpetas_vinculadas(self) -> dict:
        """Lista las carpetas vinculadas al catálogo con conteo de archivos."""
        with self._cat() as cat:
            carpetas = cat.list_linked_folders()
        return {"ok": True, "carpetas": carpetas}

    def carpeta_desvincular(self, ruta) -> dict:
        """Desvincula una carpeta del catálogo SQLite sin tocar ningún archivo
        del disco (const. #3)."""
        r = str(ruta or "").strip().strip('"').strip()
        if not r:
            return {"ok": False, "mensaje": "Indica la carpeta que deseas desvincular."}
        with self._lock:
            if self._tarea["activa"]:
                return {"ok": False, "mensaje": "Espera a que termine la tarea en curso."}
        with self._cat() as cat:
            res = cat.unlink_folder(r)
        self._bytes_cache = None
        self._bytes_extra = {}
        self._sim_cache = None
        self._keeps = None
        self._keeps_hashes = None
        n = int(res["eliminados"])
        msg = (
            f"Carpeta desvinculada: {n} archivo(s) retirados del catálogo. "
            "Tus fotos y vídeos originales en el disco no se tocaron."
            if n else
            "Carpeta desvinculada del catálogo. Ningún archivo del disco fue modificado."
        )
        return {"ok": True, "eliminados": n, "carpeta": res["carpeta"], "mensaje": msg}
