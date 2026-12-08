"""Which national park (or other National Park Service site) a photo or clip was taken in.

Boundaries ship with the app (data/parks.json.gz, built by tools/build_parks.py from the
National Park Service's public-domain boundary data), so this works offline.

A file is placed from its own GPS when it has some. A camera without GPS (an A7C not paired
with a phone, say) borrows the position of the nearest GPS-tagged file from the same shoot
(drone footage, a phone photo) taken within an hour, and says so.
"""
from __future__ import annotations

import functools
import gzip
import json
from pathlib import Path

import numpy as np

from . import db, ingest

DATA = Path(__file__).with_name("data") / "parks.json.gz"
BORROW_MINUTES = 60
KIND_NAMES = {"park": "National park", "monument": "National monument", "preserve": "National preserve",
              "seashore": "National seashore", "lakeshore": "National lakeshore",
              "recreation area": "National recreation area", "reserve": "National reserve"}


@functools.lru_cache(maxsize=1)
def _units() -> list[dict]:
    with gzip.open(DATA, "rt", encoding="utf-8") as f:
        data = json.load(f)
    k = data["scale"]
    out = []
    for u in data["units"]:
        out.append({"name": u["name"], "kind": u["kind"], "state": u["state"], "code": u["code"],
                    "bbox": np.array(u["bbox"], np.float64) / k,
                    "rings": [np.array(r, np.float64) / k for r in u["rings"]]})
    return out


def _inside(x: float, y: float, rings: list[np.ndarray]) -> bool:
    """Even-odd rule over every ring, so holes in a park are outside it."""
    hit = False
    for r in rings:
        x1, y1 = r[:-1, 0], r[:-1, 1]
        x2, y2 = r[1:, 0], r[1:, 1]
        crosses = (y1 > y) != (y2 > y)
        with np.errstate(divide="ignore", invalid="ignore"):
            xs = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
        hit ^= bool(np.count_nonzero(crosses & (x < xs)) % 2)
    return hit


def find(lat: float | None, lon: float | None) -> dict | None:
    """The park or site at a position, or None. A national park wins over an overlapping site."""
    if lat is None or lon is None:
        return None
    found = [u for u in _units()
             if u["bbox"][0] <= lon <= u["bbox"][2] and u["bbox"][1] <= lat <= u["bbox"][3] and _inside(lon, lat, u["rings"])]
    if not found:
        return None
    u = min(found, key=lambda u: (u["kind"] != "park", u["name"]))
    return {"name": u["name"], "kind": u["kind"], "state": u["state"]}


def names() -> list[dict]:
    return [{"name": u["name"], "kind": u["kind"], "state": u["state"]} for u in _units()]


def locate_shoot(shoot_id: int) -> int:
    """Set place / place_kind / place_from on every file in a shoot. Returns how many are in a park or site."""
    with db.session() as con:
        cs = db.rows(con.execute("SELECT id, src_name, lat, lon, recorded_at FROM clips WHERE shoot_id=?", (shoot_id,)))
    fixed = [c for c in cs if c["lat"] is not None and c["lon"] is not None]
    when = {c["id"]: ingest.to_dt(c["recorded_at"]) for c in cs}
    updates, placed = [], 0
    for c in cs:
        src, how = c, "gps"
        if c["lat"] is None or c["lon"] is None:
            near = min(fixed, key=lambda f: abs((when[f["id"]] - when[c["id"]]).total_seconds()), default=None)
            if near is None or abs((when[near["id"]] - when[c["id"]]).total_seconds()) > BORROW_MINUTES * 60:
                updates.append((None, None, None, c["id"]))
                continue
            src, how = near, f"near:{near['src_name']}"
        p = find(src["lat"], src["lon"])
        if p:
            placed += 1
        updates.append((p["name"] if p else None, p["kind"] if p else None, how if p else None, c["id"]))
    with db.session() as con:
        con.executemany("UPDATE clips SET place=?, place_kind=?, place_from=? WHERE id=?", updates)
    return placed


def locate_all(within: int | None = None, progress=lambda *a: None) -> dict:
    """Say for every file in the library, videos and photos alike, which national park or site it was shot in.

    A file with its own GPS is placed by it. One without takes the position the map gives it: that of the
    GPS-tagged file shot closest in time, when that is within `within` minutes (the same choice as on the map).
    Only the catalog is written; no file is touched."""
    from . import find
    within = find.read_borrow(within)
    clips = find._all()
    pos = find.positions(clips, within)
    updates, placed, guessed = [], 0, 0
    for i, c in enumerate(clips):
        if i % 500 == 0:
            progress(i, len(clips), "Looking up national parks")
        at = pos.get(c["id"])
        p = find_park(at[0], at[1]) if at else None
        if p:
            placed += 1
            guessed += bool(at[2])
        updates.append((p["name"] if p else None, p["kind"] if p else None, ("near" if at[2] else "gps") if p else None, c["id"]))
    with db.session() as con:
        con.executemany("UPDATE clips SET place=?, place_kind=?, place_from=? WHERE id=?", updates)
    progress(len(clips), len(clips), f"{placed} files are in a national park or site")
    return {"files": len(clips), "in_parks": placed, "by_a_nearby_file": guessed, "parks": len(tally()), "within": within}


def tally() -> list[dict]:
    """The parks and sites your library was shot in, with how much there is from each."""
    with db.session() as con:
        rows = db.rows(con.execute(
            "SELECT place AS name, place_kind AS kind, SUM(kind='video') AS videos, SUM(kind='photo') AS photos, "
            "MIN(recorded_at) AS first, MAX(recorded_at) AS last, SUM(place_from<>'gps') AS estimated "
            "FROM clips WHERE place IS NOT NULL GROUP BY place, place_kind ORDER BY COUNT(*) DESC"))
    return [{**r, "kind_name": KIND_NAMES.get(r["kind"], "Site")} for r in rows]


find_park = find


# ---------------------------------------------------------------- the nearest town, for a place with no park

TOWNS = Path(__file__).with_name("data") / "towns.json.gz"
TOWN_KM = 40.0      # farther than this from any town, a place has no name


@functools.lru_cache(maxsize=1)
def _towns() -> tuple[np.ndarray, list[str], list[str]]:
    """Towns of more than 15,000 people (GeoNames, CC BY 4.0), shipped with the app so nothing is looked up online."""
    with gzip.open(TOWNS, "rt", encoding="utf-8") as f:
        data = json.load(f)
    rows = data["towns"]
    at = np.array([[r[2], r[3]] for r in rows], np.float64) / data["scale"]
    return at, [r[0] for r in rows], [r[1] for r in rows]


def nearest(lat: float | None, lon: float | None, within_km: float = TOWN_KM) -> dict | None:
    """A name for a position: the park or site it is in, else the nearest town within `within_km`. Worked out on
    this computer from files that ship with the app; the position is sent nowhere."""
    if lat is None or lon is None:
        return None
    park = find(lat, lon)
    if park:
        return {**park, "km": 0.0}
    try:
        at, names, countries = _towns()
    except OSError:
        return None
    dy = np.radians(at[:, 0] - lat)
    dx = np.radians(at[:, 1] - lon)
    dx = (dx + np.pi) % (2 * np.pi) - np.pi
    km = 6371.0 * np.hypot(dx * np.cos(np.radians((at[:, 0] + lat) / 2)), dy)
    i = int(np.argmin(km))
    if km[i] > within_km:
        return None
    return {"name": names[i], "kind": "town", "state": countries[i], "km": round(float(km[i]), 1)}
