# Adding Lightning McQueen #95 as a Brand-New Driver (BGFA1.05 Entry Addition Experiments)

This document covers `tools/convert/build_add_driver.py`, which adds Lightning McQueen `#95`
as a **brand-new 62nd Sprint Cup driver** without touching Carl Edwards `#99` or any of the
other 61 existing drivers, and prepares **Experiment 2**: a brand-new 5th manufacturer
`MCQUEEN` with its own `sprint\mcqueen\mcqueen_exterior.rsf` so the four vanilla manufacturer
bodies (`chevy`, `ford`, `dodge`, `toyota`) stay 100% untouched.

It builds on the Phase 2 pipeline ([mcqueen_poc_pipeline.md](mcqueen_poc_pipeline.md)) and
imports the existing read-only tools:

* `tools/nascar09/bgfa.py` – BGFA1.05 reader/data model
* `tools/convert/car_to_n09.py` – McQueen asset generation (`make_veh`, `make_paint_col`,
  `make_teamobjects`, `make_driverphoto`, `make_number_xpr`, `make_alt`, template resolution)
* `tools/convert/build_poc_mcqueen.py` – `fnv1a64`, `load_root_archive`, `link_or_copy`,
  streaming/verify patterns
* `tools/convert/xpr_mip.py` – mipmap-complete XPR2 / DXT5 DDS encoders

Inputs are read-only:

* `D:\Games\NASCAR09-NOBK-Online\Game_Extracted_Vanilla\` (already extracted root files)
* `C:\Users\msbas\Desktop\Piston Cup 2006 + patcher by racerspeed22\PCRS2006.zip`
* `--rsf` (e.g. `C:\Users\msbas\.t3\projects\mods\work\poc_mcqueen\mcqueen_ford_exterior.rsf`)

Test outputs go under the git-ignored `work/add_driver_test/`; the live game folders
(`Game\`, `Game_Modded\`) are never touched.

---

## 1. True BGFA1.05 entry addition (`repack_archive_with_additions`)

`bgfa.repack_archive` only replaces payloads and keeps the TOC count/order. The new
`repack_archive_with_additions()` in `tools/convert/build_add_driver.py` rebuilds the
archive with a larger TOC and/or replaced payloads, streaming untouched payloads verbatim
so the 2.3 GB `qkl_fe2ig.ast` stays memory-efficient.

### 1.1 Header audit and updates

BGFA1.05 header (64 bytes) fields were audited across `vehicles.ast`, `swappables.ast`,
`SPRINT.AST`, `MAPNUMBERS.AST`, `paint.ast`, `qkl_boot.ast` and `qkl_fe2ig.ast`:

| Offset | Size | Field | Depends on count / TOC? | Action |
| --- | --- | --- | --- | --- |
| `0x00` | 8 | magic `BGFA1.05` | no | preserved |
| `0x08` | 4 | opaque archive checksum / build id | tested against CRC32/Adler of header/dir/payload — no match; existing repacker also preserves it and the game accepts it | **preserved unchanged** |
| `0x0c` | 4 (`uint32`) | **entry count** | **yes** | **updated to `src.count + len(additions)`** |
| `0x10` | 4 | `0x40` (header/prelude base constant) | no (always `0x40` in all 7 archives) | preserved |
| `0x14` | 4 | `0` (reserved) | no | preserved |
| `0x18` | 8 (`uint64`) | **`toc_size` = prelude + TOC bytes** | **yes** — equals `len(src.prelude) + count * stride` (`dir_end - 0x40`) in all 7 archives | **updated to `len(prelude) + new_count * stride`** |
| `0x20` | 16 | descriptor/field-width config (`HeaderConfig`) | no | preserved |
| `0x30` | 16 | zero trailer | no | preserved |

The prelude (type-id table at `0x40`) and `stride = desc_size + name_size` are unchanged by
entry addition. The repacker packs both updated fields with `struct.pack_into`:

```python
header = bytearray(src.header_raw)
struct.pack_into("<I", header, 0x0C, new_count)
struct.pack_into("<Q", header, 0x18, len(src.prelude) + new_count * src.stride)
```

`verify_added_archive()` reconstructs the expected 64-byte header from the source header and
asserts **byte-for-byte equality**, so any accidental change to checksum/config/trailer/type
table is caught.

### 1.2 Added-entry rules

Each addition is an `Addition(new_name, data, template_name)`. For each one the repacker:

1. Looks up the sibling template entry by name (case-insensitive) and copies its `flag`
   (`0x10` stored / `0x11` zlib) and `type_index` byte.
2. Computes `hash8 = struct.pack("<Q", fnv1a64(new_name))` (FNV-1a-64 of uppercased name,
   matching every existing entry).
3. Builds `name_raw` as latin-1 name + NUL padding to `len(template.name_raw)` (the fixed
   `name_size` field; rejects names that don't leave a NUL terminator).
4. Compresses with zlib when `flag & 1` (`0x11`), sets `zsize = len(comp)` and
   `delta = len(data) - len(comp)`; stored entries use `zsize = len(data)`, `delta = 0`.
5. Rejects duplicate names/hashes, checks `zsize_w`, `delta_w` and `off_w` limits *before*
   writing anything (including the maximum payload offset).
6. Re-sorts the **entire** TOC ascending by uint64 `hash8` **iff the source archive was
   hash-sorted**; otherwise existing order is kept and additions are appended.

All four nested archives (`vehicles.ast`, `swappables.ast`, `SPRINT.AST`,
`MAPNUMBERS.AST`) plus `paint.ast` are strictly hash-sorted in vanilla data, so additions
are inserted into sorted position. The two root archives `qkl_boot.ast` and `qkl_fe2ig.ast`
are **not** hash-sorted in vanilla data, so they keep original order (Experiment 2's
`mcqueen_exterior.rsf` is appended to `qkl_fe2ig.ast`).

### 1.3 Verification (`verify_added_archive`)

`verify_added_archive()` re-parses the output with `bgfa.BGFAArchive` and checks:

* header `count` @0x0c and `toc_size` @0x18 exactly match the expected new values, and every
  other header byte is unchanged; config, type-id prelude, directory start and stride match;
* hash sort order is preserved when the source was hash-sorted (and existing order preserved
  when not); no duplicate hashes/names;
* every entry is aligned to `1 << align_shift` and in-bounds;
* every added entry resolves by name and hash, has the template's `flag`/`type_index` and
  decompresses to the exact expected bytes;
* every existing entry still resolves, keeps flag/type/hash/`name_raw`, replacements
  decompress to exact expected bytes, and untouched entries keep `zsize`/`delta`;
* untouched entries are **fully decompressed and compared** (`full=True`) on the small nested
  archives (`vehicles.ast`, `swappables.ast`, `SPRINT.AST`, `MAPNUMBERS.AST`, `paint.ast`);
* on large archives (`qkl_boot.ast`, `qkl_fe2ig.ast`, `full=False`) untouched entries are
  checked by chunked raw-byte equality on first/last/largest entries plus explicit vanilla
  RSF names, and a spread sample of entries is fully decompressed and compared.

---

## 2. Per-manufacturer asset audit for Experiment 2

All per-manufacturer references found in the vanilla archives:

| Archive | Per-manufacturer entries | Used by Exp 2? |
| --- | --- | --- |
| `qkl_boot.ast!vehicles.ast` | `SPRINT\<MFR>\<car>\<car>.VEH`, `SPRINT\<MFR>\<car>\<car>-<scheme>\<scheme>.ALT` (plus Nationwide/Craftsman; `SPRINT\<MFR>\CREATE\CREATE1.VEH` only for CHEVY) | Yes – adds MCQUEEN `95.VEH` + `95-01\01.ALT` only |
| `qkl_boot.ast!swappables.ast` | `SPRINT\<MFR>\<car>\<car>_DRIVERPHOTO.DDS`, `SPRINT\<MFR>\<car>\<car>_NUMBERBIG.XPR`, **`SPRINT\<MFR>\<MFR>_LOGOBIG.XPR`**, **`SPRINT\<MFR>\<MFR>_LOGOSMALL.DDS`** (also Nationwide/Craftsman copies) | Yes – adds MCQUEEN driver photo, number big, and both manufacturer logos |
| `paint.ast!SPRINT.AST` | `SPRINT\<MFR>\<car>\<car>_NUMBERSMALL.XPR`, `SPRINT\<MFR>\<car>\<car>-<scheme>\PAINT_COL.XPR`, `...\TEAMOBJECTS.XPR`; also `SPRINT\<MFR>\CREATE\PLACEHOLDER\PAINT_COL.XPR` (Create-A-Car placeholder) | Yes for the 3 driver/scheme entries; **placeholder not added** (keeps `SPRINT.AST` at +3 / 211; Create-A-Car UI only) |
| `paint.ast!MAPNUMBERS.AST` | `<num>_COT_MAPNUMBER.XPR`, `<num>_CRAFTSMAN_MAPNUMBER.XPR`, `<num>_NATIONAL_MAPNUMBER.XPR` | Yes – adds `95_COT_MAPNUMBER.XPR` |
| `qkl_fe2ig.ast` (root) | `sprint\<mfr>\<mfr>_exterior.rsf`, `nationwide\<mfr>\<mfr>_exterior.rsf`, `craftsman\<mfr>\<mfr>_exterior.rsf`; also loose car texture overrides such as `sprint\ford\99\99-02\teamobjects.xpr` and `sprint\chevy\24\24-01\paint_col.xpr` | Yes for `sprint\mcqueen\mcqueen_exterior.rsf` **addition** only; all four vanilla `sprint\*\<mfr>_exterior.rsf` remain byte-identical |
| `qkl_boot.ast` (root, Create-A-Car UI) | `decals-national-<mfr>-{with,without}.xpr`, `decals-nextel-<mfr>-{with,without}.xpr`, `paint-chevy.xpr`, and `CREATEACAR.GDB` `Manufacturers { Chevy, Dodge, Ford, Toyota }` | **Not modified** in Exp 2 (Create-A-Car UI, not driver roster). Optional follow-up if MCQUEEN must appear in the Create-A-Car manufacturer list |

Notable findings:

* In `qkl_fe2ig.ast`, `swappables.ast`, `SPRINT.AST` and `MAPNUMBERS.AST`, the vanilla
  archives carry the car's main assets in the nested archives; the few loose
  `sprint\<mfr>\<car>\...` XPR entries at the end of `qkl_fe2ig.ast` are overrides for a
  couple of cars. Consistent with Phase 2, Experiment 1/2 update `paint.ast!SPRINT.AST` and
  `paint.ast!MAPNUMBERS.AST`.
* Experiment 2 intentionally does not add `SPRINT\MCQUEEN\CREATE\PLACEHOLDER\PAINT_COL.XPR`
  or edit `CREATEACAR.GDB`, so expected `SPRINT.AST` count stays 211 and all non-MCQUEEN
  content stays untouched.

---

## 3. Experiments

### 3.1 Experiment 1 — 62nd driver on FORD (`--experiment 1`)

All existing `SPRINT\FORD\99\*` entries (Carl Edwards) and all other 61 drivers remain
untouched. New entries are added under `SPRINT\FORD\95\`:

| Archive | New entry | Template copied (flag/type/name width) | Payload |
| --- | --- | --- | --- |
| `vehicles.ast` | `SPRINT\FORD\95\95.VEH` | `SPRINT\FORD\99\99.VEH` (`flag=0x11`, `type=1`) | `Number=95`, `Driver="Lightning, McQueen"`, `Team="Rust-eze"`, `MapNumberGraphic=95_COT_mapnumber`, `Classes="NASCAR, Sprint, Ford, TVFavorite"`, CRLF only |
| `vehicles.ast` | `SPRINT\FORD\95\95-01\01.ALT` | `SPRINT\FORD\99\99-01\01.ALT` (`flag=0x11`, `type=0`) | `Color=(220,20,20)`, `SecColor=(255,210,0)`, `Sponsor=""` |
| `swappables.ast` | `SPRINT\FORD\95\95_DRIVERPHOTO.DDS` | `SPRINT\FORD\99\99_DRIVERPHOTO.DDS` (`flag=0x11`, `type=1`) | 256×256 DXT5 portrait (65,664 B) |
| `swappables.ast` | `SPRINT\FORD\95\95_NUMBERBIG.XPR` | `SPRINT\FORD\99\99_NUMBERBIG.XPR` (`flag=0x11`, `type=0`) | 256×256 DXT3 "95" (65,632 B) |
| `paint.ast!SPRINT.AST` | `SPRINT\FORD\95\95-01\PAINT_COL.XPR` | `SPRINT\FORD\99\99-01\PAINT_COL.XPR` (`flag=0x11`, no type byte) | 1024×1024 DXT1 all 11 mips (720,992 B) |
| `paint.ast!SPRINT.AST` | `SPRINT\FORD\95\95-01\TEAMOBJECTS.XPR` | `SPRINT\FORD\99\99-01\TEAMOBJECTS.XPR` | 512×512 DXT1 all mips (196,704 B) |
| `paint.ast!SPRINT.AST` | `SPRINT\FORD\95\95_NUMBERSMALL.XPR` | `SPRINT\FORD\99\99_NUMBERSMALL.XPR` | 64×64 DXT3 "95" (16,480 B) |
| `paint.ast!MAPNUMBERS.AST` | `95_COT_MAPNUMBER.XPR` | `99_COT_MAPNUMBER.XPR` | 32×32 DXT3 "95" (16,480 B) |

`paint.ast`, `qkl_boot.ast` and `qkl_fe2ig.ast` are rebuilt by replacing only the nested
archive entries (`SPRINT.AST`, `MAPNUMBERS.AST`, `vehicles.ast`, `swappables.ast`,
`paint.ast`). If `--rsf` is supplied, `sprint\ford\ford_exterior.rsf` in `qkl_fe2ig.ast` is
replaced (Phase 2 behaviour); otherwise the vanilla Ford body is untouched. `qkl_fe2ig.ast`
keeps 1,502 entries.

### 3.2 Experiment 2 — New 5th manufacturer `MCQUEEN` (`--experiment 2`)

All 61 existing drivers and all four vanilla `chevy`/`ford`/`dodge`/`toyota`
exterior RSFs stay 100% untouched. New entries under `SPRINT\MCQUEEN\`:

| Archive | New entry | Template copied | Payload |
| --- | --- | --- | --- |
| `vehicles.ast` | `SPRINT\MCQUEEN\95\95.VEH` | `SPRINT\FORD\99\99.VEH` | Same as Exp 1 but `Classes="NASCAR, Sprint, McQueen, TVFavorite"` |
| `vehicles.ast` | `SPRINT\MCQUEEN\95\95-01\01.ALT` | `SPRINT\FORD\99\99-01\01.ALT` | Same as Exp 1 |
| `swappables.ast` | `SPRINT\MCQUEEN\95\95_DRIVERPHOTO.DDS` | `SPRINT\FORD\99\99_DRIVERPHOTO.DDS` | Same portrait |
| `swappables.ast` | `SPRINT\MCQUEEN\95\95_NUMBERBIG.XPR` | `SPRINT\FORD\99\99_NUMBERBIG.XPR` | Same "95" |
| `swappables.ast` | `SPRINT\MCQUEEN\MCQUEEN_LOGOBIG.XPR` | `SPRINT\FORD\FORD_LOGOBIG.XPR` (`flag=0x11`, `type=0`) | Generated MCQUEEN/95 XPR in Ford logo template layout (65,632 B) |
| `swappables.ast` | `SPRINT\MCQUEEN\MCQUEEN_LOGOSMALL.DDS` | `SPRINT\FORD\FORD_LOGOSMALL.DDS` (`flag=0x11`, `type=1`) | Generated 128×64 DXT5 DDS in template layout (8,320 B) |
| `paint.ast!SPRINT.AST` | `SPRINT\MCQUEEN\95\95-01\PAINT_COL.XPR` | `SPRINT\FORD\99\99-01\PAINT_COL.XPR` | Same livery (720,992 B) |
| `paint.ast!SPRINT.AST` | `SPRINT\MCQUEEN\95\95-01\TEAMOBJECTS.XPR` | `SPRINT\FORD\99\99-01\TEAMOBJECTS.XPR` | Same crew/pit skin |
| `paint.ast!SPRINT.AST` | `SPRINT\MCQUEEN\95\95_NUMBERSMALL.XPR` | `SPRINT\FORD\99\99_NUMBERSMALL.XPR` | Same small "95" |
| `paint.ast!MAPNUMBERS.AST` | `95_COT_MAPNUMBER.XPR` | `99_COT_MAPNUMBER.XPR` | Same map number |
| `qkl_fe2ig.ast` | **`sprint\mcqueen\mcqueen_exterior.rsf`** (new) | `sprint\ford\ford_exterior.rsf` (`flag=0x11`, `type=4`) | `--rsf` bytes (869,760 B tested); if `--rsf` omitted, falls back to vanilla Ford RSF payload with a warning |

`qkl_fe2ig.ast` grows from 1,502 to 1,503 entries; the newly added RSF entry was compressed
from 869,760 B to 264,078 B (`delta = 605,682`) in testing. The four vanilla entries
`sprint\chevy\chevy_exterior.rsf`, `sprint\dodge\dodge_exterior.rsf`,
`sprint\ford\ford_exterior.rsf`, `sprint\toyota\toyota_exterior.rsf` were explicitly
raw-compared against the vanilla source and are byte-identical.

---

## 4. Usage

```powershell
# Experiment 1: add 62nd driver under FORD/95, replacing Ford body with McQueen RSF
python tools/convert/build_add_driver.py --experiment 1 `
    --extracted-dir "D:\Games\NASCAR09-NOBK-Online\Game_Extracted_Vanilla" `
    --rsf "C:\Users\msbas\.t3\projects\mods\work\poc_mcqueen\mcqueen_ford_exterior.rsf" `
    --out-dir work/add_driver_test/exp1

# Experiment 2: add new MCQUEEN manufacturer + its own brand-new exterior RSF
python tools/convert/build_add_driver.py --experiment 2 `
    --extracted-dir "D:\Games\NASCAR09-NOBK-Online\Game_Extracted_Vanilla" `
    --rsf "C:\Users\msbas\.t3\projects\mods\work\poc_mcqueen\mcqueen_ford_exterior.rsf" `
    --out-dir work/add_driver_test/exp2
```

Optional flags: `--zip` / `--car` (default `PCRS2006.zip` / `mcq.cup.car`), `--work-dir`
(default `<out-dir>_work`), and omitting `--rsf` (Exp 1: keeps vanilla Ford RSF; Exp 2:
adds `mcqueen_exterior.rsf` with vanilla Ford RSF payload + warning).

Each run builds the complete modded game folder in `--out-dir` (`qkl_boot.ast`,
`qkl_fe2ig.ast`, and hardlinked/copied untouched `default.xex`, `storages.ast`,
`qkl_interface.ast`, `qkl_misc.ast`, `qkl_stream.ast`), stores intermediate archives and
`build_report.json` in `--work-dir`, and refuses to write into the source directory.

---

## 5. Verification results (vanilla source, tested locally)

### 5.1 Entry counts

| Archive | Vanilla | Exp 1 | Exp 2 | Expected? |
| --- | ---: | ---: | ---: | --- |
| `vehicles.ast` | 311 | 313 (+2) | 313 (+2) | yes |
| `swappables.ast` | 444 | 446 (+2) | 448 (+4) | yes |
| `SPRINT.AST` | 208 | 211 (+3) | 211 (+3) | yes |
| `MAPNUMBERS.AST` | 153 | 154 (+1) | 154 (+1) | yes |
| `paint.ast` | 5 | 5 | 5 | yes |
| `qkl_boot.ast` | 4286 | 4286 | 4286 | yes |
| `qkl_fe2ig.ast` | 1502 | 1502 | 1503 (+1) | yes |

### 5.2 BGFA header updates observed

| Archive | `count` (0x0c) | `toc_size` uint64 (0x18) | Hash-sorted? | field widths (`off_w/zsize_w/delta_w`, align) | max offset used (Exp 2) |
| --- | --- | --- | --- | --- | --- |
| `vehicles.ast` | 311 → 313 | 35773 (0x8bbd) → 36003 (0x8ca3) | yes → re-sorted | 2/2/2, align 8 | 0x1ed98 (limit 0x7fff8) |
| `swappables.ast` | 444 → 446 / 448 | 52400 (0xccb0) → 52636 (0xcd9c) / 52872 (0xce88) | yes → re-sorted | 3/3/3, align 8 | 0x503788 (limit 0x7fffff8) |
| `SPRINT.AST` | 208 → 211 | 24340 (0x5f14) → 24691 (0x6073) | yes → re-sorted | 3/3/3, align 8 | 0x157ba30 (limit 0x7fffff8) |
| `MAPNUMBERS.AST` | 153 → 154 | 17446 (0x4426) → 17560 (0x4498) | yes → re-sorted | 2/2/2, align 8 | 0x1df98 (limit 0x7fff8) |
| `paint.ast` | 5 → 5 | 579 (0x243) → 579 | yes → unchanged | 3/4/0, align 8 | 0x1f388a0 |
| `qkl_boot.ast` | 4286 → 4286 | 514388 (0x7d954) → 514388 | no → order kept | 3/4/3, align 16 | 0xb10a8d0 |
| `qkl_fe2ig.ast` | 1502 → 1502 / 1503 | 181806 (0x2c62e) → 181806 / 181927 (0x2c6a7) | no → order kept (new entry appended) | 4/4/3, align 16 | 0x8bed51f0 |

All field-width fields fit comfortably; no width promotion was needed.

### 5.3 Verification summary

Both experiments passed:

* **Exp 1:** `vehicles.ast` 313 (full-verified 311 untouched), `swappables.ast` 446
  (444 untouched full), `SPRINT.AST` 211 (208 untouched full), `MAPNUMBERS.AST` 154
  (153 untouched full), `paint.ast` 5 (2 replaced + 3 untouched full), `qkl_boot.ast` 4286
  (2 replaced, 11 raw + 4 decompressed samples), `qkl_fe2ig.ast` 1502 (2 replaced:
  `paint.ast` and `sprint\ford\ford_exterior.rsf`, 14 raw + 4 decompressed samples). Final
  output archive counts and added entry names re-checked after writing.
* **Exp 2:** `vehicles.ast` 313, `swappables.ast` 448, `SPRINT.AST` 211, `MAPNUMBERS.AST`
  154 all fully verified; `paint.ast` 5; `qkl_boot.ast` 4286 (11 raw + 4 decompressed
  samples); `qkl_fe2ig.ast` 1503 with 1 added (`sprint\mcqueen\mcqueen_exterior.rsf`,
  decompressed byte-exact to `--rsf`) + 1 replaced (`paint.ast`), 15 raw samples (including
  the 4 explicit vanilla exterior RSFs) + 4 decompressed samples. Final output counts and
  added entry names re-checked after writing.
* Generated `.VEH` for both experiments verified: CRLF-only line endings, `Number=95`,
  `Driver="Lightning, McQueen"`, `MapNumberGraphic=95_COT_mapnumber`, and the expected
  `Classes` list (`NASCAR, Sprint, Ford, TVFavorite` / `NASCAR, Sprint, McQueen, TVFavorite`).
* Local build time: ~15 s per experiment including the 2.3 GB `qkl_fe2ig.ast` stream-repack
  and full verification.

### 5.4 Notes / open items before in-game testing

* The 62nd driver slot and the 5th manufacturer are new data added to the TOCs; whether the
  game's driver list / season loader displays a 62nd driver or resolves `MCQUEEN` bodies
  without a `CREATEACAR.GDB` manufacturer entry must be confirmed in-game.
* Experiment 2 does not modify `CREATEACAR.GDB` or add
  `SPRINT\MCQUEEN\CREATE\PLACEHOLDER\PAINT_COL.XPR`; these are Create-A-Car UI assets and
  were left untouched to keep all non-MCQUEEN content intact and `SPRINT.AST` at +3 entries.
* The opaque header word at `0x08` is preserved from the source archive (same as Phase 2
  repacker); if the game ever validates it, a future tool should derive its algorithm.
