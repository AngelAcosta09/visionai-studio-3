"""Mixin de gestión del Servidor Saturn (acceso multidispositivo) y perfiles remotos."""
from __future__ import annotations

import json
import logging
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .qr_svg import qr_svg
from .saturn_server import SaturnServer, detectar_ips_red

_log = logging.getLogger("visionai.gui_web.servidor")

_PUERTO_DEFECTO = 8765


def _generar_clave_pin() -> str:
    """Genera un PIN numérico legible de 6 dígitos (p. ej. 482913)."""
    return f"{secrets.randbelow(900000) + 100000}"


def _encontrar_openssl() -> str | None:
    """Localiza `openssl` en PATH o en instalaciones habituales de Git/OpenSSL en Windows."""
    en_path = shutil.which("openssl")
    if en_path:
        return en_path
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA") or ""
        candidatos = [
            Path(r"C:\Program Files\Git\usr\bin\openssl.exe"),
            Path(r"C:\Program Files\OpenSSL-Win64\bin\openssl.exe"),
            Path(local_app) / "Programs" / "Git" / "usr" / "bin" / "openssl.exe",
        ]
        if local_app:
            hermes_tools = Path(local_app) / "hermes" / "tools"
            if hermes_tools.is_dir():
                for p in sorted(hermes_tools.glob("git*/usr/bin/openssl.exe"), reverse=True):
                    candidatos.append(p)
        for c in candidatos:
            if c.is_file():
                return str(c)
    return None


def _generar_cert_autofirmado(cert_path: Path, key_path: Path, ips: list[str] | None = None) -> tuple[bool, str]:
    """Genera un certificado X.509 autofirmado (PEM) para HTTPS local en LAN/Tailscale."""
    cert_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.parent.mkdir(parents=True, exist_ok=True)
    ips_unicas = sorted({ip.strip() for ip in (ips or []) if ip and ip.strip()} | {"127.0.0.1"})

    # 1) Preferir `cryptography` en Python si está instalada
    try:
        import datetime as _dt
        import ipaddress as _ip
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subj = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Saturn Local Server")])
        san_entries = [x509.DNSName("localhost")]
        for ip_str in ips_unicas:
            try:
                san_entries.append(x509.IPAddress(_ip.ip_address(ip_str)))
            except ValueError:
                pass
        ahora = _dt.datetime.now(_dt.timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(subj)
            .issuer_name(subj)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(ahora - _dt.timedelta(days=1))
            .not_valid_after(ahora + _dt.timedelta(days=3650))
            .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
            .sign(key, hashes.SHA256())
        )
        key_path.write_bytes(
            key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.TraditionalOpenSSL,
                encryption_algorithm=serialization.NoEncryption(),
            )
        )
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        return True, "Certificado TLS generado con cryptography."
    except ImportError:
        pass
    except Exception as exc:
        _log.warning("Fallo generando certificado con cryptography: %s", exc)

    # 2) Fallback: binario `openssl` local (Git for Windows / OpenSSL / Linux / macOS)
    openssl_bin = _encontrar_openssl()
    if openssl_bin:
        san = ",".join(["DNS:localhost"] + [f"IP:{ip_str}" for ip_str in ips_unicas])
        cmd = [
            openssl_bin, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(key_path),
            "-out", str(cert_path),
            "-days", "3650",
            "-subj", "/CN=Saturn Local Server",
            "-addext", f"subjectAltName={san}",
        ]
        try:
            r = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=20,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
            )
            if r.returncode == 0 and cert_path.is_file() and key_path.is_file():
                return True, "Certificado TLS autofirmado generado con OpenSSL."
            err = (r.stderr or r.stdout or "").strip()[:240]
            return False, f"OpenSSL no pudo generar el certificado: {err}"
        except Exception as exc:
            return False, f"Error ejecutando OpenSSL: {exc}"

    return (
        False,
        "No se encontró OpenSSL ni el paquete Python `cryptography` para generar un certificado automático. "
        "Puedes indicar manualmente tus rutas `tls_cert` y `tls_key` (p. ej. de `tailscale cert`) o instalar `cryptography`.",
    )


def _normalizar_url_remota(url: str) -> str:
    s = str(url or "").strip()
    if not s:
        return ""
    if not s.lower().startswith(("http://", "https://")):
        s = "http://" + s
    p = urllib.parse.urlparse(s)
    if not p.netloc:
        return ""
    base = f"{p.scheme.lower()}://{p.netloc}"
    return base.rstrip("/")


class ApiServidorMixin:
    """Control local del servidor de red Saturn y perfiles de conexión remota."""

    def _cfg_servidor(self) -> dict:
        data = self._leer_ajustes()
        raw = data.get("servidor")
        cfg = dict(raw) if isinstance(raw, dict) else {}
        modificado = False
        if not cfg.get("clave"):
            cfg["clave"] = _generar_clave_pin()
            modificado = True
        if not cfg.get("nombre"):
            try:
                host = socket.gethostname()
            except OSError:
                host = "Saturn"
            cfg["nombre"] = host or "Saturn"
            modificado = True
        try:
            puerto = int(cfg.get("puerto") or _PUERTO_DEFECTO)
            if not (1024 <= puerto <= 65535):
                puerto = _PUERTO_DEFECTO
        except (TypeError, ValueError):
            puerto = _PUERTO_DEFECTO
        cfg["puerto"] = puerto
        cfg["auto_iniciar"] = bool(cfg.get("auto_iniciar", False))
        # Por defecto seguro: solo lectura hasta que el usuario autorice edición remota explícitamente.
        cfg["solo_lectura"] = bool(cfg.get("solo_lectura", True))
        cfg["permite_borrar_disco"] = bool(cfg.get("permite_borrar_disco", False))
        cfg["bind_host"] = str(cfg.get("bind_host") or "0.0.0.0").strip() or "0.0.0.0"
        cfg["tls_activo"] = bool(cfg.get("tls_activo", False))
        cfg["tls_cert"] = str(cfg.get("tls_cert") or "").strip()
        cfg["tls_key"] = str(cfg.get("tls_key") or "").strip()
        if modificado:
            try:
                self._escribir_ajustes(servidor=cfg)
            except OSError:
                pass
        return cfg

    def _guardar_cfg_servidor(self, cfg: dict) -> dict:
        bind_h = str(cfg.get("bind_host") or "0.0.0.0").strip() or "0.0.0.0"
        limpia = {
            "nombre": str(cfg.get("nombre") or "Saturn").strip()[:48] or "Saturn",
            "puerto": max(1024, min(65535, int(cfg.get("puerto") or _PUERTO_DEFECTO))),
            "clave": str(cfg.get("clave") or "").strip()[:64] or _generar_clave_pin(),
            "auto_iniciar": bool(cfg.get("auto_iniciar", False)),
            "solo_lectura": bool(cfg.get("solo_lectura", True)),
            "permite_borrar_disco": bool(cfg.get("permite_borrar_disco", False)),
            "bind_host": bind_h,
            "tls_activo": bool(cfg.get("tls_activo", False)),
            "tls_cert": str(cfg.get("tls_cert") or "").strip(),
            "tls_key": str(cfg.get("tls_key") or "").strip(),
        }
        self._escribir_ajustes(servidor=limpia)
        return limpia

    def _firewall_regla_existe(self, puerto: int) -> bool | None:
        if sys.platform != "win32":
            return None
        p = int(puerto)
        ahora = time.monotonic()
        cache = getattr(self, "_fw_cache", None)
        if cache is not None and cache[0] == p and (ahora - cache[1]) < 60.0:
            return cache[2]
        res: bool | None
        try:
            r = subprocess.run(
                ["netsh", "advfirewall", "firewall", "show", "rule", f"name=Saturn Server TCP {p}"],
                capture_output=True, text=True, timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            res = r.returncode == 0
        except Exception:
            res = None
        self._fw_cache = (p, ahora, res)
        return res

    def servidor_estado(self, incluir_clave: bool = True) -> dict:
        """Devuelve estado del Servidor Saturn (activo, URLs LAN/VPN, QR, sesiones).

        Usa `incluir_clave=False` en sondeos periódicos para no reenviar el PIN en
        cada consulta; usa `servidor_revelar_clave()` para lectura explícita."""
        cfg = self._cfg_servidor()
        srv = getattr(self, "_saturn_server", None)
        activo = bool(srv is not None and srv.activo)
        puerto = srv.puerto_real if activo else cfg["puerto"]
        bind_actual = srv.bind_host if activo else cfg.get("bind_host", "0.0.0.0")
        clave_activa = srv.clave if activo else cfg["clave"]
        solo_lec = srv.solo_lectura if activo else cfg["solo_lectura"]
        borrar_disc = srv.permite_borrar_disco if activo else cfg["permite_borrar_disco"]
        es_tls = bool(srv.es_tls) if activo else bool(cfg.get("tls_activo", False))
        esquema = "https" if es_tls else "http"
        ips = [] if bind_actual == "127.0.0.1" else detectar_ips_red()
        if bind_actual not in ("0.0.0.0", "127.0.0.1", ""):
            ips = [{"ip": bind_actual, "tipo": "Interfaz elegida"}]
        urls = [
            {"ip": item["ip"], "tipo": item["tipo"], "url": f"{esquema}://{item['ip']}:{puerto}"}
            for item in ips
        ]
        url_principal = urls[0]["url"] if urls else f"{esquema}://127.0.0.1:{puerto}"
        qr = ""
        try:
            qr = qr_svg(url_principal)
        except Exception:
            qr = ""
        sesiones = srv.listar_sesiones() if activo else []
        out = {
            "ok": True,
            "activo": activo,
            "puerto": puerto,
            "bind_host": bind_actual,
            "transporte": esquema,
            "tls_activo": bool(cfg.get("tls_activo", False)),
            "tls_cert": str(cfg.get("tls_cert") or ""),
            "tls_key": str(cfg.get("tls_key") or ""),
            "nombre": srv.nombre if activo else cfg["nombre"],
            "auto_iniciar": cfg["auto_iniciar"],
            "solo_lectura": solo_lec,
            "permite_borrar_disco": borrar_disc,
            "urls": urls,
            "url_principal": url_principal,
            "url_local": f"{esquema}://127.0.0.1:{puerto}",
            "qr_svg": qr,
            "sesiones_activas": len(sesiones),
            "sesiones": sesiones,
            "firewall_ok": self._firewall_regla_existe(puerto),
        }
        if incluir_clave:
            out["clave"] = clave_activa
        return out

    def servidor_revelar_clave(self) -> dict:
        """Devuelve explícitamente la clave/PIN activa del servidor (acción local)."""
        cfg = self._cfg_servidor()
        srv = getattr(self, "_saturn_server", None)
        clave = srv.clave if (srv is not None and srv.activo) else cfg["clave"]
        return {"ok": True, "clave": clave}

    def servidor_generar_cert_tls(self) -> dict:
        """Genera un certificado TLS autofirmado local en `<salida>/saturn_tls.{crt,key}`."""
        cfg = self._cfg_servidor()
        cert_p = Path(self.salida) / "saturn_tls.crt"
        key_p = Path(self.salida) / "saturn_tls.key"
        ips = [item["ip"] for item in detectar_ips_red()]
        ok, msg = _generar_cert_autofirmado(cert_p, key_p, ips=ips)
        if not ok:
            return {"ok": False, "mensaje": msg}
        cfg["tls_cert"] = str(cert_p)
        cfg["tls_key"] = str(key_p)
        self._guardar_cfg_servidor(cfg)
        return {
            "ok": True,
            "tls_cert": str(cert_p),
            "tls_key": str(key_p),
            "mensaje": msg,
        }

    def servidor_iniciar(
        self,
        puerto=None,
        bind_host: str | None = None,
        *,
        clave_temporal: str | None = None,
        solo_lectura_temporal: bool | None = None,
        persistir_puerto: bool = True,
        tls_activo: bool | None = None,
    ) -> dict:
        """Inicia el servidor de red Saturn para conectar otros dispositivos.

        `clave_temporal` y `solo_lectura_temporal` aplican solo a esta instancia en
        memoria (sin modificar `gui_settings.json`)."""
        cfg = self._cfg_servidor()
        puerto_uso = cfg["puerto"]
        if puerto is not None:
            try:
                p = int(puerto)
                if 1024 <= p <= 65535 or p == 0:
                    puerto_uso = p
                    if p > 0 and persistir_puerto:
                        cfg["puerto"] = p
                        self._guardar_cfg_servidor(cfg)
            except (TypeError, ValueError):
                pass
        clave_uso = str(clave_temporal).strip() if clave_temporal is not None else cfg["clave"]
        if len(clave_uso) < 4:
            return {"ok": False, "activo": False, "mensaje": "La clave de acceso debe tener al menos 4 caracteres."}
        solo_lec_uso = bool(solo_lectura_temporal) if solo_lectura_temporal is not None else cfg["solo_lectura"]
        bind_uso = str(bind_host).strip() if bind_host is not None else cfg.get("bind_host", "0.0.0.0")
        if not bind_uso:
            bind_uso = "0.0.0.0"
        tls_uso = bool(tls_activo) if tls_activo is not None else bool(cfg.get("tls_activo", False))
        tls_cert = str(cfg.get("tls_cert") or "").strip()
        tls_key = str(cfg.get("tls_key") or "").strip()
        if tls_uso and not (tls_cert and tls_key and os.path.isfile(tls_cert) and os.path.isfile(tls_key)):
            gen = self.servidor_generar_cert_tls()
            if not gen.get("ok"):
                return {"ok": False, "activo": False, "mensaje": gen.get("mensaje") or "No se pudo crear el certificado HTTPS."}
            tls_cert = gen["tls_cert"]
            tls_key = gen["tls_key"]
        with self._servidor_lock:
            srv = getattr(self, "_saturn_server", None)
            if srv is not None and srv.activo:
                if (puerto is None or srv.puerto_real == puerto_uso) and bool(srv.es_tls) == tls_uso:
                    return self.servidor_estado()
                srv.stop()
                self._saturn_server = None
            nuevo = SaturnServer(
                self,
                puerto=puerto_uso,
                nombre=cfg["nombre"],
                clave=clave_uso,
                solo_lectura=solo_lec_uso,
                permite_borrar_disco=cfg["permite_borrar_disco"],
                bind_host=bind_uso,
                tls_activo=tls_uso,
                tls_cert=tls_cert,
                tls_key=tls_key,
            )
            try:
                nuevo.start()
            except OSError as exc:
                return {
                    "ok": False,
                    "activo": False,
                    "mensaje": f"No se pudo iniciar el servidor en el puerto {puerto_uso}: {exc}",
                }
            self._saturn_server = nuevo
        est = self.servidor_estado()
        est["mensaje"] = f"Servidor Saturn activo en {est['url_principal']}"
        return est

    def servidor_detener(self) -> dict:
        """Detiene el servidor de red Saturn (mantiene intacta la ventana local)."""
        with self._servidor_lock:
            srv = getattr(self, "_saturn_server", None)
            self._saturn_server = None
            if srv is not None:
                srv.stop()
        est = self.servidor_estado()
        est["mensaje"] = "Servidor Saturn detenido."
        return est

    def servidor_configurar(self, cambios: dict | None = None) -> dict:
        """Actualiza ajustes del servidor (nombre, puerto, clave, permisos, auto_iniciar)."""
        c = dict(cambios or {})
        cfg = self._cfg_servidor()
        puerto_antes = cfg["puerto"]
        clave_antes = cfg["clave"]
        bind_antes = cfg.get("bind_host", "0.0.0.0")
        tls_antes = (bool(cfg.get("tls_activo", False)), str(cfg.get("tls_cert") or ""), str(cfg.get("tls_key") or ""))
        for k in ("nombre", "puerto", "clave", "auto_iniciar", "solo_lectura", "permite_borrar_disco", "bind_host", "tls_activo", "tls_cert", "tls_key"):
            if k in c and c[k] is not None:
                cfg[k] = c[k]
        if len(str(cfg.get("clave") or "").strip()) < 4:
            return {"ok": False, "mensaje": "La clave de acceso debe tener al menos 4 caracteres."}
        cfg = self._guardar_cfg_servidor(cfg)
        tls_despues = (bool(cfg.get("tls_activo", False)), str(cfg.get("tls_cert") or ""), str(cfg.get("tls_key") or ""))

        reiniciar = False
        with self._servidor_lock:
            srv = getattr(self, "_saturn_server", None)
            if srv is not None and srv.activo:
                srv.nombre = cfg["nombre"]
                srv.clave = cfg["clave"]
                srv.solo_lectura = cfg["solo_lectura"]
                srv.permite_borrar_disco = cfg["permite_borrar_disco"]
                if cfg["clave"] != clave_antes:
                    srv.cerrar_todas_sesiones()
                if cfg["puerto"] != puerto_antes or cfg.get("bind_host") != bind_antes or tls_despues != tls_antes:
                    reiniciar = True
        if reiniciar:
            self.servidor_detener()
            r_ini = self.servidor_iniciar(cfg["puerto"])
            if not r_ini.get("ok"):
                return r_ini
        est = self.servidor_estado()
        est["mensaje"] = "Configuración del servidor guardada."
        return est

    def servidor_regenerar_clave(self) -> dict:
        """Genera un nuevo PIN de 6 dígitos y revoca las sesiones activas anteriores."""
        cfg = self._cfg_servidor()
        cfg["clave"] = _generar_clave_pin()
        cfg = self._guardar_cfg_servidor(cfg)
        with self._servidor_lock:
            srv = getattr(self, "_saturn_server", None)
            if srv is not None:
                srv.clave = cfg["clave"]
                srv.cerrar_todas_sesiones()
        est = self.servidor_estado()
        est["mensaje"] = f"Nueva clave generada ({cfg['clave']}). Se cerraron las sesiones anteriores."
        return est

    def servidor_expulsar_sesion(self, sid: str) -> dict:
        """Cierra la sesión remota de un dispositivo concreto."""
        ok = False
        with self._servidor_lock:
            srv = getattr(self, "_saturn_server", None)
            if srv is not None:
                ok = srv.expulsar_sesion(str(sid or ""))
        est = self.servidor_estado()
        est["expulsada"] = ok
        est["mensaje"] = "Dispositivo desconectado." if ok else "Esa sesión ya no estaba activa."
        return est

    def servidor_cerrar_sesiones(self) -> dict:
        """Revoca todas las sesiones remotas activas y rota el token de medios."""
        n = 0
        with self._servidor_lock:
            srv = getattr(self, "_saturn_server", None)
            if srv is not None:
                n = srv.cerrar_todas_sesiones()
        est = self.servidor_estado()
        est["cerradas"] = n
        est["mensaje"] = (
            f"Se cerraron {n} sesión(es) remota(s)." if n else "No había sesiones remotas activas."
        )
        return est

    def servidor_regla_firewall(self, puerto=None) -> dict:
        """Solicita permiso UAC en Windows para abrir el puerto TCP del servidor en el Firewall."""
        if sys.platform != "win32":
            return {"ok": False, "mensaje": "El asistente de Firewall solo aplica en Windows."}
        cfg = self._cfg_servidor()
        p = int(puerto or cfg["puerto"])
        regla = f"Saturn Server TCP {p}"
        args_netsh = (
            f'advfirewall firewall delete rule name="{regla}" >nul 2>&1 & '
            f'netsh advfirewall firewall add rule name="{regla}" '
            f'dir=in action=allow protocol=TCP localport={p} profile=private,domain'
        )
        try:
            import ctypes
            ret = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", "cmd.exe", f"/c netsh {args_netsh}", None, 0
            )
            if int(ret) <= 32:
                return {"ok": False, "mensaje": "No se pudo abrir el diálogo de permisos de administrador."}
            self._fw_cache = None
            return {
                "ok": True,
                "mensaje": f"Regla de Firewall solicitada para el puerto TCP {p}. Acepta el aviso de Windows si aparece.",
            }
        except Exception as exc:
            return {"ok": False, "mensaje": f"No se pudo configurar el Firewall: {exc}"}

    # --- Perfiles de conexión remota (cuando este Saturn actúa como cliente) ---
    def remoto_perfiles(self) -> dict:
        data = self._leer_ajustes()
        perfiles = data.get("remoto_perfiles")
        if not isinstance(perfiles, list):
            perfiles = []
        activo = data.get("remoto_activo")
        if not isinstance(activo, dict):
            activo = None
        return {"ok": True, "perfiles": perfiles, "activo": activo}

    def remoto_guardar_perfil(self, url: str, token: str = "", nombre: str = "", activar: bool = True) -> dict:
        u = _normalizar_url_remota(url)
        if not u:
            return {"ok": False, "mensaje": "Dirección del servidor no válida."}
        nom = str(nombre or urllib.parse.urlparse(u).hostname or u).strip()[:48]
        tok = str(token or "").strip()
        data = self._leer_ajustes()
        perfiles = [p for p in (data.get("remoto_perfiles") or []) if isinstance(p, dict) and p.get("url") != u]
        perfil = {"url": u, "nombre": nom, "token": tok}
        perfiles.insert(0, perfil)
        perfiles = perfiles[:10]
        campos = {"remoto_perfiles": perfiles}
        if activar:
            campos["remoto_activo"] = perfil
        self._escribir_ajustes(**campos)
        return {"ok": True, "perfil": perfil, "perfiles": perfiles}

    def remoto_eliminar_perfil(self, url: str = "", solo_desconectar: bool = False) -> dict:
        u = _normalizar_url_remota(url)
        data = self._leer_ajustes()
        perfiles = [p for p in (data.get("remoto_perfiles") or []) if isinstance(p, dict)]
        activo = data.get("remoto_activo") if isinstance(data.get("remoto_activo"), dict) else None
        if not solo_desconectar and u:
            perfiles = [p for p in perfiles if p.get("url") != u]
        if solo_desconectar or (activo and (not u or activo.get("url") == u)):
            activo = None
        self._escribir_ajustes(remoto_perfiles=perfiles, remoto_activo=activo)
        return {"ok": True, "perfiles": perfiles, "activo": activo}

    def remoto_probar(self, url: str, clave: str = "") -> dict:
        """Prueba la conexión e inicia sesión desde Python contra otro servidor Saturn."""
        u = _normalizar_url_remota(url)
        if not u:
            return {"ok": False, "mensaje": "Introduce una dirección válida (p. ej. http://192.168.1.50:8765)."}
        try:
            body = json.dumps({
                "clave": str(clave or "").strip(),
                "dispositivo": f"Saturn-Desktop ({socket.gethostname()})",
            }).encode("utf-8")
            req = urllib.request.Request(
                f"{u}/_auth/login",
                data=body,
                headers={"Content-Type": "application/json", "User-Agent": "Saturn-Desktop/3.1"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                res = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                err_data = json.loads(exc.read().decode("utf-8"))
                msg = err_data.get("mensaje") or f"Error HTTP {exc.code}"
            except Exception:
                msg = f"Error HTTP {exc.code}"
            return {"ok": False, "mensaje": msg}
        except Exception as exc:
            return {
                "ok": False,
                "mensaje": f"No se pudo conectar con {u}. Comprueba que el servidor Saturn esté activo y el Firewall permita el puerto. ({exc})",
            }
        if not res.get("ok") or not res.get("token"):
            return {"ok": False, "mensaje": res.get("mensaje") or "Autenticación rechazada."}
        return {
            "ok": True,
            "url": u,
            "token": res["token"],
            "nombre": res.get("nombre_servidor") or urllib.parse.urlparse(u).hostname or u,
            "solo_lectura": bool(res.get("solo_lectura", False)),
            "permite_borrar_disco": bool(res.get("permite_borrar_disco", False)),
        }
