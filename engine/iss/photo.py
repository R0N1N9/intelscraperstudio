"""Photos: scoring, burst grouping, simple edits and export.

Every photo gets a focus and light score, a keep / close call / reject verdict, and a
thumbnail. Shots taken seconds apart that look the same are grouped so only the best of a
burst is kept automatically. Edits (auto enhance, exposure, contrast, colour, warmth, black
and white, crop) are stored as settings, never applied to the original; exporting writes a
new JPEG to the Photos folder on this PC with a caption and hashtags beside it.

JPEG, PNG and TIFF are read directly. Raw files (ARW, DNG, ...) are read when the optional
`rawpy` package is installed; HEIC is not readable yet.
"""
from __future__ import annotations

import functools
from pathlib import Path

import cv2
import numpy as np

from . import analyze, compose, config, db, ingest, media

DIRECT = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
RAW = {".arw", ".dng", ".cr2", ".cr3", ".nef", ".raf", ".rw2", ".orf"}
PREVIEW = 1600
CROPS = {"original": None, "4:5": 4 / 5, "1:1": 1.0, "16:9": 16 / 9, "9:16": 9 / 16, "3:2": 3 / 2}
SIZES = {"full": None, "instagram": 1080, "web": 2048}
DEFAULT_EDIT = {"auto": True, "exposure": 0.0, "contrast": 0.0, "saturation": 0.0, "warmth": 0.0,
                "bw": False, "crop": "original"}


def raw_support() -> bool:
    try:
        import rawpy  # noqa: F401
        return True
    except ImportError:
        return False


def readable(path: str | Path) -> bool:
    ext = Path(path).suffix.lower()
    return ext in DIRECT or (ext in RAW and raw_support())


def load(path: str | Path, max_side: int | None = None) -> np.ndarray:
    """The picture as 8-bit BGR, upright. Raises ValueError when it cannot be read."""
    p = Path(path)
    ext = p.suffix.lower()
    img = None
    if ext in DIRECT:
        img = cv2.imread(str(p), cv2.IMREAD_COLOR)  # applies the camera's rotation tag
    elif ext in RAW and raw_support():
        import rawpy
        with rawpy.imread(str(p)) as raw:
            rgb = raw.postprocess(use_camera_wb=True, half_size=bool(max_side and max_side <= 2000), output_bps=8)
        img = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    if img is None:
        why = ("Raw photos need the optional rawpy package (pip install rawpy)." if ext in RAW
               else "This photo format cannot be read yet.")
        raise ValueError(why)
    if max_side and max(img.shape[:2]) > max_side:
        s = max_side / max(img.shape[:2])
        img = cv2.resize(img, (round(img.shape[1] * s), round(img.shape[0] * s)), interpolation=cv2.INTER_AREA)
    return img


# ---------------------------------------------------------------- scoring

def judge(m: dict) -> tuple[int, str, list[str]]:
    score = 0.62 * m["focus"] + 0.38 * m["light"]
    score = min(score, 35 + 0.75 * m["focus"])  # good light can't rescue a blurred photo
    bad, good = [], []
    if m["blocked"]:
        return 5, "reject", ["Almost entirely black. Likely an accidental shot"]
    if m["focus"] < 35:
        bad.append("Soft or missed focus")
    elif m["focus"] < 55:
        bad.append("Slightly soft")
    if m["clipped_highlights"] > 0.06:
        bad.append("Bright highlights are clipped")
    elif m["light"] < 60:
        bad.append("Underexposed" if m["brightness"] < 0.3 else "Overexposed")
    if m["focus"] >= 80:
        good.append("Sharp")
    if m["light"] >= 85:
        good.append("Good exposure")
    score = int(round(float(np.clip(score, 0, 100))))
    verdict = "keep" if score >= 68 else "reject" if score <= 40 else "review"
    reasons = (good + bad) if verdict == "keep" else (bad + good)
    return score, verdict, reasons[:3] or ["Nothing stands out either way"]


def analyze_photo(clip_id: int) -> dict:
    with db.session() as con:
        c = db.row(con.execute("SELECT * FROM clips WHERE id=?", (clip_id,)).fetchone())
        con.execute("UPDATE clips SET status='analyzing', error=NULL WHERE id=?", (clip_id,))
    try:
        img = load(c["path"], PREVIEW)
        h, w = img.shape[:2]
        gray = cv2.cvtColor(cv2.resize(img, (analyze.W, max(2, round(h * analyze.W / w))), interpolation=cv2.INTER_AREA),
                            cv2.COLOR_BGR2GRAY)
        m = analyze.measure(gray[None], 1.0, False, 10.0)
        m = {k: m[k] for k in ("focus", "light", "brightness", "clipped_highlights", "crushed_shadows", "blocked")}
        if 0.03 < m["brightness"] < 0.40:
            # A dark photo has faint edges even when it is sharp. Judge focus as if it were lit normally,
            # so a fixable exposure is not mistaken for missed focus.
            lifted = np.clip(gray.astype(np.float32) * min(4.0, 0.42 / m["brightness"]), 0, 255).astype(np.uint8)
            m["focus"] = analyze.measure(lifted[None], 1.0, False, 10.0)["focus"]
        score, verdict, reasons = judge(m)
        if not m["blocked"]:
            reasons = compose.add_to(m, reasons, compose.measure(img))  # shown and used to pick between similar shots
        thumb = config.cache_dir("thumbs") / f"{clip_id}.jpg"
        s = 640 / max(w, h)
        cv2.imwrite(str(thumb), cv2.resize(img, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA),
                    [cv2.IMWRITE_JPEG_QUALITY, 85])
        preview = config.cache_dir("previews") / f"{clip_id}.jpg"
        cv2.imwrite(str(preview), img, [cv2.IMWRITE_JPEG_QUALITY, 90])
        with db.session() as con:
            con.execute("""UPDATE clips SET status='analyzed', score=?, verdict=?, reasons=?, metrics=?, thumb=?, proxy=?,
                           dhash=?, similar_to=NULL WHERE id=?""",
                        (score, verdict, db.dumps(reasons), db.dumps(m), str(thumb), str(preview), analyze.dhash(gray), clip_id))
        return {"id": clip_id, "score": score, "verdict": verdict}
    except Exception as e:
        with db.session() as con:
            con.execute("UPDATE clips SET status='error', error=? WHERE id=?", (str(e)[:500], clip_id))
        return {"id": clip_id, "error": str(e)}


# ---------------------------------------------------------------- editing

def clean_edit(e: dict | None) -> dict:
    out = dict(DEFAULT_EDIT)
    for k in ("exposure", "contrast", "saturation", "warmth"):
        try:
            out[k] = float(np.clip(float((e or {}).get(k, 0)), -1, 1))
        except (TypeError, ValueError):
            pass
    for k in ("auto", "bw"):
        if isinstance((e or {}).get(k), bool):
            out[k] = e[k]
    if (e or {}).get("crop") in CROPS:
        out["crop"] = e["crop"]
    return out


def _auto(f: np.ndarray) -> np.ndarray:
    """A restrained automatic fix: white balance, tonal range and local contrast, each held back."""
    means = f.reshape(-1, 3).mean(axis=0)
    gain = np.clip(means.mean() / np.maximum(means, 1e-3), 0.85, 1.18)
    f = f * (1 + 0.35 * (gain - 1))  # a third of the way to neutral: keeps sunsets warm
    luma = f @ np.array([0.114, 0.587, 0.299], np.float32)
    lo, hi = np.percentile(luma, [0.5, 99.5])
    lo, hi = min(lo, 0.08), max(hi, 0.86)  # never stretch a picture that already uses the range
    f = np.clip((f - lo) / max(hi - lo, 0.25), 0, 1)
    lab = cv2.cvtColor((f * 255).astype(np.uint8), cv2.COLOR_BGR2LAB)
    eq = cv2.createCLAHE(clipLimit=1.6, tileGridSize=(8, 8)).apply(lab[..., 0])
    lab[..., 0] = cv2.addWeighted(lab[..., 0], 0.6, eq, 0.4, 0)
    f = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR).astype(np.float32) / 255
    return _saturate(f, 1.08)


def _saturate(f: np.ndarray, k: float) -> np.ndarray:
    gray = (f @ np.array([0.114, 0.587, 0.299], np.float32))[..., None]
    return np.clip(gray + (f - gray) * k, 0, 1)


def crop_to(img: np.ndarray, crop: str) -> np.ndarray:
    ratio = CROPS.get(crop)
    if not ratio:
        return img
    h, w = img.shape[:2]
    if w / h > ratio:
        nw = round(h * ratio)
        x = (w - nw) // 2
        return img[:, x:x + nw]
    nh = round(w / ratio)
    y = (h - nh) // 2
    return img[y:y + nh]


def apply_edit(img: np.ndarray, edit: dict) -> np.ndarray:
    e = clean_edit(edit)
    f = crop_to(img, e["crop"]).astype(np.float32) / 255
    if e["auto"]:
        f = _auto(f)
    if e["exposure"]:
        f = np.clip(f * 2 ** (e["exposure"] * 1.5), 0, 1)
    if e["contrast"]:
        f = np.clip((f - 0.5) * (1 + e["contrast"] * 0.6) + 0.5, 0, 1)
    if e["warmth"]:
        f = np.clip(f * np.array([1 - 0.12 * e["warmth"], 1.0, 1 + 0.12 * e["warmth"]], np.float32), 0, 1)
    if e["bw"]:
        f = _saturate(f, 0)
    elif e["saturation"]:
        f = _saturate(f, 1 + e["saturation"] * 0.8)
    out = (f * 255 + 0.5).astype(np.uint8)
    if e["auto"]:  # light sharpening for screens
        out = cv2.addWeighted(out, 1.25, cv2.GaussianBlur(out, (0, 0), 1.2), -0.25, 0)
    return out


def _clip(clip_id: int) -> dict:
    with db.session() as con:
        c = db.row(con.execute("SELECT * FROM clips WHERE id=? AND kind='photo'", (clip_id,)).fetchone())
    if not c:
        raise ValueError("No such photo")
    return c


@functools.lru_cache(maxsize=8)
def _preview_source(path: str, mtime: float) -> np.ndarray:
    return cv2.imread(path, cv2.IMREAD_COLOR)


def preview_jpeg(clip_id: int, edit: dict | None = None) -> bytes:
    """The photo with an edit applied, at screen size, from the cached preview (fast enough for sliders)."""
    c = _clip(clip_id)
    src = c.get("proxy")
    if not src or not Path(src).exists():
        raise ValueError("This photo has no preview yet")
    img = _preview_source(src, Path(src).stat().st_mtime)
    out = apply_edit(img, edit if edit is not None else c.get("edit"))
    return cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()


def save_edit(clip_id: int, edit: dict) -> dict:
    _clip(clip_id)
    e = clean_edit(edit)
    with db.session() as con:
        con.execute("UPDATE clips SET edit=? WHERE id=?", (db.dumps(e), clip_id))
    return e


def _export_dir(c: dict) -> Path:
    root = Path(config.load()["photos_root"])
    if c.get("source_root") and root.resolve().is_relative_to(Path(c["source_root"]).resolve()):
        raise ValueError("The Photos folder is on the drive the photos came from. "
                         "Choose a folder on this PC in Settings so the drive stays untouched.")
    day = ingest.to_dt(c["recorded_at"]).astimezone()
    d = root / f"{day:%Y-%m-%d}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def export(clip_id: int, size: str = "full", words: bool = True) -> dict:
    """Write the edited photo as a new JPEG (the original is only read), with caption and hashtags."""
    c = _clip(clip_id)
    if size not in SIZES:
        raise ValueError(f"size must be one of {sorted(SIZES)}")
    if not Path(c["path"]).exists():
        raise ValueError("The original photo is not reachable. Is its drive connected?")
    edit = clean_edit(c.get("edit"))
    img = apply_edit(load(c["path"]), edit)
    if SIZES[size] and img.shape[1] > SIZES[size]:
        s = SIZES[size] / img.shape[1]
        img = cv2.resize(img, (SIZES[size], round(img.shape[0] * s)), interpolation=cv2.INTER_AREA)
    suffix = "" if size == "full" else f" {size}"
    out = ingest._free_name(_export_dir(c) / f"{Path(c['src_name']).stem}{suffix}.jpg")
    if not cv2.imwrite(str(out), img, [cv2.IMWRITE_JPEG_QUALITY, 93]):
        raise IOError(f"Could not write {out}")
    res = {"id": clip_id, "path": str(out), "width": img.shape[1], "height": img.shape[0], "size": size}
    if words:
        res.update(_words(c, out))
    with db.session() as con:
        con.execute("UPDATE clips SET exported=? WHERE id=?", (db.dumps(res), clip_id))
    return res


def _words(c: dict, out: Path) -> dict:
    from . import publish
    day = ingest.to_dt(c["recorded_at"]).astimezone()
    h = day.hour
    f = {"title": Path(c["src_name"]).stem, "date": f"{day:%B} {day.day}, {day.year}",
         "time_of_day": "morning" if 5 <= h < 12 else "afternoon" if 12 <= h < 16 else "evening" if 16 <= h < 21 else "night",
         "cameras": [c["camera"]] if c.get("camera") and "Unknown" not in c["camera"] else [],
         "aerial": "dji" in (c.get("camera") or "").lower(), "aspect": "photo", "seconds": 0, "request": None,
         "tags": publish.picture_tags([c["id"]])}
    w = publish.words({**f, "title": "Shoot · "})  # no working title for a single photo
    tags = [t for t in publish.hashtags(f) if t not in ("#filmmaking", "#videography")] + ["#photography"]
    text = out.with_suffix(".txt")
    text.write_text(f"CAPTION\n{w['caption']}\n\nHASHTAGS\n{' '.join(tags)}\n", encoding="utf-8")
    return {"caption": w["caption"], "hashtags": tags, "writer": w["writer"], "text_file": str(text)}


def export_keepers(shoot_id: int, size: str = "full", progress=lambda *a: None) -> dict:
    with db.session() as con:
        rows = db.rows(con.execute("SELECT id, src_name, verdict, user_verdict FROM clips WHERE shoot_id=? AND kind='photo' "
                                   "AND status='analyzed' ORDER BY recorded_at", (shoot_id,)))
    keep = [r for r in rows if (r["user_verdict"] or r["verdict"]) == "keep"]
    done, errors = [], []
    for i, r in enumerate(keep):
        progress(i, len(keep), f"Exporting {r['src_name']} ({i + 1} of {len(keep)})")
        try:
            done.append(export(r["id"], size, words=False)["path"])
        except Exception as e:
            errors.append(f"{r['src_name']}: {str(e)[:100]}")
    progress(len(keep), len(keep), f"Exported {len(done)} photos")
    return {"exported": len(done), "errors": errors, "folder": str(Path(done[0]).parent) if done else None}
