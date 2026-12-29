"""Parser and OBJ/MTL exporter for Papyrus NR2003 .3do object streams.

The .3do / .ptf "typed object stream" format (Papyrus RTS Archive) is a
depth-first serialization of an object graph:

    u32 object_handle            (0 = null, already-seen = back-reference)
    [if new object]
    u32 class_handle             (already-seen = back-reference)
    [if new class]
    lp_string class_name         (u32 byte count incl. NUL + bytes)
    <descriptor body>

Descriptor bodies start with a common header (u32 version, u32 name_length,
name bytes) followed by class-specific fields.  All numbers are
little-endian and unaligned.  See docs/nr2003_pcrs2006_analysis.md.

This module implements a complete reader for the scene-graph, geometry,
material and light descriptor classes used by car 3DO files, plus an
exporter that flattens a selected subtree/state to Wavefront OBJ + MTL.
"""

from __future__ import annotations

import json
import math
import re
import struct
import sys
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Reader primitives
# ---------------------------------------------------------------------------

class Reader:
    def __init__(self, data: bytes, pos: int = 0):
        self.data = data
        self.pos = pos

    def need(self, n: int) -> None:
        if self.pos + n > len(self.data):
            raise ValueError(
                f"unexpected EOF at 0x{self.pos:x} (need {n} bytes, "
                f"file length {len(self.data)})"
            )

    def u8(self) -> int:
        self.need(1)
        v = self.data[self.pos]
        self.pos += 1
        return v

    def u32(self) -> int:
        self.need(4)
        v = struct.unpack_from("<I", self.data, self.pos)[0]
        self.pos += 4
        return v

    def i32(self) -> int:
        self.need(4)
        v = struct.unpack_from("<i", self.data, self.pos)[0]
        self.pos += 4
        return v

    def f32(self) -> float:
        self.need(4)
        v = struct.unpack_from("<f", self.data, self.pos)[0]
        self.pos += 4
        return v

    def f64(self) -> float:
        self.need(8)
        v = struct.unpack_from("<d", self.data, self.pos)[0]
        self.pos += 8
        return v

    def f64n(self, n: int) -> List[float]:
        self.need(8 * n)
        vals = list(struct.unpack_from(f"<{n}d", self.data, self.pos))
        self.pos += 8 * n
        return vals

    def f32n(self, n: int) -> List[float]:
        self.need(4 * n)
        vals = list(struct.unpack_from(f"<{n}f", self.data, self.pos))
        self.pos += 4 * n
        return vals

    def u32n(self, n: int) -> List[int]:
        self.need(4 * n)
        vals = list(struct.unpack_from(f"<{n}I", self.data, self.pos))
        self.pos += 4 * n
        return vals

    def raw(self, n: int) -> bytes:
        self.need(n)
        v = self.data[self.pos:self.pos + n]
        self.pos += n
        return v

    def lp_string(self) -> str:
        n = self.u32()
        if n == 0:
            return ""
        if n > 1 << 20:
            raise ValueError(f"implausible string length {n} at 0x{self.pos - 4:x}")
        raw = self.raw(n)
        raw = raw.rstrip(b"\x00")
        return raw.decode("latin-1")

    def channel_doubles(self, expected: int) -> List[float]:
        """Read a sized f64 channel: u32 byte size (0 or expected*8) + data."""
        size = self.u32()
        if size == 0:
            return []
        if size != expected * 8:
            raise ValueError(
                f"channel size {size} != expected {expected * 8} at 0x{self.pos - 4:x}"
            )
        return self.f64n(expected)


# ---------------------------------------------------------------------------
# Object model
# ---------------------------------------------------------------------------

class Obj:
    __slots__ = ("handle", "cls", "fields")

    def __init__(self, handle: int, cls: str):
        self.handle = handle
        self.cls = cls
        self.fields: Dict[str, Any] = {}

    def __getattr__(self, name: str) -> Any:
        try:
            return self.fields[name]
        except KeyError:
            raise AttributeError(f"{self.cls}#{self.handle} has no field {name!r}")

    def get(self, name: str, default: Any = None) -> Any:
        return self.fields.get(name, default)

    def __repr__(self) -> str:
        nm = self.fields.get("name") or self.fields.get("state_name") or ""
        return f"<{self.cls}#{self.handle} {nm!r}>"


# Descriptor common header: version, name_length, name[name_length]
def _read_desc_header(r: Reader, o: Obj) -> None:
    o.fields["version"] = r.u32()
    n = r.u32()
    if n:
        raw = r.raw(n)
        o.fields["name"] = raw.rstrip(b"\x00").decode("latin-1")
    else:
        o.fields["name"] = ""


def _channels(r: Reader, expected: int, count: int) -> List[List[float]]:
    return [r.channel_doubles(expected) for _ in range(count)]


# ---------------------------------------------------------------------------
# Per-class body readers
# ---------------------------------------------------------------------------

def _body_Empty(r, o, ar):
    pass


def _body_Node(r, o, ar):
    o.fields["magic"] = r.u32()


def _body_Group(r, o, ar):
    o.fields["flag_a"] = r.u32()
    o.fields["flag_b"] = r.u32()
    o.fields["bbox"] = r.f64n(6)
    o.fields["magic"] = r.u32()
    n = r.u32()
    alloc = r.u32()
    if alloc != n * 4:
        raise ValueError(f"Group alloc {alloc} != {n * 4}")
    o.fields["children"] = [ar.read_object() for _ in range(n)]


def _body_LodSwitch(r, o, ar):
    o.fields["flag_a"] = r.u32()
    o.fields["flag_b"] = r.u32()
    o.fields["bbox"] = r.f64n(6)
    magic = r.u32()
    o.fields["magic"] = magic
    n = r.u32()
    o.fields["level_count"] = n
    o.fields["center"] = r.f64n(3)
    if magic > 1:
        o.fields["enabled"] = r.u8()
    if r.u32() != n * 8:
        raise ValueError("LodSwitch distance alloc mismatch")
    o.fields["distances"] = r.f64n(n)
    if r.u32() != n * 4:
        raise ValueError("LodSwitch child alloc mismatch")
    o.fields["children"] = [ar.read_object() for _ in range(n)]


def _body_StateSwitch(r, o, ar):
    o.fields["flag_a"] = r.u32()
    o.fields["flag_b"] = r.u32()
    o.fields["bbox"] = r.f64n(6)
    magic = r.u32()
    o.fields["magic"] = magic
    o.fields["state_name"] = r.lp_string()
    if magic >= 2:
        o.fields["enabled"] = r.u8()
    n = r.u32()
    o.fields["state_count"] = n
    o.fields["default_state"] = r.f64()
    alloc = r.u32()
    if alloc != (n + 1) * 8:
        raise ValueError(f"StateSwitch values alloc {alloc} != {(n + 1) * 8}")
    o.fields["state_values"] = r.f64n(n + 1)
    alloc = r.u32()
    if alloc != n * 4:
        raise ValueError(f"StateSwitch child alloc {alloc} != {n * 4}")
    o.fields["children"] = [ar.read_object() for _ in range(n)]


def _body_GroupingNode(r, o, ar):
    o.fields["flag_a"] = r.u32()
    o.fields["flag_b"] = r.u32()
    o.fields["bbox"] = r.f64n(6)
    magic = r.u32()
    o.fields["magic"] = magic
    n = r.u32()
    o.fields["child_count"] = n
    o.fields["center"] = r.f64n(3)
    if magic > 1:
        o.fields["enabled"] = r.u8()
    if r.u32() != n * 8:
        raise ValueError("GroupingNode distances alloc mismatch")
    o.fields["distances"] = r.f64n(n)
    if r.u32() != n * 4:
        raise ValueError("GroupingNode child alloc mismatch")
    o.fields["children"] = [ar.read_object() for _ in range(n)]


def _body_Transform(r, o, ar):
    o.fields["flag_a"] = r.u32()
    o.fields["flag_b"] = r.u32()
    o.fields["bbox"] = r.f64n(6)
    o.fields["magic"] = r.u32()
    o.fields["translation"] = r.f64n(3)
    o.fields["rotation"] = r.f64n(3)
    o.fields["child"] = ar.read_object()


def _body_AnimatedTransform(r, o, ar):
    _body_Transform(r, o, ar)
    r.u32()  # animation magic
    o.fields["channel_name"] = r.lp_string()
    n = r.u32()
    o.fields["key_count"] = n
    alloc = r.u32()
    if alloc != n * 32:
        raise ValueError("AnimatedTransform key alloc mismatch")
    o.fields["keys_raw"] = r.raw(n * 32)


def _body_Billboard(r, o, ar):
    o.fields["flag_a"] = r.u32()
    o.fields["flag_b"] = r.u32()
    o.fields["bbox"] = r.f64n(6)
    o.fields["magic"] = r.u32()
    o.fields["pivot"] = r.f64n(3)
    o.fields["axis"] = r.f64n(3)
    o.fields["child"] = ar.read_object()


def _body_SelfLighting(r, o, ar):
    o.fields["flag_a"] = r.u32()
    o.fields["flag_b"] = r.u32()
    o.fields["bbox"] = r.f64n(6)
    o.fields["magic"] = r.u32()
    o.fields["diffuse_set"] = r.u8()
    o.fields["specular_set"] = r.u8()
    o.fields["ambient_set"] = r.u8()
    o.fields["diffuse"] = r.f64n(3)
    o.fields["specular"] = r.f64n(3)
    o.fields["ambient"] = r.f64n(3)
    o.fields["child"] = ar.read_object()


def _body_AppNode(r, o, ar):
    o.fields["flag_a"] = r.u32()
    o.fields["flag_b"] = r.u32()
    o.fields["bbox"] = r.f64n(6)
    o.fields["magic"] = r.u32()
    o.fields["application_id"] = r.u32()
    n = r.u32()
    o.fields["data"] = r.raw(n)
    o.fields["child"] = ar.read_object()


def _body_Portal(r, o, ar):
    o.fields["node_magic"] = r.u32()
    o.fields["magic"] = r.u32()
    o.fields["target"] = ar.read_object()
    n = r.u32()
    if r.u32() != n * 4:
        raise ValueError("Portal alloc mismatch")
    o.fields["indices"] = r.u32n(n)


def _body_Geometry(r, o, ar):
    o.fields["magic"] = r.u32()
    o.fields["vertex_list"] = ar.read_object()
    o.fields["primitive"] = ar.read_object()


def _body_Shape(r, o, ar):
    o.fields["node_magic"] = r.u32()
    o.fields["magic"] = r.u32()
    o.fields["appearance"] = ar.read_object()
    o.fields["geometry"] = ar.read_object()


def _body_IndexedPrimitive(r, o, ar):
    o.fields["flag_a"] = r.u32()
    o.fields["next_primitive"] = ar.read_object()
    o.fields["magic"] = r.u32()
    n = r.u32()
    o.fields["index_count"] = n
    alloc = r.u32()
    if alloc != n * 4:
        raise ValueError(f"{o.cls}: index alloc {alloc} != {n * 4}")
    o.fields["indices"] = r.u32n(n)


def _body_PlainVertexList(r, o, ar):
    o.fields["type_code"] = r.u32()
    o.fields["flag"] = r.u32()
    n = r.i32()
    if n < 0:
        raise ValueError(f"PlainVertexList negative vertex count {n}")
    o.fields["vertex_count"] = n
    base = [r.channel_doubles(n) for _ in range(7)]
    o.fields["base_channels"] = base
    attr_magic = r.u32()
    if attr_magic > 3:
        raise ValueError(f"PlainVertexList attr_magic {attr_magic}")
    o.fields["attr_magic"] = attr_magic
    o.fields["attributes"] = [r.channel_doubles(n) for _ in range(24)]


def _body_TextureCoords(r, o, ar):
    o.fields["magic"] = r.u32()
    n = r.u32()
    o.fields["vertex_count"] = n
    attr_magic = r.u32()
    o.fields["attr_magic"] = attr_magic
    ch: List[List[float]] = [[] for _ in range(24)]
    for i in range(4):
        ch[i] = r.channel_doubles(n)
    if attr_magic > 2:
        for i in range(4, 8):
            ch[i] = r.channel_doubles(n)
    for i in range(8, 24):
        ch[i] = r.channel_doubles(n)
    o.fields["channels"] = ch


def _read_pvl_trailer(r, n, o):
    magic = r.u32()
    if magic > 3:
        raise ValueError(f"pvl trailer magic {magic}")
    count = 24 if magic > 2 else 20
    o.fields["trailer_magic"] = magic
    o.fields["trailer_channels"] = [r.channel_doubles(n) for _ in range(count)]


def _body_MorphVertexList(r, o, ar):
    o.fields["node_magic"] = r.u32()
    o.fields["magic"] = r.u32()
    maxv = r.u32()
    o.fields["max_vertex_count"] = maxv
    nf = r.u32()
    o.fields["frame_count"] = nf
    group_sizes = (4, 3, 4, 4, 4, 4, 4, 4)
    channels: List[List[List[float]]] = []
    for gs in group_sizes:
        for _ in range(gs):
            r.u32()  # per-channel frame pointer alloc (nf*4)
        group_channels = [[None] * nf for _ in range(gs)]
        for frame in range(nf):
            for c in range(gs):
                group_channels[c][frame] = r.channel_doubles(maxv)
        channels.extend(group_channels)
    o.fields["channels"] = channels


def _body_LodMorph(r, o, ar):
    _body_MorphVertexList(r, o, ar)
    o.fields["lod_magic"] = r.u32()
    o.fields["lod_values"] = r.channel_doubles(o.fields["frame_count"])


def _body_StateMorph(r, o, ar):
    _body_MorphVertexList(r, o, ar)
    o.fields["state_magic"] = r.u32()
    o.fields["state_values"] = r.channel_doubles(o.fields["frame_count"])


def _body_RegionMorph(r, o, ar):
    o.fields["node_magic"] = r.u32()
    o.fields["magic"] = r.u32()
    n = r.u32()
    o.fields["vertex_count"] = n
    o.fields["channels"] = [r.channel_doubles(n) for _ in range(8)]
    _read_pvl_trailer(r, n, o)
    nr = r.u32()
    o.fields["region_count"] = nr
    regions = []
    for _ in range(nr):
        rec = {}
        rec["name"] = r.lp_string()
        rec["a"] = r.u32()
        rec["b"] = r.u32()
        rn = r.u32()
        rec["vertex_count"] = rn
        rec["channels"] = [r.channel_doubles(rn) for _ in range(8)]
        size = r.u32()
        if size != rn * 4:
            raise ValueError("RegionMorph indices alloc mismatch")
        rec["indices"] = r.u32n(rn)
        regions.append(rec)
    o.fields["regions"] = regions


def _body_SpanningVertexList(r, o, ar):
    o.fields["node_magic"] = r.u32()
    o.fields["magic"] = r.u32()
    maxv = r.u32()
    o.fields["max_vertex_count"] = maxv
    nobj = r.u32()
    o.fields["object_count"] = nobj
    if r.u32() != nobj * 4:
        raise ValueError("SpanningVertexList object alloc mismatch")
    o.fields["objects"] = [ar.read_object() for _ in range(nobj)]
    if r.u32() != nobj * 4:
        raise ValueError("SpanningVertexList chanA alloc mismatch")
    ca = [r.channel_doubles(maxv) for _ in range(nobj)]
    cb = [[None] * nobj for _ in range(4)]
    for c in range(4):
        if r.u32() != nobj * 4:
            raise ValueError("SpanningVertexList chanB alloc mismatch")
        cb[c] = [None] * nobj
    for i in range(nobj):
        for c in range(4):
            cb[c][i] = r.channel_doubles(maxv)
    cc = [[None] * nobj for _ in range(3)]
    for c in range(3):
        if r.u32() != nobj * 4:
            raise ValueError("SpanningVertexList chanC alloc mismatch")
        cc[c] = [None] * nobj
    for i in range(nobj):
        for c in range(3):
            cc[c][i] = r.channel_doubles(maxv)
    _read_pvl_trailer(r, maxv, o)
    o.fields["channels_a"] = ca
    o.fields["channels_b"] = cb
    o.fields["channels_c"] = cc


def _body_ProgressiveModification(r, o, ar):
    o.fields["change_vertices"] = r.i32()
    o.fields["modified_vertices"] = r.i32()
    o.fields["change_triangles"] = r.i32()
    o.fields["modified_triangles"] = r.i32()


def _body_ProgressiveMesh(r, o, ar):
    o.fields["node_magic"] = r.u32()
    o.fields["magic"] = r.u32()
    o.fields["sources"] = [ar.read_object() for _ in range(3)]
    o.fields["base_vertex_count"] = r.u32()
    o.fields["base_triangle_count"] = r.u32()
    n = r.u32()
    o.fields["modification_count"] = n
    if r.u32() != n * 4:
        raise ValueError("ProgressiveMesh modification alloc mismatch")
    o.fields["modifications"] = [ar.read_object() for _ in range(n)]


def _body_BiCubicPatch(r, o, ar):
    o.fields["primitive_magic"] = r.u32()
    o.fields["next_primitive"] = ar.read_object()
    o.fields["magic"] = r.u32()
    o.fields["scalar_grid"] = r.f32n(16)
    o.fields["parameters"] = r.f64n(2)
    o.fields["vector_a"] = r.f32n(4)
    o.fields["vector_b"] = r.f32n(4)


def _body_Texture(r, o, ar):
    magic = r.u32()
    o.fields["magic"] = magic
    o.fields["texture_name"] = r.lp_string()
    if magic >= 2:
        o.fields["flags"] = r.u8()


def _body_Appearance(r, o, ar):
    magic = r.u32()
    o.fields["magic"] = magic
    slots = [ar.read_object() for _ in range(6)]
    if magic >= 2:
        slots.append(ar.read_object())
    o.fields["texture_slots"] = slots
    o.fields["ambient"] = r.f64n(3)
    o.fields["diffuse"] = r.f64n(3)
    o.fields["specular"] = r.f64n(3)
    o.fields["shininess"] = r.f64()
    o.fields["reflectivity"] = r.f64()
    o.fields["opacity"] = r.f64()
    o.fields["environment_index"] = r.f32()


def _body_PointLight(r, o, ar):
    o.fields["node_magic"] = r.u32()
    magic = r.u32()
    o.fields["magic"] = magic
    if magic >= 2:
        o.fields["radius_squared"] = r.f64()
    if magic < 3:
        o.fields["legacy_color"] = r.f64n(4)
        o.fields["diffuse_scale"] = r.f64()
        o.fields["ambient_scale"] = r.f64()
    else:
        o.fields["diffuse"] = r.f32n(3)
        o.fields["ambient"] = r.f32n(3)
    o.fields["position"] = r.f64n(3)


def _body_InfiniteLight(r, o, ar):
    o.fields["node_magic"] = r.u32()
    magic = r.u32()
    o.fields["magic"] = magic
    if magic < 2:
        o.fields["legacy_color"] = r.f64n(4)
        o.fields["diffuse_scale"] = r.f64()
        o.fields["ambient_scale"] = r.f64()
    else:
        o.fields["diffuse"] = r.f32n(3)
        o.fields["ambient"] = r.f32n(3)
    o.fields["axis"] = r.f64n(3)


def _body_Empty_header_only(r, o, ar):
    pass


# Track-only descriptors (parsed so the same reader handles .ptf files).

def _read_ref_group(r, ar, with_alloc=True):
    n = r.u32()
    if n == 0:
        return []
    if with_alloc:
        if r.u32() != n * 4:
            raise ValueError("ref group alloc mismatch")
    return [ar.read_object() for _ in range(n)]


def _body_TSO(r, o, ar):
    magic = r.u32()
    o.fields["magic"] = magic
    o.fields["name_a"] = r.lp_string()
    if magic >= 2:
        o.fields["name_b"] = r.lp_string()
    if magic >= 3:
        o.fields["flag"] = r.u8()


def _body_TSOReference(r, o, ar):
    magic = r.u32()
    o.fields["magic"] = magic
    o.fields["transform"] = r.f64n(6)
    o.fields["child"] = ar.read_object()
    if magic == 1:
        return
    if magic >= 4:
        o.fields["conditional_flag"] = r.u32()
    has_extra = r.u8()
    o.fields["has_extra"] = has_extra
    if magic < 5 or has_extra == 0:
        o.fields["inline_payload"] = r.raw(44)
    if magic != 2:
        n = r.u32()
        o.fields["extra_count"] = n
        if n:
            o.fields["extra_records"] = r.raw(n * 40)
    if magic >= 6:
        o.fields["name"] = r.lp_string()


def _body_TextureCoords_dummy(r, o, ar):
    raise ValueError("unreachable")


# ---------------------------------------------------------------------------
# Archive
# ---------------------------------------------------------------------------

class Archive:
    """Parsed typed-object stream (.3do / .ptf)."""

    def __init__(self, data: bytes):
        self.data = data
        self.r = Reader(data)
        self.class_by_handle: Dict[int, str] = {}
        self.obj_by_handle: Dict[int, Obj] = {}
        self.objects: "OrderedDict[int, Obj]" = OrderedDict()
        self.root: Optional[Obj] = None
        self.objects_list: List[Obj] = []
        self._read_stream()

    # object framing ------------------------------------------------------
    def _resolve_class(self, handle: int) -> str:
        if handle == 0:
            raise ValueError(f"class handle 0 at 0x{self.r.pos - 4:x}")
        cls = self.class_by_handle.get(handle)
        if cls is not None:
            return cls
        name = self.r.lp_string()
        self.class_by_handle[handle] = name
        return name

    def read_object(self) -> Optional[Obj]:
        start = self.r.pos
        handle = self.r.u32()
        if handle == 0:
            return None
        existing = self.obj_by_handle.get(handle)
        if existing is not None:
            return existing
        class_handle = self.r.u32()
        cls = self._resolve_class(class_handle)
        obj = Obj(handle, cls)
        # register before reading the body so cycles/back-refs work
        self.obj_by_handle[handle] = obj
        self.objects[handle] = obj
        self.objects_list.append(obj)
        handler = _DISPATCH.get(cls)
        if handler is None:
            raise ValueError(
                f"unsupported class {cls!r} at 0x{start:x} (handle {handle})"
            )
        _read_desc_header(self.r, obj)
        handler(self.r, obj, self)
        obj.fields["_offset"] = start
        obj.fields["_end"] = self.r.pos
        return obj

    def _read_stream(self) -> None:
        self.root = self.read_object()
        if self.r.pos != len(self.data):
            raise ValueError(
                f"parsed {self.r.pos} of {len(self.data)} bytes "
                f"(stopped at 0x{self.r.pos:x})"
            )


_DISPATCH = {
    "EmptyDescriptor": _body_Empty,
    "NodeDescriptor": _body_Node,
    "ChildNodeDescriptor": _body_Node,
    "VertexListDescriptor": _body_Node,
    "GroupDescriptor": _body_Group,
    "LodSwitchDescriptor": _body_LodSwitch,
    "StateSwitchDescriptor": _body_StateSwitch,
    "GroupingNodeDescriptor": _body_GroupingNode,
    "TransformDescriptor": _body_Transform,
    "AnimatedTransformDescriptor": _body_AnimatedTransform,
    "BillboardDescriptor": _body_Billboard,
    "SelfLightingDescriptor": _body_SelfLighting,
    "AppNodeDescriptor": _body_AppNode,
    "PortalDescriptor": _body_Portal,
    "GeometryDescriptor": _body_Geometry,
    "ShapeDescriptor": _body_Shape,
    "TriListDescriptor": _body_IndexedPrimitive,
    "TriStripDescriptor": _body_IndexedPrimitive,
    "TriFanDescriptor": _body_IndexedPrimitive,
    "PlainVertexListDescriptor": _body_PlainVertexList,
    "TextureCoordsDescriptor": _body_TextureCoords,
    "MorphVertexListDescriptor": _body_MorphVertexList,
    "LodMorphVertexListDescriptor": _body_LodMorph,
    "StateMorphVertexListDescriptor": _body_StateMorph,
    "RegionMorphVertexListDescriptor": _body_RegionMorph,
    "SpanningVertexListDescriptor": _body_SpanningVertexList,
    "ProgressiveModificationDescriptor": _body_ProgressiveModification,
    "ProgressiveMeshDescriptor": _body_ProgressiveMesh,
    "BiCubicPatchDescriptor": _body_BiCubicPatch,
    "TextureDescriptor": _body_Texture,
    "AppearanceDescriptor": _body_Appearance,
    "PointLightDescriptor": _body_PointLight,
    "InfiniteLightDescriptor": _body_InfiniteLight,
    "TSODescriptor": _body_TSO,
    "TSOReferenceDescriptor": _body_TSOReference,
}


def parse_3do(path_or_bytes) -> Archive:
    if isinstance(path_or_bytes, (bytes, bytearray)):
        data = bytes(path_or_bytes)
    else:
        data = Path(path_or_bytes).read_bytes()
    return Archive(data)


# ---------------------------------------------------------------------------
# Scene-graph helpers
# ---------------------------------------------------------------------------

# Child-bearing classes, in traversal order
CHILD_FIELDS = (
    "children",
    "child",
    "sources",
    "modifications",
    "vertex_list",
    "primitive",
    "next_primitive",
    "appearance",
    "geometry",
    "texture_slots",
    "target",
    "objects",
)


def node_children(obj: Obj) -> List[Obj]:
    out: List[Obj] = []
    for key in CHILD_FIELDS:
        v = obj.fields.get(key)
        if isinstance(v, Obj):
            out.append(v)
        elif isinstance(v, list):
            for x in v:
                if isinstance(x, Obj):
                    out.append(x)
    return out


def walk(obj: Optional[Obj], seen: Optional[set] = None) -> Iterable[Obj]:
    if obj is None:
        return
    if seen is None:
        seen = set()
    if obj.handle in seen:
        return
    seen.add(obj.handle)
    yield obj
    for ch in node_children(obj):
        yield from walk(ch, seen)


def find_state_switches(archive: Archive, name: Optional[str] = None) -> List[Obj]:
    out = []
    for o in walk(archive.root):
        if o.cls == "StateSwitchDescriptor":
            if name is None or o.fields.get("state_name") == name:
                out.append(o)
    return out


def material_textures(appearance: Optional[Obj]) -> List[str]:
    if appearance is None:
        return []
    out = []
    for slot in appearance.fields.get("texture_slots", []):
        if isinstance(slot, Obj) and slot.cls == "TextureDescriptor":
            nm = slot.fields.get("texture_name", "")
            if nm:
                out.append(nm)
    return out
# ---------------------------------------------------------------------------
# Geometry extraction
# ---------------------------------------------------------------------------

def _normalize(v):
    x, y, z = v
    l = math.sqrt(x * x + y * y + z * z)
    if l < 1e-12:
        return (0.0, 0.0, 0.0)
    return (x / l, y / l, z / l)


def _mat_mul(a, b):
    return tuple(
        tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3))
        for i in range(3)
    )


def _mat_vec(m, v):
    return (
        m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2],
        m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2],
        m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2],
    )


def _rotation_matrix(yaw: float, pitch: float, roll: float):
    """NR2003 axes: x = longitudinal, y = lateral, z = up.

    yaw rotates around z, pitch around y, roll around x.  Wheel transforms
    in the car model are zero-rotation, so exterior exports are unaffected
    by any convention ambiguity; this matches the standard right-handed
    Z-Y-X order.
    """
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cr, sr = math.cos(roll), math.sin(roll)
    rz = ((cy, -sy, 0.0), (sy, cy, 0.0), (0.0, 0.0, 1.0))
    ry = ((cp, 0.0, sp), (0.0, 1.0, 0.0), (-sp, 0.0, cp))
    rx = ((1.0, 0.0, 0.0), (0.0, cr, -sr), (0.0, sr, cr))
    return _mat_mul(_mat_mul(rz, ry), rx)


IDENT_M = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def _local_transform(obj: Obj):
    tr = obj.fields.get("translation")
    rot = obj.fields.get("rotation")
    if tr is None:
        tr = obj.fields.get("pivot", [0.0, 0.0, 0.0])
        rot = [0.0, 0.0, 0.0]
    r = _rotation_matrix(rot[0], rot[1], rot[2]) if rot else IDENT_M
    return r, (tr[0], tr[1], tr[2])


def _compose(parent_r, parent_t, local_r, local_t):
    lt = _mat_vec(parent_r, local_t)
    return _mat_mul(parent_r, local_r), (
        parent_t[0] + lt[0],
        parent_t[1] + lt[1],
        parent_t[2] + lt[2],
    )


@dataclass
class ShapeInstance:
    shape: Obj
    matrix: tuple            # 3x3 rotation
    translation: tuple       # 3 translation
    path: tuple = ()         # names/state names along the path


@dataclass
class MeshData:
    shape: Obj
    positions: List[tuple]
    normals: List[tuple]
    uvs: List[tuple]
    triangles: List[tuple]   # indices into positions
    source_vertex_count: int
    texture_slots: List[str]
    texture_primary: str


def extract_shape_mesh(shape: Obj) -> MeshData:
    """Decode vertices/UVs/indices of one ShapeDescriptor."""
    appearance = shape.fields.get("appearance")
    slots: List[str] = []
    if isinstance(appearance, Obj):
        for s in appearance.fields.get("texture_slots", []):
            if isinstance(s, Obj) and s.cls == "TextureDescriptor":
                slots.append(s.fields.get("texture_name", ""))
    primary = next((s for s in slots if s), "")

    geo = shape.fields.get("geometry")
    if not isinstance(geo, Obj):
        return MeshData(shape, [], [], [], [], 0, slots, primary)
    vl = geo.fields.get("vertex_list")
    if not isinstance(vl, Obj):
        return MeshData(shape, [], [], [], [], 0, slots, primary)

    pos = nrm = u = v = None
    n = 0
    if vl.cls == "PlainVertexListDescriptor":
        n = vl.fields.get("vertex_count", 0)
        base = vl.fields.get("base_channels", [])
        attrs = vl.fields.get("attributes", [])
        xs = base[0] if len(base) > 0 else []
        ys = base[1] if len(base) > 1 else []
        zs = base[2] if len(base) > 2 else []
        nx = base[4] if len(base) > 4 else []
        ny = base[5] if len(base) > 5 else []
        nz = base[6] if len(base) > 6 else []
        pos = list(zip(xs, ys, zs)) if len(xs) == n else [(0.0, 0.0, 0.0)] * n
        nrm = list(zip(nx, ny, nz)) if len(nx) == n else [(0.0, 0.0, 1.0)] * n
        u = attrs[0] if len(attrs) > 0 and len(attrs[0]) == n else [0.0] * n
        v = attrs[1] if len(attrs) > 1 and len(attrs[1]) == n else [0.0] * n
    elif vl.cls == "RegionMorphVertexListDescriptor":
        n = vl.fields.get("vertex_count", 0)
        ch = vl.fields.get("channels", [])
        tc = vl.fields.get("trailer_channels", [])
        xs = ch[0] if len(ch) > 0 else []
        ys = ch[1] if len(ch) > 1 else []
        zs = ch[2] if len(ch) > 2 else []
        nx = ch[4] if len(ch) > 4 else []
        ny = ch[5] if len(ch) > 5 else []
        nz = ch[6] if len(ch) > 6 else []
        pos = list(zip(xs, ys, zs)) if len(xs) == n else [(0.0, 0.0, 0.0)] * n
        nrm = list(zip(nx, ny, nz)) if len(nx) == n else [(0.0, 0.0, 1.0)] * n
        u = tc[0] if len(tc) > 0 and len(tc[0]) == n else [0.0] * n
        v = tc[1] if len(tc) > 1 and len(tc[1]) == n else [0.0] * n
    elif vl.cls in ("MorphVertexListDescriptor", "LodMorphVertexListDescriptor",
                    "StateMorphVertexListDescriptor"):
        n = vl.fields.get("max_vertex_count", 0)
        ch = vl.fields.get("channels", [])
        def frame(c):
            if c and len(c) > 0 and c[0] is not None:
                return c[0]
            return []
        xs, ys, zs = frame(ch[0]), frame(ch[1]), frame(ch[2])
        nx, ny, nz = frame(ch[4]), frame(ch[5]), frame(ch[6])
        uu, vv = frame(ch[7]), frame(ch[8])
        pos = list(zip(xs, ys, zs)) if len(xs) == n else [(0.0, 0.0, 0.0)] * n
        nrm = list(zip(nx, ny, nz)) if len(nx) == n else [(0.0, 0.0, 1.0)] * n
        u = uu if len(uu) == n else [0.0] * n
        v = vv if len(vv) == n else [0.0] * n
    elif vl.cls == "SpanningVertexListDescriptor":
        n = vl.fields.get("max_vertex_count", 0)
        ca = vl.fields.get("channels_a", [])
        cb = vl.fields.get("channels_b", [])
        cc = vl.fields.get("channels_c", [])
        tc = vl.fields.get("trailer_channels", [])
        # best effort: object 0; positions from family B/C when present
        xs = ca[0] if ca and ca[0] is not None else (cb[0][0] if cb and cb[0][0] is not None else [])
        ys = cb[1][0] if len(cb) > 1 and cb[1][0] is not None else []
        zs = cb[2][0] if len(cb) > 2 and cb[2][0] is not None else []
        pos = list(zip(xs, ys, zs)) if len(xs) == n and len(ys) == n and len(zs) == n else [(0.0, 0.0, 0.0)] * n
        nrm = [(0.0, 0.0, 1.0)] * n
        u = tc[0] if len(tc) > 0 and len(tc[0]) == n else [0.0] * n
        v = tc[1] if len(tc) > 1 and len(tc[1]) == n else [0.0] * n
    else:
        return MeshData(shape, [], [], [], [], 0, slots, primary)

    uvs = list(zip(u, v))
    tris: List[tuple] = []
    prim = geo.fields.get("primitive")
    seen = set()
    while isinstance(prim, Obj) and prim.handle not in seen:
        seen.add(prim.handle)
        idx = prim.fields.get("indices", [])
        cls = prim.cls
        if cls == "TriListDescriptor":
            for i in range(0, len(idx) - 2, 3):
                tris.append((idx[i], idx[i + 1], idx[i + 2]))
        elif cls == "TriStripDescriptor":
            for i in range(len(idx) - 2):
                if i & 1:
                    tris.append((idx[i + 1], idx[i], idx[i + 2]))
                else:
                    tris.append((idx[i], idx[i + 1], idx[i + 2]))
        elif cls == "TriFanDescriptor":
            for i in range(1, len(idx) - 1):
                tris.append((idx[0], idx[i], idx[i + 1]))
        prim = prim.fields.get("next_primitive")
    tris = [t for t in tris if all(0 <= k < n for k in t)]
    return MeshData(shape, pos, nrm, uvs, tris, n, slots, primary)


# ---------------------------------------------------------------------------
# Scene flattening (state switches -> concrete instance list)
# ---------------------------------------------------------------------------

def flatten_scene(
    archive: Archive,
    make: Optional[int] = None,
    overrides: Optional[Dict[str, int]] = None,
    pick_lod: int = 0,
) -> List[ShapeInstance]:
    """Resolve the scene graph to concrete Shape instances.

    StateSwitchDescriptor picks one child:
      * `carMakeIdx` -> child index `make` (when make is not None)
      * any name in `overrides` -> that child index
      * everything else -> child 0 (e.g. cockpitView=0 exterior,
        day_night=0, wheel_speed_*=0)
    LodSwitch / GroupingNode pick child `pick_lod` (default 0 = highest detail).
    """
    out: List[ShapeInstance] = []
    ow = dict(overrides or {})

    def choose_switch(obj: Obj) -> Optional[Obj]:
        kids = obj.fields.get("children", [])
        if not kids:
            return None
        name = obj.fields.get("state_name", "")
        idx = 0
        if name == "carMakeIdx" and make is not None:
            idx = make
        if name in ow:
            idx = ow[name]
        if idx < 0 or idx >= len(kids):
            raise IndexError(
                f"state switch {name!r} index {idx} out of range (n={len(kids)})"
            )
        return kids[idx]

    def visit(obj: Optional[Obj], m, t, path: tuple, active: frozenset):
        if not isinstance(obj, Obj) or obj.handle in active:
            return
        active = active | {obj.handle}
        cls = obj.cls
        if cls == "StateSwitchDescriptor":
            ch = choose_switch(obj)
            visit(ch, m, t, path + (f"{obj.fields.get('state_name')}",), active)
        elif cls == "GroupDescriptor":
            for ch in obj.fields.get("children", []):
                visit(ch, m, t, path, active)
        elif cls in ("LodSwitchDescriptor", "GroupingNodeDescriptor"):
            kids = obj.fields.get("children", [])
            if kids:
                idx = pick_lod if 0 <= pick_lod < len(kids) else 0
                visit(kids[idx], m, t, path + (f"lod{pick_lod}",), active)
        elif cls in ("TransformDescriptor", "AnimatedTransformDescriptor", "BillboardDescriptor"):
            r, tr = _local_transform(obj)
            m2, t2 = _compose(m, t, r, tr)
            ch = obj.fields.get("child")
            nm = obj.fields.get("name") or ""
            visit(ch, m2, t2, path + (nm,) if nm else path, active)
        elif cls in ("SelfLightingDescriptor", "AppNodeDescriptor"):
            visit(obj.fields.get("child"), m, t, path, active)
        elif cls == "ShapeDescriptor":
            out.append(ShapeInstance(obj, m, t, path))
        # EmptyDescriptor / NodeDescriptor / lights / portals: no geometry

    visit(archive.root, IDENT_M, (0.0, 0.0, 0.0), (), frozenset())
    return out


# ---------------------------------------------------------------------------
# OBJ / MTL export
# ---------------------------------------------------------------------------

def _sanitize_material(name: str) -> str:
    base = name or "default"
    base = re.sub(r"[^A-Za-z0-9_.-]+", "_", base)
    if base.lower().endswith(".mip"):
        base = base[:-4]
    return base or "default"


def _fmt(x: float) -> str:
    s = f"{x:.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def export_obj(
    archive: Archive,
    obj_path,
    make: Optional[int] = None,
    overrides: Optional[Dict[str, int]] = None,
    flip_v: bool = True,
    pick_lod: int = 0,
    source_name: str = "",
) -> dict:
    """Flatten the scene and write a Wavefront OBJ + MTL.

    Returns a statistics dict: vertices, faces, triangles, uv_count, bbox,
    materials, shape count.
    """
    obj_path = Path(obj_path)
    obj_path.parent.mkdir(parents=True, exist_ok=True)
    instances = flatten_scene(archive, make=make, overrides=overrides, pick_lod=pick_lod)

    verts: List[tuple] = []
    vt: List[tuple] = []
    vn: List[tuple] = []
    blocks: List[dict] = []
    materials: "OrderedDict[str, str]" = OrderedDict()  # name -> texture ref
    bmin = [math.inf, math.inf, math.inf]
    bmax = [-math.inf, -math.inf, -math.inf]
    total_tris = 0
    shape_stats: List[dict] = []

    for inst in instances:
        mesh = extract_shape_mesh(inst.shape)
        if not mesh.triangles:
            continue
        # remap only vertices referenced by triangles, preserving order
        used = sorted({i for tri in mesh.triangles for i in tri})
        remap = {old: new for new, old in enumerate(used)}
        base = len(verts)
        for old in used:
            p = _mat_vec(inst.matrix, mesh.positions[old])
            p = (p[0] + inst.translation[0], p[1] + inst.translation[1], p[2] + inst.translation[2])
            verts.append(p)
            for k in range(3):
                if p[k] < bmin[k]:
                    bmin[k] = p[k]
                if p[k] > bmax[k]:
                    bmax[k] = p[k]
            nrm = _normalize(_mat_vec(inst.matrix, mesh.normals[old])) if old < len(mesh.normals) else (0.0, 0.0, 1.0)
            vn.append(nrm)
            uv = mesh.uvs[old] if old < len(mesh.uvs) else (0.0, 0.0)
            vt.append((uv[0], (1.0 - uv[1]) if flip_v else uv[1]))
        mat = _sanitize_material(mesh.texture_primary)
        if mat not in materials:
            materials[mat] = mesh.texture_primary
        faces = []
        for a, b, c in mesh.triangles:
            faces.append((remap[a] + base + 1, remap[b] + base + 1, remap[c] + base + 1))
        sname = inst.shape.fields.get("name") or f"shape_{inst.shape.handle}"
        blocks.append({
            "object": f"{sname}_{inst.shape.handle}_{len(blocks)}",
            "material": mat,
            "faces": faces,
            "shape": sname,
        })
        total_tris += len(faces)
        shape_stats.append({
            "shape": sname,
            "handle": inst.shape.handle,
            "source_vertices": mesh.source_vertex_count,
            "emitted_vertices": len(used),
            "triangles": len(faces),
            "primary_texture": mesh.texture_primary,
            "texture_slots": mesh.texture_slots,
        })

    if not verts or not blocks:
        raise ValueError("export produced no geometry")

    mtl_name = obj_path.with_suffix(".mtl").name
    lines = [
        f"# NR2003 3DO export: {source_name or obj_path.name}",
        f"# make={make} flip_v={flip_v} pick_lod={pick_lod}",
        f"mtllib {mtl_name}",
    ]
    lines.append(f"# vertices {len(verts)} triangles {total_tris}")
    for p in verts:
        lines.append(f"v {_fmt(p[0])} {_fmt(p[1])} {_fmt(p[2])}")
    for t in vt:
        lines.append(f"vt {_fmt(t[0])} {_fmt(t[1])}")
    for n in vn:
        lines.append(f"vn {_fmt(n[0])} {_fmt(n[1])} {_fmt(n[2])}")
    for blk in blocks:
        lines.append(f"o {blk['object']}")
        lines.append(f"usemtl {blk['material']}")
        for a, b, c in blk["faces"]:
            lines.append(f"f {a}/{a}/{a} {b}/{b}/{b} {c}/{c}/{c}")

    obj_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    mtl_lines = []
    for mat, tex in materials.items():
        mtl_lines.append(f"newmtl {mat}")
        mtl_lines.append("Ka 0.2 0.2 0.2")
        mtl_lines.append("Kd 0.8 0.8 0.8")
        mtl_lines.append("Ks 0.0 0.0 0.0")
        mtl_lines.append("d 1.0")
        mtl_lines.append("illum 1")
        if tex:
            mtl_lines.append(f"# NR2003 texture reference (resolved from car CTEX / shared MIPs)")
            mtl_lines.append(f"map_Kd {tex}")
        mtl_lines.append("")
    obj_path.with_suffix(".mtl").write_text("\n".join(mtl_lines), encoding="utf-8")

    bbox = [round(x, 4) for x in bmin + bmax]
    return {
        "obj": str(obj_path),
        "mtl": str(obj_path.with_suffix(".mtl")),
        "make": make,
        "shapes": len(blocks),
        "shape_instances": len(instances),
        "vertices": len(verts),
        "uvs": len(vt),
        "normals": len(vn),
        "faces": total_tris,
        "triangles": total_tris,
        "materials": sorted(materials.keys()),
        "texture_refs": sorted({t for t in materials.values() if t}),
        "bbox_min": bbox[:3],
        "bbox_max": bbox[3:],
        "bbox_size": [round(bmax[i] - bmin[i], 4) for i in range(3)],
        "flip_v": flip_v,
        "pick_lod": pick_lod,
        "shape_stats": shape_stats,
    }


# ---------------------------------------------------------------------------
# Summaries / CLI
# ---------------------------------------------------------------------------

def state_switch_summary(archive: Archive) -> List[dict]:
    out = []
    for o in archive.objects_list:
        if o.cls == "StateSwitchDescriptor":
            out.append({
                "handle": o.handle,
                "state_name": o.fields.get("state_name"),
                "states": o.fields.get("state_count"),
                "values": o.fields.get("state_values"),
                "default": o.fields.get("default_state"),
            })
    return out


def object_class_counts(archive: Archive) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for o in archive.objects_list:
        counts[o.cls] = counts.get(o.cls, 0) + 1
    return counts


def _cmd_info(args) -> int:
    ar = parse_3do(args.file)
    info = {
        "file": args.file,
        "size": len(ar.data),
        "object_count": len(ar.objects_list),
        "root": {"class": ar.root.cls, "handle": ar.root.handle},
        "classes": object_class_counts(ar),
        "state_switches": state_switch_summary(ar),
        "textures": sorted({t for o in ar.objects_list if o.cls == "ShapeDescriptor"
                            for t in material_textures(o.fields.get("appearance"))}),
    }
    print(json.dumps(info, indent=2))
    return 0


def _cmd_export(args) -> int:
    ar = parse_3do(args.file)
    stats = export_obj(
        ar,
        args.out,
        make=args.make,
        flip_v=not args.no_flip_v,
        pick_lod=args.lod,
        source_name=args.file,
    )
    if args.stats:
        Path(args.stats).write_text(json.dumps(stats, indent=2), encoding="utf-8")
    brief = {k: v for k, v in stats.items() if k != "shape_stats"}
    print(json.dumps(brief, indent=2))
    return 0


def main(argv=None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="NR2003 3DO reader/exporter")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("info", help="JSON summary of a 3DO stream")
    p.add_argument("file")
    p.set_defaults(func=_cmd_info)

    p = sub.add_parser("export", help="export flattened scene to OBJ+MTL")
    p.add_argument("file")
    p.add_argument("out")
    p.add_argument("--make", type=int, default=None, help="carMakeIdx state (0..9)")
    p.add_argument("--lod", type=int, default=0)
    p.add_argument("--no-flip-v", action="store_true")
    p.add_argument("--stats", default=None, help="write stats JSON here")
    p.set_defaults(func=_cmd_export)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
