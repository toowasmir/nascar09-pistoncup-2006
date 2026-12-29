#!/usr/bin/env python3
"""Add a real Piston Cup 2006 hanging banner + dedicated garage camera to
NASCAR 09's 3D garage.

What this tool does
-------------------
1. Repurposes the existing decorative vertical banner mesh ``Banner_EA``
   (``Waving_flag|Banner_EA|Banner_EAShape``, mesh 204 in ``GARAGE.RSF``),
   which hangs on the same garage wall as the three series banners
   (Sprint / Nationwide / Craftsman) right next to the Sprint flag, into a
   wide horizontal hanging banner matching the exact size, position and
   orientation of the three series flags.  Its vertices/UVs are rewritten
   in place inside ``GARAGE.RSF`` (no chunk resizing, no topology changes).
2. Generates a crisp 512x1024 DXT3 **Piston Cup Racing Series 2006** banner
   (using the exact ``FLAG_NEXTEL_TRAN.XPR`` template format / mip chain so
   the shader, alpha, lighting and mip layout match the shipped series flags
   byte-for-byte) and replaces ``EA_FLAG_TRAN.XPR`` inside ``garage.AST``.
3. Repurposes the existing unused duplicate camera slot **Camera Index 7**
   (``seriescraftsman2``, an exact duplicate of camera 6 that no shipped SRS
   references) in ``fegarage.feb``.  The new ``seriespistoncup`` camera is
   cloned from Camera 4 (Sprint) and shifted along the wall by exactly the
   banner centre delta, so framing (distance, height, FOV, quaternion) is
   identical to Cameras 4/5/6.
4. Repacks ``garage.AST`` with the modified ``GARAGE.RSF`` and new banner
   ``.XPR``, preserving all other entries verbatim.

Public API
----------
    PISTONCUP_CAMERA_INDEX = 7

    new_cam_idx, patched_feb, patched_garage_ast = build_pistoncup_garage_banner(
        fegarage_feb_bytes, garage_ast_bytes)

``build_pistoncup_series.py`` therefore only needs::

    cam_idx, feb_bytes, gar_bytes = build_pistoncup_garage_banner(
        boot.read_entry(fegarage_entry), boot.read_entry(garage_ast_entry))

and to replace ``fegarage.feb`` + ``garage.AST`` in ``qkl_boot.ast`` and set
``Series Screen Camera Index = {cam_idx}`` in ``PISTONCUP.SRS``.

CLI
---
    python tools/convert/garage_banner.py inspect \\
        --extracted-dir "D:\\Games\\NASCAR09-NOBK-Online\\Game_Extracted_Vanilla" \\
        [--out-dir work/garage_banner_test/inspect]

    python tools/convert/garage_banner.py build \\
        --extracted-dir "D:\\Games\\NASCAR09-NOBK-Online\\Game_Extracted_Vanilla" \\
        --out-dir work/garage_banner_test/out
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import struct
import sys
import tempfile
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from tools.convert import car_to_n09, xpr_mip  # noqa: E402
from tools.convert.build_add_driver import repack_archive_with_additions  # noqa: E402
from tools.nascar09 import bgfa, rsf  # noqa: E402

DEFAULT_EXTRACTED_DIR = r"D:\Games\NASCAR09-NOBK-Online\Game_Extracted_Vanilla"

PISTONCUP_CAMERA_INDEX = 7
PISTONCUP_CAMERA_NAME = "seriespistoncup"
BASE_SERIES_CAMERA_INDEX = 4          # seriessprint (35 deg FOV, wall-facing)
TARGET_BANNER_TEXTURE = "EA_FLAG_TRAN.XPR"
TEMPLATE_FLAG_TEXTURE = "FLAG_NEXTEL_TRAN.XPR"  # 512x1024 DXT3, 11 mips
TARGET_MESH_NAME = "Waving_flag|Banner_EA|Banner_EAShape"
REFERENCE_MESH_NAME = "Waving_flag|Banner_Sprint|Banner|BannerShape"
GARAGE_RSF_NAME = "GARAGE.RSF"

# Banner palette (matches build_pistoncup_series.py)
NAVY = (14, 28, 56)
BLUE = (30, 92, 168)
GOLD = (255, 210, 40)
GOLD_LIGHT = (255, 242, 178)
GOLD_DARK = (150, 94, 10)
RED = (204, 30, 36)
WHITE = (246, 247, 250)
INK = (17, 19, 25)


class GarageBannerError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# FEB camera container (fegarage.feb)
# ---------------------------------------------------------------------------
FEB_CAMERA_STRIDE = 0x68
FEB_NAME_LEN = 0x40


@dataclass
class FebCamera:
    index: int
    name: str
    pos: Tuple[float, float, float]      # FEB coords (world = -FEB)
    zero: float
    quat: Tuple[float, float, float, float]
    fov: float
    trailer: int
    offset: int


def parse_feb_cameras(data: bytes) -> List[FebCamera]:
    if len(data) < 0x24 or data[:4] != b"\x00\x00\x01\x03":
        raise GarageBannerError("not a fegarage.feb (bad magic)")
    count = struct.unpack_from(">I", data, 4)[0]
    table_off = struct.unpack_from(">I", data, 8)[0]
    if table_off != 0x24 or table_off + count * FEB_CAMERA_STRIDE > len(data):
        raise GarageBannerError("invalid fegarage.feb camera table")
    cams: List[FebCamera] = []
    for i in range(count):
        off = table_off + i * FEB_CAMERA_STRIDE
        name = data[off:off + FEB_NAME_LEN].split(b"\x00", 1)[0].decode("latin-1")
        vals = struct.unpack_from(">9f", data, off + FEB_NAME_LEN)
        trailer = struct.unpack_from(">I", data, off + FEB_NAME_LEN + 36)[0]
        cams.append(FebCamera(
            index=i, name=name,
            pos=(vals[0], vals[1], vals[2]),
            zero=vals[3],
            quat=(vals[4], vals[5], vals[6], vals[7]),
            fov=vals[8],
            trailer=trailer, offset=off,
        ))
    return cams


def _quat_rotate(q: Tuple[float, float, float, float],
                 v: Tuple[float, float, float],
                 conjugate: bool = False) -> Tuple[float, float, float]:
    x, y, z, w = q
    if conjugate:
        x, y, z = -x, -y, -z
    vx, vy, vz = v
    tx = 2.0 * (y * vz - z * vy)
    ty = 2.0 * (z * vx - x * vz)
    tz = 2.0 * (x * vy - y * vx)
    return (vx + w * tx + (y * tz - z * ty),
            vy + w * ty + (z * tx - x * tz),
            vz + w * tz + (x * ty - y * tx))


def feb_camera_to_world(cam: FebCamera) -> Tuple[Tuple[float, float, float],
                                                  Tuple[float, float, float]]:
    """Return (world_position, world_forward) for an FEB camera record.

    The garage FEB space is the 180-degree inversion of the RSF garage world:
    ``world = (-feb.x, -feb.y, -feb.z)`` and the camera forward vector is
    ``-rotate(conjugate(quat), (0, 0, 1))``.  Verified against Cameras 4/5/6
    which all aim at the corresponding Sprint/Nationwide/Craftsman hanging
    flags in ``GARAGE.RSF``.
    """
    pos = (-cam.pos[0], -cam.pos[1], -cam.pos[2])
    rx, ry, rz = _quat_rotate(cam.quat, (0.0, 0.0, 1.0), conjugate=True)
    fwd = (-rx, -ry, -rz)
    return pos, fwd


def patch_fegarage_camera(feb_bytes: bytes, camera_index: int = PISTONCUP_CAMERA_INDEX,
                          name: str = PISTONCUP_CAMERA_NAME,
                          base_camera_index: int = BASE_SERIES_CAMERA_INDEX,
                          world_z_shift: float = 0.0) -> bytes:
    """Rewrite an existing camera record by cloning ``base_camera_index``.

    Camera 7 is an unused duplicate of Camera 6 (``seriescraftsman2``) in the
    vanilla file, so no header/count/offset changes are needed (100% layout
    preserving).  ``world_z_shift`` translates the cloned camera along the
    garage wall (+Z) to frame a banner shifted by the same amount.
    """
    data = bytearray(feb_bytes)
    cams = parse_feb_cameras(feb_bytes)
    if camera_index >= len(cams):
        raise GarageBannerError(f"camera index {camera_index} out of range")
    if base_camera_index >= len(cams):
        raise GarageBannerError(f"base camera index {base_camera_index} out of range")
    base = cams[base_camera_index]
    target = cams[camera_index]
    # Copy the complete 104-byte record from the base camera, then rename and
    # shift world +Z (FEB Z is negated relative to garage world Z).
    rec = bytearray(feb_bytes[base.offset:base.offset + FEB_CAMERA_STRIDE])
    enc = name.encode("latin-1")
    if len(enc) >= FEB_NAME_LEN:
        raise GarageBannerError("camera name too long")
    rec[0:FEB_NAME_LEN] = enc + b"\x00" * (FEB_NAME_LEN - len(enc))
    new_feb_z = base.pos[2] - float(world_z_shift)
    struct.pack_into(">f", rec, FEB_NAME_LEN + 8, new_feb_z)
    data[target.offset:target.offset + FEB_CAMERA_STRIDE] = rec
    # Sanity round-trip.
    patched = bytes(data)
    new_cams = parse_feb_cameras(patched)
    if len(new_cams) != len(cams):
        raise GarageBannerError("camera count changed")
    for i, (a, b) in enumerate(zip(cams, new_cams)):
        if i == camera_index:
            continue
        if (a.name, a.pos, a.quat, a.fov) != (b.name, b.pos, b.quat, b.fov):
            raise GarageBannerError(f"unintended modification of camera {i}")
    return patched


# ---------------------------------------------------------------------------
# Minimal GEOM / RSF helpers for GARAGE.RSF
# ---------------------------------------------------------------------------
def _split_rsf_chunks(data: bytes) -> Tuple[Dict[str, Tuple[int, int, int, bytes]], int]:
    if data[:4] != rsf.MAGIC:
        raise GarageBannerError("GARAGE.RSF has bad magic")
    p = 16
    chunks: Dict[str, Tuple[int, int, int, bytes]] = {}
    while p + 16 <= len(data):
        tag = data[p:p + 4][::-1].decode("latin-1")
        a, size, doff = struct.unpack_from("<III", data, p + 4)
        if size < 16 or p + size > len(data):
            raise GarageBannerError(f"invalid RSF chunk {tag!r} at 0x{p:x}")
        chunks[tag] = (p, size, doff, data[p + doff:p + size])
        p += size
    if p != len(data):
        raise GarageBannerError("trailing bytes in RSF")
    return chunks, p


def _geom_stream_offsets(payload: bytes) -> List[Tuple[int, int, int, int]]:
    """Return (data_start_in_payload, count, stride, vfmt_index) per stream."""
    q = 0
    nv = struct.unpack_from("<I", payload, q)[0]; q += 4
    for _ in range(nv):
        if payload[q:q + 4] != b"TMFV":
            raise GarageBannerError("VFMT tag mismatch")
        ln = struct.unpack_from("<I", payload, q + 4)[0]
        q += 8 + ln
        if q < len(payload) and payload[q] == 0:
            q += 1
    ns = struct.unpack_from("<I", payload, q)[0]; q += 4
    out = []
    for i in range(ns):
        if payload[q:q + 4] != b"MRTS":
            raise GarageBannerError(f"STRM tag mismatch at stream {i}")
        _pad = payload[q + 4]
        _a1, cnt, stride, vfi = struct.unpack_from("<IIII", payload, q + 5)
        ds = q + 21
        if ds + cnt * stride > len(payload):
            raise GarageBannerError(f"stream {i} data past GEOM end")
        out.append((ds, cnt, stride, vfi))
        q = ds + cnt * stride
    return out


def _pack_normal_3s10n(n: Tuple[float, float, float]) -> int:
    mag = math.sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]) or 1.0
    vals = []
    for c in n:
        v = int(round((c / mag) * 512.0))
        v = max(-511, min(511, v)) & 0x3FF
        vals.append(v)
    return vals[0] | (vals[1] << 10) | (vals[2] << 20)


def _vfmt_token_map(vf: rsf.VFormat) -> Dict[str, Tuple[int, str]]:
    return {tok["name"][:1].lower(): (tok["offset"], tok["type"])
            for tok in vf.tokens if tok["name"]}


def _decode_garage_verts(geom: rsf.Geom, mesh_index: int) -> Tuple[List[dict], rsf.Mesh, rsf.VFormat, rsf.Stream]:
    mesh = geom.meshes[mesh_index]
    st = geom.streams[mesh.stream_index]
    vf = geom.vfmts[mesh.vfmt_index]
    toks = _vfmt_token_map(vf)
    poff, ptyp = toks["p"]
    noff, ntyp = toks["n"]
    toff, ttyp = toks["t"]
    if ptyp != "3f32" or ntyp != "3s10n" or ttyp != "4f16":
        raise GarageBannerError(f"unexpected banner vertex format: {vf.string}")
    verts = []
    for k in range(st.count):
        base = k * st.stride
        pos = struct.unpack_from("<3f", st.data, base + poff)
        nrm = rsf.read_packed_normal(struct.unpack_from("<I", st.data, base + noff)[0])
        uv4 = struct.unpack_from("<4e", st.data, base + toff)
        verts.append({
            "pos": pos,
            "normal": nrm,
            "uv": (uv4[0], uv4[1]),
            "uv2": (uv4[2], uv4[3]),
            "t_offset": toff,
            "n_offset": noff,
            "p_offset": poff,
        })
    return verts, mesh, vf, st


def _bbox_of_verts(verts: Sequence[dict]) -> Tuple[Tuple[float, float, float],
                                                   Tuple[float, float, float]]:
    mn = [min(v["pos"][k] for v in verts) for k in range(3)]
    mx = [max(v["pos"][k] for v in verts) for k in range(3)]
    return (mn[0], mn[1], mn[2]), (mx[0], mx[1], mx[2])


def _uv_bounds(verts: Sequence[dict]) -> Tuple[float, float, float, float]:
    us = [v["uv"][0] for v in verts]
    vs = [v["uv"][1] for v in verts]
    return min(us), max(us), min(vs), max(vs)


def _moeg_material_index_offset(payload: bytes, mesh_index: int) -> int:
    """Return the byte offset (inside the GEOM payload) of the MOEG material
    index field for ``mesh_index``."""
    starts = [m.start() for m in re.finditer(b"MOEG", payload)]
    if mesh_index >= len(starts):
        raise GarageBannerError(f"MOEG record {mesh_index} not found")
    st = starts[mesh_index]
    en = starts[mesh_index + 1] if mesh_index + 1 < len(starts) else len(payload)
    rec = payload[st:en]
    for off in range(len(rec) - 12, max(11, len(rec) - 40), -4):
        w0, w1, w2 = struct.unpack_from("<III", rec, off)
        if w0 == 1 and w1 in (mesh_index, mesh_index + 1) and w2 < 4096:
            return st + off + 8
    raise GarageBannerError(f"MOEG trailer not found for mesh {mesh_index}")


def reshape_ea_banner_rsf(rsf_bytes: bytes,
                          target_name: str = TARGET_MESH_NAME,
                          reference_name: str = REFERENCE_MESH_NAME) -> Tuple[bytes, dict]:
    """Reshape the unused-for-series ``Banner_EA`` mesh into a wide hanging
    banner occupying the exact bounding box (same width/height/height level)
    of the Sprint series banner, translated along the wall to the EA flag's
    original Z centre, and remap its UVs onto the top 0.476 band of the flag
    atlas (same UV band the shipped series banners use)."""
    chunks, _ = _split_rsf_chunks(rsf_bytes)
    if "GEOM" not in chunks:
        raise GarageBannerError("GARAGE.RSF missing GEOM chunk")
    geom_off, geom_size, geom_doff, geom_payload = chunks["GEOM"]
    g = rsf.Geom(geom_payload)
    names = [mo.name for mo in g.moeg]
    try:
        ti = names.index(target_name)
        ri = names.index(reference_name)
    except ValueError as exc:
        raise GarageBannerError(str(exc)) from None
    tverts, tmesh, tvf, tstream = _decode_garage_verts(g, ti)
    rverts, rmesh, _, _ = _decode_garage_verts(g, ri)
    omin, omax = _bbox_of_verts(tverts)
    rmin, rmax = _bbox_of_verts(rverts)
    old_uv = _uv_bounds(tverts)
    ref_uv = _uv_bounds(rverts)
    # z shift that moves the reference (Sprint) banner bbox to the target
    # banner's original Z centre, keeping identical width and height.
    ref_cz = (rmin[2] + rmax[2]) * 0.5
    old_cz = (omin[2] + omax[2]) * 0.5
    shift_z = old_cz - ref_cz
    tmin = (rmin[0], rmin[1], rmin[2] + shift_z)
    tmax = (rmax[0], rmax[1], rmax[2] + shift_z)
    # Linear bbox remap (preserves the curved/pennant silhouette & wave grid)
    def remap_pos(p):
        out = []
        for k in range(3):
            span = omax[k] - omin[k]
            f = (p[k] - omin[k]) / span if span else 0.0
            out.append(tmin[k] + f * (tmax[k] - tmin[k]))
        return tuple(out)

    new_pos = [remap_pos(v["pos"]) for v in tverts]
    # UV remap: u/v mapped to the reference series banner's UV range
    def remap_uv(uv):
        ou0, ou1, ov0, ov1 = old_uv
        ru0, ru1, rv0, rv1 = ref_uv
        fu = (uv[0] - ou0) / (ou1 - ou0) if ou1 != ou0 else 0.0
        fv = (uv[1] - ov0) / (ov1 - ov0) if ov1 != ov0 else 0.0
        return (ru0 + fu * (ru1 - ru0), rv0 + fv * (rv1 - rv0))

    new_uv = [remap_uv(v["uv"]) for v in tverts]
    # Recompute smooth normals from the reshaped geometry (wave slopes change
    # under non-uniform scaling), aligned with the original outward normal.
    indices = g.mesh_indices(tmesh)
    acc = [[0.0, 0.0, 0.0] for _ in tverts]
    for k in range(0, len(indices) - 2, 3):
        a, b, c = indices[k], indices[k + 1], indices[k + 2]
        pa, pb, pc = new_pos[a], new_pos[b], new_pos[c]
        e1 = (pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2])
        e2 = (pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2])
        nx = e1[1] * e2[2] - e1[2] * e2[1]
        ny = e1[2] * e2[0] - e1[0] * e2[2]
        nz = e1[0] * e2[1] - e1[1] * e2[0]
        for idx in (a, b, c):
            acc[idx][0] += nx; acc[idx][1] += ny; acc[idx][2] += nz
    avg_old = [sum(v["normal"][k] for v in tverts) for k in range(3)]
    avg_new = [sum(a[k] for a in acc) for k in range(3)]
    flip = (sum(avg_old[k] * avg_new[k] for k in range(3)) < 0)
    new_normals = []
    for k, v in enumerate(tverts):
        n = acc[k]
        mag = math.sqrt(n[0] ** 2 + n[1] ** 2 + n[2] ** 2)
        if mag < 1e-9:
            n = list(v["normal"])
        else:
            n = [n[0] / mag, n[1] / mag, n[2] / mag]
        if flip:
            n = [-n[0], -n[1], -n[2]]
        new_normals.append((n[0], n[1], n[2]))

    # Locate stream data offsets in GEOM payload.
    stream_offsets = _geom_stream_offsets(geom_payload)
    ds, cnt, stride, vfi = stream_offsets[tmesh.stream_index]
    if cnt != tstream.count or stride != tstream.stride:
        raise GarageBannerError("GEOM stream layout mismatch")
    geom_data_abs = geom_off + geom_doff + ds
    patched = bytearray(rsf_bytes)
    for k, v in enumerate(tverts):
        base = geom_data_abs + k * stride
        struct.pack_into("<3f", patched, base + v["p_offset"], *new_pos[k])
        struct.pack_into("<I", patched, base + v["n_offset"],
                         _pack_normal_3s10n(new_normals[k]))
        struct.pack_into("<4e", patched, base + v["t_offset"],
                         new_uv[k][0], new_uv[k][1], v["uv2"][0], v["uv2"][1])
    # Mesh 205 ("Banner_EA1") holds three interleaved far-wall copies of the
    # same vertical EA flag geometry and shares material 139.  Redirect those
    # three far decorative flags to the existing vertical flag material 138
    # (flag_NASCAR_B) so the wide Piston Cup artwork is never stretched onto a
    # vertical banner; the modified wide banner (mesh 204) remains the sole
    # user of material 139 / EA_FLAG_TRAN.
    far_name = "Waving_flag|Banner_EA1|Banner_EA1Shape"
    far_patched = None
    if far_name in names and names.count(target_name) == 1:
        fi = names.index(far_name)
        far_mat = g.moeg[fi].material_index
        if far_mat == 139:
            mat_off = _moeg_material_index_offset(geom_payload, fi)
            struct.pack_into("<I", patched, geom_off + geom_doff + mat_off, 138)
            far_patched = {"mesh_index": fi, "old_material": 139, "new_material": 138}
    if len(patched) != len(rsf_bytes):
        raise GarageBannerError("RSF size changed")
    out = bytes(patched)
    # Verify round-trip parse/bbox
    ch2, _ = _split_rsf_chunks(out)
    g2 = rsf.Geom(ch2["GEOM"][3])
    v2, _, _, _ = _decode_garage_verts(g2, ti)
    nmin, nmax = _bbox_of_verts(v2)
    nuv = _uv_bounds(v2)
    for got, want in zip(nmin + nmax, tmin + tmax):
        if abs(got - want) > 1e-4:
            raise GarageBannerError(f"reshape verification failed: {nmin+nmax} vs {tmin+tmax}")
    info = {
        "target_mesh": target_name,
        "target_mesh_index": ti,
        "reference_mesh": reference_name,
        "reference_mesh_index": ri,
        "old_bbox": {"min": list(omin), "max": list(omax)},
        "new_bbox": {"min": list(tmin), "max": list(tmax)},
        "old_uv": list(old_uv),
        "new_uv": list(ref_uv),
        "world_z_shift": shift_z,
        "banner_center": {
            "x": (tmin[0] + tmax[0]) * 0.5,
            "y": (tmin[1] + tmax[1]) * 0.5,
            "z": (tmin[2] + tmax[2]) * 0.5,
        },
        "size": [tmax[k] - tmin[k] for k in range(3)],
        "far_duplicate_remap": far_patched,
    }
    return out, info


# ---------------------------------------------------------------------------
# Piston Cup banner artwork (512x1024 DXT3 flag atlas, top 0.476 band visible)
# ---------------------------------------------------------------------------
_FONT_FILES = ("ariblk.ttf", "impact.ttf", "arialbd.ttf", "arialbi.ttf")


def _load_banner_font(size: int, italic: bool = False) -> ImageFont.FreeTypeFont:
    names = ("arialbi.ttf",) + _FONT_FILES if italic else _FONT_FILES
    font_dir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for fn in names:
        p = os.path.join(font_dir, fn)
        if os.path.isfile(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return car_to_n09._load_font(size)


def _fit_font(draw: ImageDraw.ImageDraw, text: str, max_w: int, max_h: int,
              start_size: int, italic: bool = False, stroke_width: int = 0,
              min_size: int = 8):
    size = max(min_size, int(start_size))
    while size > min_size:
        font = _load_banner_font(size, italic=italic)
        box = draw.textbbox((0, 0), text, font=font, anchor="mm",
                            stroke_width=stroke_width)
        if (box[2] - box[0]) <= max_w and (box[3] - box[1]) <= max_h:
            return font, box
        size = max(min_size, int(size * 0.90))
    font = _load_banner_font(min_size, italic=italic)
    return font, draw.textbbox((0, 0), text, font=font, anchor="mm",
                               stroke_width=stroke_width)


def _draw_gradient_text(canvas: Image.Image, center: Tuple[int, int], text: str,
                        font, fill_top, fill_bottom, stroke_color,
                        stroke_width: int, shadow_alpha: int = 150) -> None:
    W, H = canvas.size
    cx, cy = center
    # shadow / outline layer
    mask_outline = Image.new("L", (W, H), 0)
    mo = ImageDraw.Draw(mask_outline)
    mo.text(center, text, font=font, fill=255, anchor="mm",
            stroke_width=stroke_width, stroke_fill=255)
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh_alpha = mask_outline.point(lambda p: int(p * shadow_alpha / 255))
    shadow.putalpha(sh_alpha)
    shadow = shadow.filter(ImageFilter.GaussianBlur(max(2, stroke_width // 2)))
    canvas.alpha_composite(shadow, (6, 8))
    # outline layer
    outline = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(outline)
    od.text(center, text, font=font, fill=stroke_color + (255,), anchor="mm",
            stroke_width=stroke_width, stroke_fill=stroke_color + (255,))
    canvas.alpha_composite(outline)
    # gradient fill layer
    mask_fill = Image.new("L", (W, H), 0)
    mf = ImageDraw.Draw(mask_fill)
    mf.text(center, text, font=font, fill=255, anchor="mm")
    bbox = mask_fill.getbbox()
    if bbox is None:
        return
    grad = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    y0, y1 = bbox[1], bbox[3]
    if y1 <= y0:
        y1 = y0 + 1
    gp = grad.load()
    for y in range(max(0, y0), min(H, y1 + 1)):
        t = (y - y0) / max(1, y1 - y0)
        col = tuple(int(round(fill_top[k] + (fill_bottom[k] - fill_top[k]) * t)) for k in range(3))
        for x in range(bbox[0], bbox[2] + 1):
            gp[x, y] = col + (255,)
    grad.putalpha(mask_fill)
    canvas.alpha_composite(grad)


def _draw_checker(draw: ImageDraw.ImageDraw, x0: int, y0: int, w: int, h: int,
                  cols: int, rows: int, light=(248, 248, 250), dark=(18, 19, 24)) -> None:
    dx = w / cols
    dy = h / rows
    for r in range(rows):
        for c in range(cols):
            col = light if (r + c) % 2 == 0 else dark
            draw.rectangle((x0 + c * dx, y0 + r * dy,
                            x0 + (c + 1) * dx, y0 + (r + 1) * dy), fill=col)


def _make_cloth_background(W: int, H: int, visible_h: int) -> Image.Image:
    """Silver racing-cloth backdrop with soft folds, matching the shipped
    series banner style (FLAG_NEXTEL_TRAN / FLAG_NNS_TRAN / FLAG_TRUCK_TRAN)."""
    img = Image.new("RGBA", (W, H), (168, 172, 178, 255))
    d = ImageDraw.Draw(img)
    # base gradient
    for y in range(H):
        t = min(1.0, y / max(1, visible_h))
        # light silver near top-centre, deeper grey toward bottom
        base = (228 - int(52 * t), 230 - int(50 * t), 234 - int(46 * t))
        d.line([(0, y), (W, y)], fill=base + (255,))
    # side vignette / studio fold highlight
    for x in range(0, 120):
        a = int(60 * (1 - x / 120.0))
        d.line([(x, 0), (x, visible_h)], fill=(70, 74, 82, a))
    for x in range(W - 120, W):
        a = int(60 * (1 - (W - 1 - x) / 120.0))
        d.line([(x, 0), (x, visible_h)], fill=(70, 74, 82, a))
    # soft fabric fold bands
    folds = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fd = ImageDraw.Draw(folds)
    for i, x in enumerate([90, 230, 390, 560, 730, 890, 970]):
        col = (255, 255, 255, 40) if i % 2 == 0 else (40, 44, 52, 45)
        wdt = 70 if i % 2 == 0 else 90
        fd.line([(x, -40), (x + (-60 if i % 2 else 70), visible_h + 60)],
                fill=col, width=wdt)
    folds = folds.filter(ImageFilter.GaussianBlur(34))
    img = Image.alpha_composite(img, folds)
    # large soft diagonal sheen
    sheen = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sheen)
    sd.polygon([(0, 0), (W * 0.52, 0), (W * 0.18, visible_h), (0, visible_h)],
               fill=(255, 255, 255, 34))
    sd.polygon([(W * 0.68, 0), (W, 0), (W, visible_h * 0.55)],
               fill=(255, 255, 255, 22))
    sheen = sheen.filter(ImageFilter.GaussianBlur(55))
    img = Image.alpha_composite(img, sheen)
    # fine fabric weave/grain
    noise = Image.effect_noise((W, H), 18).convert("L")
    noise_rgb = Image.merge("RGB", (noise, noise, noise)).convert("RGBA")
    img = ImageChops.overlay(img.convert("RGB"), noise_rgb.convert("RGB")).convert("RGBA")
    return img


def render_pistoncup_banner(final_width: int = 512,
                            final_height: int = 1024,
                            physical_aspect: float = 4.633617 / 3.331501,
                            visible_v_max: float = 0.475830078125) -> Image.Image:
    """Render the Piston Cup Racing Series 2006 hanging banner artwork.

    Returns a 512x1024 RGBA image intended for the FLAG_NEXTEL_TRAN.XPR flag
    template (DXT3).  The visible banner occupies the top ~0.476 V band, just
    like the shipped Sprint/Nationwide/Craftsman series flags; the lower part
    is filled with matching cloth so mip generation has no hard colour seam.

    The design canvas is horizontally stretched by ``physical_aspect`` so
    circles/text have the correct proportions when mapped onto the wide
    4.63m x 3.33m garage banner mesh (the UV band is non-square).
    """
    S_Y = 2
    H = final_height * S_Y
    vis_h = int(round(visible_v_max * H))
    W = int(round(vis_h * physical_aspect))
    canvas = _make_cloth_background(W, H, vis_h)
    d = ImageDraw.Draw(canvas)

    # Hem border + piping (top/bottom)
    hem_dark = (28, 30, 35, 255)
    hem = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    hd = ImageDraw.Draw(hem)
    m = int(round(vis_h * 0.018))
    hd.rectangle((m, m, W - m, vis_h - m), outline=hem_dark, width=int(round(vis_h * 0.014)))
    inner_m = int(round(vis_h * 0.036))
    hd.rectangle((inner_m, inner_m, W - inner_m, vis_h - inner_m),
                 outline=(226, 195, 104, 230), width=max(3, int(round(vis_h * 0.004))))
    hem_top = int(round(vis_h * 0.070))
    hem_bot = int(round(vis_h * 0.080))
    hd.rectangle((m, m, W - m, m + hem_top), fill=hem_dark)
    hd.rectangle((m, vis_h - m - hem_bot, W - m, vis_h - m), fill=hem_dark)
    hd.line([(inner_m, m + hem_top + 4), (W - inner_m, m + hem_top + 4)],
            fill=(205, 170, 74, 235), width=max(3, int(round(vis_h * 0.004))))
    hd.line([(inner_m, vis_h - m - hem_bot - 4), (W - inner_m, vis_h - m - hem_bot - 4)],
            fill=(205, 170, 74, 235), width=max(3, int(round(vis_h * 0.004))))
    # corner grommets (metallic rings)
    gr = int(round(vis_h * 0.025))
    gx_off = int(round(vis_h * 0.045))
    gy_top = m + hem_top // 2
    for gx, gy in ((gx_off, gy_top), (W - gx_off, gy_top)):
        hd.ellipse((gx - gr, gy - gr, gx + gr, gy + gr), fill=(118, 124, 134, 255),
                   outline=(238, 243, 250, 255), width=max(3, gr // 5))
        hd.ellipse((gx - gr // 2, gy - gr // 2, gx + gr // 2, gy + gr // 2),
                   fill=(12, 14, 18, 255))
        hd.arc((gx - gr, gy - gr, gx + gr, gy + gr), 200, 330,
               fill=(255, 255, 255, 220), width=max(3, gr // 6))
    canvas = Image.alpha_composite(canvas, hem)
    d = ImageDraw.Draw(canvas)

    # Oval badge geometry (physical proportions: wide racing oval)
    cx, cy = W // 2, int(round(vis_h * 0.450))
    ox0 = int(round(W * 0.085))
    ox1 = int(round(W * 0.915))
    oval_w = ox1 - ox0
    oval_h = int(round(oval_w / 1.78))
    oy0 = cy - oval_h // 2
    oy1 = cy + oval_h // 2
    # drop shadow
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).ellipse((ox0 + 12, oy0 + 20, ox1 + 12, oy1 + 20),
                               fill=(0, 0, 0, 160))
    sh = sh.filter(ImageFilter.GaussianBlur(max(8, int(vis_h * 0.022))))
    canvas = Image.alpha_composite(canvas, sh)
    d = ImageDraw.Draw(canvas)
    # outer gold metallic rim (layered)
    rim = int(round(vis_h * 0.026))
    d.ellipse((ox0 - rim // 2, oy0 - rim // 2, ox1 + rim // 2, oy1 + rim // 2),
              fill=(88, 55, 8, 255))
    d.ellipse((ox0, oy0, ox1, oy1), fill=(196, 138, 24, 255))
    d.ellipse((ox0 + rim // 2, oy0 + rim // 2, ox1 - rim // 2, oy1 - rim // 2),
              fill=(250, 204, 62, 255))
    d.ellipse((ox0 + rim, oy0 + rim, ox1 - rim, oy1 - rim),
              fill=(255, 235, 142, 255))
    d.ellipse((ox0 + int(rim * 1.5), oy0 + int(rim * 1.5),
               ox1 - int(rim * 1.5), oy1 - int(rim * 1.5)),
              fill=(180, 120, 16, 255))
    # navy / black inner field
    inn = int(round(rim * 2.0))
    d.ellipse((ox0 + inn, oy0 + inn, ox1 - inn, oy1 - inn), fill=NAVY + (255,))
    d.ellipse((ox0 + inn + 12, oy0 + inn + 12, ox1 - inn - 12, oy1 - inn - 12),
              fill=(13, 16, 24, 255), outline=GOLD + (255,), width=max(4, rim // 3))
    d.ellipse((ox0 + inn + 27, oy0 + inn + 27, ox1 - inn - 27, oy1 - inn - 27),
              outline=(255, 232, 134, 190), width=2)

    # subtle inner radial sheen (top highlight)
    hilite = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    hd = ImageDraw.Draw(hilite)
    hd.ellipse((ox0 + inn + 30, oy0 + inn, ox1 - inn - 30, cy),
               fill=(255, 255, 255, 26))
    hilite = hilite.filter(ImageFilter.GaussianBlur(max(10, int(vis_h * 0.026))))
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).ellipse((ox0 + inn, oy0 + inn, ox1 - inn, oy1 - inn), fill=255)
    hilite.putalpha(ImageChops.multiply(hilite.getchannel("A"), mask))
    canvas = Image.alpha_composite(canvas, hilite)
    d = ImageDraw.Draw(canvas)

    # eyebrow ribbon
    eb_w = int(round(W * 0.33))
    eb_h = int(round(vis_h * 0.060))
    eb_x0 = cx - eb_w // 2
    eb_y0 = int(round(cy - oval_h * 0.30))
    d.rounded_rectangle((eb_x0, eb_y0, eb_x0 + eb_w, eb_y0 + eb_h),
                        radius=eb_h // 2, fill=RED + (255,),
                        outline=(255, 255, 255, 235), width=max(3, eb_h // 12))
    f_eye, _ = _fit_font(d, "RACING SERIES", eb_w - eb_h // 2, eb_h - eb_h // 3,
                         int(eb_h * 0.72), italic=True, stroke_width=0)
    d.text((cx, eb_y0 + eb_h // 2), "RACING SERIES", font=f_eye,
           fill=WHITE + (255,), anchor="mm")

    # main PISTON CUP wordmark
    main_cy = int(round(cy - oval_h * 0.02))
    main_font, _ = _fit_font(d, "PISTON CUP", int(round(W * 0.66)),
                             int(round(vis_h * 0.16)),
                             int(round(vis_h * 0.20)), stroke_width=8)
    _draw_gradient_text(canvas, (cx, main_cy), "PISTON CUP", main_font,
                        GOLD_LIGHT, GOLD, (62, 36, 4), stroke_width=8,
                        shadow_alpha=170)
    d = ImageDraw.Draw(canvas)

    # 2006 pill + checkered side blocks
    pill_w = int(round(W * 0.21))
    pill_h = int(round(vis_h * 0.066))
    pill_y = int(round(cy + oval_h * 0.20))
    d.rounded_rectangle((cx - pill_w // 2, pill_y, cx + pill_w // 2, pill_y + pill_h),
                        radius=pill_h // 2, fill=(18, 22, 36, 255),
                        outline=GOLD + (255,), width=max(4, pill_h // 12))
    f_year, _ = _fit_font(d, "2006", pill_w - pill_h // 2, pill_h - pill_h // 3,
                          int(pill_h * 0.78), stroke_width=0)
    d.text((cx, pill_y + pill_h // 2), "2006", font=f_year,
           fill=GOLD_LIGHT + (255,), anchor="mm")
    ch_w, ch_h = int(round(vis_h * 0.098)), int(round(vis_h * 0.048))
    ch_y = pill_y + (pill_h - ch_h) // 2
    _draw_checker(d, cx - pill_w // 2 - ch_w - 20, ch_y, ch_w, ch_h, 6, 3)
    _draw_checker(d, cx + pill_w // 2 + 20, ch_y, ch_w, ch_h, 6, 3)
    for x0, x1 in ((cx - pill_w // 2 - ch_w * 2 - 58, cx - pill_w // 2 - ch_w - 28),
                   (cx + pill_w // 2 + ch_w + 28, cx + pill_w // 2 + ch_w * 2 + 58)):
        d.line([(x0, pill_y + pill_h // 2), (x1, pill_y + pill_h // 2)],
               fill=GOLD + (220,), width=max(3, vis_h // 180))

    # bottom tagline under oval (inside banner cloth)
    sub_y = int(round(cy + oval_h * 0.62))
    f_sub, _ = _fit_font(d, "CHAMPIONSHIP RACING SERIES", int(round(W * 0.56)),
                         int(round(vis_h * 0.048)),
                         int(round(vis_h * 0.052)), italic=True, stroke_width=0)
    d.text((cx, sub_y), "CHAMPIONSHIP RACING SERIES", font=f_sub,
           fill=(46, 50, 58, 235), anchor="mm")

    # subtle stitched line near bottom hem
    d.line([(inner_m, vis_h - m - hem_bot - 18), (W - inner_m, vis_h - m - hem_bot - 18)],
           fill=(60, 64, 72, 130), width=2)

    # Downsample to requested size
    out = canvas.resize((final_width, final_height), Image.LANCZOS)
    # force fully opaque alpha (mesh geometry already carries the pennant cut)
    out.putalpha(255)
    return out


def encode_pistoncup_banner_xpr(template_xpr: bytes,
                                image: Optional[Image.Image] = None) -> bytes:
    if image is None:
        image = render_pistoncup_banner()
    out = xpr_mip.encode_xpr_with_mips(image.convert("RGBA"), template_xpr)
    if len(out) != len(template_xpr):
        raise GarageBannerError(f"banner XPR size changed: {len(out)} != {len(template_xpr)}")
    mips = xpr_mip.decode_xpr_mips(out)
    if not mips:
        raise GarageBannerError("banner XPR decoded no mips")
    ok, stats = xpr_mip.verify_xpr_mips(out)
    max_mae = max((s.get("downsample_mae", 0.0) for s in stats if "downsample_mae" in s), default=0.0)
    if not ok and max_mae > 45.0:
        raise GarageBannerError(f"banner mip chain incoherent (max MAE {max_mae:.2f})")
    return out


# ---------------------------------------------------------------------------
# BGFA archive patching
# ---------------------------------------------------------------------------
def _archive_entry_bytes(arc: bgfa.BGFAArchive, name: str) -> bytes:
    e = car_to_n09.find_entry_ci(arc, name)
    if e is None:
        raise GarageBannerError(f"garage.AST entry {name!r} not found")
    return arc.read_entry(e, verify=True)


def patch_garage_ast(garage_ast_bytes: bytes, new_rsf: bytes, new_banner_xpr: bytes,
                     target_texture: str = TARGET_BANNER_TEXTURE,
                     rsf_name: str = GARAGE_RSF_NAME,
                     verify: bool = True) -> bytes:
    arc = car_to_n09.open_archive_bytes(garage_ast_bytes, "garage.AST")
    e_rsf = car_to_n09.find_entry_ci(arc, rsf_name)
    e_tex = car_to_n09.find_entry_ci(arc, target_texture)
    if e_rsf is None or e_tex is None:
        raise GarageBannerError("garage.AST missing GARAGE.RSF or target texture entry")
    replacements = {e_rsf.index: new_rsf, e_tex.index: new_banner_xpr}
    with tempfile.TemporaryDirectory(prefix="garage_banner_") as td:
        out_path = os.path.join(td, "garage.AST")
        repack_archive_with_additions(arc, replacements, [], out_path,
                                      compress_level=9, label="garage.AST",
                                      progress=False)
        with open(out_path, "rb") as fh:
            out = fh.read()
    if verify:
        verify_garage_ast_patch(garage_ast_bytes, out, replacements)
    return out


def verify_garage_ast_patch(orig_bytes: bytes, patched_bytes: bytes,
                            replacements: Dict[int, bytes]) -> None:
    src = car_to_n09.open_archive_bytes(orig_bytes, "garage.AST(src)")
    dst = car_to_n09.open_archive_bytes(patched_bytes, "garage.AST(dst)")
    if src.count != dst.count:
        raise GarageBannerError(f"garage.AST entry count changed: {src.count} -> {dst.count}")
    src_by_hash = {bytes(e.hash8): e for e in src.entries}
    for e in dst.entries:
        se = src_by_hash.get(bytes(e.hash8))
        if se is None:
            raise GarageBannerError(f"garage.AST unexpected entry {e.name!r}")
        if se.name != e.name or se.flag != e.flag or se.type_index != e.type_index:
            raise GarageBannerError(f"garage.AST metadata changed for {e.name!r}")
        data = dst.read_entry(e, verify=True)
        if se.index in replacements:
            if data != replacements[se.index]:
                raise GarageBannerError(f"garage.AST replacement mismatch for {e.name!r}")
        else:
            if data != src.read_entry(se, verify=True):
                raise GarageBannerError(f"garage.AST untouched entry changed: {e.name!r}")


# ---------------------------------------------------------------------------
# High-level API
# ---------------------------------------------------------------------------
def build_pistoncup_garage_banner(
        fegarage_feb_bytes: bytes,
        garage_ast_bytes: bytes,
        *,
        banner_image: Optional[Image.Image] = None,
        template_flag_name: str = TEMPLATE_FLAG_TEXTURE,
        target_texture_name: str = TARGET_BANNER_TEXTURE,
) -> Tuple[int, bytes, bytes]:
    """Patch ``fegarage.feb`` + ``garage.AST`` for the Piston Cup 4th series.

    Returns ``(new_camera_index, patched_fegarage_feb_bytes,
    patched_garage_ast_bytes)``.
    """
    cam_idx, feb, ast, _info = build_pistoncup_garage_banner_detailed(
        fegarage_feb_bytes, garage_ast_bytes,
        banner_image=banner_image,
        template_flag_name=template_flag_name,
        target_texture_name=target_texture_name)
    return cam_idx, feb, ast


def build_pistoncup_garage_banner_detailed(
        fegarage_feb_bytes: bytes,
        garage_ast_bytes: bytes,
        *,
        banner_image: Optional[Image.Image] = None,
        template_flag_name: str = TEMPLATE_FLAG_TEXTURE,
        target_texture_name: str = TARGET_BANNER_TEXTURE,
) -> Tuple[int, bytes, bytes, dict]:
    """Same as :func:`build_pistoncup_garage_banner` but also returns a
    verification/details dict (geometry bbox, camera framing, mip stats)."""
    cam_idx = PISTONCUP_CAMERA_INDEX
    src_arc = car_to_n09.open_archive_bytes(garage_ast_bytes, "garage.AST")
    rsf_bytes = _archive_entry_bytes(src_arc, GARAGE_RSF_NAME)
    template_xpr = _archive_entry_bytes(src_arc, template_flag_name)
    new_rsf, geom_info = reshape_ea_banner_rsf(rsf_bytes)
    if banner_image is None:
        tinfo = xpr_mip.xpr_mip_info(template_xpr)
        size = geom_info["size"]
        banner_image = render_pistoncup_banner(
            tinfo["width"], tinfo["height"],
            physical_aspect=size[2] / size[1],
            visible_v_max=geom_info["new_uv"][3])
    xpr = encode_pistoncup_banner_xpr(template_xpr, banner_image)
    patched_ast = patch_garage_ast(garage_ast_bytes, new_rsf, xpr,
                                   target_texture=target_texture_name)
    # Camera 4 frames the Sprint banner; shifting it along the wall by the
    # exact banner centre delta gives identical framing on the Piston Cup one.
    patched_feb = patch_fegarage_camera(
        fegarage_feb_bytes, camera_index=cam_idx, name=PISTONCUP_CAMERA_NAME,
        base_camera_index=BASE_SERIES_CAMERA_INDEX,
        world_z_shift=geom_info["world_z_shift"])
    verify = verify_pistoncup_result(
        fegarage_feb_bytes, patched_feb, garage_ast_bytes, patched_ast,
        geom_info, xpr)
    info = {"geom": geom_info, "verify": verify}
    return cam_idx, patched_feb, patched_ast, info


def verify_pistoncup_result(orig_feb: bytes, patched_feb: bytes,
                            orig_ast: bytes, patched_ast: bytes,
                            geom_info: dict, banner_xpr: bytes) -> dict:
    cams_o = parse_feb_cameras(orig_feb)
    cams_n = parse_feb_cameras(patched_feb)
    if len(cams_o) != len(cams_n):
        raise GarageBannerError("FEB camera count changed")
    if len(patched_feb) != len(orig_feb):
        raise GarageBannerError("FEB file size changed")
    for i, (a, b) in enumerate(zip(cams_o, cams_n)):
        if i == PISTONCUP_CAMERA_INDEX:
            continue
        if orig_feb[a.offset:a.offset + 0x68] != patched_feb[b.offset:b.offset + 0x68]:
            raise GarageBannerError(f"FEB camera {i} bytes changed")
    # check all non-camera bytes identical
    off7 = cams_o[PISTONCUP_CAMERA_INDEX].offset
    end7 = off7 + 0x68
    if (orig_feb[:off7] != patched_feb[:off7] or
            orig_feb[end7:] != patched_feb[end7:]):
        raise GarageBannerError("FEB non-camera data changed")
    # garage.AST internal verification
    arc = car_to_n09.open_archive_bytes(patched_ast, "garage.AST(dst)")
    rsf_e = car_to_n09.find_entry_ci(arc, GARAGE_RSF_NAME)
    tex_e = car_to_n09.find_entry_ci(arc, TARGET_BANNER_TEXTURE)
    if rsf_e is None or tex_e is None:
        raise GarageBannerError("patched garage.AST missing entries")
    rsf_new = arc.read_entry(rsf_e, verify=True)
    tex_new = arc.read_entry(tex_e, verify=True)
    if tex_new != banner_xpr:
        raise GarageBannerError("garage.AST banner texture mismatch")
    # verify RSF parse and reshaped bbox
    chunks, _ = _split_rsf_chunks(rsf_new)
    g = rsf.Geom(chunks["GEOM"][3])
    names = [mo.name for mo in g.moeg]
    ti = names.index(TARGET_MESH_NAME)
    verts, _, _, _ = _decode_garage_verts(g, ti)
    mn, mx = _bbox_of_verts(verts)
    want_min = geom_info["new_bbox"]["min"]
    want_max = geom_info["new_bbox"]["max"]
    for got, want in zip(mn + mx, want_min + want_max):
        if abs(got - want) > 1e-3:
            raise GarageBannerError("patched RSF banner bbox verification failed")
    # verify mips
    ok, stats = xpr_mip.verify_xpr_mips(tex_new)
    max_mae = max((s.get("downsample_mae", 0.0) for s in stats if "downsample_mae" in s), default=0.0)
    info = {
        "camera_index": PISTONCUP_CAMERA_INDEX,
        "camera_name": cams_n[PISTONCUP_CAMERA_INDEX].name,
        "mips_ok": bool(ok),
        "mips_max_mae": round(float(max_mae), 3),
        "banner_mip_count": len(xpr_mip.decode_xpr_mips(tex_new)),
        "banner_texture_bytes": len(tex_new),
        "rsf_bytes": len(rsf_new),
    }
    return info


# ---------------------------------------------------------------------------
# Inspection helpers
# ---------------------------------------------------------------------------
def _banner_mesh_rows(garage_ast_bytes: bytes) -> List[dict]:
    arc = car_to_n09.open_archive_bytes(garage_ast_bytes, "garage.AST")
    rsf_bytes = _archive_entry_bytes(arc, GARAGE_RSF_NAME)
    chunks, _ = _split_rsf_chunks(rsf_bytes)
    g = rsf.Geom(chunks["GEOM"][3])
    rows = []
    for mi, mo in enumerate(g.moeg):
        n = mo.name.lower()
        if any(k in n for k in ("banner", "flag", "waving")):
            try:
                verts, mesh, vf, st = _decode_garage_verts(g, mi)
                mn, mx = _bbox_of_verts(verts)
                size = [mx[k] - mn[k] for k in range(3)]
                c = [(mn[k] + mx[k]) * 0.5 for k in range(3)]
                rows.append({
                    "mesh_index": mi, "mesh": mo.name,
                    "material_index": mo.material_index,
                    "triangles": mesh.tri_count, "vertices": st.count,
                    "bbox_min": list(mn), "bbox_max": list(mx),
                    "center": c, "size": size,
                })
            except Exception as exc:
                rows.append({"mesh_index": mi, "mesh": mo.name,
                             "error": str(exc)})
    return rows


def inspect_all(feb_bytes: bytes, garage_ast_bytes: bytes,
                out_dir: Optional[str] = None) -> dict:
    cams = parse_feb_cameras(feb_bytes)
    arc = car_to_n09.open_archive_bytes(garage_ast_bytes, "garage.AST")
    cam_info = []
    for c in cams:
        wp, wf = feb_camera_to_world(c)
        cam_info.append({
            "index": c.index, "name": c.name,
            "feb_pos": list(c.pos), "world_pos": list(wp),
            "world_fwd": list(wf), "quat": list(c.quat), "fov": c.fov,
        })
    tex_info = []
    for e in arc.entries:
        if e.name.upper().endswith(".XPR") and any(
                k in e.name.upper() for k in ("FLAG", "BANNER", "SPRINT", "NNS", "TRUCK", "CRAFTS")):
            data = arc.read_entry(e, verify=True)
            try:
                info = xpr_mip.xpr_mip_info(data)
                tex_info.append({
                    "name": e.name, "entry_index": e.index,
                    "size": len(data), "format": info["format"],
                    "width": info["width"], "height": info["height"],
                    "mips": info["mip_max_level"] + 1,
                    "packed_mips": info["packed_mips"],
                })
            except Exception as exc:
                tex_info.append({"name": e.name, "entry_index": e.index,
                                 "size": len(data), "error": str(exc)})
            if out_dir:
                os.makedirs(out_dir, exist_ok=True)
                try:
                    mips = xpr_mip.decode_xpr_mips(data)
                    mips[0].save(os.path.join(out_dir, e.name[:-4] + "_mip0.png"))
                except Exception:
                    pass
    meshes = _banner_mesh_rows(garage_ast_bytes)
    return {
        "feb": {
            "file_size": len(feb_bytes),
            "camera_count": len(cams),
            "camera_table_offset": 0x24,
            "transition_table_count": struct.unpack_from(">I", feb_bytes, 0x0c)[0],
            "header_u32_1c": struct.unpack_from(">I", feb_bytes, 0x1c)[0],
            "cameras": cam_info,
        },
        "textures": tex_info,
        "banner_meshes": meshes,
    }


def _material_for_mesh(garage_ast_bytes: bytes, mesh_name: str) -> Optional[dict]:
    arc = car_to_n09.open_archive_bytes(garage_ast_bytes, "garage.AST")
    rsf_bytes = _archive_entry_bytes(arc, GARAGE_RSF_NAME)
    chunks, _ = _split_rsf_chunks(rsf_bytes)
    g = rsf.Geom(chunks["GEOM"][3])
    names = [mo.name for mo in g.moeg]
    if mesh_name not in names:
        return None
    mi = names.index(mesh_name)
    mat_i = g.moeg[mi].material_index
    # parse MATL minimal (support vec4 tag)
    p = chunks["MATL"][3]
    starts = [m.start() for m in re.finditer(re.escape(rsf.f4cc("MATL")), p)]
    starts.append(len(p))
    rec = p[starts[mat_i]:starts[mat_i + 1]]
    _zero, nl = struct.unpack_from("<II", rec, 4)
    mname = rec[12:12 + nl].decode("latin-1")
    return {"mesh_index": mi, "material_index": mat_i, "material_name": mname}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _read_inputs(args) -> Tuple[bytes, bytes]:
    if args.feb and args.ast:
        with open(args.feb, "rb") as fh:
            feb = fh.read()
        with open(args.ast, "rb") as fh:
            ast = fh.read()
        return feb, ast
    if args.extracted_dir:
        boot_path = os.path.join(args.extracted_dir, "qkl_boot.ast")
        boot = bgfa.BGFAArchive(bgfa.open_source(boot_path))
        try:
            def rd(name):
                e = boot.find_exact(name)
                if e is None:
                    raise GarageBannerError(f"qkl_boot.ast entry {name!r} not found")
                return boot.read_entry(e, verify=True)
            return rd("fegarage.feb"), rd("garage.AST")
        finally:
            boot.close()
    raise GarageBannerError("provide --extracted-dir or both --feb and --ast")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="NASCAR 09 Piston Cup garage banner + camera tool")
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name in ("inspect", "build"):
        p = sub.add_parser(name)
        p.add_argument("--extracted-dir", default=None)
        p.add_argument("--feb", default=None, help="raw fegarage.feb path")
        p.add_argument("--ast", default=None, help="raw garage.AST path")
        p.add_argument("--out-dir", default=None)

    args = ap.parse_args(argv)
    try:
        if args.cmd == "inspect":
            feb, ast = _read_inputs(args)
            report = inspect_all(feb, ast, out_dir=args.out_dir)
            print(f"fegarage.feb: {report['feb']['camera_count']} cameras, "
                  f"{len(feb)} bytes")
            for c in report["feb"]["cameras"]:
                wp = c["world_pos"]; wf = c["world_fwd"]
                print(f"  cam {c['index']:2d} {c['name']:22s} "
                      f"world=({wp[0]:7.2f},{wp[1]:6.2f},{wp[2]:7.2f}) "
                      f"fwd=({wf[0]:6.3f},{wf[1]:6.3f},{wf[2]:6.3f}) fov={c['fov']:.0f}")
            print("banner/flag textures:")
            for t in report["textures"]:
                if "error" in t:
                    print(f"  {t['name']:28s} {t['size']:>8d} ERR {t['error']}")
                else:
                    print(f"  {t['name']:28s} {t['size']:>8d} {t['format']:5s} "
                          f"{t['width']}x{t['height']} mips={t['mips']}")
            print("banner/flag meshes:")
            for m in report["banner_meshes"]:
                if "error" in m:
                    continue
                c = m["center"]; s = m["size"]
                if any(k in m["mesh"].lower() for k in ("banner", "waving")):
                    print(f"  mesh {m['mesh_index']:3d} mat={m['material_index']:3d} "
                          f"{m['mesh'][:58]:58s} c=({c[0]:6.2f},{c[1]:5.2f},{c[2]:6.2f}) "
                          f"size=({s[0]:5.2f},{s[1]:5.2f},{s[2]:5.2f})")
            if args.out_dir:
                os.makedirs(args.out_dir, exist_ok=True)
                with open(os.path.join(args.out_dir, "inspect.json"), "w", encoding="utf-8") as fh:
                    json.dump(report, fh, indent=2)
                print(f"wrote {os.path.join(args.out_dir, 'inspect.json')}")
            return 0

        if args.cmd == "build":
            feb, ast = _read_inputs(args)
            out_dir = args.out_dir or "work/garage_banner_test/out"
            os.makedirs(out_dir, exist_ok=True)
            cam_idx, new_feb, new_ast, info = build_pistoncup_garage_banner_detailed(feb, ast)
            with open(os.path.join(out_dir, "fegarage_pistoncup.feb"), "wb") as fh:
                fh.write(new_feb)
            with open(os.path.join(out_dir, "garage_pistoncup.AST"), "wb") as fh:
                fh.write(new_ast)
            # decode the new texture from the patched archive
            arc = car_to_n09.open_archive_bytes(new_ast, "garage.AST(out)")
            e_tex = car_to_n09.find_entry_ci(arc, TARGET_BANNER_TEXTURE)
            banner_xpr = arc.read_entry(e_tex, verify=True)
            mips = xpr_mip.decode_xpr_mips(banner_xpr)
            for i, im in enumerate(mips):
                im.save(os.path.join(out_dir, f"pistoncup_banner_mip{i}.png"))
            mips[0].save(os.path.join(out_dir, "pistoncup_banner.png"))
            banner_xpr_path = os.path.join(out_dir, "EA_FLAG_TRAN_pistoncup.XPR")
            with open(banner_xpr_path, "wb") as fh:
                fh.write(banner_xpr)
            # report
            cams_o = parse_feb_cameras(feb)
            cams_n = parse_feb_cameras(new_feb)
            new_cam = cams_n[cam_idx]
            wp, wf = feb_camera_to_world(new_cam)
            report = {
                "camera_index": cam_idx,
                "camera_name": new_cam.name,
                "new_camera": {
                    "feb_pos": list(new_cam.pos), "world_pos": list(wp),
                    "world_fwd": list(wf), "quat": list(new_cam.quat),
                    "fov": new_cam.fov,
                },
                "base_camera": {
                    "index": BASE_SERIES_CAMERA_INDEX,
                    "name": cams_o[BASE_SERIES_CAMERA_INDEX].name,
                },
                "files": {
                    "fegarage_pistoncup.feb": len(new_feb),
                    "garage_pistoncup.AST": len(new_ast),
                    "banner_xpr": len(banner_xpr),
                    "banner_png": os.path.abspath(os.path.join(out_dir, "pistoncup_banner.png")),
                },
                "verification": info,
            }
            with open(os.path.join(out_dir, "report.json"), "w", encoding="utf-8") as fh:
                json.dump(report, fh, indent=2)
            print(f"wrote {out_dir}: camera_index={cam_idx}, "
                  f"feb={len(new_feb)} B, ast={len(new_ast)} B, "
                  f"banner_xpr={len(banner_xpr)} B ({len(mips)} mips)")
            return 0
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
