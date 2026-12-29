#!/usr/bin/env python3
"""End-to-end Piston Cup 2006 (Lightning McQueen #95) PoC builder for NASCAR 09.

Pipeline:
  1. Extract/verify the 7 root files from the read-only Xbox 360 ISO
     (or use an existing ``--extracted-dir``).
  2. Parse ``qkl_boot.ast -> vehicles.ast / swappables.ast`` and
     ``qkl_fe2ig.ast -> paint.ast -> SPRINT.AST / MAPNUMBERS.AST``.
  3. Convert ``mcq.cup.car`` from PCRS2006.zip into replacement assets for
     the selected Sprint slot (default ``FORD/99``) - all mip levels rebuilt.
  4. Repack the small nested BGFA1.05 archives first and verify every entry
     (``vehicles.ast``, ``swappables.ast``, ``SPRINT.AST``,
     ``MAPNUMBERS.AST``), then ``paint.ast``, then ``qkl_boot.ast``.
  5. Only after those pass, stream-repack the 2.3 GB ``qkl_fe2ig.ast``
     (replacing ``paint.ast`` and, when ``--rsf`` is supplied,
     ``sprint\\ford\\ford_exterior.rsf``) and verify it.
  6. Link (hardlink on same volume, copy fallback) untouched root files
     (``default.xex``, ``storages.ast``, ``qkl_interface.ast``,
     ``qkl_misc.ast``, ``qkl_stream.ast``) into ``--out-dir``.

The ISO and the source extracted files are NEVER modified.  Test/intermediate
output defaults to ``work/poc_mcqueen/``.

Usage:
    python tools/convert/build_poc_mcqueen.py \
        --iso "D:\\Games\\NASCAR09-NOBK-Online\\Game\\NASCAR 09 (Europe).iso" \
        --zip "C:\\...\\PCRS2006.zip" \
        --out-dir work/poc_mcqueen/build \
        --slot FORD/99 \
        [--rsf path\\to\\ford_exterior.rsf] \
        [--extracted-dir work/poc_mcqueen/iso]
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
from typing import Dict, List, Optional, Tuple

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from tools.convert import car_to_n09, iso_extract, xpr_mip  # noqa: E402
from tools.nascar09 import bgfa  # noqa: E402

COPY_CHUNK = 8 * 1024 * 1024


class FieldWidthError(OverflowError):
    pass


# ---------------------------------------------------------------------------
# BGFA streaming repacker (memory-efficient, preserves untouched payloads)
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
    if c.delta_width:
        limits["max_delta"] = (1 << (8 * c.delta_width)) - 1
    else:
        limits["max_delta"] = None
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


def fnv1a64(name: str) -> int:
    """EA Tiburon BGFA1.05 TOC name hash: FNV-1a-64(name.upper())."""
    h = 0xCBF29CE484222325
    for b in name.upper().encode("latin-1"):
        h ^= b
        h = (h * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return h


def repack_archive_to_file(src: bgfa.BGFAArchive, replacements: Dict[int, bytes],
                           out_path: str, compress_level: int = 9,
                           label: str = "", progress: bool = True,
                           renames: Optional[Dict[int, str]] = None) -> dict:
    """Rebuild a BGFA1.05 archive replacing selected entry payloads (with
    optional entry renames + FNV-1a-64 hash recompute + hash-sorted TOC).

    Unlike ``bgfa.repack_archive`` this streams untouched payloads straight
    from the source and only re-deflates replaced compressed entries, so
    multi-GB archives do not have to be loaded/decompressed into memory.

    All directory field-width limits (off_w / zsize_w / delta_w) are checked
    BEFORE any output is written.
    """
    c = src.cfg
    align = 1 << c.align_shift
    renames = renames or {}
    t0 = time.time()
    if progress:
        print(f"  repack {label or out_path}: {src.count} entries, "
              f"off_w={c.off_width} zsize_w={c.zsize_width} "
              f"delta_w={c.delta_width} align={align} ...")

    # Validate replacement / rename indices early.
    for idx in replacements:
        if idx < 0 or idx >= src.count:
            raise IndexError(f"replacement index {idx} out of range for {label}")
    for idx in renames:
        if idx < 0 or idx >= src.count:
            raise IndexError(f"rename index {idx} out of range for {label}")

    src_hashes = [struct.unpack("<Q", e.hash8)[0] for e in src.entries]
    was_hash_sorted = (src_hashes == sorted(src_hashes))

    dir_end = src.dir_start + src.count * src.stride
    cursor = (dir_end + align - 1) & ~(align - 1)

    work_items = []
    for e in src.entries:
        if e.index in renames:
            new_name = renames[e.index]
            enc = new_name.encode("latin-1")
            name_width = len(e.name_raw)
            if len(enc) >= name_width:
                raise ValueError(f"{label}: renamed entry {new_name!r} exceeds name_width={name_width}")
            name_raw = enc + b"\x00" * (name_width - len(enc))
            hash8 = struct.pack("<Q", fnv1a64(new_name))
        else:
            new_name = e.name
            name_raw = e.name_raw
            hash8 = e.hash8
        work_items.append((struct.unpack("<Q", hash8)[0], e, new_name, name_raw, hash8))
    if was_hash_sorted and renames:
        work_items.sort(key=lambda item: item[0])

    planned: List[dict] = []
    for _, e, new_name, name_raw, hash8 in work_items:
        if e.index in replacements:
            data = replacements[e.index]
            if e.compressed:
                comp = zlib.compress(data, compress_level)
                if len(comp) >= len(data):
                    comp = zlib.compress(data, 1)
                if len(comp) >= len(data):
                    raise ValueError(
                        f"replaced compressed entry {new_name!r} does not compress "
                        f"({len(data)} -> {len(comp)})")
                raw_inline = comp
                zsize = len(comp)
                delta = len(data) - zsize
            else:
                raw_inline = data
                zsize = len(data)
                delta = 0
            raw_from_src = False
        else:
            raw_inline = None
            raw_from_src = True
            zsize = e.zsize
            delta = e.delta
        # Field width checks (offsets computed below).
        _pack_checked(zsize, c.zsize_width, f"zsize({new_name})")
        if c.delta_width:
            _pack_checked(delta, c.delta_width, f"delta({new_name})")
        elif delta != 0:
            raise FieldWidthError(
                f"entry {new_name!r} has delta={delta} but delta_width=0")
        if cursor % align:
            raise AssertionError("alignment error")
        off_raw = cursor >> c.align_shift
        _pack_checked(off_raw, c.off_width,
                      f"offset({new_name}) [offset=0x{cursor:x} max=0x{_format_width_limits(c)['max_offset']:x}]")
        planned.append({
            "entry": e, "new_name": new_name, "name_raw": name_raw, "hash8": hash8,
            "offset": cursor, "off_raw": off_raw,
            "zsize": zsize, "delta": delta, "inline": raw_inline,
            "from_src": raw_from_src,
        })
        cursor += zsize
        cursor = (cursor + align - 1) & ~(align - 1)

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

    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    tmp_path = out_path + ".tmp"
    # Directory blob built in memory (small: count <= ~4500, stride <= 121).
    dir_blob = bytearray()
    for p in planned:
        e = p["entry"]
        dir_blob.append(e.flag)
        if c.has_type_byte:
            dir_blob.append(e.type_index if e.type_index is not None else 0)
        dir_blob += p["hash8"]
        dir_blob += p["off_raw"].to_bytes(c.off_width, "little")
        dir_blob += p["zsize"].to_bytes(c.zsize_width, "little")
        if c.delta_width:
            dir_blob += p["delta"].to_bytes(c.delta_width, "little")
        dir_blob += p["name_raw"]
    if len(dir_blob) != src.count * src.stride:
        raise AssertionError("directory size changed")

    with open(tmp_path, "wb") as out:
        out.write(src.header_raw)
        out.write(src.prelude)
        out.write(dir_blob)
        # zero pad to first payload
        pad = planned[0]["offset"] - out.tell() if planned else 0
        if pad > 0:
            out.write(b"\0" * pad)
        src_read = src.src.read_at
        for idx, p in enumerate(planned):
            # pad to this payload's aligned offset
            gap = p["offset"] - out.tell()
            if gap < 0:
                raise AssertionError(f"overlapping payload at entry {p['entry'].name}")
            if gap:
                out.write(b"\0" * gap)
            if p["inline"] is not None:
                out.write(p["inline"])
            else:
                # stream-copy untouched stored bytes from source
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
        print(f"    -> {out_path} ({final_size:,} bytes, {len(replacements)} replaced) "
              f"in {dt:.1f}s")
    return {
        "path": out_path,
        "size": final_size,
        "entries": src.count,
        "replacements": len(replacements),
        "limits": limits,
        "max_offset_used": used_max_offset,
        "max_zsize_used": used_max_zsize,
        "max_delta_used": used_max_delta,
        "seconds": round(dt, 2),
    }


def replace_by_names(archive: bgfa.BGFAArchive, mapping: Dict[str, bytes],
                     label: str) -> Dict[int, bytes]:
    out: Dict[int, bytes] = {}
    for name, data in mapping.items():
        e = car_to_n09.find_entry_ci(archive, name)
        if e is None:
            raise KeyError(f"{label}: replacement entry {name!r} not found")
        out[e.index] = data
    return out


def rename_by_names(archive: bgfa.BGFAArchive, mapping: Dict[str, str],
                    label: str) -> Dict[int, str]:
    out: Dict[int, str] = {}
    for old_name, new_name in mapping.items():
        e = car_to_n09.find_entry_ci(archive, old_name)
        if e is None:
            raise KeyError(f"{label}: rename entry {old_name!r} not found")
        out[e.index] = new_name
    return out


def verify_repacked_archive(src: bgfa.BGFAArchive, out_path: str,
                            replacements: Dict[int, bytes],
                            label: str = "", full: bool = False,
                            sample_untouched: int = 8,
                            renames: Optional[Dict[int, str]] = None) -> dict:
    """Re-open a repacked archive and verify directory, offsets and payloads.

    ``full=True`` decompresses/compares EVERY entry (used for small nested
    archives). For large archives it verifies the directory byte-for-byte
    (except replaced sizes/deltas/offsets), replacement payloads, alignment,
    bounds, and raw-equality of a sample of untouched entries including the
    largest ones.
    """
    renames = renames or {}
    out_arc = bgfa.BGFAArchive(bgfa.SliceSource(out_path))
    try:
        if out_arc.count != src.count:
            raise AssertionError(f"{label}: entry count changed")
        if out_arc.cfg.raw != src.cfg.raw:
            raise AssertionError(f"{label}: config changed")
        if out_arc.type_ids != src.type_ids:
            raise AssertionError(f"{label}: type id table changed")
        align = 1 << src.cfg.align_shift
        checked_entries = 0

        src_hashes = [struct.unpack("<Q", e.hash8)[0] for e in src.entries]
        out_hashes = [struct.unpack("<Q", e.hash8)[0] for e in out_arc.entries]
        if src_hashes == sorted(src_hashes) and out_hashes != sorted(out_hashes):
            raise AssertionError(f"{label}: output TOC is no longer hash-sorted")

        out_by_name = {e.name.upper(): e for e in out_arc.entries}
        for e_src in src.entries:
            exp_name = renames.get(e_src.index, e_src.name)
            e_out = out_by_name.get(exp_name.upper())
            if e_out is None:
                raise AssertionError(f"{label}: expected entry {exp_name!r} missing in output")
            exp_hash = struct.pack("<Q", fnv1a64(exp_name)) if e_src.index in renames else e_src.hash8
            if (e_src.flag != e_out.flag or
                    e_src.type_index != e_out.type_index or
                    exp_hash != e_out.hash8):
                raise AssertionError(
                    f"{label}: directory mismatch at entry {exp_name!r}")
            if e_out.offset % align:
                raise AssertionError(f"{label}: entry {e_out.name!r} offset not aligned")
            if e_out.offset + e_out.zsize > out_arc.size:
                raise AssertionError(f"{label}: entry {e_out.name!r} payload outside file")
            if e_src.index in replacements:
                expected = replacements[e_src.index]
                data = out_arc.read_entry(e_out, verify=True)
                if data != expected:
                    raise AssertionError(
                        f"{label}: replaced entry {e_out.name!r} payload mismatch")
                checked_entries += 1
            else:
                if e_out.zsize != e_src.zsize or e_out.delta != e_src.delta:
                    raise AssertionError(
                        f"{label}: untouched entry {e_out.name!r} size/delta changed")
                if full:
                    if out_arc.read_entry(e_out, verify=True) != src.read_entry(e_src, verify=True):
                        raise AssertionError(
                            f"{label}: untouched entry {e_out.name!r} payload changed")
                    checked_entries += 1

        # For large archives verify raw copy equality for first/last/largest entries.
        raw_checked = 0
        if not full:
            untouched = [e for e in src.entries if e.index not in replacements and e.zsize > 0]
            pick: List[bgfa.Entry] = []
            pick += untouched[:2]
            pick += untouched[-2:]
            pick += sorted(untouched, key=lambda e: e.zsize, reverse=True)[:sample_untouched]
            seen = set()
            for e_src in pick:
                if e_src.index in seen:
                    continue
                seen.add(e_src.index)
                e_out = out_by_name[renames.get(e_src.index, e_src.name).upper()]
                # compare raw stored bytes in chunks (no decompression)
                pos = 0
                n_total = e_src.zsize
                while pos < n_total:
                    n = min(COPY_CHUNK, n_total - pos)
                    a = src.src.read_at(e_src.offset + pos, n)
                    b = out_arc.src.read_at(e_out.offset + pos, n)
                    if a != b:
                        raise AssertionError(
                            f"{label}: untouched raw payload changed for {e_src.name!r}")
                    pos += n
                raw_checked += 1
        return {
            "ok": True,
            "full_payload_check": full,
            "replaced_checked": sum(1 for i in replacements),
            "renamed_checked": len(renames),
            "entries_checked_full": checked_entries,
            "raw_entries_checked": raw_checked,
        }
    finally:
        out_arc.close()


# ---------------------------------------------------------------------------
# File link/copy helpers
# ---------------------------------------------------------------------------
def link_or_copy(src: str, dst: str) -> str:
    """Hardlink src -> dst if possible, else copy. Atomic replace on dst."""
    src_abs = os.path.abspath(src)
    dst_abs = os.path.abspath(dst)
    if src_abs == dst_abs:
        raise ValueError(f"refusing to link/copy a file onto itself: {src_abs}")
    os.makedirs(os.path.dirname(dst_abs) or ".", exist_ok=True)
    tmp = dst_abs + ".tmp"
    if os.path.exists(tmp):
        os.unlink(tmp)
    method = "hardlink"
    try:
        os.link(src_abs, tmp)
    except OSError:
        method = "copy"
        shutil.copy2(src_abs, tmp)
    os.replace(tmp, dst_abs)
    return method


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            c = fh.read(COPY_CHUNK)
            if not c:
                break
            h.update(c)
    return h.hexdigest().upper()


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------
def load_root_archive(source_dir: str, name: str) -> bgfa.BGFAArchive:
    fname = car_to_n09._find_case_insensitive_file(source_dir, name)
    return bgfa.BGFAArchive(bgfa.SliceSource(fname))


def build_poc(iso: Optional[str], extracted_dir: Optional[str], zip_path: str,
              car_selector: str, slot: str, out_dir: str,
              work_dir: str, rsf_path: Optional[str] = None,
              force_extract: bool = False) -> dict:
    t_start = time.time()
    report: dict = {"slot": slot, "car": car_selector, "steps": {}}
    if not extracted_dir and not iso:
        iso = iso_extract.DEFAULT_ISO
    work_dir = os.path.abspath(work_dir)
    out_dir = os.path.abspath(out_dir)
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)

    # 1. Ensure source files.
    if extracted_dir:
        source_dir = os.path.abspath(extracted_dir)
        print(f"[1/8] using extracted game files: {source_dir}")
        # Verify default.xex if present.
        xex = car_to_n09._find_case_insensitive_file(source_dir, "default.xex")
        digest = _sha256_file(xex)
        if digest != iso_extract.XEX_SHA256:
            raise iso_extract.XdvdfsError(
                f"default.xex SHA-256 mismatch in {source_dir}: {digest}")
        report["steps"]["extract"] = {"source": "extracted-dir", "xex_sha256": digest}
    else:
        source_dir = os.path.join(work_dir, "iso")
        print(f"[1/8] extracting required files from ISO into {source_dir} ...")
        res = iso_extract.extract_iso(iso, source_dir, force=force_extract)
        report["steps"]["extract"] = {
            k: {"size": v["size"], "skipped": v["skipped"],
                "sha256": v.get("sha256")} for k, v in res.items()
        }
    if os.path.normcase(os.path.abspath(out_dir)) == os.path.normcase(source_dir):
        raise ValueError("--out-dir must not be the same as the source/extracted directory")

    small_dir = os.path.join(work_dir, "repack")
    assets_dir = os.path.join(work_dir, "car_assets")
    os.makedirs(small_dir, exist_ok=True)

    # 2. Read root archives & nested archives.
    print("[2/8] reading qkl_boot.ast / qkl_fe2ig.ast and nested archives ...")
    boot_arc = load_root_archive(source_dir, "qkl_boot.ast")
    fe_arc = load_root_archive(source_dir, "qkl_fe2ig.ast")
    try:
        veh_entry = car_to_n09.find_entry_ci(boot_arc, "vehicles.ast")
        sw_entry = car_to_n09.find_entry_ci(boot_arc, "swappables.ast")
        paint_entry = car_to_n09.find_entry_ci(fe_arc, "paint.ast")
        if not veh_entry or not sw_entry:
            raise KeyError("vehicles.ast / swappables.ast not found in qkl_boot.ast")
        if not paint_entry:
            raise KeyError("paint.ast not found in qkl_fe2ig.ast")
        veh_data = boot_arc.read_entry(veh_entry, verify=True)
        sw_data = boot_arc.read_entry(sw_entry, verify=True)
        paint_data = fe_arc.read_entry(paint_entry, verify=True)
        paint_arch = car_to_n09.open_archive_bytes(paint_data, "paint.ast")
        sprint_entry = paint_arch.find_exact("SPRINT.AST")
        mapnum_entry = paint_arch.find_exact("MAPNUMBERS.AST")
        if sprint_entry is None or mapnum_entry is None:
            raise KeyError("SPRINT.AST / MAPNUMBERS.AST not found in paint.ast")
        sprint_data = paint_arch.read_entry(sprint_entry, verify=True)
        mapnum_data = paint_arch.read_entry(mapnum_entry, verify=True)

        # Verify whether qkl_boot.ast carries any ford_exterior.rsf.
        boot_ford = [e.name for e in boot_arc.entries
                     if e.name.lower().endswith("ford_exterior.rsf")]
        boot_chev = [e.name for e in boot_arc.entries
                     if e.name.lower().endswith("chevy_exterior.rsf")]
        report["steps"]["nested_read"] = {
            "vehicles_payload": len(veh_data),
            "swappables_payload": len(sw_data),
            "paint_payload": len(paint_data),
            "sprint_payload": len(sprint_data),
            "mapnumbers_payload": len(mapnum_data),
            "qkl_boot_ford_exterior_entries": boot_ford,
            "qkl_boot_chevy_exterior_entries": boot_chev,
        }
        print(f"  qkl_boot.ast ford_exterior.rsf entries: {boot_ford or 'NONE'} "
              f"(chevy showroom copies: {len(boot_chev)})")
    except Exception:
        boot_arc.close()
        fe_arc.close()
        raise

    # 3. Convert car.
    print(f"[3/8] converting {car_selector} for slot {slot} ...")
    templates = car_to_n09.resolve_slot_templates(
        veh_data, sw_data, sprint_data, mapnum_data, slot)
    car = car_to_n09.load_car(zip_path, car_selector)
    repls = car_to_n09.build_slot_assets(car, templates, verbose=True)
    car_to_n09.write_asset_bundle(repls, assets_dir, templates)
    report["steps"]["car_convert"] = {
        "templates": templates.extra_info,
        "assets": {g: {n: len(d) for n, d in m.items()} for g, m in repls.items() if g != "renames"},
        "renames": repls.get("renames", {}),
    }

    # 4. Repack & verify small nested archives FIRST.
    print("[4/8] repacking + verifying small nested BGFA archives ...")
    ren_groups = repls.get("renames", {})
    small_arcs = {
        "vehicles.ast": (car_to_n09.open_archive_bytes(veh_data, "vehicles.ast"), repls["vehicles"], ren_groups.get("vehicles", {})),
        "swappables.ast": (car_to_n09.open_archive_bytes(sw_data, "swappables.ast"), repls["swappables"], {}),
        "SPRINT.AST": (car_to_n09.open_archive_bytes(sprint_data, "SPRINT.AST"), repls["sprint"], ren_groups.get("sprint", {})),
        "MAPNUMBERS.AST": (car_to_n09.open_archive_bytes(mapnum_data, "MAPNUMBERS.AST"), repls["mapnumbers"], {}),
    }
    small_outputs: Dict[str, bytes] = {}
    small_reports = {}
    for name, (arc, name_map, ren_map) in small_arcs.items():
        idx_map = replace_by_names(arc, name_map, name)
        ren_idx = rename_by_names(arc, ren_map, name) if ren_map else {}
        out_path = os.path.join(small_dir, name)
        rep = repack_archive_to_file(arc, idx_map, out_path, label=name, renames=ren_idx)
        ver = verify_repacked_archive(arc, out_path, idx_map, label=name, full=True, renames=ren_idx)
        rep.update(ver)
        small_reports[name] = rep
        with open(out_path, "rb") as fh:
            small_outputs[name] = fh.read()
        print(f"    verified {name}: {ver}")
    report["steps"]["small_repacks"] = small_reports

    # 5. Repack paint.ast (stored nested SPRINT.AST + MAPNUMBERS.AST).
    print("[5/8] repacking paint.ast ...")
    paint_repl_names = {
        sprint_entry.name: small_outputs["SPRINT.AST"],
        mapnum_entry.name: small_outputs["MAPNUMBERS.AST"],
    }
    paint_idx = replace_by_names(paint_arch, paint_repl_names, "paint.ast")
    paint_out_path = os.path.join(small_dir, "paint.ast")
    paint_rep = repack_archive_to_file(paint_arch, paint_idx, paint_out_path, label="paint.ast")
    paint_ver = verify_repacked_archive(paint_arch, paint_out_path, paint_idx,
                                        label="paint.ast", full=True)
    paint_rep.update(paint_ver)
    report["steps"]["paint_repack"] = paint_rep
    with open(paint_out_path, "rb") as fh:
        paint_new_data = fh.read()
    print(f"    verified paint.ast: {paint_ver}")

    # 6. Repack & verify qkl_boot.ast into work dir, then place in out_dir.
    print("[6/8] repacking + verifying qkl_boot.ast ...")
    boot_idx = replace_by_names(boot_arc, {veh_entry.name: small_outputs["vehicles.ast"],
                                           sw_entry.name: small_outputs["swappables.ast"]},
                                "qkl_boot.ast")
    boot_out_path = os.path.join(small_dir, "qkl_boot.ast")
    boot_rep = repack_archive_to_file(boot_arc, boot_idx, boot_out_path, label="qkl_boot.ast")
    boot_ver = verify_repacked_archive(boot_arc, boot_out_path, boot_idx,
                                       label="qkl_boot.ast", full=False)
    boot_rep.update(boot_ver)
    report["steps"]["qkl_boot_repack"] = boot_rep
    print(f"    verified qkl_boot.ast: {boot_ver}")

    # 7. Repack qkl_fe2ig.ast (only now touch the 2.3 GB archive).
    print("[7/8] repacking qkl_fe2ig.ast ...")
    fe_repl_names = {paint_entry.name: paint_new_data}
    rsf_info = {"provided": bool(rsf_path), "injected": False}
    if rsf_path:
        if not os.path.isfile(rsf_path):
            raise FileNotFoundError(f"--rsf file not found: {rsf_path}")
        with open(rsf_path, "rb") as fh:
            rsf_bytes = fh.read()
        if len(rsf_bytes) < 16 or rsf_bytes[:4] != b"RSF\0":
            raise ValueError(f"--rsf is not an RSF file (bad magic): {rsf_path}")
        rsf_entry = car_to_n09.find_entry_ci(fe_arc, r"sprint\ford\ford_exterior.rsf")
        if rsf_entry is None:
            raise KeyError(r"sprint\ford\ford_exterior.rsf not found in qkl_fe2ig.ast")
        fe_repl_names[rsf_entry.name] = rsf_bytes
        rsf_info.update({
            "injected": True,
            "path": os.path.abspath(rsf_path),
            "size": len(rsf_bytes),
            "sha256": hashlib.sha256(rsf_bytes).hexdigest().upper(),
            "entry_name": rsf_entry.name,
        })
        print(f"    injecting {rsf_entry.name} ({len(rsf_bytes):,} bytes)")
    else:
        print("    no --rsf supplied: keeping vanilla sprint\\ford\\ford_exterior.rsf")
    fe_idx = replace_by_names(fe_arc, fe_repl_names, "qkl_fe2ig.ast")
    fe_out_tmp = os.path.join(out_dir, "qkl_fe2ig.ast.tmp")
    fe_rep = repack_archive_to_file(fe_arc, fe_idx, fe_out_tmp, label="qkl_fe2ig.ast")
    fe_ver = verify_repacked_archive(fe_arc, fe_out_tmp, fe_idx,
                                     label="qkl_fe2ig.ast", full=False)
    fe_rep.update(fe_ver)
    fe_final = os.path.join(out_dir, "qkl_fe2ig.ast")
    os.replace(fe_out_tmp, fe_final)
    fe_rep["path"] = fe_final
    report["steps"]["qkl_fe2ig_repack"] = fe_rep
    report["steps"]["rsf"] = rsf_info
    print(f"    verified qkl_fe2ig.ast: {fe_ver}")

    # Copy/hardlink qkl_boot.ast output into out_dir (verified in work dir).
    boot_dst = os.path.join(out_dir, "qkl_boot.ast")
    boot_tmp = boot_dst + ".tmp"
    if os.path.exists(boot_tmp):
        os.unlink(boot_tmp)
    shutil.copy2(boot_out_path, boot_tmp)
    os.replace(boot_tmp, boot_dst)

    # 8. Link/copy untouched files.
    print("[8/8] linking/copying untouched root files ...")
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
    report["out_dir"] = out_dir
    report["work_dir"] = work_dir
    report["seconds"] = round(time.time() - t_start, 2)

    # Sanity check output xex in out_dir.
    out_xex = os.path.join(out_dir, "default.xex")
    if _sha256_file(out_xex) != iso_extract.XEX_SHA256:
        raise RuntimeError("output default.xex SHA-256 mismatch")

    report_path = os.path.join(work_dir, "build_report.json")
    with open(report_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
    print(f"BUILD OK in {report['seconds']}s -> {out_dir}")
    print(f"report: {report_path}")
    boot_arc.close()
    fe_arc.close()
    return report


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Build Piston Cup 2006 McQueen #95 NASCAR 09 modded game folder")
    ap.add_argument("--iso", default=iso_extract.DEFAULT_ISO,
                    help="path to read-only NASCAR 09 ISO")
    ap.add_argument("--extracted-dir", default=None,
                    help="use existing extracted root files instead of extracting ISO")
    ap.add_argument("--zip", default=car_to_n09.DEFAULT_ZIP,
                    help="PCRS2006.zip or cars directory")
    ap.add_argument("--car", default=car_to_n09.DEFAULT_CAR,
                    help="car file/stem in PCRS2006 (default mcq.cup.car)")
    ap.add_argument("--slot", default=car_to_n09.DEFAULT_SLOT,
                    help="target Sprint slot MFR/CAR (default FORD/99)")
    ap.add_argument("--out-dir", required=True,
                    help="output modded game directory (e.g. work/poc_mcqueen/build)")
    ap.add_argument("--work-dir", default=r"work\poc_mcqueen\build_work",
                    help="intermediate/test outputs directory (default work/poc_mcqueen/build_work)")
    ap.add_argument("--rsf", default=None,
                    help="optional converted ford_exterior.rsf to inject into qkl_fe2ig.ast")
    ap.add_argument("--force-extract", action="store_true",
                    help="re-extract root files from ISO even if sizes match")
    args = ap.parse_args(argv)
    try:
        build_poc(iso=args.iso, extracted_dir=args.extracted_dir, zip_path=args.zip,
                  car_selector=args.car, slot=args.slot, out_dir=args.out_dir,
                  work_dir=args.work_dir, rsf_path=args.rsf,
                  force_extract=args.force_extract)
        return 0
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
