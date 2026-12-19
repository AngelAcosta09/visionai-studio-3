const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { createContext, runInContext } = require('node:vm');
const source = readFileSync(join(__dirname, '../src/visionai/gui_web/web/app.js'), 'utf8');

// Barra de búsqueda en dlgLista («Fusionar personas» con cientos de personas).
// DOM mínimo fiel: asignar innerHTML DESTRUGE los hijos (identidad nueva),
// como en el navegador. El stub anterior conservaba «gratis» el mismo objeto
// #dlgBusca y no detectaba que el diálogo se reconstruyera en cada pulsación
// (rompería composición IME y posición del cursor). Sin jsdom en el proyecto
// (cero dependencias Node), este stub modela justo ese ciclo de vida.
function harness() {
  let hijos = {ids: new Map(), list: null};
  const nuevoCampo = id => ({id, value: '', onclick: null, oninput: null, dataset: {},
    focus() {}, select() {}, addEventListener() {}});
  const nuevaLista = () => {
    const list = {_html: '', ops: []};
    Object.defineProperty(list, 'innerHTML', {
      get: () => list._html,
      set(html) {
        list._html = html;
        list.ops = [...html.matchAll(/data-i="(\d+)"/g)]
          .map(m => ({dataset: {i: m[1]}, onclick: null}));
      },
    });
    return list;
  };
  const scrim = {_html: '', classList: {add() {}, remove() {}, contains: () => false, toggle() {}}};
  Object.defineProperty(scrim, 'innerHTML', {
    get: () => scrim._html,
    set(html) {
      scrim._html = html;
      const ids = new Map();
      for (const m of html.matchAll(/id="([^"]+)"/g)) ids.set(m[1], nuevoCampo(m[1]));
      hijos = {ids, list: /class="dlg-list"/.test(html) ? nuevaLista() : null};
    },
  });
  const document = {
    readyState: 'loading', addEventListener() {},
    querySelector: sel => sel === '#scrim' ? scrim
      : sel === '.dlg-list' ? hijos.list
      : sel.startsWith('#') ? (hijos.ids.get(sel.slice(1)) || null) : null,
    querySelectorAll: sel => sel === '.dlg-op' ? (hijos.list ? hijos.list.ops : []) : [],
    createElement: () => ({}),
  };
  const api = {};
  const context = createContext({document, window: {pywebview: {api}, addEventListener() {}},
    IntersectionObserver: class { observe() {} unobserve() {} disconnect() {} },
    setTimeout: fn => 1, clearTimeout: () => {},
  });
  runInContext(source, context);
  return {context, api, scrim,
    qs: sel => document.querySelector(sel),
    qsa: sel => document.querySelectorAll(sel),
    run: expr => runInContext(expr, context)};
}

const PERSONAS = [
  {label: 'Ángel', sub: '141 rostros', pid: 1},
  {label: 'Monse', sub: '74 rostros', pid: 2},
  {label: 'Persona 3', sub: '54 rostros', pid: 3},
];

test('filtrarOpciones ignora mayúsculas y acentos, y también mira el subtítulo', () => {
  const h = harness();
  h.context.opcs = [{label: 'Ángel'}, {label: 'Fiesta', sub: 'Monse 74'}, {label: 'Persona 3'}];
  assert.deepEqual(h.run('filtrarOpciones(opcs, "mONSE")').map(p => p.i), [1],
    '«Monse» sólo aparece en el subtítulo de «Fiesta»');
  assert.deepEqual(h.run('filtrarOpciones(opcs, "")').map(p => p.i), [0, 1, 2]);
  assert.deepEqual(h.run('filtrarOpciones(opcs, "ANGE")').map(p => p.i), [0]);
  assert.deepEqual(h.run('filtrarOpciones(opcs, "zzz")').map(p => p.i), []);
});

test('el campo de búsqueda NO se reconstruye al filtrar (IME/cursor intactos)', async () => {
  const h = harness();
  h.context.opciones = PERSONAS;
  h.run('dlgLista({titulo: "Fusionar personas", opciones, buscar: true})');
  const inp1 = h.qs('#dlgBusca');
  assert.ok(inp1, 'el campo existe con buscar:true');
  inp1.value = 'mon';
  inp1.oninput();
  const inp2 = h.qs('#dlgBusca');
  assert.equal(inp1, inp2,
    'filtrar debe repintar sólo .dlg-list; recrear el campo rompería IME/cursor');
  assert.ok(h.qs('.dlg-list').innerHTML.includes('<b>Monse</b>'),
    'y la lista sí debe actualizarse');
});

test('el diálogo con búsqueda filtra y la selección conserva el índice original', async () => {
  const h = harness();
  h.context.opciones = PERSONAS;
  const pending = h.run('dlgLista({titulo: "Fusionar personas", opciones, buscar: true})');
  assert.match(h.qs('.dlg-list').innerHTML, /<b>Ángel<\/b>/, 'la lista abre completa');
  const inp = h.qs('#dlgBusca');
  inp.value = 'mon';
  inp.oninput();
  const html = h.qs('.dlg-list').innerHTML;
  assert.ok(html.includes('<b>Monse</b>'), 'el filtro muestra a Monse');
  assert.ok(!html.includes('<b>Ángel</b>'), 'el filtro oculta a Ángel');
  assert.ok(!html.includes('<b>Persona 3</b>'), 'el filtro oculta a Persona 3');
  const op = h.qsa('.dlg-op').find(b => b.dataset.i === '1');
  assert.ok(op, 'la fila visible lleva el índice original (1 = Monse)');
  op.onclick();
  const elegido = await pending;
  assert.equal(elegido.pid, 2,
    'debe resolverse con la opción original, no con la posición filtrada');
});

test('sin coincidencias el diálogo lo comunica y Cancelar resuelve null', async () => {
  const h = harness();
  h.context.opciones = PERSONAS;
  const pending = h.run('dlgLista({titulo: "Fusionar personas", opciones, buscar: true})');
  const inp = h.qs('#dlgBusca');
  inp.value = 'zzz';
  inp.oninput();
  assert.match(h.qs('.dlg-list').innerHTML, /Sin coincidencias/);
  assert.equal(h.qsa('.dlg-op').length, 0, 'sin filas no hay botones que seleccionar');
  h.qs('#dlgCancel').onclick();
  assert.equal(await pending, null);
});

test('los nombres con markup quedan escapados en la lista filtrada', async () => {
  const h = harness();
  h.context.opciones = [{label: '<img src=x onerror=alert(1)>', sub: 'x', pid: 9}];
  const pending = h.run('dlgLista({titulo: "Fusionar", opciones, buscar: true})');
  const inp = h.qs('#dlgBusca');
  inp.value = 'img';
  inp.oninput();
  const html = h.qs('.dlg-list').innerHTML;
  assert.ok(!html.includes('<img src=x'), 'el markup del nombre no debe inyectarse');
  assert.ok(html.includes('&lt;img'), 'debe aparecer escapado (disciplina XSS)');
  h.qsa('.dlg-op')[0].onclick();
  assert.equal((await pending).pid, 9);
});

test('dlgLista sin buscar no crea campo y sigue seleccionable (compatibilidad)', async () => {
  const h = harness();
  h.context.opciones = PERSONAS;
  const pending = h.run('dlgLista({titulo: "Añadir a álbum", opciones})');
  assert.equal(h.qs('#dlgBusca'), null, 'sin buscar no hay campo de búsqueda');
  assert.ok(h.qs('.dlg-list').innerHTML.includes('<b>Ángel</b>'));
  h.qsa('.dlg-op')[2].onclick();
  assert.equal((await pending).pid, 3);
});