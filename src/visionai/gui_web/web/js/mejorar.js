"use strict";
/* ============================================================================
   VisionAI Studio 3 — Vista Mejorar con IA (web/js/mejorar.js)
   Comparativa Antes/Después (fotograma y vídeo dual sincronizado), perfiles GPU
   (Real-ESRGAN, 4x-UltraSharp, SeedVR2, NVENC), banner de progreso y cola.
   ==========================================================================*/

function mejFmtSeg(s) {
  s = Math.max(0, Math.floor(Number(s) || 0));
  const m = Math.floor(s / 60), r = s % 60;
  return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
}

function mejFuenteActual() {
  const lote = S.mej.lote || [];
  if (!lote.length) return null;
  let f = lote.find(c => c.id === S.mej.fileId);
  if (!f) { f = lote[0]; S.mej.fileId = f.id; }
  return f;
}

function mejEstimarItemSeg(item, hw) {
  const p = S.mej.perfil, out = S.mej.salida;
  const fid = Math.max(20, Math.min(100, Number(S.mej.fidelidad) || 75));
  const tieneSR = !!(hw && (hw.sr_nativo || (hw.modelos_sr || []).length));
  const esSvr2 = p === "seedvr2";
  const usaSR = tieneSR && p !== "rapido_gpu" && !esSvr2;
  const multSalida = out === "4k_nativo" ? 3.2 : (out === "4k_hibrido" ? 1.85 : 1.0);
  const multFid = 0.88 + 0.24 * ((fid - 20) / 80);
  if (!item || !item.video) {
    if (esSvr2) return Math.max(4, (hw.cuda ? 6.5 : 45.0) * (out === "1080p" ? 1.0 : 1.7) * multFid);
    const baseFoto = usaSR ? (hw.cuda ? 1.4 : 18.0) : (hw.cuda ? 0.5 : 2.2);
    const multP = p === "viejos_7b" ? 1.15 : 1.0;
    return Math.max(0.4, baseFoto * multP * multSalida * multFid);
  }
  const dur = Math.max(5, Number(item.duracion || S.mej.durSec || 30));
  if (esSvr2) {
    let factor = hw.cuda ? 42.0 : 300.0;
    factor *= (out === "4k_nativo" ? 1.8 : (out === "4k_hibrido" ? 1.35 : 1.0)) * multFid;
    if (S.mej.desentrelazar) factor *= 1.1;
    if (S.mej.rife60) factor *= 2.0;
    return Math.max(15, dur * factor);
  }
  if (usaSR) {
    let factor = hw.cuda ? 7.5 : 80.0;
    if (p === "viejos_7b") factor *= 1.15;
    factor *= multSalida * multFid;
    if (S.mej.desentrelazar) factor *= 1.15;
    if (!S.mej.audioCopy) factor *= 1.05;
    if (S.mej.rife60) factor *= 2.0;
    return Math.max(4, dur * factor);
  }
  let factor = hw.nvenc ? 0.16 : 0.85;
  factor *= multSalida * multFid;
  if (S.mej.desentrelazar) factor *= 1.22;
  if (!S.mej.audioCopy) factor *= 1.14;
  if (S.mej.rife60) factor *= 1.8;
  return Math.max(1.5, dur * factor);
}

function mejFmtTiempoEst(seg, nArchivos = 1) {
  const suf = nArchivos > 1 ? ` (${num(nArchivos)} archivos)` : "";
  if (seg < 1) return `~${seg.toFixed(1)} s${suf}`;
  const s = Math.round(seg);
  if (s < 60) return `~${s} s${suf}`;
  const m = Math.floor(s / 60), r = s % 60;
  if (m < 60) return r > 0 ? `~${m} min ${String(r).padStart(2, "0")} s${suf}` : `~${m} min${suf}`;
  const h = Math.floor(m / 60), rm = m % 60;
  return `~${h} h ${rm} min${suf}`;
}

function mejEstimar(src) {
  const hw = S.mej.hw || {};
  const vramTxt = hw.cuda ? `${hw.vram_total_gb || 0} GB · ${hw.gpu || "CUDA"}` : "CPU";
  const p = S.mej.perfil;
  const modelos = hw.modelos_sr || [];
  const tieneUltra = modelos.some(n => n.toLowerCase().includes("ultrasharp"));
  const tieneEsrgan = modelos.some(n => n.toLowerCase().includes("esrgan"));
  const motor = p === "seedvr2"
    ? (hw.seedvr2 ? (hw.seedvr2_etiqueta || "SeedVR2") : "SeedVR2 (no detectado)")
    : p === "viejos_7b"
      ? (tieneUltra ? "Nitidez UltraSharp (IA)" : (modelos.length ? `${modelos[0]} (IA)` : "GPU · desentrelazado"))
      : p === "equilibrado_spandrel"
        ? (tieneEsrgan ? "Reconstrucción neuronal (IA)" : (modelos.length ? `${modelos[0]} (IA)` : "GPU · desentrelazado"))
        : (hw.nvenc ? "GPU rápida (hardware)" : "GPU / CPU");
  /* F2: el nombre del motor/códec sale del texto visible (lenguaje claro) y
     baja al title del <b> del CTA (est.motorTitle, lo cablea el handler del
     deslizador de fidelidad). */
  const motorTitle = p === "seedvr2"
    ? (hw.seedvr2
        ? "Restauración por difusión real (SeedVR2) en ComfyUI local: la más lenta y la que más detalle recupera."
        : "SeedVR2 no detectado: el motor de difusión local no está instalado; el backend usará el perfil disponible.")
    : p === "viejos_7b"
      ? (tieneUltra
          ? "Red neuronal 4x-UltraSharp en GPU (CUDA FP16)."
          : (modelos.length ? `Red neuronal ${modelos[0]} en GPU (CUDA FP16).` : "Sin pesos UltraSharp: desentrelazado bwdif + escalado en GPU (CUDA / NVENC)."))
      : p === "equilibrado_spandrel"
        ? (tieneEsrgan
            ? "Real-ESRGAN x4plus en GPU (CUDA FP16): reconstrucción neuronal de detalle real."
            : (modelos.length ? `Red neuronal ${modelos[0]} en GPU (CUDA FP16).` : "Sin pesos: desentrelazado bwdif + escalado en GPU (CUDA / NVENC)."))
        : (hw.nvenc
            ? "Codificación por hardware (NVENC): máxima velocidad, menos reconstrucción neuronal."
            : "Sin codificador por hardware: mezcla GPU y CPU.");
  const lote = (S.mej.lote && S.mej.lote.length) ? S.mej.lote : (src ? [src] : []);
  const totalSeg = lote.reduce((acc, it) => acc + mejEstimarItemSeg(it, hw), 0);
  const tiempo = mejFmtTiempoEst(totalSeg, lote.length);
  return {tiempo, vram: vramTxt, motor, motorTitle};
}

function mejResetPreviews(limpiarImagen = true) {
  S.mej.vidAntesUrl = null;
  S.mej.vidDespuesUrl = null;
  S.mej.vidListo = false;
  S.mej.vidCargando = false;
  if (limpiarImagen) {
    S.mej.previewAntes = null;
    S.mej.previewDespues = null;
    S.mej.previewListo = false;
    S.mej.previewCargando = false;
  }
}

function iniciarPollPreviewMejora() {
  if (S.mej.prevPollTimer) return;
  if (!API() || typeof API().mejora_preview_estado !== "function") return;
  S.mej.prevPollTimer = setInterval(async () => {
    try {
      const r = await api("mejora_preview_estado");
      if (!r || !r.ok) return;
      S.mej.prevEstado = r;
      pintaBannerEstadoMejora();
      if (!r.activa && !S.mej.vidCargando && !S.mej.previewCargando) {
        detenerPollPreviewMejora();
      }
    } catch (_) {}
  }, 450);
}

function detenerPollPreviewMejora() {
  if (S.mej.prevPollTimer) {
    clearInterval(S.mej.prevPollTimer);
    S.mej.prevPollTimer = null;
  }
  S.mej.prevEstado = null;
  pintaBannerEstadoMejora();
}

function _htmlBannerEstadoMejora() {
  const enPrev = !!(S.mej.vidCargando || S.mej.previewCargando || (S.mej.prevEstado && S.mej.prevEstado.activa));
  const cola = S.mej.cola || [];
  const jobCorriendo = cola.find(j => j.estado === "corriendo");
  const enCola = cola.filter(j => j.estado === "en_cola");
  const jobActivo = jobCorriendo || enCola[0] || cola.find(j => j.estado === "pausado") || null;
  if (!enPrev && !jobActivo) return "";
  if (enPrev) {
    const pe = S.mej.prevEstado || {};
    const pct = Number(pe.pct || 0);
    const indet = pct <= 5;
    const msg = pe.mensaje || (S.mej.vidCargando
      ? "Generando comparativa en vídeo (Antes / Después)…"
      : "Generando comparativa en imagen (Antes / Después)…");
    const detalle = pe.nombre ? `${pe.nombre}${!indet ? ` · ${pct}%` : ""}` : (indet ? "Procesando en GPU…" : `${pct}%`);
    return `<div class="mej-status-head">` +
      `<div class="mej-status-info"><span class="mej-status-pill">Comparativa</span><span class="mej-status-txt">${esc(msg)}</span></div>` +
      `<button class="btn sm danger" data-accion="mej-cancelar-prev">${ic("x")} Cancelar</button>` +
      `</div>` +
      `<div class="mej-status-bar ${indet ? "indet" : ""}"><i style="width:${Math.max(6, Math.min(100, pct))}%"></i></div>` +
      `<div class="mej-status-meta"><span>${esc(detalle)}</span><span>Original protegido</span></div>`;
  }
  const j = jobActivo;
  const pct = j.bloques_total > 0 ? Math.round((j.bloque_actual / j.bloques_total) * 100) : 0;
  const indet = j.estado === "en_cola" || pct === 0;
  const pendTxt = enCola.length ? ` (+${num(enCola.length)} en cola)` : "";
  const esPausado = j.estado === "pausado";
  const titulo = j.estado === "en_cola"
    ? `En cola: ${j.nombre}${pendTxt}`
    : (esPausado
      ? `Pausado: ${j.nombre}${pendTxt}`
      : `Restauración completa: ${j.nombre}${pendTxt}`);
  const sub = `${j.perfil || ""} · Bloque ${j.bloque_actual}/${j.bloques_total}${j.restante ? " · " + j.restante : ""}`;
  return `<div class="mej-status-head">` +
    `<div class="mej-status-info"><span class="mej-status-pill full">${esPausado ? "Pausado" : "Restauración completa"}</span><span class="mej-status-txt" title="${esc(titulo)}">${esc(titulo)}</span></div>` +
    `<div style="display:flex;gap:6px;align-items:center">` +
    `<button class="btn sm ${esPausado ? "pri" : ""}" data-accion="mej-toggle-job" data-v="${esc(j.id)}">${ic(esPausado ? "play" : "pause")} ${esPausado ? "Reanudar" : "Pausar"}</button>` +
    `<button class="btn sm danger" data-accion="mej-cancel-job" data-v="${esc(j.id)}">${ic("x")} Cancelar</button>` +
    `</div>` +
    `</div>` +
    `<div class="mej-status-bar ${indet && !esPausado ? "indet" : ""}"><i style="width:${Math.max(4, Math.min(100, pct))}%"></i></div>` +
    `<div class="mej-status-meta"><span>${esc(sub)}</span><span>${pct}%</span></div>`;
}

function pintaBannerEstadoMejora() {
  const el = $("#mejEstadoBanner");
  if (!el) return;
  const html = _htmlBannerEstadoMejora();
  el.hidden = !html;
  el.innerHTML = html;
}

async function cargarPreviewVideoMejora(src) {
  if (!src || !src.video) return;
  const fidObj = src.id;
  S.mej.vidCargando = true;
  S.mej.vidListo = false;
  S.mej.prevEstado = {activa: true, tipo: "video", nombre: src.nombre, pct: 4, mensaje: `Generando comparativa en vídeo (${src.nombre})…`};
  pintaVistaMejorar();
  iniciarPollPreviewMejora();
  const r = await safe("mejora_preview_video", src.id, S.mej.perfil, S.mej.salida,
                       S.mej.fidelidad, S.mej.desentrelazar, S.mej.rife60, S.mej.scrubSec);
  detenerPollPreviewMejora();
  if (S.mej.fileId !== fidObj) return;
  S.mej.vidCargando = false;
  if (r && r.ok) {
    S.mej.vidAntesUrl = r.antes_url;
    S.mej.vidDespuesUrl = r.despues_url;
    if (r.duracion_total > 0) { S.mej.durSec = r.duracion_total; src.duracion = r.duracion_total; }
    S.mej.vidListo = true;
  }
  if (S.vista === "mejorar") pintaVistaMejorar();
}

function cablearDualVideoMejora() {
  const wrap = $("#mejDualWrap");
  const va = $("#mejVidAntes");
  const vd = $("#mejVidDespues");
  const btnPlay = $("#mejDualPlay");
  const btnMute = $("#mejDualMute");
  const btnLoop = $("#mejDualLoop");
  const btnExpand = $("#mejDualExpand");
  const btnFs = $("#mejDualFs");
  const seek = $("#mejDualSeek");
  const lblT = $("#mejDualTime");
  if (!va || !vd) return;
  va.muted = true;
  vd.muted = !!S.mej.vidMuted;
  va.loop = !!S.mej.vidLoop;
  vd.loop = !!S.mej.vidLoop;
  let dragging = false;
  const fmtC = s => {
    s = Math.max(0, Number(s) || 0);
    return `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  };
  const syncUI = () => {
    const dur = Math.max(Number(vd.duration) || 0, Number(va.duration) || 0);
    const cur = Number(vd.currentTime) || 0;
    if (btnPlay) btnPlay.innerHTML = `${ic(vd.paused ? "play" : "pause")} ${vd.paused ? "Reproducir ambos" : "Pausar"}`;
    if (btnMute) btnMute.innerHTML = `${ic(vd.muted ? "volx" : "vol")} ${vd.muted ? "Silenciado" : "Audio"}`;
    if (btnLoop) btnLoop.classList.toggle("on", !!S.mej.vidLoop);
    if (btnExpand) {
      btnExpand.classList.toggle("on", !!S.mej.vidGrande);
      btnExpand.innerHTML = `${ic("expand")} ${S.mej.vidGrande ? "Tamaño normal" : "Más grande"}`;
    }
    if (btnFs) {
      const enFs = !!(wrap && document.fullscreenElement === wrap);
      btnFs.classList.toggle("on", enFs);
      btnFs.innerHTML = `${ic("expand")} ${enFs ? "Salir pantalla completa" : "Pantalla completa"}`;
    }
    if (lblT) lblT.textContent = `${fmtC(cur)} / ${fmtC(dur)}`;
    if (seek && dur > 0 && !dragging) {
      seek.value = String(Math.min(1000, Math.max(0, Math.round((cur / dur) * 1000))));
    }
  };
  const playAmbos = () => {
    try { va.currentTime = vd.currentTime; } catch (_) {}
    const pa = va.play(); if (pa && pa.catch) pa.catch(() => {});
    const pd = vd.play(); if (pd && pd.catch) pd.catch(() => {});
    syncUI();
  };
  const pausarAmbos = () => {
    try { va.pause(); vd.pause(); } catch (_) {}
    syncUI();
  };
  const alternar = () => { if (vd.paused) playAmbos(); else pausarAmbos(); };
  if (btnPlay) btnPlay.addEventListener("click", alternar);
  va.addEventListener("click", alternar);
  vd.addEventListener("click", alternar);
  if (btnMute) btnMute.addEventListener("click", () => {
    S.mej.vidMuted = !S.mej.vidMuted;
    vd.muted = S.mej.vidMuted;
    syncUI();
  });
  if (btnLoop) btnLoop.addEventListener("click", () => {
    S.mej.vidLoop = !S.mej.vidLoop;
    va.loop = S.mej.vidLoop;
    vd.loop = S.mej.vidLoop;
    syncUI();
  });
  if (btnExpand) btnExpand.addEventListener("click", () => {
    S.mej.vidGrande = !S.mej.vidGrande;
    if (wrap) wrap.classList.toggle("grande", S.mej.vidGrande);
    if (document.body && document.body.classList) {
      document.body.classList.toggle("mej-expandido", S.mej.vidGrande);
    }
    syncUI();
  });
  if (btnFs && wrap) btnFs.addEventListener("click", () => {
    const fsEl = document.fullscreenElement || document.webkitFullscreenElement || null;
    if (fsEl === wrap) {
      if (document.exitFullscreen) document.exitFullscreen().catch(() => {});
      else if (document.webkitExitFullscreen) document.webkitExitFullscreen();
    } else if (wrap.requestFullscreen) {
      wrap.requestFullscreen().catch(() => {
        if (vd && typeof vd.webkitEnterFullscreen === "function") { try { vd.webkitEnterFullscreen(); } catch (_) {} }
      });
    } else if (wrap.webkitRequestFullscreen) {
      wrap.webkitRequestFullscreen();
    } else if (vd && typeof vd.webkitEnterFullscreen === "function") {
      try { vd.webkitEnterFullscreen(); } catch (_) {}
    }
  });
  if (wrap) wrap.addEventListener("fullscreenchange", syncUI);
  if (seek) {
    seek.addEventListener("pointerdown", () => { dragging = true; });
    const finDrag = () => { dragging = false; };
    seek.addEventListener("pointerup", finDrag);
    seek.addEventListener("pointercancel", finDrag);
    seek.addEventListener("input", () => {
      const dur = Math.max(Number(vd.duration) || 0, Number(va.duration) || 0);
      if (dur > 0) {
        const t = (Number(seek.value) / 1000) * dur;
        try { va.currentTime = t; vd.currentTime = t; } catch (_) {}
        if (lblT) lblT.textContent = `${fmtC(t)} / ${fmtC(dur)}`;
      }
    });
  }
  vd.addEventListener("timeupdate", () => {
    if (!dragging && Math.abs((va.currentTime || 0) - (vd.currentTime || 0)) > 0.18) {
      try { va.currentTime = vd.currentTime; } catch (_) {}
    }
    syncUI();
  });
  vd.addEventListener("play", syncUI);
  vd.addEventListener("pause", syncUI);
  vd.addEventListener("loadedmetadata", syncUI);
  syncUI();
}

function asegurarPollMejora() {
  const activo = (S.mej.cola || []).some(j => j.estado === "corriendo" || j.estado === "en_cola");
  if (activo && !S.mej.pollTimer) {
    S.mej.pollTimer = setInterval(async () => {
      try {
        const r = await api("mejora_cola");
        if (!r || !r.ok) return;
        const antesListos = new Set((S.mej.cola || []).filter(j => j.estado === "listo").map(j => j.id));
        S.mej.cola = r.cola || [];
        for (const j of S.mej.cola) {
          if (j.estado === "listo" && !antesListos.has(j.id)) {
            toast(`Restauración completada: ${j.nombre} (original intacto).`);
            refrescar();
          }
        }
        pintaNav();
        sincronizarBtnRight();
        if (S.vista === "mejorar") {
          renderMejorarCola();
          pintaBannerEstadoMejora();
        }
        if (!S.mej.cola.some(j => j.estado === "corriendo" || j.estado === "en_cola")) {
          clearInterval(S.mej.pollTimer);
          S.mej.pollTimer = null;
        }
      } catch (_) {}
    }, 1000);
  } else if (!activo && S.mej.pollTimer) {
    clearInterval(S.mej.pollTimer);
    S.mej.pollTimer = null;
  }
}

function renderMejorarCola() {
  const el = $("#colRight");
  if (!el || S.vista !== "mejorar") return;
  const hw = S.mej.hw || {};
  const cola = S.mej.cola || [];
  const jobsHtml = cola.length
    ? cola.map(j => {
        const pct = j.bloques_total > 0 ? Math.round((j.bloque_actual / j.bloques_total) * 100) : 0;
        const estLbl = j.estado === "corriendo" ? "Procesando"
          : j.estado === "en_cola" ? "En cola (esperando GPU)"
          : j.estado === "pausado" ? "Pausado (checkpoint)"
          : j.estado === "listo" ? "Listo"
          : j.estado === "error" ? "Error" : j.estado;
        return `<div class="mej-job">` +
          `<div class="mej-job-top"><span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(j.nombre)}">${esc(j.nombre)}</span><span class="mu" style="font-size:11px">${pct}%</span></div>` +
          `<div class="mej-job-meta">${esc(j.perfil)} · Bloque ${j.bloque_actual}/${j.bloques_total} · ${esc(estLbl)}</div>` +
          `<div class="mej-prog-track"><div class="mej-prog-fill" style="width:${pct}%"></div></div>` +
          `<div class="mej-job-meta">${esc(j.vram || "")}${j.restante ? " · " + esc(j.restante) : ""}</div>` +
          `<div class="row-der">` +
          (j.estado === "corriendo" || j.estado === "en_cola" || j.estado === "pausado"
            ? `<button class="btn sm ${j.estado === "pausado" ? "pri" : ""}" data-accion="mej-toggle-job" data-v="${esc(j.id)}">${j.estado === "pausado" ? "Reanudar" : "Pausar"}</button>` +
              `<button class="btn sm danger" data-accion="mej-cancel-job" data-v="${esc(j.id)}">Cancelar</button>`
            : j.estado === "listo"
              ? (j.salida_file_id ? `<button class="btn sm pri" data-accion="mej-abrir-copia" data-id="${j.salida_file_id}" data-r="${esc(j.salida_path || "")}">Abrir copia</button>` : "") +
                `<button class="btn sm" data-accion="mostrar-ruta" data-r="${esc(j.salida_path || "")}">${ic("external")} Carpeta</button>`
              : `<button class="btn sm danger" data-accion="mej-cancel-job" data-v="${esc(j.id)}">Quitar</button>`) +
          `</div></div>`;
      }).join("")
    : `<p class="mu" style="font-size:12px">No hay trabajos en cola. Genera una vista previa o lanza una restauración completa.</p>`;
  el.innerHTML =
    `<div class="card glass"><h3>Cola con reanudación</h3>` +
    `<p class="mu" style="font-size:11.5px;margin-bottom:10px">Cada bloque de 15 s se guarda en disco: puedes pausar y reanudar otro día sin perder progreso.</p>` +
    jobsHtml + `</div>` +
    `<div class="card glass mej-hw"><h3>${esc(hw.gpu || "Hardware local")}</h3>` +
    `<p class="mu" style="font-size:12px" title="CUDA: motores neuronales y de vídeo en la GPU. NVENC: codificador de vídeo por hardware. VRAM: memoria de vídeo.">${hw.cuda ? `CUDA activo (${hw.vram_libre_gb || 0}/${hw.vram_total_gb || 0} GB VRAM libres)` : "Sin CUDA detectado"}${hw.nvenc ? " · NVENC activo" : ""}. Al terminar se libera la VRAM automáticamente.</p></div>`;
  decorarPanelDerecho(el);
  if (window.SaturnMobile && typeof window.SaturnMobile.sincronizarColaMejorar === "function") {
    window.SaturnMobile.sincronizarColaMejorar();
  }
}

async function cargarPreviewMejora(src) {
  if (!src) return;
  S.mej.previewCargando = true;
  S.mej.previewListo = false;
  S.mej.prevEstado = {activa: true, tipo: "imagen", nombre: src.nombre, pct: 10, mensaje: `Generando comparativa (${src.nombre})…`};
  pintaVistaMejorar();
  iniciarPollPreviewMejora();
  const r = await safe("mejora_preview", src.id, S.mej.perfil, S.mej.salida,
                       S.mej.fidelidad, S.mej.desentrelazar, S.mej.scrubSec);
  detenerPollPreviewMejora();
  S.mej.previewCargando = false;
  if (r && r.ok) {
    S.mej.previewAntes = r.antes;
    S.mej.previewDespues = r.despues;
    S.mej.previewAntesDim = r.antes_dim || "";
    S.mej.previewDespuesDim = r.despues_dim || "";
    if (r.duracion > 0) { S.mej.durSec = r.duracion; src.duracion = r.duracion; }
    S.mej.previewListo = true;
  }
  if (S.vista === "mejorar") pintaVistaMejorar();
}

function pintaVistaMejorar() {
  const sec = $("#v-mejorar");
  if (!sec) return;
  const hw = S.mej.hw || {};
  const lote = S.mej.lote || [];
  const src = mejFuenteActual();
  dbg("pinta-vista src=" + (src ? src.id : "null") + " lote=" + lote.length + " vista=" + S.vista);
  const idxLote = src ? Math.max(0, lote.findIndex(x => x.id === src.id)) : 0;
  const barraElegir =
    `<div class="panel glass mej-pick-bar">` +
      `<div class="mpb-btns">` +
        `<button class="btn sm pri" data-accion="mej-elegir-galeria" title="Ir a la galería para seleccionar un vídeo, una imagen o varios a la vez">${ic("grid")} Elegir en la galería</button>` +
        `<button class="btn sm" data-accion="mej-elegir-album" title="Seleccionar un álbum completo para mejorarlo en lote">${ic("book")} Elegir álbum completo</button>` +
      `</div>` +
      (src
        ? `<div class="mpb-sel">` +
            `<span class="mpb-badge">${lote.length > 1 ? `${esc(S.mej.loteOrigen || "Lote")} · ${idxLote + 1} / ${num(lote.length)}` : (src.video ? "Vídeo elegido" : "Imagen elegida")}</span>` +
            `<b class="mpb-name" title="${esc(src.nombre)}">${esc(src.nombre)}</b>` +
            (lote.length > 1
              ? `<button class="mini" data-accion="mej-lote-ant" title="Archivo anterior del lote" ${idxLote <= 0 ? "disabled" : ""}>${ic("chevl")}</button>` +
                `<button class="mini" data-accion="mej-lote-sig" title="Archivo siguiente del lote" ${idxLote >= lote.length - 1 ? "disabled" : ""}>${ic("chevr")}</button>`
              : "") +
            `<button class="mini ghost" data-accion="mej-limpiar-lote" title="Quitar selección">${ic("x")}</button>` +
          `</div>`
        : `<span class="mu" style="font-size:12px">Elige una o varias fotos/vídeos de tu galería o selecciona un álbum entero.</span>`) +
    `</div>`;
  const bannerEstHtml = _htmlBannerEstadoMejora();
  const bannerEstWrap = `<div class="panel glass mej-status-banner" id="mejEstadoBanner" ${bannerEstHtml ? "" : "hidden"}>${bannerEstHtml}</div>`;

  if (!src) {
    /* F20: el estado vacío sin contexto → tarjeta .mej-hw con el hardware que
       expone la API (mejora_info → estado_hardware: cuda, gpu, vram, nvenc,
       spandrel/pesos, ort_provider) + «Mejoradas recientemente» con las
       copias «listo» que ya trae la cola. */
    const chipCuda = hw.cuda
      ? `<span class="srv-chip on" title="Motores neuronales y de vídeo ejecutándose en la GPU">${ic("sparkles")} CUDA · ${hw.vram_libre_gb || 0}/${hw.vram_total_gb || 0} GB VRAM</span>`
      : `<span class="srv-chip" title="Sin GPU CUDA detectada: los motores usan la CPU">${ic("server")} Sin CUDA</span>`;
    const chipSr = (hw.spandrel || hw.pesos_spandrel)
      ? `<span class="srv-chip on" title="Red neuronal de superresolución lista (pesos instalados)">${ic("check")} Superresolución</span>`
      : `<span class="srv-chip" title="Faltan los pesos del modelo de superresolución; se descargan con el indexado">${ic("info")} Superresolución sin pesos</span>`;
    const mejoradas = (S.mej.cola || []).filter(j => j.estado === "listo").slice(0, 5);
    sec.innerHTML =
      `<div class="greet"><div class="gtext"><h1>Mejorar con IA</h1>` +
      `<p>Restauración local en GPU (${esc(hw.gpu || "local")}) de vídeos y fotos sin tocar tus originales.</p></div></div>` +
      bannerEstWrap +
      vacio("sparkles", "Elige qué quieres mejorar",
            "Selecciona un vídeo, un grupo de fotos/vídeos desde tu galería o un álbum completo para restaurarlo en tu GPU.",
            `<div style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap">` +
            `<button class="btn pri" data-accion="mej-elegir-galeria">${ic("grid")} Elegir en la galería</button>` +
            `<button class="btn" data-accion="mej-elegir-album">${ic("book")} Elegir álbum completo</button>` +
            `</div>`) +
      /* F20/C14: hardware del equipo con chips etiquetados (mismo componente
         .srv-chip que el panel servidor de Ajustes). */
      `<div class="card glass mej-hw" style="margin-top:14px"><h3>${ic("server")} ${esc(hw.gpu || "Hardware local")}</h3>` +
      `<p style="display:flex;gap:8px;flex-wrap:wrap;margin:8px 0 6px">${chipCuda}${chipSr}${hw.nvenc
        ? `<span class="srv-chip on" title="Codificador de vídeo por hardware (NVENC): codificación rápida en GPU">${ic("film")} NVENC</span>`
        : `<span class="srv-chip" title="Sin codificador por hardware: la codificación usa la CPU">${ic("film")} NVENC no disponible</span>`}</p>` +
      `<span class="mu" style="font-size:11.5px" title="Provider ONNX Runtime: ${esc(hw.ort_provider || "CPU")}">Cómputo: ${String(hw.ort_provider || "").startsWith("CUDA") ? "GPU (CUDA)" : "CPU — la GPU entra en las mejoras"}. Al terminar cada trabajo se libera la VRAM automáticamente.</span></div>` +
      /* F20: «Mejoradas recientemente» — data-accion existentes reubicadas
         (mej-abrir-copia / mostrar-ruta), sin inventar acciones. */
      (mejoradas.length
        ? `<div class="sec-head" style="margin-top:16px"><h2>Mejoradas recientemente</h2><span class="mu">últimas copias generadas en este equipo</span></div>` +
          `<div class="card glass">` + mejoradas.map(j =>
            `<div class="dup-row"><span class="meta"><b class="mono" style="font-size:11px" title="${esc(j.salida_path || j.nombre || "")}">${esc(j.nombre || "Copia mejorada")}</b>` +
            `<span>${esc(j.perfil || "restauración")} · salida en mejoradas/</span></span>` +
            `<span class="dup-btns">` +
            (j.salida_file_id ? `<button class="mini" data-accion="mej-abrir-copia" data-id="${j.salida_file_id}" data-r="${esc(j.salida_path || "")}" title="Abrir la copia mejorada">${ic("eye")} Abrir</button>` : "") +
            (j.salida_path ? `<button class="mini" data-accion="mostrar-ruta" data-r="${esc(j.salida_path)}" title="Mostrar en su carpeta">${ic("external")} Carpeta</button>` : "") +
            `</span></div>`).join("") + `</div>`
        : "");
    renderMejorarCola();
    return;
  }
  const est = mejEstimar(src);
  const dur = Math.max(0, Number(src.duracion || S.mej.durSec || 0));
  const outLbl = S.mej.salida === "1080p" ? "1080p" : (S.mej.salida === "4k_hibrido" ? "4K rápido" : "4K nativo");
  const thumbFallback = S.thumbsBase ? `${S.thumbsBase}${src.id}?tam=480` : "";
  const imgAntes = S.mej.previewAntes || thumbFallback;
  const imgDespues = S.mej.previewDespues || imgAntes;
  const txtLanzar = lote.length > 1
    ? `Restaurar lote (${num(lote.length)} archivos)`
    : "Restaurar completo";
  const mostrarVideoDual = src.video && S.mej.modoComp !== "imagen";
  const tabsComp = src.video
    ? `<div class="mej-mode-tabs">` +
        `<div class="mej-mode-seg">` +
          `<button class="chip ${mostrarVideoDual ? "on" : ""}" data-accion="mej-modo-comp" data-v="video">${ic("film")} Comparar ambos vídeos</button>` +
          `<button class="chip ${!mostrarVideoDual ? "on" : ""}" data-accion="mej-modo-comp" data-v="imagen">${ic("image")} Comparador fotograma</button>` +
        `</div>` +
        (mostrarVideoDual
          ? `<button class="btn sm" data-accion="mej-preview-video" ${S.mej.vidCargando ? "disabled" : ""}>${ic("refresh")} ${S.mej.vidCargando ? "Generando clips…" : "Actualizar ambos vídeos"}</button>`
          : "") +
      `</div>`
    : "";
  const bloqueVisorMej = mostrarVideoDual
    ? `<div class="mej-dual-wrap ${S.mej.vidGrande ? "grande" : ""}" id="mejDualWrap">` +
        (S.mej.vidListo && S.mej.vidAntesUrl && S.mej.vidDespuesUrl
          ? `<div class="mej-dual-grid">` +
              `<div class="mej-dual-card"><video id="mejVidAntes" src="${esc(S.mej.vidAntesUrl)}" playsinline muted preload="auto"></video><span class="mej-pill left">Original</span></div>` +
              `<div class="mej-dual-card"><video id="mejVidDespues" src="${esc(S.mej.vidDespuesUrl)}" playsinline preload="auto"></video><span class="mej-pill right">Mejorado · ${esc(outLbl)}</span></div>` +
            `</div>` +
            `<div class="mej-dual-bar">` +
              `<button class="mini" id="mejDualPlay">${ic("play")} Reproducir ambos</button>` +
              `<input class="mej-dual-seek" id="mejDualSeek" type="range" min="0" max="1000" value="0" aria-label="Posición sincronizada">` +
              `<span class="mej-dual-time mono" id="mejDualTime">0:00 / 0:04</span>` +
              `<button class="mini" id="mejDualMute">${ic(S.mej.vidMuted ? "volx" : "vol")} Audio</button>` +
              `<button class="mini ${S.mej.vidLoop ? "on" : ""}" id="mejDualLoop">Bucle</button>` +
              `<button class="mini ${S.mej.vidGrande ? "on" : ""}" id="mejDualExpand" title="Agrandar la zona de vídeos ocultando el panel derecho">${ic("expand")} ${S.mej.vidGrande ? "Tamaño normal" : "Más grande"}</button>` +
              `<button class="mini" id="mejDualFs" title="Abrir ambos vídeos en pantalla completa">${ic("expand")} Pantalla completa</button>` +
            `</div>`
          : `<div class="mej-dual-empty">` +
              (S.mej.vidCargando
                ? `<b>Generando comparativa en vídeo (4 s) con tu GPU…</b><span class="mu">Se crean los dos clips sincronizados (Antes y Después) en local.</span>`
                : `<b>Compara el vídeo original y el mejorado reproduciéndose juntos</b><span class="mu">Pulsa para generar un fragmento sincronizado de 4 s desde ${mejFmtSeg(S.mej.scrubSec)} con la configuración actual.</span>` +
                  `<button class="btn pri sm" data-accion="mej-preview-video">${ic("play")} Generar comparativa en vídeo</button>`) +
            `</div>`) +
      `</div>`
    : `<div class="mej-stage ${S.mej.zoom2 ? "zoom2" : ""}" id="mejStage" style="--split:${S.mej.split}%">` +
        `<div class="mej-layer mej-after">${imgDespues ? `<img src="${imgDespues}" alt="Restaurado">` : `<span class="ph-na big">${ic(src.video ? "film" : "image")}</span>`}</div>` +
        `<div class="mej-layer mej-before">${imgAntes ? `<img src="${imgAntes}" alt="Original">` : ""}</div>` +
        `<div class="mej-split-line"></div>` +
        `<div class="mej-handle" title="Arrastra para comparar Antes / Después">◀▶</div>` +
        `<span class="mej-pill left">Original${S.mej.previewAntesDim ? " · " + esc(S.mej.previewAntesDim) : ""}</span>` +
        `<span class="mej-pill right">Restaurado · ${esc(outLbl)}${S.mej.previewDespuesDim ? " · " + esc(S.mej.previewDespuesDim) : ""}</span>` +
        (S.mej.previewCargando
          ? `<span class="mej-preview-bar">Generando vista previa real en GPU…</span>`
          : (S.mej.previewListo ? `<span class="mej-preview-bar">Comparador real listo · arrastra ◀▶</span>` : "")) +
        `<div class="mej-stage-tools">` +
          `<button class="mej-stage-btn ${S.mej.zoom2 ? "on" : ""}" data-accion="mej-zoom">Zoom ${S.mej.zoom2 ? "2×" : "1×"}</button>` +
        `</div>` +
      `</div>`;

  sec.innerHTML =
    `<div class="greet"><div class="gtext"><h1>Mejorar con IA</h1>` +
    `<p>Restauración local en GPU (${esc(hw.gpu || "local")}) de vídeos y fotos sin tocar tus originales.</p></div></div>` +
    barraElegir +
    bannerEstWrap +
    tabsComp +
    bloqueVisorMej +
    (src.video
      ? `<div class="panel glass mej-scrub-panel">` +
          `<span style="font-size:12px;font-weight:600;white-space:nowrap">Punto de vista previa</span>` +
          `<input type="range" id="mejScrub" min="0" max="${Math.max(3, Math.floor(dur))}" value="${Math.min(Math.floor(S.mej.scrubSec), Math.max(3, Math.floor(dur)))}">` +
          `<span class="mono" style="font-size:12px;color:var(--mu)">${mejFmtSeg(S.mej.scrubSec)}${dur > 0 ? " / " + mejFmtSeg(dur) : ""}</span>` +
        `</div>`
      : "") +
    (() => {
      /* F21: la selección de modelo pedía 11 variables sin guía → badge
         «Recomendado» en el perfil que mejor casa con el hardware real y lo
         pesado (SeedVR2, resolución, fidelidad, códecs) colapsado en un
         .mej-adv plegable (summary + un solo hijo, contrato css C14). La
         estimación de tiempo ya vive junto al CTA (.mej-cta-bar). */
      const modelosSr = (hw.modelos_sr || []).map(n => String(n).toLowerCase());
      const recPerfil = modelosSr.some(n => n.includes("esrgan")) ? "equilibrado_spandrel"
        : modelosSr.length ? "viejos_7b"
        : (hw.nvenc ? "rapido_gpu" : "viejos_7b");
      const titRec = {
        equilibrado_spandrel: "El que mejor casa con tu equipo: hay pesos de superresolución (Real-ESRGAN) y CUDA disponible — máxima reconstrucción neuronal.",
        viejos_7b: "El que mejor casa con tu equipo: con los pesos y códecs disponibles es el mejor equilibrio de nitidez para grabaciones reales.",
        rapido_gpu: "El que mejor casa con tu equipo: sin pesos neuronales pero con codificador por hardware (NVENC) — velocidad máxima.",
      };
      const badge = v => (recPerfil === v
        ? `<span class="mej-badge" title="${esc(titRec[v] || "Recomendado para tu equipo")}">${ic("sparkles")} Recomendado</span>`
        : "");
      const hayEsrgan = (hw.modelos_sr || []).some(n => n.toLowerCase().includes("esrgan"));
      const hayUltra = (hw.modelos_sr || []).some(n => n.toLowerCase().includes("ultrasharp"));
      return `<div class="mej-profiles">` +
        `<button class="mej-prof ${S.mej.perfil === "equilibrado_spandrel" ? "on" : ""}" data-accion="mej-perfil" data-v="equilibrado_spandrel">` +
          badge("equilibrado_spandrel") +
          `<div class="p-head"><span>Real-ESRGAN x4plus (IA)</span><span class="p-badge" title="${hayEsrgan ? "Red neuronal en GPU con precisión mixta FP16" : "Faltan los pesos del modelo neuronal; se descargan con el indexado"}">${hayEsrgan ? "IA CUDA FP16" : "sin pesos"}</span></div>` +
          `<span class="p-sub">Red neuronal real fotograma a fotograma (23 bloques RRDB). Reconstruye texturas, nitidez y detalle natural en fotos y vídeos.</span>` +
        `</button>` +
        `<button class="mej-prof ${S.mej.perfil === "viejos_7b" ? "on" : ""}" data-accion="mej-perfil" data-v="viejos_7b">` +
          badge("viejos_7b") +
          `<div class="p-head"><span>4x-UltraSharp · Vídeos viejos</span><span class="p-badge" title="${hayUltra ? "Pesos 4x-UltraSharp ejecutándose en CUDA FP16" : "Sin pesos UltraSharp: desentrelazado bwdif + escalado en GPU"}">${hayUltra ? "UltraSharp IA" : "bwdif + GPU"}</span></div>` +
          `<span class="p-sub">Pre-limpieza + red neuronal 4x-UltraSharp en GPU para máxima nitidez en grabaciones antiguas, borrosas o comprimidas.</span>` +
        `</button>` +
        `<button class="mej-prof ${S.mej.perfil === "rapido_gpu" ? "on" : ""}" data-accion="mej-perfil" data-v="rapido_gpu">` +
          badge("rapido_gpu") +
          `<div class="p-head"><span title="Codificación acelerada por hardware (NVENC / h264_nvenc)">GPU Rápido</span><span class="p-badge" title="Codificación por hardware (NVENC): rápida, menos reconstrucción neuronal">Ágil</span></div>` +
          `<span class="p-sub">Restauración rápida acelerada por hardware (ideal si prefieres velocidad sobre reconstrucción neuronal profunda).</span>` +
        `</button>` +
        /* SeedVR2 vive dentro del plegable: es el perfil pesado. Si está
           activo, el summary lo anuncia y el panel arranca abierto. */
        `<details class="mej-adv"${S.mej.perfil === "seedvr2" ? " open" : ""}>` +
          `<summary>Opciones avanzadas — ${S.mej.perfil === "seedvr2" ? "SeedVR2 (activo), " : ""}resolución, fidelidad y códecs</summary>` +
          `<div>` +
            `<button class="mej-prof ${S.mej.perfil === "seedvr2" ? "on" : ""}" data-accion="mej-perfil" data-v="seedvr2">` +
              `<div class="p-head"><span>SeedVR2 Difusión (Pesada)</span><span class="p-badge" title="${hw.seedvr2 ? "Motor de difusión local (ComfyUI en 127.0.0.1)" : "Falta instalar SeedVR2"}">${hw.seedvr2 ? esc(hw.seedvr2_etiqueta || "SeedVR2 listo") : "no instalado"}</span></div>` +
              `<span class="p-sub">Restauración pesada por difusión real (ComfyUI local 127.0.0.1). Más lenta, pero recupera detalle extremo en vídeos muy degradados.</span>` +
            `</button>` +
            `<div class="mej-opts-grid">` +
              `<div class="panel glass">` +
                `<label class="lab">Resolución de salida</label>` +
                `<div class="seg" style="margin-bottom:10px;flex-wrap:wrap">` +
                  `<button class="chip ${S.mej.salida === "1080p" ? "on" : ""}" data-accion="mej-salida" data-v="1080p">1080p (óptimo)</button>` +
                  `<button class="chip ${S.mej.salida === "4k_hibrido" ? "on" : ""}" data-accion="mej-salida" data-v="4k_hibrido">4K rápido</button>` +
                  `<button class="chip ${S.mej.salida === "4k_nativo" ? "on" : ""}" data-accion="mej-salida" data-v="4k_nativo">4K nativo</button>` +
                `</div>` +
                `<label class="lab" id="mejFidLbl">Fidelidad y nitidez (${S.mej.fidelidad}%)</label>` +
                `<input type="range" id="mejFid" min="20" max="100" value="${S.mej.fidelidad}" style="width:100%;accent-color:var(--acc1)">` +
                `<div style="display:flex;justify-content:space-between;font-size:11px;color:var(--mu);margin-top:3px"><span>Más conservador</span><span>Máximo detalle</span></div>` +
              `</div>` +
              `<div class="panel glass">` +
                /* F2: bwdif / -c:a copy / RIFE salen del texto visible y van
                   al title; el cuerpo queda en lenguaje claro. */
                `<div class="mej-toggle-row"><div><b title="Reconstruye las líneas entrelazadas del vídeo VHS/MiniDV (filtro bwdif de ffmpeg) antes de restaurar">Desentrelazar (VHS / MiniDV)</b><small>Elimina rayas horizontales antes de restaurar</small></div><button class="mej-switch ${S.mej.desentrelazar ? "on" : ""}" data-accion="mej-tog" data-v="desentrelazar" aria-label="Desentrelazar"></button></div>` +
                `<div class="mej-toggle-row"><div><b title="El audio se copia sin recodificar (-c:a copy): sin pérdida ni desincronización">Conservar audio original</b><small>Sin pérdida ni desincronización</small></div><button class="mej-switch ${S.mej.audioCopy ? "on" : ""}" data-accion="mej-tog" data-v="audioCopy" aria-label="Audio original"></button></div>` +
                `<div class="mej-toggle-row"><div><b title="Interpolación de fotogramas a 60 fps (RIFE): el doble de fluidez, el doble de tiempo">Suavizar movimiento a 60 fps</b><small>Opcional para grabaciones antiguas a 24/30 fps</small></div><button class="mej-switch ${S.mej.rife60 ? "on" : ""}" data-accion="mej-tog" data-v="rife60" aria-label="60 fps"></button></div>` +
              `</div>` +
            `</div>` +
          `</div>` +
        `</details>`;
    })() +
    `<div class="panel glass mej-cta-bar">` +
      `<div>` +
        `<div class="mej-est">` +
          `<div><span>Tiempo estimado</span><b id="mejEstTiempo">${esc(est.tiempo)}</b></div>` +
          `<div><span>Hardware</span><b>${esc(est.vram)}</b></div>` +
          `<div><span>Motor</span><b id="mejEstMotor" title="${esc(est.motorTitle || "")}">${esc(est.motor)}</b></div>` +
        `</div>` +
        `<div class="mej-safe-note">● Original protegido · la copia se guarda en mejoradas/ y se enlaza en tu catálogo</div>` +
      `</div>` +
      `<div class="row-der">` +
        `<button class="btn" data-accion="${mostrarVideoDual ? "mej-preview-video" : "mej-preview"}">${mostrarVideoDual ? "Generar comparativa vídeo" : (src.video ? "Vista previa fotograma" : "Generar vista previa")}</button>` +
        `<button class="btn pri" data-accion="mej-lanzar">${ic("sparkles")} ${esc(txtLanzar)}</button>` +
      `</div>` +
    `</div>`;

  if (mostrarVideoDual && S.mej.vidListo) {
    cablearDualVideoMejora();
  }
  if (document.body && document.body.classList) {
    document.body.classList.toggle("mej-expandido", !!(S.vista === "mejorar" && mostrarVideoDual && S.mej.vidGrande));
  }
  const stage = $("#mejStage");
  if (stage) {
    let dragging = false;
    const updSplit = clientX => {
      const r = stage.getBoundingClientRect();
      const pct = Math.max(4, Math.min(96, ((clientX - r.left) / r.width) * 100));
      S.mej.split = Math.round(pct);
      stage.style.setProperty("--split", S.mej.split + "%");
    };
    stage.addEventListener("pointerdown", e => {
      if (e.target.closest("button")) return;
      dragging = true;
      stage.setPointerCapture(e.pointerId);
      updSplit(e.clientX);
    });
    stage.addEventListener("pointermove", e => { if (dragging) updSplit(e.clientX); });
    stage.addEventListener("pointerup", () => { dragging = false; });
  }
  const scr = $("#mejScrub");
  if (scr) scr.addEventListener("change", () => {
    S.mej.scrubSec = Number(scr.value) || 0;
    if (mostrarVideoDual) cargarPreviewVideoMejora(src);
    else cargarPreviewMejora(src);
  });
  const fid = $("#mejFid");
  if (fid) fid.addEventListener("input", () => {
    S.mej.fidelidad = Number(fid.value) || 75;
    const lbl = $("#mejFidLbl");
    if (lbl) lbl.textContent = `Fidelidad y nitidez (${S.mej.fidelidad}%)`;
    const estNuevo = mejEstimar(src);
    const tEl = $("#mejEstTiempo");
    if (tEl) tEl.textContent = estNuevo.tiempo;
    const mEl = $("#mejEstMotor");
    if (mEl) { mEl.textContent = estNuevo.motor; mEl.title = estNuevo.motorTitle || ""; }
  });
  renderMejorarCola();
}

async function renderMejorar(vigente = () => S.vista === "mejorar") {
  if (S.mej.hw) pintaVistaMejorar();
  const info = await safe("mejora_info");
  if (!vigente()) return;
  if (info && info.ok) {
    S.mej.hw = info.hardware || {};
    if (S.estado) S.estado.hardware = S.mej.hw;
    S.mej.cola = info.cola || [];
    S.mej.candidatos = info.candidatos || [];
    if (S.mej.fileId && !(S.mej.lote || []).some(c => c.id === S.mej.fileId)) {
      const resInfo = await safe("mejora_archivos_info", [S.mej.fileId]);
      if (!vigente()) return;
      const arch = (resInfo && resInfo.archivos && resInfo.archivos[0]) || null;
      if (arch) {
        S.mej.lote = [arch];
        S.mej.loteOrigen = null;
      }
    }
  }
  pintaNav();
  pintaVistaMejorar();
  asegurarPollMejora();
  const src = mejFuenteActual();
  if (src) {
    if (src.video && S.mej.modoComp !== "imagen") {
      if (!S.mej.vidListo && !S.mej.vidCargando) cargarPreviewVideoMejora(src);
    } else if (!S.mej.previewListo && !S.mej.previewCargando) {
      cargarPreviewMejora(src);
    }
  }
}
