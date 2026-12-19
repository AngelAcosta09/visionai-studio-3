"""Loopback security: only token-bearing URLs for active catalog videos."""
import urllib.error
import urllib.request

import pytest
from visionai.core.catalog import Catalog
from visionai.gui_web.media_server import MediaServer
from visionai.gui_web.api import Api


def code(url, headers=None):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=3) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_media_token_video_trash_and_traversal(tmp_path):
    db = tmp_path / 'catalog.db'
    video, photo, trash = (tmp_path / n for n in ('v.mp4', 'p.jpg', 't.mp4'))
    for path in (video, photo, trash): path.write_bytes(b'0123456789')
    with Catalog(db) as cat:
        v = cat.add_file(str(video), is_video=True)
        p = cat.add_file(str(photo), is_video=False)
        t = cat.add_file(str(trash), is_video=True)
        cat.trash_file(t)
    srv = MediaServer(db)
    base = srv.start()
    try:
        origin = base.split('/media/')[0]
        assert code(origin + '/media/' + str(v))[0] == 404
        assert code(base + str(v)) == (200, b'0123456789')
        assert code(base + str(v), {'Range':'bytes=2-5'}) == (206, b'2345')
        assert code(base + str(p))[0] == 404
        assert code(base + str(t))[0] == 404
        assert code(base + '../' + str(v))[0] == 404
        assert code(base + '%2e%2e/' + str(v))[0] == 404
        assert code(base.replace('/media/', '/media/wrong/') + str(v))[0] == 404
    finally:
        srv.stop()


def test_servers_keep_catalogs_and_tokens_isolated(tmp_path):
    servers = []
    try:
        for i in range(2):
            root = tmp_path / str(i); root.mkdir()
            video = root / 'v.mp4'; video.write_bytes(str(i).encode())
            db = root / 'c.db'
            with Catalog(db) as cat: cat.add_file(str(video), is_video=True)
            srv = MediaServer(db); servers.append(srv); srv.start()
        assert servers[0].url_base != servers[1].url_base
        assert code(servers[0].url_base + '1') == (200, b'0')
        assert code(servers[1].url_base + '1') == (200, b'1')
    finally:
        for srv in servers: srv.stop()


def test_video_src_rejects_nonvideo_and_trash_and_detail_is_lazy(tmp_path):
    db = tmp_path / 'catalog.db'
    video, photo, trash = (tmp_path / n for n in ('v.mp4', 'p.mp4', 't.mp4'))
    for path in (video, photo, trash): path.write_bytes(b'fixture')
    with Catalog(db) as cat:
        v = cat.add_file(str(video), is_video=True, width=320, height=240)
        p = cat.add_file(str(photo), is_video=False)
        t = cat.add_file(str(trash), is_video=True)
        cat.trash_file(t)
    api = Api(catalogo=db, salida=tmp_path / 'out')
    # Los archivos del fixture no son vídeos reales: ffprobe fallaría.
    # Este test verifica construcción de URLs y seguridad, no detección de códec.
    api._vcache.sondar = lambda ruta: {"video": "h264", "audio": "aac",
        "w": 320, "h": 240, "pix": "yuv420p", "duracion_ms": 1000}
    try:
        assert api.detalle(v)['ok']
        assert api._media is None
        assert api.video_src(p)['ok'] is False
        assert api.video_src(t)['ok'] is False
        url = api.video_src(v)
        assert url['ok'] and code(url['src']) == (200, b'fixture')
    finally:
        api.cerrar()
