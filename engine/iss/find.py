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


def search(text: str = "", start: str | None = None, end: str | None = None, device: str | None = None,
           kind: str | None = None, limit: int = 1500, today: date | None = None, sort: str | None = None,
           around: str | None = None) -> dict:
    """Everything that fits a typed request and the filters. `end` is the day after the last day."""
    text = (text or "").strip()
    notes: list[str] = []
    when = parse_when(text, today) if text else None
    rest = when["rest"] if when else text
    if start or end:  # the filters win over what was typed
        a, b = start or "1900-01-01", end or "2999-01-01"
        when = {"start": a, "end": b, "label": (when or {}).get("label") if when and (when["start"], when["end"]) == (a, b) else _label(a, b)}
    clips = _all()
    cameras = sorted({c["camera"] or "Unknown camera" for c in clips})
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

    from . import story
    items = [{"id": c["id"], "kind": c["kind"], "shoot_id": c["shoot_id"], "shoot": c.get("shoot"), "name": c["src_name"],
              "camera": c["camera"] or "Unknown camera", "at": c["recorded_at"], "day": _local_day(c["recorded_at"]).isoformat(),
              "duration": c["duration"], "score": c["score"], "final": c.get("user_verdict") or c.get("verdict"),
              "thumb": bool(c.get("thumb")), "place": c.get("place"), "usable": story._usable(c),
              "why": why.get(c["id"], (None, None))[1]} for c in pool]
    by_cam = Counter(i["camera"] for i in items)
    return {"when": when and {k: when[k] for k in ("start", "end", "label")}, "subject": subject or None, "kind": kind,
            "around": bool(around_used),
            "devices": cams, "total": len(items), "videos": sum(1 for i in items if i["kind"] == "video"),
            "photos": sum(1 for i in items if i["kind"] == "photo"), "usable": sum(1 for i in items if i["usable"]),
            "shoots": len({i["shoot_id"] for i in items}), "by_device": dict(by_cam.most_common()),
            "items": items[:max(1, limit)], "notes": notes, "content_search": vision.ready(), "unindexed": unindexed,
            "title": " · ".join(x for x in ((when or {}).get("label"), subject.capitalize() if subject else None,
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
