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


class FaceEngine:
    """Wrapper de InsightFace buffalo_l (FAC-1). Carga los pesos locales según el
    orden de búsqueda de config (local -> archivo v2); nunca descarga (const. #5).
    """

    def __init__(
        self,
        umbral: float | None = None,
        det_size: tuple[int, int] = (640, 640),
        providers: tuple[str, ...] = ("CPUExecutionProvider",),
    ) -> None:
        self.umbral = umbral if umbral is not None else config.load_config().similitud_facal
        pesos = config.find_model(config.BUFFALO_L)
        if pesos is None:
            raise FileNotFoundError(
                "Pesos buffalo_l no encontrados. La descarga la inicia el usuario "
                "(const. #5-E1); coloca buffalo_l en models/ o usa el archivo v2."
            )
        from insightface.app import FaceAnalysis  # import diferido (ahorra coste en smoke)

        # FaceAnalysis busca <root>/models/<name>; derivamos root desde la ruta hallada.
        root = pesos.parent.parent
        self._app = FaceAnalysis(name=config.BUFFALO_L, root=str(root), providers=list(providers))
        self._app.prepare(ctx_id=-1, det_size=det_size)
        self.det_size = det_size
        self.ruta_pesos = pesos

    def rostros(self, ruta: str | Path) -> list[Face]:
        """Detecta y devuelve los rostros de una imagen (BGR para InsightFace)."""
        img = load_image_oriented(ruta)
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
        return rostros

    def embeddings(self, rutas: list[str | Path]) -> list[list[Face]]:
        """Rostros de varias imágenes (una lista de Faces por ruta)."""
        return [self.rostros(r) for r in rutas]