"use strict";
/* ============================================================================
   VisionAI Studio 3 — Carpetas vinculadas en Rust (100% homogéneo con la app)
   - Selección por arrastre (estilo iPhone), Shift+clic y barra flotante inferior
     `#selbarFm` idéntica al resto de vistas (con auto-salida al deseleccionar todo).
   - Modo Proporción real (Masonry multicolumna con relación de aspecto real) y
     Cuadrícula perfecta (1:1) reactivos al deslizador de tamaño.
   - Sacar fotos, vídeos y carpetas un nivel arriba (a su carpeta padre) en disco.
   - Renombrar, crear, agrupar y mover carpetas/archivos en disco + SQLite.
   - Duplicados dentro de la misma carpeta o contra el resto de la biblioteca.
   - Marcar persona, Solo estas personas, Favorito, Álbum, Temática, Mejorar IA,
     Papelera interna y Visor interno con reproductor GPU.
   Sin red (const. #5), sin emoji (regla 11), todo dato escapado vía esc().
   ==========================================================================*/

(function (global) {
  function _fmState() {
    if (!S.fm) {
      S.fm = {
        ruta: "",
        orden: "nombre",
        desc: false,
        tipo: "todo",
        q: "",
        raices: null,
        datos: null,
        cargando: false,
        error: null,
        reqSeq: 0,
        selDirs: new Set(),
        sel: new Set(),
        ultimoDirIdx: null,
        ultimoFileIdx: null,
        modoSel: false,
        dups: null,
        dupsCargando: false,
        dupsOrigen: "",
        scrolls: {},
        huella: "",
        syncEnCurso: false,
        ultimoSyncClave: "",
        ultimoChequeoMs: 0,
      };
    }
    return S.fm;
  }

  function _normRuta(r) {
    let s = String(r || "").trim().replace(/\//g, "\\");
    if (s.length === 2 && s[1] === ":") return (s + "\\").toLowerCase();
    while (s.length > 3 && s.endsWith("\\")) s = s.slice(0, -1);
    return s.toLowerCase();
  }

  function _esDentro(ruta, raiz) {
    const rn = _normRuta(ruta);
    const kn = _normRuta(raiz);
    if (!rn || !kn) return false;
    if (rn === kn) return true;
    return kn.endsWith("\\") ? rn.startsWith(kn) : rn.startsWith(kn + "\\");
  }

  function _puedeSacarDesdeActual() {
    const fm = _fmState();
    const d = fm.datos;
    if (!fm.ruta || !d || !d.padre) return false;
    // Si d.padre es "" significa que ya estamos en la raíz vinculada y no hay carpeta padre vinculada
    return String(d.padre).trim().length > 0;
  }

  async function _cargarRaices(forzar = false) {
    const fm = _fmState();
    if (fm.raices && !forzar) return fm.raices;
    const r = await safe("gestor_raices");
    if (r && r.ok) {
      fm.raices = r;
      const cnt = $("#cntCarpetas");
      if (cnt) {
        const nv = (r.vinculadas || []).length;
        cnt.textContent = nv ? num(nv) : "";
      }
    }
    return fm.raices;
  }

  async function fmCargar(rutaNueva = null, mantenerScroll = false, opts = null) {
    const fm = _fmState();
    const silencioso = !!(opts && opts.silencioso);
    const trasSync = !!(opts && opts.trasSync);
    const refrescarRaices = !!(opts && opts.refrescarRaices);
    const mid = $("#mid");
    if (rutaNueva !== null && mid) {
      fm.scrolls[_normRuta(fm.ruta)] = mid.scrollTop;
    }
    if (rutaNueva !== null) {
      fm.ruta = rutaNueva;
      fm.sel.clear();
      fm.selDirs.clear();
      fm.modoSel = false;
      fm.ultimoDirIdx = null;
      fm.ultimoFileIdx = null;
      fm.ultimoSyncClave = "";
      if (typeof sincronizarEstiloVista === "function" && S.vista === "carpetas") {
        sincronizarEstiloVista("carpetas");
      }
    }
    if (refrescarRaices) {
      await _cargarRaices(true);
    }
    const seq = ++fm.reqSeq;
    const prevScroll = mantenerScroll && mid ? mid.scrollTop : 0;
    if (!silencioso) {
      fm.cargando = true;
      fm.error = null;
      _pintarVista();
    }

    /* F34/C36: «paginaCarpeta» lo declara CORE en app.js y lo lee scrollTickRaf
       para no disputar el sentinel durante una carga. Gestor NO pagina por
       páginas — fmCargar trae la carpeta entera de una vez — así que la bandera
       cubre el ciclo de carga completo: true al empezar, false al terminar
       (mismo patrón que paginaAlbum/paginaGaleria). La asignación nua resuelve
       al binding «let» de app.js en el entorno léxico global, no a window. */
    if (typeof paginaCarpeta !== "undefined") paginaCarpeta = true;
    const res = await safe("gestor_listar", fm.ruta, fm.orden, !!fm.desc, fm.tipo, fm.q);
    /* Un pedido más nuevo (reqSeq) manda: su propia vuelta limpiará la bandera. */
    if (seq !== fm.reqSeq) return;
    fm.cargando = false;
    if (typeof paginaCarpeta !== "undefined") paginaCarpeta = false;
    if (res && res.ok) {
      fm.datos = res;
      fm.ruta = res.ruta || "";
      fm.huella = res.huella || fm.huella || "";
      fm.error = null;
      const archivosVivos = new Set((res.archivos || []).map(a => a.ruta));
      const dirsVivos = new Set((res.carpetas || []).map(c => c.ruta));
      fm.sel = new Set(Array.from(fm.sel).filter(r => archivosVivos.has(r)));
      fm.selDirs = new Set(Array.from(fm.selDirs).filter(r => dirsVivos.has(r)));
      if (fm.sel.size === 0 && fm.selDirs.size === 0) fm.modoSel = false;
      if (rutaNueva !== null && typeof registrarHistorialNav === "function") registrarHistorialNav();
    } else {
      if (fm.ruta) {
        fm.ruta = "";
        return fmCargar("", false, { silencioso, trasSync });
      }
      fm.error = (res && res.mensaje) || "No se pudieron leer las carpetas vinculadas.";
    }
    _pintarVista();
    if (typeof renderRight === "function" && S.vista === "carpetas") renderRight();
    if (mid) {
      if (mantenerScroll) mid.scrollTop = prevScroll;
      else if (rutaNueva !== null) {
        const guardado = fm.scrolls[_normRuta(fm.ruta)];
        mid.scrollTop = guardado || 0;
      }
    }
    // Si Rust detectó divergencia real entre el disco y el catálogo al entrar
    // (archivos nuevos/borrados o subcarpetas nuevas con medios), sincronizar
    // solo esta carpeta en segundo plano sin parpadear.
    if (res && res.ok && res.desincronizado && !trasSync && !fm.syncEnCurso && S.vista === "carpetas") {
      const claveSync = `${_normRuta(fm.ruta)}|${fm.huella}`;
      if (fm.ultimoSyncClave !== claveSync) {
        fm.ultimoSyncClave = claveSync;
        fmComprobarCambiosDisco({ forzarSync: true, silencioso: true, soloCarpetaActual: true }).catch(() => {});
      }
    }
  }

  function _pintaMosaicoCarpeta(c) {
    const ms = c.muestras || [];
    const chip18 = (S.blur18Activo && c.blur18)
      ? `<span class="chip-18" aria-label="Carpeta marcada +18">18+</span>`
      : "";
    if (!ms.length) {
      return `<div class="folder-mosaic m0"><span class="ph-na">${ic("folder")}</span>${chip18}</div>`;
    }
    const cls = ms.length === 1 ? "folder-mosaic m1"
      : (ms.length === 2 ? "folder-mosaic m2"
        : (ms.length === 3 ? "folder-mosaic m3" : "folder-mosaic m4"));
    const imgs = ms.slice(0, 4).map(m => {
      const bCell = (S.blur18Activo && (c.blur18 || m.blur18)) ? " blur18" : "";
      return `<span class="fm-mos-cell${bCell}"><img src="${esc(m.thumb_url)}" alt="" loading="lazy" decoding="async" onerror="this.style.display='none'">` +
        (m.video ? `<span class="fm-mos-vid">${ic("play")}</span>` : "") +
        `</span>`;
    }).join("");
    return `<div class="${cls}">${imgs}${chip18}</div>`;
  }

  function _pintaTarjetaCarpetaRust(c, idx) {
    const fm = _fmState();
    const sel = fm.selDirs.has(c.ruta);
    const msC = (fm.modoSel || fm.selDirs.size > 0) ? " modo-sel" : "";
    const blurC = (S.blur18Activo && c.blur18) ? " blur18" : "";
    const det = [
      c.fotos ? `${num(c.fotos)} foto${c.fotos === 1 ? "" : "s"}` : "",
      c.videos ? `${num(c.videos)} vídeo${c.videos === 1 ? "" : "s"}` : "",
      c.bytes ? bytes(c.bytes) : "",
    ].filter(Boolean).join(" · ");
    return (
      `<div class="folder-card glass${sel ? " sel" : ""}${msC}${blurC}" data-accion="fm-carp-clic" data-ruta="${esc(c.ruta)}" data-didx="${idx}" role="button" tabindex="0" title="Abrir carpeta ${esc(c.ruta)} · Ctrl+arrastra sobre otra carpeta para mover · arrastra para seleccionar · Shift+clic para rango">` +
      `<span class="cbx" data-accion="fm-dir-sel-toggle" data-ruta="${esc(c.ruta)}" data-didx="${idx}" title="Seleccionar carpeta">${ic("check")}</span>` +
      _pintaMosaicoCarpeta(c) +
      `<div class="folder-card-info">` +
      `<b>${esc(c.nombre)}</b>` +
      `<span class="folder-sub">${esc(det || "Subcarpeta")}</span>` +
      `<span class="folder-path mono" title="${esc(c.ruta)}">${esc(c.ruta)}</span>` +
      `</div>` +
      `<div class="folder-card-acc">` +
      `<button type="button" class="mini" data-accion="fm-blur18-esta-carp" data-ruta="${esc(c.ruta)}" data-blur="${c.blur18 ? "1" : "0"}" aria-pressed="${c.blur18 ? "true" : "false"}" title="${c.blur18 ? "Quitar blur +18 de esta carpeta" : "Aplicar blur +18 a todas las fotos y vídeos de esta carpeta"}" aria-label="${c.blur18 ? "Quitar blur +18 de" : "Aplicar blur +18 a"} ${esc(c.nombre)}">${ic("eye")}</button>` +
      `<button type="button" class="mini" data-accion="fm-persona-esta-carp" data-ruta="${esc(c.ruta)}" title="Marcar todas las fotos y vídeos de esta carpeta con una persona">${ic("people")}</button>` +
      `<button type="button" class="mini" data-accion="fm-renombrar-carp" data-ruta="${esc(c.ruta)}" data-nom="${esc(c.nombre)}" title="Cambiar el nombre de esta carpeta en disco">${ic("edit")}</button>` +
      `<button type="button" class="mini" data-accion="fm-dups-esta-carp" data-ruta="${esc(c.ruta)}" title="Buscar duplicados de esta carpeta en el resto de carpetas">${ic("copy")} Duplicados</button>` +
      `</div>` +
      `</div>`
    );
  }

  function _ratioArchivo(a) {
    const w = Number(a && a.ancho) || 0;
    const h = Number(a && a.alto) || 0;
    if (w > 0 && h > 0) return Math.max(0.45, Math.min(2.4, w / h));
    return a && a.video ? (16 / 9) : (4 / 3);
  }

  function _pintaTarjetaArchivoRust(a, idx, modoCuadricula = false) {
    const fm = _fmState();
    const ext = String(a.ext || "").replace(/^\./, "").toUpperCase() || (a.video ? "VID" : "IMG");
    const sel = fm.sel.has(a.ruta);
    const msC = (fm.modoSel || fm.sel.size > 0) ? " modo-sel" : "";
    const itB18 = { id: a.file_id != null ? Number(a.file_id) : 0, blur18: !!a.blur18 };
    const b18Cls = typeof figB18Cls === "function" ? figB18Cls(itB18) : "";
    const b18Chip = typeof figB18Chip === "function" ? figB18Chip(itB18) : "";
    const b18Btn = (itB18.id && typeof figB18BtnMostrar === "function") ? figB18BtnMostrar(itB18) : "";
    const thumbImg = a.thumb_url
      ? `<img src="${esc(a.thumb_url)}" alt="${esc(a.nombre)}" loading="lazy" decoding="async" draggable="false" onerror="this.style.display='none'">`
      : `<span class="fm-no-thumb">${ic(a.video ? "film" : "image")}</span>`;
    const arStyle = modoCuadricula
      ? ` style="aspect-ratio:1/1"`
      : ` style="aspect-ratio:${_ratioArchivo(a).toFixed(4)}"`;
    const idAttr = a.file_id != null ? ` data-id="${Number(a.file_id)}"` : "";
    return (
      `<figure class="ph fm-media-item${sel ? " sel" : ""}${msC}${b18Cls}"${idAttr} data-accion="fm-ver-archivo" data-ruta="${esc(a.ruta)}" data-fidx="${idx}" title="${esc(a.nombre)} · ${esc(bytes(a.tamano))} (clic para ver · arrastra para seleccionar · Ctrl+arrastra sobre una carpeta o miga para mover)">` +
      `<span class="cbx" data-accion="fm-sel-toggle" data-ruta="${esc(a.ruta)}" data-fidx="${idx}" title="Seleccionar archivo">${ic("check")}</span>` +
      `<div class="fm-ph-box"${arStyle}>${thumbImg}${b18Chip}${b18Btn}` +
      (a.video
        ? `<span class="fm-vid-badge">${ic("play")} ${esc(ext)}</span>`
        : `<span class="fm-img-badge">${esc(ext)}</span>`) +
      `</div>` +
      `<figcaption class="fm-ph-cap">` +
      `<span class="fm-ph-nom">${esc(a.nombre)}</span>` +
      `<span class="fm-ph-sub">${esc(bytes(a.tamano))}</span>` +
      `</figcaption>` +
      `</figure>`
    );
  }

  function _colsMediaCarpetas() {
    const sec = $("#v-carpetas");
    const cont = $("#fmContenido") || sec;
    const W = (cont && cont.clientWidth) ? cont.clientWidth : (typeof anchoMedible === "function" ? anchoMedible("fmMediaGrid") : 960);
    const tam = Math.max(120, Number(S.tamThumb) || 220);
    const gap = 12;
    return Math.max(2, Math.min(10, Math.floor((W + gap) / (tam + gap))));
  }

  function _construirMediaHtml(files) {
    if (!files || !files.length) return "";
    if (S.gridPerfecto || (window.SaturnMobile && window.SaturnMobile.esMovil())) {
      return (
        `<div class="fm-media-grid perfecto" id="fmMediaGrid" data-fm-perfecto="1">` +
        files.map((a, i) => _pintaTarjetaArchivoRust(a, i, true)).join("") +
        `</div>`
      );
    }
    // Modo Proporción real (Masonry multicolumna con altura equilibrada)
    const nCols = _colsMediaCarpetas();
    const cols = Array.from({ length: nCols }, () => ({ h: 0, html: [] }));
    for (let i = 0; i < files.length; i++) {
      const a = files[i];
      let minIdx = 0;
      for (let c = 1; c < nCols; c++) {
        if (cols[c].h < cols[minIdx].h) minIdx = c;
      }
      const ar = _ratioArchivo(a);
      cols[minIdx].h += (1 / ar) + 0.18;
      cols[minIdx].html.push(_pintaTarjetaArchivoRust(a, i, false));
    }
    return (
      `<div class="fm-media-masonry" id="fmMediaGrid" data-fm-perfecto="0" data-fm-cols="${nCols}">` +
      cols.map(c => `<div class="mcol">${c.html.join("")}</div>`).join("") +
      `</div>`
    );
  }

  function fmRefluirMedia() {
    const fm = _fmState();
    const wrap = $("#fmMediaWrap");
    const files = (fm.datos && fm.datos.archivos) || [];
    if (!wrap || !files.length) return;
    const esPerf = Boolean(S.gridPerfecto || (window.SaturnMobile && window.SaturnMobile.esMovil()));
    const grid = $("#fmMediaGrid", wrap) || wrap.querySelector("#fmMediaGrid");
    if (grid && grid.dataset) {
      const eraPerf = grid.dataset.fmPerfecto === "1";
      if (esPerf && eraPerf) return; // CSS Grid auto-fill ya se adapta sin tocar el DOM
      if (!esPerf && !eraPerf) {
        const nCols = _colsMediaCarpetas();
        const prevCols = Number(grid.dataset.fmCols || 0);
        if (nCols === prevCols) return; // CSS flex .mcol ya escala las miniaturas sin parpadeo
        // Mover los nodos <figure> existentes a las nuevas columnas sin recargar <img>
        const porIdx = new Map();
        grid.querySelectorAll("figure.fm-media-item[data-fidx]").forEach(f => {
          porIdx.set(Number(f.dataset.fidx), f);
        });
        if (porIdx.size === files.length) {
          const cols = Array.from({ length: nCols }, () => {
            const d = document.createElement("div");
            d.className = "mcol";
            return { h: 0, el: d };
          });
          for (let i = 0; i < files.length; i++) {
            const a = files[i];
            let minIdx = 0;
            for (let c = 1; c < nCols; c++) {
              if (cols[c].h < cols[minIdx].h) minIdx = c;
            }
            const ar = _ratioArchivo(a);
            cols[minIdx].h += (1 / ar) + 0.18;
            const fig = porIdx.get(i);
            if (fig) cols[minIdx].el.appendChild(fig);
          }
          const frag = document.createDocumentFragment();
          for (let c = 0; c < nCols; c++) frag.appendChild(cols[c].el);
          while (grid.firstChild) grid.removeChild(grid.firstChild);
          grid.appendChild(frag);
          grid.dataset.fmCols = String(nCols);
          pintaSelFm();
          return;
        }
      }
    }
    wrap.innerHTML = _construirMediaHtml(files);
    pintaSelFm();
  }

  function _pintaBarraDiscoHtml() {
    const fm = _fmState();
    const d = fm.datos;
    const raices = fm.raices || { vinculadas: [], discos: [] };
    const disco = d && d.disco ? d.disco : ((raices.discos && raices.discos[0]) || null);
    const discosLista = (d && d.discos && d.discos.length) ? d.discos : (raices.discos || []);
    const discosTxt = discosLista.length > 1 && !fm.ruta
      ? discosLista.map(x => x.raiz).join(", ")
      : (disco ? disco.raiz : "Sin carpetas vinculadas");
    const espacioTxt = disco && disco.total_bytes > 0
      ? `${bytes(disco.libre_bytes)} libres de ${bytes(disco.total_bytes)}`
      : "";
    const estadoTxt = fm.cargando
      ? `Escaneando disco: ${discosTxt}`
      : `Disco escaneado: ${discosTxt}`;
    const motorTxt = (d && d.motor === "rust") || (raices && raices.motor === "rust")
      ? `Rust${d && d.duracion_ms != null ? ` · ${d.duracion_ms} ms` : ""}`
      : "Local";

    const chipsBib = (raices.vinculadas || []).map(c => {
      const on = fm.ruta && _esDentro(fm.ruta, c.ruta) ? " on" : "";
      return `<button type="button" class="chip${on}" data-accion="fm-ir" data-ruta="${esc(c.ruta)}" title="${esc(c.ruta)}">${ic("folder")} ${esc(c.nombre)}</button>`;
    }).join("");

    return (
      `<div class="fm-drive-bar glass">` +
      `<div class="fm-drive-status">` +
      `<span class="fm-drive-pill${fm.cargando ? " scanning" : ""}">${ic("db")} <b>${esc(estadoTxt)}</b></span>` +
      (espacioTxt ? `<span class="fm-drive-space">${esc(espacioTxt)}</span>` : "") +
      `<span class="fm-badge">${ic("sparkles")} ${esc(motorTxt)} · Solo carpetas vinculadas · Fotos y vídeos</span>` +
      `</div>` +
      `<div class="fm-drive-switch">` +
      (raices.vinculadas && raices.vinculadas.length > 1
        ? `<button type="button" class="chip${!fm.ruta ? " on" : ""}" data-accion="fm-ir-raices" title="Ver todas las carpetas vinculadas">${ic("home")} Todas las vinculadas</button><span class="fm-drive-sep" aria-hidden="true"></span>`
        : "") +
      chipsBib +
      `</div>` +
      `</div>`
    );
  }

  function _pintaMigasHtml(migas) {
    const fm = _fmState();
    const mult = fm.raices && (fm.raices.vinculadas || []).length > 1;
    const inicio = mult
      ? `<button type="button" class="fm-miga${!migas || !migas.length ? " on" : ""}" data-accion="fm-ir-raices">Vinculadas</button>`
      : "";
    if (!migas || !migas.length) return inicio || `<span class="fm-miga on">Carpetas vinculadas</span>`;
    return inicio + migas.map((m, i) => {
      const sep = (mult || i > 0) ? `<span class="fm-miga-sep" aria-hidden="true">/</span>` : "";
      const esUlt = i === migas.length - 1;
      return `${sep}<button type="button" class="fm-miga${esUlt ? " on" : ""}" data-accion="fm-ir" data-ruta="${esc(m.ruta)}" title="${esc(m.ruta)}">${esc(m.nombre)}</button>`;
    }).join("");
  }

  function _pintaHeadHtml() {
    const fm = _fmState();
    const d = fm.datos;
    const enRaiz = !fm.ruta;
    const res = (d && d.resumen) || { carpetas: 0, fotos: 0, videos: 0, total: 0, bytes: 0 };
    const titulo = (d && d.nombre) || "Carpetas vinculadas";
    /* F7: la ruta completa vivía repetida (migas, línea mono y panel de
       duplicados) → se queda solo en las migas/breadcrumb (cada miga lleva la
       ruta completa en el title). La línea mono pasa a resumen de la carpeta
       (conteos) y, cuando hay un análisis de duplicados vigente para ESTA
       carpeta, al resumen «N duplicados en esta carpeta» con enlace al panel.
       F7 (entradas): «Duplicados aquí» + «Duplicados en otras» eran dos botones
       de cabecera → una sola entrada contextual («Duplicados» abre el panel de
       la carpeta); el alcance «dentro de esta carpeta» vive dentro del panel. */
    const conteos = d
      ? `${num(res.carpetas)} carpetas · ${num(res.fotos)} fotos · ${num(res.videos)} vídeos${res.bytes ? ` · ${bytes(res.bytes)}` : ""}`
      : "";
    const intro = enRaiz
      ? "Organiza tus carpetas vinculadas: renombrar, crear, agrupar, mover y sacar se aplican en disco; borrar envía a la Papelera."
      : "";
    const resumen = [intro, conteos].filter(Boolean).join(" · ");
    const rDups = fm.dups;
    const dupsEnlace = (!enRaiz && rDups && rDups.origen && rDups.total_duplicados > 0 &&
      _normRuta(rDups.origen) === _normRuta(fm.ruta))
      ? ` · <button type="button" class="chip" data-accion="fm-dups-carpeta" title="Abrir el panel de duplicados de esta carpeta (también verás el alcance «dentro de esta carpeta» ahí dentro)">${num(rDups.total_duplicados)} duplicado${rDups.total_duplicados === 1 ? "" : "s"} en esta carpeta</button>`
      : "";
    return (
      `<div class="greet carp-head fm-head">` +
      `<div class="gtext">` +
      `<div class="carp-crumb">` +
      (!enRaiz && d && d.padre !== null
        ? `<button type="button" class="mini" data-accion="fm-subir" title="Subir a la carpeta anterior">${ic("chevl")} Subir</button>`
        : "") +
      `<div class="fm-migas">${_pintaMigasHtml(d && d.migas)}</div>` +
      `</div>` +
      `<h1>${esc(titulo)}</h1>` +
      `<p class="carp-ruta mono">${esc(resumen)}${dupsEnlace}</p>` +
      `</div>` +
      `<div class="row-der fm-top-acc">` +
      (!enRaiz
        ? `<button type="button" class="btn sm" data-accion="fm-blur18-carpeta-actual" aria-pressed="${d && d.blur18 ? "true" : "false"}" title="Aplicar o quitar blur +18 en todas las fotos y vídeos de esta carpeta (Ctrl+Z para deshacer)">${ic("eye")} ${d && d.blur18 ? "Quitar blur" : "Blur +18"}</button>` +
          `<button type="button" class="btn sm" data-accion="fm-nueva-carpeta" title="Crear una carpeta nueva dentro de esta carpeta en disco">${ic("plus")} Nueva carpeta</button>` +
          `<button type="button" class="btn sm" data-accion="fm-persona-carpeta-actual" title="Marcar todas las fotos y vídeos de esta carpeta con una persona">${ic("people")} Marcar persona</button>` +
          `<button type="button" class="btn sm" data-accion="fm-renombrar-actual" title="Cambiar el nombre de esta carpeta en disco">${ic("edit")} Renombrar</button>` +
          `<button type="button" class="btn sm" data-accion="fm-dups-carpeta" title="Panel de duplicados de esta carpeta: compararla con el resto de carpetas vinculadas">${ic("copy")} Duplicados</button>`
        : `<button type="button" class="btn sm" data-accion="ir-indexar" title="Vincular nuevas carpetas desde Ajustes">${ic("upload")} Vincular carpeta</button>`) +
      /* F13: glifo i-refresh propio (distinto del i-undo de deshacer) + title y
         aria-label con la acción real. */
      `<button type="button" class="btn sm" data-accion="fm-refrescar" title="Volver a escanear con Rust" aria-label="Volver a escanear con Rust">${ic("refresh")}</button>` +
      `</div>` +
      `</div>`
    );
  }

  function _pintaDrawerDupsHtml() {
    const fm = _fmState();
    if (!fm.dupsCargando && !fm.dups) return "";
    if (fm.dupsCargando) {
      return (
        `<div class="fm-dups-card glass">` +
        `<div class="fm-dups-head">` +
        `<div>` +
        `<h3>${ic("copy")} Buscando duplicados en el resto de carpetas con Rust…</h3>` +
        `<p>Comparando las fotos y vídeos de <b>${esc(fm.dupsOrigen)}</b> contra el resto de tus carpetas vinculadas.</p>` +
        `</div>` +
        `<button type="button" class="mini" data-accion="fm-dups-cerrar">${ic("x")} Cerrar</button>` +
        `</div>` +
        `<div class="mej-status-bar indet"><i></i></div>` +
        `</div>`
      );
    }

    const r = fm.dups;
    const carpetas = r.carpetas || [];
    const motorTxt = r.motor === "rust" ? `Rust · ${r.duracion_ms} ms` : `${r.duracion_ms} ms`;
    let cuerpo = "";
    if (!carpetas.length) {
      cuerpo =
        `<div class="fm-dups-empty">${ic("check")} No se encontraron duplicados de <b>${esc(r.origen_nombre)}</b> en las demás carpetas analizadas (${num(r.destinos_escaneados)} ubicación${r.destinos_escaneados === 1 ? "" : "es"} comprobada${r.destinos_escaneados === 1 ? "" : "s"}).</div>`;
    } else {
      cuerpo = `<div class="fm-dup-folders">` + carpetas.map((g, gi) => {
        const muestra = (g.archivos || []).slice(0, 8);
        const extra = (g.archivos || []).length - muestra.length;
        const thumbsHtml = muestra.map(a => {
          const img = a.thumb_url
            ? `<img src="${esc(a.thumb_url)}" alt="${esc(a.nombre)}" loading="lazy" decoding="async" onerror="this.style.display='none'">`
            : `<span class="fm-no-thumb">${ic(a.video ? "film" : "image")}</span>`;
          return (
            `<button type="button" class="fm-dup-mini" data-accion="fm-ver-dup" data-gidx="${gi}" data-ruta="${esc(a.ruta)}" title="${esc(a.nombre)} · copia de ${esc(a.origen_nombre)} (${esc(bytes(a.tamano))})">` +
            `${img}` +
            `<span class="fm-dup-mini-tag ${a.tipo === "exacto" ? "ex" : "vis"}">${a.tipo === "exacto" ? "EXACTO" : "VISUAL"}</span>` +
            `<span class="fm-dup-mini-nom">${esc(a.nombre)}</span>` +
            `</button>`
          );
        }).join("") + (extra > 0 ? `<span class="fm-dup-more">+${num(extra)} más</span>` : "");

        return (
          `<div class="fm-dup-folder">` +
          `<div class="fm-dup-fhead">` +
          `<div class="fm-dup-finfo">` +
          `<div class="fm-dup-fnom">${ic("folder")} <b>${esc(g.nombre)}</b> <span class="fm-dup-fstat">${num(g.n)} duplicado${g.n === 1 ? "" : "s"} · ${esc(bytes(g.bytes))} recuperables</span></div>` +
          `<div class="fm-dup-fpath" title="${esc(g.carpeta)}">${esc(g.carpeta)}</div>` +
          `</div>` +
          `<div class="fm-dup-facc">` +
          `<button type="button" class="btn sm" data-accion="fm-ir" data-ruta="${esc(g.carpeta)}" title="Abrir esta carpeta dentro de Saturn">${ic("folder")} Abrir carpeta</button>` +
          `<button type="button" class="btn sm danger" data-accion="fm-dups-borrar-carpeta" data-gidx="${gi}" title="Enviar los duplicados de esta carpeta a la Papelera de Saturn (conservando tu carpeta elegida)">${ic("trash")} Enviar ${num(g.n)} a Papelera</button>` +
          `</div>` +
          `</div>` +
          `<div class="fm-dup-thumbs">${thumbsHtml}</div>` +
          `</div>`
        );
      }).join("") + `</div>`;
    }

    return (
      `<div class="fm-dups-card glass">` +
      `<div class="fm-dups-head">` +
      `<div class="fm-dups-title">` +
      `<div class="fm-dups-keep-pill">${ic("shield")} Conservando intacta: <b>${esc(r.origen_nombre)}</b></div>` +
      /* F7: la ruta completa del origen salía del texto visible (quedó en el
         title) → la línea mono pasa a resumen: «N duplicados en esta carpeta
         comparada con M carpetas · X recuperables · motor». */
      `<div class="fm-dups-sub" title="${esc(r.origen)}"><b>${num(r.total_duplicados)} duplicado${r.total_duplicados === 1 ? "" : "s"}</b> en esta carpeta frente a ${num(r.total_carpetas)} carpeta${r.total_carpetas === 1 ? "" : "s"} · <b>${esc(bytes(r.total_bytes))}</b> recuperables · <span class="fm-motor-pill" title="Motor de comparación: hashes y embeddings ejecutados en Rust">${esc(motorTxt)}</span></div>` +
      `</div>` +
      `<div class="fm-dups-actions">` +
      /* F7: «Duplicados aquí» (antes botón de cabecera) vive ahora dentro del
         panel de la carpeta, como segundo alcance. */
      `<button type="button" class="btn sm" data-accion="fm-dups-aqui" title="Buscar duplicados DENTRO de esta misma carpeta y abrirlos en la pestaña Duplicados">${ic("search")} Dentro de esta carpeta</button>` +
      (r.total_duplicados > 0
        ? `<button type="button" class="btn sm danger" data-accion="fm-dups-borrar-todo" title="Enviar todos los duplicados encontrados a la Papelera de Saturn (recuperables 30 días; los originales de tu disco solo se tocan si vacías la papelera)">${ic("trash")} Enviar todos (${num(r.total_duplicados)} · ${esc(bytes(r.total_bytes))}) a Papelera</button>`
        : "") +
      `<button type="button" class="mini" data-accion="fm-dups-cerrar">${ic("x")} Cerrar</button>` +
      `</div>` +
      `</div>` +
      `${cuerpo}` +
      `</div>`
    );
  }

  /* ==================== BARRA INFERIOR FLOTANTE `#selbarFm` (IDÉNTICA AL RESTO DE LA APP) ==================== */
  function pintaSelFm() {
    const fm = _fmState();
    const nDirs = fm.selDirs.size;
    const nFiles = fm.sel.size;
    const haySel = nDirs > 0 || nFiles > 0;

    // Auto-salir del modo selección cuando ya no queda nada seleccionado
    if (!haySel && fm.modoSel && !fm._modoManual) {
      fm.modoSel = false;
    }

    // Actualizar estado visual de tarjetas en sitio (rápido durante arrastre estilo iPhone)
    const sec = $("#v-carpetas");
    if (sec) {
      sec.querySelectorAll(".folder-card[data-ruta]").forEach(c => {
        const r = c.dataset.ruta;
        c.classList.toggle("sel", !!r && fm.selDirs.has(r));
        c.classList.toggle("modo-sel", fm.modoSel || nDirs > 0);
      });
      sec.querySelectorAll(".fm-media-item[data-ruta]").forEach(f => {
        const r = f.dataset.ruta;
        f.classList.toggle("sel", !!r && fm.sel.has(r));
        f.classList.toggle("modo-sel", fm.modoSel || nFiles > 0);
      });
      const chipSel = sec.querySelector('[data-accion="fm-modo-sel"]');
      if (chipSel) {
        const tot = nDirs + nFiles;
        chipSel.classList.toggle("on", fm.modoSel || tot > 0);
        chipSel.innerHTML = `${ic("check")} Seleccionar${tot ? ` (${num(tot)})` : ""}`;
      }
    }

    const bar = $("#selbarFm");
    if (!bar) return;
    if (S.vista !== "carpetas" || !haySel) {
      bar.hidden = true;
      bar.innerHTML = "";
      if (window.SaturnMobile && typeof window.SaturnMobile.sincronizar === "function") {
        window.SaturnMobile.sincronizar();
      }
      return;
    }

    const puedeSacar = _puedeSacarDesdeActual();
    bar.hidden = false;

    if (nDirs > 0) {
      const dirsLista = (fm.datos && fm.datos.carpetas) || [];
      const dirPorRuta = new Map(dirsLista.map(c => [_normRuta(c.ruta), c]));
      let conocDirs = 0, todosBlurDirs = true;
      for (const rSel of fm.selDirs) {
        const cObj = dirPorRuta.get(_normRuta(rSel));
        if (cObj) { conocDirs++; if (!cObj.blur18) todosBlurDirs = false; }
      }
      const quitarB18Dirs = conocDirs > 0 && todosBlurDirs;
      bar.innerHTML =
        `<span class="sb-n"><b>${num(nDirs)}</b>&nbsp;<span class="sb-t">carpeta${nDirs === 1 ? "" : "s"}</span></span>` +
        `<span class="sb-sep" aria-hidden="true"></span>` +
        `<button type="button" class="mini" data-accion="fm-sel-todo-dirs" title="Seleccionar todas las carpetas visibles">${ic("check")}<span class="sb-t">Todas</span></button>` +
        `<button type="button" class="mini" data-accion="fm-blur18-dirs" id="btnFmSelBlurDirs" aria-pressed="${quitarB18Dirs ? "true" : "false"}" title="Aplicar o quitar blur +18 a todas las fotos y vídeos de las carpetas seleccionadas (Ctrl+Z para deshacer)">${ic("eye")}<span class="sb-t">${quitarB18Dirs ? "Quitar blur" : "Blur +18"}</span></button>` +
        `<button type="button" class="mini" data-accion="fm-persona-dirs" title="Marcar todas las fotos y vídeos de estas carpetas con una persona">${ic("people")}<span class="sb-t">Persona</span></button>` +
        (nDirs === 1
          ? `<button type="button" class="mini" data-accion="fm-renombrar-sel" title="Cambiar el nombre de esta carpeta en disco">${ic("edit")}<span class="sb-t">Renombrar</span></button>`
          : "") +
        (nDirs >= 2
          ? `<button type="button" class="mini" data-accion="fm-agrupar-dirs" title="Agrupar estas carpetas dentro de una nueva carpeta en disco">${ic("folder")}<span class="sb-t">Agrupar</span></button>`
          : "") +
        `<button type="button" class="mini" data-accion="fm-mover-dirs" title="Mover las carpetas seleccionadas a otra carpeta en disco">${ic("arrow")}<span class="sb-t">Mover…</span></button>` +
        (puedeSacar
          ? `<button type="button" class="mini" data-accion="fm-sacar-dirs" title="Sacar estas carpetas un nivel arriba (a la carpeta padre) en disco">${ic("chevl")}<span class="sb-t">Sacar</span></button>`
          : "") +
        `<button type="button" class="mini danger" data-accion="fm-papelera-dirs" title="Enviar estas carpetas a la Papelera de Saturn (sin borrar aún del disco)">${ic("trash")}<span class="sb-t">Papelera</span></button>` +
        `<span class="dd">` +
        `<button type="button" class="mini" data-accion="fm-sel-mas" aria-haspopup="menu" aria-expanded="false">${ic("chev")}<span class="sb-t">Más</span></button>` +
        `<div class="dd-menu up" id="fmSelMenu" role="menu" hidden>` +
        `<span class="dd-grp" aria-hidden="true">Organizar y rostros</span>` +
        `<button type="button" class="dd-opt" role="menuitem" data-accion="fm-solo-personas-dirs">${ic("user")} Solo estas personas…</button>` +
        `<button type="button" class="dd-opt danger" role="menuitem" data-accion="fm-no-es-persona-dirs" title="Descarta todos los rostros detectados en los archivos de estas carpetas (Ctrl+Z para deshacer)">${ic("x")} No son personas</button>` +
        `<button type="button" class="dd-opt" role="menuitem" data-accion="fm-album-dirs">${ic("book")} Añadir a álbum</button>` +
        `</div></span>` +
        `<span class="sb-sep" aria-hidden="true"></span>` +
        `<button type="button" class="mini sb-ico" data-accion="fm-sel-limpiar" title="Descartar selección">${ic("x")}</button>`;
      if (window.SaturnMobile && typeof window.SaturnMobile.sincronizar === "function") {
        window.SaturnMobile.sincronizar();
      }
      return;
    }

    const filesLista = (fm.datos && fm.datos.archivos) || [];
    const filePorRuta = new Map(filesLista.map(a => [_normRuta(a.ruta), a]));
    let conocFiles = 0, todosBlurFiles = true;
    for (const rSel of fm.sel) {
      const aObj = filePorRuta.get(_normRuta(rSel));
      if (aObj) { conocFiles++; if (!aObj.blur18) todosBlurFiles = false; }
    }
    const quitarB18Files = conocFiles > 0 && todosBlurFiles;
    bar.innerHTML =
      `<span class="sb-n"><b>${num(nFiles)}</b>&nbsp;<span class="sb-t">seleccionado${nFiles === 1 ? "" : "s"}</span></span>` +
      `<span class="sb-sep" aria-hidden="true"></span>` +
      `<button type="button" class="mini" data-accion="fm-sel-todo" title="Seleccionar todos los archivos de esta carpeta">${ic("check")}<span class="sb-t">Todo</span></button>` +
      `<button type="button" class="mini" data-accion="fm-blur18-files" id="btnFmSelBlurFiles" aria-pressed="${quitarB18Files ? "true" : "false"}" title="Aplicar o quitar blur +18 a los archivos seleccionados (Ctrl+Z para deshacer)">${ic("eye")}<span class="sb-t">${quitarB18Files ? "Quitar blur" : "Blur +18"}</span></button>` +
      `<button type="button" class="mini" data-accion="fm-persona-files" title="Marcar selección con una persona">${ic("people")}<span class="sb-t">Persona</span></button>` +
      `<button type="button" class="mini" data-accion="fm-mover-sel" title="Mover selección a otra carpeta en disco">${ic("arrow")}<span class="sb-t">Mover…</span></button>` +
      (puedeSacar
        ? `<button type="button" class="mini" data-accion="fm-sacar-files" title="Sacar estos archivos un nivel arriba (a la carpeta padre) en disco">${ic("chevl")}<span class="sb-t">Sacar</span></button>`
        : "") +
      `<button type="button" class="mini" data-accion="fm-fav-files" title="Marcar como favorito">${ic("heart")}<span class="sb-t">Favorito</span></button>` +
      `<button type="button" class="mini danger" data-accion="fm-borrar-sel" title="Enviar a la Papelera de Saturn (sin borrar aún del disco)">${ic("trash")}<span class="sb-t">Papelera</span></button>` +
      `<span class="dd">` +
      `<button type="button" class="mini" data-accion="fm-sel-mas" aria-haspopup="menu" aria-expanded="false">${ic("chev")}<span class="sb-t">Más</span></button>` +
      `<div class="dd-menu up" id="fmSelMenu" role="menu" hidden>` +
      `<span class="dd-grp" aria-hidden="true">Organizar</span>` +
      `<button type="button" class="dd-opt" role="menuitem" data-accion="fm-album-files">${ic("book")} Añadir a álbum</button>` +
      `<button type="button" class="dd-opt" role="menuitem" data-accion="fm-tematica-files">${ic("sparkles")} Mover a temática</button>` +
      `<button type="button" class="dd-opt" role="menuitem" data-accion="fm-mejorar-files">${ic("sparkles")} Mejorar IA</button>` +
      `<span class="dd-grp" aria-hidden="true">Rostros</span>` +
      `<button type="button" class="dd-opt" role="menuitem" data-accion="fm-solo-personas-files">${ic("people")} Solo estas personas…</button>` +
      `<button type="button" class="dd-opt danger" role="menuitem" data-accion="fm-no-es-persona-files" title="Descarta todos los rostros detectados en los archivos seleccionados (Ctrl+Z para deshacer)">${ic("x")} No es una persona</button>` +
      `</div></span>` +
      `<span class="sb-sep" aria-hidden="true"></span>` +
      `<button type="button" class="mini sb-ico" data-accion="fm-sel-limpiar" title="Descartar selección">${ic("x")}</button>`;
    if (window.SaturnMobile && typeof window.SaturnMobile.sincronizar === "function") {
      window.SaturnMobile.sincronizar();
    }
  }

  function _pintaFiltrosChipsHtml() {
    const fm = _fmState();
    const d = fm.datos;
    const enRaiz = !fm.ruta;
    const dirs = (d && d.carpetas) || [];
    const files = (d && d.archivos) || [];
    const nTotSel = fm.selDirs.size + fm.sel.size;
    /* F6/C11: 8 chips sueltos con 3 ejes mezclados (y 2 activos a la vez) →
       3 grupos etiquetados con separador: [Tipo] · [Orden + dirección] ·
       [Selección]. Tipo y orden son excluyentes por estado (un activo por
       grupo); selección es toggle independiente. El estilo .fm-grp/.fm-sep
       lo pone css. */
    const grpTipo = enRaiz
      ? ""
      : `<div class="fm-grp" role="group" aria-label="Tipo de contenido">` +
          `<b class="fm-lbl">Tipo</b>` +
          `<button type="button" class="chip ${fm.tipo === "todo" ? "on" : ""}" data-accion="fm-tipo" data-v="todo">Todo</button>` +
          `<button type="button" class="chip ${fm.tipo === "fotos" ? "on" : ""}" data-accion="fm-tipo" data-v="fotos">${ic("image")} Fotos</button>` +
          `<button type="button" class="chip ${fm.tipo === "videos" ? "on" : ""}" data-accion="fm-tipo" data-v="videos">${ic("film")} Vídeos</button>` +
        `</div>`;
    const grpOrden = `<div class="fm-grp" role="group" aria-label="Orden">` +
        `<b class="fm-lbl">Orden</b>` +
        `<button type="button" class="chip ${fm.orden === "nombre" ? "on" : ""}" data-accion="fm-orden" data-v="nombre">Nombre</button>` +
        `<button type="button" class="chip ${fm.orden === "tamano" ? "on" : ""}" data-accion="fm-orden" data-v="tamano">${enRaiz ? "Más archivos" : "Peso"}</button>` +
        `<button type="button" class="chip ${fm.orden === "fecha" ? "on" : ""}" data-accion="fm-orden" data-v="fecha">Fecha</button>` +
        `<span class="fm-sep" aria-hidden="true"></span>` +
        `<button type="button" class="chip ${fm.desc ? "on" : ""}" data-accion="fm-orden-dir" aria-pressed="${fm.desc ? "true" : "false"}" title="Dirección actual: ${fm.desc ? "descendente" : "ascendente"} — pulsa para invertir" aria-label="Invertir la dirección del orden (actual: ${fm.desc ? "descendente" : "ascendente"})">${fm.desc ? "Desc" : "Asc"}</button>` +
      `</div>`;
    const grpSel = (dirs.length || files.length)
      ? `<div class="fm-grp" role="group" aria-label="Selección">` +
          `<b class="fm-lbl">Selección</b>` +
          `<button type="button" class="chip ${fm.modoSel || nTotSel > 0 ? "on" : ""}" data-accion="fm-modo-sel" title="Activar modo selección (o arrastra directamente con clic izquierdo)">${ic("check")} Seleccionar${nTotSel ? ` (${num(nTotSel)})` : ""}</button>` +
        `</div>`
      : "";
    return [grpTipo, grpOrden, grpSel].filter(Boolean).join(`<span class="fm-sep" aria-hidden="true"></span>`);
  }

  function _pintaContenidoHtml() {
    const fm = _fmState();
    const d = fm.datos;
    const enRaiz = !fm.ruta;
    const dirs = (d && d.carpetas) || [];
    const files = (d && d.archivos) || [];
    if (fm.cargando && !d) {
      return `<div class="fm-empty">${ic("refresh")} Escaneando carpetas vinculadas con Rust…</div>`;
    }
    if (fm.error) {
      return `<div class="fm-empty err">${ic("alert")} ${esc(fm.error)}</div>`;
    }
    if (!dirs.length && !files.length) {
      if (enRaiz && !fm.q) {
        return `<div class="fm-empty-box">` +
          vacio(
            "folder",
            "No tienes carpetas vinculadas todavía",
            "Añade tus carpetas de fotos y vídeos desde Ajustes para gestionarlas aquí con Rust.",
            `<button type="button" class="btn pri" data-accion="ir-indexar">${ic("upload")} Vincular carpetas en Ajustes</button>`
          ) + `</div>`;
      }
      return `<div class="fm-empty">${ic("folder")} ` +
        `${fm.q || fm.tipo !== "todo"
          ? "Ninguna carpeta, foto ni vídeo coincide con este filtro."
          : "Esta carpeta no contiene subcarpetas ni fotos o vídeos."}</div>`;
    }
    let html = "";
    if (dirs.length) {
      html +=
        `<div class="fm-sec-lbl">${ic("folder")} ${enRaiz ? "Carpetas vinculadas" : "Subcarpetas"} (${num(dirs.length)})</div>` +
        `<div class="folder-grid" id="fmFolderGrid">${dirs.map((c, i) => _pintaTarjetaCarpetaRust(c, i)).join("")}</div>`;
    }
    if (files.length) {
      html +=
        `<div class="fm-sec-lbl">${ic("image")} Fotos y vídeos (${num(files.length)})</div>` +
        `<div id="fmMediaWrap">${_construirMediaHtml(files)}</div>`;
    }
    return html;
  }

  function _pintarVista() {
    const sec = $("#v-carpetas");
    if (!sec) return;
    const fm = _fmState();
    const d = fm.datos;
    const enRaiz = !fm.ruta;
    const dirs = (d && d.carpetas) || [];
    const files = (d && d.archivos) || [];

    if (!sec.querySelector("#fmShell")) {
      sec.innerHTML =
        `<div class="fm-wrap" id="fmShell">` +
        `<div id="fmDriveHost"></div>` +
        `<div id="fmHeadHost"></div>` +
        `<div id="fmDupsDrawer"></div>` +
        `<div class="filtros">` +
        `<div class="search carp-search">${ic("search")}<input id="fmQ" type="search" value="${esc(fm.q)}" placeholder="Filtrar carpetas, fotos o vídeos…" autocomplete="off" spellcheck="false"></div>` +
        `<div id="fmChipsHost" style="display:contents"></div>` +
        `</div>` +
        `<div id="fmSliderHost"></div>` +
        `<div id="fmContenido"></div>` +
        `</div>`;
      const inp = $("#fmQ");
      if (inp) {
        let tmr = null;
        inp.addEventListener("input", () => {
          fm.q = inp.value;
          clearTimeout(tmr);
          tmr = setTimeout(() => fmCargar(null, true), 140);
        });
      }
    }

    const driveHost = $("#fmDriveHost");
    const headHost = $("#fmHeadHost");
    const dupsHost = $("#fmDupsDrawer");
    const chipsHost = $("#fmChipsHost");
    const sliderHost = $("#fmSliderHost");
    const contHost = $("#fmContenido");
    const inpQ = $("#fmQ");

    if (inpQ && document.activeElement !== inpQ && inpQ.value !== fm.q) inpQ.value = fm.q;
    if (driveHost) driveHost.innerHTML = _pintaBarraDiscoHtml();
    if (headHost) headHost.innerHTML = _pintaHeadHtml();
    if (dupsHost) dupsHost.innerHTML = _pintaDrawerDupsHtml();
    if (chipsHost) chipsHost.innerHTML = _pintaFiltrosChipsHtml();
    if (sliderHost) {
      const claveSlider = `${dirs.length || files.length ? "1" : "0"}:${files.length ? "1" : "0"}`;
      if (sliderHost.dataset.clave !== claveSlider) {
        sliderHost.dataset.clave = claveSlider;
        sliderHost.innerHTML = (dirs.length || files.length) ? sliderTamHtml("Tamaño de las miniaturas", files.length > 0) : "";
        cablearSliderTam(sliderHost);
      }
    }
    if (contHost) contHost.innerHTML = _pintaContenidoHtml();
    pintaSelFm();
    if (window.SaturnMobile && typeof window.SaturnMobile.sincronizar === "function") {
      window.SaturnMobile.sincronizar();
    }
  }

  async function _ejecutarMoverArchivos(rutas, destino) {
    const fm = _fmState();
    const res = await safe("gestor_mover_archivos", rutas, destino);
    if (!res || !res.ok) return false;
    toast(res.mensaje || `Movidos ${num(res.movidos)} archivos.`);
    for (const ch of (res.cambios || [])) fm.sel.delete(ch.origen);
    if (fm.sel.size === 0) fm.modoSel = false;
    S.vistasSucias.add("galeria");
    S.vistasSucias.add("duplicados");
    await fmCargar(null, true);
    return true;
  }

  async function _ejecutarMoverCarpetas(rutas, destino) {
    const fm = _fmState();
    const res = await safe("gestor_mover_carpetas", rutas, destino);
    if (!res || !res.ok) return false;
    toast(res.mensaje || `Movidas ${num(res.movidas)} carpetas en el disco.`);
    for (const ch of (res.cambios || [])) fm.selDirs.delete(ch.origen);
    if (fm.selDirs.size === 0) fm.modoSel = false;
    S.vistasSucias.add("galeria");
    S.vistasSucias.add("duplicados");
    await _cargarRaices(true);
    await fmCargar(null, true);
    return true;
  }

  async function _ejecutarSacar(rutasArchivos, rutasCarpetas) {
    const fm = _fmState();
    const res = await safe("gestor_sacar_de_carpeta", rutasArchivos || [], rutasCarpetas || [], []);
    if (!res || !res.ok) return false;
    toast(res.mensaje || "Elementos sacados a la carpeta superior.");
    fm.sel.clear();
    fm.selDirs.clear();
    fm.modoSel = false;
    S.vistasSucias.add("galeria");
    S.vistasSucias.add("duplicados");
    await _cargarRaices(true);
    await fmCargar(null, true);
    return true;
  }

  async function _opcionesDestinosVinculados(excluirRutas = []) {
    const fm = _fmState();
    const d = fm.datos;
    const resD = await safe("gestor_destinos_vinculados");
    const opciones = [];
    const vistos = new Set();

    const estaExcluida = r => excluirRutas.some(ex => _esDentro(r, ex));
    const agregar = (ruta, label, sub) => {
      if (!ruta) return;
      const k = _normRuta(ruta);
      if (vistos.has(k) || estaExcluida(ruta)) return;
      vistos.add(k);
      opciones.push({ id: ruta, ruta, label, sub });
    };

    if (d && d.padre) {
      agregar(d.padre, `↑ Sacar a carpeta padre (${d.padre.split(/[\\/]/).filter(Boolean).pop() || d.padre})`, d.padre);
    }
    for (const c of ((d && d.carpetas) || [])) {
      agregar(c.ruta, c.nombre, c.ruta);
    }
    for (const v of ((resD && resD.destinos) || [])) {
      agregar(v.ruta, v.nombre, v.es_raiz ? `Raíz vinculada · ${v.ruta}` : `${num(v.total)} archivos · ${v.ruta}`);
    }
    return opciones;
  }

  async function _dialogoMoverArchivosA(rutas) {
    const fm = _fmState();
    const opciones = await _opcionesDestinosVinculados(fm.ruta ? [fm.ruta] : []);
    const n = rutas.length;
    const eleccion = await dlgLista({
      titulo: `Mover ${num(n)} archivo${n === 1 ? "" : "s"} a carpeta`,
      texto: "Elige una carpeta vinculada destino o escribe un nombre nuevo para crearla aquí mismo en el disco:",
      opciones,
      buscar: true,
      permitirCrear: !!fm.ruta,
      etiquetaCrear: q => `Crear carpeta «${q}» aquí y mover`,
    });
    if (!eleccion) return false;

    let destino = "";
    if (eleccion.id === "__crear__" && eleccion.nombre && fm.ruta) {
      const cr = await safe("gestor_crear_carpeta", fm.ruta, eleccion.nombre);
      if (!cr || !cr.ok || !cr.ruta) return false;
      destino = cr.ruta;
    } else {
      destino = eleccion.ruta || eleccion.id;
    }
    if (!destino) return false;
    return _ejecutarMoverArchivos(rutas, destino);
  }

  async function _dialogoMoverCarpetasA(rutas) {
    const fm = _fmState();
    const opciones = await _opcionesDestinosVinculados(rutas);
    const n = rutas.length;
    const eleccion = await dlgLista({
      titulo: `Mover ${num(n)} carpeta${n === 1 ? "" : "s"} en el disco`,
      texto: "Elige la carpeta vinculada destino (los cambios se aplicarán directamente en el disco y en el catálogo):",
      opciones,
      buscar: true,
      permitirCrear: !!fm.ruta,
      etiquetaCrear: q => `Crear carpeta «${q}» aquí y mover dentro`,
    });
    if (!eleccion) return false;

    let destino = "";
    if (eleccion.id === "__crear__" && eleccion.nombre && fm.ruta) {
      const cr = await safe("gestor_crear_carpeta", fm.ruta, eleccion.nombre);
      if (!cr || !cr.ok || !cr.ruta) return false;
      destino = cr.ruta;
    } else {
      destino = eleccion.ruta || eleccion.id;
    }
    if (!destino) return false;
    return _ejecutarMoverCarpetas(rutas, destino);
  }

  async function _renombrarCarpetaDialogo(ruta, nombreActual, eraCarpetaAbierta = false) {
    const nuevo = await dlgPrompt({
      titulo: "Renombrar carpeta en disco",
      texto: `Se cambiará el nombre real en el disco de <code>${esc(ruta)}</code> y se actualizará el catálogo automáticamente.`,
      placeholder: "Nuevo nombre de la carpeta",
      valor: nombreActual || ruta.split(/[\\/]/).filter(Boolean).pop() || "",
      ok: "Renombrar",
    });
    if (!nuevo || nuevo.trim() === (nombreActual || "").trim()) return;
    const r = await safe("gestor_renombrar_carpeta", ruta, nuevo.trim());
    if (!r || !r.ok) return;
    toast(r.mensaje || "Carpeta renombrada en disco.");
    S.vistasSucias.add("galeria");
    S.vistasSucias.add("duplicados");
    await _cargarRaices(true);
    if (eraCarpetaAbierta && r.nueva) {
      await fmCargar(r.nueva, false);
    } else {
      await fmCargar(null, true);
    }
  }

  /* ==================== ACCIONES HOMOGÉNEAS VÍA FILE_IDS ==================== */
  async function _resolverIds(rutasArchivos, rutasCarpetas) {
    const res = await safe("gestor_resolver_ids", rutasArchivos || [], rutasCarpetas || []);
    if (!res || !res.ok || !res.ids || !res.ids.length) {
      toast("No se encontraron fotos ni vídeos en la selección.", "alert");
      return null;
    }
    return res.ids;
  }

  async function _marcarConPersona(rutasArchivos, rutasCarpetas) {
    const ids = await _resolverIds(rutasArchivos, rutasCarpetas);
    if (!ids) return false;
    if (typeof accionCaraAsignar === "function") {
      await accionCaraAsignar(ids);
      return true;
    }
    return false;
  }

  async function _fijarSoloPersonas(rutasArchivos, rutasCarpetas) {
    const ids = await _resolverIds(rutasArchivos, rutasCarpetas);
    if (!ids) return false;
    if (typeof accionFijarPersonas === "function") {
      await accionFijarPersonas(ids, false);
      return true;
    }
    return false;
  }

  async function _descartarNoEsPersona(rutasArchivos, rutasCarpetas) {
    const ids = await _resolverIds(rutasArchivos, rutasCarpetas);
    if (!ids) return false;
    if (typeof accionNoEsPersona === "function") {
      return accionNoEsPersona(ids, false);
    }
    return false;
  }

  async function _anadirAAlbum(rutasArchivos, rutasCarpetas) {
    const ids = await _resolverIds(rutasArchivos, rutasCarpetas);
    if (!ids) return false;
    if (typeof accionAlbumAdd === "function") {
      await accionAlbumAdd(ids);
      return true;
    }
    return false;
  }

  async function _moverATematica(rutasArchivos, rutasCarpetas) {
    const ids = await _resolverIds(rutasArchivos, rutasCarpetas);
    if (!ids) return false;
    if (typeof accionTematicaAsignar === "function") {
      await accionTematicaAsignar(ids);
      return true;
    }
    return false;
  }

  async function _marcarFavorito(rutasArchivos) {
    const ids = await _resolverIds(rutasArchivos, []);
    if (!ids) return false;
    const r = await safe("favorito", ids, true);
    if (r) {
      toast(`${num(r.n)} archivo(s) marcados como favoritos.`);
      S.vistasSucias.add("galeria");
      return true;
    }
    return false;
  }

  async function _marcarBlur18(rutasArchivos, rutasCarpetas, valor) {
    const r = await safe("blur18_marcar_carpetas", rutasCarpetas || [], rutasArchivos || [], !!valor);
    if (!r || r.ok === false) return false;
    let activadoGlobal = false;
    if (valor && !S.blur18Activo && typeof _cambiarBlur18 === "function") {
      await _cambiarBlur18(true);
      activadoGlobal = true;
    }
    if (typeof _visorCacheLimpiar === "function") _visorCacheLimpiar();
    if (typeof marcarOtrasVistasSucias === "function") {
      marcarOtrasVistasSucias(["galeria", "personas", "albumes", "duplicados"]);
    } else if (S.vistasSucias) {
      S.vistasSucias.add("galeria");
      S.vistasSucias.add("personas");
      S.vistasSucias.add("albumes");
    }
    const nArch = Number(r.n || 0);
    if (nArch === 0) {
      toast("No se encontraron fotos ni vídeos en la selección.", "alert");
      return false;
    }
    toast(
      valor
        ? `Blur +18 aplicado a ${num(nArch)} archivo(s)${activadoGlobal ? " (modo Blur activado)" : ""} · Ctrl+Z para deshacer.`
        : `Blur quitado de ${num(nArch)} archivo(s).`,
      "ok"
    );
    if (typeof refrescar === "function") refrescar().catch(() => {});
    await fmCargar(null, true);
    return true;
  }

  async function _abrirEnMejorar(rutasArchivos) {
    const ids = await _resolverIds(rutasArchivos, []);
    if (!ids) return false;
    const res = await safe("mejora_archivos_info", ids);
    const archivos = (res && res.archivos) || [];
    if (!archivos.length) {
      toast("No se pudieron cargar los archivos en Mejorar IA.", "alert");
      return false;
    }
    S.mej.lote = archivos;
    S.mej.loteOrigen = `Carpetas (${num(archivos.length)})`;
    S.mej.fileId = archivos[0].id;
    S.mej.scrubSec = 0;
    if (typeof mejResetPreviews === "function") mejResetPreviews(true);
    await go("mejorar");
    return true;
  }

  /* ==================== VISOR INTERNO PARA CUALQUIER FOTO/VÍDEO ==================== */
  async function abrirVisorRuta(ruta, navRutas = null) {
    if (!ruta) return;
    if (Array.isArray(navRutas) && navRutas.length) {
      S.visorRutaNav = navRutas.slice();
    }
    S.visorRutaActual = ruta;

    const d = await safe("gestor_detalle", ruta);
    if (!d || !d.ok) return;

    if (!d.externo && d.file_id != null) {
      await abrirVisor(d.file_id, null, null, false, d);
      _sincronizarNavRutaEnVisor();
      return;
    }

    const visor = $("#visor");
    if (!visor) return;
    detenerVideo();
    S.visorId = null;
    S.visorDatos = d;
    S.navIds = null;
    S.dupGrupoId = null;

    const it = d.item || {};
    const lista = Array.isArray(S.visorRutaNav) ? S.visorRutaNav : [];
    const idx = lista.findIndex(x => _normRuta(x.ruta) === _normRuta(ruta));
    const hayAnt = idx > 0;
    const haySig = idx >= 0 && idx < lista.length - 1;
    const disAnt = hayAnt ? "" : " disabled";
    const disSig = haySig ? "" : " disabled";

    let medioVisor;
    if (it.video) {
      medioVisor =
        `<div class="vp" id="vp">` +
        `<video class="vp-video" preload="metadata" playsinline></video>` +
        `<canvas class="vp-freeze" aria-hidden="true" hidden></canvas>` +
        `<div class="vp-faces-ov" id="vpFacesOv" aria-hidden="true"></div>` +
        `<div class="vp-prep" hidden><p class="vp-prep-t"></p><div class="vp-prep-bar"><i></i></div></div>` +
        `<div class="vp-error" role="alert" hidden></div>` +
        `<div class="vp-buf" role="status" hidden><span class="vp-buf-spin"></span> Almacenando…</div>` +
        `<button class="vp-big" data-vp="toggle" aria-label="Reproducir">${ic("play")}</button>` +
        vpBarraHtml() + `</div>`;
    } else {
      medioVisor = d.grande
        ? `<div class="visor-pic-wrap"><img class="visor-pic" src="${esc(d.grande)}" alt="${esc(it.nombre)}" draggable="false"></div>`
        : `<span class="ph-na big">${ic("image")}</span>`;
    }

    const fmtDur = seg => {
      if (!seg || !isFinite(seg)) return "—";
      const m = Math.floor(seg / 60), s = Math.floor(seg % 60);
      return `${m}:${String(s).padStart(2, "0")}`;
    };

    const infoHtml =
      `<div class="visor-info-scroll">` +
      `<h2>${esc(it.nombre || "")}</h2>` +
      `<div class="kv visor-kv">` +
      `<div><span>Fecha</span><b>${fecha(it.mtime)}</b></div>` +
      `<div><span>Dimensiones</span><b>${it.ancho && it.alto ? `${it.ancho} × ${it.alto}` : "—"}</b></div>` +
      `<div><span>Tamaño</span><b>${bytes(it.tamano)}</b></div>` +
      `<div><span>Tipo</span><b>${it.video ? `Vídeo${it.duracion ? ` · ${fmtDur(it.duracion)}` : ""}` : "Imagen"}</b></div>` +
      `</div>` +
      `<p class="mono ruta" title="${esc(it.ruta)}">${esc(it.ruta)}</p>` +
      `<div class="visor-sec"><h3>${ic("folder")} Archivo en carpeta vinculada</h3>` +
      `<p class="mu" style="margin-bottom:8px">Visualización 100% interna en Saturn${it.video ? " con reproductor GPU integrado" : ""}.</p>` +
      `<div class="visor-sec-acc">` +
      `<button type="button" class="btn sm pri" data-accion="fm-visor-persona" data-ruta="${esc(it.ruta)}">${ic("people")} Marcar con persona</button>` +
      `<button type="button" class="btn sm" data-accion="fm-visor-mejorar" data-ruta="${esc(it.ruta)}">${ic("sparkles")} Mejorar IA</button>` +
      `</div></div>` +
      `</div>` +
      `<div class="visor-acc">` +
      `<button type="button" class="btn sm" data-accion="fm-visor-fav" data-ruta="${esc(it.ruta)}">${ic("heart")} Favorito</button>` +
      `<button type="button" class="btn sm" data-accion="fm-visor-album" data-ruta="${esc(it.ruta)}">${ic("book")} Álbum</button>` +
      `<button type="button" class="btn sm" data-accion="fm-visor-mover" data-ruta="${esc(it.ruta)}">${ic("folder")} Mover</button>` +
      `<button type="button" class="btn sm" data-accion="fm-visor-sacar" data-ruta="${esc(it.ruta)}" title="Sacar este archivo un nivel arriba (a la carpeta padre)">${ic("chevl")} Sacar</button>` +
      `<span class="visor-acc-sep"></span>` +
      `<button type="button" class="btn sm danger" data-accion="fm-visor-papelera" data-ruta="${esc(it.ruta)}" title="Enviar a la Papelera de Saturn (sin borrar aún del disco)">${ic("trash")} Papelera</button>` +
      `</div>`;

    const yaAbierto = !!(visor.classList && visor.classList.contains("on") &&
                         visor.querySelector("#visorMedio") && visor.querySelector("#visorInfo"));
    if (yaAbierto) {
      const medioEl = visor.querySelector("#visorMedio");
      const infoEl = visor.querySelector("#visorInfo");
      if (medioEl) medioEl.innerHTML = medioVisor;
      if (infoEl) infoEl.innerHTML = infoHtml;
      const bAnt = visor.querySelector(".visor-nav.anterior");
      const bSig = visor.querySelector(".visor-nav.siguiente");
      if (bAnt) bAnt.disabled = !hayAnt;
      if (bSig) bSig.disabled = !haySig;
      const contEl = visor.querySelector(".visor-contador");
      if (contEl) {
        if (lista.length > 1 && idx >= 0) {
          contEl.hidden = false;
          contEl.textContent = `${idx + 1} / ${lista.length}`;
        } else {
          contEl.hidden = true;
        }
      }
    } else {
      const infoOculta = !!(typeof window !== "undefined" && window.localStorage && window.localStorage.getItem("saturn_visor_info_oculto") === "1");
      visor.innerHTML =
        `<div class="visor-panel glass${infoOculta ? " info-oculta" : ""}">` +
        `<div class="visor-img"><div class="visor-medio" id="visorMedio">${medioVisor}</div>` +
        (typeof _visorZoomHtml === "function" ? _visorZoomHtml(!!it.video) : "") +
        `<button class="visor-nav icon-btn anterior" data-accion="visor-ant" aria-label="Anterior" title="Anterior (←)"${disAnt}>${ic("chevl")}</button>` +
        `<button class="visor-nav icon-btn siguiente" data-accion="visor-sig" aria-label="Siguiente" title="Siguiente (→)"${disSig}>${ic("chevr")}</button>` +
        `<button class="visor-info-tgl icon-btn${infoOculta ? "" : " on"}" data-accion="visor-info-toggle" aria-label="Mostrar u ocultar panel de detalles (tecla I)" aria-pressed="${infoOculta ? "false" : "true"}" title="Mostrar u ocultar detalles (I)">${ic("info")}</button>` +
        `<button class="visor-x icon-btn" data-accion="visor-cerrar" aria-label="Cerrar (Esc)" title="Cerrar (Esc)">${ic("x")}</button>` +
        `<span class="visor-contador"${lista.length > 1 && idx >= 0 ? "" : " hidden"}>${Math.max(idx, 0) + 1} / ${lista.length}</span>` +
        `</div>` +
        `<div class="visor-info" id="visorInfo">${infoHtml}</div></div>`;
      visor.classList.add("on");
      const btnCerrar = visor.querySelector(".visor-x");
      if (btnCerrar && typeof btnCerrar.focus === "function") btnCerrar.focus();
    }

    if (typeof _cablearZoomVisor === "function") _cablearZoomVisor(visor, !!it.video, true);
    if (it.video && d.video_src) {
      cablegarVideo(visor, `fm:${it.ruta}`, d.video_src);
    }
  }

  function _sincronizarNavRutaEnVisor() {
    const visor = $("#visor");
    const lista = Array.isArray(S.visorRutaNav) ? S.visorRutaNav : [];
    if (!visor || !lista.length || !S.visorRutaActual) return;
    const idx = lista.findIndex(x => _normRuta(x.ruta) === _normRuta(S.visorRutaActual));
    if (idx < 0) return;
    const bAnt = visor.querySelector(".visor-nav.anterior");
    const bSig = visor.querySelector(".visor-nav.siguiente");
    if (bAnt) bAnt.disabled = idx <= 0;
    if (bSig) bSig.disabled = idx >= lista.length - 1;
    const contEl = visor.querySelector(".visor-contador");
    if (contEl) {
      contEl.hidden = lista.length <= 1;
      contEl.textContent = `${idx + 1} / ${lista.length}`;
    }
  }

  function visorRutaPasar(paso) {
    const lista = Array.isArray(S.visorRutaNav) ? S.visorRutaNav : [];
    if (!lista.length || !S.visorRutaActual) return false;
    const idx = lista.findIndex(x => _normRuta(x.ruta) === _normRuta(S.visorRutaActual));
    if (idx < 0) return false;
    const nx = lista[idx + paso];
    if (nx && nx.ruta) {
      abrirVisorRuta(nx.ruta, lista);
    }
    return true;
  }

  /* ==================== DUPLICADOS POR CARPETA ==================== */
  async function fmBuscarDuplicados(origenRuta) {
    const fm = _fmState();
    if (!origenRuta) {
      toast("Elige primero una carpeta vinculada.", "alert");
      return;
    }
    fm.dupsCargando = true;
    fm.dupsOrigen = origenRuta;
    _pintarVista();

    const res = await safe("gestor_duplicados_carpeta", origenRuta, null, true, true);
    fm.dupsCargando = false;
    if (res && res.ok) {
      fm.dups = res;
      if (res.total_duplicados > 0) {
        toast(`Encontrados ${num(res.total_duplicados)} duplicados en ${num(res.total_carpetas)} carpeta(s) (${bytes(res.total_bytes)}).`);
      } else {
        toast("No hay duplicados en el resto de carpetas vinculadas.");
      }
    } else {
      fm.dups = null;
    }
    _pintarVista();
  }

  async function fmEnviarDupsAPapelera(rutas, etiquetaAlcance) {
    const fm = _fmState();
    const r = fm.dups;
    if (!r || !r.origen || !rutas || !rutas.length) return;
    const seguras = rutas.filter(p => !_esDentro(p, r.origen));
    if (!seguras.length) return;
    const ok = await dlgConfirm({
      titulo: "Enviar duplicados a la Papelera",
      peligro: true,
      ok: `Enviar ${num(seguras.length)} duplicado${seguras.length === 1 ? "" : "s"} a Papelera`,
      texto:
        `Se enviarán <b>${num(seguras.length)} archivo${seguras.length === 1 ? "" : "s"} duplicado${seguras.length === 1 ? "" : "s"}</b> ${esc(etiquetaAlcance)} a la <b>Papelera de Saturn</b> (los archivos no se borran del disco hasta que los elimines desde la pestaña Papelera).<br><br>` +
        `Todos los archivos de <b>«${esc(r.origen_nombre)}»</b> permanecerán intactos.`,
    });
    if (!ok) return;

    const del = await safe("gestor_papelera_archivos", seguras);
    if (!del || !del.ok) return;
    toast(del.mensaje || `Enviados ${num(del.n)} duplicados a la Papelera.`);

    const quitadas = new Set(seguras.map(_normRuta));
    if (fm.dups && Array.isArray(fm.dups.carpetas)) {
      fm.dups.carpetas = fm.dups.carpetas.map(g => {
        const rest = (g.archivos || []).filter(a => !quitadas.has(_normRuta(a.ruta)));
        return {
          ...g,
          archivos: rest,
          n: rest.length,
          bytes: rest.reduce((acc, a) => acc + (a.tamano || 0), 0),
        };
      }).filter(g => g.n > 0);
      fm.dups.total_carpetas = fm.dups.carpetas.length;
      fm.dups.total_duplicados = fm.dups.carpetas.reduce((acc, g) => acc + g.n, 0);
      fm.dups.total_bytes = fm.dups.carpetas.reduce((acc, g) => acc + g.bytes, 0);
    }
    S.vistasSucias.add("galeria");
    S.vistasSucias.add("papelera");
    S.vistasSucias.add("duplicados");
    if (typeof refrescar === "function") refrescar().catch(() => {});
    await fmCargar(null, true);
  }

  /* ==================== VIGILANCIA EN VIVO DE CAMBIOS EN DISCO ==================== */
  let _fmWatchTimer = null;
  let _fmFocusDebounce = null;
  let _fmWatchEventosInstalados = false;

  async function fmComprobarCambiosDisco(opts = null) {
    const fm = _fmState();
    const forzarSync = !!(opts && opts.forzarSync);
    const desdeFoco = !!(opts && opts.desdeFoco);
    const silencioso = opts && opts.silencioso != null ? !!opts.silencioso : true;
    const soloCarpetaActual = !!(opts && opts.soloCarpetaActual);
    if (!API() || typeof API().gestor_huella !== "function") return false;
    if (fm.syncEnCurso || fm.cargando) return false;
    if (!forzarSync) {
      if (S.vista !== "carpetas") return false;
      if (typeof document !== "undefined" && document.hidden) return false;
      if (S.fmArrastreActivo) return false;
      const scrim = $("#scrim");
      if (scrim && scrim.classList && scrim.classList.contains("on")) return false;
    }
    const ahora = Date.now();
    if (!forzarSync && !desdeFoco && (ahora - (fm.ultimoChequeoMs || 0)) < 1800) return false;
    fm.ultimoChequeoMs = ahora;

    const rutaIni = fm.ruta || "";
    let h = null;
    try {
      h = await api("gestor_huella", rutaIni);
    } catch (_) {
      return false;
    }
    if (!h || !h.ok) return false;
    // Si el usuario cambió de carpeta mientras comprobábamos, descartar
    if ((fm.ruta || "") !== rutaIni) return false;

    const cambio = forzarSync
      || h.existe === false
      || (fm.huella && h.huella && h.huella !== fm.huella);

    if (!cambio) {
      if (h.huella) fm.huella = h.huella;
      if (desdeFoco && typeof dispararSyncFondoSuave === "function") {
        dispararSyncFondoSuave();
      }
      return false;
    }

    fm.syncEnCurso = true;
    try {
      const incluirRaices = !soloCarpetaActual && (forzarSync || !rutaIni);
      const sync = (typeof API().gestor_sincronizar_vista === "function")
        ? await api("gestor_sincronizar_vista", rutaIni, incluirRaices)
        : { ok: true, cambios: 0, existe: h.existe !== false, ruta_sugerida: rutaIni };
      if (!sync || !sync.ok || sync.omitida) return false;
      if ((fm.ruta || "") !== rutaIni) return false;

      if (sync.existe === false && sync.ruta_sugerida != null && sync.ruta_sugerida !== fm.ruta) {
        fm.ruta = sync.ruta_sugerida;
        fm.sel.clear();
        fm.selDirs.clear();
        fm.modoSel = false;
      }
      await _cargarRaices(true);
      await fmCargar(null, true, { silencioso, trasSync: true });

      const cambios = Number(sync.cambios || 0);
      if (cambios > 0) {
        if (typeof marcarOtrasVistasSucias === "function") {
          marcarOtrasVistasSucias(["galeria", "albumes", "personas", "duplicados", "informe", "ajustes"]);
        } else if (S.vistasSucias) {
          S.vistasSucias.add("galeria");
          S.vistasSucias.add("duplicados");
          S.vistasSucias.add("informe");
        }
        if (typeof refrescar === "function") refrescar().catch(() => {});
        if (!silencioso) {
          toast(`Cambios en disco sincronizados: +${num(sync.agregados || 0)} nuevos · -${num(sync.eliminados || 0)} eliminados · ${num(sync.actualizados || 0)} modificados.`);
        }
      } else if (!silencioso) {
        toast("Carpetas actualizadas con el disco.");
      }
      return true;
    } catch (_) {
      return false;
    } finally {
      fm.syncEnCurso = false;
    }
  }

  function _instalarEventosVigilanciaCarpetas() {
    if (_fmWatchEventosInstalados || typeof window === "undefined") return;
    _fmWatchEventosInstalados = true;
    const alVolver = () => {
      if (S.vista !== "carpetas") return;
      if (typeof document !== "undefined" && document.hidden) return;
      clearTimeout(_fmFocusDebounce);
      _fmFocusDebounce = setTimeout(() => {
        if (S.vista === "carpetas") {
          fmComprobarCambiosDisco({ desdeFoco: true, silencioso: true }).catch(() => {});
        }
      }, 320);
    };
    window.addEventListener("focus", alVolver);
    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", () => {
        if (!document.hidden) alVolver();
      });
    }
  }

  function iniciarVigilanciaCarpetas() {
    _instalarEventosVigilanciaCarpetas();
    if (_fmWatchTimer) return;
    _fmWatchTimer = setInterval(() => {
      if (S.vista !== "carpetas") {
        detenerVigilanciaCarpetas();
        return;
      }
      fmComprobarCambiosDisco({ silencioso: true }).catch(() => {});
    }, 3000);
  }

  function detenerVigilanciaCarpetas() {
    if (_fmWatchTimer) {
      clearInterval(_fmWatchTimer);
      _fmWatchTimer = null;
    }
    clearTimeout(_fmFocusDebounce);
  }

  /* ==================== RENDER PRINCIPAL Y ACCIONES ==================== */
  async function renderGestorArchivos(vigente = () => S.vista === "carpetas") {
    const fm = _fmState();
    iniciarVigilanciaCarpetas();
    const sec = $("#v-carpetas");
    const yaPintada = !!(sec && sec.querySelector("#fmShell") && fm.datos);
    const sucia = S.vistasSucias && S.vistasSucias.has("carpetas");
    if (yaPintada && !sucia) {
      pintaSelFm();
      if (typeof renderRight === "function") renderRight();
      fmComprobarCambiosDisco({ desdeFoco: true, silencioso: true }).catch(() => {});
      return;
    }
    const raices = await _cargarRaices(!!sucia || !fm.raices);
    if (!vigente()) return;
    if (!fm.ruta && raices && Array.isArray(raices.vinculadas) && raices.vinculadas.length === 1) {
      fm.ruta = raices.vinculadas[0].ruta;
    }
    // Si ya tenemos raíces vinculadas en memoria y aún no hay datos listados,
    // evitar el pantallazo vacío con spinner pintando las tarjetas raíz al instante
    // mientras `gestor_listar` trae el detalle actualizado en segundo plano.
    if (!fm.datos && !fm.ruta && raices && Array.isArray(raices.vinculadas) && raices.vinculadas.length) {
      fm.datos = {
        ok: true,
        ruta: "",
        padre: "",
        disco: (raices.discos && raices.discos[0]) || null,
        discos: raices.discos || [],
        carpetas: raices.vinculadas.map(v => ({
          ruta: v.ruta,
          nombre: v.nombre || v.ruta,
          archivos: v.archivos || 0,
          fotos: v.fotos || 0,
          videos: v.videos || 0,
          es_raiz: true,
        })),
        archivos: [],
      };
      _pintarVista();
      await fmCargar(null, yaPintada, { silencioso: true });
      return;
    }
    await fmCargar(null, yaPintada);
  }

  function _toggleRango(listaRutas, setObj, ultimoKey, idx, ruta, conShift) {
    const fm = _fmState();
    if (conShift && fm[ultimoKey] != null && idx != null && listaRutas.length) {
      const a = Math.min(fm[ultimoKey], idx);
      const b = Math.max(fm[ultimoKey], idx);
      for (let i = a; i <= b; i++) {
        if (listaRutas[i]) setObj.add(listaRutas[i]);
      }
    } else if (setObj.has(ruta)) {
      setObj.delete(ruta);
    } else {
      setObj.add(ruta);
    }
    fm[ultimoKey] = idx;
    fm._modoManual = false;
    fm.modoSel = (fm.sel.size + fm.selDirs.size) > 0;
  }

  async function manejarAccionGestor(accion, btn, ev = null) {
    const fm = _fmState();
    const conShift = !!(ev && ev.shiftKey);

    switch (accion) {
      case "fm-sel-mas": {
        const m = $("#fmSelMenu");
        if (m) {
          m.hidden = !m.hidden;
          btn.setAttribute("aria-expanded", String(!m.hidden));
        }
        return true;
      }
      case "fm-ir-raices": {
        await _cargarRaices(true);
        await fmCargar("");
        return true;
      }
      case "fm-ir": {
        const ruta = btn.dataset.ruta || "";
        await fmCargar(ruta);
        return true;
      }
      case "fm-carp-clic": {
        const ruta = btn.dataset.ruta || "";
        const didx = btn.dataset.didx != null ? Number(btn.dataset.didx) : null;
        if (!ruta) return true;
        if (fm.modoSel || fm.selDirs.size > 0 || conShift) {
          fm.sel.clear();
          const dirs = ((fm.datos && fm.datos.carpetas) || []).map(c => c.ruta);
          _toggleRango(dirs, fm.selDirs, "ultimoDirIdx", didx, ruta, conShift);
          pintaSelFm();
          return true;
        }
        await fmCargar(ruta);
        return true;
      }
      case "fm-subir": {
        const padre = fm.datos && fm.datos.padre != null ? fm.datos.padre : "";
        await fmCargar(padre);
        return true;
      }
      case "fm-refrescar": {
        await fmComprobarCambiosDisco({ forzarSync: true, silencioso: false });
        return true;
      }
      case "fm-nueva-carpeta": {
        if (!fm.ruta) return true;
        const nombre = await dlgPrompt({
          titulo: "Nueva carpeta",
          texto: `Se creará en el disco dentro de <code>${esc(fm.ruta)}</code>`,
          placeholder: "Nombre de la nueva carpeta",
          ok: "Crear carpeta",
        });
        if (!nombre) return true;
        const cr = await safe("gestor_crear_carpeta", fm.ruta, nombre);
        if (cr && cr.ok) {
          toast(cr.mensaje || `Carpeta «${nombre}» creada.`);
          await fmCargar(null, true);
        }
        return true;
      }
      case "fm-renombrar-carp": {
        const ruta = btn.dataset.ruta || "";
        const nom = btn.dataset.nom || "";
        if (ruta) await _renombrarCarpetaDialogo(ruta, nom, false);
        return true;
      }
      case "fm-renombrar-actual": {
        if (fm.ruta) {
          const nom = (fm.datos && fm.datos.nombre) || "";
          await _renombrarCarpetaDialogo(fm.ruta, nom, true);
        }
        return true;
      }
      case "fm-renombrar-sel": {
        const rutas = Array.from(fm.selDirs);
        if (rutas.length === 1) {
          const r = rutas[0];
          const nom = r.split(/[\\/]/).filter(Boolean).pop() || r;
          await _renombrarCarpetaDialogo(r, nom, false);
        }
        return true;
      }
      case "fm-agrupar-dirs": {
        const rutas = Array.from(fm.selDirs);
        if (rutas.length < 2) {
          toast("Selecciona al menos 2 carpetas para agruparlas.", "alert");
          return true;
        }
        const nombreGrupo = await dlgPrompt({
          titulo: `Agrupar ${num(rutas.length)} carpetas en disco`,
          texto: `Se creará una nueva carpeta en el disco y se moverán dentro las <b>${num(rutas.length)} carpetas</b> seleccionadas, manteniendo todo sincronizado en el catálogo.`,
          placeholder: "Nombre de la nueva carpeta grupo",
          ok: "Agrupar carpetas",
        });
        if (!nombreGrupo) return true;
        const res = await safe("gestor_agrupar_carpetas", rutas, nombreGrupo, fm.ruta || "");
        if (res && res.ok) {
          toast(res.mensaje || "Carpetas agrupadas en el disco.");
          fm.selDirs.clear();
          fm.modoSel = false;
          S.vistasSucias.add("galeria");
          S.vistasSucias.add("duplicados");
          await _cargarRaices(true);
          await fmCargar(null, true);
        }
        return true;
      }
      case "fm-mover-dirs": {
        const rutas = Array.from(fm.selDirs);
        if (rutas.length) await _dialogoMoverCarpetasA(rutas);
        return true;
      }
      case "fm-sacar-dirs": {
        const rutas = Array.from(fm.selDirs);
        if (rutas.length) await _ejecutarSacar([], rutas);
        return true;
      }
      case "fm-sacar-files": {
        const rutas = Array.from(fm.sel);
        if (rutas.length) await _ejecutarSacar(rutas, []);
        return true;
      }
      case "fm-visor-sacar": {
        const ruta = btn.dataset.ruta || S.visorRutaActual || "";
        if (ruta) {
          const ok = await _ejecutarSacar([ruta], []);
          if (ok) cerrarVisor();
        }
        return true;
      }
      case "fm-blur18-dirs": {
        const rutas = Array.from(fm.selDirs);
        if (!rutas.length) return true;
        const yaBlur = !!(btn && typeof btn.getAttribute === "function" && btn.getAttribute("aria-pressed") === "true");
        if (await _marcarBlur18([], rutas, !yaBlur)) {
          fm.selDirs.clear(); fm.modoSel = false; fm._modoManual = false; pintaSelFm();
        }
        return true;
      }
      case "fm-blur18-files": {
        const rutas = Array.from(fm.sel);
        if (!rutas.length) return true;
        const yaBlur = !!(btn && typeof btn.getAttribute === "function" && btn.getAttribute("aria-pressed") === "true");
        if (await _marcarBlur18(rutas, [], !yaBlur)) {
          fm.sel.clear(); fm.modoSel = false; fm._modoManual = false; pintaSelFm();
        }
        return true;
      }
      case "fm-blur18-esta-carp": {
        const r = btn.dataset.ruta || "";
        const yaBlur = btn.dataset.blur === "1" || (typeof btn.getAttribute === "function" && btn.getAttribute("aria-pressed") === "true");
        if (r) await _marcarBlur18([], [r], !yaBlur);
        return true;
      }
      case "fm-blur18-carpeta-actual": {
        if (!fm.ruta) return true;
        const yaBlur = !!(fm.datos && fm.datos.blur18);
        await _marcarBlur18([], [fm.ruta], !yaBlur);
        return true;
      }
      case "fm-persona-dirs": {
        const rutas = Array.from(fm.selDirs);
        if (rutas.length && await _marcarConPersona([], rutas)) {
          fm.selDirs.clear(); fm.modoSel = false; pintaSelFm();
        }
        return true;
      }
      case "fm-solo-personas-dirs": {
        const rutas = Array.from(fm.selDirs);
        if (rutas.length && await _fijarSoloPersonas([], rutas)) {
          fm.selDirs.clear(); fm.modoSel = false; pintaSelFm();
        }
        return true;
      }
      case "fm-no-es-persona-dirs": {
        const rutas = Array.from(fm.selDirs);
        if (rutas.length && await _descartarNoEsPersona([], rutas)) {
          fm.selDirs.clear(); fm.modoSel = false; pintaSelFm();
        }
        return true;
      }
      case "fm-album-dirs": {
        const rutas = Array.from(fm.selDirs);
        if (rutas.length && await _anadirAAlbum([], rutas)) {
          fm.selDirs.clear(); fm.modoSel = false; pintaSelFm();
        }
        return true;
      }
      case "fm-persona-esta-carp": {
        const r = btn.dataset.ruta || "";
        if (r) await _marcarConPersona([], [r]);
        return true;
      }
      case "fm-persona-carpeta-actual": {
        if (fm.ruta) await _marcarConPersona([], [fm.ruta]);
        return true;
      }
      case "fm-persona-files": {
        const rutas = Array.from(fm.sel);
        if (rutas.length && await _marcarConPersona(rutas, [])) {
          fm.sel.clear(); fm.modoSel = false; pintaSelFm();
        }
        return true;
      }
      case "fm-solo-personas-files": {
        const rutas = Array.from(fm.sel);
        if (rutas.length && await _fijarSoloPersonas(rutas, [])) {
          fm.sel.clear(); fm.modoSel = false; pintaSelFm();
        }
        return true;
      }
      case "fm-no-es-persona-files": {
        const rutas = Array.from(fm.sel);
        if (rutas.length && await _descartarNoEsPersona(rutas, [])) {
          fm.sel.clear(); fm.modoSel = false; pintaSelFm();
        }
        return true;
      }
      case "fm-fav-files": {
        const rutas = Array.from(fm.sel);
        if (rutas.length && await _marcarFavorito(rutas)) {
          fm.sel.clear(); fm.modoSel = false; pintaSelFm();
        }
        return true;
      }
      case "fm-album-files": {
        const rutas = Array.from(fm.sel);
        if (rutas.length && await _anadirAAlbum(rutas, [])) {
          fm.sel.clear(); fm.modoSel = false; pintaSelFm();
        }
        return true;
      }
      case "fm-tematica-files": {
        const rutas = Array.from(fm.sel);
        if (rutas.length && await _moverATematica(rutas, [])) {
          fm.sel.clear(); fm.modoSel = false; pintaSelFm();
        }
        return true;
      }
      case "fm-mejorar-files": {
        const rutas = Array.from(fm.sel);
        if (rutas.length) {
          fm.sel.clear(); fm.modoSel = false; pintaSelFm();
          await _abrirEnMejorar(rutas);
        }
        return true;
      }
      case "fm-visor-persona": {
        const ruta = btn.dataset.ruta || S.visorRutaActual || "";
        if (ruta) await _marcarConPersona([ruta], []);
        return true;
      }
      case "fm-visor-fav": {
        const ruta = btn.dataset.ruta || S.visorRutaActual || "";
        if (ruta) await _marcarFavorito([ruta]);
        return true;
      }
      case "fm-visor-album": {
        const ruta = btn.dataset.ruta || S.visorRutaActual || "";
        if (ruta) await _anadirAAlbum([ruta], []);
        return true;
      }
      case "fm-visor-mejorar": {
        const ruta = btn.dataset.ruta || S.visorRutaActual || "";
        if (ruta) { cerrarVisor(); await _abrirEnMejorar([ruta]); }
        return true;
      }
      case "fm-papelera-dirs": {
        const rutas = Array.from(fm.selDirs);
        if (!rutas.length) return true;
        const ok = await dlgConfirm({
          titulo: "Enviar carpetas a la Papelera",
          peligro: true,
          ok: `Enviar ${num(rutas.length)} carpeta${rutas.length === 1 ? "" : "s"} a Papelera`,
          texto:
            `Las <b>${num(rutas.length)} carpeta${rutas.length === 1 ? "" : "s"}</b> y sus fotos/vídeos se enviarán a la <b>Papelera de Saturn</b>.<br><br>` +
            `<b>No se borrará nada del disco todavía</b>: podrás restaurarlas o borrarlas permanentemente desde la pestaña Papelera.`,
        });
        if (!ok) return true;
        const r = await safe("gestor_papelera_carpetas", rutas);
        if (r && r.ok) {
          toast(r.mensaje || "Carpetas enviadas a la Papelera.");
          fm.selDirs.clear();
          fm.modoSel = false;
          S.vistasSucias.add("galeria");
          S.vistasSucias.add("papelera");
          S.vistasSucias.add("duplicados");
          if (typeof refrescar === "function") refrescar().catch(() => {});
          await _cargarRaices(true);
          await fmCargar(null, true);
        }
        return true;
      }
      case "fm-dir-sel-toggle": {
        const ruta = btn.dataset.ruta || "";
        const didx = btn.dataset.didx != null ? Number(btn.dataset.didx) : null;
        if (!ruta) return true;
        fm.sel.clear();
        const dirs = ((fm.datos && fm.datos.carpetas) || []).map(c => c.ruta);
        _toggleRango(dirs, fm.selDirs, "ultimoDirIdx", didx, ruta, conShift);
        pintaSelFm();
        return true;
      }
      case "fm-sel-todo-dirs": {
        const dirs = (fm.datos && fm.datos.carpetas) || [];
        fm.sel.clear();
        for (const c of dirs) fm.selDirs.add(c.ruta);
        fm.modoSel = fm.selDirs.size > 0;
        pintaSelFm();
        return true;
      }
      case "fm-tipo": {
        fm.tipo = btn.dataset.v || "todo";
        await fmCargar(null, false);
        return true;
      }
      case "fm-orden": {
        const v = btn.dataset.v || "nombre";
        if (fm.orden === v) fm.desc = !fm.desc;
        else { fm.orden = v; fm.desc = v === "tamano" || v === "fecha"; }
        await fmCargar(null, false);
        return true;
      }
      case "fm-orden-dir": {
        fm.desc = !fm.desc;
        await fmCargar(null, false);
        return true;
      }
      case "fm-modo-sel": {
        fm.modoSel = !fm.modoSel;
        fm._modoManual = fm.modoSel;
        if (!fm.modoSel) {
          fm.sel.clear();
          fm.selDirs.clear();
        }
        pintaSelFm();
        return true;
      }
      case "fm-sel-toggle": {
        const ruta = btn.dataset.ruta || "";
        const fidx = btn.dataset.fidx != null ? Number(btn.dataset.fidx) : null;
        if (!ruta) return true;
        fm.selDirs.clear();
        const files = ((fm.datos && fm.datos.archivos) || []).map(a => a.ruta);
        _toggleRango(files, fm.sel, "ultimoFileIdx", fidx, ruta, conShift);
        pintaSelFm();
        return true;
      }
      case "fm-sel-todo": {
        const files = (fm.datos && fm.datos.archivos) || [];
        fm.selDirs.clear();
        for (const a of files) fm.sel.add(a.ruta);
        fm.modoSel = fm.sel.size > 0;
        pintaSelFm();
        return true;
      }
      case "fm-sel-limpiar": {
        fm.sel.clear();
        fm.selDirs.clear();
        fm.modoSel = false;
        fm._modoManual = false;
        pintaSelFm();
        return true;
      }
      case "fm-mover-sel": {
        const rutas = Array.from(fm.sel);
        if (rutas.length) await _dialogoMoverArchivosA(rutas);
        return true;
      }
      case "fm-borrar-sel": {
        const rutas = Array.from(fm.sel);
        if (!rutas.length) return true;
        const ok = await dlgConfirm({
          titulo: "Enviar archivos a la Papelera",
          peligro: true,
          ok: `Enviar ${num(rutas.length)} archivo${rutas.length === 1 ? "" : "s"} a Papelera`,
          texto: `Se enviarán <b>${num(rutas.length)} archivo${rutas.length === 1 ? "" : "s"}</b> a la <b>Papelera de Saturn</b>. No se borrarán del disco hasta que los elimines en la pestaña Papelera.`,
        });
        if (!ok) return true;
        const del = await safe("gestor_papelera_archivos", rutas);
        if (del && del.ok) {
          toast(del.mensaje || `Enviados ${num(del.n)} archivo(s) a la Papelera.`);
          fm.sel.clear();
          fm.modoSel = false;
          S.vistasSucias.add("galeria");
          S.vistasSucias.add("papelera");
          if (typeof refrescar === "function") refrescar().catch(() => {});
          await fmCargar(null, true);
        }
        return true;
      }
      case "fm-ver-archivo": {
        const ruta = btn.dataset.ruta || "";
        const fidx = btn.dataset.fidx != null ? Number(btn.dataset.fidx) : null;
        if (!ruta) return true;
        if (fm.modoSel || fm.sel.size > 0 || conShift) {
          fm.selDirs.clear();
          const files = ((fm.datos && fm.datos.archivos) || []).map(a => a.ruta);
          _toggleRango(files, fm.sel, "ultimoFileIdx", fidx, ruta, conShift);
          pintaSelFm();
          return true;
        }
        const files = (fm.datos && fm.datos.archivos) || [];
        const nav = files.map(a => ({ ruta: a.ruta, file_id: a.file_id }));
        await abrirVisorRuta(ruta, nav);
        return true;
      }
      case "fm-ver-dup": {
        const gi = Number(btn.dataset.gidx);
        const ruta = btn.dataset.ruta || "";
        const g = fm.dups && fm.dups.carpetas && fm.dups.carpetas[gi];
        const nav = (g && g.archivos) ? g.archivos.map(a => ({ ruta: a.ruta, file_id: a.file_id })) : [{ ruta }];
        await abrirVisorRuta(ruta, nav);
        return true;
      }
      case "fm-visor-mover": {
        const ruta = btn.dataset.ruta || S.visorRutaActual || "";
        if (!ruta) return true;
        const movido = await _dialogoMoverArchivosA([ruta]);
        if (movido) cerrarVisor();
        return true;
      }
      case "fm-visor-papelera": {
        const ruta = btn.dataset.ruta || S.visorRutaActual || "";
        if (!ruta) return true;
        const ok = await dlgConfirm({
          titulo: "Enviar archivo a la Papelera",
          peligro: true,
          ok: "Enviar a Papelera",
          texto: `Se enviará <b>${esc(ruta.split(/[\\/]/).pop() || ruta)}</b> a la <b>Papelera de Saturn</b> (sin borrar del disco hasta confirmarlo en Papelera).`,
        });
        if (!ok) return true;
        const del = await safe("gestor_papelera_archivos", [ruta]);
        if (del && del.ok) {
          toast("Archivo enviado a la Papelera.");
          cerrarVisor();
          S.vistasSucias.add("galeria");
          S.vistasSucias.add("papelera");
          if (typeof refrescar === "function") refrescar().catch(() => {});
          await fmCargar(null, true);
        }
        return true;
      }
      case "fm-dups-aqui": {
        if (!fm.ruta) return true;
        const r = await safe("duplicados_dentro_carpeta", fm.ruta, true, false);
        if (r) {
          if (r.directo) {
            toast(r.mensaje || "Mostrando duplicados dentro de esta carpeta.");
            await go("duplicados", null, null, true);
          } else {
            arrancarPoll();
            toast("Buscando duplicados dentro de esta carpeta…");
            await go("duplicados");
          }
        }
        return true;
      }
      case "fm-dups-carpeta": {
        if (fm.ruta) await fmBuscarDuplicados(fm.ruta);
        return true;
      }
      case "fm-dups-esta-carp": {
        const r = btn.dataset.ruta || "";
        if (r) await fmBuscarDuplicados(r);
        return true;
      }
      case "fm-dups-borrar-carpeta": {
        const gi = Number(btn.dataset.gidx);
        const g = fm.dups && fm.dups.carpetas && fm.dups.carpetas[gi];
        if (g && g.archivos && g.archivos.length) {
          await fmEnviarDupsAPapelera(
            g.archivos.map(a => a.ruta),
            `de la carpeta «${g.nombre}»`
          );
        }
        return true;
      }
      case "fm-dups-borrar-todo": {
        const r = fm.dups;
        if (r && r.carpetas && r.carpetas.length) {
          const todas = r.carpetas.flatMap(g => (g.archivos || []).map(a => a.ruta));
          await fmEnviarDupsAPapelera(
            todas,
            `en las otras ${num(r.carpetas.length)} carpeta${r.carpetas.length === 1 ? "" : "s"}`
          );
        }
        return true;
      }
      case "fm-dups-cerrar": {
        fm.dups = null;
        fm.dupsCargando = false;
        _pintarVista();
        return true;
      }
      default:
        return false;
    }
  }

  async function fmMoverArrastrados(tipo, rutas, destino) {
    const fm = _fmState();
    const lista = Array.from(new Set((rutas || []).filter(Boolean)));
    const dest = String(destino || "").trim();
    if (!lista.length || !dest) return false;
    if (fm.ruta && _normRuta(dest) === _normRuta(fm.ruta)) return false;
    if (tipo === "dirs") {
      if (lista.some(r => _esDentro(dest, r))) {
        toast("No puedes mover una carpeta dentro de sí misma.", "alert");
        return false;
      }
      return _ejecutarMoverCarpetas(lista, dest);
    }
    return _ejecutarMoverArchivos(lista, dest);
  }

  global.renderGestorArchivos = renderGestorArchivos;
  global.manejarAccionGestor = manejarAccionGestor;
  global.fmBuscarDuplicados = fmBuscarDuplicados;
  global.fmCargar = fmCargar;
  global.fmComprobarCambiosDisco = fmComprobarCambiosDisco;
  global.iniciarVigilanciaCarpetas = iniciarVigilanciaCarpetas;
  global.detenerVigilanciaCarpetas = detenerVigilanciaCarpetas;
  global.fmMoverArrastrados = fmMoverArrastrados;
  global.pintaSelFm = pintaSelFm;
  global.fmRefluirMedia = fmRefluirMedia;
  global.abrirVisorRuta = abrirVisorRuta;
  global.visorRutaPasar = visorRutaPasar;
})(typeof window !== "undefined" ? window : globalThis);
