"""Mixin de restauración y mejora de fotos y vídeos con IA local (Mejorar IA)."""
from __future__ import annotations

import json
import logging
import math
import shutil
import threading
import time
from pathlib import Path

from ..engines import enhance

_log = logging.getLogger("visionai.gui_web.mejora")

_BLOQUE_SEGUNDOS = 15.0  # checkpoint en disco cada 15 s de vídeo


class ApiMejoraMixin:
    """Vista Mejorar IA: preview Antes/Después, cola con pausa/reanudación y GPU."""

    def _dir_mejoradas(self) -> Path:
        return self.salida / "mejoradas"

    def _mejora_init_estado(self) -> None:
        if not hasattr(self, "_mej_lock"):
            self._mej_lock = threading.Lock()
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
                if data.get("estado") == "corriendo":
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
        hw = enhance.estado_hardware()
        candidatos = []
        try:
            with self._cat() as cat:
                # Priorizar vídeos y fotos recientes para acceso inmediato en Mejorar IA
                for r in cat.con.execute(
                    "SELECT id, path, is_video, width, height, duration, size "
                    "FROM files WHERE in_trash=0 "
                    "ORDER BY is_video DESC, mtime DESC LIMIT 18"
                ).fetchall():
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
        try:
            prev = enhance.generar_preview(
                ruta, es_video=es_video, salida=str(salida),
                fidelidad=int(fidelidad), perfil=str(perfil),
                desentrelazar=bool(desentrelazar), scrub_sec=float(scrub_sec or 0.0),
            )
        except Exception as exc:
            return {"ok": False, "mensaje": f"No se pudo generar la vista previa: {exc}"}
        return {"ok": True, "duracion": dur, **prev}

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
        hw = enhance.estado_hardware()
        if es_video and not hw["ffmpeg"]:
            return {"ok": False, "mensaje": "No se encontró ffmpeg en este equipo para restaurar vídeos."}

        dur = float(row["duration"] or 0.0)
        if es_video and dur <= 0.0:
            dur = enhance.sondar_duracion_video(origen) or 15.0
        bloques_total = max(1, int(math.ceil(dur / _BLOQUE_SEGUNDOS))) if es_video else 1

        jid = f"job-{int(time.time() * 1000)}"
        out_dir = self._dir_mejoradas()
        out_dir.mkdir(parents=True, exist_ok=True)
        etq_res = "4K" if salida in ("4k_hibrido", "4k_nativo") else "1080p"
        ext_out = ".mp4" if es_video else (".jpg" if origen.suffix.lower() in (".jpg", ".jpeg") else ".png")
        destino = out_dir / f"{origen.stem}_{etq_res}_ia{ext_out}"
        suf = 1
        while destino.exists():
            destino = out_dir / f"{origen.stem}_{etq_res}_ia_{suf}{ext_out}"
            suf += 1

        etq_perfil = {
            "viejos_7b": "Máxima calidad",
            "equilibrado_spandrel": "IA Super-Res",
            "rapido_gpu": "GPU CUDA / NVENC",
        }.get(str(perfil), "GPU CUDA / NVENC")
        vram_str = f"{hw['vram_total_gb']:.1f} GB · {hw['gpu']}" if hw.get("cuda") else "CPU"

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
            "estado": "corriendo",
            "bloque_actual": 0,
            "bloques_total": bloques_total,
            "vram": vram_str,
            "restante": "Iniciando…",
            "salida_path": str(destino),
            "salida_file_id": None,
            "ckpt_dir": str(out_dir / f".ckpt_{jid}"),
            "pausa_solicitada": False,
            "cancelar_solicitada": False,
            "error": None,
        }
        with self._mej_lock:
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
        with self._mej_lock:
            job = self._mej_jobs.get(jid)
            if not job:
                return
            job["estado"] = "corriendo"
            job["pausa_solicitada"] = False
            job["cancelar_solicitada"] = False
            job["error"] = None
            self._mej_guardar_state(job)

        origen = Path(job["origen"])
        destino = Path(job["salida_path"])
        ckpt_dir = Path(job["ckpt_dir"])
        ckpt_dir.mkdir(parents=True, exist_ok=True)
        t0 = time.monotonic()

        try:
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

                try:
                    enhance.restaurar_bloque_video(
                        origen, seg_path,
                        inicio_s=ini, duracion_s=d_blk,
                        salida=job["salida"], fidelidad=job["fidelidad"],
                        desentrelazar=job["desentrelazar"], rife60=job["rife60"],
                        usar_nvenc=job["usar_nvenc"], registrar_proc=_reg_proc,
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
                job["estado"] = "error"
                job["error"] = str(exc)
                job["restante"] = f"Error: {exc}"
                self._mej_guardar_state(job)
        finally:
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
            if job["estado"] != "corriendo":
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
