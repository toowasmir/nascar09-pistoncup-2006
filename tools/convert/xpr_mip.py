#!/usr/bin/env python3
"""Xbox 360 XPR2 mipmap-aware encoder/decoder for NASCAR 09 textures.

The Phase-1 tool ``tools/nascar09/xpr.py`` only rewrote mip level 0 in the
VidMem block, leaving all trailing mip levels (mip 1..N) untouched.  On the
Xbox 360 Xenos GPU those trailing levels are stored in the texture's
``mip_address`` region using the tiled / packed-mip layout described by
Xenia's ``GetGuestTextureLayout`` (texture_util.cc).  For big car paint
sheets such as ``PAINT_COL.XPR`` (1024x1024 DXT1, 11 levels, 720,992 bytes)
the car would therefore morph back into the original NASCAR livery at
medium/far camera distances.

This module implements the complete 2D Xenos layout:

  * mip 0 at ``base_address << 12`` using the fetch-constant pitch (tile
    aligned to 32x32 blocks, so a 64x64 DXT3 texture actually occupies
    0x4000 bytes of VidMem rather than 0x1000),
  * mip 1..packed_level-1 at ``mip_address << 12``, each stored in its own
    tile-aligned image and starting on a 4 KiB boundary,
  * packed mip tail (all levels whose shorter side is <= 16 texels) packed
    into one 32x32-block tile at offsets given by Xenia's
    ``GetPackedMipOffset``,
  * 16/32-bit endian swap and DXT1/DXT3/DXT5/raw block decoding/encoding.

Public API:
    decode_xpr_mips(data: bytes) -> List[Image.Image]
    encode_xpr_with_mips(img: Image.Image, template_xpr: bytes) -> bytes
    xpr_mip_info(data_or_path) -> str/dict

CLI:
    python tools/convert/xpr_mip.py info XPR [--json]
    python tools/convert/xpr_mip.py decode XPR OUT_PREFIX
    python tools/convert/xpr_mip.py encode IN_PNG TEMPLATE_XPR OUT_XPR [--verify]
    python tools/convert/xpr_mip.py verify XPR [--against TEMPLATE_XPR]
"""
from __future__ import annotations

import argparse
import io
import json
import os
import struct
import sys
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from PIL import Image

# Make ``tools`` importable both as a package and when run as a script.
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from tools.nascar09 import xpr as base_xpr  # noqa: E402

DDS_HEADER_SIZE = 128
DDS_PIXEL_DXT = {
    base_xpr.FMT_DXT1: "DXT1",
    base_xpr.FMT_DXT2_3: "DXT3",
    base_xpr.FMT_DXT4_5: "DXT5",
}


# ---------------------------------------------------------------------------
# Small math helpers (Xenia texture_util equivalents)
# ---------------------------------------------------------------------------
def next_pow2(n: int) -> int:
    if n <= 1:
        return 1
    return 1 << (n - 1).bit_length()


def align_up(value: int, alignment: int) -> int:
    return (value + alignment - 1) // alignment * alignment


def log2_ceil(n: int) -> int:
    if n <= 1:
        return 0
    return (n - 1).bit_length()


def log2_floor(n: int) -> int:
    return n.bit_length() - 1 if n > 0 else 0


def get_packed_level(width: int, height: int) -> int:
    """Level at which the packed mip tail starts (shorter side <= 16 texels)."""
    min_size = min(width, height)
    if min_size <= 16:
        return 0
    return log2_floor(min_size) - 4


def get_packed_mip_offset(width: int, height: int, mip: int,
                          format_byte: int) -> Tuple[int, int]:
    """Block offset (x, y) inside the packed tail tile for ``mip``.

    Port of Xenia's ``GetPackedMipOffset`` (texture_util.cc) for 2D textures.
    ``width``/``height`` are the BASE level dimensions (texels), ``mip`` is
    the absolute mip level.
    """
    log2_width = log2_ceil(width)
    log2_height = log2_ceil(height)
    log2_size = min(log2_width, log2_height)
    if log2_size <= 4 + mip:
        packed_mip_base = (log2_size - 4) if log2_size > 4 else 0
        packed_mip = mip - packed_mip_base
        if packed_mip < 3:
            if log2_width > log2_height:
                # Wider than tall: laid out vertically.
                x_blocks, y_blocks = 0, 16 >> packed_mip
            else:
                # Taller than wide (or square): laid out horizontally.
                x_blocks, y_blocks = 16 >> packed_mip, 0
        else:
            if log2_width > log2_height:
                offset = (1 << (log2_width - packed_mip_base)) >> (packed_mip - 2)
                x_blocks, y_blocks = offset, 0
            else:
                offset = (1 << (log2_height - packed_mip_base)) >> (packed_mip - 2)
                x_blocks, y_blocks = 0, offset
    else:
        x_blocks = y_blocks = 0
    block_px = base_xpr.block_pixel_size(format_byte)
    return x_blocks // block_px, y_blocks // block_px


def tiled_offset_2d(x: int, y: int, pitch_blocks: int, bpb_log2: int) -> int:
    """Xenos 2D tiled byte offset of block (x, y).

    ``pitch_blocks`` is the tile-aligned row pitch in blocks (already a
    multiple of 32 for tiled textures).
    """
    width = (pitch_blocks + 31) & ~31
    macro = ((x >> 5) + (y >> 5) * (width >> 5)) << (bpb_log2 + 7)
    micro = ((x & 7) + ((y & 0xE) << 2)) << bpb_log2
    offset = macro + ((micro & ~0xF) << 1) + (micro & 0xF) + ((y & 1) << 4)
    return (((offset & ~0x1FF) << 3) + ((y & 16) << 7) + ((offset & 0x1C0) << 2) +
            (((((y & 8) >> 2) + (x >> 3)) & 3) << 6) + (offset & 0x3F))


# ---------------------------------------------------------------------------
# Layout description for one 2D texture in an XPR2 file
# ---------------------------------------------------------------------------
@dataclass
class LevelInfo:
    level: int
    width: int
    height: int
    blocks_x: int
    blocks_y: int
    pitch_blocks: int
    row_pitch_bytes: int
    slice_stride_bytes: int
    region_offset: int      # byte offset inside vidmem
    tile_x: int             # block offset in packed tail (0 when not packed)
    tile_y: int
    packed: bool
    region_size: int        # bytes reserved for this level's region


class XprMipLayout:
    """Full 2D mip layout for an ``XPRFile`` texture (limited to 1 texture)."""

    def __init__(self, xpr_file: base_xpr.XPRFile, tex_index: int = 0):
        self.xpr = xpr_file
        self.tex = xpr_file.texture(tex_index)
        if self.tex.is_3d:
            raise NotImplementedError("xpr_mip.py supports 2D textures only (TX2D)")
        self.width = self.tex.width
        self.height = self.tex.height
        self.format_byte = self.tex.format_byte
        self.block_px = base_xpr.block_pixel_size(self.format_byte)
        self.bpb = base_xpr.bytes_per_block(self.format_byte)
        self.bpb_log2 = self.bpb.bit_length() - 1
        self.tiled = self.tex.tiled
        self.pitch_div32 = self.tex.pitch
        self.base_address = self.tex.base_address
        self.fetch = self.tex.fetch
        self.mip_address = (self.fetch[5] >> 12) & 0xFFFFF
        self.mip_min_level = self.tex.mip_min_level
        self.mip_max_level = self.tex.mip_max_level
        self.packed_mips = self.tex.packed_mips
        self.data_size = len(xpr_file.vidmem)
        self.packed_level = (get_packed_level(self.width, self.height)
                             if self.packed_mips else 0xFFFFFFFF)
        if self.packed_mips and self.mip_max_level > 0 and self.packed_level == 0:
            raise NotImplementedError(
                "textures whose base level itself is in the packed mip tail "
                "(shorter side <= 16 texels) are not supported")
        self.levels: Dict[int, LevelInfo] = {}
        self._compute()

    # -- layout ------------------------------------------------------------
    def mip_dims(self, level: int) -> Tuple[int, int]:
        if level == 0:
            return self.width, self.height
        w = max(next_pow2(self.width) >> level, 1)
        h = max(next_pow2(self.height) >> level, 1)
        return w, h

    def _strip_for_texels(self, row_pitch_texels: int, slice_rows_texels: int
                          ) -> Tuple[int, int, int, int]:
        block_px = self.block_px
        pitch_blocks = align_up(
            align_up(max(row_pitch_texels, 1), block_px) // block_px, 32)
        y_blocks = align_up(
            align_up(max(slice_rows_texels, 1), block_px) // block_px, 32)
        row_pitch_bytes = pitch_blocks * self.bpb
        slice_stride = align_up(row_pitch_bytes * y_blocks, 4096)
        return pitch_blocks, y_blocks, row_pitch_bytes, slice_stride

    def _pitch_for_level(self, level: int) -> int:
        if level == 0:
            pitch_texels = self.pitch_div32 << 5
            return align_up(
                align_up(pitch_texels, self.block_px) // self.block_px, 32)
        if (self.packed_mips and level >= self.packed_level):
            level = self.packed_level
        mw, _ = self.mip_dims(level)
        return align_up(align_up(max(mw, 1), self.block_px) // self.block_px, 32)

    def _slice_stride_for_mip(self, level: int) -> int:
        mw, mh = self.mip_dims(level)
        _, _, _, stride = self._strip_for_texels(mw, mh)
        return stride

    def _compute(self) -> None:
        base_off = self.base_address << 12
        # Base level (level 0).
        pitch_texels = self.pitch_div32 << 5
        pitch_blocks0, y_blocks0, row_bytes0, stride0 = self._strip_for_texels(
            pitch_texels, self.height)
        bx0 = align_up(self.width, self.block_px) // self.block_px
        by0 = align_up(self.height, self.block_px) // self.block_px
        self.levels[0] = LevelInfo(
            level=0, width=self.width, height=self.height,
            blocks_x=bx0, blocks_y=by0,
            pitch_blocks=pitch_blocks0, row_pitch_bytes=row_bytes0,
            slice_stride_bytes=stride0, region_offset=base_off,
            tile_x=0, tile_y=0, packed=False, region_size=stride0)

        if self.mip_max_level == 0:
            return
        mip_base = self.mip_address << 12
        if mip_base == 0:
            return
        cursor = mip_base
        for level in range(1, self.mip_max_level + 1):
            mw, mh = self.mip_dims(level)
            bx = align_up(mw, self.block_px) // self.block_px
            by = align_up(mh, self.block_px) // self.block_px
            packed = bool(self.packed_mips and level >= self.packed_level)
            if packed:
                # All packed levels share the tail region starting after the
                # last individually stored mip.
                pitch_blocks = self._pitch_for_level(level)
                row_bytes = pitch_blocks * self.bpb
                stride = align_up(row_bytes * 32, 4096)  # tail tile is 32x32
                # Region offset is cursor only for the first packed level.
                if level == self.packed_level:
                    region_off = cursor
                else:
                    region_off = self.levels[self.packed_level].region_offset
                tx, ty = get_packed_mip_offset(self.width, self.height, level,
                                               self.format_byte)
                self.levels[level] = LevelInfo(
                    level=level, width=mw, height=mh,
                    blocks_x=bx, blocks_y=by,
                    pitch_blocks=pitch_blocks, row_pitch_bytes=row_bytes,
                    slice_stride_bytes=stride, region_offset=region_off,
                    tile_x=tx, tile_y=ty, packed=True, region_size=stride)
                if level == self.packed_level:
                    cursor += stride
            else:
                pitch_blocks = self._pitch_for_level(level)
                _, _, row_bytes, stride = self._strip_for_texels(mw, mh)
                self.levels[level] = LevelInfo(
                    level=level, width=mw, height=mh,
                    blocks_x=bx, blocks_y=by,
                    pitch_blocks=pitch_blocks, row_pitch_bytes=row_bytes,
                    slice_stride_bytes=stride, region_offset=cursor,
                    tile_x=0, tile_y=0, packed=False, region_size=stride)
                cursor += stride

    # -- address helpers ---------------------------------------------------
    def block_offset(self, info: LevelInfo, x: int, y: int) -> int:
        if not self.tiled:
            return (info.tile_y + y) * info.pitch_blocks * self.bpb + \
                   (info.tile_x + x) * self.bpb
        return tiled_offset_2d(info.tile_x + x, info.tile_y + y,
                               info.pitch_blocks, self.bpb_log2)

    def region_end(self, level: int) -> int:
        info = self.levels[level]
        return info.region_offset + info.region_size


# ---------------------------------------------------------------------------
# Decoding all mips
# ---------------------------------------------------------------------------
def _linearize_level(vidmem: bytes, layout: XprMipLayout, info: LevelInfo) -> bytes:
    n = info.blocks_x * info.blocks_y * layout.bpb
    out = bytearray(n)
    unit = base_xpr.endian_unit(layout.tex.endian_code)
    for y in range(info.blocks_y):
        for x in range(info.blocks_x):
            src = info.region_offset + layout.block_offset(info, x, y)
            dst = (y * info.blocks_x + x) * layout.bpb
            if src + layout.bpb > len(vidmem):
                raise ValueError(
                    f"mip {info.level} block ({x},{y}) at 0x{src:x} exceeds "
                    f"vidmem size 0x{len(vidmem):x}")
            blk = vidmem[src:src + layout.bpb]
            if unit > 1:
                blk = base_xpr.swap_bytes(blk, unit)
            out[dst:dst + layout.bpb] = blk
    return bytes(out)


def decode_level(data: bytes, level: int) -> Image.Image:
    x = base_xpr.XPRFile(data)
    layout = XprMipLayout(x)
    if level not in layout.levels:
        raise IndexError(f"texture has no mip level {level} (max {layout.mip_max_level})")
    info = layout.levels[level]
    lin = _linearize_level(x.vidmem, layout, info)
    return base_xpr.decode_blocks(lin, info.width, info.height, layout.format_byte)


def decode_xpr_mips(data: bytes) -> List[Image.Image]:
    """Decode every mip level 0..mip_max_level from an XPR2 file."""
    x = base_xpr.XPRFile(data)
    layout = XprMipLayout(x)
    images: List[Image.Image] = []
    for level in range(0, layout.mip_max_level + 1):
        info = layout.levels.get(level)
        if info is None:
            break
        lin = _linearize_level(x.vidmem, layout, info)
        images.append(base_xpr.decode_blocks(lin, info.width, info.height,
                                             layout.format_byte))
    return images


# ---------------------------------------------------------------------------
# Encoding
# ---------------------------------------------------------------------------
def encode_blocks_fast(img: Image.Image, width: int, height: int,
                       format_byte: int) -> bytes:
    """Encode an RGBA image into linear (row-major) DXT/raw blocks.

    Uses Pillow's native DDS writer for DXT1/DXT3/DXT5 (fast C encoder) and
    falls back to ``tools.nascar09.xpr.encode_blocks`` for other formats.
    """
    gf = base_xpr.gpu_format_code(format_byte)
    if img.size != (width, height):
        img = img.resize((width, height), Image.LANCZOS)
    if gf in DDS_PIXEL_DXT:
        rgba = img.convert("RGBA")
        buf = io.BytesIO()
        rgba.save(buf, format="DDS", pixel_format=DDS_PIXEL_DXT[gf])
        dds = buf.getvalue()
        if len(dds) < DDS_HEADER_SIZE or dds[:4] != b"DDS ":
            raise ValueError("Pillow failed to produce a DDS payload")
        blocks = dds[DDS_HEADER_SIZE:]
        bx = max(1, (width + 3) // 4)
        by = max(1, (height + 3) // 4)
        bpb = 8 if gf == base_xpr.FMT_DXT1 else 16
        expected = bx * by * bpb
        if len(blocks) < expected:
            raise ValueError(
                f"DDS encoder returned {len(blocks)} bytes, expected {expected} "
                f"for {width}x{height} format 0x{format_byte:02x}")
        return blocks[:expected]
    return base_xpr.encode_blocks(img, width, height, format_byte)


def _store_level(vidmem: bytearray, layout: XprMipLayout, info: LevelInfo,
                 linear: bytes) -> None:
    unit = base_xpr.endian_unit(layout.tex.endian_code)
    for y in range(info.blocks_y):
        for x in range(info.blocks_x):
            src = (y * info.blocks_x + x) * layout.bpb
            dst = info.region_offset + layout.block_offset(info, x, y)
            if dst + layout.bpb > len(vidmem):
                raise ValueError(
                    f"encoding mip {info.level} block ({x},{y}) at 0x{dst:x} "
                    f"exceeds template vidmem 0x{len(vidmem):x}")
            blk = linear[src:src + layout.bpb]
            if unit > 1:
                blk = base_xpr.swap_bytes(blk, unit)
            vidmem[dst:dst + layout.bpb] = blk


def encode_xpr_with_mips(img: Image.Image, template_xpr: bytes,
                         resample: int = Image.LANCZOS) -> bytes:
    """Encode ``img`` into ``template_xpr`` regenerating ALL mip levels.

    Preserves the exact template SysMem block / D3DTexture header / file size.
    Every mip level (including the packed tail) is overwritten so no pixels
    of the original NASCAR texture remain at any LOD.
    """
    x = base_xpr.XPRFile(template_xpr)
    layout = XprMipLayout(x)
    vidmem = bytearray(x.vidmem)

    # Zero the complete texture storage (base + all mip regions) first.
    regions: List[Tuple[int, int]] = []
    infos = list(layout.levels.values())
    for info in infos:
        regions.append((info.region_offset, info.region_offset + info.region_size))
    # Merge overlapping regions (packed levels share the same tail region).
    regions.sort()
    merged: List[Tuple[int, int]] = []
    for start, end in regions:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    for start, end in merged:
        if end > len(vidmem):
            raise ValueError(
                f"template vidmem too small: need 0x{end:x}, have 0x{len(vidmem):x}")
        vidmem[start:end] = b"\0" * (end - start)

    cur = img.convert("RGBA")
    if cur.size != (layout.width, layout.height):
        cur = cur.resize((layout.width, layout.height), resample)

    for level in range(0, layout.mip_max_level + 1):
        info = layout.levels.get(level)
        if info is None:
            break
        if level > 0:
            cur = cur.resize((info.width, info.height), resample)
        linear = encode_blocks_fast(cur, info.width, info.height,
                                    layout.format_byte)
        _store_level(vidmem, layout, info, linear)

    out = x.rebuild(bytes(vidmem))
    if len(out) != len(template_xpr):
        raise AssertionError(
            f"encoded XPR size changed: {len(out)} != {len(template_xpr)}")
    return out


# ---------------------------------------------------------------------------
# DDS helper (standard DXT5 DRIVERPHOTO portraits)
# ---------------------------------------------------------------------------
def encode_dxt5_dds_from_template(img: Image.Image, template_dds: bytes) -> bytes:
    """Encode a 256x256 (or template-sized) RGBA image as standard DXT5 DDS.

    Copies the 128-byte DDS header from ``template_dds`` (e.g.
    ``99_DRIVERPHOTO.DDS``) and replaces the block payload, preserving the
    exact template file layout (65,664 bytes for 256x256 DXT5).
    """
    if len(template_dds) < DDS_HEADER_SIZE or template_dds[:4] != b"DDS ":
        raise ValueError("template is not a DDS file")
    height = struct.unpack_from("<I", template_dds, 12)[0]
    width = struct.unpack_from("<I", template_dds, 16)[0]
    blocks = encode_blocks_fast(img, width, height,
                                base_xpr.FMT_DXT4_5 | (1 << 6))
    out = template_dds[:DDS_HEADER_SIZE] + blocks
    if len(out) != len(template_dds):
        raise ValueError(
            f"DDS size mismatch: produced {len(out)} bytes, template has "
            f"{len(template_dds)}")
    return out


# ---------------------------------------------------------------------------
# Info / verification helpers
# ---------------------------------------------------------------------------
def xpr_mip_info(data_or_path) -> dict:
    if isinstance(data_or_path, (str, os.PathLike)):
        with open(data_or_path, "rb") as fh:
            data = fh.read()
    else:
        data = data_or_path
    x = base_xpr.XPRFile(data)
    layout = XprMipLayout(x)
    levels = []
    for level in range(0, layout.mip_max_level + 1):
        info = layout.levels.get(level)
        if info is None:
            break
        levels.append({
            "level": level,
            "width": info.width,
            "height": info.height,
            "blocks_x": info.blocks_x,
            "blocks_y": info.blocks_y,
            "pitch_blocks": info.pitch_blocks,
            "region_offset": info.region_offset,
            "region_size": info.region_size,
            "packed": info.packed,
            "tile_x": info.tile_x,
            "tile_y": info.tile_y,
        })
    tex = layout.tex
    return {
        "file_size": len(data),
        "header_size": x.header_size,
        "vidmem_size": len(x.vidmem),
        "format": tex.format_name,
        "format_byte": tex.format_byte,
        "endian": tex.endian_code,
        "tiled": tex.tiled,
        "width": tex.width,
        "height": tex.height,
        "base_address": tex.base_address,
        "mip_address": layout.mip_address,
        "mip_min_level": tex.mip_min_level,
        "mip_max_level": tex.mip_max_level,
        "packed_mips": tex.packed_mips,
        "packed_level": layout.packed_level if layout.packed_mips else None,
        "levels": levels,
    }


def format_mip_info(info: dict) -> str:
    lines = [
        f"XPR2 {info['format']} (0x{info['format_byte']:02x}) "
        f"{info['width']}x{info['height']} file={info['file_size']} "
        f"vidmem=0x{info['vidmem_size']:x} endian={info['endian']} "
        f"tiled={int(info['tiled'])} packed_mips={int(info['packed_mips'])} "
        f"packed_level={info['packed_level']}",
        f"  base_address=0x{info['base_address']:x} "
        f"(0x{info['base_address'] << 12:x}) "
        f"mip_address=0x{info['mip_address']:x} "
        f"(0x{info['mip_address'] << 12:x})",
    ]
    for lv in info["levels"]:
        pack = ""
        if lv["packed"]:
            pack = f" packed(tile=({lv['tile_x']},{lv['tile_y']}))"
        lines.append(
            f"  mip {lv['level']:2d}: {lv['width']:4d}x{lv['height']:<4d} "
            f"blocks={lv['blocks_x']:3d}x{lv['blocks_y']:<3d} "
            f"pitch={lv['pitch_blocks']:3d} off=0x{lv['region_offset']:x} "
            f"region=0x{lv['region_size']:x}{pack}")
    return "\n".join(lines)


def image_mae(a: Image.Image, b: Image.Image) -> float:
    a = a.convert("RGBA")
    b = b.convert("RGBA")
    if a.size != b.size:
        b = b.resize(a.size, Image.LANCZOS)
    pa, pb = a.tobytes(), b.tobytes()
    total = sum(abs(pa[i] - pb[i]) for i in range(len(pa)))
    return total / max(1, len(pa))


def verify_xpr_mips(data: bytes, verbose: bool = False) -> Tuple[bool, List[dict]]:
    """Decode all mips and check the chain is coherent (each mip approximates
    the previous one after Lanczos downsampling). Returns (ok, stats)."""
    mips = decode_xpr_mips(data)
    stats = []
    ok = True
    prev = None
    for level, im in enumerate(mips):
        entry = {"level": level, "size": list(im.size)}
        if prev is not None:
            ref = prev.resize(im.size, Image.LANCZOS)
            mae = image_mae(im, ref)
            entry["downsample_mae"] = round(mae, 3)
            # A wrong/unwritten mip (original NASCAR pixels) gives a huge MAE.
            if mae > 25.0:
                ok = False
                entry["suspicious"] = True
            prev = im
        else:
            prev = im
        if verbose:
            print(f"  mip {level}: {im.size} " +
                  (f"mae_vs_downsample={entry.get('downsample_mae')}" if prev is not None else ""))
        stats.append(entry)
    return ok, stats


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Xbox 360 XPR2 mipmap-aware tool")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_info = sub.add_parser("info", help="print XPR2 layout incl. all mips")
    p_info.add_argument("xpr")
    p_info.add_argument("--json", action="store_true")

    p_dec = sub.add_parser("decode", help="decode ALL mips to PNGs")
    p_dec.add_argument("xpr")
    p_dec.add_argument("out_prefix")
    p_dec.add_argument("--mips", default=None, help="comma list e.g. 0,1,2,3")

    p_enc = sub.add_parser("encode", help="encode PNG into template regenerating all mips")
    p_enc.add_argument("image")
    p_enc.add_argument("template")
    p_enc.add_argument("out")
    p_enc.add_argument("--verify", action="store_true")

    p_ver = sub.add_parser("verify", help="decode every mip and check coherence")
    p_ver.add_argument("xpr")
    p_ver.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)

    try:
        if args.cmd == "info":
            info = xpr_mip_info(args.xpr)
            if args.json:
                print(json.dumps(info, indent=2))
            else:
                print(format_mip_info(info))
        elif args.cmd == "decode":
            with open(args.xpr, "rb") as fh:
                data = fh.read()
            mips = decode_xpr_mips(data)
            wanted = None
            if args.mips:
                wanted = {int(x) for x in args.mips.split(",")}
            os.makedirs(os.path.dirname(os.path.abspath(args.out_prefix)) or ".", exist_ok=True)
            written = []
            for level, im in enumerate(mips):
                if wanted is not None and level not in wanted:
                    continue
                p = f"{args.out_prefix}_mip{level}.png"
                im.save(p)
                written.append(p)
            print(f"{args.xpr}: decoded {len(mips)} mips -> {', '.join(written)}")
        elif args.cmd == "encode":
            with open(args.template, "rb") as fh:
                template = fh.read()
            img = Image.open(args.image).convert("RGBA")
            out = encode_xpr_with_mips(img, template)
            with open(args.out, "wb") as fh:
                fh.write(out)
            print(f"wrote {args.out} ({len(out)} bytes, template-exact)")
            if args.verify:
                ok, stats = verify_xpr_mips(out, verbose=True)
                print(f"verify_all_mips_ok={ok}")
                if not ok:
                    return 1
        elif args.cmd == "verify":
            with open(args.xpr, "rb") as fh:
                data = fh.read()
            ok, stats = verify_xpr_mips(data, verbose=not args.json)
            if args.json:
                print(json.dumps({"ok": ok, "stats": stats}, indent=2))
            else:
                print(f"all_mips_ok={ok}")
            return 0 if ok else 1
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
