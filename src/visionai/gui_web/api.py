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
import sys
import threading
import time
from pathlib import Path

from .. import config
from .. import labels as etiquetas_mod
from ..core.catalog import Catalog
from . import thumbs
from . import video_cache
from .hyperglass_win import HyperGlassController, disponible as _hyperglass_disponible
from .api_duplicados import ApiDuplicadosMixin
from .api_gestor import ApiGestorMixin
from .api_media import ApiMediaMixin
from .api_mejora import ApiMejoraMixin
from .api_organizacion import ApiOrganizacionMixin
from .api_personas import ApiPersonasMixin
from .api_servidor import ApiServidorMixin

_log = logging.getLogger("visionai.gui_web")

MANIFESTO_NOMBRE = "ultimo_manifest.json"
_BYTES_EXTRA_MAX = 20_000
from .themes_registry import (
    CUSTOM_THEMES_DIR,
    TEMAS_WEB,
    TEMAS_WEB_INV,
    cargar_temas,
    mapa_temas,
    resolver_tema_id,
)

__all__ = ["Api", "MANIFESTO_NOMBRE", "TEMAS_WEB", "TEMAS_WEB_INV"]

_TEMATICA_EXPR = "CASE WHEN o.file_id IS NOT NULL THEN o.tematica ELSE a.category END"
_ORDENES = {
    "recientes": "f.mtime DESC, f.id DESC",
    "antiguas": "f.mtime ASC, f.id ASC",
    "nombre": "f.path COLLATE NOCASE ASC, f.id ASC",
    "anadidos": "f.added_at DESC, f.id DESC",
    "peso": "COALESCE(f.size, 0) DESC, f.id DESC",
    "peso_asc": "COALESCE(f.size, 0) ASC, f.id ASC",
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
    """Lee `(ancho, alto, duracion_s)` de un vídeo sin importar `core.organize`/PyTorch."""
    info = video_cache.CacheVideos._sondar_pyav(path)
    if info and info.get("w") and info.get("h"):
        dur_s = (float(info["duracion_ms"]) / 1000.0) if info.get("duracion_ms") else None
        return int(info["w"]), int(info["h"]), dur_s
    return None, None, None


def _imagen_dims(path: Path) -> tuple[int | None, int | None]:
    """Lee ancho y alto reales de una imagen (respetando orientación EXIF) sin decodificar píxeles."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            w, h = im.size
            try:
                orient = im.getexif().get(274, 1)
                if orient in (5, 6, 7, 8):
                    w, h = h, w
            except Exception:
                pass
            return (int(w), int(h)) if (w and h) else (None, None)
    except Exception:
        return (None, None)


def _json_lista(texto):
    try:
        return json.loads(texto) if texto else []
    except (ValueError, TypeError):
        return []


_CAT_POOL_MAX_IDLE = 8


class _CatLease:
    """Préstamo exclusivo de un `Catalog` desde el pool acotado de `Api`.

    Cada conexión sólo pertenece a un hilo a la vez mientras está prestada y al
    salir vuelve al pool (máx. `_CAT_POOL_MAX_IDLE` ociosas) o se cierra si el
    pool cambió de generación o catálogo. Evita fugas de conexiones de hilos
    efímeros de pywebview y permite cierre limpio desde cualquier hilo."""

    def __init__(self, api: "Api", cat: Catalog, ruta: Path, gen: int):
        self._api = api
        self._cat = cat
        self._ruta = ruta
        self._gen = gen

    def __enter__(self) -> Catalog:
        try:
            self._tc_ini = int(self._cat.con.total_changes)
        except sqlite3.Error:
            self._tc_ini = 0
        return self._cat

    def __exit__(self, exc_type, exc, tb) -> bool:
        abierta = True
        hubo_escritura = False
        try:
            if self._cat.con.in_transaction:
                self._cat.con.rollback()
            hubo_escritura = int(self._cat.con.total_changes) != getattr(self, "_tc_ini", 0)
        except sqlite3.Error:
            abierta = False
        if hubo_escritura:
            self._api._gen_cat = getattr(self._api, "_gen_cat", 0) + 1
        devolver = False
        with self._api._cat_pool_lock:
            self._api._cat_pool_active.discard(self._cat)
            if (abierta
                    and self._gen == self._api._cat_pool_gen
                    and self._ruta == self._api.ruta_catalogo
                    and len(self._api._cat_pool_idle) < _CAT_POOL_MAX_IDLE):
                self._api._cat_pool_idle.append((self._ruta, self._cat))
                devolver = True
        if not devolver:
            try:
                self._cat.close()
            except Exception:
                pass
        return False


class Api(ApiMediaMixin, ApiOrganizacionMixin, ApiPersonasMixin, ApiDuplicadosMixin, ApiMejoraMixin, ApiGestorMixin, ApiServidorMixin):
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
        self._dups_global_backup = None  # respaldo para deseleccionar carpeta en Duplicados sin re-escanear
        self._dups_filtrado_cache = None  # caché (clave, estado_filtrado, mapa_fid)
        self._dups_calentando = False
        self._hw_cache = None        # caché del estado de hardware (carga perezosa, nunca al arrancar)
        self._keeps = None           # caché {file_id} «conservar» (dup_keeps)
        self._keeps_hashes = None    # caché {hash} de dup_keeps (respaldo tras re-indexados)
        self._manifest_cache = None  # (mtime, dict|None)
        self._bytes_cache = None     # (ts, total|None)
        self._bytes_extra = {}       # stat() cacheado por ruta (filas heredadas sin size)
        self._sim_cache = None       # caché de la matriz CLIP para «similares»
        self._sim_warming = False    # evita lanzar múltiples hilos de precarga CLIP
        self._tematica_orden_cache = None  # R01: (clave_estado, [file_id, ...]) para paginar «Temática»
        self._facetas_cache = None   # caché (clave_estado, facetas) para bibliotecas 100k+
        self._carpetas_cache = None  # caché (clave_estado, carpetas) para vista Carpetas
        self._estado_sql_cache = None  # caché rápida (firma_cat, dict_conteos) para estado()
        self._modelos_cache = None     # caché (ts, dict_modelos) para evitar stat() repetidos
        self._tematicas_set_cache = None  # caché (firma_cat, datos_tematicas) para búsqueda O(1)
        self._personas_lista_cache = None  # caché (firma_cat, list) para personas_lista()
        self._listar_p0_cache = None   # caché (firma_cat, clave_p0, dict) para 1ª página galería
        self._gen_emb = 0            # se incrementa al indexar/cambiar el catálogo
        self._gen_cat = 0            # generación local de escrituras del catálogo
        self._clip_text_clf = None   # Classifier SigLIP 2 perezoso para búsqueda semántica IA
        self._clip_text_lock = threading.Lock()
        self._media = None           # MediaServer perezoso (reproductor de vídeo)
        self._media_lock = threading.Lock()
        self._saturn_server = None   # SaturnServer opcional en red local/VPN
        self._servidor_lock = threading.Lock()
        # Pool acotado con propiedad exclusiva por préstamo (máx. 8 conexiones
        # ociosas): evita re-ejecutar 6 PRAGMAs por llamada y nunca retiene
        # conexiones de hilos efímeros terminados de pywebview.
        self._cat_pool_lock = threading.Lock()
        self._cat_pool_idle: list[tuple[Path, Catalog]] = []
        self._cat_pool_active: set[Catalog] = set()
        self._cat_pool_gen: int = 0
        self._deshacer_lock = threading.Lock()
        self._papelera_lock = threading.Lock()
        self._papelera_bg_lock = threading.Lock()
        self._papelera_bg_estado: dict = {"activa": False, "ultimo_resultado": None,
                                          "hecho": 0, "total": 0, "mensaje": ""}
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
        self._hg = HyperGlassController()
        self._window = None         # lo inyecta app.py (diálogos nativos); privado:
                            # pywebview introspecciona attrs públicos del js_api y
                            # tocar window.native revienta con recursión COM

    # --- infraestructura ------------------------------------------------------
    @staticmethod
    def _tarea_nueva():
        return {"activa": False, "tipo": "", "hecho": 0, "total": 0,
                "mensaje": "", "error": None, "resultado": None, "cancelar": False}

    def _cerrar_pool_cat(self) -> None:
        """Invalida la generación actual y cierra todas las conexiones ociosas del pool."""
        with self._cat_pool_lock:
            self._cat_pool_gen += 1
            conns, self._cat_pool_idle = [c for _, c in self._cat_pool_idle], []
        for c in conns:
            try:
                c.close()
            except Exception:
                pass

    def _cat(self) -> _CatLease:
        ruta_actual = self.ruta_catalogo
        cerrar_obsoletas: list[Catalog] = []
        cat_reutilizado: Catalog | None = None
        with self._cat_pool_lock:
            gen = self._cat_pool_gen
            while self._cat_pool_idle:
                r_c, c = self._cat_pool_idle.pop()
                if r_c == ruta_actual:
                    try:
                        c.con.in_transaction
                        cat_reutilizado = c
                        self._cat_pool_active.add(c)
                        break
                    except sqlite3.Error:
                        cerrar_obsoletas.append(c)
                else:
                    cerrar_obsoletas.append(c)
        for c in cerrar_obsoletas:
            try:
                c.close()
            except Exception:
                pass
        if cat_reutilizado is not None:
            return _CatLease(self, cat_reutilizado, ruta_actual, gen)
        cat = Catalog(ruta_actual, check_same_thread=False)
        with self._cat_pool_lock:
            self._cat_pool_active.add(cat)
            gen = self._cat_pool_gen
        return _CatLease(self, cat, ruta_actual, gen)

    def _ruta_manifiesto(self) -> Path:
        return self.salida / MANIFESTO_NOMBRE

    def _ruta_informe_resumen(self) -> Path:
        return self.salida / "ultimo_informe_resumen.json"

    def _ruta_manifest_meta(self) -> Path:
        return self.salida / "ultimo_manifest_meta.json"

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
    # caché.
    TAM_THUMB_DEF, TAM_THUMB_MIN, TAM_THUMB_MAX = 220, 90, 520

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
        ruta = self._ruta_ajustes()
        try:
            st = ruta.stat()
            clave = (str(ruta), st.st_mtime_ns, st.st_size)
        except OSError:
            self._ajustes_cache = None
            return {}
        cache = getattr(self, "_ajustes_cache", None)
        if cache is not None and cache[0] == clave:
            return dict(cache[1])
        try:
            data = json.loads(ruta.read_text(encoding="utf-8"))
            res = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}
        self._ajustes_cache = (clave, res)
        return dict(res)

    def _escribir_ajustes(self, **campos) -> None:
        data = self._leer_ajustes()
        data.update(campos)
        self.salida.mkdir(parents=True, exist_ok=True)
        self._ruta_ajustes().write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                        encoding="utf-8")
        self._ajustes_cache = None

    def _blur18_ocultar_activo(self) -> bool:
        """True si el usuario activó el modo «Ocultar +18» (dejar de mostrar archivos marcados)."""
        return bool(self._leer_ajustes().get("blur18_ocultar", False))

    def _ajustes_web(self) -> dict:
        data = self._leer_ajustes()
        ocultar = bool(data.get("blur18_ocultar", False))
        activo = bool(data.get("blur18_activo", False)) or ocultar
        modo_b18 = "ocultar" if ocultar else ("blur" if activo else "apagado")
        return {
            "tema": resolver_tema_id(data.get("tema")),
            "modo": "claro" if data.get("modo") == "claro" else "oscuro",
            "ultima_carpeta": data.get("ultima_carpeta"),
            "etiquetas": data.get("etiquetas") or "",
            "tam_thumb": self._tam_thumb(data.get("tam_thumb")),
            # B01: interruptor global del blur «+18»; DESACTIVADO si la clave falta.
            "blur18_activo": activo,
            "blur18_ocultar": ocultar,
            "blur18_modo": modo_b18,
        }

    def temas_lista(self) -> dict:
        """Lista todos los temas disponibles (integrados + personalizados en themes/custom/)."""
        return {
            "ok": True,
            "temas": cargar_temas(),
            "carpeta_custom": str(CUSTOM_THEMES_DIR),
        }

    def temas_abrir_carpeta(self) -> dict:
        """Abre la carpeta `web/themes/custom/` en el Explorador para añadir nuevos temas JSON."""
        CUSTOM_THEMES_DIR.mkdir(parents=True, exist_ok=True)
        try:
            if sys.platform == "win32":
                os.startfile(str(CUSTOM_THEMES_DIR))
            else:
                import subprocess
                subprocess.Popen(["xdg-open", str(CUSTOM_THEMES_DIR)])
            return {"ok": True, "ruta": str(CUSTOM_THEMES_DIR)}
        except OSError as exc:
            return {"ok": False, "mensaje": str(exc)}

    def guardar_ajustes(self, tema, modo, tam=None, blur18=None, blur18_ocultar=None) -> dict:
        por_id, _ = mapa_temas()
        clave_raw = str(tema or "").strip()
        clave = clave_raw if clave_raw in por_id else (clave_raw.lower() if clave_raw.lower() in por_id else "aurora")
        nombre = por_id.get(clave, "Aurora")
        m = "claro" if str(modo) == "claro" else "oscuro"
        prev_ocultar = self._blur18_ocultar_activo()
        campos = {"tema": nombre, "modo": m}
        if tam is not None:  # _escribir_ajustes mergea: tema/modo no se pisan
            campos["tam_thumb"] = self._tam_thumb(tam)
        if blur18_ocultar is not None:
            oc = bool(blur18_ocultar)
            campos["blur18_ocultar"] = oc
            if oc:
                campos["blur18_activo"] = True
            elif blur18 is not None:
                campos["blur18_activo"] = bool(blur18)
        elif blur18 is not None:  # B01: solo se escribe si la UI manda el valor (persistente)
            b18 = bool(blur18)
            campos["blur18_activo"] = b18
            if not b18:
                campos["blur18_ocultar"] = False
        self._escribir_ajustes(**campos)
        if self._blur18_ocultar_activo() != prev_ocultar and hasattr(self, "_invalidar_caches_catalogo"):
            self._invalidar_caches_catalogo(limpiar_dups=False)
        aj = self._ajustes_web()
        return {
            "ok": True,
            "tema": clave,
            "modo": m,
            "blur18_activo": aj["blur18_activo"],
            "blur18_ocultar": aj["blur18_ocultar"],
            "blur18_modo": aj["blur18_modo"],
        }

    def usar_catalogo(self, ruta, crear: bool = False) -> dict:
        """Cambia el catálogo SQLite activo tras validar la ruta y abrir el candidato (D-1).

        Por defecto abre un catálogo existente (`crear=False`); pasa `crear=True`
        (o `crear_catalogo(ruta)`) para inicializar explícitamente un archivo nuevo.
        Si la validación falla, conserva intactos la ruta, los ajustes y la caché actual."""
        raw = str(ruta or "").strip()
        if not raw:
            return {"ok": False, "mensaje": "Ruta de catálogo vacía."}
        r = Path(raw)
        if r.exists() and r.is_dir():
            return {"ok": False, "mensaje": "La ruta indicada es una carpeta, no un archivo de catálogo."}
        existia_antes = r.exists()
        if not crear and not r.is_file():
            return {
                "ok": False,
                "mensaje": f"No existe ningún catálogo en «{r}». Elige un archivo existente o crea un catálogo nuevo.",
            }
        with self._lock:
            if self._tarea["activa"]:
                return {"ok": False, "mensaje": "Espera a que termine la tarea en curso."}
        # Verificar apertura e integridad SQLite ANTES de mutar estado ni ajustes.
        cand = None
        try:
            cand = Catalog(r)
            cand.con.execute("SELECT COUNT(*) FROM files").fetchone()
        except (sqlite3.Error, OSError) as exc:
            if not existia_antes:
                try:
                    if r.is_file():
                        r.unlink()
                except OSError:
                    pass
            return {"ok": False, "mensaje": f"No se pudo abrir el catálogo «{r}»: {exc}"}
        finally:
            if cand is not None:
                try:
                    cand.close()
                except Exception:
                    pass

        with self._lock:
            if self._tarea["activa"]:
                return {"ok": False, "mensaje": "Espera a que termine la tarea en curso."}
            self.ruta_catalogo = r
        self._cerrar_pool_cat()
        self._escribir_ajustes(catalogo=str(r))
        self._manifest_cache = None
        self._bytes_cache = None
        self._bytes_extra = {}  # las rutas medidas eran del catálogo anterior
        self._dups = None
        self._dups_global_backup = None
        self._dups_filtrado_cache = None
        self._keeps = None  # las excepciones «conservar» eran del catálogo anterior
        self._keeps_hashes = None  # ídem: el respaldo por hash es del catálogo viejo
        self._tematica_orden_cache = None
        self._facetas_cache = None
        self._carpetas_cache = None
        self._estado_sql_cache = None
        self._tematicas_set_cache = None
        self._personas_lista_cache = None
        self._listar_p0_cache = None
        with self._servidor_lock:
            if self._saturn_server is not None:
                self._saturn_server.stop()
                self._saturn_server = None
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

    def crear_catalogo(self, ruta) -> dict:
        """Crea e inicializa explícitamente un catálogo SQLite nuevo y pasa a usarlo."""
        return self.usar_catalogo(ruta, crear=True)

    def _cat_firma_rapida(self, cat: Catalog) -> tuple:
        """Firma O(1) (~0,03 ms) coherente entre escrituras locales, externas y filtro Ocultar +18."""
        dv = int(cat.con.execute("PRAGMA data_version").fetchone()[0])
        return (str(self.ruta_catalogo), dv, self._gen_cat, self._blur18_ocultar_activo())

    # --- estado ----------------------------------------------------------------
    def estado(self) -> dict:
        aj = self._ajustes_web()
        datos: dict = {"version": "3", "catalogo": str(self.ruta_catalogo),
                       "salida": str(self.salida), "tarea": self.progreso(),
                       "ajustes": aj, "modelos": self._estado_modelos(),
                       "manifest": self._estado_manifest(), "duplicados": 0,
                       "bytes_total": None}
        bytes_estado = None
        try:
            with self._cat() as cat:
                firma = self._cat_firma_rapida(cat)
                ec = self._estado_sql_cache
                if ec is not None and ec[0] == firma:
                    c_dict = ec[1]
                    datos.update(c_dict["counts"])
                    bytes_estado = c_dict["bytes_estado"]
                else:
                    q = cat.con.execute
                    ocultar_b18 = self._blur18_ocultar_activo()
                    vis_cond = "in_trash=0 AND COALESCE(blur18, 0)=0" if ocultar_b18 else "in_trash=0"
                    # Una sola pasada sobre `files` en vez de 4 COUNT(*) + 1 SUM(size) separados.
                    rf = q(
                        "SELECT "
                        f"COALESCE(SUM(CASE WHEN {vis_cond} AND is_video=0 THEN 1 ELSE 0 END), 0) AS fotos, "
                        f"COALESCE(SUM(CASE WHEN {vis_cond} AND is_video=1 THEN 1 ELSE 0 END), 0) AS videos, "
                        "COALESCE(SUM(CASE WHEN in_trash=1 THEN 1 ELSE 0 END), 0) AS papelera, "
                        f"COALESCE(SUM(CASE WHEN {vis_cond} AND favorite=1 THEN 1 ELSE 0 END), 0) AS favoritos, "
                        "COALESCE(SUM(CASE WHEN in_trash=0 AND COALESCE(blur18, 0)!=0 THEN 1 ELSE 0 END), 0) AS blur18_marcados, "
                        f"SUM(CASE WHEN {vis_cond} THEN size END) AS bytes_sum, "
                        f"COALESCE(SUM(CASE WHEN {vis_cond} AND size IS NULL THEN 1 ELSE 0 END), 0) AS sin_size "
                        "FROM files"
                    ).fetchone()
                    if ocultar_b18:
                        n_personas = int(q(
                            "SELECT COUNT(*) n FROM persons p "
                            "WHERE EXISTS("
                            "SELECT 1 FROM face_links fl JOIN files f ON f.id=fl.file_id "
                            "WHERE fl.person_id=p.id AND fl.state!='rejected' AND f.in_trash=0 AND COALESCE(f.blur18, 0)=0)"
                        ).fetchone()["n"])
                    else:
                        n_personas = int(q(
                            "SELECT COUNT(*) n FROM persons p "
                            "WHERE p.name IS NOT NULL OR EXISTS("
                            "SELECT 1 FROM face_links fl WHERE fl.person_id=p.id AND fl.state!='rejected')"
                        ).fetchone()["n"])
                    counts = {
                        "fotos": int(rf["fotos"]),
                        "videos": int(rf["videos"]),
                        "papelera": int(rf["papelera"]),
                        "favoritos": int(rf["favoritos"]),
                        "blur18_marcados": int(rf["blur18_marcados"]),
                        "albumes": int(q("SELECT COUNT(*) n FROM albums").fetchone()["n"]),
                        "etiquetas": int(q("SELECT COUNT(*) n FROM tags").fetchone()["n"]),
                        "personas": n_personas,
                    }
                    datos.update(counts)
                    if rf["bytes_sum"] is not None and int(rf["sin_size"]) == 0:
                        bytes_estado = int(rf["bytes_sum"])
                        self._bytes_cache = (time.time(), bytes_estado)
                    self._estado_sql_cache = (firma, {"counts": counts, "bytes_estado": bytes_estado})
        except sqlite3.Error as exc:
            datos.update(fotos=0, videos=0, papelera=0, favoritos=0,
                         albumes=0, etiquetas=0, personas=0,
                         catalogo_ok=False, catalogo_error=str(exc))
        else:
            datos["catalogo_ok"] = True
            datos["catalogo_error"] = None
        # Arranque ultrarrápido: NO bloquear `estado()` importando torch/ffmpeg
        # ni parseando manifests/duplicados gigantes (>2 MB). Si son grandes se
        # precalientan en un hilo de fondo mientras la galería ya pinta sus fotos.
        dups_cache = self._dups_filtrado_cache
        if dups_cache is not None:
            datos["duplicados"] = len(dups_cache[1]["grupos"])
        elif self._dups_es_pesado():
            # No parsear manifiestos gigantes (>2 MB) en un hilo al arrancar:
            # `json.loads` retiene el GIL varios segundos y congela la ventana
            # y las miniaturas iniciales. Se cargarán bajo demanda en Duplicados.
            datos["duplicados"] = 0
        else:
            dups = self._dups_estado()
            datos["duplicados"] = len(dups["grupos"]) if dups else 0
        datos["bytes_total"] = bytes_estado if bytes_estado is not None else self._bytes_total()
        # Fase 3.2: URL base de miniaturas para la galería (servidor local;
        # "" si no está disponible y la UI usa el flujo por lotes)
        datos["thumbs_base"] = self.thumbs_base()
        # Chrome nativo de Windows: oculta la barra HTML duplicada y desactiva
        # bordes manuales para conservar Snap Layouts y comportamiento nativo.
        datos["chrome_nativo"] = (sys.platform == "win32")
        datos["barra_integrada"] = bool(getattr(self, "_barra_integrada", False))
        datos["hyperglass_nativo"] = _hyperglass_disponible()
        # Hardware SOLO si ya se consultó antes (evita importar torch ~2-4 s en boot)
        datos["hardware"] = self._hw_cache if self._hw_cache else None
        # Registro extensible de temas (integrados + personalizados en web/themes/custom/)
        datos["temas"] = cargar_temas()
        # Estado ligero del servidor de red (sin abrir sockets ni netsh en cada refresco)
        srv_net = getattr(self, "_saturn_server", None)
        datos["servidor_activo"] = bool(srv_net is not None and srv_net.activo)
        datos["servidor_puerto"] = srv_net.puerto_real if datos["servidor_activo"] else None
        datos["servidor_sesiones"] = len(srv_net.listar_sesiones()) if datos["servidor_activo"] else 0
        return datos

    def hardware_info(self) -> dict:
        """Consulta perezosa y cacheada del estado de GPU/NVENC (nunca al arrancar)."""
        if self._hw_cache is None:
            try:
                from ..engines.enhance import estado_hardware
                self._hw_cache = estado_hardware()
            except Exception:
                self._hw_cache = False
        return {"ok": True, "hardware": self._hw_cache if self._hw_cache else None}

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
        ahora = time.time()
        mc = self._modelos_cache
        if mc is not None and (ahora - mc[0]) < 30.0:
            return dict(mc[1])

        def _hay(nombre):
            try:
                return bool(config.find_model(nombre))
            except Exception:
                return False

        res = {
            "siglip2": _hay(config.SIGLIP2_ARCH),
            "buffalo": _hay(config.BUFFALO_L),
            "dinov2": _hay(config.DINOV2_ARCH),
        }
        self._modelos_cache = (ahora, res)
        return dict(res)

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

    def _guardar_manifest_meta(self, st_m, estado_dict: dict) -> None:
        """Guarda metadatos mínimos (~200 bytes) del último manifiesto para arranque instantáneo."""
        ruta_meta = self._ruta_manifest_meta()
        try:
            payload = {
                "manifest_mtime_ns": int(st_m.st_mtime_ns),
                "manifest_size": int(st_m.st_size),
                "estado": estado_dict,
            }
            tmp = ruta_meta.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, ruta_meta)
        except OSError:
            pass

    def _cargar_manifest_meta(self):
        """Lee `ultimo_manifest_meta.json` (<0,2 ms) si coincide con el manifiesto actual."""
        ruta_m = self._ruta_manifiesto()
        ruta_meta = self._ruta_manifest_meta()
        try:
            st_m = ruta_m.stat()
            data = json.loads(ruta_meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if (
            isinstance(data, dict)
            and data.get("manifest_mtime_ns") == int(st_m.st_mtime_ns)
            and data.get("manifest_size") == int(st_m.st_size)
            and isinstance(data.get("estado"), dict)
        ):
            return data["estado"]
        return None

    def _cargar_informe_resumen(self):
        """Lee `ultimo_informe_resumen.json` si coincide con el `ultimo_manifest.json` actual."""
        ruta_m = self._ruta_manifiesto()
        ruta_r = self._ruta_informe_resumen()
        try:
            st_m = ruta_m.stat()
            data = json.loads(ruta_r.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if (
            isinstance(data, dict)
            and data.get("manifest_mtime_ns") == int(st_m.st_mtime_ns)
            and data.get("manifest_size") == int(st_m.st_size)
            and isinstance(data.get("informe"), dict)
        ):
            if isinstance(data.get("estado"), dict) and not self._ruta_manifest_meta().is_file():
                self._guardar_manifest_meta(st_m, data["estado"])
            return data
        return None

    def _guardar_informe_resumen(self, man: dict, informe_dict: dict) -> None:
        """Persiste el resumen del informe y la cabecera mínima de arranque."""
        ruta_m = self._ruta_manifiesto()
        ruta_r = self._ruta_informe_resumen()
        try:
            st_m = ruta_m.stat()
            estado_dict = {
                "carpeta": man.get("folder"),
                "total": man.get("total"),
                "finished_at": man.get("finished_at"),
                "duration_s": man.get("duration_s"),
            }
            self._guardar_manifest_meta(st_m, estado_dict)
            compacto = self._compactar_informe(informe_dict)
            payload = {
                "manifest_mtime_ns": int(st_m.st_mtime_ns),
                "manifest_size": int(st_m.st_size),
                "estado": estado_dict,
                "informe": compacto,
            }
            tmp = ruta_r.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, ruta_r)
        except OSError:
            pass

    def _estado_manifest(self):
        # 1) Cabecera ultraligera (~200 bytes, <0.2 ms): evita parsear ficheros de decenas de MB
        meta = self._cargar_manifest_meta()
        if meta is not None:
            return meta
        # 2) Resumen ligero solo si pesa <512 KB (un resumen con listas gigantes de revisión puede pesar >50 MB)
        ruta_r = self._ruta_informe_resumen()
        try:
            if ruta_r.is_file() and ruta_r.stat().st_size < 512 * 1024:
                res = self._cargar_informe_resumen()
                if res is not None and isinstance(res.get("estado"), dict):
                    return res["estado"]
        except OSError:
            pass
        # 3) Si el manifest pesa >=2 MB y aún no está en caché, no bloquear el arranque
        ruta = self._ruta_manifiesto()
        if self._manifest_cache is None:
            try:
                if ruta.stat().st_size >= 2 * 1024 * 1024:
                    return None
            except OSError:
                return None
        man = self._manifest()
        if man is None:
            return None
        est = {"carpeta": man.get("folder"), "total": man.get("total"),
               "finished_at": man.get("finished_at"), "duration_s": man.get("duration_s")}
        try:
            self._guardar_manifest_meta(ruta.stat(), est)
        except OSError:
            pass
        return est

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
                                        if len(self._bytes_extra) >= _BYTES_EXTRA_MAX:
                                            self._bytes_extra.clear()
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

    def listar_unidades(self) -> dict:
        """Lista las unidades de disco locales montadas (fijas, extraíbles y de red).

        Marca cuáles ya están vinculadas al catálogo para que el usuario pueda
        seleccionar y añadir varios discos o carpetas en un solo paso.
        """
        vinculadas_norm: set[str] = set()
        try:
            with self._cat() as cat:
                for c in cat.list_linked_folders():
                    r = str(c.get("ruta") or "").strip()
                    if r:
                        vinculadas_norm.add(os.path.normcase(os.path.normpath(r)))
        except Exception:
            pass

        unidades: list[dict] = []
        if os.name == "nt":
            try:
                import ctypes
                import shutil
                import string

                k32 = ctypes.windll.kernel32
                mask = int(k32.GetLogicalDrives() or 0)
                tipos_map = {2: "extraible", 3: "fijo", 4: "red"}
                for idx, letra in enumerate(string.ascii_uppercase):
                    if not (mask & (1 << idx)):
                        continue
                    raiz = f"{letra}:\\"
                    tipo_id = int(k32.GetDriveTypeW(raiz))
                    if tipo_id not in tipos_map:
                        continue
                    etiqueta = ""
                    try:
                        buf = ctypes.create_unicode_buffer(261)
                        if k32.GetVolumeInformationW(raiz, buf, 261, None, None, None, None, 0):
                            etiqueta = buf.value.strip()
                    except Exception:
                        etiqueta = ""
                    total_b = 0
                    libre_b = 0
                    try:
                        uso = shutil.disk_usage(raiz)
                        total_b = int(uso.total)
                        libre_b = int(uso.free)
                    except OSError:
                        # Unidad extraíble sin medio insertado o inaccesible: omitir sin bloquear
                        continue
                    norm = os.path.normcase(os.path.normpath(raiz))
                    unidades.append({
                        "ruta": raiz,
                        "letra": f"{letra}:",
                        "etiqueta": etiqueta,
                        "tipo": tipos_map[tipo_id],
                        "total_bytes": total_b,
                        "libre_bytes": libre_b,
                        "vinculada": norm in vinculadas_norm,
                    })
            except Exception:
                pass
        else:
            import shutil

            candidatos: list[Path] = []
            for base in (Path("/Volumes"), Path("/mnt"), Path("/media")):
                if base.is_dir():
                    try:
                        for sub in sorted(base.iterdir()):
                            if sub.is_dir():
                                candidatos.append(sub)
                    except OSError:
                        pass
            if not candidatos:
                candidatos = [Path("/")]
            for p in candidatos:
                try:
                    uso = shutil.disk_usage(p)
                except OSError:
                    continue
                ruta_str = str(p)
                norm = os.path.normcase(os.path.normpath(ruta_str))
                unidades.append({
                    "ruta": ruta_str,
                    "letra": p.name or ruta_str,
                    "etiqueta": p.name or "",
                    "tipo": "fijo",
                    "total_bytes": int(uso.total),
                    "libre_bytes": int(uso.free),
                    "vinculada": norm in vinculadas_norm,
                })
        return {"ok": True, "unidades": unidades}

    @staticmethod
    def _normalizar_carpetas(carpeta) -> list[Path]:
        """Acepta una ruta (str/Path), varias separadas por `;` o salto de línea, o una lista."""
        brutos: list[str] = []
        if isinstance(carpeta, (list, tuple, set)):
            for item in carpeta:
                if item is None:
                    continue
                for trozo in str(item).replace("\r", "\n").split("\n"):
                    for parte in trozo.split(";"):
                        s = parte.strip().strip('"').strip()
                        if s:
                            brutos.append(s)
        elif carpeta is not None:
            for trozo in str(carpeta).replace("\r", "\n").split("\n"):
                for parte in trozo.split(";"):
                    s = parte.strip().strip('"').strip()
                    if s:
                        brutos.append(s)
        vistos: set[str] = set()
        rutas: list[Path] = []
        for s in brutos:
            p = Path(s)
            clave = os.path.normcase(os.path.normpath(str(p)))
            if clave not in vistos:
                vistos.add(clave)
                rutas.append(p)
        return rutas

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
        rutas = self._normalizar_carpetas(carpeta)
        if not rutas:
            return {"ok": False, "mensaje": "Elige primero una carpeta o disco."}
        faltantes = [p for p in rutas if not p.is_dir()]
        if faltantes:
            if len(faltantes) == 1:
                return {"ok": False, "mensaje": f"La carpeta no existe: {faltantes[0]}"}
            return {"ok": False, "mensaje": "No existen las carpetas: " + ", ".join(str(p) for p in faltantes)}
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
            tot = org = rev = grps = errs = 0
            dur = 0.0
            cancelado = False
            n_rutas = len(rutas)
            try:
                with self._cat() as cat:
                    pipe = Pipeline(cat, classifier=classifier, face_engine=face_engine,
                                    labels=labels, prompts=prompts)
                    for idx, carp in enumerate(rutas, start=1):
                        if cancelar():
                            cancelado = True
                            break
                        pref = f"[{idx}/{n_rutas}] {carp.name or str(carp)} · " if n_rutas > 1 else ""

                        def prog(hecho, total, _pref=pref):
                            # E09: el evento de archivo ya viaja por `on_avance` (EscalaProgreso);
                            # re-emitirlo aquí zigzaguearía la barra. Solo conserva su contrato:
                            # 2 argumentos + bool de cancelación.
                            return not cancelar()

                        def avance(h, t, m=None, _pref=pref, _i=idx):
                            # E09 ‰ globales: cada carpeta ocupa su rebanada [(i-1)/N, i/N) —
                            # la barra ya no reinicia al pasar de [1/2] a [2/2].
                            if n_rutas > 1 and t and t > 0:
                                reportar(int((_i - 1) * 1000 / n_rutas + h * 1000.0 / (n_rutas * t)),
                                         1000, f"{_pref}{m or ''}")
                            elif t and t > 0:
                                reportar(h, t, m or "")
                            return True

                        man = pipe.run(carp, on_progress=prog, on_avance=avance, export=exportar,
                                       output_dir=str(outdir) if exportar else None,
                                       manifest_path=str(manifiesto),
                                       workers=workers, cancelar=cancelar)
                        tot += int(man.get("total") or 0)
                        org += int(man.get("organized") or 0)
                        rev += int(man.get("revision") or 0)
                        grps += int(man.get("duplicate_groups") or 0)
                        errs += int(man.get("errors") or 0)
                        dur += float(man.get("duration_s") or 0.0)
                        if man.get("cancelado"):
                            cancelado = True
                            break
                self._invalidar_caches_catalogo(limpiar_dups=True)
                self._escribir_ajustes(ultima_carpeta=str(rutas[-1]), etiquetas=str(etiquetas or ""))
                if cancelado:
                    return {"cancelado": True, "total": tot, "carpetas": n_rutas,
                            "procesados": tot, "mensaje": "Indexado cancelado."}
                return {"cancelado": False, "total": tot, "organizadas": org,
                        "revision": rev, "grupos": grps, "carpetas": n_rutas,
                        "errores": errs, "duracion_s": round(dur, 3),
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
        """Alta rápida SIN análisis (tanda 2): registro no destructivo de 1 o más carpetas/discos.

        Acepta una ruta única (str/Path), varias rutas separadas por `;` o salto
        de línea, o una lista de rutas. Registra todos los originales en el catálogo
        sin moverlos, copiarlos ni borrarlos y sin ejecutar motores de IA.
        """
        rutas = self._normalizar_carpetas(carpeta)
        if not rutas:
            return {"ok": False, "mensaje": "Elige primero una carpeta o disco."}
        faltantes = [p for p in rutas if not p.is_dir()]
        if faltantes:
            if len(faltantes) == 1:
                return {"ok": False, "mensaje": f"La carpeta no existe: {faltantes[0]}"}
            return {"ok": False, "mensaje": "No existen las carpetas: " + ", ".join(str(p) for p in faltantes)}

        def fn(reportar, cancelar):
            from ..core.registrar import registrar_carpeta
            acum = {
                "total": 0, "registrados": 0, "existentes": 0, "errores": 0,
                "detalle_errores": [], "cancelado": False, "duracion_s": 0.0,
                "carpetas": len(rutas), "rutas": [str(c) for c in rutas],
            }
            n_rutas = len(rutas)
            with self._cat() as cat:
                for idx, carp in enumerate(rutas, start=1):
                    if cancelar():
                        acum["cancelado"] = True
                        break
                    pref = f"[{idx}/{n_rutas}] {carp.name or str(carp)} · " if n_rutas > 1 else ""
                    def rep_carp(hecho, total, msg, _pref=pref, _i=idx):
                        # E09: cada carpeta ocupa su rebanada [(i-1)/N, i/N) en ‰ globales —
                        # la barra ya no reinicia al pasar de [1/2] a [2/2].
                        if n_rutas > 1 and total and total > 0:
                            reportar(int((_i - 1) * 1000 / n_rutas + hecho * 1000.0 / (n_rutas * total)),
                                     1000, f"{_pref}{msg}")
                        else:
                            reportar(hecho, total, f"{_pref}{msg}" if _pref else msg)
                    stats = registrar_carpeta(cat, carp, reportar=rep_carp, cancelar=cancelar)
                    acum["total"] += int(stats.get("total") or 0)
                    acum["registrados"] += int(stats.get("registrados") or 0)
                    acum["existentes"] += int(stats.get("existentes") or 0)
                    acum["errores"] += int(stats.get("errores") or 0)
                    acum["duracion_s"] = round(acum["duracion_s"] + float(stats.get("duracion_s") or 0.0), 3)
                    for de in (stats.get("detalle_errores") or []):
                        if len(acum["detalle_errores"]) < 20:
                            acum["detalle_errores"].append(de)
                    if stats.get("cancelado"):
                        acum["cancelado"] = True
                        break
            # Invalidar todas las cachés derivadas (carpetas vinculadas, gestor Rust, estado, galería)
            self._invalidar_caches_catalogo(limpiar_dups=False)
            self._escribir_ajustes(ultima_carpeta=str(rutas[-1]))
            if acum["cancelado"]:
                return {"cancelado": True, "mensaje": "Registro cancelado.", **acum}
            return acum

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

    def hyperglass_activar(
        self,
        activo: bool = True,
        oscuro: bool = True,
        params: dict | None = None,
        fallback_hex: str = "#1A1626",
        _reintentando: bool = False,
    ) -> dict:
        """Activa o desactiva el motor nativo HyperGlass GPU (`rf-glass`) detrás de WebView2."""
        if not activo:
            return self._hg.desactivar(self._window, fallback_hex=str(fallback_hex or "#1A1626"))
        if not self._hwnd():
            if not _reintentando:
                self._diferir(
                    lambda: bool(self.hyperglass_activar(True, oscuro, params, fallback_hex, True).get("ok"))
                )
            return {"ok": False, "activo": False, "motor": "css", "estado": "sin_ventana", "modo_captura": "off"}
        return self._hg.activar(self._window, oscuro=bool(oscuro), params=params if isinstance(params, dict) else None)

    def hyperglass_look(self, frost: float = 52.0, tint: float = 50.0,
                        refraction: float = 67.0, saturation: float = 62.0) -> dict:
        """Actualiza en tiempo real los 4 parámetros ópticos del shader GPU `glass.hlsl`."""
        return self._hg.set_look(frost, tint, refraction, saturation)

    def hyperglass_lens(
        self,
        slot: int = 0,
        key: int = 1,
        rect=None,
        clip=None,
        radius: float = 0.0,
        vw: float = 0.0,
        vh: float = 0.0,
        animate: bool = True,
    ) -> dict:
        """Posiciona o retira una lente óptica clara (`ApplyLens`) sobre el cristal GPU."""
        return self._hg.set_lens(slot, key, rect, clip, radius, vw, vh, animate)

    def hyperglass_estado(self) -> dict:
        """Devuelve el estado actual del motor GPU HyperGlass (`rf-glass` / `acrylic` / `off`)."""
        return self._hg.estado()

    def aplicar_icono(self, ruta_ico=None, _reintentando: bool = False) -> dict:
        """Aplica el icono oficial (.ico) a la barra de título, Alt+Tab y barra de tareas en Windows."""
        if sys.platform != "win32":
            return {"ok": False, "mensaje": "Solo disponible en Windows."}
        ico = Path(ruta_ico) if ruta_ico else (Path(__file__).resolve().parent / "web" / "assets" / "visionai.ico")
        if not ico.is_file():
            return {"ok": False, "mensaje": f"No se encontró el icono: {ico}"}
        hwnd = self._hwnd()
        if not hwnd:
            if not _reintentando:
                self._diferir(lambda: bool(self.aplicar_icono(str(ico), True).get("ok")))
            return {"ok": False, "mensaje": "Ventana nativa aún no inicializada; reintento diferido."}
        try:
            import ctypes

            user32 = ctypes.windll.user32
            user32.LoadImageW.argtypes = [
                ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint,
                ctypes.c_int, ctypes.c_int, ctypes.c_uint,
            ]
            user32.LoadImageW.restype = ctypes.c_void_p
            user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p]
            user32.SendMessageW.restype = ctypes.c_ssize_t

            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x0010
            LR_DEFAULTSIZE = 0x0040
            WM_SETICON = 0x0080
            ICON_SMALL = 0
            ICON_BIG = 1
            SM_CXICON, SM_CYICON = 11, 12
            SM_CXSMICON, SM_CYSMICON = 49, 50

            cx_big = user32.GetSystemMetrics(SM_CXICON) or 32
            cy_big = user32.GetSystemMetrics(SM_CYICON) or 32
            cx_sm = user32.GetSystemMetrics(SM_CXSMICON) or 16
            cy_sm = user32.GetSystemMetrics(SM_CYSMICON) or 16

            h_big = user32.LoadImageW(None, str(ico), IMAGE_ICON, cx_big, cy_big, LR_LOADFROMFILE)
            if not h_big:
                h_big = user32.LoadImageW(None, str(ico), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
            h_sm = user32.LoadImageW(None, str(ico), IMAGE_ICON, cx_sm, cy_sm, LR_LOADFROMFILE) or h_big

            # Liberar iconos anteriores si existieran y conservar referencias vivas
            for prev in getattr(self, "_hicons", ()):
                try:
                    if prev:
                        user32.DestroyIcon(ctypes.c_void_p(prev))
                except Exception:
                    pass
            self._hicons = tuple(h for h in {h_big, h_sm} if h)

            if h_big:
                user32.SendMessageW(ctypes.c_void_p(hwnd), WM_SETICON, ICON_BIG, ctypes.c_void_p(h_big))
            if h_sm:
                user32.SendMessageW(ctypes.c_void_p(hwnd), WM_SETICON, ICON_SMALL, ctypes.c_void_p(h_sm))
            # Actualizar icono de la clase WinForms / ventana para Alt+Tab y barra de tareas
            set_cls = getattr(user32, "SetClassLongPtrW", None) or getattr(user32, "SetClassLongW", None)
            if set_cls is not None:
                set_cls.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
                set_cls.restype = ctypes.c_void_p
                if h_big:
                    set_cls(ctypes.c_void_p(hwnd), -14, ctypes.c_void_p(h_big))  # GCLP_HICON
                if h_sm:
                    set_cls(ctypes.c_void_p(hwnd), -34, ctypes.c_void_p(h_sm))  # GCLP_HICONSM
            return {"ok": True}
        except Exception as exc:
            _log.warning("aplicar_icono falló: %s: %s", type(exc).__name__, exc)
            return {"ok": False, "mensaje": f"No se pudo aplicar el icono: {type(exc).__name__}: {exc}"}

    # --- listado / facetas --------------------------------------------------------
    def _tematicas_index(self, cat: Catalog) -> dict:
        """Índice en memoria de nombres distintos de temáticas (cacheado por firma O(1)).
        Evita escanear 90k+ filas de `analyses` con `LOWER(TRIM(...))` o `LIKE` en cada búsqueda."""
        firma = self._cat_firma_rapida(cat)
        tc = self._tematicas_set_cache
        if tc is not None and tc[0] == firma:
            return tc[1]
        custom_low: set[str] = set()
        for r in cat.con.execute("SELECT name FROM custom_tematicas WHERE name IS NOT NULL"):
            s = str(r[0]).strip().lower()
            if s:
                custom_low.add(s)
        ov_vals: list[str] = []
        ov_low: set[str] = set()
        for r in cat.con.execute("SELECT DISTINCT tematica FROM file_tematica_override WHERE tematica IS NOT NULL AND TRIM(tematica) != ''"):
            raw = str(r[0])
            ov_vals.append(raw)
            ov_low.add(raw.strip().lower())
        an_vals: list[str] = []
        an_low: set[str] = set()
        for r in cat.con.execute("SELECT DISTINCT category FROM analyses WHERE category IS NOT NULL AND TRIM(category) != ''"):
            raw = str(r[0])
            an_vals.append(raw)
            an_low.add(raw.strip().lower())
        data = {
            "all_low": custom_low | ov_low | an_low,
            "ov_vals": ov_vals,
            "an_vals": an_vals,
        }
        self._tematicas_set_cache = (firma, data)
        return data

    def _es_tematica_exacta(self, cat, q: str) -> bool:
        """True si `q` coincide exactamente (case-insensitive) con el nombre de una
        temática personalizada o efectiva existente en el catálogo."""
        q_low = str(q or "").strip().lower()
        if not q_low or "\\" in q_low or "/" in q_low:
            return False
        return q_low in self._tematicas_index(cat)["all_low"]

    def _construir_filtros_listar(self, f: dict, *, cat=None) -> tuple[list[str], list]:
        where: list = ["f.in_trash = ?"]
        args: list = [1 if f.get("papelera") else 0]
        if not f.get("papelera") and not f.get("incluir_blur18"):
            if f.get("ocultar_blur18") or self._blur18_ocultar_activo():
                where.append("COALESCE(f.blur18, 0) = 0")
        q = str(f.get("q") or "").strip()
        if q:
            like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            es_tema_exacto = False
            usar_fts = False
            temas_idx = None
            if cat is not None:
                temas_idx = self._tematicas_index(cat)
                es_tema_exacto = self._es_tematica_exacta(cat, q)
                if len(q) >= 3:
                    usar_fts = cat.ensure_fts()
            else:
                with self._cat() as _c:
                    temas_idx = self._tematicas_index(_c)
                    es_tema_exacto = self._es_tematica_exacta(_c, q)
                    if len(q) >= 3:
                        usar_fts = _c.ensure_fts()
            # Respetar siempre la temática EFECTIVA: si existe `file_tematica_override`,
            # el viejo `analyses.category` NO debe hacer coincidir al archivo con otra temática;
            # tampoco se busca en `analyses.top3` (candidatos descartados que metían otras temáticas).
            if es_tema_exacto:
                q_low = q.lower()
                # Cuando el usuario busca una temática existente (p. ej. "playa" o "selfie"),
                # evitar que el nombre de una carpeta padre (`F:\Carpeta\...`) contamine los resultados
                # con archivos de OTRA temática, usando índices B-Tree + FTS5 en vez de 5 subconsultas O(N).
                ramas_ex: list[str] = [
                    "SELECT ft2.file_id FROM file_tags ft2 JOIN tags t2 ON t2.id=ft2.tag_id "
                    "  WHERE t2.name LIKE ? ESCAPE '\\'",
                    "SELECT fl3.file_id FROM face_links fl3 JOIN persons p3 ON p3.id=fl3.person_id "
                    "  WHERE fl3.state!='rejected' AND p3.name LIKE ? ESCAPE '\\'",
                ]
                args_ex: list = [like, like]
                ov_ex = [v for v in (temas_idx["ov_vals"] if temas_idx else ()) if v.strip().lower() == q_low]
                if ov_ex:
                    ph_ov = ",".join("?" * len(ov_ex))
                    ramas_ex.append(f"SELECT o2.file_id FROM file_tematica_override o2 WHERE o2.tematica IN ({ph_ov})")
                    args_ex.extend(ov_ex)
                an_ex = [v for v in (temas_idx["an_vals"] if temas_idx else ()) if v.strip().lower() == q_low]
                if an_ex:
                    ph_an = ",".join("?" * len(an_ex))
                    ramas_ex.append(
                        f"SELECT a2.file_id FROM analyses a2 WHERE a2.category IN ({ph_an}) "
                        "AND NOT EXISTS(SELECT 1 FROM file_tematica_override o2n WHERE o2n.file_id=a2.file_id)"
                    )
                    args_ex.extend(an_ex)
                if usar_fts:
                    fts_q = '"' + q.replace('"', '""') + '"'
                    ramas_ex.append(
                        "SELECT f2.id FROM files_fts JOIN files f2 ON f2.id = files_fts.rowid "
                        "WHERE files_fts.path MATCH ? "
                        "AND (CASE WHEN f2.dir_path IS NOT NULL AND f2.dir_path != '' "
                        "  THEN SUBSTR(f2.path, LENGTH(f2.dir_path) + 2) ELSE f2.path END LIKE ? ESCAPE '\\')"
                    )
                    args_ex.extend([fts_q, like])
                    where.append(f"f.id IN ({' UNION '.join(ramas_ex)})")
                    args.extend(args_ex)
                else:
                    where.append(
                        f"(f.id IN ({' UNION '.join(ramas_ex)}) "
                        "OR (CASE WHEN f.dir_path IS NOT NULL AND f.dir_path != '' "
                        "    THEN SUBSTR(f.path, LENGTH(f.dir_path) + 2) ELSE f.path END LIKE ? ESCAPE '\\'))"
                    )
                    args.extend(args_ex + [like])
            elif usar_fts:
                fts_q = '"' + q.replace('"', '""') + '"'
                q_low = q.lower()
                # Usar las temáticas distintas en memoria para evitar escanear 90k+ filas
                # de `analyses` con `LIKE`: solo añadimos las ramas que realmente coinciden,
                # usando el índice B-Tree `idx_analyses_category` con `IN (...)`.
                ramas = [
                    "SELECT rowid FROM files_fts WHERE path MATCH ?",
                    "SELECT ft2.file_id FROM file_tags ft2 JOIN tags t2 ON t2.id=ft2.tag_id "
                    "  WHERE t2.name LIKE ? ESCAPE '\\'",
                    "SELECT fl3.file_id FROM face_links fl3 JOIN persons p3 ON p3.id=fl3.person_id "
                    "  WHERE fl3.state!='rejected' AND p3.name LIKE ? ESCAPE '\\'",
                ]
                rama_args: list = [fts_q, like, like]
                ov_match = [v for v in (temas_idx["ov_vals"] if temas_idx else ()) if q_low in v.lower()]
                if ov_match:
                    ph_ov = ",".join("?" * len(ov_match))
                    ramas.append(f"SELECT o2.file_id FROM file_tematica_override o2 WHERE o2.tematica IN ({ph_ov})")
                    rama_args.extend(ov_match)
                an_match = [v for v in (temas_idx["an_vals"] if temas_idx else ()) if q_low in v.lower()]
                if an_match:
                    ph_an = ",".join("?" * len(an_match))
                    ramas.append(
                        f"SELECT a2.file_id FROM analyses a2 WHERE a2.category IN ({ph_an}) "
                        "AND NOT EXISTS(SELECT 1 FROM file_tematica_override o2n WHERE o2n.file_id=a2.file_id)"
                    )
                    rama_args.extend(an_match)
                where.append(f"f.id IN ({' UNION '.join(ramas)})")
                args.extend(rama_args)
            else:
                where.append(
                    "(f.path LIKE ? ESCAPE '\\' "
                    "OR EXISTS(SELECT 1 FROM file_tags ft2 JOIN tags t2 ON t2.id=ft2.tag_id "
                    "  WHERE ft2.file_id=f.id AND t2.name LIKE ? ESCAPE '\\') "
                    "OR EXISTS(SELECT 1 FROM face_links fl3 JOIN persons p3 ON p3.id=fl3.person_id "
                    "  WHERE fl3.file_id=f.id AND fl3.state!='rejected' AND p3.name LIKE ? ESCAPE '\\') "
                    "OR EXISTS(SELECT 1 FROM file_tematica_override o2 WHERE o2.file_id=f.id "
                    "  AND o2.tematica LIKE ? ESCAPE '\\') "
                    "OR (NOT EXISTS(SELECT 1 FROM file_tematica_override o2n WHERE o2n.file_id=f.id) "
                    "    AND EXISTS(SELECT 1 FROM analyses a2 WHERE a2.file_id=f.id "
                    "      AND a2.category LIKE ? ESCAPE '\\')))"
                )
                args += [like] * 5
        if f.get("categoria"):
            cat_val = str(f["categoria"])
            if cat_val == "__sin_clasificar__":
                where.append(
                    "(EXISTS(SELECT 1 FROM file_tematica_override o3 WHERE o3.file_id=f.id "
                    "  AND (o3.tematica IS NULL OR TRIM(o3.tematica)='')) "
                    "OR (NOT EXISTS(SELECT 1 FROM file_tematica_override o4 WHERE o4.file_id=f.id) "
                    "    AND NOT EXISTS(SELECT 1 FROM analyses a3 WHERE a3.file_id=f.id "
                    "      AND a3.category IS NOT NULL AND TRIM(a3.category)!='')))"
                )
            else:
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
            where.append("f.id IN (SELECT af.file_id FROM album_files af WHERE af.album_id=?)")
            args.append(int(f["album_id"]))
        if f.get("persona_id"):
            where.append(
                "f.id IN (SELECT fl.file_id FROM face_links fl "
                "WHERE fl.person_id=? AND fl.state!='rejected')"
            )
            args.append(int(f["persona_id"]))
        if f.get("solo_sin_revisar"):
            # Modo etiquetar: oculta archivos ya confirmados, etiquetados manualmente
            # en temática (override no vacío) o con rostro aceptado manualmente.
            where.append(
                "f.id NOT IN (SELECT r.file_id FROM file_revisado r) "
                "AND f.id NOT IN (SELECT o5.file_id FROM file_tematica_override o5 WHERE o5.tematica IS NOT NULL AND TRIM(o5.tematica) != '') "
                "AND f.id NOT IN (SELECT fl5.file_id FROM face_links fl5 WHERE fl5.state='accepted' AND fl5.person_id IS NOT NULL)"
            )
        if f.get("favorito"):
            where.append("f.favorite=1")
        if f.get("video"):
            where.append("f.is_video=1")
        if f.get("imagen"):
            where.append("f.is_video=0")
        if f.get("carpeta"):
            carp_raw = str(f["carpeta"]).strip().rstrip("\\/")
            if carp_raw:
                d_norm = os.path.normcase(carp_raw)
                if f.get("carpeta_recursiva"):
                    esc_d = d_norm.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                    pref_bs = esc_d + "\\\\"
                    pref_sl = esc_d + "/"
                    where.append("(f.dir_path = ? OR f.dir_path LIKE ? ESCAPE '\\' OR f.dir_path LIKE ? ESCAPE '\\')")
                    args += [d_norm, pref_bs + "%", pref_sl + "%"]
                else:
                    where.append("f.dir_path = ?")
                    args.append(d_norm)
        return where, args

    def listar_ids(self, filtros=None) -> dict:
        """Devuelve TODOS los file_id activos que coinciden con `filtros`.

        Permite que «Seleccionar todo» en la barra flotante seleccione todos
        los elementos coincidentes del filtro actual, no solo los 120 visibles.
        """
        f = filtros or {}
        where, args = self._construir_filtros_listar(f)
        with self._cat() as cat:
            if f.get("carpeta"):
                cat.ensure_dir_paths()
            rows = cat.con.execute(
                f"SELECT f.id FROM files f WHERE {' AND '.join(where)}",
                args,
            ).fetchall()
        ids = [int(r[0]) for r in rows]
        return {"ok": True, "ids": ids, "total": len(ids)}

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
            # Fase 5.3 + R01: agrupa por temática efectiva (override > analyses.category)
            # y dentro de cada temática ordena fotos y vídeos juntos por similitud
            # visual (DINOv2 -> CLIP perezoso -> mtime DESC). El orden de ids se
            # cachea por (filtros, huella del catálogo) para que las páginas 2..N
            # cuesten O(página) en vez de reordenar todo el catálogo en cada clic.
            filtros_key = tuple(sorted(
                (k, v) for k, v in f.items() if k not in ("limite", "offset", "omitir_total")
            ))
            with self._cat() as cat:
                data_ver = int(cat.con.execute("PRAGMA data_version").fetchone()[0])
                fast_key = (filtros_key, data_ver, self._gen_cat, self._gen_emb)
                cached = self._tematica_orden_cache
                if cached is not None and len(cached) == 3 and cached[2] == fast_key:
                    ids_ordenados = cached[1]
                    total = len(ids_ordenados)
                    if total == 0:
                        return {"items": [], "total": 0}
                else:
                    st_files = cat.con.execute(
                        f"SELECT COUNT(*) n, COALESCE(MAX(f.id), 0) mx FROM files f WHERE {' AND '.join(where)}",
                        args,
                    ).fetchone()
                    total = int(st_files["n"])
                    if total == 0:
                        self._tematica_orden_cache = (None, [], fast_key)
                        return {"items": [], "total": 0}
                    st_meta = cat.con.execute(
                        "SELECT "
                        "(SELECT COUNT(*) FROM file_tematica_override) n_ov, "
                        "(SELECT COALESCE(MAX(updated_at), 0) FROM file_tematica_override) mx_ov, "
                        "(SELECT COUNT(*) FROM analyses) n_an, "
                        "(SELECT COALESCE(MAX(analyzed_at), 0) FROM analyses) mx_an, "
                        "(SELECT COUNT(*) FROM embeddings WHERE kind IN ('dino','clip')) n_em"
                    ).fetchone()
                    cache_key = (
                        filtros_key,
                        data_ver,
                        total,
                        int(st_files["mx"]),
                        int(st_meta["n_ov"]),
                        float(st_meta["mx_ov"]),
                        int(st_meta["n_an"]),
                        float(st_meta["mx_an"]),
                        int(st_meta["n_em"]),
                        self._gen_emb,
                    )
                    if cached is not None and cached[0] == cache_key:
                        ids_ordenados = cached[1]
                        self._tematica_orden_cache = (cache_key, ids_ordenados, fast_key)
                    else:
                        # Solo id y temática efectiva siguiendo el índice `mtime DESC, id DESC`
                        # (sin temp B-Tree ni LEFT JOIN custom_tematicas por cada fila de 100k+).
                        # Luego ordenamos en Python las ~20-100 claves únicas de temática.
                        q_busq = str(f.get("q") or "").strip().lower()
                        try:
                            custom_set = {
                                str(r["name"] or "").strip().lower()
                                for r in cat.con.execute("SELECT name FROM custom_tematicas").fetchall()
                                if r["name"]
                            }
                        except sqlite3.Error:
                            custom_set = set()
                        sql_ids = (
                            f"SELECT f.id, {_TEMATICA_EXPR} AS tematica "
                            f"FROM files f "
                            f"LEFT JOIN analyses a ON a.file_id=f.id "
                            f"LEFT JOIN file_tematica_override o ON o.file_id=f.id "
                            f"WHERE {' AND '.join(where)} ORDER BY f.mtime DESC, f.id DESC"
                        )
                        rows_light = cat.con.execute(sql_ids, args).fetchall()
                        grupos: dict[str, list[int]] = {}
                        for r in rows_light:
                            clave = (r["tematica"] or "").strip()
                            g = grupos.get(clave)
                            if g is None:
                                grupos[clave] = [int(r["id"])]
                            else:
                                g.append(int(r["id"]))

                        def _prio_tema(cl: str) -> tuple[int, str]:
                            cl_low = cl.lower()
                            if not cl:
                                return (4 if q_busq else 2, "")
                            if q_busq:
                                if cl_low == q_busq:
                                    return (0, cl_low)
                                if q_busq in cl_low:
                                    return (1, cl_low)
                                return (2 if cl_low in custom_set else 3, cl_low)
                            return (0 if cl_low in custom_set else 1, cl_low)

                        orden_claves = sorted(grupos.keys(), key=_prio_tema)
                        # Solo ordenar por similitud O(N^2) en grupos pequeños/medianos (<= 400)
                        # y acotar la carga total de embeddings (<= 6.000) para no colgar
                        # bibliotecas de 100k+ archivos donde un tema puede tener 20.000+ fotos.
                        _MAX_SIM_GRUPO = 400
                        _MAX_SIM_TOTAL = 6000
                        ids_sim: list[int] = []
                        claves_sim: set[str] = set()
                        for cl in orden_claves:
                            g_ids = grupos[cl]
                            if 2 < len(g_ids) <= _MAX_SIM_GRUPO and len(ids_sim) + len(g_ids) <= _MAX_SIM_TOTAL:
                                ids_sim.extend(g_ids)
                                claves_sim.add(cl)
                        emb_dino = cat.embedding_lote(ids_sim, "dino") if ids_sim else {}
                        # CLIP perezoso (R01): solo para grupos candidatos con <2 embeddings DINOv2
                        ids_clip_nec = []
                        for clave in orden_claves:
                            if clave not in claves_sim:
                                continue
                            g_ids = grupos[clave]
                            n_dino = sum(1 for fid in g_ids if fid in emb_dino)
                            if n_dino < 2:
                                ids_clip_nec.extend(g_ids)
                        emb_clip = cat.embedding_lote(ids_clip_nec, "clip") if ids_clip_nec else {}
                        from ..engines.similarity import order_by_similarity
                        ids_ordenados = []
                        for clave in orden_claves:
                            g_ids = grupos[clave]
                            if clave in claves_sim:
                                embs = {fid: emb_dino[fid] for fid in g_ids if fid in emb_dino}
                                if len(embs) < 2:
                                    embs = {fid: emb_clip[fid] for fid in g_ids if fid in emb_clip}
                                ids_ordenados.extend(order_by_similarity(g_ids, embs))
                            else:
                                ids_ordenados.extend(g_ids)
                        self._tematica_orden_cache = (cache_key, ids_ordenados, fast_key)

                page_ids = ids_ordenados[offset:offset + limite]
                if not page_ids:
                    return {"items": [], "total": total}
                ph = ",".join("?" * len(page_ids))
                rows_page = cat.con.execute(
                    f"SELECT f.*, a.category, {_TEMATICA_EXPR} AS tematica, "
                    f"a.decision, a.reasons, a.top3, a.auto_tags, a.quality, a.n_faces, a.analyzed_at "
                    f"FROM files f "
                    f"LEFT JOIN analyses a ON a.file_id=f.id "
                    f"LEFT JOIN file_tematica_override o ON o.file_id=f.id "
                    f"WHERE f.id IN ({ph})",
                    page_ids,
                ).fetchall()
                por_id = {int(r["id"]): r for r in rows_page}
                pagina = [por_id[fid] for fid in page_ids if fid in por_id]
                if self._media is not None:
                    self._media.precalentar_filas(pagina)
                items = [self._item(cat, r) for r in pagina]
                self._anotar_lote(cat, items)
            return {"items": items, "total": total}

        # Paginación por cursor keyset O(log N) cuando el frontend pasa el último
        # elemento visto (constante ~3 ms incluso en la foto #60.000 en vez de
        # recorrer y descartar 60.000 filas con OFFSET).
        cursor = f.get("cursor") if isinstance(f.get("cursor"), dict) else None
        where_page = list(where)
        args_page = list(args)
        usar_cursor = False
        if (
            cursor is not None
            and offset > 0
            and not f.get("papelera")
            and cursor.get("id") is not None
            and cursor.get("val") is not None
        ):
            cid = int(cursor["id"])
            cval = cursor["val"]
            if orden_clave == "recientes":
                where_page.append("(f.mtime < ? OR (f.mtime = ? AND f.id < ?))")
                args_page.extend([float(cval), float(cval), cid])
                usar_cursor = True
            elif orden_clave == "antiguas":
                where_page.append("(f.mtime > ? OR (f.mtime = ? AND f.id > ?))")
                args_page.extend([float(cval), float(cval), cid])
                usar_cursor = True
            elif orden_clave == "anadidos":
                where_page.append("(f.added_at < ? OR (f.added_at = ? AND f.id < ?))")
                args_page.extend([float(cval), float(cval), cid])
                usar_cursor = True
            elif orden_clave == "peso":
                iv = int(cval)
                where_page.append("(COALESCE(f.size, 0) < ? OR (COALESCE(f.size, 0) = ? AND f.id < ?))")
                args_page.extend([iv, iv, cid])
                usar_cursor = True
            elif orden_clave == "peso_asc":
                iv = int(cval)
                where_page.append("(COALESCE(f.size, 0) > ? OR (COALESCE(f.size, 0) = ? AND f.id > ?))")
                args_page.extend([iv, iv, cid])
                usar_cursor = True

        # Caché rápida para la 1ª página por defecto de la galería (precalentada al arrancar)
        es_p0_cacheable = (
            offset == 0
            and len(where) == 1
            and where[0] == "f.in_trash = ?"
            and not f.get("papelera")
            and not f.get("carpeta")
            and not f.get("q")
            and orden_clave in ("recientes", "anadidos", "peso")
        )
        # Deferred join: paginar primero solo `f.id` sobre índices de `files` y
        # luego unir `analyses` y `file_tematica_override` únicamente para los
        # 120-240 ids de la página (evita unir decenas de miles de filas descartadas).
        with self._cat() as cat:
            firma_p0 = None
            if es_p0_cacheable:
                firma_p0 = (self._cat_firma_rapida(cat), orden_clave, limite)
                p0c = self._listar_p0_cache
                if p0c is not None and p0c[0] == firma_p0:
                    return p0c[1]
            if f.get("carpeta"):
                cat.ensure_dir_paths()
            if f.get("omitir_total") and offset > 0:
                total = None
            else:
                total = int(cat.con.execute(count_sql, args).fetchone()["n"])
            if usar_cursor:
                id_rows = cat.con.execute(
                    f"SELECT f.id FROM files f WHERE {' AND '.join(where_page)} ORDER BY {orden} LIMIT ?",
                    args_page + [limite],
                ).fetchall()
            else:
                id_rows = cat.con.execute(
                    f"SELECT f.id FROM files f WHERE {' AND '.join(where)} ORDER BY {orden} LIMIT ? OFFSET ?",
                    args + [limite, offset],
                ).fetchall()
            page_ids = [int(r["id"]) for r in id_rows]
            if not page_ids:
                res_vacio = {"items": [], "total": 0 if total is None else total}
                if firma_p0 is not None:
                    self._listar_p0_cache = (firma_p0, res_vacio)
                return res_vacio
            ph = ",".join("?" * len(page_ids))
            rows_raw = cat.con.execute(
                f"SELECT f.*, a.category, {_TEMATICA_EXPR} AS tematica, "
                f"a.decision, a.reasons, a.top3, a.auto_tags, "
                f"a.quality, a.n_faces, a.analyzed_at FROM files f "
                f"LEFT JOIN analyses a ON a.file_id=f.id "
                f"LEFT JOIN file_tematica_override o ON o.file_id=f.id "
                f"WHERE f.id IN ({ph})",
                page_ids,
            ).fetchall()
            por_id = {int(r["id"]): r for r in rows_raw}
            rows = [por_id[fid] for fid in page_ids if fid in por_id]
            if self._media is not None:
                self._media.precalentar_filas(rows)
            items = [self._item(cat, r) for r in rows]
            self._anotar_lote(cat, items)
            res = {"items": items, "total": total}
            if firma_p0 is not None:
                self._listar_p0_cache = (firma_p0, res)
            return res

    def _item(self, cat: Catalog, r) -> dict:
        claves = r.keys()
        cat_ef = r["tematica"] if "tematica" in claves else (r["category"] if "category" in claves else None)
        return {
            "id": int(r["id"]), "nombre": Path(r["path"]).name, "ruta": r["path"],
            "mtime": r["mtime"], "trash_at": r["trash_at"], "added_at": r["added_at"],
            "peso": int(r["size"]) if ("size" in claves and r["size"] is not None) else 0,
            "video": bool(r["is_video"]), "favorito": bool(r["favorite"]),
            # B01: marca «+18» por archivo (solo presentación). Defensivo con fixtures viejos.
            "blur18": bool(r["blur18"]) if "blur18" in claves else False,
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
        mapa = self._dups_mapa(solo_cache=True)
        if mapa:
            for it in items:
                info_dup = mapa.get(it["id"])
                if info_dup is not None:
                    it["dup"] = info_dup

    def facetas(self) -> dict:
        with self._cat() as cat:
            firma = self._cat_firma_rapida(cat)
            cache = self._facetas_cache
            if cache is not None and len(cache) == 3 and cache[2] == firma:
                return cache[1]
            st = cat.con.execute(
                "SELECT "
                "(SELECT COUNT(*) FROM files) n_f, "
                "(SELECT COALESCE(SUM(in_trash), 0) FROM files) n_tr, "
                "(SELECT COALESCE(MAX(id), 0) FROM files) mx_f, "
                "(SELECT COUNT(*) FROM analyses) n_an, "
                "(SELECT COUNT(*) FROM file_tematica_override) n_ov, "
                "(SELECT COALESCE(MAX(updated_at), 0) FROM file_tematica_override) mx_ov, "
                "(SELECT COUNT(*) FROM tags) n_tg, "
                "(SELECT COUNT(*) FROM persons) n_pe"
            ).fetchone()
            ocultar_b18 = self._blur18_ocultar_activo()
            clave = (
                int(st["n_f"]), int(st["n_tr"]), int(st["mx_f"]),
                int(st["n_an"]), int(st["n_ov"]), float(st["mx_ov"]),
                int(st["n_tg"]), int(st["n_pe"]), ocultar_b18,
            )
            if cache is not None and cache[0] == clave:
                self._facetas_cache = (clave, cache[1], firma)
                return cache[1]
            out = {"categorias": [], "etiquetas": [], "personas": []}
            # Consulta rápida sobre `analyses` + `file_tematica_override` en vez de
            # escanear 120k+ filas de `files` con doble LEFT JOIN en cada refresco.
            conteos: dict[str, int] = {}
            # Camino rápido solo-índice (idx_analyses_category): resta únicamente
            # papelera, overrides y (si está activo) archivos ocultos +18.
            for r in cat.con.execute(
                "SELECT a.category AS c, COUNT(*) n FROM analyses a "
                "WHERE a.category IS NOT NULL AND a.category != '' "
                "GROUP BY a.category"
            ):
                c_txt = (r["c"] or "").strip()
                if c_txt:
                    conteos[c_txt] = conteos.get(c_txt, 0) + int(r["n"])
            if int(st["n_tr"]) > 0 or ocultar_b18:
                cond_excl = "f.in_trash=1 OR COALESCE(f.blur18, 0)!=0" if ocultar_b18 else "f.in_trash=1"
                for r in cat.con.execute(
                    "SELECT a.category AS c, COUNT(*) n FROM files f "
                    "JOIN analyses a ON a.file_id=f.id "
                    f"WHERE ({cond_excl}) AND a.category IS NOT NULL AND a.category != '' "
                    "GROUP BY a.category"
                ):
                    c_txt = (r["c"] or "").strip()
                    if c_txt:
                        conteos[c_txt] = max(0, conteos.get(c_txt, 0) - int(r["n"]))
            if int(st["n_ov"]) > 0:
                vis_f = "f.in_trash=0 AND COALESCE(f.blur18, 0)=0" if ocultar_b18 else "f.in_trash=0"
                for r in cat.con.execute(
                    "SELECT a.category AS c, COUNT(*) n FROM file_tematica_override o "
                    f"JOIN files f ON f.id=o.file_id AND {vis_f} "
                    "JOIN analyses a ON a.file_id=o.file_id "
                    "WHERE a.category IS NOT NULL AND a.category != '' "
                    "GROUP BY a.category"
                ):
                    c_txt = (r["c"] or "").strip()
                    if c_txt:
                        conteos[c_txt] = max(0, conteos.get(c_txt, 0) - int(r["n"]))
                for r in cat.con.execute(
                    "SELECT o.tematica AS c, COUNT(*) n FROM file_tematica_override o "
                    f"JOIN files f ON f.id=o.file_id AND {vis_f} "
                    "WHERE o.tematica IS NOT NULL AND TRIM(o.tematica) != '' "
                    "GROUP BY o.tematica"
                ):
                    c_txt = (r["c"] or "").strip()
                    if c_txt:
                        conteos[c_txt] = conteos.get(c_txt, 0) + int(r["n"])
            top_cats = sorted(((c, n) for c, n in conteos.items() if n > 0), key=lambda kv: (-kv[1], kv[0].casefold()))[:12]
            out["categorias"] = [{"nombre": c, "n": n} for c, n in top_cats]
            if int(st["n_tg"]) > 0:
                vis_f_tg = "f.in_trash=0 AND COALESCE(f.blur18, 0)=0" if ocultar_b18 else "f.in_trash=0"
                for r in cat.con.execute(
                        "SELECT t.id, t.name, t.kind, COUNT(f.id) n FROM tags t "
                        "LEFT JOIN file_tags ft ON ft.tag_id=t.id "
                        f"LEFT JOIN files f ON f.id=ft.file_id AND {vis_f_tg} "
                        "GROUP BY t.id ORDER BY n DESC, t.name COLLATE NOCASE LIMIT 12"):
                    out["etiquetas"].append({"id": int(r["id"]), "nombre": r["name"],
                                             "tipo": r["kind"], "n": int(r["n"])})
            # Solo top 12 personas (evita serializar ~1 MB con miles de personas al arrancar).
            # Si no hay nada en papelera ni ocultos +18, omitir el JOIN con `files` (4,8× más rápido).
            if int(st["n_pe"]) > 0:
                if int(st["n_tr"]) == 0 and not ocultar_b18:
                    sql_pers_fac = (
                        "SELECT fl.person_id AS id, p.name, COUNT(DISTINCT fl.file_id) AS n "
                        "FROM face_links fl "
                        "JOIN persons p ON p.id=fl.person_id "
                        "WHERE fl.person_id IS NOT NULL AND fl.state != 'rejected' "
                        "GROUP BY fl.person_id "
                        "ORDER BY (p.name IS NULL) ASC, n DESC, fl.person_id ASC "
                        "LIMIT 12"
                    )
                else:
                    vis_f_p = "f.in_trash=0 AND COALESCE(f.blur18, 0)=0" if ocultar_b18 else "f.in_trash=0"
                    sql_pers_fac = (
                        "SELECT p.id, p.name, COUNT(DISTINCT fl.file_id) AS n "
                        "FROM persons p "
                        "JOIN face_links fl ON fl.person_id=p.id AND fl.state != 'rejected' "
                        f"JOIN files f ON f.id=fl.file_id AND {vis_f_p} "
                        "GROUP BY p.id "
                        "ORDER BY (p.name IS NULL) ASC, n DESC, p.id ASC "
                        "LIMIT 12"
                    )
                for r in cat.con.execute(sql_pers_fac):
                    pid_i = int(r["id"])
                    out["personas"].append({
                        "id": pid_i,
                        "nombre": r["name"] or f"Persona {pid_i}",
                        "nombrada": r["name"] is not None,
                        "n": int(r["n"]),
                    })
            self._facetas_cache = (clave, out, firma)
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
                # reutilizando la sonda single-flight de `_vcache` (evita importar
                # PyTorch/core.organize y comparte lectura con `video_src`).
                info_v = self._vcache.sondar(Path(r["path"]))
                if info_v and info_v.get("w") and info_v.get("h"):
                    w2, h2 = int(info_v["w"]), int(info_v["h"])
                    dur2 = (float(info_v["duracion_ms"]) / 1000.0) if info_v.get("duracion_ms") else None
                else:
                    w2, h2, dur2 = _video_dims(Path(r["path"]))
                if w2:
                    cat.con.execute(
                        "UPDATE files SET width=?, height=?, duration=COALESCE(duration, ?) "
                        "WHERE id=?", (w2, h2, dur2, fid))
                    cat.con.commit()
                    r = _q()
            elif not r["is_video"]:
                # Imágenes nuevas sin dimensiones o cuyo archivo cambió en disco: backfill
                # ligero sin decodificar píxeles para mostrar dimensiones reales y alinear
                # el trazado manual de recuadros faciales.
                necesita_dims = not r["width"] or not r["height"]
                if not necesita_dims:
                    try:
                        st_cur = Path(r["path"]).stat()
                        if (r["size"] is None
                                or int(st_cur.st_size) != int(r["size"])
                                or (r["mtime"] is not None and abs(st_cur.st_mtime - float(r["mtime"])) > 0.001)):
                            necesita_dims = True
                    except OSError:
                        pass
                if necesita_dims:
                    w2, h2 = _imagen_dims(Path(r["path"]))
                    if w2 and h2 and (w2 != r["width"] or h2 != r["height"]):
                        cat.con.execute(
                            "UPDATE files SET width=?, height=? WHERE id=?",
                            (w2, h2, fid),
                        )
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
            # Los vínculos automáticos requieren huella vigente; los aceptados manualmente
            # se muestran siempre mientras el archivo exista sin haberse modificado.
            links_visibles = links if vigente is True else (
                [l for l in links if l["state"] == "accepted"] if vigente is not False else []
            )
            nombres_pers: dict[int, str] = {}

            def _nombre_pers(pid_val: int) -> str:
                if pid_val not in nombres_pers:
                    fila_p = cat.con.execute("SELECT name FROM persons WHERE id=?", (pid_val,)).fetchone()
                    nombres_pers[pid_val] = (
                        fila_p["name"] if fila_p and fila_p["name"] else f"Persona {pid_val}"
                    )
                return nombres_pers[pid_val]

            for l in links_visibles:
                nombre_persona = _nombre_pers(int(l["person_id"])) if l["person_id"] is not None else None
                caras.append({"link_id": int(l["id"]), "bbox": json.loads(l["bbox"]),
                              "state": l["state"], "persona_id": l["person_id"],
                              "persona": nombre_persona,
                              # time_ms >= 0: detección de vídeo (el visor usa el
                              # tiempo para saltar al fotograma del rostro).
                              "time_ms": int(l["time_ms"]) if "time_ms" in l.keys() else -1})

            # Personas asociadas al archivo aunque los recuadros antiguos se oculten por
            # modificación en disco (nunca proyecta cajas viejas, pero evita mentir con
            # «Sin personas asociadas todavía» cuando el archivo pertenece a una persona).
            asoc_map: dict[int, dict] = {}
            for l in links:
                if l["state"] == "rejected" or l["person_id"] is None:
                    continue
                pid_i = int(l["person_id"])
                if pid_i not in asoc_map:
                    asoc_map[pid_i] = {
                        "persona_id": pid_i,
                        "persona": _nombre_pers(pid_i),
                        "n_rostros": 0,
                        "requiere_revision": bool(vigente is not True),
                    }
                asoc_map[pid_i]["n_rostros"] += 1
            personas_asociadas = list(asoc_map.values())
            if r["is_video"]:
                # Fase 4.1: póster SOLO de la caché de miniaturas. Generarlo
                # para un vídeo extrae un fotograma con cv2 y bloquea el
                # detalle; sin entrada cacheada, el <video preload="metadata">
                # pinta su primer fotograma por su cuenta.
                grande = thumbs.data_uri_cache(r["path"], fid, r["mtime"], 1280,
                                               self._dir_thumbs(), es_video=True)
            else:
                es_extrema = thumbs.es_proporcion_extrema(r["width"], r["height"], 2.2)
                grande = None
                if es_extrema and os.path.isfile(str(r["path"] or "")):
                    try:
                        base_img = self._servidor_media().url_imagenes
                        if base_img:
                            grande = f"{base_img}{fid}?m={int(r['mtime'] or 0)}"
                    except Exception:
                        grande = None
                if grande is None:
                    grande = thumbs.data_uri(r["path"], fid, r["mtime"], 1280,
                                             self._dir_thumbs(), es_video=False,
                                             preservar_ancho=es_extrema)
            similar = self._similares(cat, fid)
            quality = json.loads(r["quality"]) if r["quality"] else {}
        # Fase 4.1: el visor decide la fuente con video_src() (extensión +
        # códec) y el flujo HLS progresivo (Fase 4); puede_reproducir() ya no
        # se llama aquí: sondeaba el códec y bloqueaba la apertura del detalle.
        video_src = None
        reproducible = None

        return {"ok": True, "item": item, "grande": grande, "caras": caras,
                "personas_asociadas": personas_asociadas,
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
