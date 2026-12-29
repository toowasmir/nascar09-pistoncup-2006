"""Reader/decoder for Papyrus NR2003 MIP texture containers.

A MIP payload is used standalone (`*.mip`, `*.stp`) and embedded in
`.cup.car` chunks (`CTEX`, `CREW`).  Layout:

    +0x00  32-byte header
        u8  0x04, u8 0x00, u8 pixel_format, u8 address_flags
        u32 width_exponent, u32 height_exponent
        u32 color_key (AARRGGBB), u32 mip_count
        u32 texture_option, f32 texture_factor, u32 reserved
    +0x20  BMAP chunks from smallest mip to largest:
        BMAP { BMHD(14 bytes) [0x20 padding] DATA{raw or PKWARE DCL} }

BMHD body: u8 pixel_format, u32 width, u32 height, u32 pitch, u8 compressed.
Pixel formats: 10 = DXT1, 11 = DXT3, 12 = DXT5 (plus legacy 3..7).

DXT blocks are decoded through Pillow's DDS decoder by wrapping the raw
block data in a minimal in-memory DDS file (fast C decoder).
"""

from __future__ import annotations

import io
import struct
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from PIL import Image

try:  # package import
    from .dcl import dcl_decompress
except ImportError:  # direct script / sys.path use
    from dcl import dcl_decompress


class MipError(ValueError):
    pass


PIXEL_FORMATS: Dict[int, str] = {
    0: "PAL4_EXTERNAL",
    1: "PAL4_TRANSPARENT",
    2: "PAL4_INTERNAL",
    3: "RGB565",
    4: "ARGB1555",
    5: "ARGB4444",
    6: "RGB24",
    7: "RGBA32",
    10: "DXT1",
    11: "DXT3",
    12: "DXT5",
}

DXT_FORMATS = {10: b"DXT1", 11: b"DXT3", 12: b"DXT5"}
DXT_BLOCK_BYTES = {10: 8, 11: 16, 12: 16}
LEGACY_BPP = {3: 2, 4: 2, 5: 2, 6: 3, 7: 4}


def format_name(code: int) -> str:
    return PIXEL_FORMATS.get(code, f"UNKNOWN_{code}")


def _ceil4(n: int) -> int:
    return (n + 3) // 4 * 4


def raw_size_for(fmt: int, width: int, height: int) -> int:
    if fmt in DXT_BLOCK_BYTES:
        bx = max(1, (width + 3) // 4)
        by = max(1, (height + 3) // 4)
        return bx * by * DXT_BLOCK_BYTES[fmt]
    if fmt in LEGACY_BPP:
        return width * height * LEGACY_BPP[fmt]
    raise MipError(f"unsupported pixel format code {fmt}")


@dataclass
class MipLevel:
    format: int
    width: int
    height: int
    pitch: int
    compressed: bool
    stored_size: int
    encoded: bytes
    offset: int = 0
    end_offset: int = 0
    _decoded: Optional[bytes] = field(default=None, repr=False)

    @property
    def format_name(self) -> str:
        return format_name(self.format)

    @property
    def raw_size(self) -> int:
        return raw_size_for(self.format, self.width, self.height)

    def decoded_bytes(self) -> bytes:
        if self._decoded is None:
            raw = dcl_decompress(self.encoded) if self.compressed else self.encoded
            expected = self.raw_size
            if len(raw) != expected:
                raise MipError(
                    f"decoded size {len(raw)} != expected {expected} for "
                    f"{self.width}x{self.height} {self.format_name}"
                )
            self._decoded = raw
        return self._decoded

    def to_image(self) -> Image.Image:
        raw = self.decoded_bytes()
        w, h, fmt = self.width, self.height, self.format
        if fmt in DXT_FORMATS:
            dds = _build_dds(fmt, w, h, raw)
            try:
                im = Image.open(io.BytesIO(dds))
                im.load()
            except Exception as exc:
                raise MipError(f"Pillow DDS decode failed for {fmt}/{w}x{h}: {exc}") from exc
            return im.convert("RGBA")
        if fmt in LEGACY_BPP:
            return _decode_legacy(fmt, w, h, raw)
        raise MipError(f"unsupported pixel format {fmt}")

    def metadata(self) -> dict:
        return {
            "format_code": self.format,
            "format": self.format_name,
            "width": self.width,
            "height": self.height,
            "pitch": self.pitch,
            "compressed": self.compressed,
            "stored_size": self.stored_size,
            "raw_size": self.raw_size,
        }


def _build_dds(fmt: int, width: int, height: int, data: bytes) -> bytes:
    fourcc = DXT_FORMATS[fmt]
    block = DXT_BLOCK_BYTES[fmt]
    bx = max(1, (width + 3) // 4)
    by = max(1, (height + 3) // 4)
    linear = bx * by * block
    hdr = bytearray(124)
    struct.pack_into("<I", hdr, 0, 124)          # dwSize
    struct.pack_into("<I", hdr, 4, 0x00081007)   # CAPS|HEIGHT|WIDTH|PIXELFORMAT|LINEARSIZE
    struct.pack_into("<I", hdr, 8, height)
    struct.pack_into("<I", hdr, 12, width)
    struct.pack_into("<I", hdr, 16, linear)
    struct.pack_into("<I", hdr, 20, 0)           # depth
    struct.pack_into("<I", hdr, 24, 1)           # mip count
    # DDS_PIXELFORMAT at header-relative offset 72 (file offset 76)
    struct.pack_into("<I", hdr, 72, 32)          # dwSize
    struct.pack_into("<I", hdr, 76, 0x4)         # DDPF_FOURCC
    hdr[80:84] = fourcc
    struct.pack_into("<I", hdr, 104, 0x1000)     # DDSCAPS_TEXTURE
    return b"DDS " + bytes(hdr) + data


def _decode_legacy(fmt: int, w: int, h: int, raw: bytes) -> Image.Image:
    """Decode legacy raw pixel formats (not used by PCRS2006 car textures)."""
    if fmt == 3:  # RGB565
        px = struct.unpack(f"<{w * h}H", raw)
        im = Image.new("RGB", (w, h))
        out = []
        for v in px:
            out.append(((v >> 11) & 31) * 255 // 31)
            out.append(((v >> 5) & 63) * 255 // 63)
            out.append((v & 31) * 255 // 31)
        im.frombytes("RGB", bytes(out))
        return im.convert("RGBA")
    if fmt == 4:  # ARGB1555 (1-bit alpha)
        px = struct.unpack(f"<{w * h}H", raw)
        out = bytearray()
        for v in px:
            out.append(((v >> 10) & 31) * 255 // 31)
            out.append(((v >> 5) & 31) * 255 // 31)
            out.append((v & 31) * 255 // 31)
            out.append(255 if v & 0x8000 else 0)
        return Image.frombytes("RGBA", (w, h), bytes(out))
    if fmt == 5:  # ARGB4444
        px = struct.unpack(f"<{w * h}H", raw)
        out = bytearray()
        for v in px:
            out.append(((v >> 8) & 15) * 17)
            out.append(((v >> 4) & 15) * 17)
            out.append((v & 15) * 17)
            out.append(((v >> 12) & 15) * 17)
        return Image.frombytes("RGBA", (w, h), bytes(out))
    if fmt == 6:  # RGB24
        return Image.frombytes("RGB", (w, h), raw).convert("RGBA")
    if fmt == 7:  # RGBA32
        return Image.frombytes("RGBA", (w, h), raw)
    raise MipError(f"unsupported legacy pixel format {fmt}")


def _iter_bmap(ct: bytes, start: int = 0x20):
    p = start
    n = len(ct)
    while p + 12 <= n:
        while p < n and ct[p] == 0x20:
            p += 1
        if p + 12 > n:
            break
        if ct[p:p + 4] != b"PAMB":  # 'BMAP' stored reversed
            # Some modded loose MIPs (e.g. PCRS2006 fastgdyr_wc.mip) carry
            # appended high-res/unused data after the declared BMAP chain.
            # Stop cleanly and let the caller report the trailing byte count.
            return
        flags, size = struct.unpack_from("<II", ct, p + 4)
        body = p + 12
        body_end = body + size
        q = body
        while q < body_end and ct[q] == 0x20:
            q += 1
        if ct[q:q + 4] != b"DHMB":
            raise MipError(f"expected BMHD at 0x{q:x}")
        hs = struct.unpack_from("<I", ct, q + 8)[0]
        bmhd = ct[q + 12:q + 12 + hs]
        if len(bmhd) < 14:
            raise MipError("short BMHD")
        fmt, w, h, pitch, comp = struct.unpack_from("<BIIIB", bmhd, 0)
        r = q + 12 + hs
        # 2 x 0x20 pad bytes can separate BMHD and DATA
        while r < body_end and ct[r] == 0x20:
            r += 1
        if ct[r:r + 4] != b"ATAD":
            raise MipError(f"expected DATA at 0x{r:x}, got {ct[r:r + 4]!r}")
        dsz = struct.unpack_from("<I", ct, r + 8)[0]
        payload = ct[r + 12:r + 12 + dsz]
        yield p, body, body_end, fmt, w, h, pitch, comp, payload
        p = body_end


@dataclass
class MipTexture:
    signature: Tuple[int, int]
    format: int
    address_flags: int
    width_exponent: int
    height_exponent: int
    color_key: int
    mip_count: int
    texture_option: int
    texture_factor: float
    reserved: int
    levels: List[MipLevel] = field(default_factory=list)
    trailing_bytes: int = 0

    # header helpers -----------------------------------------------------
    @property
    def format_name(self) -> str:
        return format_name(self.format)

    @property
    def width(self) -> int:
        return 1 << self.width_exponent

    @property
    def height(self) -> int:
        return 1 << self.height_exponent

    @property
    def top_level(self) -> MipLevel:
        if not self.levels:
            raise MipError("MIP has no levels")
        return max(self.levels, key=lambda l: (l.width * l.height, l.width))

    @property
    def base_level(self) -> MipLevel:
        """Largest (top/base) mip level."""
        return self.top_level

    def image(self, level: int = -1) -> Image.Image:
        lv = self.levels[level]
        return lv.to_image()

    def metadata(self) -> dict:
        top = self.top_level if self.levels else None
        return {
            "signature": list(self.signature),
            "format_code": self.format,
            "format": self.format_name,
            "address_flags": self.address_flags,
            "clamp_u": bool(self.address_flags & 1),
            "clamp_v": bool(self.address_flags & 2),
            "width_exponent": self.width_exponent,
            "height_exponent": self.height_exponent,
            "width": self.width,
            "height": self.height,
            "color_key": f"0x{self.color_key:08x}",
            "mip_count": self.mip_count,
            "texture_option": self.texture_option,
            "texture_factor": self.texture_factor,
            "reserved": self.reserved,
            "stored_levels": len(self.levels),
            "trailing_bytes": self.trailing_bytes,
            "levels": [lv.metadata() for lv in self.levels],
            "top_level": top.metadata() if top else None,
        }

    # parsing ------------------------------------------------------------
    @classmethod
    def from_bytes(cls, data: bytes) -> "MipTexture":
        if len(data) < 32:
            raise MipError("MIP payload shorter than 32-byte header")
        sig = (data[0], data[1])
        fmt = data[2]
        addr = data[3]
        wexp, hexp, ckey, mipcount, opt, factor, reserved = struct.unpack_from(
            "<IIIIIfI", data, 4
        )
        tex = cls(sig, fmt, addr, wexp, hexp, ckey, mipcount, opt, factor, reserved)
        for p, body, body_end, bfmt, w, h, pitch, comp, payload in _iter_bmap(data):
            tex.levels.append(
                MipLevel(
                    format=bfmt,
                    width=w,
                    height=h,
                    pitch=pitch,
                    compressed=bool(comp),
                    stored_size=len(payload),
                    encoded=payload,
                    offset=p,
                    end_offset=body_end,
                )
            )
        if not tex.levels:
            raise MipError("MIP payload contains no BMAP levels")
        last_end = max(lv.end_offset for lv in tex.levels)
        # skip up to two 0x20 separator bytes after the last BMAP
        skip = 0
        while last_end + skip < len(data) and data[last_end + skip] == 0x20 and skip < 2:
            skip += 1
        tex.trailing_bytes = max(0, len(data) - (last_end + skip))
        # sanity: largest level should match header exponents unless a partial
        # top-only chain was stored (common for static textures)
        top = tex.top_level
        if top.width > tex.width or top.height > tex.height:
            raise MipError(
                f"top level {top.width}x{top.height} exceeds header "
                f"{tex.width}x{tex.height}"
            )
        return tex


def parse_mip(data: bytes) -> MipTexture:
    return MipTexture.from_bytes(data)


def decode_mip_image(data: bytes) -> Image.Image:
    return MipTexture.from_bytes(data).image(-1)


if __name__ == "__main__":
    import json
    import sys

    if len(sys.argv) < 2:
        print("usage: python mip_reader.py <file.mip> [out.png]")
        raise SystemExit(1)
    raw = open(sys.argv[1], "rb").read()
    mt = MipTexture.from_bytes(raw)
    print(json.dumps(mt.metadata(), indent=2))
    if len(sys.argv) > 2:
        mt.image(-1).save(sys.argv[2])
        print("wrote", sys.argv[2])
