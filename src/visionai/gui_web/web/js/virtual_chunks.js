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

  function _asegurarRoVgrid() {
    if (_roVgrid || typeof ResizeObserver !== "function") return _roVgrid;
    _roVgrid = new ResizeObserver(entries => {
      for (let i = 0; i < entries.length; i++) {
        const w = entries[i].target;
        if (w && w.isConnected && w.offsetParent !== null) {
          _reagruparUnVgrid(w);
        }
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

  function _colsParaVgrid(anchoRef = 0) {
    const thumbW = Math.max(90, Number((global.S && global.S.tamThumb) || 220));
    let W = Number(anchoRef) || 0;
    if (!W) {
      const mid = document.getElementById("mid");
      if (mid && mid.clientWidth) W = Math.max(240, mid.clientWidth - 48);
    }
    if (!W) W = 1040;
    return Math.max(1, Math.floor((W + VGRID_GAP) / (thumbW + VGRID_GAP)));
  }

  function _estimarAltura(meta) {
    if (meta.tipo === "vgrid") {
      const n = (meta.items || []).length;
      const cols = Math.max(1, meta.vcols || _colsParaVgrid(meta.colW));
      return Math.max(120, Math.ceil(n / cols) * 250);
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
    const bloques = [];
    for (let i = 0; i < items.length; i += CHUNK_SIZE) {
      const trozo = items.slice(i, i + CHUNK_SIZE);
      const cid = registrarChunk(gridId, trozo, renderItem, colW, "mcol");
      bloques.push(
        `<div class="mcol-chunk" data-cid="${cid}" data-mounted="1">` +
        trozo.map(renderItem).join("") +
        `</div>`
      );
    }
    return bloques.join("");
  }

  function anexarChunkEnColumna(colEl, gridId, items, renderItem, colW, rootThumb) {
    if (!colEl || !items || !items.length) return;
    for (let i = 0; i < items.length; i += CHUNK_SIZE) {
      const trozo = items.slice(i, i + CHUNK_SIZE);
      const cid = registrarChunk(gridId, trozo, renderItem, colW, "mcol");
      const div = document.createElement("div");
      div.className = "mcol-chunk";
      div.dataset.cid = cid;
      div.dataset.mounted = "1";
      div.innerHTML = trozo.map(renderItem).join("");
      colEl.appendChild(div);
      if (typeof global.S === "object" && global.S && !global.S.thumbsBase && rootThumb && typeof global.observarThumbs === "function") {
        global.observarThumbs(div, rootThumb);
      }
    }
  }

  function crearHtmlGridUniforme(gridId, items, renderItem, _chunkHint = 36, gridClase = "grid-cards", anchoRef = 0) {
    limpiarGrid(gridId);
    if (!items || !items.length) return "";
    const cols = _colsParaVgrid(anchoRef);
    const tam = Math.max(cols * VGRID_FILAS_POR_CHUNK, cols * 2);
    _vgridConfig.set(String(gridId), {cols, gridClase, renderItem});
    const bloques = [];
    for (let i = 0; i < items.length; i += tam) {
      const trozo = items.slice(i, i + tam);
      const cid = registrarChunk(gridId, trozo, renderItem, anchoRef || 960, "vgrid", {vcols: cols, gridClase});
      bloques.push(
        `<div class="vgrid-chunk ${gridClase}" data-cid="${cid}" data-mounted="1">` +
        trozo.map(renderItem).join("") +
        `</div>`
      );
    }
    return `<div class="vgrid-wrap" data-vgrid="${gridId}" data-vcols="${cols}" data-vclase="${gridClase}" style="--vgrid-cols:${cols}">${bloques.join("")}</div>`;
  }

  function _reconstruirVgridWrap(wrapEl, gridId, todosItems, renderItem, gridClase, rootThumb) {
    const cols = _colsParaVgrid(wrapEl.clientWidth || 0);
    const tam = Math.max(cols * VGRID_FILAS_POR_CHUNK, cols * 2);
    limpiarGrid(gridId);
    _vgridConfig.set(String(gridId), {cols, gridClase, renderItem});
    wrapEl.dataset.vcols = String(cols);
    wrapEl.style.setProperty("--vgrid-cols", String(cols));
    const bloques = [];
    for (let i = 0; i < todosItems.length; i += tam) {
      const trozo = todosItems.slice(i, i + tam);
      const cid = registrarChunk(gridId, trozo, renderItem, wrapEl.clientWidth || 960, "vgrid", {vcols: cols, gridClase});
      bloques.push(
        `<div class="vgrid-chunk ${gridClase}" data-cid="${cid}" data-mounted="1">` +
        trozo.map(renderItem).join("") +
        `</div>`
      );
    }
    wrapEl.innerHTML = bloques.join("");
    actualizarVista(rootThumb || wrapEl.parentElement || wrapEl, true);
  }

  function _reagruparUnVgrid(w) {
    if (!w || w.offsetParent === null) return;
    const gid = w.dataset.vgrid;
    const cfg = _vgridConfig.get(gid);
    if (!cfg) return;
    const colsNuevas = _colsParaVgrid(w.clientWidth || 0);
    const colsViejas = Number(w.dataset.vcols || cfg.cols || 0);
    w.style.setProperty("--vgrid-cols", String(colsNuevas));
    if (colsNuevas === colsViejas) return;
    const todos = [];
    const chunks = w.querySelectorAll(":scope > .vgrid-chunk[data-cid]");
    for (let j = 0; j < chunks.length; j++) {
      const meta = _metaPorCid.get(chunks[j].dataset.cid);
      if (meta && meta.items) {
        for (let k = 0; k < meta.items.length; k++) todos.push(meta.items[k]);
      }
    }
    if (!todos.length) return;
    _reconstruirVgridWrap(w, gid, todos, cfg.renderItem, cfg.gridClase, w.closest(".vista") || w.parentElement);
  }

  function anexarGridUniforme(wrapEl, gridId, items, renderItem, _chunkHint = 36, gridClase = "folder-grid", rootThumb = null) {
    if (!wrapEl || !items || !items.length) return;
    const cols = _colsParaVgrid(wrapEl.clientWidth || 0);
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
    observarVgrids(sec);
    _restaurarImgsHibernadas(sec);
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
      if (!meta.items.length) {
        el.remove();
        _metaPorCid.delete(meta.cid);
      } else if (!meta.mounted && meta.lastH > 0 && meta.items.length !== antes) {
        meta.lastH = Math.max(24, Math.round(meta.lastH * (meta.items.length / antes)));
        el.style.height = `${meta.lastH}px`;
      }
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
    ordenVisualGrid,
    estadisticas,
  };
})(typeof window !== "undefined" ? window : globalThis);
