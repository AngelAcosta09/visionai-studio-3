"""Escala de progreso monótona para tareas largas (docs/auditoria-progreso-tareas.md §4.1).

Las tareas con subfases que reinician su propio contador hacen que la barra de la UI retroceda o se
quede clavada en 0 % / 4 % mientras corre trabajo pesado (SHA-256, huellas visuales, DINOv2…).
``EscalaProgreso`` traduce los eventos de todas las fases a una única escala global de permilenia
(0..1000): cada fase ocupa un tramo con peso asignado; dentro del tramo el avance nunca retrocede y
al pasar de fase solo avanza.

Convenciones:

- La emisión siempre es ``emitir(permil, 1000, etiqueta)`` para que el porcentaje actual del
  frontend (``100 * hecho / total``) siga funcionando sin cambios.
- Si ``total <= 0`` no se emite nada: cero inventado ni porcentajes falsos.
- Una etiqueta desconocida dentro de una fase con subtramos reutiliza el tramo de la última
  subfase casada (o el tramo completo de la fase si aún no hubo ninguna).

Sin dependencias más allá de la stdlib; ``core/`` no debe importar ``gui_web``.
"""
from __future__ import annotations

# Tramos por defecto del indexado (§4.1): escaneo 0-20 ‰, análisis 20-820 ‰, dedup 820-960 ‰,
# manifiesto 960-990 ‰, exportación 990-1000 ‰.
FASES_INDEXADO = [
    ("escaneo", 20),
    ("analisis", 800),
    # El tramo de dedup enruta por etiqueta a sus subfases (pesos sobre los 140 ‰), en orden
    # temporal real y con patrones disjuntos: "Comparando similares…" casa con ("comparando",)
    # y "Confirmando similares en GPU (DINOv2)…" con ("dinov2"/"confirmando",).
    ("dedup", 140, [
        (("comprobando",), 5),             # "Comprobando archivos del catálogo…"
        (("cabeceras", "colas"), 10),      # "Comparando cabeceras y colas…"
        (("sha-256", "byte a byte"), 15),  # "Verificando copias byte a byte (SHA-256)…"
        (("huella",), 50),                 # "Calculando huellas visuales…" (+ variantes)
        (("comparando",), 15),             # "Comparando similares…" (sin "similares": la de DINOv2 también lo lleva)
        (("dinov2", "confirmando"), 5),    # "Confirmando similares en GPU (DINOv2)…"
    ]),
    ("manifiesto", 30),
    ("exportacion", 10),
]

# Fases planas para las tareas de duplicados de api_duplicados.py (§4.4): el envoltorio enruta cada
# evento por etiqueta al tramo que le corresponde; la barra global queda monótona. Orden = orden
# temporal real de emisión; patrones disjuntos ("Confirmando similares… (DINOv2)" también lleva
# "similares", por eso comparación casa con "comparando" y confirmación con "dinov2").
FASES_DUPLICADOS_TAREA = [
    ("comprobacion", 5, (("comprobando",),)),
    ("cabeceras", 10, (("cabeceras", "colas"),)),
    ("sha256", 15, (("sha-256", "byte a byte"),)),
    ("huellas", 45, (("huella",),)),
    ("comparacion", 20, (("comparando",),)),
    ("dinov2", 5, (("dinov2", "confirmando"),)),
]


def _coincide(etiqueta: str, patrones) -> bool:
    if not etiqueta or not patrones:
        return False
    txt = str(etiqueta).lower()
    return any(p in txt for p in patrones)


class EscalaProgreso:
    """Emisor monótono ``(hecho, total=1000, etiqueta)`` sobre un callback.

    ``fases`` acepta entradas ``(clave, peso)`` o ``(clave, peso, subfases)``, donde ``subfases``
    es una lista de ``((patrones,), peso)``: las etiquetas que casen con un patrón se mapean al
    subtramo correspondiente dentro del tramo de la fase. Los pesos se normalizan entre sí.
    """

    def __init__(self, emitir, fases):
        self._emitir = emitir if callable(emitir) else (lambda *_a, **_k: None)
        self._fases = []  # [(clave, peso, subs|None)]
        self._pats_top = {}  # clave -> patrones de nivel superior (para por_etiqueta/envoltorios)
        total_peso = 0.0
        for entry in fases or []:
            clave, peso = entry[0], float(entry[1])
            subs = None
            pats_top = ()
            if len(entry) > 2 and entry[2]:
                third = list(entry[2])
                first = third[0]
                es_subs = (isinstance(first, (tuple, list)) and len(first) == 2
                           and isinstance(first[1], (int, float)))
                if es_subs:
                    # Formato subfases: [((patrones…), peso), …]
                    tot_sub = sum(float(w) for _p, w in third) or 1.0
                    subs = [(tuple(p), float(w) / tot_sub) for p, w in third]
                else:
                    # Formato plano de etiqueta: el tercer elemento es un grupo de patrones
                    pats_flat = first if isinstance(first, (tuple, list)) else (first,)
                    pats_top = tuple(str(p) for p in pats_flat)
            self._pats_top[clave] = pats_top
            total_peso += max(peso, 0.0)
            self._fases.append([clave, peso, subs])
        total_peso = total_peso or 1.0
        base = 0.0
        self._tramos = {}
        self._patrones_fase = []  # [(clave, patrones)] en orden, para por_etiqueta()
        for fila in self._fases:
            span = max(fila[1], 0.0) / total_peso * 1000.0
            self._tramos[fila[0]] = (base, span, fila[2])
            pats = self._pats_top.get(fila[0]) or ()
            if not pats and fila[2]:
                pats = fila[2][0][0]  # la primera subfase hace de patrón representativo
            self._patrones_fase.append((fila[0], tuple(pats)))
            base += span
        self._ultima = -1        # monotonía: nunca se emite por debajo de este valor
        self._ultimo_casado = None  # última fase casada por etiqueta (fallback de por_etiqueta)

    def fase(self, clave, hecho, total, etiqueta=None):
        """Mapea un evento (hecho/total) de la subfase ``clave`` a la escala global."""
        try:
            total_i = int(total)
        except (TypeError, ValueError):
            return
        if total_i <= 0:
            return  # sin trabajo medible: no emitir (evita el 0/0 y el 4 % falso)
        tramo = self._tramos.get(clave)
        if not tramo:
            return
        base, span, subs = tramo
        try:
            frac = max(0.0, min(1.0, float(hecho) / float(total_i)))
        except (TypeError, ValueError):
            return
        b, s = base, span
        if subs and etiqueta is not None:
            sub_base = base
            for patrones, w in subs:
                if _coincide(etiqueta, patrones):
                    b, s = sub_base, span * w
                    self._ultimo_casado = clave
                    break
                sub_base += span * w
        permil = int(round(b + s * frac))
        if permil < self._ultima:
            return  # monotonía estricta: los reinicios de escala de cada subfase se absorben
        self._ultima = permil
        self._emitir(permil, 1000, str(etiqueta) if etiqueta else "")

    def fin(self, etiqueta="Completado"):
        """Emite el cierre: 1000 ‰ con la etiqueta dada."""
        if self._ultima >= 1000:
            return
        self._ultima = 1000
        self._emitir(1000, 1000, str(etiqueta))

    def por_etiqueta(self, hecho, total, etiqueta=""):
        """Enruta el evento a la fase cuyo patrón case con ``etiqueta`` y emite dentro de su tramo.

        Si ninguna casa, se reutiliza la última fase casada (y si aún no hubo ninguna, la primera).
        """
        for clave, pats in self._patrones_fase:
            if _coincide(etiqueta, pats):
                self.fase(clave, hecho, total, etiqueta)
                return
        fallback = self._ultimo_casado or (self._fases[0][0] if self._fases else None)
        if fallback:
            self.fase(fallback, hecho, total, etiqueta)


def envoltorio_etiquetas(emitir, fases=FASES_DUPLICADOS_TAREA):
    """Devuelve ``fn(hecho, total, etiqueta='')`` listo para sustituir un ``reportar`` directo.

    Uso (api_duplicados): las funciones de ``core`` reportan con escalas distintas por subfase; el
    envoltorio las proyecta a una única escala monótona 0..1000.
    """
    esc = EscalaProgreso(emitir, fases)
    return lambda h, t, m="": esc.por_etiqueta(h, t, m or "")