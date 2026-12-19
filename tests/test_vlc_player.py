"""LibVLC playback is in-process; test only generated media, never user files."""
import shutil
import subprocess
import time
import urllib.error
import urllib.request

import pytest

from visionai.gui_web.vlc_player import VlcPlayer, VlcUnavailable


def test_missing_libvlc_is_a_clear_error(tmp_path):
    with pytest.raises(VlcUnavailable):
        VlcPlayer(libvlc_path=tmp_path / 'missing.dll')


def test_real_vlc_decodes_mov_into_embedded_frames_and_controls(tmp_path):
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        pytest.skip('ffmpeg unavailable to create disposable MOV fixture')
    try:
        player = VlcPlayer()
    except VlcUnavailable as exc:
        pytest.skip(str(exc))
    mov = tmp_path / 'fixture é.mov'
    subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-f', 'lavfi',
                    '-i', 'testsrc2=size=320x240:rate=15', '-f', 'lavfi', '-i',
                    'anullsrc=channel_layout=stereo:sample_rate=44100', '-t', '4', '-c:v',
                    'mpeg4', '-c:a', 'aac', '-y', str(mov)], check=True)
    try:
        result = player.open(str(mov))
        assert result['ok'] and result['frame_url'].startswith('http://127.0.0.1:')
        player.play()
        deadline = time.monotonic() + 10
        frame = None
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(result['frame_url'], timeout=1) as response:
                    frame = response.read()
                if frame.startswith(b'\xff\xd8'):
                    break
            except urllib.error.HTTPError:
                pass
            time.sleep(.1)
        assert frame and frame.startswith(b'\xff\xd8')
        from PIL import Image
        from io import BytesIO
        image = Image.open(BytesIO(frame))
        assert image.width * 3 == image.height * 4
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and player.status()['duration_ms'] <= 0:
            time.sleep(.05)
        assert player.status()['duration_ms'] > 0
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            player.mute(True)
            player.volume(37)
            status = player.status()
            if status['volume'] == 37 and status['muted'] is True:
                break
            time.sleep(.05)
        else:
            pytest.fail(f'audio no confirmado: {status}')
        player.seek(1000)
        player.pause()
        # pausa real: el estado lo reporta libVLC y el último fotograma
        # sigue servido hasta que stop() lo descarta
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and player.status()['state'] != 'paused':
            time.sleep(.05)
        assert player.status()['state'] == 'paused'
        with urllib.request.urlopen(result['frame_url'], timeout=1) as response:
            assert response.read().startswith(b'\xff\xd8')
        player.play()  # reanudar
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and player.status()['state'] != 'playing':
            time.sleep(.05)
        assert player.status()['state'] == 'playing'
        player.stop()
        assert player.status()['state'] == 'stopped'
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(result['frame_url'], timeout=1)
        assert exc.value.code == 404
    finally:
        player.close()


def test_full_hd_real_vlc_preserves_frame_aspect_ratio(tmp_path):
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg: pytest.skip('ffmpeg unavailable')
    try: player = VlcPlayer()
    except VlcUnavailable as exc: pytest.skip(str(exc))
    video = tmp_path / 'fixture-1080.mp4'
    subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i',
                    'testsrc2=size=1920x1080:rate=5', '-t', '3', '-c:v', 'mpeg4',
                    '-y', str(video)], check=True)
    try:
        url = player.open(video)['frame_url']
        player.play()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(url, timeout=1) as response: frame = response.read()
                break
            except urllib.error.HTTPError: time.sleep(.1)
        else: pytest.fail('no frame')
        from PIL import Image
        from io import BytesIO
        image = Image.open(BytesIO(frame))
        assert image.size == (1280, 720)
    finally:
        player.close()


def test_audio_reports_failure_until_observed_and_reconciles_regression():
    import threading
    player = object.__new__(VlcPlayer)
    player._control_lock = threading.RLock()
    player._closed, player._player = False, object()
    actual = {'volume': -1, 'mute': -1, 'ready': False}
    calls = []
    def set_volume(_player, value):
        calls.append(('volume', value))
        if actual['ready']: actual['volume'] = value
        return 0
    def set_mute(_player, value):
        calls.append(('mute', value))
        if actual['ready']: actual['mute'] = value
    player._set_volume, player._set_mute = set_volume, set_mute
    player._get_volume = lambda _: actual['volume']
    player._get_mute = lambda _: actual['mute']
    player._state, player._time, player._length = lambda _: 3, lambda _: 0, lambda _: 1000
    assert player.volume(37)['ok'] is False
    assert player.mute(True)['ok'] is False
    assert player.status()['muted'] is None
    actual['ready'] = True
    status = player.status()
    assert status['volume'] == 37 and status['muted'] is True
    actual['volume'], actual['mute'] = 12, 0
    status = player.status()
    assert status['volume'] == 37 and status['muted'] is True
    assert calls.count(('volume', 37)) >= 3
    assert calls.count(('mute', 1)) >= 3


def test_play_requests_silence_before_starting_decoder():
    import threading
    player = object.__new__(VlcPlayer)
    player._control_lock = threading.RLock()
    player._closed, player._player = False, object()
    calls = []
    player._set_volume = lambda _, value: calls.append(('volume', value))
    player._set_mute = lambda _, value: calls.append(('mute', value))
    player._play = lambda _: calls.append(('play',)) or 0
    player.play()
    assert ('volume', 0) in calls[:calls.index(('play',))]
    assert ('mute', 1) in calls[:calls.index(('play',))]


def test_unconfirmed_mute_does_not_raise_volume():
    import threading
    player = object.__new__(VlcPlayer)
    player._control_lock = threading.RLock()
    player._closed, player._player = False, object()
    player._desired_mute = True
    volumes = []
    player._set_volume = lambda _, value: volumes.append(value)
    player._get_volume = lambda _: 0
    player._get_mute = lambda _: -1
    assert player.volume(80)['ok'] is False
    assert 80 not in volumes
