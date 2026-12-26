"use strict";
/* ============================================================================
   VisionAI Studio 3 — Motor extensible de temas (web/js/themes.js)
   Sincroniza los temas integrados y cualquier tema personalizado `.json` de
   `web/themes/custom/` con la barra superior (#dotsTemas), Ajustes, los tokens
   CSS y el color de la barra de título nativa (DWM).
   ==========================================================================*/

(function (global) {
  const _registro = [];

  function _cssVarsDe(obj) {
    if (!obj || typeof obj !== "object") return "";
    const lineas = [];
    for (const [k, v] of Object.entries(obj)) {
      if (!/^--[a-zA-Z0-9_-]{1,48}$/.test(k)) continue;
      const val = String(v ?? "").trim();
      if (!val || val.includes("}") || /<\/style/i.test(val)) continue;
      lineas.push(`${k}:${val}`);
    }
    return lineas.join(";");
  }

  function registrarTemas(lista) {
    if (!Array.isArray(lista) || !lista.length) return;
    _registro.length = 0;
    for (const t of lista) {
      if (!t || !t.id) continue;
      _registro.push(t);
      if (typeof global.COLORES_BARRA_TITULO === "object" && global.COLORES_BARRA_TITULO && t.fondos) {
        if (t.fondos.oscuro) global.COLORES_BARRA_TITULO[`${t.id}:oscuro`] = t.fondos.oscuro;
        if (t.fondos.claro) global.COLORES_BARRA_TITULO[`${t.id}:claro`] = t.fondos.claro;
      }
    }
    inyectarCssPersonalizados();
    sincronizarDotsTemas();
  }

  function listarTemas(fallback) {
    if (_registro.length) return _registro;
    if (Array.isArray(fallback)) {
      return fallback.map(([id, nombre, descripcion]) => ({
        id, nombre, descripcion, personalizado: false,
      }));
    }
    return [];
  }

  function buscarTema(id, fallback) {
    const lista = listarTemas(fallback);
    return lista.find(t => t.id === id) || null;
  }

  function inyectarCssPersonalizados() {
    if (typeof document === "undefined" || !document.head) return;
    let st = document.getElementById("visionai-custom-themes");
    const bloques = [];
    for (const t of _registro) {
      if (!t.personalizado) continue;
      const id = t.id;
      const tokOsc = Object.assign({}, (t.tokens && t.tokens.oscuro) || {});
      const tokCla = Object.assign({}, (t.tokens && t.tokens.claro) || {});
      if (t.fondos && t.fondos.oscuro && !tokOsc["--app-bg"]) tokOsc["--app-bg"] = t.fondos.oscuro;
      if (t.fondos && t.fondos.claro && !tokCla["--app-bg"]) tokCla["--app-bg"] = t.fondos.claro;
      if (!tokOsc["--sb"]) tokOsc["--sb"] = "rgba(255,255,255,.22)";
      if (!tokOsc["--sb-hi"]) tokOsc["--sb-hi"] = "rgba(255,255,255,.42)";
      if (!tokCla["--sb"]) tokCla["--sb"] = "rgba(0,0,0,.20)";
      if (!tokCla["--sb-hi"]) tokCla["--sb-hi"] = "rgba(0,0,0,.38)";

      const cssOsc = _cssVarsDe(tokOsc);
      const cssCla = _cssVarsDe(tokCla);
      if (cssOsc) bloques.push(`body[data-th="${id}"]{${cssOsc}}`);
      if (cssCla) bloques.push(`body.light[data-th="${id}"]{${cssCla}}`);
      if (t.muestra) {
        bloques.push(`.dot-th[data-tema="${id}"]{background:${t.muestra}}`);
        bloques.push(`.sw-${id}{background:${t.muestra}}`);
      }
      if (t.css_extra && !/<\/style/i.test(t.css_extra)) {
        bloques.push(t.css_extra);
      }
    }
    if (!bloques.length) {
      if (st) st.remove();
      return;
    }
    if (!st) {
      st = document.createElement("style");
      st.id = "visionai-custom-themes";
      document.head.appendChild(st);
    }
    st.textContent = bloques.join("\n");
  }

  function sincronizarDotsTemas() {
    if (typeof document === "undefined") return;
    const cont = document.getElementById("dotsTemas");
    if (!cont) return;
    // Eliminar puntos de temas personalizados anteriores que ya no existan
    const vivos = new Set(_registro.map(t => t.id));
    cont.querySelectorAll('.dot-th[data-custom="1"]').forEach(el => {
      if (!vivos.has(el.dataset.tema)) el.remove();
    });
    for (const t of _registro) {
      if (!cont.querySelector(`.dot-th[data-tema="${t.id}"]`)) {
        const b = document.createElement("button");
        b.className = "dot-th";
        b.dataset.tema = t.id;
        b.dataset.accion = "tema";
        if (t.personalizado) b.dataset.custom = "1";
        b.title = `${t.nombre}${t.descripcion ? " · " + t.descripcion : ""}`;
        b.setAttribute("aria-label", `Tema ${t.nombre}`);
        // Fila con muestra + nombre (el popover de apariencia lista temas legibles,
        // NN/g #6 «reconocer en vez de recordar»).
        const swI = document.createElement("i");
        swI.className = "dot-sw";
        if (t.muestra) swI.style.background = t.muestra;
        const lbl = document.createElement("span");
        lbl.className = "dot-lbl";
        lbl.textContent = t.nombre;
        b.appendChild(swI);
        b.appendChild(lbl);
        cont.appendChild(b);
      }
    }
    if (typeof global.S === "object" && global.S && global.S.tema) {
      cont.querySelectorAll(".dot-th").forEach(b => {
        b.classList.toggle("on", b.dataset.tema === global.S.tema);
      });
    }
  }

  global.VisionAIThemes = {
    registrarTemas,
    listarTemas,
    buscarTema,
    inyectarCssPersonalizados,
    sincronizarDotsTemas,
  };
})(typeof window !== "undefined" ? window : globalThis);
