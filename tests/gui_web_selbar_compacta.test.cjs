const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { createContext, runInContext } = require('node:vm');
const { leerAppBundle } = require('./_gui_web_bundle.cjs');
const source = leerAppBundle();
const html = readFileSync(join(__dirname, '../src/visionai/gui_web/web/index.html'), 'utf8');
const css = readFileSync(join(__dirname, '../src/visionai/gui_web/web/app.css'), 'utf8');

// Barra de selección compacta (rediseño, dic 2026): la barra original metía
// 13 controles en una píldora que se partía en cuatro filas. El nuevo diseño
// mantiene UNA sola línea con: recuento claro («N seleccionados»), acciones
// primarias (Todo, Favorito, Papelera), un menú agrupado «Más acciones» con
// las secundarias (etiquetar/quitar, álbum/tema, rostros) y utilidades
// (deshacer, cerrar). TODAS las data-accion originales conservan su sitio y
// su semántica; nada de la papelera se ejecuta aquí (solo se verifica su
// marcado).
//
// Mismo enfoque que el resto de la suite: node:vm con mini-DOM falso +
// contratos de marcado/CSS. Sin navegador, sin catálogo real.

function harness() {
  const sections = new Map();
  const document = {
    readyState: 'loading', addEventListener() {},
    querySelector: sel => sections.get(sel) || null,
    querySelectorAll: () => [],
    createElement: tag => crearEl(tag),
    documentElement: { style: { setProperty() {} } },
    activeElement: null,
    body: { dataset: {}, classList: { toggle() {} } },
  };
  const api = {};
  const context = createContext({
    document, window: { pywebview: { api }, addEventListener() {} },
    console, IntersectionObserver: class { observe() {} unobserve() {} disconnect() {} },
    setTimeout: () => 0, clearTimeout: () => {},
  });
  runInContext(source, context);
  return { api, sections, context, run: expr => runInContext(expr, context) };
}

function crearEl(tag) {
  const e = {
    tagName: String(tag).toUpperCase(),
    children: [], parentNode: null, parentElement: null,
    dataset: {}, style: {}, _classes: new Set(), _attrs: {},
    hidden: false, textContent: '',
  };
  e.classList = {
    contains: c => e._classes.has(c),
    add: (...cs) => cs.forEach(c => e._classes.add(c)),
    remove: (...cs) => cs.forEach(c => e._classes.delete(c)),
    toggle: (c, on) => { if (on === undefined) on = !e._classes.has(c); on ? e._classes.add(c) : e._classes.delete(c); return on; },
  };
  Object.defineProperty(e, 'className', {
    get: () => [...e._classes].join(' '),
    set: v => { e._classes = new Set(String(v).split(/\s+/).filter(Boolean)); },
  });
  e.setAttribute = (k, v) => { e._attrs[k] = String(v); };
  e.getAttribute = k => (k in e._attrs ? e._attrs[k] : null);
  e.focus = () => { /* document se inyecta por closure en los tests que lo usan */ };
  e.appendChild = c => {
    if (c.parentNode) c.parentNode.removeChild(c);
    c.parentNode = e; e.children.push(c); c.parentElement = e; return c;
  };
  e.removeChild = c => {
    const i = e.children.indexOf(c);
    if (i >= 0) e.children.splice(i, 1);
    c.parentNode = null; c.parentElement = null; return c;
  };
  e.remove = () => { if (e.parentNode) e.parentNode.removeChild(e); };
  e.querySelectorAll = sel => seleccionar(e, sel);
  e.querySelector = sel => e.querySelectorAll(sel)[0] || null;
  e.addEventListener = () => {};
  return e;
}
function seleccionar(raiz, sel) {
  const out = [];
  const clase = sel.replace(/^\./, '');
  const rec = e => { for (const h of e.children) { if (h._classes.has(clase)) out.push(h); rec(h); } };
  rec(raiz);
  return out;
}

// ---- contrato de marcado (index.html) --------------------------------------

function bloqueSelbar() {
  const i = html.indexOf('id="selbar"');
  assert.ok(i >= 0, 'debe existir #selbar en index.html');
  const j = html.indexOf('id="selbarPers"');
  assert.ok(j > i, '#selbarPers sigue después de #selbar');
  return html.slice(i, j);
}

test('la barra compacta conserva TODAS las acciones vigentes con sus data-accion', () => {
  const b = bloqueSelbar();
  const acciones = ['sel-todo', 'fav', 'papelera', 'deshacer', 'sel-limpiar',
    'tematica-asignar', 'tematica-quitar', 'album-add',
    'cara-asignar', 'cara-rechazar'];
  for (const a of acciones) {
    assert.ok(b.includes(`data-accion="${a}"`), `falta la acción original «${a}»`);
  }
  // recuento claro: el número sigue en #selN y la palabra lo acompaña
  assert.ok(b.includes('id="selN"'), 'el número debe seguir en #selN');
  assert.match(b, /seleccionado/, 'el recuento debe decir «seleccionado(s)»');
});

test('toda la barra tiene nombres explícitos (aria-label) y la papelera sigue siendo danger', () => {
  const b = bloqueSelbar();
  const botones = b.match(/<button\b[^>]*>/g) || [];
  assert.ok(botones.length >= 6, 'la barra debe tener varios controles');
  for (const tag of botones) {
    assert.match(tag, /aria-label="/, `botón sin nombre accesible: ${tag.slice(0, 90)}`);
  }
  const papelera = botones.find(t => t.includes('data-accion="papelera"'));
  assert.ok(papelera && /danger/.test(papelera), 'la papelera mantiene su clase danger');
  const deshacer = botones.find(t => t.includes('data-accion="deshacer"'));
  assert.match(deshacer, /aria-label="[^"]*[Dd]eshacer/);
  const cerrar = botones.find(t => t.includes('data-accion="sel-limpiar"'));
  assert.match(cerrar, /aria-label="[^"]*selección/i);
});

test('los menús de la barra exponen ARIA de menú y agrupan las acciones secundarias (F33)', () => {
  const b = bloqueSelbar();
  for (const [accion, menuId] of [
    ['sel-menu-persona', 'selMenuPersona'],
    ['sel-menu-album', 'selMenuAlbum'],
    ['sel-menu-tematica', 'selMenuTematica'],
    ['sel-mas', 'selMenu'],
  ]) {
    assert.ok(b.includes(`id="${menuId}"`), `debe existir el menú #${menuId}`);
    const disparador = (b.match(new RegExp(`<button\\b[^>]*data-accion="${accion}"[^>]*>`)) || [null])[0];
    assert.ok(disparador, `debe existir el botón disparador data-accion="${accion}"`);
    assert.match(disparador, /aria-haspopup="menu"/);
    assert.match(disparador, new RegExp(`aria-controls="${menuId}"`));
    assert.match(disparador, /aria-expanded="false"/, `${accion} arranca contraído`);
  }
  // las acciones secundarias viven DENTRO de sus menús correspondientes
  for (const [menuId, accs] of [
    ['selMenuPersona', ['pers-foto-reasignar', 'pers-foto-rechazar', 'cara-fijar-personas', 'cara-asignar', 'cara-rechazar', 'cara-no-es-persona']],
    ['selMenuAlbum', ['album-add', 'album-quitar-sel']],
    ['selMenuTematica', ['tematica-asignar', 'tematica-quitar']],
    ['selMenu', ['mover-carpeta', 'sacar-carpeta']],
  ]) {
    const ini = b.indexOf(`id="${menuId}"`);
    const fin = b.indexOf('</div>', ini);
    const bloque = b.slice(ini, fin);
    for (const a of accs) {
      assert.ok(bloque.includes(`data-accion="${a}"`), `«${a}» debe estar dentro de #${menuId}`);
    }
  }
  // sin referencias de desarrollo ni emoji en la UI (regla 11 del proyecto).
  // Ojo: «Todo» (seleccionar todo) es texto legítimo en español — la busca
  // de marcadores de desarrollo va con mayúsculas literales.
  assert.doesNotMatch(b, /\b(TODO|FIXME|XXX|HACK)\b/);
  assert.doesNotMatch(b, /\b(debug|scratch)\b/i);
  assert.doesNotMatch(b, /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}]/u);
});

// ---- comportamiento (node:vm) ----------------------------------------------

function barraEn(h) {
  const bar = crearEl('div'); bar.hidden = true;
  const selN = crearEl('span'); selN.textContent = '';
  const selPal = crearEl('span'); selPal.textContent = 'seleccionados';
  const menu = crearEl('div'); menu.hidden = true;
  const btnMas = crearEl('button');
  h.sections.set('#selbar', bar);
  h.sections.set('#selN', selN);
  h.sections.set('#selPal', selPal);
  h.sections.set('#selMenu', menu);
  h.sections.set('#btnSelMas', btnMas);
  // el foco simulado actualiza document.activeElement (como en el navegador)
  const fijar = el => { el.focus = () => { h.context.document.activeElement = el; }; };
  [bar, selN, selPal, menu, btnMas].forEach(fijar);
  return { bar, selN, selPal, menu, btnMas };
}

test('pintaSel: recuento con plural y el menú cae al limpiar', () => {
  const h = harness();
  const { bar, selN, selPal, menu, btnMas } = barraEn(h);
  h.run('S.vista = "galeria";');

  h.run('S.sel.add(1); S.sel.add(2); pintaSel();');
  assert.equal(bar.hidden, false, 'la barra aparece con selección');
  assert.equal(selN.textContent, '2');
  assert.equal(selPal.textContent, 'seleccionados');

  h.run('S.sel.delete(2); pintaSel();');
  assert.equal(selPal.textContent, 'seleccionado', 'singular con uno');

  // menú abierto + selección vacía → la barra y el menú se cierran juntos
  h.run('S.sel.add(3); pintaSel(); abreMenuSel();');
  assert.equal(menu.hidden, false);
  assert.equal(btnMas.getAttribute('aria-expanded'), 'true');
  h.run('S.sel.clear(); pintaSel();');
  assert.equal(bar.hidden, true);
  assert.equal(menu.hidden, true, 'el menú no puede quedar flotando con la barra oculta');
  assert.equal(btnMas.getAttribute('aria-expanded'), 'false', 'aria-expanded sincrónico');
});

test('pintaSel adapta #selMenuPersona al contexto sin redundancias (persona abierta vs galería)', () => {
  const h = harness();
  barraEn(h);
  const btnCam = crearEl('button');
  const btnNoP = crearEl('button');
  const btnRech = crearEl('button');
  const btnNoEs = crearEl('button');
  const txtAsig = crearEl('span');
  const txtNoP = crearEl('span');
  h.sections.set('#btnSelCambiarPersona', btnCam);
  h.sections.set('#btnSelNoPertenece', btnNoP);
  h.sections.set('#btnSelCaraRechazar', btnRech);
  h.sections.set('#btnSelNoEsPersona', btnNoEs);
  h.sections.set('#selAsigPersTxt', txtAsig);
  h.sections.set('#selNoPertTxt', txtNoP);

  // En galería: sin «Cambiar a otra persona» ni «Quitar de esta persona»; aparece «Quitar de una persona…»
  h.run('S.vista = "galeria"; S.pers.abierta = null; S.sel.add(1); pintaSel();');
  assert.equal(btnCam.hidden, true);
  assert.equal(btnNoP.hidden, true);
  assert.equal(btnRech.hidden, false);
  assert.equal(btnNoEs.hidden, false);
  assert.equal(txtAsig.textContent, 'Asignar a persona…');

  // Dentro de una persona abierta: «Cambiar a otra persona…», «Añadir otra persona…», «Quitar de «Ana»» y NO «Quitar de una persona…»
  h.run('S.vista = "personas"; S.pers.abierta = {id: 7, nombre: "Ana"}; pintaSel();');
  assert.equal(btnCam.hidden, false);
  assert.equal(btnNoP.hidden, false);
  assert.equal(btnRech.hidden, true, 'no debe duplicarse «No pertenece» junto a «Quitar de esta persona»');
  assert.equal(btnNoEs.hidden, false);
  assert.equal(txtAsig.textContent, 'Añadir otra persona…');
  assert.equal(txtNoP.textContent, 'Quitar de «Ana»');
});

test('manejarAccion sel-mas abre/cierra el menú con aria-expanded y foco en la primera opción visible', async () => {
  const h = harness();
  const { menu, btnMas } = barraEn(h);
  // la PRIMERA opción está oculta: el foco debe caer en la segunda visible
  const opts = [];
  for (let i = 0; i < 3; i++) {
    const b = crearEl('button'); b.className = 'dd-opt';
    if (i === 0) b.hidden = true;
    menu.appendChild(b); opts.push(b);
    b.focus = () => { h.context.document.activeElement = b; };
  }

  await h.run('manejarAccion({dataset: {accion: "sel-mas"}})');
  assert.equal(menu.hidden, false, 'el disparador abre el menú');
  assert.equal(btnMas.getAttribute('aria-expanded'), 'true');
  assert.equal(h.context.document.activeElement, opts[1],
    'el foco entra en la primera opción VISIBLE (nunca en una oculta)');

  await h.run('manejarAccion({dataset: {accion: "sel-mas"}})');
  assert.equal(menu.hidden, true, 'el disparador lo cierra (toggle)');
  assert.equal(btnMas.getAttribute('aria-expanded'), 'false');
});

test('Escape/flechas: el foco recorre solo opciones visibles y Escape devuelve el foco al disparador', () => {
  const h = harness();
  const { menu, btnMas } = barraEn(h);
  const opts = [];
  for (let i = 0; i < 3; i++) {
    const b = crearEl('button'); b.className = 'dd-opt';
    if (i === 0) b.hidden = true;
    menu.appendChild(b); opts.push(b);
    b.focus = () => { h.context.document.activeElement = b; };
  }
  h.run('abreMenuSel();');
  assert.equal(h.run('menuSelAbierto()'), true);
  assert.equal(h.context.document.activeElement, opts[1]);

  h.run('moverFocoMenuSel("ArrowDown")');
  assert.equal(h.context.document.activeElement, opts[2]);
  h.run('moverFocoMenuSel("ArrowUp")');
  assert.equal(h.context.document.activeElement, opts[1]);
  h.run('moverFocoMenuSel("ArrowUp")');
  assert.equal(h.context.document.activeElement, opts[2],
    'el wrap desde la primera visible salta la opción oculta y cae en la última');
  h.run('moverFocoMenuSel("End")');
  assert.equal(h.context.document.activeElement, opts[2]);
  h.run('moverFocoMenuSel("Home")');
  assert.equal(h.context.document.activeElement, opts[1]);

  h.run('cierraMenuSel(true)');
  assert.equal(menu.hidden, true);
  assert.equal(btnMas.getAttribute('aria-expanded'), 'false');
  assert.equal(h.context.document.activeElement, btnMas, 'Escape devuelve el foco al botón');
});

test('el manejador de teclado Integra el menú tras diálogos/visor (orden de Escape)', () => {
  const iWire = source.indexOf('function wireEventos()');
  assert.ok(iWire >= 0, 'debe existir wireEventos()');
  const i = source.indexOf('document.addEventListener("keydown"', iWire);
  assert.ok(i >= 0, 'debe seguir existiendo el manejador de teclado dentro de wireEventos');
  const bloque = source.slice(i, i + 7000);
  assert.match(bloque, /menuSelAbierto\(\)/);
  assert.match(bloque, /cierraMenuSel\(true\)/, 'Escape cierra el menú devolviendo el foco');
  assert.match(bloque, /moverFocoMenuSel/, 'las flechas recorren el menú');
  assert.ok(bloque.indexOf('cerrarVisor()') < bloque.indexOf('menuSelAbierto()'),
    'Escape cierra primero scrim/visor y solo después el menú de la barra');
});

test('la delegación de clics sigue intacta y sincroniza aria-expanded al cerrar por fuera', () => {
  assert.match(source, /document\.addEventListener\("click", async ev => \{/);
  assert.match(source, /ev\.target\.closest\("\[data-accion\]"\)/, 'la delegación global no cambia');
  assert.match(source, /btn\.closest\("\.dd-menu"\)/,
    'una opción de cualquier menú de la barra cierra su menú antes de ejecutar su acción');
  // el cierre genérico por clic fuera también deja aria-expanded en false
  const iCierre = source.indexOf('if (!ev.target.closest(".dd"))');
  assert.ok(iCierre >= 0);
  const ventana = source.slice(iCierre, iCierre + 420);
  assert.match(ventana, /aria-expanded/,
    'al ocultar un .dd-menu por fuera, su disparador queda aria-expanded="false"');
});

// ---- contrato de CSS --------------------------------------------------------

test('CSS: el menú se abre hacia arriba, lo oculto se esconde y la barra/tarjetas no cambian', () => {
  assert.match(css, /\.dd-menu\.up\{[^}]*bottom:calc\(100%/, 'el menú de la barra vive abajo: se abre hacia arriba');
  assert.match(css, /#selMenu[^{]*\{[^}]*right:0/, 'el menú se alinea sin salirse de la ventana');
  assert.match(css, /\.dd-opt\[hidden\]\{display:none\}|#selMenu \.dd-opt\[hidden\]\{display:none\}/,
    'hidden en una opción debe esconderla de verdad (display:flex de .dd-opt lo pisaría)');
  assert.match(css, /\.selbar\{position:absolute/, 'la barra sigue anclada abajo');
  assert.match(css, /\.ph:hover img[\s\S]{0,80}?transform:scale/,
    'las tarjetas de galería conservan su estilo actual (sin animaciones nuevas)');
  assert.match(css, /:focus-visible\{outline/, 'el foco de teclado sigue visible en todos los temas');
});