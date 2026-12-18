"""Vista de galería (T22): rejilla de miniaturas con selección, etiquetado por
lotes (T22d, ETQ-5/GUI-9) y correcciones de rostros (T22c, FAC-5/6), con alcance
confirmado (GUI-5) y deshacer. Cero red; los originales nunca se tocan."""
from __future__ import annotations

import tkinter.filedialog as fd
import tkinter.messagebox as mb

import customtkinter as ctk
from PIL import Image, ImageOps

from ..gallery import FaceGallery

MAX_MINIATURAS = 400  # tope de previsualización (el catálogo guarda todo)


def _miniatura(ruta, tam=150):
    img = Image.open(ruta)
    img = ImageOps.exif_transpose(img)
    img = img.convert("RGB")
    img.thumbnail((tam, tam))
    return img


def vista_galeria(app, parent):
    c = app.colores
    estado = {"checkboxes": {}, "personas": {}, "columnas": 5}

    # --- barra de herramientas ------------------------------------------------
    barra = ctk.CTkFrame(parent, fg_color="transparent")
    barra.pack(side="top", fill="x", padx=12, pady=(12, 6))
    ctk.CTkButton(barra, text="Actualizar", width=100,
                  command=lambda: refrescar()).pack(side="left")
    entrada_tag = ctk.CTkEntry(barra, placeholder_text="etiqueta…", width=150)
    entrada_tag.pack(side="left", padx=(10, 4))
    ctk.CTkButton(barra, text="+ Etiqueta", width=90,
                  command=lambda: etiquetar(True)).pack(side="left", padx=2)
    ctk.CTkButton(barra, text="− Etiqueta", width=90,
                  command=lambda: etiquetar(False)).pack(side="left", padx=2)
    menu_persona = ctk.CTkOptionMenu(barra, values=["(sin personas)"], width=150)
    menu_persona.pack(side="left", padx=(10, 4))
    ctk.CTkButton(barra, text="Asociar a persona…", width=140,
                  command=lambda: rostro(True)).pack(side="left", padx=2)
    ctk.CTkButton(barra, text="No pertenece…", width=110,
                  command=lambda: rostro(False)).pack(side="left", padx=2)
    ctk.CTkButton(barra, text="Favorito", width=80, command=lambda: favorito()).pack(side="left", padx=2)
    ctk.CTkButton(barra, text="Papelera", width=80, command=lambda: papelera()).pack(side="left", padx=2)
    ctk.CTkButton(barra, text="Deshacer", width=90, command=lambda: deshacer()).pack(side="right")
    conteo = ctk.CTkLabel(barra, text="", text_color=c["muted"])
    conteo.pack(side="right", padx=10)

    rejilla = ctk.CTkScrollableFrame(parent, fg_color="transparent")
    rejilla.pack(side="top", fill="both", expand=True, padx=12, pady=(0, 12))

    # --- lógica ---------------------------------------------------------------
    def seleccionados():
        return [fid for fid, cb in estado["checkboxes"].items() if cb.get()]

    def _actualizar_conteo(*_):
        n = len(seleccionados())
        conteo.configure(text=f"{n} seleccionadas")

    def refrescar():
        for hijo in rejilla.winfo_children():
            hijo.destroy()
        estado["checkboxes"] = {}
        with app.nuevo_catalogo() as cat:
            filas = cat.list_files()  # in_trash=False: ya excluye la papelera
            personas = {p["name"] or f"Persona {p['id']}": p["id"] for p in cat.list_persons()}
        estado["personas"] = personas
        menu_persona.configure(values=list(personas.keys()) or ["(sin personas)"])
        muestra = filas[:MAX_MINIATURAS]
        col = 0
        fila = 0
        for f in muestra:
            try:
                thumb = _miniatura(f["path"])
                img = ctk.CTkImage(light_image=thumb, dark_image=thumb, size=thumb.size)
            except Exception:
                continue  # archivo ilegible/corrupto: se salta en la previsualización
            tarjeta = ctk.CTkFrame(rejilla, fg_color=c["card"], corner_radius=10)
            tarjeta.grid(row=fila, column=col, padx=6, pady=6, sticky="n")
            cb = ctk.CTkCheckbox(tarjeta, text="", command=_actualizar_conteo)
            cb.pack(pady=(6, 2))
            lbl = ctk.CTkLabel(tarjeta, image=img, text="")
            lbl.image = img
            lbl.pack(padx=6, pady=(0, 2))
            ctk.CTkLabel(tarjeta, text=f["path"].split("\\")[-1][:18],
                         text_color=c["muted"]).pack(padx=6, pady=(0, 6))
            estado["checkboxes"][f["id"]] = cb
            col += 1
            if col >= estado["columnas"]:
                col = 0
                fila += 1
        if len(filas) > MAX_MINIATURAS:
            ctk.CTkLabel(rejilla, text=f"(mostrando {MAX_MINIATURAS} de {len(filas)}; "
                                       f"el catálogo conserva el resto)",
                         text_color=c["muted"]).grid(row=fila + 1, column=0, sticky="w")
        _actualizar_conteo()
        app.estado(f"{len(filas)} fotos en el catálogo.")

    def etiquetar(aniadir):
        ids = seleccionados()
        tag = entrada_tag.get().strip()
        if not ids or not tag:
            app.estado("Selecciona fotos y escribe una etiqueta.")
            return
        if not mb.askyesno("Confirmar alcance",
                           f"¿{('Añadir' if aniadir else 'Quitar')} la etiqueta «{tag}» "
                           f"a {len(ids)} foto(s)?"):
            return
        with app.nuevo_catalogo() as cat:
            tag_id = cat.get_or_create_tag(tag, kind="manual") if aniadir else _id_tag(cat, tag)
            if tag_id is None:
                app.estado(f"No existe la etiqueta «{tag}».")
                return
            for fid in ids:
                if aniadir:
                    cat.tag_file(fid, tag_id)
                else:
                    cat.untag_file(fid, tag_id)
            cat.record_correction("tag_batch", payload={"ids": ids, "tag": tag,
                                                         "tag_id": tag_id, "aniadir": aniadir})
        app.estado(f"Etiqueta «{tag}» {'añadida a' if aniadir else 'quitada de'} {len(ids)} foto(s).")

    def _id_tag(cat, nombre):
        for t in cat.all_tags():
            if t["name"] == nombre:
                return t["id"]
        return None

    def rostro(aniadir):
        ids = seleccionados()
        nombre = menu_persona.get()
        pid = estado["personas"].get(nombre)
        if not ids or pid is None:
            app.estado("Selecciona fotos y una persona válida.")
            return
        if not mb.askyesno("Confirmar alcance",
                           f"¿{'Asociar' if aniadir else 'Marcar «no pertenece» de'} {nombre} "
                           f"los rostros de {len(ids)} foto(s)?"):
            return
        with app.nuevo_catalogo() as cat:
            gal = FaceGallery(cat)
            if aniadir:
                gal.assign_to_person(ids, pid)
            else:
                gal.reject_from_person(ids, pid)
        app.estado(f"Corrección facial aplicada a {len(ids)} foto(s).")

    def favorito():
        ids = seleccionados()
        if not ids:
            app.estado("Selecciona fotos.")
            return
        with app.nuevo_catalogo() as cat:
            for fid in ids:
                cat.set_favorite(fid, True)
        app.estado(f"{len(ids)} foto(s) marcadas como favoritas.")

    def papelera():
        ids = seleccionados()
        if not ids:
            app.estado("Selecciona fotos.")
            return
        if not mb.askyesno("Confirmar", f"¿Mover {len(ids)} foto(s) a la papelera (30 días)?"):
            return
        with app.nuevo_catalogo() as cat:
            for fid in ids:
                cat.trash_file(fid)
        app.estado(f"{len(ids)} foto(s) en la papelera.")
        refrescar()

    def deshacer():
        with app.nuevo_catalogo() as cat:
            corr = cat.undo_last()
            if corr is None:
                app.estado("Nada que deshacer.")
                return
            payload = corr.get("payload") or {}
            kind = corr.get("kind")
            if kind in ("face_assign", "face_reject"):
                for ch in payload.get("cambios", []):
                    cat.set_link_person(ch["link_id"], ch["prev_person_id"], ch["prev_state"])
            elif kind == "tag_batch":
                tag_id, ids, aniadir = payload.get("tag_id"), payload.get("ids", []), payload.get("aniadir")
                for fid in ids:
                    if aniadir:
                        cat.untag_file(fid, tag_id)
                    else:
                        cat.tag_file(fid, tag_id)
        app.estado("Última corrección deshecha.")
        refrescar()

    refrescar()