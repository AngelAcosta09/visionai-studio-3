const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { createContext, runInContext } = require('node:vm');
const source = readFileSync(join(__dirname, '../src/visionai/gui_web/web/app.js'), 'utf8');

// Run the actual application script. Drive observer events and bridge timing
// explicitly: no browser extensions, real catalog, or media I/O are involved.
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
function defer() {
  let resolve;
  const promise = new Promise(r => { resolve = r; });
  return {promise, resolve};
}

function item(id) { return {id, nombre: `foto-${id}`, etiquetas: []}; }

test('duplicate keep and reevaluate actions register replacement thumbnails', async t => {
  for (const action of ['dups-miembro-conservar', 'dups-reevaluar', 'dups-reevaluar-todas']) {
    await t.test(action, async () => {
      const h = harness(), photo = image(7), dups = root([photo]);
      h.sections.set('#v-duplicados', dups);
      h.run('S.vista = "duplicados"; toast = () => {}; refrescar = async () => {}; renderRight = () => {}');
      h.api.duplicados = () => ({grupos:[{miembros:[{file_id:7,nombre:'foto',score:1,mejor:true}]}]});
      h.api.dups_excepciones = () => ({excepciones:[{file_id:7,nombre:'foto',ruta:'x',cuando:'hoy'}]});
      h.api.dups_conservar = h.api.dups_reevaluar = () => ({ok:true,mensaje:'ok'});
      h.context.btn = {dataset:{accion:action,id:'7'}};
      await h.run('manejarAccion(btn)');
      assert.equal(h.observers[0].targets.has(photo), true);
      h.api.miniaturas = () => ({'7':'uri:7'});
      h.observers[0].enter([photo]); await h.flushTimers();
      assert.equal(photo.src, 'uri:7');
    });
  }
});

test('existing library analysis is accessible without importing and starts with explicit defaults', async () => {
  const h = harness(), index = root(), calls = [];
  h.sections.set('#v-indexar', index);
  h.sections.set('#analisisEtiquetas', {checked:true});
  h.sections.set('#analisisRostros', {checked:true});
  h.sections.set('#analisisLista', {value:''});
  h.run('renderIndexar(); toast = () => {}; arrancarPoll = () => { S.tareaActiva = true; }');
  assert.match(index.html, /data-accion="analizar-biblioteca"/);
  assert.match(index.html, /sin importar/i);
  h.api.analizar_biblioteca = (...args) => { calls.push(args); return {ok:true}; };
  h.context.btn = {dataset:{accion:'analizar-biblioteca'}};
  await h.run('manejarAccion(btn)');
  assert.deepEqual(calls, [['','todas',true]]);
  assert.equal(h.run('S.tareaActiva'), true);
});

test('viewer retrieves reviewable suggestions and only accepts a chosen label manually', async () => {
  const h = harness(), viewer = root(), calls = [];
  viewer.classList = {add(){},remove(){}}; h.sections.set('#visor', viewer);
  h.api.detalle = id => ({ok:true,item:{id,nombre:'foto',ruta:'foto',top3:[]},caras:[],similar:[],quality:{}});
  h.api.sugerencias_biblioteca = id => { calls.push(['suggest',id]); return {ok:true,revisables:true,vigentes:true,sugerencias:[
    {nombre:'<gato>',similitud:0.31,aceptada:false},{nombre:'perro',similitud:0.2,aceptada:true}]}; };
  h.api.etiquetar = (ids,nombre) => { calls.push(['tag',Array.from(ids),nombre]); return {ok:true,mensaje:'ok'}; };
  h.run('cablegarVideo = () => {}; toast = () => {}; refrescar = async () => {}');
  await h.run('abrirVisor(5)');
  assert.match(viewer.html, /&lt;gato&gt;/); assert.match(viewer.html, /data-accion="visor-aceptar-sugerencia"/);
  assert.match(viewer.html, /no calibrad/i); assert.match(viewer.html, /Aceptada/);
  assert.deepEqual(calls, [['suggest',5]]);
  h.context.btn = {dataset:{accion:'visor-aceptar-sugerencia',v:'<gato>',id:'5'}};
  await h.run('manejarAccion(btn)');
  assert.deepEqual(calls.slice(0,2), [['suggest',5],['tag',[5],'<gato>']]);
});

test('library analysis progress reports its own outcome rather than index statistics', async () => {
  const h = harness(), messages = [];
  for (const id of ['#prog','#progTit','#progBar','#progMsg']) h.sections.set(id,{style:{},hidden:false});
  h.context.clearInterval = () => {};
  h.context.messages = messages;
  h.run('toast = (m,t) => messages.push([m,t]); refrescar = async () => {}; renderVista = async () => {}');
  let status = {activa:true,tipo:'analizar_biblioteca',hecho:1,total:2,mensaje:'1 de 2'};
  h.api.progreso = () => status;
  await h.run('pollar()');
  assert.match(h.sections.get('#progTit').textContent, /biblioteca/i);
  status = {activa:false,tipo:'analizar_biblioteca',resultado:{total:2,sugeridos:2,rostros:3,errores:1,cancelado:false}};
  await h.run('pollar()');
  assert.match(messages[0][0], /2.*suger/); assert.match(messages[0][0], /3.*rostro/); assert.match(messages[0][0], /1.*error/);
  assert.doesNotMatch(messages[0][0], /Indexado|undefined/);
});

test('accepting a suggestion does not reopen an old image while navigation is pending', async () => {
  const h = harness(), viewer = root(), save = defer(), next = defer();
  viewer.classList = {add(){},remove(){}}; h.sections.set('#visor', viewer);
  h.api.detalle = id => id === 6 ? next.promise : {ok:true,item:{id,nombre:`foto-${id}`,ruta:'x'},caras:[],similar:[]};
  h.api.sugerencias_biblioteca = () => ({ok:true,vigentes:true,sugerencias:[]});
  h.api.etiquetar = () => save.promise;
  h.run('cablegarVideo = () => {}; toast = () => {}; refrescar = async () => {}');
  await h.run('abrirVisor(5)');
  h.context.btn = {dataset:{accion:'visor-aceptar-sugerencia',id:'5',v:'gato'}};
  const accepting = h.run('manejarAccion(btn)');
  const navigating = h.run('abrirVisor(6)');
  save.resolve({ok:true}); await accepting;
  next.resolve({ok:true,item:{id:6,nombre:'foto-6',ruta:'x'},caras:[],similar:[]});
  await navigating;
  assert.equal(h.run('S.visorId'),6);
});

test('analysis allows face-only and custom-label modes and rejects empty selection', async () => {
  const h = harness(), calls = [], messages = [];
  const tags = {checked:false}, faces = {checked:true}, input = {value:'gato, perro'};
  h.sections.set('#analisisEtiquetas',tags); h.sections.set('#analisisRostros',faces); h.sections.set('#analisisLista',input);
  h.context.messages = messages;
  h.run('toast = (m,t) => messages.push([m,t]); arrancarPoll = () => {}');
  h.api.analizar_biblioteca = (...args) => { calls.push(args); return {ok:true}; };
  h.context.btn = {dataset:{accion:'analizar-biblioteca'}};
  await h.run('manejarAccion(btn)');
  tags.checked = true; faces.checked = false; await h.run('manejarAccion(btn)');
  tags.checked = false; await h.run('manejarAccion(btn)');
  assert.deepEqual(calls, [['','ninguna',true],['gato, perro','personal',false]]);
  assert.match(messages.at(-1)[0],/Selecciona/);
});

test('analysis cancellation calls bridge and completed cancellation is not reported as indexation', async () => {
  const h = harness(), handlers = {}, messages = [], calls = [];
  for (const id of ['#prog','#progTit','#progBar','#progMsg']) h.sections.set(id,{style:{},hidden:false});
  h.sections.set('#q',{addEventListener(){}}); h.sections.set('#tglModo',{addEventListener(){}});
  h.sections.set('#progCancel',{addEventListener:(_type,fn)=>handlers.cancel=fn});
  h.context.messages = messages; h.context.clearInterval = () => {};
  h.run('toast = (m,t) => messages.push([m,t]); refrescar = async () => {}; renderVista = async () => {}; wireEventos()');
  h.api.cancelar = () => { calls.push('cancelar'); return {ok:true}; };
  h.api.progreso = () => ({tipo:'analizar_biblioteca',activa:false,resultado:{cancelado:true,total:2,sugeridos:1,rostros:0,errores:0}});
  await handlers.cancel(); await h.run('pollar()');
  assert.deepEqual(calls,['cancelar']); assert.match(messages[1][0],/cancelad/i); assert.doesNotMatch(messages[1][0],/Indexado/);
});

test('failed cancellation shows the bridge error without claiming cancellation started', async () => {
  const h = harness(), handlers = {}, messages = [];
  h.sections.set('#q',{addEventListener(){}}); h.sections.set('#tglModo',{addEventListener(){}});
  h.sections.set('#progCancel',{addEventListener:(_type,fn)=>handlers.cancel=fn});
  h.context.messages = messages;
  h.run('toast = (m,t) => messages.push([m,t]); wireEventos()');
  h.api.cancelar = () => ({ok:false,mensaje:'No hay ninguna tarea en curso.'});
  await handlers.cancel();
  assert.deepEqual(messages.map(x=>x[0]), ['No hay ninguna tarea en curso.']);
});

test('viewer never displays non-current suggestions and ignores a late suggestion reply', async () => {
  const h = harness(), viewer = root(), pending = defer();
  viewer.classList = {add(){},remove(){}}; h.sections.set('#visor', viewer);
  h.api.detalle = id => ({ok:true,item:{id,nombre:`foto-${id}`,ruta:'x'},caras:[],similar:[]});
  h.api.sugerencias_biblioteca = id => id === 1 ? pending.promise : ({ok:true,vigentes:false,sugerencias:[{nombre:'obsoleta',similitud:0.9}]});
  h.run('cablegarVideo = () => {}');
  const first = h.run('abrirVisor(1)'); await new Promise(resolve => setImmediate(resolve));
  await h.run('abrirVisor(2)');
  pending.resolve({ok:true,vigentes:true,sugerencias:[{nombre:'vieja',similitud:0.8}]}); await first;
  assert.equal(h.run('S.visorId'),2);
  assert.doesNotMatch(viewer.html,/obsoleta|vieja/);
  assert.match(viewer.html,/No hay sugerencias vigentes/);
});

test('loads all visible thumbnail IDs in bounded serial batches without reobserving hydrated images', async () => {
  const h = harness();
  const nodes = Array.from({length: 217}, (_, i) => image(i + 1));
  const first = defer();
  const calls = [];
  h.api.miniaturas = async ids => {
    calls.push([...ids]);
    if (calls.length === 1) await first.promise;
    return Object.fromEntries(ids.map(id => [id, `uri:${id}`]));
  };
  h.context.area = root(nodes);
  h.run('observarThumbs(area)');
  h.observers[0].enter(nodes.slice(0, 210));
  const active = h.flushTimers();
  h.observers[0].enter(nodes.slice(210));
  await h.flushTimers();
  assert.equal(calls.length, 1, 'bridge should have only one request in flight');
  first.resolve();
  await active;
  while (h.timers.size) await h.flushTimers();
  assert.ok(calls.every(ids => ids.length <= 64));
  assert.deepEqual(calls.flat(), nodes.map((_, i) => String(i + 1)));
  assert.ok(nodes.every((node, i) => node.src === `uri:${i + 1}`));
  h.run('observarThumbs(area)');
  assert.equal(h.observers[0].targets.size, 0);
});

test('navigation drops queued thumbnail work and stale replies without changing the new pane', async () => {
  const h = harness();
  const previous = image(1), queued = image(2);
  h.sections.set('#v-galeria', root([previous, queued]));
  h.sections.set('#v-indexar', root());
  h.run('renderIndexar = () => {}; renderRight = () => {}');
  h.context.area = h.sections.get('#v-galeria');
  h.run('observarThumbs(area)');
  const pending = defer(), calls = [];
  h.api.miniaturas = ids => { calls.push(...ids); return pending.promise; };
  h.observers[0].enter([previous]);
  const active = h.flushTimers();
  h.observers[0].enter([queued]);
  await h.run('go("indexar")');
  pending.resolve({'1': 'stale'});
  await active;
  await h.flushTimers();
  assert.deepEqual(calls, ['1']);
  assert.equal(previous.src, undefined);
  assert.equal(h.observers[0].targets.size, 0);
});

test('rapid gallery rerenders apply only the newest response and hydrate its thumbnails', async () => {
  const h = harness();
  const photo = image(2);
  const gallery = root([photo]);
  const first = defer(), latest = defer();
  h.sections.set('#v-galeria', gallery);
  h.run('S.vista = "galeria"; pintaSel = () => {}; renderRight = () => {}');
  h.api.listar = req => req.q === 'new' ? latest.promise : first.promise;
  const oldRender = h.run('renderVista()');
  const newRender = h.run('S.filtros.q = "new"; renderVista()');
  latest.resolve({items: [item(2)], total: 1});
  await newRender;
  first.resolve({items: [item(1)], total: 1});
  await oldRender;
  assert.match(gallery.html, /foto-2/);
  assert.doesNotMatch(gallery.html, /foto-1/);
  assert.deepEqual([...h.observers[0].targets], [photo]);
});

test('gallery pagination has one request per offset and discards a late page after filtering', async () => {
  const h = harness();
  const gallery = root();
  const anchor = {nextElementSibling: null};
  const appended = [];
  const button = {};
  gallery.querySelector = () => button;
  const grid = {parentElement: gallery, lastElementChild: anchor,
    insertAdjacentHTML(where, html) { appended.push(html); }};
  h.sections.set('#v-galeria', gallery);
  h.sections.set('#grid', grid);
  h.run('S.vista = "galeria"; pintaSel = () => {}; renderRight = () => {}');
  const waiting = defer();
  const offsets = [];
  h.api.listar = req => {
    offsets.push(req.offset);
    if (req.offset) return waiting.promise;
    return {items: [item(req.q ? 9 : 1)], total: 5};
  };
  await h.run('renderVista()');
  const page = h.run('cargarMas()');
  const duplicate = h.run('cargarMas()');
  await h.run('S.filtros.q = "other"; renderVista()');
  waiting.resolve({items: [item(2)], total: 5});
  await Promise.all([page, duplicate]);
  assert.deepEqual(offsets, [0, 1, 0]);
  assert.deepEqual(appended, []);
  assert.match(gallery.html, /foto-9/);
  assert.equal(h.run('S.items[0].id'), 9);
});

test('duplicate sentinel is disconnected on exit and late events cannot append a page', async () => {
  const h = harness();
  const dups = root();
  const sentinel = {isConnected: true, querySelector: () => ({})};
  const appended = [];
  const list = {children: {length: 40}, insertAdjacentHTML: (_where, html) => appended.push(html)};
  h.sections.set('#v-duplicados', dups);
  h.sections.set('#v-indexar', root());
  h.sections.set('.dups-mas', sentinel);
  h.sections.set('#dupsLista', list);
  dups.querySelector = sel => h.sections.get(sel);
  h.run('pintaGrupoDup = g => String(g.grupo); renderIndexar = () => {}; renderRight = () => {}');
  h.api.duplicados = () => ({grupos: Array.from({length: 81}, (_, i) => ({grupo: i, miembros: []}))});
  h.api.dups_excepciones = () => ({excepciones: []});
  await h.run('go("duplicados")');
  assert.match(dups.html, /41 grupos restantes/);
  assert.equal(h.observers[1].targets.has(sentinel), true);
  await h.run('go("indexar")');
  h.observers[1].enter([sentinel]);
  assert.equal(h.observers[1].targets.size, 0);
  assert.deepEqual(appended, []);
});

test('obsolete duplicate sentinel cannot paginate a replacement render', async () => {
  const h = harness(), dups = root();
  const old = {isConnected:false,querySelector:()=>({})}, current = {isConnected:true,querySelector:()=>({})};
  const appended = [], anchor = {nextElementSibling:null};
  const list = {children:{length:40},lastElementChild:anchor,insertAdjacentHTML:(_where,html)=>appended.push(html)};
  h.sections.set('#v-duplicados', dups); h.sections.set('#dupsLista',list); h.sections.set('.dups-mas',old);
  h.run('S.vista = "duplicados"; renderRight = () => {}; pintaGrupoDup = g => String(g.grupo)');
  h.api.duplicados = () => ({grupos:Array.from({length:81},(_,i)=>({grupo:i,miembros:[]}))});
  h.api.dups_excepciones = () => ({excepciones:[]});
  await h.run('renderVista()'); h.sections.set('.dups-mas',current); await h.run('renderVista()');
  h.observers[1].enter([old]);
  assert.deepEqual(appended, []);
  h.observers[1].enter([current]);
  assert.equal(appended.length, 1);
});

test('gallery sorting and each filter register new thumbnails and discard stale responses', async t => {
  for (const [action, value] of [['dd-orden-sel', 'nombre'], ['fil-todas', ''],
    ['fil-cat', 'Viajes'], ['fil-fav', ''], ['fil-video', '']]) {
    await t.test(action, async () => {
      const h = harness(), photo = image(2), gallery = root([photo]);
      h.sections.set('#v-galeria', gallery);
      h.sections.set('#q', {value: 'viejo'});
      h.run('S.vista = "galeria"; pintaSel = () => {}; renderRight = () => {}');
      const old = defer(), newest = defer();
      let calls = 0;
      h.api.listar = () => ++calls === 1 ? old.promise : newest.promise;
      const first = h.run('renderVista()');
      h.context.btn = {dataset: {accion: action, v: value}};
      const next = h.run('manejarAccion(btn)');
      newest.resolve({items: [item(2)], total: 1});
      await next;
      old.resolve({items: [item(1)], total: 1});
      await first;
      assert.match(gallery.html, /foto-2/);
      assert.doesNotMatch(gallery.html, /foto-1/);
      assert.equal(h.observers[0].targets.has(photo), true, 'new image must be observed');
      h.api.miniaturas = ids => Object.fromEntries(ids.map(id => [id, `uri:${id}`]));
      h.observers[0].enter([photo]);
      await h.flushTimers();
      assert.equal(photo.src, 'uri:2');
    });
  }
});

test('debounced search observes thumbnails and ignores a late previous search', async () => {
  const h = harness(), photo = image(2), gallery = root([photo]);
  const handlers = {};
  h.sections.set('#v-galeria', gallery);
  h.sections.set('#q', {addEventListener: (type, fn) => { handlers[type] = fn; }});
  h.sections.set('#tglModo', {addEventListener() {}});
  h.sections.set('#progCancel', {addEventListener() {}});
  h.run('S.vista = "galeria"; pintaSel = () => {}; renderRight = () => {}; wireEventos()');
  const old = defer(), newest = defer();
  h.api.listar = req => req.q === 'new' ? newest.promise : old.promise;
  handlers.input({target: {value: 'old'}});
  const first = h.flushTimers();
  handlers.input({target: {value: 'new'}});
  const second = h.flushTimers();
  newest.resolve({items: [item(2)], total: 1});
  await second;
  old.resolve({items: [item(1)], total: 1});
  await first;
  assert.match(gallery.html, /foto-2/);
  assert.doesNotMatch(gallery.html, /foto-1/);
  assert.equal(h.observers[0].targets.has(photo), true);
  h.api.miniaturas = ids => Object.fromEntries(ids.map(id => [id, `uri:${id}`]));
  h.observers[0].enter([photo]);
  await h.flushTimers();
  assert.equal(photo.src, 'uri:2');
});

test('Todas cancels pending search before its debounce can restore it', async () => {
  const h = harness(), handlers = {}, gallery = root();
  h.sections.set('#v-galeria', gallery);
  h.sections.set('#q', {value:'viejo', addEventListener:(type, fn) => { handlers[type] = fn; }});
  h.sections.set('#tglModo', {addEventListener(){}}); h.sections.set('#progCancel', {addEventListener(){}});
  h.run('pintaSel = () => {}; renderRight = () => {}; wireEventos()');
  const queries = []; h.api.listar = req => { queries.push(req.q); return {items:[],total:0}; };
  handlers.input({target:{value:'viejo'}});
  h.context.btn = {dataset:{accion:'fil-todas'}};
  await h.run('manejarAccion(btn)'); await h.flushTimers();
  assert.deepEqual(queries, ['']);
  assert.equal(h.run('S.filtros.q'), '');
});

test('startup opens gallery and the navigation has no Inicio tab', async () => {
  const h = harness();
  const html = readFileSync(join(__dirname, '../src/visionai/gui_web/web/index.html'), 'utf8');
  assert.doesNotMatch(html, /data-vista="inicio"/);
  assert.match(html, /data-vista="galeria"[^>]*class="on"/);
  assert.match(html, /class="vista on" id="v-galeria"/);
  h.api.estado = () => ({ajustes: {tema: 'aurora', modo: 'oscuro'}});
  h.api.facetas = () => ({categorias: [], etiquetas: []});
  h.api.etiquetas_sugeridas = () => ({});
  h.run('wireEventos = () => {}; instalarBordes = () => {}; aplicarTema = () => {}; aplicarModo = () => {}; pintaNav = () => {}; pintarTituloBarra = () => {}; go = async v => { S.vista = v; }');
  await h.run('boot()');
  assert.equal(h.run('S.vista'), 'galeria');
});

test('startup does not override navigation performed while data is loading', async () => {
  const h = harness(), waiting = defer();
  h.sections.set('#v-indexar', root()); h.sections.set('#v-galeria', root());
  h.api.listar = () => ({items:[],total:0});
  h.api.estado = () => waiting.promise;
  h.api.facetas = () => ({categorias:[], etiquetas:[]}); h.api.etiquetas_sugeridas = () => ({});
  h.run('wireEventos = () => {}; instalarBordes = () => {}; aplicarTema = () => {}; aplicarModo = () => {}; pintaNav = () => {}; pintarTituloBarra = () => {}; renderIndexar = () => {}; renderRight = () => {}');
  const boot = h.run('boot()');
  await h.run('go("indexar")');
  waiting.resolve({ajustes:{tema:'aurora',modo:'oscuro'}});
  await boot;
  assert.equal(h.run('S.vista'), 'indexar');
});

test('viewer drops thumbnail observers and ignores details after closing', async () => {
  const h = harness();
  const photo = image(5);
  const viewer = root([photo]);
  viewer.classList = {add() {}, remove() {}};
  h.sections.set('#visor', viewer);
  h.context.viewer = viewer;
  h.run('observarThumbs(viewer)');
  assert.equal(h.observers[0].targets.size, 1);
  const waiting = defer();
  h.api.detalle = () => waiting.promise;
  const pending = h.run('abrirVisor(5)');
  h.run('cerrarVisor()');
  assert.equal(h.observers[0].targets.size, 0);
  waiting.resolve({ok: true});
  await pending;
  assert.equal(h.run('S.visorId'), null);
  assert.equal(viewer.innerHTML, '');
});

test('video viewer offers integrated VLC for non-web containers', async () => {
  const h = harness();
  const viewer = root();
  viewer.classList = {add() {}, remove() {}};
  h.sections.set('#visor', viewer);
  h.api.detalle = () => ({ok:true, item:{id:5, video:true, nombre:'clip.avi', ruta:'clip.avi'},
    reproducible:false, caras:[], similar:[], quality:{}});
  h.run('cablegarVideo = () => {}');
  await h.run('abrirVisor(5)');
  assert.match(viewer.innerHTML, /class="vp"/);
  assert.match(viewer.innerHTML, /class="vp-video"/);
  assert.doesNotMatch(viewer.innerHTML, /no lo decodifica el navegador/);
});

test('tag rows have a dedicated aligned grid with full-name tooltip', async () => {
  const h = harness();
  const tags = root();
  h.sections.set('#v-etiquetas', tags);
  h.api.etiquetas_lista = () => [{nombre:'Una etiqueta extremadamente larga', tipo:'auto', n:10}, {nombre:'corta', tipo:'manual', n:1}];
  await h.run('renderEtiquetas()');
  assert.match(tags.innerHTML, /panel glass tags-panel/);
  assert.match(tags.innerHTML, /title="Una etiqueta extremadamente larga"/);
});

test('paused seek refreshes image after VLC decodes new frame', async () => {
  const h = harness();
  const handlers = {};
  const mk = name => ({dataset:{}, value:'500', hidden:true, classList:{toggle(){}},
    addEventListener(ev, fn){handlers[name + ':' + ev] = fn;},
    removeAttribute(){}, setAttribute(){}, innerHTML:'', textContent:''});
  const img = mk('img'), seek = mk('seek'), vol = mk('vol'), mute = mk('mute'), error = mk('error'), t = mk('time');
  let requests = 0;
  Object.defineProperty(img, 'src', {set(v){ requests++; this.onload?.(); }});
  const vp = mk('vp');
  vp.querySelector = s => ({'.vp-video':img,'.vp-seek':seek,'.vp-t':t,'.vp-vol':vol,'[data-vp="mute"]':mute,'.vp-error':error}[s]);
  vp.querySelectorAll = () => [];
  h.context.viewer = {querySelector: () => vp};
  h.api.vlc_abrir = () => ({ok:true, frame_url:'http://127.0.0.1:123/abc'});
  h.api.vlc_estado = () => ({ok:true, state:'paused', duration_ms:5000, time_ms:1000});
  h.api.vlc_seek = () => ({ok:true});
  h.api.vlc_stop = () => ({ok:true});
  h.run('cablegarVideo(viewer, 1)');
  await new Promise(resolve => setImmediate(resolve));
  await h.flushTimers();
  assert.ok(requests > 0, 'paused video must refresh frames for seeking');
  h.run('detenerVideo()');
});

test('closing while opening serializes stop before a new open', async () => {
  const h = harness();
  const mk = () => ({dataset:{}, value:'50', classList:{toggle(){}},
    addEventListener(){}, removeAttribute(){}, setAttribute(){}});
  const makeViewer = () => {
    const nodes = {'.vp-video':mk(),'.vp-seek':mk(),'.vp-t':mk(),'.vp-vol':mk(),'[data-vp="mute"]':mk(),'.vp-error':mk()};
    const p = mk(); p.querySelector = s => nodes[s]; p.querySelectorAll = () => [];
    return {querySelector: () => p};
  };
  h.context.viewer1 = makeViewer(); h.context.viewer2 = makeViewer();
  const opening = defer(), calls = [];
  h.api.vlc_abrir = id => { calls.push(`open:${id}`); return id === 1 ? opening.promise : {ok:true, frame_url:'http://127.0.0.1/x'}; };
  h.api.vlc_stop = () => { calls.push('stop'); return {ok:true}; };
  h.api.vlc_estado = () => ({ok:true,state:'idle',time_ms:0,duration_ms:0});
  h.run('cablegarVideo(viewer1, 1)');
  await new Promise(resolve => setImmediate(resolve));
  h.run('detenerVideo(); cablegarVideo(viewer2, 2)');
  opening.resolve({ok:true,frame_url:'http://127.0.0.1/old'});
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(calls, ['open:1', 'stop', 'open:2']);
  h.run('detenerVideo()');
});

test('audio settings retry after failed bridge response and are confirmed by status', async () => {
  const h = harness();
  const mk = () => ({dataset:{}, value:'80', hidden:true, classList:{toggle(){}},
    addEventListener(){}, removeAttribute(){}, setAttribute(){}});
  const nodes = {'.vp-video':mk(),'.vp-seek':mk(),'.vp-t':mk(),'.vp-vol':mk(),'[data-vp="mute"]':mk(),'.vp-error':mk()};
  const p = mk(); p.querySelector = s => nodes[s]; p.querySelectorAll = () => [];
  h.context.viewer = {querySelector: () => p};
  let volumeCalls = 0, muteCalls = 0, observed = false;
  h.api.vlc_abrir = () => ({ok:true,frame_url:'http://127.0.0.1/x'});
  h.api.vlc_estado = () => ({ok:true,state:'playing',duration_ms:5000,time_ms:0,volume:observed?80:-1,muted:observed?false:null});
  h.api.vlc_volumen = () => { volumeCalls++; return {ok:volumeCalls>1}; };
  h.api.vlc_silencio = () => { muteCalls++; return {ok:muteCalls>1}; };
  h.api.vlc_stop = () => ({ok:true});
  h.run('cablegarVideo(viewer, 1)');
  await new Promise(resolve => setImmediate(resolve));
  await h.flushTimers();
  await new Promise(resolve => setImmediate(resolve));
  await h.flushTimers();
  await new Promise(resolve => setImmediate(resolve));
  assert.ok(volumeCalls >= 2 && muteCalls >= 2, `attempts ${volumeCalls}/${muteCalls}`);
  observed = true;
  await h.flushTimers();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(h.run('sesionVideo.ajustes'), true);
  h.run('detenerVideo()');
});

test('mute requested during audio reconciliation supersedes stale unmute', async () => {
  const h = harness();
  const mk = () => ({dataset:{}, value:'80', hidden:true, classList:{toggle(){}},
    addEventListener(){}, removeAttribute(){}, setAttribute(){}});
  const nodes = {'.vp-video':mk(),'.vp-seek':mk(),'.vp-t':mk(),'.vp-vol':mk(),'[data-vp="mute"]':mk(),'.vp-error':mk()};
  const p = mk(); p.querySelector = s => nodes[s]; p.querySelectorAll = () => [];
  h.context.viewer = {querySelector: () => p};
  const volumePending = defer(), calls = [];
  h.api.vlc_abrir = () => ({ok:true,frame_url:'http://127.0.0.1/x'});
  h.api.vlc_estado = () => ({ok:true,state:'playing',duration_ms:5000,time_ms:0,volume:-1,muted:null});
  h.api.vlc_volumen = () => { calls.push('volume'); return volumePending.promise; };
  h.api.vlc_silencio = v => { calls.push(`mute:${v}`); return {ok:true}; };
  h.api.vlc_stop = () => ({ok:true});
  h.run('cablegarVideo(viewer, 1)');
  await new Promise(resolve => setImmediate(resolve));
  p._vlcMute();
  volumePending.resolve({ok:true});
  await new Promise(resolve => setImmediate(resolve));
  assert.ok(!calls.includes('mute:false'), calls.join(','));
  assert.equal(calls.at(-1), 'mute:true');
  h.run('detenerVideo()');
});

test('unconfirmed audio settings are reported rather than silently claimed', async () => {
  const h = harness();
  const mk = () => ({dataset:{}, value:'80', hidden:true, classList:{toggle(){}},
    addEventListener(){}, removeAttribute(){}, setAttribute(){}});
  const nodes = {'.vp-video':mk(),'.vp-seek':mk(),'.vp-t':mk(),'.vp-vol':mk(),'[data-vp="mute"]':mk(),'.vp-error':mk()};
  const p = mk(); p.querySelector = s => nodes[s]; p.querySelectorAll = () => [];
  h.context.viewer = {querySelector: () => p};
  h.api.vlc_abrir = () => ({ok:true,frame_url:'http://127.0.0.1/x'});
  h.api.vlc_estado = () => ({ok:true,state:'playing',duration_ms:5000,time_ms:0,volume:-1,muted:null});
  h.api.vlc_volumen = h.api.vlc_silencio = () => ({ok:false,mensaje:'No disponible'});
  h.api.vlc_stop = () => ({ok:true});
  h.run('cablegarVideo(viewer, 1)');
  await new Promise(resolve => setImmediate(resolve));
  for (let i=0;i<5;i++) { await h.flushTimers(); await new Promise(resolve => setImmediate(resolve)); }
  assert.equal(nodes['.vp-error'].hidden, false);
  assert.match(nodes['.vp-error'].textContent, /audio|volumen|silencio/i);
  h.run('detenerVideo()');
});

/* ---- dic 2026: orden de navegación, etiquetado manual en el visor,
   botón de IA en Etiquetas, poster de vídeo y watchdog de fotogramas ---- */

test('navigation lists Galería before Indexar in markup and panels', () => {
  const html = readFileSync(join(__dirname, '../src/visionai/gui_web/web/index.html'), 'utf8');
  const g = html.indexOf('data-vista="galeria"'), i = html.indexOf('data-vista="indexar"');
  assert.ok(g >= 0 && i >= 0 && g < i, 'Galería debe aparecer antes que Indexar');
  assert.ok(html.indexOf('id="v-galeria"') < html.indexOf('id="v-indexar"'),
    'el panel de Galería también precede al de Indexar');
});

test('Etiquetas view offers AI tagging reusing background analysis without faces', async () => {
  const h = harness(), v = root(), calls = [];
  h.context.polls = [];
  h.sections.set('#v-etiquetas', v);
  h.api.etiquetas_lista = () => [{nombre: 'gato', tipo: 'manual', n: 3}];
  h.run('arrancarPoll = () => { polls.push(1); }; toast = () => {};');
  await h.run('renderEtiquetas()');
  assert.match(v.innerHTML, /data-accion="ia-etiquetar"/);
  h.api.analizar_biblioteca = (...a) => { calls.push(a); return {ok: true}; };
  h.context.btn = {dataset: {accion: 'ia-etiquetar'}};
  await h.run('manejarAccion(btn)');
  assert.deepEqual(calls, [['', 'todas', false]]);
  assert.equal(h.context.polls.length, 1);
});

test('viewer removes manual tags through the shared bridge and keeps IA tags', async () => {
  const h = harness(), viewer = root(), calls = [];
  let tagsActuales = [{nombre: 'gato', tipo: 'manual'}, {nombre: 'playa', tipo: 'auto'}];
  viewer.classList = {add() {}, remove() {}}; h.sections.set('#visor', viewer);
  h.api.detalle = () => ({ok: true, item: {id: 7, nombre: 'foto.jpg', ruta: 'x',
    etiquetas: tagsActuales}, caras: [], similar: [], quality: {}});
  h.api.sugerencias_biblioteca = () => ({ok: true, vigentes: false, sugerencias: []});
  h.api.etiquetar = (ids, nombre, quitar) => {
    calls.push([Array.from(ids), nombre, !!quitar]);
    if (quitar) tagsActuales = tagsActuales.filter(t => t.nombre !== nombre);
    return {ok: true, n: 1, tag: nombre, mensaje: 'ok'};
  };
  h.run('cablegarVideo = () => {}; toast = () => {}; refrescar = async () => {}; S.items = [];');
  await h.run('abrirVisor(7)');
  assert.match(viewer.html, /data-accion="visor-tag-quitar" data-v="gato"/);
  assert.doesNotMatch(viewer.html, /data-accion="visor-tag-quitar" data-v="playa"/,
    'las etiquetas de IA no se quitan desde el visor');
  assert.match(viewer.html, /&nbsp;· IA/);
  h.context.btn = {dataset: {accion: 'visor-tag-quitar', v: 'gato'}};
  await h.run('manejarAccion(btn)');
  assert.deepEqual(calls, [[[7], 'gato', true]]);
  assert.doesNotMatch(viewer.html, /visor-tag-quitar/,
    'el visor se re-renderiza sin la etiqueta quitada');
});

test('viewer add-tag dialog persists through the bridge and syncs the gallery card', async () => {
  const h = harness(), viewer = root(), calls = [];
  viewer.classList = {add() {}, remove() {}}; h.sections.set('#visor', viewer);
  h.api.detalle = () => ({ok: true, item: {id: 7, nombre: 'foto.jpg', ruta: 'x', etiquetas: []},
    caras: [], similar: [], quality: {}});
  h.api.sugerencias_biblioteca = () => ({ok: true, vigentes: false, sugerencias: []});
  h.api.etiquetar = (ids, nombre, quitar) => {
    calls.push([Array.from(ids), nombre, !!quitar]);
    return {ok: true, n: 1, tag: nombre, mensaje: 'añadida'};
  };
  h.sections.set('#scrim', {innerHTML: '', classList: {add() {}, remove() {}}});
  h.sections.set('#dlgInput', {value: 'perro', focus() {}, select() {}, addEventListener() {}});
  h.sections.set('#dlgOk', {});
  h.sections.set('#dlgCancel', {});
  h.run('cablegarVideo = () => {}; toast = () => {}; refrescar = async () => {}; ' +
    'S.items = [{id: 7, nombre: "foto.jpg", etiquetas: []}];');
  await h.run('abrirVisor(7)');
  assert.match(viewer.html, /data-accion="visor-tag-add"/);
  h.context.btn = {dataset: {accion: 'visor-tag-add'}};
  const pending = h.run('manejarAccion(btn)');
  await new Promise(r => setImmediate(r));
  h.sections.get('#dlgOk').onclick();
  await pending;
  assert.deepEqual(calls, [[[7], 'perro', false]]);
  assert.deepEqual(JSON.parse(JSON.stringify(h.run('S.items[0].etiquetas'))),
    [{nombre: 'perro', tipo: 'manual'}]);
});

test('video viewer shows the poster frame while VLC waits for play', async () => {
  const h = harness(), viewer = root();
  viewer.classList = {add() {}, remove() {}}; h.sections.set('#visor', viewer);
  h.api.detalle = () => ({ok: true, item: {id: 5, video: true, nombre: 'clip.mp4', ruta: 'clip.mp4'},
    grande: 'data:image/jpeg;base64,POSTER', caras: [], similar: [], quality: {}});
  h.api.sugerencias_biblioteca = () => ({ok: true, vigentes: false, sugerencias: []});
  h.run('cablegarVideo = () => {};');
  await h.run('abrirVisor(5)');
  assert.match(viewer.innerHTML, /class="vp-video" alt="Fotograma del vídeo" src="data:image\/jpeg/);
});

test('play that yields no frame within 10 s surfaces the failure notice', async () => {
  const h = harness();
  const mk = () => ({dataset: {}, value: '50', hidden: true, classList: {toggle() {}},
    addEventListener() {}, removeAttribute() {}, setAttribute() {}, innerHTML: '', textContent: ''});
  const img = mk(), error = mk();
  const nodes = {'.vp-video': img, '.vp-seek': mk(), '.vp-t': mk(), '.vp-vol': mk(),
    '[data-vp="mute"]': mk(), '.vp-error': error};
  const p = mk(); p.querySelector = s => nodes[s]; p.querySelectorAll = () => [];
  h.context.viewer = {querySelector: () => p};
  h.api.vlc_abrir = () => ({ok: true, frame_url: 'http://127.0.0.1/x'});
  let state = 'idle';
  h.api.vlc_estado = () => ({ok: true, state, duration_ms: 0, time_ms: 0,
    volume: 50, muted: false});
  h.api.vlc_play = () => { state = 'playing'; return {ok: true}; };
  h.api.vlc_stop = () => { state = 'stopped'; return {ok: true}; };
  h.run('S.volumen = 0.5; S.muteado = false;');
  h.run('cablegarVideo(viewer, 1)');
  await new Promise(r => setImmediate(r));
  p._vlcToggle();
  await new Promise(r => setImmediate(r));
  h.run('sesionVideo.inicio = Date.now() - 11000');
  await h.flushTimers();
  assert.equal(error.hidden, false);
  assert.match(error.textContent, /no pudo mostrar fotogramas/);
  h.run('detenerVideo()');
});


/* ---- Fase 5 (dic 2026): persona desde el visor ---- */

test('visor: los rostros asignados ofrecen el botón de persona; rechazados y sin asignar no', async () => {
  const h = harness(), viewer = root();
  viewer.classList = {add() {}, remove() {}}; h.sections.set('#visor', viewer);
  h.api.detalle = () => ({ok: true, item: {id: 7, nombre: 'foto.jpg', ruta: 'x', etiquetas: []},
    caras: [
      {link_id: 1, bbox: [], state: 'accepted', persona_id: 3, persona: 'Ana', time_ms: -1},
      {link_id: 2, bbox: [], state: 'rejected', persona_id: 4, persona: 'Leo', time_ms: -1},
      {link_id: 3, bbox: [], state: 'auto', persona_id: null, persona: null, time_ms: -1},
    ], similar: [], quality: {}});
  h.api.sugerencias_biblioteca = () => ({ok: true, vigentes: false, sugerencias: []});
  h.run('cablegarVideo = () => {}; cablegarVideoNativo = () => {}; toast = () => {}; ' +
    'refrescar = async () => {}; S.items = [];');
  await h.run('abrirVisor(7)');
  assert.match(viewer.html, /data-accion="visor-persona" data-id="3" data-v="Ana"/);
  assert.doesNotMatch(viewer.html, /data-id="4"/, 'los rostros rechazados no navegan');
  assert.match(viewer.html, /Leo · rechazado/);
  assert.match(viewer.html, /sin asignar/);
});

test('visor: en vídeos conviven el salto al fotograma y el botón de persona', async () => {
  const h = harness(), viewer = root();
  viewer.classList = {add() {}, remove() {}}; h.sections.set('#visor', viewer);
  h.api.detalle = () => ({ok: true, item: {id: 5, video: true, nombre: 'clip.mp4', ruta: 'clip.mp4', etiquetas: []},
    caras: [{link_id: 1, bbox: [], state: 'accepted', persona_id: 3, persona: 'Ana', time_ms: 4200}],
    grande: 'data:image/jpeg;base64,POSTER', similar: [], quality: {}});
  h.api.sugerencias_biblioteca = () => ({ok: true, vigentes: false, sugerencias: []});
  h.run('cablegarVideo = () => {}; cablegarVideoNativo = () => {}; toast = () => {}; ' +
    'refrescar = async () => {}; S.items = [];');
  await h.run('abrirVisor(5)');
  assert.match(viewer.html, /data-accion="cara-ir" data-t="4200"/);
  assert.match(viewer.html, /data-accion="visor-persona" data-id="3" data-v="Ana"/);
});

test('visor-persona cierra el visor y navega a la galería filtrada por la persona', async () => {
  const h = harness();
  h.sections.set('#v-inicio', root());
  h.sections.set('#v-galeria', root());
  h.run('S.vista = "inicio"; renderVista = async () => {}; cerrarVisor = () => {};');
  h.context.btn = {dataset: {accion: 'visor-persona', id: '3', v: 'Ana'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.vista'), 'galeria');
  assert.equal(h.run('S.filtros.persona_id'), 3);
  assert.equal(h.run('S.ctxNombre'), 'Persona: Ana');
});
