"""Reader/extractor for Papyrus NR2003 `.dat` archives (e.g. PCRS2006.dat).

Format
------
    0x00  u32 archive_hash
    0x04  u8[6] reserved (zero)
    0x0a  table of contents:
        repeated entries until the first data offset:
            u16 flags              (bit 0x0200 = PKWARE DCL compressed)
            u32 uncompressed_size
            u32 stored_size
            u32 absolute_data_offset
            u8  name_length
            u8[name_length] name
            u8 0x00 terminator
    0xb8c.. payloads (each stored_size bytes at absolute_data_offset)

Compressed entries are PKWARE DCL ("implode") streams, decoded with
`dcl.dcl_decompress`.  Uncompressed entries store payload bytes verbatim.
"""

from __future__ import annotations

import argparse
import functools
import json
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterator, List, Optional

try:  # package import
    from .dcl import dcl_decompress, DclError
except ImportError:  # direct script / sys.path use
    from dcl import dcl_decompress, DclError


class DatError(ValueError):
    pass


FLAG_COMPRESSED = 0x0200


@dataclass
class DatEntry:
    flags: int
    uncompressed_size: int
    stored_size: int
    offset: int
    name: str
    toc_offset: int = 0

    @property
    def compressed(self) -> bool:
        return bool(self.flags & FLAG_COMPRESSED)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "flags": self.flags,
            "flags_hex": f"0x{self.flags:04x}",
            "compressed": self.compressed,
            "uncompressed_size": self.uncompressed_size,
            "stored_size": self.stored_size,
            "offset": self.offset,
            "toc_offset": self.toc_offset,
        }


class DatArchive:
    def __init__(self, data: bytes):
        self.data = data
        self.header_hash = 0
        self.reserved = b"\x00" * 6
        self.entries: List[DatEntry] = []
        self.by_name: Dict[str, DatEntry] = {}
        self._entry_cache: Dict[str, bytes] = {}
        self._parse()

    #

    def _parse(self) -> None:
        d = self.data
        if len(d) < 0x0A + 16:
            raise DatError("file too short for DAT header/TOC")
        self.header_hash = struct.unpack_from("<I", d, 0)[0]
        self.reserved = d[4:10]
        pos = 0x0A
        first_data: Optional[int] = None
        while True:
            if pos + 15 > len(d):
                raise DatError(f"truncated TOC at 0x{pos:x}")
            flags, usize, ssize, off, nlen = struct.unpack_from("<HIIIB", d, pos)
            name_end = pos + 15 + nlen
            if name_end + 1 > len(d):
                raise DatError(f"truncated TOC name at 0x{pos:x}")
            raw_name = d[pos + 15:name_end]
            if d[name_end] != 0:
                raise DatError(f"TOC entry name at 0x{pos:x} is not NUL-terminated")
            name = raw_name.decode("latin-1")
            entry = DatEntry(flags, usize, ssize, off, name, pos)
            if first_data is None:
                first_data = off
                if pos >= first_data:
                    raise DatError("invalid first data offset")
            self.entries.append(entry)
            self.by_name[name] = entry
            pos = name_end + 1
            if pos >= first_data:
                break
        if pos != first_data:
            raise DatError(
                f"TOC ends at 0x{pos:x} but first data offset is 0x{first_data:x}"
            )
        for e in self.entries:
            if e.offset + e.stored_size > len(d):
                raise DatError(f"entry {e.name!r} extends past end of file")
            if not e.compressed and e.uncompressed_size != e.stored_size:
                # Some writers may still store equal sizes; flag implausible data.
                if e.uncompressed_size != e.stored_size:
                    raise DatError(
                        f"uncompressed entry {e.name!r} sizes differ "
                        f"({e.uncompressed_size} vs {e.stored_size})"
                    )

    # access ---------------------------------------------------------------
    def __len__(self) -> int:
        return len(self.entries)

    def __iter__(self) -> Iterator[DatEntry]:
        return iter(self.entries)

    def entry(self, name: str) -> DatEntry:
        try:
            return self.by_name[name]
        except KeyError:
            raise KeyError(f"no entry named {name!r} in DAT archive") from None

    def stored_bytes(self, name: str) -> bytes:
        e = self.entry(name)
        return self.data[e.offset:e.offset + e.stored_size]

    def read(self, name: str) -> bytes:
        if name in self._entry_cache:
            return self._entry_cache[name]
        e = self.entry(name)
        payload = self.data[e.offset:e.offset + e.stored_size]
        if e.compressed:
            try:
                out = dcl_decompress(payload)
            except DclError as exc:
                raise DatError(f"failed to decompress {name!r}: {exc}") from exc
        else:
            out = payload
        if len(out) != e.uncompressed_size:
            raise DatError(
                f"{name!r}: decoded {len(out)} bytes, expected {e.uncompressed_size}"
            )
        self._entry_cache[name] = out
        return out

    def read_entry(self, entry: DatEntry) -> bytes:
        return self.read(entry.name)

    def read_bytes(self, name: str) -> bytes:
        return self.read(name)

    def list_names(self) -> List[str]:
        return [e.name for e in self.entries]

    # extraction -----------------------------------------------------------
    @staticmethod
    def _safe_relpath(name: str) -> Path:
        p = Path(name.replace("\\", "/"))
        if p.is_absolute() or any(part in ("..", "") for part in p.parts):
            raise DatError(f"unsafe entry name {name!r}")
        if any(":" in part for part in p.parts):
            raise DatError(f"unsafe entry name {name!r}")
        return p

    def extract_all(self, out_dir: Path, names: Optional[List[str]] = None) -> List[Path]:
        out_dir = Path(out_dir)
        written = []
        for e in self.entries:
            if names is not None and e.name not in names:
                continue
            target = out_dir / self._safe_relpath(e.name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(self.read(e.name))
            written.append(target)
        return written

    def manifest(self) -> dict:
        return {
            "header_hash": f"0x{self.header_hash:08x}",
            "reserved": self.reserved.hex(),
            "entry_count": len(self.entries),
            "compressed_entries": [e.name for e in self.entries if e.compressed],
            "entries": [e.to_dict() for e in self.entries],
        }


@functools.lru_cache(maxsize=4)
def open_dat(path: str) -> DatArchive:
    return DatArchive(Path(path).read_bytes())


def parse_dat(path_or_bytes) -> DatArchive:
    if isinstance(path_or_bytes, (bytes, bytearray)):
        return DatArchive(bytes(path_or_bytes))
    return DatArchive(Path(path_or_bytes).read_bytes())


def _cmd_list(args) -> int:
    ar = parse_dat(args.archive)
    print(f"{len(ar)} entries, hash=0x{ar.header_hash:08x}")
    for e in ar.entries:
        flags = "DCL" if e.compressed else "raw"
        print(
            f"{e.offset:#010x} {e.stored_size:>9d} {e.uncompressed_size:>9d} "
            f"{flags} flags=0x{e.flags:04x} {e.name}"
        )
    return 0


def _cmd_extract(args) -> int:
    ar = parse_dat(args.archive)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    written = ar.extract_all(out, args.name)
    print(f"extracted {len(written)} entries to {out}")
    return 0


def _cmd_extract_one(args) -> int:
    ar = parse_dat(args.archive)
    data = ar.read(args.name)
    out = Path(args.out) if args.out else Path(Path(args.name).name)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    print(f"{args.name} -> {out} ({len(data)} bytes)")
    return 0


def _cmd_info(args) -> int:
    ar = parse_dat(args.archive)
    print(json.dumps(ar.manifest(), indent=2))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Papyrus NR2003 DAT archive tool")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("list", help="list entries")
    p.add_argument("archive")
    p.set_defaults(func=_cmd_list)

    p = sub.add_parser("info", help="print JSON manifest")
    p.add_argument("archive")
    p.set_defaults(func=_cmd_info)

    p = sub.add_parser("extract", help="extract all or selected entries")
    p.add_argument("archive")
    p.add_argument("out")
    p.add_argument("--name", action="append", default=None)
    p.set_defaults(func=_cmd_extract)

    p = sub.add_parser("extract-one", help="extract a single entry")
    p.add_argument("archive")
    p.add_argument("name")
    p.add_argument("out", nargs="?")
    p.set_defaults(func=_cmd_extract_one)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
