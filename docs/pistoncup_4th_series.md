# Piston Cup 2006 as a 4th NASCAR 09 Series (`PISTONCUP.SRS`)

Builder: [`tools/convert/build_pistoncup_series.py`](../tools/convert/build_pistoncup_series.py)  
Verified against: `D:\Games\NASCAR09-NOBK-Online\Game_Extracted_Vanilla` +
`C:\Users\msbas\Desktop\Piston Cup 2006 + patcher by racerspeed22\PCRS2006.zip`  
(Read-only inputs; all test output lives under the git-ignored `work/pistoncup_series_test/`.)

This adds a brand-new **4th series** (`PISTONCUP.SRS`, `Series Index = 3`) without
touching Sprint, Nationwide or Craftsman.  The default `--preset trio` ships three
iconic Piston Cup cars, each with its **own custom 3D `.rsf` body**:

| Slot | Vehicle key | 3D body RSF (`qkl_fe2ig.ast`) | NR2003 make | Driver / Number | Palette | MapNumberGraphic |
|---|---|---|---|---:|---|---|
| 1 | `PISTONCUP\MCQUEEN\95\95.VEH` | `pistoncup\mcqueen\mcqueen_exterior.rsf` | 4 (McQueen `body_1`) | `Lightning, McQueen` / `95` | red `(213,45,35)` / gold `(255,210,40)` | `95_COT_mapnumber` |
| 2 | `PISTONCUP\KING\43\43.VEH` | `pistoncup\king\king_exterior.rsf` | 5 (King `body_2`) | `Strip, Weathers` / `43` | Dinoco blue `(48,140,184)` / gold | `43_PC_mapnumber` |
| 3 | `PISTONCUP\HICKS\86\86.VEH` | `pistoncup\hicks\hicks_exterior.rsf` | 6 (Hicks `body_3`) | `Chick, Hicks` / `86` | HTB green `(80,145,43)` / gold | `86_PC_mapnumber` |

`--preset full` scales the same pipeline to all **43 active `Cars.lst` racers**
(one 3D body RSF per unique make slot used by the roster; 9 bodies for the
active roster because make 9 / VIN is inactive).

---

## 1. Vanilla Sprint Dependency Audit

Everything below was read from the vanilla archives before writing the builder.

### 1.1 `qkl_boot.ast` (4,286 entries; `off_w=3`, `align=16`, max offset `0xFFFFFF0` = 268,435,440 B)

* Root SRS entries: `SPRINT.SRS` (Series Index 2, isDefault 1, Camera 4,
  Display `Sprint Cup`, Filter `AND: Sprint`, Default Vehicle
  `Sprint\Chevy\24\24.veh`, Career `Career_Sprint.gdb`, Season
  `SeasonMode_Sprint.gdb`, Asset `Sprint`, CarType `COT`,
  Reputation 1.00, `MaximumNumberOfVehicles = 43`, plus SpeedComp /
  Difficulty / AIParameters / DefaultScoring / `SeasonScoringInfo` blocks),
  `NATIONWIDE.SRS` (index 1), `CRAFTSMAN.SRS` (index 0).
* Nested archives: `vehicles.ast` (311 entries), `swappables.ast` (444),
  `shaders.ast`, `sfx_*.ast`, `garage.AST`.
* Only 1 GDB here (`CREATEACAR.GDB`); Career/Season GDBs live in `qkl_misc.ast`.
* "Showroom/preload" block copied for the three series: `SPRINT\PIT_CREW\TEXTURES\PITCREWFACE{1,2}_COL.XPR`,
  `sprint\damage\blendmap.txt`, the three `chevy_exterior.rsf` copies and
  `sprint\chevy\24\24_driverphoto.dds`, `24_numberbig.xpr`,
  `24-01\paint_col.xpr`, `24-01\teamobjects.xpr`.  The builder mirrors this
  block under `PISTONCUP\...` for every added car.
* Note: `qkl_boot` and `qkl_fe2ig` TOCs are **not** hash-sorted (the repacker
  preserves their original order and appends additions); `vehicles.ast`,
  `swappables.ast`, the paint sub-ASTs and `paint.ast` **are** hash-sorted and
  stay sorted with recomputed FNV-1a-64 hashes.

### 1.2 `vehicles.ast` (nested in `qkl_boot.ast`, 311 entries; `off_w=2` => 524,280 B limit)

* `SPRINT\...` cars: `SPRINT\<MFR>\<CAR>\<CAR>.VEH` + `<CAR>-01\01.ALT`
  (157 `.ALT` = 130 stored `flag=0x10 type=0` + 27 compressed; 154 `.VEH`
  `flag=0x11 type=1`).  `qkl_boot` has `SPRINT\PACECAR\PACECAR.VEH`
  (`HDVehicle=Sprint.hdv`, `Number=00`, `Classes="NASCAR"`).
* `.VEH` conventions confirmed: `Driver="First, Last"`,
  `HDVehicle=<Series>.hdv` resolved relative to the series folder,
  `HeadPhysics=headphysics.ini` relative to the series folder,
  `PitBoxGraphics=pit_box_lg.rsf` (global common asset).
* Paint scheme folder is the **raw `Number=` string + `-01`** (verified on
  vanilla `CHEVY\008` Number=008 -> `008-01`, `FORD\21B` Number=21 -> `21-01`,
  `CHEVY\01` -> `01-01`, `CHEVY\1` -> `1-01`).  `NUMBERSMALL`/`NUMBERBIG`/
  `DRIVERPHOTO` use the vehicle folder token (`21B_NUMBERSMALL.XPR`).
* For the new series each car uses the same token for vehicle folder and
  `Number=` (`95`, `43`, `86`) so scheme folder is `95-01` / `43-01` / `86-01`.

### 1.3 `swappables.ast` (nested in `qkl_boot.ast`, 444 entries)

* Per-car assets: `SPRINT\<MFR>\<CAR>\<CAR>_DRIVERPHOTO.DDS` (256x256 DXT5
  DDS, 65,664 B) and `<CAR>_NUMBERBIG.XPR` (256x256 DXT3, 65,632 B).
* Series art (actual vanilla names/formats):
  * `SPRINT\SPRINT_LOGO.XPR` — 256x256 DXT3 single-mip XPR, 65,632 B
  * `SPRINT\SPRINT_LOGO3D.XPR` — 256x256 DXT3 single-mip XPR, 65,632 B
  * `NATIONWIDE\NATIONWIDE_LOGO{,3D}.XPR`, `CRAFTSMAN\CRAFTSMAN_LOGO{,3D}.XPR`
* **No `*_Background` entry exists for any vanilla series** (only `VTV_Background*`
  in `qkl_misc`); the builder still produces a proactive `PistonCup_Background`
  (1024x1024 DXT1, 11 mips, 720,992 B) because the UI/asset-name path may look
  for it in a future hook, and it is harmless otherwise.
* Manufacturer logos (`<MFR>_LOGOBIG.XPR` / `_LOGOSMALL.DDS`) stay in the 4-entry
  manufacturer registry and are untouched; our manufacturer folders
  (`MCQUEEN`, `KING`, `HICKS`, `MAKE0..8`) are **vehicle model folders**, not
  registry manufacturers.  Class labels (`Chevy`/`Dodge`/`Toyota`) are just
  filter tokens.

### 1.4 `paint.ast` (nested in `qkl_fe2ig.ast`, 5 stored entries)

```
paint.ast
├── MAPNUMBERS.AST   (153 entries; off_w=2 => 524,280 B limit; entries compressed)
├── NATIONWIDE.AST   (156 entries; off_w=3 => 134,217,720 B limit)
├── CRAFTSMAN.AST    (126 entries)
├── MISSING.AST      (1 entry)
└── SPRINT.AST       (208 entries; off_w=3)
```

* `qklstoragelist.xml` mounts all sub-ASTs of `paint.ast` into the **same VFS
  namespace** (priority 51), so adding `PISTONCUP\...` entries directly inside
  `SPRINT.AST` resolves everywhere without editing `qklstoragelist.xml`
  (which lives in untouched `qkl_misc.ast`).
* `MAPNUMBERS.AST` additions are used when they fit its 512 KiB offset table
  (they do for both presets: 43 compressed map numbers add ~36 KiB); if a
  future roster outgrows it, the builder automatically falls back to
  `SPRINT.AST` (same VFS namespace, 128 MiB table).
* Every series paint AST carries: per-car scheme `PAINT_COL.XPR` (1024x1024
  DXT1, 11 mips, 720,992 B) and `TEAMOBJECTS.XPR` (512x512 DXT1, 10 mips,
  196,704 B), per-car `<CAR>_NUMBERSMALL.XPR` (64x64 DXT3, 16,480 B), plus
  `SPRINT\SPRINT_LOGO.XPR` (256x256 DXT3), `SPRINT\TEAMOBJECTS.XPR` (1024x1024
  DXT1, 11 mips, 720,992 B), `SPRINT\PACECAR\PAINT_COL.XPR` (1024x1024 DXT1,
  11 mips, 688,224 B).

### 1.5 `qkl_fe2ig.ast` (1,502 entries; `off_w=4`, `align=16`)

Shared Sprint assets that must exist under `<Series>\...` because the engine
builds paths from the vehicle key (`0x82235c20`) / series folder:

* `sprint\car_interior.rsf` (275,088 B)
* `sprint\drivers\models\driverarms.rsf` + 7 `sprint\drivers\animations\*.anm`
* `sprint\sprint.hdv`, `sprint.pm`, `sprint.cam`, `sprint_x360.vol`
* `sprint\damage.ini`, `sprint\damage\*` (46 files: `blendmap.txt`,
  `damagemap.dmg`, `jointmap.txt`, 43 `.anm`)
* `sprint\enginerestricted.ini`, `engineunrestricted.ini`, `gear_ratios.ini`,
  `headphysics.ini`
* `sprint\pit_crew\models\*` (3), `pit_crew\animations\*` (94)
* `sprint\pit_stops\*` (40 `.scr`)
* `sprint\props\models\*` (18), `props\animations\*` (170),
  `props\textures\*` (5 `flag_*.xpr`)
* `sprint\sprint_logo3d.xpr` (256x256 DXT3)
* `settings\player\sprint - <track> - {default,advanced}.svm` (46) and
  `settings\ai\sprint - <track> - ai.svm` (23)
* 4 exterior RSFs (`sprint\{chevy,dodge,ford,toyota}\<mfr>_exterior.rsf`,
  699,056 B; `ford` is the converter template) + 46 per-car
  `teamobjects.xpr` under numbered folders (not cloned; Piston Cup cars get
  generated skins).

`paint.ast` is stored in `qkl_fe2ig`; `qkl_fe2ig` is 2.35 GB and has a huge
offset table (4-byte offset, 64 GiB limit), so the 471 added `pistoncup\*`
entries fit with massive headroom (max offset `0x8C890DA0`).

### 1.6 `qkl_misc.ast` (4,474 entries; repacked for race-load fixes, §4)

* `Career_Sprint.gdb`, `Career_Sprint_Standard.gdb`, `SeasonMode_Sprint.gdb`,
  `SeasonMode_Sprint_Chase.gdb`, `SeasonMode_Sprint_Preset{1,2,3}.gdb`
  (all reference `AND: Sprint` and `SeasonFile`/`MiniChaseSchedule`/preset names).
* Shared texture/animation assets by basename (`Official512_COL.xpr`,
  `pitCrewFace{1,2}_COL.xpr`, `flag_*.xpr`, `jack.xpr`, `gasTank.xpr`, ...),
  `PaceCar_exterior.rsf` (global pacecar mesh), root `Sprint_Logo.xpr`.
* The engine resolves model texture paths (full `/NASCAR09/Assets/...` logical
  paths in the RSF `TEXT` chunk) by basename into this shared pool, so cloned
  `pistoncup\pit_crew\models\*.rsf` / `pistoncup\props\models\*.rsf` work
  byte-identically without duplicating qkl_misc.
* Race-load fixes repack `qkl_misc.ast` to tag `Daytona.gal` with
  `Classes="AND: Sprint, PistonCup"` and clone
  `VTV_Draft_PistonCup_TRAN.xpr`; all other entries stay unchanged.

### 1.7 Pacecar

Every vanilla series has its own `<SERIES>\PACECAR\PACECAR.VEH`
(`Classes="NASCAR"`, `Number=00`, `HDVehicle=<Series>.hdv`, `PitBoxGraphics=pit_box_med.rsf`).
The model path builder special-cases the `PACECAR` manufacturer token to the
global `PaceCar_exterior.rsf` in `qkl_misc`.  Piston Cup therefore gets:

* `PISTONCUP\PACECAR\PACECAR.VEH` in `vehicles.ast` with
  `HDVehicle=PistonCup.hdv`
* `PISTONCUP\PACECAR\PAINT_COL.XPR` in paint `SPRINT.AST` (clone of Sprint's
  pacecar paint for now)

---

## 2. What the Builder Adds

### 2.1 `qkl_boot.ast` (+29 base entries for `trio`, +229 for `full`; +37 `PC_*.EDB` in default clutch workaround, §5)

* Root `PISTONCUP.SRS` — clone of `SPRINT.SRS` with:
  `Series Index = 3`, `Series isDefault = 0`, `Series Screen Camera Index = 4`
  (reuses Sprint camera), `Series Display Name = Piston Cup`,
  `Series Filter Properties = AND: PistonCup`,
  `Series Default Vehicle = PISTONCUP\MCQUEEN\95\95.VEH`,
  `Series Career Filename = Career_PistonCup.gdb`,
  `Series Season Filename = SeasonMode_PistonCup.gdb`,
  `Series Asset Name = PistonCup`, `Series Car Setup Display CarType = COT`,
  `Series Reputation Modifier = 1.00`,
  `MaximumNumberOfVehicles = min(43, car_count)` (3 for trio, 43 for full).
  Everything else (SpeedComp, Difficulty, AIParameters, DefaultScoring,
  SeasonScoringInfo) is copied verbatim.
* Root GDB clones (in `qkl_boot`, template `CREATEACAR.GDB`; source GDBs read
  read-only from `qkl_misc.ast`), with `AND: Sprint` -> `AND: PistonCup` and
  references renamed:
  * `Career_PistonCup.gdb` -> `SeasonFile = Career_PistonCup_Standard.gdb`
  * `Career_PistonCup_Standard.gdb`
  * `SeasonMode_PistonCup.gdb` (`SeasonSeriesName = PistonCup`,
    `MiniChaseSchedule = SeasonMode_PistonCup_Chase.gdb`,
    presets `SeasonMode_PistonCup_Preset{1,2,3}.gdb`)
  * `SeasonMode_PistonCup_Chase.gdb`, `SeasonMode_PistonCup_Preset{1,2,3}.gdb`
* Root series art: `PistonCup_Logo.xpr`, `PistonCup_Logo3d.xpr`,
  `PistonCup_Background.xpr` (mirrors `Sprint_Logo.xpr` root convention).
* Root `tirefcpc.xpr` ? Piston Cup-only white **LIGHTYEAR** tire sidewalls
  (256x256x2 TX3D DXT3, 262,240 B; stereo slices for stationary + spinning
  wheels). Vanilla `tireface.xpr` stays 100% byte-identical for the three stock
  series (?7).
* Showroom copies per car: `PISTONCUP\<MFR>\<MFR>_EXTERIOR.RSF` (custom body),
  `<FOLDER>_DRIVERPHOTO.DDS`, `<FOLDER>_NUMBERBIG.XPR`,
  `<NUMBER>-01\PAINT_COL.XPR`, `<NUMBER>-01\TEAMOBJECTS.XPR`.
* `PISTONCUP\PIT_CREW\TEXTURES\PITCREWFACE{1,2}_COL.XPR` and
  `pistoncup\damage\blendmap.txt` (cloned from the Sprint showroom block).
* Nested `vehicles.ast`: `PISTONCUP\<MFR>\<FOLDER>\<FOLDER>.VEH`,
  `<NUMBER>-01\01.ALT`, plus `PISTONCUP\PACECAR\PACECAR.VEH`.
  `.VEH` sets `HDVehicle=PistonCup.hdv`,
  `MapNumberGraphic=<map_graphic>`, `Number=<Number>`,
  `Driver="First, Last"`, `Classes="NASCAR, PistonCup, <Class>, TVFavorite"`,
  `Color=(r,g,b)`, `Team="..."`; `.ALT` sets `Color`/`SecColor`.
  Template `.ALT` is the **stored** vanilla `SPRINT\CHEVY\24\24-01\01.ALT`
  (flag `0x10`) because tiny compressed `.ALT` payloads cannot always compress
  below their stored length.
* Nested `swappables.ast`: `PISTONCUP\<MFR>\<FOLDER>\<FOLDER>_DRIVERPHOTO.DDS`,
  `_NUMBERBIG.XPR`, plus `PISTONCUP\PISTONCUP_LOGO.XPR`,
  `PISTONCUP\PISTONCUP_LOGO3D.XPR`, `PISTONCUP\PISTONCUP_BACKGROUND.XPR`.

### 2.2 `qkl_fe2ig.ast` (+471 entries for `trio`, +477 for `full`; +37 zero-copy `PC_*.AST` aliases in default clutch workaround, §5)

* `paint.ast` replacement: `SPRINT.AST` (+12 entries for trio: per-car
  PAINT_COL, TEAMOBJECTS, NUMBERSMALL, MAPNUMBER; plus
  `PISTONCUP\PISTONCUP_LOGO.XPR`, `PISTONCUP\TEAMOBJECTS.XPR`,
  `PISTONCUP\PACECAR\PAINT_COL.XPR`) and `MAPNUMBERS.AST` (+3
  `95_COT_MAPNUMBER.XPR`, `43_PC_MAPNUMBER.XPR`, `86_PC_MAPNUMBER.XPR`).
  `MISSING.AST`, `NATIONWIDE.AST`, `CRAFTSMAN.AST` are byte-identical.
* Cloned shared Sprint series assets under `pistoncup\...` (prefix-renamed):
  * `pistoncup\car_interior.rsf`
  * `pistoncup\pistoncup.hdv` (from `sprint\sprint.hdv`),
    `pistoncup.pm`, `pistoncup.cam`, `pistoncup_x360.vol`
  * `pistoncup\damage.ini` + `pistoncup\damage\*` (46)
  * `pistoncup\drivers\models\driverarms.rsf` + `drivers\animations\*` (7)
  * `pistoncup\pit_crew\models\*` (3) + `pit_crew\animations\*` (94)
  * `pistoncup\pit_stops\*` (40)
  * `pistoncup\props\models\*` (18), `props\animations\*` (170),
    `props\textures\*` (5)
  * `pistoncup\enginerestricted.ini`, `engineunrestricted.ini`,
    `gear_ratios.ini`, `headphysics.ini`
  * fallback stock `pistoncup\{chevy,dodge,ford,toyota}\<mfr>_exterior.rsf`
    (their single `/tireFace.dds` TEXT reference is rewritten to
    `/tirefcpc.dds` so every Piston Cup body uses the Lightyear sidewalls)
  * `settings\player\pistoncup - *.svm` (46) and
    `settings\ai\pistoncup - *.svm` (23)
  * `pistoncup\pistoncup_logo3d.xpr` (generated 256x256 DXT3 Piston Cup logo3D)
* Brand-new exterior bodies (converted from loose PCRS2006 `make_a.3do` with
  the existing read-only `tools/convert/threedo_to_rsf.py` logic):
  `pistoncup\mcqueen\mcqueen_exterior.rsf` (make 4, 869,760 B),
  `pistoncup\king\king_exterior.rsf` (make 5, 763,328 B),
  `pistoncup\hicks\hicks_exterior.rsf` (make 6, 777,984 B).
  Each passes **321/321 verification checks**, all 161 mesh slots,
  73 tire/wheel slots byte-preserved, 84 collapsed/morph-safe, 16-byte aligned.
  Every Piston Cup exterior body's `TEXT` chunk references `/tirefcpc.dds\0`
  (exact 8-byte same-length stem swap; zero chunk-size/offset shift).
* Root `tirefcpc.xpr` (same bytes as `qkl_boot.ast`'s root copy) so the on-track
  loader finds the Piston Cup Lightyear tire sidewalls in `qkl_fe2ig.ast` too.

### 2.3 Generated artwork

All created with Pillow and encoded through `tools/convert/xpr_mip.py` (full
Xenos mip chains; template header/size preserved):

* **Series logos**: `PISTONCUP\PISTONCUP_LOGO.XPR` (flat gold-rim oval badge,
  `PISTON CUP / RACING SERIES / 2006` + trophy + checker strips, transparent
  background, 256x256 DXT3) and `PISTONCUP\PISTONCUP_LOGO3D.XPR` (silver-rim
  3D variant).  Same bytes used for root `PistonCup_Logo{,3d}.xpr`, paint
  `PISTONCUP\PISTONCUP_LOGO.XPR`, and fe2ig `pistoncup\pistoncup_logo3d.xpr`.
* **Series background**: `PistonCup_Background.xpr` /
  `PISTONCUP\PISTONCUP_BACKGROUND.XPR` — 1024x1024 DXT1 11-mip navy/gold
  checker artwork (proactive; vanilla has no equivalent).
* **Series default TEAMOBJECTS**: `PISTONCUP\TEAMOBJECTS.XPR` — 1024x1024
  DXT1 11-mip, navy panels + gold logos + `PISTON CUP 06` branding.
* **Per-car**:
  * `PAINT_COL.XPR` — 1024x1024 DXT1 11 mips from the NR2003 CTEX atlas
    (squashed 2:1 -> 1:1, normalized UVs unchanged).
  * `TEAMOBJECTS.XPR` — 512x512 DXT1 10 mips re-skinned to each car's palette
    (primary panels, secondary lettering, shaded greys, sponsor/number strip,
    chest/leg number + sponsor).
  * `DRIVERPHOTO.DDS` — 256x256 DXT5 (65,664 B) portrait composed from the
    car's CTEX windshield/eyes island (all CTEX share the same right-top eye
    layout) + palette frame, sponsor banner, driver nameplate and number badge.
  * `NUMBERBIG.XPR` (256x256 DXT3), `NUMBERSMALL.XPR` (64x64 DXT3),
    `MAPNUMBER.XPR` (32x32 DXT3) — bold italic number auto-fitted, secondary
    fill + primary stroke with dark shadow.
* Preview PNGs are written to `--work-dir/assets/preview/` and
  `--work-dir/assets/series/` for visual inspection (work dir only).

### 2.4 Two presets

| Preset | Cars | Unique make bodies | `MaximumNumberOfVehicles` | Notes |
|---|---:|---:|---:|---|
| `trio` (default) | 3 | 3 (makes 4, 5, 6) | 3 | McQueen #95 (`mcq.cup.car`), King #43 (`king.cup.car`), Hicks #86 (`Hicks.cup.car`, NR2003 `car_number 861` overridden to display `86`) |
| `full` | 43 | 9 (makes 0..8; make 9 VIN inactive) | 43 | Every active `Cars.lst` entry; `mcq`/`king`/`Hicks` keep the trio specs; generic cars get palette extracted from their CTEX, classes mapped from `car_make`, map graphics `<NUM>_PC_mapnumber`, body `/MAKE<idx>_EXTERIOR.RSF` |

Trio classes: `NASCAR, PistonCup, Chevy, TVFavorite` (McQueen),
`..., Dodge, ...` (King), `..., Toyota, ...` (Hicks).  All match
`Series Filter Properties = AND: PistonCup`.

---

## 3. Verification Results

### 3.1 Trio build (`work/pistoncup_series_test/out`, 40.6 s)

```
python tools/convert/build_pistoncup_series.py \
  --extracted-dir "D:\Games\NASCAR09-NOBK-Online\Game_Extracted_Vanilla" \
  --zip "C:\Users\msbas\Desktop\Piston Cup 2006 + patcher by racerspeed22\PCRS2006.zip" \
  --out-dir work/pistoncup_series_test/out \
  --work-dir work/pistoncup_series_test/work \
  --preset trio
```

| Archive | Source -> Output entries | Added / Replaced | Output size | Max offset used / limit | Verification |
|---|---:|---:|---:|---|---|
| `vehicles.ast` | 311 -> 318 | +7 / 0 | 129,021 B | `0x1F608` / `0x7FFF8` | full payload compare, hash-sorted, unique hashes |
| `swappables.ast` | 444 -> 453 | +9 / 0 | 5,396,586 B | `0x523D30` / `0x7FFFFF8` | full payload compare, hash-sorted |
| `SPRINT.AST` | 208 -> 220 | +12 / 0 | 23,719,325 B | `0x169E6E8` / `0x7FFFFF8` | full payload compare, hash-sorted |
| `MAPNUMBERS.AST` | 153 -> 156 | +3 / 0 | 125,110 B | `0x1E640` / `0x7FFF8` | full payload compare, hash-sorted |
| `paint.ast` | 5 -> 5 | 0 / 2 | 56,458,469 B | `0x1F38F48` / `0x7FFFFF8` | full payload compare, hash-sorted |
| `qkl_boot.ast` | 4286 -> 4315 | +29 / 2 | 187,734,197 B | `0xB309760` / `0xFFFFFF0` (69.9%) | header count/toc_size, all added payloads exact, 8 raw untouched samples + decompressed sample, original TOC order preserved |
| `qkl_fe2ig.ast` | 1502 -> 1973 | +471 / 1 | 2,358,005,712 B | `0x8C890DA0` / `0xFFFFFFFF0` (3.4%) | header count/toc_size, all added payloads exact, 8 raw untouched samples + decompressed sample, original TOC order preserved |

Final output verification: **150/150 checks passed** (initial build; after the
race-load fixes the trio build passes **212/212** — see §4):
* `PISTONCUP.SRS` fields exact; all 7 GDBs present; `PISTONCUP` vehicles/alt/pacecar present with exact fields; all swappable driver assets + series art decode.
* All 3 exterior RSFs: magic, 16-byte alignment, SHA match, `rsf.RSFFile`
  parses 161 meshes; generation checks **321/321 each**.
* Every added XPR decodes all mips with coherent chains (`verify_xpr_mips`
  with the documented 45.0 MAE ceiling for noisy DXT1 liveries; all trio
  textures pass even the default strict check), every `DRIVERPHOTO.DDS` opens
  as 256x256 DDS.
* All shared cloned `pistoncup\*` entries and settings SVMs present.
* Untouched `default.xex` (SHA-256 verified), `storages.ast`,
  `qkl_interface.ast`, `qkl_misc.ast`, `qkl_stream.ast` copied/hardlinked
  unchanged.

### 3.2 Full preset build (`work/pistoncup_series_test/out_full`, 275.2 s)

```
python tools/convert/build_pistoncup_series.py \
  --extracted-dir "D:\Games\NASCAR09-NOBK-Online\Game_Extracted_Vanilla" \
  --zip "C:\Users\msbas\Desktop\Piston Cup 2006 + patcher by racerspeed22\PCRS2006.zip" \
  --out-dir work/pistoncup_series_test/out_full \
  --work-dir work/pistoncup_series_test/work_full --preset full
```

| Archive | Source -> Output | Added | Output size | Max offset |
|---|---:|---:|---:|---|
| `vehicles.ast` | 311 -> 398 | +87 | 162,797 B | `0x279F8` / `0x7FFF8` |
| `swappables.ast` | 444 -> 533 | +89 | 6,054,306 B | `0x5C4668` / `0x7FFFFF8` |
| `SPRINT.AST` | 208 -> 340 | +132 | 35,762,139 B | `0x2202818` / `0x7FFFFF8` |
| `MAPNUMBERS.AST` | 153 -> 196 | +43 | 158,221 B | `0x26728` / `0x7FFF8` |
| `paint.ast` | 5 -> 5 (2 repl) | 0 | 68,534,395 B | `0x1F410A0` / `0x7FFFFF8` |
| `qkl_boot.ast` | 4286 -> 4515 | +229 | 210,858,885 B | `0xC917230` / `0xFFFFFF0` (78.5%) |
| `qkl_fe2ig.ast` | 1502 -> 1979 | +477 | 2,371,540,954 B | `0x8D571CA0` / `0xFFFFFFFF0` (3.4%) |

* 9 unique make bodies converted (makes 0..8), each **321/321 checks**.
* Final output verification: **1310/1310 checks passed**.
* Note: the 10th `make_a.3do` body (make 9, `body_0`, VIN #999) is inactive in
  `Cars.lst`; the converter supports makes 0..9 if added later.

---

## 4. Race-Load Crash Fixes (P0/P1)

Starting a race in the 4th series originally crashed in `sub_82373EA8` with
`read of guest 0x0000004C`.  `sub_82373EA8` resolves a track's `.GAL` entry
through `sub_82373728` and assumes the returned `AutoLoadEntry*` is non-NULL
(`lwz r4, 0x4C(r24)`).  Vanilla `.GAL` files only contain `Craftsman`,
`Nationwide` and `Sprint` entries (`Classes="AND: Sprint"`), so the
`AND: PistonCup` filter matches nothing, `sub_82373728` returns `NULL`, and the
game dereferences `NULL + 0x4C`.  The builder now applies four fixes:

1. **Track `.GAL`/`.EDB` + `qkl_misc!Daytona.gal`**: all 83 nested Sprint `.GAL`
   AutoLoadEntries inside the 87 nested track `.AST`s are tagged
   `Classes="AND: Sprint, PistonCup"` (the 4 non-Sprint Craftsman/Nationwide
   `.GAL`s and all `FileAi`/`FilePlayer*` lines, including vanilla's missing
   closing quotes, are left byte-identical).  By default the 37 nested Sprint
   `.EDB`s are left byte-identical too; the 4th series instead gets its own
   `PC_<EVENT>.EDB` clones (§5).  Only with the legacy
   `--no-superspeedway-workaround` flag are the 37 nested Sprint `.EDB`s
   tagged `Filter Properties = Sprint, PistonCup`.  `qkl_misc.ast` is
   repacked (not linked) so `Daytona.gal` gets the same
   `Classes="AND: Sprint, PistonCup"` tag and `VTV_Draft_PistonCup_TRAN.xpr`
   is cloned in; every other `qkl_misc` entry is preserved.
2. **`qkl_fe2ig.ast!pitmanager.ast`** (13 -> 16 entries, hash-sorted):
   `PIT_PISTONCUP.AST` (cloned from `PIT_SPRINT.AST`, 100 entries, every
   inner `SPRINT\` prefix and all 79 `.SCR` payloads rewritten to
   `PISTONCUP\`), `PITANIM_PISTONCUP_RS.AST` (332 entries, cloned from
   `PITANIM_SPRINT_RS.AST`) and `PITANIM_PISTONCUP_LS.AST` (294 entries,
   cloned from `PITANIM_SPRINT_LS.AST`) are added with recomputed FNV-1a-64
   hashes and hash-sorted TOCs.
3. **Physics + pit-stop references** (`qkl_fe2ig.ast`): cloned
   `pistoncup\pistoncup.hdv` changes `PhysicalModelFile=Sprint.pm` ->
   `PhysicalModelFile=PistonCup.pm`, and all cloned
   `pistoncup\pit_stops\*.scr` scripts rewrite `Sprint\` -> `PISTONCUP\`
   (no Sprint references remain; e.g. `idle_pitcrew.scr`).
4. **HUD / damage overlays**: `qkl_fe2ig.ast!overlays.ast` (363 -> 366
   entries) gains `PISTONCUP_CARDAM_NORMAL.OVL`,
   `PISTONCUP_CARDAM_WIDESCREEN.OVL` and `VTV_DRAFT_PISTONCUP_TRAN.XPR`;
   `OverlayDraft_{normal,widescreen}.ovl` gains
   `PistonCup=VTV_Draft_PistonCup_TRAN`, and
   `OverlayCarProfile_{normal,widescreen}.ovl` gains
   `PistonCup=CoTprofile_TRAN` in both `overlays.ast` and `qkl_fe2ig.ast`
   root (which also gets `PistonCup_CarDam_{normal,widescreen}.ovl` clones).

### 4.1 Trio race-fix build verification (`work/race_fix_test/out`, 37.2 s)

End-to-end `--preset trio` build exits 0 with **212/212 verification checks
passed** (`qkl_fe2ig.ast`: 1502 -> 1975 entries, +473 added / 90 replaced);
`qkl_misc.ast`: 4474 -> 4475 entries; `overlays.ast`: 363 -> 366 entries;
`pitmanager.ast`: 13 -> 16 entries.  All 83 patched track `.GAL`s, 37 patched
track `.EDB`s (including explicit `3mperformance400.AST -> MICHIGAN.GAL`), all
3 cloned pit archives, the HDV physical model, all 40 pit-stop scripts,
overlays in both locations and every untouched `qkl_misc` entry are verified.

The legacy `--no-superspeedway-workaround` path still passes **219/219**
checks (`work/trackfix_legacy/out`, 45.2 s), with 37 shared Sprint `.EDB`s
tagged `Sprint, PistonCup` in `qkl_boot.ast` and in the 37 nested track
`.AST`s.  The default path now uses the zero-copy workaround below.

---

## 5. Player Clutch Bug + Safe Zero-Copy 37-Track Workaround (default)

### 5.1 Root cause: `0x82337760` reads `0x82ad6434[3] == "IDLE"` as a float

`0x82337760` (`lfsx f0, r10, r11`) computes the player's auto-clutch target:

* `r11` is selected at `0x823376f4`/`0x82337704` from
  `*(u32*)0x82c84c98` (Track Type == Superspeedway).
* Superspeedway tracks take the branch to the **7-entry** clutch table
  `0x82ad64e0`; its index `[3]` is `0.96` (valid for Piston Cup Series
  Index 3).  Live in-game Daytona testing proved launch/racing at 200 MPH.
* All other tracks take the **3-entry** table `0x82ad6434`
  (`[0]=0.90`, `[1]=0.91`, `[2]=1.20`).  Piston Cup's `Series Index = 3`
  indexes out of bounds: `0x82ad6434[3] = 0x82ad6440`, which is the string
  pointer `"IDLE"` (`0x82037250`), reinterpreted as float `-9.657166e-38`.
  The resulting clutch value is pinned at `0.0`, so the player cannot launch
  on any non-superspeedway track.

**Exact 4-line NOBK permanent hook (`Series_ClutchTableIndex` at
`0x8233775c`)** — redirect the non-superspeedway branch to the valid 7-entry
table so index 3 reads `0.96` everywhere (only the second instruction's
immediate changes; the 4-line block is the patch anchor):

```asm
# 0x82337754..0x82337760 — Series_ClutchTableIndex (0x8233775c)
82337754: lis  r11, 0x82ad
82337758: addi r11, r11, 0x64e0   # was 0x6434 (3-entry table; [3] = "IDLE")
8233775c: slwi r10, r3, 2         # Series Index * 4
82337760: lfsx f0, r10, r11       # Series 3 -> 0.96 (valid clutch)
```

Once NOBK ships that permanent hook, rebuild with
`--no-superspeedway-workaround` to return to the compact shared-EDB layout.

### 5.2 Safe zero-copy workaround (default, no XEX patch)

The builder never touches the 37 vanilla Sprint `.EDB`s or any vanilla track
`.EDB` in the default mode:

1. **`qkl_boot.ast` `PC_<ORIG_STEM>.EDB` clones (+37 entries):**
   * Top-level section header `<OrigStem>` -> `PC_<OrigHeader>` (exactly one
     match, CRLF preserved).
   * `Filter Properties = Sprint` -> `Filter Properties = PistonCup`.
   * `Track Type = <anything>` -> `Track Type = Superspeedway` (exactly one
     match; `TrackTypeID` is left unchanged so leaderboards stay accurate).
   * For the 4 plate events (`DAYTONA500`, `PEPSI400`, `AARONS499`,
     `UAW-FORD500`) the series-scoped `Sprint { ... }` sub-block is renamed
     to `PistonCup { ... }`, so `0x82246400` still resolves
     `RestrictorPlate = true` and the plate setup limits.
   * Root boot scan `0x822bb430` sees **86 vanilla + 37 PC_* = 123 `.EDB`s**
     (`<= 128` capacity).
2. **`qkl_fe2ig.ast` zero-copy `PC_<ORIG_STEM>.AST` aliases (+37 TOC records,
   0 payload bytes):**
   * Each `AliasEntry(name, target_name)` gets its own FNV-1a-64 hash + TOC
     record but reuses the exact `(flag, type_index, offset_raw, zsize, delta)`
     of the real `<stem>.AST` track archive (matched case-insensitively,
     37/37 matched), so `0x82237ce0` mounts `<event_stem>.AST` from
     `qkl_fe2ig.ast` without duplicating any track payload.
   * Nested track `.GAL`s keep the additive
     `Classes="AND: Sprint, PistonCup"` patch (83 `.GAL` entries across 83
     track `.AST`s) + `qkl_misc.ast!Daytona.gal`; nested track `.EDB`s stay
     byte-identical to vanilla.
   * `pistoncup\enginerestricted.ini` remains the vanilla Sprint clone, so
     only the 4 plate tracks read restricted power via `RestrictorPlate = true`
     and the other 33 tracks (Michigan/Bristol/Charlotte/etc.) run full
     751-HP `EngineUnrestricted.ini`.
3. **Repacker support:** `AliasEntry` is implemented in both
   `build_add_driver.repack_archive_with_additions` (memory repacker +
   `verify_added_archive`) and
   `build_pistoncup_series._repack_archive_streaming` (2.3 GB fe2ig repacker
   + `_verify_streamed_added_archive`).  It works for hash-sorted archives
   too (sorted into TOC by hash) and writes zero extra payload bytes.

Why the 4-line hook is still preferred long-term: it fixes the actual
out-of-bounds read at `0x82337760` for every series, and lets the builder drop
the 37 `PC_*.EDB` + 37 `PC_*.AST` workaround entries via
`--no-superspeedway-workaround`.

### 5.3 Default workaround verification (`work/trackfix_test/out`, 48.3 s)

```
python tools/convert/build_pistoncup_series.py \
  --extracted-dir "D:\Games\NASCAR09-NOBK-Online\Game_Extracted_Vanilla" \
  --zip "C:\Users\msbas\Desktop\Piston Cup 2006 + patcher by racerspeed22\PCRS2006.zip" \
  --out-dir work/trackfix_test/out \
  --work-dir work/trackfix_test/work --preset trio
```

* **234/234 verification checks passed**, exit 0.
* `qkl_boot.ast`: 4286 -> 4352 entries (+66 added, 4 replaced), `.EDB` total
  **123 <= 128**; all 37 vanilla Sprint `.EDB`s byte-identical to vanilla
  (meta + payload + `Filter Properties = Sprint`, not `PistonCup`).
* All 37 `PC_*.EDB` clones exist with `PC_` header, `Filter Properties =
  PistonCup`, `Track Type = Superspeedway`, preserved `TrackTypeID`; the 4
  plate tracks (`DAYTONA500`, `PEPSI400`, `AARONS499`, `UAW-FORD500`) have
  the `PistonCup` block + `RestrictorPlate = true`.
* `qkl_fe2ig.ast`: 1502 -> **2012 entries** (+473 added, **+37 aliases**, 90
  replaced); output size **2,373,080,672 bytes** (vanilla 2,347,261,037 B,
  delta +25,819,635 B ~24.6 MiB) — the 37 aliases add only TOC bytes, not
  780 MB of duplicate track data.
* All 37 `PC_*.AST` aliases share exact `(offset, zsize, delta)` + flag/type
  with their target track `.AST` and resolve to patched `.GAL` payloads;
  explicit checks cover `PC_3MPERFORMANCE400.EDB` and
  `PC_3MPERFORMANCE400.AST -> MICHIGAN.GAL` with patched
  `Classes="AND: Sprint, PistonCup"`.  Nested track `.EDB`s stay untouched
  (37 vanilla unpatched by design).
* Legacy `--no-superspeedway-workaround` build: **219/219 checks passed**
  (`work/trackfix_legacy/out`, 45.2 s; +473 added / 0 aliases, 37 shared EDB
  tags in boot + nested tracks, 2,373,076,512 B fe2ig).

---

## 6. Authentic Per-Driver 43-Car NASCAR 09 Ratings

PCRS2006's NR2003 `[AIParamMean]`/`[AIParamDeviation]` values are nearly flat
and all `CareerStats`/`CurrentYearStats` are zero, so the builder blends the
real AI parameters with a deterministic per-driver seed
`(overall 0-100, style)`:

* `PISTONCUP_DRIVER_SEEDS` maps **43/43 active `Cars.lst` filenames
  (lowercase)** with 0 missing / 0 extra (verified against `PCRS2006.zip`).
* 8 archetypes in `STYLE_MODIFIERS`: `balanced`, `veteran`, `aggressive`,
  `short_track`, `superspeedway`, `speedway`, `road_course`, `qualifier`.
* `nr2003_ratings_to_veh(ai_mean, ai_deviation, *, overall, style)` produces
  all 14 `.VEH` ratings; `_snap_chase()` maps overall+AI form to the authentic
  vanilla `ChaseRating` ladder (`0/5/25/50/75/90/95`).
* Unknown filenames fall back deterministically (SHA-256 of the filename) to
  an overall 40–84 and a stable style; no runtime randomness.
* `make_veh(..., car)` replaces every `.VEH` stat line:
  `ChaseRating` & `CompletedLaps%` as integers, `Speed*` as `%.2f`,
  `Consistency` through `Courtesy` (including `Status`) as `%.1f`.
* Example trio ratings (verified exactly in the output):
  * McQueen: `ChaseRating=95`, `SpeedSpeedway=98.35`, `SpeedQualify=100.00`,
    `Consistency=92.1`, `Courtesy=88.6`, `CompletedLaps%=96`.
  * King: `ChaseRating=95`, `SpeedSpeedway=99.00`, `Courtesy=99.0`,
    `Consistency=95.0`, `CompletedLaps%=98`.
  * Hicks: `ChaseRating=95`, `SpeedSpeedway=98.70`, `Aggression=95.0`,
    `Courtesy=53.2`, `CompletedLaps%=95`.
* Across the full 43-car roster the mapper produces 42 distinct
  `SpeedSpeedway` values (verification asserts `>= 30` when `len(specs) >= 40`).

---

## 7. Piston Cup-Only Lightyear Tires (`tirefcpc.xpr`)

All 43 Piston Cup cars display authentic white **LIGHTYEAR** tire sidewalls in
both the garage and on track, stationary and spinning ? while Sprint Cup,
Nationwide and Craftsman keep their 100% untouched Goodyear Eagle
`tireface.xpr` tires.

### 7.1 Source assets and measured radii

* Vanilla `tireface.xpr` (root of both `qkl_boot.ast` and `qkl_fe2ig.ast`):
  262,240 B, `TX3D` 256x256x2 `DXT3` (`format_byte=0x53`), tiled, single mip
  level. `xpr.decode_xpr` returns two 256x256 RGBA slices:
  * slice 0 = stationary wheel + yellow `GOODYEAR / EAGLE` sidewall + black
    steel rim/spokes/lug nuts (with transparent alpha cutouts between spokes);
  * slice 1 = spinning motion-blurred wheel + blurred sidewall ring.
* PCRS2006.zip (read-only): `PCRS2006/slowgdyr_wc.mip` and
  `PCRS2006/fastgdyr_wc.mip` decode via `mip_reader.decode_mip_image` to
  1024x512 RGBA; the **left 512x512 square** contains the crisp white
  `LIGHTYEAR / LIGHTYEAR` sidewall (slow) and the motion-blurred white
  `LIGHTYEAR` ring (fast).
* Measured pixel radii on the 256x256 template:
  * outer opaque tire radius ~125.25 px (slice 0) / ~125.91 px (slice 1);
  * inner-rim yellow pinstripe ring ~68.78 px (slice 0) / ~68.75 px (slice 1).
* Measured white `LIGHTYEAR` text ring on the 512x512 crops (1st/50th/99th
  percentile radius): slice 0 `177.2 / 195.5 / 213.6 px`; slice 1
  `176.9 / 195.1 / 212.9 px`. A 0.5x resize maps the ring to
  `88.6..106.8 px` (slice 0) and `88.5..106.4 px` (slice 1), matching the
  original Goodyear sidewall lettering band (`~86..107 px`) inside the rubber
  sidewall annulus.

### 7.2 Compositing pipeline (`make_lightyear_tireface_xpr`)

1. Decode `template_xpr` (both slices) and the two PCRS2006 MIPs (left 512x512).
2. For each slice keep NASCAR 09's exact outer circular alpha mask and inner
   rim/spokes/lug nuts, desaturating the inner rim to neutral steel (removes
   the yellow Goodyear pinstripe with zero yellow residue; the ring reads as a
   crisp dark-grey/silver edge).
3. Resize the PCRS sidewall crop 512->256 with LANCZOS and apply an adaptive
   black/white contrast stretch (black = 0.70 * median luminance, white =
   99.5th percentile luminance) so `LIGHTYEAR` is bright white while rubber
   stays dark.
4. Feather-blend (smoothstep) from the desaturated inner rim into the PCRS
   rubber sidewall from `pinstripe_r + 1.5 px` to `pinstripe_r + 5 px`,
   preserving the template alpha for every pixel (including spoke cutouts).
5. Re-encode with `xpr.patch_xpr(template_xpr, [s0, s1])`; output length is
   asserted equal to 262,240 B, round-trip decoded with `xpr.decode_xpr`,
   checked non-blank, checked against both target slices and checked to differ
   significantly from vanilla Goodyear.
6. Preview PNGs (`tirefcpc_s0.png`, `tirefcpc_s1.png`,
   `tirefcpc_decoded_s0.png`, `tirefcpc_decoded_s1.png`) are written to
   `--work-dir/assets/preview/`.

Round-trip metrics (DXT3 decode of the built `tirefcpc.xpr`):

| Slice | Round-trip MAE | Round-trip PSNR | vs vanilla MAE | vs vanilla PSNR |
|---|---:|---:|---:|---:|
| 0 stationary | 1.76 | 35.66 dB | 18.99 | 14.91 dB |
| 1 spinning | 1.69 | 37.24 dB | 22.43 | 14.15 dB |

### 7.3 Wiring into the archives (vanilla untouched)

* `tools/convert/threedo_to_rsf.py` `inject_into_rsf(...,
  tire_texture_stem="tirefcpc")` validates an 8-char ASCII alphanumeric/underscore
  stem, asserts exactly one `/tireFace.dds\0` in the built RSF, replaces it
  with `/tirefcpc.dds\0` (same length, zero chunk-size/offset/alignment shift),
  asserts zero old references remain, and keeps all 321 `verify_output()`
  checks passing (the `TEXT` chunk check expects the exact stem-swapped bytes).
  CLI flag: `--tire-texture-stem`.
* `build_pistoncup_series.convert_exterior_bodies` passes
  `tire_texture_stem=TIRE_TEXTURE_STEM` (`"tirefcpc"`) for every converted
  Piston Cup body (all 9 makes in `--preset full`, 3 in `--preset trio`).
* The 4 cloned fallback `pistoncup\{chevy,dodge,ford,toyota}\*_exterior.rsf`
  bodies are also rewritten to `/tirefcpc.dds\0`; Sprint originals are never
  modified.
* `Addition("tirefcpc.xpr", lightyear_xpr, "tireface.xpr")` is added to BOTH
  `qkl_boot.ast` and `qkl_fe2ig.ast`; vanilla `tireface.xpr` is neither
  replaced nor modified in either archive.
* `verify_pistoncup_output` checks: `tirefcpc.xpr` present in both archives at
  exact 262,240 B, `DXT3` 256x256x2 round-trip decodes, non-blank, differs from
  vanilla (MAE >= 8, PSNR <= 25); vanilla `tireface.xpr` in both archives is
  byte-identical to the `source_dir` entries and identical between boot/fe;
  every `pistoncup\*_exterior.rsf` contains `/tirefcpc.dds\0` and no
  `/tireFace.dds\0`.

### 7.4 Verified Lightyear trio build (`work/lightyear_test/out`, 40.75 s)

```
python tools/convert/build_pistoncup_series.py \
  --extracted-dir "D:\Games\NASCAR09-NOBK-Online\Game_Extracted_Vanilla" \
  --zip "C:\Users\msbas\Desktop\Piston Cup 2006 + patcher by racerspeed22\PCRS2006.zip" \
  --out-dir work/lightyear_test/out \
  --work-dir work/lightyear_test/work --preset trio
```

* Exit 0, final verification **254/254 checks passed**.
* `qkl_boot.ast`: 4286 -> 4353 entries (+67 added, 4 replaced), 187,953,705 B;
  includes root `tirefcpc.xpr` + untouched vanilla `tireface.xpr`.
* `qkl_fe2ig.ast`: 1502 -> 2013 entries (+474 added, +37 aliases, 90 replaced),
  2,373,138,293 B; includes root `tirefcpc.xpr`, 3 custom bodies + 4 patched
  fallback bodies all referencing `/tirefcpc.dds`.
* Each of the 3 converted exterior bodies still passes **321/321 checks** with
  the Lightyear tire stem applied.
* Earlier ?3/?4/?5 counts predate the `tirefcpc.xpr` addition (one extra entry
  per archive, plus two extra final verification checks per archive).

---

## 8. Caveats / Future Hooks

* **In-game launch not part of this automated build**: the archive/texture/RSF
  checks are static; the guest-side claims (SeriesManager dynamic enumeration,
  `0x82235c20` path building, `0x82249638` paint path resolution) come from
  `docs/manufacturer_and_series_limits.md`.
* **Manufacturer registry** is still the hardcoded 4 (Chevy/Dodge/Ford/Toyota):
  Piston Cup manufacturer folders are model folders only; Create-a-Car
  manufacturer picker/logos keep the 4 stock entries.  Piston Cup cars work in
  the driver list and race grid because `Classes` + folder paths are dynamic.
* **Career / Season** use cloned Sprint schedules filtered to `AND: PistonCup`
  (with `MaximumNumberOfVehicles` matching the roster size, so the trio preset
  builds a 3-car grid and full builds 43).  Team contracts/sponsor pools are
  unchanged stock data.
* **Pacecar paint** is cloned from Sprint (`PISTONCUP\PACECAR\PAINT_COL.XPR`)
  so it shows the COT pacecar texture; `PaceCar_exterior.rsf` remains the
  global vanilla mesh in `qkl_misc`.
* **qkl_interface.ast / qkl_stream.ast / storages.ast / default.xex** are
  never edited (only copied/linked into `--out-dir`).  `qkl_misc.ast` is
  repacked for the `Daytona.gal` + `VTV_Draft_PistonCup_TRAN.xpr` race-load
  fixes (§4); all other entries are preserved.
* **Mip verification**: `verify_xpr_mips` uses a 25 MAE heuristic.  Extremely
  high-frequency CTEX liveries (e.g. `00Wheelson.cup.car`) peak at ~27 on a
  4x4 DXT1 mip even though every level is freshly encoded; the builder accepts
  chains with max MAE <= 45 and still decodes/checks every level.
* **Map number placement**: `MAPNUMBERS.AST` has a 512 KiB offset table
  (`off_w=2`); when additions fit they go there, otherwise the builder places
  the flat `<name>.XPR` entries into `SPRINT.AST` (same VFS namespace).  Both
  presets currently fit in `MAPNUMBERS.AST`.
* **`.ALT` template** uses stored `SPRINT\CHEVY\24\24-01\01.ALT` (`flag=0x10`)
  because `build_add_driver.repack_archive_with_additions` rejects compressed
  additions that do not shrink; stored `.ALT` entries already exist in vanilla
  (130/157).
* **Clutch workaround vs NOBK hook**: the default 37 `PC_*.EDB`/`PC_*.AST`
  workaround is safe and verified but adds 74 TOC records across two archives.
  Once NOBK's 4-line `Series_ClutchTableIndex` hook (§5.1) is deployed, pass
  `--no-superspeedway-workaround` to build the legacy shared-EDB layout
  without any `PC_*` entries.

## 9. Artifacts

* `work/pistoncup_series_test/out/` — ready-to-test modded game folder (trio).
* `work/pistoncup_series_test/out_full/` — full 43-car roster build.
* `work/pistoncup_series_test/work/build_report.json` and
  `work_full/build_report.json` — full per-archive/per-car verification
  reports (entry counts, field-width usage, body checks, asset sizes).
* `work/pistoncup_series_test/work/assets/` — PNG previews (series logos,
  background, team skins, portraits, paint sheets) and converted bodies under
  `work/bodies/`.
* `work/lightyear_test/out/` ? verified Lightyear-tire trio build;
  `work/lightyear_test/work/assets/preview/tirefcpc_{s0,s1,decoded_s0,decoded_s1}.png`
  ? tire sidewall previews.
* Logs: `work/pistoncup_series_test/build_trio.log`, `build_full.log`.
