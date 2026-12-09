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
# "song": the song's own musicality. Every eight beats are measured against the rest of the same song and cut
# quicker the fuller they are. Shot lengths in beats by how full the phrase is (0 quiet .. 3 the top of a drop); a
# negative length is a quick cut inside the same shot. Two patterns for each, taken in turn, so no two phrases
# in a row are cut the same way.
SONG = "song"
SONG_PATTERNS = {0: [[8], [8]], 1: [[4, 4], [4, 2, 2]], 2: [[2, 2, 4], [2, 2, 2, 2]], 3: [[1, -1, 2, 4], [2, 1, -1, 4]]}
SONG_WORDS = {0: "long holds", 1: "a cut on the bar", 2: "a cut every two beats", 3: "cuts on the beat"}
SONG_FAST = 0.42    # seconds a beat: quicker than this (143 BPM and up), everything is cut one step slower
SONG_SLOW = 0.75    # slower than this (80 BPM and down), one step quicker
SONG_FLAT = 0.08    # a song whose phrases are all this close in loudness is cut by its parts alone
# "layers": the song's instruments and phrases. Every eight beats are cut by which layers are playing (the kick,
# snare and hats, the bass, voice and melody): held long and steady while the voice or a melody is alone, on the bar
# as the bass joins, every two beats once the drums are in and on the beat where they are busiest. Every place a
# layer comes in or drops out gets a cut of its own, drums come in on two quick cuts, and no pace runs longer than
# three phrases without a change.
LAYERS = "layers"
LAYERS_SAME = 3     # phrases in a row at one pace before the next is cut a step differently
BURST_BEATS = 2     # the beats before a big moment that become quick cuts
HOLD_BEATS = 4      # the shot that answers them
MIN_GAP = 0.2       # seconds: no two cuts closer than this


def _time(beats: list[float], pos: float) -> float:
    i = int(pos)
    period = (beats[-1] - beats[0]) / max(1, len(beats) - 1)
    t = beats[i] if i < len(beats) else beats[-1] + (i - len(beats) + 1) * period
    nxt = beats[i + 1] if i + 1 < len(beats) else t + period
    return t + (pos - i) * (nxt - t)


def _phrases(song: dict, parts: list[dict], period: float) -> tuple[dict[int, list[int]], str]:
    """How quick each eight beats of the song are cut, 0 (quiet) to 3 (the top of a drop), by the first beat of the
    phrase and for each part, and the same in words."""
    loud = [float(x) for x in song.get("loud") or []]
    cells = [(pi, a, p["kind"], (a - p["a"]) // 8) for pi, p in enumerate(parts) for a in range(p["a"], p["b"], 8)]
    mean = lambda a: sum(loud[a:a + 8]) / max(1, len(loud[a:a + 8])) if loud[a:a + 8] else 0.5  # noqa: E731
    ms = sorted(mean(a) for _, a, _, _ in cells) or [0.5]
    q = lambda f: ms[min(len(ms) - 1, int(f * len(ms)))]  # noqa: E731
    lo, hi = q(0.4), q(0.75)
    flat = hi - lo < SONG_FLAT
    shift = -1 if period < SONG_FAST else 1 if period > SONG_SLOW else 0
    out: dict[int, list[int]] = {}
    count = {0: 0, 1: 0, 2: 0, 3: 0}
    for pi, a, kind, k in cells:
        m = mean(a)
        t = (1 + k % 2) if flat else 0 if m <= lo else 1 if m <= hi else 2
        if kind == "breakdown":
            t = 0
        elif kind == "intro":
            t = min(t, 1)
        elif kind == "drop":
            t = 3 if k < 2 else max(t, 2)
        if t and shift:
            t = max(1, min(3, t + shift))
        out.setdefault(pi, []).append(t)
        count[t] += 1
    total = max(1, sum(count.values()))
    said = [f"{SONG_WORDS[t]} for {round(100 * count[t] / total)}%" for t in (3, 2, 1, 0) if count[t]]
    pace = "a fast song, so cut a step slower" if shift < 0 else "a slow song, so cut a step quicker" if shift > 0 else ""
    return out, ", ".join(said) + (f" ({pace})" if pace else "")


def _layer_phrases(song: dict, parts: list[dict], period: float, lay: dict, variation: int = 0) -> tuple[dict[int, list[int]], list[tuple[float, str | None]], str]:
    """How each eight beats are cut from the layers playing in them (0 long hold .. 3 on the beat), by part; the
    extra cuts where a layer comes in or drops out; and the same in words."""
    n = len(song["beats"])
    on = {name: [False] * n for name in shape.LAYER_WORDS}
    for name, runs in (lay.get("on") or {}).items():
        for x, y in runs:
            for i in range(max(0, x), min(n, y)):
                on[name][i] = True
    busy = [float(x) for x in lay.get("busy") or []] + [0.0] * n
    cells = [(pi, a, min(p["b"], a + 8), p["kind"], (a - p["a"]) // 8) for pi, p in enumerate(parts) for a in range(p["a"], p["b"], 8)]
    means = sorted(sum(busy[a:b]) / max(1, b - a) for _, a, b, _, _ in cells) or [0.0]
    hi = means[min(len(means) - 1, int(0.75 * len(means)))]
    shift = -1 if period < SONG_FAST else 1 if period > SONG_SLOW else 0
    out: dict[int, list[int]] = {}
    count = {0: 0, 1: 0, 2: 0, 3: 0}
    prev, same = None, int(variation) % LAYERS_SAME
    for pi, a, b, kind, k in cells:
        act = [name for name in on if sum(on[name][a:b]) * 2 >= b - a]
        beat = "kick" in act or "drums" in act
        if not act:
            t = 0
        elif not beat:
            t = 0 if len(act) == 1 else 1
        else:
            t = 3 if (sum(busy[a:b]) / max(1, b - a) >= hi and len(act) >= 3) or (kind == "drop" and k < 2) else 2
        if kind == "breakdown":
            t = min(t, 1)
        if t and shift:
            t = max(1, min(3, t + shift))
        same = same + 1 if t == prev else 1
        prev = t
        if same > LAYERS_SAME:          # the same pace too long: this phrase breathes, or picks up
            t = t - 1 if t >= 2 else t + 1
            same = 0
        out.setdefault(pi, []).append(t)
        count[t] += 1
    extra: dict[float, str | None] = {}
    changes = 0
    for name, runs in (lay.get("on") or {}).items():
        for x, y in runs:
            if 2 <= x < n - 2:
                extra.setdefault(float(x), None)
                changes += 1
                if name in ("kick", "drums"):       # the drums come in on two quick cuts
                    extra[float(x - 2)] = extra.get(float(x - 2)) or "jump"
                    extra[float(x - 1)] = "jump"
            if 2 <= y < n - 2:
                extra.setdefault(float(y), "hold" if name in ("kick", "drums") else None)       # the drums leave: the next shot is held
                changes += 1
    total = max(1, sum(count.values()))
    plays = [f"{shape.LAYER_WORDS[name]} for {round(100 * sum(on[name]) / max(1, n))}%" for name in ("melody", "bass", "kick", "drums") if any(on[name])]
    said = [f"{SONG_WORDS[t]} for {round(100 * count[t] / total)}%" for t in (3, 2, 1, 0) if count[t]]
    moves = (f"{changes} places where one comes in or drops out, each given a cut" if changes
             else "none of them comes in or drops out part-way, so the pace follows how busy the drums are")
    read = f"{', '.join(plays)} of the song; {moves}; " + ", ".join(said)
    return out, sorted(extra.items(), key=lambda kv: kv[0]), read


def generate(track: dict, a: float = 0.0, b: float | None = None, level: str = "balanced", variation: int = 0,
             look: bool = True) -> dict:
    """Cuts for the stretch of a song from `a` to `b` seconds: {"cuts": [{"t": seconds into the song, "kind"}], ...}.
    `kind` is None for an ordinary cut, "jump" for a quick cut (the same shot jumped forward, or the next photo of a
    run) and "hold" for the longer shot that answers a run of quick cuts."""
    if level not in (*LEVELS, SONG, LAYERS):
        raise ValueError(f"The level is one of {', '.join((*LEVELS, SONG, LAYERS))}")
    song = shape.of_track(track, look)
    beats = song["beats"]
    n = len(beats)
    if n < 8:
        return {"cuts": [], "level": level, "variation": variation, "parts": [], "bursts": 0, "read": ""}
    period = (beats[-1] - beats[0]) / (n - 1)
    step = 0.5 if period / 2 >= MIN_GAP else 1.0       # a very fast song: quick cuts on the beat, not the half-beat
    parts = shape.parts(song, n)
    rng = random.Random(f"{track.get('id')}:{level}:{int(variation)}")
    marks: list[tuple[float, str | None]] = []
    held, bursts = False, 0
    tiers, read = _phrases(song, parts, period) if level == SONG else ({}, "")
    extra: list[tuple[float, str | None]] = []
    if level == LAYERS:
        lay = shape.layers_of(track) if look else None
        if lay and lay.get("n") == n and any(lay.get("on", {}).values()):
            tiers, extra, read = _layer_phrases(song, parts, period, lay, variation)
        else:       # the file cannot be read: the song's loudness, phrase by phrase
            tiers, read = _phrases(song, parts, period)
            read = "the song's file could not be read for its instruments, so by how full each eight beats are: " + read
    turn = {0: int(variation), 1: int(variation), 2: int(variation), 3: int(variation)}
    for pi, p in enumerate(parts):
        nxt = parts[pi + 1] if pi + 1 < len(parts) else None
        into = bool(nxt) and (nxt["kind"] == "drop" or (level == "lively" and nxt["kind"] == "groove" and p["kind"] in ("intro", "breakdown")))
        burst = level != "calm" and into and p["b"] - p["a"] >= BURST_BEATS + 4
        end = p["b"] - (BURST_BEATS if burst else 0)
        if level in (SONG, LAYERS):       # each eight beats cut by how full they are, the two patterns of a pace in turn
            at = float(p["a"])
            for t in tiers.get(pi, []):
                if end - at < 2 and at > p["a"]:     # too little left for a shot: the one before runs on
                    break
                pattern = SONG_PATTERNS[t][turn[t] % 2]
                turn[t] += 1
                stop = min(end, at + 8)
                for j, size in enumerate(pattern):
                    if at >= stop:
                        break
                    first = at == p["a"]
                    if first and held:
                        marks.append((at, "hold"))
                        at = min(stop, at + HOLD_BEATS)
                        break
                    left = stop - at
                    step_ = abs(size) if abs(size) < left and left - abs(size) >= 1 else left
                    if stop == end and end - (at + step_) < 2:
                        step_ = end - at            # never a sliver at the end of a part
                    marks.append((at, "jump" if size < 0 and not first else None))
                    at += step_
            held = False
            if burst:
                k = float(end)
                while k < p["b"] - 1e-9:
                    marks.append((k, "jump"))
                    k += step
                held = True
                bursts += 1
            continue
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
    if extra:           # where a layer comes in or drops out: a cut there, in place of whatever the pattern had
        by = {round(pos, 3): kind for pos, kind in marks}
        for pos, kind in extra:
            if kind is not None or round(pos, 3) not in by:
                by[round(pos, 3)] = kind
        marks = list(by.items())
    for pos, kind in sorted(marks, key=lambda m: m[0]):
        t = _time(beats, pos)
        if lo + 0.5 < t < hi - 0.5 and (not cuts or t - cuts[-1]["t"] >= MIN_GAP):
            cuts.append({"t": round(t, 3), "kind": kind})
    return {"cuts": cuts, "level": level, "variation": int(variation), "bursts": sum(1 for c, d in zip(cuts, cuts[1:]) if c["kind"] != "jump" and d["kind"] == "jump"),
            "parts": [{"kind": p["kind"], "start": round(_time(beats, p["a"]), 2), "end": round(_time(beats, p["b"]), 2)} for p in parts],
            "bpm": round(60.0 / period, 1), "read": read}


# ---------------------------------------------------------------- a photo intro

INTRO_COUNTS = 16
# Shot lengths in beats for the sixteen counts: held at first, quicker toward the end, so it runs up to what follows.
INTRO_PATTERNS = {"fast": [4, 4, 4, 2, 2], "usual": [4, 4, 2, 2, 2, 1, 1], "slow": [2, 2, 2, 2, 2, 2, 1, 1, 1, 1]}


def intro(track: dict, offset: float = 0.0, counts: int = INTRO_COUNTS, to_drop: bool = False) -> dict:
    """Where the cuts of a photo intro fall: {"lengths": seconds for each photo, "offset", "before", "bpm", "to"}.

    With `to_drop`, the intro takes the sixteen counts of the song that lead into its first drop, so the video's own
    first shot lands on the drop: "to" is "drop", "offset" is where the song now starts and "drop" is where it
    drops. A song with no drop sixteen counts or more in is handled as below, and "to" is "start".

    The intro takes the sixteen counts of the song just before the place the video starts in it (`offset`), so what
    is already cut keeps its place on the song and the song simply starts sixteen counts sooner: "before" is true
    and "offset" is the new, earlier start. When the song has no sixteen counts before that place, the intro takes
    the first sixteen from it instead and everything after moves back by exactly those counts."""
    song = shape.of_track(track)
    beats = song["beats"]
    if len(beats) < 8:
        raise ValueError("This song has no beat to cut an intro to")
    period = (beats[-1] - beats[0]) / (len(beats) - 1)
    pattern = INTRO_PATTERNS["fast" if period < SONG_FAST else "slow" if period > SONG_SLOW else "usual"]

    def edges_from(a: int) -> list[float]:
        out, at = [_time(beats, a)], 0
        for size in pattern:
            at += size
            out.append(_time(beats, a + at))
        return out

    if to_drop:
        first = next((p["a"] for p in shape.parts(song, len(beats)) if p["kind"] == "drop" and p["a"] >= counts), None)
        if first is not None:
            edges = edges_from(first - counts)
            return {"lengths": [round(y - x, 3) for x, y in zip(edges, edges[1:])], "offset": round(edges[0], 3), "before": False,
                    "bpm": round(60.0 / period, 1), "counts": counts, "to": "drop", "drop": round(edges[-1], 3)}
    k = min(range(len(beats)), key=lambda i: abs(beats[i] - float(offset or 0)))
    before = k >= counts
    edges = edges_from(k - counts if before else k)
    if before:
        edges[-1] = max(edges[-2] + MIN_GAP, float(offset))        # it ends exactly where the video began
    return {"lengths": [round(y - x, 3) for x, y in zip(edges, edges[1:])], "offset": round(edges[0], 3), "before": before,
            "bpm": round(60.0 / period, 1), "counts": counts, "to": "start"}


# ---------------------------------------------------------------- the song at its finest

def peaks(track: dict, offset: float = 0.0, total: float = 0.0) -> dict:
    """Where the song is at its finest, in the video's own time: the four beats that build into each drop ("build",
    cut on the half-beat) and the eight-beat phrases at the top of the song ("peak", cut on every beat). A song with
    no such top is read by its fullest phrases instead. {"spans": [{"start", "end", "kind"}], "bpm", "period"}."""
    song = shape.of_track(track)
    beats = song["beats"]
    n = len(beats)
    if n < 8:
        raise ValueError("This song has no beat to find its high points by")
    period = (beats[-1] - beats[0]) / (n - 1)
    parts = shape.parts(song, n)
    tiers, _ = _phrases(song, parts, period)
    cells = [(p["a"] + 8 * k, min(p["b"], p["a"] + 8 * k + 8), t) for pi, p in enumerate(parts) for k, t in enumerate(tiers.get(pi, []))]
    top = max((t for _, _, t in cells), default=0)
    raw = [(a, b, "peak") for a, b, t in cells if t == top and top >= 2]
    raw += [(p["a"] - 4, p["a"], "build") for p in parts if p["kind"] == "drop" and p["a"] >= 4]
    lo, hi = float(offset or 0), float(offset or 0) + max(0.0, float(total or 0)) if total else float(beats[-1])
    spans: list[dict] = []
    for a, b, kind in sorted(raw):
        x, y = max(_time(beats, a), lo), min(_time(beats, b), hi)
        if y - x < period * 0.9:
            continue
        x, y = round(x - lo, 3), round(y - lo, 3)
        if spans and spans[-1]["kind"] == kind and x <= spans[-1]["end"] + 0.05:
            spans[-1]["end"] = max(spans[-1]["end"], y)
        elif spans and x < spans[-1]["end"]:        # a build overlapping a peak: the build keeps its four beats
            spans[-1]["end"] = x if kind == "build" else spans[-1]["end"]
            spans.append({"start": x if kind == "build" else spans[-1]["end"], "end": y, "kind": kind})
        else:
            spans.append({"start": x, "end": y, "kind": kind})
    spans = [s for s in spans if s["end"] - s["start"] >= period * 0.9]
    return {"spans": spans, "bpm": round(60.0 / period, 1), "period": round(period, 4)}


# ---------------------------------------------------------------- slow motion, sprinkled

SPRINKLE_SHARE = 3      # about one in this many of the shots that can be slowed smoothly is
SPRINKLE_MIN = 0.8      # seconds: a shot shorter than this on screen is left alone, slow motion would not read


def sprinkle(segments: list[dict], clips: dict[int, dict], fps: float = 30.0) -> list[dict]:
    """Which shots to play in slow motion: [{"i": place in `segments`, "speed"}], a few and not all.

    Only video filmed with frames to spare (60 a second in a 30 video, and so on), so it stays smooth. The shots
    with the most movement in them go first, a held shot before a quick one, and never two in a row, so the slow
    shots sit between shots at full speed. Their place and length in the video stay: the cuts do not move."""
    can = []
    for i, s in enumerate(segments):
        c = clips.get(s.get("clip_id")) or {}
        shot_at = float(c.get("fps") or 0)
        if c.get("kind") != "video" or float(s.get("speed") or 1) != 1 or shot_at / fps < 1.95 or float(s.get("length") or 0) < SPRINKLE_MIN:
            continue
        m = c.get("metrics") if isinstance(c.get("metrics"), dict) else {}
        move = float(m.get("movement_px") or 0)
        can.append((move * (1 + min(float(s["length"]), 4.0) / 4), float(c.get("score") or 0), i, max(SLOW_FLOOR, round(fps / shot_at, 3))))
    want = max(1, round(len(can) / SPRINKLE_SHARE)) if can else 0
    taken: dict[int, float] = {}
    for _, _, i, sp in sorted(can, key=lambda x: (-x[0], -x[1], x[2])):
        if len(taken) >= want:
            break
        if i - 1 in taken or i + 1 in taken:
            continue
        taken[i] = sp
    return [{"i": i, "speed": taken[i]} for i in sorted(taken)]


# ---------------------------------------------------------------- the shots you have, cut to another song

REFIT_SKIP = 0.6        # a quick cut jumps this far forward inside its shot
REFIT_MIN = 0.4         # no shot is made shorter than this when one is split to make room
SHORT_CLIP = 4.0        # seconds: a clip no longer than this, filmed at 50 frames a second or more, plays in slow motion
SLOW_FLOOR = 0.25       # and never slower than a quarter speed
MAX_PIECES = 3          # by the song's musicality, one shot is never chopped into more quick cuts than this
PAIR_REACH = 4          # a photo moves at most this many shots to join a burst into a drop
STEADY = 2.0            # seconds: a shot held this long or longer counts as a steady one
PHOTO_SHARE = 0.35      # a photo is given about this much of the time a video shot is
HOLD_MAX = 10.0         # seconds: a steady shot longer than this keeps one of the song's cuts near its middle
BURST_PIECE = 1.5       # seconds: quick cuts no longer than this can be handed to photos as a burst


def _lay(cells: list[tuple[float, float, bool]], segs: list[dict], clips: dict[int, dict]) -> list[dict]:
    """Every cut of the song shared out over the shots in order: a video about three times the time of a photo,
    each shot ending on one of the song's cuts. A shot that takes several cuts holds them as its pieces."""
    w = [1.0 if (clips.get(s.get("clip_id")) or {}).get("kind") == "video" else PHOTO_SHARE for s in segs]
    t0, total, all_w = cells[0][0], cells[-1][1] - cells[0][0], sum(w)
    out, ci, cum = [], 0, 0.0
    for i in range(len(segs)):
        cum += w[i]
        end = t0 + total * cum / all_w
        left = len(segs) - i - 1
        took = [cells[ci]]
        ci += 1
        while ci < len(cells) - left and (left == 0 or (cells[ci][0] + cells[ci][1]) / 2 <= end):
            took.append(cells[ci])
            ci += 1
        out.append({"pieces": [(a, b) for a, b, _ in took], "hold": False, "burst": any(j for _, _, j in took), "merged": len(took) > 1})
    return out


def _balance(arr: list[dict], clips: dict[int, dict], fps: float = 30.0) -> dict:
    """The shots laid on the song's cuts, evened out: photos near a run of quick cuts take that run between them,
    one each, as a burst; no video shot is chopped into more than MAX_PIECES; and of two chopped shots in a row
    that the song did not ask for as a burst, the second plays through as one steady shot."""
    photo = lambda e: (clips.get(e["seg"].get("clip_id")) or {}).get("kind") != "video"  # noqa: E731
    span = lambda p: p[1] - p[0]  # noqa: E731
    paired = bursts = 0
    for e in list(arr):
        k = len(e["pieces"])
        if photo(e) or k < 3 or not any(y is e for y in arr) or span(e["pieces"][-1]) > BURST_PIECE or span(e["pieces"][-2]) > BURST_PIECE:
            continue
        i = next(n for n, y in enumerate(arr) if y is e)
        near = [(abs(n - i), n, x) for n, x in enumerate(arr) if x is not e and abs(n - i) <= PAIR_REACH and photo(x)
                and not x.get("burst_photo") and not x["seg"].get("words")]
        quick = 0
        for p in reversed(e["pieces"][1:]):
            if span(p) > BURST_PIECE:
                break
            quick += 1
        near = sorted(sorted(near, key=lambda t: t[:2])[:min(quick, 4)], key=lambda t: t[1])
        if len(near) < 2:
            continue
        moved = []
        for _, _, x in near:
            j = next(n for n, y in enumerate(arr) if y is x)
            a, b = x["pieces"][0][0], x["pieces"][-1][1]
            prev = arr[j - 1] if j and arr[j - 1] is not e else None
            nxt = arr[j + 1] if j + 1 < len(arr) and arr[j + 1] is not e else None
            if prev is not None and (not photo(prev) or nxt is None or photo(nxt)):
                prev["pieces"][-1] = (prev["pieces"][-1][0], b)       # its time goes to the shot beside it, which holds longer
            elif nxt is not None:
                nxt["pieces"][0] = (a, nxt["pieces"][0][1])
            else:
                continue
            del arr[j]
            moved.append(x)
        if not moved:
            continue
        tail = e["pieces"][-len(moved):]
        e["pieces"] = e["pieces"][:-len(moved)]
        i = next(n for n, y in enumerate(arr) if y is e)
        arr[i + 1:i + 1] = [{**x, "pieces": [p], "hold": False, "burst_photo": True} for x, p in zip(moved, tail)]
        paired += len(moved)
        bursts += 1
    calmed = turn = 0
    before = None       # the video shot before this one: "steady" or "chopped"
    for e in arr:
        p = e["pieces"]
        if photo(e):
            e["pieces"] = [(p[0][0], p[-1][1])]
            continue
        c = clips.get(e["seg"].get("clip_id")) or {}
        spare = float(c.get("fps") or 0) / fps >= 1.95
        # slow and steady, then quick: a shot the song did not ask to be a burst plays through when the one before
        # was chopped, and so does one filmed with frames to spare (it can be slowed) unless the one before was steady
        if len(p) > 1 and not e.get("burst") and (before == "chopped" or (spare and before != "steady")):
            a, b = p[0][0], p[-1][1]
            mid = min((x[1] for x in p[:-1]), key=lambda t: abs(t - (a + b) / 2))
            new = [(a, mid), (mid, b)] if b - a > HOLD_MAX else [(a, b)]
            calmed += len(p) - len(new)
            e["pieces"] = p = new
            before = "steady"
            continue
        if len(p) > MAX_PIECES:
            k = min(range(1, len(p) - 1), key=lambda n: (span(p[n]), -n))      # the quickest cut the song has inside this shot
            if span(p[k]) <= BURST_PIECE:
                turn += 1
                if turn % 2:      # syncopated: held, one quick cut of the song's, held again; the next such shot is paced instead
                    calmed += len(p) - MAX_PIECES
                    e["pieces"] = p = [(p[0][0], p[k - 1][1]), p[k], (p[k + 1][0], p[-1][1])]
        while len(p) > MAX_PIECES:      # or paced: its shortest pieces joined until three are left
            k = min(range(len(p)), key=lambda n: span(p[n]))
            j = k - 1 if k and (k == len(p) - 1 or span(p[k - 1]) <= span(p[k + 1])) else k + 1
            x, y = sorted((k, j))
            p[x:y + 1] = [(p[x][0], p[y][1])]
            calmed += 1
        before = "chopped" if len(p) > 1 else "steady"
    return {"paired": paired, "bursts": bursts, "calmed": calmed}


def refit(segments: list[dict], clips: dict[int, dict], track: dict, offset: float | None = None,
          level: str | None = None, fps: float = 30.0, length: float | None = None, variation: int = 0) -> dict:
    """The same shots, in the same order, retimed onto another song.

    The video keeps its length (or the song's, when that is shorter). Cuts are made from the song itself at the
    level (calm, balanced, lively) whose number of shots is nearest to the number you have, so little has to be
    bent: where the song asks for fewer, neighbouring short shots share one; where it asks for more, the longest
    are split on the half; only when that is not enough are the weakest unpinned shots left out. A run of quick
    cuts is one video shot jumping forward (a photo simply holds through it), and the held shot after it stays long.
    With a `level` ("song" for the song's own musicality, or calm, balanced, lively) the cuts are made at that
    level whatever the number of shots: where the song asks for more cuts than there are shots, a shot takes the
    next cut too as a quick cut inside it, so the rhythm of the song is kept.
    Returns {"segments", "offset", "total", "level", "notes"}; nothing is saved."""
    if level is not None and level not in (*LEVELS, SONG, LAYERS):
        raise ValueError(f"The level is one of {', '.join((*LEVELS, SONG, LAYERS))}")
    from . import story
    segs = [dict(s) for s in segments if s.get("clip_id") in clips]
    if not segs:
        raise ValueError("There are no shots to cut to the song")
    whole = level in (SONG, LAYERS)     # by the song's musicality everything is laid out again, photos and video
    rejoined = 0
    if whole:       # quick cuts left inside a clip by an earlier cut are one shot again
        kept: list[dict] = []
        for s in segs:
            p = kept[-1] if kept else None
            if p and p["clip_id"] == s["clip_id"] and clips[s["clip_id"]].get("kind") == "video" and not s.get("words") \
                    and float(s.get("start") or 0) >= float(p.get("start") or 0):
                p["length"] = float(p.get("length") or 0) + float(s.get("length") or 0)
                p["pin"] = p.get("pin") or s.get("pin")
                rejoined += 1
            else:
                kept.append(s)
        segs = kept
    total = sum(float(s.get("length") or 0) for s in segs)
    dur = float(track.get("duration") or 0)
    if length is not None and float(length) >= 2:      # a stretch of the song of this length, whatever the shots add up to
        total = float(length)
        if dur > 5 and offset is not None:
            total = min(total, max(2.0, dur - max(0.0, float(offset))))
    if dur > 5:
        total = min(total, dur)
    if offset is None:
        offset = story.best_part(track, total, story.song_uses().get(track["id"]))
    offset = max(0.0, min(float(offset), max(0.0, dur - total))) if dur else 0.0

    reads: dict[str, str] = {}

    def units_for(level: str) -> list[dict]:
        got = generate(track, offset, offset + total, level, int(variation or 0))
        reads[level] = got.get("read") or ""
        marks = sorted((round(c["t"] - offset, 3), c.get("kind")) for c in got["cuts"] if 0.25 < c["t"] - offset < total - 0.25)
        edges = [(0.0, None)] + marks + [(round(total, 3), None)]
        out: list[dict] = []
        for (a, kind), (b, _) in zip(edges, edges[1:]):
            if kind == "jump" and out:
                out[-1]["pieces"].append((a, b))
                out[-1]["burst"] = True
            else:
                out.append({"pieces": [(a, b)], "hold": kind == "hold"})
        return out

    n = len(segs)
    chosen = level is not None
    if chosen:
        units = units_for(level)
    else:
        tried = {lv: units_for(lv) for lv in LEVELS}
        level = min(LEVELS, key=lambda lv: (abs(len(tried[lv]) - n), lv != "balanced"))
        units = tried[level]
    span = lambda u: u["pieces"][-1][1] - u["pieces"][0][0]  # noqa: E731
    merged = split = 0
    if whole:
        cells = [(a, b, k > 0) for u in units for k, (a, b) in enumerate(u["pieces"])]
        if len(cells) >= n:
            merged = len(units) - n if len(units) > n else 0
            units = _lay(cells, segs, clips)
    while len(units) > n and len(units) > 1:        # the song asks for fewer shots than there are cuts: short neighbours share
        k = min(range(len(units)), key=lambda i: (units[i]["hold"], span(units[i])))
        j = k - 1 if k and (k == len(units) - 1 or span(units[k - 1]) <= span(units[k + 1])) else k + 1
        a, b = sorted((k, j))
        if chosen:      # the cut stays, as a quick cut inside the one shot
            units[a] = {"pieces": units[a]["pieces"] + units[b]["pieces"], "hold": units[a]["hold"] or units[b]["hold"],
                        "burst": bool(units[a].get("burst") and units[b].get("burst")), "merged": True}
        else:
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

    arr = [{"seg": s, "pieces": list(u["pieces"]), "hold": u["hold"], "burst": u.get("burst"), "merged": u.get("merged")} for s, u in zip(segs, units)]
    even = _balance(arr, clips, fps) if whole else {}
    out, slowed, jumps, smooth = [], 0, 0, 0
    for u in arr:
        s = u["seg"]
        c = clips[s["clip_id"]]
        a, b = u["pieces"][0][0], u["pieces"][-1][1]
        base = {k: s.get(k) for k in ("clip_id", "words", "pin", "mute", "dip", "rise", "tone", "label") if s.get(k) not in (None, False)}
        if c.get("kind") != "video":
            out.append({**base, "start": 0.0, "length": round(b - a, 2), "speed": 1})
            continue
        sp = float(s.get("speed") or 1)
        shot_at = float(c.get("fps") or 0)
        if sp == 1 and 0 < float(c.get("duration") or 0) <= SHORT_CLIP and shot_at >= 50 and shot_at / fps >= 1.95:
            sp = max(SLOW_FLOOR, round(fps / shot_at, 3))       # a very short clip with frames to spare: smooth slow motion
            smooth += 1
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
            seg = {**(base if i == 0 else {k: base[k] for k in ("clip_id", "label", "mute") if k in base}), "start": round(at, 2),
                   "length": round(y - x, 2), "speed": sp}
            if i:
                seg["jump"] = True
                jumps += 1
            out.append(seg)
            at += (y - x) * sp + REFIT_SKIP
    slowmo = 0
    if whole:       # some of the held shots filmed with frames to spare play in slow motion, never two in a row
        free = [i for i, x in enumerate(out) if not x.get("jump") and not (i + 1 < len(out) and out[i + 1].get("jump"))]
        had = {i for i in free if float(out[i].get("speed") or 1) < 1}
        for got in sprinkle([out[i] for i in free], clips, fps):
            i = free[got["i"]]
            if i - 1 in had or i + 1 in had:
                continue
            out[i]["speed"] = got["speed"]
            had.add(i)
            slowmo += 1
    words = (f"the song's own musicality: {reads.get(SONG) or 'cut by how full each eight beats are'}" if level == SONG
             else f"by its instruments and phrases: {reads.get(LAYERS) or 'cut by which instruments play in each eight beats'}" if level == LAYERS
             else f"{level}: {LEVEL_WORDS[level]}")
    notes = [f"Cut to “{track.get('title') or 'the song'}” at {round(float(track.get('bpm') or 0))} BPM, {words}"]
    if whole:
        quick = sum(1 for x in out if x["length"] < 1.0)
        steady = sum(1 for x in out if x["length"] >= STEADY)
        slow_all = sum(1 for x in out if float(x.get("speed") or 1) < 1)
        notes.append(f"The balance: {steady} steady shots of two seconds or more, {slow_all} in slow motion, {quick} quick cuts under a second, "
                     f"of {len(out)}")
        if even.get("paired"):
            notes.append(f"{even['paired']} photos brought together in {even['bursts']} burst{'s' if even['bursts'] != 1 else ''}, one a cut, "
                         f"on the quick cuts into a drop (none moved more than {PAIR_REACH} shots)")
        if even.get("calmed") or rejoined:
            notes.append(f"No clip is chopped into more than {MAX_PIECES}, and a chopped shot is followed by one that plays through: "
                         f"{even.get('calmed', 0) + rejoined} of the song's cuts were left out for that")
        if slowmo:
            notes.append(f"{slowmo} held shots filmed with frames to spare now play in smooth slow motion")
    if jumps:
        notes.append(f"{jumps} quick cuts jump forward inside their shot, where the song builds")
    if merged and chosen and not whole:
        notes.append(f"The song has {merged} more cuts than you have shots: those became quick cuts inside a shot")
    elif merged and not whole:
        notes.append(f"{merged} places where the song wants one longer shot: two short cuts became one")
    if split and chosen:
        notes.append(f"You have {split} more shots than the song has cuts at this length, so its long holds were split to give each "
                     "a place. For longer holds, take some shots out (Fewer) and cut again")
    elif split:
        notes.append(f"{split} long stretches split on the half, so every shot has a place")
    if dropped:
        notes.append(f"{dropped} of the weakest shots left out: the song has no room for them at this length")
    if smooth:
        notes.append(f"{smooth} very short clips filmed at 50 frames a second or more play in smooth slow motion")
    if slowed:
        notes.append(f"{slowed} short clips slowed to fill their place")
    return {"segments": out, "offset": round(offset, 2), "total": round(sum(x["length"] for x in out), 2), "level": level, "notes": notes}
