# Piston Cup 2006 3D Garage Banner + Dedicated Camera

Builder: [`tools/convert/garage_banner.py`](../tools/convert/garage_banner.py)  
Verified against: `D:\Games\NASCAR09-NOBK-Online\Game_Extracted_Vanilla\qkl_boot.ast`
(read-only) and `PCRS2006.zip` (read-only).  All test artefacts live under the
git-ignored `work/garage_banner_test/`.

This tool gives the 4th series (`PISTONCUP.SRS`) a real **Piston Cup 2006**
hanging banner in the 3D garage and a dedicated garage camera that frames it
exactly like the three shipped series cameras:

* **Banner**: the decorative vertical `Banner_EA` flag hanging on the same wall
  as the Sprint / Nationwide / Craftsman flags (right next to the Sprint flag)
  is reshaped in place into a wide horizontal hanging banner with the exact
  same physical size/height as the three series flags, and its texture
  `EA_FLAG_TRAN.XPR` is replaced by a crisp 512x1024 DXT3 Piston Cup artwork.
* **Camera**: `PISTONCUP_CAMERA_INDEX = 7`.  Camera slot 7 in `fegarage.feb`
  was an unused duplicate of Camera 6 (`seriescraftsman2`); it is repurposed
  into `seriespistoncup` by cloning Camera 4 (`seriessprint`) and shifting it
  along the wall by the exact banner centre delta.  No FEB table/count/size
  changes are needed (file stays 18,608 bytes).
* **SRS**: `PISTONCUP.SRS` must set `Series Screen Camera Index = 7`.
* **garage.AST**: only `GARAGE.RSF` and `EA_FLAG_TRAN.XPR` change; all other
  116 entries are byte-identical.

---

## 1. `garage.AST` (118 entries) flag / banner audit

`qkl_boot.ast` entry 4177 (`garage.AST`, 18,618,196 B stored) is a BGFA1.05
archive (118 entries, hash-sorted, `off_w=3`, `zsize_w=3`, `delta_w=3`,
`align=8`, name field 99 bytes).  `GARAGE.RSF` is entry 19
(`RES`/type 0, 7,673,520 B uncompressed).

All banner/flag `.XPR` textures in `garage.AST`:

| Texture entry | Size | Format | Dims | Mips | Used by |
|---|---:|---|---|---|---|
| `FLAG_NEXTEL_TRAN.XPR` | 737,376 | DXT3 | 512x1024 | 11 (packed) | **Sprint** big hanging flag (mesh 200 near + mesh 201 far) + 8 Champion strips |
| `FLAG_NNS_TRAN.XPR` | 737,376 | DXT3 | 512x1024 | 11 | **Nationwide** big hanging flag (mesh 206/207) + strips |
| `FLAG_TRUCK_TRAN.XPR` | 737,376 | DXT3 | 512x1024 | 11 | **Craftsman** big hanging flag (mesh 224/225) + strips |
| `EA_FLAG_TRAN.XPR` | 393,312 | DXT3 | 256x1024 | 11 | vertical EA flag mesh 204 next to Sprint + 3 far copies mesh 205 |
| `NASCAR08_FLAG_TRAN.XPR` | 393,312 | DXT3 | 256x1024 | 11 | vertical "50 NASCAR" flag mesh 203 + 3 far copies mesh 202 |
| `EA_CENTER_FLAG_COL.XPR` | 393,312 | DXT5 | 256x1024 | 11 | back-wall triptych centre panel mesh 181 |
| `EA_FLANK_FLAG_COL.XPR` | 393,312 | DXT5 | 256x1024 | 11 | back-wall triptych panel mesh 183 |
| `EA_FLANK2_FLAG_COL.XPR` | 393,312 | DXT5 | 256x1024 | 11 | back-wall triptych panel mesh 182 |
| `BANNER_1_COL.XPR` | 213,088 | DXT5 | 512x256 | 10 | low trio banner mesh 15 + 3 wall billboards (mesh 16/17) |
| `BANNER_2_COL.XPR` | 213,088 | DXT5 | 512x256 | 10 | low trio banner mesh 25 + wall billboard mesh 21 |
| `BANNER_3_COL.XPR` | 213,088 | DXT5 | 512x256 | 10 | low trio banner mesh 18 + wall billboard mesh 20 |
| `BANNER_PAINTBOOTH_COL.XPR` | 106,592 | DXT1 | 512x256 | 10 | paint-booth sponsor plaque mesh 57 |
| `LM_GARAGE_BANNERS_LIGHT.XPR` | 1,441,888 | DXT5 | 1024x1024 | 11 | shared lightmap atlas for every flag material |

No other flag/banner textures exist in `garage.AST` (the remaining entries are
garage props / walls / tools / characters).  Decoding all flag textures to
`work/garage_banner_test/raw/garage/` shows:

* `FLAG_NEXTEL_TRAN` = Sprint logo (yellow/silver).
* `FLAG_NNS_TRAN` = Nationwide Series logo (blue/silver).
* `FLAG_TRUCK_TRAN` = Craftsman Truck Series logo (red/silver).
* `EA_FLAG_TRAN` = vertical black EA SPORTS cloth banner (1:4 texture).
* `NASCAR08_FLAG_TRAN` = vertical 50 NASCAR cloth banner (1:4 texture).
* The three `EA_*_FLAG_COL` textures are a 3-panel EA SPORTS wall triptych.
* `BANNER_1/2/3_COL` are the 512x256 series logo banners (Sprint / Nationwide
  / Craftsman) used both low behind the car bay and as large wall billboards.

### 1.1 The three series flags in 3D (`GARAGE.RSF`)

`GARAGE.RSF` is a standard RSF (`INFO`, `JOBN`, `GEOM`, `TEXT`, `SHDR`, `MATL`,
`SGRF`; 234 meshes, 202 materials).  The three series hanging flags live on the
same wall plane `x ~= 3.22`:

| Mesh | Material / shader | Texture | Center (x, y, z) | Size (x, y, z) |
|---|---|---|---|---|
| 200 `Waving_flag\|Banner_Sprint\|Banner\|BannerShape` | 132 `flagSprint` / `fE_flag.fx` | `FLAG_NEXTEL_TRAN` | (3.2213, 8.5221, 40.1137) | (0.1139, 3.3315, 4.6336) |
| 207 `Waving_flag\|Banner_NNS\|Banner\|BannerShape` | 145 `flagNNS` / `fE_flag.fx` | `FLAG_NNS_TRAN` | (3.2213, 8.5221, 32.6755) | (0.1139, 3.3315, 4.6336) |
| 224 `Waving_flag\|Banner_Truck\|Banner\|BannerShape` | 146 `flagTruck` / `fe_Flag.fx` | `FLAG_TRUCK_TRAN` | (3.2213, 8.5221, 25.1271) | (0.1139, 3.3315, 4.6336) |

Their companion "Champion1..8" meshes sample the lower V-bands of the same
512x1024 textures (`v` 0.44..0.99) to draw the layered pennant skirt below each
banner.  The main banner mesh samples only the top band `v = 0.00774..0.47583`
(the silver logo cloth).  The flag shader also applies wind animation
(`flagPos`, `animAmplitude`, `animFrequency`) and a 1024x1024 lightmap
(`LM_GARAGE_BANNERS_LIGHT.XPR`) via vertex colour/uv2.

### 1.2 The flanking vertical banners (what we repurposed)

On the same wall, right next to Sprint (z = 40.11):

| Mesh | Material | Texture | Center (x, y, z) | Size (x, y, z) | Notes |
|---|---|---|---|---|---|
| 204 `Waving_flag\|Banner_EA\|Banner_EAShape` | 139 `flag_EA_B` / `fE_flag.fx` | `EA_FLAG_TRAN` | (3.2864, 7.0655, 47.3476) | (0.1691, 6.8366, 2.3200) | **repurposed target** |
| 203 `Waving_flag\|Banner_NASCAR\|Banner_NASCARShape` | 138 `flag_NASCAR_B` / `fE_flag.fx` | `NASCAR08_FLAG_TRAN` | (3.2864, 7.0655, 51.2291) | (0.1691, 6.8366, 2.3200) | untouched |
| 205 `Waving_flag\|Banner_EA1\|Banner_EA1Shape` | 139 `flag_EA_B` | `EA_FLAG_TRAN` | 3 interleaved far-wall copies: z -40.55..-38.23, -6.88..-4.56, 12.52..14.84 | each copy 0.1691 x 6.8366 x 2.3200 | redirected to material 138 (`flag_NASCAR_B`) |
| 202 `Waving_flag\|Banner_NASCAR1\|Banner_NASCAR1Shape` | 138 `flag_NASCAR_B` | `NASCAR08_FLAG_TRAN` | 3 far copies interleaved with mesh 205 | — | untouched |

`mesh 204` and `mesh 205` share material 139 (`EA_FLAG_TRAN`).  Because we
reshape mesh 204 to be wide, mesh 205's three far copies are redirected to
existing vertical material 138 (`flag_NASCAR_B`) by editing the single MOEG
material-index word for mesh 205.  Those far decorative flags therefore become
regular 50 NASCAR vertical flags instead of displaying the wide Piston Cup
artwork stretched on a 1:3.4 vertical banner.  This is a 4-byte edit in the
GEOM MOEG table (ids 204/205 maps are stable in the vanilla RSF).

Other decorative banners (not chosen because they are either shared with
multiple meshes or lower quality for a wide series banner):

* Back-wall EA triptych panels meshes 181/182/183 at z = 73.19, x =
  6.21/8.64/11.09, y = 3.28 (2.03 x 5.99 m each, facing -Z).  Unique textures
  but only visible from the rear wall and also visible from other cameras
  (toyota/clippy).
* Low 3.18 x 1.99 m trio meshes 15/18/25 at z = 55.35 sharing
  `BANNER_1/2/3_COL` with large wall billboards.
* Paint-booth sponsor plaque mesh 57 (512x256 DXT1, not a hanging banner).

---

## 2. `fegarage.feb` camera container analysis

`fegarage.feb` is 18,608 bytes, big-endian, with 42 cameras.  Structure
discovered from the vanilla file:

```
0x00  u32  magic 0x00000103
0x04  u32  camera_count = 42
0x08  u32  camera_table_offset = 0x24
0x0c  u32  transition_track_count = 8
0x10  u32  transition_track_table_offset = 0x1134
0x14  u32  transition_pair_count = 22
0x18  u32  transition_pair_table_offset = 0x1194
0x1c  u32  lookup_count = 7
0x20  u32  lookup_table_offset = 0x129c

0x24 + i*0x68   camera record i (104 bytes):
    +0x00  64-byte NUL-padded ASCII name
    +0x40  9 x BE float32:
              pos.x, pos.y, pos.z, 0.0,
              quat.x, quat.y, quat.z, quat.w,
              fov_degrees
    +0x64  u32 0x000012d4 (constant across all 42 records)
```

After the camera table at `0x1134`:

* 8 animated transition tracks: `(from_cam, to_cam, absolute_file_offset)`,
  24 bytes each (`0x1134..0x1193`).  Targets: `(11,0)@0x1714`,
  `(11,31)@0x1e6c`, `(11,32)@0x25e8`, `(4,11)@0x2d64`,
  `(5,11)@0x32c4`, `(6,11)@0x3824`, `(12,2)@0x3d60`, `(2,12)@0x4374`.
  Camera 7 is in **no** transition track.
* 22 transition-pair entries at `0x1194` (12 bytes each: `(a,b,0)`), none
  mention camera 7.
* 7 lookup entries at `0x129c` (8 bytes each: `(camera_id, slot)`): camera ids
  2,41,20,27,28,29,30; no camera 7.
* Keyframe tracks (`0x12d4` + each offset above): 8-byte header
  (`BE u32 0x41f00000` duration = 30.0, `BE u32 frame_count`) followed by
  `frame_count * 36` bytes of 9 BE floats (pos xyz/quat xyzw/fov), e.g. track
  `0x2d64` is camera 4 -> camera 11.

### 2.1 FEB camera space <-> garage RSF world space

Fitting FEB cameras 4/5/6 against the Sprint / Nationwide / Craftsman flag
centres in `GARAGE.RSF` gives the exact deterministic transform:

```
world_position = (-feb.x, -feb.y, -feb.z)
world_forward  = -rotate(conjugate(quat), (0, 0, 1))
```

With this transform Cameras 4/5/6 all aim at their corresponding hanging flag
on wall `x ~= 3.22` from `x = -5.916`, `y = 6.962`, distance 9.258 m, FOV 35°.

Vanilla series cameras (identical orientation for all three):

| Index | Name | FEB position | World position | Forward | FOV |
|---:|---|---|---|---|---:|
| 4 | `seriessprint` | (5.9160, -6.9620, -40.9970) | (-5.9160, 6.9620, 40.9970) | (0.98696, 0.13683, -0.08480) | 35 |
| 5 | `seriesnational` | (5.9160, -6.9620, -33.6610) | (-5.9160, 6.9620, 33.6610) | same | 35 |
| 6 | `seriescraftsman` | (5.9160, -6.9620, -26.0390) | (-5.9160, 6.9620, 26.0390) | same | 35 |
| **7** | **`seriescraftsman2`** (vanilla) | (5.9160, -6.9620, -26.0390) | identical duplicate of 6 | same | 35 |

Quaternion for Cameras 4/5/6/7:
`(-0.050523158, 0.674571157, -0.046370160, 0.735017717)`.

Camera 7 is an exact duplicate of camera 6 and is not referenced by any SRS
(`SPRINT.SRS` = 4, `NATIONWIDE.SRS` = 5, `CRAFTSMAN.SRS` = 6) or by any
transition/lookup table.  Repurposing it is 100% layout-preserving and avoids
any risk from appending a 43rd camera or shifting the FEB track tables.

`Series Screen Camera Index` has no `<= 6` allowlist in the guest code (see
`docs/manufacturer_and_series_limits.md` §3.2: it is just passed through as the
list item's `camera` property; no range allowlist found).  More importantly,
camera index 7 **already exists in the shipped 42-camera FEB**, so the engine
already validates/supports index 7 as a loaded camera slot.  No XEX patch is
required.

---

## 3. Implementation (`tools/convert/garage_banner.py`)

### 3.1 Geometry reshape (in-place in `GARAGE.RSF`, same file size)

`reshape_ea_banner_rsf()` edits only the vertex stream of mesh 204
(`GEOM` stream 204, vfmt `p 3f32 / n 3s10n / t 4f16 / c 4f16`, stride 32,
114 vertices, 186 triangles) and one MOEG material-index word for mesh 205:

* Linear bbox remap from the original vertical banner bbox
  `min (3.2018, 3.6473, 46.1876) .. max (3.3709, 10.4838, 48.5076)`
  to the Sprint flag bbox (`mesh 200`) **shifted in Z** so its Z centre stays
  at the EA banner's original wall position:

  ```
  target bbox min = (3.164266, 6.856394, 45.030750)
  target bbox max = (3.278190, 10.187896, 49.664368)
  target centre   = (3.221228, 8.522145, 47.347559)
  target size     = 0.113924 x 3.331501 x 4.633618 m
  world Z shift   = 47.347559 - 40.113729 = +7.233830 m
  ```

  The mesh therefore has exactly the same size/height/silhouette as the three
  series flags and sits in the free wall slot between Sprint (z 37.80..42.43)
  and the vertical NASCAR flag (z 50.07..52.39): Piston Cup spans z
  45.03..49.66.

* UV remap: `u`/`v` are linearly remapped to the Sprint banner's top-band UV
  range `u 0.004162..0.997070`, `v 0.007740..0.475830`.  Lightmap `uv2` and
  vertex colours are preserved (same wall/lightmap region).
* Vertex normals are recomputed from the reshaped triangles and packed back to
  `3s10n`, aligned with the original outward normal.
* MOEG material index for mesh 205 (`Banner_EA1`) is changed from 139 to 138
  (`flag_NASCAR_B`) so the 3 far interleaved copies stay vertical flags.

`GARAGE.RSF` stays 7,673,520 bytes.  Chunk sizes are unchanged; `INFO`,
`JOBN`, `TEXT`, `SHDR`, `MATL`, `SGRF` chunks are byte-identical; only 1,465
geometry bytes in stream 204 and 1 byte in the mesh-205 MOEG material index
differ.

### 3.2 Piston Cup banner texture

`render_pistoncup_banner()` draws a 512x1024 RGBA banner at 2x supersampling
(design canvas width compensated for the non-square UV band so circles/text
have physical proportions on the 4.63 x 3.33 m mesh):

* silver racing-cloth background with folds/grain, dark hem, gold piping and
  two top grommets (matching the style of the shipped `FLAG_*_TRAN` flags);
* large layered gold racing oval with navy/black field, red `RACING SERIES`
  eyebrow, gold gradient `PISTON CUP` wordmark, checkered flags and `2006`
  pill, plus `CHAMPIONSHIP RACING SERIES` tagline;
* lower texture half continues the cloth (never sampled by the wide mesh,
  keeps mip transitions clean; the texture alpha is forced opaque because the
  mesh geometry itself carries the V-cut pennant silhouette).

The image is encoded with `xpr_mip.encode_xpr_with_mips` using the
**`FLAG_NEXTEL_TRAN.XPR`** template selected from the input `garage.AST`:
512x1024 DXT3 (0x53), 11 mips, packed mip tail, exact template file size
737,376 bytes.  This matches the shipped series flag format/shader/mip layout
exactly.  The new XPR replaces `EA_FLAG_TRAN.XPR` inside `garage.AST`, while
material 139 (`flag_EA_B`, shader `fE_flag.fx`, `LM_GARAGE_BANNERS_LIGHT`
1024x1024 lightmap, `lightMapExposure=0.8`, `colorModulation=[0.96,0.9696,1.0]`)
now lights the wide Piston Cup banner.

PCRS2006 art note: `PCRS2006/PCRS2006.dat` (99 entries) has
`art\logo_official.stp` / `art\logo_champ.stp` (100x45 ARGB4444 driver/champion
decals) and `art\winchamp.stp` (445x500 RGB565); none is a Piston Cup series
banner, so the banner uses crisp vector art with the same navy/gold/red/checker
palette as the rest of the 4th-series assets.

### 3.3 Camera patch (`Series Screen Camera Index = 7`)

`patch_fegarage_camera()` clones Camera 4's 104-byte record into slot 7,
renames it to `seriespistoncup`, and shifts it along the garage wall by
`world_z_shift = +7.233830 m` (= `-7.233830 m` in FEB's negated Z):

```
FEB pos  = (5.915999889, -6.961999893, -48.230831146)
world    = (-5.915999889, 6.961999893, 48.230831146)
forward  = (0.986957969, 0.136830777, -0.084802331)
quat     = (-0.050523158, 0.674571157, -0.046370160, 0.735017717)
FOV      = 35.0
```

All other bytes of `fegarage.feb` are untouched (file size 18,608 B; only
bytes 770..839 differ; camera count 42, header and all keyframe/transition
tables identical).

### 3.4 Framing verification (identical to Cameras 4/5/6)

Ray intersection with the banner wall plane `x = 3.221228` and apparent screen
fill (FOV 35°, 16:9):

| Camera | World pos | Distance | Ray hit y/z | Offset from banner centre | Fill W | Fill H |
|---|---|---:|---|---|---:|---:|
| 4 Sprint | (-5.916, 6.962, 40.997) | 9.258 | 8.229 / 40.212 | y -0.293, z +0.098 | 0.446 | 0.571 |
| 5 Nationwide | (-5.916, 6.962, 33.661) | 9.258 | 8.229 / 32.876 | y -0.293, z +0.200 | 0.446 | 0.571 |
| 6 Craftsman | (-5.916, 6.962, 26.039) | 9.258 | 8.229 / 25.254 | y -0.293, z +0.127 | 0.447 | 0.571 |
| **7 Piston Cup** | (-5.916, 6.962, 48.231) | 9.258 | 8.229 / 47.446 | y -0.293, z +0.098 | 0.446 | 0.571 |

Camera 7 has the exact same distance, height, orientation, FOV and relative
hit offset as Camera 4, and pans only 7.234 m along the same wall from Sprint
to Piston Cup — so selecting the 4th series slides smoothly along the series
banner wall straight onto the Piston Cup banner.  Ray-triangle intersection
against all non-target meshes along Camera 7 -> banner centre and corner rays
returns zero blockers.

---

## 4. Public API / CLI / Integration

```python
from tools.convert.garage_banner import (
    PISTONCUP_CAMERA_INDEX,              # 7
    build_pistoncup_garage_banner,
    build_pistoncup_garage_banner_detailed,
)

cam_idx, feb_bytes, garage_ast_bytes = build_pistoncup_garage_banner(
    original_fegarage_feb_bytes, original_garage_ast_bytes)
# cam_idx == 7; write PISTONCUP.SRS: Series Screen Camera Index = 7
# replace qkl_boot.ast entries fegarage.feb (4163) and garage.AST (4177)
```

`build_pistoncup_garage_banner_detailed(..., banner_image=None)` returns the
same tuple plus a details/verification dict.  Custom `banner_image` can be
passed to override the generated artwork.

CLI:

```powershell
# inspect cameras, flag textures, banner mesh positions
python tools/convert/garage_banner.py inspect `
    --extracted-dir "D:\Games\NASCAR09-NOBK-Online\Game_Extracted_Vanilla" `
    --out-dir work/garage_banner_test/inspect

# build patched files + banner PNGs / XPR
python tools/convert/garage_banner.py build `
    --extracted-dir "D:\Games\NASCAR09-NOBK-Online\Game_Extracted_Vanilla" `
    --out-dir work/garage_banner_test/out
# or --feb RAW_FEB --ast RAW_AST
```

`build` outputs under `--out-dir`:

* `fegarage_pistoncup.feb` (18,608 B)
* `garage_pistoncup.AST` (18,736,226 B, +118,030 B vs vanilla)
* `EA_FLAG_TRAN_pistoncup.XPR` (737,376 B, 512x1024 DXT3, 11 mips)
* `pistoncup_banner_mip0.png` .. `pistoncup_banner_mip10.png`
* `pistoncup_banner.png` (mip 0)
* `report.json` (camera, geometry, archive/mip verification metrics)

---

## 5. Verification summary (`work/garage_banner_test/out`)

* **FEB**: `fegarage.feb` unchanged in size (18,608 B) and camera count (42);
  only record 7 differs (bytes 770..839); every other camera and every
  transition/keyframe byte is identical.  Camera 7 ray hits the new banner at
  the same relative offset as Camera 4 hits Sprint.
* **RSF / GEOM**: `GARAGE.RSF` unchanged in size (7,673,520 B) and chunk
  layout; only GEOM stream 204 vertex data + mesh-205 MOEG material word
  changed.  Mesh 204 new bbox matches mesh 200 size exactly
  (0.113924 x 3.331501 x 4.633618 m) and its UV range matches the series
  top-band UV range.
* **Texture**: decoded all 11 mips of the new `EA_FLAG_TRAN.XPR`
  (512x1024 DXT3, 737,376 B, packed mips); mip coherence passes with max
  downsample MAE 9.083 (threshold 45).
* **Archive**: `garage.AST` reparsed (118 entries, hash-sorted, BGFA1.05);
  all 116 untouched entries decompress byte-identically to vanilla, both
  replaced entries match exactly, `verify_garage_ast_patch` passes.
* **Art previews**: `pistoncup_banner.png` (mip 0),
  `banner_physical_preview.png` (masked by the reshaped mesh UV silhouette and
  scaled to physical 4.63:3.33 aspect), `banner_silhouette.png`.
* **Occlusion**: ray-triangle tests from Camera 7 to banner centre/corners hit
  no non-target garage mesh.
