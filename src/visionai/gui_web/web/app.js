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
  scrolls: {},                // vista -> scrollTop conservado al cambiar de pestaña
  vistasCargadas: new Set(),  // pestañas cuyo DOM sigue vivo (evita reiniciar al volver)
  vistasSucias: new Set(),    // pestañas marcadas para refrescar la próxima vez que se abran
  tema: "aurora",
  modo: "claro",
  filtros: {q: "", categoria: null, etiqueta: null, album_id: null,
            persona_id: null, favorito: false, video: false, imagen: false, orden: "recientes"},
  ctxNombre: null,            // nombre del filtro contextual (álbum/persona/etiqueta)
  items: [], total: 0,
  itemsPorId: new Map(),      // índice O(1) id -> item (evita S.items.find O(N) al cargar thumbs)
  sel: new Set(),
  persSel: new Set(),         // tarjetas de personas marcadas para acciones en lote (dic 2026)
  alb: {
    sel: new Set(),
    modoSel: false,
    lista: [],
    abierto: null,             // {id, nombre} abierto dentro de Álbumes, o null (índice)
    filtros: {favorito: false, video: false, imagen: false, orden: "recientes"},
    items: [],
    total: 0,
    scrollIndice: 0,           // scrollTop del índice de Álbumes al entrar en un álbum
    ultimaId: null,
    ultimaOffsetY: null,
  },
  modoSel: false,
  dups: null,
  dupsFiltro: "todos",        // "todos" | "exacto" | "similar"
  dupsExcluidas: new Set(),   // carpetas deseleccionadas/excluidas en Duplicados (normcase)
  facetas: null,
  tematicasIndice: [],        // Fase 5.3: índice de temáticas para salto rápido
  temaActivo: null,           // Fase 5.3: temática actualmente visible al hacer scroll
  visorId: null,
  visorDatos: null,
  visorRutaNav: null,          // navegación interna por rutas del explorador de Carpetas en Rust
  visorRutaActual: null,
  navIds: null,                // ids del contexto de navegación del visor (duplicados, carpetas, etc.)
  dupGrupoId: null,            // grupo de duplicados activo en el visor (para elegir copia a conservar)
  fm: null,                    // estado del Gestor de archivos multimedia en Rust (lado a lado)
  carp: {
    lista: [],
    q: "",
    ordenLista: "n",           // "n" | "nombre" | "recientes"
    pagLista: 60,              // paginación del índice de carpetas (rendimiento con cientos de carpetas)
    abierta: null,             // ruta de la carpeta abierta o null (índice)
    recursiva: false,
    filtros: {favorito: false, video: false, imagen: false, orden: "recientes"},
    items: [],
    total: 0,
    sel: new Set(),            // rutas de carpetas seleccionadas en el índice de Carpetas
    modoSel: false,
    scrollIndice: 0,           // scrollTop del índice de Carpetas al entrar en una carpeta
    ultimaRuta: null,
    ultimaOffsetY: null,
  },
  pers: {
    abierta: null,             // {id, nombre} abierta dentro de Personas, o null (índice)
    filtros: {favorito: false, video: false, imagen: false, orden: "recientes"},
    filtro: "todas",           // todas | con_nombre | sin_nombre (filtro instantáneo local)
    q: "",                     // búsqueda local instantánea en Personas
    listaCache: null,          // copia en memoria para filtrar sin IPC ni parpadeo
    items: [],
    total: 0,
    sel: new Set(),            // rutas de carpetas seleccionadas en el índice de Carpetas
    modoSel: false,
    scrollIndice: 0,           // scrollTop del índice de Personas al entrar en una persona
    ultimaId: null,
    ultimaOffsetY: null,
  },
  volumen: 0.8,                // control de volumen del reproductor (punto 4): persistente en la sesión
  muteado: false,
  pollTimer: null,
  tareaActiva: false,
  ultimaTag: "",
  carpeta: "", etiquetas: "",
  tax: null, taxSel: null,      // taxonomía integrada (CLS-1): null = todas activas
  tamThumb: 220,                // ancho de miniatura activo de la vista actual
  tamThumbBase: 220,            // valor base por defecto (desde ajustes)
  tamPorVista: {},              // tamaño de miniatura independiente por categoría/vista
  gridPerfecto: false,          // true = cuadrícula cuadrada uniforme; false = masonry proporción real
  gridPorVista: {},             // factor de forma independiente por categoría/vista
  modoEtiquetar: false,         // modo triage rápido en Galería (temática / persona / visto bueno)
  etqMostrarTodas: false,       // dentro de Modo etiquetar, mostrar también ya revisadas
  visorMostrarCaras: true,      // recuadros faciales estilo Facebook sobre la foto en el visor
  visorDibujandoRostro: false,  // modo de trazado manual de recuadro facial en el visor
  visorCarasSel: new Set(),     // personas marcadas en el visor para «No pertenecen» en lote
  visorTiemposSel: new Set(),   // link_ids de minutos marcados en el menú integrado de vídeo
  visorTiemposAbierto: true,    // estado abierto/colapsado del menú integrado de minutos en el visor
  navHist: { stack: [], idx: -1, restaurando: false, ultimoTs: 0 }, // historial Atrás/Adelante (botones laterales del ratón)
  papLim: 120,                  // paginación de la papelera (P02)
  rightCardsColapsadas: new Set(),
  subcarp: {
    abierta: new Map(),         // normPath -> {cargando, items, truncado, total}
    sel: new Set(),             // rutas seleccionadas para desvincular en lote desde Ajustes/Indexar
    carpetas: [],               // última lista de carpetas raíz vinculadas
    q: "",
    resultados: null,
    excluidas: [],
    exclAbierta: false,
  },
  pap: {
    items: [],
    total: 0,
    filtros: {video: false, imagen: false},
  },
  mej: {
    fileId: null,
    candidatos: [],
    lote: [],                 // fotos/vídeos elegidos desde Galería o Álbum para Mejorar IA
    loteOrigen: null,         // etiqueta del lote ("Selección de galería" | "Álbum: ...")
    pickMode: false,          // modo selector activo dentro de Galería
    hw: null,
    cola: [],
    perfil: "equilibrado_spandrel",
    salida: "1080p",
    fidelidad: 75,
    desentrelazar: false,
    audioCopy: true,
    rife60: false,
    split: 50,
    zoom2: false,
    scrubSec: 0,
    durSec: 0,
    previewAntes: null,
    previewDespues: null,
    previewAntesDim: "",
    previewDespuesDim: "",
    previewCargando: false,
    previewListo: false,
    modoComp: "video",         // "video" (antes/después dual) | "imagen" (deslizador)
    vidAntesUrl: null,
    vidDespuesUrl: null,
    vidCargando: false,
    vidListo: false,
    vidLoop: true,
    vidMuted: false,
    vidGrande: false,
    pollTimer: null,
    prevPollTimer: null,
    prevEstado: null,
  },
};
if (typeof window !== "undefined") window.S = S;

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

/* ---- diálogos genéricos (confirmación de alcance, GUI-5 / U01) ----------- */
let _focoPrevioDlg = null;
let _focoPrevioVisor = null;
function _restaurarFoco(el) {
  if (el && el.isConnected !== false && typeof el.focus === "function") {
    try { el.focus(); } catch (_) {}
  }
}
function _enfocables(root) {
  if (!root || typeof root.querySelectorAll !== "function") return [];
  return Array.from(root.querySelectorAll(
    'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
  )).filter(el => !el.hidden && !(el.style && el.style.display === "none"));
}
function cerrarDialogo() {
  const sc = $("#scrim");
  if (sc && sc.classList) sc.classList.remove("on");
  if (sc) sc.innerHTML = "";
  const prev = _focoPrevioDlg;
  _focoPrevioDlg = null;
  // Diferir la restauración del foco un tick para evitar que la misma pulsación
  // de Enter que cerró un diálogo dispare un click fantasma sobre el botón que lo abrió.
  if (prev) setTimeout(() => _restaurarFoco(prev), 0);
}
function dlgConfirm({titulo, texto, ok = "Confirmar", peligro = false, icono = "alert"}) {
  return new Promise(res => {
    _focoPrevioDlg = document.activeElement || null;
    $("#scrim").innerHTML =
      `<div class="dialog" role="alertdialog" aria-modal="true"><div class="d-head"><div class="d-ic">${ic(icono)}</div>` +
      `<div><h3>${esc(titulo)}</h3><p>${texto}</p></div></div>` +
      `<div class="row"><button class="btn ghost" id="dlgCancel">Cancelar</button>` +
      `<button class="btn ${peligro ? "danger" : ""}" id="dlgOk">${esc(ok)}</button></div></div>`;
    $("#scrim").classList.add("on");
    $("#dlgOk").onclick = () => { cerrarDialogo(); res(true); };
    $("#dlgCancel").onclick = () => { cerrarDialogo(); res(false); };
    /* U01: en confirmaciones destructivas (peligro: true), el foco inicial va
       a «Cancelar» para que un Enter reflejo nunca borre datos. */
    const objetivo = peligro ? $("#dlgCancel") : $("#dlgOk");
    if (objetivo && typeof objetivo.focus === "function") objetivo.focus();
  });
}
function dlgPrompt({titulo, texto = "", placeholder = "", valor = "", ok = "Aceptar"}) {
  return new Promise(res => {
    _focoPrevioDlg = document.activeElement || null;
    $("#scrim").innerHTML =
      `<div class="dialog" role="dialog" aria-modal="true"><div class="d-head"><div class="d-ic" style="background:color-mix(in srgb,var(--acc1) 18%,transparent);border-color:color-mix(in srgb,var(--acc1) 40%,transparent);color:var(--acc1)">${ic("edit")}</div>` +
      `<div><h3>${esc(titulo)}</h3>${texto ? `<p>${texto}</p>` : ""}</div></div>` +
      `<input class="inp" id="dlgInput" placeholder="${esc(placeholder)}" value="${esc(valor)}" maxlength="80">` +
      `<div class="row"><button class="btn ghost" id="dlgCancel">Cancelar</button>` +
      `<button class="btn" id="dlgOk">${esc(ok)}</button></div></div>`;
    $("#scrim").classList.add("on");
    const inp = $("#dlgInput");
    if (inp && typeof inp.focus === "function") inp.focus();
    if (inp && typeof inp.select === "function") inp.select();
    const aceptar = () => { const v = inp.value.trim(); cerrarDialogo(); res(v || null); };
    $("#dlgOk").onclick = aceptar;
    $("#dlgCancel").onclick = () => { cerrarDialogo(); res(null); };
    if (inp && typeof inp.addEventListener === "function") {
      inp.addEventListener("keydown", e => {
        if (e.key === "Enter") {
          e.preventDefault();
          e.stopPropagation();
          aceptar();
        }
      });
    }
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
function dlgLista({titulo, texto = "", opciones = [], ok = null, buscar = false, permitirCrear = false, etiquetaCrear = null}) {
  return new Promise(res => {
    _focoPrevioDlg = document.activeElement || null;
    const selar = () => {
      $$(".dlg-op").forEach(b => b.onclick = () => {
        if (b.dataset.crear != null) {
          const val = b.dataset.crear.trim();
          cerrarDialogo();
          res(val ? {id: "__crear__", creado: true, nombre: val, label: val} : null);
          return;
        }
        const o = opciones[Number(b.dataset.i)];
        cerrarDialogo(); res(o || null);
      });
    };
    const pintaLista = (filtro = "") => {
      const dl = $(".dlg-list");
      if (!dl) return;
      const qLimpio = String(filtro || "").trim();
      const coinc = filtrarOpciones(opciones, filtro);
      const filas = coinc.map(({o, i}) =>
        `<button class="dlg-op" data-i="${i}"><b>${esc(o.label)}</b>` +
        (o.sub ? `<span>${esc(o.sub)}</span>` : "") + ic("arrow") + `</button>`).join("");
      const exacto = qLimpio && opciones.some(o => String(o.label || "").trim().toLowerCase() === qLimpio.toLowerCase());
      const btnCrear = (permitirCrear && qLimpio && !exacto)
        ? `<button class="dlg-op dlg-crear-btn" data-crear="${esc(qLimpio)}"><b>${ic("plus")} ${esc(typeof etiquetaCrear === "function" ? etiquetaCrear(qLimpio) : `Crear «${qLimpio}»`)}</b><span>nuevo</span>${ic("arrow")}</button>`
        : "";
      dl.innerHTML = (btnCrear + filas) || `<p class="mu">${qLimpio ? `Sin coincidencias para «${esc(qLimpio)}».` : "No hay opciones."}</p>`;
      selar();
    };
    $("#scrim").innerHTML =
      `<div class="dialog" role="dialog" aria-modal="true"><div class="d-head"><div class="d-ic" style="background:color-mix(in srgb,var(--acc1) 18%,transparent);border-color:color-mix(in srgb,var(--acc1) 40%,transparent);color:var(--acc1)">${ic("chev")}</div>` +
      `<div><h3>${esc(titulo)}</h3>${texto ? `<p>${texto}</p>` : ""}</div></div>` +
      (buscar ? `<input class="inp" id="dlgBusca" placeholder="${permitirCrear ? "Buscar o escribir nuevo nombre…" : "Buscar…"}" autocomplete="off" aria-label="Buscar por nombre">` : "") +
      `<div class="dlg-list"></div>` +
      `<div class="row"><button class="btn ghost" id="dlgCancel">Cancelar</button></div></div>`;
    $("#scrim").classList.add("on");
    $("#dlgCancel").onclick = () => { cerrarDialogo(); res(null); };
    pintaLista("");
    const inp = $("#dlgBusca");
    if (inp) {
      inp.oninput = () => pintaLista(inp.value);
      inp.addEventListener("keydown", ev => {
        if (ev.key === "Enter") {
          const primero = $(".dlg-op");
          if (primero) { ev.preventDefault(); primero.click(); }
        }
      });
      if (typeof inp.focus === "function") inp.focus();
    } else {
      const primero = $(".dlg-op") || $("#dlgCancel");
      if (primero && typeof primero.focus === "function") primero.focus();
    }
  });
}

function dlgPersonasExclusivas({titulo, texto = "", opciones = [], iniciales = []}) {
  return new Promise(res => {
    _focoPrevioDlg = document.activeElement || null;
    const selIds = new Set((iniciales || []).map(Number).filter(Boolean));
    const nuevos = []; // nombres nuevos escritos por el usuario
    const porId = new Map(opciones.map(o => [Number(o.id), o]));

    const pintaChips = () => {
      const wrap = $("#dlgPersChips");
      const btnOk = $("#dlgOk");
      const total = selIds.size + nuevos.length;
      if (btnOk) {
        btnOk.disabled = total === 0;
        btnOk.textContent = total === 0
          ? "Elige al menos 1 persona"
          : (total === 1 ? "Aplicar (solo 1 persona)" : `Aplicar (solo ${total} personas)`);
      }
      if (!wrap) return;
      if (!total) {
        wrap.innerHTML = `<span class="mu" style="font-size:11.5px">Ninguna seleccionada todavía: haz clic en una persona o en varias.</span>`;
        return;
      }
      const chIds = Array.from(selIds).map(pid => {
        const o = porId.get(pid);
        const nom = o ? o.label : `Persona ${pid}`;
        return `<span class="chip on">${esc(nom)}<button type="button" class="chip-x" data-q-pid="${pid}" aria-label="Quitar ${esc(nom)}">${ic("x")}</button></span>`;
      });
      const chNuevos = nuevos.map((nm, idx) =>
        `<span class="chip on">${esc(nm)} (nueva)<button type="button" class="chip-x" data-q-new="${idx}" aria-label="Quitar ${esc(nm)}">${ic("x")}</button></span>`
      );
      wrap.innerHTML = chIds.concat(chNuevos).join("");
      wrap.querySelectorAll("[data-q-pid]").forEach(b => b.onclick = () => {
        selIds.delete(Number(b.dataset.qPid));
        pintaChips();
        pintaLista(($("#dlgBusca") || {}).value || "");
      });
      wrap.querySelectorAll("[data-q-new]").forEach(b => b.onclick = () => {
        nuevos.splice(Number(b.dataset.qNew), 1);
        pintaChips();
        pintaLista(($("#dlgBusca") || {}).value || "");
      });
    };

    const pintaLista = (filtro = "") => {
      const dl = $(".dlg-list");
      if (!dl) return;
      const qLimpio = String(filtro || "").trim();
      const coinc = filtrarOpciones(opciones, filtro);
      const filas = coinc.map(({o, i}) => {
        const on = selIds.has(Number(o.id));
        return `<button type="button" class="dlg-op${on ? " sel" : ""}" data-i="${i}" aria-pressed="${on}">` +
          `<b>${esc(o.label)}</b>` +
          (o.sub ? `<span>${esc(o.sub)}</span>` : "") +
          `${ic(on ? "check" : "plus")}</button>`;
      }).join("");
      const yaExiste = qLimpio && (
        opciones.some(o => String(o.label || "").trim().toLowerCase() === qLimpio.toLowerCase())
        || nuevos.some(n => n.toLowerCase() === qLimpio.toLowerCase())
      );
      const btnCrear = (qLimpio && !yaExiste)
        ? `<button type="button" class="dlg-op dlg-crear-btn" data-crear="${esc(qLimpio)}"><b>${ic("plus")} Crear y añadir «${esc(qLimpio)}»</b><span>nueva</span>${ic("plus")}</button>`
        : "";
      dl.innerHTML = (btnCrear + filas) || `<p class="mu">${qLimpio ? `Sin coincidencias para «${esc(qLimpio)}».` : "No hay personas todavía; escribe un nombre arriba para crearla."}</p>`;
      $$(".dlg-op", dl).forEach(b => b.onclick = () => {
        if (b.dataset.crear != null) {
          const val = b.dataset.crear.trim();
          if (val && !nuevos.some(n => n.toLowerCase() === val.toLowerCase())) nuevos.push(val);
          const inp = $("#dlgBusca");
          if (inp) { inp.value = ""; inp.focus(); }
          pintaChips();
          pintaLista("");
          return;
        }
        const o = opciones[Number(b.dataset.i)];
        if (!o) return;
        const pid = Number(o.id);
        if (selIds.has(pid)) selIds.delete(pid);
        else selIds.add(pid);
        pintaChips();
        pintaLista(($("#dlgBusca") || {}).value || "");
      });
    };

    $("#scrim").innerHTML =
      `<div class="dialog" role="dialog" aria-modal="true"><div class="d-head"><div class="d-ic" style="background:color-mix(in srgb,var(--acc1) 18%,transparent);border-color:color-mix(in srgb,var(--acc1) 40%,transparent);color:var(--acc1)">${ic("people")}</div>` +
      `<div><h3>${esc(titulo)}</h3>${texto ? `<p>${texto}</p>` : ""}</div></div>` +
      `<div class="dlg-chips" id="dlgPersChips"></div>` +
      `<input class="inp" id="dlgBusca" placeholder="Buscar persona o escribir un nombre nuevo…" autocomplete="off" aria-label="Buscar o añadir persona">` +
      `<div class="dlg-list"></div>` +
      `<div class="row"><button type="button" class="btn ghost" id="dlgCancel">Cancelar</button>` +
      `<button type="button" class="btn pri" id="dlgOk" disabled>Elige al menos 1 persona</button></div></div>`;
    $("#scrim").classList.add("on");
    $("#dlgCancel").onclick = () => { cerrarDialogo(); res(null); };
    $("#dlgOk").onclick = () => {
      if (!selIds.size && !nuevos.length) return;
      const out = {personIds: Array.from(selIds), nombresNuevos: nuevos.slice()};
      cerrarDialogo();
      res(out);
    };
    pintaChips();
    pintaLista("");
    const inp = $("#dlgBusca");
    if (inp) {
      inp.oninput = () => pintaLista(inp.value);
      inp.addEventListener("keydown", ev => {
        if (ev.key === "Enter") {
          ev.preventDefault();
          ev.stopPropagation();
          if (!inp.value.trim() && (selIds.size || nuevos.length)) {
            $("#dlgOk").click();
            return;
          }
          const primero = $(".dlg-op");
          if (primero) primero.click();
        }
      });
      if (typeof inp.focus === "function") inp.focus();
    }
  });
}

function dlgElegirTiemposRostro({nombrePersona, tiempos = []}) {
  return new Promise(res => {
    _focoPrevioDlg = document.activeElement || null;
    const lista = (tiempos || [])
      .filter(t => t && t.link_id != null && t.time_ms != null && Number(t.time_ms) >= 0)
      .slice()
      .sort((a, b) => Number(a.time_ms) - Number(b.time_ms));
    const esLibre = t => (t.state === "rejected" || t.persona_id == null);
    // Preseleccionar solo los tiempos libres (sin asignar o rechazados) para no quitar
    // tiempos que ya pertenecen a otra persona; el usuario puede cambiar cualquiera libremente.
    const selLids = new Set(lista.filter(esLibre).map(t => Number(t.link_id)));

    const pinta = () => {
      const dl = $(".dlg-list");
      const btnOk = $("#dlgOk");
      if (btnOk) {
        btnOk.textContent = selLids.size === 0
          ? "Asociar sin tiempos"
          : (selLids.size === 1 ? "Asignar 1 tiempo" : `Asignar ${selLids.size} tiempos`);
      }
      if (!dl) return;
      dl.innerHTML = lista.map(t => {
        const lid = Number(t.link_id);
        const on = selLids.has(lid);
        const tsTxt = fmtTs(t.time_ms) || "0:00";
        const estadoTxt = t.state === "rejected"
          ? "rechazado · libre"
          : (t.persona_id != null ? `actualmente: ${t.persona || `Persona ${t.persona_id}`}` : "sin asignar");
        return `<button type="button" class="dlg-op${on ? " sel" : ""}" data-lid="${lid}" aria-pressed="${on}">` +
          `<b>${ic("play")} ${esc(tsTxt)}</b>` +
          `<span>${esc(estadoTxt)}</span>` +
          `${ic(on ? "check" : "plus")}</button>`;
      }).join("");
      $$(".dlg-op", dl).forEach(b => b.onclick = () => {
        const lid = Number(b.dataset.lid);
        if (selLids.has(lid)) selLids.delete(lid);
        else selLids.add(lid);
        pinta();
      });
    };

    const libresN = lista.filter(esLibre).length;
    $("#scrim").innerHTML =
      `<div class="dialog" role="dialog" aria-modal="true"><div class="d-head"><div class="d-ic" style="background:color-mix(in srgb,var(--acc1) 18%,transparent);border-color:color-mix(in srgb,var(--acc1) 40%,transparent);color:var(--acc1)">${ic("film")}</div>` +
      `<div><h3>Elegir tiempos para «${esc(nombrePersona)}»</h3>` +
      `<p>Marca los minutos/segundos del vídeo donde aparece <b>${esc(nombrePersona)}</b>. Las demás personas del vídeo se conservarán intactas.</p></div></div>` +
      `<div class="dlg-ts-tools">` +
      (libresN > 0 ? `<button type="button" class="mini" id="dlgTsLibres">Solo libres (${libresN})</button>` : "") +
      `<button type="button" class="mini" id="dlgTsTodos">Todos (${lista.length})</button>` +
      `<button type="button" class="mini" id="dlgTsNinguno">Ninguno (sin tiempos)</button>` +
      `</div>` +
      `<div class="dlg-list"></div>` +
      `<div class="row"><button type="button" class="btn ghost" id="dlgCancel">Cancelar</button>` +
      `<button type="button" class="btn pri" id="dlgOk"></button></div></div>`;
    $("#scrim").classList.add("on");
    const bLib = $("#dlgTsLibres");
    if (bLib) bLib.onclick = () => { selLids.clear(); lista.filter(esLibre).forEach(t => selLids.add(Number(t.link_id))); pinta(); };
    const bTod = $("#dlgTsTodos");
    if (bTod) bTod.onclick = () => { selLids.clear(); lista.forEach(t => selLids.add(Number(t.link_id))); pinta(); };
    const bNin = $("#dlgTsNinguno");
    if (bNin) bNin.onclick = () => { selLids.clear(); pinta(); };
    $("#dlgCancel").onclick = () => { cerrarDialogo(); res(null); };
    $("#dlgOk").onclick = () => {
      const out = Array.from(selLids);
      cerrarDialogo();
      res(out);
    };
    pinta();
    const okBtn = $("#dlgOk");
    if (okBtn && typeof okBtn.focus === "function") okBtn.focus();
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
   (archivo, mtime, tamaño). Empezar en 320 px reutiliza el caché existente
   en tamaños XS/S/M sin forzar regeneración masiva desde disco. */
const TAMS_THUMB = [320, 480, 640];
function tamPedidoThumbs() {
  const nec = Math.ceil((S.tamThumb || 220) * 1.25);
  return TAMS_THUMB.find(s => s >= nec) || 640;
}

/* Fase 3.2: con thumbs_base (servidor local 127.0.0.1) la miniatura se pide
   directa con <img src=...> y lazy-load nativo del navegador; sin ella se
   conserva el flujo por lotes de api("miniaturas", ...) (data-thumb). */
function attrsThumb(id) {
  if (S.thumbsBase) {
    return `data-th="${id}" src="${S.thumbsBase}${id}?tam=${tamPedidoThumbs()}" loading="lazy" decoding="async"`;
  }
  return `data-thumb="${id}" loading="lazy" decoding="async"`;
}

function attrsThumbFace(id, bbox) {
  if (S.thumbsBase) {
    const faceQ = (Array.isArray(bbox) && bbox.length === 4)
      ? `&face=${bbox.map(v => Math.max(0, Math.round(Number(v) || 0))).join(",")}`
      : "";
    return `data-th="${id}" src="${S.thumbsBase}${id}?tam=320${faceQ}" loading="lazy" decoding="async"`;
  }
  return `data-thumb="${id}" loading="lazy" decoding="async"`;
}

/* Las miniaturas HTTP que fallan por un corte transitorio (scroll rápido o
   cambio de pestaña) se reintentan hasta 2 veces antes de sustituirse por el
   placeholder. Los errores de carga no burbujean: se capturan en fase de captura. */
document.addEventListener("error", ev => {
  const im = ev.target;
  if (!im || im.tagName !== "IMG" || !im.dataset.th) return;
  const intentos = Number(im.dataset.thRetry || 0);
  if (intentos < 2 && im.isConnected) {
    im.dataset.thRetry = String(intentos + 1);
    const baseSrc = (im.getAttribute("src") || "").replace(/[&?]r=\d+$/, "");
    if (baseSrc) {
      const espera = intentos === 0 ? 450 : 1400;
      setTimeout(() => {
        if (!im.isConnected || !im.dataset.th) return;
        const sep = baseSrc.includes("?") ? "&" : "?";
        im.src = `${baseSrc}${sep}r=${intentos + 1}`;
      }, espera);
      return;
    }
  }
  const na = document.createElement("span");
  na.className = "ph-na";
  const ar = im.style && im.style.aspectRatio;
  if (ar) na.style.aspectRatio = ar;  // conserva el hueco reservado
  na.innerHTML = ic("image");
  im.replaceWith(na);
}, true);

function recuperarImagenesRotas(root) {
  if (!root || !root.querySelectorAll) return;
  root.querySelectorAll("img[data-th]").forEach(im => {
    if (im.complete && im.naturalWidth === 0 && im.getAttribute("src")) {
      const baseSrc = (im.getAttribute("src") || "").replace(/[&?]r=\d+$/, "");
      if (!baseSrc) return;
      const r = Number(im.dataset.thRetry || 0) + 1;
      im.dataset.thRetry = String(Math.min(r, 2));
      const sep = baseSrc.includes("?") ? "&" : "?";
      im.src = `${baseSrc}${sep}r=${r}`;
    }
  });
}

/* Miniaturas sin dimensiones guardadas en el catálogo (p. ej. añadidas con
   «Añadir carpeta» anterior): en cuanto carga la miniatura real (que ya
   respeta la orientación EXIF), ajustamos su aspect-ratio natural para que
   nunca se recorte a 4:3 ni 16:9. */
document.addEventListener("load", ev => {
  const im = ev.target;
  if (!im || im.tagName !== "IMG" || !im.dataset || im.dataset.arAuto !== "1") return;
  const nw = im.naturalWidth || 0, nh = im.naturalHeight || 0;
  if (nw <= 0 || nh <= 0) return;
  delete im.dataset.arAuto;
  if (im.style) im.style.aspectRatio = `${nw}/${nh}`;
  const fig = im.closest && im.closest(".ph");
  const fid = fig && fig.dataset ? Number(fig.dataset.id) : 0;
  if (fid) {
    const it = (S.itemsPorId && S.itemsPorId.get(fid)) || (Array.isArray(S.items) && S.items.find(x => x.id === fid));
    if (it && !(it.ancho > 0 && it.alto > 0)) {
      const viejoInv = invAr(it);
      it.ancho = nw;
      it.alto = nh;
      const mcol = fig && fig.closest ? fig.closest(".mcol") : null;
      if (galeriaCols && mcol && mcol.parentElement) {
        const grid = mcol.parentElement;
        const k = Array.prototype.indexOf.call(grid.children, mcol);
        if (k >= 0 && k < galeriaCols.sumAr.length) {
          galeriaCols.sumAr[k] += (nh / nw) - viejoInv;
          sincronizarAlturas();
        }
      }
    }
  }
}, true);
const TAM_PRESETS = [["XS", 110], ["S", 160], ["M", 220], ["L", 320], ["XL", 440]];
const TAM_POR_VISTA_KEY = "visionai.tamPorVista";
const GRID_POR_VISTA_KEY = "visionai.gridPorVista";

function claveEstiloVista(vista = S.vista) {
  if (vista === "carpetas") return (S.fm && S.fm.ruta) ? "carpetas_abierta" : "carpetas_indice";
  if (vista === "albumes") return S.alb.abierto ? "albumes_abierto" : "albumes_indice";
  if (vista === "personas") return S.pers.abierta ? "personas_abierta" : "personas_indice";
  return vista || "galeria";
}

function _contEstiloActual(vista = S.vista) {
  if (vista === "carpetas") return $("#v-carpetas") || document;
  if (vista === "albumes") return (S.alb.abierto ? $("#albAbiertaVista") : $("#albIndiceVista")) || $("#v-albumes");
  if (vista === "personas") return (S.pers.abierta ? $("#persAbiertaVista") : $("#persIndiceVista")) || $("#v-personas");
  return $("#v-" + vista) || document;
}

function _cargarEstilosPorVista(baseTam = 220) {
  S.tamThumbBase = Math.max(90, Math.min(520, Math.round(Number(baseTam) || 220)));
  try {
    if (window.localStorage) {
      const rawTam = localStorage.getItem(TAM_POR_VISTA_KEY);
      if (rawTam) {
        const parsed = JSON.parse(rawTam);
        if (parsed && typeof parsed === "object") S.tamPorVista = parsed;
      }
      const rawGrid = localStorage.getItem(GRID_POR_VISTA_KEY);
      if (rawGrid) {
        const parsedG = JSON.parse(rawGrid);
        if (parsedG && typeof parsedG === "object") S.gridPorVista = parsedG;
      } else {
        const legacyGp = localStorage.getItem("visionai.gridPerfecto");
        if (legacyGp === "1") S.gridPorVista = {galeria: true};
      }
    }
  } catch (_) {}
}

function _guardarEstilosPorVista() {
  try {
    if (window.localStorage) {
      localStorage.setItem(TAM_POR_VISTA_KEY, JSON.stringify(S.tamPorVista || {}));
      localStorage.setItem(GRID_POR_VISTA_KEY, JSON.stringify(S.gridPorVista || {}));
    }
  } catch (_) {}
}

function sincronizarEstiloVista(vista = S.vista) {
  const clave = claveEstiloVista(vista);
  const rawN = (S.tamPorVista && S.tamPorVista[clave] != null) ? S.tamPorVista[clave] : S.tamThumbBase;
  const n = Math.max(90, Math.min(520, Math.round(Number(rawN) || 220)));
  S.tamThumb = n;
  const gp = !!(S.gridPorVista && S.gridPorVista[clave]);
  S.gridPerfecto = gp;
  const de = document.documentElement;
  if (de && de.style) de.style.setProperty("--thumb-w", n + "px");
  if (document.body && document.body.classList) {
    document.body.classList.toggle("grid-perfecto", gp);
  }
  const cont = _contEstiloActual(vista);
  if (cont && cont.querySelectorAll) {
    cont.querySelectorAll('[data-rol="tamRange"]').forEach(rng => { if (Number(rng.value) !== n) rng.value = String(n); });
    cont.querySelectorAll('[data-rol="tamVal"]').forEach(el => { el.textContent = `${n} px`; });
    cont.querySelectorAll('[data-accion="tam-preset"]').forEach(b => {
      const pv = Number(b.dataset.v || 0);
      b.classList.toggle("on", Math.abs(pv - n) <= 15);
    });
    cont.querySelectorAll('[data-accion="grid-perfecto-toggle"]').forEach(b => {
      b.classList.toggle("on", gp);
      b.textContent = gp ? "Cuadrícula ✓" : "Cuadrícula";
    });
  }
}

function aplicarTamThumb(v, guardar = false) {
  /* Rango ampliado [90, 520] px, independiente por cada categoría/sección. */
  const n = Math.max(90, Math.min(520, Math.round(Number(v) || 220)));
  const clave = claveEstiloVista();
  S.tamThumb = n;
  if (!S.tamPorVista) S.tamPorVista = {};
  S.tamPorVista[clave] = n;
  _guardarEstilosPorVista();
  const de = document.documentElement;
  if (de && de.style) de.style.setProperty("--thumb-w", n + "px");
  const cont = _contEstiloActual(S.vista);
  const raizUi = (cont && cont.querySelectorAll && cont.querySelector('[data-rol="tamRange"]')) ? cont : document;
  raizUi.querySelectorAll('[data-rol="tamRange"]').forEach(rng => { if (Number(rng.value) !== n) rng.value = String(n); });
  raizUi.querySelectorAll('[data-rol="tamVal"]').forEach(el => { el.textContent = `${n} px`; });
  raizUi.querySelectorAll('[data-accion="tam-preset"]').forEach(b => {
    const pv = Number(b.dataset.v || 0);
    b.classList.toggle("on", Math.abs(pv - n) <= 15);
  });
  if (guardar && clave === "galeria") api("guardar_ajustes", S.tema, S.modo, n).catch(() => {});
  /* Refluir únicamente la vista activa para mantener tamaños 100 % independientes. */
  if (S.vista === "galeria") refluirGaleria();
  else if (S.vista === "carpetas") refluirCarpetas();
  else if (S.vista === "albumes") refluirAlbum();
  else if (S.vista === "personas") refluirPersona();
  else if (S.vista === "papelera") refluirPapelera();
  const secAct = $("#v-" + S.vista);
  if (secAct && window.VisionAIVirtual && typeof window.VisionAIVirtual.reagruparVgrids === "function") {
    window.VisionAIVirtual.reagruparVgrids(secAct);
  }
  // Recalibrar la altura reservada de scroll si cambió el tamaño de columnas
  if (S.vista === "galeria" && !(S.filtros.orden === "tematica" && !S.filtros.categoria)) {
    actualizarReservaScroll($("#v-galeria"), "grid", S.items.length, S.total, true);
  }
  else if (S.vista === "albumes" && S.alb.abierto) actualizarReservaScroll($("#albAbiertaVista") || $("#v-albumes"), "grid-album", S.alb.items.length, S.alb.total, true);
  else if (S.vista === "personas" && S.pers.abierta) actualizarReservaScroll($("#persAbiertaVista") || $("#v-personas"), "grid-persona", S.pers.items.length, S.pers.total, true);
  else if (S.vista === "papelera") actualizarReservaScroll($("#v-papelera"), "grid-papelera", S.pap.items.length, S.pap.total, true);
}

function sliderTamHtml(etiqueta = "Tamaño de las miniaturas", conCuadricula = false) {
  const presets = TAM_PRESETS.map(([lbl, px]) =>
    `<button type="button" class="gt-p ${Math.abs(px - S.tamThumb) <= 15 ? "on" : ""}" data-accion="tam-preset" data-v="${px}" title="${px} px">${lbl}</button>`
  ).join("");
  const btnGrid = conCuadricula
    ? `<button type="button" class="gt-p ${S.gridPerfecto ? "on" : ""}" data-accion="grid-perfecto-toggle" title="${S.gridPerfecto ? "Cambiar a proporción real (masonry)" : "Organizar en cuadrícula perfecta uniforme"}">${S.gridPerfecto ? "Cuadrícula ✓" : "Cuadrícula"}</button>`
    : "";
  return `<div class="galeria-tam">` +
    btnGrid +
    `<span class="gt-ic" title="${esc(etiqueta)}">${ic("sliders")}</span>` +
    `<span class="gt-presets">${presets}</span>` +
    `<input type="range" class="gt-range" min="90" max="520" step="1" ` +
    `value="${S.tamThumb}" data-rol="tamRange" aria-label="${esc(etiqueta)}">` +
    `<span class="gt-val" data-rol="tamVal">${S.tamThumb} px</span>` +
    `</div>`;
}

function cablearSliderTam(sec) {
  if (!sec || !sec.querySelector) return;
  const rng = sec.querySelector('[data-rol="tamRange"]');
  if (!rng) return;
  rng.addEventListener("input", () => aplicarTamThumb(Number(rng.value)));
  rng.addEventListener("change", () => aplicarTamThumb(Number(rng.value), true));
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
  if (S.thumbsBase || !elemento || !elemento.querySelectorAll) return;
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
/* ---- barra de título nativa (DWM) sigue al tema ---------------------------
   Paleta opaca exacta (--app-bg) por (tema, modo): nunca lee getComputedStyle
   de `.topbar`, porque en temas con gradiente/transparencia (Liquid Glass,
   Aurora, Vaporwave) o durante la transición CSS de 420 ms devolvía rgba(0,0,0,0)
   o el color del tema anterior, pintando la barra en negro sobre temas claros. */
const COLORES_BARRA_TITULO = {
  "aurora:oscuro":    "#1A1626",
  "aurora:claro":     "#F4F0E7",
  "vaporwave:oscuro": "#0d0221",
  "vaporwave:claro":  "#F7F2FB",
  "neu:oscuro":       "#26292F",
  "neu:claro":        "#e0e5ec",
  "hneu:oscuro":      "#1A0000",
  "hneu:claro":       "#E4DCD2",
  "glass:oscuro":     "#080B12",
  "glass:claro":      "#EEF2F7",
};

function pintarTituloBarra() {
  try {
    const modo = S.modo === "claro" ? "claro" : "oscuro";
    const hex = COLORES_BARRA_TITULO[`${S.tema}:${modo}`]
      || (modo === "claro" ? "#F4F0E7" : "#1A1626");
    const r = parseInt(hex.slice(1, 3), 16);
    const g = parseInt(hex.slice(3, 5), 16);
    const b = parseInt(hex.slice(5, 7), 16);
    api("pintar_titulo", (b << 16) | (g << 8) | r, modo !== "claro").catch(() => {});
  } catch (e) { /* best-effort: sin ventana nativa no pasa nada */ }
}

let _temaTransT = null;
function transicionTema() {
  try {
    if (!document.body || !document.body.classList) return;
    document.body.classList.add("tema-transicion");
    clearTimeout(_temaTransT);
    _temaTransT = setTimeout(() => {
      if (document.body && document.body.classList) document.body.classList.remove("tema-transicion");
    }, 460);
  } catch (_) {}
}

function revelarApp() {
  try {
    const b = document.body;
    if (!b || !b.classList) return;
    const mostrar = () => {
      b.classList.remove("arrancando");
      b.classList.add("listo");
    };
    if (typeof requestAnimationFrame === "function") {
      requestAnimationFrame(() => requestAnimationFrame(mostrar));
    } else {
      mostrar();
    }
  } catch (_) {}
}

function aplicarTema(t) {
  S.tema = t;
  if (document.body && document.body.dataset) document.body.dataset.th = t;
  try { if (window.localStorage) localStorage.setItem("visionai_tema", t); } catch (_) {}
  $$("#dotsTemas .dot-th").forEach(b => b.classList.toggle("on", b.dataset.tema === t));
  pintarTituloBarra();
}
function aplicarModo(m) {
  S.modo = m;
  if (document.body && document.body.classList) document.body.classList.toggle("light", m === "claro");
  try { if (window.localStorage) localStorage.setItem("visionai_modo", m); } catch (_) {}
  const sol = $("#icSol"); if (sol) sol.hidden = m !== "oscuro";   // en oscuro se ofrece el sol
  const luna = $("#icLuna"); if (luna) luna.hidden = m !== "claro";
  pintarTituloBarra();
}
function sincronizarAjustesTemaYModo() {
  const sec = $("#v-ajustes");
  if (!sec || !sec.children.length) return;
  $$(".tema-card", sec).forEach(b => b.classList.toggle("on", b.dataset.v === S.tema));
  $$('[data-accion="ajuste-modo"]', sec).forEach(b => b.classList.toggle("on", b.dataset.v === S.modo));
  const nota = $("#ajTemaNota");
  if (nota) {
    const tObj = (window.VisionAIThemes && window.VisionAIThemes.buscarTema(S.tema, TEMAS_INFO)) || null;
    const tInfo = (typeof TEMAS_INFO !== "undefined" ? TEMAS_INFO.find(t => t[0] === S.tema) : null);
    nota.textContent = `VisionAI Studio 3 · Tema actual: ${(tObj && tObj.nombre) || (tInfo && tInfo[1]) || S.tema}.`;
  }
}
async function setTema(t) { transicionTema(); aplicarTema(t); sincronizarAjustesTemaYModo(); await api("guardar_ajustes", t, S.modo).catch(() => {}); }
async function setModo(m) { transicionTema(); aplicarModo(m); sincronizarAjustesTemaYModo(); await api("guardar_ajustes", S.tema, m).catch(() => {}); }

/* ---- navegación -------------------------------------------------------------- */
function pintaNav() {
  const e = S.estado; if (!e) return;
  const g = $("#cntGaleria"); if (g) g.textContent = (e.fotos || 0) + (e.videos || 0) ? num((e.fotos || 0) + (e.videos || 0)) : "";
  const al = $("#cntAlbumes"); if (al) al.textContent = e.albumes || "";
  const pe = $("#cntPersonas"); if (pe) pe.textContent = e.personas || "";
  const pa = $("#cntPapelera"); if (pa) pa.textContent = e.papelera || "";
  const mj = $("#cntMejorar");
  if (mj) {
    const act = (S.mej.cola || []).filter(j => j.estado === "corriendo" || j.estado === "en_cola" || j.estado === "pausado").length;
    mj.textContent = act ? String(act) : "";
  }
  const bd = $("#badgeDups");
  if (bd) {
    if (e.duplicados > 0) { bd.hidden = false; bd.textContent = num(e.duplicados); }
    else bd.hidden = true;
  }
  const br = $("#bibliotecaResumen");
  const bp = $("#bibliotecaPeso");
  const blq = $("#bloqueBiblioteca");
  const txtConteo = `${num(e.fotos || 0)} fotos · ${num(e.videos || 0)} vídeos`;
  let txtPeso = "";
  if (e.bytes_total != null && Number(e.bytes_total) >= 0) {
    const b = Number(e.bytes_total);
    const gb = b / (1024 * 1024 * 1024);
    txtPeso = gb >= 0.05
      ? `${gb.toLocaleString("es-ES", {minimumFractionDigits: 1, maximumFractionDigits: 2})} GB`
      : `${bytes(b)} (0,0 GB)`;
  }
  if (br) br.textContent = txtConteo;
  if (bp) {
    bp.textContent = txtPeso ? `${txtPeso} en total` : "";
    bp.hidden = !txtPeso;
  }
  if (blq) blq.title = txtPeso ? `Biblioteca local · ${txtConteo} · ${txtPeso}` : `Biblioteca local · ${txtConteo}`;
}

async function go(vista, filtrosParcial = null, ctxNombre = null, forzar = false) {
  let irASeccionIndexar = false;
  if (vista === "indexar") {
    vista = "ajustes";
    irASeccionIndexar = true;
  }
  const cambiaFiltro = filtrosParcial !== null || ctxNombre !== null;
  if (filtrosParcial !== null) {
    S.filtros = Object.assign({q: "", categoria: null, etiqueta: null, album_id: null,
      persona_id: null, favorito: false, video: false, imagen: false, orden: "recientes"}, filtrosParcial);
  }
  if (ctxNombre !== null || filtrosParcial !== null) {
    S.ctxNombre = ctxNombre;
  }
  const midEl = $("#mid");
  if (S.vista !== vista) {
    // Guardar exactamente dónde estaba el usuario e hibernar los bloques DOM de la
    // pestaña que deja para liberar RAM y texturas decodificadas en segundo plano.
    if (midEl) S.scrolls[S.vista] = midEl.scrollTop;
    const secAnt = $("#v-" + S.vista);
    if (secAnt && window.VisionAIVirtual) window.VisionAIVirtual.hibernarVista(secAnt);
    soltarScrollInfinito();
    ++renderVisor;
    // Al cambiar de pestaña, limpiar la selección para que la barra flotante
    // nunca se quede superpuesta sobre otra vista.
    S.sel.clear();
    S.persSel.clear();
    S.pers.modoSel = false;
    S.carp.sel.clear();
    S.carp.modoSel = false;
    S.alb.sel.clear();
    S.alb.modoSel = false;
    if (vista !== "galeria") {
      S.mej.pickMode = false;
      S.modoSel = false;
    } else if (!S.mej.pickMode) {
      S.modoSel = false;
    }
    if (vista !== "mejorar" && document.body && document.body.classList) {
      document.body.classList.remove("mej-expandido");
    }
    if (S.vista === "carpetas" && vista !== "carpetas" && typeof detenerVigilanciaCarpetas === "function") {
      detenerVigilanciaCarpetas();
    }
  }
  S.vista = vista;
  if (vista === "carpetas" && typeof iniciarVigilanciaCarpetas === "function") {
    iniciarVigilanciaCarpetas();
  }
  sincronizarEstiloVista(vista);
  pintaSel();
  pintaSelPers();
  pintaSelCarp();
  if (typeof pintaSelFm === "function") pintaSelFm();
  pintaSelAlb();
  $$("#nav a").forEach(a => a.classList.toggle("on", a.dataset.vista === vista));
  $$(".vista").forEach(s => s.classList.toggle("on", s.id === "v-" + vista));

  const sec = $("#v-" + vista);
  const puedeRestaurar = !forzar && !cambiaFiltro && !S.mej.pickMode
    && S.vistasCargadas.has(vista) && !S.vistasSucias.has(vista)
    && sec && sec.children && sec.children.length > 0;

  if (puedeRestaurar) {
    // Restaurar flags de paginación e índice O(1) de la vista recuperada
    paginaGaleria = null;
    if (typeof paginaCarpeta !== "undefined") paginaCarpeta = false;
    if (typeof paginaAlbum !== "undefined") paginaAlbum = false;
    if (typeof paginaPersona !== "undefined") paginaPersona = false;
    if (typeof paginaPapelera !== "undefined") paginaPapelera = false;
    if (vista === "galeria") {
      galeriaLista = true;
      S.itemsPorId = new Map((S.items || []).map(it => [it.id, it]));
    } else if (vista === "carpetas" && S.carp.abierta) {
      S.itemsPorId = new Map((S.carp.items || []).map(it => [it.id, it]));
    } else if (vista === "albumes" && S.alb.abierto) {
      S.itemsPorId = new Map((S.alb.items || []).map(it => [it.id, it]));
    } else if (vista === "personas" && S.pers.abierta) {
      S.itemsPorId = new Map((S.pers.items || []).map(it => [it.id, it]));
    } else if (vista === "papelera") {
      S.itemsPorId = new Map((S.pap.items || []).map(it => [it.id, it]));
    }
    const y = Number(S.scrolls[vista] || 0);
    if (midEl) midEl.scrollTop = y;
    const btnTop = $("#btnSubirArriba");
    if (btnTop) btnTop.hidden = y < 360;
    observarThumbs(sec);
    recuperarImagenesRotas(sec);
    const contScroll = (vista === "carpetas")
      ? (S.carp.abierta ? ($("#carpAbiertaVista") || sec) : ($("#carpIndiceVista") || sec))
      : (vista === "albumes")
        ? (S.alb.abierto ? ($("#albAbiertaVista") || sec) : ($("#albIndiceVista") || sec))
        : (vista === "personas")
          ? (S.pers.abierta ? ($("#persAbiertaVista") || sec) : ($("#persIndiceVista") || sec))
          : sec;
    observarScrollInfinito(contScroll);
    if (window.VisionAIVirtual) window.VisionAIVirtual.actualizarVista(contScroll, true);
    if (_huecoScrollSentinel() >= 0) programarCatchupScroll();
    if (vista === "galeria" && S.filtros.orden === "tematica") observarSeccionesTematica(sec);
    if (vista === "mejorar") pintaBannerEstadoMejora();
    if (vista === "carpetas" && typeof fmComprobarCambiosDisco === "function") {
      fmComprobarCambiosDisco({ desdeFoco: true, silencioso: true }).catch(() => {});
    }
    renderRight();
  } else {
    S.vistasSucias.delete(vista);
    if (midEl) midEl.scrollTop = 0;
    const btnTop = $("#btnSubirArriba");
    if (btnTop) btnTop.hidden = true;
    await renderVista();
    S.vistasCargadas.add(vista);
  }
  if (irASeccionIndexar) {
    const target = $("#ajSeccionIndexar");
    if (target && target.scrollIntoView) target.scrollIntoView({behavior: "smooth", block: "start"});
  }
  registrarHistorialNav();
}

/* ==================== HISTORIAL ATRÁS / ADELANTE (BOTONES LATERALES DEL RATÓN) ==================== */
function _capturarEstadoNav() {
  return {
    vista: S.vista || "galeria",
    fmRuta: (S.fm && S.fm.ruta) ? String(S.fm.ruta) : "",
    persAbierta: (S.pers && S.pers.abierta) ? { id: Number(S.pers.abierta.id), nombre: S.pers.abierta.nombre } : null,
    albAbierto: (S.alb && S.alb.abierto) ? { id: Number(S.alb.abierto.id), nombre: S.alb.abierto.nombre } : null,
  };
}

function _claveEstadoNav(e) {
  if (!e) return "";
  const r = e.vista === "carpetas" ? e.fmRuta : "";
  const p = (e.vista === "personas" && e.persAbierta) ? String(e.persAbierta.id) : "";
  const a = (e.vista === "albumes" && e.albAbierto) ? String(e.albAbierto.id) : "";
  return `${e.vista}|${r}|${p}|${a}`;
}

function registrarHistorialNav() {
  const h = S.navHist;
  if (!h || h.restaurando) return;
  const est = _capturarEstadoNav();
  const clave = _claveEstadoNav(est);
  const actual = h.idx >= 0 ? h.stack[h.idx] : null;
  if (actual && _claveEstadoNav(actual) === clave) return;
  if (h.idx < h.stack.length - 1) h.stack = h.stack.slice(0, h.idx + 1);
  h.stack.push(est);
  if (h.stack.length > 100) h.stack.shift();
  h.idx = h.stack.length - 1;
  try {
    if (typeof history !== "undefined" && history.pushState) {
      if (h.idx === 0) history.replaceState({ visionaiNavIdx: 0 }, "");
      else history.pushState({ visionaiNavIdx: h.idx }, "");
    }
  } catch (_) {}
}

async function _aplicarEstadoHistorial(est) {
  if (!est) return;
  const h = S.navHist;
  h.restaurando = true;
  try {
    if (est.vista === "carpetas") {
      if (S.vista !== "carpetas") await go("carpetas", null, null, false);
      if (typeof fmCargar === "function") {
        const rutaActual = (S.fm && S.fm.ruta) || "";
        if (rutaActual !== (est.fmRuta || "")) {
          await fmCargar(est.fmRuta || "", false);
        }
      }
      return;
    }
    if (est.vista === "personas") {
      const prevId = (S.pers.abierta && Number(S.pers.abierta.id)) || null;
      const nextId = (est.persAbierta && Number(est.persAbierta.id)) || null;
      S.pers.abierta = est.persAbierta ? { id: est.persAbierta.id, nombre: est.persAbierta.nombre } : null;
      if (prevId !== nextId) { S.pers.items = []; S.pers.total = 0; }
      if (S.vista !== "personas") {
        await go("personas", null, null, prevId !== nextId);
      } else if (prevId !== nextId) {
        sincronizarEstiloVista("personas");
        S.sel.clear();
        pintaSel();
        await renderPersonas(() => S.vista === "personas");
        renderRight();
      }
      return;
    }
    if (est.vista === "albumes") {
      const prevId = (S.alb.abierto && Number(S.alb.abierto.id)) || null;
      const nextId = (est.albAbierto && Number(est.albAbierto.id)) || null;
      S.alb.abierto = est.albAbierto ? { id: est.albAbierto.id, nombre: est.albAbierto.nombre } : null;
      if (prevId !== nextId) { S.alb.items = []; S.alb.total = 0; }
      if (S.vista !== "albumes") {
        await go("albumes", null, null, prevId !== nextId);
      } else if (prevId !== nextId) {
        sincronizarEstiloVista("albumes");
        S.sel.clear();
        pintaSel();
        await renderAlbumes(() => S.vista === "albumes");
        renderRight();
      }
      return;
    }
    await go(est.vista, null, null, false);
  } finally {
    h.restaurando = false;
  }
}

async function navegarHistorialAtras(desdePopstate = false) {
  const h = S.navHist;
  const ahora = Date.now();
  if (!desdePopstate && (ahora - h.ultimoTs) < 60) return;
  h.ultimoTs = ahora;
  if ($("#scrim") && $("#scrim").classList && $("#scrim").classList.contains("on")) {
    const c = $("#dlgCancel");
    if (c) c.click();
    else cerrarDialogo();
    return;
  }
  if ($("#visor") && $("#visor").classList && $("#visor").classList.contains("on")) {
    if (S.visorDibujandoRostro) _actualizarModoDibujoRostro(false);
    cerrarVisor();
    return;
  }
  if (h.idx > 0) {
    h.idx -= 1;
    await _aplicarEstadoHistorial(h.stack[h.idx]);
    return;
  }
  // Respaldo natural cuando estamos al inicio del historial pero dentro de un nivel hijo
  if (S.vista === "carpetas" && S.fm && S.fm.ruta && S.fm.datos && S.fm.datos.padre !== null && typeof fmCargar === "function") {
    await fmCargar(S.fm.datos.padre || "", false);
  } else if (S.vista === "personas" && S.pers.abierta) {
    S.pers.abierta = null;
    S.pers.items = []; S.pers.total = 0;
    sincronizarEstiloVista("personas");
    await renderPersonas(() => S.vista === "personas");
    renderRight();
  } else if (S.vista === "albumes" && S.alb.abierto) {
    S.alb.abierto = null;
    S.alb.items = []; S.alb.total = 0;
    sincronizarEstiloVista("albumes");
    await renderAlbumes(() => S.vista === "albumes");
    renderRight();
  }
}

async function navegarHistorialAdelante(desdePopstate = false) {
  const h = S.navHist;
  const ahora = Date.now();
  if (!desdePopstate && (ahora - h.ultimoTs) < 60) return;
  h.ultimoTs = ahora;
  if ($("#scrim") && $("#scrim").classList && $("#scrim").classList.contains("on")) return;
  if ($("#visor") && $("#visor").classList && $("#visor").classList.contains("on")) return;
  if (h.idx >= 0 && h.idx < h.stack.length - 1) {
    h.idx += 1;
    await _aplicarEstadoHistorial(h.stack[h.idx]);
  }
}

function instalarBotonesNavegacionMouse() {
  if (typeof window === "undefined" || !window.addEventListener) return;
  // Bloquear mousedown/auxclick de los botones laterales (3 = Atrás, 4 = Adelante) para evitar
  // que WebView2 dispare su navegación nativa fuera de la SPA.
  for (const evNom of ["mousedown", "auxclick"]) {
    window.addEventListener(evNom, ev => {
      if (ev.button === 3 || ev.button === 4) {
        ev.preventDefault();
        ev.stopPropagation();
      }
    }, true);
  }
  window.addEventListener("mouseup", ev => {
    if (ev.button === 3) {
      ev.preventDefault();
      ev.stopPropagation();
      navegarHistorialAtras(false);
    } else if (ev.button === 4) {
      ev.preventDefault();
      ev.stopPropagation();
      navegarHistorialAdelante(false);
    }
  }, true);
  // Respaldo Win32 WM_APPCOMMAND en WebView2: si el SO ejecuta history.back/forward directamente
  window.addEventListener("popstate", ev => {
    const h = S.navHist;
    if (!h || h.restaurando) return;
    if ((Date.now() - h.ultimoTs) < 120) return;
    if ($("#scrim") && $("#scrim").classList && $("#scrim").classList.contains("on")) {
      h.ultimoTs = Date.now();
      const c = $("#dlgCancel");
      if (c) c.click();
      else cerrarDialogo();
      try { history.pushState({ visionaiNavIdx: h.idx }, ""); } catch (_) {}
      return;
    }
    if ($("#visor") && $("#visor").classList && $("#visor").classList.contains("on")) {
      h.ultimoTs = Date.now();
      if (S.visorDibujandoRostro) _actualizarModoDibujoRostro(false);
      cerrarVisor();
      try { history.pushState({ visionaiNavIdx: h.idx }, ""); } catch (_) {}
      return;
    }
    const st = ev && ev.state;
    if (st && typeof st.visionaiNavIdx === "number" && st.visionaiNavIdx >= 0 && st.visionaiNavIdx < h.stack.length) {
      h.ultimoTs = Date.now();
      h.idx = st.visionaiNavIdx;
      _aplicarEstadoHistorial(h.stack[h.idx]);
    }
  });
}
function marcarOtrasVistasSucias(vistas = null) {
  const lista = vistas || ["galeria", "carpetas", "albumes", "personas", "duplicados", "papelera", "informe", "ajustes"];
  for (const v of lista) {
    if (v !== S.vista && S.vistasCargadas.has(v)) S.vistasSucias.add(v);
  }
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
  const midEl = $("#mid");
  const prevScroll = (!cargando && midEl) ? midEl.scrollTop : null;
  const teniaContenido = !!(sec && sec.children && sec.children.length);
  // Evitar parpadeo en blanco: solo mostrar «Cargando…» si la sección aún estaba vacía,
  // y no soltar miniaturas visibles antes de tener el nuevo contenido listo.
  if (cargando && !teniaContenido) {
    soltarThumbs(sec);
    if (window.VisionAIVirtual) window.VisionAIVirtual.limpiarContenedor(sec);
    sec.innerHTML = `<div class="empty"><b>Cargando…</b></div>`;
  }
  if (v === "duplicados") soltarDups();
  soltarScrollInfinito();
  if (v === "galeria") {
    galeriaLista = false;
    paginaGaleria = null;
  }
  pintaSelPers();  // la barra de selección de personas solo vive en su vista
  pintaSelCarp();  // la barra de selección de carpetas solo vive en el índice de Carpetas
  if (typeof pintaSelFm === "function") pintaSelFm();
  pintaSelAlb();   // la barra de selección de álbumes solo vive en el índice de Álbumes
  const renderers = {
    inicio: renderInicio,
    indexar: renderIndexar,
    mejorar: typeof renderMejorar === "function" ? renderMejorar : () => {},
    galeria: renderGaleria,
    carpetas: renderCarpetas,
    albumes: renderAlbumes,
    personas: typeof renderPersonas === "function" ? renderPersonas : () => {},
    duplicados: renderDuplicados,
    papelera: renderPapelera,
    informe: renderInforme,
    ajustes: typeof renderAjustes === "function" ? renderAjustes : () => {},
  };
  try { await (renderers[v] || renderInicio)(vigente); }
  catch (e) { if (vigente()) sec.innerHTML = vacio("alert", "Error al mostrar esta vista", String((e && e.message) || e)); }
  if (!vigente()) return;
  S.vistasCargadas.add(v);
  if (prevScroll != null && midEl) midEl.scrollTop = prevScroll;
  observarThumbs(sec);
  renderRight();
}

/* ---------------- Actualizaciones quirúrgicas en sitio (sin recargar) ----------------
   Evitan reiniciar la vista ni mover el scroll cuando el usuario realiza varios
   cambios seguidos (papelera, favoritos, rechazar rostro, restaurar, desvincular). */
function _restaurarIndiceScroll(contInd, yGuardado, selectorAncla = null, offsetAncla = null, coincideFn = null) {
  const midEl = $("#mid");
  const y = Math.max(0, Number(yGuardado || 0));
  if (midEl && midEl.style) midEl.style.overflowAnchor = "none";
  if (midEl) midEl.scrollTop = y;
  if (window.VisionAIVirtual) window.VisionAIVirtual.actualizarVista(contInd, true);
  const ajustar = () => {
    if (!midEl || !contInd || contInd.hidden) return;
    let elAncla = selectorAncla ? contInd.querySelector(selectorAncla) : null;
    if (!elAncla && coincideFn && window.VisionAIVirtual && typeof window.VisionAIVirtual.ubicarItem === "function") {
      if (window.VisionAIVirtual.ubicarItem(contInd, coincideFn)) {
        elAncla = selectorAncla ? contInd.querySelector(selectorAncla) : null;
      }
    }
    if (elAncla && offsetAncla != null && typeof elAncla.getBoundingClientRect === "function" && typeof midEl.getBoundingClientRect === "function") {
      const actual = elAncla.getBoundingClientRect().top - midEl.getBoundingClientRect().top;
      const delta = Math.round(actual - offsetAncla);
      if (Math.abs(delta) > 2) {
        midEl.scrollTop = Math.max(0, midEl.scrollTop + delta);
        if (window.VisionAIVirtual) window.VisionAIVirtual.actualizarVista(contInd, true);
      }
    } else {
      midEl.scrollTop = y;
    }
    const btnTop = $("#btnSubirArriba");
    if (btnTop) btnTop.hidden = midEl.scrollTop < 360;
  };
  ajustar();
  if (typeof requestAnimationFrame === "function") {
    requestAnimationFrame(() => {
      ajustar();
      if (midEl && midEl.style) midEl.style.overflowAnchor = "";
    });
  } else if (midEl && midEl.style) {
    midEl.style.overflowAnchor = "";
  }
}

function _rebalancearGridTrasQuitar(quitarSet = null) {
  const midEl = $("#mid");
  const prevY = midEl ? midEl.scrollTop : 0;
  let grid = null, lista = null, renderFn = figFoto, cont = null, idGrid = "";
  if (S.vista === "galeria") {
    grid = $("#grid"); lista = S.items; cont = $("#v-galeria"); idGrid = "grid";
  } else if (S.vista === "carpetas" && S.carp.abierta) {
    grid = $("#grid-carpeta"); lista = S.carp.items; cont = $("#carpAbiertaVista") || $("#v-carpetas"); idGrid = "grid-carpeta";
  } else if (S.vista === "albumes" && S.alb.abierto) {
    grid = $("#grid-album"); lista = S.alb.items; cont = $("#albAbiertaVista") || $("#v-albumes"); idGrid = "grid-album";
  } else if (S.vista === "personas" && S.pers.abierta) {
    grid = $("#grid-persona"); lista = S.pers.items; cont = $("#persAbiertaVista") || $("#v-personas"); idGrid = "grid-persona";
  } else if (S.vista === "papelera") {
    grid = $("#grid-papelera"); lista = S.pap.items; renderFn = figFotoPapelera; cont = $("#v-papelera"); idGrid = "grid-papelera";
  }
  if (grid && quitarSet && window.VisionAIScroll && window.VisionAIScroll.quitarItems(grid, quitarSet)) {
    return;
  }
  if (!grid || !esModoColumnas(grid) || !Array.isArray(lista)) return;
  const W = grid.clientWidth || anchoMedible(idGrid);
  if (!W) return;
  if (!lista.length) {
    if (window.VisionAIVirtual) window.VisionAIVirtual.limpiarGrid(idGrid);
    grid.innerHTML = "";
    return;
  }
  const n = numColumnas(W);
  const nuevoEstado = _redistribuirEn(grid, n, W, lista, renderFn);
  if (idGrid === "grid") galeriaCols = nuevoEstado;
  else if (idGrid === "grid-carpeta") carpCols = nuevoEstado;
  else if (idGrid === "grid-album") albCols = nuevoEstado;
  else if (idGrid === "grid-persona") persCols = nuevoEstado;
  else if (idGrid === "grid-papelera") papCols = nuevoEstado;
  if (midEl) {
    midEl.scrollTop = Math.min(prevY, Math.max(0, midEl.scrollHeight - midEl.clientHeight));
  }
  if (cont) {
    const totalAct = idGrid === "grid" ? S.total
      : (idGrid === "grid-carpeta" ? S.carp.total
        : (idGrid === "grid-album" ? S.alb.total
          : (idGrid === "grid-persona" ? S.pers.total : S.pap.total)));
    actualizarReservaScroll(cont, idGrid, lista.length, totalAct, true);
    observarThumbs(grid, cont);
    if (window.VisionAIVirtual) window.VisionAIVirtual.actualizarVista(cont, true);
  }
}

function quitarItemsEnSitio(ids) {
  const quitar = new Set((ids || []).map(Number).filter(n => !isNaN(n)));
  if (!quitar.size) return;
  for (const id of quitar) {
    S.sel.delete(id);
    S.itemsPorId.delete(id);
    _visorCacheLimpiar(id);
  }
  const sec = $("#v-" + S.vista);
  if (sec) {
    quitar.forEach(id => {
      sec.querySelectorAll(`.ph[data-id="${id}"]`).forEach(el => el.remove());
    });
    if (window.VisionAIVirtual) window.VisionAIVirtual.quitarItems(sec, quitar);
  }
  if (S.vista === "galeria") {
    const antes = S.items.length;
    S.items = S.items.filter(it => !quitar.has(Number(it.id)));
    S.total = Math.max(0, Number(S.total || 0) - Math.max(quitar.size, antes - S.items.length));
  } else if (S.vista === "carpetas" && S.carp.abierta) {
    const antes = S.carp.items.length;
    S.carp.items = S.carp.items.filter(it => !quitar.has(Number(it.id)));
    S.carp.total = Math.max(0, Number(S.carp.total || 0) - Math.max(quitar.size, antes - S.carp.items.length));
    const pill = sec && sec.querySelector(".carp-crumb .cnt-pill");
    if (pill) pill.textContent = `${num(S.carp.total)} archivo${S.carp.total === 1 ? "" : "s"}`;
  } else if (S.vista === "albumes" && S.alb.abierto) {
    const antes = S.alb.items.length;
    S.alb.items = S.alb.items.filter(it => !quitar.has(Number(it.id)));
    S.alb.total = Math.max(0, Number(S.alb.total || 0) - Math.max(quitar.size, antes - S.alb.items.length));
    const pill = sec && sec.querySelector(".carp-crumb .cnt-pill");
    if (pill) pill.textContent = `${num(S.alb.total)} archivo${S.alb.total === 1 ? "" : "s"}`;
  } else if (S.vista === "personas" && S.pers.abierta) {
    const antes = S.pers.items.length;
    S.pers.items = S.pers.items.filter(it => !quitar.has(Number(it.id)));
    S.pers.total = Math.max(0, Number(S.pers.total || 0) - Math.max(quitar.size, antes - S.pers.items.length));
    const pill = sec && sec.querySelector(".carp-crumb .cnt-pill");
    if (pill) pill.textContent = `${num(S.pers.total)} archivo${S.pers.total === 1 ? "" : "s"}`;
  } else if (S.vista === "papelera") {
    const antes = S.pap.items.length;
    S.pap.items = S.pap.items.filter(it => !quitar.has(Number(it.id)));
    S.pap.total = Math.max(0, Number(S.pap.total || 0) - Math.max(quitar.size, antes - S.pap.items.length));
    if (S.pap.items.length === 0 && S.pap.total === 0) {
      renderVista("papelera", false);
      return;
    }
  } else if (S.vista === "duplicados") {
    actualizarDupsTrasQuitarEnSitio(quitar);
  }
  _rebalancearGridTrasQuitar(quitar);
  pintaSel();
}

function quitarCarpetasEnSitio(rutas) {
  const claves = new Set((rutas || []).map(_subcarpClave).filter(Boolean));
  if (!claves.size) return;
  const coincide = r => {
    const rc = _subcarpClave(r);
    for (const c of claves) {
      if (rc === c || rc.startsWith(c + "\\") || rc.startsWith(c + "/")) return true;
    }
    return false;
  };
  S.carp.lista = (S.carp.lista || []).filter(c => !coincide(c.ruta));
  for (const r of Array.from(S.carp.sel)) {
    if (coincide(r)) S.carp.sel.delete(r);
  }
  const sec = $("#v-carpetas");
  if (sec && !S.carp.abierta) {
    $$(".folder-card[data-r]", sec).forEach(el => {
      if (coincide(el.dataset.r || "")) el.remove();
    });
    if (window.VisionAIVirtual) {
      window.VisionAIVirtual.filtrarChunks(sec, c => !coincide(c.ruta));
    }
  }
  const cnt = $("#cntCarpetas");
  if (cnt) cnt.textContent = S.carp.lista.length ? num(S.carp.lista.length) : "";
  pintaSelCarp();
}

function actualizarFavoritoEnSitio(ids, valor) {
  const set = new Set((ids || []).map(Number));
  const listas = [S.items, S.carp.items, S.alb.items, S.pers.items, S.pap.items];
  for (const arr of listas) {
    if (!Array.isArray(arr)) continue;
    for (const it of arr) {
      if (set.has(Number(it.id))) it.favorito = !!valor;
    }
  }
  for (const id of set) _visorCacheLimpiar(id);
  const filtroFav = (S.vista === "galeria" && S.filtros.favorito)
    || (S.vista === "carpetas" && S.carp.abierta && S.carp.filtros.favorito)
    || (S.vista === "albumes" && S.alb.abierto && S.alb.filtros.favorito)
    || (S.vista === "personas" && S.pers.abierta && S.pers.filtros.favorito);
  if (filtroFav && !valor) {
    quitarItemsEnSitio(Array.from(set));
    return;
  }
  const sec = $("#v-" + S.vista);
  if (!sec) return;
  for (const id of set) {
    sec.querySelectorAll(`.ph[data-id="${id}"]`).forEach(fig => {
      const badge = fig.querySelector(".favb");
      if (valor && !badge) {
        const sp = document.createElement("span");
        sp.className = "favb";
        sp.innerHTML = ic("heart");
        fig.appendChild(sp);
      } else if (!valor && badge) {
        badge.remove();
      }
    });
  }
}

function actualizarDupsTrasQuitarEnSitio(idsSet) {
  if (!S.dups || !Array.isArray(S.dups.grupos)) return;
  const afectados = new Set();
  const nuevosGrupos = [];
  for (const g of S.dups.grupos) {
    const antes = (g.miembros || []).length;
    const ms = (g.miembros || []).filter(m => !idsSet.has(Number(m.file_id)));
    if (ms.length !== antes) afectados.add(g.grupo);
    if (ms.length >= 2) {
      if (!ms.some(m => m.mejor)) ms[0].mejor = true;
      nuevosGrupos.push(Object.assign({}, g, {miembros: ms}));
    }
  }
  S.dups.grupos = nuevosGrupos;
  const porId = new Map(nuevosGrupos.map(g => [g.grupo, g]));
  const sec = $("#v-duplicados");
  if (!sec) return;
  for (const gid of afectados) {
    const card = sec.querySelector(`.dup-card[data-dup-grupo="${gid}"]`);
    if (!card) continue;
    const grp = porId.get(gid);
    if (!grp) {
      card.remove();
    } else {
      const tmp = document.createElement("div");
      tmp.innerHTML = pintaGrupoDup(grp);
      const nueva = tmp.firstElementChild;
      if (nueva) {
        card.replaceWith(nueva);
        observarThumbs(nueva, sec);
      }
    }
  }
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
function _subcarpClave(ruta) {
  return String(ruta || "").trim().replace(/[\\/]+$/, "").toLowerCase();
}

function _renderSubcarpFilas(items, raiz, nivel = 0, mostrarRuta = false) {
  if (!items || !items.length) {
    return `<p class="mu" style="padding:4px 8px;font-size:12px">No hay subcarpetas con archivos aquí.</p>`;
  }
  return items.map(sc => {
    const clave = _subcarpClave(sc.ruta);
    const est = S.subcarp.abierta.get(clave);
    const abierta = !!est;
    const sel = S.subcarp.sel.has(sc.ruta);
    const det = [
      sc.fotos ? `${num(sc.fotos)} foto${sc.fotos === 1 ? "" : "s"}` : "",
      sc.videos ? `${num(sc.videos)} vídeo${sc.videos === 1 ? "" : "s"}` : "",
      sc.bytes ? bytes(sc.bytes) : "",
    ].filter(Boolean).join(" · ");
    const btnExp = sc.tiene_hijos && !mostrarRuta
      ? `<button class="sc-exp ${abierta ? "on" : ""}" data-accion="subcarp-toggle" data-r="${esc(sc.ruta)}" data-raiz="${esc(raiz || "")}" title="${abierta ? "Ocultar subcarpetas" : "Ver subcarpetas"}">${ic("chevr")}</button>`
      : `<span class="sc-pad" aria-hidden="true"></span>`;
    let hijosHtml = "";
    if (!mostrarRuta) {
      hijosHtml = `<div class="subcarp-children" data-sc-children="${esc(clave)}">` +
        (abierta
          ? `<div class="subcarp-tree">` +
            (est.cargando
              ? `<p class="mu" style="padding:4px 8px;font-size:12px">Cargando subcarpetas…</p>`
              : _renderSubcarpFilas(est.items || [], raiz, nivel + 1, false) +
                (est.truncado ? `<p class="mu" style="padding:4px 8px;font-size:11px">Mostrando ${num((est.items || []).length)} de ${num(est.total)} subcarpetas. Usa el buscador para filtrar.</p>` : "")) +
            `</div>`
          : "") +
        `</div>`;
    }
    return `<div class="subcarp-item" data-sc-item="${esc(clave)}">` +
      `<div class="subcarp-row ${sel ? "sel" : ""}" data-sc-row="${esc(sc.ruta)}">` +
      `<button type="button" class="sc-chk-btn ${sel ? "on" : ""}" role="checkbox" aria-checked="${sel}" data-accion="subcarp-sel" data-r="${esc(sc.ruta)}" title="Seleccionar esta subcarpeta para desvincular en lote">${ic("check")}</button>` +
      btnExp +
      `<div class="sc-info">` +
      `<span class="sc-nom" title="${esc(sc.ruta)}">${esc(sc.nombre)}</span>` +
      `<span class="sc-meta">${esc(det || `${num(sc.total || 0)} archivos`)}${mostrarRuta ? ` · <span class="mono">${esc(sc.ruta)}</span>` : ""}</span>` +
      `</div>` +
      `<button class="mini danger" data-accion="carpeta-desvincular" data-r="${esc(sc.ruta)}" title="Dejar de leer esta subcarpeta en la app (no borra archivos del disco)">${ic("x")} Desvincular</button>` +
      `</div>` + hijosHtml + `</div>`;
  }).join("");
}

function pintaSelSubcarp() {
  const panel = $("#bloqueSubcarpPanel");
  if (!panel) return;
  const n = S.subcarp.sel.size;
  const bar = $("#subcarpBatchBar");
  if (bar) {
    bar.hidden = n === 0;
    const lbl = $("#subcarpBatchLbl");
    if (lbl) lbl.textContent = `${num(n)} carpeta${n === 1 ? "" : "s"} seleccionada${n === 1 ? "" : "s"}`;
    const btn = $("#subcarpBatchBtn");
    if (btn) btn.innerHTML = `${ic("x")} Desvincular seleccionadas (${num(n)})`;
  }
  $$(".sc-chk-btn[data-r]", panel).forEach(b => {
    const on = S.subcarp.sel.has(b.dataset.r || "");
    b.classList.toggle("on", on);
    b.setAttribute("aria-checked", String(on));
    const row = b.closest(".subcarp-row, .folder-row");
    if (row) row.classList.toggle("sel", on);
  });
}

function _contenidoBloqueCarpetas(carpetas, excluidas = [], opts = {}) {
  const lista = Array.isArray(carpetas) ? carpetas : [];
  const excl = Array.isArray(excluidas) ? excluidas : [];
  const conSub = !!opts.conSubcarpetas;
  const nSel = S.subcarp.sel.size;
  const batchHtml = conSub
    ? `<div class="subcarp-batch" id="subcarpBatchBar" ${nSel ? "" : "hidden"}>` +
      `<b id="subcarpBatchLbl">${num(nSel)} carpeta${nSel === 1 ? "" : "s"} seleccionada${nSel === 1 ? "" : "s"}</b>` +
      `<div class="row-der" style="gap:6px">` +
      `<button class="mini" data-accion="subcarp-sel-limpiar">Limpiar</button>` +
      `<button class="btn sm danger" id="subcarpBatchBtn" data-accion="subcarp-desvincular-lote">${ic("x")} Desvincular seleccionadas (${num(nSel)})</button>` +
      `</div></div>`
    : "";
  const filas = lista.length
    ? lista.map(c => {
        const clave = _subcarpClave(c.ruta);
        const est = conSub ? S.subcarp.abierta.get(clave) : null;
        const abierta = !!est;
        const sel = conSub && S.subcarp.sel.has(c.ruta);
        const det = [`${num(c.fotos || 0)} foto${c.fotos === 1 ? "" : "s"}`,
                     `${num(c.videos || 0)} vídeo${c.videos === 1 ? "" : "s"}`,
                     c.papelera ? `${num(c.papelera)} en papelera` : ""].filter(Boolean).join(" · ");
        const arbolHtml = conSub
          ? `<div class="subcarp-children" data-sc-children="${esc(clave)}">` +
            (abierta
              ? `<div class="subcarp-tree">` +
                (est.cargando
                  ? `<p class="mu" style="padding:4px 8px;font-size:12px">Cargando subcarpetas…</p>`
                  : _renderSubcarpFilas(est.items || [], c.ruta, 0, false) +
                    (est.truncado ? `<p class="mu" style="padding:4px 8px;font-size:11px">Mostrando ${num((est.items || []).length)} de ${num(est.total)} subcarpetas. Usa el buscador de arriba para filtrar.</p>` : "")) +
                `</div>`
              : "") +
            `</div>`
          : "";
        return `<div class="folder-root-block" data-sc-item="${esc(clave)}">` +
          `<div class="folder-row ${sel ? "sel" : ""}" data-sc-row="${esc(c.ruta)}">` +
          (conSub
            ? `<button type="button" class="sc-chk-btn ${sel ? "on" : ""}" role="checkbox" aria-checked="${sel}" data-accion="subcarp-sel" data-r="${esc(c.ruta)}" title="Seleccionar esta carpeta para desvincular en lote">${ic("check")}</button>`
            : "") +
          `<div class="f-info"><span class="f-path mono" title="${esc(c.ruta)}">${esc(c.ruta)}</span>` +
          `<span class="f-meta">${esc(det)}</span></div>` +
          `<div class="folder-row-acc">` +
          (conSub
            ? `<button class="mini ${abierta ? "on" : ""}" data-accion="subcarp-toggle" data-r="${esc(c.ruta)}" data-raiz="${esc(c.ruta)}" title="Explorar y desvincular subcarpetas dentro de esta carpeta">${ic("folder")} ${abierta ? "Ocultar subcarpetas" : "Subcarpetas"}</button>`
            : "") +
          `<button class="mini danger" data-accion="carpeta-desvincular" data-r="${esc(c.ruta)}" title="Retirar esta carpeta de VisionAI sin borrar ningún archivo del disco">${ic("x")} Desvincular</button>` +
          `</div></div>` + arbolHtml + `</div>`;
      }).join("")
    : `<p class="mu">Todavía no hay carpetas vinculadas al catálogo.</p>`;

  const busqHtml = conSub && lista.length
    ? `<div class="subcarp-search">${ic("search")}` +
      `<input id="subcarpQ" type="search" value="${esc(S.subcarp.q || "")}" placeholder="Buscar subcarpeta por nombre o ruta para seleccionar o desvincular…" autocomplete="off" spellcheck="false">` +
      `</div>` +
      `<div id="subcarpBusqWrap">` +
      (S.subcarp.q && S.subcarp.resultados
        ? `<div class="subcarp-tree">` +
          _renderSubcarpFilas(S.subcarp.resultados.subcarpetas || [], "", 0, true) +
          (S.subcarp.resultados.truncado
            ? `<p class="mu" style="padding:4px 8px;font-size:11px">Mostrando ${num((S.subcarp.resultados.subcarpetas || []).length)} de ${num(S.subcarp.resultados.total)} coincidencias.</p>`
            : "") + `</div>`
        : "") +
      `</div>`
    : "";

  const exclAbierta = !!S.subcarp.exclAbierta;
  const exclHtml = excl.length
    ? `<div class="subcarp-excl${exclAbierta ? " abierta" : ""}" id="subcarpExclWrap">` +
      `<button type="button" class="subcarp-excl-toggle" data-accion="subcarp-excl-toggle" aria-expanded="${exclAbierta ? "true" : "false"}">` +
      `<span>Subcarpetas desvinculadas (${num(excl.length)}) · omitidas al sincronizar</span>` +
      `${ic("chev")}</button>` +
      `<div class="subcarp-excl-body"${exclAbierta ? "" : " hidden"}>` +
      excl.map(ex =>
        `<div class="folder-row" data-excl-ruta="${esc(ex.ruta)}">` +
        `<div class="f-info"><span class="f-path mono" title="${esc(ex.ruta)}">${esc(ex.ruta)}</span>` +
        `<span class="f-meta">Excluida de la lectura automática (archivos intactos en disco)</span></div>` +
        `<button class="mini" data-accion="carpeta-excluida-quitar" data-r="${esc(ex.ruta)}" title="Volver a incluir esta subcarpeta en la sincronización">${ic("undo")} Volver a incluir</button>` +
        `</div>`
      ).join("") + `</div></div>`
    : "";

  return `<p class="mu" style="margin-bottom:10px">Marca varias carpetas o subcarpetas y pulsa <b>Desvincular seleccionadas</b>, o desvincula de una en una. Al desvincular, salen del catálogo y se omiten al sincronizar. <b>Tus fotos y vídeos en el disco nunca se borran ni modifican.</b></p>` +
    batchHtml +
    busqHtml +
    filas +
    exclHtml +
    `<div class="row-der" style="margin-top:12px">` +
    `<button class="btn sm" data-accion="sync-disco" title="Busca archivos nuevos, eliminados o modificados en tus carpetas del disco">${ic("refresh")} Sincronizar con disco</button>` +
    `<button class="btn sm" data-accion="carpeta-desvincular-elegir">${ic("folder")} Desvincular otra subcarpeta…</button>` +
    `</div>`;
}

function bloqueCarpetasVinculadas(carpetas, excluidas = [], opts = {}) {
  return `<div class="panel glass" id="bloqueSubcarpPanel">${_contenidoBloqueCarpetas(carpetas, excluidas, opts)}</div>`;
}

async function refrescarBloqueSubcarpEnSitio() {
  const panel = $("#bloqueSubcarpPanel");
  if (!panel) return false;
  const cr = await safe("carpetas_vinculadas");
  if (!cr) return false;
  S.subcarp.carpetas = cr.carpetas || [];
  S.subcarp.excluidas = cr.excluidas || [];
  // Actualizar también el buscador en curso si hay texto escrito
  if (S.subcarp.q && S.subcarp.q.trim()) {
    const rb = await safe("carpetas_subcarpetas", null, null, S.subcarp.q.trim(), 120);
    if (rb) S.subcarp.resultados = rb;
  }
  const midEl = $("#mid");
  const prevY = midEl ? midEl.scrollTop : 0;
  panel.innerHTML = _contenidoBloqueCarpetas(S.subcarp.carpetas, S.subcarp.excluidas, {conSubcarpetas: true});
  cablearSubcarpetas(panel.parentElement || panel);
  pintaSelSubcarp();
  if (midEl) midEl.scrollTop = prevY;
  // Actualizar el resumen de biblioteca en Ajustes en sitio si está visible
  const resEl = $("#ajContenidoResumen");
  if (resEl && S.estado) {
    const e = S.estado;
    resEl.textContent = `${num(e.fotos || 0)} fotos · ${num(e.videos || 0)} vídeos · ${num(e.papelera || 0)} en papelera`;
  }
  return true;
}

let _subcarpBusqT = null;
function cablearSubcarpetas(cont) {
  if (!cont) return;
  const inp = cont.querySelector("#subcarpQ");
  if (!inp) return;
  inp.addEventListener("input", () => {
    const val = inp.value.trim();
    S.subcarp.q = inp.value;
    clearTimeout(_subcarpBusqT);
    const wrap = cont.querySelector("#subcarpBusqWrap");
    if (!val) {
      S.subcarp.resultados = null;
      if (wrap) wrap.innerHTML = "";
      return;
    }
    _subcarpBusqT = setTimeout(async () => {
      if (S.subcarp.q.trim() !== val) return;
      if (wrap) wrap.innerHTML = `<div class="subcarp-tree"><p class="mu" style="padding:4px 8px;font-size:12px">Buscando subcarpetas…</p></div>`;
      const r = await safe("carpetas_subcarpetas", null, null, val, 120);
      if (!r || S.subcarp.q.trim() !== val) return;
      S.subcarp.resultados = r;
      const w2 = cont.querySelector("#subcarpBusqWrap");
      if (w2) {
        w2.innerHTML = `<div class="subcarp-tree">` +
          _renderSubcarpFilas(r.subcarpetas || [], "", 0, true) +
          (r.truncado ? `<p class="mu" style="padding:4px 8px;font-size:11px">Mostrando ${num((r.subcarpetas || []).length)} de ${num(r.total)} coincidencias.</p>` : "") +
          `</div>`;
      }
    }, 180);
  });
}

async function renderIndexar(vigente = () => S.vista === "indexar") {
  const e = S.estado || {};
  const man = e.manifest;
  const mod = e.modelos || {};
  let carpetas = [];
  let excluidas = [];
  if (API() && typeof API().carpetas_vinculadas === "function") {
    const cr = await safe("carpetas_vinculadas");
    if (!vigente()) return;
    carpetas = (cr && cr.carpetas) || [];
    excluidas = (cr && cr.excluidas) || [];
    S.subcarp.carpetas = carpetas;
    S.subcarp.excluidas = excluidas;
  }
  $("#v-indexar").innerHTML =
    `<div class="greet"><div class="gtext"><h1>Añadir carpetas e indexar con IA</h1>` +
    `<p>Flujo en 2 pasos: añade carpetas o un disco duro entero sin analizar al instante, y lanza el análisis con IA local cuando quieras.</p></div></div>` +
    `<div class="sec-head"><h2>1. Añadir carpeta o disco duro (rápido, sin analizar)</h2></div>` +
    `<div class="panel glass">` +
    `<p class="mu">Añade tus fotos y vídeos sin analizarlos ni moverlos. Aparecerán al instante en la galería con miniaturas; podrás iniciar el análisis con IA cuando quieras.</p>` +
    `<label class="lab" for="inpCarpeta">Carpeta o unidad de disco</label>` +
    `<div class="fila"><input class="inp" id="inpCarpeta" value="${esc(S.carpeta)}" placeholder="D:\\ o C:\\Users\\tu\\Pictures" spellcheck="false">` +
    `<button class="btn" data-accion="indexar-explorar">${ic("folder")} Examinar…</button></div>` +
    `<div class="row-der"><button class="btn pri" data-accion="anadir-carpeta" id="btnAnadir">${ic("upload")} Añadir carpeta</button></div>` +
    `</div>` +
    `<div class="sec-head"><h2>Carpetas y subcarpetas vinculadas</h2><span class="mu">desvincular no borra archivos del disco</span></div>` +
    bloqueCarpetasVinculadas(carpetas, excluidas, {conSubcarpetas: true}) +
    `<div class="sec-head"><h2>2. Indexar / Analizar con IA local</h2></div>` +
    `<div class="panel glass">` +
    `<p class="mu">Indexado completo de la carpeta de arriba: escaneo, calidad, clasificación por temática (SigLIP 2), similitud visual (DINOv2), rostros (buffalo_l) y duplicados seguros acelerados por GPU. Las filas ya registradas con «Añadir carpeta» se reutilizan sin duplicarse.</p>` +
    `<label class="chk"><input type="checkbox" id="chkExport"> Crear además <b>copias</b> organizadas por temática` +
    `<span class="mu"> — la exportación solo crea copias; no mueve los originales.</span></label>` +
    `<div class="row-der"><button class="btn pri" data-accion="indexar-iniciar" id="btnIndexar">${ic("scan")} Empezar indexado</button></div>` +
    `<p class="mu nota-mini">${mod.siglip2 ? "" : "Sin pesos SigLIP 2 no hay clasificación por temáticas; "}` +
    `${mod.buffalo ? "" : "sin pesos buffalo_l no hay detección facial; "} ` +
    `el indexado sigue catalogando, evaluando calidad y deduplicando. Coloca los pesos en <span class="mono">models/</span>.</p>` +
    `</div>` +
    `<div class="sec-head"><h2>Analizar biblioteca existente</h2></div>` +
    `<div class="panel glass"><p class="mu">Analiza archivos ya catalogados usando tu GPU (lotes en CUDA) sin mover ni modificar originales.</p>` +
    `<label class="chk"><input type="checkbox" id="analisisEtiquetas" checked> Clasificar temáticas con IA (SigLIP 2 en GPU)</label>` +
    `<label class="chk"><input type="checkbox" id="analisisRostros" checked> Detectar y agrupar rostros (buffalo_l)</label>` +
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
  cablearSubcarpetas($("#v-indexar"));
}

/* ============================ VISTA: GALERÍA ================================ */
function figFoto(it) {
  const sel = S.sel.has(it.id) ? " sel" : "";
  const ms = S.modoSel ? " modo-sel" : "";  // las tarjetas nuevas heredan el modo selección
  const badges =
    (it.video ? `<span class="videob">${ic("play")}<i>VÍDEO</i></span>` : "") +
    (it.favorito ? `<span class="favb">${ic("heart")}</span>` : "") +
    (it.dup ? `<span class="dupb" title="Duplicado">${ic("copy")}</span>` : "");
  const tieneDims = (it.ancho > 0 && it.alto > 0);
  let ar = "4/3";
  if (S.gridPerfecto) {
    ar = "1/1";
  } else if (tieneDims) {
    // Acotar capturas ultra-alargadas (p. ej. 1:10) al mismo rango [0.35, 2.6] que invAr()
    // para que las columnas masonry jamás se desbalanceen ni dejen huecos al bajar.
    const ratioClamped = Math.max(0.35, Math.min(2.6, it.alto / it.ancho));
    ar = `${Math.round(1000 / ratioClamped)}/1000`;
  } else if (it.video) {
    ar = "16/9";
  }
  const arAuto = (tieneDims || S.gridPerfecto) ? "" : ` data-ar-auto="1"`;
  const etqBar = (S.vista === "galeria" && S.modoEtiquetar)
    ? `<div class="ph-etq-bar">` +
      `<button type="button" class="etq-b" data-accion="etq-card-tema" data-id="${it.id}" title="Asignar temática">${ic("sparkles")} Tema</button>` +
      `<button type="button" class="etq-b" data-accion="etq-card-persona" data-id="${it.id}" title="Añadir persona">${ic("people")} Persona</button>` +
      `<button type="button" class="etq-b ok" data-accion="etq-card-ok" data-id="${it.id}" title="Confirmar etiquetado de la IA y ocultar de pendientes">${ic("check")} OK</button>` +
      `</div>`
    : "";
  return `<figure class="ph${sel}${ms}" data-id="${it.id}" tabindex="0" role="button" aria-label="${esc(it.nombre)}">` +
    `<img ${attrsThumb(it.id)}${arAuto} alt="" style="aspect-ratio:${ar}">` +
    `<span class="cbx" title="Seleccionar">${ic("check")}</span>` +
    `<div class="ov"></div>${badges}${etqBar}` +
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
let carpCols = null;                 /* columnas explícitas de #grid-carpeta (sin huecos entre lotes) */
let albCols = null;                  /* columnas explícitas de #grid-album (vista Álbumes abierta) */
let persCols = null;                 /* columnas explícitas de #grid-persona (vista Personas abierta) */
let papCols = null;                  /* columnas explícitas de #grid-papelera (Papelera estilo galería) */

function invAr(it) {                 /* alto/ancho reservado; igual que figFoto */
  if (S.gridPerfecto) return 1.0;
  return (it.ancho > 0 && it.alto > 0) ? Math.max(0.35, Math.min(2.6, it.alto / it.ancho)) : (it.video ? 9 / 16 : 3 / 4);
}
function numColumnas(W) {            /* misma fórmula que CSS column-width+gap */
  const tam = Math.max(120, Number(S.tamThumb) || 220);
  return Math.max(1, Math.floor((W + MCOL_GAP) / (tam + MCOL_GAP)));
}
function anchoColumna(W, n) { return (W - (n - 1) * MCOL_GAP) / n; }
function sincronizarAlturas(colsState = galeriaCols) {
  if (!colsState) return;
  colsState.h = colsState.sumAr.map((s, k) => colsState.colW * s + MCOL_GAP * colsState.nFig[k]);
}
function esModoColumnas(grid) {
  return !!(grid && grid.classList && grid.classList.contains("masonry-cols"));
}
function anchoMedible(idGrid = null) {
  const g = (idGrid && $("#" + idGrid)) || (S.vista === "carpetas" ? $("#grid-carpeta") : $("#grid"));
  const s = $("#v-" + S.vista) || $("#v-galeria");
  const mid = $("#mid");
  return (g && g.clientWidth) || (s && s.clientWidth) || (mid && mid.clientWidth ? Math.max(0, mid.clientWidth - 44) : 0) || 0;
}

/* Reparte `items` en n columnas (greedy: cada tarjeta a la columna más
   corta) y devuelve {html, state}, o null si conviene el bloque clásico. */
function figFotoPapelera(it) {
  const sel = S.sel.has(it.id) ? " sel" : "";
  const ms = S.modoSel ? " modo-sel" : "";
  const dias = Math.max(0, Math.ceil((30 * 86400 - (Date.now() / 1000 - (it.trash_at || 0))) / 86400));
  const badges =
    `<span class="papb" title="En la papelera desde ${fecha(it.trash_at)} · ${dias} día${dias === 1 ? "" : "s"} restantes">${dias} d</span>` +
    (it.video ? `<span class="videob">${ic("play")}<i>VÍDEO</i></span>` : "");
  const tieneDims = (it.ancho > 0 && it.alto > 0);
  const ar = S.gridPerfecto ? "1/1" : (tieneDims ? `${it.ancho}/${it.alto}` : (it.video ? "16/9" : "4/3"));
  const arAuto = (tieneDims || S.gridPerfecto) ? "" : ` data-ar-auto="1"`;
  return `<figure class="ph${sel}${ms}" data-id="${it.id}" tabindex="0" role="button" aria-label="${esc(it.nombre)}">` +
    `<img ${attrsThumb(it.id)}${arAuto} alt="" style="aspect-ratio:${ar}">` +
    `<span class="cbx" title="Seleccionar">${ic("check")}</span>` +
    `<div class="ov"></div>${badges}` +
    `</figure>`;
}

function _construirColumnas(items, W, idGrid, renderItem = figFoto) {
  const n = numColumnas(W);
  if (n < 2) return null;            /* 1 columna: bloque clásico (sin huecos) */
  const colW = anchoColumna(W, n);
  if (window.VisionAIVirtual) window.VisionAIVirtual.limpiarGrid(idGrid);
  const sumAr = new Array(n).fill(0), nFig = new Array(n).fill(0), colItems = [];
  for (let i = 0; i < n; i++) colItems.push([]);
  for (const it of items) {
    let k = 0;
    for (let j = 1; j < n; j++)
      if (colW * sumAr[j] + MCOL_GAP * nFig[j] < colW * sumAr[k] + MCOL_GAP * nFig[k]) k = j;
    colItems[k].push(it);
    sumAr[k] += invAr(it); nFig[k]++;
  }
  const state = {n, colW, sumAr, nFig, h: []};
  sincronizarAlturas(state);
  const html = `<div class="masonry-cols" id="${idGrid}">` +
    colItems.map(arr => {
      const cuerpo = window.VisionAIVirtual
        ? window.VisionAIVirtual.crearHtmlColumna(idGrid, arr, renderItem, colW)
        : arr.map(renderItem).join("");
      return `<div class="mcol">${cuerpo}</div>`;
    }).join("") + `</div>`;
  return {html, state};
}

function construirMasonryColumnas(items, W) {
  galeriaCols = null;
  const r = _construirColumnas(items, W, "grid");
  if (!r) return null;
  galeriaCols = r.state;
  return r.html;
}

function construirMasonryCarpetas(items, W) {
  carpCols = null;
  const r = _construirColumnas(items, W, "grid-carpeta");
  if (!r) return null;
  carpCols = r.state;
  return r.html;
}

function construirMasonryPersona(items, W) {
  persCols = null;
  const r = _construirColumnas(items, W, "grid-persona");
  if (!r) return null;
  persCols = r.state;
  return r.html;
}

function construirMasonryAlbum(items, W) {
  albCols = null;
  const r = _construirColumnas(items, W, "grid-album");
  if (!r) return null;
  albCols = r.state;
  return r.html;
}

function construirMasonryPapelera(items, W) {
  papCols = null;
  const r = _construirColumnas(items, W, "grid-papelera", figFotoPapelera);
  if (!r) return null;
  papCols = r.state;
  return r.html;
}

function _redistribuirEn(grid, n, W, listaItems, renderItem = figFoto) {
  const colW = anchoColumna(W, n);
  const gid = grid.id || "grid";
  if (window.VisionAIVirtual && Array.isArray(listaItems) && listaItems.length) {
    window.VisionAIVirtual.limpiarGrid(gid);
    const sumAr = new Array(n).fill(0), nFig = new Array(n).fill(0), colItems = [];
    for (let i = 0; i < n; i++) colItems.push([]);
    for (const it of listaItems) {
      let k = 0;
      for (let j = 1; j < n; j++)
        if (colW * sumAr[j] + MCOL_GAP * nFig[j] < colW * sumAr[k] + MCOL_GAP * nFig[k]) k = j;
      colItems[k].push(it);
      sumAr[k] += invAr(it); nFig[k]++;
    }
    const state = {n, colW, sumAr, nFig, h: []};
    sincronizarAlturas(state);
    grid.innerHTML = colItems.map(arr =>
      `<div class="mcol">${window.VisionAIVirtual.crearHtmlColumna(gid, arr, renderItem, colW)}</div>`
    ).join("");
    window.VisionAIVirtual.actualizarVista(grid.parentElement || grid, true);
    return state;
  }
  const porId = new Map();
  for (const f of $$(".ph", grid)) porId.set(String(f.dataset.id), f);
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
  for (const it of (listaItems || [])) {
    const f = porId.get(String(it.id));
    if (f) { porId.delete(String(it.id)); colocar(f, it); }
  }
  for (const f of porId.values()) colocar(f, null);
  while (grid.firstChild) grid.removeChild(grid.firstChild);
  for (const c of cols) grid.appendChild(c);
  const state = {n, colW, sumAr, nFig, h: []};
  sincronizarAlturas(state);
  return state;
}

function redistribuirGrid(grid, n, W) {
  galeriaCols = _redistribuirEn(grid, n, W, S.items, figFoto);
}

function refluirCarpetas() {
  if (typeof fmRefluirMedia === "function" && $("#fmContenido")) {
    fmRefluirMedia();
    return;
  }
  const fmGrid = $("#fmMediaGrid");
  if (fmGrid) { fmGrid.classList.toggle("perfecto", !!S.gridPerfecto); return; }
  const grid = $("#grid-carpeta");
  if (grid && window.VisionAIScroll && window.VisionAIScroll.refluir(grid)) return;
  if (!esModoColumnas(grid)) return;
  const W = grid.clientWidth || 0;
  if (!W) return;
  if (!carpCols) { carpCols = _redistribuirEn(grid, numColumnas(W), W, S.carp.items, figFoto); return; }
  const n = numColumnas(W);
  if (n === carpCols.n) {
    const colW = anchoColumna(W, n);
    if (Math.abs(colW - carpCols.colW) > 0.5) {
      carpCols.colW = colW; sincronizarAlturas(carpCols);
      if (window.VisionAIVirtual) window.VisionAIVirtual.recalibrarAncho(grid, colW);
    }
    return;
  }
  carpCols = _redistribuirEn(grid, n, W, S.carp.items, figFoto);
}

function _anadirAColumnasComun(grid, state, nuevos, renderItem, rootThumb) {
  const cols = $$(":scope > .mcol", grid);
  if (!state || cols.length !== state.n) return false;
  // Sincronizar con la altura REAL medida de cada columna antes de repartir el lote
  // para corregir cualquier deriva acumulada y evitar huecos verticales al bajar mucho.
  if (cols[0] && cols[0].offsetHeight > 0) {
    for (let k = 0; k < cols.length; k++) {
      const hReal = cols[k].offsetHeight;
      if (hReal > 0) state.h[k] = hReal;
    }
  }
  const bufs = Array.from({length: cols.length}, () => []);
  for (const it of nuevos) {
    let k = 0;
    for (let j = 1; j < state.h.length; j++) if (state.h[j] < state.h[k]) k = j;
    bufs[k].push(it);
    state.sumAr[k] += invAr(it); state.nFig[k]++;
    state.h[k] += state.colW * invAr(it) + MCOL_GAP;
  }
  const gid = grid.id || "grid";
  for (let k = 0; k < cols.length; k++) {
    if (!bufs[k].length) continue;
    if (window.VisionAIVirtual) {
      window.VisionAIVirtual.anexarChunkEnColumna(cols[k], gid, bufs[k], renderItem, state.colW, rootThumb);
    } else {
      const ultimo = cols[k].lastElementChild;
      cols[k].insertAdjacentHTML("beforeend", bufs[k].map(renderItem).join(""));
      if (!S.thumbsBase && rootThumb) {
        for (let el = ultimo ? ultimo.nextElementSibling : cols[k].firstElementChild; el; el = el.nextElementSibling) {
          observarThumbs(el, rootThumb);
        }
      }
    }
  }
  if (window.VisionAIVirtual) {
    window.VisionAIVirtual.programarBarrido(rootThumb || grid.parentElement || grid);
  }
  return true;
}

function anadirAColumnasCarpeta(grid, nuevos) {
  const W = grid.clientWidth || 0;
  if (!W) return false;
  if (!carpCols || carpCols.n !== numColumnas(W)) {
    carpCols = _redistribuirEn(grid, numColumnas(W), W, S.carp.items, figFoto);
  }
  return _anadirAColumnasComun(grid, carpCols, nuevos, figFoto, $("#v-carpetas"));
}

function refluirPersona() {
  const grid = $("#grid-persona");
  if (grid && window.VisionAIScroll && window.VisionAIScroll.refluir(grid)) return;
  if (!esModoColumnas(grid)) return;
  const W = grid.clientWidth || 0;
  if (!W) return;
  if (!persCols) { persCols = _redistribuirEn(grid, numColumnas(W), W, S.pers.items, figFoto); return; }
  const n = numColumnas(W);
  if (n === persCols.n) {
    const colW = anchoColumna(W, n);
    if (Math.abs(colW - persCols.colW) > 0.5) {
      persCols.colW = colW; sincronizarAlturas(persCols);
      if (window.VisionAIVirtual) window.VisionAIVirtual.recalibrarAncho(grid, colW);
    }
    return;
  }
  persCols = _redistribuirEn(grid, n, W, S.pers.items, figFoto);
}

function anadirAColumnasPersona(grid, nuevos) {
  const W = grid.clientWidth || 0;
  if (!W) return false;
  if (!persCols || persCols.n !== numColumnas(W)) {
    persCols = _redistribuirEn(grid, numColumnas(W), W, S.pers.items, figFoto);
  }
  return _anadirAColumnasComun(grid, persCols, nuevos, figFoto, $("#v-personas"));
}

function refluirAlbum() {
  const grid = $("#grid-album");
  if (grid && window.VisionAIScroll && window.VisionAIScroll.refluir(grid)) return;
  if (!esModoColumnas(grid)) return;
  const W = grid.clientWidth || 0;
  if (!W) return;
  if (!albCols) { albCols = _redistribuirEn(grid, numColumnas(W), W, S.alb.items, figFoto); return; }
  const n = numColumnas(W);
  if (n === albCols.n) {
    const colW = anchoColumna(W, n);
    if (Math.abs(colW - albCols.colW) > 0.5) {
      albCols.colW = colW; sincronizarAlturas(albCols);
      if (window.VisionAIVirtual) window.VisionAIVirtual.recalibrarAncho(grid, colW);
    }
    return;
  }
  albCols = _redistribuirEn(grid, n, W, S.alb.items, figFoto);
}

function anadirAColumnasAlbum(grid, nuevos) {
  const W = grid.clientWidth || 0;
  if (!W) return false;
  if (!albCols || albCols.n !== numColumnas(W)) {
    albCols = _redistribuirEn(grid, numColumnas(W), W, S.alb.items, figFoto);
  }
  return _anadirAColumnasComun(grid, albCols, nuevos, figFoto, $("#v-albumes"));
}

function refluirPapelera() {
  const grid = $("#grid-papelera");
  if (grid && window.VisionAIScroll && window.VisionAIScroll.refluir(grid)) return;
  if (!esModoColumnas(grid)) return;
  const W = grid.clientWidth || 0;
  if (!W) return;
  if (!papCols) { papCols = _redistribuirEn(grid, numColumnas(W), W, S.pap.items, figFotoPapelera); return; }
  const n = numColumnas(W);
  if (n === papCols.n) {
    const colW = anchoColumna(W, n);
    if (Math.abs(colW - papCols.colW) > 0.5) {
      papCols.colW = colW; sincronizarAlturas(papCols);
      if (window.VisionAIVirtual) window.VisionAIVirtual.recalibrarAncho(grid, colW);
    }
    return;
  }
  papCols = _redistribuirEn(grid, n, W, S.pap.items, figFotoPapelera);
}

function anadirAColumnasPapelera(grid, nuevos) {
  const W = grid.clientWidth || 0;
  if (!W) return false;
  if (!papCols || papCols.n !== numColumnas(W)) {
    papCols = _redistribuirEn(grid, numColumnas(W), W, S.pap.items, figFotoPapelera);
  }
  return _anadirAColumnasComun(grid, papCols, nuevos, figFotoPapelera, $("#v-papelera"));
}

/* Resize (debounce en wireEventos) y slider (aplicarTamThumb): sólo se
   redistribuye si cambia el NÚMERO de columnas. Con el mismo número, los
   .mcol son flex:1 1 0 y reajustan su ancho solos — ninguna tarjeta se
   mueve. */
function refluirTematicas() {
  const gridTemas = $("#grid-tematicas");
  if (!gridTemas) return false;
  const W = anchoMedible("grid-tematicas") || gridTemas.clientWidth || anchoMedible();
  if (!W) return false;
  const itemsPorNorm = new Map();
  if (S.temasItemsPorClave && S.temasItemsPorClave.size) {
    for (const [k, ent] of S.temasItemsPorClave.entries()) {
      if (ent && ent.items && ent.items.length) itemsPorNorm.set(k, ent.items);
    }
  } else {
    for (const it of (S.items || [])) {
      const raw = (it.tematica || it.categoria || "").trim();
      const k = raw.toLowerCase();
      if (!itemsPorNorm.has(k)) itemsPorNorm.set(k, []);
      itemsPorNorm.get(k).push(it);
    }
  }
  const rootGal = gridTemas.parentElement || $("#v-galeria");
  $$(".tema-sec", gridTemas).forEach(sec => {
    const clave = ((sec.dataset && sec.dataset.temaSec) || "").trim().toLowerCase();
    const arr = itemsPorNorm.get(clave) || [];
    if (!arr.length) return;
    const body = sec.querySelector(":scope > .tema-body") || sec;
    const bloquesViejos = $$(":scope > .masonry-cols, :scope > .masonry", body);
    if (!bloquesViejos.length) return;
    bloquesViejos.forEach(b => { soltarThumbs(b); b.remove(); });
    const pie = body.querySelector(":scope > .tema-pie");
    const tmp = document.createElement("div");
    tmp.innerHTML = construirMasonryBloque(arr, W);
    const nuevoBloque = tmp.firstElementChild;
    if (nuevoBloque) {
      if (pie) body.insertBefore(nuevoBloque, pie);
      else body.appendChild(nuevoBloque);
      observarThumbs(nuevoBloque, rootGal);
    }
  });
  return true;
}

function refluirGaleria() {
  if (S.filtros.orden === "tematica" && $("#grid-tematicas")) {
    refluirTematicas();
    return;
  }
  const grid = $("#grid");
  if (grid && window.VisionAIScroll && window.VisionAIScroll.refluir(grid)) return;
  if (!esModoColumnas(grid)) return;
  const W = grid.clientWidth || 0;
  if (!W) return;
  /* Estado perdido (la rejilla ya está en columnas pero galeriaCols es
     null): reconstruir es la única recuperación coherente. */
  if (!galeriaCols) { redistribuirGrid(grid, numColumnas(W), W); return; }
  const n = numColumnas(W);
  if (n === galeriaCols.n) {
    const colW = anchoColumna(W, n);
    if (Math.abs(colW - galeriaCols.colW) > 0.5) {
      galeriaCols.colW = colW; sincronizarAlturas();
      if (window.VisionAIVirtual) window.VisionAIVirtual.recalibrarAncho(grid, colW);
    }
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
  return _anadirAColumnasComun(grid, galeriaCols, nuevos, figFoto, grid.parentElement);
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

function construirMasonryBloque(items, W) {
  const n = numColumnas(W);
  if (!W || n <= 1) return `<div class="masonry">${items.map(figFoto).join("")}</div>`;
  const cols = Array.from({length: n}, () => []);
  const colW = anchoColumna(W, n);
  const h = new Array(n).fill(0);
  const cuadrado = !!S.gridPerfecto;
  for (const it of items) {
    let k = 0;
    for (let j = 1; j < n; j++) if (h[j] < h[k]) k = j;
    cols[k].push(figFoto(it));
    h[k] += colW * (cuadrado ? 1 : invAr(it)) + MCOL_GAP;
  }
  return `<div class="masonry-cols">${cols.map(c => `<div class="mcol">${c.join("")}</div>`).join("")}</div>`;
}

let temaObs = null;
let temaCargaObs = null;
const TEMA_MUESTRA_INI = 24;
const TEMA_MUESTRA_MAS = 48;

function _pieSeccionTematicaHtml(clave, cargados, totalSec) {
  const faltan = Math.max(0, totalSec - cargados);
  if (faltan <= 0) return "";
  const catParam = clave || "__sin_clasificar__";
  const nom = clave || "Sin clasificar";
  return `<div class="tema-pie">` +
    `<button type="button" class="mini" data-accion="tema-sec-mas" data-v="${esc(clave)}">${ic("plus")} Cargar más aquí (${num(Math.min(faltan, TEMA_MUESTRA_MAS))} de ${num(faltan)} restantes)</button>` +
    `<button type="button" class="mini on" data-accion="fil-cat" data-v="${esc(catParam)}" title="Abrir «${esc(nom)}» con scroll virtual completo">${ic("eye")} Ver los ${num(totalSec)} en vista completa</button>` +
    `</div>`;
}

async function _cargarSeccionTematica(secEl, mas = false) {
  if (!secEl || !secEl.isConnected || S.vista !== "galeria") return;
  const clave = (secEl.dataset && secEl.dataset.temaSec) || "";
  const kLow = clave.toLowerCase();
  if (!S.temasItemsPorClave) S.temasItemsPorClave = new Map();
  let ent = S.temasItemsPorClave.get(kLow);
  const totalMeta = Number((secEl.dataset && secEl.dataset.temaTotal) || 0);
  if (!ent) {
    ent = { clave, total: totalMeta, items: [], cargando: false };
    S.temasItemsPorClave.set(kLow, ent);
  }
  if (ent.cargando) return;
  if (!mas && ent.items.length > 0) return;
  if (mas && ent.items.length >= ent.total) return;

  ent.cargando = true;
  const turnoSnap = turnoVista;
  const soloSinRev = !!(S.modoEtiquetar && !S.etqMostrarTodas);
  const offset = mas ? ent.items.length : 0;
  const limite = mas ? TEMA_MUESTRA_MAS : TEMA_MUESTRA_INI;
  const body = secEl.querySelector(":scope > .tema-body");
  if (mas && body) {
    const bMas = body.querySelector('[data-accion="tema-sec-mas"]');
    if (bMas) { bMas.disabled = true; bMas.textContent = "Cargando…"; }
  }
  try {
    const res = await safe("listar", Object.assign({}, S.filtros, {
      categoria: clave || "__sin_clasificar__",
      orden: "recientes",
      limite,
      offset,
      omitir_total: true,
      solo_sin_revisar: soloSinRev,
    }));
    if (!res || turnoSnap !== turnoVista || S.vista !== "galeria" || !secEl.isConnected) return;
    const nuevos = res.items || [];
    const vistos = new Set(ent.items.map(x => Number(x.id)));
    for (const it of nuevos) {
      if (!vistos.has(Number(it.id))) {
        ent.items.push(it);
        vistos.add(Number(it.id));
        S.itemsPorId.set(it.id, it);
      }
    }
    if (!nuevos.length) ent.total = ent.items.length;
    else if (ent.items.length > ent.total) ent.total = ent.items.length;
    if (secEl.dataset) secEl.dataset.temaCargada = "1";
    const W = anchoMedible("grid-tematicas") || anchoMedible();
    if (body) {
      soltarThumbs(body);
      if (ent.items.length) {
        body.innerHTML = construirMasonryBloque(ent.items, W) + _pieSeccionTematicaHtml(clave, ent.items.length, ent.total);
        observarThumbs(body, $("#v-galeria"));
      } else {
        body.innerHTML = `<div class="panel glass"><p class="mu">Temática vacía. Selecciona fotos o vídeos y pulsa «Mover a temática».</p></div>`;
      }
    }
  } finally {
    ent.cargando = false;
  }
}

function observarSeccionesTematica(sec) {
  if (temaObs) { temaObs.disconnect(); temaObs = null; }
  if (temaCargaObs) { temaCargaObs.disconnect(); temaCargaObs = null; }
  if (typeof IntersectionObserver !== "function" || !sec) return;
  const bloques = $$(".tema-sec", sec);
  if (!bloques.length) return;
  const midRoot = $("#mid") || null;
  temaObs = new IntersectionObserver(entries => {
    const visible = entries.find(e => e.isIntersecting);
    if (!visible) return;
    const idSec = visible.target.id;
    S.temaActivo = visible.target.dataset.temaSec || "";
    $$("#colRight [data-jump]").forEach(el => el.classList.toggle("on", el.dataset.jump === idSec));
  }, {root: midRoot, rootMargin: "-10% 0px -75% 0px", threshold: 0});
  bloques.forEach(b => temaObs.observe(b));

  const pendientes = bloques.filter(b => b.dataset && b.dataset.temaCargada === "0");
  if (pendientes.length) {
    temaCargaObs = new IntersectionObserver(entries => {
      for (const e of entries) {
        if (!e.isIntersecting) continue;
        const el = e.target;
        if (el.dataset && el.dataset.temaCargada === "0") {
          if (temaCargaObs) temaCargaObs.unobserve(el);
          _cargarSeccionTematica(el, false);
        }
      }
    }, {root: midRoot, rootMargin: "900px 0px", threshold: 0});
    pendientes.forEach(b => temaCargaObs.observe(b));
  }
}

/* ---- Scroll infinito unificado (Galería, Carpetas y Papelera) -------------
   Sustituye tener que pulsar «Cargar más» manualmente por carga automática al
   acercarse al final (700 px de margen). Conserva un disparador discreto de
   respaldo por accesibilidad y compatibilidad con entornos sin scroll. */
let sentinelScroll = null;
let ioScroll = null;
let catchupScrollRaf = 0;
let catchupScrollTimer = 0;
let catchupScrollRacha = 0;
function soltarScrollInfinito(resetRacha = true) {
  sentinelScroll = null;
  if (resetRacha) catchupScrollRacha = 0;
  if (catchupScrollRaf && typeof cancelAnimationFrame === "function") {
    cancelAnimationFrame(catchupScrollRaf);
  }
  catchupScrollRaf = 0;
  if (catchupScrollTimer) {
    clearTimeout(catchupScrollTimer);
    catchupScrollTimer = 0;
  }
  if (ioScroll) { ioScroll.disconnect(); ioScroll.takeRecords(); }
}

function _huecoScrollSentinel() {
  const mid = $("#mid");
  if (!mid || !sentinelScroll || !sentinelScroll.isConnected) return -99999;
  const sr = sentinelScroll.getBoundingClientRect();
  const mr = mid.getBoundingClientRect();
  return (mr.bottom + 1400) - sr.top;
}

/* Si el usuario arrastra la barra de scroll de golpe hasta el fondo y rebasa
   el final de las tarjetas ya cargadas, evitamos que quede una pantalla 100 %
   en blanco manteniendo siempre visible el último tramo cargado + el indicador
   «Cargando más…» mientras siguen llegando lotes. */
function _asegurarSentinelNoPasado() {
  const mid = $("#mid");
  if (!mid || !sentinelScroll || !sentinelScroll.isConnected) return false;
  const sr = sentinelScroll.getBoundingClientRect();
  const mr = mid.getBoundingClientRect();
  if (mr.height <= 0) return false;
  if (sr.bottom < mr.top + 140) {
    const objetivo = Math.max(0, mid.scrollTop + (sr.bottom - mr.bottom) + 48);
    if (Math.abs(mid.scrollTop - objetivo) > 4) {
      mid.scrollTop = objetivo;
      const secAct = $("#v-" + S.vista);
      if (secAct && window.VisionAIVirtual) window.VisionAIVirtual.actualizarVista(secAct, true);
      return true;
    }
  }
  return false;
}

function loteParaScroll() {
  /* Escala el lote según el número de columnas visibles (p. ej. XS = 10+ cols)
     para llenar varias pantallas por lote sin bloquear el decodificador. */
  const W = anchoMedible();
  const cols = W ? numColumnas(W) : 4;
  const base = Math.max(120, Math.min(280, cols * 24));
  return _huecoScrollSentinel() > 1800 ? Math.min(340, Math.round(base * 1.35)) : base;
}

function _cursorParaLista(lista, orden) {
  if (!lista || !lista.length) return null;
  const ult = lista[lista.length - 1];
  if (!ult || ult.id == null) return null;
  const o = orden || "recientes";
  if (o === "recientes" || o === "antiguas") {
    return ult.mtime != null ? {val: ult.mtime, id: ult.id} : null;
  }
  if (o === "anadidos") {
    return ult.added_at != null ? {val: ult.added_at, id: ult.id} : null;
  }
  if (o === "peso" || o === "peso_asc") {
    return ult.peso != null ? {val: ult.peso, id: ult.id} : null;
  }
  return null;
}

function dispararSentinelActual() {
  if (!sentinelScroll || !sentinelScroll.isConnected) return false;
  const tipo = sentinelScroll.dataset ? sentinelScroll.dataset.sentinel : "";
  if (tipo === "galeria" && S.vista === "galeria") { cargarMas(); return true; }
  if (tipo === "carpeta" && S.vista === "carpetas") { cargarMasCarpeta(); return true; }
  if (tipo === "carp-lista" && S.vista === "carpetas") { cargarMasListaCarpetas(); return true; }
  if (tipo === "album" && S.vista === "albumes") { cargarMasAlbum(); return true; }
  if (tipo === "persona" && S.vista === "personas") { cargarMasPersona(); return true; }
  if (tipo === "papelera" && S.vista === "papelera") { cargarMasPapelera(); return true; }
  return false;
}

function programarCatchupScroll() {
  if (catchupScrollRaf || catchupScrollTimer) return;
  const run = () => {
    catchupScrollRaf = 0;
    catchupScrollTimer = 0;
    if (!sentinelScroll || !sentinelScroll.isConnected) {
      catchupScrollRacha = 0;
      return;
    }
    _asegurarSentinelNoPasado();
    if (_huecoScrollSentinel() >= 0) {
      catchupScrollRacha += 1;
      dispararSentinelActual();
    } else {
      catchupScrollRacha = 0;
    }
  };
  if (catchupScrollRacha < 6 && typeof requestAnimationFrame === "function") {
    catchupScrollRaf = requestAnimationFrame(run);
  } else {
    // Ceder brevemente al hilo de pintura tras 6 lotes seguidos, sin rendirse nunca
    catchupScrollTimer = setTimeout(run, 40);
  }
}

function actualizarReservaScroll(cont, gridId, cargados, total, recalcular = false) {
  if (!cont || !cont.querySelector) return;
  const grid = gridId ? (cont.querySelector("#" + gridId) || $("#" + gridId)) : null;
  if (!grid) return;
  const padre = grid.parentElement || cont;
  let reserva = padre.querySelector(":scope > .scroll-reserva");
  if (window.VisionAIScroll && window.VisionAIScroll.esScrollGrid(grid)) {
    if (reserva) reserva.remove();
    return;
  }
  if (!total || cargados >= total) {
    if (reserva) reserva.style.height = "0px";
    return;
  }
  const hGrid = Number(grid.offsetHeight || 0);
  if (hGrid <= 0) return;
  const porItem = hGrid / Math.max(1, cargados);
  const estimadoH = Math.round(porItem * total);
  const faltaReal = Math.max(0, estimadoH - hGrid);
  /* Reserva compacta (máx. 900 px o 30 % de lo ya pintado): evita que al
     arrastrar la barra de scroll de golpe hasta el fondo el usuario caiga en
     un vacío de miles de píxeles en blanco sin tarjetas. */
  const maxRunway = Math.max(220, Math.min(900, Math.round(hGrid * 0.30)));
  const faltaH = Math.min(faltaReal, maxRunway);
  if (!reserva) {
    reserva = document.createElement("div");
    reserva.className = "scroll-reserva";
    reserva.setAttribute("aria-hidden", "true");
    padre.appendChild(reserva);
  }
  reserva.style.height = `${faltaH}px`;
}

function observarScrollInfinito(sec, preservarRacha = false) {
  soltarScrollInfinito(!preservarRacha);
  if (typeof IntersectionObserver !== "function" || !sec || !sec.querySelector) return;
  const el = sec.querySelector(".scroll-sentinel");
  if (!el) return;
  sentinelScroll = el;
  if (!ioScroll) {
    ioScroll = new IntersectionObserver(entries => {
      const hit = entries.some(e => e.isIntersecting && e.target === sentinelScroll && e.target.isConnected);
      if (!hit || !sentinelScroll) return;
      dispararSentinelActual();
    }, {root: $("#mid") || null, rootMargin: "1400px"});
  }
  ioScroll.observe(el);
}
function sentinelHtml(tipo, accion, restantes, texto = "elementos") {
  return `<div class="row-c scroll-sentinel" data-sentinel="${tipo}">` +
    `<button class="btn sm ghost" data-accion="${accion}">Cargando más… (${num(restantes)} ${texto} restantes)</button></div>`;
}

function loteInicialGrid(gridId = null) {
  const W = anchoMedible(gridId);
  if (!W) return 120;
  const cols = numColumnas(W);
  return Math.max(60, Math.min(240, Math.ceil(Math.max(cols * 12, 120) / cols) * cols));
}

function construirGridVirtual(gridId, itemsIniciales, total, W, renderItem, fetchPage) {
  if (!window.VisionAIScroll || !W || !total || !itemsIniciales || !itemsIniciales.length) return null;
  return window.VisionAIScroll.crearHtml({gridId, total, itemsIniciales, W, renderItem, fetchPage});
}

async function renderGaleria(vigente = () => S.vista === "galeria") {
  const enTematica = (S.filtros.orden === "tematica") && !S.filtros.categoria;
  const soloSinRev = !!(S.modoEtiquetar && !S.etqMostrarTodas);
  const filtrosSnap = Object.assign({}, S.filtros);
  let r = null;
  if (enTematica && API() && typeof API().galeria_indice_tematicas === "function") {
    const idx = await safe("galeria_indice_tematicas", Object.assign({}, filtrosSnap, {categoria: null}));
    if (!vigente()) return;
    S.tematicasIndice = (idx && idx.tematicas) ? idx.tematicas : [];
    const totalIdx = S.tematicasIndice.reduce((acc, m) => acc + Number(m.n || 0), 0);
    // Precargar las primeras 3 temáticas con archivos en paralelo (<30 ms) para evitar
    // pantallas en blanco y abismos de scroll-reserva en bibliotecas de 60k+ archivos.
    S.temasItemsPorClave = new Map();
    const conArchivos = S.tematicasIndice.filter(m => Number(m.n || 0) > 0).slice(0, 3);
    const lotesIni = await Promise.all(conArchivos.map(m =>
      safe("listar", Object.assign({}, filtrosSnap, {
        categoria: m.nombre || "__sin_clasificar__",
        orden: "recientes",
        limite: TEMA_MUESTRA_INI,
        offset: 0,
        omitir_total: true,
        solo_sin_revisar: soloSinRev,
      })).then(res => ({ meta: m, items: (res && res.items) || [] }))
    ));
    if (!vigente()) return;
    const itemsTodos = [];
    for (const { meta, items } of lotesIni) {
      const clave = (meta.nombre || "").trim();
      S.temasItemsPorClave.set(clave.toLowerCase(), {
        clave,
        total: Math.max(Number(meta.n || 0), items.length),
        items: items.slice(),
        cargando: false,
      });
      for (const it of items) itemsTodos.push(it);
    }
    r = { items: itemsTodos, total: totalIdx };
  } else {
    if (temaObs) { temaObs.disconnect(); temaObs = null; }
    if (temaCargaObs) { temaCargaObs.disconnect(); temaCargaObs = null; }
    S.temasItemsPorClave = new Map();
    const limIni = loteInicialGrid("grid");
    r = await safe("listar", Object.assign({}, filtrosSnap, {
      limite: limIni, offset: 0,
      solo_sin_revisar: soloSinRev,
    }));
    if (!vigente()) return;
    if (!r) { $("#v-galeria").innerHTML = vacio("alert", "No se pudo listar"); return; }
  }
  S.items = r.items; S.total = r.total;
  S.itemsPorId = new Map(S.items.map(it => [it.id, it]));
  galeriaLista = true;
  galeriaCols = null;   /* el render reconstruye el estado de columnas */
  // Barra superior reducida (acuerdo dic 2026): solo Favoritas, Vídeos,
  // Imágenes, orden y Seleccionar. Categorías y etiquetas viven en el
  // recuadro lateral (renderRight) para no saturar la galería.
  const ctxLabel = S.ctxNombre || (S.filtros.categoria
    ? (S.filtros.categoria === "__sin_clasificar__" ? "Temática: Sin clasificar" : `Temática: ${S.filtros.categoria}`)
    : null);
  const chipCtx = ctxLabel
    ? `<span class="chip on" style="cursor:default">${esc(ctxLabel)}<button class="chip-x" data-accion="fil-limpiar-ctx" aria-label="Quitar filtro">${ic("x")}</button></span>` : "";
  // dropdown propio con el tema: el <select> nativo abría un popup blanco
  // que desentonaba con los temas oscuros (queja del usuario dic 2026)
  const ORDENES = [["recientes", "Recientes"], ["anadidos", "Añadidos"],
                   ["nombre", "Nombre"], ["antiguas", "Antiguas"],
                   ["peso", "Mayor peso"], ["peso_asc", "Menor peso"],
                   ["tematica", "Temática"]];
  const ordenTxt = (ORDENES.find(([v]) => v === S.filtros.orden) || ORDENES[0])[1];
  const ordenSel = `<span class="dd"><button class="chip dd-btn" data-accion="dd-orden" aria-haspopup="listbox" aria-expanded="false">${esc(ordenTxt)} ${ic("chev")}</button>` +
    `<div class="dd-menu" role="listbox" hidden>` +
    ORDENES.map(([v, t]) => `<button class="dd-opt ${S.filtros.orden === v ? "on" : ""}" data-accion="dd-orden-sel" data-v="${v}" role="option" aria-selected="${S.filtros.orden === v}">${esc(t)}${S.filtros.orden === v ? ic("check") : ""}</button>`).join("") +
    `</div></span>`;
  let cuerpoGaleria = "";
  if (S.total === 0 && !(enTematica && (S.tematicasIndice || []).length)) {
    cuerpoGaleria = (S.filtros.q || S.filtros.categoria || S.filtros.etiqueta || S.filtros.favorito || S.filtros.video || S.filtros.imagen || S.filtros.album_id || S.filtros.persona_id
      ? vacio("search", "Sin resultados", "Prueba con otros filtros o limpia la búsqueda.")
      : vacio("image", "Nada indexado todavía", "Indexa una carpeta para ver aquí tus fotos.",
          `<button class="btn" data-accion="ir-indexar">${ic("scan")} Indexar carpeta</button>`));
  } else if (enTematica) {
    const W = anchoMedible("grid-tematicas") || anchoMedible();
    let idxSec = 0;
    const secciones = [];
    for (const meta of (S.tematicasIndice || [])) {
      const clave = (meta.nombre || "").trim();
      const kLow = clave.toLowerCase();
      const ent = S.temasItemsPorClave ? S.temasItemsPorClave.get(kLow) : null;
      const arr = ent ? ent.items : [];
      const totalSec = Math.max(Number(meta.n || 0), arr.length);
      if (totalSec === 0 && !meta.custom) continue;
      const titulo = clave || "Sin clasificar";
      const catParam = clave || "__sin_clasificar__";
      const cargada = (arr.length > 0 || totalSec === 0) ? "1" : "0";
      const accionesSec =
        `<div class="row-der" style="gap:6px">` +
        (totalSec > 0 ? `<button class="mini" data-accion="fil-cat" data-v="${esc(catParam)}" title="Abrir todos los archivos de «${esc(titulo)}» con scroll virtual completo">${ic("eye")} Ver todos (${num(totalSec)})</button>` : "") +
        (clave
          ? `<button class="mini" data-accion="tematica-renombrar" data-v="${esc(clave)}" title="Renombrar temática">${ic("edit")}</button>` +
            `<button class="mini danger" data-accion="tematica-borrar" data-v="${esc(clave)}" title="Eliminar temática (no borra archivos)">${ic("trash")}</button>`
          : "") +
        `</div>`;
      const cuerpoSec = arr.length
        ? (construirMasonryBloque(arr, W) + _pieSeccionTematicaHtml(clave, arr.length, totalSec))
        : (totalSec > 0
          ? `<div class="tema-cargando-box"><span class="mu">Cargando muestra de «${esc(titulo)}» (${num(totalSec)} archivo${totalSec === 1 ? "" : "s"})…</span><button type="button" class="mini" data-accion="fil-cat" data-v="${esc(catParam)}">${ic("eye")} Ver todos</button></div>`
          : `<div class="panel glass"><p class="mu">Temática vacía. Selecciona fotos o vídeos y pulsa «Mover a temática».</p></div>`);
      secciones.push(
        `<div class="tema-sec" id="tema-sec-${idxSec}" data-tema-sec="${esc(clave)}" data-tema-total="${totalSec}" data-tema-cargada="${cargada}">` +
        `<div class="tema-sticky">` +
        `<div><h2>${esc(titulo)}</h2>` +
        `<span class="cnt-pill">${num(totalSec)}</span>` +
        (meta.custom ? `<span class="cnt-pill" style="color:var(--link)">Tuya</span>` : "") +
        `</div>${accionesSec}</div>` +
        `<div class="tema-body">${cuerpoSec}</div>` +
        `</div>`);
      idxSec++;
    }
    cuerpoGaleria = `<div id="grid-tematicas">${secciones.join("")}</div>`;
  } else {
    /* Scroll virtual de acceso aleatorio (dic 2026): barra de tamaño real fijo
       desde el principio y salto instantáneo a cualquier punto de la galería.
       Sin ancho medible (entornos node:vm), cae al bloque .masonry clásico. */
    const W = anchoMedible("grid");
    const vHtml = construirGridVirtual(
      "grid",
      S.items,
      S.total,
      W,
      figFoto,
      (offset, limite) => safe("listar", Object.assign({}, filtrosSnap, {
        limite, offset, omitir_total: true, solo_sin_revisar: soloSinRev,
      })).then(res => (res && res.items) || [])
    );
    cuerpoGaleria = vHtml || (
      (construirMasonryColumnas(S.items, W) ||
        `<div class="masonry" id="grid">${S.items.map(figFoto).join("")}</div>`) +
      (S.items.length < S.total
        ? sentinelHtml("galeria", "cargar-mas", S.total - S.items.length, "archivos")
        : "")
    );
  }
  const pickBanner = S.mej.pickMode
    ? `<div class="panel glass mej-pick-banner">` +
      `<div class="mpb-info"><b>${ic("sparkles")} Selecciona fotos o vídeos para Mejorar IA</b>` +
      `<span class="mu">Marca uno o varios archivos (o un grupo entero) y pulsa «Cargar en Mejorar IA».</span></div>` +
      `<div class="row-der">` +
      `<button class="btn sm pri" id="btnMejPickOk" data-accion="mej-pick-confirmar" ${S.sel.size ? "" : "disabled"}>${ic("check")} Cargar en Mejorar IA (${num(S.sel.size)})</button>` +
      `<button class="btn sm ghost" data-accion="mej-pick-cancelar">Cancelar</button>` +
      `</div></div>`
    : "";
  const etqBanner = S.modoEtiquetar
    ? `<div class="panel glass etq-banner">` +
      `<div class="etq-info"><b>${ic("sparkles")} Modo etiquetar activo</b>` +
      `<span class="mu">${S.etqMostrarTodas ? "Mostrando todas las fotos (incluidas las ya revisadas)." : "Mostrando solo archivos pendientes. Al asignar temática, persona o pulsar OK desaparecen de esta lista sin borrarse."}</span></div>` +
      `<div class="row-der">` +
      `<button class="btn sm ${S.etqMostrarTodas ? "pri" : ""}" data-accion="etq-mostrar-todas">${ic("eye")} ${S.etqMostrarTodas ? "Mostrar solo pendientes" : "Mostrar todas"}</button>` +
      `<button class="btn sm ghost" data-accion="modo-etiquetar">${ic("x")} Salir</button>` +
      `</div></div>`
    : "";
  $("#v-galeria").innerHTML =
    pickBanner +
    etqBanner +
    `<div class="filtros">` +
    `<button class="chip ${S.filtros.favorito ? "on" : ""}" data-accion="fil-fav">${ic("heart")} Favoritas</button>` +
    `<button class="chip ${S.filtros.video ? "on" : ""}" data-accion="fil-video">${ic("film")} Vídeos</button>` +
    `<button class="chip ${S.filtros.imagen ? "on" : ""}" data-accion="fil-imagen">${ic("image")} Imágenes</button>` +
    chipCtx + ordenSel +
    `<button class="chip ${S.modoSel ? "on" : ""}" data-accion="modo-sel" title="Modo selección">${ic("check")} Seleccionar</button>` +
    `<button class="chip ${S.modoEtiquetar ? "on" : ""}" data-accion="modo-etiquetar" title="Etiqueta temáticas o personas y confirma archivos; los ya revisados se ocultan hasta que desactives el modo">${ic("sparkles")} Modo etiquetar</button>` +
    `<button class="chip" data-accion="ir-indexar" title="Añadir carpeta o disco duro (paso 1)">${ic("upload")} Añadir carpeta</button>` +
    `<button class="chip" data-accion="ir-indexar" title="Indexar o analizar con IA local (paso 2)">${ic("sparkles")} Analizar con IA</button>` +
    `</div>` +
    (S.total > 0 ? sliderTamHtml("Tamaño de las miniaturas", true) : "") +
    cuerpoGaleria;
  pintaSel();
  if (enTematica) {
    soltarScrollInfinito();
    observarSeccionesTematica($("#v-galeria"));
    observarThumbs($("#v-galeria"));
  } else if (!($("#grid") && window.VisionAIScroll && window.VisionAIScroll.esScrollGrid($("#grid")))) {
    actualizarReservaScroll($("#v-galeria"), "grid", S.items.length, S.total, true);
    observarScrollInfinito($("#v-galeria"));
  } else {
    soltarScrollInfinito();
    window.VisionAIScroll.actualizar($("#v-galeria"), true);
  }
  cablearSliderTam($("#v-galeria"));
}

async function cargarMas() {
  if (S.vista !== "galeria" || !galeriaLista || paginaGaleria || S.items.length >= S.total) return;
  const solicitud = {};
  const turno = turnoVista, offset = S.items.length;
  paginaGaleria = solicitud;
  try {
    const cursor = _cursorParaLista(S.items, S.filtros.orden);
    const r = await safe("listar", Object.assign({}, S.filtros, {
      limite: loteParaScroll(),
      offset,
      omitir_total: true,
      cursor,
      solo_sin_revisar: !!(S.modoEtiquetar && !S.etqMostrarTodas),
    }));
    if (!r || S.vista !== "galeria" || turno !== turnoVista || paginaGaleria !== solicitud) return;
    const nuevos = r.items || [];
    const gridTemas = $("#grid-tematicas");
    if (gridTemas) {
      /* F01: en orden «Temática» los ítems viven agrupados en .tema-sec dentro
         de #grid-tematicas. Anexamos cada nuevo ítem a su sección temática (o
         creamos una nueva sección si no existía) sin mover lo ya pintado. */
      const grupos = new Map();
      for (const it of nuevos) {
        const clave = (it.tematica || it.categoria || "").trim();
        if (!grupos.has(clave)) grupos.set(clave, []);
        grupos.get(clave).push(it);
      }
      const W = anchoMedible();
      const existentes = Array.from(gridTemas.querySelectorAll ? gridTemas.querySelectorAll(".tema-sec") : []);
      let sigIdx = existentes.length;
      const rootGal = gridTemas.parentElement || $("#v-galeria");
      for (const [clave, arr] of grupos.entries()) {
        const claveLow = clave.toLowerCase();
        let sec = existentes.find(el => ((el.dataset && el.dataset.temaSec) || "").toLowerCase() === claveLow);
        if (sec) {
          const vacia = sec.querySelector && sec.querySelector(":scope > .panel.glass");
          if (vacia && vacia.remove) vacia.remove();
          anexarThumbs(sec, construirMasonryBloque(arr, W), rootGal);
        } else {
          const titulo = clave || "Sin clasificar";
          const accionesSec = clave
            ? `<div class="row-der" style="gap:6px">` +
              `<button class="mini" data-accion="tematica-renombrar" data-v="${esc(clave)}" title="Renombrar temática">${ic("edit")}</button>` +
              `<button class="mini danger" data-accion="tematica-borrar" data-v="${esc(clave)}" title="Eliminar temática (no borra archivos)">${ic("trash")}</button>` +
              `</div>`
            : "";
          const htmlSec =
            `<div class="tema-sec" id="tema-sec-${sigIdx++}" data-tema-sec="${esc(clave)}">` +
            `<div class="tema-sticky">` +
            `<div style="display:flex;align-items:center;gap:8px"><h2>${esc(titulo)}</h2>` +
            `<span class="cnt-pill">${num(arr.length)}</span></div>${accionesSec}</div>` +
            construirMasonryBloque(arr, W) + `</div>`;
          anexarThumbs(gridTemas, htmlSec, rootGal);
          if (gridTemas.lastElementChild) existentes.push(gridTemas.lastElementChild);
        }
      }
      S.items = S.items.concat(nuevos);
      for (const it of nuevos) S.itemsPorId.set(it.id, it);
      const padre = gridTemas.parentElement;
      const viejo = padre && padre.querySelector && padre.querySelector(".row-c");
      if (viejo && viejo.remove) viejo.remove();
      if (S.items.length < S.total && nuevos.length && padre) {
        const resto = document.createElement("div");
        resto.className = "row-c scroll-sentinel";
        resto.dataset.sentinel = "galeria";
        resto.innerHTML = `<button class="btn sm ghost" data-accion="cargar-mas">Cargando más… (${num(S.total - S.items.length)} archivos restantes)</button>`;
        padre.appendChild(resto);
      }
      observarSeccionesTematica($("#v-galeria"));
      observarScrollInfinito($("#v-galeria"), true);
      if (nuevos.length && S.items.length < S.total) programarCatchupScroll();
      return;
    }
    const grid = $("#grid");
    if (grid) {
      S.items = S.items.concat(nuevos);
      for (const it of nuevos) S.itemsPorId.set(it.id, it);
      /* Modo columnas: append puro a la columna más corta — las tarjetas
         existentes no se mueven y los lotes se encajan (sin huecos).
         Sin ancho medible o estado incoherente: bloque .masonry
         independiente (comportamiento clásico medido dic 2026). */
      const enColumnas = esModoColumnas(grid) && anadirALasColumnas(grid, nuevos);
      if (!enColumnas) anadirBloqueLote(grid, nuevos);
      const padre = grid.parentElement;
      const viejo = padre.querySelector(".row-c");
      if (viejo) viejo.remove();
      const reserva = padre.querySelector(":scope > .scroll-reserva");
      if (S.items.length < S.total && nuevos.length) {
        const resto = document.createElement("div");
        resto.className = "row-c scroll-sentinel";
        if (resto.dataset) resto.dataset.sentinel = "galeria";
        resto.innerHTML = `<button class="btn sm ghost" data-accion="cargar-mas">Cargando más… (${num(S.total - S.items.length)} archivos restantes)</button>`;
        if (reserva) padre.insertBefore(resto, reserva);
        else padre.appendChild(resto);
      }
      actualizarReservaScroll($("#v-galeria"), "grid", S.items.length, S.total, false);
      observarScrollInfinito($("#v-galeria"), true);
      if (nuevos.length && S.items.length < S.total) programarCatchupScroll();
    }
  } finally {
    if (paginaGaleria === solicitud) paginaGaleria = null;
  }
}

/* ============================ VISTA: CARPETAS ===============================
   Modo de exploración por carpetas reales en disco, independiente de la
   galería general. Permite filtrar/ordenar cada carpeta y elegir exactamente
   qué fotos o vídeos conservar (enviando el resto a la papelera reversible). */
function _carpetasFiltradasOrdenadas() {
  const q = (S.carp.q || "").trim().toLowerCase();
  let lista = (S.carp.lista || []).slice();
  if (q) {
    lista = lista.filter(c =>
      (c.nombre || "").toLowerCase().includes(q) || (c.ruta || "").toLowerCase().includes(q));
  }
  if (S.carp.ordenLista === "nombre") {
    lista.sort((a, b) => (a.nombre || "").localeCompare(b.nombre || "", "es", {sensitivity: "base"}));
  } else if (S.carp.ordenLista === "recientes") {
    lista.sort((a, b) => (b.ultima_mtime || 0) - (a.ultima_mtime || 0));
  } else {
    lista.sort((a, b) => (b.total || 0) - (a.total || 0) || (a.nombre || "").localeCompare(b.nombre || "", "es", {sensitivity: "base"}));
  }
  return lista;
}

function _tarjetaCarpetaHtml(c) {
  const ports = c.portadas || [];
  const mosaico = ports.length >= 2
    ? `<div class="folder-mosaic m${Math.min(ports.length, 4)}">` +
      ports.slice(0, 4).map(fid => `<img ${attrsThumb(fid)} alt="">`).join("") + `</div>`
    : (ports.length === 1
        ? `<div class="folder-mosaic m1"><img ${attrsThumb(ports[0])} alt=""></div>`
        : `<div class="folder-mosaic m0"><span class="ph-na">${ic("folder")}</span></div>`);
  const det = [
    c.fotos ? `${num(c.fotos)} foto${c.fotos === 1 ? "" : "s"}` : "",
    c.videos ? `${num(c.videos)} vídeo${c.videos === 1 ? "" : "s"}` : "",
    c.bytes ? bytes(c.bytes) : "",
  ].filter(Boolean).join(" · ");
  const selC = S.carp.sel.has(c.ruta) ? " sel" : "";
  const msC = (S.carp.modoSel || S.carp.sel.size > 0) ? " modo-sel" : "";
  return `<div class="folder-card glass${selC}${msC}" data-accion="carp-abrir" data-r="${esc(c.ruta)}" data-agrupada="${c.agrupada_fv ? "1" : ""}" role="button" tabindex="0" title="Abrir carpeta ${esc(c.ruta)}">` +
    `<span class="cbx" data-accion="carp-sel-toggle" data-r="${esc(c.ruta)}" title="Seleccionar esta carpeta">${ic("check")}</span>` +
    mosaico +
    `<div class="folder-card-info">` +
    `<b>${esc(c.nombre)}</b>` +
    `<span class="folder-sub">${esc(det || `${num(c.total)} archivos`)}</span>` +
    `<span class="folder-path mono" title="${esc(c.ruta)}">${esc(c.padre || c.ruta)}</span>` +
    `</div>` +
    `<div class="folder-card-acc">` +
    `<button class="mini" data-accion="mostrar-ruta" data-r="${esc(c.ruta)}" title="Abrir en el Explorador de archivos">${ic("external")}</button>` +
    `<button class="mini danger" data-accion="carpeta-desvincular" data-r="${esc(c.ruta)}" title="Dejar de leer esta carpeta (no borra archivos del disco)">${ic("x")}</button>` +
    `</div></div>`;
}

function _pintaTarjetasCarpetas(lista) {
  if (!lista.length) {
    return S.carp.q
      ? vacio("search", "Sin carpetas que coincidan", "Prueba con otro nombre o limpia el filtro.")
      : vacio("folder", "No hay carpetas catalogadas", "Añade una carpeta o disco duro en Indexar para explorarla aquí.",
          `<button class="btn" data-accion="ir-indexar">${ic("upload")} Añadir carpeta</button>`);
  }
  const lim = Math.max(60, Number(S.carp.pagLista) || 60);
  const visibles = lista.slice(0, lim);
  const restantes = lista.length - visibles.length;
  const rejilla = window.VisionAIVirtual
    ? window.VisionAIVirtual.crearHtmlGridUniforme("carpetas-grid", visibles, _tarjetaCarpetaHtml, 36, "folder-grid")
    : `<div class="folder-grid">${visibles.map(_tarjetaCarpetaHtml).join("")}</div>`;
  return rejilla +
    (restantes > 0
      ? sentinelHtml("carp-lista", "carp-lista-mas", restantes, "carpetas")
      : "");
}

function cargarMasListaCarpetas() {
  if (S.vista !== "carpetas" || S.carp.abierta) return;
  const filtradas = _carpetasFiltradasOrdenadas();
  const prev = Math.max(60, Number(S.carp.pagLista) || 60);
  if (prev >= filtradas.length) return;
  const sig = prev + 60;
  S.carp.pagLista = sig;
  const wrap = $("#carpListaWrap");
  if (!wrap) return;
  const vwrap = wrap.querySelector('.vgrid-wrap[data-vgrid="carpetas-grid"]');
  const fg = wrap.querySelector(".folder-grid");
  if (vwrap && window.VisionAIVirtual) {
    const nuevas = filtradas.slice(prev, sig);
    window.VisionAIVirtual.anexarGridUniforme(vwrap, "carpetas-grid", nuevas, _tarjetaCarpetaHtml, 36, "folder-grid", $("#v-carpetas"));
    const viejo = wrap.querySelector(".row-c");
    if (viejo) viejo.remove();
    const restantes = filtradas.length - Math.min(sig, filtradas.length);
    if (restantes > 0) {
      wrap.insertAdjacentHTML("beforeend", sentinelHtml("carp-lista", "carp-lista-mas", restantes, "carpetas"));
    }
    observarScrollInfinito($("#carpIndiceVista") || $("#v-carpetas"), true);
    if (restantes > 0) programarCatchupScroll();
  } else if (fg) {
    /* Append incremental: nunca destruye las tarjetas previas ni recarga sus miniaturas */
    const nuevas = filtradas.slice(prev, sig);
    anexarThumbs(fg, nuevas.map(_tarjetaCarpetaHtml).join(""), $("#v-carpetas"));
    const viejo = wrap.querySelector(".row-c");
    if (viejo) viejo.remove();
    const restantes = filtradas.length - Math.min(sig, filtradas.length);
    if (restantes > 0) {
      wrap.insertAdjacentHTML("beforeend", sentinelHtml("carp-lista", "carp-lista-mas", restantes, "carpetas"));
    }
    observarScrollInfinito($("#carpIndiceVista") || $("#v-carpetas"), true);
    if (restantes > 0) programarCatchupScroll();
  } else {
    soltarThumbs(wrap);
    wrap.innerHTML = _pintaTarjetasCarpetas(filtradas);
    observarThumbs(wrap, $("#v-carpetas"));
    observarScrollInfinito($("#carpIndiceVista") || $("#v-carpetas"));
  }
}

async function renderCarpetas(vigente = () => S.vista === "carpetas") {
  if (typeof renderGestorArchivos === "function") {
    return renderGestorArchivos(vigente);
  }
}

let paginaCarpeta = false;
async function cargarMasCarpeta() {
  if (S.vista !== "carpetas" || !S.carp.abierta || paginaCarpeta || S.carp.items.length >= S.carp.total) return;
  paginaCarpeta = true;
  try {
    const cf = S.carp.filtros;
    const r = await safe("listar", {
      carpeta: S.carp.abierta,
      carpeta_recursiva: !!S.carp.recursiva,
      favorito: !!cf.favorito,
      video: !!cf.video,
      imagen: !!cf.imagen,
      orden: cf.orden || "recientes",
      limite: loteParaScroll(),
      offset: S.carp.items.length,
      omitir_total: true,
      cursor: _cursorParaLista(S.carp.items, cf.orden),
    });
    if (!r || S.vista !== "carpetas") return;
    const nuevos = r.items || [];
    const grid = $("#grid-carpeta");
    if (!grid || !nuevos.length) return;
    S.carp.items = S.carp.items.concat(nuevos);
    for (const it of nuevos) S.itemsPorId.set(it.id, it);
    /* Append directo a la columna más corta (.mcol): CERO huecos verticales entre lotes */
    const enColumnas = esModoColumnas(grid) && anadirAColumnasCarpeta(grid, nuevos);
    if (!enColumnas) anadirBloqueLote(grid, nuevos);
    const padre = grid.parentElement;
    const viejo = padre && padre.querySelector && padre.querySelector(".row-c");
    if (viejo && viejo.remove) viejo.remove();
    const reserva = padre && padre.querySelector && padre.querySelector(":scope > .scroll-reserva");
    if (S.carp.items.length < S.carp.total && padre) {
      const resto = document.createElement("div");
      resto.className = "row-c scroll-sentinel";
      if (resto.dataset) resto.dataset.sentinel = "carpeta";
      resto.innerHTML = `<button class="btn sm ghost" data-accion="carp-mas">Cargando más… (${num(S.carp.total - S.carp.items.length)} archivos restantes)</button>`;
      if (reserva) padre.insertBefore(resto, reserva);
      else padre.appendChild(resto);
    }
    const contAb = $("#carpAbiertaVista") || $("#v-carpetas");
    actualizarReservaScroll(contAb, "grid-carpeta", S.carp.items.length, S.carp.total, false);
    observarScrollInfinito(contAb, true);
    if (nuevos.length && S.carp.items.length < S.carp.total) programarCatchupScroll();
  } finally {
    paginaCarpeta = false;
  }
}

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
        }).then(res => (res && res.items) || [])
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
            : (esModoCarp ? "Ningún archivo de la carpeta elegida aparece duplicado en otras carpetas del catálogo." : "Ejecuta un indexado, analiza todo el catálogo o pulsa «Buscar por carpeta…» para comparar una carpeta contra las demás."))) +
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
        }).then(res => (res && res.items) || [])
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

/* ============================ VISTA: MEJORAR IA =============================
   Implementada en el módulo dedicado `web/js/mejorar.js`. */

/* ============================ VISTA: AJUSTES ================================
   `TEMAS_INFO` define el respaldo base de los 5 temas integrados; el motor
   `web/js/themes.js` y `renderAjustes()` en `web/js/ajustes.js` cargan además
   cualquier tema personalizado `.json` desde `web/themes/custom/`. */
const TEMAS_INFO = [
  ["aurora", "Aurora", "Luces pastel, cristal esmerilado y acentos lilas."],
  ["vaporwave", "Vaporwave", "Neón retro: rosa/cian sobre índigo, glow fantasma, scanlines."],
  ["neu", "Neumorphism", "Monocromo suave con relieve; acento índigo; peso ligero."],
  ["hneu", "Horror Neo", "Negro profundo, rojo sangre solo en impacto, tipografía gótica."],
  ["glass", "Liquid Glass", "Cristal óptico neutro con bordes especulares y refracción real."],
];

/* ============================ COLUMNA DERECHA =============================== */
function sincronizarBtnRight() {
  const btn = $("#btnRightColapsar");
  const colapsada = !!(document.body && document.body.classList && document.body.classList.contains("right-colapsada"));
  if (btn) {
    btn.classList.toggle("on", !colapsada);
    btn.setAttribute("aria-expanded", String(!colapsada));
    btn.title = colapsada ? "Mostrar panel derecho" : "Ocultar panel derecho";
  }
  const dot = $("#rightDot");
  if (dot) {
    const hayTrabajo = (S.mej.cola || []).some(j => j.estado === "corriendo" || j.estado === "en_cola");
    dot.hidden = !(colapsada && hayTrabajo);
  }
}

function decorarPanelDerecho(cr) {
  if (!cr || typeof cr.insertBefore !== "function") return;
  const bar = document.createElement("div");
  bar.className = "right-bar";
  bar.innerHTML =
    `<span class="right-bar-lbl">Panel lateral</span>` +
    `<button class="btn-collapse" data-accion="colapsar-right" title="Ocultar panel derecho" aria-label="Ocultar panel derecho">${ic("chevr")}</button>`;
  cr.insertBefore(bar, cr.firstChild);

  const cards = Array.from(cr.children).filter(el => el.classList && el.classList.contains("card"));
  cards.forEach((card, idx) => {
    const h3 = card.querySelector("h3");
    if (!h3) return;
    const titulo = (h3.textContent || "").trim();
    const clave = `${S.vista}:${titulo || idx}`;
    const colapsada = S.rightCardsColapsadas.has(clave);
    card.classList.add("right-card");
    card.dataset.rcClave = clave;
    if (colapsada) card.classList.add("colapsada");

    // Identificar el nodo de cabecera (<h3> directo o su contenedor flex inmediato)
    const cabOrig = h3.parentElement === card ? h3 : h3.parentElement;
    const extras = cabOrig !== h3
      ? Array.from(cabOrig.children).filter(el => el !== h3)
      : [];
    const cuerpoNodos = Array.from(card.children).filter(el => el !== cabOrig);

    const head = document.createElement("div");
    head.className = "rc-head";
    const tgl = document.createElement("button");
    tgl.type = "button";
    tgl.className = "rc-toggle";
    tgl.dataset.accion = "right-card-toggle";
    tgl.setAttribute("aria-expanded", String(!colapsada));
    tgl.innerHTML = `${ic("chev")}`;
    const chev = tgl.querySelector(".ic");
    if (chev) chev.classList.add("rc-chev");
    tgl.appendChild(h3);
    head.appendChild(tgl);
    for (const ex of extras) head.appendChild(ex);

    const body = document.createElement("div");
    body.className = "rc-body";
    for (const n of cuerpoNodos) body.appendChild(n);

    if (cabOrig && cabOrig.parentElement === card) cabOrig.remove();
    card.appendChild(head);
    card.appendChild(body);
  });
  sincronizarBtnRight();
}
function renderRight() {
  const v = S.vista;
  const cr = $("#colRight");
  const e = S.estado || {};
  if (v === "mejorar") {
    renderMejorarCola();
    return;
  }
  if (v === "inicio") {
    const man = e.manifest;
    cr.innerHTML =
      `<div class="r-head"><span class="pill"><span class="gdot"></span> IA local</span></div>` +
      `<div class="card glass"><h3>Actividad reciente</h3>` +
      (man ? `<div class="act-row"><span class="a-ic">${ic("scan")}</span><div><b>Indexado completado</b><span>${fechaHora(man.finished_at)} · ${man.total} archivos</span></div></div>` : "") +
      (man && man.duration_s != null ? `<div class="act-row"><span class="a-ic">${ic("clock")}</span><div><b>Duración</b><span>${man.duration_s.toFixed(1)} s</span></div></div>` : "") +
      (!man ? `<p class="mu">Sin corridas todavía. Indexa una carpeta para empezar.</p>` : "") +
      `</div>` +
      `<div class="card glass"><h3>Almacenamiento catalogado</h3>` +
      `<b class="big-num">${bytes(e.bytes_total)}</b><p class="mu">suma de los archivos del catálogo (originales intactos)</p>` +
      `<button class="btn sm btn-wide" data-accion="mostrar-ruta" data-r="${esc(e.catalogo || "")}">${ic("db")} Mostrar catálogo</button></div>`;
  } else if (v === "galeria") {
    const f = S.facetas || {categorias: []};
    const bloqueTematicas = S.filtros.orden === "tematica"
      ? `<div class="card glass">` +
        `<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px">` +
        `<h3 style="margin:0">Temáticas (${num((S.tematicasIndice || []).length)})</h3>` +
        `<button class="mini" data-accion="tematica-nueva">${ic("plus")} Nueva</button></div>` +
        ((S.tematicasIndice && S.tematicasIndice.length)
          ? S.tematicasIndice.map((t, i) => {
              const titulo = t.nombre || "Sin clasificar";
              const claveCat = t.nombre || "__sin_clasificar__";
              const activo = S.filtros.categoria === claveCat || (!S.filtros.categoria && S.temaActivo === (t.nombre || ""));
              return `<div class="tag-row ${activo ? "on" : ""}" data-jump="tema-sec-${i}" data-titulo="${esc(t.nombre || "")}" role="button" tabindex="0">` +
                `<span class="nm" style="width:auto;flex:1">${esc(titulo)}</span><span class="ct">${num(t.n)}</span></div>`;
            }).join("")
          : `<p class="mu">Crea una temática o analiza tu biblioteca con IA.</p>`) +
        `</div>` +
        `<div class="card glass"><h3>Salto rápido</h3><p class="mu">Pulsa cualquier temática para ver al instante sus fotos y vídeos. Pulsa de nuevo para volver a ver todas.</p></div>`
      : "";
    const bloqueTopCats = S.filtros.orden === "tematica"
      ? ""
      : `<div class="card glass"><h3>Temáticas</h3>` +
        (f.categorias.length ? f.categorias.slice(0, 12).map(c =>
          `<div class="tag-row ${S.filtros.categoria === c.nombre ? "on" : ""}" data-accion="fil-cat" data-v="${esc(c.nombre)}" role="button" tabindex="0" title="Filtrar por «${esc(c.nombre)}»"><span class="nm">${esc(c.nombre)}</span><span class="bar"><i style="width:${Math.round(100 * c.n / f.categorias[0].n)}%"></i></span><span class="ct">${c.n}</span></div>`).join("")
          : `<p class="mu">Se rellenan al analizar con IA o al mover elementos a una temática.</p>`) + `</div>`;
    cr.innerHTML =
      bloqueTematicas +
      bloqueTopCats +
      `<div class="card glass"><h3>Consejo</h3><p class="mu">Haz clic en una foto o vídeo para verlo en grande, cambiar su temática o restaurarlo en Mejorar IA. Usa el check (o Seleccionar) para acciones por lotes.</p></div>`;
  } else if (v === "carpetas") {
    const fm = S.fm;
    const d = fm && fm.datos;
    const vinc = (fm && fm.raices && fm.raices.vinculadas) || [];
    const dirs = (d && d.carpetas) || [];
    const res = (d && d.resumen) || { carpetas: dirs.length, fotos: 0, videos: 0, total: 0 };
    const disco = (d && d.disco) || (fm && fm.raices && fm.raices.discos && fm.raices.discos[0]);
    const listaRapida = (dirs.length ? dirs : vinc).slice(0, 14);
    cr.innerHTML =
      `<div class="card glass"><h3>Carpetas vinculadas (Rust)</h3>` +
      (disco ? `<div class="how-row">${ic("db")}<span><b>Disco:</b> ${esc(disco.raiz)}${disco.total_bytes ? ` · ${bytes(disco.libre_bytes)} libres` : ""}</span></div>` : "") +
      `<b class="big-num">${num(res.carpetas || vinc.length)}</b>` +
      `<p class="mu">${fm && fm.ruta ? `subcarpetas en «${esc(d ? d.nombre : fm.ruta)}» · ${num(res.fotos)} fotos y ${num(res.videos)} vídeos directos.` : `carpetas vinculadas activas.`}</p></div>` +
      `<div class="card glass"><h3>Acciones integradas</h3>` +
      `<div class="how-row">${ic("folder")}<span><b>Disco real</b>: crear, renombrar, agrupar y mover carpetas o archivos actualiza disco y catálogo.</span></div>` +
      `<div class="how-row">${ic("people")}<span><b>Personas y álbumes</b>: marca fotos, vídeos o carpetas enteras con una persona o añádelos a un álbum.</span></div>` +
      `<div class="how-row">${ic("trash")}<span><b>Papelera segura</b>: borrar desde Carpetas envía a la Papelera de la app sin tocar el disco hasta que lo confirmes allí.</span></div></div>` +
      (listaRapida.length
        ? `<div class="card glass"><h3>Acceso rápido</h3>` +
          listaRapida.map(c =>
            `<div class="tag-row ${fm && fm.ruta === c.ruta ? "on" : ""}" data-accion="fm-ir" data-ruta="${esc(c.ruta)}" role="button" tabindex="0" title="${esc(c.ruta)}">` +
            `<span class="nm" style="width:auto;flex:1">${esc(c.nombre)}</span><span class="ct">${num(c.total || 0)}</span></div>`
          ).join("") + `</div>`
        : "");
  } else if (v === "albumes") {
    const lista = S.alb.lista || [];
    if (S.alb.abierto) {
      cr.innerHTML =
        `<div class="card glass"><h3>Álbum abierto</h3>` +
        `<p class="mu">Estás viendo los archivos de «<b>${esc(S.alb.abierto.nombre)}</b>» dentro de la pestaña Álbumes (sin cambiar a la galería general). Quitar archivos del álbum nunca los borra del disco.</p></div>` +
        (lista.length > 1
          ? `<div class="card glass"><h3>Cambiar de álbum</h3>` +
            lista.slice(0, 14).map(a =>
              `<div class="tag-row ${Number(S.alb.abierto.id) === Number(a.id) ? "on" : ""}" data-accion="album-abrir" data-id="${a.id}" data-n="${esc(a.nombre)}" role="button" tabindex="0">` +
              `<span class="nm" style="width:auto;flex:1">${esc(a.nombre)}</span><span class="ct">${num(a.n)}</span></div>`
            ).join("") + `</div>`
          : "");
    } else {
      cr.innerHTML =
        `<div class="card glass"><h3>Álbumes</h3>` +
        `<b class="big-num">${num(lista.length)}</b>` +
        `<p class="mu">colecciones virtuales. Haz clic en un álbum para abrir sus archivos aquí mismo o selecciona varios para eliminarlos.</p></div>`;
    }
  } else if (v === "duplicados") {
    cr.innerHTML =
      `<div class="card glass"><h3>Cómo se detectan</h3>` +
      `<div class="how-row">${ic("copy")}<span><b>Exactos (SHA-256)</b>: archivos idénticos byte a byte. El botón «Papelera solo exactos» solo toca estos.</span></div>` +
      `<div class="how-row">${ic("sparkles")}<span><b>Similares (DINOv2 + phash)</b>: candidatos parecidos que revisas tú; nunca entran en el borrado masivo.</span></div>` +
      `<div class="how-row">${ic("check")}<span><b>Tú eliges cuál conservar</b>: pulsa «Conservar esta» en cualquier foto o vídeo del grupo (o desde el visor) para fijar la copia protegida antes de papelar el resto.</span></div>` +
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
  decorarPanelDerecho(cr);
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

/* Caché corta (máx. 8 entradas) + predecodificación de vecinos para navegar
   con flechas ←/→ en 0 ms y SIN parpadeo (nunca reconstruye .visor-panel). */
const _visorCache = new Map();
function _visorCacheLimpiar(fid = null) {
  if (fid != null) _visorCache.delete(Number(fid));
  else _visorCache.clear();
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
  if (vista === "carpetas" && S.carp.abierta && S.carp.items.length) {
    grid = $("#grid-carpeta");
    lista = S.carp.items;
  } else if (vista === "albumes" && S.alb.abierto && S.alb.items.length) {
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

async function abrirVisor(id, navIds = null, dupGrupoId = null, forzarFresco = false) {
  const turno = ++renderVisor;
  const visor = $("#visor");
  const yaAbierto = !!(visor && visor.classList && visor.classList.contains("on") &&
                       visor.querySelector && visor.querySelector("#visorMedio") &&
                       visor.querySelector("#visorInfo"));
  if (!yaAbierto && visor && visor.classList && !visor.classList.contains("on")) {
    _focoPrevioVisor = document.activeElement || null;
  }
  if (forzarFresco) _visorCacheLimpiar(id);
  const mismoVideoVivo = !!(
    yaAbierto && Number(S.visorId) === Number(id) &&
    sesionVideo && sesionVideo.activa && Number(sesionVideo.id) === Number(id) &&
    visor.querySelector("#visorMedio .vp")
  );
  const conocido = S.itemsPorId && S.itemsPorId.get ? S.itemsPorId.get(id) : null;
  const promSrc = (!mismoVideoVivo && conocido && conocido.video && API() && typeof API().video_src === "function")
    ? api("video_src", id, false).catch(() => null)
    : null;
  const cached = _visorCache.get(Number(id));
  const d = (cached && cached.ok) ? cached : await safe("detalle", id);
  if (!d || turno !== renderVisor) return;
  _visorCache.set(Number(id), d);
  const srcInicial = promSrc ? await promSrc : null;
  if (turno !== renderVisor) return;
  const it = d.item;
  // Pre-decodificar la foto nueva ANTES de sustituir la anterior: cero fotogramas en blanco
  if (!it.video && d.grande && yaAbierto) {
    await _predecodificarImg(d.grande);
    if (turno !== renderVisor) return;
  }
  // Si actualizamos metadatos/personas sobre el MISMO vídeo ya abierto, NO detener ni
  // recrear <video>: se conserva la reproducción/fotograma actual sin parpadeo negro.
  if (!mismoVideoVivo) detenerVideo();
  if (Number(S.visorId) !== Number(id)) {
    S.visorCarasSel.clear();
    S.visorTiemposSel.clear();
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
      `<button type="button" class="chip-t vfr-name" data-accion="visor-persona" data-id="${g.pid}" data-v="${esc(g.nombre)}" title="Ver los archivos de ${esc(g.nombre)} en Personas">${ic("people")} <span>${esc(g.nombre)}</span></button>` +
      (tsHtml ? `<div class="vfr-times">${tsHtml}</div>` : "") +
      `</div>` +
      `<div class="vfr-acc">` +
      `<button type="button" class="chip-t" data-accion="visor-cara-reasignar" data-id="${id}" data-pid="${g.pid}" data-n="${esc(g.nombre)}" title="Cambiar a otra persona (deshacible)">${ic("edit")} Cambiar</button>` +
      `<button type="button" class="chip-t" data-accion="visor-persona-portada" data-id="${id}" data-pid="${g.pid}" data-n="${esc(g.nombre)}" title="Usar esta foto como portada de ${esc(g.nombre)}">${ic("image")} Portada</button>` +
      `<button type="button" class="chip-t vfr-rej" data-accion="visor-cara-rechazar" data-id="${id}" data-pid="${g.pid}" data-n="${esc(g.nombre)}" title="Indicar que esta foto NO pertenece a ${esc(g.nombre)} (deshacible)">${ic("minus")} No pertenece</button>` +
      `<button type="button" class="chip-t vfr-rej" data-accion="visor-cara-no-persona" data-id="${id}" data-pid="${g.pid}" data-n="${esc(g.nombre)}" title="Marcar a ${esc(g.nombre)} como «no es persona» en toda la biblioteca y eliminarla (anti-reagrupado, deshacible)">${ic("x")} No es persona</button>` +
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
      `<button type="button" class="btn sm danger" data-accion="visor-ts-rechazar" data-id="${id}" title="Descartar los minutos marcados como no-rostros (deshacible)">${ic("x")} Descartar</button>` +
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
      `<button type="button" class="btn sm pri" data-accion="visor-caras-fusionar-lote" data-id="${id}" title="Indicar que las personas seleccionadas son la misma y fusionarlas en una sola identidad (deshacible)">${ic("people")} Fusionar</button>` +
      `<button type="button" class="btn sm danger" data-accion="visor-caras-no-personas-lote" data-id="${id}" title="Indicar que las seleccionadas NO son personas en toda la biblioteca y eliminarlas (anti-reagrupado, deshacible)">${ic("x")} No son personas</button>` +
      `<button type="button" class="btn sm" data-accion="visor-caras-rechazar-lote" data-id="${id}" title="Quitar las personas seleccionadas solo de este archivo (deshacible)">${ic("minus")} No pertenecen aquí</button>` +
      `<button type="button" class="mini" data-accion="visor-caras-sel-limpiar">Limpiar</button>` +
      `</div></div>`
    : "";
  const similar = (d.similar || []).map(s =>
    `<button class="sim-t" data-accion="visor-similar" data-id="${s.id}" title="${esc(s.nombre)}"><img ${attrsThumb(s.id)} alt=""></button>`).join("");
  let medioVisor;
  if (it.video) {
    medioVisor =
      `<div class="vp" id="vp">` +
      `<video class="vp-video" ${d.grande ? `poster="${d.grande}"` : ""} preload="metadata" playsinline></video>` +
      `<canvas class="vp-freeze" aria-hidden="true" hidden></canvas>` +
      `<div class="vp-faces-ov" id="vpFacesOv" aria-hidden="true"></div>` +
      `<div class="vp-prep" hidden><p class="vp-prep-t"></p><div class="vp-prep-bar"><i></i></div></div>` +
      `<div class="vp-error" role="alert" hidden></div>` +
      `<div class="vp-buf" role="status" hidden><span class="vp-buf-spin"></span> Almacenando…</div>` +
      `<button class="vp-big" data-vp="toggle" aria-label="Reproducir">${ic("play")}</button>` +
      vpBarraHtml() + `</div>`;
  } else {
    medioVisor = d.grande
      ? `<div class="visor-pic-wrap"><img class="visor-pic" src="${d.grande}" alt="${esc(it.nombre)}" draggable="false">${_overlayCarasHtml()}<div class="visor-face-draft" id="visorFaceDraft" hidden></div><div class="visor-draw-hint" id="visorDrawHint" hidden>Arrastra sobre la foto para trazar el recuadro del rostro · Esc para cancelar</div></div>`
      : `<span class="ph-na big">${ic(it.video ? "film" : "image")}</span>`;
  }
  const infoHtml =
    `<div class="visor-info-scroll">` +
    `<h2>${esc(it.nombre)}</h2>` +
    `<div class="kv visor-kv">` +
    `<div><span>Fecha</span><b>${fecha(it.mtime)}</b></div>` +
    `<div><span>Dimensiones</span><b>${it.ancho && it.alto ? it.ancho + " × " + it.alto : "—"}</b></div>` +
    `<div><span>Tamaño</span><b>${bytes(d.tamano_bytes)}</b></div>` +
    `<div><span>Tipo</span><b>${it.video ? "Vídeo" : "Imagen"}</b></div>` +
    `</div>` +
    `<p class="mono ruta" title="${esc(it.ruta)}">${esc(it.ruta)}</p>` +
    `<div class="visor-sec"><h3>${ic("sparkles")} Temática</h3>` +
    `<p class="mu" style="margin-bottom:8px">Actual: <b>${esc(it.tematica || it.categoria || "Sin clasificar")}</b></p>` +
    `<div class="visor-sec-acc">` +
    `<button class="btn sm" data-accion="visor-tematica-mover" data-id="${id}">${ic("edit")} Cambiar temática</button>` +
    ((it.tematica || it.categoria)
      ? `<button class="btn sm danger" data-accion="visor-tematica-quitar" data-id="${id}">${ic("minus")} Quitar</button>`
      : "") +
    `</div></div>` +
    (() => {
      if (S.dupGrupoId == null) return "";
      const grp = (((S.dups || {}).grupos) || []).find(g => g.grupo === S.dupGrupoId);
      const mem = grp && (grp.miembros || []).find(m => m.file_id === id);
      if (!grp || !mem) return "";
      return `<div class="visor-sec"><h3>${ic("copy")} Copia en duplicados</h3>` +
        `<p class="mu" style="margin-bottom:8px">${mem.mejor ? "Esta es la copia <b>marcada para conservar</b> en este grupo." : "Puedes elegir esta foto o vídeo como la copia a conservar en el grupo."}</p>` +
        `<div class="visor-sec-acc">` +
        (mem.mejor
          ? `<span class="mini on">${ic("check")} Copia elegida para conservar</span>`
          : `<button class="btn sm pri" data-accion="visor-dups-elegir" data-g="${S.dupGrupoId}" data-id="${id}">${ic("check")} Conservar esta copia</button>`) +
        `</div></div>`;
    })() +
    `<div class="visor-sec"><h3>${ic("sparkles")} Restauración con IA</h3>` +
    `<p class="mu" style="margin-bottom:8px">Escala a 1080p/4K, limpia ruido o desentrelaza en tu GPU sin tocar el original.</p>` +
    `<div class="visor-sec-acc"><button class="btn sm pri" data-accion="visor-mejorar" data-id="${id}">${ic("sparkles")} Abrir en Mejorar IA</button></div></div>` +
    (flags.length ? `<div class="visor-sec"><h3>${ic("eye")} Calidad</h3><p class="mu">${flags.join(", ")}${q.score != null ? ` · puntuación ${q.score.toFixed(2)}` : ""}</p></div>` : "") +
    `<div class="visor-sec"><div class="visor-sec-head"><h3>${ic("user")} Personas / Rostros</h3>` +
    (gruposPers.size >= 2
      ? `<button type="button" class="mini" data-accion="visor-caras-sel-todas">${nSelCaras === gruposPers.size ? "Ninguna" : "Seleccionar todas"}</button>`
      : "") +
    `</div>` +
    (caras ? `<div class="visor-face-list">${caras}</div>` : `<p class="mu" style="margin-bottom:8px">Sin personas asociadas todavía.</p>`) +
    batchCarasHtml +
    menuTiemposHtml +
    carasRechHtml +
    `<div class="visor-sec-acc">` +
    `<button class="btn sm" data-accion="visor-persona-anadir" data-id="${id}">${ic("plus")} Añadir persona</button>` +
    `<button class="btn sm" data-accion="visor-personas-fijar" data-id="${id}" title="Indicar exactamente qué persona o grupo aparece en este archivo y quitar las demás (deshacible)">${ic("people")} Solo estas personas…</button>` +
    (!it.video && it.ancho > 0 && it.alto > 0
      ? `<button class="btn sm" id="btnVisorDibujarRostro" data-accion="visor-dibujar-rostro" data-id="${id}" title="Dibuja manualmente un recuadro sobre el rostro en la foto e indica quién es">${ic("scan")} Marcar rostro</button>`
      : "") +
    ((carasConCaja.length || carasVideoConCaja.length)
      ? `<button class="btn sm ghost" data-accion="visor-caras-toggle" data-id="${id}">${ic("eye")} ${S.visorMostrarCaras ? "Ocultar recuadros" : "Mostrar recuadros"}</button>`
      : "") +
    (S.modoEtiquetar
      ? `<button class="btn sm pri" data-accion="etq-card-ok" data-id="${id}">${ic("check")} Confirmar revisado</button>`
      : "") +
    `</div></div>` +
    (similar ? `<div class="visor-sec"><h3>${ic("copy")} Fotos similares</h3><div class="sim-row">${similar}</div></div>` : "") +
    `</div>` +
    `<div class="visor-acc">` +
    (it.trash_at || S.vista === "papelera"
      ? `<button class="btn sm pri" data-accion="visor-restaurar" data-id="${id}">${ic("undo")} Restaurar</button>` +
        `<button class="btn sm" data-accion="visor-abrir">${ic("external")} Abrir</button>` +
        `<button class="btn sm" data-accion="visor-mostrar">${ic("eye")} Mostrar en carpeta</button>` +
        `<span class="visor-acc-sep"></span>` +
        `<button class="btn sm danger" data-accion="visor-borrar-disco" data-id="${id}" data-n="${esc(it.nombre)}" title="Borrar este archivo permanentemente del disco (irreversible)">${ic("trash")} Borrar del disco</button>`
      : `<button class="btn sm" data-accion="visor-fav">${ic("heart")} ${it.favorito ? "Quitar favorito" : "Favorito"}</button>` +
        `<button class="btn sm" data-accion="visor-album">${ic("book")} Álbum</button>` +
        `<button class="btn sm" data-accion="visor-mover-carpeta" title="Mover este archivo a otra carpeta vinculada en disco">${ic("folder")} Mover</button>` +
        `<button class="btn sm" data-accion="visor-sacar-carpeta" title="Sacar este archivo un nivel arriba (a la carpeta padre)">${ic("chevl")} Sacar</button>` +
        `<button class="btn sm" data-accion="visor-mostrar">${ic("eye")} Mostrar en carpeta</button>` +
        `<span class="visor-acc-sep"></span>` +
        `<button class="btn sm danger" data-accion="visor-papelera" title="Enviar a la papelera de la app (reversible 30 días; no borra del disco)">${ic("trash")} Papelera</button>`) +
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
    visor.innerHTML =
      `<div class="visor-panel glass">` +
      `<div class="visor-img"><div class="visor-medio" id="visorMedio">${medioVisor}</div>` +
      `<button class="visor-nav icon-btn anterior" data-accion="visor-ant" aria-label="Anterior" title="Anterior (←)"${disAnt}>${ic("chevl")}</button>` +
      `<button class="visor-nav icon-btn siguiente" data-accion="visor-sig" aria-label="Siguiente" title="Siguiente (→)"${disSig}>${ic("chevr")}</button>` +
      `<button class="visor-x icon-btn" data-accion="visor-cerrar" aria-label="Cerrar">${ic("x")}</button>` +
      `<span class="visor-contador" title="Posición dentro del contexto de navegación abierto"${navLista.length > 1 ? "" : " hidden"}>${Math.max(navIdx, 0) + 1} / ${navLista.length}</span>` +
      `</div>` +
      `<div class="visor-info" id="visorInfo">${infoHtml}</div></div>`;
    visor.classList.add("on");
    // Si hay una notificación de progreso desplegada, retraerla a la pestaña derecha
    // para que nunca tape los botones del visor («Abrir», «Papelera», etc.).
    if (S.tareaActiva && !_progColapsado()) _setProgColapsado(true, false);
    observarThumbs(visor);
    const btnCerrar = visor.querySelector && visor.querySelector(".visor-x");
    if (btnCerrar && typeof btnCerrar.focus === "function") btnCerrar.focus();
  }
  const menuTs = visor.querySelector("#visorTiemposMenu");
  if (menuTs) {
    menuTs.addEventListener("toggle", () => { S.visorTiemposAbierto = !!menuTs.open; });
  }
  if (it.video) {
    if (!mismoVideoVivo) {
      cablegarVideo(visor, id, srcInicial);
      _cablearCarasVideo(visor, it, d.caras || []);
    }
  }
  else if (it.ancho > 0 && it.alto > 0) _cablearDibujoRostro(visor, it);
  _precargarVecinosVisor(navLista, navIdx);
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
    if (!itemAct || !itemAct.ancho || !itemAct.alto) {
      if (draft) draft.hidden = true;
      return;
    }
    const sx = itemAct.ancho / t.rect.width;
    const sy = itemAct.alto / t.rect.height;
    const bbox = [
      Math.max(0, Math.round(lx * sx)),
      Math.max(0, Math.round(ty * sy)),
      Math.min(itemAct.ancho, Math.round(rx * sx)),
      Math.min(itemAct.alto, Math.round(by * sy)),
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
    toast(r.mensaje || "Marcado como «no es persona» (deshacible).");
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
  S.visorCarasSel.clear();
  const visor = $("#visor");
  soltarThumbs(visor);
  if (visor && visor.classList) visor.classList.remove("on");
  if (visor) visor.innerHTML = "";
  S.visorId = null; S.visorDatos = null; S.navIds = null; S.dupGrupoId = null;
  S.visorRutaNav = null; S.visorRutaActual = null;
  const prev = _focoPrevioVisor;
  _focoPrevioVisor = null;
  _restaurarFoco(prev);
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
      : (S.vista === "carpetas" && S.carp.abierta ? $("#grid-carpeta")
        : (S.vista === "albumes" && S.alb.abierto ? $("#grid-album")
          : (S.vista === "personas" && S.pers.abierta ? $("#grid-persona")
            : (S.vista === "papelera" ? $("#grid-papelera") : null))));
    let prom = null;
    if (gridAct && window.VisionAIScroll && window.VisionAIScroll.esScrollGrid(gridAct)) {
      prom = window.VisionAIScroll.asegurarVecinaVisor(gridAct, S.visorId, paso);
    } else if (paso > 0) {
      if (S.vista === "galeria" && !paginaGaleria && S.items.length < S.total) prom = cargarMas();
      else if (S.vista === "carpetas" && S.carp.abierta && !paginaCarpeta && S.carp.items.length < S.carp.total) prom = cargarMasCarpeta();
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
      const vigenteSalto = () => vigente() && s.seekToken === token && !ctrl.signal.aborted;
      const fallbackHls = () => {
        if (!vigenteSalto()) return;
        s.streamFallos += 1;
        s.streamActivo = false;
        s.intentando = false;
        if (s.streamAbort) { try { s.streamAbort.abort(); } catch (_) {} s.streamAbort = null; }
        iniciarHls(objetivoSec);
      };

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
  /* HLS local (Fase 4.3): el backend genera segmentos con ffmpeg y hls.js
     (empaquetado en vendor/, cero red) los adjunta al <video>. Arranque en
     ~1-3 s en vez de esperar la transcodificación completa. Si el reproductor
     no está disponible o hay error fatal, respaldo a la transcodificación MP4
     (preparar). Un intento por sesión (hlsIntentado): sin bucles. */
  const conectarHls = (src, offsetSec = 0) => {
    if (!vigente()) return;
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
    const esSalto = inicioSec > 0 || s.hlsActivo;
    if (!esSalto) {
      if (s.intentando) { preparar(); return; }
      if (s.hlsIntentado) { preparar(); return; }  // ya se intentó: directo a MP4
      s.hlsIntentado = true;
    }
    const token = ++s.seekToken;
    clearTimeout(s.timerHls);
    const objetivoSec = Math.max(0, Number(inicioSec) || 0);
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
        s.intentando = false;
        preparar();
      }).catch(() => { if (vigenteSalto()) { s.intentando = false; preparar(); } });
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
        if (r && r.estado === "error") { s.intentando = false; preparar(); return; }
        const pct = r && r.progreso != null ? r.progreso : null;
        mostrarPrep(esSalto ? `Saltando a ${fmt(objetivoMs)}…`
          : (pct != null ? `Preparando el vídeo… ${pct}%` : "Preparando el vídeo…"), pct);
        s.timerHls = setTimeout(sondearHls, s.sondeos < 30 ? 75 : 150);
      }).catch(() => { if (vigenteSalto()) s.timerHls = setTimeout(sondearHls, 400); });
    };
    api("video_hls_preparar", id, objetivoSec).then(r => {
      if (!vigenteSalto()) return;
      if (r && r.duracion_ms > 0) { s.duracionTotal = Number(r.duracion_ms); }
      if (!r || r.ok === false) { s.intentando = false; preparar(); return; }
      if (r.estado === "streaming" || r.estado === "listo") { conectar(); return; }
      if (r.estado === "error") { s.intentando = false; preparar(); return; }
      sondearHls();
    }).catch(() => { if (vigenteSalto()) { s.intentando = false; preparar(); } });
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
    if ((video.videoWidth || 0) === 0 || (video.videoHeight || 0) === 0) {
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
          preparar();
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
  video.addEventListener('click', alternar);
  vp.addEventListener('click', e => {
    const b = e.target.closest('[data-vp]');
    if (!b) return;
    e.stopPropagation();
    if (b.dataset.vp === 'toggle') alternar();
    else if (b.dataset.vp === 'mute') { vp._nativoMute(); }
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
  pedirSrc();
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

function toggleSel(id) {
  if (S.sel.has(id)) S.sel.delete(id); else S.sel.add(id);
  if (S.sel.size === 0 && S.modoSel) {
    S.modoSel = false;
    $$(".ph").forEach(f => f.classList && f.classList.remove("modo-sel"));
  }
  pintaSel(id);
}
function idsSel() { return Array.from(S.sel); }
function pintaSel(idCambiado = null) {
  if (idCambiado != null) {
    const f = document.querySelector(`.ph[data-id="${idCambiado}"]`);
    if (f && f.classList) f.classList.toggle("sel", S.sel.has(Number(idCambiado)));
  } else {
    $$(".ph").forEach(f => f.classList.toggle("sel", S.sel.has(Number(f.dataset.id))));
  }
  const bar = $("#selbar");
  const vistaConSel = S.vista === "galeria"
    || (S.vista === "carpetas" && !!S.carp.abierta)
    || (S.vista === "albumes" && !!S.alb.abierto)
    || (S.vista === "personas" && !!S.pers.abierta);
  bar.hidden = !(S.sel.size > 0 && vistaConSel);
  const barPap = $("#selbarPap");
  if (barPap) {
    barPap.hidden = !(S.vista === "papelera" && S.sel.size > 0);
    const np = $("#selNPap");
    if (np) np.textContent = String(S.sel.size);
    const pp = $("#selPalPap");
    if (pp) pp.textContent = S.sel.size === 1 ? "seleccionado" : "seleccionados";
  }
  $("#selN").textContent = String(S.sel.size);
  const pal = $("#selPal");
  if (pal) pal.textContent = S.sel.size === 1 ? "seleccionado" : "seleccionados";
  const btnSelMej = $("#btnSelMejorar");
  if (btnSelMej && btnSelMej.classList) {
    btnSelMej.classList.toggle("pri", !!S.mej.pickMode);
  }
  const selMejTxt = $("#selMejTxt");
  if (selMejTxt) {
    selMejTxt.textContent = S.mej.pickMode ? "Cargar en Mejorar IA" : "Mejorar IA";
  }
  const btnNoPert = $("#btnSelNoPertenece");
  if (btnNoPert) {
    const enPersona = S.vista === "personas" && !!S.pers.abierta && S.sel.size > 0;
    btnNoPert.hidden = !enPersona;
    if (enPersona) {
      btnNoPert.title = `Indicar que los archivos seleccionados NO pertenecen a «${S.pers.abierta.nombre}» (deshacible)`;
    }
  }
  const btnCambPers = $("#btnSelCambiarPersona");
  if (btnCambPers) {
    const enPersona = S.vista === "personas" && !!S.pers.abierta && S.sel.size > 0;
    btnCambPers.hidden = !enPersona;
    if (enPersona) {
      btnCambPers.title = `Cambiar los archivos seleccionados de «${S.pers.abierta.nombre}» a otra persona (deshacible)`;
    }
  }
  const btnCarpCons = $("#btnCarpConservarSel");
  if (btnCarpCons) {
    btnCarpCons.hidden = !(S.vista === "carpetas" && S.carp.abierta && S.sel.size > 0);
    if (!btnCarpCons.hidden) {
      btnCarpCons.innerHTML = `${ic("shield")} Conservar ${num(S.sel.size)} (papelar resto)`;
    }
  }
  const btnAlbQuit = $("#btnAlbQuitarSel");
  if (btnAlbQuit) {
    btnAlbQuit.hidden = !(S.vista === "albumes" && S.alb.abierto && S.sel.size > 0);
    if (!btnAlbQuit.hidden) {
      btnAlbQuit.innerHTML = `${ic("minus")} Quitar del álbum (${num(S.sel.size)})`;
    }
  }
  const btnMejPick = $("#btnMejPickOk");
  if (btnMejPick) {
    btnMejPick.disabled = S.sel.size === 0;
    btnMejPick.innerHTML = `${ic("check")} Cargar en Mejorar IA (${num(S.sel.size)})`;
  }
  /* al vaciarse la selección la barra se oculta: el menú «Más» cae con ella */
  if (bar.hidden) cierraMenuSel(false);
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
  const haySel = S.persSel.size > 0;
  $$("#v-personas .card-t").forEach(c => {
    const pid = Number(c.dataset && c.dataset.id);
    if (c.classList) {
      c.classList.toggle("sel", !!pid && S.persSel.has(pid));
      c.classList.toggle("modo-sel", S.pers.modoSel || haySel);
    }
  });
  const bar = $("#selbarPers");
  if (!bar) return;
  bar.hidden = !(S.vista === "personas" && !S.pers.abierta && haySel);
  const n = $("#selNPers");
  if (n) n.textContent = String(S.persSel.size);
}

function pintaSelCarp() {
  const haySel = S.carp.sel.size > 0;
  $$("#v-carpetas .folder-card").forEach(c => {
    const r = c.dataset && c.dataset.r;
    if (c.classList) {
      c.classList.toggle("sel", !!r && S.carp.sel.has(r));
      c.classList.toggle("modo-sel", S.carp.modoSel || haySel);
    }
  });
  const bar = $("#selbarCarp");
  if (!bar) return;
  bar.hidden = !(S.vista === "carpetas" && !S.carp.abierta && haySel);
  const nEl = $("#selNCarp");
  if (nEl) nEl.textContent = String(S.carp.sel.size);
  const pal = $("#selPalCarp");
  if (pal) pal.textContent = S.carp.sel.size === 1 ? "carpeta" : "carpetas";
}

function pintaSelAlb() {
  const haySel = S.alb.sel.size > 0;
  $$("#v-albumes .album-card").forEach(c => {
    const aid = Number(c.dataset && c.dataset.id);
    if (c.classList) {
      c.classList.toggle("sel", !!aid && S.alb.sel.has(aid));
      c.classList.toggle("modo-sel", S.alb.modoSel || haySel);
    }
  });
  const bar = $("#selbarAlb");
  if (!bar) return;
  bar.hidden = !(S.vista === "albumes" && !S.alb.abierto && haySel);
  const nEl = $("#selNAlb");
  if (nEl) nEl.textContent = String(S.alb.sel.size);
  const pal = $("#selPalAlb");
  if (pal) pal.textContent = S.alb.sel.size === 1 ? "álbum" : "álbumes";
}

async function accionPapelera(ids) {
  const ok = await dlgConfirm({
    titulo: "Mover a la papelera",
    texto: `<b>${ids.length} archivo${ids.length === 1 ? "" : "s"}</b> irán a la papelera de la app, recuperables durante 30 días. Los originales en tu disco <b>no se tocan</b>.`,
    ok: "Mover a la papelera", peligro: true,
  });
  if (!ok) return;
  const r = await safe("papelera", ids);
  if (r) {
    S.sel.clear();
    quitarItemsEnSitio(ids);
    marcarOtrasVistasSucias(["papelera", "carpetas", "duplicados", "galeria"]);
    toast(r.mensaje);
    await refrescar();
  }
}

async function accionCaraAsignar(idsOverride = null) {
  const ids = (idsOverride || idsSel()).map(Number).filter(Boolean);
  if (!ids.length) return;
  const personas = await safe("personas_lista") || [];
  const opciones = personas.map(p => ({id: p.id, label: p.nombre, sub: `${p.n} rostros`}));
  opciones.push({id: "nueva", label: "Nueva persona…", sub: "crear y asociar"});
  const op = await dlgLista({
    titulo: "Asociar a una persona",
    texto: `<b>${ids.length} archivo${ids.length === 1 ? "" : "s"}</b> seleccionado(s). Se añadirá sin sustituir a otras personas nombradas que ya estén en el archivo.`,
    buscar: true,
    permitirCrear: true,
    etiquetaCrear: q => `Crear persona «${q}» y asociar`,
    opciones,
  });
  if (!op) return;

  let esNueva = Boolean(op.creado || op.id === "nueva");
  let nombreNueva = "";
  let nombreObjetivo = op.label || "";
  if (esNueva) {
    nombreNueva = op.creado
      ? op.nombre
      : await dlgPrompt({titulo: "Nueva persona", placeholder: "Nombre (p. ej.: Marta)", ok: "Crear y asociar"});
    if (!nombreNueva) return;
    nombreObjetivo = nombreNueva;
  }

  // Si es un único vídeo con tiempos/rostros detectados, permitir elegir qué minutos/segundos
  // corresponden a esta persona (o ninguno) para que puedan coexistir varias personas.
  let linkIdsElegidos = null;
  let tieneOtraPersonaActiva = false;
  if (ids.length === 1) {
    const det = await _visorDetalleObtener(ids[0]);
    const caras = (det && Array.isArray(det.caras)) ? det.caras : [];
    tieneOtraPersonaActiva = caras.some(c => c.persona_id != null && c.state !== "rejected");
    if (det && det.item && det.item.video) {
      const conTiempo = caras.filter(c => c.link_id != null && c.time_ms != null && Number(c.time_ms) >= 0);
      if (conTiempo.length > 0) {
        const elegidos = await dlgElegirTiemposRostro({
          nombrePersona: nombreObjetivo,
          tiempos: conTiempo,
        });
        if (elegidos === null) return;
        linkIdsElegidos = elegidos;
      }
    }
  }

  let r = null;
  if (esNueva) {
    const fusionarPrevias = (linkIdsElegidos === null) && !tieneOtraPersonaActiva;
    r = linkIdsElegidos !== null
      ? await safe("caras_crear_y_asociar", ids, nombreNueva, false, linkIdsElegidos)
      : await safe("caras_crear_y_asociar", ids, nombreNueva, fusionarPrevias);
    if (r !== null) {
      for (const fid of ids) _visorCacheLimpiar(fid);
      marcarOtrasVistasSucias(["personas"]);
      if (r.personas_eliminadas && r.personas_eliminadas.length) {
        await _aplicarPersonasEliminadasUI(r.personas_eliminadas, r.person_id ? [r.person_id] : []);
      }
      if (r.directo) toast(r.mensaje || `Asociado a «${nombreNueva}».`);
      else { toast(`Rostros asociando a «${nombreNueva}»…`); arrancarPoll(); }
    }
  } else {
    r = linkIdsElegidos !== null
      ? await safe("caras_asociar", ids, op.id, false, linkIdsElegidos)
      : await safe("caras_asociar", ids, op.id, false);
    if (r !== null) {
      for (const fid of ids) _visorCacheLimpiar(fid);
      marcarOtrasVistasSucias(["personas"]);
      if (r.personas_eliminadas && r.personas_eliminadas.length) {
        await _aplicarPersonasEliminadasUI(r.personas_eliminadas, [op.id]);
      }
      if (r.directo) toast(r.mensaje || "Rostros asociados.");
      else { toast("Asociando rostros…"); arrancarPoll(); }
    }
  }
  if (!idsOverride) { S.sel.clear(); pintaSel(); }
  if (r) {
    if (S.vista === "galeria" && S.modoEtiquetar && !S.etqMostrarTodas) {
      quitarItemsEnSitio(ids);
    }
    if (S.visorId && ids.includes(Number(S.visorId))) {
      await abrirVisor(S.visorId, S.navIds, S.dupGrupoId, true);
    }
  }
}

async function accionFijarPersonas(idsOverride = null, desdeVisor = false) {
  const ids = (idsOverride || idsSel()).map(Number).filter(Boolean);
  if (!ids.length) return;
  const personas = await safe("personas_lista") || [];
  const opciones = personas.map(p => ({id: p.id, label: p.nombre, sub: `${p.n} rostros`}));
  const sel = await dlgPersonasExclusivas({
    titulo: "Indicar personas exactas",
    texto: `<b>${ids.length} archivo${ids.length === 1 ? "" : "s"}</b> seleccionado${ids.length === 1 ? "" : "s"}. Elige <b>la persona o grupo exacto</b> que aparece; cualquier otra persona o falso positivo en estos archivos se quitará (deshacible).`,
    opciones,
  });
  if (!sel) return;
  const r = await safe("caras_fijar_personas", ids, sel.personIds, sel.nombresNuevos);
  if (r) {
    for (const fid of ids) _visorCacheLimpiar(fid);
    marcarOtrasVistasSucias(["personas"]);
    const afectadas = (r.personas_afectadas && r.personas_afectadas.length)
      ? r.personas_afectadas
      : (r.personas_ids || []);
    const elim = r.personas_eliminadas || [];
    const salioVista = await _aplicarPersonasEliminadasUI(elim, afectadas);
    const elegidasSet = new Set((r.personas_ids || []).map(Number));
    const saleDePersonaAbierta = !salioVista && S.vista === "personas" && S.pers.abierta
      && !elegidasSet.has(Number(S.pers.abierta.id));
    const saleDeEtiquetar = S.vista === "galeria" && S.modoEtiquetar && !S.etqMostrarTodas;
    if (!desdeVisor) S.sel.clear();
    if (saleDePersonaAbierta || saleDeEtiquetar) {
      quitarItemsEnSitio(ids);
    } else if (!desdeVisor && !salioVista) {
      pintaSel();
    }
    toast(r.mensaje || "Personas actualizadas.");
    await refrescar();
    if (!salioVista && desdeVisor && S.visorId && ids.includes(Number(S.visorId))) {
      await abrirVisor(S.visorId, S.navIds, S.dupGrupoId, true);
    }
  }
}

async function accionCambiarPersona(ids, origenPid, origenNombre = "", desdeVisor = false) {
  const lista = (ids || []).map(Number).filter(Boolean);
  const pidOrig = Number(origenPid);
  if (!lista.length || !pidOrig) return;
  const personas = (await safe("personas_lista") || []).filter(p => Number(p.id) !== pidOrig);
  const opciones = personas.map(p => ({id: p.id, label: p.nombre, sub: `${p.n} rostros`}));
  const op = await dlgLista({
    titulo: `Cambiar de «${origenNombre || `Persona ${pidOrig}`}» a…`,
    texto: `<b>${lista.length} archivo${lista.length === 1 ? "" : "s"}</b> seleccionado(s). Se moverá el rostro asignado a la persona que elijas (o escribe un nombre nuevo). Deshacible.`,
    buscar: true,
    permitirCrear: true,
    etiquetaCrear: q => `Crear persona «${q}» y cambiar`,
    opciones,
  });
  if (!op) return;
  const r = await safe(
    "caras_reasignar",
    lista,
    pidOrig,
    op.creado ? null : op.id,
    op.creado ? op.nombre : null
  );
  if (r) {
    for (const fid of lista) _visorCacheLimpiar(fid);
    marcarOtrasVistasSucias(["personas"]);
    const salioVista = await _aplicarPersonasEliminadasUI(r.personas_eliminadas || [], [pidOrig, r.destino_id]);
    const enOrigenAbierta = !salioVista && S.vista === "personas" && S.pers.abierta && Number(S.pers.abierta.id) === pidOrig;
    if (!desdeVisor) { S.sel.clear(); }
    if (enOrigenAbierta) {
      quitarItemsEnSitio(lista);
    } else if (!desdeVisor && !salioVista) {
      pintaSel();
    }
    toast(r.mensaje || `Cambiado a «${r.destino_nombre}».`);
    await refrescar();
    if (!salioVista && desdeVisor && S.visorId && lista.includes(Number(S.visorId))) {
      await abrirVisor(S.visorId, S.navIds, S.dupGrupoId, true);
    }
  }
}

async function accionCaraRechazar() {
  const ids = idsSel();
  if (!ids.length) return;
  if (S.vista === "personas" && S.pers.abierta) {
    const r = await safe("caras_rechazar", ids, S.pers.abierta.id);
    if (r !== null) {
      for (const fid of ids) _visorCacheLimpiar(fid);
      toast(r.mensaje || `Quitados ${ids.length} archivo(s) de «${S.pers.abierta.nombre}» (deshacible).`);
      S.sel.clear();
      quitarItemsEnSitio(ids);
      if (!r.directo) arrancarPoll();
      return;
    }
    S.sel.clear(); pintaSel();
    return;
  }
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
  if (r !== null) {
    for (const fid of ids) _visorCacheLimpiar(fid);
    if (r.directo) toast(r.mensaje || "Marcado como «no pertenece» (deshacible).");
    else { toast("Marcando rostros…"); arrancarPoll(); }
  }
  S.sel.clear(); pintaSel();
}

async function accionAlbumAdd(idsOverride = null) {
  const ids = idsOverride || idsSel();
  if (!ids.length) return;
  const albums = await safe("albums_lista") || [];
  const opciones = albums.map(a => ({id: a.id, label: a.nombre, sub: `${a.n} fotos`}));
  opciones.push({id: "nuevo", label: "Nuevo álbum…", sub: "crear y añadir"});
  const op = await dlgLista({
    titulo: "Añadir a álbum",
    texto: `<b>${ids.length} archivo${ids.length === 1 ? "" : "s"}</b> seleccionado(s).`,
    buscar: true,
    permitirCrear: true,
    etiquetaCrear: q => `Crear álbum «${q}» y añadir`,
    opciones,
  });
  if (!op) return;
  let aid = op.id;
  if (op.creado || aid === "nuevo") {
    const nombre = op.creado
      ? op.nombre
      : await dlgPrompt({titulo: "Nuevo álbum", placeholder: "Nombre del álbum", ok: "Crear"});
    if (!nombre) return;
    const rc = await safe("album_crear", nombre);
    if (!rc) return;
    aid = rc.id;
  }
  const r = await safe("album_anadir", ids, aid);
  if (r) {
    marcarOtrasVistasSucias(["albumes"]);
    const sufYa = r.ya_estaban ? ` (${r.ya_estaban} ya estaba${r.ya_estaban === 1 ? "" : "n"})` : "";
    toast(r.n ? `${r.n} archivo(s) añadidos al álbum${sufYa}.` : `Esos archivos ya estaban en el álbum.`);
    await refrescar();
  }
}

async function accionMoverACarpetaIds(idsOverride = null, desdeVisor = false) {
  const ids = (idsOverride || idsSel()).map(Number).filter(Boolean);
  if (!ids.length) return false;
  const resDest = await safe("gestor_destinos_vinculados");
  const lista = (resDest && resDest.destinos) || [];
  if (!lista.length) {
    toast("No hay carpetas vinculadas disponibles como destino.", "alert");
    return false;
  }
  const opciones = lista.map(d => ({
    id: d.ruta,
    ruta: d.ruta,
    label: d.nombre,
    sub: d.es_raiz ? `Raíz vinculada · ${d.ruta}` : `${num(d.total)} archivos · ${d.ruta}`,
  }));
  const op = await dlgLista({
    titulo: `Mover ${num(ids.length)} archivo${ids.length === 1 ? "" : "s"} a carpeta`,
    texto: "Se moverán en el disco dentro de la carpeta vinculada elegida y se actualizará el catálogo automáticamente:",
    opciones,
    buscar: true,
    permitirCrear: true,
    etiquetaCrear: q => `Crear subcarpeta «${q}» en la raíz vinculada y mover`,
  });
  if (!op) return false;
  let destino = "";
  if (op.creado && op.nombre) {
    const raizBase = (lista.find(x => x.es_raiz) || lista[0]).ruta;
    const cr = await safe("gestor_crear_carpeta", raizBase, op.nombre);
    if (!cr || !cr.ok || !cr.ruta) return false;
    destino = cr.ruta;
  } else {
    destino = op.ruta || op.id;
  }
  if (!destino) return false;
  const r = await safe("gestor_mover_por_ids", ids, destino);
  if (!r || !r.ok) return false;
  toast(r.mensaje || `Movidos ${num(r.movidos)} archivo(s).`);
  for (const fid of ids) _visorCacheLimpiar(fid);
  if (!idsOverride) { S.sel.clear(); pintaSel(); }
  S.vistasSucias.add("carpetas");
  S.vistasSucias.add("duplicados");
  if (desdeVisor && S.visorId) {
    await abrirVisor(S.visorId, S.navIds, S.dupGrupoId, true);
  } else if (S.vista === "carpetas" && typeof fmCargar === "function") {
    await fmCargar(null, true);
  }
  return true;
}

async function accionTematicaAsignar(idsOverride = null) {
  const ids = idsOverride || idsSel();
  if (!ids.length) return;
  const idx = await safe("galeria_indice_tematicas", {}) || {};
  const lista = (idx.tematicas || []).filter(t => t.nombre);
  const opciones = lista.map(t => ({id: t.nombre, label: t.nombre, sub: `${t.n} archivos`}));
  opciones.push({id: "__nueva__", label: "Nueva temática…", sub: "crear y mover"});
  const op = await dlgLista({
    titulo: "Mover a temática",
    texto: `<b>${ids.length} archivo${ids.length === 1 ? "" : "s"}</b> seleccionado(s). Se conservará al re-analizar (anti-rescan).`,
    buscar: true,
    permitirCrear: true,
    etiquetaCrear: q => `Crear temática «${q}» y mover`,
    opciones,
  });
  if (!op) return;
  let nombre = op.creado ? op.nombre : op.id;
  if (nombre === "__nueva__") {
    nombre = await dlgPrompt({titulo: "Nueva temática", placeholder: "Ej.: Recetas, Viaje a Roma", ok: "Crear y mover"});
    if (!nombre) return;
  }
  const r = await safe("tematica_asignar", ids, nombre);
  if (r) {
    toast(`${r.n} archivo(s) movidos a «${r.nombre}» (deshacible).`);
    if (!idsOverride) { S.sel.clear(); pintaSel(); }
    const set = new Set(ids.map(Number));
    for (const it of S.items) {
      if (set.has(Number(it.id))) { it.tematica = r.nombre; it.categoria = r.nombre; }
    }
    for (const fid of set) _visorCacheLimpiar(fid);
    if (S.vista === "galeria") {
      if ((S.filtros.categoria && S.filtros.categoria !== r.nombre) || (S.modoEtiquetar && !S.etqMostrarTodas)) {
        quitarItemsEnSitio(ids);
      } else if (S.filtros.orden === "tematica") {
        await renderVista("galeria", false);
      }
    }
    await refrescar();
    if (S.visorId && idsOverride) await abrirVisor(S.visorId, S.navIds, S.dupGrupoId, true);
  }
}

/* ---- progreso flotante (tira colapsable hacia el borde derecho) ------------- */
const PROG_COLAPSADO_KEY = "visionai.progColapsado";
function _progColapsado() {
  const p = $("#prog");
  return !!(p && p.classList && p.classList.contains("colapsado"));
}
function _setProgColapsado(col, persistir = true) {
  const p = $("#prog");
  const tgl = $("#progToggle");
  if (p && p.classList) p.classList.toggle("colapsado", !!col);
  if (tgl) tgl.setAttribute("aria-expanded", col ? "false" : "true");
  if (document.body && document.body.classList) {
    document.body.classList.toggle("prog-colapsado", !!col);
  }
  if (persistir) {
    try { localStorage.setItem(PROG_COLAPSADO_KEY, col ? "1" : "0"); } catch (_) {}
  }
}
function _sincronizarEstadoProg(activo) {
  const p = $("#prog");
  if (p) p.hidden = !activo;
  if (!document.body) return;
  document.body.classList.toggle("prog-on", !!activo);
  if (activo && p) {
    document.body.classList.toggle("prog-colapsado", _progColapsado());
    const h = p.offsetHeight || 118;
    document.body.style.setProperty("--prog-h", `${h}px`);
  } else {
    document.body.classList.remove("prog-colapsado");
  }
}
function _reprogramarPollTimer() {
  if (!S.tareaActiva) return;
  if (S.pollTimer) clearInterval(S.pollTimer);
  const ms = (typeof document !== "undefined" && document.hidden) ? 2500 : 500;
  S.pollTimer = setInterval(pollar, ms);
}
function arrancarPoll() {
  if (S.pollTimer) return;
  S.tareaActiva = true;
  let colPref = false;
  try { colPref = localStorage.getItem(PROG_COLAPSADO_KEY) === "1"; } catch (_) {}
  const visorOn = !!($("#visor") && $("#visor").classList && $("#visor").classList.contains("on"));
  _setProgColapsado(colPref || visorOn, false);
  _sincronizarEstadoProg(true);
  _reprogramarPollTimer();
  pollar();
}
async function pollar() {
  let t;
  try { t = await api("progreso"); } catch { return; }
  const pct = t.total > 0 ? Math.round(100 * t.hecho / t.total) : (t.activa ? 4 : 100);
  $("#progTit").textContent = t.tipo === "indexar" ? "Indexando…" :
    t.tipo === "anadir_carpeta" ? "Añadiendo carpeta…" :
    t.tipo === "analizar_biblioteca" ? "Analizando biblioteca…" :
    t.tipo === "sincronizar" ? "Sincronizando con el disco…" :
    t.tipo === "papelera_vaciar" ? "Vaciando papelera…" :
    t.tipo === "detectar_rostros" ? "Detectando rostros…" :
    t.tipo === "duplicados_y_rostros" ? "Duplicados y rostros…" :
    t.tipo === "reorganizar_rostros" ? "Reorganizando rostros…" :
    t.tipo === "caras" ? "Corrigiendo rostros…" : t.tipo === "agrupar" ? "Agrupando rostros…" :
    t.tipo === "duplicados" ? "Analizando duplicados…" : "Trabajando…";
  $("#progBar").style.width = pct + "%";
  const pctEl = $("#progPct");
  if (pctEl) pctEl.textContent = `${pct}%`;
  $("#progMsg").textContent = t.error ? "" : (t.mensaje || "");
  if (t.activa) _sincronizarEstadoProg(true);
  if (!t.activa) {
    clearInterval(S.pollTimer); S.pollTimer = null; S.tareaActiva = false;
    _sincronizarEstadoProg(false);
    if (t.error) toast(t.error, "alert");
    else if (t.resultado) {
      const r = t.resultado;
      if (t.tipo === "papelera_vaciar") {
        const lib = r.bytes_borrados > 0 ? ` (${fmtEspacioGB(r.bytes_borrados)} liberados)` : "";
        const hayFallos = r.fallidos && r.fallidos.length > 0;
        toast((r.mensaje || "Papelera vaciada.") + lib, (hayFallos || r.cancelado) ? "alert" : "ok");
      }
      else if (r.cancelado) toast(r.mensaje || "Tarea cancelada.", "alert");
      else if (t.tipo === "sincronizar") {
        const hay = (r.agregados || 0) + (r.eliminados || 0) + (r.actualizados || 0);
        const desm = (r.omitidas_desmontadas || []).length;
        const sufD = desm ? ` (${desm} unidad/carpeta no disponible se omitió sin borrar)` : "";
        if (!hay) toast(`Todo sincronizado con el disco (sin cambios)${sufD}.`);
        else toast(`Disco sincronizado: +${num(r.agregados || 0)} nuevos · -${num(r.eliminados || 0)} eliminados · ${num(r.actualizados || 0)} modificados${sufD}.`);
      }
      else if (t.tipo === "detectar_rostros") toast(`Rostros: ${num(r.rostros || 0)} detectado(s) · ${num(r.personas_creadas || 0)} persona(s) creadas${r.errores ? ` · ${num(r.errores)} error(es)` : ""}.`, r.errores ? "alert" : "ok");
      else if (t.tipo === "duplicados_y_rostros") toast(`Duplicados y rostros listos: ${num(r.grupos || 0)} grupo(s) de duplicados · ${num(r.rostros || 0)} rostro(s) · ${num(r.personas_creadas || 0)} persona(s) nuevas.`, (r.error_duplicados || r.error_rostros) ? "alert" : "ok");
      else if (t.tipo === "reorganizar_rostros") toast(`Rostros reorganizados: ${num(r.expulsados || 0)} intruso(s) separados · ${num(r.fusionadas || 0)} persona(s) duplicadas fusionadas · ${num(r.agrupados || 0)} reagrupados.`);
      else if (t.tipo === "agrupar") {
        if (!r.total) toast("No hay rostros pendientes de agrupar. Pulsa «Detectar rostros» para analizar tus fotos.", "alert");
        else toast(`Agrupación: ${num(r.agrupados || 0)} rostro(s) en ${num(r.personas_creadas || 0)} persona(s) nueva(s).`);
      }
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
    marcarOtrasVistasSucias();
    if (t.tipo !== "caras") {
      await renderVista(S.vista, false);
    }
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
async function manejarAccion(btn, ev = null) {
  const acc = btn.dataset.accion;
  const id = btn.dataset.id ? Number(btn.dataset.id) : null;
  if (acc && acc.startsWith("fm-") && typeof manejarAccionGestor === "function") {
    if (await manejarAccionGestor(acc, btn, ev)) return;
  }
  switch (acc) {
    /* navegación */
    case "tam-preset": {
      const px = Number(btn.dataset.v || 220);
      aplicarTamThumb(px, true);
      return;
    }
    case "mej-cancelar-prev": {
      const r = await safe("mejora_preview_cancelar");
      if (r) toast(r.mensaje || "Cancelando comparativa…");
      return;
    }
    case "temas-carpeta": {
      const r = await safe("temas_abrir_carpeta");
      if (r) toast("Carpeta de temas personalizados abierta.");
      return;
    }
    case "temas-recargar": {
      const r = await safe("temas_lista");
      if (r && r.temas && window.VisionAIThemes) {
        if (S.estado) S.estado.temas = r.temas;
        window.VisionAIThemes.registrarTemas(r.temas);
        if (S.vista === "ajustes") await renderAjustes();
        toast(`${num(r.temas.length)} tema(s) cargados.`);
      }
      return;
    }
    case "subir-arriba": {
      const midEl = $("#mid");
      if (midEl) {
        const secAct = $("#v-" + S.vista);
        if (window.VisionAIScroll && typeof window.VisionAIScroll.irArriba === "function") {
          window.VisionAIScroll.irArriba(secAct);
        } else if (typeof midEl.scrollTo === "function") {
          midEl.scrollTo({top: 0, behavior: "smooth"});
        } else {
          midEl.scrollTop = 0;
        }
      }
      return;
    }
    case "colapsar-side": {
      const on = document.body.classList.toggle("nav-colapsada");
      try { window.localStorage.setItem("visionai_nav_colapsada", on ? "1" : "0"); } catch (_) {}
      setTimeout(() => {
        if (S.vista === "galeria") refluirGaleria();
        if (S.vista === "carpetas") refluirCarpetas();
        if (S.vista === "albumes") refluirAlbum();
        if (S.vista === "personas") refluirPersona();
        if (S.vista === "papelera") refluirPapelera();
      }, 230);
      return;
    }
    case "colapsar-right": {
      const on = document.body.classList.toggle("right-colapsada");
      try { window.localStorage.setItem("visionai_right_colapsada", on ? "1" : "0"); } catch (_) {}
      sincronizarBtnRight();
      setTimeout(() => {
        if (S.vista === "galeria") refluirGaleria();
        if (S.vista === "carpetas") refluirCarpetas();
        if (S.vista === "albumes") refluirAlbum();
        if (S.vista === "personas") refluirPersona();
        if (S.vista === "papelera") refluirPapelera();
      }, 80);
      return;
    }
    case "right-card-toggle": {
      const card = btn.closest(".right-card");
      if (!card) return;
      const col = card.classList.toggle("colapsada");
      btn.setAttribute("aria-expanded", String(!col));
      const clave = card.dataset.rcClave || "";
      if (clave) {
        if (col) S.rightCardsColapsadas.add(clave);
        else S.rightCardsColapsadas.delete(clave);
      }
      return;
    }
    case "subcarp-sel": {
      const ruta = (btn.dataset.r || "").trim();
      if (!ruta) return;
      if (S.subcarp.sel.has(ruta)) S.subcarp.sel.delete(ruta);
      else S.subcarp.sel.add(ruta);
      pintaSelSubcarp();
      return;
    }
    case "subcarp-sel-limpiar": {
      S.subcarp.sel.clear();
      pintaSelSubcarp();
      return;
    }
    case "subcarp-desvincular-lote": {
      const rutas = Array.from(S.subcarp.sel);
      if (!rutas.length) return;
      const muestra = rutas.slice(0, 5).map(r => `<div class="mono" style="font-size:11.5px;margin-top:2px">${esc(r)}</div>`).join("") +
        (rutas.length > 5 ? `<div class="mu" style="font-size:11.5px;margin-top:4px">… y ${num(rutas.length - 5)} más.</div>` : "");
      const ok = await dlgConfirm({
        titulo: `Desvincular ${num(rutas.length)} carpeta${rutas.length === 1 ? "" : "s"}`,
        peligro: true,
        ok: `Desvincular ${num(rutas.length)}`,
        texto: `Las <b>${num(rutas.length)} carpeta${rutas.length === 1 ? "" : "s"}</b> elegidas dejarán de leerse en VisionAI, saldrán del catálogo y se omitirán al sincronizar. <b>Tus archivos en el disco NO se borran ni modifican.</b>${muestra}`,
      });
      if (!ok) return;
      const r = await safe("carpetas_desvincular_lote", rutas);
      if (r) {
        const claves = new Set(rutas.map(_subcarpClave));
        const coincide = p => {
          const pc = _subcarpClave(p);
          for (const c of claves) {
            if (pc === c || pc.startsWith(c + "\\") || pc.startsWith(c + "/")) return true;
          }
          return false;
        };
        S.subcarp.sel.clear();
        // Retirar las desvinculadas de las ramas abiertas sin colapsar los padres
        for (const [k, est] of Array.from(S.subcarp.abierta.entries())) {
          if (coincide(k)) S.subcarp.abierta.delete(k);
          else if (est && Array.isArray(est.items)) {
            est.items = est.items.filter(sc => !coincide(sc.ruta));
          }
        }
        toast(r.mensaje);
        await refrescar();
        await refrescarBloqueSubcarpEnSitio();
      }
      return;
    }
    case "subcarp-toggle": {
      const ruta = (btn.dataset.r || "").trim();
      const raiz = (btn.dataset.raiz || ruta).trim();
      if (!ruta) return;
      const clave = _subcarpClave(ruta);
      const panel = $("#bloqueSubcarpPanel");
      const escSel = (typeof CSS !== "undefined" && typeof CSS.escape === "function")
        ? CSS.escape(clave) : clave.replace(/["\\]/g, "\\$&");
      const contHijos = panel && panel.querySelector(`[data-sc-children="${escSel}"]`);
      const pintarHijos = () => {
        const est = S.subcarp.abierta.get(clave);
        const abierta = !!est;
        btn.classList.toggle("on", abierta);
        if (btn.classList.contains("mini")) {
          btn.innerHTML = `${ic("folder")} ${abierta ? "Ocultar subcarpetas" : "Subcarpetas"}`;
        } else {
          btn.title = abierta ? "Ocultar subcarpetas" : "Ver subcarpetas";
        }
        if (contHijos) {
          if (!abierta) {
            contHijos.innerHTML = "";
          } else {
            contHijos.innerHTML = `<div class="subcarp-tree">` +
              (est.cargando
                ? `<p class="mu" style="padding:4px 8px;font-size:12px">Cargando subcarpetas…</p>`
                : _renderSubcarpFilas(est.items || [], raiz, 0, false) +
                  (est.truncado ? `<p class="mu" style="padding:4px 8px;font-size:11px">Mostrando ${num((est.items || []).length)} de ${num(est.total)} subcarpetas. Usa el buscador para filtrar.</p>` : "")) +
              `</div>`;
            pintaSelSubcarp();
          }
        }
      };
      if (S.subcarp.abierta.has(clave)) {
        S.subcarp.abierta.delete(clave);
        pintarHijos();
        return;
      }
      S.subcarp.abierta.set(clave, {cargando: true, items: [], truncado: false, total: 0});
      pintarHijos();
      const r = await safe("carpetas_subcarpetas", raiz, ruta, "", 200);
      if (r && S.subcarp.abierta.has(clave)) {
        S.subcarp.abierta.set(clave, {
          cargando: false,
          items: r.subcarpetas || [],
          truncado: !!r.truncado,
          total: Number(r.total || 0),
        });
        pintarHijos();
      }
      return;
    }
    case "subcarp-excl-toggle": {
      const wrap = btn.closest(".subcarp-excl") || $("#subcarpExclWrap");
      if (!wrap) return;
      const body = wrap.querySelector(".subcarp-excl-body");
      const abierta = wrap.classList.toggle("abierta");
      S.subcarp.exclAbierta = abierta;
      btn.setAttribute("aria-expanded", String(abierta));
      if (body) body.hidden = !abierta;
      return;
    }
    case "carpeta-excluida-quitar": {
      const ruta = (btn.dataset.r || "").trim();
      if (!ruta) return;
      const r = await safe("carpeta_excluida_quitar", ruta);
      if (r) {
        toast(r.mensaje || "Subcarpeta reactivada.");
        await refrescar();
        const actualizado = await refrescarBloqueSubcarpEnSitio();
        if (!actualizado) await renderVista(S.vista, false);
      }
      return;
    }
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
      const exp = !!($("#chkExport") || {}).checked;
      if (!carp) { toast("Elige primero una carpeta.", "alert"); return; }
      const r = await safe("indexar", carp, "", exp, "todas");
      if (r) { arrancarPoll(); toast("Indexado iniciado."); }
      return;
    }
    /* «Añadir carpeta» (tanda 2): alta rápida SIN análisis — registro no
       destructivo de originales (const. #3): sin mover/copiar/borrar, sin
       hashes, sin CLIP/rostros/duplicados/inferencia. El análisis posterior
       es decisión explícita del usuario («Indexar / Analizar» o «Analizar
       biblioteca»); las filas registradas no se saltan ni duplican. */
    case "sync-disco": {
      const carp = (btn.dataset.r || "").trim() || null;
      const r = await safe("sincronizar_disco", carp);
      if (r) { arrancarPoll(); toast("Buscando cambios en las carpetas del disco…"); }
      return;
    }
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
      if (!etiquetas && !rostros) { toast("Selecciona temáticas o rostros.", "alert"); return; }
      const tax = !etiquetas ? "ninguna" : lista ? "personal" : "todas";
      const r = await safe("analizar_biblioteca", lista, tax, rostros);
      if (r) { arrancarPoll(); toast("Análisis de biblioteca iniciado."); }
      return;
    }
    /* galería: filtros. La X del chip (fil-limpiar-ctx) retira el filtro de
       contexto que describe y devuelve a la galería completa. */
    case "fil-cat": S.filtros.categoria = (S.filtros.categoria === btn.dataset.v ? null : btn.dataset.v); return renderVista();
    case "tema-sec-mas": {
      const secEl = btn && btn.closest ? btn.closest(".tema-sec") : null;
      if (secEl) return _cargarSeccionTematica(secEl, true);
      return;
    }
    case "fil-fav": S.filtros.favorito = !S.filtros.favorito; return renderVista();
    case "fil-video": S.filtros.video = !S.filtros.video; if (S.filtros.video) S.filtros.imagen = false; return renderVista();
    case "fil-imagen": S.filtros.imagen = !S.filtros.imagen; if (S.filtros.imagen) S.filtros.video = false; return renderVista();
    case "fil-todas": {
      S.filtros.video = false; S.filtros.imagen = false; S.filtros.favorito = false;
      S.filtros.categoria = null; S.filtros.q = "";
      if ($("#q")) $("#q").value = "";
      return renderVista();
    }
    case "fil-limpiar-ctx": S.filtros.etiqueta = null; S.filtros.album_id = null;
      S.filtros.persona_id = null; S.filtros.categoria = null;
      S.ctxNombre = null; return go("galeria", S.filtros, null);
    case "modo-sel": S.modoSel = !S.modoSel; $$('.ph').forEach(f => f.classList.toggle("modo-sel", S.modoSel)); btn.classList.toggle("on", S.modoSel); return;
    case "cargar-mas": return cargarMas();
    /* selección: «Seleccionar todo» selecciona TODOS los archivos que coinciden
       con el filtro, la carpeta abierta o la persona abierta */
    case "sel-todo": {
      if (S.vista === "carpetas" && S.carp.abierta) {
        let ids = (S.carp.items || []).map(it => it.id);
        if (API() && typeof API().carpeta_ids === "function") {
          const r = await safe("carpeta_ids", S.carp.abierta, !!S.carp.recursiva, S.carp.filtros);
          if (r && Array.isArray(r.ids)) ids = r.ids;
        }
        ids.forEach(fid => S.sel.add(fid));
        pintaSel();
        if (ids.length > (S.carp.items || []).length) toast(`${num(ids.length)} archivos seleccionados en la carpeta.`);
        return;
      }
      if (S.vista === "albumes" && S.alb.abierto) {
        let ids = (S.alb.items || []).map(it => it.id);
        if (API() && typeof API().listar_ids === "function") {
          const r = await safe("listar_ids", Object.assign({}, S.alb.filtros, {album_id: S.alb.abierto.id}));
          if (r && Array.isArray(r.ids)) ids = r.ids;
        }
        ids.forEach(fid => S.sel.add(fid));
        pintaSel();
        if (ids.length > (S.alb.items || []).length) toast(`${num(ids.length)} archivos seleccionados en el álbum.`);
        return;
      }
      if (S.vista === "personas" && S.pers.abierta) {
        let ids = (S.pers.items || []).map(it => it.id);
        if (API() && typeof API().listar_ids === "function") {
          const r = await safe("listar_ids", Object.assign({}, S.pers.filtros, {persona_id: S.pers.abierta.id}));
          if (r && Array.isArray(r.ids)) ids = r.ids;
        }
        ids.forEach(fid => S.sel.add(fid));
        pintaSel();
        if (ids.length > (S.pers.items || []).length) toast(`${num(ids.length)} archivos seleccionados.`);
        return;
      }
      let ids = S.items.map(it => it.id);
      if (API() && typeof API().listar_ids === "function") {
        const r = await safe("listar_ids", S.filtros);
        if (r && Array.isArray(r.ids)) ids = r.ids;
      }
      ids.forEach(fid => S.sel.add(fid));
      pintaSel();
      if (ids.length > S.items.length) toast(`${num(ids.length)} archivos seleccionados.`);
      return;
    }
    case "sel-mejorar": {
      const ids = idsSel();
      if (!ids.length) { toast("Selecciona al menos una foto o vídeo.", "alert"); return; }
      S.mej.pickMode = false;
      S.modoSel = false;
      S.sel.clear();
      pintaSel();
      const res = await safe("mejora_archivos_info", ids);
      const archivos = (res && res.archivos) || [];
      if (!archivos.length) { toast("No se pudieron cargar los archivos seleccionados.", "alert"); return; }
      S.mej.lote = archivos;
      S.mej.loteOrigen = archivos.length > 1 ? "Selección directa" : null;
      S.mej.fileId = archivos[0].id;
      S.mej.scrubSec = 0;
      mejResetPreviews(true);
      return go("mejorar");
    }
    case "sel-limpiar": S.sel.clear(); pintaSel(); return;
    /* carpetas (vista separada de la galería) */
    case "carp-orden-lista": {
      S.carp.ordenLista = btn.dataset.v || "n";
      S.carp.pagLista = 60;
      return renderVista("carpetas");
    }
    case "carp-lista-mas": {
      S.carp.pagLista = (Number(S.carp.pagLista) || 60) + 60;
      const wrap = $("#carpListaWrap");
      if (wrap) {
        soltarThumbs(wrap);
        wrap.innerHTML = _pintaTarjetasCarpetas(_carpetasFiltradasOrdenadas());
        observarThumbs(wrap, $("#v-carpetas"));
      }
      return;
    }
    case "carp-dups-otras": {
      if (!S.carp.abierta) return;
      const r = await safe("duplicados_carpeta_en_otras", S.carp.abierta, !!S.carp.recursiva);
      if (r) {
        arrancarPoll();
        toast("Buscando duplicados de esta carpeta en otras carpetas…");
        await go("duplicados");
      }
      return;
    }
    case "carp-abrir": {
      const ruta = (btn.dataset.r || "").trim();
      if (!ruta) return;
      if (S.carp.modoSel || S.carp.sel.size > 0) {
        if (S.carp.sel.has(ruta)) S.carp.sel.delete(ruta); else S.carp.sel.add(ruta);
        pintaSelCarp();
        return;
      }
      const midEl = $("#mid");
      if (midEl && !S.carp.abierta) {
        S.carp.scrollIndice = midEl.scrollTop;
        S.carp.ultimaRuta = ruta;
        const cardEl = btn && btn.closest ? btn.closest(".folder-card") : null;
        S.carp.ultimaOffsetY = (cardEl && typeof cardEl.getBoundingClientRect === "function" && typeof midEl.getBoundingClientRect === "function")
          ? Math.round(cardEl.getBoundingClientRect().top - midEl.getBoundingClientRect().top)
          : null;
      }
      S.carp.abierta = ruta;
      S.carp.recursiva = btn.dataset.agrupada === "1";
      sincronizarEstiloVista("carpetas");
      S.sel.clear();
      pintaSel();
      if (midEl) midEl.scrollTop = 0;
      await renderCarpetas(() => S.vista === "carpetas");
      renderRight();
      return;
    }
    case "carp-sel-toggle": {
      const ruta = (btn.dataset.r || "").trim();
      if (!ruta) return;
      if (S.carp.sel.has(ruta)) S.carp.sel.delete(ruta); else S.carp.sel.add(ruta);
      pintaSelCarp();
      return;
    }
    case "carp-modo-sel": {
      S.carp.modoSel = !S.carp.modoSel;
      btn.classList.toggle("on", S.carp.modoSel);
      pintaSelCarp();
      return;
    }
    case "carp-sel-todo": {
      _carpetasFiltradasOrdenadas().forEach(c => S.carp.sel.add(c.ruta));
      pintaSelCarp();
      return;
    }
    case "carp-sel-limpiar": {
      S.carp.sel.clear();
      S.carp.modoSel = false;
      pintaSelCarp();
      return;
    }
    case "carp-desvincular-lote": {
      const rutas = Array.from(S.carp.sel);
      if (!rutas.length) return;
      const ok = await dlgConfirm({
        titulo: `Desvincular ${num(rutas.length)} carpeta${rutas.length === 1 ? "" : "s"}`,
        peligro: true,
        ok: `Desvincular ${num(rutas.length)}`,
        texto: `Las <b>${num(rutas.length)} carpeta${rutas.length === 1 ? "" : "s"}</b> elegidas dejarán de leerse en VisionAI y sus entradas saldrán del catálogo. <b>Tus archivos originales en el disco NO se borran ni modifican.</b>`,
      });
      if (!ok) return;
      const r = await safe("carpetas_desvincular_lote", rutas);
      if (r) {
        S.carp.sel.clear();
        S.carp.modoSel = false;
        quitarCarpetasEnSitio(rutas);
        toast(r.mensaje);
        await refrescar();
      }
      return;
    }
    case "carp-papelera-lote": {
      const rutas = Array.from(S.carp.sel);
      if (!rutas.length) return;
      const ok = await dlgConfirm({
        titulo: `Mover ${num(rutas.length)} carpeta${rutas.length === 1 ? "" : "s"} a la papelera`,
        peligro: true,
        ok: `Enviar a papelera`,
        texto: `Todos los archivos de las <b>${num(rutas.length)} carpeta${rutas.length === 1 ? "" : "s"}</b> seleccionadas pasarán a la papelera de VisionAI (recuperables 30 días; desde Papelera podrás borrarlos definitivamente del disco).`,
      });
      if (!ok) return;
      const r = await safe("carpetas_papelera_lote", rutas);
      if (r) {
        S.carp.sel.clear();
        S.carp.modoSel = false;
        quitarCarpetasEnSitio(rutas);
        toast(r.mensaje);
        await refrescar();
      }
      return;
    }
    case "carp-volver": {
      S.carp.abierta = null;
      S.carp.items = [];
      S.carp.total = 0;
      sincronizarEstiloVista("carpetas");
      S.sel.clear();
      pintaSel();
      const contInd = $("#carpIndiceVista");
      const contAb = $("#carpAbiertaVista");
      if (contInd && contInd.children && contInd.children.length > 0) {
        if (contAb) {
          if (window.VisionAIVirtual) window.VisionAIVirtual.limpiarContenedor(contAb);
          soltarThumbs(contAb);
          contAb.innerHTML = "";
          contAb.hidden = true;
        }
        contInd.hidden = false;
        const escRuta = (S.carp.ultimaRuta && typeof CSS !== "undefined" && typeof CSS.escape === "function")
          ? `.folder-card[data-r="${CSS.escape(S.carp.ultimaRuta)}"]` : null;
        _restaurarIndiceScroll(
          contInd,
          S.carp.scrollIndice,
          escRuta,
          S.carp.ultimaOffsetY,
          S.carp.ultimaRuta ? (c => c && c.ruta === S.carp.ultimaRuta) : null
        );
        pintaSelCarp();
        observarThumbs(contInd);
        observarScrollInfinito(contInd);
        renderRight();
        return;
      }
      return renderVista("carpetas");
    }
    case "carp-recursiva": {
      S.carp.recursiva = !S.carp.recursiva;
      return renderVista("carpetas");
    }
    case "carp-fil-fav": {
      S.carp.filtros.favorito = !S.carp.filtros.favorito;
      return renderVista("carpetas");
    }
    case "carp-fil-video": {
      S.carp.filtros.video = !S.carp.filtros.video;
      if (S.carp.filtros.video) S.carp.filtros.imagen = false;
      return renderVista("carpetas");
    }
    case "carp-fil-imagen": {
      S.carp.filtros.imagen = !S.carp.filtros.imagen;
      if (S.carp.filtros.imagen) S.carp.filtros.video = false;
      return renderVista("carpetas");
    }
    case "carp-orden-sel": {
      S.carp.filtros.orden = btn.dataset.v || "recientes";
      return renderVista("carpetas");
    }
    case "carp-mas": return cargarMasCarpeta();
    case "carp-conservar-sel": {
      if (!S.carp.abierta || !S.sel.size) return;
      const elegidos = new Set(idsSel());
      let todosIds = (S.carp.items || []).map(x => x.id);
      if (API() && typeof API().carpeta_ids === "function") {
        const resIds = await safe("carpeta_ids", S.carp.abierta, !!S.carp.recursiva, S.carp.filtros);
        if (resIds && Array.isArray(resIds.ids)) todosIds = resIds.ids;
      }
      const aPapelera = todosIds.filter(fid => !elegidos.has(fid));
      if (!aPapelera.length) {
        toast("Ya tienes seleccionados todos los archivos de esta vista.");
        return;
      }
      const ok = await dlgConfirm({
        titulo: "Conservar elegidos y papelar el resto",
        peligro: true,
        ok: `Conservar ${num(elegidos.size)} y papelar ${num(aPapelera.length)}`,
        texto: `Se <b>conservarán ${num(elegidos.size)} archivo${elegidos.size === 1 ? "" : "s"}</b> elegido${elegidos.size === 1 ? "" : "s"} y los otros <b>${num(aPapelera.length)} archivo${aPapelera.length === 1 ? "" : "s"}</b> de esta carpeta irán a la papelera reversible de 30 días. Los originales en tu disco <b>no se tocan</b>.`,
      });
      if (!ok) return;
      const r = await safe("papelera", aPapelera);
      if (r) {
        S.sel.clear();
        quitarItemsEnSitio(aPapelera);
        toast(`Conservados ${num(elegidos.size)} archivo(s); ${r.mensaje}`);
        await refrescar();
      }
      return;
    }
    /* menú «Más acciones» de la barra: abre/cierra el menú agrupado */
    case "sel-mas": {
      if (menuSelAbierto()) cierraMenuSel(false); else abreMenuSel();
      return;
    }
    case "album-add": return accionAlbumAdd();
    case "mover-carpeta": return accionMoverACarpetaIds();
    case "sacar-carpeta": {
      const ids = idsSel();
      if (!ids.length) return;
      const r = await safe("gestor_sacar_de_carpeta", [], [], ids);
      if (r && r.ok) {
        toast(r.mensaje || "Archivos sacados a la carpeta superior.");
        for (const fid of ids) _visorCacheLimpiar(fid);
        S.sel.clear(); S.modoSel = false; pintaSel();
        S.vistasSucias.add("carpetas");
        S.vistasSucias.add("duplicados");
      }
      return;
    }
    case "tematica-asignar": return accionTematicaAsignar();
    case "tematica-quitar": {
      const ids = idsSel();
      if (!ids.length) return;
      const r = await safe("tematica_quitar", ids);
      if (r) {
        toast(`${r.n} archivo(s) pasados a Sin clasificar (deshacible).`);
        S.sel.clear(); pintaSel();
        const set = new Set(ids.map(Number));
        for (const it of S.items) { if (set.has(Number(it.id))) it.tematica = ""; }
        for (const fid of set) _visorCacheLimpiar(fid);
        await refrescar();
        if (S.vista === "galeria" && S.filtros.categoria && S.filtros.categoria !== "__sin_clasificar__") {
          quitarItemsEnSitio(ids);
        }
      }
      return;
    }
    case "tematica-nueva": {
      const nombre = await dlgPrompt({titulo: "Nueva temática", placeholder: "Ej.: Recetas, Trabajo, Viaje", ok: "Crear"});
      if (!nombre) return;
      const r = await safe("tematica_crear", nombre);
      if (r) { toast(`Temática «${r.nombre}» creada.`); await refrescar(); return renderVista("galeria"); }
      return;
    }
    case "tematica-renombrar": {
      const actual = btn.dataset.v || "";
      if (!actual) return;
      const nuevo = await dlgPrompt({titulo: "Renombrar temática", valor: actual, ok: "Renombrar"});
      if (!nuevo || nuevo === actual) return;
      const r = await safe("tematica_renombrar", actual, nuevo);
      if (r) { toast(`Temática renombrada a «${nuevo}».`); await refrescar(); return renderVista("galeria"); }
      return;
    }
    case "tematica-borrar": {
      const actual = btn.dataset.v || "";
      if (!actual) return;
      const ok = await dlgConfirm({
        titulo: "Eliminar temática", peligro: true, ok: "Eliminar temática",
        texto: `La temática «<b>${esc(actual)}</b>» se eliminará y sus archivos pasarán a Sin clasificar. <b>No se borra ningún archivo.</b>`,
      });
      if (!ok) return;
      const r = await safe("tematica_borrar", actual);
      if (r) { toast(r.mensaje || "Temática eliminada."); await refrescar(); return renderVista("galeria"); }
      return;
    }
    case "visor-tematica-mover": return accionTematicaAsignar([id]);
    case "visor-tematica-quitar": {
      const r = await safe("tematica_quitar", [id]);
      if (r) {
        toast("Quitado de la temática → Sin clasificar (deshacible).");
        _visorCacheLimpiar(id);
        for (const it of S.items) {
          if (Number(it.id) === Number(id)) { it.tematica = ""; it.categoria = ""; }
        }
        if (S.vista === "galeria" && S.filtros.categoria && S.filtros.categoria !== "__sin_clasificar__") {
          quitarItemsEnSitio([id]);
        }
        await refrescar();
        await abrirVisor(id, S.navIds, S.dupGrupoId, true);
      }
      return;
    }
    case "grid-perfecto-toggle": {
      const clave = claveEstiloVista();
      S.gridPerfecto = !S.gridPerfecto;
      if (!S.gridPorVista) S.gridPorVista = {};
      S.gridPorVista[clave] = S.gridPerfecto;
      _guardarEstilosPorVista();
      if (document.body && document.body.classList) {
        document.body.classList.toggle("grid-perfecto", S.gridPerfecto);
      }
      if (S.vista === "galeria" && $("#grid")) {
        const g = $("#grid");
        if (!(window.VisionAIScroll && window.VisionAIScroll.refluir(g))) {
          const W = g.clientWidth || anchoMedible("grid");
          if (W) redistribuirGrid(g, numColumnas(W), W);
        }
      } else if (S.vista === "carpetas" && S.carp.abierta && $("#grid-carpeta")) {
        const g = $("#grid-carpeta");
        if (!(window.VisionAIScroll && window.VisionAIScroll.refluir(g))) {
          const W = g.clientWidth || anchoMedible("grid-carpeta");
          if (W) carpCols = _redistribuirEn(g, numColumnas(W), W, S.carp.items, figFoto);
        }
      } else if (S.vista === "albumes" && S.alb.abierto && $("#grid-album")) {
        const g = $("#grid-album");
        if (!(window.VisionAIScroll && window.VisionAIScroll.refluir(g))) {
          const W = g.clientWidth || anchoMedible("grid-album");
          if (W) albCols = _redistribuirEn(g, numColumnas(W), W, S.alb.items, figFoto);
        }
      } else if (S.vista === "personas" && S.pers.abierta && $("#grid-persona")) {
        const g = $("#grid-persona");
        if (!(window.VisionAIScroll && window.VisionAIScroll.refluir(g))) {
          const W = g.clientWidth || anchoMedible("grid-persona");
          if (W) persCols = _redistribuirEn(g, numColumnas(W), W, S.pers.items, figFoto);
        }
      } else if (S.vista === "papelera" && $("#grid-papelera")) {
        const g = $("#grid-papelera");
        if (!(window.VisionAIScroll && window.VisionAIScroll.refluir(g))) {
          const W = g.clientWidth || anchoMedible("grid-papelera");
          if (W) papCols = _redistribuirEn(g, numColumnas(W), W, S.pap.items, figFotoPapelera);
        }
      }
      const cont = _contEstiloActual(S.vista);
      (cont && cont.querySelectorAll ? cont : document).querySelectorAll('[data-accion="grid-perfecto-toggle"]').forEach(b => {
        b.classList.toggle("on", S.gridPerfecto);
        b.textContent = S.gridPerfecto ? "Cuadrícula ✓" : "Cuadrícula";
      });
      toast(S.gridPerfecto ? "Modo cuadrícula perfecta activado en esta vista." : "Modo proporción real (masonry) activado en esta vista.");
      return;
    }
    case "modo-etiquetar": {
      S.modoEtiquetar = !S.modoEtiquetar;
      if (!S.modoEtiquetar) S.etqMostrarTodas = false;
      return renderVista("galeria");
    }
    case "etq-mostrar-todas": {
      S.etqMostrarTodas = !S.etqMostrarTodas;
      return renderVista("galeria");
    }
    case "etq-card-tema": return accionTematicaAsignar([id]);
    case "etq-card-persona": return accionCaraAsignar([id]);
    case "etq-card-ok": {
      const r = await safe("archivo_confirmar_etiquetado", [id], true);
      if (r) {
        toast("Archivo confirmado como revisado.");
        if (S.vista === "galeria" && S.modoEtiquetar && !S.etqMostrarTodas) {
          quitarItemsEnSitio([id]);
        }
        if (S.visorId === id && S.modoEtiquetar && !S.etqMostrarTodas) {
          cerrarVisor();
        }
      }
      return;
    }
    case "visor-persona-anadir": return accionCaraAsignar([id || S.visorId]);
    case "visor-personas-fijar": return accionFijarPersonas([id || S.visorId], true);
    case "cara-fijar-personas": return accionFijarPersonas(null, false);
    case "visor-dibujar-rostro": {
      if (!S.visorMostrarCaras) {
        S.visorMostrarCaras = true;
        if (S.visorId) await abrirVisor(S.visorId, S.navIds, S.dupGrupoId, false);
      }
      _actualizarModoDibujoRostro(!S.visorDibujandoRostro);
      return;
    }
    case "visor-cara-sel": {
      const pid = Number(btn.dataset.pid);
      if (!pid) return;
      if (S.visorCarasSel.has(pid)) S.visorCarasSel.delete(pid);
      else S.visorCarasSel.add(pid);
      _pintaSelCarasVisor();
      return;
    }
    case "visor-ts-sel": {
      const lid = Number(btn.dataset.lid);
      if (!lid) return;
      if (S.visorTiemposSel.has(lid)) S.visorTiemposSel.delete(lid);
      else S.visorTiemposSel.add(lid);
      _pintaSelTiemposVisor();
      return;
    }
    case "visor-ts-sel-libres": {
      const menu = $("#visorTiemposMenu");
      S.visorTiemposSel.clear();
      if (menu) {
        $$('.vtm-row[data-vtm-libre="1"]', menu).forEach(r => {
          const lid = Number(r.dataset.vtmLid);
          if (lid) S.visorTiemposSel.add(lid);
        });
      }
      _pintaSelTiemposVisor();
      return;
    }
    case "visor-ts-sel-todos": {
      const menu = $("#visorTiemposMenu");
      S.visorTiemposSel.clear();
      if (menu) {
        $$(".vtm-row[data-vtm-lid]", menu).forEach(r => {
          const lid = Number(r.dataset.vtmLid);
          if (lid) S.visorTiemposSel.add(lid);
        });
      }
      _pintaSelTiemposVisor();
      return;
    }
    case "visor-ts-sel-limpiar": {
      S.visorTiemposSel.clear();
      _pintaSelTiemposVisor();
      return;
    }
    case "visor-ts-asignar": {
      const fid = id || S.visorId;
      const lids = Array.from(S.visorTiemposSel);
      if (!fid || !lids.length) return;
      const personas = await safe("personas_lista") || [];
      const opciones = personas.map(p => ({id: p.id, label: p.nombre, sub: `${p.n} rostros`}));
      opciones.push({id: "nueva", label: "Nueva persona…", sub: "crear y asignar"});
      const op = await dlgLista({
        titulo: `Asignar ${lids.length} minuto${lids.length === 1 ? "" : "s"} a una persona`,
        texto: `Los <b>${lids.length} minuto${lids.length === 1 ? "" : "s"}</b> seleccionados quedarán asignados a la persona elegida sin quitar ni sustituir a las demás personas del vídeo.`,
        buscar: true,
        permitirCrear: true,
        etiquetaCrear: q => `Crear persona «${q}» y asignar`,
        opciones,
      });
      if (!op) return;
      let r = null;
      if (op.creado || op.id === "nueva") {
        const nombre = op.creado
          ? op.nombre
          : await dlgPrompt({titulo: "Nueva persona", placeholder: "Nombre (p. ej.: Marta)", ok: "Crear y asignar"});
        if (!nombre) return;
        r = await safe("caras_crear_y_asociar", [fid], nombre, false, lids);
      } else {
        r = await safe("caras_asociar", [fid], op.id, false, lids);
      }
      if (r) {
        S.visorTiemposSel.clear();
        _visorCacheLimpiar(fid);
        marcarOtrasVistasSucias(["personas"]);
        if (r.personas_eliminadas && r.personas_eliminadas.length) {
          await _aplicarPersonasEliminadasUI(r.personas_eliminadas, r.person_id ? [r.person_id] : []);
        }
        toast(r.mensaje || "Minutos asignados.");
        if (S.visorId === fid) await abrirVisor(fid, S.navIds, S.dupGrupoId, true);
      }
      return;
    }
    case "visor-ts-rechazar": {
      const fid = id || S.visorId;
      const lids = Array.from(S.visorTiemposSel);
      if (!fid || !lids.length) return;
      const r = await safe("cara_links_rechazar", lids);
      if (r) {
        S.visorTiemposSel.clear();
        _visorCacheLimpiar(fid);
        marcarOtrasVistasSucias(["personas"]);
        if (r.personas_eliminadas && r.personas_eliminadas.length) {
          await _aplicarPersonasEliminadasUI(r.personas_eliminadas, r.personas_afectadas || []);
        }
        toast(r.mensaje || "Minutos descartados.");
        if (S.visorId === fid) await abrirVisor(fid, S.navIds, S.dupGrupoId, true);
      }
      return;
    }
    case "visor-caras-sel-limpiar": {
      S.visorCarasSel.clear();
      _pintaSelCarasVisor();
      const bTod = document.querySelector('#visor [data-accion="visor-caras-sel-todas"]');
      if (bTod) bTod.textContent = "Seleccionar todas";
      return;
    }
    case "visor-caras-sel-todas": {
      const visor = $("#visor");
      const pids = visor
        ? $$(".visor-face-row[data-vfr-pid]", visor).map(r => Number(r.dataset.vfrPid)).filter(Boolean)
        : [];
      const todasMarcadas = pids.length > 0 && pids.every(p => S.visorCarasSel.has(p));
      S.visorCarasSel.clear();
      if (!todasMarcadas) pids.forEach(p => S.visorCarasSel.add(p));
      _pintaSelCarasVisor();
      btn.textContent = todasMarcadas ? "Seleccionar todas" : "Ninguna";
      return;
    }
    case "visor-caras-fusionar-lote": {
      const fid = id || S.visorId;
      const pids = Array.from(S.visorCarasSel);
      if (!pids.length) return;
      const todas = await safe("personas_lista") || [];
      const visorEl = $("#visor");
      const enArchivo = new Set(
        visorEl ? $$(".visor-face-row[data-vfr-pid]", visorEl).map(r => Number(r.dataset.vfrPid)).filter(Boolean) : []
      );
      const selSet = new Set(pids);
      const candidatas = (pids.length === 1
        ? todas.filter(p => Number(p.id) !== Number(pids[0]))
        : todas.slice()
      ).sort((a, b) => {
        const aSel = selSet.has(Number(a.id)) ? 1 : 0;
        const bSel = selSet.has(Number(b.id)) ? 1 : 0;
        if (aSel !== bSel) return bSel - aSel;
        const aArch = enArchivo.has(Number(a.id)) ? 1 : 0;
        const bArch = enArchivo.has(Number(b.id)) ? 1 : 0;
        if (aArch !== bArch) return bArch - aArch;
        const aNom = a.anonyma ? 0 : 1;
        const bNom = b.anonyma ? 0 : 1;
        if (aNom !== bNom) return bNom - aNom;
        return (b.n || 0) - (a.n || 0);
      });
      const nomUnica = pids.length === 1
        ? ((todas.find(p => Number(p.id) === Number(pids[0])) || {}).nombre || `Persona ${pids[0]}`)
        : "";
      const op = await dlgLista({
        titulo: pids.length === 1 ? `Fusionar «${nomUnica}» con…` : `Fusionar ${pids.length} personas en una sola`,
        buscar: true,
        permitirCrear: true,
        etiquetaCrear: q => `Crear persona «${q}» y fusionar`,
        texto: pids.length === 1
          ? `Elige qué persona del catálogo es la misma que <b>${esc(nomUnica)}</b>. Un solo «Deshacer» revierte todo.`
          : `Indica qué persona <b>conservará la identidad</b> al unir las <b>${pids.length} seleccionadas</b> (aparecen primero arriba; también puedes buscar o crear una nueva). Un solo «Deshacer» revierte todo.`,
        opciones: candidatas.map(p => {
          const base = `${p.n} rostro${p.n === 1 ? "" : "s"}`;
          const extra = selSet.has(Number(p.id)) ? " · seleccionada" : (enArchivo.has(Number(p.id)) ? " · en este archivo" : "");
          return {label: p.nombre, sub: base + extra, pid: p.id};
        }),
      });
      if (!op) return;
      if (op.creado) {
        const rc = await safe("persona_crear", op.nombre);
        if (!rc) return;
        op.pid = rc.id;
        op.label = op.nombre;
      }
      const idsFusion = Array.from(new Set([...pids, Number(op.pid)]));
      const r = await safe("personas_fusionar", idsFusion, Number(op.pid));
      if (r) {
        const destId = Number(op.pid);
        const origenes = idsFusion.filter(x => Number(x) !== destId);
        S.visorCarasSel.clear();
        _visorCacheLimpiar();
        marcarOtrasVistasSucias(["personas"]);
        if (typeof actualizarTarjetasPersonasEnSitio === "function") {
          await actualizarTarjetasPersonasEnSitio(origenes, [destId], true);
        }
        if (S.vista === "personas" && S.pers.abierta) {
          const abiertaId = Number(S.pers.abierta.id);
          if (origenes.includes(abiertaId) || abiertaId === destId) {
            S.pers.abierta = {id: destId, nombre: op.label || S.pers.abierta.nombre};
            await renderVista("personas", false);
          }
        }
        if (fid && S.visorId === fid) {
          await abrirVisor(fid, S.navIds, S.dupGrupoId, true);
        }
        toast(r.mensaje || "Personas fusionadas en una sola identidad (deshacible).");
        await refrescar();
      }
      return;
    }
    case "visor-caras-no-personas-lote": {
      const fid = id || S.visorId;
      return _rechazarNoPersonasDesdeVisor(Array.from(S.visorCarasSel), fid);
    }
    case "visor-cara-no-persona": {
      const fid = id || S.visorId;
      const pid = Number(btn.dataset.pid);
      if (!pid) return;
      return _rechazarNoPersonasDesdeVisor([pid], fid);
    }
    case "visor-caras-rechazar-lote": {
      const fid = id || S.visorId;
      const pids = Array.from(S.visorCarasSel);
      if (!fid || !pids.length) return;
      const r = await safe("caras_rechazar_personas_de_archivo", fid, pids);
      if (r) {
        S.visorCarasSel.clear();
        _visorCacheLimpiar(fid);
        marcarOtrasVistasSucias(["personas"]);
        const salioVista = await _aplicarPersonasEliminadasUI(r.personas_eliminadas || [], r.personas_afectadas || pids);
        const enRechazada = !salioVista && S.vista === "personas" && S.pers.abierta
          && pids.includes(Number(S.pers.abierta.id));
        if (enRechazada) {
          quitarItemsEnSitio([fid]);
          cerrarVisor();
        } else if (!salioVista && S.visorId === fid) {
          await abrirVisor(fid, S.navIds, S.dupGrupoId, true);
        }
        toast(r.mensaje || "Personas quitadas de este archivo (deshacible).");
        await refrescar();
      }
      return;
    }
    case "visor-cara-reasignar": {
      const pid = Number(btn.dataset.pid);
      const nom = (btn.dataset.n || "").trim() || `Persona ${pid}`;
      if (!id || !pid) return;
      return accionCambiarPersona([id], pid, nom, true);
    }
    case "visor-link-asignar": {
      const lid = Number(btn.dataset.lid);
      const fid = id || S.visorId;
      if (!lid) return;
      const personas = await safe("personas_lista") || [];
      const op = await dlgLista({
        titulo: "Asignar rostro a una persona",
        texto: "Elige a quién corresponde este recuadro o escribe un nombre nuevo.",
        buscar: true,
        permitirCrear: true,
        etiquetaCrear: q => `Crear persona «${q}» y asignar`,
        opciones: personas.map(p => ({id: p.id, label: p.nombre, sub: `${p.n} rostros`})),
      });
      if (!op) return;
      const r = await safe("cara_link_asignar", lid, op.creado ? null : op.id, op.creado ? op.nombre : null);
      if (r) {
        if (fid) _visorCacheLimpiar(fid);
        marcarOtrasVistasSucias(["personas"]);
        if (r.personas_eliminadas && r.personas_eliminadas.length) {
          _aplicarPersonasEliminadasUI(r.personas_eliminadas, [r.person_id]);
        } else if (typeof actualizarTarjetasPersonasEnSitio === "function") {
          actualizarTarjetasPersonasEnSitio([], [r.person_id], false);
        }
        toast(r.mensaje || `Rostro asignado a «${r.nombre}».`);
        await refrescar();
        if (S.visorId) await abrirVisor(S.visorId, S.navIds, S.dupGrupoId, true);
      }
      return;
    }
    case "visor-link-rechazar": {
      const lid = Number(btn.dataset.lid);
      const fid = id || S.visorId;
      if (!lid) return;
      const r = await safe("cara_link_rechazar", lid);
      if (r) {
        if (fid) _visorCacheLimpiar(fid);
        if (r.personas_eliminadas && r.personas_eliminadas.length) {
          _aplicarPersonasEliminadasUI(r.personas_eliminadas);
        }
        toast(r.mensaje || "Recuadro descartado como «no es rostro».");
        if (S.visorId) await abrirVisor(S.visorId, S.navIds, S.dupGrupoId, true);
      }
      return;
    }
    case "pers-foto-reasignar": {
      if (!S.pers.abierta) return;
      const ids = idsSel();
      if (!ids.length) return;
      return accionCambiarPersona(ids, S.pers.abierta.id, S.pers.abierta.nombre, false);
    }
    case "visor-persona-portada": {
      const pid = Number(btn.dataset.pid);
      const nom = (btn.dataset.n || "").trim() || `Persona ${pid}`;
      if (!id || !pid) return;
      const r = await safe("persona_portada", pid, id);
      if (r) {
        marcarOtrasVistasSucias(["personas"]);
        if (typeof actualizarTarjetasPersonasEnSitio === "function") {
          actualizarTarjetasPersonasEnSitio([], [pid], true);
        }
        toast(`Foto fijada como portada de «${nom}».`);
      }
      return;
    }
    case "visor-caras-toggle": {
      S.visorMostrarCaras = !S.visorMostrarCaras;
      const vp = document.querySelector("#visor .vp");
      if (vp && vp._pintarCarasVideo) {
        vp._pintarCarasVideo();
        btn.innerHTML = `${ic("eye")} ${S.visorMostrarCaras ? "Ocultar recuadros" : "Mostrar recuadros"}`;
        return;
      }
      if (S.visorId) await abrirVisor(S.visorId, S.navIds, S.dupGrupoId, false);
      return;
    }
    case "fav": {
      const ids = idsSel();
      const r = await safe("favorito", ids, true);
      if (r) {
        toast(`${r.n} foto(s) marcadas como favoritas.`);
        S.sel.clear();
        pintaSel();
        actualizarFavoritoEnSitio(ids, true);
      }
      return;
    }
    case "cara-asignar": return accionCaraAsignar();
    case "pers-foto-rechazar": {
      if (!S.pers.abierta) return accionCaraRechazar();
      const ids = idsSel();
      if (!ids.length) return;
      const pidAct = S.pers.abierta.id;
      const nomAct = S.pers.abierta.nombre;
      const r = await safe("caras_rechazar", ids, pidAct);
      if (r !== null) {
        for (const fid of ids) _visorCacheLimpiar(fid);
        toast(r.mensaje || `Quitados ${ids.length} archivo(s) de «${nomAct}» (deshacible).`);
        S.sel.clear();
        const salioVista = await _aplicarPersonasEliminadasUI(r.personas_eliminadas || [], [pidAct]);
        if (!salioVista) quitarItemsEnSitio(ids);
        await refrescar();
        if (!r.directo) arrancarPoll();
      }
      return;
    }
    case "visor-cara-rechazar": {
      const pid = Number(btn.dataset.pid);
      const nom = (btn.dataset.n || "").trim() || `Persona ${pid}`;
      if (!id || !pid) return;
      const r = await safe("caras_rechazar", [id], pid);
      if (r !== null) {
        _visorCacheLimpiar(id);
        toast(r.mensaje || `Marcado que este archivo no pertenece a «${nom}» (deshacible).`);
        const salioVista = await _aplicarPersonasEliminadasUI(r.personas_eliminadas || [], [pid]);
        if (!salioVista) {
          if (S.vista === "personas" && S.pers.abierta && Number(S.pers.abierta.id) === pid) {
            quitarItemsEnSitio([id]);
            cerrarVisor();
          } else {
            await abrirVisor(id, S.navIds, S.dupGrupoId, true);
          }
        }
        await refrescar();
        if (!r.directo) arrancarPoll();
      }
      return;
    }
    case "cara-rechazar": return accionCaraRechazar();
    case "papelera": return accionPapelera(idsSel());
    case "deshacer": {
      const r = await safe("deshacer");
      if (r) {
        const midEl = $("#mid");
        const yPrev = midEl ? midEl.scrollTop : 0;
        toast(r.mensaje);
        await refrescar();
        await renderVista(S.vista, false);
        if (midEl) midEl.scrollTop = yPrev;
      }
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
      if (!S.alb.abierto && (S.alb.modoSel || S.alb.sel.size > 0)) {
        if (S.alb.sel.has(id)) S.alb.sel.delete(id); else S.alb.sel.add(id);
        pintaSelAlb();
        return;
      }
      let nom = (btn.dataset.n || "").trim();
      if (!nom) {
        const alb = (S.alb.lista || []).find(a => Number(a.id) === id)
          || (await safe("albums_lista") || []).find(a => Number(a.id) === id);
        nom = alb ? alb.nombre : `Álbum ${id}`;
      }
      const midEl = $("#mid");
      if (midEl && !S.alb.abierto) {
        S.alb.scrollIndice = midEl.scrollTop;
        S.alb.ultimaId = id;
        const cardEl = btn && btn.closest ? btn.closest(".album-card") : null;
        S.alb.ultimaOffsetY = (cardEl && typeof cardEl.getBoundingClientRect === "function" && typeof midEl.getBoundingClientRect === "function")
          ? Math.round(cardEl.getBoundingClientRect().top - midEl.getBoundingClientRect().top)
          : null;
      }
      S.alb.abierto = {id, nombre: nom};
      S.alb.items = [];
      S.alb.total = 0;
      sincronizarEstiloVista("albumes");
      S.sel.clear();
      S.alb.sel.clear();
      pintaSel();
      pintaSelAlb();
      if (midEl) midEl.scrollTop = 0;
      await renderAlbumes(() => S.vista === "albumes");
      renderRight();
      registrarHistorialNav();
      return;
    }
    case "album-volver": {
      S.alb.abierto = null;
      S.alb.items = [];
      S.alb.total = 0;
      sincronizarEstiloVista("albumes");
      S.sel.clear();
      pintaSel();
      const contInd = $("#albIndiceVista");
      const contAb = $("#albAbiertaVista");
      if (contInd && contInd.children && contInd.children.length > 0) {
        if (contAb) {
          if (window.VisionAIVirtual) window.VisionAIVirtual.limpiarContenedor(contAb);
          soltarThumbs(contAb);
          contAb.innerHTML = "";
          contAb.hidden = true;
        }
        contInd.hidden = false;
        _restaurarIndiceScroll(
          contInd,
          S.alb.scrollIndice,
          S.alb.ultimaId != null ? `.album-card[data-id="${S.alb.ultimaId}"]` : null,
          S.alb.ultimaOffsetY,
          S.alb.ultimaId != null ? (a => Number(a && a.id) === Number(S.alb.ultimaId)) : null
        );
        pintaSelAlb();
        observarThumbs(contInd);
        observarScrollInfinito(contInd);
        renderRight();
        registrarHistorialNav();
        return;
      }
      await renderVista("albumes");
      registrarHistorialNav();
      return;
    }
    case "album-fil-fav": {
      S.alb.filtros.favorito = !S.alb.filtros.favorito;
      return renderVista("albumes");
    }
    case "album-fil-video": {
      S.alb.filtros.video = !S.alb.filtros.video;
      if (S.alb.filtros.video) S.alb.filtros.imagen = false;
      return renderVista("albumes");
    }
    case "album-fil-imagen": {
      S.alb.filtros.imagen = !S.alb.filtros.imagen;
      if (S.alb.filtros.imagen) S.alb.filtros.video = false;
      return renderVista("albumes");
    }
    case "album-orden-sel": {
      S.alb.filtros.orden = btn.dataset.v || "recientes";
      return renderVista("albumes");
    }
    case "album-mas": return cargarMasAlbum();
    case "album-quitar-sel": {
      if (!S.alb.abierto || !S.sel.size) return;
      const ids = idsSel();
      const r = await safe("album_quitar", ids, S.alb.abierto.id);
      if (r) {
        S.sel.clear();
        quitarItemsEnSitio(ids);
        const card = document.querySelector(`#albIndiceVista .album-card[data-id="${S.alb.abierto.id}"] .card-t-info span`);
        if (card) card.textContent = `${S.alb.total} foto${S.alb.total === 1 ? "" : "s"}`;
        toast(`${num(ids.length)} archivo(s) quitados del álbum (siguen en tu biblioteca).`);
        await refrescar();
      }
      return;
    }
    case "album-sel-toggle": {
      if (S.alb.sel.has(id)) S.alb.sel.delete(id); else S.alb.sel.add(id);
      pintaSelAlb();
      return;
    }
    case "album-modo-sel": {
      S.alb.modoSel = !S.alb.modoSel;
      if (!S.alb.modoSel) S.alb.sel.clear();
      const b = document.querySelector('#v-albumes [data-accion="album-modo-sel"]');
      if (b) b.classList.toggle("on", S.alb.modoSel);
      pintaSelAlb();
      return;
    }
    case "album-sel-todo": {
      S.alb.sel = new Set((S.alb.lista || []).map(a => Number(a.id)));
      pintaSelAlb();
      return;
    }
    case "album-sel-limpiar": {
      S.alb.sel.clear();
      S.alb.modoSel = false;
      const b = document.querySelector('#v-albumes [data-accion="album-modo-sel"]');
      if (b) b.classList.remove("on");
      pintaSelAlb();
      return;
    }
    case "album-borrar-lote": {
      const ids = Array.from(S.alb.sel);
      if (!ids.length) return;
      const ok = await dlgConfirm({
        titulo: `Eliminar ${num(ids.length)} álbum${ids.length === 1 ? "" : "es"}`,
        peligro: true,
        ok: `Eliminar ${num(ids.length)}`,
        texto: `Se disolverán <b>${num(ids.length)} álbum${ids.length === 1 ? "" : "es"}</b> seleccionados. <b>Tus fotos y vídeos nunca se borran</b>: siguen en tu biblioteca.`,
      });
      if (!ok) return;
      const r = await safe("albums_borrar_lote", ids);
      if (r) {
        S.alb.sel.clear();
        S.alb.modoSel = false;
        pintaSelAlb();
        toast(r.mensaje || "Álbumes eliminados.");
        await refrescar();
        return renderVista("albumes");
      }
      return;
    }
    case "dups-y-rostros": {
      const r = await safe("duplicados_y_rostros", true);
      if (r) {
        marcarOtrasVistasSucias(["duplicados", "personas"]);
        arrancarPoll();
        toast("Analizando duplicados y detectando rostros en paralelo…");
      }
      return;
    }
    case "album-renombrar": {
      const actualAb = (S.alb.abierto && Number(S.alb.abierto.id) === Number(id)) ? S.alb.abierto.nombre : "";
      const actual = actualAb || btn.dataset.n || ((await safe("albums_lista") || []).find(a => a.id === id) || {}).nombre || "";
      const nombre = await dlgPrompt({titulo: "Renombrar álbum", valor: actual, ok: "Renombrar"});
      if (!nombre || nombre === actual) return;
      const r = await safe("album_renombrar", id, nombre);
      if (r) {
        if (S.alb.abierto && Number(S.alb.abierto.id) === Number(id)) {
          S.alb.abierto.nombre = nombre;
          const h1 = $("#albAbiertaVista h1");
          if (h1) h1.textContent = nombre;
          $$("#albAbiertaVista [data-n]").forEach(el => { el.dataset.n = nombre; });
          const card = document.querySelector(`#albIndiceVista .album-card[data-id="${id}"]`);
          if (card) {
            const b = card.querySelector(".card-t-info b");
            if (b) b.textContent = nombre;
            card.dataset.n = nombre;
            card.querySelectorAll("[data-n]").forEach(x => { x.dataset.n = nombre; });
          }
          const enLista = (S.alb.lista || []).find(a => Number(a.id) === Number(id));
          if (enLista) enLista.nombre = nombre;
          toast(`Álbum renombrado a «${nombre}».`);
          return;
        }
        await renderVista("albumes");
        return;
      }
      return;
    }
    case "album-borrar": {
      const ok = await dlgConfirm({titulo: "Borrar álbum", peligro: true, ok: "Disolver álbum",
        texto: `El álbum se disolverá. <b>Las fotos no se borran</b> (ALB-1): siguen en tu biblioteca.`});
      if (!ok) return;
      const r = await safe("album_borrar", id);
      if (r) {
        if (S.alb.abierto && Number(S.alb.abierto.id) === Number(id)) {
          S.alb.abierto = null;
          S.alb.items = [];
          S.alb.total = 0;
        }
        toast("Álbum disuelto.");
        await refrescar();
        return renderVista("albumes");
      }
      return;
    }
    /* personas */
    case "persona-nueva": {
      const nombre = await dlgPrompt({titulo: "Nueva persona", placeholder: "Nombre", ok: "Crear"});
      if (!nombre) return;
      const r = await safe("persona_crear", nombre);
      if (r) {
        toast(`Persona «${nombre}» creada.`);
        if (typeof actualizarTarjetasPersonasEnSitio === "function" && $("#persIndiceVista")) {
          await actualizarTarjetasPersonasEnSitio([], [r.id], true);
        } else {
          await renderVista("personas", false);
        }
        await refrescar();
      }
      return;
    }
    case "pers-filtro-tipo": {
      S.pers.filtro = btn.dataset.v || "todas";
      if (typeof _aplicarFiltroPersonasEnSitio === "function") _aplicarFiltroPersonasEnSitio();
      return;
    }
    case "pers-filtro-limpiar": {
      S.pers.filtro = "todas";
      S.pers.q = "";
      const inp = $("#persBusqInput");
      if (inp) inp.value = "";
      if (typeof _aplicarFiltroPersonasEnSitio === "function") _aplicarFiltroPersonasEnSitio();
      return;
    }
    case "pers-abierta-no-persona": {
      const pid = id || (S.pers.abierta && S.pers.abierta.id);
      if (!pid) return;
      return _rechazarNoPersonasDesdeVisor([pid], null);
    }
    case "persona-fotos": {
      if (!S.pers.abierta && (S.pers.modoSel || S.persSel.size > 0)) {
        if (S.persSel.has(id)) S.persSel.delete(id); else S.persSel.add(id);
        pintaSelPers();
        return;
      }
      let nom = (btn.dataset.n || "").trim();
      if (!nom) {
        const p = (await safe("personas_lista") || []).find(x => x.id === id);
        nom = p ? p.nombre : `Persona ${id}`;
      }
      const midEl = $("#mid");
      if (midEl && !S.pers.abierta) {
        S.pers.scrollIndice = midEl.scrollTop;
        S.pers.ultimaId = id;
        const cardEl = btn && btn.closest ? btn.closest(".card-t") : null;
        S.pers.ultimaOffsetY = (cardEl && typeof cardEl.getBoundingClientRect === "function" && typeof midEl.getBoundingClientRect === "function")
          ? Math.round(cardEl.getBoundingClientRect().top - midEl.getBoundingClientRect().top)
          : null;
      }
      S.pers.abierta = {id, nombre: nom};
      S.pers.items = [];
      S.pers.total = 0;
      sincronizarEstiloVista("personas");
      S.sel.clear();
      S.persSel.clear();
      S.pers.modoSel = false;
      pintaSel();
      pintaSelPers();
      if (midEl) midEl.scrollTop = 0;
      await renderPersonas(() => S.vista === "personas");
      renderRight();
      registrarHistorialNav();
      return;
    }
    case "pers-modo-sel": {
      S.pers.modoSel = !S.pers.modoSel;
      if (!S.pers.modoSel) S.persSel.clear();
      const b = document.querySelector('#v-personas [data-accion="pers-modo-sel"]');
      if (b) b.classList.toggle("on", S.pers.modoSel);
      pintaSelPers();
      return;
    }
    case "pers-volver": {
      S.pers.abierta = null;
      S.pers.items = [];
      S.pers.total = 0;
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
        _restaurarIndiceScroll(
          contInd,
          S.pers.scrollIndice,
          S.pers.ultimaId != null ? `.card-t[data-id="${S.pers.ultimaId}"]` : null,
          S.pers.ultimaOffsetY,
          S.pers.ultimaId != null ? (p => Number(p && p.id) === Number(S.pers.ultimaId)) : null
        );
        pintaSelPers();
        observarThumbs(contInd);
        observarScrollInfinito(contInd);
        renderRight();
        registrarHistorialNav();
        return;
      }
      await renderVista("personas");
      registrarHistorialNav();
      return;
    }
    case "pers-fil-fav": {
      S.pers.filtros.favorito = !S.pers.filtros.favorito;
      return renderVista("personas");
    }
    case "pers-fil-video": {
      S.pers.filtros.video = !S.pers.filtros.video;
      if (S.pers.filtros.video) S.pers.filtros.imagen = false;
      return renderVista("personas");
    }
    case "pers-fil-imagen": {
      S.pers.filtros.imagen = !S.pers.filtros.imagen;
      if (S.pers.filtros.imagen) S.pers.filtros.video = false;
      return renderVista("personas");
    }
    case "pers-orden-sel": {
      S.pers.filtros.orden = btn.dataset.v || "recientes";
      return renderVista("personas");
    }
    case "pers-mas": return cargarMasPersona();
    case "persona-renombrar": {
      const valorActual = (S.pers.abierta && Number(S.pers.abierta.id) === Number(id))
        ? (S.pers.abierta.nombre || btn.dataset.n || "")
        : (btn.dataset.n || "");
      const nombre = await dlgPrompt({titulo: "Renombrar persona", valor: valorActual, ok: "Renombrar"});
      if (!nombre || nombre === valorActual) return;
      const r = await safe("persona_renombrar", id, nombre);
      if (r) {
        if (S.pers.abierta && Number(S.pers.abierta.id) === Number(id)) {
          S.pers.abierta.nombre = nombre;
          const h1 = $("#persAbiertaVista h1");
          if (h1) h1.textContent = nombre;
          $$("#persAbiertaVista [data-n]").forEach(el => { el.dataset.n = nombre; });
        }
        const card = document.querySelector(`#persIndiceVista .card-t[data-id="${id}"]`);
        if (card) {
          const b = card.querySelector(".card-t-info b");
          if (b) b.textContent = nombre;
          card.dataset.n = nombre;
          card.querySelectorAll("[data-n]").forEach(x => { x.dataset.n = nombre; });
        }
        if (window.VisionAIVirtual && $("#persIndiceVista")) {
          window.VisionAIVirtual.filtrarChunks($("#persIndiceVista"), () => true, p => (Number(p.id) === Number(id) ? Object.assign({}, p, {nombre, anonyma: false}) : p));
        }
        toast(`Renombrada a «${nombre}».`);
      }
      return;
    }
    case "persona-borrar": {
      const nomBor = (S.pers.abierta && Number(S.pers.abierta.id) === Number(id))
        ? (S.pers.abierta.nombre || btn.dataset.n || "")
        : (btn.dataset.n || "");
      const ok = await dlgConfirm({titulo: "Eliminar persona", peligro: true, ok: "Eliminar",
        texto: `«${esc(nomBor)}» se eliminará; sus rostros quedarán <b>sin asignar</b> (podrán volver a agruparse al ejecutar «Agrupar pendientes»). No se borran fotos.`});
      if (!ok) return;
      const r = await safe("persona_borrar", id);
      if (r) {
        const estabaAbierta = !!(S.pers.abierta && Number(S.pers.abierta.id) === Number(id));
        if (estabaAbierta) {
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
            await actualizarTarjetasPersonasEnSitio([id], [], false);
            _restaurarIndiceScroll(contInd, S.pers.scrollIndice);
            observarThumbs(contInd);
            observarScrollInfinito(contInd);
            renderRight();
            toast("Persona eliminada.");
            await refrescar();
            return;
          }
          toast("Persona eliminada.");
          await refrescar();
          return renderVista("personas", false);
        }
        await actualizarTarjetasPersonasEnSitio([id], [], false);
        toast("Persona eliminada.");
        await refrescar();
      }
      return;
    }
    /* FAC-8: fusionar personas fragmentadas — los rostros de esta tarjeta
       pasan a la persona destino (buscador directo con opción de crear nueva);
       deshacible con «Deshacer». */
    case "persona-fusionar": {
      const nomOrig = (S.pers.abierta && Number(S.pers.abierta.id) === Number(id))
        ? (S.pers.abierta.nombre || btn.dataset.n || "")
        : (btn.dataset.n || "");
      const todas = (await safe("personas_lista") || []).filter(x => Number(x.id) !== Number(id));
      const opciones = todas.map(x => ({label: x.nombre, sub: `${x.n} rostro${x.n === 1 ? "" : "s"}`, pid: x.id}));
      const op = await dlgLista({
        titulo: "Fusionar con otra persona",
        buscar: true,
        permitirCrear: true,
        etiquetaCrear: q => `Crear persona «${q}» y fusionar`,
        texto: `Elige con quién fusionar <b>${esc(nomOrig)}</b>: sus rostros pasarán a esa identidad y «${esc(nomOrig)}» desaparecerá. Deshacible con «Deshacer».`,
        opciones,
      });
      if (!op) return;
      if (op.creado) {
        const rc = await safe("persona_crear", op.nombre);
        if (!rc) return;
        op.pid = rc.id;
        op.label = op.nombre;
      }
      const r = await safe("persona_fusionar", id, op.pid);
      if (r) {
        if (S.pers.abierta && Number(S.pers.abierta.id) === Number(id)) {
          S.pers.abierta = {id: op.pid, nombre: op.label};
          await actualizarTarjetasPersonasEnSitio([id], [op.pid], true);
          toast(r.mensaje);
          await refrescar();
          await renderPersonas(() => S.vista === "personas");
          return;
        }
        await actualizarTarjetasPersonasEnSitio([id], [op.pid], true);
        toast(r.mensaje);
        await refrescar();
      }
      return;
    }
    /* selección simple o múltiple: permite seleccionar 1 o varias personas y
       fusionarlas con CUALQUIER persona del catálogo desde el buscador (sin
       tener que preseleccionar la tarjeta destino); también permite crear una
       nueva al vuelo. Una transacción y un solo «Deshacer». */
    case "pers-fusionar-lote": {
      const ids = Array.from(S.persSel);
      if (!ids.length) { toast("Selecciona al menos una persona para fusionar.", "alert"); return; }
      const todas = await safe("personas_lista") || [];
      const candidatas = ids.length === 1
        ? todas.filter(p => Number(p.id) !== Number(ids[0]))
        : todas;
      const nomUnica = ids.length === 1
        ? ((todas.find(p => Number(p.id) === Number(ids[0])) || {}).nombre || `Persona ${ids[0]}`)
        : "";
      const op = await dlgLista({
        titulo: ids.length === 1 ? `Fusionar «${nomUnica}» con…` : "Fusionar en una sola persona",
        buscar: true,
        permitirCrear: true,
        etiquetaCrear: q => `Crear persona «${q}» y fusionar`,
        texto: ids.length === 1
          ? `Elige la persona destino para <b>${esc(nomUnica)}</b> (no hace falta seleccionarla antes). Un solo «Deshacer» revierte todo.`
          : `<b>${ids.length} personas</b> seleccionadas. Elige la persona que <b>conservará la identidad</b> (puede ser una de ellas o cualquier otra del catálogo). Un solo «Deshacer» revierte todo.`,
        opciones: candidatas.map(p => ({label: p.nombre, sub: `${p.n} rostro${p.n === 1 ? "" : "s"}`, pid: p.id})),
      });
      if (!op) return;
      if (op.creado) {
        const rc = await safe("persona_crear", op.nombre);
        if (!rc) return;
        op.pid = rc.id;
        op.label = op.nombre;
      }
      const idsFusion = Array.from(new Set([...ids, op.pid]));
      const r = await safe("personas_fusionar", idsFusion, op.pid);
      if (r) {
        const origenes = idsFusion.filter(x => Number(x) !== Number(op.pid));
        S.persSel.clear();
        S.pers.modoSel = false;
        await actualizarTarjetasPersonasEnSitio(origenes, [op.pid], true);
        toast(r.mensaje);
        await refrescar();
      }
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
          `proponerse al re-indexar). Las personas vacías se eliminarán de la lista y <b>no se borra ningún archivo</b>. ` +
          `Un solo «Deshacer» lo revierte.`,
      });
      if (!ok) return;
      const r = await safe("personas_rechazar", ids);
      if (r) {
        S.persSel.clear();
        await actualizarTarjetasPersonasEnSitio([], ids);
        toast(r.mensaje);
        await refrescar();
      }
      return;
    }
    case "pers-sel": {
      const pid = Number(btn.dataset.id);
      if (S.persSel.has(pid)) S.persSel.delete(pid); else S.persSel.add(pid);
      pintaSelPers();
      return;
    }
    case "pers-sel-limpiar": {
      S.persSel.clear();
      S.pers.modoSel = false;
      const b = document.querySelector('#v-personas [data-accion="pers-modo-sel"]');
      if (b) b.classList.remove("on");
      pintaSelPers();
      return;
    }
    case "personas-detectar": {
      const r = await safe("detectar_rostros", true);
      if (r) { arrancarPoll(); toast("Detectando y agrupando rostros en fotos y vídeos…"); }
      return;
    }
    case "agrupar-rostros": {
      const r = await safe("agrupar_rostros");
      if (r) { arrancarPoll(); return; }
      return;
    }
    case "reorganizar-rostros": {
      const ok = await dlgConfirm({
        titulo: "Reorganizar y limpiar rostros",
        texto: "Separa intrusos en personas grandes, fusiona personas anónimas duplicadas y reagrupa con centroides. Nunca toca tus nombres ni decisiones manuales (aceptado/rechazado).",
        ok: "Reorganizar",
      });
      if (!ok) return;
      const r = await safe("reorganizar_rostros");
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
      const pid = btn.dataset.pid != null && btn.dataset.pid !== "" ? Number(btn.dataset.pid) : null;
      const lid = btn.dataset.lid != null && btn.dataset.lid !== "" ? Number(btn.dataset.lid) : null;
      if (!S.visorMostrarCaras) {
        S.visorMostrarCaras = true;
        const bTog = document.querySelector('#visor [data-accion="visor-caras-toggle"]');
        if (bTog) bTog.innerHTML = `${ic("eye")} Ocultar recuadros`;
      }
      $$("#visor .vfr-ts.activa").forEach(b => b.classList.remove("activa"));
      btn.classList.add("activa");
      if (vp._enfocarCara) vp._enfocarCara(ms, pid, lid);
      if (vp._nativoSeek) { vp._nativoSeek(ms, false); return; }
      const video = vp.querySelector("video");
      if (video) {
        try { video.pause(); } catch (_) {}
        try { video.currentTime = ms / 1000; } catch (_) {}
      }
      return;
    }
    /* Desde el visor: el botón de una persona asignada abre sus archivos
       directamente dentro de la pestaña Personas (sin moverse a Galería). */
    case "visor-persona": {
      const pid = Number(btn.dataset.id);
      if (btn.classList.contains("visor-face-box") && S.visorCarasSel.size > 0 && pid) {
        if (S.visorCarasSel.has(pid)) S.visorCarasSel.delete(pid);
        else S.visorCarasSel.add(pid);
        _pintaSelCarasVisor();
        return;
      }
      const nom = (btn.dataset.v || "").trim() || `Persona ${pid}`;
      cerrarVisor();
      S.pers.abierta = {id: pid, nombre: nom};
      return go("personas");
    }
    /* duplicados */
    case "dups-filtro": {
      S.dupsFiltro = btn.dataset.v || "todos";
      return renderVista("duplicados");
    }
    case "dups-analizar": {
      const r = await safe("duplicados_analizar");
      if (r) { arrancarPoll(); return; }
      return;
    }
    case "dups-carpeta-elegir": {
      const cr = await safe("carpetas_contenido");
      const carpetas = (cr && cr.carpetas) || [];
      if (!carpetas.length) {
        toast("No hay carpetas catalogadas todavía.", "alert");
        return;
      }
      const opciones = carpetas.map(c => ({
        ruta: c.ruta,
        label: c.nombre,
        sub: `${num(c.total)} archivos · ${c.ruta}`,
      }));
      const op = await dlgLista({
        titulo: "Buscar duplicados de una carpeta en otras",
        texto: "Elige la <b>carpeta que quieres proteger</b>. Buscaremos copias repetidas de sus archivos en el resto de carpetas del catálogo para que puedas enviarlas a la papelera sin tocar la carpeta elegida.",
        buscar: true,
        opciones,
      });
      if (!op || !op.ruta) return;
      const r = await safe("duplicados_carpeta_en_otras", op.ruta, true, false);
      if (r) {
        if (r.directo) {
          toast(r.mensaje || `Mostrando duplicados de «${op.label}».`);
          return renderVista("duplicados");
        }
        arrancarPoll();
        toast(`Buscando duplicados de «${op.label}» en otras carpetas…`);
      }
      return;
    }
    case "dups-carpeta-interna-elegir": {
      const cr = await safe("carpetas_contenido");
      const carpetas = (cr && cr.carpetas) || [];
      if (!carpetas.length) {
        toast("No hay carpetas catalogadas todavía.", "alert");
        return;
      }
      const opciones = carpetas.map(c => ({
        ruta: c.ruta,
        label: c.nombre,
        sub: `${num(c.total)} archivos · ${c.ruta}`,
      }));
      const op = await dlgLista({
        titulo: "Buscar duplicados dentro de la misma carpeta",
        texto: "Elige una carpeta. Buscaremos fotos y vídeos repetidos <b>dentro de esa misma carpeta</b> (y sus subcarpetas) para limpiar duplicados internos sin afectar al resto de la biblioteca.",
        buscar: true,
        opciones,
      });
      if (!op || !op.ruta) return;
      const r = await safe("duplicados_dentro_carpeta", op.ruta, true, false);
      if (r) {
        if (r.directo) {
          toast(r.mensaje || `Mostrando duplicados dentro de «${op.label}».`);
          return renderVista("duplicados");
        }
        arrancarPoll();
        toast(`Buscando duplicados dentro de «${op.label}»…`);
      }
      return;
    }
    case "dups-reanalizar-carpeta": {
      const carp = btn.dataset.r || ((S.dups || {}).carpeta_origen) || "";
      if (!carp) return;
      const modo = btn.dataset.modo || ((S.dups && S.dups.fuente === "carpeta_interna") ? "interna" : "otras");
      const r = modo === "interna"
        ? await safe("duplicados_dentro_carpeta", carp, true, true)
        : await safe("duplicados_carpeta_en_otras", carp, true, true);
      if (r) {
        arrancarPoll();
        toast(modo === "interna" ? "Reanalizando duplicados dentro de la carpeta…" : "Reanalizando duplicados de la carpeta…");
      }
      return;
    }
    case "dups-quitar-carpeta": {
      const r = await safe("duplicados_quitar_carpeta");
      if (r) { toast(r.mensaje || "Carpeta deseleccionada."); await refrescar(); return renderVista("duplicados"); }
      return;
    }
    case "dups-excluir-carpeta": {
      const grupos = ((S.dups || {}).grupos) || [];
      const conteo = new Map();
      const orig = new Map();
      for (const g of grupos) {
        for (const m of (g.miembros || [])) {
          const c = m.carpeta || (m.path ? m.path.replace(/[\\/][^\\/]+$/, "") : "");
          if (!c) continue;
          const k = _normCarp(c);
          if (!k || S.dupsExcluidas.has(k)) continue;
          conteo.set(k, (conteo.get(k) || 0) + 1);
          if (!orig.has(k)) orig.set(k, c);
        }
      }
      const opciones = Array.from(conteo.entries())
        .sort((a, b) => b[1] - a[1])
        .map(([k, n]) => {
          const ruta = orig.get(k) || k;
          const nom = ruta.split(/[\\/]/).filter(Boolean).pop() || ruta;
          return {clave: k, label: nom, sub: `${num(n)} copias en duplicados · ${ruta}`};
        });
      if (!opciones.length) {
        toast("No hay más carpetas que deseleccionar en los duplicados actuales.");
        return;
      }
      const op = await dlgLista({
        titulo: "Deseleccionar carpeta en duplicados",
        texto: "La carpeta elegida quedará excluida de los duplicados mostrados y de los botones de papelera masiva hasta que la vuelvas a incluir.",
        buscar: true,
        opciones,
      });
      if (!op || !op.clave) return;
      S.dupsExcluidas.add(op.clave);
      _guardarDupsExcluidas();
      toast(`Carpeta «${op.label}» deseleccionada de duplicados.`);
      return renderVista("duplicados");
    }
    case "dups-incluir-carpeta": {
      const k = _normCarp(btn.dataset.r || "");
      if (k) {
        S.dupsExcluidas.delete(k);
        _guardarDupsExcluidas();
      }
      return renderVista("duplicados");
    }
    case "dups-incluir-todas": {
      S.dupsExcluidas.clear();
      _guardarDupsExcluidas();
      return renderVista("duplicados");
    }
    case "dups-otras-todos": {
      const ids = (btn.dataset.ids || "").split(",").filter(Boolean).map(Number);
      if (!ids.length) { toast("No hay copias en otras carpetas que papelar.", "alert"); return; }
      const orig = (S.dups && S.dups.carpeta_origen) || "la carpeta protegida";
      const ok = await dlgConfirm({
        titulo: "Papelar copias en otras carpetas",
        texto: `Se moverán a la papelera <b>${num(ids.length)} copia${ids.length === 1 ? "" : "s"} repetida${ids.length === 1 ? "" : "s"}</b> ubicadas <b>fuera de</b> <span class="mono">${esc(orig)}</span> (recuperables 30 días). Ningún archivo dentro de la carpeta protegida se tocará.`,
        ok: `Papelar ${num(ids.length)} de otras carpetas`, peligro: true,
      });
      if (!ok) return;
      const r = await safe("papelera", ids);
      if (r) { S.sel.clear(); pintaSel(); toast(r.mensaje); await refrescar(); await renderVista("duplicados"); }
      return;
    }
    case "dups-miembro": return accionPapelera([id]);
    case "dups-grupo": {
      const ids = (btn.dataset.ids || "").split(",").filter(Boolean).map(Number);
      return accionPapelera(ids);
    }
    case "dups-todos": {
      const ids = (btn.dataset.ids || "").split(",").filter(Boolean).map(Number);
      if (!ids.length) { toast("No hay copias exactas SHA-256 que papelar.", "alert"); return; }
      const ok = await dlgConfirm({
        titulo: "Papelera solo coincidencias exactas",
        texto: `Se moverán a la papelera <b>${num(ids.length)} copia${ids.length === 1 ? "" : "s"} exacta${ids.length === 1 ? "" : "s"} (SHA-256)</b> (recuperables 30 días). Las coincidencias visualmente similares (DINOv2) <b>no se tocarán</b> y tus originales en disco permanecen intactos.`,
        ok: `Papelar ${num(ids.length)} exactos`, peligro: true,
      });
      if (!ok) return;
      const r = await safe("papelera", ids);
      if (r) { S.sel.clear(); pintaSel(); toast(r.mensaje); await refrescar(); await renderVista(); }
      return;
    }
    case "carpeta-desvincular":
    case "carpeta-desvincular-elegir": {
      let ruta = acc === "carpeta-desvincular" ? (btn.dataset.r || "").trim() : "";
      if (!ruta) {
        const ele = await safe("elegir_carpeta");
        if (!ele || !ele.ruta) return;
        ruta = ele.ruta;
      }
      const ok = await dlgConfirm({
        titulo: "Desvincular carpeta de la app",
        texto: `La carpeta <span class="mono">${esc(ruta)}</span> dejará de leerse en VisionAI y sus entradas saldrán del catálogo. <b>Tus fotos y vídeos originales en el disco NO se borran ni modifican.</b>`,
        ok: "Desvincular carpeta", peligro: true,
      });
      if (!ok) return;
      const r = await safe("carpeta_desvincular", ruta);
      if (r) {
        const clave = _subcarpClave(ruta);
        const coincide = p => {
          const pc = _subcarpClave(p);
          return pc === clave || pc.startsWith(clave + "\\") || pc.startsWith(clave + "/");
        };
        S.subcarp.sel.delete(ruta);
        for (const [k, est] of Array.from(S.subcarp.abierta.entries())) {
          if (coincide(k)) S.subcarp.abierta.delete(k);
          else if (est && Array.isArray(est.items)) {
            est.items = est.items.filter(sc => !coincide(sc.ruta));
          }
        }
        toast(r.mensaje);
        await refrescar();
        if (S.vista === "ajustes" || S.vista === "indexar") {
          await refrescarBloqueSubcarpEnSitio();
        } else if (S.vista === "carpetas") {
          if (S.carp.abierta && coincide(S.carp.abierta)) {
            S.carp.abierta = null;
            S.carp.items = [];
            S.carp.total = 0;
            await renderVista("carpetas", false);
          } else {
            quitarCarpetasEnSitio([ruta]);
          }
        } else {
          await renderVista(S.vista, false);
        }
      }
      return;
    }
    case "dups-mas": return cargarMasDups();
    /* Elegir qué copia (foto o vídeo) conservar en un grupo de duplicados:
       la copia elegida queda marcada como protegida y el resto disponible
       para ir a la papelera (en «Papelar el resto» y «Papelera solo exactos»). */
    case "dups-elegir": {
      const gid = btn.dataset.g != null ? Number(btn.dataset.g) : null;
      if (gid == null || id == null) return;
      const r = await safe("dups_elegir", gid, id);
      if (r) {
        toast(r.mensaje);
        const grp = (((S.dups || {}).grupos) || []).find(g => g.grupo === gid);
        if (grp) {
          grp.elegida_id = id;
          (grp.miembros || []).forEach(m => { m.mejor = Number(m.file_id) === Number(id); });
          const sec = $("#v-duplicados");
          const card = sec && sec.querySelector(`.dup-card[data-dup-grupo="${gid}"]`);
          if (card) {
            const tmp = document.createElement("div");
            tmp.innerHTML = pintaGrupoDup(grp);
            const nueva = tmp.firstElementChild;
            if (nueva) { card.replaceWith(nueva); observarThumbs(nueva, sec); }
          }
        }
        await refrescar();
      }
      return;
    }
    case "visor-dups-elegir": {
      const gid = btn.dataset.g != null ? Number(btn.dataset.g) : S.dupGrupoId;
      if (gid == null || id == null) return;
      const r = await safe("dups_elegir", gid, id);
      if (r) {
        toast(r.mensaje);
        const grp = (((S.dups || {}).grupos) || []).find(g => g.grupo === gid);
        if (grp) {
          grp.elegida_id = id;
          (grp.miembros || []).forEach(m => { m.mejor = Number(m.file_id) === Number(id); });
          const sec = $("#v-duplicados");
          const card = sec && sec.querySelector(`.dup-card[data-dup-grupo="${gid}"]`);
          if (card) {
            const tmp = document.createElement("div");
            tmp.innerHTML = pintaGrupoDup(grp);
            const nueva = tmp.firstElementChild;
            if (nueva) { card.replaceWith(nueva); observarThumbs(nueva, sec); }
          }
        }
        await refrescar();
        await abrirVisor(id, S.navIds, gid, true);
      }
      return;
    }
    /* «Conservar» INDIVIDUAL (punto 3): marca UN archivo como «no duplicado»
       (la IA se equivocó: dos elementos parecidos pueden no serlo). Permite
       conservar 2 o más miembros si son distintos. La decisión persiste en el
       catálogo (dup_keeps): sobrevive recargas, re-análisis y re-escaneos. */
    case "dups-miembro-conservar": {
      const r = await safe("dups_conservar", [id]);
      if (r) {
        toast(r.mensaje);
        actualizarDupsTrasQuitarEnSitio(new Set([Number(id)]));
        await refrescar();
      }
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
      const gid = btn.dataset.g != null ? Number(btn.dataset.g) : null;
      return abrirVisor(id, ids.length > 1 ? ids : null, gid);
    }
    /* dropdown de orden (propio, tematizado) */
    case "dd-orden": {
      const menu = btn.parentElement.querySelector(".dd-menu");
      if (menu) { menu.hidden = !menu.hidden; btn.setAttribute("aria-expanded", String(!menu.hidden)); }
      return;
    }
    case "dd-orden-sel": S.filtros.orden = btn.dataset.v; return renderVista();
    /* papelera */
    case "pap-fil-video": {
      S.pap.filtros.video = !S.pap.filtros.video;
      if (S.pap.filtros.video) S.pap.filtros.imagen = false;
      return renderVista("papelera");
    }
    case "pap-fil-imagen": {
      S.pap.filtros.imagen = !S.pap.filtros.imagen;
      if (S.pap.filtros.imagen) S.pap.filtros.video = false;
      return renderVista("papelera");
    }
    case "pap-sel-todo": {
      let ids = (S.pap.items || []).map(it => it.id);
      if (API() && typeof API().listar_ids === "function") {
        const r = await safe("listar_ids", Object.assign({papelera: true}, S.pap.filtros));
        if (r && Array.isArray(r.ids)) ids = r.ids;
      }
      ids.forEach(fid => S.sel.add(fid));
      pintaSel();
      if (ids.length > (S.pap.items || []).length) toast(`${num(ids.length)} archivos seleccionados en la papelera.`);
      return;
    }
    case "pap-restaurar-sel": {
      const ids = idsSel();
      if (!ids.length) return;
      const r = await safe("restaurar", ids);
      if (r) {
        S.sel.clear();
        quitarItemsEnSitio(ids);
        toast(`${num(ids.length)} archivo(s) restaurados al catálogo.`);
        await refrescar();
      }
      return;
    }
    case "pap-borrar-sel": {
      const ids = idsSel();
      if (!ids.length) return;
      const ok = await dlgConfirm({
        titulo: `Borrar ${num(ids.length)} archivo${ids.length === 1 ? "" : "s"} permanentemente`,
        peligro: true, ok: `Borrar ${num(ids.length)} definitivamente`,
        texto: `Los <b>${num(ids.length)} archivo${ids.length === 1 ? "" : "s"}</b> seleccionados se borrarán <b>permanentemente de tu disco</b>. Esta acción es <b>irreversible</b>.`,
      });
      if (!ok) return;
      const r = await safe("papelera_borrar", ids);
      if (r) {
        S.sel.clear();
        const borrados = (r.borrados && r.borrados.length) ? r.borrados : ids;
        quitarItemsEnSitio(borrados);
        if (r.fallidos && r.fallidos.length) toast(r.mensaje, "alert"); else toast(r.mensaje);
        await refrescar();
      }
      return;
    }
    case "visor-restaurar": {
      const fid = id || S.visorId;
      const r = await safe("restaurar", [fid]);
      if (r) {
        cerrarVisor();
        quitarItemsEnSitio([fid]);
        toast("Archivo restaurado al catálogo.");
        await refrescar();
      }
      return;
    }
    case "visor-borrar-disco": {
      const fid = id || S.visorId;
      const nom = btn.dataset.n || (S.visorDatos && S.visorDatos.item && S.visorDatos.item.nombre) || "";
      const ok = await dlgConfirm({titulo: "Borrar permanentemente", peligro: true, ok: "Borrar definitivamente",
        texto: `<b>${esc(nom)}</b> se borrará <b>permanentemente de tu disco</b>. Esta acción es <b>irreversible</b>.`});
      if (!ok) return;
      const r = await safe("papelera_borrar", [fid]);
      if (r) {
        cerrarVisor();
        if (!r.fallidos || !r.fallidos.length) quitarItemsEnSitio([fid]);
        if (r.fallidos && r.fallidos.length) toast(r.mensaje, "alert"); else toast(r.mensaje);
        await refrescar();
      }
      return;
    }
    case "papelera-mas": return cargarMasPapelera();
    case "papelera-vaciar": {
      /* P02: instantánea en vivo antes de confirmar — muestra el recuento
         exacto (y los GB a liberar) y envía la lista cerrada de ids + firma al backend. */
      const snap = (API() && typeof API().papelera_instantanea === "function")
        ? await safe("papelera_instantanea")
        : null;
      const n = snap ? Number(snap.total || 0) : ((S.estado || {}).papelera || 0);
      if (!n) { toast("La papelera ya está vacía."); await refrescar(); return renderVista("papelera", false); }
      const tamTxt = (snap && snap.bytes > 0) ? ` (${esc(fmtEspacioGB(snap.bytes))})` : "";
      const ok = await dlgConfirm({titulo: "Vaciar la papelera", peligro: true, ok: `Vaciar ${num(n)} definitivamente`,
        texto: `Los <b>${num(n)} archivo${n === 1 ? "" : "s"}${tamTxt}</b> de la papelera actual se borrará${n === 1 ? "" : "n"} <b>permanentemente de tu disco</b>. Esta acción es <b>irreversible</b>. ¿Continuar?`});
      if (!ok) return;
      const ok2 = await dlgConfirm({titulo: "¿Seguro?", peligro: true, ok: `Sí, borrar ${num(n)} del disco`,
        texto: `Se eliminarán permanentemente <b>${num(n)} archivo${n === 1 ? "" : "s"}${tamTxt}</b> verificados del disco y del catálogo: no hay deshacer desde la app.`});
      if (!ok2) return;
      detenerVideo();
      if (API() && typeof API().papelera_vaciar_tarea === "function") {
        const r = snap
          ? await safe("papelera_vaciar_tarea", snap.ids, snap.firma)
          : await safe("papelera_vaciar_tarea", null);
        if (r && r.ok !== false) {
          S.sel.clear(); pintaSel();
          if (r.directo) {
            toast(r.mensaje || `Papelera vaciada (${num(n)} archivo(s)).`, (r.fallidos && r.fallidos.length) ? "alert" : "ok");
            await refrescar();
            return renderVista("papelera", false);
          }
          arrancarPoll();
          toast(`Vaciando ${num(n)} archivo(s) del disco…`);
        }
        return;
      }
      const r = snap
        ? await safe("papelera_borrar", snap.ids, snap.firma)
        : await safe("papelera_borrar", null);
      if (r) {
        if (r.fallidos && r.fallidos.length) toast(r.mensaje, "alert"); else toast(r.mensaje);
      }
      await refrescar();
      return renderVista("papelera", false);
    }
    /* visor */
    case "visor-cerrar": return cerrarVisor();
    case "visor-ant": return visorPasar(-1);
    case "visor-sig": return visorPasar(1);
    /* «Fotos similares»: Limpia el contexto de navegación (S.navIds = null,
       ver el contrato de abrirVisor). El similar no pertenece al grupo de
       duplicados abierto; conservarlo dejaría las flechas deshabilitadas. */
    case "visor-similar": return abrirVisor(id, null);
    case "visor-fav": {
      const nuevoFav = !S.visorDatos.item.favorito;
      const r = await safe("favorito", [S.visorId], nuevoFav);
      if (r) {
        actualizarFavoritoEnSitio([S.visorId], nuevoFav);
        toast("Favorito actualizado.");
        return abrirVisor(S.visorId, S.navIds, S.dupGrupoId, true);
      }
      return;
    }
    case "visor-album": {
      await accionAlbumAdd([S.visorId]);
      return;
    }
    case "visor-mover-carpeta": {
      if (S.visorId) await accionMoverACarpetaIds([S.visorId], true);
      return;
    }
    case "visor-sacar-carpeta": {
      if (!S.visorId) return;
      const r = await safe("gestor_sacar_de_carpeta", [], [], [S.visorId]);
      if (r && r.ok) {
        toast(r.mensaje || "Archivo sacado a la carpeta superior.");
        _visorCacheLimpiar(S.visorId);
        S.vistasSucias.add("carpetas");
        await abrirVisor(S.visorId, S.navIds, S.dupGrupoId, true);
      }
      return;
    }
    case "visor-mejorar": {
      const fid = id || S.visorId;
      cerrarVisor();
      S.mej.fileId = fid;
      S.mej.lote = [];
      S.mej.loteOrigen = null;
      S.mej.scrubSec = 0;
      mejResetPreviews(true);
      return go("mejorar");
    }
    case "mej-elegir-galeria": {
      S.mej.pickMode = true;
      S.modoSel = true;
      S.sel.clear();
      return go("galeria");
    }
    case "mej-pick-cancelar": {
      S.mej.pickMode = false;
      S.modoSel = false;
      S.sel.clear();
      pintaSel();
      return go("mejorar");
    }
    case "mej-pick-confirmar": {
      const ids = idsSel();
      if (!ids.length) { toast("Selecciona al menos una foto o vídeo.", "alert"); return; }
      S.mej.pickMode = false;
      S.modoSel = false;
      S.sel.clear();
      pintaSel();
      const res = await safe("mejora_archivos_info", ids);
      const archivos = (res && res.archivos) || [];
      if (!archivos.length) { toast("No se pudieron cargar los archivos seleccionados.", "alert"); return; }
      S.mej.lote = archivos;
      S.mej.loteOrigen = archivos.length > 1 ? "Selección de galería" : null;
      S.mej.fileId = archivos[0].id;
      S.mej.scrubSec = 0;
      mejResetPreviews(true);
      return go("mejorar");
    }
    case "mej-elegir-album": {
      const albums = await safe("albums_lista") || [];
      if (!albums.length) {
        toast("Todavía no tienes álbumes creados. Crea uno en la pestaña Álbumes.", "alert");
        return;
      }
      const opciones = albums.map(a => ({id: a.id, label: a.nombre, sub: `${num(a.n)} archivo${a.n === 1 ? "" : "s"}`}));
      const op = await dlgLista({
        titulo: "Elegir álbum completo para Mejorar IA",
        texto: "Se cargarán todas las fotos y vídeos del álbum para restaurarlos en lote con tu GPU sin tocar los originales.",
        buscar: true,
        opciones,
      });
      if (!op || !op.id) return;
      const res = await safe("album_ids", op.id);
      const archivos = (res && res.archivos) || [];
      if (!archivos.length) {
        toast(`El álbum «${op.label}» está vacío.`, "alert");
        return;
      }
      S.mej.lote = archivos;
      S.mej.loteOrigen = `Álbum: ${res.nombre || op.label}`;
      S.mej.fileId = archivos[0].id;
      S.mej.scrubSec = 0;
      mejResetPreviews(true);
      toast(`Álbum «${res.nombre || op.label}» cargado (${num(archivos.length)} archivos).`);
      pintaVistaMejorar();
      const srcAlb = mejFuenteActual();
      return (srcAlb && srcAlb.video && S.mej.modoComp !== "imagen")
        ? cargarPreviewVideoMejora(srcAlb)
        : cargarPreviewMejora(srcAlb);
    }
    case "mej-lote-ant":
    case "mej-lote-sig": {
      const lote = S.mej.lote || [];
      if (lote.length < 2) return;
      const idx = Math.max(0, lote.findIndex(x => x.id === S.mej.fileId));
      const nx = acc === "mej-lote-ant" ? idx - 1 : idx + 1;
      if (nx < 0 || nx >= lote.length) return;
      S.mej.fileId = lote[nx].id;
      S.mej.scrubSec = 0;
      mejResetPreviews(true);
      pintaVistaMejorar();
      return (lote[nx].video && S.mej.modoComp !== "imagen")
        ? cargarPreviewVideoMejora(lote[nx])
        : cargarPreviewMejora(lote[nx]);
    }
    case "mej-limpiar-lote": {
      S.mej.lote = [];
      S.mej.loteOrigen = null;
      S.mej.fileId = null;
      mejResetPreviews(true);
      pintaVistaMejorar();
      return;
    }
    case "mej-modo-comp": {
      S.mej.modoComp = btn.dataset.v === "imagen" ? "imagen" : "video";
      pintaVistaMejorar();
      const src = mejFuenteActual();
      if (src) {
        if (S.mej.modoComp === "video" && src.video && !S.mej.vidListo && !S.mej.vidCargando) {
          return cargarPreviewVideoMejora(src);
        }
        if (S.mej.modoComp === "imagen" && !S.mej.previewListo && !S.mej.previewCargando) {
          return cargarPreviewMejora(src);
        }
      }
      return;
    }
    case "mej-perfil": S.mej.perfil = btn.dataset.v; S.mej.vidListo = false; pintaVistaMejorar(); return;
    case "mej-salida": S.mej.salida = btn.dataset.v; S.mej.previewListo = false; S.mej.vidListo = false; pintaVistaMejorar(); return;
    case "mej-zoom": S.mej.zoom2 = !S.mej.zoom2; pintaVistaMejorar(); return;
    case "mej-tog": S.mej[btn.dataset.v] = !S.mej[btn.dataset.v]; S.mej.vidListo = false; pintaVistaMejorar(); return;
    case "mej-preview": return cargarPreviewMejora(mejFuenteActual());
    case "mej-preview-video": return cargarPreviewVideoMejora(mejFuenteActual());
    case "mej-lanzar": {
      const lote = (S.mej.lote && S.mej.lote.length) ? S.mej.lote : (mejFuenteActual() ? [mejFuenteActual()] : []);
      if (!lote.length) { toast("Elige primero una foto, vídeo o álbum.", "alert"); return; }
      let lanzados = 0;
      for (const item of lote) {
        const r = await safe("mejora_lanzar", item.id, S.mej.perfil, S.mej.salida,
                             S.mej.fidelidad, S.mej.desentrelazar, S.mej.audioCopy, S.mej.rife60);
        if (r && r.ok && r.job) {
          S.mej.cola.unshift(r.job);
          lanzados += 1;
        }
      }
      if (lanzados > 0) {
        toast(lanzados === 1
          ? "Restauración iniciada en GPU con guardado por bloques."
          : `Restauración en lote iniciada para ${num(lanzados)} archivos en GPU.`);
        pintaNav();
        renderMejorarCola();
        pintaBannerEstadoMejora();
        asegurarPollMejora();
      }
      return;
    }
    case "mej-toggle-job": {
      const jid = btn.dataset.v;
      const j = (S.mej.cola || []).find(x => x.id === jid);
      if (!j) return;
      const r = await safe(j.estado === "pausado" ? "mejora_reanudar" : "mejora_pausar", jid);
      if (r && r.ok && r.job) {
        Object.assign(j, r.job);
        if (r.mensaje) toast(r.mensaje);
        pintaNav();
        renderMejorarCola();
        pintaBannerEstadoMejora();
        asegurarPollMejora();
      }
      return;
    }
    case "mej-cancel-job": {
      const jid = btn.dataset.v;
      const r = await safe("mejora_cancelar", jid);
      if (r && r.ok) {
        S.mej.cola = (S.mej.cola || []).filter(x => x.id !== jid);
        toast(r.mensaje || "Trabajo cancelado.");
        pintaNav();
        renderMejorarCola();
        pintaBannerEstadoMejora();
      }
      return;
    }
    case "mej-abrir-copia": {
      if (id) return abrirVisor(id, null);
      if (btn.dataset.r) return safe("abrir_archivo", btn.dataset.r);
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
    case "ajuste-tema": return setTema(btn.dataset.v);
    case "vid-cache-limpiar": {
      const r = await safe("video_limpiar_cache", null);
      if (r) {
        toast(r.borrados
          ? `Caché de vídeo limpiada: ${bytes(r.liberado_bytes || 0)} liberados (${r.borrados} entradas).`
          : "La caché de vídeo ya estaba vacía.");
        const tv = $("#ajTamVideo");
        if (tv) tv.textContent = "0 B";
      }
      return;
    }
    case "thumbs-cache-limpiar": {
      const r = await safe("thumbs_limpiar");
      if (r) {
        toast(r.borrados
          ? `Caché de miniaturas limpiada: ${bytes(r.liberado_bytes || 0)} liberados (${num(r.borrados)} archivos).`
          : "La caché de miniaturas ya estaba vacía.");
        const tt = $("#ajTamThumbs");
        if (tt) tt.textContent = "0 B (0 archivos)";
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

/* Selección múltiple por deslizamiento estilo iPhone (swipe-to-select):
   funciona sobre fotos/vídeos (Galería, Carpetas abiertas, Personas abiertas,
   Papelera), tarjetas de Carpetas (índice) y tarjetas de Personas (índice).
   Mantén pulsado el clic izquierdo sobre cualquier tarjeta y desliza el ratón
   como si pasaras el dedo: selecciona o deselecciona todo el rango barrido,
   revierte al retroceder y hace auto-scroll suave en los bordes. */
let _recienArrastro = false;
function instalarArrastreSeleccion() {
  const mid = $("#mid");
  if (!mid) return;
  let drag = null;
  let scrollRaf = null;
  let ghostEl = null;
  let dropTargetEl = null;

  const _normFm = r => {
    let s = String(r || "").trim().replace(/\//g, "\\");
    if (s.length === 2 && s[1] === ":") return (s + "\\").toLowerCase();
    while (s.length > 3 && s.endsWith("\\")) s = s.slice(0, -1);
    return s.toLowerCase();
  };
  const _esDentroFm = (ruta, raiz) => {
    const rn = _normFm(ruta), kn = _normFm(raiz);
    if (!rn || !kn) return false;
    if (rn === kn) return true;
    return kn.endsWith("\\") ? rn.startsWith(kn) : rn.startsWith(kn + "\\");
  };
  const _limpiarDropVisual = () => {
    if (dropTargetEl && dropTargetEl.classList) dropTargetEl.classList.remove("fm-drop-target");
    dropTargetEl = null;
    if (ghostEl && ghostEl.parentNode) ghostEl.parentNode.removeChild(ghostEl);
    ghostEl = null;
    if (document.body && document.body.classList) document.body.classList.remove("arrastrando-mover");
  };
  const _buscarDestinoDrop = (x, y, dragObj) => {
    if (typeof document.elementFromPoint !== "function") return null;
    const el = document.elementFromPoint(x, y);
    if (!el || !el.closest) return null;
    const fmActual = (S.fm && S.fm.ruta) ? _normFm(S.fm.ruta) : "";
    let candEl = el.closest("#v-carpetas .folder-card[data-ruta]");
    let ruta = candEl ? (candEl.dataset.ruta || "") : "";
    let nombre = candEl ? ((candEl.querySelector("b") || {}).textContent || "") : "";
    if (!ruta) {
      candEl = el.closest("#v-carpetas .fm-miga[data-ruta], #v-carpetas .fm-drive-switch .chip[data-ruta]");
      if (candEl) {
        ruta = candEl.dataset.ruta || "";
        nombre = (candEl.textContent || "").trim();
      }
    }
    if (!ruta) {
      candEl = el.closest('#v-carpetas [data-accion="fm-subir"]');
      if (candEl && S.fm && S.fm.datos && S.fm.datos.padre) {
        ruta = S.fm.datos.padre;
        nombre = ruta.split(/[\\/]/).filter(Boolean).pop() || ruta;
      }
    }
    if (!ruta || _normFm(ruta) === fmActual) return null;
    if (dragObj.moveTipo === "dirs" && dragObj.rutas.some(r => _esDentroFm(ruta, r))) return null;
    return { el: candEl, ruta, nombre: nombre || (ruta.split(/[\\/]/).filter(Boolean).pop() || ruta) };
  };
  const _actualizarGhostYDestino = (x, y) => {
    if (!drag || drag.tipo !== "fm-move") return;
    if (!ghostEl) {
      ghostEl = document.createElement("div");
      ghostEl.id = "fmDragGhost";
      ghostEl.className = "fm-drag-ghost";
      document.body.appendChild(ghostEl);
    }
    const dest = _buscarDestinoDrop(x, y, drag);
    if (dropTargetEl !== (dest ? dest.el : null)) {
      if (dropTargetEl && dropTargetEl.classList) dropTargetEl.classList.remove("fm-drop-target");
      dropTargetEl = dest ? dest.el : null;
      if (dropTargetEl && dropTargetEl.classList) dropTargetEl.classList.add("fm-drop-target");
    }
    drag.dropRuta = dest ? dest.ruta : "";
    const n = drag.rutas.length;
    const baseTxt = n === 1
      ? drag.etiquetaUnica
      : (drag.moveTipo === "dirs" ? `${n} carpetas` : `${n} archivos`);
    ghostEl.innerHTML = dest
      ? `${ic("folder")} <span>Mover <b>${esc(baseTxt)}</b> → <b>${esc(dest.nombre)}</b></span>`
      : `${ic(drag.moveTipo === "dirs" ? "folder" : "image")} <span>${esc(baseTxt)}</span>`;
    ghostEl.classList.toggle("listo", !!dest);
    ghostEl.style.transform = `translate3d(${Math.round(x + 14)}px, ${Math.round(y + 14)}px, 0)`;
  };
  const modoDragActual = () => {
    if ($("#visor") && $("#visor").classList && $("#visor").classList.contains("on")) return null;
    if ($("#scrim") && $("#scrim").classList && $("#scrim").classList.contains("on")) return null;
    if (S.vista === "galeria" || S.vista === "papelera") return "fotos";
    if (S.vista === "carpetas") return "fm";
    if (S.vista === "personas") return S.pers.abierta ? "fotos" : "personas";
    if (S.vista === "albumes") return S.alb.abierto ? "fotos" : "albumes";
    return null;
  };

  const listaOrdenModo = (modo) => {
    if (modo === "fm-dirs") return ((S.fm && S.fm.datos && S.fm.datos.carpetas) || []).map(c => c.ruta);
    if (modo === "fm-files") return ((S.fm && S.fm.datos && S.fm.datos.archivos) || []).map(a => a.ruta);
    if (modo === "carpetas") return _carpetasFiltradasOrdenadas().map(c => c.ruta);
    if (modo === "personas") return $$("#v-personas .card-t[data-id]").map(el => Number(el.dataset.id));
    if (modo === "albumes") return (S.alb.lista || []).map(a => Number(a.id));
    const gridFoto = S.vista === "carpetas" && S.carp.abierta ? $("#grid-carpeta")
      : (S.vista === "albumes" && S.alb.abierto ? $("#grid-album")
        : (S.vista === "personas" && S.pers.abierta ? $("#grid-persona")
          : (S.vista === "papelera" ? $("#grid-papelera") : $("#grid"))));
    if (gridFoto && window.VisionAIScroll && window.VisionAIScroll.esScrollGrid(gridFoto)) {
      return window.VisionAIScroll.ordenVisual(gridFoto) || [];
    }
    if (S.vista === "carpetas" && S.carp.abierta) return (S.carp.items || []).map(x => Number(x.id));
    if (S.vista === "albumes" && S.alb.abierto) return (S.alb.items || []).map(x => Number(x.id));
    if (S.vista === "personas" && S.pers.abierta) return (S.pers.items || []).map(x => Number(x.id));
    if (S.vista === "papelera") return (S.pap.items || []).map(x => Number(x.id));
    return (S.items || []).map(x => Number(x.id));
  };

  const claveDeElemento = (el, modo) => {
    if (!el || !el.closest) return null;
    if (modo === "fm-dirs") {
      const card = el.closest("#v-carpetas .folder-card[data-ruta]");
      return card ? (card.dataset.ruta || null) : null;
    }
    if (modo === "fm-files") {
      const fig = el.closest("#v-carpetas .fm-media-item[data-ruta]");
      return fig ? (fig.dataset.ruta || null) : null;
    }
    if (modo === "fm") {
      const card = el.closest("#v-carpetas .folder-card[data-ruta]");
      if (card && card.dataset.ruta) return card.dataset.ruta;
      const fig = el.closest("#v-carpetas .fm-media-item[data-ruta]");
      return fig ? (fig.dataset.ruta || null) : null;
    }
    if (modo === "carpetas") {
      const card = el.closest(".folder-card[data-r]");
      return card ? (card.dataset.r || null) : null;
    }
    if (modo === "personas") {
      const card = el.closest("#v-personas .card-t[data-id]");
      return card ? Number(card.dataset.id) : null;
    }
    if (modo === "albumes") {
      const card = el.closest("#v-albumes .album-card[data-id]");
      return card ? Number(card.dataset.id) : null;
    }
    const fig = el.closest(".ph[data-id]");
    return fig ? Number(fig.dataset.id) : null;
  };

  const claveEnPunto = (x, y, modo) => {
    if (typeof document.elementFromPoint !== "function") return null;
    return claveDeElemento(document.elementFromPoint(x, y), modo);
  };

  const aplicarBarrido = (actualClave) => {
    if (!drag || actualClave == null) return;
    if (drag.ultimaClave === actualClave && drag.activo) return;
    drag.ultimaClave = actualClave;
    const lista = listaOrdenModo(drag.modo);
    const i0 = lista.indexOf(drag.anchorClave);
    const i1 = lista.indexOf(actualClave);
    const nueva = new Set(drag.baseSel);
    if (i0 >= 0 && i1 >= 0) {
      const a = Math.min(i0, i1), b = Math.max(i0, i1);
      for (let i = a; i <= b; i++) {
        if (drag.seleccionar) nueva.add(lista[i]);
        else nueva.delete(lista[i]);
      }
    } else {
      drag.tocados.add(actualClave);
      for (const k of drag.tocados) {
        if (drag.seleccionar) nueva.add(k);
        else nueva.delete(k);
      }
    }
    if (drag.modo === "fm-dirs" && S.fm) {
      S.fm.sel.clear();
      S.fm.selDirs = nueva;
      S.fm.modoSel = nueva.size > 0;
      if (typeof pintaSelFm === "function") pintaSelFm();
    } else if (drag.modo === "fm-files" && S.fm) {
      S.fm.selDirs.clear();
      S.fm.sel = nueva;
      S.fm.modoSel = nueva.size > 0;
      if (typeof pintaSelFm === "function") pintaSelFm();
    } else if (drag.modo === "carpetas") {
      S.carp.sel = nueva;
      pintaSelCarp();
    } else if (drag.modo === "personas") {
      S.persSel = nueva;
      pintaSelPers();
    } else if (drag.modo === "albumes") {
      S.alb.sel = nueva;
      pintaSelAlb();
    } else {
      S.sel = nueva;
      if (nueva.size === 0) S.modoSel = false;
      pintaSel();
    }
  };

  const pararScroll = () => {
    if (scrollRaf != null) { cancelAnimationFrame(scrollRaf); scrollRaf = null; }
  };
  const pasoAutoScroll = () => {
    if (!drag || !drag.activo) { pararScroll(); return; }
    const mr = mid.getBoundingClientRect();
    let delta = 0;
    if (drag.cy < mr.top + 60) delta = -16;
    else if (drag.cy > mr.bottom - 60) delta = 16;
    if (delta !== 0) {
      mid.scrollTop += delta;
      if (drag.tipo === "fm-move") {
        _actualizarGhostYDestino(drag.cx, drag.cy);
      } else {
        const k = claveEnPunto(drag.cx, drag.cy, drag.modo);
        if (k != null) aplicarBarrido(k);
      }
      scrollRaf = requestAnimationFrame(pasoAutoScroll);
    } else {
      pararScroll();
    }
  };

  mid.addEventListener("dragstart", ev => {
    const modo = modoDragActual();
    if (modo && claveDeElemento(ev.target, modo) != null) ev.preventDefault();
  });
  mid.addEventListener("pointerdown", ev => {
    if (ev.button !== 0) return;
    let modo = modoDragActual();
    if (!modo) return;
    if (ev.target && ev.target.closest && ev.target.closest(
        "button,input,select,textarea,a,.dd-menu,.selbar,.filtros,.greet,.mej-pick-banner,.folder-card-acc,.card-t-acc")) return;
    if (modo === "fm") {
      const cardDir = ev.target.closest("#v-carpetas .folder-card[data-ruta]");
      const cardFile = !cardDir ? ev.target.closest("#v-carpetas .fm-media-item[data-ruta]") : null;
      if (!cardDir && !cardFile) return;
      const enCheck = !!ev.target.closest(".cbx");
      const fm = S.fm || {};
      const hayModoSel = !!(fm.modoSel || (fm.sel && fm.sel.size > 0) || (fm.selDirs && fm.selDirs.size > 0));
      const rutaItem = (cardDir || cardFile).dataset.ruta || "";
      const yaSel = cardDir ? (fm.selDirs && fm.selDirs.has(rutaItem)) : (fm.sel && fm.sel.has(rutaItem));
      const esRaizSinPadre = cardDir && (!fm.ruta);
      if (!enCheck && !ev.shiftKey && !esRaizSinPadre && (!hayModoSel || yaSel)) {
        const moveTipo = cardDir ? "dirs" : "files";
        const rutas = yaSel
          ? Array.from(cardDir ? fm.selDirs : fm.sel)
          : [rutaItem];
        const etiquetaUnica = rutaItem.split(/[\\/]/).filter(Boolean).pop() || rutaItem;
        drag = {
          tipo: "fm-move",
          moveTipo,
          rutas,
          etiquetaUnica,
          dropRuta: "",
          x0: ev.clientX,
          y0: ev.clientY,
          cx: ev.clientX,
          cy: ev.clientY,
          activo: false,
        };
        return;
      }
      modo = cardDir ? "fm-dirs" : "fm-files";
    }
    const anchorClave = claveDeElemento(ev.target, modo);
    if (anchorClave == null) return;
    const setActual = modo === "fm-dirs" ? ((S.fm && S.fm.selDirs) || new Set())
      : (modo === "fm-files" ? ((S.fm && S.fm.sel) || new Set())
        : (modo === "carpetas" ? S.carp.sel : (modo === "personas" ? S.persSel : (modo === "albumes" ? S.alb.sel : S.sel))));
    drag = {
      tipo: "sel",
      modo,
      anchorClave,
      ultimaClave: null,
      seleccionar: !setActual.has(anchorClave),
      x0: ev.clientX,
      y0: ev.clientY,
      cx: ev.clientX,
      cy: ev.clientY,
      baseSel: new Set(setActual),
      tocados: new Set([anchorClave]),
      activo: false,
    };
  });
  window.addEventListener("pointermove", ev => {
    if (!drag) return;
    drag.cx = ev.clientX;
    drag.cy = ev.clientY;
    if (drag.tipo === "fm-move") {
      if (!drag.activo) {
        const mov = Math.hypot(drag.cx - drag.x0, drag.cy - drag.y0);
        if (mov < 8) return;
        drag.activo = true;
        if (document.body && document.body.classList) document.body.classList.add("arrastrando-mover");
      }
      _actualizarGhostYDestino(drag.cx, drag.cy);
      if (scrollRaf == null) pasoAutoScroll();
      return;
    }
    const k = claveEnPunto(ev.clientX, ev.clientY, drag.modo);
    if (!drag.activo) {
      const mov = Math.hypot(drag.cx - drag.x0, drag.cy - drag.y0);
      if (mov < 6 && (k == null || k === drag.anchorClave)) return;
      drag.activo = true;
      if (document.body && document.body.classList) document.body.classList.add("arrastrando-sel");
      aplicarBarrido(k != null ? k : drag.anchorClave);
    } else if (k != null) {
      aplicarBarrido(k);
    }
    if (scrollRaf == null) pasoAutoScroll();
  });
  const finalizarDrag = (cancelar = false) => {
    if (!drag) return;
    const prev = drag;
    drag = null;
    pararScroll();
    _limpiarDropVisual();
    if (document.body && document.body.classList) document.body.classList.remove("arrastrando-sel");
    if (prev.activo) {
      _recienArrastro = true;
      setTimeout(() => { _recienArrastro = false; }, 60);
      if (!cancelar && prev.tipo === "fm-move" && prev.dropRuta && typeof fmMoverArrastrados === "function") {
        fmMoverArrastrados(prev.moveTipo, prev.rutas, prev.dropRuta);
      }
    }
  };
  window.addEventListener("pointerup", () => finalizarDrag(false));
  window.addEventListener("pointercancel", () => finalizarDrag(true));
  document.addEventListener("keydown", ev => {
    if (ev.key === "Escape" && drag && drag.tipo === "fm-move" && drag.activo) {
      ev.preventDefault();
      finalizarDrag(true);
    }
  }, true);
}

function wireEventos() {
  instalarArrastreSeleccion();
  instalarBotonesNavegacionMouse();
  /* Ahorro automático de GPU/CPU cuando la ventana está minimizada o en segundo plano */
  if (typeof document !== "undefined" && document.addEventListener) {
    document.addEventListener("visibilitychange", () => {
      if (document.body && document.body.classList) {
        document.body.classList.toggle("app-oculta", !!document.hidden);
      }
      if (S.tareaActiva) {
        _reprogramarPollTimer();
        if (!document.hidden) pollar();
      }
    });
  }
  /* botón flotante «Volver arriba» + carga diferida por rAF (cero reflow síncrono por píxel) */
  const midScroll = $("#mid");
  if (midScroll) {
    const btnTop = $("#btnSubirArriba");
    let scrollTickRaf = 0;
    let scrollEndT = 0;
    midScroll.addEventListener("scroll", () => {
      if (document.body && document.body.classList) {
        if (!scrollEndT) document.body.classList.add("scrolling");
        clearTimeout(scrollEndT);
        scrollEndT = setTimeout(() => {
          scrollEndT = 0;
          if (document.body && document.body.classList) document.body.classList.remove("scrolling");
          // Al frenar el scroll, asegurar reciclado limpio de bloques fuera de pantalla
          const secAct = $("#v-" + S.vista);
          if (secAct && window.VisionAIVirtual) window.VisionAIVirtual.actualizarVista(secAct, true);
          _asegurarSentinelNoPasado();
          const cargandoFin = !!(paginaGaleria || paginaCarpeta || paginaAlbum || paginaPapelera || (typeof paginaPersona !== "undefined" && paginaPersona));
          if (!cargandoFin && _huecoScrollSentinel() >= 0) {
            catchupScrollRacha = 0;
            dispararSentinelActual();
          }
        }, 140);
      }
      if (scrollTickRaf) return;
      scrollTickRaf = requestAnimationFrame(() => {
        scrollTickRaf = 0;
        if (btnTop) btnTop.hidden = midScroll.scrollTop < 360;
        const secAct = $("#v-" + S.vista);
        if (secAct && window.VisionAIVirtual) window.VisionAIVirtual.programarBarrido(secAct);
        _asegurarSentinelNoPasado();
        const cargandoYa = !!(paginaGaleria || paginaCarpeta || paginaAlbum || paginaPapelera || (typeof paginaPersona !== "undefined" && paginaPersona));
        if (!cargandoYa && _huecoScrollSentinel() >= 0) {
          catchupScrollRacha = 0;
          dispararSentinelActual();
        }
      });
    }, {passive: true});
  }
  /* resize: las columnas explícitas de la galería sólo se redistribuyen si
     cambia el NÚMERO de columnas (debounce 150 ms); con el mismo número,
     flex reajusta los anchos sin mover tarjetas (Tanda 3, dic 2026). */
  let resizeGaleriaT = null;
  window.addEventListener("resize", () => {
    clearTimeout(resizeGaleriaT);
    resizeGaleriaT = setTimeout(() => {
      resizeGaleriaT = null;
      if (S.vista === "galeria") refluirGaleria();
      if (S.vista === "carpetas") refluirCarpetas();
      if (S.vista === "albumes") refluirAlbum();
      if (S.vista === "personas") refluirPersona();
      if (S.vista === "papelera") refluirPapelera();
      if (window.VisionAIVirtual && typeof window.VisionAIVirtual.reagruparVgrids === "function") {
        window.VisionAIVirtual.reagruparVgrids();
      }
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
    const jump = ev.target.closest("[data-jump]");
    if (jump) {
      const titulo = jump.dataset.titulo || "";
      const claveCat = titulo || "__sin_clasificar__";
      S.temaActivo = titulo;
      const el = (!S.filtros.categoria)
        ? (document.getElementById(jump.dataset.jump) ||
           $$("#grid-tematicas .tema-sec").find(s => (s.dataset && s.dataset.temaSec || "") === titulo))
        : null;
      if (el && el.scrollIntoView) {
        $$("#colRight [data-jump]").forEach(x => x.classList.toggle("on", x === jump));
        el.scrollIntoView({behavior: "smooth", block: "start"});
        return;
      }
      // Si la temática aún no está en el DOM (bibliotecas grandes con miles de fotos
      // en temas anteriores), filtrar directo a esa temática (o limpiar si ya estaba activa).
      if (S.filtros.categoria === claveCat) {
        S.filtros.categoria = null;
        S.ctxNombre = null;
      } else {
        S.filtros.categoria = claveCat;
        S.ctxNombre = titulo ? `Temática: ${titulo}` : "Temática: Sin clasificar";
      }
      await renderVista("galeria");
      return;
    }
    if (_recienArrastro) { ev.preventDefault(); return; }
    const btn = ev.target.closest("[data-accion]");
    const fig = ev.target.closest(".ph");
    const navA = ev.target.closest("#nav a");
    if (navA) { ev.preventDefault(); await go(navA.dataset.vista); return; }
    if (btn) {
      ev.preventDefault();
      /* una opción del menú «Más» cierra el menú antes de ejecutar su acción
         (la delegación global de [data-accion] no cambia) */
      if (btn.closest("#selMenu")) cierraMenuSel(false);
      try { await manejarAccion(btn, ev); } catch (e) { toast(String((e && e.message) || e), "alert"); }
      return;
    }
    if (fig && $("#visor").contains(fig)) return;
    if (fig) {
      if (ev.target.closest(".cbx") || S.modoSel) { toggleSel(Number(fig.dataset.id)); return; }
      const navCtx = _navIdsVisuales(S.vista);
      await abrirVisor(Number(fig.dataset.id), navCtx && navCtx.length ? navCtx : null);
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
    /* U01: trampa de foco Tab/Shift+Tab dentro de modales activos (#scrim o
       #visor) para que el teclado nunca escape al fondo inerte. */
    if (ev.key === "Tab") {
      const scrimEl = $("#scrim");
      const visorEl = $("#visor");
      const modal = (scrimEl && scrimEl.classList && scrimEl.classList.contains("on")) ? scrimEl
        : ((visorEl && visorEl.classList && visorEl.classList.contains("on")) ? visorEl : null);
      if (modal) {
        const list = _enfocables(modal);
        if (list.length) {
          const primero = list[0], ultimo = list[list.length - 1];
          const actual = document.activeElement;
          const dentro = modal.contains ? modal.contains(actual) : list.includes(actual);
          if (!dentro) {
            ev.preventDefault();
            (ev.shiftKey ? ultimo : primero).focus();
            return;
          }
          if (ev.shiftKey && actual === primero) {
            ev.preventDefault();
            ultimo.focus();
            return;
          }
          if (!ev.shiftKey && actual === ultimo) {
            ev.preventDefault();
            primero.focus();
            return;
          }
        }
      }
    }
    /* Guarda global (punto 3): con el foco en input, textarea, select o
       contenido editable NO se disparan atajos. Excepciones: Escape (cierra
       diálogos/visor) y Ctrl+K (enfoca la búsqueda). */
    const ae = document.activeElement || {};
    const escribiendo = ["INPUT", "TEXTAREA", "SELECT"].includes(ae.tagName) || ae.isContentEditable;
    const esEscape = ev.key === "Escape";
    const esCtrlK = (ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "k";
    if (ev.key === "BrowserBack" || (!escribiendo && ev.altKey && !ev.ctrlKey && !ev.shiftKey && ev.key === "ArrowLeft")) {
      ev.preventDefault();
      navegarHistorialAtras(false);
      return;
    }
    if (ev.key === "BrowserForward" || (!escribiendo && ev.altKey && !ev.ctrlKey && !ev.shiftKey && ev.key === "ArrowRight")) {
      ev.preventDefault();
      navegarHistorialAdelante(false);
      return;
    }
    if (escribiendo && !esEscape && !esCtrlK) return;
    if (esEscape) {
      if ($("#scrim").classList.contains("on")) { const c = $("#dlgCancel"); if (c) c.click(); else cerrarDialogo(); return; }
      if ($("#visor").classList.contains("on")) {
        if (S.visorDibujandoRostro) { _actualizarModoDibujoRostro(false); return; }
        cerrarVisor();
        return;
      }
      /* menú «Más» de la barra de selección: Escape lo cierra y devuelve el
         foco al disparador (después de diálogos y visor, que mandan) */
      if (menuSelAbierto()) { cierraMenuSel(true); return; }
      if (S.vista === "carpetas" && S.fm && (S.fm.selDirs.size || S.fm.sel.size || S.fm.modoSel) && typeof manejarAccionGestor === "function") {
        manejarAccionGestor("fm-sel-limpiar", { dataset: {} });
        return;
      }
      if (S.sel.size || S.modoSel) {
        S.sel.clear(); S.modoSel = false; pintaSel();
        return;
      }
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
    if (ev.key === "Delete") {
      if (S.vista === "carpetas" && S.fm && typeof manejarAccionGestor === "function") {
        if (S.fm.selDirs.size) { manejarAccionGestor("fm-papelera-dirs", { dataset: {} }); return; }
        if (S.fm.sel.size) { manejarAccionGestor("fm-borrar-sel", { dataset: {} }); return; }
      }
      if ((S.vista === "galeria" || (S.vista === "albumes" && S.alb.abierto) || (S.vista === "personas" && S.pers.abierta)) && S.sel.size) {
        accionPapelera(idsSel());
      }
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
  const progTgl = $("#progToggle");
  if (progTgl) progTgl.addEventListener("click", () => _setProgColapsado(!_progColapsado(), true));
}

/* ============================ ARRANQUE ====================================== */
let _bannerVisto = false;
let _booted = false;

function bannerSinApi() {
  revelarApp();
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
  const turnoInicial = turnoVista;
  const est = await safe("estado");
  if (!est) { revelarApp(); return; }
  S.estado = est;
  S.thumbsBase = est.thumbs_base || "";
  if (est.temas && window.VisionAIThemes) {
    window.VisionAIThemes.registrarTemas(est.temas);
  }
  if (est.chrome_nativo) {
    if (document.body && document.body.classList) document.body.classList.add("chrome-nativo");
    try { if (window.localStorage) localStorage.setItem("visionai_chrome_nativo", "1"); } catch (_) {}
  } else {
    if (document.body && document.body.classList) document.body.classList.remove("chrome-nativo");
    try { if (window.localStorage) localStorage.setItem("visionai_chrome_nativo", "0"); } catch (_) {}
    instalarBordes();
  }
  aplicarTema(est.ajustes.tema);
  aplicarModo(est.ajustes.modo);
  _cargarEstilosPorVista(est.ajustes.tam_thumb);
  sincronizarEstiloVista("galeria");
  try {
    if (document.body && document.body.classList) {
      const col = window.localStorage ? localStorage.getItem("visionai_nav_colapsada") : null;
      document.body.classList.toggle("nav-colapsada", col !== "0");
      const rcol = window.localStorage ? localStorage.getItem("visionai_right_colapsada") : null;
      document.body.classList.toggle("right-colapsada", rcol !== "0");
    }
  } catch (_) {}
  sincronizarBtnRight();
  S.carpeta = est.ajustes.ultima_carpeta || "";
  S.etiquetas = est.ajustes.etiquetas || "";
  pintaNav();
  revelarApp();
  pintarTituloBarra();
  /* Arranque rápido: no esperar a `facetas()` antes de cargar la primera página
     de la galería; las facetas se cargan en paralelo y refrescan el panel lateral. */
  const promFacetas = safe("facetas").then(f => {
    S.facetas = f;
    if (S.vista === "galeria") renderRight();
  }).catch(() => {});
  if (turnoVista === turnoInicial) await go("galeria");
  await promFacetas;
  if (est.tarea && est.tarea.activa) arrancarPoll();
  iniciarSyncAutomatico();
}

let _syncAutoTimer = null;
let _syncAutoUltimoMs = 0;
let _syncAutoFocusWire = false;
async function dispararSyncFondoSuave(forzar = false) {
  if (!API() || typeof API().sincronizar_disco_auto !== "function") return;
  if (S.tareaActiva) return;
  const ahora = Date.now();
  if (!forzar && (ahora - _syncAutoUltimoMs) < 15000) return;
  _syncAutoUltimoMs = ahora;
  try {
    const r = await api("sincronizar_disco_auto");
    if (!r || !r.iniciada) return;
    let intentos = 0;
    const checar = async () => {
      if (++intentos > 90) return;
      try {
        const st = await api("sincronizar_estado");
        if (st && st.activa) { setTimeout(checar, 1500); return; }
        const res = st && st.resultado;
        if (res && ((res.agregados || 0) + (res.eliminados || 0) + (res.actualizados || 0)) > 0) {
          marcarOtrasVistasSucias(["galeria", "carpetas", "albumes", "personas", "duplicados", "informe", "ajustes"]);
          await refrescar();
          if (S.vista === "carpetas" && typeof fmCargar === "function") {
            await fmCargar(null, true, { silencioso: true, trasSync: true, refrescarRaices: true });
          } else if (S.vista === "galeria") {
            S.vistasSucias.add("galeria");
          }
          toast(`Cambios detectados en disco: +${num(res.agregados || 0)} nuevos · -${num(res.eliminados || 0)} eliminados · ${num(res.actualizados || 0)} modificados.`);
        }
      } catch (_) {}
    };
    setTimeout(checar, 1200);
  } catch (_) {}
}
if (typeof window !== "undefined") window.dispararSyncFondoSuave = dispararSyncFondoSuave;

function iniciarSyncAutomatico() {
  if (!API() || typeof API().sincronizar_disco_auto !== "function") return;
  setTimeout(() => dispararSyncFondoSuave(true), 3500);
  if (!_syncAutoTimer) {
    _syncAutoTimer = setInterval(() => dispararSyncFondoSuave(false), 180000);
  }
  if (!_syncAutoFocusWire && typeof window !== "undefined") {
    _syncAutoFocusWire = true;
    window.addEventListener("focus", () => {
      if (S.vista !== "carpetas") dispararSyncFondoSuave(false);
    });
  }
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
