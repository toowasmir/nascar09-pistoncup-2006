"""PKWARE Data Compression Library (DCL) "implode" decompressor.

Pure-Python port of Mark Adler's public-domain blast.c (zlib contrib).
This is the compression used by NR2003 `.dat` archives (flag 0x0200) and
by compressed `DATA` chunks inside `.mip` / `.stp` textures.

Stream layout:
    u8  literal_mode    0 = raw literals, 1 = Huffman-coded literals
    u8  dict_bits       4, 5 or 6 (dictionary = 64 << dict_bits bytes)
    ... LSB-first bitstream: 0 bit + literal, or 1 bit + length/distance
    length 519 terminates the stream.
"""

from __future__ import annotations

MAXBITS = 13
MAXWIN = 4096

_LITLEN = (
    11, 124, 8, 7, 28, 7, 188, 13, 76, 4, 10, 8, 12, 10, 12, 10, 8, 23, 8,
    9, 7, 6, 7, 8, 7, 6, 55, 8, 23, 24, 12, 11, 7, 9, 11, 12, 6, 7, 22, 5,
    7, 24, 6, 11, 9, 6, 7, 22, 7, 11, 38, 7, 9, 8, 25, 11, 8, 11, 9, 12,
    8, 12, 5, 38, 5, 38, 5, 11, 7, 5, 6, 21, 6, 10, 53, 8, 7, 24, 10, 27,
    44, 253, 253, 253, 252, 252, 252, 13, 12, 45, 12, 45, 12, 61, 12, 45,
    44, 173,
)
_LENLEN = (2, 35, 36, 53, 38, 23)
_DISTLEN = (2, 20, 53, 230, 247, 151, 248)
_BASE = (3, 2, 4, 5, 6, 7, 8, 9, 10, 12, 16, 24, 40, 72, 136, 264)
_EXTRA = (0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8)


class DclError(ValueError):
    pass


class _Huffman:
    __slots__ = ("count", "symbol")

    def __init__(self, rep):
        length = []
        for b in rep:
            n = (b >> 4) + 1
            length.extend([b & 15] * n)
        n = len(length)
        count = [0] * (MAXBITS + 1)
        for l in length:
            if l > MAXBITS:
                raise DclError(f"bad Huffman code length {l}")
            count[l] += 1
        offs = [0] * (MAXBITS + 2)
        offs[1] = 0
        for l in range(1, MAXBITS):
            offs[l + 1] = offs[l] + count[l]
        symbol = [0] * n
        for sym, l in enumerate(length):
            if l:
                symbol[offs[l]] = sym
                offs[l] += 1
        self.count = count
        self.symbol = symbol


_LITCODE = _Huffman(_LITLEN)
_LENCODE = _Huffman(_LENLEN)
_DISTCODE = _Huffman(_DISTLEN)


class _BitStream:
    __slots__ = ("data", "pos", "bitbuf", "bitcnt")

    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0
        self.bitbuf = 0
        self.bitcnt = 0

    def bits(self, need: int) -> int:
        val = self.bitbuf
        while self.bitcnt < need:
            if self.pos >= len(self.data):
                raise DclError("unexpected end of DCL stream")
            val |= self.data[self.pos] << self.bitcnt
            self.pos += 1
            self.bitcnt += 8
        self.bitbuf = val >> need
        self.bitcnt -= need
        return val & ((1 << need) - 1)

    def decode(self, h: _Huffman) -> int:
        bitbuf = self.bitbuf
        left = self.bitcnt
        code = first = index = 0
        length = 1
        nxt = 1
        while True:
            while left:
                left -= 1
                code |= (bitbuf & 1) ^ 1
                bitbuf >>= 1
                count = h.count[nxt]
                nxt += 1
                if code < first + count:
                    self.bitbuf = bitbuf
                    self.bitcnt = (self.bitcnt - length) & 7
                    return h.symbol[index + (code - first)]
                index += count
                first += count
                first <<= 1
                code <<= 1
                length += 1
            left = (MAXBITS + 1) - length
            if left == 0:
                break
            if self.pos >= len(self.data):
                raise DclError("unexpected end of DCL stream")
            bitbuf = self.data[self.pos]
            self.pos += 1
            if left > 8:
                left = 8
        return -9


def dcl_decompress(data: bytes) -> bytes:
    """Decompress a PKWARE DCL stream (header 2 bytes included)."""
    s = _BitStream(data)
    try:
        lit = s.bits(8)
        if lit > 1:
            raise DclError(f"bad DCL literal mode {lit}")
        dic = s.bits(8)
        if dic < 4 or dic > 6:
            raise DclError(f"bad DCL dictionary size {dic}")
        out = bytearray()
        while True:
            if s.bits(1):
                symbol = s.decode(_LENCODE)
                if symbol < 0:
                    raise DclError("bad DCL length code")
                ln = _BASE[symbol] + s.bits(_EXTRA[symbol])
                if ln == 519:
                    break
                low_bits = 2 if ln == 2 else dic
                dist = s.decode(_DISTCODE) << low_bits
                if dist < 0:
                    raise DclError("bad DCL distance code")
                dist += s.bits(low_bits)
                dist += 1
                if dist > len(out):
                    raise DclError("DCL distance points before start of output")
                start = len(out) - dist
                if dist >= ln:
                    out += out[start:start + ln]
                else:
                    # overlapping copy: repeat the pattern
                    for i in range(ln):
                        out.append(out[start + i])
            else:
                symbol = s.decode(_LITCODE) if lit else s.bits(8)
                if symbol < 0:
                    raise DclError("bad DCL literal code")
                out.append(symbol & 0xFF)
        return bytes(out)
    except DclError:
        raise
    except Exception as exc:  # pragma: no cover - defensive
        raise DclError(str(exc)) from exc


# Alias used by some callers
blast = dcl_decompress
