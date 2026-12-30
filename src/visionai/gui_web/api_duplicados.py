"""Mixin de duplicados seguros, excepciones, informe y acciones del SO (Fase 7)."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import time
from pathlib import Path

from ..core.report import build as build_informe

_log = logging.getLogger("visionai.gui_web")


class ApiDuplicadosMixin:
    """Duplicados seguros (exacto/similar), excepciones persistentes, informe y SO."""

    def _ruta_dups(self) -> Path:
        return self.salida / "ultimo_dups.json"

    def _clave_catalogo(self) -> str:
        try:
            return os.path.normcase(str(self.ruta_catalogo.resolve()))
        except OSError:
            return os.path.normcase(str(self.ruta_catalogo))

    def _guardar_dups(self, estado: dict) -> None:
        """Persiste el último análisis de duplicados para sobrevivir reinicios
        y evitar re-escanear bibliotecas grandes al conservar o papelar."""
        try:
            self.salida.mkdir(parents=True, exist_ok=True)
            ruta = self._ruta_dups()
            tmp = ruta.with_suffix(".json.tmp")
            payload = {
                "catalogo": self._clave_catalogo(),
                "fuente": estado.get("fuente", "catalogo"),
                "carpeta_origen": estado.get("carpeta_origen"),
                "incluir_subcarpetas": bool(estado.get("incluir_subcarpetas", True)),
                "grupos": estado.get("grupos", []),
            }
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, ruta)
        except OSError as exc:
            _log.debug("No se pudo guardar ultimo_dups.json: %s", exc)

    def _cargar_dups(self) -> dict | None:
        ruta = self._ruta_dups()
        try:
            data = json.loads(ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or data.get("catalogo") != self._clave_catalogo():
            return None
        grupos = data.get("grupos")
        if not isinstance(grupos, list):
            return None
        return {
            "fuente": data.get("fuente") or "catalogo",
            "carpeta_origen": data.get("carpeta_origen"),
            "incluir_subcarpetas": bool(data.get("incluir_subcarpetas", True)),
            "grupos": grupos,
        }

    def _keeps_set(self) -> set:
        if self._keeps is None:
            try:
                with self._cat() as cat:
                    self._keeps = cat.dup_keep_ids()
            except Exception:
                self._keeps = set()
        return self._keeps

    def _keeps_hashes_set(self) -> set:
        if self._keeps_hashes is None:
            try:
                with self._cat() as cat:
                    self._keeps_hashes = cat.dup_keep_hashes()
            except Exception:
                self._keeps_hashes = set()
        return self._keeps_hashes

    def _dups_es_pesado(self) -> bool:
        """True si cargar duplicados en frío requiere leer JSON >=2 MB."""
        if self._dups is not None:
            return len(self._dups.get("grupos") or []) > 1000
        for ruta in (self._ruta_dups(), self._ruta_manifiesto()):
            try:
                if ruta.stat().st_size >= 2 * 1024 * 1024:
                    return True
            except OSError:
                continue
        return False

    def _excluir_conservados(self, estado):
        keeps = self._keeps_set()
        keeps_h = self._keeps_hashes_set()
        # Comprobar huella ligera del catálogo antes de re-filtrar y copiar
        # miles de grupos de duplicados en cada refrescar() o listar().
        ocultar_b18 = bool(self._blur18_ocultar_activo())
        firma_cat = None
        try:
            with self._cat() as cat:
                rf = cat.con.execute(
                    "SELECT COUNT(*) n, COALESCE(SUM(in_trash), 0) tr, COALESCE(MAX(id), 0) mx, "
                    "COALESCE(SUM(CASE WHEN COALESCE(blur18, 0) != 0 THEN 1 ELSE 0 END), 0) b18 "
                    "FROM files"
                ).fetchone()
                firma_cat = (int(rf["n"]), int(rf["tr"]), int(rf["mx"]), int(rf["b18"]), ocultar_b18)
        except Exception:
            firma_cat = (ocultar_b18,)
        cache_key = (id(estado), len(estado.get("grupos") or []),
                     len(keeps), len(keeps_h), firma_cat)
        cache_f = getattr(self, "_dups_filtrado_cache", None)
        if cache_f is not None and cache_f[0] == cache_key:
            return cache_f[1]

        ids = sorted({
            int(m["file_id"]) for g in estado["grupos"] for m in g["miembros"]
            if m.get("file_id") is not None
        })
        activos: set[int] | None = None
        tamanos: dict[int, int] = {}
        if ids:
            try:
                b18_cond = " AND COALESCE(blur18, 0) = 0" if ocultar_b18 else ""
                with self._cat() as cat:
                    if len(ids) > 2000:
                        # 1 sola consulta indexada en vez de ~50 lotes IN(900) para 17k+ grupos
                        activos = set()
                        for r in cat.con.execute(f"SELECT id, size FROM files WHERE in_trash=0{b18_cond}"):
                            fid_r = int(r[0])
                            activos.add(fid_r)
                            if r[1] is not None:
                                tamanos[fid_r] = int(r[1])
                    else:
                        activos = set()
                        for i in range(0, len(ids), 900):
                            trozo = ids[i:i + 900]
                            ph = ",".join("?" * len(trozo))
                            for r in cat.con.execute(
                                    f"SELECT id, size FROM files WHERE in_trash=0{b18_cond} AND id IN ({ph})", trozo):
                                fid_r = int(r["id"])
                                activos.add(fid_r)
                                if r["size"] is not None:
                                    tamanos[fid_r] = int(r["size"])
            except Exception:
                activos = None
        grupos = []
        mapa: dict[int, dict] = {}
        es_modo_carpeta = (estado.get("fuente") == "carpeta" and bool(estado.get("carpeta_origen")))
        for g in estado["grupos"]:
            miembros = []
            for m in g["miembros"]:
                fid = m.get("file_id")
                if fid is not None and activos is not None and int(fid) not in activos:
                    continue
                if fid in keeps:
                    continue
                if m.get("hash") and str(m["hash"]) in keeps_h:
                    continue
                mc = dict(m)
                if not mc.get("carpeta") and mc.get("path"):
                    mc["carpeta"] = os.path.dirname(str(mc["path"]))
                if fid is not None and int(fid) in tamanos:
                    mc["bytes"] = tamanos[int(fid)]
                elif mc.get("bytes") is None:
                    mc["bytes"] = 0
                miembros.append(mc)
            if es_modo_carpeta:
                # En modo «carpeta en otras», un grupo solo sigue activo si conserva
                # al menos 1 archivo en la carpeta protegida y >=1 en otras carpetas.
                if not (any(m.get("en_origen") for m in miembros) and any(not m.get("en_origen") for m in miembros)):
                    continue
            if len(miembros) >= 2:
                elegida_id = g.get("elegida_id")
                elegida = next(
                    (m for m in miembros if elegida_id is not None and m.get("file_id") == int(elegida_id)),
                    None,
                )
                if elegida is not None:
                    mejor = elegida
                elif es_modo_carpeta:
                    origen_m = [m for m in miembros if m.get("en_origen")]
                    mejor = max(origen_m, key=self._clave_mejor) if origen_m else max(miembros, key=self._clave_mejor)
                else:
                    mejor = max(miembros, key=self._clave_mejor)
                for m in miembros:
                    m["mejor"] = m is mejor
                    fid = m.get("file_id")
                    if fid is not None:
                        mapa[int(fid)] = {"grupo": g["grupo"], "mejor": bool(m["mejor"])}
                grupos.append({
                    "grupo": g["grupo"],
                    "tipo": g.get("tipo", "similar"),
                    "elegida_id": int(elegida["file_id"]) if elegida is not None else None,
                    "miembros": miembros,
                })
        # Mostrar siempre primero las copias exactas SHA-256 y luego las similares DINOv2
        grupos.sort(key=lambda g: (0 if g.get("tipo") == "exacto" else 1, g.get("grupo", 0)))
        res = {
            "fuente": estado["fuente"],
            "carpeta_origen": estado.get("carpeta_origen"),
            "incluir_subcarpetas": bool(estado.get("incluir_subcarpetas", True)),
            "grupos": grupos,
        }
        self._dups_filtrado_cache = (cache_key, res, mapa)
        return res

    def _dups_mapa(self, *, solo_cache: bool = False) -> dict:
        """Mapa {file_id: {"grupo": int, "mejor": bool}} cacheado para _anotar_lote."""
        cache_f = getattr(self, "_dups_filtrado_cache", None)
        if solo_cache:
            if cache_f is not None:
                return cache_f[2]
            if self._dups_es_pesado():
                return {}
        if self._dups_estado() is None:
            return {}
        cache_f = getattr(self, "_dups_filtrado_cache", None)
        return cache_f[2] if cache_f is not None else {}

    @staticmethod
    def _clave_mejor(m) -> tuple:
        return (float(m.get("score") or 0.0), float(m.get("duracion") or 0.0),
                int(m.get("ancho") or 0) * int(m.get("alto") or 0))

    def _enriquecer_miembros(self, grupos) -> None:
        ids = sorted({m["file_id"] for g in grupos for m in g["miembros"]
                      if m.get("file_id") is not None})
        if not ids:
            return
        info: dict = {}
        with self._cat() as cat:
            for i in range(0, len(ids), 900):
                trozo = ids[i:i + 900]
                ph = ",".join("?" * len(trozo))
                for r in cat.con.execute(
                        f"SELECT id, is_video, width, height, duration, size "
                        f"FROM files WHERE id IN ({ph})", trozo):
                    info[int(r["id"])] = r
        for g in grupos:
            for m in g["miembros"]:
                r = info.get(m.get("file_id"))
                m["video"] = bool(r["is_video"]) if r else False
                m["duracion"] = r["duration"] if r else None
                m["ancho"] = r["width"] if r else None
                m["alto"] = r["height"] if r else None
                m["bytes"] = int(r["size"]) if (r and r["size"] is not None) else int(m.get("bytes") or 0)

    def _dups_estado(self):
        if self._dups is not None:
            return self._excluir_conservados(self._dups)
        guardado = self._cargar_dups()
        if guardado is not None:
            self._dups = guardado
            return self._excluir_conservados(self._dups)
        man = self._manifest()
        if man is not None:
            grupos: dict = {}
            tipos_man: dict = {}
            for f in man.get("files", []):
                g = f.get("duplicate_group")
                if g is None:
                    continue
                if f.get("duplicate_type"):
                    tipos_man[g] = f.get("duplicate_type")
                score = (f.get("quality") or {}).get("score", 0.0)
                grupos.setdefault(g, []).append({
                    "file_id": f.get("file_id"), "path": f.get("path"),
                    "nombre": Path(f.get("path") or "").name,
                    "score": round(float(score or 0.0), 3),
                    "hash": f.get("hash"),
                    "mejor": bool(f.get("is_best_of_group"))})
            if grupos:
                salida = []
                for g, m in sorted(grupos.items()):
                    hashes = {str(x.get("hash") or "").strip() for x in m}
                    es_exacto = (tipos_man.get(g) == "exacto") or (len(hashes) == 1 and "" not in hashes)
                    salida.append({"grupo": g, "tipo": "exacto" if es_exacto else "similar", "miembros": m})
                self._enriquecer_miembros(salida)
                for g in salida:
                    mejor = max(g["miembros"], key=self._clave_mejor)
                    for m in g["miembros"]:
                        m["mejor"] = m is mejor
                self._dups = {"fuente": "manifest", "grupos": salida}
                self._guardar_dups(self._dups)
                return self._excluir_conservados(self._dups)
        return None

    def duplicados(self) -> dict:
        estado = self._dups_estado()
        if estado is None:
            return {"fuente": None, "carpeta_origen": None, "grupos": [],
                    "mensaje": "Aún no hay duplicados detectados. Ejecuta un indexado o analiza ahora."}
        return {
            "fuente": estado["fuente"],
            "carpeta_origen": estado.get("carpeta_origen"),
            "incluir_subcarpetas": bool(estado.get("incluir_subcarpetas", True)),
            "grupos": estado["grupos"],
        }

    def _dups_base_global(self) -> dict | None:
        """Devuelve el último análisis global de duplicados disponible en RAM/disco/manifest."""
        backup = getattr(self, "_dups_global_backup", None)
        if backup is not None and backup.get("grupos") is not None:
            return backup
        if self._dups is not None and self._dups.get("fuente") not in ("carpeta", "carpeta_interna"):
            return self._dups
        guardado = self._cargar_dups()
        if guardado is not None and guardado.get("fuente") not in ("carpeta", "carpeta_interna"):
            return guardado
        est = self._dups_estado()
        if est is not None and est.get("fuente") not in ("carpeta", "carpeta_interna"):
            return est
        return None

    def duplicados_carpeta_en_otras(self, carpeta_origen, incluir_subcarpetas=True,
                                    forzar_reanalisis=False) -> dict:
        """Busca duplicados de los archivos de `carpeta_origen` dentro de OTRAS carpetas.

        Optimización: si ya existe un análisis global previo de la biblioteca y no se
        pidió `forzar_reanalisis=True`, filtra INSTANTÁNEAMENTE sobre los grupos ya
        analizados (milisegundos, cero re-escaneo de disco). El usuario puede pulsar
        «Reanalizar carpeta» si desea forzar un escaneo fresco.
        """
        carp_limpia = str(carpeta_origen or "").strip().strip('"').rstrip("\\/")
        if not carp_limpia:
            return {"ok": False, "mensaje": "Elige una carpeta de referencia."}
        incluir_sub = bool(incluir_subcarpetas)
        nombre_carp = os.path.basename(carp_limpia) or carp_limpia

        # Vía rápida instantánea sobre resultados ya analizados
        if not forzar_reanalisis:
            base = self._dups_base_global()
            if base is not None and isinstance(base.get("grupos"), list):
                d_norm = os.path.normcase(carp_limpia)
                pref_bs = d_norm + "\\"
                pref_sl = d_norm + "/"
                salida = []
                for g in base["grupos"]:
                    miembros = []
                    for m in g.get("miembros") or []:
                        mc = dict(m)
                        carp_m = mc.get("carpeta") or os.path.dirname(str(mc.get("path") or ""))
                        dp = os.path.normcase(str(carp_m).rstrip("\\/"))
                        es_orig = (dp == d_norm) or (incluir_sub and (dp.startswith(pref_bs) or dp.startswith(pref_sl)))
                        mc["carpeta"] = carp_m
                        mc["en_origen"] = es_orig
                        miembros.append(mc)
                    if not (any(x["en_origen"] for x in miembros) and any(not x["en_origen"] for x in miembros)):
                        continue
                    miembros.sort(key=lambda x: (0 if x["en_origen"] else 1, -self._clave_mejor(x)[0]))
                    orig_m = [x for x in miembros if x["en_origen"]]
                    mejor = max(orig_m, key=self._clave_mejor)
                    for x in miembros:
                        x["mejor"] = x is mejor
                    salida.append({
                        "grupo": g.get("grupo", len(salida)),
                        "tipo": g.get("tipo", "similar"),
                        "miembros": miembros,
                    })
                salida.sort(key=lambda x: (0 if x.get("tipo") == "exacto" else 1, x.get("grupo", 0)))
                self._dups_global_backup = base
                self._dups = {
                    "fuente": "carpeta",
                    "carpeta_origen": carp_limpia,
                    "incluir_subcarpetas": incluir_sub,
                    "grupos": salida,
                }
                self._dups_filtrado_cache = None
                self._guardar_dups(self._dups)
                return {
                    "ok": True,
                    "directo": True,
                    "desde_cache": True,
                    "grupos": len(salida),
                    "carpeta_origen": carp_limpia,
                    "mensaje": f"Filtrado al instante sobre el análisis previo: {len(salida)} grupo(s) en otras carpetas.",
                }

        def fn(reportar, cancelar):
            from ..core.duplicates import folder_vs_others_groups
            from ..engines.work_queue import Cancelada, comprobar

            d_norm = os.path.normcase(carp_limpia)
            pref_bs = d_norm + "\\"
            pref_sl = d_norm + "/"
            try:
                with self._cat() as cat:
                    cat.ensure_dir_paths()
                    keeps = cat.dup_keep_ids()
                    keeps_h = cat.dup_keep_hashes()
                    orig_rows = {}
                    other_rows = {}
                    for r in cat.con.execute(
                        "SELECT id, path, hash, is_video, duration, width, height, size, dir_path "
                        "FROM files WHERE in_trash=0 ORDER BY id"
                    ):
                        comprobar(cancelar)
                        if r["id"] in keeps or (r["hash"] and r["hash"] in keeps_h):
                            continue
                        dp = r["dir_path"] or ""
                        es_orig = (dp == d_norm) or (incluir_sub and (dp.startswith(pref_bs) or dp.startswith(pref_sl)))
                        if es_orig:
                            orig_rows[r["path"]] = r
                        else:
                            other_rows[r["path"]] = r

                    if not orig_rows:
                        self._dups = {
                            "fuente": "carpeta",
                            "carpeta_origen": carp_limpia,
                            "incluir_subcarpetas": incluir_sub,
                            "grupos": [],
                        }
                        self._dups_filtrado_cache = None
                        self._guardar_dups(self._dups)
                        return {"cancelado": False, "grupos": 0, "carpeta_origen": carp_limpia}

                    grupos, stats, fingerprints = folder_vs_others_groups(
                        cat, orig_rows.values(), other_rows.values(),
                        cancelar=cancelar, reportar=reportar,
                    )
                    all_rows = {**orig_rows, **other_rows}
                    ids = [all_rows[str(p)]["id"] for g in grupos for p in g["paths"] if str(p) in all_rows]
                    scores = {}
                    for i in range(0, len(ids), 900):
                        comprobar(cancelar)
                        batch = ids[i:i + 900]
                        for r in cat.con.execute(
                            f"SELECT file_id, quality FROM analyses WHERE file_id IN ({','.join('?' * len(batch))})",
                            batch,
                        ):
                            try:
                                scores[r["file_id"]] = round(float(json.loads(r["quality"] or "{}").get("score", 0)), 3)
                            except (ValueError, TypeError, AttributeError):
                                pass
                    salida = []
                    for gi, group in enumerate(grupos):
                        comprobar(cancelar)
                        miembros = []
                        for p in group["paths"]:
                            p_str = str(p)
                            r = all_rows.get(p_str)
                            if r is None:
                                continue
                            en_orig = p_str in orig_rows
                            huella = fingerprints.get(p_str)
                            miembros.append({
                                "file_id": r["id"],
                                "path": p_str,
                                "nombre": p.name,
                                "carpeta": os.path.dirname(p_str),
                                "en_origen": en_orig,
                                "score": scores.get(r["id"], 0.0),
                                "hash": (huella.full if huella else None) or r["hash"],
                                "video": bool(r["is_video"]),
                                "duracion": r["duration"],
                                "ancho": r["width"],
                                "alto": r["height"],
                            })
                        if not (any(m["en_origen"] for m in miembros) and any(not m["en_origen"] for m in miembros)):
                            continue
                        # Mostrar primero las copias de la carpeta protegida y luego las de otras carpetas
                        miembros.sort(key=lambda m: (0 if m["en_origen"] else 1, -self._clave_mejor(m)[0]))
                        orig_m = [m for m in miembros if m["en_origen"]]
                        mejor = max(orig_m, key=self._clave_mejor)
                        for m in miembros:
                            m["mejor"] = m is mejor
                        salida.append({"grupo": gi, "tipo": group["tipo"], "miembros": miembros})
                    comprobar(cancelar)
            except Cancelada:
                return {"cancelado": True, "grupos": 0}
            salida.sort(key=lambda g: (0 if g.get("tipo") == "exacto" else 1, g.get("grupo", 0)))
            if self._dups and self._dups.get("fuente") not in ("carpeta", "carpeta_interna"):
                self._dups_global_backup = self._dups
            self._dups = {
                "fuente": "carpeta",
                "carpeta_origen": carp_limpia,
                "incluir_subcarpetas": incluir_sub,
                "grupos": salida,
            }
            self._dups_filtrado_cache = None
            self._guardar_dups(self._dups)
            _log.info("duplicados_carpeta_en_otras(%s): %s", carp_limpia, stats)
            return {"cancelado": False, "grupos": len(salida), "carpeta_origen": carp_limpia, "medicion": stats}

        return self._lanzar("duplicados", fn, f"Buscando duplicados de «{nombre_carp}» en otras carpetas…")

    def duplicados_dentro_carpeta(self, carpeta_origen, incluir_subcarpetas=True,
                                  forzar_reanalisis=False) -> dict:
        """Busca duplicados DENTRO DE LA MISMA CARPETA (`carpeta_origen`), sin mezclar con el resto
        de la biblioteca. Si hay análisis global previo y no se pide reanálisis, filtra al instante."""
        carp_raw = str(carpeta_origen or "").strip().strip('"').replace("/", "\\")
        if len(carp_raw) == 2 and carp_raw[1] == ":":
            carp_limpia = carp_raw + "\\"
        else:
            carp_limpia = carp_raw.rstrip("\\") if len(carp_raw) > 3 else carp_raw
        if not carp_limpia:
            return {"ok": False, "mensaje": "Elige una carpeta para buscar duplicados internos."}
        incluir_sub = bool(incluir_subcarpetas)
        nombre_carp = os.path.basename(carp_limpia.rstrip("\\")) or carp_limpia
        d_norm = os.path.normcase(carp_limpia.rstrip("\\") if len(carp_limpia) > 3 else carp_limpia)
        pref_bs = d_norm if d_norm.endswith("\\") else (d_norm + "\\")
        pref_sl = pref_bs.replace("\\", "/")

        def _pertenece(carp_m: str) -> bool:
            dp = os.path.normcase(str(carp_m or "").replace("/", "\\"))
            if len(dp) > 3:
                dp = dp.rstrip("\\")
            return (dp == d_norm) or (incluir_sub and (dp.startswith(pref_bs) or dp.startswith(pref_sl)))

        # Vía rápida instantánea sobre resultados ya analizados
        if not forzar_reanalisis:
            base = self._dups_base_global()
            if base is not None and isinstance(base.get("grupos"), list):
                salida = []
                for g in base["grupos"]:
                    dentro = []
                    for m in g.get("miembros") or []:
                        carp_m = m.get("carpeta") or os.path.dirname(str(m.get("path") or ""))
                        if _pertenece(carp_m):
                            mc = dict(m)
                            mc["carpeta"] = carp_m
                            mc["en_origen"] = True
                            dentro.append(mc)
                    if len(dentro) < 2:
                        continue
                    dentro.sort(key=lambda x: -self._clave_mejor(x)[0])
                    mejor = max(dentro, key=self._clave_mejor)
                    for x in dentro:
                        x["mejor"] = x is mejor
                    salida.append({
                        "grupo": g.get("grupo", len(salida)),
                        "tipo": g.get("tipo", "similar"),
                        "miembros": dentro,
                    })
                salida.sort(key=lambda x: (0 if x.get("tipo") == "exacto" else 1, x.get("grupo", 0)))
                if self._dups and self._dups.get("fuente") not in ("carpeta", "carpeta_interna"):
                    self._dups_global_backup = self._dups
                self._dups = {
                    "fuente": "carpeta_interna",
                    "carpeta_origen": carp_limpia,
                    "incluir_subcarpetas": incluir_sub,
                    "grupos": salida,
                }
                self._dups_filtrado_cache = None
                self._guardar_dups(self._dups)
                return {
                    "ok": True,
                    "directo": True,
                    "grupos": len(salida),
                    "carpeta_origen": carp_limpia,
                    "mensaje": (
                        f"{len(salida)} grupo(s) de duplicados dentro de «{nombre_carp}»."
                        if salida else f"No hay duplicados dentro de «{nombre_carp}» en el análisis actual."
                    ),
                }

        # Reanálisis dedicado únicamente a los archivos dentro de `carpeta_origen`
        def fn(reportar, cancelar):
            from ..core.duplicates import catalog_groups_typed
            from ..engines.work_queue import Cancelada, comprobar
            try:
                with self._cat() as cat:
                    cat.ensure_dir_paths()
                    keeps = cat.dup_keep_ids()
                    keeps_h = cat.dup_keep_hashes()
                    rows_carp = []
                    por_ruta = {}
                    for r in cat.con.execute(
                        "SELECT id, path, hash, is_video, duration, width, height, size, dir_path "
                        "FROM files WHERE in_trash=0 ORDER BY id"
                    ):
                        comprobar(cancelar)
                        if r["id"] in keeps or (r["hash"] and r["hash"] in keeps_h):
                            continue
                        if _pertenece(r["dir_path"] or os.path.dirname(r["path"])):
                            rows_carp.append(r)
                            por_ruta[r["path"]] = r
                    if len(rows_carp) < 2:
                        if self._dups and self._dups.get("fuente") not in ("carpeta", "carpeta_interna"):
                            self._dups_global_backup = self._dups
                        self._dups = {
                            "fuente": "carpeta_interna",
                            "carpeta_origen": carp_limpia,
                            "incluir_subcarpetas": incluir_sub,
                            "grupos": [],
                        }
                        self._dups_filtrado_cache = None
                        self._guardar_dups(self._dups)
                        return {"cancelado": False, "grupos": 0, "carpeta_origen": carp_limpia}

                    grupos, _stats, fingerprints = catalog_groups_typed(
                        cat, rows_carp, cancelar=cancelar, reportar=reportar,
                    )
                    ids = [por_ruta[str(p)]["id"] for g in grupos for p in g["paths"] if str(p) in por_ruta]
                    scores = {}
                    for i in range(0, len(ids), 900):
                        comprobar(cancelar)
                        batch = ids[i:i + 900]
                        for r in cat.con.execute(
                            f"SELECT file_id, quality FROM analyses WHERE file_id IN ({','.join('?' * len(batch))})",
                            batch,
                        ):
                            try:
                                scores[r["file_id"]] = round(float(json.loads(r["quality"] or "{}").get("score", 0)), 3)
                            except (ValueError, TypeError, AttributeError):
                                pass
                    salida = []
                    for gi, group in enumerate(grupos):
                        comprobar(cancelar)
                        miembros = []
                        for p in group["paths"]:
                            p_str = str(p)
                            r = por_ruta.get(p_str)
                            if r is None:
                                continue
                            huella = fingerprints.get(p_str)
                            miembros.append({
                                "file_id": r["id"],
                                "path": p_str,
                                "nombre": p.name,
                                "carpeta": os.path.dirname(p_str),
                                "en_origen": True,
                                "score": scores.get(r["id"], 0.0),
                                "hash": (huella.full if huella else None) or r["hash"],
                                "video": bool(r["is_video"]),
                                "duracion": r["duration"],
                                "ancho": r["width"],
                                "alto": r["height"],
                            })
                        if len(miembros) < 2:
                            continue
                        miembros.sort(key=lambda m: -self._clave_mejor(m)[0])
                        mejor = max(miembros, key=self._clave_mejor)
                        for m in miembros:
                            m["mejor"] = m is mejor
                        salida.append({"grupo": gi, "tipo": group["tipo"], "miembros": miembros})
                    comprobar(cancelar)
            except Cancelada:
                return {"cancelado": True}

            salida.sort(key=lambda g: (0 if g["tipo"] == "exacto" else 1, g["grupo"]))
            if self._dups and self._dups.get("fuente") not in ("carpeta", "carpeta_interna"):
                self._dups_global_backup = self._dups
            self._dups = {
                "fuente": "carpeta_interna",
                "carpeta_origen": carp_limpia,
                "incluir_subcarpetas": incluir_sub,
                "grupos": salida,
            }
            self._dups_filtrado_cache = None
            self._guardar_dups(self._dups)
            return {"cancelado": False, "grupos": len(salida), "carpeta_origen": carp_limpia}

        return self._lanzar("duplicados", fn, f"Buscando duplicados dentro de «{nombre_carp}»…")

    def duplicados_quitar_carpeta(self) -> dict:
        """Deselecciona la carpeta protegida activa y vuelve a los duplicados globales
        sin forzar un re-escaneo completo."""
        backup = getattr(self, "_dups_global_backup", None)
        if backup is not None:
            self._dups = backup
            self._guardar_dups(self._dups)
        else:
            self._dups = None
            try:
                ruta = self._ruta_dups()
                if ruta.is_file():
                    ruta.unlink()
            except OSError:
                pass
        self._dups_filtrado_cache = None
        return {"ok": True, "mensaje": "Filtro de carpeta deseleccionado; mostrando duplicados globales."}

    def duplicados_analizar(self) -> dict:
        def fn(reportar, cancelar):
            from ..core.duplicates import catalog_groups_typed
            from ..engines.work_queue import Cancelada, comprobar

            try:
                with self._cat() as cat:
                    keeps = cat.dup_keep_ids()
                    keeps_h = cat.dup_keep_hashes()
                    rows = {}
                    for r in cat.con.execute("""SELECT id, path, hash, is_video, duration, width, height
                                               FROM files WHERE in_trash=0 ORDER BY id"""):
                        comprobar(cancelar)
                        if r["id"] not in keeps and r["hash"] not in keeps_h:
                            rows[r["path"]] = r
                    grupos, stats, fingerprints = catalog_groups_typed(
                        cat, rows.values(), cancelar=cancelar, reportar=reportar)
                    ids = [rows[str(p)]["id"] for g in grupos for p in g["paths"]]
                    scores = {}
                    for i in range(0, len(ids), 900):
                        comprobar(cancelar)
                        batch = ids[i:i+900]
                        for r in cat.con.execute(
                                f"SELECT file_id, quality FROM analyses WHERE file_id IN ({','.join('?'*len(batch))})", batch):
                            try:
                                scores[r["file_id"]] = round(float(json.loads(r["quality"] or "{}").get("score", 0)), 3)
                            except (ValueError, TypeError, AttributeError):
                                pass
                    salida = []
                    for gi, group in enumerate(grupos):
                        comprobar(cancelar)
                        miembros = []
                        for p in group["paths"]:
                            r = rows[str(p)]
                            huella = fingerprints[str(p)]
                            miembros.append({"file_id": r["id"], "path": str(p), "nombre": p.name,
                                             "score": scores.get(r["id"], 0.0),
                                             "hash": huella.full or r["hash"], "video": bool(r["is_video"]),
                                             "duracion": r["duration"], "ancho": r["width"], "alto": r["height"]})
                        mejor = max(miembros, key=self._clave_mejor)
                        for m in miembros:
                            m["mejor"] = m is mejor
                        salida.append({"grupo": gi, "tipo": group["tipo"], "miembros": miembros})
                    comprobar(cancelar)
            except Cancelada:
                return {"cancelado": True, "grupos": 0}
            salida.sort(key=lambda g: (0 if g.get("tipo") == "exacto" else 1, g.get("grupo", 0)))
            self._dups = {"fuente": "catalogo", "grupos": salida}
            self._dups_filtrado_cache = None
            self._guardar_dups(self._dups)
            _log.info("duplicados: %s", stats)
            return {"cancelado": False, "grupos": len(salida), "medicion": stats}
        return self._lanzar("duplicados", fn, "Analizando duplicados…")

    def duplicados_y_rostros(self, incluir_videos: bool = True) -> dict:
        """Ejecuta búsqueda de duplicados (GPU/Rust) y detección/agrupación de rostros
        (buffalo_l) EN PARALELO dentro de una sola tarea combinada cancelable."""
        import threading
        from .. import config

        estado_mod = self._estado_modelos()
        buffalo_path = config.find_model(config.BUFFALO_L) if self._face_engine is None else None
        hay_buffalo = bool(
            self._face_engine is not None
            or (estado_mod["buffalo"] and buffalo_path and any(p.is_file() for p in Path(buffalo_path).glob("*.onnx")))
        )
        if not hay_buffalo:
            return {
                "ok": False,
                "mensaje": "Faltan los pesos de buffalo_l para detectar rostros (colócalos en models/buffalo_l).",
                "modelos_faltantes": ["buffalo_l"],
            }

        def fn(reportar, cancelar):
            from ..core.duplicates import catalog_groups_typed
            from ..core.library_analysis import detectar_y_agrupar_rostros
            from ..engines.work_queue import Cancelada, comprobar

            lock_p = threading.Lock()
            prog = {
                "dup_h": 0, "dup_t": 100, "dup_m": "Iniciando duplicados…",
                "ros_h": 0, "ros_t": 100, "ros_m": "Iniciando rostros…",
            }
            res_dup: dict = {"grupos": 0, "cancelado": False, "error": None}
            res_ros: dict = {"rostros": 0, "personas_creadas": 0, "errores": 0, "cancelado": False, "error": None}

            def _emitir():
                with lock_p:
                    p_d = (prog["dup_h"] / max(prog["dup_t"], 1))
                    p_r = (prog["ros_h"] / max(prog["ros_t"], 1))
                    pct = int(round(50.0 * min(1.0, p_d) + 50.0 * min(1.0, p_r)))
                    msg = f"Duplicados: {prog['dup_m']} · Rostros: {prog['ros_m']}"
                reportar(pct, 100, msg)

            def _rep_dup(h, t, m=""):
                with lock_p:
                    prog["dup_h"], prog["dup_t"] = int(h), max(int(t), 1)
                    if m:
                        prog["dup_m"] = str(m)
                _emitir()

            def _rep_ros(h, t, m=""):
                with lock_p:
                    prog["ros_h"], prog["ros_t"] = int(h), max(int(t), 1)
                    if m:
                        prog["ros_m"] = str(m)
                _emitir()

            def _run_dups():
                try:
                    with self._cat() as cat:
                        keeps = cat.dup_keep_ids()
                        keeps_h = cat.dup_keep_hashes()
                        rows = {}
                        for r in cat.con.execute(
                            "SELECT id, path, hash, is_video, duration, width, height "
                            "FROM files WHERE in_trash=0 ORDER BY id"
                        ):
                            comprobar(cancelar)
                            if r["id"] not in keeps and r["hash"] not in keeps_h:
                                rows[r["path"]] = r
                        grupos, stats, fingerprints = catalog_groups_typed(
                            cat, rows.values(), cancelar=cancelar, reportar=_rep_dup
                        )
                        ids = [rows[str(p)]["id"] for g in grupos for p in g["paths"]]
                        scores = {}
                        for i in range(0, len(ids), 900):
                            comprobar(cancelar)
                            batch = ids[i:i + 900]
                            for r in cat.con.execute(
                                f"SELECT file_id, quality FROM analyses WHERE file_id IN ({','.join('?' * len(batch))})",
                                batch,
                            ):
                                try:
                                    scores[r["file_id"]] = round(float(json.loads(r["quality"] or "{}").get("score", 0)), 3)
                                except (ValueError, TypeError, AttributeError):
                                    pass
                        salida = []
                        for gi, group in enumerate(grupos):
                            comprobar(cancelar)
                            miembros = []
                            for p in group["paths"]:
                                r = rows[str(p)]
                                huella = fingerprints[str(p)]
                                miembros.append({
                                    "file_id": r["id"], "path": str(p), "nombre": p.name,
                                    "score": scores.get(r["id"], 0.0),
                                    "hash": huella.full or r["hash"], "video": bool(r["is_video"]),
                                    "duracion": r["duration"], "ancho": r["width"], "alto": r["height"],
                                })
                            mejor = max(miembros, key=self._clave_mejor)
                            for m in miembros:
                                m["mejor"] = m is mejor
                            salida.append({"grupo": gi, "tipo": group["tipo"], "miembros": miembros})
                        comprobar(cancelar)
                    salida.sort(key=lambda g: (0 if g.get("tipo") == "exacto" else 1, g.get("grupo", 0)))
                    self._dups = {"fuente": "catalogo", "grupos": salida}
                    self._dups_filtrado_cache = None
                    self._guardar_dups(self._dups)
                    res_dup["grupos"] = len(salida)
                    _rep_dup(100, 100, f"{len(salida)} grupo(s)")
                except Cancelada:
                    res_dup["cancelado"] = True
                except Exception as exc:
                    res_dup["error"] = f"{type(exc).__name__}: {exc}"

            def _run_rostros():
                face_engine = self._face_engine
                creado = False
                try:
                    if face_engine is None:
                        from ..engines.faces import FaceEngine
                        face_engine = FaceEngine()
                        creado = True
                    with self._cat() as cat:
                        out = detectar_y_agrupar_rostros(
                            cat, face_engine, _rep_ros, cancelar,
                            incluir_videos=bool(incluir_videos),
                        )
                    res_ros.update(out)
                    _rep_ros(100, 100, f"{out.get('rostros', 0)} rostro(s)")
                except Exception as exc:
                    res_ros["error"] = f"{type(exc).__name__}: {exc}"
                finally:
                    if creado:
                        face_engine = None

            t_d = threading.Thread(target=_run_dups, name="par-dups", daemon=True)
            t_r = threading.Thread(target=_run_rostros, name="par-rostros", daemon=True)
            t_d.start()
            t_r.start()
            t_d.join()
            t_r.join()
            self._liberar_memoria()
            return {
                "cancelado": bool(cancelar() or res_dup["cancelado"] or res_ros["cancelado"]),
                "grupos": int(res_dup.get("grupos") or 0),
                "rostros": int(res_ros.get("rostros") or 0),
                "personas_creadas": int(res_ros.get("personas_creadas") or 0),
                "errores": int(res_ros.get("errores") or 0),
                "error_duplicados": res_dup.get("error"),
                "error_rostros": res_ros.get("error"),
            }

        return self._lanzar("duplicados_y_rostros", fn, "Analizando duplicados y rostros en paralelo…")

    @staticmethod
    def _ids_validos(ids) -> list:
        out = []
        for i in ids or []:
            try:
                out.append(int(i))
            except (TypeError, ValueError):
                continue
        return out

    def dups_elegir(self, grupo_id, file_id) -> dict:
        """Elige explícitamente qué foto o vídeo conservar dentro de un grupo de duplicados.

        La copia elegida pasa a ser la protegida («mejor=True»), mientras que el
        resto de copias del grupo quedan disponibles para enviarse a la papelera.
        La elección persiste en `ultimo_dups.json` y se respeta al pulsar
        «Papelar el resto» o «Papelera solo exactos».
        """
        try:
            gid = int(grupo_id)
            fid = int(file_id)
        except (TypeError, ValueError):
            return {"ok": False, "mensaje": "Identificador de grupo o archivo no válido."}
        estado = self._dups
        if estado is None:
            estado = self._cargar_dups()
            if estado is None:
                estado = self._dups_estado()
            if estado is not None:
                self._dups = estado
        if not estado or not estado.get("grupos"):
            return {"ok": False, "mensaje": "No hay grupos de duplicados cargados."}
        objetivo = next((g for g in estado["grupos"] if int(g.get("grupo", -1)) == gid), None)
        if objetivo is None:
            return {"ok": False, "mensaje": "Ese grupo de duplicados ya no está disponible."}
        miembros = objetivo.get("miembros") or []
        elegido = next((m for m in miembros if m.get("file_id") is not None and int(m["file_id"]) == fid), None)
        if elegido is None:
            return {"ok": False, "mensaje": "Ese archivo no pertenece al grupo indicado."}
        objetivo["elegida_id"] = fid
        for m in miembros:
            m["mejor"] = (m.get("file_id") is not None and int(m["file_id"]) == fid)
        self._dups_filtrado_cache = None
        self._guardar_dups(self._dups)
        nombre = elegido.get("nombre") or Path(elegido.get("path") or "").name or str(fid)
        return {
            "ok": True,
            "grupo": gid,
            "file_id": fid,
            "mensaje": f"Se conservará «{nombre}» en este grupo; el resto puede enviarse a la papelera.",
        }

    def dups_conservar(self, ids) -> dict:
        ids = self._ids_validos(ids)
        if not ids:
            return {"ok": False, "mensaje": "No hay archivos que conservar."}
        conservados = 0
        with self._cat() as cat:
            for fid in ids:
                fila = cat.get_file(fid)
                if fila is None:
                    continue
                cat.dup_conservar(fid, str(fila["path"]), fila["hash"])
                conservados += 1
        self._keeps = None
        self._keeps_hashes = None
        self._dups_filtrado_cache = None
        if not conservados:
            return {"ok": False, "mensaje": "Esos archivos ya no están en el catálogo."}
        return {"ok": True, "n": conservados,
                "mensaje": ("Conservado: no reaparecerá como duplicado en futuros "
                            "análisis. Puedes reevaluarlo en «Excepciones conservadas»."
                            if conservados == 1 else
                            f"{conservados} archivos conservados: no reaparecerán como "
                            "duplicados. Puedes reevaluarlos en «Excepciones conservadas».")}

    def dups_reevaluar(self, ids) -> dict:
        ids = self._ids_validos(ids)
        if not ids:
            return {"ok": False, "mensaje": "No hay excepciones que reevaluar."}
        with self._cat() as cat:
            n = cat.dup_reevaluar(ids)
        self._keeps = None
        self._keeps_hashes = None
        self._dups_filtrado_cache = None
        return {"ok": True, "n": n,
                "mensaje": (f"{n} excepción reevaluada: volverá a analizarse." if n == 1
                            else f"{n} excepciones reevaluadas: volverán a analizarse.")}

    def dups_excepciones(self) -> dict:
        with self._cat() as cat:
            filas = cat.dup_keeps_lista()
        return {"ok": True, "excepciones": [
            {"file_id": int(r["file_id"]),
             "nombre": Path(r["path"]).name or r["path"],
             "ruta": r["path"],
             "cuando": time.strftime("%d/%m/%Y %H:%M", time.localtime(r["decided_at"])),
             "papelera": bool(r["in_trash"])} for r in filas]}

    _INFORME_LISTA_MAX = 60

    @classmethod
    def _compactar_informe(cls, datos: dict, limite: int | None = None) -> dict:
        """Recorta las listas grandes (`cola_revision`, `duplicados`) a un máximo
        de `limite` elementos preservando siempre los totales exactos para la UI."""
        if not isinstance(datos, dict):
            return datos
        lim = int(limite if limite is not None else cls._INFORME_LISTA_MAX)
        out = dict(datos)
        for clave in ("cola_revision", "duplicados"):
            lista = out.get(clave)
            if isinstance(lista, list):
                tot_key = f"{clave}_total"
                tot_prev = out.get(tot_key)
                tot = max(int(tot_prev) if tot_prev is not None else 0, len(lista))
                out[tot_key] = tot
                if len(lista) > lim:
                    out[clave] = lista[:lim]
        return out

    def informe(self):
        res = self._cargar_informe_resumen()
        if res is not None:
            orig = res["informe"]
            compacto = self._compactar_informe(orig)
            # Si existía un resumen antiguo sobredimensionado (>60 ítems en cola/dups),
            # reescribirlo compacto en disco para futuras cargas instantáneas (<20 KB).
            if (
                isinstance(orig, dict)
                and (
                    len(orig.get("cola_revision") or []) > self._INFORME_LISTA_MAX
                    or len(orig.get("duplicados") or []) > self._INFORME_LISTA_MAX
                    or "cola_revision_total" not in orig
                )
            ):
                try:
                    ruta_r = self._ruta_informe_resumen()
                    nuevo_res = dict(res, informe=compacto)
                    tmp = ruta_r.with_suffix(".json.tmp")
                    tmp.write_text(json.dumps(nuevo_res, ensure_ascii=False), encoding="utf-8")
                    os.replace(tmp, ruta_r)
                except OSError:
                    pass
            return compacto
        man = self._manifest()
        if man is None:
            return None
        datos = self._compactar_informe(build_informe(man).to_dict())
        self._guardar_informe_resumen(man, datos)
        return datos

    _EXTS_PROHIBIDAS_ABRIR = frozenset({
        ".exe", ".bat", ".cmd", ".com", ".msi", ".ps1", ".vbs", ".vbe",
        ".js", ".jse", ".wsf", ".wsh", ".scr", ".pif", ".lnk", ".reg",
        ".hta", ".cpl", ".inf",
    })

    def _ruta_autorizada_so(
        self,
        ruta,
        *,
        solo_archivo_seguro: bool = False,
        permitir_catalogo: bool = False,
    ) -> tuple[Path | None, str]:
        """Valida que la ruta exista en disco y pertenezca al catálogo, carpetas
        vinculadas o salidas generadas (`salida/mejoradas`). Nunca autoriza de
        forma general la carpeta padre de `catalog.db` ni URLs o ejecutables."""
        s = str(ruta or "").strip()
        if not s:
            return None, "Ruta vacía."
        if "://" in s or s.lower().startswith(("mailto:", "ms-", "javascript:", "file:")):
            return None, "No se permite abrir enlaces o esquemas externos."
        p = Path(s)
        try:
            res = p.resolve()
        except OSError:
            res = p
        if not res.exists():
            return None, "La ruta no existe en disco."
        if solo_archivo_seguro:
            if not res.is_file():
                return None, "Solo se pueden abrir archivos existentes."
            if res.suffix.lower() in self._EXTS_PROHIBIDAS_ABRIR:
                return None, "Por seguridad no se ejecutan archivos ejecutables o scripts."

        from ..core.catalog import Catalog
        s_norm = Catalog._norm_folder(res)
        # 1) Mostrar en carpeta el propio archivo del catálogo activo (nunca abrirlo con startfile)
        if permitir_catalogo and not solo_archivo_seguro:
            try:
                if s_norm == Catalog._norm_folder(self.ruta_catalogo.resolve()):
                    return res, ""
            except OSError:
                pass
        # 2) Salidas generadas por Saturn (copias restauradas en salida/mejoradas)
        try:
            dir_mej = (self.salida / "mejoradas").resolve()
            if Catalog._en_carpeta(s_norm, Catalog._norm_folder(dir_mej)):
                return res, ""
        except OSError:
            pass
        # 3) Rutas registradas en files o bajo carpetas vinculadas
        try:
            with self._cat() as cat:
                cat.ensure_dir_paths()
                # Coincidencia exacta de archivo catalogado
                if cat.con.execute(
                    "SELECT 1 FROM files WHERE path = ? COLLATE NOCASE LIMIT 1",
                    (str(res),),
                ).fetchone():
                    return res, ""
                # Subcarpeta que contiene archivos catalogados (solo para revelar carpeta)
                if not solo_archivo_seguro:
                    dp = os.path.normcase(str(res).rstrip("\\/"))
                    dp_esc = dp.replace("|", "||").replace("%", "|%").replace("_", "|_")
                    if cat.con.execute(
                        "SELECT 1 FROM files WHERE dir_path = ? OR dir_path LIKE ? ESCAPE '|' LIMIT 1",
                        (dp, dp_esc + os.sep + "%"),
                    ).fetchone():
                        return res, ""
                for row in cat.con.execute("SELECT path FROM linked_folders").fetchall():
                    if Catalog._en_carpeta(s_norm, Catalog._norm_folder(row["path"])):
                        return res, ""
        except Exception:
            pass
        return None, "Esa ruta no pertenece al catálogo ni a tus carpetas vinculadas."

    def abrir_archivo(self, ruta) -> dict:
        p, err = self._ruta_autorizada_so(ruta, solo_archivo_seguro=True, permitir_catalogo=False)
        if p is None:
            return {"ok": False, "mensaje": f"No se pudo abrir: {err}"}
        try:
            os.startfile(str(p))  # noqa: S606 — Windows
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "mensaje": f"No se pudo abrir: {exc}"}

    def mostrar_en_carpeta(self, ruta) -> dict:
        p, err = self._ruta_autorizada_so(ruta, solo_archivo_seguro=False, permitir_catalogo=True)
        if p is None:
            return {"ok": False, "mensaje": f"No se pudo abrir: {err}"}
        try:
            subprocess.Popen(["explorer", "/select,", str(p)])
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "mensaje": f"No se pudo abrir: {exc}"}
