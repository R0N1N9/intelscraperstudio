"""The shape of a song, read from its sound: where it opens quietly, where it drops, where it breaks down and where
it falls silent for a beat or two. A cut is laid onto these, so every song gives its own structure.

Everything is measured per beat: loudness (RMS), the low band (under 150 Hz, the kick and bass) and the high band
(over 2 kHz, hats and air). Nothing is guessed from a section map, and nothing leaves this computer.
"""
from __future__ import annotations

import numpy as np

from . import db

VERSION = 2
LOW_HZ, HIGH_HZ = 150.0, 2000.0
QUIET = 0.6         # a beat this far under the song's median loudness is "well below" it
SILENT = 0.08       # and this far under it is near silence
STEP = 1.25         # a drop: the eight beats after are at least this much louder than the eight before
HOLD = 8            # a drop holds, and a breakdown lasts, at least this many beats
APART = 16          # two drops are at least this many beats apart
DROPOUT = (1, 3)    # a dropout is this many beats of near silence


def grid(beats: list[float], duration: float | None = None) -> list[float]:
    """The song's beats as one even run from its start to its end. Beats are often not heard in a quiet opening
    or close; there the beat is counted on from the ones that were."""
    b = [float(x) for x in beats or []]
    if len(b) < 2:
        return b
    period = (b[-1] - b[0]) / (len(b) - 1)
    if period < 0.2:
        return b
    lead: list[float] = []
    while b[0] - (len(lead) + 1) * period >= -1e-6:
        lead.append(round(max(0.0, b[0] - (len(lead) + 1) * period), 3))
    out = lead[::-1] + b
    while duration and out[-1] + period <= float(duration) - period * 0.5:
        out.append(round(out[-1] + period, 3))
    return out


def features(y: np.ndarray, sr: int, beats: list[float]) -> dict:
    """Per beat: {"rms", "low", "high"}, each an array as long as `beats`. A beat is the sound from it to the next."""
    import librosa
    hop, n_fft = 512, 2048
    power = np.abs(librosa.stft(y, n_fft=n_fft, hop_length=hop)) ** 2
    freq = librosa.fft_frequencies(sr=sr, n_fft=n_fft)
    total, low, high = power.sum(axis=0), power[freq < LOW_HZ].sum(axis=0), power[freq > HIGH_HZ].sum(axis=0)
    period = (beats[-1] - beats[0]) / max(1, len(beats) - 1) if len(beats) > 1 else 0.5
    edges = [*beats, beats[-1] + period] if beats else []
    out = {"rms": [], "low": [], "high": []}
    for a, b in zip(edges, edges[1:]):
        i, j = int(round(a * sr / hop)), max(int(round(a * sr / hop)) + 1, int(round(b * sr / hop)))
        if j - i >= 8:      # the analysis window reaches two frames into the beats either side: leave those frames out
            i, j = i + 2, j - 2
        for key, band in (("rms", total), ("low", low), ("high", high)):
            part = band[i:j]
            out[key].append(float(np.sqrt(part.mean())) if part.size else 0.0)
    return {k: np.array(v) for k, v in out.items()}


def from_energy(energy: list[float], beats: list[float]) -> np.ndarray:
    """Loudness per beat from the per-second loudness kept with every song: coarser, for when the file cannot be read."""
    e = [float(x) for x in energy or []]
    return np.array([e[min(len(e) - 1, int(t))] if e else 0.5 for t in beats])


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    out, i, n = [], 0, len(mask)
    while i < n:
        if mask[i]:
            j = i
            while j < n and mask[j]:
                j += 1
            out.append((i, j))
            i = j
        else:
            i += 1
    return out


def read(rms: np.ndarray, low: np.ndarray | None = None, high: np.ndarray | None = None) -> dict:
    """Find the song's shape in its per-beat loudness. Beats are counted from 0; a range [a, b] holds beats a to b-1.

    {"n", "intro": [0, b] | None, "drops": [{"beat", "strength", "step"}], "breakdowns": [[a, b]], "dropouts": [[a, b]],
     "loud": [per beat, 0..1]}"""
    rms = np.asarray(rms, float)
    n = len(rms)
    out = {"v": VERSION, "n": n, "intro": None, "drops": [], "breakdowns": [], "dropouts": [], "loud": []}
    if n < 16 or not np.any(rms > 0):
        return out
    med = float(np.median(rms[rms > 0])) or 1.0
    top = float(np.percentile(rms, 95)) or med
    full = float(np.percentile(rms, 85)) or med     # the level the song plays at when it is all in
    out["loud"] = [round(float(x), 2) for x in np.clip(rms / top, 0, 1)]
    mean = lambda a, b: float(rms[max(0, a):max(a + 1, min(n, b))].mean())  # noqa: E731

    # dropouts: a beat to three of near silence, with sound before it (a longer silence is not one) and the music back straight after
    silent = rms < SILENT * med
    for a, b in _runs(silent):
        if a >= 2 and b <= n - 2 and DROPOUT[0] <= b - a <= DROPOUT[1] and mean(b, b + 4) >= QUIET * med:
            out["dropouts"].append([a, b])
    gap = np.zeros(n, bool)
    for a, b in out["dropouts"]:
        gap[a:b] = True

    # the opening, while it stays quiet: no beat of it reaches the level the song settles at
    quiet = rms < QUIET * med
    k = next((i for i in range(n) if not quiet[i] and mean(i, i + 4) >= QUIET * med), n)
    if 4 <= k <= n * 0.45:
        out["intro"] = [0, k]
    start = k if out["intro"] else 0

    # breakdowns: eight beats or more well below the median, not counting that opening
    calm = quiet.copy()
    for i in range(1, n - 1):       # one louder beat does not end a breakdown, one quieter beat does not make one
        if not quiet[i] and quiet[i - 1] and quiet[i + 1]:
            calm[i] = True
    for a, b in _runs(calm):
        a = max(a, start)
        if b - a >= HOLD and b < n - 2 and not all(gap[a:b]):
            out["breakdowns"].append([a, b])

    # drops: a step up in loudness that holds for eight beats, after a quieter stretch
    found = []
    for i in range(4, n - HOLD + 1):
        before, after = mean(i - HOLD, i), mean(i, i + HOLD)
        if after < max(0.9 * med, 0.7 * full) or float(np.percentile(rms[i:i + HOLD], 20)) < QUIET * after:
            continue
        step = after / max(before, 1e-9)
        kick = 1.0
        if low is not None and len(low) == n:
            kick = float(np.mean(low[i:i + HOLD])) / max(float(np.mean(low[max(0, i - HOLD):i])), 1e-9)
        if step >= STEP or (step >= 1.1 and kick >= 1.6):
            found.append((min(step, 8.0) * max(1.0, min(kick, 4.0)) ** 0.5, i, step))
    taken: list[tuple[float, int, float]] = []
    for score, i, step in sorted(found, reverse=True):
        if all(abs(i - j) >= APART for _, j, _ in taken):
            taken.append((score, i, step))
    for score, i, step in sorted(taken, key=lambda x: x[1]):
        out["drops"].append({"beat": i, "strength": round(score * mean(i, i + 2 * HOLD) / top, 2), "step": round(min(step, 8.0), 2)})
    return out


# ---------------------------------------------------------------- the layers of a song

LAYERS_V = 1
LAYER_WORDS = {"kick": "the kick", "drums": "snare and hats", "bass": "the bass", "melody": "voice and melody"}
LAYER_ON = 0.3          # a layer plays on a beat when it is this much of its own usual level there
LAYER_MIN = 4           # and it is in, or out, for at least this many beats


def layer_features(y: np.ndarray, sr: int, beats: list[float]) -> dict:
    """Per beat, how much of each layer of the song is sounding: the sound is split into what rings (notes) and what
    hits (drums), and each into bands. {"kick": hits under 150 Hz, "drums": hits above it (snare, hats), "bass": notes
    under 200 Hz, "melody": notes from 300 Hz to 3.4 kHz (the voice and the lead instruments, which cannot be told
    apart this way), "busy": how many new hits there are}. No model is used."""
    import librosa
    hop, n_fft = 512, 2048
    mag = np.abs(librosa.stft(y, n_fft=n_fft, hop_length=hop))
    ring, hit = librosa.decompose.hpss(mag)
    freq = librosa.fft_frequencies(sr=sr, n_fft=n_fft)
    bands = {"kick": (hit[freq < LOW_HZ] ** 2).sum(axis=0), "drums": (hit[freq >= LOW_HZ] ** 2).sum(axis=0),
             "bass": (ring[freq < 200.0] ** 2).sum(axis=0), "melody": (ring[(freq >= 300.0) & (freq <= 3400.0)] ** 2).sum(axis=0)}
    flux = np.concatenate([[0.0], np.maximum(0.0, np.diff(hit, axis=1)).sum(axis=0)])
    period = (beats[-1] - beats[0]) / max(1, len(beats) - 1) if len(beats) > 1 else 0.5
    edges = [*beats, beats[-1] + period] if beats else []
    out: dict[str, list[float]] = {k: [] for k in (*bands, "busy")}
    for a, b in zip(edges, edges[1:]):
        i, j = int(round(a * sr / hop)), max(int(round(a * sr / hop)) + 1, int(round(b * sr / hop)))
        for key, band in bands.items():
            part = band[i:j]
            out[key].append(float(np.sqrt(part.mean())) if part.size else 0.0)
        part = flux[i:j]
        out["busy"].append(float(part.mean()) if part.size else 0.0)
    return {k: np.array(v) for k, v in out.items()}


def read_layers(feat: dict) -> dict:
    """Where each layer plays: {"v", "n", "on": {layer: [[a, b], ...]} in beats (a to b-1), "busy": per beat, 0..1}."""
    n = len(feat.get("busy", []))
    out = {"v": LAYERS_V, "n": n, "on": {}, "busy": []}
    if n < 16:
        return out
    busy = np.asarray(feat["busy"], float)
    out["busy"] = [round(float(x), 2) for x in np.clip(busy / (float(np.percentile(busy, 90)) or 1.0), 0, 1)]
    for name in LAYER_WORDS:
        x = np.asarray(feat[name], float)
        top = float(np.percentile(x, 90))
        if top <= 0:
            out["on"][name] = []
            continue
        x = x / top
        smooth = np.array([float(np.median(x[max(0, i - 1):i + 2])) for i in range(n)])
        on = smooth > LAYER_ON
        for a, b in _runs(~on):         # a gap shorter than the least is not the layer leaving
            if b - a < LAYER_MIN and a > 0 and b < n:
                on[a:b] = True
        out["on"][name] = [[a, b] for a, b in _runs(on) if b - a >= LAYER_MIN]
    return out


def layers_of(track: dict) -> dict | None:
    """The layers of a song in the library, read from the file once and kept with its shape; None when the file
    cannot be read."""
    with db.session() as con:
        r = db.row(con.execute("SELECT id, path, duration, beats, shape FROM tracks WHERE id=?", (track.get("id"),)).fetchone()) \
            if track.get("id") else None
    if not r:
        return None
    beats = grid(r.get("beats") or [], r.get("duration"))
    kept = r.get("shape") if isinstance(r.get("shape"), dict) else {}
    lay = kept.get("layers") if isinstance(kept.get("layers"), dict) else None
    if lay and lay.get("v") == LAYERS_V and lay.get("n") == len(beats):
        return lay
    if len(beats) < 16:
        return None
    try:
        from . import music
        lay = read_layers(layer_features(music.decode(r["path"]), music.SR, beats))
    except Exception:  # noqa: BLE001  the file is away or cannot be decoded
        return None
    whole = of_track(track)          # the shape is kept first, so the layers are stored beside it
    with db.session() as con:
        con.execute("UPDATE tracks SET shape=? WHERE id=?", (db.dumps({**{k: v for k, v in whole.items() if k != "beats"}, "layers": lay}), r["id"]))
    return lay


TITLE_COUNTS = (15, 16, 31, 32)      # count 16 or count 32 of the song, whichever way its first beat is counted


def first_drop(shape: dict, n: int | None = None) -> int | None:
    """The beat the song first drops on, for the title. Most songs drop on count 16 or count 32: of those, the one
    where the loudness really steps up is taken; failing that, the first drop that was found anywhere."""
    loud = shape.get("loud") or []
    n = len(loud) if n is None else min(int(n), len(loud))
    best = None
    for i in TITLE_COUNTS:
        if 8 <= i <= n - HOLD:
            before, after = float(np.mean(loud[i - HOLD:i])), float(np.mean(loud[i:i + HOLD]))
            step = after / max(before, 1e-6)
            if step >= STEP and after >= 0.75 and (best is None or step > best[0] * 1.05):      # all in, not just getting going
                best = (step, i)
    if best:
        return best[1]
    found = sorted(d["beat"] for d in shape.get("drops") or [] if n is None or d["beat"] < n)
    return found[0] if found else None


def parts(shape: dict, n: int | None = None) -> list[dict]:
    """The song as a run of parts, in order, covering beats 0 to n: [{"kind", "a", "b"}], kind one of intro (the quiet
    opening), groove (the song moving, before or between its drops), drop and breakdown."""
    n = int(shape.get("n") or 0) if n is None else min(int(n), int(shape.get("n") or n))
    if n <= 0:
        return []
    kind = ["groove"] * n
    drops = sorted(d["beat"] for d in shape.get("drops") or [] if d["beat"] < n)
    for i, d in enumerate(drops):
        kind[d:(drops[i + 1] if i + 1 < len(drops) else n)] = ["drop"] * ((drops[i + 1] if i + 1 < len(drops) else n) - d)
    downs = [(a, min(b, n)) for a, b in shape.get("breakdowns") or [] if a < n]
    for a, b in downs:
        kind[a:b] = ["breakdown"] * (b - a)
        nxt = min([d for d in drops if d >= b] + [x for x, _ in downs if x >= b] + [n])
        kind[b:nxt] = ["groove"] * (nxt - b)      # what follows a breakdown builds until the next drop
    if shape.get("intro"):
        b = min(n, shape["intro"][1])
        kind[:b] = ["intro"] * b
    out: list[dict] = []
    marks = set(drops)
    for i, k in enumerate(kind):
        if out and out[-1]["kind"] == k and i not in marks:
            out[-1]["b"] = i + 1
        else:
            out.append({"kind": k, "a": i, "b": i + 1})
    merged: list[dict] = []
    for p in out:       # a part too short to hold a shot joins the one before it
        if merged and p["b"] - p["a"] < 4 and p["kind"] != "drop":
            merged[-1]["b"] = p["b"]
        else:
            merged.append(p)
    return merged


def of_track(track: dict, look: bool = True) -> dict:
    """The shape of a song in the library, with the beats it is counted on: {..., "beats": [...]}. Read from the file
    once and kept with the song; when the file cannot be read, from the loudness kept with it (coarser, not kept)."""
    with db.session() as con:
        r = db.row(con.execute("SELECT id, path, duration, beats, energy, shape FROM tracks WHERE id=?", (track.get("id"),)).fetchone()) \
            if track.get("id") else None
    src = r or track
    beats = grid(src.get("beats") or [], src.get("duration"))
    kept = src.get("shape") if isinstance(src.get("shape"), dict) else None
    if kept and kept.get("v") == VERSION and kept.get("n") == len(beats):
        return {**kept, "beats": beats}
    got = None
    if look and len(beats) >= 16:
        try:
            from . import music
            f = features(music.decode(src["path"]), music.SR, beats)
            got = {**read(f["rms"], f["low"], f["high"]), "from": "sound"}
            if kept and isinstance(kept.get("layers"), dict):
                got["layers"] = kept["layers"]
            if r:
                with db.session() as con:
                    con.execute("UPDATE tracks SET shape=? WHERE id=?", (db.dumps(got), r["id"]))
        except Exception:  # noqa: BLE001  the file is away or cannot be decoded
            got = None
    if got is None:
        got = {**read(from_energy(src.get("energy") or [], beats)), "from": "loudness"}
    return {**got, "beats": beats}
