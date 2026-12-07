"""Generated music: a simple, atmospheric backing track for a vibe, and a camera shutter sound.

Everything is synthesized here from sine waves and noise: pads, a bass, plucked notes and a light beat over a
four-chord loop. No samples and no recordings, so the result is yours to use anywhere. It is meant as a bed
under pictures, not as a song to listen to on its own.
"""
from __future__ import annotations

import wave
import zlib
from pathlib import Path

import numpy as np

SR = 44100
# key (MIDI note of the tonic), scale, tempo, chords (scale degrees, 0 = tonic), bars per chord, and how much of
# each layer: pad, bass, pluck, beat, shimmer; `echo` is the delay level, `bright` the number of overtones
PRESETS = {
    "cinematic": dict(key=50, minor=True, bpm=72, chords=[0, 5, 2, 6], bars=2, pad=1.0, bass=0.8, pluck=0.25, beat=0.0, low=0.5, echo=0.45, bright=5),
    "energetic": dict(key=57, minor=True, bpm=124, chords=[0, 5, 2, 6], bars=1, pad=0.5, bass=0.9, pluck=0.6, beat=1.0, low=0.0, echo=0.25, bright=7),
    "chill": dict(key=60, minor=False, bpm=86, chords=[0, 5, 3, 4], bars=1, pad=0.8, bass=0.6, pluck=0.5, beat=0.45, low=0.0, echo=0.35, bright=4),
    "dreamy": dict(key=53, minor=False, bpm=70, chords=[0, 2, 5, 3], bars=2, pad=1.0, bass=0.4, pluck=0.4, beat=0.0, low=0.0, echo=0.6, bright=3),
    "nostalgic": dict(key=55, minor=False, bpm=80, chords=[5, 3, 0, 4], bars=1, pad=0.8, bass=0.5, pluck=0.6, beat=0.2, low=0.0, echo=0.4, bright=4),
    "adventure": dict(key=52, minor=True, bpm=108, chords=[0, 6, 5, 6], bars=1, pad=0.6, bass=0.9, pluck=0.5, beat=0.8, low=0.6, echo=0.3, bright=6),
}
MAJOR, MINOR = (0, 2, 4, 5, 7, 9, 11), (0, 2, 3, 5, 7, 8, 10)


def _hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def _note(scale: tuple, key: int, degree: int) -> int:
    return key + 12 * (degree // 7) + scale[degree % 7]


def _env(n: int, attack: float, release: float) -> np.ndarray:
    a, r = max(1, int(attack * SR)), max(1, int(release * SR))
    e = np.ones(n, np.float32)
    e[:min(a, n)] = np.linspace(0, 1, min(a, n), dtype=np.float32)
    e[-min(r, n):] *= np.linspace(1, 0, min(r, n), dtype=np.float32)
    return e


def _voice(freq: float, n: int, overtones: int, detune: float = 0.0) -> np.ndarray:
    """A soft, slightly rich tone: a few overtones, each quieter than the last."""
    t = np.arange(n, dtype=np.float32) / SR
    out = np.zeros(n, np.float32)
    for k in range(1, overtones + 1):
        if freq * k > 7000:
            break
        out += np.sin(2 * np.pi * freq * k * (1 + detune) * t, dtype=np.float32) / k ** 1.6
    return out


def _add(buf: np.ndarray, at: float, sig: np.ndarray, gain: float, pan: float = 0.0) -> None:
    i = int(at * SR)
    if i >= buf.shape[0]:
        return
    sig = sig[:buf.shape[0] - i]
    buf[i:i + len(sig), 0] += sig * gain * (1 - max(0.0, pan))
    buf[i:i + len(sig), 1] += sig * gain * (1 + min(0.0, pan))


def song(vibe: str, seconds: float, seed: int = 0) -> tuple[np.ndarray, dict]:
    """A backing track of about `seconds` (whole bars), as stereo samples in -1..1, and what it is made of."""
    p = PRESETS[vibe]
    rng = np.random.default_rng(zlib.crc32(f"{vibe}:{seed}".encode()))
    scale = MINOR if p["minor"] else MAJOR
    beat = 60.0 / p["bpm"]
    bar = 4 * beat
    span = p["bars"] * bar  # one chord
    loops = max(2, round(seconds / (span * len(p["chords"]))))
    n_chords = loops * len(p["chords"])
    total = n_chords * span
    buf = np.zeros((int((total + 3) * SR), 2), np.float32)
    arp = [int(x) for x in rng.choice([0, 2, 4, 7, 9], size=8)]  # the same little figure all the way through
    for ci in range(n_chords):
        t0 = ci * span
        root = p["chords"][ci % len(p["chords"])]
        part = ci / n_chords
        # an arc: pad alone to begin, everything in the middle, thinning out for the last loop
        full = 0.15 < part < 1 - 1.0 / loops if loops > 2 else part >= 0.25
        closing = part >= 1 - 1.0 / loops and loops > 2
        n = int((span + 0.6) * SR)
        for j, deg in enumerate((root, root + 2, root + 4, root + 6 if not p["minor"] else root + 7)):
            f = _hz(_note(scale, p["key"], deg))
            tone = (_voice(f, n, p["bright"], 0.003) + _voice(f, n, p["bright"], -0.003)) * _env(n, min(1.2, span / 3), 0.6)
            _add(buf, t0, tone, 0.055 * p["pad"], pan=(-0.5, 0.4, -0.2, 0.5)[j])
        if p["low"]:  # a slow swell underneath
            f = _hz(_note(scale, p["key"] - 24, root))
            _add(buf, t0, _voice(f, n, 2) * _env(n, span / 2, span / 2), 0.16 * p["low"])
        if not (full or closing) and ci >= 1 or full or closing:
            f = _hz(_note(scale, p["key"] - 12, root))
            step = beat if p["bpm"] >= 100 else 2 * beat
            for k in range(int(round(span / step))):
                m = int(step * 0.92 * SR)
                _add(buf, t0 + k * step, _voice(f, m, 3) * _env(m, 0.01, 0.12), 0.20 * p["bass"] * (0.6 if closing else 1))
        if full:
            step = beat / 2
            for k in range(int(round(span / step))):
                if rng.random() < 0.18:
                    continue  # a rest now and then
                f = _hz(_note(scale, p["key"] + 12, root + arp[k % 8]))
                m = int(beat * 1.6 * SR)
                t = np.arange(m, dtype=np.float32) / SR
                _add(buf, t0 + k * step, _voice(f, m, 3) * np.exp(-t / (beat * 0.45)).astype(np.float32), 0.085 * p["pluck"],
                     pan=0.6 * np.sin(k * 1.3))
        if p["beat"] and full:
            for k in range(int(round(span / beat))):
                m = int(0.22 * SR)
                t = np.arange(m, dtype=np.float32) / SR
                if k % 2 == 0 or p["bpm"] >= 118:  # kick
                    sweep = 2 * np.pi * (48 * t + (110 - 48) * 0.035 * (1 - np.exp(-t / 0.035)))
                    _add(buf, t0 + k * beat, np.sin(sweep).astype(np.float32) * np.exp(-t / 0.09).astype(np.float32), 0.42 * p["beat"])
                h = int(0.05 * SR)
                hiss = np.diff(rng.normal(0, 1, h + 1)).astype(np.float32) * np.exp(-np.arange(h) / (0.012 * SR)).astype(np.float32)
                _add(buf, t0 + k * beat + beat / 2, hiss, 0.05 * p["beat"], pan=0.3)
    d = int(beat * 0.75 * SR)  # dotted-eighth echo, twice, swapping sides
    for g in (p["echo"], p["echo"] ** 2):
        buf[d:] += buf[:-d, ::-1] * g
        d *= 2
    buf *= _env(len(buf), 1.5, min(6.0, total / 4))[:, None]
    buf = buf[:int((total + 2) * SR)]
    buf = np.tanh(buf * (0.9 / max(1e-6, float(np.percentile(np.abs(buf), 99.9))))) * 0.9
    return buf, {"vibe": vibe, "bpm": p["bpm"], "seconds": round(len(buf) / SR, 2),
                 "key": ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"][p["key"] % 12] + (" minor" if p["minor"] else " major")}


def shutter(sr: int = 48000) -> np.ndarray:
    """A camera shutter: the mirror going up and the curtain closing, as mono samples in -1..1."""
    rng = np.random.default_rng(7)

    def click(ms: float, tone: float, level: float) -> np.ndarray:
        n = int(sr * ms / 1000)
        t = np.arange(n) / sr
        hiss = np.diff(rng.normal(0, 1, n + 1)) * np.exp(-t / (ms / 4000))
        thump = np.sin(2 * np.pi * tone * t) * np.exp(-t / (ms / 2500))
        return (0.7 * hiss / np.abs(hiss).max() + 0.6 * thump) * level
    out = np.zeros(int(sr * 0.20))
    for at, ms, tone, level in ((0.0, 28, 190, 0.9), (0.070, 36, 140, 1.0), (0.118, 18, 260, 0.35)):
        c = click(ms, tone, level)
        i = int(at * sr)
        out[i:i + len(c)] += c
    return (out / np.abs(out).max() * 0.8).astype(np.float32)


def write_wav(path: Path, samples: np.ndarray, sr: int = SR) -> Path:
    data = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1 if data.ndim == 1 else data.shape[1])
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(data.tobytes())
    return path


def shutter_track(times: list[float], total: float, path: Path, sr: int = 48000) -> Path:
    """One sound file as long as the video, with a shutter click at each of `times`."""
    buf = np.zeros(int((total + 0.5) * sr), np.float32)
    click = shutter(sr)
    for t in times:
        i = max(0, int((t - 0.07) * sr))  # the curtain lands on the cut
        seg = click[:len(buf) - i]
        buf[i:i + len(seg)] += seg
    return write_wav(path, np.clip(buf, -1, 1), sr)
