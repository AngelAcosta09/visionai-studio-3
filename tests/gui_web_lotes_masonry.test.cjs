const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { createContext, runInContext } = require('node:vm');
const { leerAppBundle } = require('./_gui_web_bundle.cjs');
const source = leerAppBundle();

// Paginación por lotes (dic 2026): «Cargar más» debe añadir un bloque
// .masonry INDEPENDIENTE tras el último existente, sin tocar el DOM de los
// lotes anteriores. Reproducción medida con 520 ítems sintéticos en Chrome
// headless: con un único bloque (column-fill:balance) 160 de 240 tarjetas
// se movían al agregar; con bloques independientes ninguna se mueve.
// NOTA Tanda 3 (dic 2026): este modo clásico queda como CAMINO DE SALIDA
// (ancho no medible o ≤1 columna); la galería real usa columnas explícitas
// .mcol — ver gui_web_galeria_columnas.test.cjs. Estos fakes no exponen
// classList, de modo que siguen ejercitando exactamente la ruta clásica.
// Harness node:vm idéntico a los demás de la suite; sin navegador ni
// catálogo real.
function harness() {
  const observers = [], timers = new Map(), sections = new Map();
  const creados = [], insertados = [], appendados = [];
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
    createElement: () => {
      const el = {
        style: {}, dataset: {},
        querySelectorAll: () => [],
        after(el2) { insertados.push([this, el2]); },
        remove() { this._removed = true; },
      };
      creados.push(el);
      return el;
    },
    documentElement: {style: {_p: {}, setProperty(k, v) { this._p[k] = v; }}},
  };
  const api = {};
  const context = createContext({document, window: {pywebview: {api}, addEventListener() {}},
    IntersectionObserver: Observer,
    setTimeout: fn => { timers.set(++seq, fn); return seq; },
    clearTimeout: id => timers.delete(id),
  });
  runInContext(source, context);
  return {api, observers, sections, timers, context, creados, insertados, appendados,
    run: expr => runInContext(expr, context),
    async flushTimers() {
      const tasks = [...timers.values()];
      timers.clear();
      await Promise.all(tasks.map(fn => fn()));
    }};
}

test('cargar mas añade un bloque .masonry independiente sin tocar el existente', async () => {
  const h = harness();
  // Miniatura falsa que el lote «descubrirá» al observar sus imgs.
  const im1 = {isConnected: true, dataset: {thumb: '101'}};
  const rowViejo = {remove() { this._removed = true; }};
  const lotes = [];
  const grid = {parentElement: null, className: 'masonry',
    after(el) { h.insertados.push([this, el]); }};
  const sec = {
    querySelector: sel => (sel === '.row-c' ? rowViejo : null),
    querySelectorAll: sel => (sel === ':scope > .masonry' ? lotes : []),
    appendChild: el => { h.appendados.push(el); },
    contains: () => true,
  };
  grid.parentElement = sec;
  lotes.push(grid);
  h.sections.set('#v-galeria', sec);
  h.sections.set('#grid', grid);
  h.run('S.vista = "galeria"; galeriaLista = true; S.items = []; S.total = 5; pintaSel = () => {};');
  h.api.listar = () => ({items: [{id: 101, nombre: 'nueva.jpg', ancho: 800, alto: 600,
    video: false, etiquetas: [], dup: null, categoria: null, favorito: false}], total: 5});
  // El createElement del lote debe exponer sus imgs al observador.
  const crearOriginal = h.context.document.createElement;
  h.context.document.createElement = () => {
    const el = crearOriginal();
    el.querySelectorAll = sel => (sel === 'img[data-thumb]' ? [im1] : []);
    return el;
  };
  await h.run('cargarMas()');
  assert.equal(h.run('S.items.length'), 1, 'el lote se suma a S.items');
  const lote = h.creados.find(el => el.className === 'masonry');
  assert.ok(lote, 'se creó un bloque .masonry para el lote');
  assert.match(lote.innerHTML, /nueva\.jpg/, 'el lote contiene las figFoto del lote');
  assert.deepEqual(h.insertados[0], [grid, lote],
    'el bloque se inserta tras el último lote existente (acá, #grid)');
  assert.equal(h.observers[0].targets.has(im1), true,
    'las miniaturas del lote quedan observadas (carga perezosa intacta)');
  assert.equal(rowViejo._removed, true, 'el botón «Cargar más» anterior se retira');
  assert.equal(h.appendados.length, 1, 'queda un solo botón nuevo');
  assert.match(h.appendados[0].innerHTML, /cargar-mas/);
  assert.match(h.appendados[0].innerHTML, /4\s+(?:archivos\s+)?restantes/, 'el botón refleja el resto');
});

test('un segundo lote se inserta tras el primero, no tras #grid', async () => {
  const h = harness();
  const rowViejo = {remove() { this._removed = true; }};
  const lotes = [];
  const grid = {parentElement: null, className: 'masonry',
    after(el) { h.insertados.push([this, el]); lotes.push(el); }};
  const sec = {
    querySelector: sel => (sel === '.row-c' ? rowViejo : null),
    querySelectorAll: sel => (sel === ':scope > .masonry' ? lotes : []),
    appendChild: el => { h.appendados.push(el); },
    contains: () => true,
  };
  grid.parentElement = sec;
  lotes.push(grid);
  h.sections.set('#v-galeria', sec);
  h.sections.set('#grid', grid);
  h.run('S.vista = "galeria"; galeriaLista = true; S.items = []; S.total = 10;');
  let n = 0;
  const loteDe = id => ({id, nombre: 'foto-' + id + '.jpg', ancho: 800, alto: 600,
    video: false, etiquetas: [], dup: null, categoria: null, favorito: false});
  h.api.listar = () => ({items: [loteDe(++n + 100)], total: 10});
  await h.run('cargarMas()');   // lote A tras #grid
  await h.run('cargarMas()');   // lote B tras el lote A
  const lotesCreados = h.creados.filter(el => el.className === 'masonry');
  assert.equal(lotesCreados.length, 2, 'se crearon dos lotes');
  const [loteA, loteB] = lotesCreados;
  assert.equal(h.insertados.length, 2, 'una inserción por lote');
  assert.equal(h.insertados[0][0], grid, 'el primer lote va tras #grid');
  assert.equal(h.insertados[0][1], loteA);
  assert.equal(h.insertados[1][0], loteA, 'el segundo lote va tras el primero, no tras #grid');
  assert.equal(h.insertados[1][1], loteB);
  assert.match(loteB.innerHTML, /foto-102\.jpg/, 'el segundo lote trae su propia imagen');
});