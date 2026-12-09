//! Compiles D3D12 Memory Allocator and the layer's two C functions over it (`d3d12ma/`), for
//! `src/texheap.rs`, plus the embedded no-RT (`-DLARP_NO_RT=1`) shadow-ray replacement shaders
//! (both 1M and 2M descriptor heap layouts) for GPUs without DXR Tier 1.1 (e.g. AMD RDNA1).

use std::path::{Path, PathBuf};
use std::process::Command;

const NO_RT_SHADOW_HASHES: [&str; 5] = [
    "002e93a6cc2aa355",
    "07c93bfb77fecebb",
    "0e64f14fae060d04",
    "96ccb14ef981fd85",
    "dbdbf36298727135",
];

fn dxc() -> PathBuf {
    if let Some(named) = std::env::var_os("DXC").filter(|d| !d.is_empty()) {
        return named.into();
    }
    #[cfg(windows)]
    {
        let kits = Path::new(r"C:\Program Files (x86)\Windows Kits\10\bin");
        let mut found: Vec<PathBuf> = std::fs::read_dir(kits)
            .into_iter()
            .flatten()
            .flatten()
            .map(|version| version.path().join("x64").join("dxc.exe"))
            .filter(|exe| exe.is_file())
            .collect();
        found.sort();
        if let Some(newest) = found.pop() {
            return newest;
        }
    }
    "dxc".into()
}

fn compile_no_rt_shadows() {
    let manifest_dir = PathBuf::from(std::env::var("CARGO_MANIFEST_DIR").unwrap());
    let replace_dir = manifest_dir.join("../../shaders/replace");
    let out_dir = PathBuf::from(std::env::var("OUT_DIR").unwrap());
    let header = replace_dir.join("trace_shadow_rays.hlsli");
    let layout_header = replace_dir.join("view_heap_layout.hlsli");
    println!("cargo:rerun-if-changed={}", header.display());
    println!("cargo:rerun-if-changed={}", layout_header.display());
    let header_mtime = std::fs::metadata(&header)
        .and_then(|m| m.modified())
        .ok()
        .max(std::fs::metadata(&layout_header).and_then(|m| m.modified()).ok());
    let dxc = dxc();
    for hash in NO_RT_SHADOW_HASHES {
        let src = replace_dir.join(format!("{hash}.compute.hlsl"));
        let iface = replace_dir.join(format!("{hash}.compute.interface"));
        println!("cargo:rerun-if-changed={}", src.display());
        println!("cargo:rerun-if-changed={}", iface.display());
        let src_mtime = std::fs::metadata(&src).and_then(|m| m.modified()).ok();
        for (suffix, heap_define) in [
            ("compute.nort.dxil", "-DLARP_VIEW_HEAP_SIZE=1000000u"),
            ("compute.nort.wide.dxil", "-DLARP_VIEW_HEAP_SIZE=2097152u"),
        ] {
            let dst = out_dir.join(format!("{hash}.{suffix}"));
            let dst_mtime = std::fs::metadata(&dst).and_then(|m| m.modified()).ok();
            let up_to_date = dst_mtime.is_some()
                && dst_mtime >= src_mtime
                && dst_mtime >= header_mtime;
            if up_to_date {
                continue;
            }
            let status = Command::new(&dxc)
                .args([
                    "-nologo",
                    "-T",
                    "cs_6_6",
                    "-E",
                    "main",
                    "-HV",
                    "2021",
                    "-O3",
                    "-Qstrip_reflect",
                    "-DLARP_NO_RT=1",
                    heap_define,
                ])
                .arg(&src)
                .arg("-Fo")
                .arg(&dst)
                .status()
                .unwrap_or_else(|e| panic!("failed to run {} for {}: {e}", dxc.display(), src.display()));
            assert!(
                status.success(),
                "dxc failed compiling no-RT shadow shader {} ({heap_define})",
                Path::new(&src).display()
            );
        }
    }
}

fn main() {
    println!("cargo:rerun-if-changed=build.rs");
    println!("cargo:rerun-if-changed=d3d12ma");
    // The directory line covers files added or removed; these name the files
    // compiled below and the header both of them include, so an edit of one
    // reruns the build even where a directory timestamp would not.
    println!("cargo:rerun-if-changed=d3d12ma/D3D12MemAlloc.cpp");
    println!("cargo:rerun-if-changed=d3d12ma/D3D12MemAlloc.h");
    println!("cargo:rerun-if-changed=d3d12ma/shim.cpp");
    compile_no_rt_shadows();
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("windows") {
        return;
    }
    cc::Build::new()
        .cpp(true)
        .std("c++17")
        .include("d3d12ma")
        .file("d3d12ma/D3D12MemAlloc.cpp")
        .file("d3d12ma/shim.cpp")
        .warnings(false)
        .compile("larp_d3d12ma");
}
