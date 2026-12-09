"""Recommended videos: the trips and chapters in the library, found from when and where the footage was shot, each
with a song suggested for its time, ready to be laid out for the editor.

A trip is a run of days with footage, broken where no footage was shot for more than a day. A long trip is split
into chapters where it moves on to a new place (the middle of a day's footage more than CHAPTER_KM from where the
chapter has been) or after MAX_DAYS days. A chapter with too little film to make a video of is left out.
Everything is worked out on this computer; positions are named from the place files that ship with the app."""
from __future__ import annotations

import math
from datetime import date, timedelta

from . import db, find, ingest, media, story

CHAPTER_KM = 60.0       # a day's footage this far from where the chapter has been: a new chapter
MAX_DAYS = 5            # a chapter runs this many days at most
MIN_VIDEOS = 3          # a chapter needs this many usable video clips to be a video (or two, with photos making it 8 files)


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    r = math.pi / 180
    x = (b[1] - a[1]) * r * math.cos((a[0] + b[0]) / 2 * r)
    y = (b[0] - a[0]) * r
    return math.hypot(x, y) * 6371


def _mid(pts: list[tuple[float, float]]) -> tuple[float, float] | None:
    if not pts:
        return None
    la = sorted(p[0] for p in pts)
    lo = sorted(p[1] for p in pts)
    return la[len(la) // 2], lo[len(lo) // 2]


def _place(pt: tuple[float, float] | None, clips: list[dict]) -> str:
    held = [str(c["place"]).split(",")[0].strip() for c in clips if c.get("place")]
    if held:
        return max(set(held), key=held.count)
    if pt:
        try:
            from . import places
            hit = places.nearest(*pt)
            if hit:
                return hit["name"]
        except Exception:  # noqa: BLE001 - a name is an extra
            pass
    shoots = [c["shoot"] for c in clips if c.get("shoot")]
    return max(set(shoots), key=shoots.count) if shoots else ""


def _when(a: date, b: date) -> str:
    say = lambda d: f"{d:%b} {d.day}, {d.year}"  # noqa: E731
    if a == b:
        return say(a)
    if (a.year, a.month) == (b.year, b.month):
        return f"{a:%b} {a.day} – {b.day}, {a.year}"
    return f"{a:%b} {a.day} – {say(b)}" if a.year == b.year else f"{say(a)} – {say(b)}"


def chapters() -> list[dict]:
    """The trips and chapters in the library, newest first."""
    clips = [c for c in find._all() if c.get("recorded_at") and story._usable(c)]
    if not clips:
        return []
    pos = find.positions(clips)
    days: dict[date, list[dict]] = {}
    for c in clips:
        days.setdefault(ingest.to_dt(c["recorded_at"]).astimezone().date(), []).append(c)
    runs: list[list[date]] = []
    for d in sorted(days):
        if runs and (d - runs[-1][-1]).days <= 2:      # a day with no footage in between still holds a trip together
            runs[-1].append(d)
        else:
            runs.append([d])
    out = []
    for run in runs:
        chap: list[date] = []
        here: tuple[float, float] | None = None
        for d in run:
            mid = _mid([pos[c["id"]][:2] for c in days[d] if c["id"] in pos])
            moved = here is not None and mid is not None and _km(here, mid) > CHAPTER_KM
            if chap and (moved or (d - chap[0]).days >= MAX_DAYS):
                out.append(chap)
                chap, here = [], None
            chap.append(d)
            if mid is not None:
                here = mid if here is None else here
        if chap:
            out.append(chap)
    made = _made()
    res = []
    for chap in out:
        cs = [c for d in chap for c in days[d]]
        vids = [c for c in cs if c["kind"] == "video"]
        if len(vids) < MIN_VIDEOS and not (len(vids) >= 2 and len(cs) >= 8):
            continue
        a, b = chap[0], chap[-1]
        pt = _mid([pos[c["id"]][:2] for c in cs if c["id"] in pos])
        place = _place(pt, cs)
        good = [c for c in vids if story._final(c) != "reject"]
        cover = max(good or vids, key=lambda c: c.get("score") or 0)
        key = f"{a.isoformat()}_{b.isoformat()}"
        secs = sum(float(c.get("duration") or 0) for c in vids)
        res.append({
            "key": key, "since": a.isoformat(), "until": b.isoformat(), "days": (b - a).days + 1,
            "title": " · ".join(x for x in (place, _when(a, b)) if x), "place": place, "when": _when(a, b),
            "videos": len(vids), "photos": len(cs) - len(vids), "seconds": round(secs),
            "drone": sum(1 for c in vids if media.device_kind(c.get("camera")) == "drone"),
            "keepers": sum(1 for c in vids if story._final(c) == "keep"),
            "cover": cover["id"], "lat": pt[0] if pt else None, "lon": pt[1] if pt else None,
            "length": _length(len(good or vids), secs),
            "t": (ingest.to_dt(min(c["recorded_at"] for c in cs)).timestamp(), ingest.to_dt(max(c["recorded_at"] for c in cs)).timestamp()),
            "made": made.get(key, []),
        })
    res.sort(key=lambda r: r["since"], reverse=True)
    _songs(res)
    for r in res:
        r.pop("t", None)
    return res


def _length(n: int, secs: float) -> int:
    """How long the video for a chapter should be: about three seconds a good clip, a minute to four."""
    return int(max(60, min(240, n * 3, secs * 0.5)))


def _songs(res: list[dict]) -> None:
    """A song for each chapter: one you added to a playlist around the time it was shot, when there is one in the
    music library; else one long enough that the other recommendations and your videos have used least."""
    taken: set[int] = set()
    for r in sorted(res, key=lambda r: r["since"]):
        try:
            t = story.pick_track(r["length"], when=r["t"], avoid=taken)
        except Exception:  # noqa: BLE001 - no music library yet
            t = None
        alts = []
        if t:
            taken.add(t["id"])
            why = (f"you added it to “{t['playlist']['name']}” around then" if t.get("playlist")
                   else "long enough for this video, and used least lately")
            r["song"] = {"id": t["id"], "title": t["title"], "bpm": round(float(t.get("bpm") or 0)), "duration": round(float(t.get("duration") or 0)), "why": why}
            for _ in range(2):
                try:
                    x = story.pick_track(r["length"], avoid=taken | {t["id"], *[a["id"] for a in alts]}, tempo=float(t.get("bpm") or 100))
                except Exception:  # noqa: BLE001
                    x = None
                if x and x["id"] != t["id"] and all(a["id"] != x["id"] for a in alts):
                    alts.append({"id": x["id"], "title": x["title"], "bpm": round(float(x.get("bpm") or 0))})
        else:
            r["song"] = None
        r["alts"] = alts


def _made() -> dict[str, list[dict]]:
    """The videos already laid out from a recommendation, by its key: id, title, and whether rendered."""
    out: dict[str, list[dict]] = {}
    with db.session() as con:
        for s in db.rows(con.execute("SELECT id, title, path, plan FROM stories ORDER BY id")):
            k = (s["plan"] or {}).get("recommended")
            if k:
                out.setdefault(k, []).append({"id": s["id"], "title": s["title"], "rendered": bool(s["path"])})
    return out
