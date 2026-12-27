const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { createContext, runInContext } = require('node:vm');
const { leerAppBundle } = require('./_gui_web_bundle.cjs');
const source = leerAppBundle();

// Estabilidad de la galería + slider de tamaño (dic 2026). El reordenamiento
// que reportó el usuario venía de miniaturas que ganaban altura al cargar:
// figFoto ahora reserva el aspect-ratio real (o neutro) inline y el CSS ya no
// impone min-height fijo. Aquí se verifica la reserva (incluidos orientación,
// dimensiones desconocidas y fallos) y que el slider aplica/persiste sin tocar
// tema/modo. Harness idéntico al de gui_web_rerender_thumbs.test.cjs, con
// documentElement y elementos de slider; sin navegador ni catálogo real.
function harness() {
  const observers = [], timers = new Map(), sections = new Map();
  let seq = 0;
  class Observer {
    constructor(callback) { this.callback = callback; this.targets = new Set(); observers.push(this); }
    observe(el) { this.targets.add(el); }
    unobserve(el) { this.targets.delete(el); }
    disconnect() { this.targets.clear(); }
    takeRecords() { return []; }
    enter(nodes) { this.callback(nodes.map(target => ({ target, isIntersecting: true }))); }
  }
  const document = {
    readyState: 'loading', addEventListener() {},
    querySelector: sel => sections.get(sel) || null,
    querySelectorAll: () => [],
    createElement: () => ({style: {}}),
    documentElement: {style: {_p: {}, setProperty(k, v) { this._p[k] = v; }}},
  };
  const api = {};
  const context = createContext({document, window: {pywebview: {api}, addEventListener() {}},
    IntersectionObserver: Observer,
    setTimeout: fn => { timers.set(++seq, fn); return seq; },
    clearTimeout: id => timers.delete(id),
  });
  runInContext(source, context);
  return {api, observers, sections, timers, context, run: expr => runInContext(expr, context),
    async flushTimers() {
      const tasks = [...timers.values()];
      timers.clear();
      await Promise.all(tasks.map(fn => fn()));
    }};
}

function image(id, ar) {
  return {isConnected: true, dataset: {thumb: String(id)},
    style: ar ? {aspectRatio: ar} : {},
    removeAttribute(attr) { if (attr === 'data-thumb') delete this.dataset.thumb; },
    replaceWith(na) { this.isConnected = false; this.replacedBy = na; }};
}
function root(nodes = []) {
  return {nodes, isConnected: true, classList: {toggle() {}},
    contains: node => nodes.includes(node),
    querySelectorAll: () => nodes.filter(n => n.isConnected && n.dataset.thumb),
    querySelector: () => null,
    set innerHTML(html) { this.html = html; },
    get innerHTML() { return this.html; },
  };
}

test('figFoto reserva la proporción real antes de cargar la miniatura', () => {
  const h = harness();
  const base = {id: 1, nombre: 'a.jpg', etiquetas: [], favorito: false, dup: null, categoria: null};
  const fig = (extra) => {
    h.context.item = Object.assign({}, base, extra);
    return h.run('figFoto(item)');
  };
  // horizontal y vertical: la orientación se respeta (normalizada a /1000 dentro de límites seguros)
  assert.match(fig({ancho: 800, alto: 600, video: false}), /style="aspect-ratio:1333\/1000"/);
  assert.match(fig({ancho: 600, alto: 800, video: false}), /style="aspect-ratio:750\/1000"/);
  // sin dimensiones en catálogo: proporción neutra según tipo de medio
  assert.match(fig({ancho: null, alto: null, video: false}), /style="aspect-ratio:4\/3"/);
  assert.match(fig({ancho: null, alto: null, video: true}), /style="aspect-ratio:16\/9"/);
  assert.match(fig({ancho: 0, alto: 0, video: false}), /style="aspect-ratio:4\/3"/);
});

test('carga escalonada: el pedido se cuantiza y los fallos heredan la proporción', async () => {
  const h = harness();
  const calls = [];
  // id 1: ausente de la respuesta (no se toca, sigue solicitado en un render
  // futuro); id 2: ok; id 3: la miniatura falla -> .ph-na con la misma ratio.
  h.api.miniaturas = (...args) => { calls.push(args); return {2: 'uri:2', 3: ''}; };
  const f1 = image(1, '800/600'), f2 = image(2, '4/3'), f3 = image(3, '1600/900');
  const sec = root([f1, f2, f3]);
  h.sections.set('#v-galeria', sec);
  h.run('S.vista = "galeria"; toast = () => {};');
  h.context.sec = sec;
  h.run('observarThumbs(sec)');
  h.observers[0].enter([f1, f2, f3]);
  await h.flushTimers();
  assert.equal(calls.length, 1, 'un solo pedido de lote');
  // Ojo: el array viene del realm de la VM (node:vm) y deepStrictEqual
  // compara prototipos entre realms; se compara por contenido plano.
  assert.equal(calls[0][0].join(','), '1,2,3', 'ids del lote (strings vía dataset.thumb)');
  assert.equal(calls[0][1], 320, '220px * 1.25 = 275 -> tamaño cuantizado 320');
  assert.equal(f2.src, 'uri:2');
  assert.ok(f3.replacedBy, 'la miniatura fallida debe reemplazarse por .ph-na');
  assert.equal(f3.replacedBy.style.aspectRatio, '1600/900',
    'el sustituto conserva la proporción reservada: el hueco no cambia de altura');
  assert.equal(f1.src, undefined, 'una respuesta incompleta no debe inventar URI');
});

test('el slider pinta en fila propia, aplica al instante y persiste al soltar', async () => {
  const h = harness();
  const guardadas = [];
  h.api.listar = () => ({
    items: [{id: 1, nombre: 'a.jpg', etiquetas: [], ancho: 800, alto: 600,
             video: false, favorito: false, dup: null, categoria: null}],
    total: 1,
  });
  h.api.guardar_ajustes = (...args) => { guardadas.push(args); return {ok: true}; };
  const rng = {value: '220', handlers: {}, addEventListener(ev, fn) { this.handlers[ev] = fn; }};
  const gal = root();
  gal.querySelector = sel => h.sections.get(sel) || null;
  h.sections.set('#v-galeria', gal);
  h.sections.set('#selbar', {hidden: true});
  h.sections.set('#selN', {textContent: ''});
  h.sections.set('[data-rol="tamRange"]', rng);
  h.run('S.vista = "galeria"; toast = () => {};');
  await h.run('renderGaleria()');
  const html = h.sections.get('#v-galeria').html;
  assert.match(html, /data-rol="tamRange"/);
  assert.match(html, /value="220"/);
  assert.match(html, /gt-val/, 'el deslizador muestra el tamaño actual en píxeles');
  // el deslizador va en fila propia DESPUÉS de la barra de filtros y antes
  // de la masonry: la barra superior no lo arrastra (acuerdo dic 2026)
  const iFiltros = html.indexOf('<div class="filtros">');
  const iSel = html.indexOf('data-accion="modo-sel"');
  const iTam = html.indexOf('<div class="galeria-tam">');
  const iGrid = html.indexOf('<div class="masonry"');
  assert.ok(iFiltros >= 0 && iSel > iFiltros && iTam > iSel && iGrid > iTam,
    'orden: filtros < chip Seleccionar < slider < masonry');
  // arrastrar: aplica al instante sin persistir
  rng.value = '300';
  rng.handlers.input();
  assert.equal(h.run('S.tamThumb'), 300);
  assert.equal(h.context.document.documentElement.style._p['--thumb-w'], '300px');
  assert.equal(guardadas.length, 0, 'input no debe persistir (solo change)');
  // soltar: encaja al preset más cercano (F29: 300 -> L = 320 px) y persiste
  rng.handlers.change();
  assert.deepEqual(guardadas, [['aurora', 'claro', 320]]);
});

test('aplicarTamThumb conserva el valor continuo y acota el rango', () => {
  const h = harness();
  h.run('aplicarTamThumb(237)');
  assert.equal(h.run('S.tamThumb'), 237);   // continuo: sin redondeo a múltiplos de 20
  h.run('aplicarTamThumb(238)');
  assert.equal(h.run('S.tamThumb'), 238);   // valores consecutivos -> sin «puntos muertos»
  h.run('aplicarTamThumb(9999)');
  assert.equal(h.run('S.tamThumb'), 520);   // acota al máximo (520 px)
  h.run('aplicarTamThumb(-4)');
  assert.equal(h.run('S.tamThumb'), 90);    // acota al mínimo (90 px)
  h.run('aplicarTamThumb(null)');
  assert.equal(h.run('S.tamThumb'), 220);   // valor inválido -> defecto
});