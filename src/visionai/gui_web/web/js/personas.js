"use strict";
/* ============================================================================
   VisionAI Studio 3 — Vista Personas (web/js/personas.js)
   Índice de identidades, vista interna de fotos por persona, selección múltiple
   y actualizaciones quirúrgicas en sitio al fusionar o marcar «no son personas».
   ==========================================================================*/

var paginaPersona = false;

function _conteoPersonaTxt(p) {
  const nFotos = p.fotos != null ? Number(p.fotos) : Number(p.n || 0);
  const nVids = Number(p.videos || 0);
  const nRostros = Number(p.n || 0);
  const nArchivos = nFotos + nVids;
  return `${num(nFotos)} foto${nFotos === 1 ? "" : "s"}` +
    (nVids ? ` · ${num(nVids)} vídeo${nVids === 1 ? "" : "s"}` : "") +
    (nRostros > nArchivos ? ` · ${num(nRostros)} rostros` : "") +
    (p.anonyma ? " · sin nombre" : "");
}

function _retirarTarjetaPersonaSuave(card) {
  if (!card || !card.isConnected) return;
  card.classList.remove("sel");
  card.classList.add("card-saliendo");
  setTimeout(() => { if (card.isConnected) card.remove(); }, 230);
}

function _resaltarTarjetaPersona(card) {
  if (!card || !card.isConnected) return;
  card.classList.remove("card-fusionada");
  void card.offsetWidth;
  card.classList.add("card-fusionada");
  setTimeout(() => { if (card.isConnected) card.classList.remove("card-fusionada"); }, 950);
}

function _tarjetaPersonaHtml(p) {
  const sel = S.persSel.has(p.id) ? " sel" : "";
  const ms = (S.pers.modoSel || S.persSel.size > 0) ? " modo-sel" : "";
  // La foto de portada de Personas siempre se muestra nítida; el chip 18+ indica
  // si sus fotos/vídeos tienen el modo blur activo.
  const tieneBlur = !!(S.blur18Activo && p.blur18);
  const conteoTxt = _conteoPersonaTxt(p);
  const imgAttrs = typeof attrsThumbFace === "function"
    ? attrsThumbFace(p.portada_id, p.portada_bbox)
    : attrsThumb(p.portada_id);
  const chip18 = tieneBlur ? `<span class="chip-18" aria-label="Blur +18 activo en sus archivos">18+</span>` : "";
  return `<div class="card-t glass pers-card${sel}${ms}" data-accion="persona-fotos" data-id="${p.id}" data-n="${esc(p.nombre)}" role="button" tabindex="0" title="Abrir archivos de ${esc(p.nombre)}">` +
    `<div class="cover"><span class="cbx" data-accion="pers-sel" data-id="${p.id}" title="Seleccionar persona">${ic("check")}</span>${p.portada_id ? `<img ${imgAttrs} alt="">` : `<span class="ph-na">${ic("user")}</span>`}${chip18}</div>` +
    `<div class="card-t-info"><b>${esc(p.nombre)}</b><span>${conteoTxt}</span></div>` +
    `<div class="card-t-acc">` +
    /* F22: mini-acciones con borde marcado (css) + aria-label propio: son
       icono-solo y el title no anuncia en NVDA ni existe en táctil. */
    `<button class="mini" data-accion="persona-fusionar" data-id="${p.id}" data-n="${esc(p.nombre)}" title="Fusionar con otra persona" aria-label="Fusionar a ${esc(p.nombre)} con otra persona">${ic("people")}</button>` +
    `<button class="mini" data-accion="persona-renombrar" data-id="${p.id}" data-n="${esc(p.nombre)}" title="Renombrar a esta persona" aria-label="Renombrar a ${esc(p.nombre)}">${ic("edit")}</button>` +
    `<button class="mini danger" data-accion="pers-abierta-no-persona" data-id="${p.id}" data-n="${esc(p.nombre)}" title="No es una persona (descarta sus rostros para que no vuelva a aparecer · Ctrl+Z)" aria-label="Marcar a ${esc(p.nombre)} como no es una persona">${ic("x")}</button>` +
    `</div></div>`;
}

function _filtrarListaPersonas(lista) {
  const q = (S.pers.q || "").trim().toLowerCase();
  const f = S.pers.filtro || "todas";
  return (lista || []).filter(p => {
    if (f === "con_nombre" && p.anonyma) return false;
    if (f === "sin_nombre" && !p.anonyma) return false;
    if (q && !(p.nombre || "").toLowerCase().includes(q)) return false;
    return true;
  });
}

function _aplicarFiltroPersonasEnSitio() {
  const contInd = $("#persIndiceVista");
  if (!contInd) return;
  const base = Array.isArray(S.pers.listaCache) ? S.pers.listaCache : [];
  const filtradas = _filtrarListaPersonas(base);
  const zona = $("#persGridZona", contInd) || contInd.querySelector("#persGridZona");
  if (!zona) return;
  if (window.VisionAIVirtual) window.VisionAIVirtual.limpiarContenedor(zona);
  const cuerpo = filtradas.length
    ? (window.VisionAIVirtual
        ? window.VisionAIVirtual.crearHtmlGridUniforme("personas-grid", filtradas, _tarjetaPersonaHtml, 36, "grid-cards")
        : `<div class="grid-cards">${filtradas.map(_tarjetaPersonaHtml).join("")}</div>`)
    : vacio("search", "Sin coincidencias",
        "No hay personas que coincidan con ese filtro o búsqueda.",
        `<button class="btn sm" data-accion="pers-filtro-limpiar">Mostrar todas</button>`);
  zona.innerHTML = cuerpo;
  const cntEl = $("#persFiltroCnt");
  if (cntEl) {
    cntEl.textContent = filtradas.length === base.length
      ? `${num(base.length)} persona${base.length === 1 ? "" : "s"}`
      : `${num(filtradas.length)} de ${num(base.length)}`;
  }
  contInd.querySelectorAll("[data-accion='pers-filtro-tipo']").forEach(b => {
    b.classList.toggle("on", (b.dataset.v || "todas") === (S.pers.filtro || "todas"));
  });
  pintaSelPers();
  if (window.VisionAIVirtual) window.VisionAIVirtual.actualizarVista(contInd, true);
  observarThumbs(zona);
}

/* ---- F23/C7: búsqueda con alcance local ------------------------------------
   El chip .search-alcance de la topbar y el cableado de #q los pone CORE: al
   teclear estando en esta vista, CORE llama a window.filtroPersonasLocal(q)
   en vez de teletransportar a la galería. Aquí se reutiliza el mismo estado
   que el buscador local (#persBusqInput): S.pers.q + refiltrado en sitio de
   las tarjetas ya renderizadas. Devuelve true (alcance local gestionado);
   false si no estamos en personas (CORE mantiene entonces el alcance global). */
window.filtroPersonasLocal = function (q) {
  if (S.vista !== "personas") return false;
  const texto = String(q == null ? "" : q);
  S.pers.q = texto;
  const inpBusq = document.getElementById("persBusqInput");
  if (inpBusq && inpBusq.value !== texto) inpBusq.value = texto;
  _aplicarFiltroPersonasEnSitio();
  return true;
};

async function actualizarTarjetasPersonasEnSitio(idsEliminar = [], idsActualizar = [], resaltarDestino = false) {
  const contInd = $("#persIndiceVista") || $("#v-personas");
  if (!contInd) return;
  const elimSet = new Set((idsEliminar || []).map(Number).filter(Boolean));
  for (const pid of elimSet) {
    const card = contInd.querySelector(`.card-t[data-id="${pid}"]`);
    if (card) _retirarTarjetaPersonaSuave(card);
    S.persSel.delete(pid);
  }
  const actSet = new Set((idsActualizar || []).map(Number).filter(Boolean));
  let porId = null;
  let nuevaPersonaCreada = false;
  if (actSet.size) {
    // Consulta quirúrgica O(k) por ID (<0.5 ms) en lugar de serializar todo el catálogo de personas
    let lista = null;
    if (typeof API === "function" && API() && typeof API().personas_resumen === "function") {
      lista = await safe("personas_resumen", Array.from(actSet));
    }
    if (!Array.isArray(lista)) {
      lista = await safe("personas_lista") || [];
    }
    porId = new Map(lista.map(p => [Number(p.id), p]));
    for (const pid of actSet) {
      const p = porId.get(pid);
      if (!p) {
        elimSet.add(pid);
        S.persSel.delete(pid);
      }
      const card = contInd.querySelector(`.card-t[data-id="${pid}"]`);
      if (!card) {
        if (p) nuevaPersonaCreada = true;
        continue;
      }
      if (!p) {
        _retirarTarjetaPersonaSuave(card);
        continue;
      }
      const b = card.querySelector(".card-t-info b");
      if (b) b.textContent = p.nombre;
      const sp = card.querySelector(".card-t-info span");
      if (sp) sp.textContent = _conteoPersonaTxt(p);
      card.querySelectorAll("[data-n]").forEach(el => { el.dataset.n = p.nombre; });
      const tieneBlur = !!(S.blur18Activo && p.blur18);
      if (card.classList) card.classList.remove("blur18");
      const cov = card.querySelector(".cover");
      if (cov) {
        const chipAct = cov.querySelector(".chip-18");
        if (tieneBlur && !chipAct) {
          cov.insertAdjacentHTML("beforeend", `<span class="chip-18" aria-label="Blur +18 activo en sus archivos">18+</span>`);
        } else if (!tieneBlur && chipAct) {
          chipAct.remove();
        }
        const imgAct = cov.querySelector("img");
        const naAct = cov.querySelector(".ph-na");
        if (p.portada_id) {
          const curId = imgAct && imgAct.dataset ? Number(imgAct.dataset.th || imgAct.dataset.thumb || 0) : 0;
          if (!imgAct || curId !== Number(p.portada_id)) {
            if (imgAct) imgAct.remove();
            if (naAct) naAct.remove();
            cov.insertAdjacentHTML("beforeend", `<img ${typeof attrsThumbFace === "function" ? attrsThumbFace(p.portada_id, p.portada_bbox) : attrsThumb(p.portada_id)} alt="">`);
            observarThumbs(cov, $("#v-personas"));
          }
        } else {
          if (imgAct) imgAct.remove();
          if (!naAct) cov.insertAdjacentHTML("beforeend", `<span class="ph-na">${ic("user")}</span>`);
        }
      }
      if (resaltarDestino) _resaltarTarjetaPersona(card);
    }
  }
  if (Array.isArray(S.pers.listaCache)) {
    let next = S.pers.listaCache.filter(p => !elimSet.has(Number(p.id)));
    if (porId) {
      const existentes = new Set(next.map(p => Number(p.id)));
      next = next.map(p => porId.get(Number(p.id)) || p);
      for (const [pid, p] of porId.entries()) {
        if (!existentes.has(pid) && !elimSet.has(pid)) next.unshift(p);
      }
    }
    S.pers.listaCache = next;
    const cntEl = $("#persFiltroCnt");
    if (cntEl) {
      const nFilt = _filtrarListaPersonas(next).length;
      cntEl.textContent = nFilt === next.length
        ? `${num(next.length)} persona${next.length === 1 ? "" : "s"}`
        : `${num(nFilt)} de ${num(next.length)}`;
    }
  }
  if (window.VisionAIVirtual && (elimSet.size || porId)) {
    window.VisionAIVirtual.filtrarChunks(
      contInd,
      p => !elimSet.has(Number(p.id)),
      porId ? (p => porId.get(Number(p.id)) || p) : null
    );
  }
  if (nuevaPersonaCreada && !S.pers.abierta && S.vista === "personas") {
    _aplicarFiltroPersonasEnSitio();
    return;
  }
  pintaSelPers();
}

async function renderPersonas(vigente = () => S.vista === "personas") {
  const sec = $("#v-personas");
  if (!sec) return;
  if (S.pers.abierta) {
    const pAb = S.pers.abierta;
    const pf = Object.assign({}, S.pers.filtros);
    const persIdSnap = pAb.id;
    const r = await safe("listar", {
      persona_id: persIdSnap,
      favorito: !!pf.favorito,
      video: !!pf.video,
      imagen: !!pf.imagen,
      orden: pf.orden || "recientes",
      limite: typeof loteInicialGrid === "function" ? loteInicialGrid("grid-persona") : 120,
      offset: 0,
    });
    if (!vigente()) return;
    let contAb = $("#persAbiertaVista");
    let contInd = $("#persIndiceVista");
    if (!contAb) {
      sec.innerHTML = `<div id="persIndiceVista" hidden></div><div id="persAbiertaVista"></div>`;
      contInd = $("#persIndiceVista");
      contAb = $("#persAbiertaVista");
    }
    if (contInd) {
      if (window.VisionAIVirtual && !contInd.hidden) window.VisionAIVirtual.hibernarVista(contInd);
      contInd.hidden = true;
    }
    contAb.hidden = false;
    if (!r) { contAb.innerHTML = vacio("alert", "No se pudieron cargar las fotos de esta persona"); return; }
    S.pers.items = r.items || [];
    S.pers.total = Number(r.total || 0);
    S.itemsPorId = new Map(S.pers.items.map(it => [it.id, it]));
    persCols = null;
    const ORDENES_PERS = [["recientes", "Recientes"], ["anadidos", "Añadidos"], ["nombre", "Nombre"], ["antiguas", "Antiguas"], ["peso", "Mayor peso"], ["peso_asc", "Menor peso"]];
    const ordTxt = (ORDENES_PERS.find(([v]) => v === pf.orden) || ORDENES_PERS[0])[1];
    const ordSel = `<span class="dd"><button class="chip dd-btn" data-accion="dd-orden" aria-haspopup="listbox" aria-expanded="false">${esc(ordTxt)} ${ic("chev")}</button>` +
      `<div class="dd-menu" role="listbox" hidden>` +
      ORDENES_PERS.map(([v, t]) => `<button class="dd-opt ${pf.orden === v ? "on" : ""}" data-accion="pers-orden-sel" data-v="${v}" role="option" aria-selected="${pf.orden === v}">${esc(t)}${pf.orden === v ? ic("check") : ""}</button>`).join("") +
      `</div></span>`;
    const W = anchoMedible("grid-persona");
    const vHtmlPers = (S.pers.total > 0 && typeof construirGridVirtual === "function")
      ? construirGridVirtual(
          "grid-persona",
          S.pers.items,
          S.pers.total,
          W,
          figFoto,
          (offset, limite) => safe("listar", {
            persona_id: persIdSnap,
            favorito: !!pf.favorito,
            video: !!pf.video,
            imagen: !!pf.imagen,
            orden: pf.orden || "recientes",
            limite,
            offset,
            omitir_total: true,
          }).then(res => (res && Array.isArray(res.items) ? res.items : null))
        )
      : null;
    const cuerpo = S.pers.total === 0
      ? vacio("user", "Sin fotos con estos filtros",
          "Limpia los filtros o vuelve a todas las personas.")
      : (vHtmlPers || (
          (construirMasonryPersona(S.pers.items, W) ||
            `<div class="masonry" id="grid-persona">${S.pers.items.map(figFoto).join("")}</div>`) +
          (S.pers.items.length < S.pers.total
            ? sentinelHtml("persona", "pers-mas", S.pers.total - S.pers.items.length, "archivos")
            : "")
        ));
    const pCacheAb = Array.isArray(S.pers.listaCache)
      ? S.pers.listaCache.find(x => Number(x.id) === Number(pAb.id))
      : null;
    const todosBlurPers = S.pers.items.length > 0
      ? (pCacheAb ? !!pCacheAb.blur18 : S.pers.items.every(it => !!it.blur18))
      : !!(pCacheAb && pCacheAb.blur18);
    contAb.innerHTML =
      `<div class="greet carp-head"><div class="gtext">` +
      `<div class="carp-crumb"><button class="mini" data-accion="pers-volver">${ic("chevl")} Todas las personas</button>` +
      `<span class="cnt-pill">${num(S.pers.total)} foto${S.pers.total === 1 ? "" : "s"} / vídeo${S.pers.total === 1 ? "" : "s"}</span></div>` +
      `<h1>${esc(pAb.nombre)}</h1>` +
      `<p>Selecciona fotos para cambiarlas a otra persona, quitarlas de «${esc(pAb.nombre)}» o descartarlas como «no es persona».</p></div>` +
      `<div class="row-der">` +
      `<button class="btn sm" data-accion="persona-renombrar" data-id="${pAb.id}" data-n="${esc(pAb.nombre)}">${ic("edit")} Renombrar</button>` +
      `<button class="btn sm" data-accion="persona-fusionar" data-id="${pAb.id}" data-n="${esc(pAb.nombre)}">${ic("people")} Fusionar</button>` +
      `<button class="btn sm" data-accion="pers-abierta-blur18" data-id="${pAb.id}" data-n="${esc(pAb.nombre)}" aria-pressed="${todosBlurPers ? "true" : "false"}" title="Aplicar o quitar blur +18 en todas las fotos y vídeos de esta persona (Ctrl+Z para deshacer)">${ic("eye")} ${todosBlurPers ? "Quitar blur" : "Blur +18"}</button>` +
      `<button class="btn sm danger" data-accion="pers-abierta-no-persona" data-id="${pAb.id}" data-n="${esc(pAb.nombre)}" title="Descarta todos sus rostros como falsos positivos para que no vuelva a aparecer (Ctrl+Z para deshacer)">${ic("x")} No es persona</button>` +
      `<span class="dd"><button class="btn sm dd-btn" data-accion="dd-orden" aria-haspopup="menu" aria-expanded="false" title="Más acciones sobre esta persona" aria-label="Más acciones sobre ${esc(pAb.nombre)}">${ic("chev")}</button>` +
      `<div class="dd-menu" role="menu" hidden>` +
      `<button class="dd-opt danger" role="menuitem" data-accion="persona-borrar" data-id="${pAb.id}" data-n="${esc(pAb.nombre)}" title="Borra el nombre/grupo dejando los rostros sin asignar para volver a agruparlos (sus fotos nunca se borran)">${ic("trash")} Desagrupar (dejar sin nombre)</button>` +
      `</div></span>` +
      `</div></div>` +
      `<div class="filtros">` +
      `<button class="chip ${pf.favorito ? "on" : ""}" data-accion="pers-fil-fav">${ic("heart")} Favoritas</button>` +
      `<button class="chip ${pf.video ? "on" : ""}" data-accion="pers-fil-video">${ic("film")} Vídeos</button>` +
      `<button class="chip ${pf.imagen ? "on" : ""}" data-accion="pers-fil-imagen">${ic("image")} Imágenes</button>` +
      ordSel +
      `<button class="chip ${S.modoSel ? "on" : ""}" data-accion="modo-sel" title="Seleccionar fotos o vídeos">${ic("check")} Seleccionar</button>` +
      `</div>` +
      (S.pers.total > 0 ? sliderTamHtml("Tamaño de las miniaturas", true) : "") +
      cuerpo;
    pintaSel();
    pintaSelPers();
    cablearSliderTam(contAb);
    if (!($("#grid-persona") && window.VisionAIScroll && window.VisionAIScroll.esScrollGrid($("#grid-persona")))) {
      actualizarReservaScroll(contAb, "grid-persona", S.pers.items.length, S.pers.total, true);
      observarScrollInfinito(contAb);
    } else {
      soltarScrollInfinito();
      window.VisionAIScroll.actualizar(contAb, true);
    }
    observarThumbs(contAb);
    return;
  }

  // Si el índice de Personas ya está montado y no está marcado sucio, reutilizarlo
  // sin re-serializar ni re-pintar miles de tarjetas al cambiar de pestaña.
  const contIndPrev = $("#persIndiceVista");
  const contAbPrev = $("#persAbiertaVista");
  const suciaPers = !!(S.vistasSucias && S.vistasSucias.has("personas"));
  if (!suciaPers && contIndPrev && contIndPrev.children && contIndPrev.children.length > 0
      && Array.isArray(S.pers.listaCache) && S.pers.listaCache.length > 0) {
    if (contAbPrev) contAbPrev.hidden = true;
    contIndPrev.hidden = false;
    pintaSelPers();
    if (window.VisionAIVirtual) window.VisionAIVirtual.actualizarVista(contIndPrev, true);
    return;
  }

  const personas = await safe("personas_lista") || [];
  if (!vigente()) return;
  S.pers.listaCache = personas;
  const vivos = new Set(personas.map(p => p.id));
  S.persSel = new Set(Array.from(S.persSel).filter(id => vivos.has(id)));
  const filtradas = _filtrarListaPersonas(personas);
  const nConNombre = personas.filter(p => !p.anonyma).length;
  const nSinNombre = personas.length - nConNombre;
  const cuerpoPersonas = personas.length
    ? (filtradas.length
        ? (window.VisionAIVirtual
            ? window.VisionAIVirtual.crearHtmlGridUniforme("personas-grid", filtradas, _tarjetaPersonaHtml, 36, "grid-cards")
            : `<div class="grid-cards">${filtradas.map(_tarjetaPersonaHtml).join("")}</div>`)
        : vacio("search", "Sin coincidencias",
            "No hay personas que coincidan con ese filtro o búsqueda.",
            `<button class="btn sm" data-accion="pers-filtro-limpiar">Mostrar todas</button>`))
    : vacio("people", "Sin personas todavía",
        /* F2: buffalo_l pasa al title del botón (el texto visible dice la
           acción, no el modelo). */
        "Pulsa «Detectar rostros» para analizar tus fotos y vídeos localmente y agrupar caras automáticamente.",
        `<button class="btn pri" data-accion="personas-detectar" title="Escanea con el detector de rostros buffalo_l en local y agrupa las caras nuevas">${ic("search")} Detectar rostros ahora</button>`);
  const filtroAct = S.pers.filtro || "todas";
  const busqBarHtml = personas.length
    ? `<div class="pers-busq-bar">` +
      `<div class="pers-busq-inp">${ic("search")}<input id="persBusqInput" type="search" value="${esc(S.pers.q || "")}" placeholder="Buscar personas…" aria-label="Buscar personas por nombre o número"></div>` +
      `<div class="pers-busq-chips">` +
      `<button class="chip ${filtroAct === "todas" ? "on" : ""}" data-accion="pers-filtro-tipo" data-v="todas">Todas (${num(personas.length)})</button>` +
      `<button class="chip ${filtroAct === "con_nombre" ? "on" : ""}" data-accion="pers-filtro-tipo" data-v="con_nombre">Con nombre (${num(nConNombre)})</button>` +
      `<button class="chip ${filtroAct === "sin_nombre" ? "on" : ""}" data-accion="pers-filtro-tipo" data-v="sin_nombre">Sin nombre (${num(nSinNombre)})</button>` +
      `<span class="mu pers-filtro-cnt" id="persFiltroCnt">${filtradas.length === personas.length ? `${num(personas.length)} persona${personas.length === 1 ? "" : "s"}` : `${num(filtradas.length)} de ${num(personas.length)}`}</span>` +
      `</div></div>`
    : "";
  sec.innerHTML =
    `<div id="persIndiceVista">` +
    `<div class="greet pers-head"><div class="gtext"><h1>Personas</h1>` +
    `<p>Haz clic en una persona para ver sus fotos y vídeos, o pulsa Seleccionar para fusionar o descartar en lote.</p></div>` +
    `<div class="pers-actions">` +
    (personas.length ? `<button class="chip ${S.pers.modoSel ? "on" : ""}" data-accion="pers-modo-sel" title="Seleccionar una o varias personas para fusionar o marcar «no son personas»">${ic("check")} Seleccionar</button>` : "") +
    /* F13: el «Deshacer» de esta toolbar repetía el que ya vive en la topbar y
       en la selbar (mismo glifo i-undo en 3 sitios) → se quita de aquí; la
       selbar de personas lo conserva para las correcciones en lote. */
    `<button class="btn pri" data-accion="personas-detectar" title="Escanea fotos y vídeos con buffalo_l en local y agrupa los rostros nuevos">${ic("search")} Detectar rostros</button>` +
    `<button class="btn" data-accion="persona-nueva">${ic("plus")} Nueva</button>` +
    `<span class="dd"><button class="btn dd-btn" data-accion="dd-orden" aria-haspopup="menu" aria-expanded="false" title="Herramientas avanzadas de agrupación">${ic("sparkles")} Más ${ic("chev")}</button>` +
    `<div class="dd-menu" role="menu" hidden>` +
    `<button class="dd-opt" data-accion="reorganizar-rostros" role="menuitem" title="Separa intrusos en personas grandes y fusiona anónimas duplicadas sin tocar decisiones manuales">${ic("sparkles")} Reorganizar rostros</button>` +
    `<button class="dd-opt" data-accion="agrupar-rostros" role="menuitem" title="Agrupa rostros detectados que aún no tienen persona asignada">${ic("people")} Agrupar pendientes</button>` +
    `</div></span>` +
    `</div></div>` +
    busqBarHtml +
    (personas.length ? sliderTamHtml("Tamaño de las tarjetas de personas") : "") +
    `<div id="persGridZona">${cuerpoPersonas}</div>` +
    `</div>` +
    `<div id="persAbiertaVista" hidden></div>`;
  const contIndPers = $("#persIndiceVista");
  const inpBusq = $("#persBusqInput");
  if (inpBusq) {
    let tBusq = null;
    inpBusq.addEventListener("input", () => {
      S.pers.q = inpBusq.value;
      clearTimeout(tBusq);
      tBusq = setTimeout(() => _aplicarFiltroPersonasEnSitio(), 90);
    });
  }
  cablearSliderTam(contIndPers);
  pintaSelPers();
  if (window.VisionAIVirtual && contIndPers) window.VisionAIVirtual.actualizarVista(contIndPers, true);
}

async function cargarMasPersona() {
  if (S.vista !== "personas" || !S.pers.abierta || paginaPersona || S.pers.items.length >= S.pers.total) return;
  paginaPersona = true;
  try {
    const pf = S.pers.filtros;
    const r = await safe("listar", {
      persona_id: S.pers.abierta.id,
      favorito: !!pf.favorito,
      video: !!pf.video,
      imagen: !!pf.imagen,
      orden: pf.orden || "recientes",
      limite: loteParaScroll(),
      offset: S.pers.items.length,
      omitir_total: true,
      cursor: _cursorParaLista(S.pers.items, pf.orden),
    });
    if (!r || S.vista !== "personas" || !S.pers.abierta) return;
    const nuevos = r.items || [];
    const grid = $("#grid-persona");
    if (!grid || !nuevos.length) return;
    S.pers.items = S.pers.items.concat(nuevos);
    for (const it of nuevos) S.itemsPorId.set(it.id, it);
    const enColumnas = esModoColumnas(grid) && anadirAColumnasPersona(grid, nuevos);
    if (!enColumnas) anadirBloqueLote(grid, nuevos);
    const padre = grid.parentElement;
    const viejo = padre && padre.querySelector && padre.querySelector(".row-c");
    if (viejo && viejo.remove) viejo.remove();
    const reserva = padre && padre.querySelector && padre.querySelector(":scope > .scroll-reserva");
    if (S.pers.items.length < S.pers.total && padre) {
      const resto = document.createElement("div");
      resto.className = "row-c scroll-sentinel";
      if (resto.dataset) resto.dataset.sentinel = "persona";
      resto.innerHTML = `<button class="btn sm ghost" data-accion="pers-mas">Cargando más… (${num(S.pers.total - S.pers.items.length)} archivos restantes)</button>`;
      if (reserva) padre.insertBefore(resto, reserva);
      else padre.appendChild(resto);
    }
    const contAb = $("#persAbiertaVista") || $("#v-personas");
    actualizarReservaScroll(contAb, "grid-persona", S.pers.items.length, S.pers.total, false);
    observarScrollInfinito(contAb, true);
    if (nuevos.length && S.pers.items.length < S.pers.total) programarCatchupScroll();
  } finally {
    paginaPersona = false;
  }
}
