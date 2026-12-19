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

test('en la pestaña Etiquetas la etiqueta despliega en el sitio (toggle, sin navegar)', async () => {
  const h = harness();
  h.sections.set('#v-etiquetas', root());
  h.run('S.vista = "etiquetas"; S.etaLim = 480; renderVista = async () => {};');
  h.context.btn = {dataset: {accion: 'fil-etiqueta', v: 'gato'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.vista'), 'etiquetas', 'no navega a la galería');
  assert.equal(h.run('S.etaAbierta'), 'gato');
  assert.equal(h.run('S.etaLim'), 240, 'etiqueta nueva reinicia el límite');
  assert.equal(h.run('S.ctxNombre'), null);
  // clic de nuevo sobre la activa: contrae el despliegue
  h.context.btn = {dataset: {accion: 'fil-etiqueta', v: 'gato'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.etaAbierta'), null);
});

test('desde pestañas ajenas a galería y etiquetas, la etiqueta navega a la galería', async () => {
  const h = harness();
  h.sections.set('#v-inicio', root());
  h.sections.set('#v-galeria', root());
  h.run('S.vista = "inicio"; renderVista = async () => {};');
  h.context.btn = {dataset: {accion: 'fil-etiqueta', v: 'gato'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.vista'), 'galeria');
  assert.equal(h.run('S.filtros.etiqueta'), 'gato');
  assert.equal(h.run('S.ctxNombre'), 'Etiqueta: gato');
});

test('renderEtiquetas despliega los archivos de la etiqueta abierta en la propia pestaña', async () => {
  const h = harness();
  const v = root();
  h.sections.set('#v-etiquetas', v);
  h.api.etiquetas_lista = () => [{nombre: 'gato', tipo: 'manual', n: 2}];
  h.api.listar = req => { assert.equal(req.etiqueta, 'gato'); return {items: [item(1), item(2)], total: 2}; };
  h.run('S.etaAbierta = "gato"');
  await h.run('renderEtiquetas()');
  assert.match(v.html, /class="masonry"/);
  assert.match(v.html, /foto-1/);
  assert.match(v.html, /data-accion="eta-cerrar"/);
  assert.match(v.html, /class="tag-row on" data-accion="fil-etiqueta" data-v="gato"/);
  assert.match(v.html, /class="eta-acc"/, 'acciones en columna');
  // cerrar el despliegue
  h.run('renderVista = async () => {};');
  h.context.btn = {dataset: {accion: 'eta-cerrar'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.etaAbierta'), null);
  // sin etiqueta abierta: ni masonry ni botón cerrar
  await h.run('renderEtiquetas()');
  assert.doesNotMatch(v.html, /class="masonry"/);
  assert.doesNotMatch(v.html, /eta-cerrar/);
});

test('el despliegue expone S.etaIds para que el visor navegue sus archivos', async () => {
  const h = harness();
  const v = root();
  h.sections.set('#v-etiquetas', v);
  h.api.etiquetas_lista = () => [{nombre: 'gato', tipo: 'manual', n: 2}];
  h.api.listar = () => ({items: [item(1), item(2)], total: 2});
  h.run('S.etaAbierta = "gato"');
  await h.run('renderEtiquetas()');
  assert.equal(h.run('JSON.stringify(S.etaIds)'), '[1,2]', 'ids del despliegue');
  h.run('S.etaAbierta = null');
  await h.run('renderEtiquetas()');
  assert.equal(h.run('S.etaIds'), null, 'al contraer, sin contexto');
});

test('eta-mas amplía el límite del despliegue (+240 por pulsación)', async () => {
  const h = harness();
  h.run('renderVista = async () => {}; S.etaLim = 240;');
  h.context.btn = {dataset: {accion: 'eta-mas'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.etaLim'), 480);
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.etaLim'), 720);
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

test('renderPapelera ofrece Borrar individual y avisa del borrado permanente', async () => {
  const h = harness();
  const v = root();
  h.sections.set('#v-papelera', v);
  h.api.listar = req => { assert.equal(req.papelera, true); return {items: [{id: 7, nombre: 'foto.jpg', trash_at: 1}], total: 1}; };
  await h.run('renderPapelera()');
  assert.match(v.html, /data-accion="papelera-restaurar" data-id="7"/);
  assert.match(v.html, /data-accion="papelera-borrar" data-id="7"/);
  assert.match(v.html, /permanentemente/);
});

test('papelera-borrar: cancelado no llama; confirmado borra solo ese id', async () => {
  const h = harness();
  const calls = [];
  h.api.papelera_borrar = (...a) => { calls.push(a); return {ok: true, borrados: [7], fallidos: [], mensaje: '1 archivo(s) borrado(s) permanentemente del disco.'}; };
  h.run('dlgConfirm = async () => false; toast = () => {}; refrescar = async () => {}; renderVista = async () => {};');
  h.context.btn = {dataset: {accion: 'papelera-borrar', id: '7', n: 'foto.jpg'}};
  await h.run('manejarAccion(btn)');
  assert.equal(calls.length, 0, 'cancelado: sin borrado');
  h.run('dlgConfirm = async () => true;');
  await h.run('manejarAccion(btn)');
  assert.equal(calls.length, 1);
  assert.equal(calls[0][0].join(','), '7', 'solo el id confirmado');
});

test('papelera-vaciar: doble confirmación y papelera_borrar sin ids (toda la papelera)', async () => {
  const h = harness();
  const calls = [];
  h.context.nConfirms = 0;
  h.api.papelera_borrar = (...a) => { calls.push(a); return {ok: true, borrados: [1, 2], fallidos: [], mensaje: '2 archivo(s) borrados permanentemente del disco.'}; };
  h.run('dlgConfirm = async () => { nConfirms++; return true; }; toast = () => {}; ' +
    'refrescar = async () => {}; renderVista = async () => {}; S.estado = {papelera: 2};');
  h.context.btn = {dataset: {accion: 'papelera-vaciar'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('nConfirms'), 2, 'doble confirmación antes del borrado físico');
  assert.equal(calls.length, 1);
  assert.equal(calls[0][0], null, 'sin ids: toda la papelera');
});
