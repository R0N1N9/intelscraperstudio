"""A cut generator: where the cuts of a video fall on a song, from the song's own shape, at a chosen level of
musicality. Rule-based: the same song, level and variation always give the same cuts.

The song is read as parts (quiet opening, groove, drop, breakdown; see shape.py). Each part is cut to a pattern of
shot lengths in beats. Quick cuts are always answered by a longer shot: a pattern never ends a run of one-beat shots
without a hold, and the two beats before a drop become a burst of half-beat cuts, with the shot the drop lands on
held four beats."""
from __future__ import annotations

import random

from . import shape

LEVELS = ("calm", "balanced", "lively")
LEVEL_WORDS = {"calm": "long holds, a cut on each phrase", "balanced": "cuts on the bar, quick cuts into each drop",
               "lively": "cuts on the beat, quick cuts into every change"}
# Shot lengths in beats, by level and by what the song is doing. One pattern is chosen for each part; it repeats
# through the part. A different variation chooses differently.
PATTERNS = {
    "calm": {"intro": [[16], [8]], "groove": [[8], [8, 4, 4]], "drop": [[4], [8, 4, 4]], "breakdown": [[8], [16]]},
    "balanced": {"intro": [[8], [8, 4, 4]], "groove": [[4], [4, 4, 2, 2, 4], [4, 2, 2]],
                 "drop": [[4, 4, 2, 2], [2, 2, 4], [4, 2, 2, 4, 4]], "breakdown": [[8], [8, 4, 4]]},
    "lively": {"intro": [[4], [8, 4]], "groove": [[2, 2, 4], [4, 2, 2], [2, 2, 2, 2, 4]],
               "drop": [[2, 2, 1, 1, 2], [1, 1, 2, 4], [2, 1, 1, 4]], "breakdown": [[4], [8, 4]]},
}
BURST_BEATS = 2     # the beats before a big moment that become quick cuts
HOLD_BEATS = 4      # the shot that answers them
MIN_GAP = 0.2       # seconds: no two cuts closer than this


def _time(beats: list[float], pos: float) -> float:
    i = int(pos)
    period = (beats[-1] - beats[0]) / max(1, len(beats) - 1)
    t = beats[i] if i < len(beats) else beats[-1] + (i - len(beats) + 1) * period
    nxt = beats[i + 1] if i + 1 < len(beats) else t + period
    return t + (pos - i) * (nxt - t)


def generate(track: dict, a: float = 0.0, b: float | None = None, level: str = "balanced", variation: int = 0,
             look: bool = True) -> dict:
    """Cuts for the stretch of a song from `a` to `b` seconds: {"cuts": [{"t": seconds into the song, "kind"}], ...}.
    `kind` is None for an ordinary cut, "jump" for a quick cut (the same shot jumped forward, or the next photo of a
    run) and "hold" for the longer shot that answers a run of quick cuts."""
    if level not in LEVELS:
        raise ValueError(f"The level is one of {', '.join(LEVELS)}")
    song = shape.of_track(track, look)
    beats = song["beats"]
    n = len(beats)
    if n < 8:
        return {"cuts": [], "level": level, "variation": variation, "parts": [], "bursts": 0}
    period = (beats[-1] - beats[0]) / (n - 1)
    step = 0.5 if period / 2 >= MIN_GAP else 1.0       # a very fast song: quick cuts on the beat, not the half-beat
    parts = shape.parts(song, n)
    rng = random.Random(f"{track.get('id')}:{level}:{int(variation)}")
    marks: list[tuple[float, str | None]] = []
    held, bursts = False, 0
    for pi, p in enumerate(parts):
        nxt = parts[pi + 1] if pi + 1 < len(parts) else None
        into = bool(nxt) and (nxt["kind"] == "drop" or (level == "lively" and nxt["kind"] == "groove" and p["kind"] in ("intro", "breakdown")))
        burst = level != "calm" and into and p["b"] - p["a"] >= BURST_BEATS + 4
        end = p["b"] - (BURST_BEATS if burst else 0)
        pattern = rng.choice(PATTERNS[level][p["kind"]])
        at, i = float(p["a"]), 0
        while at < end:
            first = at == p["a"]
            size = HOLD_BEATS if first and held else pattern[i % len(pattern)]
            left = end - at
            if size >= left or left - size < 2:
                size = left                 # the last shot of a part takes what is left: never a sliver
            marks.append((at, "hold" if first and held else None))
            at += size
            i += not (first and held)
        held = False
        if burst:
            k = float(end)
            while k < p["b"] - 1e-9:
                marks.append((k, "jump"))
                k += step
            held = True
            bursts += 1
    lo, hi = float(a or 0.0), float(b) if b else float(track.get("duration") or beats[-1])
    cuts: list[dict] = []
    for pos, kind in sorted(marks):
        t = _time(beats, pos)
        if lo + 0.5 < t < hi - 0.5 and (not cuts or t - cuts[-1]["t"] >= MIN_GAP):
            cuts.append({"t": round(t, 3), "kind": kind})
    return {"cuts": cuts, "level": level, "variation": int(variation), "bursts": sum(1 for c, d in zip(cuts, cuts[1:]) if c["kind"] != "jump" and d["kind"] == "jump"),
            "parts": [{"kind": p["kind"], "start": round(_time(beats, p["a"]), 2), "end": round(_time(beats, p["b"]), 2)} for p in parts],
            "bpm": round(60.0 / period, 1)}
