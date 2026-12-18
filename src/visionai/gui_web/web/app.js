"use strict";
/* ============================================================================
   VisionAI Studio 3 — lógica de la app (GUI web)
   Todo dato viene del catálogo SQLite vía window.pywebview.api (api.py).
   Sin datos de relleno, sin red (const. #5), sin emoji (regla 11).
   ==========================================================================*/

const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => Array.from(el.querySelectorAll(sel));
const API = () => (window.pywebview && window.pywebview.api) || null;

const S = {
  estado: null,
  vista: "inicio",
  tema: "aurora",
  modo: "claro",
  filtros: {q: "", categoria: null, etiqueta: null, album_id: null,
            persona_id: null, favorito: false, video: false, orden: "recientes"},
  ctxNombre: null,            // nombre del filtro contextual (álbum/persona/etiqueta)
  items: [], total: 0,
  sel: new Set(),
  modoSel: false,
  dups: null,
  facetas: null,
  visorId: null,
  visorDatos: null,
  pollTimer: null,
  tareaActiva: false,
  ultimaTag: "",
  carpeta: "", etiquetas: "",
};

/* ---- utilidades -----------------------------------------------------------
   Disciplina XSS (app local offline): TODO dato que viene del catálogo
   (nombres de archivo, etiquetas, álbumes, personas, rutas, errores) pasa por
   esc() antes de entrar en innerHTML; el resto deplantillas son literales
   estáticos. No hay contenido web no confiable en este flujo. */
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g,
    c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
}
const ic = (nombre, cls = "ic") => `<svg class="${cls}"><use href="#i-${nombre}"/></svg>`;

async function api(metodo, ...args) {
  const a = API();
  if (!a || typeof a[metodo] !== "function") throw new Error(`API sin método «${metodo}»`);
  return a[metodo](...args);
}
async function safe(metodo, ...args) {
  try {
    const r = await api(metodo, ...args);
    if (r && r.ok === false) { if (r.mensaje) toast(r.mensaje, "alert"); return null; }
    return r;
  } catch (e) {
    toast(String((e && e.message) || e), "alert");
    return null;
  }
}

function fecha(ts) {
  if (!ts) return "—";
  try {
    return new Date(ts * 1000).toLocaleDateString("es-ES",
      {day: "numeric", month: "short", year: "numeric"});
  } catch { return "—"; }
}
function fechaHora(ts) {
  if (!ts) return "—";
  try {
    return new Date(ts * 1000).toLocaleString("es-ES",
      {day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit"});
  } catch { return "—"; }
}
function bytes(n) {
  if (n == null) return "—";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0, v = n;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(i === 0 ? 0 : 1)} ${u[i]}`;
}

/* ---- toast ---------------------------------------------------------------- */
let toastT = null;
function toast(msg, tipo = "ok") {
  const t = $("#toast");
  t.innerHTML = ic(tipo === "alert" ? "alert" : "check") + `<span>${esc(msg)}</span>`;
  t.classList.add("on");
  clearTimeout(toastT);
  toastT = setTimeout(() => t.classList.remove("on"), 4500);
}

/* ---- diálogos genéricos (confirmación de alcance, GUI-5) ------------------ */
function cerrarDialogo() {
  const sc = $("#scrim");
  sc.classList.remove("on");
  sc.innerHTML = "";
}
function dlgConfirm({titulo, texto, ok = "Confirmar", peligro = false, icono = "alert"}) {
  return new Promise(res => {
    $("#scrim").innerHTML =
      `<div class="dialog"><div class="d-head"><div class="d-ic">${ic(icono)}</div>` +
      `<div><h3>${esc(titulo)}</h3><p>${texto}</p></div></div>` +
      `<div class="row"><button class="btn ghost" id="dlgCancel">Cancelar</button>` +
      `<button class="btn ${peligro ? "danger" : ""}" id="dlgOk">${esc(ok)}</button></div></div>`;
    $("#scrim").classList.add("on");
    $("#dlgOk").onclick = () => { cerrarDialogo(); res(true); };
    $("#dlgCancel").onclick = () => { cerrarDialogo(); res(false); };
    $("#dlgOk").focus();
  });
}
function dlgPrompt({titulo, texto = "", placeholder = "", valor = "", ok = "Aceptar"}) {
  return new Promise(res => {
    $("#scrim").innerHTML =
      `<div class="dialog"><div class="d-head"><div class="d-ic" style="background:color-mix(in srgb,var(--acc1) 18%,transparent);border-color:color-mix(in srgb,var(--acc1) 40%,transparent);color:var(--acc1)">${ic("edit")}</div>` +
      `<div><h3>${esc(titulo)}</h3>${texto ? `<p>${texto}</p>` : ""}</div></div>` +
      `<input class="inp" id="dlgInput" placeholder="${esc(placeholder)}" value="${esc(valor)}" maxlength="80">` +
      `<div class="row"><button class="btn ghost" id="dlgCancel">Cancelar</button>` +
      `<button class="btn" id="dlgOk">${esc(ok)}</button></div></div>`;
    $("#scrim").classList.add("on");
    const inp = $("#dlgInput");
    inp.focus(); inp.select();
    const aceptar = () => { const v = inp.value.trim(); cerrarDialogo(); res(v || null); };
    $("#dlgOk").onclick = aceptar;
    $("#dlgCancel").onclick = () => { cerrarDialogo(); res(null); };
    inp.addEventListener("keydown", e => { if (e.key === "Enter") aceptar(); });
  });
}
function dlgLista({titulo, texto = "", opciones = [], ok = null}) {
  return new Promise(res => {
    const filas = opciones.map((o, i) =>
      `<button class="dlg-op" data-i="${i}"><b>${esc(o.label)}</b>` +
      (o.sub ? `<span>${esc(o.sub)}</span>` : "") + ic("arrow") + `</button>`).join("");
    $("#scrim").innerHTML =
      `<div class="dialog"><div class="d-head"><div class="d-ic" style="background:color-mix(in srgb,var(--acc1) 18%,transparent);border-color:color-mix(in srgb,var(--acc1) 40%,transparent);color:var(--acc1)">${ic("chev")}</div>` +
      `<div><h3>${esc(titulo)}</h3>${texto ? `<p>${texto}</p>` : ""}</div></div>` +
      `<div class="dlg-list">${filas || `<p class="mu">No hay opciones.</p>`}</div>` +
      `<div class="row"><button class="btn ghost" id="dlgCancel">Cancelar</button></div></div>`;
    $("#scrim").classList.add("on");
    $$(".dlg-op").forEach(b => b.onclick = () => {
      const o = opciones[Number(b.dataset.i)];
      cerrarDialogo(); res(o || null);
    });
    $("#dlgCancel").onclick = () => { cerrarDialogo(); res(null); };
  });
}

/* ---- miniaturas perezosas (lotes vía api.miniaturas) ---------------------- */
const pedidosThumb = new Set();
let flushT = null;
const ioThumbs = new IntersectionObserver(entries => {
  for (const e of entries) if (e.isIntersecting) { ioThumbs.unobserve(e.target); pedidosThumb.add(e.target); }
  if (flushT == null) flushT = setTimeout(flushThumbs, 120);
}, {rootMargin: "420px"});

async function flushThumbs() {
  flushT = null;
  const lote = Array.from(pedidosThumb);
  pedidosThumb.clear();
  if (!lote.length) return;
  const ids = Array.from(new Set(lote.map(im => im.dataset.thumb)));
  const r = await safe("miniaturas", ids, 320);
  if (!r) return;
  for (const im of lote) {
    const uri = r[im.dataset.thumb];
    if (uri) { im.src = uri; }
    else {
      /* sin miniatura (archivo ilegible/desaparecido): placeholder honesto */
      const na = document.createElement("span");
      na.className = "ph-na";
      na.innerHTML = ic("image");
      im.replaceWith(na);
    }
  }
}
function observarThumbs(root) {
  for (const im of (root || document).querySelectorAll("img[data-thumb]")) ioThumbs.observe(im);
}

/* ---- tema / modo ------------------------------------------------------------ */
function aplicarTema(t) {
  S.tema = t;
  document.body.dataset.th = t;
  $$("#dotsTemas .dot-th").forEach(b => b.classList.toggle("on", b.dataset.tema === t));
}
function aplicarModo(m) {
  S.modo = m;
  document.body.classList.toggle("light", m === "claro");
  $("#icSol").hidden = m !== "oscuro";   // en oscuro se ofrece el sol
  $("#icLuna").hidden = m !== "claro";
}
async function setTema(t) { aplicarTema(t); await api("guardar_ajustes", t, S.modo).catch(() => {}); }
async function setModo(m) { aplicarModo(m); await api("guardar_ajustes", S.tema, m).catch(() => {}); if (S.vista === "ajustes") renderAjustes(); }

/* ---- navegación -------------------------------------------------------------- */
function pintaNav() {
  const e = S.estado; if (!e) return;
  $("#cntGaleria").textContent = (e.fotos || 0) + (e.videos || 0) ? String((e.fotos || 0) + (e.videos || 0)) : "";
  $("#cntAlbumes").textContent = e.albumes || "";
  $("#cntEtiquetas").textContent = e.etiquetas || "";
  $("#cntPersonas").textContent = e.personas || "";
  $("#cntPapelera").textContent = e.papelera || "";
  const bd = $("#badgeDups");
  if (e.duplicados > 0) { bd.hidden = false; bd.textContent = String(e.duplicados); }
  else bd.hidden = true;
  $("#bibliotecaResumen").textContent =
    `${e.fotos || 0} fotos · ${e.videos || 0} vídeos`;
}

async function go(vista, filtrosParcial = null, ctxNombre = null) {
  if (filtrosParcial !== null) {
    S.filtros = Object.assign({q: "", categoria: null, etiqueta: null, album_id: null,
      persona_id: null, favorito: false, video: false, orden: "recientes"}, filtrosParcial);
  }
  S.ctxNombre = ctxNombre;
  S.vista = vista;
  $$("#nav a").forEach(a => a.classList.toggle("on", a.dataset.vista === vista));
  $$(".vista").forEach(s => s.classList.toggle("on", s.id === "v-" + vista));
  await renderVista();
}
async function renderVista() {
  const v = S.vista;
  const sec = $("#v-" + v);
  sec.innerHTML = `<div class="empty"><b>Cargando…</b></div>`;
  const renderers = {inicio: renderInicio, indexar: renderIndexar, galeria: renderGaleria,
    albumes: renderAlbumes, etiquetas: renderEtiquetas, personas: renderPersonas,
    duplicados: renderDuplicados, papelera: renderPapelera, informe: renderInforme,
    ajustes: renderAjustes};
  try { await (renderers[v] || renderInicio)(); }
  catch (e) { sec.innerHTML = vacio("alert", "Error al mostrar esta vista", String((e && e.message) || e)); }
  observarThumbs(sec);
  renderRight();
}

function vacio(icono, titulo, sub, extra = "") {
  return `<div class="empty"><div class="big">${ic(icono)}</div><b>${esc(titulo)}</b>` +
    (sub ? `<span>${esc(sub)}</span>` : "") + (extra ? `<div style="margin-top:16px">${extra}</div>` : "") + `</div>`;
}

/* ============================ VISTA: INICIO ================================ */
async function renderInicio() {
  const e = S.estado || {};
  const rec = await safe("listar", {limite: 12, orden: "recientes"});
  const items = rec ? rec.items : [];
  const man = e.manifest;
  const saludos = (() => {
    const h = new Date().getHours();
    if (h < 7) return "Buenas noches";
    if (h < 13) return "Buenos días";
    if (h < 20) return "Buenas tardes";
    return "Buenas noches";
  })();
  $("#v-inicio").innerHTML =
    `<div class="greet"><div class="gtext"><h1>${saludos}</h1>` +
    `<p>${e.fotos || 0} fotos · ${e.videos || 0} vídeos · ${e.albumes || 0} álbumes · ${e.personas || 0} personas` +
    (man ? ` · última indexación: ${fecha(man.finished_at)}` : "") + `</p></div></div>` +
    `<div class="actions">` +
    `<button class="act glass" data-accion="ir-indexar">${ic("scan")}<span>Indexar carpeta</span></button>` +
    `<button class="act glass" data-accion="ir-duplicados">${ic("copy")}<span>Ver duplicados</span>` +
    (e.duplicados > 0 ? `<em class="n">${e.duplicados}</em>` : "") + `</button>` +
    `<button class="act glass" data-accion="ir-informe">${ic("chart")}<span>Informe</span></button>` +
    `</div>` +
    `<div class="sec-head"><h2>Fotos recientes</h2>` +
    `<a data-accion="ir-galeria">Ver todo ${ic("arrow")}</a></div>` +
    (items.length
      ? `<div class="masonry">${items.map(figFoto).join("")}</div>`
      : vacio("image", "Tu biblioteca está vacía",
          "Indexa una carpeta para catalogar tus fotos y vídeos con IA local.",
          `<button class="btn" data-accion="ir-indexar">${ic("scan")} Indexar carpeta</button>`));
}

/* ============================ VISTA: INDEXAR ================================ */
function renderIndexar() {
  const e = S.estado || {};
  const man = e.manifest;
  const mod = e.modelos || {};
  $("#v-indexar").innerHTML =
    `<div class="greet"><div class="gtext"><h1>Indexar carpeta</h1>` +
    `<p>Escaneo, calidad, clasificación, rostros y duplicados — todo en este equipo.</p></div></div>` +
    `<div class="panel glass">` +
    `<label class="lab" for="inpCarpeta">Carpeta a indexar</label>` +
    `<div class="fila"><input class="inp" id="inpCarpeta" value="${esc(S.carpeta)}" placeholder="C:\\Users\\tu\\Pictures" spellcheck="false">` +
    `<button class="btn" data-accion="indexar-explorar">${ic("folder")} Examinar…</button></div>` +
    `<label class="lab" for="inpEtiquetas">Etiquetas de la IA (opcional, separadas por comas)</label>` +
    `<input class="inp" id="inpEtiquetas" value="${esc(S.etiquetas)}" placeholder="p. ej.: playa, montaña, perro, cumpleaños" spellcheck="false">` +
    `<label class="chk"><input type="checkbox" id="chkExport"> Crear además <b>copias</b> organizadas por categoría` +
    `<span class="mu"> — los originales nunca se mueven (const. #3); la exportación solo copia.</span></label>` +
    `<div class="row-der"><button class="btn pri" data-accion="indexar-iniciar" id="btnIndexar">${ic("scan")} Empezar indexado</button></div>` +
    `<p class="mu nota-mini">${mod.siglip2 ? "" : "Sin pesos SigLIP 2 no hay clasificación por categorías; "}` +
    `${mod.buffalo ? "" : "sin pesos buffalo_l no hay detección facial; "} ` +
    `el indexado sigue catalogando, evaluando calidad y deduplicando. Coloca los pesos en <span class="mono">models/</span>.</p>` +
    `</div>` +
    (man ? `<div class="sec-head"><h2>Última corrida</h2></div>` +
      `<div class="panel glass kv">` +
      `<div><span>Carpeta</span><b class="mono">${esc(man.carpeta || "—")}</b></div>` +
      `<div><span>Fecha</span><b>${fechaHora(man.finished_at)}</b></div>` +
      `<div><span>Archivos</span><b>${man.total ?? "—"}</b></div>` +
      `<div><span>Duración</span><b>${man.duration_s != null ? man.duration_s.toFixed(1) + " s" : "—"}</b></div>` +
      `<div class="row-der" style="grid-column:1/-1"><button class="btn" data-accion="ir-informe">${ic("chart")} Ver informe completo</button></div>` +
      `</div>` : "");
  const inp = $("#inpCarpeta");
  if (inp) inp.addEventListener("change", () => { S.carpeta = inp.value.trim(); });
  const ie = $("#inpEtiquetas");
  if (ie) ie.addEventListener("change", () => { S.etiquetas = ie.value.trim(); });
}

/* ============================ VISTA: GALERÍA ================================ */
function figFoto(it) {
  const sel = S.sel.has(it.id) ? " sel" : "";
  const badges =
    (it.categoria ? `<span class="ia">${ic("sparkles")}${esc(it.categoria)}</span>` : "") +
    (it.video ? `<span class="videob">${ic("play")}<i>VÍDEO</i></span>` : "") +
    (it.favorito ? `<span class="favb">${ic("heart")}</span>` : "") +
    (it.dup ? `<span class="dupb" title="Duplicado">${ic("copy")}</span>` : "");
  const tags = it.etiquetas.slice(0, 2).map(t => `<span class="tg">${esc(t.nombre)}</span>`).join("");
  return `<figure class="ph${sel}" data-id="${it.id}" tabindex="0" role="button" aria-label="${esc(it.nombre)}">` +
    `<img data-thumb="${it.id}" alt="" loading="lazy">` +
    `<span class="cbx" title="Seleccionar">${ic("check")}</span>` +
    `<div class="ov"></div>${badges}` +
    (tags ? `<div class="tags">${tags}</div>` : "") +
    `</figure>`;
}

async function renderGaleria() {
  const r = await safe("listar", Object.assign({}, S.filtros, {limite: 240, offset: 0}));
  if (!r) { $("#v-galeria").innerHTML = vacio("alert", "No se pudo listar"); return; }
  S.items = r.items; S.total = r.total;
  const f = S.facetas || {categorias: [], etiquetas: []};
  const chipsCat = f.categorias.map(c =>
    `<button class="chip ${S.filtros.categoria === c.nombre ? "on" : ""}" data-accion="fil-cat" data-v="${esc(c.nombre)}">${esc(c.nombre)} <b>${c.n}</b></button>`).join("");
  const chipCtx = S.ctxNombre
    ? `<span class="chip on" style="cursor:default">${esc(S.ctxNombre)}<button class="chip-x" data-accion="fil-limpiar-ctx" aria-label="Quitar filtro">${ic("x")}</button></span>` : "";
  const ordenSel = `<span class="chip sort">${ic("chev")}<select id="selOrden" aria-label="Ordenar">` +
    [["recientes", "Recientes"], ["anadidos", "Añadidos"], ["nombre", "Nombre"], ["antiguas", "Antiguas"]]
      .map(([v, t]) => `<option value="${v}" ${S.filtros.orden === v ? "selected" : ""}>${t}</option>`).join("") +
    `</select></span>`;
  $("#v-galeria").innerHTML =
    `<div class="filtros">` +
    `<button class="chip ${!S.filtros.categoria && !S.filtros.favorito && !S.filtros.video ? "on" : ""}" data-accion="fil-todas">Todas</button>` +
    chipsCat +
    `<button class="chip ${S.filtros.favorito ? "on" : ""}" data-accion="fil-fav">${ic("heart")} Favoritas</button>` +
    `<button class="chip ${S.filtros.video ? "on" : ""}" data-accion="fil-video">${ic("film")} Vídeos</button>` +
    chipCtx + ordenSel +
    `<button class="chip ${S.modoSel ? "on" : ""}" data-accion="modo-sel" title="Modo selección">${ic("check")} Seleccionar</button>` +
    `</div>` +
    (S.total === 0
      ? (S.filtros.q || S.filtros.categoria || S.filtros.etiqueta || S.filtros.favorito || S.filtros.video || S.filtros.album_id || S.filtros.persona_id
          ? vacio("search", "Sin resultados", "Prueba con otros filtros o limpia la búsqueda.")
          : vacio("image", "Nada indexado todavía", "Indexa una carpeta para ver aquí tus fotos.",
              `<button class="btn" data-accion="ir-indexar">${ic("scan")} Indexar carpeta</button>`))
      : `<div class="masonry" id="grid">${S.items.map(figFoto).join("")}</div>` +
        (S.items.length < S.total
          ? `<div class="row-c"><button class="btn" data-accion="cargar-mas">Cargar más (${S.total - S.items.length} restantes)</button></div>`
          : ""));
  const so = $("#selOrden");
  if (so) so.addEventListener("change", () => { S.filtros.orden = so.value; renderGaleria(); });
  pintaSel();
}

async function cargarMas() {
  const r = await safe("listar", Object.assign({}, S.filtros, {limite: 240, offset: S.items.length}));
  if (!r) return;
  S.items = S.items.concat(r.items);
  const grid = $("#grid");
  if (grid) {
    grid.insertAdjacentHTML("beforeend", r.items.map(figFoto).join(""));
    observarThumbs(grid);
    const btn = grid.parentElement.querySelector('[data-accion="cargar-mas"]');
    if (btn) btn.remove();
    if (S.items.length < S.total) {
      const resto = document.createElement("div");
      resto.className = "row-c";
      resto.innerHTML = `<button class="btn" data-accion="cargar-mas">Cargar más (${S.total - S.items.length} restantes)</button>`;
      grid.parentElement.appendChild(resto);
    }
  }
}

/* ============================ VISTA: ÁLBUMES ================================ */
async function renderAlbumes() {
  const albums = await safe("albums_lista") || [];
  const tarjetas = albums.map(a =>
    `<div class="card-t glass" data-id="${a.id}">` +
    `<div class="cover" data-thumb-wrap="${a.portada_id || ""}">` +
    (a.portada_id ? `<img data-thumb="${a.portada_id}" alt="">` : `<span class="ph-na">${ic("folder")}</span>`) +
    `</div><div class="card-t-info"><b>${esc(a.nombre)}</b><span>${a.n} foto${a.n === 1 ? "" : "s"}</span></div>` +
    `<div class="card-t-acc">` +
    `<button class="mini" data-accion="album-abrir" data-id="${a.id}" title="Abrir">${ic("eye")}</button>` +
    `<button class="mini" data-accion="album-renombrar" data-id="${a.id}" title="Renombrar">${ic("edit")}</button>` +
    `<button class="mini danger" data-accion="album-borrar" data-id="${a.id}" title="Borrar">${ic("trash")}</button>` +
    `</div></div>`).join("");
  $("#v-albumes").innerHTML =
    `<div class="greet"><div class="gtext"><h1>Álbumes</h1><p>Colecciones virtuales: las fotos nunca se mueven.</p></div>` +
    `<div class="row-der"><button class="btn pri" data-accion="album-nuevo">${ic("plus")} Nuevo álbum</button></div></div>` +
    (albums.length
      ? `<div class="grid-cards">${tarjetas}</div>`
      : vacio("folder", "Sin álbumes", "Crea uno y añade fotos desde la galería (selección → Álbum)."));
}

/* ============================ VISTA: ETIQUETAS ============================== */
async function renderEtiquetas() {
  const tags = await safe("etiquetas_lista") || [];
  const max = Math.max(1, ...tags.map(t => t.n));
  $("#v-etiquetas").innerHTML =
    `<div class="greet"><div class="gtext"><h1>Etiquetas</h1>` +
    `<p>Automáticas (IA) y manuales (tuyas). Las manuales sobreviven a los rescan.</p></div>` +
    `<div class="row-der"><button class="btn pri" data-accion="etiqueta-nueva">${ic("plus")} Nueva etiqueta</button></div></div>` +
    (tags.length
      ? `<div class="panel glass">${tags.map(t =>
          `<div class="tag-row" data-accion="fil-etiqueta" data-v="${esc(t.nombre)}" role="button" tabindex="0">` +
          `<span class="nm">${esc(t.nombre)}</span>` +
          `<span class="badge-tipo ${t.tipo === "auto" ? "auto" : ""}">${t.tipo === "auto" ? "IA" : "tuya"}</span>` +
          `<span class="bar"><i style="width:${Math.round(100 * t.n / max)}%"></i></span>` +
          `<span class="ct">${t.n}</span></div>`).join("")}</div>`
      : vacio("tag", "Sin etiquetas", "Indexa con etiquetas de IA o añade las tuyas desde la galería."));
}

/* ============================ VISTA: PERSONAS =============================== */
async function renderPersonas() {
  const personas = await safe("personas_lista") || [];
  const tarjetas = personas.map(p =>
    `<div class="card-t glass">` +
    `<div class="cover">${p.portada_id ? `<img data-thumb="${p.portada_id}" alt="">` : `<span class="ph-na">${ic("user")}</span>`}</div>` +
    `<div class="card-t-info"><b>${esc(p.nombre)}</b><span>${p.n} rostro${p.n === 1 ? "" : "s"}${p.anonyma ? " · sin nombre" : ""}</span></div>` +
    `<div class="card-t-acc">` +
    `<button class="mini" data-accion="persona-fotos" data-id="${p.id}" title="Ver sus fotos">${ic("eye")}</button>` +
    `<button class="mini" data-accion="persona-renombrar" data-id="${p.id}" data-n="${esc(p.nombre)}" title="Renombrar">${ic("edit")}</button>` +
    `<button class="mini danger" data-accion="persona-borrar" data-id="${p.id}" data-n="${esc(p.nombre)}" title="Eliminar">${ic("trash")}</button>` +
    `</div></div>`).join("");
  $("#v-personas").innerHTML =
    `<div class="greet"><div class="gtext"><h1>Personas</h1>` +
    `<p>Agrupa rostros detectados, asígnales un nombre y corrige con «No pertenece».</p></div>` +
    `<div class="row-der">` +
    `<button class="btn" data-accion="agrupar-rostros">${ic("people")} Agrupar rostros detectados</button>` +
    `<button class="btn pri" data-accion="persona-nueva">${ic("plus")} Nueva persona</button></div></div>` +
    (personas.length
      ? `<div class="grid-cards">${tarjetas}</div>`
      : vacio("people", "Sin personas todavía",
          "Indexa fotos con rostros y pulsa «Agrupar rostros detectados», o asigna desde la galería."));
}

/* ============================ VISTA: DUPLICADOS ============================= */
async function renderDuplicados() {
  const d = await safe("duplicados");
  S.dups = d;
  const grupos = (d && d.grupos) || [];
  const fuente = d && d.fuente === "manifest" ? "última indexación" : "análisis bajo demanda";
  $("#v-duplicados").innerHTML =
    `<div class="greet"><div class="gtext"><h1>Duplicados</h1>` +
    `<p>${grupos.length ? `${grupos.length} grupo${grupos.length === 1 ? "" : "s"} · fuente: ${fuente}. La mejor copia está marcada por su puntuación de calidad.` : "Mismo momento, distintos archivos: hash perceptual + similitud semántica, 100 % local."}</p></div>` +
    (grupos.length ? "" : `<div class="row-der"><button class="btn pri" data-accion="dups-analizar">${ic("search")} Analizar ahora</button></div>`) +
    `</div>` +
    (grupos.length
      ? grupos.map(g => {
          const miembros = g.miembros.map(m =>
            `<figure class="dup-m ${m.mejor ? "mejor" : ""}">` +
            `<div class="cover"><img data-thumb="${m.file_id}" alt=""></div>` +
            `<figcaption><b>${esc(m.nombre)}</b><span>calidad ${(m.score ?? 0).toFixed(2)}</span></figcaption>` +
            `<div class="dup-btns">` +
            (m.mejor ? `<span class="mini on">${ic("check")} Conservar</span>`
                     : `<button class="mini danger" data-accion="dups-miembro" data-id="${m.file_id}" data-n="${esc(m.nombre)}">${ic("trash")} Papelera</button>`) +
            `</div></figure>`).join("");
          const resto = g.miembros.filter(m => !m.mejor).map(m => m.file_id);
          return `<div class="card glass dup-card"><div class="dup-grid">${miembros}</div>` +
            (resto.length ? `<div class="row-der"><button class="btn danger sm" data-accion="dups-grupo" data-ids="${resto.join(",")}">${ic("trash")} Papelar el resto (${resto.length}) · conservar la mejor</button></div>` : "") +
            `</div>`;
        }).join("")
      : vacio("copy", "Sin duplicados detectados",
          "Ejecuta un indexado o pulsa «Analizar ahora» para buscar fotos redundantes en todo el catálogo."));
}

/* ============================ VISTA: PAPELERA =============================== */
async function renderPapelera() {
  const r = await safe("listar", {papelera: true, limite: 500});
  const items = r ? r.items : [];
  $("#v-papelera").innerHTML =
    `<div class="greet"><div class="gtext"><h1>Papelera</h1>` +
    `<p>Retención de 30 días. Restaurar devuelve la foto al catálogo; los originales en disco nunca se tocaron.</p></div>` +
    (items.length ? `<div class="row-der"><button class="btn danger" data-accion="papelera-vaciar">${ic("trash")} Vaciar papelera</button></div>` : "") +
    `</div>` +
    (items.length
      ? `<div class="panel glass">${items.map(it => {
          const dias = Math.max(0, Math.ceil((30 * 86400 - (Date.now() / 1000 - (it.trash_at || 0))) / 86400));
          return `<div class="dup-row">` +
            `<span class="thumbs"><img data-thumb="${it.id}" alt=""></span>` +
            `<span class="meta"><b>${esc(it.nombre)}</b><span>en la papelera desde ${fecha(it.trash_at)} · ${dias} día${dias === 1 ? "" : "s"} de retención</span></span>` +
            `<span class="dup-btns"><button class="mini" data-accion="papelera-restaurar" data-id="${it.id}" data-n="${esc(it.nombre)}">${ic("undo")} Restaurar</button></span>` +
            `</div>`;
        }).join("")}</div>` +
        `<div class="trash-note card glass" style="margin-top:14px">${ic("info")}<span>Vaciar la papelera retira los archivos del <b>catálogo</b> (no borra los originales de tu disco). Es la única acción no reversible de la app, por eso pide confirmación explícita (DEC-5).</span></div>`
      : vacio("trash", "La papelera está vacía", "Lo que envíes a la papelera permanecerá recuperable 30 días."));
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
    (rep.cola_revision.length ? `<div class="sec-head"><h2>Cola de revisión</h2><span class="mu">archivos que necesitas mirar tú</span></div>` +
      `<div class="panel glass">${rep.cola_revision.slice(0, 60).map(it =>
        `<div class="dup-row"><span class="meta"><b class="mono" style="font-size:11px">${esc((it.path || "").split(/[\\/]/).pop())}</b>` +
        `<span>${(it.reasons || []).map(x => esc(x)).join(" · ") || "sin motivo"}${it.error ? " · " + esc(it.error) : ""}</span></span>` +
        `<span class="dup-btns"><button class="mini" data-accion="mostrar-ruta" data-r="${esc(it.path)}">${ic("external")} Mostrar</button></span></div>`).join("")}` +
      (rep.cola_revision.length > 60 ? `<p class="mu" style="padding:8px 2px">… y ${rep.cola_revision.length - 60} más.</p>` : "") +
      `</div>` : "") +
    (rep.duplicados.length ? `<div class="sec-head"><h2>Duplicados</h2><span class="mu">${rep.duplicados.length} grupos</span></div>` +
      `<div class="row-der"><button class="btn" data-accion="ir-duplicados">${ic("copy")} Gestionar duplicados</button></div>` : "");
}

/* ============================ VISTA: AJUSTES ================================ */
const TEMAS_INFO = [
  ["aurora", "Aurora", "Malla de luces pastel, cristal esmerilado, acento lila. Base acordada (R8)."],
  ["vaporwave", "Vaporwave", "Neón retro: rosa/cian sobre índigo, glow fantasma, scanlines."],
  ["neu", "Neumorphism", "Monocromo suave con relieve; acento índigo; peso ligero."],
  ["hneu", "Horror Neo", "Negro profundo, rojo sangre solo en impacto, tipografía gótica."],
];
async function renderAjustes() {
  const e = S.estado || {};
  const aj = e.ajustes || {};
  const mod = e.modelos || {};
  $("#v-ajustes").innerHTML =
    `<div class="greet"><div class="gtext"><h1>Ajustes</h1><p>Apariencia, catálogo y privacidad. Todo se guarda en este equipo.</p></div></div>` +
    `<div class="sec-head"><h2>Apariencia</h2><span class="mu">4 estéticas × modo dual (DD-8/DD-14)</span></div>` +
    `<div class="grid-temas">` + TEMAS_INFO.map(([k, n, d]) =>
      `<button class="tema-card glass ${S.tema === k ? "on" : ""}" data-accion="ajuste-tema" data-v="${k}">` +
      `<span class="swatch sw-${k}"></span><b>${n}</b><span class="mu">${d}</span></button>`).join("") +
    `</div>` +
    `<div class="panel glass" style="margin-top:14px"><label class="lab">Modo</label><div class="seg">` +
    `<button class="chip ${S.modo === "claro" ? "on" : ""}" data-accion="ajuste-modo" data-v="claro">${ic("sun")} Claro</button>` +
    `<button class="chip ${S.modo === "oscuro" ? "on" : ""}" data-accion="ajuste-modo" data-v="oscuro">${ic("moon")} Oscuro</button>` +
    `</div></div>` +
    `<div class="sec-head"><h2>Biblioteca</h2></div>` +
    `<div class="panel glass kv">` +
    `<div><span>Catálogo</span><b class="mono">${esc(e.catalogo || "—")}</b></div>` +
    `<div><span>Contenido</span><b>${e.fotos || 0} fotos · ${e.videos || 0} vídeos · ${e.papelera || 0} en papelera</b></div>` +
    `<div class="row-der" style="grid-column:1/-1;gap:8px">` +
    `<button class="btn sm" data-accion="ajuste-catalogo">${ic("db")} Cambiar catálogo…</button>` +
    `<button class="btn sm" data-accion="mostrar-ruta" data-r="${esc(e.catalogo || "")}">${ic("external")} Mostrar</button>` +
    `</div></div>` +
    `<div class="sec-head"><h2>Motores de IA</h2></div>` +
    `<div class="panel glass">` +
    `<div class="how-row">${ic(mod.siglip2 ? "check" : "alert")}<span><b>SigLIP 2</b> (clasificación): ${mod.siglip2 ? "pesos encontrados" : "no encontrados"} — coloca los pesos en <span class="mono">models/</span>.</span></div>` +
    `<div class="how-row">${ic(mod.buffalo ? "check" : "alert")}<span><b>buffalo_l</b> (rostros): ${mod.buffalo ? "pesos encontrados" : "no encontrados"} — licencia de investigación, sin uso comercial.</span></div>` +
    `<div class="how-row">${ic("check")}<span><b>Calidad y duplicados</b>: siempre activos (OpenCV/PIL + hashes perceptuales).</span></div>` +
    `</div>` +
    `<div class="sec-head"><h2>Datos y privacidad</h2></div>` +
    `<div class="panel glass">` +
    `<div class="how-row">${ic("db")}<span><b>100 % local</b>: sin red en ejecución; el análisis ocurre en tu CPU/GPU.</span></div>` +
    `<div class="how-row">${ic("shield")}<span><b>Originales intactos</b>: la app nunca mueve, renombra ni borra tus archivos; borrar = papelera del catálogo (30 días, reversible).</span></div>` +
    `<div class="how-row">${ic("info")}<span><b>Licencias</b>: buffalo_l (investigación/no comercial), SigLIP 2 y OpenCLIP (sus licencias), Oxford-IIIT Pets CC BY-SA 4.0.</span></div>` +
    `</div>` +
    `<p class="mu nota-mini" style="margin:16px 4px">VisionAI Studio 3 · interfaz según mockups aprobados (R8) · tema actual: ${esc(TEMAS_INFO.find(t => t[0] === S.tema)?.[1] || S.tema)}.</p>`;
}

/* ============================ COLUMNA DERECHA =============================== */
function renderRight() {
  const v = S.vista;
  const cr = $("#colRight");
  const e = S.estado || {};
  if (v === "inicio") {
    const man = e.manifest;
    const tags = (S.facetas && S.facetas.etiquetas || []).slice(0, 6);
    cr.innerHTML =
      `<div class="r-head"><span class="pill"><span class="gdot"></span> IA local</span></div>` +
      `<div class="card glass"><h3>Actividad reciente</h3>` +
      (man ? `<div class="act-row"><span class="a-ic">${ic("scan")}</span><div><b>Indexado completado</b><span>${fechaHora(man.finished_at)} · ${man.total} archivos</span></div></div>` : "") +
      (man && man.duration_s != null ? `<div class="act-row"><span class="a-ic">${ic("clock")}</span><div><b>Duración</b><span>${man.duration_s.toFixed(1)} s</span></div></div>` : "") +
      (!man ? `<p class="mu">Sin corridas todavía. Indexa una carpeta para empezar.</p>` : "") +
      `</div>` +
      `<div class="card glass"><h3>Almacenamiento catalogado</h3>` +
      `<b class="big-num">${bytes(e.bytes_total)}</b><p class="mu">suma de los archivos del catálogo (originales intactos)</p>` +
      `<button class="btn sm btn-wide" data-accion="mostrar-ruta" data-r="${esc(e.catalogo || "")}">${ic("db")} Mostrar catálogo</button></div>` +
      (tags.length ? `<div class="card glass"><h3>Etiquetas frecuentes</h3><div class="chips">` +
        tags.map(t => `<button class="chip-t" data-accion="fil-etiqueta" data-v="${esc(t.nombre)}">${esc(t.nombre)} <b>${t.n}</b></button>`).join("") +
        `</div></div>` : "");
  } else if (v === "galeria") {
    const f = S.facetas || {categorias: []};
    cr.innerHTML =
      `<div class="card glass"><h3>Categorías</h3>` +
      (f.categorias.length ? f.categorias.slice(0, 8).map(c =>
        `<div class="tag-row"><span class="nm">${esc(c.nombre)}</span><span class="bar"><i style="width:${Math.round(100 * c.n / f.categorias[0].n)}%"></i></span><span class="ct">${c.n}</span></div>`).join("")
        : `<p class="mu">Se rellenan al indexar con etiquetas de IA.</p>`) + `</div>` +
      `<div class="card glass"><h3>Consejo</h3><p class="mu">Haz clic en una foto para ver el detalle y las sugerencias de la IA. Usa el check (o el modo Seleccionar) para acciones por lotes; todo lo masivo pide confirmación con su alcance.</p></div>`;
  } else if (v === "duplicados") {
    cr.innerHTML =
      `<div class="card glass"><h3>Cómo se detectan</h3>` +
      `<div class="how-row">${ic("copy")}<span><b>Hash perceptual</b> (phash): candidatos casi idénticos.</span></div>` +
      `<div class="how-row">${ic("sparkles")}<span><b>Embedding CLIP</b>: confirmación por similitud semántica (coseno ≥ 0,9).</span></div>` +
      `<div class="how-row">${ic("check")}<span><b>La mejor copia</b> se marca por puntuación de calidad (DEC-2/GAL-5).</span></div>` +
      `<div class="how-row">${ic("trash")}<span>Papelar = sale del catálogo, recuperable 30 días. El disco no se toca.</span></div></div>`;
  } else if (v === "indexar") {
    cr.innerHTML =
      `<div class="card glass"><h3>Qué hace el indexado</h3>` +
      `<div class="how-row">${ic("scan")}<span><b>Escaneo</b> de la carpeta (imágenes y vídeos).</span></div>` +
      `<div class="how-row">${ic("eye")}<span><b>Calidad</b>: desenfoque, exposición, resolución.</span></div>` +
      `<div class="how-row">${ic("sparkles")}<span><b>Clasificación</b> SigLIP 2 + etiquetas automáticas (si hay pesos).</span></div>` +
      `<div class="how-row">${ic("user")}<span><b>Rostros</b> buffalo_l: detección y agrupación (si hay pesos).</span></div>` +
      `<div class="how-row">${ic("copy")}<span><b>Dedup</b> del lote y manifest para el informe.</span></div>` +
      `<div class="how-row">${ic("check")}<span><b>Resume</b>: los archivos ya analizados con el mismo hash no se repiten.</span></div></div>`;
  } else if (v === "papelera") {
    cr.innerHTML =
      `<div class="card glass"><h3>Retención</h3>` +
      `<div class="trash-hero"><span class="big">${ic("clock")}</span><div><b>30 días</b><span>recuperables con un clic</span></div></div>` +
      `<div class="how-row">${ic("info")}<span>La papelera es del <b>catálogo</b>: tus archivos originales siguen donde están, intactos.</span></div></div>`;
  } else if (v === "personas") {
    cr.innerHTML =
      `<div class="card glass"><h3>Cómo funciona</h3>` +
      `<div class="how-row">${ic("people")}<span><b>Agrupar</b>: clusters anónimos de rostros detectados.</span></div>` +
      `<div class="how-row">${ic("user")}<span><b>Asignar</b>: selecciona fotos en la galería → «Rostros → persona».</span></div>` +
      `<div class="how-row">${ic("x")}<span><b>No pertenece</b>: rechazo persistente (anti-rescan) y deshacible.</span></div></div>`;
  } else {
    cr.innerHTML = `<div class="card glass"><h3>VisionAI Studio 3</h3><p class="mu">Organización local de fotos con IA. Tus archivos son tuyos: la app nunca los mueve ni los borra sin que tú lo digas.</p></div>`;
  }
}

/* ============================ VISOR (GAL-4) ================================= */
async function abrirVisor(id) {
  const d = await safe("detalle", id);
  if (!d) return;
  S.visorId = id; S.visorDatos = d;
  const it = d.item;
  const top3 = (it.top3 || []).map(t => {
    const [label, score, margen] = t;
    return `<div class="score-row"><span class="nm">${esc(label)}</span>` +
      `<span class="bar"><i style="width:${Math.round(100 * (score || 0))}%"></i></span>` +
      `<span class="ct">${Math.round(100 * (score || 0))}%</span>` +
      `<span class="marg" title="margen sobre la segunda opción">${(margen ?? 0).toFixed(3)}</span></div>`;
  }).join("");
  const q = d.quality || {};
  const flags = [q.es_borrosa && "borrosa", q.es_subexpuesta && "subexpuesta",
                 q.es_sobreexpuesta && "sobreexpuesta", q.es_baja_resolucion && "baja resolución",
                 q.es_screenshot && "captura de pantalla"].filter(Boolean);
  const caras = (d.caras || []).map(c =>
    `<span class="chip-t">${ic("user")} ${esc(c.persona || "sin asignar")}${c.state === "rejected" ? " · rechazado" : ""}</span>`).join(" ");
  const similar = (d.similar || []).map(s =>
    `<button class="sim-t" data-accion="visor-similar" data-id="${s.id}" title="${esc(s.nombre)}"><img data-thumb="${s.id}" alt=""></button>`).join("");
  $("#visor").innerHTML =
    `<div class="visor-panel glass">` +
    `<div class="visor-img">${d.grande ? `<img src="${d.grande}" alt="${esc(it.nombre)}">` : `<span class="ph-na big">${ic(it.video ? "film" : "image")}</span>`}` +
    `<button class="visor-x icon-btn" data-accion="visor-cerrar" aria-label="Cerrar">${ic("x")}</button></div>` +
    `<div class="visor-info">` +
    `<h2>${esc(it.nombre)}</h2>` +
    `<div class="kv visor-kv">` +
    `<div><span>Fecha</span><b>${fecha(it.mtime)}</b></div>` +
    `<div><span>Dimensiones</span><b>${it.ancho && it.alto ? it.ancho + " × " + it.alto : "—"}</b></div>` +
    `<div><span>Tamaño</span><b>${bytes(d.tamano_bytes)}</b></div>` +
    `<div><span>Tipo</span><b>${it.video ? "Vídeo" : "Imagen"}</b></div>` +
    `</div>` +
    `<p class="mono ruta" title="${esc(it.ruta)}">${esc(it.ruta)}</p>` +
    (top3 ? `<div class="visor-sec"><h3>${ic("sparkles")} Sugerencias de la IA</h3>${top3}` +
      ((it.auto_tags || []).length ? `<div class="chips" style="margin-top:8px">${it.auto_tags.map(t => `<span class="chip-t">${esc(t)}</span>`).join("")}</div>` : "") +
      (flags.length ? `<p class="mu" style="margin-top:8px">Calidad: ${flags.join(", ")}${q.score != null ? ` · puntuación ${q.score.toFixed(2)}` : ""}</p>` : "") +
      `</div>` : `<p class="mu">Este archivo aún no tiene análisis de IA (indexa la carpeta con etiquetas para clasificarlo).</p>`) +
    ((d.caras || []).length ? `<div class="visor-sec"><h3>${ic("user")} Rostros</h3><div class="chips">${caras}</div></div>` : "") +
    (similar ? `<div class="visor-sec"><h3>${ic("copy")} Fotos similares</h3><div class="sim-row">${similar}</div></div>` : "") +
    `<div class="visor-acc">` +
    `<button class="btn sm" data-accion="visor-fav">${ic("heart")} ${it.favorito ? "Quitar favorito" : "Favorito"}</button>` +
    `<button class="btn sm" data-accion="visor-album">${ic("folder")} Añadir a álbum</button>` +
    `<button class="btn sm" data-accion="visor-abrir">${ic("external")} Abrir</button>` +
    `<button class="btn sm" data-accion="visor-mostrar">${ic("eye")} Mostrar en carpeta</button>` +
    `<button class="btn sm danger" data-accion="visor-papelera">${ic("trash")} Papelera</button>` +
    `</div></div></div>`;
  $("#visor").classList.add("on");
  observarThumbs($("#visor"));
}
function cerrarVisor() { $("#visor").classList.remove("on"); $("#visor").innerHTML = ""; S.visorId = null; }
function visorPasar(paso) {
  const idx = S.items.findIndex(x => x.id === S.visorId);
  if (idx < 0) return;
  const nx = S.items[idx + paso];
  if (nx) abrirVisor(nx.id);
}

/* ============================ SELECCIÓN Y ACCIONES ========================== */
function toggleSel(id) { if (S.sel.has(id)) S.sel.delete(id); else S.sel.add(id); pintaSel(); }
function idsSel() { return Array.from(S.sel); }
function pintaSel() {
  $$(".ph").forEach(f => f.classList.toggle("sel", S.sel.has(Number(f.dataset.id))));
  const bar = $("#selbar");
  bar.hidden = S.sel.size === 0;
  $("#selN").textContent = String(S.sel.size);
}

async function accionPapelera(ids) {
  const ok = await dlgConfirm({
    titulo: "Mover a la papelera",
    texto: `<b>${ids.length} archivo${ids.length === 1 ? "" : "s"}</b> irán a la papelera de la app, recuperables durante 30 días. Los originales en tu disco <b>no se tocan</b>.`,
    ok: "Mover a la papelera", peligro: true,
  });
  if (!ok) return;
  const r = await safe("papelera", ids);
  if (r) { S.sel.clear(); pintaSel(); toast(r.mensaje); await refrescar(); await renderVista(); }
}

async function accionCaraAsignar() {
  const ids = idsSel();
  const personas = await safe("personas_lista") || [];
  const opciones = personas.map(p => ({id: p.id, label: p.nombre, sub: `${p.n} rostros`}));
  opciones.push({id: "nueva", label: "Nueva persona…", sub: "crear y asociar"});
  const op = await dlgLista({
    titulo: "Asociar rostros a una persona",
    texto: `Los rostros detectados en <b>${ids.length} foto${ids.length === 1 ? "" : "s"}</b> se asociarán a la persona elegida (FAC-5). Es deshacible.`,
    opciones,
  });
  if (!op) return;
  if (op.id === "nueva") {
    const nombre = await dlgPrompt({titulo: "Nueva persona", placeholder: "Nombre (p. ej.: Marta)", ok: "Crear y asociar"});
    if (!nombre) return;
    const r = await safe("caras_crear_y_asociar", ids, nombre);
    if (r !== null) { toast(`Rostros asociando a «${nombre}»…`); arrancarPoll(); }
  } else {
    const r = await safe("caras_asociar", ids, op.id);
    if (r !== null) { toast("Asociando rostros…"); arrancarPoll(); }
  }
  S.sel.clear(); pintaSel();
}

async function accionCaraRechazar() {
  const ids = idsSel();
  const personas = await safe("personas_lista") || [];
  if (!personas.length) { toast("No hay personas a las que rechazar rostros.", "alert"); return; }
  const op = await dlgLista({
    titulo: "«No pertenece» a…",
    texto: `Los rostros de <b>${ids.length} foto${ids.length === 1 ? "" : "s"}</b> quedarán marcados como que no pertenecen a esta persona (FAC-6). El rechazo persiste y es deshacible.`,
    opciones: personas.map(p => ({id: p.id, label: p.nombre, sub: `${p.n} rostros`})),
  });
  if (!op) return;
  const r = await safe("caras_rechazar", ids, op.id);
  if (r !== null) { toast("Marcando rostros…"); arrancarPoll(); }
  S.sel.clear(); pintaSel();
}

async function accionTag(quitar) {
  const ids = idsSel();
  const nombre = await dlgPrompt({
    titulo: quitar ? "Quitar etiqueta" : "Añadir etiqueta",
    texto: `Se aplicará a <b>${ids.length} foto${ids.length === 1 ? "" : "s"}</b>. Deshacible con el botón de deshacer.`,
    placeholder: "Nombre de la etiqueta", valor: S.ultimaTag,
    ok: quitar ? "Quitar" : "Añadir",
  });
  if (!nombre) return;
  S.ultimaTag = nombre;
  const r = await safe("etiquetar", ids, nombre, quitar);
  if (r) { toast(r.mensaje); await refrescar(); await renderVista(); }
}

async function accionAlbumAdd() {
  const ids = idsSel();
  const albums = await safe("albums_lista") || [];
  const opciones = albums.map(a => ({id: a.id, label: a.nombre, sub: `${a.n} fotos`}));
  opciones.push({id: "nuevo", label: "Nuevo álbum…", sub: "crear y añadir"});
  const op = await dlgLista({titulo: "Añadir a álbum", texto: `<b>${ids.length} foto${ids.length === 1 ? "" : "s"}</b> seleccionada(s).`, opciones});
  if (!op) return;
  let aid = op.id;
  if (aid === "nuevo") {
    const nombre = await dlgPrompt({titulo: "Nuevo álbum", placeholder: "Nombre del álbum", ok: "Crear"});
    if (!nombre) return;
    const r = await safe("album_crear", nombre);
    if (!r) return;
    aid = r.id;
  }
  const r = await safe("album_anadir", ids, aid);
  if (r) { toast(`${r.n} foto(s) añadidas al álbum.`); await refrescar(); }
}

/* ---- progreso flotante ------------------------------------------------------ */
function arrancarPoll() {
  if (S.pollTimer) return;
  S.tareaActiva = true;
  $("#prog").hidden = false;
  S.pollTimer = setInterval(pollar, 500);
  pollar();
}
async function pollar() {
  let t;
  try { t = await api("progreso"); } catch { return; }
  const pct = t.total > 0 ? Math.round(100 * t.hecho / t.total) : (t.activa ? 4 : 100);
  $("#progTit").textContent = t.tipo === "indexar" ? "Indexando…" :
    t.tipo === "caras" ? "Corrigiendo rostros…" : t.tipo === "agrupar" ? "Agrupando rostros…" :
    t.tipo === "duplicados" ? "Analizando duplicados…" : "Trabajando…";
  $("#progBar").style.width = pct + "%";
  $("#progMsg").textContent = t.error ? "" : (t.mensaje || "");
  if (!t.activa) {
    clearInterval(S.pollTimer); S.pollTimer = null; S.tareaActiva = false;
    $("#prog").hidden = true;
    if (t.error) toast(t.error, "alert");
    else if (t.resultado) {
      const r = t.resultado;
      if (r.total != null) toast(`Indexado: ${r.organizadas} organizadas · ${r.revision} en revisión · ${r.grupos} grupos de duplicados${r.errores ? ` · ${r.errores} errores` : ""}.`);
      else if (r.cambios != null) toast(`Corrección aplicada a ${r.cambios} elemento(s). Deshacible.`);
      else if (r.personas != null) toast(`${r.personas} persona(s) anónima(s) creada(s) por agrupación.`);
      else if (r.grupos != null) toast(`Análisis de duplicados: ${r.grupos} grupo(s).`);
      else toast("Tarea completada.");
    }
    await refrescar();
    await renderVista();
  }
}

async function refrescar() {
  S.estado = await safe("estado");
  pintaNav();
  S.facetas = await safe("facetas");
}

/* ============================ EVENTOS ======================================= */
async function manejarAccion(btn) {
  const acc = btn.dataset.accion;
  const id = btn.dataset.id ? Number(btn.dataset.id) : null;
  switch (acc) {
    /* navegación */
    case "ir-indexar": return go("indexar");
    case "ir-galeria": return go("galeria");
    case "ir-duplicados": return go("duplicados");
    case "ir-informe": return go("informe");
    /* indexar */
    case "indexar-explorar": {
      const r = await safe("elegir_carpeta");
      if (r && r.ruta) { S.carpeta = r.ruta; const i = $("#inpCarpeta"); if (i) i.value = r.ruta; }
      return;
    }
    case "indexar-iniciar": {
      const carp = ($("#inpCarpeta") || {}).value?.trim() || S.carpeta;
      const ets = ($("#inpEtiquetas") || {}).value?.trim() ?? S.etiquetas;
      const exp = !!($("#chkExport") || {}).checked;
      if (!carp) { toast("Elige primero una carpeta.", "alert"); return; }
      const r = await safe("indexar", carp, ets, exp);
      if (r) { arrancarPoll(); toast("Indexado iniciado."); }
      return;
    }
    /* galería: filtros */
    case "fil-todas": S.filtros.categoria = null; S.filtros.favorito = false; S.filtros.video = false; S.filtros.q = ""; $("#q").value = ""; return renderGaleria();
    case "fil-cat": S.filtros.categoria = (S.filtros.categoria === btn.dataset.v ? null : btn.dataset.v); return renderGaleria();
    case "fil-fav": S.filtros.favorito = !S.filtros.favorito; return renderGaleria();
    case "fil-video": S.filtros.video = !S.filtros.video; return renderGaleria();
    case "fil-etiqueta": S.filtros.etiqueta = btn.dataset.v; S.filtros.categoria = null; S.ctxNombre = `Etiqueta: ${btn.dataset.v}`; return go("galeria", {etiqueta: btn.dataset.v, categoria: null}, S.ctxNombre);
    case "fil-limpiar-ctx": S.filtros.etiqueta = null; S.filtros.album_id = null; S.filtros.persona_id = null; S.ctxNombre = null; return go("galeria", S.filtros, null);
    case "modo-sel": S.modoSel = !S.modoSel; $$('.ph').forEach(f => f.classList.toggle("modo-sel", S.modoSel)); btn.classList.toggle("on", S.modoSel); return;
    case "cargar-mas": return cargarMas();
    /* selección */
    case "sel-todo": S.items.forEach(it => S.sel.add(it.id)); pintaSel(); return;
    case "sel-limpiar": S.sel.clear(); pintaSel(); return;
    case "tag-add": return accionTag(false);
    case "tag-rm": return accionTag(true);
    case "album-add": return accionAlbumAdd();
    case "fav": {
      const r = await safe("favorito", idsSel(), true);
      if (r) { toast(`${r.n} foto(s) marcadas como favoritas.`); S.sel.clear(); pintaSel(); await renderVista(); }
      return;
    }
    case "cara-asignar": return accionCaraAsignar();
    case "cara-rechazar": return accionCaraRechazar();
    case "papelera": return accionPapelera(idsSel());
    case "deshacer": {
      const r = await safe("deshacer");
      if (r) { toast(r.mensaje); await renderVista(); }
      return;
    }
    /* álbumes */
    case "album-nuevo": {
      const nombre = await dlgPrompt({titulo: "Nuevo álbum", placeholder: "Nombre del álbum", ok: "Crear"});
      if (!nombre) return;
      const r = await safe("album_crear", nombre);
      if (r) { toast(`Álbum «${nombre}» creado.`); await refrescar(); return renderAlbumes(); }
      return;
    }
    case "album-abrir": {
      const alb = (await safe("albums_lista") || []).find(a => a.id === id);
      return go("galeria", {album_id: id}, alb ? `Álbum: ${alb.nombre}` : "Álbum");
    }
    case "album-renombrar": {
      const actual = (await safe("albums_lista") || []).find(a => a.id === id);
      const nombre = await dlgPrompt({titulo: "Renombrar álbum", valor: actual ? actual.nombre : "", ok: "Renombrar"});
      if (!nombre) return;
      const r = await safe("album_renombrar", id, nombre);
      if (r) { await renderAlbumes(); return; }
      return;
    }
    case "album-borrar": {
      const ok = await dlgConfirm({titulo: "Borrar álbum", peligro: true, ok: "Disolver álbum",
        texto: `El álbum se disolverá. <b>Las fotos no se borran</b> (ALB-1): siguen en tu biblioteca.`});
      if (!ok) return;
      const r = await safe("album_borrar", id);
      if (r) { toast("Álbum disuelto."); await refrescar(); return renderAlbumes(); }
      return;
    }
    /* etiquetas / personas */
    case "etiqueta-nueva": {
      const nombre = await dlgPrompt({titulo: "Nueva etiqueta", placeholder: "Nombre", ok: "Crear"});
      if (!nombre) return;
      const r = await safe("etiqueta_crear", nombre);
      if (r) { toast(`Etiqueta «${nombre}» creada. Úsala al etiquetar fotos.`); await refrescar(); return renderEtiquetas(); }
      return;
    }
    case "persona-nueva": {
      const nombre = await dlgPrompt({titulo: "Nueva persona", placeholder: "Nombre", ok: "Crear"});
      if (!nombre) return;
      const r = await safe("persona_crear", nombre);
      if (r) { toast(`Persona «${nombre}» creada.`); await refrescar(); return renderPersonas(); }
      return;
    }
    case "persona-fotos": {
      const p = (await safe("personas_lista") || []).find(x => x.id === id);
      return go("galeria", {persona_id: id}, p ? `Persona: ${p.nombre}` : "Persona");
    }
    case "persona-renombrar": {
      const nombre = await dlgPrompt({titulo: "Renombrar persona", valor: btn.dataset.n || "", ok: "Renombrar"});
      if (!nombre) return;
      const r = await safe("persona_renombrar", id, nombre);
      if (r) { await renderPersonas(); return; }
      return;
    }
    case "persona-borrar": {
      const ok = await dlgConfirm({titulo: "Eliminar persona", peligro: true, ok: "Eliminar",
        texto: `«${esc(btn.dataset.n || "")}» se eliminará; sus rostros quedarán <b>sin asignar</b> (no se borran fotos).`});
      if (!ok) return;
      const r = await safe("persona_borrar", id);
      if (r) { toast("Persona eliminada."); await refrescar(); return renderPersonas(); }
      return;
    }
    case "agrupar-rostros": {
      const r = await safe("agrupar_rostros");
      if (r) { arrancarPoll(); return; }
      return;
    }
    /* duplicados */
    case "dups-analizar": {
      const r = await safe("duplicados_analizar");
      if (r) { arrancarPoll(); return; }
      return;
    }
    case "dups-miembro": return accionPapelera([id]);
    case "dups-grupo": {
      const ids = (btn.dataset.ids || "").split(",").filter(Boolean).map(Number);
      return accionPapelera(ids);
    }
    /* papelera */
    case "papelera-restaurar": {
      const r = await safe("restaurar", [id]);
      if (r) { toast("Foto restaurada al catálogo."); await refrescar(); return renderPapelera(); }
      return;
    }
    case "papelera-vaciar": {
      const n = (S.estado || {}).papelera || 0;
      const ok = await dlgConfirm({titulo: "Vaciar la papelera", peligro: true, ok: "Vaciar definitivamente",
        texto: `<b>${n} archivo${n === 1 ? "" : "s"}</b> se retirarán del catálogo de forma <b>no reversible</b>. Los originales en tu disco no se tocan. ¿Continuar?`});
      if (!ok) return;
      const ok2 = await dlgConfirm({titulo: "¿Seguro?", peligro: true, ok: "Sí, vaciar",
        texto: "Esta es la única acción que no se puede deshacer desde la app (DEC-5)."});
      if (!ok2) return;
      const r = await safe("vaciar_papelera");
      if (r) { toast(r.mensaje); await refrescar(); return renderPapelera(); }
      return;
    }
    /* visor */
    case "visor-cerrar": return cerrarVisor();
    case "visor-similar": return abrirVisor(id);
    case "visor-fav": {
      const r = await safe("favorito", [S.visorId], !S.visorDatos.item.favorito);
      if (r) { toast("Favorito actualizado."); return abrirVisor(S.visorId); }
      return;
    }
    case "visor-album": {
      S.sel = new Set([S.visorId]);
      await accionAlbumAdd();
      S.sel.delete(S.visorId); pintaSel();
      return;
    }
    case "visor-abrir": return safe("abrir_archivo", S.visorDatos.item.ruta);
    case "visor-mostrar": return safe("mostrar_en_carpeta", S.visorDatos.item.ruta);
    case "visor-papelera": return accionPapelera([S.visorId]).then(() => cerrarVisor());
    /* sistema */
    case "mostrar-ruta": return safe("mostrar_en_carpeta", btn.dataset.r);
    /* ajustes */
    case "ajuste-tema": return setTema(btn.dataset.v).then(() => renderAjustes());
    case "ajuste-modo": return setModo(btn.dataset.v);
    case "ajuste-catalogo": {
      const r = await safe("elegir_catalogo");
      if (r && r.ruta) {
        const ok = await dlgConfirm({titulo: "Cambiar catálogo", ok: "Cambiar y recargar",
          texto: `La app pasará a usar <span class="mono">${esc(r.ruta)}</span>. Se recargará la interfaz.`});
        if (ok) { const u = await safe("usar_catalogo", r.ruta); if (u) location.reload(); }
      }
      return;
    }
    default: break;
  }
}

function wireEventos() {
  /* clicks delegados */
  document.addEventListener("click", async ev => {
    const btn = ev.target.closest("[data-accion]");
    const fig = ev.target.closest(".ph");
    const navA = ev.target.closest("#nav a");
    if (navA) { ev.preventDefault(); await go(navA.dataset.vista); return; }
    if (btn) {
      ev.preventDefault();
      try { await manejarAccion(btn); } catch (e) { toast(String((e && e.message) || e), "alert"); }
      return;
    }
    if (fig && $("#visor").contains(fig)) return;
    if (fig) {
      if (ev.target.closest(".cbx") || S.modoSel) { toggleSel(Number(fig.dataset.id)); return; }
      await abrirVisor(Number(fig.dataset.id));
      return;
    }
    /* cerrar scrims al pulsar el fondo */
    if (ev.target.id === "scrim") { cerrarDialogo(); }
    if (ev.target.id === "visor") { cerrarVisor(); }
    const temaDot = ev.target.closest(".dot-th");
    if (temaDot) await setTema(temaDot.dataset.tema);
  });

  /* teclado */
  document.addEventListener("keydown", ev => {
    if (ev.key === "Escape") {
      if ($("#scrim").classList.contains("on")) { const c = $("#dlgCancel"); if (c) c.click(); else cerrarDialogo(); return; }
      if ($("#visor").classList.contains("on")) { cerrarVisor(); return; }
    }
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "k") { ev.preventDefault(); $("#q").focus(); return; }
    if ($("#visor").classList.contains("on")) {
      if (ev.key === "ArrowRight") visorPasar(1);
      if (ev.key === "ArrowLeft") visorPasar(-1);
    }
    if (S.vista === "galeria" && ev.key === "Delete" && S.sel.size &&
        !["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement.tagName)) {
      accionPapelera(idsSel());
    }
  });

  /* búsqueda global (debounce) */
  let qT = null;
  $("#q").addEventListener("input", ev => {
    clearTimeout(qT);
    const v = ev.target.value;
    qT = setTimeout(async () => {
      S.filtros.q = v.trim();
      if (S.vista !== "galeria") await go("galeria", S.filtros, null);
      else await renderGaleria();
    }, 350);
  });

  /* modo claro/oscuro */
  $("#tglModo").addEventListener("click", () => setModo(S.modo === "claro" ? "oscuro" : "claro"));
  $("#progCancel").addEventListener("click", async () => { await safe("cancelar"); toast("Cancelando…"); });
}

/* ============================ ARRANQUE ====================================== */
let _bannerVisto = false;
let _booted = false;

function bannerSinApi() {
  if (_bannerVisto || !$("#mid")) return;
  _bannerVisto = true;
  $("#mid").insertAdjacentHTML("afterbegin",
    `<div class="note" id="banner-api">${ic("alert")} <b>API no disponible.</b> Esta interfaz necesita la ventana nativa:
     ejecuta la app con <span class="mono">VisionAI_Studio.bat</span> (o <span class="mono">python -m visionai.gui_web</span>).
     Abrirla en un navegador normal no puede hablar con el catálogo SQLite.</div>`);
}

function quitarBannerApi() {
  const b = $("#banner-api");
  if (b) b.remove();
  _bannerVisto = false;
}

async function boot() {
  if (_booted) return;
  if (!API()) { bannerSinApi(); return; }
  _booted = true;
  quitarBannerApi();
  wireEventos();
  const est = await safe("estado");
  if (!est) return;
  S.estado = est;
  aplicarTema(est.ajustes.tema);
  aplicarModo(est.ajustes.modo);
  S.carpeta = est.ajustes.ultima_carpeta || "";
  S.etiquetas = est.ajustes.etiquetas || "";
  pintaNav();
  S.facetas = await safe("facetas");
  await go("inicio");
  if (est.tarea && est.tarea.activa) arrancarPoll();
}

/* El bridge de pywebview se inyecta después del load y el evento
   `pywebviewready` puede dispararse antes de que este script escuche:
   sondeamos la API cada 200 ms (hasta ~20 s) en vez de fiarnos de un solo
   disparo. Si nunca llega (página abierta en un navegador normal), el banner
   lo dice con honestidad. */
let _intentosBridge = 0;
function sondearBridge() {
  if (_booted) return;
  if (API()) { boot(); return; }
  if (++_intentosBridge > 100) { bannerSinApi(); return; }
  setTimeout(sondearBridge, 200);
}

if (document.readyState === "complete") sondearBridge();
else window.addEventListener("load", sondearBridge);
document.addEventListener("pywebviewready", sondearBridge);
