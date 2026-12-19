"""_bytes_total(): el stat() de las filas heredadas sin `size` se cachea por
ruta. Antes cada expiración de la caché de 30 s lo repetía entero (miles de
stat() sobre los discos del usuario en cada refrescar(), que llama a estado()).

Dos casos cubiertos: catálogo sin ningún tamaño conocido (devuelve None, la UI
muestra «—») y catálogo mixto (heredadas sin size + nuevas con size), que es
el que dispara el bucle de stat().
"""
import pathlib

from visionai.core.catalog import Catalog
from visionai.gui_web import api as api_mod
from visionai.gui_web.api import Api


def _catalogo_mixto(tmp_path):
    """3 filas heredadas sin size + 2 nuevas con size; devuelve (db, nulos, con_size)."""
    db = tmp_path / "catalog.db"
    cat = Catalog(db)
    nulos, con_size = {}, {}
    for i in range(5):
        p = tmp_path / f"f{i}.jpg"
        tam = 100 * (i + 1)
        p.write_bytes(b"x" * tam)
        if i < 3:
            cat.add_file(str(p), is_video=False)               # heredada: size NULL
            nulos[str(p)] = tam
        else:
            cat.add_file(str(p), is_video=False, size=tam)     # indexado nuevo
            con_size[str(p)] = tam
    cat.close()
    return db, nulos, con_size


def _contador_stats(monkeypatch):
    stats = []
    RealPath = pathlib.Path

    class PathContador:
        def __init__(self, p):
            self._p = RealPath(p)

        def stat(self):
            stats.append(str(self._p))
            return self._p.stat()

    monkeypatch.setattr(api_mod, "Path", PathContador)
    return stats


def test_sin_ningun_tamaño_conocido_devuelve_none(monkeypatch, tmp_path):
    """Decisión documentada: si NINGUNA fila tiene size, SUM(size) es NULL y
    la función devuelve None (la UI muestra «—») sin medir nada con stat().
    Evita el storm de stat() en catálogos 100 % heredados."""
    db = tmp_path / "catalog.db"
    cat = Catalog(db)
    for i in range(3):
        p = tmp_path / f"g{i}.jpg"
        p.write_bytes(b"x" * (i + 1))
        cat.add_file(str(p), is_video=False)  # sin size
    cat.close()
    a = Api(catalogo=str(db), salida=str(tmp_path / "salida"))
    stats = _contador_stats(monkeypatch)
    assert a._bytes_total() is None
    assert stats == [], "sin ningún size conocido no se debe stat()ear nada"
    a.cerrar()


def test_bytes_total_mide_cada_ruta_una_sola_vez(monkeypatch, tmp_path):
    db, nulos, con_size = _catalogo_mixto(tmp_path)
    a = Api(catalogo=str(db), salida=str(tmp_path / "salida"))
    stats = _contador_stats(monkeypatch)

    t1 = a._bytes_total()
    assert t1 == sum(con_size.values()) + sum(nulos.values())
    assert sorted(stats) == sorted(nulos), "solo se mide con stat() lo que no tiene size"

    a._bytes_cache = None  # expira la caché de 30 s
    t2 = a._bytes_total()
    assert t2 == t1
    assert len(stats) == 3, "no se debe repetir el stat() de rutas ya medidas"

    # una fila nueva sin size solo añade su propio stat()
    p5 = tmp_path / "f5.jpg"
    p5.write_bytes(b"y" * 777)
    cat2 = Catalog(db)
    cat2.add_file(str(p5), is_video=False)
    cat2.close()
    a._bytes_cache = None
    t3 = a._bytes_total()
    assert t3 == t1 + 777
    assert stats.count(str(p5)) == 1

    # archivo inaccesible: el stat() falla, NO se cachea y se reintenta en la
    # próxima expiración (si el enlace se repara, vuelve a entrar en el total).
    roto = tmp_path / "roto.jpg"  # nunca se crea
    cat3 = Catalog(db)
    cat3.add_file(str(roto), is_video=False)
    cat3.close()
    a._bytes_cache = None
    assert a._bytes_total() == t3, "el archivo roto no aporta al total"
    a._bytes_cache = None
    a._bytes_total()
    assert stats.count(str(roto)) == 2, "el fallo no se cachea: se reintenta"

    # limitación conocida (documentada): una ruta borrada del disco a mitad
    # de sesión conserva su tamaño cacheado hasta reindexar o vaciar la
    # papelera, que limpian la caché por ruta (api.py).
    p1 = tmp_path / "f1.jpg"
    p1.unlink()
    a._bytes_cache = None
    assert a._bytes_total() == t3
    a.cerrar()


def test_vaciar_papelera_limpia_las_cachés_de_tamaño(tmp_path):
    """Invalidación: purgar la papelera retira filas del total, así que la
    caché por ruta y la de 30 s quedan obsoletas y deben vaciarse."""
    db, _, _ = _catalogo_mixto(tmp_path)
    a = Api(catalogo=str(db), salida=str(tmp_path / "salida"))
    a._bytes_extra["ruta-falsa"] = 123
    a._bytes_cache = (0, 456)
    r = a.vaciar_papelera()
    assert r["ok"]
    assert a._bytes_extra == {} and a._bytes_cache is None
    a.cerrar()