const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { createContext, runInContext } = require('node:vm');

const { leerAppBundle } = require('./_gui_web_bundle.cjs');
const appSource = leerAppBundle();
const vcSource = readFileSync(join(__dirname, '../src/visionai/gui_web/web/js/virtual_chunks.js'), 'utf8');
const indexHtml = readFileSync(join(__dirname, '../src/visionai/gui_web/web/index.html'), 'utf8');
const mobileCss = readFileSync(join(__dirname, '../src/visionai/gui_web/web/css/mobile.css'), 'utf8');

function defer() {
  let resolve, reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

function crearDomMini() {
  const listenersDoc = new Map();
  const listenersWin = new Map();
  const sections = new Map();
  const timers = new Map();
  let seq = 0;

  const mkEl = (tag = 'DIV', extra = {}) => {
    const evs = new Map();
    const classes = new Set();
    const attrs = new Map();
    const el = Object.assign({
      tagName: tag.toUpperCase(),
      dataset: {},
      style: { setProperty(k, v) { this[k] = v; } },
      children: [],
      hidden: false,
      isConnected: true,
      textContent: '',
      innerHTML: '',
      value: '',
      clientWidth: 1000,
      clientHeight: 800,
      scrollTop: 0,
      addEventListener(ev, fn) {
        if (!evs.has(ev)) evs.set(ev, []);
        evs.get(ev).push(fn);
      },
      removeEventListener(ev, fn) {
        if (!evs.has(ev)) return;
        evs.set(ev, evs.get(ev).filter(f => f !== fn));
      },
      _emit(ev, arg) {
        for (const fn of (evs.get(ev) || [])) fn(arg);
      },
      _listenerCount(ev) { return (evs.get(ev) || []).length; },
      click() { this._clicked = (this._clicked || 0) + 1; },
      focus() { document.activeElement = this; },
      setAttribute(k, v) { attrs.set(k, String(v)); },
      getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
      removeAttribute(k) { attrs.delete(k); },
      closest() { return null; },
      contains(x) { return x === this; },
      querySelector: () => null,
      querySelectorAll: () => [],
      classList: {
        add(...cs) { cs.forEach(c => classes.add(c)); },
        remove(...cs) { cs.forEach(c => classes.delete(c)); },
        contains(c) { return classes.has(c); },
        toggle(c, on) {
          const val = on === undefined ? !classes.has(c) : !!on;
          if (val) classes.add(c); else classes.delete(c);
          return val;
        },
      },
    }, extra);
    return el;
  };

  const document = {
    readyState: 'loading',
    activeElement: null,
    hidden: false,
    body: mkEl('BODY'),
    documentElement: mkEl('HTML'),
    addEventListener(ev, fn) {
      if (!listenersDoc.has(ev)) listenersDoc.set(ev, []);
      listenersDoc.get(ev).push(fn);
    },
    removeEventListener(ev, fn) {
      if (!listenersDoc.has(ev)) return;
      listenersDoc.set(ev, listenersDoc.get(ev).filter(f => f !== fn));
    },
    _emit(ev, arg) {
      for (const fn of (listenersDoc.get(ev) || [])) fn(arg);
    },
    _listenerCount(ev) { return (listenersDoc.get(ev) || []).length; },
    querySelector: sel => sections.get(sel) || null,
    querySelectorAll: () => [],
    createElement: tag => mkEl(tag),
  };

  const api = {};
  const windowObj = {
    pywebview: { api },
    innerHeight: 800,
    innerWidth: 1200,
    addEventListener(ev, fn) {
      if (!listenersWin.has(ev)) listenersWin.set(ev, []);
      listenersWin.get(ev).push(fn);
    },
    removeEventListener() {},
    requestAnimationFrame: fn => { timers.set(++seq, fn); return seq; },
    cancelAnimationFrame: id => timers.delete(id),
  };

  const context = createContext({
    document,
    window: windowObj,
    IntersectionObserver: class { observe() {} unobserve() {} disconnect() {} },
    requestAnimationFrame: windowObj.requestAnimationFrame,
    cancelAnimationFrame: windowObj.cancelAnimationFrame,
    setTimeout: fn => { timers.set(++seq, fn); return seq; },
    clearTimeout: id => timers.delete(id),
    setInterval: () => 0,
    clearInterval: () => {},
    console,
    Date,
    Math,
    Map,
    Set,
    Array,
    Number,
    String,
    Object,
    Promise,
  });
  runInContext(appSource, context);
  return {
    api, document, window: windowObj, sections, timers, context, mkEl,
    run: expr => runInContext(expr, context),
    async flushTimers() {
      const tasks = [...timers.values()];
      timers.clear();
      for (const fn of tasks) await fn();
    },
  };
}

test('P1 · wireEventos es idempotente y no duplica listeners tras reintentos de arranque', () => {
  const h = crearDomMini();
  const q = h.mkEl('INPUT');
  const tgl = h.mkEl('BUTTON');
  const cancel = h.mkEl('BUTTON');
  h.sections.set('#q', q);
  h.sections.set('#tglModo', tgl);
  h.sections.set('#progCancel', cancel);

  h.run('wireEventos()');
  const clicks1 = h.document._listenerCount('click');
  const keys1 = h.document._listenerCount('keydown');
  const qInputs1 = q._listenerCount('input');

  // Segundo intento de arranque
  h.run('wireEventos()');
  assert.equal(h.document._listenerCount('click'), clicks1, 'no debe duplicar click');
  assert.equal(h.document._listenerCount('keydown'), keys1, 'no debe duplicar keydown');
  assert.equal(q._listenerCount('input'), qInputs1, 'no debe duplicar input en #q');
});

test('P1 · visor-fav captura el ID al iniciar y no pisa el visor si el usuario avanzó o cerró', async () => {
  const h = crearDomMini();
  const visor = h.mkEl('DIV');
  visor.classList.add('on');
  h.sections.set('#visor', visor);

  const favPending = defer();
  const calls = [];
  h.api.favorito = (ids, val) => {
    calls.push([Array.from(ids), val]);
    return favPending.promise;
  };
  let reabiertos = [];
  h.context.abrirVisor = (...args) => { reabiertos.push(args); };
  h.run(`
    S.items = [{id: 11, favorito: false}, {id: 22, favorito: false}];
    S.visorId = 11;
    S.visorDatos = {ok: true, item: {id: 11, favorito: false}};
    refrescar = async () => {};
    toast = () => {};
  `);

  const op = h.run('manejarAccion({dataset: {accion: "visor-fav"}})');
  // Antes de que responda el backend, el usuario avanza al archivo 22
  h.run('S.visorId = 22; S.visorDatos = {ok: true, item: {id: 22, favorito: false}};');
  favPending.resolve({ok: true});
  await op;

  assert.deepEqual(calls, [[[11], true]], 'debe guardar el favorito sobre el archivo 11');
  assert.equal(h.run('S.items[0].favorito'), true, 'actualiza el estado del archivo 11');
  assert.equal(h.run('S.items[1].favorito'), false, 'no contamina el archivo 22');
  assert.equal(reabiertos.length, 0, 'no debe reabrir el archivo 11 sobre el visor que ya está en el 22');
});

test('P1 · Enter y Espacio activan miniaturas .ph con role="button"', () => {
  const h = crearDomMini();
  h.sections.set('#q', h.mkEl('INPUT'));
  h.sections.set('#tglModo', h.mkEl('BUTTON'));
  h.sections.set('#progCancel', h.mkEl('BUTTON'));
  h.sections.set('#scrim', h.mkEl('DIV'));
  h.sections.set('#visor', h.mkEl('DIV'));
  h.run('wireEventos()');

  const ph = h.mkEl('FIGURE');
  ph.classList.add('ph');
  ph.setAttribute('role', 'button');
  ph.closest = sel => (sel.includes('.ph') ? ph : null);
  h.document.activeElement = ph;

  let prevented = 0;
  h.document._emit('keydown', {
    key: 'Enter', target: ph, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false,
    preventDefault() { prevented++; },
  });
  h.document._emit('keydown', {
    key: ' ', target: ph, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false,
    preventDefault() { prevented++; },
  });
  assert.equal(ph._clicked, 2, 'Enter y Espacio deben disparar click() en la miniatura');
  assert.equal(prevented, 2);
});

test('P2 · navegar con go() cancela búsqueda pendiente (desktop y móvil)', async () => {
  const h = crearDomMini();
  const q = h.mkEl('INPUT');
  h.sections.set('#q', q);
  h.sections.set('#tglModo', h.mkEl('BUTTON'));
  h.sections.set('#progCancel', h.mkEl('BUTTON'));
  h.sections.set('#v-galeria', h.mkEl('SECTION'));
  h.sections.set('#v-albumes', h.mkEl('SECTION'));
  let mobCancelado = 0;
  h.window.SaturnMobile = {
    cancelarBusquedaPendiente() { mobCancelado++; },
    sincronizar() {},
  };
  const queries = [];
  h.api.listar = req => { queries.push(req.q); return {items: [], total: 0}; };
  h.run('S.vista = "galeria"; renderAlbumes = async () => {}; renderRight = () => {}; wireEventos()');

  q._emit('input', {target: {value: 'playa'}});
  assert.ok(h.timers.size > 0, 'el debounce debe quedar programado');
  await h.run('go("albumes")');
  await h.flushTimers();

  assert.equal(h.run('S.vista'), 'albumes', 'la búsqueda cancelada no devuelve a galería');
  assert.equal(mobCancelado, 1, 'también cancela el debounce móvil');
  assert.deepEqual(queries, [], 'no dispara una consulta de búsqueda tardía');
});

test('P1 y P2 · virtual_chunks preserva tarjetas ante fallo de página y consulta geometría en O(log N) con 60k ítems', async () => {
  let rectReads = 0;
  let midScrollTop = 0;
  const mkPage = (idx, hPx) => {
    const classes = new Set();
    const el = {
      tagName: 'DIV',
      dataset: { vpage: String(idx), mounted: '0' },
      style: { height: `${hPx}px` },
      _html: '',
      isConnected: true,
      _top: idx * (hPx + 10),
      _h: hPx,
      get offsetTop() { rectReads++; return this._top; },
      get offsetHeight() { rectReads++; return this._h; },
      getBoundingClientRect() {
        rectReads++;
        const top = this._top - midScrollTop;
        return { top, bottom: top + this._h, height: this._h };
      },
      set innerHTML(v) { this._html = v; },
      get innerHTML() { return this._html; },
      querySelectorAll: () => [],
      querySelector: () => null,
      addEventListener() {},
      remove() { this._removed = true; },
      classList: {
        add(...cs) { cs.forEach(c => classes.add(c)); },
        remove(...cs) { cs.forEach(c => classes.delete(c)); },
        toggle(c, on) { const v = on === undefined ? !classes.has(c) : !!on; if (v) classes.add(c); else classes.delete(c); return v; },
        contains(c) { return classes.has(c); },
      },
    };
    return el;
  };

  const mid = {
    get scrollTop() { return midScrollTop; },
    set scrollTop(v) { midScrollTop = v; },
    clientHeight: 800,
    scrollHeight: 400000,
    getBoundingClientRect() { return { top: 0, bottom: 800, height: 800 }; },
  };
  const ctxWin = {
    S: { tamThumb: 220, gridPerfecto: true, thumbsBase: '', itemsPorId: new Map() },
    MCOL_GAP: 10,
    innerHeight: 800,
    requestAnimationFrame: fn => { fn(); return 1; },
    cancelAnimationFrame() {},
    addEventListener() {},
  };
  const doc = {
    getElementById: id => (id === 'mid' ? mid : null),
    querySelector: () => null,
    querySelectorAll: () => [],
  };
  const ctx = createContext({
    window: ctxWin,
    document: doc,
    Math, Map, Set, Array, Number, String, Object, Promise, Date,
    setTimeout: () => 0,
    clearTimeout: () => {},
  });
  runInContext(vcSource, ctx);
  const VScroll = ctxWin.VisionAIScroll;
  assert.ok(VScroll, 'VisionAIScroll debe quedar expuesto');

  // 1) Fallo de página 1 en una lista de 4 ítems (2 por página): conserva los 2 cargados y permite reintentar
  let intentosP1 = 0;
  const html4 = VScroll.crearHtml({
    gridId: 'grid-test-err',
    total: 4,
    itemsIniciales: [{ id: 1, ancho: 400, alto: 300 }, { id: 2, ancho: 400, alto: 300 }],
    W: 900,
    renderItem: it => `<figure class="ph" data-id="${it.id}"></figure>`,
    fetchPage: async (offset) => {
      assert.equal(offset, 2);
      intentosP1++;
      if (intentosP1 === 1) return null; // simula fallo temporal de red/API
      return [{ id: 3, ancho: 400, alto: 300 }, { id: 4, ancho: 400, alto: 300 }];
    },
  });
  assert.match(html4, /data-vscroll="grid-test-err"/);
  assert.match(html4, /data-id="1"/);
  assert.match(html4, /data-id="2"/);
  const p0 = mkPage(0, 200);
  // Página 0 ya viene pre-montada en el HTML emitido por crearHtml
  p0.dataset.mounted = '1';
  p0.innerHTML = '<figure class="ph" data-id="1"></figure><figure class="ph" data-id="2"></figure>';
  const p1 = mkPage(1, 200);
  const grid4 = {
    id: 'grid-test-err',
    dataset: { vscroll: 'grid-test-err' },
    clientWidth: 900,
    isConnected: true,
    children: [p0, p1],
    closest: () => null,
    querySelectorAll: sel => (sel === '.vpage' ? [p0, p1] : []),
    querySelector: sel => (sel === '.vpage[data-vpage="0"]' ? p0 : (sel === '.vpage[data-vpage="1"]' ? p1 : null)),
  };
  const sec4 = { isConnected: true, querySelectorAll: sel => (sel.includes('data-vscroll') ? [grid4] : []) };
  VScroll.actualizar(sec4, true);
  await new Promise(r => setImmediate(r));
  await new Promise(r => setImmediate(r));
  // La página 1 falló, pero el total NO se truncó y la página 0 sigue montada con sus 2 tarjetas
  assert.equal(p0.dataset.mounted, '1');
  assert.match(p0.innerHTML, /data-id="1"/);
  assert.equal(p1.classList.contains('vpage-error'), true, 'página 1 debe marcar error recuperable');
  assert.match(p1.innerHTML, /Reintentar/);
  assert.equal(p1._removed, undefined, 'página 1 no se elimina ni trunca la lista');

  // Reintento (simular cooldown vencido + nuevo barrido): carga la página 1 con ítems 3 y 4
  const origNow = ctx.Date.now;
  ctx.Date.now = () => origNow() + 10000;
  VScroll.actualizar(sec4, true);
  await new Promise(r => setImmediate(r));
  await new Promise(r => setImmediate(r));
  ctx.Date.now = origNow;
  assert.equal(p1.dataset.mounted, '1');
  assert.match(p1.innerHTML, /data-id="3"/);
  assert.match(p1.innerHTML, /data-id="4"/);

  // 2) Escala a 60.000 elementos (500 páginas de 120): búsqueda binaria O(log N), no 500 lecturas DOM
  const nPages = 500;
  const pageEls = [];
  for (let i = 0; i < nPages; i++) pageEls.push(mkPage(i, 600));
  VScroll.crearHtml({
    gridId: 'grid-60k',
    total: 60000,
    itemsIniciales: Array.from({ length: 120 }, (_, i) => ({ id: i + 1, ancho: 400, alto: 300 })),
    W: 1000,
    renderItem: it => `<figure class="ph" data-id="${it.id}"></figure>`,
    fetchPage: async () => [],
  });
  const grid60k = {
    id: 'grid-60k',
    dataset: { vscroll: 'grid-60k' },
    clientWidth: 1000,
    isConnected: true,
    children: pageEls,
    closest: () => null,
    querySelectorAll: sel => (sel === '.vpage' ? pageEls : []),
    querySelector: () => null,
  };
  const sec60k = { isConnected: true, querySelectorAll: sel => (sel.includes('data-vscroll') ? [grid60k] : []) };
  midScrollTop = 150000; // mitad de una biblioteca de 60.000 fotos
  rectReads = 0;
  VScroll.actualizar(sec60k, true);
  assert.ok(rectReads > 0 && rectReads < 60, `Se esperaban entre 1 y 59 consultas geométricas con búsqueda binaria, hubo ${rectReads}`);
});

test('P2 · contratos de accesibilidad HTML y selector móvil .videob', () => {
  assert.match(indexHtml, /<input[^>]*id="q"[^>]*aria-label="[^"]+"/, '#q debe tener aria-label persistente');
  assert.match(indexHtml, /<button[^>]*type="button"[^>]*id="pillLocal"/, '#pillLocal debe ser botón HTML nativo');
  assert.match(mobileCss, /body\.modo-movil\s+\.ph\s+\.videob\b/, 'mobile.css debe apuntar a .videob');
  assert.doesNotMatch(mobileCss, /body\.modo-movil\s+\.ph\s+\.vidb\b/, 'no debe quedar el selector muerto .vidb');
});

test('Vídeo · abrirVisor muestra el visor al instante sin bloquearse esperando a video_src', async () => {
  const h = crearDomMini();
  const visor = h.mkEl('DIV');
  h.sections.set('#visor', visor);
  const srcPending = defer();
  h.api.video_src = () => srcPending.promise;
  h.api.detalle = () => ({
    ok: true,
    item: { id: 77, video: true, nombre: 'largo.mov', ruta: 'F:\\largo.mov', ancho: 1920, alto: 1080 },
    caras: [],
    similar: [],
    quality: {},
  });
  let cableado = null;
  h.context.cablegarVideo = (_root, fid, promSrc) => { cableado = { fid, promSrc }; };
  h.run('S.itemsPorId = new Map([[77, {id: 77, video: true}]]); S.thumbsBase = "http://127.0.0.1:9/thumb/";');

  // abrirVisor debe completar y mostrar #visor AUNQUE video_src siga pendiente
  await h.run('abrirVisor(77)');
  assert.equal(visor.classList.contains('on'), true, 'el visor debe abrirse inmediatamente sin esperar a video_src');
  assert.match(visor.innerHTML, /<video class="vp-video" poster="http:\/\/127\.0\.0\.1:9\/thumb\/77\?tam=/);
  assert.ok(cableado && cableado.fid === 77 && typeof cableado.promSrc.then === 'function',
    'la promesa video_src en vuelo se pasa a cablegarVideo sin bloquear el DOM');
  srcPending.resolve({ ok: true, src: 'http://127.0.0.1:9/media/t/77', modo: 'nativo' });
});

test('Fase 1 · botón #btnBusquedaIA alterna modo IA y consulta buscar_semantica', async () => {
  const h = crearDomMini();
  const btnIa = h.mkEl('BUTTON');
  h.sections.set('#btnBusquedaIA', btnIa);
  const vGal = h.mkEl('SECTION');
  vGal.className = 'vista on';
  h.sections.set('#v-galeria', vGal);
  h.sections.set('#colRight', h.mkEl('DIV'));
  let llamadoSem = null;
  h.api.buscar_semantica = (q, filtros) => {
    llamadoSem = { q, filtros };
    return {
      ok: true,
      semantica: true,
      total: 1,
      items: [{ id: 101, nombre: 'atardecer.jpg', ruta: 'F:\\atardecer.jpg', ancho: 800, alto: 600, similitud: 0.94 }],
    };
  };
  h.run('S.vista = "galeria"; S.filtros.q = "playa al atardecer";');
  await h.run('manejarAccion({ dataset: { accion: "busqueda-ia-toggle" } })');
  assert.equal(h.run('S.busquedaIA'), true, 'S.busquedaIA debe quedar activo');
  assert.equal(btnIa.classList.contains('on'), true, '#btnBusquedaIA debe marcar clase .on');
  assert.ok(llamadoSem && llamadoSem.q === 'playa al atardecer', 'renderGaleria debe llamar a buscar_semantica');
  assert.match(vGal.innerHTML, /data-id="101"/, 'el resultado semántico debe pintarse en la galería');
});

test('Fase 3 y 4 · contratos PWA, subida móvil y módulos extraídos', () => {
  assert.match(indexHtml, /rel="manifest"\s+href="manifest\.webmanifest"/);
  assert.match(indexHtml, /href="css\/themes\.css/);
  assert.match(indexHtml, /src="js\/vistas_secundarias\.js/);
  assert.match(indexHtml, /src="js\/visor\.js/);
  const rb = readFileSync(join(__dirname, '../src/visionai/gui_web/web/js/remote_bridge.js'), 'utf8');
  assert.match(rb, /async subirArchivos\(/);
  assert.match(rb, /\/_upload/);
});

test('Mejorar IA · al salir de pickMode se retira .mej-pick-banner del DOM cacheado de Galería y se apaga Seleccionar', () => {
  const h = crearDomMini();
  let removed = false;
  const banner = h.mkEl('DIV');
  banner.remove = () => { removed = true; };
  const btnModoSel = h.mkEl('BUTTON');
  btnModoSel.classList.add('on');
  btnModoSel.setAttribute('aria-pressed', 'true');
  h.sections.set('#v-galeria .mej-pick-banner', banner);
  const origQSA = h.document.querySelectorAll;
  h.document.querySelectorAll = sel => {
    if (sel === '[data-accion="modo-sel"]') return [btnModoSel];
    return origQSA(sel);
  };

  h.run('S.vista = "galeria"; S.mej.pickMode = true; S.modoSel = true; pintaSel();');
  assert.equal(removed, false, 'mientras pickMode sigue activo el banner permanece');
  assert.equal(btnModoSel.classList.contains('on'), true);

  h.run('S.mej.pickMode = false; S.modoSel = false; pintaSel();');
  assert.equal(removed, true, 'al desactivar pickMode el banner se elimina del DOM cacheado de Galería');
  assert.equal(btnModoSel.classList.contains('on'), false, 'el botón Seleccionar se desmarca');
  assert.equal(btnModoSel.getAttribute('aria-pressed'), 'false');
});

test('Visor · siempre encaja foto completa sin botón pantalla completa y ofrece lupa + zoom rueda/pinch', () => {
  const h = crearDomMini();
  const htmlLarga = h.run('figFoto({id: 1, nombre: "tira.jpg", ancho: 500, alto: 12000, video: false})');
  const htmlNormal = h.run('figFoto({id: 2, nombre: "normal.jpg", ancho: 1200, alto: 800, video: false})');
  assert.match(htmlLarga, /data-larga="1"/, 'foto muy larga se marca para encuadre superior');
  assert.doesNotMatch(htmlNormal, /data-larga="1"/, 'foto normal no lleva data-larga');

  const webDir = join(__dirname, '../src/visionai/gui_web/web');
  const visorSrc = readFileSync(join(webDir, 'js', 'visor.js'), 'utf8');
  const cssSrc = readFileSync(join(webDir, 'app.css'), 'utf8');
  const htmlSrc = readFileSync(join(webDir, 'index.html'), 'utf8');

  assert.ok(!visorSrc.includes('visor-fit-btn'), 'se retiró el botón de pantalla completa/ajuste del visor');
  assert.ok(visorSrc.includes('id="visorZoomCtl"') && visorSrc.includes('visor-zoom-in') && visorSrc.includes('visor-zoom-out'), 'visor incluye controles de lupa');
  assert.ok(htmlSrc.includes('id="i-zoom-in"') && htmlSrc.includes('id="i-zoom-out"'), 'index.html define iconos de lupa +/-');
  assert.ok(cssSrc.includes('.visor-zoom-ctl'), 'app.css estila la cápsula de lupa');

  const medio = h.mkEl('DIV');
  const wrap = h.mkEl('DIV');
  wrap.style = { transform: '', removeProperty() {} };
  const img = h.mkEl('IMG');
  const stage = h.mkEl('DIV');
  stage.dataset = {};
  stage.querySelector = sel => ({ '.visor-pic-wrap': wrap }[sel] || null);
  const ctl = h.mkEl('DIV');
  const pct = h.mkEl('BUTTON');
  const btnOut = h.mkEl('BUTTON');
  const btnIn = h.mkEl('BUTTON');
  const visor = h.mkEl('DIV');
  visor.querySelector = sel => ({
    '#visorMedio': medio,
    '.visor-img': stage,
    '.visor-pic-wrap': wrap,
    '#visorZoomCtl': ctl,
    '#visorZoomPct': pct,
    '[data-accion="visor-zoom-out"]': btnOut,
    '[data-accion="visor-zoom-in"]': btnIn,
    'img.visor-pic': img,
  }[sel] || null);
  medio.querySelector = sel => (sel === '.visor-pic-wrap' ? wrap : null);
  h.sections.set('#visor', visor);

  h.context._visor = visor;
  h.run('S.visorDatos = { item: { id: 1, ancho: 500, alto: 12000, video: false } };');
  h.run('_aplicarAjusteVisor(_visor, S.visorDatos.item, true);');
  assert.equal(medio.classList.contains('modo-scroll'), false, 'la foto abre completa encajada en el visor');
  assert.equal(pct.textContent, '100%');
  assert.equal(btnOut.disabled, true, 'a 100% el botón de alejar está deshabilitado');

  h.run('visorZoomPaso(1.5);');
  assert.equal(pct.textContent, '150%');
  assert.match(wrap.style.transform, /scale\(1\.5/);
  assert.equal(btnOut.disabled, false);

  h.run('visorZoomReset();');
  assert.equal(pct.textContent, '100%');
  assert.equal(wrap.style.transform, '');
});

test('Pulido visual · num() agrupa 4 dígitos y pintaGrupoDup usa encabezado compacto y dup-wide', () => {
  const h = crearDomMini();
  assert.equal(h.run('num(5562)'), '5.562', '4 dígitos llevan separador de miles como 5 dígitos');
  assert.equal(h.run('num(2671)'), '2.671');
  assert.equal(h.run('num(12811)'), '12.811');

  const mkM = id => ({ file_id: id, nombre: `f${id}.jpg`, ancho: 800, alto: 600, tamano: 1000, mejor: id === 1 });
  h.context._g2 = { grupo: 1, tipo: 'exacto', miembros: [mkM(1), mkM(2)] };
  h.context._g4 = { grupo: 2, tipo: 'similar', miembros: [mkM(1), mkM(2), mkM(3), mkM(4)] };
  const html2 = h.run('pintaGrupoDup(_g2)');
  const html4 = h.run('pintaGrupoDup(_g4)');
  assert.match(html2, /class="dup-head"/, 'la cabecera agrupa insignia y botón de acción');
  assert.doesNotMatch(html2, /dup-wide/, 'grupos de 2 copias ocupan tarjeta compacta');
  assert.match(html4, /dup-wide/, 'grupos de 4+ copias se expanden al ancho completo');
});

test('Visor rediseñado · inspector colapsable en escritorio y acciones rápidas integradas', async () => {
  const h = crearDomMini();
  const panel = h.mkEl('DIV');
  panel.className = 'visor-panel glass';
  const tgl = h.mkEl('BUTTON');
  tgl.className = 'visor-info-tgl icon-btn on';
  panel.querySelector = sel => (sel === '.visor-info-tgl' ? tgl : null);
  h.sections.set('#visor .visor-panel', panel);

  await h.run('manejarAccion({ dataset: { accion: "visor-info-toggle" } })');
  assert.equal(panel.classList.contains('info-oculta'), true, 'colapsa el panel de detalles en escritorio');
  assert.equal(tgl.classList.contains('on'), false);
  assert.equal(tgl.getAttribute('aria-pressed'), 'false');

  await h.run('manejarAccion({ dataset: { accion: "visor-info-toggle" } })');
  assert.equal(panel.classList.contains('info-oculta'), false, 'vuelve a desplegar el panel de detalles');
  assert.equal(tgl.classList.contains('on'), true);

  const webDir = join(__dirname, '../src/visionai/gui_web/web');
  const visorSrc = readFileSync(join(webDir, 'js', 'visor.js'), 'utf8');
  const cssSrc = readFileSync(join(webDir, 'app.css'), 'utf8');
  assert.ok(visorSrc.includes('visor-quick-row'), 'visor incluye barra compacta de acciones rápidas');
  assert.ok(visorSrc.includes('visor-card'), 'secciones del inspector agrupadas en tarjetas');
  assert.ok(cssSrc.includes('.visor-panel.info-oculta'), 'CSS soporta colapso de inspector');
});

test('Miniaturas al redimensionar · ajuste en vivo de .jrow sin destruir DOM y contratos de reuso', () => {
  const webDir = join(__dirname, '../src/visionai/gui_web/web');
  const vjs = readFileSync(join(webDir, 'js', 'virtual_chunks.js'), 'utf8');
  const fmJs = readFileSync(join(webDir, 'js', 'gestor_archivos.js'), 'utf8');
  const cssSrc = readFileSync(join(webDir, 'app.css'), 'utf8');

  assert.ok(vjs.includes('function _refluirPaginaReusandoDom'), 'virtual_chunks reutiliza <figure> al refluir');
  assert.ok(vjs.includes('function _ajustarAnchoVivoScroll'), 'virtual_chunks ajusta alturas de fila en vivo');
  assert.ok(vjs.includes('ajustarAnchoVivo: _ajustarAnchoVivoScroll'), 'VisionAIScroll expone ajustarAnchoVivo');
  assert.ok(fmJs.includes('data-fm-cols='), 'Carpetas evita reconstruir innerHTML si no cambian columnas');
  assert.ok(cssSrc.includes('body.resizing'), 'CSS desactiva transiciones durante redimensión activa');

  // Prueba unitaria de ajustarAnchoVivo: con cambio pequeño (< umbral de columna)
  // ajusta la altura proporcionalmente sin inflar miniaturas; con cambio grande
  // (cambio de columnas 1000 -> 1250) refluye y reordena las miniaturas al instante.
  let midEl = { clientWidth: 1000, scrollTop: 0, getBoundingClientRect: () => ({ top: 0, bottom: 800, height: 800 }) };
  const jrow = { dataset: { sumAr: '4.0000', n: '3' }, style: { height: '245px' } };
  const vpage0 = {
    dataset: { vpage: '0', mounted: '1' },
    style: {},
    innerHTML: '',
    offsetHeight: 245,
    querySelectorAll: sel => (sel.includes('.jrow') ? [jrow] : []),
    getBoundingClientRect: () => ({ top: 0, bottom: 300, height: 300 }),
  };
  const gridEl = {
    dataset: { vscroll: 'g-live' },
    clientWidth: 1020,
    children: [vpage0],
    closest: () => null,
  };
  const ctx = createContext({
    document: { getElementById: id => (id === 'mid' ? midEl : null), querySelectorAll: () => [] },
    window: {},
    S: { tamThumb: 220, gridPerfecto: false, thumbsBase: 'http://127.0.0.1:9/t/' },
    console,
    setTimeout: () => 1, clearTimeout() {},
  });
  ctx.window = ctx;
  runInContext(vjs, ctx);
  ctx.VisionAIScroll.crearHtml({
    gridId: 'g-live',
    total: 1,
    itemsIniciales: [{ id: 1, ancho: 800, alto: 600 }],
    W: 1000,
    renderItem: () => '<figure class="ph" data-id="1"></figure>',
    fetchPage: async () => [],
  });
  // Cambio fino dentro del mismo nº de columnas (1000 -> 1020 px): ajuste suave acotado
  const sec = { querySelectorAll: sel => (sel.includes('data-vscroll') ? [gridEl] : []) };
  ctx._sec = sec;
  runInContext('VisionAIScroll.ajustarAnchoVivo(_sec);', ctx);
  assert.equal(jrow.style.height, '250px', 'ajuste fino de fila dentro del mismo nº de columnas');

  // Cambio que cruza umbral de columnas (1000 -> 1250 px): reordena en vivo en vez de inflar
  gridEl.clientWidth = 1250;
  runInContext('VisionAIScroll.ajustarAnchoVivo(_sec);', ctx);
  assert.ok(vpage0.innerHTML.includes('data-id="1"'), 'reordena el grid en vivo al cruzar umbral de columnas');
});

test('Chrome integrado + foco inicial limpio + márgenes compactos', () => {
  const webDir = join(__dirname, '../src/visionai/gui_web/web');
  const htmlSrc = readFileSync(join(webDir, 'index.html'), 'utf8');
  const cssSrc = readFileSync(join(webDir, 'app.css'), 'utf8');
  const appSrc = readFileSync(join(webDir, 'app.js'), 'utf8');

  assert.ok(cssSrc.includes('body:not(.kb-nav) .btn-collapse:focus-visible{outline:none}'), 'evita anillo inicial inadvertido en el botón lateral');
  assert.ok(appSrc.includes('function _soltarFocoInicialInadvertido'), 'revelarApp limpia foco accidental');
  assert.ok(htmlSrc.indexOf('<div class="app">') < htmlSrc.indexOf('<div class="tbar" id="tbar">'), 'tbar vive dentro de .app para heredar el fondo del tema');
  assert.ok(cssSrc.includes('--pad-app:10px'), 'márgenes exteriores reducidos para aprovechar mejor el espacio');
});




