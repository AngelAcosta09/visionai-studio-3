"""Tests de la CLI (T18): parser + comandos de catálogo sobre un catálogo temporal.
No usa modelos pesados (`indexar`/`face-*` se prueban con sus propios módulos)."""
from __future__ import annotations

import json
import types

from visionai import cli
from visionai.core.catalog import Catalog


def _args(**kw):
    base = {"catalog": None, "json": False}
    base.update(kw)
    return types.SimpleNamespace(**base)


def test_parser_dispatch():
    p = cli.build_parser()
    ns = p.parse_args(["tag-add", "3", "gato"])
    assert ns.comando == "tag-add"
    assert ns.file_id == 3 and ns.tag == "gato"
    assert ns.catalog is None and ns.json is False
    ns2 = p.parse_args(["--json", "--catalog", "x.db", "tags"])
    assert ns2.json is True and ns2.catalog == "x.db"


def test_tag_add_rm_tags(tmp_path, capsys):
    db = str(tmp_path / "cat.db")
    cat = Catalog(db)
    fid = cat.add_file("f.jpg", hash="h")
    cat.close()
    cli.cmd_tag_add(_args(catalog=db, file_id=fid, tag="gato"))
    assert "gato" in capsys.readouterr().out
    cat = Catalog(db)
    assert "gato" in [t["name"] for t in cat.all_tags()]
    cat.close()
    cli.cmd_tag_rm(_args(catalog=db, file_id=fid, tag="gato"))
    capsys.readouterr()
    cat = Catalog(db)
    assert cat.tags_for_file(fid) == []
    cat.close()


def test_albumes(tmp_path, capsys):
    db = str(tmp_path / "cat.db")
    cat = Catalog(db)
    fid = cat.add_file("f.jpg", hash="h")
    cat.close()
    cli.cmd_album_create(_args(catalog=db, nombre="Viaje"))
    capsys.readouterr()
    cat = Catalog(db)
    alb = cat.list_albums()[0]
    cat.close()
    cli.cmd_album_add(_args(catalog=db, album_id=alb["id"], file_id=fid))
    capsys.readouterr()
    cat = Catalog(db)
    assert fid in cat.album_file_ids(alb["id"])
    cat.close()
    cli.cmd_album_rm(_args(catalog=db, album_id=alb["id"], file_id=fid))
    capsys.readouterr()
    cat = Catalog(db)
    assert fid not in cat.album_file_ids(alb["id"])
    cat.close()


def test_personas(tmp_path, capsys):
    db = str(tmp_path / "cat.db")
    cli.cmd_person_create(_args(catalog=db, nombre="Ana"))
    assert "Ana" in capsys.readouterr().out
    cat = Catalog(db)
    assert any(p["name"] == "Ana" for p in cat.list_persons())
    cat.close()


def test_favorite_trash_restore_undo(tmp_path, capsys):
    db = str(tmp_path / "cat.db")
    cat = Catalog(db)
    fid = cat.add_file("f.jpg", hash="h")
    cat.close()
    cli.cmd_favorite(_args(catalog=db, file_id=fid, on=True))
    capsys.readouterr()
    cat = Catalog(db)
    assert cat.get_file(fid)["favorite"] == 1
    cat.close()
    cli.cmd_trash(_args(catalog=db, file_id=fid))
    capsys.readouterr()
    cat = Catalog(db)
    assert cat.get_file(fid)["in_trash"] == 1
    cat.close()
    cli.cmd_restore(_args(catalog=db, file_id=fid))
    capsys.readouterr()
    cat = Catalog(db)
    assert cat.get_file(fid)["in_trash"] == 0
    cat.close()
    cli.cmd_undo(_args(catalog=db, kind=None))
    assert "Nada que deshacer" in capsys.readouterr().out


def test_informe_texto(tmp_path, capsys):
    man = {
        "folder": "/x", "total": 2, "organized": 1, "revision": 1,
        "duplicate_groups": 0, "errors": 0, "duration_s": 1.0,
        "files": [
            {"path": "/x/a.jpg", "decision": "organize", "category": "gato", "reasons": [],
             "top3": [], "error": None, "duplicate_group": None, "is_best_of_group": False},
            {"path": "/x/b.jpg", "decision": "revision", "category": None, "reasons": ["borrosa"],
             "top3": [], "error": None, "duplicate_group": None, "is_best_of_group": False},
        ],
    }
    mp = tmp_path / "man.json"
    mp.write_text(json.dumps(man), encoding="utf-8")
    cli.cmd_informe(_args(manifest=str(mp)))
    out = capsys.readouterr().out
    assert "Informe de organización" in out
    assert "gato: 1" in out


def test_informe_json(tmp_path, capsys):
    man = {"folder": "/x", "total": 0, "organized": 0, "revision": 0,
           "duplicate_groups": 0, "errors": 0, "duration_s": 0, "files": []}
    mp = tmp_path / "man.json"
    mp.write_text(json.dumps(man), encoding="utf-8")
    cli.cmd_informe(_args(json=True, manifest=str(mp)))
    data = json.loads(capsys.readouterr().out)
    assert data["resumen"]["total"] == 0