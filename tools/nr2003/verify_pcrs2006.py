"""End-to-end verification of the NR2003 PCRS2006 toolkit.

Usage:
    python tools/nr2003/verify_pcrs2006.py <PCRS2006.zip> [out_dir]

Reads the external zip read-only and writes test artefacts to
`work/nr2003_test/` (git-ignored).  Verifies:
  * PCRS2006.dat: 99 entries, 14 PKWARE-DCL compressed .3do/.cam files,
    all decompress to their declared uncompressed sizes.
  * All 84 .cup.car files: FRAC chunks, CINI metadata, CTEX (4096x2048
    DXT1) and CREW (512x512 DXT1) MIP chains; decodes every paint scheme
    texture and checks it is non-blank.  Saves PNGs for McQueen, King,
    Hicks (+ a few roster cars).
  * 3DO files: loose make_a.3do (10 car makes), make_a_ui.3do, and DAT
    copies of make_a / make_a_ui / wheels / pacecar / shadow / pieces.
  * OBJ exports for car_make 0, 4, 5, 6 and pacecar, validating vertices,
    UVs, normals, faces, bounding boxes and materials.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import zipfile
from collections import Counter
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from car_reader import (  # noqa: E402
    CupCar,
    build_roster_manifest,
    image_stats,
    load_cars_from_zip,
    parse_cars_lst,
)
from dat_reader import DatArchive  # noqa: E402
from mip_reader import MipTexture  # noqa: E402
import threedo_reader as tr  # noqa: E402


class Checks:
    def __init__(self):
        self.items = []
        self.failed = 0

    def check(self, name: str, cond: bool, detail: str = "") -> bool:
        ok = bool(cond)
        self.items.append({"name": name, "ok": ok, "detail": detail})
        if not ok:
            self.failed += 1
            print(f"FAIL: {name} {detail}")
        return ok

    def as_list(self):
        return self.items


def read_zip_entry(z: zipfile.ZipFile, suffix: str) -> bytes:
    for info in z.infolist():
        nm = info.filename.replace("\\", "/")
        if nm.lower().endswith(suffix.lower()):
            return z.read(info.filename)
    raise KeyError(suffix)


def validate_obj_file(path: Path, min_faces: int = 500, require_car_size: bool = True) -> dict:
    verts = []
    vts = []
    vns = []
    faces = []
    objects = 0
    materials = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("v "):
            verts.append(tuple(map(float, line.split()[1:4])))
        elif line.startswith("vt "):
            vts.append(tuple(map(float, line.split()[1:3])))
        elif line.startswith("vn "):
            vns.append(tuple(map(float, line.split()[1:4])))
        elif line.startswith("o "):
            objects += 1
        elif line.startswith("usemtl "):
            materials.add(line[7:].strip())
        elif line.startswith("f "):
            corners = line.split()[1:]
            face = []
            for c in corners:
                a, b, d = c.split("/")
                face.append((int(a), int(b), int(d)))
            faces.append(face)
    max_v = max((i[0] for f in faces for i in f), default=0)
    max_vt = max((i[1] for f in faces for i in f), default=0)
    max_vn = max((i[2] for f in faces for i in f), default=0)
    min_v = min((i[0] for f in faces for i in f), default=0)
    bmin = [min(v[k] for v in verts) for k in range(3)]
    bmax = [max(v[k] for v in verts) for k in range(3)]
    size = [bmax[k] - bmin[k] for k in range(3)]
    us = [t[0] for t in vts]
    vs = [t[1] for t in vts]
    return {
        "file": str(path),
        "bytes": path.stat().st_size,
        "objects": objects,
        "vertices": len(verts),
        "uvs": len(vts),
        "normals": len(vns),
        "faces": len(faces),
        "materials": sorted(materials),
        "index_range_ok": (min_v >= 1 and max_v <= len(verts) and max_vt <= len(vts)
                           and max_vn <= len(vns)),
        "bbox_min": [round(x, 4) for x in bmin],
        "bbox_max": [round(x, 4) for x in bmax],
        "bbox_size": [round(x, 4) for x in size],
        "uv_range": [round(min(us), 4), round(max(us), 4),
                     round(min(vs), 4), round(max(vs), 4)],
        "ok": bool(
            len(verts) > 300
            and len(faces) >= min_faces
            and len(vts) == len(verts)
            and len(vns) == len(verts)
            and min_v >= 1
            and max_v <= len(verts)
            and max_vt <= len(vts)
            and max_vn <= len(vns)
            and len(materials) > 0
            and (not require_car_size or (
                2.0 < size[0] < 6.5
                and 1.5 < size[1] < 3.5
                and 0.5 < size[2] < 3.0
            ))
        ),
    }


def per_make_variant_table(archive: tr.Archive, make_labels: dict) -> list:
    cm = tr.find_state_switches(archive, "carMakeIdx")[0]
    rows = []
    for make, child in enumerate(cm.fields["children"]):
        seen = set()
        shapes = []
        for o in tr.walk(child):
            if o.cls == "ShapeDescriptor" and o.handle not in seen:
                seen.add(o.handle)
                shapes.append(o)
        body = []
        shared = []
        for s in shapes:
            nm = s.fields.get("name") or ""
            if nm.startswith(("tire", "f_rims", "drive_st", "wheel_st")):
                shared.append(s)
            else:
                body.append(s)
        body_verts = body_tris = 0
        texs = set()
        glass = []
        eyes = []
        bmin = [1e9] * 3
        bmax = [-1e9] * 3
        names = []
        primary_tex = set()
        for s in body:
            m = tr.extract_shape_mesh(s)
            nm = s.fields.get("name") or ""
            names.append(nm)
            body_verts += m.source_vertex_count
            body_tris += len(m.triangles)
            for t in m.texture_slots:
                if t:
                    texs.add(t)
            if m.texture_primary:
                primary_tex.add(m.texture_primary)
            if nm.startswith("glas_"):
                glass.append({
                    "shape": nm,
                    "primary_texture": m.texture_primary,
                    "texture_slots": m.texture_slots,
                    "vertices": m.source_vertex_count,
                    "triangles": len(m.triangles),
                })
            if "eye" in nm:
                us = [u for u, v in m.uvs]
                vs = [v for u, v in m.uvs]
                eyes.append({
                    "shape": nm,
                    "primary_texture": m.texture_primary,
                    "vertices": m.source_vertex_count,
                    "triangles": len(m.triangles),
                    "uv_bbox": [round(min(us), 3), round(min(vs), 3),
                                round(max(us), 3), round(max(vs), 3)] if us else None,
                })
            for p in m.positions:
                for k in range(3):
                    bmin[k] = min(bmin[k], p[k])
                    bmax[k] = max(bmax[k], p[k])
        rows.append({
            "make": make,
            "label": make_labels.get(make, ""),
            "body_shapes": names,
            "body_shape_count": len(body),
            "body_vertices": body_verts,
            "body_triangles": body_tris,
            "body_bbox_min": [round(x, 3) for x in bmin],
            "body_bbox_max": [round(x, 3) for x in bmax],
            "body_bbox_size": [round(bmax[k] - bmin[k], 3) for k in range(3)],
            "body_textures": sorted(texs),
            "primary_textures": sorted(primary_tex),
            "glass": glass,
            "eyes": eyes,
            "shared_shapes": sorted((s.fields.get("name") or "") for s in shared),
        })
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("zip_path")
    ap.add_argument("out_dir", nargs="?", default="work/nr2003_test")
    ap.add_argument("--skip-all-textures", action="store_true",
                    help="only decode/save the focused McQueen/King/Hicks textures")
    args = ap.parse_args(argv)

    zip_path = Path(args.zip_path)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "textures").mkdir(exist_ok=True)
    (out_dir / "dat").mkdir(exist_ok=True)
    (out_dir / "obj").mkdir(exist_ok=True)

    t0 = time.time()
    checks = Checks()

    with zipfile.ZipFile(zip_path) as z:
        # ------------------------------------------------------------------
        # 1. PCRS2006.dat
        # ------------------------------------------------------------------
        print("[1/4] PCRS2006.dat ...")
        dat_bytes = read_zip_entry(z, "PCRS2006/PCRS2006.dat")
        dat = DatArchive(dat_bytes)
        dat_manifest = dat.manifest()
        (out_dir / "dat_manifest.json").write_text(json.dumps(dat_manifest, indent=2),
                                                    encoding="utf-8")
        checks.check("dat entry count == 99", len(dat) == 99, f"got {len(dat)}")
        comp_entries = [e for e in dat if e.compressed]
        checks.check("dat compressed entries == 14", len(comp_entries) == 14,
                     f"got {len(comp_entries)}")
        checks.check("dat TOC end == 0xb8c",
                     dat.entries[0].toc_offset == 0x0A and dat.entries[0].offset == 0xB8C,
                     f"first data offset {dat.entries[0].offset:#x}")
        dat_decoded = {}
        for e in comp_entries:
            data = dat.read(e.name)
            dat_decoded[e.name] = data
            if len(data) != e.uncompressed_size:
                checks.check(f"dat decode {e.name}", False,
                             f"{len(data)} != {e.uncompressed_size}")
        checks.check("dat 14 DCL entries decompress to declared size",
                     len(dat_decoded) == 14 and all(
                         len(dat_decoded[e.name]) == e.uncompressed_size for e in comp_entries))
        # extract the 3DO/cam entries used by the 3D pipeline
        for name in ["make_a.3do", "make_a_ui.3do", "make_a_pieces.3do",
                     "make_a_shadow.3do", "pacecar.3do", "wheels.3do",
                     "wheels_pace.3do", "make_a.cam", "pacecar.cam"]:
            (out_dir / "dat" / name).write_bytes(dat.read(name))
        # compare loose make_a / make_a_ui with DAT copies
        loose_make_a = read_zip_entry(z, "PCRS2006/make_a.3do")
        loose_make_ui = read_zip_entry(z, "PCRS2006/make_a_ui.3do")
        dat_make_a = dat.read("make_a.3do")
        dat_make_ui = dat.read("make_a_ui.3do")
        checks.check("loose make_a.3do differs from DAT make_a.3do",
                     loose_make_a != dat_make_a,
                     f"loose {len(loose_make_a)} vs dat {len(dat_make_a)}")
        checks.check("loose make_a.3do 10-make 4.2MB vs DAT 4-make 11.1MB",
                     len(loose_make_a) == 4209861 and len(dat_make_a) == 11142762,
                     f"{len(loose_make_a)} / {len(dat_make_a)}")
        # loose MIP overrides in the zip root (not the DAT copies)
        loose_mips = {}
        for mip_name in ["fastgdyr_wc.mip", "mediumgdyr_wc.mip", "slowgdyr_wc.mip",
                         "shiny.mip", "shiny_windows.mip", "light.mip", "netting.mip",
                         "netting2.mip", "s_foam.mip", "shifter.mip"]:
            blob = read_zip_entry(z, "PCRS2006/" + mip_name)
            mt = MipTexture.from_bytes(blob)
            md = mt.metadata()
            loose_mips[mip_name] = {
                "bytes": len(blob),
                "width": md["width"],
                "height": md["height"],
                "format": md["format"],
                "stored_levels": md["stored_levels"],
                "trailing_bytes": md["trailing_bytes"],
                "same_as_dat": blob == dat.read(mip_name),
            }
        (out_dir / "loose_mips.json").write_text(json.dumps(loose_mips, indent=2),
                                                 encoding="utf-8")
        checks.check("loose MIP overrides all parse; fastgdyr_wc 1024x512 + 1048560 trailing bytes",
                     all(v["stored_levels"] >= 1 for v in loose_mips.values())
                     and loose_mips["fastgdyr_wc.mip"]["width"] == 1024
                     and loose_mips["fastgdyr_wc.mip"]["trailing_bytes"] == 1048560
                     and loose_mips["shiny.mip"]["width"] == 2048)
        checks.check("loose tire/shiny MIPs override older DAT textures",
                     not loose_mips["fastgdyr_wc.mip"]["same_as_dat"]
                     and not loose_mips["shiny.mip"]["same_as_dat"]
                     and loose_mips["light.mip"]["same_as_dat"])

        # ------------------------------------------------------------------
        # 2. Cars, roster, textures
        # ------------------------------------------------------------------
        print("[2/4] .cup.car metadata and textures ...")
        manifest = build_roster_manifest(str(zip_path))
        (out_dir / "car_manifest.json").write_text(json.dumps(manifest, indent=2),
                                                    encoding="utf-8")
        checks.check("84 .cup.car files parsed", manifest["cup_car_file_count"] == 84,
                     str(manifest["cup_car_file_count"]))
        checks.check("Cars.lst roster 84 entries, 43 active, 41 inactive",
                     manifest["active_count"] == 43 and manifest["inactive_count"] == 41,
                     f"{manifest['active_count']}/{manifest['inactive_count']}")
        checks.check("no Cars.lst entries missing a .cup.car",
                     manifest["roster_missing_files"] == [],
                     str(manifest["roster_missing_files"]))

        cars = load_cars_from_zip(str(zip_path))
        active_by_make = Counter()
        inactive_by_make = Counter()
        for r in manifest["roster_cars_lst"]:
            if r["active"]:
                active_by_make[r["car_make"]] += 1
            else:
                inactive_by_make[r["car_make"]] += 1
        make_summary = {
            "active_by_make": {str(k): active_by_make.get(k, 0) for k in range(10)},
            "inactive_by_make": {str(k): inactive_by_make.get(k, 0) for k in range(10)},
            "all_by_make": {
                str(k): active_by_make.get(k, 0) + inactive_by_make.get(k, 0)
                for k in range(10)
            },
            "active": [r for r in manifest["roster_cars_lst"] if r["active"]],
            "inactive": [r for r in manifest["roster_cars_lst"] if not r["active"]],
        }
        (out_dir / "roster_breakdown.json").write_text(
            json.dumps(make_summary, indent=2), encoding="utf-8")

        # header-level verification for all 84 cars
        all_dims_ok = True
        for name, car in cars.items():
            ctex = car.livery_texture()
            crew = car.crew_texture()
            ok = (
                ctex.width == 4096 and ctex.height == 2048 and ctex.format == 10
                and ctex.mip_count == 13 and len(ctex.levels) == 13
                and crew.width == 512 and crew.height == 512 and crew.format == 10
                and crew.mip_count == 10 and len(crew.levels) == 10
            )
            if not ok:
                all_dims_ok = False
                checks.check(f"texture header {name}", False)
        checks.check("all 84 CTEX=4096x2048 DXT1/13mips, CREW=512x512 DXT1/10mips",
                     all_dims_ok)

        # focused detailed decodes + PNG output
        focus = ["mcq.cup.car", "king.cup.car", "Hicks.cup.car",
                 "11Shortclutch.cup.car", "36Carbureski.cup.car", "Racingtire.cup.car"]
        focus_stats = {}
        for fname in focus:
            car = cars[fname]
            stem = fname[:-len(".cup.car")] if fname.endswith(".cup.car") else fname
            livery = car.livery_image()
            crew = car.crew_image()
            lp = out_dir / "textures" / f"{stem}_ctex.png"
            cp = out_dir / "textures" / f"{stem}_crew.png"
            livery.save(lp)
            crew.save(cp)
            ls = image_stats(livery)
            cs = image_stats(crew)
            focus_stats[fname] = {"livery": ls, "crew": cs,
                                   "livery_png": str(lp), "crew_png": str(cp)}
            if fname in ("mcq.cup.car", "king.cup.car", "Hicks.cup.car"):
                checks.check(f"{fname} CTEX decodes 4096x2048 non-blank",
                             ls["width"] == 4096 and ls["height"] == 2048
                             and ls["nonblank_ratio_128"] > 0.2
                             and ls["unique_colors"] > 500,
                             str(ls))
                checks.check(f"{fname} CREW decodes 512x512 non-blank",
                             cs["width"] == 512 and cs["height"] == 512
                             and cs["nonblank_ratio_128"] > 0.2
                             and cs["unique_colors"] > 20,
                             str(cs))
        (out_dir / "focus_texture_stats.json").write_text(
            json.dumps(focus_stats, indent=2), encoding="utf-8")

        # decode all 84 paint schemes (and crew textures) for verification
        atlas_stats = {}
        if not args.skip_all_textures:
            t = time.time()
            worst_nonblank = 1.0
            worst_car = ""
            min_colors = 10 ** 9
            crew_min_colors = 10 ** 9
            for i, (name, car) in enumerate(cars.items()):
                ls = image_stats(car.livery_image())
                cs = image_stats(car.crew_image())
                atlas_stats[name] = {"livery": ls, "crew": cs}
                if ls["nonblank_ratio_128"] < worst_nonblank:
                    worst_nonblank = ls["nonblank_ratio_128"]
                    worst_car = name
                min_colors = min(min_colors, ls["unique_colors"])
                crew_min_colors = min(crew_min_colors, cs["unique_colors"])
                if (ls["width"], ls["height"]) != (4096, 2048) or ls["nonblank_ratio_128"] < 0.05:
                    checks.check(f"{name} CTEX non-blank", False, str(ls))
                if (cs["width"], cs["height"]) != (512, 512) or cs["unique_colors"] < 5:
                    checks.check(f"{name} CREW decode", False, str(cs))
            checks.check("all 84 CTEX + CREW textures decoded non-blank",
                         len(atlas_stats) == 84 and min_colors > 50
                         and crew_min_colors >= 5,
                         f"min colors ctex={min_colors} crew={crew_min_colors}; "
                         f"worst nonblank {worst_nonblank} ({worst_car})")
            (out_dir / "all_texture_stats.json").write_text(
                json.dumps({"cars": atlas_stats,
                            "min_livery_colors": min_colors,
                            "min_crew_colors": crew_min_colors,
                            "worst_nonblank": worst_nonblank,
                            "worst_nonblank_car": worst_car,
                            "seconds": round(time.time() - t, 1)}, indent=2),
                encoding="utf-8")
            print(f"   decoded 84 CTEX + 84 CREW in {time.time() - t:.1f}s")

        # ------------------------------------------------------------------
        # 3. 3DO parsing
        # ------------------------------------------------------------------
        print("[3/4] 3DO parsing ...")
        z3do = {
            "make_a_loose.3do": loose_make_a,
            "make_a_ui_loose.3do": loose_make_ui,
        }
        for entry_name in ["make_a.3do", "make_a_ui.3do", "make_a_pieces.3do",
                           "make_a_shadow.3do", "pacecar.3do", "wheels.3do"]:
            z3do["dat_" + entry_name.replace(".3do", ".3do")] = dat.read(entry_name)

        archives = {}
        three_summary = {}
        for label, blob in z3do.items():
            ar = tr.parse_3do(blob)
            archives[label] = ar
            classes = tr.object_class_counts(ar)
            three_summary[label] = {
                "bytes": len(blob),
                "objects": len(ar.objects_list),
                "root": {"class": ar.root.cls, "handle": ar.root.handle},
                "classes": classes,
                "state_switches": tr.state_switch_summary(ar),
                "textures": sorted({
                    t for o in ar.objects_list if o.cls == "ShapeDescriptor"
                    for t in tr.material_textures(o.fields.get("appearance"))
                }),
            }
            checks.check(f"3DO exact parse {label}",
                         len(ar.objects_list) > 0 and ar.r.pos == len(blob),
                         f"{len(ar.objects_list)} objects, {ar.r.pos}/{len(blob)} bytes")
        (out_dir / "3do_summary.json").write_text(
            json.dumps(three_summary, indent=2), encoding="utf-8")

        loose_ar = archives["make_a_loose.3do"]
        cm = tr.find_state_switches(loose_ar, "carMakeIdx")
        checks.check("loose make_a.3do has 1 carMakeIdx with 10 states",
                     len(cm) == 1 and cm[0].fields["state_count"] == 10)
        checks.check("loose make_a.3do root cockpitView -> carMakeIdx",
                     loose_ar.root.cls == "StateSwitchDescriptor"
                     and loose_ar.root.fields["state_name"] == "cockpitView"
                     and len(loose_ar.root.fields["children"]) == 3)
        # loose make_a_ui has 10 states but states 5..9 fall back to body_0
        ui_ar = archives["make_a_ui_loose.3do"]
        uicm = tr.find_state_switches(ui_ar, "carMakeIdx")[0]
        ui_state_bodies = []
        for ch in uicm.fields["children"]:
            seen = set()
            body_name = ""
            for o in tr.walk(ch):
                if o.cls == "ShapeDescriptor" and o.handle not in seen:
                    seen.add(o.handle)
                    nm = o.fields.get("name") or ""
                    if nm.startswith("body_") and not nm.endswith("_roof"):
                        body_name = nm.split("_")[1]
                        break
            ui_state_bodies.append(body_name)
        checks.check("make_a_ui states 5..9 fall back to body_0",
                     ui_state_bodies == ["4", "6", "7", "5", "1", "0", "0", "0", "0", "0"],
                     str(ui_state_bodies))

        # ------------------------------------------------------------------
        # 4. OBJ exports
        # ------------------------------------------------------------------
        print("[4/4] OBJ exports ...")
        make_labels = {
            0: "generic stock A (body_4)",
            1: "generic stock B (body_6)",
            2: "generic character w/ eyes+exhaust (body_7)",
            3: "generic stock C (body_5)",
            4: "Lightning McQueen (body_1)",
            5: "Strip Weathers / The King (body_2)",
            6: "Chick Hicks (body_3)",
            7: "generic stock C + tall spoiler (body_5 tall)",
            8: "generic stock D (body_8)",
            9: "VIN / generic stock E (body_0)",
        }
        export_results = {}
        for make in (0, 4, 5, 6):
            out_obj = out_dir / "obj" / f"make{make}.obj"
            stats = tr.export_obj(loose_ar, out_obj, make=make,
                                  source_name=f"make_a.3do (make {make})")
            val = validate_obj_file(out_obj)
            export_results[f"make{make}"] = {"export": {k: v for k, v in stats.items()
                                                         if k != "shape_stats"},
                                              "validation": val}
            checks.check(f"OBJ make {make} valid ({val['vertices']}v/{val['faces']}f)",
                         val["ok"], str(val))
        # pacecar
        pace_ar = archives["dat_pacecar.3do"]
        pace_obj = out_dir / "obj" / "pacecar.obj"
        pace_stats = tr.export_obj(pace_ar, pace_obj, source_name="pacecar.3do")
        pace_val = validate_obj_file(pace_obj)
        export_results["pacecar"] = {"export": {k: v for k, v in pace_stats.items()
                                                 if k != "shape_stats"},
                                      "validation": pace_val}
        checks.check("OBJ pacecar valid", pace_val["ok"], str(pace_val))
        # extra exports: DAT 4-make stock model + UI model + wheels
        for make in (0, 1, 2, 3):
            out_obj = out_dir / "obj" / f"make_a_dat_make{make}.obj"
            stats = tr.export_obj(archives["dat_make_a.3do"], out_obj, make=make,
                                  source_name="DAT make_a.3do")
            val = validate_obj_file(out_obj)
            export_results[f"dat_make{make}"] = {
                "export": {k: v for k, v in stats.items() if k != "shape_stats"},
                "validation": val}
        checks.check("OBJ DAT make_a (4 makes) exports valid",
                     all(export_results[f"dat_make{m}"]["validation"]["ok"] for m in range(4)))
        wheels_obj = out_dir / "obj" / "wheels.obj"
        tr.export_obj(archives["dat_wheels.3do"], wheels_obj, source_name="wheels.3do")
        wheels_val = validate_obj_file(wheels_obj, min_faces=100, require_car_size=False)
        checks.check("OBJ wheels.3do valid", wheels_val["ok"], str(wheels_val))
        export_results["wheels"] = {"validation": wheels_val}
        (out_dir / "obj_exports.json").write_text(json.dumps(export_results, indent=2),
                                                  encoding="utf-8")

        variants = per_make_variant_table(loose_ar, make_labels)
        (out_dir / "make_variants.json").write_text(json.dumps(variants, indent=2),
                                                     encoding="utf-8")

    summary = {
        "zip": str(zip_path),
        "seconds": round(time.time() - t0, 1),
        "checks_total": len(checks.items),
        "checks_failed": checks.failed,
        "checks": checks.items,
        "dat": {"entries": len(dat), "compressed": len(comp_entries),
                "toc_end": 0xB8C},
        "cars": {"count": 84, "active": manifest["active_count"],
                 "inactive": manifest["inactive_count"]},
        "makes": {
            str(k): {
                "label": make_labels[k],
                "body_shapes": variants[k]["body_shapes"],
                "body_vertices": variants[k]["body_vertices"],
                "body_triangles": variants[k]["body_triangles"],
            } for k in range(10)
        },
        "exports": {k: v["validation"] for k, v in export_results.items()},
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(f"\nChecks: {len(checks.items) - checks.failed}/{len(checks.items)} passed "
          f"in {time.time() - t0:.1f}s")
    for k in ("make0", "make4", "make5", "make6", "pacecar"):
        v = export_results[k]["validation"]
        print(f"  {k:<8} v={v['vertices']:>5} vt={v['uvs']:>5} vn={v['normals']:>5} "
              f"f={v['faces']:>5} bbox={v['bbox_size']} ok={v['ok']}")
    return 0 if checks.failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
