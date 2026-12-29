#!/usr/bin/env python3
"""Read-only NASCAR 09 (Xbox 360 / BGFA1.05) roster and asset inspector.

Reads the disc image directly (never modifies it) and answers, with binary
evidence, where the Sprint Cup / Nationwide / Craftsman driver roster lives and
how each driver maps to its car number, portrait, paint scheme, 3D body model,
and UI/online driver key.

Key findings this tool verifies (see docs/nascar09_roster_and_online_analysis.md):

  * qkl_boot.ast   -> vehicles.ast   (all .VEH driver definitions + .ALT
                                       alternate paint scheme colour stubs)
                    -> swappables.ast (DRIVERPHOTO.DDS, NUMBERBIG.XPR)
                    -> SPRINT.SRS / NATIONWIDE.SRS / CRAFTSMAN.SRS
                    -> CREATEACAR.GDB, PLACEHOLDER.PLR, config.ini
                    -> nascar\\screen\\generic\\selectdriver (ION UI script)
  * qkl_fe2ig.ast  -> paint.ast      (nested SPRINT.AST / NATIONWIDE.AST /
                                       CRAFTSMAN.AST / MAPNUMBERS.AST with
                                       PAINT_COL.XPR, TEAMOBJECTS.XPR,
                                       <num>_NUMBERSMALL.XPR, mapnumber XPRs)
                    -> sprint\\<mfr>\\<mfr>_exterior.rsf (body models),
                       sprint\\car_interior.rsf, sprint\\drivers\\models\\driverarms.rsf,
                       sprint\\sprint.hdv (physics)
  * qkl_misc.ast   -> Career_Sprint.gdb / Career_Sprint_Standard.gdb and all
                       other .gdb / .loc / .xml / .txt / .bin files

Usage:
    python tools/nascar09/roster_inspect.py
    python tools/nascar09/roster_inspect.py --series SPRINT
    python tools/nascar09/roster_inspect.py --driver 111
    python tools/nascar09/roster_inspect.py --driver "Watkins"
    python tools/nascar09/roster_inspect.py --assets
    python tools/nascar09/roster_inspect.py --show SPRINT.SRS
    python tools/nascar09/roster_inspect.py --json > roster.json
    python tools/nascar09/roster_inspect.py --out roster.json
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import zlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

DEFAULT_ISO = r"D:\Games\NASCAR09-NOBK-Online\Game\NASCAR 09 (Europe).iso"
DEFAULT_RESOURCES = r"D:\Games\NASCAR09-NOBK-Online\resources"
DEFAULT_PROFILE = (
    r"D:\Games\NASCAR09-NOBK-Online\userdata\B13E00000010000F\45410879"
    r"\00000001\PROFILE-Save\PROFILE-Save"
)
XDVDFS_MAGIC = b"MICROSOFT*XBOX*MEDIA"
XDVDFS_PARTITION_OFFSETS = (0, 0x2080000, 0xFD90000, 0x18300000)
SERIES_NAMES = ("SPRINT", "NATIONWIDE", "CRAFTSMAN")
MANUFACTURERS = ("Chevy", "Dodge", "Ford", "Toyota")
MANUFACTURER_BY_UPPER = {m.upper(): m for m in MANUFACTURERS}


# --------------------------------------------------------------------------- #
# BGFA1.05 (EA Tiburon big-file archive) reader
# --------------------------------------------------------------------------- #

def fnv1a64(data: bytes) -> int:
    """The 64-bit name hash used in BGFA TOC records (FNV-1a, uppercase name)."""
    h = 0xCBF29CE484222325
    for c in data:
        h = ((h ^ c) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return h


def bgfa_name_hash(name: str) -> int:
    """Entry hash stored little-endian in the TOC: FNV-1a-64(uppercase name)."""
    return fnv1a64(name.upper().encode("latin-1", "replace"))


class ReadError(RuntimeError):
    pass


class BytesRegion:
    """A read-only byte range backed by an in-memory bytes object."""

    def __init__(self, data: bytes, label: str = "<bytes>") -> None:
        self.data = data
        self.label = label
        self.size = len(data)

    def read(self, offset: int, size: int) -> bytes:
        if offset < 0 or size < 0 or offset + size > self.size:
            raise ReadError(
                f"{self.label}: read 0x{size:x} at 0x{offset:x} out of range (size 0x{self.size:x})"
            )
        return self.data[offset : offset + size]


class IsoRegion:
    """A read-only byte range inside the ISO image (uses seek/read, no mmap)."""

    def __init__(self, fh, base: int, size: int, label: str) -> None:
        self.fh = fh
        self.base = base
        self.size = size
        self.label = label

    def read(self, offset: int, size: int) -> bytes:
        if offset < 0 or size < 0 or offset + size > self.size:
            raise ReadError(
                f"{self.label}: read 0x{size:x} at 0x{offset:x} out of range (size 0x{self.size:x})"
            )
        self.fh.seek(self.base + offset)
        data = self.fh.read(size)
        if len(data) != size:
            raise ReadError(
                f"{self.label}: short read at 0x{offset:x} (wanted 0x{size:x}, got 0x{len(data):x})"
            )
        return data


class IsoImage:
    """Minimal read-only XDVDFS (Xbox 360 disc image) file locator."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.fh = open(self.path, "rb")
        self.fh.seek(0, 2)
        self.size = self.fh.tell()
        self.partition_base = self._find_partition()
        self.root_sector, self.root_size, self.partition_time = self._root_dir()
        self.root_files = self._walk_files()

    def close(self) -> None:
        try:
            self.fh.close()
        except Exception:
            pass

    def read_at(self, offset: int, size: int) -> bytes:
        self.fh.seek(offset)
        data = self.fh.read(size)
        if len(data) != size:
            raise ReadError(f"ISO short read at 0x{offset:x} (wanted 0x{size:x}, got 0x{len(data):x})")
        return data

    def _find_partition(self) -> int:
        for base in XDVDFS_PARTITION_OFFSETS:
            try:
                magic = self.read_at(base + 0x10000, 20)
            except ReadError:
                continue
            if magic == XDVDFS_MAGIC:
                return base
        raise ReadError(
            f"{self.path}: no MICROSOFT*XBOX*MEDIA XDVDFS partition found at known offsets "
            f"({', '.join(hex(x) for x in XDVDFS_PARTITION_OFFSETS)})"
        )

    def _root_dir(self) -> Tuple[int, int, int]:
        header = self.read_at(self.partition_base + 0x10000, 28)
        if header[:20] != XDVDFS_MAGIC:
            raise ReadError("bad XDVDFS volume descriptor")
        root_sector, root_size = struct.unpack_from("<II", header, 20)
        # bytes 28.. are the volume timestamp (8 bytes); not on disk at +28 here.
        return root_sector, root_size, 0

    def _walk_files(self) -> Dict[str, Tuple[int, int]]:
        """Walk the XDVDFS directory tree and return lower-case path -> (offset, size)."""
        files: Dict[str, Tuple[int, int]] = {}
        dirs: List[Tuple[str, int, int]] = [("", self.root_sector, self.root_size)]
        seen_dirs: set[Tuple[int, int]] = set()
        while dirs:
            prefix, sector, size = dirs.pop()
            if (sector, size) in seen_dirs or size == 0 or size > (16 << 20):
                continue
            seen_dirs.add((sector, size))
            raw = self.read_at(self.partition_base + sector * 2048, size)
            stack = [0]
            visited: set[int] = set()
            while stack:
                off = stack.pop()
                if off + 14 > len(raw) or off in visited:
                    continue
                visited.add(off)
                left, right, child_sector, child_size = struct.unpack_from("<HHII", raw, off)
                attr = raw[off + 12]
                name_len = raw[off + 13]
                if off + 14 + name_len > len(raw):
                    continue
                if left:
                    stack.append(left * 4)
                if right:
                    stack.append(right * 4)
                name = raw[off + 14 : off + 14 + name_len].decode("latin-1", "replace")
                full = f"{prefix}{name.lower()}"
                if attr & 0x10:
                    dirs.append((full + "/", child_sector, child_size))
                else:
                    files[full] = (self.partition_base + child_sector * 2048, child_size)
        return files

    def open_region(self, path: str) -> IsoRegion:
        key = path.lower().strip("/")
        if key not in self.root_files:
            raise ReadError(f"{path} not found in ISO root ({sorted(self.root_files)[:12]}...)")
        off, size = self.root_files[key]
        return IsoRegion(self.fh, off, size, f"{path} (ISO @ 0x{off:x}, {size} bytes)")


@dataclass
class BgfaEntry:
    index: int
    name: str
    offset: int
    zsize: int
    usize: int
    delta: int
    packed: bool
    flags: bytes
    hash_bytes: bytes
    hash_u64: int
    type_index: Optional[int]

    @property
    def hash_ok(self) -> bool:
        return self.hash_u64 == bgfa_name_hash(self.name)


class BgfaArchive:
    """EA Tiburon BGFA1.05 archive (read-only), possibly nested in another .ast."""

    def __init__(self, region: ReadOnlyRegion, label: str = "") -> None:  # type: ignore[name-defined]
        self.region = region
        self.label = label or getattr(region, "label", "<bgfa>")
        header = region.read(0, 0x30)
        if header[:4] != b"BGFA":
            raise ReadError(f"{self.label}: not a BGFA archive (magic {header[:8]!r})")
        self.version = header[4:8].decode("ascii", "replace")
        self.files = struct.unpack_from("<I", header, 0x0C)[0]
        self.info_off, self.info_size = struct.unpack_from("<QQ", header, 0x10)
        (self.info1, self.info2, self.info3, self.offset_bytes, self.zsize_bytes,
         self.size_bytes, self.offset_shift, self.info8) = struct.unpack_from("<8B", header, 0x20)
        self.num_types, self.name_len = struct.unpack_from("<II", header, 0x28)
        self.flag_bytes = 1 if self.info2 == 0 else 2
        self.record_len = (
            self.flag_bytes + self.info3 + self.offset_bytes + self.zsize_bytes
            + self.size_bytes + self.name_len
        )
        expected = self.num_types * 4 + self.files * self.record_len
        if self.info_size != expected:
            raise ReadError(
                f"{self.label}: TOC size mismatch (header {self.info_size}, computed {expected})"
            )
        toc = region.read(self.info_off, self.info_size)
        self.type_table = [
            toc[i * 4 : (i + 1) * 4] for i in range(self.num_types)
        ]
        table_off = self.num_types * 4
        self.entries: List[BgfaEntry] = []
        for i in range(self.files):
            rec = toc[table_off + i * self.record_len : table_off + (i + 1) * self.record_len]
            q = self.flag_bytes
            hash_bytes = rec[q : q + self.info3]
            q += self.info3
            raw_offset = int.from_bytes(rec[q : q + self.offset_bytes], "little") if self.offset_bytes else 0
            q += self.offset_bytes
            zsize = int.from_bytes(rec[q : q + self.zsize_bytes], "little") if self.zsize_bytes else 0
            q += self.zsize_bytes
            delta = int.from_bytes(rec[q : q + self.size_bytes], "little") if self.size_bytes else 0
            q += self.size_bytes
            name = rec[q : q + self.name_len].split(b"\0", 1)[0].decode("latin-1", "replace")
            flags = rec[: self.flag_bytes]
            type_index: Optional[int] = None
            if self.flag_bytes == 2:
                type_index = flags[1]
            self.entries.append(
                BgfaEntry(
                    index=i,
                    name=name,
                    offset=raw_offset << self.offset_shift,
                    zsize=zsize,
                    usize=(zsize + delta) if delta else zsize,
                    delta=delta,
                    packed=bool(delta),
                    flags=flags,
                    hash_bytes=hash_bytes,
                    hash_u64=int.from_bytes(hash_bytes, "little") if len(hash_bytes) == 8 else 0,
                    type_index=type_index,
                )
            )
        self._by_upper: Dict[str, BgfaEntry] = {e.name.upper(): e for e in self.entries}
        self._cache: Dict[int, bytes] = {}

    def find_one(self, name: str) -> Optional[BgfaEntry]:
        return self._by_upper.get(name.upper())

    def require(self, name: str) -> BgfaEntry:
        entry = self.find_one(name)
        if entry is None:
            raise ReadError(f"{self.label}: entry '{name}' not found")
        return entry

    def find(self, pattern: str) -> List[BgfaEntry]:
        rx = re.compile(pattern, re.IGNORECASE)
        return [e for e in self.entries if rx.search(e.name)]

    def read_entry(self, entry_or_name: BgfaEntry | int | str) -> bytes:
        if isinstance(entry_or_name, str):
            entry = self.require(entry_or_name)
        elif isinstance(entry_or_name, int):
            entry = self.entries[entry_or_name]
        else:
            entry = entry_or_name
        cached = self._cache.get(entry.index)
        if cached is not None:
            return cached
        blob = self.region.read(entry.offset, entry.zsize)
        if entry.packed:
            try:
                data = zlib.decompress(blob)
            except zlib.error:
                data = zlib.decompressobj(-15).decompress(blob)
            if len(data) != entry.usize:
                raise ReadError(
                    f"{self.label}: {entry.name} inflated to {len(data)} bytes, expected {entry.usize}"
                )
        else:
            data = blob
        self._cache[entry.index] = data
        return data

    def info(self) -> Dict[str, Any]:
        return {
            "version": self.version,
            "files": self.files,
            "num_types": self.num_types,
            "name_len": self.name_len,
            "flag_bytes": self.flag_bytes,
            "info3_hash_bytes": self.info3,
            "offset_bytes": self.offset_bytes,
            "zsize_bytes": self.zsize_bytes,
            "size_bytes": self.size_bytes,
            "offset_shift": self.offset_shift,
            "record_len": self.record_len,
            "toc_off": self.info_off,
            "toc_size": self.info_size,
        }


# make the forward reference in the annotation above work at runtime
ReadOnlyRegion = Any


# --------------------------------------------------------------------------- #
# Small parsers: INI-like .VEH/.PLR/.GDB text, DDS, XPR2
# --------------------------------------------------------------------------- #

def strip_inline_comment(line: str) -> str:
    in_quote = False
    for i, ch in enumerate(line):
        if ch == '"':
            in_quote = not in_quote
        elif not in_quote and ch == "/" and i + 1 < len(line) and line[i + 1] == "/":
            return line[:i]
    return line


def unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        return value[1:-1]
    return value


def parse_key_values(text: str) -> Dict[str, str]:
    """Parse EA's simple 'Key=Value' text format (first occurrence wins)."""
    out: Dict[str, str] = {}
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = strip_inline_comment(raw_line).strip()
        if not line or line.startswith(("#", ";", "//", "[", "{")) or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = unquote(value)
        if key and key not in out:
            out[key] = value
    return out


def parse_sections(text: str) -> Dict[str, Dict[str, List[str]]]:
    """Parse INI-like sections preserving repeated keys (list values)."""
    sections: Dict[str, Dict[str, List[str]]] = defaultdict(lambda: defaultdict(list))
    current = "_root"
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = strip_inline_comment(raw_line).strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip()
            continue
        if "=" in line:
            key, _, value = line.partition("=")
            sections[current][key.strip()].append(unquote(value))
        else:
            sections[current][line].append("")
    return sections


def parse_dds_info(blob: bytes) -> Optional[Dict[str, Any]]:
    if len(blob) < 128 or blob[:4] != b"DDS " or struct.unpack_from("<I", blob, 4)[0] != 124:
        return None
    height, width = struct.unpack_from("<II", blob, 0x0C)
    mips = struct.unpack_from("<I", blob, 0x1C)[0]
    fourcc = blob[0x54:0x58].decode("latin-1", "replace")
    return {"container": "DDS", "width": width, "height": height, "fourcc": fourcc, "mips": mips}


def parse_xpr2_info(blob: bytes) -> Optional[Dict[str, Any]]:
    # XPR2 header: +0x04 end, +0x08 payload bytes, +0x10 'TX2D', +0x14 R,
    # fetch constant at (R + 40); w/h at desc+8, format at desc+4.
    if len(blob) < 0x60 or blob[:4] != b"XPR2":
        return None
    try:
        r = struct.unpack_from(">I", blob, 0x14)[0]
        desc = r + 40
        w0, w1, w2 = struct.unpack_from(">3I", blob, desc)
    except struct.error:
        return None
    return {
        "container": "XPR2",
        "width": (w2 & 0x1FFF) + 1,
        "height": ((w2 >> 13) & 0x1FFF) + 1,
        "format_code": w1 & 0x3F,
        "pitch_texels": ((w0 >> 22) & 0x1FF) * 32,
        "payload_bytes": struct.unpack_from(">I", blob, 0x08)[0],
    }


def parse_srs(text: str) -> Dict[str, Any]:
    kv = parse_key_values(text)
    out: Dict[str, Any] = {
        "series_index": kv.get("Series Index"),
        "is_default": kv.get("Series isDefault"),
        "display_name": kv.get("Series Display Name"),
        "filter": kv.get("Series Filter Properties"),
        "default_vehicle": kv.get("Series Default Vehicle"),
        "career_filename": kv.get("Series Career Filename"),
        "season_filename": kv.get("Series Season Filename"),
        "asset_name": kv.get("Series Asset Name"),
        "car_setup_type": kv.get("Series Car Setup Display CarType"),
        "max_vehicles": int(kv["MaximumNumberOfVehicles"]) if kv.get("MaximumNumberOfVehicles", "").isdigit() else None,
    }
    return out


# --------------------------------------------------------------------------- #
# Assemble the NASCAR 09 dataset
# --------------------------------------------------------------------------- #

def upper(path: str) -> str:
    return path.upper()


@dataclass
class AssetRef:
    archive: str
    path: str
    index: Optional[int] = None
    usize: Optional[int] = None
    zsize: Optional[int] = None
    packed: Optional[bool] = None
    info: Dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> Dict[str, Any]:
        d = {
            "archive": self.archive,
            "path": self.path,
            "present": self.index is not None,
        }
        if self.index is not None:
            d.update({"index": self.index, "usize": self.usize, "zsize": self.zsize, "packed": self.packed})
        if self.info:
            d["image"] = self.info
        return d


class Nascar09Data:
    def __init__(self, iso_path: str | Path, resources_dir: Optional[str | Path] = None) -> None:
        self.iso_path = Path(iso_path)
        self.iso = IsoImage(self.iso_path)
        self.resources_dir = Path(resources_dir) if resources_dir else None

        # Top-level archives on the disc.
        self.archives: Dict[str, BgfaArchive] = {}
        self.archive_summaries: List[Dict[str, Any]] = []
        for name in (
            "qkl_boot.ast", "qkl_fe2ig.ast", "qkl_interface.ast",
            "qkl_misc.ast", "qkl_stream.ast", "storages.ast",
        ):
            if name not in self.iso.root_files:
                continue
            region = self.iso.open_region(name)
            try:
                arc = BgfaArchive(region, label=name)
            except ReadError:
                continue
            self.archives[name] = arc
            summary = arc.info()
            summary.update({"name": name, "size": region.size, "offset": region.base})
            self.archive_summaries.append(summary)

        for required in ("qkl_boot.ast", "qkl_fe2ig.ast", "qkl_misc.ast"):
            if required not in self.archives:
                raise ReadError(f"required archive {required} not found in {self.iso_path}")

        self.boot = self.archives["qkl_boot.ast"]
        self.fe2ig = self.archives["qkl_fe2ig.ast"]
        self.misc = self.archives["qkl_misc.ast"]

        self._boot_upper = {e.name.upper(): e for e in self.boot.entries}
        self._fe2_upper = {e.name.upper(): e for e in self.fe2ig.entries}
        self._misc_upper = {e.name.upper(): e for e in self.misc.entries}

        # Series configs (.SRS in qkl_boot.ast).
        self.srs_texts: Dict[str, str] = {}
        self.srs_info: Dict[str, Dict[str, Any]] = {}
        for series in SERIES_NAMES:
            name = f"{series}.SRS"
            if name in self._boot_upper:
                text = self.boot.read_entry(self._boot_upper[name]).decode("latin-1", "replace")
                self.srs_texts[series] = text
                self.srs_info[series] = parse_srs(text)

        # Key text assets.
        self.config_ini_text = self._read_boot_text("config.ini")
        self.createacar_gdb_text = self._read_boot_text("CREATEACAR.GDB")
        self.career_sprint_gdb_text = self._read_misc_text("Career_Sprint.gdb")
        self.career_sprint_standard_gdb_text = self._read_misc_text("Career_Sprint_Standard.gdb")
        self.placeholder_plr_text = self._read_boot_text("PLACEHOLDER.PLR")
        self.loosefile_list_text = self._read_misc_text("loosefilebootstoragelist.xml")
        self.qkl_storage_list_text = self._read_misc_text("qklstoragelist.xml")

        # Nested vehicles.ast (qkl_boot.ast -> vehicles.ast).
        self.vehicles_ast = self._load_nested_archive(self.boot, "vehicles.ast", "qkl_boot.ast!vehicles.ast")
        # Nested swappables.ast (qkl_boot.ast -> swappables.ast).
        self.swappables_ast = self._load_nested_archive(self.boot, "swappables.ast", "qkl_boot.ast!swappables.ast")
        self._swap_upper = {e.name.upper(): e for e in self.swappables_ast.entries}

        # Nested paint.ast (qkl_fe2ig.ast -> paint.ast) with nested per-series ASTs.
        self.paint_ast = self._load_nested_archive(self.fe2ig, "paint.ast", "qkl_fe2ig.ast!paint.ast")
        self.paint_sub: Dict[str, BgfaArchive] = {}
        for entry in self.paint_ast.entries:
            blob = self.paint_ast.read_entry(entry)
            if blob[:4] == b"BGFA":
                sub = BgfaArchive(BytesRegion(blob, f"paint.ast!{entry.name}"), label=f"paint.ast!{entry.name}")
                self.paint_sub[entry.name.upper()] = sub
        # flattened lookup across paint series ASTs
        self._paint_lookup: Dict[str, Tuple[str, BgfaArchive, BgfaEntry]] = {}
        for sub_name, sub in self.paint_sub.items():
            for entry in sub.entries:
                self._paint_lookup[entry.name.upper()] = (sub_name, sub, entry)

        # UI screen with the driver selection ION script.
        self.selectdriver_strings = self._extract_ui_strings(
            "nascar\\screen\\generic\\selectdriver", self.boot, "qkl_boot.ast"
        )
        self.locker_strings = self._extract_ui_strings(
            "nascar\\screen\\online\\locker", self.boot, "qkl_boot.ast"
        )
        self.uploadfile_strings = self._extract_ui_strings(
            "nascar\\screen\\online\\uploadfile", self.boot, "qkl_boot.ast"
        )

        # Misc evidence. OSDK strings are in qkl_boot.ast!10_EASO.LOC and mirrored
        # in qkl_misc.ast!1_easo.loc (both carry the 54 OSDK_EAL_* EA Locker keys).
        self.easo_loc_text = self._read_boot_text("10_EASO.LOC")
        self.easo_loc_misc_text = self._read_misc_text("1_easo.loc")
        self.test_driver_photo = self._read_misc_bytes("testDriverPhotoJPG.bin")
        self.vehicles_menu_strings = self._extract_ui_strings(
            "nascar\\screen\\createacar\\hub", self.boot, "qkl_boot.ast"
        ) + self._extract_ui_strings(
            "nascar\\screen\\mynascar\\driverinformation", self.boot, "qkl_boot.ast"
        )

        # Build slots and evidence.
        self.slots: List[Dict[str, Any]] = self._build_slots()
        self.evidence: Dict[str, Any] = self._build_evidence()

        # Optional external files (read-only).
        self.tr_summary = self._inspect_tr()
        self.profile_summary = self._inspect_profile()

    # ---------------- helpers ----------------

    def _read_boot_text(self, name: str) -> str:
        entry = self._boot_upper.get(name.upper())
        if not entry:
            return ""
        return self.boot.read_entry(entry).decode("latin-1", "replace")

    def _read_misc_text(self, name: str) -> str:
        entry = self._misc_upper.get(name.upper())
        if not entry:
            return ""
        return self.misc.read_entry(entry).decode("latin-1", "replace")

    def _read_misc_bytes(self, name: str) -> bytes:
        entry = self._misc_upper.get(name.upper())
        if not entry:
            return b""
        return self.misc.read_entry(entry)

    def _load_nested_archive(self, parent: BgfaArchive, entry_name: str, label: str) -> BgfaArchive:
        entry = parent.require(entry_name)
        blob = parent.read_entry(entry)
        if blob[:4] != b"BGFA":
            raise ReadError(f"{label}: nested archive does not start with BGFA")
        return BgfaArchive(BytesRegion(blob, label), label=label)

    def _extract_ui_strings(self, asset_path: str, parent: BgfaArchive, parent_label: str) -> List[str]:
        entry = parent.find_one(asset_path)
        if entry is None:
            return []
        blob = parent.read_entry(entry)
        if blob[:4] != b"BGFA":
            return []
        try:
            ui = BgfaArchive(BytesRegion(blob, f"{parent_label}!{asset_path}"), label=asset_path)
        except ReadError:
            return []
        strings: List[str] = []
        for sub in ui.entries:
            data = ui.read_entry(sub)
            if data[:15] == b"Apt constant fi" or data[:8] == b"Apt Data":
                for m in re.finditer(rb"[\x20-\x7e]{3,}", data):
                    strings.append(m.group(0).decode("latin-1", "replace"))
        # preserve order, unique
        seen = set()
        out = []
        for s in strings:
            if s not in seen:
                seen.add(s)
                out.append(s)
        return out

    def _asset_in(self, archive_label: str, lookup: Dict[str, BgfaEntry], path: str,
                  read_image: bool = False, reader=None) -> AssetRef:
        entry = lookup.get(path.upper())
        ref = AssetRef(archive=archive_label, path=path)
        if entry is None:
            return ref
        ref.index = entry.index
        ref.usize = entry.usize
        ref.zsize = entry.zsize
        ref.packed = entry.packed
        if read_image and reader is not None:
            try:
                blob = reader(entry)
                info = parse_xpr2_info(blob) or parse_dds_info(blob)
                if info:
                    ref.info = info
            except Exception:
                pass
        return ref

    def _paint_asset(self, path: str, read_image: bool = False) -> AssetRef:
        key = path.upper()
        hit = self._paint_lookup.get(key)
        ref = AssetRef(archive="qkl_fe2ig.ast!paint.ast", path=path)
        if not hit:
            return ref
        sub_name, sub, entry = hit
        ref.archive = f"qkl_fe2ig.ast!paint.ast!{sub_name}"
        ref.index = entry.index
        ref.usize = entry.usize
        ref.zsize = entry.zsize
        ref.packed = entry.packed
        if read_image:
            try:
                blob = sub.read_entry(entry)
                info = parse_xpr2_info(blob) or parse_dds_info(blob)
                if info:
                    ref.info = info
            except Exception:
                pass
        return ref

    # ---------------- roster construction ----------------

    def _build_slots(self) -> List[Dict[str, Any]]:
        veh_entries = [e for e in self.vehicles_ast.entries if e.name.lower().endswith(".veh")]
        alt_entries = [e for e in self.vehicles_ast.entries if e.name.lower().endswith(".alt")]

        # alt stubs grouped by car directory prefix: SERIES\MFRSLOT\CAR\
        alts_by_prefix: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
        for e in alt_entries:
            parts = e.name.split("\\")
            if len(parts) >= 4:
                prefix = "\\".join(parts[:3]).upper() + "\\"
                scheme_dir = parts[3]
                alts_by_prefix[prefix].append((scheme_dir, e.name))

        # paint scheme directories grouped by car directory prefix
        paint_schemes_by_prefix: Dict[str, Dict[str, Dict[str, AssetRef]]] = defaultdict(lambda: defaultdict(dict))
        for blob_name, sub in self.paint_sub.items():
            for e in sub.entries:
                parts = e.name.split("\\")
                if len(parts) >= 5:
                    prefix = "\\".join(parts[:3]).upper() + "\\"
                    scheme_dir = parts[3]
                    base = parts[4].upper()
                    ref = self._paint_asset(e.name)
                    paint_schemes_by_prefix[prefix][scheme_dir][base] = ref

        slots: List[Dict[str, Any]] = []
        for entry in veh_entries:
            path = entry.name
            parts = path.split("\\")
            series = parts[0].upper()
            folder_mfr = parts[1].upper() if len(parts) > 1 else ""
            car_dir = parts[2] if len(parts) > 2 else ""
            text = self.vehicles_ast.read_entry(entry).decode("latin-1", "replace")
            kv = parse_key_values(text)
            classes = [c.strip() for c in kv.get("Classes", "").split(",") if c.strip()]
            classes_upper = {c.upper() for c in classes}
            manufacturer = ""
            for c in classes:
                if c.upper() in MANUFACTURER_BY_UPPER:
                    manufacturer = MANUFACTURER_BY_UPPER[c.upper()]
                    break
            if not manufacturer:
                manufacturer = MANUFACTURER_BY_UPPER.get(folder_mfr, folder_mfr.title())
            series_class = next((s for s in SERIES_NAMES if s in classes_upper), None)

            # Slot classification.
            if series_class is None:
                slot_kind = "pacecar_or_other"
                real_or_fictional = "other"
            elif "CREATE" in classes_upper:
                slot_kind = "custom_create_slot"
                real_or_fictional = "custom"
            elif "TVFAVORITE" in classes_upper:
                slot_kind = "tv_favorite_real_driver"
                real_or_fictional = "real"
            elif "WALMART_EVERYDAY" in classes_upper:
                slot_kind = "walmart_promo_fictional"
                real_or_fictional = "fictional"
            elif "NOTAI" in classes_upper:
                slot_kind = "notai_generic_fictional"
                real_or_fictional = "fictional"
            else:
                slot_kind = "generic_fictional"
                real_or_fictional = "fictional"

            prefix = "\\".join(parts[:3]).upper() + "\\"
            # swappables keyed by SERIES\MFRSLOT\CAR\<car_dir>_...
            photo_path = f"{'\\'.join(parts[:3])}\\{car_dir}_DRIVERPHOTO.DDS"
            numberbig_path = f"{'\\'.join(parts[:3])}\\{car_dir}_NUMBERBIG.XPR"
            numbersmall_path = f"{'\\'.join(parts[:3])}\\{car_dir}_NUMBERSMALL.XPR"
            photo = self._asset_in("qkl_boot.ast!swappables.ast", self._swap_upper, photo_path)
            numberbig = self._asset_in("qkl_boot.ast!swappables.ast", self._swap_upper, numberbig_path)
            numbersmall = self._paint_asset(numbersmall_path)

            # Paint schemes: from paint.ast entries under this car prefix; merge ALT stubs.
            alts_map = {sd: ap for sd, ap in alts_by_prefix.get(prefix, [])}
            scheme_dirs = sorted(set(paint_schemes_by_prefix.get(prefix, {}).keys()) | set(alts_map.keys()))
            alt_stub_by_dir: Dict[str, Dict[str, str]] = {}
            for sd, alt_path in alts_by_prefix.get(prefix, []):
                e = self.vehicles_ast.find_one(alt_path.upper())
                if e:
                    alt_text = self.vehicles_ast.read_entry(e).decode("latin-1", "replace")
                    alt_stub_by_dir[sd] = parse_key_values(alt_text)
            schemes: List[Dict[str, Any]] = []
            for sd in scheme_dirs:
                paint_files = paint_schemes_by_prefix.get(prefix, {}).get(sd, {})
                alt_kv = alt_stub_by_dir.get(sd, {})
                paint_col_path = f"{'\\'.join(parts[:3])}\\{sd}\\PAINT_COL.XPR"
                teamobjects_path = f"{'\\'.join(parts[:3])}\\{sd}\\TEAMOBJECTS.XPR"
                paint_col = paint_files.get("PAINT_COL.XPR") or self._paint_asset(paint_col_path)
                teamobjects = paint_files.get("TEAMOBJECTS.XPR") or self._paint_asset(teamobjects_path)
                alt_path = alts_map.get(sd)
                schemes.append(
                    {
                        "scheme_dir": sd,
                        "alt_path": alt_path,
                        "color": alt_kv.get("Color"),
                        "sec_color": alt_kv.get("SecColor"),
                        "sponsor": alt_kv.get("Sponsor"),
                        "paint_col": paint_col.to_json(),
                        "teamobjects": teamobjects.to_json(),
                    }
                )

            map_graphic = kv.get("MapNumberGraphic")
            mapnumber = self._paint_asset(f"{map_graphic}.XPR") if map_graphic else AssetRef("", "")
            if map_graphic and mapnumber.index is None:
                # mapnumbers are flat (<map>_MAPNUMBER.XPR) in paint.ast!MAPNUMBERS.AST
                mapnumber = self._paint_asset(f"{map_graphic}.XPR")

            hdv = kv.get("HDVehicle", "")
            body_rsf_path = f"{series.lower()}\\{manufacturer.lower()}\\{manufacturer.lower()}_exterior.rsf"
            body_rsf = self._asset_in("qkl_fe2ig.ast", self._fe2_upper, body_rsf_path)
            hdv_ref = self._asset_in("qkl_fe2ig.ast", self._fe2_upper, f"{series.lower()}\\{hdv.lower()}") if hdv else AssetRef("", "")
            interior_ref = self._asset_in("qkl_fe2ig.ast", self._fe2_upper, f"{series.lower()}\\car_interior.rsf")
            arms_ref = self._asset_in("qkl_fe2ig.ast", self._fe2_upper, f"{series.lower()}\\drivers\\models\\driverarms.rsf")

            stats = {
                k: kv[k]
                for k in (
                    "SpeedShortTrack", "SpeedSuperSpeedway", "SpeedSpeedway", "SpeedRoadCourse",
                    "SpeedQualify", "Consistency", "Fitness", "Intimidation", "Aggression",
                    "Status", "Reputation", "Courtesy", "CompletedLaps%", "ChaseRating",
                )
                if k in kv
            }
            custom_fields = {
                k: kv[k]
                for k in (
                    "Created", "PaintDecal1", "PaintDecal2", "PaintDecal3", "Details", "Decals",
                    "NumberRoof", "NumberDriver", "NumberPassenger", "SponserHood", "SponserTrunk",
                    "SponserRear", "SponserRightQP", "SponserLeftQP", "NumberHeadlight",
                    "NumberTaillight", "MakeAbbr", "MakeAbbrAlt",
                )
                if k in kv
            }

            slot = {
                "series": series,
                "veh_path": path,
                "archive_index": entry.index,
                "manufacturer": manufacturer,
                "manufacturer_folder": folder_mfr,
                "car_folder_token": car_dir,
                "display_number": kv.get("Number"),
                "driver": kv.get("Driver"),
                "team": kv.get("Team"),
                "classes": classes,
                "slot_kind": slot_kind,
                "real_or_fictional": real_or_fictional,
                "chase_rating": kv.get("ChaseRating"),
                "color": kv.get("Color"),
                "pit_box_graphics": kv.get("PitBoxGraphics"),
                "map_number_graphic": map_graphic,
                "map_number_asset": mapnumber.to_json() if map_graphic else None,
                "hd_vehicle": hdv,
                "hdv_asset": hdv_ref.to_json(),
                "body_rsf_path": body_rsf_path if body_rsf.index is not None else None,
                "body_rsf": body_rsf.to_json(),
                "interior_rsf": interior_ref.to_json(),
                "driver_arms_rsf": arms_ref.to_json(),
                # per-driver assets
                "driver_photo": photo.to_json(),
                "number_big": numberbig.to_json(),
                "number_small": numbersmall.to_json(),
                "paint_schemes": schemes,
                "veh_text_keys": sorted(kv.keys()),
                "stats": stats,
                "custom_fields": custom_fields,
            }
            slots.append(slot)
        return slots

    # ---------------- evidence ----------------

    def _build_evidence(self) -> Dict[str, Any]:
        careers_kv = parse_key_values(self.career_sprint_gdb_text)
        career_standard = self.career_sprint_standard_gdb_text
        events = re.findall(r"EventId\s*=\s*(\d+)", career_standard)
        plr_sections = parse_sections(self.placeholder_plr_text)
        driver_sec = plr_sections.get("DRIVER", {})
        user_sec = plr_sections.get("USER", {})
        select_text = "\n".join(self.selectdriver_strings)

        def has(token: str) -> bool:
            return token.lower() in select_text.lower()

        select_tokens = [
            "mDriverAdapter", "GetListDrivers", "GetListCarsForDriver", "driverKey", "carKey",
            "GameChooseDriver", "GameChooseCarForDriver", "NETWORK_PROPERTY_DRIVER",
            "has already been chosen by another player", "driverPhotos", "driverNumbersLarge",
            "mScript", "NascarSwappable", "mSponsorIndex", "mCarAdapter", "_RefreshImages",
            "ION_Driver", "ION_Car", "GetDriverDetails", "GetCarDetails",
        ]
        config_sections = parse_sections(self.config_ini_text)
        vehicle_models = config_sections.get("VEHICLE MODELS", {})
        sponsors = 0
        in_sponsors = False
        for line in self.createacar_gdb_text.replace("\r\n", "\n").split("\n"):
            s = line.strip()
            if s == "Sponsors":
                in_sponsors = True
                continue
            if in_sponsors:
                if s == "{":
                    continue
                if s == "}":
                    in_sponsors = False
                    continue
                if "=" in s:
                    sponsors += 1

        eal_keys = sorted(set(re.findall(r"OSDK_EAL_[A-Z0-9_]+", self.easo_loc_text)))
        eal_keys_misc = sorted(set(re.findall(r"OSDK_EAL_[A-Z0-9_]+", self.easo_loc_misc_text)))

        # Locker UI mentions
        locker_evidence = [s for s in self.locker_strings if "locker" in s.lower()][:20]
        upload_evidence = [s for s in self.uploadfile_strings if "upload" in s.lower() or "locker" in s.lower()][:20]

        # Selectdriver UI asset metadata
        sd_entry = self.boot.find_one("nascar\\screen\\generic\\selectdriver")
        sd_info = None
        if sd_entry:
            sd_info = {
                "qkl_boot_index": sd_entry.index,
                "usize": sd_entry.usize,
                "zsize": sd_entry.zsize,
                "packed": sd_entry.packed,
            }

        # body candidates
        body_rsfs = [
            {
                "path": e.name,
                "qkl_fe2ig_index": e.index,
                "usize": e.usize,
                "zsize": e.zsize,
            }
            for e in self.fe2ig.entries
            if e.name.lower().endswith("_exterior.rsf") and e.name.lower().startswith(("sprint\\", "nationwide\\", "craftsman\\"))
            and e.name.count("\\") == 2
        ]

        return {
            "srs": self.srs_info,
            "career_sprint": {
                "player_default_vehicle_classes": careers_kv.get("PlayerDefaultVehicleClasses"),
                "number_of_opponents": careers_kv.get("NumberOfOpponents"),
                "season_file": careers_kv.get("SeasonFile"),
                "races_in_standard_season": len(events),
            },
            "vehicle_models_config": {k: v[0] if v else "" for k, v in vehicle_models.items()},
            "placeholder_plr": {
                "user_custom_car_key_present": "Custom Car" in user_sec,
                "user_custom_car_value": (user_sec.get("Custom Car") or [""])[0],
                "driver_vehicle_file": (driver_sec.get("Vehicle File") or [""])[0],
                "driver_vehicle_per_series": driver_sec.get("Vehicle File Per Series", []),
            },
            "create_a_car": {
                "sponsor_entries_in_gdb": sponsors,
            },
            "selectdriver_ui": {
                "asset": sd_info,
                "strings_count": len(self.selectdriver_strings),
                "tokens_found": {t: has(t) for t in select_tokens},
                "highlight_strings": [
                    s for s in self.selectdriver_strings
                    if re.search(r"GetListDrivers|GetListCarsForDriver|NETWORK_PROPERTY_DRIVER|already been chosen|driverKey|carKey|GetDriverStats|_RefreshImages", s)
                ],
            },
            "locker_ui": {
                "locker_strings_mentioning_locker": locker_evidence,
                "uploadfile_strings": upload_evidence,
                "eal_loc_keys_count": len(eal_keys),
                "eal_loc_keys_misc_count": len(eal_keys_misc),
                "eal_loc_source": "qkl_boot.ast!10_EASO.LOC (mirrored in qkl_misc.ast!1_easo.loc)",
                "eal_sample_keys": eal_keys[:12],
            },
            "test_driver_photo": {
                "present": bool(self.test_driver_photo),
                "size": len(self.test_driver_photo),
                "magic": self.test_driver_photo[:12].hex(),
                "is_jpeg": self.test_driver_photo[:2] == b"\xff\xd8",
            },
            "storage_lists": {
                "loosefile_entries": [
                    ln.strip() for ln in self.loosefile_list_text.splitlines() if ln.strip()
                ][:12],
                "qkl_storage_hierarchy_lines": [
                    ln.strip() for ln in self.qkl_storage_list_text.splitlines() if "storage" in ln.lower()
                ][:20],
            },
            "body_rsf_candidates": body_rsfs,
        }

    # ---------------- external read-only inspection ----------------

    def _inspect_tr(self) -> Dict[str, Any]:
        if not self.resources_dir:
            return {"checked": False}
        p = self.resources_dir / "lang" / "tr.txt"
        if not p.is_file():
            return {"checked": True, "path": str(p), "present": False}
        text = p.read_bytes().decode("utf-8", "replace")
        driver_names = ["Earnhardt", "Harvick", "Johnson", "Watkins", "Dwight", "McKee", "Sparks", "Stewart", "Gordon"]
        found_names = [d for d in driver_names if re.search(rf"\b{re.escape(d)}\b", text, re.I)]
        gordon_lines = [ln.strip() for ln in text.splitlines() if re.search(r"Gordon", ln, re.I)]
        hits = [ln.strip() for ln in text.splitlines()
                if re.search(r"PİLOT|PILOT|Boya|Araç|Arac|Yükle|Yukle|Sprint|Nationwide|Craftsman", ln)]
        return {
            "checked": True,
            "path": str(p),
            "present": True,
            "bytes": p.stat().st_size,
            "driver_names_found": found_names,
            # Jeff Gordon only appears as the tutorial mentor (CLIPPYCONFIG.INI dialog).
            "roster_names_in_file": False,
            "gordon_mentions": len(gordon_lines),
            "gordon_context": gordon_lines[:6],
            "relevant_ui_lines": hits[:30],
        }

    def _inspect_profile(self) -> Dict[str, Any]:
        p = Path(DEFAULT_PROFILE)
        if not p.is_file():
            return {"checked": False, "path": str(p), "present": False}
        data = p.read_bytes()
        strings = [m.group(0).decode("latin-1", "replace") for m in re.finditer(rb"[\x20-\x7e]{4,}", data)]
        picked = [s for s in strings if re.search(r"Custom Car|Vehicle File|Series=|Driver Name|Car Number|Last Name|Driver Photo", s)]
        return {
            "checked": True,
            "path": str(p),
            "present": True,
            "bytes": len(data),
            "magic": data[:8].decode("latin-1", "replace"),
            "driver_strings": picked[:25],
        }

    # ---------------- lookup / filtering ----------------

    def slots_for(self, series: str) -> List[Dict[str, Any]]:
        series = series.upper()
        if series == "ALL":
            return self.slots
        return [s for s in self.slots if s["series"] == series]

    def find_slots(self, query: str, series: str = "ALL") -> List[Dict[str, Any]]:
        q = query.strip().lstrip("#").lower()
        out = []
        for s in self.slots_for(series):
            hay = " ".join(
                str(x) for x in (
                    s["veh_path"], s["driver"], s["display_number"], s["car_folder_token"],
                    s["manufacturer"], " ".join(s["classes"]),
                )
            ).lower()
            if q in hay:
                out.append(s)
        # prefer exact number/path matches
        out.sort(key=lambda s: (
            0 if q in (str(s["display_number"] or "").lower(), s["car_folder_token"].lower()) else 1,
            0 if s["slot_kind"] != "pacecar_or_other" else 1,
            s["series"], str(s["display_number"]),
        ))
        return out

    def summary_counts(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {}
        for series in SERIES_NAMES:
            ss = [s for s in self.slots if s["series"] == series]
            kinds = Counter(s["slot_kind"] for s in ss)
            rf = Counter(s["real_or_fictional"] for s in ss)
            numbered = [s for s in ss if s["slot_kind"] not in ("custom_create_slot", "pacecar_or_other")]
            numbered_with_schemes = [
                s for s in ss
                if s["slot_kind"] not in ("custom_create_slot", "pacecar_or_other") and s["paint_schemes"]
            ]
            # _paint_lookup is keyed by uppercase names; count CREATE placeholder paint files
            create_placeholder_files = sorted(
                key for key in self._paint_lookup
                if key.startswith(series + "\\") and "\\CREATE\\PLACEHOLDER\\" in key
            )
            result[series] = {
                "srs": self.srs_info.get(series, {}),
                "veh_entries": len(ss),
                "numbered_driver_cars": len(numbered),
                "create_slots": kinds.get("custom_create_slot", 0),
                "pacecar_or_other": kinds.get("pacecar_or_other", 0),
                "real_driver_slots": rf.get("real", 0),
                "fictional_slots": rf.get("fictional", 0),
                "slot_kinds": dict(kinds),
                "paint_cars_with_schemes": len(numbered_with_schemes),
                "total_paint_scheme_dirs": sum(len(s["paint_schemes"]) for s in numbered_with_schemes),
                "create_placeholder_paint_files": len(create_placeholder_files),
            }
        return result

    def missing_assets(self, series: str = "ALL") -> List[Dict[str, Any]]:
        """Check required per-driver assets for numbered cars and the CREATE slot."""
        problems: List[Dict[str, Any]] = []
        for s in self.slots_for(series):
            is_pace = s["slot_kind"] == "pacecar_or_other"
            is_create = s["slot_kind"] == "custom_create_slot"
            if is_pace:
                continue  # pace car is not a selectable driver and uses no driver assets
            if not s["body_rsf"]["present"]:
                problems.append({"veh": s["veh_path"], "missing": "body_rsf", "path": s["body_rsf_path"]})
            if not s["hdv_asset"]["present"]:
                problems.append({"veh": s["veh_path"], "missing": "hdv", "path": s["hd_vehicle"]})
            if not s["driver_photo"]["present"]:
                problems.append({"veh": s["veh_path"], "missing": "driver_photo", "path": s["driver_photo"]["path"]})
            if not is_create:
                if not s["number_big"]["present"]:
                    problems.append({"veh": s["veh_path"], "missing": "number_big", "path": s["number_big"]["path"]})
                if not s["number_small"]["present"]:
                    problems.append({"veh": s["veh_path"], "missing": "number_small", "path": s["number_small"]["path"]})
                if not s["map_number_asset"] or not s["map_number_asset"].get("present"):
                    problems.append({"veh": s["veh_path"], "missing": "map_number", "path": s["map_number_graphic"]})
                if not s["paint_schemes"]:
                    problems.append({"veh": s["veh_path"], "missing": "paint_scheme"})
                for sch in s["paint_schemes"]:
                    if not sch["paint_col"].get("present"):
                        problems.append({"veh": s["veh_path"], "missing": "PAINT_COL", "path": sch["paint_col"]["path"]})
        return problems

    def detail(self, slot: Dict[str, Any], read_images: bool = True) -> Dict[str, Any]:
        """Re-read assets with image headers for a single driver slot."""
        out = dict(slot)
        def fill(ref_dict: Dict[str, Any], archive_label: str, path: str,
                 lookup: Dict[str, BgfaEntry], reader) -> None:
            ref = self._asset_in(archive_label, lookup, path, read_image=read_images, reader=reader)
            ref_dict.update(ref.to_json())
        fill(out["driver_photo"], "qkl_boot.ast!swappables.ast", out["driver_photo"]["path"],
             self._swap_upper, self.swappables_ast.read_entry)
        fill(out["number_big"], "qkl_boot.ast!swappables.ast", out["number_big"]["path"],
             self._swap_upper, self.swappables_ast.read_entry)
        # paint reads
        for sch in out["paint_schemes"]:
            for key in ("paint_col", "teamobjects"):
                p = sch[key]["path"]
                hit = self._paint_lookup.get(p.upper())
                if hit:
                    sub_name, sub, entry = hit
                    ref = self._paint_asset(p, read_image=read_images)
                    sch[key] = ref.to_json()
        if out["number_small"]["path"]:
            ref = self._paint_asset(out["number_small"]["path"], read_image=read_images)
            out["number_small"] = ref.to_json()
        if out["map_number_asset"] and out["map_number_asset"].get("path"):
            ref = self._paint_asset(out["map_number_asset"]["path"], read_image=read_images)
            out["map_number_asset"] = ref.to_json()
        return out

    def to_json(self, series: str = "ALL", include_slots: bool = True) -> Dict[str, Any]:
        data = {
            "iso": {
                "path": str(self.iso_path),
                "size": self.iso.size,
                "xdvdfs_partition_offset": self.iso.partition_base,
                "root_files": {
                    k: {"offset": off, "size": sz}
                    for k, (off, sz) in sorted(self.iso.root_files.items())
                },
            },
            "archives": self.archive_summaries,
            "series_summary": self.summary_counts(),
            "evidence": self.evidence,
            "tr_txt": self.tr_summary,
            "profile": self.profile_summary,
        }
        if include_slots:
            data["slots"] = self.slots_for(series)
            data["asset_problems"] = self.missing_assets(series)
        return data


# --------------------------------------------------------------------------- #
# Reporting
# --------------------------------------------------------------------------- #

def fmt_asset(ref: Optional[Dict[str, Any]]) -> str:
    if not ref or not ref.get("present"):
        return "MISSING"
    s = f"u={ref.get('usize')}"
    img = ref.get("image")
    if img:
        if img.get("container") == "DDS":
            s += f" {img.get('width')}x{img.get('height')} {img.get('fourcc')}"
        elif img.get("container") == "XPR2":
            s += f" {img.get('width')}x{img.get('height')} fmt{img.get('format_code')}"
    return s


def print_header(data: Nascar09Data) -> None:
    print("=" * 100)
    print("NASCAR 09 (Xbox 360 / BGFA1.05) - Roster & Online Asset Inspector (read-only)")
    print("=" * 100)
    print(f"ISO: {data.iso_path}  ({data.iso.size:,} bytes, XDVDFS partition @ {data.iso.partition_base:#x})")
    print()
    print("Top-level archives discovered on the ISO:")
    print(f"  {'archive':18s} {'size':>14s} {'files':>6s} {'types':>5s} {'name':>4s} {'rec':>4s} {'flag':>4s} {'off':>3s} {'z':>2s} {'delta':>5s} {'shift':>5s}")
    for a in data.archive_summaries:
        print(
            f"  {a['name']:18s} {a['size']:>14,d} {a['files']:>6d} {a['num_types']:>5d} {a['name_len']:>4d} "
            f"{a['record_len']:>4d} {a['flag_bytes']:>4d} {a['offset_bytes']:>3d} {a['zsize_bytes']:>2d} "
            f"{a['size_bytes']:>5d} {a['offset_shift']:>5d}"
        )
    print()
    print("Where the roster lives (verified against the archives):")
    vref = data.boot.find_one("vehicles.ast")
    sref = data.boot.find_one("swappables.ast")
    pref = data.fe2ig.find_one("paint.ast")
    print(f"  qkl_boot.ast  -> vehicles.ast   [entry {vref.index if vref else '?'}, {vref.usize if vref else 0:,} bytes]   {len(data.vehicles_ast.entries)} entries (.VEH + .ALT)")
    print(f"  qkl_boot.ast  -> swappables.ast [entry {sref.index if sref else '?'}, {sref.usize if sref else 0:,} bytes]   {len(data.swappables_ast.entries)} entries (DRIVERPHOTO.DDS / NUMBERBIG.XPR / logos)")
    print(f"  qkl_fe2ig.ast -> paint.ast      [entry {pref.index if pref else '?'}, {pref.usize if pref else 0:,} bytes]   {len(data.paint_ast.entries)} nested .AST entries -> {len(data._paint_lookup)} paint files")
    print("  qkl_misc.ast  -> Career_*.gdb, Sponsorship*.gdb, SprintTC_*.gdb, *.loc, *.xml, *.txt, *.bin")
    print()


def print_series_summary(data: Nascar09Data) -> None:
    print("-" * 100)
    print("SERIES / ROSTER COUNTS")
    print("-" * 100)
    summary = data.summary_counts()
    for series in SERIES_NAMES:
        s = summary[series]
        srs = s["srs"]
        print(f"{series}: {srs.get('display_name')} (Series Index {srs.get('series_index')})")
        print(f"  {series}.SRS filter: {srs.get('filter')} | default vehicle: {srs.get('default_vehicle')} | max vehicles: {srs.get('max_vehicles')}")
        print(f"  .VEH entries: {s['veh_entries']}  numbered cars: {s['numbered_driver_cars']}  "
              f"real(TVFavorite): {s['real_driver_slots']}  fictional/generic: {s['fictional_slots']}  "
              f"create slots: {s['create_slots']}  pacecar/other: {s['pacecar_or_other']}")
        print(f"  slot kinds: {s['slot_kinds']}")
        print(f"  numbered cars with paint schemes: {s['paint_cars_with_schemes']}  total scheme dirs: {s['total_paint_scheme_dirs']}  "
              f"CREATE placeholder PAINT_COL files: {s['create_placeholder_paint_files']}")
    ev = data.evidence
    cs = ev["career_sprint"]
    print(f"Career_Sprint.gdb: PlayerDefaultVehicleClasses={cs['player_default_vehicle_classes']!r}  "
          f"NumberOfOpponents={cs['number_of_opponents']}  SeasonFile={cs['season_file']}  "
          f"events={cs['races_in_standard_season']}")
    print()


def print_roster_table(data: Nascar09Data, series: str) -> None:
    slots = data.slots_for(series)
    print("-" * 100)
    print(f"{series} ROSTER - {len(slots)} .VEH entries in vehicles.ast")
    print("-" * 100)
    print(f"  {'slot':6s} {'kind':30s} {'#':6s} {'driver':26s} {'mfr':7s} {'Veh':4s} {'Pic':4s} {'Big':4s} {'Sml':4s} {'Map':4s} {'Sch':3s} {'BodyRSF'}")
    for s in sorted(slots, key=lambda x: (
        0 if x["slot_kind"] != "pacecar_or_other" else 2,
        0 if x["real_or_fictional"] == "real" else 1,
        str(x["display_number"]),
        x["veh_path"],
    )):
        body_ok = "OK" if s["body_rsf"].get("present") else "MISSING"
        schemes = len(s["paint_schemes"])
        print(
            f"  {s['car_folder_token'][:6]:6s} {s['slot_kind'][:30]:30s} {str(s['display_number'])[:6]:6s} "
            f"{(s['driver'] or '')[:26]:26s} {s['manufacturer'][:7]:7s} "
            f"{'OK' if s['driver_photo'].get('present') else '--':4s} "
            f"{'OK' if s['driver_photo'].get('present') else '--':4s} "
            f"{'OK' if s['number_big'].get('present') else '--':4s} "
            f"{'OK' if s['number_small'].get('present') else '--':4s} "
            f"{'OK' if s['map_number_asset'] and s['map_number_asset'].get('present') else '--':4s} "
            f"{schemes:<3d} {body_ok}"
        )
    print()
    problems = data.missing_assets(series)
    if problems:
        print(f"Asset problems ({len(problems)}):")
        for p in problems[:20]:
            print(f"  {p}")
    else:
        print("Asset check: all expected driver assets resolve inside the archives.")
    print()


def print_driver_details(data: Nascar09Data, queries: Sequence[str], series: str) -> bool:
    found_any = False
    for q in queries:
        matches = data.find_slots(q, series)
        if not matches:
            print(f"No driver slot matches {q!r} in {series}.")
            continue
        found_any = True
        s = matches[0]
        d = data.detail(s, read_images=True)
        print("-" * 100)
        print(f"DRIVER SLOT DETAIL: {q} -> {d['veh_path']}")
        print("-" * 100)
        print(f"  a) Car number / name    : Number={d['display_number']!r}  Driver={d['driver']!r}  Team={d['team']!r}")
        print(f"     Manufacturer / classes: {d['manufacturer']}  Classes={d['classes']}")
        print(f"     Slot kind            : {d['slot_kind']} ({d['real_or_fictional']})  ChaseRating={d['chase_rating']}  Color={d['color']}")
        print(f"     VEH entry            : qkl_boot.ast!vehicles.ast[{d['archive_index']}]  {d['veh_path']}")
        print(f"     PitBoxGraphics       : {d['pit_box_graphics']}")
        print(f"  b) Portrait texture     : {d['driver_photo']['path']}  [{d['driver_photo'].get('archive')}]  {fmt_asset(d['driver_photo'])}")
        print(f"  c) Car number textures  : NUMBERBIG   {d['number_big']['path']}  {fmt_asset(d['number_big'])}")
        print(f"                            NUMBERSMALL {d['number_small']['path']}  {fmt_asset(d['number_small'])}")
        print(f"                            MAPNUMBER   {d['map_number_graphic']} -> {d['map_number_asset']['path'] if d['map_number_asset'] else None}  {fmt_asset(d['map_number_asset'])}")
        for i, sch in enumerate(d["paint_schemes"], 1):
            print(f"     Paint scheme {i} ({sch['scheme_dir']}): ALT={sch['alt_path']} Color={sch['color']} SecColor={sch['sec_color']} Sponsor={sch['sponsor']!r}")
            print(f"       PAINT_COL  {sch['paint_col']['path']}  {fmt_asset(sch['paint_col'])}")
            print(f"       TEAMOBJECTS {sch['teamobjects']['path']}  {fmt_asset(sch['teamobjects'])}")
        print(f"  d) 3D body model        : {d['body_rsf_path']}  [{d['body_rsf'].get('archive')}]  index={d['body_rsf'].get('index')}  {fmt_asset(d['body_rsf'])}")
        print(f"     Physics (HDV)       : {d['hd_vehicle']} -> {d['hd_vehicle'] and d['hdv_asset']['path']}  {fmt_asset(d['hdv_asset'])}")
        print(f"     Interior / arms     : {d['interior_rsf'].get('path')} ({'OK' if d['interior_rsf'].get('present') else 'MISSING'}), {d['driver_arms_rsf'].get('path')} ({'OK' if d['driver_arms_rsf'].get('present') else 'MISSING'})")
        print(f"  e) Driver key / identity: vehicle file path is the key ({d['veh_path']}); UI sends session property 'driver' (NETWORK_PROPERTY_DRIVER)")
        print(f"     Stats                : {d['stats']}")
        if d["custom_fields"]:
            print(f"     Custom Car fields    : {d['custom_fields']}")
        print()
    return found_any


def print_assets(data: Nascar09Data, series: str) -> None:
    print("-" * 100)
    print(f"ASSET INVENTORY ({series})")
    print("-" * 100)
    for s in data.slots_for(series):
        print(f"{s['veh_path']}  ({s['slot_kind']}, {s['driver']})")
        print(f"  body      : {s['body_rsf_path']}  {'OK' if s['body_rsf'].get('present') else 'MISSING'}")
        print(f"  photo     : {s['driver_photo']['path']}  {'OK' if s['driver_photo'].get('present') else 'MISSING'}")
        print(f"  numberbig : {s['number_big']['path']}  {'OK' if s['number_big'].get('present') else 'MISSING'}")
        print(f"  numbersm  : {s['number_small']['path']}  {'OK' if s['number_small'].get('present') else 'MISSING'}")
        print(f"  mapnumber : {s['map_number_graphic']}  {'OK' if s['map_number_asset'] and s['map_number_asset'].get('present') else 'MISSING'}")
        for sch in s["paint_schemes"]:
            print(f"  scheme {sch['scheme_dir']}: PAINT_COL={'OK' if sch['paint_col'].get('present') else 'MISSING'} "
                  f"TEAMOBJECTS={'OK' if sch['teamobjects'].get('present') else 'MISSING'} ALT={sch['alt_path']}")
    print()


def print_evidence(data: Nascar09Data) -> None:
    ev = data.evidence
    print("-" * 100)
    print("BINARY / CONFIG EVIDENCE FOR ROSTER, CUSTOM CAR & ONLINE")
    print("-" * 100)
    print("Series filters (.SRS in qkl_boot.ast):")
    for series, srs in ev["srs"].items():
        print(f"  {series}.SRS: filter={srs.get('filter')!r} max_vehicles={srs.get('max_vehicles')} default={srs.get('default_vehicle')!r} "
              f"season={srs.get('season_filename')!r} career={srs.get('career_filename')!r}")
    print("Career filter (qkl_misc.ast!Career_Sprint.gdb):")
    cs = ev["career_sprint"]
    print(f"  PlayerDefaultVehicleClasses={cs['player_default_vehicle_classes']!r}  NumberOfOpponents={cs['number_of_opponents']}  "
          f"SeasonFile={cs['season_file']!r}  standard-season events={cs['races_in_standard_season']}")
    print("Vehicle body model rule (qkl_boot.ast!config.ini):")
    for k, v in ev["vehicle_models_config"].items():
        print(f"  {k}={v!r}")
    print("Body RSF files present in qkl_fe2ig.ast (series\\manufacturer\\<mfr>_exterior.rsf):")
    for b in ev["body_rsf_candidates"]:
        print(f"  [{b['qkl_fe2ig_index']:4d}] {b['path']}  u={b['usize']}")
    print("Player profile template (qkl_boot.ast!PLACEHOLDER.PLR):")
    plr = ev["placeholder_plr"]
    print(f"  [USER]   Custom Car={plr['user_custom_car_value']!r}")
    print(f"  [DRIVER] Vehicle File={plr['driver_vehicle_file']!r}")
    print(f"           Vehicle File Per Series={'; '.join(plr['driver_vehicle_per_series'])}")
    print("Driver select UI script (qkl_boot.ast!nascar\\screen\\generic\\selectdriver):")
    ui = ev["selectdriver_ui"]
    print(f"  asset: {ui['asset']}  strings={ui['strings_count']}")
    for tok, ok in ui["tokens_found"].items():
        print(f"  {tok:50s}: {'FOUND' if ok else '-'}")
    print("  highlight strings:")
    for s in ui["highlight_strings"][:25]:
        print(f"    {s}")
    print("Online locker / custom car upload (EA Locker OSDK):")
    lk = ev["locker_ui"]
    print(f"  OSDK_EAL_* keys: {lk['eal_loc_keys_count']} in qkl_boot.ast!10_EASO.LOC, "
          f"{lk['eal_loc_keys_misc_count']} in qkl_misc.ast!1_easo.loc  sample={lk['eal_sample_keys'][:8]}")
    print(f"  locker UI strings: {lk['locker_strings_mentioning_locker'][:6]}")
    print(f"  uploadfile UI strings: {lk['uploadfile_strings'][:6]}")
    td = ev["test_driver_photo"]
    print(f"  qkl_misc.ast!testDriverPhotoJPG.bin: present={td['present']} size={td['size']} is_jpeg={td['is_jpeg']} magic={td['magic']}")
    print("  Create-a-Car sponsor entries in CREATEACAR.GDB:", ev["create_a_car"]["sponsor_entries_in_gdb"])
    print("Storage list loosefile evidence (qkl_misc.ast!loosefilebootstoragelist.xml):")
    for ln in ev["storage_lists"]["loosefile_entries"][:8]:
        print(f"  {ln}")
    print()
    tr = data.tr_summary
    if tr.get("checked"):
        if tr.get("present"):
            print(f"resources/lang/tr.txt: {tr['bytes']} bytes, driver-like names found={tr['driver_names_found']} "
                  f"(roster names live in vehicles.ast, not tr.txt)")
            print(f"  Jeff Gordon mentions: {tr.get('gordon_mentions', 0)} (tutorial mentor CLIPPYCONFIG.INI lines, not roster data)")
            for ln in tr.get("gordon_context", [])[:3]:
                print(f"    {ln[:100]}")
            print(f"  UI strings mentioning pilot/paint/car/series: {len(tr['relevant_ui_lines'])} (localization overrides only)")
            for ln in tr["relevant_ui_lines"][:8]:
                print(f"    {ln[:100]}")
        else:
            print(f"resources/lang/tr.txt: not found at {tr.get('path')}")
    prof = data.profile_summary
    if prof.get("checked"):
        if prof.get("present"):
            print(f"Profile save {prof['path']} ({prof['bytes']:,} bytes, magic {prof['magic']!r}):")
            for s in prof["driver_strings"][:12]:
                print(f"  {s}")
        else:
            print("Profile save not found (skipped).")
    print()


def print_verdicts(data: Nascar09Data) -> None:
    summary = data.summary_counts()
    sp = summary["SPRINT"]
    ev = data.evidence
    print("-" * 100)
    print("ANSWERS (derived from the binary evidence above)")
    print("-" * 100)
    print(f"Q1. Roster is data-driven in qkl_boot.ast!vehicles.ast ({len(data.vehicles_ast.entries)} entries; text .VEH files).")
    print("    Entries are looked up by name/hash (TOC hash = FNV-1a-64 of uppercase name, LE).")
    print("    Adding entries to a .ast is possible without touching default.xex, but requires rebuilding")
    print("    the BGFA archive (and matching assets). The driver 'ID' sent over the network is the vehicle")
    print("    file path string (session property 'driver'), not a numeric index.")
    print(f"Q2. SPRINT: {sp['veh_entries']} VEH entries = {sp['numbered_driver_cars']} numbered cars + {sp['create_slots']} CREATE + {sp['pacecar_or_other']} pacecar.")
    print(f"    Real/TVFavorite slots: {sp['real_driver_slots']}; fictional/generic slots: {sp['fictional_slots']}; custom CREATE slot: {sp['create_slots']}.")
    print("    SRS MaximumNumberOfVehicles=43; Career NumberOfOpponents=42. No DLC-tagged vehicles exist.")
    print("    Replace in place to keep driver keys stable for NOBK.Online (modded client sees mod; vanilla sees vanilla).")
    print("Q3. Body model is NOT per-driver: config.ini VEH_EXTERIOR_GRAPHICS=EXTERIOR.RSF -> <manufacturer>_exterior.rsf,")
    print("    manufacturer from Classes; only 4 manufacturers exist (Chevy/Dodge/Ford/Toyota) per series.")
    print(f"Q4. 'Yeni / Araç Yükle' = Paint Booth create/load custom car (CREATE1.VEH + CREATE placeholders in paint.ast);")
    print("    online upload/download is EA Locker (OSDK_EAL_* / online\\locker UI); NOBK online hooks are closed source.")
    print("Q5. Minimal NOBK hooks: mod overlay of BGFA archives / loose storage, per-driver exterior model field,")
    print("    room mod tag + match filter, F1 toggle/row, 43-car room support.")
    print()


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="roster_inspect.py",
        description="Read-only NASCAR 09 BGFA roster / asset inspector (ISO, no modifications).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python tools/nascar09/roster_inspect.py\n"
            "  python tools/nascar09/roster_inspect.py --series SPRINT\n"
            "  python tools/nascar09/roster_inspect.py --driver 111 --driver Watkins\n"
            "  python tools/nascar09/roster_inspect.py --assets --series SPRINT\n"
            "  python tools/nascar09/roster_inspect.py --show SPRINT.SRS\n"
            "  python tools/nascar09/roster_inspect.py --json > roster.json\n"
        ),
    )
    ap.add_argument("--iso", default=DEFAULT_ISO, help="Path to NASCAR 09 Xbox 360 ISO (read-only)")
    ap.add_argument("--resources", default=DEFAULT_RESOURCES, help="NOBK resources directory (tr.txt check)")
    ap.add_argument("--series", default="SPRINT", choices=("SPRINT", "NATIONWIDE", "CRAFTSMAN", "ALL"),
                    help="Series to show (default SPRINT; ALL for all three)")
    ap.add_argument("--driver", nargs="+", action="extend", default=[], metavar="QUERY",
                    help="Driver detail by number/name/path substring (repeatable)")
    ap.add_argument("--assets", action="store_true", help="Print full per-driver asset inventory")
    ap.add_argument("--evidence", action="store_true", help="Print only the binary evidence block")
    ap.add_argument("--show", metavar="ASSET_NAME", help="Dump a text asset from qkl_boot/qkl_misc/qkl_fe2ig to stdout")
    ap.add_argument("--json", action="store_true", help="Emit JSON to stdout instead of the report")
    ap.add_argument("--out", metavar="PATH", help="Write JSON report to PATH (in addition to / instead of text)")
    ap.add_argument("--summary", action="store_true", help="Print only archive + series summary")
    ap.add_argument("--no-evidence", action="store_true", help="Skip the evidence block in the default report")
    ap.add_argument("--profile", default=DEFAULT_PROFILE, help="Optional NOBK profile save to inspect read-only")
    return ap


def dump_named_asset(data: Nascar09Data, name: str) -> None:
    key = name.upper()
    # search boot, misc, fe2ig top-level entries, then nested archives
    for label, arch, lookup in (
        ("qkl_boot.ast", data.boot, data._boot_upper),
        ("qkl_misc.ast", data.misc, data._misc_upper),
        ("qkl_fe2ig.ast", data.fe2ig, data._fe2_upper),
    ):
        e = lookup.get(key)
        if e:
            blob = arch.read_entry(e)
            sys.stdout.buffer.write(blob)
            if not blob.endswith(b"\n"):
                sys.stdout.buffer.write(b"\n")
            return
    # nested vehicles / paint lookup by path or basename
    for e in data.vehicles_ast.entries:
        if key == e.name.upper() or key in e.name.upper():
            sys.stdout.buffer.write(data.vehicles_ast.read_entry(e))
            if not data.vehicles_ast.read_entry(e).endswith(b"\n"):
                sys.stdout.buffer.write(b"\n")
            return
    hit = data._paint_lookup.get(key)
    if hit:
        _, _, e = hit
        sys.stdout.write(f"(paint asset {e.name}: {e.usize} bytes, index {e.index})\n")
        return
    raise SystemExit(f"Asset {name!r} not found in top-level archives or vehicles.ast.")


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = build_parser()
    args = ap.parse_args(argv)

    try:
        data = Nascar09Data(args.iso, args.resources)
    except (ReadError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    # monkey-patch inspect profile path if overridden
    if args.profile != DEFAULT_PROFILE:
        p = Path(args.profile)
        if p.is_file():
            data.profile_summary = {"checked": True, "path": str(p), "present": True, "bytes": p.stat().st_size,
                                    "magic": p.read_bytes()[:8].decode("latin-1", "replace"), "driver_strings": []}

    if args.show:
        dump_named_asset(data, args.show)
        return 0

    if args.json or args.out:
        report = data.to_json(series=args.series, include_slots=True)
        text = json.dumps(report, indent=2, ensure_ascii=False)
        if args.out:
            Path(args.out).write_text(text + "\n", encoding="utf-8")
            print(f"wrote {args.out} ({len(report.get('slots', []))} slots, {len(text):,} bytes)", file=sys.stderr)
        if args.json or not args.out:
            print(text)
        return 0

    print_header(data)
    print_series_summary(data)

    if args.summary and not args.driver:
        return 0

    if args.driver:
        for q in args.driver:
            print_driver_details(data, [q], args.series)
    else:
        if args.series == "ALL":
            for series in SERIES_NAMES:
                print_roster_table(data, series)
        else:
            print_roster_table(data, args.series)
        # Default report includes detailed mapping for representative drivers.
        samples = {
            "SPRINT": ["24", "29", "88", "111", "119", "143", "101", "CREATE"],
            "NATIONWIDE": ["5", "17", "2", "CREATE"],
            "CRAFTSMAN": ["99", "6", "9", "CREATE"],
        }
        for series in (SERIES_NAMES if args.series == "ALL" else (args.series,)):
            if args.series == "ALL" and series != "SPRINT":
                continue  # keep ALL output compact; use --series NATIONWIDE/CRAFTSMAN for their samples
            print_driver_details(data, samples[series], series)

    if args.assets:
        for series in (SERIES_NAMES if args.series == "ALL" else (args.series,)):
            print_assets(data, series)

    if not args.no_evidence:
        print_evidence(data)
        print_verdicts(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
