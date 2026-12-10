"""Sorting photos: genre, how pleasing each one looks, and the best pick of each set of similar shots.

Genre and the looks score use the optional local image model (content search, CLIP ViT-B/32):
  * genre: the photo is compared with a few written descriptions of each genre;
  * looks: LAION's aesthetic predictor v1, a linear layer on the same image model, trained on
    people's ratings of how much they like a picture (MIT licence, weights in data/aesthetic_vit_b32.npy).
Without the model, drone photos are still sorted as aerial and sets fall back to bursts
(near-identical frames seconds apart) picked on sharpness and light alone.

Nothing here moves or renames a file. Picks and verdicts are suggestions you can override.
"""
from __future__ import annotations

import functools
from pathlib import Path

import numpy as np

from . import analyze, compose, db, ingest, media, places, vision

GENRES = {
    "landscape": ["a landscape photograph", "a scenic photo of mountains and a valley", "a photo of a lake surrounded by mountains",
                  "a photo of a desert canyon", "a photo of a forest and a river", "a photo of a rocky coastline and the sea",
                  "a sunset over a wide landscape", "a photo of a waterfall"],
    "portrait": ["a portrait photograph of a person", "a close-up portrait of a person's face", "a headshot of a man",
                 "a headshot of a woman", "a posed portrait of a person looking at the camera",
                 "a photo of a couple posing together", "a group photo of friends smiling at the camera",
                 "a full-length photo of a person posing outdoors"],
    "street": ["street photography", "a candid photo of people walking on a city street", "a photo of pedestrians in a city",
               "a photo of a busy market street", "a photo of people on a subway train"],
    "wildlife": ["a wildlife photograph of a wild animal", "a photo of a bird", "a photo of a deer or elk",
                 "a photo of a bear", "a photo of a fox", "a photo of a bird in flight"],
    "architecture": ["an architecture photograph of a building", "a photo of a cathedral facade", "a photo of a bridge",
                     "a photo of a modern skyscraper", "a photo of a building interior"],
    "aerial": ["an aerial photograph taken from a drone", "a top-down drone photo of the ground", "an aerial view from above"],
    "night sky": ["a night sky photograph with stars", "the milky way over a landscape", "an astrophotography photo",
                  "a photo of the aurora borealis", "star trails in the night sky"],
    "macro": ["a macro photograph", "an extreme close-up of an insect", "a macro photo of a spider",
              "an extreme close-up of water droplets"],
    "floral": ["a photo of flowers", "a close-up photo of a flower", "a field of wildflowers", "a bouquet of flowers",
               "a photo of blossoms on a tree", "a flower garden in bloom"],
    "still life": ["a still life photograph of objects on a table", "a product photo of an object", "a still life of fruit in a bowl",
                   "a flat lay photo of objects from above", "a photo of a cup of coffee on a table", "a photo of a vintage camera on a desk"],
    "food": ["a photo of food", "a plated dish in a restaurant", "a photo of a dessert", "a photo of breakfast on a table"],
}
# People in the picture, whatever its genre: a street scene, a friend in front of a view, a portrait.
PEOPLE = (["a photo of a person", "a photo of a group of people", "a photo of a man", "a photo of a woman", "a photo of a child",
           "a photo of friends together", "a person standing in a landscape", "a photo of a crowd of people"],
          ["a photo with no people in it", "an empty landscape with nobody in it", "a photo of an animal", "a photo of a building",
           "a photo of an object", "a photo of scenery", "a photo of food"])
HAS_PEOPLE = 0.65       # people() at or above this: shown under "With people"
MOSTLY_PEOPLE = 0.9     # and above this the picture is about the person, so it is a portrait unless it is a street scene
# How much there is to look at: a clear, unusual subject against a snapshot of nothing in particular.
INTEREST = (["a striking photo with a clear, interesting subject", "a dramatic, eye-catching photograph",
             "an award-winning photograph", "a photo of a rare, unusual moment"],
            ["a dull snapshot of nothing in particular", "a boring, ordinary photo", "a cluttered photo with no clear subject",
             "an accidental photo"])
VERSION = 4             # raise when sorting learns something new, so the photos already sorted are sorted again once
GENRE_NAMES = {"landscape": "Landscape", "portrait": "Portraits", "street": "Street", "wildlife": "Wildlife",
               "architecture": "Architecture", "aerial": "Aerial", "night sky": "Night sky", "macro": "Macro", "floral": "Floral", "still life": "Still life",
               "food": "Food", "other": "Other"}
MIN_CONFIDENCE = 0.25  # below this the photo goes to "other" rather than a guess
AESTHETIC = Path(__file__).with_name("data") / "aesthetic_vit_b32.npy"
AES_LOW, AES_HIGH = 3.0, 7.0  # the predictor's 1-10 scale mapped onto 0-100
SAME_SCENE = 0.90             # image-model similarity for "the same shot, recomposed" (same camera, minutes apart)
SAME_SCENE_GAP_S = 600
BURST_BITS, BURST_GAP_S = 6, 20


def _drone(c: dict) -> bool:
    return media.is_drone(c.get("camera"))


def _genre_vectors() -> dict[str, np.ndarray]:
    out = {}
    for g, prompts in GENRES.items():
        v = np.mean([vision.embed_text(p) for p in prompts], axis=0)
        out[g] = v / np.linalg.norm(v)
    return out


GROUND_AERIAL_PENALTY = 3.0  # a view from a high lookout is a landscape when it wasn't taken from a drone


def classify(vec: np.ndarray, drone: bool = False) -> tuple[str, float, dict[str, float]]:
    """(genre, confidence 0-1, all probabilities) for one image vector."""
    gv = _genre_vectors()
    names = list(gv)
    logits = 100 * np.array([float(vec @ gv[g]) for g in names])
    if not drone:
        logits[names.index("aerial")] -= GROUND_AERIAL_PENALTY
    p = np.exp(logits - logits.max())
    p /= p.sum()
    probs = {g: round(float(x), 3) for g, x in zip(names, p)}
    best = names[int(p.argmax())]
    conf = float(p.max())
    return (best if conf >= MIN_CONFIDENCE else "other"), conf, probs


def people(vec: np.ndarray) -> float:
    """How sure the image model is that there are people in the picture, 0-1."""
    d = max(float(vec @ vision.embed_text(p)) for p in PEOPLE[0]) - max(float(vec @ vision.embed_text(p)) for p in PEOPLE[1])
    return round(float(1 / (1 + np.exp(-150 * d))), 3)


def interest(vec: np.ndarray) -> float:
    """How interesting the subject looks, 0-100. An estimate from the image model, not a judgement of taste."""
    def mean(ps):  # noqa: E306
        v = np.mean([vision.embed_text(p) for p in ps], axis=0)
        return v / np.linalg.norm(v)
    return round(float(np.clip(50 + 2500 * float(vec @ mean(INTEREST[0]) - vec @ mean(INTEREST[1])), 0, 100)), 1)


def standout(c: dict) -> float:
    """One number for "the best pictures": looks, composition and subject together, with sharpness as the gate."""
    m = c.get("metrics") or {}
    parts = [(0.4, c.get("aesthetic")), (0.3, m.get("composition")), (0.3, m.get("interest"))]
    have = [(w, float(x)) for w, x in parts if x is not None]
    v = sum(w * x for w, x in have) / sum(w for w, _ in have) if have else float(c.get("score") or 0)
    s = float(c.get("score") or 0)
    return round(v - (40 if s <= 40 else 10 if s < 68 else 0), 1)


@functools.lru_cache(maxsize=1)
def _aesthetic_weights() -> np.ndarray:
    return np.load(AESTHETIC)


def looks_raw(vec: np.ndarray) -> float:
    """The predictor's own score, roughly 1 (poor) to 10 (excellent)."""
    wb = _aesthetic_weights()
    return float(wb[1:] @ vec + wb[0])


def looks(vec: np.ndarray) -> float:
    """How pleasing a picture looks, 0-100 (LAION aesthetic predictor v1)."""
    raw = looks_raw(vec)
    return round(float(np.clip((raw - AES_LOW) / (AES_HIGH - AES_LOW) * 100, 0, 100)), 1)


def base_verdict(score: int | None) -> str:
    s = score or 0
    return "keep" if s >= 68 else "reject" if s <= 40 else "review"


COMPOSITION_SHARE = 0.25
ENDS_MARGIN = 15        # a first or last frame of a set is taken only when it beats every middle frame by this much
MIDDLE_POINTS = 8       # what being in the very middle of a set is worth over being at the edge of its middle half


def compose_missing(shoot_id: int) -> int:
    """Read the composition of photos and clips analyzed before the app could (from the previews it already has)."""
    with db.session() as con:
        cs = db.rows(con.execute("SELECT id, kind, proxy, thumb, metrics, reasons FROM clips WHERE shoot_id=? AND status='analyzed'",
                                 (shoot_id,)))
    done = 0
    for c in cs:
        m = c["metrics"] or {}
        if "composition" in m or m.get("blocked"):
            continue
        src = next((p for p in ((c["proxy"] if c["kind"] == "photo" else None), c["thumb"]) if p and Path(p).exists()), None)
        comp = compose.of_file(src) if src else None
        if not comp:
            continue
        reasons = compose.add_to(m, c["reasons"] or [], comp)
        with db.session() as con:
            con.execute("UPDATE clips SET metrics=?, reasons=? WHERE id=?", (db.dumps(m), db.dumps(reasons), c["id"]))
        done += 1
    return done


def _pick_value(c: dict) -> float:
    v = float(c.get("score") or 0) if c.get("aesthetic") is None else 0.5 * (c.get("score") or 0) + 0.5 * c["aesthetic"]
    comp = (c.get("metrics") if isinstance(c.get("metrics"), dict) else {}).get("composition")
    if comp is not None:
        v = (1 - COMPOSITION_SHARE) * v + COMPOSITION_SHARE * comp  # a level, well-placed frame wins between near-equals
    return v - (50 if base_verdict(c.get("score")) == "reject" else 0)  # a blurred frame never wins over a sharp one


def middle_of(g: list) -> list:
    """The middle half of a set, in the order given (the order taken): where the subject has arrived and not yet
    left. The first and last quarter are the walk in and the walk out. Sets of one or two are returned whole."""
    n = len(g)
    if n < 3:
        return list(g)
    return [x for i, x in enumerate(g) if 0.25 * n <= i + 0.5 <= 0.75 * n] or [g[n // 2]]


def _cut_off(c: dict) -> bool:
    m = c.get("metrics") if isinstance(c.get("metrics"), dict) else {}
    return any("cut off" in n or "tight against the edge" in n for n in (m.get("composition_notes") or []))


def set_pick(g: list[dict]) -> dict:
    """The one photo of a set to show: from the middle of the set (never its first or last frames while a middle
    one will do), not blurred, the subject not cut off or against an edge, and then the best composed, sharpest and
    best looking, with the frame nearer the middle winning between near-equals."""
    g = sorted(g, key=lambda c: (c.get("recorded_at") or "", c["id"]))
    sharp = lambda cs: [c for c in cs if base_verdict(c.get("score")) != "reject"]  # noqa: E731
    mid = middle_of(g)
    ok = sharp(mid) or sharp(g) or mid
    ok = [c for c in ok if not _cut_off(c)] or ok
    centre = (len(g) - 1) / 2
    near = lambda c: 1 - abs(g.index(c) - centre) / max(centre, 1)  # noqa: E731  1 in the middle of the set, 0 at its ends
    best = max(ok, key=lambda c: (_pick_value(c) + MIDDLE_POINTS * near(c), -g.index(c)))
    rest = [c for c in sharp(g) if c not in mid and not _cut_off(c)]
    far = max(rest, key=_pick_value, default=None)      # a frame from the ends wins only when it is far the better picture
    return far if far is not None and best in mid and _pick_value(far) > _pick_value(best) + ENDS_MARGIN else best


def sort_shoot(shoot_id: int) -> dict:
    """Genre, looks, sets and places for every photo in a shoot. Safe to run again."""
    compose_missing(shoot_id)
    with db.session() as con:
        cs = db.rows(con.execute("SELECT * FROM clips WHERE shoot_id=? AND kind='photo' AND status='analyzed'", (shoot_id,)))
    use_model = vision.ready() and bool(cs)
    vecs: dict[int, np.ndarray] = {}
    if use_model:
        try:
            vecs = vision.embeddings(cs)
        except Exception:  # a broken model install must not stop the rest of the sorting
            use_model = False
    for c in cs:
        v = vecs.get(c["id"])
        if _drone(c):
            c["genre"], c["genre_score"] = "aerial", 1.0
        elif v is not None:
            c["genre"], c["genre_score"], _ = classify(v, drone=False)
        else:
            c["genre"], c["genre_score"] = None, None
        c["aesthetic"] = looks(v) if v is not None else None
        c["metrics"] = dict(c["metrics"] or {})
        if v is not None:
            c["metrics"]["people"], c["metrics"]["interest"] = people(v), interest(v)
            if c["metrics"]["people"] >= MOSTLY_PEOPLE and c["genre"] not in ("portrait", "street", "aerial"):
                c["genre"] = "portrait"

    # sets: bursts (near-identical frames seconds apart) and, with the model, the same shot recomposed
    parent = {c["id"]: c["id"] for c in cs}

    def root(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    t = {c["id"]: ingest.to_dt(c["recorded_at"]) for c in cs}
    for i, a in enumerate(cs):
        for b in cs[i + 1:]:
            if a["camera"] != b["camera"]:
                continue
            gap = abs((t[a["id"]] - t[b["id"]]).total_seconds())
            burst = gap <= BURST_GAP_S and a["dhash"] and b["dhash"] and analyze.hamming(a["dhash"], b["dhash"]) <= BURST_BITS
            scene = (gap <= SAME_SCENE_GAP_S and a["id"] in vecs and b["id"] in vecs
                     and float(vecs[a["id"]] @ vecs[b["id"]]) >= SAME_SCENE)
            if burst or scene:
                parent[root(a["id"])] = root(b["id"])
    groups: dict[int, list[dict]] = {}
    for c in cs:
        groups.setdefault(root(c["id"]), []).append(c)

    rows, sets = [], 0
    for g in groups.values():
        pick = set_pick(g)
        for c in g:
            reasons = [r for r in (c["reasons"] or []) if not r.startswith(("Very similar to", "Similar to", "Best of"))]
            verdict, similar_to, set_id = base_verdict(c["score"]), None, None
            if len(g) > 1:
                set_id = pick["id"]
                if c is pick:
                    reasons = [f"Best of {len(g)} similar shots"] + reasons[:2]
                else:
                    sharper = (pick["score"] or 0) - (c["score"] or 0)
                    nicer = (pick["aesthetic"] or 0) - (c["aesthetic"] or 0) if c["aesthetic"] is not None else 0
                    framed = ((pick.get("metrics") or {}).get("composition") or 0) - ((c.get("metrics") or {}).get("composition") or 0)
                    why = ("is better composed" if framed > max(sharper, nicer, 0) else "looks better" if nicer > max(sharper, 0)
                           else "is sharper and better lit" if sharper > 0 else "is just as good")
                    note = f"Similar to {pick['src_name']}, which {why}"
                    similar_to = pick["id"]
                    verdict = "review" if verdict == "keep" else verdict
                    reasons = [r for r in reasons if r != note]
                    reasons = reasons[:2] + [note] if verdict == "reject" else [note] + reasons[:2]
            rows.append((c["genre"], c["genre_score"], c["aesthetic"], set_id, similar_to, verdict, db.dumps(reasons),
                         db.dumps(c["metrics"]), c["id"]))
        sets += len(g) > 1
    with db.session() as con:
        con.executemany("""UPDATE clips SET genre=?, genre_score=?, aesthetic=?, set_id=?, similar_to=?, verdict=?, reasons=?,
                           metrics=? WHERE id=?""", rows)
    in_parks = places.locate_shoot(shoot_id)
    return {"photos": len(cs), "sets": sets, "genres": use_model, "in_parks": in_parks}


def sort_all(progress=lambda *a: None) -> dict:
    with db.session() as con:
        shoots = [r[0] for r in con.execute("SELECT DISTINCT shoot_id FROM clips WHERE shoot_id IS NOT NULL")]
    total = {"photos": 0, "sets": 0, "in_parks": 0, "genres": vision.ready()}
    for i, s in enumerate(shoots):
        progress(i, len(shoots), f"Sorting shoot {i + 1} of {len(shoots)}")
        r = sort_shoot(s)
        for k in ("photos", "sets", "in_parks"):
            total[k] += r[k]
    progress(len(shoots), len(shoots), "Photos sorted")
    if total["genres"]:
        from . import config
        config.save({"sorted": VERSION})
    return total
