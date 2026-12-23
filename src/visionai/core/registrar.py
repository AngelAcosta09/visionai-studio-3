"""Alta rápida de carpetas SIN análisis (tanda 2): registro no destructivo.

Añade los originales de una carpeta al catálogo —solo ruta, mtime, tamaño y
flag de vídeo— sin moverlos, copiarlos, borrarlos ni ejecutar ningún motor
(const. #3): ni hashes de contenido, ni CLIP, ni rostros, ni duplicados, ni
calidad. El análisis posterior lo inicia el usuario de forma explícita
(`Pipeline.run` o `library_analysis.analizar`), que no salta estas filas:
sin fila `analyses` ni estado vigente, las procesan enteras y reutilizan la
fila existente (path UNIQUE), así que nunca duplican.

Idempotencia: reañadir la misma carpeta cuenta las rutas ya registradas como
«existentes» y no las toca —una fila en la papelera NO resucita, y las
etiquetas/álbumes/temas/análisis previos quedan intactos.

Módulo ligero a propósito: `core.organize` importa `engines.classify` (torch)
en cabecera; este registro debe poder ejecutarse sin pesos ni GPU.
"""
from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

# Mismos conjos que `core.organize` (guard de drift en los tests): el registro
# rápido y el pipeline tienen que aceptar exactamente los mismos multimedia.
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
VIDEO_EXTS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}

# Lote breve de escritura: `transaccion_indexado` usa BEGIN IMMEDIATE y hace
# rollback atómico; lotes grandes sostendrían el lock de más.
LOTE = 200
_ORIENTACIONES_ROTADAS = {5, 6, 7, 8}


def _leer_meta_rapida(p: Path):
    """Lee stat() y dimensiones de cabecera (sin decodificar píxeles) para fotos.

    Aplica orientación EXIF (tag 274) para que la relación de aspecto en la
    galería sea natural desde el primer segundo, sin tocar ni modificar disco.
    """
    st = p.stat()
    es_video = p.suffix.lower() in VIDEO_EXTS
    ancho, alto = None, None
    if not es_video:
        try:
            with Image.open(p) as im:
                ancho, alto = im.size
                try:
                    orient = im.getexif().get(274)
                except Exception:
                    orient = None
                if orient in _ORIENTACIONES_ROTADAS:
                    ancho, alto = alto, ancho
        except Exception:
            ancho, alto = None, None
    return st, es_video, ancho, alto


def scan_media(carpeta):
    """Archivos multimedia de `carpeta` (recursivo, orden estable).

    Fase 1/6.1: delega en `visionai_rust.scan_media_fast` si la extensión Rust
    está compilada; si no, recorrido con `os.scandir` en Python puro.
    """
    carpeta = Path(carpeta)
    exts = IMAGE_EXTS | VIDEO_EXTS
    from ..engines import rust_bridge
    if rust_bridge.rust_disponible():
        return sorted(Path(r[0]) for r in rust_bridge.scan_media_fast(carpeta, exts))
    resultados = []
    pila = [str(carpeta)]
    while pila:
        directorio = pila.pop()
        try:
            with os.scandir(directorio) as entradas:
                for entrada in entradas:
                    try:
                        if entrada.is_dir():
                            pila.append(entrada.path)
                        elif entrada.is_file() and Path(entrada.name).suffix.lower() in exts:
                            resultados.append(Path(entrada.path))
                    except OSError:
                        continue
        except OSError:
            continue
    resultados.sort()
    return resultados


def registrar_carpeta(cat, carpeta, *, reportar=None, cancelar=None) -> dict:
    """Registra (sin analizar) los originales de `carpeta` en el catálogo.

    Devuelve estadísticas: total, registrados, existentes, errores,
    detalle_errores (acotado), cancelado y duración. Solo hace stat() y
    INSERT/SELECT: ningún original se modifica y ningún motor se invoca.
    """
    started = time.time()
    stats = {"total": 0, "registrados": 0, "existentes": 0, "errores": 0,
             "detalle_errores": [], "cancelado": False, "duracion_s": 0.0}
    paths = scan_media(carpeta)
    stats["total"] = len(paths)
    if hasattr(cat, "register_linked_folder"):
        cat.register_linked_folder(carpeta)
    if reportar:
        reportar(0, len(paths), "Preparando registro…")
    workers = max(4, min(12, (os.cpu_count() or 8) // 2))
    hecho = 0
    for i in range(0, len(paths), LOTE):
        if cancelar is not None and cancelar():
            stats["cancelado"] = True
            break
        lote = paths[i:i + LOTE]
        rutas = [str(Path(p)) for p in lote]
        marcadores = ",".join("?" * len(rutas))
        existentes = {fila[0] for fila in cat.con.execute(
            f"SELECT path FROM files WHERE path IN ({marcadores})", rutas)}
        nuevos = [p for p in lote if str(Path(p)) not in existentes]
        stats["existentes"] += len(lote) - len(nuevos)

        metas = []
        if len(nuevos) >= 8:
            def _probe(p):
                try:
                    return (p, _leer_meta_rapida(p), None)
                except OSError as exc:
                    return (p, None, exc)
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="reg-meta") as pool:
                metas = list(pool.map(_probe, nuevos))
        else:
            for p in nuevos:
                try:
                    metas.append((p, _leer_meta_rapida(p), None))
                except OSError as exc:
                    metas.append((p, None, exc))

        with cat.transaccion_indexado():
            for p, meta, exc in metas:
                if exc is not None:
                    stats["errores"] += 1
                    if len(stats["detalle_errores"]) < 20:
                        stats["detalle_errores"].append(
                            {"path": str(p), "error": f"{type(exc).__name__}: {exc}"})
                    continue
                st, es_video, ancho, alto = meta
                cat.add_file(p, is_video=es_video, width=ancho, height=alto,
                             mtime=st.st_mtime, size=st.st_size)
                stats["registrados"] += 1
        hecho += len(lote)
        if reportar:
            reportar(hecho, len(paths), f"{hecho} de {len(paths)} archivos")
    stats["duracion_s"] = round(time.time() - started, 3)
    return stats
