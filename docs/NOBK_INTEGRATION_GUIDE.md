# NASCAR 09 Recomp (NOBK.Online) — Complete Integration Guide for 4th Custom Series (`Piston Cup 2006`)

This document captures **every single reverse-engineered finding, Xbox 360 PPC address, data constraint, online sync behavior, and proposed `nascar09recomp` enhancement** discovered while porting the NR2003 **Piston Cup Racing Series 2006 (`PCRS2006`)** mod as a full, standalone **4th series (`PISTONCUP.SRS`, `Series Index = 3`)** in NASCAR 09 (Xbox 360 Europe PAL, Title ID `45410879`, vanilla `default.xex` SHA-256 `0FBB43E48872BA4E3406363C35DE973CFA8BE451B5212647520C55AE607846C5`).

All binary addresses below refer to the decoded retail Xbox 360 PPC image mapped at **`0x82000000`**. Everything has been verified both by static disassembly and live in-game testing on `nascar09.exe` (43 cars, 9 custom 3D bodies, 3D garage banner, Piston Cup-only Lightyear tires, all 37 tracks, zero vanilla series modified).

---

## 1. CRITICAL Engine Fix (4-Line Mid-ASM Hook for `Series Index >= 3`)

### The Vanilla EA Bug (`0x82337478` → `0x82337760`)
EA hardcoded a **3-entry** per-series float table for player auto-clutch launch scaling on non-Superspeedway tracks (`Speedway`, `Short Track`, `Road Course`):

```ppc
; Inside sub_82337478 (player-only driveline/clutch integrator; AI cars NEVER call it)
823376cc: lis   r11, 0x82c80000
823376f0: lwz   r11, 0x4c98(r11)       ; *(uint32*)0x82c84c98 = TrackType (0=SW, 1=SS, 2=ST, 3=RC)
823376f4: cmpwi cr6, r11, 1            ; == 1 means Superspeedway
823376f8: lis   r11, 0x82c30000
823376fc: lwz   r11, -0x3734(r11)      ; *(0x82c2c8cc) = App
82337700: lwz   r30, 0x68(r11)         ; SeriesManager
82337704: bne   cr6, 0x82337734
...
; Superspeedway branch (TrackType == 1): 7-entry float table at 0x82ad64e0
82337724: bl    0x82234918             ; GetCurrentSeriesIndex() -> r3
82337728: lis   r11, 0x82ad0000
8233772c: addi  r11, r11, 0x64e0
82337730: b     0x8233775c
...
; Non-Superspeedway branch (TrackType != 1): 3-entry float table at 0x82ad6434
82337750: bl    0x82234918             ; GetCurrentSeriesIndex() -> r3 (= 3 for Piston Cup)
82337754: lis   r11, 0x82ad0000
82337758: addi  r11, r11, 0x6434
8233775c: slwi  r10, r3, 2             ; r10 = SeriesIndex * 4 (= 12)
82337760: lfsx  f0, r10, r11           ; loads 0x82ad6434 + 12 = 0x82ad6440 !!
82337768: fmuls f30, f0, f31
```

**Memory contents in `default.xex`:**

| Address | Index | Meaning | Raw Big-Endian | Value as IEEE-754 Float |
|---|---:|---|---|---:|
| `0x82ad6434` | `0` | Craftsman (non-SS) | `0x3f666666` | `0.90` |
| `0x82ad6438` | `1` | Nationwide (non-SS) | `0x3f68f5c3` | `0.91` |
| `0x82ad643c` | `2` | Sprint (non-SS) | `0x3f99999a` | `1.20` |
| **`0x82ad6440`** | **`3`** | **OOB! Pointer to `"IDLE"` string** | **`0x82037250`** | **`-9.657166e-38` (subnormal!)** |
| `0x82ad64e0` | `0..2` | Craftsman/Nationwide/Sprint (SS) | `0.55 / 0.90 / 1.10` | valid |
| `0x82ad64ec` | `3..7` | Superspeedway table `[3..7]` | `0x3f75c28f` | `0.96` (valid!) |

**What happens on non-Superspeedway tracks for `Series Index = 3`:**
- `0x82337a1c` / `0x82337ac8`: `fdivs f0, f0, f30` divides positive `veh+0x6c4c` by `-2.4e-38` → clutch actuator acceleration `veh+0x6c18 ≈ -1e36`.
- `0x82337c54..0x82337cb8`: integrator clamps **`veh+0x6c10` (player clutch) to `0.0` every tick**.
- Result: engine revs freely to redline, gears shift `N/1/2/3/4/R`, steering works, **0 MPH forever**.
- AI cars take `0x823705b0 → 0x82361b38` (never call `0x82337478`), so all 42 AI cars drive away normally.

### Exact 4-Line Permanent Fix for `nascar09recomp`
Clamp `r3` at `0x8233775c` (where both branches converge) so `Series Index >= 3` reuses Sprint (`2`) while `0/1/2` remain 100% untouched:

```cpp
// 0x8233775c: slwi r10, r3, 2
// The non-Superspeedway clutch launch table at 0x82ad6434 only has 3 entries (0..2);
// entry 3 reads 0x82ad6440 (pointer to "IDLE") as a float (-9.66e-38) and pins player clutch to 0.
void Series_ClutchTableIndex(PPCRegister& r3) {
    if (r3.u32 >= 3u) {
        r3.u32 = 2u;
    }
}
```

```toml
[[midasm_hook]]
address = 0x8233775c
name = "Series_ClutchTableIndex"
registers = ["r3"]
```

> **Note:** Our current pure-`.ast` build works around this without touching `nascar09.exe` by adding 37 `PC_*.EDB` clones (`Track Type = Superspeedway`) + 37 zero-copy `PC_*.AST` TOC aliases in `qkl_fe2ig.ast` (zero payload duplication, 37 vanilla Sprint `.EDB`s stay 100% untouched). Once `Series_ClutchTableIndex` ships in `nascar09.exe`, rebuild our mod with `--no-superspeedway-workaround` to drop the 74 `PC_*` workaround entries and run every Speedway, Short Track, and Road Course on its 100% native track type & AI branch!

---

## 2. Complete PPC Engine Map for Custom 4th+ Series & Custom Manufacturers

Every address below was verified in `default.xex` (`0x82000000`):

### Dynamic Systems (Work Purely via `.ast` Data — No Hooks Needed)
| Subsystem | PPC Address(es) | Behavior |
|---|---|---|
| **Series enumeration** | `0x82248b98`, `0x82246fd0` (`AddSeries`) | Dynamically loads all `*.SRS` by extension hash `0x48a9bc21`. Requires unique `Series Index` (`0,1,2` taken → use `3`). Linked list, no fixed cap. |
| **Series UI lists** | `0x822fca20`, `0x822e8560`, `0x822fcc38` | Dynamic iteration (`GetListSeries`, `GetListCreateACarSeries`, `GameChangeSeries`; 8 per-mode selection slots). |
| **Garage series camera** | `fegarage.feb` + `garage.AST` | `PISTONCUP.SRS` sets `Series Screen Camera Index = 7` (unused duplicate slot `seriescraftsman2` repurposed to `seriespistoncup`, framing reshaped `Banner_EA` mesh 204 + 512×1024 DXT3 11-mip banner `EA_FLAG_TRAN.XPR`). |
| **Vehicle roster** | `0x82249b68` (`VehicleManager`), `0x82320848` | Enumerates all `.VEH` in `vehicles.ast`, dynamically allocates `N_VEH + 50` records × `0x6e0` B. No 64/128 roster cap (`MaximumNumberOfVehicles=43` is race-grid cap only). |
| **Dynamic 3D body path** | `0x82235c20` | Formats `<Series>\<Mfr>\<Mfr>_EXTERIOR.RSF` directly from the `.VEH` path — **NO 4-manufacturer whitelist!** Allows unlimited custom bodies (we ship 9 unique bodies: `MCQUEEN`, `KING`, `HICKS`, `MAKE0..3`, `MAKE7..8`). |
| **PaceCar special case** | `0x82235c20` (`0x824417a8`) | If second path token == `PACECAR`, forces flat `PaceCar_exterior.rsf` (shared across all series in `qkl_misc.ast`); `PAINT_COL.XPR` is per-series (`<Series>\PACECAR\PAINT_COL.XPR`). |
| **HDV / PM / Gear / Engine** | `0x8223f2c8`, `0x8236bc08`, `0x82331120` | Resolves `HDVehicle`, `PhysicalModelFile`, `GearFile`, `Normal`/`RestrictorPlate` relative to `.VEH` folder climbing upward (`PISTONCUP\MAKE0\22\` → `PISTONCUP\`). |
| **Filter expression matcher** | `0x82231ea0`, `0x823773f8` | Tokenizes `Series Filter Properties` (`AND:` / `OR:` / `NOT:`) and case-insensitively substring-matches against `.EDB` `Filter Properties`, `.GAL` `Classes`, and `.VEH` `Classes`. |
| **Track Type vs RestrictorPlate** | `0x822d3710`, `0x82246400` | `Track Type` sets `*(u32*)0x82c84c98` (`0=SW, 1=SS, 2=ST, 3=RC`). Engine restrictor plate is **NOT** triggered by `Track Type` — `0x82246400` reads `.EDB` key `RestrictorPlate` (supporting series sub-blocks `PistonCup { RestrictorPlate = true }`). |

### Hard Limits & Pitfalls Discovered (Must Respect or Hook)
| Pitfall / Limit | PPC Address(es) | Details |
|---|---|---|
| **Player clutch table `[3]` OOB** | `0x8233775c..0x82337760` | **MUST HOOK** (Section 1 above). Only 3 floats at `0x82ad6434..3f`. |
| **EDB registry cap = 128** | `0x822bb430`, `0x822bb670` | Global array `0x82c848a0` (`128 × 0x19c`). Vanilla has 86 `.EDB`s; our workaround adds 37 = **123/128** (5 spare). Dropped to 86/128 once Section 1 hook ships. |
| **Startup crash if 0 `.EDB` match** | `0x822a9120` (`0x822a9204`) | `0x822bbfe0` returns `NULL` → reads `NULL+4` if no root `.EDB` matches `Series Filter Properties`. |
| **Race-load crash if 0 `.GAL` match** | `0x82373ea8` (`0x82374094`) | `0x82373728` returns `NULL` → reads `NULL+0x4C` (`AutoLoadEntry::FilePlayerDefault`) if track `<TRACK>.GAL` has no matching `Classes`. Note: vanilla `.GAL` lines omit the closing quote on `FileAi="...svm` — preserve verbatim! |
| **Dynamic Pit Archives** | `0x82293660` (`0x821f4740`) | Dynamically opens `pit_<SERIES>.AST` and `pitanim_<SERIES>_{rs,ls}.AST` inside `qkl_fe2ig.ast!pitmanager.ast` (mounted at priority 51 by `QKLSTORAGELIST.XML`). Missing entries fall back to disc open appending a second `.AST` (`D:\pit_PISTONCUP.AST.AST`). |
| **Track `.AST` name = `.EDB` stem** | `0x82237ce0`, `0x8221ec68` | Mounts `<edb_stem>.AST` from `qkl_fe2ig.ast` (ignores `SceneFile`). Our zero-copy BGFA TOC aliases (`PC_<STEM>.AST` → same offset/size as `<STEM>.AST`) avoid duplicating 783 MB! |
| **Manufacturer UI registry = 4** | `0x82bb3d08`, `0x82324ac0`, `0x8231dbd0`, `0x82311ae8` | Hardcoded 4 manufacturers (`Chevy, Dodge, Ford, Toyota`) for Create-a-Car picker & manufacturer logos. Not needed for racing/driver-select (`0x82235c20` is dynamic), only if exposing custom manufacturers in Paint Booth / Create-a-Car. |
| **`.DVH` cap = 50** | `0x822493d8` | `cmpwi r11, 0x32` on separate `.DVH` pass (not used by standard `.VEH` cars). |
| **Career Mode contracts** | `qkl_misc.ast!TeamContracts.gdb` | Vanilla has `ContractSeries` `0, 1, 2` only (no `3`). Quick Race & Online work without contracts; Career Owner Mode for Series 3 would need `ContractSeries=3` entries. |
| **Archive offset ceilings** | `BGFA1.05` | `qkl_boot.ast` uses `off_w=3, align=16` (**268.4 MiB** max; full 43-car build is **211.0 MiB** = 78.6%). `MAPNUMBERS.AST` uses `off_w=2, align=8` (**512 KiB** max; overflows cleanly fall back to `SPRINT.AST` in same priority-51 VFS). `pitmanager.ast` uses `off_w=3, align=8` (**128 MiB** max; 16 entries = 62.8 MiB). |

### Binary Format Rules Verified (`tools/nascar09/`)
- **BGFA1.05 (`.ast`):** Entry hash = `FNV-1a-64(name.upper())` stored little-endian. Nested archives (`vehicles.ast`, `swappables.ast`, `SPRINT.AST`, `MAPNUMBERS.AST`, `pitmanager.ast`, `overlays.ast`, track `.AST`s) have hash-sorted TOCs and MUST stay sorted. Root `qkl_boot.ast` / `qkl_fe2ig.ast` are unsorted (append works). Zero-copy TOC alias records (distinct name/hash, identical `offset/zsize/delta/flag/type`) work cleanly in `qkl_fe2ig.ast`.
- **RSF 3D models (`threedo_to_rsf.py`):** `GEOM` chunk **must be 16-byte aligned**; `MOEG` slots with `has_morph=1` must keep their exact original vertex count (inject custom geometry ONLY into natively static `morph=0` Carpaint slots `41, 40, 36, 43`, and collapse unused morph slots without changing vertex counts!). Replacing `/tireFace.dds\0` → `/tirefcpc.dds\0` in `TEXT` chunk (exact 8-byte stem match) isolates Piston Cup **Lightyear** tires (`tirefcpc.xpr`, 256×256×2 `TX3D` DXT3) with zero impact on vanilla `tireface.xpr`.
- **XPR2 textures (`xpr_mip.py` / `xpr.py`):** Xbox 360 Xenos 2D tiling, 4 KiB-aligned mip levels, packed mip tail, 16-bit endian swap for DXT1/3/5; 3D tiled `TX3D` pads depth to multiple of 4 slices.
- **`.VEH` scheme folder rule:** `Number=<N>` in `.VEH` forces scheme lookup `<prefix>\<N>-01\01.ALT` and `PAINT_COL.XPR`; `Driver="First, Last"` format.

---

## 3. Online Multiplayer Compatibility & Recommended NOBK Features

### How Driver Sync Works Today
- Online driver identity is the **vehicle path string** (`NETWORK_PROPERTY_DRIVER="driver"`, e.g. `PISTONCUP\MCQUEEN\95\95.VEH`) — not a numeric slot ID!
- NOBK host binary does **not** whitelist driver keys, and `run.log` already reports `[capacity] OSDK max players 43 -> 43`.
- **Modded + Modded clients:** Can race Piston Cup online together today because every client resolves the exact same `PISTONCUP\...` keys.
- **Modded + Vanilla mismatch risk:** If a vanilla client joins a Piston Cup room (or receives a `PISTONCUP\...` driver key), their `vehicles.ast` lacks those entries and will fail to load / crash.

### Recommended NOBK Online Enhancements (Small & Clean)
1. **Room Mod Tag / Hash:** Attach a short mod identifier (e.g. `mod=pistoncup2006` or content hash) to session attributes / lobby metadata and display `[PISTON CUP]` in the room browser.
2. **Join Guard:** Block vanilla clients from joining a tagged modded room with a clear message (*"This room requires the Piston Cup 2006 mod"*), and optionally hide/lock `PISTONCUP` when joining a vanilla room.
3. **F1 Menu Mod Selector (`nascar_f1_rows.cpp`):** Add one `nascar_mod` cvar/row so players can toggle active mods cleanly without running external scripts.

---

## 4. Dream Integration: Native `mods\` Overlay Pack (~45–60 MB, Zero ISO Extraction!)

Today, without host VFS hooks, our open-source builder must extract the user's 7.8 GB ISO and repack `qkl_boot.ast` (211 MB), `qkl_fe2ig.ast` (2.38 GB), and `qkl_misc.ast` (386 MB) locally (~3–4 min) just to inject **~65 MB** of new Piston Cup data.

If `nascar09recomp` adds lightweight mod-pack mounting (leveraging the game's own `storages.ast!QKLSTORAGELIST.XML` priority / `type="loosefile"` architecture), the entire Piston Cup 2006 mod becomes a **single ~45–60 MB drag-and-drop package with ZERO EA copyrighted files** and **2-second install**:

| What `nascar09recomp` adds | What it eliminates from the mod pack |
|---|---|
| **1. `Series_ClutchTableIndex` (`0x8233775c`, 4 lines)** | Eliminates all 37 `PC_*.EDB` clones + 37 `PC_*.AST` aliases; native physics on all 37 tracks! |
| **2. High-priority `mods\<name>\*.ast` (or loosefile) VFS mount** | Eliminates extracting the 7.8 GB ISO and repacking 2.38 GB `qkl_fe2ig.ast`! Only ~45–60 MB of new Piston Cup files needed. |
| **3. Optional pit-archive fallback (`pit_<SERIES>.AST` → `pit_SPRINT.AST` if missing)** | Eliminates ~15 MB of cloned Sprint pit scripts/anims inside `pitmanager.ast` → shrinks pack to **~40–45 MB**! |
| **4. Optional `.EDB`/`.GAL` series-alias hook (treat `PistonCup` as inheriting `Sprint` tracks/setups)** | Eliminates patching all 83 nested track `.GAL`s and 37 `.EDB`s! |

**Breakdown of the pure ~45 MB Piston Cup asset payload (zero EA assets):**
- 43 cars (`PAINT_COL.XPR`, `TEAMOBJECTS.XPR`, `DRIVERPHOTO.DDS`, `NUMBERBIG/SMALL/MAPNUMBER`, `.VEH`/`.ALT`): **~38 MB**
- 9 converted NR2003 Pixar *Cars* 3D exterior `.rsf` bodies (compressed): **~3 MB**
- 3D garage Piston Cup banner (`EA_FLAG_TRAN.XPR`, reshaped `GARAGE.RSF` mesh 204, `fegarage.feb` cam 7) + Lightyear `tirefcpc.xpr` + `PISTONCUP.SRS` + series logos: **~2 MB**

---

## 5. Exact Source Assets, Hashes & Verification

- **Source NR2003 Mod (community open mod by `racerspeed22`, no-patcher clean zip):**
  - Download: https://www.mediafire.com/file/psa298r0128n30q/Piston+Cup+2006+++no+patcher+by+racerspeed22.zip/file
  - Inner `PCRS2006.zip` SHA-256: `096a8ad2b4e03d491801b6e1239e32059235a5fa27f427740bbddbd7a31c07ed` (126,451,301 B)
  - Our builder accepts **either** the downloaded MediaFire `.zip` directly **or** the inner `PCRS2006.zip`.
- **Vanilla NASCAR 09 (Europe PAL) `default.xex` SHA-256:**
  - `0FBB43E48872BA4E3406363C35DE973CFA8BE451B5212647520C55AE607846C5` (never modified!)
- **Automated Verification Suite:**
  - `--preset full` runs **1,455 automated checks** (RSF geometry/alignment/morph checks 321/body, XPR2 mipmap coherence, Lightyear `TX3D` round-trip PSNR 35.7–37.2 dB, BGFA FNV-1a-64 hash/sort/alias checks, vanilla Sprint byte-identity checks, all 43 ratings checks).
  - Test once `Series_ClutchTableIndex` is added to `nascar09recomp`:
    ```powershell
    python tools/convert/build_pistoncup_series.py `
      --extracted-dir <Game_Extracted_Vanilla> `
      --zip <Piston Cup 2006 + no patcher by racerspeed22.zip> `
      --out-dir <Game_Modded> `
      --preset full `
      --no-superspeedway-workaround
    ```
- **Additional Detailed Docs in This Repo:**
  - `docs/pistoncup_4th_series.md` — full archive map & build report
  - `docs/manufacturer_and_series_limits.md` — XEX2 disassembly of series/manufacturer/vehicle managers
  - `docs/nascar09_roster_and_online_analysis.md` — roster, Paint Booth/EA Locker, and online sync audit
  - `docs/nascar09_rsf_xpr_format.md` — complete `BGFA1.05`, `XPR2`, and `RSF` binary specifications
  - `docs/threedo_to_rsf_notes.md` — wheel calibration, 161-slot RSF layout, morph-safe injection
  - `docs/garage_banner_analysis.md` — `GARAGE.RSF` mesh 204 & `fegarage.feb` Camera 7 math
  - `docs/nr2003_pcrs2006_analysis.md` — NR2003 `.dat`/PKWARE DCL/`.3do`/`.mip`/`.cup.car` format spec
