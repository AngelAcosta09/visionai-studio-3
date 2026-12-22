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
from pathlib import Path

# Mismos conjos que `core.organize` (guard de drift en los tests): el registro
# rápido y el pipeline tienen que aceptar exactamente los mismos multimedia.
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
VIDEO_EXTS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}

# Lote breve de escritura: `transaccion_indexado` usa BEGIN IMMEDIATE y hace
# rollback atómico; lotes grandes sostendrían el lock de más.
LOTE = 200


def scan_media(carpeta):
    """Archivos multimedia de `carpeta` (recursivo, orden estable).

    Fase 1: recorrido con `os.scandir` — `entry.is_file()` reutiliza los
    atributos ya leídos del directorio (sin un stat() extra por fichero).
    """
    carpeta = Path(carpeta)
    exts = IMAGE_EXTS | VIDEO_EXTS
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
    if reportar:
        reportar(0, len(paths), "Preparando registro…")
    hecho = 0
    for i in range(0, len(paths), LOTE):
        if cancelar is not None and cancelar():
            stats["cancelado"] = True
            break
        lote = paths[i:i + LOTE]
        with cat.transaccion_indexado():
            # Fase 1: una sola consulta por lote en vez de una por fichero.
            rutas = [str(Path(p)) for p in lote]
            marcadores = ",".join("?" * len(rutas))
            existentes = {fila[0] for fila in cat.con.execute(
                f"SELECT path FROM files WHERE path IN ({marcadores})", rutas)}
            for p in lote:
                try:
                    st = p.stat()
                except OSError as exc:
                    stats["errores"] += 1
                    if len(stats["detalle_errores"]) < 20:
                        stats["detalle_errores"].append(
                            {"path": str(p), "error": f"{type(exc).__name__}: {exc}"})
                    continue
                if str(Path(p)) in existentes:
                    # Ya registrada (incluidas las filas en papelera): no se
                    # toca, no se duplica y la papelera no resucita.
                    stats["existentes"] += 1
                    continue
                cat.add_file(p, is_video=p.suffix.lower() in VIDEO_EXTS,
                             mtime=st.st_mtime, size=st.st_size)
                stats["registrados"] += 1
        hecho += len(lote)
        if reportar:
            reportar(hecho, len(paths), f"{hecho} de {len(paths)} archivos")
    stats["duracion_s"] = round(time.time() - started, 3)
    return stats
