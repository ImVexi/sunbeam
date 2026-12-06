"""A dependency-free QR encoder (byte mode, error-correction level M, versions 1-10).

Why hand-rolled: the product rule is no new runtime dependencies and no network. A QR
code for the pairing URL is a small, well-specified artefact; this module implements
ISO/IEC 18004 byte mode for versions 1-10 at level M (up to 213 bytes), which is more
than a pairing URL needs. It is deliberately not a general QR library: no kanji, no
numeric/alphanumeric optimisation, no micro-QR, no structured append.

Public API::

    code = encode("sunbeam://pair?...")   # smallest version that fits
    code.svg()                            # standalone SVG string
    code.rows()                           # list[str] of "1"/"0" per module
    code.mask, code.version, code.size

The encoder is pure Python and deterministic: same text + same version + same mask
gives the same matrix. Mask selection follows the standard penalty rules; pass ``mask=``
only for tests.

Tables below are from the specification (versions 1-10, level M):
data codewords per version 16,28,44,64,86,108,124,154,182,216; block structure encoded
as ``(data_per_block, ec_per_block, block_count)`` groups.
"""

from __future__ import annotations

import urllib.parse
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

MAX_VERSION = 10
FORMAT_ECL_M = 0b00
FORMAT_MASK = 0x5412

# version -> groups of (data codewords per block, ec codewords per block, block count)
BLOCKS_M = {
    1: ((16, 10, 1),),
    2: ((28, 16, 1),),
    3: ((44, 26, 1),),
    4: ((32, 18, 2),),
    5: ((43, 24, 2),),
    6: ((27, 16, 4),),
    7: ((31, 18, 4),),
    8: ((38, 22, 2), (39, 22, 2)),
    9: ((36, 22, 3), (37, 22, 2)),
    10: ((43, 26, 4), (44, 26, 1)),
}

ALIGNMENT = {
    1: (),
    2: (6, 18),
    3: (6, 22),
    4: (6, 26),
    5: (6, 30),
    6: (6, 34),
    7: (6, 22, 38),
    8: (6, 24, 42),
    9: (6, 26, 46),
    10: (6, 28, 50),
}

REMAINDER_BITS = {1: 0, 2: 7, 3: 7, 4: 7, 5: 7, 6: 7, 7: 0, 8: 0, 9: 0, 10: 0}


def data_codewords(version: int) -> int:
    return sum(data * count for data, _ec, count in BLOCKS_M[version])


def byte_capacity(version: int) -> int:
    length_bits = 8 if version < 10 else 16
    return (data_codewords(version) * 8 - 4 - length_bits) // 8


# ---- GF(256) / Reed-Solomon -------------------------------------------------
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


def gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def rs_generator(degree: int) -> List[int]:
    """Generator polynomial, highest-degree coefficient first (length degree+1)."""
    poly = [1]
    for index in range(degree):
        factor = [1, _EXP[index]]
        product = [0] * (len(poly) + len(factor) - 1)
        for i, left in enumerate(poly):
            for j, right in enumerate(factor):
                product[i + j] ^= gf_mul(left, right)
        poly = product
    return poly


def rs_remainder(data: Sequence[int], degree: int) -> List[int]:
    generator = rs_generator(degree)
    remainder = [0] * degree
    for byte in data:
        factor = byte ^ remainder[0]
        remainder = remainder[1:] + [0]
        if factor:
            for index in range(degree):
                remainder[index] ^= gf_mul(generator[index + 1], factor)
    return remainder


# ---- bit assembly -----------------------------------------------------------
def _encode_data(payload: bytes, version: int) -> List[int]:
    capacity = byte_capacity(version)
    if len(payload) > capacity:
        raise ValueError(f"{len(payload)} bytes do not fit version {version} "
                         f"(capacity {capacity})")
    length_bits = 8 if version < 10 else 16
    bits = [0, 1, 0, 0]  # byte mode
    for shift in range(length_bits - 1, -1, -1):
        bits.append((len(payload) >> shift) & 1)
    for byte in payload:
        for shift in range(7, -1, -1):
            bits.append((byte >> shift) & 1)
    data_bits = data_codewords(version) * 8
    bits.extend([0] * min(4, data_bits - len(bits)))
    while len(bits) % 8:
        bits.append(0)
    codewords = [int("".join(str(bit) for bit in bits[i:i + 8]), 2)
                 for i in range(0, len(bits), 8)]
    pads = (0xEC, 0x11)
    while len(codewords) < data_bits // 8:
        codewords.append(pads[(len(codewords) - len(bits) // 8) % 2])
    return codewords


def _interleave(codewords: Sequence[int], version: int) -> List[int]:
    """Data blocks first (column-wise), then EC blocks (column-wise)."""
    groups = BLOCKS_M[version]
    blocks: List[List[int]] = []
    ec_blocks: List[List[int]] = []
    offset = 0
    for data_len, ec_len, count in groups:
        for _ in range(count):
            block = list(codewords[offset:offset + data_len])
            offset += data_len
            blocks.append(block)
            ec_blocks.append(rs_remainder(block, ec_len))
    result: List[int] = []
    widest = max(len(block) for block in blocks)
    for column in range(widest):
        for block in blocks:
            if column < len(block):
                result.append(block[column])
    widest_ec = max(len(block) for block in ec_blocks)
    for column in range(widest_ec):
        for block in ec_blocks:
            result.append(block[column])
    return result


# ---- matrix -----------------------------------------------------------------
def _bch(data: int, poly: int, degree: int) -> int:
    remainder = data << degree
    for bit in range(remainder.bit_length() - 1, degree - 1, -1):
        if remainder & (1 << bit):
            remainder ^= poly << (bit - degree)
    return (data << degree) | remainder


def format_bits(mask: int) -> int:
    """15-bit masked format word for level M and a mask id."""
    return _bch((FORMAT_ECL_M << 3) | mask, 0x537, 10) ^ FORMAT_MASK


def version_bits(version: int) -> int:
    return _bch(version, 0x1F25, 12)


class _Grid:
    def __init__(self, version: int) -> None:
        self.version = version
        self.size = 17 + 4 * version
        self.modules: List[List[Optional[bool]]] = [
            [None] * self.size for _ in range(self.size)]
        self.function: List[List[bool]] = [
            [False] * self.size for _ in range(self.size)]

    def put(self, row: int, col: int, value: bool) -> None:
        if 0 <= row < self.size and 0 <= col < self.size:
            self.modules[row][col] = bool(value)
            self.function[row][col] = True

    def finder(self, row: int, col: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                inside = 0 <= dr <= 6 and 0 <= dc <= 6
                black = inside and (dr in (0, 6) or dc in (0, 6)
                                    or (2 <= dr <= 4 and 2 <= dc <= 4))
                self.put(row + dr, col + dc, black)

    def timing(self) -> None:
        for index in range(8, self.size - 8):
            self.put(6, index, index % 2 == 0)
            self.put(index, 6, index % 2 == 0)

    def alignment(self) -> None:
        centers = ALIGNMENT[self.version]
        last = self.size - 7
        for row in centers:
            for col in centers:
                if (row, col) in ((6, 6), (6, last), (last, 6)):
                    continue
                for dr in range(-2, 3):
                    for dc in range(-2, 3):
                        self.put(row + dr, col + dc, max(abs(dr), abs(dc)) != 1)

    def draw_format(self, mask: int) -> None:
        bits = format_bits(mask)
        for index in range(6):
            self.put(8, index, bool((bits >> index) & 1))
        self.put(8, 7, bool((bits >> 6) & 1))
        self.put(8, 8, bool((bits >> 7) & 1))
        self.put(7, 8, bool((bits >> 8) & 1))
        for index in range(9, 15):
            self.put(14 - index, 8, bool((bits >> index) & 1))
        for index in range(7):
            self.put(self.size - 1 - index, 8, bool((bits >> index) & 1))
        for index in range(7, 15):
            self.put(8, self.size - 15 + index, bool((bits >> index) & 1))

    def draw_version(self) -> None:
        if self.version < 7:
            return
        bits = version_bits(self.version)
        for index in range(18):
            value = bool((bits >> index) & 1)
            a = index // 3
            b = self.size - 11 + index % 3
            self.put(a, b, value)
            self.put(b, a, value)

    def reserve(self, mask: int) -> None:
        self.finder(0, 0)
        self.finder(0, self.size - 7)
        self.finder(self.size - 7, 0)
        self.timing()
        self.alignment()
        self.put(4 * self.version + 9, 8, True)  # dark module
        self.draw_format(mask)
        self.draw_version()

    def place_data(self, codewords: Sequence[int]) -> None:
        bits = []
        for byte in codewords:
            for shift in range(7, -1, -1):
                bits.append((byte >> shift) & 1)
        index = 0
        row = self.size - 1
        direction = -1
        col = self.size - 1
        while col > 0:
            if col == 6:
                col -= 1
            while 0 <= row < self.size:
                for current in (col, col - 1):
                    if not self.function[row][current]:
                        self.modules[row][current] = bool(bits[index]) if index < len(bits) else False
                        index += 1
                row += direction
            row -= direction
            direction = -direction
            col -= 2


def _mask_bit(mask: int, row: int, col: int) -> bool:
    if mask == 0:
        return (row + col) % 2 == 0
    if mask == 1:
        return row % 2 == 0
    if mask == 2:
        return col % 3 == 0
    if mask == 3:
        return (row + col) % 3 == 0
    if mask == 4:
        return (row // 2 + col // 3) % 2 == 0
    if mask == 5:
        return (row * col) % 2 + (row * col) % 3 == 0
    if mask == 6:
        return ((row * col) % 2 + (row * col) % 3) % 2 == 0
    return ((row + col) % 2 + (row * col) % 3) % 2 == 0


def _apply_mask(grid: _Grid, mask: int) -> None:
    for row in range(grid.size):
        for col in range(grid.size):
            if not grid.function[row][col] and _mask_bit(mask, row, col):
                grid.modules[row][col] = not grid.modules[row][col]


def _matrix(grid: _Grid) -> List[List[bool]]:
    return [[bool(value) for value in row] for row in grid.modules]


def penalty(matrix: List[List[bool]]) -> int:
    size = len(matrix)
    score = 0
    for line in matrix:
        score += _run_penalty(line)
    for col in range(size):
        score += _run_penalty([matrix[row][col] for row in range(size)])
    for row in range(size - 1):
        for col in range(size - 1):
            block = (matrix[row][col], matrix[row][col + 1],
                     matrix[row + 1][col], matrix[row + 1][col + 1])
            if len(set(block)) == 1:
                score += 3
    pattern = [True, False, True, True, True, False, True]
    for row in range(size):
        for col in range(size - 6):
            window = [matrix[row][col + i] for i in range(7)]
            if window == pattern:
                before = [matrix[row][col - 4 + i] if col - 4 + i >= 0 else False
                          for i in range(4)]
                after = [matrix[row][col + 7 + i] if col + 7 + i < size else False
                         for i in range(4)]
                if not any(before) or not any(after):
                    score += 40
    for col in range(size):
        for row in range(size - 6):
            window = [matrix[row + i][col] for i in range(7)]
            if window == pattern:
                before = [matrix[row - 4 + i][col] if row - 4 + i >= 0 else False
                          for i in range(4)]
                after = [matrix[row + 7 + i][col] if row + 7 + i < size else False
                         for i in range(4)]
                if not any(before) or not any(after):
                    score += 40
    dark = sum(sum(1 for value in line if value) for line in matrix)
    total = size * size
    score += abs(dark * 100 // total - 50) // 5 * 10
    return score


def _run_penalty(line: Sequence[bool]) -> int:
    score = 0
    run = 1
    for index in range(1, len(line)):
        if line[index] == line[index - 1]:
            run += 1
        else:
            if run >= 5:
                score += 3 + (run - 5)
            run = 1
    if run >= 5:
        score += 3 + (run - 5)
    return score


@dataclass(frozen=True)
class QRCode:
    version: int
    mask: int
    size: int
    matrix: Tuple[Tuple[bool, ...], ...]
    text: str

    def rows(self) -> List[str]:
        return ["".join("1" if value else "0" for value in row) for row in self.matrix]

    def ascii(self) -> str:
        return "\n".join("".join("\u2588\u2588" if value else "  " for value in row)
                         for row in self.matrix)

    def svg(self, scale: int = 8, border: int = 4, dark: str = "#000000",
            light: str = "#ffffff") -> str:
        scale = max(1, int(scale))
        border = max(0, int(border))
        dimension = (self.size + border * 2) * scale
        parts = []
        for row_index, row in enumerate(self.matrix):
            col = 0
            while col < self.size:
                if not row[col]:
                    col += 1
                    continue
                start = col
                while col < self.size and row[col]:
                    col += 1
                x = (start + border) * scale
                y = (row_index + border) * scale
                parts.append(f"M{x} {y}h{(col - start) * scale}v{scale}h-{(col - start) * scale}z")
        path = "".join(parts)
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{dimension}" height="{dimension}" '
            f'viewBox="0 0 {dimension} {dimension}" shape-rendering="crispEdges">'
            f'<rect width="{dimension}" height="{dimension}" fill="{light}"/>'
            f'<path d="{path}" fill="{dark}"/></svg>'
        )


def encode(text: str, version: Optional[int] = None, mask: Optional[int] = None) -> QRCode:
    """Encode UTF-8 ``text`` at level M. Raises ValueError when it cannot fit."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    payload = text.encode("utf-8")
    if version is None:
        version = next((candidate for candidate in range(1, MAX_VERSION + 1)
                        if len(payload) <= byte_capacity(candidate)), None)
        if version is None:
            raise ValueError(f"text too long for version {MAX_VERSION} "
                             f"(max {byte_capacity(MAX_VERSION)} bytes)")
    if version not in BLOCKS_M:
        raise ValueError(f"version must be 1..{MAX_VERSION}")
    if len(payload) > byte_capacity(version):
        raise ValueError(f"{len(payload)} bytes do not fit version {version}")
    if mask is not None and not 0 <= int(mask) <= 7:
        raise ValueError("mask must be 0..7")
    codewords = _interleave(_encode_data(payload, version), version)

    best = None
    for candidate in ([int(mask)] if mask is not None else range(8)):
        grid = _Grid(version)
        grid.reserve(candidate)
        grid.place_data(codewords)
        _apply_mask(grid, candidate)
        matrix = _matrix(grid)
        score = penalty(matrix)
        if best is None or score < best[0]:
            best = (score, candidate, matrix)
    _, chosen, matrix = best
    return QRCode(version=version, mask=chosen, size=len(matrix),
                  matrix=tuple(tuple(row) for row in matrix), text=text)


# ---- pairing payload --------------------------------------------------------
def pairing_payload(host: str, port: int = 8787, code: str = "",
                    scheme: str = "sunbeam") -> str:
    """A deep link a phone can scan: scheme://pair?v=1&host=..&port=..&code=..

    This is not a Moonlight protocol feature. Stock Moonlight cannot pair from a QR
    code; the link is for Sunbeam's own panel or a future companion app, and the
    numeric code remains the fallback.
    """
    host = (host or "").strip()
    if not host or len(host) > 253 or any(ch.isspace() for ch in host):
        raise ValueError("host must be a non-empty hostname or address")
    try:
        port = int(port)
    except (TypeError, ValueError):
        raise ValueError("port must be an integer") from None
    if not 1 <= port <= 65535:
        raise ValueError("port must be 1..65535")
    code = (code or "").strip()
    if code and not all(ch.isalnum() or ch in "-_" for ch in code):
        raise ValueError("code must be alphanumeric")
    query = {"v": "1", "host": host, "port": str(port)}
    if code:
        query["code"] = code
    return f"{scheme}://pair?{urllib.parse.urlencode(query)}"


def parse_pairing_payload(text: str) -> dict:
    """Inverse of :func:`pairing_payload`; raises ValueError on anything else."""
    parsed = urllib.parse.urlparse(text or "")
    if parsed.scheme not in ("sunbeam", "http", "https") or parsed.netloc != "pair":
        raise ValueError("not a Sunbeam pairing link")
    query = urllib.parse.parse_qs(parsed.query, strict_parsing=False)
    if query.get("v", [""])[0] != "1":
        raise ValueError("unsupported pairing link version")
    host = (query.get("host") or [""])[0]
    if not host:
        raise ValueError("pairing link has no host")
    try:
        port = int((query.get("port") or ["0"])[0])
    except ValueError:
        raise ValueError("pairing link has a bad port") from None
    if not 1 <= port <= 65535:
        raise ValueError("pairing link has a bad port")
    return {"host": host, "port": port, "code": (query.get("code") or [""])[0]}


def pairing_qr(host: str, port: int = 8787, code: str = "") -> QRCode:
    return encode(pairing_payload(host, port, code))
