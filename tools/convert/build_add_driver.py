#!/usr/bin/env python3
"""Add a brand-new 62nd NASCAR 09 Sprint Cup driver (Lightning McQueen #95)
without modifying any existing driver, and optionally add a 5th manufacturer
(``MCQUEEN``) with its own exterior RSF body.

Unlike ``build_poc_mcqueen.py`` (which *replaces* the existing FORD/99 slot),
this tool implements true BGFA1.05 TOC **entry addition**:

  * updates ``count`` (uint32 at 0x0c) and ``toc_size`` (uint64 at 0x18) in
    the BGFA header (all other header fields are preserved),
  * copies ``flag`` + ``type_index`` from a sibling template entry,
  * computes the FNV-1a-64 name hash, NUL-padded fixed-width name, zlib payload
    and ``delta = usize - zsize``,
  * re-sorts the whole TOC by ascending uint64 hash when (and only when) the
    source archive was hash-sorted,
  * streams untouched payloads verbatim (so 2.3 GB ``qkl_fe2ig.ast`` stays
    memory-efficient).

Two experiments:

  ``--experiment 1`` (62nd driver on FORD):
      Carl Edwards ``SPRINT\\FORD\\99\\...`` and all 61 existing drivers remain
      100% untouched.  Adds ``SPRINT\\FORD\\95\\...`` entries to vehicles.ast,
      swappables.ast, paint.ast!SPRINT.AST and paint.ast!MAPNUMBERS.AST.
      With ``--rsf`` replaces ``sprint\\ford\\ford_exterior.rsf`` (Phase 2
      behaviour); without it the vanilla Ford body is untouched.

  ``--experiment 2`` (new 5th manufacturer MCQUEEN):
      Adds ``SPRINT\\MCQUEEN\\95\\...`` driver assets plus MCQUEEN logo assets,
      and ADDS a brand-new ``sprint\\mcqueen\\mcqueen_exterior.rsf`` to
      qkl_fe2ig.ast.  The four vanilla sprint exterior RSFs
      (chevy/ford/dodge/toyota) and all 61 existing drivers stay 100% untouched.

Usage:
    python tools/convert/build_add_driver.py --experiment 1 \\
        --extracted-dir "D:\\Games\\NASCAR09-NOBK-Online\\Game_Extracted_Vanilla" \\
        --out-dir work/add_driver_test/exp1 \\
        [--rsf path\\to\\mcqueen_ford_exterior.rsf]

    python tools/convert/build_add_driver.py --experiment 2 \\
        --extracted-dir "D:\\Games\\NASCAR09-NOBK-Online\\Game_Extracted_Vanilla" \\
        --out-dir work/add_driver_test/exp2 \\
        --rsf path\\to\\mcqueen_ford_exterior.rsf
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import struct
import sys
import time
import zlib
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from tools.convert import car_to_n09, iso_extract, xpr_mip  # noqa: E402
from tools.convert.build_poc_mcqueen import (  # noqa: E402
    COPY_CHUNK,
    _sha256_file,
    fnv1a64,
    link_or_copy,
    load_root_archive,
)
from tools.nascar09 import bgfa  # noqa: E402

DEFAULT_EXTRACTED_DIR = r"D:\Games\NASCAR09-NOBK-Online\Game_Extracted_Vanilla"

# Expected archive entry counts for the vanilla Game_Extracted_Vanilla inputs.
EXPECTED_COUNTS = {
    1: {
        "qkl_boot.ast": 4286,
        "vehicles.ast": 313,
        "swappables.ast": 446,
        "paint.ast": 5,
        "SPRINT.AST": 211,
        "MAPNUMBERS.AST": 154,
        "qkl_fe2ig.ast": 1502,
    },
    2: {
        "qkl_boot.ast": 4286,
        "vehicles.ast": 313,
        "swappables.ast": 448,
        "paint.ast": 5,
        "SPRINT.AST": 211,
        "MAPNUMBERS.AST": 154,
        "qkl_fe2ig.ast": 1503,
    },
}

VANILLA_EXTERIOR_RSFS = [
    r"sprint\chevy\chevy_exterior.rsf",
    r"sprint\dodge\dodge_exterior.rsf",
    r"sprint\ford\ford_exterior.rsf",
    r"sprint\toyota\toyota_exterior.rsf",
]


@dataclass
class Addition:
    """A brand-new BGFA directory entry.

    ``template_name`` selects an existing sibling entry whose ``flag``,
    ``type_index`` and fixed-width ``name_raw`` length are copied.
    """

    name: str
    data: bytes
    template_name: str


@dataclass
class AliasEntry:
    """A zero-copy BGFA directory alias.

    ``name`` gets its own TOC record + FNV-1a-64 hash, but reuses the exact
    ``(flag, type_index, offset_raw, zsize, delta)`` of ``target_name`` so no
    payload bytes are written.
    """

    name: str
    target_name: str


class FieldWidthError(OverflowError):
    pass


# ---------------------------------------------------------------------------
# Field-width helpers / payload encoding
# ---------------------------------------------------------------------------
def _format_width_limits(c: bgfa.HeaderConfig) -> dict:
    limits = {
        "off_w": c.off_width,
        "zsize_w": c.zsize_width,
        "delta_w": c.delta_width,
        "align_shift": c.align_shift,
        "max_offset_raw": (1 << (8 * c.off_width)) - 1,
        "max_offset": ((1 << (8 * c.off_width)) - 1) << c.align_shift,
        "max_zsize": (1 << (8 * c.zsize_width)) - 1,
    }
    limits["max_delta"] = ((1 << (8 * c.delta_width)) - 1) if c.delta_width else None
    return limits


def _pack_checked(value: int, width: int, what: str) -> bytes:
    if width <= 0:
        if value != 0:
            raise FieldWidthError(f"{what}={value} but field width is 0")
        return b""
    maximum = (1 << (8 * width)) - 1
    if value < 0 or value > maximum:
        raise FieldWidthError(
            f"{what}={value} (0x{value:x}) does not fit in {width} byte(s) "
            f"(max {maximum} / 0x{maximum:x})")
    return value.to_bytes(width, "little")


def _encode_payload(data: bytes, compressed: bool, compress_level: int,
                    name: str) -> Tuple[bytes, int, int]:
    """Return ``(stored_bytes, zsize, delta)`` for an entry payload."""
    if not compressed:
        return data, len(data), 0
    comp = zlib.compress(data, compress_level)
    if len(comp) >= len(data):
        comp = zlib.compress(data, 1)
    if len(comp) >= len(data):
        raise ValueError(
            f"compressed entry {name!r} does not compress "
            f"({len(data)} -> {len(comp)})")
    return comp, len(comp), len(data) - len(comp)


# ---------------------------------------------------------------------------
# BGFA1.05 addition repacker
# ---------------------------------------------------------------------------
def repack_archive_with_additions(src: bgfa.BGFAArchive,
                                  replacements: Dict[int, bytes],
                                  additions: Sequence[Addition],
                                  out_path: str,
                                  compress_level: int = 9,
                                  label: str = "",
                                  progress: bool = True,
                                  aliases: Sequence[AliasEntry] = ()) -> dict:
    """Rebuild a BGFA1.05 archive with replacements AND/OR added entries.

    Header updates (verified against vehicles.ast, swappables.ast,
    SPRINT.AST, MAPNUMBERS.AST, paint.ast, qkl_boot.ast, qkl_fe2ig.ast):
      * 0x0c uint32 ``count``    -> src.count + len(additions) + len(aliases)
      * 0x18 uint64 ``toc_size`` -> len(src.prelude) + new_count * src.stride
      * everything else (magic, opaque checksum @0x08, h10=0x40, h14=0,
        config @0x20, trailer @0x30, type-id prelude) is byte-preserved.

    Added entries copy ``flag`` and ``type_index`` from ``template_name``,
    compute ``hash8 = FNV-1a-64(new_name)``, NUL-pad ``name_raw`` to the
    template's fixed name width, and zlib-compress when ``flag == 0x11``.
    Aliases get their own TOC record (name + FNV-1a-64 hash) that reuses the
    target's exact flag/type_index/offset/zsize/delta with zero extra payload
    bytes.  If the source TOC was hash-sorted ascending by uint64 hash, the
    combined TOC is sorted ascending; otherwise existing order is preserved
    and the additions/aliases are appended.  Untouched payloads are
    stream-copied verbatim.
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

    for idx in replacements:
        if idx < 0 or idx >= src.count:
            raise IndexError(f"replacement index {idx} out of range for {label}")

    src_hashes = [struct.unpack("<Q", e.hash8)[0] for e in src.entries]
    was_hash_sorted = (src_hashes == sorted(src_hashes))

    # Build the combined work list (existing entries + additions).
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
    if new_count >= (1 << 32):
        raise FieldWidthError(f"{label}: entry count {new_count} exceeds uint32")
    if new_toc_size >= (1 << 64):
        raise FieldWidthError(f"{label}: toc_size {new_toc_size} exceeds uint64")

    dir_end = src.dir_start + new_count * src.stride
    cursor = (dir_end + align - 1) & ~(align - 1)

    planned: List[dict] = []
    planned_by_name: Dict[str, dict] = {}
    for it in work_items:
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
                "from_src": False,
                "kind": "alias",
                "target_name": it["target_name"],
            })
            continue
        if it["kind"] == "existing":
            e = it["entry"]
            if e.index in replacements:
                data = replacements[e.index]
                inline, zsize, delta = _encode_payload(
                    data, e.compressed, compress_level, it["name"])
                from_src = False
            else:
                inline = None
                zsize = e.zsize
                delta = e.delta
                from_src = True
        else:
            compressed = bool(it["flag"] & 1)  # 0x11 -> zlib, 0x10 -> stored
            inline, zsize, delta = _encode_payload(
                it["data"], compressed, compress_level, it["name"])
            from_src = False

        # All field-width checks BEFORE writing anything.
        _pack_checked(zsize, c.zsize_width, f"zsize({it['name']})")
        if c.delta_width:
            _pack_checked(delta, c.delta_width, f"delta({it['name']})")
        elif delta != 0:
            raise FieldWidthError(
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
            "from_src": from_src,
            "kind": it["kind"],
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
        raise FieldWidthError(
            f"{label}: max offset 0x{used_max_offset:x} exceeds off_w limit "
            f"0x{limits['max_offset']:x}; width promotion required")
    if used_max_zsize > limits["max_zsize"]:
        raise FieldWidthError(
            f"{label}: max zsize {used_max_zsize} exceeds zsize_w limit "
            f"{limits['max_zsize']}")

    # Updated BGFA1.05 header: only count @0x0c and toc_size @0x18 change.
    header = bytearray(src.header_raw)
    struct.pack_into("<I", header, 0x0C, new_count)
    struct.pack_into("<Q", header, 0x18, new_toc_size)

    # Directory blob in TOC order.
    dir_blob = bytearray()
    for p in planned:
        dir_blob.append(p["flag"])
        if c.has_type_byte:
            dir_blob.append(p["type_index"]
                            if p["type_index"] is not None else 0)
        dir_blob += p["hash8"]
        dir_blob += p["off_raw"].to_bytes(c.off_width, "little")
        dir_blob += p["zsize"].to_bytes(c.zsize_width, "little")
        if c.delta_width:
            dir_blob += p["delta"].to_bytes(c.delta_width, "little")
        dir_blob += p["name_raw"]
    if len(dir_blob) != new_count * src.stride:
        raise AssertionError(
            f"directory size mismatch: {len(dir_blob)} != "
            f"{new_count * src.stride}")

    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    tmp_path = out_path + ".tmp"
    with open(tmp_path, "wb") as out:
        out.write(bytes(header))
        out.write(src.prelude)
        out.write(dir_blob)
        src_read = src.src.read_at
        for p in planned:
            if p.get("kind") == "alias":
                continue  # zero-copy: aliases reuse their target's payload
            gap = p["offset"] - out.tell()
            if gap < 0:
                raise AssertionError(
                    f"overlapping payload at entry {p['name']!r}")
            if gap:
                out.write(b"\0" * gap)
            if p["inline"] is not None:
                out.write(p["inline"])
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


# ---------------------------------------------------------------------------
# Full post-repack verification
# ---------------------------------------------------------------------------
def verify_added_archive(src: bgfa.BGFAArchive,
                         out_path: str,
                         additions: Sequence[Addition],
                         replacements: Optional[Dict[int, bytes]] = None,
                         label: str = "",
                         full: bool = False,
                         sample_untouched: int = 8,
                         raw_check_names: Optional[Sequence[str]] = None,
                         aliases: Sequence[AliasEntry] = ()) -> dict:
    """Re-open an archive produced by ``repack_archive_with_additions`` and
    verify it exhaustively.

    Checks:
      * BGFA header re-parses; ``count`` @0x0c and ``toc_size`` @0x18 have the
        exact new values and every other header byte is unchanged;
      * directory layout/config/type-id table preserved;
      * if the source was hash-sorted, output is still hash-sorted ascending
        with no duplicate hashes (otherwise existing order is preserved);
      * all entries are aligned and in-bounds;
      * every added entry resolves by name + hash, has the template's
        flag/type_index and decompresses to the exact expected bytes;
      * every alias entry resolves by name + hash, reuses the exact
        (offset, zsize, delta, flag, type_index) of its target and reads back
        the exact target payload bytes;
      * every existing entry resolves and keeps flag/type/hash/name_raw;
        replacements decompress to exact expected bytes; untouched entries
        keep zsize/delta and decompress identically in ``full`` mode;
      * in non-full mode (2.3 GB qkl_fe2ig.ast) untouched entries are checked
        by raw-byte comparison on first/last/largest (+ explicit names) and by
        full decompression on a spread sample.
    """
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
            raise AssertionError(
                f"{label}: BGFA header mismatch (count/toc_size update or "
                f"unexpected modification of another header field)")
        raw_count = struct.unpack_from("<I", out_arc.header_raw, 0x0C)[0]
        raw_toc = struct.unpack_from("<Q", out_arc.header_raw, 0x18)[0]
        if raw_count != expected_count or out_arc.count != expected_count:
            raise AssertionError(
                f"{label}: entry count {out_arc.count} (header {raw_count}) "
                f"!= expected {expected_count}")
        if raw_toc != expected_toc:
            raise AssertionError(
                f"{label}: toc_size 0x{raw_toc:x} != expected 0x{expected_toc:x}")
        if out_arc.cfg.raw != src.cfg.raw:
            raise AssertionError(f"{label}: config changed")
        if out_arc.type_ids != src.type_ids:
            raise AssertionError(f"{label}: type id prelude changed")
        if out_arc.prelude != src.prelude:
            raise AssertionError(f"{label}: prelude bytes changed")
        if out_arc.dir_start != src.dir_start or out_arc.stride != src.stride:
            raise AssertionError(f"{label}: directory layout changed")
        if out_arc.dir_start + out_arc.count * out_arc.stride != (
                src.dir_start + expected_count * src.stride):
            raise AssertionError(f"{label}: directory end mismatch")

        align = 1 << src.cfg.align_shift
        src_hashes = [struct.unpack("<Q", e.hash8)[0] for e in src.entries]
        was_hash_sorted = (src_hashes == sorted(src_hashes))
        out_hashes = [struct.unpack("<Q", e.hash8)[0] for e in out_arc.entries]
        if was_hash_sorted and out_hashes != sorted(out_hashes):
            raise AssertionError(
                f"{label}: output TOC is no longer hash-sorted ascending")
        if len(set(out_hashes)) != len(out_hashes):
            raise AssertionError(f"{label}: duplicate hashes in output TOC")
        if not was_hash_sorted and out_hashes[:src.count] != src_hashes:
            raise AssertionError(
                f"{label}: existing TOC order changed in unsorted archive")

        out_by_name: Dict[str, bgfa.Entry] = {}
        for e_out in out_arc.entries:
            key = e_out.name.upper()
            if key in out_by_name:
                raise AssertionError(
                    f"{label}: duplicate entry name {e_out.name!r}")
            out_by_name[key] = e_out
            if e_out.offset % align:
                raise AssertionError(
                    f"{label}: entry {e_out.name!r} offset not aligned")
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
            if e_out is None:
                raise AssertionError(
                    f"{label}: added entry {add.name!r} missing from output")
            if e_out.name != add.name:
                raise AssertionError(
                    f"{label}: added entry name mismatch {e_out.name!r} != "
                    f"{add.name!r}")
            exp_hash = struct.pack("<Q", fnv1a64(add.name))
            if e_out.hash8 != exp_hash:
                raise AssertionError(
                    f"{label}: added entry {add.name!r} hash mismatch")
            if e_out.flag != tmpl.flag or e_out.type_index != tmpl.type_index:
                raise AssertionError(
                    f"{label}: added entry {add.name!r} flag/type_index "
                    f"({e_out.flag:#x}/{e_out.type_index}) != template "
                    f"({tmpl.flag:#x}/{tmpl.type_index})")
            enc = add.name.encode("latin-1")
            exp_name_raw = enc + b"\x00" * (len(tmpl.name_raw) - len(enc))
            if e_out.name_raw != exp_name_raw:
                raise AssertionError(
                    f"{label}: added entry {add.name!r} name_raw mismatch")
            data = out_arc.read_entry(e_out, verify=True)
            if data != add.data:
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
        full_checked = 0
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
                expected = replacements[e_src.index]
                data = out_arc.read_entry(e_out, verify=True)
                if data != expected:
                    raise AssertionError(
                        f"{label}: replaced entry {e_src.name!r} payload mismatch")
                replaced_checked += 1
            else:
                if e_out.zsize != e_src.zsize or e_out.delta != e_src.delta:
                    raise AssertionError(
                        f"{label}: untouched entry {e_src.name!r} "
                        f"zsize/delta changed")
                if full:
                    da = src.read_entry(e_src, verify=True)
                    db = out_arc.read_entry(e_out, verify=True)
                    if da != db:
                        raise AssertionError(
                            f"{label}: untouched entry {e_src.name!r} "
                            f"payload changed")
                    full_checked += 1
        if replaced_checked != len(replacements):
            raise AssertionError(
                f"{label}: verified {replaced_checked} replacements, expected "
                f"{len(replacements)}")

        raw_checked = 0
        decompressed_sample_checked = 0
        if not full:
            untouched = [e for e in src.entries
                         if e.index not in replacements and e.zsize > 0]
            pick: List[bgfa.Entry] = []
            pick += untouched[:2]
            pick += untouched[-2:]
            pick += sorted(untouched, key=lambda e: e.zsize,
                           reverse=True)[:sample_untouched]
            if raw_check_names:
                by_name = {e.name.upper(): e for e in src.entries}
                for nm in raw_check_names:
                    e_src = by_name.get(nm.upper())
                    if e_src is None:
                        raise AssertionError(
                            f"{label}: raw-check entry {nm!r} not found")
                    if e_src.index not in replacements:
                        pick.append(e_src)
            seen = set()
            for e_src in pick:
                if e_src.index in seen:
                    continue
                seen.add(e_src.index)
                e_out = out_by_name[e_src.name.upper()]
                pos = 0
                n_total = e_src.zsize
                while pos < n_total:
                    n = min(COPY_CHUNK, n_total - pos)
                    a = src.src.read_at(e_src.offset + pos, n)
                    b = out_arc.src.read_at(e_out.offset + pos, n)
                    if a != b:
                        raise AssertionError(
                            f"{label}: untouched raw payload changed for "
                            f"{e_src.name!r}")
                    pos += n
                raw_checked += 1

            candidates = [e for e in untouched
                          if 0 < e.zsize <= 4 * 1024 * 1024]
            if candidates:
                k = min(4, len(candidates))
                idxs = ([0] if k == 1 else
                        [int(i * (len(candidates) - 1) / (k - 1))
                         for i in range(k)])
                seen_dec = set()
                for i in idxs:
                    e_src = candidates[i]
                    if e_src.index in seen_dec:
                        continue
                    seen_dec.add(e_src.index)
                    e_out = out_by_name[e_src.name.upper()]
                    da = src.read_entry(e_src, verify=True)
                    db = out_arc.read_entry(e_out, verify=True)
                    if da != db:
                        raise AssertionError(
                            f"{label}: untouched decompressed payload changed "
                            f"for {e_src.name!r}")
                    decompressed_sample_checked += 1

        return {
            "ok": True,
            "label": label,
            "entries": out_arc.count,
            "source_entries": src.count,
            "expected_entries": expected_count,
            "count_header": raw_count,
            "toc_size_header": raw_toc,
            "was_hash_sorted": was_hash_sorted,
            "hash_sort_preserved": (not was_hash_sorted) or
                                   (out_hashes == sorted(out_hashes)),
            "added_checked": added_checked,
            "aliases_checked": aliases_checked,
            "replaced_checked": replaced_checked,
            "full_payload_check": full,
            "untouched_checked_full": full_checked,
            "raw_entries_checked": raw_checked,
            "decompressed_sample_checked": decompressed_sample_checked,
        }
    finally:
        out_arc.close()


# ---------------------------------------------------------------------------
# McQueen asset builders (reusing car_to_n09 / xpr_mip helpers)
# ---------------------------------------------------------------------------
def make_driver_veh(template_bytes: bytes, number: str = "95",
                    driver: str = "Lightning, McQueen",
                    classes: str = "NASCAR, Sprint, Ford, TVFavorite",
                    map_graphic: str = "95_COT_mapnumber") -> bytes:
    """Build a brand-new .VEH from the template with CRLF line endings."""
    data = car_to_n09.make_veh(template_bytes, number=number, driver=driver)
    text = data.decode("latin-1")
    text = car_to_n09._replace_ini_line(
        text, "MapNumberGraphic", f"MapNumberGraphic={map_graphic}")
    text = car_to_n09._replace_ini_line(
        text, "Classes", f'Classes="{classes}"')
    # Enforce CRLF on every line.
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    out = text.encode("latin-1")
    for needle in (
            b"\r\nNumber=" + number.encode("latin-1") + b"\r\n",
            b'Driver="' + driver.encode("latin-1") + b'"',
            b"MapNumberGraphic=" + map_graphic.encode("latin-1"),
            b'Classes="' + classes.encode("latin-1") + b'"'):
        if needle not in out:
            raise AssertionError(f".VEH missing expected field {needle!r}")
    if b"\n" in out.replace(b"\r\n", b""):
        raise AssertionError(".VEH contains a non-CRLF newline")
    return out


def _fit_font(draw: ImageDraw.ImageDraw, text: str, max_w: int, max_h: int,
              start_size: int):
    size = max(8, start_size)
    while size > 6:
        font = car_to_n09._load_font(size)
        box = draw.textbbox((0, 0), text, font=font, stroke_width=1)
        if (box[2] - box[0]) <= max_w and (box[3] - box[1]) <= max_h:
            return font
        size -= 1
    return car_to_n09._load_font(6)


def _render_mcqueen_logo(width: int, height: int) -> Image.Image:
    red = car_to_n09.RUSTEZE_RED
    yellow = car_to_n09.RUSTEZE_YELLOW
    img = Image.new("RGBA", (width, height), red + (255,))
    draw = ImageDraw.Draw(img)
    border = max(2, min(width, height) // 22)
    draw.rectangle(
        (border // 2, border // 2, width - 1 - border // 2,
         height - 1 - border // 2),
        outline=yellow + (255,), width=border)
    # Top wordmark.
    f_top = _fit_font(draw, "MCQUEEN", int(width * 0.84),
                      int(height * 0.34), max(10, height // 5))
    draw.text((width // 2, int(height * 0.34)), "MCQUEEN", font=f_top,
              fill=yellow + (255,), anchor="mm", stroke_width=1,
              stroke_fill=(110, 10, 10, 255))
    # Bottom number.
    f_num = _fit_font(draw, "95", int(width * 0.45),
                      int(height * 0.42), max(12, height // 3))
    draw.text((width // 2, int(height * 0.69)), "95", font=f_num,
              fill=(255, 235, 120, 255), anchor="mm", stroke_width=2,
              stroke_fill=(90, 8, 8, 255))
    return img


def make_mfr_logobig(template_xpr: bytes) -> bytes:
    base_img = xpr_mip.decode_xpr_mips(template_xpr)[0]
    logo = _render_mcqueen_logo(base_img.width, base_img.height)
    return xpr_mip.encode_xpr_with_mips(logo, template_xpr)


def make_mfr_logosmall(template_dds: bytes) -> bytes:
    if len(template_dds) < 128 or template_dds[:4] != b"DDS ":
        raise ValueError("LOGOSMALL template is not a DDS file")
    height = struct.unpack_from("<I", template_dds, 12)[0]
    width = struct.unpack_from("<I", template_dds, 16)[0]
    logo = _render_mcqueen_logo(width, height)
    out = xpr_mip.encode_dxt5_dds_from_template(logo, template_dds)
    if len(out) != len(template_dds):
        raise AssertionError(
            f"logs small DDS size changed: {len(out)} != {len(template_dds)}")
    return out


def _pick_scheme01(mapping: Dict[str, bytes], label: str) -> Tuple[str, bytes]:
    hits = [(k, v) for k, v in mapping.items()
            if "\\99-01\\" in k.upper()]
    if len(hits) != 1:
        raise KeyError(
            f"expected exactly one 99-01 {label} template, found "
            f"{[k for k, _ in hits]}")
    return hits[0]


def generate_mcqueen_assets(zip_path: str, car_selector: str,
                            templates: "car_to_n09.TemplateBundle",
                            sw_arch: bgfa.BGFAArchive,
                            classes: str) -> dict:
    """Generate every McQueen #95 payload needed for experiments 1 and 2."""
    print(f"  loading car {car_selector} ...")
    car = car_to_n09.load_car(zip_path, car_selector)
    livery = car.livery_image().convert("RGBA")

    alt_name, alt_tmpl = _pick_scheme01(templates.alt_entries, "ALT")
    paint_name, paint_tmpl = _pick_scheme01(templates.paint_entries, "PAINT_COL")
    team_name, team_tmpl = _pick_scheme01(templates.team_entries, "TEAMOBJECTS")

    print(f"  encoding PAINT_COL.XPR (from {paint_name}) ...")
    paint_col = car_to_n09.make_paint_col(livery, paint_tmpl)
    print(f"  skinning TEAMOBJECTS.XPR (from {team_name}) ...")
    teamobjects = car_to_n09.make_teamobjects(team_tmpl, livery)
    print("  encoding DRIVERPHOTO.DDS / NUMBERBIG / NUMBERSMALL / MAPNUMBER ...")
    driverphoto = car_to_n09.make_driverphoto(templates.driverphoto_bytes, livery)
    numberbig = car_to_n09.make_number_xpr(templates.numberbig_bytes, "95")
    numbersmall = car_to_n09.make_number_xpr(templates.numbersmall_bytes, "95")
    mapnumber = car_to_n09.make_number_xpr(templates.mapnumber_bytes, "95")
    veh = make_driver_veh(
        templates.veh_bytes, number="95", driver="Lightning, McQueen",
        classes=classes, map_graphic="95_COT_mapnumber")
    alt = car_to_n09.make_alt(alt_tmpl)

    # Manufacturer logo templates (for experiment 2).
    logo_big_tmpl = car_to_n09.find_entry_ci(
        sw_arch, r"SPRINT\FORD\FORD_LOGOBIG.XPR")
    logo_small_tmpl = car_to_n09.find_entry_ci(
        sw_arch, r"SPRINT\FORD\FORD_LOGOSMALL.DDS")
    if logo_big_tmpl is None or logo_small_tmpl is None:
        raise KeyError("Ford manufacturer logo templates missing in swappables")
    print("  rendering MCQUEEN manufacturer logos ...")
    logo_big = make_mfr_logobig(sw_arch.read_entry(logo_big_tmpl))
    logo_small = make_mfr_logosmall(sw_arch.read_entry(logo_small_tmpl))

    return {
        "veh": veh,
        "alt": alt,
        "alt_template_name": alt_name,
        "paint_col": paint_col,
        "paint_template_name": paint_name,
        "teamobjects": teamobjects,
        "team_template_name": team_name,
        "driverphoto": driverphoto,
        "numberbig": numberbig,
        "numbersmall": numbersmall,
        "mapnumber": mapnumber,
        "logo_big": logo_big,
        "logo_small": logo_small,
    }


# ---------------------------------------------------------------------------
# Output count / entry presence verification
# ---------------------------------------------------------------------------
def verify_experiment_output(experiment: int, out_dir: str,
                             expected_counts: Optional[dict] = None) -> dict:
    """Re-open the final built folder and verify all archive entry counts and
    the key added entry names.  Raises AssertionError on any mismatch."""
    expected = expected_counts or EXPECTED_COUNTS[experiment]
    found: Dict[str, int] = {}
    boot = bgfa.BGFAArchive(bgfa.SliceSource(
        os.path.join(out_dir, "qkl_boot.ast")))
    try:
        found["qkl_boot.ast"] = boot.count
        ve = car_to_n09.find_entry_ci(boot, "vehicles.ast")
        sw = car_to_n09.find_entry_ci(boot, "swappables.ast")
        if ve is None or sw is None:
            raise AssertionError("vehicles.ast / swappables.ast missing in output qkl_boot.ast")
        veh_arc = car_to_n09.open_archive_bytes(
            boot.read_entry(ve, verify=True), "vehicles.ast")
        sw_arc = car_to_n09.open_archive_bytes(
            boot.read_entry(sw, verify=True), "swappables.ast")
        found["vehicles.ast"] = veh_arc.count
        found["swappables.ast"] = sw_arc.count
        mfr = "FORD" if experiment == 1 else "MCQUEEN"
        must_exist = {
            "vehicles.ast": [fr"SPRINT\{mfr}\95\95.VEH",
                             fr"SPRINT\{mfr}\95\95-01\01.ALT"],
            "swappables.ast": [fr"SPRINT\{mfr}\95\95_DRIVERPHOTO.DDS",
                               fr"SPRINT\{mfr}\95\95_NUMBERBIG.XPR"],
        }
        if experiment == 2:
            must_exist["swappables.ast"] += [
                r"SPRINT\MCQUEEN\MCQUEEN_LOGOBIG.XPR",
                r"SPRINT\MCQUEEN\MCQUEEN_LOGOSMALL.DDS",
            ]
        for arc_name, arc in (("vehicles.ast", veh_arc),
                              ("swappables.ast", sw_arc)):
            for nm in must_exist[arc_name]:
                if car_to_n09.find_entry_ci(arc, nm) is None:
                    raise AssertionError(
                        f"{arc_name}: expected added entry {nm!r} missing")
        sw_arc.close()
        veh_arc.close()
    finally:
        boot.close()

    fe = bgfa.BGFAArchive(bgfa.SliceSource(
        os.path.join(out_dir, "qkl_fe2ig.ast")))
    try:
        found["qkl_fe2ig.ast"] = fe.count
        pe = car_to_n09.find_entry_ci(fe, "paint.ast")
        if pe is None:
            raise AssertionError("paint.ast missing in output qkl_fe2ig.ast")
        paint_arc = car_to_n09.open_archive_bytes(
            fe.read_entry(pe, verify=True), "paint.ast")
        found["paint.ast"] = paint_arc.count
        sp = paint_arc.find_exact("SPRINT.AST")
        mn = paint_arc.find_exact("MAPNUMBERS.AST")
        if sp is None or mn is None:
            raise AssertionError("SPRINT.AST / MAPNUMBERS.AST missing in paint.ast")
        sp_arc = car_to_n09.open_archive_bytes(
            paint_arc.read_entry(sp, verify=True), "SPRINT.AST")
        mn_arc = car_to_n09.open_archive_bytes(
            paint_arc.read_entry(mn, verify=True), "MAPNUMBERS.AST")
        found["SPRINT.AST"] = sp_arc.count
        found["MAPNUMBERS.AST"] = mn_arc.count
        mfr = "FORD" if experiment == 1 else "MCQUEEN"
        for nm in (fr"SPRINT\{mfr}\95\95-01\PAINT_COL.XPR",
                   fr"SPRINT\{mfr}\95\95-01\TEAMOBJECTS.XPR",
                   fr"SPRINT\{mfr}\95\95_NUMBERSMALL.XPR"):
            if car_to_n09.find_entry_ci(sp_arc, nm) is None:
                raise AssertionError(
                    f"SPRINT.AST: expected added entry {nm!r} missing")
        if car_to_n09.find_entry_ci(mn_arc, "95_COT_MAPNUMBER.XPR") is None:
            raise AssertionError(
                "MAPNUMBERS.AST: 95_COT_MAPNUMBER.XPR missing")
        if experiment == 2:
            if car_to_n09.find_entry_ci(
                    fe, r"sprint\mcqueen\mcqueen_exterior.rsf") is None:
                raise AssertionError(
                    "qkl_fe2ig.ast: sprint\\mcqueen\\mcqueen_exterior.rsf "
                    "missing")
        mn_arc.close()
        sp_arc.close()
        paint_arc.close()
    finally:
        fe.close()

    if found != expected:
        diff = {k: (found.get(k), expected.get(k))
                for k in set(found) | set(expected)
                if found.get(k) != expected.get(k)}
        raise AssertionError(
            f"experiment {experiment} entry count mismatch: {diff}")
    return found


# ---------------------------------------------------------------------------
# Experiment build
# ---------------------------------------------------------------------------
def _read_rsf(path: str) -> bytes:
    if not os.path.isfile(path):
        raise FileNotFoundError(f"--rsf file not found: {path}")
    with open(path, "rb") as fh:
        data = fh.read()
    if len(data) < 16 or data[:4] != b"RSF\0":
        raise ValueError(f"--rsf is not an RSF file (bad magic): {path}")
    return data


def build_experiment(experiment: int,
                     extracted_dir: str,
                     zip_path: str,
                     car_selector: str,
                     out_dir: str,
                     work_dir: Optional[str] = None,
                     rsf_path: Optional[str] = None) -> dict:
    if experiment not in (1, 2):
        raise ValueError(f"experiment must be 1 or 2, got {experiment!r}")
    t_start = time.time()
    source_dir = os.path.abspath(extracted_dir)
    out_dir = os.path.abspath(out_dir)
    work_dir = os.path.abspath(work_dir or (out_dir + "_work"))
    if not os.path.isdir(source_dir):
        raise FileNotFoundError(f"extracted dir not found: {source_dir}")
    if os.path.normcase(out_dir) == os.path.normcase(source_dir):
        raise ValueError("--out-dir must not be the same as --extracted-dir")
    os.makedirs(work_dir, exist_ok=True)
    repack_dir = os.path.join(work_dir, "repack")
    os.makedirs(repack_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)

    mfr = "FORD" if experiment == 1 else "MCQUEEN"
    classes = ("NASCAR, Sprint, Ford, TVFavorite"
               if experiment == 1 else
               "NASCAR, Sprint, McQueen, TVFavorite")
    report: dict = {
        "experiment": experiment,
        "manufacturer": mfr,
        "source_dir": source_dir,
        "out_dir": out_dir,
        "work_dir": work_dir,
        "steps": {},
    }

    # 1. Read vanilla root and nested archives (source is read-only).
    print(f"[1/8] reading vanilla source archives from {source_dir} ...")
    boot_arc = load_root_archive(source_dir, "qkl_boot.ast")
    fe_arc = load_root_archive(source_dir, "qkl_fe2ig.ast")
    try:
        veh_entry = car_to_n09.find_entry_ci(boot_arc, "vehicles.ast")
        sw_entry = car_to_n09.find_entry_ci(boot_arc, "swappables.ast")
        paint_entry = car_to_n09.find_entry_ci(fe_arc, "paint.ast")
        if veh_entry is None or sw_entry is None:
            raise KeyError("vehicles.ast / swappables.ast not found in qkl_boot.ast")
        if paint_entry is None:
            raise KeyError("paint.ast not found in qkl_fe2ig.ast")
        veh_data = boot_arc.read_entry(veh_entry, verify=True)
        sw_data = boot_arc.read_entry(sw_entry, verify=True)
        paint_data = fe_arc.read_entry(paint_entry, verify=True)
        paint_arc = car_to_n09.open_archive_bytes(paint_data, "paint.ast")
        sprint_entry = paint_arc.find_exact("SPRINT.AST")
        mapnum_entry = paint_arc.find_exact("MAPNUMBERS.AST")
        if sprint_entry is None or mapnum_entry is None:
            raise KeyError("SPRINT.AST / MAPNUMBERS.AST not found in paint.ast")
        sprint_data = paint_arc.read_entry(sprint_entry, verify=True)
        mapnum_data = paint_arc.read_entry(mapnum_entry, verify=True)

        veh_arc = car_to_n09.open_archive_bytes(veh_data, "vehicles.ast")
        sw_arc = car_to_n09.open_archive_bytes(sw_data, "swappables.ast")
        sprint_arc = car_to_n09.open_archive_bytes(sprint_data, "SPRINT.AST")
        mapnum_arc = car_to_n09.open_archive_bytes(mapnum_data, "MAPNUMBERS.AST")
        report["steps"]["source_counts"] = {
            "qkl_boot.ast": boot_arc.count,
            "qkl_fe2ig.ast": fe_arc.count,
            "vehicles.ast": veh_arc.count,
            "swappables.ast": sw_arc.count,
            "paint.ast": paint_arc.count,
            "SPRINT.AST": sprint_arc.count,
            "MAPNUMBERS.AST": mapnum_arc.count,
        }
        print(f"    counts: {report['steps']['source_counts']}")

        # 2. Build McQueen assets from FORD/99 templates.
        print("[2/8] resolving FORD/99 templates + generating McQueen #95 assets ...")
        templates = car_to_n09.resolve_slot_templates(
            veh_data, sw_data, sprint_data, mapnum_data, "FORD/99")
        assets = generate_mcqueen_assets(
            zip_path, car_selector, templates, sw_arc, classes)
        report["steps"]["assets"] = {
            "veh_bytes": len(assets["veh"]),
            "alt_bytes": len(assets["alt"]),
            "paint_col_bytes": len(assets["paint_col"]),
            "teamobjects_bytes": len(assets["teamobjects"]),
            "driverphoto_bytes": len(assets["driverphoto"]),
            "numberbig_bytes": len(assets["numberbig"]),
            "numbersmall_bytes": len(assets["numbersmall"]),
            "mapnumber_bytes": len(assets["mapnumber"]),
            "logo_big_bytes": len(assets["logo_big"]),
            "logo_small_bytes": len(assets["logo_small"]),
            "templates": {
                "veh": templates.veh_name,
                "alt": assets["alt_template_name"],
                "paint_col": assets["paint_template_name"],
                "teamobjects": assets["team_template_name"],
                "driverphoto": templates.driverphoto_name,
                "numberbig": templates.numberbig_name,
                "numbersmall": templates.numbersmall_name,
                "mapnumber": templates.mapnumber_name,
            },
        }
        print(f"    generated {sum(len(assets[k]) for k in ('veh','alt','paint_col','teamobjects','driverphoto','numberbig','numbersmall','mapnumber')):,} "
              f"driver bytes")

        prefix = f"SPRINT\\{mfr}\\95"
        veh_additions = [
            Addition(f"{prefix}\\95.VEH", assets["veh"],
                     r"SPRINT\FORD\99\99.VEH"),
            Addition(f"{prefix}\\95-01\\01.ALT", assets["alt"],
                     r"SPRINT\FORD\99\99-01\01.ALT"),
        ]
        sw_additions = [
            Addition(f"{prefix}\\95_DRIVERPHOTO.DDS", assets["driverphoto"],
                     r"SPRINT\FORD\99\99_DRIVERPHOTO.DDS"),
            Addition(f"{prefix}\\95_NUMBERBIG.XPR", assets["numberbig"],
                     r"SPRINT\FORD\99\99_NUMBERBIG.XPR"),
        ]
        if experiment == 2:
            sw_additions += [
                Addition(r"SPRINT\MCQUEEN\MCQUEEN_LOGOBIG.XPR",
                         assets["logo_big"],
                         r"SPRINT\FORD\FORD_LOGOBIG.XPR"),
                Addition(r"SPRINT\MCQUEEN\MCQUEEN_LOGOSMALL.DDS",
                         assets["logo_small"],
                         r"SPRINT\FORD\FORD_LOGOSMALL.DDS"),
            ]
        sprint_additions = [
            Addition(f"{prefix}\\95-01\\PAINT_COL.XPR", assets["paint_col"],
                     r"SPRINT\FORD\99\99-01\PAINT_COL.XPR"),
            Addition(f"{prefix}\\95-01\\TEAMOBJECTS.XPR", assets["teamobjects"],
                     r"SPRINT\FORD\99\99-01\TEAMOBJECTS.XPR"),
            Addition(f"{prefix}\\95_NUMBERSMALL.XPR", assets["numbersmall"],
                     r"SPRINT\FORD\99\99_NUMBERSMALL.XPR"),
        ]
        map_additions = [
            Addition("95_COT_MAPNUMBER.XPR", assets["mapnumber"],
                     r"99_COT_MAPNUMBER.XPR"),
        ]

        # 3. Repack + verify small nested archives (full payload check).
        print("[3/8] repacking + verifying small nested BGFA archives ...")
        small_reports = {}
        small_outputs: Dict[str, bytes] = {}
        for name, arc, adds in (
                ("vehicles.ast", veh_arc, veh_additions),
                ("swappables.ast", sw_arc, sw_additions),
                ("SPRINT.AST", sprint_arc, sprint_additions),
                ("MAPNUMBERS.AST", mapnum_arc, map_additions)):
            out_path = os.path.join(repack_dir, name)
            rep = repack_archive_with_additions(
                arc, {}, adds, out_path, label=name)
            ver = verify_added_archive(
                arc, out_path, adds, {}, label=name, full=True)
            rep.update(ver)
            rep["added_names"] = [a.name for a in adds]
            small_reports[name] = rep
            with open(out_path, "rb") as fh:
                small_outputs[name] = fh.read()
            print(f"    verified {name}: {ver['entries']} entries "
                  f"(+{len(adds)}), added={ver['added_checked']}, "
                  f"full_untouched={ver['untouched_checked_full']}, "
                  f"hash_sorted={ver['hash_sort_preserved']}")
        report["steps"]["small_repacks"] = small_reports

        # 4. Repack + verify paint.ast (stored nested archives).
        print("[4/8] repacking + verifying paint.ast ...")
        paint_repls = {
            sprint_entry.index: small_outputs["SPRINT.AST"],
            mapnum_entry.index: small_outputs["MAPNUMBERS.AST"],
        }
        paint_out_path = os.path.join(repack_dir, "paint.ast")
        paint_rep = repack_archive_with_additions(
            paint_arc, paint_repls, [], paint_out_path, label="paint.ast")
        paint_ver = verify_added_archive(
            paint_arc, paint_out_path, [], paint_repls,
            label="paint.ast", full=True)
        paint_rep.update(paint_ver)
        report["steps"]["paint_repack"] = paint_rep
        with open(paint_out_path, "rb") as fh:
            paint_new_data = fh.read()
        print(f"    verified paint.ast: {paint_ver['entries']} entries, "
              f"replaced={paint_ver['replaced_checked']}, "
              f"full_untouched={paint_ver['untouched_checked_full']}")

        # 5. Repack + verify qkl_boot.ast.
        print("[5/8] repacking + verifying qkl_boot.ast ...")
        boot_repls = {
            veh_entry.index: small_outputs["vehicles.ast"],
            sw_entry.index: small_outputs["swappables.ast"],
        }
        boot_out_path = os.path.join(repack_dir, "qkl_boot.ast")
        boot_rep = repack_archive_with_additions(
            boot_arc, boot_repls, [], boot_out_path, label="qkl_boot.ast")
        boot_ver = verify_added_archive(
            boot_arc, boot_out_path, [], boot_repls,
            label="qkl_boot.ast", full=False, sample_untouched=8)
        boot_rep.update(boot_ver)
        report["steps"]["qkl_boot_repack"] = boot_rep
        print(f"    verified qkl_boot.ast: {boot_ver['entries']} entries, "
              f"replaced={boot_ver['replaced_checked']}, "
              f"raw_sample={boot_ver['raw_entries_checked']}, "
              f"dec_sample={boot_ver['decompressed_sample_checked']}")

        # 6. Prepare qkl_fe2ig.ast replacements/additions (paint.ast + RSF).
        print("[6/8] preparing qkl_fe2ig.ast changes ...")
        fe_repls = {paint_entry.index: paint_new_data}
        fe_additions: List[Addition] = []
        raw_check_names = list(VANILLA_EXTERIOR_RSFS)
        rsf_info: dict = {
            "provided": bool(rsf_path),
            "experiment": experiment,
            "injected": False,
        }
        if experiment == 1:
            if rsf_path:
                rsf_bytes = _read_rsf(rsf_path)
                rsf_entry = car_to_n09.find_entry_ci(
                    fe_arc, r"sprint\ford\ford_exterior.rsf")
                if rsf_entry is None:
                    raise KeyError(
                        r"sprint\ford\ford_exterior.rsf not found in qkl_fe2ig.ast")
                fe_repls[rsf_entry.index] = rsf_bytes
                raw_check_names.remove(r"sprint\ford\ford_exterior.rsf")
                rsf_info.update({
                    "injected": True,
                    "mode": "replace",
                    "path": os.path.abspath(rsf_path),
                    "size": len(rsf_bytes),
                    "sha256": hashlib.sha256(rsf_bytes).hexdigest().upper(),
                    "entry_name": rsf_entry.name,
                })
                print(f"    injecting (replace) {rsf_entry.name} "
                      f"({len(rsf_bytes):,} bytes)")
            else:
                rsf_info["mode"] = "none"
                print("    no --rsf supplied: keeping vanilla "
                      r"sprint\ford\ford_exterior.rsf")
        else:
            # Experiment 2: always ADD sprint\mcqueen\mcqueen_exterior.rsf,
            # never touch the four vanilla exterior RSFs.
            ford_entry = car_to_n09.find_entry_ci(
                fe_arc, r"sprint\ford\ford_exterior.rsf")
            if ford_entry is None:
                raise KeyError(
                    r"sprint\ford\ford_exterior.rsf not found in qkl_fe2ig.ast")
            if rsf_path:
                rsf_bytes = _read_rsf(rsf_path)
                rsf_source = "cli"
            else:
                rsf_bytes = fe_arc.read_entry(ford_entry, verify=True)
                rsf_source = "vanilla_ford_fallback"
                print("    WARNING: no --rsf supplied for experiment 2; using "
                      "vanilla Ford RSF bytes as mcqueen_exterior.rsf")
            new_rsf_name = r"sprint\mcqueen\mcqueen_exterior.rsf"
            fe_additions.append(Addition(
                new_rsf_name, rsf_bytes, r"sprint\ford\ford_exterior.rsf"))
            rsf_info.update({
                "injected": True,
                "mode": "add",
                "path": os.path.abspath(rsf_path) if rsf_path else None,
                "source": rsf_source,
                "size": len(rsf_bytes),
                "sha256": hashlib.sha256(rsf_bytes).hexdigest().upper(),
                "entry_name": new_rsf_name,
                "template_entry": ford_entry.name,
            })
            print(f"    adding new entry {new_rsf_name} "
                  f"({len(rsf_bytes):,} bytes, source={rsf_source})")
        report["steps"]["rsf"] = rsf_info

        # 7. Repack + verify qkl_fe2ig.ast (streams 2.3 GB).
        print("[7/8] repacking + verifying qkl_fe2ig.ast ...")
        fe_tmp = os.path.join(out_dir, "qkl_fe2ig.ast.tmp")
        fe_rep = repack_archive_with_additions(
            fe_arc, fe_repls, fe_additions, fe_tmp, label="qkl_fe2ig.ast")
        fe_ver = verify_added_archive(
            fe_arc, fe_tmp, fe_additions, fe_repls, label="qkl_fe2ig.ast",
            full=False, sample_untouched=8,
            raw_check_names=raw_check_names)
        fe_rep.update(fe_ver)
        fe_final = os.path.join(out_dir, "qkl_fe2ig.ast")
        os.replace(fe_tmp, fe_final)
        fe_rep["path"] = fe_final
        report["steps"]["qkl_fe2ig_repack"] = fe_rep
        print(f"    verified qkl_fe2ig.ast: {fe_ver['entries']} entries "
              f"(+{len(fe_additions)}), replaced={fe_ver['replaced_checked']}, "
              f"added={fe_ver['added_checked']}, "
              f"raw_sample={fe_ver['raw_entries_checked']}, "
              f"dec_sample={fe_ver['decompressed_sample_checked']}")

        # 8. Place qkl_boot.ast + link/copy untouched root files.
        print("[8/8] writing output folder + linking/copying untouched root files ...")
        boot_dst = os.path.join(out_dir, "qkl_boot.ast")
        boot_tmp = boot_dst + ".tmp"
        if os.path.exists(boot_tmp):
            os.unlink(boot_tmp)
        shutil.copy2(boot_out_path, boot_tmp)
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

        out_xex = os.path.join(out_dir, "default.xex")
        if _sha256_file(out_xex) != iso_extract.XEX_SHA256:
            raise RuntimeError("output default.xex SHA-256 mismatch")

        # Final re-open of the real output files + exact entry-count check.
        print("    verifying final output archive counts + added entries ...")
        final_counts = verify_experiment_output(experiment, out_dir)
        report["steps"]["final_counts"] = final_counts
        print(f"    final counts: {final_counts}")

        report["out_dir"] = out_dir
        report["work_dir"] = work_dir
        report["seconds"] = round(time.time() - t_start, 2)
        report_path = os.path.join(work_dir, "build_report.json")
        with open(report_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
        print(f"BUILD OK (experiment {experiment}, {mfr}) in "
              f"{report['seconds']}s -> {out_dir}")
        print(f"report: {report_path}")
        return report
    finally:
        try:
            boot_arc.close()
        finally:
            fe_arc.close()


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Add Lightning McQueen #95 as a new 62nd NASCAR 09 driver "
                    "(experiment 1: FORD, experiment 2: new MCQUEEN manufacturer)")
    ap.add_argument("--experiment", type=int, choices=[1, 2], required=True,
                    help="1 = add 62nd driver on FORD; 2 = add 5th manufacturer MCQUEEN")
    ap.add_argument("--extracted-dir", default=DEFAULT_EXTRACTED_DIR,
                    help="read-only extracted vanilla game folder")
    ap.add_argument("--zip", default=car_to_n09.DEFAULT_ZIP,
                    help="PCRS2006.zip or cars directory")
    ap.add_argument("--car", default=car_to_n09.DEFAULT_CAR,
                    help="NR2003 car selector (default mcq.cup.car)")
    ap.add_argument("--rsf", default=None,
                    help="converted McQueen exterior RSF (exp1: replaces "
                         "ford_exterior.rsf; exp2: adds mcqueen_exterior.rsf)")
    ap.add_argument("--out-dir", required=True,
                    help="output modded game folder")
    ap.add_argument("--work-dir", default=None,
                    help="intermediate/test outputs (default <out-dir>_work)")
    args = ap.parse_args(argv)
    try:
        build_experiment(
            experiment=args.experiment,
            extracted_dir=args.extracted_dir,
            zip_path=args.zip,
            car_selector=args.car,
            out_dir=args.out_dir,
            work_dir=args.work_dir,
            rsf_path=args.rsf)
        return 0
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
