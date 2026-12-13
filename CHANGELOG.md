# Changelog

Per-commit changelog of **`larp-amd-rdna1`** (branch `rt-off-freaky`), built on [freaky-larp-group/freaky-larp](https://gitlab.com/freaky-larp-group/freaky-larp) (`3.0.6`, commit `31b1f12`) / `larpcity/larp v1.3.0` with the 4-pillar AMD RDNA 1 no-RT compatibility layer and `MrEikka/jaxe` GPL-3.0-or-later VRAM/RAM ports.

See [CHANGES.md](CHANGES.md) for the full technical breakdown against upstream and sibling branches.

## [v0.3.0-testfix.1] – 2026-12-13 (`rt-off-freaky`)

- Update upstream `freaky-larp-group/freaky-larp` from `2.1.1` (`1d40a7e`) to **`3.0.6`** (`31b1f12`) and reapply the 4-pillar RDNA 1 no-RT compatibility layer (preserving `thin::for_external` in `raw_host_list`/`with_state`, `Res` + `Upscaler`/`Frame Gen` F9 overlay rows, and `MrEikka/jaxe` ports).

## [v0.3.0] – 2026-12-10 (`rt-off-freaky`)

- `a3561ca` (2026-12-10) Require README, CHANGES, and CHANGELOG verification in AGENTS.md
- `ef61492` (2026-12-10) Bump version.toml to v0.3.0
- `6460914` (2026-12-10) Add AGENTS.md and port jaxe VRAM/RAM/DoF/awake optimizations (GPL-3.0)
- `c481aa7` (2026-12-10) Update rt-off-freaky to freaky-larp 2.1.1 (1d40a7e) and reapply RDNA 1 compatibility

## [v0.2.0] – 2026-12-09 (`rt-off-freaky`)

- `fe29994` (2026-12-09) Apply freaky-larp 2.0.0 (abf32ef) with RDNA 1 compatibility, version.toml, and CHANGES.md
- `7e794c6` (2026-12-09) Remove release workflow (manual release builds)
- `0bfa87d` (2026-12-09) Add version.toml manifest and underscore artifact versioning in release workflow
- `9d151aa` (2026-12-09) Fix topology restore after mesh-fallback batch flush
- `fe22796` (2026-12-09) Apply RDNA 1 no-RT compatibility layer on larp-xmem 1.6.1 and add CHANGES.md
- `02ad8c6` (2026-12-09) Apply DekompileDisDih/larp-xmem 1.6.1 (7312db6) onto rt-off-xmem
