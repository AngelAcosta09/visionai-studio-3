"""Mixin de acciones sobre archivos, papelera, etiquetas, álbumes y temáticas (Fase 7)."""
from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import stat
import sys
import threading
import time
import unicodedata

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
        lista = [int(i) for i in (ids or [])]
        with self._cat() as cat:
            n = cat.set_favorites(lista, bool(valor))
        return {"ok": True, "n": n}

    def papelera(self, ids) -> dict:
        lista = [int(i) for i in (ids or [])]
        with self._cat() as cat:
            n = cat.trash_files(lista)
        self._invalidar_caches_catalogo(limpiar_dups=False)
        return {"ok": True, "n": n, "mensaje": f"{n} archivo(s) en la papelera (recuperables 30 días)."}

    def restaurar(self, ids) -> dict:
        lista = [int(i) for i in (ids or [])]
        with self._cat() as cat:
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
        with self._cat() as cat:
            snap = cat.trash_snapshot()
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

    def _borrar_lote_papelera(self, ids=None, firma=None, *, reportar=None, cancelar=None) -> dict:
        """Núcleo del borrado PERMANENTE de la papelera (con verificación P01/P02,
        soporte de archivos solo lectura / rutas largas y purga en lote SQLite)."""
        ids = None if ids is None else [int(i) for i in ids]
        borrados: list[int] = []
        bytes_borrados = 0
        fallidos: list[dict] = []
        cancelado = False
        with self._cat() as cat:
            if firma is not None:
                snap = cat.trash_snapshot()
                if snap["firma"] != str(firma):
                    return {
                        "ok": False,
                        "motivo": "papelera_modificada",
                        "borrados": [],
                        "fallidos": [],
                        "bytes_borrados": 0,
                        "total_actual": snap["total"],
                        "mensaje": "La papelera cambió antes de confirmar; revisa la lista e inténtalo de nuevo.",
                    }
            if ids is None:
                ids = [int(r["id"]) for r in cat.list_trash()]
            total = len(ids)
            if reportar:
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

            pendientes_purga: list[int] = []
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
                pendientes_purga.append(fid)
                bytes_borrados += tam_item
                # Purgar en bloques de 200 para que el catálogo refleje el avance
                # incluso si el usuario cancela a mitad de un vaciado grande.
                if len(pendientes_purga) >= 200:
                    try:
                        cat.purge_files_lote(pendientes_purga)
                        borrados.extend(pendientes_purga)
                    except sqlite3.Error as e:
                        for pfid in pendientes_purga:
                            fallidos.append({"id": pfid, "ruta": "", "motivo": f"error_catalogo: {e}"})
                    pendientes_purga.clear()

            if pendientes_purga:
                try:
                    cat.purge_files_lote(pendientes_purga)
                    borrados.extend(pendientes_purga)
                except sqlite3.Error as e:
                    for pfid in pendientes_purga:
                        fallidos.append({"id": pfid, "ruta": "", "motivo": f"error_catalogo: {e}"})
                pendientes_purga.clear()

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
        if reportar:
            reportar(len(borrados), len(ids), "Vaciado finalizado")
        if fallidos:
            n_mod = sum(1 for x in fallidos if x["motivo"] in ("archivo_modificado", "archivo_reemplazado", "identidad_desconocida"))
            n_unid = sum(1 for x in fallidos if x["motivo"] == "unidad_no_disponible")
            partes_extra = []
            if n_mod:
                partes_extra.append(f"{n_mod} omitido(s) porque el archivo en disco cambió o no pudo verificarse")
            if n_unid:
                partes_extra.append(f"{n_unid} en unidad desconectada")
            extra = f" ({'; '.join(partes_extra)})" if partes_extra else ""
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

        if getattr(self, "_papelera_bg_activa", False):
            return {"ok": False, "mensaje": "Ya se está vaciando la papelera."}
        self._papelera_bg_activa = True
        import threading

        def _bg():
            try:
                self._borrar_lote_papelera(ids=ids_norm, firma=firma)
            finally:
                self._papelera_bg_activa = False

        threading.Thread(target=_bg, daemon=True, name="papelera-bg").start()
        return {
            "ok": True,
            "directo": True,
            "en_segundo_plano": True,
            "mensaje": "Vaciando papelera en segundo plano sin interrumpir el proceso en curso…",
        }

    def deshacer(self) -> dict:
        with self._cat() as cat:
            row = cat.con.execute("SELECT kind FROM corrections ORDER BY id DESC LIMIT 1").fetchone()
            if row is None:
                return {"ok": False, "mensaje": "No hay correcciones que deshacer."}
            kind = row["kind"]
            if kind not in ("face_assign", "face_reject", "tag_batch", "person_merge", "tematica_override"):
                return {"ok": False, "mensaje": f"Corrección no reconocida ({kind})."}
            corr = cat.undo_last(kind)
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
                        cat.con.execute("DELETE FROM face_links WHERE id = ?", (c["link_id"],))
                    else:
                        cat.set_link_person(c["link_id"], c["prev_person_id"], c["prev_state"])
                cat.con.commit()
                msg = "Corrección facial deshecha."
            elif kind == "tag_batch":
                for c in cambios:
                    if c.get("prev"):
                        cat.tag_file(c["file_id"], c["tag_id"])
                    else:
                        cat.untag_file(c["file_id"], c["tag_id"])
                msg = f"Cambio de etiquetas «{payload.get('etiqueta', '')}» deshecho."
            elif kind == "tematica_override":
                for c in cambios:
                    cat.restore_file_tematica_override(
                        c["file_id"], bool(c.get("had_override")), c.get("prev_tematica"))
                msg = "Cambio de temática deshecho."
            else:
                origenes = payload.get("origenes")
                if not origenes:
                    origenes = [{"id": payload.get("origen_id"), "nombre": payload.get("origen_nombre")}]
                for o in origenes:
                    if o.get("id") is None:
                        continue
                    cat.con.execute("INSERT OR IGNORE INTO persons(id, name, created_at) VALUES(?,?,?)",
                                    (o["id"], o.get("nombre"), time.time()))
                cat.con.execute("UPDATE persons SET name=? WHERE id=?",
                                (payload.get("destino_nombre_anterior"), payload.get("destino_id")))
                for c in cambios:
                    cat.set_link_person(c["link_id"], c["prev_person_id"], c["prev_state"])
                cat.con.commit()
                msg = "Fusión de personas deshecha."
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

    def etiqueta_crear(self, nombre) -> dict:
        nombre = str(nombre or "").strip()
        if not nombre:
            return {"ok": False, "mensaje": "El nombre de la etiqueta está vacío."}
        with self._cat() as cat:
            tid = cat.get_or_create_tag(nombre, kind="manual")
        return {"ok": True, "id": tid, "nombre": nombre}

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
        with self._cat() as cat:
            filas = cat.con.execute(
                "SELECT a.id, a.name, a.cover_file_id, COUNT(DISTINCT f.id) n, "
                "(SELECT af2.file_id FROM album_files af2 JOIN files f2 ON f2.id=af2.file_id "
                " WHERE af2.album_id=a.id AND f2.in_trash=0 ORDER BY af2.file_id LIMIT 1) AS primera "
                "FROM albums a LEFT JOIN album_files af ON af.album_id=a.id "
                "LEFT JOIN files f ON f.id=af.file_id AND f.in_trash=0 "
                "GROUP BY a.id ORDER BY a.name COLLATE NOCASE").fetchall()
        return [{"id": int(r["id"]), "nombre": r["name"], "n": int(r["n"]),
                 "portada_id": r["cover_file_id"] or r["primera"]} for r in filas]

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
            filas = cat.con.execute(
                "SELECT f.id, f.path, f.is_video, f.width, f.height, f.duration, f.size "
                "FROM album_files af JOIN files f ON f.id=af.file_id "
                "WHERE af.album_id=? AND f.in_trash=0 ORDER BY f.mtime DESC, f.id DESC",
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
        where, args = self._construir_filtros_listar(f)
        with self._cat() as cat:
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
        return {"ok": True, "tematicas": out}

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
            carpetas = cat.list_linked_folders()
            excluidas = cat.list_excluded_folders()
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
        self._fm_dirs_cache = None
        self._fm_muestras_cache = None
        self._facetas_cache = None
        self._tematica_orden_cache = None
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
