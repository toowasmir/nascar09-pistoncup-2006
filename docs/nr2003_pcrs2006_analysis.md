# NR2003 PCRS2006 (“Piston Cup Racing Series 2006”) — Format Analysis & Conversion Notes

Analysis of the external `PCRS2006.zip` distribution (NR2003 mod by racerspeed22 +
“NR2003 More Manufacturers Patcher”) for the NASCAR 09 Xbox 360 / NOBK.Online port.

All statements below were verified against the actual archive with the scripts in
`tools/nr2003/`; the verification run is documented at the end of this file. No
game assets or binary outputs are committed to Git (test output goes under
`work/nr2003_test/`, which is ignored).

---

## 1. Archive Contents (`PCRS2006.zip`)

114 zip entries = 6 directories + 108 files:

| Group | Count | Notes |
|---|---:|---|
| `PCRS2006/cars/*.cup.car` | 84 | One car per livery (FRAC container: CINI + CTEX + CREW) |
| `PCRS2006/cars/*.lst` | 6 | Roster/selection lists (`Cars.lst`, `champ 3.lst`, `testing.lst`, `talladega.lst`, `FMSMissingRacer.lst`, `'23 FMS Racers.lst`) |
| `PCRS2006/cars/ricky bobby.tga` | 1 | Portrait/extra TGA not referenced by the 3D pipeline |
| `PCRS2006/PCRS2006.dat` | 1 | Papyrus DAT archive, 99 entries (9,984,774 bytes) |
| Loose root files | 21 | INIs, loose `.3do`, loose `.mip`/`.stp`/`.tga` replacements (see §3) |

Every `.cup.car` has `CTYP` = `0x80000001` (bit 31 flag + class 1), all four chunks
`CTYP`, `CINI`, `CTEX`, `CREW`, and `CTEX`/`CREW` are DXT1 MIP chains.

---

## 2. `PCRS2006.dat` (Papyrus DAT archive)

### 2.1 Container layout

```
0x00  u32   archive hash (0x0b82ff9d for PCRS2006.dat)
0x04  u8[6] reserved (zero)
0x0a  TOC: entries until the first data offset (0x0b8c)
        u16 flags            (0x0005 normal, 0x0205 = bit 0x0200 compressed)
        u32 uncompressed_size
        u32 stored_size
        u32 absolute_data_offset
        u8  name_length
        u8[name_length] name
        u8  0x00 terminator
0xb8c payloads, back-to-back (no gaps/overlaps)
```

- **99 entries**; TOC ends exactly at `0x0b8c`, first payload is `slowgdyr_wc.mip`.
- **85 stored raw** (`flags=0x0005`, `size1 == size2`).
- **14 compressed** (`flags=0x0205`): `size1` = uncompressed size, `size2` = stored
  size. Every compressed payload starts with `00 06` and is **PKWARE DCL
  “implode”** (not zlib/LZSS). `dcl.py` (port of Mark Adler's `blast.c`) decodes all
  14 to exactly the declared `size1`; the container is **not** compressed at the
  chunk level, only these 14 entry payloads are.
- Compressed entries are the `.3do`/`.3do`-related files and `.cam` files:

| Entry | Stored (DCL) | Uncompressed |
|---|---:|---:|
| `make_a.3do` | 4,622,199 | 11,142,762 |
| `make_a_shadow.3do` | 2,651 | 6,126 |
| `make_a_light_cockpit.3do` | 1,726 | 10,056 |
| `make_a_pieces.3do` | 135,308 | 437,172 |
| `make_a_ui.3do` | 127,821 | 381,360 |
| `pacecar.3do` | 69,952 | 264,591 |
| `pacecar_shadow.3do` | 5,818 | 25,781 |
| `pacecar_lights.3do` | 3,908 | 15,601 |
| `wheels.3do` | 13,784 | 78,149 |
| `wheels_pace.3do` | 13,780 | 78,158 |
| `wheels_ui.3do` | 11,379 | 52,317 |
| `swheels.3do` | 13,784 | 78,149 |
| `make_a.cam` | 170 | 228 |
| `pacecar.cam` | 170 | 228 |

Other notable DAT entries: shared car MIPs (`bottom.mip`, `shiny_windows.mip`,
`environ.mip`, `interior.mip`, `shiny.mip`, `card*.mip`, tire speed MIPs, interior
dash/gauge MIPs), `art\logo_*.stp`, `num_*.stp`, and the `make_a*.3do`/`pacecar*.3do`/`wheels*.3do`
model set.

### 2.2 Loose files in the zip override the DAT (critical pitfall)

The zip puts **loose replacement files in the same `PCRS2006/` folder as the DAT**:

| Loose file | Loose size / spec | DAT version | Relationship |
|---|---|---|---|
| `make_a.3do` | 4,209,861 B; **10 car makes** | 11,142,762 B; **4 car makes** (stock NR2003 with driver/roof-flap/damage parts) | **Different — use the loose file for Cars-style bodies** |
| `make_a_ui.3do` | 2,990,313 B; 10 states | 381,360 B; 4 states | **Different** |
| `fastgdyr_wc.mip` | 1,398,708 B; 1024×512 DXT1 + **1,048,560 trailing bytes** | 22,364 B; 256×128 | Loose replacement (has unreferenced tail) |
| `mediumgdyr_wc.mip` | 350,148 B; 1024×512 DXT1 | 22,364 B; 256×128 | Loose replacement |
| `slowgdyr_wc.mip` | 350,148 B; 1024×512 DXT1 | 22,364 B; 256×128 | Loose replacement |
| `shiny.mip` | 1,398,776 B; 2048×1024 DXT1 | 15,244 B; 512×512 | Loose replacement |
| `light.mip`, `netting.mip`, `netting2.mip`, `s_foam.mip`, `shifter.mip`, `shiny_windows.mip` | identical to DAT | identical | No difference |
| `exhaust.mip`, `scrape.mip`, `mainback.stp`, `interior.tga`, `shiny.tga` | loose only | not in DAT | Loose-only assets |
| `2003season.ini`, `all.ini`, `series.def` | loose only | — | Series configuration |

In NR2003 a loose file in the series folder takes precedence over the DAT entry, so
**the running mod uses the loose 4.2 MB `make_a.3do` (10 makes)**. A converter that
only extracts `PCRS2006.dat` gets the wrong, stock 4-make model. The loose
`fastgdyr_wc.mip` has 1,048,560 bytes of appended data after the 11 declared BMAP
levels; parsers must stop after the declared chain instead of failing on trailing
bytes.

`wheels_pace.3do`, `wheels_ui.3do`, `swheels.3do`, `pacecar_shadow.3do`,
`pacecar_lights.3do`, `make_a_shadow.3do`, `make_a_light_cockpit.3do` and
`make_a_pieces.3do` exist **only inside the DAT**.

---

## 3. `.cup.car` Container & Driver Metadata

### 3.1 FRAC chunk layout

```
0x00  'FRAC'  u32(0)  u32(body_size = file_size - 12)
0x0c  child chunks: reversed-FourCC(4) u32(flags=0) u32(size) payload[size]
      one to three 0x20 padding bytes can sit between siblings (59 of 84 cars
      have padding: 16×1, 22×2, 21×3 bytes, mostly after CINI before CTEX; a
      converter must skip them; seen e.g. in `dinocomcq.cup.car`)
```

Read as little-endian u32 the reversed tag is the logical FourCC (`XETC` → `CTEX`,
`WERC` → `CREW`, `PYTC` → `CTYP`, `INIC` → `CINI`).

- `CTYP`: `0x80000001` in all 84 cars.
- `CINI`: CRLF INI text with sections `[AIParamDeviation]`, `[AIParamMean]`
  (15 AI params each), `[CareerStats]`, `[CurrentYearStats]` (7 ints each), `[Driver]`
  (`birth_date`, `car_class`, `car_make`, `car_number`, `first_name`, `home_town`,
  `last_name`, `sponsor`, `team_name`).
- Quirk: `car_number` is written with a leading space (`car_number= 95`); strip it
  before use. `birth_date`/`home_town` are empty in the Cars roster. `sponsor` /
  `team_name` often contain mod-author credits (`Scheme by Lumbud84`) instead of a
  real team; `driver` metadata is in `car_manifest.json`.
- `CTEX`: per-car paint scheme atlas (4096×2048 DXT1, 13 mips) — the `card.mip`
  referenced by the 3DOs.
- `CREW`: 512×512 DXT1, 10 mips — **byte-identical in all 84 cars**
  (SHA-256 prefix `8c08310ad55c`, 175,328 bytes stored).

`CTEX` is unique for 83 of 84 cars; `83Jones.cup.car` and `a.cup.car` (both Fred
Jones #83 / #86, “Papyrus Racing Games”) share the exact same CTEX bytes. All 84
CREW chunks are identical, so both can be deduplicated in a port.

### 3.2 MIP texture container (`CTEX`, `CREW`, `*.mip`)

```
+0x00  32-byte header
  u8  0x04, u8 0x00        signature
  u8  pixel_format         10 = DXT1, 11 = DXT3 (12 = DXT5 assumed)
  u8  address_flags        bit0 clamp U, bit1 clamp V  (car textures: 3)
  u32 width_exponent       CTEX 12 (4096); CREW 9 (512)
  u32 height_exponent      CTEX 11 (2048); CREW 9 (512)
  u32 color_key            CTEX/CREW 0xff000000
  u32 mip_count            CTEX 13; CREW 10
  u32 texture_option       0
  f32 texture_factor       CTEX 0.8; CREW 0.7
  u32 reserved             0
+0x20  BMAP levels, smallest → largest:
  BMAP { BMHD(14 bytes: u8 fmt, u32 w, u32 h, u32 pitch, u8 comp)
         [two 0x20 pad bytes]
         DATA { raw bytes, or PKWARE DCL stream when comp=1 } }
```

- All car CTEX/CREW are **DXT1 (`fmt=10`)**. Shared MIPs also use DXT3 (`fmt=11`,
  e.g. `bottom.mip`, `light.mip`, `netting.mip`, `glass.mip`, `card.mip`).
- Chunk bodies are padded so the next chunk starts on 4 bytes (`0x20 0x20` between
  BMHD and DATA). DATA payloads are exact-size.
- Compressed levels (`comp=1`) use the same PKWARE DCL stream as the DAT.
- CTEX mip chain: `1×1, 2×1, 4×2, 8×4, 16×8, 32×16, 64×32, 128×64` raw, then
  `256×128 (DCL), 512×256, 1024×512, 2048×1024, 4096×2048 (DCL)`.
- CREW mip chain: `1×1 … 512×512` (10 levels, all raw for all 84 cars).
- DXT decoding was verified through Pillow's DDS decoder by wrapping raw blocks in
  a minimal DDS header; a fallback legacy decoder exists for formats 3–7.
- `MipTexture` metadata includes `trailing_bytes`; only loose `fastgdyr_wc.mip` has
  trailing data (1,048,560 B).

### 3.3 Verified texture decode results

All **84/84 CTEX and 84/84 CREW** textures decode without errors. On a 128×128
sample of each decode: minimum livery unique colours = **9,483**, minimum crew
unique colours = **9,121**, worst non-blank pixel ratio = **0.6082**
(`52Scruggsd.cup.car`); every livery/crew sample is fully opaque at the sampled
scale. Focus cars (full 4096×2048 decode):

| Car | CTEX unique colours | non-blank (128²) | CREW unique colours | PNG |
|---|---:|---:|---:|---|
| `mcq.cup.car` (McQueen) | 42,711 | 0.6456 | 9,121 | `work/nr2003_test/textures/mcq_ctex.png` |
| `king.cup.car` (Strip Weathers) | 21,579 | 0.9320 | 9,121 | `work/nr2003_test/textures/king_ctex.png` |
| `Hicks.cup.car` (Chick Hicks) | 77,733 | 0.7170 | 9,121 | `work/nr2003_test/textures/Hicks_ctex.png` |
| `11Shortclutch.cup.car` (make 0) | 34,231 | 0.9919 | 9,121 | `work/nr2003_test/textures/11Shortclutch_ctex.png` |
| `36Carbureski.cup.car` (make 2) | 29,463 | 0.6094 | 9,121 | `work/nr2003_test/textures/36Carbureski_ctex.png` |
| `Racingtire.cup.car` (make 8) | 27,518 | 0.9922 | 9,121 | `work/nr2003_test/textures/Racingtire_ctex.png` |

A visual check of the rendered PNGs confirms the layout described below (body
panels on the left half; windshield with eyes at the upper right; rim/tire at the
lower right).

### 3.4 Paint-scheme atlas layout (same template for all 84 cars)

All 4096×2048 CTEX atlases generated by this mod share one template. Authoring
UVs use Direct3D convention: **V=0 is the top of the image** (the OBJ exporter
flips V as `1-v`). In texture space:

| Region | UV rectangle (u, v) | Contents |
|---|---|---|
| Left half | `u 0.00–0.50`, `v 0.00–1.00` | Top/roof, hood, sides, front/rear body panels, sponsor decals, grille/bumper |
| Right top | `u 0.50–1.00`, `v 0.00–~0.42` | **Windshield with character eyes** (white glass + pupils) |
| Right middle | `u 0.50–1.00`, `v ~0.42–0.72` | Mirrors / small decals / dark trim (varies by car) |
| Right bottom | `u 0.50–1.00`, `v ~0.72–1.00` | Rim + tire tread (and spare body bits for some cars) |

- **Eyes are baked into the paint scheme**, there is no separate eye texture.
- UV mapping of the eye region varies by make (see §5):
  - separate eye shapes: make 2 (`body_7_eyes`, UV `[0.516..0.994]×[0.018..0.350]`)
    and make 4 McQueen (`body_1_eye`, UV `[0.520..0.987]×[0.004..0.416]`);
  - baked into the main body/windshield mesh: makes 0, 1, 3, 5 (King), 6 (Hicks),
    7, 8, 9 (their body shapes span `u` up to ~0.99 and/or `v` through the right-top region).
- Example UV bounds (make 4 McQueen): `body_1` `[0.009,0.034]..[0.494,0.987]` (left
  half), `body_1_eye` `[0.520,0.004]..[0.987,0.416]` (right-top eyes),
  `body_1_bumper` `[0.018,0.028]..[0.207,0.175]`, `body_1_hood`
  `[0.072,0.461]..[0.189,0.734]`.

### 3.5 Shared vs per-car textures referenced by the 3DOs

| Texture reference | Where it comes from | Dimensions / format | Role |
|---|---|---|---|
| `card.mip` | **Per-car `CTEX`** (embedded in the `.cup.car`, not a DAT file for the mod cars) | 4096×2048 DXT1 13 mips | Paint scheme, numbers, sponsor, windshield eyes, spare rim |
| `environ.mip` | DAT | 256×256 DXT1, 9 mips | Environment/reflection map |
| `shiny.mip` | Loose override (DAT: 512×512) | 2048×1024 DXT1 | Specular/shine mask |
| `shiny_windows.mip` | DAT (same loose) | 128×128 DXT1 | Window overlay (near-white/transparent pattern) |
| `bottom.mip` | DAT | 256×256 DXT3, 9 mips | Underside / glass base |
| `interior.mip` | DAT | 512×512 DXT1 | Chassis / roll cage interior |
| `exhaust.mip` | Loose (not in DAT) | small MIP | Make 2 exhaust shape |
| `scrape.mip` | Loose (not in DAT) | small MIP | `frontScrape_*` shapes (makes 0, 8, 9) |
| `slowgdyr_wc.mip`, `mediumgdyr_wc.mip`, `fastgdyr_wc.mip`, `slowspec.mip` | Loose override 1024×512 DXT1; DAT 256×128 | tire textures by speed | Shared tires/rims |
| `wheel2.mip`, `wheel2_s.mip` | DAT | steering wheel / UI | Interior (cockpit state) |
| `dash1/2*.mip`, `doors.mip`, `apillars*.mip`, `foam.mip`, `s_foam.mip`, `catch.mip`, `glass*.mip`, `shifter.mip`, `tach*.mip`, `tachlight*.mip` | DAT | various | Cockpit/interior (`cockpitView` state 1) |
| `pacecar.mip` … `pacecar5.mip`, `slow/medium/fast_pace.mip`, `shiny_pacecar.mip` | DAT | 512×512 etc. | Pace car (5 `RandomPaintjob` states) |

Per-car textures in a `.cup.car`: **only `CTEX` (card.mip) and `CREW`**; everything
else is shared. In the stock DAT 4-make model (`DAT make_a.3do`), `card.mip` is a
512×512 DXT3 file and `card_chevrolet/dodge/ford/pontiac.mip` are 512×512 DXT1
manufacturer variants.

---

## 4. NR2003 `.3do` Object Stream Format

`.3do`/`.ptf` files are a depth-first serialized object graph with **no file
header**:

```
object reference:
  u32 object_handle       0 = null; known handle = back-reference;
                          new handle = followed by class + inline body
  u32 class_handle        known handle = reuse class name;
                          new handle = followed by lp_string class_name
  lp_string class_name    u32 byte_count incl. NUL + bytes
  descriptor body         u32 version, u32 name_length, name bytes,
                          then class-specific fields (little-endian, unaligned)
```

Arrays are serialized as `u32 alloc_size` followed by the data/objects; child
arrays (`children`) store only the `alloc_size` metadata, then each child object
immediately inline. Floats/box boundaries are IEEE-754 `f64` unless noted.

The parser in `threedo_reader.py` implements all descriptor classes relevant to the
car/pacecar models (and the track-only classes for completeness) and verifies exact
consumption of every file:

| Stream | Bytes | Objects | Root | Key contents |
|---|---:|---:|---|---|
| loose `make_a.3do` | 4,209,861 | 701 | `StateSwitchDescriptor` “cockpitView” | **10 car makes**; 55 Group, 132 Shape, 116 Geometry, 70 PlainVertexList, 47 RegionMorphVertexList, 116 TriList, 16 Transform, 12 LodSwitch, 38 Appearance, 76 Texture |
| loose `make_a_ui.3do` | 2,990,313 | 601 | `StateSwitchDescriptor` “cockpitView” | 108 Shape, 92 Geometry, 59 PlainVertexList, 34 RegionMorph, 92 TriList — **states 5–9 fall back to body_0** |
| DAT `make_a.3do` | 11,142,762 | 10,724 | `StateSwitchDescriptor` “cockpitView” | Stock NR2003 **4-make** model: 960 Shape, 6,479 TriStrip, 678 TriList, 737 RegionMorph, 154 PlainVertexList, 249 StateSwitch, 22 Transform, 8 AnimatedTransform, 12 Billboard, driver/roof flaps/damage parts |
| DAT `make_a_ui.3do` | 381,360 | 401 | `GroupDescriptor` | Stock UI preview (4 makes, 298 TriStrip, 18 Shape) |
| DAT `wheels.3do` | 78,149 | 210 | `GroupDescriptor` | 84 Shape, 14 Geometry, 14 PlainVertexList, 44 TriStrip, 28 TriFan, 4 wheel_speed StateSwitch, 12 LodSwitch |
| DAT `pacecar.3do` | 264,591 | 583 | `GroupDescriptor` | 154 Shape, 33 Appearance, 94 Texture, 5 StateSwitch (`RandomPaintjob` 5 states 0.0–1.0; wheel_speed_0..3), 17 LodSwitch, 5 Transform |

`make_a_pieces.3do` (437,172 B, 884 objects, 145 Shape) and `make_a_shadow.3do`
(6,126 B, 18 objects, 4 Shape) also parse cleanly; `make_a_shadow.3do` root is a
`LodSwitchDescriptor` and has no textures (shadow mesh).

### 4.1 Descriptor classes that matter for the car models

| Class | Fields after common header (version, name) |
|---|---|
| `StateSwitchDescriptor` | `flag_a, flag_b`, 48-byte bbox (6×f64), `magic`, `lp_string state_name`, `u8 enabled` (magic≥2), `u32 state_count`, `f64 default_state`, sized `f64[state_count+1]` state values, `alloc=state_count*4`, `children[state_count]` |
| `GroupDescriptor` | `flag_a, flag_b`, bbox, `magic`, `u32 n`, `alloc=n*4`, `children[n]` |
| `LodSwitchDescriptor` | `flag_a, flag_b`, bbox, `magic`, `u32 levels`, `f64[3] center`, `u8 enabled` (magic>1), `alloc=levels*8`, `f64[levels] distances`, `alloc=levels*4`, `children[levels]` |
| `TransformDescriptor` | `flag_a, flag_b`, bbox, `magic`, `f64[3] translation`, `f64[3] rotation` (yaw,pitch,roll), `object child` |
| `ShapeDescriptor` | `node_magic`, `magic`, `object appearance`, `object geometry` |
| `AppearanceDescriptor` | `magic`, 6 texture slots (+ seventh if magic≥2), 9×f64 ambient/diffuse/specular, 3×f64 shininess/reflectivity/opacity, `f32 env_index` |
| `TextureDescriptor` | `magic`, `lp_string texture_name`, `u8 flags` (magic≥2) |
| `GeometryDescriptor` | `magic`, `object vertex_list`, `object primitive` |
| `PlainVertexListDescriptor` | `type_code, flag, i32 num_vertices`, 7 sized f64 channels (pos x,y,z, reserved, normal x,y,z), `u32 attr_magic`, 24 sized f64 attribute channels (U=0, V=1; channels 20/21 duplicate U/V) |
| `RegionMorphVertexListDescriptor` | `node_magic, magic, u32 num_vertices`, 8 sized f64 base channels (pos x,y,z, reserved, normal x,y,z, empty), PVL attribute trailer (U/V at 0/1, duplicates at 20/21), `u32 region_count`, regions `{lp_string name, u32 a, u32 b, u32 vertex_count, 8×f64 channels, u32 indices[vertex_count]}` |
| `TriListDescriptor` / `TriStripDescriptor` / `TriFanDescriptor` | `flag_a`, `object next_primitive`, `magic`, `u32 index_count`, `alloc=index_count*4`, `u32 indices[]` |
| `MorphVertexListDescriptor` / `LodMorph` / `StateMorph` | `node_magic, magic, max_vertices, frame_count`, 8 groups (sizes 4,3,4,4,4,4,4,4) of per-frame channels; frame 0 = base geometry (pos 0–2, normal 4–6, U/V 7–8) |

`StateSwitchDescriptor` children are selected by state value: `state_values` has
`n+1` boundaries (`[0,1,2,…,n]` for `carMakeIdx`). The root `cockpitView` switch
has 3 children: `[0]` = `carMakeIdx` exterior car (body/wheels/driver), `[1]` =
interior cockpit group, `[2]` = exterior glass/deck overlay group. For the car
exterior, `cockpitView=0` resolves to the selected `carMakeIdx` state.

`make_a_ui.3do` (loose) has a `carMakeIdx` switch with **10 values but only 5
unique bodies**: states 0–4 → `body_4, body_6, body_7, body_5, body_1`; states 5–9
all → `body_0`. It contains **no `body_2` (King) or `body_3` (Hicks)** geometry.
The menu/UI model therefore cannot be used to preview King or Hicks — use the
loose `make_a.3do` for every make.

### 4.2 Geometry extraction notes

- `RegionMorphVertexList` is the most common body vertex list (47 body shapes in
  loose `make_a.3do`): base positions/normals are in channels 0–2 / 4–6 and base
  UVs in trailer channels 0/1. The region records hold **damage morph deltas**
  (`left_damage`, `right_damage`, `chassis_damage`, `hood_damage`, etc.) which the
  exporter ignores; only the undamaged base shape is exported.
- `TriList` indices are 3-per-triangle; `TriStrip`/`TriFan` are converted to
  triangles (odd strip triangles flipped). `next_primitive` chains are followed
  until null.
- Coordinates: **X = longitudinal** (front wheels at `x ≈ +0.99`, rear at
  `x ≈ -1.42`), **Y = lateral** (left `+0.76`, right `-0.75`), **Z = up**
  (car body ≈ `-0.4 … +1.0`, wheel radius ≈ 0.354 m). Units are metres.
- Shared wheel/driver rig per make: shapes `drive_st`, `wheel_st`, and for each
  of the 4 wheels a `wheel_speed_*` StateSwitch (3 states) under a
  `TransformDescriptor` (`lfwheel`, `rfwheel`, `lrwheel`, `rrwheel`) → default
  state 0 contributes **10 shapes, 1,772 vertices, 1,453 triangles**. The
  external `wheels.3do` exports a single wheel: 568 v / 1,120 f, bbox
  `0.3048 × 0.708 × 0.708 m` (12-inch-wide, 0.708 m diameter).
- Exporter transforms: translation always applied; rotation is Euler
  `Rz(yaw)·Ry(pitch)·Rx(roll)`; all exterior wheel transforms have zero rotation.

---

## 5. The 10 `car_make` Variants (`make_a.3do`, `carMakeIdx`)

`carMakeIdx` state index = `car_make` from CINI. State values are `0..10`, child
handles are `[4, 230, 263, 304, 337, 378, 407, 432, 437, 478]` (loose model).
The first five non-shared body meshes map as:

| make | Body family (shape names) | Body shapes | Body verts | Body tris | Full OBJ verts / tris | Full OBJ bbox L×W×H (m) | Glass shape / primary texture | Eye / windshield mapping | Body textures |
|---:|---|---:|---:|---:|---:|---|---|---|---|
| 0 | `body_4` (stock/generic A, no spoiler) | 9 | 3,852 | 3,473 | 5,624 / 4,926 | 4.573 × 2.423 × 1.410 | `glas_4` 178v/108t → `bottom.mip` | eyes baked into `body_4` main mesh (UV spans `0.003..0.990 × 0.003..0.996`) | card, environ, shiny, bottom, shiny_windows, interior, scrape |
| 1 | `body_6` (stock/generic B, spoiler) | 8 | 4,656 | 5,991 | 6,428 / 7,444 | 4.592 × 2.423 × 1.396 | **none** | no glass shape; windshield/eyes part of `body_6_roof` / `body_6` UV islands | card, environ, shiny, interior |
| 2 | `body_7` (generic character, eyes + exhaust) | 9 | 2,329 | 2,519 | 4,101 / 3,972 | 4.787 × 2.423 × 1.400 | **none** | separate `body_7_eyes` 18v/16t, UV `[0.516..0.994]×[0.018..0.350]` | card, environ, shiny, exhaust, interior |
| 3 | `body_5` (stock/generic C, spoiler) | 8 | 3,229 | 3,021 | 5,001 / 4,474 | 4.962 × 2.423 × 1.381 | **none** | eyes baked into `body_5` main mesh (UV spans `0.167..0.988 × 0.003..0.996`) | card, environ, shiny, interior |
| 4 | `body_1` — **Lightning McQueen** | 10 | 3,700 | 4,892 | 5,472 / 6,345 | 4.323 × 2.423 × 1.365 | `glas_1` 4v/2t → `bottom.mip` | separate `body_1_eye` 38v/36t, UV `[0.520..0.987]×[0.004..0.416]` | card, environ, shiny, bottom, shiny_windows, interior |
| 5 | `body_2` — **Strip Weathers / The King** | 7 | 3,002 | 2,668 | 4,774 / 4,121 | 5.001 × 2.423 × **1.918** | `glas_2` 4v/2t → **`card.mip`** (no bottom/shiny_windows) | eyes baked into `body_2` main mesh (UV spans `0.004..0.989 × 0.003..0.924`) | card, environ, shiny, interior |
| 6 | `body_3` — **Chick Hicks** | 6 | 3,223 | 2,579 | 4,995 / 4,032 | 4.742 × 2.423 × 1.356 | `glas_3` 4v/2t → `bottom.mip` | eyes baked into `body_3` main mesh (UV spans `0.040..0.996 × 0.007..0.991`) | card, environ, shiny, bottom, shiny_windows, interior |
| 7 | `body_5` + `body_5_spoilertall` (stock C, tall wing) | 8 | 3,229 | 3,021 | 5,001 / 4,474 | 4.962 × 2.423 × 1.405 | **none** | same as make 3 (`body_5` main mesh) | card, environ, shiny, interior |
| 8 | `body_8` (stock/generic D) | 10 | 3,908 | 3,509 | 5,680 / 4,962 | 4.375 × 2.423 × 1.407 | `glas_8` 178v/108t → `bottom.mip` | eyes baked into `body_8` main mesh (UV spans `0.003..0.990 × 0.003..0.996`) | card, environ, shiny, bottom, shiny_windows, interior, scrape |
| 9 | `body_0` (VIN / stock/generic E) | 10 | 3,908 | 3,509 | 5,680 / 4,962 | 4.612 × 2.423 × 1.379 | `glas_0` 178v/108t → `bottom.mip` | eyes baked into `body_0` main mesh | card, environ, shiny, bottom, shiny_windows, interior, scrape |

Notes:

- “Body verts/tris” counts only the make-specific body shapes (`body_*`, `chas_*`,
  `glas_*`, `frontScrape_*`), excluding the shared wheels/driver rig. “Full OBJ”
  counts the complete `cockpitView=0 → carMakeIdx=<make>` export (body + driver +
  4 wheels using default wheel state 0 and no interior).
- Bounding boxes are from the exported OBJ (with wheels), so width is constant
  (2.4229 m including wheel offsets); body-only sizes are in
  `work/nr2003_test/make_variants.json`. King (`make 5`) is visibly the longest and
  tallest (5.00 m long, 1.92 m high with the big rear wing).
- Every make uses `card.mip` (per-car CTEX) for its painted body panels plus
  `environ.mip` + `shiny.mip` slots; `bottom.mip`/`shiny_windows.mip` are only used
  by the `glas_*` shapes when present. `exhaust.mip` only appears on make 2;
  `scrape.mip` only on makes 0, 8, 9.
- **Full body shape lists** (loose model):
  - make 0: `body_4_roof`, `body_4`, `body_4_fenders`, `body_4_underbody`, `body_4_hood`, `body_4_bumper`, `frontScrape_4`, `glas_4`, `chas_4`
  - make 1: `body_6_roof`, `body_6`, `body_6_spoiler`, `body_6_fenders`, `body_6_underbody`, `body_6_hood`, `body_6_bumper`, `chas_6`
  - make 2: `body_7_eyes`, `body_7_exhaust`, `body_7`, `body_7_spoiler`, `body_7_fenders`, `body_7_underbody`, `body_7_hood`, `body_7_bumper`, `chas_7`
  - make 3: `body_5_roof`, `body_5`, `body_5_spoiler`, `body_5_fenders`, `body_5_underbody`, `body_5_hood`, `body_5_bumper`, `chas_5`
  - make 4: `body_1`, `body_1_rails`, `body_1_eye`, `body_1_bumper`, `body_1_fender`, `body_1_hood`, `body_1_underbody`, `body_1_braces`, `glas_1`, `chas_1`
  - make 5: `body_2`, `body_2_spoiler`, `body_2_rearClip`, `body_2_frontClip`, `body_2_underbody`, `glas_2`, `chas_2`
  - make 6: `body_3`, `body_3_grille`, `body_3_frontClip`, `body_3_underbody`, `glas_3`, `chas_3`
  - make 7: `body_5_roof`, `body_5`, `body_5_spoilertall`, `body_5_fenders`, `body_5_underbody`, `body_5_hood`, `body_5_bumper`, `chas_5`
  - make 8: `body_8_roof`, `body_8`, `body_8_spoiler`, `body_8_fenders`, `body_8_underbody`, `body_8_hood`, `body_8_bumper`, `frontScrape_8`, `glas_8`, `chas_8`
  - make 9: `body_0_roof`, `body_0`, `body_0_spoiler`, `body_0_fenders`, `body_0_underbody`, `body_0_hood`, `body_0_bumper`, `frontScrape_0`, `glas_0`, `chas_0`

### 5.1 Which famous Cars characters use each make

The roster maps each driver to `car_make`; active examples (full roster in §6):

| make | Interpretation | Famous / notable characters (active unless noted) |
|---:|---|---|
| 0 | Generic stock A (`body_4`) | Shane Shortclutch #11 (Combustr), Kevin Shiftright #121 (Clutch-Aid), Spencer Sparetire #22 (TripleDent), Aiken Axler #28 (Nitroade), Lee Revkins #63 (Transberry Juice), Darren Leadfoot #82 (Shiny Wax), Mac iCar #84 (Apple), Todd Marcus #123 (No Stall); **Dale Earnhardt Jr.** #8 cameo; inactive: Kyle Busch #5, Ricky Bobby #26, Fred Jones #83/#86, Kasey Aikens, Brian Hollister, etc. |
| 1 | Generic stock B (`body_6`) | Carson Brakeston #21 (Blink-R), Dirkson D’Agostino #34 (Trunk Fresh), Johnny Blamer #54 (Faux Wheel Drive), Brush Curber #56 (Fiber Fuel), Billy Oilchanger #58 (Octane-Gain), Winford B. Rutherford #64 (RPM), Slider Petrolski #74 (Sidewall Shine), Davey Apex #084 (Revolting), Spyder Dangerford #98 (Yum) |
| 2 | Generic character, eyes + exhaust (`body_7`) | Greg Candyman #101 (Tach-O-Mint), Buck Schooner #25 (Sludgee), Eugene Carbureski #36 (Tank Coat), Claude Scruggs #52 (Leak Less), James Cleanair #61 (Vitoline), Floyd Mulvihill #70 (Gasprin), Misti Motorkrass #73 (Rev-N-Go), Crusty Rotor #76 (Vinyl Toupee), Murray Clutchburn #92 (Sputter Stop), Ernie Gearson #93 (Spare Mint) |
| 3 | Generic stock C (`body_5`) | Tobias Wheelson #00 (intersection), Ralph Carlow #117 (Lil Torquey Pistons), Haul Inngas #79 (Retread), Ponchy Wipeout #90 (Bumper Save), Sage Vanderspin #80 (Gask-its) |
| 4 | **Lightning McQueen** (`body_1`) | Lightning McQueen #95 (Rust-eze, `mcq.cup.car`); inactive Dinoco McQueen #95 (`dinocomcq.cup.car`) |
| 5 | **Strip Weathers “The King”** (`body_2`) | Strip Weathers #43 (Dinoco, `king.cup.car`) — only make-5 car |
| 6 | **Chick Hicks** (`body_3`) | Chick Hicks #861 (Hostile Takeover Bank, `Hicks.cup.car`) — only make-6 car |
| 7 | Generic stock C + tall spoiler (`body_5_spoilertall`) | Rusty Cornfuel #4 (Tow Cap Hitch Protectors); inactive: old Cornfuel #4, Kyle Clarkson #54 |
| 8 | Generic stock D (`body_8`) | Ryan Shields #39 (View-Zeen), Sam Handbrake #45 (Texas Tea), Manny Flywheel #68 (N20 Cola), Ruby “Easy” Oaks #51 (Easy Idle), Kevin Racingtire #35 (Shifty Drug) |
| 9 | VIN / stock E (`body_0`) | **Vehicle ID Number** #999 (Cars) — inactive in `Cars.lst`, so **make 9 is unused by the active roster** |

`make 0` is the “stock” generic body (the mod’s `car_make=0` bucket, 24 cars total);
makes 4/5/6 are the three movie leads (McQueen / King / Hicks). Makes 1/2/3/7/8/9 are
additional manufacturer slots enabled by the More Manufacturers patcher.

---

## 6. `Cars.lst` Roster Breakdown

`PCRS2006/cars/Cars.lst` has **84 entries = 43 active (`+`) + 41 inactive (`-`)**,
matching all 84 `.cup.car` files with no missing files. Per-make totals:

| make | Active | Inactive | Total |
|---:|---:|---:|---:|
| 0 | 10 | 14 | 24 |
| 1 | 9 | 11 | 20 |
| 2 | 10 | 2 | 12 |
| 3 | 5 | 6 | 11 |
| 4 | 1 | 1 | 2 |
| 5 | 1 | 0 | 1 |
| 6 | 1 | 0 | 1 |
| 7 | 1 | 2 | 3 |
| 8 | 5 | 4 | 9 |
| 9 | **0** | 1 | 1 |
| **Total** | **43** | **41** | **84** |

Other `.lst` files for reference: `testing.lst` 84 entries (61 active),
`FMSMissingRacer.lst` 75 (7 active), `'23 FMS Racers.lst` 84 (7 active),
`champ 3.lst` 214 (3 active: `king.cup.car`, `mcq.cup.car`, `Hicks.cup.car`),
`talladega.lst` 47 (2 active). `Cars.lst` is the season roster.

### 6.1 Active roster (`+`, 43 cars)

Sorted by make then last name (the `.lst` order is in `car_manifest.json`):

| Make | # | Driver | Sponsor | File |
|---:|---:|---|---|---|
| 0 | 33 | Chuck Armstrong | Mood Springs | `Armstrong.cup.car` |
| 0 | 28 | Aiken Axler | Nitroade | `28Axler.cup.car` |
| 0 | 8 | Dale Earnhardt Jr. | Dale Earnhardt Inc. | `EarnhardtJr.cup.car` |
| 0 | 84 | Mac iCar | Apple | `iCar.cup.car` |
| 0 | 82 | Darren Leadfoot | Shiny Wax | `82Leadfoot.cup.car` |
| 0 | 123 | Todd Marcus | No Stall | `marcus.cup.car` |
| 0 | 63 | Lee Revkins | Transberry Juice | `63Revkins.cup.car` |
| 0 | 121 | Kevin Shiftright | Clutch-Aid | `121Shiftright.cup.car` |
| 0 | 11 | Shane Shortclutch | Combustr | `11Shortclutch.cup.car` |
| 0 | 22 | Spencer Sparetire | TripleDent | `22Sparetire2023.cup.car` |
| 1 | 084 | Davey Apex | Revolting | `84Apex.cup.car` |
| 1 | 54 | Johnny Blamer | Faux Wheel Drive | `54Blamer.cup.car` |
| 1 | 21 | Carson Brakeston | Blink-R | `21Brakeston2023.cup.car` |
| 1 | 56 | Brush Curber | Fiber Fuel | `56Curber.cup.car` |
| 1 | 34 | Dirkson D'Agostino | Trunk Fresh | `34D'agostino.cup.car` |
| 1 | 98 | Spyder Dangerford | Yum | `98Dangerford - .cup.car` |
| 1 | 58 | Billy Oilchanger | Octane-Gain | `58Oilchanger.cup.car` |
| 1 | 74 | Slider Petrolski | Sidewall Shine | `74Petrolski.cup.car` |
| 1 | 64 | Winford B. Rutherford | RPM | `64Rutherford.cup.car` |
| 2 | 101 | Greg Candyman | Tach-O-Mint | `101Candyman.cup.car` |
| 2 | 36 | Eugene Carbureski | Tank Coat | `36Carbureski.cup.car` |
| 2 | 61 | James Cleanair | Vitoline | `61JCleanair.cup.car` |
| 2 | 92 | Murray Clutchburn | Sputter Stop | `92MClutchburn.cup.car` |
| 2 | 93 | Ernie Gearson | Spare Mint | `93EGearson.cup.car` |
| 2 | 73 | Misti Motorkrass | Rev-N-Go | `73Motorkrass.cup.car` |
| 2 | 70 | Floyd Mulvihill | Gasprin | `70Mullvihill.cup.car` |
| 2 | 76 | Crusty Rotor | Vinyl Toupee | `76CRotor.cup.car` |
| 2 | 25 | Buck Schooner | Sludgee | `25Schooner 2023.cup.car` |
| 2 | 52 | Claude Scruggs | Leak Less | `52Scruggsd.cup.car` |
| 3 | 117 | Ralph Carlow | Lil Torquey Pistons | `117Carlow#2.cup.car` |
| 3 | 79 | Haul Inngas | Retread | `79Inngas.cup.car` |
| 3 | 80 | Sage Vanderspin | Gask-its | `vanderspin.cup.car` |
| 3 | 00 | Tobias Wheelson | intersection | `00Wheelson.cup.car` |
| 3 | 90 | Ponchy Wipeout | Bumper Save | `90Wipeout#1.cup.car` |
| 4 | 95 | Lightning McQueen | Rust-eze | `mcq.cup.car` |
| 5 | 43 | Strip Weathers | Dinoco | `king.cup.car` |
| 6 | 861 | Chick Hicks | Hostile Takeover Bank | `Hicks.cup.car` |
| 7 | 4 | Rusty Cornfuel | Tow Cap Hitch Protectors | `4Cornfuel#2.cup.car` |
| 8 | 68 | Manny Flywheel | N20 Cola | `flywheel.cup.car` |
| 8 | 45 | Sam Handbrake | Texas Tea | `45Handbrake - 2023 fms.cup.car` |
| 8 | 51 | Ruby ''Easy'' Oaks | Easy Idle | `oaks.cup.car` |
| 8 | 35 | Kevin Racingtire | Shifty Drug | `Racingtire.cup.car` |
| 8 | 39 | Ryan Shields | View-Zeen | `39Shields.cup.car` |

### 6.2 Inactive roster (`-`, 41 cars; present in zip but disabled in `Cars.lst`)

| Make | # | Driver | Sponsor | File |
|---:|---:|---|---|---|
| 0 | 51 | Kasey Aikens | Vitoline | `aikens.cup.car` |
| 0 | 33 | Connor Banks | Mood Springs | `Banks.cup.car` |
| 0 | 26 | Ricky Bobby | Wonder Fuel | `bobby.cup.car` |
| 0 | 5 | Kyle Busch | CarQuest | `5KyBusch.cup.car` |
| 0 | 101 | Lenny Guenther | Tach-O-Mint | `guenther.cup.car` |
| 0 | 282 | Brian Hollister | Leak Less | `hollister.cup.car` |
| 0 | 52 | Quint Joltsen | Nitroade | `joltsen.cup.car` |
| 0 | 83 | Fred Jones | Papyrus Racing Games | `83Jones.cup.car` |
| 0 | 86 | Fred Jones | Papyrus Racing Games | `a.cup.car` |
| 0 | 123 | Zane Masterson | No Stall | `masterson.cup.car` |
| 0 | 63 | Dan Medford | Transberry Juice | `medford.cup.car` |
| 0 | 998 | Lux Motor Co. | *(empty)* | `Lux Motor Co..cup.car` |
| 0 | 9 | Stanley Shortclutch | Frosty Anti-Freeze | `9Shortclutch.cup.car` |
| 0 | 121 | James Suregrip | Clutch-Aid | `guy dude guy.cup.car` |
| 1 | 084 | Slider Bashman | Re-Volting | `bashman.cup.car` |
| 1 | 21 | Carson Brakeston | JLP Supercharged Animation | `21Brakeston.cup.car` |
| 1 | 34 | Charlie Buck | Trunk Fresh | `buck.cup.car` |
| 1 | 191 | Mark Cortland | Faux Wheel Drive | `cortland.cup.car` |
| 1 | 98 | Spyder Dangerford | Yum | `98Bearings.cup.car` |
| 1 | 98 | Spyder Dangerford | Yum | `98Dangerfordfms.cup.car` |
| 1 | 58 | Ricky Henderson | Octane Gain | `henderson.cup.car` |
| 1 | 56 | Jamie McCoy | Fiber Fuel | `mccoy.cup.car` |
| 1 | 64 | Riley Rutherford | RPM | `riley.cup.car` |
| 1 | 5 | Phil Schrader | Syner-G | `5Schrader.cup.car` |
| 1 | 74 | Andrew Zeb | Sidewall Shine | `zeb.cup.car` |
| 2 | 25 | Buck Schooner | Lightyear | `25Schooner - fms.cup.car` |
| 2 | 25 | Buck Schooner | Sludgee | `25Schooner.cup.car` |
| 3 | 117 | Ralph Carlow | Lil Torquey Pistons | `117Carlow.cup.car` |
| 3 | 00 | Clark Clankenstein | intersection | `00Clankenstein.cup.car` |
| 3 | 44 | Clark Clankenstein | Sludgee | `44Clankenstein.cup.car` |
| 3 | 117 | Ryan Lee Jr. | Lil Torquey Pistons | `lee jr.cup.car` |
| 3 | 79 | Zack Turner | Retread | `turner.cup.car` |
| 3 | 90 | Ponchy Wipeout | Bumper Save | `90Wipeout#2.cup.car` |
| 4 | 95 | Lightning McQueen | Dinoco | `dinocomcq.cup.car` |
| 7 | 54 | Kyle Clarkson | Tow Cap | `clarkson.cup.car` |
| 7 | 4 | Rusty Cornfuel | Tow Cap Hitch Protectors | `4Cornfuel.cup.car` |
| 8 | 45 | Sam Handbrake | Texas Tea | `45Handbrake - fms.cup.car` |
| 8 | 45 | Sam Handbrake | Texas Tea | `45Handbrake.cup.car` |
| 8 | 47 | Cal Naughton Jr. | Old Spice | `47NaughtonJr.cup.car` |
| 8 | 22 | Spencer Sparetire | Spark Spark Plugs | `22Sparetire.cup.car` |
| 9 | 999 | Vehicle ID Number | Cars | `VIN.cup.car` |

Roster quirks: the active roster prefers “2023”/FMS repaints for some drivers
(`21Brakeston2023`, `22Sparetire2023`, `25Schooner 2023`, `45Handbrake - 2023 fms`,
`84Apex`, `Hicks`, `mcq`, `king`, etc.); `98Dangerford - .cup.car` has spaces and
` - ` in the filename; `34D'agostino.cup.car` has an apostrophe; `117Carlow#2.cup.car`
and `90Wipeout#1.cup.car` have `#`. Match filenames exactly (case-insensitively where
needed) and keep a path-safe copy for the NASCAR 09 side.

---

## 7. OBJ Export Verification

`threedo_reader.export_obj` flattens the resolved scene to Wavefront OBJ + MTL,
emitting only vertices referenced by triangles, per-shape `o`/`usemtl`, `v/vt/vn/f`
triples, V flipped (`1 - v`) for OBJ convention, material names derived from primary
texture names, and `map_Kd <original.mip>` lines (the pipeline resolves `card.mip` →
the car’s CTEX PNG). Default LOD = 0, default state 0 for all switches other than
`carMakeIdx`.

Verified exports (all pass vertex/UV/normal/face/index/bbox/material checks):

| Export | Shapes | Vertices | UVs | Normals | Triangles | Bbox L×W×H (m) | Materials |
|---|---:|---:|---:|---:|---:|---|---|
| `make0.obj` (loose, make 0) | 19 | 5,624 | 5,624 | 5,624 | 4,926 | 4.573 × 2.423 × 1.410 | bottom, card, interior, scrape, slowgdyr_wc |
| `make4.obj` (McQueen) | 20 | 5,472 | 5,472 | 5,472 | 6,345 | 4.323 × 2.423 × 1.365 | bottom, card, interior, slowgdyr_wc |
| `make5.obj` (King) | 17 | 4,774 | 4,774 | 4,774 | 4,121 | 5.001 × 2.423 × 1.918 | card, interior, slowgdyr_wc |
| `make6.obj` (Hicks) | 16 | 4,995 | 4,995 | 4,995 | 4,032 | 4.742 × 2.423 × 1.356 | bottom, card, interior, slowgdyr_wc |
| `pacecar.obj` (DAT pacecar) | 6 | 930 | 930 | 930 | 1,580 | 4.960 × 2.230 × 1.430 | bottom, pacecar, slow_pace |
| DAT `make_a` make 0–3 | 22 | 1,729–1,769 | =v | =v | 2,525–2,552 | ~5.22–5.25 × 2.328 × 1.374 | backfire, bottom, card, interior, slowgdyr_wc |
| `wheels.obj` (single wheel) | — | 568 | 568 | 568 | 1,120 | 0.305 × 0.708 × 0.708 | slowgdyr_wc |

Pace car note: `pacecar.3do` has only 6 shapes in the resolved base state because
`RandomPaintjob` selects one of 5 paint jobs (`pacecar.mip` … `pacecar5.mip`);
wheels are separate (`wheels_pace.3do`), and the DAT `make_a.3do` stock model
exports a much lighter single-make mesh (≈1.7k verts / 2.55k tris before interior).

---

## 8. Quirks & Pitfalls for the NASCAR 09 Conversion

1. **Use the loose `make_a.3do`, not the DAT copy.** The zip’s loose 4.2 MB
   `make_a.3do` has 10 Cars-style makes; the DAT’s 11.1 MB `make_a.3do` is the stock
   NR2003 4-make model (plus driver, roof flaps, damage parts). The same applies to
   `make_a_ui.3do` (loose 2.99 MB 10-state UI vs DAT 381 KB 4-state UI).
2. **More Manufacturers patcher:** `car_make` 0–9 only works in NR2003 with the
   supplied `NR2003 More Manufacturers Patcher.exe` (readme: select `nr2003.exe`,
   create `nr2003_20manu.exe`). The unpatched game only knows makes 0–3; NASCAR 09
   side must map all 10 make slots explicitly.
3. **Loose override precedence & trailing data:** loose tire/shiny MIPs replace DAT
   ones (1024×512 / 2048×1024 DXT1 vs 256×128 / 512×512 in DAT). Loose
   `fastgdyr_wc.mip` has 1,048,560 bytes of appended garbage after its 11 BMAP
   levels — stop parsing after the declared BMAP chain. Loose-only `exhaust.mip` and
   `scrape.mip` are referenced by 3DOs but absent from the DAT.
4. **Car texture atlas is a single 4096×2048 sheet per car.** Body panels occupy the
   left half; windshield + character eyes upper-right; wheel/rim lower-right. Eyes
   are painted into the atlas, not a separate texture. Makes 2 and 4 map eyes via
   dedicated shapes (`body_7_eyes`, `body_1_eye`); all other makes include the eye
   island inside the main body/roof shape. If NASCAR 09 livery conversion crops or
   repacks the atlas, either keep the whole 4096×2048 sheet and original UVs, or
   preserve per-make UV rectangles.
5. **Per-make glass differences:** make 1, 2, 3, 7 have **no** `glas_*` shape
   (windshield is in the main body texture/mesh); makes 0, 4, 6, 8, 9 have a
   `glas_*` shape using `bottom.mip` + `shiny_windows.mip`; **make 5 (King)** has a
   4-vertex `glas_2` whose slots are `card.mip` + `environ.mip` + `shiny.mip` (no
   bottom/shiny_windows). `glas_*` shapes are tiny (2 triangles / 4 verts, or 178
   verts / 108 tris for the curved 0/8/9 glass) and are overlays on the paint atlas.
6. **`make_a_ui.3do` cannot represent makes 5–9 correctly.** Its `carMakeIdx` has
   10 values but states 5–9 all point at `body_0` (generic stock), and states 0–4
   are `body_4, body_6, body_7, body_5, body_1`. King and Hicks have no UI body at
   all; use the full `make_a.3do` if showroom previews are needed. The UI model also
   lacks `frontScrape_*` shapes.
7. **`car_number` leading space** in CINI (`car_number= 95`) and empty
   `birth_date`/`home_town`. Some `sponsor`/`team_name` values are mod author
   credits (`Scheme by …`), not team names; the real sponsor is usually in
   `sponsor` for non-repaint cars. Filenames contain spaces, apostrophes and `#` and
   inconsistent case (e.g. `Hicks.cup.car`, `mcq.cup.car`, `king.cup.car`,
   `98Dangerford - .cup.car`, `34D'agostino.cup.car`).
8. **Duplicate assets for deduplication:** all 84 `CREW` chunks are byte-identical
   (512×512 DXT1); `83Jones.cup.car` and `a.cup.car` share identical CTEX; many
   shared car MIPs (`bottom`, `interior`, `environ`, `shiny_windows`, tires) come
   from the DAT/loose root. A conversion pipeline should extract shared textures
   once and use per-car CTEX as the only per-car paint map.
9. **Geometry pipeline differences:** loose `make_a.3do` uses only `TriList`
   primitives (116), while DAT `make_a.3do` uses mostly `TriStrip` (6,479) plus
   `TriList`/`TriFan`; the reader converts all three. Loose body meshes use
   `RegionMorphVertexList` (47) with damage regions (`left_damage`, `right_damage`,
   `chassis_damage`, `hood_damage`) — only undamaged base vertices are exported;
   implement morph targets separately if damage visuals are wanted on NASCAR 09.
10. **Vertex attribute layout:** PVL/RegionMorph UVs are f64 channels 0/1 (duplicated
    at 20/21); normals are channels 4–6; position 0–2; channel 3 is reserved (empty).
    All channels are sized (`u32 byte_size`, 0 if absent) and f64 — no floats.
11. **Axes & units:** metres; X longitudinal (front +), Y lateral, Z up. Exported OBJ
    is left-handed-to-right-handed as-is (no axis swap); NASCAR 09 conversion should
    decide handedness/scale explicitly (car length ≈ 4.3–5.0 m, wheel diameter
    0.708 m). UV V is top-down in NR2003; `export_obj` flips V for standard OBJ.
12. **Wheel LOD/state model:** each wheel sits under `TransformDescriptor` →
    `wheel_speed_*` StateSwitch (3 states) → wheel LOD shells; default state 0 plus
    `LodSwitch` child 0 exports a complete but light wheel. The shared wheel/driver
    rig adds 1,772 v / 1,453 t to every make. External `wheels.3do` gives the wheel
    alone; `swheels.3do`/`wheels_pace.3do` are alternate wheel sets (same shapes).
13. **Pace car** has 5 `RandomPaintjob` states (`pacecar.mip`…`pacecar5.mip`),
    separate wheels (`wheels_pace.3do`), and `pacecar_shadow.3do`/`pacecar_lights.3do`
    in the DAT. Its exported body (paintjob 0) is 6 shapes / 930 v / 1,580 t.
14. **MIP quirks:** BMAP/BMHD/DATA tags are stored reversed (`PAMB`, `DHMB`,
    `ATAD`); two `0x20` pad bytes may precede DATA; levels are stored smallest →
    largest, so the base texture is the LAST level; `mip_count` in the header
    matches the number of BMAPs for car textures (13 / 10). Compression inside
    textures is PKWARE DCL, not zlib/LZSS — use `dcl.py`; a wrong zlib assumption
    will fail on every large paint scheme level.
15. **Chunk padding in `.cup.car`:** 59 of 84 cars have 1–3 `0x20` pad bytes
    between chunks (usually after `CINI` before `CTEX`, e.g. `dinocomcq.cup.car`);
    a strict aligned chunk parser desyncs. Always skip leading `0x20` pad bytes
    before reading the next reversed FourCC, and verify chunk ends land at EOF.
16. **`Cars.lst` vs other lists:** 43 active cars in `Cars.lst`; `testing.lst` has
    61 active, `champ 3.lst` has 3 (+mcq, +king, +Hicks). Do not accidentally use
    `testing.lst` (contains all inactive/old duplicates) for the season roster.

---

## 9. Tooling Reference (`tools/nr2003/`)

| Module | Purpose | CLI |
|---|---|---|
| `dcl.py` | PKWARE DCL “implode” decompressor (pure Python, port of Mark Adler `blast.c`) | — |
| `mip_reader.py` | NR2003 MIP container parser + DXT1/DXT3/DXT5 decode via Pillow DDS + legacy formats; reports `trailing_bytes` | `python mip_reader.py file.mip [out.png]` |
| `dat_reader.py` | DAT archive reader (`DatArchive`, `read`, `extract_all`, `manifest`), verifies DCL sizes, safe paths | `python dat_reader.py list\|info\|extract\|extract-one ...` |
| `car_reader.py` | `.cup.car` FRAC parser, INI metadata, AI params, CTEX/CREW decode, PNG export, manifest builder with `Cars.lst` roster | `python car_reader.py manifest\|textures\|info ...` |
| `threedo_reader.py` | Complete 3DO typed-object parser + state/LOD resolver + OBJ/MTL exporter, per-state summaries | `python threedo_reader.py info\|export <file> <out.obj> [--make N]` |
| `verify_pcrs2006.py` | End-to-end verification against `PCRS2006.zip` (37 checks) | `python tools/nr2003/verify_pcrs2006.py <zip> [out_dir]` |

### Verification run

Command:

```powershell
python tools/nr2003/verify_pcrs2006.py "C:\Users\msbas\Desktop\Piston Cup 2006 + patcher by racerspeed22\PCRS2006.zip" work/nr2003_test
```

Result: **37/37 checks passed** (~96 s; full decode of 84 CTEX + 84 CREW textures,
all 14 DAT DCL entries, all 3DO streams, 10 OBJ exports). Outputs (git-ignored under
`work/nr2003_test/`):

- `dat_manifest.json`, `loose_mips.json`, `car_manifest.json`, `roster_breakdown.json`
- `all_texture_stats.json`, `focus_texture_stats.json`
- `textures/{mcq,king,Hicks,11Shortclutch,36Carbureski,Racingtire}_{ctex,crew}.png`
- `3do_summary.json`, `make_variants.json`, `obj_exports.json`, `summary.json`
- `dat/{make_a,make_a_ui,make_a_pieces,make_a_shadow,pacecar,wheels,...}.3do`
- `obj/{make0,make4,make5,make6,pacecar,make_a_dat_make0..3,wheels}.obj/.mtl`

---

## 10. Traceability: Verified Format Facts

| Fact | Verification |
|---|---|
| Dat TOC at `0x0a`, 99 entries, ends at `0xb8c`, 14 entries with `flags=0x0205` | `dat_manifest.json`, `verify_pcrs2006.py` |
| All 14 DCL payloads decompress to declared uncompressed size (PKWARE DCL, not zlib/LZSS) | `verify_pcrs2006.py` checks |
| `make_a.3do`: loose 4,209,861 B / 10 makes vs DAT 11,142,762 B / 4 makes | parser + sizes |
| 84 `.cup.car`, FRAC chunks with `0x20` padding, `CTYP=0x80000001` | `car_manifest.json` |
| 84/84 CTEX = 4096×2048 DXT1 13 mips; 84/84 CREW = 512×512 DXT1 10 mips, CREW identical | `car_manifest.json`, `all_texture_stats.json` |
| McQueen/King/Hicks textures decode non-blank (42,711 / 21,579 / 77,733 unique colours) | `focus_texture_stats.json`, PNGs |
| Loose `fastgdyr_wc.mip` 1024×512 + 1,048,560 trailing bytes; `shiny.mip` 2048×1024 | `loose_mips.json` |
| 10 car makes: body family names, verts/tris, bboxes, glass/eyes mapping | `make_variants.json`, §5 |
| `Cars.lst` 84 entries: 43 active, 41 inactive; active per make 10/9/10/5/1/1/1/1/5/0 | `roster_breakdown.json`, §6 |
| OBJ exports make 0/4/5/6 + pacecar (+ DAT makes 0–3, wheels) valid | `obj_exports.json`, `validate_obj_file` |
| Exact 3DO parse (no leftover bytes) for loose make_a/make_a_ui + DAT make_a/make_a_ui/wheels/pacecar/shadow/pieces | `3do_summary.json`, `verify_pcrs2006.py` |
