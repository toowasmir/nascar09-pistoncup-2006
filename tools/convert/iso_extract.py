#!/usr/bin/env python3
"""Read-only, fast Xbox 360 XDVDFS ISO extractor for NASCAR 09 (Europe).

Auto-detects the XDVDFS partition base by locating the
``MICROSOFT*XBOX*MEDIA`` volume descriptor (at ``base + 0x10000``), walks the
directory tree, and stream-copies the requested root files.  The ISO is
always opened in ``rb`` mode and is never modified.

Default files extracted (the complete set needed to run / mod the game):
    default.xex, storages.ast, qkl_boot.ast, qkl_fe2ig.ast,
    qkl_interface.ast, qkl_misc.ast, qkl_stream.ast

``default.xex`` is verified against the known NASCAR 09 (Europe) SHA-256:
    0FBB43E48872BA4E3406363C35DE973CFA8BE451B5212647520C55AE607846C5

Existing files with the expected size are skipped unless ``--force``.

Usage:
    python tools/convert/iso_extract.py --iso "D:\\...\\NASCAR 09 (Europe).iso" --out work/poc_mcqueen/iso
    python tools/convert/iso_extract.py --iso ... --out ... --force
    python tools/convert/iso_extract.py --iso ... --list
"""
from __future__ import annotations

import argparse
import hashlib
import os
import struct
import sys
import time
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

DEFAULT_ISO = r"D:\Games\NASCAR09-NOBK-Online\Game\NASCAR 09 (Europe).iso"
XDVDFS_MAGIC = b"MICROSOFT*XBOX*MEDIA"
XDVDFS_KNOWN_BASES = (0, 0x2080000, 0xFD90000, 0x18300000)
XEX_SHA256 = "0FBB43E48872BA4E3406363C35DE973CFA8BE451B5212647520C55AE607846C5"
REQUIRED_FILES = (
    "default.xex",
    "storages.ast",
    "qkl_boot.ast",
    "qkl_fe2ig.ast",
    "qkl_interface.ast",
    "qkl_misc.ast",
    "qkl_stream.ast",
)
CHUNK = 8 * 1024 * 1024  # 8 MiB copy buffer


class XdvdfsError(RuntimeError):
    pass


@dataclass
class IsoFile:
    path: str        # lower-case root-relative path, '/' separated
    name: str        # original name
    sector: int
    size: int
    attr: int

    @property
    def offset(self) -> int:
        return self.sector * 2048


class XdvdfsIso:
    """Minimal read-only Xbox 360 XDVDFS image reader."""

    def __init__(self, iso_path: str):
        self.path = os.fspath(iso_path)
        self._fh = open(self.path, "rb")
        self._fh.seek(0, os.SEEK_END)
        self.size = self._fh.tell()
        self.partition_base = self._find_partition_base()
        self.root_sector, self.root_size = self._read_volume_descriptor()
        self.files: Dict[str, IsoFile] = {}
        self._walk_root()

    def close(self) -> None:
        try:
            self._fh.close()
        except Exception:
            pass

    def __enter__(self) -> "XdvdfsIso":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- low level ---------------------------------------------------------
    def _read_at(self, offset: int, size: int) -> bytes:
        if offset < 0 or offset + size > self.size:
            raise XdvdfsError(
                f"read 0x{size:x} at 0x{offset:x} out of range (image size 0x{self.size:x})")
        self._fh.seek(offset)
        data = self._fh.read(size)
        if len(data) != size:
            raise XdvdfsError(f"short read at 0x{offset:x}: wanted {size}, got {len(data)}")
        return data

    def _find_partition_base(self) -> int:
        # 1. Fast check of the standard partition offsets.
        for base in XDVDFS_KNOWN_BASES:
            if base + 0x10000 + len(XDVDFS_MAGIC) > self.size:
                continue
            try:
                if self._read_at(base + 0x10000, len(XDVDFS_MAGIC)) == XDVDFS_MAGIC:
                    return base
            except XdvdfsError:
                continue
        # 2. Fallback: scan the image in chunks for the descriptor.
        self._fh.seek(0)
        overlap = len(XDVDFS_MAGIC) - 1
        pos = 0
        tail = b""
        while pos < self.size:
            chunk = self._fh.read(16 * 1024 * 1024)
            if not chunk:
                break
            buf = tail + chunk
            buf_start = pos - len(tail)
            idx = buf.find(XDVDFS_MAGIC)
            while idx != -1:
                magic_abs = buf_start + idx
                base = magic_abs - 0x10000
                if base >= 0 and self._read_at(base + 0x10000, len(XDVDFS_MAGIC)) == XDVDFS_MAGIC:
                    return base
                idx = buf.find(XDVDFS_MAGIC, idx + 1)
            pos += len(chunk)
            tail = buf[-overlap:] if overlap else b""
        raise XdvdfsError(
            f"{self.path}: no MICROSOFT*XBOX*MEDIA XDVDFS volume descriptor found")

    def _read_volume_descriptor(self) -> Tuple[int, int]:
        raw = self._read_at(self.partition_base + 0x10000, 0x1C)
        if raw[:20] != XDVDFS_MAGIC:
            raise XdvdfsError("bad XDVDFS volume descriptor")
        root_sector, root_size = struct.unpack_from("<II", raw, 20)
        return root_sector, root_size

    def _walk_root(self) -> None:
        if self.root_size == 0:
            return
        if self.root_size > 32 * 1024 * 1024:
            raise XdvdfsError(f"implausible XDVDFS root directory size {self.root_size}")
        dir_off = self.partition_base + self.root_sector * 2048
        raw = self._read_at(dir_off, self.root_size)
        stack = [0]
        visited = set()
        while stack:
            off = stack.pop()
            if off in visited or off + 14 > len(raw):
                continue
            visited.add(off)
            left, right, sector, size, attr, name_len = struct.unpack_from("<HHIIBB", raw, off)
            if off + 14 + name_len > len(raw):
                continue
            name = raw[off + 14:off + 14 + name_len].decode("latin-1", "replace")
            if left:
                stack.append(left * 4)
            if right:
                stack.append(right * 4)
            if attr & 0x10:
                continue  # subdirectory (NASCAR 09 keeps everything at root)
            key = name.lower()
            self.files[key] = IsoFile(
                path=key, name=name, sector=sector, size=size, attr=attr)

    # -- public API --------------------------------------------------------
    def list_files(self) -> List[IsoFile]:
        return sorted(self.files.values(), key=lambda f: f.path)

    def find(self, name: str) -> IsoFile:
        key = name.replace("\\", "/").lower().lstrip("/")
        if key in self.files:
            return self.files[key]
        # Allow matching by basename if caller passed a path.
        base = key.rsplit("/", 1)[-1]
        for f in self.files.values():
            if f.path.rsplit("/", 1)[-1] == base:
                return f
        raise XdvdfsError(f"{name!r} not found in ISO root ({sorted(self.files)[:10]}...)")

    def read_file(self, name: str) -> bytes:
        f = self.find(name)
        return self._read_at(self.partition_base + f.offset, f.size)

    def extract_file(self, name: str, dest: str, force: bool = False,
                     expected_sha256: Optional[str] = None,
                     verify_existing: bool = True,
                     progress: bool = True) -> Dict[str, object]:
        """Extract one root file, skipping if dest exists with matching size."""
        f = self.find(name)
        dest = os.path.abspath(dest)
        os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
        result: Dict[str, object] = {
            "name": f.name, "size": f.size, "dest": dest,
            "skipped": False, "sha256": None, "method": None,
        }
        if not force and os.path.isfile(dest) and os.path.getsize(dest) == f.size:
            result["skipped"] = True
            result["method"] = "skip-existing"
            if verify_existing and expected_sha256:
                h = _sha256_file(dest)
                result["sha256"] = h
                if h.upper() != expected_sha256.upper():
                    raise XdvdfsError(
                        f"existing {dest} SHA-256 mismatch: {h} != {expected_sha256}")
            if progress:
                print(f"[skip] {f.name} ({f.size:,} bytes already extracted)")
            return result

        tmp = dest + ".part"
        t0 = time.time()
        h = hashlib.sha256()
        src_off = self.partition_base + f.offset
        remaining = f.size
        self._fh.seek(src_off)
        with open(tmp, "wb") as out:
            while remaining > 0:
                chunk = self._fh.read(min(CHUNK, remaining))
                if not chunk:
                    raise XdvdfsError(f"unexpected EOF while extracting {f.name}")
                out.write(chunk)
                h.update(chunk)
                remaining -= len(chunk)
        digest = h.hexdigest().upper()
        if expected_sha256 and digest != expected_sha256.upper():
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise XdvdfsError(
                f"{f.name} SHA-256 mismatch: got {digest}, expected {expected_sha256}")
        os.replace(tmp, dest)
        result["method"] = "extracted"
        result["sha256"] = digest
        if progress:
            dt = max(time.time() - t0, 1e-6)
            print(f"[ok]   {f.name}: {f.size:,} bytes in {dt:.1f}s "
                  f"({f.size / dt / (1024 * 1024):.0f} MiB/s)")
        return result


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(CHUNK)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().upper()


def extract_iso(iso_path: str, out_dir: str,
                files: Optional[Iterable[str]] = None,
                force: bool = False, verify_xex: bool = True,
                progress: bool = True) -> Dict[str, Dict[str, object]]:
    """Extract the requested (default: all required) root files from the ISO."""
    os.makedirs(out_dir, exist_ok=True)
    names = list(files) if files else list(REQUIRED_FILES)
    results: Dict[str, Dict[str, object]] = {}
    with XdvdfsIso(iso_path) as iso:
        if progress:
            print(f"ISO: {iso_path} ({iso.size:,} bytes)")
            print(f"XDVDFS partition base: 0x{iso.partition_base:X} "
                  f"(root sector {iso.root_sector}, {iso.root_size} bytes)")
        for name in names:
            expected = XEX_SHA256 if name.lower() == "default.xex" and verify_xex else None
            dest = os.path.join(out_dir, iso.find(name).name)
            results[name] = iso.extract_file(
                name, dest, force=force, expected_sha256=expected,
                verify_existing=(expected is not None), progress=progress)
    return results


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Read-only Xbox 360 XDVDFS ISO extractor (NASCAR 09)")
    ap.add_argument("--iso", default=DEFAULT_ISO, help="path to Xbox 360 ISO")
    ap.add_argument("--out", default=None, help="target directory")
    ap.add_argument("--force", action="store_true", help="re-extract even if size matches")
    ap.add_argument("--files", default=None, help="comma separated file names (default: required 7)")
    ap.add_argument("--list", action="store_true", help="list root files and exit")
    ap.add_argument("--no-verify-xex", action="store_true", help="skip default.xex SHA-256 check")
    args = ap.parse_args(argv)

    try:
        if args.list:
            with XdvdfsIso(args.iso) as iso:
                print(f"partition_base=0x{iso.partition_base:X}")
                for f in iso.list_files():
                    print(f"0x{iso.partition_base + f.offset:010X} "
                          f"sec={f.sector:8d} size={f.size:12d} {f.name}")
            return 0
        if not args.out:
            ap.error("--out is required unless --list is used")
        files = [x.strip() for x in args.files.split(",") if x.strip()] if args.files else None
        res = extract_iso(args.iso, args.out, files=files, force=args.force,
                          verify_xex=not args.no_verify_xex)
        skipped = sum(1 for r in res.values() if r["skipped"])
        print(f"done: {len(res)} files ({len(res) - skipped} extracted, {skipped} skipped) -> {args.out}")
        return 0
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
