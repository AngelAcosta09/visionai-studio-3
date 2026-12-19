"""El puente VLC usa exclusivamente vídeos activos del catálogo aislado."""
import shutil
import subprocess
import time
import urllib.error
import urllib.request

import pytest
from visionai.core.catalog import Catalog
from visionai.gui_web import app


def test_main_keeps_injected_api_factory_and_exposes_vlc_before_window(tmp_path, monkeypatch):
    api = app.Api(catalogo=tmp_path / 'db.sqlite', salida=tmp_path / 'out')
    monkeypatch.setattr(app, 'Api', lambda: api)
    observed = {}
    class Event:
        def __iadd__(self, fn): return self
    class Window:
        events = type('Events', (), {'closed': Event()})()
    def create(*args, **kwargs):
        observed['api'] = kwargs['js_api']
        observed['vlc'] = callable(getattr(kwargs['js_api'], 'vlc_abrir', None))
        return Window()
    monkeypatch.setattr(app.webview, 'create_window', create)
    monkeypatch.setattr(app.webview, 'start', lambda **kwargs: None)
    assert app.main() == 0
    assert observed == {'api': api, 'vlc': True}
    api.cerrar()


def test_bridge_real_vlc_catalog_controls_and_cleanup(tmp_path):
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        pytest.skip('ffmpeg no disponible')
    mov = tmp_path / 'sintético.mov'
    subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i',
                    'testsrc2=size=320x240:rate=15', '-f', 'lavfi', '-i',
                    'anullsrc=channel_layout=stereo:sample_rate=44100', '-t', '6', '-c:v', 'mpeg4',
                    '-c:a', 'aac', '-y', str(mov)], check=True)
    db = tmp_path / 'aislado.db'
    with Catalog(db) as cat:
        vid = cat.add_file(str(mov), is_video=True)
        foto = cat.add_file(str(tmp_path / 'imagen.jpg'), is_video=False)
    api = app.instalar_vlc(app.Api(catalogo=db, salida=tmp_path / 'out'))
    try:
        assert api.vlc_abrir(foto)['ok'] is False
        assert api.vlc_abrir(99999)['ok'] is False
        result = api.vlc_abrir(vid)
        assert result['ok'], result
        url = result['frame_url']
        assert api.vlc_play()['ok']
        # La primera salida de audio nunca debe heredar un volumen anterior.
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            initial = api.vlc_estado()
            if initial['volume'] >= 0:
                break
            time.sleep(.02)
        assert initial['volume'] == 0 or initial['muted'] is True, initial
        deadline = time.monotonic() + 10
        frame = None
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(url, timeout=1) as response:
                    frame = response.read()
                if frame.startswith(b'\xff\xd8'):
                    break
            except urllib.error.HTTPError:
                pass
            time.sleep(.1)
        assert frame and frame.startswith(b'\xff\xd8')
        def verify_audio(volume, muted):
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                # El dispositivo puede aparecer después de 'playing'.
                if muted: api.vlc_silencio(True)
                api.vlc_volumen(volume)
                if not muted: api.vlc_silencio(False)
                status = api.vlc_estado()
                if status['volume'] == volume and status['muted'] is muted:
                    time.sleep(.2)
                    status = api.vlc_estado()
                    if status['volume'] == volume and status['muted'] is muted:
                        return status
                time.sleep(.05)
            pytest.fail(f'audio no confirmado: {status}')
        status = verify_audio(37, True)
        assert status['ok'] and status['duration_ms'] > 0
        verify_audio(12, False)
        verify_audio(37, True)
        assert api.vlc_seek(2000)['ok']
        assert api.vlc_pause()['ok']
        assert api.vlc_stop()['ok']
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(url, timeout=1)
        assert err.value.code == 404
    finally:
        api.cerrar()
    with pytest.raises((OSError, urllib.error.URLError)):
        urllib.request.urlopen(url, timeout=1)
