"""Vistas de la GUI (T22): registro + indexado, informe, álbumes, etiquetas,
personas y papelera. La galería (selección + lotes + rostros) vive en
`views_galeria.py`. GUI fina sobre la API del core; cero red (const. #5)."""
from __future__ import annotations

import json
import pathlib
import tkinter.filedialog as fd
import tkinter.messagebox as mb

import customtkinter as ctk

from .views_galeria import vista_galeria

VISTAS = [("indexar", "Indexar"), ("galeria", "Galería"), ("informe", "Informe"),
          ("albumes", "Álbumes"), ("etiquetas", "Etiquetas"), ("personas", "Personas"),
          ("papelera", "Papelera")]


def _titulo(caja, texto, c):
    ctk.CTkLabel(caja, text=texto, font=ctk.CTkFont(size=16, weight="bold"),
                 text_color=c["text"]).pack(anchor="w", padx=16, pady=(14, 6))


# --- Indexar -----------------------------------------------------------------
def vista_indexar(app, parent):
    c = app.colores
    caja = ctk.CTkFrame(parent, fg_color=c["card"], corner_radius=12)
    caja.pack(padx=24, pady=24, fill="x")
    _titulo(caja, "Indexar una carpeta", c)
    fila = ctk.CTkFrame(caja, fg_color="transparent")
    fila.pack(fill="x", padx=16, pady=4)
    entrada = ctk.CTkEntry(fila, placeholder_text="Ruta de la carpeta…")
    entrada.pack(side="left", fill="x", expand=True)
    entrada.insert(0, app.ajustes.get("ultima_carpeta") or "")

    def examinar():
        ruta = fd.askdirectory()
        if ruta:
            entrada.delete(0, "end")
            entrada.insert(0, ruta)

    ctk.CTkButton(fila, text="Examinar…", width=110, command=examinar).pack(side="left", padx=6)
    fila2 = ctk.CTkFrame(caja, fg_color="transparent")
    fila2.pack(fill="x", padx=16, pady=4)
    ctk.CTkLabel(fila2, text="Categorías (coma):", text_color=c["muted"]).pack(side="left")
    etiquetas = ctk.CTkEntry(fila2, placeholder_text="gato, perro, …")
    etiquetas.pack(side="left", fill="x", expand=True, padx=6)
    etiquetas.insert(0, app.ajustes.get("etiquetas") or "")
    barra = ctk.CTkProgressBar(caja)
    barra.set(0)
    barra.pack(fill="x", padx=16, pady=(10, 4))
    app._barra_progreso = barra

    def lanzar():
        app.ajustes["ultima_carpeta"] = entrada.get()
        app.ajustes["etiquetas"] = etiquetas.get()
        app.indexar(entrada.get(), etiquetas.get())

    acciones = ctk.CTkFrame(caja, fg_color="transparent")
    acciones.pack(fill="x", padx=16, pady=(4, 14))
    ctk.CTkButton(acciones, text="Indexar", command=lanzar).pack(side="left")
    ctk.CTkButton(acciones, text="Cancelar", fg_color=c["peligro"],
                  hover_color=c["peligro"], command=app.cancelar_indexado).pack(side="left", padx=8)


# --- Informe -----------------------------------------------------------------
def vista_informe(app, parent):
    c = app.colores
    caja = ctk.CTkFrame(parent, fg_color=c["card"], corner_radius=12)
    caja.pack(padx=24, pady=24, fill="both", expand=True)
    _titulo(caja, "Informe y cola de revisión", c)

    def ver():
        ruta = pathlib.Path(app.manifest_path)
        if not ruta.exists():
            app.estado("Aún no hay manifest; indexa primero.")
            return
        from ..core.report import build, render_text
        manifiesto = json.loads(ruta.read_text(encoding="utf-8"))
        cuadro.delete("1.0", "end")
        cuadro.insert("1.0", render_text(build(manifiesto)))
        app.estado("Informe generado.")

    ctk.CTkButton(caja, text="Ver informe", command=ver).pack(anchor="w", padx=16, pady=4)
    cuadro = ctk.CTkTextbox(caja, wrap="word")
    cuadro.pack(fill="both", expand=True, padx=16, pady=(6, 14))


# --- Álbumes -----------------------------------------------------------------
def vista_albumes(app, parent):
    c = app.colores
    caja = ctk.CTkFrame(parent, fg_color=c["card"], corner_radius=12)
    caja.pack(padx=24, pady=24, fill="both", expand=True)
    _titulo(caja, "Álbumes", c)
    fila = ctk.CTkFrame(caja, fg_color="transparent")
    fila.pack(fill="x", padx=16, pady=4)
    nombre = ctk.CTkEntry(fila, placeholder_text="Nombre del álbum…")
    nombre.pack(side="left", fill="x", expand=True)

    lista = ctk.CTkScrollableFrame(caja, fg_color="transparent")
    lista.pack(fill="both", expand=True, padx=16, pady=6)

    def crear():
        n = nombre.get().strip()
        if not n:
            return
        with app.nuevo_catalogo() as cat:
            cat.create_album(n)
        nombre.delete(0, "end")
        listar()
        app.estado(f"Álbum «{n}» creado.")

    def borrar(album_id):
        with app.nuevo_catalogo() as cat:
            cat.delete_album(album_id)  # disuelve pertenencias; nunca borra fotos (ALB-1)
        listar()

    def listar():
        for hijo in lista.winfo_children():
            hijo.destroy()
        with app.nuevo_catalogo() as cat:
            albums = cat.list_albums()
        if not albums:
            ctk.CTkLabel(lista, text="(sin álbumes)", text_color=c["muted"]).pack(anchor="w")
        for a in albums:
            f = ctk.CTkFrame(lista, fg_color="transparent")
            f.pack(fill="x", pady=2)
            ctk.CTkLabel(f, text=a["name"], text_color=c["text"]).pack(side="left")
            ctk.CTkButton(f, text="Borrar", width=70, fg_color=c["peligro"],
                          hover_color=c["peligro"],
                          command=lambda i=a["id"]: borrar(i)).pack(side="right")

    ctk.CTkButton(fila, text="Crear", command=crear).pack(side="left", padx=6)
    listar()


# --- Etiquetas ---------------------------------------------------------------
def vista_etiquetas(app, parent):
    c = app.colores
    caja = ctk.CTkFrame(parent, fg_color=c["card"], corner_radius=12)
    caja.pack(padx=24, pady=24, fill="both", expand=True)
    _titulo(caja, "Etiquetas", c)
    ctk.CTkLabel(caja, text="Las automáticas se recalculan en cada rescan; las manuales "
                            "nunca se sobrescriben (ETQ-2).", text_color=c["muted"]).pack(anchor="w", padx=16)
    lista = ctk.CTkScrollableFrame(caja, fg_color="transparent")
    lista.pack(fill="both", expand=True, padx=16, pady=6)

    def listar():
        for hijo in lista.winfo_children():
            hijo.destroy()
        with app.nuevo_catalogo() as cat:
            tags = cat.all_tags()
        if not tags:
            ctk.CTkLabel(lista, text="(sin etiquetas)", text_color=c["muted"]).pack(anchor="w")
        for t in tags:
            kind = "auto" if t["kind"] == "auto" else "manual"
            ctk.CTkLabel(lista, text=f"{t['name']}  ·  {kind}", text_color=c["text"]).pack(anchor="w", pady=2)

    listar()


# --- Personas ---------------------------------------------------------------
def vista_personas(app, parent):
    c = app.colores
    caja = ctk.CTkFrame(parent, fg_color=c["card"], corner_radius=12)
    caja.pack(padx=24, pady=24, fill="both", expand=True)
    _titulo(caja, "Personas", c)
    ctk.CTkLabel(caja, text="Asocia o rechaza rostros desde la Galería (selección múltiple).",
                 text_color=c["muted"]).pack(anchor="w", padx=16)
    fila = ctk.CTkFrame(caja, fg_color="transparent")
    fila.pack(fill="x", padx=16, pady=4)
    nombre = ctk.CTkEntry(fila, placeholder_text="Nombre de la persona…")
    nombre.pack(side="left", fill="x", expand=True)

    lista = ctk.CTkScrollableFrame(caja, fg_color="transparent")
    lista.pack(fill="both", expand=True, padx=16, pady=6)

    def crear():
        n = nombre.get().strip()
        if not n:
            return
        with app.nuevo_catalogo() as cat:
            cat.create_person(n)
        nombre.delete(0, "end")
        listar()

    def borrar(pid):
        with app.nuevo_catalogo() as cat:
            cat.delete_person(pid)
        listar()

    def listar():
        for hijo in lista.winfo_children():
            hijo.destroy()
        with app.nuevo_catalogo() as cat:
            personas = cat.list_persons()
        if not personas:
            ctk.CTkLabel(lista, text="(sin personas)", text_color=c["muted"]).pack(anchor="w")
        for p in personas:
            f = ctk.CTkFrame(lista, fg_color="transparent")
            f.pack(fill="x", pady=2)
            ctk.CTkLabel(f, text=p["name"] or f"Persona {p['id']}", text_color=c["text"]).pack(side="left")
            ctk.CTkButton(f, text="Borrar", width=70, fg_color=c["peligro"], hover_color=c["peligro"],
                          command=lambda i=p["id"]: borrar(i)).pack(side="right")

    ctk.CTkButton(fila, text="Crear", command=crear).pack(side="left", padx=6)
    listar()


# --- Papelera (DEC-5) -------------------------------------------------------
def vista_papelera(app, parent):
    c = app.colores
    caja = ctk.CTkFrame(parent, fg_color=c["card"], corner_radius=12)
    caja.pack(padx=24, pady=24, fill="both", expand=True)
    _titulo(caja, "Papelera (30 días)", c)
    ctk.CTkLabel(caja, text="Las fotos se conservan 30 días; el vaciado definitivo exige "
                            "confirmación explícita (DEC-5).", text_color=c["muted"]).pack(anchor="w", padx=16)
    lista = ctk.CTkScrollableFrame(caja, fg_color="transparent")
    lista.pack(fill="both", expand=True, padx=16, pady=6)

    def restaurar(fid):
        with app.nuevo_catalogo() as cat:
            cat.restore_file(fid)
        listar()
        app.estado("Foto restaurada.")

    def vaciar():
        if not mb.askyesno("Vaciado definitivo",
                           "¿VACIAR la papelera definitivamente? Esta acción borra las filas "
                           "y sus vínculos; las fotos físicas permanecen hasta que el sistema "
                           "las elimine. ¿Continuar?"):
            return
        with app.nuevo_catalogo() as cat:
            n = len(cat.purge_trashed())
        listar()
        app.estado(f"Papelera vaciada ({n} registros).")

    def listar():
        for hijo in lista.winfo_children():
            hijo.destroy()
        with app.nuevo_catalogo() as cat:
            rows = cat.list_trash()
        if not rows:
            ctk.CTkLabel(lista, text="(papelera vacía)", text_color=c["muted"]).pack(anchor="w")
        for r in rows:
            f = ctk.CTkFrame(lista, fg_color="transparent")
            f.pack(fill="x", pady=2)
            ctk.CTkLabel(f, text=pathlib.Path(r["path"]).name, text_color=c["text"]).pack(side="left")
            ctk.CTkButton(f, text="Restaurar", width=90,
                          command=lambda i=r["id"]: restaurar(i)).pack(side="right")

    ctk.CTkButton(caja, text="Vaciar definitivamente", fg_color=c["peligro"],
                  hover_color=c["peligro"], command=vaciar).pack(anchor="w", padx=16, pady=6)
    listar()


CONSTRUCTORES = {"indexar": vista_indexar, "galeria": vista_galeria, "informe": vista_informe,
                 "albumes": vista_albumes, "etiquetas": vista_etiquetas,
                 "personas": vista_personas, "papelera": vista_papelera}