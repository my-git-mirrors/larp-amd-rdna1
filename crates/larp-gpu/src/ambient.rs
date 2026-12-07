//! Screen-space indirect-lighting, reflection-miss, and indoor-haze stand-in
//! for hosts without DXR Tier 1.1 (RDNA1, ported from `VIctory-xmem` and
//! adapted for `larp-amd`'s Enhanced Barriers, explicit Rust root signatures,
//! and LDS-accelerated Wave64 gather).
//!
//! When DXR Tier 1.1 is absent, ray-tracing passes miss an empty BVH and:
//! 1. `CS_ScreenProbes_TemporalResolve` leaves indoors black and exposes stale
//!    alias-pool probe blocks.
//! 2. `CS_RayMiss_*` fills missed specular reflection rays with unoccluded
//!    bright outdoor sky radiance, which creates speckled white noise when
//!    `CS_ResolveScreenSpace_*` composites indoor SSR hits on top.
//! 3. `CS_AccumulateLocalLightInscatteringVolume` and `CS_SpatialFilterAlpha`
//!    fill indoor air and dust/smoke with unoccluded outdoor sky haze.
//! 4. `CS_UpdateHistory`, `CS_DeferredFallbacksAlpha_SkyProbe`, and
//!    `CS_TemporalResolve*` carry over specular sky spikes and corrupted probes.
//!
//! All passes auto-enable when `!host_raytracing_supported()` and run in
//! ~0.3 ms total using a `32×18` radiance grid + `80×45` LDS-tiled Wave64 SH
//! gather (`[numthreads(8, 8, 1)]`). Override via:
//! - `LARP_AMBIENT=0|off|<scale>|constant:<level>` (default `0.8`)
//! - `LARP_AMBIENT_SHADE=<strength>,<radius>` (default `1.0,0.6`)
//! - `LARP_AMBIENT_AIR=0|<multiple>` (default `0.9`)
//! - `LARP_AMBIENT_ALPHA=0|<multiple>` (default `1.0`)
//! - `LARP_AMBIENT_REFLECT=0|<multiple>` (default `1.0`)
//! - `LARP_AMBIENT_SPECULAR=0|<scale>[,<blend>]` (default `0.8,0.0`)
//! - `LARP_AMBIENT_MOST=<multiple>` (default `2.2`)
//! - `LARP_AMBIENT_SETTLE=0|<ms>[,<jump>[,<fresh>]]` (default `350,12`)

use std::sync::{Mutex, OnceLock};
use std::time::Instant;

use windows::Win32::Graphics::Direct3D12::*;
use windows::core::s;

use crate::host::{HostList, host};
use crate::hostmem::Pool;

/// Title compute passes the no-RT lighting/reflection stand-in hooks.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub(crate) enum Role {
    /// Resolves diffuse screen-probe indirect light (`CS_ScreenProbes_TemporalResolve`).
    Resolve,
    /// Caches visible surface radiance from the previous frame (`CS_CacheScreenSpaceRadiance`).
    Radiance,
    /// Accumulates local light into volumetric inscattering (`CS_AccumulateLocalLightInscatteringVolume`).
    Air,
    /// Filters 3D translucent/particle/dust lighting volume (`CS_SpatialFilterAlpha`).
    Alpha,
    /// Fills missed RT reflection rays (`CS_RayMiss_<8hex>_`).
    Miss,
    /// Composites SSR hits over reflection misses (`CS_ResolveScreenSpace_<8hex>_`).
    ScreenHits,
    /// Clamps opaque temporal reflection history (`CS_UpdateHistory`).
    Reflected,
    /// Clamps transparent/glass sky-probe reflections (`CS_DeferredFallbacksAlpha_SkyProbe`).
    ReflectedAlpha,
    /// Clamps named reflection temporal resolves (`CS_TemporalResolve2_Opaque`, `CS_TemporalResolve1_Alpha`).
    ReflectedIn,
}

fn reflect_in() -> &'static [String] {
    static SET: OnceLock<Vec<String>> = OnceLock::new();
    SET.get_or_init(|| {
        let text = std::env::var("LARP_AMBIENT_REFLECT_IN")
            .unwrap_or_else(|_| "CS_TemporalResolve2_Opaque,CS_TemporalResolve1_Alpha".into());
        text.split(',')
            .map(str::trim)
            .filter(|t| !t.is_empty())
            .map(str::to_owned)
            .collect()
    })
}

/// Identifies a shader's role from its container bytes.
pub(crate) fn role(container: &[u8]) -> Option<Role> {
    let has = |name: &[u8]| container.windows(name.len()).any(|w| w == name);
    let variant = |name: &[u8]| {
        container.windows(name.len() + 9).any(|w| {
            w.starts_with(name)
                && w[name.len()..name.len() + 8]
                    .iter()
                    .all(u8::is_ascii_hexdigit)
                && w[name.len() + 8] == b'_'
        })
    };
    if variant(b"CS_RayMiss_") {
        Some(Role::Miss)
    } else if variant(b"CS_ResolveScreenSpace_") {
        Some(Role::ScreenHits)
    } else if has(b"CS_ScreenProbes_TemporalResolve") {
        Some(Role::Resolve)
    } else if has(b"CS_CacheScreenSpaceRadiance") {
        Some(Role::Radiance)
    } else if has(b"CS_AccumulateLocalLightInscatteringVolume") {
        Some(Role::Air)
    } else if has(b"CS_SpatialFilterAlpha") {
        Some(Role::Alpha)
    } else if has(b"CS_DeferredFallbacksAlpha_SkyProbe") {
        Some(Role::ReflectedAlpha)
    } else if has(b"CS_UpdateHistory") {
        Some(Role::Reflected)
    } else if reflect_in().iter().any(|name| has(name.as_bytes())) {
        Some(Role::ReflectedIn)
    } else {
        None
    }
}

/// Root parameter and table offset (in dwords) of the hooked textures.
pub(crate) const LIGHT: (u8, u32) = (1, 176);
pub(crate) const DEPTH: (u8, u32) = (0, 464);
pub(crate) const RADIANCE: (u8, u32) = (1, 16);
pub(crate) const AIR: (u8, u32) = (1, 32);
pub(crate) const ALPHA: (u8, u32) = (1, 24);
pub(crate) const MISS_LIGHT: (u8, u32) = (1, 104);
pub(crate) const HIT_LIGHT: (u8, u32) = (1, 128);
pub(crate) const HIT_DEPTH: (u8, u32) = (0, 448);
pub(crate) const REFLECTIONS: (u8, u32) = (1, 40);
pub(crate) const REFLECTIONS_ALPHA: (u8, u32) = (1, 48);
pub(crate) const REFLECTIONS_IN: [(u8, u32); 4] = [(1, 128), (1, 136), (1, 40), (1, 48)];

#[derive(Clone, Copy, PartialEq, Debug)]
enum Set {
    Off,
    Estimate(f32),
    Constant(f32),
}

fn parse(set: &str) -> Set {
    let set = set.trim();
    if set.eq_ignore_ascii_case("off") || set == "0" {
        return Set::Off;
    }
    let number = |t: &str| t.trim().parse::<f32>().ok().filter(|v| v.is_finite() && *v > 0.0);
    match set.strip_prefix("constant:") {
        Some(level) => number(level).map_or(Set::Off, Set::Constant),
        None => number(set).map_or(Set::Off, Set::Estimate),
    }
}

fn set() -> Set {
    static SET: OnceLock<Set> = OnceLock::new();
    *SET.get_or_init(|| match std::env::var("LARP_AMBIENT") {
        Ok(v) if !v.trim().is_empty() => parse(&v),
        _ if !larp_shader::emit::host_raytracing_supported() => Set::Estimate(0.8),
        _ => Set::Off,
    })
}

/// Whether the indirect-lighting stand-in is active.
pub(crate) fn on() -> bool {
    !larp_shader::emit::host_raytracing_supported() && set() != Set::Off
}

fn positive_env(name: &str, default: f32) -> f32 {
    match std::env::var(name) {
        Ok(v) if !v.trim().is_empty() => v
            .trim()
            .parse::<f32>()
            .ok()
            .filter(|n| n.is_finite() && *n > 0.0)
            .unwrap_or(0.0),
        _ if !larp_shader::emit::host_raytracing_supported() => default,
        _ => 0.0,
    }
}

/// Maximum volumetric air scattering relative to surrounding light (`LARP_AMBIENT_AIR`).
fn air() -> f32 {
    static SET: OnceLock<f32> = OnceLock::new();
    *SET.get_or_init(|| positive_env("LARP_AMBIENT_AIR", 0.9))
}

/// Maximum translucent/dust/particle volume radiance (`LARP_AMBIENT_ALPHA`).
fn alpha() -> f32 {
    static SET: OnceLock<f32> = OnceLock::new();
    *SET.get_or_init(|| positive_env("LARP_AMBIENT_ALPHA", 1.0))
}

/// Soft-compression ceiling for reflection history / resolves (`LARP_AMBIENT_REFLECT`).
fn reflect_cap() -> f32 {
    static SET: OnceLock<f32> = OnceLock::new();
    *SET.get_or_init(|| positive_env("LARP_AMBIENT_REFLECT", 1.0))
}

/// Maximum leftover title probe luminance relative to estimate (`LARP_AMBIENT_MOST`).
fn most() -> f32 {
    static SET: OnceLock<f32> = OnceLock::new();
    *SET.get_or_init(|| {
        std::env::var("LARP_AMBIENT_MOST")
            .ok()
            .and_then(|v| v.trim().parse::<f32>().ok())
            .filter(|v| v.is_finite() && *v >= 1.0)
            .unwrap_or(2.2)
    })
}

/// Specular reflection-miss replacement `(scale, blend)` (`LARP_AMBIENT_SPECULAR`).
pub(crate) fn specular() -> Option<(f32, f32)> {
    static SET: OnceLock<Option<(f32, f32)>> = OnceLock::new();
    if larp_shader::emit::host_raytracing_supported() {
        return None;
    }
    *SET.get_or_init(|| {
        let val = std::env::var("LARP_AMBIENT_SPECULAR").unwrap_or_else(|_| "0.8,0.0".into());
        let mut parts = val
            .split(',')
            .map(|v| v.trim().parse::<f32>().ok().filter(|v| v.is_finite()));
        Some((
            parts.next().flatten().filter(|v| *v > 0.0)?,
            parts.next().flatten().unwrap_or(0.0).clamp(0.0, 1.0),
        ))
    })
}

fn filter_level() -> f32 {
    static SET: OnceLock<f32> = OnceLock::new();
    *SET.get_or_init(|| {
        if std::env::var_os("LARP_AMBIENT_BLUE_FILTER").is_some_and(|v| v == "0") {
            1.0
        } else {
            2.0
        }
    })
}

/// Crease-AO strength and world-space radius in metres (`LARP_AMBIENT_SHADE`).
fn shade() -> [f32; 2] {
    static SET: OnceLock<[f32; 2]> = OnceLock::new();
    *SET.get_or_init(|| {
        let mut shade = [1.0f32, 0.6f32];
        if let Ok(val) = std::env::var("LARP_AMBIENT_SHADE") {
            for (to, v) in shade.iter_mut().zip(val.split(',')) {
                if let Ok(v) = v.trim().parse::<f32>()
                    && v.is_finite()
                {
                    *to = v;
                }
            }
        }
        shade
    })
}

#[derive(Clone, Copy)]
struct Settle {
    ms: f32,
    jump: f32,
    fresh: f32,
}

fn settle() -> Option<Settle> {
    static SET: OnceLock<Option<Settle>> = OnceLock::new();
    *SET.get_or_init(|| {
        let val = std::env::var("LARP_AMBIENT_SETTLE").unwrap_or_else(|_| "350,12".into());
        let mut parts = val.split(',').map(|p| p.trim().parse::<f32>().ok());
        let ms = parts.next().flatten().filter(|v| v.is_finite() && *v > 0.0)?;
        let jump = parts
            .next()
            .flatten()
            .filter(|v| v.is_finite() && *v >= 0.0)
            .unwrap_or(12.0);
        let fresh = parts
            .next()
            .flatten()
            .filter(|v| v.is_finite() && *v >= 0.0)
            .unwrap_or(0.0);
        Some(Settle { ms, jump, fresh })
    })
}

fn frame_ms(role: Role) -> f32 {
    static LAST: Mutex<Option<Instant>> = Mutex::new(None);
    if role != Role::Radiance {
        return 0.0;
    }
    let now = Instant::now();
    let mut last = LAST.lock().unwrap_or_else(|e| e.into_inner());
    let ms = last.map_or(33.3, |t| now.saturating_duration_since(t).as_secs_f32() * 1000.0);
    *last = Some(now);
    ms.clamp(1.0, 250.0)
}

fn follow_rate(dt_ms: f32) -> f32 {
    match settle() {
        Some(s) => 1.0 - (-dt_ms / s.ms).exp(),
        None => 0.04,
    }
}

// Explicit Rust root signature (no HLSL [RootSignature(...)] so both
// Microsoft d3dcompiler_47 and Wine's vkd3d-shader work identically).
const SOURCE: &str = r#"
#define CX 32
#define CY 18
#define CELLS (CX * CY)
#define PX 80
#define PY 45
cbuffer Set : register(b0) {
    float level; float constant; float strength; float radius;
    float near; float tan_y; uint width; uint height;
    float follow; float most; float air; float filter;
    float jump; float fresh; float dt; float least;
};
Texture2D<float> depth : register(t0);
RWStructuredBuffer<float4> cells : register(u1);
RWStructuredBuffer<float4> points : register(u2);
static const float3 LUMA = float3(0.2126, 0.7152, 0.0722);

float3 seen(int2 p, float2 size) {
    float d = depth.Load(int3(clamp(p, int2(0, 0), int2(size) - 1), 0));
    float z = min(near / max(d, 1e-7), 1000.0);
    float2 ndc = (float2(p) + 0.5) / size * 2.0 - 1.0;
    return float3(ndc.x * tan_y * size.x / size.y * z, -ndc.y * tan_y * z, z);
}

bool is_garbage_probe(float3 c) {
    if (filter <= 0.5) return false;
    if (c.g < 0.5 * min(c.r, c.b) && max(c.r, c.b) > 0.02) return true;
    if (c.g > 1.8 * max(c.r, c.b) && c.g > 0.05) return true;
    if (filter > 1.5 && c.b > 2.5 * c.g && c.b > c.r && c.b > 0.02) return true;
    return false;
}

#ifdef KEEP
RWTexture2D<float3> radiance : register(u0);
[numthreads(8, 4, 1)]
void keep(uint3 at : SV_DispatchThreadID) {
    if (at.x >= CX || at.y >= CY) return;
    uint w, h;
    radiance.GetDimensions(w, h);
    float3 sum = 0;
    for (uint y = 0; y < 5; y++) for (uint x = 0; x < 5; x++) {
        uint2 p = uint2((float2(at.xy) + (float2(x, y) + 0.5) / 5.0) * float2(w, h) / float2(CX, CY));
        float3 c = max(radiance[p], 0.0);
        c = any(isnan(c)) || any(isinf(c)) ? 0.0 : c;
        sum += c / max(1.0, dot(c, LUMA) / 20.0);
    }
    cells[at.y * CX + at.x] = float4(sum / 25.0, 1.0);
}
[numthreads(1, 1, 1)]
void mean() {
    float3 sum = 0;
    float3 wsum = 0;
    float wtotal = 0;
    for (uint i = 0; i < CELLS; i++) {
        float3 c = cells[i].rgb;
        float l = dot(c, LUMA);
        float w = 1.0 + min(l, 4.0) * 2.0;
        sum += c;
        wsum += c * w;
        wtotal += w;
    }
    float4 was = cells[CELLS];
    float3 avg = sum / CELLS;
    float3 bright = wsum / max(wtotal, 1e-5);
    float3 now = lerp(avg, bright, 0.45);
    float a = max(dot(now, LUMA), 1e-5), b = max(dot(was.rgb, LUMA), 1e-5);
    // Asymmetric room irradiance memory: adapt smoothly upward toward lights,
    // decay slowly (~4 s) when panning away from windows/lamps so the room
    // does not go dark; only snap on huge scene cuts (>12x up / >24x down).
    bool rising = a >= b;
    bool jumped = jump > 0.0 && (rising ? (a / b > jump) : (b / a > jump * 2.0));
    float follow_down = 1.0 - exp(-max(dt, 0.001) / 4.0);
    float rate = jumped ? 1.0 : (rising ? follow : min(follow, follow_down));
    float age = was.a > 0.0 && !jumped ? was.a + dt : 0.001;
    cells[CELLS] = float4(was.a > 0.0 ? lerp(was.rgb, now, rate) : now, age);
}
#endif

#ifdef PLACE
[numthreads(8, 4, 1)]
void place(uint3 at : SV_DispatchThreadID) {
    if (at.x >= CX || at.y >= CY) return;
    float2 size = float2(width, height);
    float3 p = seen(int2((float2(at.xy) + 0.5) * size / float2(CX, CY)), size);
    cells[CELLS + 1 + at.y * CX + at.x] = float4(p, p.z * p.z);
}
#endif

#ifdef GATHER
groupshared float4 s_pos[CELLS];
groupshared float3 s_lit[CELLS];
[numthreads(8, 8, 1)]
void gather(uint3 at : SV_DispatchThreadID, uint gidx : SV_GroupIndex) {
    for (uint k = gidx; k < CELLS; k += 64) {
        s_pos[k] = cells[CELLS + 1 + k];
        s_lit[k] = cells[k].rgb;
    }
    GroupMemoryBarrierWithGroupSync();
    if (at.x >= PX || at.y >= PY) return;
    float2 size = float2(width, height);
    float3 p = seen(int2((float2(at.xy) + 0.5) * size / float2(PX, PY)), size);
    float r2 = 0.25 + 0.0025 * p.z * p.z;
    float whole = 0;
    float3 toward = 0, light = 0, red = 0, green = 0, blue = 0;
    for (uint i = 0; i < CELLS; i++) {
        float4 c = s_pos[i];
        float3 L = s_lit[i];
        float3 d = c.xyz - p;
        float dd = dot(d, d);
        float w = c.w / (dd + r2);
        float3 dir = d * rsqrt(dd + 0.25 * r2);
        whole += w;
        toward += w * dir;
        light += w * L;
        red += w * L.r * dir;
        green += w * L.g * dir;
        blue += w * L.b * dir;
    }
    whole = max(whole, 1e-6);
    float inv = 1.0 / whole;
    light *= inv;
    toward *= inv;
    uint at0 = (at.y * PX + at.x) * 3;
    points[at0] = float4(red * inv - light.r * toward, light.r);
    points[at0 + 1] = float4(green * inv - light.g * toward, light.g);
    points[at0 + 2] = float4(blue * inv - light.b * toward, light.b);
}
#endif

#ifdef AIR
RWTexture3D<float3> scattered : register(u0);
[numthreads(8, 8, 2)]
void clear_air(uint3 at : SV_DispatchThreadID) {
    uint w, h, d;
    scattered.GetDimensions(w, h, d);
    if (at.x >= w || at.y >= h || at.z >= d) return;
    uint2 q = min(uint2((float2(at.xy) + 0.5) / float2(w, h) * float2(PX, PY)), uint2(PX - 1, PY - 1));
    uint at0 = (q.y * PX + q.x) * 3;
    float3 seen_there = float3(points[at0].w, points[at0 + 1].w, points[at0 + 2].w);
    float far = float(at.z) / float(d);
    float cap = air * lerp(dot(cells[CELLS].rgb, LUMA), dot(seen_there, LUMA), far);
    float3 c = scattered[at];
    float has = dot(c, LUMA);
    if (has > cap) scattered[at] = c * (cap / has);
}
#endif

#if defined(RAISE) || defined(HOLD)
RWTexture2D<uint> light : register(u0);
float3 unpack(uint v) {
    return float3(v & 511, (v >> 9) & 511, (v >> 18) & 511) * exp2(float(v >> 27) - 24.0);
}
uint pack(float3 c) {
    c = clamp(c, 0.0, 65408.0);
    float top = max(c.r, max(c.g, c.b));
    int e = clamp(int(floor(log2(max(top, 1e-9)))) + 16, 0, 31);
    float scale = exp2(float(24 - e));
    if (top * scale >= 511.5) { e = min(e + 1, 31); scale = exp2(float(24 - e)); }
    uint3 m = min(uint3(c * scale + 0.5), 511u);
    return m.r | (m.g << 9) | (m.b << 18) | (uint(e) << 27);
}
#endif

#ifdef HOLD
[numthreads(8, 8, 1)]
void hold(uint3 at : SV_DispatchThreadID) {
    uint w, h;
    light.GetDimensions(w, h);
    if (at.x >= w || at.y >= h) return;
    float cap = max(air * dot(cells[CELLS].rgb, LUMA), 1e-6);
    float3 c = unpack(light[at.xy]);
    c = (any(isnan(c)) || any(isinf(c))) ? 0.0 : max(c, 0.0);
    if (is_garbage_probe(c)) c = 0.0;
    float cmax = max(c.r, max(c.g, c.b));
    float cmin = min(c.r, min(c.g, c.b));
    if (cmax > 6.0 * cap && cmin < 0.05 * cmax) c = 0.0;
    float has = max(dot(c, LUMA), 0.0);
    light[at.xy] = pack(c / (1.0 + has / cap));
}
#endif

#ifdef HOLDF
RWTexture2D<float3> reflected_f : register(u0);
[numthreads(8, 8, 1)]
void hold_f(uint3 at : SV_DispatchThreadID) {
    uint w, h;
    reflected_f.GetDimensions(w, h);
    if (at.x >= w || at.y >= h) return;
    float cap = max(air * dot(cells[CELLS].rgb, LUMA), 1e-6);
    float3 c = reflected_f[at.xy];
    c = (any(isnan(c)) || any(isinf(c))) ? 0.0 : max(c, 0.0);
    if (is_garbage_probe(c)) c = 0.0;
    float cmax = max(c.r, max(c.g, c.b));
    float cmin = min(c.r, min(c.g, c.b));
    if (cmax > 6.0 * cap && cmin < 0.05 * cmax) c = 0.0;
    float has = max(dot(c, LUMA), 0.0);
    reflected_f[at.xy] = c / (1.0 + has / cap);
}
#endif

#ifdef REFLECT
RWTexture2D<float3> reflected : register(u0);
[numthreads(8, 8, 1)]
void reflect_light(uint3 at : SV_DispatchThreadID) {
    uint w, h;
    reflected.GetDimensions(w, h);
    if (at.x >= w || at.y >= h) return;
    float2 size = float2(width, height);
    int2 p = int2((float2(at.xy) + 0.5) * size / float2(w, h));
    float3 c = seen(p, size);
    if (c.z >= 999.0) return;
    float3 l = seen(p + int2(-1, 0), size), r = seen(p + int2(1, 0), size);
    float3 u = seen(p + int2(0, -1), size), d = seen(p + int2(0, 1), size);
    float3 dx = abs(l.z - c.z) < abs(r.z - c.z) ? c - l : r - c;
    float3 dy = abs(u.z - c.z) < abs(d.z - c.z) ? c - u : d - c;
    float3 n = normalize(cross(dy, dx) + float3(0, 0, -1e-9));
    if (dot(n, c) > 0.0) n = -n;
    float3 v = normalize(c);
    float3 ray = v - 2.0 * dot(v, n) * n;
    float2 g = (float2(p) + 0.5) / size * float2(PX, PY) - 0.5;
    int2 g0 = int2(floor(g));
    float2 f = g - float2(g0);
    float4 sr = 0, sg = 0, sb = 0;
    float sum = 0;
    for (int k = 0; k < 4; k++) {
        int2 q = clamp(g0 + int2(k & 1, k >> 1), int2(0, 0), int2(PX, PY) - 1);
        float z = seen(int2((float2(q) + 0.5) * size / float2(PX, PY)), size).z;
        float2 b = float2(k & 1 ? f.x : 1 - f.x, k >> 1 ? f.y : 1 - f.y);
        float wgt = (b.x * b.y + 1e-3) / (0.02 + abs(z - c.z) / c.z);
        uint at0 = (q.y * PX + q.x) * 3;
        sr += wgt * points[at0];
        sg += wgt * points[at0 + 1];
        sb += wgt * points[at0 + 2];
        sum += wgt;
    }
    float3 all = float3(sr.w, sg.w, sb.w) / sum;
    float3 found = all + 2.0 * float3(dot(sr.xyz, ray), dot(sg.xyz, ray), dot(sb.xyz, ray)) / sum;
    found = clamp(found, 0.1 * all, 3.0 * all);
    float3 room = cells[CELLS].rgb;
    found = max(lerp(found, room, 0.35), room * 0.50) * level;
    found = any(isnan(found)) || any(isinf(found)) ? 0.0 : max(found, 0.0);
    float f_luma = dot(found, LUMA);
    if (f_luma > 16.0) found *= 16.0 / f_luma;
    float3 was = reflected[at.xy];
    was = any(isnan(was)) || any(isinf(was)) ? 0.0 : max(was, 0.0);
    if (is_garbage_probe(was)) was = 0.0;
    float has = dot(was, LUMA);
    was *= min(1.0, dot(found, LUMA) / max(has, 1e-6));
    reflected[at.xy] = lerp(found, was, constant);
}
#endif

#ifdef RAISE
[numthreads(8, 8, 1)]
void raise(uint3 at : SV_DispatchThreadID) {
    float2 size = float2(width, height);
    if (at.x >= width || at.y >= height) return;
    int2 p = int2(at.xy);
    float3 c = seen(p, size);
    float3 l = seen(p + int2(-1, 0), size), r = seen(p + int2(1, 0), size);
    float3 u = seen(p + int2(0, -1), size), d = seen(p + int2(0, 1), size);
    float3 dx = abs(l.z - c.z) < abs(r.z - c.z) ? c - l : r - c;
    float3 dy = abs(u.z - c.z) < abs(d.z - c.z) ? c - u : d - c;
    float3 n = normalize(cross(dy, dx) + float3(0, 0, -1e-9));
    if (dot(n, c) > 0.0) n = -n;
    float open = 1.0;
    float px = min(radius * size.y / (2.0 * tan_y * c.z), 128.0);
    float noise = frac(52.9829189 * frac(dot(float2(p), float2(0.06711056, 0.00583715))));
    if (strength > 0.0 && px >= 1.5 && c.z < 400.0) {
        float sum = 0.0;
        const int N = 8;
        for (int i = 0; i < N; i++) {
            float a = i * 2.399963 + noise * 6.2831853;
            float2 o = float2(cos(a), sin(a)) * (sqrt((i + 0.5) / N) * px);
            float3 v = seen(p + int2(round(o)), size) - c;
            float vv = dot(v, v);
            float over = dot(v, n) - 0.004 * c.z - 0.005;
            sum += max(over, 0.0) * rsqrt(vv + 1e-6) * saturate(1.0 - vv / (radius * radius));
        }
        open = saturate(1.0 - strength * 2.0 * sum / N);
    }
    float3 found;
    if (constant > 0.0) {
        found = float3(1.0, 0.98, 0.94) * constant * open;
        light[p] = pack(found);
        return;
    }
    float2 g = (float2(p) + 0.5) / size * float2(PX, PY) - 0.5 + (noise - 0.5) * 0.5;
    int2 g0 = int2(floor(g));
    float2 f = g - float2(g0);
    float4 sr = 0, sg = 0, sb = 0;
    float sum = 0;
    for (int k = 0; k < 4; k++) {
        int2 q = clamp(g0 + int2(k & 1, k >> 1), int2(0, 0), int2(PX, PY) - 1);
        float z = seen(int2((float2(q) + 0.5) * size / float2(PX, PY)), size).z;
        float2 b = float2(k & 1 ? f.x : 1 - f.x, k >> 1 ? f.y : 1 - f.y);
        float w = (b.x * b.y + 1e-3) / (0.02 + abs(z - c.z) / c.z);
        uint at0 = (q.y * PX + q.x) * 3;
        sr += w * points[at0];
        sg += w * points[at0 + 1];
        sb += w * points[at0 + 2];
        sum += w;
    }
    float3 all = float3(sr.w, sg.w, sb.w) / sum;
    found = all + 1.2 * float3(dot(sr.xyz, n), dot(sg.xyz, n), dot(sb.xyz, n)) / sum;
    found = clamp(found, 0.2 * all, 2.5 * all);
    float3 room = cells[CELLS].rgb;
    float3 env_floor = max(room * 0.60, float3(0.025, 0.026, 0.030));
    found = max(lerp(found, room, 0.35), env_floor) * level * open;
    float3 was = unpack(light[p]);
    was = (any(isnan(was)) || any(isinf(was))) ? 0.0 : max(was, 0.0);
    if (is_garbage_probe(was)) was = 0.0;
    float bound = fresh > 0.0 ? lerp(1.0, most, saturate(cells[CELLS].a / fresh)) : most;
    float top = max(dot(found, LUMA) * bound, 1e-6);
    float has = dot(was, LUMA);
    was *= min(1.0, top / max(has, 1e-6));
    light[p] = pack(max(was, found * least));
}
#endif
"#;

const CELLS: u64 = 32 * 18;
const CELL_BYTES: u64 = (2 * CELLS + 1) * 16;
const POINT_BYTES: u64 = 80 * 45 * 48;

struct Pass {
    root: ID3D12RootSignature,
    keep: ID3D12PipelineState,
    mean: ID3D12PipelineState,
    place: ID3D12PipelineState,
    gather: ID3D12PipelineState,
    raise: ID3D12PipelineState,
    air: ID3D12PipelineState,
    hold: ID3D12PipelineState,
    hold_f: ID3D12PipelineState,
    reflection: ID3D12PipelineState,
    cells: ID3D12Resource,
    points: ID3D12Resource,
}
// SAFETY: D3D12 objects are free-threaded.
unsafe impl Send for Pass {}
// SAFETY: as above.
unsafe impl Sync for Pass {}

fn make_root(device: &ID3D12Device) -> windows::core::Result<ID3D12RootSignature> {
    let srv_range = D3D12_DESCRIPTOR_RANGE {
        RangeType: D3D12_DESCRIPTOR_RANGE_TYPE_SRV,
        NumDescriptors: 1,
        BaseShaderRegister: 0,
        RegisterSpace: 0,
        OffsetInDescriptorsFromTableStart: 0,
    };
    let uav_range = D3D12_DESCRIPTOR_RANGE {
        RangeType: D3D12_DESCRIPTOR_RANGE_TYPE_UAV,
        NumDescriptors: 1,
        BaseShaderRegister: 0,
        RegisterSpace: 0,
        OffsetInDescriptorsFromTableStart: 0,
    };
    let table = |range: &D3D12_DESCRIPTOR_RANGE| D3D12_ROOT_PARAMETER {
        ParameterType: D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE,
        Anonymous: D3D12_ROOT_PARAMETER_0 {
            DescriptorTable: D3D12_ROOT_DESCRIPTOR_TABLE {
                NumDescriptorRanges: 1,
                pDescriptorRanges: range,
            },
        },
        ShaderVisibility: D3D12_SHADER_VISIBILITY_ALL,
    };
    crate::host::root_signature_from_params(
        device,
        &[
            crate::host::root_param_constants(0, 16),
            table(&srv_range),
            table(&uav_range),
            crate::host::root_param_descriptor(D3D12_ROOT_PARAMETER_TYPE_UAV, 1),
            crate::host::root_param_descriptor(D3D12_ROOT_PARAMETER_TYPE_UAV, 2),
        ],
    )
}

fn make(device: &ID3D12Device, buffer: impl Fn(u64) -> Option<ID3D12Resource>) -> windows::core::Result<Pass> {
    let root = make_root(device)?;
    let pipeline = |part: &str, entry| -> windows::core::Result<ID3D12PipelineState> {
        let code = crate::host::compile(&format!("#define {part}\n{SOURCE}"), entry, s!("cs_5_1"))?;
        // SAFETY: live root signature and compiled shader bytes.
        unsafe {
            let desc = D3D12_COMPUTE_PIPELINE_STATE_DESC {
                pRootSignature: std::mem::transmute_copy(&root),
                CS: D3D12_SHADER_BYTECODE { pShaderBytecode: code.as_ptr().cast(), BytecodeLength: code.len() },
                ..Default::default()
            };
            device.CreateComputePipelineState(&desc)
        }
    };
    let keep = pipeline("KEEP", s!("keep"))?;
    let mean = pipeline("KEEP", s!("mean"))?;
    let place = pipeline("PLACE", s!("place"))?;
    let gather = pipeline("GATHER", s!("gather"))?;
    let raise = pipeline("RAISE", s!("raise"))?;
    let air = pipeline("AIR", s!("clear_air"))?;
    let hold = pipeline("HOLD", s!("hold"))?;
    let hold_f = pipeline("HOLDF", s!("hold_f"))?;
    let reflection = pipeline("REFLECT", s!("reflect_light"))?;
    let made = |bytes| buffer(bytes).ok_or_else(windows::core::Error::empty);
    Ok(Pass {
        root,
        keep,
        mean,
        place,
        gather,
        raise,
        air,
        hold,
        hold_f,
        reflection,
        cells: made(CELL_BYTES)?,
        points: made(POINT_BYTES)?,
    })
}

fn pass() -> Option<&'static Pass> {
    static PASS: OnceLock<Option<Pass>> = OnceLock::new();
    PASS.get_or_init(|| {
        let host = host()?;
        make(&host.device, |bytes| host.uav_buffer(Pool::Bind, bytes))
            .inspect_err(|e| tracing::warn!(error = %e, "no stand-in for indirect light"))
            .ok()
    })
    .as_ref()
}

fn compute_uav_barrier(list: &HostList) {
    let barrier = D3D12_GLOBAL_BARRIER {
        SyncBefore: D3D12_BARRIER_SYNC_COMPUTE_SHADING,
        SyncAfter: D3D12_BARRIER_SYNC_COMPUTE_SHADING,
        AccessBefore: D3D12_BARRIER_ACCESS_UNORDERED_ACCESS,
        AccessAfter: D3D12_BARRIER_ACCESS_UNORDERED_ACCESS | D3D12_BARRIER_ACCESS_SHADER_RESOURCE,
    };
    let group = D3D12_BARRIER_GROUP {
        Type: D3D12_BARRIER_TYPE_GLOBAL,
        NumBarriers: 1,
        Anonymous: D3D12_BARRIER_GROUP_0 { pGlobalBarriers: &barrier },
    };
    // SAFETY: open list7, live barrier descriptor.
    unsafe { list.list7.Barrier(&[group]) };
}

static KEPT: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

pub(crate) struct Views {
    pub(crate) image: D3D12_GPU_DESCRIPTOR_HANDLE,
    pub(crate) depth: D3D12_GPU_DESCRIPTOR_HANDLE,
    pub(crate) size: [u32; 2],
    pub(crate) slices: u32,
    pub(crate) depth_size: [u32; 2],
}

/// Runs the indirect-lighting / reflection / haze stand-in.
/// Replaces the list's compute root signature and PSO when returning `true`.
pub(crate) fn after(list: &HostList, role: Role, views: &Views) -> bool {
    use std::sync::atomic::Ordering;
    let Some(pass) = pass() else {
        return false;
    };
    let (level, constant) = if role == Role::Miss {
        let Some(spec) = specular() else {
            return false;
        };
        spec
    } else {
        match set() {
            Set::Off => return false,
            Set::Estimate(level) => (level, 0.0f32),
            Set::Constant(level) => (0.0, level),
        }
    };
    if role != Role::Radiance && (constant == 0.0 || role == Role::Miss) && !KEPT.load(Ordering::Relaxed) {
        return false;
    }
    if role == Role::Air && (constant > 0.0 || air() == 0.0) {
        return false;
    }
    if role == Role::Alpha && (constant > 0.0 || alpha() == 0.0) {
        return false;
    }
    if matches!(role, Role::Reflected | Role::ReflectedAlpha | Role::ReflectedIn)
        && (constant > 0.0 || reflect_cap() == 0.0)
    {
        return false;
    }
    static SAID: Mutex<u32> = Mutex::new(0);
    {
        let mut said = SAID.lock().unwrap_or_else(|e| e.into_inner());
        let bit = 1u32 << (role as u32);
        if *said & bit == 0 {
            *said |= bit;
            tracing::info!(
                ?role,
                size = ?views.size,
                depth_size = ?views.depth_size,
                level,
                constant,
                "ambient stand-in active (no-RT)"
            );
        }
    }
    list.keep(&pass.cells);
    list.keep(&pass.points);
    let [strength, radius] = shade();
    let dt_ms = frame_ms(role);
    let floats = [level, constant, strength, radius, 0.1, 0.45];
    let mut words = [0u32; 16];
    for (to, v) in words.iter_mut().zip(floats) {
        *to = v.to_bits();
    }
    words[6] = views.depth_size[0];
    words[7] = views.depth_size[1];
    words[8] = follow_rate(dt_ms).to_bits();
    words[9] = most().to_bits();
    let cap_val = match role {
        Role::Reflected | Role::ReflectedAlpha | Role::ReflectedIn => reflect_cap(),
        Role::Alpha => alpha(),
        _ => air(),
    };
    words[10] = cap_val.to_bits();
    words[11] = filter_level().to_bits();
    words[12] = settle().map_or(0.0, |s| s.jump).to_bits();
    words[13] = settle().map_or(0.0, |s| s.fresh).to_bits();
    words[14] = (dt_ms / 1000.0).to_bits();
    words[15] = 1.0f32.to_bits();
    let l = &list.list;
    // SAFETY: open list with view heap set; buffers held by `list.keep`.
    unsafe {
        compute_uav_barrier(list);
        l.SetComputeRootSignature(&pass.root);
        l.SetComputeRoot32BitConstants(0, 16, words.as_ptr().cast(), 0);
        l.SetComputeRootDescriptorTable(1, views.depth);
        l.SetComputeRootDescriptorTable(2, views.image);
        l.SetComputeRootUnorderedAccessView(3, pass.cells.GetGPUVirtualAddress());
        l.SetComputeRootUnorderedAccessView(4, pass.points.GetGPUVirtualAddress());
        let run = |pso: &ID3D12PipelineState, x, y, z| {
            l.SetPipelineState(pso);
            l.Dispatch(x, y, z);
            compute_uav_barrier(list);
        };
        match role {
            Role::Radiance => {
                run(&pass.keep, 4, 5, 1);
                run(&pass.mean, 1, 1, 1);
                KEPT.store(true, Ordering::Relaxed);
            }
            Role::Miss => {
                run(&pass.place, 4, 5, 1);
                run(&pass.gather, 10, 6, 1);
                run(&pass.reflection, views.size[0].div_ceil(8), views.size[1].div_ceil(8), 1);
            }
            Role::ScreenHits => unreachable!(),
            Role::Air | Role::Alpha => run(
                &pass.air,
                views.size[0].div_ceil(8),
                views.size[1].div_ceil(8),
                views.slices.div_ceil(2),
            ),
            Role::Reflected | Role::ReflectedIn => {
                run(&pass.hold, views.size[0].div_ceil(8), views.size[1].div_ceil(8), 1);
            }
            Role::ReflectedAlpha => {
                run(&pass.hold_f, views.size[0].div_ceil(8), views.size[1].div_ceil(8), 1);
            }
            Role::Resolve => {
                if constant == 0.0 {
                    run(&pass.place, 4, 5, 1);
                    run(&pass.gather, 10, 6, 1);
                }
                run(&pass.raise, views.size[0].div_ceil(8), views.size[1].div_ceil(8), 1);
            }
        }
    }
    true
}
