"use strict";
/* ============================================================================
   Saturn — Visor de detalle, reproductor de vídeo y trazado de rostros
   (web/js/visor.js)
   ========================================================================== */

/* ============================ VISOR (GAL-4) =================================
   Navegación anterior/siguiente (punto 3): botones sobre la imagen + flechas
   del teclado. `navIds` define el contexto de navegación — al abrir desde un
   grupo de duplicados, las flechas y los botones recorren los miembros de ese
   grupo (evaluación rápida), no la galería completa. Sin contexto, la lista de
   la galería actual.

   CONTRATO de `navIds` (decisión explícita, auditoría dic 2026):
   - abrir desde duplicados → se pasa el grupo: S.navIds = ids del grupo.
   - abrir desde «Fotos similares» (visor-similar) → se LIMPIA el contexto
     (S.navIds = null): el similar NO pertenece al grupo de duplicados abierto
     y conservarlo dejaría las flechas muertas; la navegación vuelve a la
     galería (lista de S.items).
   - abrir desde la galería → sin contexto: se navega la galería actual. */

/* Marcado del reproductor: barra HTML tematizada; el elemento medio es el
   <video> nativo (la transcodificación bajo demanda la decide el backend). */
const vpBarraHtml = () =>
  `<div class="vp-bar">` +
  `<button class="vp-btn" data-vp="toggle" aria-label="Reproducir o pausar">${ic("play")}</button>` +
  `<span class="vp-t">0:00 / –:––</span>` +
  `<input class="vp-seek" type="range" min="0" max="1000" value="0" step="1" aria-label="Buscar en el vídeo">` +
  `<input class="vp-vol" type="range" min="0" max="100" step="1" value="${Math.round(S.volumen * 100)}" aria-label="Volumen" title="Volumen">` +
  `<select class="vp-vel" aria-label="Velocidad de reproducción" title="Velocidad de reproducción">` +
  `<option value="0.5">0,5×</option><option value="1" selected>1×</option>` +
  `<option value="1.5">1,5×</option><option value="2">2×</option></select>` +
  `<button class="vp-btn" data-vp="mute" aria-label="Silenciar">${ic(S.muteado ? "volx" : "vol")}</button>` +
  `<button class="vp-btn" data-vp="fs" aria-label="Pantalla completa">${ic("expand")}</button>` +
  `</div>`;

/* Caché corta (máx. 8 entradas) + predecodificación de vecinos para navegar
   con flechas ←/→ en 0 ms y SIN parpadeo (nunca reconstruye .visor-panel). */
const _visorCache = new Map();
function _visorCacheLimpiar(fid = null) {
  if (fid != null) _visorCache.delete(Number(fid));
  else _visorCache.clear();
}
async function _visorDetalleObtener(fid) {
  const idNum = Number(fid);
  if (!idNum) return null;
  if (_visorCache.has(idNum)) return _visorCache.get(idNum);
  const det = await safe("detalle", idNum);
  if (det) {
    if (_visorCache.size >= 8) {
      const primera = _visorCache.keys().next().value;
      if (primera != null) _visorCache.delete(primera);
    }
    _visorCache.set(idNum, det);
  }
  return det;
}
function _predecodificarImg(uri) {
  if (!uri || typeof Image !== "function") return Promise.resolve();
  return new Promise(res => {
    const im = new Image();
    im.onload = () => {
      if (typeof im.decode === "function") im.decode().then(res, res);
      else res();
    };
    im.onerror = res;
    im.src = uri;
  });
}
function _precargarVecinosVisor(navLista, navIdx) {
  if (!Array.isArray(navLista) || navIdx < 0 || !API()) return;
  const vecinos = [navLista[navIdx + 1], navLista[navIdx - 1]].filter(
    v => v != null && !_visorCache.has(Number(v))
  );
  for (const vid of vecinos) {
    const k = Number(vid);
    _visorCache.set(k, null); // marca en vuelo
    api("detalle", k).then(d => {
      if (!d || d.ok === false) { _visorCache.delete(k); return; }
      _visorCache.set(k, d);
      if (_visorCache.size > 10) {
        const primero = _visorCache.keys().next().value;
        if (primero !== undefined) _visorCache.delete(primero);
      }
      if (d.grande && !(d.item && d.item.video)) _predecodificarImg(d.grande);
    }).catch(() => _visorCache.delete(k));
  }
}

function _navIdsVisuales(vista = S.vista) {
  let grid = null;
  let lista = null;
  if (vista === "albumes" && S.alb.abierto && S.alb.items.length) {
    grid = $("#grid-album");
    lista = S.alb.items;
  } else if (vista === "personas" && S.pers.abierta && S.pers.items.length) {
    grid = $("#grid-persona");
    lista = S.pers.items;
  } else if (vista === "papelera" && S.pap.items.length) {
    grid = $("#grid-papelera");
    lista = S.pap.items;
  } else if (S.items.length) {
    grid = $("#grid");
    lista = S.items;
  }
  if (!lista || !lista.length) return [];
  if (grid && window.VisionAIScroll && window.VisionAIScroll.esScrollGrid(grid)) {
    const ordV = window.VisionAIScroll.ordenVisual(grid);
    if (ordV && ordV.length) return ordV;
  }
  if (grid && window.VisionAIVirtual && typeof window.VisionAIVirtual.ordenVisualGrid === "function") {
    const ord = window.VisionAIVirtual.ordenVisualGrid(grid, lista);
    if (ord && ord.length) return ord;
  }
  return lista.map(x => Number(x.id));
}

/* ---- F15/F16: copiar ruta al portapapeles ----------------------------------
   Botones [data-copiar-ruta] del pie (.vf-name) y de la ruta del panel de
   detalles. Sin data-accion (no pasan por el dispatcher global): listener
   propio con fallback execCommand para contextos sin Clipboard API. Se llama
   tras montar o refrescar el visor (ambas ramas de abrirVisor). */
function _cablearCopiarRutaVisor(raiz) {
  if (!raiz || !raiz.querySelectorAll) return;
  raiz.querySelectorAll("[data-copiar-ruta]").forEach(b => {
    if (b.dataset.cableadoRuta) return;
    b.dataset.cableadoRuta = "1";
    b.addEventListener("click", async ev => {
      ev.preventDefault();
      ev.stopPropagation();
      const ruta = b.dataset.ruta || "";
      let ok = false;
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(ruta);
          ok = true;
        }
      } catch (_) {}
      if (!ok) {
        try {
          const ta = document.createElement("textarea");
          ta.value = ruta;
          ta.setAttribute("readonly", "");
          ta.style.position = "fixed";
          ta.style.opacity = "0";
          document.body.appendChild(ta);
          ta.select();
          ok = document.execCommand("copy");
          ta.remove();
        } catch (_) {}
      }
      if (typeof toast === "function") {
        toast(ok ? "Ruta copiada al portapapeles" : "No se pudo copiar la ruta", ok ? "ok" : "alert");
      }
    });
  });
}

function _esFotoLarga(it, imgEl = null) {
  if (!it || it.video) return false;
  const w = Number(it.ancho || (imgEl && imgEl.naturalWidth) || 0);
  const h = Number(it.alto || (imgEl && imgEl.naturalHeight) || 0);
  return w > 0 && h > 0 && (h / w) >= 2.2;
}

const _VISOR_ZOOM_MIN = 1;
const _VISOR_ZOOM_MAX = 6;
function _visorZoomEstado() {
  if (!S.visorZoom || typeof S.visorZoom !== "object") {
    S.visorZoom = { scale: 1, tx: 0, ty: 0 };
  }
  return S.visorZoom;
}
function _visorZoomHtml(oculto = false) {
  return `<div class="visor-zoom-ctl" id="visorZoomCtl" role="group" aria-label="Zoom de la imagen"${oculto ? " hidden" : ""}>` +
    `<button type="button" class="vz-btn" data-accion="visor-zoom-out" title="Alejar (− / rueda)" aria-label="Alejar" disabled>${ic("zoom-out")}</button>` +
    `<button type="button" class="vz-pct" id="visorZoomPct" data-accion="visor-zoom-reset" title="Restablecer a foto completa (0)" aria-label="Restablecer zoom al 100%">100%</button>` +
    `<button type="button" class="vz-btn" data-accion="visor-zoom-in" title="Acercar (+ / rueda)" aria-label="Acercar">${ic("zoom-in")}</button>` +
    `</div>`;
}
function _visorZoomLimitarPan(stageEl, wrapEl, scale, tx, ty) {
  if (scale <= 1.005) return [0, 0];
  const sr = (stageEl && typeof stageEl.getBoundingClientRect === "function") ? stageEl.getBoundingClientRect() : null;
  const imgEl = wrapEl && wrapEl.querySelector ? wrapEl.querySelector("img.visor-pic") : null;
  const baseW = (imgEl && imgEl.offsetWidth) || (wrapEl && wrapEl.offsetWidth) || (sr ? sr.width : 0);
  const baseH = (imgEl && imgEl.offsetHeight) || (wrapEl && wrapEl.offsetHeight) || (sr ? sr.height : 0);
  if (!sr || !baseW || !baseH) return [tx, ty];
  const maxX = Math.max(0, (baseW * scale - sr.width) / 2 + 48);
  const maxY = Math.max(0, (baseH * scale - sr.height) / 2 + 48);
  return [
    Math.max(-maxX, Math.min(maxX, tx)),
    Math.max(-maxY, Math.min(maxY, ty)),
  ];
}
function visorZoomAplicar(scale, tx = null, ty = null, visorEl = null) {
  const visor = visorEl || $("#visor");
  const z = _visorZoomEstado();
  const s = Math.max(_VISOR_ZOOM_MIN, Math.min(_VISOR_ZOOM_MAX, Number(scale) || 1));
  const stageEl = visor && visor.querySelector ? visor.querySelector(".visor-img") : null;
  const wrapEl = visor && visor.querySelector ? visor.querySelector(".visor-pic-wrap") : null;
  if (s <= 1.005) {
    z.scale = 1;
    z.tx = 0;
    z.ty = 0;
  } else {
    const [cx, cy] = _visorZoomLimitarPan(
      stageEl,
      wrapEl,
      s,
      tx != null ? Number(tx) : z.tx,
      ty != null ? Number(ty) : z.ty
    );
    z.scale = s;
    z.tx = cx;
    z.ty = cy;
  }
  if (wrapEl && wrapEl.style) {
    wrapEl.style.transform = z.scale > 1
      ? `translate3d(${z.tx.toFixed(1)}px, ${z.ty.toFixed(1)}px, 0) scale(${z.scale.toFixed(4)})`
      : "";
  }
  if (stageEl && stageEl.classList) {
    stageEl.classList.toggle("zoom-on", z.scale > 1.01);
    if (z.scale <= 1.01) stageEl.classList.remove("zoom-panning");
  }
  const pctEl = visor && visor.querySelector ? visor.querySelector("#visorZoomPct") : null;
  if (pctEl) pctEl.textContent = `${Math.round(z.scale * 100)}%`;
  const btnOut = visor && visor.querySelector ? visor.querySelector('[data-accion="visor-zoom-out"]') : null;
  if (btnOut) btnOut.disabled = z.scale <= _VISOR_ZOOM_MIN + 0.01;
  const btnIn = visor && visor.querySelector ? visor.querySelector('[data-accion="visor-zoom-in"]') : null;
  if (btnIn) btnIn.disabled = z.scale >= _VISOR_ZOOM_MAX - 0.01;
}
function visorZoomReset(visorEl = null) {
  visorZoomAplicar(1, 0, 0, visorEl);
}
function visorZoomPaso(factor, clientX = null, clientY = null, visorEl = null) {
  const visor = visorEl || $("#visor");
  if (!visor) return;
  const stageEl = visor.querySelector ? visor.querySelector(".visor-img") : null;
  const wrapEl = visor.querySelector ? visor.querySelector(".visor-pic-wrap") : null;
  if (!wrapEl) return;
  const z = _visorZoomEstado();
  const prevS = z.scale || 1;
  const nextS = Math.max(_VISOR_ZOOM_MIN, Math.min(_VISOR_ZOOM_MAX, prevS * factor));
  if (Math.abs(nextS - prevS) < 0.001) return;
  let nx = z.tx * (nextS / prevS);
  let ny = z.ty * (nextS / prevS);
  if (clientX != null && clientY != null && stageEl && typeof stageEl.getBoundingClientRect === "function") {
    const sr = stageEl.getBoundingClientRect();
    const ox = clientX - (sr.left + sr.width / 2);
    const oy = clientY - (sr.top + sr.height / 2);
    const ratio = nextS / prevS;
    nx = ox - (ox - z.tx) * ratio;
    ny = oy - (oy - z.ty) * ratio;
  }
  visorZoomAplicar(nextS, nx, ny, visor);
}
function _cablearZoomVisor(visor, esVideo = false, reset = false) {
  if (!visor || !visor.querySelector) return;
  const ctl = visor.querySelector("#visorZoomCtl");
  if (ctl) ctl.hidden = !!esVideo;
  if (reset || esVideo) visorZoomReset(visor);
  const stageEl = visor.querySelector(".visor-img");
  if (!stageEl || !stageEl.addEventListener || (stageEl.dataset && stageEl.dataset.zoomWired === "1")) return;
  if (stageEl.dataset) stageEl.dataset.zoomWired = "1";

  let wheelTimer = 0;
  stageEl.addEventListener("wheel", ev => {
    if (stageEl.querySelector(".vp") || S.visorDibujandoRostro) return;
    const ovB = stageEl.querySelector("#visorBlurOv");
    if (ovB && !ovB.hidden) return;
    if (!stageEl.querySelector(".visor-pic-wrap")) return;
    ev.preventDefault();
    const sens = ev.ctrlKey ? 0.012 : 0.0022;
    const delta = Math.max(-240, Math.min(240, Number(ev.deltaY) || 0));
    const factor = Math.exp(-delta * sens);
    if (stageEl.classList) stageEl.classList.add("zoom-wheel");
    clearTimeout(wheelTimer);
    wheelTimer = setTimeout(() => { if (stageEl.classList) stageEl.classList.remove("zoom-wheel"); }, 120);
    visorZoomPaso(factor, ev.clientX, ev.clientY, visor);
  }, { passive: false });

  // Gestos nativos de trackpad en Safari/WebKit (macOS remoto en navegador)
  let gestBase = 1;
  stageEl.addEventListener("gesturestart", ev => {
    if (stageEl.querySelector(".vp") || S.visorDibujandoRostro) return;
    ev.preventDefault();
    gestBase = _visorZoomEstado().scale || 1;
  }, { passive: false });
  stageEl.addEventListener("gesturechange", ev => {
    if (stageEl.querySelector(".vp") || S.visorDibujandoRostro) return;
    ev.preventDefault();
    const objetivo = Math.max(_VISOR_ZOOM_MIN, Math.min(_VISOR_ZOOM_MAX, gestBase * (ev.scale || 1)));
    const cur = _visorZoomEstado().scale || 1;
    visorZoomPaso(objetivo / cur, ev.clientX, ev.clientY, visor);
  }, { passive: false });

  // Arrastre para desplazar la imagen cuando hay zoom (> 100%)
  let pan = null;
  stageEl.addEventListener("pointerdown", ev => {
    if (ev.button !== 0 || S.visorDibujandoRostro) return;
    if (ev.target && ev.target.closest && ev.target.closest("button, .visor-zoom-ctl, .visor-face-box, .vp")) return;
    const z = _visorZoomEstado();
    if (z.scale <= 1.01) return;
    ev.preventDefault();
    pan = { id: ev.pointerId, x0: ev.clientX, y0: ev.clientY, tx0: z.tx, ty0: z.ty };
    if (stageEl.classList) stageEl.classList.add("zoom-panning");
    if (typeof stageEl.setPointerCapture === "function") {
      try { stageEl.setPointerCapture(ev.pointerId); } catch (_) {}
    }
  });
  stageEl.addEventListener("pointermove", ev => {
    if (!pan || ev.pointerId !== pan.id) return;
    const z = _visorZoomEstado();
    visorZoomAplicar(z.scale, pan.tx0 + (ev.clientX - pan.x0), pan.ty0 + (ev.clientY - pan.y0), visor);
  });
  const finPan = ev => {
    if (!pan || (ev && ev.pointerId !== pan.id)) return;
    pan = null;
    if (stageEl.classList) stageEl.classList.remove("zoom-panning");
  };
  stageEl.addEventListener("pointerup", finPan);
  stageEl.addEventListener("pointercancel", finPan);

  // Doble clic: alterna entre 250% centrado en el puntero y foto completa (100%)
  stageEl.addEventListener("dblclick", ev => {
    if (stageEl.querySelector(".vp") || S.visorDibujandoRostro) return;
    if (ev.target && ev.target.closest && ev.target.closest("button, .visor-zoom-ctl, .visor-face-box")) return;
    const z = _visorZoomEstado();
    if (z.scale > 1.05) visorZoomReset(visor);
    else visorZoomPaso(2.5 / (z.scale || 1), ev.clientX, ev.clientY, visor);
  });
}

function _aplicarAjusteVisor(visor, it, resetZoom = false) {
  if (!visor || !it) return;
  const medioEl = visor.querySelector ? visor.querySelector("#visorMedio") : null;
  const wrap = medioEl && medioEl.querySelector ? medioEl.querySelector(".visor-pic-wrap") : null;
  if (medioEl && medioEl.classList) medioEl.classList.remove("modo-scroll");
  if (wrap && wrap.classList) {
    wrap.classList.remove("modo-scroll");
    if (wrap.style && typeof wrap.style.removeProperty === "function") {
      wrap.style.removeProperty("--visor-read-w");
    }
  }
  _cablearZoomVisor(visor, !!it.video, !!resetZoom);
}

async function abrirVisor(id, navIds = null, dupGrupoId = null, forzarFresco = false, detalleInicial = null) {
  const turno = ++renderVisor;
  const visor = $("#visor");
  const tieneOn = !!(visor && visor.classList && typeof visor.classList.contains === "function" && visor.classList.contains("on"));
  const yaAbierto = !!(tieneOn &&
                       visor.querySelector && visor.querySelector("#visorMedio") &&
                       visor.querySelector("#visorInfo"));
  if (!yaAbierto && visor && visor.classList && !tieneOn) {
    _focoPrevioVisor = document.activeElement || null;
  }
  if (forzarFresco) _visorCacheLimpiar(id);
  const mismoVideoVivo = !!(
    yaAbierto && Number(S.visorId) === Number(id) &&
    sesionVideo && sesionVideo.activa && Number(sesionVideo.id) === Number(id) &&
    visor.querySelector("#visorMedio .vp")
  );
  const conocido = (detalleInicial && detalleInicial.item) || (S.itemsPorId && S.itemsPorId.get ? S.itemsPorId.get(id) : null);
  const promSrc = (!mismoVideoVivo && conocido && conocido.video && API() && typeof API().video_src === "function")
    ? api("video_src", id, false).catch(() => null)
    : null;
  const cached = (!forzarFresco && detalleInicial && detalleInicial.ok) ? detalleInicial : _visorCache.get(Number(id));
  const d = (cached && cached.ok) ? cached : await safe("detalle", id);
  if (!d || turno !== renderVisor) return;
  _visorCache.set(Number(id), d);
  // No bloquear la apertura del visor esperando a video_src (p. ej. si el disco
  // está despertando o el archivo requiere sondeo): pasar la promesa en vuelo a
  // cablegarVideo para que el visor y su póster aparezcan al instante.
  const srcInicial = promSrc;
  const it = d.item;
  // Pre-decodificar la foto nueva ANTES de sustituir la anterior: cero fotogramas en blanco
  if (!it.video && d.grande && yaAbierto) {
    await _predecodificarImg(d.grande);
    if (turno !== renderVisor) return;
  }
  // Si actualizamos metadatos/personas sobre el MISMO vídeo ya abierto, NO detener ni
  // recrear <video>: se conserva la reproducción/fotograma actual sin parpadeo negro.
  if (!mismoVideoVivo) detenerVideo();
  const cambioArchivoVisor = !yaAbierto || Number(S.visorId) !== Number(id);
  if (Number(S.visorId) !== Number(id)) {
    S.visorCarasSel.clear();
    S.visorTiemposSel.clear();
    S.visorAjuste = "auto";
  }
  S.visorId = id; S.visorDatos = d;
  S.visorDibujandoRostro = false;
  S.navIds = (navIds && navIds.length) ? navIds.slice() : null;
  S.dupGrupoId = (dupGrupoId != null && !isNaN(Number(dupGrupoId))) ? Number(dupGrupoId) : null;
  const navLista = (S.navIds && S.navIds.length) ? S.navIds : _navIdsVisuales(S.vista);
  const navIdx = navLista.indexOf(id);
  const hayAnt = navIdx > 0;
  const haySig = (navIdx >= 0 && navIdx < navLista.length - 1);
  const disAnt = hayAnt ? "" : " disabled";
  const disSig = haySig ? "" : " disabled";
  const q = d.quality || {};
  const flags = [q.es_borrosa && "borrosa", q.es_subexpuesta && "subexpuesta",
                 q.es_sobreexpuesta && "sobreexpuesta", q.es_baja_resolucion && "baja resolución",
                 q.es_screenshot && "captura de pantalla"].filter(Boolean);
  const fmtTs = ms => (ms == null || ms < 0) ? "" :
    `${Math.floor(ms / 60000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}`;
  const carasConCaja = (it.ancho > 0 && it.alto > 0)
    ? (d.caras || []).filter(c => Array.isArray(c.bbox) && c.bbox.length === 4 && c.bbox[2] > c.bbox[0] && c.bbox[3] > c.bbox[1] && c.state !== "rejected")
    : [];
  const carasVideoConCaja = it.video
    ? (d.caras || []).filter(c => Array.isArray(c.bbox) && c.bbox.length === 4 && (c.bbox[2] - c.bbox[0]) > 2 && (c.bbox[3] - c.bbox[1]) > 2)
    : [];
  const pidResaltada = (S.vista === "personas" && S.pers.abierta) ? Number(S.pers.abierta.id) : null;
  const _overlayCarasHtml = () => {
    if (!S.visorMostrarCaras || !carasConCaja.length) return "";
    return `<div class="visor-face-layer">` + carasConCaja.map(c => {
      const [x1, y1, x2, y2] = c.bbox;
      const left = Math.max(0, Math.min(100, (x1 / it.ancho) * 100));
      const top = Math.max(0, Math.min(100, (y1 / it.alto) * 100));
      const w = Math.max(2, Math.min(100 - left, ((x2 - x1) / it.ancho) * 100));
      const h = Math.max(2, Math.min(100 - top, ((y2 - y1) / it.alto) * 100));
      const esActiva = pidResaltada != null && Number(c.persona_id) === pidResaltada;
      const esSelCaja = c.persona_id != null && S.visorCarasSel.has(Number(c.persona_id));
      const nomC = c.persona || "Rostro";
      const accAttr = c.persona_id != null
        ? ` data-accion="visor-persona" data-id="${c.persona_id}" data-vfb-pid="${c.persona_id}" data-v="${esc(nomC)}"`
        : "";
      return `<div class="visor-face-box${esActiva ? " activa" : ""}${esSelCaja ? " sel" : ""}" style="left:${left.toFixed(2)}%;top:${top.toFixed(2)}%;width:${w.toFixed(2)}%;height:${h.toFixed(2)}%"${accAttr} title="${esc(nomC)}">` +
        `<span class="visor-face-tag">${esc(nomC)}</span></div>`;
    }).join("") + `</div>`;
  };
  // Agrupar rostros por persona para evitar filas repetidas y desordenadas en vídeos con múltiples fotogramas
  const gruposPers = new Map();
  const carasSueltas = [];
  for (const c of (d.caras || [])) {
    if (c.persona_id != null && c.state !== "rejected") {
      const pid = Number(c.persona_id);
      if (!gruposPers.has(pid)) {
        gruposPers.set(pid, {
          pid,
          nombre: c.persona || `Persona ${pid}`,
          tiempos: [],
        });
      }
      if (it.video && c.time_ms != null && c.time_ms >= 0) {
        const ms = Number(c.time_ms);
        const g = gruposPers.get(pid);
        if (!g.tiempos.includes(ms)) g.tiempos.push(ms);
      }
    } else {
      carasSueltas.push(c);
    }
  }
  // Incluir también personas asociadas al archivo cuyos recuadros previos se ocultaron
  // por modificación en disco o ausencia de huella IA (nunca miente con «Sin personas»).
  let hayPersSinRecuadro = false;
  for (const pa of (d.personas_asociadas || [])) {
    if (pa && pa.persona_id != null) {
      const pid = Number(pa.persona_id);
      if (!gruposPers.has(pid)) {
        gruposPers.set(pid, {
          pid,
          nombre: pa.persona || `Persona ${pid}`,
          tiempos: [],
          sinRecuadro: true,
        });
        hayPersSinRecuadro = true;
      }
    }
  }
  const filasCaras = [];
  const filasRechazadas = [];
  for (const g of gruposPers.values()) {
    g.tiempos.sort((a, b) => a - b);
    const selP = S.visorCarasSel.has(g.pid);
    const tsHtml = g.tiempos.slice(0, 6).map(ms => {
      const t = fmtTs(ms);
      return `<button type="button" class="chip-t vfr-ts" data-accion="cara-ir" data-t="${ms}" data-pid="${g.pid}" title="Ir a ${t} del vídeo y resaltar el rostro de ${esc(g.nombre)}">${ic("play")} ${t}</button>`;
    }).join("") + (g.tiempos.length > 6 ? `<span class="vfr-more">+${g.tiempos.length - 6}</span>` : "");
    filasCaras.push(
      `<div class="visor-face-row${selP ? " sel" : ""}" data-vfr-pid="${g.pid}">` +
      `<div class="vfr-main">` +
      `<button type="button" class="vfr-chk${selP ? " on" : ""}" role="checkbox" aria-checked="${selP}" data-accion="visor-cara-sel" data-pid="${g.pid}" title="Seleccionar a ${esc(g.nombre)} para marcar «no pertenece» en lote">${ic("check")}</button>` +
      /* F15: etiqueta tintada (.vf-lbl) que no compite con las acciones de la fila,
         manteniendo la navegación clicable a la vista Personas (esencial con recuadros
         faciales ocultos por defecto y en vídeos). */
      `<button type="button" class="vf-lbl" data-accion="visor-persona" data-id="${g.pid}" data-v="${esc(g.nombre)}" title="Ver los archivos de ${esc(g.nombre)} en Personas">${ic("people")} <span>${esc(g.nombre)}</span></button>` +
      (tsHtml ? `<div class="vfr-times">${tsHtml}</div>` : "") +
      `</div>` +
      `<div class="vfr-acc">` +
      `<button type="button" class="chip-t" data-accion="visor-cara-reasignar" data-id="${id}" data-pid="${g.pid}" data-n="${esc(g.nombre)}" title="Cambiar a otra persona (Ctrl+Z para deshacer)">${ic("edit")} Cambiar</button>` +
      `<button type="button" class="chip-t" data-accion="visor-persona-portada" data-id="${id}" data-pid="${g.pid}" data-n="${esc(g.nombre)}" title="Usar esta foto como portada de ${esc(g.nombre)}">${ic("image")} Portada</button>` +
      `<button type="button" class="chip-t vfr-rej" data-accion="visor-cara-rechazar" data-id="${id}" data-pid="${g.pid}" data-n="${esc(g.nombre)}" title="Quitar a ${esc(g.nombre)} solo de este archivo (Ctrl+Z para deshacer)">${ic("minus")} Quitar de aquí</button>` +
      `<button type="button" class="chip-t vfr-rej" data-accion="visor-cara-no-persona" data-id="${id}" data-pid="${g.pid}" data-n="${esc(g.nombre)}" title="Marcar a ${esc(g.nombre)} como «no es persona» en toda la biblioteca y eliminarla (Ctrl+Z para deshacer)">${ic("x")} No es persona</button>` +
      `</div></div>`
    );
  }
  for (const c of carasSueltas) {
    const t = fmtTs(c.time_ms);
    const esRech = c.state === "rejected";
    const inner = `${ic("user")} ${esc(c.persona || "Rostro sin asignar")}` +
      `${esRech ? " · rechazado" : ""}${t ? ` · ${t}` : ""}`;
    const mainEl = (it.video && c.time_ms != null && c.time_ms >= 0)
      ? `<button type="button" class="chip-t vfr-ts" data-accion="cara-ir" data-t="${c.time_ms}" data-lid="${c.link_id != null ? c.link_id : ""}" title="Ir a ${t} del vídeo y resaltar este rostro">${inner}</button>`
      : `<span class="chip-t">${inner}</span>`;
    const accEl = (c.link_id != null)
      ? `<div class="vfr-acc">` +
        `<button type="button" class="chip-t" data-accion="visor-link-asignar" data-lid="${c.link_id}" data-id="${id}" title="Asignar este rostro a una persona">${ic("user")} Asignar</button>` +
        (!esRech
          ? `<button type="button" class="chip-t vfr-rej" data-accion="visor-link-rechazar" data-lid="${c.link_id}" data-id="${id}" title="Descartar este recuadro (no es un rostro real)">${ic("x")} No es rostro</button>`
          : "") +
        `</div>`
      : "";
    const rowHtml = `<div class="visor-face-row${esRech ? " muted" : ""}"><div class="vfr-main">${mainEl}</div>${accEl}</div>`;
    if (esRech) filasRechazadas.push(rowHtml);
    else filasCaras.push(rowHtml);
  }
  const caras = filasCaras.join("");
  // Menú integrado en el visor para seleccionar minutos detectados en vídeos, ver el recuadro azul
  // al hacer clic en cada minuto y asignarlos en lote a una persona (coexistiendo con otras).
  const tiemposVideo = it.video
    ? (d.caras || [])
        .filter(c => c && c.link_id != null && c.time_ms != null && Number(c.time_ms) >= 0)
        .slice()
        .sort((a, b) => Number(a.time_ms) - Number(b.time_ms) || Number(a.link_id) - Number(b.link_id))
    : [];
  const lidsValidos = new Set(tiemposVideo.map(t => Number(t.link_id)));
  for (const lid of Array.from(S.visorTiemposSel)) {
    if (!lidsValidos.has(lid)) S.visorTiemposSel.delete(lid);
  }
  const nSelTiempos = S.visorTiemposSel.size;
  const nLibresTiempos = tiemposVideo.filter(t => t.state === "rejected" || t.persona_id == null).length;
  const menuTiemposHtml = tiemposVideo.length
    ? `<details class="visor-ts-menu" id="visorTiemposMenu"${S.visorTiemposAbierto ? " open" : ""}>` +
      `<summary><span>${ic("film")} Minutos detectados (${tiemposVideo.length})</span>` +
      `<span class="vtm-sum-sub">${nLibresTiempos ? `${nLibresTiempos} libre${nLibresTiempos === 1 ? "" : "s"}` : "todos asignados"}</span></summary>` +
      `<div class="vtm-body">` +
      `<div class="vtm-tools">` +
      `<span class="vtm-hint">Clic en un minuto para ver su recuadro azul · marca varios para asignar:</span>` +
      `<div class="vtm-tool-btns">` +
      (nLibresTiempos > 0 ? `<button type="button" class="mini" data-accion="visor-ts-sel-libres">Libres (${nLibresTiempos})</button>` : "") +
      `<button type="button" class="mini" data-accion="visor-ts-sel-todos">Todos</button>` +
      `<button type="button" class="mini" data-accion="visor-ts-sel-limpiar">Ninguno</button>` +
      `</div></div>` +
      `<div class="vtm-list">` +
      tiemposVideo.map(t => {
        const lid = Number(t.link_id);
        const selT = S.visorTiemposSel.has(lid);
        const esRech = t.state === "rejected";
        const esLibre = esRech || t.persona_id == null;
        const tsTxt = fmtTs(t.time_ms) || "0:00";
        const badgeCls = esRech ? "vtm-st rech" : (t.persona_id != null ? "vtm-st asig" : "vtm-st libre");
        const badgeTxt = esRech
          ? "Rechazado"
          : (t.persona_id != null ? (t.persona || `Persona ${t.persona_id}`) : "Sin asignar");
        return `<div class="vtm-row${selT ? " sel" : ""}${esRech ? " muted" : ""}" data-vtm-lid="${lid}" data-vtm-libre="${esLibre ? 1 : 0}">` +
          `<button type="button" class="vfr-chk vtm-chk${selT ? " on" : ""}" role="checkbox" aria-checked="${selT}" data-accion="visor-ts-sel" data-lid="${lid}" title="Seleccionar minuto ${tsTxt} para asignar">${ic("check")}</button>` +
          `<button type="button" class="chip-t vfr-ts" data-accion="cara-ir" data-t="${t.time_ms}" data-lid="${lid}"${t.persona_id != null ? ` data-pid="${t.persona_id}"` : ""} title="Ir a ${tsTxt} y mostrar el recuadro azul del rostro detectado">${ic("play")} ${tsTxt}</button>` +
          `<span class="${badgeCls}" title="${esc(badgeTxt)}">${esc(badgeTxt)}</span>` +
          `</div>`;
      }).join("") +
      `</div>` +
      `<div class="visor-ts-batch" id="visorTsBatchBar"${nSelTiempos ? "" : " hidden"}>` +
      `<span id="visorTsBatchN"><b>${nSelTiempos}</b> minuto${nSelTiempos === 1 ? "" : "s"} seleccionado${nSelTiempos === 1 ? "" : "s"}</span>` +
      `<div class="vfb-acc">` +
      `<button type="button" class="btn sm pri" data-accion="visor-ts-asignar" data-id="${id}" title="Asignar los minutos marcados a una persona existente o nueva sin quitar a las demás">${ic("people")} Asignar a persona…</button>` +
      `<button type="button" class="btn sm danger" data-accion="visor-ts-rechazar" data-id="${id}" title="Descartar los minutos marcados como no-rostros (se puede deshacer con Ctrl+Z)">${ic("x")} Descartar</button>` +
      `<button type="button" class="mini" data-accion="visor-ts-sel-limpiar">Limpiar</button>` +
      `</div></div>` +
      `</div></details>`
    : "";
  const carasRechHtml = (!it.video && filasRechazadas.length)
    ? `<details class="visor-face-rej-det"><summary>${filasRechazadas.length} rostro${filasRechazadas.length === 1 ? "" : "s"} rechazado${filasRechazadas.length === 1 ? "" : "s"}</summary><div class="visor-face-list">${filasRechazadas.join("")}</div></details>`
    : "";
  // Mantener en visorCarasSel solo personas que siguen presentes en este archivo
  for (const pid of Array.from(S.visorCarasSel)) {
    if (!gruposPers.has(pid)) S.visorCarasSel.delete(pid);
  }
  const nSelCaras = S.visorCarasSel.size;
  const batchCarasHtml = gruposPers.size
    ? `<div class="visor-face-batch" id="visorCarasBatchBar"${nSelCaras ? "" : " hidden"}>` +
      `<span id="visorCarasBatchN"><b>${nSelCaras}</b> persona${nSelCaras === 1 ? "" : "s"} seleccionada${nSelCaras === 1 ? "" : "s"}</span>` +
      `<div class="vfb-acc">` +
      `<button type="button" class="btn sm pri" data-accion="visor-caras-fusionar-lote" data-id="${id}" title="Indicar que las personas seleccionadas son la misma y fusionarlas en una sola identidad (se puede deshacer con Ctrl+Z)">${ic("people")} Fusionar</button>` +
      `<button type="button" class="btn sm danger" data-accion="visor-caras-no-personas-lote" data-id="${id}" title="Indicar que las seleccionadas NO son personas en toda la biblioteca y eliminarlas (se puede deshacer con Ctrl+Z)">${ic("x")} No son personas</button>` +
      `<button type="button" class="btn sm" data-accion="visor-caras-rechazar-lote" data-id="${id}" title="Quitar las personas seleccionadas solo de este archivo (se puede deshacer con Ctrl+Z)">${ic("minus")} No pertenecen aquí</button>` +
      `<button type="button" class="mini" data-accion="visor-caras-sel-limpiar">Limpiar</button>` +
      `</div></div>`
    : "";
  const similar = (d.similar || []).map(s =>
    `<button class="sim-t" data-accion="visor-similar" data-id="${s.id}" title="${esc(s.nombre)}"><img ${attrsThumb(s.id)} alt=""></button>`).join("");
  /* B01 (§8.2): contenido marcado +18 — el medio queda tapado (clase blur18 en
     imagen/vídeo + capa con «Mostrar») hasta revelarse en esta sesión de visor;
     al cerrar o cambiar de vista se vuelve a tapar (S.blur18Revelados). */
  const _b18Marcado = !!(S.blur18Activo && it.blur18);
  const _b18Tapado = _b18Marcado && !(S.blur18Revelados && S.blur18Revelados.has(Number(id)));
  const blurOvHtml = _b18Marcado
    ? `<div class="visor-blur18" id="visorBlurOv"${_b18Tapado ? "" : " hidden"}>` +
      `<p>${ic("eye")} Contenido marcado +18</p>` +
      `<button type="button" class="btn sm pri" data-accion="visor-blur-mostrar" title="Revelar hasta cerrar el visor o cambiar de vista">${ic("eye")} Mostrar</button></div>`
    : "";
  let medioVisor;
  if (it.video) {
    const posterVid = d.grande || (S.thumbsBase ? `${S.thumbsBase}${id}?tam=${tamPedidoThumbs()}` : "");
    medioVisor =
      `<div class="vp${_b18Tapado ? " b18-tapado" : ""}" id="vp">` +
      `<video class="vp-video${_b18Tapado ? " blur18" : ""}" ${posterVid ? `poster="${posterVid}"` : ""} preload="${_b18Tapado ? "none" : "metadata"}" playsinline></video>` +
      `<canvas class="vp-freeze" aria-hidden="true" hidden></canvas>` +
      `<div class="vp-faces-ov" id="vpFacesOv" aria-hidden="true"></div>` +
      `<div class="vp-prep" hidden><p class="vp-prep-t"></p><div class="vp-prep-bar"><i></i></div></div>` +
      `<div class="vp-error" role="alert" hidden></div>` +
      `<div class="vp-buf" role="status" hidden><span class="vp-buf-spin"></span> Almacenando…</div>` +
      `<button class="vp-big" data-vp="toggle" aria-label="Reproducir">${ic("play")}</button>` +
      vpBarraHtml() + blurOvHtml + `</div>`;
  } else {
    medioVisor = d.grande
      ? `<div class="visor-pic-wrap${_b18Marcado ? " b18-wrap" : ""}"><img class="visor-pic${_b18Tapado ? " blur18" : ""}" src="${d.grande}" alt="${esc(it.nombre)}" draggable="false">${_overlayCarasHtml()}<div class="visor-face-draft" id="visorFaceDraft" hidden></div><div class="visor-draw-hint" id="visorDrawHint" hidden>Arrastra sobre la foto para trazar el recuadro del rostro · Esc para cancelar</div>${blurOvHtml}</div>`
      : `<span class="ph-na big">${ic(it.video ? "film" : "image")}</span>`;
  }
  const esPapeleraVis = !!(it.trash_at || S.vista === "papelera");
  const fmtDurVis = seg => {
    if (!seg || !isFinite(seg)) return "";
    const tot = Math.max(0, Math.round(seg));
    const h = Math.floor(tot / 3600);
    const m = Math.floor((tot % 3600) / 60);
    const s = tot % 60;
    return h > 0
      ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`
      : `${m}:${String(s).padStart(2, "0")}`;
  };
  const tipoTxt = it.video
    ? `Vídeo${it.duracion ? ` · ${fmtDurVis(it.duracion)}` : ""}`
    : "Imagen";
  const quickAccHtml = esPapeleraVis
    ? ""
    : `<div class="visor-quick-row">` +
      `<button type="button" class="vq-btn${it.favorito ? " on fav" : ""}" data-accion="visor-fav" aria-pressed="${it.favorito ? "true" : "false"}" title="${it.favorito ? "Quitar de favoritos" : "Marcar como favorito"}">${ic("heart")}<span>${it.favorito ? "Favorito" : "Favorito"}</span></button>` +
      `<button type="button" class="vq-btn${it.blur18 ? " on blur" : ""}" data-accion="visor-blur-marcar" data-id="${id}" aria-pressed="${it.blur18 ? "true" : "false"}" title="${it.blur18 ? "Quitar marca de blur +18 (Ctrl+Z)" : "Difuminar en la galería (+18) — no toca el archivo"}">${ic(it.blur18 ? "x" : "eye")}<span>${it.blur18 ? "Quitar blur" : "Blur +18"}</span></button>` +
      `<button type="button" class="vq-btn accent" data-accion="visor-mejorar" data-id="${id}" title="Escalar a 1080p/4K, limpiar ruido o desentrelazar en tu GPU sin tocar el original">${ic("sparkles")}<span>Mejorar IA</span></button>` +
      `</div>`;
  const dupCardHtml = (() => {
    if (S.dupGrupoId == null) return "";
    const grp = (((S.dups || {}).grupos) || []).find(g => g.grupo === S.dupGrupoId);
    const mem = grp && (grp.miembros || []).find(m => m.file_id === id);
    if (!grp || !mem) return "";
    return `<div class="visor-sec visor-card"><h3>${ic("copy")} Copia en duplicados</h3>` +
      `<p class="mu">${mem.mejor ? "Copia <b>marcada para conservar</b> en este grupo." : "Elige este archivo como la copia a conservar en el grupo."}</p>` +
      `<div class="visor-sec-acc">` +
      (mem.mejor
        ? `<span class="mini on">${ic("check")} Conservada</span>`
        : `<button class="btn sm pri" data-accion="visor-dups-elegir" data-g="${S.dupGrupoId}" data-id="${id}">${ic("check")} Conservar esta copia</button>`) +
      `</div></div>`;
  })();
  const infoHtml =
    `<div class="visor-info-scroll">` +
    `<div class="visor-head-block">` +
    `<h2 title="${esc(it.nombre)}">${esc(it.nombre)}</h2>` +
    `<div class="visor-ruta-fila">` +
    `<p class="mono ruta" title="${esc(it.ruta)}">${esc(it.ruta)}</p>` +
    `<button type="button" class="mini" data-copiar-ruta data-ruta="${esc(it.ruta)}" title="Copiar la ruta completa al portapapeles" aria-label="Copiar la ruta completa al portapapeles">${ic("copy")}</button>` +
    `</div>` +
    `<div class="kv visor-kv">` +
    `<div><span>Fecha</span><b>${fecha(it.mtime)}</b></div>` +
    `<div><span>Dimensiones</span><b>${it.ancho && it.alto ? it.ancho + " × " + it.alto : "—"}</b></div>` +
    `<div><span>Tamaño</span><b>${bytes(d.tamano_bytes)}</b></div>` +
    `<div><span>Tipo</span><b>${esc(tipoTxt)}</b></div>` +
    `</div>` +
    quickAccHtml +
    `</div>` +
    dupCardHtml +
    `<div class="visor-sec visor-card"><div class="visor-sec-head"><h3>${ic("user")} Personas / Rostros</h3>` +
    (gruposPers.size >= 2
      ? `<button type="button" class="mini" data-accion="visor-caras-sel-todas">${nSelCaras === gruposPers.size ? "Ninguna" : "Todas"}</button>`
      : "") +
    `</div>` +
    (caras ? `<div class="visor-face-list">${caras}</div>` : `<p class="mu">Sin personas asociadas todavía.</p>`) +
    (hayPersSinRecuadro && d.rostros_estado && d.rostros_estado.requiere_revision
      ? `<p class="mu" style="font-size:11px;margin:2px 0 4px">Este archivo cambió en disco o aún no pasó por IA; usa «Marcar rostro» para situarlo manualmente.</p>`
      : "") +
    batchCarasHtml +
    menuTiemposHtml +
    carasRechHtml +
    `<div class="visor-sec-acc">` +
    `<button class="btn sm" data-accion="visor-persona-anadir" data-id="${id}">${ic("plus")} Añadir persona</button>` +
    `<button class="btn sm" data-accion="visor-personas-fijar" data-id="${id}" title="Indicar exactamente qué persona o grupo aparece en este archivo y quitar las demás (Ctrl+Z para deshacer)">${ic("people")} Solo estas…</button>` +
    ((gruposPers.size > 0 || carasSueltas.some(c => c.state !== "rejected"))
      ? `<button class="btn sm danger" data-accion="visor-sin-personas" data-id="${id}" title="Descartar todos los rostros detectados en este archivo como «no es una persona» (Ctrl+Z para deshacer)">${ic("x")} No hay personas</button>`
      : "") +
    (!it.video
      ? `<button class="btn sm" id="btnVisorDibujarRostro" data-accion="visor-dibujar-rostro" data-id="${id}" title="Dibuja manualmente un recuadro sobre el rostro en la foto e indica quién es">${ic("scan")} Marcar rostro</button>`
      : "") +
    ((carasConCaja.length || carasVideoConCaja.length)
      ? `<button class="btn sm ghost" data-accion="visor-caras-toggle" data-id="${id}">${ic("eye")} ${S.visorMostrarCaras ? "Ocultar recuadros" : "Recuadros"}</button>`
      : "") +
    (S.modoEtiquetar
      ? `<button class="btn sm pri" data-accion="etq-card-ok" data-id="${id}">${ic("check")} Confirmar</button>`
      : "") +
    `</div></div>` +
    `<div class="visor-sec visor-card"><div class="visor-sec-head"><h3>${ic("sparkles")} Temática</h3>` +
    `<span class="visor-tema-pill">${esc(it.tematica || it.categoria || "Sin clasificar")}</span>` +
    `</div>` +
    `<div class="visor-sec-acc">` +
    `<button class="btn sm" data-accion="visor-tematica-mover" data-id="${id}">${ic("edit")} Cambiar</button>` +
    ((it.tematica || it.categoria)
      ? `<button class="btn sm danger" data-accion="visor-tematica-quitar" data-id="${id}">${ic("minus")} Quitar</button>`
      : "") +
    `</div></div>` +
    (flags.length ? `<div class="visor-sec visor-card"><h3>${ic("eye")} Calidad</h3><p class="mu">${flags.join(", ")}${q.score != null ? ` · puntuación ${q.score.toFixed(2)}` : ""}</p></div>` : "") +
    /* F17: la tira de similares solo apareía a veces (con 18.245 grupos
       analizados debería casi siempre) → la sección es permanente: con
       resultados, o deshabilitada con title que lo explica. d.similar sí se
       pide: _visorDetalleObtener → api «detalle» → self._similares(cat, fid). */
    `<div class="visor-sec visor-card"><h3 title="Archivos con contenido parecido según el análisis de similitud (DINOv2)">${ic("copy")} Fotos similares</h3>` +
    (similar
      ? `<div class="sim-row">${similar}</div>`
      : `<button type="button" class="chip-t" disabled title="Sin fotos similares analizadas para este archivo — la tira se completa cuando el análisis de similitud encuentra versiones parecidas en la biblioteca">${ic("copy")} Sin fotos similares analizadas</button>`) +
    `</div>` +
    `</div>` +
    `<div class="visor-acc">` +
    (() => {
      const esRemVis = Boolean(
        (S.estado && S.estado.servidor_remoto && S.estado.servidor_remoto.remoto)
        || (window.SaturnRemote && typeof window.SaturnRemote.esRemoto === "function" && window.SaturnRemote.esRemoto())
      );
      const nomVf = it.nombre || "";
      const vfGrp = (etq, inner) => `<div class="vf-grp" role="group" aria-label="${etq}">${inner}</div>`;
      if (esPapeleraVis) {
        return vfGrp("Organizar",
          `<button class="btn sm pri" data-accion="visor-restaurar" data-id="${id}" title="Devolver el archivo a la biblioteca (sale de la papelera)">${ic("undo")} Restaurar</button>` +
          (esRemVis
            ? ""
            : `<button class="btn sm" data-accion="visor-abrir" title="Abrir el archivo con la aplicación predeterminada del sistema">${ic("eye")} Abrir</button>` +
              `<button class="btn sm" data-accion="visor-mostrar" title="Ver el archivo en su carpeta (Explorador de Windows / Finder)">${ic("external")} Carpeta</button>`) +
          `<button class="btn sm danger vf-push" data-accion="visor-borrar-disco" data-id="${id}" data-n="${esc(nomVf)}" title="Borrar este archivo permanentemente del disco — irreversible (se confirma antes)">${ic("trash")} Borrar</button>`
        );
      }
      return vfGrp("Organizar",
        `<button class="btn sm" data-accion="visor-album" title="Añadir a un álbum — las fotos nunca se mueven de carpeta">${ic("book")} Álbum</button>` +
        `<button class="btn sm" data-accion="visor-mover-carpeta" title="Mover este archivo a otra carpeta vinculada en disco">${ic("arrow")} Mover</button>` +
        `<button class="btn sm" data-accion="visor-sacar-carpeta" title="Sacar este archivo un nivel arriba (a la carpeta padre)">${ic("salir")} Sacar</button>` +
        (esRemVis
          ? `<button class="btn sm" data-accion="visor-descargar" data-id="${id}" data-n="${esc(nomVf)}" title="Descargar archivo original desde el servidor Saturn">${ic("download")} Guardar</button>`
          : `<button class="btn sm" data-accion="visor-mostrar" title="Ver el archivo en su carpeta (Explorador de Windows / Finder)">${ic("external")} Carpeta</button>`) +
        `<button class="btn sm danger vf-push" data-accion="visor-papelera" title="Enviar a la papelera de la app — reversible 30 días; no borra del disco">${ic("trash")} Papelera</button>`
      );
    })() +
    `</div>`;

  if (yaAbierto) {
    /* Actualización IN-PLACE sin destruir `.visor-panel`: evita que se repita la
       animación de entrada (.scrim.on .visor-panel) y elimina por completo el parpadeo. */
    const medioEl = visor.querySelector("#visorMedio");
    const infoEl = visor.querySelector("#visorInfo");
    const prevScrollInfo = infoEl && infoEl.querySelector(".visor-info-scroll")
      ? infoEl.querySelector(".visor-info-scroll").scrollTop
      : 0;
    const mismoArchivo = Number(S.visorId) === Number(id);
    soltarThumbs(infoEl || visor);
    if (mismoVideoVivo && it.video) {
      // Mismo vídeo en reproducción/pausa: actualizar solo sus recuadros faciales sin reiniciar el reproductor
      const vpVivo = medioEl && medioEl.querySelector(".vp");
      if (vpVivo && typeof vpVivo._actualizarCarasVideo === "function") {
        vpVivo._actualizarCarasVideo(d.caras || []);
      }
    } else if (!it.video && d.grande && medioEl && medioEl.querySelector) {
      const picExistente = medioEl.querySelector("img.visor-pic");
      if (picExistente) {
        if (picExistente.getAttribute("src") !== d.grande) picExistente.src = d.grande;
        picExistente.alt = it.nombre || "";
        const wrap = picExistente.parentElement;
        if (wrap && wrap.classList && wrap.classList.contains("visor-pic-wrap")) {
          wrap.classList.remove("dibujando-rostro");
          const oldLayer = wrap.querySelector(".visor-face-layer");
          if (oldLayer) oldLayer.remove();
          const nuevaCapa = _overlayCarasHtml();
          if (nuevaCapa) wrap.insertAdjacentHTML("beforeend", nuevaCapa);
          const draftEl = wrap.querySelector("#visorFaceDraft");
          if (draftEl) draftEl.hidden = true;
          const hintEl = wrap.querySelector("#visorDrawHint");
          if (hintEl) hintEl.hidden = true;
          /* B01: al navegar dentro del visor sin reconstruir, sincronizar el estado
             tapado del nuevo ítem (clase en la imagen + capa «Contenido marcado +18»). */
          const ovB = wrap.querySelector("#visorBlurOv");
          if (_b18Marcado) {
            picExistente.classList.toggle("blur18", _b18Tapado);
            if (!ovB) wrap.insertAdjacentHTML("beforeend", blurOvHtml);
            else if ("hidden" in ovB) ovB.hidden = !_b18Tapado;
          } else {
            picExistente.classList.remove("blur18");
            if (ovB && typeof ovB.remove === "function") ovB.remove();
          }
        } else {
          medioEl.innerHTML = medioVisor;
        }
      } else {
        medioEl.innerHTML = medioVisor;
      }
    } else if (medioEl) {
      medioEl.innerHTML = medioVisor;
    }
    if (infoEl) {
      infoEl.innerHTML = infoHtml;
      if (mismoArchivo && prevScrollInfo > 0) {
        const scNuevo = infoEl.querySelector(".visor-info-scroll");
        if (scNuevo) scNuevo.scrollTop = prevScrollInfo;
      }
    }
    const bAnt = visor.querySelector(".visor-nav.anterior");
    const bSig = visor.querySelector(".visor-nav.siguiente");
    if (bAnt) bAnt.disabled = !hayAnt;
    if (bSig) bSig.disabled = !haySig;
    const contEl = visor.querySelector(".visor-contador");
    if (contEl) {
      if (navLista.length > 1) {
        contEl.hidden = false;
        contEl.textContent = `${Math.max(navIdx, 0) + 1} / ${navLista.length}`;
      } else {
        contEl.hidden = true;
      }
    }
    observarThumbs(infoEl || visor);
  } else {
    soltarThumbs(visor);
    const infoOculta = !!(typeof window !== "undefined" && window.localStorage && window.localStorage.getItem("saturn_visor_info_oculto") === "1");
    visor.innerHTML =
      `<div class="visor-panel glass${infoOculta ? " info-oculta" : ""}">` +
      `<div class="visor-img"><div class="visor-medio" id="visorMedio">${medioVisor}</div>` +
      _visorZoomHtml(!!it.video) +
      `<button class="visor-nav icon-btn anterior" data-accion="visor-ant" aria-label="Anterior" title="Anterior (←)"${disAnt}>${ic("chevl")}</button>` +
      `<button class="visor-nav icon-btn siguiente" data-accion="visor-sig" aria-label="Siguiente" title="Siguiente (→)"${disSig}>${ic("chevr")}</button>` +
      `<button class="visor-info-tgl icon-btn${infoOculta ? "" : " on"}" data-accion="visor-info-toggle" aria-label="Mostrar u ocultar panel de detalles (tecla I)" aria-pressed="${infoOculta ? "false" : "true"}" title="Mostrar u ocultar detalles (I)">${ic("info")}</button>` +
      `<button class="visor-x icon-btn" data-accion="visor-cerrar" aria-label="Cerrar (Esc)" title="Cerrar (Esc)">${ic("x")}</button>` +
      `<span class="visor-contador" title="Posición dentro del contexto de navegación abierto"${navLista.length > 1 ? "" : " hidden"}>${Math.max(navIdx, 0) + 1} / ${navLista.length}</span>` +
      `</div>` +
      `<div class="visor-info" id="visorInfo">${infoHtml}</div></div>`;
    if (window.SaturnMobile && typeof window.SaturnMobile.setVisorInfoAbierto === "function") {
      window.SaturnMobile.setVisorInfoAbierto(false);
    }
    visor.classList.add("on");
    if (typeof sincronizarLensHyperGlass === "function") sincronizarLensHyperGlass(true);
    // Si hay una notificación de progreso desplegada, retraerla a la pestaña derecha
    // para que nunca tape los botones del visor («Abrir», «Papelera», etc.).
    if (S.tareaActiva && !_progColapsado()) _setProgColapsado(true, false);
    observarThumbs(visor);
    const btnCerrar = visor.querySelector && visor.querySelector(".visor-x");
    if (btnCerrar && typeof btnCerrar.focus === "function") btnCerrar.focus();
  }
  /* F15/F16: cablear los botones de copiar ruta del pie (.vf-name) y del panel
     de detalles — una sola llamada tras montar o refrescar (ambas ramas). */
  _cablearCopiarRutaVisor(visor);
  const menuTs = visor.querySelector("#visorTiemposMenu");
  if (menuTs) {
    menuTs.addEventListener("toggle", () => { S.visorTiemposAbierto = !!menuTs.open; });
  }
  _aplicarAjusteVisor(visor, it, cambioArchivoVisor);
  if (!it.video) {
    const picEl = visor.querySelector ? visor.querySelector("img.visor-pic") : null;
    if (picEl && typeof picEl.addEventListener === "function" && !(it.ancho > 0 && it.alto > 0)) {
      picEl.addEventListener("load", () => {
        if (Number(S.visorId) === Number(id)) _aplicarAjusteVisor(visor, it, false);
      }, { once: true });
    }
  }
  if (it.video) {
    if (!mismoVideoVivo) {
      cablegarVideo(visor, id, srcInicial);
      _cablearCarasVideo(visor, it, d.caras || []);
    }
  }
  else if (it.ancho > 0 && it.alto > 0) _cablearDibujoRostro(visor, it);
  _precargarVecinosVisor(navLista, navIdx);
  if (window.SaturnMobile && typeof window.SaturnMobile.sincronizarVisor === "function") {
    window.SaturnMobile.sincronizarVisor();
  }
}
function _actualizarModoDibujoRostro(activo) {
  S.visorDibujandoRostro = !!activo;
  const wrap = document.querySelector("#visor .visor-pic-wrap");
  if (wrap && wrap.classList) wrap.classList.toggle("dibujando-rostro", S.visorDibujandoRostro);
  const hint = $("#visorDrawHint");
  if (hint) hint.hidden = !S.visorDibujandoRostro;
  const draft = $("#visorFaceDraft");
  if (draft && !S.visorDibujandoRostro) draft.hidden = true;
  const btn = $("#btnVisorDibujarRostro");
  if (btn) {
    btn.classList.toggle("pri", S.visorDibujandoRostro);
    btn.innerHTML = S.visorDibujandoRostro
      ? `${ic("x")} Cancelar recuadro`
      : `${ic("scan")} Marcar rostro`;
  }
}
function _cablearDibujoRostro(visor, it) {
  const wrap = visor && visor.querySelector ? visor.querySelector(".visor-pic-wrap") : null;
  const img = wrap && wrap.querySelector ? wrap.querySelector("img.visor-pic") : null;
  if (!wrap || !img) return;
  wrap._dibujoItem = it;
  if (wrap.dataset && wrap.dataset.dibujoCableado === "1") return;
  if (wrap.dataset) wrap.dataset.dibujoCableado = "1";
  let trazo = null;

  const coordEnImg = (clientX, clientY, rect) => ({
    x: Math.max(0, Math.min(rect.width, clientX - rect.left)),
    y: Math.max(0, Math.min(rect.height, clientY - rect.top)),
  });

  wrap.addEventListener("pointerdown", ev => {
    if (!S.visorDibujandoRostro || ev.button !== 0) return;
    const rect = img.getBoundingClientRect();
    if (!rect || rect.width < 10 || rect.height < 10) return;
    ev.preventDefault();
    ev.stopPropagation();
    const p0 = coordEnImg(ev.clientX, ev.clientY, rect);
    trazo = {rect, x0: p0.x, y0: p0.y, x1: p0.x, y1: p0.y, pid: ev.pointerId};
    if (typeof wrap.setPointerCapture === "function") {
      try { wrap.setPointerCapture(ev.pointerId); } catch (_) {}
    }
    const draft = $("#visorFaceDraft");
    if (draft) {
      draft.hidden = false;
      draft.style.left = `${(p0.x / rect.width) * 100}%`;
      draft.style.top = `${(p0.y / rect.height) * 100}%`;
      draft.style.width = "0%";
      draft.style.height = "0%";
    }
  });

  wrap.addEventListener("pointermove", ev => {
    if (!trazo || !S.visorDibujandoRostro) return;
    ev.preventDefault();
    const p = coordEnImg(ev.clientX, ev.clientY, trazo.rect);
    trazo.x1 = p.x;
    trazo.y1 = p.y;
    const lx = Math.min(trazo.x0, trazo.x1);
    const ty = Math.min(trazo.y0, trazo.y1);
    const ww = Math.abs(trazo.x1 - trazo.x0);
    const hh = Math.abs(trazo.y1 - trazo.y0);
    const draft = $("#visorFaceDraft");
    if (draft) {
      draft.style.left = `${(lx / trazo.rect.width) * 100}%`;
      draft.style.top = `${(ty / trazo.rect.height) * 100}%`;
      draft.style.width = `${(ww / trazo.rect.width) * 100}%`;
      draft.style.height = `${(hh / trazo.rect.height) * 100}%`;
    }
  });

  const terminarTrazo = async (ev, cancelado = false) => {
    if (!trazo) return;
    const t = trazo;
    trazo = null;
    if (typeof wrap.releasePointerCapture === "function") {
      try { wrap.releasePointerCapture(t.pid); } catch (_) {}
    }
    const draft = $("#visorFaceDraft");
    if (cancelado || !S.visorDibujandoRostro) {
      if (draft) draft.hidden = true;
      return;
    }
    const p = coordEnImg(ev.clientX, ev.clientY, t.rect);
    const lx = Math.min(t.x0, p.x);
    const ty = Math.min(t.y0, p.y);
    const rx = Math.max(t.x0, p.x);
    const by = Math.max(t.y0, p.y);
    if ((rx - lx) < 10 || (by - ty) < 10) {
      if (draft) draft.hidden = true;
      toast("Arrastra sobre la foto para trazar un recuadro más grande.");
      return;
    }
    const itemAct = wrap._dibujoItem || (S.visorDatos && S.visorDatos.item);
    const natW = (itemAct && itemAct.ancho > 0) ? itemAct.ancho : (img.naturalWidth || 0);
    const natH = (itemAct && itemAct.alto > 0) ? itemAct.alto : (img.naturalHeight || 0);
    if (!itemAct || natW < 2 || natH < 2) {
      if (draft) draft.hidden = true;
      return;
    }
    const sx = natW / t.rect.width;
    const sy = natH / t.rect.height;
    const bbox = [
      Math.max(0, Math.round(lx * sx)),
      Math.max(0, Math.round(ty * sy)),
      Math.min(natW, Math.round(rx * sx)),
      Math.min(natH, Math.round(by * sy)),
    ];
    const personas = await safe("personas_lista") || [];
    const opciones = personas.map(per => ({id: per.id, label: per.nombre, sub: `${per.n} rostros`}));
    const op = await dlgLista({
      titulo: "¿Quién aparece en este recuadro?",
      texto: "Elige una persona existente o escribe un nombre nuevo para crearla y asociar este rostro.",
      buscar: true,
      permitirCrear: true,
      etiquetaCrear: q => `Crear persona «${q}» y asignar rostro`,
      opciones,
    });
    _actualizarModoDibujoRostro(false);
    if (!op) return;
    const r = await safe(
      "cara_manual_asociar",
      itemAct.id,
      bbox,
      op.creado ? null : op.id,
      op.creado ? op.nombre : null
    );
    if (r) {
      _visorCacheLimpiar(itemAct.id);
      marcarOtrasVistasSucias(["personas"]);
      if (typeof actualizarTarjetasPersonasEnSitio === "function") {
        actualizarTarjetasPersonasEnSitio([], [r.person_id], false);
      }
      toast(r.mensaje || `Rostro marcado para «${r.nombre}».`);
      await refrescar();
      if (S.visorId === itemAct.id) {
        await abrirVisor(itemAct.id, S.navIds, S.dupGrupoId, true);
      }
    }
  };

  wrap.addEventListener("pointerup", ev => { terminarTrazo(ev, false); });
  wrap.addEventListener("pointercancel", ev => { terminarTrazo(ev, true); });
}
function _pintaSelCarasVisor() {
  const visor = $("#visor");
  if (!visor) return;
  $$(".visor-face-row[data-vfr-pid]", visor).forEach(row => {
    const pid = Number(row.dataset.vfrPid);
    const on = S.visorCarasSel.has(pid);
    row.classList.toggle("sel", on);
    const chk = row.querySelector(".vfr-chk");
    if (chk) {
      chk.classList.toggle("on", on);
      chk.setAttribute("aria-checked", String(on));
    }
  });
  $$(".visor-face-box[data-vfb-pid]", visor).forEach(box => {
    const pid = Number(box.dataset.vfbPid);
    box.classList.toggle("sel", S.visorCarasSel.has(pid));
  });
  const bar = $("#visorCarasBatchBar");
  const n = S.visorCarasSel.size;
  if (bar) bar.hidden = n === 0;
  const lbl = $("#visorCarasBatchN");
  if (lbl) lbl.innerHTML = `<b>${n}</b> persona${n === 1 ? "" : "s"} seleccionada${n === 1 ? "" : "s"}`;
  const bTod = visor.querySelector('[data-accion="visor-caras-sel-todas"]');
  if (bTod) {
    const totalFilas = $$(".visor-face-row[data-vfr-pid]", visor).length;
    bTod.textContent = (totalFilas > 0 && n >= totalFilas) ? "Ninguna" : "Seleccionar todas";
  }
}

function _pintaSelTiemposVisor() {
  const menu = $("#visorTiemposMenu");
  if (!menu) return;
  $$(".vtm-row[data-vtm-lid]", menu).forEach(row => {
    const lid = Number(row.dataset.vtmLid);
    const on = S.visorTiemposSel.has(lid);
    row.classList.toggle("sel", on);
    const chk = row.querySelector(".vtm-chk");
    if (chk) {
      chk.classList.toggle("on", on);
      chk.setAttribute("aria-checked", String(on));
    }
  });
  const bar = $("#visorTsBatchBar");
  const n = S.visorTiemposSel.size;
  if (bar) bar.hidden = n === 0;
  const lbl = $("#visorTsBatchN");
  if (lbl) lbl.innerHTML = `<b>${n}</b> minuto${n === 1 ? "" : "s"} seleccionado${n === 1 ? "" : "s"}`;
}

async function _rechazarNoPersonasDesdeVisor(pids, fid) {
  const listaIds = Array.from(new Set((pids || []).map(Number).filter(Boolean)));
  if (!listaIds.length) return;
  let lista = null;
  if (typeof API === "function" && API() && typeof API().personas_resumen === "function") {
    lista = await safe("personas_resumen", listaIds);
  }
  if (!Array.isArray(lista)) {
    lista = (await safe("personas_lista") || []).filter(p => listaIds.includes(Number(p.id)));
  }
  const conNombre = lista.filter(p => !p.anonyma);
  if (conNombre.length) {
    const rostros = lista.reduce((acc, p) => acc + (p.n || 0), 0);
    const nombresTxt = conNombre.slice(0, 3).map(p => `«${esc(p.nombre)}»`).join(", ") + (conNombre.length > 3 ? "…" : "");
    const singular = listaIds.length === 1;
    const ok = await dlgConfirm({
      titulo: singular ? "Marcar «no es persona»" : "Marcar «no son personas»",
      peligro: true, ok: "Marcar",
      texto: `Incluye ${singular ? "una persona" : "personas"} con nombre (${nombresTxt}). Los <b>${rostros} rostro${rostros === 1 ? "" : "s"}</b> ` +
        `quedarán marcados como que <b>no ${singular ? "es persona" : "son personas"}</b> en toda la biblioteca ` +
        `(no volverán a proponerse al reagrupar) y las personas vacías se eliminarán. Un solo «Deshacer» lo revierte.`,
    });
    if (!ok) return;
  }
  const r = await safe("personas_rechazar", listaIds);
  if (r) {
    for (const pid of listaIds) S.visorCarasSel.delete(pid);
    _visorCacheLimpiar();
    marcarOtrasVistasSucias(["personas"]);
    const salioVista = await _aplicarPersonasEliminadasUI(r.personas_eliminadas || listaIds, []);
    const enRechazada = !salioVista && S.vista === "personas" && S.pers.abierta
      && listaIds.includes(Number(S.pers.abierta.id));
    if (enRechazada) {
      if (fid) quitarItemsEnSitio([fid]);
      cerrarVisor();
    } else if (!salioVista && fid && S.visorId === fid) {
      await abrirVisor(fid, S.navIds, S.dupGrupoId, true);
    }
    toast(r.mensaje || "Marcado como «no es persona» · Ctrl+Z para deshacer.");
    await refrescar();
  }
}

async function _aplicarPersonasEliminadasUI(eliminadas = [], afectadas = []) {
  const elim = (eliminadas || []).map(Number).filter(Boolean);
  const elimSet = new Set(elim);
  const act = (afectadas || []).map(Number).filter(p => p && !elimSet.has(p));
  if (typeof actualizarTarjetasPersonasEnSitio === "function" && (elim.length || act.length)) {
    await actualizarTarjetasPersonasEnSitio(elim, act, false);
  }
  if (S.vista === "personas" && S.pers.abierta && elimSet.has(Number(S.pers.abierta.id))) {
    if (S.visorId != null) cerrarVisor();
    S.pers.abierta = null;
    S.pers.items = [];
    S.pers.total = 0;
    S.pers.ultimaId = null;
    sincronizarEstiloVista("personas");
    S.sel.clear();
    pintaSel();
    const contInd = $("#persIndiceVista");
    const contAb = $("#persAbiertaVista");
    if (contInd && contInd.children && contInd.children.length > 0) {
      if (contAb) {
        if (window.VisionAIVirtual) window.VisionAIVirtual.limpiarContenedor(contAb);
        soltarThumbs(contAb);
        contAb.innerHTML = "";
        contAb.hidden = true;
      }
      contInd.hidden = false;
      _restaurarIndiceScroll(contInd, S.pers.scrollIndice);
      pintaSelPers();
      observarThumbs(contInd);
      observarScrollInfinito(contInd);
      renderRight();
      return true;
    }
    await renderVista("personas", false);
    return true;
  }
  return false;
}

function cerrarVisor() {
  ++renderVisor;
  detenerVideo();
  _visorCacheLimpiar();
  S.visorDibujandoRostro = false;
  S.visorMostrarCaras = Boolean(S.visorCarasPreferencia);
  S.visorCarasSel.clear();
  /* B01 (§8.2): al cerrar el visor se pierden los revelados temporales — cualquier
     archivo marcado vuelve a quedar tapado hasta un «Mostrar» nuevo. */
  if (S.blur18Revelados && typeof S.blur18Revelados.clear === "function") S.blur18Revelados.clear();
  const visor = $("#visor");
  soltarThumbs(visor);
  if (visor && visor.classList) visor.classList.remove("on");
  if (visor) visor.innerHTML = "";
  if (typeof sincronizarLensHyperGlass === "function") sincronizarLensHyperGlass(true);
  S.visorId = null; S.visorDatos = null; S.navIds = null; S.dupGrupoId = null;
  S.visorRutaNav = null; S.visorRutaActual = null;
  const prev = _focoPrevioVisor;
  _focoPrevioVisor = null;
  _restaurarFoco(prev);
  if (window.SaturnMobile && typeof window.SaturnMobile.setVisorInfoAbierto === "function") {
    window.SaturnMobile.setVisorInfoAbierto(false);
  }
}
function visorPasar(paso) {
  if (S.visorRutaNav && S.visorRutaNav.length && typeof visorRutaPasar === "function") {
    if (visorRutaPasar(paso)) return;
  }
  const lista = (S.navIds && S.navIds.length) ? S.navIds : _navIdsVisuales(S.vista);
  const idx = lista.indexOf(S.visorId);
  if (idx < 0) return;
  const nx = lista[idx + paso];
  if (nx != null) abrirVisor(nx, S.navIds, S.dupGrupoId);
  // Si el usuario avanza cerca del final de los elementos cargados (y no está en un grupo de duplicados),
  // precargar silenciosamente el siguiente lote y actualizar el orden visual.
  if (S.dupGrupoId == null && ((paso > 0 && idx >= lista.length - 4) || (paso < 0 && idx <= 3))) {
    const gridAct = S.vista === "galeria" ? $("#grid")
      : (S.vista === "albumes" && S.alb.abierto ? $("#grid-album")
        : (S.vista === "personas" && S.pers.abierta ? $("#grid-persona")
          : (S.vista === "papelera" ? $("#grid-papelera") : null)));
    let prom = null;
    if (gridAct && window.VisionAIScroll && window.VisionAIScroll.esScrollGrid(gridAct)) {
      prom = window.VisionAIScroll.asegurarVecinaVisor(gridAct, S.visorId, paso);
    } else if (paso > 0) {
      if (S.vista === "galeria" && !paginaGaleria && S.items.length < S.total) prom = cargarMas();
      else if (S.vista === "albumes" && S.alb.abierto && !paginaAlbum && S.alb.items.length < S.alb.total) prom = cargarMasAlbum();
      else if (S.vista === "personas" && S.pers.abierta && typeof cargarMasPersona === "function" && !paginaPersona && S.pers.items.length < S.pers.total) prom = cargarMasPersona();
      else if (S.vista === "papelera" && !paginaPapelera && S.pap.items.length < S.pap.total) prom = cargarMasPapelera();
    }
    if (prom && typeof prom.then === "function") {
      prom.then(() => {
        if (S.visorId != null && S.dupGrupoId == null) {
          const nueva = _navIdsVisuales(S.vista);
          if (nueva.length) S.navIds = nueva;
        }
      }).catch(() => {});
    }
  }
}

/* ============================ SELECCIÓN Y ACCIONES ========================== */
let sesionVideo = null;
function detenerVideo() {
  const sesion = sesionVideo;
  if (!sesion) return;
  sesion.activa = false;
  clearTimeout(sesion.timerPrep);
  clearTimeout(sesion.timerHls);
  clearTimeout(sesion.timerStreamWatch);
  clearTimeout(sesion.timerNativoWatch);
  if (sesion.streamAbort) {
    try { sesion.streamAbort.abort(); } catch (_) {}
    sesion.streamAbort = null;
  }
  if (sesion.streamObjUrl) {
    try { URL.revokeObjectURL(sesion.streamObjUrl); } catch (_) {}
    sesion.streamObjUrl = null;
  }
  /* Fase 4.4: cancelar el trabajo del backend (stream interno / ffmpeg) para que no quede
     un proceso huérfano consumiendo CPU/disco al cerrar el visor o navegar */
  if (sesion.id != null) {
    try { api("video_cancelar", sesion.id).catch(() => {}); } catch (_) {}
  }
  if (sesion.hls) {
    try { sesion.hls.destroy(); } catch (_) {}
    sesion.hls = null;
  }
  if (sesion.limpiarWin) {
    try { sesion.limpiarWin(); } catch (_) {}
    sesion.limpiarWin = null;
  }
  if (sesion.limpiarCaras) {
    try { sesion.limpiarCaras(); } catch (_) {}
    sesion.limpiarCaras = null;
  }
  const v = sesion.video;
  if (v) {
    try { v.pause(); } catch (_) {}
    v.removeAttribute("src");
    try { v.load(); } catch (_) {}  // aborta la carga pendiente
  }
  sesionVideo = null;
}
/* Reproducción nativa (<video>) con transcodificación bajo demanda: el
   backend decide por el códec real (ffprobe) la fuente — original si es
   nativo seguro, caché si ya existe transcodificación vigente, o modo
   «probar_nativo» (p. ej. HEVC: se intenta el original porque el
   decodificador depende de la máquina y canPlayType no lo anuncia). Si el
   navegador falla decodificando (error 3/4), se convierte a H.264/AAC con
   ffmpeg (video_preparar, progreso visible) y se sirve el resultado desde
   el caché loopback, conservando posición e intención de reproducción.
   Sin puentes JPEG ni reproductores externos: audio real, seek temporal y
   los mismos controles tematizados. */
function cablegarVideo(root, id, srcInicial = null) {
  const vp = root && root.querySelector(".vp");
  if (!vp) return;
  const video = vp.querySelector("video");
  if (!video) return;
  const seek = vp.querySelector(".vp-seek");
  const tiempo = vp.querySelector(".vp-t");
  const volumen = vp.querySelector(".vp-vol");
  const mute = vp.querySelector('[data-vp="mute"]');
  const error = vp.querySelector(".vp-error");
  const prep = vp.querySelector(".vp-prep");
  const prepT = vp.querySelector(".vp-prep-t");
  const prepBar = vp.querySelector(".vp-prep-bar i");
  const vel = vp.querySelector(".vp-vel");
  const buf = vp.querySelector(".vp-buf");
  const freeze = vp.querySelector(".vp-freeze");
  /* Congela el último fotograma visible sobre <canvas> durante el ~40 ms de un
     salto brusco de minuto: elimina por completo el pantallazo negro al cambiar
     el src / MediaSource del <video>. */
  const congelarFrame = () => {
    if (!freeze || !video || (video.readyState || 0) < 2 || !video.videoWidth || !video.videoHeight) return;
    try {
      const cw = video.clientWidth || vp.clientWidth || 0;
      const ch = video.clientHeight || vp.clientHeight || 0;
      if (!cw || !ch) return;
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      freeze.style.left = `${video.offsetLeft || 0}px`;
      freeze.style.top = `${video.offsetTop || 0}px`;
      freeze.style.width = `${cw}px`;
      freeze.style.height = `${ch}px`;
      freeze.width = Math.round(cw * dpr);
      freeze.height = Math.round(ch * dpr);
      const ctx = freeze.getContext("2d");
      if (!ctx) return;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, cw, ch);
      const sc = Math.min(cw / video.videoWidth, ch / video.videoHeight);
      const rw = video.videoWidth * sc;
      const rh = video.videoHeight * sc;
      ctx.drawImage(video, (cw - rw) / 2, (ch - rh) / 2, rw, rh);
      freeze.hidden = false;
    } catch (_) {}
  };
  const soltarFreeze = () => {
    if (freeze) freeze.hidden = true;
  };
  const s = sesionVideo = {activa: true, video, id, duracion: 0, duracionTotal: 0,
    hlsOffset: 0, hlsActivo: false, streamActivo: false, streamUrl: null,
    streamOffset: 0, streamAbort: null, streamObjUrl: null, streamFallos: 0,
    seekToken: 0, intentando: false, modoNativo: "", usuarioReproduciendo: false,
    ciclos: 0, timerPrep: null, timerHls: null, sondeos: 0, falloNativo: false,
    quierePlay: false, reanudar: false, posicion: 0, hls: null, hlsIntentado: false,
    limpiarWin: null};
  const vigente = () => s.activa && sesionVideo === s;
  const fmt = ms => ms == null || !isFinite(ms) ? '–:––'
    : `${Math.floor(ms / 60000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, '0')}`;
  const baseOffsetSeg = () => s.streamActivo ? s.streamOffset : s.hlsOffset;
  const tiempoRealSeg = () => baseOffsetSeg() + (isFinite(video.currentTime) ? video.currentTime : 0);
  const actualizarTiempo = () => {
    if (!vigente()) return;
    const vd = (isFinite(video.duration) && video.duration > 0) ? (baseOffsetSeg() + video.duration) * 1000 : 0;
    const d = Math.max(s.duracionTotal || 0, vd);
    if (d > 0) s.duracion = d;
    if (seek.dataset.drag) return;
    const cur = tiempoRealSeg() * 1000;
    tiempo.textContent = `${fmt(cur)} / ${fmt(s.duracion || null)}`;
    if (s.duracion) seek.value = String(Math.min(1000, Math.max(0, Math.round(1000 * cur / s.duracion))));
  };
  const pintar = () => {
    if (!vigente()) return;
    const playing = (!video.paused && !video.ended) || (s.intentando && s.usuarioReproduciendo);
    vp.classList.toggle('playing', playing);
    vp.querySelectorAll('.vp-btn[data-vp="toggle"], .vp-big').forEach(b => { b.innerHTML = ic(playing ? 'pause' : 'play'); });
    if (mute) {
      mute.innerHTML = ic(S.muteado ? 'volx' : 'vol');
      mute.setAttribute('aria-label', S.muteado ? 'Quitar silencio' : 'Silenciar');
    }
  };
  const mostrarError = msg => {
    if (!vigente()) return;
    if (prep) prep.hidden = true;
    if (error) { error.textContent = msg; error.hidden = false; }
  };
  const mostrarPrep = (txt, pct) => {
    if (!prep) return;
    prep.hidden = false;
    if (prepT) prepT.textContent = txt;
    if (prepBar) prepBar.style.width = (pct == null ? 0 : pct) + "%";
  };
  /* Reproductor interno de VisionAI (fMP4 chunked por GPU + MediaSource MSE):
     arranque y saltos bruscos de minuto en ~15-60 ms sin caché en disco, sin
     subprocesos ffmpeg por salto y sin reproductores externos. */
  const iniciarStreamInterno = (inicioSec = 0, autoPlay = null) => {
    if (!vigente()) return;
    const objInit = Math.max(0, Number(inicioSec) || 0);
    if (objInit > 0) s.posicion = objInit;
    if (autoPlay != null) {
      s.usuarioReproduciendo = !!autoPlay;
      if (autoPlay) s.reanudar = true;
    }
    const MS = typeof window !== "undefined" ? window.MediaSource : null;
    if (!MS || typeof MS.isTypeSupported !== "function" || typeof fetch !== "function" || s.streamFallos >= 2) {
      s.streamActivo = false;
      iniciarHls(inicioSec);
      return;
    }
    const continuar = urlBase => {
      if (!vigente()) return;
      if (!urlBase) {
        s.streamActivo = false;
        iniciarHls(inicioSec);
        return;
      }
      s.streamUrl = urlBase;
      s.streamActivo = true;
      s.hlsActivo = false;
      if (s.hls) { try { s.hls.destroy(); } catch (_) {} s.hls = null; }
      if (s.streamAbort) { try { s.streamAbort.abort(); } catch (_) {} s.streamAbort = null; }
      if (s.streamObjUrl) { try { URL.revokeObjectURL(s.streamObjUrl); } catch (_) {} s.streamObjUrl = null; }
      const token = ++s.seekToken;
      const objetivoSec = Math.max(0, Number(inicioSec) || 0);
      const objetivoMs = Math.round(objetivoSec * 1000);
      const quiereReproducir = autoPlay != null
        ? !!autoPlay
        : (s.usuarioReproduciendo || !video.paused || s.quierePlay || s.reanudar);
      s.usuarioReproduciendo = quiereReproducir;
      s.streamOffset = objetivoSec;
      s.quierePlay = quiereReproducir;
      s.reanudar = false;
      s.intentando = true;
      if (error) error.hidden = true;
      if (prep) prep.hidden = true;
      congelarFrame();
      pintar();
      if (s.duracion) seek.value = String(Math.min(1000, Math.round(1000 * objetivoMs / s.duracion)));
      tiempo.textContent = `${fmt(objetivoMs)} / ${fmt(s.duracion || null)}`;

      const ctrl = new AbortController();
      s.streamAbort = ctrl;
      clearTimeout(s.timerStreamWatch);
      clearTimeout(s.timerNativoWatch);
      let primerBloqueGlobal = false;
      const vigenteSalto = () => vigente() && s.seekToken === token && !ctrl.signal.aborted;
      const fallbackHls = () => {
        clearTimeout(s.timerStreamWatch);
        if (!vigenteSalto()) return;
        s.streamFallos += 1;
        s.streamActivo = false;
        s.intentando = false;
        if (objetivoSec > 0) s.posicion = objetivoSec;
        if (quiereReproducir) s.reanudar = true;
        if (s.streamAbort) { try { s.streamAbort.abort(); } catch (_) {} s.streamAbort = null; }
        iniciarHls(objetivoSec);
      };
      // Watchdog anti-bloqueo: si el flujo interno no entrega el primer fotograma
      // en 8 s (p. ej. códec corrupto o MSE bloqueado), conmutar a HLS automáticamente.
      s.timerStreamWatch = setTimeout(() => {
        if (!primerBloqueGlobal && vigenteSalto()) fallbackHls();
      }, 8000);

      fetch(`${urlBase}?t=${objetivoMs}&gen=${token}`, {signal: ctrl.signal}).then(res => {
        if (!vigenteSalto()) return;
        if (!res.ok || !res.body) { fallbackHls(); return; }
        let codecMime = res.headers.get("X-VisionAI-Codec") || 'video/mp4; codecs="avc1.640028, mp4a.40.2"';
        if (!MS.isTypeSupported(codecMime)) {
          const cand = [
            'video/mp4; codecs="avc1.640028, mp4a.40.2"',
            'video/mp4; codecs="avc1.4D4028, mp4a.40.2"',
            'video/mp4; codecs="avc1.42E01E, mp4a.40.2"',
            'video/mp4; codecs="avc1.640028"',
          ].find(c => MS.isTypeSupported(c));
          if (!cand) { fallbackHls(); return; }
          codecMime = cand;
        }
        const stHdr = res.headers.get("X-VisionAI-Start-Ms");
        if (stHdr !== null && stHdr !== "" && isFinite(Number(stHdr))) {
          s.streamOffset = Math.max(0, Number(stHdr) / 1000);
        }
        const durHdr = res.headers.get("X-VisionAI-Duration-Ms");
        if (durHdr && Number(durHdr) > 0) {
          s.duracionTotal = Number(durHdr);
        }

        const ms = new MS();
        const objUrl = URL.createObjectURL(ms);
        s.streamObjUrl = objUrl;
        const reader = res.body.getReader();

        ms.addEventListener("sourceopen", () => {
          if (!vigenteSalto()) return;
          let sb;
          try {
            sb = ms.addSourceBuffer(codecMime);
            try { sb.mode = "segments"; } catch (_) {}
          } catch (_) {
            fallbackHls();
            return;
          }
          const cola = [];
          let finFlujo = false;
          let primerBloque = false;
          let bombeando = false;

          const drenar = () => {
            if (!vigenteSalto() || !sb || sb.updating || ms.readyState !== "open") return;
            // Limpiar historial antiguo (>25 s detrás) para mantener RAM mínima
            try {
              if (video.buffered.length > 0 && video.currentTime > 30) {
                const finPoda = Math.min(video.currentTime - 25, video.buffered.end(0) - 5);
                if (finPoda > video.buffered.start(0) + 2) {
                  sb.remove(video.buffered.start(0), finPoda);
                  return;
                }
              }
            } catch (_) {}
            if (cola.length) {
              const trozo = cola.shift();
              try {
                sb.appendBuffer(trozo);
              } catch (err) {
                if (err && err.name === "QuotaExceededError") {
                  cola.unshift(trozo);
                  try {
                    if (video.buffered.length > 0 && video.currentTime > 5) {
                      sb.remove(video.buffered.start(0), Math.max(video.buffered.start(0) + 1, video.currentTime - 4));
                    }
                  } catch (_) {}
                } else {
                  fallbackHls();
                }
              }
            } else if (finFlujo && ms.readyState === "open") {
              try { ms.endOfStream(); } catch (_) {}
            }
          };

          sb.addEventListener("updateend", () => {
            if (!vigenteSalto()) return;
            if (!primerBloque && video.buffered.length > 0) {
              primerBloque = true;
              primerBloqueGlobal = true;
              clearTimeout(s.timerStreamWatch);
              s.intentando = false;
              if (prep) prep.hidden = true;
              if (buf) buf.hidden = true;
              if (error) error.hidden = true;
              if (vel) video.playbackRate = Number(vel.value) || 1;
              try {
                const b0 = video.buffered.start(0);
                if (video.currentTime < b0 + 0.005) video.currentTime = b0 + 0.005;
              } catch (_) {}
              actualizarTiempo();
              if (s.usuarioReproduciendo) {
                const p = video.play();
                if (p && p.catch) p.catch(() => {});
              } else {
                try { video.pause(); } catch (_) {}
              }
              if (typeof video.requestVideoFrameCallback === "function") {
                video.requestVideoFrameCallback(() => soltarFreeze());
              } else {
                setTimeout(soltarFreeze, 40);
              }
              pintar();
              if (vp._pintarCarasVideo) vp._pintarCarasVideo();
            }
            drenar();
          });

          const bombear = () => {
            if (bombeando || !vigenteSalto()) return;
            // Contrapresión: si ya tenemos >18 s bufferizados por delante, esperar
            if (cola.length >= 4) {
              setTimeout(bombear, 40);
              return;
            }
            try {
              if (video.buffered.length > 0) {
                const adelante = video.buffered.end(video.buffered.length - 1) - video.currentTime;
                if (adelante > 18) {
                  setTimeout(bombear, 150);
                  return;
                }
              }
            } catch (_) {}
            bombeando = true;
            reader.read().then(({done, value}) => {
              bombeando = false;
              if (!vigenteSalto()) { try { reader.cancel(); } catch (_) {} return; }
              if (done) {
                finFlujo = true;
                drenar();
                return;
              }
              if (value && value.byteLength) {
                cola.push(value);
                drenar();
              }
              bombear();
            }).catch(() => {
              bombeando = false;
              if (!vigenteSalto()) return;
              if (!primerBloque) fallbackHls();
            });
          };
          bombear();
        }, {once: true});

        video.src = objUrl;
      }).catch(() => {
        if (!vigenteSalto()) return;
        fallbackHls();
      });
    };

    if (s.streamUrl) {
      continuar(s.streamUrl);
    } else if (API() && typeof API().video_stream_url === "function") {
      api("video_stream_url", id).then(r => continuar(r && r.ok ? r.url : null)).catch(() => continuar(null));
    } else {
      continuar(null);
    }
  };
  const aplicarSrcResp = r => {
    if (!vigente()) return;
    if (r && r.duracion_ms > 0) { s.duracionTotal = Number(r.duracion_ms); actualizarTiempo(); }
    if (r && r.stream_url) s.streamUrl = r.stream_url;
    if (r && r.ok && r.src) {
      s.modoNativo = r.modo || "";
      video.preload = "auto";
      video.src = r.src;
      video.load();
      // Watchdog anti-bloqueo en arranque nativo: si WebView2 se queda en
      // readyState===0 sin disparar metadata ni error (p. ej. .mov/HEVC atascado
      // o moov ilegible), pasa al motor interno sin dejar al usuario esperando.
      clearTimeout(s.timerNativoWatch);
      if (typeof video.readyState === "number" && s.modoNativo !== "transcodificado" && s.ciclos < 2) {
        s.timerNativoWatch = setTimeout(() => {
          if (!vigente() || s.hlsActivo || s.streamActivo || s.intentando) return;
          if (video.readyState === 0) {
            s.falloNativo = true;
            s.posicion = video.currentTime || 0;
            s.reanudar = !!(s.usuarioReproduciendo || s.quierePlay || !video.paused);
            try { video.pause(); } catch (_) {}
            iniciarStreamInterno(s.posicion, s.reanudar);
          }
        }, 6000);
      }
      return;
    }
    if (r && r.transcodificar && !s.intentando && s.ciclos < 2) {
      if (r.stream_url && typeof window !== "undefined" && typeof window.MediaSource === "function") {
        iniciarStreamInterno(0, true);
      } else {
        iniciarHls();
      }
      return;
    }
    mostrarError((r && r.mensaje) || "No se pudo cargar el vídeo.");
  };
  const pedirSrc = (forzar) => {
    if (!forzar && srcInicial) {
      const r0 = srcInicial;
      srcInicial = null;
      if (typeof r0.then === "function") {
        let bufTimer = setTimeout(() => { if (vigente() && buf) buf.hidden = false; }, 180);
        r0.then(res => {
          clearTimeout(bufTimer);
          if (!vigente()) return;
          if (buf) buf.hidden = true;
          if (res) { aplicarSrcResp(res); return; }
          api("video_src", id, false).then(aplicarSrcResp)
            .catch(e => mostrarError(String((e && e.message) || e)));
        }).catch(() => {
          clearTimeout(bufTimer);
          if (!vigente()) return;
          if (buf) buf.hidden = true;
          api("video_src", id, false).then(aplicarSrcResp)
            .catch(e => mostrarError(String((e && e.message) || e)));
        });
        return;
      }
      aplicarSrcResp(r0);
      return;
    }
    api("video_src", id, !!forzar).then(aplicarSrcResp)
      .catch(e => mostrarError(String((e && e.message) || e)));
  };
  /* Transcodificación bajo demanda: progreso visible y máximo 2 ciclos por
     sesión (si el resultado siguiera fallando, error honesto en vez de
     reintentar en bucle). El backend deduplica: un proceso ffmpeg por
     (archivo, versión) y publica el caché solo al terminar. */
  const preparar = () => {
    if (!vigente() || s.intentando) return;
    if (s.ciclos >= 2) {
      mostrarError("El vídeo no se pudo preparar para la reproducción. "
        + "Puedes usar «Abrir» para reproducirlo externamente.");
      return;
    }
    s.ciclos += 1;
    s.intentando = true;
    mostrarPrep("Preparando el vídeo…", 0);
    const sondear = () => {
      if (!vigente()) return;
      if (++s.sondeos > 750) {  // techo ~10 min a 800 ms: nunca hay sondeo infinito
        s.intentando = false;
        mostrarError("La conversión del vídeo está tardando demasiado. "
          + "Puedes usar «Abrir» para reproducirlo externamente.");
        return;
      }
      api("video_estado_transcod", id).then(r => {
        if (!vigente()) return;
        if (r && r.estado === "listo") { s.intentando = false; if (prep) prep.hidden = true; pedirSrc(s.falloNativo); return; }
        if (r && r.estado === "error") { s.intentando = false; mostrarError(r.mensaje || "No se pudo preparar el vídeo."); return; }
        const pct = r && r.progreso != null ? r.progreso : null;
        mostrarPrep(pct != null ? `Preparando el vídeo… ${pct}%` : "Preparando el vídeo…", pct);
        s.timerPrep = setTimeout(sondear, 800);
      }).catch(() => { if (vigente()) s.timerPrep = setTimeout(sondear, 1500); });
    };
    api("video_preparar", id).then(r => {
      if (!vigente()) return;
      if (!r || r.ok === false) { s.intentando = false; mostrarError((r && r.mensaje) || "No se pudo preparar el vídeo."); return; }
      if (r.estado === "listo") { s.intentando = false; if (prep) prep.hidden = true; pedirSrc(s.falloNativo); return; }
      if (r.estado === "error") { s.intentando = false; mostrarError(r.mensaje || "No se pudo preparar el vídeo."); return; }
      sondear();
    }).catch(e => { s.intentando = false; mostrarError(String((e && e.message) || e)); });
  };
  /* Carga diferida de hls.js (403 KB locales en vendor/): solo se inyecta la
     primera vez que un vídeo realmente necesita HLS, evitando parsearlo al arrancar. */
  const asegurarHlsJs = () => {
    if (window.Hls) return Promise.resolve(window.Hls);
    if (window._saturnHlsPromise) return window._saturnHlsPromise;
    window._saturnHlsPromise = new Promise(resolve => {
      try {
        const sc = document.createElement("script");
        sc.src = "vendor/hls.min.js";
        sc.async = true;
        sc.onload = () => resolve(window.Hls || null);
        sc.onerror = () => resolve(null);
        (document.head || document.body || document.documentElement).appendChild(sc);
      } catch (_) {
        resolve(null);
      }
    });
    return window._saturnHlsPromise;
  };
  /* HLS local (Fase 4.3): el backend genera segmentos con ffmpeg y hls.js
     (empaquetado en vendor/, cero red) los adjunta al <video>. Arranque en
     ~1-3 s en vez de esperar la transcodificación completa. Si el reproductor
     no está disponible o hay error fatal, respaldo a la transcodificación MP4
     (preparar). Un intento por sesión (hlsIntentado): sin bucles. */
  const conectarHls = (src, offsetSec = 0) => {
    if (!vigente()) return;
    if (!window.Hls) {
      asegurarHlsJs().then(H => {
        if (!vigente()) return;
        if (H && typeof H.isSupported === "function" && H.isSupported()) {
          conectarHls(src, offsetSec);
        } else {
          s.intentando = false;
          preparar();
        }
      });
      return;
    }
    const H = window.Hls;
    if (!H || typeof H.isSupported !== "function" || !H.isSupported()) {
      s.intentando = false;  // preparar() comprobaría intentando y no haría nada
      preparar();
      return;
    }
    if (s.hls) {
      try { s.hls.destroy(); } catch (_) {}
      s.hls = null;
    }
    s.hlsActivo = true;
    s.hlsOffset = Math.max(0, Number(offsetSec) || 0);
    s.intentando = true;
    const hls = new H({
      startPosition: 0,
      liveSyncDurationCount: 1,
      liveMaxLatencyDurationCount: 3,
      maxBufferLength: 12,
      backBufferLength: 60,
      enableWorker: true,
    });
    s.hls = hls;
    let reintentosHls = 0;
    hls.on(H.Events.ERROR, (_e, data) => {
      if (!data || !data.fatal || !vigente() || s.hls !== hls) return;
      if (reintentosHls < 2 && H.ErrorTypes) {
        reintentosHls += 1;
        if (data.type === H.ErrorTypes.MEDIA_ERROR) { hls.recoverMediaError(); return; }
        if (data.type === H.ErrorTypes.NETWORK_ERROR) { hls.startLoad(); return; }
      }
      try { hls.destroy(); } catch (_) {}
      s.hls = null;
      s.intentando = false;
      preparar();  // respaldo: transcodificación MP4
    });
    hls.on(H.Events.MANIFEST_PARSED, () => {
      if (!vigente() || s.hls !== hls) return;
      s.intentando = false;
      if (prep) prep.hidden = true;
      if (buf) buf.hidden = true;
      if (vel) video.playbackRate = Number(vel.value) || 1;
      actualizarTiempo();
      if (s.quierePlay || s.reanudar) {
        const reanudar = s.reanudar;
        s.quierePlay = s.reanudar = false;
        if (reanudar && s.posicion > s.hlsOffset) {
          try { video.currentTime = s.posicion - s.hlsOffset; } catch (_) {}
        }
        const p = video.play();
        if (p && p.catch) p.catch(() => {});
      }
    });
    if (H.Events.LEVEL_UPDATED) {
      hls.on(H.Events.LEVEL_UPDATED, () => { if (s.hls === hls) actualizarTiempo(); });
    }
    hls.loadSource(src);
    hls.attachMedia(video);
  };
  const iniciarHls = (inicioSec = 0) => {
    if (!vigente()) return;
    const objetivoSec = Math.max(0, Number(inicioSec) || 0);
    const prevPos = Math.max(Number(s.posicion) || 0, objetivoSec);
    const prevReanudar = !!(s.reanudar || s.quierePlay || s.usuarioReproduciendo);
    const caerAMp4 = () => {
      s.intentando = false;
      if (prevPos > 0) s.posicion = prevPos;
      if (prevReanudar) s.reanudar = true;
      preparar();
    };
    const esSalto = inicioSec > 0 || s.hlsActivo;
    if (!esSalto) {
      if (s.intentando) { caerAMp4(); return; }
      if (s.hlsIntentado) { caerAMp4(); return; }  // ya se intentó: directo a MP4
      s.hlsIntentado = true;
    }
    const token = ++s.seekToken;
    clearTimeout(s.timerHls);
    const objetivoMs = Math.round(objetivoSec * 1000);
    if (error) error.hidden = true;
    congelarFrame();
    if (esSalto) {
      if (s.hls) { try { s.hls.destroy(); } catch (_) {} s.hls = null; }
      s.hlsOffset = objetivoSec;
      s.posicion = 0;
      s.reanudar = false;
      s.sondeos = 0;
      if (buf) buf.hidden = false;
      if (s.duracion) seek.value = String(Math.min(1000, Math.round(1000 * objetivoMs / s.duracion)));
      tiempo.textContent = `${fmt(objetivoMs)} / ${fmt(s.duracion || null)}`;
    } else {
      mostrarPrep("Preparando el vídeo…", 0);
    }
    s.intentando = true;
    const vigenteSalto = () => vigente() && s.seekToken === token;
    const conectar = () => {
      api("video_hls_url", id, objetivoMs).then(u => {
        if (!vigenteSalto()) return;
        if (u && u.duracion_ms > 0) { s.duracionTotal = Number(u.duracion_ms); actualizarTiempo(); }
        if (u && u.ok && u.src) { conectarHls(u.src, objetivoSec); return; }
        caerAMp4();
      }).catch(() => { if (vigenteSalto()) caerAMp4(); });
    };
    const sondearHls = () => {
      if (!vigenteSalto()) return;
      if (++s.sondeos > 750) {  // mismo techo que el sondeo MP4: sin bucle infinito
        s.intentando = false;
        mostrarError("El vídeo está tardando demasiado en prepararse. "
          + "Puedes usar «Abrir» para reproducirlo externamente.");
        return;
      }
      api("video_hls_estado", id).then(r => {
        if (!vigenteSalto()) return;
        if (r && r.duracion_ms > 0) { s.duracionTotal = Number(r.duracion_ms); }
        if (r && (r.estado === "streaming" || r.estado === "listo")
            && (r.inicio_ms == null || Number(r.inicio_ms) === objetivoMs)) {
          conectar();
          return;
        }
        if (r && r.estado === "error") { caerAMp4(); return; }
        const pct = r && r.progreso != null ? r.progreso : null;
        mostrarPrep(esSalto ? `Saltando a ${fmt(objetivoMs)}…`
          : (pct != null ? `Preparando el vídeo… ${pct}%` : "Preparando el vídeo…"), pct);
        s.timerHls = setTimeout(sondearHls, s.sondeos < 30 ? 75 : 150);
      }).catch(() => { if (vigenteSalto()) s.timerHls = setTimeout(sondearHls, 400); });
    };
    api("video_hls_preparar", id, objetivoSec).then(r => {
      if (!vigenteSalto()) return;
      if (r && r.duracion_ms > 0) { s.duracionTotal = Number(r.duracion_ms); }
      if (!r || r.ok === false) { caerAMp4(); return; }
      if (r.estado === "streaming" || r.estado === "listo") { conectar(); return; }
      if (r.estado === "error") { caerAMp4(); return; }
      sondearHls();
    }).catch(() => { if (vigenteSalto()) caerAMp4(); });
  };
  /* Salto libre a cualquier minuto/segundo exacto: si ya está dentro del tramo
     HLS generado, busca en 0 ms; si cae fuera (p. ej. saltar al minuto 5 de un
     vídeo de 1.8 GB), relanza ffmpeg con -ss instantáneo desde ese punto. */
  const irATiempo = (objetivoSec, conservarPlay = null) => {
    if (!vigente() || !s.duracion) return;
    const maxSec = Math.max(0, s.duracion / 1000 - 0.25);
    const t = Math.min(Math.max(Number(objetivoSec) || 0, 0), maxSec);
    if (s.streamActivo) {
      const seguir = conservarPlay != null ? !!conservarPlay : (s.usuarioReproduciendo || !video.paused);
      if (conservarPlay != null) s.usuarioReproduciendo = !!conservarPlay;
      // Si el segundo pedido ya está en el buffer de MediaSource -> salto en 0 ms
      try {
        for (let i = 0; i < video.buffered.length; i++) {
          const bIni = s.streamOffset + video.buffered.start(i);
          const bFin = s.streamOffset + video.buffered.end(i);
          if (t >= bIni && t <= bFin - 0.15) {
            video.currentTime = Math.max(0, t - s.streamOffset);
            if (!seguir) video.pause();
            else if (video.paused) {
              const p = video.play();
              if (p && p.catch) p.catch(() => {});
            }
            actualizarTiempo();
            pintar();
            return;
          }
        }
      } catch (_) {}
      iniciarStreamInterno(t, seguir);
      return;
    }
    if (!s.hlsActivo) {
      try { video.currentTime = t; } catch (_) {}
      actualizarTiempo();
      return;
    }
    const vd = (isFinite(video.duration) && video.duration > 0) ? video.duration : 0;
    const dentro = vd > 0 && t >= s.hlsOffset && t <= s.hlsOffset + Math.max(0, vd - 0.35);
    if (dentro && !s.intentando) {
      try { video.currentTime = t - s.hlsOffset; } catch (_) {}
      actualizarTiempo();
      return;
    }
    const seguir = conservarPlay != null ? !!conservarPlay : (s.usuarioReproduciendo || !video.paused || s.quierePlay);
    s.usuarioReproduciendo = seguir;
    s.quierePlay = seguir;
    iniciarHls(t);
  };
  /* Detección de fallo silencioso de pista de vídeo (p. ej. HEVC en WebView2 donde
     el audio AAC se decodifica y NO dispara error 3/4, pero videoWidth===0 o 0 fotogramas
     decodificados -> pantalla negra). Pasa automáticamente a HLS por GPU. */
  const detectarSinImagen = () => {
    if (!vigente() || s.hlsActivo || s.streamActivo || s.intentando || s.ciclos >= 2) return false;
    if (typeof video.videoWidth !== "number" || typeof video.videoHeight !== "number") return false;
    if (video.videoWidth === 0 || video.videoHeight === 0) {
      s.falloNativo = true;
      s.posicion = video.currentTime || 0;
      s.reanudar = !video.paused || s.quierePlay;
      try { video.pause(); } catch (_) {}
      iniciarStreamInterno(s.posicion, s.reanudar);
      return true;
    }
    return false;
  };
  video.addEventListener('loadedmetadata', () => {
    if (!vigente()) return;
    clearTimeout(s.timerNativoWatch);
    if (detectarSinImagen()) return;
    actualizarTiempo();
    /* conservar intención de reproducir y posición durante la preparación:
       si el usuario pulsó play (o iba reproduciendo cuando falló el códec),
       se reanuda solo cuando la fuente ya está lista */
    if (s.reanudar || s.quierePlay) {
      const reanudar = s.reanudar;
      s.reanudar = s.quierePlay = false;
      if (reanudar && s.posicion > 0 && s.posicion < (video.duration || 0)) {
        try { video.currentTime = s.posicion; } catch (_) {}
      }
      const p = video.play();
      if (p && p.catch) p.catch(() => {});
    }
  });
  video.addEventListener('loadeddata', () => {
    if (!vigente()) return;
    clearTimeout(s.timerNativoWatch);
    if (detectarSinImagen()) return;
    if (error) error.hidden = true;
    soltarFreeze();
  });
  video.addEventListener('durationchange', actualizarTiempo);
  video.addEventListener('timeupdate', () => {
    if (!vigente()) return;
    if (!s.hlsActivo && !s.streamActivo && !s.intentando && s.ciclos < 2 && s.modoNativo === "probar_nativo"
        && !video.paused && video.currentTime >= 0.65
        && typeof video.getVideoPlaybackQuality === "function") {
      const qv = video.getVideoPlaybackQuality();
      if (qv && Number(qv.totalVideoFrames) === 0) {
        s.falloNativo = true;
        s.posicion = video.currentTime || 0;
        s.reanudar = true;
        try { video.pause(); } catch (_) {}
        iniciarStreamInterno(s.posicion, true);
        return;
      }
    }
    actualizarTiempo();
  });
  video.addEventListener('play', () => { if (vigente()) { s.usuarioReproduciendo = true; pintar(); } });
  video.addEventListener('playing', () => {
    if (!vigente()) return;
    s.usuarioReproduciendo = true;
    s.quierePlay = false;
    soltarFreeze();
    pintar();
  });
  video.addEventListener('canplay', () => {
    if (!vigente()) return;
    if (s.streamActivo && s.usuarioReproduciendo && video.paused) {
      const p = video.play();
      if (p && p.catch) p.catch(() => {});
    }
  });
  video.addEventListener('pause', () => {
    if (!vigente()) return;
    // No borrar la intención del usuario si la pausa vino de un cambio interno de src/seek
    if (!s.intentando) s.usuarioReproduciendo = false;
    pintar();
  });
  video.addEventListener('ended', () => { if (vigente()) { s.usuarioReproduciendo = false; pintar(); } });
  /* errores del elemento: 2 = red (la conversión NO lo arregla: el mismo
     servidor serviría la caché), 3 = decodificador, 4 = formato no
     reproducible (estos dos sí: transcodificar si aún no se intentó; si ya
     se intentó, error honesto). El abortado (1) es propio de liberar el src. */
  video.addEventListener('error', () => {
    clearTimeout(s.timerNativoWatch);
    const code = video.error && video.error.code;
    if (code === 2) {
      mostrarError("No se pudo acceder al vídeo (se cortó la conexión local). "
        + "Vuelve a abrirlo para reintentar.");
      return;
    }
    if (code !== 3 && code !== 4) return;
    // Durante un cambio de flujo del motor interno o salto HLS en curso, NO mostrar
    // el cartel superior molesto: el propio gestor ya está recuperando o conmutando.
    if (s.streamActivo) {
      s.streamFallos += 1;
      s.streamActivo = false;
      s.intentando = false;
      if (s.streamAbort) { try { s.streamAbort.abort(); } catch (_) {} s.streamAbort = null; }
      if (error) error.hidden = true;
      iniciarHls(tiempoRealSeg());
      return;
    }
    if (s.intentando) return;
    if (s.ciclos < 2) {
      s.falloNativo = true;
      s.posicion = video.currentTime || 0;
      s.reanudar = !video.paused;
      if (error) error.hidden = true;
      iniciarStreamInterno(s.posicion, s.reanudar);
      return;
    }
    soltarFreeze();
    mostrarError("El navegador no pudo decodificar este vídeo. "
      + "Puedes usar «Abrir» para reproducirlo externamente.");
  });
  const alternar = () => {
    if (!vigente()) return;
    if (!video.currentSrc && !video.getAttribute("src")) {
      /* todavía no hay fuente (pidiéndola o transcodificando): encolar la
         intención en vez de perderla */
      s.quierePlay = true;
      return;
    }
    if (video.ended) { video.currentTime = 0; s.posicion = 0; }
    if (video.paused) {
      s.usuarioReproduciendo = true;
      const p = video.play();
      if (p && p.catch) p.catch(e => {
        /* play() rechazado por códec no soportado: misma vía que el evento
           error → forzar la conversión */
        if (e && e.name === "NotSupportedError" && !s.intentando && s.ciclos < 2) {
          s.falloNativo = true;
          s.posicion = video.currentTime || 0;
          s.reanudar = true;
          iniciarStreamInterno(s.posicion, true);
        }
      });
    } else {
      s.usuarioReproduciendo = false;
      video.pause();
    }
  };
  vp._nativoToggle = alternar;
  vp._nativoMute = () => { S.muteado = !S.muteado; video.muted = S.muteado; pintar(); };
  vp._tiempoRealMs = () => Math.round(tiempoRealSeg() * 1000);
  vp._nativoSeek = (ms, autoPlay = true) => {
    if (!autoPlay) { try { video.pause(); } catch (_) {} }
    irATiempo((Number(ms) || 0) / 1000, autoPlay);
  };
  /* salto ±segundos (Fase 4.4, teclas J/L); las flechas siguen navegando */
  vp._nativoSaltar = seg => {
    if (!vigente() || !s.duracion) return;
    irATiempo(tiempoRealSeg() + seg);
  };
  const alternarFullscreenVideo = () => {
    const visorEl = document.getElementById("visor");
    const fsEl = document.fullscreenElement || document.webkitFullscreenElement || null;
    if (fsEl) {
      if (document.exitFullscreen) document.exitFullscreen().catch(() => {});
      else if (document.webkitExitFullscreen) document.webkitExitFullscreen();
      return;
    }
    if (video && video.webkitDisplayingFullscreen && typeof video.webkitExitFullscreen === "function") {
      try { video.webkitExitFullscreen(); } catch (_) {}
      return;
    }
    if (visorEl && visorEl.classList.contains("mob-video-fs")) {
      visorEl.classList.remove("mob-video-fs");
      return;
    }
    const esIOS = typeof navigator !== "undefined" && (/iPhone|iPad|iPod/i.test(navigator.userAgent || "") || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1));
    const intentarIOS = () => {
      if (!video || typeof video.webkitEnterFullscreen !== "function") return false;
      try {
        if (video.readyState >= 1) {
          video.webkitEnterFullscreen();
          return true;
        }
        const alListo = () => {
          try { video.webkitEnterFullscreen(); } catch (_) {}
        };
        video.addEventListener("loadedmetadata", alListo, { once: true });
        video.addEventListener("loadeddata", alListo, { once: true });
        const pr = video.play();
        if (pr && pr.catch) pr.catch(() => {});
        return true;
      } catch (_) {
        return false;
      }
    };
    if (esIOS && intentarIOS()) return;
    const req = vp.requestFullscreen || vp.webkitRequestFullscreen;
    if (typeof req === "function") {
      try {
        const res = req.call(vp);
        if (res && typeof res.catch === "function") {
          res.catch(() => {
            if (!intentarIOS() && visorEl) visorEl.classList.toggle("mob-video-fs");
          });
        }
        return;
      } catch (_) {}
    }
    if (intentarIOS()) return;
    if (video && typeof video.requestFullscreen === "function") {
      video.requestFullscreen().catch(() => {
        if (visorEl) visorEl.classList.toggle("mob-video-fs");
      });
      return;
    }
    if (visorEl) visorEl.classList.toggle("mob-video-fs");
  };
  vp._nativoFullscreen = alternarFullscreenVideo;
  video.addEventListener('click', alternar);
  vp.addEventListener('click', e => {
    const b = e.target.closest('[data-vp]');
    if (!b) return;
    e.stopPropagation();
    if (b.dataset.vp === 'toggle') alternar();
    else if (b.dataset.vp === 'mute') { vp._nativoMute(); }
    else if (b.dataset.vp === 'fs') { alternarFullscreenVideo(); }
  });
  volumen.addEventListener('input', () => {
    S.volumen = Number(volumen.value) / 100;
    video.volume = S.volumen;
    if (S.volumen > 0 && S.muteado) { S.muteado = false; video.muted = false; }
    pintar();
  });
  /* indicador de buffering (Fase 4.4): visible mientras el reproductor
     espera datos; se oculta al reanudar o al haber segmento suficiente */
  if (buf) {
    video.addEventListener('waiting', () => { if (vigente()) buf.hidden = false; });
    video.addEventListener('playing', () => { if (vigente()) buf.hidden = true; });
    video.addEventListener('canplay', () => { if (vigente()) buf.hidden = true; });
  }
  if (vel) vel.addEventListener('change', () => {
    video.playbackRate = Number(vel.value) || 1;
  });
  const soltarDrag = () => { delete seek.dataset.drag; };
  seek.addEventListener('pointerdown', () => { seek.dataset.drag = '1'; });
  seek.addEventListener('pointerup', soltarDrag);
  seek.addEventListener('pointercancel', soltarDrag);
  if (typeof window !== 'undefined' && window.addEventListener) {
    window.addEventListener('pointerup', soltarDrag);
    s.limpiarWin = () => window.removeEventListener('pointerup', soltarDrag);
  }
  /* Vista previa en vivo del minuto/segundo exacto mientras arrastras la barra;
     el salto real se hace limpio una sola vez al soltar/hacer clic (`change`)
     para que el vídeo nunca se sacuda ni dispare múltiples reconexiones al arrastrar. */
  seek.addEventListener('input', () => {
    if (!vigente() || !s.duracion) return;
    const ms = Math.round(Number(seek.value) * s.duracion / 1000);
    tiempo.textContent = `${fmt(ms)} / ${fmt(s.duracion)}`;
  });
  seek.addEventListener('change', () => {
    soltarDrag();
    if (!vigente() || !s.duracion) return;
    irATiempo(Number(seek.value) * s.duracion / 1000000);
  });
  video.volume = S.volumen;
  video.muted = S.muteado;
  /* B01 (§8.2): si el vídeo se renderizó TAPADO (medioVisor le puso la clase
     blur18), carga perezosa — la fuente NO se pide hasta un «Mostrar» explícito:
     _visorBlurRevelarEnDom (app.js) quita la clase y llama a vp._blurRevelar(). */
  const _vpB18Tapado = !!(video.classList && video.classList.contains("blur18"));
  if (_vpB18Tapado) {
    try { video.preload = "none"; } catch (_) {}
    vp._blurRevelar = () => {
      try { video.preload = "metadata"; } catch (_) {}
      pedirSrc();   // primera carga de la fuente, solo tras el «Mostrar» explícito
    };
  } else {
    pedirSrc();
  }
  pintar();
}

function _cablearCarasVideo(root, it, carasRaw) {
  const vp = root && root.querySelector(".vp");
  const video = vp && vp.querySelector("video");
  const ov = vp && vp.querySelector("#vpFacesOv");
  if (!vp || !video || !ov) return;
  const _filtrarConCaja = lista => (lista || []).filter(
    c => Array.isArray(c.bbox) && c.bbox.length === 4
      && (c.bbox[2] - c.bbox[0]) > 2 && (c.bbox[3] - c.bbox[1]) > 2
  );
  let carasTodas = _filtrarConCaja(carasRaw);
  let caras = carasTodas.filter(c => c.state !== "rejected");
  const fmtTs = ms => (ms == null || ms < 0) ? "" :
    `${Math.floor(ms / 60000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}`;
  let foco = null; // {ms, pid, lid, puestoEn}

  const dimsBbox = (dispW, dispH) => {
    // Los bboxes faciales se detectan sobre el fotograma ORIGINAL de OpenCV
    // (p. ej. 2160x3840 en 4K vertical), NO sobre el flujo escalado a 1080p.
    // Si la tabla files guardó dimensiones sin rotar, alinear orientación con dispW/dispH.
    const ow = Number(it.ancho) || 0;
    const oh = Number(it.alto) || 0;
    if (ow > 0 && oh > 0) {
      if (dispW > 0 && dispH > 0 && ((dispW > dispH) !== (ow > oh))) {
        return {bw: oh, bh: ow};
      }
      return {bw: ow, bh: oh};
    }
    return {bw: dispW, bh: dispH};
  };

  const posicionarOv = () => {
    const dispW = video.videoWidth || Number(it.ancho) || 0;
    const dispH = video.videoHeight || Number(it.alto) || 0;
    const cw = video.clientWidth || vp.clientWidth || 0;
    const ch = video.clientHeight || vp.clientHeight || 0;
    if (!dispW || !dispH || !cw || !ch) return null;
    const scale = Math.min(cw / dispW, ch / dispH);
    const rw = dispW * scale;
    const rh = dispH * scale;
    const ox = (video.offsetLeft || 0) + (cw - rw) / 2;
    const oy = (video.offsetTop || 0) + (ch - rh) / 2;
    ov.style.left = `${ox.toFixed(1)}px`;
    ov.style.top = `${oy.toFixed(1)}px`;
    ov.style.width = `${rw.toFixed(1)}px`;
    ov.style.height = `${rh.toFixed(1)}px`;
    const {bw, bh} = dimsBbox(dispW, dispH);
    return {bw, bh};
  };

  const pintar = () => {
    if (!S.visorMostrarCaras || !carasTodas.length) {
      ov.innerHTML = "";
      return;
    }
    const tActualMs = vp._tiempoRealMs ? vp._tiempoRealMs() : Math.round((video.currentTime || 0) * 1000);
    // Si el usuario ya avanzó/retrocedió lejos del minuto enfocado tras asentarse el seek, soltar el foco fijo
    if (foco && (Date.now() - foco.puestoEn) > 1800 && Math.abs(tActualMs - foco.ms) > 2500) {
      foco = null;
      $$("#visor .vfr-ts.activa").forEach(b => b.classList.remove("activa"));
    }
    let visibles = [];
    if (foco) {
      const esFoco = c => {
        if (foco.lid != null && Number(c.link_id) === foco.lid) return true;
        if (foco.pid != null && Number(c.persona_id) === foco.pid && Math.abs(Number(c.time_ms) - foco.ms) <= 800) return true;
        return false;
      };
      // Al enfocar un minuto concreto, buscar en `carasTodas` (incluye sin asignar y rechazadas)
      // para mostrar siempre el recuadro azul sobre a quién detectó en ese fotograma.
      const enFoco = carasTodas.filter(esFoco);
      const lidsFoco = new Set(enFoco.map(c => Number(c.link_id)));
      const acompanantes = caras.filter(
        c => !lidsFoco.has(Number(c.link_id)) && c.time_ms >= 0 && Math.abs(Number(c.time_ms) - foco.ms) <= 800
      );
      visibles = enFoco.map(c => ({c, azul: true})).concat(acompanantes.map(c => ({c, azul: false})));
      // Respaldo: si por redondeo no coincidió el ms exacto, buscar la detección más cercana
      if (!visibles.some(v => v.azul) && foco.pid != null) {
        let mejor = null, mejorD = Infinity;
        for (const c of caras) {
          if (Number(c.persona_id) !== foco.pid) continue;
          const dist = Math.abs(Number(c.time_ms) - foco.ms);
          if (dist < mejorD) { mejorD = dist; mejor = c; }
        }
        if (mejor) visibles.push({c: mejor, azul: true});
      }
    } else {
      const pidAbierta = (S.vista === "personas" && S.pers.abierta) ? Number(S.pers.abierta.id) : null;
      visibles = caras
        .filter(c => c.time_ms >= 0 && Math.abs(Number(c.time_ms) - tActualMs) <= 1200)
        .map(c => ({c, azul: pidAbierta != null && Number(c.persona_id) === pidAbierta}));
    }
    const dims = posicionarOv();
    if (!dims || !visibles.length) {
      ov.innerHTML = "";
      return;
    }
    ov.innerHTML = visibles.map(({c, azul}) => {
      const [x1, y1, x2, y2] = c.bbox;
      const left = Math.max(0, Math.min(100, (x1 / dims.bw) * 100));
      const top = Math.max(0, Math.min(100, (y1 / dims.bh) * 100));
      const w = Math.max(2, Math.min(100 - left, ((x2 - x1) / dims.bw) * 100));
      const h = Math.max(2, Math.min(100 - top, ((y2 - y1) / dims.bh) * 100));
      const tagArriba = (top + h) > 84;
      const nom = c.persona || (c.state === "rejected" ? "Rechazado" : "Sin asignar");
      const tStr = fmtTs(c.time_ms);
      const etiqueta = azul && tStr ? `${nom} · ${tStr}` : nom;
      return `<div class="vp-face-box${azul ? " azul" : ""}${tagArriba ? " tag-top" : ""}" ` +
        `style="left:${left.toFixed(2)}%;top:${top.toFixed(2)}%;width:${w.toFixed(2)}%;height:${h.toFixed(2)}%">` +
        `<span class="vp-face-tag">${esc(etiqueta)}</span></div>`;
    }).join("");
  };

  vp._pintarCarasVideo = pintar;
  vp._actualizarCarasVideo = nuevas => {
    carasTodas = _filtrarConCaja(nuevas);
    caras = carasTodas.filter(c => c.state !== "rejected");
    pintar();
  };
  vp._enfocarCara = (ms, pid, lid) => {
    foco = {
      ms: Number(ms) || 0,
      pid: (pid != null && pid !== "" && !isNaN(Number(pid))) ? Number(pid) : null,
      lid: (lid != null && lid !== "" && !isNaN(Number(lid))) ? Number(lid) : null,
      puestoEn: Date.now(),
    };
    pintar();
  };

  const onEvt = () => pintar();
  video.addEventListener("loadedmetadata", onEvt);
  video.addEventListener("seeked", onEvt);
  video.addEventListener("timeupdate", onEvt);
  video.addEventListener("resize", onEvt);
  const onWinResize = () => pintar();
  window.addEventListener("resize", onWinResize);
  document.addEventListener("fullscreenchange", onWinResize);
  let ro = null;
  if (typeof ResizeObserver === "function") {
    ro = new ResizeObserver(() => pintar());
    ro.observe(vp);
  }
  if (sesionVideo) {
    sesionVideo.limpiarCaras = () => {
      window.removeEventListener("resize", onWinResize);
      document.removeEventListener("fullscreenchange", onWinResize);
      if (ro) { try { ro.disconnect(); } catch (_) {} ro = null; }
    };
  }
}

