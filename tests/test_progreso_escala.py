"""Progreso honesto en segundo plano (§4/§5 de docs/auditoria-progreso-tareas.md).

Cubre lo exigido por §5 sin modelos pesados ni red:
- ``EscalaProgreso`` (core/progreso.py): monotonía estricta — un evento que caería por
  debajo del último emitido se absorbe; con ``total <= 0`` NO se emite nada (nada de
  «4 %» falso); ``fin()`` cierra en 1000 ‰ una sola vez.
- ``envoltorio_etiquetas``: la barra global de duplicados nunca retrocede aunque cada
  subfase de ``core/duplicates.py`` reinicie su escala propia.
- E05/E07 · ``agrupar_pendientes`` sin vínculos NO emite ningún evento (antes el
  ``reportar(0, 0)`` pintaba un 4 % falso).
- E05 · ``detectar_y_agrupar_rostros`` emite todo sobre UNA escala (detección +
  agrupación proyectada al último tramo): los eventos son monótonos y cierran en el
  total real — es el «test_detectar_rostros_no_retrocede» de §5.
- E04 · ``catalog_groups_typed`` con trabajo vacío no emite totales cero.

Siempre con catálogos sintéticos en tmp_path; nunca se toca el catálogo real.
"""
from __future__ import annotations

import pytest

from visionai.core.catalog import Catalog
from visionai.core.duplicates import catalog_groups_typed
from visionai.core.library_analysis import agrupar_pendientes, detectar_y_agrupar_rostros
from visionai.core.progreso import (
    FASES_DUPLICADOS_TAREA,
    EscalaProgreso,
    envoltorio_etiquetas,
)


@pytest.fixture
def cat(tmp_path):
    c = Catalog(tmp_path / "catalog.db")
    yield c
    c.close()


# ------------------------------------------------------------------ EscalaProgreso

def _esc(fases=FASES_DUPLICADOS_TAREA):
    emitidos: list = []
    return EscalaProgreso(lambda h, t, m="": emitidos.append((h, t, m)), fases), emitidos


def test_total_cero_o_negativo_no_emite_nada():
    esc, emitidos = _esc()
    esc.fase("huellas", 0, 0, "Calculando huellas visuales…")
    esc.fase("comparacion", 3, -5, "Comparando similares…")
    assert emitidos == []


def test_escala_global_es_monotona_aunque_cada_fase_reinicie():
    # Simula el patrón que rompía la barra: cada subfase de core/ reinicia su contador.
    esc, emitidos = _esc()
    esc.por_etiqueta(0, 10, "Comprobando archivos del catálogo…")     # tramo 1
    esc.por_etiqueta(5, 10, "Comparando cabeceras y colas…")          # tramo 2 (mayor)
    alto = emitidos[-1][0]
    esc.por_etiqueta(0, 100, "Calculando huellas visuales…")          # reinicio de escala …
    assert emitidos[-1][0] >= alto                                    # … pero NUNCA retrocede
    esc.fase("huellas", 50, 100, "Calculando huellas visuales…")      # sube dentro del tramo
    valores = [h for h, _t, _m in emitidos]
    assert valores == sorted(valores)


def test_fin_emite_cierro_unica_vez():
    esc, emitidos = _esc()
    esc.fase("huellas", 1, 2, "x")
    esc.fin("Listo")
    n_antes = len(emitidos)
    assert emitidos[-1][0] == 1000 and emitidos[-1][1] == 1000
    esc.fin("Listo otra vez")
    assert len(emitidos) == n_antes  # un cierre repetido no se emite


def test_envoltorio_etiquetas_no_retrocede_entre_fases():
    spy: list = []
    rep = envoltorio_etiquetas(lambda h, t, m="": spy.append((h, t)))
    # Secuencia real de api_duplicados → core/duplicates.py (escalas que se reinician).
    for frac in range(0, 11, 5):
        rep(frac, 10, "Comprobando archivos del catálogo…")
    for frac in range(0, 11, 2):
        rep(frac, 10, "Comparando cabeceras y colas…")
    for frac in range(0, 21, 10):
        rep(frac, 20, "Verificando copias byte a byte (SHA-256)…")
    for frac in range(0, 41, 20):
        rep(frac, 40, "Calculando huellas visuales…")
    rep(40, 40, "Comparando similares…")
    assert [t for _h, t in spy] == [1000] * len(spy), "el envoltorio siempre emite sobre 1000"
    altos = [h for h, _t in spy]
    assert altos == sorted(altos)


# ------------------------------------------------- E05/E07 · agrupar sin ids

def test_agrupar_pendientes_sin_ids_no_reporta_cero(cat):
    cat.add_file("C:/fotos/sin_cara.jpg", mtime=1.0)  # archivo SIN face_links
    spy: list = []
    stats = agrupar_pendientes(cat, lambda h, t, m="": spy.append((h, t, m)), lambda: False)
    assert spy == [], "sin vínculos pendientes no debe emitirse NINGÚN evento (0/0 falso)"
    assert stats["total"] == 0


# ------------------------------------------- E05 · detectar+agrupar no retrocede

class _MotorSinRostros:
    """Face engine vacío a propósito: sin rostros_img ⇒ cada archivo se procesa en
    silencio y la tarea avanza hasta el cierre. Basta para verificar LA ESCALA."""

    pass


def test_detectar_rostros_no_retrocede(tmp_path):
    db = tmp_path / "catalog.db"
    with Catalog(db) as c:
        for i in range(3):
            # Paths que NO existen en disco: se cuentan como error por archivo pero la
            # tarea sigue — lo que importa aquí es la escala de eventos, no el motor.
            c.add_file(str(tmp_path / f"no_existe_{i}.jpg"), mtime=1.0)
    spy: list = []

    def reportar(h, t, m=""):
        spy.append((int(h), int(t), str(m)))

    with Catalog(db) as cat:
        stats = detectar_y_agrupar_rostros(cat, _MotorSinRostros(), reportar, lambda: False)

    assert spy, "la tarea debe emitir al menos apertura y cierre"
    for h, t, _m in spy:
        assert t > 0, "nunca se emite con total<=0 (nada de denominador fantasma)"
        assert 0 <= h <= t, f"evento fuera de escala: {h}/{t}"
    hs = [h for h, _t, _m in spy]
    ts = {t for _h, t, _m in spy}
    assert len(ts) == 1, "detección y agrupación comparten UNA escala (E05)"
    assert hs == sorted(hs), "la barra global de rostros nunca retrocede"
    assert spy[-1][0] == spy[-1][1], "el último evento llega al 100 % de verdad"
    assert stats["total"] == 3


# ------------------------------------------------- E04 · duplicates sin trabajo

def test_catalog_groups_typed_sin_filas_no_emite_totales_cero(cat):
    spy: list = []
    grupos, _stats, _by_path = catalog_groups_typed(
        cat, [], cancelar=lambda: False,
        reportar=lambda h, t, m="": spy.append((h, t)))
    assert grupos == []
    for _h, t in spy:
        assert t > 0, "sin trabajo que medir no se emite (guard E04)"