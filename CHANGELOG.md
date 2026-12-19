# Changelog

Per-commit changelog of **`larp-amd-rdna1`** (branch `rt-off`), forked from [iceboerg00/larp-amd](https://github.com/iceboerg00/larp-amd) (upstream `amd-4.7.3`, commit `3b762b7`).

All upstream commits up to `2026.12.06-amd-4.3-test1` (`39da78c`) are squashed into a single base entry at the bottom.


## [v0.3.0-testfix.3] – 2026-12-19 (`rt-off`)

- Fix Windows RX 5700 XT TDR/hang issues in mesh-fallback batching and learned-hash persistence:
  - `shader_cache.rs`: call `sync_all()` after writing `no-live-quads-learned.txt` so learned hashes are not lost on hard TDR reboots.
  - `emit/mod.rs`: add `4cde906781d9b043` and `3847458f4cebb0ba` to `DEFAULT_NO_LIVE_QUADS` (native Windows RX 5700 XT DRED reports).
  - `mesh_indirect.rs` & `host.rs`: align `MeshScratchPool::Commands` and `SINGLE_CMD_BYTES` to `256` bytes (`512 KiB` ring) so consecutive indirect mesh slots never share a 128-byte GFX10 L2 cache line.
  - `draw.rs`: always emit whole-buffer D3D12 Enhanced Barriers back to `UNORDERED_ACCESS` on `cmd_buf` (before Phase 1) and `data` (before Phase 2) in `flush_mesh_batch`, including on non-wrapping batches.
- Bump `version.toml` to `0.3.0-testfix.3` and update `README.md`, `CHANGES.md`, and `CHANGELOG.md`.

## [v0.3.0-testfix.2] – 2026-12-18 (`rt-off`)

- `72551ce` (2026-12-18) Bump `version.toml` to `0.3.0-testfix.2` and update docs (`README.md`, `CHANGES.md`, `CHANGELOG.md`).
- `0ed9cd2` (2026-12-14) Sync `README.md`, `CHANGES.md`, and `CHANGELOG.md` on `rt-off`.
- `8493881` (2026-12-14) Fix mesh-fallback `capture_stage` / `bind_stage` passing `None` for `list_ctx` (restores all mesh-fallback draws on RDNA 1).
- `9dc8bd4` (2026-12-14) Force `MeshExact::Off` when lowering mesh-as-compute so `setMeshOutputCounts` is never emitted into compute DXIL (fixes Windows `amdxc64.dll+0x7da44a` `0xc0000005` shader compiler crashes / 12-worker pipeline deadlock and Mesa ACO `@set_vertex_and_primitive_count` aborts).
- `b47418a` (2026-12-14) Improve RDNA 1 (GFX10.1) mesh indirect skip (`InstanceCount = 0` / `ThreadGroupCountY/Z = 0`), mesh batch sync/locks (`note_gpu_work`, `bump_indirect_epoch`, lock-free `keep_unk`), Wave64 `ambient.rs` occupancy, and off-lock `ownedslab.rs` heap drops (`place_with_gone`, `LARP_COPY_SLAB`).

## [v0.3.0-testfix.1] – 2026-12-13 (`rt-off`)

- `a48acd0` (2026-12-13) Merge upstream `iceboerg00/larp-amd` **`amd-4.7.3`** (`5414ec2`, `9fc9808`, `3b762b7`): new `larp 1.3` graphics layer and shader translator, AMD `first-lane` heap handle preservation fix (`amd-4.7.1`), low-memory pipeline build completion fix, RX 6000 compute queue / shadows fix, native display keep-awake, `ownedslab`, `residency`, `larp-deflate`, `larp-opus`, and `mimalloc`.
- Reapply 4-pillar RDNA 1 no-RT compatibility layer (mesh-as-compute + 3-phase batching with `flush_replay` before Phase 3, `SV_Barycentrics` fallback, 5 embedded `-DLARP_NO_RT=1` shadow-ray shaders + 9 `ambient.rs` hooks, `memory_saver` + `nodof` from `MrEikka/jaxe`).
- `9875f3c` (2026-12-11) Add RDNA 1 pixel programs `398971d1222d8f95` and `19acd330dacc8f32` to `DEFAULT_NO_LIVE_QUADS` (tester DRED reports).

## [v0.3.0] – 2026-12-10 (`rt-off`)

- `d8e61fa` (2026-12-10) Require doc checks in AGENTS.md and update README, CHANGES, and CHANGELOG for v0.3.0
- `cce641e` (2026-12-10) Bump version.toml to v0.3.0
- `fd0cb32` (2026-12-10) Add AGENTS.md and port jaxe VRAM/residency/RAM/DoF/awake optimizations (GPL-3.0)
- `8280d31` (2026-12-10) Update main README on rt-off with all three branches and release naming

## [v0.2.0] – 2026-12-09 (`rt-off`)

- `a10b0b3` (2026-12-09) Remove release workflow (manual release builds)
- `8dd5742` (2026-12-09) Add version.toml manifest and underscore artifact versioning in release workflow
- `47c4fb0` (2026-12-09) Add CHANGES.md documenting rt-off differences from upstream
- `0e7df6b` (2026-12-09) Refresh fork commit hashes in CHANGELOG.md
- `dc7a5b1` (2026-12-09) Add Tested on hardware section to README.md
- `3ced1dd` (2026-12-09) Add GitHub Actions autobuild and release workflow (exe zip on push)
- `918f64e` (2026-12-09) Switch CHANGELOG.md to per-commit log from 2026.12.06-amd-4.3-test1 onwards
- `4fd7344` (2026-12-09) Update README.md and CHANGELOG.md for larp-amd-rdna1 (amd-4.6.1 base)
- `685822b` (2026-12-07) Fix no-RT indoor ambient darkening when looking away from light sources
- `c74c720` (2026-12-07) Fix mesh-fallback shader cache key prefix length for upstream KEYED
- `63d2c3f` (2026-12-07) Reset CHANGELOG.md for larp-amd-rdna1 from last larp-amd commit
- `92655fa` (2026-12-07) Add AMD RDNA1 compatibility (mesh-as-compute, barycentrics, no-RT lighting, FSR AA)

## [amd-4.6.1] – 2026-12-08 (upstream)

- `42f2cf5` (2026-12-08) mnk: a bindings.ini key at one of the table's letter places is matched by its place only (issue 741: on AZERTY the key printed Q moved left and took cover)
- `b53f699` (2026-12-08) fix(gpu): reserve the local placement budget atomically (pull request 727)
- `c7d9aa1` (2026-12-08) fix(gpu): retire a descriptor reference before reusing its slot (pull request 726)
- `126c170` (2026-12-08) fix(saves): retain legacy files when a blob cannot be read (pull request 725)
- `be97eb5` (2026-12-08) sparse: the graphics queue goes behind the copies sent so far before it maps or unmaps tiles of the pieces' buffers (issue 698)
- `5c1c78a` (2026-12-08) dlssfg: the 'pictures shown' line no longer wraps its late and let-go counts when the five-second line took the counters back to 0 (issue 628: 18446744073709551608)
- `bc065f6` (2026-12-08) overlay: Anti-Lag 2 reads 'paused (frame gen)' when frame generation ran from the first frame (seen with XeSS 2x), 'waiting' only without it
- `4dad2cf` (2026-12-08) xefg: hold the tagged depth and motion vectors until the list ran, exact COPY_SOURCE for the HUD-less picture, presents() without the lock, fewer 'generating failed' lines (pull request 639)
- `7a24699` (2026-12-08) hooks: Series S with an ultrawide output grows its UI memory pool too (issues 565, 642)
- `a4d98c2` (2026-12-07) Fix flicker in AMD FSR frame generation and the F9 overlay (pull request 622)
- `434ceb0` (2026-12-08) host: under Wine an AMD card's LARP_NO_LIVE_QUADS lists are off unless set (issue 632: coloured spots on lights under Proton/RADV; upstream larpcity/larp issue 1087)
- `cf78829` (2026-12-07) overlay: Anti-Lag 2 shows 'not available (driver)' or 'waiting' instead of 'paused (frame gen)' when frame generation did not pause it (issue 615)
- `fdfe2bd` (2026-12-07) pipelines: SEH guard around host Create*PipelineState (LARP_COMPILER_GUARD, on by default on AMD) (pull request 584)
- `3db0348` (2026-12-07) fix(gpu): resolve multi-subresource layout and emit Wait::CopyAfter in copy_into_block (pull request 393, second commit; port of larpcity/larp pull request 2259)
- `122dec1` (2026-12-07) README: larp-amd itself — quick start with the launcher, troubleshooting, a warning about scripts in comments, credits

## [amd-4.6] – 2026-12-07 (upstream)

- `d9a350d` (2026-12-07) Button prompts: auto sees mouse and keyboard switched on in the settings file
- `f3db608` (2026-12-07) Native Hor+ ultrawide output (2560x1080, 3440x1440, 3840x1600, 5120x1440) and the decal fix for widths not a multiple of 128 (pull request 172)
- `877c2b3` (2026-12-07) hdr: read the luminance of every display, preferring an HDR one (pull request 235)
- `f5642cc` (2026-12-07) byteviews: saturate the 4 GiB view guard, sanitize the null SRV description, check the byte-offset multiplications (pull request 189)
- `ac1bae2` (2026-12-07) Revert larpcity/larp pull request 2095 for now (bitwise abs/neg and three other ISA fixes)
- `a36fdaf` (2026-12-07) AMD: two more pixel programs in the default safer-form list, each learned after a device removal on two players' PCs (35dff73759428365 on RX 9000, issues 476 and 479; b37565055f2f7d3b on RX 7000, issues 493 and 526)
- `bbf3ef4` (2026-12-07) Tests: the AMD dump writes every program (LARP_DUMP_PROGRAMS=all) and translates for 32-lane waves too (LARP_DUMP_WAVE=32)
- `9c7e942` (2026-12-07) fix(shader): on AMD a descriptor joined after a per-lane skip is non-uniform, not widened (pull request 419)
- `76c6e51` (2026-12-07) Reapply "fix(shader): a descriptor joined after a per-lane skip takes the skip wave-wide, as on the console"
- `7569376` (2026-12-07) Revert "Tests: the reverted per-lane-skip lowering's tests taken out with it"
- `5f4426e` (2026-12-07) fix(shader/wave32): lane_uniform sees implicit VGPR reads, DPP row_mask by console lane (larpcity/larp pull request 2096)
- `3891806` (2026-12-07) fix(shader/isa): bitwise abs/neg on v_mov_b32 and v_cndmask_b32, v_cvt_rpi_i32_f32 without double rounding, v_interp_*_f16 omod/clamp/op_sel, image_get_lod coordinates (larpcity/larp pull request 2095)
- `3db0ed6` (2026-12-07) audio: keep the XMA carry host-side, only a marker in the overlap buffer (larpcity/larp pull request 722)
- `a5774df` (2026-12-07) fix(gpu): saturate sparse buffer range arithmetic (larpcity/larp pull request 2197)
- `87db4ef` (2026-12-07) host: no on_wine field in the AMD start line (it came with the Wine part of pull request 489, which 4.6 leaves out)
- `73eaf30` (2026-12-07) docs: document the RX 6000 and DSP switches, drop duplicate environment rows (pull request 494)
- `0873478` (2026-12-07) diag(gpu): device-removed reports bound the window by Enhanced Barriers too, and learn each pixel program once (from pull request 489)
- `f695e1e` (2026-12-07) fix(gpu): drop per-heap caches when a descriptor heap is destroyed (larpcity/larp pull request 1836)
- `8f489fe` (2026-12-07) perf(gpu/object): private data and title names go with their object, lock-free empty checks (larpcity/larp pull request 1765)
- `a7f3b4b` (2026-12-07) fix(hle/xasync): no use-after-free between pending_with, GetResult and a terminated queue (larpcity/larp pull request 1742)
- `40a2ad9` (2026-12-07) fix(dstorage): an opt-in limit for concurrent archive reads, LARP_DSTORAGE_FILE_READS (pull request 323)
- `4f3d904` (2026-12-07) formats: reject overlapping depth slices before volume copies (pull request 422)
- `a2f94e2` (2026-12-07) overlay: name the build in the F9 panel
- `62730b4` (2026-12-07) cli: name the build in --version and in zip-logs
- `21bba6d` (2026-12-07) docs: FSR FG proxy / swap-chain / XESS environment variables
- `730235c` (2026-12-07) Streamed memory: small categories keep their budget, and a paused title may pass a lowered one
- `b4cab91` (2026-12-07) Frame generation: only the pacer presents, 3 swap-chain buffers, timings in release logs
- `5c926aa` (2026-12-07) Descriptors: the line of slots made null after a release counts those not counted made
- `4385d73` (2026-12-07) shader: fix operandless VOP1 lengths and VOP3 CMPX destinations
- `673008f` (2026-12-07) input: retain native PlayStation rumble slots across disconnects
- `7fe65fc` (2026-12-07) feat(prompts): wire bound keys, keyboard layout letters, and auto KeyCaps for MNK
- `88c323f` (2026-12-07) Descriptors: host slots that showed textures the title released are made null
- `ec87aa3` (2026-12-07) Card waits: the relay's fetch and a level read back go through wait_card; release builds wait in 1 s slices
- `e27b679` (2026-12-07) NVIDIA: the three raster classification programs in lane pairs (sunlight, #177)
- `8116a80` (2026-12-07) fix(gpu): bracket copy_into_block with COPY_SOURCE barrier (fixes black in-game phone photos)
- `3cb5ade` (2026-12-07) host: report the CheckFeatureSupport result instead of treating failure as unsupported
- `53134c9` (2026-12-07) fix(xefg): tag the scaled back buffer as HUD-less when the scene plane differs from the swap chain
- `663cd53` (2026-12-07) Revert 16cacd1 (textureLoad.i32 for integer image loads) for RX 9000
- `76d0bb8` (2026-12-07) Pipelines: at most 8 workers by default on AMD (amdxc64 crashes under parallel load)
- `b5dd532` (2026-12-07) heap_first_lane on every AMD host, not only RX 6000; 9680c0b reverted for RX 9000
- `0e8b29c` (2026-12-07) Tests: the reverted per-lane-skip lowering's tests taken out with it
- `b07d6f9` (2026-12-07) Revert "fix(shader): a descriptor joined after a per-lane skip takes the skip wave-wide, as on the console"
- `60d4cf6` (2026-12-06) Tests: dump translations for an AMD host (offline, to find a program that crashes amdxc64)
- `2d92bfd` (2026-12-06) RX 6000: the card's compare list in a submission call of its own; sampler records kept out of view heaps
- `c2ccc10` (2026-12-06) perf(gpu): auto-lower stream budget on cards under 10 GiB when none is asked (#1122)
- `0e01401` (2026-12-06) perf(ram): gate new card copies on a host RAM floor (Kelvaroq 0091/0099) (#1162)

## [2026.12.06-amd-4.5.1] – 2026-12-06 (upstream)

- `f074d77` (2026-12-06) Tests: the recording helper from 1f9a1a6's test module; native in the panel's mode test
- `70dbed6` (2026-12-06) Shaders: the title's slot limit for the shadow-ray trace and the water tile generator
- `83b28ca` (2026-12-06) fix(shader): use UINT tile views in both active raster classifiers
- `63ccea5` (2026-12-06) fix(shader): constrain classifier UINT lowering to its fixed table entry
- `1309e03` (2026-12-06) test(shader): cover scalar UINT table UAV lowering
- `526e909` (2026-12-06) fix(shader): preserve R32_UINT shadow classifier accesses
- `254533d` (2026-12-06) shader: heap-picked buffer atomics are typed through 32-bit integer views
- `4f38159` (2026-12-06) fix(shader): a descriptor joined after a per-lane skip takes the skip wave-wide, as on the console
- `1372c3e` (2026-12-06) fix(shaders): read cascade scalar UINT SRV as integer
- `4938612` (2026-12-06) fix(display): compare the swap chain with the monitor in physical pixels (#1218)
- `0184c6d` (2026-12-06) fix(shader): emit textureLoad.i32 for integer image_load views (#471, #138)
- `2c939d1` (2026-12-06) Shaders: CS_ShadowRenderTiledMiscCB as lane pairs on 32-lane hosts
- `b303146` (2026-12-06) Shaders: the water tile generator takes each tile's list slot on its own
- `67fafdb` (2026-12-06) fix(rt): trace a light record's heap slot only when it shows a structure (RDNA 2 world-entry crash)
- `f381bee` (2026-12-06) Upscaler mode "native": full resolution, the upscaler only smooths edges
- `7fdb03c` (2026-12-06) FSR frame generation under AMD's swap chain: 3.1 unless asked
- `a3c5441` (2026-12-06) 4.5.1: bindings.ini with a byte-order mark is read; card windows not let go after 2 s
- `649ba16` (2026-12-06) Borderless: 1 px taller than the monitor, not shorter, where the swap chain is larger

## [2026.12.06-amd-4.5] – 2026-12-06 (upstream)

- `d4dbf22` (2026-12-06) XeSS frame generation: XeLL latency reduction on, shown in F9 and F10, a line every 5 s
- `e1a7de8` (2026-12-06) Intel XeSS frame generation (LARP_XESS_FG=2..4), ported from MrEikka/jaxe
- `5a98338` (2026-12-06) overlay: Anti-Lag 2 row uses the menu's on/off words, lower case like the other rows
- `ee36990` (2026-12-06) Anti-Lag 2 in the F10 menu (from upstream 4832d07) and a row in the F9 panel
- `3682a94` (2026-12-06) Shader cache: key on the translator's epoch and revisions where the check tool verified them
- `3be4257` (2026-12-06) Shader cache: key on the translator's code without comments, doc comments and tests
- `60657da` (2026-12-06) Pipelines: LARP_PIPELINE_HOLD=drawn holds the title only for what earlier runs drew and dispatched
- `7c64f48` (2026-12-06) AMD's swap chain: count every picture it shows, real and generated, in a line every 5 s
- `2d8dbef` (2026-12-06) AMD's frame generation swap chain under Windows: hand it ours, keep no reference
- `72e34e0` (2026-12-06) FSR frame generation through AMD's swap chain (LARP_FSR_FG_PROXY=1), from larp-linux
- `4157f79` (2026-12-06) World-entry protection learns: a device removal notes the stopped command's pixel program
- `719755d` (2026-12-06) Anti-Lag 2: frame generation is larp's own here (no Streamline path)
- `493d193` (2026-12-06) Frame: AMD Radeon Anti-Lag 2 behind LARP_ANTILAG2 (off by default)
- `798bcfd` (2026-12-06) fix(settings): bypass game TAA when an external upscaler is active
- `ecf622e` (2026-12-06) fix(audio): reject overflowing APU heap ranges (#1127)
- `0d39074` (2026-12-06) perf(gpu): borrow full mip layout during whole detiling (#1096)
- `02d9553` (2026-12-06) fix(cli): trim LARP_VIEW_LIMIT before parsing (#1106)
- `dfe674d` (2026-12-06) fix(gpu): accept unpadded final pipeline subobjects (#911)
- `8b9f53b` (2026-12-06) dstorage: spare slots after the queue's methods (#940)
- `514f7b0` (2026-12-06) fix(gpu): rebuild a placed view's slot at the title's create (#939)
- `ce6c783` (2026-12-06) fix(cli): prevent overflow in SMBIOS speed check (#914)
- `19075db` (2026-12-06) perf(gpu): compact table byte-slot indices (#809)
- `1cf200f` (2026-12-06) perf(gpu): compact title memory copy indices (#805)
- `c461b17` (2026-12-06) perf(host): borrow release ranges until merge (#778)
- `ed906d5` (2026-12-06) perf(rt): build live holds without intermediate clones (#768)
- `48e42f1` (2026-12-06) descriptor: test that no null shader view has integer channels, and that the host takes every null
- `177e776` (2026-12-06) fix(descriptor): a null unordered view has float channels where its view has
- `42f4bfc` (2026-12-06) Kept mip levels: LARP_KEPT_MIPS_MB caps the store (#889)
- `8265eab` (2026-12-06) Staged views: a burst of ended views is released by the reaper; card-backed windows go sooner when the card is at its target
- `4d6fa4a` (2026-12-06) Pipelines: a wait of 250 ms or more for a pipeline in play is said, with the pipeline and who made it (#855)
- `95a6aa3` (2026-12-06) regions: the taken-buffer test asserts nothing of the flag other tests of the binary share
- `6209a52` (2026-12-06) perf(dstorage): reuse store read/write scratch buffers and fix error/recovery bugs
- `83f4709` (2026-12-06) test(gpu): add concurrent RangeSet publish/overflow stress test
- `2c55acf` (2026-12-06) perf(gpu): lock-free RangeSet for WC/coherent/committed heap queries and ANY_TAKEN cleanup
- `afeca60` (2026-12-06) shadow: typed views in the fed heap's first lines get a buffer on their grid
- `7e98db8` (2026-12-06) fix(gpu): collect DRED on non-submit failures
- `820cafe` (2026-12-06) shadow: check every ask through a reused window for a taken buffer
- `4cd0e5a` (2026-12-06) shadow: say an error only for asks that read a taken buffer through a window
- `4215f13` (2026-12-06) Shadow: accelerate changed_runs diffing with runtime-detected AVX2
- `af797c6` (2026-12-06) submission: send each buffer object up once a submission, not once per list that used it
- `1b44bb3` (2026-12-06) 4.4-rc: LARP_NO_LIVE_QUADS takes the three crash shaders by default on AMD
- `13750be` (2026-12-06) 4.4-rc: world-entry choices as switches, CRLF-proof cache key, range allocator race
- `49a0e60` (2026-12-06) Memory line: placed views' shapes, views table entries and room, views without a resource, once a minute
- `9e3068f` (2026-12-06) AMD: the card's generation by its PCI device id, not by its driver (#80)
- `a8ec6b5` (2026-12-06) AMD RX 9000: mesh program 06a8af4c912176a2 left out by default (LARP_AMD_LEAVE_OUT)
- `c7afc91` (2026-12-06) fix(gpu): prefer high-performance D3D12 adapter supporting enhanced barriers on hybrid-GPU laptops (#852)
- `20b85c2` (2026-12-06) fix(display): cover Windows taskbar in composed borderless via HWND_TOPMOST on focus
- `2d9cfee` (2026-12-06) fix(display): scope -1px borderless height to oversized swap chains or opt-in
- `3c2666a` (2026-12-06) fix(display): prevent borderless fullscreen No Signal on 240Hz+ DSC monitors
- `65e8d94` (2026-12-06) fix(cli): guard SMBIOS buffer bounds and ignore unknown-size Type 17 slots in advisor
- `5b8968f` (2026-12-06) fix(settings): a byte order mark no longer hides settings.ini's first key
- `64a82a5` (2026-12-06) zip-logs: a UTF-16 log cut off after an odd byte ends in U+FFFD
- `cef7a1a` (2026-12-06) fix(zip-logs): a log that isn't UTF-8 goes into the zip, decoded
- `b2d5415` (2026-12-06) Frame pacing: LARP_EVEN_PACING=1, a frame begins at least one interval after the last, never sooner to catch up
- `eb62fea` (2026-12-06) audio: synchronize shared XMA context access after lock split
- `e634977` (2026-12-06) audio: decouple mixer commands from XMA decoding
- `6f13a25` (2026-12-06) audio: keep the APU heap in the working set (LARP_AUDIO_LOCK)
- `44f4e50` (2026-12-06) GPU/Hitch: targeted RT UAV barriers, async 5s sweep without GPU settle, stack SetDescriptorHeaps
- `5c17838` (2026-12-06) Document LARP_OWNERLESS_VIEWS with the other view switches.
- `8ea8f52` (2026-12-06) Cap ownerless placed views so the view table cannot grow for the whole run.
- `a84c1f9` (2026-12-06) fix(gpu): keep Texture1DArray SRV ResourceMinLODClamp in normalize_placed_desc
- `21618ab` (2026-12-06) fix(gpu): eliminate placed-view padding, draw::Built, and PLACED_RAW heap leaks
- `b8c1c7f` (2026-12-06) Revert "Descriptor tables: a list lets go its copy of a persistent table no bind built for 16 resets (LARP_FREE_IDLE_TABLES)"
- `a8eee42` (2026-12-06) Revert "Placed views: padding words set to 0, so stale stack values make no new shape (LARP_ZERO_VIEW_PADDING)"
- `29f5236` (2026-12-06) xmem: reserve virtual-only low-4GiB cushion before D3D12CreateDevice (RX 9070 XT / AMD startup OOM fix)
- `266058e` (2026-12-06) fix(gpu): reject truncated pipeline stream subobjects
- `38677c2` (2026-12-06) fix(loader): flush instruction cache for replay and TLS thunks
- `356b3ef` (2026-12-06) fix(loader): flush instruction cache for generated thunks
- `c5922f2` (2026-12-06) Exercise descriptor reader backoff and publication validation
- `951c4af` (2026-12-06) Bound descriptor reader spinning when a writer is preempted
- `5facfc5` (2026-12-06) descriptor: test that a view with no description gets a raw null
- `0b6f1fa` (2026-12-06) fix(descriptor): a null unordered buffer view is raw where its view is
- `2b609ba` (2026-12-06) Shaders: d16 data of integer views keeps its bits; normalized buffer codes give the nearest float
- `5d8a17b` (2026-12-06) Shader translation: on AMD, killed pixels leave at the kill, not with their quad (LARP_NO_LIVE_QUADS; #353, #430)
- `b120b93` (2026-12-06) Pipelines: dropped-once taken back again on 4.4-test (the merge of strides-keep brought it back)
- `1c26b07` (2026-12-06) Placed views: padding words set to 0, so stale stack values make no new shape (LARP_ZERO_VIEW_PADDING)
- `bcacee9` (2026-12-06) Performance panel: PC, card and session rows, ray tracing, upscaler, frame generation (from MrEikka/jaxe)
- `3e7f40e` (2026-12-06) Docs: LARP_MEMORY_ORPHANS
- `ed29c9f` (2026-12-06) Memory: a line a minute of what the layer keeps; LARP_MEMORY_ORPHANS=1 lets go numbered copies only their table holds (#468)
- `4893c4c` (2026-12-06) Docs: LARP_STACKS_AT_KILL and LARP_TITLE_WATCHDOG
- `0ec357c` (2026-12-06) Title watchdog: LARP_TITLE_WATCHDOG=0 tells it to quit, so a 30 s stall is not ended as a crash at +0x23cf683
- `3e8cd94` (2026-12-06) Crash: LARP_STACKS_AT_KILL=1 prints every thread's stack when the title writes to address 0
- `eee360f` (2026-12-06) Stacks: unwind a copy of each thread's stack; the live walk stops at a frame register off the stack
- `f30e243` (2026-12-06) Descriptor tables: a list lets go its copy of a persistent table no bind built for 16 resets (LARP_FREE_IDLE_TABLES)
- `b5eeab8` (2026-12-06) CHANGELOG: 2026.12.06-amd-4.3-test1, RX 6000 test build
- `2bdc5ad` (2026-12-06) Pipelines: a budgeted wait drops a draw again after its first drop (dropped-once of upstream c048b3a taken back)
- `ec6a5eb` (2026-12-06) Preserve disjoint GPU write ranges during readback
- `7c68229` (2026-12-06) Fix #335: never budget-drop one-time LUT/decoration pipelines (lasting list + dropped-once full wait)
- `6cb6ff6` (2026-12-06) Keep every rebound stride buffer alive until the recorded list completes
- `e562f16` (2026-12-06) perf(gpu): speed up copy_runs, pieces::take, write-watch journal, and preparing hot paths
- `3408d50` (2026-12-06) Pipelines: the drawn list keeps at most 6,000, and drops what 10 sessions did not draw
- `4ea01a7` (2026-12-06) Pipelines: the ones draws asked for in earlier runs kept once made (LARP_KEEP_DRAWN)
- `434b085` (2026-12-06) Audio: the mix's early return unlocks the stream manager (upstream #211)
- `7d850ae` (2026-12-06) bcpack: read BC7 dictionary indices as the console's decoder does
- `96dac89` (2026-12-06) Fix the audio stall that breaks the title at +0x4dcbc9d (frame 82)
- `3636872` (2026-12-06) indirect: unfilled draw and mesh records run empty; cap direct mesh dispatches
- `f84ace2` (2026-12-06) fix(gpu): sync fence/present release_held, invalidate heap cache on set_heaps, add 64 MiB reaper budget, count emitted copies
- `f7952ae` (2026-12-06) fix(gpu): hand off RECHECK on queue release, drop Held::Run coalescing, isolate bounded retire_release, and P2 polish
- `17af3c9` (2026-12-06) docs: document GPU CPU-optimization environment variables
- `bda2ac0` (2026-12-06) perf(gpu): non-blocking release_held, Held::Run coalescing, and background COM reaper (LARP_OPT_RELEASE_HELD)
- `05fa53d` (2026-12-06) perf(gpu): skip double HostList::clear on reset, batch recycle locks, guard own_back (LARP_OPT_LIST_REUSE)
- `61c7009` (2026-12-06) perf(gpu): shard HostHeap::made, skip redundant null_for & WC strides flush (LARP_OPT_VIEW_MIRROR)
- `672756a` (2026-12-06) perf(gpu): unify disjoint copy_send, coalesce contiguous copies, and use enhanced barriers across runs (LARP_OPT_COPY_BATCH)
- `67ed614` (2026-12-05) perf(gpu): fast-path heap_buffers and view_shifts cache check (LARP_FAST_HEAP_TABLES)

## [2026.12.06-amd-4.3-test1 and earlier] – 2026-12-06 (squashed base)

- Squashed base (`39da78c` and 53 prior commits from `larp` / `gamingwithhomie/larp` / `iceboerg00/larp-amd` `amd-fix` through `2026.12.06-amd-4.3-test1`): initial `larp` import, 1,000,000-slot AMD view heap cap, 64-lane/32-lane AMD compute wave fallback and BVH atomic UAV fences, Darner mouse & keyboard + DualSense/PlayStation prompts, borderless fullscreen, FSR 3.1/4.0 upscaling & frame generation, first-person view (`F7`), audio DSP gain/reverb, and RX 6000 (`heap_first_lane` / `LARP_HEAP_NONUNIFORM`) fixes.
