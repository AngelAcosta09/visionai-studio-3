"use strict";
/* ============================================================================
   VisionAI Studio 3 — Virtualización bidireccional por bloques (web/js/virtual_chunks.js)
   - Descarga automáticamente del DOM (y libera texturas/peticiones pendientes)
     los bloques lejos del viewport, tanto en columnas masonry (.mcol-chunk)
     como en cuadrículas uniformes (.vgrid-chunk: Personas, Carpetas).
   - En cuadrículas uniformes (.vgrid-chunk) calcula el tamaño de cada bloque
     como múltiplo exacto del número actual de columnas (cols * 6) y reagrupa
     automáticamente al cambiar el tamaño de miniaturas o redimensionar -> CERO huecos.
   - Hiberna pestañas inactivas (incluidas imágenes de Duplicados vía data-hib-src).
   - Calcula el orden visual real (izquierda→derecha, arriba→abajo) para ←/→ del visor.
   ==========================================================================*/

(function (global) {
  const CHUNK_SIZE = 24;
  const VGRID_FILAS_POR_CHUNK = 6;
  const VGRID_GAP = 14;
  const MARGEN_MONTAR = 3400;     // monta bloques que entran a ±3400 px del viewport
  const MARGEN_DESMONTAR = 5600;  // descarga bloques que salen más allá de ±5600 px (histéresis)
  const MCOL_GAP_V = 10;

  let _seq = 1;
  const _metaPorCid = new Map();
  const _vgridConfig = new Map(); // gridId -> {cols, gridClase, renderItem}
  let _barridoTimer = 0;
  let _barridoRaf = 0;
  let _roVgrid = null;
  const _vgridObservados = new WeakSet();

  let _roVgridRaf = 0;
  const _roVgridPend = new Set();

  function _asegurarRoVgrid() {
    if (_roVgrid || typeof ResizeObserver !== "function") return _roVgrid;
    _roVgrid = new ResizeObserver(entries => {
      for (let i = 0; i < entries.length; i++) {
        const w = entries[i].target;
        if (w && w.isConnected && w.offsetParent !== null) {
          _roVgridPend.add(w);
        }
      }
      if (!_roVgridRaf && _roVgridPend.size) {
        const sched = typeof requestAnimationFrame === "function" ? requestAnimationFrame : (fn => setTimeout(fn, 16));
        _roVgridRaf = sched(() => {
          _roVgridRaf = 0;
          const lista = Array.from(_roVgridPend);
          _roVgridPend.clear();
          for (let i = 0; i < lista.length; i++) {
            if (lista[i] && lista[i].isConnected && lista[i].offsetParent !== null) {
              _reagruparUnVgrid(lista[i]);
            }
          }
        });
      }
    });
    return _roVgrid;
  }

  function observarVgrids(raiz = document) {
    if (!raiz || !raiz.querySelectorAll) return;
    const ro = _asegurarRoVgrid();
    const wraps = raiz.querySelectorAll(".vgrid-wrap[data-vgrid]");
    for (let i = 0; i < wraps.length; i++) {
      const w = wraps[i];
      if (ro && !_vgridObservados.has(w)) {
        _vgridObservados.add(w);
        ro.observe(w);
      }
      if (w.offsetParent !== null) _reagruparUnVgrid(w);
    }
  }

  function _invArItem(it) {
    if (typeof global.S === "object" && global.S && global.S.gridPerfecto) return 1.0;
    if (it && it.ancho > 0 && it.alto > 0) return Math.max(0.35, Math.min(2.6, it.alto / it.ancho));
    return (it && it.video) ? (9 / 16) : (3 / 4);
  }

  function _colsParaVgrid(anchoRef = 0, gridId = "") {
    let W = Number(anchoRef) || 0;
    if (!W) {
      const mid = document.getElementById("mid");
      if (mid && mid.clientWidth) W = Math.max(240, mid.clientWidth - (global.SaturnMobile && global.SaturnMobile.esMovil() ? 24 : 48));
    }
    if (!W) W = 1040;
    if (global.SaturnMobile && global.SaturnMobile.esMovil()) {
      if (String(gridId) === "personas-grid") return W >= 320 ? 3 : 2;
      return Math.max(2, Math.floor((W + 10) / 168));
    }
    const thumbW = Math.max(90, Number((global.S && global.S.tamThumb) || 220));
    return Math.max(1, Math.floor((W + VGRID_GAP) / (thumbW + VGRID_GAP)));
  }

  function _estimarAltura(meta) {
    if (meta.tipo === "vgrid") {
      const n = (meta.items || []).length;
      const cols = Math.max(1, meta.vcols || _colsParaVgrid(meta.colW));
      const thumbW = Math.max(90, Number((global.S && global.S.tamThumb) || 220));
      const rowH = Math.round(thumbW + 104);
      return Math.max(120, Math.ceil(n / cols) * rowH);
    }
    const colW = meta.colW || 220;
    let h = 0;
    const arr = meta.items || [];
    for (let i = 0; i < arr.length; i++) {
      h += colW * _invArItem(arr[i]);
      if (i > 0) h += MCOL_GAP_V;
    }
    return Math.max(24, Math.round(h));
  }

  function registrarChunk(gridId, items, renderItem, colW, tipo = "mcol", extra = null) {
    const cid = `c${_seq++}`;
    _metaPorCid.set(cid, Object.assign({
      cid,
      tipo,
      gridId: String(gridId || ""),
      items: items.slice(),
      renderItem,
      mounted: true,
      lastH: 0,
      colW: colW || 220,
    }, extra || {}));
    return cid;
  }

  function crearHtmlColumna(gridId, items, renderItem, colW) {
    if (!items || !items.length) return "";
    const rk = _envolverSkel(renderItem); // F11: skeleton por celda hasta cargar
    const bloques = [];
    for (let i = 0; i < items.length; i += CHUNK_SIZE) {
      const trozo = items.slice(i, i + CHUNK_SIZE);
      const cid = registrarChunk(gridId, trozo, rk, colW, "mcol");
      bloques.push(
        `<div class="mcol-chunk" data-cid="${cid}" data-mounted="1">` +
        trozo.map(rk).join("") +
        `</div>`
      );
    }
    return bloques.join("");
  }

  function anexarChunkEnColumna(colEl, gridId, items, renderItem, colW, rootThumb) {
    if (!colEl || !items || !items.length) return;
    const rk = _envolverSkel(renderItem); // F11
    for (let i = 0; i < items.length; i += CHUNK_SIZE) {
      const trozo = items.slice(i, i + CHUNK_SIZE);
      const cid = registrarChunk(gridId, trozo, rk, colW, "mcol");
      const div = document.createElement("div");
      div.className = "mcol-chunk";
      div.dataset.cid = cid;
      div.dataset.mounted = "1";
      div.innerHTML = trozo.map(rk).join("");
      colEl.appendChild(div);
      resolverCargando(div);
      if (typeof global.S === "object" && global.S && !global.S.thumbsBase && rootThumb && typeof global.observarThumbs === "function") {
        global.observarThumbs(div, rootThumb);
      }
    }
  }

  function crearHtmlGridUniforme(gridId, items, renderItem, _chunkHint = 36, gridClase = "grid-cards", anchoRef = 0) {
    limpiarGrid(gridId);
    if (!items || !items.length) return "";
    const rk = _envolverSkel(renderItem); // F11
    const cols = _colsParaVgrid(anchoRef, gridId);
    const tam = Math.max(cols * VGRID_FILAS_POR_CHUNK, cols * 2);
    _vgridConfig.set(String(gridId), {cols, gridClase, renderItem: rk});
    const bloques = [];
    for (let i = 0; i < items.length; i += tam) {
      const trozo = items.slice(i, i + tam);
      const cid = registrarChunk(gridId, trozo, rk, anchoRef || 960, "vgrid", {vcols: cols, gridClase});
      if (i === 0) {
        // First chunk: mount immediately (covers viewport on paint).
        bloques.push(
          `<div class="vgrid-chunk ${gridClase}" data-cid="${cid}" data-mounted="1">` +
          trozo.map(rk).join("") +
          `</div>`
        );
      } else {
        // Subsequent chunks: lazy mount with estimated height.
        // actualizarVista(..., true) (called by renderers) will mount visible ones.
        const meta = _metaPorCid.get(cid);
        const h = meta ? _estimarAltura(meta) : 120;
        if (meta) {
          meta.mounted = false;
          meta.lastH = h;
        }
        bloques.push(
          `<div class="vgrid-chunk ${gridClase}" data-cid="${cid}" data-mounted="0" style="height:${h}px"></div>`
        );
      }
    }
    return `<div class="vgrid-wrap" data-vgrid="${gridId}" data-vcols="${cols}" data-vclase="${gridClase}" style="--vgrid-cols:${cols}">${bloques.join("")}</div>`;
  }

  function _reconstruirVgridWrap(wrapEl, gridId, todosItems, renderItem, gridClase, rootThumb) {
    renderItem = _envolverSkel(renderItem); // F11 (idempotente)
    const cols = _colsParaVgrid(wrapEl.clientWidth || 0, gridId);
    const tam = Math.max(cols * VGRID_FILAS_POR_CHUNK, cols * 2);
    limpiarGrid(gridId);
    _vgridConfig.set(String(gridId), {cols, gridClase, renderItem});
    wrapEl.dataset.vcols = String(cols);
    wrapEl.style.setProperty("--vgrid-cols", String(cols));
    const bloques = [];
    for (let i = 0; i < todosItems.length; i += tam) {
      const trozo = todosItems.slice(i, i + tam);
      const cid = registrarChunk(gridId, trozo, renderItem, wrapEl.clientWidth || 960, "vgrid", {vcols: cols, gridClase});
      if (i === 0) {
        bloques.push(
          `<div class="vgrid-chunk ${gridClase}" data-cid="${cid}" data-mounted="1">` +
          trozo.map(renderItem).join("") +
          `</div>`
        );
      } else {
        // Montaje perezoso: solo el 1er bloque se pinta; actualizarVista (al final)
        // monta los visibles segun el scroll. Evita parsear miles de tarjetas solo
        // para desmontarlas (picos al cambiar tamano de miniatura / columnas).
        const meta = _metaPorCid.get(cid);
        const h = meta ? _estimarAltura(meta) : 120;
        if (meta) { meta.mounted = false; meta.lastH = h; }
        bloques.push(
          `<div class="vgrid-chunk ${gridClase}" data-cid="${cid}" data-mounted="0" style="height:${h}px"></div>`
        );
      }
    }
    wrapEl.innerHTML = bloques.join("");
    actualizarVista(rootThumb || wrapEl.parentElement || wrapEl, true);
  }

  function _reagruparUnVgrid(w) {
    if (!w || w.offsetParent === null) return;
    const gid = w.dataset.vgrid;
    const cfg = _vgridConfig.get(gid);
    if (!cfg) return;
    const colsNuevas = _colsParaVgrid(w.clientWidth || 0, gid);
    const colsViejas = Number(w.dataset.vcols || cfg.cols || 0);
    w.style.setProperty("--vgrid-cols", String(colsNuevas));
    if (colsNuevas === colsViejas) return;
    const mid = document.getElementById("mid");
    let anclaIdx = 0;
    let estabaArriba = !mid || mid.scrollTop <= 20;
    const todos = [];
    const chunks = w.querySelectorAll(":scope > .vgrid-chunk[data-cid]");
    const mr = (mid && !estabaArriba) ? mid.getBoundingClientRect() : null;
    let anclaHallada = false;
    for (let j = 0; j < chunks.length; j++) {
      const chEl = chunks[j];
      const meta = _metaPorCid.get(chEl.dataset.cid);
      const lenAntes = todos.length;
      if (meta && meta.items) {
        if (mr && !anclaHallada) {
          const r = chEl.getBoundingClientRect();
          if (r.bottom >= mr.top) {
            anclaHallada = true;
            if (r.top >= mr.top) {
              estabaArriba = true;
            } else if (r.height > 0) {
              const frac = Math.max(0, Math.min(1, (mr.top - r.top) / r.height));
              anclaIdx = lenAntes + Math.floor(frac * meta.items.length);
            }
          }
        }
        for (let k = 0; k < meta.items.length; k++) todos.push(meta.items[k]);
      }
    }
    if (!todos.length) return;
    _reconstruirVgridWrap(w, gid, todos, cfg.renderItem, cfg.gridClase, w.closest(".vista") || w.parentElement);
    if (mid && !estabaArriba && anclaIdx > 0) {
      const tamNuevo = Math.max(colsNuevas * VGRID_FILAS_POR_CHUNK, colsNuevas * 2);
      const chIdx = Math.min(w.children.length - 1, Math.floor(anclaIdx / tamNuevo));
      const target = w.children[chIdx];
      if (target) {
        const mr2 = mid.getBoundingClientRect();
        const tr = target.getBoundingClientRect();
        const fracC = (anclaIdx - chIdx * tamNuevo) / Math.max(1, tamNuevo);
        mid.scrollTop = Math.max(0, mid.scrollTop + (tr.top - mr2.top) + Math.round(fracC * tr.height));
      }
    }
  }

  function anexarGridUniforme(wrapEl, gridId, items, renderItem, _chunkHint = 36, gridClase = "folder-grid", rootThumb = null) {
    if (!wrapEl || !items || !items.length) return;
    renderItem = _envolverSkel(renderItem); // F11 (idempotente)
    const cols = _colsParaVgrid(wrapEl.clientWidth || 0, gridId);
    const tam = Math.max(cols * VGRID_FILAS_POR_CHUNK, cols * 2);
    let cola = items.slice();
    // Rellenar primero el último bloque si quedó con una fila incompleta para evitar CUALQUIER hueco
    const ultimo = wrapEl.lastElementChild;
    if (ultimo && ultimo.classList && ultimo.classList.contains("vgrid-chunk")) {
      const metaUlt = _metaPorCid.get(ultimo.dataset.cid);
      if (metaUlt && metaUlt.items && (metaUlt.items.length % cols !== 0 || metaUlt.items.length < tam)) {
        const falta = Math.min(cola.length, Math.max(tam - metaUlt.items.length, (cols - (metaUlt.items.length % cols)) % cols));
        if (falta > 0) {
          const extra = cola.splice(0, falta);
          metaUlt.items = metaUlt.items.concat(extra);
          metaUlt.vcols = cols;
          if (metaUlt.mounted) {
            ultimo.insertAdjacentHTML("beforeend", extra.map(renderItem).join(""));
            if (typeof global.S === "object" && global.S && !global.S.thumbsBase && rootThumb && typeof global.observarThumbs === "function") {
              global.observarThumbs(ultimo, rootThumb);
            }
          } else {
            metaUlt.lastH = _estimarAltura(metaUlt);
            ultimo.style.height = `${metaUlt.lastH}px`;
          }
        }
      }
    }
    for (let i = 0; i < cola.length; i += tam) {
      const trozo = cola.slice(i, i + tam);
      const cid = registrarChunk(gridId, trozo, renderItem, wrapEl.clientWidth || 960, "vgrid", {vcols: cols, gridClase});
      const div = document.createElement("div");
      div.className = `vgrid-chunk ${gridClase}`;
      div.dataset.cid = cid;
      div.dataset.mounted = "1";
      div.innerHTML = trozo.map(renderItem).join("");
      wrapEl.appendChild(div);
      if (typeof global.S === "object" && global.S && !global.S.thumbsBase && rootThumb && typeof global.observarThumbs === "function") {
        global.observarThumbs(div, rootThumb);
      }
    }
    programarBarrido(rootThumb || wrapEl.parentElement || wrapEl);
  }

  function reagruparVgrids(raiz = document) {
    if (!raiz || !raiz.querySelectorAll) return;
    observarVgrids(raiz);
  }

  function _desmontar(el, meta, alturaMedida) {
    if (!el || !meta || !meta.mounted) return false;
    const h = (alturaMedida && alturaMedida > 0)
      ? Math.round(alturaMedida)
      : (el.offsetHeight || meta.lastH || _estimarAltura(meta));
    if (h > 0) {
      meta.lastH = h;
      el.style.height = `${h}px`;
    }
    const imgs = el.querySelectorAll("img");
    for (let i = 0; i < imgs.length; i++) {
      imgs[i].removeAttribute("src");
    }
    el.innerHTML = "";
    el.dataset.mounted = "0";
    meta.mounted = false;
    return true;
  }

  function _montar(el, meta, rootThumb) {
    if (!el || !meta || meta.mounted) return false;
    if (!meta.items || !meta.items.length) {
      el.remove();
      _metaPorCid.delete(meta.cid);
      return false;
    }
    el.innerHTML = meta.items.map(meta.renderItem).join("");
    el.style.height = "";
    el.dataset.mounted = "1";
    meta.mounted = true;
    if (typeof global.S === "object" && global.S && !global.S.thumbsBase && rootThumb && typeof global.observarThumbs === "function") {
      global.observarThumbs(el, rootThumb);
    }
    return true;
  }

  function limpiarGrid(gridIdOrEl) {
    const gid = typeof gridIdOrEl === "string"
      ? gridIdOrEl
      : (gridIdOrEl && gridIdOrEl.id ? gridIdOrEl.id : "");
    if (!gid) return;
    for (const [cid, meta] of _metaPorCid.entries()) {
      if (meta.gridId === gid) _metaPorCid.delete(cid);
    }
  }

  function limpiarContenedor(sec) {
    if (!sec || !sec.querySelectorAll) return;
    if (global.VisionAIScroll && typeof global.VisionAIScroll.limpiarContenedor === "function") {
      global.VisionAIScroll.limpiarContenedor(sec);
    }
    const chunks = sec.querySelectorAll(".mcol-chunk[data-cid], .vgrid-chunk[data-cid]");
    for (let i = 0; i < chunks.length; i++) {
      const cid = chunks[i].dataset.cid;
      if (cid) _metaPorCid.delete(cid);
    }
  }

  function _restaurarImgsHibernadas(sec) {
    if (!sec || !sec.querySelectorAll) return;
    const imgs = sec.querySelectorAll("img[data-hib-src]");
    for (let i = 0; i < imgs.length; i++) {
      const im = imgs[i];
      const src = im.dataset.hibSrc;
      delete im.dataset.hibSrc;
      if (src) im.src = src;
    }
  }

  function actualizarVista(sec, inmediato = false) {
    if (!sec || !sec.querySelectorAll) return;
    if (global.VisionAIScroll && typeof global.VisionAIScroll.actualizar === "function") {
      global.VisionAIScroll.actualizar(sec, inmediato);
    }
    observarVgrids(sec);
    _restaurarImgsHibernadas(sec);
    resolverCargando(sec); // F11: celdas restauradas cuya miniatura ya está en caché
    const mid = document.getElementById("mid");
    if (!mid) return;
    const chunks = sec.querySelectorAll(".mcol-chunk[data-cid], .vgrid-chunk[data-cid]");
    if (!chunks.length) return;
    const mr = mid.getBoundingClientRect();
    if (mr.height <= 0) return;
    const topMontar = mr.top - MARGEN_MONTAR;
    const botMontar = mr.bottom + MARGEN_MONTAR;
    const topDes = mr.top - MARGEN_DESMONTAR;
    const botDes = mr.bottom + MARGEN_DESMONTAR;

    // Fase 1: lectura de geometría en lote (evita layout thrashing intercalado)
    const acciones = [];
    for (let i = 0; i < chunks.length; i++) {
      const el = chunks[i];
      const meta = _metaPorCid.get(el.dataset.cid);
      if (!meta) continue;
      if (el.offsetParent === null) continue;
      const r = el.getBoundingClientRect();
      const minDesmontar = meta.tipo === "vgrid" ? 4 : 12;
      if (meta.mounted) {
        if (chunks.length > minDesmontar && (r.bottom < topDes || r.top > botDes)) {
          acciones.push([0, el, meta, r.height]);
        }
      } else {
        if (r.bottom >= topMontar && r.top <= botMontar) {
          acciones.push([1, el, meta, 0]);
        }
      }
    }
    if (!acciones.length) return;

    // Fase 2: mutaciones DOM agrupadas (cero lecturas de layout)
    for (let i = 0; i < acciones.length; i++) {
      const [tipo, el, meta, h] = acciones[i];
      if (tipo === 0) _desmontar(el, meta, h);
      else _montar(el, meta, sec);
    }
    if (inmediato) return;
  }

  function programarBarrido(sec) {
    if (!sec) return;
    if (typeof requestAnimationFrame === "function" && !_barridoRaf) {
      _barridoRaf = requestAnimationFrame(() => {
        _barridoRaf = 0;
        actualizarVista(sec, false);
      });
    }
    if (_barridoTimer) return;
    _barridoTimer = setTimeout(() => {
      _barridoTimer = 0;
      actualizarVista(sec, true);
    }, 80);
  }

  function hibernarVista(sec) {
    if (!sec || !sec.querySelectorAll) return;
    if (global.VisionAIScroll && typeof global.VisionAIScroll.hibernar === "function") {
      global.VisionAIScroll.hibernar(sec);
    }
    const chunks = sec.querySelectorAll('.mcol-chunk[data-mounted="1"][data-cid], .vgrid-chunk[data-mounted="1"][data-cid]');
    if (chunks.length) {
      const lista = [];
      for (let i = 0; i < chunks.length; i++) {
        const el = chunks[i];
        if (el.offsetParent === null) continue;
        const meta = _metaPorCid.get(el.dataset.cid);
        if (!meta) continue;
        const h = el.offsetHeight || meta.lastH || _estimarAltura(meta);
        lista.push([el, meta, h]);
      }
      for (let i = 0; i < lista.length; i++) {
        const [el, meta, h] = lista[i];
        if (h > 0) {
          meta.lastH = h;
          el.style.height = `${h}px`;
        }
        const imgs = el.querySelectorAll("img");
        for (let j = 0; j < imgs.length; j++) {
          imgs[j].removeAttribute("src");
        }
        el.innerHTML = "";
        el.dataset.mounted = "0";
        meta.mounted = false;
      }
    }
    const sueltas = sec.querySelectorAll("img[src]");
    for (let i = 0; i < sueltas.length; i++) {
      const im = sueltas[i];
      const src = im.getAttribute("src");
      if (!src || src.startsWith("data:")) continue;
      im.dataset.hibSrc = src;
      im.removeAttribute("src");
    }
  }

  function recalibrarAncho(grid, nuevoColW) {
    if (!grid || !grid.querySelectorAll || !nuevoColW) return;
    const chunks = grid.querySelectorAll(".mcol-chunk[data-cid]");
    for (let i = 0; i < chunks.length; i++) {
      const el = chunks[i];
      const meta = _metaPorCid.get(el.dataset.cid);
      if (!meta) continue;
      const viejoW = meta.colW || nuevoColW;
      meta.colW = nuevoColW;
      if (!meta.mounted && meta.lastH > 0 && viejoW > 0) {
        const escala = nuevoColW / viejoW;
        meta.lastH = Math.max(24, Math.round(meta.lastH * escala));
        el.style.height = `${meta.lastH}px`;
      }
    }
  }

  function quitarItems(sec, idSet) {
    if (!sec || !sec.querySelectorAll || !idSet || !idSet.size) return;
    const chunks = sec.querySelectorAll(".mcol-chunk[data-cid], .vgrid-chunk[data-cid]");
    for (let i = 0; i < chunks.length; i++) {
      const el = chunks[i];
      const meta = _metaPorCid.get(el.dataset.cid);
      if (!meta || !meta.items) continue;
      const antes = meta.items.length;
      meta.items = meta.items.filter(it => !idSet.has(Number(it.id)));
      if (meta.items.length === antes) continue;
      if (!meta.items.length) {
        el.remove();
        _metaPorCid.delete(meta.cid);
      } else if (!meta.mounted && meta.lastH > 0) {
        meta.lastH = Math.max(24, Math.round(meta.lastH * (meta.items.length / antes)));
        el.style.height = `${meta.lastH}px`;
      }
    }
  }

  function filtrarChunks(sec, conservarFn, actualizarFn = null) {
    if (!sec || !sec.querySelectorAll || typeof conservarFn !== "function") return;
    const chunks = sec.querySelectorAll(".mcol-chunk[data-cid], .vgrid-chunk[data-cid]");
    const vgridsAfectados = new Set();
    for (let i = 0; i < chunks.length; i++) {
      const el = chunks[i];
      const meta = _metaPorCid.get(el.dataset.cid);
      if (!meta || !meta.items) continue;
      const antes = meta.items.length;
      meta.items = meta.items.filter(conservarFn);
      if (typeof actualizarFn === "function") {
        for (let j = 0; j < meta.items.length; j++) {
          meta.items[j] = actualizarFn(meta.items[j]);
        }
      }
      if (meta.items.length !== antes && meta.tipo === "vgrid") {
        const wrap = el.closest && el.closest(".vgrid-wrap[data-vgrid]");
        if (wrap) vgridsAfectados.add(wrap);
      }
      if (!meta.items.length) {
        el.remove();
        _metaPorCid.delete(meta.cid);
      } else if (!meta.mounted && meta.lastH > 0 && meta.items.length !== antes) {
        meta.lastH = Math.max(24, Math.round(meta.lastH * (meta.items.length / antes)));
        el.style.height = `${meta.lastH}px`;
      }
    }
    // Reempaquetar SIN destruir las tarjetas ya montadas (cero parpadeo de miniaturas):
    // se reutilizan los nodos DOM existentes mediante appendChild al redistribuir bloques.
    for (const w of vgridsAfectados) {
      const gid = w.dataset && w.dataset.vgrid;
      const cfg = gid && _vgridConfig.get(gid);
      if (!cfg) continue;
      const chs = Array.from(w.querySelectorAll(":scope > .vgrid-chunk[data-cid]"));
      const todos = [];
      const nodosExistentes = new Map();
      for (let j = 0; j < chs.length; j++) {
        const ch = chs[j];
        const meta = _metaPorCid.get(ch.dataset.cid);
        if (meta && meta.items) {
          for (let k = 0; k < meta.items.length; k++) todos.push(meta.items[k]);
        }
        if (ch.dataset.mounted === "1") {
          const cards = ch.querySelectorAll(":scope > [data-id], :scope > [data-r]");
          for (let k = 0; k < cards.length; k++) {
            const cEl = cards[k];
            if (cEl.classList && cEl.classList.contains("card-saliendo")) continue;
            const clave = cEl.dataset.id ? ("id:" + cEl.dataset.id) : (cEl.dataset.r ? ("r:" + cEl.dataset.r) : null);
            if (clave) nodosExistentes.set(clave, cEl);
          }
        }
      }
      if (!todos.length || chs.length <= 1) continue;
      const mid = document.getElementById("mid");
      const prevY = mid ? mid.scrollTop : 0;
      const cols = _colsParaVgrid(w.clientWidth || 0);
      const tam = Math.max(cols * VGRID_FILAS_POR_CHUNK, cols * 2);
      const rootThumb = w.closest(".vista") || sec;
      limpiarGrid(gid);
      _vgridConfig.set(String(gid), {cols, gridClase: cfg.gridClase, renderItem: cfg.renderItem});
      w.dataset.vcols = String(cols);
      w.style.setProperty("--vgrid-cols", String(cols));
      const frag = document.createDocumentFragment();
      const tmp = document.createElement("div");
      for (let i = 0; i < todos.length; i += tam) {
        const trozo = todos.slice(i, i + tam);
        const cid = registrarChunk(gid, trozo, cfg.renderItem, w.clientWidth || 960, "vgrid", {vcols: cols, gridClase: cfg.gridClase});
        const div = document.createElement("div");
        div.className = `vgrid-chunk ${cfg.gridClase}`;
        div.dataset.cid = cid;
        const algunoMontado = trozo.some(it => {
          const k = it && it.id != null ? ("id:" + it.id) : (it && it.ruta != null ? ("r:" + it.ruta) : null);
          return k && nodosExistentes.has(k);
        });
        if (algunoMontado || i === 0) {
          div.dataset.mounted = "1";
          for (let k = 0; k < trozo.length; k++) {
            const it = trozo[k];
            const clave = it && it.id != null ? ("id:" + it.id) : (it && it.ruta != null ? ("r:" + it.ruta) : null);
            const ex = clave ? nodosExistentes.get(clave) : null;
            if (ex) {
              div.appendChild(ex);
            } else {
              tmp.innerHTML = cfg.renderItem(it);
              if (tmp.firstElementChild) div.appendChild(tmp.firstElementChild);
            }
          }
        } else {
          div.dataset.mounted = "0";
          const metaNew = _metaPorCid.get(cid);
          if (metaNew) {
            metaNew.mounted = false;
            metaNew.lastH = _estimarAltura(metaNew);
            div.style.height = `${metaNew.lastH}px`;
          }
        }
        frag.appendChild(div);
      }
      w.innerHTML = "";
      w.appendChild(frag);
      if (mid) mid.scrollTop = prevY;
      actualizarVista(rootThumb, true);
    }
  }

  function ordenVisualGrid(grid, fallbackItems = null) {
    const fallback = () => (Array.isArray(fallbackItems) ? fallbackItems.map(x => Number(x.id)) : []);
    if (!grid || !grid.classList || !grid.classList.contains("masonry-cols")) return fallback();
    const cols = grid.querySelectorAll(":scope > .mcol");
    if (!cols || cols.length < 2) return fallback();

    const entradas = [];
    let colWRef = 220;
    for (let colIdx = 0; colIdx < cols.length; colIdx++) {
      const col = cols[colIdx];
      const chunks = col.querySelectorAll(":scope > .mcol-chunk[data-cid]");
      if (!chunks.length) {
        const figs = col.querySelectorAll(":scope > .ph[data-id]");
        for (let i = 0; i < figs.length; i++) {
          const f = figs[i];
          entradas.push({id: Number(f.dataset.id), col: colIdx, y: f.offsetTop});
        }
        continue;
      }
      for (let c = 0; c < chunks.length; c++) {
        const ch = chunks[c];
        const meta = _metaPorCid.get(ch.dataset.cid);
        if (!meta || !meta.items || !meta.items.length) continue;
        colWRef = meta.colW || colWRef;
        if (meta.mounted) {
          const figs = ch.querySelectorAll(":scope > .ph[data-id]");
          if (figs.length) {
            const yBaseCh = ch.offsetTop;
            for (let i = 0; i < figs.length; i++) {
              const f = figs[i];
              const yFig = (f.offsetParent === ch) ? (yBaseCh + f.offsetTop) : f.offsetTop;
              entradas.push({id: Number(f.dataset.id), col: colIdx, y: yFig});
            }
            continue;
          }
        }
        const yInicio = ch.offsetTop;
        const colW = meta.colW || colWRef;
        const pesos = [];
        let suma = 0;
        for (let i = 0; i < meta.items.length; i++) {
          const w = colW * _invArItem(meta.items[i]) + MCOL_GAP_V;
          pesos.push(w);
          suma += w;
        }
        const hReal = ch.offsetHeight || meta.lastH || suma;
        const escala = suma > 0 ? (hReal / suma) : 1;
        let yAcc = yInicio;
        for (let i = 0; i < meta.items.length; i++) {
          entradas.push({id: Number(meta.items[i].id), col: colIdx, y: yAcc});
          yAcc += pesos[i] * escala;
        }
      }
    }
    if (!entradas.length) return fallback();

    entradas.sort((a, b) => (a.y - b.y) || (a.col - b.col));
    const bandaPx = Math.max(36, Math.round(colWRef * 0.22));
    const resultado = [];
    let fila = [entradas[0]];
    let yBase = entradas[0].y;
    for (let i = 1; i < entradas.length; i++) {
      const e = entradas[i];
      if (e.y - yBase <= bandaPx) {
        fila.push(e);
      } else {
        fila.sort((a, b) => (a.col - b.col) || (a.y - b.y));
        for (let j = 0; j < fila.length; j++) resultado.push(fila[j].id);
        fila = [e];
        yBase = e.y;
      }
    }
    fila.sort((a, b) => (a.col - b.col) || (a.y - b.y));
    for (let j = 0; j < fila.length; j++) resultado.push(fila[j].id);
    return resultado;
  }

  function ubicarItem(sec, coincideFn) {
    if (!sec || !sec.querySelectorAll || typeof coincideFn !== "function") return false;
    const mid = document.getElementById("mid");
    if (!mid) return false;
    const chunks = sec.querySelectorAll(".mcol-chunk[data-cid], .vgrid-chunk[data-cid]");
    for (let i = 0; i < chunks.length; i++) {
      const el = chunks[i];
      const meta = _metaPorCid.get(el.dataset.cid);
      if (!meta || !meta.items) continue;
      if (meta.items.some(coincideFn)) {
        const mr = mid.getBoundingClientRect();
        const r = el.getBoundingClientRect();
        const objetivo = Math.max(0, mid.scrollTop + (r.top - mr.top) - 120);
        mid.scrollTop = objetivo;
        actualizarVista(sec, true);
        return true;
      }
    }
    return false;
  }

  function estadisticas() {
    let totalChunks = 0, montados = 0, itemsTotales = 0, itemsMontados = 0;
    for (const meta of _metaPorCid.values()) {
      totalChunks += 1;
      itemsTotales += meta.items.length;
      if (meta.mounted) {
        montados += 1;
        itemsMontados += meta.items.length;
      }
    }
    return {totalChunks, montados, itemsTotales, itemsMontados};
  }

  /* ---- F11/C4 · Skeleton por celda -----------------------------------------
     La figura de cada celda nace con data-cargando="1" + .ph-na (icono): el
     shimmer y el icono los estila css con [data-cargando]. Al cargar la
     miniatura, el listener de «load» (capture, más abajo) quita el atributo;
     resolverCargando cubre las que ya estaban en caché (complete síncrono,
     p. ej. tras hibernar/restaurar o al volver a una vista). Se aplica
     envolviendo renderItem en cada entrada pública — las remontas por
     chunks/páginas heredan el envoltorio. Idempotente: una celda ya
     esquelizada no se vuelve a esquelizar. */
  function _skelFig(raw, it) {
    if (typeof raw !== "string" || raw.indexOf("<figure") !== 0 || raw.indexOf("data-cargando") >= 0) return raw;
    const icId = (it && it.video) ? "i-film" : "i-image";
    return raw
      .replace("<figure ", '<figure data-cargando="1" ')
      .replace(/(<figure[^>]*>)/,
        `$1<span class="ph-na" aria-hidden="true"><svg class="ic"><use href="#${icId}"/></svg></span>`);
  }
  function _envolverSkel(renderItem) {
    if (typeof renderItem !== "function") return renderItem;
    return function (it) { return _skelFig(renderItem(it), it); };
  }
  function resolverCargando(raiz) {
    if (!raiz || !raiz.querySelectorAll) return;
    const celdas = raiz.querySelectorAll("[data-cargando]");
    for (let i = 0; i < celdas.length; i++) {
      const im = celdas[i].querySelector("img");
      if (im && im.complete && im.naturalWidth > 0) {
        /* N1: el icono .ph-na del esqueleto vive EN FLUJO (130 px) y empujaba
           la foto a una franja inferior recortada por overflow:hidden — se
           retira junto con el shimmer. Si la miniatura nunca carga, el icono
           queda como placeholder (semántica correcta). */
        celdas[i].removeAttribute("data-cargando");
        const na = celdas[i].querySelector(".ph-na");
        if (na) na.remove();
      }
    }
  }
  /* F11: «load» y «error» en fase de captura — cualquier miniatura de cualquier vista
     (galería, álbum, papelera, duplicados, personas…) apaga el shimmer de su celda
     en cuanto pinta o falla (evita animación shimmer infinita en GPU si falla una thumb). */
  if (global.document && typeof global.document.addEventListener === "function") {
    global.document.addEventListener("load", ev => {
      const im = ev.target;
      if (!im || im.tagName !== "IMG" || typeof im.closest !== "function") return;
      const celda = im.closest("[data-cargando]");
      if (celda) {
        celda.removeAttribute("data-cargando");
        const na = celda.querySelector(".ph-na");
        if (na) na.remove();
      }
    }, true);
    global.document.addEventListener("error", ev => {
      const im = ev.target;
      if (!im || im.tagName !== "IMG" || typeof im.closest !== "function") return;
      const celda = im.closest("[data-cargando]");
      if (celda) celda.removeAttribute("data-cargando");
    }, true);
  }

  global.VisionAIVirtual = {
    CHUNK_SIZE,
    VGRID_FILAS_POR_CHUNK,
    MARGEN_MONTAR,
    MARGEN_DESMONTAR,
    crearHtmlColumna,
    anexarChunkEnColumna,
    crearHtmlGridUniforme,
    anexarGridUniforme,
    observarVgrids,
    reagruparVgrids,
    limpiarGrid,
    limpiarContenedor,
    actualizarVista,
    programarBarrido,
    hibernarVista,
    recalibrarAncho,
    quitarItems,
    filtrarChunks,
    ubicarItem,
    ordenVisualGrid,
    estadisticas,
    resolverCargando,
  };

  /* ==========================================================================
     VisionAIScroll — Scroll virtual de acceso aleatorio real por páginas
     - Altura real completa desde el primer milisegundo: la barra de scroll
       NO se hace pequeña ni regresa hacia arriba al bajar.
     - En proporción real usa filas justificadas estilo Google Photos: cada
       página termina en una línea horizontal 100 % plana (CERO huecos).
     - En Cuadrícula perfecta usa rejilla exacta con pageSize múltiplo de cols
       (CERO filas incompletas entre páginas incluso tras cambiar de tamaño).
     - Recorta automáticamente páginas vacías al final (imposible bajar más
       allá de donde terminan las fotos) y garantiza llegada al top con subir-arriba.
     ========================================================================== */
  const _scrollGrids = new Map(); // gridId -> state
  const MAX_CACHE_PAGINAS = 32;
  const MAX_FETCH_CONCURRENTES = 4;
  const LIMITE_MONTAJES_PASE = 4; // montajes fuera de pantalla por pase (los visibles nunca se aplazan)
  let _yendoArribaHasta = 0;
  let _calibroEnPase = false;     // barrido completo de calibración: como máximo 1 por pase
  let _segundaRondaRaf = 0;

  function _tamThumbActual() {
    const raw = Math.max(90, Math.min(520, Number((global.S && global.S.tamThumb) || 220)));
    if (global.SaturnMobile && global.SaturnMobile.esMovil()) {
      return Math.min(132, Math.max(96, Math.round(raw * 0.54)));
    }
    return raw;
  }

  function _colsScroll(W) {
    if (global.SaturnMobile && global.SaturnMobile.esMovil()) {
      return W >= 320 ? Math.max(3, Math.floor((W + 4) / 122)) : 2;
    }
    const tam = _tamThumbActual();
    return Math.max(1, Math.floor((W + MCOL_GAP_V) / (tam + MCOL_GAP_V)));
  }

  function _colWScroll(W, cols) {
    return (W - (cols - 1) * MCOL_GAP_V) / cols;
  }

  function _esGridPerfecto() {
    if (global.SaturnMobile && global.SaturnMobile.esMovil()) return true;
    return !!(global.S && global.S.gridPerfecto);
  }

  function _arItem(it) {
    if (it && it.ancho > 0 && it.alto > 0) {
      return Math.max(0.45, Math.min(2.4, it.ancho / it.alto));
    }
    return (it && it.video) ? (16 / 9) : (4 / 3);
  }

  function _calcularFilasJustificadas(items, W, targetH, esUltimaPagina) {
    const filas = [];
    let fila = [];
    let sumAr = 0;
    for (let i = 0; i < items.length; i++) {
      const it = items[i];
      const ar = _arItem(it);
      fila.push({it, ar});
      sumAr += ar;
      const anchoNat = sumAr * targetH + Math.max(0, fila.length - 1) * MCOL_GAP_V;
      if (anchoNat >= W) {
        const h = Math.max(68, Math.round((W - Math.max(0, fila.length - 1) * MCOL_GAP_V) / sumAr));
        filas.push({items: fila, sumAr, h, completa: true});
        fila = [];
        sumAr = 0;
      }
    }
    if (fila.length) {
      const anchoNat = sumAr * targetH + Math.max(0, fila.length - 1) * MCOL_GAP_V;
      if (!esUltimaPagina) {
        if (anchoNat < W * 0.52 && filas.length > 0) {
          const prev = filas[filas.length - 1];
          prev.items = prev.items.concat(fila);
          prev.sumAr += sumAr;
          prev.h = Math.max(68, Math.round((W - Math.max(0, prev.items.length - 1) * MCOL_GAP_V) / prev.sumAr));
        } else {
          const h = Math.max(68, Math.min(Math.round(targetH * 1.48), Math.round((W - Math.max(0, fila.length - 1) * MCOL_GAP_V) / sumAr)));
          filas.push({items: fila, sumAr, h, completa: true});
        }
      } else {
        filas.push({items: fila, sumAr, h: Math.round(targetH), completa: false});
      }
    }
    return filas;
  }

  function _renderJustificadoHtml(items, W, targetH, renderItem, esUltimaPagina) {
    if (!items || !items.length) return "";
    const filas = _calcularFilasJustificadas(items, W, targetH, esUltimaPagina);
    return filas.map(f => {
      if (f.completa) {
        return `<div class="jrow" data-sum-ar="${f.sumAr.toFixed(4)}" data-n="${f.items.length}" style="height:${f.h}px">` +
          f.items.map(({it, ar}) => {
            const raw = renderItem(it);
            return raw.replace('<figure ', `<figure style="flex:${ar.toFixed(4)} 1 0%" `);
          }).join("") +
          `</div>`;
      }
      return `<div class="jrow jrow-tail" data-sum-ar="${f.sumAr.toFixed(4)}" data-n="${f.items.length}" style="height:${f.h}px">` +
        f.items.map(({it, ar}) => {
          const wPx = Math.max(60, Math.round(ar * f.h));
          const raw = renderItem(it);
          return raw.replace('<figure ', `<figure style="flex:0 0 ${wPx}px;width:${wPx}px" `);
        }).join("") +
        `</div>`;
    }).join("");
  }

  /* Reconstruye las filas justificadas de una página montada MOVIENDO los nodos
     <figure> ya existentes en el DOM: evita destruir <img>, relanzar skeletons
     ni parpadear al redimensionar la ventana o cambiar el slider de tamaño. */
  function _refluirPaginaReusandoDom(el, st, items, p) {
    if (!el || !items || !items.length || typeof document === "undefined" || typeof document.createElement !== "function") {
      el.innerHTML = _renderPaginaHtml(st, items, p);
      return;
    }
    const porId = new Map();
    const figs = el.querySelectorAll("figure.ph[data-id]");
    for (let i = 0; i < figs.length; i++) {
      porId.set(String(figs[i].dataset.id), figs[i]);
    }
    if (!porId.size) {
      el.innerHTML = _renderPaginaHtml(st, items, p);
      return;
    }
    const frag = document.createDocumentFragment();
    const tmp = document.createElement("div");
    if (st.gridPerfecto) {
      const vg = document.createElement("div");
      vg.className = "vpage-grid";
      vg.style.gridTemplateColumns = `repeat(${st.cols},minmax(0,1fr))`;
      for (let i = 0; i < items.length; i++) {
        const it = items[i];
        let fig = porId.get(String(it.id));
        if (fig) {
          fig.style.flex = "";
          fig.style.width = "";
          fig.style.aspectRatio = "1/1";
        } else {
          tmp.innerHTML = st.renderItem(it);
          fig = tmp.firstElementChild;
        }
        if (fig) vg.appendChild(fig);
      }
      frag.appendChild(vg);
    } else {
      const esUltima = p >= st.numPages - 1;
      const filas = _calcularFilasJustificadas(items, st.W, st.tamThumb, esUltima);
      for (let fi = 0; fi < filas.length; fi++) {
        const f = filas[fi];
        const row = document.createElement("div");
        row.className = f.completa ? "jrow" : "jrow jrow-tail";
        row.dataset.sumAr = f.sumAr.toFixed(4);
        row.dataset.n = String(f.items.length);
        row.style.height = `${f.h}px`;
        for (let ii = 0; ii < f.items.length; ii++) {
          const {it, ar} = f.items[ii];
          let fig = porId.get(String(it.id));
          if (fig) {
            if (f.completa) {
              fig.style.flex = `${ar.toFixed(4)} 1 0%`;
              fig.style.width = "";
            } else {
              const wPx = Math.max(60, Math.round(ar * f.h));
              fig.style.flex = `0 0 ${wPx}px`;
              fig.style.width = `${wPx}px`;
            }
          } else {
            const raw = st.renderItem(it);
            if (f.completa) {
              tmp.innerHTML = raw.replace('<figure ', `<figure style="flex:${ar.toFixed(4)} 1 0%" `);
            } else {
              const wPx = Math.max(60, Math.round(ar * f.h));
              tmp.innerHTML = raw.replace('<figure ', `<figure style="flex:0 0 ${wPx}px;width:${wPx}px" `);
            }
            fig = tmp.firstElementChild;
          }
          if (fig) row.appendChild(fig);
        }
        frag.appendChild(row);
      }
    }
    while (el.firstChild) el.removeChild(el.firstChild);
    el.appendChild(frag);
  }

  /* Ajuste instantáneo durante el arrastre del borde/esquina de la ventana:
     en cuanto cambia el número de columnas o el ancho permite reordenar filas
     al tamaño objetivo (st.tamThumb), refluye EN VIVO reutilizando los nodos
     <figure> existentes (cero parpadeo) para que las miniaturas se reordenen
     en lugar de inflarse de tamaño. Entre cortes de columna mantiene el ajuste
     fino de relación de aspecto de las filas visibles. */
  function _ajustarAnchoVivoScroll(raiz = document) {
    if (!raiz || !raiz.querySelectorAll) return;
    const grids = raiz.querySelectorAll(".vpage-list[data-vscroll]");
    for (let g = 0; g < grids.length; g++) {
      const gridEl = grids[g];
      const st = _scrollGrids.get(gridEl.dataset.vscroll);
      if (!st) continue;
      const W = gridEl.clientWidth || 0;
      if (!W || Math.abs(W - st.W) < 1) continue;
      const nuevasCols = _colsScroll(W);
      if (st.gridPerfecto) {
        if (nuevasCols !== st.cols) _refluirScroll(gridEl);
        continue;
      }
      // Si cabe una columna distinta o el ancho cambió lo bastante para reempaquetar
      // filas manteniendo el tamaño elegido por el usuario, reordenar en vivo.
      const umbralReflujo = Math.max(40, Math.round(st.tamThumb * 0.25));
      if (nuevasCols !== st.cols || Math.abs(W - st.W) >= umbralReflujo) {
        _refluirScroll(gridEl);
        continue;
      }
      const montadas = st.mountedSet ? Array.from(st.mountedSet) : [];
      const hMax = Math.max(96, Math.round(st.tamThumb * 1.18));
      for (let m = 0; m < montadas.length; m++) {
        const el = gridEl.children[montadas[m]];
        if (!el) continue;
        const jrows = el.querySelectorAll(":scope > .jrow:not(.jrow-tail)");
        for (let r = 0; r < jrows.length; r++) {
          const jr = jrows[r];
          const sumAr = Number(jr.dataset.sumAr || 0);
          const n = Number(jr.dataset.n || 0);
          if (sumAr > 0 && n > 0) {
            const h = Math.min(hMax, Math.max(68, Math.round((W - Math.max(0, n - 1) * MCOL_GAP_V) / sumAr)));
            jr.style.height = `${h}px`;
          }
        }
      }
    }
  }

  function _renderPaginaHtml(st, items, p) {
    if (!items || !items.length) return "";
    if (st.gridPerfecto) {
      return `<div class="vpage-grid" style="grid-template-columns:repeat(${st.cols},minmax(0,1fr))">${items.map(st.renderItem).join("")}</div>`;
    }
    const esUltima = p >= st.numPages - 1;
    return _renderJustificadoHtml(items, st.W, st.tamThumb, st.renderItem, esUltima);
  }

  function _estAlturaPagina(st, p) {
    const count = Math.max(0, Math.min(st.pageSize, st.total - p * st.pageSize));
    if (!count) return 0;
    if (st.gridPerfecto) {
      const rows = Math.ceil(count / Math.max(1, st.cols));
      return Math.max(60, Math.round(rows * (st.colW + MCOL_GAP_V) - MCOL_GAP_V));
    }
    if (st.pxPorItem > 0) {
      return Math.max(60, Math.round(count * st.pxPorItem));
    }
    const itemsPorFila = Math.max(1, st.W / Math.max(90, st.tamThumb * st.avgAr + MCOL_GAP_V));
    const rows = Math.max(1, Math.ceil(count / itemsPorFila));
    return Math.max(60, Math.round(rows * (st.tamThumb + MCOL_GAP_V)));
  }

  function _calibrarAlturaDesdeMedicion(st, gridEl, p, hReal, nItems) {
    if (!hReal || !nItems || st.gridPerfecto || p >= st.numPages - 1) return;
    const med = hReal / nItems;
    st.pxPorItem = st.pxPorItem > 0 ? (st.pxPorItem * 0.7 + med * 0.3) : med;
    // Ajustar suavemente páginas no montadas por debajo de p para que el fondo real coincida.
    // Como máximo UN barrido por pase: con 90k+ ítems (~770 páginas) el barrido se
    // repetía en cada montaje y multiplicaba escrituras de estilo por frame de scroll.
    if (_calibroEnPase) return;
    _calibroEnPase = true;
    const vpages = gridEl.children;
    for (let i = p + 1; i < vpages.length; i++) {
      const el = vpages[i];
      const mp = st.pages.get(i);
      if (mp && (mp.mounted || mp.lastH > 0)) continue;
      el.style.height = `${_estAlturaPagina(st, i)}px`;
    }
  }

  function _recortarPaginasFinales(st, gridEl, nuevoNumPages) {
    const n = Math.max(0, Number(nuevoNumPages) || 0);
    while (gridEl.children.length > n) {
      const ult = gridEl.lastElementChild;
      const pUlt = Number(ult.dataset.vpage);
      st.pages.delete(pUlt);
      if (st.mountedSet) st.mountedSet.delete(pUlt);
      ult.remove();
    }
    st.numPages = n;
    st.total = Math.min(st.total, n * st.pageSize);
  }

  function _tocarLru(st, p) {
    const idx = st.lru.indexOf(p);
    if (idx >= 0) st.lru.splice(idx, 1);
    st.lru.push(p);
    while (st.lru.length > MAX_CACHE_PAGINAS) {
      const viejo = st.lru[0];
      const meta = st.pages.get(viejo);
      if (meta && meta.mounted) {
        st.lru.push(st.lru.shift());
        break;
      }
      st.lru.shift();
      if (meta && !meta.fetching) {
        meta.items = null;
      }
    }
  }

  function _desmontarPagina(st, el, p, alturaMedida) {
    const meta = st.pages.get(p);
    if (!meta || !meta.mounted) return;
    const h = (alturaMedida && alturaMedida > 0)
      ? Math.round(alturaMedida)
      : (el.offsetHeight || meta.lastH || _estAlturaPagina(st, p));
    if (h > 0) {
      meta.lastH = h;
      el.style.height = `${h}px`;
    }
    const imgs = el.querySelectorAll("img");
    for (let i = 0; i < imgs.length; i++) imgs[i].removeAttribute("src");
    el.innerHTML = "";
    el.classList.remove("vpage-cargando");
    el.dataset.mounted = "0";
    meta.mounted = false;
    if (st.mountedSet) st.mountedSet.delete(p);
  }

  function _montarPagina(st, gridEl, el, p, sec, compensarArriba = false, arribaYa = null) {
    const meta = st.pages.get(p);
    if (!meta || !meta.items || meta.mounted) return;
    if (!meta.items.length) {
      el.classList.remove("vpage-cargando");
      el.style.height = "0px";
      el.innerHTML = "";
      _recortarPaginasFinales(st, gridEl, p);
      return;
    }
    const mid = document.getElementById("mid");
    const puedeCompensar = compensarArriba && mid && Date.now() > _yendoArribaHasta;
    let hAntes = 0;
    let estabaArriba = false;
    if (puedeCompensar) {
      if (typeof arribaYa === "boolean") {
        // El llamador ya midió en este pase: cero lecturas nuevas (sin reflow forzado).
        // hAntes sale del height inline del placeholder (escritura previa, sin layout).
        estabaArriba = arribaYa;
        if (estabaArriba) hAntes = parseFloat(el.style.height) || 0;
      } else {
        const mr = mid.getBoundingClientRect();
        const r = el.getBoundingClientRect();
        hAntes = r.height;
        estabaArriba = r.bottom <= mr.top + 4;
      }
    }
    el.classList.remove("vpage-cargando", "vpage-error");
    el.innerHTML = _renderPaginaHtml(st, meta.items, p);
    resolverCargando(el); // F11: miniaturas ya en caché → sin shimmer
    el.style.height = "";
    el.dataset.mounted = "1";
    meta.mounted = true;
    meta.error = false;
    if (st.mountedSet) st.mountedSet.add(p);
    if (global.S && global.S.itemsPorId && typeof global.S.itemsPorId.set === "function") {
      for (let i = 0; i < meta.items.length; i++) global.S.itemsPorId.set(meta.items[i].id, meta.items[i]);
    }
    if (puedeCompensar && estabaArriba) {
      // Corrección de subida: se mide YA (el reflow forzado aquí evita saltos visibles).
      const hDespues = el.offsetHeight || 0;
      if (hDespues > 0) {
        meta.lastH = hDespues;
        _calibrarAlturaDesdeMedicion(st, gridEl, p, hDespues, meta.items.length);
      }
      if (hAntes > 0 && hDespues > 0) {
        const delta = hDespues - hAntes;
        if (Math.abs(delta) > 1) mid.scrollTop = Math.max(0, mid.scrollTop + delta);
      }
    } else {
      // Medida aplazada: el siguiente pase geométrico ya lee el rect del página montada
      // y calibra con él. Evita el reflow forzado de offsetHeight en CADA montaje,
      // que era el coste dominante del jank de scroll en galerías de 90k+ ítems.
      meta.lastH = 0;
    }
    _tocarLru(st, p);
    if (typeof global.S === "object" && global.S && !global.S.thumbsBase && sec && typeof global.observarThumbs === "function") {
      global.observarThumbs(el, sec);
    }
  }

  function _crearHtmlScroll(opts) {
    const {gridId, total, itemsIniciales, W, renderItem, fetchPage} = opts;
    if (!total || !W || !itemsIniciales || !itemsIniciales.length) return null;
    const tamThumb = _tamThumbActual();
    const cols = _colsScroll(W);
    const colW = _colWScroll(W, cols);
    const gridPerfecto = _esGridPerfecto();
    const pageSize = (itemsIniciales.length < total)
      ? itemsIniciales.length
      : Math.max(itemsIniciales.length, cols * 10);
    const numPages = Math.max(1, Math.ceil(total / pageSize));

    let sumAr = 0;
    for (let i = 0; i < itemsIniciales.length; i++) sumAr += _arItem(itemsIniciales[i]);
    const avgAr = Math.max(0.75, Math.min(1.6, sumAr / Math.max(1, itemsIniciales.length)));

    const st = {
      gridId: String(gridId),
      total: Number(total),
      W: Number(W),
      tamThumb,
      cols,
      colW,
      gridPerfecto,
      pageSize,
      numPages,
      avgAr,
      pxPorItem: 0,
      renderItem: _envolverSkel(renderItem), // F11: páginas montadas/desmontadas conservan el esqueleto
      fetchPage,
      pages: new Map(),
      mountedSet: new Set([0]),
      lru: [0],
      enVuelo: 0,
      token: Date.now() + Math.random(),
    };
    st.pages.set(0, {items: itemsIniciales.slice(), mounted: true, lastH: 0, fetching: false, error: false, retryAt: 0});
    _scrollGrids.set(st.gridId, st);

    const trozos = [];
    trozos.push(
      `<div class="vpage" data-vpage="0" data-mounted="1">` +
      _renderPaginaHtml(st, itemsIniciales, 0) +
      `</div>`
    );
    for (let p = 1; p < numPages; p++) {
      trozos.push(`<div class="vpage" data-vpage="${p}" data-mounted="0" style="height:${_estAlturaPagina(st, p)}px"></div>`);
    }
    return `<div class="vpage-list" id="${gridId}" data-vscroll="${gridId}">${trozos.join("")}</div>`;
  }

  function _marcarErrorPagina(st, gridEl, el, p, sec) {
    let meta = st.pages.get(p);
    if (!meta) {
      meta = {items: null, mounted: false, lastH: 0, fetching: false, error: true, retryAt: 0};
      st.pages.set(p, meta);
    }
    meta.fetching = false;
    meta.error = true;
    meta.retryAt = Date.now() + 2500;
    if (el && el.classList) {
      el.classList.remove("vpage-cargando");
      el.classList.add("vpage-error");
    }
    // Conservar altura estimada y páginas siguientes intactas; mostrar botón de reintento.
    if (el && typeof el.innerHTML === "string") {
      el.innerHTML = `<div class="vpage-err-box" style="display:flex;align-items:center;justify-content:center;gap:10px;padding:18px;color:var(--mu);font-size:12.5px"><span>No se pudo cargar este bloque.</span><button type="button" class="mini" data-vpage-retry="${p}">Reintentar</button></div>`;
      const b = el.querySelector && el.querySelector("[data-vpage-retry]");
      if (b && b.addEventListener) {
        b.addEventListener("click", ev => {
          ev.preventDefault();
          ev.stopPropagation();
          meta.error = false;
          meta.retryAt = 0;
          el.innerHTML = "";
          if (el.classList) el.classList.remove("vpage-error");
          _pedirPagina(st, gridEl, el, p, sec);
        });
      }
    }
  }

  function _pedirPagina(st, gridEl, el, p, sec, prioritario = false) {
    let meta = st.pages.get(p);
    if (!meta) {
      meta = {items: null, mounted: false, lastH: 0, fetching: false, error: false, retryAt: 0};
      st.pages.set(p, meta);
    }
    if (meta.fetching || meta.items) return;
    if (meta.error && Date.now() < (meta.retryAt || 0)) return;
    const limiteFetch = prioritario ? (MAX_FETCH_CONCURRENTES + 2) : MAX_FETCH_CONCURRENTES;
    if (st.enVuelo >= limiteFetch) return;
    meta.fetching = true;
    meta.error = false;
    st.enVuelo += 1;
    const tok = st.token;
    const offset = p * st.pageSize;
    Promise.resolve()
      .then(() => st.fetchPage(offset, st.pageSize))
      .then(items => {
        meta.fetching = false;
        st.enVuelo = Math.max(0, st.enVuelo - 1);
        if (tok !== st.token || !gridEl.isConnected) return;
        // `null` / `undefined` indica error recuperable del backend: NO truncar páginas siguientes.
        if (!Array.isArray(items)) {
          _marcarErrorPagina(st, gridEl, el, p, sec);
          return;
        }
        const arr = items;
        if (!arr.length) {
          el.classList.remove("vpage-cargando", "vpage-error");
          el.style.height = "0px";
          _recortarPaginasFinales(st, gridEl, p);
          if (sec && sec.isConnected) _actualizarScroll(sec, false);
          return;
        }
        if (arr.length < st.pageSize && p + 1 < st.numPages) {
          _recortarPaginasFinales(st, gridEl, p + 1);
          st.total = offset + arr.length;
        }
        meta.items = arr;
        meta.error = false;
        if (global.S && global.S.itemsPorId && typeof global.S.itemsPorId.set === "function") {
          for (let i = 0; i < arr.length; i++) global.S.itemsPorId.set(arr[i].id, arr[i]);
        }
        _tocarLru(st, p);
        const mid = document.getElementById("mid");
        if (mid && el.isConnected && el.offsetParent !== null) {
          const mr = mid.getBoundingClientRect();
          const r = el.getBoundingClientRect();
          if (r.bottom >= mr.top - 2200 && r.top <= mr.bottom + 2200) {
            _montarPagina(st, gridEl, el, p, sec, true);
          } else {
            el.classList.remove("vpage-cargando");
          }
        }
        if (sec && sec.isConnected) _actualizarScroll(sec, false);
      })
      .catch(() => {
        st.enVuelo = Math.max(0, st.enVuelo - 1);
        if (tok !== st.token || !gridEl.isConnected) {
          meta.fetching = false;
          return;
        }
        _marcarErrorPagina(st, gridEl, el, p, sec);
      });
  }

  function _actualizarScroll(sec, _inmediato = false) {
    if (!sec || !sec.querySelectorAll) return;
    _calibroEnPase = false; // barrido de calibración: como máximo 1 por pase
    const mid = document.getElementById("mid");
    if (!mid) return;
    const mr = mid.getBoundingClientRect();
    if (mr.height <= 0) return;
    const listas = sec.querySelectorAll(".vpage-list[data-vscroll]");
    if (!listas.length) return;

    const topMontar = mr.top - 1400;
    const botMontar = mr.bottom + 2000;
    const topDes = mr.top - 4800;
    const botDes = mr.bottom + 4800;
    const centroY = (mr.top + mr.bottom) / 2;

    for (let li = 0; li < listas.length; li++) {
      const gridEl = listas[li];
      if (gridEl.offsetParent === null) continue;
      const st = _scrollGrids.get(gridEl.dataset.vscroll);
      if (!st) continue;
      // Calibrar altura inicial con la página 0 real si aún no se midió
      const el0 = gridEl.children[0];
      const m0 = st.pages.get(0);
      if (el0 && m0 && m0.mounted && !st.pxPorItem && el0.offsetHeight > 0 && m0.items && m0.items.length) {
        m0.lastH = el0.offsetHeight;
        _calibrarAlturaDesdeMedicion(st, gridEl, 0, el0.offsetHeight, m0.items.length);
      }
      const vpages = gridEl.children;
      const nPages = vpages.length;
      const porMontar = [];
      const porDesmontar = [];

      if (nPages <= 24) {
        for (let i = 0; i < nPages; i++) {
          const el = vpages[i];
          const p = Number(el.dataset.vpage);
          if (isNaN(p)) continue;
          const r = el.getBoundingClientRect();
          const meta = st.pages.get(p);
          const montada = !!(meta && meta.mounted);
          if (montada) {
            if (r.bottom < topDes || r.top > botDes) {
              porDesmontar.push([el, p, r.height]);
            } else if (r.height > 0 && meta && !meta.lastH) {
              // Medida aplazada del montaje: calibrar con el rect ya leído (cero lecturas extra).
              meta.lastH = Math.round(r.height);
              _calibrarAlturaDesdeMedicion(st, gridEl, p, r.height, (meta.items || []).length);
            }
          } else if (r.bottom >= topMontar && r.top <= botMontar) {
            const dist = Math.abs((r.top + r.bottom) / 2 - centroY);
            const enPantalla = r.bottom >= mr.top && r.top <= mr.bottom;
            porMontar.push({el, p, dist, enPantalla, arriba: r.bottom <= mr.top + 4});
          } else if (el.classList && el.classList.contains("vpage-cargando")) {
            el.classList.remove("vpage-cargando");
          }
        }
      } else {
        // Ventana acotada O(log N): evita medir las 500+ páginas en cada frame de scroll.
        // 1) Desmontar únicamente entre las páginas actualmente montadas (~8–12).
        const montadas = st.mountedSet ? Array.from(st.mountedSet) : [];
        for (let i = 0; i < montadas.length; i++) {
          const p = montadas[i];
          const el = vpages[p];
          if (!el) {
            if (st.mountedSet) st.mountedSet.delete(p);
            continue;
          }
          const r = el.getBoundingClientRect();
          if (r.bottom < topDes || r.top > botDes) {
            porDesmontar.push([el, p, r.height]);
          } else if (r.height > 0) {
            const metaC = st.pages.get(p);
            if (metaC && metaC.mounted && !metaC.lastH) {
              // Medida aplazada del montaje: calibrar con el rect ya leído (cero lecturas extra).
              metaC.lastH = Math.round(r.height);
              _calibrarAlturaDesdeMedicion(st, gridEl, p, r.height, (metaC.items || []).length);
            }
          }
        }
        // 2) Búsqueda binaria de la primera página cuyo borde inferior entra en [topMontar, botMontar].
        let lo = 0;
        let hi = nPages - 1;
        let inicio = nPages;
        while (lo <= hi) {
          const m = (lo + hi) >> 1;
          const rm = vpages[m].getBoundingClientRect();
          if (rm.bottom >= topMontar) {
            inicio = m;
            hi = m - 1;
          } else {
            lo = m + 1;
          }
        }
        for (let i = inicio; i < nPages; i++) {
          const el = vpages[i];
          const r = el.getBoundingClientRect();
          if (r.top > botMontar) break;
          const p = Number(el.dataset.vpage);
          if (isNaN(p)) continue;
          const meta = st.pages.get(p);
          if (meta && meta.mounted) continue;
          const dist = Math.abs((r.top + r.bottom) / 2 - centroY);
          const enPantalla = r.bottom >= mr.top && r.top <= mr.bottom;
          porMontar.push({el, p, dist, enPantalla, arriba: r.bottom <= mr.top + 4});
        }
      }

      for (let i = 0; i < porDesmontar.length; i++) {
        const [el, p, h] = porDesmontar[i];
        _desmontarPagina(st, el, p, h);
      }

      porMontar.sort((a, b) => a.dist - b.dist);
      let montajes = 0;
      let aplazados = 0;
      for (let i = 0; i < porMontar.length; i++) {
        const {el, p, enPantalla, arriba} = porMontar[i];
        const meta = st.pages.get(p);
        if (meta && meta.items) {
          if (!enPantalla && montajes >= LIMITE_MONTAJES_PASE) {
            // Presupuesto fuera de pantalla agotado: aplazar a la siguiente frame
            // (reparte el parseo de HTML y mantiene el coste por frame acotado).
            // Las páginas visibles NUNCA se aplazan.
            aplazados++;
            continue;
          }
          _montarPagina(st, gridEl, el, p, sec, true, arriba);
          montajes++;
        } else {
          if (enPantalla && el.classList) el.classList.add("vpage-cargando");
          const limiteFetch = enPantalla ? (MAX_FETCH_CONCURRENTES + 2) : MAX_FETCH_CONCURRENTES;
          if (st.enVuelo < limiteFetch) {
            _pedirPagina(st, gridEl, el, p, sec, enPantalla);
          }
        }
      }
      if (aplazados > 0 && !_segundaRondaRaf && typeof requestAnimationFrame === "function") {
        // Segunda ronda en la siguiente frame: las páginas aplazadas se montan
        // sin acumularlas todas en un solo frame de scroll.
        _segundaRondaRaf = requestAnimationFrame(() => {
          _segundaRondaRaf = 0;
          if (sec && sec.isConnected !== false) _actualizarScroll(sec, false);
        });
      }
    }
  }

  function _hibernarScroll(sec) {
    if (!sec || !sec.querySelectorAll) return;
    const listas = sec.querySelectorAll(".vpage-list[data-vscroll]");
    for (let li = 0; li < listas.length; li++) {
      const gridEl = listas[li];
      const st = _scrollGrids.get(gridEl.dataset.vscroll);
      if (!st) continue;
      const vpages = gridEl.children;
      for (let i = 0; i < vpages.length; i++) {
        const el = vpages[i];
        const p = Number(el.dataset.vpage);
        if (isNaN(p)) continue;
        const meta = st.pages.get(p);
        if (meta && meta.mounted) {
          _desmontarPagina(st, el, p, el.offsetHeight || meta.lastH);
        }
      }
    }
  }

  function _limpiarScrollContenedor(sec) {
    if (!sec || !sec.querySelectorAll) return;
    const listas = sec.querySelectorAll(".vpage-list[data-vscroll]");
    for (let li = 0; li < listas.length; li++) {
      const gid = listas[li].dataset.vscroll;
      const st = _scrollGrids.get(gid);
      if (st) st.token = -1;
      _scrollGrids.delete(gid);
    }
  }

  function _refluirScroll(gridEl) {
    if (!gridEl || !gridEl.dataset || !gridEl.dataset.vscroll) return false;
    const st = _scrollGrids.get(gridEl.dataset.vscroll);
    if (!st) return false;
    const W = gridEl.clientWidth || 0;
    if (!W) return true;
    const nuevoTam = _tamThumbActual();
    const nuevasCols = _colsScroll(W);
    const nuevoColW = _colWScroll(W, nuevasCols);
    const nuevoGP = _esGridPerfecto();
    const cambiaAlgo = (nuevasCols !== st.cols)
      || (nuevoGP !== st.gridPerfecto)
      || (Math.abs(nuevoTam - st.tamThumb) >= 1)
      || (Math.abs(W - st.W) >= 2);
    if (!cambiaAlgo) return true;

    const mid = document.getElementById("mid");
    let anclaIdx = 0;
    let estabaEnCabecera = !mid || mid.scrollTop <= 20;
    if (mid && !estabaEnCabecera) {
      const mr = mid.getBoundingClientRect();
      for (let i = 0; i < gridEl.children.length; i++) {
        const el = gridEl.children[i];
        const r = el.getBoundingClientRect();
        if (r.bottom >= mr.top) {
          if (r.top >= mr.top) {
            estabaEnCabecera = true;
          } else {
            const p = Number(el.dataset.vpage) || 0;
            const frac = r.height > 0 ? Math.max(0, Math.min(1, (mr.top - r.top) / r.height)) : 0;
            anclaIdx = Math.min(st.total - 1, Math.floor((p + frac) * st.pageSize));
          }
          break;
        }
      }
    }

    const restaurarAncla = () => {
      if (!mid || estabaEnCabecera || st.total <= 0) return;
      const pDest = Math.min(st.numPages - 1, Math.floor(anclaIdx / st.pageSize));
      const targetEl = gridEl.children[pDest];
      if (!targetEl) return;
      const mr = mid.getBoundingClientRect();
      const tr = targetEl.getBoundingClientRect();
      const fracP = (anclaIdx - pDest * st.pageSize) / Math.max(1, st.pageSize);
      mid.scrollTop = Math.max(0, mid.scrollTop + (tr.top - mr.top) + Math.round(fracP * tr.height));
    };

    const prevGP = st.gridPerfecto;
    const prevCols = st.cols;
    st.W = W;
    st.tamThumb = nuevoTam;
    st.cols = nuevasCols;
    st.colW = nuevoColW;
    st.gridPerfecto = nuevoGP;
    st.pxPorItem = 0;

    const sec = gridEl.closest(".vista") || gridEl.parentElement;
    // En Cuadrícula perfecta, garantizar que pageSize sea múltiplo EXACTO de nuevasCols
    // para que NUNCA quede una fila a medias entre dos páginas.
    if (nuevoGP && st.numPages > 1 && (st.pageSize % nuevasCols !== 0)) {
      const nuevoPS = Math.max(60, Math.min(240, Math.ceil(Math.max(nuevasCols * 12, 120) / nuevasCols) * nuevasCols));
      st.pageSize = nuevoPS;
      st.numPages = Math.max(1, Math.ceil(st.total / nuevoPS));
      st.pages.clear();
      st.lru = [];
      st.enVuelo = 0;
      st.token = Date.now() + Math.random();
      const trozos = [];
      for (let p = 0; p < st.numPages; p++) {
        trozos.push(`<div class="vpage" data-vpage="${p}" data-mounted="0" style="height:${_estAlturaPagina(st, p)}px"></div>`);
      }
      gridEl.innerHTML = trozos.join("");
      restaurarAncla();
      if (sec) _actualizarScroll(sec, true);
      return true;
    }

    const soloAjusteGridCss = (nuevoGP && prevGP);
    for (let i = 0; i < gridEl.children.length; i++) {
      const el = gridEl.children[i];
      const p = Number(el.dataset.vpage);
      const meta = st.pages.get(p);
      if (meta && meta.mounted && meta.items) {
        if (soloAjusteGridCss) {
          // En Cuadrícula perfecta basta actualizar grid-template-columns: CERO destrucción DOM ni parpadeo.
          const vg = el.querySelector(":scope > .vpage-grid");
          if (vg) {
            if (nuevasCols !== prevCols) vg.style.gridTemplateColumns = `repeat(${nuevasCols},minmax(0,1fr))`;
          } else {
            _refluirPaginaReusandoDom(el, st, meta.items, p);
          }
        } else {
          _refluirPaginaReusandoDom(el, st, meta.items, p);
        }
        el.style.height = "";
        const hReal = el.offsetHeight || _estAlturaPagina(st, p);
        meta.lastH = hReal;
        if (!st.pxPorItem && p < st.numPages - 1 && meta.items.length) {
          st.pxPorItem = hReal / meta.items.length;
        }
        if (typeof global.S === "object" && global.S && !global.S.thumbsBase && sec && typeof global.observarThumbs === "function") {
          global.observarThumbs(el, sec);
        }
      } else {
        const est = _estAlturaPagina(st, p);
        if (meta) meta.lastH = 0;
        el.style.height = `${est}px`;
      }
    }
    restaurarAncla();
    if (sec) _actualizarScroll(sec, true);
    return true;
  }

  function _quitarItemsScroll(gridEl, idSet) {
    if (!gridEl || !gridEl.dataset || !gridEl.dataset.vscroll) return false;
    const st = _scrollGrids.get(gridEl.dataset.vscroll);
    if (!st) return false;
    const sec = gridEl.closest(".vista") || gridEl.parentElement;
    const mid = document.getElementById("mid");
    const prevY = mid ? mid.scrollTop : 0;

    let primeraAfectada = st.numPages;
    for (const [p, meta] of st.pages.entries()) {
      if (!meta || !meta.items) continue;
      const antes = meta.items.length;
      meta.items = meta.items.filter(it => !idSet.has(Number(it.id)));
      if (meta.items.length !== antes && p < primeraAfectada) primeraAfectada = p;
    }
    st.total = Math.max(0, st.total - idSet.size);
    const nuevoNumPages = Math.max(0, Math.ceil(st.total / st.pageSize));
    st.token = Date.now() + Math.random();
    st.enVuelo = 0;

    _recortarPaginasFinales(st, gridEl, nuevoNumPages);

    const desde = Math.min(primeraAfectada, nuevoNumPages);
    for (let p = desde; p < nuevoNumPages; p++) {
      const el = gridEl.children[p];
      const meta = st.pages.get(p);
      if (meta) {
        if (meta.mounted && el) {
          el.innerHTML = _renderPaginaHtml(st, meta.items || [], p);
        }
        meta.items = null;
        meta.fetching = false;
        meta.mounted = false;
        if (el) {
          const h = el.offsetHeight || _estAlturaPagina(st, p);
          el.style.height = `${h}px`;
          el.dataset.mounted = "0";
        }
      }
    }
    if (mid) mid.scrollTop = Math.min(prevY, Math.max(0, mid.scrollHeight - mid.clientHeight));
    if (sec) _actualizarScroll(sec, true);
    return true;
  }

  function _irArribaScroll(sec) {
    const mid = document.getElementById("mid");
    if (!mid) return;
    _yendoArribaHasta = Date.now() + 900;
    if (mid.scrollTop > 2200 || typeof mid.scrollTo !== "function") {
      // Desde muy abajo: salto directo instantáneo a 0 (nunca se corta a mitad de camino)
      mid.scrollTop = 0;
      if (sec) _actualizarScroll(sec, true);
      if (typeof requestAnimationFrame === "function") {
        requestAnimationFrame(() => {
          mid.scrollTop = 0;
          if (sec) _actualizarScroll(sec, true);
        });
      }
      return;
    }
    mid.scrollTo({top: 0, behavior: "smooth"});
    setTimeout(() => {
      if (mid.scrollTop > 2 && Date.now() <= _yendoArribaHasta + 200) {
        mid.scrollTop = 0;
        if (sec) _actualizarScroll(sec, true);
      }
    }, 650);
  }

  function _ordenVisualScroll(gridEl) {
    if (!gridEl || !gridEl.dataset || !gridEl.dataset.vscroll) return null;
    const st = _scrollGrids.get(gridEl.dataset.vscroll);
    if (!st) return null;
    const cargadas = [];
    for (const [p, meta] of st.pages.entries()) {
      if (meta && Array.isArray(meta.items) && meta.items.length) cargadas.push([p, meta.items]);
    }
    cargadas.sort((a, b) => a[0] - b[0]);
    const ids = [];
    for (let i = 0; i < cargadas.length; i++) {
      const arr = cargadas[i][1];
      for (let j = 0; j < arr.length; j++) ids.push(Number(arr[j].id));
    }
    return ids;
  }

  function _asegurarVecinaVisor(gridEl, visorId, paso = 1) {
    if (!gridEl || !gridEl.dataset || !gridEl.dataset.vscroll) return null;
    const st = _scrollGrids.get(gridEl.dataset.vscroll);
    if (!st) return null;
    let pagActual = -1;
    for (const [p, meta] of st.pages.entries()) {
      if (meta && Array.isArray(meta.items) && meta.items.some(it => Number(it.id) === Number(visorId))) {
        pagActual = p;
        break;
      }
    }
    if (pagActual < 0) return null;
    const pSig = pagActual + (paso >= 0 ? 1 : -1);
    if (pSig < 0 || pSig >= st.numPages) return null;
    const metaSig = st.pages.get(pSig);
    if (metaSig && metaSig.items) return null;
    const tok = st.token;
    return Promise.resolve()
      .then(() => st.fetchPage(pSig * st.pageSize, st.pageSize))
      .then(items => {
        if (tok !== st.token) return;
        const arr = Array.isArray(items) ? items : [];
        st.pages.set(pSig, {items: arr, mounted: false, lastH: _estAlturaPagina(st, pSig), fetching: false});
        if (global.S && global.S.itemsPorId && typeof global.S.itemsPorId.set === "function") {
          for (let i = 0; i < arr.length; i++) global.S.itemsPorId.set(arr[i].id, arr[i]);
        }
        _tocarLru(st, pSig);
      })
      .catch(() => {});
  }

  function _esScrollGrid(gridEl) {
    return !!(gridEl && gridEl.dataset && gridEl.dataset.vscroll && _scrollGrids.has(gridEl.dataset.vscroll));
  }

  global.VisionAIScroll = {
    crearHtml: _crearHtmlScroll,
    actualizar: _actualizarScroll,
    hibernar: _hibernarScroll,
    limpiarContenedor: _limpiarScrollContenedor,
    refluir: _refluirScroll,
    ajustarAnchoVivo: _ajustarAnchoVivoScroll,
    quitarItems: _quitarItemsScroll,
    irArriba: _irArribaScroll,
    ordenVisual: _ordenVisualScroll,
    asegurarVecinaVisor: _asegurarVecinaVisor,
    esScrollGrid: _esScrollGrid,
  };
})(typeof window !== "undefined" ? window : globalThis);
