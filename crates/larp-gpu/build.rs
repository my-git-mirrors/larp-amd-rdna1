//! Compiles D3D12 Memory Allocator and the layer's two C functions over it (`d3d12ma/`), for
//! `src/texheap.rs`, plus the embedded no-RT (`-DLARP_NO_RT=1`) shadow-ray replacement shaders
//! for GPUs without DXR Tier 1.1 (e.g. AMD RDNA1). Only a Windows target has D3D12.
//!
//! And `LARP_SHADER_CACHE_SOURCE`: the digest of `src/shader_cache.rs`'s code without
//! comments, doc comments and tests (`../larp-shader/src_hash.rs`), part of the shader cache's
//! key (the entries' encoding).

#[path = "../larp-shader/src_hash.rs"]
mod src_hash;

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
    println!("cargo:rerun-if-changed={}", header.display());
    let header_mtime = std::fs::metadata(&header).and_then(|m| m.modified()).ok();
    let dxc = dxc();
    for hash in NO_RT_SHADOW_HASHES {
        let src = replace_dir.join(format!("{hash}.compute.hlsl"));
        let iface = replace_dir.join(format!("{hash}.compute.interface"));
        println!("cargo:rerun-if-changed={}", src.display());
        println!("cargo:rerun-if-changed={}", iface.display());
        let dst = out_dir.join(format!("{hash}.compute.nort.dxil"));
        let src_mtime = std::fs::metadata(&src).and_then(|m| m.modified()).ok();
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
            ])
            .arg(&src)
            .arg("-Fo")
            .arg(&dst)
            .status()
            .unwrap_or_else(|e| panic!("failed to run {} for {}: {e}", dxc.display(), src.display()));
        assert!(
            status.success(),
            "dxc failed compiling no-RT shadow shader {}",
            Path::new(&src).display()
        );
    }
}

fn main() {
    println!("cargo:rerun-if-changed=build.rs");
    println!("cargo:rerun-if-changed=d3d12ma");
    println!("cargo:rerun-if-changed=src/shader_cache.rs");
    println!("cargo:rerun-if-changed=../larp-shader/src_hash.rs");
    let root = std::path::PathBuf::from(std::env::var("CARGO_MANIFEST_DIR").expect("CARGO_MANIFEST_DIR"));
    let digest = src_hash::digest(&root, &[std::path::PathBuf::from("src/shader_cache.rs")])
        .expect("src/shader_cache.rs read");
    println!("cargo:rustc-env=LARP_SHADER_CACHE_SOURCE={digest}");
    // The translation manifest verifies another shader_cache.rs: the shader
    // cache keys on the sources then (`shader_cache::keyed_by`).
    println!("cargo:rerun-if-changed=../larp-shader/translation-manifest.txt");
    let manifest = std::fs::read_to_string(root.join("../larp-shader/translation-manifest.txt")).unwrap_or_default();
    if manifest.lines().find_map(|l| l.strip_prefix("cache_source ")).map(str::trim) != Some(digest.as_str()) {
        println!(
            "cargo:warning=larp-gpu: the translation manifest is not for this shader_cache.rs; the shader cache keys on \
             the sources (run the check tool, shader_manifest, before a release)"
        );
    }
    // The build the F9 panel names (`overlay/perf.rs`), so a bug report can say
    // which build it saw: the tag the checkout is at, with -dirty for local
    // changes (`git describe`); LARP_RELEASE_VERSION for a build whose sources
    // have no git (a release zip); and nothing, read as "source", otherwise.
    // A rebuild picks up a new tag: cargo watches .git/HEAD, not the tags.
    println!("cargo:rerun-if-changed=../../.git/HEAD");
    println!("cargo:rerun-if-env-changed=LARP_RELEASE_VERSION");
    let version = std::env::var("LARP_RELEASE_VERSION")
        .ok()
        .map(|v| v.trim().to_owned())
        .filter(|v| !v.is_empty())
        .or_else(|| {
            let out = std::process::Command::new("git")
                .args(["describe", "--tags", "--always", "--dirty"])
                .current_dir(&root)
                .output()
                .ok()?;
            (out.status.success())
                .then(|| String::from_utf8_lossy(&out.stdout).trim().to_owned())
                .filter(|v| !v.is_empty())
        });
    if let Some(version) = version {
        println!("cargo:rustc-env=LARP_VERSION={version}");
    }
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
    cc::Build::new()
        .file("d3d12ma/seh_guard.c")
        .warnings(false)
        .compile("larp_seh_guard");
}
