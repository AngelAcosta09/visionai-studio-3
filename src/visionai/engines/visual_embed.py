"""Motor de embeddings visuales DINOv2-small (Fase 5.2).

Utiliza `facebook/dinov2-small` (ViT-S/14, Apache 2.0, ~86 MB, 384 dimensiones)
mediante `transformers` para similitud visual fina: orden interno dentro de cada
temática (Fase 5.3) y confirmación de duplicados visuales (Fase 5.4).

Reglas del plan:
- `engines/` NUNCA importa `core/`, `gui/` ni `gui_web/`.
- 100 % local / cero red en ejecución (const. #5): los pesos se almacenan bajo
  `config.MODELS_DIR / config.DINOV2_ARCH` y `load()` exige `local_files_only=True`.
  Si faltan los pesos locales, `available()` devuelve False y el resto del
  sistema hace fallback transparente a `embeddings(kind='clip')`.
"""
from __future__ import annotations

import contextlib
from dataclasses import dataclass
from pathlib import Path

import torch
from PIL import Image

from .. import config
from .classify import MediaError, VIDEO_EXTS, load_image, sample_video_frames

HF_REPO = config.DINOV2_HF_REPO
BATCH_DEFAULT = 32
EMBED_DIM = 384


def weights_dir() -> Path:
    """Directorio local de los pesos de DINOv2-small bajo `config.MODELS_DIR`."""
    return config.MODELS_DIR / config.DINOV2_ARCH


def _has_local_weights(directory: Path) -> bool:
    if not directory.is_dir():
        return False
    has_cfg = (directory / "config.json").is_file()
    has_weights = any(
        any(directory.glob(pat)) for pat in ("*.safetensors", "*.bin", "*.pt")
    )
    return has_cfg and has_weights


def available() -> bool:
    """¿Están los pesos locales de DINOv2-small listos sin red?"""
    return _has_local_weights(weights_dir())


def download_weights(force: bool = False) -> Path:
    """Descarga única de setup (const. #5-E1) de `facebook/dinov2-small`."""
    directory = weights_dir()
    if not force and _has_local_weights(directory):
        return directory
    from huggingface_hub import snapshot_download  # diferido: solo setup (E1)

    directory.mkdir(parents=True, exist_ok=True)
    snapshot_download(HF_REPO, local_dir=str(directory))
    return directory


@dataclass
class VisualEmbedder:
    """Wrapper local de `facebook/dinov2-small` con batching y autocast GPU."""

    model: torch.nn.Module
    processor: object
    device: str

    @classmethod
    def load(cls, device: str | None = None, local_dir: str | Path | None = None) -> "VisualEmbedder":
        """Carga DINOv2-small exclusivamente desde disco (cero red en ejecución)."""
        wdir = Path(local_dir) if local_dir is not None else weights_dir()
        if not _has_local_weights(wdir):
            raise FileNotFoundError(
                f"Pesos de DINOv2-small no encontrados en {wdir}. "
                "Descárgalos en el setup antes de usar el motor visual."
            )
        from transformers import AutoImageProcessor, AutoModel  # import diferido

        device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        processor = AutoImageProcessor.from_pretrained(str(wdir), local_files_only=True)
        model = AutoModel.from_pretrained(str(wdir), local_files_only=True)
        model.to(device)
        model.eval()
        return cls(model=model, processor=processor, device=device)

    def _autocast(self):
        if self.device.startswith("cuda"):
            return torch.amp.autocast("cuda", dtype=torch.float16)
        return contextlib.nullcontext()

    def _encode_pils(self, imgs: list[Image.Image]) -> torch.Tensor:
        """Codifica un lote de imágenes PIL y devuelve embeddings fp32 L2-normalizados."""
        inputs = self.processor(images=imgs, return_tensors="pt")
        pixel_values = inputs["pixel_values"].to(self.device)
        with torch.no_grad(), self._autocast():
            outputs = self.model(pixel_values=pixel_values)
        # Token [CLS] de DINOv2 (forma: [B, 384])
        if hasattr(outputs, "last_hidden_state"):
            emb = outputs.last_hidden_state[:, 0]
        elif hasattr(outputs, "pooler_output") and outputs.pooler_output is not None:
            emb = outputs.pooler_output
        else:
            emb = outputs[0][:, 0]
        emb = emb.float()
        return emb / emb.norm(dim=-1, keepdim=True).clamp_min(1e-8)

    def embed_img(self, img: Image.Image) -> torch.Tensor:
        """Embedding 384-d L2-normalizado (fp32) de una imagen PIL ya decodificada."""
        return self._encode_pils([img])[0]

    def embed_images(
        self,
        paths,
        batch_size: int = BATCH_DEFAULT,
        on_progress=None,
    ) -> torch.Tensor:
        """Embeddings por lotes reales con soporte de cancelación por `on_progress`."""
        paths = [Path(p) for p in paths]
        if not paths:
            raise MediaError("sin imágenes para embedder con DINOv2")
        out: list[torch.Tensor] = []
        batch: list[Image.Image] = []
        done = 0
        for path in paths:
            batch.append(load_image(path))
            done += 1
            if len(batch) >= batch_size or done == len(paths):
                out.append(self._encode_pils(batch))
                batch = []
                if on_progress is not None and not on_progress(done, len(paths)):
                    break
        return torch.cat(out)

    def embed_media(self, path, on_progress=None) -> torch.Tensor:
        """Embedding de una foto o vídeo (media de fotogramas muestreados)."""
        path = Path(path)
        if path.suffix.lower() in VIDEO_EXTS:
            frames = sample_video_frames(path)
            emb = self._encode_pils(frames)
            media = emb.mean(dim=0, keepdim=True)
            return media / media.norm(dim=-1, keepdim=True).clamp_min(1e-8)
        return self.embed_images([path], on_progress=on_progress)
