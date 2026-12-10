"""Find anything in the library by when it was shot, what it shows and which device shot it.

"Dec 2024", "surfing last summer", "mavic sunsets 2023": the time span and the device are read with plain rules,
and what is left is the subject, matched against names, places, spoken words and (when content search is on)
what each picture shows. Nothing here leaves the PC.
"""
from __future__ import annotations

import calendar
import re
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

from . import db, ingest, media, vision

MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})
MONTHS["sept"] = 9
SEASONS = {"spring": 3, "summer": 6, "fall": 9, "autumn": 9, "winter": 12}
_MON = "|".join(sorted(MONTHS, key=len, reverse=True))
_Y = r"(?:19[89]\d|20\d\d)"
_EXPR = re.compile(rf"""\b(?:
    (?P<iso>{_Y}-\d{{2}}(?:-\d{{2}})?) |
    (?P<mdy>(?P<mdy_m>{_MON})\.?\s+(?P<mdy_d>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<mdy_y>{_Y})) |
    (?P<dmy>(?P<dmy_d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<dmy_m>{_MON})\.?,?\s+(?P<dmy_y>{_Y})) |
    (?P<my>(?P<my_m>{_MON})\.?,?\s+(?:of\s+)?(?P<my_y>{_Y})) |
    (?P<num>(?P<num_m>\d{{1,2}})/(?P<num_y>{_Y})) |
    (?P<season>(?:(?P<se_w>this|last)\s+)?(?P<se_n>spring|summer|fall|autumn|winter)(?:\s+(?:of\s+)?(?P<se_y>{_Y}))?) |
    (?P<rel>today|yesterday|(?P<rel_w>this|last|past)\s+(?:(?P<rel_n>\d+)\s+)?(?P<rel_u>day|week|month|year)s?) |
    (?P<y>{_Y}) |
    (?P<m>{_MON})
)\b""", re.X)
_BARE_NO = {"may", "march", "mar"}  # ordinary words too: they need a year beside them
_JOIN = re.compile(r"^\s*(?:to|-|–|—|through|thru|until|till|and)\s*$")
_LEAD = re.compile(r"\b(?:in|from|during|on|since|between|around|taken|shot|filmed)\s*$")
_FILL = {"show", "me", "find", "all", "everything", "anything", "every", "the", "my", "our", "of", "from", "in", "on",
         "at", "during", "content", "footage", "clip", "clips", "video", "videos", "photo", "photos", "picture",
         "pictures", "pics", "image", "images", "shot", "shots", "taken", "filmed", "with", "that", "have", "i", "we",
         "any", "some", "stuff", "things", "and", "a", "an", "make", "about", "want", "to", "see", "get", "give",
         "please", "by", "for", "is", "are", "was", "were", "there", "it", "only", "just", "media", "files"}
_PHOTO_WORDS = {"photo", "photos", "picture", "pictures", "pics", "image", "images", "stills"}
_VIDEO_WORDS = {"video", "videos", "clip", "clips", "footage"}
_GENERIC = {"camera", "unknown", "the", "and", "mark", "pro"}
_ALIAS = {"drone": ("dji", "mavic", "air", "mini"), "aerial": ("dji", "mavic"), "phone": ("pixel", "iphone", "galaxy", "samsung", "apple", "google")}


def _month(y: int, m: int) -> tuple[date, date]:
    return date(y, m, 1), date(y + (m == 12), m % 12 + 1, 1)


def _span(m: re.Match, today: date) -> tuple[date, date, str] | None:
    """The first day, the day after the last, and a name for the span."""
    try:
        if m["iso"]:
            p = [int(x) for x in m["iso"].split("-")]
            if len(p) == 3:
                d = date(*p)
                return d, d + timedelta(days=1), f"{d:%B} {d.day}, {d.year}"
            a, b = _month(p[0], p[1])
            return a, b, f"{a:%B %Y}"
        for k in ("mdy", "dmy"):
            if m[k]:
                d = date(int(m[k + "_y"]), MONTHS[m[k + "_m"]], int(m[k + "_d"]))
                return d, d + timedelta(days=1), f"{d:%B} {d.day}, {d.year}"
        if m["my"] or m["num"]:
            mon = MONTHS[m["my_m"]] if m["my"] else int(m["num_m"])
            a, b = _month(int(m["my_y"] or m["num_y"]), mon)
            return a, b, f"{a:%B %Y}"
        if m["season"]:
            first = SEASONS[m["se_n"]]
            y = int(m["se_y"]) if m["se_y"] else today.year - (date(today.year, first, 1) > today)
            if m["se_w"] == "last" and not m["se_y"] and date(y, first, 1) <= today < date(y + (first == 12), (first + 2) % 12 + 1, 1):
                y -= 1  # said during the season itself: the one before
            a = date(y, first, 1)
            b = date(y + (first == 12), (first + 2) % 12 + 1, 1)
            name = m["se_n"].capitalize() + (f" {y}–{str(y + 1)[2:]}" if first == 12 else f" {y}")
            return a, b, name
        if m["rel"]:
            tomorrow = today + timedelta(days=1)
            if m["rel"] == "today":
                return today, tomorrow, "Today"
            if m["rel"] == "yesterday":
                return today - timedelta(days=1), today, "Yesterday"
            w, n, u = m["rel_w"], int(m["rel_n"] or 0), m["rel_u"]
            if n or w == "past":  # the last 3 months: a stretch that ends today
                n = n or 1
                days = n * {"day": 1, "week": 7, "month": 30, "year": 365}[u]
                return today - timedelta(days=days), tomorrow, f"The last {n} {u}{'s' if n > 1 else ''}" if n > 1 else f"The last {u}"
            back = w == "last"
            if u == "day":
                d = today - timedelta(days=back)
                return d, d + timedelta(days=1), "Yesterday" if back else "Today"
            if u == "week":
                a = today - timedelta(days=today.weekday() + 7 * back)
                return a, a + timedelta(days=7), "Last week" if back else "This week"
            if u == "month":
                y, mo = (today.year, today.month - 1) if back else (today.year, today.month)
                if mo == 0:
                    y, mo = y - 1, 12
                a, b = _month(y, mo)
                return a, b, f"{a:%B %Y}"
            y = today.year - back
            return date(y, 1, 1), date(y + 1, 1, 1), str(y)
        if m["y"]:
            y = int(m["y"])
            return date(y, 1, 1), date(y + 1, 1, 1), str(y)
        if m["m"] and m["m"] not in _BARE_NO:
            mon = MONTHS[m["m"]]
            a, b = _month(today.year - (date(today.year, mon, 1) > today), mon)
            return a, b, f"{a:%B %Y}"
    except ValueError:  # the 31st of a short month, month 13
        return None
    return None


def parse_when(text: str, today: date | None = None) -> dict | None:
    """The time span named in a sentence, and the sentence without it. None when no time is named."""
    today = today or date.today()
    low = text.lower()
    found = [(m, s) for m in _EXPR.finditer(low) if (s := _span(m, today))]
    if not found:
        return None
    (m1, (a, b, name)) = found[0]
    cut_from, cut_to = m1.start(), m1.end()
    if len(found) > 1 and _JOIN.match(low[m1.end():found[1][0].start()]):
        m2, (a2, b2, name2) = found[1]
        if b2 > a:
            b, name, cut_to = b2, f"{name} to {name2}", m2.end()
    lead = _LEAD.search(low[:cut_from])
    if lead:
        cut_from = lead.start()
    return {"start": a.isoformat(), "end": b.isoformat(), "label": name,
            "rest": " ".join((text[:cut_from] + " " + text[cut_to:]).split())}


def _words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9][a-z0-9'-]*", s.lower())


def _device_filter(words: list[str], cameras: list[str]) -> tuple[list[str], list[str]]:
    """Cameras named in the request ("mavic", "a7c", "pixel", "drone"), and the words that named them."""
    hit, used = set(), []
    tokens = {c: set(_words(c)) for c in cameras}
    for w in words:
        if w in _GENERIC or len(w) < 3:
            continue
        keys = _ALIAS.get(w, (w,))
        match = {c for c, ts in tokens.items() if any(k in ts for k in keys)}
        if match:
            hit |= match
            used.append(w)
    return sorted(hit), used


def _singular(w: str) -> str:
    if len(w) > 4 and w.endswith(("ches", "shes", "xes", "sses")):
        return w[:-2]
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3]  # cities finds city (and citi finds nothing else)
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def _local_day(iso: str | None) -> date:
    return ingest.to_dt(iso).astimezone().date()


def _all() -> list[dict]:
    with db.session() as con:
        return db.rows(con.execute(
            "SELECT c.*, s.name AS shoot FROM clips c LEFT JOIN shoots s ON s.id=c.shoot_id ORDER BY c.recorded_at, c.id"))


_SLOW_WORDS = re.compile(r"\b(slow[\s-]?mo(tion)?|slomo|(60|120|240)\s?fps)\b", re.I)


def rates() -> list[dict]:
    """The frame rates video in the library was filmed at, with how many clips each: [{"fps", "videos", "slow"}]."""
    with db.session() as con:
        got = con.execute("SELECT ROUND(fps), COUNT(*) FROM clips WHERE kind='video' AND fps IS NOT NULL GROUP BY ROUND(fps) ORDER BY ROUND(fps)").fetchall()
    return [{"fps": int(f), "videos": n, "slow": f >= 59.9} for f, n in got if f]


GROUP_GAP_HOURS = 36.0
GROUP_KM = 60.0


def groups_by_place(ids: list[int], within=None) -> list[dict]:
    """Split a selection into groups shot together: files follow one another within a day and a half and stay within
    60 km of where the group began. Each is {"title", "ids"}, in the order they were shot."""
    import math
    within = read_borrow(within)
    want = set(ids)
    clips = [c for c in _all() if c["id"] in want and c.get("recorded_at")]
    pos = positions(_all(), within)
    clips.sort(key=lambda c: ingest.to_dt(c["recorded_at"]).timestamp())
    groups: list[list[dict]] = []
    anchor = last = None
    for c in clips:
        t, at = ingest.to_dt(c["recorded_at"]).timestamp(), pos.get(c["id"])
        far = bool(anchor and at and 111.2 * math.hypot(at[0] - anchor[0], (at[1] - anchor[1]) * math.cos(math.radians(at[0]))) > GROUP_KM)
        if not groups or t - last > GROUP_GAP_HOURS * 3600 or far:
            groups.append([])
            anchor = None
        groups[-1].append(c)
        anchor = anchor or (at and (at[0], at[1]))
        last = t
    out = []
    for g in groups:
        a, b = ingest.to_dt(g[0]["recorded_at"]).astimezone(), ingest.to_dt(g[-1]["recorded_at"]).astimezone()
        when = f"{a:%b} {a.day}, {a.year}" if a.date() == b.date() else f"{a:%b} {a.day} – {b:%b} {b.day}, {b.year}"
        parks = [c["place"] for c in g if c.get("place")]
        where = max(set(parks), key=parks.count) if parks else None
        if not where:
            spots = [pos[c["id"]] for c in g if c["id"] in pos]
            where = nearest_city(sum(x[0] for x in spots) / len(spots), sum(x[1] for x in spots) / len(spots)) if spots else None
        out.append({"title": f"{where} · {when}" if where else when, "ids": [c["id"] for c in g]})
    return out


def days() -> dict[str, int]:
    """How many files were shot on each day, by the clock where they were shot: {"2025-07-04": 31, ...}."""
    out: dict[str, int] = {}
    with db.session() as con:
        for r in con.execute("SELECT recorded_at FROM clips WHERE recorded_at IS NOT NULL"):
            k = _local_day(r["recorded_at"]).isoformat()
            out[k] = out.get(k, 0) + 1
    return out


def timeline() -> list[dict]:
    """How much was shot in each month, newest first."""
    out: dict[str, dict] = {}
    with db.session() as con:
        for r in con.execute("SELECT kind, recorded_at FROM clips"):
            d = _local_day(r["recorded_at"])
            m = out.setdefault(f"{d:%Y-%m}", {"month": f"{d:%Y-%m}", "videos": 0, "photos": 0})
            m["videos" if r["kind"] == "video" else "photos"] += 1
    return sorted(out.values(), key=lambda m: m["month"], reverse=True)


def devices() -> list[dict]:
    """Every camera, drone and phone in the library, with how much each one shot."""
    out: dict[str, dict] = {}
    with db.session() as con:
        for r in con.execute("SELECT camera, kind, recorded_at FROM clips"):
            name = r["camera"] or "Unknown camera"
            d = out.setdefault(name, {"name": name, "sort": media.device_kind(name), "videos": 0, "photos": 0,
                                      "first": r["recorded_at"], "last": r["recorded_at"]})
            d["videos" if r["kind"] == "video" else "photos"] += 1
            if r["recorded_at"]:
                d["first"] = min(d["first"] or r["recorded_at"], r["recorded_at"])
                d["last"] = max(d["last"] or r["recorded_at"], r["recorded_at"])
    return sorted(out.values(), key=lambda d: -(d["videos"] + d["photos"]))


def _stored_vectors(ids: set[int]) -> dict[int, np.ndarray]:
    with db.session() as con:
        return {r["clip_id"]: np.frombuffer(r["vec"], np.float32)
                for r in con.execute("SELECT clip_id, vec FROM embeds") if r["clip_id"] in ids}


def _looks_like(pool: list[dict], subject: str) -> tuple[dict[int, float], int]:
    """Clips whose picture matches the subject, from what content search has already looked at."""
    vecs = _stored_vectors({c["id"] for c in pool})
    missing = sum(1 for c in pool if c["id"] not in vecs and c.get("thumb"))
    if not vecs:
        return {}, missing
    q = vision.embed_text(f"a photo of {subject}")
    sims = {cid: float(v @ q) for cid, v in vecs.items()}
    top = max(sims.values())
    # a real match scores clearly above what unrelated pictures score, and near the best match in the library
    return {cid: v for cid, v in sims.items() if v >= max(FLOOR, top - NEAR)}, missing


FLOOR, NEAR = 0.243, 0.05  # measured on real photos with CLIP ViT-B/32: unrelated pictures top out near 0.24


BORROW_MINUTES = 1440   # a camera without GPS takes the place of a GPS-tagged file shot within a day, unless you say otherwise
MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
               "November", "December")


BORROW_CHOICES = (60, 360, 1440, 10080, 44640)


def read_borrow(v) -> int:
    """How far apart in time a file may be from the GPS-tagged one it takes its position from, in minutes."""
    if v in (None, ""):
        return BORROW_MINUTES
    try:
        v = int(float(v))
    except (TypeError, ValueError):
        raise ValueError("within must be a number of minutes")
    if not 1 <= v <= 31 * 1440:
        raise ValueError("within must be between 1 minute and 31 days")
    return v


def positions(clips: list[dict], within: int = BORROW_MINUTES) -> dict[int, tuple[float, float, bool]]:
    """Where each file was shot: (lat, lon, estimated). A file with its own GPS is placed by it. One without (a
    camera not paired with a phone) borrows the position of the GPS-tagged file shot closest in time, a drone's or
    a phone's, when that is within `within` minutes; failing that, its shoot's position."""
    import bisect
    has = lambda c: c.get("lat") is not None and c.get("lon") is not None and (c["lat"], c["lon"]) != (0, 0)  # noqa: E731
    own = sorted((ingest.to_dt(c["recorded_at"]).timestamp(), c["lat"], c["lon"]) for c in clips if has(c) and c.get("recorded_at"))
    times = [x[0] for x in own]
    with db.session() as con:
        shoots = {r["id"]: (r["lat"], r["lon"]) for r in con.execute("SELECT id, lat, lon FROM shoots WHERE lat IS NOT NULL AND lon IS NOT NULL")}
    out: dict[int, tuple[float, float, bool]] = {}
    for c in clips:
        if has(c):
            out[c["id"]] = (float(c["lat"]), float(c["lon"]), False)
            continue
        if own and c.get("recorded_at"):
            t = ingest.to_dt(c["recorded_at"]).timestamp()
            i = bisect.bisect_left(times, t)
            near = min((own[j] for j in (i - 1, i) if 0 <= j < len(own)), key=lambda x: abs(x[0] - t))
            if abs(near[0] - t) <= within * 60:
                out[c["id"]] = (float(near[1]), float(near[2]), True)
                continue
        if c.get("shoot_id") in shoots:
            lat, lon = shoots[c["shoot_id"]]
            out[c["id"]] = (float(lat), float(lon), True)
    return out


_cities: list | None = None
NEAR_KM = 80.0


def nearest_city(lat: float, lon: float) -> str | None:
    """The name of the closest town or city on the app's own map, when one is within 80 km. Works offline."""
    global _cities
    if _cities is None:
        import json
        try:
            _cities = json.loads((Path(__file__).resolve().parents[2] / "web" / "map.json").read_text(encoding="utf-8"))["cities"]
        except (OSError, ValueError, KeyError):
            _cities = []
    import math
    best, name = NEAR_KM, None
    k = math.cos(math.radians(lat))
    for c in _cities:
        if abs(c[3] - lat) > 1 or abs(c[4] - lon) > 2:
            continue
        d = 111.2 * math.hypot(c[3] - lat, (c[4] - lon) * k)
        if d < best:
            best, name = d, f"{c[0]}, {c[1]}" if c[1] and c[2] == "United States of America" else f"{c[0]}, {c[2]}" if c[2] else c[0]
    return name


def near_places(ids: set[int], within=None) -> dict[int, dict]:
    """Roughly where each of these files was shot: {id: {"near": city, "estimated": bool, "lat", "lon"}}. A file
    without GPS takes the position of a drone or phone file shot around the same time, as on the map."""
    out = {}
    for cid, (lat, lon, est) in positions(_all(), read_borrow(within)).items():
        if cid in ids:
            out[cid] = {"near": nearest_city(lat, lon), "estimated": bool(est), "lat": round(lat, 4), "lon": round(lon, 4)}
    return out


def read_months(months) -> list[int]:
    """Months of the year, from "6,7,8" or a list. Raises ValueError for anything else."""
    if not months:
        return []
    got = sorted({int(m) for m in (months.split(",") if isinstance(months, str) else months)})
    if any(not 1 <= m <= 12 for m in got):
        raise ValueError("months are numbers from 1 to 12")
    return got


def read_box(box) -> tuple[float, float, float, float] | None:
    """An area as south, west, north, east in degrees, from "s,w,n,e" or a list."""
    if not box:
        return None
    try:
        s, w, n, e = (float(x) for x in (box.split(",") if isinstance(box, str) else box))
    except (TypeError, ValueError):
        raise ValueError("box is four numbers: south, west, north, east")
    if not (-90 <= s < n <= 90 and -180 <= w <= 180 and -180 <= e <= 180 and w != e):
        raise ValueError("box is south, west, north, east in degrees, south below north")
    return s, w, n, e


def read_boxes(box) -> list[tuple[float, float, float, float]]:
    """Several areas: "s,w,n,e;s,w,n,e", a list of boxes, or one box. Footage inside any of them is kept."""
    if not box:
        return []
    if isinstance(box, str):
        parts = [x for x in box.split(";") if x.strip()]
    else:
        parts = list(box) if box and isinstance(box[0], (list, tuple, str)) else [box]
    if len(parts) > 24:
        raise ValueError("At most 24 areas at once")
    return [read_box(x) for x in parts]


def _span_words(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes} minutes"
    if minutes < 1440:
        return "the hour" if minutes == 60 else f"{minutes // 60} hours"
    return "a day" if minutes == 1440 else "a week" if minutes == 10080 else "a month" if minutes >= 43200 else f"{minutes // 1440} days"


def _inside(lat: float, lon: float, box: tuple) -> bool:
    s, w, n, e = box
    return s <= lat <= n and (w <= lon <= e if w < e else lon >= w or lon <= e)


def _months_label(ms: list[int]) -> str:
    if len(ms) > 2 and ms == list(range(ms[0], ms[-1] + 1)):
        return f"{MONTH_NAMES[ms[0] - 1]} to {MONTH_NAMES[ms[-1] - 1]}"
    return ", ".join(MONTH_NAMES[m - 1] for m in ms)


def by_month() -> list[dict]:
    """How much was shot in each month, oldest first: videos, photos and seconds of film."""
    out: dict[str, dict] = {}
    with db.session() as con:
        for r in con.execute("SELECT kind, recorded_at, duration FROM clips WHERE recorded_at IS NOT NULL"):
            d = _local_day(r["recorded_at"])
            m = out.setdefault(f"{d:%Y-%m}", {"month": f"{d:%Y-%m}", "videos": 0, "photos": 0, "seconds": 0.0})
            if r["kind"] == "video":
                m["videos"] += 1
                m["seconds"] += float(r["duration"] or 0)
            else:
                m["photos"] += 1
    return [{**m, "seconds": round(m["seconds"])} for m in sorted(out.values(), key=lambda m: m["month"])]


def map_points(months=None, cell: float = 0.01, within=None, start: str | None = None, end: str | None = None,
               shoot_id: int | None = None) -> dict:
    """Where the library was shot, for the map: one dot per small square, with how many files and how many of them
    were placed by estimate."""
    ms = read_months(months)
    clips = _all()
    pos = positions(clips, read_borrow(within))
    grid: dict[tuple[int, int], list] = {}
    placed = est = unplaced = 0
    try:
        first = date.fromisoformat(start) if start else None
        last = date.fromisoformat(end) if end else None
    except ValueError:
        raise ValueError("A day is written like 2026-11-03")
    for c in clips:
        if ms and _local_day(c["recorded_at"]).month not in ms:
            continue
        if shoot_id is not None and c.get("shoot_id") != shoot_id:
            continue
        if first or last:       # the days from `start` to `end`, both included
            if not c.get("recorded_at"):
                continue
            day = _local_day(c["recorded_at"])
            day = day.date() if hasattr(day, "date") else day
            if (first and day < first) or (last and day > last):
                continue
        p = pos.get(c["id"])
        if not p:
            unplaced += 1
            continue
        placed += 1
        est += p[2]
        g = grid.setdefault((round(p[0] / cell), round(p[1] / cell)), [0.0, 0.0, 0, 0])
        g[0] += p[0]
        g[1] += p[1]
        g[2] += 1
        g[3] += p[2]
    return {"points": [[round(g[0] / g[2], 5), round(g[1] / g[2], 5), g[2], g[3]] for g in grid.values()],
            "placed": placed, "estimated": est, "unplaced": unplaced, "within": read_borrow(within)}


def search(text: str = "", start: str | None = None, end: str | None = None, device: str | None = None,
           kind: str | None = None, limit: int = 3000, today: date | None = None, sort: str | None = None,
           around: str | None = None, box=None, months=None, place: str | None = None, within=None,
           park: str | None = None, weekdays=None, fps: float | None = None) -> dict:
    """Everything that fits a typed request and the filters. `end` is the day after the last day.
    `box` (south, west, north, east) keeps what was shot inside that area; `months` keeps those months of any year."""
    boxes, months = read_boxes(box), read_months(months)
    box = boxes[0] if boxes else None
    place = " ".join((place or "").split())[:80]
    text = (text or "").strip()
    notes: list[str] = []
    when = parse_when(text, today) if text else None
    rest = when["rest"] if when else text
    if start or end:  # the filters win over what was typed
        a, b = start or "1900-01-01", end or "2999-01-01"
        when = {"start": a, "end": b, "label": (when or {}).get("label") if when and (when["start"], when["end"]) == (a, b) else _label(a, b)}
    clips = _all()
    from . import story
    rate = story.out_fps()      # frames a second videos are made at: what can play in slow motion follows it
    cameras = sorted({c["camera"] or "Unknown camera" for c in clips})
    if _SLOW_WORDS.search(rest or ""):       # "slow motion", "60fps": video that can be slowed
        rest = _SLOW_WORDS.sub(" ", rest)
        fps = fps or 59.9
    if fps is not None and not 1 <= float(fps) <= 1000:
        raise ValueError("fps is a number of frames a second")
    words = _words(rest)
    if kind not in ("video", "photo"):
        p, v = bool(_PHOTO_WORDS & set(words)), bool(_VIDEO_WORDS & set(words))
        kind = "photo" if p and not v else "video" if v and not p else None
    cams, used = ([device], []) if device else _device_filter(words, cameras)
    words = [w for w in words if w not in used]
    while words and words[0] in _FILL:
        words.pop(0)
    while words and words[-1] in _FILL:
        words.pop()
    subject = " ".join(words)

    pool = clips
    if when:
        a, b = date.fromisoformat(when["start"]), date.fromisoformat(when["end"])
        pool = [c for c in pool if a <= _local_day(c["recorded_at"]) < b]
    if cams:
        pool = [c for c in pool if (c["camera"] or "Unknown camera") in cams]
    if sort in media.DEVICE_KINDS:  # every phone, every drone...
        pool = [c for c in pool if media.device_kind(c["camera"]) == sort]
    if kind:
        pool = [c for c in pool if c["kind"] == kind]
    if fps:     # filmed at this many frames a second or more: 59.9 and up can play in slow motion
        pool = [c for c in pool if c["kind"] == "video" and float(c.get("fps") or 0) >= float(fps) - 0.07]
        notes.append(f"Only video filmed at {round(float(fps))} frames a second or more" + (": these can play at half speed and stay smooth" if float(fps) >= 59 else ""))
    if months:
        pool = [c for c in pool if _local_day(c["recorded_at"]).month in months]
    if weekdays:    # days of the week, Monday = 0 ... Sunday = 6
        wd = {int(x) for x in (weekdays.split(",") if isinstance(weekdays, str) else weekdays)}
        if any(not 0 <= x <= 6 for x in wd):
            raise ValueError("weekdays are numbers from 0 (Monday) to 6 (Sunday)")
        pool = [c for c in pool if _local_day(c["recorded_at"]).weekday() in wd]
    if park:    # a national park or site by name, or "any" for all of them
        pool = [c for c in pool if c.get("place") and (park == "any" or c["place"] == park)]
    within = read_borrow(within)
    pos = positions(clips, within) if box else {}
    outside_box = 0
    if box:
        there = [c for c in pool if c["id"] in pos and any(_inside(pos[c["id"]][0], pos[c["id"]][1], b) for b in boxes)]
        outside_box = len(pool) - len(there)   # what matches everything else but is not inside the box
        nowhere = sum(1 for c in pool if c["id"] not in pos)
        guessed = sum(1 for c in there if pos[c["id"]][2])
        if guessed:
            notes.append(f"{guessed} of these carry no position of their own: they are placed by a drone, phone or other GPS-tagged file shot within {_span_words(within)}, or by their shoot")
        if nowhere:
            notes.append(f"{nowhere} {'file' if nowhere == 1 else 'files'} from this time and these devices {'has' if nowhere == 1 else 'have'} no position at all, so the map cannot say whether {'it belongs' if nowhere == 1 else 'they belong'} here")
        pool = there

    why: dict[int, tuple[float, str]] = {}
    unindexed = 0
    around_used = False
    if around not in (None, "", "shoot"):
        try:
            if not 1 <= float(around) <= 24 * 60:
                raise ValueError
        except ValueError:
            raise ValueError("around must be a number of minutes or shoot")
    around = around or None
    if subject and pool:
        keys = [_singular(w) for w in words if w not in _FILL and len(w) > 2]  # bridges finds bridge
        for c in pool:
            named = " ".join(str(x) for x in (c.get("shoot"), c.get("place"), Path(c["src_name"] or "").stem, c.get("user_genre") or c.get("genre")) if x).lower()
            said = " ".join(str(line.get("text", "")) for line in (c.get("speech") or {}).get("lines", [])
                            ).lower() if isinstance(c.get("speech"), dict) else ""
            if keys and all(k in named for k in keys):
                why[c["id"]] = (1.0, "Named in its shoot, place or file name")
            elif keys and all(re.search(rf"\b{re.escape(k)}", said) for k in keys):
                why[c["id"]] = (0.9, "Said in the clip")
        if vision.ready():
            seen, unindexed = _looks_like(pool, subject)
            for cid, v in seen.items():
                if cid not in why:
                    why[cid] = (round(min(0.89, 0.3 + (v - FLOOR) * 8), 3), "Looks like it")
            if unindexed:
                notes.append(f"{unindexed} items have not been looked at by content search yet, so they can only match by name")
        else:
            notes.append("Content search is off, so the subject was matched against shoot names, places, file names and spoken words only")
        matched = [c for c in pool if c["id"] in why]
        if around and matched:
            # the subject and what surrounds it: everything else shot close to a match, or in the same shoot
            if around == "shoot":
                shoots = {c["shoot_id"] for c in matched}
                near = [c for c in pool if c["id"] not in why and c["shoot_id"] in shoots]
                said = "Shot in the same shoot"
            else:
                span = float(around) * 60
                at = sorted(ingest.to_dt(c["recorded_at"]).timestamp() for c in matched)
                import bisect

                def close(c):
                    t = ingest.to_dt(c["recorded_at"]).timestamp()
                    i = bisect.bisect_left(at, t)
                    return any(abs(at[j] - t) <= span for j in (i - 1, i) if 0 <= j < len(at))
                near = [c for c in pool if c["id"] not in why and close(c)]
                said = f"Shot within {int(float(around))} minutes of a match"
            for c in near:
                why[c["id"]] = (0.0, said)
            if near:
                notes.append(f"{len(matched)} match “{subject}”; {len(near)} more were shot around them and are included, in the order they were shot")
            pool = sorted(matched + near, key=lambda c: (c["recorded_at"] or "", c["id"]))
            around_used = True
        else:
            pool = sorted(matched, key=lambda c: (-why[c["id"]][0], c["recorded_at"] or ""))

    from . import photo, story
    # More than fits on the page: what cannot go into a video anyway makes room first, so that everything that can,
    # from the whole of the time chosen, is shown. Only then is the rest thinned, evenly through time, never cut short.
    limit = max(1, limit)
    if len(pool) > limit:
        full = len(pool)
        is_raw = lambda c: c["kind"] == "photo" and Path(c.get("src_name") or c.get("path") or "").suffix.lower() in photo.RAW  # noqa: E731
        for what, test in (("RAW photos", is_raw), ("photos that are blurred or look like a better one", lambda c: c["kind"] == "photo" and not story._usable(c)),
                           ("videos that cannot be used", lambda c: c["kind"] == "video" and not story._usable(c))):
            if len(pool) <= limit:
                break
            rest = [c for c in pool if not test(c)]
            if len(rest) < len(pool):
                notes.append(f"{len(pool) - len(rest)} {what} are not shown, to make room for everything else from the time chosen")
                pool = rest
        if len(pool) > limit:
            n = len(pool)
            pool = [pool[int(k * n / limit)] for k in range(limit)]
            notes.append(f"{n - limit} more are not shown: {limit} fit on the page, spread evenly over the whole time chosen. Narrow the time, or pick a camera, to see them all")
        left_out = full - len(pool)
    else:
        left_out = 0
    sorts = story.shot_types(pool)
    items = [{"id": c["id"], "kind": c["kind"], "shoot_id": c["shoot_id"], "shoot": c.get("shoot"), "name": c["src_name"],
              "camera": c["camera"] or "Unknown camera", "device": (lambda k: "camera" if k == "unknown" else k)(media.device_kind(c["camera"])),
              "at": c["recorded_at"], "day": _local_day(c["recorded_at"]).isoformat(),
              "duration": c["duration"], "score": c["score"], "final": c.get("user_verdict") or c.get("verdict"),
              "moment": round(max(0.0, float(c["best_end"]) - float(c.get("best_start") or 0)), 1) if c["kind"] == "video" and c.get("best_end") else None,
              "best": [round(float(c.get("best_start") or 0), 1), round(float(c["best_end"]), 1)] if c["kind"] == "video" and c.get("best_end") else None,
              "thumb": bool(c.get("thumb")), "place": c.get("place"), "usable": story._usable(c),
              "placed": "estimate" if pos.get(c["id"], (0, 0, False))[2] else None,
              "shape": story.orient(c) if c["kind"] == "video" else None,
              "fps": round(float(c["fps"]), 2) if c["kind"] == "video" and c.get("fps") else None, "slow": story.can_slow(c, rate),
              "drone_moves": (c.get("metrics") or {}).get("drone_moves") if isinstance(c.get("metrics"), dict) else None,
              "type": sorts.get(c["id"], {}).get("type"), "moving": sorts.get(c["id"], {}).get("moving"),
              "why": why.get(c["id"], (None, None))[1]} for c in pool]
    # Pictures that look alike share a number: the same subject against the same background, taken one after another.
    # Each is set against the few taken just before it, so a long list stays quick.
    from . import analyze
    head = {c["id"]: c["id"] for c in pool}

    def top(i: int) -> int:
        while head[i] != i:
            head[i] = head[head[i]]
            i = head[i]
        return i
    shot = sorted(pool, key=lambda c: (c.get("recorded_at") or "", c["id"]))
    for n, c in enumerate(shot):
        for other in (c.get("similar_to"), c.get("set_id")):
            if other in head:
                head[max(top(c["id"]), top(other))] = min(top(c["id"]), top(other))
        for b in shot[max(0, n - 12):n]:
            if c.get("dhash") and b.get("dhash") and c["kind"] == b["kind"] and analyze.hamming(c["dhash"], b["dhash"]) <= 10:
                head[max(top(c["id"]), top(b["id"]))] = min(top(c["id"]), top(b["id"]))
    sizes = Counter(top(c["id"]) for c in pool)
    from . import sorting
    sets: dict[int, list[dict]] = {}
    for c in pool:
        if sizes[top(c["id"])] > 1:
            sets.setdefault(top(c["id"]), []).append(c)
    shown = {sorting.set_pick(g)["id"] for g in sets.values()}       # the one of each set to show: from its middle, well composed
    for it in items:
        it["alike"] = top(it["id"]) if sizes[top(it["id"])] > 1 else None
        it["alike_pick"] = it["id"] in shown
    by_cam = Counter(i["camera"] for i in items)
    return {"when": when and {k: when[k] for k in ("start", "end", "label")}, "subject": subject or None, "kind": kind,
            "around": bool(around_used), "box": list(box) if box else None, "boxes": [list(b) for b in boxes], "outside_box": outside_box, "within": within, "months": months,
            "devices": cams, "total": len(items), "videos": sum(1 for i in items if i["kind"] == "video"),
            "photos": sum(1 for i in items if i["kind"] == "photo"), "usable": sum(1 for i in items if i["usable"]),
            "shoots": len({i["shoot_id"] for i in items}), "by_device": dict(by_cam.most_common()),
            "items": items, "left_out": left_out, "notes": notes, "content_search": vision.ready(), "unindexed": unindexed,
            "shot_types": story.SHOT_TYPES, "shot_motion": story.SHOT_MOTION,
            "title": " · ".join(x for x in ((place or "Chosen area") if box else None, (when or {}).get("label"),
                                            _months_label(months) if months else None, subject.capitalize() if subject else None,
                                            cams[0] if len(cams) == 1 else None) if x) or "Selection"}


def _label(a: str, b: str) -> str:
    x, y = date.fromisoformat(a), date.fromisoformat(b) - timedelta(days=1)
    if (x.day, y) == (1, _month(x.year, x.month)[1] - timedelta(days=1)):
        return f"{x:%B %Y}"
    if (x.month, x.day, y.month, y.day, x.year) == (1, 1, 12, 31, y.year):
        return str(x.year)
    return f"{x:%b} {x.day}, {x.year}" if x == y else f"{x:%b} {x.day}, {x.year} to {y:%b} {y.day}, {y.year}"


def index(progress=lambda *a: None) -> dict:
    """Let content search look at every clip and photo it has not seen yet (one small picture each)."""
    if not vision.ready():
        raise RuntimeError("Content search is not turned on yet")
    with db.session() as con:
        todo = db.rows(con.execute("SELECT id, kind, path, thumb FROM clips WHERE thumb IS NOT NULL "
                                   "AND id NOT IN (SELECT clip_id FROM embeds) ORDER BY id"))
    done = 0
    for i in range(0, len(todo), 16):
        progress(i, len(todo), f"Looking at {i + 1} to {min(i + 16, len(todo))} of {len(todo)}")
        done += len(vision.embeddings(todo[i:i + 16]))
    progress(len(todo), len(todo), f"Looked at {done} items")
    return {"indexed": done, "skipped": len(todo) - done}
