const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { createContext, runInContext } = require('node:vm');
const source = readFileSync(join(__dirname, '../src/visionai/gui_web/web/app.js'), 'utf8');

// Harness idéntico al de gui_web_loading.test.cjs: ejecuta el app.js real en
// un contexto VM con document/IntersectionObserver/timers simulados.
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
    createElement: () => ({}),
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
function root(nodes = []) {
  return {nodes, isConnected: true, classList: {toggle() {}},
    contains: node => nodes.includes(node),
    querySelectorAll: () => nodes.filter(n => n.isConnected && n.dataset.thumb),
    querySelector: () => null,
    set innerHTML(html) { this.html = html; },
    get innerHTML() { return this.html; },
  };
}
function item(id) { return {id, nombre: `foto-${id}`, etiquetas: []}; }

test('la barra superior de la galería queda reducida a los chips acordados', async () => {
  const h = harness();
  h.sections.set('#v-galeria', root());
  h.run('S.vista = "galeria"; pintaSel = () => {};' +
    'S.facetas = {categorias: [{nombre: "Viajes", n: 5}], etiquetas: [{nombre: "gato", n: 3}]}');
  h.api.listar = () => ({items: [item(1)], total: 1});
  await h.run('renderGaleria()');
  const html = h.sections.get('#v-galeria').html;
  // Los cinco controles acordados con el usuario (dic 2026)
  assert.match(html, /data-accion="fil-fav"/);
  assert.match(html, /data-accion="fil-video"/);
  assert.match(html, /data-accion="fil-imagen"/);
  assert.match(html, /data-accion="dd-orden"/);
  assert.match(html, /data-accion="modo-sel"/);
  // «Todas» y las categorías salen de la barra superior: viven en el lateral
  assert.doesNotMatch(html, /fil-todas/);
  assert.doesNotMatch(html, /data-accion="fil-cat"/);
});

test('el recuadro lateral de la galería trae etiquetas y categorías clicables', async () => {
  const h = harness();
  const cr = root();
  h.sections.set('#colRight', cr);
  h.run('S.vista = "galeria";' +
    'S.facetas = {categorias: [{nombre: "Viajes", n: 5}], etiquetas: [{nombre: "gato", n: 3}, {nombre: "perro", n: 2}]}');
  h.run('renderRight()');
  assert.match(cr.html, /<h3>Etiquetas<\/h3>/);
  assert.match(cr.html, /data-accion="fil-etiqueta" data-v="gato"/);
  assert.match(cr.html, /data-accion="fil-etiqueta" data-v="perro"/);
  assert.match(cr.html, /data-accion="fil-cat" data-v="Viajes"/);
  // Estado activo: la etiqueta filtrada y la categoría activa quedan marcadas
  h.run('S.filtros.etiqueta = "gato"; S.filtros.categoria = "Viajes"; renderRight()');
  assert.match(cr.html, /class="chip on" data-accion="fil-etiqueta" data-v="gato"/);
  assert.match(cr.html, /class="tag-row on" data-accion="fil-cat"/);
});

test('en la galería la etiqueta del lateral filtra en el sitio con toggle', async () => {
  const h = harness();
  h.run('S.vista = "galeria"; renderVista = async () => {};');
  h.context.btn = {dataset: {accion: 'fil-etiqueta', v: 'gato'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.etiqueta'), 'gato');
  assert.equal(h.run('S.ctxNombre'), null, 'el filtro del lateral no pinta chip contextual');
  // Clic de nuevo sobre la etiqueta activa: la quita
  h.context.btn = {dataset: {accion: 'fil-etiqueta', v: 'gato'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.etiqueta'), null);
});

test('desde otras pestañas la etiqueta conserva la navegación a la galería', async () => {
  const h = harness();
  h.sections.set('#v-etiquetas', root());
  h.sections.set('#v-galeria', root());
  h.run('S.vista = "etiquetas"; renderVista = async () => {};');
  h.context.btn = {dataset: {accion: 'fil-etiqueta', v: 'gato'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.vista'), 'galeria');
  assert.equal(h.run('S.filtros.etiqueta'), 'gato');
  assert.equal(h.run('S.ctxNombre'), 'Etiqueta: gato');
});

test('Vídeos e Imágenes son excluyentes y «Todas» resetea imagen', async () => {
  const h = harness();
  h.sections.set('#q', {value: 'x'});
  h.run('S.vista = "galeria"; renderVista = async () => {};');
  h.context.btn = {dataset: {accion: 'fil-video'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.video'), true);
  h.context.btn = {dataset: {accion: 'fil-imagen'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.imagen'), true);
  assert.equal(h.run('S.filtros.video'), false, 'activar Imágenes apaga Vídeos');
  h.context.btn = {dataset: {accion: 'fil-video'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.video'), true);
  assert.equal(h.run('S.filtros.imagen'), false, 'activar Vídeos apaga Imágenes');
  h.run('S.filtros.q = "x"');
  h.context.btn = {dataset: {accion: 'fil-todas'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.imagen'), false);
  assert.equal(h.run('S.filtros.video'), false);
  assert.equal(h.run('S.filtros.q'), '');
});