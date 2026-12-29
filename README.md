# NASCAR 09 (Xbox 360 / NOBK.Online) — Piston Cup 2006 Mod

Open-source tooling and conversion pipeline to bring the **NR2003 Piston Cup Racing Series 2006 (`PCRS2006`)** mod (3D car bodies, paint schemes, driver roster, portraits, and pace car) to **NASCAR 09 (Xbox 360 / `ChunchunQ/nascar09recomp` / NOBK.Online)**.

## Repository Layout

- `tools/nr2003/` — NR2003 (`PCRS2006.dat`, `.3do`, `.cup.car`, `.mip`, `.stp`) extractors & converters
- `tools/nascar09/` — NASCAR 09 Xbox 360 (`BGFA1.05` `.ast`, `.xpr`, `.rsf`, roster/DB) unpackers, converters, and patchers
- `docs/` — Binary format specifications, roster/online architecture research, and NOBK integration notes
- `mod/` — Generated configs, mappings, and build scripts (game assets and ISOs are never committed)

## Legal

No copyrighted EA Sports, NASCAR, or Pixar/Disney game assets are stored in this repository. Users supply their own legal Xbox 360 copy of NASCAR 09 and the NR2003 `PCRS2006` mod package.
