"""Mixin de personas y correcciones faciales (FAC) para Api (Fase 7)."""
from __future__ import annotations

from ..gallery import FaceGallery


class ApiPersonasMixin:
    """Gestión de identidades, fusiones, rechazos y asociación de rostros."""

    def personas_lista(self) -> list:
        with self._cat() as cat:
            filas = cat.con.execute(
                "SELECT p.id, p.name, COUNT(fl.id) n, "
                "(SELECT fl2.file_id FROM face_links fl2 WHERE fl2.person_id=p.id "
                " AND fl2.state!='rejected' ORDER BY fl2.id LIMIT 1) AS portada "
                "FROM persons p LEFT JOIN face_links fl ON fl.person_id=p.id "
                "AND fl.state!='rejected' GROUP BY p.id ORDER BY p.id").fetchall()
        return [{"id": int(r["id"]), "nombre": r["name"] or f"Persona {r['id']}",
                 "anonyma": r["name"] is None, "n": int(r["n"]), "portada_id": r["portada"]}
                for r in filas]

    def persona_crear(self, nombre) -> dict:
        nombre = str(nombre or "").strip() or None
        with self._cat() as cat:
            if nombre:
                existente = cat.get_person_by_name(nombre)
                if existente:
                    return {"ok": True, "id": int(existente["id"]), "nombre": nombre}
            pid = cat.create_person(nombre)
        return {"ok": True, "id": pid, "nombre": nombre or f"Persona {pid}"}

    def persona_renombrar(self, person_id, nombre) -> dict:
        nombre = str(nombre or "").strip()
        if not nombre:
            return {"ok": False, "mensaje": "El nombre está vacío."}
        with self._cat() as cat:
            cat.rename_person(int(person_id), nombre)
        return {"ok": True}

    def persona_borrar(self, person_id) -> dict:
        with self._cat() as cat:
            cat.delete_person(int(person_id))
        return {"ok": True, "mensaje": "Persona eliminada; sus rostros quedaron sin asignar."}

    def persona_fusionar(self, origen_id, destino_id) -> dict:
        """Fusiona la persona origen en la destino (deshacible con «Deshacer»)."""
        try:
            o, d = int(origen_id), int(destino_id)
        except (TypeError, ValueError):
            return {"ok": False, "mensaje": "Persona no válida."}
        if o == d:
            return {"ok": False, "mensaje": "Elige dos personas distintas."}
        with self._cat() as cat:
            try:
                r = cat.person_fusionar(o, d)
            except ValueError as exc:
                return {"ok": False, "mensaje": str(exc)}
            except Exception as exc:
                return {"ok": False, "mensaje": f"No se pudo fusionar: {type(exc).__name__}: {exc}"}
        if r["n_links"]:
            return {"ok": True, "n": r["n_links"],
                    "mensaje": (f"Fusión completada: {r['n_links']} rostro(s) pasaron a la persona "
                                "destino. Deshacible desde «Deshacer».")}
        return {"ok": True, "n": 0,
                "mensaje": "Fusión completada (la persona origen no tenía rostros asignados). Deshacible."}

    def personas_fusionar(self, ids, destino_id=None) -> dict:
        """Fusiona varias personas seleccionadas en una sola identidad (FAC-8 en lote)."""
        lista = []
        for i in (ids or []):
            try:
                n = int(i)
            except (TypeError, ValueError):
                return {"ok": False, "mensaje": "Persona no válida."}
            if n not in lista:
                lista.append(n)
        if len(lista) < 2:
            return {"ok": False, "mensaje": "Selecciona al menos dos personas para fusionar."}
        try:
            destino = int(destino_id) if destino_id is not None else lista[0]
        except (TypeError, ValueError):
            return {"ok": False, "mensaje": "Persona no válida."}
        if destino not in lista:
            return {"ok": False, "mensaje": "La persona destino debe estar entre las seleccionadas."}
        origenes = [i for i in lista if i != destino]
        with self._cat() as cat:
            try:
                r = cat.person_fusionar_lote(destino, origenes)
            except ValueError as exc:
                return {"ok": False, "mensaje": str(exc)}
            except Exception as exc:
                return {"ok": False, "mensaje": f"No se pudo fusionar: {type(exc).__name__}: {exc}"}
        if r["n_links"]:
            return {"ok": True, "n": r["n_links"],
                    "mensaje": (f"Fusión completada: {r['n_links']} rostro(s) de "
                                f"{r['n_origenes']} personas pasaron a «{r['nombre_destino']}». "
                                "Deshacible con un solo «Deshacer».")}
        return {"ok": True, "n": 0,
                "mensaje": ("Fusión completada (las personas origen no tenían rostros asignados). "
                            "Deshacible con un solo «Deshacer».")}

    def personas_rechazar(self, ids) -> dict:
        """Marca «no son personas» los rostros de las personas seleccionadas."""
        try:
            pid_ids = sorted({int(i) for i in (ids or [])})
        except (TypeError, ValueError):
            return {"ok": False, "mensaje": "Persona no válida."}
        if not pid_ids:
            return {"ok": False, "mensaje": "Selecciona primero personas."}
        with self._cat() as cat:
            try:
                cambios = cat.face_reject_personas(pid_ids)
            except Exception as exc:
                return {"ok": False, "mensaje": f"No se pudieron marcar: {type(exc).__name__}: {exc}"}
        if not cambios:
            return {"ok": True, "n": 0,
                    "mensaje": "Esas personas no tenían rostros asignados que marcar."}
        return {"ok": True, "n": len(cambios),
                "mensaje": (f"{len(cambios)} rostro(s) marcados como «no son personas». "
                            "Deshacible con un solo «Deshacer».")}

    def agrupar_rostros(self) -> dict:
        def fn(reportar, cancelar):
            from ..core.library_analysis import agrupar_pendientes
            with self._cat() as cat:
                return agrupar_pendientes(cat, reportar, cancelar)
        return self._lanzar("agrupar", fn, "Agrupando rostros…")

    def caras_asociar(self, ids, person_id) -> dict:
        ids = [int(i) for i in (ids or [])]
        pid = int(person_id)
        if not ids:
            return {"ok": False, "mensaje": "Selecciona primero fotos."}

        def fn(reportar, cancelar):
            with self._cat() as cat:
                gal = FaceGallery(cat, engine=self._face_engine)
                cambios = gal.assign_to_person(
                    ids, pid, progress=lambda h, t: reportar(h, t, f"{h} de {t} fotos"),
                    cancel=cancelar)
            return {"cambios": len(cambios)}
        return self._lanzar("caras", fn, "Asociando rostros…")

    def caras_crear_y_asociar(self, ids, nombre) -> dict:
        ids = [int(i) for i in (ids or [])]
        nombre = str(nombre or "").strip()
        if not ids or not nombre:
            return {"ok": False, "mensaje": "Selecciona fotos e indica un nombre."}

        def fn(reportar, cancelar):
            with self._cat() as cat:
                persona = cat.get_person_by_name(nombre)
                pid = int(persona["id"]) if persona else cat.create_person(nombre)
                gal = FaceGallery(cat, engine=self._face_engine)
                cambios = gal.assign_to_person(
                    ids, pid, progress=lambda h, t: reportar(h, t, f"{h} de {t} fotos"),
                    cancel=cancelar)
            return {"cambios": len(cambios), "person_id": pid}
        return self._lanzar("caras", fn, f"Creando «{nombre}» y asociando rostros…")

    def caras_rechazar(self, ids, person_id) -> dict:
        ids = [int(i) for i in (ids or [])]
        pid = int(person_id)
        if not ids:
            return {"ok": False, "mensaje": "Selecciona primero fotos."}

        def fn(reportar, cancelar):
            with self._cat() as cat:
                gal = FaceGallery(cat, engine=self._face_engine)
                cambios = gal.reject_from_person(
                    ids, pid, progress=lambda h, t: reportar(h, t, f"{h} de {t} fotos"),
                    cancel=cancelar)
            return {"cambios": len(cambios)}
        return self._lanzar("caras", fn, "Marcando rostros como «no pertenece»…")
