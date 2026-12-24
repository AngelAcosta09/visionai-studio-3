"use strict";
/* ============================================================================
   VisionAI Studio 3 — Vista Ajustes, Temas e Indexado (web/js/ajustes.js)
   Renderiza los temas integrados y personalizados desde VisionAIThemes,
   carpetas/subcarpetas vinculadas, indexado en 2 pasos, cachés y hardware.
   ==========================================================================*/

async function renderAjustes() {
  const e = S.estado || {};
  const mod = e.modelos || {};
  if (!e.hardware && API() && typeof API().hardware_info === "function") {
    const hwRes = await safe("hardware_info");
    if (hwRes && hwRes.hardware) e.hardware = hwRes.hardware;
  }
  let tamVideo = "—";
  let tamThumbs = "—";
  let tamMejoradas = "—";
  try {
    if (API() && typeof API().caches_tamano === "function") {
      const rc = await api("caches_tamano");
      if (rc && rc.ok) {
        tamVideo = bytes(rc.video_bytes || 0);
        tamThumbs = `${bytes(rc.thumbs_bytes || 0)} (${num(rc.thumbs_archivos || 0)} archivos)`;
        tamMejoradas = `${bytes(rc.mejoradas_bytes || 0)} (${num(rc.mejoradas_archivos || 0)} copias)`;
      }
    } else {
      const r = await api("video_tamano_cache");
      if (r && r.ok) tamVideo = bytes(r.bytes || 0);
    }
  } catch (_) {}
  let carpetas = [];
  let excluidas = [];
  if (API() && typeof API().carpetas_vinculadas === "function") {
    const cr = await safe("carpetas_vinculadas");
    carpetas = (cr && cr.carpetas) || [];
    excluidas = (cr && cr.excluidas) || [];
    S.subcarp.carpetas = carpetas;
    S.subcarp.excluidas = excluidas;
  }
  const listaTemas = (window.VisionAIThemes && window.VisionAIThemes.listarTemas(TEMAS_INFO))
    || TEMAS_INFO.map(([id, nombre, descripcion]) => ({id, nombre, descripcion, personalizado: false}));
  const temaActualObj = listaTemas.find(t => t.id === S.tema);
  const subTemas = `${num(listaTemas.length)} temas en claro y oscuro · añade más en themes/custom/`;

  $("#v-ajustes").innerHTML =
    `<div class="greet"><div class="gtext"><h1>Ajustes</h1><p>Apariencia, catálogo y privacidad. Todo se guarda en este equipo.</p></div></div>` +
    `<div class="sec-head"><h2>Apariencia</h2><span class="mu">${esc(subTemas)}</span></div>` +
    `<div class="grid-temas">` + listaTemas.map(t =>
      `<button class="tema-card glass ${S.tema === t.id ? "on" : ""}" data-accion="ajuste-tema" data-v="${esc(t.id)}">` +
      `<span class="swatch sw-${esc(t.id)}"${t.personalizado && t.muestra ? ` style="background:${esc(t.muestra)}"` : ""}></span>` +
      `<b>${esc(t.nombre)}${t.personalizado ? ` <small class="mu" style="font-weight:500">(custom)</small>` : ""}</b>` +
      `<span class="mu">${esc(t.descripcion || "")}</span></button>`).join("") +
    `</div>` +
    `<div class="panel glass" style="margin-top:14px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap">` +
    `<div><label class="lab">Modo</label><div class="seg">` +
    `<button class="chip ${S.modo === "claro" ? "on" : ""}" data-accion="ajuste-modo" data-v="claro">${ic("sun")} Claro</button>` +
    `<button class="chip ${S.modo === "oscuro" ? "on" : ""}" data-accion="ajuste-modo" data-v="oscuro">${ic("moon")} Oscuro</button>` +
    `</div></div>` +
    `<div class="row-der" style="gap:8px;flex-wrap:wrap">` +
    `<button class="btn sm" data-accion="temas-carpeta" title="Abre web/themes/custom/ para copiar la plantilla y añadir nuevos temas JSON">${ic("folder")} Carpeta de temas</button>` +
    `<button class="btn sm" data-accion="temas-recargar" title="Recarga nuevos temas JSON sin reiniciar la app">${ic("refresh")} Recargar temas</button>` +
    `</div></div>` +
    `<div class="sec-head"><h2>Biblioteca</h2></div>` +
    `<div class="panel glass kv">` +
    `<div><span>Catálogo</span><b class="mono">${esc(e.catalogo || "—")}</b></div>` +
    `<div><span>Contenido</span><b id="ajContenidoResumen">${num(e.fotos || 0)} fotos · ${num(e.videos || 0)} vídeos · ${num(e.papelera || 0)} en papelera</b></div>` +
    `<div class="row-der" style="grid-column:1/-1;gap:8px">` +
    `<button class="btn sm" data-accion="ajuste-catalogo">${ic("db")} Cambiar catálogo…</button>` +
    `<button class="btn sm" data-accion="mostrar-ruta" data-r="${esc(e.catalogo || "")}">${ic("external")} Mostrar</button>` +
    `</div></div>` +
    `<div class="sec-head"><h2>Carpetas y subcarpetas vinculadas</h2><span class="mu">deja de leer carpetas o subcarpetas sin borrar archivos</span></div>` +
    bloqueCarpetasVinculadas(carpetas, excluidas, {conSubcarpetas: true}) +
    `<div class="sec-head" id="ajSeccionIndexar"><h2>Añadir carpetas e indexar con IA</h2><span class="mu">flujo en 2 pasos, 100 % local</span></div>` +
    `<div class="panel glass">` +
    `<p class="mu">Añade tus fotos y vídeos sin analizarlos ni moverlos. Aparecerán al instante en la galería; podrás iniciar el análisis con IA cuando quieras.</p>` +
    `<label class="lab" for="inpCarpeta">Carpeta o unidad de disco</label>` +
    `<div class="fila"><input class="inp" id="inpCarpeta" value="${esc(S.carpeta)}" placeholder="D:\\ o C:\\Users\\tu\\Pictures" spellcheck="false">` +
    `<button class="btn" data-accion="indexar-explorar">${ic("folder")} Examinar…</button></div>` +
    `<div class="row-der" style="margin-top:10px"><button class="btn pri" data-accion="anadir-carpeta" id="btnAnadir">${ic("upload")} Añadir carpeta (rápido)</button></div>` +
    `<hr style="border:none;border-top:1px solid var(--bd-soft);margin:14px 0">` +
    `<p class="mu">Indexado completo de la carpeta de arriba (calidad, SigLIP 2, DINOv2, rostros buffalo_l y duplicados). Las filas ya registradas se reutilizan sin duplicarse.</p>` +
    `<label class="chk"><input type="checkbox" id="chkExport"> Crear además <b>copias</b> organizadas por temática<span class="mu"> — nunca mueve los originales.</span></label>` +
    `<div class="row-der" style="margin-top:10px"><button class="btn pri" data-accion="indexar-iniciar" id="btnIndexar">${ic("scan")} Empezar indexado completo</button></div>` +
    `<hr style="border:none;border-top:1px solid var(--bd-soft);margin:14px 0">` +
    `<p class="mu"><b>Analizar biblioteca existente</b>: analiza archivos ya catalogados usando tu GPU sin mover ni modificar originales.</p>` +
    `<label class="chk"><input type="checkbox" id="analisisEtiquetas" checked> Clasificar temáticas con IA (SigLIP 2 en GPU)</label>` +
    `<label class="chk"><input type="checkbox" id="analisisRostros" checked> Detectar y agrupar rostros (buffalo_l)</label>` +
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
    `<div><span>Transcodificación</span><b>A demanda (HLS + MP4); los originales no se tocan</b></div>` +
    `<div class="row-der" style="grid-column:1/-1;gap:8px;flex-wrap:wrap">` +
    `<button class="btn sm danger" data-accion="vid-cache-limpiar">Limpiar caché de vídeo</button>` +
    `<button class="btn sm" data-accion="thumbs-cache-limpiar" title="Se regeneran automáticamente al navegar; no toca tus originales">Limpiar caché de miniaturas</button>` +
    `</div></div>` +
    `<div class="sec-head"><h2>Aceleración por hardware y motores de IA</h2></div>` +
    `<div class="panel glass">` +
    (() => {
      const hw = e.hardware || {};
      return `<div class="how-row">${ic(hw.cuda ? "check" : "alert")}<span><b>GPU CUDA</b>: ${hw.cuda ? `${esc(hw.gpu)} (${hw.vram_total_gb || 0} GB VRAM) — activa para pHash de duplicados, SigLIP 2, DINOv2 y Mejorar IA` : "no detectada (ejecutando en CPU)"}.</span></div>` +
        `<div class="how-row">${ic(hw.nvenc ? "check" : "alert")}<span><b>Vídeo por hardware (NVENC / NVDEC)</b>: ${hw.nvenc ? "h264_nvenc y decodificación HW activos para streaming HLS y restauración" : "codificación por software (libx264)"}.</span></div>`;
    })() +
    `<div class="how-row">${ic(mod.siglip2 ? "check" : "alert")}<span><b>SigLIP 2</b> (temáticas): ${mod.siglip2 ? "pesos encontrados (GPU)." : `no encontrados — coloca los pesos en <span class="mono">models/</span>.`}</span></div>` +
    `<div class="how-row">${ic(mod.dinov2 ? "check" : "alert")}<span><b>DINOv2</b> (similitud y duplicados): ${mod.dinov2 ? "pesos encontrados (GPU)." : `no encontrados — coloca los pesos en <span class="mono">models/dinov2-small/</span>.`}</span></div>` +
    `<div class="how-row">${ic(mod.buffalo ? "check" : "alert")}<span><b>buffalo_l</b> (rostros): ${mod.buffalo ? `pesos encontrados (${esc((e.hardware && e.hardware.ort_provider) || "CPU")})` : "no encontrados"} — licencia de investigación, sin uso comercial.</span></div>` +
    `</div>` +
    `<div class="sec-head"><h2>Datos y privacidad</h2></div>` +
    `<div class="panel glass">` +
    `<div class="how-row">${ic("db")}<span><b>100 % local</b>: sin red en ejecución; el análisis ocurre en tu CPU/GPU.</span></div>` +
    `<div class="how-row">${ic("shield")}<span><b>Originales a salvo</b>: la app nunca mueve ni renombra tus archivos; la papelera los retira del catálogo 30 días (reversible) y solo vaciarla o borrarlos individualmente —con confirmación explícita— los elimina del disco.</span></div>` +
    `<div class="how-row">${ic("info")}<span><b>Licencias</b>: buffalo_l (investigación/no comercial), SigLIP 2 y OpenCLIP (sus licencias), Oxford-IIIT Pets CC BY-SA 4.0.</span></div>` +
    `</div>` +
    `<p class="mu nota-mini" id="ajTemaNota" style="margin:16px 4px">VisionAI Studio 3 · Tema actual: ${esc((temaActualObj && temaActualObj.nombre) || S.tema)}.</p>`;
  const inpCarpAj = $("#inpCarpeta");
  if (inpCarpAj) inpCarpAj.addEventListener("change", () => { S.carpeta = inpCarpAj.value.trim(); });
  cablearSubcarpetas($("#v-ajustes"));
}
