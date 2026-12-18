"""Prueba de humo headless de la API de la GUI web (sin ventana).

Genera imágenes reales con PIL, las indexa con un Pipeline de motores falsos
(y una corrida completa vía Api.indexar en hilo) y ejercita los métodos que
consume el frontend con sus firmas reales. Criterio: ninguna excepción y las
formas de retorno esperadas.
"""
import sys, time, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import numpy as np
from PIL import Image

from visionai.core.catalog import Catalog
from visionai.core import organize
from visionai.core import report as report_mod
from visionai.gui_web import api as api_mod
from visionai.gui_web import thumbs


class _Res:
    def __init__(self, top):
        self.top = top


class FakeClassifier:
    """Mismo contrato que Classifier: zero_shot y embed_media."""

    def zero_shot(self, paths, labels, top_k=3, vocabulary=None, on_progress=None):
        return [_Res([("gato", 0.81, 0.55), ("perro", 0.12, 0.02), ("playa", 0.05, 0.0)])
                for _ in paths]

    def embed_media(self, path):
        v = np.random.default_rng(abs(hash(str(path))) % 2**32).random(512).astype(np.float32)
        return v / np.linalg.norm(v)


class FakeFaceEngine:
    def rostros(self, ruta):
        return []


def crear_imagenes(dir_fotos, n=6, semilla=7):
    rutas = []
    rng = np.random.default_rng(semilla)
    for i in range(n):
        arr = rng.integers(0, 255, (240, 320, 3), dtype=np.uint8)
        p = dir_fotos / f"foto_{i:02d}.jpg"
        Image.fromarray(arr).save(p, quality=88)
        rutas.append(p)
    return rutas


def main():
    tmp = Path(tempfile.mkdtemp(prefix="guiweb_smoke_"))
    (tmp / "salida").mkdir()
    fotos = tmp / "fotos"; fotos.mkdir()
    rutas = crear_imagenes(fotos)

    # 1) Pipeline directo con motores falsos + manifiesto en la ruta que lee la API
    cat = Catalog(tmp / "catalog.db")
    pipe = organize.Pipeline(cat, classifier=FakeClassifier(), face_engine=FakeFaceEngine(),
                             labels=["gato", "perro", "playa"], margen_minimo=0.1)
    man = pipe.run(fotos, manifest_path=tmp / "salida" / "ultimo_manifest.json")
    resumen0 = report_mod.build(man).to_dict()["resumen"]
    print("pipeline.run:", {k: resumen0[k] for k in ("total", "organizadas", "revision")})

    # 2) API con los mismos motores falsos
    a = api_mod.Api(catalogo=tmp / "catalog.db", salida=tmp / "salida",
                    classifier=FakeClassifier(), face_engine=FakeFaceEngine())

    estado = a.estado()
    assert estado.get("version") == "3" and estado["fotos"] >= 6, estado
    print("estado: fotos=%s videos=%s modelos=%s" % (estado["fotos"], estado["videos"],
                                                     list(estado["modelos"])))

    lst = a.listar({"limite": 12, "orden": "recientes"})
    assert lst["total"] >= 6 and len(lst["items"]) >= 6, lst
    print("listar: total=%s items=%s" % (lst["total"], len(lst["items"])))
    fid = lst["items"][0]["id"]

    fac = a.facetas()
    assert "categorias" in fac and "etiquetas" in fac and "personas" in fac, fac
    print("facetas: categorias=%s etiquetas=%s personas=%s"
          % (len(fac["categorias"]), len(fac["etiquetas"]), len(fac["personas"])))

    det = a.detalle(fid)
    assert det["ok"] and det["item"]["id"] == fid, det
    print("detalle: %s | caras=%s | sims=%s | etiquetas=%s"
          % (det["item"]["nombre"], len(det.get("caras", [])),
             len(det.get("similares", [])), len(det["item"]["etiquetas"])))

    th = a.miniaturas([fid], 320)
    uri = th.get(str(fid))
    assert uri and uri.startswith("data:image/jpeg"), str(th)[:120]
    print("miniaturas: data-uri ok (%d chars)" % len(uri))

    u = thumbs.data_uri(rutas[0], 999, 123.0, 320, tmp / "salida" / "thumbs")
    assert u and u.startswith("data:image/jpeg")
    print("thumbs.data_uri: ok")

    # 3) ciclo de vida: etiquetar, álbum, persona, favorito, papelera, deshacer
    r = a.etiquetar([fid], "prueba")
    assert r["ok"], r
    al = a.album_crear("Smoke")
    assert al["ok"], al
    aid = al["id"]
    r = a.album_anadir([fid], aid)
    assert r["ok"] and r["n"] == 1, r
    assert any(x["id"] == aid for x in a.albums_lista())
    assert a.album_renombrar(aid, "Smoke2")["ok"]
    r = a.persona_crear("Ana")
    assert r["ok"] and r["nombre"] == "Ana", r
    assert a.favorito([fid], True)["ok"]
    assert a.papelera([fid])["ok"]
    tr = a.listar({"papelera": True, "limite": 500})
    assert any(x["id"] == fid for x in tr["items"]), tr
    assert a.restaurar([fid])["ok"]
    print("ciclo de vida (etiqueta/álbum/persona/favorito/papelera/restaurar): ok")
    print("deshacer:", a.deshacer())

    # 4) informe y duplicados sobre el manifiesto
    inf = a.informe()
    assert inf and inf["resumen"]["total"] >= 6, inf
    print("informe:", inf["resumen"])
    dups = a.duplicados()
    assert "grupos" in dups, dups
    print("duplicados: fuente=%s grupos=%s" % (dups["fuente"], len(dups["grupos"])))

    # 5) ajustes y catálogo (el JSON comparte nombre con la GUI tk: guarda «Vaporwave»)
    assert a.guardar_ajustes("vaporwave", "claro")["ok"]
    aj = a._leer_ajustes()
    assert aj["tema"] == "Vaporwave" and aj["modo"] == "claro", aj
    ajw = a.estado()["ajustes"]
    assert ajw["tema"] == "vaporwave" and ajw["modo"] == "claro", ajw
    assert a.usar_catalogo(str(tmp / "catalog.db"))["ok"]
    print("ajustes/usar_catalogo: ok")

    # 6) indexar vía API (hilo real + progreso + manifiesto).
    #    Ojo: imágenes distintas (semilla otra) — el pipeline reanuda por hash (ORG-5)
    fotos2 = tmp / "fotos2"; fotos2.mkdir()
    crear_imagenes(fotos2, n=3, semilla=99)
    r = a.indexar(str(fotos2), etiquetas="gato,perro")
    assert r["ok"], r
    t0 = time.time()
    while a.progreso()["activa"] and time.time() - t0 < 120:
        time.sleep(0.3)
    p = a.progreso()
    assert not p["activa"], p
    assert not p.get("error"), p
    lst2 = a.listar({"limite": 12})
    assert lst2["total"] >= 9, lst2
    print("indexar (hilo): %s -> total catálogo=%s" % (p.get("mensaje"), lst2["total"]))

    # 7) cancelar sin tarea y progreso en reposo
    r = a.cancelar()
    assert r["ok"] is False, r
    assert a.progreso()["activa"] is False
    print("cancelar/progreso en reposo: ok")

    print("\nSMOKE OK — API de gui_web responde con las formas que consume el frontend")
    return 0


if __name__ == "__main__":
    sys.exit(main())
