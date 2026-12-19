"""Operaciones Win32 sin sustituir el WndProc gestionado por WinForms."""
import ctypes
from ctypes import wintypes
import sys


def maximizada(hwnd: int) -> bool:
    return bool(ctypes.windll.user32.IsZoomed(wintypes.HWND(hwnd)))


def enviar_wm_close(hwnd: int) -> bool:
    """Encola WM_CLOSE para ejecutar la limpieza normal en el hilo de UI."""
    if sys.platform != "win32" or not hwnd:
        return False
    return bool(ctypes.windll.user32.PostMessageW(wintypes.HWND(hwnd), 0x0010, 0, 0))