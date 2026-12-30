"""Controlador nativo de HyperGlass GPU (`rf-glass`) para la ventana de Saturn en Windows.

Acopla el motor `rf-glass` compilado en `visionai_rust` (Direct3D 11 + DirectComposition
`topmost = false` + captura de escritorio en vivo con exclusión por sesión en Win11 24H2+/26H2)
detrás de `pywebview` / WebView2, haciendo transparente el lienzo de WebView2 y restaurándolo
limpiamente cuando el usuario cambia a otro tema o cierra la aplicación.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import sys
import threading
import time

_log = logging.getLogger(__name__)

_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_BORDER_COLOR = 34
_DWMWA_CAPTION_COLOR = 35
_DWMWA_TEXT_COLOR = 36
_DWMWA_SYSTEMBACKDROP_TYPE = 38

_DWMSBT_AUTO = 0
_DWMSBT_NONE = 1
_DWMSBT_TRANSIENTWINDOW = 3  # Acrylic nativo de Windows 11 (respaldo si D3D11/WGC falla)


class _MARGINS(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


def _rust_mod():
    if sys.platform != "win32":
        return None
    try:
        import visionai_rust  # type: ignore[import-not-found]
        if hasattr(visionai_rust, "hyperglass_attach") and visionai_rust.hyperglass_available():
            return visionai_rust
    except Exception:
        pass
    return None


def disponible() -> bool:
    """Devuelve True si el motor nativo HyperGlass GPU está compilado y disponible en Windows."""
    return _rust_mod() is not None


def _hex_a_rgb(hex_rgb: str, default: tuple[int, int, int] = (26, 22, 38)) -> tuple[int, int, int]:
    try:
        s = str(hex_rgb or "").strip().lstrip("#")
        if len(s) == 6:
            return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        pass
    return default


def _rgb_a_colorref(r: int, g: int, b: int) -> int:
    return ((b & 0xFF) << 16) | ((g & 0xFF) << 8) | (r & 0xFF)


class HyperGlassController:
    """Gestiona el ciclo de vida del cristal óptico GPU en una ventana `pywebview`."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._activo = False
        self._motor = "off"  # "off" | "rf-glass" | "acrylic"
        self._oscuro = True
        self._hwnd = 0
        self._borderless = False
        self._mantener_borderless = False
        self._look = (52.0, 50.0, 67.0, 62.0)

    @property
    def activo(self) -> bool:
        return self._activo

    @property
    def motor(self) -> str:
        return self._motor

    @staticmethod
    def _obtener_form_y_hwnd(win) -> tuple[object | None, int]:
        if win is None or sys.platform != "win32":
            return None, 0
        bv = getattr(win, "native", None)
        if bv is None:
            try:
                from webview.platforms.winforms import BrowserView
                uid = getattr(win, "uid", None)
                if uid is not None:
                    bv = BrowserView.instances.get(uid)
            except Exception:
                bv = None
        if bv is None:
            return None, 0
        try:
            handle = getattr(bv, "Handle", None)
            hwnd = handle.ToInt64() if hasattr(handle, "ToInt64") else int(handle or 0)
            return bv, int(hwnd)
        except Exception:
            return bv, 0

    @staticmethod
    def _configurar_webview_transparencia(
        bv,
        transparente: bool,
        fallback_hex: str = "#1A1626",
        hwnd: int = 0,
        borderless_fn=None,
    ) -> tuple[bool, bool]:
        if bv is None:
            return False, False
        try:
            from System.Drawing import Color  # type: ignore[import-not-found]
            from System import Func, Object  # type: ignore[import-not-found]
        except Exception as exc:
            _log.debug("hyperglass: CLR/WinForms no disponible: %s", exc)
            return False, False

        r, g, b = _hex_a_rgb(fallback_hex)

        def _aplicar_en_ui():
            browser = getattr(bv, "browser", None)
            wv = getattr(browser, "webview", None) if browser is not None else None
            if transparente:
                bv.BackColor = Color.Black
                if wv is not None:
                    wv.BackColor = Color.Black
                    wv.DefaultBackgroundColor = Color.Transparent
            else:
                col = Color.FromArgb(255, r, g, b)
                bv.BackColor = col
                if wv is not None:
                    wv.BackColor = col
                    wv.DefaultBackgroundColor = col
            bl_ok = False
            if borderless_fn is not None and hwnd:
                try:
                    bl_ok = bool(borderless_fn(hwnd, bool(transparente)))
                except Exception as exc:
                    _log.debug("hyperglass_set_borderless falló: %s", exc)
            return bl_ok

        try:
            if getattr(bv, "InvokeRequired", False):
                res = bv.Invoke(Func[Object](_aplicar_en_ui))
            else:
                res = _aplicar_en_ui()
            return True, bool(res)
        except Exception as exc:
            _log.warning("hyperglass: no se pudo ajustar transparencia de WebView2: %s", exc)
            return False, False

    @staticmethod
    def _aplicar_dwm(hwnd: int, activo: bool, oscuro: bool, motor: str) -> bool:
        if not hwnd or sys.platform != "win32":
            return False
        try:
            dwm = ctypes.windll.dwmapi
            hw = ctypes.c_void_p(hwnd)
            if activo:
                margins = _MARGINS(-1, -1, -1, -1)
                hr_ext = int(dwm.DwmExtendFrameIntoClientArea(hw, ctypes.byref(margins)))
                backdrop = ctypes.c_int(_DWMSBT_TRANSIENTWINDOW if motor == "acrylic" else _DWMSBT_NONE)
                hr_bd = int(dwm.DwmSetWindowAttribute(
                    hw, _DWMWA_SYSTEMBACKDROP_TYPE, ctypes.byref(backdrop), ctypes.sizeof(backdrop)
                ))
                dark_val = ctypes.c_int(1 if oscuro else 0)
                dwm.DwmSetWindowAttribute(hw, _DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(dark_val), ctypes.sizeof(dark_val))
                cap_col = ctypes.c_int(_rgb_a_colorref(22, 22, 26) if oscuro else _rgb_a_colorref(240, 240, 243))
                bd_col = ctypes.c_int(_rgb_a_colorref(42, 42, 48) if oscuro else _rgb_a_colorref(214, 214, 220))
                tx_col = ctypes.c_int(0x00FFFFFF if oscuro else _rgb_a_colorref(24, 24, 28))
                dwm.DwmSetWindowAttribute(hw, _DWMWA_CAPTION_COLOR, ctypes.byref(cap_col), ctypes.sizeof(cap_col))
                dwm.DwmSetWindowAttribute(hw, _DWMWA_BORDER_COLOR, ctypes.byref(bd_col), ctypes.sizeof(bd_col))
                dwm.DwmSetWindowAttribute(hw, _DWMWA_TEXT_COLOR, ctypes.byref(tx_col), ctypes.sizeof(tx_col))
                if motor == "acrylic":
                    return hr_ext == 0 and hr_bd == 0
                return hr_ext == 0
            else:
                margins = _MARGINS(0, 0, 0, 0)
                hr_ext = int(dwm.DwmExtendFrameIntoClientArea(hw, ctypes.byref(margins)))
                backdrop = ctypes.c_int(_DWMSBT_AUTO)
                dwm.DwmSetWindowAttribute(hw, _DWMWA_SYSTEMBACKDROP_TYPE, ctypes.byref(backdrop), ctypes.sizeof(backdrop))
                return hr_ext == 0
        except Exception as exc:
            _log.debug("hyperglass: error aplicando atributos DWM: %s", exc)
            return False

    def set_look(self, frost: float, tint: float, refraction: float, saturation: float) -> dict:
        def _clamp(v, d):
            try:
                f = float(v)
                return max(0.0, min(100.0, f)) if f == f else d
            except (TypeError, ValueError):
                return d

        f = _clamp(frost, 52.0)
        t = _clamp(tint, 50.0)
        r = _clamp(refraction, 67.0)
        s = _clamp(saturation, 62.0)
        self._look = (f, t, r, s)
        rm = _rust_mod()
        if rm is not None:
            try:
                rm.hyperglass_set_look(f, t, r, s)
                return {"ok": True, "frost": f, "tint": t, "refraction": r, "saturation": s}
            except Exception as exc:
                _log.warning("hyperglass_set_look falló: %s", exc)
        return {"ok": False, "frost": f, "tint": t, "refraction": r, "saturation": s}

    def activar(self, win, oscuro: bool = True, params: dict | None = None) -> dict:
        if sys.platform != "win32":
            return {"ok": False, "activo": False, "motor": "css", "estado": "off", "modo_captura": "off"}
        if isinstance(params, dict):
            self.set_look(
                params.get("frost", self._look[0]),
                params.get("tint", self._look[1]),
                params.get("refraction", self._look[2]),
                params.get("saturation", self._look[3]),
            )
        bv, hwnd = self._obtener_form_y_hwnd(win)
        if not hwnd or bv is None:
            return {"ok": False, "activo": False, "motor": "css", "estado": "sin_ventana", "modo_captura": "off"}

        rm = _rust_mod()
        with self._lock:
            oscuro_b = bool(oscuro)
            # Ya acoplado al mismo HWND: solo alternar modo oscuro/claro sin parpadeo
            if self._activo and self._hwnd == hwnd and self._motor == "rf-glass" and rm is not None:
                try:
                    rm.hyperglass_set_dark(hwnd, oscuro_b)
                    rm.hyperglass_shown(hwnd)
                    self._oscuro = oscuro_b
                    self._aplicar_dwm(hwnd, True, oscuro_b, "rf-glass")
                    st = rm.hyperglass_state(hwnd)
                    if not st.startswith("failed"):
                        return {
                            "ok": True,
                            "activo": True,
                            "motor": "rf-glass",
                            "estado": st,
                            "modo_captura": rm.hyperglass_capture_mode(),
                            "barra_cristal": self._borderless,
                        }
                except Exception as exc:
                    _log.warning("hyperglass set_dark falló: %s", exc)

            bl_fn = getattr(rm, "hyperglass_set_borderless", None) if rm is not None else None
            ok_tr, bl_ok = self._configurar_webview_transparencia(bv, True, hwnd=hwnd, borderless_fn=bl_fn)
            if not ok_tr:
                return {"ok": False, "activo": False, "motor": "css", "estado": "webview_opaco", "modo_captura": "off", "barra_cristal": False}

            if rm is not None:
                try:
                    if self._hwnd and self._hwnd != hwnd:
                        rm.hyperglass_detach(self._hwnd)
                    self._aplicar_dwm(hwnd, True, oscuro_b, "rf-glass")
                    rm.hyperglass_set_look(*self._look)
                    rm.hyperglass_attach(hwnd, oscuro_b)
                    rm.hyperglass_shown(hwnd)
                    st = rm.hyperglass_state(hwnd)
                    # Espera breve (máx. 200 ms) para detectar fallo inmediato o transición a running
                    for _ in range(8):
                        if st == "running" or st.startswith("failed"):
                            break
                        time.sleep(0.025)
                        st = rm.hyperglass_state(hwnd)
                    if not st.startswith("failed"):
                        self._activo = True
                        self._motor = "rf-glass"
                        self._oscuro = oscuro_b
                        self._hwnd = hwnd
                        self._borderless = bool(bl_ok)
                        return {
                            "ok": True,
                            "activo": True,
                            "motor": "rf-glass",
                            "estado": st,
                            "modo_captura": rm.hyperglass_capture_mode(),
                            "barra_cristal": self._borderless,
                        }
                    _log.warning("rf-glass falló (%s); usando respaldo Acrylic nativo de Windows 11", st)
                    rm.hyperglass_detach(hwnd)
                except Exception as exc:
                    _log.warning("rf-glass lanzó excepción (%s); usando respaldo Acrylic", exc)

            # Respaldo nativo Windows 11 Acrylic si no hubo GPU D3D11/WGC disponible.
            # Si DWM también lo rechaza (Windows 10, RDP o compositor sin soporte),
            # restaurar la ventana opaca y devolver modo CSS explícito.
            ok_dwm = self._aplicar_dwm(hwnd, True, oscuro_b, "acrylic")
            if not ok_dwm:
                _log.warning("hyperglass: DWM rechazó el respaldo Acrylic; restaurando ventana opaca y modo CSS")
                self._aplicar_dwm(hwnd, False, oscuro_b, "off")
                fallback_hex = "#14161D" if oscuro_b else "#ECEFF6"
                self._configurar_webview_transparencia(
                    bv, False, fallback_hex, hwnd=hwnd, borderless_fn=bl_fn if bl_ok else None
                )
                self._activo = False
                self._motor = "off"
                self._hwnd = 0
                self._borderless = False
                return {
                    "ok": False,
                    "activo": False,
                    "motor": "css",
                    "estado": "failed_dwm",
                    "modo_captura": "off",
                    "barra_cristal": False,
                }
            self._activo = True
            self._motor = "acrylic"
            self._oscuro = oscuro_b
            self._hwnd = hwnd
            self._borderless = bool(bl_ok)
            return {
                "ok": True,
                "activo": True,
                "motor": "acrylic",
                "estado": "running",
                "modo_captura": "dwm",
                "barra_cristal": self._borderless,
            }

    def activar_barra_integrada(self, win) -> bool:
        """Extiende el área cliente hasta y = 0 (WM_NCCALCSIZE = 0) para TODOS los temas,
        eliminando la barra nativa plana que corta el fondo del tema mientras conserva
        esquinas redondeadas de Win11, sombra DWM y Snap nativo."""
        if sys.platform != "win32":
            return False
        rm = _rust_mod()
        bl_fn = getattr(rm, "hyperglass_set_borderless", None) if rm is not None else None
        if bl_fn is None:
            return False
        bv, hwnd = self._obtener_form_y_hwnd(win)
        if not hwnd or bv is None:
            return False

        def _aplicar():
            try:
                return bool(bl_fn(hwnd, True))
            except Exception as exc:
                _log.debug("activar_barra_integrada falló: %s", exc)
                return False

        ok = False
        try:
            if getattr(bv, "InvokeRequired", False):
                from System import Func, Object  # type: ignore[import-not-found]
                ok = bool(bv.Invoke(Func[Object](_aplicar)))
            else:
                ok = _aplicar()
        except Exception as exc:
            _log.debug("activar_barra_integrada Invoke falló: %s", exc)
            ok = False

        if ok:
            with self._lock:
                self._borderless = True
                self._mantener_borderless = True
        return ok

    def desactivar(self, win, fallback_hex: str = "#1A1626") -> dict:
        bv, hwnd = self._obtener_form_y_hwnd(win)
        rm = _rust_mod()
        bl_fn = getattr(rm, "hyperglass_set_borderless", None) if rm is not None else None
        with self._lock:
            target_hwnd = self._hwnd or hwnd
            if rm is not None and target_hwnd:
                try:
                    rm.hyperglass_detach(target_hwnd)
                except Exception:
                    pass
            if target_hwnd:
                self._aplicar_dwm(target_hwnd, False, self._oscuro, "off")
            quitar_bl = self._borderless and not self._mantener_borderless
            if bv is not None:
                self._configurar_webview_transparencia(
                    bv, False, fallback_hex, hwnd=target_hwnd, borderless_fn=bl_fn if quitar_bl else None
                )
            self._activo = False
            self._motor = "off"
            self._hwnd = 0
            self._borderless = self._mantener_borderless
        return {
            "ok": True, "activo": False, "motor": "off", "estado": "off",
            "modo_captura": "off", "barra_cristal": self._borderless,
        }

    def set_lens(
        self,
        slot: int,
        key: int,
        rect: list[float] | tuple[float, ...] | None,
        clip: list[float] | tuple[float, ...] | None,
        radius: float,
        vw: float,
        vh: float,
        animate: bool = True,
    ) -> dict:
        if not self._activo or self._motor != "rf-glass" or not self._hwnd:
            return {"ok": False, "activo": False}
        rm = _rust_mod()
        if rm is None:
            return {"ok": False, "activo": False}
        slot_u8 = max(0, min(7, int(slot)))
        try:
            if not rect or len(rect) < 4:
                rm.hyperglass_clear_lens(self._hwnd, slot_u8, bool(animate))
                return {"ok": True, "cleared": True}
            # Convertir CSS px -> píxeles exactos del área cliente (funciona a cualquier DPI/zoom)
            cr = wintypes.RECT()
            ok_cr = ctypes.windll.user32.GetClientRect(ctypes.c_void_p(self._hwnd), ctypes.byref(cr))
            cw = float(max(1, cr.right - cr.left)) if ok_cr else float(vw or 1.0)
            ch = float(max(1, cr.bottom - cr.top)) if ok_cr else float(vh or 1.0)
            sx = (cw / float(vw)) if (vw and float(vw) > 0) else 1.0
            sy = (ch / float(vh)) if (vh and float(vh) > 0) else 1.0

            x, y, w, h = (float(rect[0]) * sx, float(rect[1]) * sy, float(rect[2]) * sx, float(rect[3]) * sy)
            if clip and len(clip) >= 4:
                cx, cy, cw2, ch2 = (float(clip[0]) * sx, float(clip[1]) * sy, float(clip[2]) * sx, float(clip[3]) * sy)
            else:
                cx, cy, cw2, ch2 = (0.0, 0.0, cw, ch)
            rad = max(0.0, float(radius) * sx)
            key_u64 = int(key) & 0xFFFFFFFFFFFFFFFF
            rm.hyperglass_set_lens(
                self._hwnd, slot_u8, key_u64,
                x, y, w, h,
                cx, cy, cw2, ch2,
                rad, bool(animate),
            )
            return {"ok": True}
        except Exception as exc:
            _log.debug("hyperglass_set_lens falló: %s", exc)
            return {"ok": False, "mensaje": str(exc)}

    def estado(self) -> dict:
        rm = _rust_mod()
        st = "off"
        modo = "off"
        activo = self._activo
        motor = self._motor
        if rm is not None and self._hwnd and self._motor == "rf-glass":
            try:
                st = rm.hyperglass_state(self._hwnd)
                modo = rm.hyperglass_capture_mode()
                if str(st).startswith("failed"):
                    activo = False
                    motor = "css"
            except Exception:
                pass
        elif self._motor == "acrylic":
            st = "running"
            modo = "dwm"
        return {
            "ok": True,
            "disponible": rm is not None,
            "activo": activo,
            "motor": motor,
            "estado": st,
            "modo_captura": modo,
            "barra_cristal": self._borderless if activo else False,
        }

    def cerrar(self) -> None:
        rm = _rust_mod()
        with self._lock:
            hwnd = self._hwnd
            self._activo = False
            self._motor = "off"
            self._hwnd = 0
            self._borderless = False
        if rm is not None and hwnd:
            try:
                rm.hyperglass_detach(hwnd)
            except Exception:
                pass
