"""Mixin de restauración y mejora de fotos y vídeos con IA local (Mejorar IA)."""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import secrets
import shutil
import threading
import time
from pathlib import Path

class _LazyEnhance:
    """Importa `visionai.engines.enhance` solo al usarse (ahorra PIL/numpy/seedvr2 en el arranque)."""
    _mod = None

    def __getattr__(self, name: str):
        mod = self._mod
        if mod is None:
            from ..engines import enhance as _e
            self._mod = _e
            mod = _e
        return getattr(mod, name)


enhance = _LazyEnhance()

_log = logging.getLogger("visionai.gui_web.mejora")

_BLOQUE_SEGUNDOS = 15.0  # checkpoint en disco cada 15 s de vídeo
_MAX_PREVIEW_CLIPS = 32  # tope de clips en salida/mejoradas/.previews/


class ApiMejoraMixin:
    """Vista Mejorar IA: preview Antes/Después, cola con pausa/reanudación y GPU."""

    def _dir_mejoradas(self) -> Path:
        return self.salida / "mejoradas"

    def _dir_previews_mejora(self) -> Path:
        return self._dir_mejoradas() / ".previews"

    def _mejora_hw(self) -> dict:
        """Hardware GPU/NVENC cacheado para que abrir Mejorar IA o lanzar trabajos
        no repita cold-imports ni sondas de ffmpeg en cada clic."""
        hw = getattr(self, "_hw_cache", None)
        if hw is None:
            hw = enhance.estado_hardware()
            self._hw_cache = hw
        return hw

    def _mej_podar_previews(self) -> None:
        d = self._dir_previews_mejora()
        if not d.is_dir():
            return
        try:
            archivos = sorted(
                (p for p in d.glob("*.mp4") if p.is_file()),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            for viejo in archivos[_MAX_PREVIEW_CLIPS:]:
                viejo.unlink(missing_ok=True)
        except OSError:
            pass

    def _mejora_init_estado(self) -> None:
        if not hasattr(self, "_mej_lock"):
            self._mej_lock = threading.Lock()
        if not hasattr(self, "_mej_gpu_sem"):
            self._mej_gpu_sem = threading.Semaphore(1)
        if not hasattr(self, "_mej_prev"):
            self._mej_prev = {
                "activa": False,
                "tipo": "",
                "nombre": "",
                "hecho": 0,
                "total": 100,
                "mensaje": "",
                "cancelar": False,
                "proc": None,
            }
        if not hasattr(self, "_mej_jobs"):
            self._mej_jobs: dict[str, dict] = {}
            self._mej_cargar_checkpoints()

    def _mej_cargar_checkpoints(self) -> None:
        """Recupera trabajos pausados de sesiones anteriores desde disco."""
        d = self._dir_mejoradas()
        if not d.is_dir():
            return
        for ckpt in sorted(d.glob(".ckpt_*")):
            st_file = ckpt / "state.json"
            if not st_file.is_file():
                continue
            try:
                data = json.loads(st_file.read_text(encoding="utf-8"))
                jid = str(data.get("id") or "")
                if not jid:
                    continue
                if data.get("estado") in ("corriendo", "en_cola"):
                    data["estado"] = "pausado"
                data.setdefault("pausa_solicitada", False)
                data.setdefault("cancelar_solicitada", False)
                self._mej_jobs[jid] = data
            except Exception:
                continue

    def _mej_guardar_state(self, job: dict) -> None:
        ckpt = Path(job["ckpt_dir"])
        ckpt.mkdir(parents=True, exist_ok=True)
        copia = {k: v for k, v in job.items() if k not in ("proc", "thread")}
        (ckpt / "state.json").write_text(json.dumps(copia, ensure_ascii=False, indent=2),
                                         encoding="utf-8")

    def _mej_vista_job(self, job: dict) -> dict:
        return {
            "id": job["id"],
            "file_id": job["file_id"],
            "nombre": job["nombre"],
            "es_video": bool(job["es_video"]),
            "perfil": job["perfil_lbl"],
            "estado": job["estado"],
            "bloque_actual": int(job.get("bloque_actual", 0)),
            "bloques_total": int(job.get("bloques_total", 1)),
            "vram": job.get("vram", "—"),
            "restante": job.get("restante", ""),
            "salida_path": job.get("salida_path", ""),
            "salida_file_id": job.get("salida_file_id"),
            "error": job.get("error"),
        }

    def mejora_info(self) -> dict:
        """Hardware GPU/VRAM, motores locales y candidatos recientes del catálogo."""
        self._mejora_init_estado()
        hw = self._mejora_hw()
        candidatos = []
        try:
            with self._cat() as cat:
                # Consulta indexada (idx_files_trash_video_mtime): < 2 ms incluso en 120k+ filas
                filas = list(cat.con.execute(
                    "SELECT id, path, is_video, width, height, duration, size "
                    "FROM files WHERE in_trash=0 AND is_video=1 "
                    "ORDER BY mtime DESC LIMIT 12"
                ).fetchall())
                if len(filas) < 12:
                    filas.extend(cat.con.execute(
                        "SELECT id, path, is_video, width, height, duration, size "
                        "FROM files WHERE in_trash=0 AND is_video=0 "
                        "ORDER BY mtime DESC LIMIT ?",
                        (12 - len(filas),),
                    ).fetchall())
                for r in filas:
                    p = Path(r["path"])
                    candidatos.append({
                        "id": int(r["id"]),
                        "nombre": p.name,
                        "ruta": str(p),
                        "video": bool(r["is_video"]),
                        "ancho": r["width"],
                        "alto": r["height"],
                        "duracion": float(r["duration"] or 0.0),
                        "tamano": r["size"],
                    })
        except Exception:
            pass
        with self._mej_lock:
            cola = [self._mej_vista_job(j) for j in self._mej_jobs.values()]
        cola.sort(key=lambda j: j["id"], reverse=True)
        return {"ok": True, "hardware": hw, "candidatos": candidatos, "cola": cola}

    def mejora_cola(self) -> dict:
        self._mejora_init_estado()
        with self._mej_lock:
            cola = [self._mej_vista_job(j) for j in self._mej_jobs.values()]
        cola.sort(key=lambda j: j["id"], reverse=True)
        return {"ok": True, "cola": cola}

    def mejora_archivos_info(self, ids) -> dict:
        """Devuelve metadatos de una selección de fotos/vídeos para cargar en Mejorar IA."""
        lista_ids = []
        vistos = set()
        for raw in (ids or []):
            try:
                fid = int(raw)
            except (TypeError, ValueError):
                continue
            if fid not in vistos:
                vistos.add(fid)
                lista_ids.append(fid)
        if not lista_ids:
            return {"ok": True, "archivos": []}
        por_id = {}
        with self._cat() as cat:
            for i in range(0, len(lista_ids), 900):
                lote = lista_ids[i:i + 900]
                ph = ",".join("?" * len(lote))
                for r in cat.con.execute(
                    f"SELECT id, path, is_video, width, height, duration, size "
                    f"FROM files WHERE in_trash=0 AND id IN ({ph})",
                    lote,
                ):
                    p = Path(r["path"])
                    por_id[int(r["id"])] = {
                        "id": int(r["id"]),
                        "nombre": p.name,
                        "ruta": str(p),
                        "video": bool(r["is_video"]),
                        "ancho": r["width"],
                        "alto": r["height"],
                        "duracion": float(r["duration"] or 0.0),
                        "tamano": r["size"],
                    }
        archivos = [por_id[fid] for fid in lista_ids if fid in por_id]
        return {"ok": True, "archivos": archivos, "total": len(archivos)}

    def registro_debug(self, msg) -> dict:
        """Registro de diagnóstico para bugs de UI (UX): añade líneas a
        %LOCALAPPDATA%/Saturn/diagnostico.log. Silencioso si no puede escribir."""
        try:
            import datetime
            import os
            d = Path(os.path.expandvars(r"%LOCALAPPDATA%")) / "Saturn"
            d.mkdir(parents=True, exist_ok=True)
            with open(d / "diagnostico.log", "a", encoding="utf-8") as f:
                f.write(f"{datetime.datetime.now().isoformat(timespec='seconds')} {msg}\n")
        except Exception:
            pass
        return {"ok": True}

    def mejora_preview(
        self,
        file_id: int,
        perfil: str = "rapido_gpu",
        salida: str = "1080p",
        fidelidad: int = 75,
        desentrelazar: bool = False,
        scrub_sec: float = 0.0,
    ) -> dict:
        """Genera comparación real Antes / Después para el deslizador interactivo."""
        fid = int(file_id)
        with self._cat() as cat:
            row = cat.get_file(fid)
        if row is None or row["in_trash"]:
            return {"ok": False, "mensaje": "Ese archivo ya no está en el catálogo."}
        ruta = Path(row["path"])
        if not ruta.is_file():
            return {"ok": False, "mensaje": "El archivo ya no existe en disco."}
        es_video = bool(row["is_video"])
        dur = float(row["duration"] or 0.0)
        if es_video and dur <= 0.0:
            dur = enhance.sondar_duracion_video(ruta)
            if dur > 0:
                with self._cat() as cat:
                    cat.con.execute("UPDATE files SET duration=COALESCE(duration, ?) WHERE id=?", (dur, fid))
                    cat.con.commit()
        self._mejora_init_estado()
        with self._mej_lock:
            self._mej_prev.update(
                activa=True, tipo="imagen", nombre=ruta.name,
                hecho=15, total=100,
                mensaje=f"Generando comparativa ({ruta.name})…",
                cancelar=False, proc=None,
            )
        try:
            prev = enhance.generar_preview(
                ruta, es_video=es_video, salida=str(salida),
                fidelidad=int(fidelidad), perfil=str(perfil),
                desentrelazar=bool(desentrelazar), scrub_sec=float(scrub_sec or 0.0),
            )
            with self._mej_lock:
                fue_cancel = bool(self._mej_prev.get("cancelar"))
            if fue_cancel:
                return {"ok": False, "cancelado": True, "mensaje": "Comparativa cancelada."}
        except Exception as exc:
            return {"ok": False, "mensaje": f"No se pudo generar la vista previa: {exc}"}
        finally:
            with self._mej_lock:
                self._mej_prev.update(activa=False, proc=None, cancelar=False)
        return {"ok": True, "duracion": dur, **prev}

    def mejora_preview_estado(self) -> dict:
        """Devuelve el progreso en vivo de la comparativa Antes/Después en curso."""
        self._mejora_init_estado()
        with self._mej_lock:
            p = dict(self._mej_prev)
        tot = max(1, int(p.get("total") or 100))
        hecho = max(0, min(tot, int(p.get("hecho") or 0)))
        pct = int(round((hecho / tot) * 100)) if p.get("activa") else 0
        return {
            "ok": True,
            "activa": bool(p.get("activa")),
            "tipo": str(p.get("tipo") or ""),
            "nombre": str(p.get("nombre") or ""),
            "hecho": hecho,
            "total": tot,
            "pct": pct,
            "mensaje": str(p.get("mensaje") or ""),
        }

    def mejora_preview_cancelar(self) -> dict:
        """Cancela la generación de comparativa (imagen o vídeo) en curso."""
        self._mejora_init_estado()
        with self._mej_lock:
            self._mej_prev["cancelar"] = True
            self._mej_prev["mensaje"] = "Cancelando comparativa…"
            proc = self._mej_prev.get("proc")
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass
        return {"ok": True, "mensaje": "Cancelando comparativa…"}

    def mejora_preview_video(
        self,
        file_id: int,
        perfil: str = "rapido_gpu",
        salida: str = "1080p",
        fidelidad: int = 75,
        desentrelazar: bool = False,
        rife60: bool = False,
        scrub_sec: float = 0.0,
    ) -> dict:
        """Genera dos clips cortos (4 s) sincronizados Antes/Después para reproducir
        ambos vídeos lado a lado directamente en la pestaña Mejorar IA."""
        fid = int(file_id)
        with self._cat() as cat:
            row = cat.get_file(fid)
        if row is None or row["in_trash"]:
            return {"ok": False, "mensaje": "Ese archivo ya no está en el catálogo."}
        if not row["is_video"]:
            return {"ok": False, "mensaje": "Este archivo no es un vídeo."}
        ruta = Path(row["path"])
        if not ruta.is_file():
            return {"ok": False, "mensaje": "El archivo ya no existe en disco."}
        hw = self._mejora_hw()
        if not hw.get("ffmpeg"):
            return {"ok": False, "mensaje": "No se encontró ffmpeg en este equipo para generar la comparativa."}
        dur = float(row["duration"] or 0.0)
        if dur <= 0.0:
            dur = enhance.sondar_duracion_video(ruta)
            if dur > 0:
                with self._cat() as cat:
                    cat.con.execute("UPDATE files SET duration=COALESCE(duration, ?) WHERE id=?", (dur, fid))
                    cat.con.commit()
        st = ruta.stat()
        inicio = max(0.0, float(scrub_sec or 0.0))
        es_svr2 = (str(perfil) == "seedvr2")
        if es_svr2 and not hw.get("seedvr2"):
            return {"ok": False, "mensaje": "SeedVR2 no está instalado en ComfyUI local."}
        es_sr = (not es_svr2) and (str(perfil) != "rapido_gpu") and (enhance.resolver_peso_sr(str(perfil)) is not None)
        dur_obj = 1.5 if es_svr2 else (2.5 if es_sr else 4.0)
        if dur > dur_obj + 0.5 and inicio > dur - dur_obj:
            inicio = max(0.0, dur - dur_obj)
        dur_clip = min(dur_obj, dur) if dur > 0.5 else dur_obj

        clave_antes = hashlib.sha1(
            f"{fid}|{st.st_mtime_ns}|{st.st_size}|{inicio:.1f}|{dur_clip:.1f}".encode("utf-8")
        ).hexdigest()[:14]
        clave_desp = hashlib.sha1(
            f"v2|{fid}|{st.st_mtime_ns}|{st.st_size}|{inicio:.1f}|{dur_clip:.1f}|{perfil}|{salida}|{int(fidelidad)}|{int(bool(desentrelazar))}|{int(bool(rife60))}".encode("utf-8")
        ).hexdigest()[:14]
        prev_dir = self._dir_previews_mejora()
        nom_antes = f"orig_{fid}_{clave_antes}.mp4"
        nom_desp = f"rest_{fid}_{clave_desp}.mp4"
        with self._mej_lock:
            self._mej_prev.update(
                activa=True, tipo="video", nombre=ruta.name,
                hecho=5, total=100,
                mensaje="Preparando comparativa de vídeo…",
                cancelar=False, proc=None,
            )

        def _debe_parar() -> bool:
            with self._mej_lock:
                return bool(self._mej_prev.get("cancelar"))

        def _reg_proc(proc) -> None:
            with self._mej_lock:
                self._mej_prev["proc"] = proc

        def _on_frame(n_f: int, tot_f: int, fps_real: float, mod_nom: str) -> None:
            with self._mej_lock:
                self._mej_prev["hecho"] = int(n_f)
                self._mej_prev["total"] = max(1, int(tot_f))
                self._mej_prev["mensaje"] = f"Generando comparativa ({mod_nom}) · fotograma {n_f}/{tot_f} ({fps_real:.1f} fps)"

        try:
            prev_res = enhance.generar_preview_video(
                ruta,
                prev_dir / nom_antes,
                prev_dir / nom_desp,
                perfil=str(perfil),
                salida=str(salida),
                fidelidad=int(fidelidad),
                desentrelazar=bool(desentrelazar),
                rife60=bool(rife60),
                scrub_sec=inicio,
                duracion_s=dur_clip,
                usar_nvenc=bool(hw.get("nvenc")),
                debe_parar=_debe_parar,
                on_frame=_on_frame,
                registrar_proc=_reg_proc,
            )
            self._mej_podar_previews()
        except Exception as exc:
            fue_cancel = _debe_parar()
            return {
                "ok": False,
                "cancelado": fue_cancel,
                "mensaje": "Comparativa de vídeo cancelada." if fue_cancel else f"No se pudo generar la vista previa en vídeo: {exc}",
            }
        finally:
            with self._mej_lock:
                self._mej_prev.update(activa=False, proc=None, cancelar=False)

        url_base = self._servidor_media().url_base
        if not url_base:
            return {"ok": False, "mensaje": "No se pudo iniciar el servidor local de medios."}
        return {
            "ok": True,
            "antes_url": f"{url_base}mejpreview/{nom_antes}",
            "despues_url": f"{url_base}mejpreview/{nom_desp}",
            "inicio_s": inicio,
            "duracion_s": dur_clip,
            "duracion_total": dur,
            "modelo": prev_res.get("modelo", ""),
        }

    def mejora_lanzar(
        self,
        file_id: int,
        perfil: str = "rapido_gpu",
        salida: str = "1080p",
        fidelidad: int = 75,
        desentrelazar: bool = False,
        audio_copy: bool = True,
        rife60: bool = False,
    ) -> dict:
        """Lanza una restauración real en segundo plano con checkpoints por bloque."""
        self._mejora_init_estado()
        fid = int(file_id)
        with self._cat() as cat:
            row = cat.get_file(fid)
        if row is None or row["in_trash"]:
            return {"ok": False, "mensaje": "Ese archivo ya no está en el catálogo."}
        origen = Path(row["path"])
        if not origen.is_file():
            return {"ok": False, "mensaje": "El archivo ya no existe en disco."}

        es_video = bool(row["is_video"])
        hw = self._mejora_hw()
        if es_video and not hw["ffmpeg"]:
            return {"ok": False, "mensaje": "No se encontró ffmpeg en este equipo para restaurar vídeos."}
        if str(perfil) == "seedvr2" and not hw.get("seedvr2"):
            return {"ok": False, "mensaje": "SeedVR2 no está disponible: comprueba ComfyUI y los pesos seedvr2 en tu equipo."}

        dur = float(row["duration"] or 0.0)
        if es_video and dur <= 0.0:
            dur = enhance.sondar_duracion_video(origen) or 15.0
        bloques_total = max(1, int(math.ceil(dur / _BLOQUE_SEGUNDOS))) if es_video else 1

        jid = f"job-{int(time.time() * 1000)}-{secrets.token_hex(3)}"
        out_dir = self._dir_mejoradas()
        out_dir.mkdir(parents=True, exist_ok=True)
        etq_res = "4K" if salida in ("4k_hibrido", "4k_nativo") else "1080p"
        ext_out = ".mp4" if es_video else (".jpg" if origen.suffix.lower() in (".jpg", ".jpeg") else ".png")

        etq_perfil = {
            "seedvr2": hw.get("seedvr2_etiqueta") or "SeedVR2 Difusión",
            "viejos_7b": "4x-UltraSharp IA",
            "equilibrado_spandrel": "Real-ESRGAN x4plus IA",
            "rapido_gpu": "GPU NVENC Rápido",
        }.get(str(perfil), "Real-ESRGAN x4plus IA")
        vram_str = f"{hw['vram_total_gb']:.1f} GB · {hw['gpu']}" if hw.get("cuda") else "CPU"

        with self._mej_lock:
            reservados = {
                os.path.normcase(str(j.get("salida_path") or ""))
                for j in self._mej_jobs.values()
                if j.get("estado") in ("en_cola", "corriendo", "pausado", "listo")
            }
            destino = out_dir / f"{origen.stem}_{etq_res}_ia{ext_out}"
            suf = 1
            while destino.exists() or os.path.normcase(str(destino)) in reservados:
                destino = out_dir / f"{origen.stem}_{etq_res}_ia_{suf}{ext_out}"
                suf += 1
            hay_activo = any(
                j.get("estado") in ("corriendo", "en_cola")
                for j in self._mej_jobs.values()
            )
            job = {
                "id": jid,
                "file_id": fid,
                "origen": str(origen),
                "nombre": origen.name,
                "es_video": es_video,
                "duracion": dur,
                "perfil": str(perfil),
                "perfil_lbl": f"{etq_perfil} → {etq_res}" + (" · bwdif" if desentrelazar and es_video else ""),
                "salida": str(salida),
                "fidelidad": int(fidelidad),
                "desentrelazar": bool(desentrelazar),
                "audio_copy": bool(audio_copy),
                "rife60": bool(rife60),
                "usar_nvenc": bool(hw.get("nvenc")),
                "estado": "en_cola" if hay_activo else "corriendo",
                "bloque_actual": 0,
                "bloques_total": bloques_total,
                "vram": vram_str,
                "restante": "En cola (esperando GPU)…" if hay_activo else "Iniciando…",
                "salida_path": str(destino),
                "salida_file_id": None,
                "ckpt_dir": str(out_dir / f".ckpt_{jid}"),
                "pausa_solicitada": False,
                "cancelar_solicitada": False,
                "error": None,
            }
            self._mej_jobs[jid] = job
            self._mej_guardar_state(job)
        self._mej_arrancar_hilo(job)
        return {"ok": True, "job": self._mej_vista_job(job)}

    def _mej_arrancar_hilo(self, job: dict) -> None:
        th = threading.Thread(target=self._mej_worker, args=(job["id"],),
                              daemon=True, name=f"mejora-{job['id']}")
        job["thread"] = th
        th.start()

    def _mej_worker(self, jid: str) -> None:
        self._mejora_init_estado()
        # Esperar turno exclusivo en GPU (evita CUDA OOM / límite de sesiones NVENC en lotes)
        adquirido = False
        while not adquirido:
            with self._mej_lock:
                job = self._mej_jobs.get(jid)
                if not job:
                    return
                if job.get("cancelar_solicitada"):
                    job["estado"] = "cancelado"
                    job["restante"] = "Cancelado"
                    shutil.rmtree(Path(job["ckpt_dir"]), ignore_errors=True)
                    return
                if job.get("pausa_solicitada"):
                    job["estado"] = "pausado"
                    job["restante"] = "Pausado (en cola)"
                    self._mej_guardar_state(job)
                    return
            adquirido = self._mej_gpu_sem.acquire(timeout=0.25)

        try:
            with self._mej_lock:
                job = self._mej_jobs.get(jid)
                if not job:
                    return
                if job.get("cancelar_solicitada"):
                    job["estado"] = "cancelado"
                    job["restante"] = "Cancelado"
                    shutil.rmtree(Path(job["ckpt_dir"]), ignore_errors=True)
                    return
                if job.get("pausa_solicitada"):
                    job["estado"] = "pausado"
                    job["restante"] = "Pausado (checkpoint guardado)"
                    self._mej_guardar_state(job)
                    return
                job["estado"] = "corriendo"
                job["pausa_solicitada"] = False
                job["cancelar_solicitada"] = False
                job["error"] = None
                job["restante"] = "Procesando en GPU…"
                self._mej_guardar_state(job)

            origen = Path(job["origen"])
            destino = Path(job["salida_path"])
            ckpt_dir = Path(job["ckpt_dir"])
            ckpt_dir.mkdir(parents=True, exist_ok=True)
            t0 = time.monotonic()

            if not job["es_video"]:
                res = enhance.restaurar_foto(
                    origen, destino,
                    salida=job["salida"], fidelidad=job["fidelidad"], perfil=job["perfil"],
                )
                fid_nuevo = self._mej_registrar_copia(
                    destino, job["file_id"], job["perfil_lbl"],
                    es_video=False, width=res["ancho"], height=res["alto"],
                )
                with self._mej_lock:
                    job["bloque_actual"] = 1
                    job["estado"] = "listo"
                    job["restante"] = f"Listo ({time.monotonic() - t0:.1f} s)"
                    job["salida_file_id"] = fid_nuevo
                shutil.rmtree(ckpt_dir, ignore_errors=True)
                self._bytes_cache = None
                return

            # Vídeo por bloques con checkpoint en disco
            bloques_total = int(job["bloques_total"])
            dur = float(job["duracion"])
            bloques_rutas: list[Path] = []
            hechos_en_sesion = 0
            t_sesion = time.monotonic()

            for i in range(bloques_total):
                with self._mej_lock:
                    if job.get("cancelar_solicitada"):
                        job["estado"] = "cancelado"
                        job["restante"] = "Cancelado"
                        shutil.rmtree(ckpt_dir, ignore_errors=True)
                        return
                    if job.get("pausa_solicitada"):
                        job["estado"] = "pausado"
                        job["restante"] = "Pausado (checkpoint guardado)"
                        self._mej_guardar_state(job)
                        return

                seg_path = ckpt_dir / f"seg_{i:04d}.mp4"
                bloques_rutas.append(seg_path)
                if seg_path.is_file() and seg_path.stat().st_size > 0:
                    with self._mej_lock:
                        job["bloque_actual"] = max(job["bloque_actual"], i + 1)
                    continue

                ini = i * _BLOQUE_SEGUNDOS
                d_blk = min(_BLOQUE_SEGUNDOS, max(0.5, dur - ini))

                def _reg_proc(proc):
                    with self._mej_lock:
                        job["proc"] = proc

                def _debe_parar():
                    with self._mej_lock:
                        return bool(job.get("cancelar_solicitada") or job.get("pausa_solicitada"))

                def _on_frame(n_f: int, tot_f: int, fps_real: float, mod_nom: str):
                    with self._mej_lock:
                        job["restante"] = f"{mod_nom} · fotograma {n_f}/{tot_f} ({fps_real:.1f} fps)"

                try:
                    enhance.restaurar_bloque_video(
                        origen, seg_path,
                        inicio_s=ini, duracion_s=d_blk,
                        salida=job["salida"], fidelidad=job["fidelidad"],
                        perfil=job.get("perfil", "equilibrado_spandrel"),
                        desentrelazar=job["desentrelazar"], rife60=job["rife60"],
                        usar_nvenc=job["usar_nvenc"], registrar_proc=_reg_proc,
                        debe_parar=_debe_parar, on_frame=_on_frame,
                    )
                except Exception as exc:
                    with self._mej_lock:
                        if job.get("cancelar_solicitada"):
                            job["estado"] = "cancelado"
                            job["restante"] = "Cancelado"
                            shutil.rmtree(ckpt_dir, ignore_errors=True)
                            return
                        if job.get("pausa_solicitada"):
                            job["estado"] = "pausado"
                            job["restante"] = "Pausado (checkpoint guardado)"
                            self._mej_guardar_state(job)
                            return
                    raise exc

                hechos_en_sesion += 1
                with self._mej_lock:
                    job["bloque_actual"] = i + 1
                    restantes = bloques_total - (i + 1)
                    if restantes > 0 and hechos_en_sesion > 0:
                        seg_por_blk = (time.monotonic() - t_sesion) / hechos_en_sesion
                        eta = int(round(restantes * seg_por_blk))
                        job["restante"] = f"~{eta} s" if eta < 60 else f"~{eta // 60} min {eta % 60:02d} s"
                    else:
                        job["restante"] = "Ensamblando copia final…"
                    self._mej_guardar_state(job)

            enhance.ensamblar_video(origen, bloques_rutas, destino, audio_copy=job["audio_copy"])
            fid_nuevo = self._mej_registrar_copia(
                destino, job["file_id"], job["perfil_lbl"],
                es_video=True, duration=dur,
            )
            with self._mej_lock:
                job["estado"] = "listo"
                job["restante"] = "Completado"
                job["salida_file_id"] = fid_nuevo
            shutil.rmtree(ckpt_dir, ignore_errors=True)
            self._bytes_cache = None
        except Exception as exc:
            _log.exception("Error en restauración %s", jid)
            with self._mej_lock:
                job = self._mej_jobs.get(jid)
                if job is not None:
                    job["estado"] = "error"
                    job["error"] = str(exc)
                    job["restante"] = f"Error: {exc}"
                    self._mej_guardar_state(job)
        finally:
            self._mej_gpu_sem.release()
            with self._mej_lock:
                quedan = any(j.get("estado") in ("corriendo", "en_cola") for j in self._mej_jobs.values())
            if not quedan:
                enhance.liberar_cache_mejora()
                self._liberar_memoria()

    def _mej_registrar_copia(
        self, destino: Path, parent_fid: int, perfil: str,
        *, es_video: bool, width: int | None = None, height: int | None = None,
        duration: float | None = None,
    ) -> int:
        st = destino.stat()
        with self._cat() as cat:
            fid = cat.add_file(
                destino, is_video=es_video, width=width, height=height,
                mtime=st.st_mtime, size=st.st_size, duration=duration,
            )
            cat.link_enhanced_file(fid, parent_fid, perfil)
        return fid

    def mejora_pausar(self, job_id: str) -> dict:
        self._mejora_init_estado()
        with self._mej_lock:
            job = self._mej_jobs.get(str(job_id))
            if not job:
                return {"ok": False, "mensaje": "Trabajo no encontrado."}
            if job["estado"] not in ("corriendo", "en_cola"):
                return {"ok": True, "job": self._mej_vista_job(job)}
            job["pausa_solicitada"] = True
            proc = job.get("proc")
            if proc is not None:
                try:
                    proc.kill()
                except Exception:
                    pass
            job["estado"] = "pausado"
            job["restante"] = "Pausado (checkpoint guardado)"
            self._mej_guardar_state(job)
            return {"ok": True, "job": self._mej_vista_job(job),
                    "mensaje": "Pausado con checkpoint guardado en disco."}

    def mejora_reanudar(self, job_id: str) -> dict:
        self._mejora_init_estado()
        with self._mej_lock:
            job = self._mej_jobs.get(str(job_id))
            if not job:
                return {"ok": False, "mensaje": "Trabajo no encontrado."}
            if job["estado"] == "corriendo":
                return {"ok": True, "job": self._mej_vista_job(job)}
            job["estado"] = "corriendo"
            job["pausa_solicitada"] = False
            job["cancelar_solicitada"] = False
            job["restante"] = "Reanudando desde el último bloque…"
        self._mej_arrancar_hilo(job)
        return {"ok": True, "job": self._mej_vista_job(job),
                "mensaje": "Reanudando desde el último bloque guardado."}

    def mejora_cancelar(self, job_id: str) -> dict:
        self._mejora_init_estado()
        with self._mej_lock:
            job = self._mej_jobs.pop(str(job_id), None)
            if not job:
                return {"ok": False, "mensaje": "Trabajo no encontrado."}
            job["cancelar_solicitada"] = True
            proc = job.get("proc")
            if proc is not None:
                try:
                    proc.kill()
                except Exception:
                    pass
            ckpt = Path(job.get("ckpt_dir") or "")
        if ckpt.is_dir():
            shutil.rmtree(ckpt, ignore_errors=True)
        return {"ok": True, "mensaje": "Trabajo cancelado y VRAM liberada."}

    def _mejora_cerrar(self) -> None:
        """Detiene procesos FFmpeg/preview y pausa limpiamente trabajos de Mejorar IA al cerrar."""
        if not hasattr(self, "_mej_lock"):
            return
        procs = []
        with self._mej_lock:
            prev = getattr(self, "_mej_prev", None)
            if isinstance(prev, dict) and prev.get("activa"):
                prev["cancelar"] = True
                if prev.get("proc") is not None:
                    procs.append(prev["proc"])
                    prev["proc"] = None
            jobs = getattr(self, "_mej_jobs", None) or {}
            for job in jobs.values():
                if job.get("estado") in ("corriendo", "en_cola"):
                    job["pausa_solicitada"] = True
                    job["estado"] = "pausado"
                    job["restante"] = "Pausado al cerrar (checkpoint guardado)"
                    if job.get("proc") is not None:
                        procs.append(job["proc"])
                        job["proc"] = None
                    try:
                        self._mej_guardar_state(job)
                    except Exception:
                        pass
        for proc in procs:
            try:
                proc.kill()
            except Exception:
                pass
