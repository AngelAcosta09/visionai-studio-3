"""Pipeline de organización (T14-T17; ORG).

Escanea una carpeta, analiza cada archivo (calidad + clasificación SigLIP 2 +
rostros buffalo_l), enruta (`organize`/`revision`), deduplica y persiste en el
catálogo + un manifest por corrida. El *resume* reutiliza el análisis de un
archivo cuyo hash no cambió (ORG-5/T16b).

Regla del plan: `core/` no importa `gui/`. Los originales JAMÁS se mueven,
renuevan ni borran (const. #3): la exportación física es OPCIONAL y solo COPIA
(D-1/ALB). Un archivo corrupto se enruta a `revision` sin abortar la corrida
(T15/ORG-6).
"""
from __future__ import annotations

import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .. import config
from ..engines import classify, dedup, faces as faces_mod, quality

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
VIDEO_EXTS = getattr(classify, "VIDEO_EXTS", {".mp4", ".mov", ".avi", ".mkv", ".webm"})


@dataclass
class FileResult:
    path: str
    hash: str
    is_video: bool
    decision: str                      # "organize" | "revision"
    reasons: list = field(default_factory=list)
    category: str | None = None
    top3: list = field(default_factory=list)
    auto_tags: list = field(default_factory=list)
    n_faces: int = 0
    face_labels: list = field(default_factory=list)
    quality: dict = field(default_factory=dict)
    file_id: int | None = None
    duplicate_group: int | None = None
    is_best_of_group: bool = False
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path, "hash": self.hash, "is_video": self.is_video,
            "decision": self.decision, "reasons": self.reasons, "category": self.category,
            "top3": [list(t) for t in self.top3], "auto_tags": self.auto_tags,
            "n_faces": self.n_faces, "face_labels": self.face_labels, "quality": self.quality,
            "file_id": self.file_id, "duplicate_group": self.duplicate_group,
            "is_best_of_group": self.is_best_of_group, "error": self.error,
        }


def _safe_name(name: str) -> str:
    limpio = "".join(c if c.isalnum() or c in " -_." else "_" for c in name).strip()
    return limpio or "sin-categoría"


class Pipeline:
    """Orquesta escaneo → análisis → enrutado → dedup → manifest (+ exportación opcional)."""

    def __init__(self, catalog, *, classifier=None, face_engine=None, labels=None,
                 margen_minimo=None, cfg=None):
        self.catalog = catalog
        self._classifier = classifier
        self._face_engine = face_engine
        self.labels = list(labels or [])
        self.cfg = cfg or config.load_config()
        self.margen_minimo = (margen_minimo if margen_minimo is not None
                              else self.cfg.confianza_ambiguedad)

    @property
    def classifier(self):
        if self._classifier is None:
            self._classifier = classify.Classifier.load()
        return self._classifier

    @property
    def face_engine(self):
        if self._face_engine is None:
            self._face_engine = faces_mod.FaceEngine()
        return self._face_engine

    # --- escaneo -------------------------------------------------------------
    def scan(self, folder, recursive=True):
        folder = Path(folder)
        exts = IMAGE_EXTS | VIDEO_EXTS
        it = folder.rglob("*") if recursive else folder.glob("*")
        return sorted(p for p in it if p.is_file() and p.suffix.lower() in exts)

    # --- enrutado de confianza (T14) ----------------------------------------
    def _route(self, top3, q):
        reasons = []
        if self.labels:  # solo penaliza la falta de clasificación si había etiquetas
            if not top3:
                reasons.append("sin clasificación disponible")
            elif top3[0][2] < self.margen_minimo:
                reasons.append(f"margen de confianza bajo ({top3[0][2]:.3f} < {self.margen_minimo:.3f})")
        if q.es_borrosa:
            reasons.append("imagen borrosa")
        if q.es_subexpuesta:
            reasons.append("subexpuesta")
        if q.es_sobreexpuesta:
            reasons.append("sobreexpuesta")
        if q.es_baja_resolucion:
            reasons.append("baja resolución")
        return ("revision" if reasons else "organize"), reasons

    @staticmethod
    def _quality_dict(q):
        return {
            "blur_varianza": q.blur_varianza, "brillo_medio": q.brillo_medio,
            "es_borrosa": q.es_borrosa, "es_subexpuesta": q.es_subexpuesta,
            "es_sobreexpuesta": q.es_sobreexpuesta, "es_baja_resolucion": q.es_baja_resolucion,
            "es_screenshot": q.es_screenshot, "score": q.score,
        }

    def _result_from_analysis(self, path, h, fid) -> FileResult:
        an = self.catalog.get_analysis(fid)
        q = json.loads(an["quality"]) if an["quality"] else {}
        return FileResult(
            path=str(path), hash=h, is_video=path.suffix.lower() in VIDEO_EXTS,
            decision=an["decision"], reasons=json.loads(an["reasons"] or "[]"),
            category=an["category"], top3=[tuple(t) for t in json.loads(an["top3"] or "[]")],
            auto_tags=json.loads(an["auto_tags"] or "[]"), n_faces=an["n_faces"] or 0,
            face_labels=json.loads(an["face_labels"] or "[]"), quality=q, file_id=fid)

    # --- análisis de un archivo ---------------------------------------------
    def process_file(self, path) -> FileResult:
        path = Path(path)
        h = classify.sha256_file(path)
        is_video = path.suffix.lower() in VIDEO_EXTS
        row = self.catalog.get_file_by_path(path)
        fid = int(row["id"]) if row else None
        # resume (ORG-5/T16b): mismo hash + análisis guardado -> reutilizar
        if fid is not None:
            an = self.catalog.get_analysis(fid)
            if an is not None and an["hash"] == h:
                return self._result_from_analysis(path, h, fid)
        # calidad (T12); corrupto -> revision sin abortar (T15/ORG-6)
        try:
            q = quality.analyze(path)
        except Exception as exc:
            return self._persist(path, h, is_video, decision="revision",
                                 reasons=[f"archivo ilegible/corrupto ({type(exc).__name__})"],
                                 error=str(exc))
        # clasificación SigLIP 2 (CLS-1) + etiquetas automáticas (ETQ-1)
        category, top3, auto_tags = None, [], []
        if self.labels:
            try:
                res = self.classifier.zero_shot([path], self.labels, top_k=3)[0]
                top3 = [(l, s, m) for (l, s, m) in res.top]
                category = top3[0][0] if top3 else None
                auto_tags = classify.auto_tags(res, k=3)
            except Exception:
                pass
        # rostros buffalo_l (FAC-1/2) — solo imágenes
        n_faces, face_labels = 0, []
        if not is_video:
            try:
                rs = self.face_engine.rostros(path)
                n_faces = len(rs)
                if rs:
                    face_labels = faces_mod.cluster_faces(
                        [f.embedding for f in rs], self.cfg.similitud_facal)
            except Exception:
                pass
        decision, reasons = self._route(top3, q)
        return self._persist(path, h, is_video, decision=decision, reasons=reasons,
                             category=category, top3=top3, auto_tags=auto_tags,
                             n_faces=n_faces, face_labels=face_labels, quality=q)

    def _persist(self, path, h, is_video, *, decision, reasons, category=None, top3=None,
                 auto_tags=None, n_faces=0, face_labels=None, quality=None,
                 error=None) -> FileResult:
        path = Path(path)
        stat = path.stat()
        qd = self._quality_dict(quality) if quality is not None else {}
        fid = self.catalog.add_file(path, is_video=is_video,
                                    width=quality.ancho if quality is not None else None,
                                    height=quality.alto if quality is not None else None,
                                    mtime=stat.st_mtime, hash=h)
        # embedding para el coseno de dedup (NFR-1)
        try:
            emb = np.asarray(self.classifier.embed_media(path), dtype=np.float32).reshape(-1)
            self.catalog.store_embedding(fid, "clip", emb)
        except Exception:
            pass
        self.catalog.store_analysis(fid, hash=h, category=category, top3=top3 or [],
                                    auto_tags=auto_tags or [], decision=decision,
                                    reasons=reasons, quality=qd, n_faces=n_faces,
                                    face_labels=face_labels or [])
        return FileResult(path=str(path), hash=h, is_video=is_video, decision=decision,
                          reasons=reasons, category=category, top3=top3 or [],
                          auto_tags=auto_tags or [], n_faces=n_faces,
                          face_labels=face_labels or [], quality=qd, file_id=fid, error=error)

    # --- dedup sobre el lote (DEC-2) ----------------------------------------
    def _dedup(self, results):
        imgs = [r for r in results if not r.is_video and r.error is None]
        if len(imgs) < 2:
            return
        paths = [Path(r.path) for r in imgs]
        embs = {}
        for r in imgs:
            if r.file_id is not None:
                e = self.catalog.get_embedding(r.file_id, "clip")
                if e is not None:
                    embs[str(r.path)] = e
        grupos = dedup.find_duplicates(paths, embeddings=embs or None)
        for gi, g in enumerate(grupos):
            gset = {str(p) for p in g}
            members = [r for r in imgs if str(r.path) in gset]
            best = max(members, key=lambda r: r.quality.get("score", 0.0))  # DEC-2/GAL-5
            for r in members:
                r.duplicate_group = gi
                r.is_best_of_group = (r is best)

    # --- manifest + exportación ---------------------------------------------
    def _build_manifest(self, folder, results, started, finished) -> dict:
        return {
            "version": 1,
            "folder": str(folder),
            "started_at": started, "finished_at": finished,
            "duration_s": round(finished - started, 3),
            "total": len(results),
            "organized": sum(1 for r in results if r.decision == "organize"),
            "revision": sum(1 for r in results if r.decision == "revision"),
            "duplicate_groups": len({r.duplicate_group for r in results
                                     if r.duplicate_group is not None}),
            "errors": sum(1 for r in results if r.error is not None),
            "files": [r.to_dict() for r in results],
        }

    def _export(self, results, output_dir: Path):
        # D-1/ALB: exportación física OPCIONAL = SOLO copia; nunca mueve/borra (const. #3)
        for r in results:
            if r.error is not None:
                continue
            src = Path(r.path)
            if r.decision == "revision":
                destino = output_dir / "revision"
            else:
                destino = output_dir / _safe_name(r.category or "sin-categoría")
            destino.mkdir(parents=True, exist_ok=True)
            tgt = destino / src.name
            if not tgt.exists() or tgt.stat().st_size != src.stat().st_size:
                shutil.copy2(src, tgt)

    def run(self, folder, *, on_progress=None, export=False, output_dir=None,
            manifest_path=None) -> dict:
        folder = Path(folder)
        started = time.time()
        paths = self.scan(folder)
        results: list[FileResult] = []
        for i, p in enumerate(paths):
            try:
                results.append(self.process_file(p))
            except Exception as exc:  # un archivo nunca aborta la corrida
                results.append(FileResult(path=str(p), hash="", is_video=p.suffix.lower() in VIDEO_EXTS,
                                          decision="revision",
                                          reasons=[f"error interno ({type(exc).__name__})"], error=str(exc)))
            if on_progress is not None and not on_progress(i + 1, len(paths)):
                break  # cancelación (ORG-3)
        self._dedup(results)
        manifest = self._build_manifest(folder, results, started, time.time())
        if manifest_path:
            Path(manifest_path).write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                           encoding="utf-8")
        if export and output_dir:
            self._export(results, Path(output_dir))
        return manifest