"""Persistencia del ancho de miniatura (slider de galería, dic 2026).

Regla acordada: guardar el tamaño del slider no debe sobrescribir otros
ajustes (tema/modo) y viceversa; los valores inválidos se acotan o alinean
al paso, nunca rompen la API ni dejan el ajuste sin valor usable.
"""
from visionai.core.catalog import Catalog
from visionai.gui_web.api import Api


def _api(tmp_path) -> Api:
    db = tmp_path / "catalog.db"
    with Catalog(db):
        pass
    return Api(catalogo=str(db), salida=str(tmp_path / "salida"))


def test_tam_thumb_por_defecto_220(tmp_path):
    a = _api(tmp_path)
    try:
        assert a._ajustes_web()["tam_thumb"] == 220
        assert a.estado()["ajustes"]["tam_thumb"] == 220
    finally:
        a.cerrar()


def test_tam_thumb_se_valida_alinea_y_acota(tmp_path):
    a = _api(tmp_path)
    try:
        a.guardar_ajustes("aurora", "claro", 237)       # alinea al paso 20 -> 240
        assert a._ajustes_web()["tam_thumb"] == 240
        a.guardar_ajustes("aurora", "claro", 9999)      # acota al máximo
        assert a._ajustes_web()["tam_thumb"] == 320
        a.guardar_ajustes("aurora", "claro", -5)        # acota al mínimo
        assert a._ajustes_web()["tam_thumb"] == 160
        a.guardar_ajustes("aurora", "claro", "basura")  # no numérico -> defecto
        assert a._ajustes_web()["tam_thumb"] == 220
    finally:
        a.cerrar()


def test_guardar_tema_modo_no_pisa_el_tamano(tmp_path):
    a = _api(tmp_path)
    try:
        a.guardar_ajustes("aurora", "claro", 300)
        a.guardar_ajustes("aurora", "oscuro")           # sin tam: conserva 300
        aj = a._ajustes_web()
        assert aj["tam_thumb"] == 300
        assert aj["modo"] == "oscuro"
    finally:
        a.cerrar()