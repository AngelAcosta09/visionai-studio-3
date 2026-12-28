'use strict';
/* Regression: montaje perezoso inicial de los builders de cuadrícula uniforme
   (virtual_chunks.js). Antes, `crearHtmlGridUniforme` y `_reconstruirVgridWrap`
   generaban TODOS los bloques con `data-mounted="1"` y su HTML completo; el
   primer `actualizarVista` desmontaba lo que quedaba fuera del viewport, así
   que se parseaban miles de tarjetas solo para tirarlas (picos de ~600 ms al
   entrar a Personas o al cambiar el tamaño de miniatura). Ahora solo el primer
   bloque nace montado; el resto nace como placeholder `data-mounted="0"` con
   altura estimada reservada, y `actualizarVista(..., true)` (que todos los
   renderizadores llaman a continuación) monta los visibles al instante. */
const { test } = require('node:test');
const assert = require('node:assert');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { createContext, runInContext } = require('node:vm');

const vcSource = readFileSync(
  join(__dirname, '../src/visionai/gui_web/web/js/virtual_chunks.js'),
  'utf8'
);

function cargarModulo() {
  const ctxWin = {
    S: { tamThumb: 220, gridPerfecto: false, thumbsBase: 'http://127.0.0.1:8765/t/' },
    innerHeight: 800,
    requestAnimationFrame: fn => { fn(); return 1; },
    cancelAnimationFrame() {},
    addEventListener() {},
  };
  const doc = {
    getElementById: () => null,
    querySelector: () => null,
    querySelectorAll: () => [],
  };
  const ctx = createContext({
    window: ctxWin,
    document: doc,
    Math, Map, Set, Array, Number, String, Object, Promise, Date,
    setTimeout: () => 0,
    clearTimeout: () => {},
  });
  runInContext(vcSource, ctx);
  return ctxWin;
}

test('crearHtmlGridUniforme: solo el primer bloque nace montado; el resto, perezoso con altura reservada', () => {
  const win = cargarModulo();
  const V = win.VisionAIVirtual;
  assert.ok(V && typeof V.crearHtmlGridUniforme === 'function', 'API VisionAIVirtual expuesta');

  const items = Array.from({ length: 500 }, (_, i) => ({ id: i + 1, ancho: 400, alto: 300 }));
  const html = V.crearHtmlGridUniforme(
    'grid-leny',
    items,
    it => `<figure class="ph" data-id="${it.id}"></figure>`,
    36,
    'grid-cards',
    1040 // ancho medible -> cols = floor((1040+14)/(220+14)) = 4 -> tam = 24
  );

  const montados = (html.match(/data-mounted="1"/g) || []).length;
  const perezosos = (html.match(/data-mounted="0"/g) || []).length;
  assert.equal(montados, 1, 'exactamente un bloque nace montado (el primero)');
  assert.equal(perezosos, 20, '500 ítems / 24 por bloque = 21 bloques; 20 nacen perezosos');

  // El bloque montado conserva SU contenido completo (24 tarjetas) y ningún otro.
  const corte = html.indexOf('data-mounted="0"');
  const primero = html.slice(0, corte);
  assert.equal((primero.match(/<figure/g) || []).length, 24, 'el primer bloque trae sus 24 tarjetas');
  assert.equal((html.match(/<figure/g) || []).length, 24, 'los placeholders no traen tarjetas');

  // Cada placeholder reserva altura estimada (el scroll no colapsa ni salta al medir).
  const placeholders = html.match(/<div class="vgrid-chunk grid-cards" data-cid="[^"]+" data-mounted="0" style="height:\d+px"><\/div>/g) || [];
  assert.equal(placeholders.length, 20, 'los 20 placeholders llevan style="height:…px"');
  for (const p of placeholders) {
    const h = Number(p.match(/height:(\d+)px/)[1]);
    assert.ok(h >= 120, `altura estimada razonable (${h}px)`);
  }

  // El wrap conserva la columna calculada (el reagrupado no depende del montaje).
  assert.match(html, /data-vcols="4"/);
  assert.match(html, /--vgrid-cols:4/);
});

test('crearHtmlGridUniforme: lista pequeña (<= 1 bloque) se monta entera como antes', () => {
  const win = cargarModulo();
  const V = win.VisionAIVirtual;
  const items = Array.from({ length: 10 }, (_, i) => ({ id: i + 1 }));
  const html = V.crearHtmlGridUniforme(
    'grid-chico', items,
    it => `<figure class="ph" data-id="${it.id}"></figure>`,
    36, 'grid-cards', 1040
  );
  assert.equal((html.match(/data-mounted="1"/g) || []).length, 1);
  assert.equal((html.match(/data-mounted="0"/g) || []).length, 0, 'sin placeholders innecesarios');
  assert.equal((html.match(/<figure/g) || []).length, 10, 'las 10 tarjetas se pintan');
});

test('_reconstruirVgridWrap aplica el mismo montaje perezoso inicial', () => {
  // La función no está exportada; se verifica su fuente (llamada desde
  // _reagruparUnVgrid al cambiar el número de columnas) y que termina con
  // actualizarVista(..., true), que monta los visibles según el scroll actual.
  const fnMatch = vcSource.match(/function _reconstruirVgridWrap\([\s\S]*?\n  \}/);
  assert.ok(fnMatch, '_reconstruirVgridWrap presente');
  const cuerpo = fnMatch[0];
  assert.match(cuerpo, /data-mounted="1"/, 'el primer bloque se monta');
  assert.match(cuerpo, /data-mounted="0"/, 'los demás nacen perezosos');
  assert.match(cuerpo, /_estimarAltura/, 'con altura estimada reservada');
  assert.match(cuerpo, /actualizarVista\([^)]*true\)/, 'y termina montando los visibles al instante');
});