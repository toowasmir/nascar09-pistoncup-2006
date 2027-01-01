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
        --extracted-dir "C:\\Games\\NASCAR09\\Game_Extracted_Vanilla" \
        --zip "C:\\Downloads\\Piston Cup 2006 + no patcher by racerspeed22.zip" \
        --out-dir work/pistoncup_series_test/out \
        --work-dir work/pistoncup_series_test/work \
        [--preset trio|full]

The extracted vanilla folder, the ISO and PCRS2006.zip are read strictly
read-only.  All build output goes to ``--work-dir`` / ``--out-dir`` (defaults
under the git-ignored ``work/`` directory).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import io
import json
import math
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
    AliasEntry,
    _encode_payload,
    _format_width_limits,
    _pack_checked,
    repack_archive_with_additions,
    verify_added_archive,
)
from tools.convert.build_poc_mcqueen import (  # noqa: E402
    COPY_CHUNK,
    _sha256_file,
    fnv1a64,
    link_or_copy,
    load_root_archive,
    repack_archive_to_file,
    verify_repacked_archive,
)
from tools.nascar09 import bgfa, rsf, xpr  # noqa: E402
from tools.nr2003 import car_reader, mip_reader  # noqa: E402

DEFAULT_EXTRACTED_DIR = ""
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

# Piston Cup-only white LIGHTYEAR tire sidewalls (new 256x256x2 TX3D DXT3 XPR2).
# Vanilla root tireface.xpr stays 100% untouched for Sprint/Nationwide/Craftsman.
TIRE_TEXTURE_STEM = "tirefcpc"
TIRE_TEMPLATE_ENTRY = "tireface.xpr"
TIRE_ZIP_SLOW_MIP = "PCRS2006/slowgdyr_wc.mip"
TIRE_ZIP_FAST_MIP = "PCRS2006/fastgdyr_wc.mip"
TIRE_TEMPLATE_BYTES = 262240

# Brand palette.
SERIES_NAVY = (14, 28, 56)
SERIES_BLUE = (30, 92, 168)
SERIES_GOLD = (255, 210, 40)
SERIES_RED = (204, 30, 36)
SERIES_WHITE = (245, 245, 245)


# qkl_fe2ig.ast root entries that are nested .AST archives but NOT per-track
# archives (so their .GAL/.EDB payloads must not be scanned as track events).
NON_TRACK_ROOT_ASTS = frozenset({
    "overlays.ast", "commoninstances.ast", "particles.ast", "sfx_preload.ast",
    "sfx_swap.ast", "paint.ast", "pitmanager.ast", "commentary_stream.ast",
    "sfx_stream.ast",
})

# Series-dependent HUD overlay keys that vanilla only lists for the 3 stock
# series; PistonCup needs its own key pointing at cloned/stock textures.
OVERLAY_PISTONCUP_PATCHES = {
    "overlaydraft_normal.ovl": (
        b"                Sprint=VTV_Draft_Sprint_TRAN\r\n",
        b"                PistonCup=VTV_Draft_PistonCup_TRAN\r\n",
        b"PistonCup=VTV_Draft_PistonCup_TRAN",
    ),
    "overlaydraft_widescreen.ovl": (
        b"                Sprint=VTV_Draft_Sprint_TRAN\r\n",
        b"                PistonCup=VTV_Draft_PistonCup_TRAN\r\n",
        b"PistonCup=VTV_Draft_PistonCup_TRAN",
    ),
    "overlaycarprofile_normal.ovl": (
        b"                Sprint=CoTprofile_TRAN\r\n",
        b"                PistonCup=CoTprofile_TRAN\r\n",
        b"PistonCup=CoTprofile_TRAN",
    ),
    "overlaycarprofile_widescreen.ovl": (
        b"                Sprint=CoTprofile_TRAN\r\n",
        b"                PistonCup=CoTprofile_TRAN\r\n",
        b"PistonCup=CoTprofile_TRAN",
    ),
}

GAL_SPRINT_RE = re.compile(rb'Classes="AND: Sprint"', re.IGNORECASE)
GAL_SPRINT_PATCHED = b'Classes="AND: Sprint, PistonCup"'
EDB_SPRINT_RE = re.compile(rb'Filter Properties = Sprint', re.IGNORECASE)
EDB_SPRINT_PATCHED = b'Filter Properties = Sprint, PistonCup'

# Sprint Cup series index 3 reads the 3-entry non-superspeedway clutch table
# 0x82ad6434[3] == ptr("IDLE") as a float (-> 0.0 auto-clutch pin) at
# 0x82337760.  The safe workaround leaves all 37 vanilla Sprint .EDBs
# untouched and adds 37 PistonCup-only "PC_<EVENT>.EDB" entries (Track Type =
# Superspeedway -> 7-entry table 0x82ad64e0[3] = 0.96) plus zero-copy
# "PC_<EVENT>.AST" aliases in qkl_fe2ig.ast pointing at the patched track ASTs.
PC_EDB_PREFIX = "PC_"
PLATE_EVENT_STEMS = frozenset({
    "DAYTONA500", "PEPSI400", "AARONS499", "UAW-FORD500",
})
EDB_FILTER_SPRINT_RE = re.compile(rb"(?im)^[ \t]*Filter Properties = Sprint[ \t]*\r?$")
EDB_TRACK_TYPE_RE = re.compile(rb"(?im)^([ \t]*Track Type = )[^\r\n]*")
EDB_SPRINT_BLOCK_RE = re.compile(rb"(?m)^([ \t]*)Sprint([ \t]*\r?\n[ \t]*\{\r?\n)")
EDB_PISTONCUP_BLOCK_RE = re.compile(
    rb"(?m)^[ \t]*PistonCup[ \t]*\r?\n[ \t]*\{\r?\n")


class BuildError(RuntimeError):
    pass


class _BytesSource:
    """In-memory byte source compatible with ``bgfa.BGFAArchive``."""

    def __init__(self, data: bytes):
        self._data = data
        self.size = len(data)

    def read_at(self, off: int, n: int) -> bytes:
        if off < 0 or off + n > self.size:
            raise ValueError(
                f"read out of range: off=0x{off:x} n={n} size=0x{self.size:x}")
        return self._data[off:off + n]

    def close(self) -> None:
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
# Authentic per-driver ratings (NR2003 AI params + Piston Cup seed).
#
# PCRS2006's [AIParamMean]/[AIParamDeviation] values are nearly flat across
# drivers and all CareerStats/CurrentYearStats are zero, so a driver's
# character + skill tier is encoded as an (overall 0-100, style) seed.  The
# mapper blends that seed with the car's real NR2003 AI parameters into the
# 14 NASCAR 09 .VEH rating fields.
# ---------------------------------------------------------------------------
PISTONCUP_DRIVER_SEEDS: Dict[str, Tuple[int, str]] = {
    # filename (lowercase): (overall 0-100, archetype style)
    "mcq.cup.car": (97, "balanced"),
    "king.cup.car": (95, "veteran"),
    "hicks.cup.car": (94, "aggressive"),
    "earnhardtjr.cup.car": (91, "superspeedway"),
    "28axler.cup.car": (90, "short_track"),
    "34d'agostino.cup.car": (89, "speedway"),
    "marcus.cup.car": (88, "road_course"),
    "armstrong.cup.car": (87, "aggressive"),
    "61jcleanair.cup.car": (86, "veteran"),
    "icar.cup.car": (85, "balanced"),
    "4cornfuel#2.cup.car": (85, "speedway"),
    "84apex.cup.car": (84, "qualifier"),
    "25schooner 2023.cup.car": (80, "short_track"),
    "52scruggsd.cup.car": (79, "veteran"),
    "93egearson.cup.car": (78, "qualifier"),
    "90wipeout#1.cup.car": (76, "aggressive"),
    "vanderspin.cup.car": (75, "road_course"),
    "oaks.cup.car": (73, "veteran"),
    "racingtire.cup.car": (68, "speedway"),
    "63revkins.cup.car": (66, "short_track"),
    "92mclutchburn.cup.car": (64, "road_course"),
    "98dangerford - .cup.car": (63, "aggressive"),
    "101candyman.cup.car": (61, "qualifier"),
    "121shiftright.cup.car": (59, "superspeedway"),
    "117carlow#2.cup.car": (57, "balanced"),
    "11shortclutch.cup.car": (55, "short_track"),
    "21brakeston2023.cup.car": (48, "speedway"),
    "22sparetire2023.cup.car": (47, "road_course"),
    "00wheelson.cup.car": (46, "superspeedway"),
    "flywheel.cup.car": (45, "qualifier"),
    "64rutherford.cup.car": (42, "veteran"),
    "45handbrake - 2023 fms.cup.car": (33, "aggressive"),
    "58oilchanger.cup.car": (32, "road_course"),
    "54blamer.cup.car": (31, "short_track"),
    "56curber.cup.car": (30, "speedway"),
    "74petrolski.cup.car": (28, "superspeedway"),
    "76crotor.cup.car": (23, "balanced"),
    "79inngas.cup.car": (22, "road_course"),
    "82leadfoot.cup.car": (21, "superspeedway"),
    "70mullvihill.cup.car": (20, "short_track"),
    "73motorkrass.cup.car": (19, "qualifier"),
    "36carbureski.cup.car": (18, "road_course"),
    "39shields.cup.car": (17, "aggressive"),
}

STYLE_MODIFIERS = {
    #                short super speedway road  qual agg cons fit intim stat rep court laps
    "balanced":     dict(short=0, super=0, speedway=0, road=0, qualify=0, agg=0, cons=0, fit=0, intim=0, status=0, rep=0, court=8, laps=0),
    "veteran":      dict(short=0, super=3, speedway=2, road=2, qualify=0, agg=-10, cons=5, fit=2, intim=2, status=5, rep=5, court=18, laps=2),
    "aggressive":   dict(short=4, super=2, speedway=2, road=-2, qualify=2, agg=13, cons=-4, fit=0, intim=11, status=1, rep=0, court=-28, laps=-1),
    "short_track":  dict(short=7, super=-2, speedway=0, road=-2, qualify=2, agg=2, cons=0, fit=0, intim=2, status=0, rep=0, court=2, laps=0),
    "superspeedway": dict(short=-2, super=7, speedway=2, road=-2, qualify=3, agg=1, cons=0, fit=0, intim=1, status=0, rep=0, court=4, laps=0),
    "speedway":     dict(short=0, super=2, speedway=6, road=-2, qualify=1, agg=0, cons=1, fit=0, intim=0, status=1, rep=1, court=4, laps=0),
    "road_course":  dict(short=-3, super=-2, speedway=-1, road=7, qualify=1, agg=-1, cons=1, fit=1, intim=-1, status=0, rep=0, court=6, laps=0),
    "qualifier":    dict(short=1, super=1, speedway=1, road=-1, qualify=7, agg=1, cons=-1, fit=0, intim=0, status=0, rep=0, court=2, laps=0),
}

CHASE_STEPS = (0, 5, 25, 50, 75, 90, 95)

VEH_STAT_KEYS = (
    "ChaseRating", "SpeedShortTrack", "SpeedSuperSpeedway",
    "SpeedSpeedway", "SpeedRoadCourse", "SpeedQualify", "Consistency",
    "Fitness", "Intimidation", "Aggression", "Status", "Reputation",
    "Courtesy", "CompletedLaps%",
)


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _snap_chase(v: float) -> int:
    # Authentic vanilla ChaseRating ladder, with Piston Cup tier thresholds.
    for threshold, rating in ((92, 95), (82, 90), (70, 75), (55, 50),
                              (35, 25), (24, 5)):
        if v >= threshold:
            return rating
    return 0


def nr2003_ratings_to_veh(ai_mean: Optional[dict], ai_dev: Optional[dict], *,
                          overall: int, style: str) -> dict:
    """Map NR2003 AIParamMean/Deviation (+ seed) to NASCAR 09 .VEH ratings."""
    m = ai_mean or {}
    dv = ai_dev or {}
    st = STYLE_MODIFIERS[style]

    def d(key: str, scale: float = 50.0) -> float:
        return _clamp((float(m.get(key, 1.0)) - 1.0) * scale, -12.0, 12.0)

    def dev(key: str) -> float:
        return _clamp((float(dv.get(key, 0.1)) - 0.1) * 30.0, -4.0, 8.0)

    ov = float(overall)
    speed_base = 45.0 + 0.55 * ov
    qual_base = 45.0 + 0.58 * ov
    pers_base = 45.0 + 0.48 * ov
    status_base = 43.0 + 0.50 * ov

    out: Dict[str, object] = {}
    out["ChaseRating"] = int(_snap_chase(
        ov
        + 0.14 * d("aiParamDriverFinishing")
        + 0.10 * d("aiParamDriverConsistency")
        + 0.08 * d("aiParamDriverQualifying")
        + 0.05 * d("aiParamVehicleReliability")
    ))
    out["SpeedShortTrack"] = round(_clamp(
        speed_base + st["short"] + 0.35 * d("aiParamDriverShortTrack")
        + 0.15 * d("aiParamVehicleChassis"), 50, 99), 2)
    out["SpeedSuperSpeedway"] = round(_clamp(
        speed_base + st["super"] + 0.35 * d("aiParamDriverSuperspeedway")
        + 0.15 * d("aiParamVehicleAero") + 0.10 * d("aiParamVehicleEngine"),
        50, 99), 2)
    out["SpeedSpeedway"] = round(_clamp(
        speed_base + st["speedway"] + 0.35 * d("aiParamDriverSpeedway")
        + 0.10 * d("aiParamVehicleAero") + 0.10 * d("aiParamVehicleEngine")
        + 0.05 * d("aiParamVehicleChassis"), 50, 99), 2)
    out["SpeedRoadCourse"] = round(_clamp(
        speed_base + st["road"] + 0.45 * d("aiParamDriverRoadCourse")
        + 0.10 * d("aiParamVehicleChassis")
        + 0.05 * d("aiParamDriverConsistency"), 50, 99), 2)
    out["SpeedQualify"] = round(_clamp(
        qual_base + st["qualify"] + 0.45 * d("aiParamDriverQualifying")
        + 0.10 * d("aiParamVehicleEngine") + 0.05 * d("aiParamVehicleAero"),
        50, 100), 2)
    out["Consistency"] = round(_clamp(
        pers_base + st["cons"] + 0.45 * d("aiParamDriverConsistency")
        + 0.10 * d("aiParamDriverFinishing")
        + 0.10 * d("aiParamVehicleReliability")
        - 0.20 * dev("aiParamDriverConsistency"), 50, 95), 1)
    out["Fitness"] = round(_clamp(
        pers_base + st["fit"] + 0.35 * d("aiParamDriverConsistency")
        + 0.20 * d("aiParamDriverFinishing")
        + 0.15 * d("aiParamPitcrewConsistency"), 50, 95), 1)
    out["Intimidation"] = round(_clamp(
        pers_base + st["intim"] + 0.30 * d("aiParamDriverAggression")
        + 0.20 * d("aiParamDriverFinishing")
        + 0.10 * d("aiParamDriverConsistency"), 50, 95), 1)
    out["Aggression"] = round(_clamp(
        pers_base + st["agg"] + 0.55 * d("aiParamDriverAggression")
        + 0.10 * d("aiParamDriverQualifying")
        + 0.20 * dev("aiParamDriverAggression"), 50, 95), 1)
    out["Status"] = round(_clamp(
        status_base + st["status"] + 0.25 * d("aiParamDriverFinishing")
        + 0.20 * d("aiParamDriverConsistency")
        + 0.15 * d("aiParamDriverQualifying")
        + 0.10 * d("aiParamPitcrewStrategy"), 50, 95), 1)
    out["Reputation"] = round(_clamp(
        status_base + 1.0 + st["rep"] + 0.30 * d("aiParamDriverFinishing")
        + 0.20 * d("aiParamDriverConsistency")
        + 0.10 * d("aiParamDriverAggression")
        + 0.10 * d("aiParamPitcrewStrategy"), 50, 95), 1)
    out["Courtesy"] = round(_clamp(
        100.0 - 0.20 * ov + st["court"]
        - 0.50 * d("aiParamDriverAggression")
        + 0.20 * d("aiParamDriverConsistency"), 10, 100), 1)
    out["CompletedLaps%"] = round(_clamp(
        84.0 + 0.12 * ov + st["laps"] + 0.25 * d("aiParamVehicleReliability")
        + 0.20 * d("aiParamDriverConsistency")
        + 0.10 * d("aiParamDriverFinishing")
        + 0.10 * d("aiParamPitcrewConsistency"), 80, 99))
    return out


def _driver_seed(car_file: str) -> Tuple[int, str]:
    """Resolve a driver's (overall, style) seed, with deterministic fallback."""
    key = (car_file or "").replace("/", "\\").split("\\")[-1].lower()
    hit = PISTONCUP_DRIVER_SEEDS.get(key)
    if hit is not None:
        return hit
    # Deterministic hash fallback for unknown filenames (mid-pack, fixed style).
    digest = hashlib.sha256(key.encode("utf-8", "replace")).digest()
    overall = 40 + (digest[0] % 45)
    styles = tuple(STYLE_MODIFIERS)
    return overall, styles[digest[1] % len(styles)]


def format_veh_rating_lines(ratings: Dict[str, object]) -> Dict[str, str]:
    """Format all 14 .VEH rating lines (integer for ChaseRating/Laps%)."""
    out: Dict[str, str] = {}
    for key in VEH_STAT_KEYS:
        val = ratings[key]
        if key in ("ChaseRating", "CompletedLaps%"):
            out[key] = f"{key}={int(round(float(val)))}"
        elif key.startswith("Speed"):
            out[key] = f"{key}={float(val):.2f}"
        else:
            out[key] = f"{key}={float(val):.1f}"
    return out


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
def make_veh(template_bytes: bytes, spec: CarSpec,
             car: Optional[car_reader.CupCar] = None) -> bytes:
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
    if car is not None:
        overall, style = _driver_seed(spec.car_file)
        ratings = nr2003_ratings_to_veh(
            car.ai_mean(), car.ai_deviation(), overall=overall, style=style)
        rating_lines = format_veh_rating_lines(ratings)
        for key in VEH_STAT_KEYS:
            text = car_to_n09._replace_ini_line(text, key, rating_lines[key])
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    out = text.encode("latin-1")
    needles = [
        b"HDVehicle=" + SERIES_HDV.encode("latin-1") + b"\r\n",
        b"\r\nNumber=" + spec.number.encode("latin-1") + b"\r\n",
        b'Driver="' + spec.driver.encode("latin-1") + b'"',
        b'Classes="' + spec.classes.encode("latin-1") + b'"',
        b"MapNumberGraphic=" + spec.map_graphic.encode("latin-1"),
        f"Color=({r},{g},{b})".encode("latin-1"),
    ]
    if car is not None:
        for key in VEH_STAT_KEYS:
            line = rating_lines[key].encode("latin-1")
            if out.count(b"\r\n" + line + b"\r\n") != 1:
                raise BuildError(
                    f".VEH {spec.veh_name}: rating line {line!r} missing or "
                    f"ambiguous after replacement")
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
# Piston Cup-only Lightyear tire sidewalls (tirefcpc.xpr)
# ---------------------------------------------------------------------------
def _tire_outer_radius(img: Image.Image) -> float:
    """Measured outer opaque tire radius in pixels (99.9th percentile)."""
    w, h = img.size
    cx, cy = (w - 1) * 0.5, (h - 1) * 0.5
    px = img.load()
    radii = []
    for y in range(h):
        for x in range(w):
            if px[x, y][3] > 128:
                radii.append(math.hypot(x - cx, y - cy))
    if not radii:
        raise BuildError("tire template slice has no opaque pixels")
    radii.sort()
    return radii[int(len(radii) * 0.999)]


def _tire_pinstripe_radius(img: Image.Image, outer_r: float) -> float:
    """Measured radius of the inner-rim yellow pinstripe ring."""
    w, h = img.size
    cx, cy = (w - 1) * 0.5, (h - 1) * 0.5
    px = img.load()
    hist: Dict[int, float] = {}
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a <= 128:
                continue
            rr = math.hypot(x - cx, y - cy)
            # Pinstripe sits between the steel spokes and rubber sidewall.
            if 0.42 * outer_r < rr < 0.62 * outer_r:
                yellowness = (r + g) * 0.5 - b
                if yellowness > 15:
                    k = int(round(rr))
                    hist[k] = hist.get(k, 0.0) + yellowness
    if not hist:
        raise BuildError("could not measure tire rim pinstripe radius")
    peak = max(hist, key=hist.get)
    num = den = 0.0
    for k in range(peak - 2, peak + 3):
        v = hist.get(k, 0.0)
        num += k * v
        den += v
    return num / den if den else float(peak)


def _tire_text_ring_radii(img: Image.Image) -> Tuple[float, float, float, float]:
    """Measure the bright LIGHTYEAR text ring (1st, 50th, 99th percentile radius)."""
    w, h = img.size
    cx, cy = (w - 1) * 0.5, (h - 1) * 0.5
    px = img.load()
    lums = []
    for y in range(h):
        for x in range(w):
            r, g, b, _a = px[x, y]
            lums.append(0.299 * r + 0.587 * g + 0.114 * b)
    lums.sort()
    lo = lums[int(len(lums) * 0.50)]
    hi = lums[int(len(lums) * 0.995)]
    thresh = max(60.0, (lo + hi) * 0.5)
    radii = []
    for y in range(h):
        for x in range(w):
            r, g, b, _a = px[x, y]
            if 0.299 * r + 0.587 * g + 0.114 * b > thresh:
                radii.append(math.hypot(x - cx, y - cy))
    if not radii:
        raise BuildError("could not measure LIGHTYEAR text ring radius")
    radii.sort()
    return (radii[int(len(radii) * 0.01)],
            radii[len(radii) // 2],
            radii[int(len(radii) * 0.99)],
            float(len(radii)))


def _tire_levels(img: Image.Image) -> Image.Image:
    """Contrast-stretch a decoded PCRS sidewall so white lettering pops."""
    w, h = img.size
    src = img.convert("RGBA").load()
    lums = sorted(
        0.299 * src[x, y][0] + 0.587 * src[x, y][1] + 0.114 * src[x, y][2]
        for y in range(h) for x in range(w))
    black = lums[int(len(lums) * 0.50)] * 0.70
    white = max(lums[int(len(lums) * 0.995)], black + 32.0)
    inv = 1.0 / (white - black)
    out = Image.new("RGBA", (w, h))
    dst = out.load()
    for y in range(h):
        for x in range(w):
            r, g, b, a = src[x, y]
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            v = (lum - black) * inv
            if v <= 0.0:
                c = 0
            elif v >= 1.0:
                c = 255
            else:
                c = int(v * 255.0 + 0.5)
            dst[x, y] = (c, c, c, a)
    return out


def _smoothstep(e0: float, e1: float, x: float) -> float:
    if e1 <= e0:
        return 1.0 if x >= e1 else 0.0
    t = (x - e0) / (e1 - e0)
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    return t * t * (3.0 - 2.0 * t)


def _tire_sidewall_source(zf: zipfile.ZipFile, entry: str) -> Image.Image:
    by_lower = {n.lower(): n for n in zf.namelist()}
    actual = by_lower.get(entry.lower())
    if actual is None:
        raise BuildError(f"PCRS2006.zip is missing tire sidewall {entry!r}")
    im = mip_reader.decode_mip_image(zf.read(actual)).convert("RGBA")
    if im.size != (1024, 512):
        raise BuildError(f"{entry}: expected 1024x512 decode, got {im.size}")
    # The left 512x512 square contains the full circular tire sidewall.
    return im.crop((0, 0, 512, 512))


def make_lightyear_tireface_xpr(template_xpr: bytes, zip_path: str,
                                preview_dir: Optional[str] = None) -> bytes:
    """Build Piston Cup-only tirefcpc.xpr from vanilla tireface.xpr template.

    Keeps NASCAR 09's exact outer alpha mask and inner rim/spokes/lug nuts
    (desaturated to remove the yellow Goodyear pinstripe) for both the
    stationary (slice 0 -> slowgdyr_wc.mip) and spinning (slice 1 ->
    fastgdyr_wc.mip) slices, while replacing the rubber sidewall annulus with
    the crisp white PCRS2006 LIGHTYEAR sidewall.
    """
    frames, tex = xpr.decode_xpr(template_xpr)
    if (tex.format_name != "DXT3" or tex.width != 256 or tex.height != 256 or
            tex.depth != 2 or len(frames) != 2 or
            any(f.size != (256, 256) for f in frames)):
        raise BuildError(
            f"tireface template mismatch: {tex.format_name} "
            f"{tex.width}x{tex.height}x{tex.depth}, {len(frames)} slices")
    if len(template_xpr) != TIRE_TEMPLATE_BYTES:
        raise BuildError(
            f"tireface template size {len(template_xpr)} != {TIRE_TEMPLATE_BYTES}")

    with zipfile.ZipFile(zip_path, "r") as zf:
        slow_src = _tire_sidewall_source(zf, TIRE_ZIP_SLOW_MIP)
        fast_src = _tire_sidewall_source(zf, TIRE_ZIP_FAST_MIP)

    if preview_dir:
        os.makedirs(preview_dir, exist_ok=True)

    out_slices: List[Image.Image] = []
    stats_lines: List[str] = []
    for idx, (base_img, src_img, src_label) in enumerate((
            (frames[0], slow_src, "slowgdyr_wc"),
            (frames[1], fast_src, "fastgdyr_wc"))):
        base = base_img.convert("RGBA")
        w, h = base.size
        cx, cy = (w - 1) * 0.5, (h - 1) * 0.5
        outer_r = _tire_outer_radius(base)
        pinstripe_r = _tire_pinstripe_radius(base, outer_r)
        ring_p01, ring_med, ring_p99, ring_n = _tire_text_ring_radii(src_img)
        scale = w / 512.0
        mapped_p01, mapped_p99 = ring_p01 * scale, ring_p99 * scale
        rim_full = pinstripe_r + 1.5
        blend_end = pinstripe_r + 5.0
        if not (blend_end < mapped_p01 and mapped_p99 < outer_r):
            raise BuildError(
                f"slice {idx}: LIGHTYEAR ring {mapped_p01:.1f}..{mapped_p99:.1f} "
                f"outside sidewall annulus {blend_end:.1f}..{outer_r:.1f}")
        pcr = _tire_levels(src_img.resize((w, h), Image.LANCZOS))
        bpx = base.load()
        ppx = pcr.load()
        out = Image.new("RGBA", (w, h))
        opx = out.load()
        for y in range(h):
            for x in range(w):
                br, bg, bb, ba = bpx[x, y]
                # Full inner rim desaturated -> zero yellow pinstripe residue.
                lum = 0.299 * br + 0.587 * bg + 0.114 * bb
                gr = int(lum + 0.5)
                rr = math.hypot(x - cx, y - cy)
                if rr <= rim_full:
                    opx[x, y] = (gr, gr, gr, ba)
                else:
                    pr, pg, pb, _pa = ppx[x, y]
                    t = _smoothstep(rim_full, blend_end, rr)
                    if t >= 1.0:
                        opx[x, y] = (pr, pg, pb, ba)
                    elif t <= 0.0:
                        opx[x, y] = (gr, gr, gr, ba)
                    else:
                        opx[x, y] = (
                            int(gr + (pr - gr) * t + 0.5),
                            int(gr + (pg - gr) * t + 0.5),
                            int(gr + (pb - gr) * t + 0.5),
                            ba)
        out_slices.append(out)
        stats_lines.append(
            f"slice {idx} ({src_label}): outer_r={outer_r:.2f} "
            f"pinstripe_r={pinstripe_r:.2f} ring_p01/med/p99="
            f"{ring_p01:.1f}/{ring_med:.1f}/{ring_p99:.1f} (n={int(ring_n)}) "
            f"-> mapped {mapped_p01:.1f}..{mapped_p99:.1f}")
        if preview_dir:
            out.save(os.path.join(preview_dir, f"{TIRE_TEXTURE_STEM}_s{idx}.png"))

    patched = xpr.patch_xpr(template_xpr, out_slices)
    if len(patched) != len(template_xpr) or len(patched) != TIRE_TEMPLATE_BYTES:
        raise BuildError(
            f"tirefcpc.xpr size changed: {len(patched)} vs {len(template_xpr)}")
    dec, dtex = xpr.decode_xpr(patched)
    if (len(dec) != 2 or any(im.size != (256, 256) for im in dec) or
            dtex.format_name != "DXT3" or dtex.depth != 2):
        raise BuildError("tirefcpc.xpr round-trip decode shape mismatch")
    for idx, (target, got) in enumerate(zip(out_slices, dec)):
        lo, hi = got.convert("L").getextrema()
        if not (lo < 40 and hi > 200):
            raise BuildError(f"tirefcpc slice {idx} looks blank (extrema {lo}..{hi})")
        mae, psnr, _maxd = xpr.image_diff_stats(target, got)
        if mae > 5.0 or psnr < 30.0:
            raise BuildError(
                f"tirefcpc slice {idx} round-trip mismatch: mae={mae:.2f} psnr={psnr:.2f}")
        vmae, vpsnr, _vmax = xpr.image_diff_stats(frames[idx], got)
        if vmae < 8.0 or vpsnr > 25.0:
            raise BuildError(
                f"tirefcpc slice {idx} too close to vanilla Goodyear: "
                f"mae={vmae:.2f} psnr={vpsnr:.2f}")
        stats_lines.append(
            f"  slice {idx} round-trip mae={mae:.2f} psnr={psnr:.2f}dB, "
            f"vs vanilla mae={vmae:.2f} psnr={vpsnr:.2f}dB")
        if preview_dir:
            got.save(os.path.join(
                preview_dir, f"{TIRE_TEXTURE_STEM}_decoded_s{idx}.png"))
    for line in stats_lines:
        print(f"    {line}")
    return patched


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
        shapes, excluded, _all = threedo_to_rsf.extract_nr_body_shapes(archive3do, make)
        cal = threedo_to_rsf.calibrate(nr_wheels, template_wheels, tpl.geom, shapes=shapes)
        converted = threedo_to_rsf.convert_shapes(shapes, cal)
        out_bytes, rep = threedo_to_rsf.inject_into_rsf(
            template_rsf_bytes, converted, make,
            tire_texture_stem=TIRE_TEXTURE_STEM)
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


# ---------------------------------------------------------------------------
# Race-load fixes: .GAL/.EDB, pitmanager, overlays, qkl_misc
# ---------------------------------------------------------------------------
def _rewrite_prefix_ci(data: bytes, old: bytes, new: bytes) -> Tuple[bytes, int]:
    """Replace every case-insensitive occurrence of ``old`` with ``new``."""
    pat = re.compile(re.escape(old), re.IGNORECASE)
    return pat.subn(lambda _m: new, data)


def _patch_gal_sprint(data: bytes, label: str) -> Tuple[bytes, int]:
    """Tag the Sprint AutoLoadEntry in a .GAL with PistonCup (leave rest intact)."""
    matches = list(GAL_SPRINT_RE.finditer(data))
    if not matches:
        return data, 0
    if len(matches) != 1:
        raise BuildError(f"{label}: expected 1 Sprint .GAL entry, found {len(matches)}")
    return GAL_SPRINT_RE.sub(GAL_SPRINT_PATCHED, data, count=1), 1


def _patch_edb_sprint(data: bytes, label: str) -> Tuple[bytes, int]:
    """Tag a Sprint .EDB event's Filter Properties with PistonCup."""
    matches = list(EDB_SPRINT_RE.finditer(data))
    if not matches:
        return data, 0
    if len(matches) != 1:
        raise BuildError(f"{label}: expected 1 Sprint .EDB filter, found {len(matches)}")
    return EDB_SPRINT_RE.sub(EDB_SPRINT_PATCHED, data, count=1), 1


def _build_pc_edb(orig_name: str, raw: bytes, cfg_name_size: int) -> Tuple[str, bytes, bool]:
    """Build a PistonCup-only ``PC_<EVENT>.EDB`` clone of a Sprint .EDB.

    * renames the top-level section header ``<OrigStem>`` -> ``PC_<OrigHeader>``
    * ``Filter Properties = Sprint`` -> ``PistonCup``
    * ``Track Type = <...>`` -> ``Superspeedway`` (TrackTypeID stays intact)
    * renames the 4 plate tracks' series-scoped ``Sprint { ... }`` sub-block
      to ``PistonCup { ... }`` so their RestrictorPlate setup still resolves.
    """
    stem = orig_name.rsplit(".", 1)[0]
    if not orig_name.lower().endswith(".edb"):
        raise BuildError(f"{orig_name}: not an .edb entry")
    new_name = f"{PC_EDB_PREFIX}{stem}.EDB"
    if len(stem) + len(PC_EDB_PREFIX) >= 60:
        raise BuildError(f"{orig_name}: new stem too long for 64-byte buffer")
    if len(new_name.encode("latin-1")) >= cfg_name_size:
        raise BuildError(
            f"{orig_name}: new name {new_name!r} too long for archive name "
            f"field {cfg_name_size}")

    # 1. Rename the top-level section header exactly once (preserve CRLF).
    stem_lower = stem.lower().encode("latin-1")
    lines = raw.splitlines(keepends=True)
    header_hits = 0
    for i, line in enumerate(lines):
        content = line.rstrip(b"\r\n")
        eol = line[len(content):]
        stripped = content.strip()
        if not stripped:
            continue
        if stripped.startswith(b";") or stripped.startswith(b"//"):
            continue
        if stripped.lower() == stem_lower:
            lead_len = content.find(stripped)
            new_content = (content[:lead_len] + PC_EDB_PREFIX.encode("latin-1")
                           + stripped + content[lead_len + len(stripped):])
            lines[i] = new_content + eol
            header_hits += 1
    if header_hits != 1:
        raise BuildError(
            f"{orig_name}: expected 1 EDB header {stem!r}, found {header_hits}")
    data = b"".join(lines)

    # 2. Filter Properties = PistonCup (exact count == 1).
    if data.count(b"Filter Properties = Sprint") != 1:
        raise BuildError(
            f"{orig_name}: expected 1 'Filter Properties = Sprint', found "
            f"{data.count(b'Filter Properties = Sprint')}")
    data = data.replace(
        b"Filter Properties = Sprint", b"Filter Properties = PistonCup", 1)
    if b"Filter Properties = PistonCup" not in data:
        raise BuildError(f"{orig_name}: Filter Properties rewrite failed")

    # 3. Track Type = Superspeedway (exact count == 1; preserve spacing/CRLF).
    tt_matches = list(EDB_TRACK_TYPE_RE.finditer(data))
    if len(tt_matches) != 1:
        raise BuildError(
            f"{orig_name}: expected 1 'Track Type =' line, found "
            f"{len(tt_matches)}")
    data = EDB_TRACK_TYPE_RE.sub(
        lambda m: m.group(1) + b"Superspeedway", data, count=1)
    if data.count(b"Track Type = Superspeedway") != 1:
        raise BuildError(f"{orig_name}: Track Type rewrite failed")

    # 4. Rename the series-scoped Sprint sub-block (only the 4 plate tracks).
    block_matches = list(EDB_SPRINT_BLOCK_RE.finditer(data))
    if len(block_matches) > 1:
        raise BuildError(
            f"{orig_name}: found {len(block_matches)} Sprint sub-blocks")
    had_sprint_block = bool(block_matches)
    if had_sprint_block:
        data = EDB_SPRINT_BLOCK_RE.sub(
            lambda m: m.group(1) + b"PistonCup" + m.group(2), data, count=1)
        if not EDB_PISTONCUP_BLOCK_RE.search(data):
            raise BuildError(f"{orig_name}: PistonCup sub-block rename failed")
    return new_name, data, had_sprint_block


def _patch_overlay_file(data: bytes, filename: str, label: str) -> bytes:
    rule = OVERLAY_PISTONCUP_PATCHES.get(filename.lower())
    if rule is None:
        raise BuildError(f"{label}: no PistonCup overlay patch rule")
    old_line, new_line, _needle = rule
    if data.count(old_line) != 1:
        raise BuildError(
            f"{label}: expected exactly one Sprint animation line, "
            f"found {data.count(old_line)}")
    if new_line in data:
        raise BuildError(f"{label}: PistonCup animation line already present")
    return data.replace(old_line, old_line + new_line, 1)


def _repack_archive_streaming(
    src: bgfa.BGFAArchive,
    replacements: Dict[int, object],
    additions: Sequence[Addition],
    out_path: str,
    label: str = "",
    compress_level: int = 9,
    progress: bool = True,
    aliases: Sequence[AliasEntry] = (),
) -> dict:
    """BGFA repack with additions where replacement values may be file paths.

    Bytes replacements behave like ``repack_archive_with_additions``.  A
    replacement value that is a path (``str``/``PathLike``) is supported for
    stored entries only and is streamed straight into the output, so multi-GB
    archives can reference large patched nested archives without holding them
    in memory.  Untouched payloads are stream-copied verbatim from ``src``.
    ``aliases`` add zero-copy TOC records reusing their target's final
    (flag, type_index, offset_raw, zsize, delta) without writing payload bytes.
    """
    c = src.cfg
    align = 1 << c.align_shift
    replacements = replacements or {}
    additions = list(additions or [])
    aliases = list(aliases or [])
    t0 = time.time()
    if progress:
        print(f"  repack{' + add' if (additions or aliases) else ''} "
              f"{label or out_path}: "
              f"{src.count} -> {src.count + len(additions) + len(aliases)} "
              f"entries (+{len(additions)} added, +{len(aliases)} aliases, "
              f"{len(replacements)} replaced), "
              f"off_w={c.off_width} zsize_w={c.zsize_width} "
              f"delta_w={c.delta_width} align={align} ...")

    for idx, val in replacements.items():
        if idx < 0 or idx >= src.count:
            raise IndexError(f"replacement index {idx} out of range for {label}")
        if not isinstance(val, (bytes, bytearray, str, os.PathLike)):
            raise TypeError(
                f"{label}: unsupported replacement value type {type(val)!r}")

    src_hashes = [struct.unpack("<Q", e.hash8)[0] for e in src.entries]
    was_hash_sorted = (src_hashes == sorted(src_hashes))

    existing_names = {e.name.upper() for e in src.entries}
    seen_new = set()
    work_items: List[dict] = []
    for e in src.entries:
        work_items.append({
            "kind": "existing",
            "entry": e,
            "name": e.name,
            "name_raw": e.name_raw,
            "flag": e.flag,
            "type_index": e.type_index,
            "hash8": e.hash8,
            "hash_val": struct.unpack("<Q", e.hash8)[0],
        })
    for add in additions:
        if not isinstance(add, Addition):
            raise TypeError("additions must be Addition instances")
        if not add.name:
            raise ValueError(f"{label}: added entry has an empty name")
        key = add.name.upper()
        if key in existing_names:
            raise ValueError(f"{label}: added entry {add.name!r} already exists")
        if key in seen_new:
            raise ValueError(f"{label}: duplicate added entry {add.name!r}")
        seen_new.add(key)
        tmpl = car_to_n09.find_entry_ci(src, add.template_name)
        if tmpl is None:
            raise KeyError(
                f"{label}: template entry {add.template_name!r} not found")
        enc = add.name.encode("latin-1")
        name_width = len(tmpl.name_raw)
        if name_width <= 0:
            raise ValueError(f"{label}: template {tmpl.name!r} has zero name width")
        if len(enc) >= name_width:
            raise ValueError(
                f"{label}: added name {add.name!r} ({len(enc)} bytes) does not "
                f"fit template name width {name_width} (needs NUL terminator)")
        name_raw = enc + b"\x00" * (name_width - len(enc))
        hash8 = struct.pack("<Q", fnv1a64(add.name))
        work_items.append({
            "kind": "added",
            "entry": None,
            "name": add.name,
            "name_raw": name_raw,
            "flag": tmpl.flag,
            "type_index": tmpl.type_index,
            "hash8": hash8,
            "hash_val": struct.unpack("<Q", hash8)[0],
            "data": add.data,
            "template": tmpl,
        })

    written_names = set(existing_names) | set(seen_new)
    seen_alias = set()
    for alias in aliases:
        if not isinstance(alias, AliasEntry):
            raise TypeError("aliases must be AliasEntry instances")
        if not alias.name or not alias.target_name:
            raise ValueError(f"{label}: alias has empty name or target")
        key = alias.name.upper()
        if key in written_names or key in seen_alias:
            raise ValueError(
                f"{label}: alias {alias.name!r} duplicates an existing name")
        tkey = alias.target_name.upper()
        if tkey not in written_names:
            raise KeyError(
                f"{label}: alias target {alias.target_name!r} not found")
        enc = alias.name.encode("latin-1")
        if len(enc) >= c.name_size:
            raise ValueError(
                f"{label}: alias name {alias.name!r} ({len(enc)} bytes) does "
                f"not fit archive name field {c.name_size} (needs NUL "
                f"terminator)")
        seen_alias.add(key)
        name_raw = enc + b"\x00" * (c.name_size - len(enc))
        hash8 = struct.pack("<Q", fnv1a64(alias.name))
        work_items.append({
            "kind": "alias",
            "entry": None,
            "name": alias.name,
            "name_raw": name_raw,
            "flag": None,
            "type_index": None,
            "hash8": hash8,
            "hash_val": struct.unpack("<Q", hash8)[0],
            "target_name": alias.target_name,
        })

    all_hash_vals = [it["hash_val"] for it in work_items]
    if len(set(all_hash_vals)) != len(all_hash_vals):
        raise ValueError(f"{label}: duplicate 64-bit name hash in TOC")
    if was_hash_sorted:
        work_items.sort(key=lambda it: it["hash_val"])

    new_count = len(work_items)
    new_toc_size = len(src.prelude) + new_count * src.stride
    dir_end = src.dir_start + new_count * src.stride
    cursor = (dir_end + align - 1) & ~(align - 1)

    planned: List[dict] = []
    planned_by_name: Dict[str, dict] = {}
    for it in work_items:
        kind = "src"
        inline = None
        rep_path: Optional[str] = None
        if it["kind"] == "alias":
            planned.append({
                "entry": None,
                "name": it["name"],
                "name_raw": it["name_raw"],
                "flag": None,
                "type_index": None,
                "hash8": it["hash8"],
                "offset": None,
                "off_raw": None,
                "zsize": None,
                "delta": None,
                "inline": None,
                "path": None,
                "kind": "alias",
                "target_name": it["target_name"],
            })
            continue
        if it["kind"] == "existing":
            e = it["entry"]
            if e.index in replacements:
                val = replacements[e.index]
                if isinstance(val, (bytes, bytearray)):
                    inline, zsize, delta = _encode_payload(
                        bytes(val), e.compressed, compress_level, it["name"])
                    kind = "bytes"
                else:
                    if e.compressed:
                        raise BuildError(
                            f"{label}: file replacement for compressed entry "
                            f"{it['name']!r} is unsupported")
                    rep_path = os.fspath(val)
                    zsize = os.path.getsize(rep_path)
                    delta = 0
                    kind = "path"
            else:
                zsize = e.zsize
                delta = e.delta
        else:
            inline, zsize, delta = _encode_payload(
                it["data"], bool(it["flag"] & 1), compress_level, it["name"])
            kind = "bytes"

        _pack_checked(zsize, c.zsize_width, f"zsize({it['name']})")
        if c.delta_width:
            _pack_checked(delta, c.delta_width, f"delta({it['name']})")
        elif delta != 0:
            raise BuildError(
                f"{label}: entry {it['name']!r} has delta={delta} but "
                f"delta_width=0")
        if cursor % align:
            raise AssertionError("alignment error")
        off_raw = cursor >> c.align_shift
        limits = _format_width_limits(c)
        _pack_checked(off_raw, c.off_width,
                      f"offset({it['name']}) [offset=0x{cursor:x} "
                      f"max=0x{limits['max_offset']:x}]")
        plan = {
            "entry": it["entry"],
            "name": it["name"],
            "name_raw": it["name_raw"],
            "flag": it["flag"],
            "type_index": it["type_index"],
            "hash8": it["hash8"],
            "offset": cursor,
            "off_raw": off_raw,
            "zsize": zsize,
            "delta": delta,
            "inline": inline,
            "path": rep_path,
            "kind": kind,
        }
        planned.append(plan)
        planned_by_name[it["name"].upper()] = plan
        cursor += zsize
        cursor = (cursor + align - 1) & ~(align - 1)

    for p in planned:
        if p.get("kind") != "alias":
            continue
        target = planned_by_name.get(p["target_name"].upper())
        if target is None:
            raise KeyError(
                f"{label}: alias target {p['target_name']!r} was not planned")
        p["flag"] = target["flag"]
        p["type_index"] = target["type_index"]
        p["offset"] = target["offset"]
        p["off_raw"] = target["off_raw"]
        p["zsize"] = target["zsize"]
        p["delta"] = target["delta"]

    limits = _format_width_limits(c)
    used_max_offset = max((p["offset"] for p in planned), default=0)
    used_max_zsize = max((p["zsize"] for p in planned), default=0)
    used_max_delta = max((p["delta"] for p in planned), default=0)
    if used_max_offset > limits["max_offset"]:
        raise BuildError(
            f"{label}: max offset 0x{used_max_offset:x} exceeds off_w limit "
            f"0x{limits['max_offset']:x}; width promotion required")
    if used_max_zsize > limits["max_zsize"]:
        raise BuildError(
            f"{label}: max zsize {used_max_zsize} exceeds zsize_w limit "
            f"{limits['max_zsize']}")

    header = bytearray(src.header_raw)
    struct.pack_into("<I", header, 0x0C, new_count)
    struct.pack_into("<Q", header, 0x18, new_toc_size)

    dir_blob = bytearray()
    for p in planned:
        dir_blob.append(p["flag"])
        if c.has_type_byte:
            dir_blob.append(
                p["type_index"] if p["type_index"] is not None else 0)
        dir_blob += p["hash8"]
        dir_blob += p["off_raw"].to_bytes(c.off_width, "little")
        dir_blob += p["zsize"].to_bytes(c.zsize_width, "little")
        if c.delta_width:
            dir_blob += p["delta"].to_bytes(c.delta_width, "little")
        dir_blob += p["name_raw"]
    if len(dir_blob) != new_count * src.stride:
        raise AssertionError("directory size mismatch")

    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    tmp_path = out_path + ".tmp"
    with open(tmp_path, "wb") as out:
        out.write(bytes(header))
        out.write(src.prelude)
        out.write(dir_blob)
        src_read = src.src.read_at
        for p in planned:
            if p["kind"] == "alias":
                continue  # zero-copy: aliases reuse their target's payload
            gap = p["offset"] - out.tell()
            if gap < 0:
                raise AssertionError(f"overlapping payload at {p['name']!r}")
            if gap:
                out.write(b"\0" * gap)
            if p["kind"] == "bytes":
                out.write(p["inline"])
            elif p["kind"] == "path":
                written = 0
                with open(p["path"], "rb") as fh:
                    while True:
                        chunk = fh.read(COPY_CHUNK)
                        if not chunk:
                            break
                        out.write(chunk)
                        written += len(chunk)
                if written != p["zsize"]:
                    raise BuildError(
                        f"{label}: replacement file {p['path']!r} changed size "
                        f"during repack ({written} != {p['zsize']})")
            else:
                e = p["entry"]
                remaining = p["zsize"]
                pos = e.offset
                while remaining > 0:
                    n = min(COPY_CHUNK, remaining)
                    out.write(src_read(pos, n))
                    pos += n
                    remaining -= n
        final_size = out.tell()
    os.replace(tmp_path, out_path)
    dt = time.time() - t0
    if progress:
        print(f"    -> {out_path} ({final_size:,} bytes, {new_count} entries) "
              f"in {dt:.1f}s")
    return {
        "path": out_path,
        "size": final_size,
        "entries": new_count,
        "source_entries": src.count,
        "added": len(additions),
        "aliases": len(aliases),
        "replaced": len(replacements),
        "was_hash_sorted": was_hash_sorted,
        "header_updates": {
            "count": [src.count, new_count],
            "toc_size": [len(src.prelude) + src.count * src.stride,
                         new_toc_size],
        },
        "limits": limits,
        "max_offset_used": used_max_offset,
        "max_zsize_used": used_max_zsize,
        "max_delta_used": used_max_delta,
        "seconds": round(dt, 2),
    }


def _verify_streamed_added_archive(
    src: bgfa.BGFAArchive,
    out_path: str,
    additions: Sequence[Addition],
    replacements: Dict[int, object],
    label: str = "",
    sample_untouched: int = 8,
    aliases: Sequence[AliasEntry] = (),
) -> dict:
    """Verify output of ``_repack_archive_streaming`` (bytes or path values)."""
    replacements = replacements or {}
    additions = list(additions or [])
    aliases = list(aliases or [])
    out_arc = bgfa.BGFAArchive(bgfa.SliceSource(out_path))
    try:
        expected_count = src.count + len(additions) + len(aliases)
        expected_toc = len(src.prelude) + expected_count * src.stride
        expected_header = bytearray(src.header_raw)
        struct.pack_into("<I", expected_header, 0x0C, expected_count)
        struct.pack_into("<Q", expected_header, 0x18, expected_toc)
        if out_arc.header_raw != bytes(expected_header):
            raise AssertionError(f"{label}: BGFA header mismatch")
        if out_arc.count != expected_count:
            raise AssertionError(
                f"{label}: entry count {out_arc.count} != {expected_count}")
        if out_arc.cfg.raw != src.cfg.raw:
            raise AssertionError(f"{label}: config changed")
        if out_arc.type_ids != src.type_ids:
            raise AssertionError(f"{label}: type id prelude changed")
        if out_arc.prelude != src.prelude:
            raise AssertionError(f"{label}: prelude bytes changed")
        if out_arc.dir_start != src.dir_start or out_arc.stride != src.stride:
            raise AssertionError(f"{label}: directory layout changed")

        align = 1 << src.cfg.align_shift
        src_hashes = [struct.unpack("<Q", e.hash8)[0] for e in src.entries]
        was_hash_sorted = (src_hashes == sorted(src_hashes))
        out_hashes = [struct.unpack("<Q", e.hash8)[0] for e in out_arc.entries]
        if was_hash_sorted and out_hashes != sorted(out_hashes):
            raise AssertionError(f"{label}: output TOC is not hash-sorted")
        if len(set(out_hashes)) != len(out_hashes):
            raise AssertionError(f"{label}: duplicate hashes in output TOC")
        if not was_hash_sorted and out_hashes[:src.count] != src_hashes:
            raise AssertionError(
                f"{label}: existing TOC order changed in unsorted archive")

        out_by_name: Dict[str, bgfa.Entry] = {}
        for e_out in out_arc.entries:
            key = e_out.name.upper()
            if key in out_by_name:
                raise AssertionError(f"{label}: duplicate entry name {e_out.name!r}")
            out_by_name[key] = e_out
            if e_out.offset % align:
                raise AssertionError(f"{label}: entry {e_out.name!r} not aligned")
            if e_out.offset + e_out.zsize > out_arc.size:
                raise AssertionError(
                    f"{label}: entry {e_out.name!r} payload outside file")

        added_checked = 0
        for add in additions:
            tmpl = car_to_n09.find_entry_ci(src, add.template_name)
            if tmpl is None:
                raise AssertionError(
                    f"{label}: addition template {add.template_name!r} missing")
            e_out = out_by_name.get(add.name.upper())
            if e_out is None or e_out.name != add.name:
                raise AssertionError(
                    f"{label}: added entry {add.name!r} missing/misnamed")
            if e_out.hash8 != struct.pack("<Q", fnv1a64(add.name)):
                raise AssertionError(
                    f"{label}: added entry {add.name!r} hash mismatch")
            if e_out.flag != tmpl.flag or e_out.type_index != tmpl.type_index:
                raise AssertionError(
                    f"{label}: added entry {add.name!r} flag/type mismatch")
            enc = add.name.encode("latin-1")
            if e_out.name_raw != enc + b"\x00" * (len(tmpl.name_raw) - len(enc)):
                raise AssertionError(
                    f"{label}: added entry {add.name!r} name_raw mismatch")
            if out_arc.read_entry(e_out, verify=True) != add.data:
                raise AssertionError(
                    f"{label}: added entry {add.name!r} payload mismatch")
            added_checked += 1

        aliases_checked = 0
        for alias in aliases:
            if not isinstance(alias, AliasEntry):
                raise AssertionError(
                    f"{label}: non-AliasEntry in alias verification list")
            e_out = out_by_name.get(alias.name.upper())
            if e_out is None:
                raise AssertionError(
                    f"{label}: alias entry {alias.name!r} missing from output")
            if e_out.name != alias.name:
                raise AssertionError(
                    f"{label}: alias entry name mismatch {e_out.name!r} != "
                    f"{alias.name!r}")
            if e_out.hash8 != struct.pack("<Q", fnv1a64(alias.name)):
                raise AssertionError(
                    f"{label}: alias entry {alias.name!r} hash mismatch")
            enc = alias.name.encode("latin-1")
            exp_name_raw = enc + b"\x00" * (src.cfg.name_size - len(enc))
            if e_out.name_raw != exp_name_raw:
                raise AssertionError(
                    f"{label}: alias entry {alias.name!r} name_raw mismatch")
            tgt = out_by_name.get(alias.target_name.upper())
            if tgt is None:
                raise AssertionError(
                    f"{label}: alias {alias.name!r} target "
                    f"{alias.target_name!r} missing from output")
            if (e_out.offset, e_out.zsize, e_out.delta,
                    e_out.flag, e_out.type_index) != (
                    tgt.offset, tgt.zsize, tgt.delta,
                    tgt.flag, tgt.type_index):
                raise AssertionError(
                    f"{label}: alias {alias.name!r} does not reuse target "
                    f"{tgt.name!r} (offset/zsize/delta/flag/type mismatch)")
            if out_arc.read_entry(e_out, verify=True) != out_arc.read_entry(
                    tgt, verify=True):
                raise AssertionError(
                    f"{label}: alias {alias.name!r} payload differs from "
                    f"target {tgt.name!r}")
            aliases_checked += 1
        if aliases_checked != len(aliases):
            raise AssertionError(
                f"{label}: verified {aliases_checked} aliases, expected "
                f"{len(aliases)}")

        replaced_checked = 0
        for e_src in src.entries:
            e_out = out_by_name.get(e_src.name.upper())
            if e_out is None:
                raise AssertionError(
                    f"{label}: existing entry {e_src.name!r} missing")
            if (e_out.name != e_src.name or e_out.flag != e_src.flag or
                    e_out.type_index != e_src.type_index or
                    e_out.hash8 != e_src.hash8 or
                    e_out.name_raw != e_src.name_raw):
                raise AssertionError(
                    f"{label}: directory mismatch for {e_src.name!r}")
            if e_src.index in replacements:
                val = replacements[e_src.index]
                if isinstance(val, (bytes, bytearray)):
                    if out_arc.read_entry(e_out, verify=True) != bytes(val):
                        raise AssertionError(
                            f"{label}: replaced entry {e_src.name!r} mismatch")
                else:
                    path = os.fspath(val)
                    if e_out.zsize != os.path.getsize(path):
                        raise AssertionError(
                            f"{label}: replaced entry {e_src.name!r} size "
                            f"mismatch")
                    with open(path, "rb") as fh:
                        pos = e_out.offset
                        while True:
                            chunk = fh.read(COPY_CHUNK)
                            if not chunk:
                                break
                            if out_arc.src.read_at(pos, len(chunk)) != chunk:
                                raise AssertionError(
                                    f"{label}: replaced entry {e_src.name!r} "
                                    f"payload mismatch")
                            pos += len(chunk)
                replaced_checked += 1
            else:
                if e_out.zsize != e_src.zsize or e_out.delta != e_src.delta:
                    raise AssertionError(
                        f"{label}: untouched entry {e_src.name!r} size changed")
        if replaced_checked != len(replacements):
            raise AssertionError(
                f"{label}: verified {replaced_checked} replacements, expected "
                f"{len(replacements)}")

        raw_checked = 0
        untouched = [e for e in src.entries
                     if e.index not in replacements and e.zsize > 0]
        pick: List[bgfa.Entry] = []
        pick += untouched[:2]
        pick += untouched[-2:]
        pick += sorted(untouched, key=lambda e: e.zsize,
                       reverse=True)[:sample_untouched]
        seen = set()
        for e_src in pick:
            if e_src.index in seen:
                continue
            seen.add(e_src.index)
            e_out = out_by_name[e_src.name.upper()]
            pos = 0
            while pos < e_src.zsize:
                n = min(COPY_CHUNK, e_src.zsize - pos)
                a = src.src.read_at(e_src.offset + pos, n)
                b = out_arc.src.read_at(e_out.offset + pos, n)
                if a != b:
                    raise AssertionError(
                        f"{label}: untouched raw payload changed for "
                        f"{e_src.name!r}")
                pos += n
            raw_checked += 1

        dec_checked = 0
        candidates = [e for e in untouched if 0 < e.zsize <= 4 * 1024 * 1024]
        if candidates:
            k = min(4, len(candidates))
            idxs = ([0] if k == 1 else
                    [int(i * (len(candidates) - 1) / (k - 1)) for i in range(k)])
            seen_dec = set()
            for i in idxs:
                e_src = candidates[i]
                if e_src.index in seen_dec:
                    continue
                seen_dec.add(e_src.index)
                e_out = out_by_name[e_src.name.upper()]
                if src.read_entry(e_src, verify=True) != out_arc.read_entry(
                        e_out, verify=True):
                    raise AssertionError(
                        f"{label}: untouched decompressed payload changed for "
                        f"{e_src.name!r}")
                dec_checked += 1

        return {
            "ok": True,
            "label": label,
            "entries": out_arc.count,
            "source_entries": src.count,
            "was_hash_sorted": was_hash_sorted,
            "hash_sort_preserved": (not was_hash_sorted) or
                                   (out_hashes == sorted(out_hashes)),
            "added_checked": added_checked,
            "aliases_checked": aliases_checked,
            "replaced_checked": replaced_checked,
            "raw_entries_checked": raw_checked,
            "decompressed_sample_checked": dec_checked,
        }
    finally:
        out_arc.close()


def _patch_track_archives(
    fe_arc: bgfa.BGFAArchive, repack_root: str, patch_edb: bool = True
) -> Tuple[Dict[int, str], dict]:
    """Patch Sprint .GAL/.EDB entries inside every nested track .AST.

    Track archives are stored raw in qkl_fe2ig.ast, so each affected track is
    read once, patched in memory, written to a work file, and referenced as a
    streamed path replacement by the qkl_fe2ig repacker.  With
    ``patch_edb=False`` (the safe 37-track clutch workaround) only .GAL
    entries are tagged and nested .EDBs stay byte-identical to vanilla.
    """
    track_dir = os.path.join(repack_root, "tracks")
    os.makedirs(track_dir, exist_ok=True)
    repls: Dict[int, str] = {}
    patched_tracks: List[dict] = []
    tracks_total = 0
    tracks_repacked = 0
    gal_patched = 0
    edb_patched = 0
    for e in fe_arc.entries:
        low = e.name.lower()
        if not low.endswith(".ast") or low in NON_TRACK_ROOT_ASTS:
            continue
        tracks_total += 1
        raw = fe_arc.read_entry(e, verify=True)
        tarc = bgfa.BGFAArchive(_BytesSource(raw))
        track_repls: Dict[int, bytes] = {}
        gals: List[str] = []
        edbs: List[str] = []
        for te in tarc.entries:
            tlow = te.name.lower()
            if tlow.endswith(".gal"):
                data = tarc.read_entry(te, verify=True)
                new_data, n = _patch_gal_sprint(data, f"{e.name}!{te.name}")
                if n:
                    track_repls[te.index] = new_data
                    gals.append(te.name)
                    gal_patched += 1
            elif tlow.endswith(".edb") and patch_edb:
                data = tarc.read_entry(te, verify=True)
                new_data, n = _patch_edb_sprint(data, f"{e.name}!{te.name}")
                if n:
                    track_repls[te.index] = new_data
                    edbs.append(te.name)
                    edb_patched += 1
        if track_repls:
            out_path = os.path.join(track_dir, e.name)
            repack_archive_to_file(
                tarc, track_repls, out_path, label=f"{e.name}", progress=False)
            verify_repacked_archive(
                tarc, out_path, track_repls, label=f"{e.name}", full=False,
                sample_untouched=0)
            repls[e.index] = out_path
            tracks_repacked += 1
            patched_tracks.append(
                {"ast": e.name, "gal": gals, "edb": edbs})
    return repls, {
        "tracks_total": tracks_total,
        "tracks_repacked": tracks_repacked,
        "gal_patched": gal_patched,
        "edb_patched": edb_patched,
        "patch_edb_requested": bool(patch_edb),
        "patched_tracks": patched_tracks,
    }


def _build_pitmanager_archive(
    fe_arc: bgfa.BGFAArchive, repack_root: str
) -> Tuple[str, dict]:
    """Clone Sprint pit archives into PISTONCUP variants inside pitmanager.ast."""
    pm_entry = car_to_n09.find_entry_ci(fe_arc, "pitmanager.ast")
    if pm_entry is None:
        raise KeyError("pitmanager.ast missing in qkl_fe2ig.ast")
    pm_arc = bgfa.BGFAArchive(bgfa.SliceSource(
        fe_arc.src.path, base=pm_entry.offset, size=pm_entry.zsize))
    try:
        pit_dir = os.path.join(repack_root, "pitmanager")
        os.makedirs(pit_dir, exist_ok=True)
        clone_specs = [
            ("PIT_SPRINT.AST", "PIT_PISTONCUP.AST", True),
            ("PITANIM_SPRINT_RS.AST", "PITANIM_PISTONCUP_RS.AST", False),
            ("PITANIM_SPRINT_LS.AST", "PITANIM_PISTONCUP_LS.AST", False),
        ]
        additions: List[Addition] = []
        clone_reports: Dict[str, dict] = {}
        for src_name, dst_name, rewrite_scr in clone_specs:
            ce = car_to_n09.find_entry_ci(pm_arc, src_name)
            if ce is None:
                raise KeyError(f"pitmanager.ast: {src_name!r} not found")
            child = bgfa.BGFAArchive(_BytesSource(
                pm_arc.read_entry(ce, verify=True)))
            renames: Dict[int, str] = {}
            script_repls: Dict[int, bytes] = {}
            for x in child.entries:
                norm = x.name.replace("/", "\\")
                if not norm.lower().startswith("sprint\\"):
                    raise BuildError(
                        f"{src_name}: entry {x.name!r} lacks SPRINT\\ prefix")
                renames[x.index] = "PISTONCUP\\" + norm[len("SPRINT\\"):]
                if rewrite_scr and norm.lower().endswith(".scr"):
                    data = child.read_entry(x, verify=True)
                    new_data, n = _rewrite_prefix_ci(
                        data, b"Sprint\\", b"PISTONCUP\\")
                    if n == 0:
                        raise BuildError(
                            f"{src_name}: {x.name!r} has no Sprint\\ reference")
                    script_repls[x.index] = new_data
            out_path = os.path.join(pit_dir, dst_name)
            rep = repack_archive_to_file(
                child, script_repls, out_path, label=dst_name, progress=False,
                renames=renames)
            ver = verify_repacked_archive(
                child, out_path, script_repls, label=dst_name, full=True,
                renames=renames)
            with open(out_path, "rb") as fh:
                cloned_bytes = fh.read()
            additions.append(Addition(dst_name, cloned_bytes, src_name))
            clone_reports[dst_name] = {
                "source_archive": src_name,
                "entries": child.count,
                "bytes": len(cloned_bytes),
                "renamed": len(renames),
                "scripts_rewritten": len(script_repls),
                "verify": ver,
            }
        pm_out = os.path.join(repack_root, "pitmanager.ast")
        pm_rep = repack_archive_with_additions(
            pm_arc, {}, additions, pm_out, label="pitmanager.ast",
            progress=False)
        pm_ver = verify_added_archive(
            pm_arc, pm_out, additions, {}, label="pitmanager.ast", full=True)
        pm_rep.update(pm_ver)
        pm_rep["added_names"] = [a.name for a in additions]
        pm_rep["cloned"] = clone_reports
        return pm_out, pm_rep
    finally:
        pm_arc.close()


def _build_overlays_assets(
    fe_arc: bgfa.BGFAArchive, repack_root: str
) -> Tuple[str, Dict[int, bytes], List[Addition], dict]:
    """Patch HUD overlays + clone PistonCup damage/VTV assets.

    Returns the rebuilt ``overlays.ast`` path plus qkl_fe2ig root replacements
    and additions (root PistonCup_CarDam_* clones).
    """
    ov_entry = car_to_n09.find_entry_ci(fe_arc, "overlays.ast")
    if ov_entry is None:
        raise KeyError("overlays.ast missing in qkl_fe2ig.ast")
    ov_arc = bgfa.BGFAArchive(_BytesSource(
        fe_arc.read_entry(ov_entry, verify=True)))
    ov_repls: Dict[int, bytes] = {}
    for fname in OVERLAY_PISTONCUP_PATCHES:
        e = car_to_n09.find_entry_ci(ov_arc, fname)
        if e is None:
            raise KeyError(f"overlays.ast: {fname!r} not found")
        ov_repls[e.index] = _patch_overlay_file(
            ov_arc.read_entry(e, verify=True), fname,
            f"overlays.ast!{e.name}")
    ov_adds: List[Addition] = []
    for dst, src_name in (
            ("PISTONCUP_CARDAM_NORMAL.OVL", "SPRINT_CARDAM_NORMAL.OVL"),
            ("PISTONCUP_CARDAM_WIDESCREEN.OVL", "SPRINT_CARDAM_WIDESCREEN.OVL"),
            ("VTV_DRAFT_PISTONCUP_TRAN.XPR", "VTV_DRAFT_SPRINT_TRAN.XPR")):
        se = car_to_n09.find_entry_ci(ov_arc, src_name)
        if se is None:
            raise KeyError(f"overlays.ast: {src_name!r} not found")
        ov_adds.append(Addition(
            dst, ov_arc.read_entry(se, verify=True), se.name))
    ov_out = os.path.join(repack_root, "overlays.ast")
    ov_rep = repack_archive_with_additions(
        ov_arc, ov_repls, ov_adds, ov_out, label="overlays.ast",
        progress=False)
    ov_ver = verify_added_archive(
        ov_arc, ov_out, ov_adds, ov_repls, label="overlays.ast", full=True)
    ov_rep.update(ov_ver)
    ov_rep["added_names"] = [a.name for a in ov_adds]

    root_repls: Dict[int, bytes] = {}
    for fname in OVERLAY_PISTONCUP_PATCHES:
        e = car_to_n09.find_entry_ci(fe_arc, fname)
        if e is None:
            raise KeyError(f"qkl_fe2ig.ast: {fname!r} not found")
        root_repls[e.index] = _patch_overlay_file(
            fe_arc.read_entry(e, verify=True), fname,
            f"qkl_fe2ig.ast!{e.name}")
    root_adds: List[Addition] = []
    for dst, src_name in (
            ("PistonCup_CarDam_normal.ovl", "Sprint_CarDam_normal.ovl"),
            ("PistonCup_CarDam_widescreen.ovl",
             "Sprint_CarDam_widescreen.ovl")):
        se = car_to_n09.find_entry_ci(fe_arc, src_name)
        if se is None:
            raise KeyError(f"qkl_fe2ig.ast: {src_name!r} not found")
        root_adds.append(Addition(
            dst, fe_arc.read_entry(se, verify=True), se.name))
    info = {
        "overlays_entries": ov_arc.count + len(ov_adds),
        "overlays_added": [a.name for a in ov_adds],
        "overlays_repack": ov_rep,
        "root_fe_added": [a.name for a in root_adds],
        "root_fe_replaced": [fe_arc.entries[i].name for i in root_repls],
    }
    return ov_out, root_repls, root_adds, info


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
        data = fe_arc.read_entry(e, verify=True)
        if dst.lower().endswith("_exterior.rsf"):
            old_tire = b"/tireFace.dds\x00"
            new_tire = f"/{TIRE_TEXTURE_STEM}.dds\x00".encode("ascii")
            if data.count(old_tire) != 1:
                raise BuildError(
                    f"{e.name}: expected exactly one tireFace reference, "
                    f"found {data.count(old_tire)}")
            data = data.replace(old_tire, new_tire)
            if old_tire in data or data.count(new_tire) != 1:
                raise BuildError(f"{e.name}: tire texture rewrite failed")
        if src.lower() == r"sprint\sprint.hdv":
            old_pm = b"PhysicalModelFile=Sprint.pm"
            new_pm = b"PhysicalModelFile=PistonCup.pm"
            if data.count(old_pm) != 1:
                raise BuildError(
                    f"{e.name}: expected exactly one {old_pm!r}, "
                    f"found {data.count(old_pm)}")
            data = data.replace(old_pm, new_pm, 1)
            if new_pm not in data or old_pm in data:
                raise BuildError(f"{e.name}: PhysicalModelFile rewrite failed")
        additions.append(Addition(dst, data, e.name))

    # Whole directories cloned under the pistoncup\ prefix.  Pit-stop scripts
    # reference Sprint\pit_crew models/animations in their payloads, so those
    # internal paths are rewritten to PISTONCUP\ too.
    dir_prefixes = [
        ("sprint\\damage\\", "pistoncup\\damage\\"),
        ("sprint\\drivers\\", "pistoncup\\drivers\\"),
        ("sprint\\pit_crew\\", "pistoncup\\pit_crew\\"),
        ("sprint\\pit_stops\\", "pistoncup\\pit_stops\\"),
        ("sprint\\props\\", "pistoncup\\props\\"),
    ]
    for src_prefix, dst_prefix in dir_prefixes:
        adds = _additions_from_source_prefix(fe_arc, src_prefix, dst_prefix)
        if src_prefix.lower() == "sprint\\pit_stops\\":
            rewritten: List[Addition] = []
            for a in adds:
                if not a.name.lower().endswith(".scr"):
                    raise BuildError(
                        f"unexpected non-.scr entry under {src_prefix}: {a.name}")
                new_data, n = _rewrite_prefix_ci(
                    a.data, b"Sprint\\", b"PISTONCUP\\")
                if n == 0:
                    raise BuildError(
                        f"{a.name}: pit-stop script has no Sprint\\ reference")
                rewritten.append(Addition(a.name, new_data, a.template_name))
            adds = rewritten
        additions.extend(adds)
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
_WORKER_TEMPLATES: Optional[dict] = None


def _car_worker_init(templates: dict) -> None:
    global _WORKER_TEMPLATES
    _WORKER_TEMPLATES = templates


def _car_worker_task(args: Tuple[CarSpec, str, bytes, str, bool]) -> Tuple[str, CarSpec, dict]:
    spec, filename, raw_data, assets_dir, write_previews = args
    if _WORKER_TEMPLATES is None:
        raise RuntimeError("worker templates not initialized")
    car = car_reader.CupCar.from_bytes(filename, raw_data)
    assets = generate_car_assets(
        spec, car, _WORKER_TEMPLATES, assets_dir, write_previews=write_previews)
    return spec.car_file.lower(), spec, assets


def generate_car_assets(spec: CarSpec, car: car_reader.CupCar,
                        templates: dict, assets_dir: str,
                        write_previews: bool = True) -> dict:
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

    veh = make_veh(templates["veh"], spec, car)
    alt = make_alt(templates["alt"], spec)

    # save previews for inspection (work dir only)
    prev_dir = os.path.join(assets_dir, "preview", f"{spec.mfr.lower()}_{spec.folder}")
    if write_previews:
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
                            sorted_flags: Optional[Dict[str, bool]] = None,
                            source_dir: Optional[str] = None,
                            race_fix_expected: Optional[dict] = None,
                            superspeedway_workaround: bool = True) -> dict:
    """Re-open the built output folder and verify every archive + asset."""
    report: dict = {"checks": [], "archives": {}}
    sorted_flags = sorted_flags or {}
    race_fix_expected = race_fix_expected or {}
    sprint_edb_stems: List[str] = []

    def check(name: str, cond: bool, detail: str = "") -> None:
        report["checks"].append({"name": name, "ok": bool(cond), "detail": detail})
        if not cond:
            raise AssertionError(f"verify_pistoncup_output: {name} {detail}")

    # --- default.xex ---
    def _source_root_entry(ast_name: str, entry_name: str) -> Optional[bytes]:
        if source_dir is None:
            return None
        p = car_to_n09._find_case_insensitive_file(source_dir, ast_name)
        arc = bgfa.BGFAArchive(bgfa.SliceSource(p))
        try:
            e = car_to_n09.find_entry_ci(arc, entry_name)
            return arc.read_entry(e, verify=True) if e is not None else None
        finally:
            arc.close()

    def _check_tire_assets(prefix: str, vanilla_data: bytes, tire_data: bytes,
                           src_vanilla: Optional[bytes]) -> None:
        check(f"{prefix}_vanilla_tireface_size",
              len(vanilla_data) == TIRE_TEMPLATE_BYTES,
              f"{len(vanilla_data)}")
        check(f"{prefix}_vanilla_tireface_unchanged",
              src_vanilla is None or vanilla_data == src_vanilla,
              f"len={len(vanilla_data)}")
        check(f"{prefix}_tirefcpc_size",
              len(tire_data) == TIRE_TEMPLATE_BYTES,
              f"{len(tire_data)}")
        vframes, _vtex = xpr.decode_xpr(vanilla_data)
        tframes, ttex = xpr.decode_xpr(tire_data)
        check(f"{prefix}_tirefcpc_shape",
              len(tframes) == 2 and ttex.format_name == "DXT3" and
              ttex.width == 256 and ttex.height == 256 and ttex.depth == 2 and
              all(im.size == (256, 256) for im in tframes),
              f"{len(tframes)} slices {ttex.format_name} "
              f"{ttex.width}x{ttex.height}x{ttex.depth}")
        for idx, (got, van) in enumerate(zip(tframes, vframes)):
            lo, hi = got.convert("L").getextrema()
            check(f"{prefix}_tirefcpc_s{idx}_nonblank", lo < 40 and hi > 200,
                  f"extrema={lo}..{hi}")
            mae, psnr, _maxd = xpr.image_diff_stats(van, got)
            check(f"{prefix}_tirefcpc_s{idx}_differs_vanilla",
                  mae >= 8.0 and psnr <= 25.0,
                  f"mae={mae:.2f} psnr={psnr:.2f}")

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
        boot_vanilla_tire = _read_entry_ci(boot, TIRE_TEMPLATE_ENTRY)
        boot_tirefcpc = _read_entry_ci(boot, f"{TIRE_TEXTURE_STEM}.xpr")
        _check_tire_assets(
            "boot", boot_vanilla_tire, boot_tirefcpc,
            _source_root_entry("qkl_boot.ast", TIRE_TEMPLATE_ENTRY))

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

        speedway_values = set()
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
            missing_rating_lines = [
                k for k in VEH_STAT_KEYS
                if len(re.findall(
                    r"(?m)^" + re.escape(k) + r"=", veh_txt)) != 1]
            check(f"veh_rating_fields:{spec.mfr}/{spec.folder}",
                  not missing_rating_lines,
                  f"missing/duplicate={missing_rating_lines}")
            m_sw = re.search(r"(?m)^SpeedSpeedway=([0-9]+(?:\.[0-9]+)?)\r?$",
                             veh_txt)
            if m_sw:
                speedway_values.add(m_sw.group(1))
            if spec.car_file.lower() == "mcq.cup.car":
                check("veh_rating_mcqueen_chase",
                      "\r\nChaseRating=95\r\n" in veh_txt)
                check("veh_rating_mcqueen_speedway",
                      "\r\nSpeedSpeedway=98.35\r\n" in veh_txt)
            elif spec.car_file.lower() == "king.cup.car":
                check("veh_rating_king_courtesy",
                      "\r\nCourtesy=99.0\r\n" in veh_txt)
            elif spec.car_file.lower() == "hicks.cup.car":
                check("veh_rating_hicks_aggression",
                      "\r\nAggression=95.0\r\n" in veh_txt)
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
        if len(specs) >= 40:
            check("veh_rating_distinct_speedway", len(speedway_values) >= 30,
                  f"{len(speedway_values)} distinct")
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

        if superspeedway_workaround:
            all_edb = [e for e in boot.entries
                       if e.name.lower().endswith(".edb")]
            check("boot_edb_total_123_le_128",
                  len(all_edb) == 123 and len(all_edb) <= 128,
                  f"total={len(all_edb)}")
            out_boot_by_name = {e.name.upper(): e for e in boot.entries}
            orig_raw_by_stem: Dict[str, bytes] = {}
            src_boot = None
            if source_dir is not None:
                src_boot = bgfa.BGFAArchive(bgfa.SliceSource(
                    car_to_n09._find_case_insensitive_file(
                        source_dir, "qkl_boot.ast")))
            try:
                if src_boot is not None:
                    mismatches: List[str] = []
                    src_sprint: List[str] = []
                    for e_src in src_boot.entries:
                        if not e_src.name.lower().endswith(".edb"):
                            continue
                        raw_src = src_boot.read_entry(e_src, verify=True)
                        if b"Filter Properties = Sprint" not in raw_src:
                            continue
                        src_sprint.append(e_src.name)
                        stem = e_src.name.rsplit(".", 1)[0]
                        orig_raw_by_stem[stem.upper()] = raw_src
                        e_out = out_boot_by_name.get(e_src.name.upper())
                        if e_out is None:
                            mismatches.append(f"{e_src.name}:missing")
                            continue
                        raw_out = boot.read_entry(e_out, verify=True)
                        same_meta = (
                            e_out.name == e_src.name and
                            e_out.flag == e_src.flag and
                            e_out.type_index == e_src.type_index and
                            e_out.hash8 == e_src.hash8 and
                            e_out.name_raw == e_src.name_raw and
                            e_out.zsize == e_src.zsize and
                            e_out.delta == e_src.delta)
                        if not (
                                same_meta and raw_out == raw_src and
                                b"Filter Properties = Sprint" in raw_out and
                                b"Filter Properties = Sprint, PistonCup"
                                not in raw_out and
                                b"Filter Properties = PistonCup" not in raw_out):
                            mismatches.append(e_src.name)
                    check("boot_vanilla_sprint_edbs_byte_identical",
                          len(src_sprint) == 37 and not mismatches,
                          f"src={len(src_sprint)} mismatches={mismatches[:5]}")
                    sprint_edb_stems = sorted(
                        n.rsplit(".", 1)[0] for n in src_sprint)
                else:
                    derived: List[str] = []
                    for e in all_edb:
                        if e.name.upper().startswith(PC_EDB_PREFIX):
                            continue
                        raw = boot.read_entry(e, verify=True)
                        if b"Filter Properties = Sprint\r\n" in raw:
                            stem = e.name.rsplit(".", 1)[0]
                            derived.append(stem)
                            orig_raw_by_stem[stem.upper()] = raw
                    sprint_edb_stems = sorted(derived)
                    check("boot_vanilla_sprint_edbs_count",
                          len(sprint_edb_stems) == 37,
                          f"{len(sprint_edb_stems)}")

                pc_missing: List[str] = []
                header_ok = True
                filter_ok = True
                tt_ok = True
                ttypeid_ok = True
                plate_ok = True
                plate_seen: List[str] = []
                for stem in sprint_edb_stems:
                    pc_name = f"{PC_EDB_PREFIX}{stem}.EDB"
                    e_pc = out_boot_by_name.get(pc_name.upper())
                    if e_pc is None or e_pc.name != pc_name:
                        pc_missing.append(pc_name)
                        continue
                    data = boot.read_entry(e_pc, verify=True)
                    first_line = b""
                    for ln in data.splitlines():
                        s = ln.strip()
                        if not s or s.startswith(b";") or s.startswith(b"//"):
                            continue
                        first_line = s
                        break
                    if (first_line.lower() !=
                            pc_name.rsplit(".", 1)[0].lower().encode("latin-1")):
                        header_ok = False
                    if (data.count(b"Filter Properties = PistonCup") != 1 or
                            b"Filter Properties = Sprint" in data):
                        filter_ok = False
                    tts = re.findall(
                        rb"(?im)^[ \t]*Track Type = ([^\r\n]+)", data)
                    if len(tts) != 1 or tts[0].strip() != b"Superspeedway":
                        tt_ok = False
                    orig = orig_raw_by_stem.get(stem.upper())
                    if orig is not None:
                        ot = re.search(
                            rb"(?im)^[ \t]*TrackTypeID[ \t]*=.*$", orig)
                        nt = re.search(
                            rb"(?im)^[ \t]*TrackTypeID[ \t]*=.*$", data)
                        if (ot is None or nt is None or
                                ot.group(0).strip() != nt.group(0).strip()):
                            ttypeid_ok = False
                    if stem.upper() in PLATE_EVENT_STEMS:
                        plate_seen.append(stem.upper())
                        if (not EDB_PISTONCUP_BLOCK_RE.search(data) or
                                EDB_SPRINT_BLOCK_RE.search(data) or
                                b"RestrictorPlate = true" not in data):
                            plate_ok = False
                check("boot_pc_edbs_present_37",
                      not pc_missing and len(sprint_edb_stems) == 37,
                      f"missing={pc_missing[:5]}")
                check("boot_pc_edbs_header_renamed", header_ok)
                check("boot_pc_edbs_filter_pistoncup", filter_ok)
                check("boot_pc_edbs_superspeedway", tt_ok)
                check("boot_pc_edbs_tracktypeid_preserved", ttypeid_ok,
                      f"orig_available={bool(orig_raw_by_stem)}")
                check("boot_pc_edbs_4_plate_blocks",
                      plate_ok and set(plate_seen) == PLATE_EVENT_STEMS,
                      f"seen={sorted(plate_seen)}")
                check("boot_michigan_pc_edb_present",
                      "3MPERFORMANCE400" in sprint_edb_stems and
                      "PC_3MPERFORMANCE400.EDB" in out_boot_by_name)
            finally:
                if src_boot is not None:
                    src_boot.close()
        report["archives"]["qkl_boot.ast"] = {"entries": boot.count}
        report["archives"]["vehicles.ast"] = {"entries": veh_arc.count}
        report["archives"]["swappables.ast"] = {"entries": sw_arc.count}
    finally:
        boot.close()

    # --- qkl_misc.ast (repacked: Daytona.gal + VTV draft clone) ---
    misc_arc = bgfa.BGFAArchive(
        bgfa.SliceSource(os.path.join(out_dir, "qkl_misc.ast")))
    try:
        exp_misc = race_fix_expected.get("misc_count")
        if exp_misc is not None:
            check("qkl_misc_entry_count", misc_arc.count == exp_misc,
                  f"{misc_arc.count} != {exp_misc}")
        day_e = car_to_n09.find_entry_ci(misc_arc, "Daytona.gal")
        check("qkl_misc_daytona_gal_present", day_e is not None)
        day_txt = misc_arc.read_entry(day_e, verify=True)
        check("qkl_misc_daytona_gal_patched",
              GAL_SPRINT_PATCHED in day_txt)
        check("qkl_misc_daytona_gal_no_unpatched_sprint",
              b'Classes="AND: Sprint"' not in day_txt)
        check("qkl_misc_daytona_gal_vanilla_lines_preserved",
              b'FileAi="Sprint - Day - AI.svm' in day_txt and
              b'FilePlayerDefault="Sprint - Day - Default.svm' in day_txt)
        vtv_e = car_to_n09.find_entry_ci(
            misc_arc, "VTV_Draft_PistonCup_TRAN.xpr")
        check("qkl_misc_vtv_pistoncup_present", vtv_e is not None)
        if vtv_e is not None:
            check("qkl_misc_vtv_pistoncup_nonempty",
                  len(misc_arc.read_entry(vtv_e, verify=True)) > 0)
        if source_dir is not None:
            src_misc = bgfa.BGFAArchive(bgfa.SliceSource(
                car_to_n09._find_case_insensitive_file(
                    source_dir, "qkl_misc.ast")))
            try:
                check("qkl_misc_source_plus_one_entry",
                      misc_arc.count == src_misc.count + 1,
                      f"{misc_arc.count} != {src_misc.count + 1}")
                src_hashes = [struct.unpack("<Q", e.hash8)[0]
                              for e in src_misc.entries]
                out_hashes = [struct.unpack("<Q", e.hash8)[0]
                              for e in misc_arc.entries]
                check("qkl_misc_existing_toc_order_preserved",
                      out_hashes[:src_misc.count] == src_hashes)
                out_by_name = {e.name.upper(): e for e in misc_arc.entries}
                check("qkl_misc_unique_names",
                      len(out_by_name) == len(misc_arc.entries))
                untouched_checked = 0
                for e_src in src_misc.entries:
                    e_out = out_by_name.get(e_src.name.upper())
                    if (e_out is None or e_out.name != e_src.name or
                            e_out.flag != e_src.flag or
                            e_out.type_index != e_src.type_index or
                            e_out.hash8 != e_src.hash8 or
                            e_out.name_raw != e_src.name_raw):
                        check("qkl_misc_untouched_directory_preserved", False,
                              f"directory mismatch {e_src.name!r}")
                    if e_src.name.lower() == "daytona.gal":
                        continue
                    if (e_out.zsize != e_src.zsize or
                            e_out.delta != e_src.delta):
                        check("qkl_misc_untouched_payload_preserved", False,
                              f"size/delta changed {e_src.name!r}")
                    pos = 0
                    while pos < e_src.zsize:
                        n = min(COPY_CHUNK, e_src.zsize - pos)
                        a = src_misc.src.read_at(e_src.offset + pos, n)
                        b = misc_arc.src.read_at(e_out.offset + pos, n)
                        if a != b:
                            check("qkl_misc_untouched_payload_preserved", False,
                                  f"bytes changed {e_src.name!r}")
                        pos += n
                    untouched_checked += 1
                check("qkl_misc_untouched_entries_preserved",
                      untouched_checked == src_misc.count - 1,
                      f"{untouched_checked} vs {src_misc.count - 1}")
            finally:
                src_misc.close()
        report["archives"]["qkl_misc.ast"] = {"entries": misc_arc.count}
    finally:
        misc_arc.close()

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
        fe_vanilla_tire = _read_entry_ci(fe, TIRE_TEMPLATE_ENTRY)
        fe_tirefcpc = _read_entry_ci(fe, f"{TIRE_TEXTURE_STEM}.xpr")
        _check_tire_assets(
            "fe", fe_vanilla_tire, fe_tirefcpc,
            _source_root_entry("qkl_fe2ig.ast", TIRE_TEMPLATE_ENTRY))
        check("boot_fe_tireface_identical",
              fe_vanilla_tire == boot_vanilla_tire)
        check("boot_fe_tirefcpc_identical",
              fe_tirefcpc == boot_tirefcpc)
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
        pc_exterior_count = 0
        pc_exterior_bad: List[str] = []
        for e in fe.entries:
            nm_low = e.name.replace("/", "\\").lower()
            if not (nm_low.startswith("pistoncup\\") and
                    nm_low.endswith("_exterior.rsf")):
                continue
            pc_exterior_count += 1
            body_data = fe.read_entry(e, verify=True)
            if (b"/tirefcpc.dds\x00" not in body_data or
                    b"/tireFace.dds\x00" in body_data):
                pc_exterior_bad.append(e.name)
        check("fe_pistoncup_exterior_rsf_count", pc_exterior_count >= 4,
              f"{pc_exterior_count}")
        check("fe_pistoncup_exteriors_use_tirefcpc",
              not pc_exterior_bad,
              f"bad={pc_exterior_bad[:5]}")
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

        # --- race-load fixes: pistoncup.hdv + pit-stop scripts ---
        hdv_txt = _read_entry_ci(fe, r"pistoncup\pistoncup.hdv")
        check("fe_pistoncup_hdv_physical_model",
              b"PhysicalModelFile=PistonCup.pm" in hdv_txt)
        check("fe_pistoncup_hdv_no_sprint_physical_model",
              b"PhysicalModelFile=Sprint.pm" not in hdv_txt)
        idle_scr = _read_entry_ci(fe, r"pistoncup\pit_stops\idle_pitcrew.scr")
        check("fe_idle_pitcrew_no_sprint_ref",
              re.search(rb"(?i)sprint\\", idle_scr) is None)
        check("fe_idle_pitcrew_has_pistoncup_ref",
              b"PISTONCUP\\" in idle_scr)
        pit_scr_clean = True
        pit_scr_count = 0
        for pe in fe.entries:
            low = pe.name.lower()
            if (low.startswith("pistoncup\\pit_stops\\") and
                    low.endswith(".scr")):
                pit_scr_count += 1
                if re.search(rb"(?i)sprint\\",
                             fe.read_entry(pe, verify=True)) is not None:
                    pit_scr_clean = False
                    break
        check("fe_all_pit_stop_scripts_no_sprint_ref",
              pit_scr_clean and pit_scr_count == 40, f"count={pit_scr_count}")

        # --- race-load fixes: overlays.ast + qkl_fe2ig root overlays ---
        ov_entry = car_to_n09.find_entry_ci(fe, "overlays.ast")
        check("fe_overlays_ast_present", ov_entry is not None)
        ov_arc = car_to_n09.open_archive_bytes(
            fe.read_entry(ov_entry, verify=True), "overlays.ast")
        exp_ov = race_fix_expected.get("overlays_count")
        if exp_ov is not None:
            check("overlays_ast_entry_count", ov_arc.count == exp_ov,
                  f"{ov_arc.count} != {exp_ov}")
        ov_hashes = [struct.unpack("<Q", x.hash8)[0] for x in ov_arc.entries]
        check("overlays_ast_hash_sorted", ov_hashes == sorted(ov_hashes))
        check("overlays_ast_unique_hashes",
              len(set(ov_hashes)) == len(ov_hashes))
        for nm in ("PISTONCUP_CARDAM_NORMAL.OVL",
                   "PISTONCUP_CARDAM_WIDESCREEN.OVL"):
            check(f"overlays_ast_cardam:{nm}",
                  car_to_n09.find_entry_ci(ov_arc, nm) is not None)
        check("overlays_ast_vtv_pistoncup",
              car_to_n09.find_entry_ci(
                  ov_arc, "VTV_DRAFT_PISTONCUP_TRAN.XPR") is not None)
        for fname, rule in OVERLAY_PISTONCUP_PATCHES.items():
            src_e = car_to_n09.find_entry_ci(ov_arc, fname)
            rule_bytes = rule[2]
            check(f"overlays_ast_rule:{fname}",
                  src_e is not None and
                  rule_bytes in ov_arc.read_entry(src_e, verify=True))
        for nm, needle in (
                ("OverlayDraft_normal.ovl", b"PistonCup=VTV_Draft_PistonCup_TRAN"),
                ("OverlayDraft_widescreen.ovl", b"PistonCup=VTV_Draft_PistonCup_TRAN"),
                ("OverlayCarProfile_normal.ovl", b"PistonCup=CoTprofile_TRAN"),
                ("OverlayCarProfile_widescreen.ovl", b"PistonCup=CoTprofile_TRAN")):
            re_ov = car_to_n09.find_entry_ci(fe, nm)
            check(f"fe_root_overlay_rule:{nm}",
                  re_ov is not None and
                  needle in fe.read_entry(re_ov, verify=True))
        for nm in ("PistonCup_CarDam_normal.ovl",
                   "PistonCup_CarDam_widescreen.ovl"):
            check(f"fe_root_cardam:{nm}",
                  car_to_n09.find_entry_ci(fe, nm) is not None)
        report["archives"]["overlays.ast"] = {"entries": ov_arc.count}

        # --- race-load fixes: pitmanager.ast cloned series pit archives ---
        pm_entry = car_to_n09.find_entry_ci(fe, "pitmanager.ast")
        check("fe_pitmanager_present", pm_entry is not None)
        pm_arc = car_to_n09.open_archive_bytes(
            fe.read_entry(pm_entry, verify=True), "pitmanager.ast")
        exp_pm = race_fix_expected.get("pitmanager_count")
        if exp_pm is not None:
            check("pitmanager_entry_count", pm_arc.count == exp_pm,
                  f"{pm_arc.count} != {exp_pm}")
        pm_hashes = [struct.unpack("<Q", x.hash8)[0] for x in pm_arc.entries]
        check("pitmanager_hash_sorted", pm_hashes == sorted(pm_hashes))
        check("pitmanager_unique_hashes",
              len(set(pm_hashes)) == len(pm_hashes))
        for nm, exp_count in (("PIT_PISTONCUP.AST", 100),
                              ("PITANIM_PISTONCUP_RS.AST", 332),
                              ("PITANIM_PISTONCUP_LS.AST", 294)):
            sub_e = car_to_n09.find_entry_ci(pm_arc, nm)
            check(f"pitmanager_child_present:{nm}", sub_e is not None)
            if sub_e is None:
                continue
            sub_arc = car_to_n09.open_archive_bytes(
                pm_arc.read_entry(sub_e, verify=True), nm)
            check(f"pitmanager_child_count:{nm}",
                  sub_arc.count == exp_count,
                  f"{sub_arc.count} != {exp_count}")
            sub_hashes = [struct.unpack("<Q", x.hash8)[0]
                          for x in sub_arc.entries]
            check(f"pitmanager_child_hash_sorted:{nm}",
                  sub_hashes == sorted(sub_hashes))
            check(f"pitmanager_child_unique_hashes:{nm}",
                  len(set(sub_hashes)) == len(sub_hashes))
            check(f"pitmanager_child_fnv_hashes:{nm}",
                  all(struct.unpack("<Q", x.hash8)[0] == fnv1a64(x.name)
                      for x in sub_arc.entries))
            check(f"pitmanager_child_prefix:{nm}",
                  all(x.name.startswith("PISTONCUP\\")
                      for x in sub_arc.entries))
            if nm == "PIT_PISTONCUP.AST":
                scr_count = 0
                scr_hits = 0
                for x in sub_arc.entries:
                    if x.name.lower().endswith(".scr"):
                        scr_count += 1
                        if re.search(rb"(?i)sprint\\",
                                     sub_arc.read_entry(x, verify=True)):
                            scr_hits += 1
                check("pitmanager_pit_pistoncup_scripts_clean",
                      scr_count == 79 and scr_hits == 0,
                      f"scr={scr_count} hits={scr_hits}")
        report["archives"]["pitmanager.ast"] = {"entries": pm_arc.count}

        # --- race-load fixes: nested track .AST .GAL/.EDB entries ---
        track_total = 0
        track_gal_patched = 0
        track_gal_unpatched = 0
        track_edb_patched = 0
        track_edb_unpatched = 0
        track_gal_patched_by_ast: Dict[str, int] = {}
        michigan_ok = False
        fe_out_path = os.path.join(out_dir, "qkl_fe2ig.ast")
        fe_out_by_name = {e.name.upper(): e for e in fe.entries}
        alias_entry_names = (
            {f"{PC_EDB_PREFIX}{s}.AST".lower() for s in sprint_edb_stems}
            if superspeedway_workaround else set())
        for te_outer in fe.entries:
            low = te_outer.name.lower()
            if (not low.endswith(".ast") or low in NON_TRACK_ROOT_ASTS or
                    low in alias_entry_names):
                continue
            track_total += 1
            tsrc = bgfa.SliceSource(
                fe_out_path, base=te_outer.offset, size=te_outer.zsize)
            tarc = bgfa.BGFAArchive(tsrc)
            try:
                for te in tarc.entries:
                    tlow = te.name.lower()
                    if tlow.endswith(".gal"):
                        d = tarc.read_entry(te, verify=True)
                        if GAL_SPRINT_PATCHED in d:
                            track_gal_patched += 1
                            track_gal_patched_by_ast[low] = (
                                track_gal_patched_by_ast.get(low, 0) + 1)
                        elif b'Classes="AND: Sprint"' in d:
                            track_gal_unpatched += 1
                        if (low == "3mperformance400.ast" and
                                tlow == "michigan.gal"):
                            michigan_ok = (
                                GAL_SPRINT_PATCHED in d and
                                b'Classes="AND: Sprint"' not in d and
                                b'FileAi="Sprint - Mic - AI.svm' in d)
                    elif tlow.endswith(".edb"):
                        d = tarc.read_entry(te, verify=True)
                        if EDB_SPRINT_PATCHED in d:
                            track_edb_patched += 1
                        elif re.search(
                                rb"Filter Properties = Sprint(?:\r|\n|$)", d):
                            track_edb_unpatched += 1
            finally:
                tarc.close()
        exp_tracks = race_fix_expected.get("track_count")
        if exp_tracks is not None:
            check("tracks_total_ast_count", track_total == exp_tracks,
                  f"{track_total} != {exp_tracks}")
        exp_gal = race_fix_expected.get("track_gal_patched")
        if exp_gal is not None:
            check("tracks_gal_patched_count", track_gal_patched == exp_gal,
                  f"{track_gal_patched} != {exp_gal}")
        check("tracks_gal_no_unpatched_sprint", track_gal_unpatched == 0,
              f"{track_gal_unpatched}")
        exp_edb = race_fix_expected.get("track_edb_patched")
        if exp_edb is not None:
            check("tracks_edb_patched_count", track_edb_patched == exp_edb,
                  f"{track_edb_patched} != {exp_edb}")
        if superspeedway_workaround:
            check("tracks_edb_untouched_vanilla",
                  track_edb_patched == 0 and track_edb_unpatched == 37,
                  f"patched={track_edb_patched} "
                  f"unpatched={track_edb_unpatched}")
        else:
            check("tracks_edb_no_unpatched_sprint", track_edb_unpatched == 0,
                  f"{track_edb_unpatched}")
        check("tracks_michigan_gal_patched", michigan_ok)

        if superspeedway_workaround:
            check("fe_pc_alias_source_stems_37",
                  len(sprint_edb_stems) == 37,
                  f"{len(sprint_edb_stems)}")
            alias_missing: List[str] = []
            alias_field_mismatch: List[str] = []
            alias_gal_fail: List[str] = []
            for stem in sprint_edb_stems:
                alias_name = f"{PC_EDB_PREFIX}{stem}.AST"
                target_lower = f"{stem}.AST".lower()
                alias_e = fe_out_by_name.get(alias_name.upper())
                target_e = fe_out_by_name.get(target_lower.upper())
                if (alias_e is None or alias_e.name != alias_name or
                        target_e is None):
                    alias_missing.append(alias_name)
                    continue
                if (alias_e.hash8 !=
                        struct.pack("<Q", fnv1a64(alias_e.name))):
                    alias_field_mismatch.append(f"{alias_name}:hash")
                if (alias_e.offset, alias_e.zsize, alias_e.delta) != (
                        target_e.offset, target_e.zsize, target_e.delta):
                    alias_field_mismatch.append(f"{alias_name}:offset")
                if (alias_e.flag, alias_e.type_index) != (
                        target_e.flag, target_e.type_index):
                    alias_field_mismatch.append(f"{alias_name}:meta")
                if track_gal_patched_by_ast.get(target_lower, 0) < 1:
                    alias_gal_fail.append(alias_name)
            check("fe_pc_ast_aliases_present_37",
                  not alias_missing and len(sprint_edb_stems) == 37,
                  f"missing={alias_missing[:5]}")
            check("fe_pc_ast_aliases_reuse_target_payload",
                  not alias_field_mismatch,
                  f"mismatches={alias_field_mismatch[:5]}")
            check("fe_pc_ast_aliases_contain_patched_gal",
                  not alias_gal_fail,
                  f"fail={alias_gal_fail[:5]}")
            # Explicit Michigan alias check reading through PC_3MPERFORMANCE400.AST.
            mi_alias_name = "PC_3MPERFORMANCE400.AST"
            mi_alias = fe_out_by_name.get(mi_alias_name.upper())
            mi_target = fe_out_by_name.get("3MPERFORMANCE400.AST")
            mi_alias_ok = False
            if (mi_alias is not None and mi_target is not None and
                    (mi_alias.offset, mi_alias.zsize, mi_alias.delta) ==
                    (mi_target.offset, mi_target.zsize, mi_target.delta)):
                mi_arc = bgfa.BGFAArchive(bgfa.SliceSource(
                    fe_out_path, base=mi_alias.offset, size=mi_alias.zsize))
                try:
                    mi_gal = car_to_n09.find_entry_ci(mi_arc, "michigan.gal")
                    if mi_gal is not None:
                        d = mi_arc.read_entry(mi_gal, verify=True)
                        mi_alias_ok = (
                            GAL_SPRINT_PATCHED in d and
                            b'Classes="AND: Sprint"' not in d and
                            b'FileAi="Sprint - Mic - AI.svm' in d)
                finally:
                    mi_arc.close()
            check("fe_pc_michigan_alias_gal_patched", mi_alias_ok)
            if source_dir is not None:
                src_fe_size = os.path.getsize(
                    car_to_n09._find_case_insensitive_file(
                        source_dir, "qkl_fe2ig.ast"))
                out_fe_size = os.path.getsize(fe_out_path)
                check("qkl_fe2ig_alias_zero_copy_size",
                      src_fe_size <= out_fe_size <
                      src_fe_size + 256 * 1024 * 1024,
                      f"out={out_fe_size} src={src_fe_size} "
                      f"delta={out_fe_size - src_fe_size}")

        report["archives"]["qkl_fe2ig.ast"] = {
            "entries": fe.count,
            "size": os.path.getsize(fe_out_path),
        }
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
def _resolve_pcrs_zip(zip_path: str, work_dir: str) -> str:
    """Accept either PCRS2006.zip directly or the outer MediaFire release zip."""
    abs_zip = os.path.abspath(zip_path)
    if not os.path.isfile(abs_zip):
        raise FileNotFoundError(f"PCRS2006 zip not found: {abs_zip}")
    with zipfile.ZipFile(abs_zip, "r") as zf:
        names = zf.namelist()
        if any(n.lower().endswith("cars/cars.lst") or n.lower().endswith("make_a.3do")
               for n in names):
            return abs_zip
        nested = [n for n in names if n.lower().endswith("pcrs2006.zip")]
        if nested:
            dst = os.path.join(work_dir, "PCRS2006.zip")
            info = zf.getinfo(nested[0])
            if not (os.path.isfile(dst) and os.path.getsize(dst) == info.file_size):
                print(f"    unpacking nested {nested[0]} -> {dst} ...")
                with zf.open(info, "r") as src, open(dst, "wb") as out:
                    shutil.copyfileobj(src, out, 1024 * 1024)
            return dst
    raise BuildError(f"{abs_zip} does not contain PCRS2006 mod files or nested PCRS2006.zip")


# Main build
# ---------------------------------------------------------------------------
def build_pistoncup_series(extracted_dir: str, zip_path: str, out_dir: str,
                           work_dir: Optional[str], preset: str = "trio",
                           superspeedway_workaround: bool = True,
                           jobs: int = 0,
                           write_previews: bool = True) -> dict:
    if preset not in ("trio", "full"):
        raise ValueError(f"--preset must be trio or full, got {preset!r}")
    if jobs <= 0:
        jobs = max(1, min(os.cpu_count() or 1, 8))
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
    zip_path = _resolve_pcrs_zip(zip_path, work_dir)
    repack_dir = os.path.join(work_dir, "repack")
    assets_dir = os.path.join(work_dir, "assets")
    os.makedirs(repack_dir, exist_ok=True)
    os.makedirs(assets_dir, exist_ok=True)
    report: dict = {
        "tool": "build_pistoncup_series.py",
        "preset": preset,
        "superspeedway_workaround": bool(superspeedway_workaround),
        "source_dir": source_dir,
        "out_dir": out_dir,
        "work_dir": work_dir,
        "steps": {},
        "started": time.strftime("%Y-%m-%d %H:%M:%S"),
    }

    # ---- 1. Preset specs + load selected cars from PCRS2006.zip ----
    print(f"[1/10] loading preset '{preset}' cars from {zip_path} ...")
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
    print("[2/10] reading vanilla root archives (qkl_boot, qkl_fe2ig, qkl_misc) ...")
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
            "tireface": _read_entry_ci(boot_arc, TIRE_TEMPLATE_ENTRY),
            "srs": _read_entry_ci(boot_arc, "SPRINT.SRS").decode("latin-1"),
        }

        # ---- 3. Series-level artwork, SRS, GDB clones ----
        print("[3/10] generating Piston Cup series artwork + SRS/GDB clones ...")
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
        # Piston Cup-only white LIGHTYEAR tire sidewalls (vanilla tireface untouched).
        lightyear_dir = os.path.join(assets_dir, "preview")
        os.makedirs(lightyear_dir, exist_ok=True)
        lightyear_xpr = make_lightyear_tireface_xpr(
            templates["tireface"], zip_path, preview_dir=lightyear_dir)
        report["steps"]["series_assets"] = {
            "srs_bytes": len(srs_bytes),
            "gdb_clones": {k: len(v) for k, v in gdb_blobs.items()},
            "logo_bytes": len(logo_xpr),
            "logo3d_bytes": len(logo3d_xpr),
            "background_bytes": len(background_xpr),
            "default_teamobjects_bytes": len(default_teamobjects),
            "tirefcpc_bytes": len(lightyear_xpr),
        }

        # ---- 4. Convert NR2003 exterior bodies (one RSF per unique make) ----
        print("[4/10] converting exterior 3D bodies from PCRS2006 make_a.3do ...")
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
        worker_count = max(1, min(jobs, len(specs)))
        print(f"[5/10] generating per-car assets for {len(specs)} car(s) "
              f"(workers={worker_count}, previews={'on' if write_previews else 'off'}) ...")
        assets_by_car: Dict[str, dict] = {}
        if worker_count == 1:
            for i, spec in enumerate(specs, 1):
                car = cars_by_file[spec.car_file.lower()]
                assets = generate_car_assets(
                    spec, car, templates, assets_dir, write_previews=write_previews)
                assets_by_car[spec.car_file.lower()] = assets
                print(f"    [{i:2d}/{len(specs)}] {spec.mfr}/{spec.folder} {spec.driver} "
                      f"#{spec.number} color={spec.color} sec={spec.sec_color} "
                      f"({assets['seconds']}s)", flush=True)
        else:
            worker_templates = {
                k: templates[k] for k in (
                    "veh", "alt", "paint_col", "teamobjects",
                    "driverphoto", "numberbig", "numbersmall", "mapnumber",
                )
            }
            spec_by_key = {s.car_file.lower(): s for s in specs}
            tasks = [
                (
                    spec,
                    cars_by_file[spec.car_file.lower()].filename,
                    cars_by_file[spec.car_file.lower()].data,
                    assets_dir,
                    write_previews,
                )
                for spec in specs
            ]
            with concurrent.futures.ProcessPoolExecutor(
                max_workers=worker_count,
                initializer=_car_worker_init,
                initargs=(worker_templates,),
            ) as pool:
                done_count = 0
                futures = [pool.submit(_car_worker_task, t) for t in tasks]
                for fut in concurrent.futures.as_completed(futures):
                    key, updated_spec, assets = fut.result()
                    done_count += 1
                    main_spec = spec_by_key[key]
                    main_spec.color = updated_spec.color
                    main_spec.sec_color = updated_spec.sec_color
                    assets_by_car[key] = assets
                    print(f"    [{done_count:2d}/{len(specs)}] {main_spec.mfr}/{main_spec.folder} "
                          f"{main_spec.driver} #{main_spec.number} "
                          f"color={main_spec.color} sec={main_spec.sec_color} "
                          f"({assets['seconds']}s)", flush=True)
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
        print("[6/10] repacking + verifying nested archives (full payload checks) ...")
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

        # ---- 7. Race-load fixes (P0/P1) ----
        print("[7/10] building race-load fix archives ...")
        # 7a. qkl_fe2ig.ast nested archives: tracks, pit manager, overlays
        track_repls, track_info = _patch_track_archives(
            fe_arc, repack_dir, patch_edb=not superspeedway_workaround)
        print(f"    patched track .GAL={track_info['gal_patched']} "
              f".EDB={track_info['edb_patched']} across "
              f"{track_info['tracks_repacked']}/{track_info['tracks_total']} "
              f"track ASTs")
        pm_out, pm_info = _build_pitmanager_archive(fe_arc, repack_dir)
        print(f"    rebuilt pitmanager.ast: {pm_info['entries']} entries "
              f"(+{len(pm_info['added_names'])}: "
              f"{', '.join(pm_info['added_names'])})")
        ov_out, ov_root_repls, ov_root_adds, ov_info = (
            _build_overlays_assets(fe_arc, repack_dir))
        print(f"    rebuilt overlays.ast: {ov_info['overlays_entries']} entries "
              f"(+{len(ov_info['overlays_added'])}), patched 4 overlay .ovl "
              f"in overlays.ast + qkl_fe2ig root")
        # 7b. qkl_misc.ast: Daytona.gal + VTV draft clone (repacked, not linked)
        misc_gal_e = car_to_n09.find_entry_ci(misc_arc, "Daytona.gal")
        if misc_gal_e is None:
            raise KeyError("qkl_misc.ast: Daytona.gal not found")
        misc_gal_new, misc_gal_n = _patch_gal_sprint(
            misc_arc.read_entry(misc_gal_e, verify=True),
            "qkl_misc.ast!Daytona.gal")
        if misc_gal_n != 1:
            raise BuildError("qkl_misc.ast!Daytona.gal: Sprint entry not found")
        misc_vtv_e = car_to_n09.find_entry_ci(
            misc_arc, "VTV_Draft_Sprint_TRAN.xpr")
        if misc_vtv_e is None:
            raise KeyError("qkl_misc.ast: VTV_Draft_Sprint_TRAN.xpr not found")
        misc_adds = [Addition(
            "VTV_Draft_PistonCup_TRAN.xpr",
            misc_arc.read_entry(misc_vtv_e, verify=True),
            misc_vtv_e.name)]
        misc_repls = {misc_gal_e.index: misc_gal_new}
        misc_out = os.path.join(repack_dir, "qkl_misc.ast")
        misc_rep = repack_archive_with_additions(
            misc_arc, misc_repls, misc_adds, misc_out, label="qkl_misc.ast")
        misc_ver = verify_added_archive(
            misc_arc, misc_out, misc_adds, misc_repls, label="qkl_misc.ast",
            full=False, sample_untouched=8)
        misc_rep.update(misc_ver)
        misc_rep["added_names"] = [a.name for a in misc_adds]
        print(f"    verified qkl_misc.ast: {misc_ver['entries']} entries "
              f"(+{len(misc_adds)}), replaced={misc_ver['replaced_checked']}")
        report["steps"]["race_fixes"] = {
            "tracks": track_info,
            "pitmanager": pm_info,
            "overlays": ov_info,
            "qkl_misc": misc_rep,
        }

        # ---- 8. qkl_boot.ast ----
        print("[8/10] repacking + verifying qkl_boot.ast ...")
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
            Addition(f"{TIRE_TEXTURE_STEM}.xpr", lightyear_xpr,
                     TIRE_TEMPLATE_ENTRY),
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
        # sub_822A9120 dereferences NULL+4 at startup.
        #
        # Default (superspeedway_workaround=True): leave all 37 vanilla Sprint
        # .EDBs 100% byte-identical and add 37 PistonCup-only PC_<EVENT>.EDB
        # clones (Filter=PistonCup, Track Type=Superspeedway -> valid 7-entry
        # clutch table index 3 = 0.96) + zero-copy PC_<EVENT>.AST aliases in
        # qkl_fe2ig.ast.  With --no-superspeedway-workaround keep the old
        # shared-EDB behavior (tag Sprint EDBs with ", PistonCup").
        fe_aliases: List[AliasEntry] = []
        if superspeedway_workaround:
            fe_by_lower = {e.name.lower(): e.name for e in fe_arc.entries}
            pc_edb_count = 0
            pc_plate_seen: List[str] = []
            for e in boot_arc.entries:
                if not e.name.lower().endswith(".edb"):
                    continue
                raw = boot_arc.read_entry(e, verify=True)
                if b"Filter Properties = Sprint" not in raw:
                    continue
                new_name, new_data, had_plate_block = _build_pc_edb(
                    e.name, raw, boot_arc.cfg.name_size)
                boot_adds.append(Addition(new_name, new_data, e.name))
                pc_edb_count += 1
                stem = e.name.rsplit(".", 1)[0]
                if had_plate_block:
                    pc_plate_seen.append(stem.upper())
                target_name = fe_by_lower.get(stem.lower() + ".ast")
                if target_name is None:
                    raise BuildError(
                        f"{e.name}: matching track AST {stem}.AST not found "
                        f"in qkl_fe2ig.ast")
                alias_name = f"{PC_EDB_PREFIX}{stem}.AST"
                if len(alias_name.encode("latin-1")) >= fe_arc.cfg.name_size:
                    raise BuildError(
                        f"alias name {alias_name!r} too long for qkl_fe2ig "
                        f"name field")
                fe_aliases.append(AliasEntry(alias_name, target_name))
            if pc_edb_count != 37:
                raise BuildError(
                    f"expected 37 vanilla Sprint .EDBs, found {pc_edb_count}")
            if set(pc_plate_seen) != PLATE_EVENT_STEMS:
                raise BuildError(
                    f"expected plate Sprint blocks {sorted(PLATE_EVENT_STEMS)}, "
                    f"found {sorted(pc_plate_seen)}")
            if len(fe_aliases) != 37:
                raise BuildError(
                    f"expected 37 PC_*.AST aliases, built {len(fe_aliases)}")
            all_edb_total = sum(
                1 for e in boot_arc.entries
                if e.name.lower().endswith(".edb")) + pc_edb_count
            if all_edb_total != 123 or all_edb_total > 128:
                raise BuildError(
                    f"qkl_boot EDB scan table has {all_edb_total} entries "
                    f"(expected 123 <= 128)")
            print(f"    built {pc_edb_count} PC_*.EDB clones "
                  f"(4 plate blocks: {', '.join(sorted(pc_plate_seen))}) + "
                  f"{len(fe_aliases)} zero-copy PC_*.AST aliases; "
                  f"vanilla Sprint .EDBs untouched; total .EDBs={all_edb_total}")
        else:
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

        # ---- 9. qkl_fe2ig.ast ----
        print("[9/10] repacking + verifying qkl_fe2ig.ast (streaming 2.3 GB) ...")
        fe_adds: List[Addition] = []
        fe_adds += _clone_sprint_shared_assets(fe_arc)
        fe_adds.append(Addition(r"pistoncup\pistoncup_logo3d.xpr",
                                logo3d_xpr, TPL_SPRINT_LOGO3D_FE))
        fe_adds.append(Addition(f"{TIRE_TEXTURE_STEM}.xpr",
                                lightyear_xpr, TIRE_TEMPLATE_ENTRY))
        fe_adds += ov_root_adds
        seen_fe = {a.name.upper() for a in fe_adds}
        for make, info in sorted(body_infos.items()):
            nm = f"{SERIES_FOLDER}\\{info['mfr'].lower()}\\{info['body_file']}"
            if nm.upper() in seen_fe:
                raise BuildError(f"duplicate fe addition {nm}")
            seen_fe.add(nm.upper())
            fe_adds.append(Addition(nm, info["bytes"], TPL_EXTERIOR_RSF))
        pm_entry = car_to_n09.find_entry_ci(fe_arc, "pitmanager.ast")
        ov_entry = car_to_n09.find_entry_ci(fe_arc, "overlays.ast")
        if pm_entry is None or ov_entry is None:
            raise KeyError("pitmanager.ast / overlays.ast missing in qkl_fe2ig.ast")
        fe_repls: Dict[int, object] = {
            paint_entry.index: paint_new_data,
            pm_entry.index: pm_out,
            ov_entry.index: ov_out,
        }
        for idx in list(track_repls) + list(ov_root_repls):
            if idx in fe_repls:
                raise BuildError(f"duplicate qkl_fe2ig replacement index {idx}")
        fe_repls.update(track_repls)
        fe_repls.update(ov_root_repls)
        fe_tmp = os.path.join(out_dir, "qkl_fe2ig.ast.tmp")
        fe_rep = _repack_archive_streaming(
            fe_arc, fe_repls, fe_adds, fe_tmp, label="qkl_fe2ig.ast",
            aliases=fe_aliases)
        fe_ver = _verify_streamed_added_archive(
            fe_arc, fe_tmp, fe_adds, fe_repls, label="qkl_fe2ig.ast",
            sample_untouched=8, aliases=fe_aliases)
        fe_rep.update(fe_ver)
        fe_rep["added_names"] = [a.name for a in fe_adds]
        fe_rep["alias_names"] = [a.name for a in fe_aliases]
        fe_final = os.path.join(out_dir, "qkl_fe2ig.ast")
        os.replace(fe_tmp, fe_final)
        fe_rep["path"] = fe_final
        report["steps"]["qkl_fe2ig_repack"] = fe_rep
        print(f"    verified qkl_fe2ig.ast: {fe_ver['entries']} entries "
              f"(+{len(fe_adds)}), replaced={fe_ver['replaced_checked']}, "
              f"hash_sorted={fe_ver['hash_sort_preserved']}")

        # ---- 10. Output folder + final verification ----
        print("[10/10] writing output folder + final verification ...")
        for src, dst in (
                (boot_out, os.path.join(out_dir, "qkl_boot.ast")),
                (misc_out, os.path.join(out_dir, "qkl_misc.ast"))):
            tmp = dst + ".tmp"
            if os.path.exists(tmp):
                os.unlink(tmp)
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)
        print(f"    qkl_misc.ast: repacked copy "
              f"({os.path.getsize(os.path.join(out_dir, 'qkl_misc.ast')):,} bytes)")
        linked = {}
        for name in ("default.xex", "storages.ast", "qkl_interface.ast",
                     "qkl_stream.ast"):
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
        race_fix_expected = {
            "misc_count": misc_arc.count + len(misc_adds),
            "overlays_count": ov_info["overlays_entries"],
            "pitmanager_count": pm_info["entries"],
            "track_count": track_info["tracks_total"],
            "track_gal_patched": track_info["gal_patched"],
            "track_edb_patched": track_info["edb_patched"],
        }
        final = verify_pistoncup_output(
            out_dir, specs, body_infos, assets_by_car,
            expected_boot_count=boot_arc.count + len(boot_adds),
            expected_fe_count=fe_arc.count + len(fe_adds) + len(fe_aliases),
            expected_veh_count=veh_arc.count + len(veh_adds),
            expected_sw_count=sw_arc.count + len(sw_adds),
            expected_sprint_ast_count=sprint_arc.count + len(use_sprint_adds),
            expected_mapnum_count=(mapnum_arc.count + len(use_mapnum_adds)
                                   if use_mapnum_adds else mapnum_arc.count),
            sorted_flags=sorted_flags,
            source_dir=source_dir,
            race_fix_expected=race_fix_expected,
            superspeedway_workaround=superspeedway_workaround,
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
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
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
    ap.add_argument("--jobs", type=int, default=0,
                    help="parallel worker processes for per-car textures (0 = auto, up to 8)")
    ap.add_argument("--no-previews", dest="write_previews",
                    action="store_false", default=True,
                    help="skip writing per-car debug PNG previews under work/ (faster install)")
    ap.add_argument("--no-superspeedway-workaround", dest="superspeedway_workaround",
                    action="store_false", default=True,
                    help="disable the PC_<EVENT>.EDB/AST zero-copy 37-track "
                         "clutch workaround (use once NOBK patches 0x8233775c)")
    args = ap.parse_args(argv)
    try:
        build_pistoncup_series(
            extracted_dir=args.extracted_dir,
            zip_path=args.zip,
            out_dir=args.out_dir,
            work_dir=args.work_dir,
            preset=args.preset,
            superspeedway_workaround=args.superspeedway_workaround,
            jobs=args.jobs,
            write_previews=args.write_previews,
        )
        return 0
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
