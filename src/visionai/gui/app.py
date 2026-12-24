"""Ventana principal de VisionAI Studio 3 (customtkinter).

GUI fina sobre la API del core (T22): barra lateral de vistas, selector de tema
(T22b, DD-14) y modo claro/oscuro persistido (D-3). El indexado corre en un hilo
con progreso y cancelación (GUI-2/GUI-3). Cero red (const. #5).
"""
from __future__ import annotations

import threading

import customtkinter as ctk

from .. import config
from ..core.catalog import Catalog
from . import ajustes, themes
from .views import CONSTRUCTORES, VISTAS


class VisionAIApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.ajustes = ajustes.cargar()
        self.tema = self.ajustes["tema"] if self.ajustes["tema"] in themes.TEMAS else themes.DEFAULT_TEMA
        self.modo = self.ajustes["modo"] if self.ajustes["modo"] in themes.TEMPORADA else "oscuro"
        ctk.set_appearance_mode("dark" if self.modo == "oscuro" else "light")
        self.title("VisionAI Studio 3")
        self.geometry("1180x760")
        self.minsize(960, 620)
        self.catalogo_path = self.ajustes["catalogo"] or str(config.SALIDA_DIR / "catalog.db")
        self.manifest_path = str(config.SALIDA_DIR / "ultimo_manifest.json")
        self._cancelar_indexado = False
        self._indexando = False
        self._vista_actual = None
        self._barra_progreso = None  # la define la vista de indexado si está activa

        self.sidebar = ctk.CTkFrame(self, width=216, corner_radius=0)
        self.sidebar.pack(side="left", fill="y")
        self.derecha = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        self.derecha.pack(side="left", fill="both", expand=True)
        self.panel = ctk.CTkFrame(self.derecha, corner_radius=0, fg_color="transparent")
        self.panel.pack(side="top", fill="both", expand=True)
        self.barra = ctk.CTkLabel(self.derecha, text="", anchor="w")
        self.barra.pack(side="bottom", fill="x", padx=12, pady=(0, 8))

        self._construir_sidebar()
        self._mostrar(self.ajustes.get("ultima_vista") or "indexar")

    # --- color / tema / modo (T22b, D-3) ------------------------------------
    @property
    def colores(self):
        return themes.paleta(self.tema, self.modo)

    def _aplicar_shell(self):
        c = self.colores
        self.configure(fg_color=c["bg"])
        self.sidebar.configure(fg_color=c["sidebar"])
        self.panel.configure(fg_color=c["bg"])
        self.barra.configure(text_color=c["muted"])
        for btn in getattr(self, "_botones_vista", []):
            btn.configure(fg_color="transparent", text_color=c["text"], hover_color=c["card"])
        self.menu_tema.configure(fg_color=c["card"], button_color=c["accent"],
                                 button_hover_color=c["accent2"], text_color=c["text"])
        self.boton_modo.configure(fg_color=c["card"], hover_color=c["accent"], text_color=c["text"])

    def cambiar_tema(self, nombre):
        self.tema = nombre if nombre in themes.TEMAS else themes.DEFAULT_TEMA
        self._aplicar_shell()
        self._mostrar(self._vista_actual)
        self._guardar()

    def alternar_modo(self):
        self.modo = "claro" if self.modo == "oscuro" else "oscuro"
        ctk.set_appearance_mode("light" if self.modo == "claro" else "dark")
        self._aplicar_shell()
        self._mostrar(self._vista_actual)
        self._guardar()

    def _guardar(self):
        self.ajustes.update({"tema": self.tema, "modo": self.modo,
                             "catalogo": self.catalogo_path, "ultima_vista": self._vista_actual})
        ajustes.guardar(self.ajustes)

    # --- sidebar ------------------------------------------------------------
    def _construir_sidebar(self):
        c = self.colores
        ctk.CTkLabel(self.sidebar, text="VisionAI Studio",
                     font=ctk.CTkFont(size=18, weight="bold"),
                     text_color=c["accent"]).pack(pady=(18, 8), padx=16)
        self._botones_vista = []
        for clave, titulo in VISTAS:
            btn = ctk.CTkButton(self.sidebar, text=titulo, anchor="w",
                                command=lambda n=clave: self._mostrar(n))
            btn.pack(fill="x", padx=12, pady=3)
            self._botones_vista.append(btn)
        pie = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        pie.pack(side="bottom", fill="x", pady=12, padx=12)
        ctk.CTkLabel(pie, text="Tema", text_color=c["muted"]).pack(anchor="w")
        self.menu_tema = ctk.CTkOptionMenu(pie, values=themes.temas_disponibles(),
                                            command=self.cambiar_tema)
        self.menu_tema.set(self.tema)
        self.menu_tema.pack(fill="x", pady=(2, 8))
        self.boton_modo = ctk.CTkButton(pie, text="Modo claro/oscuro", command=self.alternar_modo)
        self.boton_modo.pack(fill="x")

    # --- navegación ---------------------------------------------------------
    def _mostrar(self, nombre):
        self._vista_actual = nombre
        for hijo in self.panel.winfo_children():
            hijo.destroy()
        self._barra_progreso = None
        constructor = CONSTRUCTORES.get(nombre)
        if constructor is not None:
            constructor(self, self.panel)
        self._aplicar_shell()
        self._guardar()

    # --- utilidades para las vistas ----------------------------------------
    def nuevo_catalogo(self) -> Catalog:
        config.SALIDA_DIR.mkdir(parents=True, exist_ok=True)
        return Catalog(self.catalogo_path)

    def estado(self, mensaje):
        self.barra.configure(text=mensaje)

    # --- indexado en hilo (GUI-2/3, cancelación) ---------------------------
    def indexar(self, carpeta, etiquetas):
        if self._indexando:
            self.estado("Ya hay un indexado en curso.")
            return
        if not carpeta:
            self.estado("Elige una carpeta primero.")
            return
        self._indexando = True
        self._cancelar_indexado = False
        labels = [s.strip() for s in etiquetas.split(",") if s.strip()]
        threading.Thread(target=self._trabajo_indexado, args=(carpeta, labels), daemon=True).start()

    def cancelar_indexado(self):
        self._cancelar_indexado = True
        self.estado("Cancelando…")

    def _trabajo_indexado(self, carpeta, labels):
        from ..core.organize import Pipeline
        cat = None
        try:
            cat = Catalog(self.catalogo_path)
            pipe = Pipeline(cat, labels=labels)

            def progreso(hecho, total):
                self.after(0, lambda h=hecho, t=total: self._paso_progreso(h, t))
                return not self._cancelar_indexado

            manifiesto = pipe.run(carpeta, on_progress=progreso, manifest_path=self.manifest_path)
            self.after(0, lambda m=manifiesto: self._fin_indexado(m))
        except Exception as exc:  # nunca romper el hilo sin avisar (C01: capturar mensaje por valor)
            msg = f"Error al indexar: {exc}"
            self.after(0, lambda m=msg: self.estado(m))
        finally:
            if cat is not None:
                try:
                    cat.close()
                except Exception:
                    pass
            self._indexando = False

    def _paso_progreso(self, hecho, total):
        self.estado(f"Indexando… {hecho}/{total}")
        if self._barra_progreso is not None:
            try:
                self._barra_progreso.set(hecho / max(total, 1))
            except Exception:
                pass

    def _fin_indexado(self, manifiesto):
        self.estado(f"Indexado: {manifiesto['organized']} organizadas, "
                    f"{manifiesto['revision']} en revisión, {manifiesto['total']} totales.")
        if self._barra_progreso is not None:
            try:
                self._barra_progreso.set(1.0)
            except Exception:
                pass