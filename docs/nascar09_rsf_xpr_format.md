# NASCAR 09 (Xbox 360) Binary Asset Formats: BGFA1.05, XPR2, and RSF

Reverse-engineered from the retail Xbox 360 PAL ISO
`NASCAR 09 (Europe).iso` (XDVDFS partition base `0x0FD90000`) while building the
open-source **Piston Cup 2006** mod toolchain.

All findings below were verified against the actual game data with the Python
tools in this repository:

| Tool | Purpose |
| --- | --- |
| `tools/nascar09/bgfa.py` | Parse, list, extract from, and prototype-repack EA `BGFA1.05` `.ast` archives (standalone file or ISO slice). |
| `tools/nascar09/xpr.py` | Parse Xbox 360 `XPR2` textures, decode to PNG, encode PNG back into an XPR2 template (or create a fresh XPR2), round-trip test. |
| `tools/nascar09/rsf.py` | Parse EA Tiburon `.rsf` render-scene files, dump materials/textures/scene graph, export to Wavefront OBJ/MTL, lossless container rebuild, mesh-injection feasibility report. |

Game assets and extracted data are never committed (see `.gitignore`); all test
artifacts live under `work/nascar09_test/`.

---

## 1. Asset Inventory and Extraction

### 1.1 Xbox 360 ISO archive locations

| Archive | Sector | Byte offset in ISO | Size (bytes) | Entries | Compression |
| --- | ---: | ---: | ---: | ---: | --- |
| `storages.ast` | 1774116 | `0x0E86A2000` | 732 | 2 | zlib |
| `qkl_interface.ast` | 343229 | `0x039BEE800` | 11,325,712 | 352 | all stored (nested `.ast`) |
| `qkl_boot.ast` | 1683481 | `0x0DD59C800` | 185,618,970 | 4,286 | mixed zlib/stored |
| `qkl_fe2ig.ast` | 537357 | `0x051716800` | 2,347,261,037 | 1,502 | mixed zlib/stored |
| `qkl_misc.ast` | 348760 | `0x03A6BC000` | 386,245,304 | 4,474 | mixed zlib/stored |

`bgfa.py` can read directly from an ISO slice with
`"ISO.iso@0xOFFSET+0xSIZE"` (offsets are absolute byte offsets in the ISO,
i.e. `0x0FD90000 + sector * 2048`).

### 1.2 Requested sample assets (verified)

| Asset | Archive(s) | Entry index | Type | Unpacked size | MD5 |
| --- | --- | ---: | --- | ---: | --- |
| `paint-cot-0.xpr` | `qkl_boot.ast` | 3194 | XPR2 A8R8G8B8 1024×1024 | 4,194,400 | `35ad4858f0100162e281b14493c47fcf` |
| `paint-car-0.xpr` | `qkl_boot.ast` | 3167 | XPR2 A8R8G8B8 1024×1024 | 4,194,400 | `f1f73cf1386e5cafa948e43cefe322db` |
| `124-0.xpr` | `qkl_boot.ast` | 865 | XPR2 DXT3 256×256 | 65,632 | `efd53ad81d5b4854256a7a67dda78c66` |
| `carglassalpha_cot_col.xpr` | `qkl_boot.ast` / `qkl_fe2ig.ast` | 4196 / 263 | XPR2 DXT1 256×256 | 32,864 | `929056b7a68a4b4b53f9fc15af7e7849` |
| `tireface.xpr` | `qkl_boot.ast` / `qkl_fe2ig.ast` | 4202 / 298 | XPR2 TX3D DXT3 256×256×2 | 262,240 | `2b460b1677b5404e7f231f1fe156e651` |
| `sprint\chevy\chevy_exterior.rsf` | `qkl_fe2ig.ast` / `qkl_boot.ast` | 252 / 4178 | RSF | 699,056 | `beab2f882280bb2ac8f3fce9599f8259` |
| `sprint\ford\ford_exterior.rsf` | `qkl_fe2ig.ast` | 335 | RSF | 699,056 | `beab2f882280bb2ac8f3fce9599f8259` |
| `sprint\dodge\dodge_exterior.rsf` | `qkl_fe2ig.ast` | 316 | RSF | 699,056 | `beab2f882280bb2ac8f3fce9599f8259` |
| `sprint\toyota\toyota_exterior.rsf` | `qkl_fe2ig.ast` | 319 | RSF | 699,056 | `beab2f882280bb2ac8f3fce9599f8259` |
| `PaceCar_exterior.rsf` | `qkl_misc.ast` | 4404 | RSF | 206,912 | `67850c644775d77397984559c8116d62` |

**Important finding:** in this build all four `sprint\<make>\<make>_exterior.rsf`
files are **byte-identical** (same MD5). The `qkl_boot.ast` copy of
`sprint\chevy\chevy_exterior.rsf` is also byte-identical to the `qkl_fe2ig.ast`
copy. The make-specific exterior shape difference is therefore *not* in the
`sprint\` RSF geometry (all use the COT `COT_exterior.mb` source, as recorded in
the INFO chunk); `ford/dodge/toyota` entries are not present in `qkl_boot.ast`
at all. Any manufacturer-specific visual differences must come from optional
parts, materials, paint textures, or other archives.

Quick extraction examples:

```powershell
python tools/nascar09/bgfa.py list "D:\Games\NASCAR09-NOBK-Online\Game\NASCAR 09 (Europe).iso@0x0DD59C800+0x0B10521A" --grep 124-0
python tools/nascar09/bgfa.py extract-one "D:\...\NASCAR 09 (Europe).iso@0x0DD59C800+0x0B10521A" 124-0.xpr out\124-0.xpr
python tools/nascar09/bgfa.py extract-one "D:\...\NASCAR 09 (Europe).iso@0x051716800+0x8BE85C6D" "sprint\chevy\chevy_exterior.rsf" out\chevy_exterior.rsf
python tools/nascar09/xpr.py decode out\124-0.xpr out\124
python tools/nascar09/rsf.py obj out\chevy_exterior.rsf out\chevy.obj
```

---

## 2. BGFA1.05 (`.ast`) Archive Format

Reference implementation: `tools/nascar09/bgfa.py`.
Verified against every entry of `qkl_boot.ast` (4,286), `qkl_fe2ig.ast`
(1,502), `qkl_misc.ast` (4,474), `qkl_interface.ast` (352) and `storages.ast`
(2): **all 10,616 records parse and all 10,614 compressed payloads zlib-decompress
to exactly the stated size** (0 failures).

### 2.1 File layout overview

```
0x00  BGFA1.05 header            (64 bytes = 0x40)
0x40  type-ID table              (n_types * 4 bytes)
      directory                  (count * stride bytes)
      alignment padding          (to 1 << align_shift)
      payload area               (zlib streams or raw blobs, 1<<align_shift aligned)
```

All integers are **little-endian**.

### 2.2 Header (0x00–0x3F)

| Offset | Size | Field | Description |
| ---: | ---: | --- | --- |
| `0x00` | 8 | `magic` | ASCII `"BGFA1.05"` |
| `0x08` | 4 | `checksum` | 32-bit hash/checksum. **Not standard CRC32/Adler32/FNV** of any obvious region (tested CRC32 over header/body/ranges; no match). Treated as opaque; preserve on repack. No evidence it is validated on load (repacked archives parse identically). |
| `0x0C` | 4 | `entry_count` | Number of directory entries. |
| `0x10` | 4 | `dir_base` | Always `0x40` in all observed archives. |
| `0x14` | 4 | `reserved` | `0`. |
| `0x18` | 4 | `dir_end_rel` | Equals `n_types*4 + entry_count*stride` (`directory_end - 0x40`). Verified for all archives. |
| `0x1C` | 4 | `reserved` | `0`. |
| `0x20` | 16 | `config` | Layout descriptor (see below). |
| `0x30` | 16 | `reserved` | All zero. |

#### Config block (`0x20`–`0x2F`), 16 bytes

Derived from the five archives plus nested `.ast` payloads:

| Offset | Name | Meaning | Observed values |
| ---: | --- | --- | --- |
| `0x20` | `b0` | Archive flag / layout variant (opaque; preserve) | `1` for `storages` and nested shaders, `0` for all big `qkl_*` archives |
| `0x21` | `b1` | `has_type_byte`: if 1, every descriptor has an extra 1-byte type index after the flag byte | `0` (storages, interface, nested) / `1` (boot, fe2ig, misc) |
| `0x22` | `b2` | Hash field width in bytes — always `8` | `8` |
| `0x23` | `b3` | Payload offset field width in bytes | `1`, `3`, `4` |
| `0x24` | `b4` | Compressed-size field width in bytes | `2`, `3`, `4` |
| `0x25` | `b5` | Extra-size ("delta") field width in bytes; `0` = absent | `0`, `2`, `3` |
| `0x26` | `b6` | Offset alignment shift: `offset = stored_offset << b6` | `2`, `3`, `4` |
| `0x27` | `b7` | Zero | `0` |
| `0x28` | `b8` | Number of 4-byte type-ID dwords in the prelude at `0x40` | `1`, `16`, `17` |
| `0x29–0x2B` | — | Zero | `0` |
| `0x2C` | `name_size` | Fixed name field length in bytes (NUL-padded) | `43`, `99`, `100` |
| `0x2D–0x2F` | — | Zero | `0` |

Observed configurations:

| Archive | `config` bytes (`0x20`) | desc size | stride | name size | align shift | typetable |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `storages.ast` | `01 00 08 01 02 02 03 00 01 00 00 00 63 00 00 00` | 14 | 113 | 99 | 3 (×8) | 1 |
| `qkl_interface.ast` | `00 00 08 03 03 00 02 00 01 00 00 00 64 00 00 00` | 15 | 115 | 100 | 2 (×4) | 1 |
| `qkl_boot.ast` | `00 01 08 03 04 03 04 00 11 00 00 00 64 00 00 00` | 20 | 120 | 100 | 4 (×16) | 17 |
| `qkl_fe2ig.ast` | `00 01 08 04 04 03 04 00 10 00 00 00 64 00 00 00` | 21 | 121 | 100 | 4 (×16) | 16 |
| `qkl_misc.ast` | `00 01 08 04 04 03 02 00 10 00 00 00 64 00 00 00` | 21 | 121 | 100 | 2 (×4) | 16 |
| nested `shaders.ast` (in boot) | `01 00 08 03 03 00 02 00 01 00 00 00 2b 00 00 00` | 15 | 58 | 43 | 2 (×4) | 1 |
| nested `ast` in `qkl_interface` | `01 01 08 02 02 02 03 00 04 00 00 00 00 00 00 00` | 14 | 14 | 0 | 3 (×8) | 4 |

### 2.3 Type-ID prelude (`0x40`)

`b8` little-endian `u32` values. These are 32-bit identifiers/hashes of
resource "types" used by the asset pipeline (some are ASCII constants, e.g.
`0x20564F4C` = `"LOV "`, `0x2E585052` = `"RPX."` = `"XPR."` reversed,
`0x2E534841` = `"AHS."`). When `b1 == 1`, each entry's `type_index` byte indexes
this table. Examples (`qkl_misc.ast`):

```
0xbaf1bafe 0x06791672 0xbaf1baf9 0xbaf1baf2 0x20564f4c 0x48a9bc20 0x1f7492be 0x6a0db08d
0x2e585052 0xc001babe 0x26aa71a7 0x52455301 0x6f7a1e9a 0x78baf565 0x6c233353 0x8fe5b6d9
```

### 2.4 Directory

Directory begins at `0x40 + 4*b8`.
`stride = desc_size + name_size`, with:

```
desc_size = (1 + b1) + b2 + b3 + b4 + b5
```

Entry descriptor (all little-endian):

| Offset (relative) | Size | Field |
| --- | ---: | --- |
| `+0` | 1 | `flag`: `0x10` = stored raw, `0x11` = zlib compressed. Bit 0 = compressed flag. |
| `+1` | `b1` (0 or 1) | `type_index` (only if `b1==1`; indexes the type-ID table) |
| next | `b2` (8) | `hash8`: 8-byte name/identity hash (opaque, preserved) |
| next | `b3` | `offset_raw` (LE); payload file offset = `offset_raw << b6` |
| next | `b4` | `zsize` (LE): stored payload length |
| next | `b5` | `delta` (LE, optional): **uncompressed_size − zsize** |
| next | `name_size` | `name`: NUL-terminated ASCII/UTF-8 path, zero padded |

Therefore:

* If `flag == 0x11`: payload is a standard zlib stream (`78 DA`/`78 9C`), and
  `uncompressed_size = zsize + delta`.
* If `flag == 0x10`: payload is stored verbatim, `delta == 0`, size = `zsize`.
  (Seen for nested `.ast` files, raw shader blobs, raw GPU data, and
  `testDriverPhotoJPG.bin`.)
* Payload offsets are aligned to `1 << b6`; padding bytes between payloads are
  usually zero but can be uninitialized junk — ignore them.

Entry examples from `qkl_misc.ast` (`b1=1`, descriptor 21 bytes):

```
entry 0 @0x80: 11 0f | 0b4a68a2e1a79059 | cb100200 | 12010000 | ca0900 | "BigFileStorageList.xml"
  flag=0x11(type 15) hash=0b4a68a2e1a79059 offset=0x210cb<<2=0x8432c
  zsize=0x112(274) delta=0x9ca(2506) -> usize=2780 (verified)
entry 1: 11 0f | 83e49f4b175ce8f9 | 10110200 | 9c020000 | e30500 | "debugmanager.ini"
```

Note field widths are chosen by the packer to fit the archive; a repacker must
recompute offsets and check `_pack_int`-style overflow of `b3`/`b4`/`b5`.

### 2.5 Nested archives

`qkl_interface.ast` stores every entry as a raw nested `BGFA1.05` archive
(352 payloads start with `BGFA1.05`). `qkl_boot.ast` entry 0 (`shaders.ast`) is
a 3,966,872-byte nested archive; `qkl_fe2ig.ast` contains many raw nested
`.ast` track archives. The same parser recursively handles them; the nested
archives often have `b1=0`, very compact descriptors and names.

### 2.6 Repacking (prototype, verified)

`bgfa.repack_archive(src, {index: new_uncompressed_bytes})`:

1. Preserve header, config, type table, entry order, flag, type index, hash8
   and name.
2. Re-encode compressed entries with zlib (level 9), stored entries verbatim.
   `zsize = len(payload)`, `delta = len(uncompressed) - zsize`; raise if
   `delta < 0` (zlib expanded) or any field overflows its configured width.
3. Recompute payload offsets sequentially from the end of the directory,
   aligning each to `1 << b6` and zero-filling gaps.
4. Write the file; `dir_end_rel` (`h18`) is unchanged because count/stride are
   unchanged.

Verification results:

* `storages.ast` (2 entries): repacked content round-trips OK. Re-deflating
  changes the compressed bytes (not byte-identical) but output is the same
  length and extracts identically; replacing entry 0 with new XML and
  repacking yields a valid archive with new entry 0 and unchanged entry 1.
* `qkl_interface.ast` (11.3 MB, 352 stored entries): repack with no changes is
  **byte-identical** (`bytes-identical=True`) and all payloads match.
* Note: `qkl_boot.ast` has `off_w=3, align_shift=4` (max offset ~256 MB) and
  `qkl_fe2ig.ast` has `align_shift=4, off_w=4`; rebuilding these archives with
  unchanged sizes stays well inside limits. Growing a large archive beyond its
  width limit requires promoting descriptor widths (changing `config` and all
  strides), which is not implemented.

`checksum @0x08` is currently preserved unchanged on repack. Because it is not
a standard CRC, test in-game before publishing; if checksum enforcement is
discovered, it can be disabled/patched or the hash identified later.

---

## 3. XPR2 Texture Format

Reference implementation: `tools/nascar09/xpr.py`.

### 3.1 Container layout

```
0x00  XPR2 header (12 bytes, big-endian)
0x0C  SysMem block (header_size bytes; resource tags, names, D3DTexture structs)
0x0C + header_size  VidMem block (data_size bytes; tiled texture data)
```

| Offset | Size | Field | Notes |
| ---: | ---: | --- | --- |
| `0x00` | 4 | magic | `"XPR2"` (`0x58505232` big-endian dword) |
| `0x04` | 4 | `header_size` | Size of SysMem block. Always `0x54` in NASCAR 09 assets. |
| `0x08` | 4 | `data_size` | Size of VidMem block (allocated GPU memory; may exceed mip-0 bytes; minimum observed 0x1000). |
| `0x0C` | `header_size` | SysMem | Starts with resource count u32. |
| `0x0C+header_size` | `data_size` | VidMem | Tiled/swizzled texture bytes. |

File size = `12 + header_size + data_size` for all tested assets (e.g.
124-0.xpr: 12 + 0x54 + 0x10000 = 65,632).

### 3.2 SysMem: resource tags and strings

At `sysmem + 0x00`: `u32 resource_count` (big-endian). For NASCAR 09 files
`count == 1`.

`RESOURCE` tags (20 bytes each, starting at `sysmem + 0x04`):

| Offset | Size | Field |
| ---: | ---: | --- |
| `+0x00` | 4 | `type` 4CC: `"TX2D"` 2D texture, `"TX3D"` 3D/volume texture, `"TXCM"` cube map (also seen in some archives; same D3DTexture struct; cube-face layout not implemented in `xpr.py`) |
| `+0x04` | 4 | `data_offset` relative to SysMem start (points to the `D3DTexture` struct; `0x20` in the standard 0x54 layout) |
| `+0x08` | 4 | `data_size` (`0x34` = D3DTexture struct size) |
| `+0x0C` | 4 | `name_offset` relative to SysMem start (`0x18`, string is `"strName"`) |
| `+0x10` | 4 | flags / unknown (`0`) |

For single-texture files: `count=1`, tag at `0x10..0x23`, name `"strName\0"` at
`sysmem+0x18` (file `0x24..0x2B`), D3DTexture at `sysmem+0x20` (file `0x2C`),
SysMem size 0x54. Preserve this layout when patching an existing XPR2.

### 3.3 D3DTexture (0x34 bytes, big-endian dwords)

13 big-endian dwords; offsets relative to struct start (file `0x2C` for
standard layout):

| Off | Name | Value in samples | Meaning |
| ---: | --- | --- | --- |
| `0x00` | `Common` | `0x00000003` | D3D resource common word (refcount/type bits) |
| `0x04` | `Data` | `0x00000001` | Runtime base pointer placeholder (patched by loader) |
| `0x08` | `Lock` | `0x00000000` | Lock state |
| `0x0C–0x14` | unknown | `0` | MipFlush / reserved |
| `0x18` | unknown | `0xFFFF0000` | constant |
| `0x1C` | fetch dword 0 | `0x82000002` / `0x88000002` / `0x81000002` / `0x80400002` | Xenos texture fetch constant 0 |
| `0x20` | fetch dword 1 | format byte (`0x52`, `0x53`, `0x54`, `0x71`, `0x86`, `0x02`) | format + endianness + base address |
| `0x24` | fetch dword 2 | `0x001FE0FF`, `0x007FE3FF`, `0x0047F8FF` | size (width/height or 3D width/height/depth) |
| `0x28` | fetch dword 3 | `0x00000D10` (DXT/DXN), `0x00000C14` (A8R8G8B8), `0x00001400` (L8) | swizzle + filters |
| `0x2C` | fetch dword 4 | `0` | mip limits / LOD controls |
| `0x30` | fetch dword 5 | `0x00000A00` (2D) / `0x00000C00` (3D) / `0x00004A00` (DXN 2D sample) | border/LOD/dimension/packed-mips |

#### Fetch constant dword bitfields (Xenos)

Dword 0 (`+0x1C`):

| Bits | Field | Notes |
| ---: | --- | --- |
| 0–1 | `type` | 2 = texture fetch constant |
| 2–9 | `sign_x/y/z/w` | 2 bits each |
| 10–18 | `clamp_x/y/z` | 3 bits each |
| 19–21 | pad | |
| 22–30 | `pitch` | base row pitch in pixels >> 5 (e.g. 1024-wide → 32, 256-wide → 8, 128-wide → 4) |
| 31 | `tiled` | 1 = Xbox 360 tiled layout; 0 = linear |

Dword 1 (`+0x20`):

| Bits | Field | Notes |
| ---: | --- | --- |
| 0–5 | `format` | GPU format enum (see table below) |
| 6–7 | `endianness` | 0 = none, 1 = 8in16 (byte-swap 2), 2 = 8in32 (byte-swap 4), 3 = 16in32 |
| 8–9 | `request_size` | 0 in samples |
| 10 | `stacked` | 0 |
| 11 | `nearest_clamp_policy` | 0 |
| 12–31 | `base_address` | Texture data address >> 12, relative to VidMem start (0 in XPR files) |

Dword 2 (`+0x24`) — size stored minus 1 per component:

* 2D (`dimension` = 1): `width` bits 0–12 (13 bits, +1), `height` bits 13–25
  (13 bits, +1), `stack_depth` bits 26–31.
  * 256×256 → `(255) | (255<<13) = 0x001FE0FF`
  * 1024×1024 → `(1023) | (1023<<13) = 0x007FE3FF`
* 3D (`dimension` = 2, tag `TX3D`): `width` bits 0–10 (11 bits, +1), `height`
  bits 11–21 (11 bits, +1), `depth` bits 22–31 (10 bits, +1).
  * 256×256×2 → `255 | (255<<11) | (1<<22) = 0x0047F8FF`

Dword 3 (`+0x28`): `num_format` bit 0, `swizzle` bits 1–12 (3 bits per
component x/y/z/w), `exp_adjust` bits 13–18, `mag_filter` 19–20, `min_filter`
21–22, `mip_filter` 23–24, `aniso_filter` 25–27, `arbitrary_filter` 28–30,
`border_size` 31.

* `0xD10` → swizzle `0x688` = component order (X,Y,Z,W) identity; DXT/DXN.
* `0xC14` → swizzle `0x60A` = (Z,Y,X,W), swapping R/B for A8R8G8B8.
* `0x1400` → observed for L8 `0x02`.

Dword 5 (`+0x30`): `dimension` bits 9–10 (1 = 2D, 2 = 3D/cube), `packed_mips`
bit 11 (1 in all samples), `mip_address` bits 12–31.

#### Format byte (`fetch dword 1 & 0xFF`)

Lower 6 bits = Xenos GPU format enum; top 2 bits = endianness.

| Byte | GPU code | Meaning | Block bytes | Pixel/block | Endian |
| ---: | ---: | --- | ---: | ---: | --- |
| `0x02` | 2 (`k_8`) | L8 (8-bit grayscale) | 1 | 1×1 | none |
| `0x44` | 4 (`k_5_6_5`) | R5G6B5 (rare) | 2 | 1×1 | 16-bit (as encoded) |
| `0x52` | 18 (`k_DXT1`) | DXT1 / BC1 | 8 | 4×4 | 8in16 |
| `0x53` | 19 (`k_DXT2_3`) | DXT3 / BC2 (explicit 4-bit alpha) | 16 | 4×4 | 8in16 |
| `0x54` | 20 (`k_DXT4_5`) | DXT5 / BC3 | 16 | 4×4 | 8in16 |
| `0x71` | 49 (`k_DXN`) | DXN / BC5 normal map (2×BC4) | 16 | 4×4 | 8in16 |
| `0x86` | 6 (`k_8_8_8_8`) | A8R8G8B8 (32-bit) | 4 | 1×1 | 8in32 |

(Other enum values such as `k_DXT3A`, `k_8_8`, etc. exist in the Xenos ISA
but were not observed among sampled NASCAR 09 XPRs; `xpr.py` raises a clear
error for unimplemented ones.)

### 3.4 Tiled memory layout (Xenos)

Xbox 360 tiled textures use nested 32×32-block macro tiles with interleaved
micro tiles and parity swapping. The verified inverse mapping (from Xenia's
`GetTiledOffset2D` / `GetTiledOffset3D`, itself reconstructed from
`XGAddress2DTiledOffset` / `XGRAPHICS::TileVolume`) is:

```python
def tiled_offset_2d(x, y, width_blocks, bpb_log2):
    width = (width_blocks + 31) & ~31
    macro = ((x >> 5) + (y >> 5) * (width >> 5)) << (bpb_log2 + 7)
    micro = ((x & 7) + ((y & 0xE) << 2)) << bpb_log2
    offset = macro + ((micro & ~0xF) << 1) + (micro & 0xF) + ((y & 1) << 4)
    return (((offset & ~0x1FF) << 3) + ((y & 16) << 7) + ((offset & 0x1C0) << 2) +
            (((((y & 8) >> 2) + (x >> 3)) & 3) << 6) + (offset & 0x3F))

def tiled_offset_3d(x, y, z, pitch_h, pitch_v, bpb_log2):
    width = (pitch_h + 31) & ~31
    height = (pitch_v + 31) & ~31
    macro_outer = ((y >> 4) + (z >> 2) * (height >> 4)) * (width >> 5)
    macro = ((((x >> 5) + macro_outer) << (bpb_log2 + 6)) & 0xFFFFFFF) << 1
    micro = (((x & 7) + ((y & 6) << 2)) << (bpb_log2 + 6)) >> 6
    offset_outer = ((y >> 3) + (z >> 2)) & 1
    offset1 = offset_outer + ((((x >> 3) + (offset_outer << 1)) & 3) << 1)
    offset2 = ((macro + (micro & ~15)) << 1) + (micro & 15) + \
              ((z & 3) << (bpb_log2 + 6)) + ((y & 1) << 4)
    address = (offset1 & 1) << 3
    address += (offset2 >> 6) & 7
    address <<= 3
    address += offset1 & ~1
    address <<= 2
    address += offset2 & ~511
    address <<= 3
    address += offset2 & 63
    return address
```

Decode pipeline for mip 0:

1. `stored = vidmem[base_address<<12 : +stored_size]`
2. byte-swap each 2-byte or 4-byte unit according to `endianness`
   (involution; swap16 for DXT/DXN, swap32 for A8R8G8B8).
3. untiling: for each linear block index `(x,y[,z])`, the tiled source byte
   offset is `tiled_offset(x,y[,z], ...)`; block size is 8 (DXT1) or 16
   (DXT3/5/DXN) bytes, or 4 bytes (A8R8G8B8) / 1 byte (L8) per pixel.
   Equivalently fill `linear[(y*wb+x)*bpb] = stored[tiled_offset(x,y,...)]`.
   (`xpr.py`'s `untile_level`/`tile_level` do exactly this.)
4. decode blocks (DXT1/3/5, DXN, raw) to RGBA.

Storage sizes (`bx = ceil(w/4)`, `by = ceil(h/4)` for DXT/DXN; `w`,`h` for raw):

* 2D mip0: `bx * by * bytes_per_block`
* 3D mip0: `bx * by * bytes_per_block * align_up(depth, 4)` — **depth is padded
  to a multiple of 4** in tiled 3D allocation. `tireface.xpr` is 256×256×2 DXT3:
  base slices need 128 KiB but stored mip0 spans 256 KiB (`0x40000`); untiling
  with depth padded to 4 reproduces the tire image cleanly.

Non-block-aligned widths work by clamping when writing pixels; tiled textures
have width rounded up to 32 blocks in pitch terms inside the address formula.
Edge case: 1-pixel-wide raw textures (e.g. `sample_fmt86.xpr`, 1×32 A8R8G8B8)
did not match the formula (data sits at XOR-0x80-shifted offsets); treat such
degenerate widths with caution (unimportant for car textures).

#### Raw format byte order (A8R8G8B8)

After the 8in32 swap, a pixel's bytes in memory are `[B, G, R, A]`. The fetch
constant swizzle `0x60A` = (Z,Y,X,W) swaps X and Z so the shader sees
`(R,G,B,A)`. Therefore the correct PNG mapping is:

```
R = byte2, G = byte1, B = byte0, A = byte3
```

Verified with `sponsor-52racingshoes-*.xpr` (512×128, 0x86) and
`grad_garage_day_01.xpr`. Encoding writes `[B,G,R,A]` before tiling/swap.

### 3.5 DXT block layouts (canonical little-endian, after swap16)

* **DXT1 (8 bytes):** `u16 c0`, `u16 c1`, `u32 indices` (16 × 2-bit, LSB
  first, row-major 4×4). If `c0 > c1`: colors `[c0, c1, (2c0+c1)/3,
  (c0+2c1)/3]`; else `[c0, c1, (c0+c1)/2, transparent black]`. RGB565 expands as
  `r=(c>>11)&31`, `g=(c>>5)&63`, `b=c&31` scaled to 0–255.
* **DXT3 (16 bytes):** 8 bytes explicit alpha (16 × 4-bit nibbles, LSB first,
  value×17), then 8-byte DXT1-style color block always interpolated as 4 colors
  (ordering of c0/c1 does not enable transparency).
* **DXT5 (16 bytes):** `u8 a0`, `u8 a1`, 48-bit alpha indices (16 × 3-bit, LSB
  first), then 8-byte color block (4-color mode). `a0>a1`: 8-value alpha ramp
  `(7-i)a0+i a1 / 7`; else 6-value ramp plus 0 and 255.
* **DXN / BC5 (16 bytes):** two BC4 blocks (first = R channel, second = G
  channel). BC4: `u8 a0, u8 a1`, 48-bit indices; same 8/6-value ramp where the
  second block's interpolation rule is identical.
* **L8 (1 byte/pixel):** raw grayscale, no swap.
* **R5G6B5 (2 bytes):** little-endian 565.

### 3.6 Decoded sample textures

| File | Tag | Format | Dimensions | Data size | Notes |
| --- | --- | --- | --- | ---: | --- |
| `paint-car-0.xpr` | TX2D | A8R8G8B8 (`0x86`) | 1024×1024 | 0x400000 | Placeholder flat texture: every pixel identical. Stored bytes repeat `00 59 59 59` (after 8in32 swap: `59 59 59 00`, i.e. RGB `0x59,0x59,0x59`, A=0); `paint-cot-0.xpr` is identical except RGB = `0x60`. Single mip level. |
| `124-0.xpr` | TX2D | DXT3 (`0x53`) | 256×256 | 0x10000 | Car number "124" decal, RGBA with transparency. |
| `carglassalpha_cot_col.xpr` | TX2D | DXT1 (`0x52`) | 256×256 | 0x8000 | RBC/logos 4-pane window alpha mask (black frame/white panes). |
| `tireface.xpr` | TX3D | DXT3 (`0x53`) | 256×256×2 | 0x40000 | Slice 0 = Goodyear Eagle tire sidewall; slice 1 = tread/back face. Depth-2 volume padded to 4-slice tiled allocation. |
| `sample_fmt54.xpr` (fe2ig) | TX2D | DXT5 (`0x54`) | 32×32 | 0x4000 | grass/track strip. |
| `sample_fmt71.xpr` (fe2ig) | TX2D | DXN (`0x71`) | 32×32 | 0x8000 | normal map. |
| `sample_fmt02.xpr` (fe2ig) | TX2D | L8 (`0x02`) | 128×128 | 0x4000 | scratch pattern mask. |

Observed `data_size` is padded to a 4 KiB minimum/allocation granularity for
small textures (e.g. an 8×8 DXT1 texture may have `data_size=0x2000` and all-zero
pixels).

### 3.7 Encoding and round-trip verification

`xpr.py` implements DXT1/DXT3/DXT5/A8R8G8B8/L8 encoders:

* Color blocks: per-4×4-block channel min/max endpoints quantised to RGB565,
  palette built from quantised endpoints, nearest-palette indices (4-color; DXT1
  uses 3-color + transparent mode when a block has alpha < 128).
* DXT3 alpha: 4-bit rounding of alpha.
* DXT5 alpha: min/max endpoint ramp with nearest 3-bit indices.
* `patch_xpr(template, images)`: encodes at the template's exact format,
  dimensions, depth, endianness and tiling, overwrites only mip 0 in VidMem
  (trailing mips stay unchanged), preserving all SysMem bytes and file size.
* `create_xpr(image, format, ...)`: builds a fresh 0x54 SysMem header matching
  the observed layout, `data_size` padded to 4 KiB.

Round-trip results (decode → PNG → re-encode via template → decode and compare;
`xpr.py test-roundtrip`):

| Texture | Format | Header identical | Size identical | MAE | PSNR | Max error |
| --- | --- | --- | --- | ---: | ---: | ---: |
| `124-0.xpr` | DXT3 256×256 | yes | 65,632 | 0.241 | 49.54 dB | 3 |
| `carglassalpha_cot_col.xpr` | DXT1 256×256 | yes | 32,864 | 0.002 | 71.31 dB | 2 |
| `tireface.xpr` | DXT3 256×256×2 | yes | 262,240 | 0.129/0.144 | 53.66/53.34 dB | 12/9 |
| `paint-car-0.xpr` | A8R8G8B8 1024×1024 | yes | 4,194,400 | 0 | ∞ | 0 (**byte-identical**) |
| `paint-cot-0.xpr` | A8R8G8B8 1024×1024 | yes | 4,194,400 | 0 | ∞ | 0 (**byte-identical**) |
| `sample_fmt54.xpr` | DXT5 32×32 | yes | 16,480 | 0.065 | 54.77 dB | 6 |
| `sample_fmt02.xpr` | L8 128×128 | yes | 16,480 | 0 | ∞ | 0 (pixel-exact) |
| `tireface.xpr` (fe2ig) | DXT3 3D | yes | 262,240 | 0.129/0.144 | 53.66/53.34 dB | — |

New-file creation was also tested: `xpr.py create 124.png new124_dxt5.xpr
--format dxt5` produced a valid 65,632-byte XPR2 (`TX2D`, DXT5, 256×256,
swizzle 0x688) whose decode matches the source image.

**Caveats:** (1) For templates with trailing mip data (`data_size` > base
size), only mip 0 is rewritten; mips remain from the original texture. (2)
DXT encoders are simple bounding-box endpoint quantisers — visually clean and
tested, not optimal compression. (3) `TXCM` cube maps and formats beyond the
table above are parsed/reported but not decoded/encoded.

---

## 4. EA Tiburon Render Scene Format (`.rsf`)

Reference implementation: `tools/nascar09/rsf.py`.
Verified against `sprint\chevy\chevy_exterior.rsf` (699,056 bytes, 161 meshes,
18,661 triangles) and `PaceCar_exterior.rsf` (206,912 bytes, 81 meshes, 7,204
triangles). All integers described here are **little-endian**; 4CC tags are
stored byte-reversed (e.g. bytes `4D 4F 45 47` = `"MOEG"` = tag `"GEOM"`).

### 4.1 Container header and chunks

File starts with a 16-byte header: `"RSF\0"` followed by 12 zero bytes.

Every chunk has a 16-byte header:

| Offset | Size | Field |
| ---: | ---: | --- |
| `+0x00` | 4 | tag, byte-reversed 4CC (e.g. bytes `OFNI` = `INFO`) |
| `+0x04` | 4 | `a`: version/flags (INFO=0, JOBN=0, GEOM=2, TEXT=0, SHDR=0, MATL=1, SGRF=0) |
| `+0x08` | 4 | `size`: total chunk size including this 16-byte header |
| `+0x0C` | 4 | `data_offset`: offset from chunk start to payload (`0x10` in all observed chunks) |
| `+0x10` | `size-data_offset` | payload |

Chunks are laid out sequentially from `0x10` to EOF; there is no global file
size/checksum and no absolute file offsets inside payloads (all internal
references are implicit sequential or string names). Consequently, rebuilding
an RSF with changed chunk sizes only requires updating each chunk's `size`
field and re-concatenating.

Top-level chunk tables (offset = chunk start; payload = chunk + 0x10):

**`sprint\chevy\chevy_exterior.rsf` (all sprint makes identical):**

| Tag | Chunk offset | `a` | Chunk size | Payload size |
| --- | ---: | ---: | ---: | ---: |
| `INFO` | `0x000010` | 0 | `0x60` | `0x50` (80) |
| `JOBN` | `0x000070` | 0 | `0x20` | `0x10` (16, all zero) |
| `GEOM` | `0x000090` | 2 | `0x97530` | `0x97520` (619,808) |
| `TEXT` | `0x0975C0` | 0 | `0x8F0` | `0x8E0` (2,272) |
| `SHDR` | `0x097EB0` | 0 | `0x130` | `0x120` (288) |
| `MATL` | `0x097FE0` | 1 | `0x1A50` | `0x1A40` (6,720) |
| `SGRF` | `0x099A30` | 0 | `0x11080` | `0x11070` (69,744) |

**`PaceCar_exterior.rsf`:**

| Tag | Chunk offset | `a` | Chunk size | Payload size |
| --- | ---: | ---: | ---: | ---: |
| `INFO` | `0x000010` | 0 | `0x70` | `0x60` (96) |
| `GEOM` | `0x000080` | 2 | `0x29F00` | `0x29EF0` (171,760) |
| `TEXT` | `0x029F80` | 0 | `0xED0` | `0xEC0` (3,776) |
| `SHDR` | `0x02AE50` | 0 | `0x120` | `0x110` (272) |
| `MATL` | `0x02AF70` | 1 | `0x1320` | `0x1310` (4,880) |
| `SGRF` | `0x02C290` | 0 | `0x65B0` | `0x65A0` (26,016) |

PaceCar has no `JOBN` chunk.

### 4.2 INFO and JOBN

`INFO` payload: `u32 path_len`, followed by `path_len` ASCII bytes (source Maya
file path, NUL terminated). Chevy: 75-byte path
`F:\NASCAR09\Assets\Common\GameData\Vehicles\Models\exterior\COT_exterior.mb`.
PaceCar: 91-byte path `F:\NASCAR\Assets\Common\GameData\Vehicles\2008\Models\exterior\Pace_exterior.mb`.
`JOBN` payload: 16 zero bytes in chevy (optional job/name metadata).

### 4.3 GEOM chunk

GEOM payload is a sequential, count-prefixed collection of tables:

```
u32 vfmt_count
  VFMT entry * vfmt_count
u32 stream_count
  STRM entry * stream_count
u32 index_buffer_count
  INDX entry * index_buffer_count
u32 mesh_count
  MESH entry * mesh_count
u32 moeg_count
  MOEG entry * moeg_count
```

No padding/alignment between entries. Note that stream_count, index_buffer_count
and mesh_count are independent: chevy has 161/161/161, PaceCar has 70/37/81
(meshes reference streams and index buffers by index).

#### 4.3.1 VFMT (vertex format) entries

Each VFMT is: `b"TMFV"` (`VFMT` reversed), `u32 strlen`, ASCII descriptor
string, NUL byte. The descriptor is a whitespace-separated list of vertex
attributes:

```
<name>:<offset_hex>:<flags_hex>:<type>      (chevy style)
<name>:<offset_hex>:<type>                  (PaceCar style)
```

Examples (chevy, 5 formats, strides 32/28/20/16/24):

```
[0] stride 32: p0:00:00:4f16 n0:08:00:3s10n b0:0C:00:3s10n t0:10:00:4f16 i0:18:00:4u8 w0:1C:00:4u8n
[1] stride 28: p0:00:00:4f16 n0:08:00:3s10n t0:0C:00:4f16 i0:14:00:4u8 w0:18:00:4u8n
[2] stride 20: p0:00:00:4f16 n0:08:00:3s10n t0:0C:00:4f16
[3] stride 16: p0:00:00:4f16 n0:08:00:3s10n t0:0C:00:2f16
[4] stride 24: p0:00:00:4f16 n0:08:00:3s10n t0:0C:00:2f16 i0:10:00:4u8 w0:14:00:4u8n
```

PaceCar (6 formats; streams per format 39/1/1/4/1/24):

```
[0] stride 16: p0:00:4f16 n0:08:3s10n t0:0C:2f16
[1] stride 24: p0:00:4f16 n0:08:3s10n t0:0C:4f16 t2:14:2f16
[2] stride 32: p0:00:4f16 n0:08:3s10n t0:0C:4f16 t2:14:2f16 i0:18:4u8 w0:1C:4u8n
[3] stride 16: p0:00:4f16 n0:08:3s10n t0:0C:4f16
[4] stride 28: p0:00:4f16 n0:08:3s10n b0:0C:3s10n t0:10:4f16 t2:18:2f16
[5] stride 24: p0:00:4f16 n0:08:3s10n t0:0C:2f16 i0:10:4u8 w0:14:4u8n
```

Attribute types:

| Token type | Size | Meaning / decode |
| --- | ---: | --- |
| `4f16` | 8 | 4 × IEEE half-float. For `p`: `(x,y,z,w)` with `w=0`; for `t`: two UV pairs `(u0,v0,u1,v1)` (primary = first pair). |
| `2f16` | 4 | 2 × half-float (`(u,v)` UV pair). |
| `3s10n` | 4 | 3 × signed 10-bit packed normalised vector. Bits 0–9, 10–19, 20–29; each value in `[-512,511]` divided by 512 (sign-extend if ≥512), normalised to unit length. Bits 30–31 unused. Verified: decoded `n` and `b` vectors have length 0.997–0.999. |
| `4u8` | 4 | 4 unsigned bytes (skin bone indices or weights). |
| `4u8n` | 4 | 4 unsigned normalized bytes (weights, sum typically 255). |

Semantics: `p` position, `n` normal, `b` binormal/bitangent, `t0`/`t2` texture
coordinates (UV0 + optional UV1/tiling), `i` 4 bone indices, `w` 4 weights.
Positions are in **metres, Y up, +Z forward** in car space: no node transforms
or skinning are needed for static export. For chevy the global vertex bbox is
`min=(-1.081, -0.017, -2.727)`, `max=(1.071, 1.380, 2.535)` (5.26 m long, 2.15 m
wide, 1.40 m tall). For PaceCar: `min=(-1.013,-0.019,-1.968)`,
`max=(1.006,1.309,2.533)`.

#### 4.3.2 STRM (vertex stream) entries

Each stream:

| Offset | Size | Field |
| ---: | ---: | --- |
| `+0` | 4 | tag bytes `b"MRTS"` (`STRM` reversed) |
| `+4` | 1 | zero byte (pad) |
| `+5` | 4 | `field_a` (always 0 in observed files) |
| `+9` | 4 | `vertex_count` |
| `+13` | 4 | `stride` (bytes per vertex; matches the VFMT string size) |
| `+17` | 4 | `vfmt_index` (0-based index into VFMT table) |
| `+21` | `count*stride` | raw vertex data |

Header size before vertex data: 21 bytes.

#### 4.3.3 INDX (index buffer) entries

| Offset | Size | Field |
| ---: | ---: | --- |
| `+0` | 4 | tag bytes `b"XDNI"` (`INDX` reversed) |
| `+4` | 1 | zero byte |
| `+5` | 4 | `flags` (0) |
| `+9` | 4 | `index_count` |
| `+13` | 4 | format 4CC: bytes `b"61DI"` = `"ID16"` reversed → uint16, or `b"41DI"` = `"ID32"` reversed → uint32 (all NASCAR 09 observed buffers are `ID16`) |
| `+17` | `count * (2 or 4)` | index data, triangle list (3 indices per triangle) |

Header size before index data: 17 bytes.

#### 4.3.4 MESH descriptors (44 bytes each)

Each mesh i:

| Offset | Size | Field | Notes |
| ---: | ---: | --- | --- |
| `+0` | 4 | tag | bytes `b"HSEM"` (`MESH` reversed) |
| `+4` | 4 | 0 | |
| `+8` | 4 | tag | bytes `b"TSLT"` (`TLST` reversed) |
| `+12` | 4 | 0 | |
| `+16` | 4 | 0 | |
| `+20` | 4 | `tri_count` | triangle count; `index_count == 3 * tri_count` verified for all 161 chevy and 81 PaceCar meshes |
| `+24` | 4 | `vfmt_index` | vertex format index (matches stream's vfmt) |
| `+28` | 4 | `1` | flag |
| `+32` | 4 | `1` | flag |
| `+36` | 4 | `stream_index` | index into STRM table |
| `+40` | 4 | `index_index` | index into INDX table |

#### 4.3.5 MOEG entries (mesh objects: name, material, damage payload)

The final GEOM table is `moeg_count` variable-length records starting with
bytes `"MOEG"` (`GEOM` reversed). Record i (0-based) corresponds to mesh i:

| Offset | Size | Field |
| ---: | ---: | --- |
| `+0` | 4 | bytes `b"MOEG"` |
| `+4` | 4 | `8` (version/subtype) |
| `+8` | 4 | `name_len` |
| `+12` | `name_len` | mesh/part name (e.g. `LOD_12000\|roof\|roofShape`, `LOD_12000\|glass\|glassShape_Glass_LOD0`), NUL terminated |
| after NUL | 8 | `FF FF FF FF FF FF FF FF` sentinel |
| variable | — | per-part payload: mostly zeros for simple parts (70–130 bytes total); large entries (e.g. roof 4,066 B, hood 2,898 B, trunk 2,672 B, and three 2,126–2,130 B entries) hold collision/damage/lattice/morph data (contains packed 10-bit values and half-floats; semantics partially decoded) |
| trailer | 12 | `(u32 1, u32 self_index, u32 material_index)`; followed in some entries by 0–6 zero padding bytes |

* `self_index` is 0-based in chevy (0..160) and 1-based in PaceCar (1..81);
  use the record order as the authoritative mesh index.
* `material_index` is the 0-based index into the MATL table (chevy 0..38,
  PaceCar 0..20). Verified for all entries.
* Mesh names are shared one-to-one with `SGNodeRenderable` names in SGRF
  (same 161-name set in chevy; same 81-name set in PaceCar) — this is how the
  scene graph binds renderables to geometry.

Chevy LOD groups by name prefix: `LOD_12000` (53 meshes), `LOD_4000` (52),
`LOD_1000` (29), `LOD_500` (20), `LOD_40` (4 tires), plus single meshes
`bodyShape`, `engineShape`, `alphaBitsShape`. Most LOD_12000/LOD_4000 names
encode material variants (e.g. `Carpaint_LOD0`, `_Blown`, `_TornEdge`,
`NoBlends`). Note `LOD_12000` subset alone spans the whole car bbox
(11,423 triangles / 10,918 vertices).

### 4.4 TEXT chunk (texture references)

Payload: `u32 count`, then for each entry:

| Offset | Size | Field |
| ---: | ---: | --- |
| `+0` | 4 | bytes `b"TXET"` (`TEXT` reversed) |
| `+4` | 4 | `name_len` |
| `+8` | `name_len` | logical texture name, NUL terminated |
| next | 4 | `path_len` |
| next | `path_len` | source `.dds` path, NUL terminated |

Chevy (22 entries) examples:

```
[0] Carpaint_carStringOfPearls_file   -> F:/NASCAR09/Assets/Common/GameData/Vehicles/StringOfPearls_COL.dds
[1] Carpaint_LOD4_colorScratchDirtTexture_file -> .../dirtandscratch_COT_TRAN.dds
[2] Glass_LOD0_carGlassAlphaMask_file -> .../carGlassAlpha_COT_COL.dds
[6] Carpaint_LOD0_colorPaintTexture_file -> .../Textures/COT/24/24-01/paint_COL.dds
[7] Carpaint_colorNormalTexture_file  -> .../NormalMap_COT.dds
[10] RNAShader5_colorTexture_file     -> .../Textures/tireTread_COL.dds
[11] RNAShader12_colorTexture_file    -> .../Textures/tireFace.dds
... 22 entries total (index 0..21)
```

PaceCar has 45 TEXT entries. The logical names are assembled as
`<material>_<slot>_file`; `.dds` paths correspond to actual runtime textures
stored as `XPR2` resources in the `.ast` archives (e.g. `tireFace.dds` ↔
`tireface.xpr`, `carGlassAlpha_COT_COL.dds` ↔ `carglassalpha_cot_col.xpr`).

### 4.5 SHDR chunk (shaders)

Payload: `u32 count`, then per entry: 4CC bytes `b"RDHS"` (`SHDR` reversed),
`u32 path_len`, ASCII `.fx` path, NUL byte.

* Chevy (5): `car_glass.fx`, `car_interior.fx`, `car_alpha.fx`,
  `car_paint.fx`, `car_tire.fx` (indices 0..4).
* PaceCar (5): `car_paint.fx`, `car_tire.fx`, `car_interior.fx`,
  `car_lights.fx`, `car_glass.fx` (same structure, different order; material
  `shader_id` always indexes this table).

### 4.6 MATL chunk (materials)

Payload: `u32 material_count`, followed by records each beginning with
`b"LTAM"` (`MATL` reversed). Record layout:

| Offset | Size | Field |
| ---: | ---: | --- |
| `+0` | 4 | `b"LTAM"` |
| `+4` | 4 | 0 |
| `+8` | 4 | `name_len` |
| `+12` | `name_len` | material name, NUL terminated |
| next | 4 | `shader_id` — index into SHDR table (0..4); verified by all materials |
| property blocks... | | see below |

Each property block (all 39 chevy / 21 PaceCar materials have one):

| Field | Description |
| --- | --- |
| `u32 name_len`, `name`, NUL | property/shader-technique name (e.g. `Transparent`, `CarInterior`, `Alpha`, `CarPaint`, `CarTire`, `CarPaintLOD1NoMorphTargets`) |
| `u32 value` | always `2` in observed files (variant/version) |
| `u32 sub_count` | number of sub-entries |
| sub-entries × `sub_count` | see table |

Sub-entry:

| Field | Description |
| --- | --- |
| `4CC tag` | stored reversed: bytes `b"xet\x00"` = `tex`, `b"23f\x00"` = `f32`, `b"23i\x00"` = `i32`, `b"3v\x00\x00"` = `v3f` |
| `u32 flag` | always `1` |
| `u32 field_len`, `field name`, NUL | e.g. `colorPaintTexture`, `colorNormalTexture`, `carDegMask`, `specColor`, `uDirection`, `specularCosinePower`, `uTireIndex` |
| value | `tex`: `u32 texture_index` into TEXT array; `f32`: 4-byte float; `i32`: 4-byte uint; `v3f`: 12-byte 3×float |

Example (chevy MATL[36], `Carpaint_LOD0`, shader id 3 → `car_paint.fx`,
technique `CarPaint`): `carStringOfPearls->tex16`, `colorScratchDirtTexture->
tex1`, `colorPaintTexture->tex6`, `colorNormalTexture->tex7`, `carDegMask->
tex17`, `specColor=(0.73,0.73,0.73)`.

Material ids/shader mapping: shader_id 0 = glass (`Glass_LOD0/1`), 1 = interior
(`Interior_*`, `Driver_*`), 2 = alpha (`Alpha`, `Alpha_NoSkinning`,
`bump_Draft`), 3 = paint (`Carpaint_LOD0..3`, `Carpaint_LOD1_NoBlends`),
4 = tire (`tireTread_*`, `tireFL/FR/RL/RR_*`, `tire_frame`, blown/torn
variants).

### 4.7 SGRF chunk (scene graph)

Payload is a **preorder serialization** of scene-graph nodes (no on-disk
pointers; hierarchy is encoded via child counts). Node record common header:

| Offset | Size | Field |
| ---: | ---: | --- |
| `+0` | 4 | `label_len` |
| `+4` | `label_len` | type label (`SGNodeGroup`, `SGNodeTransform`, `SGNodeJoint`, `SGNodeLattice`, `SGNodeRenderable`), NUL terminated |
| next | 4 | `A = 4` (version) |
| next | 4 | `name_len` |
| next | `name_len` | node name (ASCII), NUL terminated |
| next | 6 | `00 00 10 00 00 02` for all non-renderable nodes; `00 00 14 00 00 02` for `SGNodeRenderable` |
| next | 4 | `00 00 00 01` flag/reference count |
| next | variable | type-specific payload |

Type-specific payloads:

* **`SGNodeGroup`** (chevy ×7, PaceCar ×7): `u32 num_children`.
* **`SGNodeTransform`** (chevy ×209, PaceCar ×72): `u32` (1) + `16 × f32` 4×4
  row-major matrix (64 bytes) + `u32 num_children`. Translation sits in the
  last row (`m[12..14]`), e.g. camera `persp` row 4 = `(3.069, 2.438, 6.416,
  1.0)`; `groundPlane_transform` has scale 12.0.
* **`SGNodeJoint`** (chevy ×37, PaceCar ×7): fixed **272-byte** payload; last
  4 bytes = `u32 num_children`, preceded by joint transform/bind data
  (4-byte flags=1 + multiple 4×4 matrix-like blocks of floats; exact
  matrix packing not required for static export because vertex positions are
  already in car space).
* **`SGNodeLattice`** (chevy ×1, PaceCar ×1): **276-byte** payload; starts
  with `u32 1`, `u32[3] dims` (`2,2,4`), then lattice control point data
  (3×f32 per point, 16 points for 2×2×4), then `u32 num_children` at end.
* **`SGNodeRenderable`** (chevy ×161, PaceCar ×81): no children. Payload:
  `u32 6`, `u32 flags` (1 or 4; 4 = has lattice/item references), `u32 1`,
  `u32 joint_count`, then `joint_count` length-prefixed joint name strings
  (`u32 strlen`, `strlen` chars, NUL terminator), then if `flags == 4`: `u32 3` followed by
  three items of `(u32 1, u32 len, string)` (each `ffd1LatticeShape`), then
  22 zero bytes.

Tree consistency: sum of `num_children` = nodes − 1 (414 for chevy's 415
nodes; 167 for PaceCar's 168), and a preorder walk from node 0 (`world`) visits
every node exactly once.

Chevy skeleton hierarchy (under `Skeleton → Root`, 12 children):
`frontmainjoint → chassisfront` with hood tether/bend, front-left/right wheel
tether, front-left/right nose rip→bend joints; `rearleftwheel_tether`,
`rearrightwheel_tether`; `rightdoor_rip→bend→frontrightarch_rip→bend`;
`leftdoor_rip→bend→frontleftarch_rip→bend`;
`rearrightdoor_rip→bend→rearrightarch_rip→bend`;
`rearleftdoor_rip→bend→rearleftarch_rip→bend`; `trunk_tether→bend`;
`rearleftback_rip→bend`; `rearrightback_rip→bend`; `left_flap`, `right_flap`.
Damage morph controllers are separate transform groups
`blendshape_group`, `blendshape_group_4000`, `blendshape_group_1000` etc.
(each with per-part `blendshape_*` transforms and tire
`blendshape_tireFlat/tireTurnOut/tireTurnIn` nodes) plus one
`SGNodeLattice ffd1LatticeShape`.

### 4.8 OBJ export (`rsf.py obj`)

`rsf.py obj FILE OUT.obj [--lod ALL|LOD_12000|...] [--mtl OUT.mtl] [--json OUT.json] [--raw-v]`

For each mesh selected by LOD prefix: emit all stream vertices (`v x y z`),
primary UVs (`vt u 1-v`, D3D V flipped to OBJ convention; use `--raw-v` to
disable flipping), normals (`vn nx ny nz`, unit length), then `g <mesh name>`,
`usemtl <material name>` and faces from the triangle-list index buffer
(`f v/vt/vn` with 1-based global indices). A companion `.mtl` is generated with
`newmtl <material>`, `Kd` from `specColor` if present, and `map_Kd <texture>.png`
from the primary albedo texture binding.

Test results on chevy exterior:

* all LODs: 161 groups, 19,281 vertices, 18,661 triangles, bbox
  `(-1.081,-0.017,-2.727)..(1.071,1.380,2.535)`;
* `--lod LOD_12000`: 53 groups, 10,918 vertices, 11,423 triangles, same bbox;
* all OBJ face indices valid, normals unit length, no NaN, 39 materials bound;
* orthographic software render of the exported triangles (side and top views)
  clearly shows the complete NASCAR COT stock car with roof, greenhouse,
  hood, fenders, wheels, interior and rear spoiler (saved under
  `work/nascar09_test/rsf_out/chevy_side_lod12000.png` and
  `chevy_top_lod12000.png`).

PaceCar exterior: 81 groups, 6,279 vertices, 7,204 triangles, bbox
`(-1.013,-0.019,-1.968)..(1.006,1.309,2.533)`.

`rsf.py rebuild FILE OUT` reassembles the file from parsed chunk envelopes and
verifies it is byte-identical (tested for both chevy and PaceCar:
`byte_identical=True`).

---

## 5. Conversion and Modding Strategy

### 5.1 Texture replacement pipeline (works today)

1. Extract the target `.xpr` from its `.ast` with `bgfa.py extract-one`
   (or extract from ISO directly).
2. Decode it with `xpr.py decode target.xpr out\target` → PNG(s). For TX3D
   textures, slices are written as `out\target_z0.png`, `_z1.png`, ...
3. Edit the PNG(s) (for 3D, edit individual slices or provide a vertical strip
   `width × height*depth`).
4. Re-encode against the original `.xpr` as template:
   `xpr.py encode out\target target.xpr new\target.xpr`. This preserves format,
   dimensions, SysMem resource table, D3DTexture header, endian swap and
   tiling, and overwrites mip 0 in VidMem (file size unchanged).
   For a brand-new texture use `xpr.py create image.png new.xpr --format dxt5`
   (supported: `dxt1`, `dxt3`, `dxt5`, `a8r8g8b8`, `l8`).
5. Repack the archive with `bgfa.py repack SRC REPL_DIR OUT`. This replaces
   entries whose names exist under `REPL_DIR` (preserving archive layout),
   re-deflates changed entries, realigns payloads and updates sizes. Because
   modified compressed sizes change, all offsets are recomputed; field widths
   are checked. For `qkl_boot.ast` (`off_w=3`, `align_shift=4`) the 256 MB
   offset ceiling is not a problem for the 186 MB archive unless it grows
   substantially; `qkl_fe2ig.ast` has 32-bit offsets with ×16 alignment (up to
   64 GB).

Texture-to-model mapping: read `rsf.py materials` for a vehicle and match
logical texture names/paths to `.xpr` entries in the AST (e.g. `tireFace.dds`
→ `tireface.xpr`, `carGlassAlpha_COT_COL.dds` → `carglassalpha_cot_col.xpr`,
`StringOfPearls_COL.dds` → `paint`/livery base). Car paint itself is a
combination: `colorPaintTexture` (paint base), `carStringOfPearls` (livery
decal/paint layer, with alpha), `colorNormalTexture` (normal map),
`carDegMask` (damage mask), `colorScratchDirtTexture` (dirt/scratch overlay).
`124-0.xpr` is a car number decal; `paint-car-0.xpr` / `paint-cot-0.xpr` in
`qkl_boot.ast` are flat-colour 1024×1024 placeholder paint sheets (not
full liveries).

### 5.2 RSF → OBJ (works today)

`rsf.py obj chevy_exterior.rsf out.obj --lod LOD_12000` exports a clean,
correctly oriented/UV'd static OBJ + MTL for inspection or re-authoring in
Blender/Maya. Use `--lod ALL` to include all LOD and damage/torn/blown variant
meshes.

### 5.3 Injecting a custom 3D mesh (e.g. NR2003 `.3do`) back into an RSF

**Verdict: technically feasible; "same-size in-place" is not practical, but
"rebuilt `.rsf`" is fully supported by the format and requires no unknown
global offsets.**

Why rebuilt RSF is straightforward:

* The container has no absolute file offsets and no checksum; chunks are
  sequential and self-sized. Rewriting GEOM changes only its `size` field
  (chunks after GEOM simply shift).
* Inside GEOM all tables are count-prefixed and sequential, referenced by
  small integer indices. Vertex data can change size freely (limited by the
  fixed-width index format and per-stream count).
* SGRF references geometry only by shared **name** (`MOEG` name ↔
  `SGNodeRenderable` name), so replacing geometry under an existing part name
  keeps the scene graph, transforms and skinning nodes intact.

Exact requirements and constraints:

1. **Coordinate system & scale.** RSF vertices are 4×float16 position in car
   space: metres, Y-up, +Z forward, origin at approximate car centre on the
   ground plane. Chevy bbox `x ∈ [-1.08, 1.07]`, `y ∈ [-0.02, 1.38]`,
   `z ∈ [-2.73, 2.54]`. NR2003 `.3do` meshes must be converted from their
   units/orientation (and if needed scaled/normalised) into this frame. Wheels
   must line up with the tire locations and joint names (`tireFL/FR/RL/RR`,
   wheelbase/track) if tire animations/positions are to work. Note that
   NASCAR 09 exterior is a COT body while NR2003 2006 mod cars are Gen-4
   bodies — proportions and greenhouse differ, so body meshes and interiors
   need matching adjustments.
2. **Vertex format.** Reuse one of the template VFMT strings so the shader
   pipeline stays valid. Best choices are format `3` (`p 4f16 + n 3s10n +
   t 2f16`, 16-byte stride, static UV0) or format `2` (20 bytes, `t 4f16`);
   format `4` (24 bytes) adds `4u8` bone indices/weights if the mesh must
   deform with the existing joints. Encode positions as IEEE half-floats (max
   error ~1 mm at these ranges), normals as 3×signed 10-bit /512 normalised
   (bonus: binormal optional field `b` for format 0/1), UVs as half-floats.
   Primary UV is the first `(u,v)` pair of the `t` attribute; a second UV pair
   is optional. UV V is top-left in the data; OBJ export flips it.
3. **Index format.** `ID16` uint16 triangle list: each mesh/stream is limited
   to ≤ 65,535 vertices (all current meshes are far below; largest stream was
   797 vertices). Split larger `.3do` meshes into multiple sub-meshes if
   needed. Triangles must be a multiple of 3 indices.
4. **Mesh slots & materials.** Each mesh is described by:
   * one STRM entry (`count`, `stride`, `vfmt_index`, vertex bytes);
   * one INDX entry (`index_count`, format `ID16`, index bytes);
   * one 44-byte MESH entry (`tri_count`, `vfmt_index`, `stream_index`,
     `index_index`);
   * one MOEG entry: name string in the same `LOD_12000|part|partShape` style
     (or any unique name matching an `SGNodeRenderable`), correct material
     index in the trailer.
   Material index selects MATL (shader id + texture slots + params). Paintable
   exterior body panels should use `Carpaint_LOD0` (index 36 in chevy), glass
   `Glass_LOD0` (0), interior `Interior_LOD0` (1), tires `tireFL_LOD0` etc. For
   a visual body replacement you can keep the original material indices per
   part (mapping new sub-meshes to the old part names) so existing paint/livery
   bindings remain valid.
5. **UV layout / liveries.** The car paint textures (`colorPaintTexture`,
   `carStringOfPearls` decal layer, normal map, dirt/scratch, damage mask) are
   sampled with the mesh's primary UV. A custom `.3do` mesh's UVs must be
   laid out for whichever paint/decal atlases you ship. For NR2003 livery/submesh
   replacement the cleanest route is to generate new `paint_COL`/livery
   texture(s) from the NR2003 `.cup.car`/`.mip` assets using UVs that you
   author/remap in the new mesh, then replace the corresponding `.xpr`
   textures (Section 5.1). Existing NASCAR 09 livery atlases will not align
   with NR2003 UVs.
6. **Damage morphs / joints / lattices.** Damage shapes are represented by
   SGRF `SGNodeJoint` rip/bend nodes, per-part `blendshape_*` transform groups,
   `SGNodeLattice ffd1LatticeShape`, vertex skin weights (`i`/`w`), and
   per-part extra data in long MOEG records (collision/morph payloads, not
   fully decoded). A dropped-in static mesh that only uses VFMT 2/3 (no
   skinning) will render correctly in its undamaged state, but in-game
   deformation/detachment of that part may be wrong or ignored. Options:
   (a) preserve original MOEG payloads and joint/lattice references for
   same-name parts (minimum-risk for undamaged look); (b) strip/retain
   skeleton nodes as-is and accept non-deforming replacement; (c) if full
   damage support is needed, retain the original VFMT with `i`/`w` and hand
   weight new vertices to the existing named joints, and keep/replace
   blendshape data — this is the hardest part and the MOEG damage payload is
   still an open research area.
7. **LODs and variants.** The file contains many LOD levels (`LOD_12000`,
   `LOD_4000`, `LOD_1000`, `LOD_500`, `LOD_40`) and damage variants (`_Blown`,
   `_TornEdge`, `NoBlends`). For a minimum viable replacement, override only
   the `LOD_12000` part meshes (53 meshes, 11,423 tris) and leave lower LODs
   alone (they will pop in at distance), or generate decimated versions for
   each LOD. Alternatively replace a mesh in place with a similarly sized mesh
   and keep all other LOD/variant geometry from the original (parts would
   mismatch at distance).
8. **Rebuild procedure summary.**
   (a) Parse RSF with `rsf.py`, choose target mesh index(es) (matched by MOEG
   name / LOD).
   (b) Encode new vertices/indexes with the chosen VFMT/stride; write new STRM
   count/data and INDX count/data and MESH fields (tri_count, vfmt, indices).
   (c) If vertex/triangle counts change, rewrite GEOM payload with updated
   counts and sizes and update GEOM chunk `size`; re-concatenate all chunks.
   (d) Verify with `rsf.py info` and `rsf.py obj` (bbox/tri counts/visual
   render).
   (e) Compress the rebuilt `.rsf` into the target AST entry via `bgfa.py repack`
   (`sprint\chevy\chevy_exterior.rsf` in `qkl_fe2ig.ast`; remember all four
   sprint makes are separate identical entries — replace whichever the game
   loads per manufacturer, and note `qkl_boot.ast` also contains one copy for
   chevy). PaceCar lives in `qkl_misc.ast`.
   (f) Test in-game; keep the original RSF to revert if damage/animations
   misbehave.

This "rebuilt RSF" path does not depend on any unknown format feature; the
only geometry-injection work is implementing the NR2003 `.3do` → vertex stream
/ index buffer converter and a small GEOM writer (straightforward extension of
`rsf.py`). Scope the first milestone to undamaged `LOD_12000` exterior parts
with existing material indices and new livery textures, then iterate on LODs
and damage.

---

## 6. Verification Commands and Artifacts

All scratch/test output is under `work/nascar09_test/` (gitignored).

```powershell
# BGFA
python tools/nascar09/bgfa.py info work/nascar09_test/storages.ast
python tools/nascar09/bgfa.py test-roundtrip work/nascar09_test/storages.ast
python tools/nascar09/bgfa.py test-roundtrip "D:\...\NASCAR 09 (Europe).iso@0x39bee800+0xacd110"
# -> rebuilt size=11325712 original=11325712 bytes-identical=True; content round-trip OK for 352 entries
# (all 4474 entries of qkl_misc, 4286 of qkl_boot and 1502 of qkl_fe2ig also
#  verified to parse + decompress to exact size, 0 failures)

# XPR
python tools/nascar09/xpr.py info work/nascar09_test/extracted/qkl_boot__tireface.xpr
python tools/nascar09/xpr.py decode work/nascar09_test/extracted/qkl_boot__tireface.xpr work/nascar09_test/out/tireface
python tools/nascar09/xpr.py test-roundtrip work/nascar09_test/extracted/qkl_boot__124-0.xpr work/nascar09_test/rt
python tools/nascar09/xpr.py test-roundtrip work/nascar09_test/extracted/qkl_boot__paint-car-0.xpr work/nascar09_test/rt
python tools/nascar09/xpr.py create work/nascar09_test/out/124.png work/nascar09_test/rt/new124_dxt5.xpr --format dxt5

# RSF
python tools/nascar09/rsf.py info work/nascar09_test/extracted/qkl_fe2ig__sprint_chevy_chevy_exterior.rsf
python tools/nascar09/rsf.py materials work/nascar09_test/extracted/qkl_fe2ig__sprint_chevy_chevy_exterior.rsf
python tools/nascar09/rsf.py tree work/nascar09_test/extracted/qkl_fe2ig__sprint_chevy_chevy_exterior.rsf
python tools/nascar09/rsf.py obj work/nascar09_test/extracted/qkl_fe2ig__sprint_chevy_chevy_exterior.rsf work/nascar09_test/rsf_out/chevy_exterior_all.obj
python tools/nascar09/rsf.py obj work/nascar09_test/extracted/qkl_fe2ig__sprint_chevy_chevy_exterior.rsf work/nascar09_test/rsf_out/chevy_exterior_LOD12000.obj --lod LOD_12000
python tools/nascar09/rsf.py rebuild work/nascar09_test/extracted/qkl_fe2ig__sprint_chevy_chevy_exterior.rsf work/nascar09_test/rt/chevy_rebuilt.rsf
python tools/nascar09/rsf.py inject-analysis work/nascar09_test/extracted/qkl_fe2ig__sprint_chevy_chevy_exterior.rsf
```

Verified checks in `work/nascar09_test/`:

* `out/124.png` — "124" number decal, visually confirmed; DXT3 → PNG.
* `out/carglass.png` — 4-pane glass alpha mask, visually confirmed.
* `out/tireface_z0.png`, `out/tireface_z1.png` — Goodyear Eagle sidewall and
  tread, clean TX3D untiling confirmed.
* `rt/qkl_boot__*_roundtrip.xpr` — round-trip textures (stats in §3.7);
  `rt/qkl_boot__paint-car-0_roundtrip.xpr` is byte-identical to the original.
* `rsf_out/chevy_exterior_all.obj`, `chevy_exterior_LOD12000.obj`,
  `PaceCar_exterior.obj` (+ `.mtl`, `.json`) — validated (0 bad faces, unit
  normals, no NaN).
* `rsf_out/chevy_side_lod12000.png`, `chevy_top_lod12000.png` — software
  renders of exported geometry confirming a coherent stock-car shape.
* `rt/storages_mod.ast`, `rt/chevy_rebuilt.rsf`, `rt/pace_rebuilt.rsf` —
  repack/rebuild fidelity checks.

---

## 7. Known Unknowns / Future Work

* **BGFA `checksum @0x08`** — 32-bit hash not matching standard CRC32/Adler32;
  preserved unchanged by `bgfa.py repack`. Needs in-game test to confirm the
  loader ignores it, or further RE to identify the hash.
* **BGFA config `b0`** — layout flag (1 for `storages.ast`/nested shaders);
  semantics not required by the parser (all fields are driven by `b1`–`b12`).
* **XPR2 trailing mips** — mip levels beyond level 0 are not regenerated by
  `xpr.py encode`; only mip 0 (base level) is rewritten. For distant-LOD
  correctness, mip chain rebuilding or mip-preserving edits are future work.
* **XPR2 `TXCM` cube maps / other GPU format codes** — parsed and reported,
  not decoded/encoded.
* **Degenerate 1-pixel-wide textures** — one raw 1×32 sample did not follow the
  standard tiling formula; not relevant to car textures but worth noting.
* **MOEG long payloads, SGNodeJoint matrix packing, SGNodeLattice edit
  semantics, and actual damage-morph application in-engine** — partially
  decoded (sizes, child counts, trailer indices, lattice dims, joint names);
  full damage morph reconstruction/injection remains open. Static OBJ export
  does not require them.
* **TGA/DDS ↔ XPR texture-name mapping** — TEXT paths point to `.dds` names
  while runtime textures are XPR2 `.xpr` entries in the ASTs; mapping is by
  filename (`tireFace.dds` ↔ `tireface.xpr`), with some generic names
  (`file3`, `white.dds`) requiring lookup of matching XPR entries.
