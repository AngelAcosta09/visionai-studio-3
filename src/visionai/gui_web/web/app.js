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
  thumbsBase: "",             // Fase 3.2: URL base de miniaturas ("" = flujo por lotes)
  vista: "galeria",
  tema: "aurora",
  modo: "claro",
  filtros: {q: "", categoria: null, etiqueta: null, album_id: null, tema_id: null,
            persona_id: null, favorito: false, video: false, imagen: false, orden: "recientes"},
  ctxNombre: null,            // nombre del filtro contextual (álbum/persona/etiqueta)
  items: [], total: 0,
  sel: new Set(),
  persSel: new Set(),         // tarjetas de personas marcadas para acciones en lote (dic 2026)
  modoSel: false,
  dups: null,
  facetas: null,
  visorId: null,
  visorDatos: null,
  navIds: null,                // ids del contexto de navegación del visor (duplicados, etc.)
  volumen: 0.8,                // control de volumen del reproductor (punto 4): persistente en la sesión
  muteado: false,
  pollTimer: null,
  tareaActiva: false,
  ultimaTag: "",
  carpeta: "", etiquetas: "",
  tax: null, taxSel: null,      // taxonomía integrada (CLS-1): null = todas activas
  tamThumb: 220,                // ancho de miniatura de la galería (slider, dic 2026)
  etaAbierta: null,             // etiqueta desplegada en la pestaña Etiquetas (dic 2026)
  etaLim: 240,                  // archivos que muestra el despliegue (eta-mas amplía)
  etaIds: null,                 // ids desplegados en la pestaña Etiquetas (visor los recorre)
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
function num(n) {  // separador de miles español (4.117, no 4117)
  if (n == null || isNaN(n)) return "0";
  return Number(n).toLocaleString("es-ES");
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
/* Filtra opciones de un dlgLista ignorando mayúsculas y acentos (los nombres
   del catálogo llevan ambos). Devuelve pares {o, i} con el índice ORIGINAL:
   la lista puede estar filtrada, pero la selección sigue apuntando a la opción
   correcta. */
function filtrarOpciones(opciones, filtro) {
  const norm = s => String(s ?? "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const q = norm(filtro);
  return opciones.map((o, i) => ({o, i}))
    .filter(({o}) => !q || norm(o.label).includes(q) || norm(o.sub || "").includes(q));
}
function dlgLista({titulo, texto = "", opciones = [], ok = null, buscar = false}) {
  return new Promise(res => {
    const selar = () => $$(".dlg-op").forEach(b => b.onclick = () => {
      const o = opciones[Number(b.dataset.i)];
      cerrarDialogo(); res(o || null);
    });
    const pintaLista = (filtro = "") => {
      const dl = $(".dlg-list");
      if (!dl) return;
      const filas = filtrarOpciones(opciones, filtro).map(({o, i}) =>
        `<button class="dlg-op" data-i="${i}"><b>${esc(o.label)}</b>` +
        (o.sub ? `<span>${esc(o.sub)}</span>` : "") + ic("arrow") + `</button>`).join("");
      dl.innerHTML = filas || `<p class="mu">${filtro ? `Sin coincidencias para «${esc(filtro)}».` : "No hay opciones."}</p>`;
      selar();
    };
    // El esqueleto del diálogo (incluido el campo de búsqueda) se pinta UNA sola
    // vez; al filtrar sólo se repinta .dlg-list. Reconstruir el campo en cada
    // pulsación rompería la composición IME y la posición del cursor.
    $("#scrim").innerHTML =
      `<div class="dialog"><div class="d-head"><div class="d-ic" style="background:color-mix(in srgb,var(--acc1) 18%,transparent);border-color:color-mix(in srgb,var(--acc1) 40%,transparent);color:var(--acc1)">${ic("chev")}</div>` +
      `<div><h3>${esc(titulo)}</h3>${texto ? `<p>${texto}</p>` : ""}</div></div>` +
      (buscar ? `<input class="inp" id="dlgBusca" placeholder="Buscar…" autocomplete="off" aria-label="Buscar por nombre">` : "") +
      `<div class="dlg-list"></div>` +
      `<div class="row"><button class="btn ghost" id="dlgCancel">Cancelar</button></div></div>`;
    $("#scrim").classList.add("on");
    $("#dlgCancel").onclick = () => { cerrarDialogo(); res(null); };
    pintaLista("");
    const inp = $("#dlgBusca");
    if (inp) { inp.oninput = () => pintaLista(inp.value); inp.focus(); }
  });
}

/* ---- miniaturas perezosas (lotes vía api.miniaturas) ---------------------- */
const THUMBS_LOTE = 64;  // por debajo del límite del puente (200 ids)
const thumbsActivas = new Map();
const pedidosThumb = new Set();
let flushT = null;
let enviandoThumbs = false;
const ioThumbs = new IntersectionObserver(entries => {
  for (const {target, isIntersecting} of entries) {
    const thumb = thumbsActivas.get(target);
    if (!isIntersecting || !thumb || thumb.encolada || !target.isConnected) continue;
    ioThumbs.unobserve(target);
    thumb.encolada = true;
    pedidosThumb.add(target);
  }
  programarThumbs();
}, {rootMargin: "420px"});

function programarThumbs() {
  if (!enviandoThumbs && flushT == null && pedidosThumb.size) flushT = setTimeout(flushThumbs, 80);
}

/* Tamaños de petición cuantizados: la caché de miniaturas indexa por
   (archivo, mtime, tamaño); limitar los tamaños posibles evita multiplicar
   entradas de caché cuando el usuario mueve el slider de tamaño. */
const TAMS_THUMB = [240, 320, 400, 480];
function tamPedidoThumbs() {
  const nec = Math.ceil((S.tamThumb || 220) * 1.25);
  return TAMS_THUMB.find(s => s >= nec) || 480;
}

/* Fase 3.2: con thumbs_base (servidor local 127.0.0.1) la miniatura se pide
   directa con <img src=...> y lazy-load nativo del navegador; sin ella se
   conserva el flujo por lotes de api("miniaturas", ...) (data-thumb). */
function attrsThumb(id) {
  if (S.thumbsBase) {
    return `data-th="${id}" src="${S.thumbsBase}${id}?tam=${tamPedidoThumbs()}" loading="lazy"`;
  }
  return `data-thumb="${id}" loading="lazy"`;
}

/* Las miniaturas HTTP que fallan (archivo ilegible o desaparecido) se
   sustituyen por el mismo placeholder del flujo por lotes. Los errores de
   carga no burbujean: se capturan en fase de captura desde document. */
document.addEventListener("error", ev => {
  const im = ev.target;
  if (!im || im.tagName !== "IMG" || !im.dataset.th) return;
  const na = document.createElement("span");
  na.className = "ph-na";
  const ar = im.style && im.style.aspectRatio;
  if (ar) na.style.aspectRatio = ar;  // conserva el hueco reservado
  na.innerHTML = ic("image");
  im.replaceWith(na);
}, true);
function aplicarTamThumb(v, guardar = false) {
  /* Valor continuo (sin alinear a múltiplos de 20): ese redondeo creaba los
     «puntos muertos» al arrastrar. Las miniaturas se siguen pidiendo en
     tamaños cuantizados (tamPedidoThumbs), así que la caché no se multiplica. */
  const n = Math.max(160, Math.min(320, Math.round(Number(v) || 220)));
  S.tamThumb = n;
  const de = document.documentElement;
  if (de && de.style) de.style.setProperty("--thumb-w", n + "px");
  const rng = document.querySelector('[data-rol="tamRange"]');
  if (rng && Number(rng.value) !== n) rng.value = String(n);
  if (guardar) api("guardar_ajustes", S.tema, S.modo, n).catch(() => {});
  /* El nº de columnas depende de --thumb-w: al cruzar un umbral hay que
     redistribuir; dentro del mismo umbral refluirGaleria no mueve nada. */
  refluirGaleria();
}

async function flushThumbs() {
  flushT = null;
  if (enviandoThumbs) return;
  const lote = [], ids = new Set();
  for (const im of pedidosThumb) {
    const thumb = thumbsActivas.get(im);
    if (!thumb || !im.isConnected) {
      pedidosThumb.delete(im);
      thumbsActivas.delete(im);
      continue;
    }
    if (!ids.has(thumb.id) && ids.size === THUMBS_LOTE) continue;
    ids.add(thumb.id);
    lote.push([im, thumb]);
    pedidosThumb.delete(im);
  }
  if (!lote.length) return;
  enviandoThumbs = true;
  try {
    const r = await api("miniaturas", [...ids], tamPedidoThumbs()).catch(() => null);
    for (const [im, thumb] of lote) {
      if (thumbsActivas.get(im) !== thumb) continue;  // vista sustituida durante el await
      thumbsActivas.delete(im);
      if (!im.isConnected || !thumb.root.contains(im)) continue;
      // Si falló el puente no confundirlo con un archivo ilegible. Un futuro
      // render puede volver a solicitarlo; no reintentar en bucle.
      if (!r || r.ok === false || !Object.hasOwn(r, thumb.id)) continue;
      im.removeAttribute("data-thumb");
      const uri = r[thumb.id];
      if (uri) im.src = uri;
      else {
        const na = document.createElement("span");
        na.className = "ph-na";
        // El sustituto hereda la proporción reservada: si no, el hueco cambia
        // de altura al fallar la miniatura y reintroduce el reordenamiento.
        const ar = im.style && im.style.aspectRatio;
        if (na.style && ar) na.style.aspectRatio = ar;
        na.innerHTML = ic("image");
        im.replaceWith(na);
      }
    }
  } finally {
    enviandoThumbs = false;
    programarThumbs();
  }
}

function observarThumbs(elemento, root = elemento) {
  for (const im of elemento.querySelectorAll("img[data-thumb]")) {
    if (thumbsActivas.has(im)) continue;
    thumbsActivas.set(im, {root, id: im.dataset.thumb, encolada: false});
    ioThumbs.observe(im);
  }
}

function soltarThumbs(root) {
  for (const [im, thumb] of thumbsActivas) {
    if (thumb.root !== root) continue;
    ioThumbs.unobserve(im);
    thumbsActivas.delete(im);
    pedidosThumb.delete(im);
  }
  if (!pedidosThumb.size && flushT != null) {
    clearTimeout(flushT);
    flushT = null;
  }
}

function anexarThumbs(lista, html, root) {
  const ultimo = lista.lastElementChild;
  lista.insertAdjacentHTML("beforeend", html);
  for (let el = ultimo ? ultimo.nextElementSibling : lista.firstElementChild; el; el = el.nextElementSibling) {
    observarThumbs(el, root);
  }
}

/* ---- tema / modo ------------------------------------------------------------ */
/* ---- barra de título nativa (DWM) sigue al tema --------------------------- */
function pintarTituloBarra() {
  try {
    const tb = document.querySelector(".topbar") || document.querySelector(".tbar") || document.body;
    const m = getComputedStyle(tb).backgroundColor.match(/\d+/g);
    if (!m) return;
    const [r, g, b] = m.map(Number);
    api("pintar_titulo", (b << 16) | (g << 8) | r, S.modo !== "claro").catch(() => {});
  } catch (e) { /* best-effort: sin ventana nativa no pasa nada */ }
}

function aplicarTema(t) {
  S.tema = t;
  document.body.dataset.th = t;
  $$("#dotsTemas .dot-th").forEach(b => b.classList.toggle("on", b.dataset.tema === t));
  pintarTituloBarra();
}
function aplicarModo(m) {
  S.modo = m;
  document.body.classList.toggle("light", m === "claro");
  $("#icSol").hidden = m !== "oscuro";   // en oscuro se ofrece el sol
  $("#icLuna").hidden = m !== "claro";
  pintarTituloBarra();
}
async function setTema(t) { aplicarTema(t); await api("guardar_ajustes", t, S.modo).catch(() => {}); }
async function setModo(m) { aplicarModo(m); await api("guardar_ajustes", S.tema, m).catch(() => {}); if (S.vista === "ajustes") renderAjustes(); }

/* ---- navegación -------------------------------------------------------------- */
function pintaNav() {
  const e = S.estado; if (!e) return;
  $("#cntGaleria").textContent = (e.fotos || 0) + (e.videos || 0) ? num((e.fotos || 0) + (e.videos || 0)) : "";
  $("#cntAlbumes").textContent = e.albumes || "";
  $("#cntTemas").textContent = e.temas || "";
  $("#cntEtiquetas").textContent = e.etiquetas || "";
  $("#cntPersonas").textContent = e.personas || "";
  $("#cntPapelera").textContent = e.papelera || "";
  const bd = $("#badgeDups");
  if (e.duplicados > 0) { bd.hidden = false; bd.textContent = num(e.duplicados); }
  else bd.hidden = true;
  $("#bibliotecaResumen").textContent =
    `${num(e.fotos || 0)} fotos · ${num(e.videos || 0)} vídeos`;
}

async function go(vista, filtrosParcial = null, ctxNombre = null) {
  if (filtrosParcial !== null) {
    S.filtros = Object.assign({q: "", categoria: null, etiqueta: null, album_id: null, tema_id: null,
      persona_id: null, favorito: false, video: false, imagen: false, orden: "recientes"}, filtrosParcial);
  }
  S.ctxNombre = ctxNombre;
  if (S.vista !== vista) {
    const anterior = $("#v-" + S.vista);
    soltarThumbs(anterior);
    if (anterior) anterior.innerHTML = "";
    ++renderVisor;
  }
  S.vista = vista;
  $$("#nav a").forEach(a => a.classList.toggle("on", a.dataset.vista === vista));
  $$(".vista").forEach(s => s.classList.toggle("on", s.id === "v-" + vista));
  await renderVista();
}
let turnoVista = 0;
let renderVisor = 0;
let galeriaLista = false;
let paginaGaleria = null;
async function renderVista(v = S.vista, cargando = true) {
  if (v !== S.vista) return;  // una acción terminó después de cambiar de vista
  const turno = ++turnoVista;
  const vigente = () => v === S.vista && turno === turnoVista;
  const sec = $("#v-" + v);
  soltarThumbs(sec);
  soltarDups();
  galeriaLista = false;
  paginaGaleria = null;
  pintaSelPers();  // la barra de selección de personas solo vive en su vista
  if (cargando) sec.innerHTML = `<div class="empty"><b>Cargando…</b></div>`;
  const renderers = {inicio: renderInicio, indexar: renderIndexar, galeria: renderGaleria,
    albumes: renderAlbumes, temas: renderTemas, etiquetas: renderEtiquetas, personas: renderPersonas,
    duplicados: renderDuplicados, papelera: renderPapelera, informe: renderInforme,
    ajustes: renderAjustes};
  try { await (renderers[v] || renderInicio)(vigente); }
  catch (e) { if (vigente()) sec.innerHTML = vacio("alert", "Error al mostrar esta vista", String((e && e.message) || e)); }
  if (!vigente()) return;
  observarThumbs(sec);
  renderRight();
}

function vacio(icono, titulo, sub, extra = "") {
  return `<div class="empty"><div class="big">${ic(icono)}</div><b>${esc(titulo)}</b>` +
    (sub ? `<span>${esc(sub)}</span>` : "") + (extra ? `<div style="margin-top:16px">${extra}</div>` : "") + `</div>`;
}

/* ============================ VISTA: INICIO ================================ */
async function renderInicio(vigente) {
  const e = S.estado || {};
  const rec = await safe("listar", {limite: 12, orden: "recientes"});
  if (!vigente()) return;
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
    `<p>${num(e.fotos || 0)} fotos · ${num(e.videos || 0)} vídeos · ${num(e.albumes || 0)} álbumes · ${num(e.personas || 0)} personas` +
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
function pintaTaxonomia() {
  const t = S.tax;
  if (!t || !t.categorias) return "";
  const todas = Object.values(t.categorias).flat();
  const sel = S.taxSel;
  const activo = n => sel === null ? true : sel.has(n);
  const nota = sel === null
    ? `Las ${num(t.total)} etiquetas integradas están activas: la IA clasificará fotos y vídeos automáticamente. Pulsa una etiqueta para quitarla; lo que escribas arriba se añade a las integradas.`
    : (sel.size === 0
        ? `Sin clasificación: el indexado solo medirá calidad, hashes y duplicados. Pulsa «Usar todas» para activar las ${num(t.total)} integradas.`
        : `Usando ${num(sel.size)} de ${num(t.total)} etiquetas integradas${S.etiquetas ? " + las tuyas" : ""}.`);
  return `<div class="tax-box">` +
    `<div class="tax-head"><b>${ic("sparkles")} Taxonomía integrada</b><span class="row-der">` +
    `<button class="mini" data-accion="tax-todas">Usar todas</button>` +
    `<button class="mini" data-accion="tax-ninguna">Ninguna</button></span></div>` +
    Object.entries(t.categorias).map(([cat, noms]) =>
      `<details class="tax-cat" data-c="${esc(cat)}"${S.taxOpen && S.taxOpen.has(cat) ? " open" : ""}><summary>${esc(cat)} <b>${noms.length}</b></summary><div class="chips">` +
      noms.map(n => `<button class="chip-t tax-chip ${activo(n) ? "on" : ""}" data-accion="tax-chip" data-v="${esc(n)}">${esc(n)}</button>`).join("") +
      `</div></details>`).join("") +
    `<p class="mu nota-mini">${nota}</p></div>`;
}

function renderIndexar() {
  const e = S.estado || {};
  const man = e.manifest;
  const mod = e.modelos || {};
  $("#v-indexar").innerHTML =
    `<div class="greet"><div class="gtext"><h1>Añadir o indexar carpeta</h1>` +
    `<p>Añade la carpeta sin analizar y decide después, o ejecuta el indexado completo de una vez — todo en este equipo.</p></div></div>` +
    `<div class="sec-head"><h2>Añadir carpeta</h2></div>` +
    `<div class="panel glass">` +
    `<p class="mu">Añade tus fotos y vídeos sin analizarlos ni moverlos. Aparecerán en la galería con miniaturas; podrás iniciar el análisis cuando quieras.</p>` +
    `<label class="lab" for="inpCarpeta">Carpeta</label>` +
    `<div class="fila"><input class="inp" id="inpCarpeta" value="${esc(S.carpeta)}" placeholder="C:\\Users\\tu\\Pictures" spellcheck="false">` +
    `<button class="btn" data-accion="indexar-explorar">${ic("folder")} Examinar…</button></div>` +
    `<div class="row-der"><button class="btn pri" data-accion="anadir-carpeta" id="btnAnadir">${ic("upload")} Añadir carpeta</button></div>` +
    `</div>` +
    `<div class="sec-head"><h2>Indexar / Analizar</h2></div>` +
    `<div class="panel glass">` +
    `<p class="mu">Indexado completo de la carpeta de arriba: escaneo, calidad, clasificación, rostros y duplicados. Las filas ya registradas con «Añadir carpeta» se reutilizan: no se duplican.</p>` +
    `<label class="lab" for="inpEtiquetas">Etiquetas de la IA (opcional, separadas por comas)</label>` +
    `<input class="inp" id="inpEtiquetas" value="${esc(S.etiquetas)}" placeholder="p. ej.: playa, montaña, perro, cumpleaños" spellcheck="false">` +
    pintaTaxonomia() +
    `<label class="chk"><input type="checkbox" id="chkExport"> Crear además <b>copias</b> organizadas por categoría` +
    `<span class="mu"> — la exportación solo crea copias; no mueve los originales.</span></label>` +
    `<div class="row-der"><button class="btn pri" data-accion="indexar-iniciar" id="btnIndexar">${ic("scan")} Empezar indexado</button></div>` +
    `<p class="mu nota-mini">${mod.siglip2 ? "" : "Sin pesos SigLIP 2 no hay clasificación por categorías; "}` +
    `${mod.buffalo ? "" : "sin pesos buffalo_l no hay detección facial; "} ` +
    `el indexado sigue catalogando, evaluando calidad y deduplicando. Coloca los pesos en <span class="mono">models/</span>.</p>` +
    `</div>` +
    `<div class="sec-head"><h2>Analizar biblioteca existente</h2></div>` +
    `<div class="panel glass"><p class="mu">Analiza archivos ya catalogados sin importar archivos. Las similitudes son sugerencias para revisar, no etiquetas confirmadas.</p>` +
    `<label class="chk"><input type="checkbox" id="analisisEtiquetas" checked> Generar sugerencias de etiquetas</label>` +
    `<label class="lab" for="analisisLista">Etiquetas opcionales, separadas por comas (vacío: taxonomía integrada)</label>` +
    `<input class="inp" id="analisisLista" placeholder="p. ej.: playa, perro">` +
    `<label class="chk"><input type="checkbox" id="analisisRostros" checked> Detectar rostros</label>` +
    `<div class="row-der"><button class="btn" data-accion="analizar-biblioteca">${ic("sparkles")} Analizar biblioteca</button></div></div>` +
    (man ? `<div class="sec-head"><h2>Última corrida</h2></div>` +
      `<div class="panel glass kv">` +
      `<div><span>Carpeta</span><b class="mono">${esc(man.carpeta || "—")}</b></div>` +
      `<div><span>Fecha</span><b>${fechaHora(man.finished_at)}</b></div>` +
      `<div><span>Archivos</span><b>${man.total != null ? num(man.total) : "—"}</b></div>` +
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
  const ms = S.modoSel ? " modo-sel" : "";  // las tarjetas nuevas heredan el modo selección
  const badges =
    (it.categoria ? `<span class="ia">${ic("sparkles")}${esc(it.categoria)}</span>` : "") +
    (it.video ? `<span class="videob">${ic("play")}<i>VÍDEO</i></span>` : "") +
    (it.favorito ? `<span class="favb">${ic("heart")}</span>` : "") +
    (it.dup ? `<span class="dupb" title="Duplicado">${ic("copy")}</span>` : "");
  const tags = it.etiquetas.slice(0, 2).map(t => `<span class="tg">${esc(t.nombre)}</span>`).join("");
  // Reserva la proporción REAL del medio antes de que llegue la miniatura:
  // sin esto las columnas CSS se reorganizan cuando cada <img> gana altura
  // (el «salto» de imágenes del vídeo del usuario, dic 2026). Sin dimensiones
  // en catálogo se reserva una proporción neutra; el hueco ya queda fijado.
  const ar = (it.ancho > 0 && it.alto > 0) ? `${it.ancho}/${it.alto}`
    : (it.video ? "16/9" : "4/3");
  return `<figure class="ph${sel}${ms}" data-id="${it.id}" tabindex="0" role="button" aria-label="${esc(it.nombre)}">` +
    `<img ${attrsThumb(it.id)} alt="" style="aspect-ratio:${ar}">` +
    `<span class="cbx" title="Seleccionar">${ic("check")}</span>` +
    `<div class="ov"></div>${badges}` +
    (tags ? `<div class="tags">${tags}</div>` : "") +
    `</figure>`;
}

/* ---- Galería: columnas explícitas estables (Tanda 3, dic 2026) -----------
   Queja del usuario (captura): grandes huecos verticales entre el final de
   un lote y el comienzo del siguiente. Causa medida con 520 ítems
   sintéticos en Chrome headless: cada «Cargar más» añadía un bloque CSS
   `columns` independiente; el balanceador iguala las columnas DENTRO de un
   bloque pero no entre bloques, así que el borde inferior de cada bloque
   queda irregular (huecos medidos de 227 px, 186 px y 101 px bajo las
   columnas más cortas) y el bloque siguiente se ancla bajo la columna más
   alta.
   Solución: la galería usa columnas EXPLÍCITAS (divs .mcol gestionados por
   JS dentro de #grid). Cada tarjeta nueva se añade al final de la columna
   MÁS CORTA, con la altura estimada por la proporción que figFoto ya
   reserva (ancho/alto del catálogo o 4/3 · 16/9 de reserva):
   - «Cargar más» sólo hace append: las tarjetas existentes NO se mueven;
   - los lotes se encajan: desaparece el borde irregular entre lotes;
   - resize y slider sólo redistribuyen si cambia el NÚMERO de columnas
     (refluirGaleria); si no cambia, flex reajusta los anchos sin mover
     nada. La redistribución MUEVE las figuras existentes (no las
     recrea), de modo que las miniaturas ya cargadas, la clase .sel y los
     IntersectionObservers sobreviven al traslado.
   Con ancho desconocido (pruebas node:vm, vista oculta) o ≤1 columna se
   conserva el bloque .masonry clásico de CSS (comportamiento anterior;
   con una sola columna no hay huecos entre lotes). */
const MCOL_GAP = 10;                 /* == column-gap y margen inferior .ph */
let galeriaCols = null;              /* {n, colW, sumAr[], nFig[], h[]} | null */

function invAr(it) {                 /* alto/ancho reservado; igual que figFoto */
  return (it.ancho > 0 && it.alto > 0) ? it.alto / it.ancho : (it.video ? 9 / 16 : 3 / 4);
}
function numColumnas(W) {            /* misma fórmula que CSS column-width+gap */
  const tam = Math.max(120, Number(S.tamThumb) || 220);
  return Math.max(1, Math.floor((W + MCOL_GAP) / (tam + MCOL_GAP)));
}
function anchoColumna(W, n) { return (W - (n - 1) * MCOL_GAP) / n; }
function sincronizarAlturas() {
  if (!galeriaCols) return;
  galeriaCols.h = galeriaCols.sumAr.map((s, k) => galeriaCols.colW * s + MCOL_GAP * galeriaCols.nFig[k]);
}
function esModoColumnas(grid) {
  return !!(grid && grid.classList && grid.classList.contains("masonry-cols"));
}
function anchoMedible() {
  const g = $("#grid"), s = $("#v-galeria");
  return (g && g.clientWidth) || (s && s.clientWidth) || 0;
}

/* Reparte `items` en n columnas (greedy: cada tarjeta a la columna más
   corta) y devuelve el HTML de #grid, o null si conviene el bloque
   clásico. Deja el estado de alturas en galeriaCols. */
function construirMasonryColumnas(items, W) {
  galeriaCols = null;
  const n = numColumnas(W);
  if (n < 2) return null;            /* 1 columna: bloque clásico (sin huecos) */
  const colW = anchoColumna(W, n);
  const sumAr = new Array(n).fill(0), nFig = new Array(n).fill(0), figs = [];
  for (let i = 0; i < n; i++) figs.push([]);
  for (const it of items) {
    let k = 0;
    for (let j = 1; j < n; j++)
      if (colW * sumAr[j] + MCOL_GAP * nFig[j] < colW * sumAr[k] + MCOL_GAP * nFig[k]) k = j;
    figs[k].push(figFoto(it));
    sumAr[k] += invAr(it); nFig[k]++;
  }
  galeriaCols = {n, colW, sumAr, nFig, h: []};
  sincronizarAlturas();
  return `<div class="masonry-cols" id="grid">` +
    figs.map(f => `<div class="mcol">${f.join("")}</div>`).join("") + `</div>`;
}

/* Redistribuye las figuras YA EXISTENTES de #grid en n columnas (cambio de
   ancho real: resize o slider que cruza un umbral). Mueve los nodos, no
   los recrea: miniaturas cargadas, selección y observadores sobreviven.
   Orden determinista por catálogo (S.items): mismos datos → misma
   distribución. Las figuras huérfanas (id fuera de S.items) van al final
   de la columna más corta con reserva neutra. */
function redistribuirGrid(grid, n, W) {
  const porId = new Map();
  for (const f of $$(":scope > .mcol > .ph", grid)) porId.set(String(f.dataset.id), f);
  const colW = anchoColumna(W, n);
  const cols = [];
  for (let i = 0; i < n; i++) {
    const d = document.createElement("div");
    d.className = "mcol";
    cols.push(d);
  }
  const sumAr = new Array(n).fill(0), nFig = new Array(n).fill(0);
  const colocar = (f, it) => {
    let k = 0;
    for (let j = 1; j < n; j++)
      if (colW * sumAr[j] + MCOL_GAP * nFig[j] < colW * sumAr[k] + MCOL_GAP * nFig[k]) k = j;
    cols[k].appendChild(f);
    sumAr[k] += it ? invAr(it) : 3 / 4; nFig[k]++;
  };
  for (const it of S.items) {
    const f = porId.get(String(it.id));
    if (f) { porId.delete(String(it.id)); colocar(f, it); }
  }
  for (const f of porId.values()) colocar(f, null);
  while (grid.firstChild) grid.removeChild(grid.firstChild);
  for (const c of cols) grid.appendChild(c);
  galeriaCols = {n, colW, sumAr, nFig, h: []};
  sincronizarAlturas();
}

/* Resize (debounce en wireEventos) y slider (aplicarTamThumb): sólo se
   redistribuye si cambia el NÚMERO de columnas. Con el mismo número, los
   .mcol son flex:1 1 0 y reajustan su ancho solos — ninguna tarjeta se
   mueve. */
function refluirGaleria() {
  const grid = $("#grid");
  if (!esModoColumnas(grid)) return;
  const W = grid.clientWidth || 0;
  if (!W) return;
  /* Estado perdido (la rejilla ya está en columnas pero galeriaCols es
     null): reconstruir es la única recuperación coherente. */
  if (!galeriaCols) { redistribuirGrid(grid, numColumnas(W), W); return; }
  const n = numColumnas(W);
  if (n === galeriaCols.n) {
    const colW = anchoColumna(W, n);
    if (Math.abs(colW - galeriaCols.colW) > 0.5) { galeriaCols.colW = colW; sincronizarAlturas(); }
    return;
  }
  redistribuirGrid(grid, n, W);
}

/* «Cargar más» en modo columnas: append puro a la columna más corta.
   Las columnas existentes no se tocan (sus nodos DOM quedan intactos),
   así que las tarjetas visibles no se mueven. Devuelve false si no hay
   ancho medible o el estado no cuadra (el llamante cae al bloque clásico). */
function anadirALasColumnas(grid, nuevos) {
  const W = grid.clientWidth || 0;
  if (!W) return false;
  if (!galeriaCols || galeriaCols.n !== numColumnas(W)) redistribuirGrid(grid, numColumnas(W), W);
  const cols = $$(":scope > .mcol", grid);
  if (!galeriaCols || cols.length !== galeriaCols.n) return false;
  for (const it of nuevos) {
    let k = 0;
    for (let j = 1; j < galeriaCols.h.length; j++) if (galeriaCols.h[j] < galeriaCols.h[k]) k = j;
    cols[k].insertAdjacentHTML("beforeend", figFoto(it));
    galeriaCols.sumAr[k] += invAr(it); galeriaCols.nFig[k]++;
    galeriaCols.h[k] += galeriaCols.colW * invAr(it) + MCOL_GAP;
  }
  observarThumbs(grid, grid.parentElement);
  return true;
}

/* Modo clásico (ancho desconocido o ≤1 columna): cada lote en su propio
   bloque .masonry independiente. Las columnas CSS se rebalancean dentro
   de cada bloque, pero los bloques son independientes entre sí — agregar
   no mueve las tarjetas existentes (medido dic 2026 con 520 ítems
   sintéticos: un único bloque movía 160 de 240 tarjetas; con bloques, 0
   se mueven y los nuevos continúan debajo). */
function anadirBloqueLote(grid, items) {
  const sec = grid.parentElement;
  const lote = document.createElement("div");
  lote.className = "masonry";
  lote.innerHTML = items.map(figFoto).join("");
  const lotes = $$(":scope > .masonry", sec);
  (lotes.length ? lotes[lotes.length - 1] : grid).after(lote);
  observarThumbs(lote, sec);
}

async function renderGaleria(vigente = () => S.vista === "galeria") {
  const r = await safe("listar", Object.assign({}, S.filtros, {limite: 240, offset: 0}));
  if (!vigente()) return;
  if (!r) { $("#v-galeria").innerHTML = vacio("alert", "No se pudo listar"); return; }
  S.items = r.items; S.total = r.total;
  galeriaLista = true;
  galeriaCols = null;   /* el render reconstruye el estado de columnas */
  // Barra superior reducida (acuerdo dic 2026): solo Favoritas, Vídeos,
  // Imágenes, orden y Seleccionar. Categorías y etiquetas viven en el
  // recuadro lateral (renderRight) para no saturar la galería.
  const chipCtx = S.ctxNombre
    ? `<span class="chip on" style="cursor:default">${esc(S.ctxNombre)}<button class="chip-x" data-accion="fil-limpiar-ctx" aria-label="Quitar filtro">${ic("x")}</button></span>` : "";
  // dropdown propio con el tema: el <select> nativo abría un popup blanco
  // que desentonaba con los temas oscuros (queja del usuario dic 2026)
  const ORDENES = [["recientes", "Recientes"], ["anadidos", "Añadidos"],
                   ["nombre", "Nombre"], ["antiguas", "Antiguas"]];
  const ordenTxt = (ORDENES.find(([v]) => v === S.filtros.orden) || ORDENES[0])[1];
  const ordenSel = `<span class="dd"><button class="chip dd-btn" data-accion="dd-orden" aria-haspopup="listbox" aria-expanded="false">${esc(ordenTxt)} ${ic("chev")}</button>` +
    `<div class="dd-menu" role="listbox" hidden>` +
    ORDENES.map(([v, t]) => `<button class="dd-opt ${S.filtros.orden === v ? "on" : ""}" data-accion="dd-orden-sel" data-v="${v}" role="option" aria-selected="${S.filtros.orden === v}">${esc(t)}${S.filtros.orden === v ? ic("check") : ""}</button>`).join("") +
    `</div></span>`;
  $("#v-galeria").innerHTML =
    `<div class="filtros">` +
    `<button class="chip ${S.filtros.favorito ? "on" : ""}" data-accion="fil-fav">${ic("heart")} Favoritas</button>` +
    `<button class="chip ${S.filtros.video ? "on" : ""}" data-accion="fil-video">${ic("film")} Vídeos</button>` +
    `<button class="chip ${S.filtros.imagen ? "on" : ""}" data-accion="fil-imagen">${ic("image")} Imágenes</button>` +
    chipCtx + ordenSel +
    `<button class="chip ${S.modoSel ? "on" : ""}" data-accion="modo-sel" title="Modo selección">${ic("check")} Seleccionar</button>` +
    `</div>` +
    // Slider de tamaño en fila propia bajo la barra de filtros (a la derecha):
    // la barra superior queda solo para los chips acordados (dic 2026).
    (S.total > 0
      ? `<div class="galeria-tam">` +
        `<span class="gt-ic" title="Tamaño de las miniaturas">${ic("sliders")}</span>` +
        `<input type="range" class="gt-range" min="160" max="320" step="1" ` +
        `value="${S.tamThumb}" data-rol="tamRange" aria-label="Tamaño de las miniaturas">` +
        `</div>`
      : "") +
    (S.total === 0
      ? (S.filtros.q || S.filtros.categoria || S.filtros.etiqueta || S.filtros.favorito || S.filtros.video || S.filtros.imagen || S.filtros.album_id || S.filtros.persona_id || S.filtros.tema_id
          ? vacio("search", "Sin resultados", "Prueba con otros filtros o limpia la búsqueda.")
          : vacio("image", "Nada indexado todavía", "Indexa una carpeta para ver aquí tus fotos.",
              `<button class="btn" data-accion="ir-indexar">${ic("scan")} Indexar carpeta</button>`))
      /* Columnas explícitas estables (Tanda 3): si hay ancho medible y ≥2
         columnas se reparte en .mcol dentro de #grid; si no, bloque .masonry
         clásico de CSS (comportamiento anterior, sin huecos con 1 columna). */
      : (construirMasonryColumnas(S.items, anchoMedible()) ||
         `<div class="masonry" id="grid">${S.items.map(figFoto).join("")}</div>`) +
        (S.items.length < S.total
          ? `<div class="row-c"><button class="btn" data-accion="cargar-mas">Cargar más (${num(S.total - S.items.length)} restantes)</button></div>`
          : ""));
  pintaSel();
  const rng = document.querySelector('[data-rol="tamRange"]');
  if (rng) {
    rng.addEventListener("input", () => aplicarTamThumb(Number(rng.value)));
    rng.addEventListener("change", () => aplicarTamThumb(Number(rng.value), true));
  }
}

async function cargarMas() {
  if (S.vista !== "galeria" || !galeriaLista || paginaGaleria || S.items.length >= S.total) return;
  const solicitud = {};
  const turno = turnoVista, offset = S.items.length;
  paginaGaleria = solicitud;
  try {
    const r = await safe("listar", Object.assign({}, S.filtros, {limite: 240, offset}));
    if (!r || S.vista !== "galeria" || turno !== turnoVista || paginaGaleria !== solicitud) return;
    S.items = S.items.concat(r.items);
    const grid = $("#grid");
    if (grid) {
      /* Modo columnas: append puro a la columna más corta — las tarjetas
         existentes no se mueven y los lotes se encajan (sin huecos).
         Sin ancho medible o estado incoherente: bloque .masonry
         independiente (comportamiento clásico medido dic 2026). */
      const enColumnas = esModoColumnas(grid) && anadirALasColumnas(grid, r.items);
      if (!enColumnas) anadirBloqueLote(grid, r.items);
      const viejo = grid.parentElement.querySelector(".row-c");
      if (viejo) viejo.remove();
      if (S.items.length < S.total && r.items.length) {
        const resto = document.createElement("div");
        resto.className = "row-c";
        resto.innerHTML = `<button class="btn" data-accion="cargar-mas">Cargar más (${num(S.total - S.items.length)} restantes)</button>`;
        grid.parentElement.appendChild(resto);
      }
    }
  } finally {
    if (paginaGaleria === solicitud) paginaGaleria = null;
  }
}

/* ============================ VISTA: ÁLBUMES ================================ */
async function renderAlbumes() {
  const albums = await safe("albums_lista") || [];
  const tarjetas = albums.map(a =>
    `<div class="card-t glass" data-id="${a.id}">` +
    `<div class="cover" data-thumb-wrap="${a.portada_id || ""}">` +
    (a.portada_id ? `<img ${attrsThumb(a.portada_id)} alt="">` : `<span class="ph-na">${ic("folder")}</span>`) +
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

/* ============================ VISTA: TEMAS =================================
   Categoría puramente manual (dic 2026), independiente de álbumes y
   etiquetas: el usuario crea temas y asigna fotos/vídeos desde la galería
   (selección → Tema). Borrar un tema disuelve pertenencias y NUNCA toca
   los archivos (mismo principio que ALB-1). */
async function renderTemas() {
  const temas = await safe("temas_lista") || [];
  const tarjetas = temas.map(t =>
    `<div class="card-t glass" data-id="${t.id}">` +
    `<div class="cover" data-thumb-wrap="${t.portada_id || ""}">` +
    (t.portada_id ? `<img ${attrsThumb(t.portada_id)} alt="">` : `<span class="ph-na">${ic("sparkles")}</span>`) +
    `</div><div class="card-t-info"><b>${esc(t.nombre)}</b><span>${t.n} archivo${t.n === 1 ? "" : "s"}</span></div>` +
    `<div class="card-t-acc">` +
    `<button class="mini" data-accion="tema-abrir" data-id="${t.id}" title="Abrir">${ic("eye")}</button>` +
    `<button class="mini" data-accion="tema-renombrar" data-id="${t.id}" title="Renombrar">${ic("edit")}</button>` +
    `<button class="mini danger" data-accion="tema-borrar" data-id="${t.id}" title="Borrar">${ic("trash")}</button>` +
    `</div></div>`).join("");
  $("#v-temas").innerHTML =
    `<div class="greet"><div class="gtext"><h1>Temas</h1><p>Tus categorías manuales: crea un tema y añade fotos o vídeos desde la galería (selección → Tema). Los archivos nunca se mueven.</p></div>` +
    `<div class="row-der"><button class="btn pri" data-accion="tema-nuevo">${ic("plus")} Nuevo tema</button></div></div>` +
    (temas.length
      ? `<div class="grid-cards">${tarjetas}</div>`
      : vacio("sparkles", "Sin temas todavía", "Crea uno y añade archivos desde la galería: selecciónalos y pulsa «Tema».",
          `<button class="btn pri" data-accion="tema-nuevo">${ic("plus")} Nuevo tema</button>`));
}

/* ============================ VISTA: ETIQUETAS ==============================
   Rediseño (acuerdo dic 2026): acciones en columna bajo el texto (sin
   solaparse con el título ni entre sí) y despliegue de los archivos de cada
   etiqueta EN ESTA PESTAÑA — ya no navega a la galería. El despliegue
   reutiliza el pipeline de miniaturas de la galería (figFoto + carga
   perezosa); shimmer y fondo animado intactos. */
async function renderEtiquetas() {
  const tags = await safe("etiquetas_lista") || [];
  const max = Math.max(1, ...tags.map(t => t.n));
  // Si la etiqueta desplegada desapareció (borrada/renombrada), contrae.
  let abierta = S.etaAbierta;
  if (abierta && !tags.some(t => t.nombre === abierta)) { abierta = S.etaAbierta = null; }
  let expItems = [], expTotal = 0, expError = false;
  S.etaIds = null;   // ids del despliegue: contexto de navegación del visor
  if (abierta) {
    const r = await safe("listar", {etiqueta: abierta, limite: S.etaLim, offset: 0});
    if (r) { expItems = r.items; expTotal = r.total; S.etaIds = expItems.map(x => x.id); }
    else expError = true;
  }
  $("#v-etiquetas").innerHTML =
    `<div class="greet"><div class="gtext"><h1>Etiquetas</h1>` +
    `<p>Etiquetas automáticas y manuales. Las manuales se conservan al volver a analizar. Pulsa una etiqueta para ver sus archivos.</p></div></div>` +
    // Acciones en columna bajo el texto (acuerdo dic 2026): sin solapes.
    `<div class="eta-acc">` +
    `<button class="btn" data-accion="ia-etiquetar" title="La IA revisa la biblioteca en segundo plano (fotos y vídeos) y propone etiquetas sugerentes para revisar; no sobrescribe las tuyas">${ic("sparkles")} Etiquetar con IA</button>` +
    `<button class="btn pri" data-accion="etiqueta-nueva">${ic("plus")} Nueva etiqueta</button></div>` +
    (tags.length
      ? `<div class="panel glass tags-panel">` + tags.map(t =>
          `<div class="tag-row ${abierta === t.nombre ? "on" : ""}" data-accion="fil-etiqueta" data-v="${esc(t.nombre)}" role="button" tabindex="0" aria-pressed="${abierta === t.nombre}" title="${esc(t.nombre)} — pulsa para desplegar sus archivos en esta pestaña">` +
          `<span class="nm" title="${esc(t.nombre)}">${esc(t.nombre)}</span>` +
          `<span class="badge-tipo ${t.tipo === "auto" ? "auto" : ""}">${t.tipo === "auto" ? "IA" : "tuya"}</span>` +
          `<span class="bar"><i style="width:${Math.round(100 * t.n / max)}%"></i></span>` +
          `<span class="ct">${t.n}</span></div>`).join("") + `</div>`
      : vacio("tag", "Sin etiquetas", "Indexa con etiquetas de IA o añade las tuyas desde la galería.")) +
    (abierta
      ? `<div class="sec-head eta-exp"><h2>«${esc(abierta)}»</h2>` +
        `<span class="mu">${expError ? "No se pudieron listar los archivos." : `${num(expTotal)} archivo${expTotal === 1 ? "" : "s"}${expTotal > expItems.length ? ` · mostrando ${num(expItems.length)}` : ""}`}</span>` +
        `<button class="chip" data-accion="eta-cerrar" title="Cerrar el despliegue">${ic("x")} Cerrar</button></div>` +
        (expError ? ""
          : expItems.length
            ? `<div class="masonry">${expItems.map(figFoto).join("")}</div>` +
              (expTotal > expItems.length
                ? `<div class="row-c"><button class="btn sm" data-accion="eta-mas" title="Cargar los siguientes archivos de esta etiqueta en la pestaña">${ic("eye")} Ver más (${num(expTotal - expItems.length)} restantes)</button></div>`
                : "")
            : vacio("image", "Sin archivos con esta etiqueta", "Los archivos que lleven esta etiqueta aparecerán aquí al desplegarla."))
      : "");
}

/* ============================ VISTA: PERSONAS =============================== */
async function renderPersonas() {
  const personas = await safe("personas_lista") || [];
  /* poda la selección a tarjetas que siguen existiendo (tras fusiones/borrados) */
  const vivos = new Set(personas.map(p => p.id));
  S.persSel = new Set(Array.from(S.persSel).filter(id => vivos.has(id)));
  /* selección múltiple (dic 2026): pulsar una tarjeta la marca, mismo patrón
     que las fotos de la galería; los mini-botones mandan (delegación closest) */
  const tarjetas = personas.map(p => {
    const sel = S.persSel.has(p.id) ? " sel" : "";
    return `<div class="card-t glass${sel}" data-accion="pers-sel" data-id="${p.id}" title="Pulsa para seleccionarla: fusiona varias tarjetas en una identidad o márcalas «no son personas»">` +
    `<div class="cover"><span class="cbx">${ic("check")}</span>${p.portada_id ? `<img ${attrsThumb(p.portada_id)} alt="">` : `<span class="ph-na">${ic("user")}</span>`}</div>` +
    `<div class="card-t-info"><b>${esc(p.nombre)}</b><span>${p.n} rostro${p.n === 1 ? "" : "s"}${p.anonyma ? " · sin nombre" : ""}</span></div>` +
    `<div class="card-t-acc">` +
    `<button class="mini" data-accion="persona-fotos" data-id="${p.id}" title="Ver sus fotos">${ic("eye")}</button>` +
    `<button class="mini" data-accion="persona-fusionar" data-id="${p.id}" data-n="${esc(p.nombre)}" title="Fusionar con otra persona (el mismo individuo en varias tarjetas)">${ic("people")}</button>` +
    `<button class="mini" data-accion="persona-renombrar" data-id="${p.id}" data-n="${esc(p.nombre)}" title="Renombrar">${ic("edit")}</button>` +
    `<button class="mini danger" data-accion="persona-borrar" data-id="${p.id}" data-n="${esc(p.nombre)}" title="Eliminar">${ic("trash")}</button>` +
    `</div></div>`;
  }).join("");
  $("#v-personas").innerHTML =
    `<div class="greet"><div class="gtext"><h1>Personas</h1>` +
    `<p>Agrupa rostros detectados, asígnales un nombre y corrige con «No pertenece». Pulsa varias tarjetas para fusionarlas o marcarlas «no son personas».</p></div>` +
    `<div class="row-der">` +
    /* «Deshacer» siempre visible en esta vista: la barra de selección
       desaparece al limpiar la selección y la última fusión/rechazo debe
       seguir siendo reversible desde aquí. */
    `<button class="btn" data-accion="deshacer" title="Deshacer la última corrección (fusión, «no son personas», etiqueta…)">` +
    `${ic("undo")} Deshacer</button>` +
    `<button class="btn" data-accion="agrupar-rostros">${ic("people")} Agrupar rostros detectados</button>` +
    `<button class="btn pri" data-accion="persona-nueva">${ic("plus")} Nueva persona</button></div></div>` +
    (personas.length
      ? `<div class="grid-cards">${tarjetas}</div>`
      : vacio("people", "Sin personas todavía",
          "Indexa fotos con rostros y pulsa «Agrupar rostros detectados», o asigna desde la galería."));
  pintaSelPers();
}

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
  if (!m.video) return cal;
  return `Vídeo${m.duracion ? " · " + fmtDur(m.duracion) : ""}` +
         (m.ancho && m.alto ? ` · ${m.ancho}×${m.alto}` : "") + ` · ${cal}`;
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
function cargarMasDups() {
  if (S.vista !== "duplicados") return;
  const grupos = ((S.dups || {}).grupos) || [];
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
  const idsGrupo = (g.miembros || []).map(m => m.file_id);
  const miembros = g.miembros.map(m =>
    `<figure class="dup-m ${m.mejor ? "mejor" : ""}">` +
    `<div class="cover" data-accion="dup-ver" data-id="${m.file_id}" data-ids="${idsGrupo.join(",")}" title="Ver en grande — las flechas recorren solo este grupo">${ic("eye")}` +
    `${m.video ? `<span class="dup-vid">${ic("film")}${fmtDur(m.duracion)}</span>` : ""}` +
    `<img ${attrsThumb(m.file_id)} alt=""></div>` +
    `<figcaption><b>${esc(m.nombre)}</b><span>${infoDup(m)}</span></figcaption>` +
    `<div class="dup-btns">` +
    (m.mejor ? `<span class="mini on" title="La mejor copia según su puntuación de calidad">${ic("check")} Mejor</span>` : "") +
    `<button class="mini" data-accion="dups-miembro-conservar" data-id="${m.file_id}" title="Este archivo NO es duplicado (la IA se equivocó): queda marcado «conservar» y no volverá a agruparse ni a señalarse para borrar, ni tras re-escanear. Reevaluable en «Excepciones conservadas».">${ic("shield")} Conservar</button>` +
    (m.mejor ? "" : `<button class="mini danger" data-accion="dups-miembro" data-id="${m.file_id}" data-n="${esc(m.nombre)}" title="Enviar solo este archivo a la papelera (recuperable 30 días)">${ic("trash")} Papelera</button>`) +
    `</div></figure>`).join("");
  const resto = g.miembros.filter(m => !m.mejor).map(m => m.file_id);
  return `<div class="card glass dup-card"><div class="dup-grid">${miembros}</div>` +
    (resto.length
      ? `<div class="row-der"><button class="btn danger sm" data-accion="dups-grupo" data-ids="${resto.join(",")}" title="Envía a la papelera las copias no mejores de este grupo (recuperables 30 días); la mejor copia se conserva.">${ic("trash")} Papelar el resto (${resto.length})</button></div>`
      : "") +
    `</div>`;
}

async function renderDuplicados(vigente = () => S.vista === "duplicados") {
  const d = await safe("duplicados");
  if (!vigente()) return;
  const ex = await safe("dups_excepciones");
  if (!vigente()) return;
  S.dups = d;
  const grupos = (d && d.grupos) || [];
  const excepciones = (ex && ex.excepciones) || [];
  S.dupsPag = DUPS_PAGINA;
  soltarDups();
  // todos los «no mejores» de todos los grupos: para el botón global de papelera
  const todosResto = grupos.flatMap(g => (g.miembros || []).filter(m => !m.mejor).map(m => m.file_id));
  const fuente = d && d.fuente === "manifest" ? "última indexación" : "análisis bajo demanda";
  const restantes = grupos.length - Math.min(S.dupsPag, grupos.length);
  $("#v-duplicados").innerHTML =
    `<div class="greet"><div class="gtext"><h1>Duplicados</h1>` +
    `<p>${grupos.length ? `${grupos.length} grupo${grupos.length === 1 ? "" : "s"} · fuente: ${fuente}. La mejor copia está marcada por su puntuación de calidad.` : "Mismo momento, distintos archivos: hash perceptual + similitud semántica, 100 % local."}</p></div>` +
    (grupos.length
      ? `<div class="row-der"><button class="btn danger" data-accion="dups-todos" data-ids="${todosResto.join(",")}" title="Envía a la papelera todos los duplicados no mejores de todos los grupos (recuperables 30 días). La mejor copia de cada grupo se conserva.">${ic("trash")} Papelera todos (${todosResto.length})</button></div>`
      : `<div class="row-der"><button class="btn pri" data-accion="dups-analizar">${ic("search")} Analizar ahora</button></div>`) +
    `</div>` +
    (grupos.length
      ? `<div id="dupsLista">` + grupos.slice(0, S.dupsPag).map(pintaGrupoDup).join("") + `</div>` +
        (restantes > 0
          ? `<div class="dups-mas"><button class="btn sm" data-accion="dups-mas">Cargar más (${restantes} grupo${restantes === 1 ? "" : "s"} restantes)</button></div>`
          : "")
      : vacio("copy", "Sin duplicados detectados",
          excepciones.length
            ? `Los duplicados detectados ya fueron revisados: hay ${excepciones.length} archivo${excepciones.length === 1 ? "" : "s"} conservado${excepciones.length === 1 ? "" : "s"} abajo. Reevalúalos si quieres volver a verlos.`
            : "Ejecuta un indexado o pulsa «Analizar ahora» para buscar fotos redundantes en todo el catálogo.")) +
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
}

/* ============================ VISTA: PAPELERA =============================== */
async function renderPapelera() {
  const r = await safe("listar", {papelera: true, limite: 500});
  const items = r ? r.items : [];
  $("#v-papelera").innerHTML =
    `<div class="greet"><div class="gtext"><h1>Papelera</h1>` +
    `<p>Retención de 30 días. Mientras un archivo esté aquí, su original en disco no se toca; «Borrar» o vaciarla lo eliminan <b>permanentemente</b> (con confirmación).</p></div>` +
    (items.length ? `<div class="row-der"><button class="btn danger" data-accion="papelera-vaciar">${ic("trash")} Vaciar papelera</button></div>` : "") +
    `</div>` +
    (items.length
      ? `<div class="panel glass">${items.map(it => {
          const dias = Math.max(0, Math.ceil((30 * 86400 - (Date.now() / 1000 - (it.trash_at || 0))) / 86400));
          return `<div class="dup-row">` +
            `<span class="thumbs"><img ${attrsThumb(it.id)} alt=""></span>` +
            `<span class="meta"><b>${esc(it.nombre)}</b><span>en la papelera desde ${fecha(it.trash_at)} · ${dias} día${dias === 1 ? "" : "s"} de retención</span></span>` +
            `<span class="dup-btns"><button class="mini" data-accion="papelera-restaurar" data-id="${it.id}" data-n="${esc(it.nombre)}" title="Devolver la foto al catálogo (reversible)">${ic("undo")} Restaurar</button>` +
            `<button class="mini danger" data-accion="papelera-borrar" data-id="${it.id}" data-n="${esc(it.nombre)}" title="Borrar este archivo permanentemente del disco (irreversible)">${ic("trash")} Borrar</button></span>` +
            `</div>`;
        }).join("")}</div>` +
        `<div class="trash-note card glass" style="margin-top:14px">${ic("info")}<span>Vaciar la papelera borra los originales de tu disco de forma <b>permanente</b> (doble confirmación). «Restaurar» sigue siendo reversible; «Borrar» elimina un archivo concreto del disco, también irreversible.</span></div>`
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
  ["aurora", "Aurora", "Luces pastel, cristal esmerilado y acentos lilas."],
  ["vaporwave", "Vaporwave", "Neón retro: rosa/cian sobre índigo, glow fantasma, scanlines."],
  ["neu", "Neumorphism", "Monocromo suave con relieve; acento índigo; peso ligero."],
  ["hneu", "Horror Neo", "Negro profundo, rojo sangre solo en impacto, tipografía gótica."],
];
async function renderAjustes() {
  const e = S.estado || {};
  const aj = e.ajustes || {};
  const mod = e.modelos || {};
  /* tamaño del caché de vídeos (Fase 4.4); si el backend no lo expone, "—" */
  let tamVideo = "—";
  try {
    const r = await api("video_tamano_cache");
    if (r && r.ok) tamVideo = bytes(r.bytes || 0);
  } catch (_) {}
  $("#v-ajustes").innerHTML =
    `<div class="greet"><div class="gtext"><h1>Ajustes</h1><p>Apariencia, catálogo y privacidad. Todo se guarda en este equipo.</p></div></div>` +
    `<div class="sec-head"><h2>Apariencia</h2><span class="mu">Cuatro temas en claro y oscuro</span></div>` +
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
    `<div><span>Contenido</span><b>${num(e.fotos || 0)} fotos · ${num(e.videos || 0)} vídeos · ${num(e.papelera || 0)} en papelera</b></div>` +
    `<div class="row-der" style="grid-column:1/-1;gap:8px">` +
    `<button class="btn sm" data-accion="ajuste-catalogo">${ic("db")} Cambiar catálogo…</button>` +
    `<button class="btn sm" data-accion="mostrar-ruta" data-r="${esc(e.catalogo || "")}">${ic("external")} Mostrar</button>` +
    `</div></div>` +
    `<div class="sec-head"><h2>Vídeo</h2></div>` +
    `<div class="panel glass kv">` +
    `<div><span>Caché de vídeos</span><b class="mono">${esc(tamVideo)}</b></div>` +
    `<div><span>Transcodificación</span><b>A demanda (HLS + MP4); los originales no se tocan</b></div>` +
    `<div class="row-der" style="grid-column:1/-1;gap:8px">` +
    `<button class="btn sm danger" data-accion="vid-cache-limpiar">Limpiar caché de vídeo</button>` +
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
    `<div class="how-row">${ic("shield")}<span><b>Originales a salvo</b>: la app nunca mueve ni renombra tus archivos; la papelera los retira del catálogo 30 días (reversible) y solo vaciarla o borrarlos individualmente —con confirmación explícita— los elimina del disco.</span></div>` +
    `<div class="how-row">${ic("info")}<span><b>Licencias</b>: buffalo_l (investigación/no comercial), SigLIP 2 y OpenCLIP (sus licencias), Oxford-IIIT Pets CC BY-SA 4.0.</span></div>` +
    `</div>` +
    `<p class="mu nota-mini" style="margin:16px 4px">VisionAI Studio 3 · Tema actual: ${esc(TEMAS_INFO.find(t => t[0] === S.tema)?.[1] || S.tema)}.</p>`;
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
    const f = S.facetas || {categorias: [], etiquetas: []};
    const ets = (f.etiquetas || []).slice(0, 40);
    cr.innerHTML =
      // Recuadro de etiquetas (acuerdo dic 2026): filtro lateral de la galería.
      // Clic filtra; clic de nuevo sobre la activa la quita (toggle en el
      // handler fil-etiqueta). Shimmer y fondo animado intactos.
      `<div class="card glass"><h3>Etiquetas</h3>` +
      (ets.length ? `<div class="chips r-tags">` +
        ets.map(t => `<button class="chip ${S.filtros.etiqueta === t.nombre ? "on" : ""}" data-accion="fil-etiqueta" data-v="${esc(t.nombre)}" title="Filtrar la galería por «${esc(t.nombre)}» — clic de nuevo para quitar">${esc(t.nombre)} <b>${t.n}</b></button>`).join("") +
        `</div>`
        : `<p class="mu">Se rellenan al indexar con etiquetas de IA o al etiquetar a mano.</p>`) + `</div>` +
      `<div class="card glass"><h3>Categorías</h3>` +
      (f.categorias.length ? f.categorias.slice(0, 8).map(c =>
        `<div class="tag-row ${S.filtros.categoria === c.nombre ? "on" : ""}" data-accion="fil-cat" data-v="${esc(c.nombre)}" role="button" tabindex="0" title="Filtrar por «${esc(c.nombre)}»"><span class="nm">${esc(c.nombre)}</span><span class="bar"><i style="width:${Math.round(100 * c.n / f.categorias[0].n)}%"></i></span><span class="ct">${c.n}</span></div>`).join("")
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
      `<div class="how-row">${ic("info")}<span>Mientras un archivo esté en la papelera, su original sigue intacto en el disco. Vaciarla o usar «Borrar» lo elimina <b>permanentemente</b>, con confirmación explícita.</span></div></div>`;
  } else if (v === "personas") {
    cr.innerHTML =
      `<div class="card glass"><h3>Cómo funciona</h3>` +
      `<div class="how-row">${ic("people")}<span><b>Agrupar</b>: clusters anónimos de rostros detectados.</span></div>` +
      `<div class="how-row">${ic("user")}<span><b>Asignar</b>: selecciona fotos en la galería → «Rostros → persona».</span></div>` +
      `<div class="how-row">${ic("x")}<span><b>No pertenece</b>: el rechazo se conserva al volver a analizar y puede deshacerse.</span></div></div>`;
  } else {
    cr.innerHTML = `<div class="card glass"><h3>VisionAI Studio 3</h3><p class="mu">Organización local de fotos con IA. Tus archivos son tuyos: la app nunca los mueve ni los borra sin que tú lo digas.</p></div>`;
  }
}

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

async function abrirVisor(id, navIds = null) {
  const turno = ++renderVisor;
  detenerVideo();
  const d = await safe("detalle", id);
  if (!d || turno !== renderVisor) return;
  const sugerencias = API() && typeof API().sugerencias_biblioteca === "function"
    ? await safe("sugerencias_biblioteca", id) : null;
  if (turno !== renderVisor) return;
  S.visorId = id; S.visorDatos = d;
  S.navIds = (navIds && navIds.length) ? navIds.slice() : null;
  const navLista = (S.navIds && S.navIds.length) ? S.navIds : S.items.map(x => x.id);
  const navIdx = navLista.indexOf(id);
  const disAnt = navIdx > 0 ? "" : " disabled";
  const disSig = (navIdx >= 0 && navIdx < navLista.length - 1) ? "" : " disabled";
  const it = d.item;
  const revisables = sugerencias && sugerencias.vigentes ? (sugerencias.sugerencias || []) : [];
  const sugerenciasHtml = revisables.map(s =>
    `<div class="how-row"><span>${esc(s.nombre)} · similitud ${Number(s.similitud).toFixed(3)}</span>` +
    (s.aceptada ? `<span>Aceptada</span>` : `<button class="mini" data-accion="visor-aceptar-sugerencia" data-id="${id}" data-v="${esc(s.nombre)}">Aceptar</button>`) + `</div>`).join("");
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
  const fmtTs = ms => (ms == null || ms < 0) ? "" :
    `${Math.floor(ms / 60000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}`;
  const caras = (d.caras || []).map(c => {
    const t = fmtTs(c.time_ms);
    const inner = `${ic("user")} ${esc(c.persona || "sin asignar")}` +
      `${c.state === "rejected" ? " · rechazado" : ""}${t ? ` · ${t}` : ""}`;
    /* Persona asignada (no rechazada): botón que lleva a la galería con el
       resto de sus archivos (acuerdo dic 2026). Solo filtra la vista: los
       enlaces aceptados/rechazados no se tocan. */
    const nav = (c.persona_id != null && c.state !== "rejected")
      ? `<button type="button" class="chip-t" data-accion="visor-persona" data-id="${c.persona_id}" data-v="${esc(c.persona || "")}" title="Ver en la galería los archivos de ${esc(c.persona || "esta persona")}">${ic("people")} ${esc(c.persona || "Persona")}</button>`
      : "";
    /* rostros de vídeo: botón accesible que salta al fotograma detectado */
    if (it.video && c.time_ms != null && c.time_ms >= 0) {
      const ir = `<button type="button" class="chip-t" data-accion="cara-ir" data-t="${c.time_ms}" title="Ir a ${t} del vídeo">${inner}</button>`;
      return nav ? `${ir} ${nav}` : ir;
    }
    return nav || `<span class="chip-t">${inner}</span>`;
  }).join(" ");
  const similar = (d.similar || []).map(s =>
    `<button class="sim-t" data-accion="visor-similar" data-id="${s.id}" title="${esc(s.nombre)}"><img ${attrsThumb(s.id)} alt=""></button>`).join("");
  /* Etiquetado manual en el visor (fotos Y vídeos): reutiliza api.etiquetar,
     la misma cola deshacible («tag_batch») que la barra de selección. Las
     etiquetas automáticas (kind «auto») se muestran pero no se quitan aquí:
     las gestiona la IA, y las manuales sobreviven al rescan igual que antes. */
  const etiquetasVista = it.etiquetas || [];
  const etiquetasHtml =
    `<div class="visor-sec"><h3>${ic("tag")} Etiquetas</h3>` +
    (etiquetasVista.length
      ? `<div class="chips">${etiquetasVista.map(t =>
          `<span class="chip-t">${esc(t.nombre)}` +
          (t.tipo === "manual"
            ? `<button class="chip-x" data-accion="visor-tag-quitar" data-v="${esc(t.nombre)}" title="Quitar etiqueta (deshacible)" aria-label="Quitar etiqueta ${esc(t.nombre)}">${ic("x")}</button>`
            : `<span class="mu" title="Etiqueta automática de la IA">&nbsp;· IA</span>`) +
          `</span>`).join("")}</div>`
      : `<p class="mu">Sin etiquetas todavía: añade las tuyas o pulsa «Etiquetar con IA» en la vista Etiquetas.</p>`) +
    `<div class="row-der" style="margin-top:8px"><button class="btn sm" data-accion="visor-tag-add">${ic("plus")} Añadir etiqueta</button></div>` +
    `</div>`;
  /* Reproducción: <video> nativo con audio real. La compatibilidad la decide
     el backend por el códec REAL (ffprobe): si el archivo no es nativo se
     transcodifica a H.264/AAC bajo demanda (video_preparar) y se sirve desde
     el caché loopback. Sin puentes JPEG ni reproductores externos. */
  let medioVisor;
  if (it.video) {
    /* Poster real mientras llega el metadata: sin play el <video> no
       decodifica nada; d.grande es el primer fotograma (cv2) de detalle().
       .vp-prep muestra el progreso de la transcodificación cuando aplica. */
    medioVisor =
      `<div class="vp" id="vp">` +
      `<video class="vp-video" ${d.grande ? `poster="${d.grande}"` : ""} preload="metadata" playsinline></video>` +
      `<div class="vp-prep" hidden><p class="vp-prep-t"></p><div class="vp-prep-bar"><i></i></div></div>` +
      `<div class="vp-error" role="alert" hidden></div>` +
      `<div class="vp-buf" role="status" hidden><span class="vp-buf-spin"></span> Almacenando…</div>` +
      `<button class="vp-big" data-vp="toggle" aria-label="Reproducir">${ic("play")}</button>` +
      vpBarraHtml() + `</div>`;
  } else {
    medioVisor = d.grande ? `<img src="${d.grande}" alt="${esc(it.nombre)}">`
                          : `<span class="ph-na big">${ic(it.video ? "film" : "image")}</span>`;
  }
  const visor = $("#visor");
  soltarThumbs(visor);
  visor.innerHTML =
    `<div class="visor-panel glass">` +
    `<div class="visor-img">${medioVisor}` +
    `<button class="visor-nav icon-btn anterior" data-accion="visor-ant" aria-label="Anterior" title="Anterior (←)"${disAnt}>${ic("chevl")}</button>` +
    `<button class="visor-nav icon-btn siguiente" data-accion="visor-sig" aria-label="Siguiente" title="Siguiente (→)"${disSig}>${ic("chevr")}</button>` +
    `<button class="visor-x icon-btn" data-accion="visor-cerrar" aria-label="Cerrar">${ic("x")}</button>` +
    (navLista.length > 1
      ? `<span class="visor-contador" title="Posición dentro del contexto de navegación abierto">${Math.max(navIdx, 0) + 1} / ${navLista.length}</span>`
      : "") +
    `</div>` +
    `<div class="visor-info">` +
    `<h2>${esc(it.nombre)}</h2>` +
    `<div class="kv visor-kv">` +
    `<div><span>Fecha</span><b>${fecha(it.mtime)}</b></div>` +
    `<div><span>Dimensiones</span><b>${it.ancho && it.alto ? it.ancho + " × " + it.alto : "—"}</b></div>` +
    `<div><span>Tamaño</span><b>${bytes(d.tamano_bytes)}</b></div>` +
    `<div><span>Tipo</span><b>${it.video ? "Vídeo" : "Imagen"}</b></div>` +
    `</div>` +
    `<p class="mono ruta" title="${esc(it.ruta)}">${esc(it.ruta)}</p>` +
    etiquetasHtml +
    (top3 ? `<div class="visor-sec"><h3>${ic("sparkles")} Sugerencias de la IA</h3>${top3}` +
      ((it.auto_tags || []).length ? `<div class="chips" style="margin-top:8px">${it.auto_tags.map(t => `<span class="chip-t">${esc(t)}</span>`).join("")}</div>` : "") +
      (flags.length ? `<p class="mu" style="margin-top:8px">Calidad: ${flags.join(", ")}${q.score != null ? ` · puntuación ${q.score.toFixed(2)}` : ""}</p>` : "") +
      `</div>` : "") +
    `<div class="visor-sec"><h3>${ic("sparkles")} Sugerencias de biblioteca</h3>` +
    `<p class="mu">Similitudes no calibradas: revisa cada sugerencia antes de aceptarla.</p>` +
    (sugerenciasHtml || `<p class="mu">No hay sugerencias vigentes para este archivo.</p>`) + `</div>` +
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
  if (it.video) cablegarVideo($("#visor"), id);
}
function cerrarVisor() {
  ++renderVisor;
  detenerVideo();
  const visor = $("#visor");
  soltarThumbs(visor);
  visor.classList.remove("on"); visor.innerHTML = "";
  S.visorId = null; S.visorDatos = null; S.navIds = null;
}
function visorPasar(paso) {
  const lista = (S.navIds && S.navIds.length) ? S.navIds : S.items.map(x => x.id);
  const idx = lista.indexOf(S.visorId);
  if (idx < 0) return;
  const nx = lista[idx + paso];
  if (nx != null) abrirVisor(nx, S.navIds);
}

/* ============================ SELECCIÓN Y ACCIONES ========================== */
let sesionVideo = null;
function detenerVideo() {
  const sesion = sesionVideo;
  if (!sesion) return;
  sesion.activa = false;
  clearTimeout(sesion.timerPrep);
  clearTimeout(sesion.timerHls);
  /* Fase 4.4: cancelar el trabajo del backend (ffmpeg) para que no quede
     un proceso huérfano consumiendo CPU/disco al cerrar el visor o navegar */
  if (sesion.id != null) {
    try { api("video_cancelar", sesion.id).catch(() => {}); } catch (_) {}
  }
  if (sesion.hls) {
    try { sesion.hls.destroy(); } catch (_) {}
    sesion.hls = null;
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
function cablegarVideo(root, id) {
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
  const s = sesionVideo = {activa: true, video, id, duracion: 0, intentando: false,
    ciclos: 0, timerPrep: null, timerHls: null, sondeos: 0, falloNativo: false,
    quierePlay: false, reanudar: false, posicion: 0, hls: null, hlsIntentado: false};
  const vigente = () => s.activa && sesionVideo === s;
  const fmt = ms => ms == null || !isFinite(ms) ? '–:––'
    : `${Math.floor(ms / 60000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, '0')}`;
  const pintar = () => {
    if (!vigente()) return;
    const playing = !video.paused && !video.ended;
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
  const pedirSrc = (forzar) => {
    api("video_src", id, !!forzar).then(r => {
      if (!vigente()) return;
      if (r && r.ok && r.src) {
        video.src = r.src;
        video.load();
        return;
      }
      if (r && r.transcodificar && !s.intentando && s.ciclos < 2) { iniciarHls(); return; }
      mostrarError((r && r.mensaje) || "No se pudo cargar el vídeo.");
    }).catch(e => mostrarError(String((e && e.message) || e)));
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
  /* HLS local (Fase 4.3): el backend genera segmentos con ffmpeg y hls.js
     (empaquetado en vendor/, cero red) los adjunta al <video>. Arranque en
     ~1-3 s en vez de esperar la transcodificación completa. Si el reproductor
     no está disponible o hay error fatal, respaldo a la transcodificación MP4
     (preparar). Un intento por sesión (hlsIntentado): sin bucles. */
  const conectarHls = (src) => {
    if (!vigente()) return;
    const H = window.Hls;
    if (!H || typeof H.isSupported !== "function" || !H.isSupported()) {
      s.intentando = false;  // preparar() comprobaría intentando y no haría nada
      preparar();
      return;
    }
    s.intentando = true;
    const hls = new H({});
    s.hls = hls;
    hls.on(H.Events.ERROR, (_e, data) => {
      if (!data || !data.fatal || !vigente()) return;
      try { hls.destroy(); } catch (_) {}
      s.hls = null;
      s.intentando = false;
      preparar();  // respaldo: transcodificación MP4
    });
    hls.on(H.Events.MANIFEST_PARSED, () => {
      if (!vigente()) return;
      s.intentando = false;
      if (prep) prep.hidden = true;
      if (vel) video.playbackRate = Number(vel.value) || 1;
      if (s.quierePlay || s.reanudar) {
        const reanudar = s.reanudar;
        s.quierePlay = s.reanudar = false;
        if (reanudar && s.posicion > 0) {
          try { video.currentTime = s.posicion; } catch (_) {}
        }
        const p = video.play();
        if (p && p.catch) p.catch(() => {});
      }
    });
    hls.loadSource(src);
    hls.attachMedia(video);
  };
  const iniciarHls = () => {
    if (!vigente()) return;
    if (s.intentando) { preparar(); return; }
    if (s.hlsIntentado) { preparar(); return; }  // ya se intentó: directo a MP4
    s.hlsIntentado = true;
    s.intentando = true;
    mostrarPrep("Preparando el vídeo…", 0);
    const conectar = () => {
      api("video_hls_url", id).then(u => {
        if (!vigente()) return;
        if (u && u.ok && u.src) { conectarHls(u.src); return; }
        s.intentando = false;
        preparar();
      }).catch(() => { if (vigente()) { s.intentando = false; preparar(); } });
    };
    const sondearHls = () => {
      if (!vigente()) return;
      if (++s.sondeos > 750) {  // mismo techo que el sondeo MP4: sin bucle infinito
        s.intentando = false;
        mostrarError("El vídeo está tardando demasiado en prepararse. "
          + "Puedes usar «Abrir» para reproducirlo externamente.");
        return;
      }
      api("video_hls_estado", id).then(r => {
        if (!vigente()) return;
        if (r && (r.estado === "streaming" || r.estado === "listo")) { conectar(); return; }
        if (r && r.estado === "error") { s.intentando = false; preparar(); return; }
        const pct = r && r.progreso != null ? r.progreso : null;
        mostrarPrep(pct != null ? `Preparando el vídeo… ${pct}%` : "Preparando el vídeo…", pct);
        s.timerHls = setTimeout(sondearHls, 600);
      }).catch(() => { if (vigente()) s.timerHls = setTimeout(sondearHls, 1200); });
    };
    api("video_hls_preparar", id).then(r => {
      if (!vigente()) return;
      if (!r || r.ok === false) { s.intentando = false; preparar(); return; }
      if (r.estado === "streaming" || r.estado === "listo") { conectar(); return; }
      if (r.estado === "error") { s.intentando = false; preparar(); return; }
      sondearHls();
    }).catch(() => { if (vigente()) { s.intentando = false; preparar(); } });
  };
  video.addEventListener('loadedmetadata', () => {
    if (!vigente()) return;
    s.duracion = (video.duration || 0) * 1000;
    tiempo.textContent = `0:00 / ${fmt(s.duracion || null)}`;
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
  video.addEventListener('timeupdate', () => {
    if (!vigente() || seek.dataset.drag) return;
    tiempo.textContent = `${fmt(video.currentTime * 1000)} / ${fmt(s.duracion || null)}`;
    if (s.duracion) seek.value = String(Math.round(1000 * video.currentTime * 1000 / s.duracion));
  });
  video.addEventListener('play', pintar);
  video.addEventListener('pause', pintar);
  video.addEventListener('ended', pintar);
  /* errores del elemento: 2 = red (la conversión NO lo arregla: el mismo
     servidor serviría la caché), 3 = decodificador, 4 = formato no
     reproducible (estos dos sí: transcodificar si aún no se intentó; si ya
     se intentó, error honesto). El abortado (1) es propio de liberar el src. */
  video.addEventListener('error', () => {
    const code = video.error && video.error.code;
    if (code === 2) {
      mostrarError("No se pudo acceder al vídeo (se cortó la conexión local). "
        + "Vuelve a abrirlo para reintentar.");
      return;
    }
    if (code !== 3 && code !== 4) return;
    if (!s.intentando && s.ciclos < 2) {
      /* fallo nativo (incluido el intento «probar_nativo» de HEVC): HLS
         primero (arranque ~1-3 s, Fase 4.3) con respaldo a la transcodificación
         MP4 si no estuviera disponible. Se conservan posición/intención y
         falloNativo para que, si HLS también falla, el respaldo sirva la
         versión transcodificada. El navegador acaba de votar con este error */
      s.falloNativo = true;
      s.posicion = video.currentTime || 0;
      s.reanudar = !video.paused;
      iniciarHls();
      return;
    }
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
      const p = video.play();
      if (p && p.catch) p.catch(e => {
        /* play() rechazado por códec no soportado: misma vía que el evento
           error → forzar la conversión */
        if (e && e.name === "NotSupportedError" && !s.intentando && s.ciclos < 2) {
          s.falloNativo = true;
          s.posicion = video.currentTime || 0;
          s.reanudar = true;
          preparar();
        }
      });
    } else video.pause();
  };
  vp._nativoToggle = alternar;
  vp._nativoMute = () => { S.muteado = !S.muteado; video.muted = S.muteado; pintar(); };
  vp._nativoSeek = ms => { if (vigente() && s.duracion) video.currentTime = ms / 1000; };
  /* salto ±segundos (Fase 4.4, teclas J/L); las flechas siguen navegando */
  vp._nativoSaltar = seg => {
    if (!vigente() || !s.duracion) return;
    const dur = s.duracion / 1000;
    const t = Math.min(Math.max((video.currentTime || 0) + seg, 0), Math.max(dur - 0.25, 0));
    try { video.currentTime = t; } catch (_) {}
  };
  video.addEventListener('click', alternar);
  vp.addEventListener('click', e => {
    const b = e.target.closest('[data-vp]');
    if (!b) return;
    e.stopPropagation();
    if (b.dataset.vp === 'toggle') alternar();
    else if (b.dataset.vp === 'mute') { S.muteado = !S.muteado; video.muted = S.muteado; pintar(); }
    else if (b.dataset.vp === 'fs') {
      if (document.fullscreenElement) document.exitFullscreen();
      else if (vp.requestFullscreen) vp.requestFullscreen().catch(() => {});
    }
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
  seek.addEventListener('pointerdown', () => { seek.dataset.drag = '1'; });
  seek.addEventListener('pointerup', () => { delete seek.dataset.drag; });
  seek.addEventListener('pointercancel', () => { delete seek.dataset.drag; });
  seek.addEventListener('change', () => {
    if (!vigente() || !s.duracion) return;
    video.currentTime = Number(seek.value) * s.duracion / 1000000;
  });
  video.volume = S.volumen;
  video.muted = S.muteado;
  pedirSrc();
  pintar();
}

function toggleSel(id) { if (S.sel.has(id)) S.sel.delete(id); else S.sel.add(id); pintaSel(); }
function idsSel() { return Array.from(S.sel); }
function pintaSel() {
  $$(".ph").forEach(f => f.classList.toggle("sel", S.sel.has(Number(f.dataset.id))));
  const bar = $("#selbar");
  bar.hidden = S.sel.size === 0;
  $("#selN").textContent = String(S.sel.size);
  const pal = $("#selPal");
  if (pal) pal.textContent = S.sel.size === 1 ? "seleccionado" : "seleccionados";
  /* «Quitar del tema» solo con el filtro de tema activo (dic 2026) */
  const bq = $("#btnTemaQuitar");
  if (bq) bq.hidden = !(S.vista === "galeria" && S.filtros.tema_id && S.sel.size > 0);
  /* al vaciarse la selección la barra se oculta: el menú «Más» cae con ella */
  if (S.sel.size === 0) cierraMenuSel(false);
}

/* ---- menú «Más acciones» de la barra de selección ---------------------------
   Las acciones secundarias (etiquetar/quitar, álbum/tema, rostros) viven en un
   menú agrupado para que la barra compacta quepa en una sola línea. Reutiliza
   el patrón .dd/.dd-menu del dropdown de orden —el clic fuera ya lo cierra la
   delegación global— y añade lo que un menú necesita: aria-expanded, Escape
   con devolución del foco al disparador y flechas entre las opciones (las
   ocultas, como «Quitar del tema» sin filtro, se saltan). Las opciones
   conservan sus data-accion originales: manejarAccion no cambia de semántica. */
function menuSelAbierto() {
  const m = $("#selMenu");
  return !!(m && !m.hidden);
}
function abreMenuSel() {
  const m = $("#selMenu");
  if (!m) return;
  m.hidden = false;
  const t = $("#btnSelMas");
  if (t) t.setAttribute("aria-expanded", "true");
  const primero = $$(".dd-opt", m).find(b => !b.hidden);
  if (primero && primero.focus) primero.focus();
}
function cierraMenuSel(devolverFoco) {
  const m = $("#selMenu");
  if (!m || m.hidden) return;
  m.hidden = true;
  const t = $("#btnSelMas");
  if (t) { t.setAttribute("aria-expanded", "false"); if (devolverFoco && t.focus) t.focus(); }
}
function moverFocoMenuSel(tecla) {
  const m = $("#selMenu");
  if (!m) return;
  const ops = $$(".dd-opt", m).filter(b => !b.hidden);
  if (!ops.length) return;
  let i = ops.indexOf(document.activeElement);
  if (tecla === "ArrowDown") i = (i + 1) % ops.length;
  else if (tecla === "ArrowUp") i = (i - 1 + ops.length) % ops.length;
  else if (tecla === "End") i = ops.length - 1;
  else i = 0;                       /* Home (y defecto) */
  if (i < 0) i = 0;
  ops[i].focus();
}

/* Selección de tarjetas de personas (dic 2026): barra propia que solo se
   muestra en la vista Personas; las tarjetas se marcan sin re-renderizar
   (sin reflows involuntarios, que el usuario no desea) */
function pintaSelPers() {
  $$("#v-personas .card-t").forEach(c => c.classList.toggle("sel", S.persSel.has(Number(c.dataset.id))));
  const bar = $("#selbarPers");
  if (!bar) return;
  bar.hidden = !(S.vista === "personas" && S.persSel.size > 0);
  const n = $("#selNPers");
  if (n) n.textContent = String(S.persSel.size);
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
    buscar: true,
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
    buscar: true,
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

/* Añadir la selección a un tema, o crear uno nuevo aquí mismo (dic 2026).
   Espejo de accionAlbumAdd: la categoría es manual e independiente. */
async function accionTemaAdd() {
  const ids = idsSel();
  const temas = await safe("temas_lista") || [];
  const opciones = temas.map(t => ({id: t.id, label: t.nombre, sub: `${t.n} archivos`}));
  opciones.push({id: "nuevo", label: "Nuevo tema…", sub: "crear y añadir"});
  const op = await dlgLista({titulo: "Añadir a tema", texto: `<b>${ids.length} archivo${ids.length === 1 ? "" : "s"}</b> seleccionado(s).`, opciones});
  if (!op) return;
  let tid = op.id;
  if (tid === "nuevo") {
    const nombre = await dlgPrompt({titulo: "Nuevo tema", placeholder: "Nombre del tema", ok: "Crear"});
    if (!nombre) return;
    const r = await safe("tema_crear", nombre);
    if (!r) return;
    tid = r.id;
  }
  const r = await safe("tema_anadir", ids, tid);
  if (r) { toast(`${r.n} archivo(s) en el tema (${r.nuevos} nuevos).`); await refrescar(); }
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
    t.tipo === "anadir_carpeta" ? "Añadiendo carpeta…" :
    t.tipo === "analizar_biblioteca" ? "Analizando biblioteca…" :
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
      if (r.cancelado) toast(r.mensaje || "Tarea cancelada.", "alert");
      else if (t.tipo === "analizar_biblioteca") toast(`Biblioteca: ${num(r.sugeridos)} archivo(s) con sugerencias · ${num(r.rostros)} rostro(s) · ${num(r.errores)} error(es). Revisa las sugerencias en cada imagen.`, r.errores ? "alert" : "ok");
      /* alta rápida: sus propias estadísticas, nunca las del indexado */
      else if (t.tipo === "anadir_carpeta") toast(`Añadidos: ${num(r.registrados)} · Ya estaban: ${num(r.existentes)}${r.errores ? ` · ${num(r.errores)} errores` : ""}. Visibles en la galería; el análisis lo inicias cuando quieras.`);
      else if (r.total != null) toast(`Indexado: ${r.organizadas} organizadas · ${r.revision} en revisión · ${r.grupos} grupos de duplicados${r.errores ? ` · ${r.errores} errores` : ""}.`);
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
  S.thumbsBase = (S.estado && S.estado.thumbs_base) || "";
  pintaNav();
  S.facetas = await safe("facetas");
}

/* ============================ EVENTOS ======================================= */
let qT = null;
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
      /* modo de taxonomía: null = todas las integradas; Set = selección
         concreta; vacío = ninguna. Lo escrito a mano se añade en los tres
         casos (el backend lo resuelve con _resolver_etiquetas). */
      let taxMode, payload;
      const sel = S.taxSel;
      if (sel === null && !ets) { taxMode = "todas"; payload = ""; }
      else if (sel === null && ets) { taxMode = "personal"; payload = ets; }
      else if (sel !== null && sel.size === 0 && !ets) { taxMode = "ninguna"; payload = ""; }
      else { taxMode = "sel"; payload = Array.from(sel || []).concat(ets ? [ets] : []).join(", "); }
      const r = await safe("indexar", carp, payload, exp, taxMode);
      if (r) { arrancarPoll(); toast("Indexado iniciado."); }
      return;
    }
    /* «Añadir carpeta» (tanda 2): alta rápida SIN análisis — registro no
       destructivo de originales (const. #3): sin mover/copiar/borrar, sin
       hashes, sin CLIP/rostros/duplicados/inferencia. El análisis posterior
       es decisión explícita del usuario («Indexar / Analizar» o «Analizar
       biblioteca»); las filas registradas no se saltan ni duplican. */
    case "anadir-carpeta": {
      const carp = ($("#inpCarpeta") || {}).value?.trim() || S.carpeta;
      if (!carp) { toast("Elige primero una carpeta.", "alert"); return; }
      const r = await safe("anadir_carpeta", carp);
      if (r) { arrancarPoll(); toast("Añadiendo carpeta sin análisis…"); }
      return;
    }
    case "analizar-biblioteca": {
      const etiquetas = !!($("#analisisEtiquetas") || {}).checked;
      const rostros = !!($("#analisisRostros") || {}).checked;
      const lista = etiquetas ? (( $("#analisisLista") || {}).value || "").trim() : "";
      if (!etiquetas && !rostros) { toast("Selecciona sugerencias o rostros.", "alert"); return; }
      const tax = !etiquetas ? "ninguna" : lista ? "personal" : "todas";
      const r = await safe("analizar_biblioteca", lista, tax, rostros);
      if (r) { arrancarPoll(); toast("Análisis de biblioteca iniciado."); }
      return;
    }
    /* «Etiquetar con IA» desde la vista Etiquetas: mismo análisis en segundo
       plano (progreso, cancelación y errores visibles). Solo etiquetas
       (rostros=False): los vídeos se analizan por fotogramas muestreados
       (embed_media) y los resultados quedan como sugerencias revisables —
       nunca tocan las etiquetas manuales ni correcciones humanas. */
    case "ia-etiquetar": {
      const r = await safe("analizar_biblioteca", "", "todas", false);
      if (r) { arrancarPoll(); toast("Análisis con IA iniciado: revisa las sugerencias en cada imagen."); }
      return;
    }
    /* galería: filtros. La X del chip (fil-limpiar-ctx) retira el filtro de
       contexto que describe —incluido el tema— y, si no queda ninguno, la
       galería vuelve a estar completa (queja del usuario dic 2026: al
       deseleccionar se quedaba viendo el subconjunto). */
    case "fil-todas": clearTimeout(qT); qT = null; S.filtros.categoria = null; S.filtros.etiqueta = null;
      S.filtros.album_id = null; S.filtros.tema_id = null; S.filtros.persona_id = null;
      S.filtros.favorito = false; S.filtros.video = false; S.filtros.imagen = false; S.filtros.q = "";
      S.ctxNombre = null; $("#q").value = ""; return renderVista();
    case "fil-cat": S.filtros.categoria = (S.filtros.categoria === btn.dataset.v ? null : btn.dataset.v); return renderVista();
    case "fil-fav": S.filtros.favorito = !S.filtros.favorito; return renderVista();
    case "fil-video": S.filtros.video = !S.filtros.video; if (S.filtros.video) S.filtros.imagen = false; return renderVista();
    case "fil-imagen": S.filtros.imagen = !S.filtros.imagen; if (S.filtros.imagen) S.filtros.video = false; return renderVista();
    /* En la pestaña Etiquetas: despliegue en el sitio (acuerdo dic 2026 —
       ya no navega a la galería); clic de nuevo contrae. En la galería el
       recuadro lateral filtra en el sitio (toggle). Desde el resto de
       pestañas conserva la navegación a la galería filtrada. */
    case "fil-etiqueta": {
      const v = btn.dataset.v;
      if (S.vista === "etiquetas") {
        if (S.etaAbierta !== v) S.etaLim = 240;   // etiqueta nueva: empezar de cero
        S.etaAbierta = S.etaAbierta === v ? null : v;
        return renderVista();
      }
      if (S.vista === "galeria") {
        const activa = S.filtros.etiqueta === v;
        S.filtros.etiqueta = activa ? null : v;
        if (!activa) {
          S.filtros.categoria = null;
          /* El chip contextual sólo se refresca si describía la etiqueta
             anterior. Los chips de tema/álbum/persona describen filtros
             vivos e independientes: se conservan visibles para poder
             quitarlos (ocultarlos dejaba al usuario en el subconjunto sin
             causa visible — queja dic 2026). */
          if (typeof S.ctxNombre === "string" && S.ctxNombre.startsWith("Etiqueta: ")) {
            S.ctxNombre = `Etiqueta: ${v}`;
          }
        } else if (S.ctxNombre === `Etiqueta: ${v}`) {
          S.ctxNombre = null;  // la etiqueta señalada por el chip ya no filtra
        }
        return renderVista();
      }
      S.filtros.etiqueta = v; S.filtros.categoria = null; S.ctxNombre = `Etiqueta: ${v}`;
      return go("galeria", {etiqueta: v, categoria: null}, S.ctxNombre);
    }
    case "eta-cerrar": S.etaAbierta = null; return renderVista();
    case "eta-mas": S.etaLim += 240; return renderVista();
    case "fil-limpiar-ctx": S.filtros.etiqueta = null; S.filtros.album_id = null;
      S.filtros.persona_id = null; S.filtros.tema_id = null;
      S.ctxNombre = null; return go("galeria", S.filtros, null);
    case "modo-sel": S.modoSel = !S.modoSel; $$('.ph').forEach(f => f.classList.toggle("modo-sel", S.modoSel)); btn.classList.toggle("on", S.modoSel); return;
    case "cargar-mas": return cargarMas();
    /* selección */
    case "sel-todo": S.items.forEach(it => S.sel.add(it.id)); pintaSel(); return;
    case "sel-limpiar": S.sel.clear(); pintaSel(); return;
    /* menú «Más acciones» de la barra: abre/cierra el menú agrupado; sus
       opciones conservan los data-accion de siempre (tag-add, album-add…) */
    case "sel-mas": {
      if (menuSelAbierto()) cierraMenuSel(false); else abreMenuSel();
      return;
    }
    case "tag-add": return accionTag(false);
    case "tag-rm": return accionTag(true);
    case "album-add": return accionAlbumAdd();
    case "tema-add": return accionTemaAdd();
    /* quitar del tema activo: solo tiene sentido con el filtro tema_id puesto
       (el botón se muestra/oculta en pintaSel) */
    case "tema-quitar": {
      const tid = S.filtros.tema_id;
      if (!tid) return;
      const r = await safe("tema_quitar", idsSel(), tid);
      if (r) { toast(`${r.n} archivo(s) quitados del tema.`); await renderVista(); }
      return;
    }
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
      if (r) { toast(`Álbum «${nombre}» creado.`); await refrescar(); return renderVista("albumes"); }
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
      if (r) { await renderVista("albumes"); return; }
      return;
    }
    case "album-borrar": {
      const ok = await dlgConfirm({titulo: "Borrar álbum", peligro: true, ok: "Disolver álbum",
        texto: `El álbum se disolverá. <b>Las fotos no se borran</b> (ALB-1): siguen en tu biblioteca.`});
      if (!ok) return;
      const r = await safe("album_borrar", id);
      if (r) { toast("Álbum disuelto."); await refrescar(); return renderVista("albumes"); }
      return;
    }
    /* temas (categoría manual, dic 2026) */
    case "tema-nuevo": {
      const nombre = await dlgPrompt({titulo: "Nuevo tema", placeholder: "Nombre del tema", ok: "Crear"});
      if (!nombre) return;
      const r = await safe("tema_crear", nombre);
      if (r) { toast(`Tema «${nombre}» creado.`); await refrescar(); return renderVista("temas"); }
      return;
    }
    case "tema-abrir": {
      const t = (await safe("temas_lista") || []).find(x => x.id === id);
      return go("galeria", {tema_id: id}, t ? `Tema: ${t.nombre}` : "Tema");
    }
    case "tema-renombrar": {
      const actual = (await safe("temas_lista") || []).find(x => x.id === id);
      const nombre = await dlgPrompt({titulo: "Renombrar tema", valor: actual ? actual.nombre : "", ok: "Renombrar"});
      if (!nombre) return;
      const r = await safe("tema_renombrar", id, nombre);
      if (r) { await renderVista("temas"); return; }
      return;
    }
    case "tema-borrar": {
      const ok = await dlgConfirm({titulo: "Borrar tema", peligro: true, ok: "Disolver tema",
        texto: `El tema se disolverá. <b>Los archivos no se borran</b>: siguen en tu biblioteca.`});
      if (!ok) return;
      const r = await safe("tema_borrar", id);
      if (r) { toast("Tema disuelto."); await refrescar(); return renderVista("temas"); }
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
      if (r) { toast(`Persona «${nombre}» creada.`); await refrescar(); return renderVista("personas"); }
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
      if (r) { await renderVista("personas"); return; }
      return;
    }
    case "persona-borrar": {
      const ok = await dlgConfirm({titulo: "Eliminar persona", peligro: true, ok: "Eliminar",
        texto: `«${esc(btn.dataset.n || "")}» se eliminará; sus rostros quedarán <b>sin asignar</b> (no se borran fotos).`});
      if (!ok) return;
      const r = await safe("persona_borrar", id);
      if (r) { toast("Persona eliminada."); await refrescar(); return renderVista("personas"); }
      return;
    }
    /* FAC-8: fusionar personas fragmentadas — los rostros de esta tarjeta
       pasan a la persona destino; deshacible con «Deshacer». */
    case "persona-fusionar": {
      const todas = (await safe("personas_lista") || []).filter(x => x.id !== id);
      if (!todas.length) { toast("No hay otra persona con la que fusionar.", "alert"); return; }
      const opciones = todas.map(x => ({label: x.nombre, sub: `${x.n} rostro${x.n === 1 ? "" : "s"}`, pid: x.id}));
      const op = await dlgLista({titulo: "Fusionar personas", buscar: true,
        texto: `Los rostros de <b>${esc(btn.dataset.n || "")}</b> pasarán a la persona destino; «${esc(btn.dataset.n || "")}» desaparece. Deshacible con «Deshacer».`,
        opciones});
      if (!op) return;
      const r = await safe("persona_fusionar", id, op.pid);
      if (r) { toast(r.mensaje); await refrescar(); return renderVista("personas"); }
      return;
    }
    /* selección múltiple: fusionar las tarjetas marcadas en una sola identidad
       (el usuario elige cuál se conserva); una transacción y un solo «Deshacer».
       No toca ningún archivo original. */
    case "pers-fusionar-lote": {
      const ids = Array.from(S.persSel);
      if (ids.length < 2) { toast("Selecciona al menos dos personas para fusionar.", "alert"); return; }
      const personas = (await safe("personas_lista") || []).filter(p => ids.includes(p.id));
      const op = await dlgLista({
        titulo: "Fusionar en una sola persona", buscar: true,
        texto: `<b>${ids.length} personas</b> seleccionadas. Elige cuál <b>conservará la identidad</b>: ` +
          `sus rostros se juntan con los de las demás en esa tarjeta y las otras desaparecen. ` +
          `Un solo «Deshacer» revierte todo. No se toca ningún archivo.`,
        opciones: personas.map(p => ({label: p.nombre, sub: `${p.n} rostro${p.n === 1 ? "" : "s"}`, pid: p.id})),
      });
      if (!op) return;
      const r = await safe("personas_fusionar", ids, op.pid);
      if (r) { S.persSel.clear(); toast(r.mensaje); await refrescar(); return renderVista("personas"); }
      return;
    }
    /* selección múltiple: marcar los rostros de las tarjetas elegidas «no son
       personas» (FAC-6 en lote). Persiste anti-rescan, un solo «Deshacer» y
       las tarjetas siguen existiendo. */
    case "pers-rechazar-lote": {
      const ids = Array.from(S.persSel);
      if (!ids.length) return;
      const personas = (await safe("personas_lista") || []).filter(p => ids.includes(p.id));
      const rostros = personas.reduce((acc, p) => acc + (p.n || 0), 0);
      const ok = await dlgConfirm({
        titulo: "Marcar «no son personas»", peligro: true, ok: "Marcar",
        texto: `Los <b>${rostros} rostro${rostros === 1 ? "" : "s"}</b> de las <b>${ids.length}</b> ` +
          `personas seleccionadas quedarán marcados como que <b>no son personas</b> (no volverán a ` +
          `proponerse al re-indexar). Las tarjetas siguen existiendo y <b>no se borra ningún archivo</b>. ` +
          `Un solo «Deshacer» lo revierte.`,
      });
      if (!ok) return;
      const r = await safe("personas_rechazar", ids);
      if (r) { S.persSel.clear(); toast(r.mensaje); await refrescar(); return renderVista("personas"); }
      return;
    }
    case "pers-sel": {
      const pid = Number(btn.dataset.id);
      if (S.persSel.has(pid)) S.persSel.delete(pid); else S.persSel.add(pid);
      pintaSelPers();
      return;
    }
    case "pers-sel-limpiar": { S.persSel.clear(); pintaSelPers(); return; }
    case "agrupar-rostros": {
      const r = await safe("agrupar_rostros");
      if (r) { arrancarPoll(); return; }
      return;
    }
    /* rostro de vídeo detectado: saltar al fotograma donde aparece
       (<video> nativo; el seek queda en cola hasta que el src asigne la
       transcodificación cuando el archivo no era nativo) */
    case "cara-ir": {
      const vp = document.querySelector("#visor .vp");
      if (!vp) return;
      const ms = Number(btn.dataset.t) || 0;
      const video = vp.querySelector("video");
      if (video) {
        try { video.currentTime = ms / 1000; } catch (_) {}
        if (video.paused) { const p = video.play(); if (p && p.catch) p.catch(() => {}); }
      }
      return;
    }
    /* Desde el visor: el botón de una persona asignada lleva a la galería
       con el resto de sus archivos (acuerdo dic 2026). Cierra el visor
       antes de navegar; no altera los enlaces de rostros. */
    case "visor-persona": {
      const pid = Number(btn.dataset.id);
      const nom = (btn.dataset.v || "").trim() || `Persona ${pid}`;
      cerrarVisor();
      return go("galeria", {persona_id: pid}, `Persona: ${nom}`);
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
    case "dups-todos": {
      const ids = (btn.dataset.ids || "").split(",").filter(Boolean).map(Number);
      if (!ids.length) { toast("No hay duplicados que papelar.", "alert"); return; }
      return accionPapelera(ids);
    }
    case "dups-mas": return cargarMasDups();
    /* «Conservar» INDIVIDUAL (punto 3): marca UN archivo como «no duplicado»
       (la IA se equivocó: dos elementos parecidos pueden no serlo). Permite
       conservar 2 o más miembros si son distintos. La decisión persiste en el
       catálogo (dup_keeps): sobrevive recargas, re-análisis y re-escaneos. */
    case "dups-miembro-conservar": {
      const r = await safe("dups_conservar", [id]);
      if (r) { toast(r.mensaje); await refrescar(); return renderVista("duplicados"); }
      return;
    }
    case "dups-reevaluar": {
      const r = await safe("dups_reevaluar", [id]);
      if (r) { toast(r.mensaje); await refrescar(); return renderVista("duplicados"); }
      return;
    }
    case "dups-reevaluar-todas": {
      const ex = await safe("dups_excepciones");
      const ids = ((ex || {}).excepciones || []).map(e => e.file_id);
      if (!ids.length) { toast("No hay excepciones que reevaluar.", "alert"); return; }
      const r = await safe("dups_reevaluar", ids);
      if (r) { toast(r.mensaje); await refrescar(); return renderVista("duplicados"); }
      return;
    }
    case "dup-ver": {
      // el visor navega SOLO dentro del grupo actual (punto 2): las flechas y
      // los botones recorren los miembros de este grupo de duplicados; nunca
      // saltan a otros grupos ni al resto de la biblioteca.
      const ids = (btn.dataset.ids || "").split(",").filter(Boolean).map(Number);
      return abrirVisor(id, ids.length > 1 ? ids : null);
    }
    /* dropdown de orden (propio, tematizado) */
    case "dd-orden": {
      const menu = btn.parentElement.querySelector(".dd-menu");
      if (menu) { menu.hidden = !menu.hidden; btn.setAttribute("aria-expanded", String(!menu.hidden)); }
      return;
    }
    case "dd-orden-sel": S.filtros.orden = btn.dataset.v; return renderVista();
    /* taxonomía de etiquetas (CLS-1/ETQ-1) */
    case "tax-chip": {
      // conservar qué categorías están desplegadas al re-renderizar
      S.taxOpen = new Set($$(".tax-cat[open]").map(d => d.dataset.c));
      const todas = Object.values((S.tax || {}).categorias || {}).flat();
      if (S.taxSel === null) S.taxSel = new Set(todas);
      const n = btn.dataset.v;
      if (S.taxSel.has(n)) S.taxSel.delete(n); else S.taxSel.add(n);
      return renderIndexar();
    }
    case "tax-todas": S.taxSel = null; return renderIndexar();
    case "tax-ninguna": S.taxSel = new Set(); return renderIndexar();
    /* papelera */
    case "papelera-restaurar": {
      const r = await safe("restaurar", [id]);
      if (r) { toast("Foto restaurada al catálogo."); await refrescar(); return renderVista("papelera"); }
      return;
    }
    /* Borrado permanente individual (autorización explícita dic 2026): el
       original se borra del disco y la fila sale del catálogo solo si el
       borrado físico tuvo éxito (papelera_borrar lo garantiza). */
    case "papelera-borrar": {
      const ok = await dlgConfirm({titulo: "Borrar permanentemente", peligro: true, ok: "Borrar definitivamente",
        texto: `<b>${esc(btn.dataset.n || "")}</b> se borrará <b>permanentemente de tu disco</b>. Esta acción es <b>irreversible</b>: no podrá recuperarse desde la app.`});
      if (!ok) return;
      const r = await safe("papelera_borrar", [id]);
      if (r) {
        if (r.fallidos && r.fallidos.length) toast(r.mensaje, "alert"); else toast(r.mensaje);
        await refrescar(); return renderVista("papelera");
      }
      return;
    }
    case "papelera-vaciar": {
      const n = (S.estado || {}).papelera || 0;
      const ok = await dlgConfirm({titulo: "Vaciar la papelera", peligro: true, ok: "Vaciar definitivamente",
        texto: `Los <b>${n} archivo${n === 1 ? "" : "s"}</b> de la papelera se borrará${n === 1 ? "" : "n"} <b>permanentemente de tu disco</b>. Esta acción es <b>irreversible</b>. ¿Continuar?`});
      if (!ok) return;
      const ok2 = await dlgConfirm({titulo: "¿Seguro?", peligro: true, ok: "Sí, borrar del disco",
        texto: "Los originales desaparecerán del disco y del catálogo: no hay deshacer desde la app."});
      if (!ok2) return;
      const r = await safe("papelera_borrar", null);
      if (r) {
        if (r.fallidos && r.fallidos.length) toast(r.mensaje, "alert"); else toast(r.mensaje);
        await refrescar(); return renderVista("papelera");
      }
      return;
    }
    /* visor */
    case "visor-cerrar": return cerrarVisor();
    case "visor-ant": return visorPasar(-1);
    case "visor-sig": return visorPasar(1);
    /* «Fotos similares»: Limpia el contexto de navegación (S.navIds = null,
       ver el contrato de abrirVisor). El similar no pertenece al grupo de
       duplicados abierto; conservarlo dejaría las flechas deshabilitadas. */
    case "visor-similar": return abrirVisor(id, null);
    case "visor-aceptar-sugerencia": {
      if (id !== S.visorId || !btn.dataset.v) return;
      const nav = S.navIds;
      const turno = renderVisor;
      const r = await safe("etiquetar", [id], btn.dataset.v);
      if (r) {
        toast(r.mensaje || "Etiqueta aceptada.");
        await refrescar();
        if (S.visorId === id && renderVisor === turno) return abrirVisor(id, nav);
      }
      return;
    }
    /* Etiquetado manual desde el visor (fotos y vídeos): misma ruta
       deshacible que la barra de selección (api.etiquetar registra un
       «tag_batch»). El id se captura ANTES de abrir el diálogo: si el usuario
       navega mientras tanto, la etiqueta corresponde al archivo original. */
    case "visor-tag-add":
    case "visor-tag-quitar": {
      const target = S.visorId;
      if (target == null) return;
      const quitar = acc === "visor-tag-quitar";
      const nombre = quitar ? btn.dataset.v : await dlgPrompt({
        titulo: "Añadir etiqueta",
        texto: "Se añadirá a <b>este archivo</b>. El cambio es deshacible.",
        placeholder: "Nombre de la etiqueta", valor: S.ultimaTag, ok: "Añadir",
      });
      if (!nombre) return;
      if (!quitar) S.ultimaTag = nombre;
      const nav = S.navIds;
      const turno = renderVisor;
      const r = await safe("etiquetar", [target], nombre, quitar);
      if (!r) return;
      toast(r.mensaje);
      // la tarjeta de la galería queda coherente sin re-renderizar todo
      const g = (S.items || []).find(x => x.id === target);
      if (g) {
        const ets = g.etiquetas = g.etiquetas || [];
        if (quitar) g.etiquetas = ets.filter(t => t.nombre !== r.tag);
        else if (!ets.some(t => t.nombre === r.tag)) ets.push({nombre: r.tag, tipo: "manual"});
      }
      await refrescar();
      if (S.visorId === target && renderVisor === turno) await abrirVisor(target, nav);
      return;
    }
    case "visor-fav": {
      const r = await safe("favorito", [S.visorId], !S.visorDatos.item.favorito);
      if (r) { toast("Favorito actualizado."); return abrirVisor(S.visorId, S.navIds); }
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
    /* chrome de ventana frameless (barra de título integrada, mockup 5) */
    case "win-min": return safe("ventana_minimizar");
    case "win-max": return safe("ventana_alternar_maximizar");
    case "win-cerrar": return safe("ventana_cerrar");
    case "focar-buscar": { const q = $("#q"); if (q) { q.focus(); q.select(); } return; }
    /* ajustes */
    case "ajuste-tema": return setTema(btn.dataset.v).then(() => renderAjustes());
    case "vid-cache-limpiar": {
      const r = await safe("video_limpiar_cache", null);
      if (r) {
        toast(r.borrados
          ? `Caché de vídeo limpiada: ${bytes(r.liberado_bytes || 0)} liberados (${r.borrados} entradas).`
          : "La caché de vídeo ya estaba vacía.");
        await renderAjustes();  // refresca el tamaño mostrado
      }
      return;
    }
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
  /* resize: las columnas explícitas de la galería sólo se redistribuyen si
     cambia el NÚMERO de columnas (debounce 150 ms); con el mismo número,
     flex reajusta los anchos sin mover tarjetas (Tanda 3, dic 2026). */
  let resizeGaleriaT = null;
  window.addEventListener("resize", () => {
    clearTimeout(resizeGaleriaT);
    resizeGaleriaT = setTimeout(() => {
      resizeGaleriaT = null;
      if (S.vista === "galeria") refluirGaleria();
    }, 150);
  });
  /* clicks delegados */
  document.addEventListener("click", async ev => {
    /* clic fuera de un dropdown: se cierra y su disparador queda sincrónico
       (aria-expanded). Incluye el menú «Más» de la barra de selección. */
    if (!ev.target.closest(".dd")) $$(".dd-menu").forEach(m => {
      m.hidden = true;
      const t = m.parentElement && m.parentElement.querySelector("[aria-expanded]");
      if (t) t.setAttribute("aria-expanded", "false");
    });
    const btn = ev.target.closest("[data-accion]");
    const fig = ev.target.closest(".ph");
    const navA = ev.target.closest("#nav a");
    if (navA) { ev.preventDefault(); await go(navA.dataset.vista); return; }
    if (btn) {
      ev.preventDefault();
      /* una opción del menú «Más» cierra el menú antes de ejecutar su acción
         (la delegación global de [data-accion] no cambia) */
      if (btn.closest("#selMenu")) cierraMenuSel(false);
      try { await manejarAccion(btn); } catch (e) { toast(String((e && e.message) || e), "alert"); }
      return;
    }
    if (fig && $("#visor").contains(fig)) return;
    if (fig) {
      if (ev.target.closest(".cbx") || S.modoSel) { toggleSel(Number(fig.dataset.id)); return; }
      /* Despliegue de la pestaña Etiquetas: el visor recorre los ids
         desplegados (S.etaIds), no los obsoletos de la galería (S.items). */
      const navEta = (fig.closest && fig.closest("#v-etiquetas") && S.etaAbierta) ? S.etaIds : null;
      await abrirVisor(Number(fig.dataset.id), navEta);
      return;
    }
    /* cerrar scrims al pulsar el fondo */
    if (ev.target.id === "scrim") { cerrarDialogo(); }
    if (ev.target.id === "visor") { cerrarVisor(); }
    const temaDot = ev.target.closest(".dot-th");
    if (temaDot) await setTema(temaDot.dataset.tema);
  });

  /* barra de título integrada (mockup 5): doble clic en la región arrastrable
     maximiza/restaura. Los botones de ventana viven fuera de .tbar-drag y los
     gestiona la delegación global de [data-accion]; nunca arrastran la ventana. */
  const tbarDrag = $("#tbarDrag");
  if (tbarDrag) tbarDrag.addEventListener("dblclick", () => safe("ventana_alternar_maximizar"));

  /* menú «Más acciones»: si el foco sale de él (Tab, clic en otra parte),
     se cierra — el menú no debe quedar abierto sin su contenido enfocable */
  const menuSel = $("#selMenu");
  if (menuSel) menuSel.addEventListener("focusout", ev => {
    if (!menuSel.contains(ev.relatedTarget)) cierraMenuSel(false);
  });

  /* teclado */
  document.addEventListener("keydown", ev => {
    /* Guarda global (punto 3): con el foco en input, textarea, select o
       contenido editable NO se disparan atajos. Excepciones: Escape (cierra
       diálogos/visor) y Ctrl+K (enfoca la búsqueda). */
    const ae = document.activeElement || {};
    const escribiendo = ["INPUT", "TEXTAREA", "SELECT"].includes(ae.tagName) || ae.isContentEditable;
    const esEscape = ev.key === "Escape";
    const esCtrlK = (ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "k";
    if (escribiendo && !esEscape && !esCtrlK) return;
    if (esEscape) {
      if ($("#scrim").classList.contains("on")) { const c = $("#dlgCancel"); if (c) c.click(); else cerrarDialogo(); return; }
      if ($("#visor").classList.contains("on")) { cerrarVisor(); return; }
      /* menú «Más» de la barra de selección: Escape lo cierra y devuelve el
         foco al disparador (después de diálogos y visor, que mandan) */
      if (menuSelAbierto()) { cierraMenuSel(true); return; }
    }
    if (esCtrlK) { ev.preventDefault(); $("#q").focus(); return; }
    /* Enter/Espacio activan las filas role=button con data-accion (las
       etiquetas de la pestaña Etiquetas llevan tabindex desde el rediseño
       dic 2026). Los <button> nativos ya lo gestionan ellos mismos. */
    if (ev.key === "Enter" || ev.key === " ") {
      const t = ev.target;
      const rb = (t && t.closest) ? t.closest('[data-accion][role="button"]') : null;
      if (rb) { ev.preventDefault(); rb.click(); }
    }
    /* menú «Más» de la barra de selección abierto: flechas/Home/End recorren
       sus opciones (las ocultas se saltan); Enter/Espacio ya las activan
       porque son <button> nativos con data-accion */
    if (menuSelAbierto() && ["ArrowDown", "ArrowUp", "Home", "End"].includes(ev.key)) {
      ev.preventDefault();
      moverFocoMenuSel(ev.key);
      return;
    }
    /* modal de confirmación abierto: las flechas no navegan el visor ni el
       vídeo de fondo (punto 2) — Escape sigue funcionando para cerrarlo. */
    if ($("#scrim").classList.contains("on") &&
        (ev.key === "ArrowRight" || ev.key === "ArrowLeft")) return;
    if ($("#visor").classList.contains("on")) {
      const vpVid = document.querySelector("#visor .vp");
      if (vpVid) {
        const k = ev.key.toLowerCase();
        if (ev.key === " " || k === "k") {
          ev.preventDefault();
          const tg = vpVid._nativoToggle;
          if (tg) tg();
          return;
        }
        /* Las flechas NUNCA hacen seek: navegan el grupo (punto 2 —
           requisito explícito); el seek se hace con J/L (±5 s) o arrastrando
           la barra .vp-seek. play/pausa = espacio/k, silencio = m,
           pantalla completa = f, ±5 s = j/l. */
        if (k === "m") {
          ev.preventDefault();  // sin esto la tecla se propagaba al documento
          const mu = vpVid._nativoMute;
          if (mu) mu();
          return;
        }
        if (k === "j" || k === "l") {
          ev.preventDefault();
          const saltar = vpVid._nativoSaltar;
          if (saltar) saltar(k === "j" ? -5 : 5);
          return;
        }
        if (k === "f") {
          ev.preventDefault();
          const w = document.querySelector("#visor .vp");
          if (document.fullscreenElement) document.exitFullscreen();
          else if (w && w.requestFullscreen) w.requestFullscreen().catch(() => {});
          return;
        }
      }
      /* navegación entre fotos (punto 3): el contexto `S.navIds` permite que,
         abierto desde duplicados, las flechas recorran el grupo comparado */
      if (ev.key === "ArrowRight") { ev.preventDefault(); visorPasar(1); }
      if (ev.key === "ArrowLeft") { ev.preventDefault(); visorPasar(-1); }
    }
    if (S.vista === "galeria" && ev.key === "Delete" && S.sel.size) {
      accionPapelera(idsSel());
    }
  });

  /* búsqueda global (debounce) */
  $("#q").addEventListener("input", ev => {
    clearTimeout(qT);
    const v = ev.target.value;
    qT = setTimeout(async () => {
      S.filtros.q = v.trim();
      if (S.vista !== "galeria") await go("galeria", S.filtros, null);
      else await renderVista();
    }, 350);
  });

  /* modo claro/oscuro */
  $("#tglModo").addEventListener("click", () => setModo(S.modo === "claro" ? "oscuro" : "claro"));
  $("#progCancel").addEventListener("click", async () => { const r = await safe("cancelar"); if (r) toast("Cancelando…"); });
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

// WebView2 recibe el ratón antes que el formulario. Usar coordenadas de
// pantalla para que mover el origen al estirar hacia arriba/izquierda no oscile.
function instalarBordes() {
  if (!navigator.platform.startsWith("Win")) return;
  let inicio, pendiente, enviando = false;
  async function enviar() {
    if (enviando) return;
    enviando = true;
    try {
      while (pendiente) {
        const args = pendiente;
        pendiente = null;
        await safe("ventana_redimensionar", ...args);
      }
    } finally { enviando = false; }
  }
  for (const lado of ["n","s","e","w","nw","ne","sw","se"]) {
    const zona = document.createElement("div");
    zona.className = "borde-ventana";
    zona.style.cursor = lado + "-resize";
    const esquina = lado.length === 2;
    for (const [letra, propiedad] of Object.entries({n:"top",s:"bottom",w:"left",e:"right"})) {
      if (lado.includes(letra)) zona.style[propiedad] = "0";
      else if (!esquina && /[ns]/.test(letra) !== /[ns]/.test(lado)) zona.style[propiedad] = "12px";
    }
    if (esquina) zona.style.width = zona.style.height = "12px";
    else zona.style[/[ns]/.test(lado) ? "height" : "width"] = "5px";
    zona.onpointerdown = e => {
      if (e.button !== 0 || !e.isPrimary) return;
      e.preventDefault();
      zona.setPointerCapture(e.pointerId);
      inicio = {x:e.screenX, y:e.screenY, w:innerWidth, h:innerHeight};
    };
    zona.onpointermove = zona.onpointerup = e => {
      if (!inicio || !zona.hasPointerCapture(e.pointerId)) return;
      const dx = (e.screenX - inicio.x) * (lado.includes("e") - lado.includes("w"));
      const dy = (e.screenY - inicio.y) * (lado.includes("s") - lado.includes("n"));
      pendiente = [lado, inicio.w + dx, inicio.h + dy];
      enviar();
    };
    zona.onlostpointercapture = () => { inicio = null; };
    document.body.append(zona);
  }
}

async function boot() {
  if (_booted) return;
  if (!API()) { bannerSinApi(); return; }
  _booted = true;
  quitarBannerApi();
  wireEventos();
  instalarBordes();
  const turnoInicial = turnoVista;
  const est = await safe("estado");
  if (!est) return;
  S.estado = est;
  S.thumbsBase = est.thumbs_base || "";
  aplicarTema(est.ajustes.tema);
  aplicarModo(est.ajustes.modo);
  aplicarTamThumb(est.ajustes.tam_thumb);
  S.carpeta = est.ajustes.ultima_carpeta || "";
  S.etiquetas = est.ajustes.etiquetas || "";
  pintaNav();
  S.facetas = await safe("facetas");
  S.tax = await safe("etiquetas_sugeridas");
  pintarTituloBarra();
  if (turnoVista === turnoInicial) await go("galeria");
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
