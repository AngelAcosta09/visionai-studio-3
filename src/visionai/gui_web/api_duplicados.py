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
        return {"fuente": data.get("fuente") or "catalogo", "grupos": grupos}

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

    def _excluir_conservados(self, estado):
        keeps = self._keeps_set()
        keeps_h = self._keeps_hashes_set()
        ids = sorted({
            int(m["file_id"]) for g in estado["grupos"] for m in g["miembros"]
            if m.get("file_id") is not None
        })
        activos: set[int] | None = None
        if ids:
            try:
                activos = set()
                with self._cat() as cat:
                    for i in range(0, len(ids), 900):
                        trozo = ids[i:i + 900]
                        ph = ",".join("?" * len(trozo))
                        for r in cat.con.execute(
                                f"SELECT id FROM files WHERE in_trash=0 AND id IN ({ph})", trozo):
                            activos.add(int(r["id"]))
            except Exception:
                activos = None
        grupos = []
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
                miembros.append(dict(m))
            if len(miembros) >= 2:
                mejor = max(miembros, key=self._clave_mejor)
                for m in miembros:
                    m["mejor"] = m is mejor
                grupos.append({"grupo": g["grupo"], "tipo": g.get("tipo", "similar"),
                               "miembros": miembros})
        # Mostrar siempre primero las copias exactas SHA-256 y luego las similares DINOv2
        grupos.sort(key=lambda g: (0 if g.get("tipo") == "exacto" else 1, g.get("grupo", 0)))
        return {"fuente": estado["fuente"], "grupos": grupos}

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
                        f"SELECT id, is_video, width, height, duration "
                        f"FROM files WHERE id IN ({ph})", trozo):
                    info[int(r["id"])] = r
        for g in grupos:
            for m in g["miembros"]:
                r = info.get(m.get("file_id"))
                m["video"] = bool(r["is_video"]) if r else False
                m["duracion"] = r["duration"] if r else None
                m["ancho"] = r["width"] if r else None
                m["alto"] = r["height"] if r else None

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
                return self._excluir_conservados({"fuente": "manifest", "grupos": salida})
        return None

    def duplicados(self) -> dict:
        estado = self._dups_estado()
        if estado is None:
            return {"fuente": None, "grupos": [],
                    "mensaje": "Aún no hay duplicados detectados. Ejecuta un indexado o analiza ahora."}
        return {"fuente": estado["fuente"], "grupos": estado["grupos"]}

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
            self._guardar_dups(self._dups)
            _log.info("duplicados: %s", stats)
            return {"cancelado": False, "grupos": len(salida), "medicion": stats}
        return self._lanzar("duplicados", fn, "Analizando duplicados…")

    @staticmethod
    def _ids_validos(ids) -> list:
        out = []
        for i in ids or []:
            try:
                out.append(int(i))
            except (TypeError, ValueError):
                continue
        return out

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

    def informe(self):
        man = self._manifest()
        if man is None:
            return None
        return build_informe(man).to_dict()

    def abrir_archivo(self, ruta) -> dict:
        try:
            os.startfile(str(ruta))  # noqa: S606 — Windows
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "mensaje": f"No se pudo abrir: {exc}"}

    def mostrar_en_carpeta(self, ruta) -> dict:
        try:
            subprocess.Popen(["explorer", "/select,", str(ruta)])
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "mensaje": f"No se pudo abrir: {exc}"}

    def abrir_carpeta(self, ruta) -> dict:
        try:
            os.startfile(str(ruta))  # noqa: S606
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "mensaje": f"No se pudo abrir: {exc}"}
