"""Mixin del Gestor de archivos multimedia en Rust (`ApiGestorMixin`).

Reemplaza la vista de Carpetas con un gestor de archivos de doble panel (lado a
lado) respaldado por `visionai_rust`:
- Solo muestra subcarpetas navegables e imágenes/vídeos.
- Compara cualquier carpeta elegida contra otra carpeta (panel opuesto) o contra
  todas las demás carpetas vinculadas usando hashing paralelo SHA-256 en Rust
  (y opcionalmente duplicados visuales ya calculados en el catálogo).
- Permite enviar a la Papelera de reciclaje (reversible) los duplicados de las
  demás carpetas conservando intactos TODOS los archivos de la carpeta elegida.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os
import shutil
import threading
import time
from pathlib import Path

_log = logging.getLogger("visionai.gui_web.gestor")

_IMAGE_EXTS = {
    ".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff",
    ".heic", ".heif", ".avif", ".jfif", ".jpe", ".dng", ".cr2", ".nef", ".arw",
}
_VIDEO_EXTS = {
    ".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".wmv", ".flv",
    ".3gp", ".3g2", ".ts", ".mts", ".m2ts", ".mpg", ".mpeg", ".ogv",
}
MEDIA_EXTS = _IMAGE_EXTS | _VIDEO_EXTS


def _rust_fm():
    try:
        import visionai_rust  # type: ignore
        if hasattr(visionai_rust, "fm_list_dir"):
            return visionai_rust
    except Exception:
        pass
    return None


def _limpiar_ruta(p: str) -> str:
    """Normaliza una ruta al separador de su plataforma, sin barra final salvo en raíces.

    Las rutas de Windows (`F:\\...`, UNC) usan `\\`. En macOS/Linux se conserva `/`: convertirlo
    rompía cualquier operación de carpetas fuera de Windows.
    """
    s = str(p or "").strip().strip('"')
    if os.name != "nt" and s.startswith("/"):
        return s.rstrip("/") or "/"
    s = s.replace("/", "\\")
    if len(s) == 2 and s[1] == ":":
        return s + "\\"
    while len(s) > 3 and s.endswith("\\"):
        s = s[:-1]
    return s


def _norm_ruta(p: str) -> str:
    return os.path.normcase(_limpiar_ruta(p))


def _esta_dentro(ruta_norm: str, raiz_norm: str) -> bool:
    if not ruta_norm or not raiz_norm:
        return False
    if ruta_norm == raiz_norm:
        return True
    if ruta_norm.startswith(raiz_norm):
        rest = ruta_norm[len(raiz_norm):]
        return rest.startswith("\\") or rest.startswith("/") or raiz_norm.endswith(("\\", "/"))
    return False


def _b64_ruta(ruta: str) -> str:
    return base64.urlsafe_b64encode(str(ruta).encode("utf-8")).decode("ascii").rstrip("=")


def decodificar_b64_ruta(token_b64: str) -> str | None:
    if not token_b64:
        return None
    try:
        pad = "=" * (-len(token_b64) % 4)
        return base64.urlsafe_b64decode((token_b64 + pad).encode("ascii")).decode("utf-8")
    except Exception:
        return None


def _migas_ruta(ruta: str) -> list[dict]:
    p = Path(ruta)
    partes = list(p.parts)
    if not partes:
        return []
    out = []
    acum = Path(partes[0])
    out.append({"nombre": partes[0].rstrip("\\/") or partes[0], "ruta": str(acum)})
    for seg in partes[1:]:
        acum = acum / seg
        out.append({"nombre": seg, "ruta": str(acum)})
    return out


class ApiGestorMixin:
    """Gestor de archivos multimedia en Rust con vista lado a lado y duplicados por carpeta."""

    def _fmthumb_base(self) -> str:
        try:
            return self._servidor_media().url_fmthumbs or ""
        except Exception:
            return ""

    def _fmmedia_base(self) -> str:
        try:
            return self._servidor_media().url_fmmedia or ""
        except Exception:
            return ""

    @staticmethod
    def _info_disco(ruta_s: str) -> dict:
        """Devuelve la unidad de disco que contiene `ruta_s` y su espacio libre/total."""
        drive, _ = os.path.splitdrive(ruta_s)
        raiz = f"{drive}\\" if drive else "/"
        etiqueta = f"Disco ({drive})" if drive else "Raíz (/)"
        libre = 0
        total = 0
        try:
            du = shutil.disk_usage(raiz)
            libre = int(du.free)
            total = int(du.total)
        except OSError:
            pass
        return {
            "unidad": drive.upper() if drive else "/",
            "raiz": raiz,
            "etiqueta": etiqueta,
            "libre_bytes": libre,
            "total_bytes": total,
        }

    @staticmethod
    def _asegurar_tablas_gestor(cat) -> None:
        cat.con.execute(
            "CREATE TABLE IF NOT EXISTS trashed_folders ("
            "path TEXT PRIMARY KEY, trashed_at REAL NOT NULL)"
        )
        cat.con.execute(
            "CREATE TABLE IF NOT EXISTS user_folders ("
            "path TEXT PRIMARY KEY, created_at REAL NOT NULL)"
        )

    def _raices_vinculadas_info(self) -> tuple[list[dict], set[str], set[str], set[str]]:
        """Devuelve (carpetas_vinculadas_existentes, excluidas_norm, trashed_folders_norm, user_folders_norm)."""
        excl_norm: set[str] = set()
        trashed_norm: set[str] = set()
        user_norm: set[str] = set()
        vinculadas: list[dict] = []
        ahora = time.monotonic()
        try:
            with self._cat() as cat:
                firma = self._cat_firma_rapida(cat)
                cached = getattr(self, "_fm_raices_info_cache", None)
                if cached is not None and cached[0] == firma and (ahora - cached[1]) < 15.0:
                    c_v, c_ex, c_tr, c_us = cached[2]
                    return [dict(x) for x in c_v], set(c_ex), set(c_tr), set(c_us)
                self._asegurar_tablas_gestor(cat)
                raw_v = cat.list_linked_folders()
                raw_ex = cat.list_excluded_folders()
                for row in cat.con.execute("SELECT path FROM trashed_folders").fetchall():
                    if row["path"]:
                        trashed_norm.add(_norm_ruta(row["path"]))
                for row in cat.con.execute("SELECT path FROM user_folders").fetchall():
                    if row["path"] and os.path.isdir(row["path"]):
                        user_norm.add(_norm_ruta(row["path"]))
            for e in (raw_ex or []):
                er = str(e.get("ruta") if isinstance(e, dict) else e or "")
                if er:
                    excl_norm.add(_norm_ruta(er))
            vistos: set[str] = set()
            for c in (raw_v or []):
                ruta = _limpiar_ruta(c.get("ruta") or "")
                if not ruta or not os.path.isdir(ruta):
                    continue
                nk = _norm_ruta(ruta)
                if nk in vistos or any(_esta_dentro(nk, ex) for ex in excl_norm) or any(_esta_dentro(nk, tr) for tr in trashed_norm):
                    continue
                vistos.add(nk)
                nombre = c.get("nombre") or os.path.basename(ruta.rstrip("\\/")) or ruta
                vinculadas.append({
                    "nombre": nombre,
                    "ruta": ruta,
                    "fotos": int(c.get("fotos") or 0),
                    "videos": int(c.get("videos") or 0),
                    "total": int(c.get("fotos") or 0) + int(c.get("videos") or 0),
                    "disco": self._info_disco(ruta),
                })
            self._fm_raices_info_cache = (firma, ahora, (vinculadas, excl_norm, trashed_norm, user_norm))
        except Exception:
            _log.exception("Error leyendo carpetas vinculadas")
        return vinculadas, excl_norm, trashed_norm, user_norm

    def _es_en_vinculadas(self, ruta: str, vinculadas: list[dict] | None = None) -> tuple[bool, str | None]:
        """Comprueba si `ruta` está dentro de alguna carpeta vinculada; devuelve (ok, raiz_vinculada)."""
        if vinculadas is None:
            vinculadas, _, _, _ = self._raices_vinculadas_info()
        rn = _norm_ruta(ruta)
        orden = sorted(vinculadas, key=lambda c: len(_norm_ruta(c["ruta"])), reverse=True)
        for c in orden:
            if _esta_dentro(rn, _norm_ruta(c["ruta"])):
                return True, c["ruta"]
        return False, None

    def _conteos_activos_por_dir(self, cat) -> tuple[set[str], dict[str, tuple[int, int, int, int]]]:
        """Devuelve (dirs_activos_y_ancestros_norm, conteos_recursivos_norm -> (fotos, videos, bytes, blur18_n)).
        Se cachea en `self._fm_dirs_cache` e invalida en `_invalidar_caches_catalogo`."""
        cached = getattr(self, "_fm_dirs_cache", None)
        if cached is not None:
            return cached
        activos: set[str] = set()
        conteos: dict[str, list[int]] = {}
        rows = cat.con.execute(
            "SELECT dir_path, "
            "SUM(CASE WHEN is_video=0 THEN 1 ELSE 0 END) AS fotos, "
            "SUM(CASE WHEN is_video=1 THEN 1 ELSE 0 END) AS videos, "
            "SUM(COALESCE(size, 0)) AS bytes, "
            "SUM(CASE WHEN COALESCE(blur18, 0)!=0 THEN 1 ELSE 0 END) AS blur18_n "
            "FROM files WHERE in_trash=0 AND dir_path IS NOT NULL AND dir_path != '' "
            "GROUP BY dir_path"
        ).fetchall()
        for r in rows:
            dp = _limpiar_ruta(r["dir_path"])
            if not dp:
                continue
            f_n = int(r["fotos"] or 0)
            v_n = int(r["videos"] or 0)
            b_n = int(r["bytes"] or 0)
            bl_n = int(r["blur18_n"] or 0)
            cur = Path(dp)
            while True:
                k = _norm_ruta(str(cur))
                activos.add(k)
                c = conteos.get(k)
                if c is None:
                    conteos[k] = [f_n, v_n, b_n, bl_n]
                else:
                    c[0] += f_n
                    c[1] += v_n
                    c[2] += b_n
                    c[3] += bl_n
                par = cur.parent
                if par == cur:
                    break
                cur = par
        res = (activos, {k: (v[0], v[1], v[2], v[3]) for k, v in conteos.items()})
        self._fm_dirs_cache = res
        return res

    @staticmethod
    def _enriquecer_muestras_blur18(
        cat,
        muestras_por_dir: dict[str, list[dict]],
        conteos_rec: dict[str, tuple[int, int, int, int]] | None = None,
    ) -> dict[str, list[dict]]:
        """Devuelve una copia ligera de `muestras_por_dir` anotando `blur18` desde SQLite
        usando el índice único de `files(path)` (O(k), ~0,05 ms) y omitiendo carpetas sin blur."""
        if not muestras_por_dir:
            return {}
        rutas_unicas: list[str] = []
        vistos: set[str] = set()
        for dp, lista in muestras_por_dir.items():
            if conteos_rec is not None:
                rec = conteos_rec.get(_norm_ruta(dp))
                if rec is not None and len(rec) > 3 and int(rec[3]) == 0:
                    continue
            for m in lista:
                rp = m.get("ruta")
                if rp and rp not in vistos:
                    vistos.add(rp)
                    rutas_unicas.append(rp)
        blur_por_norm: dict[str, bool] = {}
        if rutas_unicas and cat is not None:
            try:
                for i in range(0, len(rutas_unicas), 450):
                    lote = rutas_unicas[i:i + 450]
                    ph = ",".join("?" * len(lote))
                    # `+in_trash = 0` fuerza el índice único de `files(path)` en vez de escanear in_trash.
                    for r in cat.con.execute(
                        f"SELECT path, blur18 FROM files WHERE path IN ({ph}) AND +in_trash = 0",
                        lote,
                    ).fetchall():
                        blur_por_norm[_norm_ruta(r["path"])] = bool(r["blur18"])
            except Exception:
                pass
        out: dict[str, list[dict]] = {}
        for dp, lista in muestras_por_dir.items():
            out[dp] = [
                {**m, "blur18": bool(blur_por_norm.get(_norm_ruta(m.get("ruta", "")), False))}
                for m in lista
            ]
        return out

    @staticmethod
    def _like_prefijo(ruta: str) -> tuple[str, str, str]:
        """Devuelve (exacto, patron_like_bs, patron_like_sl) escapado con '|' para SQL LIKE."""
        base = _limpiar_ruta(ruta)
        sin_sep = base.rstrip("\\/")
        esc_bs = sin_sep.replace("|", "||").replace("%", "|%").replace("_", "|_")
        esc_sl = esc_bs.replace("\\", "/")
        return sin_sep, f"{esc_bs}\\%", f"{esc_sl}/%"

    @staticmethod
    def _reemplazar_prefijo_ruta(ruta_actual: str, pref_viejo: str, pref_nuevo: str) -> str | None:
        rn = _norm_ruta(ruta_actual)
        vn = _norm_ruta(pref_viejo)
        if rn == vn:
            return pref_nuevo
        if _esta_dentro(rn, vn):
            sufijo = ruta_actual[len(pref_viejo):].lstrip("\\/")
            return os.path.join(pref_nuevo, sufijo) if sufijo else pref_nuevo
        return None

    def _sincronizar_carpeta_en_sql(self, cat, vieja: str, nueva: str) -> int:
        """Actualiza `files`, `linked_folders` y `excluded_folders` tras renombrar o mover una carpeta en disco."""
        v_clean = str(vieja).rstrip("\\/")
        n_clean = str(nueva).rstrip("\\/")
        v_norm = _norm_ruta(v_clean)
        actualizados = 0

        # 1) Actualizar solo las filas de `files` dentro de `vieja` (filtrado en SQL, sin full scan en Python)
        exacto, pat_bs, pat_sl = self._like_prefijo(v_clean)
        filas = cat.con.execute(
            "SELECT id, path, dir_path FROM files "
            "WHERE dir_path = ? COLLATE NOCASE "
            "   OR dir_path LIKE ? ESCAPE '|' COLLATE NOCASE "
            "   OR dir_path LIKE ? ESCAPE '|' COLLATE NOCASE "
            "   OR path LIKE ? ESCAPE '|' COLLATE NOCASE",
            (exacto, pat_bs, pat_sl, pat_bs),
        ).fetchall()
        lote_upd = []
        for r in filas:
            nueva_p = self._reemplazar_prefijo_ruta(r["path"], v_clean, n_clean)
            if nueva_p is not None and nueva_p != r["path"]:
                lote_upd.append((nueva_p, os.path.dirname(nueva_p), int(r["id"])))
        if lote_upd:
            cat.con.executemany("UPDATE files SET path=?, dir_path=? WHERE id=?", lote_upd)
            actualizados = len(lote_upd)

        # 2) Actualizar `linked_folders` (evitando duplicados si `nueva` cae dentro de otra raíz ya vinculada)
        try:
            regs = [r["path"] for r in cat.con.execute("SELECT path FROM linked_folders").fetchall()]
            otras_raices = [p for p in regs if not _esta_dentro(_norm_ruta(p), v_norm)]
            n_norm = _norm_ruta(n_clean)
            cubierta_por_otra = any(_esta_dentro(n_norm, _norm_ruta(op)) for op in otras_raices)
            for p in regs:
                np = self._reemplazar_prefijo_ruta(p, v_clean, n_clean)
                if np is not None and np != p:
                    if cubierta_por_otra and _norm_ruta(p) == v_norm:
                        cat.con.execute("DELETE FROM linked_folders WHERE path=?", (p,))
                    else:
                        cat.con.execute("DELETE FROM linked_folders WHERE path=?", (p,))
                        cat.con.execute(
                            "INSERT OR IGNORE INTO linked_folders(path, added_at) VALUES (?, ?)",
                            (np, time.time()),
                        )
        except Exception:
            pass

        # 3) Actualizar `excluded_folders` y `user_folders` si existiera alguna subcarpeta dentro de `vieja`
        for tabla, col_ts in (("excluded_folders", "excluded_at"), ("user_folders", "created_at")):
            try:
                rows_t = [r["path"] for r in cat.con.execute(f"SELECT path FROM {tabla}").fetchall()]
                for ep in rows_t:
                    nep = self._reemplazar_prefijo_ruta(ep, v_clean, n_clean)
                    if nep is not None and nep != ep:
                        cat.con.execute(f"DELETE FROM {tabla} WHERE path=?", (ep,))
                        cat.con.execute(
                            f"INSERT OR IGNORE INTO {tabla}(path, {col_ts}) VALUES (?, ?)",
                            (nep, time.time()),
                        )
            except Exception:
                pass

        cat.con.commit()
        return actualizados

    def _muestras_carpetas(self, dir_paths: list[str], rfm) -> dict[str, list[dict]]:
        """Obtiene hasta 4 miniaturas por carpeta cacheando por `(ruta, mtime_ns)` con TTL 45 s
        para evitar recorrer el disco repetidamente al filtrar u ordenar carpetas."""
        muestras_por_dir: dict[str, list[dict]] = {}
        fmthumb_base = self._fmthumb_base()
        if not dir_paths or not fmthumb_base:
            return muestras_por_dir
        cache = getattr(self, "_fm_muestras_cache", None)
        if cache is None or len(cache) > 2000:
            cache = {}
            self._fm_muestras_cache = cache
        ahora = time.monotonic()
        faltan: list[str] = []
        mtimes: dict[str, int] = {}
        for dp in dir_paths:
            nk = _norm_ruta(dp)
            try:
                mt_ns = os.stat(dp).st_mtime_ns
            except OSError:
                mt_ns = 0
            mtimes[dp] = mt_ns
            hit = cache.get(nk)
            if hit is not None and hit[0] == mt_ns and (ahora - hit[1]) <= 45.0:
                muestras_por_dir[dp] = hit[2]
            else:
                faltan.append(dp)
        if not faltan:
            return muestras_por_dir
        raw_prevs = []
        if rfm is not None and hasattr(rfm, "fm_folder_previews"):
            raw_prevs = rfm.fm_folder_previews(faltan, 4)
        else:
            for dp in faltan:
                ms = []
                try:
                    for ent in os.scandir(dp):
                        if ent.is_file(follow_symlinks=False):
                            ex = os.path.splitext(ent.name)[1].lower()
                            if ex in MEDIA_EXTS:
                                ms.append((ent.path, ex in _VIDEO_EXTS))
                                if len(ms) >= 4:
                                    break
                except OSError:
                    pass
                raw_prevs.append((dp, ms))
        for dp, ms in raw_prevs:
            mt_dir = int(mtimes.get(dp, 0))
            lista = [
                {
                    "ruta": mp,
                    "video": bool(es_v),
                    "thumb_url": f"{fmthumb_base}?p={_b64_ruta(mp)}&tam=240&v={mt_dir}",
                }
                for mp, es_v in ms
            ]
            muestras_por_dir[dp] = lista
            cache[_norm_ruta(dp)] = (mt_dir, ahora, lista)
        return muestras_por_dir

    def _sync_lock_fm(self) -> threading.Lock:
        lk = getattr(self, "_fm_sync_lock", None)
        if lk is None:
            lk = threading.Lock()
            self._fm_sync_lock = lk
        return lk

    def gestor_huella(self, ruta: str = "") -> dict:
        """Calcula una huella ligera (<2 ms, sin mantener handles abiertos) del
        estado en disco de `ruta` (o las raíces vinculadas) y del catálogo para
        detectar cambios externos hechos en el Explorador sin reiniciar la app."""
        return self._gestor_huella_interna(ruta)

    def _gestor_huella_interna(self, ruta: str = "", *, raices_info=None, raw_scan=None) -> dict:
        ruta_s = _limpiar_ruta(ruta) if str(ruta or "").strip() else ""
        h = hashlib.blake2b(digest_size=12)
        h.update(f"gen={getattr(self, '_gen_cat', 0)};".encode("utf-8"))
        if raices_info is None:
            raices_info = self._raices_vinculadas_info()
        vinculadas, excl_norm, trashed_norm, user_norm = raices_info
        h.update(
            f"v={len(vinculadas)};e={len(excl_norm)};t={len(trashed_norm)};u={len(user_norm)};".encode("utf-8")
        )
        try:
            with self._cat() as cat:
                dv = int(cat.con.execute("PRAGMA data_version").fetchone()[0])
                h.update(f"dv={dv};".encode("utf-8"))
        except Exception:
            pass

        ignorar = {
            "$recycle.bin", "system volume information", ".git",
            "node_modules", "__pycache__", ".venv", "windows",
        }

        def _hashear_dir_nivel1(dir_path: str, pre_scan=None) -> bool:
            try:
                st_dir = os.stat(dir_path)
            except OSError:
                h.update(f"missing:{_norm_ruta(dir_path)};".encode("utf-8", errors="ignore"))
                return False
            h.update(f"d:{_norm_ruta(dir_path)}:{st_dir.st_mtime_ns};".encode("utf-8", errors="ignore"))
            entradas: list[str] = []
            if pre_scan is not None:
                raw_dirs_p, raw_files_p = pre_scan
                for d in raw_dirs_p:
                    nom_low = str(d[0]).lower()
                    if nom_low in ignorar or nom_low.startswith(".ckpt_"):
                        continue
                    dn = _norm_ruta(d[1])
                    if any(_esta_dentro(dn, ex) for ex in excl_norm) or any(
                        _esta_dentro(dn, tr) for tr in trashed_norm
                    ):
                        continue
                    entradas.append(f"D|{nom_low}|{int(d[5])}")
                for f in raw_files_p:
                    nom_low = str(f[0]).lower()
                    if nom_low.startswith(".ckpt_"):
                        continue
                    entradas.append(f"F|{nom_low}|{int(f[3])}|{int(f[4])}")
            else:
                try:
                    with os.scandir(dir_path) as it:
                        for ent in it:
                            nom_low = ent.name.lower()
                            if nom_low in ignorar or nom_low.startswith(".ckpt_"):
                                continue
                            try:
                                if ent.is_dir(follow_symlinks=False):
                                    dn = _norm_ruta(ent.path)
                                    if any(_esta_dentro(dn, ex) for ex in excl_norm) or any(
                                        _esta_dentro(dn, tr) for tr in trashed_norm
                                    ):
                                        continue
                                    st = ent.stat(follow_symlinks=False)
                                    entradas.append(f"D|{nom_low}|{int(st.st_mtime)}")
                                elif ent.is_file(follow_symlinks=False):
                                    ext = os.path.splitext(nom_low)[1]
                                    if ext not in MEDIA_EXTS:
                                        continue
                                    st = ent.stat(follow_symlinks=False)
                                    entradas.append(f"F|{nom_low}|{st.st_size}|{int(st.st_mtime)}")
                            except OSError:
                                continue
                except OSError:
                    pass
            entradas.sort()
            h.update(("\n".join(entradas) + "\n").encode("utf-8", errors="ignore"))
            return True

        existe = True
        if not ruta_s:
            for c in sorted(vinculadas, key=lambda x: _norm_ruta(x["ruta"])):
                _hashear_dir_nivel1(c["ruta"])
        else:
            rn_req = _norm_ruta(ruta_s)
            en_vinc, _ = self._es_en_vinculadas(ruta_s, vinculadas)
            if (
                not en_vinc
                or any(_esta_dentro(rn_req, ex) for ex in excl_norm)
                or any(_esta_dentro(rn_req, tr) for tr in trashed_norm)
            ):
                existe = False
                h.update(b"forbidden;")
            else:
                existe = _hashear_dir_nivel1(ruta_s, pre_scan=raw_scan)

        return {
            "ok": True,
            "huella": h.hexdigest(),
            "existe": existe,
            "ruta": ruta_s,
        }

    def gestor_sincronizar_vista(self, ruta: str = "", incluir_raices: bool = False) -> dict:
        """Sincroniza de forma rápida y no destructiva la carpeta actual (o todas
        las raíces vinculadas) con el disco e invalida las cachés de Carpetas."""
        ruta_s = _limpiar_ruta(ruta) if str(ruta or "").strip() else ""
        lk = self._sync_lock_fm()
        if not lk.acquire(blocking=False):
            return {"ok": True, "omitida": True, "cambios": 0, "existe": True, "ruta_sugerida": ruta_s}
        try:
            vinculadas, excl_norm, trashed_norm, _ = self._raices_vinculadas_info()
            objetivo: list[str] | None = None
            existe_actual = True
            ruta_sugerida = ruta_s

            if ruta_s:
                rn_req = _norm_ruta(ruta_s)
                en_vinc, raiz_vinc = self._es_en_vinculadas(ruta_s, vinculadas)
                bloqueada = (
                    not en_vinc
                    or any(_esta_dentro(rn_req, ex) for ex in excl_norm)
                    or any(_esta_dentro(rn_req, tr) for tr in trashed_norm)
                )
                if bloqueada:
                    existe_actual = False
                    ruta_sugerida = ""
                elif os.path.isdir(ruta_s):
                    existe_actual = True
                    objetivo = None if incluir_raices else [ruta_s]
                else:
                    existe_actual = False
                    # La carpeta fue borrada o renombrada fuera de la app: subir al padre vivo
                    cur = Path(ruta_s).parent
                    sug = ""
                    while raiz_vinc and _esta_dentro(_norm_ruta(str(cur)), _norm_ruta(raiz_vinc)):
                        if cur.is_dir():
                            sug = _limpiar_ruta(str(cur))
                            break
                        if cur.parent == cur:
                            break
                        cur = cur.parent
                    ruta_sugerida = sug
                    objetivo = None if incluir_raices else ([sug] if sug else ([raiz_vinc] if raiz_vinc and os.path.isdir(raiz_vinc) else None))

            from ..core.sync_disco import sincronizar_disco as _sync
            with self._cat() as cat:
                self._asegurar_tablas_gestor(cat)
                # Limpiar carpetas creadas por usuario que ya no existan en disco
                try:
                    muertas = [
                        r["path"]
                        for r in cat.con.execute("SELECT path FROM user_folders").fetchall()
                        if r["path"] and not os.path.isdir(r["path"])
                    ]
                    if muertas:
                        cat.con.executemany("DELETE FROM user_folders WHERE path=?", [(m,) for m in muertas])
                        cat.con.commit()
                except Exception:
                    pass
                res = _sync(cat, carpetas=objetivo)

            cambios = int(res.get("agregados", 0)) + int(res.get("eliminados", 0)) + int(res.get("actualizados", 0))
            if cambios > 0:
                self._invalidar_caches_catalogo()
            else:
                # Siempre refrescar cachés locales de Carpetas aunque el diff SQL sea 0
                self._fm_dirs_cache = None
                self._fm_muestras_cache = None
                self._carpetas_cache = None

            return {
                "ok": True,
                "cambios": cambios,
                "agregados": int(res.get("agregados", 0)),
                "eliminados": int(res.get("eliminados", 0)),
                "actualizados": int(res.get("actualizados", 0)),
                "existe": existe_actual,
                "ruta_sugerida": ruta_sugerida,
                "duracion_s": res.get("duracion_s", 0.0),
            }
        except Exception as exc:
            _log.exception("Error sincronizando vista de Carpetas")
            return {"ok": False, "mensaje": f"No se pudo sincronizar con el disco: {exc}"}
        finally:
            lk.release()

    def gestor_raices(self) -> dict:
        """Devuelve exclusivamente las carpetas vinculadas y los discos donde residen."""
        rfm = _rust_fm()
        vinculadas, _, _, _ = self._raices_vinculadas_info()
        discos_map: dict[str, dict] = {}
        for c in vinculadas:
            d = c.get("disco") or self._info_disco(c["ruta"])
            k = d["raiz"]
            if k not in discos_map:
                discos_map[k] = d
        return {
            "ok": True,
            "motor": "rust" if rfm is not None else "python",
            "vinculadas": vinculadas,
            "discos": list(discos_map.values()),
        }

    def gestor_listar(self, ruta: str = "", orden: str = "nombre", desc: bool = False,
                      tipo: str = "todo", query: str = "") -> dict:
        """Lista exclusivamente carpetas vinculadas y sus subcarpetas/fotos/vídeos en Rust,
        ocultando cualquier carpeta no vinculada, desvinculada/excluida o en la papelera."""
        ruta_s = _limpiar_ruta(ruta) if str(ruta or "").strip() else ""
        t0 = time.perf_counter()
        rfm = _rust_fm()
        raices_info = self._raices_vinculadas_info()
        vinculadas, excl_norm, trashed_norm, user_norm = raices_info
        q_str = str(query or "")
        q_low = q_str.strip().lower()

        # Vista raíz de Carpetas: muestra SOLO las carpetas vinculadas con mosaico 2×2
        if not ruta_s:
            discos_map: dict[str, dict] = {}
            filtradas = []
            for c in vinculadas:
                d = c.get("disco") or self._info_disco(c["ruta"])
                discos_map.setdefault(d["raiz"], d)
                if q_low and q_low not in c["nombre"].lower() and q_low not in c["ruta"].lower():
                    continue
                filtradas.append(c)

            muestras = self._muestras_carpetas([c["ruta"] for c in filtradas], rfm)
            conteos_rec_raiz: dict[str, tuple[int, int, int, int]] = {}
            try:
                with self._cat() as cat:
                    _, conteos_rec_raiz = self._conteos_activos_por_dir(cat)
                    muestras = self._enriquecer_muestras_blur18(cat, muestras, conteos_rec_raiz)
            except Exception:
                pass
            ocultar_b18 = hasattr(self, "_blur18_ocultar_activo") and self._blur18_ocultar_activo()
            carpetas = []
            for c in filtradas:
                try:
                    mt = os.path.getmtime(c["ruta"])
                except OSError:
                    mt = 0.0
                rec_r = conteos_rec_raiz.get(_norm_ruta(c["ruta"]))
                fotos_r = int(rec_r[0]) if rec_r else int(c.get("fotos") or 0)
                videos_r = int(rec_r[1]) if rec_r else int(c.get("videos") or 0)
                bytes_r = int(rec_r[2]) if rec_r else 0
                tot_r = fotos_r + videos_r
                blur_r = int(rec_r[3]) if (rec_r and len(rec_r) > 3) else 0
                if ocultar_b18 and tot_r > 0 and blur_r >= tot_r:
                    continue
                ms_r = muestras.get(c["ruta"], [])
                if ocultar_b18:
                    ms_r = [m for m in ms_r if not m.get("blur18")]
                    tot_vis = max(0, tot_r - blur_r)
                else:
                    tot_vis = tot_r
                carpetas.append({
                    "nombre": c["nombre"],
                    "ruta": c["ruta"],
                    "padre": "",
                    "es_raiz_vinculada": True,
                    "fotos": fotos_r,
                    "videos": videos_r,
                    "total": tot_vis,
                    "bytes": bytes_r,
                    "blur18": bool(tot_r > 0 and blur_r >= tot_r),
                    "blur18_n": blur_r,
                    "mtime": mt,
                    "disco": c.get("disco"),
                    "muestras": ms_r,
                })
            if orden == "fecha":
                carpetas.sort(key=lambda x: x["mtime"], reverse=desc)
            elif orden == "tamano":
                carpetas.sort(key=lambda x: x["total"], reverse=desc)
            else:
                carpetas.sort(key=lambda x: x["nombre"].lower(), reverse=desc)

            discos_lista = list(discos_map.values())
            tot_f = sum(c["fotos"] for c in carpetas)
            tot_v = sum(c["videos"] for c in carpetas)
            tot_b = sum(int(c.get("bytes") or 0) for c in carpetas)
            return {
                "ok": True,
                "modo": "raices",
                "motor": "rust" if rfm is not None else "python",
                "ruta": "",
                "nombre": "Carpetas vinculadas",
                "padre": None,
                "disco": discos_lista[0] if discos_lista else None,
                "discos": discos_lista,
                "migas": [],
                "carpetas": carpetas,
                "archivos": [],
                "resumen": {
                    "carpetas": len(carpetas),
                    "fotos": tot_f,
                    "videos": tot_v,
                    "total": tot_f + tot_v,
                    "bytes": tot_b,
                    "directos": {
                        "carpetas": len(carpetas),
                        "fotos": 0,
                        "videos": 0,
                        "total": 0,
                        "bytes": 0,
                    },
                    "recursivo": {
                        "fotos": tot_f,
                        "videos": tot_v,
                        "total": tot_f + tot_v,
                        "bytes": tot_b,
                    },
                },
                "huella": self._gestor_huella_interna("", raices_info=raices_info).get("huella", ""),
                "desincronizado": False,
                "duracion_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            }

        # Dentro de una carpeta: restringido estrictamente a carpetas vinculadas y no excluidas
        rn_req = _norm_ruta(ruta_s)
        en_vinc, raiz_vinc = self._es_en_vinculadas(ruta_s, vinculadas)
        if not en_vinc or any(_esta_dentro(rn_req, ex) for ex in excl_norm) or any(_esta_dentro(rn_req, tr) for tr in trashed_norm):
            return {
                "ok": False,
                "mensaje": "Solo puedes explorar carpetas vinculadas activas de tu biblioteca.",
            }
        if not os.path.isdir(ruta_s):
            return {"ok": False, "mensaje": f"La carpeta no existe o no es accesible: {ruta_s}"}

        sort_map = {"nombre": "name", "tamano": "size", "fecha": "mtime", "tipo": "ext", "cantidad": "count"}
        kind_map = {"todo": "all", "fotos": "image", "videos": "video"}
        s_by = sort_map.get(str(orden or "nombre").lower(), "name")
        f_kind = kind_map.get(str(tipo or "todo").lower(), "all")

        if rfm is not None:
            excl_rust = sorted(excl_norm | trashed_norm)
            try:
                raw_dirs, raw_files, _parent_os = rfm.fm_list_dir(
                    ruta_s, s_by, bool(desc), f_kind, q_str, excl_rust or None,
                )
            except TypeError:
                raw_dirs, raw_files, _parent_os = rfm.fm_list_dir(
                    ruta_s, s_by, bool(desc), f_kind, q_str,
                )
            motor = "rust"
        else:
            raw_dirs, raw_files, _parent_os = self._gestor_listar_py(ruta_s, s_by, bool(desc), f_kind, q_str)
            motor = "python"

        # Consultar catálogo: archivos activos, archivos en papelera y árbol de carpetas vinculadas activas
        por_ruta_cat: dict[str, dict] = {}
        en_papelera_norm: set[str] = set()
        dirs_activos_norm: set[str] = set()
        conteos_rec: dict[str, tuple[int, int, int]] = {}
        try:
            d_clean = _limpiar_ruta(ruta_s)
            d_sin = d_clean.rstrip("\\/") or d_clean
            d_norm = _norm_ruta(d_clean)
            d_norm_sin = d_norm.rstrip("\\/") or d_norm
            with self._cat() as cat:
                dirs_activos_norm, conteos_rec = self._conteos_activos_por_dir(cat)
                rows = cat.con.execute(
                    "SELECT id, path, is_video, width, height, duration, favorite, blur18, in_trash "
                    "FROM files WHERE in_trash IN (0, 1) AND dir_path IN (?, ?, ?, ?)",
                    (d_norm, d_norm_sin, d_clean, d_sin),
                ).fetchall()
            for r in rows:
                nk = _norm_ruta(r["path"])
                if r["in_trash"]:
                    en_papelera_norm.add(nk)
                else:
                    por_ruta_cat[nk] = {
                        "id": int(r["id"]),
                        "favorito": bool(r["favorite"]),
                        # B01: coherencia con _item() — la marca «+18» viaja también aquí.
                        "blur18": bool(r["blur18"]),
                        "ancho": r["width"],
                        "alto": r["height"],
                        "duracion": r["duration"],
                    }
        except Exception:
            pass

        # Incluir en permitidas las carpetas recién creadas por el usuario y sus ancestros
        user_y_ancestros: set[str] = set()
        for un in user_norm:
            cur = Path(un)
            while True:
                user_y_ancestros.add(_norm_ruta(str(cur)))
                if cur.parent == cur:
                    break
                cur = cur.parent
        permitidas_norm = dirs_activos_norm | user_y_ancestros

        # Filtrar estrictamente:
        # 1) Nunca mostrar carpetas excluidas/desvinculadas (ni sus subcarpetas)
        # 2) Nunca mostrar carpetas enviadas a la papelera
        # 3) Nunca mostrar carpetas no vinculadas (sin archivos activos ni creadas por el usuario)
        filtrados_dirs = []
        desincronizado = False
        sin_filtro_disco = (not q_low) and (f_kind == "all")
        for d in raw_dirs:
            d_ruta = _limpiar_ruta(d[1])
            dn = _norm_ruta(d_ruta)
            if any(_esta_dentro(dn, ex) for ex in excl_norm):
                continue
            if any(_esta_dentro(dn, tr) for tr in trashed_norm):
                continue
            if permitidas_norm and dn not in permitidas_norm:
                if sin_filtro_disco and (int(d[2]) + int(d[3])) > 0:
                    desincronizado = True
                continue
            filtrados_dirs.append((d[0], d_ruta, d[2], d[3], d[4], d[5]))

        thumbs_base = self.thumbs_base()
        fmthumb_base = self._fmthumb_base()
        muestras_por_dir = self._muestras_carpetas([d[1] for d in filtrados_dirs], rfm)
        if muestras_por_dir:
            try:
                with self._cat() as cat:
                    muestras_por_dir = self._enriquecer_muestras_blur18(cat, muestras_por_dir, conteos_rec)
            except Exception:
                pass

        ocultar_b18 = hasattr(self, "_blur18_ocultar_activo") and self._blur18_ocultar_activo()
        carpetas = []
        for d in filtrados_dirs:
            dn = _norm_ruta(d[1])
            rec = conteos_rec.get(dn)
            fotos_d = rec[0] if rec else int(d[2])
            videos_d = rec[1] if rec else int(d[3])
            bytes_d = rec[2] if (rec and rec[2] > 0) else int(d[4])
            tot_d = fotos_d + videos_d
            blur_d = int(rec[3]) if (rec and len(rec) > 3) else 0
            if ocultar_b18 and tot_d > 0 and blur_d >= tot_d:
                continue
            if sin_filtro_disco and rec is not None and (int(d[2]) + int(d[3])) > (rec[0] + rec[1]):
                desincronizado = True
            ms_d = muestras_por_dir.get(d[1], [])
            if ocultar_b18:
                ms_d = [m for m in ms_d if not m.get("blur18")]
                tot_vis_d = max(0, tot_d - blur_d)
            else:
                tot_vis_d = tot_d
            carpetas.append({
                "nombre": d[0],
                "ruta": d[1],
                "padre": ruta_s,
                "es_raiz_vinculada": False,
                "fotos": fotos_d,
                "videos": videos_d,
                "total": tot_vis_d,
                "bytes": bytes_d,
                "blur18": bool(tot_d > 0 and blur_d >= tot_d),
                "blur18_n": blur_d,
                "mtime": float(d[5]),
                "muestras": ms_d,
            })
        if orden == "tamano":
            carpetas.sort(key=lambda x: (x["total"], x["bytes"]), reverse=desc)
        elif orden == "fecha":
            carpetas.sort(key=lambda x: x["mtime"], reverse=desc)
        else:
            carpetas.sort(key=lambda x: x["nombre"].lower(), reverse=desc)

        archivos = []
        archivos_norm: set[str] = set()
        n_fotos = 0
        n_videos = 0
        total_bytes = 0
        for f in raw_files:
            nom, fpath, es_vid, tam, mt, ext = f[0], _limpiar_ruta(f[1]), bool(f[2]), int(f[3]), float(f[4]), f[5]
            nk = _norm_ruta(fpath)
            if nk in en_papelera_norm:
                continue
            archivos_norm.add(nk)
            cat_info = por_ruta_cat.get(nk)
            if ocultar_b18 and cat_info and cat_info["blur18"]:
                continue
            if es_vid:
                n_videos += 1
            else:
                n_fotos += 1
            total_bytes += tam
            fid = cat_info["id"] if cat_info else None
            if sin_filtro_disco and fid is None:
                desincronizado = True
            mt_v = int(mt) if mt else 0
            if fid is not None and thumbs_base:
                thumb_url = f"{thumbs_base}{fid}?tam=320&v={mt_v}"
            elif fmthumb_base:
                thumb_url = f"{fmthumb_base}?p={_b64_ruta(fpath)}&tam=320&v={mt_v}"
            else:
                thumb_url = ""
            archivos.append({
                "nombre": nom,
                "ruta": fpath,
                "video": es_vid,
                "tamano": tam,
                "mtime": mt,
                "ext": ext,
                "file_id": fid,
                "favorito": cat_info["favorito"] if cat_info else False,
                "blur18": cat_info["blur18"] if cat_info else False,
                "ancho": cat_info["ancho"] if cat_info else None,
                "alto": cat_info["alto"] if cat_info else None,
                "duracion": cat_info["duracion"] if cat_info else None,
                "thumb_url": thumb_url,
            })

        if sin_filtro_disco and not desincronizado and por_ruta_cat:
            if any(k_cat not in archivos_norm for k_cat in por_ruta_cat):
                desincronizado = True

        # Completar dimensiones reales de imágenes no catalogadas en paralelo (Rust) para Masonry real
        sin_dims = [a for a in archivos if not a["video"] and not (a["ancho"] and a["alto"])]
        if sin_dims and rfm is not None and hasattr(rfm, "probe_image_dims_batch"):
            try:
                dims_r = rfm.probe_image_dims_batch([a["ruta"] for a in sin_dims])
                for a, dm in zip(sin_dims, dims_r):
                    if dm and dm[0] and dm[1]:
                        a["ancho"] = int(dm[0])
                        a["alto"] = int(dm[1])
            except Exception:
                pass
        elif sin_dims:
            # Sin la extensión Rust: basta la cabecera (Pillow no decodifica los píxeles).
            from PIL import Image

            for a in sin_dims:
                try:
                    with Image.open(a["ruta"]) as im:
                        ancho, alto = im.size
                        if im.getexif().get(0x0112) in (5, 6, 7, 8):  # girada 90°/270° por EXIF
                            ancho, alto = alto, ancho
                    a["ancho"], a["alto"] = ancho, alto
                except Exception:
                    continue

        # Migas acotadas desde la raíz vinculada (nunca exponer carpetas del sistema por encima)
        raiz_v = _limpiar_ruta(raiz_vinc or ruta_s)
        migas = [{"nombre": os.path.basename(raiz_v.rstrip("\\/")) or raiz_v, "ruta": raiz_v}]
        if _norm_ruta(ruta_s) != _norm_ruta(raiz_v):
            rel = os.path.relpath(ruta_s, raiz_v)
            acum = Path(raiz_v)
            for seg in Path(rel).parts:
                if seg in {".", ".."}:
                    continue
                acum = acum / seg
                migas.append({"nombre": seg, "ruta": _limpiar_ruta(str(acum))})
            padre_v = _limpiar_ruta(str(Path(ruta_s).parent))
            if not _esta_dentro(_norm_ruta(padre_v), _norm_ruta(raiz_v)):
                padre_v = ""
        else:
            padre_v = "" if len(vinculadas) > 1 else None

        rec_self = conteos_rec.get(_norm_ruta(ruta_s))
        rec_fotos = max(n_fotos + sum(int(c["fotos"]) for c in carpetas), rec_self[0] if rec_self else 0)
        rec_videos = max(n_videos + sum(int(c["videos"]) for c in carpetas), rec_self[1] if rec_self else 0)
        rec_bytes = max(total_bytes + sum(int(c["bytes"]) for c in carpetas), rec_self[2] if rec_self else 0)
        rec_total = rec_fotos + rec_videos
        rec_blur = int(rec_self[3]) if (rec_self and len(rec_self) > 3) else 0
        return {
            "ok": True,
            "modo": "carpeta",
            "motor": motor,
            "ruta": ruta_s,
            "nombre": os.path.basename(ruta_s.rstrip("\\/")) or ruta_s,
            "padre": padre_v,
            "raiz_vinculada": raiz_v,
            "disco": self._info_disco(ruta_s),
            "blur18": bool(rec_total > 0 and rec_blur >= rec_total),
            "blur18_n": rec_blur,
            "migas": migas,
            "carpetas": carpetas,
            "archivos": archivos,
            "resumen": {
                "carpetas": len(carpetas),
                "fotos": n_fotos,
                "videos": n_videos,
                "total": n_fotos + n_videos,
                "bytes": total_bytes,
                "directos": {
                    "carpetas": len(carpetas),
                    "fotos": n_fotos,
                    "videos": n_videos,
                    "total": n_fotos + n_videos,
                    "bytes": total_bytes,
                },
                "recursivo": {
                    "fotos": rec_fotos,
                    "videos": rec_videos,
                    "total": rec_fotos + rec_videos,
                    "bytes": rec_bytes,
                },
            },
            "huella": self._gestor_huella_interna(
                ruta_s,
                raices_info=raices_info,
                raw_scan=(raw_dirs, raw_files) if sin_filtro_disco else None,
            ).get("huella", ""),
            "desincronizado": desincronizado,
            "duracion_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        }

    def _gestor_listar_py(self, ruta_s: str, sort_by: str, desc: bool, filter_kind: str, query: str):
        p = Path(ruta_s)
        parent = str(p.parent) if p.parent != p else None
        q = query.strip().lower()
        dirs, files = [], []
        try:
            for entry in os.scandir(ruta_s):
                name = entry.name
                if entry.is_dir(follow_symlinks=False):
                    if name.lower() in {"$recycle.bin", "system volume information", ".git", "node_modules", "__pycache__"}:
                        continue
                    if q and q not in name.lower():
                        continue
                    try:
                        mt = entry.stat().st_mtime
                    except OSError:
                        mt = 0.0
                    dirs.append((name, entry.path, 0, 0, 0, mt))
                elif entry.is_file(follow_symlinks=False):
                    ext = os.path.splitext(name)[1].lower()
                    if ext not in MEDIA_EXTS:
                        continue
                    es_vid = ext in _VIDEO_EXTS
                    if filter_kind == "image" and es_vid:
                        continue
                    if filter_kind == "video" and not es_vid:
                        continue
                    if q and q not in name.lower():
                        continue
                    try:
                        st = entry.stat()
                    except OSError:
                        continue
                    files.append((name, entry.path, es_vid, st.st_size, st.st_mtime, ext))
        except OSError:
            pass
        dirs.sort(key=lambda x: x[0].lower(), reverse=desc)
        files.sort(key=lambda x: x[3] if sort_by == "size" else (x[4] if sort_by == "mtime" else x[0].lower()), reverse=desc)
        return dirs, files, parent

    def gestor_duplicados_carpeta(self, carpeta_origen: str, carpetas_destino=None,
                                  recursiva: bool = True, incluir_visuales: bool = True) -> dict:
        """Busca carpetas con duplicados de las fotos/vídeos de `carpeta_origen`
        usando hashing paralelo en Rust (+ duplicados visuales del catálogo si hay),
        para borrar los duplicados de las demás carpetas conservando `carpeta_origen`."""
        origen = _limpiar_ruta(carpeta_origen)
        if not origen or not os.path.isdir(origen):
            return {"ok": False, "mensaje": "Selecciona una carpeta válida en disco."}
        origen_norm = _norm_ruta(origen)
        t0 = time.perf_counter()

        # Determinar carpetas destino a escanear
        destinos: list[str] = []
        if carpetas_destino:
            if isinstance(carpetas_destino, str):
                carpetas_destino = [carpetas_destino]
            for d in carpetas_destino:
                ds = _limpiar_ruta(d)
                if ds and os.path.isdir(ds) and _norm_ruta(ds) != origen_norm:
                    destinos.append(ds)
        else:
            vistos_d = set()
            # 1) Todas las carpetas raíz vinculadas del catálogo
            try:
                for c in (self.carpetas_vinculadas().get("carpetas") or []):
                    ds = _limpiar_ruta(c.get("ruta") or "")
                    if ds and os.path.isdir(ds):
                        k = _norm_ruta(ds)
                        if k not in vistos_d:
                            vistos_d.add(k)
                            destinos.append(ds)
            except Exception:
                pass
            # 2) Carpetas del catálogo (por si alguna no figuraba en carpetas_vinculadas)
            try:
                for c in (self.carpetas_contenido().get("carpetas") or []):
                    ds = _limpiar_ruta(c.get("ruta") or "")
                    if ds and os.path.isdir(ds):
                        k = _norm_ruta(ds)
                        if k != origen_norm and not any(_esta_dentro(k, _norm_ruta(x)) for x in destinos):
                            if k not in vistos_d:
                                vistos_d.add(k)
                                destinos.append(ds)
            except Exception:
                pass
            # 3) Si aún no hay destinos (p. ej. carpeta suelta), escanear la carpeta padre para comparar hermanas
            if not destinos:
                padre = str(Path(origen).parent)
                if padre and os.path.isdir(padre) and _norm_ruta(padre) != origen_norm:
                    destinos.append(padre)

        # 1) Búsqueda exacta paralela en Rust (SHA-256)
        grupos_por_carpeta: dict[str, dict] = {}
        vistos_dup_norm: set[str] = set()
        rfm = _rust_fm()
        motor = "rust" if rfm is not None else "python"

        resultados_rust = []
        if destinos:
            if rfm is not None:
                resultados_rust = rfm.fm_find_dups_against(origen, destinos, bool(recursiva))
            else:
                resultados_rust = self._find_dups_py_fallback(origen, destinos, bool(recursiva))

        for orig_path, sha_hex, size_b, es_vid, copias in resultados_rust:
            orig_nom = os.path.basename(orig_path)
            for dup_path, dup_parent, dup_size, dup_mtime in copias:
                dk = _norm_ruta(dup_path)
                if _esta_dentro(dk, origen_norm) or dk in vistos_dup_norm:
                    continue
                vistos_dup_norm.add(dk)
                ck = _norm_ruta(dup_parent)
                g = grupos_por_carpeta.get(ck)
                if g is None:
                    g = {
                        "carpeta": dup_parent,
                        "nombre": os.path.basename(dup_parent.rstrip("\\/")) or dup_parent,
                        "n": 0, "fotos": 0, "videos": 0, "bytes": 0,
                        "archivos": [],
                    }
                    grupos_por_carpeta[ck] = g
                g["n"] += 1
                if es_vid:
                    g["videos"] += 1
                else:
                    g["fotos"] += 1
                g["bytes"] += int(dup_size)
                g["archivos"].append({
                    "ruta": dup_path,
                    "nombre": os.path.basename(dup_path),
                    "tamano": int(dup_size),
                    "mtime": float(dup_mtime),
                    "video": bool(es_vid),
                    "tipo": "exacto",
                    "hash": sha_hex,
                    "origen_ruta": orig_path,
                    "origen_nombre": orig_nom,
                    "file_id": None,
                })

        # 2) Opcionalmente añadir duplicados visuales (pHash/DINO) ya calculados en el catálogo
        if incluir_visuales and not carpetas_destino:
            try:
                base = self._dups_base_global()
                if base and isinstance(base.get("grupos"), list):
                    for grp in base["grupos"]:
                        ms = grp.get("miembros") or []
                        en_orig = [m for m in ms if _esta_dentro(_norm_ruta(m.get("path") or ""), origen_norm)]
                        fuera = [m for m in ms if not _esta_dentro(_norm_ruta(m.get("path") or ""), origen_norm)]
                        if not en_orig or not fuera:
                            continue
                        ref = en_orig[0]
                        for m in fuera:
                            mp = str(m.get("path") or "")
                            if not mp or not os.path.isfile(mp):
                                continue
                            dk = _norm_ruta(mp)
                            if dk in vistos_dup_norm:
                                continue
                            vistos_dup_norm.add(dk)
                            dup_parent = os.path.dirname(mp)
                            ck = _norm_ruta(dup_parent)
                            g = grupos_por_carpeta.get(ck)
                            if g is None:
                                g = {
                                    "carpeta": dup_parent,
                                    "nombre": os.path.basename(dup_parent.rstrip("\\/")) or dup_parent,
                                    "n": 0, "fotos": 0, "videos": 0, "bytes": 0,
                                    "archivos": [],
                                }
                                grupos_por_carpeta[ck] = g
                            es_v = bool(m.get("video")) or (os.path.splitext(mp)[1].lower() in _VIDEO_EXTS)
                            tam = int(m.get("tamano") or (os.path.getsize(mp) if os.path.isfile(mp) else 0))
                            g["n"] += 1
                            if es_v:
                                g["videos"] += 1
                            else:
                                g["fotos"] += 1
                            g["bytes"] += tam
                            g["archivos"].append({
                                "ruta": mp,
                                "nombre": os.path.basename(mp),
                                "tamano": tam,
                                "mtime": float(m.get("mtime") or 0.0),
                                "video": es_v,
                                "tipo": grp.get("tipo") or "visual",
                                "hash": m.get("hash") or "",
                                "origen_ruta": str(ref.get("path") or ""),
                                "origen_nombre": os.path.basename(str(ref.get("path") or "")),
                                "file_id": m.get("file_id"),
                            })
            except Exception:
                pass

        # Enriquecer file_id y thumb_url en lote
        todas_rutas = [a["ruta"] for g in grupos_por_carpeta.values() for a in g["archivos"]]
        fid_por_norm: dict[str, int] = {}
        if todas_rutas:
            try:
                with self._cat() as cat:
                    for i in range(0, len(todas_rutas), 400):
                        lote = todas_rutas[i:i + 400]
                        ph = ",".join("?" * len(lote))
                        for r in cat.con.execute(
                            f"SELECT id, path FROM files WHERE in_trash=0 AND path IN ({ph})", lote
                        ):
                            fid_por_norm[_norm_ruta(r["path"])] = int(r["id"])
            except Exception:
                pass

        thumbs_base = self.thumbs_base()
        fmthumb_base = self._fmthumb_base()
        for g in grupos_por_carpeta.values():
            for a in g["archivos"]:
                if a["file_id"] is None:
                    a["file_id"] = fid_por_norm.get(_norm_ruta(a["ruta"]))
                if a["file_id"] is not None and thumbs_base:
                    a["thumb_url"] = f"{thumbs_base}{a['file_id']}?tam=240"
                elif fmthumb_base:
                    a["thumb_url"] = f"{fmthumb_base}?p={_b64_ruta(a['ruta'])}&tam=240"
                else:
                    a["thumb_url"] = ""
            g["archivos"].sort(key=lambda x: x["tamano"], reverse=True)

        lista_carpetas = sorted(grupos_por_carpeta.values(), key=lambda x: (x["bytes"], x["n"]), reverse=True)
        total_dups = sum(g["n"] for g in lista_carpetas)
        total_bytes = sum(g["bytes"] for g in lista_carpetas)

        return {
            "ok": True,
            "motor": motor,
            "origen": origen,
            "origen_nombre": os.path.basename(origen) or origen,
            "destinos_escaneados": len(destinos),
            "total_carpetas": len(lista_carpetas),
            "total_duplicados": total_dups,
            "total_bytes": total_bytes,
            "carpetas": lista_carpetas,
            "duracion_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        }

    def _find_dups_py_fallback(self, origen: str, destinos: list[str], recursiva: bool):
        import hashlib
        orig_norm = _norm_ruta(origen)

        def _walk(root, rec, skip=None):
            res = []
            for dp, dns, fns in os.walk(root):
                if skip and _esta_dentro(_norm_ruta(dp), skip):
                    dns[:] = []
                    continue
                if not rec:
                    dns[:] = []
                for fn in fns:
                    ext = os.path.splitext(fn)[1].lower()
                    if ext not in MEDIA_EXTS:
                        continue
                    fp = os.path.join(dp, fn)
                    try:
                        st = os.stat(fp)
                    except OSError:
                        continue
                    if st.st_size > 0:
                        res.append((fp, dp, st.st_size, st.st_mtime, ext in _VIDEO_EXTS))
            return res

        o_list = _walk(origen, recursiva)
        o_sizes = {x[2] for x in o_list}
        t_list = []
        for d in destinos:
            if _norm_ruta(d) != orig_norm:
                t_list.extend(x for x in _walk(d, True, orig_norm) if x[2] in o_sizes)
        if not t_list:
            return []

        def _sha(p):
            h = hashlib.sha256()
            with open(p, "rb") as fh:
                for ch in iter(lambda: fh.read(262144), b""):
                    h.update(ch)
            return h.hexdigest()

        t_sizes = {x[2] for x in t_list}
        by_h = {}
        for x in o_list:
            if x[2] in t_sizes:
                by_h.setdefault(_sha(x[0]), x)
        dups = {}
        for x in t_list:
            hh = _sha(x[0])
            if hh in by_h:
                dups.setdefault(hh, []).append((x[0], x[1], x[2], x[3]))
        return [(by_h[h][0], h, by_h[h][2], by_h[h][4], cps) for h, cps in dups.items()]

    def gestor_crear_carpeta(self, padre: str, nombre: str) -> dict:
        """Crea una carpeta nueva dentro de una carpeta vinculada usando Rust."""
        p_str = _limpiar_ruta(padre)
        n_str = str(nombre or "").strip()
        en_vinc, _ = self._es_en_vinculadas(p_str)
        if not en_vinc:
            return {"ok": False, "mensaje": "Solo puedes crear carpetas dentro de tus carpetas vinculadas."}
        rfm = _rust_fm()
        if rfm is not None and hasattr(rfm, "fm_create_folder"):
            ok, nueva_ruta, err = rfm.fm_create_folder(p_str, n_str)
            motor = "rust"
        else:
            motor = "python"
            nueva_ruta = os.path.join(p_str, n_str)
            if not os.path.isdir(p_str):
                ok, err = False, "La carpeta padre no existe."
            elif not n_str or n_str in {".", ".."} or any(c in n_str for c in '\\/:*?"<>|'):
                ok, err = False, "Nombre de carpeta inválido."
            elif os.path.exists(nueva_ruta):
                ok, err = False, f"Ya existe «{n_str}»."
            else:
                try:
                    os.mkdir(nueva_ruta)
                    ok, err = True, ""
                except OSError as exc:
                    ok, err = False, f"No se pudo crear la carpeta: {exc}"
        if not ok:
            return {"ok": False, "mensaje": err or "No se pudo crear la carpeta."}
        nueva_ruta = _limpiar_ruta(nueva_ruta)
        try:
            with self._cat() as cat:
                self._asegurar_tablas_gestor(cat)
                cat.con.execute(
                    "INSERT OR REPLACE INTO user_folders(path, created_at) VALUES (?, ?)",
                    (nueva_ruta, time.time()),
                )
                cat.con.commit()
        except Exception:
            pass
        return {
            "ok": True,
            "motor": motor,
            "ruta": nueva_ruta,
            "nombre": os.path.basename(nueva_ruta.rstrip("\\/")) or n_str,
            "mensaje": f"Carpeta «{os.path.basename(nueva_ruta.rstrip('\\/')) or n_str}» creada.",
        }

    def gestor_renombrar_carpeta(self, ruta: str, nuevo_nombre: str) -> dict:
        """Renombra una carpeta vinculada (o subcarpeta) en disco vía Rust y actualiza SQLite."""
        rs = _limpiar_ruta(ruta)
        nn = str(nuevo_nombre or "").strip()
        en_vinc, _ = self._es_en_vinculadas(rs)
        if not en_vinc:
            return {"ok": False, "mensaje": "Solo puedes renombrar carpetas dentro de tus carpetas vinculadas."}
        rfm = _rust_fm()
        if rfm is not None and hasattr(rfm, "fm_rename_folder"):
            ok, nueva_ruta, err = rfm.fm_rename_folder(rs, nn)
            motor = "rust"
        else:
            motor = "python"
            padre = os.path.dirname(rs)
            nueva_ruta = os.path.join(padre, nn)
            if not nn or any(c in nn for c in '\\/:*?"<>|'):
                ok, err = False, "Nombre inválido."
            elif os.path.exists(nueva_ruta) and _norm_ruta(nueva_ruta) != _norm_ruta(rs):
                ok, err = False, f"Ya existe «{nn}»."
            else:
                try:
                    os.rename(rs, nueva_ruta)
                    ok, err = True, ""
                except OSError as exc:
                    ok, err = False, str(exc)
        if not ok:
            return {"ok": False, "mensaje": err or "No se pudo renombrar la carpeta."}

        nueva_ruta = _limpiar_ruta(nueva_ruta)
        sinc = 0
        try:
            with self._cat() as cat:
                self._asegurar_tablas_gestor(cat)
                sinc = self._sincronizar_carpeta_en_sql(cat, rs, nueva_ruta)
            if hasattr(self, "_invalidar_caches_catalogo"):
                self._invalidar_caches_catalogo(limpiar_dups=True)
        except Exception:
            _log.exception("Error sincronizando catálogo tras renombrar carpeta")

        return {
            "ok": True,
            "motor": motor,
            "vieja": rs,
            "nueva": nueva_ruta,
            "nombre": os.path.basename(nueva_ruta.rstrip("\\/")) or nn,
            "sincronizados_catalogo": sinc,
            "mensaje": f"Carpeta renombrada a «{os.path.basename(nueva_ruta.rstrip('\\/')) or nn}» en el disco.",
        }

    def gestor_mover_carpetas(self, rutas: list[str], destino: str) -> dict:
        """Mueve una o varias carpetas reales en disco dentro de `destino` (vinculada) y sincroniza SQLite."""
        dest_s = _limpiar_ruta(destino)
        vinculadas, _, _, _ = self._raices_vinculadas_info()
        ok_d, _ = self._es_en_vinculadas(dest_s, vinculadas)
        if not ok_d or not os.path.isdir(dest_s):
            return {"ok": False, "mensaje": "La carpeta destino debe ser una carpeta vinculada válida."}
        lista = []
        for r in (rutas or []):
            rs = _limpiar_ruta(r)
            if not rs:
                continue
            ok_s, _ = self._es_en_vinculadas(rs, vinculadas)
            if not ok_s:
                return {"ok": False, "mensaje": f"La carpeta no pertenece a tus carpetas vinculadas: {rs}"}
            lista.append(rs)
        if not lista:
            return {"ok": False, "mensaje": "No hay carpetas seleccionadas para mover."}

        rfm = _rust_fm()
        if rfm is not None and hasattr(rfm, "fm_move_folders"):
            raw = rfm.fm_move_folders(lista, dest_s)
            motor = "rust"
        else:
            motor = "python"
            raw = []
            for src in lista:
                if _esta_dentro(_norm_ruta(dest_s), _norm_ruta(src)):
                    raw.append((src, "", False, "No puedes mover una carpeta dentro de sí misma."))
                    continue
                cand = os.path.join(dest_s, os.path.basename(src))
                try:
                    shutil.move(src, cand)
                    raw.append((src, cand, True, ""))
                except OSError as exc:
                    raw.append((src, "", False, str(exc)))

        cambios = []
        errores = []
        for vieja, nueva, ok_f, err_f in raw:
            if ok_f and nueva:
                cambios.append({"origen": _limpiar_ruta(vieja), "destino": _limpiar_ruta(nueva)})
            elif err_f:
                errores.append(f"{os.path.basename(vieja)}: {err_f}")

        sinc = 0
        if cambios:
            try:
                with self._cat() as cat:
                    self._asegurar_tablas_gestor(cat)
                    for ch in cambios:
                        sinc += self._sincronizar_carpeta_en_sql(cat, ch["origen"], ch["destino"])
                if hasattr(self, "_invalidar_caches_catalogo"):
                    self._invalidar_caches_catalogo(limpiar_dups=True)
            except Exception:
                _log.exception("Error sincronizando catálogo tras mover carpetas")

        movidas = len(cambios)
        nom_d = os.path.basename(dest_s.rstrip("\\/")) or dest_s
        return {
            "ok": movidas > 0,
            "motor": motor,
            "movidas": movidas,
            "sincronizados_catalogo": sinc,
            "cambios": cambios,
            "errores": errores,
            "mensaje": (
                f"{movidas} carpeta{'s' if movidas != 1 else ''} movida{'s' if movidas != 1 else ''} a «{nom_d}» en el disco."
                if movidas else (errores[0] if errores else "No se movió ninguna carpeta.")
            ),
        }

    def gestor_agrupar_carpetas(self, rutas: list[str], nombre_grupo: str, padre_destino: str = "") -> dict:
        """Crea una carpeta grupo en disco y mueve todas las carpetas seleccionadas dentro de ella,
        correlacionando el disco con SQLite y `linked_folders`."""
        nn = str(nombre_grupo or "").strip()
        if not nn:
            return {"ok": False, "mensaje": "Escribe un nombre para la carpeta grupo."}
        vinculadas, _, _, _ = self._raices_vinculadas_info()
        lista = []
        for r in (rutas or []):
            rs = _limpiar_ruta(r)
            if not rs or not os.path.isdir(rs):
                continue
            ok_s, _ = self._es_en_vinculadas(rs, vinculadas)
            if not ok_s:
                return {"ok": False, "mensaje": "Solo puedes agrupar carpetas vinculadas."}
            lista.append(rs)
        if len(lista) < 2:
            return {"ok": False, "mensaje": "Selecciona al menos 2 carpetas para agruparlas."}

        padre = _limpiar_ruta(padre_destino) if str(padre_destino or "").strip() else ""
        registrar_raiz = False
        if padre:
            ok_p, _ = self._es_en_vinculadas(padre, vinculadas)
            if not ok_p:
                return {"ok": False, "mensaje": "La carpeta destino debe estar vinculada."}
        else:
            padres = {_limpiar_ruta(os.path.dirname(p.rstrip("\\/"))) for p in lista}
            padre = next(iter(padres)) if len(padres) == 1 else _limpiar_ruta(os.path.dirname(lista[0].rstrip("\\/")))
            ok_p, _ = self._es_en_vinculadas(padre, vinculadas)
            if not ok_p:
                registrar_raiz = True

        rfm = _rust_fm()
        if rfm is not None and hasattr(rfm, "fm_create_folder"):
            ok_c, grupo_ruta, err_c = rfm.fm_create_folder(padre, nn)
        else:
            grupo_ruta = os.path.join(padre, nn)
            try:
                os.mkdir(grupo_ruta)
                ok_c, err_c = True, ""
            except OSError as exc:
                ok_c, err_c = False, str(exc)
        if not ok_c or not grupo_ruta:
            return {"ok": False, "mensaje": err_c or "No se pudo crear la carpeta grupo."}
        grupo_ruta = _limpiar_ruta(grupo_ruta)

        with self._cat() as cat:
            self._asegurar_tablas_gestor(cat)
            cat.con.execute(
                "INSERT OR REPLACE INTO user_folders(path, created_at) VALUES (?, ?)",
                (grupo_ruta, time.time()),
            )
            if registrar_raiz:
                cat.con.execute(
                    "INSERT OR IGNORE INTO linked_folders(path, added_at) VALUES (?, ?)",
                    (grupo_ruta, time.time()),
                )
            cat.con.commit()

        mv = self.gestor_mover_carpetas(lista, grupo_ruta)
        if not mv.get("ok"):
            try:
                if os.path.isdir(grupo_ruta) and not os.listdir(grupo_ruta):
                    os.rmdir(grupo_ruta)
            except OSError:
                pass
            return mv

        mv["grupo_ruta"] = grupo_ruta
        mv["grupo_nombre"] = os.path.basename(grupo_ruta.rstrip("\\/")) or nn
        mv["mensaje"] = (
            f"{mv['movidas']} carpetas agrupadas dentro de «{mv['grupo_nombre']}» en el disco."
        )
        return mv

    def gestor_papelera_carpetas(self, rutas: list[str]) -> dict:
        """Envía carpetas seleccionadas y sus fotos/vídeos a la Papelera INTERNA de la app
        (NO borra nada del disco hasta que el usuario lo confirme en la pestaña Papelera)."""
        vinculadas, excl_norm, _, _ = self._raices_vinculadas_info()
        lista = []
        for r in (rutas or []):
            rs = _limpiar_ruta(r)
            if not rs or not os.path.isdir(rs):
                continue
            ok_s, _ = self._es_en_vinculadas(rs, vinculadas)
            if not ok_s:
                return {"ok": False, "mensaje": "Solo puedes enviar a la papelera carpetas vinculadas."}
            lista.append(rs)
        if not lista:
            return {"ok": False, "mensaje": "No hay carpetas válidas seleccionadas."}

        rfm = _rust_fm()
        ids_papelera: set[int] = set()
        now = time.time()
        with self._cat() as cat:
            self._asegurar_tablas_gestor(cat)
            for carp in lista:
                cat.con.execute(
                    "INSERT OR REPLACE INTO trashed_folders(path, trashed_at) VALUES (?, ?)",
                    (carp, now),
                )
                c_norm = _norm_ruta(carp)
                ex_c, pat_bs, pat_sl = self._like_prefijo(carp)
                for row in cat.con.execute(
                    "SELECT id, path FROM files WHERE in_trash=0 AND ("
                    "dir_path = ? COLLATE NOCASE OR dir_path LIKE ? ESCAPE '|' COLLATE NOCASE "
                    "OR dir_path LIKE ? ESCAPE '|' COLLATE NOCASE OR path LIKE ? ESCAPE '|' COLLATE NOCASE)",
                    (ex_c, pat_bs, pat_sl, pat_bs),
                ).fetchall():
                    if _esta_dentro(_norm_ruta(row["path"]), c_norm):
                        ids_papelera.add(int(row["id"]))
                if rfm is not None and hasattr(rfm, "fm_list_media_recursive"):
                    en_disco = rfm.fm_list_media_recursive(carp)
                else:
                    en_disco = []
                    for dp, _, fns in os.walk(carp):
                        for fn in fns:
                            ex = os.path.splitext(fn)[1].lower()
                            if ex in MEDIA_EXTS:
                                fp = os.path.join(dp, fn)
                                try:
                                    st = os.stat(fp)
                                    en_disco.append((fp, ex in _VIDEO_EXTS, st.st_size, st.st_mtime))
                                except OSError:
                                    pass
                for fp, es_v, sz, mt in en_disco:
                    fp_n = _norm_ruta(fp)
                    if any(_esta_dentro(fp_n, ex) for ex in excl_norm):
                        continue
                    row = cat.con.execute("SELECT id, in_trash FROM files WHERE path=?", (fp,)).fetchone()
                    if row is None:
                        fid = cat.add_file(fp, is_video=bool(es_v), size=int(sz), mtime=float(mt))
                        ids_papelera.add(int(fid))
                    elif not row["in_trash"]:
                        ids_papelera.add(int(row["id"]))
            cat.con.commit()
            if ids_papelera:
                cat.trash_files(list(ids_papelera))
            cat.record_correction(
                "trash_batch",
                payload={"file_ids": sorted(ids_papelera), "carpetas": list(lista)},
            )

        if hasattr(self, "_invalidar_caches_catalogo"):
            self._invalidar_caches_catalogo(limpiar_dups=False)
        n_c = len(lista)
        n_a = len(ids_papelera)
        return {
            "ok": True,
            "carpetas": n_c,
            "archivos": n_a,
            "mensaje": (
                f"{n_c} carpeta{'s' if n_c != 1 else ''} ({n_a} archivo{'s' if n_a != 1 else ''}) "
                f"enviada{'s' if n_c != 1 else ''} a la Papelera de Saturn (sin borrar aún del disco)."
            ),
        }

    def gestor_papelera_archivos(self, rutas: list[str]) -> dict:
        """Envía fotos/vídeos seleccionados en Carpetas a la Papelera INTERNA de la app
        (sin borrar del disco hasta confirmarlo en la pestaña Papelera)."""
        vinculadas, _, _, _ = self._raices_vinculadas_info()
        validas = []
        for r in (rutas or []):
            rs = _limpiar_ruta(r)
            if not rs or not os.path.isfile(rs):
                continue
            if os.path.splitext(rs)[1].lower() not in MEDIA_EXTS:
                continue
            ok_s, _ = self._es_en_vinculadas(rs, vinculadas)
            if ok_s:
                validas.append(rs)
        if not validas:
            return {"ok": False, "mensaje": "No hay archivos válidos seleccionados."}

        ids_papelera: list[int] = []
        with self._cat() as cat:
            for fp in validas:
                row = cat.con.execute("SELECT id, in_trash FROM files WHERE path=?", (fp,)).fetchone()
                if row is None:
                    st = os.stat(fp)
                    es_v = os.path.splitext(fp)[1].lower() in _VIDEO_EXTS
                    fid = cat.add_file(fp, is_video=es_v, size=int(st.st_size), mtime=float(st.st_mtime))
                    ids_papelera.append(int(fid))
                elif not row["in_trash"]:
                    ids_papelera.append(int(row["id"]))
            cat.con.commit()
            if ids_papelera:
                cat.trash_files(ids_papelera)
                cat.record_correction(
                    "trash_batch",
                    payload={"file_ids": list(ids_papelera), "carpetas": []},
                )

        if hasattr(self, "_invalidar_caches_catalogo"):
            self._invalidar_caches_catalogo(limpiar_dups=False)
        n = len(ids_papelera)
        return {
            "ok": True,
            "n": n,
            "mensaje": f"{n} archivo{'s' if n != 1 else ''} enviado{'s' if n != 1 else ''} a la Papelera de Saturn (sin borrar aún del disco).",
        }

    def gestor_resolver_ids(self, rutas_archivos: list[str] | None = None,
                            rutas_carpetas: list[str] | None = None) -> dict:
        """Resuelve (y registra si falta) los `file_id` de fotos, vídeos o carpetas enteras
        vinculadas para poder marcarlos con una persona desde Carpetas."""
        vinculadas, excl_norm, trashed_norm, _ = self._raices_vinculadas_info()
        rfm = _rust_fm()
        ids: list[int] = []
        vistos_ids: set[int] = set()

        def _add_id(fid: int) -> None:
            if fid not in vistos_ids:
                vistos_ids.add(fid)
                ids.append(fid)

        with self._cat() as cat:
            # 1) Archivos sueltos seleccionados
            for r in (rutas_archivos or []):
                fp = _limpiar_ruta(r)
                if not fp or not os.path.isfile(fp):
                    continue
                if os.path.splitext(fp)[1].lower() not in MEDIA_EXTS:
                    continue
                ok_s, _ = self._es_en_vinculadas(fp, vinculadas)
                if not ok_s:
                    continue
                row = cat.con.execute("SELECT id, in_trash FROM files WHERE path=?", (fp,)).fetchone()
                if row is not None:
                    if not row["in_trash"]:
                        _add_id(int(row["id"]))
                else:
                    st = os.stat(fp)
                    es_v = os.path.splitext(fp)[1].lower() in _VIDEO_EXTS
                    fid = cat.add_file(fp, is_video=es_v, size=int(st.st_size), mtime=float(st.st_mtime))
                    _add_id(int(fid))

            # 2) Carpetas enteras seleccionadas (recursivo, omitiendo excluidas y papelera)
            for r in (rutas_carpetas or []):
                carp = _limpiar_ruta(r)
                if not carp or not os.path.isdir(carp):
                    continue
                ok_s, _ = self._es_en_vinculadas(carp, vinculadas)
                if not ok_s:
                    continue
                c_norm = _norm_ruta(carp)
                # Primero los archivos ya catalogados bajo esa carpeta (filtrado en SQL)
                ex_c, pat_bs, pat_sl = self._like_prefijo(carp)
                for row in cat.con.execute(
                    "SELECT id, path FROM files WHERE in_trash=0 AND ("
                    "dir_path = ? COLLATE NOCASE OR dir_path LIKE ? ESCAPE '|' COLLATE NOCASE "
                    "OR dir_path LIKE ? ESCAPE '|' COLLATE NOCASE OR path LIKE ? ESCAPE '|' COLLATE NOCASE)",
                    (ex_c, pat_bs, pat_sl, pat_bs),
                ).fetchall():
                    pn = _norm_ruta(row["path"])
                    if _esta_dentro(pn, c_norm) and not any(_esta_dentro(pn, ex) for ex in excl_norm) and not any(_esta_dentro(pn, tr) for tr in trashed_norm):
                        _add_id(int(row["id"]))
                # Y cualquier archivo multimedia nuevo aún no indexado en esa carpeta
                if rfm is not None and hasattr(rfm, "fm_list_media_recursive"):
                    en_disco = rfm.fm_list_media_recursive(carp)
                else:
                    en_disco = []
                    for dp, _, fns in os.walk(carp):
                        for fn in fns:
                            ex = os.path.splitext(fn)[1].lower()
                            if ex in MEDIA_EXTS:
                                fp = os.path.join(dp, fn)
                                try:
                                    st = os.stat(fp)
                                    en_disco.append((fp, ex in _VIDEO_EXTS, st.st_size, st.st_mtime))
                                except OSError:
                                    pass
                for fp, es_v, sz, mt in en_disco:
                    fp_c = _limpiar_ruta(fp)
                    pn = _norm_ruta(fp_c)
                    if any(_esta_dentro(pn, ex) for ex in excl_norm) or any(_esta_dentro(pn, tr) for tr in trashed_norm):
                        continue
                    row = cat.con.execute("SELECT id, in_trash FROM files WHERE path=?", (fp_c,)).fetchone()
                    if row is not None:
                        if not row["in_trash"]:
                            _add_id(int(row["id"]))
                    else:
                        fid = cat.add_file(fp_c, is_video=bool(es_v), size=int(sz), mtime=float(mt))
                        _add_id(int(fid))
            cat.con.commit()

        return {"ok": True, "ids": ids, "total": len(ids)}

    def gestor_destinos_vinculados(self) -> dict:
        """Devuelve la lista de carpetas vinculadas y subcarpetas activas disponibles
        como destino para «Mover a carpeta…» desde cualquier pestaña (Galería, Álbumes, Personas, Visor, Carpetas)."""
        vinculadas, excl_norm, trashed_norm, user_norm = self._raices_vinculadas_info()
        vistos: set[str] = set()
        destinos: list[dict] = []

        def _agregar(ruta: str, es_raiz: bool = False, total: int = 0) -> None:
            rc = _limpiar_ruta(ruta)
            if not rc or not os.path.isdir(rc):
                return
            rn = _norm_ruta(rc)
            if rn in vistos or any(_esta_dentro(rn, ex) for ex in excl_norm) or any(_esta_dentro(rn, tr) for tr in trashed_norm):
                return
            ok_v, _ = self._es_en_vinculadas(rc, vinculadas)
            if not ok_v:
                return
            vistos.add(rn)
            destinos.append({
                "ruta": rc,
                "nombre": os.path.basename(rc.rstrip("\\/")) or rc,
                "es_raiz": es_raiz,
                "total": total,
            })

        for c in vinculadas:
            _agregar(c["ruta"], True, int(c.get("total") or 0))
        try:
            with self._cat() as cat:
                cat.ensure_dir_paths()
                rows = cat.con.execute(
                    "SELECT dir_path, MIN(path) AS muestra, COUNT(*) AS n FROM files "
                    "WHERE in_trash=0 AND dir_path IS NOT NULL AND dir_path != '' "
                    "GROUP BY dir_path ORDER BY n DESC, dir_path COLLATE NOCASE ASC LIMIT 400"
                ).fetchall()
                urows = [r["path"] for r in cat.con.execute("SELECT path FROM user_folders").fetchall()]
            for r in rows:
                dp = os.path.dirname(r["muestra"]) if r["muestra"] else r["dir_path"]
                _agregar(dp, False, int(r["n"] or 0))
            for up in urows:
                _agregar(up, False, 0)
        except Exception:
            pass

        return {"ok": True, "destinos": destinos}

    def gestor_mover_por_ids(self, file_ids: list[int], destino: str) -> dict:
        """Mueve fotos/vídeos identificados por `file_id` (desde Galería, Álbumes, Personas o Visor)
        a otra carpeta vinculada en disco usando Rust y sincroniza SQLite."""
        ids = [int(i) for i in (file_ids or []) if i is not None]
        if not ids:
            return {"ok": False, "mensaje": "No hay archivos seleccionados para mover."}
        rutas: list[str] = []
        with self._cat() as cat:
            for i0 in range(0, len(ids), 400):
                lote = ids[i0:i0 + 400]
                ph = ",".join("?" * len(lote))
                for r in cat.con.execute(f"SELECT path FROM files WHERE in_trash=0 AND id IN ({ph})", lote).fetchall():
                    if r["path"]:
                        rutas.append(str(r["path"]))
        if not rutas:
            return {"ok": False, "mensaje": "No se encontraron archivos activos para mover."}
        return self.gestor_mover_archivos(rutas, destino)

    def gestor_sacar_de_carpeta(self, rutas_archivos: list[str] | None = None,
                                rutas_carpetas: list[str] | None = None,
                                file_ids: list[int] | None = None) -> dict:
        """Saca fotos, vídeos y/o carpetas un nivel arriba (a la carpeta padre de su contenedor)
        directamente en disco vía Rust y sincroniza SQLite, manteniéndose siempre dentro de carpetas vinculadas."""
        vinculadas, _, _, _ = self._raices_vinculadas_info()
        por_dest_arch: dict[str, list[str]] = {}
        por_dest_carp: dict[str, list[str]] = {}
        errores: list[str] = []

        rutas_a = list(rutas_archivos or [])
        if file_ids:
            ids = [int(i) for i in file_ids if i is not None]
            if ids:
                with self._cat() as cat:
                    for i0 in range(0, len(ids), 400):
                        lote = ids[i0:i0 + 400]
                        ph = ",".join("?" * len(lote))
                        for r in cat.con.execute(f"SELECT path FROM files WHERE in_trash=0 AND id IN ({ph})", lote).fetchall():
                            if r["path"]:
                                rutas_a.append(str(r["path"]))

        for r in rutas_a:
            fp = _limpiar_ruta(r)
            if not fp or not os.path.isfile(fp):
                continue
            padre_actual = _limpiar_ruta(os.path.dirname(fp))
            abuelo = _limpiar_ruta(str(Path(padre_actual).parent))
            if _norm_ruta(abuelo) == _norm_ruta(padre_actual):
                errores.append(f"{os.path.basename(fp)}: ya está en el nivel superior.")
                continue
            ok_dest, _ = self._es_en_vinculadas(abuelo, vinculadas)
            if not ok_dest:
                errores.append(f"{os.path.basename(fp)}: ya está en la raíz vinculada.")
                continue
            por_dest_arch.setdefault(abuelo, []).append(fp)

        for r in (rutas_carpetas or []):
            cp = _limpiar_ruta(r)
            if not cp or not os.path.isdir(cp):
                continue
            padre_actual = _limpiar_ruta(str(Path(cp).parent))
            abuelo = _limpiar_ruta(str(Path(padre_actual).parent))
            if _norm_ruta(abuelo) == _norm_ruta(padre_actual):
                errores.append(f"{os.path.basename(cp)}: ya está en el nivel superior.")
                continue
            ok_dest, _ = self._es_en_vinculadas(abuelo, vinculadas)
            if not ok_dest:
                errores.append(f"{os.path.basename(cp)}: ya está en la raíz vinculada.")
                continue
            por_dest_carp.setdefault(abuelo, []).append(cp)

        movidos_arch = 0
        movidas_carp = 0
        cambios = []
        for dest, lote in por_dest_arch.items():
            res = self.gestor_mover_archivos(lote, dest)
            if res.get("ok"):
                movidos_arch += int(res.get("movidos") or 0)
                cambios.extend(res.get("cambios") or [])
            errores.extend(res.get("errores") or [])

        for dest, lote in por_dest_carp.items():
            res = self.gestor_mover_carpetas(lote, dest)
            if res.get("ok"):
                movidas_carp += int(res.get("movidas") or 0)
                cambios.extend(res.get("cambios") or [])
            errores.extend(res.get("errores") or [])

        total_mov = movidos_arch + movidas_carp
        if not total_mov:
            return {
                "ok": False,
                "movidos": 0,
                "errores": errores,
                "mensaje": errores[0] if errores else "Los elementos seleccionados ya están en la raíz vinculada.",
            }
        partes = []
        if movidas_carp:
            partes.append(f"{movidas_carp} carpeta{'s' if movidas_carp != 1 else ''}")
        if movidos_arch:
            partes.append(f"{movidos_arch} archivo{'s' if movidos_arch != 1 else ''}")
        return {
            "ok": True,
            "movidos": total_mov,
            "movidos_archivos": movidos_arch,
            "movidas_carpetas": movidas_carp,
            "cambios": cambios,
            "errores": errores,
            "mensaje": f"Sacado{'s' if total_mov != 1 else ''} {' y '.join(partes)} a la carpeta superior.",
        }

    def gestor_mover_archivos(self, rutas: list[str], destino: str) -> dict:
        """Mueve fotos/vídeos a `destino` (carpeta vinculada) usando Rust y actualiza SQLite."""
        dest_s = _limpiar_ruta(destino)
        vinculadas, _, _, _ = self._raices_vinculadas_info()
        ok_d, _ = self._es_en_vinculadas(dest_s, vinculadas)
        if not ok_d or not os.path.isdir(dest_s):
            return {"ok": False, "mensaje": "La carpeta destino debe estar dentro de tus carpetas vinculadas."}
        lista = []
        for r in (rutas or []):
            rs = _limpiar_ruta(r)
            if not rs:
                continue
            ok_s, _ = self._es_en_vinculadas(rs, vinculadas)
            if ok_s:
                lista.append(rs)
        if not lista:
            return {"ok": False, "mensaje": "No hay archivos válidos seleccionados para mover."}

        rfm = _rust_fm()
        if rfm is not None and hasattr(rfm, "fm_move_files"):
            res_raw = rfm.fm_move_files(lista, dest_s)
            motor = "rust"
        else:
            motor = "python"
            res_raw = []
            for src in lista:
                if not os.path.isfile(src) or os.path.splitext(src)[1].lower() not in MEDIA_EXTS:
                    res_raw.append((src, "", False, "Archivo no válido."))
                    continue
                cand = os.path.join(dest_s, os.path.basename(src))
                base, ext = os.path.splitext(os.path.basename(src))
                idx = 2
                while os.path.exists(cand):
                    cand = os.path.join(dest_s, f"{base} ({idx}){ext}")
                    idx += 1
                try:
                    shutil.move(src, cand)
                    res_raw.append((src, cand, True, ""))
                except OSError as exc:
                    res_raw.append((src, "", False, str(exc)))

        cambios = []
        errores = []
        for vieja, nueva, ok_f, err_f in res_raw:
            if ok_f and nueva:
                cambios.append({"origen": vieja, "destino": nueva})
            elif err_f:
                errores.append(f"{os.path.basename(vieja)}: {err_f}")

        # Sincronizar rutas en SQLite en sitio para no perder rostros, álbumes ni favoritos
        sincronizados = 0
        if cambios:
            try:
                with self._cat() as cat:
                    for ch in cambios:
                        vieja = ch["origen"]
                        nueva = ch["destino"]
                        nuevo_dir = os.path.dirname(nueva)
                        cur = cat.con.execute(
                            "UPDATE files SET path=?, dir_path=? WHERE path=?",
                            (nueva, nuevo_dir, vieja),
                        )
                        if cur.rowcount:
                            sincronizados += int(cur.rowcount)
                    cat.con.commit()
                if sincronizados and hasattr(self, "_invalidar_caches_catalogo"):
                    self._invalidar_caches_catalogo(limpiar_dups=True)
            except Exception:
                _log.exception("Error actualizando rutas en SQLite tras mover archivos")

        movidos = len(cambios)
        nom_dest = os.path.basename(dest_s.rstrip("\\/")) or dest_s
        return {
            "ok": movidos > 0,
            "motor": motor,
            "movidos": movidos,
            "sincronizados_catalogo": sincronizados,
            "cambios": cambios,
            "errores": errores,
            "mensaje": (
                f"{movidos} archivo{'s' if movidos != 1 else ''} movido{'s' if movidos != 1 else ''} a «{nom_dest}»."
                if movidos else (errores[0] if errores else "No se movió ningún archivo.")
            ),
        }

    def gestor_detalle(self, ruta: str) -> dict:
        """Devuelve el detalle para abrir CUALQUIER foto/vídeo en el visor interno de VisionAI
        (si está catalogado devuelve su detalle completo; si no, lo sirve internamente con /fmmedia)."""
        rs = str(ruta or "").strip()
        if not rs or not os.path.isfile(rs):
            return {"ok": False, "mensaje": "El archivo ya no existe en disco."}
        ext = os.path.splitext(rs)[1].lower()
        if ext not in MEDIA_EXTS:
            return {"ok": False, "mensaje": "Solo se pueden previsualizar imágenes y vídeos."}

        # 1) Si ya está en el catálogo, devolver el detalle nativo completo (rostros, álbumes, etc.)
        try:
            with self._cat() as cat:
                row = cat.con.execute(
                    "SELECT id FROM files WHERE in_trash=0 AND path=?", (rs,)
                ).fetchone()
            if row is not None:
                det = self.detalle(int(row["id"]))
                if det and det.get("ok"):
                    det["file_id"] = int(row["id"])
                    return det
        except Exception:
            pass

        # 2) Archivo en disco aún no catalogado: servir 100% internamente vía /fmmedia/<token>/<b64>
        es_vid = ext in _VIDEO_EXTS
        st = os.stat(rs)
        b64 = _b64_ruta(rs)
        fmmedia = self._fmmedia_base()
        url_directa = f"{fmmedia}{b64}" if fmmedia else ""
        url_stream = f"{fmmedia}{b64}/stream" if (fmmedia and es_vid) else ""

        ancho = 0
        alto = 0
        duracion = None
        if not es_vid:
            try:
                rfm = _rust_fm()
                if rfm is not None and hasattr(rfm, "probe_image_dims_batch"):
                    dims = rfm.probe_image_dims_batch([rs])
                    if dims and dims[0]:
                        ancho, alto = int(dims[0][0] or 0), int(dims[0][1] or 0)
            except Exception:
                pass
            if not ancho:
                try:
                    from PIL import Image
                    with Image.open(rs) as im:
                        ancho, alto = im.size
                except Exception:
                    pass
        else:
            try:
                from . import video_engine
                if video_engine.disponible():
                    import av  # type: ignore
                    with av.open(rs) as c:
                        if c.duration:
                            duracion = float(c.duration) / float(av.time_base)
                        if c.streams.video:
                            vs = c.streams.video[0]
                            ancho = int(vs.width or 0)
                            alto = int(vs.height or 0)
            except Exception:
                pass

        dur_ms = int(round(duracion * 1000)) if duracion else 0
        # Vídeos en contenedores/códecs complejos van directo al motor GPU interno (stream_interno)
        modo_vid = "probar_nativo" if ext in {".mp4", ".webm", ".m4v"} else "stream_interno"
        video_src = {
            "ok": True,
            "src": url_directa if modo_vid == "probar_nativo" else None,
            "stream_url": url_stream,
            "modo": modo_vid,
            "transcodificar": modo_vid == "stream_interno",
            "duracion_ms": dur_ms,
        } if es_vid else None

        return {
            "ok": True,
            "externo": True,
            "file_id": None,
            "grande": url_directa if not es_vid else None,
            "video_src": video_src,
            "item": {
                "id": None,
                "nombre": os.path.basename(rs),
                "ruta": rs,
                "carpeta": os.path.dirname(rs),
                "video": es_vid,
                "tamano": int(st.st_size),
                "mtime": float(st.st_mtime),
                "ancho": ancho,
                "alto": alto,
                "duracion": duracion,
                "ext": ext,
                "favorito": False,
            },
            "caras": [],
            "etiquetas": [],
            "albumes": [],
            "similares": [],
            "quality": {},
        }
