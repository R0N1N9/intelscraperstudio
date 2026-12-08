"""Trip vlog: one edit of a whole trip, made by rules alone.

Point it at a date range, a set of shoots or one shoot and it curates: the best shot of every part of the trip,
in the order it happened, cut to the sections and beats of one song. Nothing here asks a model anything. It goes
by what the catalog already holds: scores and metrics, best moments, look-alike hashes, GPS, EXIF, and the song's
beats and sections. The same footage and settings always give the same edit, and every choice is written into
the plan (why a shot is in, which subject group it belongs to, which section of the song it fills).

The rules, in short:
  * camera footage is the body (about 55% of the time on screen), drone footage steadies it (20 to 25%), photos
    fill the rest, in quick runs between the video holds;
  * each place opens on a drone shot when it has one, then goes wide, medium, detail;
  * a subject is used once; only a quick run of photos may repeat one;
  * device clocks are set right before anything is ordered;
  * shot lengths are whole beats, each section of the song is filled exactly, and every cut lands on a frame
    within one frame of its beat;
  * the title sits on the first drop, a caption names each place, the credits close the last shot.
"""
from __future__ import annotations

import math
import subprocess
from collections import Counter
from datetime import datetime
from pathlib import Path

import numpy as np

from . import analyze, config, db, ingest, media, photo, story

FPS = story.FPS
MIX = {"camera": 0.55, "drone": 0.225, "photo": 0.225}     # the share of screen time each source aims for
MIX_RANGE = {"camera": (0.40, 0.70), "drone": (0.12, 0.32), "photo": (0.08, 0.35)}
PLACE_KM = 3.0          # GPS fixes this close together are one place
BORROW_HOURS = 2.0      # a clip with no GPS takes the place of the nearest GPS-tagged clip filmed within this long
GAP_MINUTES = 90.0      # with no place to go by, a pause this long starts a new scene
DUP_BITS = 10           # look-alike hashes this close are one subject
ANGLE_BITS = 20         # two drone shots may follow one another only when they look at least this different
CLOCK_STEP, CLOCK_SPAN, CLOCK_NEAR = 1800.0, 14 * 3600.0, 1800.0
MAX_SECONDS = 240.0
TITLE_HOLD = 4.5
DRONE_BEATS, CAM_BEATS, PHOTO_BEATS, INTRO_BEATS = 8, (8, 4), 2, 4
BURST = (3, 6)          # photos in one run
OUTRO_BEATS = 16
SUNSET_BEATS = 12       # a drone shot in the light around sunrise or sunset is held this long
SUN_LOW = (-5.0, 7.0)   # degrees above the horizon that count as that light
LOUDNESS = -13.0        # LUFS, with the true peak at or under -1 dBTP
SCALE = {0: "wide", 1: "medium", 2: "detail"}


def _stamp(c: dict) -> float | None:
    try:
        return ingest.to_dt(c["recorded_at"]).timestamp() if c.get("recorded_at") else None
    except Exception:  # noqa: BLE001
        return None


def sun_height(lat: float, lon: float, ts: float) -> float:
    """How many degrees the sun stood above the horizon at a place and a moment (to about a degree)."""
    day = ts / 86400.0 - 10957.5                # days since noon on 1 January 2000
    mean = math.radians((357.529 + 0.98560028 * day) % 360)
    lng = math.radians((280.459 + 0.98564736 * day) % 360) + math.radians(1.915) * math.sin(mean) + math.radians(0.020) * math.sin(2 * mean)
    tilt = math.radians(23.439 - 0.00000036 * day)
    dec = math.asin(math.sin(tilt) * math.sin(lng))
    ra = math.atan2(math.cos(tilt) * math.sin(lng), math.cos(lng))
    hour = math.radians((280.46061837 + 360.98564736629 * day + lon) % 360) - ra
    la = math.radians(lat)
    return math.degrees(math.asin(math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(hour)))


def low_sun(k: dict) -> bool:
    """Filmed around sunrise or sunset: the light a view from the air is worth holding for."""
    return k["gps"] is not None and SUN_LOW[0] <= sun_height(k["gps"][0], k["gps"][1], k["t"]) <= SUN_LOW[1]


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
    """Runs of one place, in time order. A place gone back to later is a new scene."""
    out: list[list[dict]] = []
    for k in items:
        if out and out[-1][0]["place"] == k["place"]:
            out[-1].append(k)
        else:
            out.append([k])
    return out


# ---------------------------------------------------------------- the song

def song_sections(track: dict, limit: float) -> tuple[list[float], list[dict]]:
    """The song's beats up to `limit` seconds, and its sections as runs of beats: [{name, energy, a, b}] with the
    section holding beats a to b (b not included). A section too short to hold a shot joins the one before it."""
    beats = [float(b) for b in (track.get("beats") or [])]
    if len(beats) < 16:
        raise ValueError("That song has no beats to cut to")
    period = (beats[-1] - beats[0]) / (len(beats) - 1)
    lead: list[float] = []      # a quiet opening where no beat was heard: the beat is counted back to the start
    while period > 0.2 and beats[0] - (len(lead) + 1) * period >= -1e-6:
        lead.append(round(max(0.0, beats[0] - (len(lead) + 1) * period), 3))
    beats = lead[::-1] + beats
    beats = [b for b in beats if b <= limit + 1e-6]
    n = len(beats) - len(beats) % 4
    beats = beats[:n]
    secs = [s for s in (track.get("sections") or []) if isinstance(s, dict)]
    if not secs:
        secs = [{"name": "Song", "start": 0.0, "end": beats[-1] + period, "energy": 0.5}]
    out: list[dict] = []
    for s in secs:
        b = next((i for i, x in enumerate(beats) if x >= float(s.get("end") or 0) - period / 2), n)
        a = out[-1]["b"] if out else 0
        if b - a <= 0:
            continue
        if out and b - a < 8:
            out[-1]["b"] = b
        else:
            out.append({"name": str(s.get("name") or "Section"), "energy": float(s.get("energy") or 0), "a": a, "b": b})
    if not out:
        raise ValueError("That song is too short to cut a trip to")
    out[-1]["b"] = n
    return beats, out


def roles(secs: list[dict], has_intro: bool) -> None:
    """Name what each section of the song is for: intro, title (the first drop), body, climax, with the outro hold
    taken from the end of the last one."""
    drop = next((i for i, s in enumerate(secs[:3]) if i and s["name"].lower() in ("chorus", "drop")), 1 if len(secs) > 1 else 0)
    if not has_intro:
        drop = 0
    for i, s in enumerate(secs):
        s["role"] = "intro" if i < drop else "title" if i == drop else "body"
    later = [i for i in range(drop + 1, len(secs))]
    if later:
        top = max(later, key=lambda i: (secs[i]["energy"], -i))
        secs[top]["role"] = "climax"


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


def calm_start(c: dict, need: float, look: bool = True, rate: int = 6) -> tuple[float, int]:
    """Where in a clip a shot of `need` seconds should start: on its best moment, moved off any whip-pan or blur.
    Returns the start and how many rough moments are still inside (0 when it is clean)."""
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
    n = max(1, int(round(need * rate)))
    if len(bad) <= n:
        return round(start, 3), int(bad.sum())
    runs = np.convolve(bad.astype(np.int32), np.ones(n, np.int32), "valid")
    want = int(round((start - lo) * rate))
    i = min(range(len(runs)), key=lambda j: (int(runs[j]), abs(j - want), j))
    return round(min(max(0.0, dur - need), lo + i / rate), 3), int(runs[i])


# ---------------------------------------------------------------- filling the song with shots

class _Fill:
    """Chooses shots for runs of beats, keeping count of the mix, of the subjects used and of what came before."""

    def __init__(self, period: float):
        self.period = period
        self.beats = {"camera": 0, "drone": 0, "photo": 0}
        self.used: set[int] = set()
        self.subjects: set[str] = set()
        self.prev: dict | None = None

    def room(self, k: dict, beats: int) -> bool:
        return k["kind"] == "photo" or float(k["c"].get("duration") or 0) >= beats * self.period + 0.15

    def free(self, k: dict, burst: bool = False) -> bool:
        if k["id"] in self.used:
            return False
        return burst or (k["dup"] not in self.subjects and not (self.prev and self.prev["dup"] == k["dup"]))

    def link(self, k: dict) -> float:
        """How well a shot follows the one before it: stepping in closer, and light that carries across the cut."""
        p = self.prev
        if p is None:
            return 0.0
        step = 1.0 if k["scale"] == p["scale"] + 1 else 0.4 if k["scale"] == p["scale"] and k["src"] != p["src"] else 0.0
        light = 1.0 - min(1.0, abs(k["light"] - p["light"]) / 50.0) if k["light"] is not None and p["light"] is not None else 0.5
        return round(step + 0.6 * light, 2)

    def best(self, pool: list[dict], beats: int, burst: bool = False) -> dict | None:
        fit = [k for k in pool if self.free(k, burst) and self.room(k, beats)]
        if not fit:
            return None
        return max(fit, key=lambda k: (round(k["q"] + 8.0 * self.link(k), 2), -k["t"], -k["id"]))

    def take(self, k: dict, beats: int, why: str, burst: bool = False) -> dict:
        shot = {"k": k, "beats": beats, "why": why, "link": self.link(k), "burst": burst}
        self.used.add(k["id"])
        self.subjects.add(k["dup"])
        self.beats[k["src"]] += beats
        self.prev = k
        return shot

    def wants(self, kinds: list[str]) -> str:
        total = sum(self.beats.values()) or 1
        return max(kinds, key=lambda s: (MIX[s] - self.beats[s] / total, -list(MIX).index(s)))

    def place(self, pool: list[dict], beats: int, opener: bool = True) -> tuple[list[dict], int]:
        """Shots from one place for `beats` beats: a drone shot to open, then camera film and runs of photos, by
        whichever the mix is shortest of. Returns the shots and the beats it could not fill."""
        drones = [k for k in pool if k["src"] == "drone"]
        cams = [k for k in pool if k["src"] == "camera"]
        photos = [k for k in pool if k["src"] == "photo"]
        out: list[dict] = []
        left = beats
        def held(k: dict) -> int:
            return SUNSET_BEATS if left >= SUNSET_BEATS + 4 and low_sun(k) and self.room(k, SUNSET_BEATS) else DRONE_BEATS
        if opener and left >= DRONE_BEATS:
            k = self.best(drones, DRONE_BEATS)
            if k:
                n = held(k)
                out.append(self.take(k, n, "opens the place: the steadiest wide view of it" + (", held for the low sun" if n > DRONE_BEATS else "")))
                left -= n
        while left >= PHOTO_BEATS:
            can = []
            cam_beats = next((n for n in CAM_BEATS if left >= n and self.best(cams, n)), None)
            if cam_beats:
                can.append("camera")
            last_drone = bool(out) and out[-1]["k"]["src"] == "drone"
            other = [k for k in drones if not last_drone or (k["hash"] and out[-1]["k"]["hash"]
                                                             and analyze.hamming(k["hash"], out[-1]["k"]["hash"]) >= ANGLE_BITS)]
            # not as the place's last shot when anything else fits: the next place opens from the air
            if left >= DRONE_BEATS and self.best(other, DRONE_BEATS) and (left > DRONE_BEATS + PHOTO_BEATS or not can):
                can.append("drone")
            ready = [k for k in photos if self.free(k, True)]
            run = min(BURST[1], len(ready), left // PHOTO_BEATS)
            if run >= BURST[0] and not (out and out[-1]["burst"]):
                can.append("photo")
            if not can:
                break
            kind = self.wants(can)
            if kind == "camera":
                k = self.best(cams, cam_beats)
                out.append(self.take(k, cam_beats, f"camera film, the best of this place that follows on ({SCALE[k['scale']]})"))
                left -= cam_beats
            elif kind == "drone":
                k = self.best(other, DRONE_BEATS)
                n = held(k)
                out.append(self.take(k, n, "a second view from the air, at another angle" + (", held for the low sun" if n > DRONE_BEATS else "")))
                left -= n
            else:
                run -= run % 2 if run > BURST[0] else 0     # an even run hands back to video on a downbeat
                chosen = sorted(sorted(ready, key=lambda k: (-k["q"], k["t"], k["id"]))[:run], key=lambda k: (k["t"], k["id"]))
                for k in chosen:
                    out.append(self.take(k, PHOTO_BEATS, "one of a quick run of photos", burst=True))
                left -= run * PHOTO_BEATS
        return out, left


def _stretch(shots: list[dict], extra: int, period: float) -> int:
    """Give beats nothing was found for to shots that can hold longer: video with film to spare first, then photos."""
    for pick in (lambda s: s["k"]["kind"] == "video", lambda s: True):
        for s in reversed(shots):
            if extra <= 0:
                return 0
            if not pick(s) or s["burst"] and s["k"]["kind"] == "photo" and extra > 6:
                continue
            k = s["k"]
            cap = 16 if k["kind"] == "photo" else int((float(k["c"].get("duration") or 0) - 0.15) / period)
            add = min(extra, max(0, min(cap, 16) - s["beats"]))
            s["beats"] += add
            extra -= add
    return extra


def _order_by_scale(shots: list[dict], period: float) -> None:
    """Inside one place the camera shots go wide, medium, detail; ties stay in the order they were filmed."""
    slots = [i for i, s in enumerate(shots) if s["k"]["src"] == "camera"]
    ks = sorted((shots[i]["k"] for i in slots), key=lambda k: (k["scale"], k["t"], k["id"]))
    for i, k in zip(slots, ks):
        if float(k["c"].get("duration") or 0) < shots[i]["beats"] * period + 0.15:
            return          # a clip too short for the slot it would move to: leave the order found
    for i, k in zip(slots, ks):
        shots[i]["k"] = k


def plan_trip(shoot_id: int | None = None, clip_ids: list[int] | None = None, target: float | None = None,
              track_id: int | None = None, title: str | None = None, captions: bool = True, aspect: str | None = None,
              look: bool = True, shape: str | None = None) -> dict:
    """The plan for a trip vlog, in the shape every other plan has, so it renders, opens in the editor and exports
    like one. `look` off skips opening the clips (to find calm windows); everything else comes from the catalog."""
    cfg = config.load()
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
    if len(good) < 6:
        raise ValueError("There is too little footage here for a trip vlog")
    items = [{"id": c["id"], "c": c, "kind": c["kind"], "src": source(c), "t": _stamp(c) + offsets.get(device(c), 0.0),
              "gps": _gps(c), "q": quality(c, flat), "scale": scale_of(c), "hash": c.get("dhash"),
              "light": (c.get("metrics") or {}).get("light") if isinstance(c.get("metrics"), dict) else None} for c in good]
    items.sort(key=lambda k: (k["t"], k["id"]))
    set_places(items)
    set_subjects(items)
    scenes = scenes_of(items)

    when = (items[0]["t"], items[-1]["t"])
    track = story.pick_track(float(target or MAX_SECONDS), track_id, when=None if track_id else when)
    if not track or len(track.get("beats") or []) < 16:
        raise ValueError("A trip vlog is cut to a song. Add music to the library first.")
    if track.get("playlist"):
        notes.append(f"Music: “{track['title']}”, which you added to the playlist “{track['playlist']['name']}” on {track['playlist']['added_on']}, around the trip")
    period = (float(track["beats"][-1]) - float(track["beats"][0])) / (len(track["beats"]) - 1)

    # how long: the song, up to four minutes, and no longer than the footage can fill without repeating itself
    groups = {"drone": set(), "camera": set(), "photo": set()}
    for k in items:
        groups[k["src"]].add(k["dup"])
    fill_beats = DRONE_BEATS * len(groups["drone"]) + 6 * len(groups["camera"]) + 3 * sum(1 for k in items if k["src"] == "photo")
    limit = min(float(target or MAX_SECONDS), float(track.get("duration") or MAX_SECONDS), MAX_SECONDS if not target else 1e9,
                max(16 * period, 0.8 * fill_beats * period))
    if target and limit < 0.5 * min(float(target), float(track.get("duration") or target)):
        raise ValueError("There is too little footage here for a trip vlog of that length")     # the standard cut stretches further
    beats, secs = song_sections(track, limit)
    photos_all = [k for k in items if k["src"] == "photo"]
    roles(secs, has_intro=len(photos_all) >= 2 and len(secs) > 2)

    # which scenes the song has room for: every place where there is room, the strongest when there is not
    def weight(sc: list[dict]) -> float:
        return round(sum(sorted((k["q"] for k in sc), reverse=True)[:6]) + 2.0 * len({k["dup"] for k in sc}), 1)
    body = [s for s in secs if s["role"] != "intro"]
    seats = sum(max(1, min(2 if len(scenes) <= 2 * len(body) else 4, (s["b"] - s["a"]) // 16)) for s in body)
    big = max(range(len(scenes)), key=lambda i: (weight(scenes[i]), -i))
    keep = sorted(sorted(range(len(scenes)), key=lambda i: (i != big, -weight(scenes[i]), i))[:seats])
    if len(keep) < len(scenes):
        notes.append(f"{len(scenes) - len(keep)} of the {len(scenes)} parts of the trip had no room in the song; the strongest are in")
    chosen = [scenes[i] for i in keep]
    big_at = keep.index(big)

    # seat the scenes in the sections, in the order shot, with the biggest part of the trip in the song's strongest
    top = next((i for i, s in enumerate(body) if s["role"] == "climax"), None)
    seat: list[list[list[dict]]] = [[] for _ in body]
    if top is None or len(body) < 2:
        for j, sc in enumerate(chosen):
            seat[min(len(body) - 1, j * len(body) // max(1, len(chosen)))].append(sc)
    else:
        before, after = chosen[:big_at], chosen[big_at + 1:]
        seat[top].append(chosen[big_at])
        if not top:
            after = before + after
            before = []
        for j, sc in enumerate(before):
            seat[min(top - 1, j * top // max(1, len(before)))].append(sc)
        if top == len(body) - 1:
            for sc in after:
                seat[top].append(sc)
        else:
            n_after = len(body) - top - 1
            for j, sc in enumerate(after):
                seat[top + 1 + min(n_after - 1, j * n_after // max(1, len(after)))].append(sc)
    # fewer places than that leaves sections empty: then the places simply follow one another in the order they
    # were visited, each for as much of the song as it has footage for, and a place may run across a section line
    preset: list[list[int] | None] = [None] * len(body)
    if chosen and any(not row for row in seat):
        def holds(sc: list[dict]) -> int:      # the beats a place can fill without showing anything twice
            one: dict = {}
            for k in sc:
                one[k["dup"]] = max(one.get(k["dup"], 0), PHOTO_BEATS if k["src"] == "photo" else DRONE_BEATS)
            return max(8, sum(one.values()))
        size = [s["b"] - s["a"] for s in body]
        lines = [sum(size[:i]) for i in range(len(size) + 1)]
        caps = [holds(sc) for sc in chosen]
        edges = [0]
        for j in range(len(chosen)):
            e = lines[-1] if j == len(chosen) - 1 else int(round(lines[-1] * sum(caps[:j + 1]) / sum(caps) / 8)) * 8
            near_line = min(lines, key=lambda x: (abs(x - e), x))
            e = near_line if abs(near_line - e) < 8 else e
            edges.append(min(lines[-1], max(e, edges[-1])))
        seat = [[] for _ in body]
        preset = [[] for _ in body]
        for i in range(len(body)):
            for j, sc in enumerate(chosen):
                share = min(lines[i + 1], edges[j + 1]) - max(lines[i], edges[j])
                if share > 0:
                    seat[i].append(sc)
                    preset[i].append(share)
    order = [sc for row in seat for sc in row]

    fill = _Fill(period)
    laid: list[dict] = []       # {"section": i, "scene": the scene's items, "shots": [...]}
    # intro: the first photos of the trip, four beats each
    for s in (x for x in secs if x["role"] == "intro"):
        n, shots = (s["b"] - s["a"]) // INTRO_BEATS, []
        early = sorted(photos_all, key=lambda k: (k["t"], k["id"]))
        for k in early:
            if len(shots) >= n:
                break
            if fill.free(k):
                shots.append(fill.take(k, INTRO_BEATS, "arriving: one of the first photos of the trip"))
        left = (s["b"] - s["a"]) - INTRO_BEATS * len(shots)
        if left and shots:
            left = _stretch(shots, left, period)
        if left:    # no photos to open on: film from the first place instead
            more, left = fill.place(order[0] if order else items, left, opener=False)
            shots += more
            left = _stretch(shots, left, period) if shots else left
        if left:
            raise ValueError("There is too little footage here for a trip vlog")
        laid.append({"section": secs.index(s), "scene": None, "shots": shots})
    # the body: one or two places a section, and the outro hold at the very end
    hold = None
    for bi, s in enumerate(body):
        total = s["b"] - s["a"]
        last = bi == len(body) - 1
        if last:
            calm = [k for k in items if k["kind"] == "video" and fill.room(k, 8)]
            # a short last section is all close
            hold_beats = min(OUTRO_BEATS, max(8, total // 2 - total // 2 % 4)) if total >= 16 else total if total >= 4 else 0
            if hold_beats and calm:
                total -= hold_beats
        row = seat[bi] or ([order[-1]] if order else [items])
        share = [max(1.0, weight(sc)) for sc in row]
        cuts, given = [], 0
        for j, sc in enumerate(row):
            b = total - given if j == len(row) - 1 else max(8, int(round(total * share[j] / sum(share) / 4)) * 4)
            b = max(0, min(b, total - given))
            cuts.append(b)
            given += b
        if preset[bi] and len(preset[bi]) == len(row):
            cuts, over = list(preset[bi]), sum(preset[bi]) - total     # the close takes its beats from the last place
            for j in range(len(cuts) - 1, -1, -1):
                cut_by = min(cuts[j], max(0, over))
                cuts[j] -= cut_by
                over -= cut_by
        carry = 0
        blocks = []
        for sc, b in zip(row, cuts):
            # a place that runs on from the section before has had its opening view already
            shots, left = fill.place(sc, b + carry, opener=not (laid and laid[-1]["scene"] is sc))
            _order_by_scale(shots, period)
            carry = left
            blocks.append((sc, shots))
        if carry:
            every = [x for _, shots in blocks for x in shots]
            carry = _stretch(every, carry, period)
        if carry:       # still short: more of the places already in this section, then anything not yet used
            for pool in [k for sc in row for k in sc], items:
                more, carry = fill.place(pool, carry, opener=False)
                if more:
                    blocks[-1][1].extend(more)
                carry = _stretch([x for _, shots in blocks for x in shots], carry, period) if carry else 0
                if not carry:
                    break
        if carry:
            raise ValueError("There is too little footage here for a trip vlog")
        for sc, shots in blocks:
            if shots:
                laid.append({"section": secs.index(s), "scene": sc, "shots": shots})
        if last and total != s["b"] - s["a"]:
            hold_beats = (s["b"] - s["a"]) - total
            fill.prev = None
            # the close: the strongest calm shot not yet used, held to the end
            calm = [k for k in items if k["kind"] == "video" and k["id"] not in fill.used and k["dup"] not in fill.subjects and fill.room(k, hold_beats)]
            calm = calm or [k for k in items if k["kind"] == "video" and k["id"] not in fill.used and fill.room(k, hold_beats)]
            calm = calm or [k for k in items if k["kind"] == "video" and fill.room(k, hold_beats)]
            def stillness(k: dict) -> float:
                m = k["c"].get("metrics") if isinstance(k["c"].get("metrics"), dict) else {}
                return k["q"] + (15.0 if k["src"] == "drone" else 0.0) - 4.0 * min(5.0, float(m.get("movement_px") or 0))
            k = max(calm, key=lambda k: (round(stillness(k), 2), k["t"], k["id"]))
            hold = fill.take(k, hold_beats, "the close: the strongest calm shot, held to the end")
            laid.append({"section": secs.index(s), "scene": [k], "shots": [hold], "outro": True})

    # beats to frames: every cut on the frame nearest its beat, counted from the start so nothing drifts
    flat_shots = [x for blk in laid for x in blk["shots"]]
    edge = [0]
    at = 0
    for x in flat_shots:
        at += x["beats"]
        t = beats[at] if at < len(beats) else beats[-1] + (at - len(beats) + 1) * period
        edge.append(int(round(t * FPS)))
    clips_by = {k["id"]: k["c"] for k in items}
    rough_left = 0
    for i, x in enumerate(flat_shots):
        x["length"] = math.floor((edge[i + 1] - edge[i]) / FPS * 1000) / 1000
        x["frames"] = edge[i + 1] - edge[i]
        k = x["k"]
        if k["kind"] == "video":
            x["start"], bad = calm_start(k["c"], x["length"], look)
            rough_left += bad > 0
    if rough_left:
        notes.append(f"{rough_left} {'shot has' if rough_left == 1 else 'shots have'} a quick pan or a blur inside; no calmer stretch of that clip was long enough")

    # into the shape every plan has
    names = _place_names([sc for blk in laid for sc in [blk["scene"]] if sc])
    out_scenes: list[dict] = []
    t_at = 0.0
    seen_scene: dict[int, int] = {}
    title_done = False
    for blk in laid:
        sec = secs[blk["section"]]
        key = id(blk["scene"]) if blk["scene"] is not None else -1
        place = blk["scene"][0]["place"] if blk["scene"] else None
        label = "Arriving" if blk["scene"] is None else "The close" if blk.get("outro") else names.get(place) or story._scene_label([k["c"] for k in blk["scene"]])
        segs = []
        for x in blk["shots"]:
            k, c = x["k"], x["k"]["c"]
            seg = {"clip_id": c["id"], "name": c["src_name"], "kind": c["kind"], "path": c["path"], "score": k["q"],
                   "length": x["length"], "start": 0.0 if c["kind"] == "photo" else x["start"],
                   "log": False if c["kind"] == "photo" else media.is_log(c.get("color_profile")), "aerial": k["src"] == "drone",
                   "why": x["why"], "dup_group": k["dup"], "section": sec["name"], "role": sec["role"], "beats": x["beats"],
                   "frames": x["frames"], "link": x["link"], "source": k["src"], "place": names.get(k["place"]) or k["place"],
                   **({"burst": True} if x["burst"] else {})}
            if c["kind"] == "photo" and c.get("edit"):
                seg["edit"] = c["edit"]
            segs.append(seg)
        if sec["role"] == "title" and not title_done and segs:
            first = next((g for g in segs if g["aerial"]), segs[0])
            first["words"] = [{"text": name[:story.WORD_MAX], "role": "title", "place": "center", "at": 0.0,
                               "hold": round(min(TITLE_HOLD, first["length"]), 3)}]
            title_done = True
        if captions and blk["scene"] is not None and not blk.get("outro") and key not in seen_scene:
            text = _caption(names.get(place), blk["scene"])
            spot = next((g for g in segs if not g.get("words") and g["kind"] == "video"), None)
            if text and spot:
                spot["words"] = [{"text": text[:story.WORD_MAX], "role": "stamp", "place": "corner", "at": 0.0,
                                  "hold": round(min(3.0, spot["length"]), 3)}]
        if out_scenes and blk["scene"] is not None and not blk.get("outro") and seen_scene.get(key) == len(out_scenes):
            out_scenes[-1]["segments"] += segs     # the same place, run on into the song's next section: one scene
        else:
            out_scenes.append({"label": label, "start": round(t_at, 2), "segments": segs, "section": sec["name"], "role": sec["role"]})
        if blk["scene"] is not None and not blk.get("outro"):
            seen_scene[key] = len(out_scenes)
        t_at += sum(g["length"] for g in segs)
    total = edge[-1] / FPS
    tracks = [{"id": track["id"], "title": track["title"], "path": track["path"], "offset": 0.0, "start": 0.0, "end": None}]
    last = out_scenes[-1]["segments"][-1]
    credit = _credits(items, fill.used, names, offsets, track)
    if credit:
        last.setdefault("words", []).append({"text": credit, "role": "credits", "place": "bottom",
                                             "at": round(max(0.0, last["length"] - 4.0), 3), "hold": None})
    on = sum(fill.beats.values()) or 1
    mix = {s: round(fill.beats[s] / on, 3) for s in MIX}
    for d, off in sorted(offsets.items()):
        if off:
            notes.append(f"{d}'s clock was {abs(off) / 3600:g} h {'behind' if off > 0 else 'ahead'}; its files were put in their true order")
    if flat:
        notes.append(f"Steadiness could not be read on {', '.join(sorted(flat))}, so it was left out of the scores for that camera")
    if turned:
        notes.append(f"{len(turned)} {'clip is' if len(turned) == 1 else 'clips are'} turned on their side for this shape and left out")
    notes.insert(0, f"Trip vlog: {len(flat_shots)} shots from {len(good)} files, cut to “{track['title']}”: "
                    f"{round(100 * mix['camera'])}% camera, {round(100 * mix['drone'])}% drone, {round(100 * mix['photo'])}% photos")
    return {"shoot_id": shoot_id, "title": name, "started_at": datetime.fromtimestamp(items[0]["t"]).astimezone().isoformat(),
            "duration": round(total, 2), "scenes": out_scenes,
            "track": {k: tracks[0][k] for k in ("id", "title", "path", "offset")}, "tracks": tracks, "sfx": [],
            "render": {"aspect": aspect or ("9:16" if shape == "tall" else "16:9"), "look": None, "music_amount": "full", "camera_sound": True,
                       "shutter": False, "bars": False, "music_in": "quick", "music_out": "soft", "loudness": LOUDNESS},
            "mode": "recommended", "sync": "tight", "style": "trip", "prompt": None, "understood": [], "reader": None, "notes": notes,
            "trip": {"fps": FPS, "bpm": round(60.0 / period, 2), "mix": mix, "offsets": {d: o for d, o in sorted(offsets.items())},
                     "flat_steady": sorted(flat), "files": len(good), "shots": len(flat_shots),
                     "sections": [{"name": s["name"], "role": s["role"], "beats": s["b"] - s["a"], "at": round(beats[s["a"]], 3),
                                   "filled": sum(x["beats"] for blk in laid if blk["section"] == i for x in blk["shots"])}
                                  for i, s in enumerate(secs)]}}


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
