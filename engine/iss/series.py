"""RAW + JPEG pairs, and interval shoots.

A camera set to RAW + JPEG writes two files for every press: DSC01234.ARW and DSC01234.JPG, side by side. They are one
photo, so here they are twins: an edit, a Keep or a Reject on one is made on the other too, and moving one to the To
delete folder moves both.

An interval shoot (a timelapse, or a camera left firing on a timer) is a long run of frames from one camera at a
steady beat. Each is found here, its duds are marked (blurred, black, badly exposed, rejected, or far weaker than the
frames around it) and the best frames are picked, spread across the run, so a whole series can be culled at once.
"""
from __future__ import annotations

import os
from pathlib import Path
from statistics import median

from . import db, ingest, media

RAW = {".arw", ".dng", ".cr2", ".cr3", ".nef", ".raf", ".rw2", ".orf", ".srw", ".pef"}
JPEG = {".jpg", ".jpeg", ".heic", ".heif", ".hif"}
MIN_FRAMES = 8          # fewer frames than this is a burst, not an interval shoot
MIN_GAP, MAX_GAP = 0.5, 120.0   # seconds between frames: faster is a burst, slower is just shooting
TOLERANCE = 0.25        # a frame stays in the run while its gap is within a quarter of the run's beat...
MIN_SLACK = 1.1         # ...or this many seconds (photo times are often whole seconds)
DUD_DROP = 22           # this many points below the frames around it is a dud
PICKS_PER = 12          # one pick per this many good frames, at least one and at most PICKS_MAX
PICKS_MAX = 8


def fmt(path: str | None) -> str:
    ext = Path(path or "").suffix.lower()
    return "raw" if ext in RAW else "jpeg" if ext in JPEG else "other"


def _key(path: str | None) -> tuple[str, str] | None:
    if not path:
        return None
    p = Path(path)
    return os.path.normcase(str(p.parent)), p.stem.lower()


def twins(rows: list[dict]) -> dict[int, int]:
    """Each photo's twin (the RAW for a JPEG, the JPEG for a RAW): same folder, same name, one of each."""
    by: dict[tuple[str, str], list[dict]] = {}
    for r in rows:
        k = _key(r.get("path"))
        if k and fmt(r.get("path")) in ("raw", "jpeg"):
            by.setdefault(k, []).append(r)
    out: dict[int, int] = {}
    for group in by.values():
        raws = [r for r in group if fmt(r["path"]) == "raw"]
        jpgs = [r for r in group if fmt(r["path"]) == "jpeg"]
        if len(raws) == 1 and len(jpgs) == 1:
            out[raws[0]["id"]], out[jpgs[0]["id"]] = jpgs[0]["id"], raws[0]["id"]
    return out


def twin_of(clip_id: int) -> int | None:
    """The other file of a RAW + JPEG pair, or None."""
    with db.session() as con:
        c = db.row(con.execute("SELECT id, path, shoot_id FROM clips WHERE id=? AND kind='photo'", (clip_id,)).fetchone())
        if not c or fmt(c["path"]) not in ("raw", "jpeg"):
            return None
        near = db.rows(con.execute("SELECT id, path FROM clips WHERE kind='photo' AND shoot_id IS ? AND id<>?",
                                   (c["shoot_id"], clip_id)))
    return twins([c] + near).get(clip_id)


def with_twins(ids: list[int]) -> list[int]:
    """The ids given and their twins, each once, in order. One read of the shoots they belong to, however many."""
    ids = [int(i) for i in ids]
    if not ids:
        return []
    with db.session() as con:
        shoots = set()
        for k in range(0, len(ids), 500):
            part = ids[k:k + 500]
            shoots |= {r[0] for r in con.execute(f"SELECT DISTINCT shoot_id FROM clips WHERE kind='photo' "
                                                 f"AND id IN ({','.join('?' * len(part))})", part)}
        rows = []
        for sid in shoots:
            rows += db.rows(con.execute("SELECT id, path FROM clips WHERE kind='photo' AND shoot_id IS ?", (sid,)))
    pair = twins(rows)
    out, seen = [], set()
    for i in ids:
        for x in (i, pair.get(i)):
            if x is not None and x not in seen:
                seen.add(x)
                out.append(x)
    return out


# ---------------------------------------------------------------- interval shoots

FIELDS = ("id, shoot_id, src_name, path, camera, recorded_at, score, verdict, user_verdict, reasons, metrics, thumb, "
          "similar_to, exported, edit, trashed_at, status")


def _t(c: dict) -> float:
    return ingest.to_dt(c["recorded_at"]).timestamp()


def _runs(frames: list[dict]) -> list[list[dict]]:
    """Runs of frames at a steady beat."""
    runs, cur = [], [frames[0]] if frames else []
    for prev, c in zip(frames, frames[1:]):
        gap = c["_t"] - prev["_t"]
        if len(cur) == 1:
            ok = MIN_GAP <= gap <= MAX_GAP
        else:
            beat = median(b["_t"] - a["_t"] for a, b in zip(cur, cur[1:]))
            # a frame or two missing (deleted, or moved to the To delete folder) leaves a gap of two or three beats
            ok = gap >= MIN_GAP and any(abs(gap - k * beat) <= max(MIN_SLACK, TOLERANCE * beat) for k in (1, 2, 3))
        if ok:
            cur.append(c)
        else:
            runs.append(cur)
            cur = [c]   # the frame that broke the run may start the next one
    if cur:
        runs.append(cur)
    return [r for r in runs if len(r) >= MIN_FRAMES]


def _dud(c: dict, around: float) -> str | None:
    m = c.get("metrics") or {}
    if c.get("user_verdict") == "reject":
        return "You rejected it"
    if c.get("user_verdict") == "keep":
        return None
    if m.get("blocked"):
        return "Almost entirely black"
    if m.get("damaged"):
        return "Damaged file"
    if (m.get("focus") or 100) < 35:
        return "Soft or missed focus"
    if (c.get("score") or 0) < around - DUD_DROP:
        return "Much weaker than the frames around it"
    if c.get("verdict") == "reject" and not c.get("similar_to"):
        return (c.get("reasons") or ["Judged too weak to keep"])[0]
    return None


def find_series(shoot_id: int | None = None) -> list[dict]:
    """Every interval shoot: its frames (one per RAW + JPEG pair), the duds, and the best frames spread across it."""
    w, a = ("AND shoot_id=?", (shoot_id,)) if shoot_id else ("", ())
    with db.session() as con:
        rows = db.rows(con.execute(f"SELECT {FIELDS} FROM clips WHERE kind='photo' AND status='analyzed' "
                                   f"AND recorded_at IS NOT NULL {w} ORDER BY recorded_at, id", a))
    pair = twins(rows)
    by_id = {r["id"]: r for r in rows}
    frames: dict[str, list[dict]] = {}
    for r in rows:
        if r["trashed_at"]:
            continue
        t = pair.get(r["id"])
        if t is not None and fmt(r["path"]) == "raw" and not by_id[t]["trashed_at"]:
            continue   # the pair is shown once, by its JPEG (the file that was scored on what the camera made of it)
        r["_t"] = _t(r)
        frames.setdefault(r["camera"] or "Unknown camera", []).append(r)
    out = []
    for cam, fs in frames.items():
        fs.sort(key=lambda r: (r["_t"], r["id"]))
        for run in _runs(fs):
            out.append(_describe(cam, run, pair, by_id))
    out.sort(key=lambda s: s["start"])
    return out


def _describe(cam: str, run: list[dict], pair: dict[int, int], by_id: dict[int, dict]) -> dict:
    gaps = [b["_t"] - a["_t"] for a, b in zip(run, run[1:])]
    scores = [r["score"] or 0 for r in run]
    frames = []
    for i, r in enumerate(run):
        near = scores[max(0, i - 4):i] + scores[i + 1:i + 5]
        r_dud = _dud(r, median(near) if near else (r["score"] or 0))
        tw = pair.get(r["id"])
        frames.append({"id": r["id"], "twin": tw, "format": "pair" if tw else fmt(r["path"]), "name": r["src_name"],
                       "twin_name": by_id[tw]["src_name"] if tw else None, "at": r["recorded_at"], "score": r["score"],
                       "dud": r_dud, "best": False, "kept": r["user_verdict"] == "keep", "thumb": bool(r["thumb"]),
                       "exported": bool(r["exported"]) or bool(tw and by_id[tw]["exported"])})
    good = [f for f in frames if not f["dud"]]
    k = max(1, min(PICKS_MAX, round(len(good) / PICKS_PER))) if good else 0
    for j in range(k):   # the best frame of each stretch, so the picks show the whole run
        part = good[j * len(good) // k:(j + 1) * len(good) // k]
        if part:
            max(part, key=lambda f: (f["kept"], f["score"] or 0))["best"] = True
    beat = median(gaps)
    return {"id": run[0]["id"], "camera": cam, "device": media.device_kind(cam), "shoot_id": run[0]["shoot_id"],
            "start": run[0]["recorded_at"], "end": run[-1]["recorded_at"], "seconds": round(run[-1]["_t"] - run[0]["_t"], 1),
            "beat": round(beat, 2), "count": len(frames), "files": len(frames) + sum(1 for f in frames if f["twin"]),
            "pairs": sum(1 for f in frames if f["twin"]), "raw": sum(1 for f in frames if f["format"] == "raw"),
            "jpeg": sum(1 for f in frames if f["format"] == "jpeg"),
            "duds": [f["id"] for f in frames if f["dud"]], "best": [f["id"] for f in frames if f["best"]], "frames": frames}


def dud_ids(shoot_id: int | None = None) -> set[int]:
    """Every dud of every interval shoot, with its twin: what Clean up may move for the interval screen."""
    out: set[int] = set()
    for s in find_series(shoot_id):
        for f in s["frames"]:
            if f["dud"]:
                out.add(f["id"])
                if f["twin"]:
                    out.add(f["twin"])
    return out
