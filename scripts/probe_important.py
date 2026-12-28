"""Oracle empático de !important de mobile.css (estados desktop y móvil).

Por cada declaración con !important del archivo mobile.css la quita en vivo
(vía CSSOM), mide los estilos computados (~70 props) de todos los elementos
que matchea su selector y los compara contra el estado con el !important
puesto. Veredicto por declaración:

  safe            -> quitarla no cambia ningún estilo computado
  safe-sinomatch  -> el selector no matchea ningún elemento en ese estado
  carga           -> quitarla cambia estilos (se registra el primer diff)
  keep-pseudo     -> selector con pseudo-clases de estado (:hover/:active/...):
                     no evaluables en estado reposado, se conservan

Transiciones y animaciones se congelan durante la sonda para medir la cascada
final y no valores intermedios. Cada regla se restaura después de medirla y la
restauración se verifica; si la página queda contaminada la sonda aborta.

Uso:
    PYTHONPATH= .venv/Scripts/python.exe scripts/probe_important.py \
        --salida C:/ruta/salida
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))
sys.path.insert(0, str(RAIZ / "scripts"))

from capture_gui_web import (CDP, PROPS, conectar_cdp,  # noqa: E402
                             puerto_libre, sembrar_catalogo)

INIT_JS = """
(() => {
  const sheets = Array.from(document.styleSheets);
  let sheet = null;
  for (const s of sheets) {
    if ((s.href || '').indexOf('mobile.css') >= 0) { sheet = s; break; }
  }
  if (!sheet) return JSON.stringify({error: 'mobile.css no esta en document.styleSheets'});
  let rulesTop;
  try { rulesTop = sheet.cssRules; }
  catch (e) { return JSON.stringify({error: 'cssRules inaccesible: ' + e.message}); }
  let freeze = document.getElementById('imp-probe-freeze');
  if (!freeze) {
    freeze = document.createElement('style');
    freeze.id = 'imp-probe-freeze';
    freeze.textContent = '*,*::before,*::after{transition:none!important;animation:none!important}';
    document.head.appendChild(freeze);
  }
  const flat = [];
  const aplanar = (list) => {
    for (const r of list) {
      if (r.selectorText && r.style) flat.push(r);
      else if (r.cssRules) aplanar(r.cssRules);
    }
  };
  aplanar(rulesTop);
  window.__impProbe = {flat, PROPS: __PROPS__, cursor: 0, results: [], contaminada: false};
  return JSON.stringify({ok: true, nRules: flat.length});
})()
""".replace("__PROPS__", json.dumps(PROPS))

CHUNK_JS = """
(() => {
  const P = window.__impProbe;
  if (!P) return JSON.stringify({error: 'probe no inicializado'});
  const BATCH = 12;
  const snap = (els) => els.map(el => {
    const cs = getComputedStyle(el);
    return P.PROPS.map(p => cs.getPropertyValue(p));
  });
  const firstDiff = (a, b, els) => {
    for (let i = 0; i < a.length; i++) {
      for (let j = 0; j < a[i].length; j++) {
        if (a[i][j] !== b[i][j]) {
          const el = els[i];
          return {idx: i, tag: el.tagName, id: el.id || '',
                  cls: (typeof el.className === 'string' ? el.className : '').slice(0, 60),
                  prop: P.PROPS[j], antes: a[i][j], despues: b[i][j]};
        }
      }
    }
    return null;
  };
  const PSEUDO = /:(hover|active|focus|focus-within|focus-visible|checked|disabled)\\b/;
  const desde = P.results.length;
  let procesadas = 0;
  while (P.cursor < P.flat.length && procesadas < BATCH && !P.contaminada) {
    const rule = P.flat[P.cursor];
    const orig = rule.cssText;
    const open = orig.indexOf('{');
    const close = orig.lastIndexOf('}');
    if (open < 0 || close < 0) { P.cursor++; procesadas++; continue; }
    const body = orig.slice(open + 1, close);
    const parts = body.split(';');
    const imps = [];
    for (let i = 0; i < parts.length; i++) {
      const t = parts[i].trim();
      if (!t || t.indexOf(':') < 0) continue;
      if (/!\\s*important/i.test(t)) {
        imps.push({i, prop: t.slice(0, t.indexOf(':')).trim().toLowerCase()});
      }
    }
    if (!imps.length) { P.cursor++; procesadas++; continue; }
    const sel = rule.selectorText;
    const importantProps = imps.map(x => x.prop);
    const pseudo = PSEUDO.test(sel);
    let matched = [];
    if (!pseudo) {
      try { matched = Array.from(document.querySelectorAll(sel)); } catch (e) { matched = []; }
    }
    for (let di = 0; di < imps.length; di++) {
      const rec = {ri: P.cursor, sel: sel.replace(/\\s+/g, ' ').trim(),
                   prop: imps[di].prop, declIdx: di, importantProps};
      if (pseudo) { rec.verdict = 'keep-pseudo'; P.results.push(rec); continue; }
      if (!matched.length) { rec.verdict = 'safe-sinomatch'; P.results.push(rec); continue; }
      try {
        const s1 = snap(matched);
        const modParts = parts.slice();
        modParts[imps[di].i] = parts[imps[di].i].replace(/!\\s*important/gi, '');
        rule.cssText = orig.slice(0, open + 1) + modParts.join(';') + orig.slice(close);
        void document.documentElement.offsetHeight;
        if (rule.selectorText !== sel) throw new Error('selector alterado al reasignar cssText');
        const s2 = snap(matched);
        rule.cssText = orig;
        void document.documentElement.offsetHeight;
        const s3 = snap(matched);
        if (JSON.stringify(s1) !== JSON.stringify(s3)) {
          P.contaminada = true;
          rec.verdict = 'abortada';
          P.results.push(rec);
          continue;
        }
        const d = firstDiff(s1, s2, matched);
        rec.verdict = d ? 'carga' : 'safe';
        if (d) rec.diff = d;
      } catch (e) {
        rec.verdict = 'error';
        rec.error = String(e && e.message || e);
        try { rule.cssText = orig; } catch (e2) { P.contaminada = true; }
      }
      P.results.push(rec);
    }
    P.cursor++;
    procesadas++;
  }
  return JSON.stringify({done: P.cursor >= P.flat.length,
                         contaminada: P.contaminada,
                         batch: P.results.slice(desde)});
})()
"""

CLEANUP_JS = """
(() => {
  const f = document.getElementById('imp-probe-freeze');
  if (f) f.remove();
  delete window.__impProbe;
  return 'ok';
})()
"""


def sondear_estado(cdp: CDP, modo: str) -> dict:
    r0 = json.loads(cdp.evaluar(INIT_JS))
    if r0.get("error"):
        raise RuntimeError(f"[{modo}] {r0['error']}")
    n_rules = r0["nRules"]
    print(f"  [{modo}] {n_rules} rules con estilo; sondeando...")
    todos = []
    while True:
        r = json.loads(cdp.evaluar(CHUNK_JS))
        if r.get("error"):
            raise RuntimeError(f"[{modo}] {r['error']}")
        todos.extend(r["batch"])
        if r.get("contaminada"):
            raise RuntimeError(f"[{modo}] página contaminada: la sonda aborta")
        if r["done"]:
            break
    n = {}
    for rec in todos:
        n[rec["verdict"]] = n.get(rec["verdict"], 0) + 1
    print(f"  [{modo}] {len(todos)} declarations important -> {n}")
    return {"n_rules": n_rules, "results": todos}


def main() -> int:
    ap = argparse.ArgumentParser(prog="probe_important")
    ap.add_argument("--salida", required=True, type=Path)
    ap.add_argument("--puerto-cdp", type=int, default=None)
    args = ap.parse_args()

    args.salida.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="saturn_probe_"))
    sembrar_catalogo(tmp)
    print(f"Catálogo sintético en {tmp}")

    puerto_cdp = args.puerto_cdp or puerto_libre()
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = (
        f"--remote-debugging-port={puerto_cdp} --allow-file-access-from-files")

    import webview as webview_mod
    from visionai.gui_web import app as app_mod
    from visionai.gui_web.api import Api

    api_tmp = Api(catalogo=tmp / "catalog.db", salida=tmp)
    resultado = {"ok": False, "error": None}
    listo = threading.Event()

    def sonda():
        try:
            cdp = conectar_cdp(puerto_cdp)
            cdp._ws.settimeout(120)
            ok = cdp.esperar(
                "document.readyState === 'complete' && "
                "document.querySelectorAll('body *').length > 60", timeout=40)
            if not ok:
                raise RuntimeError("la UI no llegó a pintar (timeout)")
            time.sleep(1.5)
            cdp.cmd("Emulation.setDeviceMetricsOverride", width=1360, height=860,
                    deviceScaleFactor=1, mobile=False)
            time.sleep(1.0)
            resultado["desktop"] = sondear_estado(cdp, "desktop")
            cdp.cmd("Emulation.setDeviceMetricsOverride", width=390, height=844,
                    deviceScaleFactor=1, mobile=True)
            ok = cdp.esperar(
                "document.body && document.body.classList.contains('modo-movil')",
                timeout=15)
            if not ok:
                print("AVISO: body.modo-movil no se activó", file=sys.stderr)
            cdp.esperar("Array.from(document.images).every(i => i.complete)", timeout=15)
            time.sleep(1.5)
            resultado["movil"] = sondear_estado(cdp, "movil")
            cdp.evaluar(CLEANUP_JS)
            cdp.cerrar()
            resultado["ok"] = True
        except Exception as exc:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            resultado["error"] = str(exc)
        finally:
            listo.set()

    start_real = webview_mod.start
    create_real = webview_mod.create_window
    ventana = {}

    def create_patched(*a, **kw):
        w = create_real(*a, **kw)
        ventana["w"] = w
        return w

    def start_patched(**kw):
        def inicial():
            hilo = threading.Thread(target=sonda, daemon=True)
            hilo.start()
            hilo.join(timeout=600)
            try:
                ventana["w"].destroy()
            except Exception:
                pass
        return start_real(inicial, **kw)

    from unittest.mock import patch
    with (patch.object(app_mod, "Api", return_value=api_tmp),
          patch.object(webview_mod, "create_window", side_effect=create_patched),
          patch.object(webview_mod, "start", side_effect=start_patched)):
        rc = app_mod.main([])

    listo.wait(650)
    api_tmp.cerrar()
    if rc != 0 or not resultado["ok"]:
        print(f"FALLO: rc={rc} error={resultado['error']}", file=sys.stderr)
        return 1
    ruta = args.salida / "imp_oracle.json"
    ruta.write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Oracle en {ruta}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())