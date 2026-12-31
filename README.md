# NASCAR 09 (Xbox 360 / NOBK.Online) — Piston Cup 2006 Mod

Open-source build pipeline and reverse-engineering toolkit that adds **Piston Cup 2006** (from the NR2003 `PCRS2006` community mod by **racerspeed22**) as a brand-new, standalone **4th series (`PISTONCUP.SRS`)** in **NASCAR 09 (Xbox 360 / [`ChunchunQ/nascar09recomp`](https://github.com/ChunchunQ/nascar09recomp) / NOBK.Online)** — leaving **Sprint Cup, Nationwide, and Craftsman 100% untouched**.

<p align="center">
  <img src="docs/images/garage_banner.jpg" alt="Piston Cup 2006 3D Garage Banner" width="49%" />
  <img src="docs/images/track_mcqueen_95.jpg" alt="Lightning McQueen #95 on Michigan Speedway" width="49%" />
</p>
<p align="center">
  <img src="docs/images/garage_king_43.jpg" alt="The King #43 in Garage" width="49%" />
  <img src="docs/images/garage_hicks_86.jpg" alt="Chick Hicks #86 in Garage" width="49%" />
</p>

## What's Included

- **Standalone 4th Series `PISTONCUP.SRS` (`Series Index = 3`):** Own vehicles, paint schemes, pit crew skins, portraits, numbers, logos, GDBs, and HUD overlays. The three stock NASCAR series stay 100% byte-identical.
- **3D Garage Hanging Piston Cup 2006 Banner:** Dedicated Camera Index `7` smoothly frames the reshaped 3D hanging banner (`GARAGE.RSF` + `fegarage.feb`).
- **All 43 Active Piston Cup 2006 Racers (`--preset full`):** Lightning McQueen `#95`, Strip "The King" Weathers `#43`, Chick Hicks `#86`, and all 40 other active `Cars.lst` drivers, each with 11-mip Xbox 360 liveries (`PAINT_COL.XPR`), matching pit/crew gear (`TEAMOBJECTS.XPR`), eye portraits (`DRIVERPHOTO.DDS`), and palette-matched numbers.
- **9 Unique 3D Pixar *Cars* Exterior Bodies:** Converted directly from NR2003 `make_a.3do` (`MCQUEEN`, `KING` with tall Superbird wing, `HICKS` boxy grille, and all 6 other active body shapes), calibrated to NASCAR 09's rotating wheels (321/321 geometry & morph-safety checks per body).
- **43 Distinct Driver Ratings:** Individual speed, qualifying, consistency, intimidation, aggression, and courtesy stats across NASCAR 09's authentic rating ranges.
- **Piston Cup-Only White `LIGHTYEAR` Tires (`tirefcpc.xpr`):** Authentic stationary & 200 MPH spinning white **LIGHTYEAR** sidewalls in both garage and race, while Sprint / Nationwide / Craftsman keep their untouched Goodyear Eagle `tireface.xpr`.
- **All 37 Tracks Working Out of the Box (Zero-Copy):** 37 vanilla Sprint `.EDB`s stay 100% untouched; 37 `PC_*.EDB` clones + 37 zero-copy `PC_*.AST` TOC aliases unblock every track on vanilla `nascar09.exe` without duplicating track data (~25 MB instead of +780 MB).
- **100% Safe & Reversible:** Your untouched NASCAR 09 ISO is never modified or deleted; toggle between **Modded** and **Vanilla** in 1 second via `tools/switch_game_mode.ps1`.

---

## Quick Start (1-Click Windows `.exe` — No Python Required!)

### Option 1 — Standalone `.exe` Installer *(Recommended — Easiest)*
No Python, no Pillow, no terminal commands needed!

1. **Download the Installer:** [**`PistonCup2006_Installer.exe` (GitHub Releases)**](https://github.com/toowasmir/nascar09-pistoncup-2006/releases/latest) *(~20 MB, open-source — built directly from [`tools/gui_installer.py`](tools/gui_installer.py) via [`tools/build_exe.ps1`](tools/build_exe.ps1))*
2. **Download the NR2003 Cars Pack:** [**`Piston Cup 2006 + no patcher by racerspeed22.zip` (MediaFire, ~120 MB)**](https://www.mediafire.com/file/psa298r0128n30q/Piston+Cup+2006+++no+patcher+by+racerspeed22.zip/file) — leave it as `.zip`!
3. Close `nascar09.exe`, double-click **`PistonCup2006_Installer.exe`**, and click **"Modu Kur / Güncelle (43 Araç)"** (~1–2 minutes).
   - Works from **any drive (`C:\`, `D:\`, `E:\`)**, Turkish folder names/spaces, **any `*.iso` filename**, AND **already-extracted `Game\default.xex`** folders!
   - Never touches `nascar09.exe`, `nascar09.toml`, `userdata/`, or saves.
   - Use **"Normal Oyuna Dön (Vanilla / Online)"** inside the app (or `Switch_To_Vanilla_ISO.bat` in your game folder) anytime before joining non-modded online rooms.

---

### Option 2 — Open-Source Script Installer (`install_pistoncup.bat`, Python 3.10+)

#### Prerequisites
1. **Windows 10/11** with **Python 3.10+** ([python.org](https://www.python.org/downloads/) — check *"Add python.exe to PATH"*). Only dependency is `Pillow>=10.0.0` — the installer automatically verifies real DDS DXT5 encoding and upgrades Pillow if needed.
2. Your legal **NASCAR 09 (Xbox 360 Europe / PAL)** installation running via **NOBK.Online (`nascar09recomp`)** in **any folder on any drive** (e.g. `C:\Games\NASCAR09`, `D:\Games\NASCAR09-NOBK-Online`, etc.) — supports **both** any `*.iso` file in `Game\` **and** already-extracted `Game\default.xex` + `*.ast` files!
3. The NR2003 **Piston Cup 2006 (No Patcher)** community mod by **racerspeed22**:
   - **Download:** [Piston Cup 2006 + no patcher by racerspeed22.zip (MediaFire)](https://www.mediafire.com/file/psa298r0128n30q/Piston+Cup+2006+++no+patcher+by+racerspeed22.zip/file)
   - *(No need to unzip — our installer & builder accept either the downloaded MediaFire `.zip` directly or the inner `PCRS2006.zip`!)*

#### Install
1. Download or clone this repository (Code → Download ZIP) and extract it anywhere.
2. Close `nascar09.exe` and double-click **`install_pistoncup.bat`**.
   - Auto-scans all local drives for your NASCAR 09 folder and the Piston Cup `.zip` (opens a Windows folder/file picker if not auto-found).
   - Auto-upgrades Pillow if needed, runs a fast **multi-core** build (~1–2 minutes; ends with **1,455 automated verification checks**), and cleans up temporary build files automatically.
   - Never touches `nascar09.exe`, `nascar09.toml`, `userdata/`, or saves.
3. Launch **`nascar09.exe` → RACE NOW → Select Series → Piston Cup**!
4. Toggle back to vanilla anytime using **`Switch_To_Vanilla_ISO.bat`** (self-contained inside your game folder — keeps working even if you delete the downloaded repo folder).

### Manual CLI Build (Advanced)
```powershell
pip install -r requirements.txt

# 1. Extract your untouched ISO read-only once (skip if Game\ already has extracted vanilla files)
python tools/convert/iso_extract.py `
  --iso "C:\Games\NASCAR09\Game\NASCAR 09 (Europe).iso" `
  --out-dir "C:\Games\NASCAR09\Game_Extracted_Vanilla"

# 2. Build the full 43-car Piston Cup 2006 series (multi-core)
python tools/convert/build_pistoncup_series.py `
  --extracted-dir "C:\Games\NASCAR09\Game_Extracted_Vanilla" `
  --zip "<path-to>\Piston Cup 2006 + no patcher by racerspeed22.zip" `
  --out-dir "C:\Games\NASCAR09\Game_Modded" `
  --work-dir work\pistoncup_full `
  --preset full `
  --no-previews

# 3. Activate Modded mode (or switch back to Vanilla / check Status)
powershell -ExecutionPolicy Bypass -File .\tools\switch_game_mode.ps1 -Mode Modded -Root "C:\Games\NASCAR09"
powershell -ExecutionPolicy Bypass -File .\tools\switch_game_mode.ps1 -Mode Vanilla -Root "C:\Games\NASCAR09"
powershell -ExecutionPolicy Bypass -File .\tools\switch_game_mode.ps1 -Mode Status -Root "C:\Games\NASCAR09"
```

---

## For NOBK (`nascar09recomp`) — Full Technical Guide

> **Complete engineering reference (all PPC addresses, table dumps, online sync, and ~45 MB `mods\` overlay architecture):** see **[`docs/NOBK_INTEGRATION_GUIDE.md`](docs/NOBK_INTEGRATION_GUIDE.md)**.

### TL;DR — 4-Line Permanent Fix for 4th+ Custom Series (`0x8233775c`)
In `sub_82337478` (player-only auto-clutch integrator), non-Superspeedway tracks index the 3-entry float table at `0x82ad6434[Series Index]`. For `Series Index = 3` (Piston Cup), it reads `0x82ad6440` (`"IDLE"` string pointer = `-9.66e-38` as float), pinning player clutch (`veh+0x6c10`) to `0.0`. Clamping `r3` to Sprint (`2`) at `0x8233775c` fixes every 4th+ custom series permanently while keeping Craftsman (`0`), Nationwide (`1`), and Sprint (`2`) 100% untouched:

```cpp
// 0x8233775c: slwi r10, r3, 2
void Series_ClutchTableIndex(PPCRegister& r3) {
    if (r3.u32 >= 3u) r3.u32 = 2u;
}
```
```toml
[[midasm_hook]]
address = 0x8233775c
name = "Series_ClutchTableIndex"
registers = ["r3"]
```

Once merged in `nascar09recomp`, pass `--no-superspeedway-workaround` to `build_pistoncup_series.py` to drop all 74 `PC_*` workaround entries and use native track types on all 37 tracks.

---

## Repository Layout

- `install_pistoncup.bat` & `tools/install_pistoncup.ps1` — 1-click Windows installer
- `tools/convert/` — ISO extractor, 3DO→RSF 3D converter, XPR2 mipmap encoder, 3D garage banner builder, Lightyear tire generator, 4th-series builder (`build_pistoncup_series.py`)
- `tools/nascar09/` — NASCAR 09 Xbox 360 `BGFA1.05` (`.ast`), `XPR2`, `RSF`, and roster/ISO inspectors
- `tools/nr2003/` — NR2003 `.dat` (with pure-Python PKWARE DCL), `.3do`, `.mip`, and `.cup.car` readers
- `tools/switch_game_mode.ps1` — safe Vanilla ↔ Modded switcher (never deletes or modifies the ISO)
- `docs/NOBK_INTEGRATION_GUIDE.md` — complete `nascar09recomp` integration spec
- `docs/` — binary format specs & reverse-engineering reports

## Credits & Legal

- **NR2003 Piston Cup Racing Series 2006 (`PCRS2006`) mod:** created by **racerspeed22** and the NR2003 community.
- **NASCAR 09 PC Recomp / NOBK.Online:** `ChunchunQ/nascar09recomp`.
- **No copyrighted assets included:** Zero EA Sports, NASCAR, or Disney/Pixar game files are stored in this repository. Users supply their own legal Xbox 360 copy of NASCAR 09 and download `PCRS2006` separately.
