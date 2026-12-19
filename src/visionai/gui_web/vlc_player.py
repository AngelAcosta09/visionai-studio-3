"""Reproducción libVLC dentro de HTML mediante fotogramas JPEG en loopback.

La API web debe resolver el id en el catálogo, validar que sea vídeo y pasar
sólo esa ruta a ``open``; no exponer nunca rutas arbitrarias desde JavaScript.
No se crean ventanas nativas VLC, por lo que HTML conserva sus controles y
superposiciones. ``frame_url`` es una imagen JPEG sin caché, no un stream.
Métodos y resultados son serializables para envolver en la API de pywebview.
"""
from __future__ import annotations

import ctypes
from ctypes import c_char_p, c_int, c_uint, c_void_p, POINTER
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import os
from pathlib import Path
import secrets
import threading


class VlcUnavailable(RuntimeError):
    """libVLC no está disponible o no es compatible con este Python."""


def _find_libvlc():
    if os.name != 'nt':
        raise VlcUnavailable('Esta integración libVLC está disponible para Windows.')
    candidates = [Path(os.environ.get(key, default)) / 'VideoLAN' / 'VLC' / 'libvlc.dll'
                  for key, default in [('ProgramFiles', 'C:/Program Files'),
                                       ('ProgramFiles(x86)', 'C:/Program Files (x86)')]]
    for path in candidates:
        if path.is_file():
            return path
    raise VlcUnavailable('No se encontró libVLC. Instala VLC de la misma arquitectura que Python.')


def _function(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.restype = result
    fn.argtypes = list(args)
    return fn


# libVLC usa cdecl; conservar referencias a callbacks hasta destruir el player.
_LOCK = ctypes.CFUNCTYPE(c_void_p, c_void_p, POINTER(c_void_p))
_UNLOCK = ctypes.CFUNCTYPE(None, c_void_p, c_void_p, POINTER(c_void_p))
_DISPLAY = ctypes.CFUNCTYPE(None, c_void_p, c_void_p)
_FORMAT = ctypes.CFUNCTYPE(c_uint, POINTER(c_void_p), c_void_p, POINTER(c_uint),
                            POINTER(c_uint), POINTER(c_uint), POINTER(c_uint))
_CLEANUP = ctypes.CFUNCTYPE(None, c_void_p)


class VlcPlayer:
    """Un reproductor por ventana; todos los tiempos se expresan en milisegundos."""

    def __init__(self, libvlc_path=None):
        path = Path(libvlc_path) if libvlc_path is not None else _find_libvlc()
        if not path.is_file():
            raise VlcUnavailable(f'No existe libVLC: {path}')
        self._dll_dir = None
        self._instance = self._player = None
        self._server = None
        self._token = None
        self._frame_lock = threading.Lock()
        self._control_lock = threading.RLock()
        self._raw = None
        self._jpeg = None
        self._serial = 0
        self._encoded_serial = -1
        self._buffer = None
        self._size = (0, 0)
        self._source_size = (0, 0)
        self._desired_volume = None
        self._desired_mute = None
        self._starting = False
        self._closed = False
        try:
            if os.name == 'nt':
                self._dll_dir = os.add_dll_directory(str(path.parent))
            self._lib = ctypes.CDLL(str(path))
            self._bind()
            args = (b'--quiet', b'--no-video-title-show', b'--no-volume-save')
            self._instance = self._new(len(args), (c_char_p * len(args))(*args))
            if not self._instance:
                raise VlcUnavailable('No se pudo inicializar libVLC.')
            self._player = self._player_new(self._instance)
            if not self._player:
                raise VlcUnavailable('No se pudo crear el reproductor libVLC.')
            self._cb_lock = _LOCK(self._lock_video)
            self._cb_unlock = _UNLOCK(self._unlock_video)
            self._cb_display = _DISPLAY(lambda _opaque, _picture: None)
            self._cb_format = _FORMAT(self._format_video)
            self._cb_cleanup = _CLEANUP(lambda _opaque: None)
            self._set_callbacks(self._player, self._cb_lock, self._cb_unlock, self._cb_display, None)
            self._set_format_callbacks(self._player, self._cb_format, self._cb_cleanup)
        except Exception as exc:
            self.close()
            if isinstance(exc, VlcUnavailable):
                raise
            raise VlcUnavailable(f'No se pudo cargar libVLC ({exc}). Verifica que VLC y Python tengan la misma arquitectura.') from exc

    def _bind(self):
        l = self._lib
        self._new = _function(l, 'libvlc_new', c_void_p, c_int, POINTER(c_char_p))
        self._release = _function(l, 'libvlc_release', None, c_void_p)
        self._player_new = _function(l, 'libvlc_media_player_new', c_void_p, c_void_p)
        self._player_release = _function(l, 'libvlc_media_player_release', None, c_void_p)
        self._media_new = _function(l, 'libvlc_media_new_path', c_void_p, c_void_p, c_char_p)
        self._media_release = _function(l, 'libvlc_media_release', None, c_void_p)
        self._set_media = _function(l, 'libvlc_media_player_set_media', None, c_void_p, c_void_p)
        self._play = _function(l, 'libvlc_media_player_play', c_int, c_void_p)
        self._pause = _function(l, 'libvlc_media_player_set_pause', None, c_void_p, c_int)
        self._stop = _function(l, 'libvlc_media_player_stop', None, c_void_p)
        self._state = _function(l, 'libvlc_media_player_get_state', c_int, c_void_p)
        self._time = _function(l, 'libvlc_media_player_get_time', ctypes.c_longlong, c_void_p)
        self._length = _function(l, 'libvlc_media_player_get_length', ctypes.c_longlong, c_void_p)
        self._set_time = _function(l, 'libvlc_media_player_set_time', None, c_void_p, ctypes.c_longlong)
        self._set_volume = _function(l, 'libvlc_audio_set_volume', c_int, c_void_p, c_int)
        self._get_volume = _function(l, 'libvlc_audio_get_volume', c_int, c_void_p)
        self._set_mute = _function(l, 'libvlc_audio_set_mute', None, c_void_p, c_int)
        self._get_mute = _function(l, 'libvlc_audio_get_mute', c_int, c_void_p)
        self._video_size = _function(l, 'libvlc_video_get_size', c_int, c_void_p, c_uint, POINTER(c_uint), POINTER(c_uint))
        self._set_callbacks = _function(l, 'libvlc_video_set_callbacks', None, c_void_p, _LOCK, _UNLOCK, _DISPLAY, c_void_p)
        self._set_format_callbacks = _function(l, 'libvlc_video_set_format_callbacks', None, c_void_p, _FORMAT, _CLEANUP)

    def _format_video(self, opaque, chroma, width, height, pitches, lines):
        try:
            w, h = width[0], height[0]
            if not w or not h:
                return 0
            source_size = (w, h)
            # Limitar resolución y mantener proporciones, para no saturar el puente.
            scale = min(1.0, 1280 / w, 720 / h)
            w, h = max(1, round(w * scale)), max(1, round(h * scale))
            pitch = ((w * 4 + 31) // 32) * 32
            ctypes.memmove(chroma, b'RV32', 4)
            width[0], height[0], pitches[0], lines[0] = w, h, pitch, h
            with self._frame_lock:
                self._buffer = ctypes.create_string_buffer(pitch * h + 32)
                address = (ctypes.addressof(self._buffer) + 31) & ~31
                self._address, self._pitch, self._size = address, pitch, (w, h)
                self._source_size = source_size
                self._raw = self._jpeg = None
            return 1
        except Exception:
            return 0

    def _lock_video(self, opaque, planes):
        self._frame_lock.acquire()
        planes[0] = self._address
        return None

    def _unlock_video(self, opaque, picture, planes):
        try:
            self._raw = ctypes.string_at(self._address, self._pitch * self._size[1])
            self._serial += 1
        finally:
            self._frame_lock.release()

    def _image(self):
        # Pillow encode outside the decoder callback; never retain VLC's buffer.
        with self._frame_lock:
            if self._raw is None:
                return None
            if self._jpeg is not None and self._encoded_serial == self._serial:
                return self._jpeg
            raw, size, pitch, serial, source_size = self._raw, self._size, self._pitch, self._serial, self._source_size
        from PIL import Image
        image = Image.frombytes('RGB', size, raw, 'raw', 'BGRX', pitch, 1)
        # libVLC puede entregar altura alineada, no la altura visible (240→256).
        # La consulta del tamaño visible ocurre fuera del callback del decodificador.
        with self._control_lock:
            if self._player and not self._closed:
                visible_w, visible_h = c_uint(), c_uint()
                if self._video_size(self._player, 0, ctypes.byref(visible_w), ctypes.byref(visible_h)) == 0:
                    vw, vh = visible_w.value, visible_h.value
                    if vw and vh and all(source_size):
                        # El formato puede venir alineado (1080 -> 1088). El
                        # buffer ya fue escalado: recortar en esa escala y luego
                        # ajustar usando la geometría visible, no la alineada.
                        crop_w = min(size[0], max(1, round(vw * size[0] / source_size[0])))
                        crop_h = min(size[1], max(1, round(vh * size[1] / source_size[1])))
                        image = image.crop((0, 0, crop_w, crop_h))
                        scale = min(1.0, 1280 / vw, 720 / vh)
                        target = (max(1, round(vw * scale)), max(1, round(vh * scale)))
                        if image.size != target:
                            image = image.resize(target, Image.Resampling.LANCZOS)
        output = BytesIO()
        image.save(output, format='JPEG', quality=82)
        data = output.getvalue()
        with self._frame_lock:
            if serial == self._serial:
                self._jpeg, self._encoded_serial = data, serial
        return data

    def _start_server(self):
        if self._server is not None:
            return
        player = self
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if not player._token or self.path.split('?', 1)[0] != '/' + player._token:
                    self.send_error(404)
                    return
                data = player._image()
                if data is None:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header('Content-Type', 'image/jpeg')
                self.send_header('Content-Length', str(len(data)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass
            def log_message(self, *_):
                pass
        self._server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True, name='visionai-vlc-frames').start()

    def open(self, path):
        """Preparar archivo validado por el catálogo; no reproduce automáticamente."""
        with self._control_lock:
            self._ensure_open()
            p = Path(path)
            if not p.is_file():
                raise FileNotFoundError(str(p))
            self._stop(self._player)
            self._starting = True
            self._token = None
            with self._frame_lock:
                self._raw = self._jpeg = None
            media = self._media_new(self._instance, os.fsencode(str(p.resolve())))
            if not media:
                raise RuntimeError('No se pudo abrir el archivo con libVLC.')
            try:
                self._set_media(self._player, media)
            finally:
                self._media_release(media)
            self._start_server()
            self._token = secrets.token_urlsafe(24)
            return {'ok': True, 'frame_url': f'http://127.0.0.1:{self._server.server_port}/{self._token}'}

    def _ensure_open(self):
        if self._closed or not self._player:
            raise RuntimeError('El reproductor VLC está cerrado.')

    def play(self):
        with self._control_lock:
            self._ensure_open()
            if getattr(self, '_starting', True):
                # Solicitar silencio antes de crear la salida. Si VLC aún no la
                # acepta, no se puede garantizar silencio físico inicial: se
                # registra también como estado DESEADO para que status() lo
                # reconcilie en cuanto el dispositivo de audio acepte comandos
                # (si no, el dispositivo inicializa en volumen 100 sin silencio).
                self._desired_mute = True
                self._desired_volume = 0
                self._set_mute(self._player, 1)
                self._set_volume(self._player, 0)
                self._starting = False
            if self._play(self._player) == -1:
                raise RuntimeError('libVLC no pudo iniciar la reproducción.')
            return {'ok': True}

    def pause(self):
        with self._control_lock:
            self._ensure_open()
            self._pause(self._player, 1)
            return {'ok': True}

    def seek(self, time_ms):
        with self._control_lock:
            self._ensure_open()
            self._set_time(self._player, max(0, int(time_ms)))
            return {'ok': True}

    def volume(self, value):
        with self._control_lock:
            self._ensure_open()
            self._desired_volume = max(0, min(100, int(value)))
            if getattr(self, '_desired_mute', None) is True and self._get_mute(self._player) != 1:
                self._set_volume(self._player, 0)
                return {'ok': False, 'mensaje': 'El silencio de VLC aún no está confirmado.'}
            self._set_volume(self._player, self._desired_volume)
            return {'ok': self._get_volume(self._player) == self._desired_volume,
                    'mensaje': 'El volumen de VLC aún no está confirmado.'}

    def mute(self, value):
        with self._control_lock:
            self._ensure_open()
            self._desired_mute = bool(value)
            self._set_mute(self._player, int(self._desired_mute))
            if self._desired_mute and self._get_mute(self._player) != 1:
                self._set_volume(self._player, 0)
            return {'ok': self._get_mute(self._player) == int(self._desired_mute),
                    'mensaje': 'El silencio de VLC aún no está confirmado.'}

    def status(self):
        with self._control_lock:
            self._ensure_open()
            states = ('idle', 'opening', 'buffering', 'playing', 'paused', 'stopped', 'ended', 'error')
            code = self._state(self._player)
            # Algunos dispositivos inicializan tarde o restauran valores viejos.
            # Reconciliar cada consulta y comunicar siempre el valor observado.
            if getattr(self, '_desired_mute', None) is True and self._get_mute(self._player) != 1:
                self._set_mute(self._player, 1)
                if self._get_mute(self._player) != 1:
                    self._set_volume(self._player, 0)
            mute_safe = getattr(self, '_desired_mute', None) is not True or self._get_mute(self._player) == 1
            if mute_safe and getattr(self, '_desired_volume', None) is not None and self._get_volume(self._player) != self._desired_volume:
                self._set_volume(self._player, self._desired_volume)
            if getattr(self, '_desired_mute', None) is False and self._get_mute(self._player) != 0:
                self._set_mute(self._player, 0)
            volume, muted = self._get_volume(self._player), self._get_mute(self._player)
            return {'ok': True, 'state': states[code] if 0 <= code < len(states) else 'error',
                    'time_ms': max(0, self._time(self._player)),
                    'duration_ms': max(0, self._length(self._player)),
                    'volume': volume,
                    'muted': None if muted not in (0, 1) else muted == 1}

    def stop(self):
        with self._control_lock:
            self._ensure_open()
            self._token = None
            self._stop(self._player)
            with self._frame_lock:
                self._raw = self._jpeg = None
            return {'ok': True}

    def close(self):
        with self._control_lock:
            if self._closed:
                return
            self._closed = True
            self._token = None
            if self._player:
                self._stop(self._player)
                self._player_release(self._player)
                self._player = None
            if self._instance:
                self._release(self._instance)
                self._instance = None
            if self._server:
                self._server.shutdown()
                self._server.server_close()
                self._server = None
            if self._dll_dir:
                self._dll_dir.close()
                self._dll_dir = None
