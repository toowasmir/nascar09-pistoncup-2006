"""Parser for Papyrus NR2003 `.cup.car` files (PCRS2006 roster + paint schemes).

A `.cup.car` is a FRAC chunk container:

    FRAC  u32(0)  u32(body_size)   child chunks...
    child: reversed-FourCC u32(0) u32(size) payload
    optional 0x20 padding bytes may sit between sibling chunks

Chunks in every PCRS2006 car:
    CTYP  u32 car class (bit31 flag; low bits = 1 for cup)
    CINI  CRLF INI text: AI ratings + [Driver] metadata
    CTEX  embedded MIP texture: 4096x2048 DXT1 paint scheme (13 mips)
    CREW  embedded MIP texture: 512x512 DXT1 crew/pit texture (10 mips)

`CTEX` is the car's paint scheme atlas (the `card.mip` referenced by the
3DO).  Decoding is done with `mip_reader`.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import struct
import sys
import zipfile
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from PIL import Image

try:  # package import
    from .mip_reader import MipTexture, MipError
except ImportError:  # direct script / sys.path use
    from mip_reader import MipTexture, MipError


class CarError(ValueError):
    pass


def parse_ini(text: str) -> "OrderedDict[str, OrderedDict[str, str]]":
    """Parse Papyrus CRLF INI text preserving section/key order."""
    sections: "OrderedDict[str, OrderedDict[str, str]]" = OrderedDict()
    cur: Optional[OrderedDict[str, str]] = None
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            name = line[1:-1].strip()
            cur = sections.setdefault(name, OrderedDict())
            continue
        if "=" in line and cur is not None:
            k, v = line.split("=", 1)
            cur[k.strip()] = v.strip()
    return sections


def parse_frac_chunks(data: bytes) -> Tuple[bytes, "OrderedDict[str, bytes]"]:
    """Split a FRAC container into chunks, handling optional 0x20 padding."""
    if len(data) < 12 or data[:4] != b"FRAC":
        raise CarError("not a FRAC container")
    flags, body_size = struct.unpack_from("<II", data, 4)
    chunks: "OrderedDict[str, bytes]" = OrderedDict()
    off = 12
    n = len(data)
    while off < n:
        # between sibling chunks the writer may emit one or two 0x20 bytes
        while off < n and data[off] == 0x20:
            off += 1
        if off >= n:
            break
        if off + 12 > n:
            raise CarError(f"truncated chunk header at 0x{off:x}")
        raw_tag = data[off:off + 4]
        tag = raw_tag[::-1].decode("latin-1")
        cflags, size = struct.unpack_from("<II", data, off + 4)
        start = off + 12
        end = start + size
        if end > n:
            raise CarError(f"chunk {tag!r} at 0x{off:x} extends past EOF")
        chunks[tag] = data[start:end]
        off = end
    return data[12:12 + body_size], chunks


@dataclass
class CupCar:
    filename: str
    data: bytes
    ctyp: int = 0
    ini_text: str = ""
    ini: Dict[str, Dict[str, str]] = field(default_factory=dict)
    chunks: Dict[str, bytes] = field(default_factory=dict)
    _ctex: Optional[MipTexture] = field(default=None, repr=False)
    _crew: Optional[MipTexture] = field(default=None, repr=False)

    @classmethod
    def from_bytes(cls, filename: str, data: bytes) -> "CupCar":
        body, chunks = parse_frac_chunks(data)
        if "CTYP" not in chunks or "CINI" not in chunks:
            raise CarError(f"{filename}: missing CTYP/CINI (chunks={list(chunks)})")
        ctyp = struct.unpack("<I", chunks["CTYP"][:4])[0]
        ini_text = chunks["CINI"].decode("latin-1")
        car = cls(
            filename=filename,
            data=data,
            ctyp=ctyp,
            ini_text=ini_text,
            ini=parse_ini(ini_text),
            chunks=chunks,
        )
        return car

    # metadata accessors ---------------------------------------------------
    def get(self, section: str, key: str, default: str = "") -> str:
        return self.ini.get(section, {}).get(key, default)

    def driver(self) -> Dict[str, str]:
        out = {
            "first_name": self.get("Driver", "first_name"),
            "last_name": self.get("Driver", "last_name"),
            "car_number": self.get("Driver", "car_number").strip(),
            "car_make": self.get("Driver", "car_make"),
            "car_class": self.get("Driver", "car_class"),
            "sponsor": self.get("Driver", "sponsor"),
            "team_name": self.get("Driver", "team_name"),
            "home_town": self.get("Driver", "home_town"),
            "birth_date": self.get("Driver", "birth_date"),
        }
        try:
            out["car_make_int"] = int(out["car_make"])
        except ValueError:
            out["car_make_int"] = None
        try:
            out["car_class_int"] = int(out["car_class"])
        except ValueError:
            out["car_class_int"] = None
        out["full_name"] = f"{out['first_name']} {out['last_name']}".strip()
        return out

    def ai_mean(self) -> Dict[str, float]:
        return {k: float(v) for k, v in self.ini.get("AIParamMean", {}).items()}

    def ai_deviation(self) -> Dict[str, float]:
        return {k: float(v) for k, v in self.ini.get("AIParamDeviation", {}).items()}

    def stats(self) -> Dict[str, Dict[str, int]]:
        out: Dict[str, Dict[str, int]] = {}
        for sec in ("CareerStats", "CurrentYearStats"):
            d: Dict[str, int] = {}
            for k, v in self.ini.get(sec, {}).items():
                try:
                    d[k] = int(v)
                except ValueError:
                    d[k] = 0
            out[sec] = d
        return out

    @property
    def has_livery(self) -> bool:
        return "CTEX" in self.chunks

    @property
    def has_crew(self) -> bool:
        return "CREW" in self.chunks

    def livery_texture(self) -> MipTexture:
        if self._ctex is None:
            if "CTEX" not in self.chunks:
                raise CarError(f"{self.filename}: no CTEX chunk")
            self._ctex = MipTexture.from_bytes(self.chunks["CTEX"])
        return self._ctex

    def crew_texture(self) -> MipTexture:
        if self._crew is None:
            if "CREW" not in self.chunks:
                raise CarError(f"{self.filename}: no CREW chunk")
            self._crew = MipTexture.from_bytes(self.chunks["CREW"])
        return self._crew

    def livery_image(self) -> Image.Image:
        return self.livery_texture().image(-1)

    def crew_image(self) -> Image.Image:
        return self.crew_texture().image(-1)

    def metadata(self, include_texture_meta: bool = True) -> dict:
        d = {
            "file": self.filename,
            "driver": self.driver(),
            "ai_mean": self.ai_mean(),
            "ai_deviation": self.ai_deviation(),
            "stats": self.stats(),
            "ctyp": self.ctyp,
            "ctyp_flag": bool(self.ctyp & 0x80000000),
            "ctyp_class": self.ctyp & 0x7FFFFFFF,
            "chunks": [
                {"tag": tag, "size": len(payload)} for tag, payload in self.chunks.items()
            ],
        }
        if include_texture_meta:
            for key, fn in (("ctex", "CTEX"), ("crew", "CREW")):
                if fn in self.chunks:
                    try:
                        mt = MipTexture.from_bytes(self.chunks[fn])
                        md = mt.metadata()
                        # keep manifest compact but informative
                        md["levels"] = [
                            {
                                "width": l["width"],
                                "height": l["height"],
                                "format": l["format"],
                                "compressed": l["compressed"],
                                "stored_size": l["stored_size"],
                                "raw_size": l["raw_size"],
                            }
                            for l in md["levels"]
                        ]
                        d[key] = md
                    except Exception as exc:  # pragma: no cover
                        d[key] = {"error": str(exc)}
        return d


# ---------------------------------------------------------------------------
# Collections / roster
# ---------------------------------------------------------------------------

def load_cars_from_zip(zip_path, pattern: str = ".cup.car") -> "OrderedDict[str, CupCar]":
    out: "OrderedDict[str, CupCar]" = OrderedDict()
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            if info.is_dir() or not info.filename.lower().endswith(pattern):
                continue
            data = z.read(info.filename)
            name = info.filename.replace("\\", "/").split("/")[-1]
            out[name] = CupCar.from_bytes(name, data)
    return out


def load_cars_from_dir(dir_path) -> "OrderedDict[str, CupCar]":
    out: "OrderedDict[str, CupCar]" = OrderedDict()
    for p in sorted(Path(dir_path).iterdir()):
        if p.is_file() and p.name.lower().endswith(".cup.car"):
            out[p.name] = CupCar.from_bytes(p.name, p.read_bytes())
    return out


def parse_cars_lst(text: str) -> List[dict]:
    """Parse a cars .lst roster: each line is `[+-]filename`."""
    out = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if not line:
            continue
        active = line[0] == "+"
        fname = line[1:].strip() if line[0] in "+-" else line
        out.append({"active": active, "file": fname})
    return out


def load_zip_text(zip_path, member_suffix: str) -> Optional[str]:
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            nm = info.filename.replace("\\", "/")
            if nm.lower().endswith(member_suffix.lower()):
                return z.read(info.filename).decode("latin-1")
    return None


def build_roster_manifest(zip_path) -> dict:
    cars = load_cars_from_zip(zip_path)
    by_file_lower = {k.lower(): k for k in cars}
    lst_text = load_zip_text(zip_path, "/cars/Cars.lst") or ""
    entries = parse_cars_lst(lst_text)
    roster = []
    missing = []
    for ent in entries:
        key = by_file_lower.get(ent["file"].lower())
        if key is None:
            missing.append(ent["file"])
            continue
        drv = cars[key].driver()
        roster.append(
            {
                "active": ent["active"],
                "file": ent["file"],
                "first_name": drv["first_name"],
                "last_name": drv["last_name"],
                "full_name": drv["full_name"],
                "car_number": drv["car_number"],
                "car_make": drv["car_make_int"],
                "sponsor": drv["sponsor"],
                "team_name": drv["team_name"],
            }
        )
    return {
        "cars": [c.metadata() for c in cars.values()],
        "roster_cars_lst": roster,
        "roster_missing_files": missing,
        "active_count": sum(1 for r in roster if r["active"]),
        "inactive_count": sum(1 for r in roster if not r["active"]),
        "cup_car_file_count": len(cars),
    }


# ---------------------------------------------------------------------------
# Texture/statistics helpers
# ---------------------------------------------------------------------------

def image_stats(im: Image.Image) -> dict:
    """Cheap non-blank verification stats for a decoded texture."""
    rgba = im.convert("RGBA")
    w, h = rgba.size
    colors = rgba.getcolors(maxcolors=1 << 20)
    unique = len(colors) if colors is not None else (1 << 20)
    # sample for alpha / non-black ratios
    small = rgba.resize((128, 128))
    px = list(small.getdata())
    n = len(px)
    nonblank = sum(1 for (r, g, b, a) in px if a > 0 and (r or g or b))
    opaque = sum(1 for (r, g, b, a) in px if a == 255)
    transparent = sum(1 for (r, g, b, a) in px if a == 0)
    mean = [sum(p[i] for p in px) / n for i in range(4)]
    return {
        "width": w,
        "height": h,
        "mode": im.mode,
        "unique_colors": unique,
        "unique_colors_capped": colors is None,
        "nonblank_ratio_128": round(nonblank / n, 4),
        "opaque_ratio_128": round(opaque / n, 4),
        "transparent_ratio_128": round(transparent / n, 4),
        "mean_rgba_128": [round(x, 2) for x in mean],
    }


def _select_cars(cars: Dict[str, CupCar], selectors: Optional[List[str]]) -> List[CupCar]:
    if not selectors:
        return list(cars.values())
    out = []
    for sel in selectors:
        s = sel.lower()
        for name, car in cars.items():
            stem = name.lower()[:-len(".cup.car")] if name.lower().endswith(".cup.car") else name.lower()
            if s in (name.lower(), stem):
                out.append(car)
                break
        else:
            raise KeyError(f"no car matching {sel!r}")
    return out


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _cmd_manifest(args) -> int:
    src = Path(args.source)
    if src.is_dir():
        cars = load_cars_from_dir(src)
        manifest = {"cars": [c.metadata() for c in cars.values()], "cup_car_file_count": len(cars)}
    else:
        manifest = build_roster_manifest(str(src))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(
        f"wrote {out}: {manifest.get('cup_car_file_count', 0)} car files"
        + (
            f", roster active={manifest.get('active_count')} inactive={manifest.get('inactive_count')}"
            if "active_count" in manifest
            else ""
        )
    )
    return 0


def _cmd_textures(args) -> int:
    src = Path(args.source)
    cars = load_cars_from_zip(str(src)) if src.is_file() else load_cars_from_dir(src)
    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)
    selected = _select_cars(cars, args.car)
    for car in selected:
        stem = car.filename[:-len(".cup.car")] if car.filename.lower().endswith(".cup.car") else car.filename
        stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem)
        if car.has_livery and args.livery:
            im = car.livery_image()
            path = outdir / f"{stem}_ctex.png"
            im.save(path)
            print(f"{car.filename}: CTEX {im.size} -> {path}")
        if car.has_crew and args.crew:
            im = car.crew_image()
            path = outdir / f"{stem}_crew.png"
            im.save(path)
            print(f"{car.filename}: CREW {im.size} -> {path}")
    return 0


def _cmd_info(args) -> int:
    src = Path(args.source)
    cars = load_cars_from_zip(str(src)) if src.is_file() else load_cars_from_dir(src)
    for car in _select_cars(cars, args.car):
        print(json.dumps(car.metadata(), indent=2))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Papyrus NR2003 .cup.car reader")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("manifest", help="write JSON manifest for all cars + Cars.lst")
    p.add_argument("source", help="PCRS2006.zip or cars directory")
    p.add_argument("out")
    p.set_defaults(func=_cmd_manifest)

    p = sub.add_parser("textures", help="decode embedded CTEX/CREW MIPs to PNG")
    p.add_argument("source", help="zip or cars directory")
    p.add_argument("out")
    p.add_argument("--car", action="append", default=None, help="car file/stem (default all)")
    p.add_argument("--no-livery", dest="livery", action="store_false")
    p.add_argument("--no-crew", dest="crew", action="store_false")
    p.set_defaults(func=_cmd_textures, livery=True, crew=True)

    p = sub.add_parser("info", help="print metadata for selected cars")
    p.add_argument("source")
    p.add_argument("--car", action="append", default=None)
    p.set_defaults(func=_cmd_info)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
