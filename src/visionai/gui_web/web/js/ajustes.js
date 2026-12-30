"use strict";
/* ============================================================================
   Saturn — Vista Ajustes, Servidor Remoto, Temas e Indexado (web/js/ajustes.js)
   Renderiza los temas integrados y personalizados desde VisionAIThemes,
   el modo Servidor Saturn (acceso multidispositivo) y conexión a otros servidores,
   carpetas/subcarpetas vinculadas, indexado en 2 pasos, cachés y hardware.
   ==========================================================================*/

function _fmtHaceSeg(s) {
  const n = Math.max(0, Number(s) || 0);
  if (n < 10) return "ahora";
  if (n < 60) return `hace ${n} s`;
  if (n < 3600) return `hace ${Math.floor(n / 60)} min`;
  return `hace ${Math.floor(n / 3600)} h`;
}

function _renderSesionesServidorHtml(sesiones) {
  if (!Array.isArray(sesiones) || !sesiones.length) {
    return `<span class="mu">Ningún otro dispositivo conectado ahora mismo.</span>`;
  }
  return `<div class="srv-ses-list">` + sesiones.map(s =>
    `<span class="srv-ses-chip">` +
    `<span class="gdot" aria-hidden="true"></span>` +
    `<b>${esc(s.dispositivo || "Dispositivo")}</b>` +
    `<span class="mono mu">${esc(s.ip || "")}</span>` +
    `<span class="mu">${esc(_fmtHaceSeg(s.hace_s))}</span>` +
    (s.id
      ? `<button type="button" class="srv-ses-kick" data-accion="srv-expulsar-sesion" data-sid="${esc(s.id)}" title="Desconectar este dispositivo" aria-label="Desconectar ${esc(s.dispositivo || "dispositivo")}">${ic("x")}</button>`
      : "") +
    `</span>`
  ).join("") + `</div>`;
}

let _srvPollTimer = null;
function detenerPollServidorAjustes() {
  if (_srvPollTimer) {
    clearInterval(_srvPollTimer);
    _srvPollTimer = null;
  }
}

async function refrescarSesionesServidorEnSitio() {
  if (!API() || typeof API().servidor_estado !== "function") return;
  const esRemoto = Boolean(
    (S.estado && S.estado.servidor_remoto && S.estado.servidor_remoto.remoto)
    || (window.SaturnRemote && typeof window.SaturnRemote.esRemoto === "function" && window.SaturnRemote.esRemoto())
  );
  if (esRemoto) { detenerPollServidorAjustes(); return; }
  try {
    const srv = await api("servidor_estado", false);
    if (!srv || !srv.ok) return;
    const sesiones = Array.isArray(srv.sesiones) ? srv.sesiones : [];
    const n = sesiones.length;
    if (S.estado) {
      S.estado.servidor_activo = !!srv.activo;
      S.estado.servidor_puerto = srv.activo ? srv.puerto : null;
      S.estado.servidor_sesiones = n;
      if (typeof pintaNav === "function") pintaNav();
    }
    const elSes = $("#ajSrvSesiones");
    if (elSes) elSes.innerHTML = _renderSesionesServidorHtml(sesiones);
    /* F25: el recuento vive ahora dentro del chip «Conexiones: N» (srv-chip).
       Cuando el servidor está parado no hay sesiones que contar: «—». La frase
       de ayuda («Actívalo para compartir…») subió al subtítulo de la sección. */
    const elCnt = $("#ajSrvSesCount");
    if (elCnt) elCnt.textContent = srv.activo ? String(num(n)) : "—";
    const elBtn = $("#ajSrvBtnCerrarSes");
    if (elBtn) elBtn.innerHTML = `${ic("x")} Cerrar sesiones (${num(n)})`;
    if (!srv.activo) detenerPollServidorAjustes();
  } catch (_) {}
}

function iniciarPollServidorAjustes() {
  detenerPollServidorAjustes();
  if (S.vista !== "ajustes") return;
  if (!API() || typeof API().servidor_estado !== "function") return;
  const esRemoto = Boolean(
    (S.estado && S.estado.servidor_remoto && S.estado.servidor_remoto.remoto)
    || (window.SaturnRemote && typeof window.SaturnRemote.esRemoto === "function" && window.SaturnRemote.esRemoto())
  );
  if (esRemoto) return;
  _srvPollTimer = setInterval(() => {
    if (S.vista !== "ajustes" || document.hidden) return;
    refrescarSesionesServidorEnSitio();
  }, 2500);
}

function _bloqueServidorAjustes(e, srvEst, remPerfiles) {
  const esRemoto = Boolean(
    (e.servidor_remoto && e.servidor_remoto.remoto)
    || (window.SaturnRemote && typeof window.SaturnRemote.esRemoto === "function" && window.SaturnRemote.esRemoto())
  );
  if (esRemoto) {
    const rem = e.servidor_remoto || (window.SaturnRemote && window.SaturnRemote.info()) || {};
    const hw = e.hardware || {};
    const esWeb = Boolean(window.SaturnRemote && typeof window.SaturnRemote.esWeb === "function" && window.SaturnRemote.esWeb());
    const gpuTxt = hw.cuda
      ? `${hw.gpu} · ${hw.vram_total_gb || 0} GB VRAM${hw.nvenc ? " · codificación por hardware" : ""}`
      : "CPU del equipo servidor";
    /* F2: NVENC/VRAM a language claro en el cuerpo; el detalle técnico vive
       en el title del <b>. */
    const gpuTxtTitle = hw.cuda
      ? `${hw.gpu} — ${hw.vram_total_gb || 0} GB de VRAM · NVENC ${hw.nvenc ? "activo" : "inactivo"} (codificador de vídeo por hardware)`
      : "Sin GPU CUDA en el equipo servidor: la IA usa la CPU";
    return `<div class="sec-head" id="ajSeccionServidor"><h2>Conexión al servidor Saturn</h2><span class="mu">usando almacenamiento y GPU del transmisor</span></div>` +
      `<div class="panel glass kv">` +
      `<div><span>Servidor conectado</span><b>${esc(rem.nombre || "Servidor Saturn")}</b></div>` +
      `<div><span>Recursos de IA remotos</span><b title="${esc(gpuTxtTitle)}">${esc(gpuTxt)}</b></div>` +
      `<div><span>Permisos activos</span><b>${rem.solo_lectura ? "Solo lectura" : "Edición completa + IA en GPU remota"}</b></div>` +
      `<div><span>Borrado físico en disco</span><b>${rem.permite_borrar_disco ? "Permitido" : "Protegido (solo papelera reversible)"}</b></div>` +
      `<div class="row-der" style="grid-column:1/-1;gap:8px;flex-wrap:wrap">` +
      `<button class="btn sm danger" data-accion="rem-desconectar">${ic("x")} ${esWeb ? "Cerrar sesión" : "Desconectar y volver a local"}</button>` +
      `</div></div>`;
  }

  const srv = srvEst || {};
  const activo = !!srv.activo;
  const urls = Array.isArray(srv.urls) ? srv.urls : [];
  const sesiones = Array.isArray(srv.sesiones) ? srv.sesiones : [];
  const perfiles = Array.isArray(remPerfiles) ? remPerfiles : [];
  S.remotoPerfiles = perfiles;

  const urlsHtml = urls.length
    ? urls.map(u =>
        `<div class="srv-url-row">` +
        `<div><b class="mono">${esc(u.url)}</b><span class="mu">${esc(u.tipo)}</span></div>` +
        `<button class="btn sm" data-accion="srv-copiar-url" data-u="${esc(u.url)}" title="Copiar dirección">${ic("copy")} Copiar</button>` +
        `</div>`
      ).join("")
    : `<div class="srv-url-row"><div><b class="mono">${esc(srv.url_local || "http://127.0.0.1:8765")}</b><span class="mu">Local (conecta el PC a Wi-Fi/LAN para ver IP de red)</span></div></div>`;

  const sesionesHtml = _renderSesionesServidorHtml(sesiones);

  /* F25: estado sin subagrupar → chips etiquetados «Servidor: Activo/Parado»,
     «Puerto: N», «Conexiones: N» y «Firewall: abierto/pendiente» (cada uno
     dice qué mide; el verde .on lo pone css). */
  const fwBadge = srv.firewall_ok === true
    ? `<span class="srv-chip on"><b>Firewall</b> Abierto</span>`
    : (srv.firewall_ok === false ? `<span class="srv-chip"><b>Firewall</b> Pendiente</span>` : "");

  const perfilesHtml = perfiles.length
    ? `<div class="srv-perfiles">` + perfiles.map((p, idx) =>
        `<div class="srv-url-row">` +
        `<div><b>${esc(p.nombre || p.url)}</b><span class="mu mono">${esc(p.url)}</span></div>` +
        `<div class="row-der" style="gap:6px">` +
        `<button class="btn sm pri" data-accion="rem-conectar-guardado" data-idx="${idx}">Conectar</button>` +
        `<button class="btn sm danger" data-accion="rem-quitar-guardado" data-u="${esc(p.url)}" title="Eliminar servidor guardado">${ic("x")}</button>` +
        `</div></div>`
      ).join("") + `</div>`
    : "";

  return `<div class="sec-head" id="ajSeccionServidor"><h2>Servidor Saturn</h2><span class="mu">abre tu galería y usa tu GPU desde móvil, tablet u otro PC · actívalo para compartir en tu red local o Tailscale</span></div>` +
    `<div class="panel glass srv-panel">` +
    `<div class="srv-head">` +
    `<div class="srv-status-wrap">` +
    `<span class="srv-chip${activo ? " on" : ""}" title="Transporte ${(srv.transporte || "http").toUpperCase()} en tu red privada"><b>Servidor</b> ${activo ? "Activo" : "Parado"}</span>` +
    `<span class="srv-chip"><b>Puerto</b> <span class="mono">${esc(String(srv.puerto || 8765))}</span></span>` +
    `<span class="srv-chip" title="Dispositivos conectados ahora mismo"><b>Conexiones</b> <span id="ajSrvSesCount">${activo ? num(sesiones.length) : "—"}</span></span>` +
    fwBadge +
    `</div>` +
    `<div class="srv-head-acc">` +
    (activo
      ? `<button class="btn danger" data-accion="srv-detener">${ic("pause")} Detener servidor</button>`
      : `<button class="btn pri" data-accion="srv-iniciar">${ic("server")} Iniciar servidor</button>`) +
    `</div></div>` +
    `<div class="srv-grid">` +
    `<div class="srv-col-info">` +
    `<label class="lab">Direcciones para abrir desde otro dispositivo</label>` +
    `<div class="srv-urls">${urlsHtml}</div>` +
    `<div class="srv-pin-box">` +
    `<div><label class="lab" for="srvClave">Clave / PIN de acceso</label>` +
    `<div class="fila"><input class="inp mono" id="srvClave" value="${esc(srv.clave || "")}" placeholder="Mínimo 4 caracteres" spellcheck="false">` +
    `<button class="btn sm" data-accion="srv-regen-clave" title="Generar nuevo PIN y cerrar sesiones anteriores">${ic("refresh")} Regenerar</button></div></div>` +
    `</div>` +
    `<div class="srv-meta-row">` +
    `<div><label class="lab" for="srvNombre">Nombre del servidor</label><input class="inp" id="srvNombre" value="${esc(srv.nombre || "Saturn")}" spellcheck="false"></div>` +
    `<div style="max-width:130px"><label class="lab" for="srvPuerto">Puerto TCP</label><input class="inp mono" id="srvPuerto" type="number" min="1024" max="65535" value="${esc(srv.puerto || 8765)}"></div>` +
    `</div>` +
    `<div class="srv-chks">` +
    `<label class="chk"><input type="checkbox" id="srvAutoIniciar" ${srv.auto_iniciar ? "checked" : ""}> Iniciar servidor automáticamente al abrir Saturn</label>` +
    `<label class="chk"><input type="checkbox" id="srvPermitirEdicion" ${!srv.solo_lectura ? "checked" : ""}> Permitir modificaciones y usar la GPU/IA de este equipo desde clientes remotos</label>` +
    `<label class="chk"><input type="checkbox" id="srvBorrarDisco" ${srv.permite_borrar_disco ? "checked" : ""}> Permitir borrado permanente en disco desde otros dispositivos <span class="mu">(por defecto solo papelera reversible)</span></label>` +
    `<label class="chk"><input type="checkbox" id="srvTlsActivo" ${srv.tls_activo ? "checked" : ""}> Activar HTTPS local cifrado (TLS) <span class="mu">(genera certificado autofirmado o usa uno propio; habilita instalación PWA en móvil)</span></label>` +
    `</div>` +
    `<div class="srv-actions-bar">` +
    `<button class="btn pri sm" data-accion="srv-guardar">${ic("check")} Guardar configuración</button>` +
    `<button class="btn sm" data-accion="srv-firewall" title="Crea la regla de entrada en el Firewall de Windows para el puerto elegido">${ic("shield")} Abrir puerto en Firewall</button>` +
    `<button class="btn sm" id="ajSrvBtnCerrarSes" data-accion="srv-cerrar-sesiones" title="Cierra todas las sesiones remotas activas">${ic("x")} Cerrar sesiones (${num(sesiones.length)})</button>` +
    `</div>` +
    `<div class="srv-ses-box"><div class="srv-ses-head"><label class="lab" style="margin:0">Sesiones activas</label><button type="button" class="mini" data-accion="srv-refrescar-sesiones" title="Comprobar dispositivos conectados ahora">${ic("refresh")} Actualizar</button></div><div id="ajSrvSesiones">${sesionesHtml}</div></div>` +
    `</div>` +
    `<div class="srv-col-qr">` +
    (srv.qr_svg
      ? `<div class="srv-qr-box" title="Escanea con tu móvil o tablet">${srv.qr_svg}</div>`
      : `<div class="srv-qr-box srv-qr-empty">${ic("server")}</div>`) +
    /* F25: el QR llegaba sin caption y la frase de ayuda vivía suelta → caption
       propio debajo y el detalle (URL + Tailscale) como nota menor. */
    `<b class="srv-qr-cap">Escanear para conectar el móvil</b>` +
    `<span class="mu" style="font-size:11.5px;text-align:center">O abre <span class="mono">${esc(srv.url_principal || "")}</span> en cualquier navegador o Saturn. Fuera de casa usa <b>Tailscale</b> sin abrir puertos al router.</span>` +
    `</div></div>` +
    `<p class="mu nota-mini srv-foot-note">Transporte HTTP local: úsalo únicamente en tu red privada (LAN de confianza o <b>Tailscale</b>). Por defecto arranca en solo lectura. Modo sin ventana: <span class="mono">Saturn.exe --server [--bind IP] [--pin CLAVE] [--read-only]</span></p>` +
    `</div>` +
    `<div class="sec-head"><h2>Conectar este Saturn a otro servidor</h2><span class="mu">usa este PC como cliente de otro equipo transmisor</span></div>` +
    `<div class="panel glass">` +
    `<div class="srv-meta-row">` +
    `<div style="flex:2"><label class="lab" for="remUrl">Dirección del servidor Saturn</label><input class="inp mono" id="remUrl" placeholder="http://192.168.1.50:8765" spellcheck="false"></div>` +
    `<div style="flex:1"><label class="lab" for="remPin">Clave / PIN</label><input class="inp mono" id="remPin" type="password" placeholder="••••••"></div>` +
    `<div style="align-self:flex-end"><button class="btn pri" data-accion="rem-conectar">${ic("arrow")} Conectar</button></div>` +
    `</div>` +
    perfilesHtml +
    `</div>`;
}

async function renderAjustes() {
  const e = S.estado || {};
  const mod = e.modelos || {};
  const esRemoto = Boolean(
    (e.servidor_remoto && e.servidor_remoto.remoto)
    || (window.SaturnRemote && typeof window.SaturnRemote.esRemoto === "function" && window.SaturnRemote.esRemoto())
  );
  const a = API();
  const promHw = (!e.hardware && a && typeof a.hardware_info === "function")
    ? safe("hardware_info").catch(() => null)
    : Promise.resolve(null);
  const promCaches = (a && typeof a.caches_tamano === "function")
    ? api("caches_tamano").catch(() => null)
    : (a && typeof a.video_tamano_cache === "function" ? api("video_tamano_cache").catch(() => null) : Promise.resolve(null));
  const promCarp = (a && typeof a.carpetas_vinculadas === "function")
    ? safe("carpetas_vinculadas").catch(() => null)
    : Promise.resolve(null);
  const promUnid = (a && typeof a.listar_unidades === "function")
    ? api("listar_unidades").catch(() => null)
    : Promise.resolve(null);
  const promSrv = (!esRemoto && a && typeof a.servidor_estado === "function")
    ? api("servidor_estado").catch(() => null)
    : Promise.resolve(null);
  const promRem = (!esRemoto && a && typeof a.remoto_perfiles === "function")
    ? api("remoto_perfiles").catch(() => null)
    : Promise.resolve(null);

  const [hwRes, rc, cr, ur, sr, rp] = await Promise.all([promHw, promCaches, promCarp, promUnid, promSrv, promRem]);
  S.unidades = (ur && ur.ok && Array.isArray(ur.unidades)) ? ur.unidades : [];
  if (hwRes && hwRes.hardware) e.hardware = hwRes.hardware;
  let tamVideo = "—";
  let tamThumbs = "—";
  let tamMejoradas = "—";
  if (rc && rc.ok) {
    if (rc.video_bytes !== undefined) {
      tamVideo = bytes(rc.video_bytes || 0);
      tamThumbs = `${bytes(rc.thumbs_bytes || 0)} (${num(rc.thumbs_archivos || 0)} archivos)`;
      tamMejoradas = `${bytes(rc.mejoradas_bytes || 0)} (${num(rc.mejoradas_archivos || 0)} copias)`;
    } else if (rc.bytes !== undefined) {
      tamVideo = bytes(rc.bytes || 0);
    }
  }
  const carpetas = (cr && cr.carpetas) || [];
  const excluidas = (cr && cr.excluidas) || [];
  S.subcarp.carpetas = carpetas;
  S.subcarp.excluidas = excluidas;
  const srvEst = (sr && sr.ok) ? sr : null;
  const remPerfiles = (rp && rp.ok) ? (rp.perfiles || []) : [];
  const listaTemas = (window.VisionAIThemes && window.VisionAIThemes.listarTemas(TEMAS_INFO))
    || TEMAS_INFO.map(([id, nombre, descripcion]) => ({id, nombre, descripcion, personalizado: false}));
  const temaActualObj = listaTemas.find(t => t.id === S.tema);
  const subTemas = `${num(listaTemas.length)} temas en claro y oscuro · añade más en themes/custom/`;

  const hgP = (typeof leerParamsHyperGlass === "function")
    ? leerParamsHyperGlass()
    : { frost: 52, tint: 50, refraction: 67, saturation: 62, surface: 50 };
  const hgSliders = [
    ["frost", "Escarcha", "Desenfoque del cristal tras los paneles"],
    ["tint", "Tinte", "Densidad tonal del cristal oscuro o claro"],
    ["refraction", "Refracción de borde", "Intensidad del filo óptico perimetral"],
    ["saturation", "Saturación de color", "Riqueza de los tonos a través del cristal"],
    ["surface", "Velo de superficie", "Contraste del lienzo de contenido"],
  ];
  const hgInfo = typeof _hgEtiquetaEstado === "function" ? _hgEtiquetaEstado() : { live: false, texto: "Cristal CSS" };
  const bloqueHg =
    `<div class="panel glass hg-tuning" id="hgTuningPanel"${S.tema === "hyperglass" ? "" : " hidden"}>` +
    `<div class="hg-tuning-head">` +
    `<div><div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap"><label class="lab" style="margin:0">Material HyperGlass</label>` +
    `<span class="hg-status-pill${hgInfo.live ? " live" : ""}" id="hgEngineStatus">${esc(hgInfo.texto)}</span></div>` +
    `<span class="mu" style="font-size:11.5px">Ajusta escarcha, tinte, refracción óptica perimetral, saturación y velo en tiempo real.</span></div>` +
    `<button type="button" class="btn sm" data-accion="hg-reset">${ic("refresh")} Restablecer</button>` +
    `</div>` +
    `<div class="hg-tuning-grid">` +
    hgSliders.map(([k, tit, desc]) =>
      `<label class="hg-slider-row" title="${esc(desc)}">` +
      `<span class="hg-slider-top"><b>${esc(tit)}</b><span data-hg-val="${k}">${hgP[k]}%</span></span>` +
      `<input type="range" class="hg-range" min="0" max="100" step="1" value="${hgP[k]}" data-hg-key="${k}" style="--hg-pct:${hgP[k]}%">` +
      `</label>`
    ).join("") +
    `</div></div>`;

  $("#v-ajustes").innerHTML =
    `<div class="greet"><div class="gtext"><h1>Ajustes</h1><p>Apariencia, servidor multidispositivo, catálogo y privacidad.</p></div></div>` +
    `<div class="sec-head"><h2>Apariencia</h2><span class="mu">${esc(subTemas)}</span></div>` +
    /* F3: la tarjeta activa lleva .on + aria-current (anillo y check los estila
       css) y la línea .tema-status nombra tema y modo. El marcador se mantiene
       en vivo con el evento «tema:activo» (C3, al final del fichero). */
    `<div class="grid-temas">` + listaTemas.map(t => {
      const on = S.tema === t.id;
      return `<button class="tema-card glass${on ? " on" : ""}" data-accion="ajuste-tema" data-v="${esc(t.id)}"${on ? ` aria-current="true" title="Tema activo ahora mismo"` : ""}>` +
        `<span class="swatch sw-${esc(t.id)}"${t.personalizado && t.muestra ? ` style="background:${esc(t.muestra)}"` : ""}></span>` +
        `<b>${esc(t.nombre)}${t.personalizado ? ` <small class="mu" style="font-weight:500">(custom)</small>` : ""}</b>` +
        `<span class="mu">${esc(t.descripcion || "")}</span></button>`;
    }).join("") +
    `</div>` +
    `<p class="tema-status" id="ajTemaStatus">Tema activo: <b>${esc((temaActualObj && temaActualObj.nombre) || S.tema)}</b> · Modo ${esc(S.modo === "oscuro" ? "oscuro" : "claro")}</p>` +
    /* F5: «Carpeta de temas» y «Recargar temas» eran acciones de archivos que
       vivían dentro del panel MODO → ahora junto a la rejilla a la que sirven. */
    (esRemoto
      ? ""
      : `<div class="row-der" style="gap:8px;flex-wrap:wrap;margin-top:8px">` +
        `<button class="btn sm" data-accion="temas-carpeta" title="Abre web/themes/custom/ para copiar la plantilla y añadir nuevos temas JSON">${ic("folder")} Carpeta de temas</button>` +
        `<button class="btn sm" data-accion="temas-recargar" title="Recarga nuevos temas JSON sin reiniciar la app">${ic("refresh")} Recargar temas</button>` +
        `</div>`) +
    `<div class="panel glass" style="margin-top:14px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap">` +
    `<div><label class="lab">Modo</label><div class="seg">` +
    `<button class="chip ${S.modo === "claro" ? "on" : ""}" data-accion="ajuste-modo" data-v="claro" aria-pressed="${S.modo === "claro" ? "true" : "false"}">${ic("sun")} Claro</button>` +
    `<button class="chip ${S.modo === "oscuro" ? "on" : ""}" data-accion="ajuste-modo" data-v="oscuro" aria-pressed="${S.modo === "oscuro" ? "true" : "false"}">${ic("moon")} Oscuro</button>` +
    `</div></div>` +
    `</div>` +
    /* B01 (§8.2) + modo Ocultar +18: interruptores globales persistentes en
       gui_settings.json (desactivados por defecto si la clave no existe). */
    `<div class="panel glass" style="margin-top:10px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap">` +
    `<div><label class="lab" id="labBlur18">Blur +18 y privacidad</label>` +
    `<div class="row-der" style="gap:8px;flex-wrap:wrap;justify-content:flex-start">` +
    `<button id="swBlur18" role="switch" aria-checked="${S.blur18Activo ? "true" : "false"}" class="chip ${S.blur18Activo ? "on" : ""}" data-accion="ajuste-blur18" title="Difumina las fotos y vídeos que marques manualmente como +18. Marca de presentación: no toca tus archivos; se puede deshacer con Ctrl+Z.">` +
    `${ic("eye")} Blur +18: ${S.blur18Activo ? "Activado" : "Desactivado"}</button>` +
    `<button id="swBlur18Ocultar" role="switch" aria-checked="${S.blur18Ocultar ? "true" : "false"}" class="chip ${S.blur18Ocultar ? "b18-ocultar" : ""}" data-accion="ajuste-blur18-ocultar" title="Dejar de mostrar en Galería, Personas, Carpetas y Álbumes los archivos marcados como +18 (no borra nada; al desactivarlo vuelven a aparecer).">` +
    `${ic("eye")} Ocultar +18: ${S.blur18Ocultar ? "Activado" : "Desactivado"}</button>` +
    `</div>` +
    `<p class="mu" style="margin:6px 0 0;max-width:66ch">Difumina u oculta lo que marques tú como +18 (también puedes cambiarlo desde el botón «Blur +18» en la Galería). Nunca es automático — sin clasificador ni detección. Apagado, las marcas se conservan pero todo se ve normal.</p></div>` +
    `</div>` +
    bloqueHg +
    _bloqueServidorAjustes(e, srvEst, remPerfiles) +
    `<div class="sec-head"><h2>Biblioteca</h2></div>` +
    `<div class="panel glass kv">` +
    `<div><span>Catálogo</span><b class="mono">${esc(e.catalogo || "—")}</b></div>` +
    `<div><span>Contenido</span><b id="ajContenidoResumen">${num(e.fotos || 0)} fotos · ${num(e.videos || 0)} vídeos · ${num(e.papelera || 0)} en papelera${(S.blur18Ocultar && Number(e.blur18_marcados || 0) > 0) ? ` · ${num(e.blur18_marcados)} oculto${e.blur18_marcados === 1 ? "" : "s"} (+18)` : ""}</b></div>` +
    `<div class="row-der" style="grid-column:1/-1;gap:8px;flex-wrap:wrap">` +
    `<button class="btn sm" data-accion="catalogo-optimizar" title="Poda personas anónimas huérfanas, elimina índices redundantes y compacta SQLite sin tocar tus archivos">${ic("sparkles")} Optimizar catálogo</button>` +
    (esRemoto
      ? ""
      : `<button class="btn sm" data-accion="ajuste-catalogo">${ic("db")} Cambiar catálogo…</button>` +
        `<button class="btn sm" data-accion="mostrar-ruta" data-r="${esc(e.catalogo || "")}">${ic("external")} Mostrar</button>`) +
    `</div></div>` +
    `<div class="sec-head"><h2>Carpetas y subcarpetas vinculadas</h2><span class="mu">deja de leer carpetas o subcarpetas sin borrar archivos</span></div>` +
    bloqueCarpetasVinculadas(carpetas, excluidas, {conSubcarpetas: true}) +
    `<div class="sec-head" id="ajSeccionIndexar"><h2>Añadir discos o carpetas e indexar con IA</h2><span class="mu">puedes elegir varios a la vez · GPU del ${esRemoto ? "servidor" : "equipo"}</span></div>` +
    `<div class="panel glass">` +
    `<p class="mu">Añade uno o varios discos y carpetas sin analizarlos ni moverlos. Aparecerán al instante en la galería con miniaturas; podrás iniciar el análisis con IA cuando quieras.</p>` +
    _bloqueSelectorCarpetasHtml(esRemoto) +
    `<div class="row-der" style="margin-top:10px"><button class="btn pri" data-accion="anadir-carpeta" id="btnAnadir">${ic("upload")} Añadir carpeta (rápido)</button></div>` +
    `<hr style="border:none;border-top:1px solid var(--bd-soft);margin:14px 0">` +
    /* F2: los nombres de motor (SigLIP 2, DINOv2, buffalo_l) pasan al title; el
       texto visible dice qué se hace, no con qué modelo. */
    `<p class="mu" title="Motores de IA: SigLIP 2 (temáticas), DINOv2 (similitud entre fotos y duplicados), buffalo_l (rostros) y pHash (calidad de imagen).">Indexado completo de la carpeta de arriba: calidad de imagen, temáticas, similitud entre fotos, rostros y duplicados. Las filas ya registradas se reutilizan sin duplicarse.</p>` +
    `<label class="chk"><input type="checkbox" id="chkExport"> Crear además <b>copias</b> organizadas por temática<span class="mu"> — nunca mueve los originales.</span></label>` +
    `<div class="row-der" style="margin-top:10px"><button class="btn pri" data-accion="indexar-iniciar" id="btnIndexar">${ic("scan")} Empezar indexado completo</button></div>` +
    `<hr style="border:none;border-top:1px solid var(--bd-soft);margin:14px 0">` +
    `<p class="mu"><b>Analizar biblioteca existente</b>: analiza archivos ya catalogados usando la GPU ${esRemoto ? "del servidor" : "local"} sin mover ni modificar originales.</p>` +
    `<label class="chk" title="Motor de visión SigLIP 2, ejecutado en tu GPU"><input type="checkbox" id="analisisEtiquetas" checked> Clasificar temáticas con IA <span class="mu">(en tu GPU)</span></label>` +
    `<label class="chk" title="Detector de rostros buffalo_l"><input type="checkbox" id="analisisRostros" checked> Detectar y agrupar rostros</label>` +
    `<div class="row-der" style="margin-top:10px;gap:8px;flex-wrap:wrap">` +
    `<button class="btn" data-accion="analizar-biblioteca">${ic("sparkles")} Analizar biblioteca</button>` +
    `<button class="btn pri" data-accion="dups-y-rostros" title="Ejecuta búsqueda de duplicados (GPU/Rust) y detección de rostros en fotos y vídeos (buffalo_l) en paralelo">${ic("copy")} Duplicados + rostros a la vez</button>` +
    `</div>` +
    `</div>` +
    `<div class="sec-head"><h2>Cachés y almacenamiento local</h2></div>` +
    `<div class="panel glass kv">` +
    `<div><span>Caché de vídeos</span><b class="mono" id="ajTamVideo">${esc(tamVideo)}</b></div>` +
    `<div><span>Caché de miniaturas</span><b class="mono" id="ajTamThumbs">${esc(tamThumbs)}</b></div>` +
    `<div><span>Copias Mejorar IA</span><b class="mono">${esc(tamMejoradas)}</b></div>` +
    `<div><span>Transcodificación</span><b title="Vídeo adaptativo (HLS + MP4) generado bajo demanda; los originales nunca se tocan.">A demanda; los originales no se tocan</b></div>` +
    `<div class="row-der" style="grid-column:1/-1;gap:8px;flex-wrap:wrap">` +
    `<button class="btn sm danger" data-accion="vid-cache-limpiar">Limpiar caché de vídeo</button>` +
    `<button class="btn sm" data-accion="thumbs-cache-limpiar" title="Se regeneran automáticamente al navegar; no toca tus originales">Limpiar caché de miniaturas</button>` +
    `</div></div>` +
    `<div class="sec-head"><h2>Aceleración por hardware y motores de IA${esRemoto ? " (servidor)" : ""}</h2></div>` +
    `<div class="panel glass">` +
    (() => {
      const hw = e.hardware || {};
      /* F2: mismo criterio que el resto del panel — texto visible en lenguaje
         claro, nombre del códec/modelo en el title. */
      return `<div class="how-row">${ic(hw.cuda ? "check" : "alert")}<span title="Motores que corren en la GPU: pHash (duplicados), SigLIP 2 (temáticas), DINOv2 (similitud) y buffalo_l (rostros)"><b>GPU CUDA</b>: ${hw.cuda ? `${esc(hw.gpu)} (${hw.vram_total_gb || 0} GB VRAM) — activa para duplicados, temáticas, similitud, rostros y Mejorar IA` : "no detectada (ejecutando en CPU)"}.</span></div>` +
        `<div class="how-row">${ic(hw.nvenc ? "check" : "alert")}<span><b>Vídeo por hardware</b> <span class="mu" title="NVENC: codificación de vídeo en la GPU; NVDEC: decodificación en la GPU">(NVENC / NVDEC)</span>: ${hw.nvenc ? "codificación y decodificación en la GPU (streaming y restauración rápidos)" : "codificación por software (más lenta sin GPU dedicada)"}.</span></div>`;
    })() +
    `<div class="how-row">${ic(mod.siglip2 ? "check" : "alert")}<span><b>Temáticas con IA</b> <span class="mu" title="Modelo de visión SigLIP 2">(SigLIP 2)</span>: ${mod.siglip2 ? "pesos encontrados (GPU)." : `no encontrados — coloca los pesos en <span class="mono">models/</span>.`}</span></div>` +
    `<div class="how-row">${ic(mod.dinov2 ? "check" : "alert")}<span><b>Similitud entre fotos</b> <span class="mu" title="Modelo de embeddings DINOv2; base de «No es duplicado» y de los pares">(DINOv2)</span>: ${mod.dinov2 ? "pesos encontrados (GPU)." : `no encontrados — coloca los pesos en <span class="mono">models/dinov2-small/</span>.`}</span></div>` +
    `<div class="how-row">${ic(mod.buffalo ? "check" : "alert")}<span><b>Rostros</b> <span class="mu" title="Detector buffalo_l (licencia de investigación, sin uso comercial)">(buffalo_l)</span>: ${mod.buffalo ? `pesos encontrados (${esc((e.hardware && e.hardware.ort_provider) || "CPU")})` : "no encontrados"} — licencia de investigación, sin uso comercial.</span></div>` +
    `</div>` +
    `<div class="sec-head"><h2>Datos y privacidad</h2></div>` +
    `<div class="panel glass">` +
    `<div class="how-row">${ic("db")}<span><b>Privacidad total</b>: sin nube de terceros; el análisis y la transmisión ocurren exclusivamente en tu equipo y tu red privada.</span></div>` +
    `<div class="how-row">${ic("shield")}<span><b>Originales a salvo</b>: la app nunca mueve ni renombra tus archivos; la papelera los retira del catálogo 30 días (reversible) y solo vaciarla o borrarlos individualmente —con confirmación explícita— los elimina del disco.</span></div>` +
    `<div class="how-row">${ic("info")}<span><b>Licencias</b>: buffalo_l (investigación/no comercial), SigLIP 2 y OpenCLIP (sus licencias), Oxford-IIIT Pets CC BY-SA 4.0.</span></div>` +
    `</div>`;
  /* La vieja nota de pie «Saturn · Tema actual: X» (#ajTemaNota) vive ahora como
     línea .tema-status#ajTemaStatus junto a la rejilla (F3); el sincronizador de
     app.js la busca por id y, si no existe, es un no-op vigilado. */
  _cablearSelectorCarpetas($("#v-ajustes"));
  const hgPanel = $("#hgTuningPanel");
  if (hgPanel && typeof aplicarParamsHyperGlass === "function") {
    hgPanel.querySelectorAll("input.hg-range[data-hg-key]").forEach(inp => {
      const k = inp.dataset.hgKey;
      const lbl = hgPanel.querySelector(`[data-hg-val="${k}"]`);
      const sync = guardar => {
        const v = Math.max(0, Math.min(100, Math.round(Number(inp.value) || 0)));
        if (lbl) lbl.textContent = `${v}%`;
        inp.style.setProperty("--hg-pct", `${v}%`);
        aplicarParamsHyperGlass({ [k]: v }, guardar);
      };
      inp.addEventListener("input", () => sync(false));
      inp.addEventListener("change", () => sync(true));
    });
  }
  cablearSubcarpetas($("#v-ajustes"));
  if (!esRemoto && srvEst && srvEst.activo) {
    iniciarPollServidorAjustes();
  } else {
    detenerPollServidorAjustes();
  }
}

/* ---- F3/C3: marcador de tema activo en vivo ---------------------------------
   CORE despacha «tema:activo» en document desde aplicarTema/aplicarModo (también
   al cambiar la estética desde el popover de Apariencia, que no repinta esta
   vista). Aquí se sincronizan: tarjeta activa (.on + aria-current), segmentado
   Claro|Oscuro, visibilidad del panel HyperGlass y la línea .tema-status
   «Tema activo: X · Modo Y». El disparador es el evento, no el clic: llegar
   igual desde cualquier camino (tarjeta, popover, atajo) deja el mismo estado. */
function _nombreTemaAjustes(id) {
  const tObj = (window.VisionAIThemes && window.VisionAIThemes.buscarTema(id, TEMAS_INFO)) || null;
  const tInfo = (typeof TEMAS_INFO !== "undefined" && Array.isArray(TEMAS_INFO))
    ? TEMAS_INFO.find(t => t[0] === id) : null;
  return (tObj && tObj.nombre) || (tInfo && tInfo[1]) || id;
}
function pintaMarcadorTemaActivo(tema, modo) {
  const t = tema || (typeof S !== "undefined" && S.tema) || "";
  const m = modo || (typeof S !== "undefined" && S.modo) || "claro";
  const sec = (typeof $ === "function") ? $("#v-ajustes") : null;
  if (!sec || !sec.children || !sec.children.length) return;
  sec.querySelectorAll(".tema-card").forEach(c => {
    const on = !!(c.dataset && c.dataset.v === t);
    c.classList.toggle("on", on);
    if (on) c.setAttribute("aria-current", "true");
    else c.removeAttribute("aria-current");
  });
  sec.querySelectorAll('[data-accion="ajuste-modo"]').forEach(c => {
    const on = !!(c.dataset && c.dataset.v === m);
    c.classList.toggle("on", on);
    if (typeof c.setAttribute === "function") c.setAttribute("aria-pressed", on ? "true" : "false");
  });
  const st = $("#ajTemaStatus");
  if (st) st.innerHTML = `Tema activo: <b>${esc(_nombreTemaAjustes(t))}</b> · Modo ${esc(m === "oscuro" ? "oscuro" : "claro")}`;
  const hgBox = $("#hgTuningPanel");
  if (hgBox) hgBox.hidden = t !== "hyperglass";
}
document.addEventListener("tema:activo", ev => {
  const d = (ev && ev.detail) || {};
  pintaMarcadorTemaActivo(d.tema, d.modo);
});
