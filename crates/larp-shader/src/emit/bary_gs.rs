//! Passthrough geometry shader that synthesizes exact per-triangle
//! barycentric coordinates (`LARP_BARY`, `(i, j)` = `(0,0)`, `(1,0)`, `(0,1)`)
//! for vertex-shader pipelines whose pixel shader reads `SV_Barycentrics` on
//! hosts lacking hardware `BarycentricsSupported` (e.g. RDNA1 under Linux RADV).
//!
//! Because all 530 `SV_Barycentrics` pixel shaders in the title only read the
//! barycentric weights (none use `attributeAtVertex`), passing `(0,0)`,
//! `(1,0)`, `(0,1)` through a 3-vertex passthrough GS lets the rasterizer
//! interpolate `(i, j)` with the exact mode (perspective, centroid, sample,
//! noperspective) the pixel shader declares.

use super::bitcode::{Attr, Term, V};
use super::container::SigElement;
use super::lower::SYNTH_BARY_NAME;
use super::shader::{Geometry, Shader};
use crate::ShaderError;
use crate::dxbc::{Container, FourCC};

/// Three vertices emitted per input triangle (passthrough).
const VERTICES: u32 = 3;

/// Max scalars a DXIL geometry shader may emit per invocation.
const MAX_SCALARS: u32 = 1024;

/// Sorted unique `(semantic_index, row)` pairs of `SYNTH_BARY_NAME` inputs in `ps_dxil`'s `ISG1`.
pub fn ps_synth_bary_indices(ps_dxil: &[u8]) -> Result<Vec<(u32, u32)>, ShaderError> {
    let c = Container::parse(ps_dxil)?;
    let Some(part) = c.part(FourCC::ISG1) else {
        return Ok(Vec::new());
    };
    let inputs = super::signature(part.data)?;
    let mut elements: Vec<(u32, u32)> = inputs
        .iter()
        .filter(|e| e.kind == 0 && e.name == SYNTH_BARY_NAME)
        .filter_map(|e| e.row.map(|r| (e.index, r)))
        .collect();
    elements.sort_unstable();
    elements.dedup();
    Ok(elements)
}

/// Builds a 3-vertex passthrough geometry shader for `(vs, ps)` when `ps`
/// declares any synthesized `LARP_BARY` inputs; returns `Ok(None)` otherwise.
pub fn bary_list_gs(vs: &[u8], ps: &[u8]) -> Result<Option<Vec<u8>>, ShaderError> {
    let bary_indices = ps_synth_bary_indices(ps)?;
    if bary_indices.is_empty() {
        return Ok(None);
    }
    let sig = |dxil: &[u8], fourcc| -> Result<Vec<SigElement>, ShaderError> {
        let c = Container::parse(dxil)?;
        match c.part(fourcc) {
            Some(part) => super::signature(part.data),
            None => Ok(Vec::new()),
        }
    };
    let outputs = sig(vs, FourCC::OSG1)?;
    let ps_inputs = sig(ps, FourCC::ISG1)?;
    build(outputs, &ps_inputs, &bary_indices).map(Some)
}

fn build(
    mut outputs: Vec<SigElement>,
    ps_inputs: &[SigElement],
    bary_elements: &[(u32, u32)],
) -> Result<Vec<u8>, ShaderError> {
    let unsupported = |what| ShaderError::Unsupported { offset: 0, what };
    if outputs.iter().any(|e| e.row.is_none()) {
        return Err(unsupported("a barycentric passthrough output without a register"));
    }
    for e in &mut outputs {
        e.interp = match (e.kind, e.comp) {
            (3, _) => 4,
            (0 | 6 | 7, 9) => 2,
            (0, _) => 1,
            _ => 0,
        };
        e.usage = (1 << e.cols) - 1;
    }
    let mut s = Shader::new(false);
    s.geometry = Some(Geometry {
        max_vertices: VERTICES,
    });
    s.inputs = outputs.clone();
    // Forward SV_PrimitiveID if the pixel shader declares it.
    let wanted_prim = ps_inputs
        .iter()
        .find(|e| e.kind == 10 && e.row.is_some())
        .filter(|_| !outputs.iter().any(|o| o.kind == 10));
    let primitive = match wanted_prim {
        Some(e) => {
            let clash = outputs.iter().any(|o| {
                let overlap = o.col < e.col + e.cols && e.col < o.col + o.cols;
                o.row == e.row && (o.interp != 1 || overlap)
            });
            if clash {
                return Err(unsupported(
                    "a barycentric passthrough whose primitive id shares a register with a vertex output",
                ));
            }
            outputs.push(SigElement {
                interp: 1,
                usage: (1 << e.cols) - 1,
                ..e.clone()
            });
            Some(outputs.len() - 1)
        }
        None => None,
    };
    let mut next_row = outputs
        .iter()
        .filter_map(|o| o.row.map(|r| r + 1))
        .max()
        .unwrap_or(0);
    let mut bary_ids = Vec::with_capacity(bary_elements.len());
    for &(bidx, ps_row) in bary_elements {
        let row = if !outputs.iter().any(|o| o.row == Some(ps_row)) && ps_row < 32 {
            ps_row
        } else {
            let r = next_row;
            next_row += 1;
            r
        };
        if row >= 32 {
            return Err(unsupported("no free output register for synthesized barycentrics"));
        }
        next_row = next_row.max(row + 1);
        let id = outputs.len();
        outputs.push(SigElement {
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
        bary_ids.push(id);
    }
    let scalars: u32 = outputs.iter().map(|e| u32::from(e.cols)).sum();
    if scalars * VERTICES > MAX_SCALARS {
        return Err(unsupported(
            "a barycentric passthrough with more output components than a geometry shader emits",
        ));
    }
    s.outputs = outputs;
    let b = s.entry;

    let mut corners: Vec<Vec<[V; 3]>> = Vec::new();
    for id in 0..s.inputs.len() {
        let mut columns = Vec::new();
        for col in 0..s.inputs[id].cols {
            columns.push([0, 1, 2].map(|vertex| load(&mut s, id, col, vertex)));
        }
        corners.push(columns);
    }

    let number = primitive.map(|id| {
        let n = s.op(b, "primitiveID.i32", Attr::ReadNone, s.t.i32, 108, &[]);
        (id, n)
    });
    let zero_f = s.m.f32(0f32.to_bits());
    let one_f = s.m.f32(1f32.to_bits());
    let bary_vals = [(zero_f, zero_f), (one_f, zero_f), (zero_f, one_f)];
    let stream = s.m.i8(0);
    for vertex in 0..VERTICES as usize {
        for (id, columns) in corners.iter().enumerate() {
            let name = if s.outputs[id].comp == 9 {
                "storeOutput.f32"
            } else {
                "storeOutput.i32"
            };
            for (col, values) in columns.iter().enumerate() {
                let args = [
                    s.m.i32(id as u32),
                    s.m.i32(0),
                    s.m.i8(col as u8),
                    values[vertex],
                ];
                s.op(b, name, Attr::NoUnwind, s.t.void, 5, &args);
            }
        }
        if let Some((id, n)) = number {
            let args = [s.m.i32(id as u32), s.m.i32(0), s.m.i8(0), n];
            s.op(b, "storeOutput.i32", Attr::NoUnwind, s.t.void, 5, &args);
        }
        let (bi, bj) = bary_vals[vertex];
        for &id in &bary_ids {
            let a0 = [s.m.i32(id as u32), s.m.i32(0), s.m.i8(0), bi];
            s.op(b, "storeOutput.f32", Attr::NoUnwind, s.t.void, 5, &a0);
            let a1 = [s.m.i32(id as u32), s.m.i32(0), s.m.i8(1), bj];
            s.op(b, "storeOutput.f32", Attr::NoUnwind, s.t.void, 5, &a1);
        }
        s.op(b, "emitStream", Attr::NoUnwind, s.t.void, 97, &[stream]);
    }
    s.m.terminate(b, Term::Ret);
    Ok(s.finish())
}

fn load(s: &mut Shader, id: usize, col: u8, vertex: u32) -> V {
    let (name, ty) = if s.inputs[id].comp == 9 {
        ("loadInput.f32", s.t.f32)
    } else {
        ("loadInput.i32", s.t.i32)
    };
    let args = [
        s.m.i32(id as u32),
        s.m.i32(0),
        s.m.i8(col),
        s.m.i32(vertex),
    ];
    let entry = s.entry;
    s.op(entry, name, Attr::ReadNone, ty, 4, &args)
}
