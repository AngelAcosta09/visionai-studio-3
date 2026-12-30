"""Pipeline de organización (T14-T17; ORG).

Escanea una carpeta, analiza cada archivo (calidad + clasificación SigLIP 2 +
rostros buffalo_l), enruta (`organize`/`revision`), deduplica y persiste en el
catálogo + un manifest por corrida. El *resume* reutiliza el análisis de un
archivo que no cambió (ORG-5/T16b): primero por mtime+tamaño+análisis (sin
releer el fichero) y, si hace falta, por hash.

Rendimiento (R-velocidad, dic 2026):
- Indexado concurrente con `workers` hilos (un catálogo SQLite por worker, WAL).
- En modo serial se prepara cada análisis sin bloqueo y se guarda en lotes de
  hasta 32; la transacción es corta y la cancelación conserva lo ya procesado.
- Los vídeos NO pasan por la calidad de imagen (PIL no decodifica vídeo): solo
  dimensiones vía OpenCV; un contenedor ilegible va a `revision` con motivo
  honesto en vez del falso «UnidentifiedImageError».
- El phash del dedup se cachea en el catálogo (kind='phash') y se calcula en
  paralelo: las corridas siguientes y el análisis bajo demanda no lo repiten.

Regla del plan: `core/` no importa `gui/`. Los originales JAMÁS se mueven,
renombran ni borran (const. #3): la exportación física es OPCIONAL y solo COPIA
(D-1/ALB). Un archivo corrupto se enruta a `revision` sin abortar la corrida
(T15/ORG-6). Cancelación (ORG-3): `cancelar()` o un `on_progress` que devuelva
falsy detienen la corrida; el manifest solo se escribe si terminó entera.
"""
from __future__ import annotations

import gc
import json
import logging
import shutil
import threading
import time
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .. import config
from ..engines import classify, dedup, faces as faces_mod, quality, visual_embed
from ..engines.work_queue import Cancelada, completar

_log = logging.getLogger(__name__)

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
    duplicate_type: str | None = None
    is_best_of_group: bool = False
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path, "hash": self.hash, "is_video": self.is_video,
            "decision": self.decision, "reasons": self.reasons, "category": self.category,
            "top3": [list(t) for t in self.top3], "auto_tags": self.auto_tags,
            "n_faces": self.n_faces, "face_labels": self.face_labels, "quality": self.quality,
            "file_id": self.file_id, "duplicate_group": self.duplicate_group,
            "duplicate_type": self.duplicate_type,
            "is_best_of_group": self.is_best_of_group, "error": self.error,
        }


def _safe_name(name: str) -> str:
    limpio = "".join(c if c.isalnum() or c in " -_." else "_" for c in name).strip()
    return limpio or "sin-categoría"


def _video_dims(path: Path):
    """(ancho, alto, duración en segundos) de un vídeo;
    (None, None, None) si no se puede abrir.

    Lee primero las cabeceras con PyAV en proceso (~3-15 ms sin levantar el
    decodificador completo de OpenCV) y cae a `cv2.VideoCapture` si PyAV no
    está disponible o falla.
    """
    try:
        import av  # type: ignore
        with av.open(str(path), options={"probesize": "200000", "analyzeduration": "200000"}) as ic:
            if ic.streams.video:
                vs = ic.streams.video[0]
                w = int(vs.codec_context.width or 0)
                h = int(vs.codec_context.height or 0)
                if w > 0 and h > 0:
                    dur = None
                    if ic.duration and ic.duration > 0:
                        dur = float(ic.duration) / 1_000_000.0
                    elif vs.duration and vs.time_base:
                        dur = float(vs.duration * vs.time_base)
                    return w, h, dur
    except Exception:
        pass
    try:
        import cv2  # diferido: solo vídeos
        cap = cv2.VideoCapture(str(path))
        try:
            if not cap.isOpened():
                return None, None, None
            w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            if w <= 0 or h <= 0:
                return None, None, None
            # duración = fotogramas / fps (algunos contenedores no reportan fps)
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
            n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            dur = (n / fps) if (n > 0 and fps > 0) else None
            return w, h, dur
        finally:
            cap.release()
    except Exception:
        return None, None, None


def _analisis_obsoleto(an, is_video: bool, tiene_labels: bool = False) -> bool:
    """Análisis heredado de una versión anterior que hay que rehacer.

    - Los vídeos indexados con el bug de calidad (PIL sobre bytes de vídeo)
      quedaron marcados «archivo ilegible/corrupto»; con el arreglo, merecen
      un re-análisis real la próxima corrida.
    - Con `tiene_labels`, todo archivo que se indexó ANTES de tener etiquetas
      (sin categoría ni auto_tags) también se rehace: así una corrida nueva
      con la taxonomía integrada clasifica la biblioteca ya existente.
    """
    reasons = an["reasons"] or ""
    if is_video and "archivo ilegible/corrupto" in str(reasons):
        return True
    if tiene_labels and not (an["category"] or json.loads(an["auto_tags"] or "[]")):
        return True
    return False


class Pipeline:
    """Orquesta escaneo → análisis → enrutado → dedup → manifest (+ exportación opcional)."""

    def __init__(self, catalog, *, classifier=None, face_engine=None, visual_embedder=None,
                 labels=None, prompts=None, margen_minimo=None, cfg=None):
        self.catalog = catalog
        self._classifier = classifier
        self._face_engine = face_engine
        self._visual_embedder = visual_embedder
        self._visual_probado = visual_embedder is not None
        self.labels = list(labels or [])
        # textos que se embeben (inglés para SigLIP 2); por defecto, las
        # etiquetas de display (comportamiento histórico)
        self.prompts = list(prompts) if prompts is not None else list(self.labels)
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

    @property
    def visual_embedder(self):
        """Motor DINOv2-small opcional (Fase 5.2): None si faltan pesos locales."""
        if not self._visual_probado:
            self._visual_probado = True
            if visual_embed.available():
                try:
                    self._visual_embedder = visual_embed.VisualEmbedder.load()
                except Exception as exc:
                    _log.warning("No se pudo cargar DINOv2-small (fallback a clip): %s", exc)
                    self._visual_embedder = None
        return self._visual_embedder

    def liberar_motores(self):
        """Suelta las referencias a los motores de inferencia (Fase 2.5/5.2).

        Quien orquesta la tarea puede hacer gc.collect() y
        torch.cuda.empty_cache() con las referencias ya retiradas; los
        motores se vuelven a cargar perezosamente si se piden después.
        """
        self._classifier = None
        self._face_engine = None
        self._visual_embedder = None
        self._visual_probado = False

    def _textos(self):
        """Embeddings de texto de los prompts, calculados UNA vez por corrida.

        Sin caché, `zero_shot` re-embedería la taxonomía completa (~140
        prompts) en CADA archivo. Devuelve None si el clasificador no soporta
        la optimización (p. ej. los FakeCls de los tests) y se cae al camino
        antiguo.
        """
        cached = getattr(self, "_txt_cache", "__missing__")
        if cached != "__missing__":
            return cached
        fn = getattr(self.classifier, "text_embeddings", None)
        self._txt_cache = fn(self.prompts) if callable(fn) else None
        return self._txt_cache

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
        if q is not None:  # los vídeos no tienen calidad de imagen (q=None)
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

    def _result_from_analysis(self, path, h, fid, *, cat=None) -> FileResult:
        cat = cat if cat is not None else self.catalog
        an = cat.get_analysis(fid)
        q = json.loads(an["quality"]) if an["quality"] else {}
        return FileResult(
            path=str(path), hash=h, is_video=path.suffix.lower() in VIDEO_EXTS,
            decision=an["decision"], reasons=json.loads(an["reasons"] or "[]"),
            category=an["category"], top3=[tuple(t) for t in json.loads(an["top3"] or "[]")],
            auto_tags=json.loads(an["auto_tags"] or "[]"), n_faces=an["n_faces"] or 0,
            face_labels=json.loads(an["face_labels"] or "[]"), quality=q, file_id=fid)

    # --- análisis de un archivo ---------------------------------------------
    def process_file(self, path, *, cat=None, cancelar=None) -> FileResult:
        """Analiza y guarda un archivo; las corridas agrupan escrituras por lotes."""
        return self._process_file(path, cat=cat, cancelar=cancelar, preparar=False)

    def _process_file(self, path, *, cat=None, cancelar=None, preparar=False):
        path = Path(path)
        cat = cat if cat is not None else self.catalog
        is_video = path.suffix.lower() in VIDEO_EXTS
        stat = path.stat()

        # resume rápido (ORG-5/T16b): sin releer el fichero si mtime + tamaño +
        # análisis guardado coinciden (los `size` de filas heredadas son NULL y
        # caen al camino de hash, que sigue funcionando).
        row = cat.get_file_by_path(path)
        if row is not None:
            an = cat.get_analysis(int(row["id"]))
            if (an is not None and row["mtime"] == stat.st_mtime
                    and row["size"] == stat.st_size
                    and not _analisis_obsoleto(an, is_video, bool(self.labels))):
                return self._result_from_analysis(path, an["hash"] or "", int(row["id"]), cat=cat)

        h = classify.sha256_file(path)
        if cancelar is not None and cancelar():
            raise dedup.Cancelada()
        fid = int(row["id"]) if row else None
        if fid is not None:
            an = cat.get_analysis(fid)
            if an is not None and an["hash"] == h and not _analisis_obsoleto(an, is_video, bool(self.labels)):
                return self._result_from_analysis(path, h, fid, cat=cat)

        # calidad (T12); los vídeos NO pasan por PIL (bug del falso «ilegible»).
        # corrupto -> revision sin abortar (T15/ORG-6).
        # Fase 2.3: decodificación ÚNICA — la imagen se abre una sola vez y se
        # reutiliza para calidad, clasificación SigLIP 2 y rostros.
        q, ancho, alto, dur = None, None, None, None
        img = None
        try:
            if is_video:
                ancho, alto, dur = _video_dims(path)
                if ancho is None:
                    return self._persist(path, h, is_video, cat=cat, stat=stat, cancelar=cancelar, preparar=preparar,
                                         decision="revision",
                                         reasons=["vídeo ilegible (sin fotogramas legibles)"])
            else:
                img = faces_mod.load_image_oriented(path)
                q = quality.analyze(path, img=img, cfg=self.cfg)
        except Exception as exc:
            return self._persist(path, h, is_video, cat=cat, stat=stat, cancelar=cancelar, preparar=preparar,
                                 decision="revision",
                                 reasons=[f"archivo ilegible/corrupto ({type(exc).__name__})"],
                                 error=str(exc))

        # Fase 2.3: inferencia SigLIP 2 ÚNICA — el embedding calculado aquí
        # alimenta a la clasificación (img_emb) y al catálogo (kind='clip').
        emb = None
        try:
            fn_img = getattr(self.classifier, "embed_img", None)
            if img is not None and callable(fn_img):
                emb = fn_img(img)
            elif is_video and callable(getattr(self.classifier, "embed_media", None)):
                emb = self.classifier.embed_media(path)
        except Exception as exc:
            _log.warning("Falló el embedding SigLIP 2 de %s: %s", path, exc)

        # Fase 5.2: embedding visual DINOv2-small opcional (reutiliza img ya decodificada)
        dino_emb = None
        ve = self.visual_embedder
        if ve is not None:
            try:
                if img is not None and callable(getattr(ve, "embed_img", None)):
                    dino_emb = ve.embed_img(img)
                elif callable(getattr(ve, "embed_media", None)):
                    dino_emb = ve.embed_media(path)
            except Exception as exc:
                _log.warning("Falló el embedding DINOv2 de %s: %s", path, exc)

        # clasificación SigLIP 2 (CLS-1) + etiquetas automáticas (ETQ-1)
        category, top3, auto_tags = None, [], []
        if self.labels:
            try:
                txt = self._textos()
                kwargs = {}
                if txt is not None:
                    kwargs["txt_emb"] = txt
                    kwargs["prompts"] = self.prompts
                if emb is not None:
                    kwargs["img_emb"] = emb.reshape(1, -1)
                res = self.classifier.zero_shot([path], self.labels, top_k=3, **kwargs)[0]
                top3 = [(l, s, m) for (l, s, m) in res.top]
                category = top3[0][0] if top3 else None
                auto_tags = classify.auto_tags(res, k=3)
            except Exception as exc:
                _log.warning("Falló la clasificación SigLIP 2 de %s: %s", path, exc)
        # rostros buffalo_l (FAC-1/2) — solo imágenes; las detecciones débiles
        # (falsos positivos, FAC-7) no se cuentan ni etiquetan.
        # Fase 2.3: reutiliza la imagen ya decodificada (rostros_img).
        n_faces, face_labels, detected_faces = 0, [], None
        if not is_video:
            try:
                fn_rostros = getattr(self.face_engine, "rostros_img", None)
                detectados = fn_rostros(img) if callable(fn_rostros) else self.face_engine.rostros(path)
                rs = faces_mod.filtro_detecciones(detectados,
                                                  self.cfg.rostro_confianza, self.cfg.rostro_min_px)
                n_faces = len(rs)
                detected_faces = rs
                if rs:
                    face_labels = faces_mod.cluster_faces(
                        [f.embedding for f in rs], self.cfg.similitud_facal)
            except Exception as exc:
                _log.warning("Falló el análisis facial de %s: %s", path, exc)
        if cancelar is not None and cancelar():
            raise dedup.Cancelada()
        decision, reasons = self._route(top3, q)
        return self._persist(path, h, is_video, cat=cat, stat=stat, cancelar=cancelar, preparar=preparar, decision=decision,
                             reasons=reasons, category=category, top3=top3,
                             auto_tags=auto_tags, n_faces=n_faces, face_labels=face_labels,
                             quality=q, width=ancho, height=alto, duration=dur, emb=emb, dino_emb=dino_emb,
                             faces=detected_faces)

    def _persist(self, path, h, is_video, *, decision, reasons, category=None, top3=None,
                 auto_tags=None, n_faces=0, face_labels=None, quality=None,
                 error=None, cat=None, stat=None, width=None, height=None,
                 duration=None, cancelar=None, preparar=False, emb=None, dino_emb=None,
                 faces=None):
        path = Path(path)
        cat = cat if cat is not None else self.catalog
        stat = stat if stat is not None else path.stat()
        qd = self._quality_dict(quality) if quality is not None else {}
        ancho = quality.ancho if quality is not None else width
        alto = quality.alto if quality is not None else height
        # Fase 2.3: si el embedding ya se calculó (inferencia única sobre la
        # imagen decodificada), se reutiliza; si no (vídeo o motor sin
        # embed_img), se calcula aquí. La inferencia no debe mantener el
        # bloqueo de escritura de SQLite.
        if emb is None:
            try:
                emb = self.classifier.embed_media(path)
            except Exception:
                emb = None
        if emb is not None:
            # Con GPU el embedding llega como torch.Tensor (posiblemente en
            # CUDA) y np.asarray falla sobre dispositivos CUDA: primero a CPU
            # con detach().cpu().numpy(); los arrays/python lists pasan directos.
            if hasattr(emb, "detach"):
                emb = emb.detach().cpu().numpy()
            emb = np.asarray(emb, dtype=np.float32).reshape(-1)
        if dino_emb is not None:
            if hasattr(dino_emb, "detach"):
                dino_emb = dino_emb.detach().cpu().numpy()
            dino_emb = np.asarray(dino_emb, dtype=np.float32).reshape(-1)
        if cancelar is not None and cancelar():
            raise Cancelada()
        resultado = FileResult(path=str(path), hash=h, is_video=is_video, decision=decision,
                               reasons=reasons, category=category, top3=top3 or [],
                               auto_tags=auto_tags or [], n_faces=n_faces,
                               face_labels=face_labels or [], quality=qd, error=error)
        datos = {"stat": stat, "width": ancho, "height": alto,
                 "duration": duration, "embedding": emb, "dino_embedding": dino_emb,
                 "faces": faces}
        if preparar:
            return resultado, datos
        self._guardar_preparados(cat, [(resultado, datos)])
        return resultado

    @staticmethod
    def _guardar_preparados(cat, preparados):
        if not preparados:
            return
        asignados = []
        now = time.time()
        with cat.transaccion_indexado():
            cat.con.execute(
                "CREATE TABLE IF NOT EXISTS library_analysis_state ("
                "file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE, "
                "kind TEXT NOT NULL, signature TEXT NOT NULL, mtime_ns INTEGER NOT NULL, "
                "size INTEGER NOT NULL, PRIMARY KEY(file_id, kind))"
            )
            for resultado, datos in preparados:
                stat = datos["stat"]
                fid = cat.add_file(resultado.path, is_video=resultado.is_video,
                                   width=datos["width"], height=datos["height"],
                                   mtime=stat.st_mtime, hash=resultado.hash,
                                   size=stat.st_size, duration=datos["duration"])
                if datos["embedding"] is not None:
                    cat.store_embedding(fid, "clip", datos["embedding"])
                if datos.get("dino_embedding") is not None:
                    cat.store_embedding(fid, "dino", datos["dino_embedding"])
                cat.store_analysis(fid, hash=resultado.hash, category=resultado.category,
                                   top3=resultado.top3, auto_tags=resultado.auto_tags,
                                   decision=resultado.decision, reasons=resultado.reasons,
                                   quality=resultado.quality, n_faces=resultado.n_faces,
                                   face_labels=resultado.face_labels)
                faces_list = datos.get("faces")
                if faces_list:
                    tiene_links = cat.con.execute(
                        "SELECT 1 FROM face_links WHERE file_id=? LIMIT 1", (fid,)
                    ).fetchone()
                    if not tiene_links:
                        guardados = 0
                        for f in faces_list:
                            try:
                                box = [int(v) for v in f.bbox]
                                if len(box) != 4 or box[2] <= box[0] or box[3] <= box[1]:
                                    continue
                                emb_f = f.embedding
                                if hasattr(emb_f, "detach"):
                                    emb_f = emb_f.detach().cpu().numpy()
                                emb_f = np.asarray(emb_f, dtype=np.float32).reshape(-1)
                                norm = float(np.linalg.norm(emb_f))
                                if not norm or not np.isfinite(norm):
                                    continue
                                emb_f = emb_f / norm
                                lid = cat.con.execute(
                                    "INSERT OR IGNORE INTO face_links"
                                    "(file_id,bbox,time_ms,person_id,state,created_at) "
                                    "VALUES(?,?,?,NULL,'auto',?)",
                                    (fid, json.dumps(box), -1, now),
                                ).lastrowid
                                if lid:
                                    cat.con.execute(
                                        "INSERT OR REPLACE INTO embeddings(file_id,kind,blob) "
                                        "VALUES(?,?,?)",
                                        (fid, f"face:{lid}", emb_f.tobytes()),
                                    )
                                    guardados += 1
                            except Exception:
                                continue
                        if guardados:
                            cat.con.execute(
                                "INSERT OR REPLACE INTO library_analysis_state "
                                "VALUES(?,?,?,?,?)",
                                (fid, "faces", "buffalo_l-v2",
                                 int(getattr(stat, "st_mtime_ns", int(stat.st_mtime * 1e9))),
                                 int(stat.st_size)),
                            )
                asignados.append((resultado, fid))
        for resultado, fid in asignados:
            resultado.file_id = fid

    # --- indexado (serial o concurrente) -------------------------------------
    def _run_serial(self, paths, on_progress, cancelar):
        results: list[FileResult] = []
        preparados = []
        def guardar():
            self._guardar_preparados(self.catalog, preparados)
            preparados.clear()
        for i, p in enumerate(paths):
            try:
                preparado = self._process_file(p, cancelar=cancelar, preparar=True)
                if isinstance(preparado, tuple):
                    resultado, datos = preparado
                    preparados.append((resultado, datos))
                else:
                    resultado = preparado  # análisis reutilizado, sin escritura
                results.append(resultado)
            except dedup.Cancelada:
                guardar()
                return results, True
            except Exception as exc:  # un archivo nunca aborta la corrida
                results.append(self._error_result(p, exc))
            if len(preparados) >= 32:
                guardar()
            if on_progress is not None and not on_progress(i + 1, len(paths)):
                guardar()
                return results, True
            if cancelar is not None and cancelar():
                guardar()
                return results, True
        guardar()
        return results, False

    def _run_paralelo(self, paths, on_progress, cancelar, workers):
        """Indexado concurrente con backpressure y cierre cooperativo.

        Fase 2.3: una conexión SQLite por hilo (no una por archivo),
        persistencia en lotes de hasta 32 y cierre garantizado de todas
        las conexiones creadas para la corrida.
        """
        stop = threading.Event()

        def detenido():
            return stop.is_set() or (cancelar is not None and cancelar())

        if detenido():
            return [], True
        # precarga única de modelos: evita carreras de carga perezosa por worker.
        # Un fallo se registra (no en silencio): la corrida lo reintenta por archivo.
        for getter in (lambda: self.classifier, lambda: self.face_engine, lambda: self.visual_embedder):
            try:
                getter()
            except Exception as exc:
                _log.warning("No se pudieron precargar los motores: %s", exc)

        hilo_estado = threading.local()
        pend: list = []
        _lock_pend = threading.Lock()
        _conns_hilos: list = []

        def conexion_hilo():
            cat = getattr(hilo_estado, "cat", None)
            if cat is None:
                cat = type(self.catalog)(self.catalog.ruta)
                hilo_estado.cat = cat
                with _lock_pend:
                    _conns_hilos.append(cat)
            return cat

        def worker(p):
            cat = conexion_hilo()
            try:
                preparado = self._process_file(p, cat=cat, cancelar=detenido, preparar=True)
            except dedup.Cancelada:
                raise  # la cancelación propaga y cierra la corrida
            except Exception as exc:  # un archivo nunca aborta la corrida
                return self._error_result(p, exc)
            if not isinstance(preparado, tuple):
                return preparado  # resume: ya está guardado
            resultado, datos = preparado
            with _lock_pend:
                pend.append((resultado, datos))
                if len(pend) >= 32:
                    self._guardar_preparados(cat, pend)
                    pend.clear()
            return resultado

        results: list[FileResult] = []
        cancelado = detenido()
        try:
            with closing(completar(worker, paths, workers=int(workers),
                                   cancelar=detenido, nombre="indexado")) as completados:
                try:
                    for p, fut in completados:
                        try:
                            results.append(fut.result())
                        except dedup.Cancelada:
                            raise Cancelada() from None
                        except Exception as exc:  # un archivo nunca aborta la corrida
                            results.append(self._error_result(p, exc))
                        if on_progress is not None and not on_progress(len(results), len(paths)):
                            raise Cancelada()
                except BaseException:
                    stop.set()  # antes de cerrar y esperar a los workers en vuelo
                    raise
        except Cancelada:
            cancelado = True
        finally:
            # Fase 2.3: volcar el lote residual (aunque la corrida se cancele,
            # se conserva lo procesado). Los workers ya están detenidos
            # (shutdown completado): se usa una conexión nueva de este hilo,
            # pues las conexiones de los workers pertenecen a sus hilos y
            # solo pueden usarse allí; quedan cerradas por el GC al morir.
            with _lock_pend:
                residual = pend[:]
                pend.clear()
            if residual:
                try:
                    cat_main = type(self.catalog)(self.catalog.ruta)
                    try:
                        self._guardar_preparados(cat_main, residual)
                    finally:
                        cat_main.close()
                except Exception as exc:
                    _log.warning("No se pudo volcar el lote pendiente: %s", exc)
            # Fix Windows (C02): cerrar explícitamente las conexiones creadas por
            # los workers ya finalizados en vez de `del` sobre una variable de closure.
            with _lock_pend:
                conns_a_cerrar = _conns_hilos[:]
                _conns_hilos.clear()
            for cat_hilo in conns_a_cerrar:
                try:
                    cat_hilo.close()
                except Exception:
                    pass
            gc.collect()
        return results, cancelado

    @staticmethod
    def _error_result(p, exc) -> FileResult:
        return FileResult(path=str(p), hash="", is_video=p.suffix.lower() in VIDEO_EXTS,
                          decision="revision",
                          reasons=[f"error interno ({type(exc).__name__})"], error=str(exc))

    # --- dedup sobre el lote (DEC-2) ----------------------------------------
    def _dedup(self, results, cancelar=None, workers=1, reportar=None):
        # «Conservar» persistente (dup_keeps): lo marcado como no duplicado no se
        # reagrupa en futuros escaneos hasta que el usuario reevalúe la excepción.
        # Incluye VÍDEOS (punto 4): su phash es la «hoja de contactos» de
        # fotogramas muestreados (dedup.phash), así que entran al mismo
        # mecanismo BK-tree + coseno que las fotos.
        keeps = self.catalog.dup_keep_ids()
        keeps_h = self.catalog.dup_keep_hashes()  # respaldo por contenido (re-indexados)
        imgs = [r for r in results if r.error is None and r.file_id is not None
                and int(r.file_id) not in keeps
                and not (r.hash and str(r.hash) in keeps_h)]
        if len(imgs) < 2:
            return
        from .duplicates import catalog_groups_typed
        from ..engines.work_queue import workers_duplicados

        lookup = {str(Path(r.path)): r for r in imgs}
        grupos, _, _ = catalog_groups_typed(
            self.catalog, ({"id": r.file_id, "path": r.path} for r in imgs),
            workers=min(workers_duplicados(), workers), cancelar=cancelar, reportar=reportar)
        for gi, g in enumerate(grupos):
            members = [lookup[str(p)] for p in g["paths"]]
            best = max(members, key=self._mejor_key(members))  # DEC-2/GAL-5
            for r in members:
                if r.duplicate_group is None or g["tipo"] == "exacto":
                    r.duplicate_group = gi
                    r.duplicate_type = g["tipo"]
                    r.is_best_of_group = (r is best)

    def _mejor_key(self, members):
        """Criterio «mejor copia» (DEC-2/GAL-5): puntuación de calidad y, como
        desempate, duración + resolución. Los vídeos no pasan por quality.py
        (score 0), así que entre dos vídeos casi idénticos gana el de más
        duración/píxeles. Los metadatos se precargan en UNA consulta por lote
        (troceada para IN gigantes) — antes era una get_file() por miembro,
        N consultas por grupo."""
        vid: dict[int, tuple] = {}
        ids_vid = sorted({int(r.file_id) for r in members
                          if r.is_video and r.file_id is not None})
        for i in range(0, len(ids_vid), 900):
            trozo = ids_vid[i:i + 900]
            ph = ",".join("?" * len(trozo))
            for row in self.catalog.con.execute(
                    f"SELECT id, width, height, duration FROM files WHERE id IN ({ph})",
                    trozo):
                vid[int(row["id"])] = (
                    float(row["duration"] or 0.0),
                    int((row["width"] or 0) * (row["height"] or 0)))

        def key(r):
            d, a = vid.get(int(r.file_id), (0.0, 0))
            return (float(r.quality.get("score", 0.0)), d, a)
        return key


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

    def _export(self, results, output_dir: Path, reportar=None):
        # D-1/ALB: exportación física OPCIONAL = SOLO copia; nunca mueve/borra (const. #3)
        total_exp = sum(1 for r in results if r.error is None)
        hecho = 0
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
            hecho += 1
            # E02: la exportación también emite (cada 50 copias y al final), con etiqueta propia.
            if reportar and total_exp and (hecho % 50 == 0 or hecho == total_exp):
                reportar(hecho, total_exp)

    def run(self, folder, *, on_progress=None, on_avance=None, export=False, output_dir=None,
            manifest_path=None, workers=1, cancelar=None) -> dict:
        from .progreso import EscalaProgreso, FASES_INDEXADO

        folder = Path(folder)
        started = time.time()
        # E01/E02: escala global monótona (‰ sobre 1000) para todas las fases de la corrida;
        # `on_avance(hecho, total, msg)` es opcional y no cambia el contrato de `on_progress`.
        esc = EscalaProgreso(on_avance, FASES_INDEXADO)
        paths = self.scan(folder)
        esc.fase("escaneo", 1, 1, f"{len(paths)} archivo(s) encontrado(s)")

        def prog_archivo(h, t):  # conserva el contrato de 2 argumentos + bool de on_progress
            esc.fase("analisis", h, t, f"{h} de {t} archivos")
            return on_progress(h, t) if on_progress else True

        if workers and workers > 1 and len(paths) > 1:
            results, cancelado = self._run_paralelo(paths, prog_archivo, cancelar, workers)
        else:
            results, cancelado = self._run_serial(paths, prog_archivo, cancelar)
        if not cancelado:
            try:
                # E01: el dedup ya no corre a escondidas — sus subfases se propagan a la barra.
                self._dedup(results, cancelar=cancelar, workers=max(1, int(workers or 1)),
                            reportar=lambda h, t, m=None: esc.fase("dedup", h, t, m))
            except dedup.Cancelada:
                cancelado = True
        if not cancelado and hasattr(self.catalog, "register_linked_folder"):
            self.catalog.register_linked_folder(folder)
        # una corrida cancelada NO escribe manifest (el último bueno se conserva)
        esc.fase("manifiesto", 0, 1, "Escribiendo manifiesto…")
        manifest = self._build_manifest(folder, results, started, time.time())
        manifest["cancelado"] = cancelado
        if manifest_path and not cancelado:
            Path(manifest_path).write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                           encoding="utf-8")
        esc.fase("manifiesto", 1, 1, "Manifiesto listo" if not cancelado else "Corrida cancelada")
        if export and output_dir and not cancelado:
            self._export(results, Path(output_dir),
                         reportar=lambda h, t: esc.fase("exportacion", h, t, f"Copiando {h} de {t}…"))
        esc.fin()
        return manifest