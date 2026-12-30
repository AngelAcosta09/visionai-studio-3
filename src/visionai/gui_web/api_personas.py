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


def _podar_personas_vacias(cat, candidatas) -> list[dict]:
    """Elimina de `persons` cualquier persona candidata que se haya quedado con 0 archivos
    activos (no rechazados y fuera de papelera). Devuelve `[{'id', 'nombre'}]` para poder
    restaurarlas íntegras con «Deshacer»."""
    pids = sorted({int(p) for p in (candidatas or []) if p is not None})
    if not pids:
        return []
    eliminadas: list[dict] = []
    for pid in pids:
        row_p = cat.con.execute("SELECT id, name FROM persons WHERE id=?", (pid,)).fetchone()
        if row_p is None:
            continue
        tiene_activo = cat.con.execute(
            "SELECT 1 FROM face_links fl JOIN files f ON f.id = fl.file_id "
            "WHERE fl.person_id = ? AND fl.state != 'rejected' AND f.in_trash = 0 LIMIT 1",
            (pid,),
        ).fetchone()
        if tiene_activo is None:
            # Limpiar cualquier enlace residual (p. ej. rechazado/en papelera) antes de borrar
            cat.con.execute("UPDATE face_links SET person_id = NULL WHERE person_id = ?", (pid,))
            cat.con.execute("DELETE FROM persons WHERE id = ?", (pid,))
            eliminadas.append({"id": pid, "nombre": row_p["name"]})
    if eliminadas:
        cat.con.commit()
    return eliminadas


def _adjuntar_eliminadas_a_ultima_correccion(cat, kind: str, eliminadas: list[dict]) -> None:
    """Guarda `personas_eliminadas` en el payload de la última corrección `kind`
    para que un solo «Deshacer» restaure tanto los vínculos como las personas podadas."""
    if not eliminadas:
        return
    row = cat.con.execute(
        "SELECT id, payload FROM corrections WHERE kind = ? ORDER BY id DESC LIMIT 1",
        (kind,),
    ).fetchone()
    if row is None:
        return
    payload = json.loads(row["payload"]) if row["payload"] else {}
    prev = payload.get("personas_eliminadas") or []
    vistos = {int(x["id"]) for x in prev if isinstance(x, dict) and x.get("id") is not None}
    for e in eliminadas:
        if int(e["id"]) not in vistos:
            prev.append(e)
            vistos.add(int(e["id"]))
    payload["personas_eliminadas"] = prev
    cat.con.execute(
        "UPDATE corrections SET payload = ? WHERE id = ?",
        (json.dumps(payload), int(row["id"])),
    )
    cat.con.commit()


class ApiPersonasMixin:
    """Gestión de identidades, fusiones, rechazos y asociación de rostros."""

    def _formatear_filas_personas(self, filas) -> list:
        out = []
        for r in filas:
            claves = r.keys() if hasattr(r, "keys") else ()
            usa_custom = bool(r["cover_file_id"] and r["cover_activa"])
            pid_port = r["cover_file_id"] if usa_custom else r["portada"]
            bbox_raw = r["cover_bbox"] if usa_custom else r["portada_bbox"]
            archivos = int(r["archivos"] or 0)
            blur18_n = int(r["blur18_n"] or 0) if "blur18_n" in claves else 0
            todos_blur = bool(archivos > 0 and blur18_n >= archivos)
            out.append({
                "id": int(r["id"]),
                "nombre": r["name"] or f"Persona {r['id']}",
                "anonyma": r["name"] is None,
                "n": int(r["n"]),
                "archivos": archivos,
                "fotos": int(r["fotos"] or 0),
                "videos": int(r["videos"] or 0),
                "portada_id": pid_port,
                "portada_bbox": _parse_bbox(bbox_raw),
                "blur18": todos_blur,
                "blur18_n": blur18_n,
            })
        return out

    def personas_lista(self, _cat=None) -> list:
        """Lista todas las identidades colapsando `(person_id, file_id)` por índice
        cubriente antes de unir con `files` (>2× más rápido en catálogos de 100k+).
        Respeta automáticamente el modo «Ocultar +18» ocultando archivos/personas marcados."""
        ocultar_b18 = hasattr(self, "_blur18_ocultar_activo") and self._blur18_ocultar_activo()
        vis_expr = "f.id IS NOT NULL AND f.in_trash=0 AND COALESCE(f.blur18, 0)=0" if ocultar_b18 else "f.id IS NOT NULL AND f.in_trash=0"
        cov_expr = "fc.id IS NOT NULL AND fc.in_trash=0 AND COALESCE(fc.blur18, 0)=0" if ocultar_b18 else "fc.id IS NOT NULL AND fc.in_trash=0"
        where_pers = "COALESCE(a.archivos, 0) > 0" if ocultar_b18 else "(p.name IS NOT NULL OR COALESCE(a.n, 0) > 0)"

        def _query(cat):
            return cat.con.execute(
                "WITH pf AS ("
                "  SELECT fl.person_id, fl.file_id, COUNT(*) AS rostros, MIN(fl.id) AS first_fl_id "
                "  FROM face_links fl "
                "  WHERE fl.person_id IS NOT NULL AND fl.state != 'rejected' "
                "  GROUP BY fl.person_id, fl.file_id"
                "), agg AS ("
                "  SELECT pf.person_id, "
                f"         SUM(CASE WHEN {vis_expr} THEN pf.rostros ELSE 0 END) AS n, "
                f"         SUM(CASE WHEN {vis_expr} THEN 1 ELSE 0 END) AS archivos, "
                f"         SUM(CASE WHEN {vis_expr} AND f.is_video=0 THEN 1 ELSE 0 END) AS fotos, "
                f"         SUM(CASE WHEN {vis_expr} AND f.is_video=1 THEN 1 ELSE 0 END) AS videos, "
                f"         SUM(CASE WHEN {vis_expr} AND f.blur18!=0 THEN 1 ELSE 0 END) AS blur18_n, "
                f"         MIN(CASE WHEN {vis_expr} THEN "
                "               (CASE WHEN f.is_video=0 THEN pf.first_fl_id ELSE pf.first_fl_id + 10000000000 END) "
                "             END) AS best_key "
                "  FROM pf LEFT JOIN files f ON f.id = pf.file_id "
                "  GROUP BY pf.person_id"
                ") "
                "SELECT p.id, p.name, p.cover_file_id, p.cover_bbox, "
                f"       CASE WHEN {cov_expr} THEN 1 ELSE 0 END AS cover_activa, "
                "       COALESCE(a.n, 0) AS n, "
                "       COALESCE(a.archivos, 0) AS archivos, "
                "       COALESCE(a.fotos, 0) AS fotos, "
                "       COALESCE(a.videos, 0) AS videos, "
                "       COALESCE(a.blur18_n, 0) AS blur18_n, "
                "       bf.file_id AS portada, bf.bbox AS portada_bbox "
                "FROM persons p "
                "LEFT JOIN files fc ON fc.id = p.cover_file_id "
                "LEFT JOIN agg a ON a.person_id = p.id "
                "LEFT JOIN face_links bf ON bf.id = (CASE WHEN a.best_key >= 10000000000 THEN a.best_key - 10000000000 ELSE a.best_key END) "
                f"WHERE {where_pers} "
                "ORDER BY archivos DESC, p.id ASC"
            ).fetchall()
        if _cat is not None:
            filas = _query(_cat)
            return self._formatear_filas_personas(filas)
        with self._cat() as cat:
            firma = self._cat_firma_rapida(cat) if hasattr(self, "_cat_firma_rapida") else None
            cache = getattr(self, "_personas_lista_cache", None)
            if firma is not None and cache is not None and cache[0] == firma:
                return [dict(x) for x in cache[1]]
            filas = _query(cat)
            out = self._formatear_filas_personas(filas)
            if firma is not None:
                self._personas_lista_cache = (firma, out)
            return [dict(x) for x in out]

    def personas_resumen(self, ids) -> list:
        """Consulta quirúrgica de 1..N personas por ID (<0.5 ms) para actualizar
        tarjetas en sitio sin re-serializar todo el catálogo de personas."""
        pids = sorted({int(i) for i in (ids or []) if i is not None})
        if not pids:
            return []
        ph = ",".join("?" * len(pids))
        with self._cat() as cat:
            filas = cat.con.execute(
                f"WITH enlaces_activos AS ("
                f"  SELECT fl.id, fl.person_id, fl.file_id, fl.bbox, "
                f"         CASE WHEN f.id IS NOT NULL AND f.in_trash=0 THEN 1 ELSE 0 END AS activo, "
                f"         COALESCE(f.is_video, 0) AS is_video, "
                f"         COALESCE(f.blur18, 0) AS blur18 "
                f"  FROM face_links fl "
                f"  LEFT JOIN files f ON f.id = fl.file_id "
                f"  WHERE fl.person_id IN ({ph}) AND fl.state != 'rejected'"
                f"), agg AS ("
                f"  SELECT person_id, "
                f"         COUNT(id) AS n, "
                f"         COUNT(DISTINCT CASE WHEN activo=1 THEN file_id END) AS archivos, "
                f"         COUNT(DISTINCT CASE WHEN activo=1 AND is_video=0 THEN file_id END) AS fotos, "
                f"         COUNT(DISTINCT CASE WHEN activo=1 AND is_video=1 THEN file_id END) AS videos, "
                f"         COUNT(DISTINCT CASE WHEN activo=1 AND blur18!=0 THEN file_id END) AS blur18_n "
                f"  FROM enlaces_activos GROUP BY person_id"
                f"), portadas AS ("
                f"  SELECT person_id, file_id AS portada, bbox AS portada_bbox, blur18 AS portada_blur18, "
                f"         ROW_NUMBER() OVER (PARTITION BY person_id ORDER BY is_video ASC, id ASC) AS rn "
                f"  FROM enlaces_activos WHERE activo=1"
                f") "
                f"SELECT p.id, p.name, p.cover_file_id, p.cover_bbox, "
                f"       CASE WHEN fc.id IS NOT NULL AND fc.in_trash=0 THEN 1 ELSE 0 END AS cover_activa, "
                f"       COALESCE(fc.blur18, 0) AS cover_blur18, "
                f"       COALESCE(a.n, 0) AS n, "
                f"       COALESCE(a.archivos, 0) AS archivos, "
                f"       COALESCE(a.fotos, 0) AS fotos, "
                f"       COALESCE(a.videos, 0) AS videos, "
                f"       COALESCE(a.blur18_n, 0) AS blur18_n, "
                f"       pt.portada, pt.portada_bbox, COALESCE(pt.portada_blur18, 0) AS portada_blur18 "
                f"FROM persons p "
                f"LEFT JOIN files fc ON fc.id = p.cover_file_id "
                f"LEFT JOIN agg a ON a.person_id = p.id "
                f"LEFT JOIN portadas pt ON pt.person_id = p.id AND pt.rn = 1 "
                f"WHERE p.id IN ({ph}) AND (p.name IS NOT NULL OR COALESCE(a.n, 0) > 0) "
                f"ORDER BY archivos DESC, p.id ASC",
                (*pids, *pids),
            ).fetchall()
        return self._formatear_filas_personas(filas)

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
                    "mensaje": f"Fusión completada: {r['n_links']} rostro(s) pasaron a la persona destino · Ctrl+Z para deshacer."}
        return {"ok": True, "n": 0,
                "mensaje": "Fusión completada (la persona origen no tenía rostros asignados) · Ctrl+Z para deshacer."}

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
                                f"{r['n_origenes']} personas pasaron a «{r['nombre_destino']}» · Ctrl+Z para deshacer.")}
        return {"ok": True, "n": 0,
                "mensaje": "Fusión completada (las personas origen no tenían rostros asignados) · Ctrl+Z para deshacer."}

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
                eliminadas = _podar_personas_vacias(cat, pid_ids) if cambios else []
                _adjuntar_eliminadas_a_ultima_correccion(cat, "face_reject", eliminadas)
            except Exception as exc:
                return {"ok": False, "mensaje": f"No se pudieron marcar: {type(exc).__name__}: {exc}"}
        if not cambios:
            return {"ok": True, "n": 0, "personas_eliminadas": [],
                    "mensaje": "Esas personas no tenían rostros asignados que marcar."}
        return {"ok": True, "n": len(cambios),
                "personas_eliminadas": [e["id"] for e in eliminadas],
                "mensaje": f"{len(cambios)} rostro(s) marcados como «no son personas» · Ctrl+Z para deshacer."}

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

    @staticmethod
    def _asegurar_estado_caras_manual(cat, fid: int, ruta: str, *, mantener_link_id: int | None = None) -> None:
        """Registra o actualiza la huella en `library_analysis_state` (`file_id, kind, signature,
        mtime_ns, size`). Si el archivo cambió en disco respecto a una detección anterior,
        neutraliza los recuadros antiguos obsoletos (conservando las asociaciones de persona con
        `bbox=[0,0,0,0]`) y actualiza la huella a la versión actual para que la nueva marca
        manual aparezca inmediatamente en el visor."""
        try:
            st = Path(ruta).stat()
            tiene_las = cat.con.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='library_analysis_state'"
            ).fetchone()
            if tiene_las is None:
                return
            ya_las = cat.con.execute(
                "SELECT mtime_ns, size FROM library_analysis_state WHERE file_id=? AND kind='faces'", (fid,)
            ).fetchone()
            m_now, s_now = int(st.st_mtime_ns), int(st.st_size)
            if ya_las is None:
                cat.con.execute(
                    "INSERT OR IGNORE INTO library_analysis_state(file_id, kind, signature, mtime_ns, size) "
                    "VALUES(?, 'faces', 'manual-face-v1', ?, ?)",
                    (fid, m_now, s_now),
                )
            elif (int(ya_las["mtime_ns"]), int(ya_las["size"])) != (m_now, s_now):
                if mantener_link_id is not None:
                    viejos = cat.con.execute(
                        "SELECT id FROM face_links WHERE file_id=? AND id != ? AND bbox != '[0, 0, 0, 0]'",
                        (fid, int(mantener_link_id)),
                    ).fetchall()
                else:
                    viejos = cat.con.execute(
                        "SELECT id FROM face_links WHERE file_id=? AND bbox != '[0, 0, 0, 0]'",
                        (fid,),
                    ).fetchall()
                for ol in viejos:
                    t_free = -1
                    while cat.con.execute(
                        "SELECT 1 FROM face_links WHERE file_id=? AND bbox='[0, 0, 0, 0]' AND time_ms=?",
                        (fid, t_free),
                    ).fetchone() is not None:
                        t_free -= 1
                    cat.con.execute(
                        "UPDATE face_links SET bbox='[0, 0, 0, 0]', time_ms=? WHERE id=?",
                        (t_free, int(ol["id"])),
                    )
                cat.con.execute(
                    "UPDATE library_analysis_state SET signature='manual-face-v1', mtime_ns=?, size=? "
                    "WHERE file_id=? AND kind='faces'",
                    (m_now, s_now, fid),
                )
        except Exception:
            pass

    @staticmethod
    def _crear_link_manual_unico(cat, fid: int, pid: int) -> int:
        """Inserta un vínculo manual coexistente `(bbox=[0,0,0,0], time_ms<0 único)`
        sin colisionar nunca con otras personas asignadas al mismo archivo."""
        t_manual = -1
        while cat.con.execute(
            "SELECT 1 FROM face_links WHERE file_id=? AND bbox='[0, 0, 0, 0]' AND time_ms=?",
            (fid, t_manual),
        ).fetchone() is not None:
            t_manual -= 1
        return cat.add_face_link(fid, (0, 0, 0, 0), person_id=pid, state="accepted", time_ms=t_manual)

    def _asociar_directo(self, cat, ids: list[int], pid: int, *,
                         fusionar_previas: bool = False,
                         link_ids: list[int] | None = None) -> dict:
        """Asocia archivos (fotos o vídeos, con o sin detección previa) a `pid` sin duplicar
        ni sustituir personas existentes.

        - Si `link_ids` es una lista (incluso vacía `[]`), aplica selección explícita:
          * Con IDs: asigna únicamente esos `face_links` concretos (p. ej. tiempos elegidos
            en un vídeo), dejando intactas el resto de detecciones y personas del archivo.
          * Vacía `[]`: crea un vínculo manual coexistente sin tocar ningún tiempo detectado.
        - Si `link_ids is None`:
          * Nunca sobreescribe vínculos de personas ya nombradas: crea un vínculo manual
            coexistente para que varias personas puedan convivir en el mismo archivo.
          * Solo reutiliza vínculos sin asignar activos (`person_id IS NULL AND state != 'rejected'`),
            o fusiona personas anónimas previas cuando `fusionar_previas=True` y no hay personas
            con nombre ya asignadas en el archivo.
        """
        cambios = []
        ya_estaban = 0
        prev_pids_anon: set[int] = set()
        posibles_vacias: set[int] = set()
        link_ids_list = (
            list(dict.fromkeys(int(x) for x in link_ids if str(x).strip() != ""))
            if link_ids is not None
            else None
        )

        for fid in ids:
            row = cat.get_file(fid)
            if row is None:
                continue
            links = list(cat.links_for_file(fid))

            # Modo explícito por tiempos / link_ids (p. ej. selector de tiempos de vídeo)
            if link_ids_list is not None:
                por_id = {int(l["id"]): l for l in links}
                elegidos_fid = [lid for lid in link_ids_list if lid in por_id]
                if elegidos_fid:
                    hubo_en_fid = False
                    for lid in elegidos_fid:
                        l = por_id[lid]
                        if l["person_id"] == pid and l["state"] != "rejected":
                            continue
                        prev_p = int(l["person_id"]) if l["person_id"] is not None else None
                        if prev_p is not None and prev_p != pid:
                            posibles_vacias.add(prev_p)
                        cambios.append({
                            "link_id": lid,
                            "prev_person_id": l["person_id"],
                            "prev_state": l["state"],
                        })
                        cat.set_link_person(lid, pid, "accepted")
                        hubo_en_fid = True
                    if not hubo_en_fid:
                        ya_estaban += 1
                    continue
                # Lista vacía explícita: asociar al archivo sin reclamar ningún tiempo detectado
                if any(l["person_id"] == pid and l["state"] != "rejected" for l in links):
                    ya_estaban += 1
                    continue
                lid = self._crear_link_manual_unico(cat, fid, pid)
                if lid > 0:
                    self._asegurar_estado_caras_manual(cat, fid, row["path"], mantener_link_id=lid)
                    cambios.append({
                        "link_id": lid,
                        "prev_person_id": None,
                        "prev_state": "auto",
                        "manual_creado": True,
                    })
                continue

            # Modo general (sin selección explícita de tiempos)
            if any(l["person_id"] == pid and l["state"] != "rejected" for l in links):
                ya_estaban += 1
                continue

            activos_otras = [
                l for l in links
                if l["state"] != "rejected" and l["person_id"] is not None and int(l["person_id"]) != pid
            ]
            sin_asignar = [
                l for l in links
                if l["state"] != "rejected" and l["person_id"] is None
            ]

            # Comprobar si todas las personas activas previas en este archivo son anónimas
            solo_anonimas = False
            if fusionar_previas and activos_otras:
                pids_otras = sorted({int(l["person_id"]) for l in activos_otras})
                ph = ",".join("?" * len(pids_otras))
                filas_p = cat.con.execute(
                    f"SELECT id, name FROM persons WHERE id IN ({ph})", pids_otras
                ).fetchall()
                solo_anonimas = bool(filas_p) and all(r["name"] is None for r in filas_p)
                if solo_anonimas:
                    prev_pids_anon.update(pids_otras)

            # Solo reutilizamos una detección automática previa cuando pertenece a una persona
            # sin nombre (anónima); nunca sobrescribimos una persona ya nombrada o confirmada.
            otra_es_anonima_auto = False
            if (not fusionar_previas and len(activos_otras) == 1
                    and activos_otras[0]["state"] == "auto"):
                r_prev = cat.con.execute(
                    "SELECT name FROM persons WHERE id=?",
                    (int(activos_otras[0]["person_id"]),),
                ).fetchone()
                otra_es_anonima_auto = (r_prev is not None and r_prev["name"] is None)

            if solo_anonimas:
                for l in activos_otras + sin_asignar:
                    cambios.append({
                        "link_id": int(l["id"]),
                        "prev_person_id": l["person_id"],
                        "prev_state": l["state"],
                    })
                    cat.set_link_person(int(l["id"]), pid, "accepted")
            elif sin_asignar:
                for l in sin_asignar:
                    cambios.append({
                        "link_id": int(l["id"]),
                        "prev_person_id": l["person_id"],
                        "prev_state": l["state"],
                    })
                    cat.set_link_person(int(l["id"]), pid, "accepted")
            elif otra_es_anonima_auto:
                # Única detección automática anónima sin confirmar: corregirla conserva su recorte facial (`bbox`).
                l = activos_otras[0]
                cambios.append({
                    "link_id": int(l["id"]),
                    "prev_person_id": l["person_id"],
                    "prev_state": l["state"],
                })
                cat.set_link_person(int(l["id"]), pid, "accepted")
            else:
                # Coexistencia garantizada: no tocamos personas confirmadas (`accepted`) ni reactivamos
                # falsos positivos rechazados; creamos un vínculo manual independiente.
                lid = self._crear_link_manual_unico(cat, fid, pid)
                if lid > 0:
                    self._asegurar_estado_caras_manual(cat, fid, row["path"], mantener_link_id=lid)
                    cambios.append({
                        "link_id": lid,
                        "prev_person_id": None,
                        "prev_state": "auto",
                        "manual_creado": True,
                    })

        eliminadas = _podar_personas_vacias(cat, posibles_vacias - {pid}) if posibles_vacias else []
        if cambios:
            cat.record_correction(
                "face_assign",
                person_id=pid,
                payload={"cambios": cambios, "personas_eliminadas": eliminadas},
            )
        fusionadas = 0
        if fusionar_previas and prev_pids_anon:
            for orig in sorted(prev_pids_anon):
                try:
                    cat.person_fusionar(orig, pid)
                    fusionadas += 1
                except Exception:
                    continue
        cat.mark_files_reviewed(ids, True)
        return {
            "cambios": len(cambios),
            "ya_estaban": ya_estaban,
            "fusionadas": fusionadas,
            "personas_eliminadas": [e["id"] for e in eliminadas],
        }

    def caras_asociar(self, ids, person_id, fusionar_previas: bool = False,
                      link_ids=None) -> dict:
        """Acción ligera directa: asocia fotos o vídeos a `person_id` sin duplicados
        ni sustituir personas previas. Opcionalmente recibe `link_ids` para asignar
        tiempos/rostros concretos."""
        ids = list(dict.fromkeys(int(i) for i in (ids or [])))
        pid = int(person_id)
        if not ids:
            return {"ok": False, "mensaje": "Selecciona primero fotos o vídeos."}
        with self._cat() as cat:
            res = self._asociar_directo(
                cat, ids, pid,
                fusionar_previas=bool(fusionar_previas),
                link_ids=link_ids,
            )
        partes = []
        if res["cambios"]:
            n_c = res["cambios"]
            partes.append(f"{n_c} {'vínculo asociado' if n_c == 1 else 'vínculos asociados'}")
        if res["fusionadas"]:
            n_f = res["fusionadas"]
            partes.append(f"{n_f} {'persona previa fusionada' if n_f == 1 else 'personas previas fusionadas'}")
        if res["ya_estaban"]:
            n_y = res["ya_estaban"]
            partes.append(f"{n_y} {'ya pertenecía' if n_y == 1 else 'ya pertenecían'} a esta persona")
        msg = (" · ".join(partes) + " · Ctrl+Z para deshacer.") if partes else "Sin cambios."
        return {
            "ok": True,
            "directo": True,
            "cambios": res["cambios"],
            "ya_estaban": res["ya_estaban"],
            "fusionadas": res["fusionadas"],
            "personas_eliminadas": res.get("personas_eliminadas", []),
            "mensaje": msg,
        }

    def caras_crear_y_asociar(self, ids, nombre, fusionar_previas: bool = True,
                              link_ids=None) -> dict:
        """Crea (o reutiliza) una persona por nombre y asocia los archivos seleccionados
        sin sustituir otras personas nombradas; opcionalmente asigna `link_ids` concretos."""
        ids = list(dict.fromkeys(int(i) for i in (ids or [])))
        nombre = str(nombre or "").strip()
        if not ids or not nombre:
            return {"ok": False, "mensaje": "Selecciona archivos e indica un nombre."}
        with self._cat() as cat:
            persona = cat.get_person_by_name(nombre)
            pid = int(persona["id"]) if persona else cat.create_person(nombre)
            res = self._asociar_directo(
                cat, ids, pid,
                fusionar_previas=bool(fusionar_previas),
                link_ids=link_ids,
            )
        suf_f = f" ({res['fusionadas']} persona(s) previas fusionadas)" if res["fusionadas"] else ""
        suf_y = f" · {res['ya_estaban']} ya estaba(n)" if res["ya_estaban"] else ""
        return {
            "ok": True,
            "directo": True,
            "cambios": res["cambios"],
            "ya_estaban": res["ya_estaban"],
            "fusionadas": res["fusionadas"],
            "personas_eliminadas": res.get("personas_eliminadas", []),
            "person_id": pid,
            "nombre": nombre,
            "mensaje": f"Asociado a «{nombre}»{suf_f}{suf_y} · Ctrl+Z para deshacer.",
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
            eliminadas = _podar_personas_vacias(cat, [pid]) if cambios else []
            _adjuntar_eliminadas_a_ultima_correccion(cat, "face_reject", eliminadas)
        elim_ids = [e["id"] for e in eliminadas]
        suf_el = " Persona eliminada al quedarse sin archivos." if elim_ids else ""
        return {
            "ok": True,
            "directo": True,
            "cambios": len(cambios),
            "personas_eliminadas": elim_ids,
            "mensaje": (f"Marcado como «no pertenece» ({len(cambios)} rostro(s)).{suf_el} · Ctrl+Z para deshacer."
                        if cambios else "Esta foto ya no estaba asignada a esa persona."),
        }

    def caras_rechazar_personas_de_archivo(self, file_id, person_ids) -> dict:
        """Marca «no pertenecen» varias personas seleccionadas en un mismo archivo
        (desde la lista Personas / Rostros del visor) en una sola transacción deshacible,
        eliminando automáticamente las que queden sin archivos."""
        try:
            fid = int(file_id)
        except (TypeError, ValueError):
            return {"ok": False, "mensaje": "Archivo no válido."}
        pids = sorted({int(p) for p in (person_ids or []) if str(p).strip()})
        if not pids:
            return {"ok": False, "mensaje": "Selecciona al menos una persona para quitar."}
        pids_set = set(pids)
        cambios = []
        with self._cat() as cat:
            for l in cat.links_for_file(fid):
                lpid = int(l["person_id"]) if l["person_id"] is not None else None
                if lpid is not None and lpid in pids_set and l["state"] != "rejected":
                    lid = int(l["id"])
                    cambios.append({
                        "link_id": lid,
                        "prev_person_id": lpid,
                        "prev_state": l["state"],
                    })
                    cat.set_link_person(lid, None, "rejected")
            eliminadas = _podar_personas_vacias(cat, pids) if cambios else []
            if cambios:
                cat.record_correction(
                    "face_reject",
                    file_id=fid,
                    payload={"cambios": cambios, "personas_eliminadas": eliminadas},
                )
        elim_ids = [e["id"] for e in eliminadas]
        suf_el = (f" {len(elim_ids)} persona(s) eliminada(s) al quedarse sin archivos."
                  if elim_ids else "")
        return {
            "ok": True,
            "directo": True,
            "cambios": len(cambios),
            "personas_afectadas": pids,
            "personas_eliminadas": elim_ids,
            "mensaje": (f"Quitadas {len(pids)} persona(s) de este archivo ({len(cambios)} rostro(s)).{suf_el} · Ctrl+Z para deshacer."
                        if cambios else "Esas personas ya no estaban asignadas a este archivo."),
        }

    def caras_rechazar_personas_lote(self, file_ids, person_ids=None, todas: bool = False) -> dict:
        """Quita en lote las personas indicadas (o todas las asignadas si `todas=True`)
        de múltiples archivos en una sola transacción SQLite atómica y deshacible,
        eliminando automáticamente las personas que se queden sin archivos."""
        fids = list(dict.fromkeys(int(i) for i in (file_ids or []) if str(i).strip() != ""))
        if not fids:
            return {"ok": False, "mensaje": "Indica al menos un archivo."}
        pids = sorted({int(p) for p in (person_ids or []) if str(p).strip() != ""})
        if not pids and not todas:
            return {"ok": False, "mensaje": "Indica `person_ids` o activa `todas=True`."}

        cambios = []
        afectadas: set[int] = set()
        link_ids_a_rechazar: list[int] = []
        with self._cat() as cat:
            for i in range(0, len(fids), 900):
                lote_f = fids[i:i + 900]
                ph_f = ",".join("?" * len(lote_f))
                if pids:
                    ph_p = ",".join("?" * len(pids))
                    sql = (
                        f"SELECT id, file_id, person_id, state FROM face_links "
                        f"WHERE file_id IN ({ph_f}) AND person_id IN ({ph_p}) AND state != 'rejected'"
                    )
                    params = (*lote_f, *pids)
                else:
                    sql = (
                        f"SELECT id, file_id, person_id, state FROM face_links "
                        f"WHERE file_id IN ({ph_f}) AND person_id IS NOT NULL AND state != 'rejected'"
                    )
                    params = tuple(lote_f)
                for l in cat.con.execute(sql, params).fetchall():
                    lid = int(l["id"])
                    lpid = int(l["person_id"])
                    afectadas.add(lpid)
                    link_ids_a_rechazar.append(lid)
                    cambios.append({
                        "link_id": lid,
                        "prev_person_id": lpid,
                        "prev_state": l["state"],
                    })

            if link_ids_a_rechazar:
                for i in range(0, len(link_ids_a_rechazar), 900):
                    lote_l = link_ids_a_rechazar[i:i + 900]
                    ph_l = ",".join("?" * len(lote_l))
                    cat.con.execute(
                        f"UPDATE face_links SET person_id = NULL, state = 'rejected' WHERE id IN ({ph_l})",
                        lote_l,
                    )
                cat.con.commit()

            eliminadas = _podar_personas_vacias(cat, afectadas) if cambios else []
            if cambios:
                cat.record_correction(
                    "face_reject",
                    file_id=fids[0] if len(fids) == 1 else None,
                    payload={"cambios": cambios, "personas_eliminadas": eliminadas},
                )

        elim_ids = [e["id"] for e in eliminadas]
        suf_el = (f" {len(elim_ids)} persona(s) eliminada(s) al quedarse sin archivos."
                  if elim_ids else "")
        return {
            "ok": True,
            "directo": True,
            "archivos": len(fids),
            "cambios": len(cambios),
            "personas_afectadas": sorted(afectadas),
            "personas_eliminadas": elim_ids,
            "mensaje": (
                f"Quitados {len(cambios)} vínculo(s) de {len(afectadas)} persona(s) en {len(fids)} archivo(s).{suf_el} · Ctrl+Z para deshacer."
                if cambios else "No había vínculos activos que quitar en esos archivos."
            ),
        }

    def caras_no_son_personas(self, ids) -> dict:
        """Descarta TODOS los rostros detectados (asignados y sin asignar) en los archivos
        indicados marcándolos `state='rejected'` (anti-rescan / no volverán a agruparse),
        poda automáticamente las personas que queden vacías y registra un solo «Deshacer»."""
        fids = list(dict.fromkeys(int(i) for i in (ids or []) if str(i).strip() != ""))
        if not fids:
            return {"ok": False, "mensaje": "Selecciona al menos un archivo."}

        cambios = []
        afectadas: set[int] = set()
        link_ids_a_rechazar: list[int] = []
        with self._cat() as cat:
            for i in range(0, len(fids), 900):
                lote_f = fids[i:i + 900]
                ph_f = ",".join("?" * len(lote_f))
                for l in cat.con.execute(
                    f"SELECT id, file_id, person_id, state FROM face_links "
                    f"WHERE file_id IN ({ph_f}) AND (state != 'rejected' OR person_id IS NOT NULL)",
                    lote_f,
                ).fetchall():
                    lid = int(l["id"])
                    lpid = int(l["person_id"]) if l["person_id"] is not None else None
                    if lpid is not None:
                        afectadas.add(lpid)
                    link_ids_a_rechazar.append(lid)
                    cambios.append({
                        "link_id": lid,
                        "prev_person_id": lpid,
                        "prev_state": l["state"],
                    })

            if link_ids_a_rechazar:
                for i in range(0, len(link_ids_a_rechazar), 900):
                    lote_l = link_ids_a_rechazar[i:i + 900]
                    ph_l = ",".join("?" * len(lote_l))
                    cat.con.execute(
                        f"UPDATE face_links SET person_id = NULL, state = 'rejected' WHERE id IN ({ph_l})",
                        lote_l,
                    )
            cat.mark_files_reviewed(fids, True)
            eliminadas = _podar_personas_vacias(cat, afectadas) if cambios else []
            if cambios:
                cat.record_correction(
                    "face_reject",
                    file_id=fids[0] if len(fids) == 1 else None,
                    payload={"cambios": cambios, "personas_eliminadas": eliminadas},
                )
            cat.con.commit()

        if hasattr(self, "_invalidar_caches_catalogo"):
            self._invalidar_caches_catalogo(limpiar_dups=False)
        elim_ids = [e["id"] for e in eliminadas]
        suf_el = (f" {len(elim_ids)} persona(s) eliminada(s) al quedarse sin archivos."
                  if elim_ids else "")
        return {
            "ok": True,
            "directo": True,
            "archivos": len(fids),
            "cambios": len(cambios),
            "personas_afectadas": sorted(afectadas),
            "personas_eliminadas": elim_ids,
            "mensaje": (
                f"Descartados {len(cambios)} rostro(s) en {len(fids)} archivo(s) como «no es persona».{suf_el} · Ctrl+Z para deshacer."
                if cambios else "No había rostros activos que descartar en la selección."
            ),
        }

    def caras_reasignar(self, ids, origen_person_id, destino_person_id=None, nombre_destino=None) -> dict:
        """Reasigna directamente los rostros de `origen_person_id` en `ids` hacia otra persona
        (existente o recién creada), en una sola transacción deshacible (<5 ms)."""
        lista = list(dict.fromkeys(int(i) for i in (ids or [])))
        if not lista:
            return {"ok": False, "mensaje": "Selecciona primero fotos o vídeos."}
        try:
            origen_pid = int(origen_person_id)
        except (TypeError, ValueError):
            return {"ok": False, "mensaje": "Persona de origen no válida."}

        with self._cat() as cat:
            dest_pid = None
            dest_nombre = None
            if destino_person_id is not None and str(destino_person_id).strip() != "":
                try:
                    dest_pid = int(destino_person_id)
                except (TypeError, ValueError):
                    return {"ok": False, "mensaje": "Persona destino no válida."}
                row_d = cat.con.execute("SELECT id, name FROM persons WHERE id=?", (dest_pid,)).fetchone()
                if row_d is None:
                    return {"ok": False, "mensaje": "La persona destino ya no existe."}
                dest_nombre = row_d["name"] or f"Persona {dest_pid}"
            else:
                nom = str(nombre_destino or "").strip()
                if not nom:
                    return {"ok": False, "mensaje": "Indica a qué persona quieres mover los rostros."}
                existente = cat.get_person_by_name(nom)
                if existente is not None:
                    dest_pid = int(existente["id"])
                    dest_nombre = existente["name"] or nom
                else:
                    dest_pid = cat.create_person(nom)
                    dest_nombre = nom

            if dest_pid == origen_pid:
                return {"ok": False, "mensaje": "Ya pertenece a esa misma persona."}

            cambios = []
            for fid in lista:
                links = cat.links_for_file(fid)
                ya_en_dest = any(
                    l["person_id"] == dest_pid and l["state"] != "rejected" for l in links
                )
                for l in links:
                    if l["person_id"] == origen_pid and l["state"] != "rejected":
                        lid = int(l["id"])
                        cambios.append({
                            "link_id": lid,
                            "prev_person_id": origen_pid,
                            "prev_state": l["state"],
                        })
                        if ya_en_dest:
                            # Si la persona destino ya estaba en esta foto, retiramos el falso vínculo de origen
                            cat.set_link_person(lid, None, "rejected")
                        else:
                            cat.set_link_person(lid, dest_pid, "accepted")
            eliminadas = _podar_personas_vacias(cat, [origen_pid]) if cambios else []
            if cambios:
                cat.record_correction(
                    "face_assign",
                    person_id=dest_pid,
                    payload={"cambios": cambios, "personas_eliminadas": eliminadas},
                )
            cat.mark_files_reviewed(lista, True)

        elim_ids = [e["id"] for e in eliminadas]
        suf_el = " Persona origen eliminada al quedarse sin archivos." if elim_ids else ""
        return {
            "ok": True,
            "directo": True,
            "cambios": len(cambios),
            "origen_id": origen_pid,
            "destino_id": dest_pid,
            "destino_nombre": dest_nombre,
            "personas_eliminadas": elim_ids,
            "mensaje": (f"Cambiado a «{dest_nombre}» ({len(cambios)} rostro(s)).{suf_el} · Ctrl+Z para deshacer."
                        if cambios else "No había rostros de esa persona que cambiar."),
        }

    def cara_manual_asociar(self, file_id, bbox, person_id=None, nombre=None) -> dict:
        """Crea un recuadro facial manual sobre una imagen y lo asocia a una persona
        (existente o nueva). Acción inmediata, persistente y deshacible."""
        try:
            fid = int(file_id)
        except (TypeError, ValueError):
            return {"ok": False, "mensaje": "Archivo no válido."}
        coords = _parse_bbox(bbox)
        if coords is None:
            return {"ok": False, "mensaje": "El recuadro trazado es demasiado pequeño o inválido."}
        x1, y1, x2, y2 = coords

        with self._cat() as cat:
            fila = cat.con.execute(
                "SELECT id, path, width, height, in_trash FROM files WHERE id=?", (fid,)
            ).fetchone()
            if fila is None or fila["in_trash"]:
                return {"ok": False, "mensaje": "Ese archivo no está disponible en el catálogo."}
            w_act, h_act = fila["width"], fila["height"]
            if not w_act or not h_act:
                try:
                    from .api import _imagen_dims
                    w_d, h_d = _imagen_dims(Path(fila["path"]))
                    if w_d and h_d:
                        w_act, h_act = w_d, h_d
                        cat.con.execute("UPDATE files SET width=?, height=? WHERE id=?", (w_act, h_act, fid))
                except Exception:
                    pass
            if w_act and h_act:
                w_max, h_max = int(w_act), int(h_act)
                x1 = max(0, min(w_max - 1, x1))
                y1 = max(0, min(h_max - 1, y1))
                x2 = max(x1 + 1, min(w_max, x2))
                y2 = max(y1 + 1, min(h_max, y2))
            if (x2 - x1) < 2 or (y2 - y1) < 2:
                return {"ok": False, "mensaje": "Traza un recuadro un poco más grande."}

            dest_pid = None
            dest_nombre = None
            if person_id is not None and str(person_id).strip() != "":
                try:
                    dest_pid = int(person_id)
                except (TypeError, ValueError):
                    return {"ok": False, "mensaje": "Persona no válida."}
                row_d = cat.con.execute("SELECT id, name FROM persons WHERE id=?", (dest_pid,)).fetchone()
                if row_d is None:
                    return {"ok": False, "mensaje": "Esa persona ya no existe."}
                dest_nombre = row_d["name"] or f"Persona {dest_pid}"
            else:
                nom = str(nombre or "").strip()
                if not nom:
                    return {"ok": False, "mensaje": "Elige o escribe el nombre de la persona."}
                existente = cat.get_person_by_name(nom)
                if existente is not None:
                    dest_pid = int(existente["id"])
                    dest_nombre = existente["name"] or nom
                else:
                    dest_pid = cat.create_person(nom)
                    dest_nombre = nom

            bbox_json = json.dumps([x1, y1, x2, y2])
            prev_row = cat.con.execute(
                "SELECT id, person_id, state FROM face_links WHERE file_id=? AND bbox=? AND time_ms=-1",
                (fid, bbox_json),
            ).fetchone()
            if prev_row is not None:
                lid = int(prev_row["id"])
                cambio = {
                    "link_id": lid,
                    "prev_person_id": prev_row["person_id"],
                    "prev_state": prev_row["state"],
                }
                cat.set_link_person(lid, dest_pid, "accepted")
            else:
                lid = cat.add_face_link(fid, (x1, y1, x2, y2), person_id=dest_pid, state="accepted", time_ms=-1)
                cambio = {
                    "link_id": lid,
                    "prev_person_id": None,
                    "prev_state": "auto",
                    "manual_creado": True,
                }
            cat.record_correction("face_assign", file_id=fid, person_id=dest_pid, payload={"cambios": [cambio]})
            cat.mark_files_reviewed([fid], True)
            # Asegurar huella vigente en library_analysis_state (actualizando si el archivo cambió)
            self._asegurar_estado_caras_manual(cat, fid, fila["path"], mantener_link_id=lid)
            cat.con.commit()

        return {
            "ok": True,
            "directo": True,
            "link_id": lid,
            "person_id": dest_pid,
            "nombre": dest_nombre,
            "bbox": [x1, y1, x2, y2],
            "mensaje": f"Rostro marcado y asociado a «{dest_nombre}» · Ctrl+Z para deshacer.",
        }

    def cara_link_asignar(self, link_id, person_id=None, nombre=None) -> dict:
        """Asigna un recuadro facial concreto (por link_id) a una persona existente o nueva."""
        try:
            lid = int(link_id)
        except (TypeError, ValueError):
            return {"ok": False, "mensaje": "Rostro no válido."}
        with self._cat() as cat:
            fl = cat.con.execute(
                "SELECT id, file_id, person_id, state FROM face_links WHERE id=?", (lid,)
            ).fetchone()
            if fl is None:
                return {"ok": False, "mensaje": "Ese recuadro ya no existe."}
            dest_pid = None
            dest_nombre = None
            if person_id is not None and str(person_id).strip() != "":
                try:
                    dest_pid = int(person_id)
                except (TypeError, ValueError):
                    return {"ok": False, "mensaje": "Persona no válida."}
                row_d = cat.con.execute("SELECT id, name FROM persons WHERE id=?", (dest_pid,)).fetchone()
                if row_d is None:
                    return {"ok": False, "mensaje": "Esa persona ya no existe."}
                dest_nombre = row_d["name"] or f"Persona {dest_pid}"
            else:
                nom = str(nombre or "").strip()
                if not nom:
                    return {"ok": False, "mensaje": "Elige o escribe el nombre de la persona."}
                existente = cat.get_person_by_name(nom)
                if existente is not None:
                    dest_pid = int(existente["id"])
                    dest_nombre = existente["name"] or nom
                else:
                    dest_pid = cat.create_person(nom)
                    dest_nombre = nom
            prev_pid = int(fl["person_id"]) if fl["person_id"] is not None else None
            cambio = {
                "link_id": lid,
                "prev_person_id": fl["person_id"],
                "prev_state": fl["state"],
            }
            cat.set_link_person(lid, dest_pid, "accepted")
            eliminadas = _podar_personas_vacias(cat, [prev_pid]) if (prev_pid and prev_pid != dest_pid) else []
            cat.record_correction(
                "face_assign",
                file_id=int(fl["file_id"]),
                person_id=dest_pid,
                payload={"cambios": [cambio], "personas_eliminadas": eliminadas},
            )
            cat.mark_files_reviewed([int(fl["file_id"])], True)
        return {
            "ok": True,
            "directo": True,
            "link_id": lid,
            "person_id": dest_pid,
            "nombre": dest_nombre,
            "personas_eliminadas": [e["id"] for e in eliminadas],
            "mensaje": f"Rostro asignado a «{dest_nombre}» · Ctrl+Z para deshacer.",
        }

    def cara_link_rechazar(self, link_id) -> dict:
        """Descarta un recuadro concreto como falso positivo (aunque estuviera sin asignar)."""
        try:
            lid = int(link_id)
        except (TypeError, ValueError):
            return {"ok": False, "mensaje": "Rostro no válido."}
        with self._cat() as cat:
            fl = cat.con.execute(
                "SELECT id, file_id, person_id, state FROM face_links WHERE id=?", (lid,)
            ).fetchone()
            if fl is None:
                return {"ok": False, "mensaje": "Ese recuadro ya no existe."}
            prev_pid = int(fl["person_id"]) if fl["person_id"] is not None else None
            cambio = {
                "link_id": lid,
                "prev_person_id": fl["person_id"],
                "prev_state": fl["state"],
            }
            cat.set_link_person(lid, None, "rejected")
            eliminadas = _podar_personas_vacias(cat, [prev_pid]) if prev_pid else []
            cat.record_correction(
                "face_reject",
                file_id=int(fl["file_id"]),
                person_id=fl["person_id"],
                payload={"cambios": [cambio], "personas_eliminadas": eliminadas},
            )
        return {
            "ok": True,
            "directo": True,
            "link_id": lid,
            "personas_eliminadas": [e["id"] for e in eliminadas],
            "mensaje": "Recuadro descartado como «no es rostro» · Ctrl+Z para deshacer.",
        }

    def cara_links_rechazar(self, link_ids) -> dict:
        """Descarta varios recuadros/minutos concretos en una sola transacción deshacible."""
        lids = list(dict.fromkeys(int(x) for x in (link_ids or []) if str(x).strip() != ""))
        if not lids:
            return {"ok": False, "mensaje": "Selecciona al menos un minuto o recuadro para descartar."}
        cambios = []
        afectadas: set[int] = set()
        fids: set[int] = set()
        with self._cat() as cat:
            for i in range(0, len(lids), 900):
                lote = lids[i:i + 900]
                ph = ",".join("?" * len(lote))
                for fl in cat.con.execute(
                    f"SELECT id, file_id, person_id, state FROM face_links WHERE id IN ({ph})", lote
                ).fetchall():
                    if fl["state"] == "rejected" and fl["person_id"] is None:
                        continue
                    lid = int(fl["id"])
                    fids.add(int(fl["file_id"]))
                    if fl["person_id"] is not None:
                        afectadas.add(int(fl["person_id"]))
                    cambios.append({
                        "link_id": lid,
                        "prev_person_id": fl["person_id"],
                        "prev_state": fl["state"],
                    })
                    cat.con.execute("UPDATE face_links SET person_id = NULL, state = 'rejected' WHERE id = ?", (lid,))
            if cambios:
                cat.con.commit()
            eliminadas = _podar_personas_vacias(cat, afectadas) if cambios else []
            if cambios:
                cat.record_correction(
                    "face_reject",
                    file_id=next(iter(fids)) if len(fids) == 1 else None,
                    payload={"cambios": cambios, "personas_eliminadas": eliminadas},
                )
        elim_ids = [e["id"] for e in eliminadas]
        suf_el = (f" {len(elim_ids)} persona(s) eliminada(s) al quedarse sin archivos."
                  if elim_ids else "")
        return {
            "ok": True,
            "directo": True,
            "cambios": len(cambios),
            "personas_afectadas": sorted(afectadas),
            "personas_eliminadas": elim_ids,
            "mensaje": (
                f"{len(cambios)} minuto(s)/rostro(s) descartados.{suf_el} · Ctrl+Z para deshacer."
                if cambios else "Esos minutos ya estaban descartados."
            ),
        }

    def caras_fijar_personas(self, ids, person_ids=None, nombres_nuevos=None) -> dict:
        """Fija de forma exclusiva qué persona(s) aparecen en uno o varios archivos:
        - Garantiza que cada persona elegida quede asociada (`state='accepted'`).
        - Rechaza (`person_id=NULL, state='rejected'`, anti-rescan) cualquier otra
          persona o detección sobrante en esos archivos.
        - Todo en una sola transacción atómica deshacible con «Deshacer» (<5 ms)."""
        lista = list(dict.fromkeys(int(i) for i in (ids or [])))
        if not lista:
            return {"ok": False, "mensaje": "Selecciona primero fotos o vídeos."}

        pids_raw = []
        for x in (person_ids or []):
            try:
                v = int(x)
            except (TypeError, ValueError):
                continue
            if v not in pids_raw:
                pids_raw.append(v)
        nombres_limpios = []
        for nm in (nombres_nuevos or []):
            s = str(nm or "").strip()
            if s and s.lower() not in {n.lower() for n in nombres_limpios}:
                nombres_limpios.append(s)

        if not pids_raw and not nombres_limpios:
            return {"ok": False, "mensaje": "Elige al menos una persona para fijar en los archivos."}

        cambios = []
        afectadas: set[int] = set()
        dest_info: list[dict] = []
        with self._cat() as cat:
            target_pids: list[int] = []
            for pid in pids_raw:
                row_p = cat.con.execute("SELECT id, name FROM persons WHERE id=?", (pid,)).fetchone()
                if row_p is not None and pid not in target_pids:
                    target_pids.append(pid)
                    dest_info.append({"id": pid, "nombre": row_p["name"] or f"Persona {pid}"})
            for nom in nombres_limpios:
                ex = cat.get_person_by_name(nom)
                if ex is not None:
                    pid = int(ex["id"])
                    nom_real = ex["name"] or nom
                else:
                    pid = cat.create_person(nom)
                    nom_real = nom
                if pid not in target_pids:
                    target_pids.append(pid)
                    dest_info.append({"id": pid, "nombre": nom_real})

            if not target_pids:
                return {"ok": False, "mensaje": "Las personas elegidas ya no existen."}

            target_set = set(target_pids)
            afectadas.update(target_set)
            tiene_las = cat.con.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='library_analysis_state'"
            ).fetchone() is not None

            for fid in lista:
                row_f = cat.con.execute("SELECT id, path, in_trash FROM files WHERE id=?", (fid,)).fetchone()
                if row_f is None or row_f["in_trash"]:
                    continue
                links = list(cat.links_for_file(fid))
                activos = [l for l in links if l["state"] != "rejected"]
                presentes: set[int] = set()
                sobrantes = []

                for l in activos:
                    lpid = int(l["person_id"]) if l["person_id"] is not None else None
                    if lpid is not None and lpid in target_set:
                        presentes.add(lpid)
                        if l["state"] != "accepted":
                            lid = int(l["id"])
                            cambios.append({
                                "link_id": lid,
                                "prev_person_id": lpid,
                                "prev_state": l["state"],
                            })
                            cat.set_link_person(lid, lpid, "accepted")
                    else:
                        sobrantes.append(l)
                        if lpid is not None:
                            afectadas.add(lpid)

                faltantes = [pid for pid in target_pids if pid not in presentes]

                # Si falta exactamente 1 persona y había exactamente 1 recuadro real sobrante,
                # reutilizamos ese recuadro para conservar la caja sobre la cara real.
                if len(faltantes) == 1 and len(sobrantes) == 1 and not presentes:
                    l = sobrantes.pop(0)
                    lid = int(l["id"])
                    pid = faltantes.pop(0)
                    cambios.append({
                        "link_id": lid,
                        "prev_person_id": l["person_id"],
                        "prev_state": l["state"],
                    })
                    cat.set_link_person(lid, pid, "accepted")

                # Rechazar cualquier otra persona o falso positivo sobrante en este archivo
                for l in sobrantes:
                    lid = int(l["id"])
                    cambios.append({
                        "link_id": lid,
                        "prev_person_id": l["person_id"],
                        "prev_state": l["state"],
                    })
                    cat.set_link_person(lid, None, "rejected")

                # Añadir vínculos manuales para las personas elegidas que aún no tenían enlace en el archivo
                for idx_f, pid in enumerate(faltantes):
                    # Usar bbox [0,0,0,0] con time_ms único negativo (-1, -2, ...) si hay >1 manual en un archivo
                    # para respetar UNIQUE(file_id, bbox, time_ms) sin colisiones.
                    t_manual = -(idx_f + 1)
                    while cat.con.execute(
                        "SELECT 1 FROM face_links WHERE file_id=? AND bbox='[0, 0, 0, 0]' AND time_ms=?",
                        (fid, t_manual),
                    ).fetchone() is not None:
                        t_manual -= 1
                    lid = cat.add_face_link(fid, (0, 0, 0, 0), person_id=pid, state="accepted", time_ms=t_manual)
                    if lid > 0:
                        cambios.append({
                            "link_id": lid,
                            "prev_person_id": None,
                            "prev_state": "auto",
                            "manual_creado": True,
                        })

                if tiene_las:
                    self._asegurar_estado_caras_manual(cat, fid, row_f["path"])

            eliminadas = _podar_personas_vacias(cat, afectadas - target_set) if cambios else []
            if cambios:
                cat.record_correction(
                    "face_assign",
                    person_id=target_pids[0],
                    payload={"cambios": cambios, "personas_eliminadas": eliminadas},
                )
            cat.mark_files_reviewed(lista, True)
            cat.con.commit()

        nombres_txt = ", ".join(p["nombre"] for p in dest_info[:3]) + (
            f" y {len(dest_info) - 3} más" if len(dest_info) > 3 else ""
        )
        elim_ids = [e["id"] for e in eliminadas]
        suf_el = (f" {len(elim_ids)} persona(s) eliminada(s) al quedarse sin archivos."
                  if elim_ids else "")
        msg = (
            f"Fijado «solo {nombres_txt}» en {len(lista)} archivo(s) ({len(cambios)} cambio(s)).{suf_el} · Ctrl+Z para deshacer."
            if cambios
            else f"Esos {len(lista)} archivo(s) ya tenían exactamente a {nombres_txt}."
        )
        return {
            "ok": True,
            "directo": True,
            "archivos": len(lista),
            "cambios": len(cambios),
            "personas": dest_info,
            "personas_ids": [p["id"] for p in dest_info],
            "personas_afectadas": sorted(afectadas),
            "personas_eliminadas": elim_ids,
            "mensaje": msg,
        }
