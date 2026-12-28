"""Captura visual antes/después de la GUI web sobre datos SINTÉTICOS aislados.

No toca el catálogo real ni los medios del usuario: construye un catálogo
temporal con fotos generadas con PIL (semilla fija, determinista). Levanta la
ventana real de Saturn (pywebview/WebView2) y, vía CDP (WebView2 con
--remote-debugging-port), produce por cada estado:

  * captura PNG del viewport (desktop 1360x860 y móvil 390x844 emulado);
  * volcado JSON de estilos computados de TODOS los elementos (~70 props),
    para diff determinista antes/después de un cambio de CSS.

El modo móvil se activa solo: mobile.js usa window.innerWidth <= 768 y la
emulación de métricas de dispositivo de CDP dispara ese umbral.

Uso:
    PYTHONPATH= .venv/Scripts/python.exe scripts/capture_gui_web.py \
        --salida C:/ruta/capturas --etiqueta antes

Artefactos generados en --salida:
    {etiqueta}_desktop.png / {etiqueta}_desktop.json
    {etiqueta}_movil.png   / {etiqueta}_movil.json
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import random
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

SEMILLA = 7
N_FOTOS = 14

# Props computadas que se vuelcan en el diff (longhands + comunes).
PROPS = [
    "display", "position", "visibility", "top", "right", "bottom", "left",
    "zIndex", "flexBasis", "flexDirection", "flexWrap", "flexGrow",
    "flexShrink", "justifyContent", "alignItems", "alignSelf",
    "justifyItems", "order", "gridTemplateColumns", "gridTemplateRows",
    "gridColumnStart", "gridColumnEnd", "gridRowStart", "gridRowEnd",
    "gap", "rowGap", "columnGap", "width", "height", "minWidth", "maxWidth",
    "minHeight", "maxHeight", "marginTop", "marginRight", "marginBottom",
    "marginLeft", "paddingTop", "paddingRight", "paddingBottom",
    "paddingLeft", "overflow", "overflowX", "overflowY", "color",
    "backgroundColor", "backgroundImage", "backgroundPosition",
    "backgroundSize", "fontSize", "fontFamily", "fontWeight", "lineHeight",
    "letterSpacing", "textAlign", "textTransform", "whiteSpace",
    "textOverflow", "borderTopWidth", "borderRightWidth",
    "borderBottomWidth", "borderLeftWidth", "borderTopStyle",
    "borderTopColor", "borderRightColor", "borderBottomColor",
    "borderLeftColor", "borderTopLeftRadius", "borderTopRightRadius",
    "borderBottomRightRadius", "borderBottomLeftRadius", "boxShadow",
    "opacity", "transform", "objectFit", "cursor", "outlineWidth",
    "outlineStyle", "outlineColor",
]

DUMP_JS = """
(() => {
  const PROPS = __PROPS__;
  const out = [];
  const els = document.querySelectorAll('body *');
  for (const el of els) {
    const cs = getComputedStyle(el);
    const rec = {
      tag: el.tagName,
      id: el.id || '',
      cls: (typeof el.className === 'string' ? el.className : ''),
      s: {}
    };
    for (const p of PROPS) rec.s[p] = cs.getPropertyValue(p);
    out.push(rec);
  }
  return JSON.stringify(out);
})()
""".replace("__PROPS__", json.dumps(PROPS))


def generar_jpeg(ruta: Path, semilla: int, ancho: int = 800) -> None:
    from PIL import Image, ImageDraw
    rng = random.Random(semilla)
    alto = int(ancho * 0.66)
    img = Image.new("RGB", (ancho, alto))
    d = ImageDraw.Draw(img)
    for _ in range(40):
        x0, y0 = rng.randrange(ancho), rng.randrange(alto)
        d.ellipse([x0, y0, x0 + rng.randrange(60, 300), y0 + rng.randrange(60, 300)],
                  fill=(rng.randrange(256), rng.randrange(256), rng.randrange(256)))
    img.save(ruta, "JPEG", quality=88)


def sembrar_catalogo(base: Path) -> None:
    """Catálogo temporal con fotos reales sintéticas (misma idea que el benchmark)."""
    from visionai.core.catalog import Catalog
    medios = base / "medios"
    medios.mkdir(parents=True, exist_ok=True)
    cat = Catalog(base / "catalog.db")
    with cat.transaccion_indexado():
        for i in range(N_FOTOS):
            p = medios / f"foto_{i:02d}.jpg"
            generar_jpeg(p, SEMILLA * 1000 + i)
            st = p.stat()
            cat.add_file(p, width=800, height=528, mtime=st.st_mtime,
                         hash=f"cap-hash-{i}", size=st.st_size)


def puerto_libre(inicio: int = 9300) -> int:
    import socket
    for p in range(inicio, inicio + 200):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    raise RuntimeError("no hay puerto libre")


class CDP:
    """Cliente mínimo de Chrome DevTools Protocol sobre websocket."""

    def __init__(self, ws_url: str):
        import websocket
        self._ws = websocket.create_connection(ws_url, timeout=30, suppress_origin=True)
        self._id = 0

    def cmd(self, metodo: str, **params):
        self._id += 1
        mid = self._id
        self._ws.send(json.dumps({"id": mid, "method": metodo, "params": params}))
        while True:
            msg = json.loads(self._ws.recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"{metodo}: {msg['error']}")
                return msg.get("result", {})

    def evaluar(self, expresion: str):
        r = self.cmd("Runtime.evaluate", expression=expresion,
                     returnByValue=True, awaitPromise=False)
        return r.get("result", {}).get("value")

    def esperar(self, expresion: str, timeout: float = 20.0, intervalo: float = 0.4):
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                if self.evaluar(expresion):
                    return True
            except Exception:
                pass
            time.sleep(intervalo)
        return False

    def cerrar(self):
        try:
            self._ws.close()
        except Exception:
            pass


def conectar_cdp(puerto: int, timeout: float = 30.0) -> CDP:
    import websocket  # noqa: F401  (falla pronto si falta el paquete)
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{puerto}/json/list", timeout=2) as r:
                targets = json.loads(r.read().decode())
            paginas = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
            if paginas:
                return CDP(paginas[0]["webSocketDebuggerUrl"])
        except Exception:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"CDP no disponible en el puerto {puerto}")


def capturar_estado(cdp: CDP, destino: Path, etiqueta: str, modo: str,
                    ancho: int, alto: int, movil: bool) -> None:
    if movil:
        cdp.cmd("Emulation.setDeviceMetricsOverride", width=ancho, height=alto,
                deviceScaleFactor=1, mobile=True)
        ok = cdp.esperar("document.body && document.body.classList.contains('modo-movil')", timeout=15)
        if not ok:
            print(f"AVISO: body.modo-movil no se activó en {ancho}x{alto}", file=sys.stderr)
    else:
        cdp.cmd("Emulation.setDeviceMetricsOverride", width=ancho, height=alto,
                deviceScaleFactor=1, mobile=False)
    # Asentar: imágenes completas + algo de tiempo para pintados asíncronos.
    cdp.esperar("Array.from(document.images).every(i => i.complete)", timeout=15)
    time.sleep(2.0)
    shot = cdp.cmd("Page.captureScreenshot", format="png")
    (destino / f"{etiqueta}_{modo}.png").write_bytes(base64.b64decode(shot["data"]))
    volcado = cdp.evaluar(DUMP_JS)
    if not volcado:
        raise RuntimeError(f"volcado vacío en modo {modo}")
    datos = json.loads(volcado)
    (destino / f"{etiqueta}_{modo}.json").write_text(
        json.dumps({"n_elementos": len(datos), "elementos": datos}, ensure_ascii=False),
        encoding="utf-8")
    print(f"  [{modo}] {len(datos)} elementos → {etiqueta}_{modo}.png/.json")
    if movil:
        cdp.cmd("Emulation.clearDeviceMetricsOverride")


def main() -> int:
    ap = argparse.ArgumentParser(prog="capture_gui_web")
    ap.add_argument("--salida", required=True, type=Path)
    ap.add_argument("--etiqueta", default="capture")
    ap.add_argument("--puerto-cdp", type=int, default=None)
    args = ap.parse_args()

    args.salida.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="saturn_capture_"))
    sembrar_catalogo(tmp)
    print(f"Catálogo sintético en {tmp}")

    puerto_cdp = args.puerto_cdp or puerto_libre()
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = (
        f"--remote-debugging-port={puerto_cdp}")

    import webview as webview_mod
    from visionai.gui_web import app as app_mod
    from visionai.gui_web.api import Api

    api_tmp = Api(catalogo=tmp / "catalog.db", salida=tmp)
    resultado = {"ok": False, "error": None}
    listo = threading.Event()

    def capturar():
        try:
            cdp = conectar_cdp(puerto_cdp)
            # Listo cuando el DOM principal esté pintado (app.js terminó el arranque).
            ok = cdp.esperar(
                "document.readyState === 'complete' && "
                "document.querySelectorAll('body *').length > 60", timeout=40)
            if not ok:
                raise RuntimeError("la UI no llegó a pintar (timeout)")
            time.sleep(1.0)
            capturar_estado(cdp, args.salida, args.etiqueta, "desktop", 1360, 860, movil=False)
            capturar_estado(cdp, args.salida, args.etiqueta, "movil", 390, 844, movil=True)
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
            hilo = threading.Thread(target=capturar, daemon=True)
            hilo.start()
            hilo.join(timeout=240)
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

    listo.wait(250)
    api_tmp.cerrar()
    if rc != 0 or not resultado["ok"]:
        print(f"FALLO: rc={rc} error={resultado['error']}", file=sys.stderr)
        return 1
    print(f"Capturas en {args.salida} ({args.etiqueta}_desktop.*, {args.etiqueta}_movil.*)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())