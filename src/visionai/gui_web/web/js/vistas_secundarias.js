"use strict";
/* ============================================================================
   Saturn — Vistas secundarias: Álbumes, Duplicados, Papelera e Informe
   (web/js/vistas_secundarias.js)
   ========================================================================== */

/* ============================ VISTA: ÁLBUMES ================================ */
let paginaAlbum = false;
async function renderAlbumes() {
  const vigente = arguments[0] || (() => S.vista === "albumes");
  const sec = $("#v-albumes");
  if (!sec) return;
  if (!S.alb.abierto) {
    const albums = await safe("albums_lista") || [];
    if (!vigente()) return;
    S.alb.lista = albums;
    const vivos = new Set(albums.map(a => Number(a.id)));
    S.alb.sel = new Set(Array.from(S.alb.sel).filter(id => vivos.has(id)));
    const msA = (S.alb.modoSel || S.alb.sel.size > 0) ? " modo-sel" : "";
    const tarjetas = albums.map(a => {
      const selA = S.alb.sel.has(Number(a.id)) ? " sel" : "";
      return `<div class="card-t glass album-card${selA}${msA}" data-accion="album-abrir" data-id="${a.id}" data-n="${esc(a.nombre)}" role="button" tabindex="0" title="Abrir álbum «${esc(a.nombre)}»">` +
        `<span class="cbx" data-accion="album-sel-toggle" data-id="${a.id}" title="Seleccionar álbum">${ic("check")}</span>` +
        `<div class="cover" data-thumb-wrap="${a.portada_id || ""}">` +
        (a.portada_id ? `<img ${attrsThumb(a.portada_id)} alt="">` : `<span class="ph-na">${ic("book")}</span>`) +
        `</div><div class="card-t-info"><b>${esc(a.nombre)}</b><span>${a.n} foto${a.n === 1 ? "" : "s"}</span></div>` +
        `<div class="card-t-acc">` +
        `<button class="mini" data-accion="album-renombrar" data-id="${a.id}" data-n="${esc(a.nombre)}" title="Renombrar">${ic("edit")}</button>` +
        `<button class="mini danger" data-accion="album-borrar" data-id="${a.id}" title="Borrar">${ic("trash")}</button>` +
        `</div></div>`;
    }).join("");
    sec.innerHTML =
      `<div id="albIndiceVista">` +
      `<div class="greet"><div class="gtext"><h1>Álbumes</h1><p>Colecciones virtuales: las fotos nunca se mueven. Haz clic en un álbum para abrir sus archivos aquí mismo o selecciona varios para eliminarlos.</p></div>` +
      `<div class="row-der" style="gap:8px;flex-wrap:wrap">` +
      (albums.length ? `<button class="chip ${S.alb.modoSel ? "on" : ""}" data-accion="album-modo-sel" title="Seleccionar varios álbumes para eliminarlos">${ic("check")} Seleccionar</button>` : "") +
      `<button class="btn pri" data-accion="album-nuevo">${ic("plus")} Nuevo álbum</button></div></div>` +
      (albums.length ? sliderTamHtml("Tamaño de las tarjetas de álbumes") : "") +
      (albums.length
        ? `<div class="grid-cards">${tarjetas}</div>`
        : vacio("book", "Sin álbumes", "Crea uno y añade fotos desde la galería (selección → Álbum).")) +
      `</div>` +
      `<div id="albAbiertaVista" hidden></div>`;
    cablearSliderTam($("#albIndiceVista"));
    pintaSelAlb();
    return;
  }

  // Modo álbum abierto: vive en #albAbiertaVista sin destruir #albIndiceVista
  // (mismo patrón que Carpetas y Personas, sin redirigir a Galería).
  const aAb = S.alb.abierto;
  const af = Object.assign({}, S.alb.filtros);
  const albIdSnap = aAb.id;
  const r = await safe("listar", {
    album_id: albIdSnap,
    favorito: !!af.favorito,
    video: !!af.video,
    imagen: !!af.imagen,
    orden: af.orden || "recientes",
    limite: loteInicialGrid("grid-album"),
    offset: 0,
  });
  if (!vigente()) return;
  let contAb = $("#albAbiertaVista");
  let contInd = $("#albIndiceVista");
  if (!contAb) {
    sec.innerHTML = `<div id="albIndiceVista" hidden></div><div id="albAbiertaVista"></div>`;
    contInd = $("#albIndiceVista");
    contAb = $("#albAbiertaVista") || sec;
  }
  if (contInd) {
    if (window.VisionAIVirtual && !contInd.hidden) window.VisionAIVirtual.hibernarVista(contInd);
    contInd.hidden = true;
  }
  contAb.hidden = false;
  if (!r) { contAb.innerHTML = vacio("alert", "No se pudieron cargar los archivos de este álbum"); return; }
  S.alb.items = r.items || [];
  S.alb.total = Number(r.total || 0);
  S.itemsPorId = new Map(S.alb.items.map(it => [it.id, it]));
  albCols = null;
  const ORDENES_ALB = [["recientes", "Recientes"], ["anadidos", "Añadidos"], ["nombre", "Nombre"], ["antiguas", "Antiguas"], ["peso", "Mayor peso"], ["peso_asc", "Menor peso"]];
  const ordTxt = (ORDENES_ALB.find(([v]) => v === af.orden) || ORDENES_ALB[0])[1];
  const ordSel = `<span class="dd"><button class="chip dd-btn" data-accion="dd-orden" aria-haspopup="listbox" aria-expanded="false">${esc(ordTxt)} ${ic("chev")}</button>` +
    `<div class="dd-menu" role="listbox" hidden>` +
    ORDENES_ALB.map(([v, t]) => `<button class="dd-opt ${af.orden === v ? "on" : ""}" data-accion="album-orden-sel" data-v="${v}" role="option" aria-selected="${af.orden === v}">${esc(t)}${af.orden === v ? ic("check") : ""}</button>`).join("") +
    `</div></span>`;
  const W = anchoMedible("grid-album");
  const vHtmlAlb = S.alb.total > 0
    ? construirGridVirtual(
        "grid-album",
        S.alb.items,
        S.alb.total,
        W,
        figFoto,
        (offset, limite) => safe("listar", {
          album_id: albIdSnap,
          favorito: !!af.favorito,
          video: !!af.video,
          imagen: !!af.imagen,
          orden: af.orden || "recientes",
          limite,
          offset,
          omitir_total: true,
        }).then(res => (res && Array.isArray(res.items) ? res.items : null))
      )
    : null;
  const cuerpo = S.alb.total === 0
    ? vacio("book", "Sin archivos con estos filtros",
        (af.favorito || af.video || af.imagen)
          ? "Prueba limpiando los filtros de este álbum."
          : "Este álbum está vacío. Añade fotos o vídeos desde la galería o desde Carpetas.")
    : (vHtmlAlb || (
        (construirMasonryAlbum(S.alb.items, W) ||
          `<div class="masonry" id="grid-album">${S.alb.items.map(figFoto).join("")}</div>`) +
        (S.alb.items.length < S.alb.total
          ? sentinelHtml("album", "album-mas", S.alb.total - S.alb.items.length, "archivos")
          : "")
      ));
  const nSel = S.sel.size;
  contAb.innerHTML =
    `<div class="greet carp-head"><div class="gtext">` +
    `<div class="carp-crumb"><button class="mini" data-accion="album-volver">${ic("chevl")} Todos los álbumes</button>` +
    `<span class="cnt-pill">${num(S.alb.total)} archivo${S.alb.total === 1 ? "" : "s"}</span></div>` +
    `<h1>${esc(aAb.nombre)}</h1>` +
    `<p>Colección virtual: tus archivos nunca se mueven ni duplican en el disco.</p></div>` +
    `<div class="row-der">` +
    `<button class="btn sm" data-accion="album-renombrar" data-id="${aAb.id}" data-n="${esc(aAb.nombre)}">${ic("edit")} Renombrar</button>` +
    `<button class="btn sm danger" data-accion="album-borrar" data-id="${aAb.id}">${ic("trash")} Eliminar álbum</button>` +
    `</div></div>` +
    `<div class="filtros">` +
    `<button class="chip ${af.favorito ? "on" : ""}" data-accion="album-fil-fav">${ic("heart")} Favoritas</button>` +
    `<button class="chip ${af.video ? "on" : ""}" data-accion="album-fil-video">${ic("film")} Vídeos</button>` +
    `<button class="chip ${af.imagen ? "on" : ""}" data-accion="album-fil-imagen">${ic("image")} Imágenes</button>` +
    ordSel +
    `<button class="chip ${S.modoSel ? "on" : ""}" data-accion="modo-sel" title="Seleccionar fotos o vídeos">${ic("check")} Seleccionar</button>` +
    `<button class="chip" id="btnAlbQuitarSel" data-accion="album-quitar-sel" ${nSel ? "" : "hidden"} title="Quitar los archivos seleccionados de este álbum (no borra archivos del disco)">${ic("minus")} Quitar del álbum (${num(nSel)})</button>` +
    `</div>` +
    (S.alb.total > 0 ? sliderTamHtml("Tamaño de las miniaturas", true) : "") +
    cuerpo;
  pintaSel();
  pintaSelAlb();
  cablearSliderTam(contAb);
  if (!($("#grid-album") && window.VisionAIScroll && window.VisionAIScroll.esScrollGrid($("#grid-album")))) {
    actualizarReservaScroll(contAb, "grid-album", S.alb.items.length, S.alb.total, true);
    observarScrollInfinito(contAb);
  } else {
    soltarScrollInfinito();
    window.VisionAIScroll.actualizar(contAb, true);
  }
  observarThumbs(contAb);
}

async function cargarMasAlbum() {
  if (S.vista !== "albumes" || !S.alb.abierto || paginaAlbum || S.alb.items.length >= S.alb.total) return;
  paginaAlbum = true;
  try {
    const af = S.alb.filtros;
    const r = await safe("listar", {
      album_id: S.alb.abierto.id,
      favorito: !!af.favorito,
      video: !!af.video,
      imagen: !!af.imagen,
      orden: af.orden || "recientes",
      limite: loteParaScroll(),
      offset: S.alb.items.length,
      omitir_total: true,
      cursor: _cursorParaLista(S.alb.items, af.orden),
    });
    if (!r || S.vista !== "albumes" || !S.alb.abierto) return;
    const nuevos = r.items || [];
    const grid = $("#grid-album");
    if (!grid || !nuevos.length) return;
    S.alb.items = S.alb.items.concat(nuevos);
    for (const it of nuevos) S.itemsPorId.set(it.id, it);
    const enColumnas = esModoColumnas(grid) && anadirAColumnasAlbum(grid, nuevos);
    if (!enColumnas) anadirBloqueLote(grid, nuevos);
    const padre = grid.parentElement;
    const viejo = padre && padre.querySelector && padre.querySelector(".row-c");
    if (viejo && viejo.remove) viejo.remove();
    const reserva = padre && padre.querySelector && padre.querySelector(":scope > .scroll-reserva");
    if (S.alb.items.length < S.alb.total && padre) {
      const resto = document.createElement("div");
      resto.className = "row-c scroll-sentinel";
      if (resto.dataset) resto.dataset.sentinel = "album";
      resto.innerHTML = `<button class="btn sm ghost" data-accion="album-mas">Cargando más… (${num(S.alb.total - S.alb.items.length)} archivos restantes)</button>`;
      if (reserva) padre.insertBefore(resto, reserva);
      else padre.appendChild(resto);
    }
    const contAb = $("#albAbiertaVista") || $("#v-albumes");
    actualizarReservaScroll(contAb, "grid-album", S.alb.items.length, S.alb.total, false);
    observarScrollInfinito(contAb, true);
    if (nuevos.length && S.alb.items.length < S.alb.total) programarCatchupScroll();
  } finally {
    paginaAlbum = false;
  }
}

/* ============================ VISTA: PERSONAS ===============================
   Implementada en el módulo dedicado `web/js/personas.js`. */

/* ============================ VISTA: DUPLICADOS ============================= */
/* info de un miembro duplicado (punto 4): calidad + (si es vídeo) duración y
   resolución, para que la comparación video↔video sea decisionable */
function fmtDur(s) {
  s = Math.round(Number(s) || 0);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), ss = s % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(ss).padStart(2, "0")}`
           : `${m}:${String(ss).padStart(2, "0")}`;
}
function infoDup(m) {
  const cal = `calidad ${(m.score ?? 0).toFixed(2)}`;
  const tam = m.bytes > 0 ? ` · ${bytes(m.bytes)}` : "";
  if (!m.video) return cal + tam;
  return `Vídeo${m.duracion ? " · " + fmtDur(m.duracion) : ""}` +
         (m.ancho && m.alto ? ` · ${m.ancho}×${m.alto}` : "") + tam + ` · ${cal}`;
}

function fmtEspacioGB(b) {
  const n = Math.max(0, Number(b) || 0);
  const gb = n / (1024 * 1024 * 1024);
  if (gb >= 1) return `${gb.toFixed(2)} GB`;
  if (n >= 1024 * 1024) return `${bytes(n)} (${gb.toFixed(2)} GB)`;
  return `${bytes(n)} (0.00 GB)`;
}

function _sumarBytesUnicos(miembros) {
  const vistos = new Set();
  let total = 0;
  for (const m of miembros) {
    const fid = m && m.file_id;
    if (fid != null) {
      if (vistos.has(fid)) continue;
      vistos.add(fid);
    }
    total += Math.max(0, Number(m && m.bytes) || 0);
  }
  return total;
}

/* paginación de duplicados (punto 6): con >1500 grupos el DOM no puede
   renderizarse de golpe — DUPS_PAGINA grupos por lote, botón «Cargar más» y
   carga automática cuando el sentinel se acerca al viewport. */
const DUPS_PAGINA = 40;
let sentinelDups = null;
const ioDups = new IntersectionObserver(es => {
  if (S.vista === "duplicados" && es.some(e => e.isIntersecting && e.target === sentinelDups && e.target.isConnected)) cargarMasDups();
}, {rootMargin: "600px"});
function soltarDups() { sentinelDups = null; ioDups.disconnect(); ioDups.takeRecords(); }

/* Carga el siguiente lote de grupos SIN re-renderizar la vista (punto 6):
   sólo se añaden las tarjetas nuevas al DOM y se actualiza el contador.
   La invocan el botón «Cargar más» (manejarAccion) y el IntersectionObserver
   ioDups. Es síncrona hasta el final (sin awaits): dos disparos rápidos no
   duplican tarjetas. */
function _normCarp(r) {
  return String(r || "").trim().replace(/[\\/]+$/, "").toLowerCase();
}
function _cargarDupsExcluidas() {
  try {
    if (window.localStorage) {
      const raw = localStorage.getItem("visionai_dups_excluidas");
      if (raw) {
        const arr = JSON.parse(raw);
        if (Array.isArray(arr)) S.dupsExcluidas = new Set(arr.map(_normCarp).filter(Boolean));
      }
    }
  } catch (_) {}
}
function _guardarDupsExcluidas() {
  try {
    if (window.localStorage) {
      localStorage.setItem("visionai_dups_excluidas", JSON.stringify(Array.from(S.dupsExcluidas)));
    }
  } catch (_) {}
}
function _dupsConCarpetasActivas() {
  const todos = ((S.dups || {}).grupos) || [];
  if (!S.dupsExcluidas || S.dupsExcluidas.size === 0) return todos;
  const esModoCarp = Boolean(S.dups && S.dups.fuente === "carpeta" && S.dups.carpeta_origen);
  const out = [];
  for (const g of todos) {
    const miembros = (g.miembros || []).filter(m => {
      const c = _normCarp(m.carpeta || (m.path ? m.path.replace(/[\\/][^\\/]+$/, "") : ""));
      return !c || !S.dupsExcluidas.has(c);
    });
    if (esModoCarp && !(miembros.some(m => m.en_origen) && miembros.some(m => !m.en_origen))) {
      continue;
    }
    if (miembros.length >= 2) {
      const tieneMejor = miembros.some(m => m.mejor);
      const ms = tieneMejor ? miembros : miembros.map((m, idx) => Object.assign({}, m, {mejor: idx === 0}));
      out.push(Object.assign({}, g, {miembros: ms}));
    }
  }
  return out;
}

function dupsFiltrados() {
  const todos = _dupsConCarpetasActivas();
  if (S.dupsFiltro === "exacto") return todos.filter(g => g.tipo === "exacto");
  if (S.dupsFiltro === "similar") return todos.filter(g => g.tipo !== "exacto");
  return todos;
}

function cargarMasDups() {
  if (S.vista !== "duplicados") return;
  const grupos = dupsFiltrados();
  const lista = $("#dupsLista");
  if (!lista) return renderVista("duplicados");
  S.dupsPag += DUPS_PAGINA;
  const nuevos = grupos.slice(lista.children.length, S.dupsPag);
  if (!nuevos.length) return;
  anexarThumbs(lista, nuevos.map(pintaGrupoDup).join(""), $("#v-duplicados"));
  const restante = grupos.length - lista.children.length;
  const mas = $(".dups-mas");
  if (restante <= 0) {
    if (mas) mas.remove();
    soltarDups();
  } else if (mas) {
    mas.querySelector("button").textContent =
      `Cargar más (${restante} grupo${restante === 1 ? "" : "s"} restantes)`;
  }
}

/* tarjeta de un grupo de duplicados (la usan el render inicial y «Cargar más») */
function pintaGrupoDup(g) {
  const esModoCarp = Boolean(S.dups && S.dups.fuente === "carpeta" && S.dups.carpeta_origen);
  const idsGrupo = (g.miembros || []).map(m => m.file_id);
  const miembros = g.miembros.map(m => {
    const carpTag = esModoCarp
      ? (m.en_origen
          ? `<span class="dup-loc orig">${ic("shield")} En carpeta protegida</span>`
          : `<span class="dup-loc otra" title="${esc(m.carpeta || m.path || "")}">${ic("folder")} ${esc(m.carpeta || "Otra carpeta")}</span>`)
      : (m.carpeta ? `<span class="dup-loc mono" title="${esc(m.carpeta)}">${esc(m.carpeta)}</span>` : "");
    return `<figure class="dup-m ${m.mejor ? "mejor" : ""}">` +
      `<div class="cover" data-accion="dup-ver" data-g="${g.grupo}" data-id="${m.file_id}" data-ids="${idsGrupo.join(",")}" title="Ver en grande — las flechas recorren solo este grupo y puedes elegir cuál conservar">${ic("eye")}` +
      `${m.video ? `<span class="dup-vid">${ic("film")}${fmtDur(m.duracion)}</span>` : ""}` +
      `<img ${attrsThumb(m.file_id)} alt=""></div>` +
      `<figcaption><b>${esc(m.nombre)}</b><span>${infoDup(m)}</span>${carpTag}</figcaption>` +
      `<div class="dup-btns">` +
      (m.mejor
        ? `<span class="mini on" title="Esta es la copia que se conservará; las demás copias del grupo irán a la papelera si pulsas Papelar el resto">${ic("check")} ${g.elegida_id === m.file_id ? "Elegida" : (m.en_origen ? "Protegida" : "Conservar esta")}</span>`
        : `<button class="mini keep-pick" data-accion="dups-elegir" data-g="${g.grupo}" data-id="${m.file_id}" title="Elegir esta foto o vídeo como la copia a conservar; las demás copias del grupo podrán ir a la papelera">${ic("check")} Conservar esta</button>`) +
      `<button class="mini" data-accion="dups-miembro-conservar" data-id="${m.file_id}" title="Este archivo NO es duplicado (la IA se equivocó): queda marcado «no duplicado» y no volverá a agruparse ni tras re-escanear. Reevaluable en «Excepciones conservadas».">${ic("shield")} No es duplicado</button>` +
      (m.mejor ? "" : `<button class="mini danger" data-accion="dups-miembro" data-id="${m.file_id}" data-n="${esc(m.nombre)}" title="Enviar solo este archivo a la papelera (recuperable 30 días)">${ic("trash")} Papelera</button>`) +
      `</div></figure>`;
  }).join("");
  const restoMiembros = esModoCarp && !g.elegida_id
    ? g.miembros.filter(m => !m.en_origen)
    : g.miembros.filter(m => !m.mejor);
  const resto = restoMiembros.map(m => m.file_id);
  const bytesResto = _sumarBytesUnicos(restoMiembros);
  const sufBytes = bytesResto > 0 ? ` · ${bytes(bytesResto)}` : "";
  const esExacto = g.tipo === "exacto";
  const badgeTipo = esExacto
    ? `<span class="dup-badge exacto">Copia exacta · SHA-256</span>`
    : `<span class="dup-badge similar">Visualmente similar · DINOv2</span>`;
  const txtResto = esModoCarp && !g.elegida_id
    ? `Papelar de otras carpetas (${resto.length}${sufBytes})`
    : `Papelar el resto (${resto.length}${sufBytes})`;
  return `<div class="card glass dup-card" data-dup-grupo="${g.grupo}">${badgeTipo}<div class="dup-grid">${miembros}</div>` +
    (resto.length
      ? `<div class="row-der"><button class="btn danger sm" data-accion="dups-grupo" data-ids="${resto.join(",")}" title="Conserva la copia marcada en verde y envía las otras copias de este grupo a la papelera (recuperables 30 días).">${ic("trash")} ${txtResto}</button></div>`
      : "") +
    `</div>`;
}

async function renderDuplicados(vigente = () => S.vista === "duplicados") {
  _cargarDupsExcluidas();
  const d = await safe("duplicados");
  if (!vigente()) return;
  const ex = await safe("dups_excepciones");
  if (!vigente()) return;
  S.dups = d;
  const gruposBrutos = (d && d.grupos) || [];
  const grupos = _dupsConCarpetasActivas();
  const excepciones = (ex && ex.excepciones) || [];
  S.dupsPag = DUPS_PAGINA;
  soltarDups();
  const esModoCarp = Boolean(d && d.fuente === "carpeta" && d.carpeta_origen);
  const esModoCarpInt = Boolean(d && d.fuente === "carpeta_interna" && d.carpeta_origen);
  // Fase 5.4: el botón masivo «Papelera solo exactos» SOLO actúa sobre copias exactas (SHA-256)
  const miembrosTodosResto = grupos.flatMap(
    g => (g.miembros || []).filter(m => (esModoCarp && !g.elegida_id) ? !m.en_origen : !m.mejor)
  );
  const miembrosExactosResto = grupos
    .filter(g => g.tipo === "exacto")
    .flatMap(g => (g.miembros || []).filter(m => (esModoCarp && !g.elegida_id) ? !m.en_origen : !m.mejor));
  const miembrosOtrasCarpetas = esModoCarp
    ? grupos.flatMap(g => (g.miembros || []).filter(m => !m.en_origen))
    : [];
  const todosExactosResto = Array.from(new Set(miembrosExactosResto.map(m => m.file_id)));
  const todosOtrasCarpetas = Array.from(new Set(miembrosOtrasCarpetas.map(m => m.file_id)));
  const bytesTodosLibera = _sumarBytesUnicos(miembrosTodosResto);
  const bytesExactosLibera = _sumarBytesUnicos(miembrosExactosResto);
  const bytesOtrasLibera = _sumarBytesUnicos(miembrosOtrasCarpetas);
  const nExactos = grupos.filter(g => g.tipo === "exacto").length;
  const nSimilares = grupos.length - nExactos;
  if (S.dupsFiltro === "exacto" && nExactos === 0) S.dupsFiltro = "todos";
  if (S.dupsFiltro === "similar" && nSimilares === 0) S.dupsFiltro = "todos";
  const visibles = dupsFiltrados();
  const fuente = d && d.fuente === "manifest" ? "última indexación"
    : (esModoCarp ? `carpeta protegida «${d.carpeta_origen}» (en el resto de la biblioteca)`
      : (esModoCarpInt ? `duplicados dentro de «${d.carpeta_origen}»` : "análisis bajo demanda"));
  const resumenEspacio = grupos.length
    ? ` · <b>Espacio a liberar al borrar todos los duplicados: ${esc(fmtEspacioGB(bytesTodosLibera))}</b>` +
      (nExactos > 0 && nSimilares > 0 ? ` (${esc(fmtEspacioGB(bytesExactosLibera))} en copias exactas)` : "")
    : "";
  const restantes = visibles.length - Math.min(S.dupsPag, visibles.length);
  const exclArr = Array.from(S.dupsExcluidas || []);
  const exclHtml = exclArr.length
    ? `<div class="dup-excl-bar">` +
      `<span class="mu" style="font-size:11.5px">Carpetas deseleccionadas:</span>` +
      exclArr.map(r => {
        const nom = r.split(/[\\/]/).filter(Boolean).pop() || r;
        return `<span class="chip on" title="${esc(r)}">${esc(nom)}<button class="chip-x" data-accion="dups-incluir-carpeta" data-r="${esc(r)}" aria-label="Volver a incluir ${esc(nom)}">${ic("x")}</button></span>`;
      }).join("") +
      `<button class="mini" data-accion="dups-incluir-todas">Mostrar todas</button>` +
      `</div>`
    : "";
  const bannerCarp = esModoCarp
    ? `<div class="panel glass dup-origin-banner">` +
      `<div class="dob-info"><b>${ic("shield")} Carpeta protegida: <span class="mono">${esc(d.carpeta_origen)}</span></b>` +
      `<span class="mu">Mostrando solo duplicados encontrados en <b>otras carpetas</b>${d.incluir_subcarpetas ? " (incluyendo subcarpetas de la protegida)" : ""}. Los archivos de esta carpeta nunca se tocan al papelar las otras copias.</span></div>` +
      `<div class="row-der">` +
      (todosOtrasCarpetas.length && nSimilares > 0
        ? `<button class="btn danger sm" data-accion="dups-otras-todos" data-ids="${todosOtrasCarpetas.join(",")}" title="Envía a la papelera reversible TODAS las copias de otras carpetas (exactas y similares), manteniendo intacta la carpeta protegida">${ic("trash")} Papelar todas de otras carpetas (${num(todosOtrasCarpetas.length)}${bytesOtrasLibera > 0 ? " · " + bytes(bytesOtrasLibera) : ""})</button>`
        : "") +
      `<button class="btn sm" data-accion="dups-reanalizar-carpeta" data-r="${esc(d.carpeta_origen)}" data-modo="otras" title="Forzar un reanálisis completo desde disco para esta carpeta">${ic("refresh")} Reanalizar carpeta</button>` +
      `<button class="btn sm" data-accion="dups-carpeta-elegir">${ic("folder")} Cambiar carpeta…</button>` +
      `<button class="btn sm ghost" data-accion="dups-quitar-carpeta" title="Deseleccionar esta carpeta y volver a todos los duplicados">${ic("x")} Quitar carpeta</button>` +
      `</div></div>`
    : (esModoCarpInt
      ? `<div class="panel glass dup-origin-banner">` +
        `<div class="dob-info"><b>${ic("folder")} Duplicados dentro de la misma carpeta: <span class="mono">${esc(d.carpeta_origen)}</span></b>` +
        `<span class="mu">Mostrando únicamente archivos duplicados <b>dentro de esta carpeta</b>${d.incluir_subcarpetas ? " (y sus subcarpetas)" : ""}, sin afectar al resto de la biblioteca.</span></div>` +
        `<div class="row-der">` +
        `<button class="btn sm" data-accion="dups-reanalizar-carpeta" data-r="${esc(d.carpeta_origen)}" data-modo="interna" title="Forzar un reanálisis fresco solo dentro de esta carpeta">${ic("refresh")} Reanalizar carpeta</button>` +
        `<button class="btn sm" data-accion="dups-carpeta-interna-elegir">${ic("folder")} Cambiar carpeta…</button>` +
        `<button class="btn sm ghost" data-accion="dups-quitar-carpeta" title="Volver a todos los duplicados de la biblioteca">${ic("x")} Quitar carpeta</button>` +
        `</div></div>`
      : "");
  const tabsHtml = grupos.length
    ? `<div class="dup-tabs">` +
      `<button class="chip ${S.dupsFiltro === "todos" ? "on" : ""}" data-accion="dups-filtro" data-v="todos">Todos (${num(grupos.length)})</button>` +
      `<button class="chip ${S.dupsFiltro === "exacto" ? "on" : ""}" data-accion="dups-filtro" data-v="exacto">Exactos SHA-256 (${num(nExactos)})</button>` +
      `<button class="chip ${S.dupsFiltro === "similar" ? "on" : ""}" data-accion="dups-filtro" data-v="similar">Similares DINOv2 (${num(nSimilares)})</button>` +
      `</div>`
    : "";
  $("#v-duplicados").innerHTML =
    `<div class="greet dup-head"><div class="gtext"><h1>Duplicados</h1>` +
    `<p>${grupos.length ? `${num(grupos.length)} grupo${grupos.length === 1 ? "" : "s"} (${num(nExactos)} exacto${nExactos === 1 ? "" : "s"}, ${num(nSimilares)} similar${nSimilares === 1 ? "" : "es"}) · fuente: ${esc(fuente)}${resumenEspacio}. El borrado masivo solo toca copias exactas SHA-256.` : (esModoCarp ? `No se encontraron duplicados de «${esc(d.carpeta_origen)}» en otras carpetas.` : "Copias exactas (SHA-256) separadas de visualmente similares (DINOv2), 100 % local.")}</p></div></div>` +
    `<div class="dup-actions">` +
    `<button class="btn sm${esModoCarpInt ? " pri" : ""}" data-accion="dups-carpeta-interna-elegir" title="Elige una carpeta para buscar archivos duplicados DENTRO de esa misma carpeta">${ic("folder")} Dentro de una carpeta…</button>` +
    `<button class="btn sm${esModoCarp ? " pri" : ""}" data-accion="dups-carpeta-elegir" title="Elige una carpeta protegida para buscar sus copias repetidas en el resto de la biblioteca">${ic("copy")} De una carpeta en el resto…</button>` +
    (gruposBrutos.length
      ? `<button class="btn sm" data-accion="dups-excluir-carpeta" title="Deseleccionar / excluir una carpeta para que sus archivos no aparezcan ni se borren en duplicados">${ic("minus")} Deseleccionar carpeta…</button>`
      : "") +
    (gruposBrutos.length
      ? `<button class="btn sm" data-accion="dups-analizar">${ic("refresh")} Reanalizar todo</button>` +
        (todosExactosResto.length
          ? `<button class="btn sm danger" data-accion="dups-todos" data-ids="${todosExactosResto.join(",")}" title="Envía a la papelera SOLO las copias exactas SHA-256 (recuperables 30 días). Nunca toca grupos visualmente similares de DINOv2.">${ic("trash")} ${esModoCarp ? `Papelar exactos en otras (${num(todosExactosResto.length)}${bytesExactosLibera > 0 ? " · " + bytes(bytesExactosLibera) : ""})` : `Papelera solo exactos (${num(todosExactosResto.length)}${bytesExactosLibera > 0 ? " · " + bytes(bytesExactosLibera) : ""})`}</button>`
          : "")
      : `<button class="btn sm pri" data-accion="dups-analizar">${ic("search")} Analizar ahora</button>`) +
    `</div>` +
    exclHtml +
    bannerCarp +
    tabsHtml +
    (visibles.length ? sliderTamHtml("Tamaño de las miniaturas de duplicados") : "") +
    (visibles.length
      ? `<div id="dupsLista">` + visibles.slice(0, S.dupsPag).map(pintaGrupoDup).join("") + `</div>` +
        (restantes > 0
          ? `<div class="dups-mas"><button class="btn sm" data-accion="dups-mas">Cargar más (${restantes} grupo${restantes === 1 ? "" : "s"} restantes)</button></div>`
          : "")
      : vacio("copy", "Sin duplicados detectados",
          excepciones.length
            ? `Los duplicados detectados ya fueron revisados: hay ${excepciones.length} archivo${excepciones.length === 1 ? "" : "s"} conservado${excepciones.length === 1 ? "" : "s"} abajo. Reevalúalos si quieres volver a verlos.`
            : (esModoCarp ? "Ningún archivo de la carpeta elegida aparece duplicado en otras carpetas del catálogo." : "Ejecuta un indexado, analiza todo el catálogo o pulsa «Dentro de una carpeta…» para comparar una carpeta contra las demás."))) +
    (excepciones.length
      ? `<div class="sec-head"><h2>Excepciones conservadas</h2><span class="mu">archivos marcados como «no duplicado»</span></div>` +
        `<div class="card glass dup-card">` +
        `<div class="exc-head"><h3>${excepciones.length === 1 ? "1 archivo que no se señalará como duplicado" : `${excepciones.length} archivos que no se señalarán como duplicados`}</h3>` +
        `<button class="btn sm" data-accion="dups-reevaluar-todas" title="Retira todas las excepciones: volverán a analizarse en el próximo escaneo o análisis de duplicados">${ic("undo")} Reevaluar todas</button></div>` +
        excepciones.map(e =>
          `<div class="exc-row"><span class="nm" title="${esc(e.ruta)}">${esc(e.nombre)}${e.papelera ? " · en papelera" : ""}</span>` +
          `<span class="cu">conservado el ${esc(e.cuando)}</span>` +
          `<span class="dup-btns"><button class="mini" data-accion="dups-reevaluar" data-id="${e.file_id}" title="Retirar esta excepción y volver a incluir el archivo en los análisis de duplicados">${ic("undo")} Reevaluar</button></span></div>`).join("") +
        `</div>`
      : "");
  if (restantes > 0) {
    const mas = $(".dups-mas");
    if (mas) { sentinelDups = mas; ioDups.observe(mas); }  // carga automática al acercarse al final
  }
  cablearSliderTam($("#v-duplicados"));
}

/* ============================ VISTA: PAPELERA =============================== */
async function renderPapelera(vigente = () => S.vista === "papelera") {
  const sec = $("#v-papelera");
  if (!sec) return;
  const pf = Object.assign({}, S.pap.filtros);
  const r = await safe("listar", {
    papelera: true,
    video: !!pf.video,
    imagen: !!pf.imagen,
    limite: loteInicialGrid("grid-papelera"),
    offset: 0,
  });
  if (!vigente()) return;
  const items = r ? (r.items || []) : [];
  const total = r ? Number(r.total || items.length) : 0;
  S.pap.items = items;
  S.pap.total = total;
  S.itemsPorId = new Map(items.map(it => [it.id, it]));
  papCols = null;
  const totalGlobal = Number((S.estado && S.estado.papelera) || total);
  const subConteo = total
    ? `<b>${num(total)}</b> elemento${total === 1 ? "" : "s"} en la papelera.`
    : "";
  const W = anchoMedible("grid-papelera");
  const vHtmlPap = items.length
    ? construirGridVirtual(
        "grid-papelera",
        items,
        total,
        W,
        figFotoPapelera,
        (offset, limite) => safe("listar", {
          papelera: true,
          video: !!pf.video,
          imagen: !!pf.imagen,
          limite,
          offset,
          omitir_total: true,
        }).then(res => (res && Array.isArray(res.items) ? res.items : null))
      )
    : null;
  const cuerpo = items.length
    ? (vHtmlPap || (
        (construirMasonryPapelera(items, W) ||
          `<div class="masonry" id="grid-papelera">${items.map(figFotoPapelera).join("")}</div>`) +
        (items.length < total
          ? sentinelHtml("papelera", "papelera-mas", total - items.length, "archivos")
          : "")
      )) +
      `<div class="trash-note card glass" style="margin-top:14px">${ic("info")}<span>Selecciona fotos o vídeos (con clic o deslizando) para <b>Restaurar</b> o <b>Borrar del disco</b>. Vaciar la papelera borra los originales de forma <b>permanente</b> con doble confirmación.</span></div>`
    : vacio("trash",
        (pf.video || pf.imagen) ? "Sin elementos con estos filtros" : "La papelera está vacía",
        (pf.video || pf.imagen) ? "Limpia los filtros de Vídeos/Imágenes para ver todo." : "Lo que envíes a la papelera permanecerá recuperable 30 días.");
  sec.innerHTML =
    `<div class="greet"><div class="gtext"><h1>Papelera</h1>` +
    `<p>Retención de 30 días. Mientras un archivo esté aquí, su original en disco no se toca; «Borrar del disco» o vaciarla lo eliminan <b>permanentemente</b>. ${subConteo}</p></div>` +
    (totalGlobal ? `<div class="row-der"><button class="btn danger" data-accion="papelera-vaciar" title="Borra permanentemente del disco todos los elementos de la papelera actual">${ic("trash")} Vaciar papelera (${num(totalGlobal)})</button></div>` : "") +
    `</div>` +
    (totalGlobal
      ? `<div class="filtros">` +
        `<button class="chip ${pf.video ? "on" : ""}" data-accion="pap-fil-video">${ic("film")} Vídeos</button>` +
        `<button class="chip ${pf.imagen ? "on" : ""}" data-accion="pap-fil-imagen">${ic("image")} Imágenes</button>` +
        `<button class="chip ${S.modoSel ? "on" : ""}" data-accion="modo-sel" title="Seleccionar elementos para restaurar o borrar">${ic("check")} Seleccionar</button>` +
        `</div>` +
        sliderTamHtml("Tamaño de las miniaturas de la papelera", true)
      : "") +
    cuerpo;
  pintaSel();
  cablearSliderTam(sec);
  if (!($("#grid-papelera") && window.VisionAIScroll && window.VisionAIScroll.esScrollGrid($("#grid-papelera")))) {
    actualizarReservaScroll(sec, "grid-papelera", S.pap.items.length, S.pap.total, true);
    observarScrollInfinito(sec);
  } else {
    soltarScrollInfinito();
    window.VisionAIScroll.actualizar(sec, true);
  }
}

let paginaPapelera = false;
async function cargarMasPapelera() {
  if (S.vista !== "papelera" || paginaPapelera || S.pap.items.length >= S.pap.total) return;
  paginaPapelera = true;
  try {
    const pf = S.pap.filtros;
    const r = await safe("listar", {
      papelera: true,
      video: !!pf.video,
      imagen: !!pf.imagen,
      limite: loteParaScroll(),
      offset: S.pap.items.length,
    });
    if (!r || S.vista !== "papelera") return;
    const nuevos = r.items || [];
    const grid = $("#grid-papelera");
    if (!grid || !nuevos.length) return;
    S.pap.items = S.pap.items.concat(nuevos);
    for (const it of nuevos) S.itemsPorId.set(it.id, it);
    const enColumnas = esModoColumnas(grid) && anadirAColumnasPapelera(grid, nuevos);
    if (!enColumnas) {
      const lote = document.createElement("div");
      lote.className = "masonry";
      lote.innerHTML = nuevos.map(figFotoPapelera).join("");
      grid.after(lote);
      observarThumbs(lote, $("#v-papelera"));
    }
    const padre = grid.parentElement;
    const viejo = padre && padre.querySelector && padre.querySelector(".row-c");
    if (viejo && viejo.remove) viejo.remove();
    const reserva = padre && padre.querySelector && padre.querySelector(":scope > .scroll-reserva");
    if (S.pap.items.length < S.pap.total && padre) {
      const resto = document.createElement("div");
      resto.className = "row-c scroll-sentinel";
      if (resto.dataset) resto.dataset.sentinel = "papelera";
      resto.innerHTML = `<button class="btn sm ghost" data-accion="papelera-mas">Cargando más… (${num(S.pap.total - S.pap.items.length)} archivos restantes)</button>`;
      const nota = padre.querySelector(".trash-note");
      if (nota) padre.insertBefore(resto, nota);
      else if (reserva) padre.insertBefore(resto, reserva);
      else padre.appendChild(resto);
    }
    actualizarReservaScroll($("#v-papelera"), "grid-papelera", S.pap.items.length, S.pap.total, false);
    observarScrollInfinito($("#v-papelera"), true);
    if (nuevos.length && S.pap.items.length < S.pap.total) programarCatchupScroll();
  } finally {
    paginaPapelera = false;
  }
}

/* ============================ VISTA: INFORME ================================ */
async function renderInforme() {
  const rep = await safe("informe");
  if (!rep) {
    $("#v-informe").innerHTML = vacio("chart", "Sin informe todavía",
      "El informe se genera con la última corrida de indexado.",
      `<button class="btn" data-accion="ir-indexar">${ic("scan")} Indexar una carpeta</button>`);
    return;
  }
  const r = rep.resumen;
  const cats = Object.entries(rep.por_categoria || {}).sort((a, b) => b[1] - a[1]);
  const maxCat = Math.max(1, ...cats.map(c => c[1]));
  const colaRev = Array.isArray(rep.cola_revision) ? rep.cola_revision : [];
  const colaTotal = Number(rep.cola_revision_total != null ? rep.cola_revision_total : colaRev.length);
  const dupsArr = Array.isArray(rep.duplicados) ? rep.duplicados : [];
  const dupsTotal = Number(rep.duplicados_total != null ? rep.duplicados_total : dupsArr.length);
  $("#v-informe").innerHTML =
    `<div class="greet"><div class="gtext"><h1>Informe</h1><p>Corrida del ${fechaHora((S.estado.manifest || {}).finished_at)} · ${esc(r.carpeta || "")}</p></div>` +
    `<div class="row-der"><button class="btn" data-accion="ir-galeria">${ic("grid")} Ir a la galería</button></div></div>` +
    `<div class="stats4">` +
    `<div class="stat glass"><b>${r.total}</b><span>archivos</span></div>` +
    `<div class="stat glass"><b>${r.organizadas}</b><span>organizadas</span></div>` +
    `<div class="stat glass"><b>${r.revision}</b><span>en revisión</span></div>` +
    `<div class="stat glass"><b>${r.grupos_duplicados}</b><span>grupos duplicados</span></div>` +
    `</div>` +
    (cats.length ? `<div class="sec-head"><h2>Por categoría</h2></div><div class="panel glass">` +
      cats.map(([c, n]) => `<div class="tag-row"><span class="nm" style="width:130px">${esc(c)}</span>` +
        `<span class="bar"><i style="width:${Math.round(100 * n / maxCat)}%"></i></span><span class="ct">${n}</span></div>`).join("") +
      `</div>` : "") +
    (colaRev.length ? `<div class="sec-head"><h2>Cola de revisión</h2><span class="mu">archivos que necesitas mirar tú</span></div>` +
      `<div class="panel glass">${colaRev.slice(0, 60).map(it =>
        `<div class="dup-row"><span class="meta"><b class="mono" style="font-size:11px">${esc((it.path || "").split(/[\\/]/).pop())}</b>` +
        `<span>${(it.reasons || []).map(x => esc(x)).join(" · ") || "sin motivo"}${it.error ? " · " + esc(it.error) : ""}</span></span>` +
        `<span class="dup-btns"><button class="mini" data-accion="mostrar-ruta" data-r="${esc(it.path)}">${ic("external")} Mostrar</button></span></div>`).join("")}` +
      (colaTotal > 60 ? `<p class="mu" style="padding:8px 2px">… y ${num(colaTotal - 60)} más.</p>` : "") +
      `</div>` : "") +
    (dupsTotal > 0 ? `<div class="sec-head"><h2>Duplicados</h2><span class="mu">${num(dupsTotal)} grupos</span></div>` +
      `<div class="row-der"><button class="btn" data-accion="ir-duplicados">${ic("copy")} Gestionar duplicados</button></div>` : "");
}

