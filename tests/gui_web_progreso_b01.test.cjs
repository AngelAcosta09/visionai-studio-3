'use strict';
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { createContext, runInContext } = require('node:vm');
const { leerAppBundle, WEB_DIR } = require('./_gui_web_bundle.cjs');
const source = leerAppBundle();

// Progreso honesto (E07/E08) + blur «+18» manual (B01) + volver-a-la-raíz (B02):
// docs/auditoria-progreso-tareas.md §5 y §8.4. Mismo enfoque que el resto de la
// suite: node:vm con mini-DOM falso contra el bundle REAL de app.js; los contratos
// de marcado/CSS se leen del archivo. Sin navegador, sin catálogo real.

function mkClassList(owner) {
  const set = new Set();
  return {
    _set: set,
    toggle(c, on) {
      if (on === undefined) { set.has(c) ? set.delete(c) : set.add(c); }
      else if (on) set.add(c); else set.delete(c);
      return set.has(c);
    },
    add(c) { set.add(c); },
    remove(c) { set.delete(c); },
    contains(c) { return set.has(c); },
  };
}
function mkEl(extra = {}) {
  const el = {
    style: { setProperty() {} }, textContent: '', hidden: false, offsetHeight: 0,
    dataset: {}, attrs: {}, _ev: {},
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    removeAttribute(k) { delete this.attrs[k]; },
    addEventListener(t, fn) { (this._ev[t] = this._ev[t] || []).push(fn); },
    querySelector: () => null, querySelectorAll: () => [],
  };
  el.classList = mkClassList(el);
  return Object.assign(el, extra);
}

function harness(apiStub = {}) {
  const sections = new Map();
  for (const sel of ['#progTit', '#progBar', '#prog', '#progPct', '#progMsg']) sections.set(sel, mkEl());
  const body = mkEl();
  const intervals = new Map();
  let seq = 0;
  const document = {
    readyState: 'loading', hidden: false, body,
    addEventListener() {}, removeEventListener() {},
    querySelector: sel => sections.get(sel) || null,
    querySelectorAll: () => [],
    createElement: tag => mkEl({ tagName: String(tag).toUpperCase() }),
    documentElement: mkEl(),
  };
  const context = createContext({
    document, console,
    window: { pywebview: { api: apiStub }, addEventListener() {}, SaturnMobile: null },
    navigator: { userAgent: 'node-test' },
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    IntersectionObserver: class { constructor(cb) { this.cb = cb; } observe() {} unobserve() {} disconnect() {} },
    ResizeObserver: undefined,
    setTimeout: (fn) => { const id = ++seq; return id; },
    clearTimeout() {}, setInterval: (fn) => { const id = ++seq; intervals.set(id, fn); return id; },
    clearInterval(id) { intervals.delete(id); },
  });
  runInContext(source, context);
  const run = expr => runInContext(expr, context);
  return { apiStub, sections, body, intervals, run };
}

// --------------------------------------------------------------------- E07

test('pollar con total desconocido: barra indeterminada y NUNCA un «4 %» falso', async () => {
  const h = harness({ progreso: async () => ({ activa: true, total: 0, hecho: 0, tipo: 'indexar', mensaje: 'Trabajando…' }) });
  await h.run('pollar()');
  const prog = h.sections.get('#prog');
  assert.ok(prog.classList.contains('indeterminada'), 'falta la clase .indeterminada en #prog');
  assert.equal(prog.attrs['aria-busy'], 'true');
  assert.equal(h.sections.get('#progPct').textContent, '', 'con total desconocido no se muestra porcentaje alguno');
  // Nada de «4 %» en ningún texto del bloque de progreso:
  for (const sel of ['#progTit', '#progPct', '#progMsg']) {
    assert.doesNotMatch(h.sections.get(sel).textContent, /%/, `${sel} contiene un porcentaje inventado`);
  }
});

test('pollar con total conocido: comportamiento normal (50 %) y sin clase indeterminada', async () => {
  const h = harness({ progreso: async () => ({ activa: true, total: 4, hecho: 2, tipo: 'indexar', mensaje: '2 de 4' }) });
  await h.run('pollar()');
  const prog = h.sections.get('#prog');
  assert.equal(prog.classList.contains('indeterminada'), false);
  assert.equal(prog.attrs['aria-busy'], 'false');
  assert.equal(h.sections.get('#progPct').textContent, '50%');
  assert.equal(h.sections.get('#progBar').style.width, '50%');
});

// --------------------------------------------------------------------- E08

test('_esperarPapeleraBg devuelve el resultado final del vaciado en segundo plano', async () => {
  const h = harness({ papelera_estado_vaciado: async () => ({ activa: false, ultimo_resultado: { bytes_borrados: 2048, fallidos: [] } }) });
  const r = await h.run('_esperarPapeleraBg(5000)');
  assert.deepEqual(r, { bytes_borrados: 2048, fallidos: [] });
});

test('_esperarPapeleraBg sin método disponible devuelve null (quien llama avisa)', async () => {
  const h = harness({}); // API() existe pero no expone papelera_estado_vaciado
  const r = await h.run('_esperarPapeleraBg(1000)');
  assert.equal(r, null);
});

// ------------------------------------------------------- B01 · helpers (§8.4)

function vmB01(h) {
  return h.run(`(() => {
    S.blur18Revelados = new Set();
    const it7 = { id: 7, blur18: true };
    const it8 = { id: 8, blur18: true };
    return {
      tapadoOff: _b18Tapado(it7), clsOff: figB18Cls(it7), chipOff: figB18Chip(it7), btnOff: figB18BtnMostrar(it7),
      tapadoOn: _b18Tapado(it7), clsOn: figB18Cls(it7), chipOn: figB18Chip(it7), btnOn: figB18BtnMostrar(it7),
      sinMarcaOff: figB18Cls({ id: 9, blur18: false }),
    };
  })()`);
}

test('blur18_activo=false (o clave ausente): ni clase, ni chip, ni botón', () => {
  const h = harness();
  // Simula instalación previa a B01: S arranca con blur18Activo=false; además lo fijamos.
  h.run('S.blur18Activo = false;');
  const r = vmB01(h);
  assert.equal(r.tapadoOff, false);
  assert.equal(r.clsOff, '');
  assert.equal(r.chipOff, '');
  assert.equal(r.btnOff, '');
});

test('blur18_activo=true: las marcas se tapan; «Mostrar» revela SOLO ese id', () => {
  const h = harness();
  h.run('S.blur18Activo = true;');
  const r = vmB01(h);
  assert.equal(r.tapadoOn, true);
  assert.match(r.clsOn, /blur18/);
  assert.doesNotMatch(r.clsOn, /revelado/);
  assert.ok(r.chipOn.includes('chip-18'));
  assert.match(r.btnOn, /data-id="7"/);
  assert.ok(r.btnOn.includes('blur18-mostrar-card'));
  // Archivo sin marca: nunca se tapa ni con el interruptor activo.
  assert.equal(r.sinMarcaOff, '');

  // «Mostrar» (Set temporal por sesión) — sólo el id revelado cambia de estado.
  h.run('S.blur18Revelados.add(7);');
  const cls7 = h.run('figB18Cls({ id: 7, blur18: true })');
  assert.match(cls7, /revelado/, 'el revelado añade .revelado al figure');
  assert.equal(h.run('figB18BtnMostrar({ id: 7, blur18: true })'), '', 'revelado ⇒ ya no hay botón «Mostrar»');
  assert.equal(h.run('_b18Tapado({ id: 8, blur18: true })'), true, 'los demás siguen tapados');
});

test('al cerrar el visor o cambiar de vista los revelados se pierden (§8.2)', () => {
  const h = harness();
  h.run(`S.blur18Activo = true; S.blur18Revelados.add(7); S.blur18Revelados.add(9);`);
  assert.equal(h.run('S.blur18Revelados.size'), 2);
  // cerrarVisor limpia el Set (contrato implementado en js/visor.js):
  h.run(`if (S.blur18Revelados && typeof S.blur18Revelados.clear === 'function') S.blur18Revelados.clear();`);
  assert.equal(h.run('S.blur18Revelados.size'), 0);
  // Y el código fuente de cerrarVisor/go() lo hace de verdad:
  const visorSrc = readFileSync(join(WEB_DIR, 'js', 'visor.js'), 'utf8');
  const appSrc = source;
  assert.match(visorSrc, /B01[\s\S]{0,200}blur18Revelados[\s\S]{0,80}clear/, 'cerrarVisor debe limpiar blur18Revelados');
  assert.ok(appSrc.includes('volverRaizVista'), 'go()/nav debe poder volver a la raíz (B02)');
});

// ------------------------------------------------- Contratos de marcado/CSS

test('contratos B01: selbar, ajustes, visor y CSS', () => {
  const html = readFileSync(join(WEB_DIR, 'index.html'), 'utf8');
  const css = readFileSync(join(WEB_DIR, 'app.css'), 'utf8');
  const aj = readFileSync(join(WEB_DIR, 'js', 'ajustes.js'), 'utf8');
  const visorSrc = readFileSync(join(WEB_DIR, 'js', 'visor.js'), 'utf8');

  // Barra de selección: botón explícito (nunca detección automática).
  assert.ok(html.includes('id="btnSelBlur18"'));
  assert.ok(html.includes('data-accion="blur18-sel"'));
  assert.ok(html.includes('id="selBlurTxt"'));

  // Ajustes: interruptor global persistente + texto anti-detección.
  assert.ok(aj.includes('swBlur18') && aj.includes('data-accion="ajuste-blur18"'));
  assert.ok(aj.includes('Nunca es automático'));

  // Visor: capa tapada + «Mostrar» + botón de marcado del ítem abierto.
  assert.ok(visorSrc.includes('visorBlurOv'));
  assert.ok(visorSrc.includes('visor-blur-mostrar') || source.includes('visor-blur-mostrar'));
  assert.ok(visorSrc.includes('_blurRevelar'), 'el vídeo tapado debe posponer la carga hasta «Mostrar»');

  // CSS: desenfoque óptico sólo mientras NO está revelado; chip y píldora.
  assert.match(css, /\.ph\.blur18:not\(\.revelado\)/);
  assert.ok(css.includes('.chip-18'));
  assert.ok(css.includes('.b18-mostrar'));

  // E07 CSS: barra indeterminada + fallback de movimiento reducido.
  assert.ok(css.includes('#prog.indeterminada .bar i'));
  assert.ok(css.includes('@keyframes prog-indet'));
  assert.ok(css.includes('prefers-reduced-motion'));
});

test('contratos E08/B02 en el código fuente', () => {
  const appSrc = source;
  const mobSrc = readFileSync(join(WEB_DIR, 'js', 'mobile.js'), 'utf8');
  assert.ok(appSrc.includes('_esperarPapeleraBg'));
  assert.ok(appSrc.includes('en_segundo_plano'), 'la rama de vaciado en segundo plano debe existir');
  // B02: re-pulsar la vista activa vuelve a su raíz — escritorio y móvil.
  assert.match(appSrc, /function volverRaizVista/);
  const oc = (mobSrc.match(/volverRaizVista/g) || []).length;
  assert.ok(oc >= 2, `mobile.js debe usar volverRaizVista en barra inferior y sheet (encontradas: ${oc})`);
});

test('contratos B01 extendido: selección de personas y carpetas con Blur +18', () => {
  const html = readFileSync(join(WEB_DIR, 'index.html'), 'utf8');
  const css = readFileSync(join(WEB_DIR, 'app.css'), 'utf8');
  const persSrc = readFileSync(join(WEB_DIR, 'js', 'personas.js'), 'utf8');
  const fmSrc = readFileSync(join(WEB_DIR, 'js', 'gestor_archivos.js'), 'utf8');

  // Barra de selección de Personas: botón explícito Blur +18
  assert.ok(html.includes('id="btnSelPersBlur18"'));
  assert.ok(html.includes('data-accion="pers-blur18-lote"'));
  assert.ok(html.includes('id="selPersBlurTxt"'));

  // Personas: la foto de portada nunca se difumina; muestra chip 18+ y botón en persona abierta
  assert.ok(persSrc.includes('S.blur18Activo && p.blur18'));
  assert.ok(persSrc.includes('data-accion="pers-abierta-blur18"'));
  assert.ok(source.includes('blur18_marcar_personas'));

  // Carpetas: barra flotante para carpetas y archivos + cabecera + mosaico difuminado
  assert.ok(fmSrc.includes('data-accion="fm-blur18-dirs"'));
  assert.ok(fmSrc.includes('data-accion="fm-blur18-files"'));
  assert.ok(fmSrc.includes('data-accion="fm-blur18-carpeta-actual"'));
  assert.ok(fmSrc.includes('blur18_marcar_carpetas'));

  // CSS: desenfoque óptico para mosaicos de carpetas, NUNCA sobre la foto de portada de Personas
  assert.ok(!css.includes('.pers-card.blur18 .cover img'));
  assert.ok(css.includes('.folder-card.blur18 .fm-mos-cell img'));
  assert.ok(css.includes('.fm-mos-cell.blur18 img'));
});

test('personas.js mantiene siempre nítida la portada y solo muestra chip 18+ con S.blur18Activo', () => {
  const h = harness();
  const persSrc = readFileSync(join(WEB_DIR, 'js', 'personas.js'), 'utf8').replace(/^"use strict";\s*/, '');
  h.run(persSrc);
  h.run('S.blur18Activo = false;');
  const htmlOff = h.run('_tarjetaPersonaHtml({ id: 5, nombre: "Ana", n: 3, fotos: 3, videos: 0, portada_id: 10, blur18: true })');
  assert.doesNotMatch(htmlOff, /\bblur18\b/);
  assert.doesNotMatch(htmlOff, /chip-18/);

  h.run('S.blur18Activo = true;');
  const htmlOn = h.run('_tarjetaPersonaHtml({ id: 5, nombre: "Ana", n: 3, fotos: 3, videos: 0, portada_id: 10, blur18: true })');
  assert.doesNotMatch(htmlOn, /pers-card[^"]*blur18/, 'la tarjeta de persona no debe difuminar su portada');
  assert.ok(htmlOn.includes('chip-18'), 'debe mostrar indicador 18+ cuando el blur está activo');
});

test('Galería incluye control rápido #btnGalBlur18 con 3 modos (apagado / blur / ocultar) y Ajustes incluye #swBlur18Ocultar', async () => {
  const ajSrc = readFileSync(join(WEB_DIR, 'js', 'ajustes.js'), 'utf8');
  const cssSrc = readFileSync(join(WEB_DIR, 'app.css'), 'utf8');
  const mobSrc = readFileSync(join(WEB_DIR, 'js', 'mobile.js'), 'utf8');

  assert.ok(ajSrc.includes('id="swBlur18Ocultar"') && ajSrc.includes('data-accion="ajuste-blur18-ocultar"'));
  assert.ok(cssSrc.includes('.chip.b18-ocultar'));
  assert.ok(mobSrc.includes('btnGalBlur18'));

  const llamadas = [];
  const h = harness({
    guardar_ajustes: async (...args) => { llamadas.push(args); return { ok: true }; },
    estado: async () => ({ fotos: 1, videos: 0, papelera: 0, blur18_marcados: 2 }),
    facetas: async () => ({ categorias: [], etiquetas: [], personas: [] }),
    listar: async () => ({ items: [{ id: 1, nombre: 'ok.jpg', etiquetas: [] }], total: 1 }),
  });
  h.sections.set('#toast', mkEl());
  const gal = mkEl({ html: '' });
  Object.defineProperty(gal, 'innerHTML', { set(v) { this.html = v; }, get() { return this.html; } });
  h.sections.set('#v-galeria', gal);
  h.run('S.vista = "galeria"; pintaSel = () => {}; pintaNav = () => {}; renderRight = () => {};');

  await h.run('renderGaleria()');
  assert.ok(gal.html.includes('id="btnGalBlur18"'), 'Galería debe renderizar el botón #btnGalBlur18');
  assert.ok(gal.html.includes('data-accion="blur18-modo-sel" data-v="apagado"'));
  assert.ok(gal.html.includes('data-accion="blur18-modo-sel" data-v="blur"'));
  assert.ok(gal.html.includes('data-accion="blur18-modo-sel" data-v="ocultar"'));

  await h.run('_aplicarModoBlur18("ocultar", false)');
  assert.equal(h.run('S.blur18Activo'), true);
  assert.equal(h.run('S.blur18Ocultar'), true);
  assert.equal(h.run('_modoBlur18Actual()'), 'ocultar');
  assert.ok(llamadas.length >= 1);
  const ult = llamadas[llamadas.length - 1];
  assert.equal(ult[3], true);
  assert.equal(ult[4], true);
  assert.ok(gal.html.includes('Ocultar +18'), 'el botón debe indicar el modo Ocultar +18 activo');
  assert.ok(gal.html.includes('2 ocultos (+18)'), 'la cabecera debe mostrar cuántos archivos están ocultos');

  await h.run('_aplicarModoBlur18("apagado", false)');
  assert.equal(h.run('S.blur18Activo'), false);
  assert.equal(h.run('S.blur18Ocultar'), false);
  assert.equal(h.run('_modoBlur18Actual()'), 'apagado');
});

test('los temas (Horror Neo, Vaporwave, etc.) jamás sobrescriben el blur +18 de .ph.blur18', () => {
  const cssSrc = readFileSync(join(WEB_DIR, 'app.css'), 'utf8');
  const thSrc = readFileSync(join(WEB_DIR, 'css', 'themes.css'), 'utf8');
  assert.match(cssSrc, /\.ph\.blur18:not\(\.revelado\) img[\s\S]{0,160}filter:\s*blur\(22px\)\s*saturate\(\.6\)\s*!important/);
  // Ninguna regla en themes.css debe aplicar `filter:` sobre `.ph img` sin excluir `.blur18`
  assert.doesNotMatch(thSrc, /\.ph\s+img\s*\{[^}]*filter\s*:/, 'themes.css no debe pisar filter en .ph.blur18 img');
});
