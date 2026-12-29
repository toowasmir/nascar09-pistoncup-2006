#!/usr/bin/env python3
"""Xbox 360 XPR2 texture parser, decoder (.xpr -> .png) and encoder (.png -> .xpr).

Format verified against textures extracted from the NASCAR 09 (Xbox 360)
BGFA1.05 archives (qkl_boot.ast / qkl_fe2ig.ast / qkl_misc.ast):
    paint-car-0.xpr, paint-cot-0.xpr, 124-0.xpr, carglassalpha_cot_col.xpr,
    tireface.xpr, sample DXT1/DXT3/DXT5/DXN/A8R8G8B8/L8 assets.

Implements:
  * XPR2 header + resource tag table + D3DTexture (Xbox 360 fetch constant)
  * Xbox 360 Xenos 2D and 3D tiling / untiling (XGAddress2DTiledOffset /
    XGAddress3DTiledOffset), 16-bit and 32-bit endian swaps
  * DXT1 (BC1), DXT3 (BC2), DXT5 (BC3), DXN (BC5), A8R8G8B8 (k_8_8_8_8),
    L8 (k_8) decode; DXT1/DXT3/DXT5/A8R8G8B8/L8 encode
  * .png -> .xpr patching against an existing XPR2 template (same format and
    dimensions) and fresh XPR2 creation
  * round-trip verification

Usage:
    python tools/nascar09/xpr.py info XPR
    python tools/nascar09/xpr.py decode XPR OUT_PREFIX [--tex N]
    python tools/nascar09/xpr.py encode IN_PNG TEMPLATE_XPR OUT_XPR [--tex N]
    python tools/nascar09/xpr.py create IN_PNG OUT_XPR [--format dxt1]
    python tools/nascar09/xpr.py test-roundtrip XPR WORKDIR [--tex N]

For 3D (TX3D) textures, ``decode`` writes OUT_PREFIX_z0.png, _z1.png, ...
``encode`` accepts a vertical strip PNG of size width x (height*depth).
"""
from __future__ import annotations

import argparse
import math
import os
import struct
import sys
from dataclasses import dataclass
from typing import List, Optional, Tuple

try:
    from PIL import Image
except Exception as exc:  # pragma: no cover
    raise SystemExit("Pillow (PIL) is required: pip install pillow") from exc

MAGIC = b"XPR2"

# Xbox 360 Xenos texture format codes (fetch constant dword1 bits 0..5)
FMT_8 = 2
FMT_1_5_5_5 = 3
FMT_5_6_5 = 4
FMT_6_5_5 = 5
FMT_8_8_8_8 = 6
FMT_8_8 = 10
FMT_DXT1 = 18
FMT_DXT2_3 = 19
FMT_DXT4_5 = 20
FMT_DXN = 49

# "Effective" format byte = (format code) | (endianness << 6)
# Observed in NASCAR 09 XPR2 files:
#   0x52 = DXT1 (endian 8in16)        0x53 = DXT3/DXT2_3 (8in16)
#   0x54 = DXT5/DXT4_5 (8in16)        0x71 = DXN/BC5 (8in16)
#   0x86 = A8R8G8B8/k_8_8_8_8 (8in32) 0x02 = L8/k_8 (no swap)
#   0x44 = R5G6B5 (endian 0x01?) etc.
FORMAT_NAMES = {
    0x02: "L8",
    0x12: "A1R5G5B5?",  # unlikely
    0x43: "R5G5B5A1?",
    0x44: "R5G6B5",
    0x52: "DXT1",
    0x53: "DXT3",
    0x54: "DXT5",
    0x71: "DXN",
    0x86: "A8R8G8B8",
}


def format_name(fmt_byte: int) -> str:
    return FORMAT_NAMES.get(fmt_byte, f"unk_0x{fmt_byte:02x}")


def gpu_format_code(fmt_byte: int) -> int:
    return fmt_byte & 0x3F


def format_endian(fmt_byte: int) -> int:
    return (fmt_byte >> 6) & 3


def block_pixel_size(fmt_byte: int) -> int:
    """Pixels per tiling block (4 for DXT/DXN, 1 for raw formats)."""
    gf = gpu_format_code(fmt_byte)
    return 4 if gf in (FMT_DXT1, FMT_DXT2_3, FMT_DXT4_5, FMT_DXN) else 1


def bytes_per_block(fmt_byte: int) -> int:
    gf = gpu_format_code(fmt_byte)
    if gf == FMT_DXT1:
        return 8
    if gf in (FMT_DXT2_3, FMT_DXT4_5, FMT_DXN):
        return 16
    if gf == FMT_8_8_8_8:
        return 4
    if gf in (FMT_8,):
        return 1
    if gf in (FMT_8_8, FMT_5_6_5, FMT_6_5_5, FMT_1_5_5_5, FMT_5_6_5):
        return 2
    raise ValueError(f"unsupported GPU format code {gf}")


def is_dxt(fmt_byte: int) -> bool:
    return gpu_format_code(fmt_byte) in (FMT_DXT1, FMT_DXT2_3, FMT_DXT4_5, FMT_DXN)


# ---------------------------------------------------------------------------
# Endian helpers
# ---------------------------------------------------------------------------
def swap_bytes(data: bytes, unit: int) -> bytes:
    """Swap every ``unit`` bytes (2 or 4). Other units are returned unchanged."""
    if unit == 1:
        return data
    n = len(data) - (len(data) % unit)
    arr = bytearray(data[:n])
    if unit == 2:
        arr[0::2], arr[1::2] = arr[1::2], arr[0::2]
        return bytes(arr) + data[n:]
    if unit == 4:
        arr[0::4], arr[1::4], arr[2::4], arr[3::4] = (
            arr[3::4], arr[2::4], arr[1::4], arr[0::4])
        return bytes(arr) + data[n:]
    # generic
    out = bytearray(len(data))
    for i in range(0, n, unit):
        out[i:i + unit] = data[i:i + unit][::-1]
    out[n:] = data[n:]
    return bytes(out)


def endian_unit(endian_code: int) -> int:
    # Xenos fetch endianness: 0 none, 1 8in16 (swap 2), 2 8in32 (swap 4), 3 16in32
    if endian_code == 1:
        return 2
    if endian_code == 2:
        return 4
    if endian_code == 3:
        return 2  # not seen in NASCAR 09 textures
    return 1


# ---------------------------------------------------------------------------
# Xenos tiling (from Xenia's texture_util.cc / XGAddress*TiledOffset)
# ---------------------------------------------------------------------------
def tiled_offset_2d(x: int, y: int, width_blocks: int, bpb_log2: int) -> int:
    """Byte offset of linear block (x, y) in a 2D tiled texture."""
    width = (width_blocks + 31) & ~31
    macro = ((x >> 5) + (y >> 5) * (width >> 5)) << (bpb_log2 + 7)
    micro = ((x & 7) + ((y & 0xE) << 2)) << bpb_log2
    offset = macro + ((micro & ~0xF) << 1) + (micro & 0xF) + ((y & 1) << 4)
    return (((offset & ~0x1FF) << 3) + ((y & 16) << 7) + ((offset & 0x1C0) << 2) +
            (((((y & 8) >> 2) + (x >> 3)) & 3) << 6) + (offset & 0x3F))


def tiled_offset_3d(x: int, y: int, z: int, pitch_h: int, pitch_v: int,
                    bpb_log2: int) -> int:
    """Byte offset of linear block (x, y, z) in a 3D tiled (volume) texture."""
    width = (pitch_h + 31) & ~31
    height = (pitch_v + 31) & ~31
    macro_outer = ((y >> 4) + (z >> 2) * (height >> 4)) * (width >> 5)
    macro = ((((x >> 5) + macro_outer) << (bpb_log2 + 6)) & 0xFFFFFFF) << 1
    micro = (((x & 7) + ((y & 6) << 2)) << (bpb_log2 + 6)) >> 6
    offset_outer = ((y >> 3) + (z >> 2)) & 1
    offset1 = offset_outer + ((((x >> 3) + (offset_outer << 1)) & 3) << 1)
    offset2 = ((macro + (micro & ~15)) << 1) + (micro & 15) + \
              ((z & 3) << (bpb_log2 + 6)) + ((y & 1) << 4)
    address = (offset1 & 1) << 3
    address += (offset2 >> 6) & 7
    address <<= 3
    address += offset1 & ~1
    address <<= 2
    address += offset2 & ~511
    address <<= 3
    address += offset2 & 63
    return address


def block_shape(width: int, height: int, fmt_byte: int) -> Tuple[int, int, int]:
    """Return (blocks_x, blocks_y, bytes_per_block) of one mip level."""
    bp = block_pixel_size(fmt_byte)
    bpb = bytes_per_block(fmt_byte)
    bx = (width + bp - 1) // bp
    by = (height + bp - 1) // bp
    return bx, by, bpb


def base_level_size(width: int, height: int, depth: int, fmt_byte: int) -> int:
    """Linear (packed) byte size of mip 0."""
    bx, by, bpb = block_shape(width, height, fmt_byte)
    return bx * by * bpb * max(1, depth)


def stored_level0_size(width: int, height: int, depth: int, fmt_byte: int,
                       tiled: bool = True) -> int:
    """Number of bytes mip 0 occupies in vidmem.

    Tiled 3D textures (TX3D) have their depth padded to a multiple of 4
    (the Xenos 32x32x4 volume tile depth), so a 256x256x2 volume occupies
    0x40000 bytes rather than 0x20000 (verified with tireface.xpr).
    """
    bx, by, bpb = block_shape(width, height, fmt_byte)
    depth = max(1, depth)
    if depth > 1 and tiled:
        depth = (depth + 3) & ~3
    return bx * by * bpb * depth


def untile_level(data: bytes, width: int, height: int, depth: int,
                 fmt_byte: int, tiled: bool = True) -> bytes:
    """Convert stored (tiled, host-endian) texture data for mip 0 into linear
    block order (each block still in on-disk block layout)."""
    bx, by, bpb = block_shape(width, height, fmt_byte)
    depth = max(1, depth)
    need = bx * by * bpb * depth
    storage = stored_level0_size(width, height, depth, fmt_byte, tiled)
    if len(data) < storage:
        raise ValueError(f"texture data too short: have {len(data)}, need {storage}")
    if not tiled:
        return bytes(data[:need])
    log = bpb.bit_length() - 1
    out = bytearray(need)
    if depth == 1:
        for y in range(by):
            for x in range(bx):
                src = tiled_offset_2d(x, y, bx, log)
                dst = (y * bx + x) * bpb
                if src + bpb <= storage:
                    out[dst:dst + bpb] = data[src:src + bpb]
    else:
        plane = bx * by * bpb
        for z in range(depth):
            for y in range(by):
                for x in range(bx):
                    src = tiled_offset_3d(x, y, z, bx, by, log)
                    dst = z * plane + (y * bx + x) * bpb
                    if src + bpb <= storage:
                        out[dst:dst + bpb] = data[src:src + bpb]
    return bytes(out)


def tile_level(linear: bytes, width: int, height: int, depth: int,
               fmt_byte: int, tiled: bool = True) -> bytes:
    """Inverse of :func:`untile_level`: linear blocks -> stored tiled data."""
    bx, by, bpb = block_shape(width, height, fmt_byte)
    depth = max(1, depth)
    need = bx * by * bpb * depth
    storage = stored_level0_size(width, height, depth, fmt_byte, tiled)
    if len(linear) < need:
        raise ValueError(f"linear data too short: have {len(linear)}, need {need}")
    if not tiled:
        return bytes(linear[:need])
    log = bpb.bit_length() - 1
    out = bytearray(storage)
    if depth == 1:
        for y in range(by):
            for x in range(bx):
                src = (y * bx + x) * bpb
                dst = tiled_offset_2d(x, y, bx, log)
                if dst + bpb <= storage:
                    out[dst:dst + bpb] = linear[src:src + bpb]
    else:
        plane = bx * by * bpb
        for z in range(depth):
            for y in range(by):
                for x in range(bx):
                    src = z * plane + (y * bx + x) * bpb
                    dst = tiled_offset_3d(x, y, z, bx, by, log)
                    if dst + bpb <= storage:
                        out[dst:dst + bpb] = linear[src:src + bpb]
    return bytes(out)


# ---------------------------------------------------------------------------
# XPR2 container structures
# ---------------------------------------------------------------------------
@dataclass
class ResourceTag:
    index: int
    type: bytes
    offset: int            # relative to sysmem start (file offset 0x0C)
    size: int
    name_offset: int       # relative to sysmem start
    flags: int
    name: str = ""


@dataclass
class TextureDesc:
    index: int
    tag: ResourceTag
    raw_header: bytes      # 0x34 bytes D3DTexture
    common: int
    data: int
    lock: int
    dwords: Tuple[int, ...]  # 13 dwords
    fetch: Tuple[int, ...]   # 6 fetch constant dwords (indices 7..12)
    width: int
    height: int
    depth: int
    format_byte: int
    gpu_format: int
    endian_code: int
    tiled: bool
    pitch: int
    base_address: int
    dimension: int
    packed_mips: bool
    mip_min_level: int
    mip_max_level: int
    swizzle: int
    is_3d: bool
    is_2d: bool

    @property
    def format_name(self) -> str:
        return format_name(self.format_byte)

    @property
    def data_offset(self) -> int:
        return self.base_address << 12


class XPRFile:
    """Parsed XPR2 file (big-endian header, sysmem resource table, vidmem data)."""

    def __init__(self, data: bytes):
        if len(data) < 12 or data[:4] != MAGIC:
            raise ValueError("not an XPR2 file (bad magic)")
        self.raw = data
        self.magic = data[:4]
        self.header_size, self.data_size = struct.unpack_from(">II", data, 4)
        self.sysmem = data[12:12 + self.header_size]
        self.vidmem = data[12 + self.header_size:12 + self.header_size + self.data_size]
        if len(self.sysmem) != self.header_size:
            raise ValueError(f"truncated XPR2 sysmem: want {self.header_size}, have {len(self.sysmem)}")
        if len(self.vidmem) != self.data_size:
            raise ValueError(f"truncated XPR2 vidmem: want {self.data_size}, have {len(self.vidmem)}")
        self.tags: List[ResourceTag] = []
        self.textures: List[TextureDesc] = []
        self._parse()

    def _parse(self) -> None:
        sm = self.sysmem
        if len(sm) < 4:
            raise ValueError("XPR2 sysmem too small")
        count = struct.unpack_from(">I", sm, 0)[0]
        if count > 64:
            raise ValueError(f"implausible resource count {count}")
        pos = 4
        for i in range(count):
            if pos + 20 > len(sm):
                raise ValueError("resource tag table extends past sysmem")
            typ = sm[pos:pos + 4]
            off, size, name_off, flags = struct.unpack_from(">IIII", sm, pos + 4)
            tag = ResourceTag(i, typ, off, size, name_off, flags)
            if 0 <= name_off < len(sm):
                nm = sm[name_off:].split(b"\0", 1)[0]
                tag.name = nm.decode("latin-1", "replace")
            self.tags.append(tag)
            pos += 20
        for tag in self.tags:
            if tag.type in (b"TX2D", b"TX3D", b"TXCM"):
                if tag.offset + 0x34 > len(sm):
                    raise ValueError(f"texture tag {tag.index} header outside sysmem")
                tex = self._parse_texture(tag, sm[tag.offset:tag.offset + 0x34])
                self.textures.append(tex)

    def _parse_texture(self, tag: ResourceTag, raw: bytes) -> TextureDesc:
        dw = struct.unpack(">13I", raw)
        common, data, lock = dw[0], dw[1], dw[2]
        d0, d1, d2, d3, d4, d5 = dw[7:13]
        fmt_byte = d1 & 0xFF
        gpu = fmt_byte & 0x3F
        endian = (fmt_byte >> 6) & 3
        pitch = (d0 >> 22) & 0x1FF
        tiled = bool((d0 >> 31) & 1)
        base_addr = (d1 >> 12) & 0xFFFFF
        dimension = (d5 >> 9) & 3
        packed_mips = bool((d5 >> 11) & 1)
        mip_min = (d4 >> 2) & 0xF
        mip_max = (d4 >> 6) & 0xF
        swizzle = (d3 >> 1) & 0xFFF
        is_3d = tag.type == b"TX3D" or dimension == 2
        if is_3d:
            width = (d2 & 0x7FF) + 1
            height = ((d2 >> 11) & 0x7FF) + 1
            depth = ((d2 >> 22) & 0x3FF) + 1
        else:
            width = (d2 & 0x1FFF) + 1
            height = ((d2 >> 13) & 0x1FFF) + 1
            depth = 1
        return TextureDesc(
            index=len(self.textures), tag=tag, raw_header=raw,
            common=common, data=data, lock=lock, dwords=dw, fetch=dw[7:13],
            width=width, height=height, depth=depth, format_byte=fmt_byte,
            gpu_format=gpu, endian_code=endian, tiled=tiled, pitch=pitch,
            base_address=base_addr, dimension=dimension, packed_mips=packed_mips,
            mip_min_level=mip_min, mip_max_level=mip_max, swizzle=swizzle,
            is_3d=is_3d, is_2d=not is_3d,
        )

    # -- API -------------------------------------------------------------
    def texture(self, index: int = 0) -> TextureDesc:
        if not self.textures:
            raise ValueError("XPR2 file contains no texture resources")
        if index < 0 or index >= len(self.textures):
            raise IndexError(f"texture index {index} out of range ({len(self.textures)})")
        return self.textures[index]

    def raw_level0(self, tex: TextureDesc, already_swapped: bool = False) -> bytes:
        """Return the stored (tiled) bytes of mip 0, with endian swap applied."""
        need = stored_level0_size(tex.width, tex.height, tex.depth, tex.format_byte, tex.tiled)
        off = tex.data_offset
        if off + need > len(self.vidmem):
            raise ValueError(
                f"texture data range 0x{off:x}+0x{need:x} exceeds vidmem size 0x{len(self.vidmem):x} "
                f"(texture {tex.width}x{tex.height}x{tex.depth}, {tex.format_name})")
        stored = self.vidmem[off:off + need]
        if already_swapped:
            return stored
        return swap_bytes(stored, endian_unit(tex.endian_code))

    def summary(self) -> str:
        lines = [
            f"XPR2 header_size=0x{self.header_size:x} data_size=0x{self.data_size:x} "
            f"(file {len(self.raw)} bytes, {len(self.tags)} resource tags)",
        ]
        for t in self.tags:
            lines.append(f"  tag[{t.index}] {t.type.decode('latin-1')} off=0x{t.offset:x} "
                         f"size=0x{t.size:x} name_off=0x{t.name_offset:x} flags=0x{t.flags:x} name={t.name!r}")
        for t in self.textures:
            lines += [
                f"  texture[{t.index}] {t.tag.type.decode('latin-1')} {t.format_name} (0x{t.format_byte:02x}) "
                f"{t.width}x{t.height}" + (f"x{t.depth}" if t.is_3d else ""),
                f"    gpu_format={t.gpu_format} endian={t.endian_code} tiled={int(t.tiled)} pitch={t.pitch} "
                f"base_addr=0x{t.base_address:x} (data_off=0x{t.data_offset:x}) dim={t.dimension} "
                f"packed_mips={int(t.packed_mips)} mip_levels={t.mip_min_level}..{t.mip_max_level} swizzle=0x{t.swizzle:03x}",
                f"    fetch dwords: {[f'0x{x:08x}' for x in t.fetch]}",
                f"    mip0 linear bytes={base_level_size(t.width, t.height, t.depth, t.format_byte)} "
                f"stored bytes={stored_level0_size(t.width, t.height, t.depth, t.format_byte, t.tiled)} "
                f"bytes_per_block={bytes_per_block(t.format_byte)} block_px={block_pixel_size(t.format_byte)}",
            ]
        return "\n".join(lines)

    def rebuild(self, new_vidmem: bytes, new_texture_headers: Optional[List[bytes]] = None) -> bytes:
        """Return a new XPR2 file with replaced vidmem (and optionally D3DTexture headers)."""
        sysmem = bytearray(self.sysmem)
        if new_texture_headers:
            for tex, hdr in zip(self.textures, new_texture_headers):
                if len(hdr) != 0x34:
                    raise ValueError("texture header must be 0x34 bytes")
                sysmem[tex.tag.offset:tex.tag.offset + 0x34] = hdr
        hdr = bytearray(12)
        hdr[0:4] = MAGIC
        struct.pack_into(">II", hdr, 4, len(sysmem), len(new_vidmem))
        return bytes(hdr) + bytes(sysmem) + new_vidmem


# ---------------------------------------------------------------------------
# Block codecs (canonical little-endian DXT block layout after endian swap)
# ---------------------------------------------------------------------------
def _rgb565_to_rgb(c: int) -> Tuple[int, int, int]:
    return (((c >> 11) & 31) * 255 // 31,
            ((c >> 5) & 63) * 255 // 63,
            (c & 31) * 255 // 31)


def _rgb_to_565(r: int, g: int, b: int) -> int:
    r5 = (r * 31 + 127) // 255
    g6 = (g * 63 + 127) // 255
    b5 = (b * 31 + 127) // 255
    return (r5 << 11) | (g6 << 5) | b5


def decode_dxt1(lin: bytes, width: int, height: int, four_cc: bool = False) -> Image.Image:
    img = Image.new("RGBA", (width, height))
    px = img.load()
    bx, by, bpb = block_shape(width, height, 0x52)
    for yb in range(by):
        for xb in range(bx):
            o = (yb * bx + xb) * 8
            if o + 8 > len(lin):
                break
            c0, c1, idx = struct.unpack_from("<HHI", lin, o)
            a = _rgb565_to_rgb(c0)
            b = _rgb565_to_rgb(c1)
            if c0 > c1 or four_cc:
                cols = (a + (255,), b + (255,),
                        tuple((2 * a[k] + b[k]) // 3 for k in range(3)) + (255,),
                        tuple((a[k] + 2 * b[k]) // 3 for k in range(3)) + (255,))
            else:
                cols = (a + (255,), b + (255,),
                        tuple((a[k] + b[k]) // 2 for k in range(3)) + (255,),
                        (0, 0, 0, 0))
            for py in range(4):
                yy = yb * 4 + py
                if yy >= height:
                    continue
                for pxx in range(4):
                    xx = xb * 4 + pxx
                    if xx < width:
                        px[xx, yy] = cols[(idx >> (2 * (py * 4 + pxx))) & 3]
    return img


def decode_dxt3(lin: bytes, width: int, height: int) -> Image.Image:
    img = Image.new("RGBA", (width, height))
    px = img.load()
    bx, by, _ = block_shape(width, height, 0x53)
    for yb in range(by):
        for xb in range(bx):
            o = (yb * bx + xb) * 16
            if o + 16 > len(lin):
                break
            alpha = int.from_bytes(lin[o:o + 8], "little")
            c0, c1, idx = struct.unpack_from("<HHI", lin, o + 8)
            a = _rgb565_to_rgb(c0)
            b = _rgb565_to_rgb(c1)
            cols = (a, b,
                    tuple((2 * a[k] + b[k]) // 3 for k in range(3)),
                    tuple((a[k] + 2 * b[k]) // 3 for k in range(3)))
            for py in range(4):
                yy = yb * 4 + py
                if yy >= height:
                    continue
                for pxx in range(4):
                    xx = xb * 4 + pxx
                    if xx < width:
                        p = py * 4 + pxx
                        av = ((alpha >> (4 * p)) & 0xF) * 17
                        px[xx, yy] = cols[(idx >> (2 * p)) & 3] + (av,)
    return img


def decode_dxt5(lin: bytes, width: int, height: int) -> Image.Image:
    img = Image.new("RGBA", (width, height))
    px = img.load()
    bx, by, _ = block_shape(width, height, 0x54)
    for yb in range(by):
        for xb in range(bx):
            o = (yb * bx + xb) * 16
            if o + 16 > len(lin):
                break
            a0 = lin[o]
            a1 = lin[o + 1]
            abits = int.from_bytes(lin[o + 2:o + 8], "little")
            if a0 > a1:
                al = [a0, a1] + [((7 - i) * a0 + i * a1) // 7 for i in range(1, 7)]
            else:
                al = [a0, a1] + [((5 - i) * a0 + i * a1) // 5 for i in range(1, 5)] + [0, 255]
            c0, c1, idx = struct.unpack_from("<HHI", lin, o + 8)
            a = _rgb565_to_rgb(c0)
            b = _rgb565_to_rgb(c1)
            cols = (a, b,
                    tuple((2 * a[k] + b[k]) // 3 for k in range(3)),
                    tuple((a[k] + 2 * b[k]) // 3 for k in range(3)))
            for py in range(4):
                yy = yb * 4 + py
                if yy >= height:
                    continue
                for pxx in range(4):
                    xx = xb * 4 + pxx
                    if xx < width:
                        p = py * 4 + pxx
                        px[xx, yy] = cols[(idx >> (2 * p)) & 3] + (al[(abits >> (3 * p)) & 7],)
    return img


def _decode_bc4_block(block: bytes) -> List[int]:
    a0, a1 = block[0], block[1]
    bits = int.from_bytes(block[2:8], "little")
    if a0 > a1:
        al = [a0, a1] + [((7 - i) * a0 + i * a1) // 7 for i in range(1, 7)]
    else:
        al = [a0, a1] + [((5 - i) * a0 + i * a1) // 5 for i in range(1, 5)] + [0, 255]
    return [al[(bits >> (3 * i)) & 7] for i in range(16)]


def decode_dxn(lin: bytes, width: int, height: int) -> Image.Image:
    """BC5/DXN normal map: R = red block, G = green block, B = 0, A = 255."""
    img = Image.new("RGBA", (width, height))
    px = img.load()
    bx, by, _ = block_shape(width, height, 0x71)
    for yb in range(by):
        for xb in range(bx):
            o = (yb * bx + xb) * 16
            if o + 16 > len(lin):
                break
            rr = _decode_bc4_block(lin[o:o + 8])
            gg = _decode_bc4_block(lin[o + 8:o + 16])
            for py in range(4):
                yy = yb * 4 + py
                if yy >= height:
                    continue
                for pxx in range(4):
                    xx = xb * 4 + pxx
                    if xx < width:
                        p = py * 4 + pxx
                        px[xx, yy] = (rr[p], gg[p], 0, 255)
    return img


def decode_a8r8g8b8(lin: bytes, width: int, height: int) -> Image.Image:
    """Xbox 360 D3DFMT_A8R8G8B8 after 8in32 swap: memory bytes are B,G,R,A."""
    raw = lin[:width * height * 4]
    im = Image.frombytes("RGBA", (width, height), raw)
    r, g, b, a = im.split()
    # bytes were B,G,R,A (x=B, y=G, z=R, w=A); fetch swizzle (Z,Y,X,W) yields RGB
    return Image.merge("RGBA", (b, g, r, a))


def decode_l8(lin: bytes, width: int, height: int) -> Image.Image:
    return Image.frombytes("L", (width, height), lin[:width * height]).convert("RGBA")


def decode_rgb565(lin: bytes, width: int, height: int) -> Image.Image:
    img = Image.new("RGBA", (width, height))
    px = img.load()
    for y in range(height):
        for x in range(width):
            o = (y * width + x) * 2
            c = struct.unpack_from("<H", lin, o)[0]
            r, g, b = _rgb565_to_rgb(c)
            px[x, y] = (r, g, b, 255)
    return img


def decode_blocks(lin: bytes, width: int, height: int, format_byte: int) -> Image.Image:
    gf = gpu_format_code(format_byte)
    if gf == FMT_DXT1:
        return decode_dxt1(lin, width, height)
    if gf == FMT_DXT2_3:
        return decode_dxt3(lin, width, height)
    if gf == FMT_DXT4_5:
        return decode_dxt5(lin, width, height)
    if gf == FMT_DXN:
        return decode_dxn(lin, width, height)
    if gf == FMT_8_8_8_8:
        return decode_a8r8g8b8(lin, width, height)
    if gf == FMT_8:
        return decode_l8(lin, width, height)
    if gf in (FMT_5_6_5, FMT_6_5_5):
        return decode_rgb565(lin, width, height)
    raise ValueError(f"decoding of format 0x{format_byte:02x} (gpu code {gf}) is not implemented")


# ---------------------------------------------------------------------------
# Encoders (linear canonical blocks)
# ---------------------------------------------------------------------------
def _block_pixels(img: Image.Image, xb: int, yb: int) -> List[Tuple[int, int, int, int]]:
    """Return 16 RGBA pixels for a 4x4 block, edge pixels clamped."""
    w, h = img.size
    px = img.load()
    out = []
    for py in range(4):
        yy = min(yb * 4 + py, h - 1)
        for pxx in range(4):
            xx = min(xb * 4 + pxx, w - 1)
            p = px[xx, yy]
            if not isinstance(p, tuple):
                p = (p,)
            if len(p) == 1:
                p = (p[0], p[0], p[0], 255)
            elif len(p) == 2:
                p = (p[0], p[0], p[0], p[1])
            elif len(p) == 3:
                p = (p[0], p[1], p[2], 255)
            out.append(p)
    return out


def _nearest_color_idx(pix: Tuple[int, int, int], palette: List[Tuple[int, int, int]]) -> int:
    best = 0
    bestd = 1 << 30
    r, g, b = pix
    for i, (pr, pg, pb) in enumerate(palette):
        d = (r - pr) * (r - pr) + (g - pg) * (g - pg) + (b - pb) * (b - pb)
        if d < bestd:
            bestd = d
            best = i
    return best


def _color_palette_4(c0: int, c1: int) -> List[Tuple[int, int, int]]:
    a = _rgb565_to_rgb(c0)
    b = _rgb565_to_rgb(c1)
    return [a, b,
            tuple((2 * a[k] + b[k]) // 3 for k in range(3)),
            tuple((a[k] + 2 * b[k]) // 3 for k in range(3))]


def _encode_color_block(pixels, force_4color: bool = True) -> Tuple[int, int, int]:
    """Return (c0, c1, indices_uint32) for a 4x4 block (DXT1/3/5 colour half)."""
    minc = [255, 255, 255]
    maxc = [0, 0, 0]
    has_transparent = False
    for r, g, b, a in pixels:
        if a < 128:
            has_transparent = True
        if r < minc[0]: minc[0] = r
        if g < minc[1]: minc[1] = g
        if b < minc[2]: minc[2] = b
        if r > maxc[0]: maxc[0] = r
        if g > maxc[1]: maxc[1] = g
        if b > maxc[2]: maxc[2] = b
    c0 = _rgb_to_565(*maxc)
    c1 = _rgb_to_565(*minc)
    transparent_mode = (not force_4color) and has_transparent
    if transparent_mode:
        # DXT1 3-colour + transparent mode requires c0 <= c1
        if c0 > c1:
            c0, c1 = c1, c0
        if c0 == c1:
            # make c0 < c1 while keeping a valid palette
            if c1 < 0xFFFF:
                c1 += 1
            else:
                c0 -= 1
        a = _rgb565_to_rgb(c0)
        b = _rgb565_to_rgb(c1)
        palette = [a, b, tuple((a[k] + b[k]) // 2 for k in range(3))]
    else:
        if c0 <= c1:
            c0, c1 = c1, c0
        if c0 == c1:
            # 4-colour mode is only active when c0 > c1; bump one endpoint
            if c0 > 0:
                c1 = c0 - 1
            else:
                c0 = 1
        palette = _color_palette_4(c0, c1)
    idx = 0
    for p in range(16):
        r, g, b, a = pixels[p]
        if transparent_mode and a < 128:
            code = 3
        else:
            code = _nearest_color_idx((r, g, b), palette)
            if code > 3:
                code = 3
        idx |= (code & 3) << (2 * p)
    return c0, c1, idx


def encode_dxt1(img: Image.Image, width: int, height: int) -> bytes:
    img = img.convert("RGBA")
    bx, by, _ = block_shape(width, height, 0x52)
    out = bytearray(bx * by * 8)
    for yb in range(by):
        for xb in range(bx):
            pixels = _block_pixels(img, xb, yb)
            c0, c1, idx = _encode_color_block(pixels, force_4color=False)
            struct.pack_into("<HHI", out, (yb * bx + xb) * 8, c0, c1, idx)
    return bytes(out)


def _encode_dxt3_alpha(pixels) -> int:
    val = 0
    for p in range(16):
        a = pixels[p][3]
        v = (a + 8) // 17
        if v > 15:
            v = 15
        val |= (v & 0xF) << (4 * p)
    return val


def _encode_dxt5_alpha(pixels) -> bytes:
    alphas = [p[3] for p in pixels]
    a0 = max(alphas)
    a1 = min(alphas)
    if a0 == a1:
        if a0 > 0:
            a1 = a0 - 1
        else:
            a0 = 1
    if a0 > a1:
        pal = [a0, a1] + [((7 - i) * a0 + i * a1) // 7 for i in range(1, 7)]
    else:
        pal = [a0, a1] + [((5 - i) * a0 + i * a1) // 5 for i in range(1, 5)] + [0, 255]
    bits = 0
    for p in range(16):
        a = alphas[p]
        best = 0
        bestd = 1 << 30
        for i, av in enumerate(pal):
            d = abs(a - av)
            if d < bestd:
                bestd = d
                best = i
        bits |= best << (3 * p)
    out = bytearray(8)
    out[0] = a0
    out[1] = a1
    out[2:8] = bits.to_bytes(6, "little")
    return bytes(out)


def encode_dxt3(img: Image.Image, width: int, height: int) -> bytes:
    img = img.convert("RGBA")
    bx, by, _ = block_shape(width, height, 0x53)
    out = bytearray(bx * by * 16)
    for yb in range(by):
        for xb in range(bx):
            pixels = _block_pixels(img, xb, yb)
            c0, c1, idx = _encode_color_block(pixels, force_4color=True)
            o = (yb * bx + xb) * 16
            out[o:o + 8] = _encode_dxt3_alpha(pixels).to_bytes(8, "little")
            struct.pack_into("<HHI", out, o + 8, c0, c1, idx)
    return bytes(out)


def encode_dxt5(img: Image.Image, width: int, height: int) -> bytes:
    img = img.convert("RGBA")
    bx, by, _ = block_shape(width, height, 0x54)
    out = bytearray(bx * by * 16)
    for yb in range(by):
        for xb in range(bx):
            pixels = _block_pixels(img, xb, yb)
            c0, c1, idx = _encode_color_block(pixels, force_4color=True)
            o = (yb * bx + xb) * 16
            out[o:o + 8] = _encode_dxt5_alpha(pixels)
            struct.pack_into("<HHI", out, o + 8, c0, c1, idx)
    return bytes(out)


def encode_a8r8g8b8(img: Image.Image, width: int, height: int) -> bytes:
    """Encode to memory byte order B,G,R,A (after the 8in32 swap)."""
    img = img.convert("RGBA")
    if img.size != (width, height):
        img = img.resize((width, height))
    r, g, b, a = img.split()
    return Image.merge("RGBA", (b, g, r, a)).tobytes()


def encode_l8(img: Image.Image, width: int, height: int) -> bytes:
    img = img.convert("L")
    if img.size != (width, height):
        img = img.resize((width, height))
    return img.tobytes()


def encode_blocks(img: Image.Image, width: int, height: int, format_byte: int) -> bytes:
    gf = gpu_format_code(format_byte)
    if gf == FMT_DXT1:
        return encode_dxt1(img, width, height)
    if gf == FMT_DXT2_3:
        return encode_dxt3(img, width, height)
    if gf == FMT_DXT4_5:
        return encode_dxt5(img, width, height)
    if gf == FMT_8_8_8_8:
        return encode_a8r8g8b8(img, width, height)
    if gf == FMT_8:
        return encode_l8(img, width, height)
    raise ValueError(f"encoding of format 0x{format_byte:02x} (gpu code {gf}) is not implemented")


# ---------------------------------------------------------------------------
# High-level decode / encode
# ---------------------------------------------------------------------------
def decode_xpr(data: bytes, tex_index: int = 0) -> Tuple[List[Image.Image], TextureDesc]:
    """Decode mip 0 of texture ``tex_index``. Returns (slices, TextureDesc).

    2D textures return a single image. 3D textures return one image per slice.
    """
    x = XPRFile(data)
    tex = x.texture(tex_index)
    stored = x.raw_level0(tex)
    lin = untile_level(stored, tex.width, tex.height, tex.depth, tex.format_byte, tex.tiled)
    frames: List[Image.Image] = []
    if not tex.is_3d:
        frames.append(decode_blocks(lin, tex.width, tex.height, tex.format_byte))
    else:
        gf = gpu_format_code(tex.format_byte)
        per_slice = base_level_size(tex.width, tex.height, 1, tex.format_byte)
        for z in range(tex.depth):
            chunk = lin[z * per_slice:(z + 1) * per_slice]
            if gf in (FMT_DXT1, FMT_DXT2_3, FMT_DXT4_5, FMT_DXN):
                frames.append(decode_blocks(chunk, tex.width, tex.height, tex.format_byte))
            else:
                frames.append(decode_blocks(chunk, tex.width, tex.height, tex.format_byte))
    return frames, tex


def encode_from_images(images: List[Image.Image], tex: TextureDesc) -> bytes:
    """Encode slice image(s) to linear/tiled canonical stored bytes for ``tex``
    (without endian swap)."""
    if not tex.is_3d:
        img = images[0]
        if img.size != (tex.width, tex.height):
            img = img.resize((tex.width, tex.height), Image.LANCZOS)
        lin = encode_blocks(img, tex.width, tex.height, tex.format_byte)
    else:
        if len(images) == 1 and images[0].size == (tex.width, tex.height * tex.depth):
            strip = images[0]
            images = [strip.crop((0, z * tex.height, tex.width, (z + 1) * tex.height))
                      for z in range(tex.depth)]
        if len(images) != tex.depth:
            raise ValueError(f"3D texture needs {tex.depth} slices, got {len(images)}")
        parts = []
        for img in images:
            if img.size != (tex.width, tex.height):
                img = img.resize((tex.width, tex.height), Image.LANCZOS)
            parts.append(encode_blocks(img, tex.width, tex.height, tex.format_byte))
        lin = b"".join(parts)
    return tile_level(lin, tex.width, tex.height, tex.depth, tex.format_byte, tex.tiled)


def patch_xpr(template: bytes, images: List[Image.Image], tex_index: int = 0) -> bytes:
    """Patch an existing XPR2 (same format & dimensions) with new image data."""
    x = XPRFile(template)
    tex = x.texture(tex_index)
    tiled_linear = encode_from_images(images, tex)
    stored = swap_bytes(tiled_linear, endian_unit(tex.endian_code))
    vid = bytearray(x.vidmem)
    off = tex.data_offset
    end = off + len(stored)
    if end > len(vid):
        raise ValueError(f"encoded texture ({len(stored)} bytes at 0x{off:x}) does not fit "
                         f"template vidmem ({len(vid)} bytes); use create() instead")
    vid[off:end] = stored
    return x.rebuild(bytes(vid))


def _make_texture_header(width: int, height: int, depth: int, format_byte: int,
                         is_3d: bool) -> bytes:
    """Build a 0x34-byte Xbox 360 D3DTexture header matching observed EA XPR2 files."""
    gf = gpu_format_code(format_byte)
    if is_3d:
        d0 = 0x80000002 | ((max(1, (width + 31) // 32) & 0x1FF) << 22)
        d2 = ((width - 1) & 0x7FF) | (((height - 1) & 0x7FF) << 11) | (((depth - 1) & 0x3FF) << 22)
        d5 = 0xC00  # dimension=2 (3D), packed mips
        d3 = 0xD10 if is_dxt(format_byte) else 0xC14
    else:
        d0 = 0x80000002 | ((max(1, (width + 31) // 32) & 0x1FF) << 22)
        d2 = ((width - 1) & 0x1FFF) | (((height - 1) & 0x1FFF) << 13)
        d5 = 0xA00
        d3 = 0xD10 if is_dxt(format_byte) else 0xC14
    if gf == FMT_8:
        d3 = 0x1400
    d1 = format_byte | (0 << 12)  # base_address = 0
    dw = [0x3, 0x1, 0x0, 0x0, 0x0, 0xFFFF0000, 0xFFFF0000, d0, d1, d2, d3, 0x0, d5]
    return struct.pack(">13I", *dw)


def create_xpr(images: List[Image.Image], fmt: str = "dxt1", width: Optional[int] = None,
               height: Optional[int] = None, depth: int = 1,
               padding: int = 0x1000) -> bytes:
    """Create a fresh XPR2 file from an image (or vertical strip for 3D)."""
    fmt_map = {
        "dxt1": 0x52, "dxt3": 0x53, "dxt5": 0x54,
        "a8r8g8b8": 0x86, "l8": 0x02,
    }
    key = fmt.lower().replace("_", "")
    if key not in fmt_map:
        raise ValueError(f"unsupported format {fmt!r}; choose from {sorted(fmt_map)}")
    format_byte = fmt_map[key]
    if not images:
        raise ValueError("at least one image required")
    # Determine dimensions.
    if width is None or height is None:
        img = images[0]
        if len(images) == 1 and depth > 1:
            if img.size[1] % depth != 0:
                raise ValueError("strip image height must be a multiple of depth")
            width = img.size[0]
            height = img.size[1] // depth
        else:
            width, height = img.size
    is_3d = depth > 1
    # Prepare a pseudo TextureDesc for encode_from_images.
    tag = ResourceTag(0, b"TX3D" if is_3d else b"TX2D", 0x20, 0x34, 0x18, 0)
    tex = TextureDesc(
        index=0, tag=tag, raw_header=b"", common=3, data=1, lock=0,
        dwords=(), fetch=(), width=width, height=height, depth=depth,
        format_byte=format_byte, gpu_format=gpu_format_code(format_byte),
        endian_code=format_endian(format_byte), tiled=True, pitch=max(1, (width + 31) // 32),
        base_address=0, dimension=2 if is_3d else 1, packed_mips=True,
        mip_min_level=0, mip_max_level=0, swizzle=0, is_3d=is_3d, is_2d=not is_3d,
    )
    # Convert single strip image into slices if needed.
    if is_3d and len(images) == 1 and images[0].size == (width, height * depth):
        strip = images[0]
        images = [strip.crop((0, z * height, width, (z + 1) * height)) for z in range(depth)]
    lin = encode_from_images(images, tex)
    stored = swap_bytes(lin, endian_unit(tex.endian_code))
    data_size = len(stored)
    if padding and data_size % padding:
        data_size = ((data_size + padding - 1) // padding) * padding
    vidmem = stored + b"\0" * (data_size - len(stored))
    # Build sysmem: count(4) + tag(20) + name "strName\0" (8) + texture header (0x34) = 0x54
    name = b"strName\0"
    name_off = 4 + 20
    tex_off = name_off + len(name)  # 0x20
    sysmem = bytearray()
    sysmem += struct.pack(">I", 1)
    sysmem += tag.type + struct.pack(">IIII", tex_off, 0x34, name_off, 0)
    sysmem += name
    assert len(sysmem) == tex_off
    sysmem += _make_texture_header(width, height, depth, format_byte, is_3d)
    assert len(sysmem) == 0x54
    hdr = MAGIC + struct.pack(">II", len(sysmem), len(vidmem))
    return hdr + bytes(sysmem) + vidmem


# ---------------------------------------------------------------------------
# Utilities / verification
# ---------------------------------------------------------------------------
def image_diff_stats(a: Image.Image, b: Image.Image) -> Tuple[float, float, float]:
    """Return (mean_abs_error_per_channel, psnr_db, max_abs_error) over RGBA."""
    a = a.convert("RGBA")
    b = b.convert("RGBA")
    if a.size != b.size:
        b = b.resize(a.size)
    pa = a.tobytes()
    pb = b.tobytes()
    n = len(pa)
    total = 0
    maxd = 0
    sumsq = 0
    for i in range(0, n, 4):
        # compare RGB (alpha dominates DXT3 flat areas in some assets; report RGBA though)
        for k in range(4):
            d = pa[i + k] - pb[i + k]
            ad = d if d >= 0 else -d
            total += ad
            sumsq += d * d
            if ad > maxd:
                maxd = ad
    mae = total / max(n, 1)
    mse = sumsq / max(n, 1)
    psnr = 99.0 if mse == 0 else 10.0 * math.log10(255.0 * 255.0 / mse)
    return mae, psnr, float(maxd)


def decode_to_pngs(xpr_path: str, out_prefix: str, tex_index: int = 0) -> List[str]:
    with open(xpr_path, "rb") as fh:
        data = fh.read()
    out_dir = os.path.dirname(os.path.abspath(out_prefix))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    frames, tex = decode_xpr(data, tex_index)
    paths = []
    if tex.is_3d:
        for z, im in enumerate(frames):
            p = f"{out_prefix}_z{z}.png"
            im.save(p)
            paths.append(p)
    else:
        p = f"{out_prefix}.png"
        frames[0].save(p)
        paths.append(p)
    return paths


def load_images_for_xpr(xpr_path: str, prefix: str, tex: TextureDesc) -> List[Image.Image]:
    if tex.is_3d:
        imgs = []
        for z in range(tex.depth):
            p = f"{prefix}_z{z}.png"
            if os.path.isfile(p):
                imgs.append(Image.open(p).convert("RGBA"))
            else:
                return [Image.open(prefix + ".png").convert("RGBA")]
        return imgs
    return [Image.open(prefix + ".png").convert("RGBA")]


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Xbox 360 XPR2 texture tool")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_info = sub.add_parser("info")
    p_info.add_argument("xpr")

    p_dec = sub.add_parser("decode", help="decode XPR mip 0 to PNG(s)")
    p_dec.add_argument("xpr")
    p_dec.add_argument("out_prefix")
    p_dec.add_argument("--tex", type=int, default=0)

    p_enc = sub.add_parser("encode", help="encode PNG(s) into a copy of an existing XPR template")
    p_enc.add_argument("png_prefix", help="PNG path without .png (or full .png path)")
    p_enc.add_argument("template_xpr")
    p_enc.add_argument("out_xpr")
    p_enc.add_argument("--tex", type=int, default=0)

    p_new = sub.add_parser("create", help="create a new XPR2 from PNG")
    p_new.add_argument("png", help="PNG file (vertical strip of depth slices for 3D)")
    p_new.add_argument("out_xpr")
    p_new.add_argument("--format", default="dxt1", help="dxt1|dxt3|dxt5|a8r8g8b8|l8")
    p_new.add_argument("--width", type=int, default=None)
    p_new.add_argument("--height", type=int, default=None)
    p_new.add_argument("--depth", type=int, default=1)

    p_rt = sub.add_parser("test-roundtrip", help="decode -> re-encode -> decode and compare")
    p_rt.add_argument("xpr")
    p_rt.add_argument("workdir")
    p_rt.add_argument("--tex", type=int, default=0)

    args = ap.parse_args(argv)

    try:
        if args.cmd == "info":
            with open(args.xpr, "rb") as fh:
                x = XPRFile(fh.read())
            print(x.summary())
        elif args.cmd == "decode":
            paths = decode_to_pngs(args.xpr, args.out_prefix, args.tex)
            with open(args.xpr, "rb") as fh:
                x = XPRFile(fh.read())
            print(f"{x.texture(args.tex).format_name} {x.texture(args.tex).width}x{x.texture(args.tex).height}"
                  f"{'x' + str(x.texture(args.tex).depth) if x.texture(args.tex).is_3d else ''} -> {', '.join(paths)}")
        elif args.cmd == "encode":
            with open(args.template_xpr, "rb") as fh:
                template = fh.read()
            x = XPRFile(template)
            tex = x.texture(args.tex)
            prefix = args.png_prefix[:-4] if args.png_prefix.lower().endswith(".png") else args.png_prefix
            imgs = load_images_for_xpr(args.template_xpr, prefix, tex)
            out = patch_xpr(template, imgs, args.tex)
            with open(args.out_xpr, "wb") as fh:
                fh.write(out)
            print(f"wrote {args.out_xpr} ({len(out)} bytes)")
        elif args.cmd == "create":
            img = Image.open(args.png).convert("RGBA")
            data = create_xpr([img], args.format, args.width, args.height, args.depth)
            with open(args.out_xpr, "wb") as fh:
                fh.write(data)
            print(f"wrote {args.out_xpr} ({len(data)} bytes)")
        elif args.cmd == "test-roundtrip":
            os.makedirs(args.workdir, exist_ok=True)
            with open(args.xpr, "rb") as fh:
                original = fh.read()
            x = XPRFile(original)
            tex = x.texture(args.tex)
            stem = os.path.join(args.workdir, os.path.splitext(os.path.basename(args.xpr))[0])
            frames, tex = decode_xpr(original, args.tex)
            perr = []
            if tex.is_3d:
                for z, im in enumerate(frames):
                    p = f"{stem}_z{z}.png"
                    im.save(p)
                    perr.append(p)
            else:
                p = stem + ".png"
                frames[0].save(p)
                perr.append(p)
            imgs2 = [Image.open(p).convert("RGBA") for p in perr]
            patched = patch_xpr(original, imgs2, args.tex)
            out_xpr = stem + "_roundtrip.xpr"
            with open(out_xpr, "wb") as fh:
                fh.write(patched)
            frames2, tex2 = decode_xpr(patched, args.tex)
            same_structure = (len(patched) == len(original) and
                              patched[:12 + x.header_size] == original[:12 + x.header_size])
            print(f"{os.path.basename(args.xpr)}: {tex.format_name} {tex.width}x{tex.height}"
                  f"{'x' + str(tex.depth) if tex.is_3d else ''} orig={len(original)} patched={len(patched)} "
                  f"headers_identical={same_structure}")
            for i, (a, b) in enumerate(zip(frames, frames2)):
                mae, psnr, maxd = image_diff_stats(a, b)
                exact = a.tobytes() == b.tobytes()
                print(f"  frame {i}: mae={mae:.3f} psnr={psnr:.2f}dB max_err={maxd:.0f} pixel_exact={exact}")
            print(f"  wrote {out_xpr}")
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
