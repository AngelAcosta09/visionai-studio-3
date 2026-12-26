const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { test } = require('node:test');
const { createContext, runInContext } = require('node:vm');

// Fase 3.2: miniaturas directas por el servidor local (attrsThumb) y el
// listener de errores que sustituye las imágenes que fallan por el
// placeholder. Harness análogo al de gui_web_rerender_thumbs.test.cjs, pero
// document.addEventListener captura los listeners (para ejercitar el error).
const { leerAppBundle } = require('./_gui_web_bundle.cjs');
const source = leerAppBundle();

function harness() {
  const listeners = {};
  const document = {
    readyState: 'loading',
    addEventListener: (ev, fn) => { listeners[ev] = fn; },
    querySelector: () => null,
    querySelectorAll: () => [],
    createElement: () => ({ style: {} }),
  };
  const context = createContext({
    document,
    window: { addEventListener() {} },
    IntersectionObserver: class { observe() {} unobserve() {} disconnect() {} },
    setTimeout: () => 0,
    clearTimeout: () => {},
  });
  runInContext(source, context);
  return { listeners, context, run: expr => runInContext(expr, context) };
}

test('attrsThumb usa src directo cuando hay thumbs_base', () => {
  const h = harness();
  h.run('S.thumbsBase = "http://127.0.0.1:9/thumb/"; S.tamThumb = 220;');
  const out = h.run('attrsThumb(42)');
  assert.match(out, /data-th="42"/);
  assert.match(out, /src="http:\/\/127\.0\.0\.1:9\/thumb\/42\?tam=320"/);
  assert.match(out, /loading="lazy"/);
});

test('attrsThumb cae a data-thumb sin thumbs_base', () => {
  const h = harness();
  const out = h.run('attrsThumb(7)');
  assert.equal(out, 'data-thumb="7" loading="lazy" decoding="async"');
});

test('el listener de error sustituye una miniatura HTTP fallida', () => {
  const h = harness();
  assert.equal(typeof h.listeners.error, 'function', 'debe registrarse el listener');
  let reemplazado = null;
  const im = {
    tagName: 'IMG',
    dataset: { th: '5' },
    style: { aspectRatio: '4/3' },
    replaceWith: el => { reemplazado = el; },
  };
  h.listeners.error({ target: im });
  assert.ok(reemplazado, 'el <img> debe ser reemplazado');
  assert.equal(reemplazado.className, 'ph-na');
  assert.equal(reemplazado.style.aspectRatio, '4/3', 'hereda la proporción reservada');
});

test('el listener de error ignora imágenes que no son miniaturas HTTP', () => {
  const h = harness();
  // Sin data-th el listener retorna antes de tocar el DOM: un spy verifica
  // que replaceWith NO llega a llamarse (no basta con «no revienta»).
  let vecesReplaceWith = 0;
  const sinDataTh = {
    tagName: 'IMG', dataset: {},
    replaceWith: () => { vecesReplaceWith++; },
  };
  h.listeners.error({ target: sinDataTh });
  assert.equal(vecesReplaceWith, 0,
    'una imagen sin data-th no debe ser reemplazada');
  let reemplazado = null;
  const im2 = { tagName: 'IMG', dataset: { th: '1' }, style: {},
    replaceWith: el => { reemplazado = el; } };
  h.listeners.error({ target: im2 });
  assert.ok(reemplazado, 'una miniatura HTTP sí se sustituye');
  // objetivo que no es IMG: no revienta
  h.listeners.error({ target: { tagName: 'DIV', dataset: { th: '2' } } });
});