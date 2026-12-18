"""Informe final + cola de revisión a partir del manifest (T17, ORG-4, DEC-4).

Procesa el manifest (dict) sin tocar modelos ni archivos: solo resume, cuenta por
categoría, lista la cola de revisión (con motivo y top-3) y los grupos de
duplicados señalando cuál conservar. `core/` no importa `gui/`.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Report:
    resumen: dict
    por_categoria: dict
    cola_revision: list = field(default_factory=list)
    duplicados: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"resumen": self.resumen, "por_categoria": self.por_categoria,
                "cola_revision": self.cola_revision, "duplicados": self.duplicados}


def build(manifest: dict) -> Report:
    files = manifest.get("files", [])
    por_categoria: dict = {}
    cola_revision: list = []
    grupos: dict = {}
    for f in files:
        if f.get("decision") == "organize" and f.get("category"):
            por_categoria[f["category"]] = por_categoria.get(f["category"], 0) + 1
        if f.get("decision") == "revision":
            cola_revision.append({"path": f.get("path"), "reasons": f.get("reasons", []),
                                  "top3": f.get("top3", []), "error": f.get("error")})
        g = f.get("duplicate_group")
        if g is not None:
            grupos.setdefault(g, []).append(f)
    duplicados = []
    for g, members in sorted(grupos.items()):
        duplicados.append({
            "grupo": g,
            "archivos": [m.get("path") for m in members],
            "conservar": next((m.get("path") for m in members if m.get("is_best_of_group")), None),
        })
    resumen = {
        "carpeta": manifest.get("folder"),
        "total": manifest.get("total", len(files)),
        "organizadas": manifest.get("organized", 0),
        "revision": manifest.get("revision", len(cola_revision)),
        "grupos_duplicados": manifest.get("duplicate_groups", len(duplicados)),
        "errores": manifest.get("errors", 0),
        "duracion_s": manifest.get("duration_s"),
    }
    return Report(resumen=resumen, por_categoria=por_categoria,
                  cola_revision=cola_revision, duplicados=duplicados)


def render_text(report: Report) -> str:
    r = report.resumen
    lineas = [
        "Informe de organización",
        f"Carpeta: {r.get('carpeta')}",
        f"Total: {r['total']}  |  Organizadas: {r['organizadas']}  |  En revisión: {r['revision']}",
        f"Grupos de duplicados: {r['grupos_duplicados']}  |  Errores: {r['errores']}",
        "",
        "Por categoría:",
    ]
    if report.por_categoria:
        for cat, n in sorted(report.por_categoria.items(), key=lambda kv: (-kv[1], kv[0])):
            lineas.append(f"  {cat}: {n}")
    else:
        lineas.append("  (ninguna)")
    lineas.append("")
    lineas.append(f"Cola de revisión ({len(report.cola_revision)}):")
    for item in report.cola_revision:
        motivos = "; ".join(item["reasons"]) if item["reasons"] else "sin motivo"
        lineas.append(f"  {item['path']}  ->  {motivos}")
    if report.duplicados:
        lineas.append("")
        lineas.append("Duplicados (conservar el marcado):")
        for d in report.duplicados:
            otros = len(d["archivos"]) - 1
            lineas.append(f"  Grupo {d['grupo']}: conservar {d['conservar']}  |  otros: {otros}")
    return "\n".join(lineas)