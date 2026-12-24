"""Persistencia del ancho de miniatura (slider de galería, dic 2026).

Regla acordada: guardar el tamaño del slider no debe sobrescribir otros
ajustes (tema/modo) y viceversa. El valor se conserva continuo (sin alinear
al paso: los «puntos muertos» del arrastre se eliminaron, dic 2026), se
acota al rango [160, 320] y los no numéricos caen al defecto.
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


def test_tam_thumb_se_valida_con_servidor_continuo(tmp_path):
    a = _api(tmp_path)
    try:
        a.guardar_ajustes("aurora", "claro", 237)       # continuo: 237 se conserva
        assert a._ajustes_web()["tam_thumb"] == 237
        a.guardar_ajustes("aurora", "claro", 238)       # valor consecutivo distinto
        assert a._ajustes_web()["tam_thumb"] == 238
        a.guardar_ajustes("aurora", "claro", 237.9)     # flotante -> entero (trunca)
        assert a._ajustes_web()["tam_thumb"] == 237
        a.guardar_ajustes("aurora", "claro", 9999)      # acota al máximo (520)
        assert a._ajustes_web()["tam_thumb"] == 520
        a.guardar_ajustes("aurora", "claro", -5)        # acota al mínimo (90)
        assert a._ajustes_web()["tam_thumb"] == 90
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