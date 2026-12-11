"""Composition: a rough, explainable read of how a frame is arranged.

Three things are measured, on this PC:

- the horizon: a long, nearly level line that is not quite level reads as a mistake;
- the subject: a small open model (U2-Net, 4.6 MB, shipped with the app) marks the main subject;
  the check is whether it sits on a third or the centre line, or is cut off by the edge of the frame;
- where the horizon divides the picture (a third reads calmer than the exact middle).

Composition is a matter of taste and these are rules of thumb, so the result never rejects a
shot on its own. It is shown with its reasons, and it helps choose between similar shots.
"""
from __future__ import annotations

import functools
import importlib.util
from pathlib import Path

import cv2
import numpy as np

SIDE = 480            # frames are judged at this width
NEUTRAL = 70          # nothing to praise or fault
TILT_OK = 0.8         # degrees; below this a horizon counts as level
SURE, SOFT = 0.93, 0.30  # how crisp the subject's outline must be before it is judged (set on real photos)
HZ_STEP, HZ_STANDOUT, HZ_THIRDS, HZ_EVEN = 80.0, 8.0, 0.8, 20.0   # what counts as a horizon (set on real photos)
TILT_MAX = 6.0        # steeper than this is a slope or a deliberate angle, not a crooked horizon


MODEL = Path(__file__).parent / "data" / "u2netp.onnx"   # U2-Net (small), Apache-2.0: marks the main subject of a picture


def subject_model() -> bool:
    return MODEL.exists() and importlib.util.find_spec("onnxruntime") is not None


@functools.lru_cache(maxsize=1)
def _net():
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    return ort.InferenceSession(str(MODEL), opts, providers=["CPUExecutionProvider"])


def subject_mask(bgr: np.ndarray) -> np.ndarray:
    """Where the main subject is, 0..1, at 320 x 320."""
    rgb = cv2.cvtColor(cv2.resize(bgr, (320, 320), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB).astype(np.float32)
    rgb = rgb / max(float(rgb.max()), 1e-6)
    x = ((rgb - (0.485, 0.456, 0.406)) / (0.229, 0.224, 0.225)).transpose(2, 0, 1)[None].astype(np.float32)
    net = _net()
    m = net.run(None, {net.get_inputs()[0].name: x})[0][0, 0]
    return (m - m.min()) / max(float(m.max() - m.min()), 1e-6)


def _subject(mask: np.ndarray) -> dict | None:
    """The one thing the picture is of, if there is one: where it is, how big, and which edges cut it."""
    on = (mask >= 0.5).astype(np.uint8)
    n, labels, stats, cents = cv2.connectedComponentsWithStats(on, 8)
    if n < 2:
        return None
    i = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    part = labels == i
    area = float(part.mean())
    if area < 0.004 or area > 0.60 or part.sum() < 0.6 * on.sum():
        return None  # a speck, a frame-filling scene, or several things competing: no single subject
    sure = float(mask[on > 0].mean())
    soft = float(((mask > 0.15) & (mask < 0.85)).sum() / max(int(on.sum()), 1))
    if sure < SURE or soft > SOFT:
        return None  # a vague patch of scenery (a hillside, a cloud), not a subject with an outline
    h, w = mask.shape
    x, y, bw, bh = (int(stats[i, k]) for k in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
    cut = []
    if area <= 0.35:  # a tight close-up runs off the frame on purpose
        if part[:, 0].sum() >= 0.3 * bh:
            cut.append("left")
        if part[:, -1].sum() >= 0.3 * bh:
            cut.append("right")
        if part[0, :].sum() >= 0.3 * bw:
            cut.append("top")
        # the bottom edge is left out: people and animals are often framed from the waist or chest up
    return {"x": round(float(cents[i][0]) / w, 3), "y": round(float(cents[i][1]) / h, 3), "area": round(area, 3), "cut": cut,
            "box": [round(x / w, 3), round(y / h, 3), round((x + bw) / w, 3), round((y + bh) / h, 3)]}


def _line_strength(gy: np.ndarray, deg: float) -> np.ndarray:
    """For a line at this angle through each row: the average step in brightness and colour across it, all along
    the frame. A horizon steps the same way along its whole length; texture steps both ways and cancels out."""
    h, w = gy.shape[:2]
    t = float(np.tan(np.radians(deg)))
    sheared = cv2.warpAffine(gy, np.float32([[1, 0, 0], [-t, 1, t * w / 2]]), (w, h), flags=cv2.INTER_LINEAR)
    return np.linalg.norm(sheared[:, w // 12: w - w // 12].mean(axis=1), axis=1)


def _horizon(img: np.ndarray, gray: np.ndarray, explain: bool = False) -> dict | None:
    """A true horizon: one straight, nearly level line right across the frame, with open sky above it and open
    water or land below. Gives its tilt in degrees (+ = right side lower) and height (0 top .. 1 bottom).
    Ridges, roofs, bridges and tree lines are ignored: when in doubt, nothing is reported."""
    sw = 240
    small = cv2.resize(img, (sw, max(8, round(img.shape[0] * sw / img.shape[1]))), interpolation=cv2.INTER_AREA)
    lab = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32), (0, 0), 1.2)
    h, w = lab.shape[:2]
    gy = cv2.Sobel(lab, cv2.CV_32F, 0, 1, ksize=3)
    lo, hi = int(0.15 * h), int(0.85 * h)
    degs = np.arange(-TILT_MAX - 1, TILT_MAX + 1.01, 0.25)
    grid = np.stack([_line_strength(gy, float(d))[lo:hi] for d in degs])
    prof = grid.max(axis=0)
    peaks = [r for r in range(len(prof)) if prof[r] >= 0.4 * prof.max() and prof[r] == prof[max(r - 3, 0): r + 4].max()]
    tried = []
    # of the strong lines, the highest one that qualifies: below the horizon there are waves, shores and reflections
    for row0 in peaks[:6]:
        deg = float(degs[int(grid[:, row0].argmax())])
        fine = np.arange(deg - 0.25, deg + 0.251, 0.05)
        near = np.stack([_line_strength(gy, float(d))[lo + max(row0 - 2, 0): lo + row0 + 3] for d in fine])
        k = np.unravel_index(int(near.argmax()), near.shape)
        deg, strength, row = float(fine[k[0]]), float(near.max()), lo + max(row0 - 2, 0) + int(k[1])
        standout = strength / float(np.median(_line_strength(gy, deg)[lo:hi]) + 1e-3)
        xs = np.arange(w // 12, w - w // 12)
        ys = row + (xs - w / 2) * np.tan(np.radians(deg))
        # the step must be there along the whole line, not just on one side of the frame
        at = np.clip(np.round(ys).astype(int), 1, h - 2)
        step = np.stack([gy[at + d, xs] for d in (-1, 0, 1)]).mean(axis=0)            # per column, 3 channels
        whole = step.mean(axis=0)
        thirds = [float(part.mean(axis=0) @ whole) / float(whole @ whole + 1e-6) for part in np.array_split(step, 3)]
        # and the bands just above and below it must each look the same from left to right (open sky, open water)
        band = max(3, int(0.06 * h))
        up = np.clip(ys[None, :] - np.arange(3, 3 + band)[:, None], 0, h - 1).astype(int)
        dn = np.clip(ys[None, :] + np.arange(3, 3 + band)[:, None], 0, h - 1).astype(int)
        even = max(float(np.linalg.norm(lab[up, xs].mean(axis=0).std(axis=0))), float(np.linalg.norm(lab[dn, xs].mean(axis=0).std(axis=0))))
        f = {"tilt": round(deg, 1), "y": round(row / h, 3), "strength": round(strength, 1), "standout": round(standout, 1),
             "thirds": round(min(thirds), 2), "even": round(even, 1)}
        tried.append(f)
        if (abs(deg) <= TILT_MAX and strength >= HZ_STEP and standout >= HZ_STANDOUT and min(thirds) >= HZ_THIRDS
                and even <= HZ_EVEN):
            return f
    return {"tried": tried} if explain else None


def measure(bgr: np.ndarray) -> dict:
    """Composition 0-100 with the reasons for it."""
    h, w = bgr.shape[:2]
    s = SIDE / w
    img = cv2.resize(bgr, (SIDE, max(2, round(h * s))), interpolation=cv2.INTER_AREA) if w > SIDE else bgr
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    score, good, bad = float(NEUTRAL), [], []

    hz = _horizon(img, gray)
    if hz:
        t = abs(hz["tilt"])
        if t < TILT_OK:
            score += 8
            good.append("Level horizon")
        else:
            score -= min(26.0, 4.0 + 5.0 * t)
            bad.append(f"Horizon tilts {t:.1f}° (lower on the {'right' if hz['tilt'] > 0 else 'left'})")
        if min(abs(hz["y"] - 1 / 3), abs(hz["y"] - 2 / 3)) < 0.07:
            score += 6
            good.append("Horizon on a third")
        elif abs(hz["y"] - 0.5) < 0.04:
            score -= 5
            bad.append("Horizon splits the frame in half")

    sub = None
    if subject_model():
        try:
            sub = _subject(subject_mask(img))
        except Exception:
            sub = None  # a broken install must not stop the analysis
    if sub:
        thirds = [(x, y) for x in (1 / 3, 2 / 3) for y in (1 / 3, 2 / 3)]
        d_third = min(float(np.hypot(sub["x"] - x, sub["y"] - y)) for x, y in thirds)
        d_centre = abs(sub["x"] - 0.5)
        if sub["cut"]:
            score -= 18
            bad.append(f"Subject is cut off at the {' and '.join(sub['cut'])} edge")
        elif d_third < 0.09:
            score += 16
            good.append("Subject sits on a third")
        elif d_centre < 0.05:
            score += 10
            good.append("Subject is centred")
        elif sub["area"] <= 0.25 and (min(sub["box"][0], 1 - sub["box"][2]) < 0.03 or sub["box"][1] < 0.03):
            score -= 10
            bad.append("Subject is tight against the edge of the frame")
        elif min(abs(sub["x"] - 1 / 3), abs(sub["x"] - 2 / 3)) < 0.06:
            score += 12
            good.append("Subject sits on a third")
    out = {"score": int(round(float(np.clip(score, 0, 100)))), "notes": bad + good, "good": good, "bad": bad}
    if hz:
        out["tilt"] = hz["tilt"]
        out["horizon_y"] = hz["y"]
    if sub:
        out["subject"] = [sub["x"], sub["y"]]
    return out


def of_file(path) -> dict | None:
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    return measure(img) if img is not None else None


def add_to(metrics: dict, reasons: list[str], comp: dict | None) -> list[str]:
    """Record a composition read in a clip's metrics and put its main point among the reasons shown."""
    if not comp:
        return reasons
    metrics["composition"] = comp["score"]
    metrics["composition_notes"] = comp["notes"]
    if "tilt" in comp:
        metrics["tilt"] = comp["tilt"]
    if "subject" in comp:
        metrics["subject"] = comp["subject"]
    note = (comp["bad"] or comp["good"] or [None])[0]
    if not note:
        return reasons
    kept = [r for r in reasons if r != "Nothing stands out either way"]
    return (kept[:2] + [note]) if len(kept) >= 3 else kept + [note]


def _subject_todo() -> list[dict]:
    from . import db
    with db.session() as con:
        rows = db.rows(con.execute("SELECT id, thumb, metrics FROM clips WHERE status='analyzed' AND thumb IS NOT NULL"))
    return [c for c in rows if "subject" not in (c["metrics"] or {}) and not (c["metrics"] or {}).get("subject_v")]


def subjects_waiting() -> int:
    """How many clips and photos were analyzed before the place of the subject was kept."""
    return len(_subject_todo()) if subject_model() else 0


def find_subjects(progress=lambda done, total, msg: None) -> dict:
    """Note where the subject is in clips and photos analyzed before that was kept, so vertical and square videos
    can be cropped around it. Looks at the small picture the app already made of each one: no drive needs to be
    connected and no file of yours is read or changed."""
    from . import db
    todo = _subject_todo() if subject_model() else []
    found = missing = 0
    for i, c in enumerate(todo):
        if i % 25 == 0:
            progress(i, len(todo), f"Finding the subject · {i} of {len(todo)}")
        m = dict(c["metrics"] or {})
        img = cv2.imread(str(c["thumb"])) if Path(str(c["thumb"])).is_file() else None
        if img is None:
            missing += 1
            continue
        try:
            sub = _subject(subject_mask(img))
        except Exception:  # noqa: BLE001 - one picture that cannot be read does not stop the rest
            missing += 1
            continue
        m["subject_v"] = 1
        if sub:
            m["subject"] = [sub["x"], sub["y"]]
            found += 1
        with db.session() as con:
            con.execute("UPDATE clips SET metrics=? WHERE id=?", (db.dumps(m), c["id"]))
    progress(len(todo), len(todo), f"Subject found in {found} of {len(todo)}")
    return {"looked_at": len(todo) - missing, "found": found, "not_read": missing}
