# NASCAR 09 (Xbox 360 / NOBK.Online) — Driver Roster, Car Assets & Online Architecture

Research target: `D:\Games\NASCAR09-NOBK-Online\Game\NASCAR 09 (Europe).iso`
(Title ID `45410879`, Xbox 360 XDVDFS, EA Tiburon **BGFA1.05** big-file archives) and the
`ChunchunQ/nascar09recomp` / NOBK.Online PC port.

All findings below are verifiable against the disc with the read-only tool
[`tools/nascar09/roster_inspect.py`](../tools/nascar09/roster_inspect.py):

```powershell
python tools/nascar09/roster_inspect.py                  # full report + answers
python tools/nascar09/roster_inspect.py --series SPRINT
python tools/nascar09/roster_inspect.py --driver 111     # or --driver Watkins
python tools/nascar09/roster_inspect.py --assets
python tools/nascar09/roster_inspect.py --evidence
python tools/nascar09/roster_inspect.py --json --out roster.json
python tools/nascar09/roster_inspect.py --show SPRINT.SRS
```

The script only opens the ISO in `rb` mode; it never writes to it.

---

## TL;DR — answers to the five questions

| # | Question | Answer |
|---|----------|--------|
| **Q1** | Can we **add** new drivers in pure `.ast` assets (no `default.xex` / `nascar09.exe` edits)? | **The roster is data-driven** in `qkl_boot.ast -> vehicles.ast` (text `.VEH` files filtered by series class strings in `.SRS`). Adding entries means **rebuilding BGFA archives** (TOC hash = `FNV-1a-64(name.upper())`, stored LE), not editing a fixed array. There is no runtime loose-file mod loader in the shipped game, so on a patched folder/ISO the patched `.ast` files are the "mod". On NOBK.Online, a driver's identity is a **string (vehicle file path)**, not a numeric slot, sent as session property `driver`; mixed vanilla/modded lobbies therefore disagree about modded/new driver keys. Cleanest clean-room option: replace **existing** slots in place, or distribute the mod to **all** clients and tag rooms with the mod hash (a NOBK-side feature — see Q5). |
| **Q2** | How many Sprint Cup driver slots exist? Replace only fictional or all? What happens online? | `SPRINT` has **63 `.VEH` entries**: **61 numbered driver cars** (40 `TVFavorite` real 2008 Cup drivers + **21 fictional/generic** slots incl. `#111 Scott Watkins`, `#119 Wayne Dwight`, …), **1 `CREATE` custom-car slot**, **1 pace car** (NASCAR-only, excluded from Sprint filter). **No DLC-tagged vehicles exist.** All 61+CREATE are ordinary editable data; you can replace only the 21 fictional slots or any/all of the 62. In `NOBK.Online`, driver choices are locked per session by driver key (`"has already been chosen by another player"`); with in-place replacement the keys stay valid on vanilla clients (they simply see the original driver art/name), while newly added keys only resolve on clients that have the modified `.ast` files. |
| **Q3** | Can a driver point to an arbitrary custom `.rsf`? | **No in vanilla data.** `vehicles.ast` has **no model/body key**. `config.ini` (`qkl_boot.ast!config.ini`) states `VEH_EXTERIOR_GRAPHICS=EXTERIOR.RSF // The actual filename is: <manufacturer>_exterior.rsf`; manufacturer comes from `Classes` and only 4 exist per series (`sprint\chevy\chevy_exterior.rsf`, `sprint\dodge\dodge_exterior.rsf`, `sprint\ford\ford_exterior.rsf`, `sprint\toyota\toyota_exterior.rsf`, each 699,056 bytes in `qkl_fe2ig.ast`). 10+ unique bodies needs either repacking those 4 files (max 4 bodies) or a native hook that maps a new per-driver field to an `.rsf` asset. |
| **Q4** | How does "Yeni / Araç Yükle" (Custom Car / Paint Booth) work? | It is the built-in **Create-a-Car / Paint Booth** flow (`CREATE1.VEH` + `PLACEHOLDER\PAINT_COL.XPR` templates + `CREATEACAR.GDB` sponsors/decals + profile fields + `testDriverPhotoJPG.bin` JPEG sample). Online upload/download is **EA Locker** (`OSDK_EAL_*` keys, `online\locker` + `online\uploadfile` UI). NOBK.Online's online hooks are not public, and the sample `run.log` shows no EA Locker backend activity; local creation works from the profile, while EA Locker depends on NOBK's server side. |
| **Q5** | Minimal NOBK hooks for clean Piston Cup support? | (1) A **mod-pack overlay** for the 3–4 big `.ast` files (sparse BGFA override or loose-file storage layer; engine already has `type="loosefile"` storage entries with priorities), (2) optional **per-driver `ExteriorModel=`** override hook for 10+ bodies, (3) **room mod tag + mod hash** in the OSDK session properties (next to the existing `driver` property) and match/join filtering on the NOBK server, plus true **43-car room** support (game SRS allows 43; current online rooms are 16), (4) one **F1 panel row/cvar** `Piston Cup 2006` in `Options()` (`TabRows`/`SetAndSave`, restart to apply) showing active pack/hash. |

---

## 1. Binary container map (ISO + BGFA1.05)

### 1.1 Root files on the ISO

XDVDFS partition base inside the Redump image: **`0x0FD90000`** (detected by the script via
`MICROSOFT*XBOX*MEDIA` at `+0x10000`).

| File | Sector | Size | Notes |
|------|--------|------|-------|
| `default.xex` | 1778152 | 11,845,632 | Title executable |
| `qkl_boot.ast` | 1683481 | 185,618,970 | **vehicles.ast, swappables.ast, .SRS, config.ini, GDB/LOC, UI scripts** |
| `qkl_fe2ig.ast` | 537357 | 2,347,261,037 | **paint.ast (paint schemes), exterior/interior RSFs, HDV, track/series assets** |
| `qkl_interface.ast` | 343229 | 11,325,712 | ION UI resources (nested ASTs) |
| `qkl_misc.ast` | 348760 | 386,245,304 | Career/Season/Contract `.gdb`, `.loc`, `.xml`, `.txt`, `.bin` |
| `qkl_stream.ast` | 1783936 | 2,405,206,432 | Video/audio streams |
| `storages.ast` | 1774116 | 732 | Storage list bootstrap |

### 1.2 BGFA1.05 header and TOC (verified)

All `.ast` files are little-endian containers even though the console is big-endian.

Header (`0x30` bytes):
- `0x00` `"BGFA1.05"` (8 bytes; `BGFA` + version)
- `0x0c` `uint32 files` (entry count)
- `0x10` `uint64 toc_off` (`0x40` in every shipping archive)
- `0x18` `uint64 toc_size`
- `0x20..0x27` eight bytes `info1..info8`:
  `info1`(1) `info2`(1: `0` = one flag byte, non-zero = two flag bytes) `info3`(8 = hash bytes)
  `offset_bytes` `zsize_bytes` `size_bytes` `offset_shift` `info8`
- `0x28` `uint32 num_types` (4-byte type hashes at TOC start; stored byte-reversed 4CCs, e.g. `.XPR` = `52 50 58 2E`)
- `0x2c` `uint32 name_len` (fixed-width NUL-padded name field)

Per-entry record = `flag_bytes + info3 + offset_bytes + zsize_bytes + size_bytes + name_len`:
- `flags` (`flag_bytes` bytes): byte 0 is `0x10`/`0x11`; when `flag_bytes == 2`, byte 1 is the **type index** into the TOC type table.
- `hash` (`info3 = 8` bytes): **`FNV-1a-64(name.upper())` stored little-endian**. Verified on all 311 `vehicles.ast` entries (and top-level entries, e.g. `VEHICLES.AST` → `daa24549c9fd4c93` on disk = `0x934cfdc94945a2da`). This is the same hash family `nascar_gfx.h` uses for scene XML hashes (`Fnv1aUpper`).
- `offset` (`offset_bytes`) **shifted left by `offset_shift`** (i.e. offset unit = `1 << offset_shift`: 16 bytes for `qkl_boot`/`qkl_fe2ig`, 4 bytes for `qkl_misc`/`qkl_interface`, 8 bytes for `storages`).
- `zsize` (`zsize_bytes`) stored byte length.
- `size` (`size_bytes`) **unpacked growth**: `0` = stored raw; non-zero = `zlib.compress`-ed, `uncompressed = zsize + size`.
- `name` (`name_len` bytes), NUL terminated.

Verified header values of the shipping archives:

| Archive | Files | Types | name_len | rec | flag_bytes | off_bytes | z_bytes | size_bytes | shift (unit) |
|---------|------:|------:|---------:|----:|-----------:|----------:|--------:|-----------:|-------------:|
| `qkl_boot.ast` | 4286 | 17 | 100 | 120 | 2 | 3 | 4 | 3 | 4 (16 B) |
| `qkl_fe2ig.ast` | 1502 | 16 | 100 | 121 | 2 | 4 | 4 | 3 | 4 (16 B) |
| `qkl_interface.ast` | 352 | 1 | 100 | 115 | 1 | 3 | 3 | 0 | 2 (4 B) |
| `qkl_misc.ast` | 4474 | 16 | 100 | 121 | 2 | 4 | 4 | 3 | 2 (4 B) |
| `qkl_stream.ast` | 164 | 1 | 100 | 117 | 1 | 4 | 4 | 0 | 4 (16 B) |
| `storages.ast` | 2 | 1 | 99 | 113 | 1 | 1 | 2 | 2 | 3 (8 B) |

**Consequence:** the format is fully understood, including the name hash, so a patcher can
repack an archive and **add new entries** (new `.VEH`, new `PAINT_COL.XPR`, etc.) without the
original tool; keep the existing `head`/flag/type bytes for each entry kind and recompute the
FNV-1a-64 hash. (The referenced OpenJam `ast_repack.py` implements the same layout, except it
only rewrites existing entries.)

### 1.3 Storage topology inside the archives

`qkl_misc.ast!qklstoragelist.xml` (entry 1464, 2,186 B) documents the big-file hierarchy:

```xml
<storage name="qkl_boot.ast" type="bigfile" ... priority="10">
    sfx_preload.ast, sfx_ui.ast, commentary_preload.ast
<storage name="qkl_fe2ig.ast" type="bigfile" ... priority="10">
    commoninstances.ast, pitmanager.ast,
    paint.ast (priority 51) -> Nationwide.ast, Sprint.ast, craftsman.ast, mapnumbers.ast, sfx_swap.ast
    ...
qkl_stream.ast ... qkl_misc.ast ... qkl_interface.ast
```

`qkl_misc.ast!loosefilebootstoragelist.xml` (entry 1289) shows the engine's loader already
understands **`type="loosefile"`** storages with priorities next to `type="bigfile"`:

```xml
<storage name="TIB:\GameData" type="loosefile" recurse="false" priority="6" numfiles="10" extensions="true" />
<storage name="TIB:\GameData\shaders" type="loosefile" ... priority="7" ... />
<storage name="Shaders.AST" type="bigfile" ... priority="6" numfiles="18" ... />
<storage name="TIB:\jobs" type="loosefile" ... priority="6" numfiles="13" ... />
```

This is the sanctioned "override layer" hook point for a mod loader (see Q5).

### 1.4 Key entries and indices

`qkl_boot.ast` (4286 files):

| Index | Entry | Unpacked | Role |
|------:|-------|---------:|------|
| 142 | `NATIONWIDE.SRS` | 4,941 | Nationwide series definition |
| 143 | `CRAFTSMAN.SRS` | 4,942 | Craftsman Truck series definition |
| 144 | `SPRINT.SRS` | 4,919 | **Sprint Cup series definition** |
| 119 | `nascar\screen\generic\selectdriver` | 43,224 | ION UI script package (driver/car select, online lock) |
| 131 | `nascar\screen\online\locker` | 97,720 | EA Locker browser UI |
| 132 | `nascar\screen\online\uploadfile` | 94,207 | EA Locker upload UI |
| 3932 | `CREATEACAR.GDB` | 4,564 | Paint Booth sponsors/decals list (97 sponsor entries) |
| 3933 | `LOCALE_ENGLISH.LOC` | 4,160 | Locale strings |
| 3938 | `10_EASO.LOC` | 84,452 | OSDK strings incl. 54 `OSDK_EAL_*` EA Locker keys (mirror in `qkl_misc.ast!1_easo.loc`, index 884) |
| 3952 | `PLACEHOLDER.PLR` | 26,248 | **Player profile template** (`[DRIVER] Vehicle File=...`, `[USER] Custom Car=...`) |
| 4081 | **`swappables.ast`** | 5,242,216 | Nested AST: DRIVERPHOTO DDS / NUMBERBIG XPR / logos |
| 4082 | **`vehicles.ast`** | 126,033 | Nested AST: **all `.VEH` driver definitions + `.ALT` colour stubs** |
| 4178–4180 | `sprint|nationwide|craftsman\chevy\chevy_exterior.rsf` | ~700 KB | Garage showroom body copies (same rule) |
| 4242 | `config.ini` | 1,205 | `[VEHICLE MODELS]` filename rule |
| 4285 | `profile.txt` | 474 | Profile settings doc |

`qkl_fe2ig.ast` (1502 files):

| Index | Entry | Unpacked | Role |
|------:|-------|---------:|------|
| 255 | **`paint.ast`** | 54,946,102 | Nested AST containing 5 sub-ASTs (644 paint files) |
| 233–235 | `sprint\sprint.hdv`, `nationwide\nationwide.hdv`, `craftsman\craftsman.hdv` | ~36 KB | Shared series physics (`HDVehicle=` in `.VEH`) |
| 252/316/319/335 | `sprint\{chevy,dodge,toyota,ford}\*_exterior.rsf` | 699,056 each | **The only 4 Sprint Cup car bodies** |
| 328–330 | `sprint|nationwide|craftsman\car_interior.rsf` | ~275 KB | Shared cockpit |
| 340–342 | `...\drivers\models\driverarms.rsf` | ~88 KB | Shared driver arms |
| 253–254, 317–318, 320–321, 336–337 | Nationwide / Craftsman exterior RSFs | 689,680 / 728,368 | Same 4-manufacturer scheme |

`qkl_misc.ast` (4474 files; 107 `.gdb`, 3 `.loc`, 13 `.xml`, 10 `.txt`, 1 `.bin`, plus 3,388 XPR/329 DDS/586 ANM):

| Index | Entry | Unpacked | Role |
|------:|-------|---------:|------|
| 15 | `Career_Sprint.gdb` | 682 | `PlayerDefaultVehicleClasses = NOT: DLC AND: Sprint`, `NumberOfOpponents = 42` |
| 16 | `Career_Sprint_Standard.gdb` | 4,056 | 36-race Sprint season schedule (Event/Track/EventId) |
| 11/13/15/16 | `Career_CRAFTSMAN|Nationwide|Sprint[_Standard].gdb` | 682–4,056 | Series career entry points |
| 156–175 | `SprintTC_1..20.gdb` | ~5.8–6.3 KB | Sprint **team contracts** (career teams, not driver roster) |
| 176 | `TeamContracts.gdb` | 29,798 | Contract list (`ContractID`, `ContractSeries`, `Filename=SprintTC_*.gdb`) |
| 242–256 | `SeasonMode_*.gdb` | 404–4,167 | Season presets |
| 884 / 1126 / 1145 | `1_easo.loc`, `UI_1_easo.loc`, `IONCommon_1_easo.loc` | 65,763 / 1,095 / 977 | OSDK / UI string tables |
| 1289 | `loosefilebootstoragelist.xml` | 450 | Loose-file boot storage evidence |
| 1464 | `qklstoragelist.xml` | 2,186 | Big-file mount hierarchy |
| 4473 | `testDriverPhotoJPG.bin` | 7,132 | **JFIF JPEG** sample driver photo (`FF D8 FF E0 ... JFIF`) |

`paint.ast` (nested inside `qkl_fe2ig.ast`, index 255) contains:

| Sub-AST | Paint files | Content |
|---------|------------:|---------|
| `SPRINT.AST` | 208 | Sprint scheme dirs (`SERIES\MFRSLOT\CAR\CAR-01\PAINT_COL.XPR`, `TEAMOBJECTS.XPR`), `CAR_NUMBERSMALL.XPR`, 4 `CREATE\PLACEHOLDER\PAINT_COL.XPR` |
| `NATIONWIDE.AST` | 156 | Nationwide equivalents |
| `CRAFTSMAN.AST` | 126 | Craftsman equivalents |
| `MAPNUMBERS.AST` | 153 | Flat `<number>_<COT|NATIONAL>_MAPNUMBER.XPR` files (69 COT, 45 NATIONAL, 39 CRAFTSMAN) |
| `MISSING.AST` | 1 | `MISSING\XX\XX\XX-01\PAINT_COL.DDS` fallback |

`vehicles.ast` (nested inside `qkl_boot.ast`, index 4082): **311 entries = 154 `.VEH` + 157 `.ALT`**
(reads as text; exact same structure for all 3 series).
`swappables.ast` (nested inside `qkl_boot.ast`, index 4081): **444 entries** =
`SERIES\MFR\CAR\CAR_DRIVERPHOTO.DDS` (256×256 DXT5, 65,664 B) and
`SERIES\MFR\CAR\CAR_NUMBERBIG.XPR` (256×256 DXT3 XPR2, 65,632 B), plus
`SERIES\MFR\<mfr>_LOGOBIG.XPR` / `_LOGOSMALL.DDS`, `3DICONS`, track logos, etc.
Sprint counts in swappables: 62 DRIVERPHOTO (61 numbered + CREATE) and 61 NUMBERBIG.

---

## 2. Where the roster lives and how each driver maps

### 2.1 The roster file: `vehicles.ast`

Everything that makes a driver selectable is a **UTF-8/ASCII text INI-style entry** inside
`vehicles.ast`. Example `SPRINT\CHEVY\24\24.VEH` (unpacked 890 B):

```ini
HDVehicle=Sprint.hdv
PitBoxGraphics=pit_box_lg.rsf
MapNumberGraphic=24_COT_mapnumber
HeadPhysics=headphysics.ini
Eyepoint=(0.000, 0.000, 0.000)
CameraTarget=(0.000, 0.550, 0.350)
MirrorPos=(0.000, 1.100, 2.300)
SteeringWheelAxis=(0.0, 0.5, 1.0)
Number=24
Team=""
Driver="Jeff, Gordon"
Chassis=""
Classes="NASCAR, Sprint, Chevy, TVFavorite"
Color=(0,90,195)
ChaseRating=95
SpeedShortTrack=96.00
SpeedSuperSpeedway=97.00
SpeedSpeedway=98.00
SpeedRoadCourse=97.00
SpeedQualify=100.00
Consistency=90.0
Fitness=90.0
Intimidation=70.0
Aggression=70.0
Status=90
Reputation=90.0
Courtesy=85.0
CompletedLaps%=97
```

`Driver` is stored `"Last, First"`; UI screens swap/format it for display. Across all `vehicles.ast`
entries the complete key set is:

`Aggression, CameraTarget, ChaseRating, Chassis, Classes, Color, CompletedLaps%, Consistency, Courtesy,
Driver, Eyepoint, Fitness, HDVehicle, HeadPhysics, Intimidation, MakeAbbr*, MapNumberGraphic, MirrorPos,
Number, PitBoxGraphics, Reputation, Speed*, Status, SteeringWheelAxis, Team`
(plus custom-car keys only on `CREATE1.VEH`: `Created, Decals, Details, MakeAbbr, MakeAbbrAlt,
NumberDriver, NumberHeadlight, NumberPassenger, NumberRoof, NumberTaillight, PaintDecal1..3,
SponserHood, SponserLeftQP, SponserRear, SponserRightQP, SponserTrunk`).

**There is no `Model=`, `Body=`, `Rsf=`, `Photo=`, `Paint=` or numeric driver ID key.** Every other
asset is resolved by naming convention from `Series` + manufacturer class + folder token.

`.ALT` files are tiny colour/sponsor stubs (e.g. `SPRINT\CHEVY\24\24-01\01.ALT`, 50 B):

```ini
Color=(0,90,195)
SecColor=(220,36,31)
Sponsor=""
```

### 2.2 Series filters and roster size (`.SRS`)

| Series | `SPRINT.SRS` / `NATIONWIDE.SRS` / `CRAFTSMAN.SRS` | Filter | Default vehicle | Max vehicles | Season / Career |
|--------|---------------------------------------------------|--------|-----------------|-------------:|-----------------|
| Sprint Cup | Series Index 2, `isDefault=1`, CarType `COT` | `AND: Sprint` | `Sprint\Chevy\24\24.veh` | **43** | `SeasonMode_Sprint.gdb` / `Career_Sprint.gdb` |
| Nationwide | Series Index 1, CarType `Stock` | `AND: Nationwide` | `Nationwide\Chevy\5\5.veh` | 43 | `SeasonMode_Nationwide.gdb` / `Career_Nationwide.gdb` |
| Craftsman Truck | Series Index 0, CarType `Stock` | `AND: Craftsman` | `Craftsman\Ford\99\99.veh` | 36 | `SeasonMode_CRAFTSMAN.gdb` / `Career_Craftsman.gdb` |

`Career_Sprint.gdb` (misc entry 15):
```ini
PlayerDefaultVehicleClasses = NOT: DLC AND: Sprint
NumberOfOpponents = 42
SeasonFile = Career_Sprint_Standard.gdb
```
The class-expression syntax (`AND:`, `NOT:`, `OR:` presumably) shows the roster is **queried by
`Classes` strings**, not by a hardcoded index table. `NOT: DLC` proves a DLC class was planned, but
**no entry in `vehicles.ast` contains `DLC`** (verified across all 154 `.VEH`). Career "unlockable"
cars are actually career **team contracts** (`TeamContracts.gdb`, `SprintTC_1..20.gdb`) and/or
Paint Booth custom cars — not additional vehicle roster entries. `Career_Sprint_Standard.gdb` lists
36 events; `SeasonScoringInfo` in `SPRINT.SRS` defines points down to position 43.

### 2.3 Driver mapping (a → e)

| Mapping | Source / convention | Evidence (example: #24 & #111) |
|---------|---------------------|--------------------------------|
| **a) Car number & driver name** | `.VEH` keys `Number=`, `Driver="Last, First"`, `Team=`, `Classes="NASCAR, Sprint, <Manufacturer>[, TVFavorite|NotAI|Create|Walmart_Everyday]"`, `ChaseRating`, stats. Alternate schemes: `.ALT` `Color`/`SecColor`/`Sponsor`. | #24 → `SPRINT\CHEVY\24\24.VEH` (index 187 in `vehicles.ast`), `Driver="Jeff, Gordon"`, classes `NASCAR, Sprint, Chevy, TVFavorite`; #111 → `SPRINT\FORD\111\111.VEH` (index 233), `Driver="Scott, Watkins"`, classes `NASCAR, Sprint, Ford`. |
| **b) Portrait texture** | `qkl_boot.ast!swappables.ast` → `SERIES\MFRSLOT\CAR\CAR_DRIVERPHOTO.DDS` (256×256 DXT5, 65,664 B; 128-byte DDS header + 65,536 B blocks). `CREATE` uses `SPRINT\CHEVY\CREATE\CREATE_DRIVERPHOTO.DDS`. | #24 → `SPRINT\CHEVY\24\24_DRIVERPHOTO.DDS` (65,664 B, 256×256 DXT5); #111 → `SPRINT\FORD\111\111_DRIVERPHOTO.DDS`. |
| **c) Paint / number textures** | Paint scheme: `qkl_fe2ig.ast!paint.ast!<SERIES>.AST` → `SERIES\MFRSLOT\CAR\CAR-01\PAINT_COL.XPR` (1024×1024 DXT1, 720,992 B) and `TEAMOBJECTS.XPR` (512×512, 196,704 B). Alt schemes use `CAR-02` (+ `.ALT` stub `SERIES\MFRSLOT\CAR\CAR-02\02.ALT`). Number textures: `CAR_NUMBERSMALL.XPR` (64×64 DXT3, 16,480 B) in `paint.ast!SPRINT.AST`; `CAR_NUMBERBIG.XPR` (256×256 DXT3, 65,632 B) in `swappables.ast`; map number `MapNumberGraphic` + `.XPR` in `paint.ast!MAPNUMBERS.AST` (32×32 DXT3, 16,480 B). | #24: `SPRINT\CHEVY\24\24-01\PAINT_COL.XPR`, `...\TEAMOBJECTS.XPR`, `24_NUMBERSMALL.XPR`, `SPRINT\CHEVY\24\24_NUMBERBIG.XPR`, `24_COT_MAPNUMBER.XPR`, `.ALT Color=(0,90,195)`; #111: `SPRINT\FORD\111\111-01\*`. Nine cars have 2 schemes (see §3). |
| **d) Manufacturer / 3D body** | `Classes` manufacturer token + `config.ini` `[VEHICLE MODELS] VEH_EXTERIOR_GRAPHICS=EXTERIOR.RSF // actual filename: <manufacturer>_exterior.rsf` → `qkl_fe2ig.ast` `sprint\<mfr>\<mfr>_exterior.rsf` (699,056 B). Shared per series: `sprint\sprint.hdv` (`HDVehicle=`), `sprint\car_interior.rsf`, `sprint\drivers\models\driverarms.rsf`, `sprint\pit_crew\...`. `PitBoxGraphics` refers to `pit_box_{low,med,lg}.rsf`. | #24 → `sprint\chevy\chevy_exterior.rsf` (index 252); #111 → `sprint\ford\ford_exterior.rsf` (index 335); both physics `sprint\sprint.hdv` (index 233). |
| **e) Driver ID / index / UI / online** | **No numeric ID.** The key is the **vehicle file path string**, e.g. `SPRINT\CHEVY\24\24.VEH`, stored in the profile (`PLACEHOLDER.PLR` / `PROFILE-Save`: `Vehicle File="SPRINT\CHEVY\24\24.VEH"`, `Vehicle File Per Series="Sprint,Sprint\Chevy\24\24.VEH,0"`). `selectdriver` ION script calls `mDriverAdapter.GetListDrivers()` / `GetListCarsForDriver()`, keeps `driverKey`/`carKey`, calls `GameChooseDriver`/`GameChooseCarForDriver`, and enforces uniqueness with a session property: **`NETWORK_PROPERTY_DRIVER = "driver"`**; failure text: `has already been chosen by another player. Please choose another driver.` Portraits use `driverPhotos` (36×36-ish? `Std`/`Lrg` swappable image sets) and `driverNumbersLarge`. | Script strings verified in `nascar\screen\generic\selectdriver` (qkl_boot index 119, 533 strings/references); profile save shows `Vehicle File="SPRINT\CHEVY\24\24.VEH"`, `Driver Name="Jeff Gordon"`. |

Image format specs relevant to modding (measured from drivers #24/#111):
`DRIVERPHOTO` is **plain DDS** (`DDS `, 256×256, DXT5, 65,664 B) in `swappables.ast`;
`NUMBERBIG` is **XPR2** (fetch constant at `+0x14 + 40`, 256×256, format code 19 = DXT3);
`NUMBERSMALL` 64×64 DXT3; `MAPNUMBER` 32×32 DXT3; `PAINT_COL` 1024×1024 DXT1 (format 18);
`TEAMOBJECTS` 512×512 DXT1; `CREATE\PLACEHOLDER\PAINT_COL.XPR` 1024×1024 DXT1, 688,224 B.
(`ast_repack.py`'s XPR2/DDS notes apply.)

### 2.4 Representative detailed mappings

| Slot | VEH path / driver | Classes | Driver photo | Paint scheme(s) | Number / map | Body RSF |
|------|-------------------|---------|--------------|-----------------|--------------|----------|
| #24 | `SPRINT\CHEVY\24\24.VEH` — `Jeff, Gordon` (TVFavorite, Chase 95) | `NASCAR, Sprint, Chevy, TVFavorite` | `SPRINT\CHEVY\24\24_DRIVERPHOTO.DDS` | `24-01\PAINT_COL.XPR`, `24-01\TEAMOBJECTS.XPR` | `24_NUMBERBIG.XPR`, `24_NUMBERSMALL.XPR`, `24_COT_MAPNUMBER.XPR` | `sprint\chevy\chevy_exterior.rsf` |
| #29 | `SPRINT\CHEVY\29\29.VEH` — `Kevin, Harvick` (TVFavorite) | `NASCAR, Sprint, Chevy, TVFavorite` | `...\29_DRIVERPHOTO.DDS` | `29-01\*` | `29_NUMBERBIG.XPR`, `29_NUMBERSMALL.XPR`, `29_COT_MAPNUMBER.XPR` | `sprint\chevy\chevy_exterior.rsf` |
| #88 | `SPRINT\CHEVY\88\88.VEH` — `Dale, Earnhardt Jr.` (TVFavorite) | `NASCAR, Sprint, Chevy, TVFavorite` | `...\88_DRIVERPHOTO.DDS` | **`88-01` + `88-02`** | `88_NUMBERBIG/SMALL`, `88_COT_MAPNUMBER` | `sprint\chevy\chevy_exterior.rsf` |
| #111 | `SPRINT\FORD\111\111.VEH` — `Scott, Watkins` (generic fictional, Chase 0) | `NASCAR, Sprint, Ford` | `SPRINT\FORD\111\111_DRIVERPHOTO.DDS` | `111-01\PAINT_COL.XPR`, `111-01\TEAMOBJECTS.XPR` | `111_NUMBERBIG/SMALL`, `111_COT_MAPNUMBER` | `sprint\ford\ford_exterior.rsf` |
| #119 | `SPRINT\DODGE\119\119.VEH` — `Wayne, Dwight` (generic fictional) | `NASCAR, Sprint, Dodge` | `...\119_DRIVERPHOTO.DDS` | `119-01\*` | `119_*` | `sprint\dodge\dodge_exterior.rsf` |
| #143 | `SPRINT\DODGE\143\143.VEH` — `Chris, McKee` (generic fictional) | `NASCAR, Sprint, Dodge` | `...\143_DRIVERPHOTO.DDS` | `143-01\*` | `143_*` | `sprint\dodge\dodge_exterior.rsf` |
| #101 | `SPRINT\CHEVY\101\101.VEH` — `Mike, Sparks` (Walmart_Everyday fictional) | `NASCAR, Sprint, Chevy, Walmart_Everyday` | `...\101_DRIVERPHOTO.DDS` | `101-01\*` | `101_*` | `sprint\chevy\chevy_exterior.rsf` |
| #008 | `SPRINT\CHEVY\008\008.VEH` — `Jesse, Clemons` (NotAI fictional) | `NASCAR, Sprint, Chevy, NotAI` | `...\008_DRIVERPHOTO.DDS` | `008-01\*` | `008_*` | `sprint\chevy\chevy_exterior.rsf` |
| CREATE | `SPRINT\CHEVY\CREATE\CREATE1.VEH` — `Created, Driver 1` | `NASCAR, Sprint, Chevy, NotAI, Create` | `SPRINT\CHEVY\CREATE\CREATE_DRIVERPHOTO.DDS` | `SPRINT\CHEVY\CREATE\PLACEHOLDER\PAINT_COL.XPR` (688,224 B) | none (runtime-generated) | `sprint\chevy\chevy_exterior.rsf` |
| Pace car | `SPRINT\PACECAR\PACECAR.VEH` — `pace car` (`Number=00`) | `NASCAR` only | — | — | — | (pacecar body in misc: `PaceCar_exterior.rsf`) |

---

## 3. Full Sprint Cup slot inventory (Q2 evidence)

`vehicles.ast` filtered by `SPRINT\` has **63 `.VEH` entries**:

- **40 `TVFavorite` real drivers** (`Classes="NASCAR, Sprint, <Mfr>, TVFavorite"`, `ChaseRating` 5–95)
- **21 fictional/generic slots**:
  - 19 plain generic (`Classes="NASCAR, Sprint, <Mfr>"`, `ChaseRating=0`, low stats):
    `#010 Winston Kelley`, `#145 Daryl Sykes`, `#151 Todd Peterson`, `#175 Bucky Oliver`, `#179 Walt Espnoza` (Chevy);
    `#119 Wayne Dwight`, `#132 Wally Blake`, `#143 Chris McKee`, `#184 Danny Randolph`, `#199 Michael Fernandez` (Dodge);
    `#111 Scott Watkins`, `#141 Wade Sanders`, `#142 Conway Sterling`, `#153 Andrew Kate` (Ford);
    `#137 Eric Figgins`, `#144 Paul Brooks`, `#169 Bruce Payne`, `#174 Kip Branch`, `#178 Greg Quick` (Toyota)
  - `#008 Jesse Clemons` (`NotAI`)
  - `#101 Mike Sparks` (`Walmart_Everyday`, Walmart promotional driver)
- **1 `CREATE` custom-car slot** (`NASCAR, Sprint, Chevy, NotAI, Create`, `SPRINT\CHEVY\CREATE\CREATE1.VEH`)
- **1 pace car** (`SPRINT\PACECAR\PACECAR.VEH`, `Classes="NASCAR"`, no `Sprint` class → excluded by `AND: Sprint`)

So there are **62 driver-select entries** for Sprint (61 numbered + CREATE) and **61 numbered
cars**, with two duplicate display numbers due to folder suffixes: `FORD 21` / `FORD 21B` both
`Number=21` (Jon Wood / Marcos Ambrose) and `TOYOTA 44` / `TOYOTA 44B` both `Number=44` (Dale
Jarrett / David Reutimann). Manufacturers: Chevy 20 (incl. CREATE), Dodge 16, Ford 13, Toyota 13,
plus pacecar.

40 real drivers (`TVFavorite`): `01 Regan Smith, 07 Clint Bowyer, 1 Martin Truex Jr., 10 Patrick
Carpentier, 11 Denny Hamlin, 12 Ryan Newman, 15 Paul Menard, 16 Greg Biffle, 17 Matt Kenseth,
18 Kyle Busch, 19 Elliott Sadler, 2 Kurt Busch, 20 Tony Stewart, 21 Jon Wood, 21B Marcos
Ambrose, 24 Jeff Gordon, 26 Jamie McMurray, 28 Travis Kvapil, 29 Kevin Harvick, 31 Jeff Burton,
38 David Gilliland, 40 Dario Franchitti, 41 Reed Sorenson, 42 Juan Pablo Montoya, 43 Bobby
Labonte, 44 Dale Jarrett, 44B David Reutimann, 45 Kyle Petty, 48 Jimmie Johnson, 5 Casey
Mears, 55 Michael Waltrip, 6 David Ragan, 77 Sam Hornish Jr., 8 Mark Martin, 83 Brian Vickers,
84 AJ Allmendinger, 88 Dale Earnhardt Jr., 9 Kasey Kahne, 96 JJ Yeley, 99 Carl Edwards`.

**Other series (same data-driven scheme):**

| Series | `.VEH` entries | Numbered cars | Real (TVFavorite) | Fictional/generic | CREATE | Pace car | Paint scheme dirs | Max grid |
|--------|---------------:|--------------:|------------------:|------------------:|-------:|---------:|------------------:|---------:|
| SPRINT | 63 | 61 | 40 | 21 (19+N1+W1) | 1 | 1 | 70 (9 cars have `-02`) | 43 |
| NATIONWIDE | 50 | 48 | 16 | 32 (31 generic + 1 Walmart) | 1 | 1 | 50 | 43 |
| CRAFTSMAN | 41 | 39 | 4 | 35 (34+1 Walmart) | 1 | 1 | 39 | 36 |

(Exact breakdown from `roster_inspect.py --summary`: Nationwide kinds = 16 TVFavorite, 31 generic,
1 Walmart, 1 CREATE, 1 pacecar; Craftsman kinds = 4 TVFavorite, 34 generic, 1 Walmart, 1 CREATE,
1 pacecar. There is no `NotAI` entry outside Sprint #008/CREATE in the other series.)

**Unlockables / DLC:** No vehicle entry has a `DLC` class. `Career_Sprint.gdb` filters with
`NOT: DLC AND: Sprint`, so the engine class system supports a DLC token, but shipping data has no
DLC cars. Career/unlockable teams are contracts (`TeamContracts.gdb` + `SprintTC_01..20.gdb`,
`TruckTC_*`, `NationwideTC_*`) and Paint Booth custom cars; they do not add roster vehicles.
`MaximumNumberOfVehicles = 43` caps a race grid (player + 42 opponents, matching
`NumberOfOpponents=42`); it does not cap the roster count.

**Replace only fictional vs all:** Every `.VEH`, `.ALT`, DDS/XPR and `PAINT_COL.XPR` entry is
plain data; there is no protected/read-only slot. Replacing only the **21 fictional slots** keeps
the 40 real drivers and gives 21 Piston Cup cars in-place; replacing all 61 numbered slots (plus
optionally CREATE) yields a full 43-car Piston Cup field by leaving ~18 vanilla names or
reassigning the remainder. **Minimal-conflict approach:** keep each slot's `SERIES\MFR\CAR\`
path/folder token unchanged (the online driver key), but edit `Number=`, `Driver=`, stats and
replace that slot's `DRIVERPHOTO.DDS`, `PAINT_COL.XPR`, `TEAMOBJECTS.XPR`, `NUMBERBIG.XPR`,
`NUMBERSMALL.XPR`, `MAPNUMBER` (and `.ALT` colours). The visible number on the car/number
textures can be anything (e.g. 95, 86, 43); the folder token (`111`, `24`, …) is only the
identity/key. To avoid material/mesh mismatch, also choose a manufacturer class that matches the
Piston Cup body you assign (only 4 bodies exist — see Q3).

**What happens in a NOBK.Online multiplayer session if someone picks a modded slot:**

Evidence from `selectdriver` (qkl_boot index 119):
- `mDriverAdapter.GetListDrivers()` builds the selectable driver list; `driverKey` is the
  identity; the chosen `driver` is stored in the session property
  `NETWORK_PROPERTY_DRIVER = "driver"`.
- The lobby enforces unique driver keys: on conflict it shows
  `" has already been chosen by another player. Please choose another driver."`
  (`GameChooseDriver` / `_DriverAccepted` flow).
- Car selection then uses `GetListCarsForDriver` + `carKey` (`GameChooseCarForDriver`);
  `_RefreshImages` loads swappable images for the driver/car keys.
- The profile (`PLACEHOLDER.PLR` / `PROFILE-Save`) stores the driver as a **path string**
  (`Vehicle File="SPRINT\CHEVY\24\24.VEH"`), and each client resolves assets from its **own local
  game files**. NOBK's server relays session/peer data and hosts matchmaking; per README the
  online hooks/lobby/server code are not published, but the game's session property is a string,
  not a server-side asset pack.

Practical outcomes:
- **All players install the same patched `.ast` files (in-place replacements):** clean. Everyone
  sees the Piston Cup driver/name/paint/number/portrait; uniqueness still works by path key; AI
  stats are local; physics uses the shared `Sprint.hdv` (same for every Cup car), so racing stays
  compatible. No new keys are introduced, so vanilla server/room logic remains valid.
- **Only one player modded (in-place replacement):** no missing-key failure; the modded client
  sees Piston Cup art/name, vanilla clients see the original driver (#111 Scott Watkins etc.) for
  the same key. The session is consistent in IDs and physics; visuals/names differ per client.
- **New `.VEH` paths added to `vehicles.ast` (e.g. `SPRINT\PC\95\95.VEH`):** only clients with the
  patched `vehicles.ast` list that driver. If a vanilla host cannot resolve the key, the choice
  fails/falls back or appears on the modded client with missing assets (vanilla has a
  `MISSING.AST` placeholder in `paint.ast`, plus missing DRIVERPHOTO/NUMBERBIG fallbacks in UI).
  Mixed rooms should therefore be prevented by a mod tag (Q5), or new drivers restricted to
  private/full-mod rooms.
- **Current room size limit:** README states online rooms take up to **16 drivers today**, while
  full 43-car grids are being worked on. Game data already supports 43 (`SRS` max 43,
  `NumberOfOpponents=42`, 43 scoring rows), so a 43-car Piston Cup field needs NOBK's 43-car lobby
  work (Q5).

---

## 4. Explicit Q1–Q5 answers

### Q1 — Can we add new drivers directly in pure `.ast` asset files (without touching default.xex / nascar09.exe)? Is the driver table fixed-size / hardcoded / synced by driver ID?

**Addable in data, but via archive replacement/rebuild, not via loose files.** Evidence:

1. The roster is entirely in `qkl_boot.ast!vehicles.ast` as text `.VEH` entries with `Classes=...`;
   `SPRINT.SRS` selects the roster via `Series Filter Properties = AND: Sprint`;
   `Career_Sprint.gdb` uses `PlayerDefaultVehicleClasses = NOT: DLC AND: Sprint`. No numeric driver
   table is needed by the data; the UI calls `GetListDrivers()` and records `driverKey`/`carKey`
   strings. The profile stores `Vehicle File` path strings.
2. There is **no fixed-size driver slot table in the assets** (`vehicles.ast` TOC is just `files`
   count, and the BGFA TOC can be rebuilt with any count). The practical cap is
   `MaximumNumberOfVehicles = 43` per race grid in the `.SRS`, not a list-length cap; the number of
   entries could be extended by repacking `vehicles.ast` (plus matching `swappables.ast`,
   `paint.ast`, `mapnumbers.ast` entries) and `qkl_boot.ast`'s entry table if needed. We verified
   entry name hashing is `FNV-1a-64(name.upper())` stored LE, so added entries can be indexed
   exactly like stock ones.
3. **No loose-file/override mechanism in the shipped game.** The game reads `.ast` bigfiles via
   its big-file storage layer; `loosefilebootstoragelist.xml` only points at developer `TIB:\GameData`
   paths on the original build and the shipping ISO has no such files. On the NOBK PC port the game
   can be pointed at an extracted folder (game_data_root) or ISO; therefore a mod ships by
   replacing the patched `.ast` files (or via a new NOBK overlay hook — Q5). Because
   `qkl_boot.ast` also contains `shaders.ast` etc., patching only `vehicles.ast` inside a rebuilt
   `qkl_boot.ast` keeps shader scanning valid (`regpu/src/nascar_static_shaders.cpp` scans
   `qkl_boot.ast`; shader hashes in `userdata/cache/regpu/nascar_static_shaders.bin` remain valid
   because the shader bytes are unchanged).
4. **Online sync is by driver ID string, not numeric ID.** `NETWORK_PROPERTY_DRIVER = "driver"`
   carries the selected driver key; uniqueness is checked against other players' chosen keys.
   NOBK.Online's server-side room/match code is not public, but no asset or roster table is
   uploaded — each client uses its own local `.ast` assets. Therefore added driver keys are only
   valid when every client in the room has the same modified `vehicles.ast` (and assets). For
   mixed vanilla/modded play, replace existing keys in place.

**Verdict:** Pure `.ast` asset modding **can add new drivers** without modifying `default.xex` or
`nascar09.exe`, **provided** (a) all required entries are added to the right nested archives
(`vehicles.ast`, `swappables.ast`, `paint.ast!<SERIES>.AST`, `paint.ast!MAPNUMBERS.AST`), (b) the
BGFA archives are rebuilt with recomputed FNV-1a-64 hashes and valid offsets/sizes, and (c) the
patched `.ast` files are delivered to the game (extracted game folder or NOBK hook). For
`NOBK.Online`, in-place replacement of existing slots is the only clean mixed-client option;
adding brand-new keys requires all clients to share the mod and ideally a room mod tag.

### Q2 — Total Sprint Cup driver slots, replaceable subset, online behaviour

Answered in §3 above. Short form: **63 `.VEH` entries** = 61 numbered cars (40 real `TVFavorite`
+ 21 fictional/generic) + 1 `CREATE` custom slot + 1 pace car. **Zero DLC-tagged slots.**
All are replaceable data; 21 fictional slots are the safe minimal-overwrite set (or replace
more/all to get a full 43-car Piston Cup field). In NOBK.Online, driver keys are locked per
session (`"has already been chosen..."`) and sent as the `driver` session property; in-place
replacements keep keys valid for vanilla clients (they see vanilla names/art), while new keys
only work when all clients share the same patched archives.

### Q3 — Arbitrary custom `.rsf` per driver?

**Not in vanilla.** Binary evidence:
- `vehicles.ast` key list (§2.1) has **no model/body/paint-path key**.
- `config.ini` (`qkl_boot.ast` index 4242) defines the body filename rule:
  ```ini
  [VEHICLE MODELS]
  VEH_EXTERIOR_GRAPHICS=EXTERIOR.RSF            // The actual filename is: <manufacturer>_exterior.rsf
  VEH_INTERIOR_GRAPHICS=CAR_INTERIOR.RSF
  VEH_DRIVERARM_GRAPHICS=DRIVERARMS.RSF
  ```
- Only **4 Sprint exterior RSFs** exist in `qkl_fe2ig.ast`:
  `sprint\chevy\chevy_exterior.rsf` (idx 252), `sprint\dodge\dodge_exterior.rsf` (316),
  `sprint\toyota\toyota_exterior.rsf` (319), `sprint\ford\ford_exterior.rsf` (335), all 699,056 B.
  The body RSF material slots referenced by paint textures are `PAINT_COL`, `TEAMOBJECTS`,
  `NUMBERSMALL` (strings inside exterior RSFs confirmed by the scan: `paint_col`, `teamobjects`).
- Manufacturer comes from the `Classes` token (`Chevy`/`Dodge`/`Ford`/`Toyota`); the folder
  `SERIES\MFR\` and `Classes` mfr are consistent.
- Interior (`sprint\car_interior.rsf`), arms (`sprint\drivers\models\driverarms.rsf`) and physics
  (`sprint\sprint.hdv`) are shared per series.
- `paint.ast` has `CREATE\PLACEHOLDER\PAINT_COL.XPR` templates per manufacturer (4 × 688,224 B)
  for custom cars, not per-driver models.

**Implication:** With pure data you can only assign one of the 4 manufacturer bodies (or repack
those 4 RSFs, yielding max 4 distinct bodies, shared by every car of that manufacturer in the
series). **10+ unique Piston Cup bodies requires a native hook** (e.g. read an optional
`ExteriorModel=` field in `.VEH` and redirect `sprint\<mfr>\<mfr>_exterior.rsf` to
`sprint\pistoncup\<driver>.rsf`), or swapping bodies per manufacturer/slot at pack-build time if
only 4 unique bodies are acceptable for the first release. A custom body must keep the standard
material names (`PAINT_COL`, `TEAMOBJECTS`, `NUMBERSMALL`) so paint/number textures bind.

### Q4 — "Yeni / Araç Yükle" (New / Load Car) / Paint Booth / Custom Car on Xbox 360 and NOBK.Online

Evidence:
- Turkish `resources/lang/tr.txt` (74,661 B, 1,186 texts loaded by NOBK per `run.log`
  `[text] language: Turkish`) contains localization overrides only (no roster list): `Boya
  Atölyesi` (Paint Booth), `PİLOT GARAJI` (Pilot Garage), `PİLOTU DÜZENLE` (Edit Driver),
  `Yeni / Araç Yükle` (`h:e14938dd70a4be3e`, "New / Load Car"), confirmation
  `Yeni bir araç oluşturmak ya da araç yüklemek istediğine emin misin? ...`, `KAYDET / YÜKLE / SİL`
  (Save / Load / Delete), plus many `OSDK_EAL_*` EA Locker upload/download strings.
- The Paint Booth is the Create-a-Car editor (`nascar\screen\createacar\hub`, `selectseries`,
  `cacintro`, `drawerpopup`; `nascar\screen\mynascar\driverinformation` for names/number/photo).
  `CREATEACAR.GDB` (qkl_boot 3932) lists 97 sponsors/decals; `testDriverPhotoJPG.bin` in
  `qkl_misc.ast` (entry 4473, 7,132 B) is a JFIF JPEG sample used for custom driver photos
  (`Driver Photo=""` profile field; `MyNASCAR / Edit Driver` supports a photo).
- Vehicle template `SPRINT\CHEVY\CREATE\CREATE1.VEH` (vehicles.ast; 1,347 B) has:
  - `Number=CREATE`, `Driver="Created, Driver 1"`, `Classes="NASCAR, Sprint, Chevy, NotAI, Create"`,
    `Created=1`, `Color=(50,50,50)`, `MakeAbbr="cot"`, `MakeAbbrAlt="cot"`.
  - texture layer rectangles: `PaintDecal1..3`, `Details`, `Decals` (0,0,1024,1024),
    `NumberRoof`, `NumberDriver`, `NumberPassenger`, `SponserHood`, `SponserTrunk`, `SponserRear`,
    `SponserRightQP`, `SponserLeftQP`, `NumberHeadlight`, `NumberTaillight`.
  - a `PLACEHOLDER` paint template per manufacturer in `paint.ast!SPRINT.AST`
    (`SPRINT\{CHEVY,DODGE,FORD,TOYOTA}\CREATE\PLACEHOLDER\PAINT_COL.XPR`, 688,224 B each) and
    `swappables.ast` `SPRINT\CHEVY\CREATE\CREATE_DRIVERPHOTO.DDS`; `paint.ast` `MISSING.AST`
    provides `MISSING\XX\XX\XX-01\PAINT_COL.DDS`.
  - Profile storage: `[USER] Custom Car=""` in `PLACEHOLDER.PLR`; live `PROFILE-Save` shows
    `Custom Car=""`, `Last Name="Driver"`, `Car Number="100"`, `Driver Photo=""`,
    `Paint Scheme Index="0"`, `AI Paint Scheme Selection="1"`, `Series="SPRINT"`. Custom liveries
    are composited at runtime from the placeholder + player decal/paint layers + number/sponsor
    quads using those coordinates; saved profile holds the custom car identity/data.
- "Yükle" online = **EA Locker** (`online\locker` qkl_boot 131, `online\uploadfile` 132,
  `online\locker\scriptpod`). `qkl_boot.ast!10_EASO.LOC` (84,452 B; mirrored in
  `qkl_misc.ast!1_easo.loc`, 65,763 B) contains **54 `OSDK_EAL_*` keys**: `OSDK_EAL_UP=Upload`,
  `OSDK_EAL_DOWN=Download`, `OSDK_EAL_UPLCONT`, `OSDK_EAL_SUCCESSUPLF`,
  `OSDK_EAL_DOWNLOADED`, `OSDK_EAL_OVERWRITE_PROMPT`, `OSDK_EAL_NO_SPACE`, etc. The UI strings
  include `EA Locker/Upload File`, `LOCKER_ADAPTER_NAME`, `mLockerAdapter`. On Xbox 360 this is
  EA's online storage service (OSDK EAL XHR/http flow); in `ChunchunQ/nascar09recomp`, README
  explicitly states online parts (NOBK.Online sign-in, lobby, peer links, updates, servers) are
  not published, and the sample `run.log` contains OSDK lobby/relay activity but **no EAL/Locker
  network lines**. So:
  - **Offline/local:** Create-a-Car/Paint Booth works entirely from local game data + profile
    save; `Yeni / Araç Yükle` opens the new/load-car flow (new custom car or load a saved car
    file via memory-card save screens `mynascar\load` using `GameLoadFile`/`GetListFiles`).
  - **Online upload/download:** depends on NOBK emulating the OSDK EAL endpoints (or a replacement
    locker service); nothing in the disc data provides a P2P/custom-car sharing channel. For our
    Piston Cup mod we do **not** need Paint Booth — replacing `.ast` assets directly is cleaner;
    Paint Booth's `CREATE` slot can be left as-is or skinned via the 4 `PLACEHOLDER\PAINT_COL.XPR`
    templates if desired.

### Q5 — Minimal, clean native hooks if NOBK adds Piston Cup / general mod support

The recomp is a native x86-64 port (`rexglue`/ReXGlue + ReGPU). The public repo
(`ChunchunQ/nascar09recomp`) includes `game/src/nascar_hooks.h`, `game/config/nascar_hooks.toml`,
`game/src/nascar09_app.h`, `game/src/f1/nascar_f1_rows.cpp`, `regpu/src/nascar_static_shaders.cpp`,
`regpu/src/regpu_graphics_system.cpp`, and `f1-panel/`. The game can load from a folder or ISO
(`nascar_game_path` / `NASCAR_GAME_DIR`, `FinalizePaths` in `nobk_setup.cpp`); the guest kernel
logs file access through `[krnl]` VFS (`NtCreateFile`/`NtQueryDirectoryFile`); assets are read
from `.ast` entries via the guest big-file/zlib reader (`sub_8240AEA8` outer asset request and
`sub_824164B8` zlib entry reader, already hooked for allocation retry in `nascar_hooks.h`).

Recommended minimal features (in order of effort/impact):

1. **Mod-pack overlay for the big files (must-have; pure host-side can be minimal)**
   - Define `mods/<mod_id>/mod.toml` with `id`, `name`, `version`, `hash` (hash of manifest +
     override list), `requires_game_sha256`, and override list.
   - Preferred: **sparse BGFA overrides** — pack contains only changed entries, laid out as
     `overrides/qkl_boot.ast!vehicles.ast`, `overrides/qkl_boot.ast!swappables.ast`,
     `overrides/qkl_fe2ig.ast!paint.ast!SPRINT.AST`, etc. On start, merge them into
     `userdata/cache/mods/<mod_id>/qkl_boot.ast` / `qkl_fe2ig.ast` (using the BGFA layout above;
     FNV-1a-64 hash; cache keyed by mod hash) and point the game's `game_data_root`/VFS at that
     merged folder (or intercept reads of `qkl_boot.ast` / `qkl_fe2ig.ast`).
   - Simplest fallback: mod ships patched full `qkl_boot.ast`/`qkl_fe2ig.ast` (and optionally
     `qkl_misc.ast`), launcher swaps `game_data_root` to `mods/<id>/game/`; `nascar_static_shaders`
     must scan the modded `qkl_boot.ast` (it uses `NASCAR_GAME_DIR`, so it follows automatically;
     clear `userdata/cache/regpu/nascar_static_shaders.bin` only if shaders changed — Piston Cup
     doesn't change shaders).
   - Optional subsequent layer: use the existing **loosefile storage** mechanism
     (`type="loosefile"` + `priority`, see `loosefilebootstoragelist.xml`) by hooking the
     storage-list parser / asset-open to add `<storage name="mods/<id>/assets" type="loosefile"
     priority="100" extensions="true">` (or map `TIB:` to a host path) so even individual
     `.VEH`/`.DDS`/`.XPR` files can override without repacking.Requires identifying the storage
     lookup (candidate hooks around the asset request path `sub_8240AEA8` / `sub_824164B8`).
   - Why this is clean: no changes to `default.xex` binary or recompiled guest code; mod packs
     contain only user-generated/modified entries, no EA assets required in the pack if built from
     the user's own ISO.

2. **Per-driver body model hook (needed for 10+ unique Piston Cup bodies)**
   - Extend `.VEH` parser with optional `ExteriorModel=<name>.rsf` (and optionally
     `InteriorModel=`) or a manifest mapping `driver_key -> rsf`. Hook the code that builds the
     exterior path from `config.ini`'s `VEH_EXTERIOR_GRAPHICS` rule
     (`sprint\<mfr>\<mfr>_exterior.rsf`) to substitute the per-driver entry from
     `mods/<id>/models/<name>.rsf` (or a new `qkl_fe2ig.ast` entry). Keep paint material names
     (`PAINT_COL`, `TEAMOBJECTS`, `NUMBERSMALL`) so existing paint/number assets bind.
   - Fallback without new hooks: replace the 4 `<mfr>_exterior.rsf` files (4 body shapes max) or
     repurpose the 4 manufacturer classes as 4 body families.
   - Physics remains shared `Sprint.hdv` unless the mod also ships per-driver HDV hooks
     (`HDVehicle=` already exists in `.VEH` — a `.veh` can point to another series HDV file in
     `qkl_fe2ig.ast` if a pack adds one! That key IS already data-driven; only the visual RSF
     lacks a per-driver key).

3. **Online room mod tag + matching (server side + client session properties)**
   - Add session/room properties next to the existing `driver` property (`NETWORK_PROPERTY_DRIVER`)
     such as `mod=<id>` and `mod_hash=<sha256-of-manifest>` (plus `mod_name` for display).
   - NOBK.Online server: filter quick-match by mod hash; only let clients with the same hash join
     a room (or explicit "allow modded" setting); show `[Piston Cup 2006]` badge in room browser;
     optionally serve the mod manifest/pack URL on join prompt; keep vanilla ranked rooms
     mod-free.
   - Optional server-side validation: accept only driver keys present in the manifest's
     `vehicles.ast` (prevents new-driver keys in vanilla rooms and catches missing packs).
   - Scale room capacity to **43 drivers** for Sprint (game SRS already allows 43, scoreboard
     43 positions, `NumberOfOpponents=42`); current NOBK README says 16 drivers today / full
     43-car grids in progress. A 43-car Piston Cup field needs that anyway.

4. **F1 panel integration**
   - Add cvar `nascar_mod` (e.g. `"none"` / `"pistoncup2006"`) in `nascar09.toml`.
   - In `game/src/f1/nascar_f1_rows.cpp` `Options()`, add one row (SETTINGS tab `tab=0` or a new
     MODS tab) with values `Off` / `Piston Cup 2006`; `SetAndSave("nascar_mod", v, true)` with
     hint "Applies at the next start" and picture/thumbnail via `resources/previews/...`
     (`preview_dir` / `preview_value` pattern already supported by `Option`), and show active mod
     id/version/hash + online compatibility in the hint or an ONLINE tab status row.
   - `OnPreSetup`/`ApplyStartSettings` selects the cached merged game folder for the chosen mod
     before any `.ast` is opened. Since `.ast` loading happens at boot, a restart is the reliable
     apply path (like `Skip intros`/`Language` rows already marked "Applies at the next start").
   - Display in-game/driver select automatically follows because the game reads the patched
     assets; no ION script edits needed.

5. **Optional quality-of-life**
   - Mod-info indicator in F1 ONLINE/status; "Piston Cup 2006" pack version in lobby room name.
   - If NOBK prefers not to touch game files at all, an alternative driver-name override hook
     could rewrite strings returned from `GetListDrivers()` / `GetDriverDetails()` (ION driver
     adapter); but asset overlay is simpler and covers portraits, paint, numbers, and bodies.
   - For reshaped body RSF files, ensure ReGPU shader cache does not break (same material names,
     same shader set) — no extra shader work expected from `.rsf` mesh/texture swaps.

---

## 5. Evidence appendix / reproduction notes

- **ISO / run.log / NOBK layout** (`D:\Games\NASCAR09-NOBK-Online\run.log`): confirms game
  loads `NASCAR 09 (Europe).iso` as game files, reads `qkl_*.ast` through VFS, NOBK.Online
  sign-in/match relay (`159.195.86.133:3664`) active; no EA Locker requests appear; `resources/lang/tr.txt`
  supplies Turkish UI text overrides (1,186 texts). `resources/nobk_version.txt` lists the 2026.12.24
  build (P2P direct connections, etc.).
- **`resources/lang/tr.txt` check:** contains UI localization overrides only; the only driver-like
  name is **Jeff Gordon**, in `CLIPPYCONFIG.INI` tutorial mentor lines (`GORDON ARŞİVİ`,
  `Gordon'a Sor`), not the roster. Roster names live in `vehicles.ast`, not `tr.txt`.
- **`qkl_boot.ast` text/XML/GDB/LOC entries** found by script: `LOCALE_ENGLISH.LOC`,
  `10_EASO.LOC`, `profile.txt`, `config.ini`, `CREATEACAR.GDB`, `SPRINT/NATIONWIDE/CRAFTSMAN.SRS`,
  77 `DECHALLENGE*.INI` (reference `.veh` in challenge configs), 17 `*.xml`, 81 `*.ini`,
  `PLACEHOLDER.PLR`, `vehicles.ast`, `swappables.ast`, etc.
- **`qkl_misc.ast` entries:** 107 `.gdb` (Career/Season/Team/Sponsorship), 13 `.xml`, 10 `.txt`,
  3 `.loc`, 1 `.png`, 1 `.bin` (`testDriverPhotoJPG.bin`), plus 3,388 XPR / 329 DDS / 586 ANM.
  Key: `Career_Sprint.gdb` (15), `Career_Sprint_Standard.gdb` (16), `SponsorContracts.gdb` (17),
  `TeamContracts.gdb` (176), `SprintTC_1..20.gdb` (156–175), `SeasonMode_Sprint_Preset1..3.gdb`
  (254–256), `loosefilebootstoragelist.xml` (1289), `qklstoragelist.xml` (1464),
  `testDriverPhotoJPG.bin` (4473).
- **`qkl_fe2ig.ast` entries:** `paint.ast` (255; `SPRINT.AST` 22,209,520 B unpacked, nested),
  3 `.hdv` (233–235), 3 damage `.ini`+blendmaps, 4 Sprint exterior RSFs (252/316/319/335),
  `sprint\car_interior.rsf` (328), `sprint\drivers\models\driverarms.rsf` (340),
  pit crew models, etc.
- **`default.xex`** was not needed/disassembled here; all roster/hook claims come from the
  shipped data assets, the ION UI script packages, profile files, and the public NOBK port
  sources/docs. The `nascar09recomp` inline hooks referenced for context:
  `sub_824164B8` asset zlib reader, `sub_8240AEA8` asset destination allocation, texture holders
  `sub_82561778`/`sub_825674D8`, `sub_82364900` player vehicle physics step, `nascar_f1_rows.cpp`
  `Options()` row model, `regpu/src/nascar_static_shaders.cpp` `qkl_boot.ast` scanning.
- **`roster_inspect.py` verification:** `--summary` counts (SPRINT 63 / 61 numbered / 40 real /
  21 fictional / 1 CREATE / 1 pacecar; Nationwide 50/48/16/32/1/1; Craftsman 41/39/4/35/1/1),
  `--driver 24/29/88/111/119/143/101/CREATE` detail, `--json` parse, asset check reports
  **0 missing assets** across all numbered cars and CREATE in Sprint. All driver mapping entries
  resolve inside the archives; only the non-selectable pace car has no driver assets.
