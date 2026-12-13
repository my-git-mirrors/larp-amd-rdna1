# Agent Maintenance Guide (`larp-amd-rdna1`)

This document explains how to maintain the active branches of **`larp-amd-rdna1`**, perform upstream updates while preserving full AMD RDNA 1 compatibility, and follow the repository's versioning and release workflow.

---

## 1. Active Branches & Upstream Repositories

| Branch | Status | Upstream Source | Base Layer | Purpose |
|---|---|---|---|---|
| **`rt-off`** *(default)* | **Active** | `https://github.com/iceboerg00/larp-amd.git` (`upstream/main`) | `larpcity/larp 1.2` + `larp-amd` | Native Windows & Linux RDNA 1 build with the full `larp-amd` Windows/Adrenalin workaround suite (`amdgen`, Anti-Lag 2, RX 5000/6000 shader fixes). |
| **`rt-off-freaky`** | **Active** | `https://gitlab.com/freaky-larp-group/freaky-larp.git` (`main`) | `larpcity/larp 1.3.0` + `freaky-larp` | High-performance Linux/RADV + Windows RDNA 1 build with `mimalloc`, `larp-recomp`, ReBAR `GPU_UPLOAD` (`LARP_REBAR_FED_HEAP`, `LARP_REBAR_BUFOBJ`, `LARP_REBAR_TAKEN`), AVX2 BCPack, RADV SDMA transfer queue, Wine+AMD allocator/alias fixes, and engine QoL features. |
| **`rt-off-vodka`** | **Active** | `https://github.com/skuza-oss/vodka.git` (`main`) + `https://github.com/VGLALALA/vodka-rdna.git` (`main`) | `skuza-oss/vodka 0.7.0` + `vodka-rdna 1.3.1` | VODKA runtime (`vodka.exe`) with RDNA 1 4-pillar no-RT compatibility, VODKA 0.7.0 streaming/FOV/Tequila improvements, and `vodka-rdna` v1.3.0–1.3.1 AMD/RADV fixes. |
| `rt-off-xmem` | Legacy / frozen | `https://git.gtahub.st/github/DekompileDisDih--larp-xmem.git` | `larpcity/larp 1.3.0` | Superseded by `rt-off-freaky` (which continues `larp-xmem 1.6.1`). Do not update unless explicitly requested. |

- **Origin remote:** `https://git.gtahub.st/BluTiger/larp-amd-rdna1.git`
- **License:** **GPL-3.0-or-later**. Whenever porting code from GPL-3.0 projects (e.g., `MrEikka/jaxe`, `VIctory-RDNA1-Hybrid`, `freaky-larp`, `larp-amd`), preserve GPL-3.0-or-later attribution in file doc comments, `CHANGES.md`, and `README.md`.

---

## 2. How to Perform Upstream Updates

Always update **`rt-off`** and **`rt-off-freaky`** independently using their respective upstreams. Never blindly rebase or overwrite RDNA 1 files without inspecting the upstream diff first.

### Step 1 — Fetch & Inspect Upstream Changes
1. Read `version.toml` on the target branch to find the last merged upstream commit (`[[merged]] commit = "<old_sha>"`) and version.
2. Fetch the upstream repository:
   - For **`rt-off`**: `git fetch upstream --tags` (tracks `iceboerg00/larp-amd`).
   - For **`rt-off-freaky`**: fetch `https://gitlab.com/freaky-larp-group/freaky-larp.git` (either via a local remote or an isolated scratch clone).
3. Inspect the commit log and diff stat from `<old_sha>..HEAD` on upstream:
   - Check `Cargo.toml` / `Cargo.lock` for dependency or toolchain (`rust-toolchain.toml`) changes.
   - Check which changed upstream files overlap with the RDNA 1 compatibility layer and ported `jaxe` modules.

### Step 2 — Analyze RDNA 1 Interaction Risks Before Merging
Before applying upstream changes, verify how they interact with the **4 RDNA 1 compatibility pillars** and ported memory modules:

1. **Pillar 1 — Mesh-as-Compute + 3-Phase Batched Deferred Draw Execution:**
   - `crates/larp-shader/src/emit/mesh_vs.rs`, `crates/larp-shader/src/emit/lower.rs`
   - `crates/larp-gpu/src/mesh_indirect.rs`, `crates/larp-gpu/src/host.rs` (`MeshScratchPool`, `require_shader_caps`)
   - `crates/larp-gpu/src/draw.rs` (`PendingMesh`, `flush_mesh_batch`, `ensure_heaps`, `bind_stage`, `emit_topology` restore after mesh batch flush)
   - `crates/larp-gpu/src/pipeline.rs`, `crates/larp-gpu/src/pipeline/host.rs`, `crates/larp-gpu/src/shader_cache.rs` (`MFB2` cache, 66-byte `KEYED` header, `MESH_COMPUTE_SPACES` register-space shift)
   - **Watch out for:**
     - New root parameters (e.g., `Stage::sampler_table`) must account for `mesh_out`'s 12 root dwords before the 64-dword root-signature budget check, and use `SAMPLER_SPACE + shift`.
     - Descriptor heap changes (e.g., `lists_heap()`, `Option<[usize; 2]>`) must live inside `ensure_heaps()` so both normal draws and mesh-as-compute Stage 0 bind them.
     - `bind_stage()` must use `dst_compute` (not `compute`) for all root bindings.
2. **Pillar 2 — `SV_Barycentrics` & Weighted Interpolation Fallback:**
   - `crates/larp-shader/src/emit/bary_gs.rs`, `emit/lower.rs`, `emit/rect.rs`, `emit/container.rs`, `emit/shader.rs`
   - `crates/larp-gpu/src/host.rs` (`LARP_HOST_BARYCENTRICS`, `LARP_BARY_APPROX`, non-exiting `require_shader_caps()`).
3. **Pillar 3 — No-RT Mode A Lighting, Reflections & Shadow Shaders:**
   - `shaders/replace/trace_shadow_rays.hlsli` (`#ifdef LARP_NO_RT` miss-only stub) and the 5 `CS_TraceShadowRays_*` shaders (`002e93a6cc2aa355`, `07c93bfb77fecebb`, `0e64f14fae060d04`, `96ccb14ef981fd85`, `dbdbf36298727135`).
   - `crates/larp-gpu/build.rs` & `crates/larp-gpu/src/shader_replace.rs` (embedded `-DLARP_NO_RT=1` DXILs — **both 1M and 2M** variants on `rt-off-freaky`; 1M on `rt-off`).
   - `crates/larp-gpu/src/ambient.rs` and its 9 hooks in `crates/larp-gpu/src/draw.rs`.
   - `crates/larp-gpu/src/bvh.rs`, `memory.rs` (`empty_ready`), `host.rs` (non-exiting `require_ray_queries()`), `larp-shader/src/emit/sites.rs`.
4. **Pillar 4 — FSR 3.1.6 AA, 8 GB VRAM/RAM Protections & F9 Overlay:**
   - `crates/larp-gpu/src/ffx.rs` (typeless depth flags), `mips.rs` (512 MiB kept-mip auto-cap on ≤8 GiB GPUs), `overlay/perf.rs` (`Res` and `Upscale` rows), `dlss.rs`, `settings.rs` (`ultra quality` `0.77` preset).
   - Ported `MrEikka/jaxe` modules: `copyheaps.rs`, `memory_saver.rs`, `nodof.rs`, `display_awake.rs` (plus `ownedslab.rs` and `residency.rs` on `rt-off`).

### Step 3 — Perform a Clean 3-Way Merge
1. Use a 3-way merge (`git merge-file`) with:
   - **Base:** `<old_sha>` (the previous upstream commit recorded in `version.toml`)
   - **Ours:** current branch `HEAD` (with RDNA 1 layer + ported modules)
   - **Theirs:** new upstream `HEAD`
2. **Skip automatically:**
   - `.github/workflows/*` (CI workflows stay removed; releases are built and published manually).
   - Root `README.md` (maintain this fork's own README; port relevant documentation notes manually).
3. Manually resolve every merge conflict and verify all clean 3-way merges in overlapping files (especially `draw.rs`, `pipeline/host.rs`, `host.rs`, `lower.rs`, `trace_shadow_rays.hlsli`, `shadow.rs`).
4. Confirm zero conflict markers remain (`rg "^(<<<<<<<|=======|>>>>>>>)"`).

### Step 4 — Build, Verify, Update Metadata & Commit
1. Cross-compile the Windows release binary (`x86_64-pc-windows-msvc`) with `dxc` available:
   - Ensure `target/x86_64-pc-windows-msvc/release/larp.exe` builds with zero errors.
   - Verify all `target/shader-replace/*.dxil` shaders and embedded `.nort.dxil` (and `.nort.wide.dxil` on `rt-off-freaky`) shaders compile cleanly.
   - Note for Linux cross-builds with `clang-cl` + MSVC sysroot: use `CC_x86_64_pc_windows_msvc=clang` (with MSVC/Win10 `-isystem` paths) and `CXX_x86_64_pc_windows_msvc=clang-cl` so `blake3`'s `.S` assembly build does not fail on read-only cargo registries.
2. Update `version.toml` (`[[merged]]` version/commit and `[base]` commit if updated).
3. **Pre-commit & pre-push documentation check (required on every active branch — `rt-off` and `rt-off-freaky`):** Before committing and before pushing commits, verify that **`README.md`**, **`CHANGES.md`**, and **`CHANGELOG.md`** (where present) are completely up to date on every active branch (new upstream versions/commits, ported features/switches, branch comparison tables, and GPL-3.0-or-later credits).
4. Run a privacy check (`git diff`) to ensure no personal usernames, local home paths, tokens, or personal emails appear in any tracked file or commit metadata.
5. Commit with the repository's configured identity (`BluTiger <65156144+Blu-Tiger@users.noreply.github.com>`). **Do not push** unless explicitly asked by the user — and before pushing, re-verify that `README.md`, `CHANGES.md`, and `CHANGELOG.md` are up to date across all active branches.

---

## 3. Versioning & Release Workflow

### Manifest (`version.toml`)
Each active branch carries a `version.toml` at the repository root:

```toml
[fork]
name = "larp-amd-rdna1"
version = "0.2.0"
channel = "rt-off"          # or "rt-off-freaky"

[base]
name = "larp"
repo = "larpcity/larp"
version = "1.2"             # or "1.3.0"
commit = "<short_sha>"

[[merged]]
name = "amd"                # or "freaky"
repo = "iceboerg00/larp-amd"
version = "4.6.1"           # or "2.1.1"
commit = "<short_sha>"
```

### Artifact Naming Convention (Option D — Underscore-Delimited)
Release archives encode the fork version, branch channel, merged upstream version, base `larp` version, and branch commit short SHA:

```text
<fork.name>_v<fork.version>_<fork.channel>_<merged.name><merged.version>_<base.name><base.version>_<short_sha>.zip
```

Examples:
- `larp-amd-rdna1_v0.2.0_rt-off_amd4.6.1_larp1.2_<sha>.zip`
- `larp-amd-rdna1_v0.2.0_rt-off-freaky_freaky2.1.1_larp1.3.0_<sha>.zip`

### Manual Single-Tag Release Process
- **No GitHub/Gitea Actions release workflows** are kept in the repository; releases are built locally and uploaded manually under a **single release tag** (e.g., `v0.2.0`, `v0.3.0`) containing the zip artifacts for every active branch.
- Bump `[fork] version` in `version.toml` across all active branches together when cutting a new release tag, and verify `README.md`, `CHANGES.md`, and `CHANGELOG.md` (where present) are up to date on every active branch before committing or pushing.
- Each release `.zip` contains:
  - `bin/larp.exe`
  - `bin/shader-replace/*` (all compiled `.dxil`, `.views`, `.interface` files)
  - `README.md`, `CHANGES.md`, `CHANGELOG.md` (if present), `version.toml`, `LICENSE`
  - `BUILD.txt` (`tag`, `version`, `branch`, `commit`, `date`)
