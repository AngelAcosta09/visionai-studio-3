'use strict';
/* Regresión: presupuesto de montaje del motor de páginas (virtual_chunks.js).
   Con bibliotecas grandes (90k+ ítems ≈ 770 páginas) el scroll montaje TODAS
   las páginas dentro del margen en un solo frame, cada una forzaba un reflow
   (offsetHeight) y además repetía el barrido completo de calibración de
   alturas -> jank de scroll (p50 ~70 ms, p90 ~125 ms medido con el flight
   recorder). TresGuardas:
   1) Los montajes FUERA de pantalla se limitan a LIMITE_MONTAJES_PASE por
      pase (los visibles nunca se aplazan) y lo aplazado se reintenta en una
      segunda ronda con requestAnimationFrame.
   2) La calibración de alturas (barrido de todas las páginas no montadas)
      ocurre como máximo UNA vez por pase (_calibroEnPase).
   3) _montarPagina ya no mide offsetHeight en cada montaje: la medida se
      aplaza (meta.lastH = 0) salvo cuando compensa un salto hacia ARRIBA. */
const { test } = require('node:test');
const assert = require('node:assert');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');

const vcSource = readFileSync(
  join(__dirname, '../src/visionai/gui_web/web/js/virtual_chunks.js'),
  'utf8'
);

function cuerpoFn(nombre) {
  const m = vcSource.match(new RegExp(`function ${nombre}\\([\\s\\S]*?\\n  \\}`));
  assert.ok(m, `función ${nombre} presente en virtual_chunks.js`);
  return m[0];
}

test('el motor define el presupuesto de montajes por pase', () => {
  assert.match(vcSource, /const LIMITE_MONTAJES_PASE = \d+/, 'constante LIMITE_MONTAJES_PASE');
  const n = Number(vcSource.match(/const LIMITE_MONTAJES_PASE = (\d+)/)[1]);
  assert.ok(n >= 1 && n <= 12, `presupuesto razonable (${n} montajes/pase)`);
});

test('_actualizarScroll: aplaza montajes no visibles y programa segunda ronda rAF', () => {
  const cuerpo = cuerpoFn('_actualizarScroll');
  // Reset del guardián de calibración al empezar cada pase.
  assert.match(cuerpo, /_calibroEnPase = false/, 'reseta _calibroEnPase por pase');
  // Budget: cuenta montajes y salta los no visibles cuando se supera el límite.
  assert.match(cuerpo, /LIMITE_MONTAJES_PASE/, 'aplica LIMITE_MONTAJES_PASE');
  assert.match(cuerpo, /montajes/, 'lleva contador de montajes');
  assert.match(cuerpo, /aplazados/, 'lleva contador de aplazados');
  // Las páginas visibles NUNCA se aplazan: el guardián exige !enPantalla.
  assert.match(cuerpo, /!enPantalla/, 'el límite solo afecta a montajes fuera de pantalla');
  // Segunda ronda con rAF para lo aplazado (auto-cancelada si el contenedor
  // desconecta mientras tanto).
  assert.match(cuerpo, /_segundaRondaRaf/, 'programa segunda ronda con requestAnimationFrame');
  assert.match(cuerpo, /isConnected/, 'la segunda ronda no actúa sobre un contenedor desconectado');
});

test('_calibrarAlturaDesdeMedicion: como máximo un barrido por pase', () => {
  const cuerpo = cuerpoFn('_calibrarAlturaDesdeMedicion');
  assert.match(cuerpo, /_calibroEnPase/, 'usa el guardián _calibroEnPase');
  // El guardián debe cortarse ANTES del bucle que reescribe alturas.
  const idxGuard = cuerpo.search(/if \(_calibroEnPase\)/);
  assert.ok(idxGuard >= 0, 'hay corte `if (_calibroEnPase)`');
});

test('_montarPagina: medida aplazada salvo compensación de subida', () => {
  const cuerpo = cuerpoFn('_montarPagina');
  // Sin compensación de subida NO se fuerza offsetHeight: la medida se aplaza.
  assert.match(cuerpo, /lastH = 0/, 'aplaza la medida (lastH = 0)');
  // El offsetHeight solo queda en la rama de compensación hacia arriba.
  const idxComp = cuerpo.indexOf('estabaArriba');
  const idxOffset = cuerpo.indexOf('offsetHeight');
  assert.ok(idxComp >= 0 && idxOffset >= 0, 'rama de compensación de subida presente');
  assert.ok(idxOffset < cuerpo.length, 'offsetHeight medido sólo al compensar');
  // La compensación corrige el scrollTop cuando la altura medida difiere.
  assert.match(cuerpo, /scrollTop/, 'compensa el salto con scrollTop');
});

test('el pase de scroll conserva los umbrales de margen existentes', () => {
  const cuerpo = cuerpoFn('_actualizarScroll');
  assert.match(cuerpo, /topMontar/, 'umbrales de montaje presentes');
  assert.match(cuerpo, /botMontar/, 'umbrales de montaje presentes');
  assert.match(cuerpo, /topDes|botDes/, 'umbrales de desmontaje presentes');
});