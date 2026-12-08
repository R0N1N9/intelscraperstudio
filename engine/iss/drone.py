"""How a drone clip moves, a second at a time, read from the picture alone.

A drone that turns on the spot (a yaw) slides the whole picture sideways together. A drone that circles a subject
(an orbit) or flies sideways past it (a truck) moves what is near faster than what is far, or the other way: the
top and the bottom of the frame disagree. That disagreement is parallax, and it is what tells the two apart.

Each second of a clip gets one letter:

    S  static: a hover over a view
    V  vertical: rising, descending, flying forward or tilting
    O  orbit or truck: sideways with parallax
    Y  yaw: the picture pans, everything together
    J  jerky: the move changes abruptly inside the second

A cut never uses a second marked Y or J. Orbits and hovers are preferred, then smooth vertical moves.

Also here: a "dronie" (the drone starts close on a person and flies back and up) is found, with the moment the
person has shrunk to a third of how they started, so the shot can begin once the drone is already pulling away.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

from . import db, media

W, H, RATE = 192, 108, 8
RESPONSE = 0.04         # a flow sample less sure than this is dropped
GROUND = 0.10           # and the band over the ground must be this sure to count as a jerk: blur over near ground reads as spikes
STILL = 0.012           # picture-widths a second: under this in every band, the drone is holding still
UPRIGHT = 1.5           # vertical flow this many times the horizontal: a rise, a descent, a push in or a tilt
TOGETHER = 0.4          # top and bottom the same way, the slower at least this much of the faster: the whole picture slides, a yaw
JERK = 0.035            # the spread of flow change from frame to frame, within a second
BAD = "YJ"
NAMES = {"S": "static", "V": "rise", "O": "orbit", "Y": "yaw pan", "J": "jerky"}
PERSON = 0.08           # a dronie opens with a person at least this much of the frame
SHRUNK = 1 / 3          # and starts once they are this much of how they started
DRONIE_MIN = 2.0        # or this far in, whichever is later


def read(path: str, duration: float | None = None) -> np.ndarray:
    """The clip as small grey frames, eight a second."""
    cmd = [media.tool("ffmpeg"), "-v", "error", "-i", path, "-vf", f"fps={RATE},scale={W}:{H},format=gray", "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True, timeout=max(120, int((duration or 60) * 4))).stdout
    n = len(raw) // (W * H)
    return np.frombuffer(raw[:n * W * H], np.uint8).reshape(n, H, W)


def band_flow(frames: np.ndarray, rate: float = RATE) -> tuple[np.ndarray, np.ndarray]:
    """Flow between each frame and the next in the top, middle and bottom thirds: (flow[n-1, 3, 2] in picture-widths
    a second, x then y; response[n-1, 3])."""
    import cv2
    n, h, w = frames.shape
    f = frames.astype(np.float32)
    win = cv2.createHanningWindow((w, h // 3), cv2.CV_32F)
    flow, resp = np.zeros((max(0, n - 1), 3, 2), np.float32), np.zeros((max(0, n - 1), 3), np.float32)
    for i in range(n - 1):
        for b in range(3):
            a0 = b * (h // 3)
            (dx, dy), r = cv2.phaseCorrelate(f[i, a0:a0 + h // 3], f[i + 1, a0:a0 + h // 3], win)
            flow[i, b] = (dx / w * rate, dy / w * rate)
            resp[i, b] = r
    return flow, resp


def classify(frames: np.ndarray, rate: float = RATE) -> str:
    """One letter for each second of the clip."""
    flow, resp = band_flow(frames, rate)
    per = int(round(rate))
    out = []
    for s in range(0, len(flow), per):
        fl, rs = flow[s:s + per], resp[s:s + per]
        if len(fl) < max(2, per // 2):
            break
        med: list[np.ndarray | None] = []
        jerk = 0.0
        for b in range(3):
            good = rs[:, b] >= RESPONSE
            med.append(np.median(fl[good, b], axis=0) if good.sum() >= 2 else None)
            sure = rs[:, b] >= (GROUND if b == 2 else RESPONSE)
            pairs = sure[1:] & sure[:-1]
            if pairs.sum() >= 3:
                change = np.linalg.norm(fl[1:, b] - fl[:-1, b], axis=1)[pairs]
                jerk = max(jerk, float(change.std()))
        have = [m for m in med if m is not None]
        if not have:
            out.append("S")
            continue
        if jerk >= JERK:
            out.append("J")
            continue
        if all(float(np.hypot(*m)) < STILL for m in have):
            out.append("S")
            continue
        vx, vy = float(np.median([m[0] for m in have])), float(np.median([m[1] for m in have]))
        top = med[0] if med[0] is not None else med[1]         # a blank sky says nothing: the middle stands in for it
        bot = med[2] if med[2] is not None else med[1]
        spread = max(abs(float(m[0])) for m in have)
        if abs(vy) > UPRIGHT * max(abs(vx), spread if top is not None and bot is not None and top[0] * bot[0] < 0 else 0.0):
            out.append("V")
            continue
        if spread < STILL:
            out.append("V" if abs(vy) >= STILL else "S")
            continue
        if top is None or bot is None or top is bot:
            out.append("Y")                                     # only one band could be read: no parallax was seen
            continue
        a, b2 = float(top[0]), float(bot[0])
        same = a * b2 > 0 and min(abs(a), abs(b2)) >= TOGETHER * max(abs(a), abs(b2))
        out.append("Y" if same else "O")
    return "".join(out)


def top_down(frames: np.ndarray) -> bool:
    """Whether the camera looks straight down: no horizon and no sky. A sky is a top band clearly brighter and
    smoother than the ground under it."""
    if len(frames) == 0:
        return False
    f = frames[:: max(1, len(frames) // 12)].astype(np.float32)
    top, low = f[:, : H // 3], f[:, 2 * H // 3:]
    sky = top.mean() > low.mean() + 18 and top.std(axis=(1, 2)).mean() < 0.8 * low.std(axis=(1, 2)).mean()
    return not bool(sky)


def _subject(frame: np.ndarray) -> float:
    """How much of the frame the thing in the middle takes: the largest patch that stands out from the picture
    around it and reaches the middle of the frame. 0 when nothing does."""
    import cv2
    f = frame.astype(np.float32)
    edge = np.concatenate([f[:6].ravel(), f[-6:].ravel(), f[:, :8].ravel(), f[:, -8:].ravel()])
    base = float(np.median(edge))
    mad = float(np.median(np.abs(edge - base))) or 1.0
    mask = (np.abs(f - base) > max(28.0, 3.0 * mad)).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    h, w = f.shape
    mid = set(np.unique(lab[h // 4: 3 * h // 4, w // 4: 3 * w // 4])) - {0}
    return max((float(stats[i, cv2.CC_STAT_AREA]) for i in mid), default=0.0) / (h * w)


def dronie(frames: np.ndarray, rate: float = RATE) -> float | None:
    """Where a dronie should start, in seconds, or None when the clip is not one. It opens with a person large in
    the frame, who then shrinks as the drone pulls away; the shot starts once they are a third of how they began,
    and not before two seconds in."""
    if len(frames) < 2 * rate:
        return None
    size = np.array([_subject(f) for f in frames])
    first = float(np.median(size[: max(2, int(rate // 2))]))
    if first < PERSON:
        return None
    small = size <= SHRUNK * first
    at = next((i for i in range(len(size)) if small[i:i + int(rate)].all() and len(small[i:i + int(rate)]) >= int(rate // 2)), None)
    if at is None:
        return None
    return round(max(DRONIE_MIN, at / rate), 2)


# ---------------------------------------------------------------- choosing a stretch of a clip

def clean_runs(moves: str) -> list[tuple[int, int]]:
    """The stretches of a clip, in whole seconds [a, b), that hold no yaw and no jerk."""
    out, i = [], 0
    while i < len(moves):
        if moves[i] not in BAD:
            j = i
            while j < len(moves) and moves[j] not in BAD:
                j += 1
            out.append((i, j))
            i = j
        else:
            i += 1
    return out


def ok(moves: str | None, start: float, need: float) -> bool:
    """Whether `need` seconds from `start` hold no yaw and no jerk. A clip that was never read is taken as it is."""
    if not moves:
        return True
    a, b = int(start), min(len(moves), int(np.ceil(start + need - 1e-6)))
    return not any(ch in BAD for ch in moves[a:b])


def room(moves: str | None, duration: float, after: float = 0.0) -> float:
    """The longest stretch a shot could use: all of the clip when it was never read."""
    if not moves:
        return max(0.0, duration - after)
    runs = [(max(a, after), min(b, duration)) for a, b in clean_runs(moves)]
    return max((b - a for a, b in runs if b > a), default=0.0)


def rank(moves: str, start: float, need: float) -> float:
    """How good a stretch is, 0 to 1: orbits and hovers best, then smooth vertical moves."""
    part = moves[int(start):max(int(start) + 1, int(np.ceil(start + need - 1e-6)))]
    if not part:
        return 0.0
    return sum({"O": 1.0, "S": 0.9, "V": 0.6}.get(ch, 0.0) for ch in part) / len(part)


def pick(moves: str | None, duration: float, need: float, want: float, after: float = 0.0) -> float | None:
    """Where a shot of `need` seconds should start: the clean stretch that is most orbit and hover, nearest `want`.
    None when no clean stretch is long enough."""
    if need > duration - after + 1e-6:
        return None
    hi = duration - need
    if not moves:
        return round(min(max(after, want), hi), 3)
    spots = [after + 0.25 * k for k in range(int(max(0.0, hi - after) / 0.25) + 1)] or [after]
    fit = [t for t in spots if ok(moves, t, need)]
    if not fit:
        return None
    return round(min(fit, key=lambda t: (-round(rank(moves, t, need), 1), abs(t - want), t)), 3)


def kind(moves: str | None, start: float, need: float) -> str | None:
    """A word for what the shot does: orbit, static or rise."""
    if not moves:
        return None
    part = moves[int(start):max(int(start) + 1, int(np.ceil(start + need - 1e-6)))]
    if not part:
        return None
    best = max("OSVYJ", key=lambda ch: (part.count(ch), -"OSVYJ".index(ch)))
    return NAMES[best]


# ---------------------------------------------------------------- reading the library's drone clips

def _todo(ids: list[int] | None = None) -> list[dict]:
    from . import story
    with db.session() as con:
        rows = db.rows(con.execute("SELECT * FROM clips WHERE kind='video' AND status='analyzed'"))
    want = set(ids) if ids is not None else None
    return [c for c in rows if "drone_moves" not in (c["metrics"] or {}) and (want is None or c["id"] in want) and story._aerial(c)]


def waiting() -> int:
    return len(_todo())


def measure(progress=lambda *a: None, ids: list[int] | None = None) -> dict:
    """Read how each drone clip moves and keep it with the clip. Reads each file once; changes no file."""
    todo = _todo(ids)
    done = missing = 0
    for i, c in enumerate(todo):
        progress(i, len(todo), f"Drone moves · {Path(c['path']).name}")
        if not Path(c["path"]).exists():
            missing += 1
            continue
        try:
            frames = read(c["path"], c.get("duration"))
            if len(frames) < 2:
                raise ValueError("no frames")
            m = {**(c["metrics"] or {}), "drone_moves": classify(frames), "top_down": top_down(frames)}
            start = dronie(frames)
            if start is not None:
                m["dronie"] = start
        except Exception:  # noqa: BLE001  one unreadable file does not stop the rest
            missing += 1
            continue
        with db.session() as con:
            con.execute("UPDATE clips SET metrics=? WHERE id=?", (db.dumps(m), c["id"]))
        done += 1
    progress(len(todo), len(todo), f"Drone moves read in {done} clips")
    return {"measured": done, "not_read": missing}
