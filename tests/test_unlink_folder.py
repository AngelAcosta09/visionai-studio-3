"""Pruebas de desvinculación de carpetas (solo SQLite, sin tocar el disco)
y dimensiones de cabecera en el registro rápido."""
from __future__ import annotations

import hashlib
import time
from pathlib import Path

from PIL import Image

from visionai.core.catalog import Catalog
from visionai.gui_web.api import Api


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _esperar(api: Api, limite: float = 15.0):
    fin = time.monotonic() + limite
    while time.monotonic() < fin:
        t = api.progreso()
        if not t["activa"]:
            assert t["error"] is None, t
            return t
        time.sleep(0.01)
    raise AssertionError("tarea no terminó")


def test_desvincular_carpeta_no_toca_archivos_en_disco_y_limpia_sqlite(tmp_path):
    carp_a = tmp_path / "CarpetaA"
    carp_b = tmp_path / "CarpetaB"
    carp_a2 = tmp_path / "CarpetaA_extra"  # prefijo parecido: NO debe desvincularse
    for d in (carp_a, carp_b, carp_a2):
        d.mkdir()
    p_a1 = carp_a / "retrato.jpg"
    p_a2 = carp_a / "sub" / "paisaje.png"
    p_a2.parent.mkdir()
    p_b1 = carp_b / "foto_b.jpg"
    p_x1 = carp_a2 / "extra.jpg"

    Image.new("RGB", (120, 240), (200, 40, 40)).save(p_a1)
    Image.new("RGB", (300, 150), (40, 200, 40)).save(p_a2)
    Image.new("RGB", (100, 100), (40, 40, 200)).save(p_b1)
    Image.new("RGB", (80, 160), (200, 200, 40)).save(p_x1)

    hashes_antes = {p: _sha(p) for p in (p_a1, p_a2, p_b1, p_x1)}

    db = tmp_path / "catalog.db"
    api = Api(catalogo=db, salida=tmp_path / "salida")
    try:
        for carp in (carp_a, carp_b, carp_a2):
            assert api.anadir_carpeta(str(carp))["ok"]
            _esperar(api)

        # Registrar rápido guarda dimensiones reales (relación de aspecto natural)
        items = {it["nombre"]: it for it in api.listar({})["items"]}
        assert (items["retrato.jpg"]["ancho"], items["retrato.jpg"]["alto"]) == (120, 240)
        assert (items["paisaje.png"]["ancho"], items["paisaje.png"]["alto"]) == (300, 150)

        # Listar carpetas vinculadas
        vinc = api.carpetas_vinculadas()
        assert vinc["ok"]
        rutas = {Path(c["ruta"]).resolve(): c for c in vinc["carpetas"]}
        assert carp_a.resolve() in rutas and rutas[carp_a.resolve()]["fotos"] == 2
        assert carp_b.resolve() in rutas and rutas[carp_b.resolve()]["fotos"] == 1
        assert carp_a2.resolve() in rutas and rutas[carp_a2.resolve()]["fotos"] == 1

        # Añadir etiqueta, álbum y temática a un archivo de CarpetaA para verificar limpieza limpia
        fid_a1 = items["retrato.jpg"]["id"]
        alb = api.album_crear("Prueba")["id"]
        api.album_anadir([fid_a1], alb)
        api.etiquetar([fid_a1], "prueba")
        api.tematica_asignar([fid_a1], "Retratos")

        # Desvincular CarpetaA
        res = api.carpeta_desvincular(str(carp_a))
        assert res["ok"] and res["eliminados"] == 2

        # Solo quedan CarpetaB y CarpetaA_extra en SQLite
        restantes = {it["nombre"] for it in api.listar({})["items"]}
        assert restantes == {"foto_b.jpg", "extra.jpg"}

        # TODOS los archivos originales en disco siguen 100 % intactos byte a byte
        for p, h_antes in hashes_antes.items():
            assert p.is_file(), f"El original en disco fue tocado: {p}"
            assert _sha(p) == h_antes
    finally:
        api.cerrar()


def test_list_linked_folders_infiere_carpetas_en_catalogos_heredados(tmp_path):
    """Catálogos creados antes de linked_folders aún muestran sus raíces."""
    d1 = tmp_path / "Fotos2024"
    d2 = tmp_path / "Fotos2025"
    d1.mkdir()
    d2.mkdir()
    p1 = d1 / "a.jpg"
    p2 = d2 / "b.jpg"
    Image.new("RGB", (32, 32)).save(p1)
    Image.new("RGB", (32, 32)).save(p2)

    db = tmp_path / "legacy.db"
    with Catalog(db) as cat:
        cat.add_file(p1)
        cat.add_file(p2)
        carpetas = cat.list_linked_folders()
        assert len(carpetas) >= 1
        assert sum(c["fotos"] for c in carpetas) == 2
        res = cat.unlink_folder(d1)
        assert res["eliminados"] == 1
        assert len(cat.list_files()) == 1
    assert p1.is_file() and p2.is_file()
