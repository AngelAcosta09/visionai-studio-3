"""Sondeo de calibración del umbral de margen (`confianza_ambiguedad`).

Mide la distribución del margen top1-top2 (gap de coseno) de SigLIP 2 sobre un
set de imágenes etiquetadas (subcarpetas = etiquetas) y sugiere qué umbral da un
reparto sensato `organize`/`revision`. Sirve para re-ajustar
`config.confianza_ambiguedad` con datos, no a ojo (DEC-1 / benchmark A2).

Uso:
    PYTHONPATH=src .venv/Scripts/python.exe scripts/calibrar_umbral.py --dir benchmark_a2
"""
from __future__ import annotations

import argparse
import os
os.environ.setdefault("HF_HUB_OFFLINE", "1")  # cero red en ejecución (const. #5)

from pathlib import Path

import numpy as np

from visionai.engines import classify

IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
UMBRALES = (0.02, 0.03, 0.05, 0.08, 0.10, 0.15)


def main() -> None:
    ap = argparse.ArgumentParser(description="Calibración del umbral de margen (A2).")
    ap.add_argument("--dir", type=Path, default=Path("benchmark_a2"),
                    help="carpeta del set (subcarpetas = etiquetas verdaderas)")
    ap.add_argument("--top-k", type=int, default=3)
    args = ap.parse_args()

    labels = sorted(d.name for d in args.dir.iterdir() if d.is_dir())
    if not labels:
        raise SystemExit(f"sin subcarpetas-etiqueta en {args.dir}")
    paths, truth = [], []
    for d in sorted(args.dir.iterdir()):
        if d.is_dir():
            for f in sorted(d.rglob("*")):
                if f.suffix.lower() in IMG_EXTS:
                    paths.append(f)
                    truth.append(d.name)
    if len(paths) < 2:
        raise SystemExit("se necesitan al menos 2 imágenes")

    clf = classify.Classifier.load()
    res = clf.zero_shot(paths, labels, top_k=args.top_k)
    m = np.array([r.top[0][2] for r in res])
    correct = [r.top[0][0] == t for r, t in zip(res, truth)]

    print(f"set: {args.dir} | {len(paths)} imágenes | {len(labels)} etiquetas")
    print(f"margen: min {m.min():.3f}  p25 {np.percentile(m, 25):.3f}  med {np.median(m):.3f}  "
          f"p75 {np.percentile(m, 75):.3f}  max {m.max():.3f}  media {m.mean():.3f}")
    print(f"top-1 accuracy global: {sum(correct) / len(correct):.2f}")
    print("umbral -> % organizadas (y precisión entre las organizadas):")
    for thr in UMBRALES:
        org = int((m >= thr).sum())
        prec = (sum(correct[i] for i in range(len(m)) if m[i] >= thr) / org) if org else float("nan")
        print(f"  {thr:.2f} -> {org}/{len(m)} ({org / len(m) * 100:.0f}%)  precisión {prec:.2f}")


if __name__ == "__main__":
    main()