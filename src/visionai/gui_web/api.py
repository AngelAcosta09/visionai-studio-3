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
import threading
import time
from pathlib import Path

import numpy as np

from .. import config
from .. import labels as etiquetas_mod
from ..core.catalog import Catalog
from ..core.report import build as build_informe
from ..gallery import FaceGallery
from . import thumbs
from . import chrome
from . import video_cache
from .media_server import MediaServer

_log = logging.getLogger("visionai.gui_web")

MANIFESTO_NOMBRE = "ultimo_manifest.json"
TEMAS_WEB = {"aurora": "Aurora", "vaporwave": "Vaporwave",
             "neu": "Neumorphism", "hneu": "Horror Neo"}
TEMAS_WEB_INV = {v: k for k, v in TEMAS_WEB.items()}
_ORDENES = {
    "recientes": "f.mtime DESC",
    "antiguas": "f.mtime ASC",
    "nombre": "f.path COLLATE NOCASE ASC",
    "anadidos": "f.added_at DESC",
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


class Api:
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
                datos["temas"] = q("SELECT COUNT(*) n FROM temas").fetchone()["n"]
                datos["etiquetas"] = q("SELECT COUNT(*) n FROM tags").fetchone()["n"]
                datos["personas"] = q("SELECT COUNT(*) n FROM persons").fetchone()["n"]
        except sqlite3.Error:
            datos.update(fotos=0, videos=0, papelera=0, favoritos=0,
                         albumes=0, temas=0, etiquetas=0, personas=0)
        dups = self._dups_estado()
        datos["duplicados"] = len(dups["grupos"]) if dups else 0
        datos["bytes_total"] = self._bytes_total()
        # Fase 3.2: URL base de miniaturas para la galería (servidor local;
        # "" si no está disponible y la UI usa el flujo por lotes)
        datos["thumbs_base"] = self.thumbs_base()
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
        return {"siglip2": _hay(config.SIGLIP2_ARCH), "buffalo": _hay(config.BUFFALO_L)}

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
        """Hilos de indexado: I/O + decode + inferencia. Con GPU el cuello es
        el disco/CPU, así que unos pocos hilos bastan (24 lógicos -> 6)."""
        return max(2, min(6, (os.cpu_count() or 4) // 4))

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
            texto = ctypes.c_int(0xFFFFFF if oscuro else 0x001010)
            dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 20,
                                      ctypes.byref(modo), ctypes.sizeof(modo))   # modo oscuro inmersivo
            dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 35,
                                      ctypes.byref(color), ctypes.sizeof(color))  # color del caption (Win11)
            dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 36,
                                      ctypes.byref(texto), ctypes.sizeof(texto))  # color del texto (Win11)
            return {"ok": True}
        except Exception as exc:  # la UI no puede pintarlo: decir por qué, sin romper nada
            _log.warning("pintar_titulo falló: %s: %s", type(exc).__name__, exc)
            return {"ok": False, "mensaje": f"No se pudo tiñir la barra nativa: {type(exc).__name__}: {exc}"}

    # --- listado / facetas --------------------------------------------------------
    def listar(self, filtros=None) -> dict:
        f = filtros or {}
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
                         "OR EXISTS(SELECT 1 FROM analyses a2 WHERE a2.file_id=f.id "
                         "  AND (a2.category LIKE ? ESCAPE '\\' OR a2.top3 LIKE ? ESCAPE '\\')))")
            args += [like] * 5
        if f.get("categoria"):
            where.append("EXISTS(SELECT 1 FROM analyses a WHERE a.file_id=f.id AND a.category=?)")
            args.append(str(f["categoria"]))
        if f.get("etiqueta"):
            where.append("EXISTS(SELECT 1 FROM file_tags ft JOIN tags t ON t.id=ft.tag_id "
                         "WHERE ft.file_id=f.id AND t.name=?)")
            args.append(str(f["etiqueta"]))
        if f.get("album_id"):
            where.append("EXISTS(SELECT 1 FROM album_files af WHERE af.file_id=f.id AND af.album_id=?)")
            args.append(int(f["album_id"]))
        if f.get("tema_id"):
            where.append("EXISTS(SELECT 1 FROM tema_files tf WHERE tf.file_id=f.id AND tf.tema_id=?)")
            args.append(int(f["tema_id"]))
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
        orden = _ORDENES.get(str(f.get("orden")), _ORDENES["recientes"])
        if f.get("papelera"):
            orden = "f.trash_at DESC"
        limite = max(1, min(int(f.get("limite") or 240), 1000))
        offset = max(int(f.get("offset") or 0), 0)
        sql = (f"SELECT f.*, a.category, a.decision, a.reasons, a.top3, a.auto_tags, "
               f"a.quality, a.n_faces, a.analyzed_at FROM files f "
               f"LEFT JOIN analyses a ON a.file_id=f.id "
               f"WHERE {' AND '.join(where)} ORDER BY {orden} LIMIT ? OFFSET ?")
        count_sql = (f"SELECT COUNT(*) n FROM files f WHERE {' AND '.join(where)}")
        with self._cat() as cat:
            total = int(cat.con.execute(count_sql, args).fetchone()["n"])
            rows = cat.con.execute(sql, args + [limite, offset]).fetchall()
            items = [self._item(cat, r) for r in rows]
            self._anotar_lote(cat, items)
        return {"items": items, "total": total}

    def _item(self, cat: Catalog, r) -> dict:
        return {
            "id": int(r["id"]), "nombre": Path(r["path"]).name, "ruta": r["path"],
            "mtime": r["mtime"], "trash_at": r["trash_at"], "added_at": r["added_at"],
            "video": bool(r["is_video"]), "favorito": bool(r["favorite"]),
            "ancho": r["width"], "alto": r["height"],
            "categoria": r["category"] if "category" in r.keys() else None,
            "decision": r["decision"] if "decision" in r.keys() else None,
            "reasons": _json_lista(r["reasons"]) if "reasons" in r.keys() else [],
            "top3": _json_lista(r["top3"]) if "top3" in r.keys() else [],
            "auto_tags": _json_lista(r["auto_tags"]) if "auto_tags" in r.keys() else [],
            "n_caras": int(r["n_faces"] or 0) if "n_faces" in r.keys() else 0,
            "etiquetas": [], "personas": [], "albums": [], "temas": [], "dup": None,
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
        for fila in cat.con.execute(
                f"SELECT tf.file_id, tf.tema_id, t.name FROM tema_files tf "
                f"JOIN temas t ON t.id=tf.tema_id WHERE tf.file_id IN ({ph})", ids):
            it = por_id.get(fila["file_id"])
            if it is not None:
                it["temas"].append({"id": fila["tema_id"], "nombre": fila["name"]})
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
                    "SELECT a.category c, COUNT(*) n FROM analyses a JOIN files f ON f.id=a.file_id "
                    "WHERE f.in_trash=0 AND a.category IS NOT NULL "
                    "GROUP BY a.category ORDER BY n DESC, c COLLATE NOCASE LIMIT 12"):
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
                    "SELECT f.*, a.category, a.decision, a.reasons, a.top3, a.auto_tags, "
                    "a.quality, a.n_faces, a.analyzed_at FROM files f "
                    "LEFT JOIN analyses a ON a.file_id=f.id WHERE f.id=?", (fid,)).fetchone()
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

    # --- reproductor de vídeo y miniaturas (servidor loopback) -----------------
    def _servidor_media(self):
        """Servidor local (127.0.0.1) de medios/miniaturas; se arranca al usarse."""
        with self._media_lock:
            if self._media is None:
                # se pasa la RUTA (no una conexión): el servidor abre la suya
                # por petición (sqlite3 no comparte conexiones entre hilos)
                self._media = MediaServer(self.ruta_catalogo,
                                          cache_dir=self._vcache.dir,
                                          thumbs_dir=self._dir_thumbs())
                self._media.start()
            return self._media

    def _url_media(self, fid: int, cache: bool = False):
        """URL loopback del archivo (o de su transcodificación); arranca el servidor."""
        url_base = self._servidor_media().url_base
        if not url_base:
            return None
        return url_base + (f"{int(fid)}/c" if cache else str(int(fid)))

    def thumbs_base(self) -> str:
        """Prefijo de miniaturas (Fase 3.2): la UI añade `<id>?tam=N`.

        Devuelve "" si el servidor no puede arrancar: la galería cae al
        flujo por lotes de api("miniaturas", ...).
        """
        try:
            return self._servidor_media().url_thumbs or ""
        except Exception:
            return ""

    def video_src(self, file_id: int, forzar_cache: bool = False) -> dict:
        """URL del archivo para el <video> del visor (servidor loopback 127.0.0.1).

        Orden de decisión (la extensión NO garantiza nada; manda el códec
        real de ffprobe y, cuando hay duda, el propio navegador):
        1. códec nativo seguro (h264/vp9/…) en contenedor web → original;
        2. transcodificación vigente en el caché → /c (camino conocido);
        3. intento nativo (modo «probar_nativo»): contenedor web + audio
           apto + códec con decodificador posible según la máquina (p. ej.
           HEVC) o sin veredicto de sonda → se sirve el ORIGINAL; el
           navegador vota con sus eventos y, si falla decodificando (error
           3/4), el visor llama a video_preparar y re-pide aquí con
           forzar_cache (transcodificado). Funciona SIN ffmpeg: si el
           navegador falla y no hay conversión posible, el error es honesto;
        4. resto (códec seguro-imposible, contenedor no web) → señal de
           transcodificar (video_preparar) o error visible sin ffmpeg.

        `forzar_cache` se salta el veredicto de ffprobe Y el intento
        nativo: lo usa el visor cuando el navegador YA falló decodificando
        el original (p. ej. h264 de 10 bits que ffprobe cree nativo pero
        WebView2 no decodifica) — entonces solo interesa la versión
        transcodificada, no el original otra vez (ni bucles).
        """
        fid = int(file_id)
        with self._cat() as cat:
            row = cat.get_file(fid)
        if row is None or not row["is_video"] or row["in_trash"]:
            return {"ok": False, "mensaje": "Ese archivo ya no está en el catálogo."}
        ruta = Path(row["path"])
        if not ruta.is_file():
            return {"ok": False, "mensaje": "El archivo ya no existe en disco."}
        st = ruta.stat()
        info = None if forzar_cache else self._vcache.sondar(ruta)
        ext = ruta.suffix.lower()
        if info and self._vcache.es_nativo_web(info) and ext in video_cache.CONTENEDOR_WEB:
            src = self._url_media(fid)
            if src:
                return {"ok": True, "src": src, "modo": "nativo", "reproducible": True}
            return {"ok": False, "mensaje": "No se pudo iniciar el servidor de medios."}
        if self._vcache.existente(fid, st.st_mtime, st.st_size, ruta=ruta):
            src = self._url_media(fid, cache=True)
            if src:
                return {"ok": True, "src": src, "modo": "transcodificado",
                        "reproducible": True}
            return {"ok": False, "mensaje": "No se pudo iniciar el servidor de medios."}
        if not forzar_cache and self._vcache.intentable_nativo(info, ext):
            # HEVC (u otro códec con decodificador posible según la máquina)
            # en contenedor web: se intenta el ORIGINAL primero. En este
            # equipo WebView2 lo decodifica nativamente y la conversión
            # completa (~12 s hasta el primer fotograma) era innecesaria;
            # en otra máquina puede fallar y el respaldo transcodifica.
            src = self._url_media(fid)
            if src:
                return {"ok": True, "src": src, "modo": "probar_nativo",
                        "reproducible": True}
            return {"ok": False, "mensaje": "No se pudo iniciar el servidor de medios."}
        if not self._vcache.ffmpeg:
            return {"ok": False, "reproducible": False,
                    "mensaje": ("El navegador no decodifica este vídeo y no se "
                                "encontró ffmpeg para convertirlo. Ábrelo con "
                                "«Abrir archivo» o instala ffmpeg.")}
        return {"ok": False, "transcodificar": True, "reproducible": False,
                "mensaje": ("Este vídeo usa un códec que el navegador no "
                            "decodifica; se convertirá a MP4 automáticamente.")}

    def video_preparar(self, file_id: int) -> dict:
        """Arranca (o consulta) la transcodificación a H.264/AAC del vídeo.

        Deduplicada: un solo proceso ffmpeg por (archivo, versión); las
        llamadas repetidas solo leen el estado (video_estado_transcod).
        """
        fid = int(file_id)
        with self._cat() as cat:
            row = cat.get_file(fid)
        if row is None or not row["is_video"] or row["in_trash"]:
            return {"ok": False, "mensaje": "Ese archivo ya no está en el catálogo."}
        ruta = Path(row["path"])
        if not ruta.is_file():
            return {"ok": False, "mensaje": "El archivo ya no existe en disco."}
        st = ruta.stat()
        return {"ok": True, **self._vcache.iniciar(fid, ruta, st.st_mtime, st.st_size)}

    def video_estado_transcod(self, file_id: int) -> dict:
        """Progreso de la transcodificación para el visor (polling del <video>)."""
        return {"ok": True, **self._vcache.estado(int(file_id))}

    def video_hls_preparar(self, file_id: int) -> dict:
        """Arranca (o reutiliza) el flujo HLS progresivo del vídeo (Fase 4.3).

        ffmpeg segmenta y publica index.m3u8 conforme codifica: el visor
        puede empezar a reproducir con el primer segmento (~1-3 s) en vez
        de esperar la transcodificación completa. Un proceso por
        (archivo, versión); las llamadas repetidas solo leen el estado.
        """
        fid = int(file_id)
        with self._cat() as cat:
            row = cat.get_file(fid)
        if row is None or not row["is_video"] or row["in_trash"]:
            return {"ok": False, "mensaje": "Ese archivo ya no está en el catálogo."}
        ruta = Path(row["path"])
        if not ruta.is_file():
            return {"ok": False, "mensaje": "El archivo ya no existe en disco."}
        st = ruta.stat()
        return {"ok": True, **self._vcache.iniciar_hls(fid, ruta, st.st_mtime, st.st_size)}

    def video_hls_estado(self, file_id: int) -> dict:
        """Estado del flujo HLS (trabajando/streaming/listo) para el visor."""
        return {"ok": True, **self._vcache.estado_hls(int(file_id))}

    def video_hls_url(self, file_id: int) -> dict:
        """URL del playlist HLS para el visor (arranca el servidor si hace falta)."""
        fid = int(file_id)
        url_base = self._servidor_media().url_base
        if not url_base:
            return {"ok": False, "mensaje": "No se pudo iniciar el servidor de medios."}
        return {"ok": True, "src": f"{url_base}{fid}/hls/index.m3u8"}

    def video_cancelar(self, file_id: int) -> dict:
        """Cancela el trabajo de vídeo en curso (MP4 o HLS) de `fid` (Fase 4.4).

        Lo usa el visor al cerrar o navegar a otro vídeo: se marca el
        trabajo y se mata el proceso ffmpeg; el directorio/parcial se limpia.
        """
        fid = int(file_id)
        return {"ok": True, "cancelado": self._vcache.cancelar(fid)}

    def video_tamano_cache(self) -> dict:
        """Bytes del caché de vídeos (transcodificados + HLS) para Ajustes."""
        return {"ok": True, "bytes": self._vcache.tamaño_total()}

    def video_limpiar_cache(self) -> dict:
        """Borra el caché de vídeos (MP4 transcodificados + HLS); los originales no se tocan."""
        liberados, borrados = self._vcache.limpiar()
        return {"ok": True, "liberado_bytes": liberados, "borrados": borrados}

    def cerrar(self) -> dict:
        """Solicita cancelar tareas y apaga servidor y pool de miniaturas.

        La cancelación es cooperativa; no espera inferencia en el hilo de ventana.
        """
        with self._lock:
            if self._tarea["activa"]:
                self._tarea["cancelar"] = True
        with self._media_lock:
            if self._media is not None:
                self._media.stop()
                self._media = None
        with self._thumbs_ex_lock:
            ex, self._thumbs_ex = self._thumbs_ex, None
        if ex is not None:
            # cancel_futures: los lotes de miniaturas en cola no retienen el
            # cierre; wait=False para no bloquear el evento de ventana.
            ex.shutdown(wait=False, cancel_futures=True)
        return {"ok": True}

    # --- chrome de ventana (barra de título integrada, mockup 5) -----------------
    def _hwnd(self) -> int:
        """Handle nativo de la ventana (0 si aún no hay ventana inyectada)."""
        win = getattr(self, "_window", None)
        if win is None:
            return 0
        try:
            handle = getattr(getattr(win, "native", None), "Handle", None)
            if handle is None:
                return 0
            # Python.NET expone System.IntPtr, no convertible con int(ptr).
            return handle.ToInt64() if hasattr(handle, "ToInt64") else int(handle)
        except Exception:
            _log.exception("No se pudo consultar el identificador de ventana")
            return 0

    def ventana_redimensionar(self, borde, ancho, alto) -> dict:
        """Mantiene fijo el lado opuesto y respeta el mínimo de la ventana."""
        from webview.window import FixPoint
        win = self._window
        hwnd = self._hwnd()
        if win is None or not hwnd or borde not in ("n", "s", "e", "w", "nw", "ne", "sw", "se"):
            return {"ok": False, "mensaje": "Ventana o borde no disponible."}
        if chrome.maximizada(hwnd):
            return {"ok": True}
        fijo = FixPoint.EAST if "w" in borde else FixPoint.WEST
        fijo |= FixPoint.SOUTH if "n" in borde else FixPoint.NORTH
        mw, mh = win.min_size
        win.resize(max(mw, int(ancho)), max(mh, int(alto)), fijo)
        return {"ok": True}

    def ventana_minimizar(self) -> dict:
        win = getattr(self, "_window", None)
        if win is None:
            return {"ok": False, "mensaje": "Sin ventana."}
        try:
            win.minimize()
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "mensaje": f"No se pudo minimizar: {exc}"}

    def ventana_alternar_maximizar(self) -> dict:
        """Maximiza/restaura: doble clic en la barra de título o botón □."""
        win = getattr(self, "_window", None)
        if win is None:
            return {"ok": False, "mensaje": "Sin ventana."}
        try:
            # WinForms: Form.WindowState 2 = Maximized (win.state es un dict de
            # estado JS, no el estado de la ventana).
            form = getattr(win, "native", None)
            maximizado = form is not None and int(getattr(form, "WindowState", 0)) == 2
            if maximizado:
                win.restore()
            else:
                win.maximize()
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "mensaje": f"No se pudo maximizar: {exc}"}

    def ventana_cerrar(self) -> dict:
        """Cierra la ventana con su pipeline normal (eventos.closed -> cerrar()).
        PostMessage desde el hilo de la UI evita llamar a la API COM fuera de hilo."""
        hwnd = self._hwnd()
        if not hwnd:
            return {"ok": False, "mensaje": "Sin ventana nativa."}
        # Dar tiempo al puente para responder antes de liberar WebView2.
        def cerrar_despues():
            if self._hwnd() == hwnd and not chrome.enviar_wm_close(hwnd):
                _log.error("Windows rechazó WM_CLOSE")
        threading.Timer(0.12, cerrar_despues).start()
        return {"ok": True}

    def _matriz_clip(self, cat: Catalog):
        """Matriz CLIP (ids × dim, float16) del catálogo activo, cacheada.

        La clave incluye conteos de la BD (archivos vivos + embeddings), así
        que se invalida sola al indexar, papelar o restaurar; `indexar` además
        limpia la caché explícitamente. Sin caché, abrir el detalle de un
        archivo releía TODOS los embeddings del catálogo con numpy en Python
        puro (lento a partir de miles de fotos).
        """
        n_act = cat.con.execute("SELECT COUNT(*) n FROM files WHERE in_trash=0").fetchone()["n"]
        st = cat.con.execute(
            "SELECT COUNT(*) n, COALESCE(MAX(file_id),0) mx FROM embeddings WHERE kind='clip'"
        ).fetchone()
        clave = (self._gen_emb, n_act, st["n"], st["mx"])
        caché = self._sim_cache
        if caché is not None and caché[0] == clave:
            return caché[1], caché[2]
        filas = cat.con.execute(
            "SELECT e.file_id, e.blob FROM embeddings e JOIN files f ON f.id=e.file_id "
            "WHERE e.kind='clip' AND f.in_trash=0").fetchall()
        pares = [(int(f_["file_id"]), np.frombuffer(f_["blob"], dtype=np.float32))
                 for f_ in filas]
        if pares:
            dim = pares[0][1].shape[0]
            pares = [(i, m) for i, m in pares if m.shape == (dim,)]
            ids = np.array([i for i, _ in pares], dtype=np.int64)
            mat = np.vstack([m for _, m in pares]).astype(np.float16) if pares \
                else np.zeros((0, dim), np.float16)
        else:
            ids = np.zeros(0, np.int64)
            mat = np.zeros((0, 0), np.float16)
        self._sim_cache = (clave, ids, mat)
        return ids, mat

    def _similares(self, cat: Catalog, fid: int, k: int = 6) -> list:
        emb = cat.get_embedding(fid, "clip")
        if emb is None:
            return []
        ids, mat = self._matriz_clip(cat)
        if len(ids) == 0 or mat.shape[1] != emb.shape[0]:
            return []
        m = ids != fid
        ids2, mat2 = ids[m], mat[m]
        if len(ids2) == 0:
            return []
        puntuados = mat2 @ emb.astype(np.float16)
        k = min(k, len(puntuados))
        top = np.argpartition(puntuados, -k)[-k:]
        top = top[np.argsort(puntuados[top])[::-1]]
        out = []
        for j in top:
            row = cat.get_file(int(ids2[j]))
            if row is not None:
                out.append({"id": int(ids2[j]), "nombre": Path(row["path"]).name})
        return out

    def miniaturas(self, ids, tam=320) -> dict:
        out: dict = {}
        ids = [int(i) for i in (ids or [])][:200]
        if not ids:
            return out
        ph = ",".join("?" * len(ids))
        with self._cat() as cat:
            filas = {int(r["id"]): r for r in cat.con.execute(
                f"SELECT * FROM files WHERE id IN ({ph})", ids)}

        def _una(i):
            r = filas.get(i)
            if r is None:
                return str(i), None
            return str(i), thumbs.data_uri(r["path"], i, r["mtime"], int(tam),
                                           self._dir_thumbs(), es_video=bool(r["is_video"]))

        # generación paralela: PIL/cv2 sueltan el GIL decodificando; con 200
        # ids por lote y fotos de cámara (~100 ms cada una) se nota mucho.
        # Executor acotado a nivel de instancia (se cierra en cerrar()): antes
        # se creaba y destruía uno por lote, pagando el arranque de hilos en
        # cada scroll.
        if len(ids) > 2:
            pares = list(self._executor_thumbs().map(_una, ids))
        else:
            pares = [_una(i) for i in ids]
        return dict(pares)

    def _executor_thumbs(self):
        """Executor de miniaturas (creado perezosamente; cerrarlo en cerrar())."""
        from concurrent.futures import ThreadPoolExecutor
        with self._thumbs_ex_lock:
            if self._thumbs_ex is None:
                self._thumbs_ex = ThreadPoolExecutor(max_workers=8,
                                                     thread_name_prefix="thumbs")
            return self._thumbs_ex

    # --- acciones sobre archivos ----------------------------------------------------
    def favorito(self, ids, valor) -> dict:
        n = 0
        with self._cat() as cat:
            for fid in ids:
                cat.set_favorite(int(fid), bool(valor))
                n += 1
        return {"ok": True, "n": n}

    def papelera(self, ids) -> dict:
        n = 0
        with self._cat() as cat:
            for fid in ids:
                cat.trash_file(int(fid))
                n += 1
        self._dups = None  # los grupos de duplicados pueden quedar obsoletos
        return {"ok": True, "n": n, "mensaje": f"{n} archivo(s) en la papelera (recuperables 30 días)."}

    def restaurar(self, ids) -> dict:
        n = 0
        with self._cat() as cat:
            for fid in ids:
                cat.restore_file(int(fid))
                n += 1
        self._dups = None
        return {"ok": True, "n": n}

    def vaciar_papelera(self) -> dict:
        with self._cat() as cat:
            ids = cat.purge_trashed()
        self._bytes_cache = None
        self._bytes_extra = {}  # rutas purgadas o re-indexadas después
        self._dups = None
        self._sim_cache = None
        # purge_trashed retira también las excepciones dup_keeps de los ids
        # purgados: las cachés en memoria quedarían obsoletas y sus hashes
        # seguirían excluyendo archivos idénticos re-indexados después.
        self._keeps = None
        self._keeps_hashes = None
        return {"ok": True, "n": len(ids),
                "mensaje": f"{len(ids)} archivo(s) retirados del catálogo. Los originales en disco no se tocaron."}

    def papelera_borrar(self, ids=None) -> dict:
        """Borrado PERMANENTE del disco (autorización explícita del usuario,
        dic 2026; DEC-5 queda sustituido solo para este flujo). Borra el
        original y retira la fila del catálogo. Alcance: los ids dados o, si
        ids es None, TODOS los que sigan en la papelera. Solo actúa sobre
        archivos con in_trash = 1 (se revalida dentro de la transacción de
        escritura): los que no lo estén se reportan sin tocarse. Si el
        original no se puede borrar (bloqueo, permisos), la fila NO se retira:
        el archivo permanece en la papelera y el fallo se reporta (parcial).
        Un original ya desaparecido del disco cuenta como borrado.
        Irreversible: la confirmación la exige la capa GUI."""
        ids = None if ids is None else [int(i) for i in ids]
        borrados: list[int] = []
        fallidos: list[dict] = []
        with self._cat() as cat:
            if ids is None:
                ids = [r["id"] for r in cat.list_trash()]
            for fid in ids:
                fila = cat.con.execute(
                    "SELECT id, path, in_trash FROM files WHERE id = ?", (fid,)).fetchone()
                if fila is None:
                    fallidos.append({"id": fid, "ruta": "", "motivo": "no_existe"})
                    continue
                if not fila["in_trash"]:
                    fallidos.append({"id": fid, "ruta": fila["path"],
                                     "motivo": "no_en_papelera"})
                    continue
                try:
                    os.remove(fila["path"])
                except FileNotFoundError:
                    pass  # ya desaparecido del disco: el borrado se cumple
                except OSError as e:
                    fallidos.append({"id": fid, "ruta": fila["path"], "motivo": str(e)})
                    continue
                cat.purge_file(fid)
                borrados.append(fid)
        if borrados:
            self._bytes_cache = None
            self._bytes_extra = {}   # rutas purgadas o re-indexadas después
            self._dups = None
            self._sim_cache = None
            self._keeps = None
            self._keeps_hashes = None
        if fallidos:
            msg = (f"{len(borrados)} archivo(s) borrado(s) permanentemente del disco; "
                   f"{len(fallidos)} con fallo (se conservan en la papelera).")
        else:
            msg = f"{len(borrados)} archivo(s) borrado(s) permanentemente del disco."
        return {"ok": True, "borrados": borrados, "fallidos": fallidos, "mensaje": msg}

    def deshacer(self) -> dict:
        with self._cat() as cat:
            # Se valida el tipo ANTES de consumir: un tipo no reconocido no debe
            # borrar la corrección (antes undo_last() la eliminaba primero).
            row = cat.con.execute("SELECT kind FROM corrections ORDER BY id DESC LIMIT 1").fetchone()
            if row is None:
                return {"ok": False, "mensaje": "No hay correcciones que deshacer."}
            kind = row["kind"]
            if kind not in ("face_assign", "face_reject", "tag_batch", "person_merge"):
                return {"ok": False, "mensaje": f"Corrección no reconocida ({kind})."}
            corr = cat.undo_last(kind)  # consume exactamente la última validada
            payload = corr.get("payload") or {}
            cambios = payload.get("cambios", [])
            if kind in ("face_assign", "face_reject"):
                for c in cambios:
                    cat.set_link_person(c["link_id"], c["prev_person_id"], c["prev_state"])
                msg = "Corrección facial deshecha."
            elif kind == "tag_batch":
                for c in cambios:
                    if c.get("prev"):
                        cat.tag_file(c["file_id"], c["tag_id"])
                    else:
                        cat.untag_file(c["file_id"], c["tag_id"])
                msg = f"Cambio de etiquetas «{payload.get('etiqueta', '')}» deshecho."
            else:  # person_merge: recrear los orígenes (mismo id) antes de devolverles sus enlaces
                origenes = payload.get("origenes")
                if not origenes:  # corrección anterior al fusionado por lotes: un solo origen
                    origenes = [{"id": payload.get("origen_id"), "nombre": payload.get("origen_nombre")}]
                for o in origenes:
                    if o.get("id") is None:
                        continue
                    cat.con.execute("INSERT OR IGNORE INTO persons(id, name, created_at) VALUES(?,?,?)",
                                    (o["id"], o.get("nombre"), time.time()))
                cat.con.execute("UPDATE persons SET name=? WHERE id=?",
                                (payload.get("destino_nombre_anterior"), payload.get("destino_id")))
                for c in cambios:
                    cat.set_link_person(c["link_id"], c["prev_person_id"], c["prev_state"])
                cat.con.commit()
                msg = "Fusión de personas deshecha."
        return {"ok": True, "mensaje": msg}

    # --- etiquetas (ETQ) ---------------------------------------------------------------
    def etiquetas_lista(self) -> list:
        with self._cat() as cat:
            return [{"id": int(r["id"]), "nombre": r["name"], "tipo": r["kind"], "n": int(r["n"])}
                    for r in cat.con.execute(
                        "SELECT t.id, t.name, t.kind, COUNT(f.id) n FROM tags t "
                        "LEFT JOIN file_tags ft ON ft.tag_id=t.id "
                        "LEFT JOIN files f ON f.id=ft.file_id AND f.in_trash=0 "
                        "GROUP BY t.id ORDER BY n DESC, t.name COLLATE NOCASE")]

    def etiqueta_crear(self, nombre) -> dict:
        nombre = str(nombre or "").strip()
        if not nombre:
            return {"ok": False, "mensaje": "El nombre de la etiqueta está vacío."}
        with self._cat() as cat:
            tid = cat.get_or_create_tag(nombre, kind="manual")
        return {"ok": True, "id": tid, "nombre": nombre}

    def etiquetar(self, ids, etiqueta, quitar=False) -> dict:
        nombre = str(etiqueta or "").strip()
        ids = [int(i) for i in (ids or [])]
        if not nombre:
            return {"ok": False, "mensaje": "Indica una etiqueta."}
        if not ids:
            return {"ok": False, "mensaje": "No hay archivos seleccionados."}
        with self._cat() as cat:
            tag_id = cat.get_or_create_tag(nombre, kind="manual")
            cambios = []
            for fid in ids:
                prev = cat.con.execute("SELECT 1 FROM file_tags WHERE file_id=? AND tag_id=?",
                                       (fid, tag_id)).fetchone() is not None
                if quitar and prev:
                    cat.untag_file(fid, tag_id)
                    cambios.append({"file_id": fid, "tag_id": tag_id, "prev": True})
                elif not quitar and not prev:
                    cat.tag_file(fid, tag_id)
                    cambios.append({"file_id": fid, "tag_id": tag_id, "prev": False})
            if cambios:
                cat.record_correction("tag_batch",
                                      payload={"cambios": cambios, "etiqueta": nombre,
                                               "quitar": bool(quitar)})
        return {"ok": True, "n": len(cambios), "tag": nombre,
                "mensaje": (f"Etiqueta «{nombre}» quitada de {len(cambios)} archivo(s)."
                            if quitar else f"Etiqueta «{nombre}» añadida a {len(cambios)} archivo(s).")}

    # --- álbumes (ALB) -------------------------------------------------------------------
    def albums_lista(self) -> list:
        with self._cat() as cat:
            filas = cat.con.execute(
                "SELECT a.id, a.name, a.cover_file_id, COUNT(DISTINCT f.id) n, "
                "(SELECT af2.file_id FROM album_files af2 JOIN files f2 ON f2.id=af2.file_id "
                " WHERE af2.album_id=a.id AND f2.in_trash=0 ORDER BY af2.file_id LIMIT 1) AS primera "
                "FROM albums a LEFT JOIN album_files af ON af.album_id=a.id "
                "LEFT JOIN files f ON f.id=af.file_id AND f.in_trash=0 "
                "GROUP BY a.id ORDER BY a.name COLLATE NOCASE").fetchall()
        return [{"id": int(r["id"]), "nombre": r["name"], "n": int(r["n"]),
                 "portada_id": r["cover_file_id"] or r["primera"]} for r in filas]

    def album_crear(self, nombre) -> dict:
        nombre = str(nombre or "").strip()
        if not nombre:
            return {"ok": False, "mensaje": "El nombre del álbum está vacío."}
        try:
            with self._cat() as cat:
                aid = cat.create_album(nombre)
        except sqlite3.IntegrityError:
            return {"ok": False, "mensaje": f"Ya existe un álbum llamado «{nombre}»."}
        return {"ok": True, "id": aid, "nombre": nombre}

    def album_renombrar(self, album_id, nombre) -> dict:
        nombre = str(nombre or "").strip()
        if not nombre:
            return {"ok": False, "mensaje": "El nombre del álbum está vacío."}
        with self._cat() as cat:
            try:
                cat.rename_album(int(album_id), nombre)
            except sqlite3.IntegrityError:
                return {"ok": False, "mensaje": f"Ya existe un álbum llamado «{nombre}»."}
        return {"ok": True}

    def album_borrar(self, album_id) -> dict:
        with self._cat() as cat:
            cat.delete_album(int(album_id))
        return {"ok": True, "mensaje": "Álbum disuelto; las fotos no se tocaron."}

    def album_anadir(self, ids, album_id) -> dict:
        n = 0
        with self._cat() as cat:
            for fid in ids:
                cat.add_to_album(int(album_id), int(fid))
                n += 1
        return {"ok": True, "n": n}

    def album_quitar(self, ids, album_id) -> dict:
        with self._cat() as cat:
            for fid in ids:
                cat.remove_from_album(int(album_id), int(fid))
        return {"ok": True}

    def album_portada(self, album_id, file_id) -> dict:
        with self._cat() as cat:
            cat.set_album_cover(int(album_id), int(file_id))
        return {"ok": True}

    # --- temas (categoría manual independiente de álbumes y etiquetas) ----------------------
    def temas_lista(self) -> list:
        with self._cat() as cat:
            filas = cat.con.execute(
                "SELECT t.id, t.name, COUNT(DISTINCT f.id) n, "
                "(SELECT tf2.file_id FROM tema_files tf2 JOIN files f2 ON f2.id=tf2.file_id "
                " WHERE tf2.tema_id=t.id AND f2.in_trash=0 ORDER BY tf2.file_id LIMIT 1) AS primera "
                "FROM temas t LEFT JOIN tema_files tf ON tf.tema_id=t.id "
                "LEFT JOIN files f ON f.id=tf.file_id AND f.in_trash=0 "
                "GROUP BY t.id ORDER BY t.name COLLATE NOCASE").fetchall()
        return [{"id": int(r["id"]), "nombre": r["name"], "n": int(r["n"]),
                 "portada_id": r["primera"]} for r in filas]

    def tema_crear(self, nombre) -> dict:
        nombre = str(nombre or "").strip()
        if not nombre:
            return {"ok": False, "mensaje": "El nombre del tema está vacío."}
        try:
            with self._cat() as cat:
                tid = cat.create_tema(nombre)
        except sqlite3.IntegrityError:
            return {"ok": False, "mensaje": f"Ya existe un tema llamado «{nombre}»."}
        return {"ok": True, "id": tid, "nombre": nombre}

    def tema_renombrar(self, tema_id, nombre) -> dict:
        nombre = str(nombre or "").strip()
        if not nombre:
            return {"ok": False, "mensaje": "El nombre del tema está vacío."}
        with self._cat() as cat:
            try:
                cat.rename_tema(int(tema_id), nombre)
            except sqlite3.IntegrityError:
                return {"ok": False, "mensaje": f"Ya existe un tema llamado «{nombre}»."}
        return {"ok": True}

    def tema_borrar(self, tema_id) -> dict:
        with self._cat() as cat:
            cat.delete_tema(int(tema_id))
        return {"ok": True, "mensaje": "Tema disuelto; los archivos no se tocaron."}

    def tema_anadir(self, ids, tema_id) -> dict:
        """Asignación masiva desde la galería: añade los ids al tema (sin
        duplicar pertenencias) e informa de cuántos eran nuevos de verdad."""
        ids = [int(i) for i in (ids or [])]
        if not ids:
            return {"ok": False, "mensaje": "No hay archivos seleccionados."}
        try:
            tid = int(tema_id)
        except (TypeError, ValueError):
            return {"ok": False, "mensaje": "Tema no válido."}
        nuevos = 0
        with self._cat() as cat:
            for fid in ids:
                if not cat.in_tema(tid, fid):
                    nuevos += 1
                cat.add_to_tema(tid, fid)
        return {"ok": True, "n": len(ids), "nuevos": nuevos}

    def tema_quitar(self, ids, tema_id) -> dict:
        with self._cat() as cat:
            tid = int(tema_id)
            n = 0
            for fid in ids:
                if cat.in_tema(tid, int(fid)):
                    n += 1
                cat.remove_from_tema(tid, int(fid))
        return {"ok": True, "n": n}

    # --- personas / rostros (FAC) ----------------------------------------------------------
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
        """Fusiona la persona origen en la destino: sus rostros pasan a destino
        y origen desaparece (deshacible con «Deshacer»). Para cuando el
        reconocimiento fragmentó a la misma persona en varias tarjetas."""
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
        """Fusiona varias personas seleccionadas en una sola identidad (FAC-8 en
        lote): los rostros de todas las origen pasan a la destino y el resto de
        tarjetas desaparece. Una sola transacción y una sola corrección
        «person_merge» → un único «Deshacer» lo revierte todo. No toca archivos
        originales."""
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
        """Marca «no son personas» los rostros de las personas seleccionadas: sus
        enlaces quedan «rejected» (persisten anti-rescan; un único «Deshacer»
        los revierte). Las tarjetas siguen existiendo y no se toca ningún
        archivo original."""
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

    # --- duplicados (GAL-5 / DEC-2) ---------------------------------------------------------
    def _keeps_set(self) -> set:
        """{file_id} marcados «conservar» (dup_keeps). Caché invalidada al
        conservar/reevaluar o al cambiar de catálogo."""
        if self._keeps is None:
            try:
                with self._cat() as cat:
                    self._keeps = cat.dup_keep_ids()
            except Exception:
                self._keeps = set()  # catálogo inaccesible: no se excluye nada
        return self._keeps

    def _keeps_hashes_set(self) -> set:
        """{hash} no vacíos de dup_keeps — respaldo de la exclusión por file_id.
        Un re-indexado que reasigne ids (fila recreada) conserva el hash sha256
        del contenido; sin este respaldo, la excepción «conservar» se perdería
        en la práctica. Se invalida junto con _keeps."""
        if self._keeps_hashes is None:
            try:
                with self._cat() as cat:
                    self._keeps_hashes = cat.dup_keep_hashes()
            except Exception:
                self._keeps_hashes = set()  # catálogo inaccesible: no se excluye nada
        return self._keeps_hashes

    def _excluir_conservados(self, estado):
        """Censura de los grupos los miembros marcados «conservar»: la decisión
        persiste y un re-escaneo no debe reabrirlos. La exclusión es por
        file_id y, como respaldo, por hash no vacío (sobrevive a re-indexados
        que reasignan ids). Un grupo que se queda con menos de 2 miembros deja
        de ser un duplicado."""
        keeps = self._keeps_set()
        keeps_h = self._keeps_hashes_set()
        if not keeps and not keeps_h:
            return estado
        grupos = []
        for g in estado["grupos"]:
            miembros = [dict(m) for m in g["miembros"]
                        if m.get("file_id") not in keeps
                        and not (m.get("hash") and str(m["hash"]) in keeps_h)]
            if len(miembros) >= 2:
                mejor = max(miembros, key=self._clave_mejor)
                for m in miembros:
                    m["mejor"] = m is mejor
                grupos.append({"grupo": g["grupo"], "miembros": miembros})
        return {"fuente": estado["fuente"], "grupos": grupos}

    @staticmethod
    def _clave_mejor(m) -> tuple:
        """«Mejor copia» (DEC-2/GAL-5): puntuación de calidad y, como desempate,
        duración + resolución (los vídeos tienen score 0)."""
        return (float(m.get("score") or 0.0), float(m.get("duracion") or 0.0),
                int(m.get("ancho") or 0) * int(m.get("alto") or 0))

    def _enriquecer_miembros(self, grupos) -> None:
        """Añade a los miembros los metadatos de vídeo (video/duración/resolución).

        `grupos`: lista de {"grupo", "miembros"} (la forma que devuelve el
        manifest). El manifest no trae esos metadatos, pero el catálogo es la
        fuente de verdad (el pipeline los guardó en `files`). Best-effort: si
        un archivo desapareció del catálogo, los campos quedan en None/False."""
        ids = sorted({m["file_id"] for g in grupos for m in g["miembros"]
                      if m.get("file_id") is not None})
        if not ids:
            return
        info: dict = {}
        with self._cat() as cat:
            for i in range(0, len(ids), 900):
                trozo = ids[i:i + 900]
                ph = ",".join("?" * len(trozo))
                for r in cat.con.execute(
                        f"SELECT id, is_video, width, height, duration "
                        f"FROM files WHERE id IN ({ph})", trozo):
                    info[int(r["id"])] = r
        for g in grupos:
            for m in g["miembros"]:
                r = info.get(m.get("file_id"))
                m["video"] = bool(r["is_video"]) if r else False
                m["duracion"] = r["duration"] if r else None
                m["ancho"] = r["width"] if r else None
                m["alto"] = r["height"] if r else None

    def _dups_estado(self):
        """Grupos de duplicados: del último manifest si existe, si no del
        análisis en vivo cacheado. El análisis solicitado por el usuario tiene
        prelación, incluso si ya no quedan grupos. Las excepciones se mantienen.
        """
        if self._dups is not None:
            return self._excluir_conservados(self._dups)
        man = self._manifest()
        if man is not None:
            grupos: dict = {}
            for f in man.get("files", []):
                g = f.get("duplicate_group")
                if g is None:
                    continue
                score = (f.get("quality") or {}).get("score", 0.0)
                grupos.setdefault(g, []).append({
                    "file_id": f.get("file_id"), "path": f.get("path"),
                    "nombre": Path(f.get("path") or "").name,
                    "score": round(float(score or 0.0), 3),
                    # hash sha256 del contenido: respaldo de la exclusión
                    # «conservar» cuando un re-indexado reasigna file_ids
                    "hash": f.get("hash"),
                    "mejor": bool(f.get("is_best_of_group"))})
            if grupos:
                salida = [{"grupo": g, "miembros": m} for g, m in sorted(grupos.items())]
                self._enriquecer_miembros(salida)
                for g in salida:
                    mejor = max(g["miembros"], key=self._clave_mejor)
                    for m in g["miembros"]:
                        m["mejor"] = m is mejor
                return self._excluir_conservados({"fuente": "manifest", "grupos": salida})
        return None

    def duplicados(self) -> dict:
        estado = self._dups_estado()
        if estado is None:
            return {"fuente": None, "grupos": [],
                    "mensaje": "Aún no hay duplicados detectados. Ejecuta un indexado o analiza ahora."}
        return {"fuente": estado["fuente"], "grupos": estado["grupos"]}

    def duplicados_analizar(self) -> dict:
        def fn(reportar, cancelar):
            from ..core.duplicates import catalog_groups
            from ..engines.work_queue import Cancelada, comprobar

            try:
                with self._cat() as cat:
                    keeps = cat.dup_keep_ids()
                    keeps_h = cat.dup_keep_hashes()
                    rows = {}
                    for r in cat.con.execute("""SELECT id, path, hash, is_video, duration, width, height
                                               FROM files WHERE in_trash=0 ORDER BY id"""):
                        comprobar(cancelar)
                        if r["id"] not in keeps and r["hash"] not in keeps_h:
                            rows[r["path"]] = r
                    grupos, stats, fingerprints = catalog_groups(cat, rows.values(),
                                                                cancelar=cancelar, reportar=reportar)
                    ids = [rows[str(p)]["id"] for g in grupos for p in g]
                    scores = {}
                    for i in range(0, len(ids), 900):
                        comprobar(cancelar)
                        batch = ids[i:i+900]
                        for r in cat.con.execute(
                                f"SELECT file_id, quality FROM analyses WHERE file_id IN ({','.join('?'*len(batch))})", batch):
                            try:
                                scores[r["file_id"]] = round(float(json.loads(r["quality"] or "{}").get("score", 0)), 3)
                            except (ValueError, TypeError, AttributeError):
                                pass
                    salida = []
                    for gi, group in enumerate(grupos):
                        comprobar(cancelar)
                        miembros = []
                        for p in group:
                            r = rows[str(p)]
                            huella = fingerprints[str(p)]
                            miembros.append({"file_id": r["id"], "path": str(p), "nombre": p.name,
                                             "score": scores.get(r["id"], 0.0),
                                             "hash": huella.full or r["hash"], "video": bool(r["is_video"]),
                                             "duracion": r["duration"], "ancho": r["width"], "alto": r["height"]})
                        mejor = max(miembros, key=self._clave_mejor)
                        for m in miembros:
                            m["mejor"] = m is mejor
                        salida.append({"grupo": gi, "miembros": miembros})
                    comprobar(cancelar)
            except Cancelada:
                return {"cancelado": True, "grupos": 0}
            self._dups = {"fuente": "catalogo", "grupos": salida}
            _log.info("duplicados: %s", stats)
            return {"cancelado": False, "grupos": len(salida), "medicion": stats}
        return self._lanzar("duplicados", fn, "Analizando duplicados…")

    # --- duplicados: conservar / excepciones persistentes -------------------------
    @staticmethod
    def _ids_validos(ids) -> list:
        out = []
        for i in ids or []:
            try:
                out.append(int(i))
            except (TypeError, ValueError):
                continue
        return out

    def dups_conservar(self, ids) -> dict:
        """Marca archivos como «conservar» (no duplicado). La decisión persiste
        en el catálogo (tabla dup_keeps) y se excluye de futuros análisis y
        re-escaneos hasta reevaluarla desde «Excepciones conservadas»."""
        ids = self._ids_validos(ids)
        if not ids:
            return {"ok": False, "mensaje": "No hay archivos que conservar."}
        conservados = 0
        with self._cat() as cat:
            for fid in ids:
                fila = cat.get_file(fid)
                if fila is None:
                    continue
                cat.dup_conservar(fid, str(fila["path"]), fila["hash"])
                conservados += 1
        self._keeps = None  # la caché de excepciones es obsoleta
        self._keeps_hashes = None  # ídem: el respaldo por hash
        self._dups = None  # el análisis en vivo cacheado puede quedar obsoleto:
                           # se reconstruye del manifest/catálogo al pedirlo.
                           # Si no hay manifest, duplicados() pedirá reanalizar
                           # (mejor que servir grupos con la excepción vigente).
        if not conservados:
            return {"ok": False, "mensaje": "Esos archivos ya no están en el catálogo."}
        return {"ok": True, "n": conservados,
                "mensaje": ("Conservado: no reaparecerá como duplicado en futuros "
                            "análisis. Puedes reevaluarlo en «Excepciones conservadas»."
                            if conservados == 1 else
                            f"{conservados} archivos conservados: no reaparecerán como "
                            "duplicados. Puedes reevaluarlos en «Excepciones conservadas».")}

    def dups_reevaluar(self, ids) -> dict:
        """Retira excepciones «conservar»: los archivos vuelven a poder entrar en
        futuros análisis de duplicados."""
        ids = self._ids_validos(ids)
        if not ids:
            return {"ok": False, "mensaje": "No hay excepciones que reevaluar."}
        with self._cat() as cat:
            n = cat.dup_reevaluar(ids)
        # invalidación coherente: ambas cachés de excepciones y el análisis en
        # vivo cacheado (los grupos que se filtraron vuelven a ser válidos)
        self._keeps = None
        self._keeps_hashes = None
        self._dups = None
        return {"ok": True, "n": n,
                "mensaje": (f"{n} excepción reevaluada: volverá a analizarse." if n == 1
                            else f"{n} excepciones reevaluadas: volverán a analizarse.")}

    def dups_excepciones(self) -> dict:
        """Listado de archivos marcados «conservar» (con datos actuales del
        catálogo; los que ya no existen siguen listados con su ruta guardada)."""
        with self._cat() as cat:
            filas = cat.dup_keeps_lista()
        return {"ok": True, "excepciones": [
            {"file_id": int(r["file_id"]),
             "nombre": Path(r["path"]).name or r["path"],
             "ruta": r["path"],
             "cuando": time.strftime("%d/%m/%Y %H:%M", time.localtime(r["decided_at"])),
             "papelera": bool(r["in_trash"])} for r in filas]}

    # --- informe (ORG-4) --------------------------------------------------------------------
    def informe(self):
        man = self._manifest()
        if man is None:
            return None
        return build_informe(man).to_dict()

    # --- abrir en el sistema ----------------------------------------------------------------
    def abrir_archivo(self, ruta) -> dict:
        try:
            os.startfile(str(ruta))  # noqa: S606 — Windows
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "mensaje": f"No se pudo abrir: {exc}"}

    def mostrar_en_carpeta(self, ruta) -> dict:
        try:
            subprocess.Popen(["explorer", "/select,", str(ruta)])
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "mensaje": f"No se pudo abrir: {exc}"}

    def abrir_carpeta(self, ruta) -> dict:
        try:
            os.startfile(str(ruta))  # noqa: S606
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "mensaje": f"No se pudo abrir: {exc}"}


def _folder_dialog_type():
    import webview
    return getattr(getattr(webview, "FileDialog", None), "FOLDER",
                   getattr(webview, "FOLDER_DIALOG", 20))


def _open_dialog_type():
    import webview
    return getattr(getattr(webview, "FileDialog", None), "OPEN",
                   getattr(webview, "OPEN_DIALOG", 10))
