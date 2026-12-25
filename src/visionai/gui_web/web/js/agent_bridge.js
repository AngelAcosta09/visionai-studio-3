"use strict";
/* ============================================================================
   VisionAI Studio 3 — Puente estructurado para agentes (`window.VisionAIAgent`)
   Permite que un agente de automatización de interfaz inspeccione el estado
   actual de la app y ejecute acciones deterministas sin depender de selectores
   CSS frágiles. 100 % local, sin red.
   ==========================================================================*/

(function (global) {
  const VisionAIAgent = {
    version: "3.1.0",

    capabilities() {
      const apiObj = typeof API === "function" ? API() : null;
      const metodosApi = apiObj
        ? Object.keys(apiObj).filter(k => typeof apiObj[k] === "function").sort()
        : [];
      return {
        version: this.version,
        vistas: ["galeria", "albumes", "personas", "duplicados", "carpetas", "mejorar", "papelera", "informe", "ajustes"],
        metodosBridge: [
          "getState",
          "navigate",
          "goBack",
          "goForward",
          "openFolder",
          "selectFolders",
          "selectFiles",
          "extractToParent",
          "clearSelection",
          "openVisor",
          "closeVisor",
          "selectVideoTimestamps",
          "runAction",
          "callApi",
        ],
        metodosApi,
      };
    },

    getState() {
      const fm = S.fm || {};
      const nh = S.navHist || { stack: [], idx: -1 };
      return {
        vista: S.vista,
        tema: S.tema,
        modo: S.modo,
        gridPerfecto: !!S.gridPerfecto,
        tamThumb: Number(S.tamThumb || 220),
        tareaActiva: !!S.tareaActiva,
        visorAbierto: !!(document.querySelector("#visor") && document.querySelector("#visor").classList.contains("on")),
        visorId: S.visorId,
        visorRutaActual: S.visorRutaActual || null,
        visorTiemposSel: S.visorTiemposSel ? Array.from(S.visorTiemposSel) : [],
        historial: { idx: nh.idx, total: Array.isArray(nh.stack) ? nh.stack.length : 0 },
        seleccionGlobal: Array.from(S.sel || []),
        carpetas: {
          ruta: fm.ruta || "",
          disco: fm.datos && fm.datos.disco ? fm.datos.disco.raiz : null,
          nCarpetas: fm.datos && fm.datos.carpetas ? fm.datos.carpetas.length : 0,
          nArchivos: fm.datos && fm.datos.archivos ? fm.datos.archivos.length : 0,
          selCarpetas: fm.selDirs ? Array.from(fm.selDirs) : [],
          selArchivos: fm.sel ? Array.from(fm.sel) : [],
          modoSel: !!fm.modoSel,
        },
        duplicados: S.dups
          ? {
              fuente: S.dups.fuente || null,
              carpetaOrigen: S.dups.carpeta_origen || null,
              grupos: Array.isArray(S.dups.grupos) ? S.dups.grupos.length : 0,
            }
          : null,
      };
    },

    async navigate(vista) {
      if (typeof go !== "function") return { ok: false, mensaje: "go() no disponible" };
      await go(String(vista || "galeria"));
      return { ok: true, vista: S.vista };
    },

    async goBack() {
      if (typeof navegarHistorialAtras !== "function") return { ok: false, mensaje: "Historial no disponible" };
      await navegarHistorialAtras(false);
      return { ok: true, vista: S.vista, ruta: (S.fm && S.fm.ruta) || "" };
    },

    async goForward() {
      if (typeof navegarHistorialAdelante !== "function") return { ok: false, mensaje: "Historial no disponible" };
      await navegarHistorialAdelante(false);
      return { ok: true, vista: S.vista, ruta: (S.fm && S.fm.ruta) || "" };
    },

    async openFolder(ruta = "") {
      if (S.vista !== "carpetas" && typeof go === "function") {
        await go("carpetas");
      }
      if (typeof fmCargar === "function") {
        await fmCargar(String(ruta || ""));
        return { ok: true, ruta: S.fm ? S.fm.ruta : "" };
      }
      return { ok: false, mensaje: "Gestor de carpetas no inicializado" };
    },

    selectFolders(rutas = []) {
      if (!S.fm) return { ok: false };
      S.fm.sel.clear();
      S.fm.selDirs = new Set((rutas || []).map(String));
      S.fm.modoSel = S.fm.selDirs.size > 0;
      if (typeof pintaSelFm === "function") pintaSelFm();
      return { ok: true, n: S.fm.selDirs.size };
    },

    selectFiles(rutas = []) {
      if (!S.fm) return { ok: false };
      S.fm.selDirs.clear();
      S.fm.sel = new Set((rutas || []).map(String));
      S.fm.modoSel = S.fm.sel.size > 0;
      if (typeof pintaSelFm === "function") pintaSelFm();
      return { ok: true, n: S.fm.sel.size };
    },

    async extractToParent(rutasArchivos = [], rutasCarpetas = [], fileIds = []) {
      if (typeof safe !== "function") return { ok: false, mensaje: "Puente API no disponible" };
      const r = await safe("gestor_sacar_de_carpeta", rutasArchivos || [], rutasCarpetas || [], fileIds || []);
      if (r && r.ok && S.vista === "carpetas" && typeof fmCargar === "function") {
        await fmCargar(null, true);
      }
      return r || { ok: false };
    },

    clearSelection() {
      S.sel.clear();
      S.modoSel = false;
      if (typeof pintaSel === "function") pintaSel();
      if (S.fm) {
        S.fm.sel.clear();
        S.fm.selDirs.clear();
        S.fm.modoSel = false;
        if (typeof pintaSelFm === "function") pintaSelFm();
      }
      return { ok: true };
    },

    async openVisor(idOrPath) {
      if (typeof idOrPath === "number" && typeof abrirVisor === "function") {
        await abrirVisor(idOrPath);
        return { ok: true, visorId: S.visorId };
      }
      if (typeof idOrPath === "string" && typeof abrirVisorRuta === "function") {
        await abrirVisorRuta(idOrPath, [{ ruta: idOrPath }]);
        return { ok: true, visorRutaActual: S.visorRutaActual };
      }
      return { ok: false, mensaje: "Proporciona un file_id numérico o una ruta de archivo." };
    },

    closeVisor() {
      if (typeof cerrarVisor === "function") cerrarVisor();
      return { ok: true };
    },

    selectVideoTimestamps(linkIds = []) {
      if (!S.visorTiemposSel) return { ok: false };
      S.visorTiemposSel = new Set((linkIds || []).map(Number).filter(Boolean));
      if (typeof _pintaSelTiemposVisor === "function") _pintaSelTiemposVisor();
      return { ok: true, n: S.visorTiemposSel.size };
    },

    async runAction(accion, dataset = {}) {
      if (typeof manejarAccion !== "function") return { ok: false, mensaje: "manejarAccion no disponible" };
      const fakeBtn = {
        dataset: Object.assign({ accion: String(accion || "") }, dataset || {}),
        classList: { toggle() {}, add() {}, remove() {} },
        setAttribute() {},
      };
      await manejarAccion(fakeBtn, null);
      return { ok: true, accion };
    },

    async callApi(method, ...args) {
      if (typeof api !== "function") return { ok: false, mensaje: "Puente API no disponible" };
      return api(String(method), ...args);
    },
  };

  global.VisionAIAgent = VisionAIAgent;
})(typeof window !== "undefined" ? window : globalThis);
