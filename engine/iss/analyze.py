"""Scoring clips: focus, steadiness, light, best moment, near-duplicates.

Frames are decoded small (320 px wide, grayscale) through FFmpeg, so a 4K clip costs
about as much to analyze as a thumbnail strip. On Windows with an NVIDIA GPU, FFmpeg
decodes with hardware acceleration and proxies are encoded with NVENC.
"""
from __future__ import annotations

import functools
import os
import sys
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from . import config, db, media

W = 320
Progress = Callable[[int, int, str], None]


def _noop(done: int, total: int, msg: str) -> None:
    pass


# ---------------------------------------------------------------- decoding

def _hwaccel() -> list[str]:
    return ["-hwaccel", "auto"] if sys.platform.startswith("win") else []


def read_frames(path: str, width: int, height: int, duration: float) -> tuple[np.ndarray, float]:
    """Gray frames at W px wide. Returns (frames[N,h,w], sample_fps)."""
    fps = 8.0 if duration <= 90 else max(1.0, 720.0 / max(duration, 1))
    h = max(2, int(round(height * W / max(width, 1) / 2)) * 2) if width and height else 180
    cmd = [media.tool("ffmpeg"), "-v", "error", *_hwaccel(), "-i", path, "-an",
           "-vf", f"fps={fps:.4f},scale={W}:{h}:flags=area", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    raw = media.run(cmd, timeout=max(120, duration * 4), binary=True)
    n = len(raw) // (W * h)
    frames = np.frombuffer(raw[: n * W * h], np.uint8).reshape(n, h, W)
    return frames, fps


def read_frames_with_proxy(path: str, width: int, height: int, duration: float, proxy: Path, log_profile: bool,
                           encoder: list[str]) -> tuple[np.ndarray, float]:
    """The same frames as read_frames, and the preview copy, from one pass over the file instead of two."""
    fps = 8.0 if duration <= 90 else max(1.0, 720.0 / max(duration, 1))
    h = max(2, int(round(height * W / max(width, 1) / 2)) * 2) if width and height else 180
    tmp = proxy.with_suffix(".part.mp4")
    graph = (f"[0:v]split=2[a][b];[a]fps={fps:.4f},scale={W}:{h}:flags=area[g];"
             f"[b]scale=-2:540{',' + LOG_PREVIEW if log_profile else ''}[p]")
    cmd = [media.tool("ffmpeg"), "-v", "error", "-y", *_hwaccel(), "-i", path, "-filter_complex", graph,
           "-map", "[g]", "-an", "-f", "rawvideo", "-pix_fmt", "gray", "-",
           "-map", "[p]", "-map", "0:a:0?", *encoder, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
           "-movflags", "+faststart", str(tmp)]
    try:
        raw = media.run(cmd, timeout=max(3600, duration * 6), binary=True)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    os.replace(tmp, proxy)
    n = len(raw) // (W * h)
    return np.frombuffer(raw[: n * W * h], np.uint8).reshape(n, h, W), fps


X264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "26"]


def workers(kind: str = "video") -> int:
    """How many files are analyzed at once. Settings can fix the number; 0 lets the app choose."""
    try:
        n = int(config.load().get("analyze_workers") or 0)
    except (TypeError, ValueError):
        n = 0
    cpu = os.cpu_count() or 2
    if n > 0:
        return max(1, min(n, 16))
    return max(1, min(8, cpu)) if kind == "photo" else max(1, min(4, cpu // 2))


# ---------------------------------------------------------------- metrics

def _norm_log(v: np.ndarray | float, lo: float, hi: float):
    return np.clip((np.log(np.maximum(v, 1e-6)) - np.log(lo)) / (np.log(hi) - np.log(lo)), 0, 1)


def _moving_avg(x: np.ndarray, k: int) -> np.ndarray:
    if k <= 1 or len(x) < 2:
        return x.copy()
    pad = k // 2
    xp = np.pad(x, ((pad, pad), (0, 0)) if x.ndim == 2 else (pad, pad), mode="edge")
    ker = np.ones(k) / k
    if x.ndim == 1:
        return np.convolve(xp, ker, mode="valid")[: len(x)]
    return np.stack([np.convolve(xp[:, j], ker, mode="valid")[: len(x)] for j in range(x.shape[1])], 1)


MOVE_POINTS = 240  # the camera-move curve keeps at most this many points for a clip


def move_curve(vel: np.ndarray, conf: np.ndarray, fps: float, width: int) -> list[list[float]]:
    """How the camera moves through the clip: [[x, y], ...] in picture-widths a second, evenly spaced in time.

    x is positive when the camera pans right, y when it tilts down. A very fast pan blurs the picture so much that
    the shift between two frames cannot be read; such a frame takes the move of the readable frame beside it."""
    v = vel.astype(np.float32).copy()
    ok = conf > 0.03
    n = len(v)
    for i in np.flatnonzero(~ok):
        near = [j for j in (i - 1, i + 1, i - 2, i + 2) if 0 <= j < n and ok[j]]
        v[i] = v[near[0]] if near else 0
    if n >= 3:
        v = _moving_avg(v, 3)
    v = -v * fps / max(1, width)          # the picture slides left when the camera pans right
    if n > MOVE_POINTS:
        idx = np.linspace(0, n, MOVE_POINTS + 1).astype(int)
        v = np.stack([v[a:b].mean(axis=0) for a, b in zip(idx[:-1], idx[1:])])
    return [[round(float(x), 3), round(float(y), 3)] for x, y in v]


def _velocity(frames: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The camera's move between frames, read from the whole frame and from four strips along its edges, and the
    middle value of the five taken: a subject moving through the middle of a steady shot (a person crossing, a car
    passing) moves the whole-frame reading, but not the edges, so it is not taken for the camera shaking."""
    n = len(frames)
    vel, conf = np.zeros((n, 2), np.float32), np.zeros(n, np.float32)
    if n > 1:
        f32 = frames.astype(np.float32)
        h, w = frames.shape[1:]
        win = cv2.createHanningWindow((w, h), cv2.CV_32F)
        tw, th = max(16, w // 4), max(16, h // 4)
        strips = [(slice(0, h), slice(0, tw)), (slice(0, h), slice(w - tw, w)), (slice(0, th), slice(0, w)), (slice(h - th, h), slice(0, w))]
        wins = [cv2.createHanningWindow((s[1].stop - s[1].start, s[0].stop - s[0].start), cv2.CV_32F) for s in strips]
        for i in range(1, n):
            (dx, dy), r = cv2.phaseCorrelate(f32[i - 1], f32[i], win)
            xs, ys, rs = [dx], [dy], [r]
            for s, sw in zip(strips, wins):
                (sx, sy), sr = cv2.phaseCorrelate(np.ascontiguousarray(f32[i - 1][s]), np.ascontiguousarray(f32[i][s]), sw)
                xs.append(sx), ys.append(sy), rs.append(sr)
            vel[i], conf[i] = (float(np.median(xs)), float(np.median(ys))), float(np.median(rs))
        vel[0], conf[0] = vel[1], conf[1]
    return vel, conf


def measure_moves(progress: Progress = _noop, ids: list[int] | None = None) -> dict:
    """Measure the camera moves of clips analyzed before this was kept (all of them, or only `ids`). Reads each
    file once; changes no file."""
    with db.session() as con:
        todo = [c for c in db.rows(con.execute("SELECT id, path, width, height, duration, metrics FROM clips WHERE kind='video' AND status='analyzed'"))
                if "moves" not in (c["metrics"] or {}) and (ids is None or c["id"] in set(ids))]
    done = missing = 0
    for i, c in enumerate(todo):
        progress(i, len(todo), f"Camera moves · {Path(c['path']).name}")
        if not Path(c["path"]).exists():
            missing += 1
            continue
        try:
            frames, fps = read_frames(c["path"], c["width"] or 0, c["height"] or 0, c["duration"] or 0.0)
            vel, conf = _velocity(frames)
            m = {**(c["metrics"] or {}), "moves": move_curve(vel, conf, fps, frames.shape[2]) if len(frames) > 1 else []}
        except Exception:  # noqa: BLE001 - one unreadable file does not stop the rest
            missing += 1
            continue
        with db.session() as con:
            con.execute("UPDATE clips SET metrics=? WHERE id=?", (db.dumps(m), c["id"]))
        done += 1
    progress(len(todo), len(todo), f"Camera moves measured in {done} clips")
    return {"measured": done, "not_read": missing}


def moves_waiting() -> int:
    with db.session() as con:
        return sum(1 for r in db.rows(con.execute("SELECT metrics FROM clips WHERE kind='video' AND status='analyzed'"))
                   if "moves" not in (r["metrics"] or {}))


def interest_curve(frames: np.ndarray, vel: np.ndarray) -> np.ndarray:
    """How much is happening in the picture, frame by frame, 0..1: something moving in it once the camera's own move
    is taken out (a person walking, a wave breaking, a car passing), and detail in the middle of the frame, where a
    subject usually is. A sharp, steady view of an empty wall scores low; the moment the subject crosses it scores
    high."""
    n = len(frames)
    if n == 0:
        return np.zeros(0, np.float32)
    h, w = frames.shape[1:]
    y0, y1, x0, x1 = h // 6, h - h // 6, w // 6, w - w // 6
    f = frames.astype(np.float32)
    act = np.zeros(n, np.float32)
    for i in range(1, n):
        dx, dy = float(vel[i][0]), float(vel[i][1])
        prev = cv2.warpAffine(f[i - 1], np.float32([[1, 0, dx], [0, 1, dy]]), (w, h), borderMode=cv2.BORDER_REFLECT)
        d = np.abs(f[i][y0:y1, x0:x1] - prev[y0:y1, x0:x1])
        act[i] = float(np.mean(d > 18))          # share of the middle of the picture that changed by itself
    if n > 1:
        act[0] = act[1]
    mid = np.array([cv2.Laplacian(x[y0:y1, x0:x1], cv2.CV_32F).std() for x in f], np.float32)
    whole = np.array([cv2.Laplacian(x, cv2.CV_32F).std() for x in f], np.float32) + 1e-3
    centre = np.clip((mid / whole - 0.8) / 0.6, 0, 1)   # the middle holds more detail than the frame as a whole
    move = np.clip(act / 0.12, 0, 1)
    k = max(3, int(round(len(frames) / max(1.0, len(frames) / 8))) | 1)
    return np.clip(_moving_avg(0.65 * move + 0.35 * centre, min(k, 5)), 0, 1)


def measure_interest(progress: Progress = _noop, ids: list[int] | None = None) -> dict:
    """Measure what happens in the picture of clips analyzed before this was kept (all, or only `ids`), so their
    best parts can follow the action. Reads each file once; changes no file."""
    with db.session() as con:
        todo = [c for c in db.rows(con.execute("SELECT id, path, width, height, duration, metrics FROM clips WHERE kind='video' AND status='analyzed'"))
                if "interest_curve" not in (c["metrics"] or {}) and (ids is None or c["id"] in set(ids))]
    done = missing = 0
    for i, c in enumerate(todo):
        progress(i, len(todo), f"What happens in the picture · {Path(c['path']).name}")
        if not Path(c["path"]).exists():
            missing += 1
            continue
        try:
            frames, _ = read_frames(c["path"], c["width"] or 0, c["height"] or 0, c["duration"] or 0.0)
            vel, conf = _velocity(frames)
            vel[conf <= 0.03] = 0
            m = {**(c["metrics"] or {}), "interest_curve": [round(float(x), 3) for x in _resample(interest_curve(frames, vel), 60)]}
        except Exception:  # noqa: BLE001 - one unreadable file does not stop the rest
            missing += 1
            continue
        with db.session() as con:
            con.execute("UPDATE clips SET metrics=? WHERE id=?", (db.dumps(m), c["id"]))
        done += 1
    progress(len(todo), len(todo), f"Measured what happens in {done} clips")
    return {"measured": done, "not_read": missing}


def interest_waiting() -> int:
    with db.session() as con:
        return sum(1 for r in db.rows(con.execute("SELECT metrics FROM clips WHERE kind='video' AND status='analyzed'"))
                   if "interest_curve" not in (r["metrics"] or {}))


def measure(frames: np.ndarray, fps: float, log_profile: bool, duration: float) -> dict:
    n = len(frames)
    if n == 0:
        raise ValueError("No frames could be decoded from this clip.")
    f32 = frames.astype(np.float32)
    # Light smoothing first so sensor noise doesn't read as detail.
    sharp = np.array([cv2.Laplacian(cv2.GaussianBlur(f, (3, 3), 0), cv2.CV_32F).var() for f in f32])
    mean = f32.mean(axis=(1, 2)) / 255
    std = f32.std(axis=(1, 2)) / 255
    hi = (frames >= 250).mean(axis=(1, 2))
    lo = (frames <= 6).mean(axis=(1, 2))

    # Camera motion between samples. Smooth motion (pans, drone moves) is fine; jitter is shake.
    vel, conf = _velocity(frames)   # read at the edges too, so a subject moving in the middle is not shake
    moves = move_curve(vel, conf, fps, frames.shape[2]) if n > 1 else []
    reliable = conf > 0.03
    vel[~reliable] = 0
    k = max(3, int(round(fps * 0.75)) | 1)
    smooth = _moving_avg(vel, k)
    jit = np.linalg.norm(vel - smooth, axis=1)
    jit_local = _moving_avg(jit, k)
    rms_jit = float(np.sqrt(np.mean(jit ** 2))) if n > 2 else 0.0
    move = float(np.median(np.linalg.norm(smooth, axis=1)))

    # Log footage is flat by design: lower contrast, brighter shadows. Judge it on its own terms.
    s_lo, s_hi = (2.0, 25.0) if log_profile else (3.0, 40.0)
    e_lo, e_hi = (0.22, 0.62) if log_profile else (0.16, 0.74)

    focus_frames = _norm_log(sharp, s_lo, s_hi)
    focus = float(100 * _norm_log(np.percentile(sharp, 80), s_lo, s_hi))
    steady = float(100 * np.clip(1 - (rms_jit - 0.5) / 3.0, 0, 1))
    m = float(np.median(mean))
    pen = 0.0
    if m < e_lo:
        pen += (e_lo - m) / e_lo * 120
    if m > e_hi:
        pen += (m - e_hi) / (1 - e_hi) * 120
    clip_hi = float(np.mean(hi))
    clip_lo = float(np.mean(lo))
    pen += max(0.0, clip_hi - 0.02) * 400
    if not log_profile:
        pen += max(0.0, clip_lo - 0.15) * 200
    light = float(np.clip(100 - pen, 0, 100))

    blocked = float(np.mean((mean < 0.07) & (std < 0.05))) > 0.6
    expo_frames = np.clip(1 - np.maximum(0, e_lo - mean) / e_lo - np.maximum(0, mean - e_hi) / (1 - e_hi), 0, 1)
    q = focus_frames * np.clip(1 - jit_local / 3.5, 0, 1) * expo_frames
    interest = interest_curve(frames, vel)

    # Best moment: the window with the highest average quality, leaning to where something happens in the picture.
    win_s = duration if duration < 3 else float(np.clip(duration * 0.35, 3, 8))
    ls = max(1, min(n, int(round(win_s * fps))))
    c = np.concatenate([[0], np.cumsum(q * (0.55 + 0.45 * interest))])
    sums = c[ls:] - c[:-ls]
    i0 = int(np.argmax(sums)) if len(sums) else 0
    a, b = i0, min(n, i0 + ls)
    # Run-and-gun shooting: the camera moves, settles for a couple of seconds, and the take ends.
    # In a clip that is shaky overall, the best moment is that settled stretch, not a longer window around it.
    l2 = max(2, int(round(2 * fps)))
    if n > l2 + 1 and steady < 60 and duration >= 3:
        s2 = c[l2:] - c[:-l2]
        lo_ = int(np.argmax(s2))
        hi_ = lo_ + l2
        calm, cap = jit_local < CALM_PX, int(round(8 * fps))
        while lo_ > 0 and calm[lo_ - 1] and hi_ - lo_ < cap:
            lo_ -= 1
        while hi_ < n and calm[hi_] and hi_ - lo_ < cap:
            hi_ += 1
        if _steady_of(jit[lo_:hi_]) > _steady_of(jit[a:b]) + 5:
            a, b = lo_, hi_
    best_start = round(a / fps, 2)
    best_end = round(min(duration, b / fps), 2)
    mid = min(n - 1, (a + b) // 2)
    best_steady = _steady_of(jit[a:b]) if b - a > 1 and n > 2 else steady

    return {
        "focus": round(focus), "steady": round(steady), "best_steady": round(max(best_steady, steady)), "light": round(light),
        "jitter_px": round(rms_jit, 2), "movement_px": round(move, 2),
        "brightness": round(m, 3), "clipped_highlights": round(clip_hi, 4), "crushed_shadows": round(clip_lo, 4),
        "blocked": blocked, "best_start": best_start, "best_end": best_end, "best_frame": mid,
        "sample_fps": round(fps, 2), "frames": n,
        "quality_curve": [round(float(x), 3) for x in _resample(q, 60)], "moves": moves,
        "interest_curve": [round(float(x), 3) for x in _resample(interest, 60)],
    }


def _resample(x: np.ndarray, n: int) -> np.ndarray:
    if len(x) <= n:
        return x
    idx = np.linspace(0, len(x), n + 1).astype(int)
    return np.array([x[a:b].mean() for a, b in zip(idx[:-1], idx[1:])])


JUDGED = 2  # raise when the scoring rules change, so catalogs scored under older rules are scored again
CALM_PX = 1.1  # jitter below this (in analysis pixels) reads as a held, settled shot


def _steady_of(jit: np.ndarray) -> float:
    if len(jit) < 2:
        return 0.0
    return float(100 * np.clip(1 - (float(np.sqrt(np.mean(jit ** 2))) - 0.5) / 3.0, 0, 1))


def steady_in_best(m: dict, duration: float) -> float:
    """How steady the best moment is. Clips analyzed before this was measured get a careful estimate from
    the stored quality curve: quality there can only be high if the picture was steady, so it gives a floor."""
    if m.get("best_steady") is not None:
        return float(m["best_steady"])
    q = m.get("quality_curve") or []
    if not q or not duration or m.get("best_end") is None:
        return float(m["steady"])
    lo = int(len(q) * float(m.get("best_start") or 0) / duration)
    hi = max(lo + 1, int(np.ceil(len(q) * float(m["best_end"]) / duration)))
    part = q[lo:hi] or q
    floor = 100 * float(np.clip(1 - (3.5 * (1 - float(np.mean(part))) - 0.5) / 3.0, 0, 1))
    return max(float(m["steady"]), floor)


def judge(m: dict, duration: float, shake_rule: str | None = None) -> tuple[int, str, list[str]]:
    # "best": a clip is as steady as its best moment, since that is the part an edit uses.
    # "whole": the old rule, shake anywhere in the clip counts against it.
    rule = shake_rule or config.load().get("shake_rule", "best")
    steady_all = m["steady"]
    steady = max(steady_all, steady_in_best(m, duration)) if rule == "best" else steady_all
    score = 0.42 * m["focus"] + 0.38 * steady + 0.20 * m["light"]
    # Great exposure can't rescue a clip that's unusably shaky or out of focus.
    score = min(score, 30 + 0.8 * min(m["focus"], steady))
    bad: list[str] = []
    if m["blocked"]:
        score = min(score, 8)
        bad.append("Lens looks blocked or pointed at the ground. Likely an accidental recording")
    if duration < 1.5:
        score = min(score, 15)
        bad.append(f"Very short clip ({duration:.1f} s), likely started by accident")
    elif duration < 3:
        score -= 10
        bad.append(f"Short clip ({duration:.1f} s)")
    if m["blocked"]:
        return int(round(max(0.0, score))), "reject", bad[:3]
    part = " even in its best moment" if rule == "best" else ""
    if steady < 35:
        bad.append(f"Very shaky{part}. Too much to stabilize cleanly")
    elif steady < 60:
        bad.append(f"Some handheld shake{part} (stabilizing should fix it)")
    if m["focus"] < 35:
        bad.append("Soft or missed focus")
    elif m["focus"] < 55:
        bad.append("Slightly soft")
    if m["clipped_highlights"] > 0.06:
        bad.append("Bright highlights are clipped")
    elif m["light"] < 60:
        bad.append("Underexposed" if m["brightness"] < 0.3 else "Overexposed")
    score = int(round(float(np.clip(score, 0, 100))))

    good: list[str] = []
    if steady_all >= 85 and m["movement_px"] > 1.0:
        good.append("Smooth, steady camera move")
    elif steady_all >= 85:
        good.append("Rock steady")
    elif steady >= 60 and steady_all < 60:
        good.append("Shaky overall, but steady in its best moment")
    if m["focus"] >= 80:
        good.append("Sharp focus")
    if m["light"] >= 85:
        good.append("Good exposure")

    verdict = "keep" if score >= 70 else "reject" if score <= 42 else "review"
    reasons = (good + bad) if verdict == "keep" else bad if (verdict == "reject" and bad) else (bad + good)
    return score, verdict, reasons[:3] or ["Nothing stands out either way"]


def dhash(frame: np.ndarray) -> str:
    small = cv2.resize(frame, (9, 8), interpolation=cv2.INTER_AREA)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    return f"{int(''.join('1' if b else '0' for b in bits), 2):016x}"


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


# ---------------------------------------------------------------- outputs

LOG_PREVIEW = "eq=contrast=1.45:brightness=-0.05:saturation=1.6"


def make_thumb(path: str, t: float, out: Path, log_profile: bool) -> None:
    vf = "scale=640:-2" + ("," + LOG_PREVIEW if log_profile else "")
    media.run([media.tool("ffmpeg"), "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", path,
               "-frames:v", "1", "-vf", vf, "-q:v", "3", str(out)], timeout=60)


@functools.lru_cache(maxsize=1)
def h264_encoder() -> list[str]:
    """NVENC when an NVIDIA GPU is usable, otherwise fast CPU x264."""
    ff = media.tool("ffmpeg")
    try:
        media.run([ff, "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=256x144:d=0.2",
                   "-c:v", "h264_nvenc", "-f", "null", "-"], timeout=30)
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "28"]
    except Exception:
        return list(X264)


def make_proxy(path: str, out: Path, log_profile: bool) -> None:
    vf = "scale=-2:540" + ("," + LOG_PREVIEW if log_profile else "")
    tmp = out.with_suffix(".part.mp4")
    encoders = [h264_encoder()] + ([X264] if h264_encoder() != X264 else [])  # the graphics card may be busy: fall back
    for i, enc in enumerate(encoders):
        try:
            media.run([media.tool("ffmpeg"), "-v", "error", "-y", *_hwaccel(), "-i", path, "-vf", vf,
                       *enc, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
                       "-movflags", "+faststart", str(tmp)], timeout=3600)
            break
        except Exception:
            tmp.unlink(missing_ok=True)
            if i == len(encoders) - 1:
                raise
    os.replace(tmp, out)


# ---------------------------------------------------------------- driver

def analyze_clip(clip_id: int) -> dict:
    with db.session() as con:
        c = db.row(con.execute("SELECT * FROM clips WHERE id=?", (clip_id,)).fetchone())
        con.execute("UPDATE clips SET status='analyzing', error=NULL WHERE id=?", (clip_id,))
    try:
        dur = c["duration"] or 0.0
        log_p = media.is_log(c["color_profile"])
        want_proxy = config.load().get("make_proxies", True)
        proxy = config.cache_dir("proxies") / f"{clip_id}.mp4" if want_proxy else None
        frames = None
        if proxy:
            try:  # one pass over the file gives both the frames to measure and the preview copy
                frames, fps = read_frames_with_proxy(c["path"], c["width"] or 0, c["height"] or 0, dur, proxy, log_p, h264_encoder())
                if not len(frames):
                    frames = None
            except Exception:
                frames = None
        made = frames is not None
        if frames is None:
            frames, fps = read_frames(c["path"], c["width"] or 0, c["height"] or 0, dur)
        if not dur:
            dur = len(frames) / fps
        m = measure(frames, fps, log_p, dur)
        score, verdict, reasons = judge(m, dur)
        thumb = config.cache_dir("thumbs") / f"{clip_id}.jpg"
        make_thumb(c["path"], (m["best_start"] + m["best_end"]) / 2, thumb, log_p)
        if proxy and not made:
            make_proxy(c["path"], proxy, log_p)
        dh = dhash(frames[m.pop("best_frame")])
        if not m["blocked"]:
            from . import compose
            reasons = compose.add_to(m, reasons, compose.of_file(thumb))  # the framing at the clip's best moment
        with db.session() as con:
            con.execute("""UPDATE clips SET status='analyzed', score=?, verdict=?, reasons=?, metrics=?,
                           best_start=?, best_end=?, thumb=?, proxy=?, dhash=?, duration=? WHERE id=?""",
                        (score, verdict, db.dumps(reasons), db.dumps(m), m["best_start"], m["best_end"],
                         str(thumb), str(proxy) if proxy else None, dh, dur, clip_id))
        return {"id": clip_id, "score": score, "verdict": verdict}
    except Exception as e:
        with db.session() as con:
            con.execute("UPDATE clips SET status='error', error=? WHERE id=?", (str(e)[:500], clip_id))
        return {"id": clip_id, "error": str(e)}


def group_similar(shoot_id: int, max_bits: int = 8, max_gap_s: float = 900, kind: str = "video") -> int:
    """Mark near-identical takes so only the best of each group is kept automatically."""
    from .ingest import to_dt
    with db.session() as con:
        cs = db.rows(con.execute("SELECT id, src_name, dhash, score, verdict, reasons, recorded_at, camera FROM clips "
                                 "WHERE shoot_id=? AND status='analyzed' AND kind=? AND dhash IS NOT NULL",
                                 (shoot_id, kind)))
        parent = {c["id"]: c["id"] for c in cs}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for i, a in enumerate(cs):
            for b in cs[i + 1:]:
                if a["camera"] != b["camera"]:
                    continue
                if abs((to_dt(a["recorded_at"]) - to_dt(b["recorded_at"])).total_seconds()) > max_gap_s:
                    continue
                if hamming(a["dhash"], b["dhash"]) <= max_bits:
                    parent[find(a["id"])] = find(b["id"])
        groups: dict[int, list[dict]] = {}
        for c in cs:
            groups.setdefault(find(c["id"]), []).append(c)
        marked = 0
        for g in groups.values():
            if len(g) < 2:
                continue
            g.sort(key=lambda c: -(c["score"] or 0))
            best = g[0]
            for c in g[1:]:
                note = f"Very similar to {best['src_name']}, which scored higher"
                reasons = [r for r in (c["reasons"] or []) if not r.startswith("Very similar to")]
                verdict = "review" if c["verdict"] == "keep" else c["verdict"]
                new_reasons = reasons[:2] + [note] if verdict == "reject" else [note] + reasons[:2]
                con.execute("UPDATE clips SET similar_to=?, verdict=?, reasons=? WHERE id=?",
                            (best["id"], verdict, db.dumps(new_reasons), c["id"]))
                marked += 1
        return marked


def rejudge(progress: Progress = _noop) -> dict:
    """Score every analyzed video again from its stored measurements, under the current rules.
    Nothing is decoded, so it takes seconds. Your own Keep and Reject calls are not touched."""
    with db.session() as con:
        rows = db.rows(con.execute("SELECT id, duration, score, verdict, reasons, metrics FROM clips "
                                   "WHERE kind='video' AND status='analyzed' AND metrics IS NOT NULL"))
    changed = {"keep": 0, "review": 0, "reject": 0}
    moved = 0
    with db.session() as con:
        for i, r in enumerate(rows):
            m = r["metrics"] or {}
            if "steady" not in m or "focus" not in m:
                continue
            score, verdict, reasons = judge(m, float(r["duration"] or 0))
            notes = m.get("composition_notes")
            flat = [x for x in (notes if isinstance(notes, list) else list((notes or {}).values()) if isinstance(notes, dict) else [])
                    if isinstance(x, str)]
            note = next((x for x in (r["reasons"] or []) if x in flat), None)
            if note and not m.get("blocked"):
                kept = [x for x in reasons if x != "Nothing stands out either way"]
                reasons = (kept[:2] + [note]) if len(kept) >= 3 else kept + [note]
            if (score, verdict, reasons) != (r["score"], r["verdict"], r["reasons"]):
                con.execute("UPDATE clips SET score=?, verdict=?, reasons=? WHERE id=?", (score, verdict, db.dumps(reasons), r["id"]))
                if verdict != r["verdict"]:
                    moved += 1
                    changed[verdict] += 1
            if i % 500 == 0:
                progress(i, len(rows), f"Scoring clips again ({i} of {len(rows)})")
    progress(len(rows), len(rows), "Clips scored again")
    return {"clips": len(rows), "moved": moved, "now": changed}


def analyze_many(ids: list[int], progress: Progress = _noop) -> list[dict]:
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from . import photo
    out = []
    with db.session() as con:
        rows = {r["id"]: dict(r) for r in con.execute(
            f"SELECT id, src_name, kind FROM clips WHERE id IN ({','.join('?' * len(ids))})", ids)} if ids else {}
    todo = [rows[c] for c in ids if c in rows]
    done = 0
    # Several files at a time: photos first (quick), then videos.
    for kind, fn in (("photo", photo.analyze_photo), ("video", analyze_clip)):
        batch = [r for r in todo if (r["kind"] == "video") == (kind == "video")]
        if not batch:
            continue
        n = min(workers(kind), len(batch))
        progress(done, len(todo), f"Analyzing {len(batch)} {kind}{'s' if len(batch) != 1 else ''}, {n} at a time" if n > 1
                 else f"Analyzing {batch[0]['src_name']} ({done + 1} of {len(todo)})")
        pool = ThreadPoolExecutor(max_workers=n, thread_name_prefix="analyze")
        try:
            futs = {pool.submit(fn, r["id"]): r for r in batch}
            for f in as_completed(futs):
                done += 1
                res = f.result()
                if kind == "video":
                    out.append(res)
                progress(done, len(todo), f"Analyzed {futs[f]['src_name']} ({done} of {len(todo)})")
        finally:
            pool.shutdown(wait=True, cancel_futures=True)  # on Stop: files not started are left for next time
    out.sort(key=lambda r: ids.index(r["id"]) if r.get("id") in ids else 0)
    with db.session() as con:
        shoots = {r[0] for r in con.execute(
            f"SELECT DISTINCT shoot_id FROM clips WHERE id IN ({','.join('?' * len(ids))})", ids)} if ids else set()
    from . import sorting
    for s in shoots:
        group_similar(s)
        progress(len(ids), len(ids), "Sorting photos: genre, best of each set, national parks")
        sorting.sort_shoot(s)  # photo sets (bursts and recomposed shots), genres, places
    from . import speech
    if speech.ready():
        for s in shoots:
            try:
                speech.listen(s, progress=progress)  # A-roll or B-roll, and what is said
            except Exception:
                pass  # listening is an extra; the analysis stands without it
    progress(len(ids), len(ids), "Analysis done")
    return out
