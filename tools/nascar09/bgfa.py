#!/usr/bin/env python3
"""EA Tiburon BGFA1.05 (.ast) archive reader / extractor / prototype repacker.

Format verified against the Xbox 360 release of NASCAR 09 (Europe):
    storages.ast, qkl_interface.ast, qkl_boot.ast, qkl_fe2ig.ast, qkl_misc.ast
and nested .ast payloads found inside qkl_boot.ast / qkl_fe2ig.ast /
qkl_misc.ast.

See docs/nascar09_rsf_xpr_format.md for the full byte-level specification.

Usage:
    python tools/nascar09/bgfa.py info    FILE [--iso-base N] [--offset N] [--size N]
    python tools/nascar09/bgfa.py list    FILE [--grep PATTERN] ...
    python tools/nascar09/bgfa.py extract FILE OUTDIR [--grep PATTERN] ...
    python tools/nascar09/bgfa.py extract-one FILE NAME OUTPATH ...
    python tools/nascar09/bgfa.py repack  SRC_ARCHIVE REPL_DIR OUT_ARCHIVE
    python tools/nascar09/bgfa.py test-roundtrip FILE

FILE may be a standalone .ast/.bin file, or `ISO@0xOFFSET+0xSIZE` to read a
slice directly out of a raw Xbox 360 ISO image.
"""
from __future__ import annotations

import argparse
import os
import struct
import sys
import zlib
from dataclasses import dataclass, field
from typing import BinaryIO, Dict, Iterable, List, Optional, Tuple

MAGIC = b"BGFA1.05"
FLAG_STORED = 0x10
FLAG_ZLIB = 0x11


# --------------------------------------------------------------------------
# Byte sources
# --------------------------------------------------------------------------
class SliceSource:
    """A read-only window over a file (supports multi-GB ISOs on Windows)."""

    def __init__(self, path: str, base: int = 0, size: Optional[int] = None):
        self.path = path
        self.base = base
        self._fh = open(path, "rb")
        if size is None:
            self._fh.seek(0, os.SEEK_END)
            size = self._fh.tell() - base
        self.size = size

    def read_at(self, off: int, n: int) -> bytes:
        if off < 0 or off + n > self.size:
            raise ValueError(f"read out of range: off=0x{off:x} n={n} size=0x{self.size:x}")
        self._fh.seek(self.base + off)
        data = self._fh.read(n)
        if len(data) != n:
            raise IOError(f"short read at 0x{off:x} (wanted {n}, got {len(data)})")
        return data

    def close(self) -> None:
        self._fh.close()


def open_source(spec: str) -> SliceSource:
    """Open either a standalone file or ``ISO@0xOFFSET+0xSIZE``."""
    if "@0x" in spec:
        path, rest = spec.rsplit("@0x", 1)
        if "+0x" in rest:
            off_s, size_s = rest.split("+0x", 1)
            return SliceSource(path, int(off_s, 16), int(size_s, 16))
        return SliceSource(path, int(rest, 16))
    return SliceSource(spec)


# --------------------------------------------------------------------------
# Archive model
# --------------------------------------------------------------------------
@dataclass
class HeaderConfig:
    b0: int
    b1: int
    hash_width: int
    off_width: int
    zsize_width: int
    delta_width: int
    align_shift: int
    b7: int
    n_types: int
    b9: int
    b10: int
    b11: int
    name_size: int
    b13: int
    b14: int
    b15: int
    raw: bytes = b""

    @classmethod
    def parse(cls, raw: bytes) -> "HeaderConfig":
        if len(raw) != 16:
            raise ValueError("config must be 16 bytes")
        u = struct.unpack("<16B", raw)
        return cls(*u, raw=raw)

    @property
    def has_type_byte(self) -> bool:
        return self.b1 != 0

    @property
    def prefix_size(self) -> int:
        return 1 + (1 if self.has_type_byte else 0)

    @property
    def desc_size(self) -> int:
        return self.prefix_size + self.hash_width + self.off_width + self.zsize_width + self.delta_width


@dataclass
class Entry:
    index: int
    name: str
    name_raw: bytes
    flag: int
    type_index: Optional[int]
    hash8: bytes
    offset_raw: int
    offset: int
    zsize: int
    delta: int
    stored_mtime: bytes = b""  # unused, kept for future extension

    @property
    def usize(self) -> int:
        return self.zsize + self.delta

    @property
    def compressed(self) -> bool:
        return bool(self.flag & 1)


class BGFAArchive:
    def __init__(self, src: SliceSource):
        self.src = src
        self.size = src.size
        if self.size < 0x40:
            raise ValueError("file too small to be a BGFA archive")
        self.header_raw = src.read_at(0, 0x40)
        if self.header_raw[:8] != MAGIC:
            raise ValueError(f"bad magic {self.header_raw[:8]!r}, expected {MAGIC!r}")
        (self.checksum, self.count, self.h10, self.h14,
         self.h18, self.h1c) = struct.unpack_from("<6I", self.header_raw, 8)
        self.cfg = HeaderConfig.parse(self.header_raw[0x20:0x30])
        self.trailer30 = self.header_raw[0x30:0x40]
        c = self.cfg
        self.prelude = src.read_at(0x40, c.n_types * 4)
        self.type_ids = list(struct.unpack(f"<{c.n_types}I", self.prelude)) if c.n_types else []
        self.dir_start = 0x40 + c.n_types * 4
        self.stride = c.desc_size + c.name_size
        self.entries: List[Entry] = []
        self._parse_directory()

    # -- directory ---------------------------------------------------------
    def _parse_directory(self) -> None:
        c = self.cfg
        blob = self.src.read_at(self.dir_start, self.count * self.stride)
        for i in range(self.count):
            rec = blob[i * self.stride:(i + 1) * self.stride]
            d = rec[:c.desc_size]
            name_raw = rec[c.desc_size:c.desc_size + c.name_size]
            p = 0
            flag = d[p]; p += 1
            ti = None
            if c.has_type_byte:
                ti = d[p]; p += 1
            h8 = d[p:p + c.hash_width]; p += c.hash_width
            off_raw = int.from_bytes(d[p:p + c.off_width], "little"); p += c.off_width
            zsize = int.from_bytes(d[p:p + c.zsize_width], "little"); p += c.zsize_width
            delta = int.from_bytes(d[p:p + c.delta_width], "little") if c.delta_width else 0
            p += c.delta_width
            if p != c.desc_size:
                raise ValueError(f"descriptor layout mismatch for entry {i}: {p} != {c.desc_size}")
            nm = name_raw.split(b"\0", 1)[0]
            try:
                name = nm.decode("utf-8")
            except UnicodeDecodeError:
                name = nm.decode("latin-1")
            self.entries.append(Entry(
                index=i, name=name, name_raw=name_raw, flag=flag, type_index=ti,
                hash8=h8, offset_raw=off_raw, offset=off_raw << c.align_shift,
                zsize=zsize, delta=delta,
            ))

    def find(self, pattern: str, case_sensitive: bool = False) -> List[Entry]:
        """Find entries whose name contains ``pattern`` (or equals if prefixed with '=')."""
        exact = pattern.startswith("=")
        needle = pattern[1:] if exact else pattern
        if not case_sensitive:
            needle = needle.lower()
        hits = []
        for e in self.entries:
            hay = e.name if case_sensitive else e.name.lower()
            if (hay == needle) if exact else (needle in hay):
                hits.append(e)
        return hits

    def find_exact(self, name: str) -> Optional[Entry]:
        keys = [name.lower(), name.lower().replace("\\", "/"), name.lower().replace("/", "\\")]
        for e in self.entries:
            n = e.name.lower()
            if n in keys:
                return e
        return None

    # -- payload -----------------------------------------------------------
    def read_entry(self, entry: Entry, verify: bool = True) -> bytes:
        if entry.offset + entry.zsize > self.size:
            raise ValueError(f"entry {entry.name!r} payload 0x{entry.offset:x}+0x{entry.zsize:x} "
                             f"exceeds archive size 0x{self.size:x}")
        raw = self.src.read_at(entry.offset, entry.zsize)
        if not entry.compressed:
            if verify and entry.delta != 0:
                raise ValueError(f"stored entry {entry.name!r} has non-zero delta {entry.delta}")
            return raw
        try:
            out = zlib.decompress(raw)
        except zlib.error as exc:
            raise ValueError(f"zlib error in entry {entry.name!r} at 0x{entry.offset:x}: {exc}") from exc
        if verify and len(out) != entry.usize:
            raise ValueError(f"size mismatch in {entry.name!r}: got {len(out)}, header says {entry.usize}")
        return out

    def iter_payloads(self):
        for e in self.entries:
            yield e, self.read_entry(e)

    # -- summary -----------------------------------------------------------
    def summary(self) -> str:
        c = self.cfg
        flags: Dict[int, int] = {}
        for e in self.entries:
            flags[e.flag] = flags.get(e.flag, 0) + 1
        payload_end = max((e.offset + e.zsize for e in self.entries), default=0)
        lines = [
            f"source size        : 0x{self.size:x} ({self.size} bytes)",
            f"checksum @0x08     : 0x{self.checksum:08x}",
            f"entry count        : {self.count}",
            f"h10/h14/h18/h1c    : 0x{self.h10:x} / 0x{self.h14:x} / 0x{h18_str(self.h18)} / 0x{self.h1c:x}",
            f"config bytes       : {c.raw.hex(' ')}",
            f"  b0={c.b0} type-byte={c.has_type_byte} hash_w={c.hash_width} "
            f"off_w={c.off_width} zsize_w={c.zsize_width} delta_w={c.delta_width} align_shift={c.align_shift}",
            f"  type-table dwords={c.n_types} name_field={c.name_size}",
            f"type ids (prelude) : " + ", ".join(f"0x{x:08x}" for x in self.type_ids),
            f"directory          : start=0x{self.dir_start:x} stride={self.stride} "
            f"desc={c.desc_size} name={c.name_size} end=0x{self.dir_start + self.count * self.stride:x}",
            f"payload span       : up to 0x{payload_end:x}",
            f"flags              : " + ", ".join(f"0x{k:02x}x{v}" for k, v in sorted(flags.items())),
        ]
        return "\n".join(lines)

    def close(self) -> None:
        self.src.close()


def h18_str(v: int) -> str:
    return f"{v:x}"


# --------------------------------------------------------------------------
# Extraction
# --------------------------------------------------------------------------
def sanitize_relpath(name: str) -> str:
    """Turn an archive name (which may use Windows separators or '..') into a safe relative path."""
    parts = []
    for part in name.replace("\\", "/").split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            parts.append("__")
        else:
            parts.append(part)
    return os.path.join(*parts) if parts else "_unnamed"


def extract_archive(archive: BGFAArchive, outdir: str, grep: Optional[str] = None,
                    verify: bool = True, verbose: bool = False) -> Tuple[int, int]:
    os.makedirs(outdir, exist_ok=True)
    n_ok = 0
    n_bytes = 0
    for e in archive.entries:
        if not e.name:
            continue
        if grep and grep.lower() not in e.name.lower():
            continue
        try:
            data = archive.read_entry(e, verify=verify)
        except Exception as exc:  # keep going, report
            print(f"[FAIL] {e.name}: {exc}", file=sys.stderr)
            continue
        dest = os.path.join(outdir, sanitize_relpath(e.name))
        os.makedirs(os.path.dirname(dest) or outdir, exist_ok=True)
        with open(dest, "wb") as fh:
            fh.write(data)
        n_ok += 1
        n_bytes += len(data)
        if verbose:
            print(f"[OK] {e.name} -> {len(data)} bytes")
    return n_ok, n_bytes


def extract_one(archive: BGFAArchive, name: str, outpath: str) -> int:
    e = archive.find_exact(name)
    if e is None:
        hits = archive.find(name)
        if len(hits) != 1:
            raise SystemExit(f"entry {name!r} not found (or ambiguous: {len(hits)} matches)")
        e = hits[0]
    data = archive.read_entry(e)
    os.makedirs(os.path.dirname(os.path.abspath(outpath)), exist_ok=True)
    with open(outpath, "wb") as fh:
        fh.write(data)
    return len(data)


# --------------------------------------------------------------------------
# Repacker (prototype, verified for archives whose field widths still fit)
# --------------------------------------------------------------------------
def _pack_int(value: int, width: int, what: str) -> bytes:
    if value < 0 or value >= (1 << (8 * width)):
        raise OverflowError(f"{what}={value} does not fit in {width} byte(s)")
    return value.to_bytes(width, "little")


def repack_archive(src: BGFAArchive, replacements: Dict[int, bytes],
                   compress_level: int = 9) -> bytes:
    """Rebuild a BGFA1.05 archive with selected entry payloads replaced.

    ``replacements`` maps entry index -> new *uncompressed* payload bytes.
    Entries keep their original order, hash, type index, flag and name.
    Payload offsets are recomputed with the archive's alignment shift.
    Compressed entries (flag & 1) are re-deflated (zlib); stored entries are
    written verbatim.  Raises OverflowError if the new sizes/offsets no longer
    fit the original header's field widths (then a width-promoting repacker is
    required; see docs).
    """
    c = src.cfg
    align = 1 << c.align_shift
    out = bytearray(src.header_raw)
    out += src.prelude

    entries = src.entries
    # Recompute payloads / directory first to know sizes.
    new_payloads: List[Tuple[Entry, bytes, int, int]] = []  # (entry, raw, zsize, delta)
    for e in entries:
        if e.index in replacements:
            data = replacements[e.index]
        else:
            data = src.read_entry(e)
        if e.compressed:
            comp = zlib.compress(data, compress_level)
            zsize, delta = len(comp), len(data) - len(comp)
            if delta < 0:
                # Expanding: store raw with the stored flag would change semantics;
                # keep zlib only if it does not expand (rare for tiny files).
                comp = zlib.compress(data, 1)
                zsize, delta = len(comp), len(data) - len(comp)
                if delta < 0:
                    raise ValueError(f"entry {e.name!r} does not compress (delta<0); repack unsupported")
            raw = comp
        else:
            if len(data) != e.zsize and e.index not in replacements and e.delta != 0:
                raise ValueError(f"stored entry {e.name!r} size inconsistency")
            raw, zsize, delta = data, len(data), 0
        new_payloads.append((e, raw, zsize, delta))

    dir_end = src.dir_start + src.count * src.stride
    cursor = (dir_end + align - 1) & ~(align - 1)
    offsets: List[int] = []
    for e, raw, zsize, delta in new_payloads:
        offsets.append(cursor)
        cursor += zsize
        cursor = (cursor + align - 1) & ~(align - 1)

    # Emit directory.
    for (e, raw, zsize, delta), off in zip(new_payloads, offsets):
        if off % align != 0:
            raise AssertionError("alignment bug")
        out.append(e.flag)
        if c.has_type_byte:
            out.append(e.type_index if e.type_index is not None else 0)
        out += e.hash8
        out += _pack_int(off >> c.align_shift, c.off_width, f"offset({e.name})")
        out += _pack_int(zsize, c.zsize_width, f"zsize({e.name})")
        if c.delta_width:
            out += _pack_int(delta, c.delta_width, f"delta({e.name})")
        out += e.name_raw

    if len(out) != dir_end:
        raise AssertionError(f"directory size changed: {len(out)} != {dir_end}")

    # Emit aligned payload blob (padding zero-filled).
    for (e, raw, zsize, delta), off in zip(new_payloads, offsets):
        if len(out) > off:
            raise AssertionError("overlapping payload")
        out += b"\0" * (off - len(out))
        out += raw
    return bytes(out)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def _add_src_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("source", help="path to .ast file, or 'ISO@0xOFFSET+0xSIZE'")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="EA BGFA1.05 (.ast) tool")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_info = sub.add_parser("info", help="print archive header / layout summary")
    _add_src_args(p_info)

    p_list = sub.add_parser("list", help="list entries")
    _add_src_args(p_list)
    p_list.add_argument("--grep", default=None, help="substring filter (case-insensitive)")

    p_ex = sub.add_parser("extract", help="extract all entries (optionally filtered)")
    _add_src_args(p_ex)
    p_ex.add_argument("outdir")
    p_ex.add_argument("--grep", default=None)
    p_ex.add_argument("--no-verify", action="store_true", help="skip size verification on zlib output")
    p_ex.add_argument("-v", "--verbose", action="store_true")

    p_one = sub.add_parser("extract-one", help="extract a single entry by exact name (or substring)")
    _add_src_args(p_one)
    p_one.add_argument("name")
    p_one.add_argument("outpath")

    p_rp = sub.add_parser("repack", help="rebuild archive replacing files found in REPL_DIR by entry name")
    _add_src_args(p_rp)
    p_rp.add_argument("repl_dir")
    p_rp.add_argument("outfile")
    p_rp.add_argument("--level", type=int, default=9)

    p_rt = sub.add_parser("test-roundtrip", help="repack with no changes and compare payloads/bytes")
    _add_src_args(p_rt)

    args = ap.parse_args(argv)

    if args.cmd == "test-roundtrip":
        a = BGFAArchive(open_source(args.source))
        print(a.summary())
        rebuilt = repack_archive(a, {})
        same_bytes = rebuilt == a.src.read_at(0, a.size)
        print(f"rebuilt size={len(rebuilt)} original={a.size} bytes-identical={same_bytes}")
        # Verify by parsing the rebuilt archive from a temp file.
        import tempfile
        fd, tmp = tempfile.mkstemp(suffix=".ast")
        os.close(fd)
        try:
            with open(tmp, "wb") as fh:
                fh.write(rebuilt)
            b = BGFAArchive(SliceSource(tmp))
            assert b.count == a.count
            for ea, eb in zip(a.entries, b.entries):
                da, db = a.read_entry(ea), b.read_entry(eb)
                if da != db:
                    b.close()
                    raise SystemExit(f"payload mismatch for {ea.name}")
            b.close()
            print(f"content round-trip OK for {b.count} entries")
        finally:
            os.unlink(tmp)
        a.close()
        return 0

    src = open_source(args.source)
    arc = BGFAArchive(src)
    try:
        if args.cmd == "info":
            print(arc.summary())
        elif args.cmd == "list":
            for e in arc.entries:
                if not e.name:
                    continue
                if args.grep and args.grep.lower() not in e.name.lower():
                    continue
                ti = "-" if e.type_index is None else str(e.type_index)
                print(f"{e.index:5d} {e.flag:02x} ti={ti:<2} off=0x{e.offset:08x} "
                      f"z={e.zsize:<9d} u={e.usize:<9d} {e.name}")
        elif args.cmd == "extract":
            n, b = extract_archive(arc, args.outdir, args.grep, not args.no_verify, args.verbose)
            print(f"extracted {n} files ({b} bytes) to {args.outdir}")
        elif args.cmd == "extract-one":
            n = extract_one(arc, args.name, args.outpath)
            print(f"wrote {n} bytes to {args.outpath}")
        elif args.cmd == "repack":
            repl: Dict[int, bytes] = {}
            for e in arc.entries:
                if not e.name:
                    continue
                cand = os.path.join(args.repl_dir, e.name.replace("\\", os.sep).replace("/", os.sep))
                alt = os.path.join(args.repl_dir, sanitize_relpath(e.name))
                for p in (cand, alt):
                    if os.path.isfile(p):
                        with open(p, "rb") as fh:
                            repl[e.index] = fh.read()
                        break
            print(f"replacing {len(repl)} of {arc.count} entries")
            blob = repack_archive(arc, repl, args.level)
            with open(args.outfile, "wb") as fh:
                fh.write(blob)
            print(f"wrote {args.outfile} ({len(blob)} bytes)")
    finally:
        arc.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
