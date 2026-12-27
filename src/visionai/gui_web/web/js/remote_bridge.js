"use strict";
/* ============================================================================
   Saturn — Puente cliente-servidor remoto (web/js/remote_bridge.js)
   Soporta dos modos remotos transparentes sobre la misma UI:
     1) Navegador web en móvil / tablet / portátil / otro PC (http://IP:8765)
     2) App de escritorio Saturn conectada a otro servidor Saturn en red
   Cuando Saturn corre en modo local normal sin servidor remoto activo,
   el puente no añade sobrecarga alguna al arranque ni a las llamadas IPC.
   ==========================================================================*/

(function (global) {
  if (typeof window === "undefined" || typeof document === "undefined") return;

  const LS_ACTIVE_KEY = "saturn_remote_active";
  const LOCAL_DESKTOP_METHODS = new Set([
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
    "servidor_estado",
    "servidor_revelar_clave",
    "servidor_iniciar",
    "servidor_detener",
    "servidor_configurar",
    "servidor_regenerar_clave",
    "servidor_generar_cert_tls",
    "servidor_cerrar_sesiones",
    "servidor_regla_firewall",
    "remoto_perfiles",
    "remoto_guardar_perfil",
    "remoto_eliminar_perfil",
    "remoto_probar",
  ]);
  const WEB_CHROME_NOOPS = new Set([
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
  ]);

  let _localApi = null;
  let _modo = "local";           // "local" | "web" | "desktop-remote"
  let _perfil = null;            // { url, token, nombre, solo_lectura, permite_borrar_disco }
  let _esperandoLogin = false;
  let _webInitIniciado = false;
  let _desconectado = false;
  let _hbTimer = null;
  let _reconnTimer = null;
  let _fallosSeguidos = 0;
  let _verificando = false;

  const METODOS_LARGOS = new Set([
    "mejora_preview",
    "mejora_preview_video",
    "mejora_iniciar",
    "mejora_iniciar_lote",
    "indexar",
    "dups_analizar",
    "dups_por_carpeta",
    "personas_detectar",
    "reorganizar_rostros",
    "agrupar_rostros",
    "catalogo_optimizar",
  ]);

  function _esc(s) {
    return String(s ?? "").replace(/[&<>"']/g,
      c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function _leerPerfilActivoLS() {
    try {
      const raw = window.localStorage ? localStorage.getItem(LS_ACTIVE_KEY) : null;
      if (!raw) return null;
      const obj = JSON.parse(raw);
      if (obj && typeof obj === "object" && obj.url && obj.token) return obj;
    } catch (_) {}
    return null;
  }

  function _guardarPerfilActivoLS(perfil) {
    try {
      if (!window.localStorage) return;
      if (perfil && perfil.url && perfil.token) {
        localStorage.setItem(LS_ACTIVE_KEY, JSON.stringify(perfil));
      } else {
        localStorage.removeItem(LS_ACTIVE_KEY);
      }
    } catch (_) {}
  }

  function _normalizarUrl(url) {
    let s = String(url || "").trim();
    if (!s) return "";
    if (!/^https?:\/\//i.test(s)) s = "http://" + s;
    return s.replace(/\/+$/, "");
  }

  let _focoPrevioLogin = null;
  let _focoPrevioOffline = null;

  function _restaurarFocoOverlay(el) {
    if (el && el.isConnected && typeof el.focus === "function") {
      try { el.focus(); } catch (_) {}
    }
  }

  function _quitarLoginOverlay() {
    _esperandoLogin = false;
    const el = document.getElementById("saturnLoginOverlay");
    if (el && el.parentNode) el.parentNode.removeChild(el);
    const prev = _focoPrevioLogin;
    _focoPrevioLogin = null;
    _restaurarFocoOverlay(prev);
  }

  async function _fetchConTimeout(url, opts, timeoutMs) {
    if (typeof AbortController !== "function" || !timeoutMs) {
      return fetch(url, opts);
    }
    const ctrl = new AbortController();
    const t = setTimeout(() => { try { ctrl.abort(); } catch (_) {} }, timeoutMs);
    try {
      return await fetch(url, Object.assign({}, opts || {}, { signal: ctrl.signal }));
    } finally {
      clearTimeout(t);
    }
  }

  function _esErrorDeRed(err) {
    if (!err) return false;
    const nom = String(err.name || "");
    const msg = String(err.message || err || "").toLowerCase();
    return nom === "AbortError"
      || nom === "TypeError"
      || msg.includes("failed to fetch")
      || msg.includes("networkerror")
      || msg.includes("load failed")
      || msg.includes("err_connection")
      || msg.includes("net::")
      || msg.includes("network request failed");
  }

  function _quitarOfflineOverlay() {
    _desconectado = false;
    _fallosSeguidos = 0;
    if (_reconnTimer) { clearInterval(_reconnTimer); _reconnTimer = null; }
    const el = document.getElementById("saturnOfflineOverlay");
    if (el && el.parentNode) el.parentNode.removeChild(el);
    const prev = _focoPrevioOffline;
    _focoPrevioOffline = null;
    _restaurarFocoOverlay(prev);
  }

  function _mostrarOfflineOverlay(motivo = "") {
    if (_esperandoLogin || _modo === "local") return;
    _desconectado = true;
    const nombre = (_perfil && _perfil.nombre) || "el PC transmisor";
    const esDesktop = _modo === "desktop-remote";
    let el = document.getElementById("saturnOfflineOverlay");
    if (!el) {
      _focoPrevioOffline = document.activeElement || null;
      el = document.createElement("div");
      el.id = "saturnOfflineOverlay";
      el.className = "saturn-offline-overlay";
      el.innerHTML =
        `<div class="saturn-offline-card glass" role="alertdialog" aria-modal="true" aria-labelledby="satOffTit">` +
          `<div class="saturn-off-icon" aria-hidden="true"><svg class="ic"><use href="#i-alert"/></svg></div>` +
          `<h2 id="satOffTit">Servidor desconectado</h2>` +
          `<p class="mu saturn-off-msg" id="satOffMsg"></p>` +
          `<div class="saturn-off-status" id="satOffStatus"><span class="saturn-off-spin" aria-hidden="true"></span><span>Buscando servidor automáticamente…</span></div>` +
          `<div class="saturn-off-btns">` +
            (esDesktop ? `<button type="button" class="btn ghost" id="satOffLocal">Volver a local</button>` : "") +
            `<button type="button" class="btn pri" id="satOffRetry">Reintentar ahora</button>` +
          `</div>` +
        `</div>`;
      document.body.appendChild(el);
      const bRetry = el.querySelector("#satOffRetry");
      if (bRetry) {
        bRetry.addEventListener("click", () => { _comprobarConexion(true); });
      }
      const bLoc = el.querySelector("#satOffLocal");
      if (bLoc) {
        bLoc.addEventListener("click", () => { SaturnRemote.desconectar(); });
      }
      setTimeout(() => {
        try {
          const tgt = bRetry || bLoc;
          if (tgt && typeof tgt.focus === "function") tgt.focus();
        } catch (_) {}
      }, 30);
    }
    const msgEl = el.querySelector("#satOffMsg");
    if (msgEl) {
      msgEl.textContent = motivo || `Se perdió la conexión con «${nombre}». Si cerraste Saturn en el PC, ábrelo de nuevo para reconectar automáticamente.`;
    }
    if (!_reconnTimer) {
      _reconnTimer = setInterval(() => {
        if (!document.hidden && _desconectado) _comprobarConexion(false);
      }, 3000);
    }
  }

  async function _comprobarConexion(manual = false) {
    if (_modo === "local" || _esperandoLogin || _verificando) return false;
    _verificando = true;
    const bRetry = document.getElementById("satOffRetry");
    if (manual && bRetry) { bRetry.disabled = true; bRetry.textContent = "Comprobando…"; }
    try {
      const base = _modo === "desktop-remote" && _perfil ? _normalizarUrl(_perfil.url) : "";
      const hdrs = {};
      if (_modo === "desktop-remote" && _perfil && _perfil.token) {
        hdrs["Authorization"] = "Bearer " + _perfil.token;
      }
      const resp = await _fetchConTimeout(
        `${base}/_auth/status`,
        {
          method: "GET",
          headers: hdrs,
          credentials: _modo === "desktop-remote" ? "omit" : "same-origin",
          cache: "no-store",
        },
        3200,
      );
      if (resp.status === 502 || resp.status === 503 || resp.status === 504) {
        _mostrarOfflineOverlay();
        return false;
      }
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const info = await resp.json();
      if (!info || !info.ok) throw new Error("Respuesta inválida");

      const estabaDesconectado = _desconectado;
      _fallosSeguidos = 0;
      if (estabaDesconectado) {
        _quitarOfflineOverlay();
        if (!info.autenticado) {
          if (_modo === "web") {
            _mostrarLoginWeb(info.nombre_servidor || (_perfil && _perfil.nombre) || "Servidor Saturn", "El servidor volvió a estar disponible. Introduce el PIN para reconectar.");
          } else if (_modo === "desktop-remote" && _perfil) {
            _mostrarReconexionDesktop(_perfil, "El servidor volvió a estar disponible. Introduce el PIN para reconectar.");
          }
          return true;
        }
        if (typeof global.toast === "function") {
          global.toast(`Reconectado con ${info.nombre_servidor || (_perfil && _perfil.nombre) || "Saturn"}.`);
        }
        if (typeof global.refrescar === "function") {
          try { global.refrescar(); } catch (_) {}
        }
      } else if (!info.autenticado) {
        if (_modo === "web") {
          _mostrarLoginWeb(info.nombre_servidor || (_perfil && _perfil.nombre) || "Servidor Saturn", "Tu sesión fue cerrada desde el equipo servidor.");
        } else if (_modo === "desktop-remote" && _perfil) {
          _mostrarReconexionDesktop(_perfil, "La sesión fue cerrada desde el equipo servidor.");
        }
      }
      return true;
    } catch (_) {
      _fallosSeguidos += 1;
      if (manual || _desconectado || _fallosSeguidos >= 2 || (typeof navigator !== "undefined" && navigator.onLine === false)) {
        _mostrarOfflineOverlay();
      }
      return false;
    } finally {
      _verificando = false;
      if (manual && bRetry) { bRetry.disabled = false; bRetry.textContent = "Reintentar ahora"; }
    }
  }

  function _iniciarMonitorConexion() {
    if (_hbTimer) return;
    _hbTimer = setInterval(() => {
      if (_modo === "local" || _esperandoLogin || _desconectado || document.hidden) return;
      _comprobarConexion(false);
    }, 5500);
    if (typeof window !== "undefined") {
      window.addEventListener("offline", () => {
        if (_modo !== "local" && !_esperandoLogin) {
          _mostrarOfflineOverlay("Sin conexión de red en este dispositivo.");
        }
      });
      window.addEventListener("online", () => {
        if (_desconectado) _comprobarConexion(false);
      });
    }
    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", () => {
        if (!document.hidden && _modo !== "local" && !_esperandoLogin) {
          _comprobarConexion(false);
        }
      });
    }
  }

  function _mostrarLoginOverlay(opts) {
    _esperandoLogin = true;
    const {
      titulo = "Conectar a Saturn",
      subtitulo = "Introduce la clave de acceso del servidor para ver y editar la biblioteca usando su GPU.",
      nombreServidor = "",
      urlInicial = "",
      mostrarUrl = false,
      mostrarVolverLocal = false,
      errorInicial = "",
      onSubmit,
      onVolverLocal,
    } = opts || {};

    if (document.body && document.body.classList) {
      document.body.classList.remove("arrancando");
      document.body.classList.add("listo");
    }
    const prev = document.getElementById("saturnLoginOverlay");
    if (prev && prev.parentNode) prev.parentNode.removeChild(prev);
    else _focoPrevioLogin = document.activeElement || null;

    const wrap = document.createElement("div");
    wrap.id = "saturnLoginOverlay";
    wrap.className = "saturn-login-overlay";
    wrap.innerHTML =
      `<div class="saturn-login-card glass" role="dialog" aria-modal="true" aria-label="${_esc(titulo)}">` +
      `<div class="saturn-login-brand">` +
      `<span class="orb"></span>` +
      `<div><h2>${_esc(titulo)}</h2>` +
      (nombreServidor ? `<span class="saturn-login-srv">${_esc(nombreServidor)}</span>` : "") +
      `</div></div>` +
      `<p class="mu saturn-login-sub">${_esc(subtitulo)}</p>` +
      `<form id="saturnLoginForm" class="saturn-login-form">` +
      (mostrarUrl
        ? `<label class="lab" for="satLoginUrl">Dirección del servidor</label>` +
          `<input class="inp mono" id="satLoginUrl" type="url" value="${_esc(urlInicial)}" placeholder="http://192.168.1.50:8765" autocomplete="url" required>`
        : "") +
      `<label class="lab" for="satLoginPin">PIN o clave de acceso</label>` +
      `<input class="inp mono" id="satLoginPin" type="password" placeholder="••••••" autocomplete="current-password" required>` +
      `<div class="saturn-login-err" id="satLoginErr" ${errorInicial ? "" : "hidden"}>${_esc(errorInicial)}</div>` +
      `<div class="saturn-login-btns">` +
      (mostrarVolverLocal
        ? `<button type="button" class="btn ghost" id="satLoginLocal">Volver a local</button>`
        : "") +
      `<button type="submit" class="btn pri" id="satLoginOk">Conectar</button>` +
      `</div></form></div>`;
    document.body.appendChild(wrap);

    const form = wrap.querySelector("#saturnLoginForm");
    const inpUrl = wrap.querySelector("#satLoginUrl");
    const inpPin = wrap.querySelector("#satLoginPin");
    const errEl = wrap.querySelector("#satLoginErr");
    const btnOk = wrap.querySelector("#satLoginOk");
    const btnLocal = wrap.querySelector("#satLoginLocal");

    if (btnLocal && typeof onVolverLocal === "function") {
      btnLocal.addEventListener("click", () => onVolverLocal());
    }
    setTimeout(() => {
      try {
        if (inpUrl && !inpUrl.value.trim()) inpUrl.focus();
        else if (inpPin) inpPin.focus();
      } catch (_) {}
    }, 30);

    form.addEventListener("submit", async ev => {
      ev.preventDefault();
      const urlVal = inpUrl ? _normalizarUrl(inpUrl.value) : urlInicial;
      const pinVal = (inpPin ? inpPin.value : "").trim();
      if (!pinVal) return;
      if (btnOk) { btnOk.disabled = true; btnOk.textContent = "Conectando…"; }
      if (errEl) { errEl.hidden = true; errEl.textContent = ""; }
      try {
        const res = await onSubmit(urlVal, pinVal);
        if (!res || !res.ok) {
          if (errEl) {
            errEl.textContent = (res && res.mensaje) || "No se pudo iniciar sesión.";
            errEl.hidden = false;
          }
          if (inpPin) { inpPin.focus(); inpPin.select(); }
        }
      } catch (e) {
        if (errEl) {
          errEl.textContent = String((e && e.message) || e || "Error de conexión.");
          errEl.hidden = false;
        }
      } finally {
        if (btnOk) { btnOk.disabled = false; btnOk.textContent = "Conectar"; }
      }
    });
  }

  async function _rpcRemoto(baseUrl, token, esDesktop, metodo, args) {
    const headers = { "Content-Type": "application/json" };
    if (token) headers["Authorization"] = "Bearer " + token;
    if (esDesktop) headers["X-Saturn-Client"] = "desktop";
    const timeoutMs = METODOS_LARGOS.has(metodo) ? 0 : 10000;
    let resp;
    try {
      resp = await _fetchConTimeout(`${baseUrl}/_api/${encodeURIComponent(metodo)}`, {
        method: "POST",
        headers,
        credentials: esDesktop ? "omit" : "same-origin",
        body: JSON.stringify({ args: args || [] }),
      }, timeoutMs);
    } catch (err) {
      if (_esErrorDeRed(err)) {
        _mostrarOfflineOverlay();
        throw new Error("Servidor Saturn desconectado");
      }
      throw err;
    }
    if (resp.status === 502 || resp.status === 503 || resp.status === 504) {
      _mostrarOfflineOverlay();
      throw new Error("Servidor Saturn no disponible");
    }
    if (_desconectado) _quitarOfflineOverlay();
    _fallosSeguidos = 0;
    if (resp.status === 401) {
      if (_modo === "web") {
        _mostrarLoginWeb(_perfil && _perfil.nombre ? _perfil.nombre : "", "Tu sesión expiró. Introduce la clave nuevamente.");
      } else if (_modo === "desktop-remote" && _perfil) {
        _mostrarReconexionDesktop(_perfil, "La sesión en el servidor remoto expiró.");
      }
      throw new Error("Sesión expirada");
    }
    const data = await resp.json();
    if (!data || data.ok === false) {
      throw new Error((data && (data.error || data.mensaje)) || `Error remoto en ${metodo}`);
    }
    return data.result;
  }

  function _crearProxyWeb() {
    return new Proxy({}, {
      get(_t, prop) {
        if (typeof prop !== "string" || prop === "then") return undefined;
        if (WEB_CHROME_NOOPS.has(prop)) {
          return async () => ({ ok: true, remoto_noop: true });
        }
        return (...args) => _rpcRemoto("", "", false, prop, args);
      },
    });
  }

  function _crearProxyDesktop(perfil, localApi) {
    const base = _normalizarUrl(perfil.url);
    return new Proxy({}, {
      get(_t, prop) {
        if (typeof prop !== "string" || prop === "then") return undefined;
        if (LOCAL_DESKTOP_METHODS.has(prop) && localApi && typeof localApi[prop] === "function") {
          return (...args) => localApi[prop](...args);
        }
        return async (...args) => {
          try {
            return await _rpcRemoto(base, perfil.token, true, prop, args);
          } catch (err) {
            if (prop === "estado") {
              _mostrarReconexionDesktop(
                perfil,
                `No se pudo conectar con ${perfil.nombre || base}. Comprueba que el servidor esté encendido.`,
              );
            }
            throw err;
          }
        };
      },
    });
  }

  function _mostrarLoginWeb(nombreServidor, errorInicial = "") {
    _mostrarLoginOverlay({
      titulo: "Saturn",
      nombreServidor: nombreServidor || "Servidor remoto",
      subtitulo: "Accede a tu biblioteca y GPU remotas desde este dispositivo.",
      mostrarUrl: false,
      mostrarVolverLocal: false,
      errorInicial,
      onSubmit: async (_u, pin) => {
        const resp = await fetch("/_auth/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "same-origin",
          body: JSON.stringify({ clave: pin }),
        });
        const data = await resp.json().catch(() => ({ ok: false, mensaje: "Respuesta inválida del servidor." }));
        if (!resp.ok || !data.ok) return data;
        _modo = "web";
        _perfil = {
          url: window.location.origin,
          token: "",
          nombre: data.nombre_servidor || nombreServidor || "Servidor Saturn",
          solo_lectura: !!data.solo_lectura,
          permite_borrar_disco: !!data.permite_borrar_disco,
        };
        _quitarLoginOverlay();
        _quitarOfflineOverlay();
        _iniciarMonitorConexion();
        window.pywebview = { api: _crearProxyWeb() };
        document.dispatchEvent(new Event("pywebviewready"));
        if (typeof global.boot === "function") global.boot();
        return { ok: true };
      },
    });
  }

  function _mostrarReconexionDesktop(perfil, errorInicial = "") {
    _mostrarLoginOverlay({
      titulo: "Reconectar con servidor Saturn",
      nombreServidor: (perfil && perfil.nombre) || (perfil && perfil.url) || "",
      urlInicial: (perfil && perfil.url) || "",
      mostrarUrl: true,
      mostrarVolverLocal: true,
      errorInicial,
      onVolverLocal: async () => {
        await SaturnRemote.desconectar();
      },
      onSubmit: async (url, pin) => {
        return SaturnRemote.conectarDesdeDesktop(url, pin);
      },
    });
  }

  async function _detectarModoWeb() {
    if (_webInitIniciado) return;
    _webInitIniciado = true;
    if (window.pywebview) return;
    if (!window.location || !/^https?:$/i.test(window.location.protocol)) return;
    if (typeof fetch !== "function") return;
    try {
      const resp = await fetch("/_auth/status", { credentials: "same-origin", cache: "no-store" });
      if (!resp.ok) return;
      const info = await resp.json();
      if (!info || !info.ok) return;
      _modo = "web";
      if (info.autenticado) {
        _perfil = {
          url: window.location.origin,
          token: "",
          nombre: info.nombre_servidor || "Servidor Saturn",
          solo_lectura: !!info.solo_lectura,
          permite_borrar_disco: !!info.permite_borrar_disco,
        };
        _iniciarMonitorConexion();
        window.pywebview = { api: _crearProxyWeb() };
        document.dispatchEvent(new Event("pywebviewready"));
        if (typeof global.boot === "function") global.boot();
      } else {
        _mostrarLoginWeb(info.nombre_servidor || "Servidor Saturn");
      }
    } catch (_) {
      // No es un SaturnServer web (es pywebview cargando su puente nativo)
    }
  }

  const SaturnRemote = {
    esRemoto() {
      return _modo === "web" || _modo === "desktop-remote";
    },
    esWeb() {
      return _modo === "web";
    },
    esDesktopRemoto() {
      return _modo === "desktop-remote";
    },
    esperandoLogin() {
      return _esperandoLogin;
    },
    estaDesconectado() {
      return _desconectado;
    },
    comprobarConexion(manual = false) {
      return _comprobarConexion(manual);
    },
    info() {
      return _perfil ? Object.assign({ modo: _modo }, _perfil) : null;
    },
    localApi() {
      return _localApi || (window.pywebview && !this.esRemoto() ? window.pywebview.api : null);
    },

    /** Llamado desde boot() de app.js antes de consultar estado(). */
    async prepararArranque() {
      if (_modo === "web") return true;
      if (!_localApi && window.pywebview && window.pywebview.api) {
        _localApi = window.pywebview.api;
      }
      if (!_localApi) return true;

      // 1) Parámetro --connect <url>
      let connectUrl = "";
      try {
        const sp = new URLSearchParams(window.location.search || "");
        connectUrl = _normalizarUrl(sp.get("connect") || "");
      } catch (_) {}

      let activo = _leerPerfilActivoLS();
      if (!activo && typeof _localApi.remoto_perfiles === "function") {
        try {
          const rp = await _localApi.remoto_perfiles();
          if (rp && rp.activo && rp.activo.url && rp.activo.token) {
            activo = rp.activo;
            _guardarPerfilActivoLS(activo);
          }
        } catch (_) {}
      }

      if (connectUrl) {
        // Si ya tenemos sesión guardada para esa URL, usarla; si no, pedir PIN
        if (activo && _normalizarUrl(activo.url) === connectUrl) {
          _modo = "desktop-remote";
          _perfil = activo;
          window.pywebview = { api: _crearProxyDesktop(activo, _localApi) };
          return true;
        }
        _mostrarReconexionDesktop({ url: connectUrl, nombre: connectUrl });
        return false;
      }

      if (activo) {
        _modo = "desktop-remote";
        _perfil = activo;
        _iniciarMonitorConexion();
        window.pywebview = { api: _crearProxyDesktop(activo, _localApi) };
      }
      return true;
    },

    async conectarDesdeDesktop(url, clave) {
      const apiLoc = this.localApi();
      const u = _normalizarUrl(url);
      if (!u) return { ok: false, mensaje: "Introduce la dirección del servidor Saturn." };
      if (!clave || !String(clave).trim()) return { ok: false, mensaje: "Introduce el PIN o clave del servidor." };
      if (!apiLoc || typeof apiLoc.remoto_probar !== "function") {
        return { ok: false, mensaje: "Solo disponible desde la aplicación de escritorio Saturn." };
      }
      const res = await apiLoc.remoto_probar(u, String(clave).trim());
      if (!res || !res.ok) return res || { ok: false, mensaje: "No se pudo conectar." };
      const perfil = {
        url: res.url || u,
        token: res.token,
        nombre: res.nombre || u,
        solo_lectura: !!res.solo_lectura,
        permite_borrar_disco: !!res.permite_borrar_disco,
      };
      if (typeof apiLoc.remoto_guardar_perfil === "function") {
        await apiLoc.remoto_guardar_perfil(perfil.url, perfil.token, perfil.nombre, true);
      }
      _guardarPerfilActivoLS(perfil);
      _quitarLoginOverlay();
      window.location.href = window.location.href.split("?")[0];
      return { ok: true, perfil };
    },

    async conectarPerfilGuardado(perfil) {
      const apiLoc = this.localApi();
      if (!perfil || !perfil.url) return { ok: false, mensaje: "Perfil inválido." };
      if (perfil.token) {
        // Comprobar si la sesión guardada sigue viva
        try {
          const resp = await fetch(`${_normalizarUrl(perfil.url)}/_auth/status`, {
            headers: { "Authorization": "Bearer " + perfil.token },
            cache: "no-store",
          });
          if (resp.ok) {
            const st = await resp.json();
            if (st && st.ok && st.autenticado) {
              const pOk = {
                url: _normalizarUrl(perfil.url),
                token: perfil.token,
                nombre: st.nombre_servidor || perfil.nombre || perfil.url,
                solo_lectura: !!st.solo_lectura,
                permite_borrar_disco: !!st.permite_borrar_disco,
              };
              if (apiLoc && typeof apiLoc.remoto_guardar_perfil === "function") {
                await apiLoc.remoto_guardar_perfil(pOk.url, pOk.token, pOk.nombre, true);
              }
              _guardarPerfilActivoLS(pOk);
              window.location.href = window.location.href.split("?")[0];
              return { ok: true };
            }
          }
        } catch (_) {}
      }
      _mostrarReconexionDesktop(perfil, "Introduce la clave para volver a autenticar con este servidor.");
      return { ok: false, requiere_login: true };
    },

    async desconectar() {
      if (_modo === "web") {
        try {
          await fetch("/_auth/logout", { method: "POST", credentials: "same-origin" });
        } catch (_) {}
        window.location.reload();
        return;
      }
      const apiLoc = this.localApi();
      const urlAct = (_perfil && _perfil.url) || "";
      _guardarPerfilActivoLS(null);
      if (apiLoc && typeof apiLoc.remoto_eliminar_perfil === "function") {
        try { await apiLoc.remoto_eliminar_perfil(urlAct, true); } catch (_) {}
      }
      _modo = "local";
      _perfil = null;
      window.location.href = window.location.href.split("?")[0];
    },

    descargarArchivo(fileId, nombre = "") {
      const base = global.S && global.S.estado && global.S.estado.download_base;
      if (!base || !fileId) return false;
      const a = document.createElement("a");
      a.href = `${base}${Number(fileId)}`;
      if (nombre) a.download = String(nombre);
      a.rel = "noopener";
      document.body.appendChild(a);
      a.click();
      setTimeout(() => { if (a.parentNode) a.parentNode.removeChild(a); }, 250);
      return true;
    },

    async subirArchivos(files, carpetaDestino = "", onProgress = null) {
      const lista = Array.from(files || []).filter(Boolean);
      if (!lista.length) return { ok: false, subidos: 0, errores: ["No se seleccionaron archivos."], items: [] };
      const base = _modo === "desktop-remote" && _perfil ? _normalizarUrl(_perfil.url) : "";
      const items = [];
      const errores = [];
      for (let i = 0; i < lista.length; i++) {
        const f = lista[i];
        if (typeof onProgress === "function") {
          try { onProgress(i, lista.length, f.name || "archivo"); } catch (_) {}
        }
        const headers = {
          "X-Saturn-Filename": encodeURIComponent(f.name || `subida_${Date.now()}.jpg`),
          "Content-Type": f.type || "application/octet-stream",
        };
        if (carpetaDestino) headers["X-Saturn-Folder"] = encodeURIComponent(String(carpetaDestino));
        if (_modo === "desktop-remote" && _perfil && _perfil.token) {
          headers["Authorization"] = "Bearer " + _perfil.token;
          headers["X-Saturn-Client"] = "desktop";
        }
        try {
          const resp = await fetch(`${base}/_upload`, {
            method: "POST",
            headers,
            body: f,
            credentials: _modo === "desktop-remote" ? "omit" : "same-origin",
          });
          let data = null;
          try { data = await resp.json(); } catch (_) {}
          if (!resp.ok || !data || !data.ok) {
            errores.push(`${f.name || "archivo"}: ${(data && data.mensaje) || `HTTP ${resp.status}`}`);
          } else {
            items.push(data);
          }
        } catch (err) {
          errores.push(`${f.name || "archivo"}: ${(err && err.message) || "error de red"}`);
        }
      }
      if (typeof onProgress === "function") {
        try { onProgress(lista.length, lista.length, ""); } catch (_) {}
      }
      if (items.length) {
        try {
          if (typeof global.refrescar === "function") await global.refrescar();
          if (global.S && global.S.vista === "carpetas" && typeof global.fmCargar === "function") {
            await global.fmCargar(null, false);
          } else if (typeof global.renderVista === "function") {
            await global.renderVista();
          }
        } catch (_) {}
      }
      return { ok: items.length > 0, subidos: items.length, errores, items };
    },
  };

  global.SaturnRemote = SaturnRemote;

  // Si abrimos Saturn desde un navegador web externo (sin pywebview), iniciar autenticación web
  if (!window.pywebview) {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", () => { _detectarModoWeb(); });
    } else {
      _detectarModoWeb();
    }
  }
})(typeof window !== "undefined" ? window : globalThis);
