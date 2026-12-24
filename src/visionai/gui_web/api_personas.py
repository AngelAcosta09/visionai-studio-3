"""Mixin de personas y correcciones faciales (FAC) para Api (Fase 7)."""
from __future__ import annotations

import json
from pathlib import Path

from .. import config


def _parse_bbox(raw) -> list[int] | None:
    if not raw:
        return None
    try:
        vals = json.loads(raw) if isinstance(raw, str) else raw
        if isinstance(vals, (list, tuple)) and len(vals) == 4:
            x1, y1, x2, y2 = (int(round(float(v))) for v in vals)
            if x1 >= 0 and y1 >= 0 and x2 > x1 and y2 > y1:
                return [x1, y1, x2, y2]
    except Exception:
        pass
    return None


def _face_gallery(cat, engine=None):
    """Carga perezosa de `FaceGallery` para no arrastrar `engines.faces` al arrancar."""
    from ..gallery import FaceGallery
    return FaceGallery(cat, engine=engine)


class ApiPersonasMixin:
    """Gestión de identidades, fusiones, rechazos y asociación de rostros."""

    def personas_lista(self, _cat=None) -> list:
        def _query(cat):
            return cat.con.execute(
                "SELECT p.id, p.name, p.cover_file_id, p.cover_bbox, "
                "(SELECT 1 FROM files fc WHERE fc.id = p.cover_file_id AND fc.in_trash=0) AS cover_activa, "
                "COUNT(fl.id) n, "
                "COUNT(DISTINCT CASE WHEN f.id IS NOT NULL AND f.in_trash=0 THEN fl.file_id END) AS archivos, "
                "COUNT(DISTINCT CASE WHEN f.id IS NOT NULL AND f.in_trash=0 AND f.is_video=0 THEN fl.file_id END) AS fotos, "
                "COUNT(DISTINCT CASE WHEN f.id IS NOT NULL AND f.in_trash=0 AND f.is_video=1 THEN fl.file_id END) AS videos, "
                "(SELECT fl2.file_id FROM face_links fl2 "
                " JOIN files f2 ON f2.id = fl2.file_id "
                " WHERE fl2.person_id=p.id AND fl2.state!='rejected' AND f2.in_trash=0 "
                " ORDER BY f2.is_video ASC, fl2.id ASC LIMIT 1) AS portada, "
                "(SELECT fl2.bbox FROM face_links fl2 "
                " JOIN files f2 ON f2.id = fl2.file_id "
                " WHERE fl2.person_id=p.id AND fl2.state!='rejected' AND f2.in_trash=0 "
                " ORDER BY f2.is_video ASC, fl2.id ASC LIMIT 1) AS portada_bbox "
                "FROM persons p "
                "LEFT JOIN face_links fl ON fl.person_id=p.id AND fl.state!='rejected' "
                "LEFT JOIN files f ON f.id=fl.file_id "
                "GROUP BY p.id "
                "HAVING p.name IS NOT NULL OR COUNT(fl.id) > 0 "
                "ORDER BY archivos DESC, p.id ASC").fetchall()
        if _cat is not None:
            filas = _query(_cat)
        else:
            with self._cat() as cat:
                filas = _query(cat)
        out = []
        for r in filas:
            usa_custom = bool(r["cover_file_id"] and r["cover_activa"])
            pid_port = r["cover_file_id"] if usa_custom else r["portada"]
            bbox_raw = r["cover_bbox"] if usa_custom else r["portada_bbox"]
            out.append({
                "id": int(r["id"]),
                "nombre": r["name"] or f"Persona {r['id']}",
                "anonyma": r["name"] is None,
                "n": int(r["n"]),
                "archivos": int(r["archivos"] or 0),
                "fotos": int(r["fotos"] or 0),
                "videos": int(r["videos"] or 0),
                "portada_id": pid_port,
                "portada_bbox": _parse_bbox(bbox_raw),
            })
        return out

    def persona_portada(self, person_id, file_id) -> dict:
        """Elige explícitamente la foto de presentación de una persona."""
        try:
            pid = int(person_id)
            fid = int(file_id)
        except (TypeError, ValueError):
            return {"ok": False, "mensaje": "Persona o archivo no válidos."}
        with self._cat() as cat:
            f = cat.con.execute("SELECT id FROM files WHERE id=? AND in_trash=0", (fid,)).fetchone()
            if f is None:
                return {"ok": False, "mensaje": "Ese archivo no está disponible en el catálogo."}
            fl = cat.con.execute(
                "SELECT bbox FROM face_links WHERE file_id=? AND person_id=? AND state!='rejected' ORDER BY id LIMIT 1",
                (fid, pid),
            ).fetchone()
            bbox = _parse_bbox(fl["bbox"]) if fl else None
            if not cat.set_person_cover(pid, fid, bbox):
                return {"ok": False, "mensaje": "Esa persona ya no existe."}
        return {
            "ok": True,
            "person_id": pid,
            "portada_id": fid,
            "portada_bbox": bbox,
            "mensaje": "Foto de presentación actualizada.",
        }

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

    def detectar_rostros(self, incluir_videos: bool = True) -> dict:
        """Detecta rostros en la biblioteca y los agrupa en personas automáticamente."""
        estado = self._estado_modelos()
        buffalo_path = config.find_model(config.BUFFALO_L) if self._face_engine is None else None
        if self._face_engine is None and (
            not estado["buffalo"]
            or not buffalo_path
            or not any(p.is_file() for p in Path(buffalo_path).glob("*.onnx"))
        ):
            return {
                "ok": False,
                "mensaje": "Faltan los pesos de buffalo_l para detectar rostros (colócalos en models/buffalo_l).",
                "modelos_faltantes": ["buffalo_l"],
            }

        def fn(reportar, cancelar):
            from ..core.library_analysis import detectar_y_agrupar_rostros
            face_engine = self._face_engine
            creado = False
            if face_engine is None:
                from ..engines.faces import FaceEngine
                face_engine = FaceEngine()
                creado = True
            try:
                with self._cat() as cat:
                    return detectar_y_agrupar_rostros(
                        cat, face_engine, reportar, cancelar,
                        incluir_videos=bool(incluir_videos),
                    )
            finally:
                if creado:
                    face_engine = None
                    self._liberar_memoria()

        return self._lanzar("detectar_rostros", fn, "Detectando y agrupando rostros…")

    def agrupar_rostros(self) -> dict:
        def fn(reportar, cancelar):
            from ..core.library_analysis import agrupar_pendientes
            with self._cat() as cat:
                return agrupar_pendientes(cat, reportar, cancelar)
        return self._lanzar("agrupar", fn, "Agrupando rostros…")

    def reorganizar_rostros(self) -> dict:
        """Expulsa intrusos de personas grandes, fusiona anónimas duplicadas y reagrupa."""
        def fn(reportar, cancelar):
            from ..core.library_analysis import reorganizar_rostros as _reorg
            with self._cat() as cat:
                return _reorg(cat, reportar, cancelar)
        return self._lanzar("reorganizar_rostros", fn, "Reorganizando y limpiando rostros…")

    def _asociar_directo(self, cat, ids: list[int], pid: int, *, fusionar_previas: bool = False) -> dict:
        """Asocia archivos (fotos o vídeos, con o sin detección previa) a `pid` sin duplicar.

        - Si un archivo ya estaba asignado a `pid` (state != 'rejected'), se omite (`ya_estaban`).
        - Si no tiene ningún `face_link`, crea un vínculo manual (`bbox=[0,0,0,0]`, `state='accepted'`)
          para permitir asociar cualquier foto o vídeo desde el visor en <5 ms sin bloquearse.
        - Si `fusionar_previas=True` y todos los archivos seleccionados pertenecían a persona(s)
          anónima(s) distinta(s), fusiona esas personas previas hacia `pid` para evitar duplicadas.
        """
        cambios = []
        ya_estaban = 0
        prev_pids_anon: set[int] = set()
        for fid in ids:
            row = cat.get_file(fid)
            if row is None:
                continue
            links = cat.links_for_file(fid)
            if any(l["person_id"] == pid and l["state"] != "rejected" for l in links):
                ya_estaban += 1
                continue
            if not links:
                lid = cat.add_face_link(fid, (0, 0, 0, 0), person_id=pid, state="accepted")
                if lid > 0:
                    cambios.append({"link_id": lid, "prev_person_id": None, "prev_state": "auto"})
                continue
            for l in links:
                if l["person_id"] == pid and l["state"] != "rejected":
                    continue
                if l["person_id"] is not None and int(l["person_id"]) != pid:
                    p_prev = cat.con.execute("SELECT name FROM persons WHERE id=?", (int(l["person_id"]),)).fetchone()
                    if p_prev is not None and p_prev["name"] is None:
                        prev_pids_anon.add(int(l["person_id"]))
                cambios.append({"link_id": int(l["id"]), "prev_person_id": l["person_id"], "prev_state": l["state"]})
                cat.set_link_person(int(l["id"]), pid, "accepted")
        if cambios:
            cat.record_correction("face_assign", person_id=pid, payload={"cambios": cambios})
        fusionadas = 0
        if fusionar_previas and prev_pids_anon:
            for orig in sorted(prev_pids_anon):
                try:
                    cat.person_fusionar(orig, pid)
                    fusionadas += 1
                except Exception:
                    continue
        cat.mark_files_reviewed(ids, True)
        return {"cambios": len(cambios), "ya_estaban": ya_estaban, "fusionadas": fusionadas}

    def caras_asociar(self, ids, person_id, fusionar_previas: bool = False) -> dict:
        """Acción ligera directa: asocia fotos o vídeos a `person_id` sin duplicados
        y sin bloquearse aunque haya procesos pesados de IA/duplicados en curso."""
        ids = list(dict.fromkeys(int(i) for i in (ids or [])))
        pid = int(person_id)
        if not ids:
            return {"ok": False, "mensaje": "Selecciona primero fotos o vídeos."}
        with self._cat() as cat:
            res = self._asociar_directo(cat, ids, pid, fusionar_previas=bool(fusionar_previas))
        partes = []
        if res["cambios"]:
            partes.append(f"{res['cambios']} vínculo(s) asociados")
        if res["fusionadas"]:
            partes.append(f"{res['fusionadas']} persona(s) previas fusionadas")
        if res["ya_estaban"]:
            partes.append(f"{res['ya_estaban']} ya pertenecía(n) a esta persona")
        msg = (" · ".join(partes) + ". Deshacible.") if partes else "Sin cambios."
        return {
            "ok": True,
            "directo": True,
            "cambios": res["cambios"],
            "ya_estaban": res["ya_estaban"],
            "fusionadas": res["fusionadas"],
            "mensaje": msg,
        }

    def caras_crear_y_asociar(self, ids, nombre, fusionar_previas: bool = True) -> dict:
        """Crea (o reutiliza) una persona por nombre y asocia los archivos seleccionados;
        si venían de persona(s) anónima(s) previa(s), las fusiona automáticamente."""
        ids = list(dict.fromkeys(int(i) for i in (ids or [])))
        nombre = str(nombre or "").strip()
        if not ids or not nombre:
            return {"ok": False, "mensaje": "Selecciona archivos e indica un nombre."}
        with self._cat() as cat:
            persona = cat.get_person_by_name(nombre)
            pid = int(persona["id"]) if persona else cat.create_person(nombre)
            res = self._asociar_directo(cat, ids, pid, fusionar_previas=bool(fusionar_previas))
        suf_f = f" ({res['fusionadas']} persona(s) previas fusionadas)" if res["fusionadas"] else ""
        suf_y = f" · {res['ya_estaban']} ya estaba(n)" if res["ya_estaban"] else ""
        return {
            "ok": True,
            "directo": True,
            "cambios": res["cambios"],
            "ya_estaban": res["ya_estaban"],
            "fusionadas": res["fusionadas"],
            "person_id": pid,
            "nombre": nombre,
            "mensaje": f"Asociado a «{nombre}»{suf_f}{suf_y}. Deshacible.",
        }

    def caras_rechazar(self, ids, person_id) -> dict:
        """Acción ligera inmediata (solo SQLite, <5 ms): funciona siempre incluso
        mientras corre un proceso pesado en segundo plano."""
        ids = [int(i) for i in (ids or [])]
        pid = int(person_id)
        if not ids:
            return {"ok": False, "mensaje": "Selecciona primero fotos."}
        with self._cat() as cat:
            gal = _face_gallery(cat, engine=self._face_engine)
            cambios = gal.reject_from_person(ids, pid)
        return {
            "ok": True,
            "directo": True,
            "cambios": len(cambios),
            "mensaje": (f"Marcado como «no pertenece» ({len(cambios)} rostro(s)). Deshacible."
                        if cambios else "Esta foto ya no estaba asignada a esa persona."),
        }
