'use strict';
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { createContext, runInContext } = require('node:vm');
const { leerAppBundle } = require('./_gui_web_bundle.cjs');
const source = leerAppBundle();

// Lente hyperglass (rf-glass): el scroll de la nav no debe inundar el bridge
// nativo (~7 ms por llamada). Se verifican throttle y deduplicación de geometría.
function harness() {
  const lensCalls = [];
  const timers = new Map();
  let timerSeq = 0;
  const listeners = {}; // nav listeners por tipo
  const actRect = { left: 10, top: 100, width: 180, height: 36 };
  const nav = {
    addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
    querySelector(sel) { return sel === 'a.on' ? { getBoundingClientRect: () => actRect, dataset: { vista: 'galeria' } } : null; },
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 200, height: 800 }),
  };
  const apiBridge = {
    hyperglass_lens(...args) { lensCalls.push(args); return Promise.resolve({ ok: true }); },
  };
  const document = {
    readyState: 'loading',
    hidden: false,
    body: { classList: { contains: () => false, add() {}, remove() {}, toggle() {} } },
    addEventListener() {},
    querySelector(sel) { return sel === '#nav' ? nav : null; },
    querySelectorAll: () => [],
    createElement: () => ({}),
  };
  const context = createContext({
    document,
    window: {
      pywebview: { api: apiBridge },
      addEventListener() {},
      innerWidth: 1360, innerHeight: 860,
    },
    setTimeout: (fn) => { const id = ++timerSeq; timers.set(id, fn); return id; },
    clearTimeout: (id) => { timers.delete(id); },
    IntersectionObserver: class { constructor(cb) { this.cb = cb; } observe() {} unobserve() {} disconnect() {} },
    console,
  });
  runInContext(source, context);
  return {
    lensCalls, actRect,
    run: expr => runInContext(expr, context),
    hyperglassOn() {
      this.run('S.tema = "hyperglass"; _hgLive.activo = true; _hgLive.motor = "rf-glass"; _hgLive.lensUltimo = "";');
    },
    dispatchScroll() { for (const fn of listeners.scroll || []) fn({}); },
    flush() { const pending = [...timers.values()]; timers.clear(); for (const fn of pending) fn(); },
  };
}

test('el scroll de la nav se throttea: 10 eventos seguidos = 1 sincronización', () => {
  const h = harness();
  h.hyperglassOn();
  h.run('_hgWireListeners()');
  for (let i = 0; i < 10; i++) h.dispatchScroll();
  h.flush();
  assert.equal(h.lensCalls.length, 1);
});

test('geometría sin cambios no se reenvía al bridge nativo (deduplicación)', () => {
  const h = harness();
  h.hyperglassOn();
  h.run('_hgWireListeners()');
  h.dispatchScroll(); h.flush();
  assert.equal(h.lensCalls.length, 1);
  // más scroll con el elemento activo en la misma posición: dedup lo evita
  h.dispatchScroll(); h.flush();
  h.dispatchScroll(); h.flush();
  assert.equal(h.lensCalls.length, 1);
  // llamadas directas repetidas tampoco reenvían
  h.run('sincronizarLensHyperGlass(false)');
  h.run('sincronizarLensHyperGlass(false)');
  assert.equal(h.lensCalls.length, 1);
});

test('si el activo se mueve, la nueva geometría sí se envía', () => {
  const h = harness();
  h.hyperglassOn();
  h.run('_hgWireListeners()');
  h.dispatchScroll(); h.flush();
  assert.equal(h.lensCalls.length, 1);
  const primera = h.lensCalls[0];
  h.actRect.top += 50;
  h.dispatchScroll(); h.flush();
  assert.equal(h.lensCalls.length, 2);
  const segunda = h.lensCalls[1];
  assert.notEqual(JSON.stringify(primera), JSON.stringify(segunda));
});

test('rearmar lensUltimo fuerza el reenvío (conmutación de motor/tema)', () => {
  const h = harness();
  h.hyperglassOn();
  h.run('sincronizarLensHyperGlass(false)');
  assert.equal(h.lensCalls.length, 1);
  h.run('sincronizarLensHyperGlass(false)');
  assert.equal(h.lensCalls.length, 1); // dedup
  h.run('_hgLive.lensUltimo = ""; sincronizarLensHyperGlass(false)');
  assert.equal(h.lensCalls.length, 2); // rearmado: se reenvía aunque sea igual
});

test('con otro tema o motor apagado, sincronizar es un no-op', () => {
  const h = harness();
  h.run('S.tema = "aurora"; _hgLive.activo = true; _hgLive.motor = "rf-glass";');
  h.run('sincronizarLensHyperGlass(false)');
  assert.equal(h.lensCalls.length, 0);
  h.run('S.tema = "hyperglass"; _hgLive.motor = "off";');
  h.run('sincronizarLensHyperGlass(false)');
  assert.equal(h.lensCalls.length, 0);
});