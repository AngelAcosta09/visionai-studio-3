"""Taxonomía integrada de etiquetas para la clasificación automática (CLS-1/ETQ-1).

El usuario pidió (dic 2026) «un montón de etiquetas» para que la IA catalogue
fotos y vídeos sin escribir nada a mano. Cada entrada es un par
`(español, inglés)`:

- El ESPAÑOL es lo que se muestra y se busca en la interfaz (categorías,
  etiquetas automáticas, facets).
- El INGLÉS es lo que se embebe con SigLIP 2: el modelo `timm/ViT-B-16-SigLIP2`
  es monolingüe en inglés y sus embeddings de texto rinden mucho mejor en ese
  idioma; traducir el prompt al embedder mejora la precisión cero-shot sin
  cambiar lo que ve el usuario.

Las etiquetas se eligen como sustantivos cortos y visuales (lo que funciona
mejor en cero-shot con CLIP/SigLIP). Nombres únicos dentro de cada lista;
`MAP_ES_EN` los traduce al prompt en inglés que se embebe y `MAP_EN_ES` hace
el camino inverso.
"""
from __future__ import annotations

TAXONOMIA: dict[str, list[tuple[str, str]]] = {
    "Personas y eventos": [
        ("retrato", "portrait"),
        ("selfie", "selfie"),
        ("grupo de personas", "group of people"),
        ("niño", "child"),
        ("bebé", "baby"),
        ("ancianos", "elderly people"),
        ("familia", "family"),
        ("pareja", "couple"),
        ("boda", "wedding"),
        ("cumpleaños", "birthday party"),
        ("fiesta", "party"),
        ("graduación", "graduation"),
        ("disfraz", "costume"),
        ("multitud", "crowd"),
    ],
    "Animales": [
        ("perro", "dog"),
        ("gato", "cat"),
        ("pájaros", "birds"),
        ("caballo", "horse"),
        ("vacas y ovejas", "cattle and sheep"),
        ("delfines", "dolphins"),
        ("peces", "fish"),
        ("insectos", "insects"),
        ("mariposas", "butterflies"),
        ("animales salvajes", "wildlife"),
        ("crías de animales", "baby animals"),
        ("conejos", "rabbits"),
        ("tortugas", "turtles"),
        ("ardillas", "squirrels"),
    ],
    "Naturaleza y paisaje": [
        ("playa", "beach"),
        ("montaña", "mountain"),
        ("bosque", "forest"),
        ("lago", "lake"),
        ("río", "river"),
        ("cascada", "waterfall"),
        ("atardecer", "sunset"),
        ("amanecer", "sunrise"),
        ("cielo estrellado", "starry sky"),
        ("arcoíris", "rainbow"),
        ("nieve", "snow"),
        ("flores", "flowers"),
        ("jardín", "garden"),
        ("desierto", "desert"),
        ("campo", "countryside"),
        ("isla", "island"),
        ("mar y océano", "ocean"),
        ("pradera", "meadow"),
    ],
    "Comida y bebida": [
        ("comida", "food"),
        ("pizza", "pizza"),
        ("pastel", "cake"),
        ("postres", "dessert"),
        ("café", "coffee"),
        ("vino", "wine"),
        ("cócteles", "cocktails"),
        ("cerveza", "beer"),
        ("frutas", "fruit"),
        ("ensalada", "salad"),
        ("sushi", "sushi"),
        ("hamburguesas", "hamburgers"),
        ("tacos", "tacos"),
        ("pan", "bread"),
    ],
    "Ciudad y arquitectura": [
        ("ciudad", "city"),
        ("calle", "street"),
        ("arquitectura", "architecture"),
        ("rascacielos", "skyscrapers"),
        ("puente", "bridge"),
        ("monumento", "monument"),
        ("iglesia", "church"),
        ("castillo", "castle"),
        ("grafiti", "graffiti"),
        ("mercado callejero", "street market"),
        ("metro", "subway"),
        ("horizonte urbano", "city skyline"),
        ("interior de casa", "home interior"),
        ("museo", "museum"),
    ],
    "Transporte": [
        ("coche", "car"),
        ("motocicleta", "motorcycle"),
        ("bicicleta", "bicycle"),
        ("autobús", "bus"),
        ("tren", "train"),
        ("avión", "airplane"),
        ("barco", "boat"),
        ("camión", "truck"),
        ("ferry", "ferry"),
        ("tractor", "tractor"),
        ("coche clásico", "vintage car"),
    ],
    "Actividades y deportes": [
        ("ejercicio", "workout"),
        ("yoga", "yoga"),
        ("corriendo", "running"),
        ("natación", "swimming"),
        ("esquí", "skiing"),
        ("snowboard", "snowboard"),
        ("senderismo", "hiking"),
        ("campamento", "camping"),
        ("pesca", "fishing"),
        ("bailando", "dancing"),
        ("tocando música", "playing music"),
        ("leyendo", "reading"),
        ("cocinando", "cooking"),
        ("videojuegos", "video games"),
        ("fútbol", "soccer"),
        ("baloncesto", "basketball"),
        ("tenis", "tennis"),
        ("surf", "surfing"),
        ("skate", "skateboarding"),
        ("gimnasio", "gym"),
    ],
    "Objetos": [
        ("ordenador", "laptop"),
        ("teléfono móvil", "smartphone"),
        ("cámara", "camera"),
        ("reloj", "watch"),
        ("juguetes", "toys"),
        ("libros", "books"),
        ("ropa", "clothes"),
        ("zapatos", "shoes"),
        ("gafas de sol", "sunglasses"),
        ("joyas", "jewelry"),
        ("muebles", "furniture"),
        ("instrumentos musicales", "musical instruments"),
    ],
    "Hogar y decoración": [
        ("sala de estar", "living room"),
        ("cocina", "kitchen"),
        ("dormitorio", "bedroom"),
        ("baño", "bathroom"),
        ("decoración navideña", "christmas decorations"),
        ("globos", "balloons"),
        ("velas", "candles"),
        ("plantas de interior", "houseplants"),
        ("escritorio", "home office"),
        ("escaleras", "staircase"),
    ],
    "Arte, pantallas y tecnología": [
        ("ilustración", "illustration"),
        ("dibujo a lápiz", "pencil drawing"),
        ("patrones abstractos", "abstract patterns"),
        ("interfaz de videojuego", "video game interface"),
        ("personaje animado", "animated character"),
        ("animatrónico", "animatronic character"),
        ("robot aspirador", "robot vacuum cleaner"),
        ("retrato en espejo", "mirror portrait"),
        ("interfaz de usuario", "user interface"),
        ("texto superpuesto", "text overlay"),
        ("documento impreso", "printed document"),
        ("cuaderno", "notebook"),
        ("monopatín", "skateboard"),
    ],
    "Documentos y varios": [
        ("documentos", "documents"),
        ("recibos", "receipts"),
        ("captura de pantalla", "screenshot"),
        ("memes", "memes"),
        ("carteles", "posters"),
        ("mapas", "maps"),
        ("notas manuscritas", "handwritten notes"),
        ("diplomas", "diplomas"),
        ("obras de arte", "paintings"),
        ("entradas de evento", "event tickets"),
    ],
}

# Listas planas en el mismo orden (los tests verifican la correspondencia).
LISTA_ES: list[str] = [es for pares in TAXONOMIA.values() for es, _en in pares]
LISTA_PROMPTS: list[str] = [en for pares in TAXONOMIA.values() for _es, en in pares]
MAP_EN_ES: dict[str, str] = {en: es for es, en in
                             ((es, en) for pares in TAXONOMIA.values() for es, en in pares)}
# la UI y el pipeline trabajan con nombres en ESPAÑOL y necesitan el prompt
# en inglés para embeber (SigLIP 2 rinde mejor en inglés)
MAP_ES_EN: dict[str, str] = {es: en for pares in TAXONOMIA.values() for es, en in pares}
TOTAL: int = len(LISTA_ES)

# Invariantes de integridad (se comprobaron al añadirlas; baratas de mantener).
assert len(set(LISTA_ES)) == TOTAL, "nombres en español duplicados en la taxonomía"
assert len(set(LISTA_PROMPTS)) == TOTAL, "prompts en inglés duplicados en la taxonomía"