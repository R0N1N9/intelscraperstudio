"""Trip vlog: one edit of a whole trip, made by rules alone.

Point it at a date range, a set of shoots or one shoot and it curates: the best film of every part of the trip,
strictly in the order it happened, laid onto the shape of one song. Nothing here asks a model anything. It goes by
what the catalog already holds (scores and metrics, best moments, camera moves, look-alike hashes, GPS, EXIF) and
by the song's own sound. The same footage and settings always give the same edit, and every choice is written
into the plan (why a shot is in, which subject group it belongs to, which part of the song it fills).

The rules, in short:
  * film is the edit, from the ground and from the air; photos are 5% of the time on screen at most: a quick run
    only for a part of the trip nobody filmed, and one to three on their own, each shown as a card on white;
  * a burst of photos gives one frame, the one where the person stands nearest the middle;
  * device clocks are set right, then everything runs day by day and place by place; nothing is moved to suit
    the music. Each place opens on its best view from the air;
  * the song is read for its quiet opening, its drops, its breakdowns and its dropouts, and shot lengths follow:
    long slow holds through the opening and the breakdowns, four beats a shot in a drop, a dip to black across
    a dropout with the next shot cutting in hard as the music returns;
  * film shot at 50 frames a second or more plays at half speed where the song is quiet, on the first shot of
    a drop, after a dip and at the close;
  * cuts are matched on the camera's move where the footage allows;
  * a subject is used once; every cut lands on the frame nearest its beat or half-beat;
  * the title sits on the first drop, a caption names each place, the credits close the last shot.
"""
from __future__ import annotations

import math
import subprocess
from collections import Counter
from datetime import datetime
from pathlib import Path

import numpy as np

from . import analyze, config, db, drone, ingest, media, photo, story
from . import shape as shape_lib

FPS = story.FPS
MUSICALITY = ("calm", "balanced", "lively")     # how much the cutting plays with the song
JUMPS = 4               # quick cuts in a burst: half a beat each, jumping forward inside the same shot
JUMP_SKIP = 0.6         # seconds of the clip skipped at each jump, so every cut shows a new moment
PLACE_KM = 3.0          # GPS fixes this close together are one place
BORROW_HOURS = 2.0      # a clip with no GPS takes the place of the nearest GPS-tagged clip filmed within this long
GAP_MINUTES = 90.0      # with no place to go by, a pause this long starts a new scene
DAY_HOURS = 6.0         # back at the same place after this long (the next day, say) is a new scene
DUP_BITS = 10           # look-alike hashes this close are one subject
ANGLE_BITS = 20         # two drone shots may follow one another only when they look at least this different
CLOCK_STEP, CLOCK_SPAN, CLOCK_NEAR = 1800.0, 14 * 3600.0, 1800.0
MAX_SECONDS = 240.0
TITLE_HOLD = 4.5
DROP_BEATS = 4          # a shot in a drop
GROOVE_BEATS = 4        # a shot while the song moves along between drops
GROOVE_SLOW = 2         # and in a song slower than about 100 beats a minute, where four beats would drag
SLOW_SONG = 0.6         # seconds a beat from which a song counts as that slow
BREAK_BEATS = 8         # a hold in a breakdown
FINAL_BEATS = 8         # the last shot is held at least this long
DRONE_SHARE = 0.28      # of a place's shots, about this many are from the air when it has them
PHOTO_SHARE = 0.08      # photos take at most this much of the time on screen
HERO_MAX = 3            # photos shown on their own: three when the trip has them, each from a different place
HERO_SCORE = 60         # and only ones scored at least this
HERO_BEATS = 2          # a photo on its own is held this long on its card
HERO_FOCUS, HERO_LIGHT = 45, 25     # and is never a soft or a dim one
RUN_MAX = 7             # photos in the run that stands for a part of the trip with no film
RUN_HOLD = 2            # the first and the last photo of a run are held this many beats; the ones between cut every half beat
FILM_KEEPS = 4          # half-beats a film shot keeps when photos take time from it
DRONE_MIN = 2.0         # a drone clip needs this long without a yaw or a jerk to be used at all
BURST_GAP, BURST_MIN = 2.5, 4   # photos from one device this close together, this many or more, are a burst
OFF_CENTRE = 0.25       # and a frame whose subject is further than this from the middle is never the one kept
BODY_MIN = 0.1          # the subject is at least this tall, as a part of the frame's height: smaller is not a person
CENTRED = 0.13          # a burst frame's subject is this near the middle of the frame, as a part of its width
LOUDNESS = -13.0        # LUFS, with the true peak at or under -1 dBTP
SCALE = {0: "wide", 1: "medium", 2: "detail"}


def _stamp(c: dict) -> float | None:
    try:
        return ingest.to_dt(c["recorded_at"]).timestamp() if c.get("recorded_at") else None
    except Exception:  # noqa: BLE001
        return None


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    la, lb = math.radians(a[0]), math.radians(b[0])
    x = math.radians(b[1] - a[1]) * math.cos((la + lb) / 2)
    return 6371.0 * math.hypot(x, lb - la)


def _gps(c: dict) -> tuple[float, float] | None:
    try:
        if c.get("lat") is None or c.get("lon") is None:
            return None
        lat, lon = float(c["lat"]), float(c["lon"])
        return (lat, lon) if (lat or lon) else None
    except (TypeError, ValueError):
        return None


def device(c: dict) -> str:
    return str(c.get("camera") or "Unknown camera")


def source(c: dict) -> str:
    """Which of the three parts of the mix a file is: drone film, camera film or a photo."""
    return "photo" if c["kind"] == "photo" else "drone" if story._aerial(c) else "camera"


# ---------------------------------------------------------------- device clocks

def clock_offsets(clips: list[dict]) -> dict[str, float]:
    """How many seconds each device's clock is off, to add to its times. The device with the most GPS-tagged files
    is taken as right (GPS sets its clock). Another device was at the same places at the same times, so the shift
    that puts the most of its files within half an hour of a file from that device is its offset. A shift is only
    believed when it clearly beats leaving the clock alone, and photo EXIF that states its own UTC offset is
    already folded into the stored time."""
    by: dict[str, list[float]] = {}
    fixes: Counter = Counter()
    for c in clips:
        t = _stamp(c)
        if t is None:
            continue
        by.setdefault(device(c), []).append(t)
        fixes[device(c)] += _gps(c) is not None
    out = {d: 0.0 for d in by}
    if not fixes or not max(fixes.values()):
        return out
    ref = min(by, key=lambda d: (-fixes[d], d))
    base = np.array(sorted(by[ref]))

    def gaps(ts: np.ndarray, off: float) -> np.ndarray:
        i = np.clip(np.searchsorted(base, ts + off), 1, len(base) - 1)
        return np.minimum(np.abs(base[i] - ts - off), np.abs(base[i - 1] - ts - off))

    def near(ts: np.ndarray, off: float) -> int:
        return int(np.count_nonzero(gaps(ts, off) <= CLOCK_NEAR))

    def apart(ts: np.ndarray, off: float) -> int:   # minutes between its files and the nearest of the other device's, at their closest
        g = gaps(ts, off)
        return int(round(float(np.mean(g[g <= CLOCK_NEAR])) / 60)) if np.any(g <= CLOCK_NEAR) else 10 ** 6

    for d, ts in by.items():
        if d == ref or len(ts) < 3 or len(base) < 2:
            continue
        ts = np.array(sorted(ts))
        steps = [k * CLOCK_STEP for k in range(-int(CLOCK_SPAN // CLOCK_STEP), int(CLOCK_SPAN // CLOCK_STEP) + 1)]
        # the most files brought beside the other device's; then the closest fit, a whole hour (a time zone), the smaller shift
        best = max(steps, key=lambda o: (near(ts, o), -apart(ts, o), o % 3600 == 0, -abs(o), o))
        if best and near(ts, best) >= near(ts, 0.0) + max(2, math.ceil(0.2 * len(ts))):
            out[d] = float(best)
    return out


# ---------------------------------------------------------------- quality without the steadiness of some cameras

def flat_steady(clips: list[dict]) -> set[str]:
    """Devices whose steadiness reading says nothing: the same, or about nothing, on every clip they shot. (Some
    cameras stabilise in a way the measure cannot see, so a tripod shot and a handheld one both read zero.)"""
    seen: dict[str, list[float]] = {}
    for c in clips:
        m = c.get("metrics") if isinstance(c.get("metrics"), dict) else {}
        if c["kind"] == "video" and m.get("steady") is not None:
            seen.setdefault(device(c), []).append(float(m["steady"]))
    return {d for d, v in seen.items() if len(v) >= 3 and (max(v) <= 8 or max(v) - min(v) <= 3)}


def quality(c: dict, flat: set[str]) -> float:
    """A clip's score for this edit. Where the device's steadiness reading says nothing, it is left out of the sum."""
    m = c.get("metrics") if isinstance(c.get("metrics"), dict) else {}
    if c["kind"] == "video" and device(c) in flat and m.get("focus") is not None and m.get("light") is not None:
        return round((0.42 * float(m["focus"]) + 0.20 * float(m["light"])) / 0.62, 1)
    return float(c.get("score") or (40 if c["kind"] == "photo" else 0))


def usable(c: dict, flat: set[str], look: bool = True) -> bool:
    """Whether a file may go into the edit. A clip the analysis turned down only for the steadiness of such a
    device is back in; your own "reject" always stands."""
    if story._usable(c):
        return True
    if c["kind"] != "video" or device(c) not in flat or c.get("user_verdict") == "reject":
        return False
    return bool(c.get("status") == "analyzed" and c.get("best_end") and c.get("similar_to") is None
                and c.get("path") and (not look or Path(c["path"]).exists()))


def scale_of(c: dict) -> int:
    """How wide a shot is, without looking at it: 0 wide, 1 medium, 2 detail. A drone is wide; otherwise the lens
    says (35 mm equivalent: under 28 wide, over 70 detail)."""
    if c["kind"] == "video" and story._aerial(c):
        return 0
    meta = c.get("meta") if isinstance(c.get("meta"), dict) else {}
    try:
        f = float(meta.get("focal_35mm") or 0) or float(meta.get("focal_mm") or 0) * 1.5
    except (TypeError, ValueError):
        f = 0.0
    return 1 if not f else 0 if f < 28 else 2 if f > 70 else 1


# ---------------------------------------------------------------- places, scenes and subjects

def set_places(items: list[dict]) -> None:
    """Give every item a place: its own GPS fix, or that of the nearest-in-time file that has one. Files with
    neither fall into scenes by the pauses between them. Items must be in time order."""
    spots: list[dict] = []
    for k in items:
        if k["gps"] is None:
            continue
        hit = next((s for s in spots if _km(s["at"], k["gps"]) <= PLACE_KM), None)
        if hit is None:
            hit = {"id": f"p{len(spots) + 1}", "at": k["gps"], "n": 0}
            spots.append(hit)
        hit["at"] = ((hit["at"][0] * hit["n"] + k["gps"][0]) / (hit["n"] + 1), (hit["at"][1] * hit["n"] + k["gps"][1]) / (hit["n"] + 1))
        hit["n"] += 1
        k["place"], k["place_from"] = hit["id"], "gps"
    fixed = [k for k in items if k.get("place")]
    times = np.array([k["t"] for k in fixed])
    loose, last = 0, None
    for k in items:
        if k.get("place"):
            last = None
            continue
        if len(fixed):
            i = int(np.argmin(np.abs(times - k["t"])))
            if abs(times[i] - k["t"]) <= BORROW_HOURS * 3600:
                k["place"], k["place_from"] = fixed[i]["place"], "nearest"
                last = None
                continue
        if last is None or k["t"] - last > GAP_MINUTES * 60:
            loose += 1
        k["place"], k["place_from"] = f"t{loose}", "time"
        last = k["t"]


def set_subjects(items: list[dict]) -> None:
    """Group look-alikes: files from one place whose hashes are close, or that the analysis already set together,
    are one subject. Each item gets `dup` (the group) and the plan carries it as `dup_group`."""
    head = {k["id"]: k["id"] for k in items}

    def find(i: int) -> int:
        while head[i] != i:
            head[i] = head[head[i]]
            i = head[i]
        return i

    def join(a: int, b: int) -> None:
        a, b = find(a), find(b)
        if a != b:
            head[max(a, b)] = min(a, b)

    by_place: dict[str, list[dict]] = {}
    for k in items:
        by_place.setdefault(k["place"], []).append(k)
        for other in (k["c"].get("similar_to"), k["c"].get("set_id")):
            if other in head:
                join(k["id"], other)
    for group in by_place.values():
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                if a["hash"] and b["hash"] and a["kind"] == b["kind"] and analyze.hamming(a["hash"], b["hash"]) <= DUP_BITS:
                    join(a["id"], b["id"])
    for k in items:
        k["dup"] = f"g{find(k['id'])}"


def scenes_of(items: list[dict]) -> list[list[dict]]:
    """Runs of one place, in time order. A place gone back to later, or the next day, is a new scene."""
    out: list[list[dict]] = []
    for k in items:
        if out and out[-1][0]["place"] == k["place"] and k["t"] - out[-1][-1]["t"] <= DAY_HOURS * 3600:
            out[-1].append(k)
        else:
            out.append([k])
    return out


# ---------------------------------------------------------------- a calm window inside a clip

def probe(path: str, a: float, span: float, rate: int = 6) -> tuple[np.ndarray, np.ndarray] | None:
    """How much the picture changes and how sharp it is, `rate` times a second from `a` for `span` seconds."""
    w, h = 96, 54
    try:
        raw = subprocess.run([media.tool("ffmpeg"), "-v", "error", "-ss", f"{max(0.0, a):.3f}", "-t", f"{span:.3f}", "-i", path,
                              "-vf", f"fps={rate},scale={w}:{h},format=gray", "-f", "rawvideo", "-"],
                             capture_output=True, timeout=60).stdout
    except Exception:  # noqa: BLE001
        return None
    n = len(raw) // (w * h)
    if n < 4:
        return None
    f = np.frombuffer(raw[:n * w * h], np.uint8).reshape(n, h, w).astype(np.float32)
    move = np.concatenate([[0.0], np.abs(f[1:] - f[:-1]).mean(axis=(1, 2))])
    lap = 4 * f[:, 1:-1, 1:-1] - f[:, :-2, 1:-1] - f[:, 2:, 1:-1] - f[:, 1:-1, :-2] - f[:, 1:-1, 2:]
    return move, lap.var(axis=(1, 2))


def rough(move: np.ndarray, sharp: np.ndarray) -> np.ndarray:
    """Which sampled moments are a whip-pan (the picture jumps) or a zoom or focus blur (the sharpness drops)."""
    return (move > max(3.0 * float(np.median(move)), 12.0)) | (sharp < 0.4 * float(np.median(sharp)))


def calm_start(c: dict, need: float, look: bool = True, rate: int = 6, seen: dict | None = None) -> tuple[float, int]:
    """Where in a clip a shot using `need` seconds of it should start: on its best moment, moved off any whip-pan
    or blur. Returns the start and how many rough moments are still inside (0 when it is clean). `seen` keeps what
    was read of each clip, so `stays_calm` can answer for another in-point without opening the file again."""
    dur = float(c.get("duration") or 0)
    a, b = story.best_window(c)
    mid = (a + b) / 2
    start = max(0.0, min(dur - need, mid - need / 2)) if dur > need else 0.0
    if not look or dur <= need + 0.4:
        return round(start, 3), 0
    lo = max(0.0, min(a, start) - 2.0)
    hi = min(dur, max(b, start + need) + 2.0)
    got = probe(c["path"], lo, hi - lo, rate)
    if got is None:
        return round(start, 3), 0
    bad = rough(*got)
    if seen is not None:
        seen[c["id"]] = (lo, rate, bad)
    n = max(1, int(round(need * rate)))
    if len(bad) <= n:
        return round(start, 3), int(bad.sum())
    runs = np.convolve(bad.astype(np.int32), np.ones(n, np.int32), "valid")
    want = int(round((start - lo) * rate))
    i = min(range(len(runs)), key=lambda j: (int(runs[j]), abs(j - want), j))
    return round(min(max(0.0, dur - need), lo + i / rate), 3), int(runs[i])


def stays_calm(c: dict, start: float, need: float, seen: dict | None) -> bool:
    """Whether `need` seconds of a clip from `start` lie inside the clip and, where it was read, hold no whip-pan
    or blur."""
    if start < -1e-6 or start + need > float(c.get("duration") or 0) + 1e-6:
        return False
    got = (seen or {}).get(c["id"])
    if got is None:
        return True
    lo, rate, bad = got
    i, j = int(round((start - lo) * rate)), int(round((start + need - lo) * rate))
    if i < 0 or j > len(bad):
        return False        # outside what was looked at
    return not bad[i:j].any()


# ---------------------------------------------------------------- bursts of photos: one frame of each

def bursts_of(photos: list[dict]) -> list[list[dict]]:
    """Runs of photos one device shot in quick succession (someone walking into the frame on a timer or a remote)."""
    out: list[list[dict]] = []
    by: dict[str, list[dict]] = {}
    for k in sorted(photos, key=lambda k: (k["t"], k["id"])):
        by.setdefault(device(k["c"]), []).append(k)
    for run in by.values():
        cur = [run[0]] if run else []
        for k in run[1:]:
            if k["t"] - cur[-1]["t"] <= BURST_GAP:
                cur.append(k)
            else:
                if len(cur) >= BURST_MIN:
                    out.append(cur)
                cur = [k]
        if len(cur) >= BURST_MIN:
            out.append(cur)
    return sorted(out, key=lambda b: (b[0]["t"], b[0]["id"]))


def burst_boxes(frames: list[np.ndarray]) -> list[dict]:
    """Where the person is in each frame of a burst: [{"i", "cx", "w", "h", "edge" (off a side of the frame), "cut"
    (head or feet off the top or bottom), "box" (x0, y0, x1, y1 as parts of the frame), "sharp"}], one for each frame
    somebody is in. The empty view is what stays the same through the
    series (the median "background plate"); what differs from it in a frame is the person. `sharp` is the variance
    of the Laplacian inside the person's box: how crisp their edges are."""
    if len(frames) < 3:
        return []
    stack = np.stack([f.astype(np.float32) for f in frames])
    back = np.median(stack, axis=0)
    h, w = back.shape
    found = []
    for i, f in enumerate(stack):
        diff = np.abs(f - back)
        mask = diff > max(18.0, 3.0 * float(np.median(diff)))
        cols = np.flatnonzero(mask.sum(axis=0) >= max(2, 0.04 * h))     # columns the person stands in
        if cols.size < max(2, 0.02 * w):
            continue                                                     # nobody in this frame
        x0, x1 = int(cols[0]), int(cols[-1])
        rows = np.flatnonzero(mask[:, x0:x1 + 1].sum(axis=1) >= 1)
        y0, y1 = int(rows[0]), int(rows[-1])
        found.append({"i": i, "cx": (x0 + x1 + 1) / 2 / w, "w": (x1 - x0 + 1) / w, "h": (y1 - y0 + 1) / h,
                      "edge": x0 <= 0.02 * w or x1 >= 0.98 * w - 1, "cut": y0 <= 0.02 * h or y1 >= 0.98 * h - 1, "box": (x0 / w, y0 / h, (x1 + 1) / w, (y1 + 1) / h),
                      "sharp": sharpness(f, (x0 / w, y0 / h, (x1 + 1) / w, (y1 + 1) / h))})
    return found


def sharpness(img: np.ndarray, box: tuple[float, float, float, float]) -> float:
    """How crisp the picture is inside a box (parts of the frame): the variance of its Laplacian."""
    h, w = img.shape
    x0, y0, x1, y1 = int(box[0] * w), int(box[1] * h), max(int(box[0] * w) + 3, int(round(box[2] * w))), max(int(box[1] * h) + 3, int(round(box[3] * h)))
    f = img[y0:y1, x0:x1].astype(np.float32)
    if f.shape[0] < 3 or f.shape[1] < 3:
        return 0.0
    lap = 4 * f[1:-1, 1:-1] - f[:-2, 1:-1] - f[2:, 1:-1] - f[1:-1, :-2] - f[1:-1, 2:]
    return float(lap.var())


def _whole(found: list[dict]) -> list[dict]:
    """The frames the whole person is in: head to feet, off no edge, not filling the lens, and not a speck."""
    return [p for p in found if not p["edge"] and not p["cut"] and p["w"] <= 0.5 and p["h"] >= BODY_MIN
            and not (p["h"] > 0.92 and p["w"] > 0.35)]


def burst_walk(frames: list[np.ndarray], sharp_of=None) -> dict | None:
    """A burst as a walk: {"hero": the frame to keep, "walk": frames in the order taken, "way": "in" | "out"}.
    The walk is every frame with the whole person in it from where they come into view up to the hero frame
    (walking in to the middle), or from the hero frame until they leave (walking out from it), whichever is the
    longer. Frames they are not wholly in are never part of it. None when no frame will do."""
    hero = burst_frame(frames, sharp_of)
    if hero is None:
        return None
    ok = sorted(p["i"] for p in _whole(burst_boxes(frames)))
    before, after = [i for i in ok if i < hero], [i for i in ok if i > hero]
    if len(after) > len(before):
        return {"hero": hero, "walk": [hero] + after, "way": "out"}
    return {"hero": hero, "walk": before + [hero], "way": "in"}


def burst_frame(frames: list[np.ndarray], sharp_of=None) -> int | None:
    """Which frame of a burst to keep: from the middle of the series, with the person in the middle of the picture
    (within about 13% of its width, and never further than 25% from it), whole from head to feet, and sharp. Sharpness is compared only inside this burst, since a busy
    background lifts every frame's figure: a frame under 60% of the burst's crispest is motion-blurred or out of
    focus and is never chosen. `sharp_of(i, box)` may measure it on a larger copy of the frame. None when no frame
    will do."""
    found = burst_boxes(frames)
    if not found:
        return None
    if sharp_of is not None:
        for p in found:
            got = sharp_of(p["i"], p["box"])
            if got is not None:
                p["sharp"] = got
    whole = _whole(found)
    if not whole:
        return None
    crisp = max(p["sharp"] for p in whole)
    fit = [p for p in whole if p["sharp"] >= 0.6 * crisp and abs(p["cx"] - 0.5) <= OFF_CENTRE]
    if not fit:
        return None
    mid = (len(frames) - 1) / 2
    centred = [p for p in fit if abs(p["cx"] - 0.5) <= CENTRED]
    if centred:
        return min(centred, key=lambda p: (abs(p["i"] - mid), -p["sharp"], p["i"]))["i"]
    return min(fit, key=lambda p: (round(abs(p["cx"] - 0.5), 2), abs(p["i"] - mid), p["i"]))["i"]


def _small(path: str) -> np.ndarray | None:
    try:
        import cv2
        img = cv2.imread(path, cv2.IMREAD_REDUCED_GRAYSCALE_8)
        if img is None:
            return None
        return cv2.resize(img, (160, max(2, round(160 * img.shape[0] / img.shape[1]))), interpolation=cv2.INTER_AREA)
    except Exception:  # noqa: BLE001
        return None


def _half_sharp(path: str, box: tuple[float, float, float, float]) -> float | None:
    """The sharpness inside a box of a photo read at half its size."""
    try:
        import cv2
        img = cv2.imread(path, cv2.IMREAD_REDUCED_GRAYSCALE_2)
        return None if img is None else sharpness(img, box)
    except Exception:  # noqa: BLE001
        return None


def keep_of_burst(burst: list[dict], look: bool = True) -> dict | None:
    """The one photo of a burst that may go into the edit, or None when no frame of it will do. Without looking
    (or when the files cannot be read) it is the middle frame."""
    if look:
        frames = [_small(k["c"]["path"]) for k in burst]
        if all(f is not None for f in frames) and len({f.shape for f in frames}) == 1:
            if not burst_boxes(frames):          # nobody walks through it: a view taken several times over
                from . import sorting
                best = sorting.set_pick([k["c"] for k in burst])       # from the middle of the set, well composed
                return next(k for k in burst if k["c"] is best)
            i = burst_frame(frames, lambda j, box: _half_sharp(burst[j]["c"]["path"], box))
            return burst[i] if i is not None else None
    return burst[len(burst) // 2]


# ---------------------------------------------------------------- the song, as places for shots

def half_time(beats: list[float], h: int) -> float:
    """When half-beat `h` of the song falls, in seconds (beat 3 is half-beat 6)."""
    period = (beats[-1] - beats[0]) / max(1, len(beats) - 1)
    i, odd = divmod(h, 2)
    t = beats[i] if i < len(beats) else beats[-1] + (i - len(beats) + 1) * period
    return t + (period / 2 if odd else 0.0)


def slots_of(song: dict, n: int, scale: int = 1, period: float = 0.5) -> list[dict]:
    """The first `n` beats of a song as places for shots, each {"a", "b" (in half-beats), "part", "kind", ...}.

    Shot lengths follow what the song is doing: long holds through a quiet opening, quick cuts in the groove,
    four beats a shot in a drop, six to eight beats in a breakdown (all times `scale`). A cut always falls where
    the music comes back after a dropout, and the shot before it carries the dip across the silence."""
    out: list[dict] = []
    gaps = [(a, b) for a, b in song.get("dropouts") or [] if 0 < a and b <= n]
    parts = shape_lib.parts(song, n)
    drop_no = 0
    for pi, p in enumerate(parts):
        kind = p["kind"]
        drop_no += kind == "drop"
        name = f"{kind} {drop_no}" if kind == "drop" else kind if sum(1 for q in parts if q["kind"] == kind) == 1 else f"{kind} {1 + sum(1 for q in parts[:pi] if q['kind'] == kind)}"
        span = p["b"] - p["a"]
        if kind == "intro":
            unit = span if span <= 12 else max(4, int(round(span / math.ceil(span / 16) / 4)) * 4)
        elif kind == "breakdown":
            unit = BREAK_BEATS * scale
        elif kind == "groove":
            unit = (GROOVE_SLOW if period >= SLOW_SONG else GROOVE_BEATS) * scale
        else:
            unit = DROP_BEATS * scale
        marks = [p["a"], *sorted(b for a, b in gaps if p["a"] < b < p["b"]), p["b"]]
        for s, e in zip(marks, marks[1:]):
            at, first = s, True
            while at < e:
                left = e - at
                size = left if left < unit + max(2, unit // 2) else unit       # the last shot of a run takes what is left
                gap = next((b - a for a, b in gaps if b == at + size), 0)
                out.append({"a": 2 * at, "b": 2 * (at + size), "part": name, "kind": kind, "phrase": first and at == p["a"],
                            "after_dip": any(b == at for _, b in gaps), "dip": gap})
                at += size
                first = False
    while len(out) > 1 and out[-1]["b"] - out[-1]["a"] < 2 * FINAL_BEATS and not out[-2]["dip"]:
        last = out.pop()                # the last shot is held: it takes the beats of the ones it would follow
        out[-1]["b"] = last["b"]
    if out:
        out[-1]["final"] = True
    return out


def share_out(weights: list[float], caps: list[int], total: int) -> list[int]:
    """Split `total` places among scenes by weight, each getting at least one and no more than it can fill."""
    n = len(weights)
    got = [1] * n
    left = total - n
    while left > 0:
        open_ = [i for i in range(n) if got[i] < caps[i]]
        if not open_:
            break
        i = max(open_, key=lambda i: (weights[i] / got[i], -i))     # whoever has the least for its weight
        got[i] += 1
        left -= 1
    return got


def plan_trip(shoot_id: int | None = None, clip_ids: list[int] | None = None, target: float | None = None,
              track_id: int | None = None, title: str | None = None, captions: bool = True, aspect: str | None = None,
              look: bool = True, shape: str | None = None, fps: int | None = None, musicality: str | None = None, titled: bool = True) -> dict:
    """The plan for a trip vlog, in the shape every other plan has, so it renders, opens in the editor and exports
    like one. `look` off skips opening files (calm windows, burst frames, the song's sound); everything else comes
    from the catalog."""
    with db.session() as con:
        if clip_ids:
            ids = sorted({int(i) for i in clip_ids})
            clips = [c for i in range(0, len(ids), 500) for c in db.rows(con.execute(
                f"SELECT * FROM clips WHERE id IN ({','.join('?' * len(ids[i:i + 500]))})", ids[i:i + 500]))]
            if not clips:
                raise ValueError("None of those clips are in the library any more")
            shoot_id = Counter(c["shoot_id"] for c in clips).most_common(1)[0][0]
            name = (title or "").strip()[:120] or "Selection"
        else:
            shoot = db.row(con.execute("SELECT * FROM shoots WHERE id=?", (shoot_id,)).fetchone())
            if not shoot:
                raise ValueError("No such shoot")
            clips = db.rows(con.execute("SELECT * FROM clips WHERE shoot_id=?", (shoot_id,)))
            name = (title or "").strip()[:120] or shoot["name"]
    notes: list[str] = []
    FPS = story.out_fps({"fps": fps} if fps else None)      # frames a second of this video
    level = musicality if musicality in (*MUSICALITY, "mine") else config.load().get("story_musicality", "balanced")
    if level == "mine":     # as the videos you finished yourself are cut: their pace, and their length when none is asked for
        from . import style
        mine = style.profile()
        level = style.level_for(mine) or "balanced"
        if mine:
            if target is None:
                target = max(10.0, min(600.0, float(mine["seconds"])))
            notes.append(f"Cut the way your own {mine['videos']} finished video(s) are: {level}, since you hold a shot about {mine['shot']['usual']:g} s"
                         + (f", and about {round(target)} s long like them" if abs(target - float(mine["seconds"])) < 0.5 else ""))
        else:
            notes.append("No finished videos of yours have been studied yet (Learn from my style), so the cut is balanced")
    if look:    # how each drone clip moves, read now if it never was, so a yaw or a jerk is never cut in
        air = [c["id"] for c in clips if c["kind"] == "video" and c.get("status") == "analyzed" and story._aerial(c)
               and "drone_moves" not in (c.get("metrics") or {})]
        if air and drone.measure(ids=air)["measured"]:
            with db.session() as con:
                fresh = {r["id"]: r["metrics"] for r in db.rows(con.execute(f"SELECT id, metrics FROM clips WHERE id IN ({','.join('?' * len(air))})", air))}
            for c in clips:
                if c["id"] in fresh:
                    c["metrics"] = fresh[c["id"]]
    flat = flat_steady(clips)
    offsets = clock_offsets(clips)
    good = [c for c in clips if usable(c, flat, look) and _stamp(c) is not None]
    # RAW photos stay out: undeveloped, they look flat beside the others (kept only when they are all there is)
    is_raw = lambda c: c["kind"] == "photo" and Path(c.get("src_name") or c.get("path") or "").suffix.lower() in photo.RAW  # noqa: E731
    if any(c["kind"] == "photo" and not is_raw(c) for c in good) and any(is_raw(c) for c in good):
        notes.append(f"{sum(1 for c in good if is_raw(c))} RAW photo(s) left out; the developed ones were used")
        good = [c for c in good if not is_raw(c)]
    n_shape = story.shapes_of(good)
    if shape in ("wide", "tall"):
        pass
    elif n_shape["tall"] and n_shape["wide"]:
        shape = "wide" if n_shape["wide"] >= n_shape["tall"] else "tall"
    elif n_shape["tall"]:
        shape = "tall"
    turned = [c for c in good if c["kind"] == "video" and shape and story.orient(c) not in (shape, "square")]
    good = story.apply_shape(good, shape, notes)
    if sum(1 for c in good if c["kind"] == "video") < 4:
        raise ValueError("There is too little footage here for a trip vlog")
    items = [{"id": c["id"], "c": c, "kind": c["kind"], "src": source(c), "t": _stamp(c) + offsets.get(device(c), 0.0),
              "gps": _gps(c), "q": quality(c, flat), "scale": scale_of(c), "hash": c.get("dhash"),
              "light": (c.get("metrics") or {}).get("light") if isinstance(c.get("metrics"), dict) else None} for c in good]
    # a drone clip is used only where it neither yaws nor jerks, and a dronie only once the drone is pulling away
    yawed = 0
    for k in list(items):
        c = k["c"]
        m = c.get("metrics") if isinstance(c.get("metrics"), dict) else {}
        dur = float(c.get("duration") or 0)
        k["moves"] = m.get("drone_moves") if k["src"] == "drone" else None
        k["after"] = float(m.get("dronie") or 0.0) if k["src"] == "drone" else 0.0
        k["dronie"] = bool(k["after"])
        k["room"] = drone.room(k["moves"], dur, k["after"]) if k["kind"] == "video" else 0.0
        if k["moves"]:
            if k["room"] < DRONE_MIN:
                items.remove(k)
                yawed += 1
                continue
            clean = "".join(k["moves"][a:b] for a, b in drone.clean_runs(k["moves"]))
            k["q"] = min(100, k["q"] + round(4 * sum(ch in "OS" for ch in clean) / max(1, len(clean))))     # orbits and hovers first
    if yawed:
        notes.append(f"{yawed} drone {'clip is' if yawed == 1 else 'clips are'} left out: the drone turns on the spot or jerks all the way through")
    items.sort(key=lambda k: (k["t"], k["id"]))

    # a burst of photos is one frame: the rest of it never goes in
    n_bursts = dropped = 0
    for burst in bursts_of([k for k in items if k["kind"] == "photo"]):
        keep = keep_of_burst(burst, look)
        n_bursts += 1
        gone = {k["id"] for k in burst if k is not keep}
        dropped += len(gone)
        items = [k for k in items if k["id"] not in gone]
        if keep is not None:
            keep["burst_of"] = len(burst)
    if n_bursts:
        notes.append(f"{n_bursts} {'burst' if n_bursts == 1 else 'bursts'} of photos: one frame of each may go in, where the whole person is in the frame and nearest the middle "
                     f"({dropped} other frames left out)")
    set_places(items)
    set_subjects(items)
    scenes = scenes_of(items)
    film = [sc for sc in scenes if any(k["kind"] == "video" for k in sc)]
    if not film:
        raise ValueError("There is too little footage here for a trip vlog")

    when = (items[0]["t"], items[-1]["t"])
    track = story.pick_track(float(target or MAX_SECONDS), track_id, when=None if track_id else when)
    if not track or len(track.get("beats") or []) < 16:
        raise ValueError("A trip vlog is cut to a song. Add music to the library first.")
    if track.get("playlist"):
        notes.append(f"Music: “{track['title']}”, which you added to the playlist “{track['playlist']['name']}” on {track['playlist']['added_on']}, around the trip")
    song = shape_lib.of_track(track, look)
    beats = song["beats"]
    if len(beats) < 16:
        raise ValueError("That song has no beats to cut to")
    period = (beats[-1] - beats[0]) / (len(beats) - 1)

    # the best take of each subject, per scene, in the order filmed
    def takes(sc: list[dict]) -> list[dict]:
        best: dict[str, dict] = {}
        for k in sc:
            if k["kind"] == "video" and (k["dup"] not in best or (k["q"], -k["t"]) > (best[k["dup"]]["q"], -best[k["dup"]]["t"])):
                best[k["dup"]] = k
        return sorted(best.values(), key=lambda k: (k["t"], k["id"]))
    pool = [takes(sc) for sc in film]
    weight = [round(sum(sorted((k["q"] for k in p), reverse=True)[:6]) + 2.0 * len(p), 1) for p in pool]

    # how long: the song, up to four minutes, and no longer than the footage can fill without showing a thing twice
    limit = min(float(target or MAX_SECONDS), float(track.get("duration") or MAX_SECONDS), MAX_SECONDS if not target else 1e9)
    n = sum(1 for b in beats if b <= limit + 1e-6)
    n -= n % 4
    scale, slots = 1, []
    while True:
        slots = slots_of(song, n, scale, period) if n >= 16 else []
        if not slots:
            raise ValueError("There is too little footage here for a trip vlog")
        if len(slots) <= sum(len(p) for p in pool):
            break
        if scale < 2:
            scale = 2           # twice as long a shot before the song is cut short
        else:
            n -= 8
    if target and n * period < 0.5 * min(float(target), float(track.get("duration") or target)):
        raise ValueError("There is too little footage here for a trip vlog of that length")     # the standard cut stretches further
    if n * period < limit - 8 * period:
        notes.append(f"The song is used for {n * period:.0f} seconds: the footage fills that much without showing anything twice")
    if scale > 1:
        notes.append("Shots are held twice as long as the song asks for, so that the footage lasts")

    # which scenes are in: all of them where there is room, the strongest where there is not, always in the order filmed
    keep = sorted(sorted(range(len(film)), key=lambda i: (-weight[i], i))[:len(slots)])
    if len(keep) < len(film):
        notes.append(f"{len(film) - len(keep)} of the {len(film)} parts of the trip had no room in the song; the strongest are in")
    film, pool, weight = [film[i] for i in keep], [pool[i] for i in keep], [weight[i] for i in keep]
    counts = share_out([w ** 0.75 for w in weight], [len(p) for p in pool], len(slots))
    if sum(counts) < len(slots):
        raise ValueError("There is too little footage here for a trip vlog")

    # the biggest part of the trip starts on the strongest drop it can reach without changing the order of anything
    big = max(range(len(film)), key=lambda i: (weight[i], -i))
    drops = {d["beat"]: d["strength"] for d in song.get("drops") or [] if d["beat"] < n}
    at_drop = {i: drops[s["a"] // 2] for i, s in enumerate(slots) if s["a"] % 2 == 0 and s["a"] // 2 in drops and s["phrase"]}
    nominal = sum(counts[:big])
    moved_to = None
    if big and at_drop:
        def fits(j: int) -> bool:
            before, after = counts[:big], counts[big:]
            return (max(big, math.ceil(sum(before) / 3)) <= j <= min(sum(len(p) for p in pool[:big]), 2 * sum(before))
                    and max(len(after), math.ceil(sum(after) / 3)) <= len(slots) - j <= sum(len(p) for p in pool[big:]))
        ok = [j for j in at_drop if fits(j)]
        if ok:
            j = max(ok, key=lambda j: (at_drop[j], -abs(j - nominal), -j))
            if j != nominal:
                counts = share_out([w ** 0.75 for w in weight[:big]], [len(p) for p in pool[:big]], j) + \
                    share_out([w ** 0.75 for w in weight[big:]], [len(p) for p in pool[big:]], len(slots) - j)
            moved_to = j

    # the film shots: for each scene the best takes, a view from the air to open it, then in the order filmed
    fits_slot = lambda k, s, sp=1.0: k["room"] >= (half_time(beats, s["b"]) - half_time(beats, s["a"])) * sp + 0.15  # noqa: E731
    slow_ok = lambda k: story.can_slow(k["c"], FPS)  # noqa: E731
    slow_of = lambda k: story.slow_speed(k["c"], FPS)  # noqa: E731
    wants_slow = lambda s: s["kind"] in ("intro", "breakdown") or s.get("final") or s["after_dip"] or (s["kind"] == "drop" and s["phrase"])  # noqa: E731

    def speed_for(k: dict, s: dict) -> float | None:
        """How fast this take plays in this place, or None when it cannot fill it. Only film shot at 60 frames a
        second or more is ever slowed."""
        if (wants_slow(s) or k.get("dronie")) and slow_ok(k) and fits_slot(k, s, slow_of(k)):
            return slow_of(k)
        if fits_slot(k, s):
            return 1.0
        if slow_ok(k) and fits_slot(k, s, slow_of(k)):
            return slow_of(k)   # high-frame-rate film too short for the place: slowed, it fills it
        return None

    laid: list[dict] = []       # one per shot, in order: {"k", "slot", "scene" (index into film), "why", "speed"}
    used: set[int] = set()
    at = 0
    for si, (takes_, cnt) in enumerate(zip(pool, counts)):
        mine = slots[at:at + cnt]
        at += cnt
        last_scene = si == len(film) - 1
        drones = sorted((k for k in takes_ if k["src"] == "drone"), key=lambda k: (-k["q"], k["t"], k["id"]))
        cams = sorted((k for k in takes_ if k["src"] == "camera"), key=lambda k: (-k["q"], k["t"], k["id"]))
        n_air = min(len(drones), max(1, round(DRONE_SHARE * cnt))) if drones else 0
        n_air = max(n_air, cnt - len(cams))
        chosen = drones[:n_air] + cams[:cnt - n_air]
        opener = drones[0] if drones else None
        rest = sorted((k for k in chosen if k is not opener), key=lambda k: (k["t"], k["id"]))
        # two views from the air follow one another only when they look different
        for a, b in zip(list(rest), list(rest)[1:]):
            if a["src"] == b["src"] == "drone" and a["hash"] and b["hash"] and analyze.hamming(a["hash"], b["hash"]) < ANGLE_BITS:
                spare = next((k for k in cams if k not in chosen), None)
                if spare:
                    rest[rest.index(b)] = spare
                    chosen = [opener, *rest] if opener else rest
                    rest.sort(key=lambda k: (k["t"], k["id"]))
        closer = None
        if last_scene and len(rest) > 1 and mine and mine[-1].get("final"):
            # the video ends on the strongest shot of the last part of the trip, from late enough in it that nothing
            # has to be shown out of order
            tail = rest[-max(1, len(rest) // 3):]
            closer = max(tail, key=lambda k: (k["q"], k["t"], k["id"]))
            rest = [k for k in rest if k is not closer] + [closer]
        order = ([opener] if opener else []) + rest
        spare = [k for k in takes_ if k not in order]
        for j, s in enumerate(mine):
            k = order[j] if j < len(order) else None
            sp = speed_for(k, s) if k else None
            if sp is None:      # too short for this place: the best take not yet in that fits takes it
                swap = next((x for x in sorted(spare, key=lambda x: (-x["q"], x["t"], x["id"])) if speed_for(x, s) is not None), None)
                if swap is None:
                    raise ValueError("There is too little footage here for a trip vlog")
                spare.remove(swap)
                k, sp = swap, speed_for(swap, s)
            why = ("opens the place: the best view of it from the air" if k is opener and j == 0 else
                   "the close: the strongest shot of the last part of the trip" if k is closer and s.get("final") else
                   f"{'a view from the air' if k['src'] == 'drone' else 'camera film'}, in the order it was filmed ({SCALE[k['scale']]})")
            laid.append({"k": k, "slot": dict(s), "scene": si, "why": why, "speed": sp})
            used.add(k["id"])

    # photos: almost none. A run of them only for a part of the trip nobody filmed, and one to three on their own.
    total_h = slots[-1]["b"]
    budget = int(PHOTO_SHARE * total_h)
    silent = [sc for sc in scenes if not any(k["kind"] == "video" for k in sc)]
    photo_shots: list[dict] = []        # {"k", "h" (half-beats), "after" (index into laid it follows), "why", "run"}

    def stills(sc: list[dict]) -> list[dict]:
        best: dict[str, dict] = {}
        for k in sc:
            if k["kind"] == "photo" and (k["dup"] not in best or k["q"] > best[k["dup"]]["q"]):
                best[k["dup"]] = k
        return sorted(best.values(), key=lambda k: (k["t"], k["id"]))
    give = [0] * len(laid)          # half-beats each film shot hands to the photos beside it
    fixed = lambda i: laid[i]["slot"]["phrase"] or laid[i]["slot"]["after_dip"]  # noqa: E731  a shot that starts on a phrase stays there
    spare = lambda i: 0 if laid[i]["slot"].get("final") or laid[i]["slot"]["dip"] else max(  # noqa: E731
        0, laid[i]["slot"]["b"] - laid[i]["slot"]["a"] - give[i] - FILM_KEEPS)

    def donors(after: int) -> list[int]:
        """The film shots a run after shot `after` may take time from, nearest first: the one before it, the one
        after it, then one further each way, as far as nothing that starts a phrase has to move."""
        out = [after]
        i = after
        while i >= 1 and after - i < 4 and not fixed(i):       # a shot before gives from its end: those after it move up
            i -= 1
            out.append(i)
        i = after + 1
        while i < len(laid) and i - after <= 2 and not fixed(i):  # a shot after gives from its start: those before it move down
            out.append(i)
            i += 1
        return sorted(out, key=lambda j: (abs(j - after), j))
    for sc in silent:
        ready = stills(sc)
        prior = [i for i, x in enumerate(laid) if x["k"]["t"] <= sc[0]["t"] and not x["slot"].get("final")]
        after = prior[-1] if prior else next((i for i, x in enumerate(laid) if not x["slot"].get("final")), None)
        if after is None or not ready or any(p["after"] == after for p in photo_shots):
            continue
        from_ = donors(after)
        have = min(budget, sum(spare(i) for i in from_))
        long = lambda m: 2 * RUN_HOLD if m == 1 else 4 * RUN_HOLD + (m - 2)  # noqa: E731  half-beats a run of m photos takes
        run = next((m for m in range(min(len(ready), RUN_MAX), 0, -1) if long(m) <= have), 0)
        if not run:
            continue
        pick = sorted(sorted(ready, key=lambda k: (-k["q"], k["t"], k["id"]))[:run], key=lambda k: (k["t"], k["id"]))
        for j, k in enumerate(pick):
            ends = j in (0, len(pick) - 1)
            photo_shots.append({"k": k, "h": 2 * RUN_HOLD if ends else 1, "after": after, "run": True, "scene": sc,
                                "why": "a part of the trip with no film: its photos, " + (f"this one held {RUN_HOLD} beats to open or close the run" if ends else "half a beat each between the first and the last")})
        left = long(run)
        budget -= left
        for i in from_:
            g = min(left, spare(i))
            give[i] += g
            left -= g
    heroes = []
    crisp = lambda k: all((k["c"].get("metrics") or {}).get(key) is None or float((k["c"].get("metrics") or {})[key]) >= least  # noqa: E731
                          for key, least in (("focus", HERO_FOCUS), ("light", HERO_LIGHT))) if isinstance(k["c"].get("metrics"), dict) else True
    for si, sc in enumerate(film):
        ready = [k for k in stills(sc) if k["q"] >= HERO_SCORE and crisp(k)]
        if ready:
            heroes.append((max(ready, key=lambda k: (bool(k.get("burst_of")), k["q"], -k["t"])), si))
    seen_bg: set[str] = set()
    n_hero = 0
    h = 2 * HERO_BEATS
    for k, si in sorted(heroes, key=lambda x: (-x[0]["q"], x[0]["t"])):
        if n_hero >= HERO_MAX or k["dup"] in seen_bg or k["place"] in seen_bg:
            continue
        mine = [i for i, x in enumerate(laid) if x["scene"] == si and not x["slot"].get("final")]
        prior = [i for i in mine if laid[i]["k"]["t"] <= k["t"]] or mine[:1]
        after = next((i for i in reversed(prior) if spare(i) >= h and not any(p["after"] == i for p in photo_shots)), None)
        if after is None or h > budget:
            continue
        photo_shots.append({"k": k, "h": h, "after": after, "run": False, "scene": film[si],
                            "why": f"one photo on its own, held {HERO_BEATS} beats" + (f": the frame of a burst of {k['burst_of']} where the person is nearest the middle and sharpest" if k.get("burst_of") else "")})
        give[after] += h
        seen_bg |= {k["dup"], k["place"]}
        budget -= h
        n_hero += 1

    # a little slow motion for variety, wherever the film allows it: one shot at least
    if not any(x["speed"] < 1 for x in laid):
        can = [x for x in laid if slow_ok(x["k"]) and fits_slot(x["k"], x["slot"], slow_of(x["k"]))]
        if can:
            x = max(can, key=lambda x: (bool(x["slot"].get("final")), x["slot"]["kind"] in ("intro", "breakdown"), x["slot"]["b"] - x["slot"]["a"], x["k"]["q"]))
            x["speed"], x["variety"] = slow_of(x["k"]), True

    # the last days were photographed, not filmed: the video may close on the trip's strongest moment
    if silent and laid and silent[-1][0]["t"] > max(x["k"]["t"] for x in laid) and laid[-1]["slot"].get("final"):
        s = laid[-1]["slot"]
        every = [k for k in pool[big] if k["id"] not in used and speed_for(k, s) is not None]
        if every and big != len(film) - 1:      # a take of the biggest part of the trip that has not been shown
            k = max(every, key=lambda k: (k["q"], -k["t"], -k["id"]))
            used.discard(laid[-1]["k"]["id"])
            laid[-1] = {"k": k, "slot": s, "scene": big, "speed": speed_for(k, s), "back": True,
                        "why": "the close: back to the strongest moment of the trip, as its last days were photographed, not filmed"}
            used.add(k["id"])

    # into one run of shots with their half-beats: each film shot less what it gave, the photos where they belong
    shots: list[dict] = []
    at_h = slots[0]["a"]
    for i, x in enumerate(laid):
        mine = sorted((p for p in photo_shots if p["after"] == i), key=lambda p: (not p["run"], p["k"]["t"], p["k"]["id"]))
        s = x["slot"]
        end = at_h + (s["b"] - s["a"]) - give[i]
        shots.append({**x, "a": at_h, "b": end, "dip": 0 if mine or give[i] else s["dip"]})
        for p in mine:
            shots.append({"k": p["k"], "slot": s, "scene": x["scene"], "why": p["why"], "speed": 1.0, "a": end, "b": end + p["h"],
                          "dip": 0, "run": p["run"], "photo_scene": p["scene"]})
            end += p["h"]
        at_h = end

    # Quick cuts play into the song's big moments, and a held shot answers them. The last two beats before a drop
    # become four cuts of half a beat that jump forward inside the same camera shot (at the speed it was filmed, even
    # when the shot itself is slowed); the shot the drop lands on is held (four beats, slowed when its film allows). "lively" does the same where the song picks up again after a
    # quiet part; "calm" never does it. Views from the air are never jump cut.
    bursts = 0
    if level != "calm" and period / 2 >= 0.2:      # in a very fast song a half-beat is too short to read: no quick cuts
        cut_up: list[dict] = []
        for i, x in enumerate(shots):
            nxt = shots[i + 1] if i + 1 < len(shots) else None
            k, span = x["k"], x["b"] - x["a"]
            into = bool(nxt and nxt["k"]["kind"] == "video" and nxt["slot"] is not x["slot"] and nxt["slot"]["phrase"]
                        and (nxt["slot"]["kind"] == "drop" or (level == "lively" and nxt["slot"]["kind"] == "groove")))
            ext = JUMPS * (JUMP_SKIP + period / 2) + 0.1
            if not (into and k["kind"] == "video" and k["src"] == "camera" and not x["dip"] and not x.get("back")
                    and span >= JUMPS + 4 and k["room"] >= (span - JUMPS) / 2 * period * x["speed"] + ext + 0.15):
                cut_up.append(x)
                continue
            head = {**x, "b": x["b"] - JUMPS, "ext": ext}
            cut_up.append(head)
            prev = head
            for j in range(JUMPS):
                prev = {**x, "a": x["b"] - JUMPS + j, "b": x["b"] - JUMPS + j + 1, "jump": j + 1, "prev": prev, "speed": 1.0, "variety": False,
                        "why": f"quick cut {j + 1} of {JUMPS} into the {'drop' if nxt['slot']['kind'] == 'drop' else 'song picking up'}: the same shot, jumped forward"}
                cut_up.append(prev)
            nxt["held"] = True
            bursts += 1
        shots = cut_up

    # half-beats to frames: every cut on the frame nearest its place in the song, counted from the start
    seen: dict = {}
    rough_left = 0
    for x in shots:
        f0, f1 = int(round(half_time(beats, x["a"]) * FPS)), int(round(half_time(beats, x["b"]) * FPS))
        x["frames"] = max(1, f1 - f0)
        x["length"] = math.floor(x["frames"] / FPS * 1000) / 1000
        k = x["k"]
        if k["kind"] == "video" and x.get("jump"):
            continue            # placed after its shot, below
        if k["kind"] == "video":
            need = x["length"] * x["speed"] + x.get("ext", 0.0)
            dur = float(k["c"].get("duration") or 0)
            a0, b0 = story.best_window(k["c"])
            spot = drone.pick(k["moves"], dur, need, max(k["after"], (a0 + b0 - need) / 2), k["after"]) if (k.get("moves") or k.get("after")) else None
            if spot is not None:
                x["start"], bad = spot, 0
            else:
                x["start"], bad = calm_start(k["c"], need, look, seen=seen)
            x["start"] = round(max(0.0, min(x["start"], dur - need)), 3)
            rough_left += bad > 0
            if x["dip"]:
                x["dip_s"] = round(half_time(beats, x["b"]) - half_time(beats, x["b"] - 2 * x["dip"]), 3)

    def place_jumps() -> None:      # each quick cut starts a little after the one before it ended, inside the same clip
        for x in shots:
            if x.get("jump"):
                p, dur = x["prev"], float(x["k"]["c"].get("duration") or 0)
                x["start"] = round(max(0.0, min(p["start"] + p["length"] * p["speed"] + JUMP_SKIP, dur - x["length"])), 3)
    place_jumps()
    if rough_left:
        notes.append(f"{rough_left} {'shot has' if rough_left == 1 else 'shots have'} a quick pan or a blur inside; no calmer stretch of that clip was long enough")

    # cuts matched on the camera's move: the in-point slides inside the clip's good, calm stretch
    if config.load().get("story_moves", True):
        flat_segs = [{"clip_id": x["k"]["id"], "kind": x["k"]["kind"], "start": x.get("start", 0.0), "length": x["length"], "speed": x["speed"],
                      "ext": x.get("ext", 0.0), "jump": x.get("jump"),
                      "win": list(story.best_window(x["k"]["c"])) if x["k"]["kind"] == "video" and x["k"]["c"].get("best_end") else None} for x in shots]
        by_id = {x["k"]["id"]: x["k"]["c"] for x in shots}
        after_of = {x["k"]["id"]: x["k"].get("after", 0.0) for x in shots}
        story.match_cuts(flat_segs, by_id, notes=notes,
                         ok=lambda s, t: not s.get("jump") and t + s["length"] * s["speed"] + s.get("ext", 0.0) <= float(by_id[s["clip_id"]].get("duration") or 0)
                         and stays_calm(by_id[s["clip_id"]], t, s["length"] * s["speed"], seen) and t >= after_of.get(s["clip_id"], 0.0))
        for x, s in zip(shots, flat_segs):
            if x["k"]["kind"] == "video":
                x["start"] = s["start"]
                if s.get("move"):
                    x["move"] = s["move"]
        place_jumps()

    # into the shape every plan has
    names = _place_names(scenes)
    first_drop = shape_lib.first_drop(song, n)
    title_at = next((i for i, x in enumerate(shots) if first_drop is not None and x["a"] <= 2 * first_drop < x["b"] and x["k"]["kind"] == "video"
                     and half_time(beats, x["b"]) - half_time(beats, 2 * first_drop) >= 1.5), None)
    title_in = round(half_time(beats, 2 * first_drop) - half_time(beats, shots[title_at]["a"]), 3) if title_at is not None else 0.0
    if title_at is None:        # a song with no drop: where its quiet opening ends, else on the first shot
        title_at = next((i for i, x in enumerate(shots) if x["slot"]["kind"] != "intro" and x["k"]["kind"] == "video"), 0)
    out_scenes: list[dict] = []
    seen_scene: set[int] = set()
    slow = 0
    for i, x in enumerate(shots):
        k, c, s = x["k"], x["k"]["c"], x["slot"]
        home_scene = x.get("photo_scene") or film[x["scene"]]
        key = id(home_scene) if not x.get("back") else -1
        place = home_scene[0]["place"]
        label = "The close" if x.get("back") else names.get(place) or story._scene_label([q["c"] for q in home_scene])
        seg = {"clip_id": c["id"], "name": c["src_name"], "kind": c["kind"], "path": c["path"], "score": k["q"],
               "length": x["length"], "start": 0.0 if c["kind"] == "photo" else x["start"],
               "log": False if c["kind"] == "photo" else media.is_log(c.get("color_profile")), "aerial": k["src"] == "drone",
               "color_profile": c.get("color_profile"),   # which log curve it was shot in, for the matching LUT
               "why": x["why"], "dup_group": k["dup"], "section": s["part"], "role": s["kind"], "beats": (x["b"] - x["a"]) / 2,
               "frames": x["frames"], "source": k["src"], "place": names.get(k["place"]) or k["place"]}
        if c["kind"] == "photo":
            seg["burst" if x.get("run") else "hero"] = True
            if c.get("edit"):
                seg["edit"] = c["edit"]
        else:
            if x["speed"] != 1:
                seg["speed"] = x["speed"]
                slow += x["speed"] < 1
                seg["why"] += (", slowed to half speed" if x["speed"] == 0.5 else f", slowed to {round(100 * x['speed'])}% speed") + (" for variety" if x.get("variety") else "")
            if x.get("dip_s"):
                seg["dip"], seg["tone"] = x["dip_s"], "black"
                seg["why"] += "; fades to black as the music drops out"
            if x.get("move"):
                seg["move"] = x["move"]
            if story.framing(c):
                seg["framing"] = story.framing(c)
            if x.get("jump"):
                seg["jump"] = x["jump"]
            elif x.get("held"):
                seg["held"] = True
                seg["why"] += "; held after the quick cuts, to let the drop land"
            if k.get("moves"):       # how the drone moves, a letter a second: S static, O orbit, V rise or push in
                need = seg["length"] * x["speed"]
                seg["drone_moves"] = k["moves"][int(seg["start"]):max(int(seg["start"]) + 1, math.ceil(seg["start"] + need - 1e-6))]
                seg["drone"] = drone.kind(k["moves"], seg["start"], need)
                seg["why"] += f": {seg['drone']}" + (", looking straight down" if (c.get("metrics") or {}).get("top_down") else "")
            if k.get("dronie"):
                seg["why"] += f"; a dronie, started {seg['start']:g} s in, once the drone is pulling away"
        if i == title_at and titled:
            seg["words"] = [{"text": name[:story.WORD_MAX], "role": "title", "place": "center", "at": title_in,
                             "hold": round(min(TITLE_HOLD, seg["length"] - title_in), 3)}]
        if not out_scenes or out_scenes[-1]["key"] != key:
            out_scenes.append({"label": label, "start": round(half_time(beats, x["a"]), 2), "segments": [], "section": s["part"], "role": s["kind"],
                               "key": key})
        out_scenes[-1]["segments"].append(seg)
        if captions and key != -1 and key not in seen_scene and c["kind"] == "video" and not seg.get("words") and not x.get("jump"):
            text = _caption(names.get(place), home_scene)
            if text:
                seg["words"] = [{"text": text[:story.WORD_MAX], "role": "stamp", "place": "corner", "at": 0.0, "hold": round(min(3.0, seg["length"]), 3)}]
            seen_scene.add(key)
    for sc in out_scenes:
        del sc["key"]
    total = sum(x["frames"] for x in shots) / FPS
    tracks = [{"id": track["id"], "title": track["title"], "path": track["path"], "offset": 0.0, "start": 0.0, "end": None}]
    last = out_scenes[-1]["segments"][-1]
    shown_ids = {x["k"]["id"] for x in shots}
    credit = _credits(items, shown_ids, names, offsets, track)
    if credit:
        last.setdefault("words", []).append({"text": credit, "role": "credits", "place": "bottom",
                                             "at": round(max(0.0, last["length"] - 4.0), 3), "hold": None})
    halves = Counter()
    for x in shots:
        halves[x["k"]["src"]] += x["b"] - x["a"]
    mix = {s: round(halves[s] / total_h, 3) for s in ("camera", "drone", "photo")}
    n_photos = sum(1 for x in shots if x["k"]["kind"] == "photo")
    for d, off in sorted(offsets.items()):
        if off:
            notes.append(f"{d}'s clock was {abs(off) / 3600:g} h {'behind' if off > 0 else 'ahead'}; its files were put in their true order")
    if flat:
        notes.append(f"Steadiness could not be read on {', '.join(sorted(flat))}, so it was left out of the scores for that camera")
    if turned:
        notes.append(f"{len(turned)} {'clip is' if len(turned) == 1 else 'clips are'} turned on their side for this shape and left out")
    if slow:
        notes.append(f"{slow} of the {len(shots) - n_photos} film shots play in slow motion: where the song is quiet, on the first shot of a drop, "
                     "after a dip and at the close, and only film whose frame rate allows it "
                     + ("(60 frames a second or more)" if FPS != 24 else "(in this 24-frame video: film shot at 30 plays at 80%, at 60 at 40%)"))
    frames_ = Counter(story.framing(x["k"]["c"]) for x in shots if x["k"]["kind"] == "video" and not x.get("jump"))
    frames_.pop(None, None)
    if len(frames_) > 1:
        notes.append("Framing: " + ", ".join(f"{n} with {story.FRAMINGS[k]}" for k, n in frames_.most_common()))
    if bursts:
        notes.append(f"{bursts} {'run' if bursts == 1 else 'runs'} of quick cuts ({JUMPS} cuts of half a beat, jumping forward inside one shot) "
                     "lead into the song's big moments, each answered by a held shot")
    if moved_to is not None:
        notes.append(f"The biggest part of the trip ({names.get(film[big][0]['place']) or 'its busiest place'}) starts on the song's "
                     f"{'strongest' if at_drop[moved_to] == max(at_drop.values()) else 'nearest strong'} drop, "
                     f"{half_time(beats, slots[moved_to]['a']):.0f} seconds in")
    parts = shape_lib.parts(song, n)
    notes.insert(0, f"Trip vlog: {len(shots)} shots from {len(good)} files, cut to “{track['title']}”: "
                    f"{round(100 * mix['camera'])}% camera, {round(100 * mix['drone'])}% drone, {round(100 * mix['photo'])}% photos ({n_photos})")
    notes.insert(1, "The song, as it was read: " + ", ".join(f"{p['kind']} {half_time(beats, 2 * p['a']):.0f}–{half_time(beats, 2 * p['b']):.0f} s" for p in parts)
                 + (f"; {len([g for g in song.get('dropouts') or [] if g[1] <= n])} dropouts" if any(g[1] <= n for g in song.get("dropouts") or []) else ""))
    return {"shoot_id": shoot_id, "title": name, "started_at": datetime.fromtimestamp(items[0]["t"]).astimezone().isoformat(),
            "duration": round(total, 2), "scenes": out_scenes,
            "track": {k: tracks[0][k] for k in ("id", "title", "path", "offset")}, "tracks": tracks, "sfx": [],
            "render": {"aspect": aspect or ("9:16" if shape == "tall" else "16:9"), "look": None, "music_amount": "full", "camera_sound": True,
                       "shutter": True, "bars": False, "music_in": "quick", "music_out": "soft", "loudness": LOUDNESS, "fps": FPS},
            "mode": "recommended", "sync": "tight", "style": "trip", "prompt": None, "understood": [], "reader": None, "notes": notes,
            "trip": {"fps": FPS, "bpm": round(60.0 / period, 2), "mix": mix, "offsets": {d: o for d, o in sorted(offsets.items())},
                     "flat_steady": sorted(flat), "files": len(good), "shots": len(shots), "photos": n_photos, "slow": slow, "bursts": bursts, "musicality": level,
                     "song": {"read_from": song.get("from"), "beats": n, "intro": song.get("intro"),
                              "drops": [d for d in song.get("drops") or [] if d["beat"] < n],
                              "breakdowns": [g for g in song.get("breakdowns") or [] if g[0] < n],
                              "dropouts": [g for g in song.get("dropouts") or [] if g[1] <= n]},
                     "sections": [{"name": next((s["part"] for s in slots if s["a"] == 2 * p["a"]), p["kind"]), "role": p["kind"], "beats": p["b"] - p["a"],
                                   "at": round(half_time(beats, 2 * p["a"]), 3),
                                   "filled": sum(max(0, min(x["b"], 2 * p["b"]) - max(x["a"], 2 * p["a"])) for x in shots) / 2}
                                  for p in parts]}}


def plan_or(classic, **kw) -> dict:
    """The trip vlog plan, or the plan `classic()` makes when this footage cannot carry one (too little of it, or no
    song to cut to), with a note saying so."""
    try:
        return plan_trip(**kw)
    except ValueError as e:
        plan = classic()
        plan.setdefault("notes", []).append(f"Not cut as a trip vlog: {str(e).rstrip('.')}. The standard cut was used")
        return plan


def _place_names(scenes: list[list[dict]]) -> dict[str, str]:
    """A name for each place: the one the catalog already holds for its files, else the nearest named feature."""
    out: dict[str, str] = {}
    for sc in scenes:
        p = sc[0]["place"]
        if p in out:
            continue
        held = Counter(str(k["c"]["place"]).split(",")[0].strip() for k in sc if k["c"].get("place"))
        if held:
            out[p] = held.most_common(1)[0][0]
            continue
        fix = next((k["gps"] for k in sc if k["gps"]), None)
        if fix:
            try:
                from . import places
                hit = places.nearest(*fix)
                if hit:
                    out[p] = hit["name"]
            except Exception:  # noqa: BLE001
                pass
    return out


def _caption(place: str | None, scene: list[dict]) -> str:
    d = datetime.fromtimestamp(scene[0]["t"]).astimezone()
    return " · ".join(b for b in (place, f"{d:%B} {d.day}") if b)


def _credits(items: list[dict], used: set[int], names: dict[str, str], offsets: dict, track: dict) -> str:
    """The closing lines: the places, the dates, and the music."""
    shown = [k for k in items if k["id"] in used]
    if not shown:
        return ""
    a, b = datetime.fromtimestamp(shown[0]["t"]).astimezone(), datetime.fromtimestamp(shown[-1]["t"]).astimezone()
    when = (f"{a:%B} {a.day}, {a.year}" if a.date() == b.date() else f"{a:%B} {a.day} – {b.day}, {a.year}" if (a.year, a.month) == (b.year, b.month)
            else f"{a:%B} {a.day} – {b:%B} {b.day}, {b.year}" if a.year == b.year else f"{a:%B} {a.year} – {b:%B} {b.year}")
    where = list(dict.fromkeys(names[k["place"]] for k in shown if k["place"] in names))
    lines = [" · ".join(([", ".join(where[:3])] if where else []) + [when])]
    tags = {}
    with db.session() as con:
        r = db.row(con.execute("SELECT title, tags FROM tracks WHERE id=?", (track["id"],)).fetchone())
    if r:
        tags = r.get("tags") if isinstance(r.get("tags"), dict) else {}
        song = f"{tags['title']} — {tags['artist']}" if tags.get("title") and tags.get("artist") else str(r["title"]).replace(" · ", " — ")
        lines.append(f"Music: {song}"[:story.WORD_MAX])
    return "\n".join(lines)
