# NASCAR 09 (Xbox 360) - Hard Limits for Drivers, a 5th Manufacturer and a 4th Series

Research target: `D:\Games\NASCAR09-NOBK-Online\Game_Extracted_Vanilla\default.xex`
(decoded), `qkl_boot.ast`, `qkl_fe2ig.ast`, and the NOBK host binary
`D:\Games\NASCAR09-NOBK-Online\nascar09.exe` (read-only).
Scope: what can be done **purely in `.ast` data**, and where the shipped
guest code is hardcoded.

## Method / important note on `nascar09.exe`

`nascar09.exe` is the ReXGlue/NOBK x86-64 host + **statically recompiled guest
code**, but it does **not** contain the Xbox 360 `.rdata` strings as plain
text (`SPRINT.SRS`, `vehicles.ast`, `Chevy`, etc. are not in the PE). The
guest image (`default.xex`, XEX2, retail key, "basic" compression) was decoded
offline into a mapped guest image at `0x82000000`; all guest addresses below
are addresses in that image (`0x82xxxxxx`). Host/NOBK hook evidence uses
x86-64 addresses in `nascar09.exe` (`0x143xxxxxx`). The AST files were read
with `tools/nascar09/bgfa.py`.

---

## Verdicts

| Experiment | Verdict | Short reason |
|---|---|---|
| **1. 62nd+ driver** (`SPRINT\FORD\95\95.VEH` etc., existing manufacturer) | **YES - pure `.ast`** | The vehicle loader enumerates all `.VEH` files and allocates `N_VEH + 50` records dynamically; there is no fixed 64/128/256 roster cap. The `.DVH` second pass alone is capped at **50**. The only hard cap is `MaximumNumberOfVehicles = 43` **per race grid** in the `.SRS`, not per roster. |
| **2. 5th manufacturer + custom `.rsf` body** | **YES for the custom 3D body / on-track + driver-select rendering; NEEDS NOBK HOOK (or guest patch) for a first-class 5th manufacturer in the UI/registry** | Exterior/interior/driver-arm/paint/photo paths are derived dynamically from the vehicle path (`Sprint\<Mfr>\<Mfr>_EXTERIOR.RSF`), so a new folder + `.rsf` loads with no 4-manufacturer check. But the manufacturer **registry/logo/list** is hardcoded to exactly `Chevy, Dodge, Ford, Toyota` (ids 0..3): `GetListManufacturers`, `manufacturerKey`, `manufacturerLogosLarge/Small`, and the Create-a-Car/Paint Booth manufacturer picker only know 4. |
| **3. 4th series `PISTONCUP.SRS`** | **YES - pure `.ast`** (content/GDBs needed for career/season) | Series Manager enumerates all `*.SRS` files by extension hash, `AddSeries` accepts any unique integer `Series Index` (use 3), `GetListSeries` and `GetListCreateACarSeries` both iterate the manager count dynamically, and `GameChangeSeries` supports arbitrary indices (per-mode selection table has 8 slots). No 3-series count cap found. |

---

## 1. Driver count limit (Experiment 1)

### 1.1 Vehicle loader - no `.VEH` cap

- Extension hash table in guest `.rdata` at `0x82006cb8`:
  - `0x810adea0` -> `VEH`
  - `0x810adea1` -> `DVH`
  - `0x48a9bc21` -> `SRS` (at `0x82006bc8`)
- `.VEH` load pass (`0x82249b68`, called from startup `0x82249de8`):
  1. `0x821e5308(fileSystem, 0x810adea0)` counts all `.VEH` files.
  2. `r29 = count + 0x32` (count + 50); allocates `r29 * 0x6e0` bytes
     (`0x82601648`); zero/constructs `r29` vehicle records of size `0x6e0`.
     The only check is an allocation-overflow guard (`0x25003c82`).
  3. Loops `0..count-1`, enumerates filenames (`0x821e5400`, `0x823fffe0`),
     stores the full vehicle key/path in the record, parses the `.VEH`
     (`0x8223f4d8`), resolves model paths (`0x82235c20`), resolves paint
     schemes (`0x82249638`), increments the global count (`0x82bb3a74`).
- `.DVH` load pass (`0x822493d8`): enumerates `.DVH` files (`0x810adea1`) and
  **hard-caps the loop at index `< 0x32` (50)** (`cmpwi r11, 0x32; bge done`).
  That is the only fixed extra-vehicle limit (50 `.DVH` entries, plus the +50
  spare records allocated for them). It does not limit `.VEH`.
- 154 stock `.VEH` + 157 `.ALT` live in nested `vehicles.ast` (BGFA 311
  entries). Adding 62, 100+ `.VEH` entries only grows the vector/TOC; memory
  cost is ~1.76 KB per record.

### 1.2 Driver select list - dynamic

- ION `DriverAdapterClass::GetListDrivers` binding (`0x823f3ce0`) calls
  `vtable[1]` of the driver adapter object (`vtable 0x82032f4c`), i.e.
  **`0x82320848`**:
  - reads record count from `[game+0x10]` (`0x82421758`), loops every record
    (`0x82235f38`), filters only invalid/custom-slot records (`record+0x42f`
    and `[0x82de05c8]+0x20`), sorts indices (`0x828d6798`), and populates the
    ION list with `display` (`#%s %s`) and `key = vehicle path` (`record[0]`).
  - No fixed count/array cap; list is built to `count` entries.
- `nascar\screen\generic\selectdriver` ION script (qkl_boot entry 119):
  calls `mDriverAdapter.GetListDrivers()`, uses `length`, `driverKey`,
  `_RefreshImages`; strings include `NETWORK_PROPERTY_DRIVER`, `"driver"`,
  and `"has already been chosen by another player. Please choose another driver."`.
- `MaximumNumberOfVehicles` in the `.SRS` (`SPRINT=43`, `NATIONWIDE=43`,
  `CRAFTSMAN=36`) is stored in the series record at `+0x2ac` by
  `SeriesManager::AddSeries` (`0x82246fd0`) and consumed by `0x82248c98` as
  the **race grid size / opponent count**, not as a roster-list cap.

**Verdict Experiment 1:** Add a 62nd/100th `.VEH` purely in `.ast` - yes.
Keep `Number`, `Classes="NASCAR, Sprint, <Mfr>[, ...]"`, path
`SPRINT\<MFR>\<car>\<car>.VEH`, matching paint/photo/number assets; the
roster list and race entry work without touching Chevy/Ford/Dodge/Toyota.

---

## 2. Manufacturer / 5th manufacturer (Experiment 2)

### 2.1 What is dynamic (pure `.ast` works)

- **Vehicle model path builder `0x82235c20`** (called for every vehicle record
  after parsing):
  - Takes the vehicle key/path `record[0]`, splits the first two `\`-tokens:
    `series` and `manufacturer` (e.g. `Sprint\Chevy\24\24.VEH` -> `Sprint`,
    `Chevy`).
  - Special case: if the second token case-insensitively equals `PACECAR`
    (`0x824417a8`), output is `PACECAR_%s` using the config exterior name.
  - Otherwise formats with the separator char `'\\'` (`cfg+0x78`):
    - exterior: `"%s%c%s%c%s_%s"` -> **`<Series>\<Mfr>\<Mfr>_<config-ext>`**
    - interior: `"%s%c%s"` -> `<Series>\<config-interior>`
    - driver arms: `"%s%c%s%s"` -> `<Series>\<prefix><config-arms>`
  - Defaults installed by `0x822abef8` in the global config/path struct
    (`0x82c84648`, size 0x358):
    `+0x300 = "EXTERIOR.RSF"`, `+0x318 = "CAR_INTERIOR.RSF"`,
    `+0x330 = "DRIVERARMS.RSF"`, `+0x78 = '\\'`. (The literal key names
    `VEH_EXTERIOR_GRAPHICS` etc. are **not** in the guest image; the shipped
    default values are what this code uses. The effective filename rule is
    still `<Mfr>_EXTERIOR.RSF`.)
  - Result for a new folder `SPRINT\PONTIAC\95\95.VEH`:
    `Sprint\Pontiac\Pontiac_EXTERIOR.RSF` - looked up case-insensitively in
    `qkl_fe2ig.ast`. No comparison against Chevy/Ford/Dodge/Toyota.
- Paint paths (`0x82249638` and `0x82247c48/0x82247f88/0x822480d8`) are built
  from the same vehicle record tokens and formats (`%s%s-%02.2d...`,
  `PAINT_COL`, `.XPR`, etc.), with no manufacturer whitelist.
- Swappable textures (`0x82311ae8`):
  - `driverPhotos` uses the vehicle key string directly:
    `strstr(key, ".VEH")`, special `CREATE` handling, otherwise
    `<key minus .VEH>_DriverPhoto.dds` (`0x82311f..`, `0x822e2598`).
  - `driverNumbersLarge`/`driverNumbersSmall` likewise use the vehicle key
    (`0x82311fb4`, `0x82311fcc`).
  - So portraits/numbers for a 5th manufacturer work dynamically.
- `Classes` filter (`0x82240870`) parses `AND:`/`NOT:`/`OR:` expressions into
  arrays of up to `0x32` (50) tokens and checks tokens in the `.VEH`
  `Classes=` string; unknown manufacturer class tokens (e.g. `Pontiac`) are
  simply extra labels. The `.SRS` filter `AND: Sprint` only requires `Sprint`.

### 2.2 What is hardcoded to 4 manufacturers

- Static initializer `0x82a65738` (in the `.data` init table) writes the
  global 4-entry string array at `0x82bb3d08` (stride 0x54):
  **`Chevy`, `Dodge`, `Ford`, `Toyota`** (order = ids 0..3).
  - `0x82a657b0` / `0x82a657f0` set `_LogoBig` / `_LogoSmall` globals
    (`0x82bb3b20`, `0x82bb3ab8`).
- Startup `Game::Enter` path (`0x822583e0`) calls:
  - `0x822499f8([game+0x64])`: constructs the **manufacturer registry**
    from the 4 names; each entry (`0x82246880`, size 0x158) stores the name and
    formats logo paths `\Mfr\Mfr_LogoBig.XPR` / `\Mfr\Mfr_LogoSmall.dds`
    using `_LogoBig`/`_LogoSmall`.
  - `0x82248b98([game+0x68])`: SeriesManager load (see §3).
- `SeriesAdapterClass` implementation object at `0x82cd9330`
  (constructor `0x82a697e0` -> vtable **`0x820332f4`**):
  - `vtable+0x04` = `0x822fca20` `GetListSeries` (dynamic, see §3).
  - `vtable+0x10` = **`0x82324ac0` `GetListManufacturers`**: only when
    current game mode == 6 (Create-a-Car mode; same mode check as the
    Create-a-Car branch in `0x822fca20`) loops **`r31 = 0..3`** (fixed 4)
    over `[game+0x64]`, calling `0x82233db0(db, i)` for the display name and
    emitting items `key = "%d"` (manufacturer id string) / `display = name`.
    With any other mode it returns an empty list.
- `manufacturerKey` component `0x8231dbd0` (`vtable`/method in
  `0x82032c2c` table): if the image key contains `CREATE`, calls
  `0x82242710([game+0x64], key)` to map the custom car to one of the 4
  manufacturer ids and writes the decimal id to property `manufacturerKey`.
- `manufacturerLogosLarge` / `manufacturerLogosSmall` in swappable resolver
  `0x82311ae8` (`0x823123a8`..`0x823125b0`):
  - reads the id string (`atoi`, `0x82441c78`), looks up the 4-entry registry
    via `0x8223dd88` / `0x8223de70` (logo path + series name), and uses the
    `+0xb0`/`+0x104` logo strings from `0x82246880`.
  - For `CREATE` it builds a path from literal `Sprint` (`0x82031c1c`) +
    `r29+8` etc., not from the registry, but still no arbitrary 5th
    manufacturer identity.
- `GetListPaintSchemesForManufacturer` (Series/Career adapter family) uses the
  same id-based registry path; Create-a-Car manufacturer UI therefore only
  shows 4 entries.

**Verdict Experiment 2:**
- **Custom 3D body `.rsf` for a new manufacturer folder: YES, pure `.ast`.**
  Put the vehicle in a new folder (e.g. `sprint\pontiac\95\95.VEH`), add
  `sprint\pontiac\pontiac_exterior.rsf` to `qkl_fe2ig.ast`, and the game
  builds/serves that path dynamically from the vehicle key. Paint/photos/
  numbers/classes work the same way.
- **A first-class 5th manufacturer in the 4-entry registry/UI: NEEDS NOBK
  HOOK** (or a guest memory/data patch, which is outside "`.ast` only").
  Without it, anything keyed by manufacturer id 0..3 (Create-a-Car
  manufacturer picker, `GetListManufacturers`, `manufacturerKey`,
  `manufacturerLogosLarge/Small`, paint-scheme-by-manufacturer) will not see
  the 5th manufacturer or its logo (logo lookup for id >= 4 finds no record).
  Driver-select + race rendering of that car does not consult this registry.

**Minimal NOBK hook for a full 5th manufacturer (only if wanted):**
- Hook `0x82324ac0` (`SeriesAdapter::GetListManufacturers`) to append
  manifest-defined manufacturers (key `"4"`, `"5"`, …, display names) after
  its 4 built-in items, and extend `/ intercept` `0x82242710` (`manufacturerKey`
  id lookup) and the `manufacturerLogos*` branch (`0x8223dd88`/`0x8223de70`
  in `0x82311ae8`) to resolve `\Mfr\Mfr_LogoBig.XPR` /
  `\Mfr\Mfr_LogoSmall.dds` directly from a manifest name/path for ids >= 4.
  (Alternatively, for body-only use, no hook is needed at all.)

---

## 3. 4th series `PISTONCUP.SRS` (Experiment 3)

### 3.1 Series are enumerated from files, not a fixed 3 table

- `0x82248b98` (called from `0x822583e0` at startup `Game::Enter`):
  - clears existing series;
  - calls `0x821e5308(fileSystem, 0x48a9bc21)` where `0x48a9bc21` is the
    extension hash for `SRS` (table at `0x82006bc8`);
  - loops over all matching files (`0x821e5400` / `0x823fffe0`) and calls
    `SeriesManager::AddSeries(this, filename)` (`0x82246fd0`).
- `AddSeries` (`0x82246fd0`) reads arbitrary property keys from the SRS:
  `Series Index`, `Series isDefault`, `Series Screen Camera Index`,
  `Series Display Name`, `Series Default Vehicle`,
  `Series Reputation Modifier`, `Series Career Filename`,
  `Series Season Filename`, `Series Asset Name`,
  `Series Car Setup Display CarType`, `Series Filter Properties`,
  `MaximumNumberOfVehicles`.
  - It parses `Series Index` as an integer; the only index validation is a
    duplicate check against already-loaded records
    (`"Series Manager::AddSeries: duplicate series index found - %s uses index %d"`).
    **No range/`<=2` check.** Use `Series Index = 3`.
  - Stores `isDefault`; only one default is allowed (manager+0x10 sentinel
    `0x3e7`). Set `Series isDefault = 0` for the 4th series.
  - Stores `MaximumNumberOfVehicles` at record `+0x2ac` (race grid, <= your
    SRS scoring rows).
- `0x82248c98` then validates the current/default series by reconstructing
  `<Series Name>.SRS` from the record name, and re-parses existing SRS files;
  if the series list is empty it falls back to a **hardcoded Sprint record**
  (`0x822476a0`), only as an empty-list fallback. With `PISTONCUP.SRS` loaded
  normally, no fallback is used.

### 3.2 Native list / selection code is dynamic

- `SeriesAdapter` object `0x82cd9330` (vtable `0x820332f4`):
  - `GetListSeries` = `0x822fca20`: loads `count = [SeriesManager+0xc]`, loops
    `i = 0..count-1` calling `0x822348d8(manager, i)` and accessors
    (`0x82234b28` display, `0x82234b88` asset name, `0x82234ac8` camera,
    `0x82234918` current/default), emits list items (`display`, `assetName`,
    `key` = series index, `camera`, `isDefault`). **Loop bound is the runtime
    count, not 3.**
  - Per-mode selected series slots live in the adapter object at
    `0x82cd9330+0x28 .. +0x44` (**8 slots**, initialized `0x3e7`), so modes can
    select series indices beyond 2.
  - `GameChangeSeries` = `0x822fcc38`: calls `0x82249220(manager, index, 0)`
    to set current series, stores the index in the mode slot, raises
    `Series` / `SeriesChangeComplete`; generic over index (mode 7 has a
    special extra update).
- `CreateACarAdapter` object `0x82cd1130` (vtable `0x82032e40`):
  `GetListCreateACarSeries` (`field +0x8c` -> **`0x822e8560`**) also iterates
  `[SeriesManager+0xc]` dynamically and emits `display`, `key`, `camera`,
  `isDefault` for every loaded series (no 3-series filter).
- ION scripts:
  - `nascar\screen\createacar\selectseries` calls `GetListCreateACarSeries`
    and `GetListSeries`, iterates arrays, uses `.length`.
  - `nascar\screen\generic\selectdriver` etc. use adapter lists.
- Camera index: stock values are `Sprint=4`, `Nationwide=5`, `Craftsman=6`.
  The value is just passed as item property `camera`; no allowlist check found.
  Reuse an existing camera index (e.g. 4) or add camera content in the UI
  script side if a new showroom camera is wanted.
- `Series Asset Name` (e.g. `Sprint`) drives swappable series art:
  `seriesLogo` -> `<Asset>_Logo.dds`, `seriesLogo3d` -> `<Asset>_Logo3d.dds`,
  `seriesBackground` -> `<Asset>_Background.dds` in `swappables.ast`. Add these
  for `PistonCup` if the series select/background screens should not fall
  back/blank.
- `Series Career Filename` / `Series Season Filename` are only needed for
  Career/Season flows; add `Career_PistonCup.gdb` / `SeasonMode_PistonCup.gdb`
  to `qkl_misc.ast` (or `qkl_boot.ast` where the existing ones live) if those
  modes are entered. Quick Race / online series selection only needs the SRS
  and default vehicle/assets.
- `PISTONCUP.SRS` must be a root entry in `qkl_boot.ast` (same place as
  `SPRINT.SRS`, `NATIONWIDE.SRS`, `CRAFTSMAN.SRS`), with a valid FNV-1a-64
  TOC name hash. `Series Filter Properties = AND: PistonCup` selects `.VEH`
  entries whose `Classes` contain `PistonCup` (plus `Sprint` etc. as desired).

**Verdict Experiment 3:** A 4th series in pure `.ast` is supported by the
guest loader and both series-list implementations; no hardcoded 3-series
count limit was found. Add the SRS entry + matching content (default vehicle,
filter class, asset logos, optional GDBs/scoring) and it appears in series
selection and Create-a-Car series selection.

Caveat: the hardcoded `Sprint.srs`/`Nationwide.srs`/`Craftsman.srs` strings at
`0x82009338` are only in the `UIPreloadInGame` preload list (table at
`0x82ad26f8`, consumed by `0x821ef760..`); they are not the series enumeration
source. No guest patch is needed for the SeriesManager to see a new SRS, as
long as the new entry is in the mounted archive TOC.

---

## 4. NOBK.Online impact - entering `NOBK.Online -> PILOT SEC` with a 62nd driver

- **Client-side roster:** `selectdriver` (PILOT SEC) lists the local
  `GetListDrivers()` result. A 62nd key (`SPRINT\FORD\95\95.VEH`) appears and
  is selectable on any client whose `vehicles.ast`/`swappables.ast`/`paint.ast`
  contains it. The script has no fixed count; it uses list `.length`.
- **Session key:** the chosen driver is sent as the session property
  `NETWORK_PROPERTY_DRIVER = "driver"` (script constant), value = the vehicle
  path/key string; uniqueness is enforced by comparing keys
  (`"has already been chosen by another player..."`). A new key does not
  collide with stock keys.
- **NOBK host binary:** no roster/driver-key validation strings or tables were
  found in `nascar09.exe`; host strings are about room/player capacities:
  `Online_DriverCapacity` (`[capacity] OSDK max players {} -> {}`, line 0x118
  in `nascar_hooks.h`; its hook writes big-endian `0x2b` = **43** into the
  hooked capacity value), `Online_UserCapacity`, `Online_IdleCapacity`,
  `Net_OwnSlotMissing` (`[nascarnull] own entry missing in the driver table
  (room full)`), `Lobby_RecordDrivers` (`[nascarroom17] game record with {}
  drivers: 16 taken`), `Lobby_RecordPartitions`. The published README still
  states online rooms take up to 16 drivers today while full 43-car grids are
  being worked on. These are lobby/player-slot limits, independent of roster
  size.
- **Practical outcome:**
  - **All players in the room use the same patched `.ast` files:** the 62nd
    driver works end-to-end (list, key, unique gate, race); no server
    validation blocks it; physics uses the shared series HDV.
  - **Only some clients are modded / vanilla host:** the modded client sees
    and can pick the new key; vanilla clients do not have that `vehicles.ast`
    entry, so they cannot resolve the key to a driver record/name/photo/car
    (missing-key/asset mismatch, and remote car lookup may fall back or fail).
    The server does not send assets, so session consistency requires all
    clients to share the same vehicle archive (or use an in-place replacement
    of an existing slot key for mixed play, which keeps stock keys valid but
    only changes visuals/names on clients that have the mod).
  - Existing NOBK room size (16 by default, capacity hooks targeting 43) is
    unaffected by adding roster entries; a 62-driver list is fine even in a
    16-player room.

**Minimal NOBK hook for Experiment 1:** none required for local/modded-room
play. For safe mixed online play the recommended minimal addition is a
mod-pack hash/tag in OSDK session properties + room matching/filter (as in
the existing roster report), so new driver keys only meet clients with the
same archive.

---

## 5. Minimal NOBK hooks summary

| Feature | Is guest code hardcoded? | Minimal hook / workaround |
|---|---|---|
| 62nd+ `.VEH` driver | No (`VehicleManager` dynamic; only `.DVH` loop capped at 50; SRS grid `MaximumNumberOfVehicles` is 43) | None for data; optional room mod-hash tag for mixed online. |
| Custom 3D body in a 5th folder | No (path `<Series>\<Mfr>\<Mfr>_EXTERIOR.RSF` built dynamically in `0x82235c20`) | None. |
| 5th manufacturer in registry / logos / Create-a-Car | **Yes** (4 names at `0x82a65738`/`0x82bb3d08`; db built by `0x822499f8`; `GetListManufacturers` 4-loop `0x82324ac0`; logos/id lookup `0x8223dd88`/`0x8223de70`, `0x82242710`) | Hook `0x82324ac0` to append manifest manufacturers and hook/extend logo/id lookup for ids >=4 (or reuse only the 4 existing manufacturer classes in the UI). |
| 4th `PISTONCUP.SRS` series | No (`0x82248b98` enumerates SRS by extension; `AddSeries 0x82246fd0` accepts any unique index; `GetListSeries 0x822fca20` and `GetListCreateACarSeries 0x822e8560` iterate dynamic count; `GameChangeSeries 0x822fcc38` generic) | None (content: SRS, default vehicle/class, series logos/backgrounds, optional Career/Season GDBs). |

---

## 6. Key evidence index

| Address | What |
|---|---|
| `0x82249b68` | `.VEH` loader: `count+0x32` records x `0x6e0`; calls `0x8223f4d8` parser, `0x82235c20` model paths, `0x82249638` paint. |
| `0x822493d8` | `.DVH` loader: enumerates hash `0x810adea1`; loop index `< 0x32` (50) hard cap. |
| `0x82235c20` | Model path builder from vehicle path: `<Series>\<Mfr>\<Mfr>_EXTERIOR.RSF`, `<Series>\CAR_INTERIOR.RSF`, `<Series>\<prefix><DRIVERARMS.RSF>`. |
| `0x822abef8` | Init global config/path struct `0x82c84648` (`EXTERIOR.RSF`, `CAR_INTERIOR.RSF`, `DRIVERARMS.RSF`, separator `'\\'`). |
| `0x82a65738` / `0x82bb3d08` | Hardcoded manufacturer names `Chevy, Dodge, Ford, Toyota`. |
| `0x822499f8` / `0x82246880` | Builds 4-entry manufacturer registry with logo paths (`_LogoBig`, `_LogoSmall`). |
| `0x82cd9330` / vtable `0x820332f4` | SeriesAdapter implementation (`GetListSeries=0x822fca20`, `GetListManufacturers=0x82324ac0`, `GameChangeSeries=0x822fcc38`). |
| `0x82324ac0` | `GetListManufacturers`: fixed `0..3` loop over `[game+0x64]`, mode==6 only. |
| `0x8231dbd0` / `0x82242710` | `manufacturerKey` mapping of `CREATE` cars to manufacturer ids 0..3. |
| `0x82311ae8` | Swappable image resolver: dynamic `driverPhotos`, `driverNumbers*` from vehicle key; id-based `manufacturerLogos*` lookup. |
| `0x82320848` | `GetListDrivers`: dynamic count from `[game+0x10]`, loops all vehicle records. |
| `0x82248b98` / `0x82246fd0` | SRS enumeration (hash `0x48a9bc21`) and `AddSeries` property parser / duplicate-index check. |
| `0x822fca20` | `GetListSeries`: dynamic `[manager+0xc]` loop; per-mode 8-slot table at adapter+0x28. |
| `0x822e8560` | `GetListCreateACarSeries`: dynamic loop over all loaded series. |
| `nascar09.exe` strings / x86 refs | `Online_DriverCapacity` (`x86 0x14327ffc2`, writes 43), `Online_UserCapacity`, `Online_IdleCapacity`, `Lobby_RecordDrivers`/`Lobby_RecordPartitions` (`0x14328c107`/`0x14328c257`), `Net_OwnSlotMissing` (`0x14328bd77`); no roster validation strings. |
