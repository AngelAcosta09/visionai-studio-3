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
  pers: {
    abierta: null,             // {id, nombre} abierta dentro de Personas, o null (índice)
    filtros: {favorito: false, video: false, imagen: false, orden: "recientes"},
    filtro: "todas",           // todas | con_nombre | sin_nombre (filtro instantáneo local)
    q: "",                     // búsqueda local instantánea en Personas
    listaCache: null,          // copia en memoria para filtrar sin IPC ni parpadeo
    items: [],
    total: 0,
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
  carpeta: "", carpetasCola: [], unidades: [], etiquetas: "",
  tax: null, taxSel: null,      // taxonomía integrada (CLS-1): null = todas activas
  tamThumb: 220,                // ancho de miniatura activo de la vista actual
  tamThumbBase: 220,            // valor base por defecto (desde ajustes)
  tamPorVista: {},              // tamaño de miniatura independiente por categoría/vista
  gridPerfecto: false,          // true = cuadrícula cuadrada uniforme; false = masonry proporción real
  gridPorVista: {},             // factor de forma independiente por categoría/vista
  modoEtiquetar: false,         // modo triage rápido en Galería (temática / persona / visto bueno)
  blur18Activo: false,          // B01: interruptor global del desenfoque «+18» (Ajustes/Galería); DESACTIVADO por defecto si la clave falta
  blur18Ocultar: false,         // B01+: modo «Ocultar +18» — deja de mostrar los archivos marcados como +18 en toda la app
  blur18Revelados: new Set(),   // B01: ids revelados con «Mostrar» — temporales por sesión; se limpian al cambiar de vista o cerrar el visor
  etqMostrarTodas: false,       // dentro de Modo etiquetar, mostrar también ya revisadas
  visorMostrarCaras: false,     // recuadros faciales ocultos por defecto en fotos y vídeos (escritorio y móvil)
  visorCarasPreferencia: false, // preferencia explícita del botón «Mostrar/Ocultar recuadros»
  visorAjuste: "auto",          // "auto" (scroll vertical en fotos largas >= 2.2:1) | "ancho" | "pantalla"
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
const _NUM_FMT_ES = (() => {
  try { return new Intl.NumberFormat("es-ES", { useGrouping: "always" }); }
  catch (_) { return null; }
})();
function num(n) {  // separador de miles español uniforme (4.117 y 12.811)
  if (n == null || isNaN(n)) return "0";
  const v = Number(n);
  return _NUM_FMT_ES ? _NUM_FMT_ES.format(v) : v.toLocaleString("es-ES");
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

/* F29: el preset resaltado es SIEMPRE el más cercano al valor actual
   (proximidad relativa) — antes la marca exigía caerte a ±15 px de un preset
   concreto y un 261 px no resaltaba ninguno. */
function presetTamCercano(px) {
  let mejor = TAM_PRESETS[0];
  for (const p of TAM_PRESETS) {
    if (Math.abs(p[1] - px) < Math.abs(mejor[1] - px)) mejor = p;
  }
  return mejor;
}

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
    const pct = `${Math.max(0, Math.min(100, ((n - 90) / (520 - 90)) * 100)).toFixed(1)}%`;
    cont.querySelectorAll('[data-rol="tamRange"]').forEach(rng => {
      if (Number(rng.value) !== n) rng.value = String(n);
      if (rng.style) rng.style.setProperty("--hg-pct", pct);
    });
    cont.querySelectorAll('[data-rol="tamVal"]').forEach(el => { el.textContent = `${n} px`; });
    const _cercaSync = presetTamCercano(n)[1];
    cont.querySelectorAll('[data-accion="tam-preset"]').forEach(b => {
      b.classList.toggle("on", Number(b.dataset.v || 0) === _cercaSync);
    });
    cont.querySelectorAll('[data-accion="grid-perfecto-toggle"]').forEach(b => {
      b.classList.toggle("on", gp);
      b.setAttribute("aria-pressed", gp ? "true" : "false");
      const lbl = b.querySelector("span");
      if (lbl) lbl.textContent = gp ? "Cuadrícula" : "Masonry";
      else b.innerHTML = `${ic("grid")}<span>${gp ? "Cuadrícula" : "Masonry"}</span>`;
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
  const pct = `${Math.max(0, Math.min(100, ((n - 90) / (520 - 90)) * 100)).toFixed(1)}%`;
  raizUi.querySelectorAll('[data-rol="tamRange"]').forEach(rng => {
    if (Number(rng.value) !== n) rng.value = String(n);
    if (rng.style) rng.style.setProperty("--hg-pct", pct);
  });
  raizUi.querySelectorAll('[data-rol="tamVal"]').forEach(el => { el.textContent = `${n} px`; });
  const _cercaApply = presetTamCercano(n)[1];
  raizUi.querySelectorAll('[data-accion="tam-preset"]').forEach(b => {
    b.classList.toggle("on", Number(b.dataset.v || 0) === _cercaApply);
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

function sliderTamHtml(etiqueta = "Tamaño de las miniaturas", conCuadricula = false, extraIzq = "") {
  /* F29: etiqueta UNIFICADA en todas las vistas — quien pasaba una propia
     («tarjetas de personas», «de duplicados»…) la cede al helper a propósito
     (si alguna vista pinta la suya fuera del helper, lo recoge css/MODULES). */
  etiqueta = "Tamaño de las miniaturas";
  const _cercaP = presetTamCercano(S.tamThumb)[1];
  const presets = TAM_PRESETS.map(([lbl, px]) =>
    `<button type="button" class="gt-p ${px === _cercaP ? "on" : ""}" data-accion="tam-preset" data-v="${px}" title="${px} px">${lbl}</button>`
  ).join("");
  const btnGrid = conCuadricula
    ? `<button type="button" class="gt-p gt-grid ${S.gridPerfecto ? "on" : ""}" data-accion="grid-perfecto-toggle" aria-pressed="${S.gridPerfecto ? "true" : "false"}" title="${S.gridPerfecto ? "Cambiar a proporción real (masonry)" : "Organizar en cuadrícula perfecta uniforme"}">${ic("grid")}<span>${S.gridPerfecto ? "Cuadrícula" : "Masonry"}</span></button><span class="gt-sep" aria-hidden="true"></span>`
    : "";
  const pct = `${Math.max(0, Math.min(100, ((S.tamThumb - 90) / (520 - 90)) * 100)).toFixed(1)}%`;
  return `<div class="galeria-tam">` +
    extraIzq +
    btnGrid +
    `<span class="gt-presets" role="group" aria-label="${esc(etiqueta)}">${presets}</span>` +
    `<span class="gt-sep" aria-hidden="true"></span>` +
    `<input type="range" class="gt-range" min="90" max="520" step="1" ` +
    `value="${S.tamThumb}" style="--hg-pct:${pct}" data-rol="tamRange" aria-label="${esc(etiqueta)}">` +
    `<span class="gt-val" data-rol="tamVal">${S.tamThumb} px</span>` +
    `</div>`;
}

function cablearSliderTam(sec) {
  if (!sec || !sec.querySelector) return;
  const rng = sec.querySelector('[data-rol="tamRange"]');
  if (!rng || typeof rng.addEventListener !== "function") return;
  rng.addEventListener("input", () => aplicarTamThumb(Number(rng.value)));
  /* F29: al soltar (change) el valor salta al preset más cercano — tras un
     arrastre intermedio slider y presets nunca quedan dessincronizados. */
  rng.addEventListener("change", () => aplicarTamThumb(presetTamCercano(Number(rng.value))[1], true));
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
  "hyperglass:oscuro":"#16161A",
  "hyperglass:claro": "#F0F0F3",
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

function _soltarFocoInicialInadvertido() {
  try {
    const b = document.body;
    if (b && b.classList && b.classList.contains("kb-nav")) return;
    const ae = document.activeElement;
    if (ae && ae !== b && ae !== document.documentElement && typeof ae.blur === "function") {
      const tag = String(ae.tagName || "").toUpperCase();
      if (tag === "BUTTON" || tag === "A") ae.blur();
    }
  } catch (_) {}
}

function revelarApp() {
  try {
    const b = document.body;
    if (!b || !b.classList) return;
    const mostrar = () => {
      b.classList.remove("arrancando");
      b.classList.add("listo");
      _soltarFocoInicialInadvertido();
      sincronizarLensHyperGlass(false);
      // Resincronizar tras finalizar la animación/transición de entrada (480 ms)
      setTimeout(() => { _soltarFocoInicialInadvertido(); sincronizarLensHyperGlass(false); }, 520);
    };
    if (typeof requestAnimationFrame === "function") {
      requestAnimationFrame(() => requestAnimationFrame(mostrar));
    } else {
      mostrar();
    }
  } catch (_) {}
}

const HG_LS_KEY = "saturn_hg_params";
const HG_DEFAULTS = { frost: 52, tint: 50, refraction: 67, saturation: 62, surface: 50 };
const HG_LENS_KEYS = {
  galeria: 1, albumes: 2, personas: 3, duplicados: 4, carpetas: 5,
  mejorar: 6, papelera: 7, informe: 8, ajustes: 9,
};
const _hgLive = {
  activo: false,
  motor: "off",
  modoCaptura: "off",
  reqSeq: 0,
  lookRaf: 0,
  lookPendiente: null,
  lensTimer: 0,
  listenersWired: false,
};

function _hgGlassWashes(oscuro, surface) {
  const v = Math.max(0, Math.min(100, Number(surface) || 0));
  const [w50, c50, w100, c100] = oscuro ? [0.18, 0.22, 0.40, 0.45] : [0.20, 0.35, 0.30, 0.50];
  const lerp = (a, b, t) => a * (1 - t) + b * t;
  if (v <= 50) {
    const t = v / 50;
    return [lerp(0, w50, t), lerp(0, c50, t)];
  }
  const t = (v - 50) / 50;
  return [lerp(w50, w100, t), lerp(c50, c100, t)];
}

function _hgEtiquetaEstado() {
  if (_hgLive.activo && _hgLive.motor === "rf-glass") {
    const cap = _hgLive.modoCaptura === "session" ? "captura por sesión" : "escritorio en vivo";
    return { live: true, texto: `Motor GPU Direct3D 11 activo (${cap})` };
  }
  if (_hgLive.activo && _hgLive.motor === "acrylic") {
    return { live: true, texto: "Transparencia nativa Windows Acrylic activa" };
  }
  if (window.SaturnRemote && typeof window.SaturnRemote.esWeb === "function" && window.SaturnRemote.esWeb()) {
    return { live: false, texto: "Modo navegador web (cristal CSS)" };
  }
  return { live: false, texto: "Cristal CSS" };
}

function _hgActualizarBadgeAjustes() {
  const el = $("#hgEngineStatus");
  if (!el) return;
  const info = _hgEtiquetaEstado();
  el.textContent = info.texto;
  if (el.classList) el.classList.toggle("live", !!info.live);
}

function _hgEnviarLookGPU(p) {
  if (!_hgLive.activo || _hgLive.motor !== "rf-glass") return;
  _hgLive.lookPendiente = p;
  if (_hgLive.lookRaf) return;
  const dispatch = () => {
    _hgLive.lookRaf = 0;
    const lp = _hgLive.lookPendiente;
    _hgLive.lookPendiente = null;
    if (!lp || !_hgLive.activo || _hgLive.motor !== "rf-glass") return;
    api("hyperglass_look", lp.frost, lp.tint, lp.refraction, lp.saturation).catch(() => {});
  };
  if (typeof requestAnimationFrame === "function") {
    _hgLive.lookRaf = requestAnimationFrame(dispatch);
  } else {
    dispatch();
  }
}

// Guardia de deduplicación: no reenviar la misma geometría de lente al bridge
// nativo. Cada llamada cuesta ~7 ms de hilo principal; las tormentas de
// scroll/resize la inundaban. Se rearma en sincronizarHyperGlassNativo().
function _hgEnviarLens(...args) {
  const sig = JSON.stringify(args);
  if (sig === _hgLive.lensUltimo) return;
  _hgLive.lensUltimo = sig;
  api("hyperglass_lens", ...args).catch(() => {});
}

function sincronizarLensHyperGlass(animate = true) {
  if (S.tema !== "hyperglass" || !_hgLive.activo || _hgLive.motor !== "rf-glass") return;
  if (!document.body) return;
  // Evitar medir coordenadas distorsionadas durante el arranque inicial
  if (document.body.classList && document.body.classList.contains("arrancando")) return;
  const visorEl = $("#visor");
  const visorAbierto = !!(visorEl && visorEl.classList && visorEl.classList.contains("on"));
  if ((document.body.classList && document.body.classList.contains("modo-movil")) || visorAbierto) {
    _hgEnviarLens(0, 0, null, null, 0, 0, 0, !!animate);
    return;
  }
  const nav = $("#nav");
  const act = nav ? nav.querySelector("a.on") : null;
  if (!nav || !act) {
    _hgEnviarLens(0, 0, null, null, 0, 0, 0, !!animate);
    return;
  }
  const r = act.getBoundingClientRect();
  const c = nav.getBoundingClientRect();
  const vw = window.innerWidth || 0;
  const vh = window.innerHeight || 0;
  if (r.width < 4 || r.height < 4 || vw < 10 || vh < 10) {
    _hgEnviarLens(0, 0, null, null, 0, vw, vh, false);
    return;
  }
  const vista = act.dataset && act.dataset.vista ? act.dataset.vista : S.vista;
  const key = HG_LENS_KEYS[vista] || 99;
  _hgEnviarLens(
    0,
    key,
    [r.left, r.top, r.width, r.height],
    [c.left, c.top, c.width, c.height],
    r.height * 0.5,
    vw,
    vh,
    !!animate,
  );
}

function _hgWireListeners() {
  if (_hgLive.listenersWired || typeof window === "undefined") return;
  _hgLive.listenersWired = true;
  const reprogramar = (delay = 30) => {
    if (S.tema !== "hyperglass" || _hgLive.motor !== "rf-glass") return;
    clearTimeout(_hgLive.lensTimer);
    _hgLive.lensTimer = setTimeout(() => sincronizarLensHyperGlass(false), delay);
  };
  window.addEventListener("resize", () => reprogramar(30));
  const nav = $("#nav");
  if (nav) {
    // Throttle (~30 Hz), no debounce: el lente debe SEGUIR durante el scroll;
    // con debounce se quedaría fijo hasta que el gesto termine y saltaría
    // al final. Cada llamada lee el rect actual, así que las sincronizaciones
    // espaciadas siguen siendo fieles a la posición del elemento activo.
    let timerScroll = 0;
    nav.addEventListener("scroll", () => {
      if (timerScroll) return;
      timerScroll = setTimeout(() => {
        timerScroll = 0;
        sincronizarLensHyperGlass(false);
      }, 33);
    }, { passive: true });
  }
  const side = document.querySelector && document.querySelector(".col-side");
  const appEl = document.querySelector && document.querySelector(".app");
  if (side && typeof side.addEventListener === "function") {
    // Los eventos de fin de transición burbujan desde muchos hijos: reprogramar
    // los consolida en una sola sincronización.
    side.addEventListener("animationend", () => reprogramar(30));
    side.addEventListener("transitionend", () => reprogramar(30));
  }
  if (appEl && typeof appEl.addEventListener === "function") {
    appEl.addEventListener("transitionend", ev => {
      if (!ev || !ev.propertyName || ev.propertyName === "grid-template-columns" || ev.propertyName === "transform") {
        reprogramar(30);
      }
    });
  }
  if (typeof ResizeObserver === "function") {
    try {
      const ro = new ResizeObserver(() => reprogramar(16));
      if (side) ro.observe(side);
      if (nav) ro.observe(nav);
    } catch (_) {}
  }
}

function _hgInstalarBordes() {
  if (_hgLive.bordesInstalados || typeof document === "undefined" || !document.body) return;
  _hgLive.bordesInstalados = true;
  const g = 4;
  const specs = [
    ["n",  `top:0;left:${g * 2}px;right:${g * 2}px;height:${g}px;cursor:ns-resize`],
    ["s",  `bottom:0;left:${g * 2}px;right:${g * 2}px;height:${g}px;cursor:ns-resize`],
    ["w",  `left:0;top:${g * 2}px;bottom:${g * 2}px;width:${g}px;cursor:ew-resize`],
    ["e",  `right:0;top:${g * 2}px;bottom:${g * 2}px;width:${g}px;cursor:ew-resize`],
    ["nw", `top:0;left:0;width:${g * 2}px;height:${g * 2}px;cursor:nwse-resize`],
    ["ne", `top:0;right:0;width:${g * 2}px;height:${g * 2}px;cursor:nesw-resize`],
    ["sw", `bottom:0;left:0;width:${g * 2}px;height:${g * 2}px;cursor:nesw-resize`],
    ["se", `bottom:0;right:0;width:${g * 2}px;height:${g * 2}px;cursor:nwse-resize`],
  ];
  for (const [borde, css] of specs) {
    const el = document.createElement("div");
    el.className = "hg-borde";
    el.style.cssText = css;
    el.addEventListener("mousedown", ev => {
      if (ev.button !== 0) return;
      ev.preventDefault();
      api("ventana_redimensionar_nativo", borde).catch(() => {});
    });
    document.body.appendChild(el);
  }
}

async function sincronizarHyperGlassNativo() {
  if (!document.body || !document.body.classList) return;
  _hgLive.lensUltimo = ""; // rearma la deduplicación: al conmutar motor/tema el estado nativo se reinicia
  const seq = ++_hgLive.reqSeq;
  const esWeb = !!(window.SaturnRemote && typeof window.SaturnRemote.esWeb === "function" && window.SaturnRemote.esWeb());
  const a = API();
  const tieneApi = !!(a && typeof a.hyperglass_activar === "function");

  if (S.tema === "hyperglass" && !esWeb && tieneApi) {
    _hgWireListeners();
    const oscuro = S.modo !== "claro";
    const params = leerParamsHyperGlass();
    try {
      const res = await api("hyperglass_activar", true, oscuro, params);
      if (seq !== _hgLive.reqSeq) return;
      if (res && res.ok && res.activo) {
        _hgLive.activo = true;
        _hgLive.motor = res.motor || "rf-glass";
        _hgLive.modoCaptura = res.modo_captura || "off";
        document.body.classList.add("hg-live");
        document.body.classList.toggle("hg-gpu-lens", _hgLive.motor === "rf-glass");
        document.body.classList.toggle("hg-chrome-glass", !!res.barra_cristal);
        if (res.barra_cristal) _hgInstalarBordes();
        _hgActualizarBadgeAjustes();
        if (_hgLive.motor === "rf-glass") {
          const syncLens = () => sincronizarLensHyperGlass(false);
          if (typeof requestAnimationFrame === "function") requestAnimationFrame(() => requestAnimationFrame(syncLens));
          else syncLens();
          if (res.estado === "starting" || _hgLive.modoCaptura === "off") {
            setTimeout(() => {
              if (seq !== _hgLive.reqSeq || !_hgLive.activo) return;
              api("hyperglass_estado").then(st => {
                if (seq !== _hgLive.reqSeq || !st) return;
                if (!st.activo || (typeof st.estado === "string" && st.estado.startsWith("failed"))) {
                  _hgLive.activo = false;
                  _hgLive.motor = "off";
                  _hgLive.modoCaptura = "off";
                  document.body.classList.remove("hg-live", "hg-gpu-lens", "hg-chrome-glass");
                  _hgActualizarBadgeAjustes();
                  const modoAct = S.modo === "claro" ? "claro" : "oscuro";
                  const hexAct = COLORES_BARRA_TITULO[`${S.tema}:${modoAct}`] || (modoAct === "claro" ? "#ECEFF6" : "#14161D");
                  api("hyperglass_activar", false, modoAct !== "claro", null, hexAct).catch(() => {});
                  return;
                }
                if (st.modo_captura) _hgLive.modoCaptura = st.modo_captura;
                if (st.motor) _hgLive.motor = st.motor;
                _hgActualizarBadgeAjustes();
              }).catch(() => {});
            }, 450);
          }
        }
        return;
      }
    } catch (_) {}
  }

  const estabaActivo = _hgLive.activo;
  _hgLive.activo = false;
  _hgLive.motor = "off";
  _hgLive.modoCaptura = "off";
  document.body.classList.remove("hg-live", "hg-gpu-lens", "hg-chrome-glass");
  _hgActualizarBadgeAjustes();
  if (estabaActivo && !esWeb && tieneApi) {
    const modo = S.modo === "claro" ? "claro" : "oscuro";
    const hex = COLORES_BARRA_TITULO[`${S.tema}:${modo}`] || (modo === "claro" ? "#F4F0E7" : "#1A1626");
    try {
      await api("hyperglass_activar", false, modo !== "claro", null, hex);
    } catch (_) {}
    if (seq === _hgLive.reqSeq) pintarTituloBarra();
  }
}

function leerParamsHyperGlass() {
  try {
    const raw = window.localStorage ? localStorage.getItem(HG_LS_KEY) : null;
    if (!raw) return Object.assign({}, HG_DEFAULTS);
    const obj = JSON.parse(raw);
    const clamp = (v, d) => {
      const n = Number(v);
      return Number.isFinite(n) ? Math.max(0, Math.min(100, Math.round(n))) : d;
    };
    return {
      frost: clamp(obj.frost, HG_DEFAULTS.frost),
      tint: clamp(obj.tint, HG_DEFAULTS.tint),
      refraction: clamp(obj.refraction, HG_DEFAULTS.refraction),
      saturation: clamp(obj.saturation, HG_DEFAULTS.saturation),
      surface: clamp(obj.surface, HG_DEFAULTS.surface),
    };
  } catch (_) {
    return Object.assign({}, HG_DEFAULTS);
  }
}

function aplicarParamsHyperGlass(params = null, guardar = false) {
  if (!document.body || !document.body.style) return;
  const st = document.body.style;
  const keys = [
    "--hg-blur", "--hg-sat", "--hg-refract-op",
    "--hg-side-bg", "--hg-bar-bg", "--hg-content-bg",
    "--hg-live-win", "--hg-live-bar", "--hg-live-content",
  ];
  if (S.tema !== "hyperglass") {
    keys.forEach(k => st.removeProperty(k));
    return;
  }
  const p = params ? Object.assign({}, leerParamsHyperGlass(), params) : leerParamsHyperGlass();
  if (guardar) {
    try { if (window.localStorage) localStorage.setItem(HG_LS_KEY, JSON.stringify(p)); } catch (_) {}
  }
  const oscuro = S.modo !== "claro";
  const blurPx = ((p.frost / 100) * 34).toFixed(1);
  const satPct = Math.round(100 + p.saturation * 1.6);
  const refractOp = Math.min(1, Math.max(0, p.refraction / 92)).toFixed(2);
  const sF = p.surface / 100;
  const tF = (p.tint - 50) / 50; // -1..+1 alrededor del valor por defecto (50)
  const clampA = v => Math.max(0.03, Math.min(0.92, v)).toFixed(3);
  if (oscuro) {
    const sideA = clampA(0.06 + sF * 0.44 + tF * 0.08);
    const barA = clampA(0.14 + sF * 0.44 + tF * 0.08);
    const contA = clampA(0.14 + sF * 0.56 + tF * 0.10);
    st.setProperty("--hg-side-bg", `rgba(24, 24, 28, ${sideA})`);
    st.setProperty("--hg-bar-bg", `rgba(20, 20, 24, ${barA})`);
    st.setProperty("--hg-content-bg", `rgba(16, 16, 20, ${contA})`);
  } else {
    const sideA = clampA(0.06 + sF * 0.48 + tF * 0.12);
    const barA = clampA(0.16 + sF * 0.52 + tF * 0.12);
    const contA = clampA(0.16 + sF * 0.60 + tF * 0.14);
    st.setProperty("--hg-side-bg", `rgba(243, 244, 246, ${sideA})`);
    st.setProperty("--hg-bar-bg", `rgba(248, 249, 251, ${barA})`);
    st.setProperty("--hg-content-bg", `rgba(255, 255, 255, ${contA})`);
  }
  const [winA, contLiveA] = _hgGlassWashes(oscuro, p.surface);
  const barLiveA = Math.max(0, Math.min(0.32, winA * 0.45));
  if (oscuro) {
    st.setProperty("--hg-live-win", `rgba(32, 32, 32, ${winA.toFixed(3)})`);
    st.setProperty("--hg-live-bar", `rgba(24, 24, 28, ${barLiveA.toFixed(3)})`);
    st.setProperty("--hg-live-content", `rgba(20, 20, 20, ${contLiveA.toFixed(3)})`);
  } else {
    st.setProperty("--hg-live-win", `rgba(243, 243, 243, ${winA.toFixed(3)})`);
    st.setProperty("--hg-live-bar", `rgba(255, 255, 255, ${barLiveA.toFixed(3)})`);
    st.setProperty("--hg-live-content", `rgba(255, 255, 255, ${contLiveA.toFixed(3)})`);
  }
  st.setProperty("--hg-blur", `${blurPx}px`);
  st.setProperty("--hg-sat", `${satPct}%`);
  st.setProperty("--hg-refract-op", refractOp);
  _hgEnviarLookGPU(p);
}

/* C3: quien quiera saber qué estética y modo están aplicados (ajustes.js marca
   el tema activo) escucha «tema:activo» en document — sin acoplar módulos. Se
   despacha también con pintar=false (el arranque lo usa antes de pintar). */
function _emiteTemaActivo() {
  try {
    if (typeof document !== "undefined" && document.dispatchEvent) {
      document.dispatchEvent(new CustomEvent("tema:activo", { detail: { tema: S.tema, modo: S.modo } }));
    }
  } catch (_) {}
}

function aplicarTema(t, pintar = true) {
  if (t === "glass") t = "hyperglass";
  S.tema = t;
  if (document.body && document.body.dataset) document.body.dataset.th = t;
  try { if (window.localStorage) localStorage.setItem("visionai_tema", t); } catch (_) {}
  $$("#dotsTemas .dot-th").forEach(b => b.classList.toggle("on", b.dataset.tema === t));
  aplicarParamsHyperGlass(null, false);
  if (pintar) {
    sincronizarHyperGlassNativo();
    pintarTituloBarra();
  }
  _emiteTemaActivo();
}
function aplicarModo(m, pintar = true) {
  S.modo = m;
  if (document.body && document.body.classList) document.body.classList.toggle("light", m === "claro");
  try { if (window.localStorage) localStorage.setItem("visionai_modo", m); } catch (_) {}
  /* F4: el popover de Apariencia lleva un segmentado Claro|Oscuro que marca el
     modo ACTUAL (antes el icono sugería «cambiar a» mientras la etiqueta
     mostraba el modo vigente). #icSol/#icLuna ya no viven en el markup: se
     sincronizan por compatibilidad si alguien los re-añade. */
  /* Modo: el popover lleva el botón único #tglModo (icono+etiqueta del modo
     ACTUAL; pulsa para alternar); Ajustes conserva su segmentado con data-v. */
  const _tbModo = $("#tglModo");
  if (_tbModo) {
    const _lblM = _tbModo.querySelector("#tglModoLbl");
    if (_lblM) _lblM.textContent = m === "claro" ? "Claro" : "Oscuro";
    const _icM = _tbModo.querySelector("#tglModoIc");
    if (_icM) _icM.setAttribute("href", m === "claro" ? "#i-sun" : "#i-moon");
    _tbModo.classList.toggle("on", m === "oscuro");
    if (typeof _tbModo.setAttribute === "function") {
      _tbModo.setAttribute("aria-pressed", m === "oscuro" ? "true" : "false");
      _tbModo.setAttribute("title", `Modo actual: ${m === "claro" ? "claro" : "oscuro"} — pulsa para alternar`);
    }
  }
  aplicarParamsHyperGlass(null, false);
  if (pintar) {
    if (S.tema === "hyperglass") sincronizarHyperGlassNativo();
    pintarTituloBarra();
  }
  _emiteTemaActivo();
}
function sincronizarAjustesTemaYModo() {
  const sec = $("#v-ajustes");
  if (!sec || !sec.children.length) return;
  $$(".tema-card", sec).forEach(b => b.classList.toggle("on", b.dataset.v === S.tema));
  $$('[data-accion="ajuste-modo"]', sec).forEach(b => b.classList.toggle("on", b.dataset.v === S.modo));
  const hgBox = $("#hgTuningPanel");
  if (hgBox) hgBox.hidden = S.tema !== "hyperglass";
}
async function setTema(t) { transicionTema(); aplicarTema(t); sincronizarAjustesTemaYModo(); if (window.SaturnMobile) window.SaturnMobile.sincronizar(); await api("guardar_ajustes", t, S.modo).catch(() => {}); }
async function setModo(m) { transicionTema(); aplicarModo(m); sincronizarAjustesTemaYModo(); if (window.SaturnMobile) window.SaturnMobile.sincronizar(); await api("guardar_ajustes", S.tema, m).catch(() => {}); }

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
  const rem = e.servidor_remoto && e.servidor_remoto.remoto ? e.servidor_remoto : null;
  const titBib = rem ? (rem.nombre || "Servidor Saturn") : "Biblioteca local";
  if (blq) {
    const bEl = blq.querySelector("b");
    if (bEl) bEl.textContent = titBib;
    blq.title = txtPeso ? `${titBib} · ${txtConteo} · ${txtPeso}` : `${titBib} · ${txtConteo}`;
  }
  const pill = $("#pillLocal");
  if (pill) {
    /* F12/C5: palabra FIJA dentro de #pillWord («Local» / «Servidor :8765» /
       «Remoto: …»); el detalle (sesiones, alcance, gestión) vive en el title. */
    if (rem) {
      pill.innerHTML = `<span class="gdot"></span> <span id="pillWord">Remoto: ${esc(rem.nombre || "Servidor")}</span>`;
      if (pill.classList) { pill.classList.add("remoto"); pill.classList.remove("srv-on"); }
      pill.title = `Conectado a ${rem.nombre || "servidor Saturn"} (${rem.solo_lectura ? "solo lectura" : "edición y GPU/IA del transmisor"}) · clic para gestionar`;
    } else if (e.servidor_activo) {
      const nSes = Number(e.servidor_sesiones || 0);
      const sesTxt = nSes > 0 ? ` · ${num(nSes)} conectado${nSes === 1 ? "" : "s"}` : "";
      pill.innerHTML = `<span class="gdot"></span> <span id="pillWord">Servidor :${esc(e.servidor_puerto || 8765)}</span>`;
      if (pill.classList) { pill.classList.add("srv-on"); pill.classList.remove("remoto"); }
      pill.title = `Servidor Saturn activo en el puerto ${e.servidor_puerto || 8765}${sesTxt} · clic para ver URL y QR`;
    } else {
      pill.innerHTML = `<span class="gdot"></span> <span id="pillWord">Local</span>`;
      if (pill.classList) { pill.classList.remove("remoto"); pill.classList.remove("srv-on"); }
      pill.title = "Servicio 100 % local — pulsa para ver direcciones del servidor";
    }
  }
  if (window.SaturnMobile && typeof window.SaturnMobile.sincronizar === "function") {
    window.SaturnMobile.sincronizar();
  }
}

async function go(vista, filtrosParcial = null, ctxNombre = null, forzar = false) {
  if (typeof qT !== "undefined") { clearTimeout(qT); qT = null; }
  if (window.SaturnMobile && typeof window.SaturnMobile.cancelarBusquedaPendiente === "function") {
    window.SaturnMobile.cancelarBusquedaPendiente();
  }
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
    if (secAnt) {
      soltarThumbs(secAnt);
      if (window.VisionAIVirtual) window.VisionAIVirtual.hibernarVista(secAnt);
    }
    if (S.vista === "duplicados") soltarDups();
    soltarScrollInfinito();
    ++renderVisor;
    // Al cambiar de pestaña, limpiar la selección para que la barra flotante
    // nunca se quede superpuesta sobre otra vista.
    S.sel.clear();
    S.persSel.clear();
    S.pers.modoSel = false;
    S.alb.sel.clear();
    S.alb.modoSel = false;
    // B01 (§8.2): los revelados «Mostrar» son temporales — al cambiar de vista se tapa de nuevo.
    if (S.blur18Revelados && S.blur18Revelados.size) S.blur18Revelados.clear();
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
    if (S.vista === "ajustes" && vista !== "ajustes" && typeof detenerPollServidorAjustes === "function") {
      detenerPollServidorAjustes();
    }
  }
  S.vista = vista;
  if (vista === "carpetas" && typeof iniciarVigilanciaCarpetas === "function") {
    iniciarVigilanciaCarpetas();
  }
  if (window.SaturnMobile && typeof window.SaturnMobile.sincronizar === "function") {
    window.SaturnMobile.sincronizar();
  }
  sincronizarEstiloVista(vista);
  pintaSel();
  pintaSelPers();
  if (typeof pintaSelFm === "function") pintaSelFm();
  pintaSelAlb();
  $$("#nav a").forEach(a => a.classList.toggle("on", a.dataset.vista === vista));
  $$(".vista").forEach(s => s.classList.toggle("on", s.id === "v-" + vista));
  pintaAlcanceBuscar();
  sincronizarLensHyperGlass(true);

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
    const contScroll = (vista === "albumes")
      ? (S.alb.abierto ? ($("#albAbiertaVista") || sec) : ($("#albIndiceVista") || sec))
      : (vista === "personas")
        ? (S.pers.abierta ? ($("#persAbiertaVista") || sec) : ($("#persIndiceVista") || sec))
        : sec;
    observarScrollInfinito(contScroll);
    if (window.VisionAIVirtual) window.VisionAIVirtual.actualizarVista(contScroll, true);
    // Si la ventana cambió de tamaño mientras esta vista estaba oculta, ajustar columnas sin parpadear
    if (vista === "galeria") refluirGaleria();
    else if (vista === "carpetas") refluirCarpetas();
    else if (vista === "albumes") refluirAlbum();
    else if (vista === "personas") refluirPersona();
    else if (vista === "papelera") refluirPapelera();
    if (window.VisionAIVirtual && typeof window.VisionAIVirtual.reagruparVgrids === "function") {
      window.VisionAIVirtual.reagruparVgrids(contScroll);
    }
    if (_huecoScrollSentinel() >= 0) programarCatchupScroll();
    if (vista === "galeria" && S.filtros.orden === "tematica") observarSeccionesTematica(sec);
    if (vista === "duplicados") {
      const mas = $(".dups-mas");
      if (mas) { sentinelDups = mas; ioDups.observe(mas); }
    }
    if (vista === "mejorar") pintaBannerEstadoMejora();
    if (vista === "carpetas" && typeof fmComprobarCambiosDisco === "function") {
      fmComprobarCambiosDisco({ desdeFoco: true, silencioso: true }).catch(() => {});
    }
    if (vista === "ajustes") {
      if (typeof refrescarSesionesServidorEnSitio === "function") {
        refrescarSesionesServidorEnSitio().catch(() => {});
      }
      if (typeof iniciarPollServidorAjustes === "function") {
        iniciarPollServidorAjustes();
      }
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

/* ==================== B02 · RE-PULSAR LA CATEGORÍA ACTIVA VUELVE A SU PANTALLA BASE ==================== */
/* Tabla de profundidad por vista (docs/auditoria-progreso-tareas.md §9.1):
   personas → S.pers.abierta · álbumes → S.alb.abierto · carpetas → S.fm.ruta ≠ ""
   galería → filtros base + S.ctxNombre/S.modoEtiquetar/selección · duplicados → carpeta
   protegida (S.dups.fuente) + S.dupsFiltro · mejorar → S.mej.pickMode/lote/fileId.
   Si se añade una sub-vista nueva a alguna de estas categorías, ampliar AQUÍ.
   Volver a la raíz NO apila historial (el Atrás del ratón sigue como estaba). */
async function volverRaizVista(vista) {
  const midEl = $("#mid");
  let hizoAlgo = false;
  if (vista === "personas") {
    if (S.pers.abierta) {
      S.pers.abierta = null;
      S.pers.items = []; S.pers.total = 0;
      sincronizarEstiloVista("personas");
      S.sel.clear(); pintaSel();
      await renderPersonas(() => S.vista === "personas");
      renderRight();
      hizoAlgo = true;
    }
  } else if (vista === "albumes") {
    if (S.alb.abierto) {
      S.alb.abierto = null;
      S.alb.items = []; S.alb.total = 0;
      sincronizarEstiloVista("albumes");
      await renderAlbumes(() => S.vista === "albumes");
      renderRight();
      hizoAlgo = true;
    }
  } else if (vista === "carpetas") {
    const fm = S.fm;
    if (fm && fm.ruta) {
      fm.q = ""; fm.tipo = "todo"; fm.orden = "nombre"; fm.desc = false;
      await fmCargar("", false);  // raíces; fmCargar ya limpia selección y modo selección
      hizoAlgo = true;
    }
  } else if (vista === "galeria") {
    const f = S.filtros || {};
    const hayFiltros = !!(f.q || f.categoria || f.etiqueta || f.album_id || f.persona_id
      || f.favorito || f.video || f.imagen)
      || (!!f.orden && f.orden !== "recientes") || !!S.ctxNombre || !!S.modoEtiquetar || S.sel.size > 0;
    if (hayFiltros) {
      S.filtros = {q: "", categoria: null, etiqueta: null, album_id: null, persona_id: null,
                   favorito: false, video: false, imagen: false, orden: "recientes"};
      S.ctxNombre = null;
      S.modoEtiquetar = false;
      S.sel.clear();
      pintaSel();
      pintaAlcanceBuscar();
      await renderVista("galeria");
      hizoAlgo = true;
    }
  } else if (vista === "duplicados") {
    const dups = S.dups || {};
    const hayCarpeta = dups.fuente === "carpeta" || dups.fuente === "carpeta_interna";
    const filtroRaro = !!S.dupsFiltro && S.dupsFiltro !== "todos";
    if (hayCarpeta || filtroRaro) {
      if (filtroRaro) S.dupsFiltro = "todos";
      if (hayCarpeta) {
        const r = await safe("duplicados_quitar_carpeta");
        if (r) { toast(r.mensaje || "Carpeta deseleccionada."); await refrescar(); }
      }
      renderVista("duplicados");
      hizoAlgo = true;
    }
  } else if (vista === "mejorar") {
    if (S.mej && (S.mej.pickMode || (Array.isArray(S.mej.lote) && S.mej.lote.length > 0) || S.mej.fileId != null)) {
      S.mej.pickMode = false;
      S.mej.lote = [];
      S.mej.fileId = null;
      if (document.body && document.body.classList) document.body.classList.remove("mej-expandido");
      renderVista("mejorar");
      hizoAlgo = true;
    }
  } else if (vista === "papelera" && S.sel.size > 0) {
    S.sel.clear();
    pintaSel();
    hizoAlgo = true;
  }
  if (!hizoAlgo && midEl) {
    // Sin profundidad: solo subir el scroll arriba, nunca recargar datos.
    midEl.scrollTo({ top: 0, behavior: "smooth" });
    const btnTop = $("#btnSubirArriba");
    if (btnTop) btnTop.hidden = true;
  }
  return hizoAlgo;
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
/* F34: scrollTickRaf (cargandoFin/cargandoYa) leía paginaCarpeta sin que nadie
   la declarara → ReferenceError en cada navegación a Carpetas que cortaba el
   scroll infinito. El wiring true/false lo pone gestor_archivos.js (MODULES,
   ASIGNACIÓN, no redeclaración: los <script> clásicos comparten ámbito); aquí
   solo se declara y se resetea junto a los demás en go(). */
let paginaCarpeta = false;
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
  if (cargando && !teniaContenido && sec) {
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
  if (typeof pintaSelFm === "function") pintaSelFm();
  pintaSelAlb();   // la barra de selección de álbumes solo vive en el índice de Álbumes
  const renderers = {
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
  try { await (renderers[v] || renderGaleria)(vigente); }
  catch (e) { if (vigente()) sec.innerHTML = vacio("alert", "Error al mostrar esta vista", String((e && e.message) || e)); }
  if (!vigente()) return;
  S.vistasCargadas.add(v);
  if (prevScroll != null && midEl) midEl.scrollTop = prevScroll;
  observarThumbs(sec);
  renderRight();
  if (window.SaturnMobile && typeof window.SaturnMobile.sincronizar === "function") {
    window.SaturnMobile.sincronizar();
  }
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
  else if (idGrid === "grid-album") albCols = nuevoEstado;
  else if (idGrid === "grid-persona") persCols = nuevoEstado;
  else if (idGrid === "grid-papelera") papCols = nuevoEstado;
  if (midEl) {
    midEl.scrollTop = Math.min(prevY, Math.max(0, midEl.scrollHeight - midEl.clientHeight));
  }
  if (cont) {
    const totalAct = idGrid === "grid" ? S.total
      : (idGrid === "grid-album" ? S.alb.total
        : (idGrid === "grid-persona" ? S.pers.total : S.pap.total));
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

function actualizarFavoritoEnSitio(ids, valor) {
  const set = new Set((ids || []).map(Number));
  const listas = [S.items, S.alb.items, S.pers.items, S.pap.items];
  for (const arr of listas) {
    if (!Array.isArray(arr)) continue;
    for (const it of arr) {
      if (set.has(Number(it.id))) it.favorito = !!valor;
    }
  }
  for (const id of set) _visorCacheLimpiar(id);
  const filtroFav = (S.vista === "galeria" && S.filtros.favorito)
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
          `<button class="mini danger" data-accion="carpeta-desvincular" data-r="${esc(c.ruta)}" title="Retirar esta carpeta de Saturn sin borrar ningún archivo del disco">${ic("x")} Desvincular</button>` +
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

/* ---- selector múltiple de discos y carpetas (Ajustes / Indexar) ------------ */
function _normClaveRuta(r) {
  let s = String(r || "").trim().replace(/^"+|"+$/g, "").trim();
  if (!s) return "";
  s = s.replace(/\//g, "\\");
  if (!/^[a-zA-Z]:\\?$/.test(s)) s = s.replace(/\\+$/, "");
  else if (s.length === 2) s += "\\";
  return s.toLowerCase();
}
function _limpiarRutaTexto(r) {
  let s = String(r || "").trim().replace(/^"+|"+$/g, "").trim();
  if (/^[a-zA-Z]:$/.test(s)) s += "\\";
  return s;
}
function _parsearRutasEntrada(txt) {
  const out = [];
  const vistos = new Set();
  for (const linea of String(txt || "").replace(/\r/g, "\n").split("\n")) {
    for (const trozo of linea.split(";")) {
      const s = _limpiarRutaTexto(trozo);
      const k = _normClaveRuta(s);
      if (k && !vistos.has(k)) { vistos.add(k); out.push(s); }
    }
  }
  return out;
}
function _enColaCarpetas(ruta) {
  const k = _normClaveRuta(ruta);
  if (!k) return false;
  return (S.carpetasCola || []).some(x => _normClaveRuta(x) === k);
}
function _agregarRutasCola(rutas) {
  if (!Array.isArray(S.carpetasCola)) S.carpetasCola = [];
  let agregadas = 0;
  for (const r of (rutas || [])) {
    const s = _limpiarRutaTexto(r);
    const k = _normClaveRuta(s);
    if (!k) continue;
    if (!S.carpetasCola.some(x => _normClaveRuta(x) === k)) {
      S.carpetasCola.push(s);
      agregadas++;
    }
  }
  _pintaColaCarpetas();
  return agregadas;
}
function _quitarRutaCola(ruta) {
  const k = _normClaveRuta(ruta);
  S.carpetasCola = (S.carpetasCola || []).filter(x => _normClaveRuta(x) !== k);
  _pintaColaCarpetas();
}
function _toggleRutaCola(ruta) {
  if (_enColaCarpetas(ruta)) _quitarRutaCola(ruta);
  else _agregarRutasCola([ruta]);
}
function _rutasActivasIndexar() {
  const inp = $("#inpCarpeta");
  const extra = inp ? _parsearRutasEntrada(inp.value) : [];
  const res = [];
  const vistos = new Set();
  for (const r of [...(S.carpetasCola || []), ...extra]) {
    const k = _normClaveRuta(r);
    if (k && !vistos.has(k)) { vistos.add(k); res.push(r); }
  }
  if (!res.length && S.carpeta) {
    for (const r of _parsearRutasEntrada(S.carpeta)) {
      const k = _normClaveRuta(r);
      if (k && !vistos.has(k)) { vistos.add(k); res.push(r); }
    }
  }
  return res;
}
function _htmlDiscosDetectados() {
  const unids = Array.isArray(S.unidades) ? S.unidades : [];
  if (!unids.length) return "";
  return `<div class="drive-wrap" id="discosDetectadosWrap">` +
    `<div class="drive-head"><span class="lab" style="margin:0">Discos disponibles <span class="mu">(pulsa varios para añadirlos juntos)</span></span>` +
    `<button type="button" class="mini" data-accion="unidades-refrescar" title="Volver a detectar discos y unidades conectadas">${ic("refresh")} Actualizar</button></div>` +
    `<div class="drive-grid">` +
    unids.map(u => {
      const sel = _enColaCarpetas(u.ruta);
      const nom = u.etiqueta ? `${u.letra} ${u.etiqueta}` : u.ruta;
      const tam = u.total_bytes > 0 ? bytes(u.total_bytes) : "";
      const tip = u.tipo === "extraible" ? "Extraíble" : u.tipo === "red" ? "Red" : "Disco local";
      return `<button type="button" class="drive-chip${sel ? " on" : ""}${u.vinculada ? " vinc" : ""}" data-accion="carpeta-unidad-toggle" data-r="${esc(u.ruta)}" aria-pressed="${sel ? "true" : "false"}" title="${esc(u.ruta)} · ${tip}${tam ? ` · ${tam}` : ""}${u.vinculada ? " (ya vinculada)" : ""}">` +
        `${ic(sel ? "check" : "db")}<span class="dc-nom">${esc(nom)}</span>` +
        (tam ? `<span class="dc-meta">${esc(tam)}</span>` : "") +
        (u.vinculada ? `<span class="dc-tag">Vinculada</span>` : "") +
        `</button>`;
    }).join("") +
    `</div></div>`;
}
function _htmlColaCarpetasInterior() {
  const cola = Array.isArray(S.carpetasCola) ? S.carpetasCola : [];
  if (!cola.length) return "";
  return `<div class="cola-carp-head"><span class="mu"><b>${num(cola.length)}</b> ${cola.length === 1 ? "carpeta o disco listo" : "carpetas o discos listos"} para añadir/indexar:</span>` +
    (cola.length > 1 ? `<button type="button" class="mini ghost" data-accion="carpeta-cola-limpiar">${ic("x")} Limpiar lista</button>` : "") +
    `</div><div class="cola-carp-list">` +
    cola.map(r =>
      `<span class="cola-carp-chip"><span class="mono" title="${esc(r)}">${esc(r)}</span>` +
      `<button type="button" class="cola-x" data-accion="carpeta-cola-quitar" data-r="${esc(r)}" aria-label="Quitar ${esc(r)} de la lista" title="Quitar de la lista">${ic("x")}</button></span>`
    ).join("") +
    `</div>`;
}
function _pintaColaCarpetas() {
  const wrap = $("#colaCarpetasWrap");
  if (wrap) {
    const html = _htmlColaCarpetasInterior();
    wrap.innerHTML = html;
    wrap.hidden = !html;
  }
  const dWrap = $("#discosDetectadosWrap");
  if (dWrap) {
    dWrap.querySelectorAll('[data-accion="carpeta-unidad-toggle"]').forEach(b => {
      const sel = _enColaCarpetas(b.dataset.r);
      b.classList.toggle("on", sel);
      if (typeof b.setAttribute === "function") b.setAttribute("aria-pressed", sel ? "true" : "false");
      const use = b.querySelector("use");
      if (use) use.setAttribute("href", sel ? "#i-check" : "#i-db");
    });
  }
  const n = _rutasActivasIndexar().length;
  const btnA = $("#btnAnadir");
  if (btnA) {
    btnA.innerHTML = n > 1
      ? `${ic("upload")} Añadir ${num(n)} carpetas/discos (rápido)`
      : `${ic("upload")} Añadir carpeta (rápido)`;
  }
  const btnI = $("#btnIndexar");
  if (btnI) {
    btnI.innerHTML = n > 1
      ? `${ic("scan")} Empezar indexado completo (${num(n)})`
      : `${ic("scan")} Empezar indexado completo`;
  }
}
function _bloqueSelectorCarpetasHtml(esRemoto = false) {
  const colaHtml = _htmlColaCarpetasInterior();
  return _htmlDiscosDetectados() +
    `<label class="lab" for="inpCarpeta">Carpetas o unidades de disco${esRemoto ? " (en el servidor)" : ""}</label>` +
    `<div class="fila">` +
    `<input class="inp" id="inpCarpeta" value="${esc(S.carpetasCola && S.carpetasCola.length ? "" : S.carpeta)}" placeholder="D:\\ o C:\\Users\\tu\\Pictures (puedes añadir varias separadas por ;)" spellcheck="false">` +
    `<button type="button" class="btn" data-accion="carpeta-cola-add" title="Agregar esta ruta a la lista para añadir varias carpetas o discos a la vez">${ic("plus")} A la lista</button>` +
    (esRemoto ? "" : `<button type="button" class="btn" data-accion="indexar-explorar" title="Elegir carpeta o disco y sumarlo a la lista">${ic("folder")} Examinar…</button>`) +
    `</div>` +
    `<div class="cola-carp-wrap" id="colaCarpetasWrap"${colaHtml ? "" : " hidden"}>${colaHtml}</div>`;
}
function _cablearSelectorCarpetas(raiz) {
  if (!raiz) return;
  const inp = raiz.querySelector ? raiz.querySelector("#inpCarpeta") : $("#inpCarpeta");
  if (inp) {
    inp.addEventListener("change", () => { S.carpeta = inp.value.trim(); _pintaColaCarpetas(); });
    inp.addEventListener("input", () => { _pintaColaCarpetas(); });
    inp.addEventListener("keydown", ev => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        const rutas = _parsearRutasEntrada(inp.value);
        if (rutas.length) {
          _agregarRutasCola(rutas);
          S.carpeta = rutas[rutas.length - 1];
          inp.value = "";
          _pintaColaCarpetas();
        }
      }
    });
  }
  _pintaColaCarpetas();
}

async function renderIndexar(vigente = () => S.vista === "indexar") {
  const e = S.estado || {};
  const man = e.manifest;
  const mod = e.modelos || {};
  let carpetas = [];
  let excluidas = [];
  let caches = null;
  if (API() && typeof API().carpetas_vinculadas === "function") {
    /* F19: los tamaños de caché se consultan EN PARALELO con las carpetas
       (una sola ida al puente Python, como hace renderAjustes). */
    const [cr, rc, ur] = await Promise.all([
      safe("carpetas_vinculadas"),
      (typeof API().caches_tamano === "function") ? api("caches_tamano").catch(() => null) : Promise.resolve(null),
      (typeof API().listar_unidades === "function") ? api("listar_unidades").catch(() => null) : Promise.resolve(null),
    ]);
    if (!vigente()) return;
    carpetas = (cr && cr.carpetas) || [];
    excluidas = (cr && cr.excluidas) || [];
    S.subcarp.carpetas = carpetas;
    S.subcarp.excluidas = excluidas;
    S.unidades = (ur && ur.ok && Array.isArray(ur.unidades)) ? ur.unidades : [];
    caches = (rc && rc.ok) ? rc : null;
  }
  /* F19: celdas de caché con etiqueta y valor en líneas separadas, ancho mínimo
     y wrap (el estilo .idx-cache-cell lo pone css) + title con el detalle
     completo — antes «58.985 archi/vos)» se partía y se truncaba. */
  const celdaCache = (etq, valor, detalle) =>
    `<div class="idx-cache-cell" title="${esc(detalle || (etq + ": " + valor))}"><span>${etq}</span><b class="mono">${valor}</b></div>`;
  let bloqueCaches;
  if (caches) {
    const vBytes = Number(caches.video_bytes != null ? caches.video_bytes : (caches.bytes || 0));
    const tBytes = Number(caches.thumbs_bytes || 0);
    const tArch = Number(caches.thumbs_archivos || 0);
    const mBytes = Number(caches.mejoradas_bytes || 0);
    const mArch = Number(caches.mejoradas_archivos || 0);
    bloqueCaches =
      celdaCache("Caché de vídeos", bytes(vBytes), `Transcodificación a demanda (HLS + MP4) · ${bytes(vBytes)} en caché; los originales no se tocan`) +
      celdaCache("Caché de miniaturas", `${bytes(tBytes)} (${num(tArch)} arch.)`, `Miniaturas del scroll rápido · se regeneran solas al navegar · ${num(tArch)} archivos · ${bytes(tBytes)}`) +
      celdaCache("Copias Mejorar IA", `${bytes(mBytes)} (${num(mArch)} copias)`, `Copias restauradas · se borran sin tocar los originales · ${num(mArch)} copias · ${bytes(mBytes)}`) +
      celdaCache("Transcodificación", "A demanda", "Los vídeos se transcodifican a HLS + MP4 solo al reproducirlos; los originales no se tocan");
  } else {
    bloqueCaches = celdaCache("Cachés", "—", "Sin datos de caché (o la API local no está disponible)");
  }
  $("#v-indexar").innerHTML =
    `<div class="greet"><div class="gtext"><h1>Añadir carpetas e indexar con IA</h1>` +
    `<p>Cada bloque hace una sola cosa y tiene su propio botón: añadir carpetas o un disco duro entero al instante, indexar con IA local, o analizar también la biblioteca que ya tenías catalogada.</p></div></div>` +
    `<div class="sec-head"><span class="idx-step" aria-hidden="true">1</span><h2>Añadir carpeta o disco duro</h2><span class="mu">rápido, sin analizar</span></div>` +
    `<div class="panel glass">` +
    `<p class="mu">Añade uno o varios discos y carpetas sin analizarlos ni moverlos. Aparecerán al instante en la galería con miniaturas; podrás iniciar el análisis con IA cuando quieras.</p>` +
    _bloqueSelectorCarpetasHtml(false) +
    `<div class="idx-cta"><button class="btn pri" data-accion="anadir-carpeta" id="btnAnadir">${ic("upload")} Añadir carpeta</button>` +
    `<span class="mu">Registro rápido: catalogado al instante, análisis con IA cuando tú lo digas.</span></div>` +
    `</div>` +
    `<div class="sec-head"><h2>Carpetas y subcarpetas vinculadas</h2><span class="mu">desvincular no borra archivos del disco</span></div>` +
    bloqueCarpetasVinculadas(carpetas, excluidas, {conSubcarpetas: true}) +
    `<div class="sec-head"><span class="idx-step" aria-hidden="true">2</span><h2>Indexar con IA local</h2><span class="mu">indexado completo de la carpeta de arriba</span></div>` +
    `<div class="panel glass">` +
    /* F2: lenguaje claro en el texto visible; los motores del indexado
       (SigLIP 2, DINOv2, buffalo_l, SHA-256) viven en el title. */
    `<p class="mu" title="Motores del indexado: clasificación por temática con SigLIP 2, similitud visual con DINOv2, detección de rostros con buffalo_l y duplicados exactos por huella SHA-256.">Indexado completo: escaneo, calidad, clasificación por temática, similitud visual, rostros y duplicados seguros, todo acelerado por GPU. Fotos y vídeos se indexan por igual —no hay filtro de tipo—. Las filas ya registradas con «Añadir carpeta» se reutilizan sin duplicarse.</p>` +
    `<label class="chk"><input type="checkbox" id="chkExport"> Crear además <b>copias</b> organizadas por temática` +
    `<span class="mu"> — la exportación solo crea copias; no mueve los originales.</span></label>` +
    `<div class="idx-def">Desactivada por defecto: el indexado crea el catálogo; marca esto solo si quieres además las copias por temática.</div>` +
    `<div class="idx-cta"><button class="btn pri" data-accion="indexar-iniciar" id="btnIndexar">${ic("scan")} Empezar indexado</button></div>` +
    (!(mod.siglip2 && mod.buffalo)
      ? `<p class="mu nota-mini">${mod.siglip2 ? "" : "Sin los pesos del modelo de temáticas no hay clasificación por temática; "}` +
        `${mod.buffalo ? "" : "sin los pesos del modelo de rostros no hay detección facial; "}` +
        `el indexado sigue catalogando, evaluando calidad y deduplicando. Coloca los pesos en <span class="mono" title="Modelos SigLIP 2 (temáticas) y buffalo_l (rostros)">models/</span>.</p>`
      : "") +
    `</div>` +
    `<div class="sec-head"><span class="idx-step" aria-hidden="true">3</span><h2>Analizar biblioteca existente</h2><span class="mu">ruta alternativa</span></div>` +
    `<div class="panel glass">` +
    `<p class="mu">Analiza los archivos que ya están catalogados usando tu GPU (lotes en CUDA) sin mover ni modificar originales. Úsalo si indexaste sin IA o si añades carpetas poco a poco.</p>` +
    `<label class="chk"><input type="checkbox" id="analisisEtiquetas" checked title="Clasificación por temática con el modelo SigLIP 2"> Clasificar temáticas con IA</label>` +
    `<div class="idx-def">Activada por defecto.</div>` +
    `<label class="chk"><input type="checkbox" id="analisisRostros" checked title="Detección y agrupación de rostros con el modelo buffalo_l"> Detectar y agrupar rostros</label>` +
    `<div class="idx-def">Activada por defecto: los rostros detectados se agrupan en Personas.</div>` +
    `<div class="idx-cta"><button class="btn" data-accion="analizar-biblioteca">${ic("sparkles")} Analizar biblioteca</button></div>` +
    `</div>` +
    /* F19: cachés con celdas propias — etiqueta y valor en líneas separadas,
       wrap y title con el detalle completo (antes se truncaban). */
    `<div class="sec-head"><h2>Cachés y almacenamiento local</h2></div>` +
    `<div class="panel glass idx-cache">${bloqueCaches}</div>` +
    (man ? `<div class="sec-head"><h2>Última corrida</h2></div>` +
      `<div class="panel glass kv">` +
      `<div><span>Carpeta</span><b class="mono">${esc(man.carpeta || "—")}</b></div>` +
      `<div><span>Fecha</span><b>${fechaHora(man.finished_at)}</b></div>` +
      `<div><span>Archivos</span><b>${man.total != null ? num(man.total) : "—"}</b></div>` +
      `<div><span>Duración</span><b>${man.duration_s != null ? man.duration_s.toFixed(1) + " s" : "—"}</b></div>` +
      `<div class="row-der" style="grid-column:1/-1"><button class="btn" data-accion="ir-informe">${ic("chart")} Ver informe completo</button></div>` +
      `</div>` : "");
  _cablearSelectorCarpetas($("#v-indexar"));
  cablearSubcarpetas($("#v-indexar"));
}

/* ============================ VISTA: GALERÍA ================================ */
/* ---- B01 · blur «+18» manual en tarjetas ------------------------------------
   Solo presentación (CSS): la marca vive en el catálogo (files.blur18) y el
   interruptor global es Ajustes → «Blur +18» (S.blur18Activo, persistente).
   «Mostrar» añade el id a S.blur18Revelados (Set temporal por sesión; se limpia
   al cambiar de vista o cerrar el visor) — nunca borra la marca ni toca archivos. */
function _b18Tapado(it) {
  return !!(S.blur18Activo && it && it.blur18
    && !(S.blur18Revelados && S.blur18Revelados.has(Number(it.id))));
}
function figB18Cls(it) {   // clases del contenedor: desenfoque y/o revelado temporal
  if (!(S.blur18Activo && it && it.blur18)) return "";
  const revelado = !!(S.blur18Revelados && S.blur18Revelados.has(Number(it.id)));
  return revelado ? " blur18 revelado" : " blur18";
}
function figB18Chip(it) {  // chip informativo «18+» (solo con el interruptor activo)
  if (!(S.blur18Activo && it && it.blur18)) return "";
  return `<span class="chip-18">18+</span>`;
}
function figB18BtnMostrar(it) {   // botón «Mostrar» únicamente en tarjetas tapadas
  if (!_b18Tapado(it)) return "";
  return `<button type="button" class="b18-mostrar" data-accion="blur18-mostrar-card" data-id="${it.id}" title="Mostrar (el desenfoque vuelve al cambiar de vista)" aria-label="Mostrar archivo marcado +18">${ic("eye")} Mostrar</button>`;
}
/* B01: aplica el revelado del ítem abierto en el visor SIN reconstruirlo — oculta
   la capa, quita el desenfoque del medio y, si era vídeo tapado, dispara la carga. */
function _visorBlurRevelarEnDom() {
  const visor = $("#visor");
  if (!visor) return;
  const ov = visor.querySelector("#visorBlurOv");
  if (ov && "hidden" in ov) ov.hidden = true;
  const img = visor.querySelector("img.visor-pic.blur18");
  if (img) img.classList.remove("blur18");
  const vp = visor.querySelector(".vp.b18-tapado");
  if (vp) {
    const vid = vp.querySelector("video.vp-video");
    vp.classList.remove("b18-tapado");
    if (vid) {
      vid.classList.remove("blur18");
      try { vid.preload = "metadata"; } catch (_) {}
    }
    if (typeof vp._blurRevelar === "function") vp._blurRevelar();  // pide fuente y reanuda intención de play
  }
}
/* B01 (§8.2) + modo Ocultar +18: el control de Galería o Ajustes persiste el
   estado («apagado» | «blur» | «ocultar») y sincroniza las vistas. */
function _modoBlur18Actual() {
  if (S.blur18Ocultar) return "ocultar";
  if (S.blur18Activo) return "blur";
  return "apagado";
}
function _sincronizarControlesBlur18Dom() {
  const sw = $("#swBlur18");
  if (sw && typeof sw.setAttribute === "function") {
    sw.setAttribute("aria-checked", S.blur18Activo ? "true" : "false");
    sw.classList.toggle("on", S.blur18Activo);
    sw.innerHTML = `${ic("eye")} Blur +18: ${S.blur18Activo ? "Activado" : "Desactivado"}`;
  }
  const swOc = $("#swBlur18Ocultar");
  if (swOc && typeof swOc.setAttribute === "function") {
    swOc.setAttribute("aria-checked", S.blur18Ocultar ? "true" : "false");
    swOc.classList.toggle("b18-ocultar", S.blur18Ocultar);
    swOc.classList.toggle("on", false);
    swOc.innerHTML = `${ic("eye")} Ocultar +18: ${S.blur18Ocultar ? "Activado" : "Desactivado"}`;
  }
  const resEl = $("#ajContenidoResumen");
  if (resEl && S.estado) {
    const e = S.estado;
    const nOc = (S.blur18Ocultar && Number(e.blur18_marcados || 0) > 0)
      ? ` · ${num(e.blur18_marcados)} oculto${e.blur18_marcados === 1 ? "" : "s"} (+18)`
      : "";
    resEl.textContent = `${num(e.fotos || 0)} fotos · ${num(e.videos || 0)} vídeos · ${num(e.papelera || 0)} en papelera${nOc}`;
  }
  const btnGal = $("#btnGalBlur18");
  if (btnGal && btnGal.classList) {
    const m = _modoBlur18Actual();
    btnGal.classList.toggle("on", m === "blur");
    btnGal.classList.toggle("b18-ocultar", m === "ocultar");
    btnGal.innerHTML = `${ic("eye")} ${m === "ocultar" ? "Ocultar +18" : "Blur +18"} ${ic("chev")}`;
  }
}
async function _cambiarBlur18(activo, ocultar = null, opts = null) {
  const nxtOcultar = (ocultar === null || ocultar === undefined)
    ? (!!activo && !!S.blur18Ocultar)
    : !!ocultar;
  const nxtActivo = nxtOcultar ? true : !!activo;
  S.blur18Activo = nxtActivo;
  S.blur18Ocultar = nxtOcultar;
  if (S.blur18Revelados && typeof S.blur18Revelados.clear === "function") S.blur18Revelados.clear();
  _sincronizarControlesBlur18Dom();
  const rA = await safe("guardar_ajustes", S.tema, S.modo, null, S.blur18Activo, S.blur18Ocultar);
  if (rA && rA.ok === false) toast("No se pudo guardar el ajuste «Blur +18».", "alert");
  if (typeof _visorCacheLimpiar === "function") _visorCacheLimpiar();
  if (typeof marcarOtrasVistasSucias === "function") {
    marcarOtrasVistasSucias(["galeria", "personas", "carpetas", "albumes", "duplicados", "informe", "papelera"]);
  }
  if (typeof refrescar === "function") await refrescar();
  _sincronizarControlesBlur18Dom();
  const rerender = !!(opts && opts.rerender);
  if (rerender && S.vista && S.vista !== "ajustes") {
    if (S.vista === "carpetas" && typeof fmCargar === "function") {
      await fmCargar(null, true);
    } else if (typeof renderVista === "function") {
      await renderVista(S.vista, false);
    }
  }
  if (typeof renderRight === "function" && S.vista === "galeria") renderRight();
  if (window.SaturnMobile && typeof window.SaturnMobile.sincronizar === "function") {
    window.SaturnMobile.sincronizar();
  }
}
async function _aplicarModoBlur18(modo, conToast = true) {
  const m = (modo === "ocultar" || modo === "blur") ? modo : "apagado";
  const activo = m !== "apagado";
  const ocultar = m === "ocultar";
  await _cambiarBlur18(activo, ocultar, { rerender: true });
  if (conToast && typeof toast === "function") {
    if (m === "ocultar") {
      const nO = Number((S.estado && S.estado.blur18_marcados) || 0);
      toast(nO > 0
        ? `Ocultando ${num(nO)} archivo(s) marcados +18 en toda la app.`
        : "Modo «Ocultar +18» activado (los archivos que marques como +18 dejarán de mostrarse).", "ok");
    } else if (m === "blur") {
      toast("Blur +18 activado: los archivos marcados se muestran difuminados.", "ok");
    } else {
      toast("Blur +18 desactivado: mostrando todos los archivos.", "ok");
    }
  }
}
function figFoto(it) {
  const sel = S.sel.has(it.id) ? " sel" : "";
  const ms = S.modoSel ? " modo-sel" : "";  // las tarjetas nuevas heredan el modo selección
  const badges =
    (it.video ? `<span class="videob">${ic("play")}<i>VÍDEO</i></span>` : "") +
    (it.favorito ? `<span class="favb">${ic("heart")}</span>` : "") +
    (it.dup ? `<span class="dupb" title="Duplicado">${ic("copy")}</span>` : "") +
    figB18Chip(it);   // B01: chip «18+» solo con el interruptor activo y archivo marcado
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
  const esLarga = !it.video && tieneDims && (it.alto / it.ancho) >= 2.2;
  return `<figure class="ph${sel}${ms}${figB18Cls(it)}" data-id="${it.id}"${esLarga ? ` data-larga="1"` : ""} tabindex="0" role="button" aria-label="${esc(it.nombre)}">` +
    `<img ${attrsThumb(it.id)}${arAuto} alt="" style="aspect-ratio:${ar}">` +
    `<span class="cbx" title="Seleccionar">${ic("check")}</span>` +
    `<div class="ov"></div>${badges}${etqBar}${figB18BtnMostrar(it)}` +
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
let albCols = null;                  /* columnas explícitas de #grid-album (vista Álbumes abierta) */
let persCols = null;                 /* columnas explícitas de #grid-persona (vista Personas abierta) */
let papCols = null;                  /* columnas explícitas de #grid-papelera (Papelera estilo galería) */

function invAr(it) {                 /* alto/ancho reservado; igual que figFoto */
  if (S.gridPerfecto) return 1.0;
  return (it.ancho > 0 && it.alto > 0) ? Math.max(0.35, Math.min(2.6, it.alto / it.ancho)) : (it.video ? 9 / 16 : 3 / 4);
}
function numColumnas(W) {            /* misma fórmula que CSS column-width+gap */
  if (window.SaturnMobile && typeof window.SaturnMobile.esMovil === "function" && window.SaturnMobile.esMovil()) {
    return W >= 320 ? Math.max(3, Math.floor((W + 4) / 122)) : 2;
  }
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
  const g = (idGrid && $("#" + idGrid)) || $("#grid");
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
    `<span class="papb" title="En la papelera desde ${fecha(it.trash_at)}">${dias} día${dias === 1 ? "" : "s"} restantes</span>` +
    (it.video ? `<span class="videob">${ic("play")}<i>VÍDEO</i></span>` : "") +
    figB18Chip(it);   // B01: mismo criterio que la galería — marca visible también en papelera
  const tieneDims = (it.ancho > 0 && it.alto > 0);
  const ar = S.gridPerfecto ? "1/1" : (tieneDims ? `${it.ancho}/${it.alto}` : (it.video ? "16/9" : "4/3"));
  const arAuto = (tieneDims || S.gridPerfecto) ? "" : ` data-ar-auto="1"`;
  const esLarga = !it.video && tieneDims && (it.alto / it.ancho) >= 2.2;
  return `<figure class="ph${sel}${ms}${figB18Cls(it)}" data-id="${it.id}"${esLarga ? ` data-larga="1"` : ""} tabindex="0" role="button" aria-label="${esc(it.nombre)}">` +
    `<img ${attrsThumb(it.id)}${arAuto} alt="" style="aspect-ratio:${ar}">` +
    `<span class="cbx" title="Seleccionar">${ic("check")}</span>` +
    `<div class="ov"></div>${badges}${figB18BtnMostrar(it)}` +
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
  if (fmGrid) fmGrid.classList.toggle("perfecto", !!S.gridPerfecto);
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
    const nCols = numColumnas(W);
    const esPerf = S.gridPerfecto ? "1" : "0";
    if (sec.dataset.tCols === String(nCols) && sec.dataset.tPerfecto === esPerf) return;
    sec.dataset.tCols = String(nCols);
    sec.dataset.tPerfecto = esPerf;
    // Mover nodos <figure> existentes para evitar parpadeos y recarga de miniaturas
    const porId = new Map();
    bloquesViejos.forEach(b => {
      b.querySelectorAll("figure.ph[data-id]").forEach(f => porId.set(String(f.dataset.id), f));
    });
    const pie = body.querySelector(":scope > .tema-pie");
    if (nCols > 1 && porId.size === arr.length && typeof document.createElement === "function") {
      const colW = anchoColumna(W, nCols);
      const cols = Array.from({ length: nCols }, () => {
        const d = document.createElement("div");
        d.className = "mcol";
        return { h: 0, el: d };
      });
      const cuadrado = !!S.gridPerfecto;
      for (const it of arr) {
        let k = 0;
        for (let j = 1; j < nCols; j++) if (cols[j].h < cols[k].h) k = j;
        const fig = porId.get(String(it.id));
        if (fig) {
          fig.style.aspectRatio = cuadrado ? "1/1" : "";
          cols[k].el.appendChild(fig);
        }
        cols[k].h += colW * (cuadrado ? 1 : invAr(it)) + MCOL_GAP;
      }
      const cont = document.createElement("div");
      cont.className = "masonry-cols";
      for (let c = 0; c < nCols; c++) cont.appendChild(cols[c].el);
      bloquesViejos.forEach(b => b.remove());
      if (pie) body.insertBefore(cont, pie);
      else body.appendChild(cont);
      return;
    }
    bloquesViejos.forEach(b => { soltarThumbs(b); b.remove(); });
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
  const modoSem = !!(S.busquedaIA && S.filtros.q && String(S.filtros.q).trim());
  const enTematica = !modoSem && (S.filtros.orden === "tematica") && !S.filtros.categoria;
  const soloSinRev = !!(S.modoEtiquetar && !S.etqMostrarTodas);
  const filtrosSnap = Object.assign({}, S.filtros);
  /* F11/C4: aria-busy en el contenedor mientras carga (el shimmer por celda lo
     pone virtual_chunks.js y data-cargando por celda, MODULES; el shimmer visual
     lo pone css). */
  const secGaleria = $("#v-galeria");
  if (secGaleria && secGaleria.setAttribute) secGaleria.setAttribute("aria-busy", "true");
  let r = null;
  if (modoSem && API() && typeof API().buscar_semantica === "function") {
    if (temaObs) { temaObs.disconnect(); temaObs = null; }
    if (temaCargaObs) { temaCargaObs.disconnect(); temaCargaObs = null; }
    S.temasItemsPorClave = new Map();
    const rs = await api("buscar_semantica", filtrosSnap.q, Object.assign({}, filtrosSnap, {solo_sin_revisar: soloSinRev}), 120).catch(e => ({ok: false, mensaje: String((e && e.message) || e)}));
    if (!vigente()) return;
    if (!rs || rs.ok === false) {
      toast((rs && rs.mensaje) || "Búsqueda semántica no disponible.", "alert");
      r = { items: [], total: 0 };
    } else {
      r = { items: rs.items || [], total: Number(rs.total || (rs.items ? rs.items.length : 0)) };
    }
  } else if (enTematica && API() && typeof API().galeria_indice_tematicas === "function") {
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
    if (!r) {
      if (secGaleria && secGaleria.setAttribute) secGaleria.setAttribute("aria-busy", "false");
      $("#v-galeria").innerHTML = vacio("alert", "No se pudo listar");
      return;
    }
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
  const modoB18 = _modoBlur18Actual();
  const nB18Marcados = Number(((S.estado && S.estado.blur18_marcados) || 0));
  const b18Label = modoB18 === "ocultar" ? "Ocultar +18" : "Blur +18";
  const b18Cls = modoB18 === "ocultar" ? "b18-ocultar" : (modoB18 === "blur" ? "on" : "");
  const B18_MODOS = [
    ["apagado", "Mostrar todo"],
    ["blur", "Difuminar (+18)"],
    ["ocultar", "Ocultar (+18)"],
  ];
  const blur18Sel =
    `<span class="dd" id="ddGalBlur18">` +
    `<button id="btnGalBlur18" class="chip dd-btn ${b18Cls}" data-accion="dd-orden" aria-haspopup="listbox" aria-expanded="false" ` +
    `title="Control +18: mostrar todo, difuminar los archivos marcados o dejar de mostrarlos en toda la app">` +
    `${ic("eye")} ${b18Label} ${ic("chev")}</button>` +
    `<div id="menuGalBlur18" class="dd-menu" role="listbox" hidden>` +
    B18_MODOS.map(([v, t]) =>
      `<button class="dd-opt ${modoB18 === v ? "on" : ""}" data-accion="blur18-modo-sel" data-v="${v}" role="option" aria-selected="${modoB18 === v}">${esc(t)}${modoB18 === v ? ic("check") : ""}</button>`
    ).join("") +
    `</div></span>`;
  let cuerpoGaleria = "";
  const hayFiltroSimple = !!(S.filtros.q || S.filtros.categoria || S.filtros.etiqueta || S.filtros.favorito || S.filtros.video || S.filtros.imagen || S.filtros.album_id || S.filtros.persona_id);
  if (S.total === 0 && !(enTematica && (S.tematicasIndice || []).length)) {
    cuerpoGaleria = (hayFiltroSimple
      ? vacio("search", "Sin resultados", "Prueba con otros filtros o limpia la búsqueda.")
      : (S.blur18Ocultar && nB18Marcados > 0
        ? vacio("eye", "Todos tus archivos están ocultos (+18)",
            `Hay ${num(nB18Marcados)} archivo${nB18Marcados === 1 ? "" : "s"} marcados como +18 ocultos actualmente.`,
            `<div class="row-der" style="justify-content:center;gap:8px;flex-wrap:wrap">` +
            `<button class="btn pri" data-accion="blur18-modo-sel" data-v="blur">${ic("eye")} Cambiar a Difuminar (+18)</button>` +
            `<button class="btn" data-accion="blur18-modo-sel" data-v="apagado">Mostrar todo</button></div>`)
        : vacio("image", "Nada indexado todavía", "Indexa una carpeta para ver aquí tus fotos.",
            `<button class="btn" data-accion="ir-indexar">${ic("scan")} Indexar carpeta</button>`)));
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
      })).then(res => (res && Array.isArray(res.items) ? res.items : null))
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
  /* F10: la galería era la única vista SIN encabezado (las otras nueve lo
     tienen). Mismo patrón .greet, versión compacta, con el contador de la
     sidebar — #bibliotecaResumen/#bibliotecaPeso usan esta misma fuente
     (S.estado). El estilo .greet-compact lo pone css. */
  const eBib = S.estado || {};
  const nBib = (eBib.fotos || 0) + (eBib.videos || 0);
  let gsubBib = nBib ? `${num(nBib)} archivo${nBib === 1 ? "" : "s"} en tu biblioteca` : "Tu biblioteca aún está vacía";
  if (eBib.bytes_total != null && Number(eBib.bytes_total) >= 0) {
    const bBib = Number(eBib.bytes_total);
    const gbBib = bBib / (1024 * 1024 * 1024);
    if (gbBib >= 0.05) gsubBib += ` · ${gbBib.toLocaleString("es-ES", { minimumFractionDigits: 1, maximumFractionDigits: 2 })} GB`;
  }
  const filtroActivo = !!(S.filtros.q || S.filtros.categoria || S.filtros.etiqueta || S.filtros.favorito
    || S.filtros.video || S.filtros.imagen || S.filtros.album_id || S.filtros.persona_id || S.ctxNombre || S.modoEtiquetar);
  if (filtroActivo && nBib && S.total !== nBib) gsubBib += ` · mostrando ${num(S.total)}`;
  if (S.blur18Ocultar && nB18Marcados > 0) {
    gsubBib += ` · ${num(nB18Marcados)} oculto${nB18Marcados === 1 ? "" : "s"} (+18)`;
  }
  const encabezadoGaleria =
    `<div class="greet greet-compact"><div class="gtext"><h1>Galería</h1><p class="gsub">${gsubBib}</p></div></div>`;
  $("#v-galeria").innerHTML =
    encabezadoGaleria +
    pickBanner +
    etqBanner +
    `<div class="filtros">` +
    `<button class="chip ${S.filtros.favorito ? "on" : ""}" data-accion="fil-fav">${ic("heart")} Favoritas</button>` +
    `<button class="chip ${S.filtros.video ? "on" : ""}" data-accion="fil-video">${ic("film")} Vídeos</button>` +
    `<button class="chip ${S.filtros.imagen ? "on" : ""}" data-accion="fil-imagen">${ic("image")} Imágenes</button>` +
    chipCtx + ordenSel + blur18Sel +
    /* F10: separador entre los controles de FILTRO y los de VISTA/selección;
       F32: los dos chips de modo llevan aria-pressed (el CSS los unifica al
       componente chip — Álbumes los espeja desde MODULES). */
    `<span class="gt-sep" aria-hidden="true"></span>` +
    `<button class="chip ${S.modoSel ? "on" : ""}" data-accion="modo-sel" aria-pressed="${S.modoSel ? "true" : "false"}" title="Modo selección — marca varias fotos a la vez">${ic("check")} Seleccionar</button>` +
    `<button class="chip ${S.modoEtiquetar ? "on" : ""}" data-accion="modo-etiquetar" aria-pressed="${S.modoEtiquetar ? "true" : "false"}" title="Etiqueta temáticas o personas y confirma archivos; los ya revisados se ocultan hasta que desactives el modo">${ic("sparkles")} Etiquetar</button>` +
    `<button class="chip" data-accion="ir-indexar" title="Añadir carpeta o disco duro (paso 1)">${ic("upload")} Añadir carpeta</button>` +
    `</div>` +
    /* N4: «Analizar con IA» se muda a la fila de tamaños (en la fila de
       filtros quedaba huérfana en fila 2 a 1084–1360 px); viaja como
       extraIzq y `.galeria-tam > .chip{margin-right:auto}` la ancla a la
       izquierda. Con la galería vacía lo cubre «Indexar carpeta» de vacio(). */
    (S.total > 0 ? sliderTamHtml("Tamaño de las miniaturas", true, `<button class="chip" data-accion="ir-indexar" title="Indexar o analizar con IA local (paso 2)">${ic("sparkles")} Analizar con IA</button>`) : "") +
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
  if (secGaleria && secGaleria.setAttribute) secGaleria.setAttribute("aria-busy", "false");
}

async function cargarMas() {
  if (S.vista !== "galeria" || !galeriaLista || paginaGaleria || S.items.length >= S.total) return;
  const solicitud = {};
  const turno = turnoVista, offset = S.items.length;
  paginaGaleria = solicitud;
  /* F11/C4: la carga incremental también marca aria-busy en el contenedor */
  const secCargando = $("#v-galeria");
  if (secCargando && secCargando.setAttribute) secCargando.setAttribute("aria-busy", "true");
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
    const secLibre = $("#v-galeria");
    if (secLibre && secLibre.setAttribute) secLibre.setAttribute("aria-busy", "false");
  }
}

/* ============================ VISTA: CARPETAS ===============================
   Implementada en el módulo dedicado `web/js/gestor_archivos.js` (Rust). */
async function renderCarpetas(vigente = () => S.vista === "carpetas") {
  if (typeof renderGestorArchivos === "function") {
    return renderGestorArchivos(vigente);
  }
}

/* ============================ VISTAS SECUNDARIAS ===========================
   Álbumes, Duplicados, Papelera e Informe en `web/js/vistas_secundarias.js`. */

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
  ["hyperglass", "HyperGlass", "Cristal óptico GPU en vivo, refracción real y lentes claras."],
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
      `<div class="how-row">${ic("copy")}<span><b title="Huella SHA-256: dos archivos con la misma huella son idénticos byte a byte">Exactos</b>: archivos idénticos byte a byte. El botón «Papelera solo exactos» solo toca estos.</span></div>` +
      `<div class="how-row">${ic("sparkles")}<span><b title="Similitud visual con DINOv2 y huella perceptual phash">Similares</b>: candidatos parecidos que revisas tú; nunca entran en el borrado masivo.</span></div>` +
      `<div class="how-row">${ic("check")}<span><b>Tú eliges cuál conservar</b>: pulsa «Conservar esta» en cualquier foto o vídeo del grupo (o desde el visor) para fijar la copia protegida antes de papelar el resto.</span></div>` +
      `<div class="how-row">${ic("trash")}<span>Papelar = sale del catálogo, recuperable 30 días. El disco no se toca.</span></div></div>`;
  } else if (v === "indexar") {
    cr.innerHTML =
      `<div class="card glass"><h3>Qué hace el indexado</h3>` +
      `<div class="how-row">${ic("scan")}<span><b>Escaneo</b> de la carpeta (imágenes y vídeos).</span></div>` +
      `<div class="how-row">${ic("eye")}<span><b>Calidad</b>: desenfoque, exposición, resolución.</span></div>` +
      `<div class="how-row">${ic("sparkles")}<span><b title="Clasificación semántica con el modelo SigLIP 2">Clasificación</b> por temática + etiquetas automáticas (si hay pesos).</span></div>` +
      `<div class="how-row">${ic("user")}<span><b title="Detección y agrupación de rostros con el modelo buffalo_l">Rostros</b>: detección y agrupación (si hay pesos).</span></div>` +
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
    cr.innerHTML = `<div class="card glass"><h3>Saturn</h3><p class="mu">Organización local de fotos con IA. Tus archivos son tuyos: la app nunca los mueve ni los borra sin que tú lo digas.</p></div>`;
  }
  decorarPanelDerecho(cr);
}

/* ============================ VISOR Y REPRODUCTOR ==========================
   Visor GAL-4, reproductor de vídeo y rostros en `web/js/visor.js`. */

function dbg(msg) {
  try {
    const a = window.pywebview && window.pywebview.api;
    if (a && typeof a.registro_debug === "function") {
      const p = a.registro_debug(String(msg));
      if (p && p.catch) p.catch(() => {});
    }
  } catch (_) {}
}
function toggleSel(id) {
  if (S.sel.has(id)) S.sel.delete(id); else S.sel.add(id);
  if (S.sel.size === 0 && S.modoSel && !S.mej.pickMode) {
    S.modoSel = false;
    $$(".ph").forEach(f => f.classList && f.classList.remove("modo-sel"));
  }
  dbg("toggleSel id=" + id + " count=" + S.sel.size + " modoSel=" + S.modoSel);
  pintaSel(id);
}
function idsSel() { return Array.from(S.sel); }
function pintaSel(idCambiado = null) {
  if (idCambiado != null) {
    const f = document.querySelector(`.ph[data-id="${idCambiado}"]`);
    if (f && f.classList) f.classList.toggle("sel", S.sel.has(Number(idCambiado)));
  } else {
    $$(".ph").forEach(f => {
      if (!f.classList) return;
      f.classList.toggle("sel", S.sel.has(Number(f.dataset.id)));
      f.classList.toggle("modo-sel", !!S.modoSel);
    });
  }
  $$('[data-accion="modo-sel"]').forEach(b => {
    if (b.classList) b.classList.toggle("on", !!S.modoSel);
    if (typeof b.setAttribute === "function") b.setAttribute("aria-pressed", S.modoSel ? "true" : "false");
  });
  if (!S.mej.pickMode) {
    const pickBanner = $("#v-galeria .mej-pick-banner");
    if (pickBanner && typeof pickBanner.remove === "function") pickBanner.remove();
  }
  const bar = $("#selbar");
  const vistaConSel = S.vista === "galeria"
    || (S.vista === "albumes" && !!S.alb.abierto)
    || (S.vista === "personas" && !!S.pers.abierta);
  if (bar) bar.hidden = !(S.sel.size > 0 && vistaConSel);
  const barPap = $("#selbarPap");
  if (barPap) {
    barPap.hidden = !(S.vista === "papelera" && S.sel.size > 0);
    const np = $("#selNPap");
    if (np) np.textContent = String(S.sel.size);
    const pp = $("#selPalPap");
    if (pp) pp.textContent = S.sel.size === 1 ? "seleccionado" : "seleccionados";
  }
  const elSelN = $("#selN");
  if (elSelN) elSelN.textContent = String(S.sel.size);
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
  /* B01 (§8.2): «Blur +18» ofrece QUITAR solo si TODA la selección está marcada;
     el estado viaja en aria-pressed y el texto del botón cambia según corresponda. */
  const btnB18 = $("#btnSelBlur18");
  if (btnB18) {
    let conocidos = 0, todosMarcados = true;
    for (const idS of S.sel) {
      const itS = (S.itemsPorId && S.itemsPorId.get) ? S.itemsPorId.get(idS) : null;
      if (itS) { conocidos++; if (!itS.blur18) todosMarcados = false; }
    }
    const quitarB18 = conocidos > 0 && todosMarcados;
    if (typeof btnB18.setAttribute === "function") {
      btnB18.setAttribute("aria-pressed", quitarB18 ? "true" : "false");
    }
    const tB18 = $("#selBlurTxt");
    if (tB18) tB18.textContent = quitarB18 ? "Quitar blur" : "Blur +18";
  }
  const enPersonaAbierta = S.vista === "personas" && !!S.pers.abierta;
  const btnCamP = $("#btnSelCambiarPersona");
  if (btnCamP) btnCamP.hidden = !enPersonaAbierta;
  const btnNoP = $("#btnSelNoPertenece");
  if (btnNoP) btnNoP.hidden = !enPersonaAbierta;
  const btnCaraRech = $("#btnSelCaraRechazar");
  if (btnCaraRech) btnCaraRech.hidden = enPersonaAbierta;
  const txtAsigP = $("#selAsigPersTxt");
  if (txtAsigP) txtAsigP.textContent = enPersonaAbierta ? "Añadir otra persona…" : "Asignar a persona…";
  const txtNoP = $("#selNoPertTxt");
  if (txtNoP && enPersonaAbierta) {
    const nomP = (S.pers.abierta && S.pers.abierta.nombre) ? String(S.pers.abierta.nombre) : "esta persona";
    const corto = nomP.length > 22 ? `${nomP.slice(0, 21)}…` : nomP;
    txtNoP.textContent = `Quitar de «${corto}»`;
  } else if (txtNoP) {
    txtNoP.textContent = "Quitar de esta persona";
  }
  const btnAlbQuit = $("#btnAlbQuitarSel");
  if (btnAlbQuit) {
    btnAlbQuit.hidden = !(S.vista === "albumes" && S.alb.abierto && S.sel.size > 0);
    if (!btnAlbQuit.hidden) {
      btnAlbQuit.innerHTML = `${ic("minus")} Quitar del álbum (${num(S.sel.size)})`;
    }
  }
  /* F33: la opción «Quitar del álbum» del menú ▾ promovido solo tiene sentido
     con un álbum abierto (mismo criterio que el chip #btnAlbQuitarSel) */
  const optAlbQuit = $("#optAlbQuitarSel");
  if (optAlbQuit) optAlbQuit.hidden = !(S.vista === "albumes" && !!S.alb.abierto);
  const btnMejPick = $("#btnMejPickOk");
  if (btnMejPick) {
    btnMejPick.disabled = S.sel.size === 0;
    btnMejPick.innerHTML = `${ic("check")} Cargar en Mejorar IA (${num(S.sel.size)})`;
  }
  /* al vaciarse la selección la barra se oculta: el menú «Más» cae con ella */
  if (!bar || bar.hidden) cierraMenuSel(false);
  if (window.SaturnMobile && typeof window.SaturnMobile.sincronizar === "function") {
    window.SaturnMobile.sincronizar();
  }
}

/* ---- menús de la barra de selección (F33: Persona/Álbum/Temática/Más) ------
   Persona, Álbum y Temática se PROMOVIERON a primer nivel, cada uno con su
   propio menú .dd (patrón del histórico #selMenu: .dd > button.mini + .dd-menu
   con .dd-opt); «Más» conserva lo ocasional (mover/sacar de carpeta). Los
   cuatro comparten esta infraestructura —reutiliza el patrón .dd/.dd-menu del
   dropdown de orden, el clic fuera ya lo cierra la delegación global— y lo que
   un menú necesita: aria-expanded, Escape con devolución del foco al disparador
   y flechas entre las opciones (las ocultas, como «Quitar del álbum» sin
   álbum abierto, se saltan). Abrir un menú cierra a los demás de la barra.
   Las opciones conservan sus data-accion originales: manejarAccion no cambia
   de semántica. */
const MENUS_SELBAR = ["selMenu", "selMenuPersona", "selMenuAlbum", "selMenuTematica"];
function _menuSelbarDe(btn) {
  if (!btn) return $("#selMenu");
  const ctrl = btn.getAttribute && btn.getAttribute("aria-controls");
  if (ctrl) { const m = $("#" + ctrl); if (m) return m; }
  return (btn.parentElement && btn.parentElement.querySelector(".dd-menu")) || $("#selMenu");
}
function _disparadorMenu(m) {
  if (!m) return null;
  if (m.parentElement) {
    const d = m.parentElement.querySelector("[aria-expanded]");
    if (d) return d;
  }
  if (m.id === "selMenu" || m === $("#selMenu")) return $("#btnSelMas");
  if (m.id === "selMenuPersona" || m === $("#selMenuPersona")) return $("#btnSelMenuPersona");
  if (m.id === "selMenuAlbum" || m === $("#selMenuAlbum")) return $("#btnSelMenuAlbum");
  if (m.id === "selMenuTematica" || m === $("#selMenuTematica")) return $("#btnSelMenuTematica");
  return null;
}
function _menuSelAbiertoEl() {
  for (const id of MENUS_SELBAR) {
    const m = $("#" + id);
    if (m && !m.hidden) return m;
  }
  return null;
}
function menuSelAbierto() { return !!_menuSelAbiertoEl(); }
function abreMenuSel(btn) {
  const m = _menuSelbarDe(btn);
  if (!m) return;
  /* nunca dos menús de la barra a la vez */
  for (const id of MENUS_SELBAR) {
    if (id === m.id) continue;
    const otro = $("#" + id);
    if (otro && !otro.hidden) {
      otro.hidden = true;
      const ot = _disparadorMenu(otro);
      if (ot) ot.setAttribute("aria-expanded", "false");
    }
  }
  m.hidden = false;
  const t = _disparadorMenu(m);
  if (t) t.setAttribute("aria-expanded", "true");
  const primero = $$(".dd-opt", m).find(b => !b.hidden);
  if (primero && primero.focus) primero.focus();
}
function cierraMenuSel(devolverFoco) {
  const m = _menuSelAbiertoEl();
  if (!m) return;
  m.hidden = true;
  const t = _disparadorMenu(m);
  if (t) { t.setAttribute("aria-expanded", "false"); if (devolverFoco && t.focus) t.focus(); }
}
function moverFocoMenuSel(tecla) {
  const m = _menuSelAbiertoEl();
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
/* Disparador genérico: «Más» (histórico) y los promovidos Persona/Álbum/
   Temática comparten el comportamiento abrir/cerrar. */
function _toggleMenuSelbar(btn) {
  const m = _menuSelbarDe(btn);
  if (!m) return;
  if (!m.hidden) cierraMenuSel(false);
  else abreMenuSel(btn);
}

/* ---- chip de alcance de la búsqueda (F23/C7) --------------------------------
   «Global» siempre que la consulta viaje a la galería; «Personas» cuando #q
   filtra en local vía el hook window.filtroPersonasLocal(q) que define
   personas.js (si el hook aún no existe, se mantiene el alcance global con su
   etiqueta). El placeholder acompaña al alcance; la búsqueda IA (que fija el
   suyo al alternarla) no se pisa desde aquí. */
function pintaAlcanceBuscar() {
  const chip = $("#alcanceBuscar");
  const inp = $("#q");
  const local = S.vista === "personas" && typeof window.filtroPersonasLocal === "function";
  if (chip) {
    chip.textContent = local ? "Personas" : "Global";
    chip.title = local
      ? "La búsqueda filtra las personas de esta vista (no salta a la galería)"
      : "Búsqueda global en toda la biblioteca (nombre, temática, persona)";
  }
  if (inp && !S.busquedaIA) {
    inp.placeholder = local ? "Buscar personas…" : "Buscar por nombre, temática, persona…";
  }
}

/* ---- atajos de teclado (F28): overlay «?» ----------------------------------
   Reutiliza el patrón .scrim/.dlg de los diálogos: la cascada de Escape, la
   trampa de foco Tab y el clic fuera ya lo gestionan. Se abre con «?» (fuera
   de campos de texto) y con el botón discreto de la barra de título. La lista
   es la REAL de los handlers de teclado (visor, selección, historial), no una
   lista teórica. El estilo .atajos-grid/.atajo-fila lo pone css. */
function abrirDlgAtajos() {
  const scr = $("#scrim");
  if (!scr || !scr.classList) return;
  if (scr.classList.contains("on") && $("#dlgAtajos")) { cerrarDialogo(); return; }
  _focoPrevioDlg = document.activeElement || null;
  const kb = (t, title) => `<kbd class="kbd" title="${esc(title || t)}">${esc(t)}</kbd>`;
  const fila = (teclas, desc) => `<div class="atajo-fila"><span class="atajo-teclas">${teclas}</span><span class="atajo-desc">${desc}</span></div>`;
  scr.innerHTML =
    `<div class="dialog" id="dlgAtajos" role="dialog" aria-modal="true" aria-label="Atajos de teclado">` +
    `<div class="d-head"><div class="d-ic">${ic("keyboard")}</div>` +
    `<div><h3>Atajos de teclado</h3><p>Lo que ya funciona en la app — estas teclas no estaban escritas en ningún sitio.</p></div></div>` +
    `<div class="atajos-grid">` +
    `<div class="atajo-grp"><b>Global</b>` +
    fila(kb("Ctrl", "Ctrl") + "+" + kb("K", "K"), "Enfocar la búsqueda") +
    fila(kb("Ctrl", "Ctrl") + "+" + kb("Z", "Z"), "Deshacer la última acción") +
    fila(kb("?", "Interrogación"), "Abrir o cerrar esta ayuda") +
    fila(kb("Esc", "Escape"), "Cerrar lo activo: diálogo, visor, menú «Más» o selección") +
    fila(kb("Alt", "Alt") + "+" + kb("←", "Flecha izquierda") + " / " + kb("→", "Flecha derecha"), "Historial: atrás y adelante") +
    fila(kb("Supr", "Suprimir"), "La selección a la papelera (recuperable 30 días)") +
    `</div>` +
    `<div class="atajo-grp"><b>Visor · vídeo</b>` +
    fila(kb("Espacio", "Espacio") + " / " + kb("K", "K"), "Reproducir o pausar") +
    fila(kb("J", "J") + " / " + kb("L", "L"), "Retroceder o avanzar 5 segundos") +
    fila(kb("M", "M"), "Silenciar o activar el sonido") +
    fila(kb("F", "F"), "Pantalla completa") +
    fila(kb("←", "Flecha izquierda") + " / " + kb("→", "Flecha derecha"), "Foto anterior o siguiente (en Duplicados, el grupo)") +
    `</div>` +
    `<div class="atajo-grp"><b>Selección y tarjetas</b>` +
    fila(kb("Shift", "Mayús") + "+" + kb("clic", "clic"), "Rango de selección (en Carpetas)") +
    fila(kb("Enter", "Enter") + " / " + kb("Espacio", "Espacio"), "Activar la tarjeta enfocada") +
    `</div>` +
    `</div>` +
    `<div class="row"><button class="btn ghost" id="dlgCancel">Cerrar</button></div>` +
    `</div>`;
  scr.classList.add("on");
  const bx = $("#dlgCancel");
  if (bx && typeof bx.onclick !== "function") bx.onclick = () => cerrarDialogo();
  if (bx && typeof bx.focus === "function") bx.focus();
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
  const palPers = $("#selPalPers");
  if (palPers) palPers.textContent = S.persSel.size === 1 ? "persona" : "personas";
  const fusTxt = $("#selPersFusTxt");
  if (fusTxt) fusTxt.textContent = S.persSel.size >= 2 ? `Fusionar (${S.persSel.size})` : "Fusionar con…";
  const btnPersB18 = $("#btnSelPersBlur18");
  if (btnPersB18) {
    const lista = Array.isArray(S.pers.listaCache) ? S.pers.listaCache : [];
    const porId = new Map(lista.map(p => [Number(p.id), p]));
    let conocidos = 0, todosMarcados = true;
    for (const pid of S.persSel) {
      const p = porId.get(Number(pid));
      if (p) { conocidos++; if (!p.blur18) todosMarcados = false; }
    }
    const quitarB18 = conocidos > 0 && todosMarcados;
    if (typeof btnPersB18.setAttribute === "function") {
      btnPersB18.setAttribute("aria-pressed", quitarB18 ? "true" : "false");
    }
    const txtB18 = $("#selPersBlurTxt");
    if (txtB18) txtB18.textContent = quitarB18 ? "Quitar blur" : "Blur +18";
  }
  if (window.SaturnMobile && typeof window.SaturnMobile.sincronizar === "function") {
    window.SaturnMobile.sincronizar();
  }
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
  if (window.SaturnMobile && typeof window.SaturnMobile.sincronizar === "function") {
    window.SaturnMobile.sincronizar();
  }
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

async function _obtenerPersonasLista() {
  const sucia = !!(S.vistasSucias && S.vistasSucias.has("personas"));
  if (!sucia && Array.isArray(S.pers && S.pers.listaCache) && S.pers.listaCache.length > 0) {
    return S.pers.listaCache;
  }
  const lista = await safe("personas_lista") || [];
  if (S.pers) S.pers.listaCache = lista;
  return lista;
}

async function accionCaraAsignar(idsOverride = null) {
  const ids = (idsOverride || idsSel()).map(Number).filter(Boolean);
  if (!ids.length) return;
  const personas = await _obtenerPersonasLista();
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
  const personas = await _obtenerPersonasLista();
  const opciones = personas.map(p => ({id: p.id, label: p.nombre, sub: `${p.n} rostros`}));
  const sel = await dlgPersonasExclusivas({
    titulo: "Indicar personas exactas",
    texto: `<b>${ids.length} archivo${ids.length === 1 ? "" : "s"}</b> seleccionado${ids.length === 1 ? "" : "s"}. Elige <b>la persona o grupo exacto</b> que aparece; cualquier otra persona o falso positivo en estos archivos se quitará. Puedes deshacerlo con Ctrl+Z.`,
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
  const personas = (await _obtenerPersonasLista()).filter(p => Number(p.id) !== pidOrig);
  const opciones = personas.map(p => ({id: p.id, label: p.nombre, sub: `${p.n} rostros`}));
  const op = await dlgLista({
    titulo: `Cambiar de «${origenNombre || `Persona ${pidOrig}`}» a…`,
    texto: `<b>${lista.length} archivo${lista.length === 1 ? "" : "s"}</b> seleccionado${lista.length === 1 ? "" : "s"}. Se moverá el rostro asignado a la persona que elijas (o escribe un nombre nuevo). Puedes deshacerlo con Ctrl+Z.`,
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
    const pidAct = S.pers.abierta.id;
    const nomAct = S.pers.abierta.nombre;
    const r = await safe("caras_rechazar", ids, pidAct);
    if (r !== null) {
      for (const fid of ids) _visorCacheLimpiar(fid);
      marcarOtrasVistasSucias(["personas"]);
      toast(r.mensaje || `Quitados ${ids.length} archivo(s) de «${nomAct}» · Ctrl+Z para deshacer.`);
      S.sel.clear();
      const salioVista = await _aplicarPersonasEliminadasUI(r.personas_eliminadas || [], [pidAct]);
      if (!salioVista) quitarItemsEnSitio(ids);
      await refrescar();
      if (!r.directo) arrancarPoll();
      return;
    }
    S.sel.clear(); pintaSel();
    return;
  }
  const personas = await _obtenerPersonasLista();
  if (!personas.length) { toast("No hay personas a las que quitar estos archivos.", "alert"); return; }
  const op = await dlgLista({
    titulo: "Quitar de una persona",
    texto: `Los <b>${ids.length} archivo${ids.length === 1 ? "" : "s"}</b> seleccionados dejarán de pertenecer a la persona que elijas (las demás personas de la foto se conservan). Puedes deshacerlo con Ctrl+Z.`,
    buscar: true,
    opciones: personas.map(p => ({id: p.id, label: p.nombre, sub: `${p.n} rostros`})),
  });
  if (!op) return;
  const r = await safe("caras_rechazar", ids, op.id);
  if (r !== null) {
    for (const fid of ids) _visorCacheLimpiar(fid);
    marcarOtrasVistasSucias(["personas"]);
    await _aplicarPersonasEliminadasUI(r.personas_eliminadas || [], [op.id]);
    if (r.directo) toast(r.mensaje || `Quitados de «${op.label}» · Ctrl+Z para deshacer.`);
    else { toast("Actualizando rostros…"); arrancarPoll(); }
    await refrescar();
  }
  S.sel.clear(); pintaSel();
}

async function accionNoEsPersona(idsOverride = null, desdeVisor = false) {
  const ids = (idsOverride || idsSel()).map(Number).filter(Boolean);
  if (!ids.length) return false;
  const r = await safe("caras_no_son_personas", ids);
  if (!r || r.ok === false) return false;
  for (const fid of ids) _visorCacheLimpiar(fid);
  marcarOtrasVistasSucias(["personas"]);
  const afectadas = r.personas_afectadas || [];
  const elim = r.personas_eliminadas || [];
  const salioVista = await _aplicarPersonasEliminadasUI(elim, afectadas);
  const enPersonaAbierta = !salioVista && S.vista === "personas" && !!S.pers.abierta;
  const enEtiquetar = S.vista === "galeria" && S.modoEtiquetar && !S.etqMostrarTodas;
  if (!desdeVisor && !idsOverride) S.sel.clear();
  if (enPersonaAbierta || enEtiquetar) {
    quitarItemsEnSitio(ids);
    if (desdeVisor && S.visorId && ids.includes(Number(S.visorId))) cerrarVisor();
  } else if (!desdeVisor && !idsOverride && !salioVista) {
    pintaSel();
  }
  toast(r.mensaje || "Marcado como «no es una persona» · Ctrl+Z para deshacer.", "ok");
  await refrescar();
  if (!salioVista && desdeVisor && S.visorId && ids.includes(Number(S.visorId)) && !enPersonaAbierta) {
    await abrirVisor(S.visorId, S.navIds, S.dupGrupoId, true);
  }
  return true;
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
    toast(`${r.n} archivo(s) movidos a «${r.nombre}» · Ctrl+Z para deshacer.`);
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
// E08: sondea `papelera_estado_vaciado` mientras el vaciado en segundo plano está activo.
// Devuelve el resultado final (o null si no se pudo seguir); quien llama enseña el toast.
async function _esperarPapeleraBg(limiteMs = 20 * 60 * 1000) {
  const apiObj = API();
  if (!apiObj || typeof apiObj.papelera_estado_vaciado !== "function") return null;
  const t0 = Date.now();
  for (;;) {
    let est = null;
    try { est = await apiObj.papelera_estado_vaciado(); } catch (_) { return null; }
    if (!est || !est.activa) return (est && est.ultimo_resultado) || null;
    if (Date.now() - t0 > limiteMs) return null;
    await new Promise((res) => setTimeout(res, 700));
  }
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
  // E07: sin total conocido, barra indeterminada animada — nunca un «4 %» falso.
  const indeterminada = !!t.activa && !(t.total > 0);
  const pct = t.total > 0 ? Math.round(100 * t.hecho / t.total) : 100;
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
  const progEl = $("#prog");
  if (progEl && progEl.classList) {   // defensivo: harnesses mínimos pueden fakear #prog sin classList
    progEl.classList.toggle("indeterminada", indeterminada);
    progEl.setAttribute("aria-busy", indeterminada ? "true" : "false");
  }
  const pctEl = $("#progPct");
  if (pctEl) pctEl.textContent = indeterminada ? "" : `${pct}%`;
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
      else if (t.tipo === "anadir_carpeta") {
        const prefC = r.carpetas > 1 ? `${num(r.carpetas)} carpetas/discos · ` : "";
        toast(`${prefC}Añadidos: ${num(r.registrados)} · Ya estaban: ${num(r.existentes)}${r.errores ? ` · ${num(r.errores)} errores` : ""}. Visibles en la galería; el análisis lo inicias cuando quieras.`);
      }
      else if (r.total != null) toast(`Indexado: ${r.organizadas} organizadas · ${r.revision} en revisión · ${r.grupos} grupos de duplicados${r.errores ? ` · ${r.errores} errores` : ""}.`);
      else if (r.cambios != null) toast(`Corrección aplicada a ${r.cambios} elemento(s) · Ctrl+Z para deshacer.`);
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

let _deshaciendo = false;
async function ejecutarDeshacer() {
  if (_deshaciendo) return;
  _deshaciendo = true;
  try {
    const r = await safe("deshacer");
    if (r) {
      const midEl = $("#mid");
      const yPrev = midEl ? midEl.scrollTop : 0;
      _visorCacheLimpiar();
      marcarOtrasVistasSucias();
      if (S.vistasSucias) S.vistasSucias.add(S.vista);
      toast(r.mensaje);
      await refrescar();
      await renderVista(S.vista, false);
      if (midEl) midEl.scrollTop = yPrev;
      const visorEl = $("#visor");
      if (visorEl && visorEl.classList && visorEl.classList.contains("on") && S.visorId) {
        await abrirVisor(S.visorId, S.navIds, S.dupGrupoId, true);
      }
    }
  } finally {
    _deshaciendo = false;
  }
}

async function refrescar() {
  const rightOculto = !!(document.body && document.body.classList && document.body.classList.contains("right-colapsada"));
  const [est, fac] = await Promise.all([
    safe("estado"),
    rightOculto ? Promise.resolve(null) : safe("facetas"),
  ]);
  S.estado = est;
  S.thumbsBase = (S.estado && S.estado.thumbs_base) || "";
  pintaNav();
  S.facetas = rightOculto ? null : fac;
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
      sincronizarLensHyperGlass(false);
      setTimeout(() => {
        sincronizarLensHyperGlass(false);
        if (S.vista === "galeria") refluirGaleria();
        if (S.vista === "carpetas") refluirCarpetas();
        if (S.vista === "albumes") refluirAlbum();
        if (S.vista === "personas") refluirPersona();
        if (S.vista === "papelera") refluirPapelera();
      }, 250);
      return;
    }
    case "colapsar-right": {
      const on = document.body.classList.toggle("right-colapsada");
      try { window.localStorage.setItem("visionai_right_colapsada", on ? "1" : "0"); } catch (_) {}
      sincronizarBtnRight();
      if (!on && !S.facetas) {
        safe("facetas").then(f => {
          if (f) {
            S.facetas = f;
            if (S.vista === "galeria") renderRight();
          }
        }).catch(() => {});
      }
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
        texto: `Las <b>${num(rutas.length)} carpeta${rutas.length === 1 ? "" : "s"}</b> elegidas dejarán de leerse en Saturn, saldrán del catálogo y se omitirán al sincronizar. <b>Tus archivos en el disco NO se borran ni modifican.</b>${muestra}`,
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
    /* indexar / añadir carpetas y discos (1 o múltiples) */
    case "indexar-explorar": {
      const r = await safe("elegir_carpeta");
      if (r && r.ruta) {
        S.carpeta = r.ruta;
        const i = $("#inpCarpeta");
        if ($("#colaCarpetasWrap")) {
          const agreg = _agregarRutasCola([r.ruta]);
          if (i) i.value = "";
          if (!agreg) toast("Esa carpeta ya estaba en la lista.");
        } else if (i) {
          i.value = r.ruta;
        }
      }
      return;
    }
    case "carpeta-cola-add": {
      const i = $("#inpCarpeta");
      const rutas = _parsearRutasEntrada(i ? i.value : "");
      if (!rutas.length) { toast("Escribe o examina una carpeta o disco primero.", "alert"); return; }
      const n = _agregarRutasCola(rutas);
      S.carpeta = rutas[rutas.length - 1];
      if (i) { i.value = ""; if (i.focus) i.focus(); }
      _pintaColaCarpetas();
      if (!n) toast("Esas rutas ya estaban en la lista.");
      return;
    }
    case "carpeta-cola-quitar": {
      _quitarRutaCola(btn.dataset.r || "");
      return;
    }
    case "carpeta-cola-limpiar": {
      S.carpetasCola = [];
      _pintaColaCarpetas();
      return;
    }
    case "carpeta-unidad-toggle": {
      const ruta = (btn.dataset.r || "").trim();
      if (ruta) _toggleRutaCola(ruta);
      return;
    }
    case "unidades-refrescar": {
      const ur = await safe("listar_unidades");
      if (ur && Array.isArray(ur.unidades)) {
        S.unidades = ur.unidades;
        const w = $("#discosDetectadosWrap");
        if (w) w.outerHTML = _htmlDiscosDetectados();
        _pintaColaCarpetas();
      }
      return;
    }
    case "indexar-iniciar": {
      const rutas = _rutasActivasIndexar();
      const exp = !!($("#chkExport") || {}).checked;
      if (!rutas.length) { toast("Elige primero una carpeta o disco.", "alert"); return; }
      const payload = rutas.length === 1 ? rutas[0] : rutas;
      const r = await safe("indexar", payload, "", exp, "todas");
      if (r) {
        S.carpetasCola = [];
        const i = $("#inpCarpeta"); if (i) i.value = "";
        _pintaColaCarpetas();
        arrancarPoll();
        toast(rutas.length > 1 ? `Indexado iniciado para ${num(rutas.length)} carpetas/discos.` : "Indexado iniciado.");
      }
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
      const rutas = _rutasActivasIndexar();
      if (!rutas.length) { toast("Elige primero una carpeta o disco.", "alert"); return; }
      const payload = rutas.length === 1 ? rutas[0] : rutas;
      const r = await safe("anadir_carpeta", payload);
      if (r) {
        S.carpetasCola = [];
        const i = $("#inpCarpeta"); if (i) i.value = "";
        _pintaColaCarpetas();
        arrancarPoll();
        toast(rutas.length > 1
          ? `Añadiendo ${num(rutas.length)} carpetas/discos sin análisis…`
          : "Añadiendo carpeta sin análisis…");
      }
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
      if (qT) { clearTimeout(qT); qT = null; }
      if (window.SaturnMobile && typeof window.SaturnMobile.cancelarBusquedaPendiente === "function") {
        window.SaturnMobile.cancelarBusquedaPendiente();
      }
      S.filtros.video = false; S.filtros.imagen = false; S.filtros.favorito = false;
      S.filtros.categoria = null; S.filtros.q = "";
      if ($("#q")) $("#q").value = "";
      return renderVista();
    }
    case "busqueda-ia-toggle": {
      S.busquedaIA = !S.busquedaIA;
      const bIa = $("#btnBusquedaIA");
      if (bIa) {
        if (bIa.classList) bIa.classList.toggle("on", !!S.busquedaIA);
        if (typeof bIa.setAttribute === "function") bIa.setAttribute("aria-pressed", S.busquedaIA ? "true" : "false");
      }
      const qInp = $("#q");
      if (qInp) {
        qInp.placeholder = S.busquedaIA
          ? "Describe lo que buscas con IA local (ej. playa al atardecer, perro)…"
          : "Buscar por nombre, temática, persona…";
      }
      if (S.filtros.q) {
        if (S.vista !== "galeria") return go("galeria", S.filtros, null);
        return renderVista();
      }
      toast(S.busquedaIA ? "Búsqueda semántica con IA local activada." : "Búsqueda rápida por texto activada.");
      return;
    }
    case "fil-limpiar-ctx":
      if (qT) { clearTimeout(qT); qT = null; }
      if (window.SaturnMobile && typeof window.SaturnMobile.cancelarBusquedaPendiente === "function") {
        window.SaturnMobile.cancelarBusquedaPendiente();
      }
      S.filtros.etiqueta = null; S.filtros.album_id = null;
      S.filtros.persona_id = null; S.filtros.categoria = null;
      S.ctxNombre = null; return go("galeria", S.filtros, null);
    /* F32: el chip .on también sincroniza aria-pressed (el estado queda en el
       árbol de accesibilidad, no solo en la clase) */
    case "modo-sel": {
      S.modoSel = !S.modoSel;
      $$('.ph').forEach(f => f.classList.toggle("modo-sel", S.modoSel));
      btn.classList.toggle("on", S.modoSel);
      if (btn.setAttribute) btn.setAttribute("aria-pressed", S.modoSel ? "true" : "false");
      return;
    }
    case "cargar-mas": return cargarMas();
    /* selección: «Seleccionar todo» selecciona TODOS los archivos que coinciden
       con el filtro, el álbum abierto o la persona abierta */
    case "sel-todo": {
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
      dbg("sel-mejorar ids=" + JSON.stringify(ids));
      if (!ids.length) { toast("Selecciona al menos una foto o vídeo.", "alert"); return; }
      S.mej.pickMode = false;
      S.modoSel = false;
      S.sel.clear();
      pintaSel();
      const res = await safe("mejora_archivos_info", ids);
      const archivos = (res && res.archivos) || [];
      dbg("sel-mejorar archivos=" + archivos.length);
      if (!archivos.length) { toast("No se pudieron cargar los archivos seleccionados.", "alert"); return; }
      S.mej.lote = archivos;
      S.mej.loteOrigen = archivos.length > 1 ? "Selección directa" : null;
      S.mej.fileId = archivos[0].id;
      S.mej.scrubSec = 0;
      mejResetPreviews(true);
      // forzar repintado: sin él go() restaura el DOM cacheado (vacío) de Mejorar.
      return go("mejorar", null, null, true);
    }
    case "sel-limpiar":
      S.sel.clear();
      if (!S.mej.pickMode) S.modoSel = false;
      pintaSel();
      return;
    /* F28: el chip «? Atajos» de la barra de título abre el diálogo de atajos
       (la tecla ? lo abre igual; abrirDlgAtajos es conmutador) */
    case "atajos": { abrirDlgAtajos(); return; }
    /* menús de la barra de selección (F33): «Más» (histórico) y los promovidos
       Persona/Álbum/Temática comparten abrir/cerrar — el disparador llega en
       btn para localizar SU menú (cada uno vive dentro del .dd de la selbar) */
    case "sel-mas": case "sel-menu-persona": case "sel-menu-album": case "sel-menu-tematica": {
      _toggleMenuSelbar(btn);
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
        toast(`${r.n} archivo(s) pasados a Sin clasificar · Ctrl+Z para deshacer.`);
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
        toast("Quitado de la temática → Sin clasificar · Ctrl+Z para deshacer.");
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
      } else if (S.vista === "carpetas") {
        refluirCarpetas();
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
        b.setAttribute("aria-pressed", S.gridPerfecto ? "true" : "false");
        const lbl = b.querySelector("span");
        if (lbl) lbl.textContent = S.gridPerfecto ? "Cuadrícula" : "Masonry";
        else b.innerHTML = `${ic("grid")}<span>${S.gridPerfecto ? "Cuadrícula" : "Masonry"}</span>`;
      });
      toast(S.gridPerfecto ? "Modo cuadrícula perfecta activado en esta vista." : "Modo proporción real (masonry) activado en esta vista.");
      return;
    }
    case "modo-etiquetar": {
      S.modoEtiquetar = !S.modoEtiquetar;
      if (!S.modoEtiquetar) S.etqMostrarTodas = false;
      /* F32: aria-pressed del chip (renderGaleria lo vuelve a poner al pintar) */
      if (btn.setAttribute) btn.setAttribute("aria-pressed", S.modoEtiquetar ? "true" : "false");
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
        toast(r.mensaje || "Personas fusionadas en una sola identidad · Ctrl+Z para deshacer.");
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
        toast(r.mensaje || "Personas quitadas de este archivo · Ctrl+Z para deshacer.");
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
      S.visorCarasPreferencia = S.visorMostrarCaras;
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
    /* ---- B01 · blur «+18» manual (marca explícita; nunca detección automática) --- */
    case "blur18-sel": {
      const idsB = idsSel();
      if (!idsB.length) return;
      // Estado inicial según la selección (§8.2): si TODA está marcada → ofrecer quitar.
      let conocidos = 0, todosMarcados = true;
      for (const idS of idsB) {
        const itS = (S.itemsPorId && S.itemsPorId.get) ? S.itemsPorId.get(idS) : null;
        if (itS) { conocidos++; if (!itS.blur18) todosMarcados = false; }
      }
      const valor = !(conocidos > 0 && todosMarcados);
      const rB = await safe("blur18_marcar", idsB, valor);
      if (rB && rB.ok !== false) {
        let activadoGlobal = false;
        if (valor && !S.blur18Activo) {
          await _cambiarBlur18(true);
          activadoGlobal = true;
        }
        toast(valor ? (S.blur18Ocultar
                        ? `${num(rB.n || idsB.length)} archivo(s) marcados como +18 y ocultados · Ctrl+Z para deshacer.`
                        : `${num(rB.n || idsB.length)} archivo(s) marcados con blur +18${activadoGlobal ? " (modo Blur activado)" : ""} · Ctrl+Z para deshacer.`)
                    : `Blur quitado de ${num(rB.n || idsB.length)} archivo(s).`, "ok");
        for (const idS of idsB) {
          const itS = (S.itemsPorId && S.itemsPorId.get) ? S.itemsPorId.get(idS) : null;
          if (itS) itS.blur18 = valor;
          _visorCacheLimpiar(idS);
        }
        S.sel.clear();
        pintaSel();
        marcarOtrasVistasSucias(["galeria", "personas", "carpetas", "albumes", "duplicados"]);
        await refrescar();
        await renderVista(S.vista, false);
      }
      return;
    }
    case "blur18-mostrar-card": {
      // Revelado temporal por sesión (§8.0): solo ESTE id; la marca y los demás no se tocan.
      const idC = Number(btn && btn.dataset ? btn.dataset.id : 0);
      if (!idC || !S.blur18Revelados) return;
      S.blur18Revelados.add(idC);
      const figC = document.querySelector(`.ph[data-id="${idC}"]`);
      if (figC && figC.classList) {
        figC.classList.add("revelado");   // el CSS deja de difuminar (:not(.revelado))
        const bC = figC.querySelector(".b18-mostrar");
        if (bC && typeof bC.remove === "function") bC.remove();
      }
      return;
    }
    case "visor-blur-marcar": {
      // Botón del visor para el ítem abierto: marca/quita la marca y reconstruye en su sitio.
      const itV = (S.visorDatos && S.visorDatos.item) || null;
      const idV = Number((btn && btn.dataset && btn.dataset.id) || S.visorId);
      if (!idV) return;
      const valorV = !(itV && itV.blur18);
      const rV = await safe("blur18_marcar", [idV], valorV);
      if (rV && rV.ok !== false) {
        if (itV) itV.blur18 = valorV;
        const itGV = (S.itemsPorId && S.itemsPorId.get) ? S.itemsPorId.get(idV) : null;
        if (itGV) itGV.blur18 = valorV;
        _visorCacheLimpiar(idV);
        marcarOtrasVistasSucias(["galeria", "personas", "carpetas", "albumes", "duplicados"]);
        await refrescar();
        if (valorV && S.blur18Ocultar) {
          toast("Marcado como +18 y ocultado · Ctrl+Z para deshacer.", "ok");
          if (typeof cerrarVisor === "function") cerrarVisor();
          await renderVista(S.vista, false);
        } else {
          toast(valorV ? "Marcado con blur +18 · Ctrl+Z para deshacer." : "Blur quitado.", "ok");
          if (Number(S.visorId) === idV) await abrirVisor(idV, S.navIds, S.dupGrupoId, true);
        }
      }
      return;
    }
    case "visor-blur-mostrar": {
      // «Mostrar» sobre la capa del visor: revela hasta cerrar el visor o cambiar de vista.
      const fidM = Number(S.visorId);
      if (!fidM || !S.blur18Revelados) return;
      S.blur18Revelados.add(fidM);
      _visorBlurRevelarEnDom();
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
        toast(r.mensaje || `Quitados ${ids.length} archivo(s) de «${nomAct}» · Ctrl+Z para deshacer.`);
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
        toast(r.mensaje || `Marcado que este archivo no pertenece a «${nom}» · Ctrl+Z para deshacer.`);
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
    case "cara-no-es-persona": return accionNoEsPersona(null, false);
    case "visor-sin-personas": {
      const fid = id || S.visorId;
      if (!fid) return;
      return accionNoEsPersona([fid], true);
    }
    case "papelera": return accionPapelera(idsSel());
    case "deshacer": return ejecutarDeshacer();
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
            if (typeof actualizarTarjetasPersonasEnSitio === "function") {
              await actualizarTarjetasPersonasEnSitio([id], [], false);
            } else {
              await renderVista("personas", false);
            }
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
        if (typeof actualizarTarjetasPersonasEnSitio === "function") {
          await actualizarTarjetasPersonasEnSitio([id], [], false);
        } else {
          await renderVista("personas", false);
        }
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
        texto: `Elige con quién fusionar <b>${esc(nomOrig)}</b>: sus rostros pasarán a esa identidad y «${esc(nomOrig)}» desaparecerá. Puedes deshacerlo con Ctrl+Z.`,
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
          if (typeof actualizarTarjetasPersonasEnSitio === "function") {
            await actualizarTarjetasPersonasEnSitio([id], [op.pid], true);
          }
          toast(r.mensaje);
          await refrescar();
          if (typeof renderPersonas === "function") await renderPersonas(() => S.vista === "personas");
          return;
        }
        if (typeof actualizarTarjetasPersonasEnSitio === "function") {
          await actualizarTarjetasPersonasEnSitio([id], [op.pid], true);
        } else {
          await renderVista("personas", false);
        }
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
        if (typeof actualizarTarjetasPersonasEnSitio === "function") {
          await actualizarTarjetasPersonasEnSitio(origenes, [op.pid], true);
        } else {
          await renderVista("personas", false);
        }
        toast(r.mensaje);
        await refrescar();
      }
      return;
    }
    /* selección múltiple: aplicar/quitar blur +18 a todas las fotos y vídeos de las
       personas seleccionadas (B01 por personas, deshacible con un solo Ctrl+Z). */
    case "pers-blur18-lote": {
      const ids = Array.from(S.persSel);
      if (!ids.length) return;
      const lista = Array.isArray(S.pers.listaCache) ? S.pers.listaCache : [];
      const porId = new Map(lista.map(p => [Number(p.id), p]));
      let conocidos = 0, todosMarcados = true;
      for (const pid of ids) {
        const p = porId.get(Number(pid));
        if (p) { conocidos++; if (!p.blur18) todosMarcados = false; }
      }
      const valor = !(conocidos > 0 && todosMarcados);
      const rB = await safe("blur18_marcar_personas", ids, valor);
      if (rB && rB.ok !== false) {
        let activadoGlobal = false;
        if (valor && !S.blur18Activo) {
          await _cambiarBlur18(true);
          activadoGlobal = true;
        }
        _visorCacheLimpiar();
        marcarOtrasVistasSucias(["galeria", "carpetas", "albumes", "duplicados"]);
        S.persSel.clear();
        S.pers.modoSel = false;
        const bMod = document.querySelector('#v-personas [data-accion="pers-modo-sel"]');
        if (bMod) bMod.classList.remove("on");
        if (activadoGlobal) {
          await renderVista("personas", false);
        } else if (typeof actualizarTarjetasPersonasEnSitio === "function") {
          await actualizarTarjetasPersonasEnSitio([], ids);
        } else {
          await renderVista("personas", false);
        }
        const nArch = Number(rB.n || 0);
        toast(
          valor
            ? `Blur +18 aplicado a ${num(nArch)} archivo(s) de ${num(ids.length)} persona(s)${activadoGlobal ? " (modo Blur activado)" : ""} · Ctrl+Z para deshacer.`
            : `Blur quitado de ${num(nArch)} archivo(s) de ${num(ids.length)} persona(s).`,
          "ok"
        );
        await refrescar();
      }
      return;
    }
    case "pers-abierta-blur18": {
      const pid = Number((btn && btn.dataset && btn.dataset.id) || (S.pers.abierta && S.pers.abierta.id) || 0);
      if (!pid) return;
      const attrPressed = (btn && typeof btn.getAttribute === "function") ? btn.getAttribute("aria-pressed") : null;
      let yaTodoBlur;
      if (attrPressed === "true" || attrPressed === "false") {
        yaTodoBlur = attrPressed === "true";
      } else {
        const pc = Array.isArray(S.pers.listaCache) ? S.pers.listaCache.find(x => Number(x.id) === pid) : null;
        yaTodoBlur = pc ? !!pc.blur18 : (Array.isArray(S.pers.items) && S.pers.items.length > 0 && S.pers.items.every(it => !!it.blur18));
      }
      const valor = !yaTodoBlur;
      const rB = await safe("blur18_marcar_personas", [pid], valor);
      if (rB && rB.ok !== false) {
        let activadoGlobal = false;
        if (valor && !S.blur18Activo) {
          await _cambiarBlur18(true);
          activadoGlobal = true;
        }
        _visorCacheLimpiar();
        marcarOtrasVistasSucias(["galeria", "carpetas", "albumes", "duplicados"]);
        if (Array.isArray(S.pers.listaCache)) {
          const pc = S.pers.listaCache.find(x => Number(x.id) === pid);
          if (pc) {
            pc.blur18 = valor;
            pc.blur18_portada = valor;
            pc.blur18_n = valor ? Number(pc.archivos || 0) : 0;
          }
        }
        const nArch = Number(rB.n || 0);
        toast(
          valor
            ? (S.blur18Ocultar
                ? `Blur +18 aplicado y ocultado en ${num(nArch)} archivo(s) · Ctrl+Z para deshacer.`
                : `Blur +18 aplicado a ${num(nArch)} archivo(s)${activadoGlobal ? " (modo Blur activado)" : ""} · Ctrl+Z para deshacer.`)
            : `Blur quitado de ${num(nArch)} archivo(s).`,
          "ok"
        );
        if (valor && S.blur18Ocultar) S.pers.abierta = null;
        await refrescar();
        await renderVista("personas", false);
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
        if (typeof actualizarTarjetasPersonasEnSitio === "function") {
          await actualizarTarjetasPersonasEnSitio([], ids);
        } else {
          await renderVista("personas", false);
        }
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
    case "pers-sel-todo": {
      const base = Array.isArray(S.pers.listaCache) ? S.pers.listaCache : [];
      const filtradas = typeof _filtrarListaPersonas === "function" ? _filtrarListaPersonas(base) : base;
      for (const p of filtradas) S.persSel.add(Number(p.id));
      S.pers.modoSel = S.persSel.size > 0;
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
      if (btn.classList && typeof btn.classList.contains === "function" && btn.classList.contains("visor-face-box") && S.visorCarasSel.size > 0 && pid) {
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
      if (!ids.length) { toast("No hay copias exactas que papelar.", "alert"); return; }
      const ok = await dlgConfirm({
        titulo: "Papelera solo coincidencias exactas",
        /* F2: «idénticos byte a byte» en vez de «SHA-256» y «solo visuales» en
           vez de «DINOv2» — los términos técnicos viven en los titles del
           panel derecho (renderRight). */
        texto: `Se moverán a la papelera <b>${num(ids.length)} copia${ids.length === 1 ? "" : "s"} exacta${ids.length === 1 ? "" : "s"}</b> —archivos idénticos byte a byte— (recuperables 30 días). Las coincidencias solo visuales <b>no se tocarán</b> y tus originales en disco permanecen intactos.`,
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
        texto: `La carpeta <span class="mono">${esc(ruta)}</span> dejará de leerse en Saturn y sus entradas saldrán del catálogo. <b>Tus fotos y vídeos originales en el disco NO se borran ni modifican.</b>`,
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
    /* dropdown de orden / controles en barra (propio, tematizado) */
    case "dd-orden": {
      const menu = btn.parentElement.querySelector(".dd-menu");
      if (menu) {
        const abrir = !!menu.hidden;
        $$(".dd-menu").forEach(m => {
          if (m !== menu && !m.hidden) {
            m.hidden = true;
            const t = m.parentElement && m.parentElement.querySelector("[aria-expanded]");
            if (t) t.setAttribute("aria-expanded", "false");
          }
        });
        menu.hidden = !abrir;
        btn.setAttribute("aria-expanded", String(abrir));
      }
      return;
    }
    case "dd-orden-sel": S.filtros.orden = btn.dataset.v; return renderVista();
    case "blur18-modo-sel": {
      const menuB = btn && btn.closest ? btn.closest(".dd-menu") : null;
      if (menuB) {
        menuB.hidden = true;
        const t = menuB.parentElement && menuB.parentElement.querySelector("[aria-expanded]");
        if (t) t.setAttribute("aria-expanded", "false");
      }
      return _aplicarModoBlur18((btn && btn.dataset && btn.dataset.v) || "apagado", true);
    }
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
          if (r.en_segundo_plano) {
            // E08: hilo de fondo porque hay otra tarea en curso — sondear hasta el final
            // y avisar con el toast de siempre (mensaje + fallidos), sin dejar el estado sin aviso.
            toast(r.mensaje || `Vaciando ${num(n)} archivo(s) del disco en segundo plano…`);
            const res = await _esperarPapeleraBg();
            if (res) {
              const hayFallos = res.fallidos && res.fallidos.length > 0;
              const lib = res.bytes_borrados > 0 ? ` (${fmtEspacioGB(res.bytes_borrados)} liberados)` : "";
              toast((res.mensaje || "Papelera vaciada.") + lib, hayFallos ? "alert" : "ok");
            } else {
              toast("No se pudo seguir el vaciado en segundo plano; revisa la papelera.", "alert");
            }
            await refrescar();
            if (S.vista === "papelera") renderVista("papelera", false);
            return;
          }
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
    case "visor-zoom-in": return typeof visorZoomPaso === "function" ? visorZoomPaso(1.35) : undefined;
    case "visor-zoom-out": return typeof visorZoomPaso === "function" ? visorZoomPaso(1 / 1.35) : undefined;
    case "visor-zoom-reset": return typeof visorZoomReset === "function" ? visorZoomReset() : undefined;
    case "visor-ant": return visorPasar(-1);
    case "visor-sig": return visorPasar(1);
    /* «Fotos similares»: Limpia el contexto de navegación (S.navIds = null,
       ver el contrato de abrirVisor). El similar no pertenece al grupo de
       duplicados abierto; conservarlo dejaría las flechas deshabilitadas. */
    case "visor-similar": return abrirVisor(id, null);
    case "visor-fav": {
      const fidOp = S.visorId;
      if (fidOp == null || !S.visorDatos || !S.visorDatos.item) return;
      const nuevoFav = !S.visorDatos.item.favorito;
      const navSnap = S.navIds;
      const dupSnap = S.dupGrupoId;
      const r = await safe("favorito", [fidOp], nuevoFav);
      if (r) {
        actualizarFavoritoEnSitio([fidOp], nuevoFav);
        _visorCacheLimpiar(fidOp);
        toast("Favorito actualizado.");
        const visorEl = $("#visor");
        const visorAbierto = !!(visorEl && visorEl.classList && visorEl.classList.contains("on"));
        if (visorAbierto && S.visorId === fidOp) {
          return abrirVisor(fidOp, navSnap, dupSnap, true);
        }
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
      // forzar: la vista «mejorar» ya puede estar cacheada con DOM viejo
      // (go() restaura sin repintar y la fuente elegida no aparecería).
      return go("mejorar", null, null, true);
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
      dbg("confirm ids=" + JSON.stringify(ids) + " pickMode=" + S.mej.pickMode);
      if (!ids.length) { toast("Selecciona al menos una foto o vídeo.", "alert"); return; }
      S.mej.pickMode = false;
      S.modoSel = false;
      S.sel.clear();
      pintaSel();
      const res = await safe("mejora_archivos_info", ids);
      const archivos = (res && res.archivos) || [];
      dbg("confirm archivos=" + archivos.length);
      if (!archivos.length) { toast("No se pudieron cargar los archivos seleccionados.", "alert"); return; }
      S.mej.lote = archivos;
      S.mej.loteOrigen = archivos.length > 1 ? "Selección de galería" : null;
      S.mej.fileId = archivos[0].id;
      S.mej.scrubSec = 0;
      mejResetPreviews(true);
      // forzar: «mejorar» suele estar cacheada (estado vacío viejo); sin esto
      // go() restaura el DOM anterior y la foto elegida no aparece.
      return go("mejorar", null, null, true);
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
    case "visor-info-toggle": {
      if (window.SaturnMobile && typeof window.SaturnMobile.esMovil === "function"
          && window.SaturnMobile.esMovil() && typeof window.SaturnMobile.toggleVisorInfo === "function") {
        window.SaturnMobile.toggleVisorInfo();
        return;
      }
      const panel = document.querySelector("#visor .visor-panel");
      if (!panel) return;
      const oculta = panel.classList.toggle("info-oculta");
      try { window.localStorage.setItem("saturn_visor_info_oculto", oculta ? "1" : "0"); } catch (_) {}
      const tgl = panel.querySelector(".visor-info-tgl");
      if (tgl) {
        tgl.classList.toggle("on", !oculta);
        tgl.setAttribute("aria-pressed", String(!oculta));
      }
      // Recalibrar overlay de rostros en vídeos si el escenario cambió de ancho
      const vp = panel.querySelector(".vp");
      if (vp && typeof vp._pintarCarasVideo === "function") {
        requestAnimationFrame(() => vp._pintarCarasVideo());
      }
      return;
    }
    case "visor-descargar": {
      const fidD = id || S.visorId;
      const nomD = (btn && btn.dataset && btn.dataset.n) || (S.visorDatos && S.visorDatos.item && S.visorDatos.item.nombre) || "";
      if (window.SaturnRemote && window.SaturnRemote.descargarArchivo(fidD, nomD)) {
        toast(`Descargando ${nomD || "archivo"}…`);
      } else {
        toast("Descarga no disponible en este modo.", "alert");
      }
      return;
    }
    case "abrir-servidor": {
      await go("ajustes", null, null, true);
      setTimeout(() => {
        const secSrv = $("#ajSeccionServidor");
        if (secSrv && typeof secSrv.scrollIntoView === "function") {
          secSrv.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      }, 60);
      return;
    }
    case "srv-iniciar": {
      const pEl = $("#srvPuerto");
      const puerto = pEl ? Number(pEl.value || 8765) : null;
      const r = await safe("servidor_iniciar", puerto || null);
      if (r && r.ok) {
        toast(r.mensaje || "Servidor Saturn iniciado.");
        await refrescar();
        await renderVista("ajustes", false);
      }
      return;
    }
    case "srv-detener": {
      const r = await safe("servidor_detener");
      if (r && r.ok) {
        toast(r.mensaje || "Servidor Saturn detenido.");
        await refrescar();
        await renderVista("ajustes", false);
      }
      return;
    }
    case "srv-guardar": {
      const nombre = ($("#srvNombre") && $("#srvNombre").value || "").trim();
      const puerto = Number(($("#srvPuerto") && $("#srvPuerto").value) || 8765);
      const clave = ($("#srvClave") && $("#srvClave").value || "").trim();
      const auto_iniciar = !!($("#srvAutoIniciar") && $("#srvAutoIniciar").checked);
      const permiteEdicion = !$("#srvPermitirEdicion") || !!$("#srvPermitirEdicion").checked;
      const permite_borrar_disco = !!($("#srvBorrarDisco") && $("#srvBorrarDisco").checked);
      const tls_activo = !!($("#srvTlsActivo") && $("#srvTlsActivo").checked);
      const r = await safe("servidor_configurar", {
        nombre,
        puerto,
        clave,
        auto_iniciar,
        solo_lectura: !permiteEdicion,
        permite_borrar_disco,
        tls_activo,
      });
      if (r && r.ok) {
        toast(r.mensaje || "Ajustes del servidor guardados.");
        await refrescar();
        await renderVista("ajustes", false);
      }
      return;
    }
    case "srv-regen-clave": {
      const r = await safe("servidor_regenerar_clave");
      if (r && r.ok) {
        toast(r.mensaje || "Clave regenerada.");
        await renderVista("ajustes", false);
      }
      return;
    }
    case "srv-cerrar-sesiones": {
      const r = await safe("servidor_cerrar_sesiones");
      if (r && r.ok) {
        toast(r.mensaje || "Sesiones cerradas.");
        await refrescar();
        await renderVista("ajustes", false);
      }
      return;
    }
    case "srv-refrescar-sesiones": {
      if (typeof refrescarSesionesServidorEnSitio === "function") {
        await refrescarSesionesServidorEnSitio();
      }
      toast("Sesiones activas actualizadas.");
      return;
    }
    case "srv-expulsar-sesion": {
      const sid = (btn && btn.dataset && btn.dataset.sid) || "";
      if (!sid) return;
      const r = await safe("servidor_expulsar_sesion", sid);
      if (r && r.ok) {
        toast(r.mensaje || "Dispositivo desconectado.");
        if (typeof refrescarSesionesServidorEnSitio === "function") {
          await refrescarSesionesServidorEnSitio();
        }
      }
      return;
    }
    case "srv-firewall": {
      const pEl = $("#srvPuerto");
      const puerto = pEl ? Number(pEl.value || 8765) : null;
      const r = await safe("servidor_regla_firewall", puerto || null);
      if (r && r.ok) {
        toast(r.mensaje || "Regla de Firewall solicitada.");
        setTimeout(() => { if (S.vista === "ajustes") renderVista("ajustes", false); }, 2500);
      }
      return;
    }
    case "srv-copiar-url": {
      const urlTxt = (btn && btn.dataset && btn.dataset.u) || "";
      if (!urlTxt) return;
      let copiado = false;
      try {
        if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
          await navigator.clipboard.writeText(urlTxt);
          copiado = true;
        }
      } catch (_) {}
      if (!copiado) {
        try {
          const ta = document.createElement("textarea");
          ta.value = urlTxt;
          ta.style.position = "fixed";
          ta.style.opacity = "0";
          document.body.appendChild(ta);
          ta.select();
          document.execCommand("copy");
          document.body.removeChild(ta);
          copiado = true;
        } catch (_) {}
      }
      toast(copiado ? `Copiado: ${urlTxt}` : urlTxt);
      return;
    }
    case "rem-conectar": {
      const url = ($("#remUrl") && $("#remUrl").value || "").trim();
      const pin = ($("#remPin") && $("#remPin").value || "").trim();
      if (!url || !pin) {
        toast("Indica la dirección y la clave/PIN del servidor Saturn.", "alert");
        return;
      }
      if (btn) btn.disabled = true;
      try {
        const res = window.SaturnRemote
          ? await window.SaturnRemote.conectarDesdeDesktop(url, pin)
          : { ok: false, mensaje: "Puente remoto no disponible." };
        if (res && !res.ok) toast(res.mensaje || "No se pudo conectar.", "alert");
      } finally {
        if (btn) btn.disabled = false;
      }
      return;
    }
    case "rem-conectar-guardado": {
      const idx = Number(btn && btn.dataset ? btn.dataset.idx : -1);
      const p = (S.remotoPerfiles || [])[idx];
      if (!p || !window.SaturnRemote) return;
      await window.SaturnRemote.conectarPerfilGuardado(p);
      return;
    }
    case "rem-quitar-guardado": {
      const url = (btn && btn.dataset && btn.dataset.u) || "";
      if (!url) return;
      const r = await safe("remoto_eliminar_perfil", url, false);
      if (r && r.ok) {
        toast("Servidor guardado eliminado.");
        await renderVista("ajustes", false);
      }
      return;
    }
    case "rem-desconectar": {
      if (window.SaturnRemote) await window.SaturnRemote.desconectar();
      return;
    }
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
    case "hg-reset": {
      aplicarParamsHyperGlass(Object.assign({}, HG_DEFAULTS), true);
      const box = $("#hgTuningPanel");
      if (box) {
        Object.entries(HG_DEFAULTS).forEach(([k, val]) => {
          const inp = box.querySelector(`input[data-hg-key="${k}"]`);
          const lbl = box.querySelector(`[data-hg-val="${k}"]`);
          if (inp) { inp.value = String(val); inp.style.setProperty("--hg-pct", `${val}%`); }
          if (lbl) lbl.textContent = `${val}%`;
        });
      }
      toast("Ajustes de HyperGlass restablecidos.");
      return;
    }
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
    case "catalogo-optimizar": {
      if (btn) btn.disabled = true;
      try {
        const r = await safe("catalogo_optimizar");
        if (r && r.ok) {
          toast(r.mensaje || "Catálogo optimizado.");
          await refrescar();
          marcarOtrasVistasSucias(["personas", "informe"]);
        }
      } finally {
        if (btn) btn.disabled = false;
      }
      return;
    }
    case "ajuste-modo": return setModo(btn.dataset.v || (S.modo === "claro" ? "oscuro" : "claro"));
    // B01 (§8.2): interruptores «Blur +18» y «Ocultar +18» — alternan, persisten y repintan.
    case "ajuste-blur18": return _cambiarBlur18(!S.blur18Activo, S.blur18Activo ? false : S.blur18Ocultar, { rerender: true });
    case "ajuste-blur18-ocultar": {
      const nxt = !S.blur18Ocultar;
      return _aplicarModoBlur18(nxt ? "ocultar" : (S.blur18Activo ? "blur" : "apagado"), true);
    }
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
    if (modo === "personas") return $$("#v-personas .card-t[data-id]").map(el => Number(el.dataset.id));
    if (modo === "albumes") return (S.alb.lista || []).map(a => Number(a.id));
    const gridFoto = S.vista === "albumes" && S.alb.abierto ? $("#grid-album")
      : (S.vista === "personas" && S.pers.abierta ? $("#grid-persona")
        : (S.vista === "papelera" ? $("#grid-papelera") : $("#grid")));
    if (gridFoto && window.VisionAIScroll && window.VisionAIScroll.esScrollGrid(gridFoto)) {
      return window.VisionAIScroll.ordenVisual(gridFoto) || [];
    }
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
    if (ev.button !== 0 || ev.pointerType === "touch") return;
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
      const rutaItem = (cardDir || cardFile).dataset.ruta || "";
      const yaSel = cardDir ? (fm.selDirs && fm.selDirs.has(rutaItem)) : (fm.sel && fm.sel.has(rutaItem));
      const esRaizSinPadre = cardDir && (!fm.ruta);
      // Mover arrastrando en Carpetas SOLO mientras se mantiene pulsada la tecla Ctrl
      // para que arrastrar normal con clic izquierdo nunca choque con la selección múltiple.
      if (ev.ctrlKey && !enCheck && !ev.shiftKey && !esRaizSinPadre) {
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
        : (modo === "personas" ? S.persSel : (modo === "albumes" ? S.alb.sel : S.sel)));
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
      if (!ev.ctrlKey) {
        finalizarDrag(true);
        return;
      }
      if (!drag.activo) {
        const mov = Math.hypot(drag.cx - drag.x0, drag.cy - drag.y0);
        if (mov < 8) return;
        drag.activo = true;
        S.fmArrastreActivo = true;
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
    S.fmArrastreActivo = false;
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
  window.addEventListener("pointerup", ev => {
    const cancelarPorCtrl = Boolean(drag && drag.tipo === "fm-move" && ev && !ev.ctrlKey);
    finalizarDrag(cancelarPorCtrl);
  });
  window.addEventListener("pointercancel", () => finalizarDrag(true));
  document.addEventListener("keyup", ev => {
    if (ev.key === "Control" && drag && drag.tipo === "fm-move") {
      finalizarDrag(true);
    }
  }, true);
  document.addEventListener("keydown", ev => {
    if (ev.key === "Escape" && drag && drag.tipo === "fm-move" && drag.activo) {
      ev.preventDefault();
      finalizarDrag(true);
    }
  }, true);
}

let _eventosCableados = false;
function wireEventos() {
  if (_eventosCableados) return;
  _eventosCableados = true;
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
  /* Recalcula el layout de la vista activa (sin destruir DOM si el nº de columnas no cambió). */
  const refluirVistaActual = () => {
    if (S.vista === "galeria") refluirGaleria();
    else if (S.vista === "carpetas") refluirCarpetas();
    else if (S.vista === "albumes") refluirAlbum();
    else if (S.vista === "personas") refluirPersona();
    else if (S.vista === "papelera") refluirPapelera();
    const secAct = $("#v-" + S.vista);
    if (window.VisionAIVirtual && typeof window.VisionAIVirtual.reagruparVgrids === "function") {
      window.VisionAIVirtual.reagruparVgrids(secAct || document);
    }
  };

  /* Rastrear si la interacción activa es por teclado (Tab/flechas) o ratón:
     mantiene accesible :focus-visible al navegar con teclado pero impide que
     WebView2 pinte el anillo morado sobre el primer botón al abrir la app. */
  document.addEventListener("pointerdown", () => {
    if (document.body && document.body.classList) document.body.classList.remove("kb-nav");
  }, true);
  window.addEventListener("focus", () => {
    setTimeout(_soltarFocoInicialInadvertido, 0);
  });

  /* Redimensión fluida de la app:
     1) En cada frame del arrastre (rAF) reordena columnas en vivo reusando nodos DOM
        (para que las miniaturas se reordenen en lugar de agrandarse).
     2) Al asentarse (70 ms) asegura el ajuste final exacto en todas las vistas.
     3) Observa `#mid` con ResizeObserver para reaccionar también al colapsar paneles. */
  let resizeGaleriaT = null;
  let resizeRaf = 0;
  let resizeFinT = null;
  const programarReflujoResize = () => {
    if (document.body && document.body.classList) document.body.classList.add("resizing");
    clearTimeout(resizeFinT);
    resizeFinT = setTimeout(() => {
      if (document.body && document.body.classList) document.body.classList.remove("resizing");
    }, 150);
    if (!resizeRaf && typeof requestAnimationFrame === "function") {
      resizeRaf = requestAnimationFrame(() => {
        resizeRaf = 0;
        const secAct = $("#v-" + S.vista);
        if (secAct && window.VisionAIScroll && typeof window.VisionAIScroll.ajustarAnchoVivo === "function") {
          window.VisionAIScroll.ajustarAnchoVivo(secAct);
        }
        if (S.vista === "galeria" && S.filtros.orden === "tematica" && $("#grid-tematicas")) {
          refluirTematicas();
        } else if (S.vista === "carpetas" && typeof fmRefluirMedia === "function") {
          fmRefluirMedia();
        }
      });
    }
    clearTimeout(resizeGaleriaT);
    resizeGaleriaT = setTimeout(() => {
      resizeGaleriaT = null;
      refluirVistaActual();
    }, 70);
  };
  window.addEventListener("resize", programarReflujoResize);
  const midElRo = $("#mid");
  if (midElRo && typeof ResizeObserver === "function") {
    let ultimoAnchoMid = midElRo.clientWidth || 0;
    try {
      new ResizeObserver(entries => {
        const w = (entries[0] && entries[0].contentRect) ? Math.round(entries[0].contentRect.width) : (midElRo.clientWidth || 0);
        if (w > 0 && Math.abs(w - ultimoAnchoMid) >= 2) {
          ultimoAnchoMid = w;
          programarReflujoResize();
        }
      }).observe(midElRo);
    } catch (_) {}
  }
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
    if (btn) dbg("accion-click " + btn.dataset.accion);
    if (fig) dbg("ph-click id=" + fig.dataset.id + " modoSel=" + S.modoSel + " pick=" + (S.mej && S.mej.pickMode) + " cbx=" + !!ev.target.closest(".cbx"));
    const navA = ev.target.closest("#nav a");
    if (navA) {
      ev.preventDefault();
      // B02 (§9): re-pulsar la categoría activa vuelve a su pantalla base, sin apilar historial.
      if (navA.dataset.vista === S.vista) return volverRaizVista(S.vista);
      return go(navA.dataset.vista);
    }
    if (btn) {
      ev.preventDefault();
      /* una opción de CUALQUIER menú de la barra (F33: Persona/Álbum/Temática/
         Más) cierra su menú antes de ejecutar su acción — la delegación global
         de [data-accion] no cambia */
      const _menubar = btn.closest(".dd-menu");
      if (_menubar && MENUS_SELBAR.indexOf(_menubar.id) >= 0) cierraMenuSel(false);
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
  if (tbarDrag) {
    tbarDrag.addEventListener("dblclick", () => safe("ventana_alternar_maximizar"));
    tbarDrag.addEventListener("mousedown", ev => {
      if (ev.button !== 0 || ev.detail >= 2) return;
      if (!document.body || !document.body.classList.contains("hg-chrome-glass")) return;
      if (ev.target && ev.target.closest && ev.target.closest("[data-accion],button,a,input")) return;
      ev.preventDefault();
      // Esperar un desplazamiento real (>= 3 px con el botón pulsado) antes de iniciar
      // WM_NCLBUTTONDOWN: así un clic simple o doble clic jamás entra en arrastre pegado.
      const x0 = ev.screenX;
      const y0 = ev.screenY;
      let terminado = false;
      const limpiar = () => {
        if (terminado) return;
        terminado = true;
        window.removeEventListener("mousemove", alMover, true);
        window.removeEventListener("mouseup", limpiar, true);
        window.removeEventListener("blur", limpiar);
      };
      const alMover = mev => {
        if (terminado) return;
        if (!(mev.buttons & 1)) { limpiar(); return; }
        if (Math.hypot(mev.screenX - x0, mev.screenY - y0) >= 3) {
          limpiar();
          api("ventana_arrastrar").catch(() => {});
        }
      };
      window.addEventListener("mousemove", alMover, true);
      window.addEventListener("mouseup", limpiar, true);
      window.addEventListener("blur", limpiar);
    });
  }

  /* menús de la barra de selección (F33): si el foco sale de CUALQUIERA de
     ellos (Tab, clic en otra parte), se cierra — un menú no debe quedar
     abierto sin su contenido enfocable */
  for (const _mid of MENUS_SELBAR) {
    const menuSel = $("#" + _mid);
    if (menuSel) menuSel.addEventListener("focusout", ev => {
      if (!menuSel.contains(ev.relatedTarget)) cierraMenuSel(false);
    });
  }

  /* teclado */
  document.addEventListener("keydown", ev => {
    if (ev.key === "Tab" && document.body && document.body.classList) {
      document.body.classList.add("kb-nav");
    }
    /* U01: trampa de foco Tab/Shift+Tab dentro de cualquier modal u overlay activo
       (#scrim, #visor, hojas móviles, login o aviso de servidor desconectado). */
    if (ev.key === "Tab") {
      const _activoModal = () => {
        const cands = [
          $("#saturnOfflineOverlay"),
          $("#saturnLoginOverlay"),
          $("#mobileActionSheet"),
          $("#mobileMoreSheet"),
          $("#scrim"),
          $("#visor"),
        ];
        for (const el of cands) {
          if (!el) continue;
          if (el.id === "saturnOfflineOverlay" || el.id === "saturnLoginOverlay") return el;
          if (el.classList && el.classList.contains("on") && !el.hidden) return el;
        }
        return null;
      };
      const modal = _activoModal();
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
      const actSheet = $("#mobileActionSheet");
      if (actSheet && actSheet.classList && actSheet.classList.contains("on") && !actSheet.hidden && window.SaturnMobile && typeof window.SaturnMobile.cerrarActionSheet === "function") {
        window.SaturnMobile.cerrarActionSheet();
        return;
      }
      const moreSheet = $("#mobileMoreSheet");
      if (moreSheet && moreSheet.classList && moreSheet.classList.contains("on") && !moreSheet.hidden && window.SaturnMobile && typeof window.SaturnMobile.cerrarMoreSheet === "function") {
        window.SaturnMobile.cerrarMoreSheet();
        return;
      }
      if ($("#scrim").classList.contains("on")) { const c = $("#dlgCancel"); if (c) c.click(); else cerrarDialogo(); return; }
      if ($("#visor").classList.contains("on")) {
        if (S.visorDibujandoRostro) { _actualizarModoDibujoRostro(false); return; }
        cerrarVisor();
        return;
      }
      /* menú abierto de la barra de selección (F33: Persona/Álbum/Temática/Más):
         Escape lo cierra y devuelve el foco al disparador (después de diálogos
         y visor, que mandan) */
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
    if ((ev.ctrlKey || ev.metaKey) && !ev.altKey && !ev.shiftKey && ev.key.toLowerCase() === "z") {
      if ($("#scrim") && $("#scrim").classList && $("#scrim").classList.contains("on")) return;
      ev.preventDefault();
      ejecutarDeshacer();
      return;
    }
    /* F28: «?» abre el diálogo de atajos de teclado (conmutador). La guarda de
       foco de este handler (campos de texto) ya garantiza que no dispara
       mientras se escribe; en teclados ES sale con Shift+¡ y en US con
       Shift+/ — ambos producen ev.key === "?". */
    if (ev.key === "?" && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
      ev.preventDefault();
      abrirDlgAtajos();
      return;
    }
    /* Enter/Espacio activan controles role=button no nativos: miniaturas (.ph),
       tarjetas de carpetas/álbumes/personas y filas con data-accion. */
    if (ev.key === "Enter" || ev.key === " ") {
      const visorAbierto = $("#visor") && $("#visor").classList && $("#visor").classList.contains("on");
      const t = ev.target;
      const tag = (t && t.tagName) ? String(t.tagName).toUpperCase() : "";
      if (tag !== "BUTTON" && tag !== "A" && t && t.closest) {
        const rb = t.closest('[data-accion][role="button"]')
          || (!visorAbierto ? t.closest('.ph[role="button"], .card-t[role="button"], .folder-card[role="button"]') : null);
        if (rb) { ev.preventDefault(); rb.click(); return; }
      }
    }
    /* menú abierto de la barra de selección (F33): flechas/Home/End recorren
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
          if (w && typeof w._nativoFullscreen === "function") w._nativoFullscreen();
          else if (document.fullscreenElement) document.exitFullscreen();
          else if (w && w.requestFullscreen) w.requestFullscreen().catch(() => {});
          return;
        }
      }
      /* navegación entre fotos (punto 3): el contexto `S.navIds` permite que,
         abierto desde duplicados, las flechas recorran el grupo comparado */
      if (ev.key === "ArrowRight") { ev.preventDefault(); visorPasar(1); }
      if (ev.key === "ArrowLeft") { ev.preventDefault(); visorPasar(-1); }
      if ((ev.key === "i" || ev.key === "I") && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
        ev.preventDefault();
        manejarAccion({dataset: {accion: "visor-info-toggle"}});
      }
      if (!vpVid && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
        if (ev.key === "+" || ev.key === "=") { ev.preventDefault(); if (typeof visorZoomPaso === "function") visorZoomPaso(1.35); }
        else if (ev.key === "-" || ev.key === "_") { ev.preventDefault(); if (typeof visorZoomPaso === "function") visorZoomPaso(1 / 1.35); }
        else if (ev.key === "0") { ev.preventDefault(); if (typeof visorZoomReset === "function") visorZoomReset(); }
      }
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

  /* búsqueda global (debounce) — F23: desde Personas, si el hook
     window.filtroPersonasLocal(q) existe (lo define personas.js), #q filtra
     las personas EN LOCAL sin saltar a la galería; el chip #alcanceBuscar
     acompaña al alcance (pintaAlcanceBuscar lo sincroniza). */
  $("#q").addEventListener("input", ev => {
    clearTimeout(qT);
    const v = ev.target.value;
    qT = setTimeout(async () => {
      if (S.vista === "personas" && typeof window.filtroPersonasLocal === "function") {
        window.filtroPersonasLocal(v.trim());
        pintaAlcanceBuscar();
        return;
      }
      S.filtros.q = v.trim();
      if (S.vista !== "galeria") await go("galeria", S.filtros, null);
      else await renderVista();
    }, 350);
  });
  pintaAlcanceBuscar();   /* estado inicial del chip de alcance (F23/C7) */

  /* modo claro/oscuro: #tglModo es el botón ÚNICO del popover (data-accion
     "ajuste-modo" sin data-v → alterna claro/oscuro). Este listener es el
     respaldo de la hoja móvil (js/mobile.js lo pulsa con .click()): si el
     clic cayó en el botón o un hijo — que llevan data-accion — sale sin
     hacer nada y el handler global delega, sin conmutar dos veces. */
  const tglModo = $("#tglModo");
  if (tglModo) tglModo.addEventListener("click", ev => {
    if (ev.target && ev.target.closest && ev.target.closest('[data-accion="ajuste-modo"]')) return;
    setModo(S.modo === "claro" ? "oscuro" : "claro");
  });
  /* popover de apariencia: abrir/cerrar con el disparador, clic fuera o Esc cierran.
     F39/C22: cuelga dentro de .app (overflow:hidden) y se recorta cerca de los
     bordes → al abrir se ancla con position:fixed usando el rect de
     #btnApariencia (left/top/width; se ajusta si se sale por la derecha o por
     abajo). Al cerrar vuelve a position:static — el CSS deja la variante
     preparada. */
  (function () {
    const btn = $("#btnApariencia");
    const pop = $("#popApariencia");
    if (!btn || !pop || typeof btn.addEventListener !== "function") return;
    const _anclarPop = () => {
      if (typeof btn.getBoundingClientRect !== "function") return;
      const r = btn.getBoundingClientRect();
      pop.style.position = "fixed";
      pop.style.top = (r.bottom + 8) + "px";
      pop.style.width = Math.max(240, r.width) + "px";
      const ancho = pop.offsetWidth || 260, alto = pop.offsetHeight || 220;
      /* Alineado a la DERECHA del botón (eco del fallback CSS right:0): un menú
         de 240 px anclado por la izquierda a un botón de ~86 px «colgaba» hacia
         un lado (se veía ladeado). Se ajusta si se sale de la ventana. */
      pop.style.left = Math.max(8, Math.min(r.right - ancho, window.innerWidth - ancho - 8)) + "px";
      if (r.bottom + 8 + alto > window.innerHeight - 8) pop.style.top = Math.max(8, r.top - alto - 8) + "px";
    };
    const _desanclarPop = () => { pop.style.position = ""; pop.style.top = ""; pop.style.left = ""; pop.style.width = ""; };
    /* Re-anclaje dirigido por eventos (sin bucle rAF infinito a 60–144 Hz):
       recalcula solo al abrir, al redimensionar la ventana o si el .topbar
       cambia de geometría. */
    let _anclarRaf = 0, _topbarRO = null;
    const _reAnclar = () => {
      if (pop.hidden) return;
      if (_anclarRaf) return;
      _anclarRaf = requestAnimationFrame(() => { _anclarRaf = 0; if (!pop.hidden) _anclarPop(); });
    };
    /* Portal: en varios temas el .glass del topbar lleva backdrop-filter, y
       un backdrop-filter/transform en un ancestro crea un CONTAINING BLOCK
       para position:fixed — el menú se anclaba a ese ancestro en vez del
       viewport (en Aurora salía 113,5 px desplazado). Al abrir cuelga de
       <body> (CB = viewport) y al cerrar vuelve a su sitio original. */
    const _padreOrg = pop.parentElement, _sigOrg = pop.nextElementSibling;
    const setExp = v => {
      pop.hidden = !v;
      btn.setAttribute("aria-expanded", v ? "true" : "false");
      if (v) {
        if (pop.parentElement !== document.body) document.body.appendChild(pop);
        _anclarPop();
        _reAnclar();
        window.addEventListener("resize", _reAnclar);
        const topbar = $(".topbar");
        if (topbar && typeof ResizeObserver === "function" && !_topbarRO) {
          _topbarRO = new ResizeObserver(_reAnclar);
          _topbarRO.observe(topbar);
        }
      } else {
        if (_anclarRaf) { cancelAnimationFrame(_anclarRaf); _anclarRaf = 0; }
        window.removeEventListener("resize", _reAnclar);
        if (_topbarRO) { _topbarRO.disconnect(); _topbarRO = null; }
        _desanclarPop();
        if (pop.parentElement !== _padreOrg) _padreOrg.insertBefore(pop, _sigOrg);
      }
    };
    btn.addEventListener("click", e => { if (e && e.stopPropagation) e.stopPropagation(); setExp(pop.hidden); });
    document.addEventListener("click", e => {
      if (!pop.hidden && pop.contains && !pop.contains(e.target) && e.target !== btn && !(btn.contains && btn.contains(e.target))) setExp(false);
    });
    document.addEventListener("keydown", e => {
      if (e.key === "Escape" && !pop.hidden) { setExp(false); if (btn.focus) btn.focus(); }
    });
    pop.addEventListener("click", e => {
      const t = e.target && e.target.closest ? e.target : null;
      if (t && (t.closest(".dot-th") || t.closest("#tglModo"))) setExp(false);
    });
  })();
  window.addEventListener("error", e => dbg("ERR " + ((e && e.message) || e)));
  window.addEventListener("unhandledrejection", e => dbg("REJ " + ((e && e.reason && e.reason.message) || e.reason)));
  dbg("boot build=20261226k");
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
  const a0 = API();
  if (!a0 || typeof a0.estado !== "function") {
    if (_intentosBridge > 800) bannerSinApi();
    return;
  }
  _booted = true;
  quitarBannerApi();
  if (window.SaturnRemote && typeof window.SaturnRemote.prepararArranque === "function") {
    const okArr = await window.SaturnRemote.prepararArranque();
    if (!okArr) { _booted = false; return; }
  }
  wireEventos();
  const turnoInicial = turnoVista;
  let est = await safe("estado");
  for (let i = 0; !est && i < 3; i++) {
    if (window.SaturnRemote && typeof window.SaturnRemote.esperandoLogin === "function" && window.SaturnRemote.esperandoLogin()) {
      _booted = false;
      return;
    }
    await new Promise(r => setTimeout(r, 250));
    est = await safe("estado");
  }
  if (!est) {
    _booted = false;
    if (window.SaturnRemote && typeof window.SaturnRemote.esperandoLogin === "function" && window.SaturnRemote.esperandoLogin()) {
      return;
    }
    revelarApp();
    if ($("#v-galeria")) {
      $("#v-galeria").innerHTML = vacio(
        "alert",
        "No se pudo cargar la biblioteca al iniciar",
        "Pulsa reintentar para volver a conectar con el catálogo.",
        `<button class="btn pri" onclick="window.boot()">Reintentar</button>`
      );
    }
    return;
  }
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
  const barraIntegrada = !!est.barra_integrada;
  if (document.body && document.body.classList) {
    document.body.classList.toggle("chrome-integrado", barraIntegrada);
  }
  try { if (window.localStorage) localStorage.setItem("visionai_barra_integrada", barraIntegrada ? "1" : "0"); } catch (_) {}
  if (barraIntegrada) _hgInstalarBordes();
  aplicarTema(est.ajustes.tema, false);
  aplicarModo(est.ajustes.modo, false);
  // B01 (§8.2): ANTES del primer render — si se cerró con el blur activado, vuelve
  // activado; desactivado o clave ausente (instalación nueva) → nada se tapa.
  S.blur18Activo = !!(est.ajustes && est.ajustes.blur18_activo);
  S.blur18Ocultar = !!(est.ajustes && est.ajustes.blur18_ocultar);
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
  const promHg = sincronizarHyperGlassNativo();
  revelarApp();
  pintarTituloBarra();
  /* Arranque prioritario: pintar la primera página de la galería y sus
     miniaturas EN PARALELO con HyperGlass y ANTES de consultar facetas
     (y solo pedir facetas si el panel derecho está abierto). */
  if (turnoVista === turnoInicial) await go("galeria");
  await promHg;
  sincronizarLensHyperGlass(false);
  const rightAbierto = !(document.body && document.body.classList && document.body.classList.contains("right-colapsada"));
  if (rightAbierto) {
    safe("facetas").then(f => {
      if (f) {
        S.facetas = f;
        if (S.vista === "galeria") renderRight();
      }
    }).catch(() => {});
  }
  if (est.tarea && est.tarea.activa) arrancarPoll();
  iniciarSyncAutomatico();
  iniciarMonitorRendimiento();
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
  setTimeout(() => dispararSyncFondoSuave(true), 15000);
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

/* ============================================================================
   Grabador de vuelo de rendimiento (dic 2026): los tirones percibidos no salen
   en las auditorías (miden corrección, no cadencia de frames). Esto registra en
   %LOCALAPPDATA%/Saturn/diagnostico.log los «jolts»: frames con hueco > 50 ms,
   tareas largas del hilo principal > 100 ms y un latido por minuto solo si hubo
   frames lentos. Cada evento lleva contexto (vista, tema, motor de cristal,
   heap JS). Limitado: 1 volcado/seg con máx. 25 eventos; callado cuando todo
   va fluido; no dispara con la ventana oculta ni en los 3 s de arranque.
   ==========================================================================*/
const _MON = {
  arrancado: false, raf: 0, ultFrm: 0, tMin: 0, frmMin: 0, peorMin: 0,
  buffer: [], ultVolcado: 0, inicio: 0,
};
const MON_UMBRAL_FRM_MS = 50;    // hueco entre frames que cuenta como tirón
const MON_CONGELACION_MS = 2000; // hueco > esto es congelación real, no jank de cadencia
const MON_UMBRAL_TAREA_MS = 100; // tarea larga del hilo principal
const MON_CALIENTA_MS = 3000;    // ruido de arranque que no se registra

function _monCtx() {
  let memMb = 0;
  try {
    if (typeof performance !== "undefined" && performance.memory) {
      memMb = Math.round(performance.memory.usedJSHeapSize / 1048576);
    }
  } catch (_) {}
  return {
    vista: S.vista, tema: S.tema, modo: S.modo,
    motor: (typeof _hgLive !== "undefined" && _hgLive && _hgLive.motor) || "css",
    memMb,
  };
}

function _monVolcar(forzar = false) {
  if (!_MON.buffer.length) return;
  const ahora = Date.now();
  if (!forzar && ahora - _MON.ultVolcado < 1000) return;
  _MON.ultVolcado = ahora;
  const lote = _MON.buffer.splice(0, 25);
  try {
    const p = api("registro_debug", "rendimiento " + JSON.stringify({ eventos: lote }));
    if (p && typeof p.catch === "function") p.catch(() => {});
  } catch (_) {}
}

function _monEvento(tipo, ms, extra) {
  if (Date.now() - _MON.inicio < MON_CALIENTA_MS) return; // arranque: ruido esperado
  _MON.buffer.push(Object.assign({ tipo, ms: Math.round(ms), ctx: _monCtx() }, extra || {}));
  _monVolcar(false);
}

function _monFrame(ts) {
  _MON.raf = requestAnimationFrame(_monFrame);
  if (document.hidden) { _MON.ultFrm = 0; return; }
  if (_MON.ultFrm) {
    const dt = ts - _MON.ultFrm;
    if (dt > MON_CONGELACION_MS) {
      _monEvento("congelacion", dt); // congelación real (bloqueo, suspensión, stall largo)
    } else {
      _MON.frmMin++;
      if (dt > _MON.peorMin) _MON.peorMin = dt;
      if (dt > MON_UMBRAL_FRM_MS) _monEvento("frame_lento", dt);
    }
  }
  _MON.ultFrm = ts;
  const ahora = Date.now();
  if (!_MON.tMin) { _MON.tMin = ahora; return; }
  if (ahora - _MON.tMin >= 60000) {
    const fps = _MON.frmMin / ((ahora - _MON.tMin) / 1000);
    // Latido solo con minutos realmente activos: evita falsos positivos con
    // la ventana oculta la mayor parte del minuto (pocos frames contados).
    if ((_MON.peorMin > 33 || fps < 45) && _MON.frmMin > 60) {
      _monEvento("minuto", _MON.peorMin, { fps: Math.round(fps), frames: _MON.frmMin });
    }
    _MON.tMin = ahora; _MON.frmMin = 0; _MON.peorMin = 0;
    _monVolcar(true);
  }
}

function iniciarMonitorRendimiento() {
  if (_MON.arrancado || typeof requestAnimationFrame !== "function") return;
  _MON.arrancado = true;
  _MON.inicio = Date.now();
  _MON.raf = requestAnimationFrame(_monFrame);
  try {
    const po = new PerformanceObserver(lista => {
      if (document.hidden) return;
      for (const e of lista.getEntries()) {
        if (e.duration > MON_UMBRAL_TAREA_MS) _monEvento("tarea_larga", e.duration);
      }
    });
    po.observe({ entryTypes: ["longtask"] });
  } catch (_) {}
  document.addEventListener("visibilitychange", () => { _MON.ultFrm = 0; });
  window.addEventListener("pagehide", () => _monVolcar(true));
}

/* El bridge de pywebview se inyecta después del load y el evento
   `pywebviewready` puede dispararse antes de que este script escuche:
   sondeamos la API cada 25 ms (hasta ~20 s) para arrancar al instante. */
let _intentosBridge = 0;
function sondearBridge() {
  if (_booted) return;
  if (window.SaturnRemote && typeof window.SaturnRemote.esperandoLogin === "function" && window.SaturnRemote.esperandoLogin()) {
    return;
  }
  const a = API();
  if (a && typeof a.estado === "function") { boot(); return; }
  if (++_intentosBridge > 800) { bannerSinApi(); return; }
  setTimeout(sondearBridge, 25);
}
if (typeof window !== "undefined") window.boot = boot;

if (document.readyState !== "loading") sondearBridge();
else document.addEventListener("DOMContentLoaded", sondearBridge);
window.addEventListener("load", sondearBridge);
window.addEventListener("pywebviewready", sondearBridge);
document.addEventListener("pywebviewready", sondearBridge);
