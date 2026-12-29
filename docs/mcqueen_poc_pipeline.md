# Piston Cup 2006 Phase 2 PoC — McQueen #95 Extraction, Conversion, BGFA Repacking & Mod Switching

This document describes the tooling added in Phase 2 for the **NASCAR 09 (Xbox 360 / NOBK.Online)**
Piston Cup 2006 PoC, using Lightning McQueen `#95` (`mcq.cup.car` from `PCRS2006.zip`) in the
Sprint Cup `FORD/99` slot (Carl Edwards, easy to spot in the driver list).

New files (Phase 2):

| File | Purpose |
| --- | --- |
| `tools/convert/iso_extract.py` | Read-only, fast Xbox 360 XDVDFS ISO extractor with automatic partition-base detection and `default.xex` SHA-256 verification. |
| `tools/convert/xpr_mip.py` | Complete Xbox 360 Xenos 2D mipmap layout decoder/encoder (`encode_xpr_with_mips`) incl. 4 KiB-aligned individual mips and the packed mip tail. |
| `tools/convert/car_to_n09.py` | NR2003 `.cup.car` → NASCAR 09 slot assets (PAINT_COL, TEAMOBJECTS, DRIVERPHOTO, NUMBERBIG, NUMBERSMALL, MAPNUMBER, `.VEH`, `.ALT`). |
| `tools/convert/build_poc_mcqueen.py` | End-to-end nested BGFA1.05 repacker / modded game-folder builder with field-width checks and post-repack verification. |
| `tools/switch_game_mode.ps1` | Safe, reversible PowerShell switcher between Vanilla ISO and Modded extracted game folder (never deletes/overwrites the ISO). |

Existing read-only tools (`tools/nascar09/bgfa.py`, `tools/nascar09/xpr.py`,
`tools/nr2003/car_reader.py`, `tools/nr2003/mip_reader.py`) were imported and not modified.
The source ISO (`D:\Games\NASCAR09-NOBK-Online\Game\NASCAR 09 (Europe).iso`),
`PCRS2006.zip` and the live `D:\Games\NASCAR09-NOBK-Online\` installation were **never modified**
during testing; all test outputs live under the git-ignored `work/poc_mcqueen/`.

---

## 1. Xbox 360 XPR2 mipmap layout (Phase-1 gap fixed)

`tools/nascar09/xpr.py` decoded/rewrote only **mip level 0**. The actual VidMem includes all
mip levels; leaving them untouched caused a car using a replaced `PAINT_COL.XPR` to morph back
into the original NASCAR paint at distance. `tools/convert/xpr_mip.py` implements the full Xenos
layout (ported from Xenia's `GetGuestTextureLayout` / `GetPackedMipOffset` in
`texture_util.cc`, cross-checked against the shipping assets).

### 1.1 Layout rules verified on real assets

* `base_address << 12` points to mip 0; `mip_address << 12` (`fetch dword 5 bits 12..31`) points
  to mip 1..N.
* **Mip 0** uses the fetch-constant pitch (`dword 0 bits 22..30`, texels/32), tile-aligned to
  32×32 blocks. So a 64×64 DXT3 texture (`NUMBERSMALL.XPR`) occupies **0x4000** bytes of VidMem
  (32×32 blocks × 16 B), not `64×64*0.5 = 0x1000`. Phase-1 `xpr.py` truncated these at
  `bx*by*bpb` and decoded only the top strip of the "99" numbers; `xpr_mip.py` fixes this.
* **Mip 1..packed_level-1** are stored at `mip_address` one after another, each in its own
  tile-aligned image with a 4 KiB-aligned slice stride (row pitch and height rounded to
  32 blocks).
* **Packed mip tail**: once a mip's shorter side is ≤ 16 texels (`packed_level = log2(min(w,h))-4`
  for power-of-two textures), all remaining mips are packed into a single 32×32-block tile.
  `GetPackedMipOffset(width, height, mip)` gives the block offset inside that tile (for square
  textures: 16×16 at block (4,0), 8×8 at (2,0), 4×4 at (1,0), 2×2 at (0,2), 1×1 at (0,1)).
* Blocks use Xenos 2D tiled addressing (`tiled_offset_2d`) and the format's endian swap
  (`8in16` = swap every 2 bytes for DXT1/3/5/DXN; `8in32` = swap 4 bytes for A8R8G8B8).
* The per-file size is preserved by patching the existing SysMem/resource/header bytes and
  replacing **all** base/mip bytes in VidMem (zeroing each region first, then writing every
  mip level generated with Pillow Lanczos downsampling and DXT1/DXT3/DXT5 encoding).

### 1.2 Observed template layouts

| Template | Format | Dimensions | Levels | `data_size` | `mip_address` | Layout |
| --- | --- | --- | ---: | ---: | ---: | --- |
| `SPRINT\FORD\99\99-01\PAINT_COL.XPR` | DXT1 (`0x52`) | 1024×1024 | 11 (0..10) | `0xB0000` | `0x80` → `0x80000` | mips 1..5 individual: `0x20000, 0x8000, 0x2000, 0x2000, 0x2000`; packed tail mips 6..10 at `0xAE000` (`0x2000`) |
| `...\TEAMOBJECTS.XPR` | DXT1 (`0x52`) | 512×512 | 10 (0..9) | `0x30000` | `0x20` → `0x20000` | mips 1..4: `0x8000, 0x2000, 0x2000, 0x2000`; packed tail mips 5..9 at `0x2E000` |
| `SPRINT\FORD\99\99_NUMBERBIG.XPR` | DXT3 (`0x53`) | 256×256 | 1 (0) | `0x10000` | — | single level, `mip_max_level=0` |
| `SPRINT\FORD\99\99_NUMBERSMALL.XPR` | DXT3 (`0x53`) | 64×64 | 1 (0) | `0x4000` | — | single level, 32-block tile pitch (0x4000 extent) |
| `99_COT_MAPNUMBER.XPR` | DXT3 (`0x53`) | 32×32 | 1 (0) | `0x4000` | — | single level, 32-block tile pitch |
| `SPRINT\FORD\99\99_DRIVERPHOTO.DDS` | DDS DXT5 | 256×256 | 1 | 128+65536 = 65,664 B | — | plain little-endian DDS in `swappables.ast` |

Decoding the original `PAINT_COL.XPR` with `xpr_mip.py` yields coherent images for every level
(MAE vs. downscaled previous mip: 2.27, 3.20, 4.48, 6.39, 9.19, 12.24, 11.45, 6.53, 1.69, 1.25
for mips 1..10); `TEAMOBJECTS.XPR` similarly passes all 10 levels.

### 1.3 Re-encode verification (no leftover NASCAR pixels)

The generated McQueen `PAINT_COL.XPR` keeps the exact template header and 720,992-byte file size
and decodes cleanly for all 11 mips. Comparing each generated mip against the original
`99-01\PAINT_COL.XPR` mip 0..3:

| Mip | Size | MAE vs original NASCAR mip | MAE vs expected McQueen downscale |
| ---: | --- | ---: | ---: |
| 0 | 1024×1024 | 57.10 | 1.72 |
| 1 | 512×512 | 56.70 | 2.43 |
| 2 | 256×256 | 56.22 | 3.41 |
| 3 | 128×128 | 55.29 | 4.88 |

`xpr_mip.py verify` passes (`all_mips_ok=True`) and `out_TEAMOBJECTS`/number outputs have large
MAE vs original too (TEAMOBJECTS 23.8–25.8 across mips 0..3; numbers 96–116, single-level).
The CLI also supports decoding individual mip PNGs for visual inspection:

```powershell
python tools/convert/xpr_mip.py info work\poc_mcqueen\orig_99_01_PAINT_COL.XPR
python tools/convert/xpr_mip.py decode work\poc_mcqueen\out_paint.xpr work\poc_mcqueen\out_paint --mips 0,1,2,3
python tools/convert/xpr_mip.py verify work\poc_mcqueen\out_paint.xpr
python tools/convert/xpr_mip.py encode in.png template.xpr out.xpr --verify
```

---

## 2. ISO extraction (`tools/convert/iso_extract.py`)

* Opens the ISO strictly read-only (`rb`).
* Auto-detects the XDVDFS partition base by checking known Xbox 360 offsets
  (`0`, `0x2080000`, `0xFD90000`, `0x18300000`) for `MICROSOFT*XBOX*MEDIA` at `base+0x10000`,
  with a chunked full-image scan fallback. NASCAR 09 (Europe).iso detects `0xFD90000`.
* Walks the root directory tree and extracts the 7 required root files with an 8 MiB stream
  copy (~450 MiB/s in testing): `default.xex`, `storages.ast`, `qkl_boot.ast`,
  `qkl_fe2ig.ast`, `qkl_interface.ast`, `qkl_misc.ast`, `qkl_stream.ast`.
* Skips files already present with the expected size (unless `--force`); re-extracts on size
  mismatch; writes to `.part` then atomically renames.
* Verifies `default.xex` SHA-256 =
  `0FBB43E48872BA4E3406363C35DE973CFA8BE451B5212647520C55AE607846C5` (and verifies an
  already-extracted copy when skipped). Tested: first run extracted all 7; second run skipped
  all 7 with hash verification.

```powershell
python tools/convert/iso_extract.py --iso "D:\Games\NASCAR09-NOBK-Online\Game\NASCAR 09 (Europe).iso" --out work\poc_mcqueen\iso
python tools/convert/iso_extract.py --iso "D:\Games\NASCAR09-NOBK-Online\Game\NASCAR 09 (Europe).iso" --list
```

---

## 3. NR2003 `.cup.car` → NASCAR 09 slot converter (`tools/convert/car_to_n09.py`)

Default target slot: `FORD/99` (`SPRINT\FORD\99`). Configure with `--slot MFR/CAR` (e.g.
`--slot CHEVY/24`); slot folder paths are kept unchanged so online driver keys stay valid.

| Asset | Conversion |
| --- | --- |
| `PAINT_COL.XPR` (both `99-01` and `99-02` scheme entries) | `mcq.cup.car` CTEX atlas is 4096×2048 DXT1 (paint panels/left + windshield eyes/right-top + rim). Pillow Lanczos resizes it to the template-exact **1024×1024** and re-encodes DXT1 with **all 11 mips** via `encode_xpr_with_mips`. Squashing 2:1→1:1 preserves normalized `[0,1]×[0,1]` UVs, so a custom RSF that reuses the CTEX UVs needs **zero UV changes**. (A 2048×1024 XPR2 is not used because the template-exact 1024×1024 layout is proven within the Xbox 360 allocator/template header.) |
| `TEAMOBJECTS.XPR` (both schemes) | Decoded `99-01\TEAMOBJECTS.XPR` (512×512 DXT1, 10 mips): it is the Office Depot #99 crew/pit atlas (red/black crew suits, pit box, gloves, fuel cans, 99s). Re-skinned to Rust-eze: red panels mapped to `(220,20,20)` with shading, bright white lettering/logos recoloured to `(255,210,0)` and white lettering sitting on red panels erased to local red; clean `RUST-EZE 95` / `95` branding added; full 10-level mip chain re-encoded. |
| `DRIVERPHOTO.DDS` (in `swappables.ast`) | 256×256 portrait composed from the CTEX windshield eyes crop (`x 0.651..0.844 w`, `y 0.054..0.440 h` square around both eyes) with a yellow-bordered frame, `RUST-EZE` top badge and `95` bottom-right badge; encoded as standard DXT5 DDS using the template's exact 128-byte header → **65,664 bytes**. |
| `NUMBERBIG.XPR` (256×256 DXT3) | Bold italic `95`, Rust-eze yellow fill `(255,210,0)` with red stroke `(220,20,20)` and transparent background; template format/header/size 65,632 B preserved, 1 level as in template. |
| `NUMBERSMALL.XPR` (64×64 DXT3) | Same `95` graphic downscaled; 16,480 B preserved, 1 level. |
| `MAPNUMBER.XPR` (32×32 DXT3, `99_COT_MAPNUMBER.XPR`) | Same `95` graphic downscaled; 16,480 B preserved, 1 level. `.VEH` keeps `MapNumberGraphic=99_COT_mapnumber` so the existing slot entry resolves. |
| `.VEH` (`SPRINT\FORD\99\99.VEH`) | `Driver="McQueen, Lightning"`, `Number=95`, `Color=(220,20,20)`, `Team="Rust-eze"`; same path and `Classes="NASCAR, Sprint, Ford, TVFavorite"` kept. |
| `.ALT` (`99-01\01.ALT` and `99-02\02.ALT`) | `Color=(220,20,20)`, `SecColor=(255,210,0)`, `Sponsor=""` preserved. |

Standalone usage (templates read from ISO or `--extracted-dir`):

```powershell
python tools/convert/car_to_n09.py \
  --zip "C:\Users\msbas\Desktop\Piston Cup 2006 + patcher by racerspeed22\PCRS2006.zip" \
  --car mcq --slot FORD/99 \
  --iso "D:\Games\NASCAR09-NOBK-Online\Game\NASCAR 09 (Europe).iso" \
  --out work\poc_mcqueen\car_assets
```

Output bundle layout: `vehicles/`, `swappables/`, `sprint/`, `mapnumbers/` mirroring the
nested archive names, plus `manifest.json`.

---

## 4. End-to-end PoC builder (`tools/convert/build_poc_mcqueen.py`)

### 4.1 Nested BGFA1.05 repacking chain

```
qkl_boot.ast (stored nested entries)
├── vehicles.ast        -> replace SPRINT\FORD\99\99.VEH + both .ALT files
└── swappables.ast      -> replace 99_DRIVERPHOTO.DDS + 99_NUMBERBIG.XPR

qkl_fe2ig.ast (paint.ast stored; ford_exterior.rsf zlib)
├── paint.ast (stored nested entries)
│   ├── SPRINT.AST      -> replace 99-01/99-02 PAINT_COL + TEAMOBJECTS, 99_NUMBERSMALL
│   └── MAPNUMBERS.AST  -> replace 99_COT_MAPNUMBER.XPR
└── sprint\ford\ford_exterior.rsf  (only when --rsf provided; injected into qkl_fe2ig.ast)
```

* **Findings from inspection:** `qkl_boot.ast` contains **no** `ford_exterior.rsf`; its only
  exterior RSFs are three showroom copies of `chevy_exterior.rsf`
  (`sprint\chevy\chevy_exterior.rsf`, `nationwide\...`, `craftsman\...`). The Sprint Ford body
  lives in `qkl_fe2ig.ast` entry 335 (`sprint\ford\ford_exterior.rsf`, 699,056 B, zlib), which
  `--rsf` replaces. Without `--rsf` the vanilla Ford exterior remains (livery/roster/number test).
* **Streaming repacker (`repack_archive_to_file`)**: implements the BGFA1.05 layout directly
  (reusing `bgfa.BGFAArchive`/`HeaderConfig` for parsing). Untouched payloads are copied raw
  in 8 MiB chunks (no decompress/recompress); replaced compressed entries are zlib-deflated and
  stored entries written verbatim; directory fields (flag/type/hash/name) are preserved while
  offsets, zsizes and deltas are recomputed with the archive's alignment shift. Output is
  written to `.tmp` and atomically renamed.
* **Field-width validation before writing**: `off_w` (offset / `1<<align_shift`), `zsize_w`
  and `delta_w` are checked for every entry and the max offset/zsize/delta against the header
  limits; overflow raises `FieldWidthError` before any file is replaced.

Measured field-width usage from the test build (`work/poc_mcqueen/build_work/build_report.json`):

| Archive | Entries | `off_w` / max offset (used / limit) | `zsize_w` / max zsize | `delta_w` / max delta | Verification |
| --- | ---: | --- | --- | --- | --- |
| `vehicles.ast` | 311 | 2 B: `0x1EA68` / `0x7FFF8` | 2 B: 680 | 2 B: 724 | **full**: 311/311 payloads compared |
| `swappables.ast` | 444 | 3 B: `0x4FACD8` / `0x7FFFFF8` | 3 B: 78,161 | 3 B: 329,974 | **full**: 444/444 payloads compared |
| `SPRINT.AST` | 208 | 3 B: `0x1546DC8` / `0x7FFFFF8` | 3 B: 414,812 | 3 B: 621,540 | **full**: 208/208 payloads compared |
| `MAPNUMBERS.AST` | 153 | 2 B: `0x1DCA0` / `0x7FFF8` | 2 B: 872 | 2 B: 15,929 | **full**: 153/153 payloads compared |
| `paint.ast` | 5 | 3 B: `0x1F385A8` / `0x7FFFFF8` | 4 B: 22,317,364 | 0 B (stored) | **full**: 5/5 payloads compared |
| `qkl_boot.ast` | 4,286 | 3 B: `0xB101AF0` / `0xFFFFFF0` (~186 MB / 256 MB) | 4 B: 21,936,852 | 3 B: 4,190,237 | replaced payloads + 11 raw untouched samples incl. largest |
| `qkl_fe2ig.ast` | 1,502 | 4 B: `0x8BE9C3C0` / `0xFFFFFFFF0` (~2.35 GB / 64 GB) | 4 B: 198,247,808 | 3 B: 1,046,531 | replaced payloads + 11 raw untouched samples incl. largest |

All small nested archives are fully decompressed/compared entry-by-entry **before** the 2.3 GB
`qkl_fe2ig.ast` is touched; `qkl_boot.ast` is also repacked/verified first. The builder
reports zero BGFA errors and `BUILD OK` in ~17 s (first run incl. extraction) / ~6 s with
`--extracted-dir`. The BGFA header checksum at `0x08` is preserved (not validated in tests).

### 4.2 Untouched files

`default.xex`, `storages.ast`, `qkl_interface.ast`, `qkl_misc.ast` and `qkl_stream.ast` are
**hardlinked** into `--out-dir` (falling back to `shutil.copy2` if cross-volume/unsupported),
so a same-volume modded folder adds only the modified `qkl_boot.ast` (~186 MB) and
`qkl_fe2ig.ast` (~2.35 GB). Output `default.xex` SHA-256 is re-verified.

### 4.3 Usage

```powershell
# Full pipeline from the read-only ISO + PCRS2006.zip
python tools/convert/build_poc_mcqueen.py \
  --iso "D:\Games\NASCAR09-NOBK-Online\Game\NASCAR 09 (Europe).iso" \
  --zip "C:\Users\msbas\Desktop\Piston Cup 2006 + patcher by racerspeed22\PCRS2006.zip" \
  --out-dir work\poc_mcqueen\build --slot FORD/99

# With a converted McQueen exterior RSF injected into qkl_fe2ig.ast
python tools/convert/build_poc_mcqueen.py \
  --extracted-dir work\poc_mcqueen\build_work\iso \
  --zip "C:\Users\msbas\Desktop\Piston Cup 2006 + patcher by racerspeed22\PCRS2006.zip" \
  --out-dir work\poc_mcqueen\build_rsf --slot FORD/99 \
  --rsf path\to\ford_exterior.rsf
```

An `--rsf` injection test using the vanilla `ford_exterior.rsf` as a placeholder passed both
replaced-entry verification (`sprint\ford\ford_exterior.rsf`, 699,056 B) and report generation;
the real converted RSF can be supplied later via `--rsf`.

Post-build verification read back the built `qkl_boot.ast` / `qkl_fe2ig.ast` nested chain and
confirmed:
* `SPRINT\FORD\99\99.VEH`: `Number=95`, `Driver="McQueen, Lightning"`, `Color=(220,20,20)`,
  `Classes="NASCAR, Sprint, Ford, TVFavorite"`, `MapNumberGraphic=99_COT_mapnumber`.
* Both `.ALT`: `Color=(220,20,20)`, `SecColor=(255,210,0)`.
* Built `PAINT_COL.XPR` (720,992 B) decodes 11 mips coherently; mips 0..3 differ from the
  original Office Depot mips by MAE 57.1 / 56.7 / 56.2 / 55.3 (no leftover NASCAR pixels).
* Built `TEAMOBJECTS.XPR` (196,704 B) decodes 10 mips coherently; `DRIVERPHOTO.DDS` is
  exactly 65,664 B; `NUMBERBIG`/`NUMBERSMALL`/`MAPNUMBER` decode as transparent-background
  red/yellow `95` at 256/64/32 px.

---

## 5. Safe reversible mode switcher (`tools/switch_game_mode.ps1`)

Modes: `-Mode Status` (default), `-Mode Modded`, `-Mode Vanilla`.

* **NOBK game-file lookup:** `D:\Games\NASCAR09-NOBK-Online\nascar09.toml` currently has no
  game-path key (only UI/render settings); `run.log` shows the game auto-detects
  `Game\NASCAR 09 (Europe).iso` (or extracted `default.xex` + `.ast` files in `Game\`, per
  `Game\PUT_YOUR_GAME_FILES_HERE.txt`). The script therefore defaults to `<Root>\Game`; if
  `nascar09.toml` later contains `game_dir` / `nascar_game_path` / `nascar_game_dir` /
  `game_path` / `nascar_game_files`, it is honoured read-only.
* **Modded mode:** validates `Game_Modded` has all 7 required files and `default.xex` matches
  the expected SHA-256; refuses if unknown conflicting files exist in `Game`; **moves** (same
  volume rename) the untouched ISO from `Game` to `Game_Vanilla_ISO` (verifying size before/after,
  never copying-over/deleting/overwriting an ISO); then creates hardlinks (copy fallback) from
  `Game_Modded` into `Game` for the 7 files and writes
  `Game\.pistoncup_mod_manifest.json`. On failure it rolls back created links and the ISO move.
* **Vanilla mode:** refuses to remove anything if no ISO exists anywhere; restores (moves) the
  ISO from `Game_Vanilla_ISO` back to `Game` first, verifying size and never overwriting an
  existing `.iso`; then removes only manifest-listed non-ISO files from `Game`, deletes the
  manifest, and verifies no modded files remain. Unmanaged files are never touched.
* Safety checks: both-locations ISO ambiguity → error; other `.iso` files in `Game` → error;
  manifest entries validated to be plain required-file names (no separators, no `.iso`);
  `GameDir == ModdedDir` → error; snapshot/rollback on partial link failure.

Tested in a sandbox (`work/poc_mcqueen/switch_test`) with a dummy ISO and the real built
`Game_Modded`: `Status` → Vanilla; `Modded` parked the ISO untouched and hardlinked all 7
files; `Vanilla` restored the ISO byte-identically and removed only the 7 links/manifest;
a conflict with an unmanaged `default.xex` aborted Modded mode with the ISO automatically moved
back and the user file preserved; a sandbox `nascar09.toml` `game_dir = "MyGame"` was honoured.
`Status` against the live `D:\Games\NASCAR09-NOBK-Online` was run read-only and correctly
reported Vanilla mode with `Game_Modded` not yet present.

Recommended workflow once a modded build exists:

```powershell
# Build directly into the modded folder expected by the switcher (or pass -ModdedDir)
python tools/convert/build_poc_mcqueen.py --iso "D:\Games\...\NASCAR 09 (Europe).iso" `
  --zip "C:\...\PCRS2006.zip" --out-dir "D:\Games\NASCAR09-NOBK-Online\Game_Modded" --slot FORD/99
.\tools\switch_game_mode.ps1 -Mode Modded
.\tools\switch_game_mode.ps1 -Mode Status
.\tools\switch_game_mode.ps1 -Mode Vanilla
```

---

## 6. Test artifacts & reproduction

All under `work/poc_mcqueen/` (git-ignored):

* `build_work/iso/` — extracted 7 root files from the read-only ISO (default.xex hash verified).
* `build_work/repack/` — verified intermediate `vehicles.ast`, `swappables.ast`, `SPRINT.AST`,
  `MAPNUMBERS.AST`, `paint.ast`, `qkl_boot.ast`; `build_work/car_assets/` — generated slot asset
  bundle + manifest; `build_work/build_report.json` — field-width usage and verification report.
* `build/` — complete modded game directory (livery/roster/numbers PoC without RSF, hardlinked
  untouched archives); `build_rsf/` — same with `--rsf` injection test.
* `switch_test/` — safe switch sandbox.

Known scope limits: `xpr_mip.py` targets 2D `TX2D` textures (the shipped car paint/number
assets) and does not implement 3D `TX3D`/cube maps (still available via Phase-1 `xpr.py`);
`build_poc_mcqueen.py` does not modify the `qkl_boot.ast` Chevy showroom RSF; DDS output is a
standard PC/Xbox-compatible 128-byte-header DDS matching the shipped `DRIVERPHOTO.DDS`; the
optional McQueen exterior mesh conversion is produced separately and injected via `--rsf`.
