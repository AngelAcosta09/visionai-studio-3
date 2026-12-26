"""Generador de códigos QR en SVG 100 % offline (ISO/IEC 18004, ECC-L, v1–v6).

Sin dependencias externas ni llamadas de red (const. #5): genera un QR válido
para URLs de hasta 134 bytes (p. ej. ``http://192.168.1.100:8765``).
"""
from __future__ import annotations

# (version, size, total_data_cw, ec_cw_per_block, num_blocks, align_centers)
_VERSIONS = (
    (1, 21, 19, 7, 1, ()),
    (2, 25, 34, 10, 1, (6, 18)),
    (3, 29, 55, 15, 1, (6, 22)),
    (4, 33, 80, 20, 1, (6, 26)),
    (5, 37, 108, 26, 1, (6, 30)),
    (6, 41, 136, 18, 2, (6, 34)),
)

# Tablas GF(256) con polinomio primitivo 0x11D
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        nxt = [0] * (len(poly) + 1)
        root = _EXP[i]
        for j, coeff in enumerate(poly):
            nxt[j] ^= coeff
            nxt[j + 1] ^= _gf_mul(coeff, root)
        poly = nxt
    return poly


def _rs_remainder(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator(ec_len)
    rem = [0] * ec_len
    for byte in data:
        factor = byte ^ rem[0]
        rem = rem[1:] + [0]
        for i in range(ec_len):
            rem[i] ^= _gf_mul(gen[i + 1], factor)
    return rem


def _format_bits(mask: int) -> int:
    """Devuelve los 15 bits de formato para nivel ECC-L (01) y máscara 0..7."""
    data = (0b01 << 3) | (mask & 0b111)
    rem = data << 10
    for shift in range(4, -1, -1):
        if rem & (1 << (shift + 10)):
            rem ^= 0x537 << shift
    return ((data << 10) | rem) ^ 0x5412


def _encode_data_bits(payload: bytes, data_cw: int) -> list[int]:
    bits: list[int] = []

    def push(val: int, length: int) -> None:
        for i in range(length - 1, -1, -1):
            bits.append((val >> i) & 1)

    # Modo Byte (0100) + longitud en 8 bits (válido para versiones 1..9)
    push(0b0100, 4)
    push(len(payload), 8)
    for b in payload:
        push(b, 8)

    cap_bits = data_cw * 8
    term = min(4, cap_bits - len(bits))
    push(0, term)
    while len(bits) % 8 != 0:
        bits.append(0)

    out: list[int] = []
    for i in range(0, len(bits), 8):
        v = 0
        for b in bits[i:i + 8]:
            v = (v << 1) | b
        out.append(v)

    pad = (0xEC, 0x11)
    idx = 0
    while len(out) < data_cw:
        out.append(pad[idx & 1])
        idx += 1
    return out


def _interleave_codewords(data: list[int], ec_len: int, blocks: int) -> list[int]:
    blk_len = len(data) // blocks
    data_blks = [data[i * blk_len:(i + 1) * blk_len] for i in range(blocks)]
    ec_blks = [_rs_remainder(b, ec_len) for b in data_blks]
    out: list[int] = []
    for i in range(blk_len):
        for b in data_blks:
            out.append(b[i])
    for i in range(ec_len):
        for e in ec_blks:
            out.append(e[i])
    return out


def _place_function_patterns(size: int, aligns: tuple[int, ...]) -> tuple[list[list[int]], list[list[bool]]]:
    grid = [[0] * size for _ in range(size)]
    func = [[False] * size for _ in range(size)]

    def set_fn(r: int, c: int, val: int) -> None:
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = val
            func[r][c] = True

    # 3 patrones buscadores + separadores
    for r0, c0 in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if 0 <= r < size and 0 <= c < size:
                    on = (0 <= dr <= 6 and 0 <= dc <= 6) and (
                        dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4)
                    )
                    set_fn(r, c, 1 if on else 0)

    # Patrones de alineación
    for r0 in aligns:
        for c0 in aligns:
            if func[r0][c0]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    on = max(abs(dr), abs(dc)) != 1
                    set_fn(r0 + dr, c0 + dc, 1 if on else 0)

    # Patrones de sincronización (timing)
    for i in range(8, size - 8):
        set_fn(6, i, 1 if (i % 2 == 0) else 0)
        set_fn(i, 6, 1 if (i % 2 == 0) else 0)

    # Módulo oscuro fijo
    set_fn(size - 8, 8, 1)

    # Reservar celdas de información de formato
    for i in range(9):
        if i != 6:
            func[8][i] = True
            func[i][8] = True
    for i in range(8):
        func[8][size - 1 - i] = True
        func[size - 1 - i][8] = True

    return grid, func


def _apply_format(grid: list[list[int]], size: int, mask: int) -> None:
    bits = _format_bits(mask)
    # Fila 8 y columna 8 alrededor del buscador superior izquierdo
    coords_a = [
        (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
        (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
    ]
    # Borde inferior izquierdo y superior derecho
    coords_b = [
        (size - 1, 8), (size - 2, 8), (size - 3, 8), (size - 4, 8),
        (size - 5, 8), (size - 6, 8), (size - 7, 8),
        (8, size - 8), (8, size - 7), (8, size - 6), (8, size - 5),
        (8, size - 4), (8, size - 3), (8, size - 2), (8, size - 1),
    ]
    for i in range(15):
        bit = (bits >> (14 - i)) & 1
        r1, c1 = coords_a[i]
        r2, c2 = coords_b[i]
        grid[r1][c1] = bit
        grid[r2][c2] = bit


def _mask_cond(mask: int, r: int, c: int) -> bool:
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask == 5:
        return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0


def _penalty(grid: list[list[int]]) -> int:
    n = len(grid)
    score = 0
    # Regla 1: rachas horizontales y verticales >= 5
    for r in range(n):
        run = 1
        for c in range(1, n):
            if grid[r][c] == grid[r][c - 1]:
                run += 1
                if run == 5:
                    score += 3
                elif run > 5:
                    score += 1
            else:
                run = 1
    for c in range(n):
        run = 1
        for r in range(1, n):
            if grid[r][c] == grid[r - 1][c]:
                run += 1
                if run == 5:
                    score += 3
                elif run > 5:
                    score += 1
            else:
                run = 1
    # Regla 2: bloques 2x2
    for r in range(n - 1):
        for c in range(n - 1):
            v = grid[r][c]
            if v == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]:
                score += 3
    # Regla 3: penalizar patrones tipo buscador (1:1:3:1:1 con zona blanca) en filas/columnas
    pat1 = (1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0)
    pat2 = (0, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1)
    for r in range(n):
        row = grid[r]
        for c in range(n - 10):
            seg = tuple(row[c:c + 11])
            if seg == pat1 or seg == pat2:
                score += 40
    for c in range(n):
        for r in range(n - 10):
            seg = tuple(grid[r + k][c] for k in range(11))
            if seg == pat1 or seg == pat2:
                score += 40
    # Regla 4: balance oscuro/claro
    dark = sum(sum(row) for row in grid)
    pct = abs(dark * 100 // (n * n) - 50) // 5
    score += pct * 10
    return score


def qr_matrix(texto: str) -> list[list[int]]:
    """Codifica `texto` en una matriz binaria QR (1=oscuro, 0=claro)."""
    payload = str(texto or "").encode("utf-8")
    elegida = None
    for ver in _VERSIONS:
        if len(payload) <= ver[2] - 2:
            elegida = ver
            break
    if elegida is None:
        raise ValueError(f"Texto demasiado largo para QR compacto ({len(payload)} bytes; máx 134).")

    _v, size, data_cw, ec_len, blocks, aligns = elegida
    data = _encode_data_bits(payload, data_cw)
    codewords = _interleave_codewords(data, ec_len, blocks)
    bitstream = [(cw >> b) & 1 for cw in codewords for b in range(7, -1, -1)]

    base_grid, func = _place_function_patterns(size, aligns)

    # Colocar bits en zigzag de derecha a izquierda
    bit_i = 0
    up = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not func[r][c]:
                    base_grid[r][c] = bitstream[bit_i] if bit_i < len(bitstream) else 0
                    bit_i += 1
        up = not up
        col -= 2

    best_grid = None
    best_pen = 10**9
    for mask in range(8):
        cand = [row[:] for row in base_grid]
        for r in range(size):
            for c in range(size):
                if not func[r][c] and _mask_cond(mask, r, c):
                    cand[r][c] ^= 1
        _apply_format(cand, size, mask)
        pen = _penalty(cand)
        if pen < best_pen:
            best_pen = pen
            best_grid = cand

    return best_grid  # type: ignore[return-value]


def qr_svg(texto: str, quiet: int = 3) -> str:
    """Devuelve un SVG limpio, compacto y nítido del código QR de `texto`."""
    mat = qr_matrix(texto)
    n = len(mat)
    total = n + quiet * 2
    partes: list[str] = []
    for r, row in enumerate(mat):
        c = 0
        while c < n:
            if row[c]:
                ini = c
                while c < n and row[c]:
                    c += 1
                partes.append(f"M{ini + quiet},{r + quiet}h{c - ini}v1h-{c - ini}z")
            else:
                c += 1
    d_attr = "".join(partes)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" '
        f'shape-rendering="crispEdges" role="img" aria-label="Código QR de conexión">'
        f'<rect width="{total}" height="{total}" fill="#ffffff" rx="2"/>'
        f'<path d="{d_attr}" fill="#14111f"/></svg>'
    )
