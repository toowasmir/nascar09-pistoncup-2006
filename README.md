# NASCAR 09 (Xbox 360 / NOBK.Online) — Piston Cup 2006 Mod

Open-source build pipeline that adds **Piston Cup 2006** from the NR2003
`PCRS2006` mod as a brand-new 4th series in **NASCAR 09 (Xbox 360 /
`ChunchunQ/nascar09recomp` / NOBK.Online)** — without modifying Sprint Cup,
Nationwide or Craftsman.

## What's Included

- **4th series `PISTONCUP.SRS`** (`Series Index = 3`): own vehicles, paint,
  logos, GDBs and HUD overlays. The three stock series stay 100% untouched.
- **3D garage hanging Piston Cup banner** (Camera Index 7) + clean,
  non-overlapping driver portraits.
- **43 cars** (`--preset full`, or 3-car `--preset trio` for quick testing):
  liveries, team skins, driver portraits, numbers, map numbers and custom 3D
  exterior bodies built from PCRS2006 `make_a.3do`.
- **9 custom 3D bodies** (one per active NR2003 make slot, all 161 mesh slots,
  321/321 geometry checks per body, 16-byte aligned and morph-safe).
- **43 distinct driver ratings** derived from NR2003 AI parameters + per-driver
  seeds, mapped to NASCAR 09's authentic `.VEH` stat fields.
- **37 zero-copy track workaround**: vanilla Sprint `.EDB`s stay byte-identical;
  37 `PC_*.EDB` clones + 37 zero-copy `PC_*.AST` aliases let Piston Cup run all
  37 tracks safely without an XEX patch (or rebuild with
  `--no-superspeedway-workaround` once the NOBK hook below ships).
- **Piston Cup-only Lightyear tires** (`tirefcpc.xpr`): authentic white
  **LIGHTYEAR** sidewalls, stationary and spinning, in both the garage
  (`qkl_boot.ast`) and on track (`qkl_fe2ig.ast`). Sprint/Nationwide/Craftsman
  keep their untouched Goodyear Eagle `tireface.xpr`.
- **100% untouched stock series and base archives**: `qkl_interface.ast`,
  `qkl_stream.ast`, `storages.ast` and `default.xex` are only copied/linked;
  `qkl_misc.ast` is repacked solely for the Daytona `.GAL` + Piston Cup overlay
  clone race-load fixes, preserving every other entry.

## Quick Start

Requirements: Windows, Python 3.10+, Pillow (`pip install pillow`), a legal
Xbox 360 copy of NASCAR 09 extracted to `Game_Extracted_Vanilla/`, and the
NR2003 `PCRS2006.zip` mod package. Inputs are read strictly read-only; build
output goes to the git-ignored `work/` folder.

### Build

```powershell
# Full 43-car Piston Cup 2006 build
python tools/convert/build_pistoncup_series.py `
  --extracted-dir "D:\Games\NASCAR09-NOBK-Online\Game_Extracted_Vanilla" `
  --zip "C:\Users\msbas\Desktop\Piston Cup 2006 + patcher by racerspeed22\PCRS2006.zip" `
  --out-dir work\pistoncup_series_test\out_full `
  --work-dir work\pistoncup_series_test\work_full `
  --preset full

# Fast 3-car smoke test (McQueen #95, King #43, Hicks #86)
python tools/convert/build_pistoncup_series.py `
  --extracted-dir "D:\Games\NASCAR09-NOBK-Online\Game_Extracted_Vanilla" `
  --zip "C:\Users\msbas\Desktop\Piston Cup 2006 + patcher by racerspeed22\PCRS2006.zip" `
  --out-dir work\lightyear_test\out `
  --work-dir work\lightyear_test\work `
  --preset trio
```

The build ends with a full archive/asset verification pass (exit 0 only when
every check passes). Previews, including `tirefcpc_s0/s1` and decoded
round-trip tire PNGs, land in `<work-dir>\assets\preview\`.

### Install / Switch Safely

Point `--out-dir` at the modded-files folder expected by the switcher
(default `D:\Games\NASCAR09-NOBK-Online\Game_Modded`), then:

```powershell
# Check current state
.\tools\switch_game_mode.ps1 -Mode Status

# Switch to modded extracted files (moves the untouched ISO aside, never deletes it)
.\tools\switch_game_mode.ps1 -Mode Modded

# Restore vanilla ISO mode at any time
.\tools\switch_game_mode.ps1 -Mode Vanilla
```

The switcher records every linked/copied file in
`.pistoncup_mod_manifest.json` and always preserves the vanilla ISO.

## For NOBK (`nascar09recomp`)

The player auto-clutch read at `0x82337760` indexes clutch table
`0x82ad6434[Series Index]`. Piston Cup is `Series Index = 3`, which reads the
string pointer `"IDLE"` in the 3-entry non-superspeedway table as a float and
pins the clutch to `0.0`. Redirect the non-superspeedway branch to the valid
7-entry table `0x82ad64e0` (index 3 = `0.96`) with this exact 4-line hook at
`0x8233775c` (`Series_ClutchTableIndex`):

```asm
# 0x82337754..0x82337760 — Series_ClutchTableIndex (0x8233775c)
82337754: lis  r11, 0x82ad
82337758: addi r11, r11, 0x64e0   # was 0x6434 (3-entry table; [3] = "IDLE")
8233775c: slwi r10, r3, 2         # Series Index * 4
82337760: lfsx f0, r10, r11       # Series 3 -> 0.96 (valid clutch)
```

Once that hook ships, rebuild with `--no-superspeedway-workaround` to drop the
74 `PC_*` workaround TOC records and return to the compact shared-EDB layout.

## Repository Layout

- `tools/nr2003/` — NR2003 (`PCRS2006.dat`, `.3do`, `.cup.car`, `.mip`, `.stp`)
  extractors and converters
- `tools/nascar09/` — NASCAR 09 Xbox 360 (`BGFA1.05` `.ast`, `.xpr`, `.rsf`,
  roster/DB) unpackers, converters and patchers
- `tools/convert/` — mod builders (`build_pistoncup_series.py`,
  `threedo_to_rsf.py`, `garage_banner.py`, ...)
- `tools/switch_game_mode.ps1` — safe Vanilla/Modded game-folder switcher
- `docs/` — binary format specifications, roster/online research and the full
  Piston Cup build/verification notes (`docs/pistoncup_4th_series.md`)

## Legal

No copyrighted EA Sports, NASCAR, or Pixar/Disney game assets are stored in
this repository. Users must supply their own legal Xbox 360 copy of NASCAR 09
and the NR2003 `PCRS2006` mod package.
