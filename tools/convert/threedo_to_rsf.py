#!/usr/bin/env python3
"""NR2003 .3do -> NASCAR 09 (.rsf) exterior body converter / injector.

Phase 2 PoC for the Piston Cup 2006 NASCAR 09 mod.  Converts the loose
PCRS2006/make_a.3do body for a chosen ``carMakeIdx`` (0..9; tested on 0, 4,
5 and 6) into the sprint/ford/ford_exterior.rsf template while keeping every
original chunk, mesh slot, MOEG name/trailer/material index, tire/wheel mesh
and the complete SGRF scene graph intact.

Usage:
    python tools/convert/threedo_to_rsf.py \
        --zip <PCRS2006.zip> --make 4 \
        --template-rsf <ford_exterior.rsf> \
        --out <mcqueen_exterior.rsf> [--preview-dir <dir>]

See docs/threedo_to_rsf_notes.md for the full format/mapping/verification notes.
"""
from __future__ import annotations

import argparse
import json
import math
import struct
import sys
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

# Reuse the existing repository readers without modifying them.
_HERE = Path(__file__).resolve()
_REPO = _HERE.parents[2]
sys.path.insert(0, str(_REPO / "tools" / "nr2003"))
sys.path.insert(0, str(_REPO / "tools" / "nascar09"))
import threedo_reader as threedo  # noqa: E402
import rsf as rsfmt  # noqa: E402


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MAKE_A_3DO_ENTRY = "PCRS2006/make_a.3do"
LOD_ORDER = ("LOD_12000", "LOD_4000", "LOD_1000", "LOD_500", "LOD_40")
TIRE_GROUPS = (
    "tire_front_left_Group",
    "tire_front_right_Group",
    "tire_rear_left_Group",
    "tire_rear_right_Group",
)
NR_WHEEL_KEYS = ("lfwheel", "rfwheel", "lrwheel", "rrwheel")


# ---------------------------------------------------------------------------
# Small vector helpers
# ---------------------------------------------------------------------------

def v_add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def v_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def v_scale(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def v_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def v_cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def v_len(a):
    return math.sqrt(v_dot(a, a))


def v_norm(a, fallback=(0.0, 1.0, 0.0)):
    l = v_len(a)
    if not math.isfinite(l) or l < 1e-12:
        return fallback
    return (a[0] / l, a[1] / l, a[2] / l)


# ---------------------------------------------------------------------------
# NR2003 source extraction
# ---------------------------------------------------------------------------

@dataclass
class SourceShape:
    name: str
    texture_primary: str
    texture_slots: List[str]
    positions: List[Tuple[float, float, float]]
    normals: List[Tuple[float, float, float]]
    uvs: List[Tuple[float, float]]
    triangles: List[Tuple[int, int, int]]
    matrix: Tuple[Tuple[float, ...], ...]
    translation: Tuple[float, float, float]
    source_visible_vertices: int = 0


@dataclass
class NRWheelInfo:
    center: Tuple[float, float, float]
    radius: float
    local_bbox_min: Tuple[float, float, float]
    local_bbox_max: Tuple[float, float, float]


@dataclass
class ConvertedMesh:
    positions: List[Tuple[float, float, float]]
    normals: List[Tuple[float, float, float]]
    binormals: List[Tuple[float, float, float]]
    uvs: List[Tuple[float, float]]
    triangles: List[Tuple[int, int, int]]
    shape_stats: List[dict] = field(default_factory=list)
    winding_positive: int = 0
    winding_total: int = 0
    radial_positive: int = 0
    radial_total: int = 0
    binormal_uv_agreement: float = 0.0
    bbox_min: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    bbox_max: Tuple[float, float, float] = (0.0, 0.0, 0.0)


def read_make_a_3do_from_zip(zip_path: str) -> bytes:
    """Read the loose PCRS2006/make_a.3do override from the mod zip."""
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = zf.namelist()
        exact = [n for n in names if n.replace("\\", "/").lower() == MAKE_A_3DO_ENTRY.lower()]
        if exact:
            chosen = exact[0]
        else:
            cand = [n for n in names if n.replace("\\", "/").lower().endswith("/make_a.3do")]
            if not cand:
                raise FileNotFoundError(f"{MAKE_A_3DO_ENTRY!r} not found inside {zip_path}")
            cand.sort(key=len)
            chosen = cand[0]
        return zf.read(chosen)


def extract_nr_wheels(archive: "threedo.Archive", make: int) -> Dict[str, NRWheelInfo]:
    """Read the four NR2003 wheel centers + local tire radius for calibration."""
    out: Dict[str, NRWheelInfo] = {}
    for inst in threedo.flatten_scene(archive, make=make):
        if len(inst.path) < 3 or inst.path[2] not in NR_WHEEL_KEYS:
            continue
        nm = (inst.shape.fields.get("name") or "").lower()
        if not nm.startswith("tire"):
            continue
        mesh = threedo.extract_shape_mesh(inst.shape)
        used = sorted({i for tri in mesh.triangles for i in tri})
        if not used:
            continue
        pts = [mesh.positions[i] for i in used]
        mn = tuple(min(p[k] for p in pts) for k in range(3))
        mx = tuple(max(p[k] for p in pts) for k in range(3))
        # Local wheel is a cylinder: x = axle width, y/z = wheel radius.
        radius = max(mx[1] - mn[1], mx[2] - mn[2]) * 0.5
        key = inst.path[2]
        out[key] = NRWheelInfo(
            center=tuple(float(x) for x in inst.translation),
            radius=float(radius),
            local_bbox_min=mn,
            local_bbox_max=mx,
        )
    missing = [k for k in NR_WHEEL_KEYS if k not in out]
    if missing:
        raise ValueError(f"NR2003 make {make} is missing wheel shapes: {missing}")
    return out


def extract_nr_body_shapes(archive: "threedo.Archive", make: int):
    """Select the make-specific painted body shapes that map to card.mip."""
    included: List[SourceShape] = []
    excluded: List[dict] = []
    all_shapes: List[dict] = []

    for inst in threedo.flatten_scene(archive, make=make):
        shape = inst.shape
        mesh = threedo.extract_shape_mesh(shape)
        nm = shape.fields.get("name") or f"shape_{shape.handle}"
        if not mesh.triangles:
            continue
        used = sorted({i for tri in mesh.triangles for i in tri})
        path_s = "/".join(inst.path)
        prim = (mesh.texture_primary or "").lower()
        prim_base = prim.replace("\\", "/").split("/")[-1]
        include = nm.lower().startswith("body_") and prim_base == "card.mip"
        reason = None
        if not include:
            if any(k in inst.path for k in NR_WHEEL_KEYS):
                reason = "wheel/driver rig (wheels are NASCAR 09's animated tires)"
            elif nm.lower() == "drive_st" or nm.lower() == "wheel_st":
                reason = "shared driver/steering rig"
            elif prim_base != "card.mip":
                reason = f"texture={mesh.texture_primary!r} (not paint atlas card.mip)"
            else:
                reason = "not a body_* shape"
        rec = {
            "name": nm,
            "handle": shape.handle,
            "texture": mesh.texture_primary,
            "texture_slots": list(mesh.texture_slots),
            "vertices": len(used),
            "triangles": len(mesh.triangles),
            "path": path_s,
            "include": include,
            "reason": reason,
        }
        all_shapes.append(rec)
        if not include:
            excluded.append(rec)
            continue
        positions = list(mesh.positions)
        normals = list(mesh.normals)
        uvs = list(mesh.uvs)
        included.append(SourceShape(
            name=nm,
            texture_primary=mesh.texture_primary,
            texture_slots=list(mesh.texture_slots),
            positions=positions,
            normals=normals,
            uvs=uvs,
            triangles=list(mesh.triangles),
            matrix=inst.matrix,
            translation=inst.translation,
            source_visible_vertices=len(used),
        ))
    if not included:
        raise ValueError(f"no body_* shapes using card.mip found for make {make}")
    return included, excluded, all_shapes


# ---------------------------------------------------------------------------
# Template measurement & calibration
# ---------------------------------------------------------------------------

@dataclass
class TemplateWheel:
    group: str
    center: Tuple[float, float, float]
    radius: float
    bbox_min: Tuple[float, float, float]
    bbox_max: Tuple[float, float, float]
    meshes: List[str]


@dataclass
class Calibration:
    # NR2003 (x=fwd, y=left, z=up) -> RSF (X=left, Y=up, Z=fwd)
    # X = sx * y + tx ; Y = su * z + tu ; Z = sl * x + tl
    sx: float
    tx: float
    su: float
    tu: float
    sl: float
    tl: float
    template_wheels: Dict[str, TemplateWheel]
    nr_wheels: Dict[str, NRWheelInfo]
    residuals: Dict[str, dict] = field(default_factory=dict)
    template_ground_y: float = 0.0
    template_radius: float = 0.0
    nr_radius: float = 0.0
    template_bbox: Tuple[Tuple[float, float, float], Tuple[float, float, float]] = ((0, 0, 0), (0, 0, 0))

    def transform_position(self, p) -> Tuple[float, float, float]:
        return (self.sx * p[1] + self.tx,
                self.su * p[2] + self.tu,
                self.sl * p[0] + self.tl)

    def transform_normal(self, n) -> Tuple[float, float, float]:
        # Inverse-transpose of a diagonal scale (after axis permutation).
        return v_norm((n[1] / self.sx, n[2] / self.su, n[0] / self.sl))

    def to_dict(self) -> dict:
        return {
            "formula": {
                "X_lateral": f"{self.sx:.9f} * nr_y + {self.tx:.9f}",
                "Y_up": f"{self.su:.9f} * nr_z + {self.tu:.9f}",
                "Z_forward": f"{self.sl:.9f} * nr_x + {self.tl:.9f}",
            },
            "sx": self.sx, "tx": self.tx,
            "su": self.su, "tu": self.tu,
            "sl": self.sl, "tl": self.tl,
            "template_ground_y": self.template_ground_y,
            "template_tire_radius": self.template_radius,
            "nr_tire_radius": self.nr_radius,
        }


def measure_template_wheels(g: "rsfmt.Geom") -> Dict[str, TemplateWheel]:
    out: Dict[str, TemplateWheel] = {}
    for grp in TIRE_GROUPS:
        pts = []
        names = []
        for m in g.meshes:
            if not m.name.startswith("LOD_12000|" + grp + "|"):
                continue
            low = m.name.lower()
            # Clean tire + sidewall meshes only: exclude blown/torn damage,
            # hub meshes and the small tire_frame prop.
            if "blown" in low or "torn" in low or "|hub|" in low or "tire_frame" in low:
                continue
            names.append(m.name)
            vs = g.mesh_vertices(m)
            used = set(g.mesh_indices(m))
            for i in used:
                pts.append(vs[i]["pos"])
        if not pts:
            raise ValueError(f"template has no clean LOD_12000 tire geometry for {grp}")
        mn = tuple(min(p[k] for p in pts) for k in range(3))
        mx = tuple(max(p[k] for p in pts) for k in range(3))
        center = tuple((mn[k] + mx[k]) * 0.5 for k in range(3))
        radius = (mx[1] - mn[1]) * 0.5
        out[grp] = TemplateWheel(grp, center, radius, mn, mx, names)
    return out


def calibrate(nr_wheels: Dict[str, NRWheelInfo], template_wheels: Dict[str, TemplateWheel],
              template_geom: "rsfmt.Geom",
              shapes: Optional[Sequence[SourceShape]] = None) -> Calibration:
    fl = template_wheels["tire_front_left_Group"]
    fr = template_wheels["tire_front_right_Group"]
    rl = template_wheels["tire_rear_left_Group"]
    rr = template_wheels["tire_rear_right_Group"]

    z_front = (fl.center[2] + fr.center[2]) * 0.5
    z_rear = (rl.center[2] + rr.center[2]) * 0.5
    x_front = (nr_wheels["lfwheel"].center[0] + nr_wheels["rfwheel"].center[0]) * 0.5
    x_rear = (nr_wheels["lrwheel"].center[0] + nr_wheels["rrwheel"].center[0]) * 0.5
    sl = (z_front - z_rear) / (x_front - x_rear)
    tl = z_front - sl * x_front

    tpl_radius = (fl.radius + fr.radius + rl.radius + rr.radius) * 0.25
    tpl_cy = (fl.center[1] + fr.center[1] + rl.center[1] + rr.center[1]) * 0.25
    nr_radius = sum(w.radius for w in nr_wheels.values()) / len(nr_wheels)
    nr_cz = sum(w.center[2] for w in nr_wheels.values()) / len(nr_wheels)

    # Least-squares affine fit NR lateral y -> template lateral X over all 4 wheels.
    pairs = [
        (nr_wheels["lfwheel"].center[1], fl.center[0]),
        (nr_wheels["rfwheel"].center[1], fr.center[0]),
        (nr_wheels["lrwheel"].center[1], rl.center[0]),
        (nr_wheels["rrwheel"].center[1], rr.center[0]),
    ]
    n = float(len(pairs))
    sy = sum(p[0] for p in pairs)
    st = sum(p[1] for p in pairs)
    syy = sum(p[0] * p[0] for p in pairs)
    syt = sum(p[0] * p[1] for p in pairs)
    denom = n * syy - sy * sy
    sx = (n * syt - sy * st) / denom
    tx = (st - sx * sy) / n

    # Vertical calibration:
    # Keep su = tpl_radius / nr_radius (~0.8495) so every wheel-arch cutout hugs
    # NASCAR 09's 0.352 m tires 1:1 with zero monster-truck wheel-well gap.
    # Only if clean LOD_12000 tire tops actually poke above (or within 2.2 cm of)
    # the body's fender triangles (Makes 2, 5/King, 6/Hicks), apply the exact
    # minimal vertical micro-lift needed so clean makes (0, 1, 3, 4, 7, 8) stay
    # 100% untouched (+0.0 cm).
    su = tpl_radius / nr_radius
    tu = tpl_cy - su * nr_cz
    if shapes:
        # Collect clean LOD_12000 tire upper-cap vertices (exclude blown/torn/hub).
        tire_top_pts: List[Tuple[float, float, float]] = []
        for m in template_geom.meshes:
            low = m.name.lower()
            if not m.name.startswith("LOD_12000|") or "tire_" not in low:
                continue
            if "blown" in low or "torn" in low or "|hub|" in low or "tire_frame" in low:
                continue
            for v in template_geom.mesh_vertices(m):
                p = v["pos"]
                if p[1] > tpl_cy + tpl_radius * 0.60:
                    tire_top_pts.append(p)
        if tire_top_pts:
            # Map raw body triangles into RSF space under the base (su, tu).
            pts_rsf: List[Tuple[float, float, float]] = []
            tris_rsf: List[Tuple[int, int, int]] = []
            for sh in shapes:
                base_idx = len(pts_rsf)
                for p in sh.positions:
                    pw = v_add(threedo._mat_vec(sh.matrix, p), sh.translation)
                    pts_rsf.append((sx * pw[1] + tx, su * pw[2] + tu, sl * pw[0] + tl))
                for ia, ib, ic in sh.triangles:
                    tris_rsf.append((base_idx + ia, base_idx + ib, base_idx + ic))
            # Filter to body triangles whose XZ bbox overlaps any tire XZ footprint.
            tire_xz_boxes = [
                (w.bbox_min[0] - 0.02, w.bbox_max[0] + 0.02,
                 w.bbox_min[2] - 0.02, w.bbox_max[2] + 0.02)
                for w in template_wheels.values()
            ]
            near_tris = []
            for ia, ib, ic in tris_rsf:
                ax, ay, az = pts_rsf[ia]
                bx, by, bz = pts_rsf[ib]
                cx, cy, cz = pts_rsf[ic]
                if max(ay, by, cy) < tpl_cy:
                    continue
                tminx, tmaxx = min(ax, bx, cx), max(ax, bx, cx)
                tminz, tmaxz = min(az, bz, cz), max(az, bz, cz)
                for x0, x1, z0, z1 in tire_xz_boxes:
                    if tmaxx >= x0 and tminx <= x1 and tmaxz >= z0 and tminz <= z1:
                        near_tris.append((ax, ay, az, bx, by, bz, cx, cy, cz, tminx, tmaxx, tminz, tmaxz))
                        break
            max_poke = -999.0
            for qx, qy, qz in tire_top_pts:
                best_y = -999.0
                for ax, ay, az, bx, by, bz, cx, cy, cz, x0, x1, z0, z1 in near_tris:
                    if qx < x0 or qx > x1 or qz < z0 or qz > z1:
                        continue
                    denom_b = (bz - cz) * (ax - cx) + (cx - bx) * (az - cz)
                    if abs(denom_b) < 1e-12:
                        continue
                    w0 = ((bz - cz) * (qx - cx) + (cx - bx) * (qz - cz)) / denom_b
                    w1 = ((cz - az) * (qx - cx) + (ax - cx) * (qz - cz)) / denom_b
                    w2 = 1.0 - w0 - w1
                    if w0 >= -1e-5 and w1 >= -1e-5 and w2 >= -1e-5:
                        y_hit = w0 * ay + w1 * by + w2 * cy
                        if y_hit > best_y:
                            best_y = y_hit
                if best_y > tpl_cy:
                    poke = qy - best_y
                    if poke > max_poke:
                        max_poke = poke
            min_clearance = 0.022  # 2.2 cm above clean tire top
            if max_poke > -min_clearance:
                tu += (max_poke + min_clearance)

    # Template global bbox from all non-degenerate template mesh vertices.
    mn = [math.inf] * 3
    mx = [-math.inf] * 3
    for m in template_geom.meshes:
        for v in template_geom.mesh_vertices(m):
            for k in range(3):
                mn[k] = min(mn[k], v["pos"][k])
                mx[k] = max(mx[k], v["pos"][k])

    cal = Calibration(
        sx=sx, tx=tx, su=su, tu=tu, sl=sl, tl=tl,
        template_wheels=template_wheels,
        nr_wheels=nr_wheels,
        template_ground_y=tpl_cy - tpl_radius,
        template_radius=tpl_radius,
        nr_radius=nr_radius,
        template_bbox=(tuple(mn), tuple(mx)),
    )

    # Residuals for each wheel center after calibration.
    for key, grp in (("lfwheel", "tire_front_left_Group"),
                     ("rfwheel", "tire_front_right_Group"),
                     ("lrwheel", "tire_rear_left_Group"),
                     ("rrwheel", "tire_rear_right_Group")):
        nrc = nr_wheels[key].center
        tc = template_wheels[grp].center
        mapped = cal.transform_position(nrc)
        err = v_sub(mapped, tc)
        cal.residuals[key] = {
            "nr_center": [round(x, 6) for x in nrc],
            "template_center": [round(x, 6) for x in tc],
            "mapped_center": [round(x, 6) for x in mapped],
            "error_m": [round(x, 6) for x in err],
            "error_norm_m": round(v_len(err), 6),
        }
    return cal


# ---------------------------------------------------------------------------
# Convert NR2003 shapes to RSF mesh buffers
# ---------------------------------------------------------------------------

def convert_shapes(shapes: Sequence[SourceShape], cal: Calibration) -> ConvertedMesh:
    positions: List[Tuple[float, float, float]] = []
    normals: List[Tuple[float, float, float]] = []
    uvs: List[Tuple[float, float]] = []
    triangles: List[Tuple[int, int, int]] = []
    shape_stats: List[dict] = []

    for sh in shapes:
        used = sorted({i for tri in sh.triangles for i in tri})
        remap = {old: len(positions) + j for j, old in enumerate(used)}
        for old in used:
            p_local = sh.positions[old]
            p_world = v_add(threedo._mat_vec(sh.matrix, p_local), sh.translation)
            p_rsf = cal.transform_position(p_world)
            n_local = sh.normals[old] if old < len(sh.normals) else (0.0, 0.0, 1.0)
            n_world = threedo._mat_vec(sh.matrix, n_local)
            n_rsf = cal.transform_normal(n_world)
            uv = sh.uvs[old] if old < len(sh.uvs) else (0.0, 0.0)
            if not all(math.isfinite(x) for x in p_rsf):
                raise ValueError(f"non-finite position in {sh.name}")
            positions.append(p_rsf)
            normals.append(n_rsf)
            uvs.append((float(uv[0]), float(uv[1])))
        tris_before = len(triangles)
        for a, b, c in sh.triangles:
            if a in remap and b in remap and c in remap:
                triangles.append((remap[a], remap[b], remap[c]))
        shape_pts = [positions[remap[old]] for old in used]
        smn = tuple(min(p[k] for p in shape_pts) for k in range(3))
        smx = tuple(max(p[k] for p in shape_pts) for k in range(3))
        shape_stats.append({
            "name": sh.name,
            "texture": sh.texture_primary,
            "emitted_vertices": len(used),
            "triangles": len(triangles) - tris_before,
            "bbox_min": [round(x, 4) for x in smn],
            "bbox_max": [round(x, 4) for x in smx],
        })

    # Tangent/binormal from transformed positions and raw UVs.
    # Template convention (verified on vf0 roof): binormal b == -dp/dv
    # orthogonalized against the vertex normal, unit length.
    nverts = len(positions)
    acc_u = [[0.0, 0.0, 0.0] for _ in range(nverts)]
    acc_v = [[0.0, 0.0, 0.0] for _ in range(nverts)]
    for ia, ib, ic in triangles:
        pa, pb, pc = positions[ia], positions[ib], positions[ic]
        ua, ub, uc = uvs[ia], uvs[ib], uvs[ic]
        e1 = v_sub(pb, pa)
        e2 = v_sub(pc, pa)
        du1, dv1 = ub[0] - ua[0], ub[1] - ua[1]
        du2, dv2 = uc[0] - ua[0], uc[1] - ua[1]
        det = du1 * dv2 - du2 * dv1
        if abs(det) < 1e-14:
            continue
        inv = 1.0 / det
        # dp/du = (e1*dv2 - e2*dv1)/det ; dp/dv = (e2*du1 - e1*du2)/det
        dpdu = [(e1[k] * dv2 - e2[k] * dv1) * inv for k in range(3)]
        dpdv = [(e2[k] * du1 - e1[k] * du2) * inv for k in range(3)]
        area = 0.5 * v_len(v_cross(e1, e2))
        w = max(area, 1e-9)
        for idx in (ia, ib, ic):
            for k in range(3):
                acc_u[idx][k] += dpdu[k] * w
                acc_v[idx][k] += dpdv[k] * w

    binormals: List[Tuple[float, float, float]] = []
    agreement = 0
    for i in range(nverts):
        n = v_norm(normals[i])
        # b = -dpdv projected perpendicular to normal
        b = (-acc_v[i][0], -acc_v[i][1], -acc_v[i][2])
        b = v_sub(b, v_scale(n, v_dot(n, b)))
        if v_len(b) < 1e-9:
            # fallback: pick tangent from dpdu or arbitrary perpendicular
            t = (acc_u[i][0], acc_u[i][1], acc_u[i][2])
            t = v_sub(t, v_scale(n, v_dot(n, t)))
            if v_len(t) < 1e-9:
                t = v_cross(n, (1.0, 0.0, 0.0))
                if v_len(t) < 1e-9:
                    t = v_cross(n, (0.0, 0.0, 1.0))
            b = v_cross(n, v_norm(t))
        b = v_norm(b)
        binormals.append(b)
        raw_b = (-acc_v[i][0], -acc_v[i][1], -acc_v[i][2])
        if v_len(raw_b) > 1e-9 and v_dot(b, v_norm(raw_b)) > 0.0:
            agreement += 1

    # Winding / radial outward checks.
    winding_pos = 0
    radial_pos = 0
    radial_tot = 0
    # Rough global car centre for radial check (RSF space, roughly mid body).
    ymin = min(p[1] for p in positions)
    ymax = max(p[1] for p in positions)
    zmin = min(p[2] for p in positions)
    zmax = max(p[2] for p in positions)
    xmin = min(p[0] for p in positions)
    xmax = max(p[0] for p in positions)
    center = (0.0, (ymin + ymax) * 0.5, (zmin + zmax) * 0.5)
    # Use shape bbox centres per shape for radial test (better for panels).
    offset = 0
    shape_ranges = []
    for s in shape_stats:
        shape_ranges.append((offset, offset + s["emitted_vertices"]))
        offset += s["emitted_vertices"]
    vertex_shape_center = {}
    # Map vertex index -> its shape bbox centre using original shape order.
    # (emitted_vertices per shape matches used vertex counts; triangles share
    # vertices only within a shape because we never weld across shapes.)
    idx0 = 0
    for s in shape_stats:
        mn = s["bbox_min"]
        mx = s["bbox_max"]
        sc = tuple((mn[k] + mx[k]) * 0.5 for k in range(3))
        for j in range(s["emitted_vertices"]):
            vertex_shape_center[idx0 + j] = sc
        idx0 += s["emitted_vertices"]

    for ia, ib, ic in triangles:
        pa, pb, pc = positions[ia], positions[ib], positions[ic]
        fn = v_cross(v_sub(pb, pa), v_sub(pc, pa))
        if v_len(fn) < 1e-12:
            continue
        lnorm = v_add(v_add(normals[ia], normals[ib]), normals[ic])
        if v_dot(fn, lnorm) > 0.0:
            winding_pos += 1
        # radial outward test from the shape bbox centre
        vc = vertex_shape_center.get(ia, center)
        avgp = v_scale(v_add(v_add(pa, pb), pc), 1.0 / 3.0)
        radial = v_sub(avgp, vc)
        if v_dot(fn, radial) > 0.0:
            radial_pos += 1
        radial_tot += 1

    bmin = tuple(min(p[k] for p in positions) for k in range(3))
    bmax = tuple(max(p[k] for p in positions) for k in range(3))
    return ConvertedMesh(
        positions=positions,
        normals=normals,
        binormals=binormals,
        uvs=uvs,
        triangles=triangles,
        shape_stats=shape_stats,
        winding_positive=winding_pos,
        winding_total=len(triangles),
        radial_positive=radial_pos,
        radial_total=radial_tot,
        binormal_uv_agreement=agreement / max(1, nverts),
        bbox_min=bmin,
        bbox_max=bmax,
    )


# ---------------------------------------------------------------------------
# Vertex format encoding (matches the template VFMT tokens exactly)
# ---------------------------------------------------------------------------

def _pack_normal_3s10n(v) -> bytes:
    v = v_norm(v)
    words = []
    for c in v:
        q = int(round(c * 512.0))
        if q > 511:
            q = 511
        elif q < -512:
            q = -512
        words.append(q & 0x3FF)
    val = words[0] | (words[1] << 10) | (words[2] << 20)
    return struct.pack("<I", val)


def _pack_half(v: float) -> bytes:
    if not math.isfinite(v):
        raise ValueError(f"cannot encode non-finite half float {v}")
    # Clamp only to half range to avoid struct errors on bad input.
    if v > 65504.0 or v < -65504.0:
        raise ValueError(f"half float overflow {v}")
    return struct.pack("<e", v)


def encode_vertex(vf: "rsfmt.VFormat", pos, normal, binormal, uv,
                  bones=(0, 0, 0, 0), weights=(255, 0, 0, 0)) -> bytes:
    out = bytearray(vf.stride)
    for tok in vf.tokens:
        name = tok["name"]
        if not name:
            continue
        off = tok["offset"]
        typ = tok["type"]
        kind = name[0].lower()
        if kind == "p":
            if typ == "4f16":
                vals = (pos[0], pos[1], pos[2], 0.0)
            elif typ == "3f16":
                vals = (pos[0], pos[1], pos[2])
            elif typ == "2f16":
                vals = (pos[0], pos[1])
            else:
                raise ValueError(f"unsupported position type {typ}")
            for k, val in enumerate(vals):
                out[off + 2 * k:off + 2 * k + 2] = _pack_half(val)
        elif kind == "n":
            if typ != "3s10n":
                raise ValueError(f"unsupported normal type {typ}")
            out[off:off + 4] = _pack_normal_3s10n(normal)
        elif kind == "b":
            if typ != "3s10n":
                raise ValueError(f"unsupported binormal type {typ}")
            out[off:off + 4] = _pack_normal_3s10n(binormal)
        elif kind == "t":
            if typ == "4f16":
                vals = (uv[0], uv[1], uv[0], uv[1])
            elif typ == "2f16":
                vals = (uv[0], uv[1])
            else:
                raise ValueError(f"unsupported uv type {typ}")
            for k, val in enumerate(vals):
                out[off + 2 * k:off + 2 * k + 2] = _pack_half(val)
        elif kind == "i":
            if typ != "4u8":
                raise ValueError(f"unsupported bone index type {typ}")
            out[off:off + 4] = bytes(bones)
        elif kind == "w":
            if typ not in ("4u8n", "4u8"):
                raise ValueError(f"unsupported weight type {typ}")
            out[off:off + 4] = bytes(weights)
        else:
            raise ValueError(f"unsupported VFMT token {tok}")
    return bytes(out)


def encode_mesh(vf: "rsfmt.VFormat", positions, normals, binormals, uvs,
                triangles, bones=(0, 0, 0, 0), weights=(255, 0, 0, 0)):
    vbuf = bytearray(len(positions) * vf.stride)
    for i in range(len(positions)):
        b = encode_vertex(vf, positions[i], normals[i], binormals[i], uvs[i],
                          bones=bones, weights=weights)
        vbuf[i * vf.stride:(i + 1) * vf.stride] = b
    flat = [idx for tri in triangles for idx in tri]
    if len(positions) > 65535:
        raise ValueError(f"mesh has {len(positions)} vertices > ID16 limit")
    ibuf = struct.pack(f"<{len(flat)}H", *flat)
    return bytes(vbuf), ibuf


def degenerate_geometry(vf: "rsfmt.VFormat", vert_count: int = 3):
    """Single hidden zero-area triangle: vert_count identical verts at (0,0,0).

    For MOEG slots with blendshape/morph payloads (has_morph=1), vert_count MUST
    match the original stream vertex count so the engine's morph-target table
    length stays 100% consistent with the vertex buffer.
    """
    n = max(3, int(vert_count))
    vbuf, ibuf = encode_mesh(
        vf,
        positions=[(0.0, 0.0, 0.0)] * n,
        normals=[(0.0, 1.0, 0.0)] * n,
        binormals=[(1.0, 0.0, 0.0)] * n,
        uvs=[(0.0, 0.0)] * n,
        triangles=[(0, 1, 2)],
    )
    return vbuf, ibuf


def moeg_has_morph(moeg: "rsfmt.Moeg") -> bool:
    """Return True if the raw MOEG record carries a per-vertex morph payload."""
    name_bytes = moeg.name.encode("latin-1")
    pos = moeg.raw.find(name_bytes)
    if pos < 0:
        return False
    after_name = pos + len(name_bytes) + 1
    if after_name + 26 > len(moeg.raw):
        return False
    return moeg.raw[after_name + 25] != 0


# ---------------------------------------------------------------------------
# GEOM serialization
# ---------------------------------------------------------------------------

def serialize_vfmt(vf: "rsfmt.VFormat") -> bytes:
    raw = vf.string.encode("latin-1")
    return b"TMFV" + struct.pack("<I", len(raw)) + raw + b"\x00"


def serialize_stream(st: "rsfmt.Stream") -> bytes:
    return (b"MRTS" + bytes([st.pad & 0xFF])
            + struct.pack("<IIII", st.field_a, st.count, st.stride, st.vfmt_index)
            + st.data)


def serialize_index(ib: "rsfmt.IndexBuffer") -> bytes:
    return (b"XDNI" + b"\x00" + struct.pack("<II", 0, ib.count)
            + ib.fmt + ib.data)


def serialize_geom_payload(vfmts: Sequence["rsfmt.VFormat"],
                           streams: Sequence["rsfmt.Stream"],
                           indices: Sequence["rsfmt.IndexBuffer"],
                           mesh_raw_fields: Sequence[Sequence[int]],
                           moeg_raws: Sequence[bytes]) -> bytes:
    out = bytearray()
    out += struct.pack("<I", len(vfmts))
    for vf in vfmts:
        out += serialize_vfmt(vf)
    out += struct.pack("<I", len(streams))
    for st in streams:
        out += serialize_stream(st)
    out += struct.pack("<I", len(indices))
    for ib in indices:
        out += serialize_index(ib)
    out += struct.pack("<I", len(mesh_raw_fields))
    for dw in mesh_raw_fields:
        out += struct.pack("<11I", *dw)
    out += struct.pack("<I", len(moeg_raws))
    for rec in moeg_raws:
        out += rec
    return bytes(out)


# ---------------------------------------------------------------------------
# Target selection / injection
# ---------------------------------------------------------------------------

def is_kept_wheel_or_shadow(name: str) -> bool:
    low = name.lower()
    if "shadow" in low:
        return True
    for grp in TIRE_GROUPS:
        if ("|" + grp.lower() + "|") in low:
            return True
    return False


def select_target_slots(g: "rsfmt.Geom") -> Dict[str, dict]:
    """Pick ONE primary painted slot per LOD level.

    Strongly prefer static, non-morphed (has_morph=0) Carpaint slots (such as
    glassShape_Carpaint_LOD1_NoBlends on LOD_12000/LOD_4000 and roofShape on
    LOD_1000/LOD_500) so we never change vertex count on a morph-target mesh.
    """
    targets: Dict[str, dict] = {}
    for lod in LOD_ORDER:
        candidates = []
        for m in g.meshes:
            if not m.name.startswith(lod + "|"):
                continue
            mat = m.material_name or ""
            if mat.startswith("Carpaint"):
                candidates.append(m)
        if not candidates:
            continue
        non_morph = [m for m in candidates if not moeg_has_morph(g.moeg[m.index])]
        pool = non_morph if non_morph else candidates
        roof = [m for m in pool if "|roof|" in m.name]
        chosen = roof[0] if roof else pool[0]
        targets[lod] = {
            "mesh_index": chosen.index,
            "name": chosen.name,
            "material_index": chosen.material_index,
            "material_name": chosen.material_name,
            "vfmt_index": chosen.vfmt_index,
            "stream_index": chosen.stream_index,
            "index_index": chosen.index_index,
            "has_morph": moeg_has_morph(g.moeg[chosen.index]),
            "candidates": [m.index for m in candidates],
        }
    return targets


def inject_into_rsf(template_bytes: bytes, converted: ConvertedMesh, make: int,
                    tire_texture_stem: Optional[str] = None):
    """Inject converted body geometry into a template exterior RSF.

    ``tire_texture_stem`` optionally rewrites the single TEXT-chunk reference
    ``/tireFace.dds\0`` to ``/<stem>.dds\0`` (exact same-length 8-byte stem
    swap, so chunk sizes/alignment never move).
    """
    if tire_texture_stem is not None:
        if (len(tire_texture_stem) != 8 or
                not all(ch.isascii() and (ch.isalnum() or ch == "_")
                        for ch in tire_texture_stem)):
            raise ValueError(
                "tire_texture_stem must be 8 ASCII alphanumeric/underscore "
                f"characters, got {tire_texture_stem!r}")
    tpl = rsfmt.RSFFile(template_bytes)
    if not tpl.geom:
        raise ValueError("template RSF has no GEOM chunk")
    g = tpl.geom
    targets = select_target_slots(g)
    if "LOD_12000" not in targets:
        raise ValueError("template has no LOD_12000 Carpaint slot")
    target_by_mesh = {info["mesh_index"]: lod for lod, info in targets.items()}
    target_set = set(target_by_mesh)

    # Copy original serializable structures (we modify only stream/index payloads
    # and mesh tri_count for targets/collapsed slots).
    vfmts = [rsfmt.VFormat(vf.index, vf.string, list(vf.tokens)) for vf in g.vfmts]
    for vf, orig in zip(vfmts, g.vfmts):
        vf.stride = orig.stride
    # Check that token sizes match template stride.
    for vf in vfmts:
        size = 0
        for tok in vf.tokens:
            s = rsfmt.TYPE_SIZES.get(tok["type"])
            if s is None:
                raise ValueError(f"unknown VFMT token type {tok['type']}")
            size = max(size, tok["offset"] + s)
        if size != vf.stride:
            raise ValueError(f"VFMT {vf.index} computed size {size} != stride {vf.stride}")

    streams = [
        rsfmt.Stream(st.index, st.count, st.stride, st.vfmt_index, bytes(st.data),
                     st.field_a, st.field_b, st.pad)
        for st in g.streams
    ]
    indices = [
        rsfmt.IndexBuffer(ib.index, ib.count, bytes(ib.fmt), bytes(ib.data))
        for ib in g.indices
    ]
    mesh_dws = [list(m.raw_fields) for m in g.meshes]
    for i, m in enumerate(g.meshes):
        if m.stream_index != i or m.index_index != i:
            raise ValueError(f"mesh {i} does not own stream[{m.stream_index}]/index[{m.index_index}]")
        if mesh_dws[i][6] != streams[m.stream_index].vfmt_index:
            raise ValueError(f"mesh {i} vfmt mismatch")
    moeg_raws = [m.raw for m in g.moeg]
    if len(moeg_raws) != len(mesh_dws):
        raise ValueError("MOEG/mesh count mismatch")
    # The final MOEG record in rsf.py absorbs any trailing 16-byte chunk
    # alignment padding from GEOM. Strip that trailing zero padding so we
    # can re-pad cleanly to a 16-byte boundary after rewriting GEOM.
    last_moeg = g.moeg[-1]
    if not moeg_has_morph(last_moeg):
        nb = last_moeg.name.encode("latin-1")
        npos = last_moeg.raw.find(nb)
        if npos >= 0:
            exact_last_len = npos + len(nb) + 1 + 43
            if exact_last_len <= len(moeg_raws[-1]) and all(b == 0 for b in moeg_raws[-1][exact_last_len:]):
                moeg_raws[-1] = moeg_raws[-1][:exact_last_len]

    # Cache encoded geometry per target VFMT index.
    encoded_cache: Dict[int, Tuple[bytes, bytes, int, int]] = {}
    for lod, info in targets.items():
        vfi = info["vfmt_index"]
        if vfi in encoded_cache:
            continue
        vf = vfmts[vfi]
        vbuf, ibuf = encode_mesh(
            vf,
            converted.positions, converted.normals, converted.binormals,
            converted.uvs, converted.triangles,
        )
        encoded_cache[vfi] = (vbuf, ibuf, len(converted.positions), len(converted.triangles))
    deg_cache: Dict[Tuple[int, int], Tuple[bytes, bytes]] = {}

    disposition = []
    kept_indices = []
    collapsed_indices = []
    for i, m in enumerate(g.meshes):
        vfi = mesh_dws[i][6]
        vf = vfmts[vfi]
        if i in target_set:
            vbuf, ibuf, nv, nt = encoded_cache[vfi]
            streams[i].count = nv
            streams[i].stride = vf.stride
            streams[i].vfmt_index = vfi
            streams[i].data = vbuf
            indices[i].count = nt * 3
            indices[i].fmt = b"61DI"
            indices[i].data = ibuf
            mesh_dws[i][5] = nt
            disposition.append("INJECT")
        elif is_kept_wheel_or_shadow(m.name):
            kept_indices.append(i)
            disposition.append("KEEP")
        else:
            # Preserve exact vertex count on morph-enabled slots so MOEG morph
            # vertex tables remain 100% consistent with STRM.count.
            collapse_vc = g.streams[i].count if moeg_has_morph(g.moeg[i]) else 3
            cache_key = (vfi, collapse_vc)
            if cache_key not in deg_cache:
                deg_cache[cache_key] = degenerate_geometry(vf, vert_count=collapse_vc)
            vbuf, ibuf = deg_cache[cache_key]
            streams[i].count = collapse_vc
            streams[i].stride = vf.stride
            streams[i].vfmt_index = vfi
            streams[i].data = vbuf
            indices[i].count = 3
            indices[i].fmt = b"61DI"
            indices[i].data = ibuf
            mesh_dws[i][5] = 1
            collapsed_indices.append(i)
            disposition.append("COLLAPSE")

    payload = serialize_geom_payload(vfmts, streams, indices, mesh_dws, moeg_raws)
    # Pad GEOM chunk payload to 16-byte alignment (matching vanilla RSF chunks
    # so TEXT, SHDR, MATL, and SGRF all begin on 16-byte boundaries).
    pad_len = (-len(payload)) & 15
    if pad_len:
        payload += b"\x00" * pad_len
    chunks_out = [tpl.header]
    for c in tpl.chunks:
        if c.name == "GEOM":
            hdr = c.raw[0:4] + struct.pack("<III", c.a, 16 + len(payload), 16)
            chunks_out.append(hdr + payload)
        else:
            chunks_out.append(c.raw)
    out_bytes = b"".join(chunks_out)
    tire_patched = False
    if tire_texture_stem is not None:
        old_tire = b"/tireFace.dds\x00"
        new_tire = f"/{tire_texture_stem}.dds\x00".encode("ascii")
        if len(new_tire) != len(old_tire):
            raise ValueError("tire texture stem replacement must stay same length")
        before = out_bytes.count(old_tire)
        if before != 1:
            raise ValueError(
                f"expected exactly one {old_tire!r} in built RSF, found {before}")
        out_bytes = out_bytes.replace(old_tire, new_tire)
        if out_bytes.count(old_tire) != 0:
            raise ValueError("old tireFace.dds reference remains after rewrite")
        if out_bytes.count(new_tire) != 1:
            raise ValueError("new tire texture reference count != 1")
        tire_patched = True

    report = {
        "make": make,
        "tire_texture_stem": tire_texture_stem,
        "tire_texture_patched": tire_patched,
        "template_size": len(template_bytes),
        "output_size": len(out_bytes),
        "targets": targets,
        "target_by_mesh": target_by_mesh,
        "kept_indices": kept_indices,
        "collapsed_indices": collapsed_indices,
        "disposition": disposition,
        "converted": converted,
        "template_geom": g,
        "template_chunks": tpl.chunks,
        "template_header": tpl.header,
        "vfmt_strings": [vf.string for vf in vfmts],
    }
    return out_bytes, report


# ---------------------------------------------------------------------------
# Verification of generated RSF
# ---------------------------------------------------------------------------

def verify_output(template_bytes: bytes, out_bytes: bytes, report: dict,
                  cal: Calibration) -> dict:
    tpl = rsfmt.RSFFile(template_bytes)
    out = rsfmt.RSFFile(out_bytes)
    checks = []
    def check(name, cond, detail=""):
        checks.append((name, bool(cond), detail))
        if not cond:
            raise RuntimeError(f"verification failed: {name} {detail}")

    # Container / preserved chunks + 16-byte chunk alignment
    check("magic", out_bytes[:4] == b"RSF\x00")
    check("file_16b_aligned", len(out_bytes) % 16 == 0, f"len={len(out_bytes)}")
    check("chunks_16b_aligned", all((c.offset % 16 == 0 and c.size % 16 == 0) for c in out.chunks))
    check("chunk_names", [c.name for c in out.chunks] == [c.name for c in tpl.chunks],
          str([c.name for c in out.chunks]))
    tire_stem = report.get("tire_texture_stem")
    for ct, co in zip(tpl.chunks, out.chunks):
        if ct.name == "GEOM":
            continue
        if ct.name == "TEXT" and tire_stem:
            expected_text = ct.raw.replace(
                b"/tireFace.dds\x00",
                f"/{tire_stem}.dds\x00".encode("ascii"))
            check(f"chunk_preserved_{ct.name}",
                  expected_text != ct.raw and co.raw == expected_text,
                  f"tire stem {tire_stem!r}: {len(ct.raw)} vs {len(co.raw)}")
        else:
            check(f"chunk_preserved_{ct.name}", ct.raw == co.raw,
                  f"{len(ct.raw)} vs {len(co.raw)}")
    check("header_preserved", out.header == tpl.header)

    g0, g1 = tpl.geom, out.geom
    check("vfmt_count", len(g1.vfmts) == len(g0.vfmts))
    check("vfmt_strings_equal", [v.string for v in g1.vfmts] == [v.string for v in g0.vfmts])
    check("mesh_count", len(g1.meshes) == len(g0.meshes),
          f"{len(g1.meshes)} != {len(g0.meshes)}")
    check("stream_count", len(g1.streams) == len(g0.streams))
    check("index_count", len(g1.indices) == len(g0.indices))
    check("moeg_count", len(g1.moeg) == len(g0.moeg))
    for i in range(len(g0.meshes)):
        if g0.meshes[i].name != g1.meshes[i].name:
            check(f"mesh_name_{i}", False, f"{g0.meshes[i].name} != {g1.meshes[i].name}")
        if i < len(g0.meshes) - 1:
            if g0.meshes[i].material_index != g1.meshes[i].material_index:
                check(f"mesh_mat_{i}", False)
            if g0.moeg[i].raw != g1.moeg[i].raw:
                check(f"moeg_raw_{i}", False)
        else:
            # Last MOEG absorbs 0..15 bytes of GEOM 16-byte chunk alignment padding.
            nb = g0.moeg[i].name.encode("latin-1")
            npos = g0.moeg[i].raw.find(nb)
            exact_len = npos + len(nb) + 1 + 43
            check("moeg_last_core_preserved",
                  g0.moeg[i].raw[:exact_len] == g1.moeg[i].raw[:exact_len])
            check("moeg_last_pad_zero",
                  all(b == 0 for b in g1.moeg[i].raw[exact_len:]) and len(g1.moeg[i].raw) - exact_len < 16)
    check("names_materials_moeg_preserved", True)

    # Kept meshes byte/value identical.
    for i in report["kept_indices"]:
        s0, s1 = g0.streams[i], g1.streams[i]
        ib0, ib1 = g0.indices[i], g1.indices[i]
        check(f"kept_stream_{i}", s0.data == s1.data and s0.count == s1.count
              and s0.stride == s1.stride and s0.vfmt_index == s1.vfmt_index)
        check(f"kept_index_{i}", ib0.data == ib1.data and ib0.count == ib1.count
              and ib0.fmt == ib1.fmt)

    # Collapsed meshes: identical zero verts at origin, 1 degenerate tri,
    # preserving vertex count for morph-enabled MOEG slots.
    for i in report["collapsed_indices"]:
        m = g1.meshes[i]
        vs = g1.mesh_vertices(m)
        idx = g1.mesh_indices(m)
        expected_vc = g0.streams[i].count if moeg_has_morph(g0.moeg[i]) else 3
        ok = (len(vs) == expected_vc and len(idx) == 3 and set(idx) == {0, 1, 2}
              and m.tri_count == 1
              and all(v["pos"] == (0.0, 0.0, 0.0) for v in vs)
              and len({v["pos"] for v in vs}) == 1)
        check(f"collapsed_mesh_{i}", ok, f"vc={len(vs)} expected={expected_vc}")

    # Every morph-enabled slot must retain its exact original vertex count.
    for i in range(len(g0.meshes)):
        if moeg_has_morph(g0.moeg[i]):
            check(f"morph_vcount_preserved_{i}", g1.streams[i].count == g0.streams[i].count,
                  f"{g1.streams[i].count} != {g0.streams[i].count}")

    # Targets: non-empty, valid indices, finite coords, unit normals, winding.
    target_stats = []
    for lod, info in report["targets"].items():
        mi = info["mesh_index"]
        m = g1.meshes[mi]
        vf = g1.vfmts[m.vfmt_index]
        st = g1.streams[m.stream_index]
        check(f"target_stride_{lod}", st.stride == vf.stride ==
              sum_or_offset_size(vf))
        vs = g1.mesh_vertices(m)
        tris = g1.mesh_triangles(m)
        check(f"target_nonempty_{lod}", len(tris) > 0)
        check(f"target_index_count_{lod}", len(g1.mesh_indices(m)) == 3 * m.tri_count)
        # finite + normals
        finite_ok = True
        normal_ok = True
        for v in vs:
            if not all(math.isfinite(x) for x in v["pos"] + v["normal"] + v["uv"]):
                finite_ok = False
            nl = v_len(v["normal"])
            if not (0.98 <= nl <= 1.001):
                normal_ok = False
            if v["binormal"] is not None:
                bl = v_len(v["binormal"])
                if not (0.98 <= bl <= 1.001):
                    normal_ok = False
            if v["weights"] is not None and v["weights"] != (255, 0, 0, 0):
                pass
        check(f"target_finite_{lod}", finite_ok)
        check(f"target_normals_unit_{lod}", normal_ok)
        # Winding face_normal . vertex_normal
        wpos = 0
        wtot = 0
        for ia, ib, ic in tris:
            pa, pb, pc = vs[ia]["pos"], vs[ib]["pos"], vs[ic]["pos"]
            fn = v_cross(v_sub(pb, pa), v_sub(pc, pa))
            if v_len(fn) < 1e-12:
                continue
            ln = v_add(v_add(vs[ia]["normal"], vs[ib]["normal"]), vs[ic]["normal"])
            if v_dot(fn, ln) > 0:
                wpos += 1
            wtot += 1
        check(f"target_winding_{lod}", wtot > 0 and wpos / wtot > 0.99,
              f"{wpos}/{wtot}")
        mn = [min(v["pos"][k] for v in vs) for k in range(3)]
        mx = [max(v["pos"][k] for v in vs) for k in range(3)]
        target_stats.append({
            "lod": lod,
            "mesh_index": mi,
            "name": m.name,
            "material_index": m.material_index,
            "material_name": m.material_name,
            "vfmt_index": m.vfmt_index,
            "stride": vf.stride,
            "vertices": len(vs),
            "triangles": len(tris),
            "winding_positive": wpos,
            "winding_total": wtot,
            "winding_fraction": wpos / max(1, wtot),
            "bbox_min": [round(x, 4) for x in mn],
            "bbox_max": [round(x, 4) for x in mx],
            "stream_has_skin": any(t["name"].startswith("i") for t in vf.tokens),
            "stream_has_binormal": any(t["name"].startswith("b") for t in vf.tokens),
        })
        # check all skinned target verts are rigid root weights
        if any(t["name"].startswith("w") for t in vf.tokens):
            check(f"target_root_weights_{lod}",
                  all(v["bones"] == (0, 0, 0, 0) and v["weights"] == (255, 0, 0, 0)
                      for v in vs))

    # Format sanity across all meshes
    all_finite = True
    for m in g1.meshes:
        for v in g1.mesh_vertices(m):
            if not all(math.isfinite(x) for x in v["pos"] + v["normal"] + v["uv"]):
                all_finite = False
    check("all_vertices_finite", all_finite)

    # Keep tire/wheel/shadow geometry unchanged: every kept slot was verified
    # byte-identical above; also confirm the kept set matches the rule exactly.
    tire_count = len(report["kept_indices"])
    expected_kept = [i for i, m in enumerate(g0.meshes) if is_kept_wheel_or_shadow(m.name)]
    check("tires_kept", report["kept_indices"] == expected_kept and tire_count > 0,
          f"{tire_count} kept slots")
    return {
        "checks_passed": len(checks),
        "targets": target_stats,
        "kept_slots": tire_count,
        "collapsed_slots": len(report["collapsed_indices"]),
    }


def sum_or_offset_size(vf: "rsfmt.VFormat") -> int:
    size = 0
    for tok in vf.tokens:
        s = rsfmt.TYPE_SIZES.get(tok["type"])
        if s is None:
            raise ValueError(tok["type"])
        size = max(size, tok["offset"] + s)
    return size


# ---------------------------------------------------------------------------
# Software orthographic preview renderer (pure Python PNG writer)
# ---------------------------------------------------------------------------

def _write_png(path: str, width: int, height: int, pixels: bytearray) -> None:
    """Write 8-bit RGB PNG from row-major RGB bytearray."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    raw = bytearray()
    stride = width * 3
    for y in range(height):
        raw.append(0)
        raw += pixels[y * stride:(y + 1) * stride]
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 6))
    png += chunk(b"IEND", b"")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(png)


def render_previews(rsf_bytes: bytes, out_dir: str, make: int, lod: str = "LOD_12000") -> List[str]:
    r = rsfmt.RSFFile(rsf_bytes)
    g = r.geom
    if not g:
        return []
    triangles = []  # (p0,p1,p2,mat_name)
    for m in g.meshes:
        # Preview the selected LOD plus that LOD's kept tire/wheel/shadow slots.
        if not m.name.startswith(lod + "|"):
            continue
        vs = g.mesh_vertices(m)
        tris = g.mesh_triangles(m)
        mat = (m.material_name or "").lower()
        if not tris:
            continue
        for a, b, c in tris:
            pa, pb, pc = vs[a]["pos"], vs[b]["pos"], vs[c]["pos"]
            if pa == pb == pc:
                continue
            fn = v_cross(v_sub(pb, pa), v_sub(pc, pa))
            if v_len(fn) < 1e-10:
                continue
            triangles.append((pa, pb, pc, fn, mat))

    def color_for(mat):
        if mat.startswith("carpaint"):
            return (205, 42, 32)  # McQueen paint/eyes atlas
        if "noblends" in mat or "hub" in mat:
            return (135, 138, 145)  # rim/hub metal
        if mat.startswith("tire"):
            return (30, 30, 34)    # tire rubber
        if "alpha" in mat or "glass" in mat or "interior" in mat or "driver" in mat or "bump" in mat:
            return (70, 80, 90)
        return (160, 160, 160)

    # view definitions: name, right vector, up vector, view direction (camera -> scene)
    views = [
        ("side", (0.0, 0.0, 1.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)),
        ("top", (-1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, -1.0, 0.0)),
        ("front", (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, -1.0)),
    ]
    written = []
    for vname, right, up, vdir in views:
        # Project all triangle vertices to 2D for bounds.
        us = []
        vs_ = []
        for pa, pb, pc, fn, mat in triangles:
            for p in (pa, pb, pc):
                us.append(v_dot(p, right))
                vs_.append(v_dot(p, up))
        if not us:
            continue
        umin, umax = min(us), max(us)
        vmin, vmax = min(vs_), max(vs_)
        scale = 200.0  # px per metre
        margin = 24
        W = max(64, int(math.ceil((umax - umin) * scale + 2 * margin)))
        H = max(64, int(math.ceil((vmax - vmin) * scale + 2 * margin)))
        pixels = bytearray([245, 246, 248] * (W * H))
        zbuf = [math.inf] * (W * H)

        # Light roughly from camera + above.
        light = v_norm(v_sub(v_scale(vdir, -0.8), (0.0, -0.45, 0.0)))

        for pa, pb, pc, fn, mat in triangles:
            # Backface cull: front face normal points toward camera (-vdir).
            # (geometric face normal from RSF winding cross(b-a,c-a))
            if v_dot(fn, vdir) >= 0.0:
                continue
            base = color_for(mat)
            shade = 0.42 + 0.58 * max(0.0, v_dot(v_norm(fn), light))
            col = (max(0, min(255, int(base[0] * shade))),
                   max(0, min(255, int(base[1] * shade))),
                   max(0, min(255, int(base[2] * shade))))
            def proj(p):
                u = v_dot(p, right)
                v = v_dot(p, up)
                x = margin + (u - umin) * scale
                y = margin + (vmax - v) * scale
                z = v_dot(p, vdir)  # smaller = closer to camera
                return x, y, z
            x0, y0, z0 = proj(pa)
            x1, y1, z1 = proj(pb)
            x2, y2, z2 = proj(pc)
            minx = max(0, int(math.floor(min(x0, x1, x2))))
            maxx = min(W - 1, int(math.ceil(max(x0, x1, x2))))
            miny = max(0, int(math.floor(min(y0, y1, y2))))
            maxy = min(H - 1, int(math.ceil(max(y0, y1, y2))))
            denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
            if abs(denom) < 1e-12:
                continue
            inv = 1.0 / denom
            for py in range(miny, maxy + 1):
                cy = py + 0.5
                for px in range(minx, maxx + 1):
                    cx = px + 0.5
                    w0 = ((y1 - y2) * (cx - x2) + (x2 - x1) * (cy - y2)) * inv
                    w1 = ((y2 - y0) * (cx - x2) + (x0 - x2) * (cy - y2)) * inv
                    w2 = 1.0 - w0 - w1
                    if w0 < -1e-6 or w1 < -1e-6 or w2 < -1e-6:
                        continue
                    z = w0 * z0 + w1 * z1 + w2 * z2
                    idx = py * W + px
                    if z < zbuf[idx]:
                        zbuf[idx] = z
                        pixels[idx * 3:idx * 3 + 3] = bytes(col)
        path = str(Path(out_dir) / f"{vname}.png")
        _write_png(path, W, H, pixels)
        written.append(path)
    return written


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_report_text(make, cal: Calibration, shapes, excluded, converted,
                      out_bytes, report, verification) -> str:
    lines = []
    lines.append(f"NR2003 -> NASCAR 09 RSF injection: make {make}")
    lines.append(f"output: {len(out_bytes)} bytes (template {report['template_size']} bytes)")
    lines.append("Calibration (NR2003 x=fwd,y=left,z=up -> RSF X=left,Y=up,Z=fwd):")
    lines.append(f"  lateral X = {cal.sx:.9f} * nr_y + {cal.tx:.9f}")
    lines.append(f"  up      Y = {cal.su:.9f} * nr_z + {cal.tu:.9f}")
    lines.append(f"  forward Z = {cal.sl:.9f} * nr_x + {cal.tl:.9f}")
    lines.append(f"  template tire radius={cal.template_radius:.5f} m, ground Y={cal.template_ground_y:.5f}; "
                 f"NR tire radius={cal.nr_radius:.5f} m")
    for key, rr in cal.residuals.items():
        lines.append(f"  {key:7s} mapped {rr['mapped_center']} vs template {rr['template_center']} "
                     f"err={rr['error_norm_m']:.5f} m")
    lines.append(f"NR2003 included shapes ({len(shapes)}):")
    for s in converted.shape_stats:
        lines.append(f"  {s['name']:22s} v={s['emitted_vertices']:4d} t={s['triangles']:4d} "
                     f"tex={s['texture']:10s} bbox={s['bbox_min']}..{s['bbox_max']}")
    lines.append(f"NR2003 excluded shapes: {len(excluded)}")
    lines.append(f"Converted mesh: {len(converted.positions)} verts, {len(converted.triangles)} tris, "
                 f"winding+ {converted.winding_positive}/{converted.winding_total}, "
                 f"radial+ {converted.radial_positive}/{converted.radial_total}, "
                 f"binormal agrees with -dpdv {converted.binormal_uv_agreement*100:.1f}%")
    lines.append(f"bbox RSF: {[round(x,4) for x in converted.bbox_min]} .. {[round(x,4) for x in converted.bbox_max]}")
    lines.append("Injected target slots:")
    for t in verification["targets"]:
        lines.append(f"  {t['lod']:9s} slot {t['mesh_index']:3d} mat {t['material_index']:2d} "
                     f"{t['material_name']:16s} vf={t['vfmt_index']} stride={t['stride']} "
                     f"v={t['vertices']} t={t['triangles']} winding+={t['winding_positive']}/{t['winding_total']} "
                     f"bbox={t['bbox_min']}..{t['bbox_max']}")
    lines.append(f"Slot dispositions: injected={len(report['targets'])}, "
                 f"kept_tires/shadow={len(report['kept_indices'])}, "
                 f"collapsed={len(report['collapsed_indices'])}")
    lines.append(f"Verification: {verification['checks_passed']} checks passed")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Convert NR2003 make_a.3do body into NASCAR 09 exterior RSF")
    ap.add_argument("--zip", required=True, help="PCRS2006.zip (loose make_a.3do source)")
    ap.add_argument("--make", type=int, default=4, help="NR2003 carMakeIdx (default 4 = McQueen)")
    ap.add_argument("--template-rsf", required=True, help="NASCAR 09 template exterior.rsf")
    ap.add_argument("--out", required=True, help="output RSF path")
    ap.add_argument("--preview-dir", default=None,
                    help="optional directory for side.png/top.png/front.png previews")
    ap.add_argument("--json", default=None, help="optional JSON report path")
    ap.add_argument("--tire-texture-stem", default=None,
                    help="optional 8-char tire texture stem; rewrites "
                         "/tireFace.dds to /<stem>.dds in the TEXT chunk")
    args = ap.parse_args(argv)

    try:
        if args.make < 0 or args.make > 9:
            raise ValueError("--make must be in 0..9")
        template_bytes = Path(args.template_rsf).read_bytes()
        tpl = rsfmt.RSFFile(template_bytes)
        if not tpl.geom:
            raise ValueError("template RSF has no GEOM chunk")

        data_3do = read_make_a_3do_from_zip(args.zip)
        archive = threedo.parse_3do(data_3do)
        # Validate the requested carMakeIdx exists.
        states = [o for o in archive.objects_list
                  if o.cls == "StateSwitchDescriptor"
                  and o.fields.get("state_name") == "carMakeIdx"]
        if not states:
            raise ValueError("make_a.3do has no carMakeIdx state switch")
        n_states = len(states[0].fields.get("children", []))
        if args.make >= n_states:
            raise ValueError(f"make {args.make} out of range (make_a.3do has {n_states} states)")

        nr_wheels = extract_nr_wheels(archive, args.make)
        template_wheels = measure_template_wheels(tpl.geom)
        shapes, excluded, _all_shapes = extract_nr_body_shapes(archive, args.make)
        cal = calibrate(nr_wheels, template_wheels, tpl.geom, shapes=shapes)
        converted = convert_shapes(shapes, cal)
        out_bytes, report = inject_into_rsf(
            template_bytes, converted, args.make,
            tire_texture_stem=args.tire_texture_stem)
        verification = verify_output(template_bytes, out_bytes, report, cal)

        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(out_bytes)

        previews = []
        if args.preview_dir:
            Path(args.preview_dir).mkdir(parents=True, exist_ok=True)
            previews = render_previews(out_bytes, args.preview_dir, args.make)

        print(build_report_text(args.make, cal, shapes, excluded, converted,
                                out_bytes, report, verification))
        if previews:
            print("Previews: " + ", ".join(previews))

        if args.json:
            doc = {
                "make": args.make,
                "output": str(out_path),
                "output_size": len(out_bytes),
                "template_size": len(template_bytes),
                "calibration": cal.to_dict(),
                "residuals": cal.residuals,
                "included_shapes": converted.shape_stats,
                "excluded_shapes": excluded,
                "converted": {
                    "vertices": len(converted.positions),
                    "triangles": len(converted.triangles),
                    "winding_positive": converted.winding_positive,
                    "winding_total": converted.winding_total,
                    "radial_positive": converted.radial_positive,
                    "radial_total": converted.radial_total,
                    "binormal_uv_agreement": converted.binormal_uv_agreement,
                    "bbox_min": list(converted.bbox_min),
                    "bbox_max": list(converted.bbox_max),
                },
                "verification": verification,
                "disposition": {
                    "target_slots": report["targets"],
                    "kept_indices": report["kept_indices"],
                    "collapsed_indices": report["collapsed_indices"],
                },
                "previews": previews,
            }
            Path(args.json).parent.mkdir(parents=True, exist_ok=True)
            Path(args.json).write_text(json.dumps(doc, indent=2), encoding="utf-8")
        return 0
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
