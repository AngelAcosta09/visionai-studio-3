const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { createContext, runInContext } = require('node:vm');
const { leerAppBundle } = require('./_gui_web_bundle.cjs');
const source = leerAppBundle();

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

test('el recuadro lateral de la galería trae temáticas clicables', async () => {
  const h = harness();
  const cr = root();
  h.sections.set('#colRight', cr);
  h.run('S.vista = "galeria";' +
    'S.facetas = {categorias: [{nombre: "Viajes", n: 5}], etiquetas: []}');
  h.run('renderRight()');
  assert.match(cr.html, /<h3>Temáticas<\/h3>/);
  assert.match(cr.html, /data-accion="fil-cat" data-v="Viajes"/);
  h.run('S.filtros.categoria = "Viajes"; renderRight()');
  assert.match(cr.html, /class="tag-row on" data-accion="fil-cat"/);
});

test('cargarMas en orden Temática anexa las nuevas tarjetas a #grid-tematicas (F01)', async () => {
  const h = harness();
  const gal = root();
  const appended = [];
  const secViajes = {
    dataset: {temaSec: 'Viajes'},
    lastElementChild: null,
    firstElementChild: null,
    querySelector: () => null,
    insertAdjacentHTML(_where, html) { appended.push(['sec', html]); },
  };
  const gridTemas = {
    parentElement: gal,
    lastElementChild: secViajes,
    firstElementChild: secViajes,
    querySelectorAll: () => [secViajes],
    insertAdjacentHTML(_where, html) { appended.push(['grid', html]); },
  };
  gal.querySelector = () => null;
  gal.appendChild = () => {};
  h.sections.set('#v-galeria', gal);
  h.sections.set('#grid-tematicas', gridTemas);
  h.run('S.vista = "galeria"; S.filtros.orden = "tematica"; S.items = [{id: 1, nombre: "a.jpg", tematica: "Viajes"}]; S.total = 3; galeriaLista = true;');
  h.api.listar = () => ({items: [{id: 2, nombre: 'b.jpg', tematica: 'Viajes'}, {id: 3, nombre: 'c.jpg', tematica: 'Retratos'}], total: 3});
  await h.run('cargarMas()');
  assert.equal(h.run('S.items.length'), 3);
  assert.ok(appended.some(([donde, html]) => donde === 'sec' && /b\.jpg/.test(html)), 'anexa a sección existente');
  assert.ok(appended.some(([donde, html]) => donde === 'grid' && /Retratos/.test(html) && /c\.jpg/.test(html)), 'crea sección nueva');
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


/* ---- Fase 6 (dic 2026): papelera con borrado permanente ---- */

test('renderPapelera ofrece vista de galería con selección, vaciado y aviso de borrado permanente', async () => {
  const h = harness();
  const v = root();
  h.sections.set('#v-papelera', v);
  h.run('S.vista = "papelera";');
  h.api.listar = req => { assert.equal(req.papelera, true); return {items: [{id: 7, nombre: 'foto.jpg', trash_at: 1}], total: 1}; };
  await h.run('renderPapelera()');
  assert.match(v.html, /id="grid-papelera"/);
  assert.match(v.html, /data-id="7"/);
  assert.match(v.html, /data-accion="papelera-vaciar"/);
  assert.match(v.html, /permanentemente/);
});

test('pap-borrar-sel: cancelado no llama; confirmado borra solo el id seleccionado', async () => {
  const h = harness();
  const calls = [];
  h.api.papelera_borrar = (...a) => { calls.push(a); return {ok: true, borrados: [7], fallidos: [], mensaje: '1 archivo(s) borrado(s) permanentemente del disco.'}; };
  h.run('S.vista = "papelera"; S.sel.add(7); dlgConfirm = async () => false; toast = () => {}; refrescar = async () => {}; renderVista = async () => {}; quitarItemsEnSitio = () => {};');
  h.context.btn = {dataset: {accion: 'pap-borrar-sel'}};
  await h.run('manejarAccion(btn)');
  assert.equal(calls.length, 0, 'cancelado: sin borrado');
  h.run('dlgConfirm = async () => true;');
  await h.run('manejarAccion(btn)');
  assert.equal(calls.length, 1);
  assert.equal(calls[0][0].join(','), '7', 'solo el id confirmado');
});

test('papelera-vaciar: usa instantánea en vivo con lista cerrada y firma (P02)', async () => {
  const h = harness();
  const calls = [];
  h.context.nConfirms = 0;
  h.api.papelera_instantanea = () => ({ok: true, total: 2, ids: [1, 2], firma: 'sig-abc'});
  h.api.papelera_borrar = (...a) => { calls.push(a); return {ok: true, borrados: [1, 2], fallidos: [], mensaje: '2 archivo(s) borrados permanentemente del disco.'}; };
  h.run('dlgConfirm = async () => { nConfirms++; return true; }; toast = () => {}; ' +
    'refrescar = async () => {}; renderVista = async () => {}; S.estado = {papelera: 99};');
  h.context.btn = {dataset: {accion: 'papelera-vaciar'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('nConfirms'), 2, 'doble confirmación antes del borrado físico');
  assert.equal(calls.length, 1);
  assert.deepEqual(Array.from(calls[0][0]), [1, 2]);
  assert.equal(calls[0][1], 'sig-abc');
});
