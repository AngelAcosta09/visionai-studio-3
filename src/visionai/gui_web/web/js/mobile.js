"use strict";
/* ============================================================================
   Saturn Mobile 2.0 — Shell y motor nativo móvil (web/js/mobile.js)
   Se activa automáticamente cuando innerWidth <= 768 px sin alterar escritorio:
     - Barra superior nativa contextual (#mobAppBar) con título, botón atrás
       en sub-vistas, búsqueda desplegable y cabecera de selección (SIN deshacer).
     - Barra inferior nativa de 5 pestañas (#mobileTabBar) + hoja «Más».
     - Motor de Action Sheets nativos (#mobileActionSheet) que reemplaza todos
       los menús desplegables de escritorio (.dd-menu, #selMenu, acciones de
       tarjetas y herramientas de página) por hojas táctiles de 48 px.
     - Visor móvil de cine con barra rápida inferior, modo inmersivo al tocar,
       zoom 2.2× al doble toque y gestos interactivos (swipe ←/→, ↓ cerrar, ↑ info).
     - Cola de GPU de Mejorar IA espejada en línea dentro de #v-mejorar.
   ==========================================================================*/

(function (global) {
  if (typeof window === "undefined" || typeof document === "undefined") return;

  const MOBILE_BP = 768;
  let _activo = false;
  let _sheetAbierta = false;
  let _actSheetAbierta = false;
  let _visorInfoAbierto = false;
  let _busquedaAbierta = false;
  let _instalado = false;
  let _actSheetCb = null;
  let _zoomNivel = 1;
  let _panX = 0;
  let _panY = 0;
  let _suprimirClickHasta = 0;

  const _ic = (n, cls = "ic") => `<svg class="${cls}" aria-hidden="true"><use href="#i-${n}"/></svg>`;
  const _esc = s => String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const _num = n => {
    try { return Number(n || 0).toLocaleString("es-ES"); } catch (_) { return String(n || 0); }
  };

  function esMovil() {
    try {
      return Number(window.innerWidth || 1200) <= MOBILE_BP;
    } catch (_) {
      return false;
    }
  }

  /* Dispara una acción existente de Saturn reutilizando exactamente su lógica */
  function _dispararAccion(accion, dataset) {
    if (!accion) return;
    if (typeof global.manejarAccion === "function") {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.dataset.accion = accion;
      if (dataset) {
        Object.keys(dataset).forEach(k => {
          if (dataset[k] != null) btn.dataset[k] = String(dataset[k]);
        });
      }
      global.manejarAccion(btn);
      return;
    }
    const exist = document.querySelector(`[data-accion="${accion}"]`);
    if (exist && typeof exist.click === "function") exist.click();
  }

  /* ==================== CREACIÓN DEL SHELL MÓVIL ==================== */
  function _asegurarShellMovil() {
    if (!document.body) return;

    // 1) Barra superior nativa (#mobAppBar) dentro de .col-mid antes de #mid
    if (!document.getElementById("mobAppBar")) {
      const colMid = document.querySelector(".col-mid");
      const mid = document.getElementById("mid");
      if (colMid) {
        const bar = document.createElement("header");
        bar.id = "mobAppBar";
        bar.className = "mob-appbar";
        bar.innerHTML =
          `<div class="mob-ab-main" id="mobAbMain">` +
            `<div class="mob-ab-left" id="mobAbLeft"></div>` +
            `<div class="mob-ab-right" id="mobAbRight"></div>` +
          `</div>` +
          `<div class="mob-ab-search" id="mobAbSearch" hidden>` +
            `<div class="mob-search-field">` +
              `${_ic("search")}` +
              `<input id="mobSearchInput" type="search" placeholder="Buscar…" autocomplete="off" spellcheck="false">` +
              `<button type="button" class="mob-search-clear" id="mobSearchClear" hidden aria-label="Limpiar búsqueda">${_ic("x")}</button>` +
            `</div>` +
            `<button type="button" class="mob-search-cancel" id="mobSearchCancel">Cancelar</button>` +
          `</div>` +
          `<div class="mob-ab-sel" id="mobAbSel" hidden>` +
            `<button type="button" class="mob-ab-btn" id="mobSelExit" aria-label="Salir de selección">${_ic("x")}</button>` +
            `<span class="mob-sel-title" id="mobSelTitle">0 seleccionados</span>` +
            `<button type="button" class="mob-ab-pill" id="mobSelAll">Todo</button>` +
          `</div>`;
        if (mid && mid.parentElement === colMid) colMid.insertBefore(bar, mid);
        else colMid.prepend(bar);

        _cablearAppBar(bar);
      }
    }

    // 2) Barra inferior de 5 pestañas (#mobileTabBar)
    if (!document.getElementById("mobileTabBar")) {
      const nav = document.createElement("nav");
      nav.id = "mobileTabBar";
      nav.className = "mob-tabbar";
      nav.setAttribute("aria-label", "Navegación móvil");
      nav.innerHTML =
        `<button type="button" class="mob-tab on" data-mob-vista="galeria"><span class="mob-tab-ic">${_ic("grid")}</span><span>Galería</span></button>` +
        `<button type="button" class="mob-tab" data-mob-vista="albumes"><span class="mob-tab-ic">${_ic("book")}</span><span>Álbumes</span></button>` +
        `<button type="button" class="mob-tab" data-mob-vista="personas"><span class="mob-tab-ic">${_ic("people")}</span><span>Personas</span></button>` +
        `<button type="button" class="mob-tab" data-mob-vista="carpetas"><span class="mob-tab-ic">${_ic("folder")}</span><span>Carpetas</span></button>` +
        `<button type="button" class="mob-tab" data-mob-more="1"><span class="mob-tab-ic">${_ic("menu")}</span><span>Más</span><i class="mob-dot" id="mobMoreDot" hidden></i></button>`;
      document.body.appendChild(nav);

      nav.addEventListener("click", ev => {
        const b = ev.target && ev.target.closest ? ev.target.closest("button") : null;
        if (!b) return;
        if (b.dataset.mobMore === "1") {
          toggleMoreSheet();
          return;
        }
        const v = b.dataset.mobVista;
        if (v && typeof global.go === "function") {
          cerrarMoreSheet();
          cerrarActionSheet();
          _cerrarBusquedaMovil(false);
          // B02 (§9): re-pulsar la pestaña activa vuelve a la pantalla base de su categoría.
          const vistaActual = (global.S && global.S.vista) || "";
          if (v === vistaActual && typeof global.volverRaizVista === "function") {
            global.volverRaizVista(v);
            return;
          }
          global.go(v);
        }
      });
    }

    // 3) Hoja «Más» (#mobileMoreSheet)
    if (!document.getElementById("mobileMoreSheet")) {
      const scrim = document.createElement("div");
      scrim.id = "mobileMoreSheet";
      scrim.className = "mob-sheet-scrim";
      scrim.hidden = true;
      scrim.innerHTML =
        `<div class="mob-sheet" role="dialog" aria-modal="true" aria-label="Más secciones">` +
          `<div class="mob-sheet-handle" aria-hidden="true"></div>` +
          `<div class="mob-sheet-head">` +
            `<div class="mob-sheet-brand"><span class="orb-sm" aria-hidden="true"></span><div><b>Saturn</b><span id="mobMoreSub">Biblioteca</span></div></div>` +
            `<button type="button" class="mob-sheet-close" data-mob-cerrar="1" aria-label="Cerrar">${_ic("x")}</button>` +
          `</div>` +
          `<div class="mob-sheet-grid">` +
            `<button type="button" class="mob-sheet-item" data-mob-vista="duplicados">${_ic("copy")}<span>Duplicados</span><em class="mob-cnt" id="mobCntDups"></em></button>` +
            `<button type="button" class="mob-sheet-item" data-mob-vista="mejorar">${_ic("sparkles")}<span>Mejorar IA</span><em class="mob-cnt" id="mobCntMej"></em></button>` +
            `<button type="button" class="mob-sheet-item" data-mob-vista="papelera">${_ic("trash")}<span>Papelera</span><em class="mob-cnt" id="mobCntPap"></em></button>` +
            `<button type="button" class="mob-sheet-item" data-mob-vista="informe">${_ic("chart")}<span>Informe</span></button>` +
            `<button type="button" class="mob-sheet-item" data-mob-vista="ajustes">${_ic("sliders")}<span>Ajustes</span></button>` +
          `</div>` +
          `<div class="mob-sheet-sec">` +
            `<div class="mob-sheet-sec-head">` +
              `<span class="lab">Apariencia</span>` +
              `<div class="mob-seg-modo" role="group" aria-label="Modo de color">` +
                `<button type="button" data-mob-modo="claro">${_ic("sun")} Claro</button>` +
                `<button type="button" data-mob-modo="oscuro">${_ic("moon")} Oscuro</button>` +
              `</div>` +
            `</div>` +
            `<div class="mob-sheet-temas">` +
              `<button type="button" class="chip" data-mob-tema="aurora">Aurora</button>` +
              `<button type="button" class="chip" data-mob-tema="vaporwave">Vaporwave</button>` +
              `<button type="button" class="chip" data-mob-tema="neu">Neumorphism</button>` +
              `<button type="button" class="chip" data-mob-tema="hneu">Horror Neo</button>` +
              `<button type="button" class="chip" data-mob-tema="hyperglass">HyperGlass</button>` +
            `</div>` +
          `</div>` +
          `<div class="mob-sheet-foot" id="mobSheetFoot"></div>` +
        `</div>`;
      document.body.appendChild(scrim);

      scrim.addEventListener("click", ev => {
        if (ev.target === scrim) { cerrarMoreSheet(); return; }
        const btn = ev.target && ev.target.closest ? ev.target.closest("button") : null;
        if (!btn) return;
        if (btn.dataset.mobCerrar === "1") { cerrarMoreSheet(); return; }
        if (btn.dataset.mobVista && typeof global.go === "function") {
          const v = btn.dataset.mobVista;
          cerrarMoreSheet();
          _cerrarBusquedaMovil(false);
          // B02 (§9): igual que la barra inferior — re-pulsar la vista activa vuelve a su base.
          const vistaActual = (global.S && global.S.vista) || "";
          if (v === vistaActual && typeof global.volverRaizVista === "function") {
            global.volverRaizVista(v);
            return;
          }
          global.go(v);
          return;
        }
        if (btn.dataset.mobModo && typeof global.setModo === "function") {
          global.setModo(btn.dataset.mobModo);
          sincronizar();
          return;
        }
        if (btn.dataset.mobTema && typeof global.setTema === "function") {
          global.setTema(btn.dataset.mobTema);
          sincronizar();
          return;
        }
        if (btn.dataset.mobUpload === "1") {
          cerrarMoreSheet();
          _abrirSubidaMovil();
          return;
        }
        if (btn.dataset.mobLogout === "1" && global.SaturnRemote) {
          cerrarMoreSheet();
          global.SaturnRemote.desconectar();
        }
      });
    }

    // 4) Action Sheet universal (#mobileActionSheet)
    if (!document.getElementById("mobileActionSheet")) {
      const sc = document.createElement("div");
      sc.id = "mobileActionSheet";
      sc.className = "mob-sheet-scrim";
      sc.hidden = true;
      sc.innerHTML =
        `<div class="mob-sheet" role="dialog" aria-modal="true" aria-label="Opciones">` +
          `<div class="mob-sheet-handle" aria-hidden="true"></div>` +
          `<div class="mob-act-head" id="mobActHead" hidden><b id="mobActTit"></b><span id="mobActSub"></span></div>` +
          `<div class="mob-act-list" id="mobActList"></div>` +
          `<button type="button" class="mob-act-cancel" data-mob-act-cerrar="1">Cancelar</button>` +
        `</div>`;
      document.body.appendChild(sc);

      sc.addEventListener("click", ev => {
        if (ev.target === sc) { cerrarActionSheet(); return; }
        const b = ev.target && ev.target.closest ? ev.target.closest("button") : null;
        if (!b) return;
        if (b.dataset.mobActCerrar === "1") { cerrarActionSheet(); return; }
        const idx = Number(b.dataset.mobActIdx);
        const cb = _actSheetCb;
        cerrarActionSheet();
        if (typeof cb === "function" && !Number.isNaN(idx)) cb(idx);
      });
    }
  }

  let _mobSearchTimer = null;
  let _focoPrevioMoreSheet = null;
  let _focoPrevioActSheet = null;

  function _enfocarPrimero(root) {
    if (!root || typeof root.querySelector !== "function") return;
    const el = root.querySelector('button:not([disabled]):not([hidden]), input:not([disabled]):not([hidden]), [tabindex]:not([tabindex="-1"])');
    if (el && typeof el.focus === "function") {
      try { el.focus(); } catch (_) {}
    }
  }

  function _restaurarFocoSheet(el) {
    if (el && el.isConnected !== false && typeof el.focus === "function") {
      try { el.focus(); } catch (_) {}
    }
  }

  /* ==================== ACTION SHEET UNIVERSAL ==================== */
  function abrirActionSheet(cfg) {
    _asegurarShellMovil();
    const sc = document.getElementById("mobileActionSheet");
    const head = document.getElementById("mobActHead");
    const tit = document.getElementById("mobActTit");
    const sub = document.getElementById("mobActSub");
    const list = document.getElementById("mobActList");
    if (!sc || !list) return;

    const items = (cfg && cfg.items) || [];
    if (!items.length) return;

    if (head) {
      const hayHead = Boolean(cfg && (cfg.titulo || cfg.subtitulo));
      head.hidden = !hayHead;
      if (tit) tit.textContent = (cfg && cfg.titulo) || "";
      if (sub) sub.textContent = (cfg && cfg.subtitulo) || "";
    }

    const callbacks = [];
    list.innerHTML = items.map(it => {
      if (it.grupo) {
        return `<div class="mob-act-grp">${_esc(it.grupo)}</div>`;
      }
      const idx = callbacks.length;
      callbacks.push(it.onClick);
      const cls = `mob-act-row${it.activo ? " on" : ""}${it.peligro ? " danger" : ""}`;
      const ico = it.icono ? _ic(it.icono) : "";
      const chk = it.activo ? _ic("check", "ic mob-act-chk") : "";
      return `<button type="button" class="${cls}" data-mob-act-idx="${idx}">${ico}<span>${_esc(it.texto || "")}</span>${chk}</button>`;
    }).join("");

    _actSheetCb = i => {
      const fn = callbacks[i];
      if (typeof fn === "function") fn();
    };
    _focoPrevioActSheet = document.activeElement || null;
    _actSheetAbierta = true;
    sc.hidden = false;
    sc.classList.add("on");
    _enfocarPrimero(sc);
  }

  function cerrarActionSheet() {
    _actSheetAbierta = false;
    _actSheetCb = null;
    const sc = document.getElementById("mobileActionSheet");
    if (sc) {
      sc.classList.remove("on");
      sc.hidden = true;
    }
    const prev = _focoPrevioActSheet;
    _focoPrevioActSheet = null;
    _restaurarFocoSheet(prev);
  }

  /* Convierte cualquier .dd-menu de Saturn en un Action Sheet móvil nativo */
  function _abrirMenuComoSheet(menuEl, titulo) {
    if (!menuEl) return false;
    const items = [];
    Array.from(menuEl.children).forEach(ch => {
      if (ch.hidden) return;
      if (ch.classList && ch.classList.contains("dd-grp")) {
        items.push({ grupo: (ch.textContent || "").trim() });
        return;
      }
      if (ch.classList && ch.classList.contains("dd-opt")) {
        const useEl = ch.querySelector("svg use");
        let ico = "";
        if (useEl) {
          const hr = useEl.getAttribute("href") || "";
          if (hr.startsWith("#i-")) ico = hr.slice(3);
        }
        const activo = ch.classList.contains("on");
        const texto = (ch.textContent || "").trim();
        const peligro = ch.classList.contains("danger") || /quitar|borrar|eliminar|rechazar|no pertenece/i.test(texto);
        items.push({
          texto,
          icono: ico && ico !== "check" ? ico : "",
          activo,
          peligro,
          onClick: () => ch.click(),
        });
      }
    });
    if (!items.length) return false;
    abrirActionSheet({ titulo: titulo || "Opciones", items });
    return true;
  }

  /* ==================== BARRA SUPERIOR Y BÚSQUEDA ==================== */
  function _valorBusquedaVista() {
    const S = global.S || {};
    const v = S.vista || "galeria";
    if (v === "personas") return (S.pers && S.pers.q) || "";
    if (v === "carpetas") return (S.fm && S.fm.q) || "";
    return (S.filtros && S.filtros.q) || "";
  }

  function _aplicarBusquedaVista(val) {
    const S = global.S || {};
    const v = S.vista || "galeria";
    if (v === "personas") {
      const inp = document.getElementById("persBusqInput");
      if (inp) {
        inp.value = val;
        inp.dispatchEvent(new Event("input", { bubbles: true }));
      }
      return;
    }
    if (v === "carpetas") {
      if (S.fm) S.fm.q = val;
      const inp = document.getElementById("fmQ");
      if (inp) {
        inp.value = val;
        inp.dispatchEvent(new Event("input", { bubbles: true }));
      } else if (typeof global.fmCargar === "function") {
        global.fmCargar(null, false);
      }
      return;
    }
    const qDesk = document.getElementById("q");
    if (qDesk) qDesk.value = val;
    if (global.S && global.S.filtros) {
      global.S.filtros.q = val.trim();
      if (global.S.vista !== "galeria" && typeof global.go === "function") {
        global.go("galeria", global.S.filtros, null);
      } else if (typeof global.renderVista === "function") {
        global.renderVista();
      }
    }
  }

  function cancelarBusquedaPendiente() {
    clearTimeout(_mobSearchTimer);
    _mobSearchTimer = null;
  }

  function _abrirBusquedaMovil() {
    _busquedaAbierta = true;
    const S = global.S || {};
    const v = S.vista || "galeria";
    const inp = document.getElementById("mobSearchInput");
    const clr = document.getElementById("mobSearchClear");
    const ph = v === "personas"
      ? "Buscar persona…"
      : (v === "carpetas" ? "Filtrar en esta carpeta…" : "Buscar fotos, temática, persona…");
    if (inp) {
      inp.placeholder = ph;
      inp.value = _valorBusquedaVista();
      if (clr) clr.hidden = !inp.value;
    }
    _pintarAppBar();
    if (inp) setTimeout(() => { try { inp.focus(); } catch (_) {} }, 30);
  }

  function _cerrarBusquedaMovil(limpiarTexto) {
    cancelarBusquedaPendiente();
    if (limpiarTexto && _valorBusquedaVista()) {
      _aplicarBusquedaVista("");
    }
    _busquedaAbierta = false;
    _pintarAppBar();
  }

  function _cablearAppBar(bar) {
    const inp = bar.querySelector("#mobSearchInput");
    const clr = bar.querySelector("#mobSearchClear");
    const cancel = bar.querySelector("#mobSearchCancel");
    const selExit = bar.querySelector("#mobSelExit");
    const selAll = bar.querySelector("#mobSelAll");

    if (inp) {
      inp.addEventListener("input", () => {
        if (clr) clr.hidden = !inp.value;
        clearTimeout(_mobSearchTimer);
        _mobSearchTimer = setTimeout(() => {
          _mobSearchTimer = null;
          _aplicarBusquedaVista(inp.value);
        }, 220);
      });
      inp.addEventListener("keydown", ev => {
        if (ev.key === "Escape") _cerrarBusquedaMovil(false);
        if (ev.key === "Enter") {
          cancelarBusquedaPendiente();
          _aplicarBusquedaVista(inp.value);
          inp.blur();
        }
      });
    }
    if (clr) {
      clr.addEventListener("click", () => {
        if (inp) { inp.value = ""; inp.focus(); }
        clr.hidden = true;
        _aplicarBusquedaVista("");
      });
    }
    if (cancel) {
      cancel.addEventListener("click", () => _cerrarBusquedaMovil(true));
    }
    if (selExit) {
      selExit.addEventListener("click", () => _salirSeleccionActual());
    }
    if (selAll) {
      selAll.addEventListener("click", () => _seleccionarTodoActual());
    }

    bar.addEventListener("click", ev => {
      const b = ev.target && ev.target.closest ? ev.target.closest("button[data-mob-ab]") : null;
      if (!b) return;
      const act = b.dataset.mobAb;
      if (act === "buscar") { _abrirBusquedaMovil(); return; }
      if (act === "subir") { _abrirSubidaMovil(); return; }
      if (act === "atras") { _volverSubvista(); return; }
      if (act === "sel") { _alternarModoSelActual(); return; }
      if (act === "orden") { _abrirOrdenActual(); return; }
      if (act === "mas") { _abrirMenuPaginaActual(); return; }
      if (act === "nuevo-album") { _dispararAccion("album-nuevo"); return; }
      if (act === "nueva-persona") { _dispararAccion("persona-nueva"); return; }
      if (act === "nueva-carpeta") { _dispararAccion("fm-nueva-carpeta"); return; }
      if (act === "vaciar-pap") { _dispararAccion("papelera-vaciar"); return; }
      if (act === "modo-color") {
        const tgl = document.getElementById("tglModo");
        if (tgl) tgl.click();
        return;
      }
    });
  }

  function _estadoSeleccionActual() {
    const S = global.S || {};
    const v = S.vista || "galeria";
    if (v === "personas" && !(S.pers && S.pers.abierta)) {
      const n = S.persSel ? S.persSel.size : 0;
      return { activo: Boolean((S.pers && S.pers.modoSel) || n > 0), n, pal: n === 1 ? "persona" : "personas" };
    }
    if (v === "albumes" && !(S.alb && S.alb.abierto)) {
      const n = (S.alb && S.alb.sel) ? S.alb.sel.size : 0;
      return { activo: Boolean((S.alb && S.alb.modoSel) || n > 0), n, pal: n === 1 ? "álbum" : "álbumes" };
    }
    if (v === "carpetas") {
      const fm = S.fm || {};
      const nd = fm.selDirs ? fm.selDirs.size : 0;
      const nf = fm.sel ? fm.sel.size : 0;
      const tot = nd + nf;
      return { activo: Boolean(fm.modoSel || tot > 0), n: tot, pal: tot === 1 ? "seleccionado" : "seleccionados" };
    }
    if (v === "galeria" || v === "papelera" || (v === "albumes" && S.alb && S.alb.abierto) || (v === "personas" && S.pers && S.pers.abierta)) {
      const n = S.sel ? S.sel.size : 0;
      return { activo: Boolean(S.modoSel || n > 0), n, pal: n === 1 ? "seleccionado" : "seleccionados" };
    }
    return { activo: false, n: 0, pal: "seleccionados" };
  }

  function _salirSeleccionActual() {
    const S = global.S || {};
    const v = S.vista || "galeria";
    if (v === "personas" && !(S.pers && S.pers.abierta)) {
      if (S.pers) S.pers.modoSel = false;
      _dispararAccion("pers-sel-limpiar");
    } else if (v === "albumes" && !(S.alb && S.alb.abierto)) {
      if (S.alb) S.alb.modoSel = false;
      _dispararAccion("album-sel-limpiar");
    } else if (v === "carpetas") {
      if (S.fm) { S.fm.modoSel = false; S.fm._modoManual = false; }
      _dispararAccion("fm-sel-limpiar");
    } else {
      S.modoSel = false;
      _dispararAccion("sel-limpiar");
    }
    sincronizar();
  }

  function _alternarModoSelActual() {
    const S = global.S || {};
    const v = S.vista || "galeria";
    if (v === "personas" && !(S.pers && S.pers.abierta)) _dispararAccion("pers-modo-sel");
    else if (v === "albumes" && !(S.alb && S.alb.abierto)) _dispararAccion("album-modo-sel");
    else if (v === "carpetas") _dispararAccion("fm-modo-sel");
    else _dispararAccion("modo-sel");
    setTimeout(sincronizar, 20);
  }

  function _seleccionarTodoActual() {
    const S = global.S || {};
    const v = S.vista || "galeria";
    if (v === "papelera") { _dispararAccion("pap-sel-todo"); return; }
    if (v === "albumes" && !(S.alb && S.alb.abierto)) { _dispararAccion("album-sel-todo"); return; }
    if (v === "carpetas") {
      const fm = S.fm || {};
      if (fm.selDirs && fm.selDirs.size > 0) _dispararAccion("fm-sel-todo-dirs");
      else _dispararAccion("fm-sel-todo");
      return;
    }
    if (v === "personas" && !(S.pers && S.pers.abierta)) {
      const cards = document.querySelectorAll("#v-personas .pers-card[data-id]");
      cards.forEach(c => {
        const pid = Number(c.dataset.id);
        if (pid && S.persSel) S.persSel.add(pid);
      });
      if (typeof global.pintaSelPers === "function") global.pintaSelPers();
      sincronizar();
      return;
    }
    _dispararAccion("sel-todo");
  }

  function _volverSubvista() {
    const S = global.S || {};
    if (S.vista === "albumes" && S.alb && S.alb.abierto) { _dispararAccion("album-volver"); return; }
    if (S.vista === "personas" && S.pers && S.pers.abierta) { _dispararAccion("pers-volver"); return; }
    if (S.vista === "carpetas" && S.fm && S.fm.ruta) { _dispararAccion("fm-subir"); return; }
  }

  function _abrirOrdenActual() {
    const S = global.S || {};
    const sec = document.getElementById("v-" + (S.vista || "galeria"));
    if (!sec) return;
    const dd = sec.querySelector(".filtros .dd-menu") || sec.querySelector(".dd-menu");
    if (dd) _abrirMenuComoSheet(dd, "Ordenar por");
  }

  function _abrirMenuPaginaActual() {
    const S = global.S || {};
    const v = S.vista || "galeria";

    if (v === "albumes" && S.alb && S.alb.abierto) {
      const a = S.alb.abierto;
      abrirActionSheet({
        titulo: a.nombre,
        subtitulo: `${_num(S.alb.total || 0)} archivos`,
        items: [
          { texto: "Ordenar archivos…", icono: "sliders", onClick: () => _abrirOrdenActual() },
          { texto: "Seleccionar elementos", icono: "check", onClick: () => _alternarModoSelActual() },
          { texto: "Renombrar álbum", icono: "edit", onClick: () => _dispararAccion("album-renombrar", { id: a.id, n: a.nombre }) },
          { texto: "Eliminar álbum", icono: "trash", peligro: true, onClick: () => _dispararAccion("album-borrar", { id: a.id }) },
        ],
      });
      return;
    }

    if (v === "personas" && S.pers && S.pers.abierta) {
      const p = S.pers.abierta;
      abrirActionSheet({
        titulo: p.nombre,
        subtitulo: `${_num(S.pers.total || 0)} archivos`,
        items: [
          { texto: "Ordenar archivos…", icono: "sliders", onClick: () => _abrirOrdenActual() },
          { texto: "Seleccionar elementos", icono: "check", onClick: () => _alternarModoSelActual() },
          { texto: "Alternar blur +18 en esta persona", icono: "eye", onClick: () => _dispararAccion("pers-abierta-blur18", { id: p.id, n: p.nombre }) },
          { texto: "Renombrar persona", icono: "edit", onClick: () => _dispararAccion("persona-renombrar", { id: p.id, n: p.nombre }) },
          { texto: "Fusionar con otra persona…", icono: "people", onClick: () => _dispararAccion("persona-fusionar", { id: p.id, n: p.nombre }) },
          { texto: "Marcar «no es persona»", icono: "x", peligro: true, onClick: () => _dispararAccion("pers-abierta-no-persona", { id: p.id, n: p.nombre }) },
          { texto: "Desagrupar (dejar sin nombre)", icono: "trash", peligro: true, onClick: () => _dispararAccion("persona-borrar", { id: p.id, n: p.nombre }) },
        ],
      });
      return;
    }

    if (v === "personas") {
      abrirActionSheet({
        titulo: "Personas",
        items: [
          { texto: "Seleccionar personas", icono: "check", onClick: () => _alternarModoSelActual() },
          { texto: "Detectar rostros ahora", icono: "search", onClick: () => _dispararAccion("personas-detectar") },
          { texto: "Reorganizar rostros", icono: "sparkles", onClick: () => _dispararAccion("reorganizar-rostros") },
          { texto: "Agrupar pendientes", icono: "people", onClick: () => _dispararAccion("agrupar-rostros") },
          { texto: "Nueva persona", icono: "plus", onClick: () => _dispararAccion("persona-nueva") },
        ],
      });
      return;
    }

    if (v === "carpetas") {
      const fm = S.fm || {};
      const enCarp = Boolean(fm.ruta);
      const nom = (fm.datos && fm.datos.nombre) || "Carpetas";
      const items = [{ texto: "Seleccionar elementos", icono: "check", onClick: () => _alternarModoSelActual() }];
      if (enCarp) {
        items.push(
          { texto: "Nueva carpeta aquí", icono: "plus", onClick: () => _dispararAccion("fm-nueva-carpeta") },
          { texto: (fm.datos && fm.datos.blur18) ? "Quitar blur +18 de esta carpeta" : "Aplicar blur +18 a esta carpeta", icono: "eye", onClick: () => _dispararAccion("fm-blur18-carpeta-actual") },
          { texto: "Marcar carpeta con persona…", icono: "people", onClick: () => _dispararAccion("fm-persona-carpeta-actual") },
          { texto: "Renombrar carpeta", icono: "edit", onClick: () => _dispararAccion("fm-renombrar-actual") },
          { grupo: "Duplicados" },
          { texto: "Buscar duplicados aquí dentro", icono: "search", onClick: () => _dispararAccion("fm-dups-aqui") },
          { texto: "Buscar duplicados en otras carpetas", icono: "copy", onClick: () => _dispararAccion("fm-dups-carpeta") },
        );
      }
      items.push({ texto: "Actualizar vista", icono: "refresh", onClick: () => _dispararAccion("fm-refrescar") });
      abrirActionSheet({ titulo: nom, items });
      return;
    }

    if (v === "duplicados") {
      const items = [
        { texto: "Duplicados dentro de una carpeta…", icono: "folder", onClick: () => _dispararAccion("dups-carpeta-interna-elegir") },
        { texto: "De una carpeta en el resto…", icono: "copy", onClick: () => _dispararAccion("dups-carpeta-elegir") },
        { texto: "Excluir una carpeta…", icono: "minus", onClick: () => _dispararAccion("dups-excluir-carpeta") },
        { texto: "Reanalizar todo el catálogo", icono: "refresh", onClick: () => _dispararAccion("dups-analizar") },
      ];
      abrirActionSheet({ titulo: "Opciones de duplicados", items });
    }
  }

  function _pintarAppBar() {
    const bar = document.getElementById("mobAppBar");
    if (!bar) return;
    const S = global.S || {};
    const e = S.estado || {};
    const v = S.vista || "galeria";
    const sel = _estadoSeleccionActual();

    const mainEl = document.getElementById("mobAbMain");
    const srchEl = document.getElementById("mobAbSearch");
    const selEl = document.getElementById("mobAbSel");
    const leftEl = document.getElementById("mobAbLeft");
    const rightEl = document.getElementById("mobAbRight");

    const enSel = sel.activo;
    const enBusq = !enSel && _busquedaAbierta;

    bar.classList.toggle("mob-sel-on", enSel);
    bar.classList.toggle("mob-search-on", enBusq);
    if (document.body && document.body.classList) {
      document.body.classList.toggle("mob-en-sel", enSel && sel.n > 0);
    }

    if (mainEl) mainEl.hidden = enSel || enBusq;
    if (srchEl) srchEl.hidden = !enBusq;
    if (selEl) selEl.hidden = !enSel;

    if (enSel) {
      const ttl = document.getElementById("mobSelTitle");
      if (ttl) ttl.textContent = sel.n > 0 ? `${_num(sel.n)} ${sel.pal}` : "Toca para seleccionar";
      return;
    }
    if (enBusq) return;

    // Calcular título, subtítulo y botón atrás según la vista y sub-vista activa
    const esRem = Boolean(
      (e.servidor_remoto && e.servidor_remoto.remoto)
      || (global.SaturnRemote && global.SaturnRemote.esRemoto && global.SaturnRemote.esRemoto())
    );
    const nomSrv = (e.servidor_remoto && e.servidor_remoto.nombre) || "Servidor Saturn";

    let atras = false;
    let mostrarOrb = false;
    let titulo = "Saturn";
    let subtituloHtml = "";
    let botones = "";

    const hayQuery = Boolean(_valorBusquedaVista().trim());
    const puedeSubir = Boolean(
      esRem && !(e.servidor_remoto && e.servidor_remoto.solo_lectura)
      && global.SaturnRemote && typeof global.SaturnRemote.subirArchivos === "function"
    );
    const btnBuscar = `<button type="button" class="mob-ab-btn${hayQuery ? " on" : ""}" data-mob-ab="buscar" aria-label="Buscar">${_ic("search")}${hayQuery ? '<i class="mob-ab-dot"></i>' : ""}</button>`;
    const btnSubir = puedeSubir ? `<button type="button" class="mob-ab-btn" data-mob-ab="subir" aria-label="Subir fotos o vídeos">${_ic("upload")}</button>` : "";
    const btnSel = `<button type="button" class="mob-ab-btn" data-mob-ab="sel" aria-label="Seleccionar">${_ic("check")}</button>`;
    const btnMas = `<button type="button" class="mob-ab-btn" data-mob-ab="mas" aria-label="Más opciones">${_ic("dots")}</button>`;

    if (v === "galeria") {
      mostrarOrb = true;
      titulo = "Saturn";
      const tot = Number(S.total || e.total || 0);
      subtituloHtml = esRem
        ? `<i class="mob-live-dot"></i><span>${_esc(nomSrv)}${tot ? ` · ${_num(tot)}` : ""}</span>`
        : (tot ? `<span>${_num(tot)} archivos</span>` : "");
      botones =
        btnSubir +
        btnBuscar +
        `<button type="button" class="mob-ab-btn" data-mob-ab="orden" aria-label="Ordenar">${_ic("sliders")}</button>` +
        btnSel;
    } else if (v === "albumes") {
      if (S.alb && S.alb.abierto) {
        atras = true;
        titulo = S.alb.abierto.nombre || "Álbum";
        subtituloHtml = `<span>${_num(S.alb.total || 0)} archivos</span>`;
        botones = btnSel + btnMas;
      } else {
        titulo = "Álbumes";
        const na = (S.alb && S.alb.lista) ? S.alb.lista.length : Number(e.albumes || 0);
        subtituloHtml = na ? `<span>${_num(na)} álbum${na === 1 ? "" : "es"}</span>` : "";
        botones = `<button type="button" class="mob-ab-btn" data-mob-ab="nuevo-album" aria-label="Nuevo álbum">${_ic("plus")}</button>` + btnSel;
      }
    } else if (v === "personas") {
      if (S.pers && S.pers.abierta) {
        atras = true;
        titulo = S.pers.abierta.nombre || "Persona";
        subtituloHtml = `<span>${_num(S.pers.total || 0)} archivos</span>`;
        botones = btnSel + btnMas;
      } else {
        titulo = "Personas";
        const np = (S.pers && S.pers.listaCache) ? S.pers.listaCache.length : Number(e.personas || 0);
        subtituloHtml = np ? `<span>${_num(np)} persona${np === 1 ? "" : "s"}</span>` : "";
        botones = btnBuscar + `<button type="button" class="mob-ab-btn" data-mob-ab="nueva-persona" aria-label="Nueva persona">${_ic("plus")}</button>` + btnMas;
      }
    } else if (v === "carpetas") {
      const fm = S.fm || {};
      const d = fm.datos || {};
      const enSub = Boolean(fm.ruta && d.padre !== null && d.padre !== undefined);
      atras = enSub;
      titulo = d.nombre || "Carpetas";
      const res = d.resumen || {};
      const totA = Number(res.fotos || 0) + Number(res.videos || 0);
      const partes = [];
      if (res.carpetas) partes.push(`${_num(res.carpetas)} carp.`);
      if (totA) partes.push(`${_num(totA)} arch.`);
      subtituloHtml = partes.length ? `<span>${partes.join(" · ")}</span>` : "";
      botones =
        btnSubir +
        btnBuscar +
        (fm.ruta ? `<button type="button" class="mob-ab-btn" data-mob-ab="nueva-carpeta" aria-label="Nueva carpeta">${_ic("plus")}</button>` : "") +
        btnMas;
    } else if (v === "duplicados") {
      titulo = "Duplicados";
      const nd = (S.dups && S.dups.grupos) ? S.dups.grupos.length : Number(e.duplicados || 0);
      subtituloHtml = nd ? `<span>${_num(nd)} grupo${nd === 1 ? "" : "s"}</span>` : "";
      botones = btnMas;
    } else if (v === "mejorar") {
      titulo = "Mejorar IA";
      const gpu = (S.mej && S.mej.hw && S.mej.hw.gpu) || "";
      subtituloHtml = gpu ? `<span>${_esc(gpu)}</span>` : "";
    } else if (v === "papelera") {
      titulo = "Papelera";
      const np = Number(e.papelera || (S.pap && S.pap.total) || 0);
      subtituloHtml = np ? `<span>${_num(np)} elemento${np === 1 ? "" : "s"}</span>` : "<span>Vacía</span>";
      botones = np > 0
        ? btnSel + `<button type="button" class="mob-ab-pill danger" data-mob-ab="vaciar-pap">${_ic("trash")} Vaciar</button>`
        : "";
    } else if (v === "informe") {
      titulo = "Informe";
      subtituloHtml = `<span>Resumen del catálogo</span>`;
    } else if (v === "ajustes") {
      titulo = "Ajustes";
      subtituloHtml = esRem ? `<i class="mob-live-dot"></i><span>${_esc(nomSrv)}</span>` : `<span>Preferencias y servidor</span>`;
      const esClaro = document.body && document.body.classList.contains("light");
      botones = `<button type="button" class="mob-ab-btn" data-mob-ab="modo-color" aria-label="Cambiar modo claro/oscuro">${_ic(esClaro ? "moon" : "sun")}</button>`;
    }

    if (leftEl) {
      leftEl.innerHTML =
        (atras ? `<button type="button" class="mob-ab-btn" data-mob-ab="atras" aria-label="Volver">${_ic("back")}</button>` : "") +
        (mostrarOrb ? `<span class="orb-sm" aria-hidden="true"></span>` : "") +
        `<div class="mob-ab-titles"><h1 class="mob-ab-title">${_esc(titulo)}</h1><div class="mob-ab-sub">${subtituloHtml}</div></div>`;
    }
    if (rightEl) {
      rightEl.innerHTML = botones;
    }
  }

  /* ==================== SUBIDA DESDE MÓVIL ==================== */
  function _abrirSubidaMovil() {
    if (!global.SaturnRemote || typeof global.SaturnRemote.subirArchivos !== "function") return;
    let inp = document.getElementById("mobUploadInput");
    if (!inp) {
      inp = document.createElement("input");
      inp.type = "file";
      inp.id = "mobUploadInput";
      inp.accept = "image/*,video/*";
      inp.multiple = true;
      inp.hidden = true;
      document.body.appendChild(inp);
      inp.addEventListener("change", async () => {
        const files = inp.files ? Array.from(inp.files) : [];
        inp.value = "";
        if (!files.length) return;
        const S = global.S || {};
        const carpetaDest = (S.vista === "carpetas" && S.fm && S.fm.ruta) ? S.fm.ruta : "";
        if (typeof global.toast === "function") {
          global.toast(`Subiendo ${files.length} archivo${files.length === 1 ? "" : "s"} al servidor…`);
        }
        const r = await global.SaturnRemote.subirArchivos(files, carpetaDest);
        if (typeof global.toast === "function") {
          if (r && r.subidos > 0 && (!r.errores || !r.errores.length)) {
            global.toast(`${r.subidos} archivo${r.subidos === 1 ? "" : "s"} subido${r.subidos === 1 ? "" : "s"} a Saturn.`);
          } else if (r && r.subidos > 0) {
            global.toast(`${r.subidos} subido(s), ${r.errores.length} con error.`);
          } else {
            global.toast((r && r.errores && r.errores[0]) || "No se pudo subir ningún archivo.", true);
          }
        }
      });
    }
    inp.click();
  }

  /* ==================== HOJA «MÁS» ==================== */
  function cerrarMoreSheet() {
    _sheetAbierta = false;
    const sc = document.getElementById("mobileMoreSheet");
    if (sc) {
      sc.classList.remove("on");
      sc.hidden = true;
    }
    const prev = _focoPrevioMoreSheet;
    _focoPrevioMoreSheet = null;
    _restaurarFocoSheet(prev);
  }

  function toggleMoreSheet() {
    _asegurarShellMovil();
    const sc = document.getElementById("mobileMoreSheet");
    if (!sc) return;
    _sheetAbierta = !_sheetAbierta;
    sc.hidden = !_sheetAbierta;
    if (_sheetAbierta) {
      _focoPrevioMoreSheet = document.activeElement || null;
      sincronizar();
      sc.classList.add("on");
      _enfocarPrimero(sc);
    } else {
      sc.classList.remove("on");
      const prev = _focoPrevioMoreSheet;
      _focoPrevioMoreSheet = null;
      _restaurarFocoSheet(prev);
    }
  }

  /* ==================== VISOR MÓVIL DE CINE ==================== */
  function setVisorInfoAbierto(abierto) {
    _visorInfoAbierto = !!abierto;
    const v = document.getElementById("visor");
    if (v && v.classList) v.classList.toggle("mob-info-on", _visorInfoAbierto);
    const btn = v && v.querySelector && v.querySelector("#mobVisorInfoBtn");
    if (btn && btn.classList) btn.classList.toggle("on", _visorInfoAbierto);
  }

  function toggleVisorInfo() {
    setVisorInfoAbierto(!_visorInfoAbierto);
  }

  function _resetZoomVisor(animado = false) {
    _zoomNivel = 1;
    _panX = 0;
    _panY = 0;
    const pic = document.querySelector("#visor img.visor-pic");
    if (pic) {
      pic.style.transition = animado ? "transform .22s cubic-bezier(.22, 1, .36, 1)" : "none";
      pic.style.transformOrigin = "center center";
      pic.style.transform = "";
    }
  }

  function _aplicarTransformZoom(pic, animado = false) {
    if (!pic) return;
    const w = pic.offsetWidth || pic.clientWidth || 320;
    const h = pic.offsetHeight || pic.clientHeight || 320;
    const maxX = Math.max(0, (w * (_zoomNivel - 1)) / 2);
    const maxY = Math.max(0, (h * (_zoomNivel - 1)) / 2);
    _panX = Math.max(-maxX, Math.min(maxX, _panX));
    _panY = Math.max(-maxY, Math.min(maxY, _panY));
    pic.style.transition = animado ? "transform .22s cubic-bezier(.22, 1, .36, 1)" : "none";
    pic.style.transformOrigin = "center center";
    pic.style.transform = _zoomNivel <= 1.005
      ? ""
      : `translate3d(${_panX.toFixed(1)}px, ${_panY.toFixed(1)}px, 0) scale(${_zoomNivel.toFixed(3)})`;
  }

  function sincronizarVisor() {
    if (!_activo) return;
    const visor = document.getElementById("visor");
    if (!visor || !visor.classList.contains("on")) {
      _resetZoomVisor();
      return;
    }
    const vImg = visor.querySelector(".visor-img");
    const vInfo = visor.querySelector("#visorInfo");
    if (!vImg) return;

    const S = global.S || {};
    const d = S.visorDatos || {};
    const it = d.item || {};
    const id = it.id != null ? it.id : S.visorId;
    const esVid = Boolean(it.video);
    const enPap = Boolean(it.trash_at || S.vista === "papelera");
    const esRem = Boolean(
      (S.estado && S.estado.servidor_remoto && S.estado.servidor_remoto.remoto)
      || (global.SaturnRemote && global.SaturnRemote.esRemoto && global.SaturnRemote.esRemoto())
    );
    const contDesk = visor.querySelector(".visor-contador");
    const contTxt = (contDesk && !contDesk.hidden) ? (contDesk.textContent || "").trim() : "";

    visor.classList.toggle("mob-es-video", esVid);
    _resetZoomVisor();

    // 1) Barra superior del visor
    let top = vImg.querySelector("#mobVisorTop");
    if (!top) {
      top = document.createElement("div");
      top.id = "mobVisorTop";
      top.className = "mob-visor-top";
      vImg.appendChild(top);
    }
    top.innerHTML =
      `<button type="button" class="mob-vt-btn" data-accion="visor-cerrar" aria-label="Cerrar">${_ic("back")}</button>` +
      `<div class="mob-vt-meta"><b>${_esc(it.nombre || "")}</b>${contTxt ? `<span>${_esc(contTxt)}</span>` : ""}</div>` +
      `<button type="button" class="mob-vt-btn${_visorInfoAbierto ? " on" : ""}" id="mobVisorInfoBtn" data-accion="visor-info-toggle" aria-label="Detalles">${_ic("info")}</button>`;

    // 2) Barra inferior de acciones rápidas
    let bar = vImg.querySelector("#mobVisorBar");
    if (!bar) {
      bar = document.createElement("div");
      bar.id = "mobVisorBar";
      bar.className = "mob-visor-bar";
      vImg.appendChild(bar);
    }
    if (enPap) {
      bar.innerHTML =
        `<button type="button" class="mob-vb-btn" data-accion="visor-restaurar" data-id="${_esc(id)}">${_ic("refresh")}<span>Restaurar</span></button>` +
        `<button type="button" class="mob-vb-btn" data-accion="visor-info-toggle">${_ic("info")}<span>Detalles</span></button>` +
        `<button type="button" class="mob-vb-btn danger" data-accion="visor-borrar-disco" data-id="${_esc(id)}" data-n="${_esc(it.nombre || "")}">${_ic("trash")}<span>Borrar</span></button>`;
    } else {
      bar.innerHTML =
        `<button type="button" class="mob-vb-btn${it.favorito ? " fav-on" : ""}" data-accion="visor-fav">${_ic("heart")}<span>${it.favorito ? "Favorito" : "Favorito"}</span></button>` +
        `<button type="button" class="mob-vb-btn" data-accion="visor-album">${_ic("book")}<span>Álbum</span></button>` +
        `<button type="button" class="mob-vb-btn" data-accion="visor-mejorar" data-id="${_esc(id)}">${_ic("sparkles")}<span>IA</span></button>` +
        (esRem
          ? `<button type="button" class="mob-vb-btn" data-accion="visor-descargar" data-id="${_esc(id)}" data-n="${_esc(it.nombre || "")}">${_ic("download")}<span>Guardar</span></button>`
          : `<button type="button" class="mob-vb-btn" data-accion="visor-info-toggle">${_ic("info")}<span>Detalles</span></button>`) +
        `<button type="button" class="mob-vb-btn danger" data-accion="visor-papelera">${_ic("trash")}<span>Papelera</span></button>`;
    }

    // 3) Tirador superior en el cajón de detalles (#visorInfo)
    if (vInfo && !vInfo.querySelector(".mob-info-handle")) {
      const h = document.createElement("div");
      h.className = "mob-info-handle";
      h.setAttribute("role", "button");
      h.setAttribute("aria-label", "Cerrar detalles");
      h.innerHTML = `<i></i>`;
      h.addEventListener("click", () => setVisorInfoAbierto(false));
      vInfo.prepend(h);
    }
  }

  /* ==================== DECORACIONES POR VISTA ==================== */
  /* Inyecta botones ⋯ discretos en tarjetas de Álbumes y Carpetas */
  function _decorarTarjetasMovil() {
    if (!_activo) return;
    document.querySelectorAll("#albIndiceVista .album-card[data-id]").forEach(card => {
      if (card.querySelector(".mob-card-more")) return;
      const b = document.createElement("button");
      b.type = "button";
      b.className = "mob-card-more";
      b.setAttribute("aria-label", "Opciones del álbum");
      b.innerHTML = _ic("dots");
      b.addEventListener("click", ev => {
        ev.preventDefault();
        ev.stopPropagation();
        const id = card.dataset.id;
        const n = card.dataset.n || "Álbum";
        abrirActionSheet({
          titulo: n,
          items: [
            { texto: "Abrir álbum", icono: "book", onClick: () => _dispararAccion("album-abrir", { id, n }) },
            { texto: "Renombrar", icono: "edit", onClick: () => _dispararAccion("album-renombrar", { id, n }) },
            { texto: "Eliminar álbum", icono: "trash", peligro: true, onClick: () => _dispararAccion("album-borrar", { id }) },
          ],
        });
      });
      card.appendChild(b);
    });

    document.querySelectorAll("#v-carpetas .folder-card[data-ruta]").forEach(card => {
      if (card.querySelector(".mob-card-more")) return;
      const b = document.createElement("button");
      b.type = "button";
      b.className = "mob-card-more";
      b.setAttribute("aria-label", "Opciones de la carpeta");
      b.innerHTML = _ic("dots");
      b.addEventListener("click", ev => {
        ev.preventDefault();
        ev.stopPropagation();
        const ruta = card.dataset.ruta;
        const nom = (card.querySelector(".folder-card-info b") || {}).textContent || "Carpeta";
        const yaBlur = card.classList && card.classList.contains("blur18");
        abrirActionSheet({
          titulo: nom,
          items: [
            { texto: "Abrir carpeta", icono: "folder", onClick: () => _dispararAccion("fm-ir", { ruta }) },
            { texto: yaBlur ? "Quitar blur +18" : "Aplicar blur +18", icono: "eye", onClick: () => _dispararAccion("fm-blur18-esta-carp", { ruta, blur: yaBlur ? "1" : "0" }) },
            { texto: "Marcar con una persona…", icono: "people", onClick: () => _dispararAccion("fm-persona-esta-carp", { ruta }) },
            { texto: "Renombrar carpeta", icono: "edit", onClick: () => _dispararAccion("fm-renombrar-carp", { ruta, nom }) },
            { texto: "Buscar duplicados en otras", icono: "copy", onClick: () => _dispararAccion("fm-dups-esta-carp", { ruta }) },
          ],
        });
      });
      card.appendChild(b);
    });
  }

  /* Espeja la cola GPU de Mejorar IA dentro de #v-mejorar (porque #colRight está oculto en móvil) */
  function sincronizarColaMejorar() {
    if (!_activo) return;
    const S = global.S || {};
    if (S.vista !== "mejorar") return;
    const sec = document.getElementById("v-mejorar");
    const colRight = document.getElementById("colRight");
    if (!sec || !colRight) return;
    let host = sec.querySelector("#mobMejColaHost");
    if (!host) {
      host = document.createElement("div");
      host.id = "mobMejColaHost";
      host.className = "mob-mej-cola-host";
      sec.appendChild(host);
    }
    const cards = Array.from(colRight.querySelectorAll(".card")).map(c => {
      const cl = c.cloneNode(true);
      cl.classList.remove("colapsada", "right-card");
      const rcHead = cl.querySelector(".rc-head");
      const h3 = rcHead && rcHead.querySelector("h3");
      if (rcHead && h3) rcHead.replaceWith(h3);
      const rcBody = cl.querySelector(".rc-body");
      if (rcBody) {
        while (rcBody.firstChild) cl.appendChild(rcBody.firstChild);
        rcBody.remove();
      }
      return cl.outerHTML;
    });
    host.innerHTML = cards.join("");
  }

  /* ==================== SINCRONIZACIÓN GLOBAL ==================== */
  function sincronizar() {
    const mov = esMovil();
    const cambio = mov !== _activo;
    _activo = mov;
    if (document.body && document.body.classList) {
      document.body.classList.toggle("modo-movil", mov);
    }
    if (!mov) {
      cerrarMoreSheet();
      cerrarActionSheet();
      setVisorInfoAbierto(false);
      _busquedaAbierta = false;
      if (document.body && document.body.classList) document.body.classList.remove("mob-en-sel");
      return;
    }
    _asegurarShellMovil();
    _pintarAppBar();

    const S = global.S || {};
    const vista = S.vista || "galeria";
    const e = S.estado || {};

    // Pestaña activa en barra inferior
    const secundarias = new Set(["duplicados", "mejorar", "papelera", "informe", "ajustes"]);
    document.querySelectorAll("#mobileTabBar .mob-tab").forEach(t => {
      if (t.dataset.mobMore === "1") {
        t.classList.toggle("on", secundarias.has(vista) || _sheetAbierta);
      } else {
        t.classList.toggle("on", t.dataset.mobVista === vista);
      }
    });

    // Contadores, modo claro/oscuro, tema y pie remoto en la hoja «Más»
    const nDups = Number(e.duplicados || 0);
    const nPap = Number(e.papelera || 0);
    const nMej = ((S.mej && S.mej.cola) || []).filter(j => j.estado === "corriendo" || j.estado === "en_cola" || j.estado === "pausado").length;
    const dot = document.getElementById("mobMoreDot");
    if (dot) dot.hidden = !(nDups > 0 || nMej > 0);
    const cD = document.getElementById("mobCntDups");
    if (cD) cD.textContent = nDups > 0 ? String(nDups) : "";
    const cM = document.getElementById("mobCntMej");
    if (cM) cM.textContent = nMej > 0 ? String(nMej) : "";
    const cP = document.getElementById("mobCntPap");
    if (cP) cP.textContent = nPap > 0 ? String(nPap) : "";

    document.querySelectorAll("#mobileMoreSheet [data-mob-vista]").forEach(b => {
      b.classList.toggle("on", b.dataset.mobVista === vista);
    });
    document.querySelectorAll("#mobileMoreSheet [data-mob-tema]").forEach(b => {
      b.classList.toggle("on", b.dataset.mobTema === S.tema);
    });
    const esClaro = Boolean(document.body && document.body.classList.contains("light"));
    document.querySelectorAll("#mobileMoreSheet [data-mob-modo]").forEach(b => {
      b.classList.toggle("on", (b.dataset.mobModo === "claro") === esClaro);
    });

    const esRem = Boolean(
      (e.servidor_remoto && e.servidor_remoto.remoto)
      || (global.SaturnRemote && global.SaturnRemote.esRemoto && global.SaturnRemote.esRemoto())
    );
    const nomSrv = (e.servidor_remoto && e.servidor_remoto.nombre) || "Servidor Saturn";
    const subMore = document.getElementById("mobMoreSub");
    if (subMore) {
      subMore.innerHTML = esRem
        ? `<i class="mob-live-dot"></i> ${_esc(nomSrv)}`
        : `${_num(e.total || 0)} archivos locales`;
    }
    const foot = document.getElementById("mobSheetFoot");
    if (foot) {
      if (esRem) {
        const esWeb = Boolean(global.SaturnRemote && global.SaturnRemote.esWeb && global.SaturnRemote.esWeb());
        const soloLec = Boolean(e.servidor_remoto && e.servidor_remoto.solo_lectura);
        foot.innerHTML =
          `<div class="mob-sheet-rem"><i class="mob-live-dot"></i><span><b>${_esc(nomSrv)}</b></span></div>` +
          `<div style="display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end">` +
          (!soloLec ? `<button type="button" class="btn sm pri" data-mob-upload="1">${_ic("upload")} Subir</button>` : "") +
          `<button type="button" class="btn sm danger" data-mob-logout="1">${_ic("x")} ${esWeb ? "Cerrar sesión" : "Volver a local"}</button>` +
          `</div>`;
      } else {
        foot.innerHTML = "";
      }
    }

    _decorarTarjetasMovil();
    if (vista === "mejorar") sincronizarColaMejorar();
    sincronizarVisor();

    if (cambio) {
      setTimeout(() => {
        try {
          const g = document.querySelector("#v-" + vista + " .vpage-list, #grid, #grid-album, #grid-persona, #grid-papelera");
          if (g && global.VisionAIScroll && global.VisionAIScroll.esScrollGrid(g)) {
            global.VisionAIScroll.refluir(g);
          }
          if (typeof global.fmRefluirMedia === "function" && vista === "carpetas") {
            global.fmRefluirMedia();
          }
        } catch (_) {}
      }, 60);
    }
  }

  /* ==================== GESTOS TÁCTILES E INTERCEPTORES ==================== */
  function _itemSeleccionableEnPunto(x, y) {
    const el = document.elementFromPoint(x, y);
    if (!el || !el.closest) return null;
    const fmFile = el.closest("#v-carpetas .fm-media-item[data-ruta]");
    if (fmFile) return { tipo: "fm-file", clave: fmFile.dataset.ruta, el: fmFile };
    const fmDir = el.closest("#v-carpetas .folder-card[data-ruta]");
    if (fmDir) return { tipo: "fm-dir", clave: fmDir.dataset.ruta, el: fmDir };
    const ph = el.closest(".ph[data-id]");
    if (ph) return { tipo: "foto", clave: Number(ph.dataset.id), el: ph };
    const pers = el.closest("#v-personas .pers-card[data-id]");
    if (pers) return { tipo: "persona", clave: Number(pers.dataset.id), el: pers };
    const alb = el.closest("#albIndiceVista .album-card[data-id]");
    if (alb) return { tipo: "album", clave: Number(alb.dataset.id), el: alb };
    return null;
  }

  function _listaClavesTipo(tipo) {
    const S = global.S || {};
    if (tipo === "foto") {
      const vista = S.vista || "galeria";
      const sec = document.getElementById("v-" + vista);
      const els = sec ? sec.querySelectorAll(".ph[data-id]") : document.querySelectorAll(".ph[data-id]");
      return Array.from(els).map(e => Number(e.dataset.id)).filter(Boolean);
    }
    if (tipo === "fm-file") {
      return Array.from(document.querySelectorAll("#v-carpetas .fm-media-item[data-ruta]")).map(e => e.dataset.ruta).filter(Boolean);
    }
    if (tipo === "fm-dir") {
      return Array.from(document.querySelectorAll("#v-carpetas .folder-card[data-ruta]")).map(e => e.dataset.ruta).filter(Boolean);
    }
    if (tipo === "persona") {
      return Array.from(document.querySelectorAll("#v-personas .pers-card[data-id]")).map(e => Number(e.dataset.id)).filter(Boolean);
    }
    if (tipo === "album") {
      return Array.from(document.querySelectorAll("#albIndiceVista .album-card[data-id]")).map(e => Number(e.dataset.id)).filter(Boolean);
    }
    return [];
  }

  function _conjuntoTipo(tipo) {
    const S = global.S || {};
    if (tipo === "foto") return S.sel || null;
    if (tipo === "fm-file") return (S.fm && S.fm.sel) || null;
    if (tipo === "fm-dir") return (S.fm && S.fm.selDirs) || null;
    if (tipo === "persona") return S.persSel || null;
    if (tipo === "album") return (S.alb && S.alb.sel) || null;
    return null;
  }

  function _pintarTipo(tipo) {
    const S = global.S || {};
    if (tipo === "foto") {
      S.modoSel = S.sel && S.sel.size > 0;
      if (typeof global.pintaSel === "function") global.pintaSel();
    } else if (tipo === "fm-file" || tipo === "fm-dir") {
      if (S.fm) S.fm.modoSel = (S.fm.sel.size + S.fm.selDirs.size) > 0;
      if (typeof global.pintaSelFm === "function") global.pintaSelFm();
    } else if (tipo === "persona") {
      if (S.pers) S.pers.modoSel = S.persSel && S.persSel.size > 0;
      if (typeof global.pintaSelPers === "function") global.pintaSelPers();
    } else if (tipo === "album") {
      if (S.alb) S.alb.modoSel = S.alb.sel && S.alb.sel.size > 0;
      if (typeof global.pintaSelAlb === "function") global.pintaSelAlb();
    }
    sincronizar();
  }

  function _instalarGestosTactiles() {
    if (_instalado) return;
    _instalado = true;

    // 0) Suprimir clic sintético residual tras arrastre táctil de selección
    document.addEventListener("click", ev => {
      if (_suprimirClickHasta && Date.now() < _suprimirClickHasta) {
        ev.preventDefault();
        ev.stopPropagation();
      }
    }, true);

    // 1) Interceptar menús desplegables de escritorio (.dd-orden, #btnSelMas y fm-sel-mas) -> Action Sheet móvil
    document.addEventListener("click", ev => {
      if (!_activo) return;
      const btn = ev.target && ev.target.closest ? ev.target.closest('[data-accion="dd-orden"], [data-accion="sel-mas"], [data-accion="fm-sel-mas"]') : null;
      if (!btn) return;
      const dd = btn.closest(".dd");
      const menu = dd && dd.querySelector(".dd-menu");
      if (!menu) return;
      const tit = (btn.dataset.accion === "sel-mas" || btn.dataset.accion === "fm-sel-mas")
        ? "Acciones sobre la selección"
        : (btn.id === "btnGalBlur18" ? "Modo +18" : "Ordenar por");
      if (_abrirMenuComoSheet(menu, tit)) {
        ev.preventDefault();
        ev.stopPropagation();
      }
    }, true);

    // 2) Gestos del Visor:
    //    - Pellizco real con 2 dedos (pinch-to-zoom 1×–5×) + paneo 1 dedo con zoom
    //    - Doble toque para zoom 2.4× centrado en el punto tocado
    //    - Swipe ←/→ para cambiar archivo, swipe ↓ para cerrar, swipe ↑ para detalles
    //    - Toque simple para modo inmersivo
    let tIni = null;
    let tModo = null;     // "h" | "v" | "pan" | null
    let pinch = null;     // { d0, z0, panX0, panY0, mx0, my0, pic }
    let ultTap = 0;
    let tapTimer = null;

    const _dist2 = (a, b) => Math.hypot(b.clientX - a.clientX, b.clientY - a.clientY);

    document.addEventListener("touchstart", ev => {
      if (!_activo) return;
      const visor = document.getElementById("visor");
      if (!visor || !visor.classList.contains("on")) { tIni = null; pinch = null; return; }
      const enMedio = ev.target && ev.target.closest && ev.target.closest("#visorMedio");
      if (!enMedio) { tIni = null; pinch = null; return; }
      if (ev.target.closest("input,button,.vp-bar,.vp-seek,.mob-visor-top,.mob-visor-bar") || (global.S && global.S.visorDibujandoRostro)) {
        tIni = null;
        pinch = null;
        return;
      }

      // Inicio de pellizco con 2 dedos sobre imagen
      if (ev.touches.length === 2) {
        const pic = enMedio.querySelector("img.visor-pic");
        if (!pic) return;
        ev.preventDefault();
        tIni = null;
        tModo = null;
        clearTimeout(tapTimer);
        const t0 = ev.touches[0], t1 = ev.touches[1];
        pinch = {
          d0: Math.max(12, _dist2(t0, t1)),
          z0: _zoomNivel,
          panX0: _panX,
          panY0: _panY,
          mx0: (t0.clientX + t1.clientX) / 2,
          my0: (t0.clientY + t1.clientY) / 2,
          pic,
        };
        visor.classList.add("mob-chrome-hide");
        return;
      }

      if (ev.touches.length === 1) {
        pinch = null;
        tModo = _zoomNivel > 1.02 ? "pan" : null;
        tIni = {
          x: ev.touches[0].clientX,
          y: ev.touches[0].clientY,
          panX0: _panX,
          panY0: _panY,
          ts: Date.now(),
          medio: enMedio,
          pic: enMedio.querySelector("img.visor-pic"),
        };
      }
    }, { passive: false });

    document.addEventListener("touchmove", ev => {
      if (!_activo) return;
      const visor = document.getElementById("visor");
      if (!visor || !visor.classList.contains("on")) return;

      // Pellizco activo con 2 dedos
      if (pinch && ev.touches.length === 2) {
        ev.preventDefault();
        const t0 = ev.touches[0], t1 = ev.touches[1];
        const d = _dist2(t0, t1);
        const mx = (t0.clientX + t1.clientX) / 2;
        const my = (t0.clientY + t1.clientY) / 2;
        const nuevoZ = Math.max(1, Math.min(5, pinch.z0 * (d / pinch.d0)));
        const factor = nuevoZ / Math.max(1, pinch.z0);
        const rect = pinch.pic.getBoundingClientRect();
        const cx = rect.left + rect.width / 2;
        const cy = rect.top + rect.height / 2;
        _zoomNivel = nuevoZ;
        _panX = pinch.panX0 * factor + (mx - pinch.mx0) + (pinch.mx0 - cx) * (1 - factor) * 0.35;
        _panY = pinch.panY0 * factor + (my - pinch.my0) + (pinch.my0 - cy) * (1 - factor) * 0.35;
        _aplicarTransformZoom(pinch.pic, false);
        return;
      }

      if (!tIni || ev.touches.length !== 1) return;
      const dx = ev.touches[0].clientX - tIni.x;
      const dy = ev.touches[0].clientY - tIni.y;

      // Paneo fluido de imagen con zoom activo
      if (_zoomNivel > 1.02 && tIni.pic) {
        ev.preventDefault();
        tModo = "pan";
        _panX = tIni.panX0 + dx;
        _panY = tIni.panY0 + dy;
        _aplicarTransformZoom(tIni.pic, false);
        return;
      }

      if (!tModo && (Math.abs(dx) > 10 || Math.abs(dy) > 10)) {
        tModo = Math.abs(dx) > Math.abs(dy) ? "h" : "v";
      }
      if (tModo === "h") {
        ev.preventDefault();
        tIni.medio.style.transition = "none";
        tIni.medio.style.transform = `translate3d(${dx}px, 0, 0)`;
      } else if (tModo === "v" && dy > 0 && !_visorInfoAbierto) {
        ev.preventDefault();
        const sc = Math.max(0.84, 1 - dy / 900);
        tIni.medio.style.transition = "none";
        tIni.medio.style.transform = `translate3d(0, ${dy}px, 0) scale(${sc})`;
        tIni.medio.style.opacity = String(Math.max(0.35, 1 - dy / 420));
      }
    }, { passive: false });

    document.addEventListener("touchend", ev => {
      if (pinch) {
        if (ev.touches.length < 2) {
          const pic = pinch.pic;
          pinch = null;
          if (_zoomNivel < 1.08) {
            _resetZoomVisor(true);
            const visor = document.getElementById("visor");
            if (visor) visor.classList.remove("mob-chrome-hide");
          } else {
            _aplicarTransformZoom(pic, true);
          }
          // Si queda 1 dedo apoyado, iniciar paneo suave desde su posición actual
          if (ev.touches.length === 1 && _zoomNivel > 1.02) {
            const enMedio = document.getElementById("visorMedio");
            tModo = "pan";
            tIni = {
              x: ev.touches[0].clientX,
              y: ev.touches[0].clientY,
              panX0: _panX,
              panY0: _panY,
              ts: Date.now(),
              medio: enMedio,
              pic,
            };
          }
        }
        return;
      }

      if (!tIni || !ev.changedTouches || !ev.changedTouches.length) return;
      const st = tIni;
      const modo = tModo;
      tIni = null;
      tModo = null;
      const t = ev.changedTouches[0];
      const dx = t.clientX - st.x;
      const dy = t.clientY - st.y;
      const dt = Date.now() - st.ts;

      const restaurarMedio = () => {
        st.medio.style.transition = "transform .2s ease, opacity .2s ease";
        st.medio.style.transform = "";
        st.medio.style.opacity = "";
        setTimeout(() => { st.medio.style.transition = ""; }, 210);
      };

      // Toque limpio (sin arrastre): single tap inmersivo / double tap zoom
      if ((!modo || (modo === "pan" && Math.abs(dx) < 8 && Math.abs(dy) < 8)) && Math.abs(dx) < 10 && Math.abs(dy) < 10 && dt < 280) {
        const visor = document.getElementById("visor");
        if (_visorInfoAbierto) {
          setVisorInfoAbierto(false);
          return;
        }
        const ahora = Date.now();
        const pic = st.pic || st.medio.querySelector("img.visor-pic");
        if (pic && (ahora - ultTap) < 280) {
          clearTimeout(tapTimer);
          ultTap = 0;
          if (_zoomNivel > 1.05) {
            _resetZoomVisor(true);
            if (visor) visor.classList.remove("mob-chrome-hide");
          } else {
            const rect = pic.getBoundingClientRect();
            const cx = rect.left + rect.width / 2;
            const cy = rect.top + rect.height / 2;
            _zoomNivel = 2.4;
            _panX = (cx - t.clientX) * 1.1;
            _panY = (cy - t.clientY) * 1.1;
            _aplicarTransformZoom(pic, true);
            if (visor) visor.classList.add("mob-chrome-hide");
          }
          return;
        }
        ultTap = ahora;
        clearTimeout(tapTimer);
        tapTimer = setTimeout(() => {
          if (visor && !visor.classList.contains("mob-es-video")) {
            visor.classList.toggle("mob-chrome-hide");
          }
        }, 230);
        return;
      }

      if (_zoomNivel > 1.02) {
        if (st.pic) _aplicarTransformZoom(st.pic, true);
        return;
      }

      if (modo === "h" && (Math.abs(dx) > 58 || (Math.abs(dx) > 28 && dt < 220))) {
        st.medio.style.transition = "none";
        st.medio.style.transform = "";
        st.medio.style.opacity = "";
        if (typeof global.visorPasar === "function") {
          global.visorPasar(dx < 0 ? 1 : -1);
        }
        return;
      }
      if (modo === "v" && dy > 84 && !_visorInfoAbierto) {
        st.medio.style.transform = "";
        st.medio.style.opacity = "";
        if (typeof global.cerrarVisor === "function") global.cerrarVisor();
        return;
      }
      if (modo === "v" && dy < -68 && !_visorInfoAbierto) {
        restaurarMedio();
        setVisorInfoAbierto(true);
        return;
      }
      restaurarMedio();
    }, { passive: true });

    // 3) Selección múltiple arrastrando el dedo (estilo iPhone Fotos):
    //    - Desde navegación normal: pulsación larga (300 ms) + deslizar el dedo
    //    - Ya en modo selección: deslizar horizontalmente sobre cualquier miniatura
    //      para barrer rangos completos con auto-scroll en bordes superior/inferior.
    let ds = null;
    let dsAutoRaf = 0;

    const _detenerAutoScroll = () => {
      if (dsAutoRaf) { cancelAnimationFrame(dsAutoRaf); dsAutoRaf = 0; }
    };

    const _aplicarRangoDrag = (actual) => {
      if (!ds || !actual || actual.tipo !== ds.tipo) return;
      if (ds.ultimaClave === actual.clave) return;
      ds.ultimaClave = actual.clave;
      const conj = _conjuntoTipo(ds.tipo);
      if (!conj) return;
      const lista = _listaClavesTipo(ds.tipo);
      const i0 = lista.indexOf(ds.anclaClave);
      const i1 = lista.indexOf(actual.clave);
      conj.clear();
      ds.baseSet.forEach(k => conj.add(k));
      if (i0 >= 0 && i1 >= 0) {
        const a = Math.min(i0, i1), b = Math.max(i0, i1);
        for (let i = a; i <= b; i++) {
          if (ds.agregar) conj.add(lista[i]);
          else conj.delete(lista[i]);
        }
      } else {
        if (ds.agregar) conj.add(actual.clave);
        else conj.delete(actual.clave);
      }
      _pintarTipo(ds.tipo);
    };

    const _activarDragSel = () => {
      if (!ds || ds.activo) return;
      const conj = _conjuntoTipo(ds.tipo);
      if (!conj) return;
      ds.activo = true;
      ds.baseSet = new Set(conj);
      ds.agregar = !conj.has(ds.anclaClave);
      if (document.body && document.body.classList) document.body.classList.add("mob-drag-sel");
      if (ds.agregar) conj.add(ds.anclaClave);
      else conj.delete(ds.anclaClave);
      ds.ultimaClave = ds.anclaClave;
      _pintarTipo(ds.tipo);
      if (navigator.vibrate) { try { navigator.vibrate(14); } catch (_) {} }
    };

    const _programarAutoScroll = () => {
      _detenerAutoScroll();
      const paso = () => {
        if (!ds || !ds.activo) { dsAutoRaf = 0; return; }
        const mid = document.getElementById("mid");
        if (mid) {
          const H = window.innerHeight || 800;
          let vel = 0;
          if (ds.curY < 118) vel = -Math.max(4, Math.round((118 - ds.curY) * 0.22));
          else if (ds.curY > H - 118) vel = Math.max(4, Math.round((ds.curY - (H - 118)) * 0.22));
          if (vel !== 0) {
            mid.scrollTop += vel;
            const hit = _itemSeleccionableEnPunto(ds.curX, ds.curY);
            if (hit) _aplicarRangoDrag(hit);
          }
        }
        dsAutoRaf = requestAnimationFrame(paso);
      };
      dsAutoRaf = requestAnimationFrame(paso);
    };

    const _limpiarDragSel = (fueActivo = false) => {
      if (ds && ds.timer) clearTimeout(ds.timer);
      _detenerAutoScroll();
      if (fueActivo) _suprimirClickHasta = Date.now() + 380;
      ds = null;
      if (document.body && document.body.classList) document.body.classList.remove("mob-drag-sel");
    };

    document.addEventListener("touchstart", ev => {
      _limpiarDragSel(false);
      if (!_activo || !ev.touches || ev.touches.length !== 1) return;
      const visor = document.getElementById("visor");
      if (visor && visor.classList.contains("on")) return;
      if (_sheetAbierta || _actSheetAbierta) return;
      if (ev.target && ev.target.closest && ev.target.closest("button,.cbx,.mob-card-more")) return;

      const t = ev.touches[0];
      const hit = _itemSeleccionableEnPunto(t.clientX, t.clientY);
      if (!hit) return;

      const selEst = _estadoSeleccionActual();
      ds = {
        tipo: hit.tipo,
        anclaClave: hit.clave,
        ultimaClave: null,
        x0: t.clientX,
        y0: t.clientY,
        curX: t.clientX,
        curY: t.clientY,
        enModoSel: selEst.activo,
        activo: false,
        agregar: true,
        baseSet: new Set(),
        timer: setTimeout(() => {
          if (ds && !ds.activo) {
            _activarDragSel();
            _programarAutoScroll();
          }
        }, 300),
      };
    }, { passive: true });

    document.addEventListener("touchmove", ev => {
      if (!ds || !ev.touches || ev.touches.length !== 1) return;
      const t = ev.touches[0];
      ds.curX = t.clientX;
      ds.curY = t.clientY;
      const dx = t.clientX - ds.x0;
      const dy = t.clientY - ds.y0;

      if (!ds.activo) {
        // Si ya estábamos en modo selección y el usuario arrastra horizontalmente sobre las miniaturas,
        // entrar inmediatamente en arrastre de selección (igual que iPhone Fotos) sin impedir el scroll vertical.
        if (ds.enModoSel && Math.abs(dx) > 10 && Math.abs(dx) > Math.abs(dy) * 1.05) {
          if (ds.timer) { clearTimeout(ds.timer); ds.timer = null; }
          _activarDragSel();
          _programarAutoScroll();
        } else if (Math.abs(dx) > 12 || Math.abs(dy) > 12) {
          // El usuario quiere hacer scroll normal
          _limpiarDragSel(false);
          return;
        } else {
          return;
        }
      }

      // Arrastre de selección activo: bloquear scroll nativo y actualizar el rango bajo el dedo
      ev.preventDefault();
      const hit = _itemSeleccionableEnPunto(t.clientX, t.clientY);
      if (hit) _aplicarRangoDrag(hit);
    }, { passive: false });

    document.addEventListener("touchend", () => {
      if (!ds) return;
      _limpiarDragSel(Boolean(ds.activo));
    }, { passive: true });
    document.addEventListener("touchcancel", () => {
      if (!ds) return;
      _limpiarDragSel(Boolean(ds.activo));
    }, { passive: true });
  }

  let _resTimer = null;
  function _alRedimensionar() {
    clearTimeout(_resTimer);
    _resTimer = setTimeout(() => sincronizar(), 90);
  }

  const SaturnMobile = {
    esMovil,
    sincronizar,
    sincronizarVisor,
    sincronizarColaMejorar,
    toggleMoreSheet,
    cerrarMoreSheet,
    abrirActionSheet,
    cerrarActionSheet,
    toggleVisorInfo,
    setVisorInfoAbierto,
    cancelarBusquedaPendiente,
  };
  global.SaturnMobile = SaturnMobile;

  function _init() {
    _instalarGestosTactiles();
    sincronizar();
    window.addEventListener("resize", _alRedimensionar);
    window.addEventListener("orientationchange", _alRedimensionar);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", _init);
  } else {
    _init();
  }
})(typeof window !== "undefined" ? window : globalThis);
