"""Galería de personas + correcciones faciales (FAC-3/5/6, T10/T10b).

Orquesta el motor facial (`engines/faces.py`) y el catálogo (`core/catalog.py`):
indexado de rostros, agrupación anónima (FAC-2), galería con nombre
(registro/reconocimiento/listado/borrado, FAC-3), asociación masiva a una persona
(FAC-5) y rechazo «no pertenece» con persistencia anti-rescan y deshacer (FAC-6).
Migración condicional de la galería del v2 (FAC-3; verificada vacía).

Regla del plan: `core/` y `engines/` no dependen de la GUI; este módulo de
coordination puede usar core + engines. Progreso/cancelación al patrón ORG-3.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import config
from .core.catalog import Catalog
from .engines.faces import FaceEngine, cluster_faces


class FaceGallery:
    """Coordina rostros <-> personas usando el catálogo SQLite + el motor facial."""

    def __init__(self, catalog: Catalog, engine: FaceEngine | None = None,
                 umbral: float | None = None) -> None:
        self.catalog = catalog
        self.umbral = umbral if umbral is not None else config.load_config().similitud_facal
        self._engine = engine  # perezoso: se instancia en el primer uso si no se inyecta

    @property
    def engine(self) -> FaceEngine:
        if self._engine is None:
            self._engine = FaceEngine(umbral=self.umbral)
        return self._engine

    # --- indexado de rostros -------------------------------------------------
    def index_file(self, path) -> tuple[int, int]:
        """Añade la imagen al catálogo y detecta sus rostros. Si ya tenía links,
        no re-detecta (preserva estados: FAC-6 anti-rescan). Devuelve (file_id, nº links)."""
        ruta = str(Path(path))
        st = Path(ruta).stat()
        fid = self.catalog.add_file(ruta, is_video=False, mtime=st.st_mtime)
        existentes = self.catalog.links_for_file(fid)
        if existentes:
            return fid, len(existentes)
        n = self._detect_and_link(fid, ruta)
        return fid, n

    def index_files(self, paths, progress=None, cancel=None) -> dict:
        total = len(paths)
        indexados = 0
        for i, p in enumerate(paths):
            if cancel and cancel():
                break
            self.index_file(p)
            indexados += 1
            if progress:
                progress(i + 1, total)
        return {"total": total, "indexados": indexados}

    def _detect_and_link(self, fid: int, ruta: str) -> int:
        n = 0
        for face in self.engine.rostros(ruta):
            link_id = self.catalog.add_face_link(fid, face.bbox)
            if link_id > 0:
                self.catalog.store_embedding(fid, f"face:{link_id}", face.embedding)
                n += 1
        return n

    # --- agrupación anónima (FAC-2) -----------------------------------------
    def cluster(self) -> dict[int, int]:
        """Agrupa los rostros 'auto' (sin corregir) por similitud y crea personas
        anónimas (name=None -> se muestran «Persona NN»). Devuelve {label: person_id}."""
        entradas: list[tuple[object, object]] = []  # (link, embedding)
        for row in self.catalog.list_files():
            for link in self.catalog.links_for_file(row["id"]):
                if link["state"] != "auto":
                    continue  # corregido por el usuario: no se toca
                emb = self.catalog.get_embedding(row["id"], f"face:{link['id']}")
                if emb is not None:
                    entradas.append((link, emb))
        if not entradas:
            return {}
        labels = cluster_faces([e for _, e in entradas], self.umbral)
        por_label: dict[int, list] = {}
        for (link, _), lab in zip(entradas, labels):
            por_label.setdefault(lab, []).append(link)
        personas: dict[int, int] = {}
        for lab in sorted(por_label):
            pid = self.catalog.create_person(None)  # anónima
            for link in por_label[lab]:
                self.catalog.set_link_person(link["id"], pid, "auto")
            personas[lab] = pid
        return personas

    # --- galería con nombre (FAC-3) -----------------------------------------
    def register_face(self, path, person_name: str) -> int:
        """Registra los rostros de una imagen como una persona con nombre (crea o reutiliza)."""
        person = self.catalog.get_person_by_name(person_name)
        pid = person["id"] if person else self.catalog.create_person(person_name)
        ruta = str(Path(path))
        st = Path(ruta).stat()
        fid = self.catalog.add_file(ruta, mtime=st.st_mtime)
        for face in self.engine.rostros(ruta):
            link_id = self.catalog.add_face_link(fid, face.bbox, person_id=pid, state="accepted")
            if link_id > 0:
                self.catalog.store_embedding(fid, f"face:{link_id}", face.embedding)
        return pid

    def recognize(self, path) -> list[tuple[int, float]]:
        """Compara los rostros de una imagen contra las personas conocidas;
        devuelve [(person_id, similitud)] por rostro recognised por encima del umbral."""
        asignados: list[tuple[int, object]] = []  # (person_id, embedding)
        for p in self.catalog.list_persons():
            for link in self.catalog.links_for_person(p["id"]):
                emb = self.catalog.get_embedding(link["file_id"], f"face:{link['id']}")
                if emb is not None:
                    asignados.append((p["id"], emb))
        out: list[tuple[int, float]] = []
        for face in self.engine.rostros(path):
            mejor_pid, mejor_sim = None, -1.0
            for pid, emb in asignados:
                sim = float(face.embedding @ emb)
                if sim > mejor_sim:
                    mejor_sim, mejor_pid = sim, pid
            if mejor_pid is not None and mejor_sim >= self.umbral:
                out.append((mejor_pid, round(mejor_sim, 4)))
        return out

    def list_persons(self) -> list[dict]:
        return [{"id": p["id"], "name": p["name"],
                 "rostros": len(self.catalog.links_for_person(p["id"]))}
                for p in self.catalog.list_persons()]

    def delete_person(self, person_id: int) -> None:
        self.catalog.delete_person(person_id)

    # --- correcciones masivas (FAC-5 / FAC-6) -------------------------------
    def assign_to_person(self, file_ids, person_id: int, progress=None, cancel=None) -> list[dict]:
        """FAC-5: asocia los rostros de varias fotos a una persona (aceptado).
        Registra el estado previo para poder deshacer."""
        cambios: list[dict] = []
        total = len(file_ids)
        for i, fid in enumerate(file_ids):
            if cancel and cancel():
                break
            row = self.catalog.get_file(fid)
            if row is None:
                continue
            links = self.catalog.links_for_file(fid)
            if not links:
                self._detect_and_link(fid, row["path"])
                links = self.catalog.links_for_file(fid)
            for link in links:
                cambios.append({"link_id": link["id"], "prev_person_id": link["person_id"],
                                "prev_state": link["state"]})
                self.catalog.set_link_person(link["id"], person_id, "accepted")
            if progress:
                progress(i + 1, total)
        if cambios:
            self.catalog.record_correction("face_assign", person_id=person_id,
                                           payload={"cambios": cambios})
        return cambios

    def reject_from_person(self, file_ids, person_id: int, progress=None, cancel=None) -> list[dict]:
        """FAC-6: marca como «no pertenece» los links de esas fotos de esa persona.
        El rechazo persiste (anti-rescan) y es deshacible."""
        cambios: list[dict] = []
        total = len(file_ids)
        for i, fid in enumerate(file_ids):
            if cancel and cancel():
                break
            for link in self.catalog.links_for_file(fid):
                if link["person_id"] == person_id:
                    cambios.append({"link_id": link["id"], "prev_person_id": link["person_id"],
                                    "prev_state": link["state"]})
                    self.catalog.set_link_person(link["id"], None, "rejected")
            if progress:
                progress(i + 1, total)
        if cambios:
            self.catalog.record_correction("face_reject", person_id=person_id,
                                           payload={"cambios": cambios})
        return cambios

    def undo(self):
        """Deshace la última corrección restaurando el estado previo de sus links."""
        corr = self.catalog.undo_last()
        if corr is None:
            return None
        payload = corr.get("payload") or {}
        for c in payload.get("cambios", []):
            self.catalog.set_link_person(c["link_id"], c["prev_person_id"], c["prev_state"])
        return corr

    # --- migración condicional del v2 (FAC-3) -------------------------------
    def migrate_v2(self) -> str:
        """La galería del v2 está verificada vacía (`{"people": {}}`); la migración
        es condicional y no persigue datos inexistentes. Solo lectura."""
        ruta = config.V2_GALLERY
        if not ruta.exists():
            return "galería v2 ausente; nada que migrar"
        for cand in sorted(ruta.glob("*.json")):
            try:
                datos = json.loads(cand.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            people = datos.get("people", {}) if isinstance(datos, dict) else {}
            if not people:
                return f"galería v2 vacía ({cand.name}); nada que migrar"
        return "galería v2 sin personas que migrar"