#!/usr/bin/env python3
"""PengVIn-style benchmark report and TSV A/B ledger for freaky-larp play.log.

Parses `play.log` (including `LARP_CARD_TIMES=1` GPU frame accounting when
present), filters out menu/loading windows (`draws/frame < min_draws`), prints
a compact summary, and optionally records the run in a TSV ledger outside the
repo for side-by-side A/B comparisons.
"""

from __future__ import annotations

import argparse
import os
import re
import statistics
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

RE_TS = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)")
RE_PRESENTS = re.compile(
    r"times between presents over (\d+) frames: "
    r"shortest ([0-9.]+) ms, median ([0-9.]+), 95th percentile ([0-9.]+), "
    r"99th ([0-9.]+), longest ([0-9.]+); "
    r"change from one to the next: median ([0-9.]+) ms, "
    r"95th percentile ([0-9.]+), largest ([0-9.]+)"
)
RE_FPS = re.compile(
    r"([0-9.]+) fps, ([0-9.]+) ms/frame \(([0-9.]+) ms preparing:.*?\), "
    r"(\d+) draws/frame; dropped per frame: (\d+) without a host pipeline "
    r"\((\d+) being made\), (\d+) indirect executions; "
    r"the card about (\d+)% busy"
)
RE_VRAM = re.compile(
    r"the card's own in use (\d+) MB of a budget of (\d+) MB, "
    r"the PC's shared with the card in use (\d+) MB of (\d+) MB"
)
RE_CARDZONES = re.compile(
    r"the card's time by what ran \(LARP_CARD_TIMES\), per frame over (\d+) frames: "
    r"graphics queue ([0-9.]+) ms in \d+ kinds, compute queue ([0-9.]+) ms in \d+ kinds, "
    r".*?; the heaviest as ms a frame \(stretches a frame, the longest stretch in ms\): (.*)"
)
RE_COPYQ = re.compile(
    r"the copy queue per frame: copies sent \(MB\) of the fed graphics heap "
    r"([0-9.]+) \(([0-9.]+)\), of buffer objects ([0-9.]+) \(([0-9.]+)\), "
    r"of taken buffers ([0-9.]+) \(([0-9.]+)\), of pieces ([0-9.]+) \(([0-9.]+)\); "
    r"([0-9.]+) lists, ([0-9.]+) fence signals; "
    r"host submissions put behind it ([0-9.]+), of them ([0-9.]+) it had not reached"
)
RE_PIPELINES = re.compile(
    r"pipelines: every queued one is made.*?"
    r"created_without_blob=(\d+).*?manifest_skipped=(\d+)"
)
RE_SUBRENDER = re.compile(r"recording threads: (\d+).*?(async compute off)?$")
RE_LAUNCH = re.compile(r"^launch\s+(.*)$")
RE_ZONE_ENTRY = re.compile(r"^([^;]+?)\s+([0-9.]+)\s+\(([0-9.]+),\s*([0-9.]+)\)$")
RE_JITTER = re.compile(
    r"jitter breakdown: present_call med ([0-9.]+) ms, p95 ([0-9.]+), max ([0-9.]+)"
)
RE_PREP_SPIKE = re.compile(
    r"prep spike: ([0-9.]+) ms \(run_def=([0-9.]+), prelude=([0-9.]+), flush=[0-9.]+, snap=[0-9.]+, "
    r"tex=[0-9.]+ \[mips=([0-9.]+), drain=([0-9.]+), due=([0-9.]+), open=([0-9.]+)\], "
    r"small=([0-9.]+)(?: \[gather=([0-9.]+), sparse=([0-9.]+), copy_q=([0-9.]+), own=([0-9.]+)\])?"
)


@dataclass
class Window:
    frames: int = 0
    fps: float = 0.0
    ms_frame: float = 0.0
    prep_ms: float = 0.0
    draws: int = 0
    dropped_pso: int = 0
    gpu_busy: int = 0
    median_ms: float = 0.0
    p95_ms: float = 0.0
    p99_ms: float = 0.0
    longest_ms: float = 0.0
    delta_med_ms: float = 0.0
    delta_p95_ms: float = 0.0
    delta_max_ms: float = 0.0
    vram_mb: int = 0
    vram_budget_mb: int = 0
    shared_mb: int = 0
    gfx_ms: float | None = None
    cmp_ms: float | None = None
    zones: dict[str, tuple[float, float]] = field(default_factory=dict)
    copy_bufobj_mb: float | None = None
    copy_taken_mb: float | None = None
    copy_pieces_mb: float | None = None
    copy_lists: float | None = None
    copy_waits_missed: float | None = None
    pcall_med_ms: float | None = None
    pcall_p95_ms: float | None = None
    pcall_max_ms: float | None = None
    prep_spikes: list[dict[str, float]] = field(default_factory=list)
    ts_epoch: float | None = None


@dataclass
class Summary:
    windows: int
    total_frames: int
    avg_fps: float
    med_ms: float
    p95_ms: float
    p99_ms: float
    low_1_fps: float
    low_01_fps: float
    delta_med_ms: float
    delta_p95_ms: float
    delta_max_ms: float
    longest_max_ms: float
    spikes_gt_60ms: int
    spikes_gt_100ms: int
    prep_ms: float
    draws: float
    gpu_busy: float
    vram_avg_mb: float
    vram_start_mb: int
    vram_end_mb: int
    vram_peak_mb: int
    vram_slope_mb_min: float
    vram_budget_mb: int
    shared_peak_mb: int
    shared_drift_mb: int
    gfx_ms: float | None
    cmp_ms: float | None
    between_ms: float | None
    between_lists_ms: float | None
    between_lists_n: float | None
    after_copyback_ms: float | None
    wait_copyq_ms: float | None
    after_present_ms: float | None
    not_sent_ms: float | None
    fsr_ms: float | None
    rt_build_ms: float | None
    copy_mb_frame: float | None
    copy_waits_frame: float | None
    pso_compiled: int
    pso_skipped: int
    subrender_workers: str
    launch_flags: dict[str, str]
    pcall_med_ms: float | None = None
    pcall_p95_ms: float | None = None
    pcall_max_ms: float | None = None
    prep_spike_count: int = 0
    prep_spike_max_ms: float = 0.0
    prep_spike_top: list[tuple[str, int, float]] = field(default_factory=list)
    cpu_avg: float | None = None
    cpu_p95: float | None = None
    cpu_max: float | None = None
    gpu_avg: float | None = None
    gpu_p95: float | None = None
    gpu_max: float | None = None
    top_threads: list[tuple[str, float, int]] = field(default_factory=list)


def parse_log(path: Path, min_draws: int) -> Summary:
    windows: list[Window] = []
    cur: Window | None = None
    pending_spikes: list[dict[str, float]] = []
    last_copy: tuple[float, float, float, float, float] | None = None
    pso_compiled = 0
    pso_skipped = 0
    subrender = "5 (native)"
    launch_flags: dict[str, str] = {}

    with path.open("r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            line = raw.rstrip("\r\n")
            if m := RE_LAUNCH.match(line):
                for tok in m.group(1).split():
                    if "=" in tok and tok.startswith("LARP_"):
                        k, v = tok.split("=", 1)
                        launch_flags[k] = v
                continue
            if m := RE_SUBRENDER.search(line):
                subrender = f"{m.group(1)} ({'async off' if m.group(2) else 'async on'})"
                continue
            if m := RE_PIPELINES.search(line):
                pso_compiled = int(m.group(1))
                pso_skipped = int(m.group(2))
                continue
            if m := RE_COPYQ.search(line):
                last_copy = (
                    float(m.group(4)),  # buffer objects MB
                    float(m.group(6)),  # taken buffers MB
                    float(m.group(8)),  # pieces MB
                    float(m.group(9)),  # lists
                    float(m.group(12)), # waits not reached
                )
                continue
            if m := RE_PREP_SPIKE.search(line):
                sp = {
                    "total": float(m.group(1)),
                    "run_def": float(m.group(2)),
                    "prelude": float(m.group(3)),
                    "mips": float(m.group(4)),
                    "drain": float(m.group(5)),
                    "due": float(m.group(6)),
                    "open": float(m.group(7)),
                    "small": float(m.group(8)),
                }
                if m.group(9) is not None:
                    sp["gather"] = float(m.group(9))
                    sp["sparse"] = float(m.group(10))
                    sp["copy_q"] = float(m.group(11))
                    sp["own"] = float(m.group(12))
                pending_spikes.append(sp)
                continue
            if m := RE_PRESENTS.search(line):
                ts_epoch: float | None = None
                if tm := RE_TS.search(line):
                    try:
                        ts_epoch = datetime.fromisoformat(tm.group(1).replace("Z", "+00:00")).timestamp()
                    except ValueError:
                        ts_epoch = None
                cur = Window(
                    frames=int(m.group(1)),
                    median_ms=float(m.group(3)),
                    p95_ms=float(m.group(4)),
                    p99_ms=float(m.group(5)),
                    longest_ms=float(m.group(6)),
                    delta_med_ms=float(m.group(7)),
                    delta_p95_ms=float(m.group(8)),
                    delta_max_ms=float(m.group(9)),
                    prep_spikes=pending_spikes,
                    ts_epoch=ts_epoch,
                )
                pending_spikes = []
                if last_copy is not None:
                    (
                        cur.copy_bufobj_mb,
                        cur.copy_taken_mb,
                        cur.copy_pieces_mb,
                        cur.copy_lists,
                        cur.copy_waits_missed,
                    ) = last_copy
                windows.append(cur)
                continue
            if cur is None:
                continue
            if m := RE_JITTER.search(line):
                cur.pcall_med_ms = float(m.group(1))
                cur.pcall_p95_ms = float(m.group(2))
                cur.pcall_max_ms = float(m.group(3))
                continue
            if m := RE_FPS.search(line):
                cur.fps = float(m.group(1))
                cur.ms_frame = float(m.group(2))
                cur.prep_ms = float(m.group(3))
                cur.draws = int(m.group(4))
                cur.dropped_pso = int(m.group(5))
                cur.gpu_busy = int(m.group(8))
                continue
            if m := RE_VRAM.search(line):
                cur.vram_mb = int(m.group(1))
                cur.vram_budget_mb = int(m.group(2))
                cur.shared_mb = int(m.group(3))
                continue
            if m := RE_CARDZONES.search(line):
                cur.gfx_ms = float(m.group(2))
                cur.cmp_ms = float(m.group(3))
                rest = m.group(4).split("; the draws of all pipelines", 1)[0]
                for part in rest.split("; "):
                    zm = RE_ZONE_ENTRY.match(part.strip())
                    if zm:
                        cur.zones[zm.group(1).strip()] = (
                            float(zm.group(2)),
                            float(zm.group(3)),
                        )

    ingame = [w for w in windows if w.draws >= min_draws and w.frames > 0]
    if not ingame:
        raise SystemExit(
            f"No in-game windows with draws/frame >= {min_draws} found in {path} "
            f"(saw {len(windows)} total windows)."
        )

    total_frames = sum(w.frames for w in ingame)
    total_ms = sum(w.frames * w.ms_frame for w in ingame)
    avg_fps = (total_frames * 1000.0 / total_ms) if total_ms > 0 else 0.0

    def wavg(vals: list[tuple[int, float]]) -> float | None:
        if not vals:
            return None
        n = sum(f for f, _ in vals)
        return sum(f * v for f, v in vals) / n if n > 0 else None

    def zone_avg(name: str, idx: int = 0) -> float | None:
        return wavg([(w.frames, w.zones[name][idx]) for w in ingame if name in w.zones])

    cz = [w for w in ingame if w.gfx_ms is not None]
    cq = [w for w in ingame if w.copy_bufobj_mb is not None]

    vram_start = ingame[0].vram_mb
    vram_end = ingame[-1].vram_mb
    shared_drift = ingame[-1].shared_mb - ingame[0].shared_mb
    duration_min = max((total_ms / 1000.0) / 60.0, 1e-6)
    vram_slope = (vram_end - vram_start) / duration_min

    med_ms = statistics.median(w.median_ms for w in ingame)
    p95_ms = statistics.median(w.p95_ms for w in ingame)
    p99_ms = statistics.median(w.p99_ms for w in ingame)
    # 1% low from median 99th-percentile frametime; 0.1% low from 95th-percentile
    # of per-window longest frametimes (each window is ~120-150 frames, so its
    # max is ~99.3rd percentile and top-of-windows approximates 99.9th).
    longest_sorted = sorted(w.longest_ms for w in ingame)
    p999_idx = min(len(longest_sorted) - 1, int(0.95 * (len(longest_sorted) - 1)))
    p999_ms = longest_sorted[p999_idx]
    low_1_fps = (1000.0 / p99_ms) if p99_ms > 0 else 0.0
    low_01_fps = (1000.0 / p999_ms) if p999_ms > 0 else 0.0

    pcalls = [w for w in ingame if w.pcall_med_ms is not None]
    all_spikes = [sp for w in ingame for sp in w.prep_spikes]
    culprit_counts: dict[str, list[float]] = {}
    for sp in all_spikes:
        keys = ["mips", "drain", "due", "open", "run_def", "prelude"]
        if "copy_q" in sp:
            keys += ["gather", "sparse", "copy_q", "own"]
        else:
            keys.append("small")
        top_k = max(keys, key=lambda k: sp.get(k, 0.0))
        culprit_counts.setdefault(top_k, []).append(sp.get(top_k, 0.0))
    prep_spike_top = sorted(
        [(k, len(v), max(v)) for k, v in culprit_counts.items()],
        key=lambda x: (-x[1], -x[2]),
    )[:4]

    cpu_vals: list[float] = []
    gpu_vals: list[float] = []
    sysmon_path = path.with_suffix(".sysmon.tsv")
    ts_list = [w.ts_epoch for w in ingame if w.ts_epoch is not None]
    if sysmon_path.exists() and ts_list:
        t0, t1 = min(ts_list) - 5.0, max(ts_list)
        try:
            for ln in sysmon_path.read_text(encoding="utf-8", errors="replace").splitlines()[1:]:
                parts = ln.split("\t")
                if len(parts) < 3:
                    continue
                ep = float(parts[0])
                if t0 <= ep <= t1:
                    cpu_vals.append(float(parts[1]))
                    if parts[2] != "-":
                        gpu_vals.append(float(parts[2]))
        except Exception:
            pass

    def pct(vals: list[float], p: float) -> float | None:
        if not vals:
            return None
        sv = sorted(vals)
        return sv[min(len(sv) - 1, int(p * (len(sv) - 1)))]

    top_threads: list[tuple[str, float, int]] = []
    threads_path = path.with_suffix(".threads.tsv")
    if threads_path.exists() and ts_list:
        t0, t1 = min(ts_list) - 5.0, max(ts_list)
        by_ep: dict[int, dict[str, tuple[float, int]]] = {}
        try:
            for ln in threads_path.read_text(encoding="utf-8", errors="replace").splitlines()[1:]:
                parts = ln.split("\t")
                if len(parts) < 3:
                    continue
                ep = int(float(parts[0]))
                if t0 <= ep <= t1:
                    pcpu = float(parts[1])
                    # Group numbered worker pools (e.g. larp-list-0 -> larp-list-*)
                    comm = re.sub(r"-\d+$", "-*", parts[2].strip())
                    cur_s, cur_n = by_ep.setdefault(ep, {}).get(comm, (0.0, 0))
                    by_ep[ep][comm] = (cur_s + pcpu, cur_n + 1)
        except Exception:
            pass
        if by_ep:
            n_eps = len(by_ep)
            totals: dict[str, tuple[float, int]] = {}
            for ep_map in by_ep.values():
                for comm, (s_cpu, cnt) in ep_map.items():
                    ps, pn = totals.get(comm, (0.0, 0))
                    totals[comm] = (ps + s_cpu, max(pn, cnt))
            top_threads = sorted(
                [(c, s_cpu / n_eps, cnt) for c, (s_cpu, cnt) in totals.items()],
                key=lambda x: -x[1],
            )[:6]

    return Summary(
        windows=len(ingame),
        total_frames=total_frames,
        avg_fps=avg_fps,
        med_ms=med_ms,
        p95_ms=p95_ms,
        p99_ms=p99_ms,
        low_1_fps=low_1_fps,
        low_01_fps=low_01_fps,
        delta_med_ms=statistics.median(w.delta_med_ms for w in ingame),
        delta_p95_ms=statistics.median(w.delta_p95_ms for w in ingame),
        delta_max_ms=max(w.delta_max_ms for w in ingame),
        longest_max_ms=max(w.longest_ms for w in ingame),
        spikes_gt_60ms=sum(1 for w in ingame if w.longest_ms > 60.0),
        spikes_gt_100ms=sum(1 for w in ingame if w.longest_ms > 100.0),
        prep_ms=wavg([(w.frames, w.prep_ms) for w in ingame]) or 0.0,
        draws=wavg([(w.frames, float(w.draws)) for w in ingame]) or 0.0,
        gpu_busy=wavg([(w.frames, float(w.gpu_busy)) for w in ingame]) or 0.0,
        vram_avg_mb=wavg([(w.frames, float(w.vram_mb)) for w in ingame]) or 0.0,
        vram_start_mb=vram_start,
        vram_end_mb=vram_end,
        vram_peak_mb=max(w.vram_mb for w in ingame),
        vram_slope_mb_min=vram_slope,
        vram_budget_mb=max(w.vram_budget_mb for w in ingame),
        shared_peak_mb=max(w.shared_mb for w in ingame),
        shared_drift_mb=shared_drift,
        gfx_ms=wavg([(w.frames, w.gfx_ms) for w in cz if w.gfx_ms is not None]),
        cmp_ms=wavg([(w.frames, w.cmp_ms) for w in cz if w.cmp_ms is not None]),
        between_ms=zone_avg("between lists"),
        between_lists_ms=zone_avg("between lists: lists of one submission", 0),
        between_lists_n=zone_avg("between lists: lists of one submission", 1),
        after_copyback_ms=zone_avg("between lists: a list the queue had and not begun, after layer: copies back behind the lists"),
        wait_copyq_ms=zone_avg("between lists: a submission sent and not begun, behind a wait for the copy queue"),
        after_present_ms=zone_avg("between lists: a list the queue had and not begun, after layer: the present's copy"),
        not_sent_ms=zone_avg("between lists: a submission not yet sent"),
        fsr_ms=zone_avg("layer: FSR upscaling"),
        rt_build_ms=zone_avg("layer: ray-tracing structure builds"),
        copy_mb_frame=wavg([
            (w.frames, (w.copy_bufobj_mb or 0.0) + (w.copy_taken_mb or 0.0) + (w.copy_pieces_mb or 0.0))
            for w in cq
        ]),
        copy_waits_frame=wavg([(w.frames, w.copy_waits_missed or 0.0) for w in cq]),
        pso_compiled=pso_compiled,
        pso_skipped=pso_skipped,
        subrender_workers=subrender,
        launch_flags=launch_flags,
        pcall_med_ms=statistics.median(w.pcall_med_ms for w in pcalls if w.pcall_med_ms is not None) if pcalls else None,
        pcall_p95_ms=statistics.median(w.pcall_p95_ms for w in pcalls if w.pcall_p95_ms is not None) if pcalls else None,
        pcall_max_ms=max((w.pcall_max_ms for w in pcalls if w.pcall_max_ms is not None), default=None),
        prep_spike_count=len(all_spikes),
        prep_spike_max_ms=max((sp["total"] for sp in all_spikes), default=0.0),
        prep_spike_top=prep_spike_top,
        cpu_avg=(sum(cpu_vals) / len(cpu_vals)) if cpu_vals else None,
        cpu_p95=pct(cpu_vals, 0.95),
        cpu_max=max(cpu_vals) if cpu_vals else None,
        gpu_avg=(sum(gpu_vals) / len(gpu_vals)) if gpu_vals else None,
        gpu_p95=pct(gpu_vals, 0.95),
        gpu_max=max(gpu_vals) if gpu_vals else None,
        top_threads=top_threads,
    )


def git_rev() -> str:
    try:
        r = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=Path(__file__).resolve().parent.parent,
            capture_output=True,
            text=True,
            check=True,
        )
        return r.stdout.strip()
    except Exception:
        return "unknown"


LEDGER_COLS = [
    "timestamp",
    "commit",
    "label",
    "frames",
    "avg_fps",
    "med_ms",
    "p95_ms",
    "p99_ms",
    "delta_med",
    "prep_ms",
    "gpu_busy",
    "vram_peak_mb",
    "gfx_ms",
    "cmp_ms",
    "between_ms",
    "copyback_wait_ms",
    "copyq_wait_ms",
    "subrender",
]


def fmt_opt(v: float | None, spec: str = ".2f") -> str:
    return "-" if v is None else format(v, spec)


def append_ledger(ledger: Path, label: str, rev: str, s: Summary) -> dict[str, str] | None:
    prev: dict[str, str] | None = None
    if ledger.exists():
        lines = [ln for ln in ledger.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if len(lines) >= 2:
            hdr = lines[0].split("\t")
            last = lines[-1].split("\t")
            prev = dict(zip(hdr, last))
    else:
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text("\t".join(LEDGER_COLS) + "\n", encoding="utf-8")

    row = [
        datetime.now().strftime("%Y-%m-%d %H:%M"),
        rev,
        label,
        str(s.total_frames),
        f"{s.avg_fps:.2f}",
        f"{s.med_ms:.2f}",
        f"{s.p95_ms:.2f}",
        f"{s.p99_ms:.2f}",
        f"{s.delta_med_ms:.2f}",
        f"{s.prep_ms:.2f}",
        f"{s.gpu_busy:.0f}",
        str(s.vram_peak_mb),
        fmt_opt(s.gfx_ms),
        fmt_opt(s.cmp_ms),
        fmt_opt(s.between_ms),
        fmt_opt(s.after_copyback_ms),
        fmt_opt(s.wait_copyq_ms),
        s.subrender_workers,
    ]
    with ledger.open("a", encoding="utf-8") as f:
        f.write("\t".join(row) + "\n")
    return prev


def print_history(ledger: Path, count: int) -> None:
    if not ledger.exists():
        print(f"No ledger yet at {ledger}")
        return
    lines = [ln.split("\t") for ln in ledger.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if len(lines) < 2:
        print("Ledger is empty.")
        return
    hdr, rows = lines[0], lines[1:][-count:]
    show = ["timestamp", "commit", "label", "avg_fps", "med_ms", "p99_ms", "vram_peak_mb", "gfx_ms", "cmp_ms", "between_ms"]
    idxs = [hdr.index(c) for c in show if c in hdr]
    table = [[hdr[i] for i in idxs]] + [[r[i] if i < len(r) else "-" for i in idxs] for r in rows]
    widths = [max(len(row[c]) for row in table) for c in range(len(idxs))]
    for r_i, row in enumerate(table):
        print("  ".join(val.ljust(widths[c]) for c, val in enumerate(row)))
        if r_i == 0:
            print("  ".join("-" * w for w in widths))


def default_log() -> Path:
    if p := os.environ.get("LARP_LINUX_LOG"):
        return Path(p)
    if h := os.environ.get("LARP_HOME"):
        return Path(h) / "play.log"
    return Path.home() / ".local/share/larp/play.log"


def default_ledger(log_path: Path) -> Path:
    return log_path.parent / "bench-ledger.tsv"


def main() -> int:
    ap = argparse.ArgumentParser(description="Benchmark report and A/B ledger for freaky-larp play.log")
    ap.add_argument("log", nargs="?", type=Path, default=None, help="Path to play.log")
    ap.add_argument("--label", "-l", default=None, help="Record run into TSV ledger under this label")
    ap.add_argument("--ledger", type=Path, default=None, help="Path to TSV ledger (default: <log_dir>/bench-ledger.tsv)")
    ap.add_argument("--min-draws", type=int, default=1000, help="Min draws/frame to count as in-game (default: 1000)")
    ap.add_argument("--history", type=int, nargs="?", const=10, default=None, help="Show last N runs from ledger")
    args = ap.parse_args()

    log_path = args.log or default_log()
    ledger_path = args.ledger or default_ledger(log_path)

    if args.history is not None:
        print_history(ledger_path, args.history)
        return 0

    if not log_path.exists():
        print(f"Log not found: {log_path}", file=sys.stderr)
        return 1

    s = parse_log(log_path, args.min_draws)
    rev = git_rev()
    res = s.launch_flags.get("LARP_RESOLUTION", "?")
    up = f"{s.launch_flags.get('LARP_UPSCALER', '?')}/{s.launch_flags.get('LARP_UPSCALER_SCALE', '?')}"
    fg = f"{s.launch_flags.get('LARP_FRAME_GENERATOR', '?')}:{s.launch_flags.get('LARP_FRAME_GENERATION', 'off')}"

    print(f"=== freaky-larp bench ({rev}) | {s.windows} in-game windows, {s.total_frames} frames ===")
    print(f"Config    : {res} | upscaler={up} | fg={fg} | subrender={s.subrender_workers}")
    print(f"PSOs      : compiled={s.pso_compiled}, manifest_skipped={s.pso_skipped}")
    print(
        f"FPS / ms  : {s.avg_fps:.2f} fps avg | 1% low {s.low_1_fps:.1f} fps | 0.1% low {s.low_01_fps:.1f} fps | "
        f"med {s.med_ms:.1f} ms | p95 {s.p95_ms:.1f} ms | p99 {s.p99_ms:.1f} ms"
    )
    print(
        f"Stutter   : delta med {s.delta_med_ms:.2f} ms | delta p95 {s.delta_p95_ms:.1f} ms | "
        f"delta max {s.delta_max_ms:.1f} ms | longest {s.longest_max_ms:.1f} ms | "
        f"windows >60ms={s.spikes_gt_60ms}/{s.windows}, >100ms={s.spikes_gt_100ms}/{s.windows}"
    )
    print(f"Workload  : {s.draws:.0f} draws/f | prep {s.prep_ms:.2f} ms | GPU busy {s.gpu_busy:.0f}%")
    if s.cpu_avg is not None:
        gpu_str = (
            f"GPU avg {s.gpu_avg:.0f}% (p95 {s.gpu_p95:.0f}%, max {s.gpu_max:.0f}%)"
            if s.gpu_avg is not None
            else "GPU n/a"
        )
        print(
            f"Hardware  : CPU avg {s.cpu_avg:.0f}% (p95 {s.cpu_p95:.0f}%, max {s.cpu_max:.0f}%) | {gpu_str}"
        )
    if s.top_threads:
        th_str = ", ".join(
            f"{c}({cnt}t:{cpu:.0f}%)" if cnt > 1 else f"{c}({cpu:.0f}%)"
            for c, cpu, cnt in s.top_threads
        )
        print(f"Top CPU   : {th_str}")
    if s.pcall_med_ms is not None:
        top_str = (
            ", ".join(f"{k}({n}x, max {mx:.1f}ms)" for k, n, mx in s.prep_spike_top)
            if s.prep_spike_top
            else "none"
        )
        print(
            f"Jitter    : present_call med {s.pcall_med_ms:.1f} ms | p95 {s.pcall_p95_ms:.1f} ms | "
            f"max {s.pcall_max_ms:.1f} ms | prep spikes >=10ms: {s.prep_spike_count} "
            f"(max {s.prep_spike_max_ms:.1f} ms: {top_str})"
        )
    print(
        f"VRAM/Leak : avg {s.vram_avg_mb:.0f} MB | peak {s.vram_peak_mb} MB / {s.vram_budget_mb} MB | "
        f"drift {s.vram_start_mb}->{s.vram_end_mb} MB ({s.vram_end_mb - s.vram_start_mb:+d} MB, "
        f"{s.vram_slope_mb_min:+.0f} MB/min) | shared peak {s.shared_peak_mb} MB ({s.shared_drift_mb:+d} MB)"
    )

    if s.gfx_ms is not None:
        print("--- GPU Frame Account (LARP_CARD_TIMES=1) ---")
        print(f"Queues    : graphics={s.gfx_ms:.2f} ms | compute={fmt_opt(s.cmp_ms)} ms")
        print(
            f"Bubbles   : between_lists={fmt_opt(s.between_ms)} ms "
            f"(same-sub={fmt_opt(s.between_lists_ms)} ms/{fmt_opt(s.between_lists_n, '.0f')} lists, "
            f"after_copyback={fmt_opt(s.after_copyback_ms)} ms, "
            f"copyq_wait={fmt_opt(s.wait_copyq_ms)} ms, "
            f"after_present={fmt_opt(s.after_present_ms)} ms, "
            f"not_sent={fmt_opt(s.not_sent_ms)} ms)"
        )
        print(f"Key passes: FSR_upscale={fmt_opt(s.fsr_ms)} ms | RT_builds={fmt_opt(s.rt_build_ms)} ms")

    if s.copy_mb_frame is not None:
        print(f"Copy queue: {s.copy_mb_frame:.2f} MB/frame | missed waits={fmt_opt(s.copy_waits_frame, '.1f')}/frame")

    if args.label:
        prev = append_ledger(ledger_path, args.label, rev, s)
        print(f"Ledger    : appended '{args.label}' -> {ledger_path}")
        if prev:
            try:
                pfps = float(prev["avg_fps"])
                dfps = s.avg_fps - pfps
                pct = (dfps / pfps * 100.0) if pfps > 0 else 0.0
                pvram = int(prev["vram_peak_mb"])
                print(
                    f"vs prev   : '{prev['label']}' ({prev['commit']}) -> "
                    f"{dfps:+.2f} fps ({pct:+.1f}%), "
                    f"med {s.med_ms - float(prev['med_ms']):+.2f} ms, "
                    f"VRAM {s.vram_peak_mb - pvram:+d} MB"
                )
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
