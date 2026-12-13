//! What a long frame stood for (every build).
//!
//! The frame line says that a frame was long, not why. The places that can
//! hold a frame up (a pipeline a draw waits for, a host copy made at its
//! first use, the wait for the card) note their time here, and a frame much
//! longer than those before it is said with what was noted in it. The noting
//! is a few relaxed additions where something slow has just been done
//! anyway.

use std::sync::atomic::{AtomicU64, Ordering::Relaxed};
use std::time::Instant;

/// What a thread of the title's spent time with in the layer.
#[derive(Clone, Copy)]
#[repr(usize)]
pub(crate) enum What {
    /// A draw or dispatch waited for its pipeline.
    Pipeline,
    /// A buffer object's host copy made at its first use (its bytes go up).
    Uploaded,
    /// Another title buffer's host copy made at its first use.
    Copied,
    /// A texture's host copy made at its first use.
    Texture,
    /// A submission waited for earlier ones to land.
    Card,
    /// A submission was prepared.
    Prepared,
    /// The swap chain's `Present`.
    Present,
}

const KINDS: usize = 7;
const NAMES: [&str; KINDS] = [
    "waiting for pipelines",
    "making copies of buffer objects",
    "making copies of other buffers",
    "making textures",
    "waiting for earlier submissions",
    "preparing submissions",
    "in Present",
];

/// Times, microseconds, the longest of them; since the last present.
static SPENT: [[AtomicU64; 3]; KINDS] = [const { [const { AtomicU64::new(0) }; 3] }; KINDS];

/// `us` microseconds went into `what`.
pub(crate) fn note(what: What, us: u64) {
    let s = &SPENT[what as usize];
    s[0].fetch_add(1, Relaxed);
    s[1].fetch_add(us, Relaxed);
    s[2].fetch_max(us, Relaxed);
}

/// [`note`] of the time since `started`.
pub(crate) fn since(what: What, started: Instant) {
    note(what, started.elapsed().as_micros() as u64);
}

/// The stages of a submission (`crate::submitzones::Place`, `Host::submit`'s), by their number.
const STAGES: usize = 17;
const STAGE_NAMES: [&str; STAGES] = [
    "the submission lock",
    "planning the card's order",
    "blocked on flights",
    "the sweep",
    "making what waits",
    "asking the write watch",
    "the lists' steps (copies, refreshes, fills)",
    "the lists' preludes",
    "flushing copies",
    "snapshots",
    "sending pieces",
    "sending textures",
    "sending small buffers",
    "the card's copies before",
    "execute and signal",
    "after the send",
    "a waited-for submission",
];

/// Time in each stage, microseconds, and the longest stay; since the last present.
static STAGE_SPENT: [[AtomicU64; 2]; STAGES] = [const { [const { AtomicU64::new(0) }; 2] }; STAGES];

thread_local! {
    /// The stage this thread's submission is in, and since when.
    static STAGE: std::cell::Cell<Option<(usize, Instant)>> = const { std::cell::Cell::new(None) };
}

/// This thread's submission goes on to stage `next` (`crate::submitzones::to`); the time in
/// the stage before is noted. "Preparing submissions" says that a submission took long, the
/// stages say what of it did.
pub(crate) fn stage(next: usize) {
    let now = Instant::now();
    if let Some((was, since)) = STAGE.replace((next < STAGES).then_some((next, now))) {
        let us = now.duration_since(since).as_micros() as u64;
        STAGE_SPENT[was][0].fetch_add(us, Relaxed);
        STAGE_SPENT[was][1].fetch_max(us, Relaxed);
    }
}

/// This thread's submission has ended: its last stage is noted.
pub(crate) fn stage_end() {
    stage(usize::MAX);
}

/// A frame at least this long, and twice the usual one, is said.
const LONG_US: u64 = 60_000;
/// Lines of a run at most.
const MOST: u64 = 600;

/// Whether a frame of `us` is said where `usual` is the usual one.
fn long(us: u64, usual: u64) -> bool {
    usual != 0 && us >= LONG_US && us >= usual * 2
}

/// The usual frame after one of `us`: follows slowly, and a long frame
/// counts as twice the usual one, so a hitch does not hide the next.
fn follow(usual: u64, us: u64) -> u64 {
    if usual == 0 { us } else { (usual * 15 + us.min(usual * 2)) / 16 }
}

/// A frame was presented `us` microseconds after the one before; of them the
/// card had `idle` with nothing of ours to run.
pub(crate) fn frame(us: u64, idle: u64) {
    static USUAL: AtomicU64 = AtomicU64::new(0);
    static SAID: AtomicU64 = AtomicU64::new(0);
    let spent = SPENT.each_ref().map(|s| s.each_ref().map(|n| n.swap(0, Relaxed)));
    let stages = STAGE_SPENT.each_ref().map(|s| s.each_ref().map(|n| n.swap(0, Relaxed)));
    let usual = USUAL.load(Relaxed);
    USUAL.store(follow(usual, us), Relaxed);
    if !long(us, usual) || SAID.fetch_add(1, Relaxed) >= MOST {
        return;
    }
    tracing::info!("{}{}", line(us, usual, idle, &spent), stage_text(&stages));
}

fn line(us: u64, usual: u64, idle: u64, spent: &[[u64; 3]; KINDS]) -> String {
    use std::fmt::Write;
    let ms = |us: u64| us as f64 / 1000.0;
    let mut text = format!(
        "long frame: {:.0} ms (usual {:.0}); the card had nothing to run for {:.0} ms of it",
        ms(us),
        ms(usual),
        ms(idle.min(us))
    );
    let mut kinds: Vec<usize> = (0..KINDS).filter(|&i| spent[i][1] >= 1000).collect();
    kinds.sort_by_key(|&i| std::cmp::Reverse(spent[i][1]));
    if kinds.is_empty() {
        text.push_str("; nothing of the layer's took 1 ms (the game's own work, its files, or another program)");
        return text;
    }
    text.push_str("; summed over the threads:");
    for (n, &i) in kinds.iter().enumerate() {
        let [times, all, longest] = spent[i];
        let comma = if n == 0 { "" } else { "," };
        let _ = write!(text, "{comma} {} {:.0} ms ({times} times, longest {:.0})", NAMES[i], ms(all), ms(longest));
    }
    text
}

/// The three stages of the frame's submissions that took longest, those of 1 ms and more.
fn stage_text(stages: &[[u64; 2]; STAGES]) -> String {
    use std::fmt::Write;
    let mut longest: Vec<usize> = (0..STAGES).filter(|&i| stages[i][0] >= 1000).collect();
    if longest.is_empty() {
        return String::new();
    }
    longest.sort_by_key(|&i| std::cmp::Reverse(stages[i][0]));
    let mut text = String::from("; of the submissions:");
    for (n, &i) in longest.iter().take(3).enumerate() {
        let comma = if n == 0 { "" } else { "," };
        let _ = write!(
            text,
            "{comma} {} {:.0} ms (longest {:.0})",
            STAGE_NAMES[i],
            stages[i][0] as f64 / 1000.0,
            stages[i][1] as f64 / 1000.0
        );
    }
    text
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_stages_are_said_longest_first_and_three_at_most() {
        let mut stages = [[0; 2]; STAGES];
        assert_eq!(stage_text(&stages), "");
        stages[6] = [50_000, 48_000];
        stages[5] = [9_000, 9_000];
        stages[14] = [2_000, 1_000];
        stages[9] = [1_500, 1_500];
        stages[0] = [900, 900];
        let text = stage_text(&stages);
        assert!(text.starts_with("; of the submissions: the lists' steps (copies, refreshes, fills) 50 ms (longest 48), asking"));
        assert!(text.contains("execute and signal 2 ms") && !text.contains("snapshots") && !text.contains("lock"));
    }

    #[test]
    fn a_frame_is_long_beside_the_usual_one() {
        assert!(!long(500_000, 0));
        assert!(!long(59_000, 16_000));
        assert!(!long(70_000, 40_000));
        assert!(long(70_000, 30_000));
    }

    #[test]
    fn a_hitch_moves_the_usual_frame_little() {
        let mut usual = follow(0, 30_000);
        assert_eq!(usual, 30_000);
        usual = follow(usual, 900_000);
        assert!(usual < 32_000);
        for _ in 0..200 {
            usual = follow(usual, 16_000);
        }
        assert!((15_900..17_000).contains(&usual));
    }

    #[test]
    fn the_line_names_the_largest_first() {
        let mut spent = [[0; 3]; KINDS];
        let none = line(100_000, 30_000, 80_000, &spent);
        assert!(none.contains("long frame: 100 ms (usual 30)") && none.contains("the game's own work"));
        spent[What::Pipeline as usize] = [2, 40_000, 30_000];
        spent[What::Texture as usize] = [5, 70_000, 20_000];
        spent[What::Present as usize] = [1, 300, 300];
        let text = line(100_000, 30_000, 80_000, &spent);
        assert!(text.find("making textures 70 ms (5 times, longest 20)") < text.find("waiting for pipelines 40 ms"));
        assert!(!text.contains("in Present"));
    }
}
