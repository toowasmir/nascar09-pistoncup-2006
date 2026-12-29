#!/usr/bin/env python3
"""EA Tiburon Render Scene Format (.rsf) parser, inspector and OBJ dumper.

Reverse-engineered from NASCAR 09 (Xbox 360):
    sprint\\chevy\\chevy_exterior.rsf   (also byte-identical copies for
    sprint\\ford\\ford_exterior.rsf, sprint\\dodge\\dodge_exterior.rsf,
    sprint\\toyota\\toyota_exterior.rsf and the qkl_boot.ast copy)
    PaceCar_exterior.rsf               (qkl_misc.ast)

RSF files produced by EA Tiburon's Maya exporter are little-endian, chunked
containers with byte-reversed 4CC tags (e.g. b"OFNI" = INFO).  See
docs/nascar09_rsf_xpr_format.md for the full specification.

Usage:
    python tools/nascar09/rsf.py info       FILE.rsf
    python tools/nascar09/rsf.py materials  FILE.rsf
    python tools/nascar09/rsf.py tree       FILE.rsf
    python tools/nascar09/rsf.py obj        FILE.rsf OUT.obj [--lod ALL|LOD_12000|...]
                                                       [--mtl OUT.mtl] [--json OUT.json]
                                                       [--raw-v]
    python tools/nascar09/rsf.py rebuild    FILE.rsf OUT.rsf
    python tools/nascar09/rsf.py inject-analysis FILE.rsf [CUSTOM.obj]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import struct
import sys
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

MAGIC = b"RSF\x00"


# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------
def rev4cc(raw: bytes) -> str:
    """EA .rsf 4CCs are stored byte-reversed relative to ASCII."""
    return raw[::-1].decode("latin-1")


def f4cc(name: str) -> bytes:
    return name.encode("latin-1")[::-1]


def read_half(data: bytes, off: int) -> float:
    return struct.unpack_from("<e", data, off)[0]


def read_packed_normal(val: int) -> Tuple[float, float, float]:
    """Decode a 3s10n packed normal: three signed 10-bit fields / 512."""
    out = []
    for shift in (0, 10, 20):
        v = (val >> shift) & 0x3FF
        if v >= 512:
            v -= 1024
        out.append(v / 512.0)
    # normalise to guard against quantisation
    l = math.sqrt(out[0] ** 2 + out[1] ** 2 + out[2] ** 2)
    if l > 1e-9:
        out = [x / l for x in out]
    return (out[0], out[1], out[2])


# ---------------------------------------------------------------------------
# RSF top-level container
# ---------------------------------------------------------------------------
@dataclass
class Chunk:
    name: str
    offset: int
    a: int
    size: int
    data_offset: int
    payload: bytes
    raw: bytes

    @property
    def payload_start(self) -> int:
        return self.offset + self.data_offset


class RSFFile:
    def __init__(self, data: bytes):
        self.raw = data
        if len(data) < 16 or data[:4] != MAGIC:
            raise ValueError("not an RSF file (expected 'RSF\\0' magic)")
        self.header = data[:16]
        self.chunks: List[Chunk] = []
        self.chunk_map: Dict[str, Chunk] = {}
        p = 16
        while p + 16 <= len(data):
            tag_raw = data[p:p + 4]
            a, size, doff = struct.unpack_from("<III", data, p + 4)
            name = rev4cc(tag_raw)
            if size < 16 or p + size > len(data):
                raise ValueError(f"invalid chunk {name!r} at 0x{p:x} size 0x{size:x}")
            payload = data[p + doff:p + size]
            ch = Chunk(name, p, a, size, doff, payload, data[p:p + size])
            self.chunks.append(ch)
            self.chunk_map[name] = ch
            p += size
        if p != len(data):
            raise ValueError(f"trailing bytes after last chunk: {len(data) - p}")
        # lazily parsed sections
        self.info: Dict = {}
        self.textures: List[Dict] = []
        self.shaders: List[Dict] = []
        self.materials: List[Dict] = []
        self.geom: Optional[Geom] = None
        self.scene: Optional[List[SceneNode]] = None
        self._parse_info()
        if "TEXT" in self.chunk_map:
            self._parse_text()
        if "SHDR" in self.chunk_map:
            self._parse_shdr()
        if "MATL" in self.chunk_map:
            self._parse_matl()
        if "GEOM" in self.chunk_map:
            self.geom = Geom(self.chunk_map["GEOM"].payload)
        if "SGRF" in self.chunk_map:
            self._parse_sgrf()
        # link materials -> shaders/textures, meshes -> names/materials
        self._link()

    # -- INFO ------------------------------------------------------------
    def _parse_info(self) -> None:
        ch = self.chunk_map.get("INFO")
        if not ch:
            return
        p = ch.payload
        if len(p) >= 4:
            n = struct.unpack_from("<I", p, 0)[0]
            if 0 < n <= len(p) - 4:
                s = p[4:4 + n].split(b"\0", 1)[0]
                self.info["source"] = s.decode("latin-1", "replace")
        self.info["payload_len"] = len(p)

    # -- TEXT ------------------------------------------------------------
    def _parse_text(self) -> None:
        p = self.chunk_map["TEXT"].payload
        q = 0
        count = struct.unpack_from("<I", p, q)[0]; q += 4
        for _ in range(count):
            if p[q:q + 4] != f4cc("TEXT"):
                raise ValueError(f"TEXT tag mismatch at 0x{q:x}: {p[q:q+4]!r}")
            q += 4
            nlen = struct.unpack_from("<I", p, q)[0]; q += 4
            name = p[q:q + nlen].decode("latin-1"); q += nlen
            if p[q] == 0:
                q += 1
            plen = struct.unpack_from("<I", p, q)[0]; q += 4
            path = p[q:q + plen].decode("latin-1"); q += plen
            if q < len(p) and p[q] == 0:
                q += 1
            self.textures.append({"name": name, "path": path,
                                  "file": os.path.basename(path.replace("\\", "/"))})

    # -- SHDR ------------------------------------------------------------
    def _parse_shdr(self) -> None:
        p = self.chunk_map["SHDR"].payload
        q = 0
        count = struct.unpack_from("<I", p, q)[0]; q += 4
        for _ in range(count):
            if p[q:q + 4] != f4cc("SHDR"):
                raise ValueError(f"SHDR tag mismatch at 0x{q:x}: {p[q:q+4]!r}")
            q += 4
            nlen = struct.unpack_from("<I", p, q)[0]; q += 4
            path = p[q:q + nlen].decode("latin-1"); q += nlen
            if q < len(p) and p[q] == 0:
                q += 1
            self.shaders.append({"path": path, "file": os.path.basename(path.replace("\\", "/"))})

    # -- MATL ------------------------------------------------------------
    def _parse_matl(self) -> None:
        p = self.chunk_map["MATL"].payload
        count = struct.unpack_from("<I", p, 0)[0]
        starts = [m.start() for m in re.finditer(re.escape(f4cc("MATL")), p)]
        starts.append(len(p))
        for idx in range(count):
            rec = p[starts[idx]:starts[idx + 1]]
            zero, name_len = struct.unpack_from("<II", rec, 4)
            name = rec[12:12 + name_len].decode("latin-1")
            q = 12 + name_len + 1  # NUL
            mat_id = struct.unpack_from("<I", rec, q)[0]; q += 4
            props = []
            while q + 4 <= len(rec):
                if rec[q:q + 4] == b"\0\0\0\0":
                    q += 4
                    continue
                if q + 4 > len(rec):
                    break
                slen = struct.unpack_from("<I", rec, q)[0]; q += 4
                if slen > len(rec) - q:
                    break
                pname = rec[q:q + slen].decode("latin-1"); q += slen
                if q >= len(rec) or rec[q] != 0:
                    break
                q += 1
                if q + 8 > len(rec):
                    break
                pval = struct.unpack_from("<I", rec, q)[0]; q += 4
                scount = struct.unpack_from("<I", rec, q)[0]; q += 4
                subs = []
                for _ in range(scount):
                    tag = rec[q:q + 4]; q += 4
                    one = struct.unpack_from("<I", rec, q)[0]; q += 4
                    l = struct.unpack_from("<I", rec, q)[0]; q += 4
                    sname = rec[q:q + l].decode("latin-1"); q += l
                    if q < len(rec) and rec[q] == 0:
                        q += 1
                    if tag == b"xet\x00":       # 'tex\0' reversed
                        v = {"kind": "texture", "index": struct.unpack_from("<I", rec, q)[0]}
                        q += 4
                    elif tag == b"23f\x00":     # 'f32'
                        v = {"kind": "f32", "value": struct.unpack_from("<f", rec, q)[0]}
                        q += 4
                    elif tag == b"3v\x00\x00":  # 'v3f' (3 floats)
                        v = {"kind": "vec3", "value": list(struct.unpack_from("<3f", rec, q))}
                        q += 12
                    elif tag == b"23i\x00":     # 'i32'
                        v = {"kind": "i32", "value": struct.unpack_from("<I", rec, q)[0]}
                        q += 4
                    else:
                        raise ValueError(f"unknown MATL sub-entry tag {tag!r} in material {name!r}")
                    v.update({"tag": tag, "flag": one, "name": sname})
                    subs.append(v)
                props.append({"name": pname, "value": pval, "subs": subs})
            self.materials.append({"index": idx, "id": mat_id, "name": name, "props": props})

    # -- SGRF ------------------------------------------------------------
    def _parse_sgrf(self) -> None:
        self.scene = parse_sgrf(self.chunk_map["SGRF"].payload)

    # -- link ------------------------------------------------------------
    def _link(self) -> None:
        for m in self.materials:
            sh = self.shaders[m["id"]] if 0 <= m["id"] < len(self.shaders) else None
            m["shader"] = sh["file"] if sh else None
            m["shader_path"] = sh["path"] if sh else None
            for prop in m["props"]:
                for sub in prop["subs"]:
                    if sub["kind"] == "texture":
                        ti = sub["index"]
                        tex = self.textures[ti] if 0 <= ti < len(self.textures) else None
                        sub["texture"] = tex["name"] if tex else None
                        sub["texture_file"] = tex["file"] if tex else None
        if self.geom:
            for mesh in self.geom.meshes:
                mo = self.geom.moeg[mesh.index] if mesh.index < len(self.geom.moeg) else None
                mesh.name = mo.name if mo else f"mesh_{mesh.index}"
                mesh.material_index = mo.material_index if mo else 0
                mat = self.materials[mesh.material_index] if 0 <= mesh.material_index < len(self.materials) else None
                mesh.material_name = mat["name"] if mat else None

    # -- rebuild ---------------------------------------------------------
    def rebuild(self) -> bytes:
        """Rebuild the exact file from chunk envelopes (lossless sanity check)."""
        return b"".join([self.header] + [c.raw for c in self.chunks])

    def summary(self) -> str:
        lines = [f"RSF size={len(self.raw)} source={self.info.get('source','?')!r}"]
        for c in self.chunks:
            lines.append(f"  chunk {c.name:4s} @0x{c.offset:06x} a={c.a} size=0x{c.size:x} "
                         f"data_off=0x{c.data_offset:x} payload={len(c.payload)}")
        lines.append(f"textures={len(self.textures)} shaders={len(self.shaders)} materials={len(self.materials)}")
        if self.geom:
            g = self.geom
            lines.append(f"geometry: vfmts={len(g.vfmts)} streams={len(g.streams)} "
                         f"index_buffers={len(g.indices)} meshes={len(g.meshes)} moeg={len(g.moeg)}")
            lines.append(f"  vertices={sum(s.count for s in g.streams)} "
                         f"triangles={sum(m.tri_count for m in g.meshes)}")
        if self.scene:
            from collections import Counter
            c = Counter(n.type for n in self.scene)
            lines.append(f"scene: {len(self.scene)} nodes " + ", ".join(f"{k.replace('SGNode','')}={v}" for k, v in c.items()))
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# GEOM chunk
# ---------------------------------------------------------------------------
VFMT_TOKEN_RE = re.compile(r"([A-Za-z]+\d*):([0-9A-Fa-f]{2}):(?:([0-9A-Fa-f]{2}):)?([0-9A-Za-z]+)")


def parse_vfmt_string(s: str) -> List[Dict]:
    """Parse e.g. 'p0:00:00:4f16 n0:08:00:3s10n t0:10:00:4f16 ...' into tokens."""
    toks = []
    for m in VFMT_TOKEN_RE.finditer(s):
        name, off, extra, typ = m.group(1), int(m.group(2), 16), m.group(3), m.group(4)
        toks.append({"name": name, "offset": off,
                     "extra": int(extra, 16) if extra is not None else None,
                     "type": typ})
    return toks


TYPE_SIZES = {"4f16": 8, "2f16": 4, "3f16": 6, "3s10n": 4, "4u8": 4, "4u8n": 4,
              "2u8": 2, "3u8": 3, "1u8": 1}


@dataclass
class VFormat:
    index: int
    string: str
    tokens: List[Dict]
    stride: int = 0


@dataclass
class Stream:
    index: int
    count: int
    stride: int
    vfmt_index: int
    data: bytes
    field_a: int
    field_b: int
    pad: int


@dataclass
class IndexBuffer:
    index: int
    count: int
    fmt: bytes
    data: bytes


@dataclass
class Mesh:
    index: int
    tri_count: int
    vfmt_index: int
    stream_index: int
    index_index: int
    raw_fields: Tuple[int, ...]
    name: str = ""
    material_index: int = 0
    material_name: Optional[str] = None


@dataclass
class Moeg:
    index: int
    name: str
    material_index: int
    length: int
    raw: bytes


class Geom:
    def __init__(self, payload: bytes):
        self.payload = payload
        q = 0
        # --- VFMT table ---
        nv = struct.unpack_from("<I", payload, q)[0]; q += 4
        self.vfmts: List[VFormat] = []
        for i in range(nv):
            if payload[q:q + 4] != b"TMFV":
                raise ValueError(f"VFMT tag mismatch at 0x{q:x}")
            ln = struct.unpack_from("<I", payload, q + 4)[0]
            s = payload[q + 8:q + 8 + ln].decode("latin-1")
            q += 8 + ln
            if q < len(payload) and payload[q] == 0:
                q += 1
            self.vfmts.append(VFormat(i, s, parse_vfmt_string(s)))
        # --- vertex streams ---
        ns = struct.unpack_from("<I", payload, q)[0]; q += 4
        self.streams: List[Stream] = []
        for i in range(ns):
            if payload[q:q + 4] != b"MRTS":
                raise ValueError(f"STRM tag mismatch at 0x{q:x} (stream {i})")
            pad = payload[q + 4]
            a1, cnt, stride, vfi = struct.unpack_from("<IIII", payload, q + 5)
            ds = q + 21
            blob = payload[ds:ds + cnt * stride]
            self.streams.append(Stream(i, cnt, stride, vfi, blob, a1, 0, pad))
            if vfi < len(self.vfmts):
                self.vfmts[vfi].stride = stride
            q = ds + cnt * stride
        # --- index buffers ---
        ni = struct.unpack_from("<I", payload, q)[0]; q += 4
        self.indices: List[IndexBuffer] = []
        for i in range(ni):
            if payload[q:q + 4] != b"XDNI":
                raise ValueError(f"INDX tag mismatch at 0x{q:x} (index {i})")
            fl, cnt = struct.unpack_from("<II", payload, q + 5)
            fmt = payload[q + 13:q + 17]
            ds = q + 17
            if fmt == b"61DI":
                blob = payload[ds:ds + cnt * 2]
                q = ds + cnt * 2
            elif fmt == b"41DI":
                blob = payload[ds:ds + cnt * 4]
                q = ds + cnt * 4
            else:
                raise ValueError(f"unknown index format {fmt!r} at 0x{q:x}")
            self.indices.append(IndexBuffer(i, cnt, fmt, blob))
        # --- mesh descriptors ---
        nm = struct.unpack_from("<I", payload, q)[0]; q += 4
        self.meshes: List[Mesh] = []
        for i in range(nm):
            if payload[q:q + 4] != b"HSEM":
                raise ValueError(f"MESH tag mismatch at 0x{q:x} (mesh {i})")
            dw = struct.unpack_from("<11I", payload, q)
            # dw[5]=triangle count, dw[6]=vertex format index,
            # dw[9]=vertex stream index, dw[10]=index buffer index
            self.meshes.append(Mesh(i, dw[5], dw[6], dw[9], dw[10], dw))
            q += 44
        # --- MOEG (mesh object entries: name + material + damage/collision payload) ---
        self.moeg: List[Moeg] = []
        if q + 4 <= len(payload):
            nmo = struct.unpack_from("<I", payload, q)[0]; q += 4
            starts = [m.start() for m in re.finditer(b"MOEG", payload[q:])]
            starts = [q + s for s in starts]
            starts.append(len(payload))
            if len(starts) - 1 != nmo:
                raise ValueError(f"MOEG count mismatch: header {nmo}, found {len(starts)-1}")
            for i in range(nmo):
                rec = payload[starts[i]:starts[i + 1]]
                name_len = struct.unpack_from("<I", rec, 8)[0]
                name = rec[12:12 + name_len].decode("latin-1")
                # Fixed trailer: (u32 1, u32 self_index, u32 material_index), possibly
                # followed by a few zero padding bytes.  Search for it in the last 32 bytes.
                mat_idx = None
                for off in range(len(rec) - 12, max(11, len(rec) - 40), -4):
                    w0, w1, w2 = struct.unpack_from("<III", rec, off)
                    if w0 == 1 and w1 in (i, i + 1) and w2 < 4096:
                        mat_idx = w2
                        break
                if mat_idx is None:
                    mat_idx = struct.unpack_from("<I", rec, len(rec) - 4)[0]
                self.moeg.append(Moeg(i, name, mat_idx, len(rec), rec))
            q = len(payload)
        self.end_offset = q

    # -- vertex decoding --------------------------------------------------
    def decode_vertex(self, vfmt: VFormat, v: bytes) -> Dict:
        out = {"pos": (0.0, 0.0, 0.0), "normal": (0.0, 1.0, 0.0),
               "binormal": None, "uv": (0.0, 0.0), "uv2": None,
               "bones": None, "weights": None}
        uv_candidates = []
        for tok in vfmt.tokens:
            name = tok["name"]
            off = tok["offset"]
            typ = tok["type"]
            if not name:
                continue
            kind = name[0].lower()
            if kind == "p" and typ in ("4f16", "3f16", "2f16"):
                n = 4 if typ == "4f16" else (3 if typ == "3f16" else 2)
                vals = [read_half(v, off + 2 * k) for k in range(n)]
                if len(vals) == 2:
                    vals.append(0.0)
                out["pos"] = (vals[0], vals[1], vals[2])
            elif kind == "n" and typ == "3s10n":
                out["normal"] = read_packed_normal(struct.unpack_from("<I", v, off)[0])
            elif kind == "b" and typ == "3s10n":
                out["binormal"] = read_packed_normal(struct.unpack_from("<I", v, off)[0])
            elif kind in ("t",) and typ in ("2f16", "4f16"):
                n = 2 if typ == "2f16" else 4
                vals = [read_half(v, off + 2 * k) for k in range(n)]
                uv_candidates.append((vals[0], vals[1]))
                if n == 4:
                    uv_candidates.append((vals[2], vals[3]))
            elif kind == "i" and typ in ("4u8",):
                out["bones"] = tuple(v[off:off + 4])
            elif kind == "w" and typ in ("4u8", "4u8n"):
                out["weights"] = tuple(v[off:off + 4])
        if uv_candidates:
            out["uv"] = uv_candidates[0]
        if len(uv_candidates) > 1:
            out["uv2"] = uv_candidates[1]
        return out

    def mesh_vertices(self, mesh: Mesh) -> List[Dict]:
        st = self.streams[mesh.stream_index]
        vf = self.vfmts[mesh.vfmt_index]
        return [self.decode_vertex(vf, st.data[k * st.stride:(k + 1) * st.stride])
                for k in range(st.count)]

    def mesh_indices(self, mesh: Mesh) -> List[int]:
        ib = self.indices[mesh.index_index]
        if ib.fmt == b"61DI":
            return list(struct.unpack_from(f"<{ib.count}H", ib.data, 0))
        return list(struct.unpack_from(f"<{ib.count}I", ib.data, 0))

    def mesh_triangles(self, mesh: Mesh) -> List[Tuple[int, int, int]]:
        idx = self.mesh_indices(mesh)
        return [(idx[k], idx[k + 1], idx[k + 2]) for k in range(0, len(idx) - 2, 3)]

    def mesh_bbox(self, mesh: Mesh) -> Tuple[List[float], List[float]]:
        verts = self.mesh_vertices(mesh)
        if not verts:
            return [0, 0, 0], [0, 0, 0]
        mn = [min(v["pos"][k] for v in verts) for k in range(3)]
        mx = [max(v["pos"][k] for v in verts) for k in range(3)]
        return mn, mx


# ---------------------------------------------------------------------------
# SGRF scene graph
# ---------------------------------------------------------------------------
@dataclass
class SceneNode:
    index: int
    type: str
    name: str
    label: str
    unk6: bytes
    flag_raw: int
    matrix: Optional[List[float]] = None
    joints: List[str] = field(default_factory=list)
    lattice_items: List[str] = field(default_factory=list)
    lattice_dims: Optional[Tuple[int, ...]] = None
    tail: bytes = b""
    num_children: int = 0
    children: List[int] = field(default_factory=list)
    depth: int = 0

    @property
    def short_type(self) -> str:
        return self.type.replace("SGNode", "")


SG_LABEL_RE = re.compile(
    rb"\x0b\x00\x00\x00SGNode(?:Group|Joint)\x00|"
    rb"\x0f\x00\x00\x00SGNodeTransform\x00|"
    rb"\x10\x00\x00\x00SGNodeRenderable\x00|"
    rb"\x0d\x00\x00\x00SGNodeLattice\x00")


def parse_sgrf(payload: bytes) -> List[SceneNode]:
    starts = [m.start() for m in SG_LABEL_RE.finditer(payload)] + [len(payload)]
    nodes: List[SceneNode] = []
    for i in range(len(starts) - 1):
        a, b = starts[i], starts[i + 1]
        p = a
        ll = struct.unpack_from("<I", payload, p)[0]; p += 4
        label = payload[p:p + ll].decode("latin-1"); p += ll + 1
        A = struct.unpack_from("<I", payload, p)[0]; p += 4
        nl = struct.unpack_from("<I", payload, p)[0]; p += 4
        name = payload[p:p + nl].decode("latin-1"); p += nl + 1
        unk6 = payload[p:p + 6]; p += 6
        flag_raw = struct.unpack_from("<I", payload, p)[0]; p += 4
        tail = payload[p:b]
        node = SceneNode(i, label, name, label, unk6, flag_raw, tail=tail)
        if label == "SGNodeGroup":
            if len(tail) >= 4:
                node.num_children = struct.unpack_from("<I", tail, 0)[0]
        elif label == "SGNodeTransform":
            if len(tail) >= 72:
                node.matrix = list(struct.unpack_from("<16f", tail, 4))
                node.num_children = struct.unpack_from("<I", tail, 68)[0]
        elif label == "SGNodeJoint":
            if len(tail) >= 4:
                node.num_children = struct.unpack_from("<I", tail, len(tail) - 4)[0]
        elif label == "SGNodeLattice":
            if len(tail) >= 16:
                node.lattice_dims = struct.unpack_from("<3I", tail, 4)
            if len(tail) >= 4:
                node.num_children = struct.unpack_from("<I", tail, len(tail) - 4)[0]
        elif label == "SGNodeRenderable":
            q = 0
            if len(tail) >= 16:
                f0, f1, f2, nj = struct.unpack_from("<4I", tail, q); q += 16
                node.matrix = None
                for _ in range(nj):
                    l = struct.unpack_from("<I", tail, q)[0]; q += 4
                    node.joints.append(tail[q:q + l].decode("latin-1")); q += l + 1
                if f1 == 4 and q + 4 <= len(tail):
                    cnt = struct.unpack_from("<I", tail, q)[0]; q += 4
                    for _ in range(cnt):
                        # each item: u32 flag, u32 len, string
                        _flag = struct.unpack_from("<I", tail, q)[0]; q += 4
                        l = struct.unpack_from("<I", tail, q)[0]; q += 4
                        node.lattice_items.append(tail[q:q + l].decode("latin-1")); q += l + 1
                node.num_children = 0
        nodes.append(node)
    # Build tree from preorder child counts.
    pos = [0]

    def build(depth: int) -> Optional[int]:
        if pos[0] >= len(nodes):
            return None
        idx = pos[0]
        pos[0] += 1
        node = nodes[idx]
        node.depth = depth
        for _ in range(node.num_children):
            c = build(depth + 1)
            if c is not None:
                node.children.append(c)
        return idx

    build(0)
    if pos[0] != len(nodes):
        # Still return flat nodes; mark parse warning in tail? Just note via synthetic attribute.
        pass
    return nodes


# ---------------------------------------------------------------------------
# OBJ export
# ---------------------------------------------------------------------------
def obj_safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.\-|]+", "_", name) or "unnamed"


def mesh_matches_lod(name: str, lod: str) -> bool:
    if lod.upper() == "ALL":
        return True
    # allow substring of any '|'-separated token or prefix
    parts = name.split("|")
    for part in parts:
        if part.lower() == lod.lower():
            return True
    return name.lower().startswith(lod.lower() + "|")


def export_obj(rsf: RSFFile, out_obj: str, lod: str = "ALL", mtl_path: Optional[str] = None,
               write_mtl: bool = True, raw_v: bool = False, json_out: Optional[str] = None) -> Dict:
    if not rsf.geom:
        raise ValueError("RSF contains no GEOM chunk")
    g = rsf.geom
    used_mats: List[int] = []
    verts_out: List[str] = []
    vts_out: List[str] = []
    vns_out: List[str] = []
    faces_out: List[str] = []
    mesh_reports = []
    v_base = 0
    vt_base = 0
    vn_base = 0
    total_tris = 0
    total_verts_used = 0
    global_min = [1e30] * 3
    global_max = [-1e30] * 3
    for mesh in g.meshes:
        if not mesh_matches_lod(mesh.name, lod):
            continue
        verts = g.mesh_vertices(mesh)
        tris = g.mesh_triangles(mesh)
        if not verts or not tris:
            continue
        # Emit all vertices (some may be unused by indices; that's okay).
        for v in verts:
            x, y, z = v["pos"]
            verts_out.append(f"v {x:.6f} {y:.6f} {z:.6f}")
            u, w = v["uv"]
            if raw_v:
                vts_out.append(f"vt {u:.6f} {w:.6f}")
            else:
                # D3D UV origin is top-left; OBJ/Blender expects bottom-left
                vts_out.append(f"vt {u:.6f} {1.0 - w:.6f}")
            nx, ny, nz = v["normal"]
            vns_out.append(f"vn {nx:.6f} {ny:.6f} {nz:.6f}")
            for k in range(3):
                global_min[k] = min(global_min[k], v["pos"][k])
                global_max[k] = max(global_max[k], v["pos"][k])
        gname = obj_safe_name(mesh.name)
        mat_name = obj_safe_name(mesh.material_name or f"mat{mesh.material_index}")
        faces_out.append(f"g {gname}")
        faces_out.append(f"usemtl {mat_name}")
        if mesh.material_index not in used_mats:
            used_mats.append(mesh.material_index)
        for (a, b, c) in tris:
            faces_out.append(
                f"f {v_base + a + 1}/{vt_base + a + 1}/{vn_base + a + 1} "
                f"{v_base + b + 1}/{vt_base + b + 1}/{vn_base + b + 1} "
                f"{v_base + c + 1}/{vt_base + c + 1}/{vn_base + c + 1}")
        mn = [min(v["pos"][k] for v in verts) for k in range(3)]
        mx = [max(v["pos"][k] for v in verts) for k in range(3)]
        mesh_reports.append({
            "index": mesh.index, "name": mesh.name, "material_index": mesh.material_index,
            "material": mesh.material_name, "vfmt": mesh.vfmt_index, "stream": mesh.stream_index,
            "index_buffer": mesh.index_index, "vertices": len(verts), "triangles": len(tris),
            "bbox_min": [round(x, 4) for x in mn], "bbox_max": [round(x, 4) for x in mx],
        })
        v_base += len(verts)
        vt_base += len(verts)
        vn_base += len(verts)
        total_tris += len(tris)
        total_verts_used += len(verts)

    os.makedirs(os.path.dirname(os.path.abspath(out_obj)), exist_ok=True)
    mtl_file_name = None
    if write_mtl:
        if mtl_path is None:
            mtl_path = os.path.splitext(out_obj)[0] + ".mtl"
        mtl_file_name = os.path.basename(mtl_path)
        write_mtl_file(rsf, used_mats, mtl_path)
    lines = [f"# Converted from {rsf.info.get('source', 'unknown.rsf')} by tools/nascar09/rsf.py",
             f"# meshes exported: {len(mesh_reports)} triangles: {total_tris} vertices: {total_verts_used}"]
    if mtl_file_name:
        lines.append(f"mtllib {mtl_file_name}")
    lines += verts_out + vts_out + vns_out + faces_out
    with open(out_obj, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    report = {
        "source": rsf.info.get("source"), "lod_filter": lod,
        "obj": os.path.abspath(out_obj), "mtl": os.path.abspath(mtl_path) if mtl_path else None,
        "meshes": mesh_reports,
        "totals": {"meshes": len(mesh_reports), "vertices": total_verts_used, "triangles": total_tris},
        "bbox_min": [round(x, 4) for x in global_min], "bbox_max": [round(x, 4) for x in global_max],
    }
    if json_out:
        with open(json_out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
    return report


def write_mtl_file(rsf: RSFFile, used_mats: List[int], mtl_path: str) -> None:
    lines = ["# Materials extracted from RSF MATL/TEXT/SHDR chunks"]
    for mi in used_mats:
        if not (0 <= mi < len(rsf.materials)):
            continue
        mat = rsf.materials[mi]
        mname = obj_safe_name(mat["name"])
        lines.append(f"newmtl {mname}")
        lines.append("# shader: " + str(mat.get("shader")))
        # color from vec3 specColor if present, else neutral
        kd = (0.8, 0.8, 0.8)
        map_kd = None
        for prop in mat["props"]:
            for sub in prop["subs"]:
                if sub["kind"] == "vec3" and "Color" in sub["name"]:
                    kd = tuple(sub["value"])
                if sub["kind"] == "texture" and map_kd is None and sub["name"] in (
                        "colorTexture", "colorPaintTexture", "carStringOfPearls"):
                    map_kd = sub.get("texture_file")
        lines.append(f"Kd {kd[0]:.4f} {kd[1]:.4f} {kd[2]:.4f}")
        lines.append("Ks 0.2 0.2 0.2")
        lines.append("d 1.0")
        lines.append("illum 2")
        if map_kd:
            # texture file lives next to the OBJ as exported PNG (not extracted here)
            lines.append(f"map_Kd {os.path.splitext(map_kd)[0]}.png")
        lines.append("")
    with open(mtl_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")


# ---------------------------------------------------------------------------
# Injection feasibility report
# ---------------------------------------------------------------------------
def injection_report(rsf: RSFFile, custom_obj: Optional[str] = None) -> str:
    lines = []
    g = rsf.geom
    lines.append("=== RSF custom-mesh injection assessment ===")
    if not g:
        return "no GEOM chunk"
    max_vertices = max(s.count for s in g.streams)
    max_tris = max(m.tri_count for m in g.meshes)
    lines.append(f"Meshes: {len(g.meshes)}  vertex streams: {len(g.streams)}  index buffers: {len(g.indices)}")
    lines.append(f"Total vertices: {sum(s.count for s in g.streams)}  total triangles: {sum(m.tri_count for m in g.meshes)}")
    lines.append(f"Largest vertex count per stream: {max_vertices} (uint16 index buffers -> hard limit 65535)")
    lines.append(f"Largest triangle count per mesh: {max_tris}")
    lines.append("Vertex formats (VFMT):")
    for vf in g.vfmts:
        nstreams = sum(1 for s in g.streams if s.vfmt_index == vf.index)
        lines.append(f"  [{vf.index}] stride={vf.stride:2d} streams={nstreams:3d}  {vf.string}")
    lines.append("Index buffer format: all ID16 = uint16 triangle list (3 indices per triangle)")
    lines.append("Mesh descriptor fields (44 bytes each): tri_count@+20, vfmt_idx@+24, "
                 "stream_idx@+36, index_buf_idx@+40")
    lines.append("Mesh name + material binding: MOEG entries (name, trailer (1, self_idx, material_idx))")
    lines.append("Scene graph: renderables reference meshes by shared MOEG name; positions are stored "
                 "in car space (no skinning needed for static export)")
    names = [m.name for m in g.meshes]
    from collections import Counter
    lods = Counter(n.split('|')[0] for n in names)
    lines.append("LOD groups: " + ", ".join(f"{k}={v}" for k, v in lods.items()))
    if rsf.scene:
        blends = [n.name for n in rsf.scene if n.name.startswith("blendshape_group")]
        lines.append(f"Damage/morph scene nodes: {len(blends)} blendshape groups; "
                     f"joints={sum(1 for n in rsf.scene if n.type == 'SGNodeJoint')}; "
                     f"lattices={sum(1 for n in rsf.scene if n.type == 'SGNodeLattice')}")
    lines.append("")
    lines.append("Rebuilt-file feasibility:")
    lines.append("  * RSF is a flat sequence of self-sized chunks; GEOM owns all vertex/index buffers,")
    lines.append("    mesh descriptors and MOEG name/material entries. No absolute file offsets exist.")
    lines.append("  * Replacing an existing mesh in place (same vertex count/stride/tri count) needs")
    lines.append("    zero structural changes (drop-in bytes).")
    lines.append("  * Changing vertex/triangle counts requires rewriting that stream / index buffer")
    lines.append("    count fields, the mesh tri_count, and the enclosing GEOM chunk size (+ any following")
    lines.append("    chunk offsets are implicit so they simply move). SGRF does not store mesh indices,")
    lines.append("    only names, so the MOEG name must match an existing SGNodeRenderable name for the")
    lines.append("    part to appear (or the node transform must be added).")
    lines.append("  * Adding new geometry: append/replace stream + index buffer + mesh + MOEG entry;")
    lines.append("    duplicate an SGNodeRenderable (and parent transform) or reuse a part name.")
    lines.append("  * Vertex formats are fixed strings; use p 4f16, n 3s10n, t 2f16/4f16 to stay compatible")
    lines.append("    with template formats 2/3 (20/16 bytes). All coordinates are in metres, Y-up, Z along")
    lines.append("    the car; x in [-1.08,1.07], y in [-0.02,1.38], z in [-2.73,2.54].")
    lines.append("  * Materials: per-mesh METL index in MOEG trailer; texture names resolve via MATL xet")
    lines.append("    entries -> TEXT array -> .dds file path. Textures are external XPR2 files in the AST.")
    if custom_obj:
        v_count = 0
        f_count = 0
        mn = [1e30] * 3
        mx = [-1e30] * 3
        with open(custom_obj, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.startswith("v "):
                    parts = line.split()
                    if len(parts) >= 4:
                        xyz = [float(parts[1]), float(parts[2]), float(parts[3])]
                        v_count += 1
                        for k in range(3):
                            mn[k] = min(mn[k], xyz[k]); mx[k] = max(mx[k], xyz[k])
                elif line.startswith("f "):
                    f_count += 1
        lines.append("")
        lines.append(f"Custom OBJ: {custom_obj}")
        lines.append(f"  vertices={v_count} faces={f_count}")
        if v_count:
            lines.append(f"  bbox min={[round(x,3) for x in mn]} max={[round(x,3) for x in mx]} "
                         f"size={[round(mx[k]-mn[k],3) for k in range(3)]}")
            lines.append("  required: scale/translate to car space, triangulate, split into <=65535-vertex "
                         "meshes, encode with a compatible VFMT, assign material index + MOEG/SGRF name")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="EA Tiburon RSF model tool")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_info = sub.add_parser("info"); p_info.add_argument("rsf")
    p_mat = sub.add_parser("materials"); p_mat.add_argument("rsf")
    p_tree = sub.add_parser("tree"); p_tree.add_argument("rsf")
    p_obj = sub.add_parser("obj")
    p_obj.add_argument("rsf"); p_obj.add_argument("out_obj")
    p_obj.add_argument("--lod", default="ALL", help="ALL or e.g. LOD_12000 / LOD_4000 / LOD_1000")
    p_obj.add_argument("--mtl", default=None)
    p_obj.add_argument("--no-mtl", action="store_true")
    p_obj.add_argument("--raw-v", action="store_true", help="do not flip V coordinate")
    p_obj.add_argument("--json", default=None)
    p_rb = sub.add_parser("rebuild"); p_rb.add_argument("rsf"); p_rb.add_argument("out")
    p_inj = sub.add_parser("inject-analysis")
    p_inj.add_argument("rsf"); p_inj.add_argument("custom_obj", nargs="?")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "tree":
            with open(args.rsf, "rb") as fh:
                r = RSFFile(fh.read())
            if not r.scene:
                print("no SGRF chunk")
            else:
                def show(i, d=0):
                    n = r.scene[i]
                    extra = ""
                    if n.matrix is not None and n.type == "SGNodeTransform":
                        extra = f" matrix=[{', '.join(f'{x:.3f}' for x in n.matrix)}]"
                    print("  " * d + f"{n.short_type} {n.name!r}{extra}")
                    for c in n.children:
                        show(c, d + 1)
                show(0)
            return 0
        with open(args.rsf, "rb") as fh:
            data = fh.read()
        rsf = RSFFile(data)
        if args.cmd == "info":
            print(rsf.summary())
        elif args.cmd == "materials":
            for t in rsf.textures:
                print(f"TEXT[{rsf.textures.index(t):2d}] {t['name']} -> {t['path']}")
            for i, s in enumerate(rsf.shaders):
                print(f"SHDR[{i}] {s['file']}  ({s['path']})")
            for m in rsf.materials:
                texs = []
                vals = []
                for prop in m["props"]:
                    for sub in prop["subs"]:
                        if sub["kind"] == "texture":
                            texs.append(f"{sub['name']}->tex{sub['index']}({sub.get('texture')})")
                        else:
                            vals.append(f"{sub['name']}={sub['value']}")
                print(f"MATL[{m['index']:2d}] id={m['id']} {m['name']!r} shader={m['shader']} "
                      f"prop={m['props'][0]['name'] if m['props'] else '?'} "
                      f"textures=[{', '.join(texs)}] params=[{', '.join(vals)}]")
        elif args.cmd == "obj":
            rep = export_obj(rsf, args.out_obj, lod=args.lod, mtl_path=args.mtl,
                             write_mtl=not args.no_mtl, raw_v=args.raw_v, json_out=args.json)
            print(f"wrote {args.out_obj}: {rep['totals']} bbox min={rep['bbox_min']} max={rep['bbox_max']}")
        elif args.cmd == "rebuild":
            blob = rsf.rebuild()
            with open(args.out, "wb") as fh:
                fh.write(blob)
            same = blob == data
            print(f"wrote {args.out} ({len(blob)} bytes) byte_identical={same}")
            # reparse sanity
            RSFFile(blob)
        elif args.cmd == "inject-analysis":
            print(injection_report(rsf, args.custom_obj))
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
