"""Puente real API<->JS para la GUI web (pywebview `js_api`).

Capa fina sobre core (catalog, organize, report), gallery y engines: ningún
método reimplementa lógica de dominio, solo traduce argumentos/valores a
datos JSON-serializables y orquesta hilos con progreso y cancelación
(ORG-3/GUI-2/GUI-3). Las operaciones pesadas (indexar, correcciones faciales,
análisis de duplicados) arrancan en un hilo y se consultan con `progreso()`.

Seguridad de datos (const. #3 / DEC-5): los originales NUNCA se mueven,
renombran ni borran; borrar = marcar en el catálogo (papelera reversible de
30 días); el vaciado definitivo exige confirmación explícita de la UI.
Exportación física opcional = solo copia (D-1). Cero red en ejecución
(const. #5): miniaturas locales, fuentes empaquetadas. Única excepción
medida: el servidor de medios loopback (127.0.0.1) que permite el
reproductor de vídeo integrado — sin salida a Internet, se apaga con la
ventana y solo sirve archivos ya presentes en el catálogo local.
"""
from __future__ import annotations

import gc
import json
import logging
import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

from .. import config
from .. import labels as etiquetas_mod
from ..core.catalog import Catalog
from ..core.report import build as build_informe
from ..engines.similarity import order_by_similarity
from ..gallery import FaceGallery
from . import thumbs
from . import chrome
from . import video_cache
from .api_duplicados import ApiDuplicadosMixin
from .api_media import ApiMediaMixin
from .api_mejora import ApiMejoraMixin
from .api_organizacion import ApiOrganizacionMixin
from .api_personas import ApiPersonasMixin
from .media_server import MediaServer

_log = logging.getLogger("visionai.gui_web")

MANIFESTO_NOMBRE = "ultimo_manifest.json"
TEMAS_WEB = {"aurora": "Aurora", "vaporwave": "Vaporwave",
             "neu": "Neumorphism", "hneu": "Horror Neo", "glass": "Liquid Glass"}
TEMAS_WEB_INV = {v: k for k, v in TEMAS_WEB.items()}
_TEMATICA_EXPR = "CASE WHEN o.file_id IS NOT NULL THEN o.tematica ELSE a.category END"
_ORDENES = {
    "recientes": "f.mtime DESC",
    "antiguas": "f.mtime ASC",
    "nombre": "f.path COLLATE NOCASE ASC",
    "anadidos": "f.added_at DESC",
    "tematica": (
        f"CASE WHEN ({_TEMATICA_EXPR}) IS NULL OR TRIM({_TEMATICA_EXPR})='' THEN 1 ELSE 0 END ASC, "
        f"({_TEMATICA_EXPR}) COLLATE NOCASE ASC, f.mtime DESC, f.id DESC"
    ),
}
_VIDEO_EXTS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}


class _SinPesos:
    """Stub honesto cuando faltan los pesos: evita reintentos lentos por
    archivo sin fingir capacidades que no existen."""

    def embed_media(self, ruta):  # noqa: ANN001 — firma compatible
        raise RuntimeError("pesos del clasificador no disponibles")

    def rostros(self, ruta):  # noqa: ANN001
        raise RuntimeError("pesos faciales no disponibles")


def _video_dims(path):
    """Carga el decodificador sólo para metadatos de vídeos antiguos."""
    from ..core.organize import _video_dims as dims
    return dims(path)


def _json_lista(texto):
    try:
        return json.loads(texto) if texto else []
    except (ValueError, TypeError):
        return []


class Api(ApiMediaMixin, ApiOrganizacionMixin, ApiPersonasMixin, ApiDuplicadosMixin, ApiMejoraMixin):
    """Objeto expuesto a JavaScript como `window.pywebview.api`."""

    def __init__(self, catalogo=None, salida=None, classifier=None,
                 face_engine=None, dialogo_carpeta=None, dialogo_archivo=None):
        self.salida = Path(salida) if salida else config.SALIDA_DIR
        if catalogo:
            self.ruta_catalogo = Path(catalogo)
        else:
            # D-1: el catálogo es cambiable; si los ajustes guardan uno, se usa
            guardado = self._leer_ajustes().get("catalogo")
            self.ruta_catalogo = Path(guardado) if guardado else config.SALIDA_DIR / "catalog.db"
        self._classifier = classifier
        self._face_engine = face_engine
        self._dialogo_carpeta = dialogo_carpeta   # callable() -> str | None
        self._dialogo_archivo = dialogo_archivo   # callable() -> str | None
        self._lock = threading.Lock()
        self._tarea = self._tarea_nueva()
        self._dups = None            # caché {"fuente", "grupos"} del análisis en vivo
        self._keeps = None           # caché {file_id} «conservar» (dup_keeps)
        self._keeps_hashes = None    # caché {hash} de dup_keeps (respaldo tras re-indexados)
        self._manifest_cache = None  # (mtime, dict|None)
        self._bytes_cache = None     # (ts, total|None)
        self._bytes_extra = {}       # stat() cacheado por ruta (filas heredadas sin size)
        self._sim_cache = None       # caché de la matriz CLIP para «similares»
        self._gen_emb = 0            # se incrementa al indexar/cambiar el catálogo
        self._media = None           # MediaServer perezoso (reproductor de vídeo)
        self._media_lock = threading.Lock()
        # Caché de transcodificación (Fase 11): HEVC/otros → H.264/AAC bajo
        # demanda con el ffmpeg ya instalado; los originales no se tocan.
        # Directorio plano compartido entre catálogos: la identidad de cada
        # entrada vive en su clave canónica (video_cache.clave_original:
        # fuente resuelta + versión de alta resolución), así que dos
        # catálogos con el mismo fid no colisionan y las versiones viejas
        # no se sirven.
        self._vcache = video_cache.CacheVideos(self.salida / "video_cache")
        # executor acotado de miniaturas a nivel de instancia (antes se creaba
        # uno nuevo por cada lote de 200 ids); se cierra limpiamente en cerrar()
        self._thumbs_ex = None
        self._thumbs_ex_lock = threading.Lock()
        self._window = None         # lo inyecta app.py (diálogos nativos); privado:
                            # pywebview introspecciona attrs públicos del js_api y
                            # tocar window.native revienta con recursión COM

    # --- infraestructura ------------------------------------------------------
    @staticmethod
    def _tarea_nueva():
        return {"activa": False, "tipo": "", "hecho": 0, "total": 0,
                "mensaje": "", "error": None, "resultado": None, "cancelar": False}

    def _cat(self) -> Catalog:
        cat = Catalog(self.ruta_catalogo)
        cat.con.execute("PRAGMA busy_timeout = 15000")
        return cat

    def _ruta_manifiesto(self) -> Path:
        return self.salida / MANIFESTO_NOMBRE

    def _ruta_ajustes(self) -> Path:
        return self.salida / "gui_settings.json"

    def _dir_thumbs(self) -> Path:
        return self.salida / "thumbs"

    def _lanzar(self, tipo: str, fn, mensaje: str = "") -> dict:
        """Ejecuta `fn(reportar, cancelar)` en hilo; una tarea a la vez."""
        with self._lock:
            if self._tarea["activa"]:
                return {"ok": False, "mensaje": "Ya hay una tarea en curso; espera a que termine."}
            self._tarea = self._tarea_nueva()
            self._tarea.update(tipo=tipo, mensaje=mensaje, activa=True)

        def reportar(hecho, total, msg=None):
            with self._lock:
                self._tarea["hecho"], self._tarea["total"] = int(hecho), int(total)
                if msg:
                    self._tarea["mensaje"] = str(msg)

        def cancelar() -> bool:
            with self._lock:
                return bool(self._tarea["cancelar"])

        def wrap():
            try:
                resultado = fn(reportar, cancelar)
                with self._lock:
                    self._tarea["resultado"] = resultado
                    # NO llamar a cancelar() aquí: ya tiene el lock y no es reentrante
                    if not self._tarea["cancelar"]:
                        self._tarea["mensaje"] = "Completado"
            except Exception as exc:  # la UI muestra el error con honestidad
                with self._lock:
                    self._tarea["error"] = f"{type(exc).__name__}: {exc}"
            finally:
                with self._lock:
                    self._tarea["activa"] = False

        threading.Thread(target=wrap, daemon=True, name=f"tarea-{tipo}").start()
        return {"ok": True}

    def _diferir(self, fn, intentos: int = 12, intervalo: float = 0.5) -> None:
        """Reintenta fn() en un hilo daemon hasta que devuelva truthy o agotar
        los intentos. Para lo que depende de la ventana nativa: en boot() la UI
        puede llamarnos antes de que exista win.native.Handle. acotado a propósito:
        un reintento infinito envenenaría el arranque."""
        def _loop():
            for i in range(intentos):
                try:
                    if fn():
                        return
                except Exception as exc:
                    _log.debug("reintento diferido %d/%d falló: %s", i + 1, intentos, exc)
                time.sleep(intervalo)
            _log.warning("reintento diferido agotado tras %d intentos; el motivo viaja "
                         "en la última respuesta de la API", intentos)
        threading.Thread(target=_loop, daemon=True, name="reintento-diferido").start()

    # --- ajustes / preferencias ------------------------------------------------
    # Ancho de miniatura de la galería (slider): rango y defecto únicos para
    # API y UI. Se persiste en gui_settings.json junto a tema/modo. El valor se
    # guarda tal cual (solo se acota al rango): el paso continuo evita los
    # «puntos muertos» del arrastre; las miniaturas se siguen pidiendo en
    # tamaños cuantizados (buckets de tamPedidoThumbs) para no multiplicar la
    # caché. TAM_THUMB_PASO queda definido por compatibilidad, sin uso.
    TAM_THUMB_DEF, TAM_THUMB_MIN, TAM_THUMB_MAX, TAM_THUMB_PASO = 220, 160, 320, 20

    @classmethod
    def _tam_thumb(cls, v, por_defecto=None) -> int:
        """Entero en [MIN, MAX]; no numérico cae al defecto."""
        if por_defecto is None:
            por_defecto = cls.TAM_THUMB_DEF
        try:
            v = int(v)
        except (TypeError, ValueError):
            return por_defecto
        v = max(cls.TAM_THUMB_MIN, min(cls.TAM_THUMB_MAX, v))
        return v

    def _leer_ajustes(self) -> dict:
        try:
            data = json.loads(self._ruta_ajustes().read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _escribir_ajustes(self, **campos) -> None:
        data = self._leer_ajustes()
        data.update(campos)
        self.salida.mkdir(parents=True, exist_ok=True)
        self._ruta_ajustes().write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                        encoding="utf-8")

    def _ajustes_web(self) -> dict:
        data = self._leer_ajustes()
        return {
            "tema": TEMAS_WEB_INV.get(data.get("tema"), "aurora"),
            "modo": "claro" if data.get("modo") == "claro" else "oscuro",
            "ultima_carpeta": data.get("ultima_carpeta"),
            "etiquetas": data.get("etiquetas") or "",
            "tam_thumb": self._tam_thumb(data.get("tam_thumb")),
        }

    def guardar_ajustes(self, tema, modo, tam=None) -> dict:
        t = TEMAS_WEB.get(str(tema), "aurora")
        m = "claro" if str(modo) == "claro" else "oscuro"
        campos = {"tema": t, "modo": m}
        if tam is not None:  # _escribir_ajustes mergea: tema/modo no se pisan
            campos["tam_thumb"] = self._tam_thumb(tam)
        self._escribir_ajustes(**campos)
        return {"ok": True, "tema": tema if t == TEMAS_WEB.get(str(tema)) else "aurora", "modo": m}

    def usar_catalogo(self, ruta) -> dict:
        """Cambia el catálogo SQLite activo (D-1). La UI recarga después."""
        r = Path(str(ruta or "").strip())
        if not str(r):
            return {"ok": False, "mensaje": "Ruta de catálogo vacía."}
        with self._lock:
            if self._tarea["activa"]:
                return {"ok": False, "mensaje": "Espera a que termine la tarea en curso."}
            self.ruta_catalogo = r
        self._escribir_ajustes(catalogo=str(r))
        self._manifest_cache = None
        self._bytes_cache = None
        self._bytes_extra = {}  # las rutas medidas eran del catálogo anterior
        self._dups = None
        self._keeps = None  # las excepciones «conservar» eran del catálogo anterior
        self._keeps_hashes = None  # ídem: el respaldo por hash es del catálogo viejo
        with self._media_lock:  # el servidor de medios apuntaba al catálogo viejo
            if self._media is not None:
                self._media.stop()
                self._media = None
        # el caché de vídeo no cambia de directorio (la identidad de cada
        # entrada vive en su clave canónica), pero la instancia se
        # reconstruye: los estados de transcodificación eran del catálogo
        # anterior y no deben heredarse. La instancia vieja se desconecta
        # ANTES de crearse la nueva para que sus conversiones en vuelo, al
        # terminar, no toquen la caché compartida del catálogo activo (ni
        # purguen fid homónimo ni expulsen por LRU); el constructor de la
        # nueva instancia tampoco borra sus parciales (registro de vivos).
        self._vcache.desconectar()
        self._vcache = video_cache.CacheVideos(self.salida / "video_cache")
        return {"ok": True, "ruta": str(r)}

    # --- estado ----------------------------------------------------------------
    def estado(self) -> dict:
        aj = self._ajustes_web()
        datos: dict = {"version": "3", "catalogo": str(self.ruta_catalogo),
                       "salida": str(self.salida), "tarea": self.progreso(),
                       "ajustes": aj, "modelos": self._estado_modelos(),
                       "manifest": self._estado_manifest(), "duplicados": 0,
                       "bytes_total": None}
        try:
            with self._cat() as cat:
                q = cat.con.execute
                datos["fotos"] = q("SELECT COUNT(*) n FROM files WHERE in_trash=0 AND is_video=0").fetchone()["n"]
                datos["videos"] = q("SELECT COUNT(*) n FROM files WHERE in_trash=0 AND is_video=1").fetchone()["n"]
                datos["papelera"] = q("SELECT COUNT(*) n FROM files WHERE in_trash=1").fetchone()["n"]
                datos["favoritos"] = q("SELECT COUNT(*) n FROM files WHERE in_trash=0 AND favorite=1").fetchone()["n"]
                datos["albumes"] = q("SELECT COUNT(*) n FROM albums").fetchone()["n"]
                datos["etiquetas"] = q("SELECT COUNT(*) n FROM tags").fetchone()["n"]
                datos["personas"] = q("SELECT COUNT(*) n FROM persons").fetchone()["n"]
        except sqlite3.Error:
            datos.update(fotos=0, videos=0, papelera=0, favoritos=0,
                         albumes=0, etiquetas=0, personas=0)
        dups = self._dups_estado()
        datos["duplicados"] = len(dups["grupos"]) if dups else 0
        datos["bytes_total"] = self._bytes_total()
        # Fase 3.2: URL base de miniaturas para la galería (servidor local;
        # "" si no está disponible y la UI usa el flujo por lotes)
        datos["thumbs_base"] = self.thumbs_base()
        # Chrome nativo de Windows: oculta la barra HTML duplicada y desactiva
        # bordes manuales para conservar Snap Layouts y comportamiento nativo.
        datos["chrome_nativo"] = (sys.platform == "win32")
        try:
            from ..engines.enhance import estado_hardware
            datos["hardware"] = estado_hardware()
        except Exception:
            datos["hardware"] = None
        return datos

    def _liberar_memoria(self):
        """Fase 2.5: libera RAM y vacía la caché de CUDA tras una tarea pesada.

        Quien llama debe haber soltado antes las referencias a los motores
        (las locales de la tarea o vía `Pipeline.liberar_motores()`); aquí se
        forcea el gc y, si hay GPU, se devuelve la memoria al pool de torch.
        """
        gc.collect()
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

    def _estado_modelos(self) -> dict:
        def _hay(nombre):
            try:
                return bool(config.find_model(nombre))
            except Exception:
                return False
        return {
            "siglip2": _hay(config.SIGLIP2_ARCH),
            "buffalo": _hay(config.BUFFALO_L),
            "dinov2": _hay(config.DINOV2_ARCH),
        }

    def _manifest(self):
        ruta = self._ruta_manifiesto()
        try:
            mtime = ruta.stat().st_mtime
        except OSError:
            return None
        if self._manifest_cache and self._manifest_cache[0] == mtime:
            return self._manifest_cache[1]
        try:
            data = json.loads(ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        self._manifest_cache = (mtime, data if isinstance(data, dict) else None)
        return self._manifest_cache[1]

    def _estado_manifest(self):
        man = self._manifest()
        if man is None:
            return None
        return {"carpeta": man.get("folder"), "total": man.get("total"),
                "finished_at": man.get("finished_at"), "duration_s": man.get("duration_s")}

    def _bytes_total(self):
        ahora = time.time()
        if self._bytes_cache and ahora - self._bytes_cache[0] < 30:
            return self._bytes_cache[1]
        total = None
        try:
            with self._cat() as cat:
                # columna `size` (poblada en indexados nuevos): SUM en SQLite.
                # Las filas heredadas sin tamaño se completan con stat() por
                # ruta, medido una sola vez (caché _bytes_extra).
                fila = cat.con.execute(
                    "SELECT SUM(size) s, COUNT(*) n FROM files WHERE in_trash=0").fetchone()
                if fila is not None and fila["s"] is not None:
                    total = int(fila["s"])
                    if fila["n"]:
                        faltan = cat.con.execute(
                            "SELECT path FROM files WHERE in_trash=0 AND size IS NULL").fetchall()
                        if faltan:
                            # Caché POR RUTA: el catálogo heredado puede traer
                            # miles de filas sin `size`; antes cada expiración
                            # de 30 s volvía a hacer stat() de todas (costoso
                            # en discos lentos, y estado() corre en cada
                            # refrescar()). Ahora cada ruta se mide una sola
                            # vez; las que ya no existen en disco no se
                            # cachean y se reintenta en la próxima expiración.
                            extra = 0
                            for r in faltan:
                                p = r["path"]
                                if p not in self._bytes_extra:
                                    try:
                                        self._bytes_extra[p] = Path(p).stat().st_size
                                    except OSError:
                                        continue
                                extra += self._bytes_extra[p]
                            total += extra
        except sqlite3.Error:
            total = None
        self._bytes_cache = (ahora, total)
        return total

    # --- diálogos nativos -------------------------------------------------------
    def elegir_carpeta(self) -> dict:
        fn = self._dialogo_carpeta
        if fn is None and self._window is not None:
            fn = lambda: self._window.create_file_dialog(  # noqa: E731
                _folder_dialog_type(), directory=self._ajustes_web().get("ultima_carpeta") or "")
        if fn is None:
            return {"ok": False, "mensaje": "Diálogo no disponible; escribe la ruta manualmente."}
        try:
            res = fn()
            if isinstance(res, (list, tuple)):
                res = res[0] if res else None
            return {"ok": True, "ruta": str(res) if res else None}
        except Exception as exc:
            return {"ok": False, "mensaje": f"{type(exc).__name__}: {exc}"}

    def elegir_catalogo(self) -> dict:
        fn = self._dialogo_archivo
        if fn is None and self._window is not None:
            fn = lambda: self._window.create_file_dialog(  # noqa: E731
                _open_dialog_type(), directory=str(self.ruta_catalogo.parent),
                file_types=("Catálogo SQLite (*.db)", "Todos los archivos (*.*)"))
        if fn is None:
            return {"ok": False, "mensaje": "Diálogo no disponible."}
        try:
            res = fn()
            if isinstance(res, (list, tuple)):
                res = res[0] if res else None
            return {"ok": True, "ruta": str(res) if res else None}
        except Exception as exc:
            return {"ok": False, "mensaje": f"{type(exc).__name__}: {exc}"}

    # --- indexado ----------------------------------------------------------------
    def _workers_indexado(self) -> int:
        """Hilos de indexado: I/O + decode + inferencia. Aprovecha la CPU
        moderna para prefetch/decode y alimentar la GPU sin saturar el disco
        (24 hilos lógicos -> 12)."""
        return max(4, min(12, (os.cpu_count() or 8) // 2))

    @staticmethod
    def _resolver_etiquetas(customs: list, tax) -> tuple:
        """(etiquetas_display, prompts_modelo) según el modo elegido en la UI.

        `tax` viene de la interfaz: "todas" (taxonomía integrada completa),
        "sel" (lista concreta), "ninguna" (sin clasificación) o "personal"
        (solo lo escrito a mano). `None` conserva el comportamiento antiguo:
        texto libre; si además está vacío, taxonomía completa por defecto.

        Los nombres de la taxonomía se EMBEBEN en inglés (SigLIP 2 es
        monolingüe y rinde mejor así) y se MUESTRAN en español; lo escrito a
        mano pasa a los dos lados tal cual.
        """
        t = str(tax or "").lower()
        if t == "ninguna":
            return [], []
        if t == "todas" or (not t and not customs):
            return list(etiquetas_mod.LISTA_ES), list(etiquetas_mod.LISTA_PROMPTS)
        if t == "sel":
            return list(customs), [etiquetas_mod.MAP_ES_EN.get(x, x) for x in customs]
        # "personal" o texto libre del modo antiguo
        return list(customs), list(customs)

    def indexar(self, carpeta, etiquetas="", exportar=False, tax=None) -> dict:
        carp = Path(str(carpeta or "").strip().strip('"'))
        if not carp.is_dir():
            return {"ok": False, "mensaje": f"La carpeta no existe: {carp}"}
        customs = [s.strip() for s in str(etiquetas or "").split(",") if s.strip()]
        labels, prompts = self._resolver_etiquetas(customs, tax)
        exportar = bool(exportar)
        ts = time.strftime("%Y%m%d_%H%M%S")
        outdir = self.salida / f"organizado_{ts}"
        manifiesto = self._ruta_manifiesto()
        workers = self._workers_indexado()

        def fn(reportar, cancelar):
            from ..core.organize import Pipeline
            classifier = self._classifier
            face_engine = self._face_engine
            if classifier is None and not self._estado_modelos()["siglip2"]:
                classifier = _SinPesos()
            if face_engine is None and not self._estado_modelos()["buffalo"]:
                face_engine = _SinPesos()
            pipe = None
            try:
                with self._cat() as cat:
                    pipe = Pipeline(cat, classifier=classifier, face_engine=face_engine,
                                    labels=labels, prompts=prompts)
                    def prog(hecho, total):
                        reportar(hecho, total, f"{hecho} de {total} archivos")
                        return not cancelar()
                    man = pipe.run(carp, on_progress=prog, export=exportar,
                                   output_dir=str(outdir) if exportar else None,
                                   manifest_path=str(manifiesto),
                                   workers=workers, cancelar=cancelar)
                    cancelado = bool(man.get("cancelado"))
                self._manifest_cache = None
                self._bytes_cache = None
                self._bytes_extra = {}  # el reindex puede haber cambiado tamaños
                self._sim_cache = None
                with self._lock:
                    self._gen_emb += 1
                self._escribir_ajustes(ultima_carpeta=str(carp), etiquetas=str(etiquetas or ""))
                if cancelado:
                    return {"cancelado": True, "total": man.get("total"),
                            "procesados": man.get("total"), "mensaje": "Indexado cancelado."}
                return {"cancelado": False, "total": man.get("total"), "organizadas": man.get("organized"),
                        "revision": man.get("revision"), "grupos": man.get("duplicate_groups"),
                        "errores": man.get("errors"), "duracion_s": man.get("duration_s"),
                        "copias": str(outdir) if exportar else None}

            finally:
                # Fase 2.5: soltar los motores de la corrida y liberar RAM/VRAM.
                if pipe is not None:
                    pipe.liberar_motores()
                classifier = None
                face_engine = None
                self._liberar_memoria()
        return self._lanzar("indexar", fn, "Preparando indexado…")

    def anadir_carpeta(self, carpeta) -> dict:
        """Alta rápida SIN análisis (tanda 2): registro no destructivo.

        Registra los originales de la carpeta en el catálogo —ruta, mtime,
        tamaño y flag de vídeo— sin moverlos, copiarlos ni borrarlos
        (const. #3) y sin ejecutar ningún motor: ni hashes de contenido, ni
        CLIP, ni rostros, ni duplicados, ni calidad. Idempotente por ruta:
        reañadir la misma carpeta no duplica filas, una fila en la papelera
        no resucita y las etiquetas/álbumes/temas/análisis previos quedan
        intactos. Las fotos y los vídeos quedan visibles en la galería con
        miniaturas bajo demanda; el análisis posterior lo inicia el usuario
        de forma explícita (`indexar` o `analizar_biblioteca`) y estas filas
        no se saltan ni duplican (path UNIQUE + sin estado vigente).
        """
        ruta = str(carpeta or "").strip().strip('"').strip()
        if not ruta:
            return {"ok": False, "mensaje": "Elige primero una carpeta."}
        carp = Path(ruta)
        if not carp.is_dir():
            return {"ok": False, "mensaje": f"La carpeta no existe: {carp}"}

        def fn(reportar, cancelar):
            from ..core.registrar import registrar_carpeta
            with self._cat() as cat:
                stats = registrar_carpeta(cat, carp, reportar=reportar, cancelar=cancelar)
            # el registro añadió filas con tamaño: invalidar cachés de estado
            self._bytes_cache = None
            self._bytes_extra = {}
            self._escribir_ajustes(ultima_carpeta=str(carp))
            if stats["cancelado"]:
                return {"cancelado": True, "mensaje": "Registro cancelado.", **stats}
            return stats

        return self._lanzar("anadir_carpeta", fn, "Preparando registro…")

    def analizar_biblioteca(self, etiquetas="", tax=None, rostros=True) -> dict:
        """Analiza filas existentes sin importar ni modificar originales."""
        customs = [s.strip() for s in str(etiquetas or "").split(",") if s.strip()]
        if tax not in (None, "todas", "sel", "personal", "ninguna"):
            return {"ok": False, "mensaje": "Modo de etiquetas desconocido."}
        labels, prompts = self._resolver_etiquetas(customs, tax)
        if not labels and not rostros:
            return {"ok": False, "mensaje": "Selecciona etiquetas o rostros."}
        estado = self._estado_modelos()
        faltan = []
        siglip_path = config.find_model(config.SIGLIP2_ARCH) if labels and self._classifier is None else None
        if labels and self._classifier is None and (not estado["siglip2"] or not siglip_path or
                not any(p.is_file() for pattern in ("*.safetensors", "*.bin", "*.pth", "*.pt")
                        for p in Path(siglip_path).glob(pattern))):
            faltan.append("SigLIP 2")
        buffalo_path = config.find_model(config.BUFFALO_L) if rostros and self._face_engine is None else None
        if rostros and self._face_engine is None and (not estado["buffalo"] or not buffalo_path or
                not any(p.is_file() for p in Path(buffalo_path).glob('*.onnx'))):
            faltan.append("buffalo_l")
        if faltan:
            return {"ok": False, "mensaje": "Faltan modelos: " + ", ".join(faltan), "modelos_faltantes": faltan}

        def fn(reportar, cancelar):
            from ..core.library_analysis import analizar
            classifier = self._classifier
            face_engine = self._face_engine
            if labels and classifier is None:
                from ..engines.classify import Classifier
                classifier = Classifier.load()
            if rostros and face_engine is None:
                from ..engines.faces import FaceEngine
                face_engine = FaceEngine()
            try:
                with self._cat() as cat:
                    return analizar(cat, labels=labels, prompts=prompts,
                                    classifier=classifier if labels else None,
                                    face_engine=face_engine if rostros else None,
                                    reportar=reportar, cancelar=cancelar)
            finally:
                # Fase 2.5: soltar los motores creados para la tarea y liberar
                # RAM/VRAM (los de Api se conservan calizados entre tareas).
                classifier = None
                face_engine = None
                self._liberar_memoria()
        return self._lanzar("analizar_biblioteca", fn, "Preparando análisis de biblioteca…")

    def sugerencias_biblioteca(self, file_id) -> dict:
        """Similitudes de coseno no calibradas: sugerencias, no etiquetas asignadas."""
        fid = int(file_id)
        with self._cat() as cat:
            file = cat.get_file(fid)
            if file is None:
                return {"ok": False, "mensaje": "Archivo no encontrado."}
            has_state = cat.con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='library_analysis_state'").fetchone()
            state = cat.con.execute("SELECT mtime_ns,size FROM library_analysis_state WHERE file_id=? AND kind='tags'", (fid,)).fetchone() if has_state else None
            try:
                stat = Path(file['path']).stat()
                vigente = bool(state and stat.st_mtime_ns == state['mtime_ns'] and stat.st_size == state['size'])
            except OSError:
                vigente = False
            rows = cat.con.execute("""SELECT s.label, s.score,
                EXISTS (SELECT 1 FROM tags t JOIN file_tags ft ON ft.tag_id=t.id
                        WHERE ft.file_id=s.file_id AND t.name=s.label AND t.kind='manual') AS accepted
                FROM library_analysis_suggestions s WHERE s.file_id=? ORDER BY s.rank""", (fid,)).fetchall()
        return {"ok": True, "revisables": True, "vigentes": vigente,
                "sugerencias": [{"nombre": r["label"], "similitud": float(r["score"]),
                                 "aceptada": bool(r["accepted"])} for r in rows] if vigente else []}

    def progreso(self) -> dict:
        with self._lock:
            t = dict(self._tarea)
        t.pop("cancelar", None)
        return t

    def cancelar(self) -> dict:
        """Marca la tarea en curso como cancelada (ORG-3/GUI-3)."""
        with self._lock:
            if not self._tarea["activa"]:
                return {"ok": False, "mensaje": "No hay ninguna tarea en curso."}
            self._tarea["cancelar"] = True
        return {"ok": True, "mensaje": "Cancelando…"}

    def etiquetas_sugeridas(self) -> dict:
        """Taxonomía integrada para la clasificación automática (CLS-1/ETQ-1).

        Devuelve los nombres en ESPAÑOL por categoría (lo que ve y busca el
        usuario); el motor embebe sus equivalentes en inglés (mejor
        rendimiento de SigLIP 2) vía `MAP_EN_ES`.
        """
        return {"ok": True,
                "categorias": {k: [es for es, _en in v] for k, v in etiquetas_mod.TAXONOMIA.items()},
                "total": etiquetas_mod.TOTAL}

    def pintar_titulo(self, rgb=0, oscuro=True, _reintentando: bool = False) -> dict:
        """Tiñe la barra de título NATIVA (DWM) para que siga el tema de la app.

        La UI la llama al cambiar tema/modo con el color de la barra superior
        ya resuelto por CSS (COLORREF BGR: 0x00BBGGRR). En Windows 11 además
        fija el color del caption y del texto. Best-effort: si algo falla
        (build antigua), el motivo viaja en «mensaje» en vez de fallar en
        silencio. Si win.native.Handle aún no existe (la UI arrancó antes que
        la ventana), se programa un reintento diferido idempotente."""
        hwnd = self._hwnd()
        if not hwnd:
            if not _reintentando:
                self._diferir(lambda: bool(self.pintar_titulo(rgb, oscuro, True).get("ok")))
                _log.info("pintar_titulo: la ventana nativa aún no tiene Handle; "
                          "reintento diferido programado")
            return {"ok": False,
                    "mensaje": ("La ventana nativa aún no existe (la UI llamó antes "
                                "de crearla); se reintentará automáticamente.")}
        try:
            import ctypes
            dwm = ctypes.windll.dwmapi
            color = ctypes.c_int(int(rgb) & 0xFFFFFF)
            modo = ctypes.c_int(1 if oscuro else 0)
            texto = ctypes.c_int(0xFFFFFF if oscuro else 0x001E1A18)
            dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 20,
                                      ctypes.byref(modo), ctypes.sizeof(modo))    # modo oscuro inmersivo
            dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 34,
                                      ctypes.byref(color), ctypes.sizeof(color))  # color del borde (Win11)
            dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 35,
                                      ctypes.byref(color), ctypes.sizeof(color))  # color del caption (Win11)
            dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 36,
                                      ctypes.byref(texto), ctypes.sizeof(texto))  # color del texto (Win11)
            return {"ok": True}
        except Exception as exc:  # la UI no puede pintarlo: decir por qué, sin romper nada
            _log.warning("pintar_titulo falló: %s: %s", type(exc).__name__, exc)
            return {"ok": False, "mensaje": f"No se pudo tiñir la barra nativa: {type(exc).__name__}: {exc}"}

    # --- listado / facetas --------------------------------------------------------
    def _construir_filtros_listar(self, f: dict) -> tuple[list[str], list]:
        where: list = ["f.in_trash = ?"]
        args: list = [1 if f.get("papelera") else 0]
        q = str(f.get("q") or "").strip()
        if q:
            like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(f.path LIKE ? ESCAPE '\\' "
                         "OR EXISTS(SELECT 1 FROM file_tags ft2 JOIN tags t2 ON t2.id=ft2.tag_id "
                         "  WHERE ft2.file_id=f.id AND t2.name LIKE ? ESCAPE '\\') "
                         "OR EXISTS(SELECT 1 FROM face_links fl3 JOIN persons p3 ON p3.id=fl3.person_id "
                         "  WHERE fl3.file_id=f.id AND fl3.state!='rejected' AND p3.name LIKE ? ESCAPE '\\') "
                         "OR EXISTS(SELECT 1 FROM file_tematica_override o2 WHERE o2.file_id=f.id "
                         "  AND o2.tematica LIKE ? ESCAPE '\\') "
                         "OR EXISTS(SELECT 1 FROM analyses a2 WHERE a2.file_id=f.id "
                         "  AND (a2.category LIKE ? ESCAPE '\\' OR a2.top3 LIKE ? ESCAPE '\\')))")
            args += [like] * 6
        if f.get("categoria"):
            cat_val = str(f["categoria"])
            where.append(
                "(EXISTS(SELECT 1 FROM file_tematica_override o3 WHERE o3.file_id=f.id AND o3.tematica=?) "
                "OR (NOT EXISTS(SELECT 1 FROM file_tematica_override o4 WHERE o4.file_id=f.id) "
                "    AND EXISTS(SELECT 1 FROM analyses a3 WHERE a3.file_id=f.id AND a3.category=?)))"
            )
            args += [cat_val, cat_val]
        if f.get("etiqueta"):
            where.append("EXISTS(SELECT 1 FROM file_tags ft JOIN tags t ON t.id=ft.tag_id "
                         "WHERE ft.file_id=f.id AND t.name=?)")
            args.append(str(f["etiqueta"]))
        if f.get("album_id"):
            where.append("EXISTS(SELECT 1 FROM album_files af WHERE af.file_id=f.id AND af.album_id=?)")
            args.append(int(f["album_id"]))
        if f.get("persona_id"):
            where.append("EXISTS(SELECT 1 FROM face_links fl WHERE fl.file_id=f.id "
                         "AND fl.person_id=? AND fl.state!='rejected')")
            args.append(int(f["persona_id"]))
        if f.get("favorito"):
            where.append("f.favorite=1")
        if f.get("video"):
            where.append("f.is_video=1")
        if f.get("imagen"):
            where.append("f.is_video=0")
        return where, args

    def listar(self, filtros=None) -> dict:
        f = filtros or {}
        where, args = self._construir_filtros_listar(f)
        orden_clave = str(f.get("orden") or "recientes")
        orden = _ORDENES.get(orden_clave, _ORDENES["recientes"])
        if f.get("papelera"):
            orden = "f.trash_at DESC"
        limite = max(1, min(int(f.get("limite") or 240), 1000))
        offset = max(int(f.get("offset") or 0), 0)
        count_sql = f"SELECT COUNT(*) n FROM files f WHERE {' AND '.join(where)}"

        if orden_clave == "tematica" and not f.get("papelera"):
            # Fase 5.3: agrupa por temática efectiva (override > analyses.category)
            # y dentro de cada temática ordena fotos y vídeos juntos por similitud
            # visual (DINOv2 -> CLIP -> mtime DESC).
            sql_all = (
                f"SELECT f.*, a.category, {_TEMATICA_EXPR} AS tematica, "
                f"a.decision, a.reasons, a.top3, a.auto_tags, a.quality, a.n_faces, a.analyzed_at "
                f"FROM files f "
                f"LEFT JOIN analyses a ON a.file_id=f.id "
                f"LEFT JOIN file_tematica_override o ON o.file_id=f.id "
                f"WHERE {' AND '.join(where)} ORDER BY {orden}"
            )
            with self._cat() as cat:
                rows_all = cat.con.execute(sql_all, args).fetchall()
                total = len(rows_all)
                if total == 0:
                    return {"items": [], "total": 0}
                grupos: dict[str, list] = {}
                orden_claves: list[str] = []
                for r in rows_all:
                    clave = (r["tematica"] or "").strip()
                    if clave not in grupos:
                        grupos[clave] = []
                        orden_claves.append(clave)
                    grupos[clave].append(r)
                all_ids = [int(r["id"]) for r in rows_all]
                emb_dino = cat.embedding_lote(all_ids, "dino")
                emb_clip = cat.embedding_lote(all_ids, "clip")
                filas_ordenadas = []
                for clave in orden_claves:
                    gr = grupos[clave]
                    if len(gr) > 2:
                        by_id = {int(r["id"]): r for r in gr}
                        g_ids = [int(r["id"]) for r in gr]
                        embs = {fid: emb_dino[fid] for fid in g_ids if fid in emb_dino}
                        if len(embs) < 2:
                            embs = {fid: emb_clip[fid] for fid in g_ids if fid in emb_clip}
                        g_ord = order_by_similarity(g_ids, embs)
                        filas_ordenadas.extend(by_id[fid] for fid in g_ord)
                    else:
                        filas_ordenadas.extend(gr)
                pagina = filas_ordenadas[offset:offset + limite]
                items = [self._item(cat, r) for r in pagina]
                self._anotar_lote(cat, items)
            return {"items": items, "total": total}

        sql = (f"SELECT f.*, a.category, {_TEMATICA_EXPR} AS tematica, "
               f"a.decision, a.reasons, a.top3, a.auto_tags, "
               f"a.quality, a.n_faces, a.analyzed_at FROM files f "
               f"LEFT JOIN analyses a ON a.file_id=f.id "
               f"LEFT JOIN file_tematica_override o ON o.file_id=f.id "
               f"WHERE {' AND '.join(where)} ORDER BY {orden} LIMIT ? OFFSET ?")
        with self._cat() as cat:
            total = int(cat.con.execute(count_sql, args).fetchone()["n"])
            rows = cat.con.execute(sql, args + [limite, offset]).fetchall()
            items = [self._item(cat, r) for r in rows]
            self._anotar_lote(cat, items)
        return {"items": items, "total": total}

    def _item(self, cat: Catalog, r) -> dict:
        claves = r.keys()
        cat_ef = r["tematica"] if "tematica" in claves else (r["category"] if "category" in claves else None)
        return {
            "id": int(r["id"]), "nombre": Path(r["path"]).name, "ruta": r["path"],
            "mtime": r["mtime"], "trash_at": r["trash_at"], "added_at": r["added_at"],
            "video": bool(r["is_video"]), "favorito": bool(r["favorite"]),
            "ancho": r["width"], "alto": r["height"],
            "categoria": cat_ef,
            "tematica": cat_ef,
            "decision": r["decision"] if "decision" in claves else None,
            "reasons": _json_lista(r["reasons"]) if "reasons" in claves else [],
            "top3": _json_lista(r["top3"]) if "top3" in claves else [],
            "auto_tags": _json_lista(r["auto_tags"]) if "auto_tags" in claves else [],
            "n_caras": int(r["n_faces"] or 0) if "n_faces" in claves else 0,
            "etiquetas": [], "personas": [], "albums": [], "dup": None,
        }

    def _anotar_lote(self, cat: Catalog, items: list) -> None:
        if not items:
            return
        ids = [it["id"] for it in items]
        ph = ",".join("?" * len(ids))
        # Indexación única por id: antes cada fila de cada grupo volvía a
        # recorrer la página entera (O(filas × elementos)); con el índice la
        # asignación es O(1) por fila. El orden de las asociaciones (el que
        # devuelve SQL) y la respuesta entera quedan idénticos — cubierto
        # por tests/test_api_anotar_lote.py contra una copia del algoritmo
        # anterior. Los ids vienen de una consulta por clave primaria y son
        # únicos, así que el índice no pierde filas duplicadas.
        por_id = {it["id"]: it for it in items}
        for fila in cat.con.execute(
                f"SELECT ft.file_id, t.id, t.name, t.kind FROM file_tags ft "
                f"JOIN tags t ON t.id=ft.tag_id WHERE ft.file_id IN ({ph})", ids):
            it = por_id.get(fila["file_id"])
            if it is not None:
                it["etiquetas"].append({"id": fila["id"], "nombre": fila["name"], "tipo": fila["kind"]})
        for fila in cat.con.execute(
                f"SELECT fl.file_id, p.id AS pid, p.name AS pname FROM face_links fl "
                f"LEFT JOIN persons p ON p.id=fl.person_id "
                f"WHERE fl.file_id IN ({ph}) AND fl.state!='rejected'", ids):
            it = por_id.get(fila["file_id"])
            if it is not None and fila["pid"] is not None:
                it["personas"].append({"id": fila["pid"], "nombre": fila["pname"] or f"Persona {fila['pid']}"})
        for fila in cat.con.execute(
                f"SELECT af.file_id, af.album_id, a.name FROM album_files af "
                f"JOIN albums a ON a.id=af.album_id WHERE af.file_id IN ({ph})", ids):
            it = por_id.get(fila["file_id"])
            if it is not None:
                it["albums"].append({"id": fila["album_id"], "nombre": fila["name"]})
        dups = self._dups_estado()
        if dups:
            mapa = {m["file_id"]: g for g in dups["grupos"] for m in g["miembros"] if m.get("file_id")}
            for it in items:
                g = mapa.get(it["id"])
                if g is not None:
                    it["dup"] = {"grupo": g["grupo"],
                                 "mejor": any(m.get("file_id") == it["id"] and m.get("mejor")
                                              for m in g["miembros"])}

    def facetas(self) -> dict:
        out = {"categorias": [], "etiquetas": [], "personas": []}
        with self._cat() as cat:
            for r in cat.con.execute(
                    f"SELECT {_TEMATICA_EXPR} AS c, COUNT(*) n "
                    "FROM files f "
                    "LEFT JOIN analyses a ON a.file_id=f.id "
                    "LEFT JOIN file_tematica_override o ON o.file_id=f.id "
                    f"WHERE f.in_trash=0 AND ({_TEMATICA_EXPR}) IS NOT NULL "
                    f"AND TRIM({_TEMATICA_EXPR}) != '' "
                    "GROUP BY c ORDER BY n DESC, c COLLATE NOCASE LIMIT 12"):
                out["categorias"].append({"nombre": r["c"], "n": int(r["n"])})
            for r in cat.con.execute(
                    "SELECT t.id, t.name, t.kind, COUNT(f.id) n FROM tags t "
                    "LEFT JOIN file_tags ft ON ft.tag_id=t.id "
                    "LEFT JOIN files f ON f.id=ft.file_id AND f.in_trash=0 "
                    "GROUP BY t.id ORDER BY n DESC, t.name COLLATE NOCASE LIMIT 12"):
                out["etiquetas"].append({"id": int(r["id"]), "nombre": r["name"],
                                         "tipo": r["kind"], "n": int(r["n"])})
            out["personas"] = self.personas_lista()
        return out

    # --- detalle / miniaturas ------------------------------------------------------
    def detalle(self, file_id: int) -> dict:
        fid = int(file_id)
        with self._cat() as cat:
            def _q():
                return cat.con.execute(
                    f"SELECT f.*, a.category, {_TEMATICA_EXPR} AS tematica, "
                    "a.decision, a.reasons, a.top3, a.auto_tags, "
                    "a.quality, a.n_faces, a.analyzed_at FROM files f "
                    "LEFT JOIN analyses a ON a.file_id=f.id "
                    "LEFT JOIN file_tematica_override o ON o.file_id=f.id "
                    "WHERE f.id=?", (fid,)).fetchone()
            r = _q()
            if r is None:
                return {"ok": False, "mensaje": "Ese archivo ya no está en el catálogo."}
            if r["is_video"] and r["width"] is None:
                # vídeos indexados antes de guardar dimensiones: backfill perezoso
                # (antes salía «Dimensiones: —» en el panel del visor).
                # _video_dims devuelve (ancho, alto, duración): la duración se
                # completa SOLO si aún no hay (COALESCE), nunca pisa un valor real.
                w2, h2, dur2 = _video_dims(Path(r["path"]))
                if w2:
                    cat.con.execute(
                        "UPDATE files SET width=?, height=?, duration=COALESCE(duration, ?) "
                        "WHERE id=?", (w2, h2, dur2, fid))
                    cat.con.commit()
                    r = _q()
            item = self._item(cat, r)
            self._anotar_lote(cat, [item])
            links = cat.links_for_file(fid)
            tiene_estado = cat.con.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='library_analysis_state'"
            ).fetchone()
            estado = cat.con.execute(
                "SELECT mtime_ns, size FROM library_analysis_state WHERE file_id=? AND kind='faces'",
                (fid,)).fetchone() if tiene_estado else None
            try:
                stat = Path(r["path"]).stat()
                tamano = stat.st_size
            except OSError:
                stat = None
                tamano = None
            # Sin huella de origen no se puede atribuir una caja al original.
            if stat is None:
                vigente, motivo = False, "archivo_no_disponible"
            elif estado is None:
                vigente, motivo = None, "sin_huella_origen" if links else "sin_analizar"
            elif (stat.st_mtime_ns, stat.st_size) != (estado["mtime_ns"], estado["size"]):
                vigente, motivo = False, "archivo_modificado"
            else:
                vigente, motivo = True, None
            rostros_estado = {"vigentes": vigente,
                              "requiere_revision": bool(links) and vigente is not True,
                              "motivo": motivo}
            caras = []
            for l in links if vigente is True else []:
                nombre_persona = None
                if l["person_id"] is not None:
                    fila = cat.con.execute("SELECT name FROM persons WHERE id=?",
                                           (l["person_id"],)).fetchone()
                    nombre_persona = (fila["name"] if fila and fila["name"]
                                      else f"Persona {l['person_id']}")
                caras.append({"link_id": int(l["id"]), "bbox": json.loads(l["bbox"]),
                              "state": l["state"], "persona_id": l["person_id"],
                              "persona": nombre_persona,
                              # time_ms >= 0: detección de vídeo (el visor usa el
                              # tiempo para saltar al fotograma del rostro).
                              "time_ms": int(l["time_ms"]) if "time_ms" in l.keys() else -1})
            if r["is_video"]:
                # Fase 4.1: póster SOLO de la caché de miniaturas. Generarlo
                # para un vídeo extrae un fotograma con cv2 y bloquea el
                # detalle; sin entrada cacheada, el <video preload="metadata">
                # pinta su primer fotograma por su cuenta.
                grande = thumbs.data_uri_cache(r["path"], fid, r["mtime"], 1280,
                                               self._dir_thumbs(), es_video=True)
            else:
                grande = thumbs.data_uri(r["path"], fid, r["mtime"], 1280,
                                         self._dir_thumbs(), es_video=False)
            similar = self._similares(cat, fid)
            quality = json.loads(r["quality"]) if r["quality"] else {}
        # Fase 4.1: el visor decide la fuente con video_src() (extensión +
        # códec) y el flujo HLS progresivo (Fase 4); puede_reproducir() ya no
        # se llama aquí: sondeaba el códec y bloqueaba la apertura del detalle.
        video_src = None
        reproducible = None

        return {"ok": True, "item": item, "grande": grande, "caras": caras,
                "similar": similar, "tamano_bytes": tamano, "quality": quality,
                "video_src": video_src, "reproducible": reproducible,
                "rostros_estado": rostros_estado}


def _folder_dialog_type():
    import webview
    return getattr(getattr(webview, "FileDialog", None), "FOLDER",
                   getattr(webview, "FOLDER_DIALOG", 20))


def _open_dialog_type():
    import webview
    return getattr(getattr(webview, "FileDialog", None), "OPEN",
                   getattr(webview, "OPEN_DIALOG", 10))
