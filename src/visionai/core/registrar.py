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

from .catalog import dir_path_de

# Mismos conjos que `core.organize` (guard de drift en los tests): el registro
# rápido y el pipeline tienen que aceptar exactamente los mismos multimedia.
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
VIDEO_EXTS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}

# Lote breve de escritura: `transaccion_indexado` usa BEGIN IMMEDIATE y hace
# rollback atómico; lotes grandes sostendrían el lock de más.
LOTE = 200
_ORIENTACIONES_ROTADAS = {5, 6, 7, 8}
_EXTS_CON_EXIF = {".jpg", ".jpeg", ".tif", ".tiff", ".webp"}


def _leer_meta_rapida(p: Path):
    """Lee stat() y dimensiones de cabecera (sin decodificar píxeles) para fotos.

    Aplica orientación EXIF (tag 274) para que la relación de aspecto en la
    galería sea natural desde el primer segundo, sin tocar ni modificar disco.
    """
    st = p.stat()
    ext = p.suffix.lower()
    es_video = ext in VIDEO_EXTS
    ancho, alto = None, None
    if not es_video:
        try:
            with Image.open(p) as im:
                ancho, alto = im.size
                if ext in _EXTS_CON_EXIF:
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
    from ..engines import rust_bridge
    usar_rust = rust_bridge.rust_disponible()
    excluidas = [c["ruta"] for c in cat.list_excluded_folders()] if hasattr(cat, "list_excluded_folders") else []
    meta_scan: dict[str, tuple[int, float, bool]] = {}
    if usar_rust:
        exts = IMAGE_EXTS | VIDEO_EXTS
        crudo = rust_bridge.scan_media_filtered(
            carpeta, exts, excluded_dirs=excluidas, ignore_names=(), probe_dims=False,
        )
        paths = [Path(r[0]) for r in crudo]
        meta_scan = {str(Path(r[0])): (int(r[1]), float(r[2]), bool(r[3])) for r in crudo}
    else:
        paths = scan_media(carpeta)
        if excluidas:
            paths = [
                p for p in paths
                if not any(cat._en_carpeta(str(p), ex) for ex in excluidas)
            ]
    if hasattr(cat, "register_linked_folder"):
        cat.register_linked_folder(carpeta)
    stats["total"] = len(paths)
    if reportar:
        reportar(0, len(paths), "Preparando registro…")
    workers = max(4, min(12, (os.cpu_count() or 8) // 2))
    hecho = 0

    def _probe(p):
        try:
            return (p, _leer_meta_rapida(p), None)
        except OSError as exc:
            return (p, None, exc)

    # Reutilizar UN solo pool durante toda la corrida en vez de crear/destruir
    # un ThreadPoolExecutor por cada lote de 200 archivos.
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="reg-meta") if (not usar_rust and len(paths) >= 8) else None
    try:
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

            ahora = time.time()
            filas_ins = []
            if usar_rust and nuevos:
                rutas_nuevas = [str(Path(p)) for p in nuevos]
                dims_lote = rust_bridge.probe_image_dims_batch(rutas_nuevas)
                for p, ruta_str, (ancho, alto) in zip(nuevos, rutas_nuevas, dims_lote):
                    info_s = meta_scan.get(ruta_str)
                    if info_s is not None:
                        sz, mt, es_video = info_s
                    else:
                        try:
                            st = p.stat()
                            sz, mt, es_video = int(st.st_size), float(st.st_mtime), p.suffix.lower() in VIDEO_EXTS
                        except OSError as exc:
                            stats["errores"] += 1
                            if len(stats["detalle_errores"]) < 20:
                                stats["detalle_errores"].append(
                                    {"path": str(p), "error": f"{type(exc).__name__}: {exc}"})
                            continue
                    filas_ins.append((ruta_str, None, ancho, alto, mt, sz, None, ahora, int(es_video), dir_path_de(ruta_str)))
            else:
                if pool is not None and len(nuevos) >= 8:
                    metas = list(pool.map(_probe, nuevos))
                else:
                    metas = [_probe(p) for p in nuevos]

                for p, meta, exc in metas:
                    if exc is not None:
                        stats["errores"] += 1
                        if len(stats["detalle_errores"]) < 20:
                            stats["detalle_errores"].append(
                                {"path": str(p), "error": f"{type(exc).__name__}: {exc}"})
                        continue
                    st, es_video, ancho, alto = meta
                    ruta_str = str(Path(p))
                    filas_ins.append((ruta_str, None, ancho, alto, st.st_mtime, st.st_size, None, ahora, int(es_video), dir_path_de(ruta_str)))

            if filas_ins:
                # Inserción masiva directa (evita 1 SELECT redundante por fila tras
                # haber filtrado `existentes` arriba; INSERT OR IGNORE conserva idempotencia).
                with cat.transaccion_indexado():
                    before = cat.con.total_changes
                    cat.con.executemany(
                        "INSERT OR IGNORE INTO files(path, hash, width, height, mtime, size, duration, added_at, is_video, dir_path) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?)",
                        filas_ins,
                    )
                    stats["registrados"] += max(0, cat.con.total_changes - before)
            hecho += len(lote)
            if reportar:
                reportar(hecho, len(paths), f"{hecho} de {len(paths)} archivos")
    finally:
        if pool is not None:
            pool.shutdown(wait=True)
    stats["duracion_s"] = round(time.time() - started, 3)
    return stats
