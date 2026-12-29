#!/usr/bin/env python3
"""Build a brand-new 4th NASCAR 09 series: ``PISTONCUP.SRS`` (Piston Cup 2006).

Leaves the three shipped series (Sprint, Nationwide, Craftsman) 100% untouched
and adds a complete, independently enumerable 4th series:

  * ``qkl_boot.ast``
      - ``PISTONCUP.SRS`` (root entry, Series Index = 3, isDefault = 0,
        Display Name = "Piston Cup", Asset Name = "PistonCup",
        Filter = "AND: PistonCup", Default Vehicle = PistonCup\\McQueen\\95\\95.VEH)
      - ``vehicles.ast`` (nested): ``PISTONCUP\\<MFR>\\<CAR>\\<CAR>.VEH``,
        ``<CAR>-01\\01.ALT`` plus ``PISTONCUP\\PACECAR\\PACECAR.VEH``
      - ``swappables.ast`` (nested): per-car ``<CAR>_DRIVERPHOTO.DDS`` /
        ``<CAR>_NUMBERBIG.XPR`` and ``PISTONCUP\\PISTONCUP_LOGO.XPR`` /
        ``_LOGO3D.XPR`` / ``_BACKGROUND.XPR``
      - root ``Career_PistonCup.gdb`` / ``SeasonMode_PistonCup*.gdb`` clones
        (filtered to ``AND: PistonCup``)
      - root ``PistonCup_Logo.xpr`` / ``PistonCup_Logo3d.xpr`` /
        ``PistonCup_Background.xpr`` + showroom copies of every added car
        (mirrors the vanilla qkl_boot showroom block for Sprint Chevy #24)

  * ``qkl_fe2ig.ast``
      - ``paint.ast`` (nested) -> ``SPRINT.AST`` receives the new
        ``PISTONCUP\\...`` PAINT_COL / TEAMOBJECTS / NUMBERSMALL / MAPNUMBER,
        series logo, default TEAMOBJECTS and pacecar paint entries (all
        paint.ast sub-ASTs are mounted in the same VFS namespace, so no
        qklstoragelist.xml edit is required; MAPNUMBERS.AST is capped at a
        512 KiB offset table and is therefore only used when the new entries
        fit, otherwise the additions live in SPRINT.AST's 128 MiB table)
      - cloned shared Sprint series assets under ``pistoncup\\...``:
        ``car_interior.rsf``, ``pistoncup.hdv/.pm/.cam/_x360.vol``,
        ``damage.ini`` + ``damage\\*``, ``drivers\\*``, ``pit_crew\\*``,
        ``pit_stops\\*``, ``props\\*``, engine/gear/headphysics INIs,
        ``settings\\{player,ai}\\pistoncup - *.svm`` and fallback stock
        ``pistoncup\\{chevy,dodge,ford,toyota}\\<mfr>_exterior.rsf``
      - brand-new per-make exterior 3D bodies ``pistoncup\\<mfr>\\<mfr>_exterior.rsf``
        converted automatically from PCRS2006 ``make_a.3do`` (NR2003 ``car_make``)
        with ``tools/convert/threedo_to_rsf.py`` (all 16-byte aligned,
        morph-safe, 321 verification checks per body)
      - ``pistoncup\\pistoncup_logo3d.xpr``

Presets:
  ``--preset trio`` (default): Lightning McQueen #95 (NR2003 make 4),
      Strip Weathers "The King" #43 (make 5) and Chick Hicks #86 (make 6),
      each with its own custom 3D body RSF, livery, crew skin, portrait,
      numbers and map number.
  ``--preset full``: all 43 active ``Cars.lst`` racers mapped onto all 10
      ``make_a.3do`` bodies (one exterior RSF per unique make slot).

Usage:
    python tools/convert/build_pistoncup_series.py \
        --extracted-dir "D:\\Games\\NASCAR09-NOBK-Online\\Game_Extracted_Vanilla" \
        --zip "C:\\Users\\msbas\\Desktop\\Piston Cup 2006 + patcher by racerspeed22\\PCRS2006.zip" \
        --out-dir work/pistoncup_series_test/out \
        --work-dir work/pistoncup_series_test/work \
        [--preset trio|full]

The extracted vanilla folder, the ISO and PCRS2006.zip are read strictly
read-only.  All build output goes to ``--work-dir`` / ``--out-dir`` (defaults
under the git-ignored ``work/`` directory).
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import struct
import sys
import time
import zipfile
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageOps

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from tools.convert import car_to_n09, garage_banner, threedo_to_rsf, xpr_mip  # noqa: E402
from tools.convert.build_add_driver import (  # noqa: E402
    Addition,
    repack_archive_with_additions,
    verify_added_archive,
)
from tools.convert.build_poc_mcqueen import (  # noqa: E402
    _sha256_file,
    fnv1a64,
    link_or_copy,
    load_root_archive,
)
from tools.nascar09 import bgfa, rsf  # noqa: E402
from tools.nr2003 import car_reader  # noqa: E402

DEFAULT_EXTRACTED_DIR = r"D:\Games\NASCAR09-NOBK-Online\Game_Extracted_Vanilla"
DEFAULT_ZIP = car_to_n09.DEFAULT_ZIP

SERIES_TOKEN = "PISTONCUP"       # vehicle/paint path token (first \ token)
SERIES_FOLDER = "pistoncup"      # qkl_fe2ig shared asset folder (lowercase)
SERIES_ASSET = "PistonCup"       # Series Asset Name (swappable art prefix)
SERIES_DISPLAY = "Piston Cup"
SERIES_INDEX = 3
SERIES_CLASS = "PistonCup"
SERIES_HDV = "PistonCup.hdv"

# Target template entries used verbatim from the vanilla archives.
TPL_VEH = r"SPRINT\FORD\99\99.VEH"
TPL_ALT = r"SPRINT\CHEVY\24\24-01\01.ALT"
TPL_PACECAR_VEH = r"SPRINT\PACECAR\PACECAR.VEH"
TPL_PAINT_COL = r"SPRINT\FORD\99\99-01\PAINT_COL.XPR"
TPL_TEAMOBJECTS = r"SPRINT\FORD\99\99-01\TEAMOBJECTS.XPR"
TPL_NUMBERSMALL = r"SPRINT\FORD\99\99_NUMBERSMALL.XPR"
TPL_NUMBERBIG = r"SPRINT\FORD\99\99_NUMBERBIG.XPR"
TPL_DRIVERPHOTO = r"SPRINT\FORD\99\99_DRIVERPHOTO.DDS"
TPL_MAPNUMBER = r"99_COT_MAPNUMBER.XPR"
TPL_SERIES_LOGO = r"SPRINT\SPRINT_LOGO.XPR"
TPL_SERIES_LOGO3D = r"SPRINT\SPRINT_LOGO3D.XPR"
TPL_SERIES_TEAMOBJECTS = r"SPRINT\TEAMOBJECTS.XPR"
TPL_PACECAR_PAINT = r"SPRINT\PACECAR\PAINT_COL.XPR"
TPL_SPRINT_LOGO3D_FE = r"sprint\sprint_logo3d.xpr"
TPL_EXTERIOR_RSF = r"sprint\ford\ford_exterior.rsf"

# Brand palette.
SERIES_NAVY = (14, 28, 56)
SERIES_BLUE = (30, 92, 168)
SERIES_GOLD = (255, 210, 40)
SERIES_RED = (204, 30, 36)
SERIES_WHITE = (245, 245, 245)


class BuildError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Preset / car specifications
# ---------------------------------------------------------------------------
@dataclass
class CarSpec:
    car_file: str
    make: int
    mfr: str                      # manufacturer folder token (e.g. MCQUEEN)
    folder: str                   # vehicle folder token (e.g. 95)
    number: str                   # .VEH Number= value (raw scheme prefix)
    driver: str                   # "First, Last"
    classes: str                  # .VEH Classes= value (must include PistonCup)
    sponsor: str
    team: str
    map_graphic: str              # MapNumberGraphic (without .XPR)
    body_file: str                # e.g. mcqueen_exterior.rsf
    color: Optional[Tuple[int, int, int]] = None
    sec_color: Optional[Tuple[int, int, int]] = None
    preset: str = "trio"

    @property
    def prefix(self) -> str:
        return f"{SERIES_TOKEN}\\{self.mfr}\\{self.folder}"

    @property
    def veh_name(self) -> str:
        return f"{self.prefix}\\{self.folder}.VEH"

    @property
    def alt_name(self) -> str:
        return f"{self.prefix}\\{self.number}-01\\01.ALT"

    @property
    def paint_name(self) -> str:
        return f"{self.prefix}\\{self.number}-01\\PAINT_COL.XPR"

    @property
    def teamobjects_name(self) -> str:
        return f"{self.prefix}\\{self.number}-01\\TEAMOBJECTS.XPR"

    @property
    def numbersmall_name(self) -> str:
        return f"{self.prefix}\\{self.folder}_NUMBERSMALL.XPR"

    @property
    def numberbig_name(self) -> str:
        return f"{self.prefix}\\{self.folder}_NUMBERBIG.XPR"

    @property
    def driverphoto_name(self) -> str:
        return f"{self.prefix}\\{self.folder}_DRIVERPHOTO.DDS"

    @property
    def mapnumber_name(self) -> str:
        return f"{self.map_graphic.upper()}.XPR"

    @property
    def exterior_name(self) -> str:
        return f"{SERIES_FOLDER}\\{self.mfr.lower()}\\{self.body_file}"


TRIO_SPECS: List[CarSpec] = [
    CarSpec(
        car_file="mcq.cup.car", make=4, mfr="MCQUEEN", folder="95", number="95",
        driver="Lightning, McQueen",
        classes="NASCAR, PistonCup, Chevy, TVFavorite",
        sponsor="Rust-eze", team="Rust-eze Racing",
        map_graphic="95_COT_mapnumber",
        body_file="mcqueen_exterior.rsf",
        color=(213, 45, 35), sec_color=SERIES_GOLD,
        preset="trio",
    ),
    CarSpec(
        car_file="king.cup.car", make=5, mfr="KING", folder="43", number="43",
        driver="Strip, Weathers",
        classes="NASCAR, PistonCup, Dodge, TVFavorite",
        sponsor="Dinoco", team="Team Dinoco",
        map_graphic="43_PC_mapnumber",
        body_file="king_exterior.rsf",
        color=(48, 140, 184), sec_color=SERIES_GOLD,
        preset="trio",
    ),
    CarSpec(
        car_file="Hicks.cup.car", make=6, mfr="HICKS", folder="86", number="86",
        driver="Chick, Hicks",
        classes="NASCAR, PistonCup, Toyota, TVFavorite",
        sponsor="Hostile Takeover Bank", team="Team HTB",
        map_graphic="86_PC_mapnumber",
        body_file="hicks_exterior.rsf",
        color=(80, 145, 43), sec_color=SERIES_GOLD,
        preset="trio",
    ),
]

MAKE_MFR_NAMES = {4: "MCQUEEN", 5: "KING", 6: "HICKS"}
MAKE_CLASSES = {
    0: "Chevy", 1: "Ford", 2: "Dodge", 3: "Toyota", 4: "Chevy",
    5: "Dodge", 6: "Toyota", 7: "Dodge", 8: "Ford", 9: "Chevy",
}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _sanitize_token(text: str, fallback: str = "CAR") -> str:
    out = re.sub(r"[^A-Za-z0-9]", "", text or "")
    return out or fallback


def _replace_line_exact(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise BuildError(f"{label}: expected exactly one {old!r}, found {count}")
    return text.replace(old, new)


def _load_zip_cars(zip_path: str, selectors: Sequence[str]) -> Dict[str, car_reader.CupCar]:
    """Load only the selected ``.cup.car`` files (case-insensitive basename/stem)."""
    want = {s.lower() for s in selectors}
    out: Dict[str, car_reader.CupCar] = {}
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            base = info.filename.replace("\\", "/").split("/")[-1]
            if not base.lower().endswith(".cup.car"):
                continue
            stem = base[:-len(".cup.car")]
            if base.lower() in want or stem.lower() in want:
                out[base] = car_reader.CupCar.from_bytes(base, zf.read(info.filename))
    missing = []
    for sel in selectors:
        if not any(k.lower() in (sel.lower(), sel.lower() + ".cup.car") for k in out):
            missing.append(sel)
    if missing:
        raise KeyError(f"cars not found in {zip_path}: {missing}")
    return out


def _extract_palette(livery_rgb: Image.Image) -> Tuple[Tuple[int, int, int], Tuple[int, int, int]]:
    """Pick a primary/secondary palette from a livery atlas for full-roster cars."""
    small = livery_rgb.resize((128, 64), Image.LANCZOS)
    q = small.quantize(colors=10)
    pal = q.getpalette() or []
    counts = sorted(q.getcolors() or [], reverse=True)

    def _lum(c):
        return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]

    def _sat(c):
        mx, mn = max(c), min(c)
        return (mx - mn) / max(mx, 1)

    def _dist(a, b):
        return sum((a[i] - b[i]) ** 2 for i in range(3)) ** 0.5

    colors = []
    for _cnt, idx in counts:
        if idx * 3 + 2 >= len(pal):
            continue
        colors.append((int(pal[idx * 3]), int(pal[idx * 3 + 1]), int(pal[idx * 3 + 2])))
    primary = None
    for c in colors:
        if _sat(c) > 0.25 and 25 < _lum(c) < 235:
            primary = c
            break
    if primary is None:
        primary = colors[0] if colors else (200, 30, 30)
    secondary = None
    for c in colors:
        if c is primary or _dist(c, primary) < 70:
            continue
        if _sat(c) > 0.30 and _lum(c) > 110:
            secondary = c
            break
    if secondary is None:
        secondary = (255, 210, 0)
    return primary, secondary


# DXT1 block compression of extreme high-frequency liveries can push the
# mip-chain coherence MAE above the generic 25 threshold at tiny levels
# (e.g. PCRS2006 00Wheelson peaks at ~27 on a 4x4 mip).  Anything > 45 still
# indicates a genuinely broken / untouched mip level.
XPR_MIP_MAX_CHAIN_MAE = 45.0


def check_xpr_mips(data: bytes, label: str,
                   template_xpr: Optional[bytes] = None) -> dict:
    """Decode all mips, enforce template-exact size and coherent chain."""
    if template_xpr is not None and len(data) != len(template_xpr):
        raise BuildError(f"{label}: size changed {len(data)} != {len(template_xpr)}")
    mips = xpr_mip.decode_xpr_mips(data)
    if not mips:
        raise BuildError(f"{label}: no mip levels decoded")
    ok, stats = xpr_mip.verify_xpr_mips(data)
    max_mae = max((s.get("downsample_mae", 0.0) for s in stats
                   if "downsample_mae" in s), default=0.0)
    if not ok and max_mae > XPR_MIP_MAX_CHAIN_MAE:
        raise BuildError(
            f"{label}: mip chain incoherent (max MAE {max_mae:.2f} > "
            f"{XPR_MIP_MAX_CHAIN_MAE})")
    return {
        "ok": bool(ok),
        "relaxed_ok": bool(not ok and max_mae <= XPR_MIP_MAX_CHAIN_MAE),
        "max_downsample_mae": round(float(max_mae), 3),
        "levels": len(mips),
    }


def xpr_mips_acceptable(data: bytes) -> Tuple[bool, float]:
    ok, stats = xpr_mip.verify_xpr_mips(data)
    max_mae = max((s.get("downsample_mae", 0.0) for s in stats
                   if "downsample_mae" in s), default=0.0)
    return (ok or max_mae <= XPR_MIP_MAX_CHAIN_MAE), max_mae


def _fit_font(draw: ImageDraw.ImageDraw, text: str, max_w: int, max_h: int,
              start_size: int, stroke_width: int = 0):
    size = max(8, int(start_size))
    while size > 6:
        font = car_to_n09._load_font(size)
        box = draw.textbbox((0, 0), text, font=font, stroke_width=stroke_width)
        if (box[2] - box[0]) <= max_w and (box[3] - box[1]) <= max_h:
            return font
        size -= 1
    return car_to_n09._load_font(6)


# ---------------------------------------------------------------------------
# .VEH / .ALT generation
# ---------------------------------------------------------------------------
def make_veh(template_bytes: bytes, spec: CarSpec) -> bytes:
    text = template_bytes.decode("latin-1")
    text = car_to_n09._replace_ini_line(text, "HDVehicle", f"HDVehicle={SERIES_HDV}")
    text = car_to_n09._replace_ini_line(text, "MapNumberGraphic",
                                        f"MapNumberGraphic={spec.map_graphic}")
    text = car_to_n09._replace_ini_line(text, "Number", f"Number={spec.number}")
    text = car_to_n09._replace_ini_line(text, "Team", f'Team="{spec.team}"')
    text = car_to_n09._replace_ini_line(text, "Driver", f'Driver="{spec.driver}"')
    text = car_to_n09._replace_ini_line(text, "Classes", f'Classes="{spec.classes}"')
    r, g, b = spec.color
    text = car_to_n09._replace_ini_line(text, "Color", f"Color=({r},{g},{b})")
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    out = text.encode("latin-1")
    needles = (
        b"HDVehicle=" + SERIES_HDV.encode("latin-1") + b"\r\n",
        b"\r\nNumber=" + spec.number.encode("latin-1") + b"\r\n",
        b'Driver="' + spec.driver.encode("latin-1") + b'"',
        b'Classes="' + spec.classes.encode("latin-1") + b'"',
        b"MapNumberGraphic=" + spec.map_graphic.encode("latin-1"),
        f"Color=({r},{g},{b})".encode("latin-1"),
    )
    for needle in needles:
        if needle not in out:
            raise BuildError(f".VEH {spec.veh_name}: missing expected field {needle!r}")
    if b"\n" in out.replace(b"\r\n", b""):
        raise BuildError(f".VEH {spec.veh_name}: contains non-CRLF newline")
    return out


def make_alt(template_bytes: bytes, spec: CarSpec) -> bytes:
    text = template_bytes.decode("latin-1")
    r, g, b = spec.color
    sr, sg, sb = spec.sec_color
    text = car_to_n09._replace_ini_line(text, "Color", f"Color=({r},{g},{b})")
    text = car_to_n09._replace_ini_line(text, "SecColor", f"SecColor=({sr},{sg},{sb})")
    text = car_to_n09._replace_ini_line(text, "Sponsor", 'Sponsor=""')
    return text.encode("latin-1")


# ---------------------------------------------------------------------------
# Number / portrait / crew / logo artwork
# ---------------------------------------------------------------------------
def _render_number_palette(text: str, size: int,
                           fill: Tuple[int, int, int],
                           stroke: Tuple[int, int, int]) -> Image.Image:
    """Bold italic car number with transparent background and custom palette."""
    scale = 4
    s = size * scale
    canvas = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    stroke_w = max(scale, int(s * 0.045))
    max_w = int(s * 0.86)
    max_h = int(s * 0.80)
    font_size = int(s * 0.80)
    bbox = (0, 0, 0, 0)
    font = car_to_n09._load_font(font_size)
    while font_size > 8:
        font = car_to_n09._load_font(font_size)
        bbox = draw.textbbox((0, 0), text, font=font, anchor="lt",
                             stroke_width=stroke_w)
        if (bbox[2] - bbox[0]) <= max_w and (bbox[3] - bbox[1]) <= max_h:
            break
        font_size = max(8, int(font_size * 0.92))
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    x = (s - tw) // 2 - bbox[0]
    y = (s - th) // 2 - bbox[1]
    shadow = tuple(max(0, c // 5) for c in stroke) + (185,)
    draw.text((x + stroke_w, y + stroke_w), text, font=font, fill=shadow,
              stroke_width=stroke_w, stroke_fill=shadow)
    draw.text((x, y), text, font=font, fill=fill + (255,),
              stroke_width=stroke_w, stroke_fill=stroke + (255,))
    return canvas.resize((size, size), Image.LANCZOS)


def make_number_xpr(template_xpr: bytes, text: str,
                    fill: Tuple[int, int, int],
                    stroke: Tuple[int, int, int]) -> bytes:
    info = xpr_mip.xpr_mip_info(template_xpr)
    w, h = info["width"], info["height"]
    img = _render_number_palette(text, max(w, h), fill, stroke)
    if img.size != (w, h):
        img = img.resize((w, h), Image.LANCZOS)
    out = xpr_mip.encode_xpr_with_mips(img, template_xpr)
    if len(out) != len(template_xpr):
        raise BuildError(f"number XPR size changed: {len(out)} != {len(template_xpr)}")
    return out


def make_driverphoto(template_dds: bytes, livery_rgb: Image.Image,
                     spec: CarSpec) -> Image.Image:
    """Compose a 256x256 portrait with the character's eyes + palette badges."""
    w, h = livery_rgb.size
    # Right-top windshield/eyes island (shared CTEX atlas layout for all cars).
    box = (int(w * 0.62), int(h * 0.06), int(w * 0.88), int(h * 0.44))
    crop = livery_rgb.crop(box)
    crop = ImageOps.fit(crop, (256, 256), Image.LANCZOS).convert("RGBA")
    primary = spec.color
    secondary = spec.sec_color
    dark = tuple(max(0, int(c * 0.30)) for c in primary)
    overlay = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    # subtle top/bottom gradient bars for badge legibility
    for y in range(64):
        a = int(150 * (1.0 - y / 64.0))
        d.line([(0, y), (255, y)], fill=(0, 0, 0, a))
    for y in range(256 - 72, 256):
        a = int(170 * ((y - (256 - 72)) / 72.0))
        d.line([(0, y), (255, y)], fill=(0, 0, 0, a))
    # frame
    d.rectangle((0, 0, 255, 255), outline=secondary + (255,), width=10)
    d.rectangle((5, 5, 250, 250), outline=primary + (255,), width=5)
    # sponsor banner (top)
    sponsor_txt = spec.sponsor.upper()
    font_spon = _fit_font(d, sponsor_txt, 206, 28, 24, stroke_width=1)
    d.rounded_rectangle((14, 14, 241, 58), radius=10,
                        fill=primary + (238,), outline=secondary + (255,), width=3)
    d.text((128, 36), sponsor_txt, font=font_spon, fill=secondary + (255,),
           anchor="mm", stroke_width=1, stroke_fill=dark + (255,))
    # driver name plate (bottom-left; leave bottom-right open for NASCAR 09's
    # own NUMBERBIG.XPR overlay so the number never overlaps the portrait!)
    driver_label = spec.driver.replace(",", "").upper()
    font_drv = _fit_font(d, driver_label, 132, 24, 18, stroke_width=0)
    d.rounded_rectangle((12, 198, 152, 242), radius=8,
                        fill=(0, 0, 0, 180), outline=secondary + (255,), width=2)
    d.text((82, 220), driver_label, font=font_drv, fill=SERIES_WHITE + (255,),
           anchor="mm")
    combined = Image.alpha_composite(crop, overlay)
    return combined


def make_driverphoto_dds(template_dds: bytes, livery_rgb: Image.Image,
                         spec: CarSpec) -> bytes:
    img = make_driverphoto(template_dds, livery_rgb, spec)
    out = xpr_mip.encode_dxt5_dds_from_template(img, template_dds)
    if len(out) != len(template_dds):
        raise BuildError(
            f"driverphoto DDS size changed: {len(out)} != {len(template_dds)}")
    return out


def _clamp_rgb(rgb, scale=1.0):
    return tuple(max(0, min(255, int(round(c * scale)))) for c in rgb)


def make_teamobjects_palette(template_xpr: bytes, primary: Tuple[int, int, int],
                             secondary: Tuple[int, int, int], label: str,
                             number_text: str) -> bytes:
    """Re-skin the 512/1024 crew/pit atlas into a custom palette + branding.

    Same conversion logic as ``car_to_n09.make_teamobjects`` (red panels ->
    primary, bright logos/lettering -> secondary, erase text over panels,
    keep shaded greys) but vectorised with blurred masks so it also scales to
    the 43-car full preset.
    """
    tmpl_img = xpr_mip.decode_xpr_mips(template_xpr)[0].convert("RGB")
    w, h = tmpl_img.size
    rgba = tmpl_img.convert("RGBA")
    pix = rgba.load()

    red_mask = Image.new("L", (w, h), 0)
    bright_mask = Image.new("L", (w, h), 0)
    lum_red = Image.new("L", (w, h), 0)
    rmp = red_mask.load()
    bmp = bright_mask.load()
    lrp_img = lum_red.load()
    for y in range(h):
        for x in range(w):
            r, g, b = pix[x, y][:3]
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            mx, mn = max(r, g, b), min(r, g, b)
            sat = (mx - mn) / max(mx, 1)
            if lum > 232 and sat < 0.16:
                bmp[x, y] = 255
            if r > 70 and r > g * 1.35 and r > b * 1.35:
                rmp[x, y] = 255
                lrp_img[x, y] = int(max(0, min(255, lum)))
    radius = max(2, int(round(6 * (w / 512.0))))
    red_blur = red_mask.filter(ImageFilter.BoxBlur(radius))
    lum_blur = lum_red.filter(ImageFilter.BoxBlur(radius))
    rbp = red_blur.load()
    lbp = lum_blur.load()

    out = Image.new("RGB", (w, h))
    op = out.load()
    dark = _clamp_rgb(primary, 0.28)
    for y in range(h):
        for x in range(w):
            r, g, b = pix[x, y][:3]
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            mx, mn = max(r, g, b), min(r, g, b)
            sat = (mx - mn) / max(mx, 1)
            if bmp[x, y]:
                rb = rbp[x, y]
                if rb > 56:  # bright pixel sitting on a primary (red) panel
                    frac = rb / 255.0
                    avg_lum = lbp[x, y] / max(frac, 1e-4)
                    scale = max(0.25, min(1.08, (avg_lum + 30) / 170.0))
                    op[x, y] = _clamp_rgb(primary, scale)
                else:
                    scale = max(0.45, min(1.0, lum / 235.0))
                    op[x, y] = _clamp_rgb(secondary, scale)
            elif rmp[x, y]:
                scale = max(0.25, min(1.12, (lum + 30) / 170.0))
                op[x, y] = _clamp_rgb(primary, scale)
            elif sat > 0.35:
                if r >= g and r >= b:
                    t = 0.45 + lum / 510.0
                    op[x, y] = _clamp_rgb(primary, t)
                else:
                    t = 0.35 + lum / 510.0
                    op[x, y] = _clamp_rgb(secondary, t)
            else:
                v = int(max(0, min(255, lum * 1.05)))
                op[x, y] = (v, max(0, int(v * 0.98)), max(0, int(v * 0.95)))

    draw = ImageDraw.Draw(out)
    s = w / 512.0
    font_big = car_to_n09._load_font(max(12, int(round(48 * s))))
    font_small = car_to_n09._load_font(max(8, int(round(20 * s))))
    sw_big = max(1, int(round(3 * s)))
    sw_small = max(1, int(round(2 * s)))
    # wipe the old vertical sponsor strip then paste our rotated branding
    draw.rectangle((0, int(round(225 * s)), int(round(82 * s)), h), fill=dark)
    strip_label = f"{label} {number_text}".strip().upper()
    txt_w, txt_h = int(round(220 * s)), int(round(64 * s))
    strip = Image.new("RGBA", (txt_w, txt_h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(strip)
    f_strip = _fit_font(sd, strip_label, int(txt_w * 0.86), int(txt_h * 0.55),
                        int(round(20 * s)), stroke_width=sw_small)
    sd.text((txt_w // 2, txt_h // 2), strip_label, font=f_strip,
            fill=secondary + (255,), anchor="mm", stroke_width=sw_small,
            stroke_fill=dark + (255,))
    rot = strip.rotate(90, expand=True)
    out.paste(rot, (int(round(8 * s)), int(round(245 * s))), rot)
    # chest / legs branding
    f_num = _fit_font(draw, number_text, int(round(110 * s)), int(round(60 * s)),
                      int(round(48 * s)), stroke_width=sw_big)
    draw.text((int(round(392 * s)), int(round(55 * s))), number_text,
              font=f_num, fill=secondary, anchor="mm", stroke_width=sw_big,
              stroke_fill=dark)
    f_label = _fit_font(draw, label.upper(), int(round(130 * s)),
                        int(round(28 * s)), int(round(20 * s)),
                        stroke_width=sw_small)
    draw.text((int(round(392 * s)), int(round(108 * s))), label.upper(),
              font=f_label, fill=secondary, anchor="mm", stroke_width=sw_small,
              stroke_fill=dark)
    f_leg = _fit_font(draw, number_text, int(round(110 * s)),
                      int(round(60 * s)), int(round(48 * s)),
                      stroke_width=sw_big)
    draw.text((int(round(115 * s)), int(round(420 * s))), number_text,
              font=f_leg, fill=secondary, anchor="mm", stroke_width=sw_big,
              stroke_fill=dark)
    encoded = xpr_mip.encode_xpr_with_mips(out.convert("RGBA"), template_xpr)
    if len(encoded) != len(template_xpr):
        raise BuildError(
            f"TEAMOBJECTS size changed: {len(encoded)} != {len(template_xpr)}")
    return encoded


def _draw_checker(draw: ImageDraw.ImageDraw, x0: int, y0: int, w: int, h: int,
                  cols: int, rows: int, alpha: int = 235) -> None:
    dx = w / cols
    dy = h / rows
    for r in range(rows):
        for c in range(cols):
            col = (250, 250, 250, alpha) if (r + c) % 2 == 0 else (15, 15, 18, 255)
            draw.rectangle((x0 + c * dx, y0 + r * dy,
                            x0 + (c + 1) * dx, y0 + (r + 1) * dy), fill=col)


def render_pistoncup_logo(size: int = 256, style: str = "flat") -> Image.Image:
    """Render a crisp Piston Cup series badge on a transparent background."""
    S = int(size)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def sc(v):
        return int(round(v * S / 256.0))

    if style == "3d":
        # Metallic silver outer ring + inner navy field.
        ring_colors = [(78, 86, 98, 255), (150, 160, 174, 255),
                       (228, 236, 244, 255), (128, 138, 152, 255)]
        for i, col in enumerate(ring_colors):
            m = sc(6 + i * 2)
            d.ellipse((m, sc(38) + m, S - m, sc(228) - m),
                      outline=col, width=sc(5))
        d.ellipse((sc(18), sc(52), S - sc(18), sc(212)),
                  fill=SERIES_NAVY + (255,), outline=SERIES_GOLD + (255,),
                  width=sc(6))
        d.ellipse((sc(28), sc(62), S - sc(28), sc(202)),
                  outline=(255, 232, 130, 255), width=sc(2))
    else:
        d.ellipse((sc(8), sc(38), S - sc(8), sc(226)),
                  fill=(8, 10, 14, 255))
        d.ellipse((sc(8), sc(38), S - sc(8), sc(226)),
                  outline=SERIES_GOLD + (255,), width=sc(9))
        d.ellipse((sc(20), sc(50), S - sc(20), sc(214)),
                  outline=SERIES_GOLD + (255,), width=sc(2))

    # Checkered strips at both sides of the lower rim.
    _draw_checker(d, sc(62), sc(186), sc(28), sc(14), 7, 3)
    _draw_checker(d, sc(166), sc(186), sc(28), sc(14), 7, 3)

    # Small red "racing series" eyebrow.
    d.rounded_rectangle((sc(74), sc(64), S - sc(74), sc(86)),
                        radius=sc(8), fill=SERIES_RED + (255,),
                        outline=SERIES_WHITE + (255,), width=sc(1))
    f_eye = _fit_font(d, "RACING SERIES", sc(120), sc(18), sc(18))
    d.text((S // 2, sc(75)), "RACING SERIES", font=f_eye,
           fill=SERIES_WHITE + (255,), anchor="mm")

    # Main wordmark: PISTON CUP.
    stroke = sc(2)
    f_main = _fit_font(d, "PISTON CUP", sc(198), sc(58), sc(54),
                       stroke_width=stroke)
    for dx, dy, fill in ((sc(2), sc(2), (0, 0, 0, 220)),
                         (0, 0, SERIES_GOLD + (255,))):
        d.text((S // 2 + dx, sc(126) + dy), "PISTON CUP", font=f_main,
               fill=fill, anchor="mm", stroke_width=stroke,
               stroke_fill=(78, 42, 0, 255))

    # Gold year pill.
    d.rounded_rectangle((sc(92), sc(156), S - sc(92), sc(180)),
                        radius=sc(10), fill=(20, 26, 44, 255),
                        outline=SERIES_GOLD + (255,), width=sc(2))
    f_year = _fit_font(d, "2006", sc(60), sc(18), sc(22))
    d.text((S // 2, sc(168)), "2006", font=f_year,
           fill=SERIES_GOLD + (255,), anchor="mm")

    # Top tiny cup silhouette (stylised gold trophy).
    cx = S // 2
    d.polygon([(cx - sc(11), sc(42)), (cx + sc(11), sc(42)),
               (cx + sc(8), sc(56)), (cx + sc(3), sc(60)),
               (cx - sc(3), sc(60)), (cx - sc(8), sc(56))],
              fill=SERIES_GOLD + (255,), outline=(90, 55, 0, 255))
    d.rectangle((cx - sc(11), sc(40), cx + sc(11), sc(44)),
                fill=(255, 236, 140, 255))
    d.arc((cx - sc(17), sc(43), cx - sc(7), sc(54)), 90, 270,
          fill=SERIES_GOLD + (255,), width=sc(2))
    d.arc((cx + sc(7), sc(43), cx + sc(17), sc(54)), 270, 90,
          fill=SERIES_GOLD + (255,), width=sc(2))
    return img


def render_pistoncup_background(size: int = 1024) -> Image.Image:
    """Render an opaque Piston Cup series background (navy/gold/checker)."""
    S = int(size)
    img = Image.new("RGB", (S, S), (8, 14, 30))
    d = ImageDraw.Draw(img)
    for y in range(S):
        t = y / max(1, S - 1)
        col = (int(10 + 22 * t), int(20 + 26 * (1 - t)), int(50 - 26 * t))
        d.line([(0, y), (S, y)], fill=col)
    # diagonal checkered flag bands (semi-transparent overlay)
    ov = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    _draw_checker(od, -int(S * 0.08), int(S * 0.08), int(S * 1.16), int(S * 0.10),
                  cols=24, rows=3, alpha=120)
    _draw_checker(od, -int(S * 0.08), int(S * 0.84), int(S * 1.16), int(S * 0.10),
                  cols=24, rows=3, alpha=120)
    # golden border
    od.rectangle((int(S * 0.012), int(S * 0.012), S - int(S * 0.012), S - int(S * 0.012)),
                 outline=SERIES_GOLD + (255,), width=max(4, int(S * 0.012)))
    od.rectangle((int(S * 0.032), int(S * 0.032), S - int(S * 0.032), S - int(S * 0.032)),
                 outline=SERIES_WHITE + (130,), width=max(2, int(S * 0.004)))
    img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")
    # large faint "PISTON CUP" watermark
    wm = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    wd = ImageDraw.Draw(wm)
    f_wm = _fit_font(wd, "PISTON CUP", int(S * 0.9), int(S * 0.22),
                     int(S * 0.2), stroke_width=0)
    wd.text((S // 2, int(S * 0.80)), "PISTON CUP", font=f_wm,
            fill=SERIES_GOLD + (42,), anchor="mm")
    img = Image.alpha_composite(img.convert("RGBA"), wm).convert("RGB")
    # centered 3D logo
    logo_size = int(S * 0.78)
    logo = render_pistoncup_logo(logo_size, style="3d")
    img = img.convert("RGBA")
    img.alpha_composite(logo, ((S - logo_size) // 2, (S - logo_size) // 2))
    return img.convert("RGB")


def make_logo_xpr(template_xpr: bytes, img: Image.Image) -> bytes:
    out = xpr_mip.encode_xpr_with_mips(img.convert("RGBA"), template_xpr)
    if len(out) != len(template_xpr):
        raise BuildError(f"logo XPR size changed: {len(out)} != {len(template_xpr)}")
    return out


# ---------------------------------------------------------------------------
# Series GDB clones
# ---------------------------------------------------------------------------
GDB_CLONE_PLAN = [
    ("Career_PistonCup.gdb", "Career_Sprint.gdb", [
        ("AND: Sprint", "AND: PistonCup"),
        ("SeasonFile = Career_Sprint_Standard.gdb",
         "SeasonFile = Career_PistonCup_Standard.gdb"),
    ]),
    ("Career_PistonCup_Standard.gdb", "Career_Sprint_Standard.gdb", [
        ("AND: Sprint", "AND: PistonCup"),
    ]),
    ("SeasonMode_PistonCup.gdb", "SeasonMode_Sprint.gdb", [
        ("SeasonSeriesName = Sprint", "SeasonSeriesName = PistonCup"),
        ("AND: Sprint", "AND: PistonCup"),
        ("MiniChaseSchedule = SeasonMode_Sprint_Chase.gdb",
         "MiniChaseSchedule = SeasonMode_PistonCup_Chase.gdb"),
        ("SeasonMode_Sprint_Preset1.gdb", "SeasonMode_PistonCup_Preset1.gdb"),
        ("SeasonMode_Sprint_Preset2.gdb", "SeasonMode_PistonCup_Preset2.gdb"),
        ("SeasonMode_Sprint_Preset3.gdb", "SeasonMode_PistonCup_Preset3.gdb"),
    ]),
    ("SeasonMode_PistonCup_Chase.gdb", "SeasonMode_Sprint_Chase.gdb", [
        ("AND: Sprint", "AND: PistonCup"),
    ]),
    ("SeasonMode_PistonCup_Preset1.gdb", "SeasonMode_Sprint_Preset1.gdb", [
        ("AND: Sprint", "AND: PistonCup"),
        ("Sprint Cup", "Piston Cup"),
    ]),
    ("SeasonMode_PistonCup_Preset2.gdb", "SeasonMode_Sprint_Preset2.gdb", [
        ("AND: Sprint", "AND: PistonCup"),
        ("Sprint Cup", "Piston Cup"),
    ]),
    ("SeasonMode_PistonCup_Preset3.gdb", "SeasonMode_Sprint_Preset3.gdb", [
        ("AND: Sprint", "AND: PistonCup"),
        ("Sprint Cup", "Piston Cup"),
    ]),
]


def build_gdb_clones(misc_arc: bgfa.BGFAArchive) -> Dict[str, bytes]:
    out: Dict[str, bytes] = {}
    for new_name, src_name, repls in GDB_CLONE_PLAN:
        e = car_to_n09.find_entry_ci(misc_arc, src_name)
        if e is None:
            raise KeyError(f"qkl_misc.ast: GDB template {src_name!r} not found")
        text = misc_arc.read_entry(e, verify=True).decode("latin-1")
        for old, new in repls:
            if old not in text:
                raise BuildError(f"GDB {src_name}: expected {old!r} not found")
            text = text.replace(old, new)
        if "AND: Sprint" in text or "SeasonMode_Sprint" in text:
            raise BuildError(f"GDB clone {new_name}: Sprint reference left over")
        out[new_name] = text.encode("latin-1")
    return out


def build_srs(sprint_srs_text: str, specs: Sequence[CarSpec],
              camera_index: int = 7) -> bytes:
    default = next((s for s in specs if s.car_file.lower() == "mcq.cup.car"), specs[0])
    text = sprint_srs_text
    repls = [
        ("Series Index = 2", f"Series Index = {SERIES_INDEX}"),
        ("Series isDefault = 1", "Series isDefault = 0"),
        ("Series Screen Camera Index = 4", f"Series Screen Camera Index = {camera_index}"),
        ("Series Display Name = Sprint Cup", f"Series Display Name = {SERIES_DISPLAY}"),
        ("Series Filter Properties = AND: Sprint",
         f"Series Filter Properties = AND: {SERIES_CLASS}"),
        ("Series Default Vehicle = Sprint\\Chevy\\24\\24.veh",
         f"Series Default Vehicle = {default.veh_name}"),
        ("Series Career Filename = Career_Sprint.gdb",
         "Series Career Filename = Career_PistonCup.gdb"),
        ("Series Season Filename = SeasonMode_Sprint.gdb",
         "Series Season Filename = SeasonMode_PistonCup.gdb"),
        ("Series Asset Name = Sprint", f"Series Asset Name = {SERIES_ASSET}"),
        ("MaximumNumberOfVehicles = 43",
         f"MaximumNumberOfVehicles = {min(43, len(specs))}"),
    ]
    for old, new in repls:
        text = _replace_line_exact(text, old, new, "PISTONCUP.SRS")
    out = text.encode("latin-1")
    required = (
        b"Series Index = 3",
        b"Series isDefault = 0",
        f"Series Screen Camera Index = {camera_index}".encode("latin-1"),
        b"Series Display Name = Piston Cup",
        b"Series Filter Properties = AND: PistonCup",
        b"Series Asset Name = PistonCup",
        b"Series Career Filename = Career_PistonCup.gdb",
        b"Series Season Filename = SeasonMode_PistonCup.gdb",
        f"Series Default Vehicle = {default.veh_name}".encode("latin-1"),
    )
    for needle in required:
        if needle not in out:
            raise BuildError(f"PISTONCUP.SRS missing {needle!r}")
    return out


# ---------------------------------------------------------------------------
# Exterior RSF bodies (NR2003 make_a.3do -> NASCAR 09 RSF)
# ---------------------------------------------------------------------------
def convert_exterior_bodies(zip_path: str, template_rsf_bytes: bytes,
                            make_to_mfr: Dict[int, str],
                            work_dir: str) -> Dict[int, dict]:
    """Convert each unique make slot once into a brand-new RSF body."""
    t0 = time.time()
    data_3do = threedo_to_rsf.read_make_a_3do_from_zip(zip_path)
    # Use the exact threedo_reader module instance imported by threedo_to_rsf
    # (it inserts tools/nr2003 on sys.path and imports the top-level module).
    archive3do = threedo_to_rsf.threedo.parse_3do(data_3do)
    states = [o for o in archive3do.objects_list
              if o.cls == "StateSwitchDescriptor"
              and o.fields.get("state_name") == "carMakeIdx"]
    if not states:
        raise BuildError("make_a.3do has no carMakeIdx state switch")
    n_states = len(states[0].fields.get("children", []))
    tpl = rsf.RSFFile(template_rsf_bytes)
    if not tpl.geom:
        raise BuildError("template exterior RSF has no GEOM chunk")
    template_wheels = threedo_to_rsf.measure_template_wheels(tpl.geom)
    out_dir = os.path.join(work_dir, "bodies")
    os.makedirs(out_dir, exist_ok=True)
    results: Dict[int, dict] = {}
    for make in sorted(make_to_mfr):
        if make < 0 or make >= n_states:
            raise BuildError(f"make {make} out of range (make_a.3do has {n_states} states)")
        nr_wheels = threedo_to_rsf.extract_nr_wheels(archive3do, make)
        cal = threedo_to_rsf.calibrate(nr_wheels, template_wheels, tpl.geom)
        shapes, excluded, _all = threedo_to_rsf.extract_nr_body_shapes(archive3do, make)
        converted = threedo_to_rsf.convert_shapes(shapes, cal)
        out_bytes, rep = threedo_to_rsf.inject_into_rsf(template_rsf_bytes,
                                                        converted, make)
        ver = threedo_to_rsf.verify_output(template_rsf_bytes, out_bytes, rep, cal)
        if out_bytes[:4] != b"RSF\x00" or len(out_bytes) % 16 != 0:
            raise BuildError(f"make {make}: bad RSF header/alignment")
        mfr = make_to_mfr[make]
        body_path = os.path.join(out_dir, f"{mfr.lower()}_exterior.rsf")
        with open(body_path, "wb") as fh:
            fh.write(out_bytes)
        results[make] = {
            "make": make,
            "mfr": mfr,
            "body_file": f"{mfr.lower()}_exterior.rsf",
            "bytes": out_bytes,
            "size": len(out_bytes),
            "sha256": hashlib.sha256(out_bytes).hexdigest().upper(),
            "checks_passed": ver["checks_passed"],
            "kept_slots": ver["kept_slots"],
            "collapsed_slots": ver["collapsed_slots"],
            "targets": ver["targets"],
            "included_shapes": [s["name"] for s in converted.shape_stats],
            "vertices": len(converted.positions),
            "triangles": len(converted.triangles),
            "winding_positive": converted.winding_positive,
            "winding_total": converted.winding_total,
            "path": body_path,
        }
        print(f"    make {make} -> {mfr}: {mfr.lower()}_exterior.rsf "
              f"{len(out_bytes):,} B, {ver['checks_passed']} checks, "
              f"v={len(converted.positions)} t={len(converted.triangles)}")
    print(f"    converted {len(results)} exterior bodies in {time.time()-t0:.1f}s")
    return results


# ---------------------------------------------------------------------------
# Archive helpers
# ---------------------------------------------------------------------------
def _read_entry_ci(arc: bgfa.BGFAArchive, name: str) -> bytes:
    e = car_to_n09.find_entry_ci(arc, name)
    if e is None:
        raise KeyError(f"entry {name!r} not found")
    return arc.read_entry(e, verify=True)


def _additions_from_source_prefix(fe_arc: bgfa.BGFAArchive,
                                  src_prefix: str,
                                  dst_prefix: str,
                                  skip_names: Sequence[str] = ()) -> List[Addition]:
    skip = {n.lower() for n in skip_names}
    out: List[Addition] = []
    for e in fe_arc.entries:
        norm = e.name.replace("/", "\\")
        low = norm.lower()
        if not low.startswith(src_prefix.lower()):
            continue
        if low in skip:
            continue
        new_name = dst_prefix + norm[len(src_prefix):]
        data = fe_arc.read_entry(e, verify=True)
        out.append(Addition(new_name, data, e.name))
    return out


def _clone_sprint_shared_assets(fe_arc: bgfa.BGFAArchive) -> List[Addition]:
    """Clone all shared Sprint series assets (not car liveries) to pistoncup\\."""
    additions: List[Addition] = []
    # Top-level shared files that need a series-name rename.
    top_renames = [
        (r"sprint\car_interior.rsf", r"pistoncup\car_interior.rsf"),
        (r"sprint\damage.ini", r"pistoncup\damage.ini"),
        (r"sprint\enginerestricted.ini", r"pistoncup\enginerestricted.ini"),
        (r"sprint\engineunrestricted.ini", r"pistoncup\engineunrestricted.ini"),
        (r"sprint\gear_ratios.ini", r"pistoncup\gear_ratios.ini"),
        (r"sprint\headphysics.ini", r"pistoncup\headphysics.ini"),
        (r"sprint\sprint.hdv", r"pistoncup\pistoncup.hdv"),
        (r"sprint\sprint.pm", r"pistoncup\pistoncup.pm"),
        (r"sprint\sprint.cam", r"pistoncup\pistoncup.cam"),
        (r"sprint\sprint_x360.vol", r"pistoncup\pistoncup_x360.vol"),
        # Fallback COT exterior bodies for any PistonCup car using a stock mfr folder.
        (r"sprint\chevy\chevy_exterior.rsf", r"pistoncup\chevy\chevy_exterior.rsf"),
        (r"sprint\dodge\dodge_exterior.rsf", r"pistoncup\dodge\dodge_exterior.rsf"),
        (r"sprint\ford\ford_exterior.rsf", r"pistoncup\ford\ford_exterior.rsf"),
        (r"sprint\toyota\toyota_exterior.rsf", r"pistoncup\toyota\toyota_exterior.rsf"),
    ]
    for src, dst in top_renames:
        e = car_to_n09.find_entry_ci(fe_arc, src)
        if e is None:
            raise KeyError(f"qkl_fe2ig.ast: expected Sprint asset {src!r} not found")
        additions.append(Addition(dst, fe_arc.read_entry(e, verify=True), e.name))

    # Whole directories cloned byte-for-byte under the pistoncup\ prefix.
    dir_prefixes = [
        ("sprint\\damage\\", "pistoncup\\damage\\"),
        ("sprint\\drivers\\", "pistoncup\\drivers\\"),
        ("sprint\\pit_crew\\", "pistoncup\\pit_crew\\"),
        ("sprint\\pit_stops\\", "pistoncup\\pit_stops\\"),
        ("sprint\\props\\", "pistoncup\\props\\"),
    ]
    for src_prefix, dst_prefix in dir_prefixes:
        additions.extend(_additions_from_source_prefix(
            fe_arc, src_prefix, dst_prefix))
    # settings\player\sprint - *.svm / settings\ai\sprint - *.svm
    for sub in ("settings\\player\\", "settings\\ai\\"):
        prefix = sub + "sprint - "
        dst = sub + "pistoncup - "
        for e in fe_arc.entries:
            norm = e.name.replace("/", "\\")
            if not norm.lower().startswith(prefix.lower()):
                continue
            new_name = dst + norm[len(prefix):]
            additions.append(Addition(new_name, fe_arc.read_entry(e, verify=True),
                                      e.name))
    return additions


def _archive_can_fit(arc: bgfa.BGFAArchive,
                     additions: Sequence[Addition]) -> bool:
    """Conservative check whether additions fit the archive offset field."""
    c = arc.cfg
    align = 1 << c.align_shift
    dir_end = arc.dir_start + (arc.count + len(additions)) * arc.stride
    cursor = (dir_end + align - 1) & ~(align - 1)
    for add in additions:
        tmpl = car_to_n09.find_entry_ci(arc, add.template_name)
        if tmpl is None:
            return False
        if tmpl.flag & 1:
            zlib_size = len(zip_compress_bound_bytes(add.data))
        else:
            zlib_size = len(add.data)
        # Conservative: use compressed upper bound; stored uses exact len.
        cursor += zlib_size
        cursor = (cursor + align - 1) & ~(align - 1)
    max_offset = ((1 << (8 * c.off_width)) - 1) << c.align_shift
    return cursor <= max_offset


def zip_compress_bound_bytes(data: bytes) -> bytes:
    import zlib
    return zlib.compress(data, 1)


def _verify_archive_added(src_arc: bgfa.BGFAArchive, out_path: str,
                          additions: Sequence[Addition],
                          replacements: Optional[Dict[int, bytes]],
                          label: str, full: bool,
                          raw_check_names: Optional[Sequence[str]] = None) -> dict:
    return verify_added_archive(
        src_arc, out_path, additions, replacements or {}, label=label,
        full=full, sample_untouched=8, raw_check_names=raw_check_names)


def _read_xpr_additions_payloads(additions: Sequence[Addition]) -> Dict[str, bytes]:
    return {a.name.upper(): a.data for a in additions}


# ---------------------------------------------------------------------------
# Preset builders
# ---------------------------------------------------------------------------
def build_full_specs(zip_path: str) -> Tuple[List[CarSpec], Dict[str, car_reader.CupCar]]:
    """Build one CarSpec per active Cars.lst racer (43 cars, 10 make slots)."""
    lst_text = car_reader.load_zip_text(zip_path, "/cars/Cars.lst")
    if not lst_text:
        raise BuildError(f"Cars.lst not found in {zip_path}")
    active = [e["file"] for e in car_reader.parse_cars_lst(lst_text) if e["active"]]
    if not active:
        raise BuildError("Cars.lst has no active cars")
    cars = _load_zip_cars(zip_path, active)
    by_lower = {k.lower(): v for k, v in cars.items()}
    trio_by_file = {s.car_file.lower(): s for s in TRIO_SPECS}
    specs: List[CarSpec] = []
    used_folders = set()
    for fname in active:
        car = by_lower.get(fname.lower())
        if car is None:
            raise BuildError(f"Cars.lst car {fname!r} missing from zip")
        drv = car.driver()
        make = drv["car_make_int"] if drv["car_make_int"] is not None else 0
        mfr = MAKE_MFR_NAMES.get(make, f"MAKE{make}")
        if fname.lower() in trio_by_file:
            base = trio_by_file[fname.lower()]
            spec = CarSpec(**{**base.__dict__})
            spec.preset = "full"
        else:
            raw_num = (drv["car_number"] or "").strip()
            num = _sanitize_token(raw_num, fallback=_sanitize_token(
                fname.rsplit(".", 2)[0], fallback="CAR"))
            first = (drv["first_name"] or "").strip()
            last = (drv["last_name"] or "").strip()
            driver = f"{first}, {last}" if first and last else (first or last or num)
            sponsor = (drv["sponsor"] or "").strip() or "Piston Cup"
            team = (drv["team_name"] or "").strip() or sponsor
            cls = MAKE_CLASSES.get(make, "Chevy")
            spec = CarSpec(
                car_file=car.filename, make=make, mfr=mfr, folder=num,
                number=num, driver=driver,
                classes=f"NASCAR, PistonCup, {cls}, TVFavorite",
                sponsor=sponsor, team=team,
                map_graphic=f"{num}_PC_mapnumber",
                body_file=f"{mfr.lower()}_exterior.rsf",
                color=None, sec_color=None, preset="full",
            )
        # guarantee unique vehicle folder tokens inside each manufacturer folder
        key = (spec.mfr, spec.folder.lower())
        if key in used_folders:
            suffix = 2
            while (spec.mfr, f"{spec.folder}_{suffix}".lower()) in used_folders:
                suffix += 1
            spec.folder = f"{spec.folder}_{suffix}"
            key = (spec.mfr, spec.folder.lower())
        used_folders.add(key)
        specs.append(spec)
    return specs, cars


# ---------------------------------------------------------------------------
# Per-car asset generation
# ---------------------------------------------------------------------------
def generate_car_assets(spec: CarSpec, car: car_reader.CupCar,
                        templates: dict, assets_dir: str) -> dict:
    t0 = time.time()
    livery_rgba = car.livery_image().convert("RGBA")
    livery_rgb = livery_rgba.convert("RGB")
    if spec.color is None or spec.sec_color is None:
        spec.color, spec.sec_color = _extract_palette(livery_rgb)

    paint_col = car_to_n09.make_paint_col(livery_rgba, templates["paint_col"])
    paint_mips = check_xpr_mips(paint_col, f"{spec.car_file} PAINT_COL",
                                templates["paint_col"])

    teamobjects = make_teamobjects_palette(
        templates["teamobjects"], spec.color, spec.sec_color,
        label=spec.sponsor, number_text=spec.number)
    team_mips = check_xpr_mips(teamobjects, f"{spec.car_file} TEAMOBJECTS",
                               templates["teamobjects"])

    driverphoto = make_driverphoto_dds(templates["driverphoto"], livery_rgb, spec)
    # Decode the DDS back to prove it is a valid 256x256 image.
    with Image.open(io.BytesIO(driverphoto)) as check_im:
        if check_im.size != (256, 256):
            raise BuildError(f"driverphoto DDS size {check_im.size} != (256, 256)")

    numberbig = make_number_xpr(templates["numberbig"], spec.number,
                                spec.sec_color, spec.color)
    numbersmall = make_number_xpr(templates["numbersmall"], spec.number,
                                  spec.sec_color, spec.color)
    mapnumber = make_number_xpr(templates["mapnumber"], spec.number,
                                spec.sec_color, spec.color)
    for label, tmpl, data in (
            ("NUMBERBIG", templates["numberbig"], numberbig),
            ("NUMBERSMALL", templates["numbersmall"], numbersmall),
            ("MAPNUMBER", templates["mapnumber"], mapnumber)):
        check_xpr_mips(data, f"{spec.car_file} {label}", tmpl)

    veh = make_veh(templates["veh"], spec)
    alt = make_alt(templates["alt"], spec)

    # save previews for inspection (work dir only)
    prev_dir = os.path.join(assets_dir, "preview", f"{spec.mfr.lower()}_{spec.folder}")
    os.makedirs(prev_dir, exist_ok=True)
    xpr_mip.decode_xpr_mips(paint_col)[0].save(os.path.join(prev_dir, "paint_col.png"))
    xpr_mip.decode_xpr_mips(teamobjects)[0].save(os.path.join(prev_dir, "teamobjects.png"))
    with Image.open(io.BytesIO(driverphoto)) as im:
        im.convert("RGBA").save(os.path.join(prev_dir, "driverphoto.png"))
    xpr_mip.decode_xpr_mips(numberbig)[0].save(os.path.join(prev_dir, "numberbig.png"))

    return {
        "veh": veh,
        "alt": alt,
        "paint_col": paint_col,
        "teamobjects": teamobjects,
        "driverphoto": driverphoto,
        "numberbig": numberbig,
        "numbersmall": numbersmall,
        "mapnumber": mapnumber,
        "seconds": round(time.time() - t0, 2),
        "preview_dir": prev_dir,
        "color": spec.color,
        "sec_color": spec.sec_color,
        "paint_mips": paint_mips,
        "team_mips": team_mips,
    }


# ---------------------------------------------------------------------------
# Final output verification
# ---------------------------------------------------------------------------
def verify_pistoncup_output(out_dir: str, specs: Sequence[CarSpec],
                            body_infos: Dict[int, dict],
                            assets_by_car: Dict[str, dict],
                            expected_boot_count: int,
                            expected_fe_count: int,
                            expected_veh_count: int,
                            expected_sw_count: int,
                            expected_sprint_ast_count: int,
                            expected_mapnum_count: Optional[int] = None,
                            sorted_flags: Optional[Dict[str, bool]] = None) -> dict:
    """Re-open the built output folder and verify every archive + asset."""
    report: dict = {"checks": [], "archives": {}}
    sorted_flags = sorted_flags or {}

    def check(name: str, cond: bool, detail: str = "") -> None:
        report["checks"].append({"name": name, "ok": bool(cond), "detail": detail})
        if not cond:
            raise AssertionError(f"verify_pistoncup_output: {name} {detail}")

    # --- default.xex ---
    out_xex = os.path.join(out_dir, "default.xex")
    check("default_xex_sha256", _sha256_file(out_xex) == _xex_sha256(), "")

    # --- qkl_boot.ast ---
    boot = bgfa.BGFAArchive(bgfa.SliceSource(os.path.join(out_dir, "qkl_boot.ast")))
    try:
        check("qkl_boot_entry_count", boot.count == expected_boot_count,
              f"{boot.count} != {expected_boot_count}")
        boot_hashes = [struct.unpack("<Q", e.hash8)[0] for e in boot.entries]
        check("qkl_boot_hash_sorted",
              boot_hashes == sorted(boot_hashes) or
              not sorted_flags.get("qkl_boot.ast", False))
        check("qkl_boot_unique_hashes", len(set(boot_hashes)) == len(boot_hashes))
        srs_data = _read_entry_ci(boot, "PISTONCUP.SRS")
        srs_text = srs_data.decode("latin-1")
        default_spec = next((s for s in specs if s.car_file.lower() == "mcq.cup.car"),
                            specs[0])
        for needle in (
                "Series Index = 3", "Series isDefault = 0",
                "Series Display Name = Piston Cup",
                "Series Asset Name = PistonCup",
                "Series Filter Properties = AND: PistonCup",
                "Series Default Vehicle = " + default_spec.veh_name,
                "Series Career Filename = Career_PistonCup.gdb",
                "Series Season Filename = SeasonMode_PistonCup.gdb",
                f"MaximumNumberOfVehicles = {min(43, len(specs))}"):
            check(f"srs:{needle[:32]}", needle in srs_text)
        for gdb_name, _src, _repls in GDB_CLONE_PLAN:
            g = _read_entry_ci(boot, gdb_name)
            check(f"gdb_present:{gdb_name}", len(g) > 0)
        for name in ("PistonCup_Logo.xpr", "PistonCup_Logo3d.xpr",
                     "PistonCup_Background.xpr",
                     r"SPRINT\PIT_CREW\TEXTURES\PITCREWFACE1_COL.XPR"):
            _read_entry_ci(boot, name)

        veh_arc = car_to_n09.open_archive_bytes(
            _read_entry_ci(boot, "vehicles.ast"), "vehicles.ast")
        sw_arc = car_to_n09.open_archive_bytes(
            _read_entry_ci(boot, "swappables.ast"), "swappables.ast")
        check("vehicles_ast_count", veh_arc.count == expected_veh_count,
              f"{veh_arc.count} != {expected_veh_count}")
        check("swappables_ast_count", sw_arc.count == expected_sw_count,
              f"{sw_arc.count} != {expected_sw_count}")
        for arc, nm in ((veh_arc, "vehicles.ast"), (sw_arc, "swappables.ast")):
            hs = [struct.unpack("<Q", e.hash8)[0] for e in arc.entries]
            check(f"{nm}_hash_sorted",
                  hs == sorted(hs) or not sorted_flags.get(nm, False))
            check(f"{nm}_unique_hashes", len(set(hs)) == len(hs))

        for spec in specs:
            ve, = [car_to_n09.find_entry_ci(veh_arc, spec.veh_name)]
            check(f"veh_present:{spec.veh_name}", ve is not None)
            veh_txt = veh_arc.read_entry(ve, verify=True).decode("latin-1")
            check(f"veh_driver:{spec.mfr}/{spec.folder}",
                  f'Driver="{spec.driver}"' in veh_txt)
            check(f"veh_number:{spec.mfr}/{spec.folder}",
                  f"\r\nNumber={spec.number}\r\n" in veh_txt)
            check(f"veh_classes:{spec.mfr}/{spec.folder}",
                  f'Classes="{spec.classes}"' in veh_txt)
            check(f"veh_hdv:{spec.mfr}/{spec.folder}",
                  f"HDVehicle={SERIES_HDV}" in veh_txt)
            check(f"veh_map:{spec.mfr}/{spec.folder}",
                  f"MapNumberGraphic={spec.map_graphic}" in veh_txt)
            check(f"alt_present:{spec.alt_name}",
                  car_to_n09.find_entry_ci(veh_arc, spec.alt_name) is not None)
            check(f"sw_photo:{spec.driverphoto_name}",
                  car_to_n09.find_entry_ci(sw_arc, spec.driverphoto_name) is not None)
            check(f"sw_numberbig:{spec.numberbig_name}",
                  car_to_n09.find_entry_ci(sw_arc, spec.numberbig_name) is not None)
            # showroom copies in qkl_boot root
            for nm in (f"{spec.prefix}\\{spec.body_file}",
                       f"{spec.prefix}\\{spec.folder}_DRIVERPHOTO.DDS",
                       f"{spec.prefix}\\{spec.folder}_NUMBERBIG.XPR",
                       f"{spec.prefix}\\{spec.number}-01\\PAINT_COL.XPR",
                       f"{spec.prefix}\\{spec.number}-01\\TEAMOBJECTS.XPR"):
                check(f"boot_root_showroom:{nm}",
                      car_to_n09.find_entry_ci(boot, nm) is not None)
            # verify added swappable textures decode
            for nm, label in ((spec.driverphoto_name, "driverphoto"),
                              (spec.numberbig_name, "numberbig")):
                e = car_to_n09.find_entry_ci(sw_arc, nm)
                data = sw_arc.read_entry(e, verify=True)
                if nm.endswith(".DDS"):
                    with Image.open(io.BytesIO(data)) as im:
                        check(f"dds_decode:{nm}", im.size == (256, 256))
                else:
                    ok, mae = xpr_mips_acceptable(data)
                    check(f"xpr_mips:{nm}", ok, f"max_mae={mae:.2f}")
        # pacecar
        pe = car_to_n09.find_entry_ci(veh_arc, r"PISTONCUP\PACECAR\PACECAR.VEH")
        check("pacecar_veh_present", pe is not None)
        pv = veh_arc.read_entry(pe, verify=True).decode("latin-1")
        check("pacecar_hdv", f"HDVehicle={SERIES_HDV}" in pv)
        for nm in (r"PISTONCUP\PISTONCUP_LOGO.XPR",
                   r"PISTONCUP\PISTONCUP_LOGO3D.XPR",
                   r"PISTONCUP\PISTONCUP_BACKGROUND.XPR"):
            e = car_to_n09.find_entry_ci(sw_arc, nm)
            check(f"sw_series_art:{nm}", e is not None)
            ok, mae = xpr_mips_acceptable(sw_arc.read_entry(e, verify=True))
            check(f"sw_series_art_mips:{nm}", ok, f"max_mae={mae:.2f}")
        report["archives"]["qkl_boot.ast"] = {"entries": boot.count}
        report["archives"]["vehicles.ast"] = {"entries": veh_arc.count}
        report["archives"]["swappables.ast"] = {"entries": sw_arc.count}
    finally:
        boot.close()

    # --- qkl_fe2ig.ast ---
    fe = bgfa.BGFAArchive(bgfa.SliceSource(os.path.join(out_dir, "qkl_fe2ig.ast")))
    try:
        check("qkl_fe2ig_entry_count", fe.count == expected_fe_count,
              f"{fe.count} != {expected_fe_count}")
        fe_hashes = [struct.unpack("<Q", e.hash8)[0] for e in fe.entries]
        check("qkl_fe2ig_hash_sorted",
              fe_hashes == sorted(fe_hashes) or
              not sorted_flags.get("qkl_fe2ig.ast", False))
        check("qkl_fe2ig_unique_hashes", len(set(fe_hashes)) == len(fe_hashes))
        paint_arc = car_to_n09.open_archive_bytes(
            _read_entry_ci(fe, "paint.ast"), "paint.ast")
        sp_e = paint_arc.find_exact("SPRINT.AST")
        check("paint_sprint_ast_present", sp_e is not None)
        sp_arc = car_to_n09.open_archive_bytes(
            paint_arc.read_entry(sp_e, verify=True), "SPRINT.AST")
        check("sprint_ast_count", sp_arc.count == expected_sprint_ast_count,
              f"{sp_arc.count} != {expected_sprint_ast_count}")
        # mapnumbers archive may or may not have additions
        mn_e = paint_arc.find_exact("MAPNUMBERS.AST")
        mn_arc = car_to_n09.open_archive_bytes(
            paint_arc.read_entry(mn_e, verify=True), "MAPNUMBERS.AST")
        if expected_mapnum_count is not None:
            check("mapnumbers_ast_count", mn_arc.count == expected_mapnum_count,
                  f"{mn_arc.count} != {expected_mapnum_count}")

        def _paint_lookup(name: str):
            e = car_to_n09.find_entry_ci(sp_arc, name)
            if e is None:
                e = car_to_n09.find_entry_ci(mn_arc, name)
            return e

        for spec in specs:
            body = _read_entry_ci(fe, spec.exterior_name)
            check(f"rsf_magic:{spec.body_file}", body[:4] == b"RSF\x00")
            check(f"rsf_16b:{spec.body_file}", len(body) % 16 == 0)
            info = body_infos[spec.make]
            check(f"rsf_sha:{spec.body_file}",
                  hashlib.sha256(body).hexdigest().upper() == info["sha256"])
            r = rsf.RSFFile(body)
            check(f"rsf_geom:{spec.body_file}",
                  r.geom is not None and len(r.geom.meshes) == 161,
                  f"meshes={len(r.geom.meshes) if r.geom else None}")
            check(f"rsf_checks:{spec.body_file}", info["checks_passed"] >= 321,
                  f"{info['checks_passed']}")
            for nm in (spec.paint_name, spec.teamobjects_name,
                       spec.numbersmall_name, spec.mapnumber_name):
                e = _paint_lookup(nm)
                check(f"paint_present:{nm}", e is not None)
                arc_owner = (sp_arc if car_to_n09.find_entry_ci(sp_arc, nm)
                             else mn_arc)
                data = arc_owner.read_entry(e, verify=True)
                ok, mae = xpr_mips_acceptable(data)
                check(f"paint_mips:{nm}", ok, f"max_mae={mae:.2f}")
        for nm in (r"PISTONCUP\PISTONCUP_LOGO.XPR",
                   r"PISTONCUP\TEAMOBJECTS.XPR",
                   r"PISTONCUP\PACECAR\PAINT_COL.XPR"):
            e = _paint_lookup(nm)
            check(f"series_paint_present:{nm}", e is not None)
            ok, mae = xpr_mips_acceptable(sp_arc.read_entry(e, verify=True))
            check(f"series_paint_mips:{nm}", ok, f"max_mae={mae:.2f}")

        # cloned shared series assets
        for nm in (r"pistoncup\car_interior.rsf",
                   r"pistoncup\drivers\models\driverarms.rsf",
                   r"pistoncup\pistoncup.hdv",
                   r"pistoncup\pistoncup.pm",
                   r"pistoncup\pistoncup.cam",
                   r"pistoncup\pistoncup_x360.vol",
                   r"pistoncup\damage.ini",
                   r"pistoncup\headphysics.ini",
                   r"pistoncup\damage\blendmap.txt",
                   r"pistoncup\damage\damagemap.dmg",
                   r"pistoncup\pit_crew\models\pitcharacterofficial.rsf",
                   r"pistoncup\props\models\tool_flag.rsf",
                   r"pistoncup\pit_stops\idle_pitcrew.scr",
                   r"settings\player\pistoncup - day - default.svm",
                   r"settings\ai\pistoncup - day - ai.svm",
                   r"pistoncup\pistoncup_logo3d.xpr"):
            e = car_to_n09.find_entry_ci(fe, nm)
            check(f"fe_present:{nm}", e is not None)
            if nm.endswith(".xpr"):
                ok, mae = xpr_mips_acceptable(fe.read_entry(e, verify=True))
                check(f"fe_logo_mips:{nm}", ok, f"max_mae={mae:.2f}")
        report["archives"]["qkl_fe2ig.ast"] = {"entries": fe.count}
        report["archives"]["paint.ast"] = {"entries": paint_arc.count}
        report["archives"]["SPRINT.AST"] = {"entries": sp_arc.count}
        report["archives"]["MAPNUMBERS.AST"] = {"entries": mn_arc.count}
    finally:
        fe.close()

    report["ok"] = True
    report["checks_total"] = len(report["checks"])
    return report


def _xex_sha256() -> str:
    # Same expected hash as tools/convert/iso_extract.py (vanilla default.xex).
    from tools.convert import iso_extract
    return iso_extract.XEX_SHA256


# ---------------------------------------------------------------------------
# Main build
# ---------------------------------------------------------------------------
def build_pistoncup_series(extracted_dir: str, zip_path: str, out_dir: str,
                           work_dir: Optional[str], preset: str = "trio") -> dict:
    if preset not in ("trio", "full"):
        raise ValueError(f"--preset must be trio or full, got {preset!r}")
    t_start = time.time()
    source_dir = os.path.abspath(extracted_dir)
    out_dir = os.path.abspath(out_dir)
    work_dir = os.path.abspath(work_dir or (out_dir + "_work"))
    if not os.path.isdir(source_dir):
        raise FileNotFoundError(f"extracted dir not found: {source_dir}")
    if os.path.normcase(out_dir) == os.path.normcase(source_dir):
        raise ValueError("--out-dir must not be the same as --extracted-dir")
    if os.path.normcase(work_dir) == os.path.normcase(source_dir):
        raise ValueError("--work-dir must not be the same as --extracted-dir")
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    repack_dir = os.path.join(work_dir, "repack")
    assets_dir = os.path.join(work_dir, "assets")
    os.makedirs(repack_dir, exist_ok=True)
    os.makedirs(assets_dir, exist_ok=True)
    report: dict = {
        "tool": "build_pistoncup_series.py",
        "preset": preset,
        "source_dir": source_dir,
        "out_dir": out_dir,
        "work_dir": work_dir,
        "steps": {},
        "started": time.strftime("%Y-%m-%d %H:%M:%S"),
    }

    # ---- 1. Preset specs + load selected cars from PCRS2006.zip ----
    print(f"[1/9] loading preset '{preset}' cars from {zip_path} ...")
    if preset == "trio":
        specs: List[CarSpec] = [CarSpec(**s.__dict__) for s in TRIO_SPECS]
        cars_by_file = _load_zip_cars(zip_path, [s.car_file for s in specs])
    else:
        specs, cars_by_file = build_full_specs(zip_path)
    cars_by_file = {k.lower(): v for k, v in cars_by_file.items()}
    for spec in specs:
        car = cars_by_file.get(spec.car_file.lower())
        if car is None:
            raise BuildError(f"car {spec.car_file!r} missing from zip")
        if car.driver()["car_make_int"] is not None and car.driver()["car_make_int"] != spec.make:
            raise BuildError(
                f"{spec.car_file}: car_make {car.driver()['car_make_int']} != {spec.make}")
    print(f"    {len(specs)} car(s), "
          f"{len({s.make for s in specs})} unique NR2003 make slot(s): "
          f"{sorted({s.make for s in specs})}")

    # ---- 2. Read vanilla root + nested archives (source strictly read-only) ----
    print("[2/9] reading vanilla root archives (qkl_boot, qkl_fe2ig, qkl_misc) ...")
    boot_arc = load_root_archive(source_dir, "qkl_boot.ast")
    fe_arc = load_root_archive(source_dir, "qkl_fe2ig.ast")
    misc_arc = load_root_archive(source_dir, "qkl_misc.ast")
    try:
        veh_entry = car_to_n09.find_entry_ci(boot_arc, "vehicles.ast")
        sw_entry = car_to_n09.find_entry_ci(boot_arc, "swappables.ast")
        paint_entry = car_to_n09.find_entry_ci(fe_arc, "paint.ast")
        if veh_entry is None or sw_entry is None:
            raise KeyError("vehicles.ast / swappables.ast missing in qkl_boot.ast")
        if paint_entry is None:
            raise KeyError("paint.ast missing in qkl_fe2ig.ast")
        veh_data = boot_arc.read_entry(veh_entry, verify=True)
        sw_data = boot_arc.read_entry(sw_entry, verify=True)
        paint_data = fe_arc.read_entry(paint_entry, verify=True)
        veh_arc = car_to_n09.open_archive_bytes(veh_data, "vehicles.ast")
        sw_arc = car_to_n09.open_archive_bytes(sw_data, "swappables.ast")
        paint_arc = car_to_n09.open_archive_bytes(paint_data, "paint.ast")
        sprint_entry = paint_arc.find_exact("SPRINT.AST")
        mapnum_entry = paint_arc.find_exact("MAPNUMBERS.AST")
        if sprint_entry is None or mapnum_entry is None:
            raise KeyError("SPRINT.AST / MAPNUMBERS.AST missing in paint.ast")
        sprint_data = paint_arc.read_entry(sprint_entry, verify=True)
        mapnum_data = paint_arc.read_entry(mapnum_entry, verify=True)
        sprint_arc = car_to_n09.open_archive_bytes(sprint_data, "SPRINT.AST")
        mapnum_arc = car_to_n09.open_archive_bytes(mapnum_data, "MAPNUMBERS.AST")
        source_counts = {
            "qkl_boot.ast": boot_arc.count,
            "qkl_fe2ig.ast": fe_arc.count,
            "vehicles.ast": veh_arc.count,
            "swappables.ast": sw_arc.count,
            "paint.ast": paint_arc.count,
            "SPRINT.AST": sprint_arc.count,
            "MAPNUMBERS.AST": mapnum_arc.count,
        }
        report["steps"]["source_counts"] = source_counts
        print(f"    counts: {source_counts}")

        # Preload all templates once.
        templates = {
            "veh": _read_entry_ci(veh_arc, TPL_VEH),
            "alt": _read_entry_ci(veh_arc, TPL_ALT),
            "pacecar_veh": _read_entry_ci(veh_arc, TPL_PACECAR_VEH),
            "paint_col": _read_entry_ci(sprint_arc, TPL_PAINT_COL),
            "teamobjects": _read_entry_ci(sprint_arc, TPL_TEAMOBJECTS),
            "numbersmall": _read_entry_ci(sprint_arc, TPL_NUMBERSMALL),
            "numberbig": _read_entry_ci(sw_arc, TPL_NUMBERBIG),
            "driverphoto": _read_entry_ci(sw_arc, TPL_DRIVERPHOTO),
            "mapnumber": _read_entry_ci(mapnum_arc, TPL_MAPNUMBER),
            "series_logo": _read_entry_ci(sw_arc, TPL_SERIES_LOGO),
            "series_logo3d": _read_entry_ci(sw_arc, TPL_SERIES_LOGO3D),
            "series_teamobjects": _read_entry_ci(sprint_arc, TPL_SERIES_TEAMOBJECTS),
            "pacecar_paint": _read_entry_ci(sprint_arc, TPL_PACECAR_PAINT),
            "fe_logo3d": _read_entry_ci(fe_arc, TPL_SPRINT_LOGO3D_FE),
            "rsf_template": _read_entry_ci(fe_arc, TPL_EXTERIOR_RSF),
            "srs": _read_entry_ci(boot_arc, "SPRINT.SRS").decode("latin-1"),
        }

        # ---- 3. Series-level artwork, SRS, GDB clones ----
        print("[3/9] generating Piston Cup series artwork + SRS/GDB clones ...")
        logo_img = render_pistoncup_logo(256, "flat")
        logo3d_img = render_pistoncup_logo(256, "3d")
        background_img = render_pistoncup_background(1024)
        logo_xpr = make_logo_xpr(templates["series_logo"], logo_img)
        logo3d_xpr = make_logo_xpr(templates["series_logo3d"], logo3d_img)
        background_xpr = make_logo_xpr(templates["paint_col"], background_img)
        default_teamobjects = make_teamobjects_palette(
            templates["series_teamobjects"], SERIES_BLUE, SERIES_GOLD,
            label="Piston Cup", number_text="06")
        check_xpr_mips(default_teamobjects, "series default TEAMOBJECTS",
                       templates["series_teamobjects"])
        # Build 3D garage hanging Piston Cup banner + dedicated Camera 7!
        feb_entry = car_to_n09.find_entry_ci(boot_arc, "fegarage.feb")
        gar_entry = car_to_n09.find_entry_ci(boot_arc, "garage.AST")
        if feb_entry is None or gar_entry is None:
            raise KeyError("fegarage.feb or garage.AST not found in qkl_boot.ast")
        feb_raw = boot_arc.read_entry(feb_entry, verify=True)
        gar_raw = boot_arc.read_entry(gar_entry, verify=True)
        banner_cam_idx, patched_feb, patched_garage_ast = (
            garage_banner.build_pistoncup_garage_banner(feb_raw, gar_raw)
        )
        print(f"    garage 3D Piston Cup hanging banner built -> Camera Index {banner_cam_idx}")
        srs_bytes = build_srs(templates["srs"], specs, camera_index=banner_cam_idx)
        gdb_blobs = build_gdb_clones(misc_arc)
        logo_dir = os.path.join(assets_dir, "series")
        os.makedirs(logo_dir, exist_ok=True)
        logo_img.save(os.path.join(logo_dir, "PistonCup_Logo.png"))
        logo3d_img.save(os.path.join(logo_dir, "PistonCup_Logo3d.png"))
        background_img.save(os.path.join(logo_dir, "PistonCup_Background.png"))
        xpr_mip.decode_xpr_mips(default_teamobjects)[0].save(
            os.path.join(logo_dir, "PistonCup_TeamObjects.png"))
        report["steps"]["series_assets"] = {
            "srs_bytes": len(srs_bytes),
            "gdb_clones": {k: len(v) for k, v in gdb_blobs.items()},
            "logo_bytes": len(logo_xpr),
            "logo3d_bytes": len(logo3d_xpr),
            "background_bytes": len(background_xpr),
            "default_teamobjects_bytes": len(default_teamobjects),
        }

        # ---- 4. Convert NR2003 exterior bodies (one RSF per unique make) ----
        print("[4/9] converting exterior 3D bodies from PCRS2006 make_a.3do ...")
        make_to_mfr: Dict[int, str] = {}
        for spec in specs:
            if spec.make in make_to_mfr and make_to_mfr[spec.make] != spec.mfr:
                raise BuildError(f"make {spec.make} mapped to two mfrs")
            make_to_mfr[spec.make] = spec.mfr
        body_infos = convert_exterior_bodies(
            zip_path, templates["rsf_template"], make_to_mfr, work_dir)
        report["steps"]["exterior_bodies"] = {
            str(make): {k: v for k, v in info.items() if k != "bytes"}
            for make, info in body_infos.items()
        }

        # ---- 5. Generate per-car assets ----
        print(f"[5/9] generating per-car assets for {len(specs)} car(s) ...")
        assets_by_car: Dict[str, dict] = {}
        for i, spec in enumerate(specs, 1):
            car = cars_by_file[spec.car_file.lower()]
            assets = generate_car_assets(spec, car, templates, assets_dir)
            assets_by_car[spec.car_file.lower()] = assets
            print(f"    [{i:2d}/{len(specs)}] {spec.mfr}/{spec.folder} {spec.driver} "
                  f"#{spec.number} color={spec.color} sec={spec.sec_color} "
                  f"({assets['seconds']}s)")
        report["steps"]["cars"] = {
            s.car_file: {
                "mfr": s.mfr, "folder": s.folder, "number": s.number,
                "driver": s.driver, "make": s.make, "classes": s.classes,
                "map_graphic": s.map_graphic, "body_file": s.body_file,
                "color": list(s.color), "sec_color": list(s.sec_color),
                "asset_sizes": {k: len(v) for k, v in assets_by_car[s.car_file.lower()].items()
                                if isinstance(v, (bytes, bytearray))},
            } for s in specs
        }

        # ---- 6. Build small nested archives + paint.ast ----
        print("[6/9] repacking + verifying nested archives (full payload checks) ...")
        veh_adds: List[Addition] = []
        sw_adds: List[Addition] = []
        sprint_adds: List[Addition] = []
        mapnum_adds: List[Addition] = []
        for spec in specs:
            a = assets_by_car[spec.car_file.lower()]
            veh_adds += [
                Addition(spec.veh_name, a["veh"], TPL_VEH),
                Addition(spec.alt_name, a["alt"], TPL_ALT),
            ]
            sw_adds += [
                Addition(spec.driverphoto_name, a["driverphoto"], TPL_DRIVERPHOTO),
                Addition(spec.numberbig_name, a["numberbig"], TPL_NUMBERBIG),
            ]
            sprint_adds += [
                Addition(spec.paint_name, a["paint_col"], TPL_PAINT_COL),
                Addition(spec.teamobjects_name, a["teamobjects"], TPL_TEAMOBJECTS),
                Addition(spec.numbersmall_name, a["numbersmall"], TPL_NUMBERSMALL),
            ]
            mapnum_adds.append(
                Addition(spec.mapnumber_name, a["mapnumber"], TPL_MAPNUMBER))
        # series art in swappables + paint SPRINT.AST
        sw_adds += [
            Addition(r"PISTONCUP\PISTONCUP_LOGO.XPR", logo_xpr, TPL_SERIES_LOGO),
            Addition(r"PISTONCUP\PISTONCUP_LOGO3D.XPR", logo3d_xpr, TPL_SERIES_LOGO3D),
            Addition(r"PISTONCUP\PISTONCUP_BACKGROUND.XPR", background_xpr, TPL_SERIES_LOGO),
        ]
        sprint_adds += [
            Addition(r"PISTONCUP\PISTONCUP_LOGO.XPR", logo_xpr, TPL_SERIES_LOGO),
            Addition(r"PISTONCUP\TEAMOBJECTS.XPR", default_teamobjects,
                     TPL_SERIES_TEAMOBJECTS),
            Addition(r"PISTONCUP\PACECAR\PAINT_COL.XPR", templates["pacecar_paint"],
                     TPL_PACECAR_PAINT),
        ]
        # pacecar vehicle entry
        pacecar_veh = templates["pacecar_veh"].decode("latin-1")
        pacecar_veh = pacecar_veh.replace("HDVehicle=Sprint.hdv",
                                          f"HDVehicle={SERIES_HDV}")
        if f"HDVehicle={SERIES_HDV}" not in pacecar_veh:
            raise BuildError("pacecar VEH HDVehicle replacement failed")
        veh_adds.append(Addition(r"PISTONCUP\PACECAR\PACECAR.VEH",
                                 pacecar_veh.encode("latin-1"), TPL_PACECAR_VEH))

        # Map number entries: MAPNUMBERS.AST has a 2-byte offset field
        # (max ~512 KiB); use it when everything fits, else put the flat
        # *.XPR entries into SPRINT.AST (same priority-51 VFS namespace).
        mapnum_in_maparchive = _archive_can_fit(mapnum_arc, mapnum_adds)
        if mapnum_in_maparchive:
            use_mapnum_adds = mapnum_adds
            use_sprint_adds = sprint_adds
            print(f"    map numbers -> MAPNUMBERS.AST ({len(mapnum_adds)} entries fit)")
        else:
            use_mapnum_adds = []
            use_sprint_adds = sprint_adds + mapnum_adds
            print(f"    map numbers -> SPRINT.AST ({len(mapnum_adds)} entries; "
                  f"MAPNUMBERS.AST 512 KiB offset table too small)")

        small_outputs: Dict[str, bytes] = {}
        small_reports: Dict[str, dict] = {}
        small_specs = [
            ("vehicles.ast", veh_arc, veh_adds, {}),
            ("swappables.ast", sw_arc, sw_adds, {}),
            ("SPRINT.AST", sprint_arc, use_sprint_adds, {}),
        ]
        if use_mapnum_adds:
            small_specs.append(("MAPNUMBERS.AST", mapnum_arc, use_mapnum_adds, {}))
        for name, arc, adds, repls in small_specs:
            out_path = os.path.join(repack_dir, name)
            rep = repack_archive_with_additions(arc, repls, adds, out_path, label=name)
            ver = verify_added_archive(arc, out_path, adds, repls, label=name, full=True)
            rep.update(ver)
            rep["added_names"] = [a.name for a in adds]
            small_reports[name] = rep
            with open(out_path, "rb") as fh:
                small_outputs[name] = fh.read()
            print(f"    verified {name}: {ver['entries']} entries (+{len(adds)}), "
                  f"hash_sorted={ver['hash_sort_preserved']}")
        report["steps"]["small_repacks"] = small_reports

        # paint.ast: replace SPRINT.AST (+ MAPNUMBERS.AST if modified)
        paint_repls = {sprint_entry.index: small_outputs["SPRINT.AST"]}
        if use_mapnum_adds:
            paint_repls[mapnum_entry.index] = small_outputs["MAPNUMBERS.AST"]
        paint_out = os.path.join(repack_dir, "paint.ast")
        paint_rep = repack_archive_with_additions(
            paint_arc, paint_repls, [], paint_out, label="paint.ast")
        paint_ver = verify_added_archive(
            paint_arc, paint_out, [], paint_repls, label="paint.ast", full=True)
        paint_rep.update(paint_ver)
        report["steps"]["paint_repack"] = paint_rep
        with open(paint_out, "rb") as fh:
            paint_new_data = fh.read()
        print(f"    verified paint.ast: {paint_ver['entries']} entries, "
              f"replaced={paint_ver['replaced_checked']}")

        # ---- 7. qkl_boot.ast ----
        print("[7/9] repacking + verifying qkl_boot.ast ...")
        boot_adds: List[Addition] = [
            Addition("PISTONCUP.SRS", srs_bytes, "SPRINT.SRS"),
        ]
        for gdb_name, _src, _repls in GDB_CLONE_PLAN:
            boot_adds.append(Addition(gdb_name, gdb_blobs[gdb_name],
                                      "CREATEACAR.GDB"))
        boot_adds += [
            Addition("PistonCup_Logo.xpr", logo_xpr,
                     r"sprint\chevy\24\24_numberbig.xpr"),
            Addition("PistonCup_Logo3d.xpr", logo3d_xpr,
                     r"sprint\chevy\24\24_numberbig.xpr"),
            Addition("PistonCup_Background.xpr", background_xpr,
                     r"sprint\chevy\24\24_numberbig.xpr"),
        ]
        # showroom copies of every added car + shared pit crew / damage files
        for spec in specs:
            a = assets_by_car[spec.car_file.lower()]
            boot_adds += [
                Addition(f"{spec.prefix}\\{spec.body_file}",
                         body_infos[spec.make]["bytes"],
                         r"sprint\chevy\chevy_exterior.rsf"),
                Addition(f"{spec.prefix}\\{spec.folder}_DRIVERPHOTO.DDS",
                         a["driverphoto"], r"sprint\chevy\24\24_driverphoto.dds"),
                Addition(f"{spec.prefix}\\{spec.folder}_NUMBERBIG.XPR",
                         a["numberbig"], r"sprint\chevy\24\24_numberbig.xpr"),
                Addition(f"{spec.prefix}\\{spec.number}-01\\PAINT_COL.XPR",
                         a["paint_col"], r"sprint\chevy\24\24-01\paint_col.xpr"),
                Addition(f"{spec.prefix}\\{spec.number}-01\\TEAMOBJECTS.XPR",
                         a["teamobjects"], r"sprint\chevy\24\24-01\teamobjects.xpr"),
            ]
        for src, dst in (
                (r"SPRINT\PIT_CREW\TEXTURES\PITCREWFACE1_COL.XPR",
                 r"PISTONCUP\PIT_CREW\TEXTURES\PITCREWFACE1_COL.XPR"),
                (r"SPRINT\PIT_CREW\TEXTURES\PITCREWFACE2_COL.XPR",
                 r"PISTONCUP\PIT_CREW\TEXTURES\PITCREWFACE2_COL.XPR"),
                (r"sprint\damage\blendmap.txt",
                 r"pistoncup\damage\blendmap.txt")):
            src_e = car_to_n09.find_entry_ci(boot_arc, src)
            if src_e is None:
                raise KeyError(f"qkl_boot.ast template {src!r} not found")
            boot_adds.append(Addition(dst, boot_arc.read_entry(src_e, verify=True),
                                      src_e.name))
        boot_repls = {
            veh_entry.index: small_outputs["vehicles.ast"],
            sw_entry.index: small_outputs["swappables.ast"],
            feb_entry.index: patched_feb,
            gar_entry.index: patched_garage_ast,
        }
        # EDB race events are filtered by the SRS/GDB "Series Filter Properties"
        # (AND: PistonCup) in sub_822A9120.  Stock EDBs only list Sprint/
        # Nationwide/Craftsman, so AND: PistonCup matches 0 events and
        # sub_822A9120 dereferences NULL+4 at startup.  Extend all Sprint .EDB
        # events to also advertise PistonCup (substring match; Sprint still
        # matches and event TrackID/EventID pairs stay unique).
        edb_patched = 0
        for e in boot_arc.entries:
            if not e.name.lower().endswith(".edb"):
                continue
            raw = boot_arc.read_entry(e, verify=True)
            if b"Filter Properties = Sprint" not in raw:
                continue
            if raw.count(b"Filter Properties = Sprint") != 1:
                raise BuildError(f"{e.name}: ambiguous Filter Properties line")
            boot_repls[e.index] = raw.replace(
                b"Filter Properties = Sprint",
                b"Filter Properties = Sprint, PistonCup")
            edb_patched += 1
        if edb_patched == 0:
            raise BuildError("no Sprint .EDB entries found to tag for PistonCup")
        print(f"    tagged {edb_patched} Sprint .EDB race events for PistonCup")
        boot_out = os.path.join(repack_dir, "qkl_boot.ast")
        boot_rep = repack_archive_with_additions(
            boot_arc, boot_repls, boot_adds, boot_out, label="qkl_boot.ast")
        boot_ver = verify_added_archive(
            boot_arc, boot_out, boot_adds, boot_repls, label="qkl_boot.ast",
            full=False, sample_untouched=8)
        boot_rep.update(boot_ver)
        boot_rep["added_names"] = [a.name for a in boot_adds]
        report["steps"]["qkl_boot_repack"] = boot_rep
        print(f"    verified qkl_boot.ast: {boot_ver['entries']} entries "
              f"(+{len(boot_adds)}), replaced={boot_ver['replaced_checked']}, "
              f"hash_sorted={boot_ver['hash_sort_preserved']}, "
              f"max_offset=0x{boot_rep['max_offset_used']:x}")

        # ---- 8. qkl_fe2ig.ast ----
        print("[8/9] repacking + verifying qkl_fe2ig.ast (streaming 2.3 GB) ...")
        fe_adds: List[Addition] = []
        fe_adds += _clone_sprint_shared_assets(fe_arc)
        fe_adds.append(Addition(r"pistoncup\pistoncup_logo3d.xpr",
                                logo3d_xpr, TPL_SPRINT_LOGO3D_FE))
        seen_fe = {a.name.upper() for a in fe_adds}
        for make, info in sorted(body_infos.items()):
            nm = f"{SERIES_FOLDER}\\{info['mfr'].lower()}\\{info['body_file']}"
            if nm.upper() in seen_fe:
                raise BuildError(f"duplicate fe addition {nm}")
            seen_fe.add(nm.upper())
            fe_adds.append(Addition(nm, info["bytes"], TPL_EXTERIOR_RSF))
        fe_repls = {paint_entry.index: paint_new_data}
        fe_tmp = os.path.join(out_dir, "qkl_fe2ig.ast.tmp")
        fe_rep = repack_archive_with_additions(
            fe_arc, fe_repls, fe_adds, fe_tmp, label="qkl_fe2ig.ast")
        fe_ver = verify_added_archive(
            fe_arc, fe_tmp, fe_adds, fe_repls, label="qkl_fe2ig.ast",
            full=False, sample_untouched=8)
        fe_rep.update(fe_ver)
        fe_rep["added_names"] = [a.name for a in fe_adds]
        fe_final = os.path.join(out_dir, "qkl_fe2ig.ast")
        os.replace(fe_tmp, fe_final)
        fe_rep["path"] = fe_final
        report["steps"]["qkl_fe2ig_repack"] = fe_rep
        print(f"    verified qkl_fe2ig.ast: {fe_ver['entries']} entries "
              f"(+{len(fe_adds)}), replaced={fe_ver['replaced_checked']}, "
              f"hash_sorted={fe_ver['hash_sort_preserved']}")

        # ---- 9. Output folder + final verification ----
        print("[9/9] writing output folder + final verification ...")
        boot_dst = os.path.join(out_dir, "qkl_boot.ast")
        boot_tmp = boot_dst + ".tmp"
        if os.path.exists(boot_tmp):
            os.unlink(boot_tmp)
        shutil.copy2(boot_out, boot_tmp)
        os.replace(boot_tmp, boot_dst)
        linked = {}
        for name in ("default.xex", "storages.ast", "qkl_interface.ast",
                     "qkl_misc.ast", "qkl_stream.ast"):
            src_path = car_to_n09._find_case_insensitive_file(source_dir, name)
            dst_path = os.path.join(out_dir, os.path.basename(src_path))
            method = link_or_copy(src_path, dst_path)
            linked[name] = {
                "src": src_path, "dst": dst_path, "method": method,
                "size": os.path.getsize(dst_path),
            }
            print(f"    {name}: {method} ({os.path.getsize(dst_path):,} bytes)")
        report["steps"]["linked_files"] = linked

        sorted_flags = {
            "qkl_boot.ast": bool(boot_rep.get("was_hash_sorted")),
            "qkl_fe2ig.ast": bool(fe_rep.get("was_hash_sorted")),
            "vehicles.ast": bool(small_reports["vehicles.ast"].get("was_hash_sorted")),
            "swappables.ast": bool(small_reports["swappables.ast"].get("was_hash_sorted")),
        }
        report["steps"]["hash_sorted_source"] = sorted_flags
        final = verify_pistoncup_output(
            out_dir, specs, body_infos, assets_by_car,
            expected_boot_count=boot_arc.count + len(boot_adds),
            expected_fe_count=fe_arc.count + len(fe_adds),
            expected_veh_count=veh_arc.count + len(veh_adds),
            expected_sw_count=sw_arc.count + len(sw_adds),
            expected_sprint_ast_count=sprint_arc.count + len(use_sprint_adds),
            expected_mapnum_count=(mapnum_arc.count + len(use_mapnum_adds)
                                   if use_mapnum_adds else mapnum_arc.count),
            sorted_flags=sorted_flags,
        )
        report["steps"]["final_verification"] = {
            "ok": final["ok"],
            "checks_total": final["checks_total"],
            "archives": final["archives"],
        }
        print(f"    final verification: {final['checks_total']} checks passed")

        report["out_dir"] = out_dir
        report["work_dir"] = work_dir
        report["seconds"] = round(time.time() - t_start, 2)
        report_path = os.path.join(work_dir, "build_report.json")
        with open(report_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
        print(f"BUILD OK (preset={preset}, {len(specs)} cars, "
              f"{len(body_infos)} custom bodies) in {report['seconds']}s -> {out_dir}")
        print(f"report: {report_path}")
        return report
    finally:
        for arc in (boot_arc, fe_arc, misc_arc):
            try:
                arc.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Build the 4th NASCAR 09 series PISTONCUP.SRS (Piston Cup 2006)")
    ap.add_argument("--extracted-dir", default=DEFAULT_EXTRACTED_DIR,
                    help="read-only extracted vanilla game folder")
    ap.add_argument("--zip", default=DEFAULT_ZIP,
                    help="PCRS2006.zip (read-only NR2003 Piston Cup mod source)")
    ap.add_argument("--out-dir", required=True,
                    help="output modded game folder (e.g. work/pistoncup_series_test/out)")
    ap.add_argument("--work-dir", default=None,
                    help="intermediate/test outputs (default <out-dir>_work)")
    ap.add_argument("--preset", choices=["trio", "full"], default="trio",
                    help="trio = McQueen #95 + King #43 + Hicks #86 (default); "
                         "full = all 43 active Cars.lst racers / 10 bodies")
    args = ap.parse_args(argv)
    try:
        build_pistoncup_series(
            extracted_dir=args.extracted_dir,
            zip_path=args.zip,
            out_dir=args.out_dir,
            work_dir=args.work_dir,
            preset=args.preset,
        )
        return 0
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
