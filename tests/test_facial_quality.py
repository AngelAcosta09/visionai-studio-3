"""FAC-7/FAC-8: el filtro de detecciones débiles (confianza + tamaño mínimo) y
la deduplicación entre fotogramas de vídeo (coseno + solapamiento espacial),
probados con varias personas en el mismo vídeo."""
from __future__ import annotations

import itertools

import numpy as np
import pytest

cv2 = pytest.importorskip('cv2', reason='OpenCV no disponible')

from visionai.engines.faces import Face, FaceEngine, filtro_detecciones, _solapamiento  # noqa: E402


def _video(ruta, n=6, w=256, h=256, fps=10):
    writer = cv2.VideoWriter(str(ruta), cv2.VideoWriter_fourcc(*'mp4v'), fps, (w, h))
    assert writer.isOpened(), 'VideoWriter no disponible en este entorno'
    for i in range(n):
        frame = np.zeros((h, w, 3), dtype=np.uint8)
        frame[:, :, i % 3] = 200
        writer.write(frame)
    writer.release()


# --- filtro FAC-7 (detecciones débiles) ---------------------------------------
def test_filtro_detecciones_descarta_debiles():
    boa = Face((0, 0, 40, 40), .9, np.array([1., 0.]))
    conf_baja = Face((0, 0, 40, 40), .3, np.array([1., 0.]))     # confianza < umbral
    caja_minima = Face((0, 0, 31, 31), .9, np.array([1., 0.]))   # lado < 32
    caja_invalida = Face((10, 10, 5, 5), .9, np.array([1., 0.]))  # caja invertida
    out = filtro_detecciones([boa, conf_baja, caja_minima, caja_invalida], .65, 32)
    assert out == [boa]
    # límites exactos: 32 px y confianza .65 pasan
    assert len(filtro_detecciones([Face((0, 0, 32, 32), .65, np.array([1., 0.]))], .65, 32)) == 1


def test_solapamiento_relativo():
    assert _solapamiento((0, 0, 10, 10), (0, 0, 10, 10)) == 1.0
    assert _solapamiento((0, 0, 10, 10), (20, 20, 30, 30)) == 0.0
    assert _solapamiento((0, 0, 10, 10), (5, 5, 15, 15)) == pytest.approx(25 / 100)
    # cajas de tamaños muy distintos: la intersección se divide por la menor
    assert _solapamiento((0, 0, 100, 100), (0, 0, 10, 10)) == pytest.approx(1.0)


# --- dedup entre fotogramas con varias personas --------------------------------
class MotorTresPersonas(FaceEngine):
    """rostros_img controlado: 3 detecciones fijas por fotograma.

    e1 y e2 son personas claramente distintas (coseno 0). e3 tiene un embedding
    SEMEJANTE al de e1 (coseno .6 >= umbral_dedup .50) pero está en otra región:
    el solapamiento espacial (0) es lo que impide fusionarlas.
    """

    e1 = np.array([1., 0.], dtype=np.float32)
    e2 = np.array([0., 1.], dtype=np.float32)
    e3 = np.array([.6, .8], dtype=np.float32)

    def __init__(self):
        pass  # sin pesos buffalo_l: la detección la controla el test

    def rostros_img(self, img):
        return [Face((0, 0, 40, 40), .9, self.e1),
                Face((100, 100, 140, 140), .9, self.e2),
                Face((200, 200, 240, 240), .9, self.e3)]


def test_rostros_video_varias_personas_no_se_fusionan(tmp_path):
    v = tmp_path / 'v.mp4'
    _video(v)
    det = MotorTresPersonas().rostros_video(v)
    # 3 regiones distintas en 6 fotogramas -> 3 detecciones: el dedup por
    # fotograma funciona y NINGUNA persona parecida se fusiona con otra
    assert len(det) == 3
    assert {t for t, _b, _e in det} == {0}          # se conserva el instante más temprano
    embs = [e for _t, _b, e in det]
    for a, b in itertools.combinations(embs, 2):
        assert float(np.dot(a, b)) < .99            # son 3 vectores distintos, no fusionados


def test_rostros_video_misma_persona_se_deduplica(tmp_path):
    """La misma persona en varios fotogramas (misma región, mismo embedding)
    produce UNA sola detección con el tiempo del primer fotograma."""
    v = tmp_path / 'v.mp4'
    _video(v)

    class MismaPersona(FaceEngine):
        def __init__(self):
            pass  # sin pesos: la detección la controla el test

        def rostros_img(self, img):
            return [Face((10, 10, 90, 90), .9, np.array([1., 0.], dtype=np.float32))]

    det = MismaPersona().rostros_video(v, max_frames=6)
    assert len(det) == 1
    assert det[0][0] == 0