"""Servidor remoto de Saturn (cliente-servidor multidispositivo en red local o VPN).

Permite abrir Saturn desde cualquier otro dispositivo (navegador web en móvil,
tablet, portátil u otro PC, o desde otra instancia de escritorio de Saturn) para:
- Ver y navegar la galería, carpetas Rust, personas, álbumes, duplicados y papelera.
- Realizar todas las modificaciones sobre el catálogo y carpetas vinculadas del servidor.
- Aprovechar los recursos del transmisor (GPU CUDA, NVENC, SigLIP 2, DINOv2,
  buffalo_l, Real-ESRGAN, 4x-UltraSharp, SeedVR2) para vídeo e IA.

Seguridad:
- Apagado por defecto hasta que el usuario lo active en Ajustes o con ``--server``.
- Autenticación obligatoria por PIN/clave + cookie HttpOnly o Bearer token.
- Protección anti fuerza bruta por IP en ``/_auth/login``.
- Bloqueo de acciones exclusivamente locales del escritorio del servidor
  (diálogos Win32, abrir Explorador, cambiar archivo SQLite, apagar servidor).
- Borrado permanente en disco desde clientes remotos desactivado por defecto
  (configurable en Ajustes del servidor).
"""
from __future__ import annotations

import hashlib
import http.cookies
import json
import logging
import mimetypes
import os
import re
import secrets
import socket
import ssl
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any

from ..core.registrar import IMAGE_EXTS, VIDEO_EXTS, _leer_meta_rapida
from .media_server import _Handler as _MediaHandler
from .media_server import _MediaHTTPServer

_log = logging.getLogger("visionai.gui_web.saturn_server")

WEB_DIR = Path(__file__).resolve().parent / "web"

#: Métodos que NUNCA pueden invocarse desde un cliente remoto (control del servidor o SO local).
METODOS_SOLO_LOCAL = frozenset({
    "cerrar",
    "usar_catalogo",
    "crear_catalogo",
    "temas_abrir_carpeta",
    "elegir_carpeta",
    "elegir_catalogo",
    "abrir_archivo",
    "mostrar_en_carpeta",
    "servidor_estado",
    "servidor_revelar_clave",
    "servidor_iniciar",
    "servidor_detener",
    "servidor_configurar",
    "servidor_regenerar_clave",
    "servidor_generar_cert_tls",
    "servidor_cerrar_sesiones",
    "servidor_expulsar_sesion",
    "servidor_regla_firewall",
    "remoto_perfiles",
    "remoto_guardar_perfil",
    "remoto_eliminar_perfil",
    "remoto_probar",
})

#: Métodos de ventana Win32 del escritorio local: inofensivos en remoto (no-op).
METODOS_CHROME_NOOP = frozenset({
    "pintar_titulo",
    "aplicar_icono",
    "hyperglass_activar",
    "hyperglass_look",
    "hyperglass_lens",
    "hyperglass_estado",
    "ventana_arrastrar",
    "ventana_redimensionar_nativo",
    "ventana_redimensionar",
    "ventana_minimizar",
    "ventana_alternar_maximizar",
    "ventana_cerrar",
})

#: Métodos de borrado físico en disco (requieren permiso explícito del servidor).
METODOS_BORRADO_DISCO = frozenset({
    "papelera_borrar",
    "papelera_vaciar_tarea",
})

#: Métodos permitidos en modo solo lectura (sin modificaciones ni lanzamiento de IA).
METODOS_SOLO_LECTURA = frozenset({
    "estado",
    "listar",
    "listar_ids",
    "buscar_semantica",
    "facetas",
    "detalle",
    "miniaturas",
    "thumbs_base",
    "video_src",
    "video_stream_url",
    "video_preparar",
    "video_estado_transcod",
    "video_hls_preparar",
    "video_hls_estado",
    "video_hls_url",
    "video_cancelar",
    "video_tamano_cache",
    "caches_tamano",
    "personas_lista",
    "persona_detalle",
    "albums_lista",
    "album_ids",
    "etiquetas_lista",
    "etiquetas_sugeridas",
    "sugerencias_biblioteca",
    "galeria_indice_tematicas",
    "carpetas_contenido",
    "carpeta_ids",
    "carpetas_vinculadas",
    "carpetas_subcarpetas",
    "listar_unidades",
    "duplicados",
    "dups_excepciones",
    "informe",
    "temas_lista",
    "hardware_info",
    "progreso",
    "mejora_info",
    "mejora_cola",
    "papelera_estado_vaciado",
    "mejora_archivos_info",
    "mejora_preview_estado",
    "gestor_raices",
    "gestor_listar",
    "gestor_huella",
    "gestor_detalle",
    "gestor_destinos_vinculados",
    "papelera_instantanea",
    "sincronizar_estado",
})

_STATIC_MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
}

_COOKIE_NAME = "saturn_session"
_SESSION_TTL = 30 * 86400  # 30 días
_MAX_SESSIONS = 64
_LOGIN_WINDOW_S = 60.0
_LOGIN_MAX_FAILS = 8
_MAX_BODY_BYTES = 16 * 1024 * 1024  # 16 MiB máx por petición JSON-RPC
_MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB máx por archivo multimedia subido
_UPLOAD_EXTS = frozenset(IMAGE_EXTS | VIDEO_EXTS)


def detectar_ips_red() -> list[dict[str, str]]:
    """Detecta las direcciones IPv4 activas de red local (LAN/Wi-Fi) y VPN (p. ej. Tailscale)."""
    vistas: list[tuple[int, str, str]] = []
    ya: set[str] = set()

    def _clasificar(ip: str, prio_extra: int = 0) -> None:
        ip = (ip or "").strip()
        if not ip or ip in ya or ip.startswith("127.") or ip.startswith("169.254.") or ip == "0.0.0.0":
            return
        partes = ip.split(".")
        if len(partes) != 4:
            return
        try:
            a, b = int(partes[0]), int(partes[1])
        except ValueError:
            return
        ya.add(ip)
        if a == 100 and 64 <= b <= 127:
            vistas.append((20 + prio_extra, ip, "Tailscale / VPN"))
        elif a == 192 and b == 168:
            vistas.append((0 + prio_extra, ip, "Red local (Wi-Fi / LAN)"))
        elif a == 10:
            vistas.append((5 + prio_extra, ip, "Red local"))
        elif a == 172 and 16 <= b <= 31:
            vistas.append((8 + prio_extra, ip, "Red local"))
        else:
            vistas.append((30 + prio_extra, ip, "Red"))

    # 1) Ruta IP primaria real (socket UDP sin enviar paquetes)
    for destino in (("192.168.1.1", 80), ("10.255.255.255", 1), ("8.8.8.8", 80)):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.connect(destino)
                _clasificar(s.getsockname()[0], prio_extra=-2)
            finally:
                s.close()
        except OSError:
            pass

    # 2) Todas las interfaces IPv4 del host
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            _clasificar(info[4][0], prio_extra=0)
    except OSError:
        pass

    vistas.sort(key=lambda x: (x[0], x[1]))
    return [{"ip": ip, "tipo": tipo} for _, ip, tipo in vistas]


def _resumir_ua(ua: str) -> str:
    s = str(ua or "")
    low = s.lower()
    if "saturn-mac" in low:
        return "Saturn Mac"
    if "saturn-desktop" in low:
        return "Saturn Escritorio"
    nav = ""
    if "edga" in low or "edgios" in low or "edg/" in low:
        nav = "Edge"
    elif "firefox" in low or "fxios" in low:
        nav = "Firefox"
    elif "samsungbrowser" in low:
        nav = "Samsung Internet"
    elif "opr/" in low or "opera" in low:
        nav = "Opera"
    elif "chrome" in low or "crios" in low:
        nav = "Chrome"
    elif "safari" in low:
        nav = "Safari"
    so = "Navegador web"
    if "iphone" in low:
        so = "iPhone"
    elif "ipad" in low:
        so = "iPad"
    elif "android" in low:
        so = "Android"
    elif "macintosh" in low or "mac os" in low:
        so = "Mac"
    elif "windows" in low:
        so = "PC Windows"
    elif "linux" in low:
        so = "Linux"
    return f"{so} ({nav})" if (nav and so != "Navegador web") else (nav or so)


def _reescribir_urls(
    obj: Any,
    pref_viejo: str,
    pref_nuevo: str,
    tok_viejo: str = "",
    tok_nuevo: str = "",
) -> Any:
    """Reescribe recursivamente URLs loopback (`http://127.0.0.1:<p>/`) hacia el servidor
    remoto y sustituye el token local por el token de medios propio de la sesión remota."""
    if not pref_viejo and not (tok_viejo and tok_nuevo):
        return obj
    if isinstance(obj, str):
        s = obj.replace(pref_viejo, pref_nuevo) if (pref_viejo and pref_viejo in obj) else obj
        if tok_viejo and tok_nuevo and tok_viejo in s:
            s = s.replace(tok_viejo, tok_nuevo)
        return s
    if isinstance(obj, list):
        return [_reescribir_urls(x, pref_viejo, pref_nuevo, tok_viejo, tok_nuevo) for x in obj]
    if isinstance(obj, dict):
        return {k: _reescribir_urls(v, pref_viejo, pref_nuevo, tok_viejo, tok_nuevo) for k, v in obj.items()}
    return obj


class _SaturnHandler(_MediaHandler):
    """Handler HTTP unificado: UI estática + Auth + JSON-RPC + Medios/Streaming."""

    server_version = "Saturn-Server/3.1"

    def _origen_cors_permitido(self) -> str | None:
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return "*"
        # Permitir mismo origen, loopback de Saturn Escritorio (127.0.0.1/localhost) o null (WebView)
        if origin == "null" or self._ORIG_LOOPBACK.fullmatch(origin):
            return origin
        host = (self.headers.get("Host") or "").strip().lower()
        if host:
            parsed = urllib.parse.urlparse(origin)
            if (parsed.netloc or "").lower() == host:
                return origin
        return None

    def _enviar_cors(self) -> None:
        allow = self._origen_cors_permitido()
        if allow is None:
            return
        self.send_header("Access-Control-Allow-Origin", allow)
        if allow != "*":
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, HEAD, OPTIONS")
        self.send_header(
            "Access-Control-Allow-Headers",
            "Content-Type, Authorization, X-Saturn-Token, X-Saturn-Client, X-Saturn-Filename, X-Saturn-Folder, Range, If-None-Match",
        )
        self.send_header(
            "Access-Control-Expose-Headers",
            "Content-Length, Content-Range, Accept-Ranges, "
            "X-VisionAI-Codec, X-VisionAI-Start-Ms, X-VisionAI-Duration-Ms",
        )

    def _enviar_json(self, status: int, data: dict, extra_headers: dict[str, str] | None = None) -> None:
        raw = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self._enviar_cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    def _leer_json_body(self) -> dict | None:
        try:
            n = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            return None
        if n <= 0:
            return {}
        if n > _MAX_BODY_BYTES:
            return None
        raw = self.rfile.read(n)
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else None
        except (ValueError, UnicodeDecodeError):
            return None

    def _token_sesion_peticion(self) -> str:
        auth = (self.headers.get("Authorization") or "").strip()
        if auth.lower().startswith("bearer "):
            tok = auth[7:].strip()
            if tok:
                return tok
        hdr = (self.headers.get("X-Saturn-Token") or "").strip()
        if hdr:
            return hdr
        cookie_hdr = self.headers.get("Cookie") or ""
        if cookie_hdr:
            try:
                c = http.cookies.SimpleCookie()
                c.load(cookie_hdr)
                m = c.get(_COOKIE_NAME)
                if m is not None and m.value:
                    return str(m.value).strip()
            except Exception:
                pass
        return ""

    def _sesion_valida(self) -> dict | None:
        tok = self._token_sesion_peticion()
        if not tok:
            return None
        ip = self.client_address[0] if self.client_address else ""
        ua = self.headers.get("User-Agent") or ""
        return self.server.saturn_ctrl.validar_sesion(tok, ip=ip, ua=ua)

    def _prefijo_publico(self) -> str:
        """Devuelve `/` para navegadores del mismo origen o `http://<Host>/` para clientes Saturn de escritorio."""
        es_desktop = (self.headers.get("X-Saturn-Client") or "").strip().lower() == "desktop"
        origin = (self.headers.get("Origin") or "").strip()
        host = (self.headers.get("Host") or "").strip()
        mismo_origen = False
        if origin and host:
            p = urllib.parse.urlparse(origin)
            mismo_origen = (p.netloc or "").lower() == host.lower()
        if es_desktop or (origin and not mismo_origen):
            def_proto = "https" if getattr(self.server.saturn_ctrl, "es_tls", False) else "http"
            proto = (self.headers.get("X-Forwarded-Proto") or def_proto).split(",")[0].strip() or def_proto
            if host:
                return f"{proto}://{host}/"
        return "/"

    def _servir_estatico(self, rel_path: str, cuerpo: bool) -> None:
        rel = urllib.parse.unquote(rel_path).lstrip("/")
        if not rel or rel == "/":
            rel = "index.html"
        web_root = self.server.web_dir.resolve()
        try:
            objetivo = (web_root / rel).resolve()
            objetivo.relative_to(web_root)
        except Exception:
            self.send_error(403, "ruta no permitida")
            return
        if not objetivo.is_file():
            self.send_error(404, "no encontrado")
            return
        ext = objetivo.suffix.lower()
        ctype = _STATIC_MIME.get(ext) or (mimetypes.guess_type(str(objetivo))[0] or "application/octet-stream")
        cache = "no-cache" if ext in (".html", ".js", ".css", ".webmanifest") else "public, max-age=86400"
        if rel == "sw.js":
            try:
                raw = objetivo.read_bytes()
            except OSError:
                self.send_error(404, "no encontrado")
                return
            self.send_response(200)
            self._enviar_cors()
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Service-Worker-Allowed", "/")
            self.end_headers()
            if cuerpo and self.command != "HEAD":
                try:
                    self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass
            return
        self._servir(str(objetivo), ctype, cuerpo=cuerpo, cache=cache)

    def _servir_descarga(self, fid: int, cuerpo: bool) -> None:
        row = self._row(fid)
        if row is None or row["in_trash"]:
            self.send_error(404, "archivo no encontrado")
            return
        ruta = row["path"]
        if not os.path.isfile(ruta):
            self.send_error(404, "el archivo ya no existe en disco")
            return
        nombre = os.path.basename(ruta)
        ctype = mimetypes.guess_type(ruta)[0] or "application/octet-stream"
        try:
            tam = os.path.getsize(ruta)
        except OSError:
            self.send_error(410, "inaccesible")
            return
        self.send_response(200)
        self._enviar_cors()
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(tam))
        self.send_header("Cache-Control", "no-store")
        nom_utf8 = urllib.parse.quote(nombre)
        nom_ascii = nombre.encode("ascii", "ignore").decode("ascii").replace('"', "") or f"saturn_{fid}"
        self.send_header(
            "Content-Disposition",
            f'attachment; filename="{nom_ascii}"; filename*=UTF-8\'\'{nom_utf8}',
        )
        self.end_headers()
        if cuerpo and self.command != "HEAD":
            with open(ruta, "rb") as fh:
                while True:
                    trozo = fh.read(1 << 20)
                    if not trozo:
                        break
                    try:
                        self.wfile.write(trozo)
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                        return

    def _responder(self, cuerpo: bool) -> None:
        if getattr(self.server.saturn_ctrl, "_detenido", False):
            self.close_connection = True
            self.send_error(503, "servidor detenido")
            return
        path = self.path.split("?", 1)[0]

        # 1) Estado de autenticación (público: no filtra datos de la galería)
        if path == "/_auth/status":
            self.close_connection = True
            ctrl = self.server.saturn_ctrl
            ses = self._sesion_valida()
            self._enviar_json(200, {
                "ok": True,
                "autenticado": ses is not None,
                "nombre_servidor": ctrl.nombre,
                "solo_lectura": ctrl.solo_lectura,
                "permite_borrar_disco": ctrl.permite_borrar_disco,
                "puerto": ctrl.puerto_real,
                "transporte": "https" if ctrl.es_tls else "http",
                "version": "3.1.0",
            })
            return

        # 2) Descarga de archivo original (protegida por token por sesión de 256 bits)
        ctrl = self.server.saturn_ctrl
        m = re.fullmatch(r"/download/([A-Za-z0-9_-]+)/(\d+)", path)
        if m and ctrl.validar_media_token(m.group(1)):
            self._servir_descarga(int(m.group(2)), cuerpo)
            return

        # 3) Endpoints de medios/miniaturas/streaming heredados de MediaServer
        # Validados contra el token de medios propio de cada sesión remota (aislado
        # del reproductor local y de otros clientes).
        if path.startswith(("/media/", "/thumb/", "/img/", "/fmthumb/", "/fmmedia/")):
            m_tok = re.match(r"^/(media|thumb|img|fmthumb|fmmedia)/([A-Za-z0-9_-]+)(/.*)?$", path)
            if not m_tok or not ctrl.validar_media_token(m_tok.group(2)):
                self.send_error(404, "no encontrado")
                return
            orig_path = self.path
            qs = ("?" + orig_path.split("?", 1)[1]) if "?" in orig_path else ""
            resto = m_tok.group(3) or ""
            self.path = f"/{m_tok.group(1)}/{self.server.token}{resto}{qs}"
            try:
                super()._responder(cuerpo)
            finally:
                self.path = orig_path
            return

        # 4) Interfaz web estática de Saturn + manifiesto PWA y Service Worker
        if path in ("/", "/manifest.webmanifest", "/sw.js") or path.startswith(("/app.", "/index.html", "/favicon.ico", "/css/", "/js/", "/fonts/", "/assets/", "/textures/", "/vendor/", "/themes/")):
            self._servir_estatico(path, cuerpo)
            return

        self.send_error(404, "no encontrado")

    def do_POST(self) -> None:
        if getattr(self.server.saturn_ctrl, "_detenido", False):
            self.close_connection = True
            self.send_error(503, "servidor detenido")
            return
        path = self.path.split("?", 1)[0]
        ctrl = self.server.saturn_ctrl
        ip = self.client_address[0] if self.client_address else "unknown"

        if path == "/_auth/login":
            body = self._leer_json_body()
            if body is None:
                self._enviar_json(400, {"ok": False, "mensaje": "Cuerpo JSON inválido."})
                return
            clave = str(body.get("clave") or body.get("pin") or "").strip()
            dispositivo = str(body.get("dispositivo") or "").strip() or _resumir_ua(self.headers.get("User-Agent") or "")
            res = ctrl.iniciar_sesion(ip, clave, dispositivo)
            if not res.get("ok"):
                status = 429 if res.get("bloqueado") else 401
                self._enviar_json(status, res)
                return
            tok = res["token"]
            sec_flag = "; Secure" if ctrl.es_tls else ""
            cookie = f"{_COOKIE_NAME}={tok}; Path=/; HttpOnly; SameSite=Lax{sec_flag}; Max-Age={_SESSION_TTL}"
            self._enviar_json(200, res, extra_headers={"Set-Cookie": cookie})
            return

        if path == "/_auth/logout":
            tok = self._token_sesion_peticion()
            if tok:
                ctrl.revocar_sesion(tok)
            sec_flag = "; Secure" if ctrl.es_tls else ""
            cookie = f"{_COOKIE_NAME}=; Path=/; HttpOnly; SameSite=Lax{sec_flag}; Max-Age=0"
            self._enviar_json(200, {"ok": True}, extra_headers={"Set-Cookie": cookie})
            return

        if path == "/_upload":
            ses = self._sesion_valida()
            if ses is None:
                self._enviar_json(401, {"ok": False, "auth_required": True, "mensaje": "Sesión expirada o no autenticada."})
                return
            self._recibir_subida()
            return

        if path.startswith("/_api/"):
            ses = self._sesion_valida()
            if ses is None:
                self._enviar_json(401, {"ok": False, "auth_required": True, "mensaje": "Sesión expirada o no autenticada."})
                return
            metodo = urllib.parse.unquote(path[len("/_api/"):]).strip()
            body = self._leer_json_body()
            if body is None:
                self._enviar_json(400, {"ok": False, "mensaje": "Cuerpo JSON inválido."})
                return
            args = body.get("args", [])
            if not isinstance(args, list):
                self._enviar_json(400, {"ok": False, "mensaje": "`args` debe ser una lista."})
                return
            self._despachar_api(metodo, args, ses)
            return

        self.send_error(404, "no encontrado")

    def _recibir_subida(self) -> None:
        """Recibe una foto o vídeo desde móvil/cliente remoto y lo cataloga al instante."""
        ctrl = self.server.saturn_ctrl
        if ctrl.solo_lectura:
            self._enviar_json(403, {"ok": False, "mensaje": "El servidor Saturn está en modo solo lectura."})
            return
        try:
            total = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            self._enviar_json(400, {"ok": False, "mensaje": "Content-Length inválido."})
            return
        if total <= 0:
            self._enviar_json(400, {"ok": False, "mensaje": "Archivo vacío."})
            return
        if total > _MAX_UPLOAD_BYTES:
            self._enviar_json(413, {"ok": False, "mensaje": "El archivo supera el límite de 2 GB por subida."})
            return

        raw_nom = urllib.parse.unquote(self.headers.get("X-Saturn-Filename") or "").strip()
        nom = Path(raw_nom.replace("\\", "/")).name
        nom = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", nom).strip(" .")
        if not nom:
            self._enviar_json(400, {"ok": False, "mensaje": "Nombre de archivo inválido."})
            return
        ext = Path(nom).suffix.lower()
        if ext not in _UPLOAD_EXTS:
            self._enviar_json(400, {
                "ok": False,
                "mensaje": f"Formato no soportado ({ext or 'sin extensión'}). Solo se admiten fotos y vídeos.",
            })
            return

        carp_hdr = urllib.parse.unquote(self.headers.get("X-Saturn-Folder") or "").strip()
        api = ctrl.api
        with api._cat() as cat:
            vinculadas = [Path(c["ruta"]) for c in cat.list_linked_folders() if c.get("ruta")]
            destino_dir: Path | None = None
            registrar_nueva_raiz = False
            if carp_hdr:
                cand = Path(carp_hdr).resolve()
                dentro = False
                for v in vinculadas:
                    try:
                        cand.relative_to(v.resolve())
                        dentro = True
                        break
                    except Exception:
                        continue
                if not dentro:
                    self._enviar_json(403, {
                        "ok": False,
                        "mensaje": "La carpeta de destino debe estar dentro de una carpeta vinculada del servidor.",
                    })
                    return
                destino_dir = cand
            else:
                for v in vinculadas:
                    if v.is_dir():
                        destino_dir = v / "Subidas_Saturn"
                        break
                if destino_dir is None:
                    destino_dir = (Path(api.salida) / "subidas").resolve()
                    registrar_nueva_raiz = True

            try:
                destino_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                self._enviar_json(500, {"ok": False, "mensaje": f"No se pudo preparar la carpeta de destino: {exc}"})
                return

            stem, suf = Path(nom).stem or "archivo", ext
            destino = destino_dir / f"{stem}{suf}"
            idx = 1
            while destino.exists():
                destino = destino_dir / f"{stem} ({idx}){suf}"
                idx += 1
            tmp_path = destino_dir / f".{destino.name}.{secrets.token_hex(4)}.part"

            escrito = 0
            try:
                with open(tmp_path, "wb") as fh:
                    restante = total
                    while restante > 0:
                        trozo = self.rfile.read(min(1 << 20, restante))
                        if not trozo:
                            raise EOFError("Conexión interrumpida durante la subida.")
                        fh.write(trozo)
                        escrito += len(trozo)
                        restante -= len(trozo)
                os.replace(tmp_path, destino)
            except Exception as exc:
                try:
                    if tmp_path.exists():
                        tmp_path.unlink()
                except OSError:
                    pass
                self._enviar_json(500, {"ok": False, "mensaje": f"Error guardando archivo subido: {exc}"})
                return

            es_vid = ext in VIDEO_EXTS
            w = h = None
            try:
                if not es_vid:
                    _, _, w, h = _leer_meta_rapida(destino)
                else:
                    from ..core.organize import _video_dims
                    w, h = _video_dims(destino)
            except Exception:
                w = h = None
            st = destino.stat()
            if registrar_nueva_raiz:
                cat.register_linked_folder(destino_dir)
            fid = cat.add_file(
                destino,
                is_video=es_vid,
                width=w,
                height=h,
                mtime=st.st_mtime,
                size=st.st_size,
            )

        if hasattr(api, "_invalidar_caches_catalogo"):
            try:
                api._invalidar_caches_catalogo()
            except Exception:
                pass
        api._bytes_cache = None
        api._bytes_extra = {}
        self._enviar_json(200, {
            "ok": True,
            "file_id": int(fid),
            "nombre": destino.name,
            "ruta": str(destino),
            "tamano": int(escrito),
            "video": es_vid,
        })

    def _despachar_api(self, metodo: str, args: list, ses: dict) -> None:
        ctrl = self.server.saturn_ctrl
        if not metodo or metodo.startswith("_"):
            self._enviar_json(403, {"ok": False, "error": "Método no permitido remotamente."})
            return
        if metodo in METODOS_CHROME_NOOP:
            self._enviar_json(200, {"ok": True, "result": {"ok": True, "remoto_noop": True}})
            return
        if metodo in METODOS_SOLO_LOCAL:
            if metodo in ("elegir_carpeta", "elegir_catalogo"):
                msg = "En modo remoto escribe directamente la ruta de la carpeta en el servidor (p. ej. F:\\Fotos)."
            elif metodo in ("abrir_archivo", "mostrar_en_carpeta"):
                msg = "Usa «Descargar» para abrir o guardar este archivo en tu dispositivo remoto."
            else:
                msg = "Esta acción solo está disponible directamente en el equipo servidor."
            self._enviar_json(200, {"ok": True, "result": {"ok": False, "mensaje": msg}})
            return
        if ctrl.solo_lectura and metodo not in METODOS_SOLO_LECTURA:
            self._enviar_json(200, {
                "ok": True,
                "result": {"ok": False, "mensaje": "El servidor Saturn está en modo solo lectura."},
            })
            return
        if metodo in METODOS_BORRADO_DISCO and not ctrl.permite_borrar_disco:
            self._enviar_json(200, {
                "ok": True,
                "result": {
                    "ok": False,
                    "mensaje": "El borrado permanente del disco desde clientes remotos está desactivado en el servidor.",
                },
            })
            return

        api = ctrl.api
        fn = getattr(api, metodo, None)
        if not callable(fn):
            self._enviar_json(404, {"ok": False, "error": f"Método desconocido: {metodo}"})
            return

        try:
            res = fn(*args)
        except Exception as exc:
            _log.exception("Error RPC remoto en %s", metodo)
            self._enviar_json(200, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
            return

        # Reescribir URLs loopback (http://127.0.0.1:<puerto>/) hacia el origen remoto
        # y aislar el token de medios a esta sesión específica (sin exponer el token local).
        pref_loopback = ctrl.prefijo_loopback()
        pref_publico = self._prefijo_publico()
        tok_local = ctrl.token_loopback()
        tok_ses_media = str(ses.get("media_token") or "")
        res = _reescribir_urls(res, pref_loopback, pref_publico, tok_local, tok_ses_media)

        # Anotar metadatos de servidor remoto en estado()
        if metodo == "estado" and isinstance(res, dict):
            res = dict(res)
            res["chrome_nativo"] = True
            res["barra_integrada"] = False
            res["download_base"] = f"{pref_publico}download/{tok_ses_media}/"
            res["servidor_remoto"] = {
                "remoto": True,
                "nombre": ctrl.nombre,
                "solo_lectura": ctrl.solo_lectura,
                "permite_borrar_disco": ctrl.permite_borrar_disco,
                "puerto": ctrl.puerto,
            }

        self._enviar_json(200, {"ok": True, "result": res})


class SaturnServer:
    """Servidor HTTP en red (LAN / Tailscale) acoplado a una instancia de `Api`."""

    def __init__(
        self,
        api,
        *,
        puerto: int = 8765,
        nombre: str = "",
        clave: str = "",
        solo_lectura: bool = False,
        permite_borrar_disco: bool = False,
        bind_host: str = "0.0.0.0",
        tls_activo: bool = False,
        tls_cert: str = "",
        tls_key: str = "",
    ) -> None:
        self.api = api
        self.bind_host = bind_host
        self.puerto = int(puerto)
        self.nombre = str(nombre or socket.gethostname() or "Saturn").strip()
        self.clave = str(clave or "").strip()
        self.solo_lectura = bool(solo_lectura)
        self.permite_borrar_disco = bool(permite_borrar_disco)
        self.tls_activo = bool(tls_activo)
        self.tls_cert = str(tls_cert or "").strip()
        self.tls_key = str(tls_key or "").strip()
        self.es_tls = False
        self._lock = threading.Lock()
        self._sesiones: dict[str, dict] = {}
        self._media_tokens: dict[str, str] = {}
        self._fallos_ip: dict[str, list[float]] = {}
        self._srv = None
        self._thread = None

    @property
    def activo(self) -> bool:
        return self._srv is not None

    @property
    def puerto_real(self) -> int:
        if self._srv is not None:
            return int(self._srv.server_address[1])
        return self.puerto

    def prefijo_loopback(self) -> str:
        media = self.api._servidor_media()
        srv_m = getattr(media, "_srv", None)
        if srv_m is None:
            return ""
        return f"http://127.0.0.1:{srv_m.server_address[1]}/"

    def token_loopback(self) -> str:
        media = self.api._servidor_media()
        srv_m = getattr(media, "_srv", None)
        return str(getattr(srv_m, "token", "") or "") if srv_m is not None else ""

    def _eliminar_sesion_bloqueado(self, tok: str) -> None:
        ses = self._sesiones.pop(tok, None)
        if ses is not None:
            mt = ses.get("media_token")
            if mt:
                self._media_tokens.pop(mt, None)

    def validar_media_token(self, media_token: str) -> bool:
        mt = str(media_token or "").strip()
        if not mt:
            return False
        ahora = time.time()
        with self._lock:
            tok = self._media_tokens.get(mt)
            if not tok:
                return False
            ses = self._sesiones.get(tok)
            if ses is None:
                self._media_tokens.pop(mt, None)
                return False
            if (ahora - ses["creado"]) > _SESSION_TTL:
                self._eliminar_sesion_bloqueado(tok)
                return False
            ses["ultimo"] = ahora
            return True

    def iniciar_sesion(self, ip: str, clave: str, dispositivo: str) -> dict:
        ahora = time.time()
        with self._lock:
            hist = [t for t in self._fallos_ip.get(ip, []) if ahora - t < _LOGIN_WINDOW_S]
            self._fallos_ip[ip] = hist
            if len(hist) >= _LOGIN_MAX_FAILS:
                return {
                    "ok": False,
                    "bloqueado": True,
                    "mensaje": "Demasiados intentos fallidos. Espera 1 minuto e inténtalo de nuevo.",
                }
            esperada = self.clave
            ok_clave = bool(esperada) and secrets.compare_digest(str(clave or ""), esperada)
            if not ok_clave:
                hist.append(ahora)
                self._fallos_ip[ip] = hist
                return {"ok": False, "mensaje": "Clave o PIN incorrecto."}
            self._fallos_ip.pop(ip, None)
            tok = secrets.token_urlsafe(32)
            media_tok = secrets.token_urlsafe(32)
            self._sesiones[tok] = {
                "token": tok,
                "media_token": media_tok,
                "ip": ip,
                "dispositivo": dispositivo[:64],
                "creado": ahora,
                "ultimo": ahora,
            }
            self._media_tokens[media_tok] = tok
            if len(self._sesiones) > _MAX_SESSIONS:
                # Expulsar sesiones más inactivas
                orden = sorted(self._sesiones.items(), key=lambda kv: kv[1]["ultimo"])
                for viejo_tok, _ in orden[:-_MAX_SESSIONS]:
                    self._eliminar_sesion_bloqueado(viejo_tok)
        return {
            "ok": True,
            "token": tok,
            "nombre_servidor": self.nombre,
            "solo_lectura": self.solo_lectura,
            "permite_borrar_disco": self.permite_borrar_disco,
        }

    def validar_sesion(self, token: str, ip: str = "", ua: str = "") -> dict | None:
        ahora = time.time()
        with self._lock:
            ses = self._sesiones.get(token)
            if ses is None:
                return None
            if (ahora - ses["creado"]) > _SESSION_TTL:
                self._eliminar_sesion_bloqueado(token)
                return None
            ses["ultimo"] = ahora
            if ip:
                ses["ip"] = ip
            if ua and (not ses.get("dispositivo") or ses["dispositivo"] == "Navegador web"):
                ses["dispositivo"] = _resumir_ua(ua)[:64]
            return dict(ses)

    def revocar_sesion(self, token: str) -> None:
        with self._lock:
            self._eliminar_sesion_bloqueado(token)

    @staticmethod
    def _sid_de_token(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()[:12]

    def expulsar_sesion(self, sid: str) -> bool:
        """Expulsa únicamente la sesión indicada y revoca su token de medios propio,
        sin afectar a otras sesiones activas ni al reproductor loopback local."""
        objetivo = str(sid or "").strip()
        if not objetivo:
            return False
        eliminado = False
        with self._lock:
            for tok in list(self._sesiones.keys()):
                if self._sid_de_token(tok) == objetivo:
                    self._eliminar_sesion_bloqueado(tok)
                    eliminado = True
                    break
        return eliminado

    def cerrar_todas_sesiones(self) -> int:
        with self._lock:
            n = len(self._sesiones)
            self._sesiones.clear()
            self._media_tokens.clear()
        return n

    def listar_sesiones(self) -> list[dict]:
        ahora = time.time()
        out = []
        with self._lock:
            for tok, s in list(self._sesiones.items()):
                if (ahora - s["creado"]) > _SESSION_TTL:
                    self._sesiones.pop(tok, None)
                    continue
                out.append({
                    "id": self._sid_de_token(tok),
                    "ip": s["ip"],
                    "dispositivo": s["dispositivo"],
                    "hace_s": max(0, int(ahora - s["ultimo"])),
                })
        out.sort(key=lambda x: x["hace_s"])
        return out

    def start(self) -> int:
        if self._srv is not None:
            return self.puerto_real
        # Garantizar que MediaServer local esté activo y compartir exactamente sus cachés/motores
        media = self.api._servidor_media()
        srv_m = media._srv
        if srv_m is None:
            raise RuntimeError("No se pudo iniciar el servidor interno de medios.")

        srv = _MediaHTTPServer((self.bind_host, self.puerto), _SaturnHandler)
        if self.tls_activo:
            if not (self.tls_cert and self.tls_key and os.path.isfile(self.tls_cert) and os.path.isfile(self.tls_key)):
                srv.server_close()
                raise OSError("Certificado o clave TLS no encontrados para iniciar HTTPS.")
            try:
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                ctx.minimum_version = ssl.TLSVersion.TLSv1_2
                ctx.load_cert_chain(certfile=self.tls_cert, keyfile=self.tls_key)
                srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
                self.es_tls = True
            except Exception as exc:
                srv.server_close()
                raise OSError(f"No se pudo inicializar TLS/HTTPS: {exc}") from exc
        else:
            self.es_tls = False
        # Compartir estado de medios y catálogo con el MediaServer loopback
        srv.ruta_catalogo = srv_m.ruta_catalogo
        srv.cache_dir = srv_m.cache_dir
        srv.thumbs_dir = srv_m.thumbs_dir
        srv.mejpreview_dir = srv_m.mejpreview_dir
        srv.cache_filas = srv_m.cache_filas
        srv.cache_fallos = srv_m.cache_fallos
        srv.pool_ro = srv_m.pool_ro
        srv.video_engine = srv_m.video_engine
        srv.thumb_gen_sem = srv_m.thumb_gen_sem
        # Token interno propio del servidor remoto (nunca compartido con el loopback local)
        srv.token = secrets.token_urlsafe(32)
        srv.web_dir = WEB_DIR
        srv.saturn_ctrl = self
        srv.daemon_threads = True

        self._detenido = False
        self._srv = srv
        self._thread = threading.Thread(
            target=srv.serve_forever, kwargs={"poll_interval": 0.1}, name="saturn-remote-server", daemon=True
        )
        self._thread.start()
        _log.info("Servidor Saturn iniciado en %s:%d", self.bind_host, self.puerto_real)
        return self.puerto_real

    def stop(self) -> None:
        self._detenido = True
        srv, th = self._srv, self._thread
        self._srv = self._thread = None
        if srv is not None:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
        if th is not None:
            th.join(timeout=2)
        _log.info("Servidor Saturn detenido")
