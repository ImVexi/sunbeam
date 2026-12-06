"""QR encoder: known constants, spec tables, and a round-trip decoder.

The decoder below is written from the specification independently of the encoder's
placement loop: it reads the format word back from the matrix, unmasks, walks the
zig-zag, de-interleaves by the published block table, and parses mode/length/bytes.
It is not a camera decoder, but it catches placement, masking and block-order errors.
"""

import pytest

from app.core import qr


# ---- independent reader -----------------------------------------------------
def read_format(matrix):
    bits = 0
    positions = [(8, i) for i in range(6)] + [(8, 7), (8, 8), (7, 8)]
    positions += [(14 - i, 8) for i in range(9, 15)]
    for index, (row, col) in enumerate(positions):
        if matrix[row][col]:
            bits |= 1 << index
    unmasked = bits ^ qr.FORMAT_MASK
    data = unmasked >> 10
    return data >> 3, data & 7


def read_codewords(matrix, version, mask):
    grid = qr._Grid(version)
    grid.reserve(mask)
    function = grid.function
    size = len(matrix)
    bits = []
    row, direction, col = size - 1, -1, size - 1
    while col > 0:
        if col == 6:
            col -= 1
        while 0 <= row < size:
            for current in (col, col - 1):
                if not function[row][current]:
                    value = matrix[row][current]
                    if qr._mask_bit(mask, row, current):
                        value = not value
                    bits.append(1 if value else 0)
            row += direction
        row -= direction
        direction = -direction
        col -= 2
    return [int("".join(str(bit) for bit in bits[i:i + 8]), 2)
            for i in range(0, len(bits) - 7, 8)]


def deinterleave(codewords, version):
    groups = qr.BLOCKS_M[version]
    lengths = []
    ec_lengths = []
    for data_len, ec_len, count in groups:
        lengths += [data_len] * count
        ec_lengths += [ec_len] * count
    blocks = [[] for _ in lengths]
    index = 0
    for column in range(max(lengths)):
        for block_index, length in enumerate(lengths):
            if column < length:
                blocks[block_index].append(codewords[index])
                index += 1
    for block_index, length in enumerate(ec_lengths):
        blocks[block_index].extend(codewords[index:index + length])
        index += length
    return blocks


def decode(code):
    ecl, mask = read_format(code.matrix)
    assert ecl == 0, "expected level M"
    assert mask == code.mask
    stream = deinterleave(read_codewords(code.matrix, code.version, mask), code.version)
    # blocks have different data lengths in v8+; rebuild from the table.
    data = []
    lengths = []
    for data_len, _ec, count in qr.BLOCKS_M[code.version]:
        lengths += [data_len] * count
    for length, block in zip(lengths, stream):
        data.extend(block[:length])
    bits = "".join(f"{byte:08b}" for byte in data)
    assert int(bits[:4], 2) == 4, "byte mode"
    length_bits = 8 if code.version < 10 else 16
    length = int(bits[4:4 + length_bits], 2)
    payload = bits[4 + length_bits:4 + length_bits + length * 8]
    return bytes(int(payload[i:i + 8], 2) for i in range(0, len(payload), 8))


# ---- constants --------------------------------------------------------------
def test_known_format_word():
    assert qr.format_bits(0) == 0x5412
    assert f"{qr.format_bits(0):015b}" == "101010000010010"


def test_known_version_word():
    assert qr.version_bits(7) == 0x07C94


@pytest.mark.parametrize("version,capacity", [
    (1, 14), (2, 26), (3, 42), (4, 62), (5, 84),
    (6, 106), (7, 122), (8, 152), (9, 180), (10, 213),
])
def test_published_byte_capacities(version, capacity):
    assert qr.byte_capacity(version) == capacity


def test_total_codeword_counts():
    assert [sum((d + e) * c for d, e, c in qr.BLOCKS_M[v]) for v in range(1, 11)] == [
        26, 44, 70, 100, 134, 172, 196, 242, 292, 346]


def test_reed_solomon_known_remainder():
    # ISO/IEC 18004 example: "HELLO WORLD" style vector, level M, 10 EC codewords.
    data = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17]
    assert qr.rs_remainder(data, 10) == [196, 35, 39, 119, 235, 215, 231, 226, 93, 23]


def test_gf_multiplication_is_commutative_and_zero_safe():
    for a in (0, 1, 2, 29, 255):
        assert qr.gf_mul(a, 0) == 0 and qr.gf_mul(0, a) == 0
        assert qr.gf_mul(a, 3) == qr.gf_mul(3, a)


# ---- structure --------------------------------------------------------------
def test_matrix_size_and_rows():
    code = qr.encode("HELLO")
    assert code.size == 21 and len(code.matrix) == 21
    assert all(len(row) == 21 for row in code.matrix)
    assert len(code.rows()) == 21 and set(code.rows()[0]) <= {"0", "1"}


def test_finder_patterns_and_dark_module():
    code = qr.encode("HELLO")
    m = code.matrix
    for row, col in ((0, 0), (0, 14), (14, 0)):
        assert m[row][col] and m[row + 6][col + 6]
        assert m[row + 1][col + 1] is False
        assert m[row + 3][col + 3] is True
    assert m[4 * code.version + 9][8] is True


def test_timing_patterns_alternate():
    code = qr.encode("HELLO")
    for index in range(8, code.size - 8):
        assert code.matrix[6][index] == (index % 2 == 0)
        assert code.matrix[index][6] == (index % 2 == 0)


def test_alignment_pattern_on_v2():
    code = qr.encode("x" * 20)
    assert code.version == 2
    # centre (18, 18): black centre, white ring, black ring
    assert code.matrix[18][18] is True
    assert code.matrix[17][17] is False
    assert code.matrix[16][16] is True


def test_version_info_present_on_v7():
    code = qr.encode("x" * 110)
    assert code.version >= 7
    bits = qr.version_bits(code.version)
    for index in range(18):
        value = bool((bits >> index) & 1)
        assert code.matrix[index // 3][code.size - 11 + index % 3] == value


# ---- round trip -------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "HELLO WORLD",
    "https://example.invalid/path?q=1",
    "sunbeam://pair?v=1&host=192.168.1.5&port=8787&code=1234",
    "unicode: héllo ☀ 日本語",
])
def test_roundtrip_short(text):
    code = qr.encode(text)
    assert decode(code) == text.encode("utf-8")


@pytest.mark.parametrize("length", [14, 15, 26, 27, 62, 84, 106, 122, 152, 180, 213])
def test_roundtrip_at_version_boundaries(length):
    code = qr.encode("a" * length)
    assert decode(code) == b"a" * length


def test_version_selection_is_smallest():
    assert qr.encode("a" * 14).version == 1
    assert qr.encode("a" * 15).version == 2
    assert qr.encode("a" * 213).version == 10


def test_explicit_version_and_mask_roundtrip():
    code = qr.encode("hello", version=3, mask=5)
    assert (code.version, code.mask) == (3, 5)
    assert decode(code) == b"hello"


def test_same_input_same_matrix():
    assert qr.encode("stable").matrix == qr.encode("stable").matrix


def test_forced_mask_changes_matrix_but_not_payload():
    a = qr.encode("hello", mask=0)
    b = qr.encode("hello", mask=1)
    assert a.matrix != b.matrix
    assert decode(a) == decode(b) == b"hello"


def test_too_long_rejected():
    with pytest.raises(ValueError, match="too long"):
        qr.encode("a" * 214)


def test_explicit_version_too_small():
    with pytest.raises(ValueError, match="do not fit"):
        qr.encode("a" * 15, version=1)


def test_bad_arguments():
    with pytest.raises(TypeError):
        qr.encode(b"bytes")
    with pytest.raises(ValueError):
        qr.encode("x", version=0)
    with pytest.raises(ValueError):
        qr.encode("x", version=11)
    with pytest.raises(ValueError):
        qr.encode("x", mask=8)


# ---- output formats ---------------------------------------------------------
def test_svg_is_standalone_and_has_path():
    svg = qr.encode("hello").svg(scale=4, border=2)
    assert svg.startswith("<svg ") and svg.endswith("</svg>")
    assert 'fill="#000000"' in svg and "<path " in svg
    assert 'width="100"' in svg  # (21 + 2*2) * 4


def test_svg_dimensions_respect_border():
    code = qr.encode("hello")
    assert f'width="{(code.size + 8) * 8}"' in code.svg()


def test_ascii_shape():
    lines = qr.encode("hello").ascii().splitlines()
    assert len(lines) == 21 and all(len(line) == 42 for line in lines)


# ---- pairing payload --------------------------------------------------------
def test_pairing_payload_roundtrip():
    payload = qr.pairing_payload("192.168.1.5", 8787, "A1B2")
    parsed = qr.parse_pairing_payload(payload)
    assert parsed == {"host": "192.168.1.5", "port": 8787, "code": "A1B2"}


def test_pairing_payload_encodes_ipv6_and_hostname():
    payload = qr.pairing_payload("fe80::1", 9000, "")
    assert "%3A" in payload or ":" in payload
    assert qr.parse_pairing_payload(payload)["host"] == "fe80::1"


def test_pairing_payload_validation():
    with pytest.raises(ValueError):
        qr.pairing_payload("", 8787)
    with pytest.raises(ValueError):
        qr.pairing_payload("bad host", 8787)
    with pytest.raises(ValueError):
        qr.pairing_payload("host", 0)
    with pytest.raises(ValueError):
        qr.pairing_payload("host", 70000)
    with pytest.raises(ValueError):
        qr.pairing_payload("host", 8787, "bad code!")


def test_parse_rejects_foreign_urls():
    for text in ("https://example.com/?v=1&host=x", "sunbeam://other?v=1&host=x",
                 "sunbeam://pair?v=2&host=x", "sunbeam://pair?v=1", "not a url"):
        with pytest.raises(ValueError):
            qr.parse_pairing_payload(text)


def test_pairing_qr_fits_small_version():
    code = qr.pairing_qr("192.168.1.50", 8787, "1234")
    assert code.version <= 4
    assert decode(code) == qr.pairing_payload("192.168.1.50", 8787, "1234").encode()


def test_data_module_count_matches_the_spec():
    for version in range(1, 11):
        grid = qr._Grid(version)
        grid.reserve(0)
        free = sum(1 for row in range(grid.size) for col in range(grid.size)
                   if not grid.function[row][col])
        codewords = sum((d + e) * c for d, e, c in qr.BLOCKS_M[version])
        assert free == codewords * 8 + qr.REMAINDER_BITS[version]


def test_mask_choice_beats_a_forced_worst_mask():
    chosen = qr.encode("https://example.invalid/")
    worst = max(range(8), key=lambda mask: qr.penalty(
        qr._matrix(_masked_grid(chosen.version, chosen.text, mask))))
    assert qr.penalty(chosen.matrix) <= qr.penalty(
        qr._matrix(_masked_grid(chosen.version, chosen.text, worst)))


def _masked_grid(version, text, mask):
    grid = qr._Grid(version)
    grid.reserve(mask)
    grid.place_data(qr._interleave(
        qr._encode_data(text.encode("utf-8"), version), version))
    qr._apply_mask(grid, mask)
    return grid
