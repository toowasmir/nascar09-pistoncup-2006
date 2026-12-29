# NR2003 `.3do` → NASCAR 09 `.rsf` 3D Car Body Converter Notes

Phase 2 PoC for the Piston Cup 2006 mod: converts a chosen loose-PCRS2006
`make_a.3do` `carMakeIdx` body (tested with make 0 Stock, 4 Lightning McQueen,
5 The King, 6 Chick Hicks; all 10 mod makes also run) into the NASCAR 09
`sprint\ford\ford_exterior.rsf` template.

Tool: [`tools/convert/threedo_to_rsf.py`](../tools/convert/threedo_to_rsf.py)
(existing readers [`tools/nr2003/threedo_reader.py`](../tools/nr2003/threedo_reader.py),
[`tools/nascar09/bgfa.py`](../tools/nascar09/bgfa.py) and
[`tools/nascar09/rsf.py`](../tools/nascar09/rsf.py) are imported read-only).

```powershell
python tools/convert/threedo_to_rsf.py `
  --zip "C:\Users\msbas\Desktop\Piston Cup 2006 + patcher by racerspeed22\PCRS2006.zip" `
  --make 4 --template-rsf work/poc_mcqueen/template_ford_exterior.rsf `
  --out work/poc_mcqueen/ford_exterior.rsf `
  --preview-dir work/poc_mcqueen --json work/poc_mcqueen/make4_report.json
```

The zip source is always the **loose override** `PCRS2006/make_a.3do`
(4,209,861 bytes, 10 makes), not the 4-make copy inside `PCRS2006.dat`.
The template is extracted read-only from the ISO archive `qkl_fe2ig.ast`
(entry `sprint\ford\ford_exterior.rsf`, 699,056 bytes, MD5
`beab2f882280bb2ac8f3fce9599f8259`).

---

## 1. Template Inspection (`ford_exterior.rsf`)

### 1.1 Container and counts

```
RSF size=699056 source='F:\NASCAR09\Assets\Common\GameData\Vehicles\Models\exterior\COT_exterior.mb'
  chunk INFO @0x000010 a=0 size=0x60   payload=80
  chunk JOBN @0x000070 a=0 size=0x20   payload=16
  chunk GEOM @0x000090 a=2 size=0x97530 payload=619808
  chunk TEXT @0x0975c0 a=0 size=0x8f0  payload=2272   (22 textures)
  chunk SHDR @0x097eb0 a=0 size=0x130  payload=288    (5 shaders)
  chunk MATL @0x097fe0 a=1 size=0x1a50 payload=6720   (39 materials)
  chunk SGRF @0x099a30 a=0 size=0x11080 payload=69744  (415 nodes: 7 Group, 209 Transform, 37 Joint, 1 Lattice, 161 Renderable)
geometry: vfmts=5 streams=161 index_buffers=161 meshes=161 moeg=161
  vertices=19281 triangles=18661
```

LOD/group counts: `LOD_12000` 53 meshes, `LOD_4000` 52, `LOD_1000` 29,
`LOD_500` 20, `LOD_40` 4 (tires only), plus 3 un-grouped slots
(`bodyShape` #44, `engineShape` #59, `alphaBitsShape` #152). Every mesh has
its own STRM/INDX/MESH/MOEG record at the same index (`stream_index ==
index_index == mesh.index`), all index buffers are `ID16` (`b"61DI"`,
`index_count == 3 * tri_count`).

### 1.2 VFMT table (all 5 formats)

| VFMT | Stride | Exact descriptor string | Skin (i/w) | Binormal (b) | UV token |
|---:|---:|---|---|---|---|
| 0 | 32 | `p0:00:00:4f16 n0:08:00:3s10n b0:0C:00:3s10n t0:10:00:4f16 i0:18:00:4u8 w0:1C:00:4u8n` | yes | yes | 4f16 (2 UV pairs) |
| 1 | 28 | `p0:00:00:4f16 n0:08:00:3s10n t0:0C:00:4f16 i0:14:00:4u8 w0:18:00:4u8n` | yes | no | 4f16 |
| 2 | 20 | `p0:00:00:4f16 n0:08:00:3s10n t0:0C:00:4f16` | no | no | 4f16 |
| 3 | 16 | `p0:00:00:4f16 n0:08:00:3s10n t0:0C:00:2f16` | no | no | 2f16 |
| 4 | 24 | `p0:00:00:4f16 n0:08:00:3s10n t0:0C:00:2f16 i0:10:00:4u8 w0:14:00:4u8n` | yes | no | 2f16 |

All 5 formats are kept byte-for-byte in the VFMT table. Target slots use
VFMT 0/1/2/3; VFMT 4 is used by the untouched tire/hub meshes.

### 1.3 Material findings (MATL)

All 39 materials are preserved unchanged. Key materials:

| MATL | Name | Shader (`SHDR` id) | Technique | Texture slots / params |
|---:|---|---|---|---|
| 0 | `Glass_LOD0` | 0 `car_glass.fx` | `Transparent` | carStringOfPearls -> tex0 `StringOfPearls_COL.dds`; colorScratchDirtTexture -> tex1 `dirtandscratch_COT_TRAN.dds`; carGlassAlphaMask -> tex2 `carGlassAlpha_COT_COL.dds` |
| 1 | `Interior_LOD0` | 1 `car_interior.fx` | `CarInterior` | colorTexture -> tex3 `lowres_interior_COL.dds` |
| 4 | `Carpaint_LOD2` | 3 `car_paint.fx` | `CarPaintLOD1NoMorphTargets` | colorPaintTexture -> tex6 `paint_COL.dds`; colorNormalTexture -> tex7 `NormalMap_COT.dds`; carDegMask -> tex8 `white.dds`; carStringOfPearls -> tex0 `StringOfPearls_COL.dds`; colorScratchDirtTexture -> tex1; specColor 0.5785 |
| 5 | `Carpaint_LOD3` | 3 `car_paint.fx` | `CarPaintLOD3` | same texture set as MATL4 (`paint_COL` tex6, normal tex7, deg tex8, pearls tex0, dirt tex1); specColor 0.5785 |
| 8 | `tireTread_LOD0` | 4 `car_tire.fx` | `CarTire` | colorTexture -> tex10 `tireTread_COL.dds`; uDirection 0; uTireIndex 0; specularCosinePower 5 |
| 9 | `tireFL_LOD0` | 4 `car_tire.fx` | `CarTire` | colorTexture -> tex11 `tireFace.dds`; uDirection 1; uTireIndex 0 |
| 10 | `tireFR_LOD0` | 4 | `CarTire` | tex11 `tireFace.dds`; uDirection -1; uTireIndex 1 |
| 11 | `tireRL_LOD0` | 4 | `CarTire` | tex11 `tireFace.dds`; uDirection 1; uTireIndex 2 |
| 12 | `tireRR_LOD0` | 4 | `CarTire` | tex11 `tireFace.dds`; uDirection -1; uTireIndex 3 |
| 36 | **`Carpaint_LOD0`** | 3 `car_paint.fx` | **`CarPaint`** | carStringOfPearls -> **tex16** `StringOfPearls_COL.dds`; colorScratchDirtTexture -> **tex1** `dirtandscratch_COT_TRAN.dds`; **colorPaintTexture -> tex6 `paint_COL.dds` (the PAINT_COL slot)**; colorNormalTexture -> **tex7** `NormalMap_COT.dds`; carDegMask -> **tex17** `white.dds`; specColor (0.73,0.73,0.73) |
| 37 | `Carpaint_LOD1` | 3 | `CarPaintLOD1` | tex18 pearls, tex1 dirt, tex6 paint, tex7 normal, tex19 deg mask `white.dds` |
| 38 | `Carpaint_LOD1_NoBlends` | 3 | `CarPaintLOD1NoMorphTargets` | tex20 pearls, tex1 dirt, tex6 paint, tex7 normal, tex21 deg mask `white_COL.dds` |

Conclusions for `Carpaint_LOD0`:

* **`colorPaintTexture` (TEXT index 6 → `paint_COL.dds`) is the PAINT_COL
  binding.** The NR2003 CTEX atlas (body + windshield eyes, 4096×2048) is
  intended to be written there as `PAINT_COL.XPR`.
* `Carpaint_LOD0` uses a **normal map** (`colorNormalTexture`, tex7
  `NormalMap_COT.dds`) and therefore the LOD_12000 VFMT 0 **binormal** token
  is meaningful; the converter computes a valid `-dp/dv` binormal for every
  injected vertex (see §3.4). VFMT 1/2/3 do not carry a binormal.
* UV tokens: VFMT 0/1/2 store `t0` as 4f16 = two UV pairs; VFMT 3/4 store
  2f16 = one UV pair. The reader's primary UV is the first pair.
* Skinning: VFMT 0/1 carry `i` (4u8 bone indices) and `w` (4u8n weights).
  Template target slot 0 (roof) uses bone indices 35/36 for some verts
  (`left_flap`/`right_flap` mapped from 37 SGRF joints; Root = index 0) with
  weights `(255,0,0,0)`; target slot 14 (LOD_4000 roof) already uses bone 0
  with weights `(255,0,0,0)`. Since SGRF is preserved, we bind every injected
  vertex rigidly to **Root (bone index 0, weights `(255,0,0,0)`)**.
* Overlay check: `StringOfPearls_COL.dds` is in the archive as
  `stringofpearls_col.xpr` (256×256 DXT1, opaque). Decoding it gives 65,472
  black pixels + 64 white pixels (all alpha 255): it is a sparse pearl
  highlight mask, not a second livery. The normal map, dirt/scratch
  (`dirtandscratch_COT_TRAN.dds`) and damage mask (`white.dds`) are still
  sampled by `car_paint.fx` over `colorPaintTexture`; they are intentionally
  preserved. For cleanest McQueen visuals, replace `paint_COL.XPR` with the
  NR2003 CTEX atlas; if the stock dirt/normal/pearl layers show unwanted
  detail, also neutralise those shared XPR textures (white/flat normal) at the
  texture/XPR level — **no MATL or SHDR edit is needed**.

### 1.4 Tire / wheel measurements and exact calibration

Clean LOD_12000 tire group bboxes (clean `tireTread_LOD0` + `tireFL/FR/RL/RR_LOD0`
meshes only; excluded `Blown`, `TornEdge`, hubs and `tire_frame`):

| Template group | Center X (lateral) | Center Y (up) | Center Z (forward) | Radius |
|---|---:|---:|---:|---:|
| `tire_front_left_Group` | +0.760986 | 0.340149 | 1.617676 | 0.35215 |
| `tire_front_right_Group` | −0.757812 | 0.340149 | 1.617676 | 0.35215 |
| `tire_rear_left_Group` | +0.780762 | 0.340149 | −1.162354 | 0.35215 |
| `tire_rear_right_Group` | −0.790039 | 0.340149 | −1.161865 | 0.35215 |

→ template wheelbase = **2.7799 m**, track front ≈ 1.519 m / rear ≈ 1.571 m,
tire radius ≈ **0.35223 m**, ground plane **Y = −0.012085 m**.
Template global bbox = `(-1.081, -0.017, -2.727) .. (1.071, 1.380, 2.535)`
(5.262 × 1.397 × 2.152 m; includes torn tires/bump draft).

NR2003 `make_a.3do` (same shared wheel rig for all 10 makes; local `tire` /
`tire_R` cylinders, radius 0.41465 m):

| NR wheel | Translation (x fwd, y left, z up) |
|---|---|
| `lfwheel` | (+0.993634, +0.756787, +0.005) |
| `rfwheel` | (+0.993634, −0.750448, +0.005) |
| `lrwheel` | (−1.420000, +0.796787, +0.005) |
| `rrwheel` | (−1.420000, −0.796787, +0.005) |

→ NR wheelbase = 2.4136 m, track front = 1.5072 m / rear = 1.5936 m, tire
radius = 0.41465 m, ground Z = −0.40965 m. The wheel transforms have zero
rotation; the NR local tire geometry's axle is along local X (the giant
0.83 m wheels are **not** imported — NASCAR 09's animated tires are kept).

**Calibration (affine per axis, identical for all makes):**

```
RSF X (left+)   =  0.996083760 * nr_y - 0.003104423
RSF Y (up+)     =  0.849472790 * nr_z + 0.335901562
RSF Z (forward+)=  1.151701193 * nr_x + 0.473306318
```

Derivation:
* Z: least-fit of template front/rear axle centers to NR front/rear wheel X
  (`sl = ΔZ / Δx = 2.7800 / 2.4136 = 1.15170`).
* X: least-squares affine fit of all four template wheel centers vs NR wheel
  Y (`sx = 0.99608`); left in NR (+Y) maps to left in RSF (+X).
* Y: ratio of template to NR tire radii (`su = 0.35223 / 0.41465 = 0.84947`)
  with intercept `tu` so tire centers map to template center Y = 0.340149;
  consequently the NR ground plane maps exactly to template ground
  `Y = −0.012085` (0.000000 m error).

Residual after mapping NR wheel centers:

| Wheel | Mapped RSF center | Template center | Error |
|---|---|---|---:|
| lf | (0.750719, 0.340149, 1.617676) | (0.760986, 0.340149, 1.617676) | 0.01027 m |
| rf | (−0.750613, 0.340149, 1.617676) | (−0.757812, 0.340149, 1.617676) | 0.00720 m |
| lr | (0.790562, 0.340149, −1.162109) | (0.780762, 0.340149, −1.162354) | 0.00980 m |
| rr | (−0.796771, 0.340149, −1.162109) | (−0.790039, 0.340149, −1.161865) | 0.00674 m |

Why anisotropic: NR Gen4 proportions differ from the NASCAR 09 COT template
(NR wheelbase 2.414 m vs template 2.780 m, NR wheel radius 0.415 m vs 0.352 m,
while track widths are nearly equal). Fitting each axis to wheel centers and
tire radius places every McQueen wheel arch squarely over the NASCAR 09
tires and matches the ground plane; the resulting car length/width is driven
by the NR make geometry (see §4 for per-make bboxes). Uniform scaling cannot
satisfy both wheelbase and track/radius.

### 1.5 Axis conversion, handedness, winding, UVs

* NR2003: X = forward, Y = left, Z = up (right-handed).
* RSF: X = left, Y = up, Z = forward (right-handed).
* Axis map `(nr_x, nr_y, nr_z) -> (Y_nr, Z_nr, X_nr)` is a cyclic permutation
  with determinant **+1** (no mirror), so handedness and triangle winding are
  preserved. The affine scales are all positive (det > 0).
* Winding test on NR2003 source body shapes: `dot(cross(pb-pa, pc-pa),
  n_a+n_b+n_c) > 0` for **100%** of triangles on all makes (e.g. make 4
  4888/4888). Template convention was verified on roof mesh 0 (mean
  face-normal · vertex-normal positive) and template OBJ winding is the same
  `cross(b-a,c-a)` convention, so **triangle order is kept unchanged**.
* Normals use the inverse-transpose of the diagonal axis scale:
  `n' = normalize(n_y / sx, n_z / su, n_x / sl)`.
* UVs: both NR2003 raw texture data and RSF raw UV are Direct3D top-left
  (V down; `rsf.py obj` flips V only for OBJ output). **NR2003 raw `(u, v)`
  is copied unchanged (no `1-v` flip)**. McQueen body UVs occupy the left
  half of the CTEX atlas and `body_1_eye` UVs the upper-right eye island, so
  both map directly onto `PAINT_COL`/`paint_COL`.
* For VFMT 0/1/2's 4f16 UV token, the second UV pair is set equal to the
  primary UV (NR2003 has only one UV set; this keeps any second-layer sample
  on the same paint atlas rather than at a random corner).

---

## 2. NR2003 Shape Selection

Selection rule (from `threedo_reader.flatten_scene(archive, make=make)`,
default `cockpitView=0`, `wheel_speed_*=0`, `lod0`):

* include shapes whose name starts with **`body_`** **and** whose primary
  texture is **`card.mip`** (the per-car CTEX paint atlas → PAINT_COL).
* exclude shared wheel/driver rig (`drive_st`, `wheel_st`, 4× `tire`/`tire_R`,
  4× `f_rims`/`f_rims_R`), overlays using other textures
  (`frontScrape_*` → `scrape.mip`, `glas_*` → `bottom.mip`/`shiny_windows.mip`,
  `chas_*` → `interior.mip`, make-2 `body_7_exhaust` → `exhaust.mip` because it
  is not `card.mip`), and `glas_2`/`chas_2` on make 5 (they use `card.mip` but
  are 4-vertex/2-triangle overlay quads, not `body_*`).

Included shapes and counts (after conversion; vertices are used-by-triangle
vertices):

| Make | Included NR shapes (v / t) | Total v / t |
|---:|---|---:|
| 0 Stock | `body_4_roof` (581/553), `body_4` (1752/1632), `body_4_fenders` (142/186), `body_4_underbody` (889/576), `body_4_hood` (89/136), `body_4_bumper` (192/248) | 3645 / 3331 |
| 4 McQueen | `body_1` (1583/1826), `body_1_rails` (56/44), **`body_1_eye` (38/36)**, `body_1_bumper` (315/572), `body_1_fender` (114/148), `body_1_hood` (133/222), `body_1_underbody` (698/840), `body_1_braces` (755/1200) | 3692 / 4888 |
| 5 King | `body_2` (675/642), `body_2_spoiler` (170/158), `body_2_rearClip` (1198/968), `body_2_frontClip` (424/584), `body_2_underbody` (527/312) | 2994 / 2664 |
| 6 Hicks | `body_3` (1220/1055), `body_3_grille` (792/620), `body_3_frontClip` (491/500), `body_3_underbody` (712/400) | 3215 / 2575 |

Excluded examples per make (full list in each JSON report):
* make 0: `frontScrape_4` (scrape.mip), `glas_4` (bottom.mip), `chas_4`
  (interior.mip), 10 wheel/driver shapes.
* make 4: `glas_1` (bottom.mip, 4v/2t), `chas_1` (interior.mip), 10
  wheel/driver shapes. `body_1_eye` is included so the eyes sit on the same
  painted `Carpaint_LOD0` mesh as the body.
* make 5: `glas_2` and `chas_2` (both card.mip 4v/2t overlays but not
  `body_*`), 10 wheel/driver shapes. `body_2_spoiler`/rear/front clips are
  included (King's tall wing).
* make 6: `glas_3` (bottom.mip), `chas_3` (interior.mip), 10 wheel/driver
  shapes; grille and front clip included.
* make 2: `body_7_exhaust` is excluded by the primary `card.mip` requirement
  (uses `exhaust.mip`), while `body_7_eyes` is included.

Makes 1, 2, 3, 7, 8, 9 also run the same pipeline successfully (exit 0).

---

## 3. RSF Injection Design (crash-proof, preserved slots)

### 3.1 What is preserved

* **All 7 chunks** (`INFO`, `JOBN`, `GEOM`, `TEXT`, `SHDR`, `MATL`, `SGRF`)
  in the same order; every non-GEOM chunk is copied byte-for-byte. Only the
  GEOM payload and its chunk `size` field are rewritten; following chunk
  offsets shift implicitly (RSF has no absolute offsets).
* All 5 VFMT entries byte-identical; all **161 mesh slots**, MOEG names,
  material indices and the entire variable MOEG payload/trailer bytes are
  preserved verbatim. `mesh_count == stream_count == index_count ==
  moeg_count == 161`. SGRF bindings (renderable names, joints, lattices,
  damage/driver/tire scene nodes) are untouched.
* All **73 tire/wheel/shadow-group meshes** are copied byte-for-byte
  (STRM data, INDX data, MESH fields, VFMT) so NASCAR 09's rotating/steering
  tire animations, sidewalls, treads, hubs and blown/torn tire variants work
  unchanged. These are all slots whose MOEG name contains
  `tire_front_left_Group|`, `tire_front_right_Group|`,
  `tire_rear_left_Group|` or `tire_rear_right_Group|` (or `shadow`; the
  template actually has no separate shadow mesh — shadows are not a mesh in
  this RSF).

### 3.2 Target slots and collapse rule

One primary Carpaint slot per LOD is used for the complete converted body
(same full geometry at every LOD; all are only ~3.7k verts / ~4.9k tris so no
decimation is needed):

| LOD | Target mesh # | MOEG name | Material | VFMT / stride | Skin/binormal |
|---|---:|---|---|---|---|
| `LOD_12000` | 0 | `LOD_12000\|roof\|roofShape` | 36 `Carpaint_LOD0` | VFMT 0 / 32 | skinned + binormal |
| `LOD_4000` | 14 | `LOD_4000\|roof\|roofShape` | 37 `Carpaint_LOD1` | VFMT 1 / 28 | skinned, no binormal |
| `LOD_1000` | 36 | `LOD_1000\|roof\|roofShape` | 4 `Carpaint_LOD2` | VFMT 2 / 20 | static, 4f16 UV |
| `LOD_500` | 43 | `LOD_500\|roof\|roofShape` | 5 `Carpaint_LOD3` | VFMT 3 / 16 | static, 2f16 UV |
| `LOD_40` | — | (no Carpaint slot exists; only 4 tire meshes) | — | — | untouched |

Selection is generic: for each LOD in `LOD_12000, LOD_4000, LOD_1000,
LOD_500, LOD_40`, find meshes with that LOD prefix and a `Carpaint*`
material; prefer the `|roof|` slot, else the first candidate. If no Carpaint
slot exists in a LOD (LOD_40) no injection is done and its tires remain.

All remaining slots (84) are collapsed to a single hidden zero-area triangle:

* 3 identical vertices at **`(0,0,0)`**, normal `(0,1,0)`, binormal
  `(1,0,0)` (when the slot's VFMT has `b`), UV `(0,0)`, bone indices
  `(0,0,0,0)`, weights `(255,0,0,0)` (when the slot's VFMT has `i`/`w`);
* index buffer `ID16` with 3 indices `[0,1,2]`; `MESH.tri_count = 1`;
* slot's original VFMT/stride is kept so all per-slot format assumptions
  remain valid.
Collapsed slots: all exterior body/glass/spoiler/bumper/grille/wing panels,
all interior/engine/driver/alpha/draft meshes, `bodyShape`, `engineShape`,
`alphaBitsShape`, and the original `Carpaint` variants other than the four
targets. Total dispositions: **4 INJECT + 73 KEEP + 84 COLLAPSE = 161**.

### 3.3 GEOM rewrite

`serialize_geom_payload` writes the standard sequence exactly like the
template:
`u32 vfmt_count + VFMT*` (`TMFV` + len + string + NUL),
`u32 stream_count + STRM*` (`MRTS` + pad + field_a + count + stride + vfmt +
data), `u32 index_count + INDX*` (`XDNI` + pad + flags + count + `61DI` + u16
data), `u32 mesh_count + MESH*` (11×u32 each; only `dw[5]` tri_count is
updated), `u32 moeg_count + raw MOEG records`. The rebuilt header is
`tag + u32 a + u32 (16+payload_len) + u32 16 + payload`.

### 3.4 Vertex encoding details

* Positions: `p` 4f16 → `(x, y, z, w=0.0)` as IEEE half-floats
  (`struct.pack('<e')`, range ±65504; all car coordinates are a few metres).
* Normals/binormals: `3s10n` → 3 signed 10-bit fields at bits 0/10/20, each
  quantized as `round(c * 512)` clamped to `[-512, 511]` (`+512` is not
  representable because 10-bit signed wraps 512 to −512; +1.0 is encoded as
  511/512 and the reader renormalises). Verified decoded lengths ≈ 1.0.
* Binormal (VFMT 0 only; template convention verified on roof mesh 0 where
  `b · (-dp/dv) ≈ -0.994`): accumulate per-vertex `dp/du` and `dp/dv` from
  each triangle's transformed positions and raw UVs (area weighted), then
  `b = normalize(-dpdv - n * dot(n, -dpdv))`. Fallback for UV-degenerate
  vertices is a perpendicular from `dp/du`/`cross(n,t)`. Agreement of encoded
  `b` with `-dp/dv` is 100.0% (make 4), 98.6% (make 0), 97.8% (make 5),
  96.2% (make 6); the remainder are UV-degenerate/mirrored fallback verts.
* UV: `t` 4f16 `(u, v, u, v)` for VFMT 0/1/2; 2f16 `(u, v)` for VFMT 3.
* Skinning for VFMT 0/1: `i` 4u8 = `(0,0,0,0)`, `w` 4u8n = `(255,0,0,0)`.
  In the preserved 37-joint SGRF skeleton (`Root` is joint index 0; bones are
  `joint_node_index - 12`: 35 = `left_flap`, 36 = `right_flap`), binding every
  injected vertex to Root with weight 255 keeps the whole mesh rigid at the
  rest pose without exploding under the existing skinning shader. (The
  template LOD_4000 roof already uses exactly bone 0 / weights 255,0,0,0.)
* VFMT 4 (tire/hub slots) is never re-encoded because those slots are copied
  untouched.

---

## 4. Verification Results

All generated files live under git-ignored `work/poc_mcqueen/`.

### 4.1 Main McQueen result (`work/poc_mcqueen/ford_exterior.rsf`)

* Output size **800,146 bytes** (template 699,056 bytes); 0 errors parsing
  with `tools/nascar09/rsf.py info` and `rsf.py obj --lod ALL`:
  * `rsf.py info`: 161 streams/161 indices/161 meshes/161 moeg, 5 VFMTs,
    22 textures, 5 shaders, 39 materials, 415 scene nodes; 20,332 vertices,
    25,488 triangles (includes 73 kept tire/hub/wheel meshes and 4×4888 body
    tris; remaining 84 slots are 1-triangle degenerates).
  * `rsf.py obj --lod ALL` wrote `work/poc_mcqueen/ford_exterior.obj`:
    161 meshes, 20,332 vertices, 25,488 triangles, bbox
    `[-1.0811, -0.017, -2.3398] .. [1.0713, 1.1475, 2.6406]` (tire torn-edge
    X extents ±1.081, body Z from −2.34 rear to +2.64 front).
* Built-in verification: **274 checks passed**:
  * chunk names/order identical, header identical, INFO/JOBN/TEXT/SHDR/MATL/
    SGRF raw bytes byte-identical to template;
  * VFMT strings equal; 161 mesh names/material indices and all MOEG raw
    records identical;
  * all 73 kept tire/wheel slots stream+index data byte-identical;
  * all 84 collapsed slots: 3 identical `(0,0,0)` verts + 1 tri;
  * all target vertices finite (no NaN/Inf), all decoded normals/binormals
    unit length (0.98–1.001), all target skinned verts
    `bones=(0,0,0,0)`, `weights=(255,0,0,0)`, all index buffers
    `index_count == 3 * tri_count`, all target stream strides match VFMT.
* Injected target mesh stats (make 4):

| LOD | Slot | Material | VFMT/stride | Verts | Tris | Winding `fn·vn > 0` | Bbox RSF |
|---|---:|---|---:|---:|---:|---:|---|
| LOD_12000 | 0 | 36 Carpaint_LOD0 | vf0/32 | 3692 | 4888 | 4888/4888 (100%) | `[-1.0518,-0.0056,-2.3398]..[1.0518,1.1475,2.6406]` |
| LOD_4000 | 14 | 37 Carpaint_LOD1 | vf1/28 | 3692 | 4888 | 4888/4888 (100%) | same (half-float bbox) |
| LOD_1000 | 36 | 4 Carpaint_LOD2 | vf2/20 | 3692 | 4888 | 4888/4888 (100%) | same |
| LOD_500 | 43 | 5 Carpaint_LOD3 | vf3/16 | 3692 | 4888 | 4888/4888 (100%) | same |

* Source conversion stats make 4: winding `fn·vn > 0` **4888/4888 (100%)**;
  radial-outward check from each shape's bbox center **3891/4888 (79.6%)**
  (remaining are concavities/underside/inner-shell faces — expected for a
  multi-panel car body; panel normals still agree 100% with geometric face
  normals); binormal/−dpdv agreement 100.0%.
* Preview renders (software orthographic, pure-Python PNG, LOD_12000 body +
  kept NASCAR 09 tires/hubs): `work/poc_mcqueen/side.png`, `top.png`,
  `front.png`. Side view shows McQueen's wheel arches centered on all four
  NASCAR 09 rotating tires with the ground line aligned; top/front show the
  body over the tires.

### 4.2 Generalization tests (makes 0, 5, 6)

All run with exit code 0 and the same 274 verification checks; each output
also parses cleanly with `rsf.py info` and `rsf.py obj --lod ALL` (0 errors):

| Make | Body | Included shapes | Verts | Tris | Output size | Target bbox RSF `(min)..(max)` | Winding `fn·vn>0` | Radial+ | Binormal agree | `rsf.py info` totals (V/T) |
|---:|---|---:|---:|---:|---:|---|---:|---:|---:|---|
| 0 | Stock `body_4` | 6 | 3645 | 3331 | 758,266 B | `[-1.0264,0.0165,-2.5137]..[1.0205,1.1855,2.7539]` | 3331/3331 | 2566/3331 | 98.6% | 20,144 / 19,260 |
| 4 | McQueen `body_1` | 8 | 3692 | 4888 | 800,146 B | `[-1.0518,-0.0056,-2.3398]..[1.0518,1.1475,2.6406]` | 4888/4888 | 3891/4888 | 100.0% | 20,332 / 25,488 |
| 5 | King `body_2` | 5 | 2994 | 2664 | 679,762 B | `[-1.0547,-0.0021,-2.7205]..[1.0479,1.6172,3.0391]` | 2664/2664 | 2182/2664 | 97.8% | 17,540 / 16,592 |
| 6 | Hicks `body_3` | 4 | 3215 | 2575 | 698,842 B | `[-1.1533,-0.0175,-2.6055]..[1.1475,1.1348,2.8555]` | 2575/2575 | 1950/2575 | 96.2% | 18,424 / 16,236 |

Outputs and previews:
`work/poc_mcqueen/make0_exterior.rsf`, `make5_exterior.rsf`,
`make6_exterior.rsf`, `make{0,5,6}_preview/{side,top,front}.png`, JSON
reports `make{0,4,5,6}_report.json`. Makes 1, 2, 3, 7, 8, 9 were also tested
and exit 0.

Note on bbox/proportions: the anisotropic wheel fit matches NASCAR 09's
ground plane, axle positions, track and tire radii exactly by construction
(residuals < 1.1 cm); NR2003 body lengths differ per make (make 5 King has a
long/narrow front and tall wing; make 6 has a wider underbody at ±1.15 m), so
post-conversion body overhangs vary around the fixed wheelbase (e.g. make 4
length 4.98 m vs template 5.27 m). Only the McQueen/other injected body is
rendered; original COT body/interior/glass/wing panels are hidden.

### 4.3 Known limitations / notes for later phases

* This tool handles geometry and slot/material mapping only. The NR2003 CTEX
  atlas must separately be converted to `PAINT_COL.XPR` / `paint_COL.dds` (the
  binary texture slot `colorPaintTexture`, TEXT index 6) for liveries/eyes to
  appear. `Carpaint_LOD0/1/2/3` still reference the shared normal map, dirt
  scratch, deg mask and pearl mask; those can be neutralised at XPR level if
  desired.
* Injected geometry is static rigid root-bound (bone 0, weight 255). Original
  SGRF joints/blendshapes/lattices and MOEG collision/damage payloads are
  preserved, but body damage deformation of the replaced part will not follow
  the original COT skin weights. Tire animations are unaffected because all
  tire/wheel slots are untouched.
* LOD_40 has only tire meshes in the stock template; the injected body exists
  at LOD_12000/4000/1000/500 (identical full-res mesh at each level).
* Repacking the rebuilt RSF into `qkl_fe2ig.ast` (`sprint\ford\ford_exterior.rsf`
  and the other make entries if needed) is done by the existing `bgfa.py
  repack` step, not by this converter.

---

## 5. Appendix: Complete Template Slot Table (161 slots)

Columns: index, LOD/variant group, exact MOEG mesh name, material index/name,
VFMT index / stride, original vertex count, original triangle count, original
RSF bbox (from template decode), and disposition in the converter. Target
LODs use VFMT 0/1/2/3 matching their slot; kept tire slots retain their
original data; collapsed slots become 3 identical `(0,0,0)` verts / 1 tri.

| # | LOD/variant group | MOEG mesh name | Mat | VFMT / stride | Verts | Tris | Original bbox (RSF X,Y,Z m) | Action |
|---:|---|---|---|---|---:|---:|---|---|
| 0 | LOD_12000 | `LOD_12000\|roof\|roofShape` | 36 Carpaint_LOD0 | vf0 / 32 | 797 | 790 | (-0.866,0.851,-1.655)..(0.866,1.375,1.262) | INJECT (LOD_12000) |
| 1 | LOD_12000 | `LOD_12000\|hood\|hoodShape_Carpaint_LOD0` | 36 Carpaint_LOD0 | vf0 / 32 | 207 | 238 | (-0.749,0.675,1.154)..(0.749,0.924,2.270) | COLLAPSE -> degenerate |
| 2 | LOD_12000 | `LOD_12000\|front_right_arch\|front_right_archShape` | 36 Carpaint_LOD0 | vf0 / 32 | 59 | 78 | (-0.943,0.651,1.153)..(-0.692,0.903,2.066) | COLLAPSE -> degenerate |
| 3 | LOD_12000 | `LOD_12000\|right_door\|right_doorShape` | 36 Carpaint_LOD0 | vf0 / 32 | 160 | 172 | (-0.962,0.078,-0.406)..(-0.749,0.923,1.378) | COLLAPSE -> degenerate |
| 4 | LOD_12000 | `LOD_12000\|rear_right_door\|rear_right_doorShape` | 36 Carpaint_LOD0 | vf0 / 32 | 151 | 155 | (-0.966,0.078,-1.387)..(-0.792,0.944,0.304) | COLLAPSE -> degenerate |
| 5 | LOD_12000 | `LOD_12000\|rear_right_arch\|rear_right_archShape` | 36 Carpaint_LOD0 | vf0 / 32 | 102 | 147 | (-0.951,0.283,-2.475)..(-0.574,1.027,-1.335) | COLLAPSE -> degenerate |
| 6 | LOD_12000 | `LOD_12000\|rear_end\|rear_endShape` | 36 Carpaint_LOD0 | vf0 / 32 | 261 | 327 | (-0.887,0.365,-2.562)..(0.800,0.971,-2.285) | COLLAPSE -> degenerate |
| 7 | LOD_12000 | `LOD_12000\|rear_left_arch\|rear_left_archShape` | 36 Carpaint_LOD0 | vf0 / 32 | 147 | 188 | (0.574,0.283,-2.477)..(0.951,1.027,-1.335) | COLLAPSE -> degenerate |
| 8 | LOD_12000 | `LOD_12000\|rear_left_door\|rear_left_doorShape` | 36 Carpaint_LOD0 | vf0 / 32 | 118 | 129 | (0.792,0.078,-1.387)..(0.966,0.941,0.304) | COLLAPSE -> degenerate |
| 9 | LOD_12000 | `LOD_12000\|left_door\|left_doorShape` | 36 Carpaint_LOD0 | vf0 / 32 | 122 | 146 | (0.749,0.078,-0.394)..(0.965,0.904,1.378) | COLLAPSE -> degenerate |
| 10 | LOD_12000 | `LOD_12000\|front_left_arch\|front_left_archShape` | 36 Carpaint_LOD0 | vf0 / 32 | 59 | 78 | (0.692,0.651,1.153)..(0.980,0.903,2.066) | COLLAPSE -> degenerate |
| 11 | LOD_12000 | `LOD_12000\|front_end\|front_endShape` | 36 Carpaint_LOD0 | vf0 / 32 | 536 | 620 | (-0.938,0.105,1.861)..(0.966,0.712,2.535) | COLLAPSE -> degenerate |
| 12 | LOD_12000 | `LOD_12000\|boot\|bootShape_Carpaint_LOD0` | 36 Carpaint_LOD0 | vf0 / 32 | 485 | 512 | (-0.729,0.899,-2.459)..(0.729,1.208,-1.665) | COLLAPSE -> degenerate |
| 13 | LOD_4000 | `LOD_4000\|front_right_arch\|front_right_archShape` | 37 Carpaint_LOD1 | vf1 / 28 | 43 | 62 | (-0.943,0.651,1.153)..(-0.692,0.904,2.066) | COLLAPSE -> degenerate |
| 14 | LOD_4000 | `LOD_4000\|roof\|roofShape` | 37 Carpaint_LOD1 | vf1 / 28 | 218 | 216 | (-0.866,0.887,-1.655)..(0.866,1.376,1.255) | INJECT (LOD_4000) |
| 15 | LOD_4000 | `LOD_4000\|hood\|hoodShape_Carpaint_LOD1` | 37 Carpaint_LOD1 | vf1 / 28 | 90 | 114 | (-0.749,0.677,1.157)..(0.749,0.921,2.271) | COLLAPSE -> degenerate |
| 16 | LOD_4000 | `LOD_4000\|front_end\|front_endShape` | 37 Carpaint_LOD1 | vf1 / 28 | 216 | 234 | (-0.938,0.115,1.861)..(0.966,0.712,2.529) | COLLAPSE -> degenerate |
| 17 | LOD_4000 | `LOD_4000\|right_door\|right_doorShape` | 37 Carpaint_LOD1 | vf1 / 28 | 96 | 120 | (-0.962,0.078,-0.406)..(-0.749,0.919,1.378) | COLLAPSE -> degenerate |
| 18 | LOD_4000 | `LOD_4000\|front_left_arch\|front_left_archShape` | 37 Carpaint_LOD1 | vf1 / 28 | 43 | 62 | (0.692,0.651,1.153)..(0.980,0.903,2.066) | COLLAPSE -> degenerate |
| 19 | LOD_4000 | `LOD_4000\|rear_right_door\|rear_right_doorShape` | 37 Carpaint_LOD1 | vf1 / 28 | 82 | 104 | (-0.966,0.078,-1.387)..(-0.792,0.944,0.304) | COLLAPSE -> degenerate |
| 20 | LOD_4000 | `LOD_4000\|left_door\|left_doorShape` | 37 Carpaint_LOD1 | vf1 / 28 | 84 | 112 | (0.749,0.078,-0.394)..(0.965,0.904,1.378) | COLLAPSE -> degenerate |
| 21 | LOD_4000 | `LOD_4000\|rear_left_door\|rear_left_doorShape` | 37 Carpaint_LOD1 | vf1 / 28 | 76 | 94 | (0.792,0.078,-1.387)..(0.966,0.941,0.304) | COLLAPSE -> degenerate |
| 22 | LOD_4000 | `LOD_4000\|rear_right_arch\|rear_right_archShape` | 37 Carpaint_LOD1 | vf1 / 28 | 67 | 101 | (-0.951,0.283,-2.475)..(-0.576,1.027,-1.335) | COLLAPSE -> degenerate |
| 23 | LOD_4000 | `LOD_4000\|rear_left_arch\|rear_left_archShape` | 37 Carpaint_LOD1 | vf1 / 28 | 67 | 101 | (0.576,0.283,-2.475)..(0.951,1.027,-1.335) | COLLAPSE -> degenerate |
| 24 | LOD_4000 | `LOD_4000\|rear_end\|rear_endShape` | 37 Carpaint_LOD1 | vf1 / 28 | 102 | 101 | (-0.887,0.365,-2.557)..(0.799,0.971,-2.285) | COLLAPSE -> degenerate |
| 25 | LOD_4000 | `LOD_4000\|boot\|bootShape` | 37 Carpaint_LOD1 | vf1 / 28 | 274 | 280 | (-0.729,0.896,-2.453)..(0.729,1.208,-1.655) | COLLAPSE -> degenerate |
| 26 | LOD_1000 | `LOD_1000\|rear_left_door\|rear_left_doorShape` | 4 Carpaint_LOD2 | vf2 / 20 | 22 | 21 | (0.792,0.211,-1.387)..(0.964,0.941,-0.361) | COLLAPSE -> degenerate |
| 27 | LOD_1000 | `LOD_1000\|front_right_arch\|front_right_archShape` | 4 Carpaint_LOD2 | vf2 / 20 | 16 | 18 | (-0.943,0.651,1.154)..(-0.695,0.903,2.066) | COLLAPSE -> degenerate |
| 28 | LOD_1000 | `LOD_1000\|left_door\|left_doorShape` | 4 Carpaint_LOD2 | vf2 / 20 | 32 | 26 | (0.753,0.078,-0.780)..(0.964,0.904,1.378) | COLLAPSE -> degenerate |
| 29 | LOD_1000 | `LOD_1000\|right_door\|right_doorShape` | 4 Carpaint_LOD2 | vf2 / 20 | 32 | 26 | (-0.964,0.078,-0.780)..(-0.753,0.904,1.378) | COLLAPSE -> degenerate |
| 30 | LOD_1000 | `LOD_1000\|front_left_arch\|front_left_archShape` | 4 Carpaint_LOD2 | vf2 / 20 | 16 | 18 | (0.695,0.651,1.154)..(0.950,0.903,2.066) | COLLAPSE -> degenerate |
| 31 | LOD_1000 | `LOD_1000\|rear_right_door\|rear_right_doorShape` | 4 Carpaint_LOD2 | vf2 / 20 | 24 | 21 | (-0.964,0.211,-1.387)..(-0.792,0.944,-0.361) | COLLAPSE -> degenerate |
| 32 | LOD_1000 | `LOD_1000\|front_end\|front_endShape` | 4 Carpaint_LOD2 | vf2 / 20 | 132 | 114 | (-0.938,0.115,1.861)..(0.938,0.709,2.535) | COLLAPSE -> degenerate |
| 33 | LOD_1000 | `LOD_1000\|rear_right_arch\|rear_right_archShape` | 4 Carpaint_LOD2 | vf2 / 20 | 20 | 21 | (-0.951,0.283,-2.475)..(-0.576,1.027,-1.335) | COLLAPSE -> degenerate |
| 34 | LOD_1000 | `LOD_1000\|glass\|glassShape_Carpaint_LOD2` | 4 Carpaint_LOD2 | vf2 / 20 | 76 | 58 | (-0.840,0.901,-1.778)..(0.840,1.319,1.010) | COLLAPSE -> degenerate |
| 35 | LOD_1000 | `LOD_1000\|rear_end\|rear_endShape` | 4 Carpaint_LOD2 | vf2 / 20 | 50 | 42 | (-0.887,0.365,-2.553)..(0.800,0.971,-2.287) | COLLAPSE -> degenerate |
| 36 | LOD_1000 | `LOD_1000\|roof\|roofShape` | 4 Carpaint_LOD2 | vf2 / 20 | 142 | 148 | (-0.866,0.890,-1.655)..(0.866,1.361,1.251) | INJECT (LOD_1000) |
| 37 | LOD_1000 | `LOD_1000\|hood\|hoodShape` | 4 Carpaint_LOD2 | vf2 / 20 | 29 | 39 | (-0.753,0.679,1.154)..(0.753,0.910,2.275) | COLLAPSE -> degenerate |
| 38 | LOD_1000 | `LOD_1000\|boot\|bootShape` | 4 Carpaint_LOD2 | vf2 / 20 | 85 | 57 | (-0.717,0.896,-2.453)..(0.722,1.208,-1.655) | COLLAPSE -> degenerate |
| 39 | LOD_1000 | `LOD_1000\|rear_left_arch\|rear_left_archShape` | 4 Carpaint_LOD2 | vf2 / 20 | 20 | 21 | (0.576,0.283,-2.475)..(0.951,1.027,-1.335) | COLLAPSE -> degenerate |
| 40 | LOD_4000 | `LOD_4000\|glass\|glassShape_Carpaint_LOD1_NoBlends` | 38 Carpaint_LOD1_NoBlends | vf2 / 20 | 173 | 168 | (-0.840,0.901,-1.812)..(0.840,1.379,1.041) | COLLAPSE -> degenerate |
| 41 | LOD_12000 | `LOD_12000\|glass\|glassShape_Carpaint_LOD1_NoBlends` | 38 Carpaint_LOD1_NoBlends | vf2 / 20 | 263 | 227 | (-0.840,0.901,-1.810)..(0.840,1.380,1.041) | COLLAPSE -> degenerate |
| 42 | LOD_500 | `LOD_500\|hood\|hoodShape` | 5 Carpaint_LOD3 | vf3 / 16 | 13 | 13 | (-0.753,0.695,1.154)..(0.753,0.910,2.275) | COLLAPSE -> degenerate |
| 43 | LOD_500 | `LOD_500\|roof\|roofShape` | 5 Carpaint_LOD3 | vf3 / 16 | 53 | 56 | (-0.866,0.890,-1.655)..(0.866,1.347,1.251) | INJECT (LOD_500) |
| 44 | (none) | `bodyShape` | 5 Carpaint_LOD3 | vf3 / 16 | 72 | 36 | (-0.945,0.115,-2.514)..(0.936,1.303,2.400) | COLLAPSE -> degenerate |
| 45 | LOD_500 | `LOD_500\|rear_right_arch\|rear_right_archShape` | 5 Carpaint_LOD3 | vf3 / 16 | 14 | 12 | (-0.951,0.283,-2.514)..(-0.576,1.027,-1.335) | COLLAPSE -> degenerate |
| 46 | LOD_500 | `LOD_500\|rear_right_door\|rear_right_doorShape` | 5 Carpaint_LOD3 | vf3 / 16 | 17 | 15 | (-0.964,0.211,-1.387)..(-0.821,0.944,-0.361) | COLLAPSE -> degenerate |
| 47 | LOD_500 | `LOD_500\|right_door\|right_doorShape` | 5 Carpaint_LOD3 | vf3 / 16 | 25 | 21 | (-0.964,0.078,-0.780)..(-0.753,0.904,1.378) | COLLAPSE -> degenerate |
| 48 | LOD_500 | `LOD_500\|rear_end\|rear_endShape` | 5 Carpaint_LOD3 | vf3 / 16 | 21 | 22 | (-0.885,0.369,-2.553)..(0.794,0.966,-2.322) | COLLAPSE -> degenerate |
| 49 | LOD_500 | `LOD_500\|boot\|bootShape` | 5 Carpaint_LOD3 | vf3 / 16 | 69 | 43 | (-0.717,0.896,-2.453)..(0.722,1.208,-1.655) | COLLAPSE -> degenerate |
| 50 | LOD_500 | `LOD_500\|front_right_arch\|front_right_archShape` | 5 Carpaint_LOD3 | vf3 / 16 | 9 | 8 | (-0.941,0.651,1.154)..(-0.702,0.903,2.018) | COLLAPSE -> degenerate |
| 51 | LOD_500 | `LOD_500\|rear_left_arch\|rear_left_archShape` | 5 Carpaint_LOD3 | vf3 / 16 | 14 | 12 | (0.576,0.283,-2.514)..(0.951,1.027,-1.335) | COLLAPSE -> degenerate |
| 52 | LOD_500 | `LOD_500\|rear_left_door\|rear_left_doorShape` | 5 Carpaint_LOD3 | vf3 / 16 | 16 | 15 | (0.821,0.211,-1.387)..(0.964,0.941,-0.361) | COLLAPSE -> degenerate |
| 53 | LOD_500 | `LOD_500\|glass\|glassShape` | 5 Carpaint_LOD3 | vf3 / 16 | 44 | 28 | (-0.840,0.884,-1.778)..(0.859,1.303,1.010) | COLLAPSE -> degenerate |
| 54 | LOD_500 | `LOD_500\|left_door\|left_doorShape` | 5 Carpaint_LOD3 | vf3 / 16 | 25 | 21 | (0.753,0.078,-0.780)..(0.964,0.904,1.378) | COLLAPSE -> degenerate |
| 55 | LOD_500 | `LOD_500\|front_end\|front_endShape` | 5 Carpaint_LOD3 | vf3 / 16 | 72 | 78 | (-0.938,0.115,1.861)..(0.966,0.728,2.535) | COLLAPSE -> degenerate |
| 56 | LOD_500 | `LOD_500\|front_left_arch\|front_left_archShape` | 5 Carpaint_LOD3 | vf3 / 16 | 9 | 8 | (0.702,0.651,1.154)..(0.976,0.903,2.018) | COLLAPSE -> degenerate |
| 57 | LOD_12000 | `LOD_12000\|glass\|glassShape_Interior_LOD0` | 1 Interior_LOD0 | vf3 / 16 | 94 | 72 | (-0.216,1.020,-1.762)..(0.583,1.343,-0.937) | COLLAPSE -> degenerate |
| 58 | LOD_12000 | `LOD_12000\|interior\|underside\|undersideShape` | 1 Interior_LOD0 | vf3 / 16 | 470 | 328 | (-0.893,0.200,-2.295)..(0.896,0.890,1.062) | COLLAPSE -> degenerate |
| 59 | (none) | `engineShape` | 1 Interior_LOD0 | vf3 / 16 | 1053 | 768 | (-0.648,0.152,0.480)..(0.648,0.839,2.227) | COLLAPSE -> degenerate |
| 60 | LOD_4000 | `LOD_4000\|glass\|glassShape_Interior_LOD0` | 1 Interior_LOD0 | vf3 / 16 | 54 | 42 | (-0.216,1.021,-1.785)..(0.583,1.343,-0.959) | COLLAPSE -> degenerate |
| 61 | LOD_12000 | `LOD_12000\|interior\|hardware\|hardwareShape` | 1 Interior_LOD0 | vf3 / 16 | 1381 | 1177 | (-0.955,0.124,-2.184)..(0.881,1.306,1.288) | COLLAPSE -> degenerate |
| 62 | LOD_4000 | `LOD_4000\|interior\|hardware\|hardwareShape` | 1 Interior_LOD0 | vf3 / 16 | 933 | 556 | (-0.959,0.099,-2.043)..(0.882,1.294,2.225) | COLLAPSE -> degenerate |
| 63 | LOD_4000 | `LOD_4000\|interior\|underside\|undersideShape` | 1 Interior_LOD0 | vf3 / 16 | 139 | 93 | (-0.901,0.187,-2.293)..(0.905,0.854,1.061) | COLLAPSE -> degenerate |
| 64 | LOD_4000 | `LOD_4000\|interior\|cage\|cageShape` | 1 Interior_LOD0 | vf3 / 16 | 680 | 428 | (-0.873,0.159,-2.188)..(0.900,1.248,2.227) | COLLAPSE -> degenerate |
| 65 | LOD_12000 | `LOD_12000\|interior\|cage\|cageShape` | 1 Interior_LOD0 | vf3 / 16 | 1139 | 1051 | (-0.894,0.159,-2.188)..(0.894,1.300,1.981) | COLLAPSE -> degenerate |
| 66 | LOD_4000 | `LOD_4000\|driver\|driverShape` | 7 Driver_LOD0 | vf3 / 16 | 205 | 232 | (0.022,0.243,-0.315)..(0.656,1.163,0.840) | COLLAPSE -> degenerate |
| 67 | LOD_12000 | `LOD_12000\|driver\|driverShape` | 7 Driver_LOD0 | vf3 / 16 | 320 | 386 | (0.022,0.203,-0.336)..(0.656,1.163,0.840) | COLLAPSE -> degenerate |
| 68 | LOD_1000 | `LOD_1000\|glass\|glassShape_Interior_LOD2` | 6 Interior_LOD2 | vf3 / 16 | 20 | 10 | (-0.216,1.023,-1.794)..(0.583,1.343,-0.969) | COLLAPSE -> degenerate |
| 69 | LOD_500 | `LOD_500\|interior\|hardware\|hardwareShape` | 6 Interior_LOD2 | vf3 / 16 | 86 | 49 | (-0.872,0.173,-2.287)..(0.876,0.854,2.223) | COLLAPSE -> degenerate |
| 70 | LOD_1000 | `LOD_1000\|interior\|hardware\|hardwareShape` | 6 Interior_LOD2 | vf3 / 16 | 285 | 168 | (-0.899,0.173,-2.287)..(0.902,1.232,2.225) | COLLAPSE -> degenerate |
| 71 | LOD_1000 | `LOD_1000\|driver\|driverShape` | 23 Driver_LOD2 | vf3 / 16 | 78 | 68 | (0.022,0.246,-0.307)..(0.656,1.150,0.730) | COLLAPSE -> degenerate |
| 72 | LOD_4000 | `LOD_4000\|tire_rear_left_Group\|tire\|tireShape_tireTread_LOD0` | 8 tireTread_LOD0 | vf4 / 24 | 72 | 68 | (0.600,-0.012,-1.515)..(0.939,0.692,-0.810) | KEEP (tire/wheel) |
| 73 | LOD_12000 | `LOD_12000\|tire_front_left_Group\|tire\|tireShape_tireTread_LOD0` | 8 tireTread_LOD0 | vf4 / 24 | 144 | 140 | (0.580,-0.012,1.266)..(0.910,0.692,1.970) | KEEP (tire/wheel) |
| 74 | LOD_4000 | `LOD_4000\|tire_rear_right_Group\|tire\|tireShape_tireTread_LOD0` | 8 tireTread_LOD0 | vf4 / 24 | 72 | 68 | (-0.949,-0.012,-1.514)..(-0.609,0.692,-0.810) | KEEP (tire/wheel) |
| 75 | LOD_12000 | `LOD_12000\|tire_rear_left_Group\|tire\|tireShape_tireTread_LOD0` | 8 tireTread_LOD0 | vf4 / 24 | 144 | 140 | (0.600,-0.012,-1.515)..(0.929,0.692,-0.810) | KEEP (tire/wheel) |
| 76 | LOD_12000 | `LOD_12000\|tire_front_right_Group\|tire\|tireShape_tireTread_LOD0` | 8 tireTread_LOD0 | vf4 / 24 | 144 | 140 | (-0.906,-0.012,1.266)..(-0.577,0.692,1.970) | KEEP (tire/wheel) |
| 77 | LOD_12000 | `LOD_12000\|tire_rear_right_Group\|tire\|tireShape_tireTread_LOD0` | 8 tireTread_LOD0 | vf4 / 24 | 144 | 140 | (-0.938,-0.012,-1.514)..(-0.609,0.692,-0.810) | KEEP (tire/wheel) |
| 78 | LOD_4000 | `LOD_4000\|tire_front_right_Group\|tire\|tireShape_tireTread_LOD0` | 8 tireTread_LOD0 | vf4 / 24 | 72 | 68 | (-0.917,-0.012,1.266)..(-0.577,0.692,1.970) | KEEP (tire/wheel) |
| 79 | LOD_4000 | `LOD_4000\|tire_front_left_Group\|tire\|tireShape_tireTread_LOD0` | 8 tireTread_LOD0 | vf4 / 24 | 72 | 68 | (0.580,-0.012,1.266)..(0.920,0.692,1.970) | KEEP (tire/wheel) |
| 80 | LOD_12000 | `LOD_12000\|tire_front_left_Group\|tire\|tireShape_tireFL_LOD0` | 9 tireFL_LOD0 | vf4 / 24 | 140 | 220 | (0.898,-0.012,1.266)..(0.942,0.692,1.970) | KEEP (tire/wheel) |
| 81 | LOD_4000 | `LOD_4000\|tire_front_left_Group\|tire\|tireShape_tireFL_LOD0` | 9 tireFL_LOD0 | vf4 / 24 | 50 | 60 | (0.908,-0.012,1.266)..(0.942,0.692,1.970) | KEEP (tire/wheel) |
| 82 | LOD_4000 | `LOD_4000\|tire_front_right_Group\|tire\|tireShape_tireFR_LOD0` | 10 tireFR_LOD0 | vf4 / 24 | 50 | 60 | (-0.938,-0.012,1.266)..(-0.904,0.692,1.970) | KEEP (tire/wheel) |
| 83 | LOD_12000 | `LOD_12000\|tire_front_right_Group\|tire\|tireShape_tireFR_LOD0` | 10 tireFR_LOD0 | vf4 / 24 | 140 | 220 | (-0.938,-0.012,1.266)..(-0.895,0.692,1.970) | KEEP (tire/wheel) |
| 84 | LOD_4000 | `LOD_4000\|tire_rear_left_Group\|tire\|tireShape_tireRL_LOD0` | 11 tireRL_LOD0 | vf4 / 24 | 50 | 60 | (0.927,-0.012,-1.515)..(0.961,0.692,-0.810) | KEEP (tire/wheel) |
| 85 | LOD_12000 | `LOD_12000\|tire_rear_left_Group\|tire\|tireShape_tireRL_LOD0` | 11 tireRL_LOD0 | vf4 / 24 | 140 | 220 | (0.917,-0.012,-1.515)..(0.961,0.692,-0.810) | KEEP (tire/wheel) |
| 86 | LOD_4000 | `LOD_4000\|tire_rear_right_Group\|tire\|tireShape_tireRR_LOD0` | 12 tireRR_LOD0 | vf4 / 24 | 50 | 60 | (-0.971,-0.012,-1.514)..(-0.937,0.692,-0.810) | KEEP (tire/wheel) |
| 87 | LOD_12000 | `LOD_12000\|tire_rear_right_Group\|tire\|tireShape_tireRR_LOD0` | 12 tireRR_LOD0 | vf4 / 24 | 140 | 220 | (-0.971,-0.012,-1.514)..(-0.927,0.692,-0.810) | KEEP (tire/wheel) |
| 88 | LOD_1000 | `LOD_1000\|tire_front_right_Group\|tire\|tireShape_tireTread_LOD2` | 22 tireTread_LOD2 | vf3 / 16 | 22 | 20 | (-0.917,-0.001,1.260)..(-0.596,0.681,1.976) | KEEP (tire/wheel) |
| 89 | LOD_1000 | `LOD_1000\|tire_rear_right_Group\|tire\|tireShape_tireTread_LOD2` | 22 tireTread_LOD2 | vf3 / 16 | 22 | 20 | (-0.949,-0.001,-1.521)..(-0.628,0.681,-0.804) | KEEP (tire/wheel) |
| 90 | LOD_1000 | `LOD_1000\|tire_rear_left_Group\|tire\|tireShape_tireTread_LOD2` | 22 tireTread_LOD2 | vf3 / 16 | 22 | 20 | (0.619,-0.001,-1.521)..(0.939,0.682,-0.804) | KEEP (tire/wheel) |
| 91 | LOD_1000 | `LOD_1000\|tire_front_left_Group\|tire\|tireShape_tireTread_LOD2` | 22 tireTread_LOD2 | vf3 / 16 | 22 | 20 | (0.600,-0.002,1.260)..(0.920,0.682,1.976) | KEEP (tire/wheel) |
| 92 | LOD_1000 | `LOD_1000\|tire_front_left_Group\|tire\|tireShape_tireFL_LOD2` | 24 tireFL_LOD2 | vf3 / 16 | 6 | 4 | (0.922,-0.007,1.225)..(0.922,0.687,2.012) | KEEP (tire/wheel) |
| 93 | LOD_40 | `LOD_40\|tire_front_left_Group\|tire\|tireShape` | 24 tireFL_LOD2 | vf3 / 16 | 14 | 10 | (0.658,-0.017,1.213)..(0.979,0.687,2.023) | KEEP (tire/wheel) |
| 94 | LOD_500 | `LOD_500\|tire_front_left_Group\|tire\|tireShape` | 24 tireFL_LOD2 | vf3 / 16 | 14 | 10 | (0.602,-0.017,1.213)..(0.922,0.687,2.023) | KEEP (tire/wheel) |
| 95 | LOD_1000 | `LOD_1000\|tire_rear_left_Group\|tire\|tireShape_tireRL_LOD2` | 25 tireRL_LOD2 | vf3 / 16 | 6 | 4 | (0.942,-0.007,-1.556)..(0.942,0.687,-0.769) | KEEP (tire/wheel) |
| 96 | LOD_500 | `LOD_500\|tire_rear_left_Group\|tire\|tireShape` | 25 tireRL_LOD2 | vf3 / 16 | 14 | 10 | (0.628,-0.017,-1.567)..(0.949,0.687,-0.757) | KEEP (tire/wheel) |
| 97 | LOD_40 | `LOD_40\|tire_rear_left_Group\|tire\|tireShape` | 25 tireRL_LOD2 | vf3 / 16 | 14 | 10 | (0.678,-0.017,-1.567)..(0.998,0.687,-0.757) | KEEP (tire/wheel) |
| 98 | LOD_500 | `LOD_500\|tire_front_right_Group\|tire\|tireShape` | 26 tireFR_LOD2 | vf3 / 16 | 14 | 10 | (-0.923,-0.017,1.213)..(-0.603,0.687,2.023) | KEEP (tire/wheel) |
| 99 | LOD_1000 | `LOD_1000\|tire_front_right_Group\|tire\|tireShape_tireFR_LOD2` | 26 tireFR_LOD2 | vf3 / 16 | 6 | 4 | (-0.918,-0.007,1.225)..(-0.918,0.687,2.012) | KEEP (tire/wheel) |
| 100 | LOD_40 | `LOD_40\|tire_front_right_Group\|tire\|tireShape` | 26 tireFR_LOD2 | vf3 / 16 | 14 | 10 | (-0.975,-0.017,1.213)..(-0.655,0.687,2.023) | KEEP (tire/wheel) |
| 101 | LOD_500 | `LOD_500\|tire_rear_right_Group\|tire\|tireShape` | 27 tireRR_LOD2 | vf3 / 16 | 14 | 10 | (-0.955,-0.017,-1.566)..(-0.634,0.687,-0.757) | KEEP (tire/wheel) |
| 102 | LOD_1000 | `LOD_1000\|tire_rear_right_Group\|tire\|tireShape_tireRR_LOD2` | 27 tireRR_LOD2 | vf3 / 16 | 6 | 4 | (-0.949,-0.007,-1.556)..(-0.949,0.687,-0.769) | KEEP (tire/wheel) |
| 103 | LOD_40 | `LOD_40\|tire_rear_right_Group\|tire\|tireShape` | 27 tireRR_LOD2 | vf3 / 16 | 14 | 10 | (-1.008,-0.017,-1.566)..(-0.687,0.687,-0.757) | KEEP (tire/wheel) |
| 104 | LOD_12000 | `LOD_12000\|tire_rear_right_Group\|tire_Blown\|tire_BlownShape_tireRR_Blown` | 13 tireRR_Blown | vf4 / 24 | 58 | 77 | (-1.003,0.064,-1.490)..(-0.892,0.650,-0.834) | KEEP (tire/wheel) |
| 105 | LOD_4000 | `LOD_4000\|tire_rear_right_Group\|tire_Blown\|tire_BlownShape_tireRR_Blown` | 13 tireRR_Blown | vf4 / 24 | 20 | 20 | (-0.981,0.064,-1.490)..(-0.890,0.634,-0.834) | KEEP (tire/wheel) |
| 106 | LOD_4000 | `LOD_4000\|tire_rear_left_Group\|tire_Blown\|tire_BlownShape_tireTreadBlown` | 14 tireTreadBlown | vf4 / 24 | 44 | 40 | (0.610,0.056,-1.490)..(0.972,0.634,-0.834) | KEEP (tire/wheel) |
| 107 | LOD_4000 | `LOD_4000\|tire_front_right_Group\|tire_Blown\|tire_BlownShape_tireTreadBlown` | 14 tireTreadBlown | vf4 / 24 | 44 | 40 | (-0.949,0.056,1.290)..(-0.587,0.634,1.946) | KEEP (tire/wheel) |
| 108 | LOD_4000 | `LOD_4000\|tire_front_left_Group\|tire_Blown\|tire_BlownShape_tireTreadBlown` | 14 tireTreadBlown | vf4 / 24 | 44 | 40 | (0.590,0.056,1.290)..(0.952,0.634,1.946) | KEEP (tire/wheel) |
| 109 | LOD_12000 | `LOD_12000\|tire_rear_left_Group\|tire_Blown\|tire_BlownShape_tireTreadBlown` | 14 tireTreadBlown | vf4 / 24 | 80 | 83 | (0.610,0.056,-1.490)..(0.972,0.650,-0.834) | KEEP (tire/wheel) |
| 110 | LOD_12000 | `LOD_12000\|tire_rear_right_Group\|tire_Blown\|tire_BlownShape_tireTreadBlown` | 14 tireTreadBlown | vf4 / 24 | 80 | 83 | (-0.981,0.056,-1.490)..(-0.620,0.650,-0.834) | KEEP (tire/wheel) |
| 111 | LOD_12000 | `LOD_12000\|tire_front_left_Group\|tire_Blown\|tire_BlownShape_tireTreadBlown` | 14 tireTreadBlown | vf4 / 24 | 80 | 83 | (0.590,0.056,1.290)..(0.952,0.650,1.946) | KEEP (tire/wheel) |
| 112 | LOD_4000 | `LOD_4000\|tire_rear_right_Group\|tire_Blown\|tire_BlownShape_tireTreadBlown` | 14 tireTreadBlown | vf4 / 24 | 44 | 40 | (-0.981,0.056,-1.490)..(-0.620,0.634,-0.834) | KEEP (tire/wheel) |
| 113 | LOD_12000 | `LOD_12000\|tire_front_right_Group\|tire_Blown\|tire_BlownShape_tireTreadBlown` | 14 tireTreadBlown | vf4 / 24 | 80 | 83 | (-0.949,0.056,1.290)..(-0.587,0.650,1.946) | KEEP (tire/wheel) |
| 114 | LOD_12000 | `LOD_12000\|tire_rear_right_Group\|tire_Blown\|tire_BlownShape_tireRR_TornEdge` | 15 tireRR_TornEdge | vf4 / 24 | 72 | 72 | (-1.081,0.049,-1.604)..(-0.867,0.759,-0.720) | KEEP (tire/wheel) |
| 115 | LOD_4000 | `LOD_4000\|tire_rear_right_Group\|tire_Blown\|tire_BlownShape_tireRR_TornEdge` | 15 tireRR_TornEdge | vf4 / 24 | 48 | 48 | (-1.081,0.049,-1.594)..(-0.867,0.759,-0.730) | KEEP (tire/wheel) |
| 116 | LOD_12000 | `LOD_12000\|tire_front_right_Group\|tire_Blown\|tire_BlownShape_tireFR_TornEdge` | 16 tireFR_TornEdge | vf4 / 24 | 70 | 70 | (-1.049,0.049,1.176)..(-0.834,0.759,2.061) | KEEP (tire/wheel) |
| 117 | LOD_4000 | `LOD_4000\|tire_front_right_Group\|tire_Blown\|tire_BlownShape_tireFR_TornEdge` | 16 tireFR_TornEdge | vf4 / 24 | 48 | 48 | (-1.049,0.049,1.187)..(-0.834,0.759,2.049) | KEEP (tire/wheel) |
| 118 | LOD_12000 | `LOD_12000\|tire_front_right_Group\|tire_Blown\|tire_BlownShape_tireFR_Blown` | 17 tireFR_Blown | vf4 / 24 | 58 | 77 | (-0.971,0.064,1.290)..(-0.860,0.650,1.946) | KEEP (tire/wheel) |
| 119 | LOD_4000 | `LOD_4000\|tire_front_right_Group\|tire_Blown\|tire_BlownShape_tireFR_Blown` | 17 tireFR_Blown | vf4 / 24 | 20 | 20 | (-0.949,0.064,1.290)..(-0.858,0.634,1.946) | KEEP (tire/wheel) |
| 120 | LOD_4000 | `LOD_4000\|tire_rear_left_Group\|tire_Blown\|tire_BlownShape_tireRL_TornEdge` | 18 tireRL_TornEdge | vf4 / 24 | 48 | 48 | (0.857,0.049,-1.594)..(1.071,0.759,-0.730) | KEEP (tire/wheel) |
| 121 | LOD_12000 | `LOD_12000\|tire_rear_left_Group\|tire_Blown\|tire_BlownShape_tireRL_TornEdge` | 18 tireRL_TornEdge | vf4 / 24 | 72 | 72 | (0.857,0.049,-1.604)..(1.071,0.759,-0.720) | KEEP (tire/wheel) |
| 122 | LOD_12000 | `LOD_12000\|tire_rear_left_Group\|tire_Blown\|tire_BlownShape_tireRL_Blown` | 19 tireRL_Blown | vf4 / 24 | 58 | 77 | (0.883,0.064,-1.490)..(0.994,0.650,-0.834) | KEEP (tire/wheel) |
| 123 | LOD_4000 | `LOD_4000\|tire_rear_left_Group\|tire_Blown\|tire_BlownShape_tireRL_Blown` | 19 tireRL_Blown | vf4 / 24 | 20 | 20 | (0.881,0.064,-1.490)..(0.972,0.634,-0.834) | KEEP (tire/wheel) |
| 124 | LOD_12000 | `LOD_12000\|tire_front_left_Group\|tire_Blown\|tire_BlownShape_tireFL_Blown` | 20 tireFL_Blown | vf4 / 24 | 58 | 77 | (0.863,0.064,1.290)..(0.974,0.650,1.946) | KEEP (tire/wheel) |
| 125 | LOD_4000 | `LOD_4000\|tire_front_left_Group\|tire_Blown\|tire_BlownShape_tireFL_Blown` | 20 tireFL_Blown | vf4 / 24 | 20 | 20 | (0.861,0.064,1.290)..(0.952,0.634,1.946) | KEEP (tire/wheel) |
| 126 | LOD_12000 | `LOD_12000\|tire_front_left_Group\|tire_Blown\|tire_BlownShape_tireFL_TornEdge` | 21 tireFL_TornEdge | vf4 / 24 | 72 | 72 | (0.837,0.049,1.176)..(1.052,0.759,2.061) | KEEP (tire/wheel) |
| 127 | LOD_4000 | `LOD_4000\|tire_front_left_Group\|tire_Blown\|tire_BlownShape_tireFL_TornEdge` | 21 tireFL_TornEdge | vf4 / 24 | 48 | 48 | (0.837,0.049,1.187)..(1.052,0.759,2.049) | KEEP (tire/wheel) |
| 128 | LOD_12000 | `LOD_12000\|tire_front_left_Group\|hub\|hubShape_tire_frame` | 28 tire_frame | vf4 / 24 | 42 | 22 | (0.552,0.298,1.585)..(0.668,0.382,1.652) | KEEP (tire/wheel) |
| 129 | LOD_12000 | `LOD_12000\|tire_front_right_Group\|hub\|hubShape_tireFR_LOD0_NoBlends` | 31 tireFR_LOD0_NoBlends | vf4 / 24 | 390 | 430 | (-0.908,0.121,1.399)..(-0.661,0.559,1.837) | KEEP (tire/wheel) |
| 130 | LOD_4000 | `LOD_4000\|tire_front_right_Group\|hub\|hubShape_tireFR_LOD0_NoBlends` | 31 tireFR_LOD0_NoBlends | vf4 / 24 | 125 | 130 | (-0.904,0.115,1.393)..(-0.783,0.565,1.843) | KEEP (tire/wheel) |
| 131 | LOD_12000 | `LOD_12000\|tire_front_left_Group\|hub\|hubShape_tireFL_LOD0_NoBlends` | 32 tireFL_LOD0_NoBlends | vf4 / 24 | 388 | 430 | (0.661,0.121,1.399)..(0.911,0.559,1.836) | KEEP (tire/wheel) |
| 132 | LOD_4000 | `LOD_4000\|tire_front_left_Group\|hub\|hubShape_tireFL_LOD0_NoBlends` | 32 tireFL_LOD0_NoBlends | vf4 / 24 | 125 | 130 | (0.786,0.115,1.393)..(0.908,0.565,1.843) | KEEP (tire/wheel) |
| 133 | LOD_12000 | `LOD_12000\|tire_rear_right_Group\|hub\|hubShape_tireRR_LOD0_NoBlends` | 33 tireRR_LOD0_NoBlends | vf4 / 24 | 294 | 354 | (-0.940,0.121,-1.381)..(-0.824,0.559,-0.943) | KEEP (tire/wheel) |
| 134 | LOD_4000 | `LOD_4000\|tire_rear_right_Group\|hub\|hubShape_tireRR_LOD0_NoBlends` | 33 tireRR_LOD0_NoBlends | vf4 / 24 | 125 | 130 | (-0.937,0.115,-1.387)..(-0.815,0.565,-0.937) | KEEP (tire/wheel) |
| 135 | LOD_12000 | `LOD_12000\|tire_rear_left_Group\|hub\|hubShape_tireRL_LOD0_NoBlends` | 34 tireRL_LOD0_NoBlends | vf4 / 24 | 292 | 354 | (0.814,0.121,-1.381)..(0.931,0.559,-0.944) | KEEP (tire/wheel) |
| 136 | LOD_4000 | `LOD_4000\|tire_rear_left_Group\|hub\|hubShape_tireRL_LOD0_NoBlends` | 34 tireRL_LOD0_NoBlends | vf4 / 24 | 125 | 130 | (0.806,0.115,-1.387)..(0.927,0.565,-0.937) | KEEP (tire/wheel) |
| 137 | LOD_12000 | `LOD_12000\|tire_rear_left_Group\|hub\|hubShape_tireTread_LOD0_NoBlends` | 35 tireTread_LOD0_NoBlends | vf4 / 24 | 42 | 40 | (0.600,0.126,-1.376)..(0.912,0.554,-0.948) | KEEP (tire/wheel) |
| 138 | LOD_12000 | `LOD_12000\|tire_front_right_Group\|hub\|hubShape_tireTread_LOD0_NoBlends` | 35 tireTread_LOD0_NoBlends | vf4 / 24 | 42 | 40 | (-0.889,0.126,1.404)..(-0.577,0.554,1.832) | KEEP (tire/wheel) |
| 139 | LOD_4000 | `LOD_4000\|tire_rear_left_Group\|hub\|hubShape_tireTread_LOD0_NoBlends` | 35 tireTread_LOD0_NoBlends | vf4 / 24 | 26 | 24 | (0.600,0.136,-1.366)..(0.912,0.544,-0.958) | KEEP (tire/wheel) |
| 140 | LOD_4000 | `LOD_4000\|tire_front_left_Group\|hub\|hubShape_tireTread_LOD0_NoBlends` | 35 tireTread_LOD0_NoBlends | vf4 / 24 | 26 | 24 | (0.580,0.136,1.414)..(0.892,0.544,1.822) | KEEP (tire/wheel) |
| 141 | LOD_4000 | `LOD_4000\|tire_rear_right_Group\|hub\|hubShape_tireTread_LOD0_NoBlends` | 35 tireTread_LOD0_NoBlends | vf4 / 24 | 26 | 24 | (-0.921,0.136,-1.366)..(-0.609,0.544,-0.958) | KEEP (tire/wheel) |
| 142 | LOD_12000 | `LOD_12000\|tire_front_left_Group\|hub\|hubShape_tireTread_LOD0_NoBlends` | 35 tireTread_LOD0_NoBlends | vf4 / 24 | 42 | 40 | (0.580,0.126,1.404)..(0.892,0.554,1.832) | KEEP (tire/wheel) |
| 143 | LOD_12000 | `LOD_12000\|tire_rear_right_Group\|hub\|hubShape_tireTread_LOD0_NoBlends` | 35 tireTread_LOD0_NoBlends | vf4 / 24 | 42 | 40 | (-0.921,0.126,-1.376)..(-0.609,0.554,-0.948) | KEEP (tire/wheel) |
| 144 | LOD_4000 | `LOD_4000\|tire_front_right_Group\|hub\|hubShape_tireTread_LOD0_NoBlends` | 35 tireTread_LOD0_NoBlends | vf4 / 24 | 26 | 24 | (-0.889,0.136,1.414)..(-0.577,0.544,1.822) | KEEP (tire/wheel) |
| 145 | LOD_12000 | `LOD_12000\|boot\|bootShape_Alpha` | 2 Alpha | vf4 / 24 | 54 | 26 | (-0.646,0.915,-2.359)..(0.643,1.071,-1.682) | COLLAPSE -> degenerate |
| 146 | LOD_4000 | `LOD_4000\|hood\|hoodShape_Alpha` | 2 Alpha | vf4 / 24 | 16 | 8 | (-0.625,0.707,1.983)..(0.625,0.749,2.223) | COLLAPSE -> degenerate |
| 147 | LOD_12000 | `LOD_12000\|hood\|hoodShape_Alpha` | 2 Alpha | vf4 / 24 | 38 | 18 | (-0.731,0.707,1.162)..(0.731,0.941,2.223) | COLLAPSE -> degenerate |
| 148 | LOD_12000 | `LOD_12000\|glass\|glassShape_Alpha_NoSkinning` | 29 Alpha_NoSkinning | vf3 / 16 | 48 | 42 | (-0.515,1.180,-1.407)..(0.495,1.320,-0.986) | COLLAPSE -> degenerate |
| 149 | LOD_4000 | `LOD_4000\|interior\|otherBits\|otherBitsShape` | 29 Alpha_NoSkinning | vf3 / 16 | 8 | 4 | (0.127,0.598,-0.321)..(0.794,1.202,0.263) | COLLAPSE -> degenerate |
| 150 | LOD_4000 | `LOD_4000\|glass\|glassShape_Alpha_NoSkinning` | 29 Alpha_NoSkinning | vf3 / 16 | 48 | 42 | (-0.515,1.180,-1.407)..(0.495,1.320,-0.986) | COLLAPSE -> degenerate |
| 151 | LOD_500 | `LOD_500\|interior\|otherBits\|otherBitsShape` | 29 Alpha_NoSkinning | vf3 / 16 | 4 | 2 | (0.597,0.881,-0.322)..(0.789,1.191,0.263) | COLLAPSE -> degenerate |
| 152 | (none) | `alphaBitsShape` | 29 Alpha_NoSkinning | vf3 / 16 | 11 | 8 | (0.127,0.619,-0.323)..(0.794,1.209,0.263) | COLLAPSE -> degenerate |
| 153 | LOD_1000 | `LOD_1000\|glass\|glassShape_Alpha_NoSkinning` | 29 Alpha_NoSkinning | vf3 / 16 | 24 | 18 | (-0.507,1.163,-1.397)..(0.489,1.318,-0.990) | COLLAPSE -> degenerate |
| 154 | LOD_1000 | `LOD_1000\|interior\|otherBits\|otherBitsShape` | 29 Alpha_NoSkinning | vf3 / 16 | 8 | 4 | (0.125,0.601,-0.322)..(0.793,1.209,0.263) | COLLAPSE -> degenerate |
| 155 | LOD_4000 | `LOD_4000\|bumpDraft\|bumpDraftShape` | 30 bump_Draft | vf3 / 16 | 4 | 2 | (-0.400,0.520,-2.727)..(0.400,1.295,-2.529) | COLLAPSE -> degenerate |
| 156 | LOD_1000 | `LOD_1000\|bumpDraft\|bumpDraftShape` | 30 bump_Draft | vf3 / 16 | 4 | 2 | (-0.400,0.520,-2.727)..(0.400,1.295,-2.529) | COLLAPSE -> degenerate |
| 157 | LOD_12000 | `LOD_12000\|bumpDraft\|bumpDraftShape` | 30 bump_Draft | vf3 / 16 | 4 | 2 | (-0.400,0.520,-2.727)..(0.400,1.295,-2.529) | COLLAPSE -> degenerate |
| 158 | LOD_12000 | `LOD_12000\|glass\|glassShape_Glass_LOD0` | 0 Glass_LOD0 | vf2 / 20 | 355 | 398 | (-0.830,0.884,-1.790)..(0.859,1.318,1.025) | COLLAPSE -> degenerate |
| 159 | LOD_4000 | `LOD_4000\|glass\|glassShape_Glass_LOD1` | 3 Glass_LOD1 | vf2 / 20 | 103 | 87 | (-0.830,0.884,-1.790)..(0.859,1.318,1.025) | COLLAPSE -> degenerate |
| 160 | LOD_1000 | `LOD_1000\|glass\|glassShape_Glass_LOD1` | 0 Glass_LOD0 | vf2 / 20 | 36 | 24 | (-0.830,0.884,-1.759)..(0.859,1.314,0.994) | COLLAPSE -> degenerate |

