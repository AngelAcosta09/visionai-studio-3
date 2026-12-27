const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { createContext, runInContext } = require('node:vm');
const { leerAppBundle } = require('./_gui_web_bundle.cjs');
const source = leerAppBundle();

// Tanda 2: «Añadir carpeta» (registro sin análisis) debe distinguirse en la
// UI de «Indexar / Analizar», con su propio progreso y resultado. Mismo
// harness VM que gui_web_loading.test.cjs: sin navegador, sin catálogo real.
function harness() {
  const timers = new Map(), sections = new Map();
  let seq = 0;
  const document = {
    readyState: 'loading', addEventListener() {},
    querySelector: sel => sections.get(sel) || null,
    querySelectorAll: () => [],
    createElement: () => ({}),
  };
  const api = {};
  const context = createContext({document, window: {pywebview: {api}, addEventListener() {}},
    IntersectionObserver: class { observe() {} unobserve() {} disconnect() {} },
    setTimeout: fn => { timers.set(++seq, fn); return seq; },
    clearTimeout: id => timers.delete(id),
  });
  runInContext(source, context);
  return {api, sections, timers, context, run: expr => runInContext(expr, context),
    async flushTimers() {
      const tasks = [...timers.values()];
      timers.clear();
      await Promise.all(tasks.map(fn => fn()));
    }};
}
function root() {
  return {nodes: [], isConnected: true, classList: {toggle() {}},
    contains: () => false, querySelectorAll: () => [], querySelector: () => null,
    set innerHTML(html) { this.html = html; },
    get innerHTML() { return this.html; }};
}

test('index view separates quick add from indexing and analysis', async () => {
  const h = harness(), index = root();
  h.sections.set('#v-indexar', index);
  h.run('renderIndexar(); toast = () => {};');
  assert.match(index.html, /data-accion="anadir-carpeta"/);
  assert.match(index.html, /data-accion="indexar-iniciar"/);
  assert.match(index.html, /data-accion="analizar-biblioteca"/);
  assert.match(index.html, /Añadir carpeta|Añadir carpeta/);
  assert.match(index.html, /Indexar con IA local|Indexar \/ Analizar/);
  assert.match(index.html, /sin analizar/i);
});

test('quick add calls the bridge with the chosen folder and starts polling', async () => {
  const h = harness(), calls = [], messages = [];
  h.sections.set('#inpCarpeta', {value: 'C:\\fotos\\verano'});
  h.context.messages = messages;
  h.run('toast = (m,t) => messages.push([m,t]); arrancarPoll = () => { S.tareaActiva = true; };');
  h.api.anadir_carpeta = (...args) => { calls.push(args); return {ok: true}; };
  h.context.btn = {dataset: {accion: 'anadir-carpeta'}};
  await h.run('manejarAccion(btn)');
  assert.deepEqual(calls, [['C:\\fotos\\verano']]);
  assert.equal(h.run('S.tareaActiva'), true);
  // sin carpeta elegida: avisa y no llama al puente
  h.sections.set('#inpCarpeta', {value: '   '});
  h.run('S.carpeta = "";');
  await h.run('manejarAccion(btn)');
  assert.equal(calls.length, 1);
  assert.match(messages.at(-1)[0], /Elige primero una carpeta/);
});

test('quick-add progress reports its own outcome rather than index statistics', async () => {
  const h = harness(), messages = [];
  for (const id of ['#prog', '#progTit', '#progBar', '#progMsg']) h.sections.set(id, {style: {}, hidden: false});
  h.context.clearInterval = () => {};
  h.context.messages = messages;
  h.run('toast = (m,t) => messages.push([m,t]); refrescar = async () => {}; renderVista = async () => {};');
  let status = {activa: true, tipo: 'anadir_carpeta', hecho: 2, total: 4, mensaje: '2 de 4 archivos'};
  h.api.progreso = () => status;
  await h.run('pollar()');
  assert.match(h.sections.get('#progTit').textContent, /Añadiendo carpeta/i);
  status = {activa: false, tipo: 'anadir_carpeta',
            resultado: {total: 4, registrados: 3, existentes: 1, errores: 0, cancelado: false}};
  await h.run('pollar()');
  assert.match(messages[0][0], /3/);
  assert.match(messages[0][0], /1/);
  assert.doesNotMatch(messages[0][0], /Indexado|organizadas|undefined/);
  // cancelación: mensaje propio, no estadísticas de indexado
  status = {activa: false, tipo: 'anadir_carpeta', resultado: {cancelado: true, mensaje: 'Registro cancelado.'}};
  await h.run('pollar()');
  assert.match(messages[1][0], /cancelad/i);
  assert.doesNotMatch(messages[1][0], /Indexado/);
});

test('multi-disk and multi-folder queue accumulates drives, Browse results and semicolon paths', async () => {
  const h = harness(), calls = [], idxCalls = [], messages = [];
  const wrap = { hidden: true, innerHTML: '' };
  const inp = { value: '', focus() {} };
  const btnA = { innerHTML: '' };
  const btnI = { innerHTML: '' };
  h.sections.set('#colaCarpetasWrap', wrap);
  h.sections.set('#inpCarpeta', inp);
  h.sections.set('#btnAnadir', btnA);
  h.sections.set('#btnIndexar', btnI);
  h.context.messages = messages;
  h.run('toast = (m,t) => messages.push([m,t]); arrancarPoll = () => { S.tareaActiva = true; };');
  h.api.anadir_carpeta = (...args) => { calls.push(args); return {ok: true}; };
  h.api.indexar = (...args) => { idxCalls.push(args); return {ok: true}; };
  let pickN = 0;
  h.api.elegir_carpeta = () => ({ok: true, ruta: ++pickN === 1 ? 'D:\\Fotos' : 'E:\\Videos'});

  // 1) Marcar dos discos disponibles + dos carpetas vía Examinar…
  await h.run('manejarAccion({dataset: {accion: "carpeta-unidad-toggle", r: "D:\\\\"}})');
  await h.run('manejarAccion({dataset: {accion: "carpeta-unidad-toggle", r: "F:\\\\"}})');
  await h.run('manejarAccion({dataset: {accion: "indexar-explorar"}})');
  await h.run('manejarAccion({dataset: {accion: "indexar-explorar"}})');
  // Deduplicación insensible a mayúsculas
  inp.value = 'd:\\; G:\\Viajes';
  await h.run('manejarAccion({dataset: {accion: "carpeta-cola-add"}})');
  assert.equal(inp.value, '', 'al añadir a la lista se limpia el campo de texto');
  assert.deepEqual(Array.from(h.run('S.carpetasCola')), ['D:\\', 'F:\\', 'D:\\Fotos', 'E:\\Videos', 'G:\\Viajes']);
  assert.match(btnA.innerHTML, /Añadir 5 carpetas\/discos/);
  assert.match(btnI.innerHTML, /Empezar indexado completo \(5\)/);

  // 2) Quitar una de la cola y lanzar anadir-carpeta
  await h.run('manejarAccion({dataset: {accion: "carpeta-cola-quitar", r: "F:\\\\"}})');
  await h.run('manejarAccion({dataset: {accion: "anadir-carpeta"}})');
  assert.deepEqual(JSON.parse(JSON.stringify(calls)), [[['D:\\', 'D:\\Fotos', 'E:\\Videos', 'G:\\Viajes']]]);
  assert.deepEqual(Array.from(h.run('S.carpetasCola')), [], 'la cola se vacía al lanzar la tarea');

  // 3) Indexado completo también acepta múltiples rutas
  inp.value = 'D:\\Fotos; E:\\Videos';
  await h.run('manejarAccion({dataset: {accion: "indexar-iniciar"}})');
  assert.deepEqual(JSON.parse(JSON.stringify(idxCalls)), [[['D:\\Fotos', 'E:\\Videos'], '', false, 'todas']]);
});
