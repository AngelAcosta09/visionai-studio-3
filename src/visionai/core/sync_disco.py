"""Sincronización no destructiva entre carpetas del disco y el catálogo SQLite.

Correlaciona automáticamente los cambios hechos fuera de VisionAI (en el
Explorador de Windows u otras apps) con el catálogo:
- **Nuevos archivos** añadidos a carpetas vinculadas -> se registran con su
  `dir_path`, `mtime`, `size` y dimensiones EXIF rápidas (sin mover nada).
- **Archivos eliminados o movidos fuera** -> se retiran del catálogo (y sus
  referencias dependientes + personas anónimas huérfanas) para que no queden
  entradas rotas.
- **Archivos modificados** (`mtime` o `size` distintos en disco) -> se actualiza
  su metadato y se limpian dimensiones/duración obsoletas para regenerar
  miniaturas frescas.

Protección crítica contra discos desmontados:
- Si una carpeta vinculada (p. ej. una unidad externa `F:\\`) NO está montada
  ni accesible en este momento (`not Path(raiz).is_dir()`), se OMITE por
  completo: nunca se borran sus entradas del catálogo por un disco desconectado.
- Solo lee el disco (const. #3): jamás modifica, mueve ni borra archivos reales.
"""
from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .catalog import Catalog, dir_path_de
from .registrar import IMAGE_EXTS, VIDEO_EXTS, _leer_meta_rapida

_DIRS_IGNORAR = {
    "$recycle.bin",
    "system volume information",
    ".git",
    ".svn",
    ".hg",
    "__pycache__",
    ".previews",
    "thumbs",
    "video_cache",
}
_EXTS_MEDIA = IMAGE_EXTS | VIDEO_EXTS
_LOTE_INSERT = 250


def _escanear_raiz(
    raiz: Path,
    *,
    excluidas: list[str] | None = None,
    cancelar=None,
) -> dict[str, tuple[str, float, int, bool]]:
    """Recorre `raiz` (Rust paralelo `jwalk` si disponible; fallback `os.scandir`)
    devolviendo {normcase_path: (ruta_real, mtime, size, is_video)}."""
    hallados: dict[str, tuple[str, float, int, bool]] = {}
    excl = [Catalog._norm_folder(e) for e in (excluidas or []) if str(e or "").strip()]
    from ..engines import rust_bridge
    if rust_bridge.rust_disponible() and not (cancelar and cancelar()):
        items = rust_bridge.scan_media_filtered(
            raiz,
            _EXTS_MEDIA,
            excluded_dirs=excl,
            ignore_names=_DIRS_IGNORAR,
            probe_dims=False,
        )
        for ruta_raw, size_d, mtime_d, es_vid, _w, _h in items:
            ruta_norm = os.path.normpath(ruta_raw)
            hallados[os.path.normcase(ruta_norm)] = (
                ruta_norm,
                float(mtime_d),
                int(size_d),
                bool(es_vid),
            )
        return hallados
    pila = [str(raiz)]
    while pila:
        if cancelar and cancelar():
            break
        actual = pila.pop()
        if excl and any(Catalog._en_carpeta(actual, ex) for ex in excl):
            continue
        try:
            with os.scandir(actual) as it:
                for ent in it:
                    if cancelar and cancelar():
                        break
                    nom = ent.name
                    if nom.lower() in _DIRS_IGNORAR or nom.startswith(".ckpt_"):
                        continue
                    try:
                        if ent.is_dir(follow_symlinks=False):
                            if excl and any(Catalog._en_carpeta(ent.path, ex) for ex in excl):
                                continue
                            pila.append(ent.path)
                        elif ent.is_file(follow_symlinks=False):
                            ext = os.path.splitext(nom)[1].lower()
                            if ext in _EXTS_MEDIA:
                                st = ent.stat(follow_symlinks=False)
                                ruta_norm = os.path.normpath(ent.path)
                                hallados[os.path.normcase(ruta_norm)] = (
                                    ruta_norm,
                                    float(st.st_mtime),
                                    int(st.st_size),
                                    ext in VIDEO_EXTS,
                                )
                    except OSError:
                        continue
        except OSError:
            continue
    return hallados


def _limpiar_filas_desaparecidas(cat: Catalog, ids: list[int]) -> None:
    """Retira del catálogo los file_id cuyo archivo desapareció del disco."""
    if ids:
        cat.purge_files_lote(ids)


def sincronizar_disco(
    cat: Catalog,
    carpetas: list[str | Path] | None = None,
    *,
    reportar=None,
    cancelar=None,
) -> dict:
    """Correlaciona carpetas vinculadas del disco con el catálogo SQLite.

    Devuelve `{agregados, eliminados, actualizados, omitidas_desmontadas,
    carpetas_revisadas, cancelado, duracion_s}`.
    """
    t0 = time.monotonic()
    if carpetas is None:
        raices_raw = [c["ruta"] for c in cat.list_linked_folders()]
    else:
        raices_raw = [str(c) for c in carpetas if str(c or "").strip()]

    # Normalizar y deduplicar raíces; si una raíz está contenida dentro de otra ya
    # presente, basta con escanear la raíz superior para no recorrer dos veces.
    raices_norm: list[str] = []
    vistos_r: set[str] = set()
    for raw in raices_raw:
        nr = Catalog._norm_folder(raw)
        k = os.path.normcase(nr)
        if k not in vistos_r:
            vistos_r.add(k)
            raices_norm.append(nr)
    raices_norm.sort(key=lambda s: len(os.path.normcase(s)))
    raices_min: list[str] = []
    for r in raices_norm:
        if any(Catalog._en_carpeta(r, sup) for sup in raices_min):
            continue
        raices_min.append(r)

    montadas: list[str] = []
    desmontadas: list[str] = []
    for r in raices_min:
        try:
            if Path(r).is_dir():
                montadas.append(r)
            else:
                desmontadas.append(r)
        except OSError:
            desmontadas.append(r)

    stats = {
        "agregados": 0,
        "eliminados": 0,
        "actualizados": 0,
        "carpetas_revisadas": len(montadas),
        "omitidas_desmontadas": desmontadas,
        "cancelado": False,
        "duracion_s": 0.0,
    }
    if not montadas:
        stats["duracion_s"] = round(time.monotonic() - t0, 3)
        return stats

    if reportar:
        reportar(0, len(montadas), f"Comprobando cambios en {len(montadas)} carpeta(s)…")

    excluidas_raw = [c["ruta"] for c in cat.list_excluded_folders()] if hasattr(cat, "list_excluded_folders") else []
    try:
        for tr_row in cat.con.execute(
            "SELECT path FROM trashed_folders"
        ).fetchall():
            if tr_row["path"]:
                excluidas_raw.append(str(tr_row["path"]))
    except Exception:
        pass
    excluidas = excluidas_raw
    if carpetas is not None and excluidas_raw:
        # Si el usuario pidió sincronizar explícitamente una carpeta, solo omitir
        # subcarpetas estrictas excluidas dentro de ella (no la carpeta pedida en sí).
        excluidas = [
            ex for ex in excluidas_raw
            if not any(Catalog._en_carpeta(mz, ex) for mz in montadas)
        ]

    # 1) Escanear disco en las raíces montadas (podando subcarpetas desvinculadas)
    en_disco: dict[str, tuple[str, float, int, bool]] = {}
    for idx, raiz in enumerate(montadas, start=1):
        if cancelar and cancelar():
            stats["cancelado"] = True
            stats["duracion_s"] = round(time.monotonic() - t0, 3)
            return stats
        if reportar:
            reportar(idx - 1, len(montadas), f"Escaneando {raiz}…")
        parcial = _escanear_raiz(Path(raiz), excluidas=excluidas, cancelar=cancelar)
        en_disco.update(parcial)

    if cancelar and cancelar():
        stats["cancelado"] = True
        stats["duracion_s"] = round(time.monotonic() - t0, 3)
        return stats

    # 2) Leer estado actual del catálogo filtrando por dir_path indexado
    cat.ensure_dir_paths()
    en_cat: dict[str, tuple[int, str, float | None, int | None, int]] = {}
    for mz in montadas:
        dp_base = os.path.normcase(mz.rstrip("\\/")) or os.path.normcase(mz)
        dp_esc = dp_base.replace("|", "||").replace("%", "|%").replace("_", "|_")
        for r in cat.con.execute(
            "SELECT id, path, mtime, size, in_trash FROM files "
            "WHERE dir_path = ? OR dir_path LIKE ? ESCAPE '|'",
            (dp_base, dp_esc + os.sep + "%"),
        ):
            ruta_db = str(r["path"])
            if Catalog._en_carpeta(ruta_db, mz):
                k = os.path.normcase(os.path.normpath(ruta_db))
                en_cat[k] = (
                    int(r["id"]),
                    ruta_db,
                    float(r["mtime"]) if r["mtime"] is not None else None,
                    int(r["size"]) if r["size"] is not None else None,
                    int(r["in_trash"] or 0),
                )

    # 3) Calcular diferencias: nuevos, eliminados (solo activos ausentes en disco) y modificados
    nuevos_rutas: list[tuple[str, float, int, bool]] = []
    modificados: list[tuple[int, str, float, int]] = []
    for k, (ruta_real, mtime_d, size_d, es_vid) in en_disco.items():
        prev = en_cat.get(k)
        if prev is None:
            nuevos_rutas.append((ruta_real, mtime_d, size_d, es_vid))
        else:
            fid, _ruta_db, mtime_db, size_db, _in_tr = prev
            cambio_mtime = (mtime_db is None) or abs(mtime_d - mtime_db) > 1.5
            cambio_size = (size_db is None) or (size_d != size_db)
            if cambio_mtime or cambio_size:
                modificados.append((fid, ruta_real, mtime_d, size_d))

    desaparecidos_ids: list[int] = []
    for k, (fid, ruta_db, _mt, _sz, in_tr) in en_cat.items():
        if k in en_disco:
            continue
        if in_tr:
            continue  # respetar retención de papelera hasta vaciado o restauración
        # Doble comprobación física antes de retirar la fila del catálogo
        try:
            if Path(ruta_db).is_file():
                continue
        except OSError:
            pass
        desaparecidos_ids.append(fid)

    # 4) Insertar nuevos en lotes (leyendo dimensiones EXIF rápidas en paralelo)
    total_tarea = len(montadas) + len(nuevos_rutas)  # E06: total de la tarea desde el escaneo
    if nuevos_rutas and not (cancelar and cancelar()):
        if reportar and total_tarea > 0:
            reportar(len(montadas), total_tarea,
                     f"Registrando {len(nuevos_rutas)} archivo(s) nuevo(s)…")
        workers = max(4, min(10, (os.cpu_count() or 8) // 2))

        def _prep_nuevo(tupla):
            ruta_real, mtime_d, size_d, es_vid = tupla
            try:
                st, ev, w, h = _leer_meta_rapida(Path(ruta_real))
                return (ruta_real, int(ev), w, h, float(st.st_mtime), int(st.st_size), dir_path_de(ruta_real))
            except OSError:
                return (ruta_real, int(es_vid), None, None, mtime_d, size_d, dir_path_de(ruta_real))

        now = time.time()
        from ..engines import rust_bridge
        if rust_bridge.rust_disponible():
            for i0 in range(0, len(nuevos_rutas), _LOTE_INSERT):
                if cancelar and cancelar():
                    stats["cancelado"] = True
                    break
                trozo = nuevos_rutas[i0:i0 + _LOTE_INSERT]
                dims = rust_bridge.probe_image_dims_batch([t[0] for t in trozo])
                with cat.transaccion_indexado():
                    for (ruta_real, mtime_d, size_d, es_vid), (w, h) in zip(trozo, dims):
                        cur = cat.con.execute(
                            "INSERT OR IGNORE INTO files"
                            "(path, is_video, width, height, mtime, size, dir_path, added_at) "
                            "VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                            (ruta_real, int(es_vid), w, h, mtime_d, size_d, dir_path_de(ruta_real), now),
                        )
                        if cur.rowcount:
                            stats["agregados"] += 1
                # E06: cada lote avanza la barra sobre el total de la tarea (antes se congelaba).
                if reportar and total_tarea > 0:
                    reportar(len(montadas) + i0 + len(trozo), total_tarea, "Registrando nuevos…")
        else:
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="sync-meta") as pool:
                for i0 in range(0, len(nuevos_rutas), _LOTE_INSERT):
                    if cancelar and cancelar():
                        stats["cancelado"] = True
                        break
                    lote = list(pool.map(_prep_nuevo, nuevos_rutas[i0:i0 + _LOTE_INSERT]))
                    with cat.transaccion_indexado():
                        for ruta_real, ev, w, h, mt, sz, dp in lote:
                            cur = cat.con.execute(
                                "INSERT OR IGNORE INTO files"
                                "(path, is_video, width, height, mtime, size, dir_path, added_at) "
                                "VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                                (ruta_real, ev, w, h, mt, sz, dp, now),
                            )
                            if cur.rowcount:
                                stats["agregados"] += 1
                    # E06: cada lote avanza la barra sobre el total de la tarea.
                    if reportar and total_tarea > 0:
                        reportar(len(montadas) + i0 + len(lote), total_tarea, "Registrando nuevos…")

    # 5) Actualizar modificados
    if modificados and not stats["cancelado"]:
        with cat.transaccion_indexado():
            for fid, ruta_real, mtime_d, size_d in modificados:
                cat.con.execute(
                    "UPDATE files SET mtime=?, size=?, dir_path=?, width=NULL, height=NULL, duration=NULL "
                    "WHERE id=?",
                    (mtime_d, size_d, dir_path_de(ruta_real), fid),
                )
        stats["actualizados"] = len(modificados)

    # 6) Retirar desaparecidos del catálogo
    if desaparecidos_ids and not stats["cancelado"]:
        _limpiar_filas_desaparecidas(cat, desaparecidos_ids)
        stats["eliminados"] = len(desaparecidos_ids)

    if reportar and not stats["cancelado"] and total_tarea > 0:
        # E06: el cierre va sobre el total real de la tarea (antes reportar(1, 1) saltaba a 100 %).
        reportar(total_tarea, total_tarea,
                 f"Sincronización completa: +{stats['agregados']} nuevos · "
                 f"-{stats['eliminados']} eliminados · {stats['actualizados']} modificados")
    stats["duracion_s"] = round(time.monotonic() - t0, 3)
    return stats
