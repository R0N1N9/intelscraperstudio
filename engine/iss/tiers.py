"""Tiers: which pictures and clips are portfolio work, which are stock, and which are for social or a one-off.

* Portfolio: your best work. Kept off the microstock libraries, so it can be sold or licensed for more, and
  published to your portfolio site (a local copy of the RoninRecon site, `content/work.json` + `media/images/`).
* Stock: good, clean and generic. Exported with a title, keywords and a category in a CSV laid out the way
  Adobe Stock reads it, ready to upload.
* Social: everything else worth keeping: a one-off, a near-duplicate of a better frame, a shot with people
  in it (stock needs a signed model release), or a picture that is fine but not sharp enough for a stock review.

The app suggests a tier from the scores it already has (sharpness and light, Standouts, Looks, composition),
and you confirm or change it. Your call always wins. Nothing here uploads, posts or logs in anywhere: the
exports are files in folders on this PC, and you send them yourself.
"""
from __future__ import annotations

import csv
import json
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import cv2

from . import config, db, ingest, media, photo, series, sorting

TIERS = {"portfolio": "Portfolio", "stock": "Stock", "social": "Social / one-off"}

# Photos. Standout is looks, composition and subject together (sorting.standout).
PORTFOLIO_STANDOUT = 70
PORTFOLIO_LOOKS = 60
PORTFOLIO_COMPOSITION = 55
PORTFOLIO_SHARP = 68        # the sharpness-and-light score a keeper gets
STOCK_SHARP = 60            # below this a stock reviewer is likely to reject it for focus or noise
# Video. Clips have no Looks score, so the bar is sharpness, steadiness and light plus composition.
VIDEO_PORTFOLIO_SCORE = 82
VIDEO_PORTFOLIO_COMPOSITION = 70
VIDEO_STOCK_SCORE = 60
STOCK_VIDEO_MIN_S, STOCK_VIDEO_MAX_S = 5.0, 60.0    # Adobe Stock takes clips from 5 to 60 seconds
STOCK_VIDEO_SHORT_EDGE = 1080                       # HD at least: 1920x1080, 1080x1920 or 1080x1080
STOCK_VIDEO_TRIM_S = 30.0                           # a longer clip is cut to this much around its best moment
STOCK_VIDEO_EXT = {".mp4", ".mov", ".mpg"}

# Adobe Stock's categories, by the number its CSV uses.
ADOBE_CATEGORY = {"landscape": 11, "aerial": 11, "night sky": 11, "wildlife": 1, "floral": 14, "macro": 5,
                  "architecture": 2, "street": 21, "portrait": 13, "food": 7, "still life": 12, "other": 21}
# Shutterstock's category names, as its CSV wants them: (photo, video). Video has a shorter list.
SHUTTERSTOCK_CATEGORY = {"landscape": ("Nature,Parks/Outdoor", "Nature"), "aerial": ("Nature,Parks/Outdoor", "Nature"),
                         "night sky": ("Nature", "Nature"), "wildlife": ("Animals/Wildlife,Nature", "Animals/Wildlife"),
                         "floral": ("Nature", "Nature"), "macro": ("Nature", "Nature"),
                         "architecture": ("Buildings/Landmarks", "Buildings/Landmarks"), "street": ("Buildings/Landmarks", "Buildings/Landmarks"),
                         "portrait": ("People", "People"), "food": ("Food and drink", "Food and drink"),
                         "still life": ("Objects", "Objects"), "other": ("Miscellaneous", "Nature")}
POND5_FOOTAGE = ["originalfilename", "title", "description", "keywords", "city", "region", "country", "specifysource",
                 "modelreleased", "propertyreleased", "containsaudio", "release", "copyright", "price", "pricelarge", "editorial", "datecreated"]

# RoninRecon's portfolio filters (content/work.json "category").
SITE_CATEGORY = {"aerial": "aerial", "landscape": "landscape", "night sky": "landscape", "wildlife": "wildlife",
                 "floral": "nature", "macro": "nature", "food": "art", "street": "art", "architecture": "art",
                 "still life": "art", "portrait": "art", "other": "ground"}
SITE_LONG_EDGE = 2000
SITE_MAX_BYTES = 1_000_000

# Keywords never written: brand names are a common reason for a stock rejection.
BRANDS = re.compile(r"\b(sony|dji|mavic|avata|osmo|gopro|insta360|iphone|pixel|samsung|galaxy|canon|nikon|fujifilm|ilce\S*)\b", re.I)
TAG_WORDS = {"streetphotography": "street", "roadtrip": "road trip", "nightsky": "night sky", "livemusic": "live music",
             "countryside": "countryside", "cars": "car", "coast": "coastline"}
GENRE_WORDS = {"landscape": ["landscape", "scenic", "nature"], "aerial": ["aerial", "drone view", "from above", "landscape"],
               "night sky": ["night sky", "stars", "astrophotography", "night"], "wildlife": ["wildlife", "animal", "nature"],
               "floral": ["flower", "bloom", "nature"], "macro": ["close up", "macro", "detail"],
               "architecture": ["architecture", "building"], "street": ["street", "city", "urban"],
               "portrait": ["portrait", "person"], "food": ["food"], "still life": ["still life"], "other": []}
GENRE_SUBJECT = {"landscape": "Landscape", "aerial": "Landscape", "night sky": "Night sky", "wildlife": "Wildlife",
                 "floral": "Flowers", "macro": "Close-up", "architecture": "Architecture", "street": "Street scene",
                 "portrait": "Portrait", "food": "Food", "still life": "Still life", "other": "Scene"}
STATES = {"AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
          "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
          "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
          "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
          "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
          "NM": "New Mexico", "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
          "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
          "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
          "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming", "DC": "Washington DC"}

STOCK_README = """These files were exported from intelscraperstudio for stock agencies.
They are uploaded only to the agencies you switched on under Stock accounts; otherwise nothing has been sent.

One metadata file per agency. Each agency reads its own after the pictures and clips have arrived there:
adobe_stock.csv        Adobe Stock: Filename, Title, Keywords, Category, Releases. Upload page, CSV button.
shutterstock.csv       Shutterstock: Filename, Description, Keywords, Categories, Illustration, Mature Content,
                       Editorial. Submit page, CSV button.
pond5_footage.csv      Pond5, clips only: its footage template. Uploads, Apply CSV, Footage.
amazing_aerial.txt     The drone files in this export, for Amazing Aerial (you upload through their site).
metadata.csv           The same words with the scores the app gave each file, for other agencies or your records.

Before you submit anywhere, check each file yourself:
  * Anyone recognizable needs a signed model release, or the file is editorial only.
  * Logos, brand names, artwork and licence plates need removing or a property release.
  * Titles and keywords are a first draft from what the app knows. The first ten keywords count most. Edit freely.
All of these agencies are non-exclusive unless you opt in to exclusivity, so the same file can go to each.
The scores are the app's estimates. Each agency's reviewers make their own call.
"""


def _m(c: dict) -> dict:
    return c.get("metrics") if isinstance(c.get("metrics"), dict) else {}


def _genre(c: dict) -> str:
    g = c.get("user_genre") or c.get("genre")
    if not g and media.is_drone(c.get("camera")):
        return "aerial"
    return g or "other"


def _pick(c: dict) -> bool:
    return c.get("set_id") is None or c.get("set_id") == c.get("id")


def suggest(c: dict) -> dict:
    """The app's suggested tier for one photo or clip, with its reasons: {"tier": ..., "why": [...]}.
    tier is None for a rejected file or one not analyzed yet: those are not tiered."""
    if c.get("status") != "analyzed":
        return {"tier": None, "why": ["Not analyzed yet"]}
    if (c.get("user_verdict") or c.get("verdict")) == "reject":
        return {"tier": None, "why": ["Rejected, so it is not tiered"]}
    m = _m(c)
    score = float(c.get("score") or 0)
    comp = m.get("composition")
    people = float(m.get("people") or 0) >= sorting.HAS_PEOPLE
    if c.get("kind") == "video":
        return _suggest_video(c, score, comp, people)
    if not _pick(c) or c.get("similar_to"):
        return {"tier": "social", "why": ["A near-duplicate of a better frame, so it stays out of portfolio and stock"]}
    stand = sorting.standout(c)
    looks = c.get("aesthetic")
    if (stand >= PORTFOLIO_STANDOUT and score >= PORTFOLIO_SHARP and (looks is None or looks >= PORTFOLIO_LOOKS)
            and (comp is None or comp >= PORTFOLIO_COMPOSITION)):
        why = [f"Standout {stand:.0f}"] + ([f"Looks {looks:.0f}"] if looks is not None else []) + (
            [f"Composition {comp:.0f}"] if comp is not None else [])
        return {"tier": "portfolio", "why": [", ".join(why) + ": among your best, so it stays off microstock"]}
    w, h = int(c.get("width") or 0), int(c.get("height") or 0)
    mp = w * h / 1e6
    if people:
        return {"tier": "social", "why": ["People in it: stock needs a signed model release, so it starts as social"]}
    if score < STOCK_SHARP:
        return {"tier": "social", "why": [f"Sharpness and light {score:.0f}, under the {STOCK_SHARP} a stock review usually needs"]}
    if w and mp < photo.STOCK_MIN_MP:
        return {"tier": "social", "why": [f"{mp:.1f} megapixels, under the {photo.STOCK_MIN_MP:g} stock libraries ask for"]}
    return {"tier": "stock", "why": [f"Sharp and well lit ({score:.0f}), standout {stand:.0f}: good, generic stock"]}


def _suggest_video(c: dict, score: float, comp, people: bool) -> dict:
    if c.get("similar_to"):
        return {"tier": "social", "why": ["A near-duplicate of a better take"]}
    if score >= VIDEO_PORTFOLIO_SCORE and comp is not None and comp >= VIDEO_PORTFOLIO_COMPOSITION:
        return {"tier": "portfolio", "why": [f"Score {score:.0f}, composition {comp:.0f}: among your best clips"]}
    w, h, d = int(c.get("width") or 0), int(c.get("height") or 0), float(c.get("duration") or 0)
    if people:
        return {"tier": "social", "why": ["People in it: stock needs a signed model release"]}
    if score < VIDEO_STOCK_SCORE:
        return {"tier": "social", "why": [f"Score {score:.0f}, under the {VIDEO_STOCK_SCORE} stock footage needs"]}
    if w and min(w, h) < STOCK_VIDEO_SHORT_EDGE:
        return {"tier": "social", "why": [f"{w}×{h} is under HD, which stock video needs"]}
    if d and d < STOCK_VIDEO_MIN_S:
        return {"tier": "social", "why": [f"{d:.1f} s long; stock clips run at least {STOCK_VIDEO_MIN_S:g} s"]}
    return {"tier": "stock", "why": [f"Score {score:.0f}, HD or better: good, generic stock footage"]}


def annotate(c: dict) -> dict:
    """Adds tier_suggested, tier_why and tier (your call, else the suggestion) to a catalog row."""
    s = suggest(c)
    c["tier_suggested"], c["tier_why"] = s["tier"], s["why"]
    c["tier"] = c.get("user_tier") or s["tier"]
    return c


def set_tier(ids: list[int], tier: str | None) -> dict:
    """Your call on a set of files (both files of a RAW + JPEG pair). None goes back to the suggestion."""
    if tier is not None and tier not in TIERS:
        raise ValueError(f"tier must be one of {', '.join(TIERS)}, or null for the suggestion")
    every = series.with_twins(ids)
    with db.session() as con:
        n = sum(con.execute("UPDATE clips SET user_tier=? WHERE id=?", (tier, i)).rowcount for i in every)
    return {"changed": n, "tier": tier}


def confirm(ids: list[int]) -> dict:
    """Accept the suggestion for each of these files that has one and no call of yours yet."""
    rows = _rows(ids)
    done = 0
    with db.session() as con:
        for c in rows:
            s = suggest(c)["tier"]
            if s and not c.get("user_tier"):
                for i in series.with_twins([c["id"]]):
                    con.execute("UPDATE clips SET user_tier=? WHERE id=? AND user_tier IS NULL", (s, i))
                done += 1
    return {"confirmed": done}


def summary(rows: list[dict]) -> dict:
    out = {k: {"count": 0, "confirmed": 0} for k in TIERS}
    for c in rows:
        t = c.get("tier") or annotate(c)["tier"]
        if t:
            out[t]["count"] += 1
            out[t]["confirmed"] += bool(c.get("user_tier"))
    return out


def _rows(ids: list[int]) -> list[dict]:
    ids = [int(i) for i in ids]
    if not ids:
        return []
    with db.session() as con:
        rs = db.rows(con.execute(f"SELECT * FROM clips WHERE id IN ({','.join('?' * len(ids))}) ORDER BY recorded_at", ids))
    return [annotate(c) for c in rs]


# ---------------------------------------------------------------- words for stock and the portfolio

def _when(c: dict) -> str | None:
    if not c.get("recorded_at"):
        return None
    h = ingest.to_dt(c["recorded_at"]).astimezone().hour
    return "morning" if 5 <= h < 10 else "golden hour" if 17 <= h < 21 else "night" if h >= 21 or h < 5 else None


def _where(c: dict, near: str | None) -> tuple[str | None, list[str]]:
    """Where it was taken, for a title (no commas), and as keywords."""
    words: list[str] = []
    title = None
    if c.get("place"):
        title = c["place"]
        words += [c["place"].lower(), "national park"] if c.get("place_kind") == "park" else [c["place"].lower()]
    if near:
        town, _, rest = near.partition(", ")
        state = STATES.get(rest.strip(), rest.strip())
        title = title or (f"{town} {state}" if state else town)
        words += [w.lower() for w in (town, state) if w]
    return title, words


def describe(c: dict, near: str | None = None, tags: list[str] | None = None) -> dict:
    """A title (at most 70 characters, no commas), keywords (most important first, at most 49) and the stock
    category for one file. Built only from what the catalog knows; edit them as you like before submitting."""
    g = _genre(c)
    aerial = media.is_drone(c.get("camera")) or g == "aerial"
    tags = [TAG_WORDS.get(t.lstrip("#"), t.lstrip("#")) for t in (tags or [])]
    tags = [t for t in tags if t not in ("people", "portrait")] if float(_m(c).get("people") or 0) < sorting.HAS_PEOPLE else tags
    subject = (tags[0] if tags else GENRE_SUBJECT[g].lower())
    where, place_words = _where(c, near)
    when = _when(c)
    lead = "Aerial view of " if aerial else ""
    tail = {"golden hour": " at golden hour", "morning": " in morning light", "night": " at night"}.get(when or "", "")
    parts = [lead + subject, f" in {where}" if c.get("place") else f" near {where}" if where else "", tail]
    title = "".join(parts)
    for drop in (2, 1):   # too long: lose the time of day, then the place
        if len(title) <= 70:
            break
        parts[drop] = ""
        title = "".join(parts)
    title = re.sub(r"[,;\"]", "", title)[:70].strip()
    title = title[:1].upper() + title[1:]

    kw: list[str] = []
    for w in [*tags, *GENRE_WORDS.get(g, []), *(["aerial", "drone", "drone footage" if c.get("kind") == "video" else "aerial photography"] if aerial else []),
              *place_words, *([when] if when else []), *(["video", "footage", "4k"] if c.get("kind") == "video" and min(int(c.get("width") or 0), int(c.get("height") or 0)) >= 2160 else
                                                       ["video", "footage"] if c.get("kind") == "video" else []),
              "travel", "outdoors", "nobody" if float(_m(c).get("people") or 0) < 0.2 else "", "usa" if near or c.get("place") else ""]:
        w = re.sub(r"\s+", " ", BRANDS.sub("", str(w)).replace(",", " ")).strip().lower()
        if w and w not in kw:
            kw.append(w)
    return {"title": title, "keywords": kw[:49], "category": ADOBE_CATEGORY.get(g, 21), "genre": g}


def _tags(c: dict) -> list[str]:
    from . import publish
    try:
        return publish.picture_tags([c["id"]], limit=6)
    except Exception:  # noqa: BLE001 - content search is optional; the words fall back to genre and place
        return []


def _near(ids: set[int]) -> dict[int, str | None]:
    from . import find
    try:
        return {k: v.get("near") for k, v in find.near_places(ids).items()}
    except Exception:  # noqa: BLE001
        return {}


# ---------------------------------------------------------------- exports

def _guard(root: Path, rows: list[dict], what: str) -> None:
    for r in rows:
        if r.get("source_root") and root.resolve().is_relative_to(Path(r["source_root"]).resolve()):
            raise ValueError(f"The {what} folder is on the drive the footage came from. "
                             "Choose a folder on this PC so the drive stays untouched.")


def _short(stem: str, ext: str, used: set[str], room: int = 30) -> str:
    """A file name of at most 30 characters with its extension (Adobe Stock's limit), unique in the folder."""
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_") or "file"
    keep = room - len(ext)
    name = stem[:keep] + ext
    i = 2
    while name.lower() in used:
        sfx = f"_{i}"
        name = stem[:keep - len(sfx)] + sfx + ext
        i += 1
    used.add(name.lower())
    return name


def _mark(clip_id: int, key: str, info: dict) -> None:
    with db.session() as con:
        r = con.execute("SELECT tier_out FROM clips WHERE id=?", (clip_id,)).fetchone()
        have = (json.loads(r[0]) if r and r[0] else {}) or {}
        have[key] = info
        con.execute("UPDATE clips SET tier_out=? WHERE id=?", (db.dumps(have), clip_id))


def _cut_video(src: Path, dest: Path, c: dict) -> float:
    """A clip within the stock limits: copied as it is when it is 5-60 s, else its best moment and what is around
    it, cut without re-encoding (so the picture is untouched; the cut lands on the nearest keyframe)."""
    d = float(c.get("duration") or 0)
    if d <= STOCK_VIDEO_MAX_S:
        shutil.copy2(src, dest)
        return d
    mid = ((c.get("best_start") or 0) + (c.get("best_end") or c.get("best_start") or 0)) / 2 or d / 2
    start = max(0.0, min(d - STOCK_VIDEO_TRIM_S, mid - STOCK_VIDEO_TRIM_S / 2))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.2f}", "-i", str(src), "-t", f"{STOCK_VIDEO_TRIM_S:.2f}",
                    "-map", "0:v:0", "-map", "0:a?", "-c", "copy", "-map_metadata", "-1", str(dest)], check=True)
    return STOCK_VIDEO_TRIM_S


def library_stock(include_suggested: bool = False, again: bool = False) -> dict:
    """Everything in the library that is Stock and not exported yet: photos and clips, from every shoot and drive.
    ids holds the ones you confirmed; with include_suggested, also the ones the app suggests and you have not ruled on."""
    with db.session() as con:
        rs = [annotate(c) for c in db.rows(con.execute("SELECT * FROM clips WHERE status='analyzed' AND trashed_at IS NULL ORDER BY recorded_at"))]
    stock = [c for c in rs if c["tier"] == "stock"]
    new = [c for c in stock if not (c.get("tier_out") or {}).get("stock")]
    take = [c for c in (stock if again else new) if include_suggested or c.get("user_tier")]
    n = lambda cs, k: sum(1 for c in cs if c["kind"] == k)  # noqa: E731
    return {"ids": [c["id"] for c in take], "photos": n(new, "photo"), "clips": n(new, "video"),
            "confirmed": sum(1 for c in new if c.get("user_tier")), "suggested": sum(1 for c in new if not c.get("user_tier")),
            "exported_before": len(stock) - len(new), "offline": sum(1 for c in new if not Path(c["path"]).exists())}


def export_stock(ids: list[int], again: bool = False, progress=lambda *a: None, touch: bool = True) -> dict:
    """The stock-tier files among these ids, in one new folder with adobe_stock.csv and metadata.csv.
    Photos are written full size with their edits as high-quality JPEGs; clips are copied as they are (a clip
    over 60 s is cut to 30 s around its best moment). Anything you put in Portfolio is never exported here.
    Files already exported to stock are left out unless again=True. With touch, a photo you have not edited yourself
    gets the automatic touch-up first (white balance, tone, a level horizon, grain), saved as its edit like any other.
    Originals are only read."""
    rows = _rows(ids)
    skipped = []
    chosen = []
    for c in rows:
        if c["tier"] == "portfolio":
            skipped.append(f"{c['src_name']}: in Portfolio, so it stays off microstock")
        elif c["tier"] != "stock":
            skipped.append(f"{c['src_name']}: not in Stock")
        elif (c.get("tier_out") or {}).get("stock") and not again:
            skipped.append(f"{c['src_name']}: already exported to stock")
        elif c["kind"] == "video" and Path(c.get("src_name") or "").suffix.lower() not in STOCK_VIDEO_EXT:
            skipped.append(f"{c['src_name']}: stock libraries take MP4, MOV or MPG")
        elif c["kind"] == "video" and float(c.get("duration") or 0) < STOCK_VIDEO_MIN_S:
            skipped.append(f"{c['src_name']}: shorter than {STOCK_VIDEO_MIN_S:g} s")
        else:
            chosen.append(c)
    if not chosen:
        raise ValueError("Nothing to export to stock. " + "; ".join(skipped[:3]))
    root = Path(config.load()["photos_root"]) / "Stock"
    _guard(root, chosen, "Photos")
    out = ingest._free_name(root / f"{datetime.now():%Y-%m-%d %H%M} stock")
    out.mkdir(parents=True, exist_ok=True)
    near = _near({c["id"] for c in chosen})
    used: set[str] = set()
    listed, errors, touched = [], [], 0
    for i, c in enumerate(chosen):
        progress(i, len(chosen), f"Exporting {c['src_name']} ({i + 1} of {len(chosen)})")
        try:
            if not Path(c["path"]).exists():
                raise ValueError("the original is not reachable (is its drive connected?)")
            if c["kind"] == "photo":
                name = _short(Path(c["src_name"]).stem, ".jpg", used)
                if touch and (not c.get("edit") or photo.clean_edit(c["edit"]) == photo.DEFAULT_EDIT):
                    try:
                        c["edit"] = photo.touch_up(c["id"])["edit"]
                        touched += 1
                    except Exception:  # noqa: BLE001 - a photo with no preview is exported as it is
                        pass
                img = photo._finished(c, "full")
                if not cv2.imwrite(str(out / name), img, [cv2.IMWRITE_JPEG_QUALITY, 95]):
                    raise IOError("could not write the file")
                w, h, secs = img.shape[1], img.shape[0], None
            else:
                name = _short(Path(c["src_name"]).stem, Path(c["src_name"]).suffix.lower(), used)
                secs = _cut_video(Path(c["path"]), out / name, c)
                w, h = c.get("width"), c.get("height")
        except Exception as e:  # noqa: BLE001 - one file failing does not stop the rest
            errors.append(f"{c['src_name']}: {str(e)[:100]}")
            continue
        d = describe(c, near.get(c["id"]), _tags(c))
        listed.append({"Filename": name, "Title": d["title"], "Keywords": ", ".join(d["keywords"]), "Category": d["category"],
                       "Releases": "", "_c": c, "_w": w, "_h": h, "_s": secs, "_d": d})
        _mark(c["id"], "stock", {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "folder": str(out), "file": name})
    if not listed:
        shutil.rmtree(out, ignore_errors=True)
        raise ValueError("None of the files could be exported. " + "; ".join(errors[:3]))
    with open(out / "adobe_stock.csv", "w", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, fieldnames=["Filename", "Title", "Keywords", "Category", "Releases"], extrasaction="ignore")
        wr.writeheader()
        wr.writerows(listed)
    with open(out / "shutterstock.csv", "w", newline="", encoding="utf-8") as fh:
        wr = csv.writer(fh)
        wr.writerow(["Filename", "Description", "Keywords", "Categories", "Illustration", "Mature Content", "Editorial"])
        for x in listed:
            words = x["Title"] if len(x["Title"].split()) >= 5 else f"{x['Title']} outdoor travel scene"   # five words at least
            wr.writerow([x["Filename"], words, x["Keywords"].replace(", ", ","),
                         SHUTTERSTOCK_CATEGORY.get(x["_d"]["genre"], SHUTTERSTOCK_CATEGORY["other"])[x["_c"]["kind"] == "video"], "No", "No", "No"])
    clips = [x for x in listed if x["_c"]["kind"] == "video"]
    if clips:
        with open(out / "pond5_footage.csv", "w", newline="", encoding="utf-8") as fh:
            wr = csv.DictWriter(fh, fieldnames=POND5_FOOTAGE, restval="")
            wr.writeheader()
            for x in clips:
                c = x["_c"]
                town, _, st = (near.get(c["id"]) or "").partition(", ")
                wr.writerow({"originalfilename": x["Filename"], "title": x["Title"][:80], "description": x["Title"], "keywords": x["Keywords"],
                             "city": town, "region": STATES.get(st.strip(), st.strip()), "country": "United States" if st.strip() in STATES else "",
                             "modelreleased": "no", "propertyreleased": "no", "editorial": "no",
                             "datecreated": (c.get("recorded_at") or "")[:10]})
    air = [x["Filename"] for x in listed if media.is_drone(x["_c"].get("camera"))]
    if air:
        (out / "amazing_aerial.txt").write_text("\n".join(air) + "\n", encoding="utf-8")
    with open(out / "metadata.csv", "w", newline="", encoding="utf-8-sig") as fh:
        wr = csv.writer(fh)
        wr.writerow(["file", "kind", "title", "keywords", "adobe_category", "genre", "original_name", "original_path", "taken",
                     "width", "height", "seconds", "sharpness_light", "looks", "composition", "standout", "why"])
        for x in listed:
            c = x["_c"]
            wr.writerow([x["Filename"], c["kind"], x["Title"], x["Keywords"], x["Category"], x["_d"]["genre"], c["src_name"], c["path"],
                         c.get("recorded_at"), x["_w"], x["_h"], x["_s"], c.get("score"), c.get("aesthetic"), _m(c).get("composition"),
                         sorting.standout(c) if c["kind"] == "photo" else None, "; ".join(c.get("tier_why") or [])])
    (out / "About these files.txt").write_text(STOCK_README, encoding="utf-8")
    progress(len(chosen), len(chosen), f"Exported {len(listed)} files for stock")
    return {"exported": len(listed), "touched_up": touched, "skipped": skipped, "errors": errors, "folder": str(out)}


def site_check(site: str | Path | None) -> Path | None:
    """The portfolio site folder, if it is one: a local copy of the RoninRecon site, with content/work.json."""
    if not site:
        return None
    p = Path(site).expanduser()
    if not (p / "content" / "work.json").is_file():
        raise ValueError(f"{p} is not a copy of the portfolio site: it has no content/work.json. "
                         "Choose the folder you cloned the roninrecon repository into.")
    return p


def _slug(text: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", text.lower())).strip("-")[:50] or "photo"


def _site_jpeg(img, dest: Path) -> tuple[int, int]:
    """About 2000 px on the long edge and under 1 MB, as the site's README asks."""
    s = min(1.0, SITE_LONG_EDGE / max(img.shape[:2]))
    if s < 1:
        img = cv2.resize(img, (round(img.shape[1] * s), round(img.shape[0] * s)), interpolation=cv2.INTER_AREA)
    for q in (90, 85, 80, 75, 70, 65):
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])
        if ok and (len(buf) <= SITE_MAX_BYTES or q == 65):
            dest.write_bytes(buf.tobytes())
            return img.shape[1], img.shape[0]
    raise IOError("could not write the file")


def export_portfolio(ids: list[int], site: str | None = None, progress=lambda *a: None) -> dict:
    """The portfolio-tier files among these ids: a full-size master of each in Portfolio inside your Photos folder,
    and, when a site folder is given, each photo added to the site (media/images/ + an entry in content/work.json).
    The site folder is only written to: nothing is committed, pushed or published. Review it and push it yourself."""
    rows = _rows(ids)
    chosen = [c for c in rows if c["tier"] == "portfolio"]
    skipped = [f"{c['src_name']}: not in Portfolio" for c in rows if c["tier"] != "portfolio"]
    if not chosen:
        raise ValueError("Nothing in Portfolio among these. Confirm or set the tier first.")
    site_dir = site_check(site)
    root = Path(config.load()["photos_root"]) / "Portfolio"
    _guard(root, chosen, "Photos")
    if site_dir:
        _guard(site_dir, chosen, "site")
        work_file = site_dir / "content" / "work.json"
        work = json.loads(work_file.read_text(encoding="utf-8") or "[]")
        if not isinstance(work, list):
            raise ValueError("content/work.json is not a list of tiles")
        (site_dir / "media" / "images").mkdir(parents=True, exist_ok=True)
        on_site = {w.get("image") for w in work}
    near = _near({c["id"] for c in chosen})
    masters, added, errors = [], [], []
    for i, c in enumerate(chosen):
        progress(i, len(chosen), f"Exporting {c['src_name']} ({i + 1} of {len(chosen)})")
        try:
            if not Path(c["path"]).exists():
                raise ValueError("the original is not reachable (is its drive connected?)")
            day = ingest.to_dt(c["recorded_at"]).astimezone() if c.get("recorded_at") else datetime.now()
            if c["kind"] == "photo":
                img = photo._finished(c, "full")
                m = ingest._free_name(root / "Photos" / f"{day:%Y-%m-%d}" / f"{Path(c['src_name']).stem}.jpg")
                m.parent.mkdir(parents=True, exist_ok=True)
                if not cv2.imwrite(str(m), img, [cv2.IMWRITE_JPEG_QUALITY, 95]):
                    raise IOError("could not write the master")
            else:
                img = None
                m = ingest._free_name(root / "Film" / f"{day:%Y-%m-%d}" / c["src_name"])
                m.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(c["path"], m)
            masters.append(str(m))
            info = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "master": str(m)}
            if site_dir and img is not None:
                d = describe(c, near.get(c["id"]), _tags(c))
                prior = (c.get("tier_out") or {}).get("portfolio", {}).get("image")
                if prior and prior in on_site:
                    info["image"] = prior   # already on the site: not added twice
                else:
                    rel = f"media/images/{_slug(d['title'])}-{c['id']}.jpg"
                    w, h = _site_jpeg(img, site_dir / rel)
                    where, _ = _where(c, near.get(c["id"]))
                    cam = c.get("camera") if c.get("camera") and "unknown" not in c["camera"].lower() else ""
                    work.append({"title": d["title"], "category": "aerial" if media.is_drone(c.get("camera")) else SITE_CATEGORY.get(d["genre"], "ground"),
                                 "gear": cam, "location": where or "", "image": rel,
                                 "size": "wide" if w >= 1.4 * h else "tall" if h >= 1.15 * w else "normal",
                                 "video_url": "", "crop": "center"})
                    on_site.add(rel)
                    added.append(rel)
                    info["image"] = rel
            _mark(c["id"], "portfolio", info)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{c['src_name']}: {str(e)[:100]}")
    if site_dir and added:
        work_file.write_text(json.dumps(work, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    progress(len(chosen), len(chosen), f"Exported {len(masters)} to Portfolio" + (f", {len(added)} added to the site" if added else ""))
    return {"exported": len(masters), "added_to_site": added, "site": str(site_dir) if site_dir else None,
            "folder": str(root), "skipped": skipped, "errors": errors,
            "next": ("Review the new tiles, then commit and push the site folder to publish them. "
                     "Film is in Portfolio/Film: upload it to YouTube or Vimeo and paste the link into a tile.") if site_dir else None}
