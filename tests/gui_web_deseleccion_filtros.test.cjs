const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { createContext, runInContext } = require('node:vm');
const source = readFileSync(join(__dirname, '../src/visionai/gui_web/web/app.js'), 'utf8');

// Regresiones de deselección de filtros de galería (queja del usuario dic 2026:
// al deseleccionar tema, etiqueta, categoría o formato se quedaba viendo el
// subconjunto). Harness idéntico al de gui_web_filtros_laterales.test.cjs:
// ejecuta el app.js real en un contexto VM con document/timers simulados.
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
function defer() {
  let resolve;
  const promise = new Promise(r => { resolve = r; });
  return {promise, resolve};
}

// Peticiones "sin filtros": todos los campos de filtro en su valor neutro.
const NEUTRO = {q: '', categoria: null, etiqueta: null, album_id: null,
  persona_id: null, favorito: false, video: false, imagen: false};
function reqSinFiltros(req) {
  return Object.entries(NEUTRO).every(([k, v]) => req[k] === v);
}
// Listado simulado: con cualquier filtro activo devuelve un subconjunto
// (id 9); sin filtros, la galería completa (ids 1 y 2). Registra cada petición.
function listarSimulado(h, reqs) {
  h.api.listar = req => {
    reqs.push(req);
    const filtrado = Object.keys(NEUTRO).some(k => req[k] !== NEUTRO[k]);
    const items = filtrado ? [item(9)] : [item(1), item(2)];
    return {items, total: items.length};
  };
}
function galeriaPreparada(h) {
  h.sections.set('#v-galeria', root());
  h.run('pintaSel = () => {}; renderRight = () => {}; S.vista = "galeria";');
}

/* ---- ÁLBUM -------------------------------------------------------------- */

test('la X del chip de un álbum borra el filtro y recupera toda la galería', async () => {
  const h = harness();
  const reqs = [];
  h.sections.set('#v-albumes', root());
  galeriaPreparada(h);
  h.api.albums_lista = () => [{id: 4, nombre: 'Playa', n: 2}];
  listarSimulado(h, reqs);
  h.run('S.vista = "albumes";');
  // navegación desde Álbumes → galería filtrada por el álbum, con chip
  h.context.btn = {dataset: {accion: 'album-abrir', id: '4'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.album_id'), 4);
  assert.equal(h.run('S.ctxNombre'), 'Álbum: Playa');
  const gal = h.sections.get('#v-galeria');
  assert.match(gal.html, /Álbum: Playa/);
  assert.match(gal.html, /data-accion="fil-limpiar-ctx"/);
  // deselección: la X del chip
  h.context.btn = {dataset: {accion: 'fil-limpiar-ctx'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.album_id'), null, 'la X debe quitar el filtro de álbum');
  assert.equal(h.run('S.ctxNombre'), null);
  assert.ok(reqSinFiltros(reqs.at(-1)), 'la petición tras deseleccionar va sin filtros');
  assert.doesNotMatch(gal.html, /fil-limpiar-ctx/, 'el chip desaparece');
  assert.match(gal.html, /foto-1/);
  assert.match(gal.html, /foto-2/, 'se recuperan todas las fotos y vídeos');
  assert.doesNotMatch(gal.html, /foto-9/);
});

test('tras quitar el álbum, un listado tardío no devuelve el subconjunto', async () => {
  const h = harness();
  const reqs = [];
  galeriaPreparada(h);
  const lento = defer();
  h.api.listar = req => {
    reqs.push(req);
    return req.album_id ? lento.promise : {items: [item(1), item(2)], total: 2};
  };
  h.run('S.filtros.album_id = 4; S.ctxNombre = "Álbum: Playa";');
  const primero = h.run('renderVista()');        // render del subconjunto: lento
  // el usuario deselecciona mientras la petición está en vuelo
  h.context.btn = {dataset: {accion: 'fil-limpiar-ctx'}};
  const despues = h.run('manejarAccion(btn)');   // render completo: rápido
  lento.resolve({items: [item(9)], total: 1});   // llega tarde el subconjunto
  await Promise.all([primero, despues]);
  assert.equal(h.run('S.filtros.album_id'), null);
  assert.ok(reqSinFiltros(reqs.at(-1)), 'la nueva petición va sin filtros');
  const gal = h.sections.get('#v-galeria');
  assert.match(gal.html, /foto-1/);
  assert.doesNotMatch(gal.html, /foto-9/, 'la respuesta tardía no restaura el subconjunto');
});

/* ---- ETIQUETA ------------------------------------------------------------ */

test('deseleccionar la etiqueta del lateral quita también su chip contextual', async () => {
  const h = harness();
  const reqs = [];
  h.sections.set('#v-inicio', root());
  galeriaPreparada(h);
  listarSimulado(h, reqs);
  h.run('S.vista = "inicio";');
  // navegación desde otra pestaña: etiqueta + chip "Etiqueta: gato"
  h.context.btn = {dataset: {accion: 'fil-etiqueta', v: 'gato'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.vista'), 'galeria');
  assert.equal(h.run('S.filtros.etiqueta'), 'gato');
  assert.equal(h.run('S.ctxNombre'), 'Etiqueta: gato');
  // deselección con el toggle del lateral
  h.context.btn = {dataset: {accion: 'fil-etiqueta', v: 'gato'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.etiqueta'), null);
  assert.equal(h.run('S.ctxNombre'), null, 'el chip no debe quedar señalando una etiqueta ya quitada');
  assert.ok(reqSinFiltros(reqs.at(-1)));
  const gal = h.sections.get('#v-galeria');
  assert.doesNotMatch(gal.html, /Etiqueta: gato/);
  assert.match(gal.html, /foto-1/);
  assert.match(gal.html, /foto-2/);
});

test('la etiqueta lateral convive con el álbum: el chip del álbum sigue visible y la X recupera todo', async () => {
  const h = harness();
  const reqs = [];
  galeriaPreparada(h);
  listarSimulado(h, reqs);
  h.run('S.filtros.album_id = 4; S.ctxNombre = "Álbum: Playa";');
  // activar una etiqueta del lateral NO debe ocultar el chip de un filtro vivo
  h.context.btn = {dataset: {accion: 'fil-etiqueta', v: 'gato'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.etiqueta'), 'gato');
  assert.equal(h.run('S.filtros.album_id'), 4, 'el álbum sigue filtrando');
  assert.equal(h.run('S.ctxNombre'), 'Álbum: Playa', 'el chip del álbum sigue visible mientras filtre');
  // deseleccionar la etiqueta: el álbum sigue ahí y su chip también
  h.context.btn = {dataset: {accion: 'fil-etiqueta', v: 'gato'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.etiqueta'), null);
  assert.equal(h.run('S.ctxNombre'), 'Álbum: Playa');
  // quitar el álbum (único filtro restante) recupera toda la galería
  h.context.btn = {dataset: {accion: 'fil-limpiar-ctx'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.album_id'), null);
  assert.equal(h.run('S.ctxNombre'), null);
  assert.ok(reqSinFiltros(reqs.at(-1)));
  const gal = h.sections.get('#v-galeria');
  assert.match(gal.html, /foto-1/);
  assert.match(gal.html, /foto-2/);
  assert.doesNotMatch(gal.html, /Álbum: Playa/);
});

test('una respuesta tardía de la etiqueta no restaura el subconjunto', async () => {
  const h = harness();
  galeriaPreparada(h);
  const lento = defer();
  let n = 0;
  h.api.listar = () => (++n === 1 ? lento.promise : {items: [item(1), item(2)], total: 2});
  h.run('S.filtros.etiqueta = "gato"; S.ctxNombre = "Etiqueta: gato";');
  const primero = h.run('renderVista()');
  h.context.btn = {dataset: {accion: 'fil-etiqueta', v: 'gato'}};  // toggle off
  const despues = h.run('manejarAccion(btn)');
  lento.resolve({items: [item(9)], total: 1});
  await Promise.all([primero, despues]);
  assert.equal(h.run('S.filtros.etiqueta'), null);
  assert.equal(h.run('S.ctxNombre'), null);
  const gal = h.sections.get('#v-galeria');
  assert.match(gal.html, /foto-1/);
  assert.doesNotMatch(gal.html, /foto-9/);
});

/* ---- CATEGORÍA y FORMATO (toggles del lateral / barra superior) ---------- */

test('deseleccionar la categoría del lateral recupera toda la galería', async () => {
  const h = harness();
  const reqs = [];
  galeriaPreparada(h);
  listarSimulado(h, reqs);
  h.context.btn = {dataset: {accion: 'fil-cat', v: 'Viajes'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.categoria'), 'Viajes');
  assert.equal(reqs.at(-1).categoria, 'Viajes');
  h.context.btn = {dataset: {accion: 'fil-cat', v: 'Viajes'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.categoria'), null);
  assert.ok(reqSinFiltros(reqs.at(-1)));
  const gal = h.sections.get('#v-galeria');
  assert.match(gal.html, /foto-1/);
  assert.match(gal.html, /foto-2/, 'se recuperan todas las fotos y vídeos');
  assert.doesNotMatch(gal.html, /foto-9/);
});

test('deseleccionar Vídeos o Imágenes recupera toda la galería y conserva la exclusividad', async () => {
  const h = harness();
  const reqs = [];
  galeriaPreparada(h);
  listarSimulado(h, reqs);
  h.context.btn = {dataset: {accion: 'fil-video'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.video'), true);
  assert.equal(reqs.at(-1).video, true);
  h.context.btn = {dataset: {accion: 'fil-video'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.video'), false);
  assert.ok(reqSinFiltros(reqs.at(-1)));
  h.context.btn = {dataset: {accion: 'fil-imagen'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.imagen'), true);
  h.context.btn = {dataset: {accion: 'fil-imagen'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.imagen'), false);
  assert.ok(reqSinFiltros(reqs.at(-1)));
  const gal = h.sections.get('#v-galeria');
  assert.match(gal.html, /foto-1/);
  assert.match(gal.html, /foto-2/);
  // semántica de filtros independientes: Favoritas convive con Vídeos;
  // Vídeos e Imágenes siguen siendo excluyentes entre sí
  h.context.btn = {dataset: {accion: 'fil-fav'}};
  await h.run('manejarAccion(btn)');
  h.context.btn = {dataset: {accion: 'fil-video'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.favorito'), true, 'Favoritas es independiente');
  assert.equal(h.run('S.filtros.video'), true);
  h.context.btn = {dataset: {accion: 'fil-imagen'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.filtros.video'), false, 'Imágenes apaga Vídeos');
  assert.equal(h.run('S.filtros.favorito'), true, 'y no toca Favoritas');
});

test('una respuesta tardía no restaura el filtro tras deseleccionar categoría o formato', async t => {
  for (const [accion, campo, valor, v] of [['fil-cat', 'categoria', 'Viajes', 'Viajes'],
      ['fil-video', 'video', true, undefined], ['fil-fav', 'favorito', true, undefined]]) {
    await t.test(accion, async () => {
      const h = harness();
      galeriaPreparada(h);
      const lento = defer();
      let n = 0;
      h.api.listar = req => {
        // la primera petición (con el filtro puesto) es la lenta
        return (++n === 1 && req[campo] === valor) ? lento.promise
          : {items: [item(1), item(2)], total: 2};
      };
      h.run(`S.filtros.${campo} = ${JSON.stringify(valor)};`);
      const primero = h.run('renderVista()');
      h.context.btn = {dataset: {accion, ...(v !== undefined ? {v} : {})}};
      const despues = h.run('manejarAccion(btn)');   // toggle off
      lento.resolve({items: [item(9)], total: 1});
      await Promise.all([primero, despues]);
      /* Campos booleanos (favorito/video/imagen): su valor neutro es false
         (S.filtros inicial y NEUTRO); los de id/nombre se deseleccionan a
         null. El bucle incluye fil-video y antes esperaba null para él,
         incompatible con reqSinFiltros (exige video === false): contradicción
         interna de la prueba, no del código — el comportamiento correcto es
         false (= neutro) y listar lo trata como «sin filtro». */
      assert.equal(h.run(`S.filtros.${campo}`),
        ['favorito', 'video', 'imagen'].includes(campo) ? false : null);
      assert.ok(reqSinFiltros(Object.assign({}, h.run(`S.filtros`))),
        'tras deseleccionar no queda ningún filtro');
      const gal = h.sections.get('#v-galeria');
      assert.match(gal.html, /foto-1/);
      assert.doesNotMatch(gal.html, /foto-9/, 'la respuesta tardía no restaura el subconjunto');
    });
  }
});