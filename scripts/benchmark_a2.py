"""Benchmark A2 (T06, NFR-3): v2 (CLIP ViT-B/32 `openai`, offline desde caché
HF) vs v3 (SigLIP 2, DD-1) sobre el set fijo ≥50 imágenes etiquetadas a mano
con el usuario, incluidos casos duros.

Uso (cuando exista el set):
    PYTHONPATH=src .venv/Scripts/python.exe scripts/benchmark_a2.py \
        --dir benchmark_a2 --out benchmarks

Estructura del set (carpeta = etiqueta verdadera):
    benchmark_a2/gato/foto1.jpg
    benchmark_a2/perro/...

Medidas: top-1 por modelo, img/s de embeddings (NFR-3), margen medio de v3 y
temperatura calibrada de v3 (DD-9: minimiza NLL sobre el set; calibración
medida, nunca temperatura arbitraria). Emite `benchmarks/a2_reporte.json`.
Los vídeos (ETQ-4) no entran en A2; se miden en F4 con el pipeline.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")  # cero red en ejecución (const. #5)

import torch  # noqa: E402
import open_clip  # noqa: E402

from visionai import config  # noqa: E402,F401
from visionai.engines import classify  # noqa: E402

IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
TEMPS = (0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 50.0, 100.0)


def _colectar(dir_raiz: Path) -> tuple[list[Path], list[str]]:
    rutas: list[Path] = []
    etiquetas: list[str] = []
    for carpeta in sorted(p for p in dir_raiz.iterdir() if p.is_dir()):
        for f in sorted(carpeta.rglob("*")):
            if f.suffix.lower() in IMG_EXTS:
                rutas.append(f)
                etiquetas.append(carpeta.name)
    return rutas, etiquetas


def _medir_v2(rutas: list[Path], etiquetas: list[str], device: str) -> dict:
    model, _, preprocess = open_clip.create_model_and_transforms(
        "ViT-B-32", pretrained="openai", device=device)
    model.eval()
    tokenizer = open_clip.get_tokenizer("ViT-B-32")
    uniques = sorted(set(etiquetas))
    with torch.no_grad():
        txt = model.encode_text(tokenizer(uniques).to(device))
        txt = txt / txt.norm(dim=-1, keepdim=True).clamp_min(1e-8)
        aciertos = 0
        t0 = time.perf_counter()
        for ruta, etiqueta in zip(rutas, etiquetas):
            img = preprocess(classify.load_image(ruta)).unsqueeze(0).to(device)
            emb = model.encode_image(img)
            emb = emb / emb.norm(dim=-1, keepdim=True).clamp_min(1e-8)
            pred = uniques[int((emb @ txt.T).argmax())]
            aciertos += pred == etiqueta
        dt = time.perf_counter() - t0
    return {"top1": aciertos / max(len(rutas), 1), "img_s": len(rutas) / dt}


def _calibrar_temperatura(sims: list[list[float]], targets: list[int]) -> float:
    """Temperatura (DD-9) que minimiza NLL sobre el set: calibración medida,
    nunca temperatura arbitraria."""
    best_t, best_nll = 1.0, math.inf
    for t in TEMPS:
        nll = 0.0
        for fila, objetivo in zip(sims, targets):
            m = max(fila)
            exps = [math.exp(v / t - m) for v in fila]
            total = sum(exps)
            nll -= math.log(max(exps[objetivo] / total, 1e-12))
        if nll < best_nll:
            best_t, best_nll = t, nll
    return best_t


def _medir_v3(rutas: list[Path], etiquetas: list[str], device: str) -> dict:
    clf = classify.Classifier.load(device=device)
    uniques = sorted(set(etiquetas))
    t0 = time.perf_counter()
    results = clf.zero_shot(rutas, uniques, top_k=1)
    dt = time.perf_counter() - t0
    aciertos = 0
    margenes = []
    for res, etiqueta in zip(results, etiquetas):
        pred, _sim, margen = res.top[0]
        aciertos += pred == etiqueta
        margenes.append(margen)
    # sims completos (N×L) para calibrar la temperatura (DD-9)
    img_emb = clf.embed_images(rutas)
    with torch.no_grad():
        txt = clf.model.encode_text(clf.tokenizer(uniques).to(device))
    txt = txt / txt.norm(dim=-1, keepdim=True).clamp_min(1e-8)
    sims = (img_emb @ txt.T).tolist()
    targets = [uniques.index(e) for e in etiquetas]
    return {
        "top1": aciertos / max(len(rutas), 1),
        "img_s": len(rutas) / dt,
        "margen_medio": sum(margenes) / max(len(margenes), 1),
        "temperatura_calibrada": _calibrar_temperatura(sims, targets),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", required=True, type=Path,
                        help="carpeta del set de benchmark (subcarpetas = etiquetas)")
    parser.add_argument("--out", default=Path("benchmarks"), type=Path)
    args = parser.parse_args()

    rutas, etiquetas = _colectar(args.dir)
    if len(rutas) < 50:
        raise SystemExit(f"A2 exige ≥50 imágenes (hay {len(rutas)})")
    device = "cuda" if torch.cuda.is_available() else "cpu"

    try:
        v2 = _medir_v2(rutas, etiquetas, device)
    except Exception as exc:  # v2 offline sin caché openai: se omite y se reporta solo v3
        v2 = None
        print(f"Aviso: medición v2 omitida ({type(exc).__name__}); se reporta solo v3.")
    v3 = _medir_v3(rutas, etiquetas, device)

    reporte = {
        "fecha": time.strftime("%Y-%m-%d"),
        "n_imagenes": len(rutas),
        "device": device,
        "v2_clip_vitb32_openai": v2,
        "v3_siglip2": v3,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    destino = args.out / "a2_reporte.json"
    destino.write_text(json.dumps(reporte, indent=2, ensure_ascii=False),
                       encoding="utf-8")

    print(f"A2: {len(rutas)} imágenes, device={device}")
    if v2 is not None:
        print(f"  v2 CLIP ViT-B/32 : top-1 {v2['top1']:.3f} | {v2['img_s']:.1f} img/s")
    else:
        print("  v2 CLIP ViT-B/32 : omitido (pesos openai no disponibles offline)")
    print(f"  v3 SigLIP 2      : top-1 {v3['top1']:.3f} | {v3['img_s']:.1f} img/s | "
          f"margen medio {v3['margen_medio']:.3f} | T calibrada {v3['temperatura_calibrada']}")
    print(f"Reporte: {destino}")


if __name__ == "__main__":
    main()