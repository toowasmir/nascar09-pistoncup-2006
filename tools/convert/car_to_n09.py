#!/usr/bin/env python3
"""Convert an NR2003 ``.cup.car`` (e.g. Lightning McQueen #95) to NASCAR 09
Sprint Cup slot assets.

Generates replacements for one existing slot (default ``FORD/99`` - Carl
Edwards #99, easy to spot in the driver list):

  * ``PAINT_COL.XPR``   - 1024x1024 DXT1 with ALL mip levels regenerated
                          from the 4096x2048 NR2003 CTEX atlas (squashed
                          2:1 so normalized [0,1] UVs are preserved exactly).
  * ``TEAMOBJECTS.XPR`` - Rust-eze crew/pit skin (recoloured 512x512 DXT1
                          with full mip chain).
  * ``DRIVERPHOTO.DDS`` - 256x256 DXT5 portrait from McQueen's windshield
                          eyes + Rust-eze #95 badge (exact 65,664 B layout).
  * ``NUMBERBIG.XPR``   - 256x256 DXT3 red/yellow "95" with alpha.
  * ``NUMBERSMALL.XPR`` - 64x64 DXT3 red/yellow "95" with alpha.
  * ``MAPNUMBER.XPR``   - 32x32 DXT3 red/yellow "95" with alpha.
  * ``.VEH`` / ``.ALT`` - Driver="McQueen, Lightning", Number=95,
                          Color=(220,20,20), SecColor=(255,210,0).

Usage:
    python tools/convert/car_to_n09.py --zip PCRS2006.zip --car mcq \
        --iso "D:\\...\\NASCAR 09 (Europe).iso" --slot FORD/99 \
        --out work/poc_mcqueen/car_assets
    # or --extracted-dir <folder with qkl_boot.ast / qkl_fe2ig.ast>
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from tools.convert import iso_extract, xpr_mip  # noqa: E402
from tools.nascar09 import bgfa, xpr as base_xpr  # noqa: E402
from tools.nr2003 import car_reader  # noqa: E402
from tools.nr2003.mip_reader import MipTexture  # noqa: E402

DEFAULT_ZIP = r"C:\Users\msbas\Desktop\Piston Cup 2006 + patcher by racerspeed22\PCRS2006.zip"
DEFAULT_CAR = "mcq.cup.car"
DEFAULT_SLOT = "FORD/99"
RUSTEZE_RED = (220, 20, 20)
RUSTEZE_YELLOW = (255, 210, 0)

FONT_CANDIDATES = (
    r"C:\Windows\Fonts\arialbi.ttf",
    r"C:\Windows\Fonts\ariblk.ttf",
    r"C:\Windows\Fonts\ariblk.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\impact.ttf",
)


# ---------------------------------------------------------------------------
# In-memory BGFA helpers
# ---------------------------------------------------------------------------
class BytesSource:
    """Read-only in-memory source compatible with bgfa.BGFAArchive."""

    def __init__(self, data: bytes, label: str = "<bytes>"):
        self.data = data
        self.label = label
        self.size = len(data)

    def read_at(self, off: int, n: int) -> bytes:
        if off < 0 or off + n > self.size:
            raise ValueError(
                f"{self.label}: read 0x{n:x} at 0x{off:x} out of range (size 0x{self.size:x})")
        return self.data[off:off + n]

    def close(self) -> None:
        pass


def open_archive_bytes(data: bytes, label: str = "<bytes>") -> bgfa.BGFAArchive:
    return bgfa.BGFAArchive(BytesSource(data, label))


def find_entry_ci(archive: bgfa.BGFAArchive, name: str) -> Optional[bgfa.Entry]:
    key = name.replace("/", "\\").lower()
    for e in archive.entries:
        if e.name.replace("/", "\\").lower() == key:
            return e
    return None


def find_entries_ci(archive: bgfa.BGFAArchive, predicate) -> List[bgfa.Entry]:
    return [e for e in archive.entries if predicate(e.name.replace("/", "\\"))]


# ---------------------------------------------------------------------------
# Source archive loading (ISO or extracted folder) - for standalone CLI use
# ---------------------------------------------------------------------------
def _find_case_insensitive_file(directory: str, name: str) -> str:
    target = name.lower()
    for fn in os.listdir(directory):
        if fn.lower() == target:
            return os.path.join(directory, fn)
    raise FileNotFoundError(f"{name} not found in {directory}")


def load_root_ast(name: str, iso_path: Optional[str] = None,
                  extracted_dir: Optional[str] = None) -> bgfa.BGFAArchive:
    """Open a root .ast archive from an extracted folder or directly from ISO."""
    if extracted_dir:
        path = _find_case_insensitive_file(extracted_dir, name)
        return bgfa.BGFAArchive(bgfa.SliceSource(path))
    if not iso_path:
        raise ValueError("either iso_path or extracted_dir is required")
    with iso_extract.XdvdfsIso(iso_path) as iso:
        f = iso.find(name)
        base = iso.partition_base + f.offset
        size = f.size
    return bgfa.BGFAArchive(bgfa.SliceSource(iso_path, base, size))


def load_archive_entry_bytes(archive: bgfa.BGFAArchive, name: str) -> bytes:
    e = find_entry_ci(archive, name)
    if e is None:
        raise KeyError(f"entry {name!r} not found in archive")
    return archive.read_entry(e)


# ---------------------------------------------------------------------------
# Slot/template discovery
# ---------------------------------------------------------------------------
def parse_slot(slot: str) -> Tuple[str, str]:
    s = slot.replace("\\", "/").strip("/")
    parts = [p for p in s.split("/") if p]
    if len(parts) >= 3 and parts[0].upper() == "SPRINT":
        parts = parts[1:]
    if len(parts) == 1:
        return "FORD", parts[0]
    if len(parts) != 2:
        raise ValueError(f"invalid slot {slot!r}; expected MFR/CAR e.g. FORD/99")
    mfr, car = parts[0].upper(), parts[1].upper()
    return mfr, car


@dataclass
class TemplateBundle:
    mfr: str
    car: str
    veh_name: str
    veh_bytes: bytes
    alt_entries: Dict[str, bytes] = field(default_factory=dict)
    paint_entries: Dict[str, bytes] = field(default_factory=dict)
    team_entries: Dict[str, bytes] = field(default_factory=dict)
    numbersmall_name: str = ""
    numbersmall_bytes: bytes = b""
    numberbig_name: str = ""
    numberbig_bytes: bytes = b""
    driverphoto_name: str = ""
    driverphoto_bytes: bytes = b""
    mapnumber_name: str = ""
    mapnumber_bytes: bytes = b""
    extra_info: Dict[str, object] = field(default_factory=dict)


def resolve_slot_templates(vehicles_data: bytes, swappables_data: bytes,
                           sprint_data: bytes, mapnumbers_data: bytes,
                           slot: str = DEFAULT_SLOT) -> TemplateBundle:
    """Locate and read all template assets for ``slot`` from nested AST payloads."""
    mfr, car = parse_slot(slot)
    prefix = f"SPRINT\\{mfr}\\{car}"
    v_arch = open_archive_bytes(vehicles_data, "vehicles.ast")
    sw_arch = open_archive_bytes(swappables_data, "swappables.ast")
    sp_arch = open_archive_bytes(sprint_data, "SPRINT.AST")
    mn_arch = open_archive_bytes(mapnumbers_data, "MAPNUMBERS.AST")

    veh_name = f"{prefix}\\{car}.VEH"
    veh_entry = find_entry_ci(v_arch, veh_name)
    if veh_entry is None:
        raise KeyError(f"{veh_name} not found in vehicles.ast")
    veh_bytes = v_arch.read_entry(veh_entry)
    alt_entries: Dict[str, bytes] = {}
    for e in find_entries_ci(
            v_arch,
            lambda n: n.upper().startswith(prefix.upper() + "\\")
            and n.upper().endswith(".ALT")):
        alt_entries[e.name] = v_arch.read_entry(e)
    if not alt_entries:
        # fall back to <car>-01/<scheme>.ALT convention
        alt_name = f"{prefix}\\{car}-01\\01.ALT"
        ae = find_entry_ci(v_arch, alt_name)
        if ae:
            alt_entries[ae.name] = v_arch.read_entry(ae)

    paint_entries: Dict[str, bytes] = {}
    team_entries: Dict[str, bytes] = {}
    for e in find_entries_ci(
            sp_arch,
            lambda n: n.upper().startswith(prefix.upper() + "\\")
            and n.upper().endswith("\\PAINT_COL.XPR")):
        paint_entries[e.name] = sp_arch.read_entry(e)
    for e in find_entries_ci(
            sp_arch,
            lambda n: n.upper().startswith(prefix.upper() + "\\")
            and n.upper().endswith("\\TEAMOBJECTS.XPR")):
        team_entries[e.name] = sp_arch.read_entry(e)
    if not paint_entries:
        # fall back to scheme 01
        pn = f"{prefix}\\{car}-01\\PAINT_COL.XPR"
        pe = find_entry_ci(sp_arch, pn)
        if pe is None:
            raise KeyError(f"{pn} not found in SPRINT.AST")
        paint_entries[pe.name] = sp_arch.read_entry(pe)
    if not team_entries:
        tn = f"{prefix}\\{car}-01\\TEAMOBJECTS.XPR"
        te = find_entry_ci(sp_arch, tn)
        if te is not None:
            team_entries[te.name] = sp_arch.read_entry(te)

    ns_name = f"{prefix}\\{car}_NUMBERSMALL.XPR"
    ns_entry = find_entry_ci(sp_arch, ns_name)
    if ns_entry is None:
        raise KeyError(f"{ns_name} not found in SPRINT.AST")
    numbersmall_bytes = sp_arch.read_entry(ns_entry)

    nb_name = f"{prefix}\\{car}_NUMBERBIG.XPR"
    nb_entry = find_entry_ci(sw_arch, nb_name)
    if nb_entry is None:
        raise KeyError(f"{nb_name} not found in swappables.ast")
    numberbig_bytes = sw_arch.read_entry(nb_entry)

    dp_name = f"{prefix}\\{car}_DRIVERPHOTO.DDS"
    dp_entry = find_entry_ci(sw_arch, dp_name)
    if dp_entry is None:
        raise KeyError(f"{dp_name} not found in swappables.ast")
    driverphoto_bytes = sw_arch.read_entry(dp_entry)

    # MapNumberGraphic from the .VEH template (e.g. 99_COT_mapnumber)
    veh_text = veh_bytes.decode("latin-1")
    m = re.search(r"(?im)^\s*MapNumberGraphic\s*=\s*(\S+)", veh_text)
    map_graphic = m.group(1).strip() if m else f"{car}_COT_mapnumber"
    mn_name = map_graphic + ".XPR"
    mn_entry = find_entry_ci(mn_arch, mn_name)
    if mn_entry is None:
        mn_entry = find_entry_ci(mn_arch, f"{car}_COT_MAPNUMBER.XPR")
    if mn_entry is None:
        raise KeyError(f"{map_graphic}.XPR not found in MAPNUMBERS.AST")
    mn_name_actual = mn_entry.name
    mn_bytes = mn_arch.read_entry(mn_entry)

    return TemplateBundle(
        mfr=mfr, car=car,
        veh_name=veh_entry.name, veh_bytes=veh_bytes,
        alt_entries=alt_entries,
        paint_entries=paint_entries, team_entries=team_entries,
        numbersmall_name=ns_entry.name, numbersmall_bytes=numbersmall_bytes,
        numberbig_name=nb_entry.name, numberbig_bytes=numberbig_bytes,
        driverphoto_name=dp_entry.name, driverphoto_bytes=driverphoto_bytes,
        mapnumber_name=mn_name_actual, mapnumber_bytes=mn_bytes,
        extra_info={
            "veh_entry_name": veh_entry.name,
            "alt_entry_names": sorted(alt_entries),
            "paint_entry_names": sorted(paint_entries),
            "team_entry_names": sorted(team_entries),
            "numbersmall_entry_name": ns_entry.name,
            "numberbig_entry_name": nb_entry.name,
            "driverphoto_entry_name": dp_entry.name,
            "mapnumber_entry_name": mn_name_actual,
        },
    )


def load_slot_templates_from_source(slot: str, iso_path: Optional[str] = None,
                                    extracted_dir: Optional[str] = None) -> TemplateBundle:
    boot = load_root_ast("qkl_boot.ast", iso_path, extracted_dir)
    fe = load_root_ast("qkl_fe2ig.ast", iso_path, extracted_dir)
    try:
        vehicles = load_archive_entry_bytes(boot, "vehicles.ast")
        swappables = load_archive_entry_bytes(boot, "swappables.ast")
        paint = load_archive_entry_bytes(fe, "paint.ast")
    finally:
        boot.close()
        fe.close()
    paint_arch = open_archive_bytes(paint, "paint.ast")
    sprint_data = paint_arch.read_entry(paint_arch.find_exact("SPRINT.AST"))
    mapnum_data = paint_arch.read_entry(paint_arch.find_exact("MAPNUMBERS.AST"))
    return resolve_slot_templates(vehicles, swappables, sprint_data,
                                  mapnum_data, slot)


# ---------------------------------------------------------------------------
# Asset generation
# ---------------------------------------------------------------------------
def find_font() -> str:
    for p in FONT_CANDIDATES:
        if os.path.isfile(p):
            return p
    return ""


def _load_font(size: int) -> ImageFont.FreeTypeFont:
    path = find_font()
    if path:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            pass
    return ImageFont.load_default(size)


def make_paint_col(livery_img: Image.Image, template_xpr: bytes) -> bytes:
    """Squash the 4096x2048 CTEX livery into the template PAINT_COL.XPR.

    Normalized UVs are unchanged by the 2:1 -> 1:1 squash, and the template's
    exact format/dimensions/mip layout are preserved (all mips regenerated).
    """
    return xpr_mip.encode_xpr_with_mips(livery_img.convert("RGBA"), template_xpr)


def make_teamobjects(template_xpr: bytes, livery_img: Optional[Image.Image] = None) -> bytes:
    """Create a Rust-eze red/yellow crew/pit skin from the template atlas."""
    tmpl_img = xpr_mip.decode_xpr_mips(template_xpr)[0].convert("RGB")
    w, h = tmpl_img.size
    px = tmpl_img.load()
    src = [[px[x, y] for x in range(w)] for y in range(h)]

    def is_bright(r: int, g: int, b: int) -> bool:
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        mx, mn = max(r, g, b), min(r, g, b)
        sat = (mx - mn) / max(mx, 1)
        return lum > 135 and sat < 0.45

    def is_red(r: int, g: int, b: int) -> bool:
        return r > 70 and r > g * 1.35 and r > b * 1.35

    # Classify bright pixels (white text/logos) up front.
    bright = [[is_bright(*src[y][x]) for x in range(w)] for y in range(h)]
    out = Image.new("RGB", (w, h))
    op = out.load()
    for y in range(h):
        for x in range(w):
            r, g, b = src[y][x]
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            mx, mn = max(r, g, b), min(r, g, b)
            sat = (mx - mn) / max(mx, 1)
            if bright[y][x]:
                # Look at a ring around the bright pixel: if it sits on a red
                # panel, erase the white lettering by filling with the local
                # shaded red.  (Thick strokes need a wider sampling ring.)
                red_lums = []
                tot = 0
                for dy in range(-16, 17, 4):
                    yy = min(max(y + dy, 0), h - 1)
                    for dx in range(-16, 17, 4):
                        if abs(dx) <= 2 and abs(dy) <= 2:
                            continue
                        xx = min(max(x + dx, 0), w - 1)
                        rr, gg, bb = src[yy][xx]
                        tot += 1
                        if not bright[yy][xx] and is_red(rr, gg, bb):
                            red_lums.append(0.299 * rr + 0.587 * gg + 0.114 * bb)
                if tot and len(red_lums) / tot > 0.22:
                    avg_lum = sum(red_lums) / len(red_lums)
                    scale = max(0.25, min(1.08, (avg_lum + 30) / 170.0))
                    op[x, y] = (min(255, int(RUSTEZE_RED[0] * scale)),
                                min(255, int(RUSTEZE_RED[1] * scale)),
                                min(255, int(RUSTEZE_RED[2] * scale)))
                else:
                    # Recolour light logos/text on dark panels to Rust-eze yellow.
                    scale = max(0.45, min(1.0, lum / 235.0))
                    op[x, y] = (int(RUSTEZE_YELLOW[0] * scale),
                                int(RUSTEZE_YELLOW[1] * scale),
                                int(RUSTEZE_YELLOW[2] * scale))
            elif is_red(r, g, b):
                scale = max(0.25, min(1.12, (lum + 30) / 170.0))
                op[x, y] = (min(255, int(RUSTEZE_RED[0] * scale)),
                            min(255, int(RUSTEZE_RED[1] * scale)),
                            min(255, int(RUSTEZE_RED[2] * scale)))
            elif sat > 0.35:
                # Map other saturated colours (orange/yellow/green/blue logos)
                # to a warm yellow/red duotone so no foreign brand colours remain.
                if r >= g and r >= b:
                    op[x, y] = (min(255, int(255 * (0.45 + lum / 510.0))),
                                min(255, int(200 * (0.35 + lum / 510.0))),
                                min(255, int(40 * (0.35 + lum / 510.0))))
                else:
                    op[x, y] = (min(255, int(200 * (0.35 + lum / 510.0))),
                                min(255, int(35 * (0.35 + lum / 510.0))),
                                min(255, int(30 * (0.35 + lum / 510.0))))
            else:
                # Keep dark/neutral blacks & greys with a slight warm cast.
                v = int(max(0, min(255, lum * 1.05)))
                op[x, y] = (v, max(0, int(v * 0.96)), max(0, int(v * 0.90)))

    # Add clean Rust-eze 95 branding on the largest red panels.
    draw = ImageDraw.Draw(out)
    font_big = _load_font(48)
    font_small = _load_font(20)
    # Vertical pit-box strip on the left
    txt = Image.new("RGBA", (200, 60), (0, 0, 0, 0))
    td = ImageDraw.Draw(txt)
    td.text((100, 30), "RUST-EZE 95", font=font_small,
            fill=RUSTEZE_YELLOW + (255,), anchor="mm",
            stroke_width=2, stroke_fill=(90, 10, 10, 255))
    rot = txt.rotate(90, expand=True)
    out.paste(rot, (8, 250), rot)
    # Crew suit chest area (top right) and suit legs (bottom left)
    draw.text((392, 55), "95", font=font_big,
              fill=RUSTEZE_YELLOW, anchor="mm",
              stroke_width=3, stroke_fill=(120, 12, 12))
    draw.text((392, 105), "RUST-EZE", font=font_small,
              fill=RUSTEZE_YELLOW, anchor="mm",
              stroke_width=2, stroke_fill=(120, 12, 12))
    draw.text((115, 420), "95", font=font_big,
              fill=RUSTEZE_YELLOW, anchor="mm",
              stroke_width=3, stroke_fill=(120, 12, 12))

    return xpr_mip.encode_xpr_with_mips(out.convert("RGBA"), template_xpr)


def _render_number(text: str, size: int, fill=RUSTEZE_YELLOW,
                   stroke=RUSTEZE_RED) -> Image.Image:
    """Render an italic bold car number with transparent background."""
    scale = 4
    s = size * scale
    canvas = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    # font height around 78% of the canvas so the digits fill it nicely
    font_size = int(s * 0.80)
    font = _load_font(font_size)
    stroke_w = max(scale, int(s * 0.045))
    # center using text bbox
    bbox = draw.textbbox((0, 0), text, font=font, anchor="lt",
                         stroke_width=stroke_w)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    x = (s - tw) // 2 - bbox[0]
    y = (s - th) // 2 - bbox[1]
    # subtle dark drop shadow for contrast on bright backgrounds
    draw.text((x + stroke_w, y + stroke_w), text, font=font,
              fill=(40, 0, 0, 170), stroke_width=stroke_w,
              stroke_fill=(40, 0, 0, 170))
    draw.text((x, y), text, font=font, fill=fill + (255,),
              stroke_width=stroke_w, stroke_fill=stroke + (255,))
    return canvas.resize((size, size), Image.LANCZOS)


def make_number_xpr(template_xpr: bytes, text: str = "95") -> bytes:
    info = xpr_mip.xpr_mip_info(template_xpr)
    w, h = info["width"], info["height"]
    # Render at the template's (square) size; for non-square use max dimension
    img = _render_number(text, max(w, h))
    if img.size != (w, h):
        img = img.resize((w, h), Image.LANCZOS)
    return xpr_mip.encode_xpr_with_mips(img, template_xpr)


def make_driverphoto(template_dds: bytes, livery_img: Image.Image) -> bytes:
    """Compose a 256x256 Lightning McQueen #95 portrait from the CTEX eyes."""
    lw, lh = livery_img.size
    # Windshield eyes live in the right-top island (u 0.5..1.0, v 0..~0.42).
    # Coordinates were measured on the 4096x2048 PCRS2006 atlas.
    x0 = int(lw * (2668.0 / 4096.0))
    x1 = int(lw * (3458.0 / 4096.0))
    y0 = int(lh * (110.0 / 2048.0))
    y1 = int(lh * (900.0 / 2048.0))
    crop = livery_img.convert("RGB").crop((x0, y0, x1, y1))
    crop = crop.resize((256, 256), Image.LANCZOS).convert("RGBA")

    # Clean Rust-eze frame + 95 badge.
    overlay = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    # thin yellow border
    d.rectangle((2, 2, 253, 253), outline=RUSTEZE_YELLOW + (255,), width=4)
    # top-left Rust-eze label
    font_brand = _load_font(22)
    d.rounded_rectangle((10, 10, 160, 42), radius=8,
                        fill=(120, 8, 8, 210), outline=RUSTEZE_YELLOW + (255,), width=2)
    d.text((85, 26), "RUST-EZE", font=font_brand, fill=RUSTEZE_YELLOW + (255,),
           anchor="mm")
    # bottom-right 95 badge
    font_num = _load_font(64)
    d.rounded_rectangle((166, 176, 248, 248), radius=12,
                        fill=(120, 8, 8, 225), outline=RUSTEZE_YELLOW + (255,), width=3)
    d.text((207, 210), "95", font=font_num, fill=RUSTEZE_YELLOW + (255,),
           anchor="mm", stroke_width=2, stroke_fill=(255, 255, 255, 255))
    out = Image.alpha_composite(crop, overlay)
    return xpr_mip.encode_dxt5_dds_from_template(out, template_dds)


def _replace_ini_line(text: str, key: str, new_line: str) -> str:
    pattern = re.compile(r"(?im)^([ \t]*" + re.escape(key) + r"[ \t]*=)[^\r\n]*")
    if not pattern.search(text):
        return text
    return pattern.sub(lambda m: new_line, text, count=1)


def make_veh(template_bytes: bytes, number: str = "95",
             driver: str = "Lightning, McQueen",
             color: Tuple[int, int, int] = RUSTEZE_RED,
             team: Optional[str] = "Rust-eze") -> bytes:
    text = template_bytes.decode("latin-1")
    text = _replace_ini_line(text, "Number", f"Number={number}")
    text = _replace_ini_line(text, "Driver", f'Driver="{driver}"')
    text = _replace_ini_line(text, "Color", f"Color=({color[0]},{color[1]},{color[2]})")
    if team is not None:
        if re.search(r"(?im)^[ \t]*Team\s*=", text):
            text = _replace_ini_line(text, "Team", f'Team="{team}"')
        else:
            text = text.rstrip("\r\n") + f'\r\nTeam="{team}"\r\n'
    return text.encode("latin-1")


def make_alt(template_bytes: bytes, color: Tuple[int, int, int] = RUSTEZE_RED,
             sec_color: Tuple[int, int, int] = RUSTEZE_YELLOW) -> bytes:
    text = template_bytes.decode("latin-1")
    text = _replace_ini_line(text, "Color", f"Color=({color[0]},{color[1]},{color[2]})")
    text = _replace_ini_line(text, "SecColor",
                            f"SecColor=({sec_color[0]},{sec_color[1]},{sec_color[2]})")
    return text.encode("latin-1")


# ---------------------------------------------------------------------------
# Car loading + full slot asset bundle
# ---------------------------------------------------------------------------
def load_car(zip_or_dir: str, car_selector: str = DEFAULT_CAR) -> car_reader.CupCar:
    if os.path.isdir(zip_or_dir):
        cars = car_reader.load_cars_from_dir(zip_or_dir)
    else:
        cars = car_reader.load_cars_from_zip(zip_or_dir)
    sel = car_selector.lower()
    for name, car in cars.items():
        stem = name[:-len(".cup.car")] if name.lower().endswith(".cup.car") else name
        if sel in (name.lower(), stem.lower()):
            return car
    # allow substring match as last resort
    matches = [c for n, c in cars.items() if sel in n.lower()]
    if len(matches) == 1:
        return matches[0]
    raise KeyError(f"car {car_selector!r} not found ({len(matches)} substring matches)")


def build_slot_assets(car: car_reader.CupCar, templates: TemplateBundle,
                      number: str = "95",
                      driver: str = "Lightning, McQueen",
                      verbose: bool = True) -> Dict[str, Dict[str, bytes]]:
    """Generate all replacement payloads for the slot.

    Returns a dict with keys ``vehicles``, ``swappables``, ``sprint``,
    ``mapnumbers`` mapping entry name -> new uncompressed payload bytes.
    """
    if verbose:
        print(f"decoding {car.filename} CTEX livery ...")
    livery = car.livery_image().convert("RGBA")

    if verbose:
        print(f"encoding PAINT_COL.XPR ({len(templates.paint_entries)} scheme(s), all mips) ...")
    paint_tmpl = next(iter(templates.paint_entries.values()))
    paint_col = make_paint_col(livery, paint_tmpl)

    team_tmpl = next(iter(templates.team_entries.values())) if templates.team_entries else None
    teamobjects = None
    if team_tmpl is not None:
        if verbose:
            print("skinning TEAMOBJECTS.XPR (Rust-eze crew/pit, all mips) ...")
        teamobjects = make_teamobjects(team_tmpl, livery)

    if verbose:
        print("building DRIVERPHOTO.DDS (256x256 DXT5) ...")
    driverphoto = make_driverphoto(templates.driverphoto_bytes, livery)
    if verbose:
        print("rendering NUMBERBIG / NUMBERSMALL / MAPNUMBER (95) ...")
    numberbig = make_number_xpr(templates.numberbig_bytes, number)
    numbersmall = make_number_xpr(templates.numbersmall_bytes, number)
    mapnumber = make_number_xpr(templates.mapnumber_bytes, number)

    veh = make_veh(templates.veh_bytes, number=number, driver=driver)
    alts = {name: make_alt(data) for name, data in templates.alt_entries.items()}

    vehicles_repl = {templates.veh_name: veh}
    vehicles_repl.update(alts)

    swappables_repl = {
        templates.driverphoto_name: driverphoto,
        templates.numberbig_name: numberbig,
    }

    sprint_repl: Dict[str, bytes] = {}
    for name in templates.paint_entries:
        sprint_repl[name] = paint_col
    if teamobjects is not None:
        for name in templates.team_entries:
            sprint_repl[name] = teamobjects
    sprint_repl[templates.numbersmall_name] = numbersmall

    mapnumbers_repl = {templates.mapnumber_name: mapnumber}

    # NASCAR 09 resolves scheme subdirs from the .VEH Number= value, NOT the
    # slot folder token (verified on vanilla 21B -> 21-01 and 44B -> 44-01).
    # When Number changes (e.g. slot 99 -> Number=95), rename scheme subdirs
    # (<slot>-01 -> <number>-01) inside vehicles.ast and SPRINT.AST!
    vehicles_renames: Dict[str, str] = {}
    sprint_renames: Dict[str, str] = {}
    if number.upper() != templates.car.upper():
        def _rename_scheme_path(entry_name: str) -> str:
            parts = entry_name.split("\\")
            # e.g. SPRINT\FORD\99\99-01\01.ALT -> SPRINT\FORD\99\95-01\01.ALT
            if len(parts) >= 5 and "-" in parts[3]:
                prefix, suffix = parts[3].split("-", 1)
                if prefix.upper() == templates.car.upper():
                    parts[3] = f"{number}-{suffix}"
            return "\\".join(parts)

        for name in templates.alt_entries:
            new_name = _rename_scheme_path(name)
            if new_name != name:
                vehicles_renames[name] = new_name
        for name in list(templates.paint_entries) + list(templates.team_entries):
            new_name = _rename_scheme_path(name)
            if new_name != name:
                sprint_renames[name] = new_name

    return {
        "vehicles": vehicles_repl,
        "swappables": swappables_repl,
        "sprint": sprint_repl,
        "mapnumbers": mapnumbers_repl,
        "renames": {
            "vehicles": vehicles_renames,
            "sprint": sprint_renames,
        },
    }


def write_asset_bundle(repls: Dict[str, Dict[str, bytes]], out_dir: str,
                       templates: TemplateBundle) -> None:
    os.makedirs(out_dir, exist_ok=True)
    for group, mapping in repls.items():
        if group == "renames":
            continue
        for name, data in mapping.items():
            rel = name.replace("\\", "/").lstrip("/")
            dest = os.path.join(out_dir, group, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as fh:
                fh.write(data)
    meta = {
        "slot": f"{templates.mfr}/{templates.car}",
        "templates": templates.extra_info,
        "generated": {g: {n: len(d) for n, d in m.items()} for g, m in repls.items()},
    }
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Convert NR2003 .cup.car to NASCAR 09 slot assets")
    ap.add_argument("--zip", default=DEFAULT_ZIP, help="PCRS2006.zip or cars directory")
    ap.add_argument("--car", default=DEFAULT_CAR, help="car file/stem (default mcq.cup.car)")
    ap.add_argument("--slot", default=DEFAULT_SLOT, help="target slot MFR/CAR (default FORD/99)")
    ap.add_argument("--iso", default=None, help="NASCAR 09 ISO (read-only template source)")
    ap.add_argument("--extracted-dir", default=None, help="extracted root files folder")
    ap.add_argument("--out", required=True, help="output asset bundle directory")
    args = ap.parse_args(argv)

    try:
        if not args.iso and not args.extracted_dir:
            args.iso = iso_extract.DEFAULT_ISO
        print(f"resolving templates for slot {args.slot} ...")
        templates = load_slot_templates_from_source(
            args.slot, iso_path=args.iso, extracted_dir=args.extracted_dir)
        car = load_car(args.zip, args.car)
        repls = build_slot_assets(car, templates)
        write_asset_bundle(repls, args.out, templates)
        total = sum(len(d) for m in repls.values() for d in m.values())
        print(f"wrote {sum(len(m) for m in repls.values())} asset files ({total:,} bytes) to {args.out}")
        return 0
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
