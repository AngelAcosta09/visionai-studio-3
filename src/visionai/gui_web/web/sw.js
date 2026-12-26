"use strict";
/* Saturn PWA Service Worker — habilita instalación móvil/escritorio sin cachear
   respuestas privadas (/media, /_api, /_auth, /_upload, /download). */

self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", event => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("fetch", () => {
  /* Passthrough nativo: mantiene siempre datos y sesiones frescas del servidor local. */
});
