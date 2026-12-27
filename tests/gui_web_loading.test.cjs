const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { createContext, runInContext } = require('node:vm');
const { leerAppBundle } = require('./_gui_web_bundle.cjs');
const source = leerAppBundle();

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

/* Fabriques del reproductor nativo (<video>) para el harness VM (Fase 11):
   sin VLC ya no hay puentes JPEG ni estado de reproductor externo; el visor
   cablea un elemento <video> real y el backend decide la fuente. */
function mkEl(extra = {}) {
  return Object.assign({
    dataset: {}, value: '0', hidden: true, textContent: '', innerHTML: '', style: {},
    classList: {toggle() {}, add() {}, remove() {}},
    _ev: {},
    addEventListener(ev, fn) { (this._ev[ev] = this._ev[ev] || []).push(fn); },
    fire(ev, arg) { (this._ev[ev] || []).forEach(fn => fn(arg || {})); },
    setAttribute() {}, removeAttribute() {}, getAttribute() { return null; },
    querySelectorAll: () => [],
  }, extra);
}
function mkVideo() {
  const evs = {};
  const v = {
    src: '', currentSrc: '', duration: 0, currentTime: 0, paused: true, ended: false,
    videoWidth: 1920, videoHeight: 1080,
    volume: 1, muted: false, error: null, plays: 0, loads: 0, playReject: null,
    getAttribute(a) { return a === 'src' && v.src ? v.src : null; },
    setAttribute() {}, removeAttribute() {},
    addEventListener(ev, fn) { (evs[ev] = evs[ev] || []).push(fn); },
    fire(ev, arg) { (evs[ev] || []).forEach(fn => fn(arg || {})); },
    load() { v.loads++; },
    play() { v.plays++; v.paused = false; return v.playReject ? Promise.reject(v.playReject) : Promise.resolve(); },
    pause() { v.paused = true; return Promise.resolve(); },
  };
  return v;
}
function mkVp(video) {
  const nodes = {
    'video': video, '.vp-seek': mkEl(), '.vp-t': mkEl(), '.vp-vol': mkEl(),
    '[data-vp="mute"]': mkEl(), '.vp-error': mkEl(), '.vp-prep': mkEl(),
    '.vp-prep-t': mkEl(), '.vp-prep-bar i': mkEl(),
  };
  const vp = mkEl();
  vp.querySelector = s => nodes[s] || null;
  vp._nodes = nodes;
  return vp;
}

function item(id) { return {id, nombre: `foto-${id}`, etiquetas: []}; }

test('duplicate keep updates in-place and reevaluate actions register replacement thumbnails', async t => {
  await t.test('dups-miembro-conservar', async () => {
    const h = harness();
    let conservados = null;
    const quitados = [];
    h.run('S.vista = "duplicados"; toast = () => {}; refrescar = async () => {}; renderRight = () => {}');
    h.context.actualizarDupsTrasQuitarEnSitio = set => quitados.push(...set);
    h.api.dups_conservar = ids => { conservados = Array.from(ids); return {ok:true,mensaje:'ok'}; };
    h.context.btn = {dataset:{accion:'dups-miembro-conservar',id:'7'}};
    await h.run('manejarAccion(btn)');
    assert.deepEqual(conservados, [7]);
    assert.deepEqual(quitados, [7]);
  });
  for (const action of ['dups-reevaluar', 'dups-reevaluar-todas']) {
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
  await h.run('renderIndexar(); toast = () => {}; arrancarPoll = () => { S.tareaActiva = true; }');
  assert.match(index.html, /data-accion="analizar-biblioteca"/);
  assert.match(index.html, /ya (?:están )?catalogados/i);
  h.api.analizar_biblioteca = (...args) => { calls.push(args); return {ok:true}; };
  h.context.btn = {dataset:{accion:'analizar-biblioteca'}};
  await h.run('manejarAccion(btn)');
  assert.deepEqual(calls, [['','todas',true]]);
  assert.equal(h.run('S.tareaActiva'), true);
});

test('viewer does not waste RPC calling sugerencias_biblioteca and focuses close button (F02/U01)', async () => {
  const h = harness(), viewer = root();
  let focused = false;
  const closeBtn = {focus() { focused = true; }};
  viewer.classList = {add(){}, remove(){}, contains(){ return false; }};
  viewer.querySelector = sel => sel === '.visor-x' ? closeBtn : null;
  h.sections.set('#visor', viewer);
  let sugCalls = 0;
  h.api.detalle = id => ({ok:true,item:{id,nombre:'foto.jpg',ruta:'foto.jpg',tematica:'Viajes'},caras:[],similar:[],quality:{}});
  h.api.sugerencias_biblioteca = () => { sugCalls++; return {ok:true,vigentes:true,sugerencias:[]}; };
  h.run('cablegarVideo = () => {}; toast = () => {}; refrescar = async () => {}');
  await h.run('abrirVisor(5)');
  assert.equal(sugCalls, 0, 'el visor ya no llama a sugerencias_biblioteca');
  assert.match(viewer.html, /Viajes/);
  assert.match(viewer.html, /data-accion="visor-mejorar"/);
  assert.equal(focused, true, 'abrirVisor mueve el foco al botón cerrar del visor');
});

test('destructive dlgConfirm focuses Cancel by default (U01)', async () => {
  const h = harness();
  let okFocused = false, cancelFocused = false;
  h.sections.set('#scrim', {innerHTML: '', classList: {add() {}, remove() {}}});
  h.sections.set('#dlgOk', {focus() { okFocused = true; }});
  h.sections.set('#dlgCancel', {focus() { cancelFocused = true; }});
  const p = h.run('dlgConfirm({titulo: "Vaciar", texto: "Irreversible", peligro: true})');
  assert.equal(cancelFocused, true, 'confirmación destructiva enfoca Cancelar');
  assert.equal(okFocused, false, 'confirmación destructiva NO enfoca el botón peligroso');
  h.sections.get('#dlgCancel').onclick();
  assert.equal(await p, false);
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
  h.sections.set('#v-ajustes', root());
  h.run('renderAjustes = () => {}; renderRight = () => {}');
  h.context.area = h.sections.get('#v-galeria');
  h.run('observarThumbs(area)');
  const pending = defer(), calls = [];
  h.api.miniaturas = ids => { calls.push(...ids); return pending.promise; };
  h.observers[0].enter([previous]);
  const active = h.flushTimers();
  h.observers[0].enter([queued]);
  await h.run('go("ajustes")');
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
  h.sections.set('#v-ajustes', root());
  h.sections.set('.dups-mas', sentinel);
  h.sections.set('#dupsLista', list);
  dups.querySelector = sel => h.sections.get(sel);
  h.run('pintaGrupoDup = g => String(g.grupo); renderAjustes = () => {}; renderRight = () => {}');
  h.api.duplicados = () => ({grupos: Array.from({length: 81}, (_, i) => ({grupo: i, miembros: []}))});
  h.api.dups_excepciones = () => ({excepciones: []});
  await h.run('go("duplicados")');
  assert.match(dups.html, /41 grupos restantes/);
  assert.equal(h.observers[1].targets.has(sentinel), true);
  await h.run('go("ajustes")');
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
  h.sections.set('#v-ajustes', root()); h.sections.set('#v-galeria', root());
  h.api.listar = () => ({items:[],total:0});
  h.api.estado = () => waiting.promise;
  h.api.facetas = () => ({categorias:[], etiquetas:[]}); h.api.etiquetas_sugeridas = () => ({});
  h.run('wireEventos = () => {}; instalarBordes = () => {}; aplicarTema = () => {}; aplicarModo = () => {}; pintaNav = () => {}; pintarTituloBarra = () => {}; renderAjustes = () => {}; renderRight = () => {}');
  const boot = h.run('boot()');
  await h.run('go("ajustes")');
  waiting.resolve({ajustes:{tema:'aurora',modo:'oscuro'}});
  await boot;
  assert.equal(h.run('S.vista'), 'ajustes');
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

test('video viewer renders the native <video> for any video, with prep overlay', async () => {
  const h = harness();
  const viewer = root();
  viewer.classList = {add() {}, remove() {}};
  h.sections.set('#visor', viewer);
  h.api.detalle = () => ({ok:true, item:{id:5, video:true, nombre:'clip.avi', ruta:'clip.avi'},
    reproducible:false, caras:[], similar:[], quality:{}});
  h.run('cablegarVideo = () => {}');
  await h.run('abrirVisor(5)');
  assert.match(viewer.innerHTML, /class="vp"/);
  assert.match(viewer.innerHTML, /<video class="vp-video"/);
  assert.match(viewer.innerHTML, /class="vp-prep"/);
  assert.doesNotMatch(viewer.innerHTML, /no lo decodifica el navegador/);
});

test('native player: seek change sets currentTime and timeupdate refreshes the label', async () => {
  const h = harness();
  const video = mkVideo();
  const vp = mkVp(video);
  h.context.viewer = {querySelector: () => vp};
  h.api.video_src = () => ({ok: true, src: 'http://127.0.0.1:1/v/1', modo: 'nativo'});
  h.run('S.volumen = 0.5; S.muteado = false;');
  h.run('cablegarVideo(viewer, 1)');
  await new Promise(r => setImmediate(r));
  assert.equal(video.src, 'http://127.0.0.1:1/v/1');
  video.duration = 10;
  video.fire('loadedmetadata');
  const t = vp._nodes['.vp-t'];
  assert.match(t.textContent, /0:00 \/ 0:10/);
  const seek = vp._nodes['.vp-seek'];
  seek.value = '500';
  seek.fire('change');
  assert.equal(video.currentTime, 5, 'el seek fija currentTime en segundos');
  video.currentTime = 5;
  video.fire('timeupdate');
  assert.match(t.textContent, /0:05 \/ 0:10/);
  assert.equal(seek.value, '500', 'timeupdate refresca la barra de progreso');
  h.run('detenerVideo()');
});

test('native player: stale async responses never touch a closed or newer session', async () => {
  const h = harness();
  const v1 = mkVideo(), vp1 = mkVp(v1);
  const v2 = mkVideo(), vp2 = mkVp(v2);
  h.context.viewer1 = {querySelector: () => vp1};
  h.context.viewer2 = {querySelector: () => vp2};
  const oldSrc = defer();
  let n = 0;
  h.api.video_src = () => (++n === 1 ? oldSrc.promise : {ok: true, src: 'http://127.0.0.1/new'});
  h.run('cablegarVideo(viewer1, 1)');
  await new Promise(r => setImmediate(r));
  h.run('detenerVideo(); cablegarVideo(viewer2, 2)');
  await new Promise(r => setImmediate(r));
  assert.equal(v2.src, 'http://127.0.0.1/new', 'la sesión nueva recibe su fuente');
  oldSrc.resolve({ok: true, src: 'http://127.0.0.1/old'});
  await new Promise(r => setImmediate(r));
  assert.equal(v1.src, '', 'la sesión cerrada no conserva fuente tardía');
  assert.equal(v2.src, 'http://127.0.0.1/new', 'la sesión viva no se sobrescribe');
  h.run('detenerVideo()');
});

test('native player: volume and mute apply to the element directly, without any bridge', async () => {
  const h = harness();
  const video = mkVideo();
  const vp = mkVp(video);
  h.context.viewer = {querySelector: () => vp};
  h.api.video_src = () => ({ok: true, src: 'http://127.0.0.1/v/1'});
  h.run('S.volumen = 0.5; S.muteado = false;');
  h.run('cablegarVideo(viewer, 1)');
  await new Promise(r => setImmediate(r));
  assert.equal(video.volume, 0.5);
  assert.equal(video.muted, false);
  const vol = vp._nodes['.vp-vol'];
  vol.value = '80';
  vol.fire('input');
  assert.equal(video.volume, 0.8);
  assert.equal(h.run('S.volumen'), 0.8, 'el volumen se persiste en la sesión');
  vp._nativoMute();
  assert.equal(video.muted, true);
  assert.equal(h.run('S.muteado'), true);
  vol.value = '60';
  vol.fire('input');
  assert.equal(video.muted, false, 'subir el volumen quita el silencio');
  assert.equal(h.run('S.muteado'), false);
  h.run('detenerVideo()');
});

test('native player: the mute button toggles the element and its icon state', async () => {
  const h = harness();
  const video = mkVideo();
  const vp = mkVp(video);
  h.context.viewer = {querySelector: () => vp};
  h.api.video_src = () => ({ok: true, src: 'http://127.0.0.1/v/1'});
  h.run('S.volumen = 0.8; S.muteado = false;');
  h.run('cablegarVideo(viewer, 1)');
  await new Promise(r => setImmediate(r));
  const mute = vp._nodes['[data-vp="mute"]'];
  mute.dataset.vp = 'mute';
  vp.fire('click', {target: {closest: () => mute}, stopPropagation() {}});
  assert.equal(video.muted, true);
  assert.equal(h.run('S.muteado'), true);
  assert.match(mute.innerHTML, /volx/, 'el icono refleja el silencio');
  vp.fire('click', {target: {closest: () => mute}, stopPropagation() {}});
  assert.equal(video.muted, false);
  assert.match(mute.innerHTML, /vol\b|vol"/, 'el icono vuelve al volumen');
  h.run('detenerVideo()');
});

/* ---- dic 2026: orden de navegación, etiquetado manual en el visor,
   botón de IA en Etiquetas y poster del <video> nativo ---- */

test('navigation lists Galería first and integrates Indexar into Ajustes', () => {
  const html = readFileSync(join(__dirname, '../src/visionai/gui_web/web/index.html'), 'utf8');
  const g = html.indexOf('data-vista="galeria"'), a = html.indexOf('data-vista="ajustes"');
  assert.ok(g >= 0 && a >= 0 && g < a, 'Galería debe aparecer antes que Ajustes');
  assert.doesNotMatch(html, /data-vista="indexar"/, 'Indexar se integró en Ajustes');
  assert.ok(html.indexOf('id="v-galeria"') < html.indexOf('id="v-ajustes"'),
    'el panel de Galería precede al de Ajustes');
});

test('video viewer shows the poster frame on the <video> element', async () => {
  const h = harness(), viewer = root();
  viewer.classList = {add() {}, remove() {}}; h.sections.set('#visor', viewer);
  h.api.detalle = () => ({ok: true, item: {id: 5, video: true, nombre: 'clip.mp4', ruta: 'clip.mp4'},
    grande: 'data:image/jpeg;base64,POSTER', caras: [], similar: [], quality: {}});
  h.api.sugerencias_biblioteca = () => ({ok: true, vigentes: false, sugerencias: []});
  h.run('cablegarVideo = () => {};');
  await h.run('abrirVisor(5)');
  assert.match(viewer.innerHTML, /<video class="vp-video" poster="data:image\/jpeg/);
});

test('native player: a decode failure transcodes once, forces the cache and resumes position+intent', async () => {
  const h = harness();
  const video = mkVideo();
  const vp = mkVp(video);
  h.context.viewer = {querySelector: () => vp};
  const calls = [];
  let srcCalls = 0;
  h.api.video_src = (id, forzar) => {
    srcCalls++;
    calls.push(['src', !!forzar]);
    if (srcCalls === 1) return {ok: true, src: 'http://127.0.0.1/v/1'};
    return {ok: true, src: 'http://127.0.0.1/v/1/c', modo: 'transcodificado'};
  };
  h.api.video_preparar = () => { calls.push(['preparar']); return {ok: true, estado: 'trabajando'}; };
  let polls = 0;
  h.api.video_estado_transcod = () => {
    polls++;
    return polls < 3 ? {ok: true, estado: 'trabajando', progreso: polls * 30}
                     : {ok: true, estado: 'listo', progreso: 100};
  };
  h.run('S.volumen = 0.8; S.muteado = false;');
  h.run('cablegarVideo(viewer, 1)');
  await new Promise(r => setImmediate(r));
  assert.equal(video.src, 'http://127.0.0.1/v/1', 'primero se intenta el original');
  // fallo de decodificador (código 3) con el vídeo reproduciéndose a los 4 s
  video.currentTime = 4; video.paused = false;
  video.error = {code: 3};
  video.fire('error');
  await new Promise(r => setImmediate(r));
  assert.equal(calls[1][0], 'preparar', 'el fallo de códec arranca la conversión');
  assert.equal(vp._nodes['.vp-prep'].hidden, false, 'se muestra el progreso de preparación');
  for (let i = 0; i < 5; i++) { await h.flushTimers(); await new Promise(r => setImmediate(r)); }
  assert.equal(video.src, 'http://127.0.0.1/v/1/c', 'reproduce la versión transcodificada');
  assert.ok(calls.some(c => c[0] === 'src' && c[1] === true),
    'tras un fallo nativo se fuerza la caché (forzar_cache)');
  assert.equal(vp._nodes['.vp-prep'].hidden, true);
  // metadata lista: se reanuda en la posición donde falló y con la intención de play
  video.duration = 10;
  video.fire('loadedmetadata');
  assert.equal(video.currentTime, 4, 'reanuda la posición conservada');
  assert.ok(video.plays >= 1, 'la intención de reproducción se honra');
  h.run('detenerVideo()');
});

test('native player: a network error is reported honestly, never "fixed" by transcoding', async () => {
  const h = harness();
  const video = mkVideo();
  const vp = mkVp(video);
  h.context.viewer = {querySelector: () => vp};
  let prepararCalls = 0;
  h.api.video_src = () => ({ok: true, src: 'http://127.0.0.1/v/1'});
  h.api.video_preparar = () => { prepararCalls++; return {ok: true, estado: 'trabajando'}; };
  h.run('cablegarVideo(viewer, 1)');
  await new Promise(r => setImmediate(r));
  video.error = {code: 2};
  video.fire('error');
  await new Promise(r => setImmediate(r));
  assert.equal(prepararCalls, 0, 'un error de red no se transcodifica: el mismo servidor serviría la caché');
  const err = vp._nodes['.vp-error'];
  assert.equal(err.hidden, false);
  assert.match(err.textContent, /conexión local/i);
  h.run('detenerVideo()');
});

test('native player: transcode polling is bounded and never loops forever', async () => {
  const h = harness();
  const video = mkVideo();
  const vp = mkVp(video);
  h.context.viewer = {querySelector: () => vp};
  h.api.video_src = () => ({ok: true, src: 'http://127.0.0.1/v/1'});
  h.api.video_preparar = () => ({ok: true, estado: 'trabajando'});
  h.api.video_estado_transcod = () => ({ok: true, estado: 'trabajando', progreso: 10});
  h.run('cablegarVideo(viewer, 1)');
  await new Promise(r => setImmediate(r));
  video.error = {code: 4};
  video.fire('error');
  await new Promise(r => setImmediate(r));
  for (let i = 0; i < 760; i++) { await h.flushTimers(); await new Promise(r => setImmediate(r)); }
  const err = vp._nodes['.vp-error'];
  assert.equal(err.hidden, false);
  assert.match(err.textContent, /demasiado|tardando/i, 'el sondeo tiene techo y reporta en vez de girar para siempre');
  h.run('detenerVideo()');
});

/* ---- dic 2026: intento nativo primero (HEVC). El backend sirve el original
   en modo «probar_nativo» porque el decodificador HEVC depende de la máquina
   (canPlayType no lo anuncia). Si el navegador falla decodificando (error
   3/4), la conversión existente toma el relevo sin falso error ni bucles. ---- */

test('native player: a probar_nativo source plays as-is; a mid-playback decode failure transcodes once, serves the cache and resumes', async () => {
  const h = harness();
  const video = mkVideo();
  const vp = mkVp(video);
  h.context.viewer = {querySelector: () => vp};
  const calls = [];
  let srcCalls = 0;
  h.api.video_src = (id, forzar) => {
    srcCalls++;
    calls.push(['src', !!forzar]);
    if (srcCalls === 1) return {ok: true, src: 'http://127.0.0.1/v/1', modo: 'probar_nativo'};
    return {ok: true, src: 'http://127.0.0.1/v/1/c', modo: 'transcodificado'};
  };
  h.api.video_preparar = () => { calls.push(['preparar']); return {ok: true, estado: 'listo'}; };
  h.api.video_estado_transcod = () => ({ok: true, estado: 'listo', progreso: 100});
  h.run('cablegarVideo(viewer, 1)');
  await new Promise(r => setImmediate(r));
  assert.equal(video.src, 'http://127.0.0.1/v/1', 'el intento nativo usa el original, sin transcodificar de entrada');
  assert.equal(vp._nodes['.vp-prep'].hidden, true, 'ningún overlay de preparación antes de un fallo real');
  // el navegador falla decodificando a mitad de la reproducción (p. ej. audio/códec):
  // posición e intención se conservan para el respaldo
  video.currentTime = 7; video.paused = false;
  video.error = {code: 4};
  video.fire('error');
  await new Promise(r => setImmediate(r));
  assert.equal(calls[1][0], 'preparar', 'el fallo de decodificación arranca la conversión');
  for (let i = 0; i < 5; i++) { await h.flushTimers(); await new Promise(r => setImmediate(r)); }
  assert.equal(video.src, 'http://127.0.0.1/v/1/c', 'el respaldo sirve la caché transcodificada');
  assert.ok(calls.some(c => c[0] === 'src' && c[1] === true),
    'tras un fallo nativo se fuerza la caché (forzar_cache)');
  assert.equal(vp._nodes['.vp-prep'].hidden, true);
  const err = vp._nodes['.vp-error'];
  assert.equal(err.hidden, true, 'no se muestra ningún falso error mientras el respaldo trabaja');
  // metadata lista: se reanuda en la posición donde falló y con la intención de play
  video.duration = 20;
  video.fire('loadedmetadata');
  assert.equal(video.currentTime, 7, 'reanuda la posición conservada');
  assert.ok(video.plays >= 1, 'la intención de reproducción se honra');
  h.run('detenerVideo()');
});

test('native player: a simulated incapable browser without ffmpeg dispatches the real error once, without looping', async () => {
  const h = harness();
  const video = mkVideo();
  const vp = mkVp(video);
  h.context.viewer = {querySelector: () => vp};
  let srcCalls = 0, prepararCalls = 0;
  h.api.video_src = () => {
    srcCalls++;
    return {ok: true, src: 'http://127.0.0.1/v/1', modo: 'probar_nativo'};
  };
  h.api.video_preparar = () => {
    prepararCalls++;
    return {ok: true, estado: 'error',
            mensaje: 'No se encontró ffmpeg en este equipo: no se puede convertir el vídeo.'};
  };
  h.run('cablegarVideo(viewer, 1)');
  await new Promise(r => setImmediate(r));
  // el navegador (máquina sin decodificador HEVC) vota con su error
  video.error = {code: 3};
  video.fire('error');
  await new Promise(r => setImmediate(r));
  for (let i = 0; i < 5; i++) { await h.flushTimers(); await new Promise(r => setImmediate(r)); }
  const err = vp._nodes['.vp-error'];
  assert.equal(err.hidden, false, 'el fallo real se despacha (no un fallo silencioso)');
  assert.match(err.textContent, /ffmpeg/, 'el mensaje es el del backend (conversión imposible), no uno inventado');
  assert.doesNotMatch(err.textContent, /no decodifica el navegador/,
    'no se anuncia de antemano que el navegador no puede decodificar');
  assert.equal(prepararCalls, 1, 'un intento de preparación, un error honesto: sin bucles');
  assert.equal(srcCalls, 1, 'sin caché ni ffmpeg no se re-pide la fuente en bucle');
  h.run('detenerVideo()');
});

test('native player: navigating away during a native attempt discards the stale transcode session', async () => {
  const h = harness();
  const v1 = mkVideo(), vp1 = mkVp(v1);
  const v2 = mkVideo(), vp2 = mkVp(v2);
  h.context.viewer1 = {querySelector: () => vp1};
  h.context.viewer2 = {querySelector: () => vp2};
  let src1Calls = 0;
  h.api.video_src = (id) => {
    if (id === 1) {
      src1Calls++;
      return {ok: true, src: 'http://127.0.0.1/v/1', modo: 'probar_nativo'};
    }
    return {ok: true, src: 'http://127.0.0.1/v/2'};
  };
  h.api.video_preparar = () => ({ok: true, estado: 'trabajando'});
  const poll = defer();
  h.api.video_estado_transcod = () => poll.promise;
  h.run('cablegarVideo(viewer1, 1)');
  await new Promise(r => setImmediate(r));
  v1.error = {code: 3};
  v1.fire('error');                       // intento fallido → preparación sondeando
  await new Promise(r => setImmediate(r));
  assert.equal(vp1._nodes['.vp-prep'].hidden, false, 'la preparación muestra su progreso');
  // el usuario navega a otro vídeo: la sesión muere y no hereda nada
  h.run('detenerVideo(); cablegarVideo(viewer2, 2)');
  await new Promise(r => setImmediate(r));
  assert.equal(v2.src, 'http://127.0.0.1/v/2');
  poll.resolve({ok: true, estado: 'listo', progreso: 100});  // llega tarde
  await new Promise(r => setImmediate(r));
  assert.equal(v1.src, 'http://127.0.0.1/v/1', 'la sesión cerrada no recibe la caché tardía');
  assert.equal(src1Calls, 1, 'la sesión muerta no re-pide la fuente');
  assert.equal(v2.src, 'http://127.0.0.1/v/2', 'la sesión viva no se ve afectada');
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
  h.run('cablegarVideo = () => {}; toast = () => {}; ' +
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
  h.run('cablegarVideo = () => {}; toast = () => {}; ' +
    'refrescar = async () => {}; S.items = [];');
  await h.run('abrirVisor(5)');
  assert.match(viewer.html, /data-accion="cara-ir" data-t="4200"/);
  assert.match(viewer.html, /data-accion="visor-persona" data-id="3" data-v="Ana"/);
});

test('visor-persona cierra el visor y abre la persona dentro de la pestaña Personas', async () => {
  const h = harness();
  h.sections.set('#v-galeria', root());
  h.sections.set('#v-personas', root());
  h.run('S.vista = "galeria"; renderVista = async () => {}; cerrarVisor = () => {};');
  h.context.btn = {dataset: {accion: 'visor-persona', id: '3', v: 'Ana'}};
  await h.run('manejarAccion(btn)');
  assert.equal(h.run('S.vista'), 'personas');
  assert.equal(h.run('S.pers.abierta.id'), 3);
  assert.equal(h.run('S.pers.abierta.nombre'), 'Ana');
});

/* --- Fase 4.3/4.4: reproductor HLS local (hls.js empaquetado en vendor/) --------
   El visor intenta HLS primero cuando falla el códec nativo (arranque ~1-3 s);
   sin hls.js operativo hay respaldo honesto a la transcodificación MP4. */
function mkHls(opts = {}) {
  const supported = opts.supported !== false;
  class HlsStub {
    constructor(cfg) {
      this.config = cfg;
      this.loaded = null;
      this.attached = null;
      this.destroyed = false;
      this._ev = {};
      HlsStub.instances.push(this);
    }
    static isSupported() { return supported; }
    loadSource(s) { this.loaded = s; }
    attachMedia(v) { this.attached = v; }
    on(t, f) { (this._ev[t] = this._ev[t] || []).push(f); }
    destroy() { this.destroyed = true; }
    fire(t, arg) { (this._ev[t] || []).forEach(f => f({}, arg)); }
  }
  HlsStub.Events = {ERROR: 'hlsError', MANIFEST_PARSED: 'hlsManifestParsed'};
  HlsStub.instances = [];
  return HlsStub;
}

test('HLS: un fallo de decodificador reproduce vía hls.js cuando está disponible', async () => {
  const h = harness();
  const video = mkVideo();
  const vp = mkVp(video);
  h.context.viewer = {querySelector: () => vp};
  const calls = [];
  h.api.video_src = () => { calls.push(['src']); return {ok: true, src: 'http://127.0.0.1/v/1'}; };
  h.api.video_hls_preparar = () => { calls.push(['hls-preparar']); return {ok: true, estado: 'trabajando'}; };
  let polls = 0;
  h.api.video_hls_estado = () => { polls++; return polls < 2 ? {ok: true, estado: 'trabajando'} : {ok: true, estado: 'streaming'}; };
  h.api.video_hls_url = () => { calls.push(['hls-url']); return {ok: true, src: 'http://127.0.0.1:8765/media/x/1/hls/index.m3u8'}; };
  const HlsStub = mkHls();
  h.context.window.Hls = HlsStub;
  h.run('S.volumen = 0.8; S.muteado = false;');
  h.run('cablegarVideo(viewer, 1)');
  await new Promise(r => setImmediate(r));
  assert.equal(video.src, 'http://127.0.0.1/v/1', 'el original nativo se intenta primero');
  video.error = {code: 3};
  video.fire('error');
  await new Promise(r => setImmediate(r));
  assert.ok(calls.some(c => c[0] === 'hls-preparar'), 'el fallo nativo arranca el HLS');
  for (let i = 0; i < 5; i++) { await h.flushTimers(); await new Promise(r => setImmediate(r)); }
  const inst = HlsStub.instances[HlsStub.instances.length - 1];
  assert.ok(inst, 'se instancia hls.js');
  assert.equal(inst.loaded, 'http://127.0.0.1:8765/media/x/1/hls/index.m3u8', 'la playlist local se sirve por HLS');
  assert.equal(inst.attached, video, 'el <video> del visor se adjunta al flujo');
  assert.equal(video.src, 'http://127.0.0.1/v/1', 'no se pisa la fuente nativa con la caché');
  assert.ok(!calls.some(c => c[0] === 'preparar'), 'HLS operativo: sin transcodificación MP4');
  h.run('detenerVideo()');
});

test('HLS: sin hls.js operativo hay respaldo honesto a la transcodificación MP4', async () => {
  const h = harness();
  const video = mkVideo();
  const vp = mkVp(video);
  h.context.viewer = {querySelector: () => vp};
  const calls = [];
  let srcCalls = 0;
  h.api.video_src = (id, forzar) => {
    srcCalls++;
    calls.push(['src', !!forzar]);
    return srcCalls === 1 ? {ok: true, src: 'http://127.0.0.1/v/1'}
                          : {ok: true, src: 'http://127.0.0.1/v/1/c', modo: 'transcodificado'};
  };
  h.api.video_hls_preparar = () => ({ok: true, estado: 'trabajando'});
  h.api.video_hls_estado = () => ({ok: true, estado: 'listo'});  // el backend dice que ya
  h.api.video_preparar = () => { calls.push(['preparar']); return {ok: true, estado: 'trabajando'}; };
  let polls = 0;
  h.api.video_estado_transcod = () => { polls++; return polls < 2 ? {ok: true, estado: 'trabajando'} : {ok: true, estado: 'listo'}; };
  const HlsStub = mkHls({supported: false});  // isSupported() false
  h.context.window.Hls = HlsStub;
  h.run('S.volumen = 0.8; S.muteado = false;');
  h.run('cablegarVideo(viewer, 1)');
  await new Promise(r => setImmediate(r));
  video.error = {code: 3};
  video.fire('error');
  await new Promise(r => setImmediate(r));
  for (let i = 0; i < 6; i++) { await h.flushTimers(); await new Promise(r => setImmediate(r)); }
  assert.ok(calls.some(c => c[0] === 'preparar'), 'sin hls.js se degrada a MP4');
  const inst = HlsStub.instances[HlsStub.instances.length - 1];
  assert.ok(!inst || inst.loaded === null, 'la instancia HLS no llega a servir nada');
  assert.equal(video.src, 'http://127.0.0.1/v/1/c', 'termina reproduciendo la caché transcodificada');
  h.run('detenerVideo()');
});

test('HLS: un error fatal de hls.js degrada a la transcodificación MP4', async () => {
  const h = harness();
  const video = mkVideo();
  const vp = mkVp(video);
  h.context.viewer = {querySelector: () => vp};
  const calls = [];
  let srcCalls = 0;
  h.api.video_src = (id, forzar) => {
    srcCalls++;
    return srcCalls === 1 ? {ok: true, src: 'http://127.0.0.1/v/1'}
                          : {ok: true, src: 'http://127.0.0.1/v/1/c', modo: 'transcodificado'};
  };
  h.api.video_hls_preparar = () => { calls.push(['hls-preparar']); return {ok: true, estado: 'listo'}; };
  h.api.video_hls_url = () => ({ok: true, src: 'http://127.0.0.1:8765/media/x/1/hls/index.m3u8'});
  h.api.video_preparar = () => { calls.push(['preparar']); return {ok: true, estado: 'trabajando'}; };
  h.api.video_estado_transcod = () => ({ok: true, estado: 'listo'});
  const HlsStub = mkHls();
  h.context.window.Hls = HlsStub;
  h.run('S.volumen = 0.8; S.muteado = false;');
  h.run('cablegarVideo(viewer, 1)');
  await new Promise(r => setImmediate(r));
  video.error = {code: 4};
  video.fire('error');
  await new Promise(r => setImmediate(r));
  const inst = HlsStub.instances[HlsStub.instances.length - 1];
  assert.ok(inst && inst.loaded, 'el flujo HLS se sirve');
  inst.fire(HlsStub.Events.ERROR, {fatal: true});  // playback error irrecuperable
  await new Promise(r => setImmediate(r));
  for (let i = 0; i < 4; i++) { await h.flushTimers(); await new Promise(r => setImmediate(r)); }
  assert.equal(inst.destroyed, true, 'la instancia defectuosa se libera');
  assert.ok(calls.some(c => c[0] === 'preparar'), 'el respaldo MP4 arranca tras el fallo fatal');
  assert.equal(video.src, 'http://127.0.0.1/v/1/c', 'termina en la caché transcodificada');
  h.run('detenerVideo()');
});

test('player: J/L saltan ±5 s y se limitan a [0, duración]', async () => {
  const h = harness();
  const video = mkVideo();
  const vp = mkVp(video);
  h.context.viewer = {querySelector: () => vp};
  h.api.video_src = () => ({ok: true, src: 'http://127.0.0.1/v/1'});
  h.run('S.volumen = 0.8; S.muteado = false;');
  h.run('cablegarVideo(viewer, 1)');
  await new Promise(r => setImmediate(r));
  video.duration = 12;
  video.fire('loadedmetadata');  // fija s.duracion (ms)
  assert.ok(typeof vp._nativoSaltar === 'function');
  video.currentTime = 10;
  vp._nativoSaltar(-5);
  assert.equal(video.currentTime, 5);
  video.currentTime = 2;
  vp._nativoSaltar(-5);
  assert.equal(video.currentTime, 0, 'no baja de cero');
  video.currentTime = 10;
  vp._nativoSaltar(5);
  assert.ok(Math.abs(video.currentTime - 11.75) < 1e-9, 'se frena antes del final (duración - 0.25 s)');
  h.run('detenerVideo()');
});

test('player: el selector de velocidad se aplica al reproducir el flujo HLS', async () => {
  const h = harness();
  const video = mkVideo();
  video.playbackRate = 1;
  const vel = mkEl({value: '2'});
  const vp = mkVp(video);
  vp._nodes['.vp-vel'] = vel;
  vp.querySelector = s => vp._nodes[s] || null;
  h.context.viewer = {querySelector: () => vp};
  h.api.video_src = () => ({ok: true, src: 'http://127.0.0.1/v/1'});
  h.api.video_hls_preparar = () => ({ok: true, estado: 'listo'});
  h.api.video_hls_url = () => ({ok: true, src: 'http://127.0.0.1:8765/media/x/1/hls/index.m3u8'});
  const HlsStub = mkHls();
  h.context.window.Hls = HlsStub;
  h.run('S.volumen = 0.8; S.muteado = false;');
  h.run('cablegarVideo(viewer, 1)');
  await new Promise(r => setImmediate(r));
  video.error = {code: 3};
  video.fire('error');
  await new Promise(r => setImmediate(r));
  const inst = HlsStub.instances[HlsStub.instances.length - 1];
  inst.fire(HlsStub.Events.MANIFEST_PARSED);
  assert.equal(video.playbackRate, 2, 'la velocidad elegida se aplica al arrancar el flujo');
  h.run('detenerVideo()');
});

test('player: detenerVideo cancela el backend y libera la instancia HLS', async () => {
  const h = harness();
  const video = mkVideo();
  const vp = mkVp(video);
  h.context.viewer = {querySelector: () => vp};
  const calls = [];
  h.api.video_src = () => ({ok: true, src: 'http://127.0.0.1/v/1'});
  h.api.video_hls_preparar = () => ({ok: true, estado: 'listo'});
  h.api.video_hls_url = () => ({ok: true, src: 'http://127.0.0.1:8765/media/x/1/hls/index.m3u8'});
  h.api.video_cancelar = () => { calls.push(['cancelar']); return {ok: true, cancelado: true}; };
  const HlsStub = mkHls();
  h.context.window.Hls = HlsStub;
  h.run('S.volumen = 0.8; S.muteado = false;');
  h.run('cablegarVideo(viewer, 1)');
  await new Promise(r => setImmediate(r));
  video.error = {code: 3};
  video.fire('error');
  await new Promise(r => setImmediate(r));
  const inst = HlsStub.instances[HlsStub.instances.length - 1];
  assert.ok(inst && inst.loaded, 'flujo HLS activo antes de cerrar');
  h.run('detenerVideo()');
  assert.equal(inst.destroyed, true, 'hls.js se destruye al cerrar el visor');
  assert.ok(calls.some(c => c[0] === 'cancelar'), 'se avisa al backend para matar el ffmpeg huérfano');
});
