const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { createContext, runInContext } = require('node:vm');
const { leerAppBundle } = require('./_gui_web_bundle.cjs');
const source = leerAppBundle();

// Columnas explícitas estables de la galería (Tanda 3, dic 2026): «Cargar
// más» añade tarjetas al final de la columna MÁS CORTA sin mover las
// existentes (los bloques .masonry anteriores dejaban huecos de hasta 227 px
// entre lotes — medido en Chrome headless con 520 ítems sintéticos; la
// geometría real se verifica con node geo.mjs before|after en scratch).
// Este harness node:vm usa un mini-DOM falso con las operaciones exactas que
// toca el código (classList, children, insertAdjacentHTML parseando las
// figFoto, querySelectorAll con los selectores de :scope). Sin navegador ni
// catálogo real, igual que el resto de la suite.
function crearEl(tag) {
  const e = {
    tagName: String(tag).toUpperCase(),
    children: [], parentNode: null, parentElement: null,
    dataset: {}, style: {}, _classes: new Set(), _html: "", clientWidth: 0,
  };
  e.classList = {
    contains: c => e._classes.has(c),
    add: (...cs) => cs.forEach(c => e._classes.add(c)),
    remove: (...cs) => cs.forEach(c => e._classes.delete(c)),
  };
  Object.defineProperty(e, "className", {
    get: () => [...e._classes].join(" "),
    set: v => { e._classes = new Set(String(v).split(/\s+/).filter(Boolean)); },
  });
  Object.defineProperty(e, "firstChild", { get: () => e.children[0] || null });
  Object.defineProperty(e, "firstElementChild", { get: () => e.children[0] || null });
  Object.defineProperty(e, "lastElementChild", { get: () => e.children[e.children.length - 1] || null });
  Object.defineProperty(e, "nextElementSibling", {
    get: () => {
      if (!e.parentNode) return null;
      const idx = e.parentNode.children.indexOf(e);
      return idx >= 0 ? (e.parentNode.children[idx + 1] || null) : null;
    },
  });
  e.appendChild = c => {
    if (c.parentNode) c.parentNode.removeChild(c);
    c.parentNode = e; e.children.push(c); return c;
  };
  e.removeChild = c => {
    const i = e.children.indexOf(c);
    if (i >= 0) e.children.splice(i, 1);
    c.parentNode = null; return c;
  };
  e.remove = () => { if (e.parentNode) e.parentNode.removeChild(e); };
  e.insertAdjacentHTML = (pos, html) => {
    if (pos !== "beforeend") throw new Error("fake: solo beforeend");
    e._html += html;
    // Parsea las <figure data-id> y sus <img data-thumb> de figFoto para que
    // las consultas y el observador de miniaturas las vean.
    const figRe = /<figure[^>]*data-id="(\d+)"[^>]*>/g;
    let m;
    while ((m = figRe.exec(html))) {
      const fig = crearEl("figure");
      fig.className = "ph";
      fig.dataset.id = m[1];
      const resto = html.slice(m.index + m[0].length);
      const cierre = resto.indexOf("</figure>");
      const trozo = cierre >= 0 ? resto.slice(0, cierre) : resto;
      const thumbRe = /data-thumb="(\d+)"/.exec(trozo);
      if (thumbRe) {
        const im = crearEl("img");
        im.dataset.thumb = thumbRe[1];
        fig.appendChild(im);
      }
      e.appendChild(fig);
    }
  };
  e.querySelectorAll = sel => seleccionar(e, sel);
  e.querySelector = sel => e.querySelectorAll(sel)[0] || null;
  return e;
}
function seleccionar(raiz, sel) {
  const out = [];
  if (sel === "img[data-thumb]") {
    const rec = e => { for (const h of e.children) { if (h.tagName === "IMG" && h.dataset.thumb !== undefined) out.push(h); rec(h); } };
    rec(raiz);
    return out;
  }
  const m = /^:scope\s*>\s*(.+)$/.exec(sel);
  if (m) {
    let candidatos = [raiz];
    for (const nivel of m[1].split(">").map(s => s.trim())) {
      const clase = nivel.replace(/^\./, "");
      candidatos = candidatos.flatMap(p => p.children).filter(h => h._classes.has(clase));
    }
    out.push(...candidatos);
    return out;
  }
  const clase = sel.replace(/^\./, "");
  const rec = e => { for (const h of e.children) { if (h._classes.has(clase)) out.push(h); rec(h); } };
  rec(raiz);
  return out;
}
function figura(id, opts = {}) {
  const f = crearEl("figure");
  f.className = opts.clase || "ph";
  f.dataset.id = String(id);
  const im = crearEl("img");
  im.dataset.thumb = String(id);
  f.appendChild(im);
  return f;
}
function harness() {
  const observers = [], timers = new Map(), sections = new Map();
  const appendados = [];
  let seq = 0;
  class Observer {
    constructor(callback) { this.callback = callback; this.targets = new Set(); observers.push(this); }
    observe(el) { this.targets.add(el); }
    unobserve(el) { this.targets.delete(el); }
    disconnect() { this.targets.clear(); }
    takeRecords() { return []; }
  }
  const document = {
    readyState: 'loading', addEventListener() {},
    querySelector: sel => sections.get(sel) || null,
    querySelectorAll: () => [],
    createElement: tag => crearEl(tag),
    documentElement: {style: {_p: {}, setProperty(k, v) { this._p[k] = v; }}},
  };
  const api = {};
  const context = createContext({document, window: {pywebview: {api}, addEventListener() {}},
    IntersectionObserver: Observer,
    setTimeout: fn => { timers.set(++seq, fn); return seq; },
    clearTimeout: id => timers.delete(id),
  });
  runInContext(source, context);
  return {api, observers, sections, timers, context, appendados,
    run: expr => runInContext(expr, context)};
}
const item = (id, ancho, alto, extra = {}) => Object.assign({
  id, nombre: 'foto-' + id + '.jpg', ancho, alto, video: false,
  etiquetas: [], dup: null, categoria: null, favorito: false,
}, extra);
const idsDeColumna = html => (html.match(/data-id="(\d+)"/g) || []).map(s => s.match(/\d+/)[0]);

test('numColumnas replica la fórmula de CSS column-width+gap', () => {
  const h = harness();
  h.run('S.tamThumb = 220');
  assert.equal(h.run('numColumnas(1000)'), 4);   // floor(1010/230)
  assert.equal(h.run('numColumnas(460)'), 2);    // floor(470/230)
  assert.equal(h.run('numColumnas(200)'), 1);    // una columna, nunca cero
  h.run('S.tamThumb = 320');
  assert.equal(h.run('numColumnas(1000)'), 3);   // floor(1010/330)
  assert.equal(h.run('anchoColumna(1000, 4)'), 242.5);
});

test('construirMasonryColumnas reparte greedy a la columna más corta', () => {
  const h = harness();
  h.run('S.tamThumb = 220');
  // W=700 → n=3, colW=226.667. Alturas esperadas (colW*invAr + 10):
  // A 1600x900→137.5 · B 900x1600→412.96 · C 800x600→180
  // D 1000x1000→236.67 · E dims desconocidas→180 (reserva 4/3)
  const items = [item(1, 1600, 900), item(2, 900, 1600), item(3, 800, 600),
                 item(4, 1000, 1000), item(5, 0, 0)];
  const html = h.run(`construirMasonryColumnas(${JSON.stringify(items)}, 700)`);
  assert.match(html, /<div class="masonry-cols" id="grid">/);
  const columnas = html.split('<div class="mcol">').slice(1);
  assert.equal(columnas.length, 3);
  // greedy: A→c0 · B→c1 · C→c2 · D→c0 (más corta) · E→c2
  assert.deepEqual(idsDeColumna(columnas[0]), ['1', '4']);
  assert.deepEqual(idsDeColumna(columnas[1]), ['2']);
  assert.deepEqual(idsDeColumna(columnas[2]), ['3', '5']);
  const g = h.run('galeriaCols');
  assert.equal(g.n, 3);
  assert.ok(Math.abs(g.colW - 680 / 3) < 1e-9);
  assert.ok(Math.abs(g.h[0] - (680 / 3) * 1.5625 - 20) < 1e-6, 'h[0] = colW*(0.5625+1) + 2*10');
  assert.ok(Math.abs(g.h[1] - (680 / 3) * (16 / 9) - 10) < 1e-6);
  // Sin ancho (o 1 columna) se conserva el bloque clásico: null + estado limpio
  assert.equal(h.run('construirMasonryColumnas([], 200)'), null);
  assert.equal(h.run('galeriaCols'), null);
});

test('renderGaleria usa columnas explícitas con ancho medible y bloque clásico sin él', async () => {
  // Con ancho medible: #grid.masonry-cols con las columnas repartidas.
  const h = harness();
  const sec = crearEl('section');
  sec.clientWidth = 1000;                       // → 4 columnas con tamThumb 220
  h.sections.set('#v-galeria', sec);
  h.run('S.vista = "galeria"; S.tamThumb = 220; pintaSel = () => {};');
  const items = [item(1, 1600, 900), item(2, 900, 1600), item(3, 0, 0), item(4, 1200, 1200)];
  h.api.listar = () => ({items, total: items.length});
  await h.run('renderGaleria()');
  assert.match(sec.innerHTML, /<div class="masonry-cols" id="grid">/);
  assert.equal(sec.innerHTML.split('<div class="mcol">').length - 1, 4, 'cuatro columnas');
  assert.equal(h.run('galeriaCols.n'), 4);
  assert.equal(h.run('S.items.length'), 4);

  // Sin ancho medible (pruebas vm, vista oculta): bloque .masonry clásico.
  const h2 = harness();
  const sec2 = crearEl('section');              // clientWidth 0
  h2.sections.set('#v-galeria', sec2);
  h2.run('S.vista = "galeria"; pintaSel = () => {};');
  h2.api.listar = () => ({items, total: items.length});
  await h2.run('renderGaleria()');
  assert.match(sec2.innerHTML, /<div class="masonry" id="grid">/);
  assert.doesNotMatch(sec2.innerHTML, /masonry-cols/);
  assert.equal(h2.run('galeriaCols'), null);
});

test('cargarMas en modo columnas: append a la columna más corta, las existentes no se tocan', async () => {
  const h = harness();
  // #grid con 2 columnas y 2 figuras ya colocadas (ancho 500 → n=2, colW=245)
  const grid = crearEl('div');
  grid.className = 'masonry-cols';
  grid.clientWidth = 500;
  const col0 = crearEl('div'); col0.className = 'mcol';
  const col1 = crearEl('div'); col1.className = 'mcol';
  grid.appendChild(col0); grid.appendChild(col1);
  const figA = figura(1), figB = figura(2);
  col0.appendChild(figA); col1.appendChild(figB);
  const rowViejo = {remove() { this._removed = true; }};
  const sec = {
    querySelector: sel => (sel === '.row-c' ? rowViejo : null),
    querySelectorAll: () => [],
    appendChild: el => { h.appendados.push(el); },
    contains: () => true,
  };
  grid.parentElement = sec;
  h.sections.set('#v-galeria', sec);
  h.sections.set('#grid', grid);
  h.run(`S.vista = "galeria"; galeriaLista = true; S.total = 4; pintaSel = () => {};
         S.items = ${JSON.stringify([item(1, 800, 600), item(2, 1600, 900)])};
         galeriaCols = {n: 2, colW: 245, sumAr: [0.75, 0.5625], nFig: [1, 1], h: []};
         sincronizarAlturas();`);
  assert.ok(Math.abs(h.run('galeriaCols.h[0]') - 193.75) < 1e-9);
  assert.ok(Math.abs(h.run('galeriaCols.h[1]') - 147.8125) < 1e-9, 'col1 es la más corta');
  // Lote nuevo: 1 ítem con dims desconocidas (reserva 4/3 → +193.75 a col1)
  h.api.listar = () => ({items: [item(3, 0, 0)], total: 4});
  await h.run('cargarMas()');
  assert.equal(h.run('S.items.length'), 3);
  assert.equal(col0._html, '', 'la columna más alta no se toca (byte a byte)');
  assert.match(col1._html, /foto-3\.jpg/, 'el ítem nuevo entra en la columna más corta');
  assert.deepEqual(col1.children.map(f => f.dataset.id), ['2', '3'],
    'append puro: la figura existente queda primera y no se recrea');
  assert.equal(col1.children[0], figB, 'identidad de nodo: figB sigue siendo figB');
  assert.ok(Math.abs(h.run('galeriaCols.h[1]') - 341.5625) < 1e-9, 'altura acumulada');
  assert.ok(Math.abs(h.run('galeriaCols.h[0]') - 193.75) < 1e-9);
  const nuevoImg = col1.children[1].children[0];
  assert.equal(h.observers[0].targets.has(nuevoImg), true,
    'la miniatura del ítem nuevo queda observada (carga perezosa intacta)');
  assert.equal(rowViejo._removed, true, 'el botón «Cargar más» anterior se retira');
  assert.equal(h.appendados.length, 1);
  assert.match(h.appendados[0].innerHTML, /cargar-mas/);
  assert.match(h.appendados[0].innerHTML, /1\s+(?:archivos?\s+)?restante/, 'el botón refleja el resto');
});

test('refluirGaleria con el mismo nº de columnas no mueve nada (solo resincroniza)', () => {
  const h = harness();
  const grid = crearEl('div');
  grid.className = 'masonry-cols';
  grid.clientWidth = 500;
  const col0 = crearEl('div'); col0.className = 'mcol';
  const col1 = crearEl('div'); col1.className = 'mcol';
  grid.appendChild(col0); grid.appendChild(col1);
  const figA = figura(1), figB = figura(2);
  col0.appendChild(figA); col1.appendChild(figB);
  h.sections.set('#grid', grid);
  h.run(`S.tamThumb = 220;
         S.items = ${JSON.stringify([item(1, 800, 600), item(2, 1600, 900)])};
         galeriaCols = {n: 2, colW: 245, sumAr: [0.75, 0.5625], nFig: [1, 1], h: []};
         sincronizarAlturas();`);
  grid.clientWidth = 480;                       // mismo nº de columnas (n=2)
  h.run('refluirGaleria()');
  assert.equal(grid.children.length, 2);
  assert.equal(grid.children[0], col0, 'las columnas son los mismos nodos');
  assert.equal(grid.children[1], col1);
  assert.equal(col0.children[0], figA, 'las figuras ni se mueven ni se recrean');
  assert.equal(col1.children[0], figB);
  assert.equal(h.run('galeriaCols.n'), 2);
  assert.ok(Math.abs(h.run('galeriaCols.colW') - 235) < 1e-9, 'colW resincronizado');
  assert.ok(Math.abs(h.run('galeriaCols.h[0]') - 186.25) < 1e-9, 'alturas recalculadas con colW nuevo');
});

test('refluirGaleria con nº distinto redistribuye moviendo nodos (ids, sel e huérfanos intactos)', () => {
  const h = harness();
  const grid = crearEl('div');
  grid.className = 'masonry-cols';
  grid.clientWidth = 500;
  const col0 = crearEl('div'); col0.className = 'mcol';
  const col1 = crearEl('div'); col1.className = 'mcol';
  grid.appendChild(col0); grid.appendChild(col1);
  const figs = {};
  for (let id = 1; id <= 6; id++) { figs[id] = figura(id, id === 3 ? {clase: 'ph sel'} : {}); }
  const figHuerfana = figura(99);
  col0.appendChild(figs[1]); col0.appendChild(figs[2]); col0.appendChild(figs[3]);
  col1.appendChild(figs[4]); col1.appendChild(figs[5]); col1.appendChild(figs[6]);
  col1.appendChild(figHuerfana);
  h.sections.set('#grid', grid);
  const items = [item(1, 1600, 900), item(2, 900, 1600), item(3, 800, 600),
                 item(4, 0, 0), item(5, 1200, 1200), item(6, 1920, 1080)];
  h.run(`S.tamThumb = 220; S.items = ${JSON.stringify(items)}; galeriaCols = null;`);
  grid.clientWidth = 1000;                      // n pasa de 2 a 4
  h.run('refluirGaleria()');
  assert.equal(h.run('galeriaCols.n'), 4);
  assert.equal(grid.children.length, 4);
  const repartidas = grid.querySelectorAll(':scope > .mcol > .ph');
  const ids = repartidas.map(f => f.dataset.id).sort();
  assert.deepEqual(ids, ['1', '2', '3', '4', '5', '6', '99'],
    'todas las figuras (incluida la huérfana 99) aparecen exactamente una vez');
  assert.equal(new Set(repartidas).size, repartidas.length, 'sin duplicados de nodo');
  const fig3 = grid.querySelectorAll(':scope > .mcol > .ph').find(f => f.dataset.id === '3');
  assert.equal(fig3, figs[3], 'se MUEVE el nodo original, no se recrea');
  assert.equal(fig3._classes.has('sel'), true, 'la selección .sel sobrevive al traslado');
  const g = h.run('galeriaCols');
  const invArTest = it => (it.ancho > 0 && it.alto > 0) ? it.alto / it.ancho : 0.75;
  const sumaArEsperada = items.reduce((s, it) => s + invArTest(it), 0) + 0.75; // huérfana: reserva neutra
  assert.ok(Math.abs(g.sumAr.reduce((a, b) => a + b, 0) - sumaArEsperada) < 1e-9);
  assert.equal(g.nFig.reduce((a, b) => a + b, 0), 7);
  // Determinismo: misma entrada → misma distribución
  const antes = grid.children.map(c => c.children.map(f => f.dataset.id).join(','));
  h.run('redistribuirGrid(document.querySelector("#grid"), 4, 1000)');
  const despues = grid.children.map(c => c.children.map(f => f.dataset.id).join(','));
  assert.deepEqual(despues, antes, 'la redistribución es determinista por orden de catálogo');
});

test('aplicarTamThumb engancha el refluir sin romperse sin galería montada', () => {
  const h = harness();
  h.run('S.tema = "aurora"; S.modo = "claro"');
  h.run('aplicarTamThumb(300)');                // #grid no existe: no debe lanzar
  assert.equal(h.run('S.tamThumb'), 300);
  assert.equal(h.context.document.documentElement.style._p['--thumb-w'], '300px');
});