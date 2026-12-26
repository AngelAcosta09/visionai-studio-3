const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { createContext, runInContext } = require('node:vm');
const { leerAppBundle } = require('./_gui_web_bundle.cjs');
const source = leerAppBundle();

// Regresión del bug «miniaturas grises tras actuar sobre Personas / Álbumes /
// Papelera». Las acciones debían repintar vía renderVista(vista) —que llama a
// observarThumbs()— en vez de invocar al renderizador directamente. Harness
// idéntico al de gui_web_loading.test.cjs: vm aislada, sin navegador, sin
// catálogo real ni E/S de medios.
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

function image(id) {
  return {isConnected: true, dataset: {thumb: String(id)},
    removeAttribute(attr) { if (attr === 'data-thumb') delete this.dataset.thumb; },
    replaceWith() { this.isConnected = false; }};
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
// Elementos que dlgPrompt / dlgConfirm usan a través de $().
function dialogos(h) {
  h.sections.set('#scrim', {innerHTML: '', classList: {add() {}, remove() {}}});
  h.sections.set('#dlgInput', {value: '', focus() {}, select() {}, addEventListener() {}});
  h.sections.set('#dlgOk', {focus() {}});
  h.sections.set('#dlgCancel', {});
}
// La miniatura nueva debe quedar observada Y cargarse al intersectar.
async function hidratar(h, photo, id) {
  assert.equal(h.observers[0].targets.has(photo), true,
    'la miniatura nueva debe quedar registrada en el observador');
  h.api.miniaturas = () => ({[id]: 'uri:' + id});
  h.observers[0].enter([photo]);
  await h.flushTimers();
  assert.equal(photo.src, 'uri:' + id, 'la miniatura debe cargar su URI');
}

test('persona-renombrar actualiza la tarjeta en sitio sin reiniciar la pestaña', async () => {
  const h = harness();
  const bNombre = {textContent: 'Monse'};
  const card = {
    dataset: {id: '1', n: 'Monse'},
    querySelector: sel => (sel === '.card-t-info b' ? bNombre : null),
    querySelectorAll: () => [],
  };
  h.sections.set('#persIndiceVista .card-t[data-id="1"]', card);
  dialogos(h);
  let renombrado = null;
  h.run('S.vista = "personas"; toast = () => {}; refrescar = async () => {}; renderRight = () => {}');
  h.api.persona_renombrar = (id, nom) => { renombrado = [id, nom]; return {ok: true}; };
  h.context.btn = {dataset: {accion: 'persona-renombrar', id: '1', n: 'Monse'}};
  const pending = h.run('manejarAccion(btn)');
  h.sections.get('#dlgInput').value = 'Monse 2';
  h.sections.get('#dlgOk').onclick();
  await pending;
  assert.deepEqual(renombrado, [1, 'Monse 2']);
  assert.equal(bNombre.textContent, 'Monse 2');
  assert.equal(card.dataset.n, 'Monse 2');
});

test('persona-borrar repinta vía renderVista y registra las miniaturas', async () => {
  const h = harness(), photo = image(7), sec = root([photo]);
  h.sections.set('#v-personas', sec);
  dialogos(h);
  h.run('S.vista = "personas"; toast = () => {}; refrescar = async () => {}; renderRight = () => {}');
  h.api.personas_lista = () => [{id: 1, nombre: 'Monse', n: 2, portada_id: 7}];
  h.api.persona_borrar = () => ({ok: true});
  h.context.btn = {dataset: {accion: 'persona-borrar', id: '1', n: 'Monse'}};
  const pending = h.run('manejarAccion(btn)');
  h.sections.get('#dlgOk').onclick();
  await pending;
  await hidratar(h, photo, 7);
});

test('album-borrar repinta vía renderVista y registra las miniaturas', async () => {
  const h = harness(), photo = image(7), sec = root([photo]);
  h.sections.set('#v-albumes', sec);
  dialogos(h);
  h.run('S.vista = "albumes"; toast = () => {}; refrescar = async () => {}; renderRight = () => {}');
  h.api.albums_lista = () => [{id: 5, nombre: 'Viajes', n: 3, portada_id: 7}];
  h.api.album_borrar = () => ({ok: true});
  h.context.btn = {dataset: {accion: 'album-borrar', id: '5'}};
  const pending = h.run('manejarAccion(btn)');
  h.sections.get('#dlgOk').onclick();
  await pending;
  await hidratar(h, photo, 7);
});

test('pap-restaurar-sel restaura el archivo y lo quita en sitio de la papelera', async () => {
  const h = harness();
  const quitados = [];
  let restaurados = null;
  h.run('S.vista = "papelera"; S.sel.add(7); toast = () => {}; refrescar = async () => {}; renderRight = () => {};');
  h.context.quitarItemsEnSitio = ids => quitados.push(...ids);
  h.api.restaurar = ids => { restaurados = Array.from(ids); return {ok: true}; };
  h.context.btn = {dataset: {accion: 'pap-restaurar-sel'}};
  await h.run('manejarAccion(btn)');
  assert.deepEqual(restaurados, [7]);
  assert.deepEqual(quitados, [7]);
  assert.equal(h.run('S.sel.size'), 0);
});

test('navegar durante la acción aborta el repintado de una vista inactiva', async () => {
  const h = harness(), photo = image(7), sec = root([photo]);
  h.sections.set('#v-personas', sec);
  h.sections.set('#v-galeria', root());
  dialogos(h);
  h.run('S.vista = "personas"; toast = () => {}; refrescar = async () => {}; renderRight = () => {}');
  // persona_borrar queda pendiente para poder navegar mientras espera.
  h.api.persona_borrar = () => new Promise(res => { h._resolver = res; });
  h.context.btn = {dataset: {accion: 'persona-borrar', id: '1', n: 'Monse'}};
  const pending = h.run('manejarAccion(btn)');
  h.sections.get('#dlgOk').onclick();                 // confirma el diálogo
  await new Promise(r => setImmediate(r));            // llega al await de persona_borrar
  h.run('S.vista = "galeria"');                       // el usuario navega mientras espera
  h._resolver({ok: true});
  await pending;
  // renderVista("personas") debe abortar (v !== S.vista): no observa ni pinta.
  assert.equal(h.observers[0].targets.has(photo), false,
    'una vista inactiva no debe registrar ni repintar sus miniaturas');
});