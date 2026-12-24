"""Configuración central: rutas, umbrales y orden de búsqueda de modelos (T02).

Solo stdlib a propósito: los smoke tests (y cualquier herramienta ligera)
deben poder importar la config sin torch instalado. Ningún engine ni módulo
de core duplica estas rutas; todo pasa por aquí (constitución #2).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path

# --- Rutas del proyecto ------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[2]  # src/visionai/config.py -> raíz
MODELS_DIR = PROJECT_ROOT / "models"
SALIDA_DIR = PROJECT_ROOT / "salida"
GALLERY_DIR = PROJECT_ROOT / "gallery"

# v2 archivado (DD-2/DD-7): ruta portable vía env VISIONAI_V2_ARCHIVE o home del usuario
# (sin nombre de usuario fijo). Ojo con el DOBLE `models` en buffalo_l.
V2_ARCHIVE_ROOT = Path(os.getenv("VISIONAI_V2_ARCHIVE", str(Path.home() / "vision_ai_v2_archived")))
V2_BUFFALO_L = V2_ARCHIVE_ROOT / "models" / "models" / "buffalo_l"
V2_GALLERY = V2_ARCHIVE_ROOT / "gallery"

# --- Modelos -----------------------------------------------------------------

SIGLIP2_ARCH = "ViT-B-16-SigLIP2"  # DD-1 (open_clip 4.3.0 lo lista y instancia)
SIGLIP2_CHECKSUM = "d0a51069d2fa6c95b371b3bffd2a2c765c1815004798ee99f075290dbca73041"  # fijado 2026-12-17 (E1/T05)
BUFFALO_L = "buffalo_l"            # DD-2 (pesos reutilizados del v2, 601 MB)
DINOV2_ARCH = "dinov2-small"       # Fase 5.2: similitud visual fina (ViT-S/14, Apache 2.0, 384d)
DINOV2_HF_REPO = "facebook/dinov2-small"


def model_search_paths(name: str) -> list[Path]:
    """Orden de búsqueda de pesos (T02):

    1. `models/` local del proyecto;
    2. archivo v2 (solo buffalo_l, ruta con doble `models`);
    3. descarga única iniciada por el usuario con checksum (constitución #5-E1)
       — no es una ruta local; la gestiona el setup, no este módulo.
    """
    candidates = [MODELS_DIR / name]
    if name == BUFFALO_L:
        candidates.append(V2_BUFFALO_L)
    return candidates


def find_model(name: str) -> Path | None:
    """Primer candidato que exista, o None (el setup decide la descarga)."""
    for path in model_search_paths(name):
        if path.exists():
            return path
    return None


# --- Umbrales y parámetros ---------------------------------------------------

@dataclass
class Config:
    # Clasificación / decisión (CLS-3, DEC-1): umbral del margen top1-top2 (gap
    # de coseno) por debajo del cual la imagen se marca para revisión. Calibrado
    # con el benchmark A2 (Oxford-IIIT Pets): márgenes 0.029-0.110, mediana 0.073;
    # con 0.05 se organizan ~88% con precisión 1.00 y se revisan los más ambiguos.
    # Ajustable según el lote del usuario (sondeo reproducible: scripts/calibrar_umbral.py).
    confianza_ambiguedad: float = 0.05
    # Rostros (FAC-4)
    similitud_facal: float = 0.40       # default documentado; ver tradeoffs en FAC-4
    # Detección facial (FAC-7): confianza mínima del detector (det_score de
    # InsightFace) y lado mínimo (px) de la caja. Por debajo se descartan las
    # detecciones: los falsos positivos suelen ser detecciones débiles (paredes,
    # objetos, mascotas). Subir rostro_confianza reduce falsos positivos pero
    # puede perder rostros reales pequeños o de perfil; el reanálisis facial
    # sustituye solo los enlaces «auto» (nunca decisiones humanas).
    rostro_confianza: float = 0.65
    rostro_min_px: int = 32
    # Calidad (DEC-3)
    blur_varianza_min: float = 100.0    # varianza laplaciana por debajo = borrosa
    exposicion_baja: float = 0.05       # fracción de píxeles casi negros
    exposicion_alta: float = 0.95       # fracción de píxeles saturados
    # Lado mínimo (px) aceptable: por debajo se considera imagen diminuta
    # (miniatura/icono) y va a revisión. 256 es la barra de "demasiado pequeña
    # para ser una foto real"; la resolución moderada (300-500 px) pasa.
    resolucion_min_px: int = 256
    # Papelera de la app (D-2)
    papelera_dias: int = 30
    # Confianza calibrada (DD-9): None = modo margen (default); float > 0 =
    # temperatura fijada tras el benchmark A2 (nunca arbitraria).
    temperatura_confianza: float | None = None
    # Rutas de trabajo
    salida: Path = field(default_factory=lambda: SALIDA_DIR)
    models: Path = field(default_factory=lambda: MODELS_DIR)

    def validate(self) -> None:
        """Lanza ValueError si algún valor está fuera de rango (T03)."""
        if not 0.0 <= self.confianza_ambiguedad <= 1.0:
            raise ValueError("confianza_ambiguedad debe estar en [0, 1]")
        if not 0.0 <= self.similitud_facal <= 1.0:
            raise ValueError("similitud_facal debe estar en [0, 1]")
        if not 0.0 <= self.rostro_confianza <= 1.0:
            raise ValueError("rostro_confianza debe estar en [0, 1]")
        if self.rostro_min_px < 0:
            raise ValueError("rostro_min_px no puede ser negativo")
        if self.blur_varianza_min < 0:
            raise ValueError("blur_varianza_min no puede ser negativa")
        if not 0.0 <= self.exposicion_baja <= 1.0:
            raise ValueError("exposicion_baja debe estar en [0, 1]")
        if not 0.0 <= self.exposicion_alta <= 1.0:
            raise ValueError("exposicion_alta debe estar en [0, 1]")
        if self.exposicion_baja >= self.exposicion_alta:
            raise ValueError("exposicion_baja debe ser menor que exposicion_alta")
        if self.resolucion_min_px < 0:
            raise ValueError("resolucion_min_px no puede ser negativa")
        if self.papelera_dias < 0:
            raise ValueError("papelera_dias no puede ser negativa")
        if self.temperatura_confianza is not None and self.temperatura_confianza <= 0:
            raise ValueError("temperatura_confianza debe ser > 0 o None (DD-9)")


def load_config() -> Config:
    """Config por defecto validada (F0). Las corridas futuras leerán overrides
    de aquí sin duplicar lógica."""
    cfg = Config()
    cfg.validate()
    return cfg