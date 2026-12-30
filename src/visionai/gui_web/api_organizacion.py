"""Mixin de acciones sobre archivos, papelera, etiquetas, álbumes y temáticas (Fase 7)."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import sys
import threading
import time
import unicodedata


class _NopLock:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

_TEMATICA_EXPR = "CASE WHEN o.file_id IS NOT NULL THEN o.tematica ELSE a.category END"


def _rol_carpeta_fv(nombre: str) -> str | None:
    """Identifica si una subcarpeta se llama «Fotos» o «Vídeos/Videos» (sin tildes ni mayúsculas)."""
    norm = unicodedata.normalize("NFKD", str(nombre or "").strip())
    limpio = "".join(c for c in norm if not unicodedata.combining(c)).lower()
    if limpio in ("fotos", "foto", "photos", "photo"):
        return "fotos"
    if limpio in ("videos", "video"):
        return "videos"
    return None


def _agrupar_fotos_videos(lista: list[dict]) -> list[dict]:
    """Si una carpeta solo contiene subcarpeta de Fotos, solo de Vídeos/Videos,
    o ambas (sin archivos sueltos directos ni otras subcarpetas hermanas),
    agrupa bajo una sola entrada con el nombre de la carpeta padre (`agrupada_fv=True`)."""
    if not lista:
        return lista
    por_norm = {os.path.normcase(c["ruta"]): c for c in lista}
    # Registrar todos los hijos directos (incluidos ancestros intermedios) de cada carpeta padre
    hijos_por_padre: dict[str, set[str]] = {}
    for c in lista:
        actual = c["ruta"]
        while True:
            padre = os.path.dirname(actual)
            if not padre or os.path.normcase(padre) == os.path.normcase(actual):
                break
            p_norm = os.path.normcase(padre)
            hijos_por_padre.setdefault(p_norm, set()).add(os.path.normcase(actual))
            actual = padre

    fusionados_hijos: set[str] = set()
    agrupados: list[dict] = []
    for p_norm, hijos in hijos_por_padre.items():
        if not (1 <= len(hijos) <= 2):
            continue
        # La carpeta padre no debe tener archivos directos ni subcarpetas dentro de Fotos/Videos
        if p_norm in por_norm:
            continue
        if any(h not in por_norm for h in hijos):
            continue
        if any(h in hijos_por_padre for h in hijos):
            continue
        cs = [por_norm[h] for h in sorted(hijos)]
        roles = [_rol_carpeta_fv(c["nombre"]) for c in cs]
        if any(r is None for r in roles):
            continue
        if len(cs) == 2 and set(roles) != {"fotos", "videos"}:
            continue
        ruta_padre = (os.path.dirname(cs[0]["ruta"]) or "").rstrip("\\/") or os.path.dirname(cs[0]["ruta"])
        nombre_padre = os.path.basename(ruta_padre)
        # No colapsar una carpeta de primer nivel (p. ej. F:\Fotos) sobre la raíz de la unidad (F:\)
        if not ruta_padre or not nombre_padre:
            continue
        abuelo = os.path.dirname(ruta_padre)
        # Intercalar portadas de las subcarpetas (máximo 4)
        ports: list[int] = []
        listas_p = [list(c.get("portadas") or []) for c in cs]
        for i in range(4):
            for lp in listas_p:
                if i < len(lp) and len(ports) < 4:
                    ports.append(lp[i])
        agrupados.append({
            "ruta": ruta_padre,
            "nombre": nombre_padre,
            "padre": abuelo,
            "fotos": sum(int(c["fotos"]) for c in cs),
            "videos": sum(int(c["videos"]) for c in cs),
            "total": sum(int(c["total"]) for c in cs),
            "bytes": sum(int(c["bytes"]) for c in cs),
            "portadas": ports[:4],
            "ultima_mtime": max(float(c["ultima_mtime"]) for c in cs),
            "agrupada_fv": True,
        })
        fusionados_hijos.update(hijos)

    if not fusionados_hijos:
        return lista
    salida = [c for c in lista if os.path.normcase(c["ruta"]) not in fusionados_hijos]
    salida.extend(agrupados)
    return salida


def _ruta_fs(ruta: str) -> str:
    """Devuelve ruta segura para Windows incluso si supera MAX_PATH (260 chars)."""
    s = str(ruta or "")
    if sys.platform == "win32" and len(s) >= 248 and not s.startswith("\\\\?\\"):
        abs_p = os.path.abspath(s)
        if abs_p.startswith("\\\\"):
            return "\\\\?\\UNC\\" + abs_p[2:]
        return "\\\\?\\" + abs_p
    return s


def _unidad_montada(ruta: str) -> bool:
    """En Windows comprueba si la unidad (p. ej. F:\\) está montada y accesible."""
    if sys.platform != "win32":
        return True
    unidad, _ = os.path.splitdrive(str(ruta or ""))
    if not unidad:
        return True
    return os.path.exists(unidad + os.sep)


def _sha256_ruta(ruta: str) -> str:
    h = hashlib.sha256()
    with open(_ruta_fs(ruta), "rb") as fh:
        for bloque in iter(lambda: fh.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def _eliminar_archivo_fisico(ruta: str, st_actual) -> None:
    """Borra un archivo del disco manejando atributos de solo lectura y bloqueos breves en Windows."""
    ruta_fs = _ruta_fs(ruta)
    intentos = (0.0, 0.15, 0.35)
    ultimo_err: OSError | None = None
    chmod_intentado = False
    for pausa in intentos:
        if pausa > 0:
            time.sleep(pausa)
        try:
            os.remove(ruta_fs)
            return
        except FileNotFoundError:
            return
        except PermissionError as exc:
            # En Windows, archivos marcados como «solo lectura» (iCloud/Takeout/SD)
            # lanzan PermissionError (WinError 5): quitar solo lectura y reintentar.
            es_solo_lectura = (
                st_actual is not None
                and not (int(st_actual.st_mode) & stat.S_IWRITE)
            )
            if es_solo_lectura and not chmod_intentado:
                chmod_intentado = True
                try:
                    os.chmod(ruta_fs, stat.S_IWRITE | stat.S_IREAD)
                    os.remove(ruta_fs)
                    return
                except FileNotFoundError:
                    return
                except OSError as exc2:
                    ultimo_err = exc2
                    break
            # WinError 32 (sharing violation: vídeo/miniatura recién cerrado): reintentar brevemente
            if getattr(exc, "winerror", None) == 32:
                ultimo_err = exc
                continue
            raise
        except OSError as exc:
            if getattr(exc, "winerror", None) == 32:
                ultimo_err = exc
                continue
            raise
    if ultimo_err is not None:
        raise ultimo_err


class ApiOrganizacionMixin:
    """Favoritos, papelera, deshacer, etiquetas, álbumes y temáticas editables."""

    def favorito(self, ids, valor) -> dict:
        lista = list(dict.fromkeys(int(i) for i in (ids or [])))
        nuevo = bool(valor)
        with self._cat() as cat:
            cambios = []
            for i in range(0, len(lista), 900):
                lote = lista[i:i + 900]
                ph = ",".join("?" * len(lote))
                for r in cat.con.execute(
                    f"SELECT id, favorite FROM files WHERE id IN ({ph})", lote
                ).fetchall():
                    prev = bool(r["favorite"])
                    if prev != nuevo:
                        cambios.append({"file_id": int(r["id"]), "prev": prev})
            n = cat.set_favorites(lista, nuevo)
            if cambios:
                cat.record_correction(
                    "favorite_batch",
                    payload={"cambios": cambios, "valor": nuevo},
                )
        return {"ok": True, "n": n}

    def blur18_marcar(self, ids, valor) -> dict:
        """B01: marca/quita el blur «+18» en lote. Solo presentación (CSS); los originales
        y las miniaturas en caché nunca se tocan. Deshacible con Ctrl+Z."""
        lista = list(dict.fromkeys(int(i) for i in (ids or [])))
        nuevo = bool(valor)
        with self._cat() as cat:
            cambios = []
            for i in range(0, len(lista), 900):
                lote = lista[i:i + 900]
                ph = ",".join("?" * len(lote))
                for r in cat.con.execute(
                    f"SELECT id, blur18 FROM files WHERE id IN ({ph})", lote
                ).fetchall():
                    prev = bool(r["blur18"])
                    if prev != nuevo:
                        cambios.append({"file_id": int(r["id"]), "prev": prev})
            n = cat.set_blur18(lista, nuevo)
            if cambios:
                cat.record_correction(
                    "blur18_batch",
                    payload={"cambios": cambios, "valor": nuevo},
                )
        self._invalidar_caches_catalogo(limpiar_dups=False)
        return {"ok": True, "n": n, "valor": nuevo}

    def blur18_marcar_personas(self, person_ids, valor) -> dict:
        """B01: marca o quita el blur «+18» en todos los archivos activos asociados
        a una o varias personas. Un solo registro «Deshacer» (Ctrl+Z) lo revierte."""
        pids = sorted({int(p) for p in (person_ids or []) if p is not None})
        nuevo = bool(valor)
        if not pids:
            return {"ok": True, "n": 0, "valor": nuevo, "personas": 0}
        file_ids: list[int] = []
        vistos: set[int] = set()
        with self._cat() as cat:
            for i in range(0, len(pids), 900):
                lote = pids[i:i + 900]
                ph = ",".join("?" * len(lote))
                for r in cat.con.execute(
                    f"SELECT DISTINCT fl.file_id "
                    f"FROM face_links fl "
                    f"JOIN files f ON f.id = fl.file_id "
                    f"WHERE fl.person_id IN ({ph}) AND fl.state != 'rejected' AND f.in_trash = 0",
                    lote,
                ).fetchall():
                    fid = int(r["file_id"])
                    if fid not in vistos:
                        vistos.add(fid)
                        file_ids.append(fid)
        res = self.blur18_marcar(file_ids, nuevo)
        res["personas"] = len(pids)
        return res

    def blur18_marcar_carpetas(self, rutas_carpetas=None, rutas_archivos=None, valor=True) -> dict:
        """B01: marca o quita el blur «+18» en todos los archivos activos (recursivamente)
        de una o varias carpetas vinculadas y/o archivos sueltos. Deshacible con Ctrl+Z."""
        nuevo = bool(valor)
        carps = [str(r) for r in (rutas_carpetas or []) if r]
        archs = [str(r) for r in (rutas_archivos or []) if r]
        if not carps and not archs:
            return {"ok": True, "n": 0, "valor": nuevo, "carpetas": 0, "archivos": 0}
        res_ids = self.gestor_resolver_ids(archs, carps)
        ids = (res_ids.get("ids") or []) if isinstance(res_ids, dict) else []
        res = self.blur18_marcar(ids, nuevo)
        res["carpetas"] = len(carps)
        res["archivos"] = len(archs)
        return res

    def papelera(self, ids) -> dict:
        lista = list(dict.fromkeys(int(i) for i in (ids or [])))
        with self._cat() as cat:
            movidos = []
            for i in range(0, len(lista), 900):
                lote = lista[i:i + 900]
                ph = ",".join("?" * len(lote))
                for r in cat.con.execute(
                    f"SELECT id FROM files WHERE in_trash=0 AND id IN ({ph})", lote
                ).fetchall():
                    movidos.append(int(r["id"]))
            n = cat.trash_files(lista)
            if movidos:
                cat.record_correction(
                    "trash_batch",
                    payload={"file_ids": movidos, "carpetas": []},
                )
        self._invalidar_caches_catalogo(limpiar_dups=False)
        return {"ok": True, "n": n, "mensaje": f"{n} archivo(s) en la papelera (recuperables 30 días)."}

    def restaurar(self, ids) -> dict:
        lista = [int(i) for i in (ids or [])]
        pap_lock = getattr(self, "_papelera_lock", None)
        ctx_lock = pap_lock if pap_lock is not None else _NopLock()
        with ctx_lock, self._cat() as cat:
            n = cat.restore_files(lista)
            # Si algún archivo restaurado pertenecía a una carpeta enviada a la papelera, reactivarla
            if lista:
                try:
                    trows = cat.con.execute("SELECT path FROM trashed_folders").fetchall()
                    if trows:
                        ph = ",".join("?" * len(lista))
                        fpaths = [
                            os.path.normcase(r["path"])
                            for r in cat.con.execute(f"SELECT path FROM files WHERE id IN ({ph})", lista).fetchall()
                        ]
                        quitar = []
                        for tr in trows:
                            tp = str(tr["path"] or "")
                            tn = os.path.normcase(tp.rstrip("\\/"))
                            if any(fp == tn or fp.startswith(tn + "\\") or fp.startswith(tn + "/") for fp in fpaths):
                                quitar.append((tp,))
                        if quitar:
                            cat.con.executemany("DELETE FROM trashed_folders WHERE path=?", quitar)
                            cat.con.commit()
                except sqlite3.Error:
                    pass
        self._invalidar_caches_catalogo(limpiar_dups=False)
        return {"ok": True, "n": n}

    def papelera_instantanea(self) -> dict:
        """Devuelve conteo real, ids y firma SHA-256 de la papelera actual (P02)."""
        with self._papelera_lock:
            with self._cat() as cat:
                reconciliados = self._reintentar_purgas_pendientes(cat)
                snap = cat.trash_snapshot()
        if reconciliados:
            self._invalidar_caches_catalogo()
        return {"ok": True, **snap}

    def vaciar_papelera(self) -> dict:
        with self._cat() as cat:
            ids = cat.purge_trashed()
        self._bytes_cache = None
        self._bytes_extra = {}
        self._dups = None
        self._sim_cache = None
        self._keeps = None
        self._keeps_hashes = None
        if hasattr(self, "_tematica_orden_cache"):
            self._tematica_orden_cache = None
        if hasattr(self, "_dups_filtrado_cache"):
            self._dups_filtrado_cache = None
        return {"ok": True, "n": len(ids),
                "mensaje": f"{len(ids)} archivo(s) retirados del catálogo. Los originales en disco no se tocaron."}

    def _ruta_purga_pendiente(self) -> Path:
        return self.salida / "papelera_pendiente_purga.json"

    def _leer_purga_pendiente(self) -> list[int]:
        try:
            raw = json.loads(self._ruta_purga_pendiente().read_text(encoding="utf-8"))
            if isinstance(raw, list):
                return [int(x) for x in raw if str(x).strip().isdigit()]
        except (OSError, ValueError):
            pass
        return []

    def _guardar_purga_pendiente(self, fids: list[int]) -> None:
        ruta = self._ruta_purga_pendiente()
        limpios = list(dict.fromkeys(int(x) for x in fids))
        try:
            if not limpios:
                if ruta.exists():
                    ruta.unlink()
            else:
                self.salida.mkdir(parents=True, exist_ok=True)
                tmp = ruta.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(limpios), encoding="utf-8")
                os.replace(tmp, ruta)
        except OSError:
            pass

    def _reintentar_purgas_pendientes(self, cat) -> list[int]:
        pend = self._leer_purga_pendiente()
        if not pend:
            return []
        try:
            cat.purge_files_lote(pend)
            self._guardar_purga_pendiente([])
            return pend
        except sqlite3.Error:
            return []

    def papelera_estado_vaciado(self) -> dict:
        """Devuelve el estado y último resultado del vaciado en segundo plano de la papelera."""
        lock = getattr(self, "_papelera_bg_lock", None)
        if lock is None:
            return {"ok": True, "activa": False, "ultimo_resultado": None,
                    "pendientes_catalogo": len(self._leer_purga_pendiente())}
        with lock:
            est = dict(getattr(self, "_papelera_bg_estado", {"activa": False, "ultimo_resultado": None}))
        est["ok"] = True
        est["pendientes_catalogo"] = len(self._leer_purga_pendiente())
        return est

    def _borrar_lote_papelera(self, ids=None, firma=None, *, reportar=None, cancelar=None) -> dict:
        """Núcleo del borrado PERMANENTE de la papelera (con verificación P01/P02,
        serialización frente a restauraciones, recuperación de purgas pendientes y
        distinción explícita entre fallo de disco y limpieza de catálogo pendiente)."""
        ids = None if ids is None else [int(i) for i in ids]
        borrados: list[int] = []
        bytes_borrados = 0
        fallidos: list[dict] = []
        pendientes_catalogo: list[dict] = []
        cancelado = False
        pap_lock = getattr(self, "_papelera_lock", None)
        ctx_lock = pap_lock if pap_lock is not None else _NopLock()
        with ctx_lock, self._cat() as cat:
            # Reintentar primero cualquier purga cuyo original ya fue eliminado del disco antes.
            recuperados = self._reintentar_purgas_pendientes(cat)
            if recuperados:
                borrados.extend(recuperados)
            if firma is not None:
                snap = cat.trash_snapshot()
                if snap["firma"] != str(firma):
                    return {
                        "ok": False,
                        "motivo": "papelera_modificada",
                        "borrados": borrados,
                        "fallidos": [],
                        "pendientes_catalogo": [],
                        "bytes_borrados": 0,
                        "total_actual": snap["total"],
                        "mensaje": "La papelera cambió antes de confirmar; revisa la lista e inténtalo de nuevo.",
                    }
            if ids is None:
                ids = [int(r["id"]) for r in cat.list_trash()]
            total = len(ids)
            if reportar and total > 0:  # E07: papelera vacía no debe emitir 0/0 («4 %» falso)
                reportar(0, total, f"Verificando y borrando {total} archivo(s) del disco…")
            # Prefetch de metadatos en lotes (evita N consultas SELECT individuales)
            filas_map: dict[int, sqlite3.Row] = {}
            for i0 in range(0, len(ids), 900):
                trozo = ids[i0:i0 + 900]
                ph = ",".join("?" * len(trozo))
                for fila in cat.con.execute(
                    f"SELECT id, path, in_trash, size, mtime, hash, "
                    f"trash_size, trash_mtime_ns, trash_hash FROM files WHERE id IN ({ph})",
                    trozo,
                ).fetchall():
                    filas_map[int(fila["id"])] = fila

            pendientes_purga: list[tuple[int, str]] = []

            def _volcar_purga() -> None:
                if not pendientes_purga:
                    return
                lote_ids = [pfid for pfid, _ in pendientes_purga]
                try:
                    cat.purge_files_lote(lote_ids)
                    borrados.extend(lote_ids)
                except sqlite3.Error as e:
                    # El original YA fue borrado del disco: no reportarlo como fallo
                    # intacto en papelera, registrar como limpieza de catálogo pendiente.
                    prev_pend = self._leer_purga_pendiente()
                    self._guardar_purga_pendiente(prev_pend + lote_ids)
                    for pfid, pruta in pendientes_purga:
                        pendientes_catalogo.append({
                            "id": pfid,
                            "ruta": pruta,
                            "motivo": "original_borrado_catalogo_pendiente",
                            "detalle": str(e),
                        })
                pendientes_purga.clear()

            for idx, fid in enumerate(ids, start=1):
                if cancelar and cancelar():
                    cancelado = True
                    break
                if reportar and (idx == 1 or idx == total or idx % 10 == 0):
                    reportar(idx - 1, total, f"Borrando del disco {idx}/{total}…")
                fila = filas_map.get(fid)
                if fila is None:
                    fallidos.append({"id": fid, "ruta": "", "motivo": "no_existe"})
                    continue
                if not fila["in_trash"]:
                    fallidos.append({"id": fid, "ruta": fila["path"],
                                     "motivo": "no_en_papelera"})
                    continue
                ruta = fila["path"]
                ruta_fs = _ruta_fs(ruta)
                ya_no_esta = False
                try:
                    st = os.stat(ruta_fs)
                except FileNotFoundError:
                    if not _unidad_montada(ruta):
                        fallidos.append({"id": fid, "ruta": ruta, "motivo": "unidad_no_disponible"})
                        continue
                    st = None
                    ya_no_esta = True
                except OSError as e:
                    fallidos.append({"id": fid, "ruta": ruta, "motivo": str(e)})
                    continue

                if not ya_no_esta and st is not None:
                    exp_size = fila["trash_size"] if fila["trash_size"] is not None else fila["size"]
                    exp_mtime_ns = fila["trash_mtime_ns"]
                    exp_mtime = fila["mtime"]
                    exp_hash = (fila["trash_hash"] or fila["hash"] or "").strip() or None

                    if exp_size is None and exp_mtime_ns is None and exp_mtime is None and exp_hash is None:
                        fallidos.append({"id": fid, "ruta": ruta, "motivo": "identidad_desconocida"})
                        continue
                    if exp_size is not None and int(st.st_size) != int(exp_size):
                        fallidos.append({"id": fid, "ruta": ruta, "motivo": "archivo_modificado"})
                        continue
                    if exp_mtime_ns is not None:
                        if int(st.st_mtime_ns) != int(exp_mtime_ns):
                            fallidos.append({"id": fid, "ruta": ruta, "motivo": "archivo_modificado"})
                            continue
                    elif exp_mtime is not None and abs(float(st.st_mtime) - float(exp_mtime)) > 1.0:
                        fallidos.append({"id": fid, "ruta": ruta, "motivo": "archivo_modificado"})
                        continue
                    if exp_hash is not None:
                        try:
                            actual_hash = _sha256_ruta(ruta)
                        except FileNotFoundError:
                            ya_no_esta = True
                            actual_hash = exp_hash
                        except OSError as e:
                            fallidos.append({"id": fid, "ruta": ruta, "motivo": str(e)})
                            continue
                        if actual_hash != exp_hash:
                            fallidos.append({"id": fid, "ruta": ruta, "motivo": "archivo_reemplazado"})
                            continue

                tam_item = int(st.st_size) if st is not None else int(fila["trash_size"] or fila["size"] or 0)
                if not ya_no_esta:
                    # Comprobación final justo antes de tocar el disco (evita
                    # borrar un archivo que acaba de restaurarse concurrentemente).
                    viva = cat.con.execute("SELECT in_trash FROM files WHERE id = ?", (fid,)).fetchone()
                    if not viva or not viva["in_trash"]:
                        fallidos.append({"id": fid, "ruta": ruta, "motivo": "no_en_papelera"})
                        continue
                    try:
                        _eliminar_archivo_fisico(ruta, st)
                    except OSError as e:
                        fallidos.append({"id": fid, "ruta": ruta, "motivo": str(e)})
                        continue
                pendientes_purga.append((fid, ruta))
                bytes_borrados += tam_item
                # Purgar en bloques de 200 para que el catálogo refleje el avance
                # incluso si el usuario cancela a mitad de un vaciado grande.
                if len(pendientes_purga) >= 200:
                    _volcar_purga()

            _volcar_purga()

            # Limpiar carpetas enviadas a la papelera que ya quedaron vacías tras borrar del disco
            if borrados:
                try:
                    trows = cat.con.execute("SELECT path FROM trashed_folders").fetchall()
                    for tr in trows:
                        tp = str(tr["path"] or "")
                        if not tp:
                            continue
                        if not os.path.exists(tp):
                            cat.con.execute("DELETE FROM trashed_folders WHERE path=?", (tp,))
                        elif os.path.isdir(tp):
                            quedan = False
                            for _, _, fns in os.walk(tp):
                                if fns:
                                    quedan = True
                                    break
                            if not quedan:
                                try:
                                    shutil.rmtree(tp)
                                    cat.con.execute("DELETE FROM trashed_folders WHERE path=?", (tp,))
                                    cat.con.execute("DELETE FROM linked_folders WHERE path=?", (tp,))
                                except OSError:
                                    pass
                    cat.con.commit()
                except sqlite3.Error:
                    pass

        if borrados:
            self._invalidar_caches_catalogo()
        if reportar and ids:  # E07: sin ids no hay evento que emitir (nada de 0/0)
            reportar(len(borrados), len(ids), "Vaciado finalizado")
        if fallidos or pendientes_catalogo:
            n_mod = sum(1 for x in fallidos if x["motivo"] in ("archivo_modificado", "archivo_reemplazado", "identidad_desconocida"))
            n_unid = sum(1 for x in fallidos if x["motivo"] == "unidad_no_disponible")
            partes_extra = []
            if n_mod:
                partes_extra.append(f"{n_mod} omitido(s) porque el archivo en disco cambió o no pudo verificarse")
            if n_unid:
                partes_extra.append(f"{n_unid} en unidad desconectada")
            if pendientes_catalogo:
                partes_extra.append(
                    f"{len(pendientes_catalogo)} original(es) ya borrado(s) del disco con limpieza del catálogo pendiente"
                )
            extra = f" ({'; '.join(partes_extra)})" if partes_extra else ""
            if fallidos and pendientes_catalogo:
                msg = (f"{len(borrados)} archivo(s) borrado(s) permanentemente del disco; "
                       f"{len(fallidos)} con fallo y {len(pendientes_catalogo)} pendiente(s) en catálogo{extra}.")
            elif pendientes_catalogo:
                msg = (f"{len(borrados)} archivo(s) purgado(s) y {len(pendientes_catalogo)} original(es) "
                       f"borrado(s) del disco con limpieza del catálogo pendiente (se reintentará automáticamente).")
            else:
                msg = (f"{len(borrados)} archivo(s) borrado(s) permanentemente del disco; "
                       f"{len(fallidos)} con fallo{extra} (se conservan en la papelera).")
        elif cancelado:
            msg = f"Vaciado cancelado: se borraron {len(borrados)} archivo(s) antes de detenerse."
        else:
            msg = f"{len(borrados)} archivo(s) borrado(s) permanentemente del disco."
        return {
            "ok": True,
            "borrados": borrados,
            "fallidos": fallidos,
            "pendientes_catalogo": pendientes_catalogo,
            "bytes_borrados": bytes_borrados,
            "cancelado": cancelado,
            "mensaje": msg,
        }

    def papelera_borrar(self, ids=None, firma=None) -> dict:
        """Borrado PERMANENTE del disco (autorización explícita del usuario).

        Blindaje P01/P02:
        - Si se pasa `firma`, verifica que la papelera no haya cambiado desde
          la instantánea que confirmó el usuario.
        - Antes de `os.remove()`, comprueba la identidad del archivo en disco
          contra la huella guardada al enviarlo a la papelera (`trash_size`,
          `trash_mtime_ns`, `trash_hash` o metadatos del catálogo). Si el
          archivo fue reemplazado o modificado en disco, NO lo borra.
        """
        return self._borrar_lote_papelera(ids=ids, firma=firma)

    def papelera_vaciar_tarea(self, ids=None, firma=None) -> dict:
        """Vacía la papelera sin bloquearse por tareas pesadas de IA (p. ej. detección de rostros).

        - Lotes pequeños (<= 25 archivos): borrado inmediato síncrono (`directo=True`).
        - Vaciados masivos: usa el slot de progreso si está libre, o corre en un hilo
          dedicado de papelera si hay otra tarea de IA (rostros/duplicados) en curso.
        """
        ids_norm = None if ids is None else [int(i) for i in ids]
        if firma is not None:
            with self._cat() as cat:
                snap = cat.trash_snapshot()
                if snap["firma"] != str(firma):
                    return {
                        "ok": False,
                        "motivo": "papelera_modificada",
                        "borrados": [],
                        "fallidos": [],
                        "total_actual": snap["total"],
                        "mensaje": "La papelera cambió antes de confirmar; revisa la lista e inténtalo de nuevo.",
                    }

        def fn(reportar, cancelar):
            return self._borrar_lote_papelera(
                ids=ids_norm, firma=firma, reportar=reportar, cancelar=cancelar,
            )

        with self._lock:
            tarea_ocupada = bool(self._tarea["activa"])
        if not tarea_ocupada:
            return self._lanzar("papelera_vaciar", fn, "Vaciando papelera…")

        # Si hay una tarea de IA corriendo (detección de rostros, duplicados…),
        # vaciar sin bloquear al usuario: inmediato en lotes pequeños (<= 25) o en
        # hilo dedicado paralelo para lotes grandes.
        if ids_norm is not None and len(ids_norm) <= 25:
            out = self._borrar_lote_papelera(ids=ids_norm, firma=firma)
            out["directo"] = True
            return out

        import threading
        bg_lock = getattr(self, "_papelera_bg_lock", None)
        if bg_lock is None:
            bg_lock = threading.Lock()
            self._papelera_bg_lock = bg_lock
        bg_estado = getattr(self, "_papelera_bg_estado", None)
        if bg_estado is None:
            # E08: el estado incluye el avance en vivo para que la UI lo sondee con
            # papelera_estado_vaciado() y avise al terminar (o si falla).
            bg_estado = {"activa": False, "ultimo_resultado": None,
                         "hecho": 0, "total": 0, "mensaje": ""}
            self._papelera_bg_estado = bg_estado
        with bg_lock:
            if bg_estado["activa"]:
                return {"ok": False, "mensaje": "Ya se está vaciando la papelera."}
            bg_estado["activa"] = True
            bg_estado["ultimo_resultado"] = None
            bg_estado["hecho"], bg_estado["total"], bg_estado["mensaje"] = 0, 0, ""

        def _report_bg(h, t, m=""):
            with bg_lock:
                try:
                    bg_estado["hecho"] = int(h)
                    bg_estado["total"] = max(int(t or 0), 0)
                except (TypeError, ValueError):
                    pass
                if m:
                    bg_estado["mensaje"] = str(m)

        def _bg():
            res_bg = None
            try:
                res_bg = self._borrar_lote_papelera(ids=ids_norm, firma=firma,
                                                    reportar=_report_bg, cancelar=None)
            except Exception as exc:
                res_bg = {"ok": False, "borrados": [], "fallidos": [], "pendientes_catalogo": [],
                          "mensaje": f"Error al vaciar papelera: {exc}"}
            finally:
                with bg_lock:
                    bg_estado["activa"] = False
                    bg_estado["ultimo_resultado"] = res_bg

        threading.Thread(target=_bg, daemon=True, name="papelera-bg").start()
        return {
            "ok": True,
            "directo": True,
            "en_segundo_plano": True,
            "mensaje": "Vaciando papelera permanentemente en segundo plano sin interrumpir el proceso en curso…",
        }

    def deshacer(self) -> dict:
        """Revierte la última corrección registrada dentro de UNA sola transacción SQLite.

        Si cualquier paso falla, SQLite hace ROLLBACK completo y la fila en
        `corrections` permanece intacta para poder reintentar."""
        import threading
        lock = getattr(self, "_deshacer_lock", None)
        if lock is None:
            lock = threading.Lock()
            self._deshacer_lock = lock
        with lock, self._cat() as cat:
            if not cat.con.in_transaction:
                cat.con.execute("BEGIN IMMEDIATE")
            try:
                corr = cat.peek_last_correction()
                if corr is None:
                    cat.con.rollback()
                    return {"ok": False, "mensaje": "No hay correcciones que deshacer."}
                cid = int(corr["id"])
                kind = corr["kind"]
                if kind not in (
                    "face_assign", "face_reject", "tag_batch", "person_merge",
                    "tematica_override", "trash_batch", "favorite_batch", "blur18_batch",
                ):
                    cat.con.rollback()
                    return {"ok": False, "mensaje": f"Corrección no reconocida ({kind})."}
                payload = corr.get("payload") or {}
                cambios = payload.get("cambios", [])
                if kind in ("face_assign", "face_reject"):
                    for pe in (payload.get("personas_eliminadas") or []):
                        if isinstance(pe, dict) and pe.get("id") is not None:
                            cat.con.execute(
                                "INSERT OR IGNORE INTO persons(id, name, created_at) VALUES(?,?,?)",
                                (int(pe["id"]), pe.get("nombre"), time.time()),
                            )
                    for c in cambios:
                        if c.get("manual_creado"):
                            cat.con.execute("DELETE FROM face_links WHERE id = ?", (int(c["link_id"]),))
                        else:
                            cat.con.execute(
                                "UPDATE face_links SET person_id = ?, state = ? WHERE id = ?",
                                (c["prev_person_id"], c["prev_state"], int(c["link_id"])),
                            )
                    msg = "Corrección facial deshecha."
                elif kind == "tag_batch":
                    for c in cambios:
                        if c.get("prev"):
                            cat.con.execute(
                                "INSERT OR IGNORE INTO file_tags(file_id, tag_id) VALUES(?, ?)",
                                (int(c["file_id"]), int(c["tag_id"])),
                            )
                        else:
                            cat.con.execute(
                                "DELETE FROM file_tags WHERE file_id = ? AND tag_id = ?",
                                (int(c["file_id"]), int(c["tag_id"])),
                            )
                    msg = f"Cambio de etiquetas «{payload.get('etiqueta', '')}» deshecho."
                elif kind == "tematica_override":
                    for c in cambios:
                        fid_c = int(c["file_id"])
                        if bool(c.get("had_override")):
                            cat.con.execute(
                                "INSERT OR REPLACE INTO file_tematica_override(file_id, tematica, updated_at) "
                                "VALUES(?, ?, ?)",
                                (fid_c, c.get("prev_tematica"), time.time()),
                            )
                        else:
                            cat.con.execute(
                                "DELETE FROM file_tematica_override WHERE file_id = ?",
                                (fid_c,),
                            )
                    msg = "Cambio de temática deshecho."
                elif kind == "trash_batch":
                    fids = [int(i) for i in (payload.get("file_ids") or [])]
                    carps = [str(p) for p in (payload.get("carpetas") or []) if p]
                    n_rest = 0
                    for i in range(0, len(fids), 500):
                        lote = fids[i:i + 500]
                        ph = ",".join("?" * len(lote))
                        cur = cat.con.execute(
                            f"UPDATE files SET in_trash = 0, trash_at = NULL, "
                            f"trash_mtime_ns = NULL, trash_size = NULL, trash_hash = NULL "
                            f"WHERE id IN ({ph}) AND in_trash = 1",
                            lote,
                        )
                        n_rest += max(0, cur.rowcount)
                    if carps:
                        cat.con.executemany(
                            "DELETE FROM trashed_folders WHERE path=?",
                            [(c,) for c in carps],
                        )
                    if carps:
                        msg = f"Se restauraron {len(carps)} carpeta(s) y {n_rest} archivo(s) de la papelera."
                    else:
                        msg = f"Se restauraron {n_rest} archivo(s) de la papelera."
                elif kind == "favorite_batch":
                    for c in cambios:
                        cat.con.execute(
                            "UPDATE files SET favorite=? WHERE id=?",
                            (1 if c.get("prev") else 0, int(c["file_id"])),
                        )
                    msg = "Cambio de favoritos deshecho."
                elif kind == "blur18_batch":
                    for c in cambios:
                        cat.con.execute(
                            "UPDATE files SET blur18=? WHERE id=?",
                            (1 if c.get("prev") else 0, int(c["file_id"])),
                        )
                    msg = "Cambio de marca +18 deshecho."
                else:
                    origenes = payload.get("origenes")
                    if not origenes:
                        origenes = [{
                            "id": payload.get("origen_id"),
                            "nombre": payload.get("origen_nombre"),
                            "cover_file_id": payload.get("origen_cover_file_id"),
                            "cover_bbox": payload.get("origen_cover_bbox"),
                        }]
                    for o in origenes:
                        if o.get("id") is None:
                            continue
                        cat.con.execute(
                            "INSERT OR IGNORE INTO persons(id, name, created_at, cover_file_id, cover_bbox) "
                            "VALUES(?,?,?,?,?)",
                            (
                                o["id"], o.get("nombre"), time.time(),
                                o.get("cover_file_id"), o.get("cover_bbox"),
                            ),
                        )
                    if "destino_cover_file_id_anterior" in payload:
                        cat.con.execute(
                            "UPDATE persons SET name=?, cover_file_id=?, cover_bbox=? WHERE id=?",
                            (
                                payload.get("destino_nombre_anterior"),
                                payload.get("destino_cover_file_id_anterior"),
                                payload.get("destino_cover_bbox_anterior"),
                                payload.get("destino_id"),
                            ),
                        )
                    else:
                        cat.con.execute(
                            "UPDATE persons SET name=? WHERE id=?",
                            (payload.get("destino_nombre_anterior"), payload.get("destino_id")),
                        )
                    for c in cambios:
                        cat.con.execute(
                            "UPDATE face_links SET person_id = ?, state = ? WHERE id = ?",
                            (c["prev_person_id"], c["prev_state"], int(c["link_id"])),
                        )
                    msg = "Fusión de personas deshecha."
                # Sólo eliminar del historial tras aplicar TODAS las restauraciones
                cat.con.execute("DELETE FROM corrections WHERE id = ?", (cid,))
                cat.con.commit()
            except sqlite3.Error as exc:
                try:
                    cat.con.rollback()
                except sqlite3.Error:
                    pass
                return {"ok": False, "mensaje": f"No se pudo deshacer el cambio (historial intacto): {exc}"}
        self._invalidar_caches_catalogo(limpiar_dups=False)
        return {"ok": True, "mensaje": msg}

    # --- etiquetas (ETQ) ---------------------------------------------------------------
    def etiquetas_lista(self) -> list:
        with self._cat() as cat:
            return [{"id": int(r["id"]), "nombre": r["name"], "tipo": r["kind"], "n": int(r["n"])}
                    for r in cat.con.execute(
                        "SELECT t.id, t.name, t.kind, COUNT(f.id) n FROM tags t "
                        "LEFT JOIN file_tags ft ON ft.tag_id=t.id "
                        "LEFT JOIN files f ON f.id=ft.file_id AND f.in_trash=0 "
                        "GROUP BY t.id ORDER BY n DESC, t.name COLLATE NOCASE")]

    def etiquetar(self, ids, etiqueta, quitar=False) -> dict:
        nombre = str(etiqueta or "").strip()
        ids = [int(i) for i in (ids or [])]
        if not nombre:
            return {"ok": False, "mensaje": "Indica una etiqueta."}
        if not ids:
            return {"ok": False, "mensaje": "No hay archivos seleccionados."}
        with self._cat() as cat:
            tag_id = cat.get_or_create_tag(nombre, kind="manual")
            cambios = []
            for fid in ids:
                prev = cat.con.execute("SELECT 1 FROM file_tags WHERE file_id=? AND tag_id=?",
                                       (fid, tag_id)).fetchone() is not None
                if quitar and prev:
                    cat.untag_file(fid, tag_id)
                    cambios.append({"file_id": fid, "tag_id": tag_id, "prev": True})
                elif not quitar and not prev:
                    cat.tag_file(fid, tag_id)
                    cambios.append({"file_id": fid, "tag_id": tag_id, "prev": False})
            if cambios:
                cat.record_correction("tag_batch",
                                      payload={"cambios": cambios, "etiqueta": nombre,
                                               "quitar": bool(quitar)})
        return {"ok": True, "n": len(cambios), "tag": nombre,
                "mensaje": (f"Etiqueta «{nombre}» quitada de {len(cambios)} archivo(s)."
                            if quitar else f"Etiqueta «{nombre}» añadida a {len(cambios)} archivo(s).")}

    # --- álbumes (ALB) -------------------------------------------------------------------
    def albums_lista(self) -> list:
        ocultar_b18 = hasattr(self, "_blur18_ocultar_activo") and self._blur18_ocultar_activo()
        vis_f = "f.in_trash=0 AND COALESCE(f.blur18, 0)=0" if ocultar_b18 else "f.in_trash=0"
        vis_f2 = "f2.in_trash=0 AND COALESCE(f2.blur18, 0)=0" if ocultar_b18 else "f2.in_trash=0"
        with self._cat() as cat:
            filas = cat.con.execute(
                "SELECT a.id, a.name, a.cover_file_id, "
                "CASE WHEN fc.id IS NOT NULL AND fc.in_trash=0 AND (NOT ? OR COALESCE(fc.blur18, 0)=0) THEN a.cover_file_id END AS cover_ok, "
                "COUNT(DISTINCT f.id) n, "
                "(SELECT af2.file_id FROM album_files af2 JOIN files f2 ON f2.id=af2.file_id "
                f" WHERE af2.album_id=a.id AND {vis_f2} ORDER BY af2.file_id LIMIT 1) AS primera "
                "FROM albums a "
                "LEFT JOIN files fc ON fc.id=a.cover_file_id "
                "LEFT JOIN album_files af ON af.album_id=a.id "
                f"LEFT JOIN files f ON f.id=af.file_id AND {vis_f} "
                "GROUP BY a.id ORDER BY a.name COLLATE NOCASE",
                (1 if ocultar_b18 else 0,),
            ).fetchall()
        return [{"id": int(r["id"]), "nombre": r["name"], "n": int(r["n"]),
                 "portada_id": r["cover_ok"] or r["primera"]} for r in filas]

    def album_crear(self, nombre) -> dict:
        nombre = str(nombre or "").strip()
        if not nombre:
            return {"ok": False, "mensaje": "El nombre del álbum está vacío."}
        try:
            with self._cat() as cat:
                aid = cat.create_album(nombre)
        except sqlite3.IntegrityError:
            return {"ok": False, "mensaje": f"Ya existe un álbum llamado «{nombre}»."}
        return {"ok": True, "id": aid, "nombre": nombre}

    def album_renombrar(self, album_id, nombre) -> dict:
        nombre = str(nombre or "").strip()
        if not nombre:
            return {"ok": False, "mensaje": "El nombre del álbum está vacío."}
        with self._cat() as cat:
            try:
                cat.rename_album(int(album_id), nombre)
            except sqlite3.IntegrityError:
                return {"ok": False, "mensaje": f"Ya existe un álbum llamado «{nombre}»."}
        return {"ok": True}

    def album_borrar(self, album_id) -> dict:
        with self._cat() as cat:
            cat.delete_album(int(album_id))
        return {"ok": True, "mensaje": "Álbum disuelto; las fotos no se tocaron."}

    def albums_borrar_lote(self, ids) -> dict:
        """Disuelve varios álbumes seleccionados en una sola operación (no toca las fotos)."""
        lista = list(dict.fromkeys(int(i) for i in (ids or [])))
        if not lista:
            return {"ok": False, "mensaje": "No hay álbumes seleccionados."}
        with self._cat() as cat:
            for aid in lista:
                cat.delete_album(aid)
        return {
            "ok": True,
            "n": len(lista),
            "mensaje": (f"{len(lista)} álbum disuelto; las fotos no se tocaron."
                        if len(lista) == 1
                        else f"{len(lista)} álbumes disueltos; las fotos no se tocaron."),
        }

    def album_anadir(self, ids, album_id) -> dict:
        ids_unicos = list(dict.fromkeys(int(fid) for fid in (ids or [])))
        aid = int(album_id)
        anadidos = 0
        ya_estaban = 0
        with self._cat() as cat:
            for fid in ids_unicos:
                if cat.add_to_album(aid, fid):
                    anadidos += 1
                else:
                    ya_estaban += 1
        return {"ok": True, "n": anadidos, "ya_estaban": ya_estaban}

    def album_quitar(self, ids, album_id) -> dict:
        with self._cat() as cat:
            for fid in ids:
                cat.remove_from_album(int(album_id), int(fid))
        return {"ok": True}

    def album_portada(self, album_id, file_id) -> dict:
        with self._cat() as cat:
            cat.set_album_cover(int(album_id), int(file_id))
        return {"ok": True}

    def album_ids(self, album_id) -> dict:
        """Devuelve todos los file_id activos de un álbum (para Mejorar IA por álbum)."""
        aid = int(album_id)
        with self._cat() as cat:
            alb = cat.con.execute("SELECT id, name FROM albums WHERE id=?", (aid,)).fetchone()
            if alb is None:
                return {"ok": False, "mensaje": "Ese álbum ya no existe."}
            b18_cond = " AND COALESCE(f.blur18, 0) = 0" if self._blur18_ocultar_activo() else ""
            filas = cat.con.execute(
                "SELECT f.id, f.path, f.is_video, f.width, f.height, f.duration, f.size "
                "FROM album_files af JOIN files f ON f.id=af.file_id "
                f"WHERE af.album_id=? AND f.in_trash=0{b18_cond} ORDER BY f.mtime DESC, f.id DESC",
                (aid,),
            ).fetchall()
        archivos = [{
            "id": int(r["id"]),
            "nombre": os.path.basename(r["path"] or ""),
            "ruta": r["path"],
            "video": bool(r["is_video"]),
            "ancho": r["width"],
            "alto": r["height"],
            "duracion": float(r["duration"] or 0.0),
            "tamano": r["size"],
        } for r in filas]
        return {
            "ok": True,
            "album_id": aid,
            "nombre": alb["name"],
            "ids": [a["id"] for a in archivos],
            "archivos": archivos,
            "total": len(archivos),
        }

    # --- temáticas editables (Fase 5.3) -----------------------------------------------------
    def galeria_indice_tematicas(self, filtros=None) -> dict:
        """Índice de temáticas para el orden «Temática» (barra de salto rápido)."""
        f = dict(filtros or {})
        f.pop("papelera", None)
        filtros_key = tuple(sorted(
            (k, v) for k, v in f.items() if k not in ("limite", "offset", "omitir_total", "orden")
        ))
        where, args = self._construir_filtros_listar(f)
        with self._cat() as cat:
            firma = self._cat_firma_rapida(cat)
            cache = getattr(self, "_indice_tematicas_cache", None)
            if cache is not None and cache[0] == (filtros_key, firma):
                return {"ok": True, "tematicas": [dict(t) for t in cache[1]]}
            customs = {r["name"] for r in cat.list_custom_tematicas()}
            filas = cat.con.execute(
                f"SELECT COALESCE(NULLIF(TRIM({_TEMATICA_EXPR}), ''), '') AS t, COUNT(*) n "
                f"FROM files f "
                f"LEFT JOIN analyses a ON a.file_id=f.id "
                f"LEFT JOIN file_tematica_override o ON o.file_id=f.id "
                f"WHERE {' AND '.join(where)} "
                f"GROUP BY t",
                args,
            ).fetchall()
        conteos: dict[str, int] = {r["t"]: int(r["n"]) for r in filas}
        # Mapear case-insensitive para que overrides con distinta capitalización sumen en su temática custom
        customs_ci: dict[str, str] = {c.casefold(): c for c in customs}
        conteos_norm: dict[str, int] = {}
        canon: dict[str, str] = {}
        for k, n_k in conteos.items():
            if not k:
                continue
            cf = k.casefold()
            nombre_canon = customs_ci.get(cf) or canon.get(cf) or k
            canon[cf] = nombre_canon
            conteos_norm[nombre_canon] = conteos_norm.get(nombre_canon, 0) + n_k
        q_busq = str(f.get("q") or "").strip().casefold()
        for c in customs:
            if not q_busq or q_busq in c.casefold():
                conteos_norm.setdefault(c, 0)

        def _clave_ord_tema(s: str) -> tuple:
            sf = s.casefold()
            if q_busq:
                if sf == q_busq:
                    prio = 0
                elif q_busq in sf:
                    prio = 1
                elif s in customs:
                    prio = 2
                else:
                    prio = 3
                return (prio, sf)
            return (0 if s in customs else 1, sf)

        nombres = sorted(conteos_norm.keys(), key=_clave_ord_tema)
        out = [{"nombre": n, "n": conteos_norm.get(n, 0), "custom": n in customs} for n in nombres]
        if conteos.get("", 0) > 0:
            out.append({"nombre": "", "n": conteos[""], "custom": False})
        self._indice_tematicas_cache = ((filtros_key, firma), out)
        return {"ok": True, "tematicas": [dict(t) for t in out]}

    def tematica_crear(self, nombre) -> dict:
        nombre = str(nombre or "").strip()
        if not nombre:
            return {"ok": False, "mensaje": "El nombre de la temática está vacío."}
        try:
            with self._cat() as cat:
                tid = cat.create_tematica(nombre)
        except sqlite3.IntegrityError:
            return {"ok": False, "mensaje": f"Ya existe una temática llamada «{nombre}»."}
        return {"ok": True, "id": tid, "nombre": nombre}

    def tematica_renombrar(self, nombre_actual, nombre_nuevo) -> dict:
        actual = str(nombre_actual or "").strip()
        nuevo = str(nombre_nuevo or "").strip()
        if not actual or not nuevo:
            return {"ok": False, "mensaje": "Indica el nombre actual y el nuevo nombre."}
        if actual == nuevo:
            return {"ok": True, "n": 0, "nombre": nuevo}
        try:
            with self._cat() as cat:
                n = cat.rename_tematica(actual, nuevo)
        except sqlite3.IntegrityError:
            return {"ok": False, "mensaje": f"Ya existe una temática llamada «{nuevo}»."}
        return {"ok": True, "n": n, "nombre": nuevo}

    def tematica_borrar(self, nombre) -> dict:
        nombre = str(nombre or "").strip()
        if not nombre:
            return {"ok": False, "mensaje": "No se puede borrar «Sin clasificar»."}
        with self._cat() as cat:
            n = cat.delete_tematica(nombre)
        return {"ok": True, "n": n, "mensaje": f"Temática «{nombre}» eliminada; los archivos pasaron a Sin clasificar."}

    def tematica_asignar(self, ids, nombre) -> dict:
        ids = list(dict.fromkeys(int(i) for i in (ids or [])))
        nombre = str(nombre or "").strip()
        if not ids:
            return {"ok": False, "mensaje": "No hay archivos seleccionados."}
        if not nombre:
            return {"ok": False, "mensaje": "El nombre de la temática está vacío."}
        with self._cat() as cat:
            cambios = cat.set_files_tematica(ids, nombre)
            cat.mark_files_reviewed(ids, True)
        return {"ok": True, "n": len(cambios), "nombre": nombre}

    def tematica_quitar(self, ids) -> dict:
        ids = list(dict.fromkeys(int(i) for i in (ids or [])))
        if not ids:
            return {"ok": False, "mensaje": "No hay archivos seleccionados."}
        with self._cat() as cat:
            cambios = cat.set_files_tematica(ids, None)
        return {"ok": True, "n": len(cambios)}

    def archivo_confirmar_etiquetado(self, ids, revisado=True) -> dict:
        """Da el visto bueno al etiquetado automático de la IA (o quita la marca)
        para el Modo Etiquetar de la galería."""
        ids_u = list(dict.fromkeys(int(i) for i in (ids or [])))
        if not ids_u:
            return {"ok": False, "mensaje": "No hay archivos seleccionados."}
        with self._cat() as cat:
            n = cat.mark_files_reviewed(ids_u, bool(revisado))
        return {
            "ok": True,
            "n": n,
            "revisado": bool(revisado),
            "mensaje": (f"{n} archivo(s) confirmados como revisados."
                        if revisado else f"{n} archivo(s) devueltos a pendientes de revisión."),
        }

    # --- vista Carpetas (exploración por carpetas separada de la galería) ----
    def carpetas_contenido(self) -> dict:
        """Agrupa los archivos activos por su carpeta real en disco usando el
        índice `dir_path` en SQLite + caché RAM (instantáneo incluso con 120k+ archivos)."""
        with self._cat() as cat:
            cat.ensure_dir_paths()
            rf = cat.con.execute(
                "SELECT COUNT(*) n, COALESCE(SUM(in_trash), 0) tr, COALESCE(MAX(id), 0) mx FROM files"
            ).fetchone()
            clave = (int(rf["n"]), int(rf["tr"]), int(rf["mx"]))
            cache = getattr(self, "_carpetas_cache", None)
            if cache is not None and cache[0] == clave:
                return cache[1]

            filas = cat.con.execute(
                "SELECT dir_path, MIN(path) AS muestra, "
                "COALESCE(SUM(CASE WHEN is_video=0 THEN 1 ELSE 0 END), 0) AS fotos, "
                "COALESCE(SUM(CASE WHEN is_video=1 THEN 1 ELSE 0 END), 0) AS videos, "
                "COUNT(*) AS total, "
                "COALESCE(SUM(size), 0) AS bytes, "
                "COALESCE(MAX(mtime), 0) AS ultima_mtime "
                "FROM files WHERE in_trash=0 AND dir_path IS NOT NULL AND dir_path != '' "
                "GROUP BY dir_path ORDER BY total DESC"
            ).fetchall()

            portadas: dict[str, list[int]] = {}
            for pr in cat.con.execute(
                "SELECT dir_path, id FROM ("
                "  SELECT dir_path, id, ROW_NUMBER() OVER (PARTITION BY dir_path ORDER BY mtime DESC, id DESC) AS rn "
                "  FROM files WHERE in_trash=0 AND dir_path IS NOT NULL AND dir_path != ''"
                ") WHERE rn <= 4"
            ):
                portadas.setdefault(pr["dir_path"], []).append(int(pr["id"]))

        lista = []
        for r in filas:
            dp = r["dir_path"]
            carp_real = os.path.dirname(r["muestra"] or "") or dp
            limpia = carp_real.rstrip("\\/") or carp_real
            nombre = os.path.basename(limpia) or limpia
            padre = os.path.dirname(limpia) if os.path.basename(limpia) else ""
            lista.append({
                "ruta": limpia,
                "nombre": nombre,
                "padre": padre,
                "fotos": int(r["fotos"]),
                "videos": int(r["videos"]),
                "total": int(r["total"]),
                "bytes": int(r["bytes"]),
                "portadas": portadas.get(dp, []),
                "ultima_mtime": float(r["ultima_mtime"] or 0.0),
            })
        lista = _agrupar_fotos_videos(lista)
        lista.sort(key=lambda x: (-x["total"], x["nombre"].casefold()))
        res = {"ok": True, "carpetas": lista, "total": len(lista)}
        self._carpetas_cache = (clave, res)
        return res

    def carpeta_ids(self, carpeta, recursiva=False, filtros=None) -> dict:
        """Devuelve todos los file_id activos de una carpeta (para «Conservar elegidos»)."""
        f = dict(filtros or {})
        f.pop("papelera", None)
        f["carpeta"] = str(carpeta or "")
        f["carpeta_recursiva"] = bool(recursiva)
        where, args = self._construir_filtros_listar(f)
        with self._cat() as cat:
            cat.ensure_dir_paths()
            ids = [
                int(r["id"])
                for r in cat.con.execute(
                    f"SELECT f.id FROM files f WHERE {' AND '.join(where)} ORDER BY f.id",
                    args,
                )
            ]
        return {"ok": True, "ids": ids, "total": len(ids)}

    # --- carpetas vinculadas / desvincular (sin tocar disco) -----------------
    def carpetas_vinculadas(self) -> dict:
        """Lista las carpetas vinculadas al catálogo y las subcarpetas excluidas."""
        with self._cat() as cat:
            firma = self._cat_firma_rapida(cat)
            cached = getattr(self, "_carpetas_vinc_cache", None)
            if cached is not None and cached[0] == firma:
                return {
                    "ok": True,
                    "carpetas": [dict(c) for c in cached[1]],
                    "excluidas": [dict(e) if isinstance(e, dict) else e for e in cached[2]],
                }
            carpetas = cat.list_linked_folders()
            excluidas = cat.list_excluded_folders()
            self._carpetas_vinc_cache = (firma, carpetas, excluidas)
        return {"ok": True, "carpetas": carpetas, "excluidas": excluidas}

    def carpetas_subcarpetas(self, raiz=None, padre=None, filtro="", limite=200) -> dict:
        """Lista subcarpetas con conteos recursivos para desvincular desde Ajustes."""
        r = str(raiz or "").strip().strip('"').strip() or None
        p = str(padre or "").strip().strip('"').strip() or None
        f = str(filtro or "").strip()
        with self._cat() as cat:
            res = cat.list_subfolders_tree(raiz=r, padre=p, filtro=f, limite=int(limite or 200))
        return {"ok": True, **res}

    def carpeta_excluida_quitar(self, ruta) -> dict:
        """Quita una subcarpeta de la lista de exclusiones para volver a sincronizarla."""
        r = str(ruta or "").strip().strip('"').strip()
        if not r:
            return {"ok": False, "mensaje": "Indica la subcarpeta a volver a incluir."}
        with self._cat() as cat:
            quitada = cat.remove_excluded_folder(r)
        self._invalidar_caches_catalogo()
        return {
            "ok": True,
            "quitada": quitada,
            "mensaje": (
                "Subcarpeta reactivada. Pulsa «Sincronizar con disco» para volver a leer sus archivos."
                if quitada else "Esa subcarpeta no estaba excluida."
            ),
        }

    def _invalidar_caches_catalogo(self, *, limpiar_dups: bool = True) -> None:
        """Invalida todas las cachés derivadas del catálogo tras cambios en archivos/carpetas."""
        self._bytes_cache = None
        self._bytes_extra = {}
        self._sim_cache = None
        self._keeps = None
        self._keeps_hashes = None
        self._carpetas_cache = None
        self._carpetas_vinc_cache = None
        self._fm_dirs_cache = None
        self._fm_raices_info_cache = None
        self._fm_muestras_cache = None
        self._facetas_cache = None
        self._tematica_orden_cache = None
        self._indice_tematicas_cache = None
        self._estado_sql_cache = None
        self._tematicas_set_cache = None
        self._personas_lista_cache = None
        self._listar_p0_cache = None
        if limpiar_dups:
            self._dups = None
            self._dups_global_backup = None
        self._dups_filtrado_cache = None
        self._manifest_cache = None
        with self._lock:
            self._gen_emb = getattr(self, "_gen_emb", 0) + 1
            self._gen_cat = getattr(self, "_gen_cat", 0) + 1
        srv = getattr(getattr(self, "_media", None), "_srv", None)
        if srv is not None:
            cache_filas = getattr(srv, "cache_filas", None)
            if cache_filas is not None:
                cache_filas.limpiar()
            cache_fallos = getattr(srv, "cache_fallos", None)
            if cache_fallos is not None:
                cache_fallos.limpiar()
            if hasattr(srv, "_fm_raices_cache"):
                srv._fm_raices_cache = None

    def catalogo_optimizar(self) -> dict:
        """Optimiza el catálogo SQLite (poda personas anónimas huérfanas, elimina índices
        redundantes, compacta el WAL y recorta informes sobredimensionados) sin tocar fotos."""
        with self._lock:
            if self._tarea["activa"]:
                return {"ok": False, "mensaje": "Espera a que termine la tarea en curso antes de optimizar."}
        with self._cat() as cat:
            res = cat.optimizar_catalogo()
        inf_liberados = 0
        try:
            ruta_r = self._ruta_informe_resumen()
            if ruta_r.is_file() and ruta_r.stat().st_size > 256 * 1024:
                import json as _json
                tam_ini = ruta_r.stat().st_size
                data = _json.loads(ruta_r.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("informe"), dict):
                    data["informe"] = self._compactar_informe(data["informe"])
                    tmp = ruta_r.with_suffix(".json.tmp")
                    tmp.write_text(_json.dumps(data, ensure_ascii=False), encoding="utf-8")
                    os.replace(tmp, ruta_r)
                    inf_liberados = max(0, int(tam_ini) - int(ruta_r.stat().st_size))
        except Exception:
            pass
        self._invalidar_caches_catalogo(limpiar_dups=False)
        total_lib = int(res.get("bytes_liberados", 0)) + inf_liberados
        partes = []
        if res["personas_podadas"]:
            partes.append(f"{res['personas_podadas']} persona(s) huérfana(s) podada(s)")
        if res["indices_eliminados"]:
            partes.append(f"{res['indices_eliminados']} índice(s) redundante(s) eliminado(s)")
        if total_lib >= 1024 * 1024:
            partes.append(f"{total_lib / (1024 * 1024):.1f} MB liberados")
        elif total_lib >= 1024:
            partes.append(f"{total_lib / 1024:.0f} KB liberados")
        resumen = " · ".join(partes) if partes else "estadísticas e índices SQLite actualizados"
        return {
            "ok": True,
            **res,
            "informe_bytes_liberados": inf_liberados,
            "total_bytes_liberados": total_lib,
            "mensaje": f"Catálogo optimizado: {resumen}.",
        }

    def sincronizar_disco(self, carpeta=None) -> dict:
        """Sincroniza manualmente las carpetas vinculadas (o una carpeta concreta) con el disco."""
        carp = str(carpeta or "").strip().strip('"').strip()
        carpetas = [carp] if carp else None

        def fn(reportar, cancelar):
            from ..core.sync_disco import sincronizar_disco as _sync
            with self._cat() as cat:
                res = _sync(cat, carpetas=carpetas, reportar=reportar, cancelar=cancelar)
            if res["agregados"] or res["eliminados"] or res["actualizados"]:
                self._invalidar_caches_catalogo()
            return res

        return self._lanzar("sincronizar", fn, "Sincronizando carpetas con el disco…")

    def sincronizar_disco_auto(self) -> dict:
        """Sincronización silenciosa en segundo plano (nunca interrumpe otras tareas)."""
        with self._lock:
            if self._tarea["activa"] or getattr(self, "_sync_auto_activa", False):
                return {"ok": True, "omitida": True}
            self._sync_auto_activa = True
            self._sync_auto_res = None

        def _correr():
            try:
                from ..core.sync_disco import sincronizar_disco as _sync
                with self._cat() as cat:
                    res = _sync(cat)
                if res["agregados"] or res["eliminados"] or res["actualizados"]:
                    self._invalidar_caches_catalogo()
                with self._lock:
                    self._sync_auto_res = res
            except Exception:
                with self._lock:
                    self._sync_auto_res = None
            finally:
                with self._lock:
                    self._sync_auto_activa = False

        threading.Thread(target=_correr, daemon=True, name="sync-disco-auto").start()
        return {"ok": True, "iniciada": True}

    def sincronizar_estado(self) -> dict:
        """Consulta el resultado de la sincronización automática (consume el último evento)."""
        with self._lock:
            activa = bool(getattr(self, "_sync_auto_activa", False))
            res = getattr(self, "_sync_auto_res", None)
            if not activa and res is not None:
                self._sync_auto_res = None
        return {"ok": True, "activa": activa, "resultado": res}

    def carpeta_desvincular(self, ruta) -> dict:
        """Desvincula una carpeta del catálogo SQLite sin tocar ningún archivo
        del disco (const. #3)."""
        r = str(ruta or "").strip().strip('"').strip()
        if not r:
            return {"ok": False, "mensaje": "Indica la carpeta que deseas desvincular."}
        with self._lock:
            if self._tarea["activa"]:
                return {"ok": False, "mensaje": "Espera a que termine la tarea en curso."}
        with self._cat() as cat:
            res = cat.unlink_folder(r)
        self._invalidar_caches_catalogo()
        n = int(res["eliminados"])
        msg = (
            f"Carpeta desvinculada: {n} archivo(s) retirados del catálogo. "
            "Tus fotos y vídeos originales en el disco no se tocaron."
            if n else
            "Carpeta desvinculada del catálogo. Ningún archivo del disco fue modificado."
        )
        return {"ok": True, "eliminados": n, "carpeta": res["carpeta"], "mensaje": msg}

    def carpetas_desvincular_lote(self, rutas) -> dict:
        """Desvincula varias carpetas del catálogo SQLite en un lote (sin tocar disco)."""
        limpias = [str(x or "").strip().strip('"').strip() for x in (rutas or [])]
        limpias = [x for x in dict.fromkeys(limpias) if x]
        if not limpias:
            return {"ok": False, "mensaje": "Selecciona primero una o más carpetas."}
        with self._lock:
            if self._tarea["activa"]:
                return {"ok": False, "mensaje": "Espera a que termine la tarea en curso."}
        total_elim = 0
        with self._cat() as cat:
            for r in limpias:
                res = cat.unlink_folder(r)
                total_elim += int(res["eliminados"])
        self._invalidar_caches_catalogo()
        return {
            "ok": True,
            "carpetas": len(limpias),
            "eliminados": total_elim,
            "mensaje": (
                f"{len(limpias)} carpeta(s) desvinculadas ({total_elim} archivo(s) retirados del catálogo). "
                "Tus originales en el disco no se tocaron."
            ),
        }

    def carpetas_papelera_lote(self, rutas) -> dict:
        """Envía a la papelera reversible (30 días) todos los archivos activos de las carpetas elegidas."""
        limpias = [str(x or "").strip().strip('"').strip() for x in (rutas or [])]
        limpias = [x for x in dict.fromkeys(limpias) if x]
        if not limpias:
            return {"ok": False, "mensaje": "Selecciona primero una o más carpetas."}
        ids_set: set[int] = set()
        with self._cat() as cat:
            cat.ensure_dir_paths()
            for r in limpias:
                where, args = self._construir_filtros_listar({
                    "carpeta": r,
                    "carpeta_recursiva": True,
                })
                for row in cat.con.execute(
                    f"SELECT f.id FROM files f WHERE {' AND '.join(where)}", args
                ):
                    ids_set.add(int(row["id"]))
            ids = sorted(ids_set)
        if not ids:
            return {"ok": False, "mensaje": "Esas carpetas no tienen archivos activos para mover a la papelera."}
        res = self.papelera(ids)
        if not res.get("ok", True):
            return res
        self._invalidar_caches_catalogo()
        n = int(res.get("n") or len(ids))
        return {
            "ok": True,
            "carpetas": len(limpias),
            "n": n,
            "mensaje": (
                f"{n} archivo(s) de {len(limpias)} carpeta(s) enviados a la papelera "
                "(recuperables 30 días; desde Papelera puedes borrarlos del disco)."
            ),
        }
