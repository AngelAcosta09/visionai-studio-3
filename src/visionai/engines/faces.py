"""Motor facial (FAC-1/FAC-2, T08/T09).

Detección + embedding de rostros con InsightFace `buffalo_l` (pesos reutilizados
del archivo v2, DD-2 — no se re-descargan; const. #5) y agrupación anónima de
rostros (Persona 01, 02, …) por similitud de coseno.

Regla de arquitectura (plan): `engines/` NO importa `core/` ni `gui/`; el estado
compartido solo via `config.py`. La E/S es unicode-safe y respeta la orientación
EXIF (NFR-2; lección del v2: cv2 puro ignoraba la EXIF).
"""
from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from .. import config


@dataclass
class Face:
    """Un rostro detectado: caja, confianza y embedding L2-normalizado."""

    bbox: tuple[int, int, int, int]  # x1, y1, x2, y2
    det_score: float
    embedding: np.ndarray  # 512-d, norma L2 == 1
    keypoints: np.ndarray | None = None  # 5x2 (ojos, nariz, boca)


def load_image_oriented(ruta: str | Path) -> Image.Image:
    """Carga una imagen respetando la orientación EXIF (NFR-2) y de forma
    unicode-safe (se leen bytes, sin pasar la ruta al decoder)."""
    data = Path(ruta).read_bytes()
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img)  # aplica la orientación EXIF
    return img.convert("RGB")


def normalizar(embedding: np.ndarray) -> np.ndarray:
    """Vector a norma L2 == 1 (coseno); tolera el vector nulo."""
    norm = float(np.linalg.norm(embedding))
    if norm == 0.0:
        return embedding
    return embedding / norm


def cluster_faces(embeddings: list[np.ndarray], umbral: float) -> list[int]:
    """Agrupación anónima (FAC-2) por coseno: cada embedding se asigna al
    clúster (centroide = dirección de la suma) más similar si supera `umbral`;
    si no, crea uno nuevo. Devuelve la etiqueta por rostro (0, 1, 2, … =
    Persona 01, 02, …). Voraz y determinista, O(n·k).
    """
    labels: list[int] = []
    sumas: list[np.ndarray] = []  # suma de embeddings por clúster (sin normalizar)
    for emb in embeddings:
        mejor, idx = -1.0, -1
        for i, s in enumerate(sumas):
            n = float(np.linalg.norm(s))
            sim = float(np.dot(emb, s / n)) if n > 0 else -1.0
            if sim >= umbral and sim > mejor:
                mejor, idx = sim, i
        if idx == -1:
            sumas.append(emb.copy())
            labels.append(len(sumas) - 1)
        else:
            labels.append(idx)
            sumas[idx] = sumas[idx] + emb
    return labels


def filtro_detecciones(rostros, conf_min: float, lado_min: int) -> list["Face"]:
    """Descarta detecciones débiles (FAC-7): confianza mínima del detector y
    lado mínimo de la caja. Los falsos positivos (paredes, objetos, mascotas)
    suelen ser detecciones de baja confianza o minúsculas. No muta la entrada."""
    out = []
    for f in rostros:
        if f.det_score < conf_min:
            continue
        box = f.bbox
        if len(box) != 4 or box[2] <= box[0] or box[3] <= box[1]:
            continue
        if min(box[2] - box[0], box[3] - box[1]) < lado_min:
            continue
        out.append(f)
    return out


def _solapamiento(a, b) -> float:
    """Intersección de dos cajas dividida por el área de la menor (0..1).
    Tolera cajas de tamaños muy distintos; 0 si no se tocan."""
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    if inter == 0:
        return 0.0
    aa = max(1.0, (a[2] - a[0]) * (a[3] - a[1]))
    ab = max(1.0, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / min(aa, ab)


def _auto_providers() -> tuple[str, ...]:
    """Providers ONNX por disponibilidad (Fase 2.4): CUDA -> DML -> CPU.

    Solo se usa cuando el llamador NO inyecta `providers` explícitamente (los
    tests inyectan CPU). Con el onnxruntime actual (sin CUDA/DML) cae a CPU.
    Fase 2.4: si hay GPU, CPUExecutionProvider queda como segundo elemento
    (fallback) y el ctx correspondiente se eligió en __init__.
    """
    try:
        import onnxruntime as ort
        disponibles = set(ort.get_available_providers())
    except Exception:
        return ("CPUExecutionProvider",)
    for p in ("CUDAExecutionProvider", "DmlExecutionProvider"):
        if p in disponibles:
            return (p, "CPUExecutionProvider")
    return ("CPUExecutionProvider",)


class FaceEngine:
    """Wrapper de InsightFace buffalo_l (FAC-1). Carga los pesos locales según el
    orden de búsqueda de config (local -> archivo v2); nunca descarga (const. #5).
    """

    def __init__(
        self,
        umbral: float | None = None,
        det_size: tuple[int, int] = (640, 640),
        providers: tuple[str, ...] | None = None,
    ) -> None:
        cfg = config.load_config()
        self.umbral = umbral if umbral is not None else cfg.similitud_facal
        # FAC-7: el motor solo devuelve detecciones fiables (confianza mínima
        # y tamaño mínimo de caja); los consumidores confían en su salida.
        self.rostro_confianza = cfg.rostro_confianza
        self.rostro_min_px = cfg.rostro_min_px
        pesos = config.find_model(config.BUFFALO_L)
        if pesos is None:
            raise FileNotFoundError(
                "Pesos buffalo_l no encontrados. La descarga la inicia el usuario "
                "(const. #5-E1); coloca buffalo_l en models/ o usa el archivo v2."
            )
        from insightface.app import FaceAnalysis  # import diferido (ahorra coste en smoke)

        # FaceAnalysis busca <root>/models/<name>; derivamos root desde la ruta hallada.
        root = pesos.parent.parent
        if providers is None:
            providers = _auto_providers()
        # Fase 2.4: solo detección + reconocimiento (evita genderage/landmarks).
        self._app = FaceAnalysis(name=config.BUFFALO_L, root=str(root),
                                 providers=list(providers),
                                 allowed_modules=["detection", "recognition"])
        # Fase 2.4: ctx_id=0 si hay GPU (CUDA/DML); -1 solo en CPU.
        _gpu = any(p in ("CUDAExecutionProvider", "DmlExecutionProvider") for p in providers)
        self._app.prepare(ctx_id=0 if _gpu else -1, det_size=det_size)
        self.det_size = det_size
        self.ruta_pesos = pesos

    def rostros_img(self, img: Image.Image) -> list[Face]:
        """Detecta rostros en una imagen RGB ya cargada (BGR para InsightFace).
        Aplica el filtro FAC-7: solo se devuelven detecciones fiables."""
        bgr = np.asarray(img)[..., ::-1]  # RGB -> BGR (convención OpenCV/InsightFace)
        crudos = self._app.get(bgr)
        rostros: list[Face] = []
        for f in crudos:
            emb = normalizar(np.asarray(f.embedding, dtype=np.float32))
            bbox = tuple(int(round(v)) for v in f.bbox)
            kp = getattr(f, "kp", None)
            if kp is None:
                kp = getattr(f, "kps", None)
            keypoints = np.asarray(kp, dtype=np.float32) if kp is not None else None
            score = float(getattr(f, "det_score", getattr(f, "score", 0.0)))
            rostros.append(Face(bbox=bbox, det_score=score, embedding=emb, keypoints=keypoints))
        return filtro_detecciones(rostros, self.rostro_confianza, self.rostro_min_px)

    def rostros(self, ruta: str | Path) -> list[Face]:
        """Detecta y devuelve los rostros de una imagen (respeta la orientación EXIF)."""
        return self.rostros_img(load_image_oriented(ruta))

    def rostros_video(self, ruta: str | Path, umbral_dedup: float = 0.50,
                      max_frames: int = 12, conf_min: float = 0.65,
                      lado_min: int = 32) -> list[tuple[int, tuple, "np.ndarray"]]:
        """Rostros de un vídeo: muestreo uniforme de fotogramas (OpenCV),
        detección por fotograma y deduplicación entre fotogramas — dos
        detecciones son el mismo rostro si SUPERAN A LA VEZ el coseno
        >= umbral_dedup y un solapamiento espacial mínimo (misma región:
        la misma persona moviéndose, no dos personas parecidas). Se conserva
        la de mayor confianza; el tiempo, el más temprano.

        Devuelve [(time_ms, caja, embedding)]: time_ms es la posición del
        fotograma en el vídeo (ms), para que el visor pueda saltar al rostro.
        Los vídeos sin metadatos (fps/nº de fotogramas) se muestrean de forma
        secuencial desde el inicio (~1 fotograma/segundo, tope max_frames).
        """
        import cv2
        cap = cv2.VideoCapture(str(ruta))
        if not cap.isOpened():
            cap.release()
            raise RuntimeError("No se pudo abrir el vídeo.")
        detections: list[list] = []  # [time_ms, caja, emb, score]

        def añadir(time_ms: int, bgr) -> None:
            img = Image.fromarray(np.ascontiguousarray(bgr[..., ::-1]))  # BGR -> RGB
            for face in filtro_detecciones(self.rostros_img(img), conf_min, lado_min):
                emb = face.embedding
                for prev in detections:
                    if (float(np.dot(prev[2], emb)) >= umbral_dedup
                            and _solapamiento(prev[1], face.bbox) >= 0.25):
                        if face.det_score > prev[3]:
                            prev[0], prev[1], prev[2], prev[3] = time_ms, face.bbox, emb, face.det_score
                        break  # mismo rostro ya rastreado: conserva el par (tiempo, caja) del mejor fotograma
                else:
                    detections.append([time_ms, face.bbox, emb, face.det_score])

        try:
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
            total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            if fps > 0 and total > 0:
                denom = max(1, max_frames - 1)
                posiciones = (list(range(total)) if total <= max_frames
                              else [round(i * (total - 1) / denom) for i in range(max_frames)])
                for f in posiciones:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, f)
                    ok, frame = cap.read()
                    if ok:
                        añadir(int(f * 1000 / fps), frame)
            else:
                # contenedor sin metadatos: muestreo secuencial (~1 fotograma/segundo)
                stride = max(1, int(round(fps)) if fps > 0 else 25)
                fps_ef = fps if fps > 0 else 25.0
                leidos = muestreados = 0
                while muestreados < max_frames:
                    ok, frame = cap.read()
                    if not ok:
                        break
                    leidos += 1
                    if (leidos - 1) % stride == 0:
                        añadir(int((leidos - 1) * 1000 / fps_ef), frame)
                        muestreados += 1
        finally:
            cap.release()
        return [(int(t), tuple(b), e) for (t, b, e, _s) in detections]

    def embeddings(self, rutas: list[str | Path]) -> list[list[Face]]:
        """Rostros de varias imágenes (una lista de Faces por ruta)."""
        return [self.rostros(r) for r in rutas]