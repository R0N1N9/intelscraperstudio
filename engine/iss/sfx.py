"""Sound effects: background atmosphere (wind, waves, rain...) and short transition sounds (whoosh, riser, impact).

Every built-in sound is synthesized here from noise and simple tones, so nothing is sampled from a recording
and there is nothing to license. They are plain, like the composed music. Your own sound files can be used
too: put them in a folder and choose it as the sound effects folder.

An effect in a plan is {"key", "at" (seconds into the video), "length" (atmosphere only), "volume", "auto"}.
"""
from __future__ import annotations

import hashlib
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import config, media

SR = 48000
LOOP = 24.0        # an atmosphere is made this long, then repeated with a soft join
EDGE = 0.8         # an atmosphere fades in and out over this long
MAX_EFFECTS = 80
FLOOR = 0.243      # image-to-text similarity below this is "does not look like it" (see find.py)

LIBRARY: dict[str, dict] = {
    "wind":     {"name": "Wind", "kind": "ambience", "about": "Open air, a summit, a drone view"},
    "waves":    {"name": "Ocean waves", "kind": "ambience", "about": "Surf rolling in on a beach"},
    "rain":     {"name": "Rain", "kind": "ambience", "about": "Steady rain with drops"},
    "stream":   {"name": "Stream", "kind": "ambience", "about": "Running water, a river or waterfall"},
    "birds":    {"name": "Birdsong", "kind": "ambience", "about": "A forest or park in the morning"},
    "city":     {"name": "City hum", "kind": "ambience", "about": "Distant traffic and a passing car"},
    "crickets": {"name": "Night crickets", "kind": "ambience", "about": "A warm night outdoors"},
    "fire":     {"name": "Campfire", "kind": "ambience", "about": "A crackling fire"},
    "whoosh":   {"name": "Whoosh", "kind": "oneshot", "about": "A soft sweep across a cut"},
    "riser":    {"name": "Riser", "kind": "oneshot", "about": "A build that ends on a cut"},
    "impact":   {"name": "Impact", "kind": "oneshot", "about": "A low hit on a big moment"},
    "chime":    {"name": "Chime", "kind": "oneshot", "about": "A bright accent"},
    "shutter":  {"name": "Camera shutter", "kind": "oneshot", "about": "A shutter click"},
}
VOLUME = {"ambience": 0.3, "oneshot": 0.5}

# What a picture has to look like for an atmosphere to be laid under it.
LOOKS = {
    "waves": ["ocean waves on a beach", "the sea shore"],
    "rain": ["rain falling", "a wet street in the rain"],
    "stream": ["a waterfall", "a river or stream"],
    "birds": ["a forest", "trees in a park", "a green meadow"],
    "city": ["a city street", "city buildings and traffic"],
    "crickets": ["a night sky with stars", "a campsite at night"],
    "fire": ["a campfire", "a fireplace"],
    "wind": ["a mountain summit", "an aerial view from a drone", "a desert landscape"],
}


# ---------------------------------------------------------------- synthesis

def _rng(key: str) -> np.random.Generator:
    return np.random.default_rng(int(hashlib.sha1(key.encode()).hexdigest()[:8], 16))


def _band(x: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Keep the frequencies between lo and hi (Hz), with soft edges."""
    f = np.fft.rfft(x)
    hz = np.fft.rfftfreq(len(x), 1 / SR)
    shape = 1 / (1 + (lo / np.maximum(hz, 1e-6)) ** 4) / (1 + (hz / hi) ** 4)
    return np.fft.irfft(f * shape, len(x)).astype(np.float32)


def _norm(x: np.ndarray, peak: float = 0.8) -> np.ndarray:
    m = float(np.abs(x).max())
    return (x * (peak / m)).astype(np.float32) if m > 0 else x.astype(np.float32)


def _lfo(n: int, rng: np.random.Generator, rates: tuple, depth: float = 1.0) -> np.ndarray:
    """A slow, irregular swell between 1-depth and 1."""
    t = np.arange(n) / SR
    s = sum(np.sin(2 * np.pi * r * t + rng.uniform(0, 6.28)) for r in rates) / len(rates)
    return (1 - depth / 2 + depth / 2 * s).astype(np.float32)


def _loopable(rate: float) -> float:
    """The nearest rate that completes whole cycles in one loop, so the join cannot be heard."""
    return max(1, round(rate * LOOP)) / LOOP


def _ambience(key: str) -> np.ndarray:
    rng = _rng(key)
    n = int(LOOP * SR)
    t = np.arange(n) / SR
    white = rng.standard_normal(n).astype(np.float32)
    r = _loopable
    if key == "wind":
        x = _band(white, 90, 700) * _lfo(n, rng, (r(0.07), r(0.13), r(0.21)), 0.8) + 0.35 * _band(white, 700, 2400) * _lfo(n, rng, (r(0.09), r(0.17)), 1.0)
    elif key == "waves":
        phase = (t * r(1 / 8.0)) % 1.0
        swell = np.where(phase < 0.3, phase / 0.3, np.exp(-(phase - 0.3) * 3.2)).astype(np.float32)  # in fast, out slowly
        x = _band(white, 60, 1400) * (0.25 + 0.75 * swell) + 0.5 * _band(white, 1400, 6000) * swell ** 2
    elif key == "rain":
        x = 0.6 * _band(white, 1800, 9000)
        for at in rng.uniform(0, LOOP - 0.05, 900):  # single drops
            i = int(at * SR)
            m = int(rng.uniform(0.004, 0.02) * SR)
            x[i:i + m] += rng.uniform(0.2, 0.9) * rng.standard_normal(m).astype(np.float32) * np.exp(-np.arange(m) / (m / 4))
        x = _band(x, 500, 10000)
    elif key == "stream":
        bubble = np.abs(_band(rng.standard_normal(n).astype(np.float32), 2, 18))
        x = _band(white, 350, 4500) * (0.5 + bubble / (bubble.mean() * 2))
    elif key == "birds":
        x = 0.12 * _band(white, 200, 1500) * _lfo(n, rng, (r(0.08), r(0.19)), 0.7)
        for at in rng.uniform(0.3, LOOP - 1.5, 26):
            f0, voice = rng.uniform(2400, 4800), rng.uniform(0.25, 0.7)
            for k in range(int(rng.integers(2, 6))):  # a phrase of a few notes
                m = int(rng.uniform(0.06, 0.14) * SR)
                i = int((at + k * rng.uniform(0.12, 0.2)) * SR)
                if i + m >= n:
                    break
                tt = np.arange(m) / SR
                sweep = f0 * (1 + rng.uniform(-0.25, 0.35) * tt / tt[-1])
                x[i:i + m] += voice * np.sin(2 * np.pi * np.cumsum(sweep) / SR) * np.sin(np.pi * tt / tt[-1]) ** 2
    elif key == "city":
        x = _band(white, 30, 160) + 0.25 * _band(white, 160, 900) * _lfo(n, rng, (r(0.06), r(0.11)), 0.6)
        car = _band(rng.standard_normal(n).astype(np.float32), 120, 1800)
        for at in (5.0, 13.5, 19.0):  # something drives past
            x += 0.5 * car * np.exp(-((t - at) / 1.6) ** 2)
    elif key == "crickets":
        x = 0.05 * _band(white, 300, 2500)
        for f, rate, gain in ((4300, r(2.2), 0.5), (4750, r(1.7), 0.35), (3900, r(2.9), 0.25)):
            chirp = ((t * rate) % 1.0 < 0.42) * (0.5 + 0.5 * np.sin(2 * np.pi * 34 * t)) ** 2
            x += gain * np.sin(2 * np.pi * f * t) * chirp
    elif key == "fire":
        x = 0.5 * _band(white, 40, 400) * _lfo(n, rng, (r(0.3), r(0.7), r(1.1)), 0.6)
        for at in rng.uniform(0, LOOP - 0.05, 420):  # crackles
            i = int(at * SR)
            m = int(rng.uniform(0.002, 0.03) * SR)
            x[i:i + m] += rng.uniform(0.1, 1.0) ** 2 * rng.standard_normal(m).astype(np.float32) * np.exp(-np.arange(m) / (m / 5))
        x = _band(x, 60, 7000)
    else:
        raise KeyError(key)
    return _norm(x.astype(np.float32), 0.7)


def _oneshot(key: str) -> np.ndarray:
    rng = _rng(key)
    if key == "shutter":
        from . import compose_music
        return compose_music.shutter(SR).astype(np.float32)
    seconds = {"whoosh": 0.8, "riser": 2.5, "impact": 1.8, "chime": 1.6}[key]
    n = int(seconds * SR)
    t = np.arange(n) / SR
    white = rng.standard_normal(n).astype(np.float32)
    if key == "whoosh":
        env = np.exp(-((t - 0.4) / 0.16) ** 2)
        mix = np.clip(1 - np.abs(t - 0.4) / 0.4, 0, 1)  # brightest in the middle
        x = (_band(white, 200, 1200) * (1 - mix) + _band(white, 1200, 7000) * mix) * env
    elif key == "riser":
        up = (t / seconds) ** 2.2
        tone = np.sin(2 * np.pi * np.cumsum(180 * (1 + 7 * (t / seconds) ** 2)) / SR)
        x = (_band(white, 800, 9000) * 0.8 + 0.35 * tone) * up
        x[-int(0.01 * SR):] *= np.linspace(1, 0, int(0.01 * SR))
    elif key == "impact":
        drop = 46 + 70 * np.exp(-t * 18)
        x = np.sin(2 * np.pi * np.cumsum(drop) / SR) * np.exp(-t * 2.6) + 0.5 * _band(white, 40, 900) * np.exp(-t * 9)
    else:  # chime
        x = sum(g * np.sin(2 * np.pi * f * t) * np.exp(-t * d) for f, g, d in ((880, 1.0, 3.0), (1320, 0.5, 4.0), (1760, 0.3, 5.5), (2640, 0.15, 7.0)))
        x[:int(0.004 * SR)] *= np.linspace(0, 1, int(0.004 * SR))
    return _norm(x.astype(np.float32), 0.8)


# ---------------------------------------------------------------- your own sound files

def own_folder() -> Path | None:
    p = (config.load().get("sfx_root") or "").strip()
    return Path(p) if p and Path(p).is_dir() else None


def own_files() -> dict[str, Path]:
    from . import music
    d = own_folder()
    if not d:
        return {}
    return {f"file:{f.name}": f for f in sorted(d.iterdir()) if f.is_file() and f.suffix.lower() in music.AUDIO_EXT and not f.name.startswith(".")}


@lru_cache(maxsize=24)
def _decoded(path: str, mtime: float) -> np.ndarray:
    out = config.cache_dir("sfx") / (hashlib.sha1(f"{path}{mtime}".encode()).hexdigest()[:16] + ".wav")
    if not out.exists():
        media.run([media.tool("ffmpeg"), "-v", "error", "-y", "-i", path, "-t", "600", "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le", str(out)], timeout=180)
    with wave.open(str(out)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768


def library() -> list[dict]:
    """Every sound that can be used: the built-in ones, then the files in your sound effects folder."""
    out = [{"key": k, **v, "own": False, "volume": VOLUME[v["kind"]]} for k, v in LIBRARY.items()]
    for key, f in own_files().items():
        try:
            secs = len(_decoded(str(f), f.stat().st_mtime)) / SR
        except Exception:
            continue  # not a sound file ffmpeg can read
        kind = "ambience" if secs >= 8 else "oneshot"
        out.append({"key": key, "name": f.stem, "kind": kind, "about": f"Your file · {secs:.0f} s" if secs >= 1 else "Your file",
                    "own": True, "volume": VOLUME[kind], "seconds": round(secs, 2)})
    return out


def kind_of(key: str) -> str | None:
    if key in LIBRARY:
        return LIBRARY[key]["kind"]
    return next((x["kind"] for x in library() if x["key"] == key), None)


@lru_cache(maxsize=16)
def _builtin(key: str) -> np.ndarray:
    return _ambience(key) if LIBRARY[key]["kind"] == "ambience" else _oneshot(key)


def samples(key: str, seconds: float | None = None) -> np.ndarray:
    """A sound as mono samples at 48 kHz. An atmosphere is repeated to fill `seconds`, with faded ends."""
    if key in LIBRARY:
        base, ambient = _builtin(key), LIBRARY[key]["kind"] == "ambience"
    else:
        f = own_files().get(key)
        if not f:
            raise ValueError(f"No such sound: {key}")
        base = _decoded(str(f), f.stat().st_mtime)
        ambient = len(base) / SR >= 8
    if not ambient:
        return base if not seconds else base[:int(seconds * SR)]
    n = int(max(1.0, seconds or 8.0) * SR)
    x = np.resize(base, n) if len(base) < n else base[:n]  # the built-in loops are made to join without a click
    x = x.copy()
    e = min(int(EDGE * SR), n // 2)
    x[:e] *= np.linspace(0, 1, e, dtype=np.float32)
    x[-e:] *= np.linspace(1, 0, e, dtype=np.float32)
    return x


# ---------------------------------------------------------------- effects in a plan

def clean(entries: list | None, total: float, dropped: list | None = None) -> list[dict]:
    """Check effects typed in by hand: a known sound, inside the video, a sensible volume. One placed after the end
    (the video was made shorter after it was placed) is left out, and named in `dropped` when that is given."""
    known = {x["key"]: x for x in library()}
    out = []
    for e in (entries or [])[:MAX_EFFECTS]:
        key = str(e.get("key") or "")
        if key not in known:
            raise ValueError(f"No such sound effect: {key}")
        at = float(e.get("at") or 0)
        if at < 0:
            raise ValueError(f"“{known[key]['name']}” is placed at {at:.1f} s, before the video starts")
        if at >= max(total - 0.05, 0.1):
            if dropped is not None:
                dropped.append(f"{known[key]['name']} at {at:.1f} s")
            continue
        row = {"key": key, "name": known[key]["name"], "at": round(at, 2),
               "volume": round(min(1.5, max(0.02, float(e.get("volume") or known[key]["volume"]))), 2), "auto": bool(e.get("auto"))}
        if known[key]["kind"] == "ambience":
            row["length"] = round(min(total - at, max(1.0, float(e.get("length") or total - at))), 2)
        out.append(row)
    return out


@lru_cache(maxsize=1)
def _look_vectors() -> dict[str, np.ndarray]:
    from . import vision
    return {k: np.stack([vision.embed_text(f"a photo of {p}") for p in ps]) for k, ps in LOOKS.items()}


def atmosphere_for(clips: list[dict]) -> dict[int, str]:
    """Which atmosphere suits each clip, judged from what the picture shows. Clips that suit none are left out."""
    from . import vision
    out = {c["id"]: "wind" for c in clips if c.get("aerial")}
    if not vision.ready():
        return out
    try:
        vecs, looks = vision.embeddings(clips), _look_vectors()
    except Exception:
        return out
    for cid, v in vecs.items():
        best = max(((float((looks[k] @ v).max()), k) for k in looks), default=(0, None))
        if best[1] and best[0] >= FLOOR:
            out[cid] = best[1]
    return out


def suggest(segs: list[dict], clips: dict[int, dict], camera_sound: bool, sections: list[dict] | None = None,
            song_offset: float = 0.0) -> list[dict]:
    """Effects placed where they make sense.

    segs: the video's shots in order, each {"clip_id", "kind", "aerial", "at", "length", "scene"}.
      * an atmosphere under shots that have no sound of their own (photos, drone shots, or all of them when the
        camera sound is off) when the picture shows what it is: sea, rain, forest, city, night, fire, open air
      * a whoosh across each change of scene
      * a riser and an impact into the song's biggest lift, when a cut lands near it
    """
    total = sum(s["length"] for s in segs)
    out: list[dict] = []
    quiet = [s for s in segs if s["kind"] == "photo" or s.get("aerial") or not camera_sound]
    fits = atmosphere_for([{**clips[s["clip_id"]], "aerial": s.get("aerial")} for s in quiet if s["clip_id"] in clips]) if quiet else {}
    span = None
    for s in segs + [None]:
        key = fits.get(s["clip_id"]) if s is not None and s in quiet else None
        if span and (key != span["key"]):
            if span["length"] >= 2.0:
                out.append(span)
            span = None
        if key and not span:
            span = {"key": key, "name": LIBRARY[key]["name"], "at": round(s["at"], 2), "length": 0.0, "volume": VOLUME["ambience"], "auto": True}
        if span:
            span["length"] = round(span["length"] + s["length"], 2)
    cuts = [s["at"] for s in segs[1:]]
    for a, b in zip(segs, segs[1:]):
        if a["scene"] != b["scene"] and 0.5 < b["at"] < total - 0.5:
            out.append({"key": "whoosh", "name": "Whoosh", "at": round(b["at"] - 0.4, 2), "volume": 0.45, "auto": True})
    lift = None
    for prev, cur in zip(sections or [], (sections or [])[1:]):
        gain = float(cur.get("energy", 0)) - float(prev.get("energy", 0))
        at = float(cur["start"]) - song_offset
        if gain >= 0.18 and 4 <= at <= total - 3 and (lift is None or gain > lift[0]):
            lift = (gain, at)
    if lift and cuts:
        cut = min(cuts, key=lambda c: abs(c - lift[1]))
        if abs(cut - lift[1]) <= 1.5:
            out = [e for e in out if not (e["key"] == "whoosh" and abs(e["at"] + 0.4 - cut) < 0.1)]
            out += [{"key": "riser", "name": "Riser", "at": round(cut - 2.5, 2), "volume": 0.4, "auto": True},
                    {"key": "impact", "name": "Impact", "at": round(cut, 2), "volume": 0.55, "auto": True}]
    return sorted(out, key=lambda e: e["at"])


def mix(entries: list[dict], total: float, path: Path) -> Path | None:
    """One sound file as long as the video with every effect in place. None when there is nothing to hear."""
    from .compose_music import write_wav
    buf = np.zeros(int((total + 0.5) * SR), np.float32)
    used = 0
    for e in entries:
        try:
            x = samples(e["key"], e.get("length"))
        except Exception:
            continue  # a file of yours that has since been removed
        i = max(0, int(float(e["at"]) * SR))
        x = x[:max(0, len(buf) - i)]
        buf[i:i + len(x)] += x * float(e.get("volume", 0.4))
        used += 1
    if not used:
        return None
    return write_wav(path, np.tanh(buf * 1.2) / 1.2 if np.abs(buf).max() > 0.95 else buf, SR)
