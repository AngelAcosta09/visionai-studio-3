'use strict';
const { readFileSync } = require('node:fs');
const { join } = require('node:path');

const WEB_DIR = join(__dirname, '../src/visionai/gui_web/web');

/**
 * Devuelve el bundle ejecutable de `app.js` junto con sus módulos core
 * (`js/vistas_secundarias.js` y `js/visor.js`) en el mismo orden en que los
 * carga `index.html`, para tests Node `vm.runInContext`.
 */
function leerAppBundle() {
  const partes = [
    readFileSync(join(WEB_DIR, 'app.js'), 'utf8'),
    readFileSync(join(WEB_DIR, 'js/vistas_secundarias.js'), 'utf8').replace(/^"use strict";\s*/, ''),
    readFileSync(join(WEB_DIR, 'js/visor.js'), 'utf8').replace(/^"use strict";\s*/, ''),
  ];
  return partes.join('\n\n');
}

module.exports = { leerAppBundle, WEB_DIR };
