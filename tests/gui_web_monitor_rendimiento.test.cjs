'use strict';
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { createContext, runInContext } = require('node:vm');
const { leerAppBundle } = require('./_gui_web_bundle.cjs');
const source = leerAppBundle();

// Grabador de vuelo de rendimiento: se drivea con frames rAF, tareas largas y
// reloj explícitos. Sin navegador, sin catálogo real, sin I/O de media.
function harness() {
  let clock = 1_000_000;
  const RealDate = Date;
  class FakeDate extends RealDate {
    static now() { return clock; }
  }
  let rafCb = null;
  let rafSeq = 0;
  const observers = [];
  class PerfObserver {
    constructor(callback) { this.callback = callback; observers.push(this); }
    observe() {}
    disconnect() {}
  }
  const registrados = [];
  const apiBridge = {
    registro_debug(msg) { registrados.push(msg); return Promise.resolve({ ok: true }); },
  };
  const document = {
    readyState: 'loading',
    hidden: false,
    addEventListener() {},
    querySelector: () => null,
    querySelectorAll: () => [],
    createElement: () => ({}),
  };
  const context = createContext({
    document,
    window: { pywebview: { api: apiBridge }, addEventListener() {} },
    Date: FakeDate,
    PerformanceObserver: PerfObserver,
    requestAnimationFrame(fn) { rafCb = fn; return ++rafSeq; },
    cancelAnimationFrame() {},
    setTimeout: () => 0,
    clearTimeout: () => {},
    IntersectionObserver: class { constructor(cb) { this.cb = cb; } observe() {} unobserve() {} disconnect() {} },
    console,
  });
  runInContext(source, context);
  return {
    registrados, observers, context,
    run: expr => runInContext(expr, context),
    set hidden(v) { document.hidden = v; },
    avanzar(ms) { clock += ms; },
    frame(dtMs) { clock += dtMs; const cb = rafCb; rafCb = null; if (cb) cb(clock); },
  };
}

function lotes(h) {
  return h.registrados.map(m => JSON.parse(m.replace(/^rendimiento /, '')).eventos);
}

test('frame lento (>50 ms) se registra con contexto de vista/tema/motor', () => {
  const h = harness();
  h.run('iniciarMonitorRendimiento()');
  h.avanzar(3100); // fuera de la caliente de arranque
  h.frame(16); h.frame(16); h.frame(120);
  assert.equal(h.registrados.length, 1);
  const [lote] = lotes(h);
  assert.equal(lote.length, 1);
  const ev = lote[0];
  assert.equal(ev.tipo, 'frame_lento');
  assert.equal(ev.ms, 120);
  assert.equal(ev.ctx.vista, 'galeria');
  assert.equal(ev.ctx.tema, 'aurora');
  assert.equal(ev.ctx.modo, 'claro');
  assert.equal(ev.ctx.motor, 'off');
});

test('tarea larga (>100 ms) del hilo principal se registra', () => {
  const h = harness();
  h.run('iniciarMonitorRendimiento()');
  h.avanzar(3100);
  assert.equal(h.observers.length, 1);
  h.observers[0].callback({ getEntries: () => [{ duration: 250 }, { duration: 40 }] });
  assert.equal(h.registrados.length, 1);
  const [lote] = lotes(h);
  assert.equal(lote.length, 1); // la de 40 ms no pasa el umbral
  assert.equal(lote[0].tipo, 'tarea_larga');
  assert.equal(lote[0].ms, 250);
});

test('los 3 s de arranque caliente no generan ruido', () => {
  const h = harness();
  h.run('iniciarMonitorRendimiento()');
  h.frame(200);
  h.frame(200);
  h.observers[0].callback({ getEntries: () => [{ duration: 500 }] });
  assert.equal(h.registrados.length, 0);
  h.avanzar(3100);
  h.frame(200); // ya fuera de la caliente: se registra
  assert.equal(h.registrados.length, 1);
});

test('con la ventana oculta no hay falsos tirones al volver', () => {
  const h = harness();
  h.run('iniciarMonitorRendimiento()');
  h.avanzar(3100);
  h.frame(16);            // base
  h.hidden = true;
  h.avanzar(5000);        // pasa tiempo oculta (rAF parado de verdad)
  h.frame(16);            // oculta: resetea la referencia, sin evento
  h.hidden = false;
  h.frame(16);            // primer frame visible: sin dt previo
  h.frame(16);            // normal: nada que registrar
  assert.equal(h.registrados.length, 0);
});

test('latido por minuto: callado si todo fue fluido, presente si hubo jank', () => {
  const h = harness();
  h.run('iniciarMonitorRendimiento()');
  h.avanzar(3100);
  for (let i = 0; i < 3600; i++) h.frame(16.7); // un minuto a ~60 fps
  assert.equal(h.registrados.length, 0, 'minuto fluido no debe dejar rastro');
  h.frame(80); // tirón suelto
  assert.equal(h.registrados.length, 1);
  assert.match(h.registrados[0], /"frame_lento"/);
  for (let i = 0; i < 3599; i++) h.frame(16.7); // resto del minuto, fluido
  assert.equal(h.registrados.length, 2);
  const [latido] = lotes(h)[1];
  assert.equal(latido.tipo, 'minuto');
  assert.equal(latido.ms, 80);
  assert.ok(typeof latido.fps === 'number');
  assert.ok(latido.frames > 60);
});

test('congelación de >2 s se registra como tal, no como tirón de cadencia', () => {
  const h = harness();
  h.run('iniciarMonitorRendimiento()');
  h.avanzar(3100);
  h.frame(16);
  h.frame(5000); // p. ej. bloqueo de pantalla o stall largo real
  assert.equal(h.registrados.length, 1);
  const [lote] = lotes(h);
  assert.equal(lote[0].tipo, 'congelacion');
  assert.equal(lote[0].ms, 5000);
});

test('el volcado va en lotes de máximo 25 eventos', () => {
  const h = harness();
  h.run('iniciarMonitorRendimiento()');
  h.avanzar(3100);
  h.frame(16); // base
  for (let i = 0; i < 30; i++) h.frame(60); // 30 tirones seguidos
  h.avanzar(1000);
  h.frame(60); // fuerza el volcado de lo que quedó en el buffer
  const batches = lotes(h);
  const todos = batches.flat();
  assert.equal(todos.length, 31);
  for (const lote of batches) assert.ok(lote.length <= 25);
});