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


# ---------------------------------------------------------------- the shots you have, cut to another song

REFIT_SKIP = 0.6        # a quick cut jumps this far forward inside its shot
REFIT_MIN = 0.4         # no shot is made shorter than this when one is split to make room


def refit(segments: list[dict], clips: dict[int, dict], track: dict, offset: float | None = None) -> dict:
    """The same shots, in the same order, retimed onto another song.

    The video keeps its length (or the song's, when that is shorter). Cuts are made from the song itself at the
    level (calm, balanced, lively) whose number of shots is nearest to the number you have, so little has to be
    bent: where the song asks for fewer, neighbouring short shots share one; where it asks for more, the longest
    are split on the half; only when that is not enough are the weakest unpinned shots left out. A run of quick
    cuts is one video shot jumping forward (a photo simply holds through it), and the held shot after it stays long.
    Returns {"segments", "offset", "total", "level", "notes"}; nothing is saved."""
    from . import story
    segs = [dict(s) for s in segments if s.get("clip_id") in clips]
    if not segs:
        raise ValueError("There are no shots to cut to the song")
    total = sum(float(s.get("length") or 0) for s in segs)
    dur = float(track.get("duration") or 0)
    if dur > 5:
        total = min(total, dur)
    if offset is None:
        offset = story.best_part(track, total, story.song_uses().get(track["id"]))
    offset = max(0.0, min(float(offset), max(0.0, dur - total))) if dur else 0.0

    def units_for(level: str) -> list[dict]:
        got = generate(track, offset, offset + total, level, 0)
        marks = sorted((round(c["t"] - offset, 3), c.get("kind")) for c in got["cuts"] if 0.25 < c["t"] - offset < total - 0.25)
        edges = [(0.0, None)] + marks + [(round(total, 3), None)]
        out: list[dict] = []
        for (a, kind), (b, _) in zip(edges, edges[1:]):
            if kind == "jump" and out:
                out[-1]["pieces"].append((a, b))
            else:
                out.append({"pieces": [(a, b)], "hold": kind == "hold"})
        return out

    n = len(segs)
    tried = {lv: units_for(lv) for lv in LEVELS}
    level = min(LEVELS, key=lambda lv: (abs(len(tried[lv]) - n), lv != "balanced"))
    units = tried[level]
    span = lambda u: u["pieces"][-1][1] - u["pieces"][0][0]  # noqa: E731
    merged = split = 0
    while len(units) > n and len(units) > 1:        # the song asks for fewer shots than there are cuts: short neighbours share
        k = min(range(len(units)), key=lambda i: (units[i]["hold"], span(units[i])))
        j = k - 1 if k and (k == len(units) - 1 or span(units[k - 1]) <= span(units[k + 1])) else k + 1
        a, b = sorted((k, j))
        units[a] = {"pieces": [(units[a]["pieces"][0][0], units[b]["pieces"][-1][1])], "hold": units[a]["hold"] or units[b]["hold"]}
        del units[b]
        merged += 1
    while len(units) < n:                           # more shots than the song has cuts: the longest is split on the half
        k = max(range(len(units)), key=lambda i: span(units[i]))
        if span(units[k]) < 2 * REFIT_MIN:
            break
        a, b = units[k]["pieces"][0][0], units[k]["pieces"][-1][1]
        mid = round((a + b) / 2, 3)
        units[k:k + 1] = [{"pieces": [(a, mid)], "hold": False}, {"pieces": [(mid, b)], "hold": units[k]["hold"]}]
        split += 1
    dropped = 0
    while len(segs) > len(units):                   # still too many: the weakest shot that is not pinned goes
        can = [i for i, s in enumerate(segs) if not s.get("pin") and 0 < i < len(segs) - 1] or [i for i, s in enumerate(segs) if not s.get("pin")] \
            or list(range(len(segs)))
        del segs[min(can, key=lambda i: (clips[segs[i]["clip_id"]].get("score") or 0, -i))]
        dropped += 1

    out, slowed, jumps = [], 0, 0
    for s, u in zip(segs, units):
        c = clips[s["clip_id"]]
        a, b = u["pieces"][0][0], u["pieces"][-1][1]
        base = {k: s.get(k) for k in ("clip_id", "words", "pin", "dip", "rise", "tone", "label") if s.get(k) is not None}
        if c.get("kind") != "video":
            out.append({**base, "start": 0.0, "length": round(b - a, 2), "speed": 1})
            continue
        sp = float(s.get("speed") or 1)
        long_ = float(c.get("duration") or 0) or (float(s.get("start") or 0) + (b - a) * sp)
        start = float(s.get("start") or 0)
        pieces = u["pieces"]
        need = (b - a) * sp + REFIT_SKIP * (len(pieces) - 1)
        if len(pieces) > 1 and need > long_:        # not enough film to jump through: it plays straight
            pieces, need = [(a, b)], (b - a) * sp
        if need > long_:                            # shorter than its place in the song: slowed to fill it
            sp = max(0.125, round(long_ / (b - a), 3))
            need = (b - a) * sp
            slowed += 1
        start = max(0.0, min(start, long_ - need))
        at = start
        for i, (x, y) in enumerate(pieces):
            seg = {**(base if i == 0 else {k: base[k] for k in ("clip_id", "label") if k in base}), "start": round(at, 2),
                   "length": round(y - x, 2), "speed": sp}
            if i:
                seg["jump"] = True
                jumps += 1
            out.append(seg)
            at += (y - x) * sp + REFIT_SKIP
    notes = [f"Cut to “{track.get('title') or 'the song'}” at {round(float(track.get('bpm') or 0))} BPM, {level}: {LEVEL_WORDS[level]}"]
    if jumps:
        notes.append(f"{jumps} quick cuts jump forward inside their shot, where the song builds")
    if merged:
        notes.append(f"{merged} places where the song wants one longer shot: two short cuts became one")
    if split:
        notes.append(f"{split} long stretches split on the half, so every shot has a place")
    if dropped:
        notes.append(f"{dropped} of the weakest shots left out: the song has no room for them at this length")
    if slowed:
        notes.append(f"{slowed} short clips slowed to fill their place")
    return {"segments": out, "offset": round(offset, 2), "total": round(sum(x["length"] for x in out), 2), "level": level, "notes": notes}
