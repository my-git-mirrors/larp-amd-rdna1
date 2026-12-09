//! The vertex shader that draws what a mesh program run as compute wrote
//! ([`super::MeshLayout`]), reading `u0`-`u2` as `t0`-`t2` in
//! [`MESH_OUT_SPACE`]. Its outputs are the mesh program's output
//! signature, so the title's pixel shader (which links by semantic) stays
//! as it is.
//!
//! * Without per-primitive outputs or synthesized barycentrics it is drawn
//!   indexed (`u1` the index buffer): vertex `SV_VertexID` is vertex record
//!   `SV_VertexID`.
//! * With per-primitive outputs or synthesized barycentrics (`synth_bary`),
//!   it is drawn unindexed, three vertices per primitive: vertex
//!   `SV_VertexID` is corner `SV_VertexID % 3` of primitive
//!   `SV_VertexID / 3`. It reads the corner's vertex index from `t1`, writes
//!   the primitive's record from `t2` as constant-interpolated outputs after
//!   the vertex outputs, and writes synthesized `(i, j)` barycentric weights
//!   `(0,0), (1,0), (0,1)` for any `LARP_BARY` inputs the pixel shader reads
//!   on hosts without `SV_Barycentrics`.

use super::bitcode::{Attr, Bin, Cast, Term, V, pred};
use super::container::SigElement;
use super::lower::SYNTH_BARY_NAME;
use super::shader::{MESH_OUT_SPACE, Shader};

/// Writes the four-dword record elements `elements` of the raw buffer
/// `t<register>` at byte `base` as outputs `first..` using vectorized
/// 128-bit aligned `rawBufferLoad.f32` loads (elements are 16-byte aligned).
fn copy_record(s: &mut Shader, register: u8, base: V, elements: &[SigElement], first: usize) {
    let e = s.entry;
    let i32t = s.t.i32;
    let void = s.t.void;
    let h = s.mesh_in_handle(register);
    let u = s.m.undef(i32t);
    let al = s.m.i32(16);
    for (k, el) in elements.iter().enumerate() {
        let cols = el.cols.clamp(1, 4);
        let at = s.m.i32(k as u32 * 16);
        let off = s.m.bin(e, Bin::Add, base, at);
        let mask = s.m.i8((1u8 << cols) - 1);
        let r = s.op(e, "rawBufferLoad.f32", Attr::ReadOnly, s.t.res_ret, 139, &[h, off, u, mask, al]);
        for col in 0..cols {
            let x = s.m.extract(e, r, u32::from(col));
            let (suffix, x) = if el.comp == 9 {
                (".f32", x)
            } else {
                (".i32", s.m.cast(e, Cast::Bitcast, x, i32t))
            };
            let args = [s.m.i32((first + k) as u32), s.m.i32(0), s.m.i8(col), x];
            s.op(e, &format!("storeOutput{suffix}"), Attr::NoUnwind, void, 5, &args);
        }
    }
}

/// The dword at byte `off` of raw buffer `h`, as a float.
fn load(s: &mut Shader, h: V, off: V) -> V {
    let e = s.entry;
    let (u, mask, al) = (s.m.undef(s.t.i32), s.m.i8(1), s.m.i32(4));
    let r = s.op(e, "rawBufferLoad.f32", Attr::ReadOnly, s.t.res_ret, 139, &[h, off, u, mask, al]);
    s.m.extract(e, r, 0)
}

/// The vertex shader for a mesh program with these output and
/// per-primitive elements (in signature order, as the program was lowered
/// with), record sizes in dwords, and optional synthesized barycentric
/// semantic indices (`LARP_BARY`). Drawn unindexed whenever `prims` or
/// `synth_bary` is non-empty.
pub(crate) fn vertex_shader(
    outputs: &[SigElement],
    prims: &[SigElement],
    vertex_dwords: u32,
    primitive_dwords: u32,
    synth_bary: &[(u32, u32)],
) -> Vec<u8> {
    let expanded = !prims.is_empty() || !synth_bary.is_empty();
    let mut s = Shader::new(false);
    s.inputs = vec![SigElement {
        name: "SV_VertexID".into(),
        index: 0,
        kind: 1,
        comp: 5,
        interp: 0,
        row: Some(0),
        col: 0,
        cols: 1,
        usage: 1,
        half: false,
    }];
    let e = s.entry;
    let i32t = s.t.i32;
    let args = [s.m.i32(0), s.m.i32(0), s.m.i8(0), s.m.undef(i32t)];
    let id = s.op(e, "loadInput.i32", Attr::ReadNone, i32t, 4, &args);
    let vertex = if !expanded {
        id
    } else {
        // The corner's index: triangles are three consecutive dwords.
        let four = s.m.i32(4);
        let at = s.m.bin(e, Bin::Mul, id, four);
        let h = s.mesh_in_handle(1);
        let x = load(&mut s, h, at);
        s.m.cast(e, Cast::Bitcast, x, i32t)
    };
    let record = s.m.i32(vertex_dwords * 4);
    let base = s.m.bin(e, Bin::Mul, vertex, record);
    copy_record(&mut s, 0, base, outputs, 0);
    // Per-primitive outputs go in rows after the vertex outputs, constant.
    let first_row = outputs.iter().filter_map(|o| o.row.map(|r| r + 1)).max().unwrap_or(0);
    let low = prims.iter().filter_map(|p| p.row).min().unwrap_or(0);
    let mut placed: Vec<SigElement> = prims
        .iter()
        .cloned()
        .map(|mut p| {
            p.row = p.row.map(|r| first_row + r - low);
            p.interp = 1;
            p
        })
        .collect();
    if !prims.is_empty() {
        let three = s.m.i32(3);
        let primitive = s.m.bin(e, Bin::UDiv, id, three);
        let record = s.m.i32(primitive_dwords * 4);
        let base = s.m.bin(e, Bin::Mul, primitive, record);
        copy_record(&mut s, 2, base, prims, outputs.len());
    }
    let mut all: Vec<SigElement> = outputs.to_vec();
    all.append(&mut placed);
    if !synth_bary.is_empty() {
        let three = s.m.i32(3);
        let corner = s.m.bin(e, Bin::URem, id, three);
        let one_i = s.m.i32(1);
        let two_i = s.m.i32(2);
        let is1 = s.m.cmp(e, pred::EQ, corner, one_i);
        let is2 = s.m.cmp(e, pred::EQ, corner, two_i);
        let zero_f = s.m.f32(0f32.to_bits());
        let one_f = s.m.f32(1f32.to_bits());
        let b_i = s.m.select(e, is1, one_f, zero_f);
        let b_j = s.m.select(e, is2, one_f, zero_f);
        let mut next_row = all.iter().filter_map(|o| o.row.map(|r| r + 1)).max().unwrap_or(0);
        let void = s.t.void;
        for &(bidx, ps_row) in synth_bary {
            let row = if !all.iter().any(|o| o.row == Some(ps_row)) && ps_row < 32 {
                ps_row
            } else {
                let r = next_row;
                next_row += 1;
                r
            };
            next_row = next_row.max(row + 1);
            let out_id = all.len() as u32;
            all.push(SigElement {
                name: SYNTH_BARY_NAME.into(),
                index: bidx,
                kind: 0,
                comp: 9,
                interp: 2,
                row: Some(row),
                col: 0,
                cols: 2,
                usage: 0b11,
                half: false,
            });
            let a0 = [s.m.i32(out_id), s.m.i32(0), s.m.i8(0), b_i];
            s.op(e, "storeOutput.f32", Attr::NoUnwind, void, 5, &a0);
            let a1 = [s.m.i32(out_id), s.m.i32(0), s.m.i8(1), b_j];
            s.op(e, "storeOutput.f32", Attr::NoUnwind, void, 5, &a1);
        }
    }
    s.outputs = all
        .into_iter()
        .map(|mut el| {
            el.usage = (1 << el.cols) - 1;
            el
        })
        .collect();
    s.m.terminate(e, Term::Ret);
    debug_assert_eq!(MESH_OUT_SPACE, super::MESH_OUT_SPACE);
    s.finish()
}
