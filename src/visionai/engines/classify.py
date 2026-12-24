"""Motor SigLIP 2 (DD-1): cero-shot con etiquetas libres (CLS-1), confianza
por margen o calibrada (DD-9) y etiquetas automáticas (ETQ-1, ETQ-4).

Regla del plan 001: `engines/` NO importa `core/` ni `gui/`. Solo stdlib,
torch, open_clip, Pillow/cv2 (diferidos) y `visionai.config`.

Cero red en ejecución (constitución #5): los pesos se descargan UNA sola vez
en setup (`download_weights`, E1, iniciada por el usuario) y toda carga
verifica su checksum contra `config.SIGLIP2_CHECKSUM` (T05).
"""
from __future__ import annotations

import contextlib
import hashlib
from dataclasses import dataclass
from pathlib import Path

import torch
import open_clip
from PIL import Image, ImageOps, UnidentifiedImageError

from visionai import config

HF_REPO = "timm/ViT-B-16-SigLIP2"  # tag `webli` de open_clip 4.3.0 (DD-1)
BATCH_DEFAULT = 32                 # NFR-1: embeddings por lotes
VIDEO_EXTS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}
VIDEO_FRAMES = 8                   # ETQ-4: fotogramas muestreados por vídeo


class MediaError(Exception):
    """Fichero ilegible/corrupto. El pipeline lo enruta a `revision/` con
    motivo, sin abortar la corrida (ORG-6)."""


# --- Pesos: descarga única (E1) y checksum ------------------------------------


def weights_dir() -> Path:
    return config.MODELS_DIR / config.SIGLIP2_ARCH


def _find_weights_file(directory: Path) -> Path:
    """Primer fichero de pesos del directorio (safetensors tiene prioridad)."""
    for pattern in ("*.safetensors", "*.bin", "*.pth", "*.pt"):
        hits = sorted(directory.glob(pattern))
        if hits:
            return hits[0]
    raise FileNotFoundError(f"no hay fichero de pesos en {directory}")


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                return h.hexdigest()
            h.update(block)


def local_weights_file() -> Path:
    """Localiza los pesos locales de SigLIP 2 SIN acceder nunca a la red (F03).

    Verifica el checksum contra `config.SIGLIP2_CHECKSUM` cuando está fijado.
    Si los pesos no existen en el equipo, lanza `FileNotFoundError` en vez de
    iniciar una descarga silenciosa en tiempo de ejecución (constitución #5).
    """
    buscados: list[Path] = [weights_dir()]
    encontrado_cfg = config.find_model(config.SIGLIP2_ARCH)
    if encontrado_cfg is not None and encontrado_cfg not in buscados:
        buscados.append(encontrado_cfg)
    weights: Path | None = None
    for directory in buscados:
        try:
            weights = _find_weights_file(directory)
            break
        except FileNotFoundError:
            continue
    if weights is None:
        raise FileNotFoundError(
            f"No se encontraron pesos locales de SigLIP 2 en {weights_dir()}. "
            "Descárgalos explícitamente en el asistente de instalación o colócalos en models/."
        )
    if config.SIGLIP2_CHECKSUM is not None:
        digest = sha256_file(weights)
        if digest != config.SIGLIP2_CHECKSUM:
            raise ValueError(
                f"checksum SigLIP2 no coincide: {digest} != {config.SIGLIP2_CHECKSUM}")
    return weights


def download_weights(force: bool = False) -> Path:
    """Descarga ÚNICA de pesos (E1) a `models/<arch>/` + verificación.

    Con `config.SIGLIP2_CHECKSUM` aún sin fijar (T05), descarga y devuelve la
    ruta del fichero: el digest se fija en config tras esta primera corrida.
    Si el checksum ya está fijado, verifica la descarga contra él.
    """
    directory = weights_dir()
    weights: Path | None = None
    if not force:
        try:
            weights = _find_weights_file(directory)
        except FileNotFoundError:
            weights = None
    if weights is None:
        from huggingface_hub import snapshot_download  # diferido: solo setup (E1)
        snapshot_download(HF_REPO, local_dir=str(directory))
        weights = _find_weights_file(directory)
    if config.SIGLIP2_CHECKSUM is not None:
        digest = sha256_file(weights)
        if digest != config.SIGLIP2_CHECKSUM:
            raise ValueError(
                f"checksum SigLIP2 no coincide: {digest} != {config.SIGLIP2_CHECKSUM}")
    return weights


# --- Carga de imágenes y vídeos (NFR-2) ---------------------------------------


def load_image(path: Path) -> Image.Image:
    """RGB con orientación EXIF aplicada (NFR-2). Ilegible/corrupto → MediaError."""
    try:
        with Image.open(path) as img:
            return ImageOps.exif_transpose(img).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise MediaError(f"imagen ilegible: {path}") from exc


def sample_video_frames(path: Path, n: int = VIDEO_FRAMES) -> list[Image.Image]:
    """Fotogramas muestreados uniformemente (ETQ-4). Sin fotogramas → MediaError."""
    import cv2  # diferido: solo vídeos

    cap = cv2.VideoCapture(str(path))
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if total <= 0:
            total = n
        indices = sorted({min(int(total * i / n), total - 1) for i in range(n)})
        frames = []
        for idx in indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if ok:
                frames.append(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
        if not frames:
            raise MediaError(f"vídeo sin fotogramas legibles: {path}")
        return frames
    finally:
        cap.release()


# --- Confianza (DD-9) y etiquetas automáticas (ETQ-1/ETQ-4) -------------------


def softmax_temperatura(vals: list[float], temperatura: float) -> list[float]:
    """Softmax sobre similitudes con temperatura CALIBRADA (DD-9): solo se usa
    con `config.temperatura_confianza` fijada tras el benchmark A2; nunca con
    temperatura arbitraria (la evidencia del v2, `clip_classifier.py:91`, es
    `softmax(100 * cosine)` sin calibrar, y sobre eso DEC-1 es inoperante)."""
    import math

    m = max(vals)
    exps = [math.exp(v / temperatura - m) for v in vals]
    total = sum(exps)
    return [e / total for e in exps]


@dataclass
class ResultadoImagen:
    """Cero-shot de una imagen: top-k de (etiqueta, similitud, margen).

    `margen` = similitud − siguiente mejor (DD-9: confianza por margen; 0.0
    cuando solo hay una etiqueta). El enrutamiento a `revision/` (DEC-1, T14)
    decide con estos números, no con probabilidades crudas.
    """

    path: Path
    top: list[tuple[str, float, float]]


def auto_tags(result: ResultadoImagen, k: int = 3, min_margen: float = 0.0) -> list[str]:
    """Etiquetas automáticas (ETQ-1): top-k filtrado por margen calibrado
    (ETQ-4); sirve igual para vídeos vía `embed_media`."""
    return [label for label, _sim, margen in result.top if margen >= min_margen][:k]


# --- Classifier ----------------------------------------------------------------


@dataclass
class Classifier:
    model: torch.nn.Module
    preprocess: object
    tokenizer: object
    device: str

    @classmethod
    def load(cls, device: str | None = None) -> "Classifier":
        weights = local_weights_file()  # 100 % offline + checksum (F03 / const. #5)
        device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        model, _, preprocess = open_clip.create_model_and_transforms(
            config.SIGLIP2_ARCH, pretrained=str(weights), device=device)
        model.eval()
        # Tokenizer offline (E1/#5): se construye desde el directorio local de la
        # descarga E1 con los kwargs que open_clip usa para SigLIP2 (context_length=64,
        # clean='canonicalize', strip_sep_token=False), en vez de resolver el repo HF por red.
        from open_clip.tokenizer import HFTokenizer
        tokenizer = HFTokenizer(str(weights.parent), context_length=64,
                                clean="canonicalize", strip_sep_token=False)
        return cls(model, preprocess, tokenizer, device)

    def _embed_pil(self, img: Image.Image) -> torch.Tensor:
        tensor = self.preprocess(img).unsqueeze(0).to(self.device)
        with torch.no_grad():
            emb = self.model.encode_image(tensor)
        return emb / emb.norm(dim=-1, keepdim=True).clamp_min(1e-8)

    def embed_img(self, img: Image.Image) -> torch.Tensor:
        """Embedding L2-normalizado (fp32) de una imagen PIL ya decodificada.

        Fase 2.3: el pipeline reutiliza una sola decodificación para calidad,
        clasificación (img_emb) y rostros; evita re-leer el fichero desde
        disco. Misma inferencia que el lote de `embed_images` (autocast en
        GPU y normalización fp32 fuera del autocast).
        """
        tensor = self.preprocess(img).unsqueeze(0).to(self.device)
        with torch.no_grad(), self._autocast():
            emb = self.model.encode_image(tensor)
        emb = emb.float()
        vec = emb[0]
        return vec / vec.norm().clamp_min(1e-8)

    def _autocast(self):
        """Precisión mixta en GPU (Fase 2): fp16 en el forward, fp32 fuera.

        En CPU (o sin CUDA) no hay autocast: el forward corre en fp32.
        """
        if self.device.startswith("cuda"):
            return torch.amp.autocast("cuda", dtype=torch.float16)
        return contextlib.nullcontext()

    def _encode_images(self, tensors):
        """Apila preprocesados y codifica UN lote (una llamada a encode_image).

        Devuelve fp32 L2-normalizado (compatibilidad con el catálogo).
        """
        stacked = torch.stack(tensors).to(self.device)
        with torch.no_grad(), self._autocast():
            emb = self.model.encode_image(stacked)
        emb = emb.float()
        return emb / emb.norm(dim=-1, keepdim=True).clamp_min(1e-8)

    def embed_images(
        self,
        paths,
        batch_size: int = BATCH_DEFAULT,
        on_progress=None,
    ) -> torch.Tensor:
        """Embeddings L2-normalizados por lotes (NFR-1).

        `on_progress(done, total) -> bool`: devuelve False para abortar
        (cancelación ORG-3; la decide el pipeline, no el motor).
        """
        paths = [Path(p) for p in paths]
        if not paths:
            raise MediaError("sin imágenes para embedder")
        out: list[torch.Tensor] = []
        batch: list[torch.Tensor] = []
        done = 0
        for path in paths:
            batch.append(self.preprocess(load_image(path)))
            done += 1
            if len(batch) >= batch_size or done == len(paths):
                out.append(self._encode_images(batch))
                batch = []
                if on_progress is not None and not on_progress(done, len(paths)):
                    break
        return torch.cat(out)

    def embed_media(self, path, on_progress=None) -> torch.Tensor:
        """Embedding de una imagen o de un vídeo (media de fotogramas, ETQ-4)."""
        path = Path(path)
        if path.suffix.lower() in VIDEO_EXTS:
            frames = sample_video_frames(path)
            emb = self._encode_images([self.preprocess(f) for f in frames])
            media = emb.mean(dim=0, keepdim=True)
            return media / media.norm(dim=-1, keepdim=True).clamp_min(1e-8)
        return self.embed_images([path], on_progress=on_progress)

    def text_embeddings(self, labels) -> torch.Tensor:
        """Embeddings L2-normalizados de una lista de prompts de texto.

        Separado de `zero_shot` para poder cachearlo UNA vez por corrida de
        indexado: con la taxonomía integrada (~140 etiquetas), re-embederlas
        por archivo son minutos de GPU tirados.
        """
        labels = [str(x) for x in labels]
        if not labels:
            return torch.zeros((0, 0))
        tokens = self.tokenizer(labels).to(self.device)
        with torch.no_grad(), self._autocast():
            txt = self.model.encode_text(tokens)
        txt = txt.float()
        return txt / txt.norm(dim=-1, keepdim=True).clamp_min(1e-8)

    def zero_shot(
        self,
        paths,
        labels: list[str],
        top_k: int = 3,
        vocabulary: list[str] | None = None,
        on_progress=None,
        prompts: list[str] | None = None,
        txt_emb: torch.Tensor | None = None,
        img_emb: torch.Tensor | None = None,
    ) -> list[ResultadoImagen]:
        """Cero-shot con etiquetas libres (CLS-1).

        `vocabulary`: subconjunto sobre el que rankea el top-k (vocabulario
        configurable de etiquetas automáticas, ETQ-1). Sus elementos deben
        estar en `labels`.

        `prompts`: textos que se embeben (por defecto, `labels`). Permite
        embeber en inglés (mejor para SigLIP 2) mientras `labels` conserva los
        nombres mostrados en español. `txt_emb`: embeddings de texto ya
        calculados (caché del pipeline); si viene, no se re-tokeniza nada.
        """
        labels = list(labels)
        prompts = list(prompts) if prompts is not None else labels
        if img_emb is None:
            img_emb = self.embed_images(paths, on_progress=on_progress)
        if txt_emb is None:
            txt_emb = self.text_embeddings(prompts)
        sims = img_emb @ txt_emb.T  # (N, L)
        pool = [labels.index(v) for v in (vocabulary or labels)]
        sims_pool = sims[:, pool]  # (N, P)
        k = min(top_k, sims_pool.shape[1])
        top_vals, top_pos = sims_pool.topk(k, dim=-1)
        results: list[ResultadoImagen] = []
        for i, path in enumerate(paths):
            top = []
            for rank in range(k):
                j = pool[int(top_pos[i, rank])]
                sim = float(top_vals[i, rank])
                if rank + 1 < k:
                    segundo = float(top_vals[i, rank + 1])
                elif k < len(pool):
                    segundo = float(sims_pool[i, k])
                else:
                    segundo = sim  # una sola etiqueta: margen 0
                top.append((labels[j], sim, sim - segundo))
            results.append(ResultadoImagen(Path(path), top))
        return results