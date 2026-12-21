"""
A QR code for the scan booth's staff panel, drawn as SVG (owner, 28 Nov 2026: the staff phone is paired by
scanning a code on the booth's screen). No QR package is in the booth's kit and the booth PC may be offline, so
this is the standard's own algorithm (ISO/IEC 18004), byte mode only, after Project Nayuki's reference
implementation: version 1-40 picked by length, every mask tried and the one with the lowest penalty kept.

tests/test_booth_phone.py reads every code this draws back with OpenCV's own QR decoder -- the one check that the
tables below are the standard's and not a near miss that a phone camera would refuse.
"""
from __future__ import annotations

#: Error correction level -> (format bits, codewords per block by version, blocks by version). Index 0 unused.
_ECC = {
    "L": (1, (-1, 7, 10, 15, 20, 26, 18, 20, 24, 30, 18, 20, 24, 26, 30, 22, 24, 28, 30, 28, 28, 28, 28, 30, 30, 26,
              28, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
          (-1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 4, 4, 4, 4, 4, 6, 6, 6, 6, 7, 8, 8, 9, 9, 10, 12, 12, 12, 13, 14, 15, 16, 17,
           18, 19, 19, 20, 21, 22, 24, 25)),
    "M": (0, (-1, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26, 26, 28, 28, 28, 28,
              28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28),
          (-1, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16, 17, 17, 18, 20, 21, 23, 25, 26, 28, 29,
           31, 33, 35, 37, 38, 40, 43, 45, 47, 49)),
}


def _gf_mul(x: int, y: int) -> int:
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree: int) -> list[int]:
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _gf_mul(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _gf_mul(root, 0x02)
    return result


def _rs_remainder(data: list[int], divisor: list[int]) -> list[int]:
    result = [0] * len(divisor)
    for b in data:
        factor = b ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _gf_mul(coef, factor)
    return result


def _raw_modules(ver: int) -> int:
    result = (16 * ver + 128) * ver + 64
    if ver >= 2:
        n = ver // 7 + 2
        result -= (25 * n - 10) * n - 55
        if ver >= 7:
            result -= 36
    return result


def _data_codewords(ver: int, ecl: str) -> int:
    _bits, per_block, blocks = _ECC[ecl]
    return _raw_modules(ver) // 8 - per_block[ver] * blocks[ver]


def _align_positions(ver: int) -> list[int]:
    if ver == 1:
        return []
    n = ver // 7 + 2
    step = (ver * 8 + n * 3 + 5) // (n * 4 - 4) * 2
    size = ver * 4 + 17
    out = [6] + [0] * (n - 1)
    pos = size - 7
    for i in range(n - 1, 0, -1):
        out[i] = pos
        pos -= step
    return out


class _Grid:
    def __init__(self, ver: int):
        self.ver, self.size = ver, ver * 4 + 17
        self.dark = [[False] * self.size for _ in range(self.size)]
        self.fixed = [[False] * self.size for _ in range(self.size)]

    def put(self, x: int, y: int, dark: bool) -> None:
        self.dark[y][x], self.fixed[y][x] = dark, True

    def functions(self, ecl: str) -> None:
        size = self.size
        for i in range(size):
            self.put(6, i, i % 2 == 0)
            self.put(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < size and 0 <= y < size:
                        self.put(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        pos = _align_positions(self.ver)
        n = len(pos)
        for i in range(n):
            for j in range(n):
                if (i, j) in ((0, 0), (0, n - 1), (n - 1, 0)):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.put(pos[i] + dx, pos[j] + dy, max(abs(dx), abs(dy)) != 1)
        self.format_bits(ecl, 0)
        if self.ver >= 7:
            rem = self.ver
            for _ in range(12):
                rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
            bits = self.ver << 12 | rem
            for i in range(18):
                bit = (bits >> i) & 1 == 1
                a, b = size - 11 + i % 3, i // 3
                self.put(a, b, bit)
                self.put(b, a, bit)

    def format_bits(self, ecl: str, mask: int) -> None:
        data = _ECC[ecl][0] << 3 | mask
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        bits = (data << 10 | rem) ^ 0x5412
        bit = lambda i: (bits >> i) & 1 == 1  # noqa: E731
        size = self.size
        for i in range(6):
            self.put(8, i, bit(i))
        self.put(8, 7, bit(6))
        self.put(8, 8, bit(7))
        self.put(7, 8, bit(8))
        for i in range(9, 15):
            self.put(14 - i, 8, bit(i))
        for i in range(8):
            self.put(size - 1 - i, 8, bit(i))
        for i in range(8, 15):
            self.put(8, size - 15 + i, bit(i))
        self.put(8, size - 8, True)

    def codewords(self, data: list[int]) -> None:
        size, i, right = self.size, 0, self.size - 1
        while right >= 1:
            if right == 6:
                right = 5
            for vert in range(size):
                for j in range(2):
                    x = right - j
                    upward = ((right + 1) & 2) == 0
                    y = size - 1 - vert if upward else vert
                    if not self.fixed[y][x] and i < len(data) * 8:
                        self.dark[y][x] = (data[i >> 3] >> (7 - (i & 7))) & 1 == 1
                        i += 1
            right -= 2

    def mask(self, m: int) -> None:
        test = (lambda x, y: (x + y) % 2 == 0, lambda x, y: y % 2 == 0, lambda x, y: x % 3 == 0,
                lambda x, y: (x + y) % 3 == 0, lambda x, y: (x // 3 + y // 2) % 2 == 0,
                lambda x, y: x * y % 2 + x * y % 3 == 0, lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
                lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0)[m]
        for y in range(self.size):
            for x in range(self.size):
                if not self.fixed[y][x] and test(x, y):
                    self.dark[y][x] = not self.dark[y][x]

    def penalty(self) -> int:
        size, rows = self.size, self.dark
        cols = [[rows[y][x] for y in range(size)] for x in range(size)]
        score = 0
        for line in rows + cols:
            run, last = 0, None
            for v in line:
                if v == last:
                    run += 1
                else:
                    if run >= 5:
                        score += run - 2
                    run, last = 1, v
            if run >= 5:
                score += run - 2
            # The finder-like pattern 1:1:3:1:1 with four light modules on a side (quiet zone counted as light).
            padded = [False] * 4 + list(line) + [False] * 4
            for k in range(len(padded) - 10):
                seg = padded[k:k + 11]
                if seg in (_FINDER_A, _FINDER_B):
                    score += 40
        for y in range(size - 1):
            for x in range(size - 1):
                v = rows[y][x]
                if v == rows[y][x + 1] == rows[y + 1][x] == rows[y + 1][x + 1]:
                    score += 3
        dark = sum(sum(r) for r in rows)
        total = size * size
        k = (abs(dark * 20 - total * 10) + total - 1) // total - 1
        return score + max(0, k) * 10


_FINDER_A = [True, False, True, True, True, False, True, False, False, False, False]
_FINDER_B = list(reversed(_FINDER_A))


def matrix(text: str, ecl: str = "M") -> list[list[bool]]:
    """`text` (UTF-8) as a QR code: rows of modules, True = dark, without the quiet zone."""
    data = text.encode("utf-8")
    for ver in range(1, 41):
        count_bits = 8 if ver < 10 else 16
        capacity = _data_codewords(ver, ecl) * 8
        if 4 + count_bits + len(data) * 8 <= capacity:
            break
    else:
        raise ValueError("too long for a QR code")
    bits: list[int] = []

    def add(value: int, n: int) -> None:
        bits.extend((value >> i) & 1 for i in reversed(range(n)))

    add(0b0100, 4)
    add(len(data), count_bits)
    for b in data:
        add(b, 8)
    add(0, min(4, capacity - len(bits)))
    add(0, (-len(bits)) % 8)
    pad = 0xEC
    while len(bits) < capacity:
        add(pad, 8)
        pad ^= 0xEC ^ 0x11
    codewords = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]

    _fmt, per_block, blocks = _ECC[ecl]
    nblocks, ecc_len = blocks[ver], per_block[ver]
    raw = _raw_modules(ver) // 8
    short = nblocks - raw % nblocks
    short_len = raw // nblocks
    divisor = _rs_divisor(ecc_len)
    made, k = [], 0
    for i in range(nblocks):
        dat = codewords[k:k + short_len - ecc_len + (0 if i < short else 1)]
        k += len(dat)
        ecc = _rs_remainder(dat, divisor)
        if i < short:
            dat = dat + [0]
        made.append(dat + ecc)
    final = []
    for i in range(len(made[0])):
        for j, blk in enumerate(made):
            if i != short_len - ecc_len or j >= short:
                final.append(blk[i])

    best, best_score = None, None
    for m in range(8):
        grid = _Grid(ver)
        grid.functions(ecl)
        grid.codewords(final)
        grid.mask(m)
        grid.format_bits(ecl, m)
        score = grid.penalty()
        if best_score is None or score < best_score:
            best, best_score = grid, score
    return best.dark


def svg(text: str, size_px: int = 280, ecl: str = "M") -> str:
    """The code as an inline SVG: dark modules on white with the standard's four-module quiet zone (a phone camera
    finds the code by it -- on the booth's dark glass panel, without it, none would)."""
    rows = matrix(text, ecl)
    n = len(rows) + 8
    path = "".join("M%d %dh1v1h-1z" % (x + 4, y + 4) for y, row in enumerate(rows) for x, v in enumerate(row) if v)
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d" '
            'shape-rendering="crispEdges" role="img"><rect width="%d" height="%d" fill="#fff"/>'
            '<path d="%s" fill="#000"/></svg>' % (n, n, size_px, size_px, n, n, path))
