"""FAC-7: los umbrales configurados son la puerta única y efectiva de calidad
facial, en ambos sentidos. Además `rostros_img()` filtra con la configuración
ANTES del filtrado adicional de `rostros_video()`, por lo que un umbral de vídeo
más permisivo NO recupera detecciones que la configuración ya descartó."""
from __future__ import annotations

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2", reason="OpenCV no disponible")

from visionai.engines.faces import Face, FaceEngine, filtro_detecciones  # noqa: E402


def _video(ruta, n=6, w=256, h=256, fps=10):
    writer = cv2.VideoWriter(str(ruta), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    assert writer.isOpened(), "VideoWriter no disponible en este entorno"
    for i in range(n):
        frame = np.zeros((h, w, 3), dtype=np.uint8)
        frame[:, :, i % 3] = 200
        writer.write(frame)
    writer.release()


def test_umbral_confianza_efectivo_en_ambos_sentidos():
    """Una detección con confianza 0.5 la descarta un umbral estricto (0.65) y
    la conserva un umbral permisivo (0.40): el umbral configurado manda."""
    det = Face((0, 0, 40, 40), 0.5, np.array([1., 0.]))
    assert filtro_detecciones([det], 0.65, 32) == []          # estricto: fuera
    assert len(filtro_detecciones([det], 0.40, 32)) == 1      # permisivo: dentro
    # idem con el tamaño mínimo de caja
    caja = Face((0, 0, 30, 30), 0.9, np.array([1., 0.]))
    assert filtro_detecciones([caja], 0.65, 32) == []         # 30px < 32: fuera
    assert len(filtro_detecciones([caja], 0.65, 24)) == 1     # 30px >= 24: dentro


class MotorConFiltroPrevio(FaceEngine):
    """Réplica del comportamiento del FaceEngine real: `rostros_img()` YA aplica
    el filtro FAC-7 con la configuración (self.rostro_confianza/rostro_min_px)
    antes de que `rostros_video()` aplique su propio conf_min/lado_min."""

    def __init__(self, conf: float):
        self.rostro_confianza = conf
        self.rostro_min_px = 32

    def rostros_img(self, img):
        crudos = [Face((0, 0, 40, 40), 0.5, np.array([1., 0.], dtype=np.float32))]
        return filtro_detecciones(crudos, self.rostro_confianza, self.rostro_min_px)


def test_video_mas_permisivo_no_recupera_lo_que_config_ya_descarto(tmp_path):
    v = tmp_path / "v.mp4"
    _video(v)
    # Configuración estricta (0.65): rostros_img descarta la detección de 0.5.
    # Aunque el vídeo pida conf_min=0.3, no queda nada que recuperar.
    assert MotorConFiltroPrevio(0.65).rostros_video(v, conf_min=0.3) == []
    # Configuración permisiva (0.3): rostros_img la conserva y el vídeo también.
    det = MotorConFiltroPrevio(0.3).rostros_video(v, conf_min=0.3)
    assert len(det) == 1


def test_motor_real_aplica_config_con_detector_interno_simulado():
    """rostros_img() REAL (no un fake) con el detector interno self._app
    simulado: prueba que el motor de verdad aplica los umbrales de config
    (FAC-7) en ambos sentidos."""
    from PIL import Image

    motor = object.__new__(FaceEngine)  # sin __init__: no requiere pesos buffalo_l
    motor.rostro_confianza = 0.65
    motor.rostro_min_px = 32

    class DeteccionCruda:
        def __init__(self, bbox, det_score):
            self.bbox = bbox
            self.det_score = det_score
            self.embedding = np.ones(512, dtype=np.float32)
            self.kp = None

    class DetectorSimulado:
        """Imita a FaceAnalysis.get(): devuelve detecciones crudas fijas."""
        def __init__(self, crudos):
            self._crudos = crudos
        def get(self, _bgr):
            return self._crudos

    crudos = [DeteccionCruda((0, 0, 100, 100), 0.8),   # fiable
              DeteccionCruda((0, 0, 20, 20), 0.3)]      # débil (FAC-7)
    # En producción _app es un FaceAnalysis (InsightFace); simulamos el detector
    # interno vía __dict__ para no cargar los pesos buffalo_l ni chocar con el
    # tipo estático declarado (rostros_img solo lee self._app).
    motor.__dict__["_app"] = DetectorSimulado(crudos)
    img = Image.fromarray(np.zeros((200, 200, 3), dtype=np.uint8))

    # Config estricta (0.65/32): el motor real solo conserva la detección fiable.
    assert len(motor.rostros_img(img)) == 1
    # Config permisiva (0.3/20): ambas pasan — el umbral de configuración manda.
    motor.rostro_confianza = 0.3
    motor.rostro_min_px = 20
    assert len(motor.rostros_img(img)) == 2