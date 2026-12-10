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
SIZES = {"full": None, "instagram": 1080, "web": 2048, "small": 1280}
DEFAULT_EDIT = {"auto": True, "exposure": 0.0, "contrast": 0.0, "saturation": 0.0, "warmth": 0.0,
                "bw": False, "crop": "original", "straighten": 0.0, "denoise": 0.0, "grade": "none", "grade_amount": 0.8}
# Colour grades, by mood or by setting. Each is a few plain moves: exposure, warmth, an S-curve for contrast, colour
# pushed into the shadows and into the highlights, saturation, faded blacks and a vignette. Tints are blue, green, red.
GRADES = {
    "natural": {"name": "Natural", "for": "mood", "about": "True to life with a little more depth: a touch of contrast and colour.",
                "p": {"con": 0.15, "sat": 1.06}},
    "moody": {"name": "Moody", "for": "mood", "about": "Deep shadows, muted colour and a cool tone, darker at the edges.",
              "p": {"exp": -0.12, "con": 0.32, "sat": 0.72, "warm": -0.15, "sh": (0.04, 0.01, -0.01), "vig": 0.35}},
    "cinematic": {"name": "Teal & orange", "for": "mood", "about": "The film look: teal in the shadows, warm skin and highlights.",
                  "p": {"con": 0.22, "sat": 1.05, "sh": (0.06, 0.03, -0.03), "hi": (-0.04, 0.01, 0.05), "vig": 0.2}},
    "film": {"name": "Film fade", "for": "mood", "about": "Lifted blacks, soft contrast and gentle warmth, like a print.",
             "p": {"con": -0.12, "sat": 0.85, "warm": 0.1, "fade": 0.08, "hi": (-0.01, 0.0, 0.02)}},
    "vintage": {"name": "Warm vintage", "for": "mood", "about": "Faded, warm and a little yellow, with soft edges.",
                "p": {"sat": 0.8, "warm": 0.3, "fade": 0.06, "sh": (-0.02, 0.02, 0.04), "vig": 0.25}},
    "bright": {"name": "Bright & airy", "for": "mood", "about": "Light and clean: lifted shadows, soft contrast, pastel colour.",
               "p": {"exp": 0.15, "con": -0.12, "sat": 0.9, "fade": 0.04, "warm": 0.05}},
    "bw": {"name": "Black & white", "for": "mood", "about": "Rich monochrome with deep blacks and bright whites.",
           "p": {"bw": True, "con": 0.35}},
    "golden": {"name": "Golden hour", "for": "setting", "about": "Warm, glowing light for sunrise and sunset.",
               "p": {"con": 0.1, "sat": 1.1, "warm": 0.35, "sh": (0.0, 0.01, 0.03), "hi": (-0.03, 0.02, 0.06)}},
    "alpine": {"name": "Crisp alpine", "for": "setting", "about": "Mountains and snow: clear cool air, crisp blues and whites.",
               "p": {"con": 0.2, "sat": 1.12, "warm": -0.2, "hi": (0.02, 0.0, -0.01)}},
    "coastal": {"name": "Coastal", "for": "setting", "about": "Beaches and sea: bright, airy, aqua water.",
                "p": {"exp": 0.08, "con": 0.05, "sat": 1.08, "warm": -0.05, "fade": 0.03, "sh": (0.03, 0.03, -0.01)}},
    "forest": {"name": "Forest", "for": "setting", "about": "Woods and trails: deep greens and earthy shadows.",
               "p": {"con": 0.18, "warm": 0.05, "sh": (-0.01, 0.03, 0.01), "vig": 0.2}},
    "desert": {"name": "Desert", "for": "setting", "about": "Sand and canyons: warm terracotta under a dusty sky.",
               "p": {"con": 0.12, "sat": 1.05, "warm": 0.3, "fade": 0.03, "hi": (-0.02, 0.01, 0.03)}},
    "night": {"name": "Night city", "for": "setting", "about": "City lights: cool blue shadows and colour that pops.",
              "p": {"con": 0.25, "sat": 1.15, "warm": -0.1, "sh": (0.07, 0.02, -0.02)}},
}
GRAIN_OK = 1.6       # noise_level() above this is grain you can see at full size
STOCK_MIN_MP = 4.0  # the smallest picture the large stock libraries take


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


DAMAGED = "Damaged file: the picture is cut short, so part of it is missing"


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
        if Path(c["path"]).suffix.lower() in (".jpg", ".jpeg") and media.jpeg_cut_short(c["path"]):
            # what could be read was scored, but part of the picture is not in the file
            m["damaged"] = True
            score, verdict = min(score, 20), "reject"
            reasons = [DAMAGED] + [r for r in reasons if r != DAMAGED][:2]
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
    for k, top in (("straighten", 10.0), ("denoise", 1.0)):
        try:
            out[k] = round(float(np.clip(float((e or {}).get(k, 0)), -top if k == "straighten" else 0, top)), 2)
        except (TypeError, ValueError):
            pass
    for k in ("auto", "bw"):
        if isinstance((e or {}).get(k), bool):
            out[k] = e[k]
    if (e or {}).get("crop") in CROPS:
        out["crop"] = e["crop"]
    if (e or {}).get("grade") in GRADES:
        out["grade"] = e["grade"]
    try:
        out["grade_amount"] = round(float(np.clip(float((e or {}).get("grade_amount", 0.8)), 0, 1)), 2)
    except (TypeError, ValueError):
        pass
    return out


def _grade(f: np.ndarray, key: str, k: float) -> np.ndarray:
    """One of GRADES on a picture (0..1, blue-green-red), at strength k (0..1)."""
    p = GRADES[key]["p"]
    o = f.copy()
    if p.get("exp"):
        o = o * 2 ** p["exp"]
    if p.get("warm"):
        o = o * np.array([1 - 0.1 * p["warm"], 1.0, 1 + 0.1 * p["warm"]], np.float32)
    o = np.clip(o, 0, 1)
    if p.get("con"):
        s = 0.5 - 0.5 * np.cos(np.pi * o)          # an S-curve that keeps black and white where they are
        o = np.clip(o + p["con"] * 1.5 * (s - o), 0, 1)
    luma = (o @ np.array([0.114, 0.587, 0.299], np.float32))[..., None]
    if p.get("sh"):
        o = o + (1 - luma) ** 2 * np.array(p["sh"], np.float32)
    if p.get("hi"):
        o = o + luma ** 2 * np.array(p["hi"], np.float32)
    o = _saturate(np.clip(o, 0, 1), 0 if p.get("bw") else p.get("sat", 1.0))
    if p.get("fade"):
        o = p["fade"] + o * (1 - p["fade"])
    if p.get("vig"):
        h, w = o.shape[:2]
        y, x = np.ogrid[:h, :w]
        r = ((x - w / 2) / (w / 2)) ** 2 + ((y - h / 2) / (h / 2)) ** 2
        o = o * (1 - p["vig"] * np.clip((r - 0.35) / 1.65, 0, 1))[..., None].astype(np.float32)
    return np.clip(f + (o - f) * k, 0, 1)


def grades() -> list[dict]:
    return [{"key": k, "name": g["name"], "for": g["for"], "about": g["about"]} for k, g in GRADES.items()]


def _auto(f: np.ndarray) -> np.ndarray:
    """A restrained automatic fix: white balance, tonal range and local contrast, each held back."""
    means = f.reshape(-1, 3).mean(axis=0)
    gain = np.clip(means.mean() / np.maximum(means, 1e-3), 0.85, 1.18)
    f = f * (1 + 0.35 * (gain - 1))  # a third of the way to neutral: keeps sunsets warm
    luma = f @ np.array([0.114, 0.587, 0.299], np.float32)
    lo, hi = np.percentile(luma, [0.5, 99.9])
    lo, hi = min(lo, 0.08), max(hi, 0.86)  # never stretch a picture that already uses the range
    f = np.maximum((f - lo) / max(hi - lo, 0.25), 0)
    f = np.where(f > 0.88, 0.88 + 0.12 * np.tanh((f - 0.88) / 0.12), f)  # roll bright areas off; never clip them flat
    lab = cv2.cvtColor((f * 255).astype(np.uint8), cv2.COLOR_BGR2LAB)
    eq = cv2.createCLAHE(clipLimit=1.6, tileGridSize=(8, 8)).apply(lab[..., 0])
    lab[..., 0] = cv2.addWeighted(lab[..., 0], 0.7, eq, 0.3, 0)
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


def straighten(img: np.ndarray, deg: float) -> np.ndarray:
    """Turn the picture by `deg` (counter-clockwise) and trim it to the largest upright frame with no empty corners."""
    if abs(deg) < 0.05:
        return img
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), deg, 1.0)
    turned = cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
    a = abs(np.radians(deg))
    sin, cos = np.sin(a), np.cos(a)
    long, short = max(w, h), min(w, h)
    if short <= 2 * sin * cos * long or abs(sin - cos) < 1e-9:
        x = 0.5 * short
        nw, nh = (x / sin, x / cos) if w >= h else (x / cos, x / sin)
    else:
        c2 = cos * cos - sin * sin
        nw, nh = (w * cos - h * sin) / c2, (h * cos - w * sin) / c2
    nw, nh = max(2, int(nw) - 2), max(2, int(nh) - 2)
    x, y = (w - nw) // 2, (h - nh) // 2
    return turned[y:y + nh, x:x + nw]


def noise_level(bgr: np.ndarray) -> float:
    """Grain, in brightness steps (0-255), measured in the flattest parts of the picture: sky, walls, water.
    Detail and texture are busy everywhere, grain shows where nothing else is going on."""
    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    k = np.float32([[1, -2, 1], [-2, 4, -2], [1, -2, 1]])
    r = cv2.filter2D(g, cv2.CV_32F, k) / 6
    n = 16
    h, w = (g.shape[0] // n) * n, (g.shape[1] // n) * n
    if h < 4 * n or w < 4 * n:
        return 0.0
    blocks = lambda a: a[:h, :w].reshape(h // n, n, w // n, n).swapaxes(1, 2).reshape(-1, n * n)
    mean, sd = blocks(g).mean(axis=1), blocks(r).std(axis=1)
    ok = (mean > 20) & (mean < 235)  # pure black and blown white carry no grain to measure
    return float(np.percentile(sd[ok], 10)) if ok.sum() >= 8 else 0.0


def apply_edit(img: np.ndarray, edit: dict) -> np.ndarray:
    e = clean_edit(edit)
    img = crop_to(straighten(img, e["straighten"]), e["crop"])
    if e["denoise"] > 0:  # before any brightening, which would lift the grain with the picture
        k = 2 + 7 * e["denoise"]
        img = cv2.fastNlMeansDenoisingColored(img, None, k, k, 5, 11)
    f = img.astype(np.float32) / 255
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
    if e["grade"] in GRADES and e["grade_amount"] > 0:
        f = _grade(f, e["grade"], e["grade_amount"])
    out = (f * 255 + 0.5).astype(np.uint8)
    if e["auto"]:  # light sharpening for screens
        out = cv2.addWeighted(out, 1.18, cv2.GaussianBlur(out, (0, 0), 1.2), -0.18, 0)
    return out


# ---------------------------------------------------------------- automatic touch-up

def _settled(c: dict) -> np.ndarray:
    src = c.get("proxy")
    if not src or not Path(src).exists():
        raise ValueError("This photo has no preview yet")
    return _preview_source(src, Path(src).stat().st_mtime)


def suggest(c: dict) -> tuple[dict, list[dict]]:
    """The edit a careful retoucher would start from, and what each part of it does. Reads the preview only."""
    img = _settled(c)
    m = c.get("metrics") or {}
    e = clean_edit({**(c.get("edit") or {}), "auto": True, "exposure": 0, "contrast": 0, "saturation": 0, "warmth": 0,
                    "bw": False, "straighten": 0, "denoise": 0})
    did = [{"key": "auto", "title": "White balance, tonal range and local contrast",
            "about": "Colour casts are pulled a third of the way to neutral (so a sunset stays warm), the darkest and brightest "
                     "parts are stretched to use the full range without clipping the highlights, and mid-tone contrast "
                     "gets a small lift. This is the Auto enhance switch."}]
    tilt = m.get("tilt")
    if isinstance(tilt, (int, float)) and compose.TILT_OK < abs(tilt) <= compose.TILT_MAX:
        e["straighten"] = round(float(tilt), 1)
        did.append({"key": "straighten", "title": f"Horizon levelled by {abs(tilt):.1f}°",
                    "about": f"The horizon ran {abs(tilt):.1f}° low on the {'right' if tilt > 0 else 'left'}. The picture was turned to level "
                             "it and trimmed to the largest frame with no empty corners, so it is slightly smaller. "
                             "This is the Straighten slider."})
    grain = noise_level(img)
    iso = (c.get("meta") or {}).get("iso")
    if grain > GRAIN_OK or (isinstance(iso, int) and iso >= 3200):
        e["denoise"] = round(float(np.clip((grain - 0.8) / 6, 0.25, 1.0)), 2)
        did.append({"key": "denoise", "title": f"Grain reduced{f' (shot at ISO {iso})' if isinstance(iso, int) and iso >= 800 else ''}",
                    "about": "Speckle was measured in the flat parts of the picture (sky, walls, water) and smoothed, before any "
                             "brightening so the grain is not lifted with it. Too much softens fine detail: this is the "
                             "Reduce grain slider."})
    f = _auto(crop_to(straighten(img, e["straighten"]), e["crop"]).astype(np.float32) / 255)
    luma = f @ np.array([0.114, 0.587, 0.299], np.float32)
    mid, bright = float(np.median(luma)), float(np.percentile(luma, 97))
    # dark all over with room on top: underexposed. Night scenes and low-key pictures with bright parts are meant
    # to be dark, and bright high-key pictures are meant to be bright, so those are left as they were shot.
    if 0.12 <= mid < 0.30 and bright < 0.70:
        gain = min(0.38 / mid, 0.90 / max(bright, 0.05))
        e["exposure"] = round(float(np.clip(np.log2(gain) / 1.5, 0, 0.6)), 2)
        if e["exposure"] >= 0.05:
            did.append({"key": "exposure", "title": "Brightened",
                        "about": "The picture was dark all over with room left in the highlights, so it was underexposed rather "
                                 "than meant to be dark. It was lifted only as far as the brightest parts allow. This is the "
                                 "Exposure slider."})
    did.append({"key": "sharpen", "title": "Light sharpening",
                "about": "Edges get a small amount of sharpening for the final size. It comes with Auto enhance; it cannot "
                         "fix a picture that is out of focus."})
    return e, did


def stock_report(c: dict, edit: dict | None = None) -> dict:
    """What a stock library's technical review looks at, checked on the edited picture. A checklist, not a promise:
    each library has its own reviewers, and releases and trademarks are yours to judge."""
    e = clean_edit(edit if edit is not None else c.get("edit"))
    m = c.get("metrics") or {}
    out = apply_edit(_settled(c), e)
    h0, w0 = (c.get("height") or 0), (c.get("width") or 0)
    if (m.get("meta") or c.get("meta") or {}).get("orientation") in (5, 6, 7, 8):
        h0, w0 = w0, h0
    k = max(w0, h0) / max(_settled(c).shape[:2]) if w0 and h0 else 1.0
    w, h = round(out.shape[1] * k), round(out.shape[0] * k)
    mp = w * h / 1e6
    lum = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY)
    blown, crushed = float((lum >= 252).mean()), float((lum <= 3).mean())
    grain = noise_level(out)
    checks = [
        {"name": "Size", "ok": mp >= STOCK_MIN_MP,
         "note": f"{w} × {h} ({mp:.1f} megapixels). Most libraries ask for at least {STOCK_MIN_MP:g}."},
        {"name": "Focus", "ok": m.get("focus", 0) >= 55,
         "note": "Sharp where it counts" if m.get("focus", 0) >= 55 else "Soft at full size. Reviewers reject for this; sharpening will not rescue it."},
        {"name": "Exposure", "ok": blown < 0.03 and crushed < 0.05,
         "note": "Highlights and shadows hold detail" if blown < 0.03 and crushed < 0.05 else
                 f"{'Highlights are blown out' if blown >= 0.03 else 'Shadows are solid black'} over part of the frame"},
        {"name": "Grain", "ok": grain < GRAIN_OK + 0.4,
         "note": "Clean" if grain < GRAIN_OK + 0.4 else "Visible grain. Add more grain reduction, or expect a noise rejection."},
    ]
    if isinstance(m.get("tilt"), (int, float)):
        level = abs(m["tilt"] - e["straighten"]) <= compose.TILT_OK
        checks.append({"name": "Horizon", "ok": level, "note": "Level" if level else f"Tilts {abs(m['tilt'] - e['straighten']):.1f}°"})
    checks += [
        {"name": "File", "ok": True, "note": "Exported as a full-size, high-quality sRGB JPEG with a caption and keywords beside it"},
        {"name": "People", "ok": None, "note": "Anyone recognizable needs a signed model release, or the photo is editorial only. This app cannot check that."},
        {"name": "Logos and property", "ok": None, "note": "Brand names, logos, artwork, licence plates and private buildings must be removed or released. Check by eye."},
    ]
    return {"checks": checks, "ready": all(x["ok"] is not False for x in checks), "width": w, "height": h}


def touch_up(clip_id: int, save: bool = True) -> dict:
    """Work out the automatic touch-up for one photo and (unless save is off) keep it as the photo's edit."""
    c = _clip(clip_id)
    if c.get("status") != "analyzed":
        raise ValueError("This photo has not been analyzed yet")
    e, did = suggest(c)
    if save:
        _keep_edit(clip_id, e)
    return {"id": clip_id, "edit": e, "changes": did, "stock": stock_report(c, e)}


def _keep_edit(clip_id: int, e: dict) -> None:
    """Save an edit on a photo and on the other file of its RAW + JPEG pair."""
    from . import series
    with db.session() as con:
        for cid in series.with_twins([clip_id]):
            con.execute("UPDATE clips SET edit=? WHERE id=?", (db.dumps(e), cid))


def touch_up_keepers(shoot_id: int | None = None, progress=lambda *a: None) -> dict:
    """Touch up every kept photo you have not edited yourself. Your own edits are left alone."""
    w, a = ("AND shoot_id=?", (shoot_id,)) if shoot_id else ("", ())
    with db.session() as con:
        rows = db.rows(con.execute(f"SELECT id, src_name, verdict, user_verdict, edit FROM clips WHERE kind='photo' "
                                   f"AND status='analyzed' {w} ORDER BY recorded_at", a))
    keep = [r for r in rows if (r["user_verdict"] or r["verdict"]) == "keep"]
    todo = [r for r in keep if not r["edit"] or clean_edit(r["edit"]) == DEFAULT_EDIT]
    done, ready, errors = 0, 0, []
    for i, r in enumerate(todo):
        progress(i, len(todo), f"Touching up {r['src_name']} ({i + 1} of {len(todo)})")
        try:
            ready += touch_up(r["id"])["stock"]["ready"]
            done += 1
        except Exception as e:
            errors.append(f"{r['src_name']}: {str(e)[:100]}")
    progress(len(todo), len(todo), f"Touched up {done} photos")
    return {"touched": done, "ready": ready, "left_alone": len(keep) - len(todo), "errors": errors}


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
    _keep_edit(clip_id, e)
    return e


CHANGE_SIDE = 900
CHANGE_FULL = 22.0     # a change this large (in Lab units) shows at full strength


def changes(clip_id: int, edit: dict | None = None) -> tuple[bytes, dict]:
    """Where an edit changed the picture: a dimmed black-and-white copy of the result with the changes painted
    over it, orange where it was brightened, blue where it was darkened and violet where only the colour moved.
    With it, how much of the picture each covers."""
    c = _clip(clip_id)
    src = c.get("proxy")
    if not src or not Path(src).exists():
        raise ValueError("This photo has no preview yet")
    img = _preview_source(src, Path(src).stat().st_mtime)
    s = CHANGE_SIDE / max(img.shape[:2])
    if s < 1:
        img = cv2.resize(img, (round(img.shape[1] * s), round(img.shape[0] * s)), interpolation=cv2.INTER_AREA)
    e = clean_edit(edit if edit is not None else c.get("edit"))
    before = crop_to(straighten(img, e["straighten"]), e["crop"])
    after = apply_edit(img, e)
    if after.shape != before.shape:
        after = cv2.resize(after, (before.shape[1], before.shape[0]))
    la, lb = (cv2.cvtColor(x, cv2.COLOR_BGR2LAB).astype(np.float32) for x in (after, before))
    la[..., 0] *= 100 / 255
    lb[..., 0] *= 100 / 255
    dl = cv2.GaussianBlur(la[..., 0] - lb[..., 0], (0, 0), 3)
    dc = cv2.GaussianBlur(np.hypot(la[..., 1] - lb[..., 1], la[..., 2] - lb[..., 2]), (0, 0), 3)
    gray = cv2.cvtColor(cv2.cvtColor(after, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR).astype(np.float32) * 0.38
    up = np.clip(dl / CHANGE_FULL, 0, 1)[..., None]
    down = np.clip(-dl / CHANGE_FULL, 0, 1)[..., None]
    hue = np.clip((dc - np.abs(dl)) / CHANGE_FULL, 0, 1)[..., None]
    out = gray
    for amt, col in ((hue, (239, 135, 152)), (down, (237, 140, 51)), (up, (36, 102, 231))):   # violet, blue, orange (BGR)
        out = out * (1 - 0.85 * amt) + np.array(col, np.float32) * 0.85 * amt
    seen = 4.0   # smaller changes than this are not counted
    n = dl.size
    summary = {"brighter": round(float((dl > seen).sum()) / n, 3), "darker": round(float((dl < -seen).sum()) / n, 3),
               "colour": round(float(((dc > seen) & (np.abs(dl) <= seen)).sum()) / n, 3),
               "untouched": round(float(((np.abs(dl) <= seen) & (dc <= seen)).sum()) / n, 3),
               "cropped": before.shape[:2] != img.shape[:2]}
    return cv2.imencode(".jpg", out.astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 86])[1].tobytes(), summary


def touchup_list(shoot_id: int | None = None, limit: int = 300) -> list[dict]:
    """Photos worth a touch-up, best first: good or kept photos you have not edited, with something to fix
    (a tilted horizon, dark, clipped highlights, grain at high ISO, a colour cast it cannot measure is left out)."""
    from . import series
    w, a = ("AND shoot_id=?", (shoot_id,)) if shoot_id else ("", ())
    with db.session() as con:
        rows = db.rows(con.execute(f"SELECT id, path, src_name, camera, recorded_at, score, verdict, user_verdict, metrics, meta, "
                                   f"edit, thumb, set_id, shoot_id FROM clips WHERE kind='photo' AND status='analyzed' "
                                   f"AND trashed_at IS NULL {w}", a))
    pair = series.twins(rows)
    out = []
    for r in rows:
        if r["id"] in pair and series.fmt(r["path"]) == "raw":
            continue   # a pair is listed once
        if (r["user_verdict"] or r["verdict"]) == "reject" or (r["set_id"] and r["set_id"] != r["id"]):
            continue
        if r["edit"] and clean_edit(r["edit"]) != DEFAULT_EDIT:
            continue   # already edited
        m, iso = r["metrics"] or {}, (r["meta"] or {}).get("iso")
        why = []
        tilt = m.get("tilt")
        if isinstance(tilt, (int, float)) and compose.TILT_OK < abs(tilt) <= compose.TILT_MAX:
            why.append(f"Horizon {abs(tilt):.1f}° off level")
        if (m.get("brightness") or 0.5) < 0.3 and (m.get("light") or 100) < 75:
            why.append("Dark: can be brightened")
        elif (m.get("clipped_highlights") or 0) > 0.03:
            why.append("Bright parts are close to white")
        elif (m.get("light") or 100) < 70:
            why.append("Flat or uneven light")
        if isinstance(iso, int) and iso >= 3200:
            why.append(f"Grain from ISO {iso}")
        if why:
            out.append({"id": r["id"], "name": r["src_name"], "camera": r["camera"], "at": r["recorded_at"],
                        "score": r["score"], "keeper": (r["user_verdict"] or r["verdict"]) == "keep", "why": why,
                        "thumb": bool(r["thumb"]), "twin": pair.get(r["id"]), "shoot_id": r["shoot_id"],
                        "device": media.device_kind(r["camera"])})
    out.sort(key=lambda x: (not x["keeper"], -(x["score"] or 0)))
    return out[:limit]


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
    img = _finished(c, size)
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


def _finished(c: dict, size: str) -> np.ndarray:
    """The photo with its edits, at an export size. `small` fits the long edge, the others the width."""
    img = apply_edit(load(c["path"]), clean_edit(c.get("edit")))
    edge = max(img.shape[:2]) if size == "small" else img.shape[1]
    if SIZES[size] and edge > SIZES[size]:
        s = SIZES[size] / edge
        img = cv2.resize(img, (round(img.shape[1] * s), round(img.shape[0] * s)), interpolation=cv2.INTER_AREA)
    return img


WHICH = {"all": "All photos", "keepers": "Keepers", "picks": "Best of each set", "top": "Standouts"}
MANIFEST = ("file", "original_name", "original_path", "taken", "camera", "shoot", "genre", "place", "people", "verdict",
            "sharpness_light", "looks", "composition", "interest", "standout", "set", "best_of_set", "set_size",
            "lat", "lon", "width", "height", "notes")
FOR_AI = """These photos were exported from intelscraperstudio to be looked at by an AI model or another tool.

manifest.csv and manifest.json list every picture in this folder, one row each:
  file              the picture in this folder
  original_name     the name of the file it was made from; original_path is where that file is
  taken             when it was taken (UTC)
  genre, place      what the app sorted it as, and the park or site it was taken in, when known
  people            0-1, how sure the app is that there are people in it
  verdict           keep, review or reject: the app's call, or yours where you changed it
  sharpness_light   0-100, focus and exposure
  looks             0-100, how pleasing the picture looks overall
  composition       0-100, framing: level horizon, placement of the subject, clean edges
  interest          0-100, how interesting the subject looks
  standout          0-100, the three above together
  set, best_of_set  pictures with the same set number are near-duplicates; best_of_set marks the one the app picked
  notes             the app's reasons in words

All the scores are estimates from small models that run on a PC. Treat them as a first sort, not as the answer.
"""


def choose(rows: list[dict], which: str, top: int = 50) -> list[dict]:
    """Which of the photos in view an export takes."""
    from . import sorting
    if which not in WHICH:
        raise ValueError(f"which must be one of {sorted(WHICH)}")
    final = lambda r: r.get("user_verdict") or r.get("verdict")  # noqa: E731
    pick = lambda r: r.get("set_id") is None or r["set_id"] == r["id"]  # noqa: E731
    rows = [r for r in rows if r.get("status") == "analyzed" and not r.get("trashed_at")]
    if which == "keepers":
        return [r for r in rows if final(r) == "keep"]
    if which == "picks":
        return [r for r in rows if pick(r) and final(r) != "reject"]
    if which == "top":
        best = sorted((r for r in rows if pick(r) and final(r) != "reject"), key=sorting.standout, reverse=True)
        return sorted(best[:max(1, int(top))], key=lambda r: r["recorded_at"] or "")
    return rows


def export_selection(rows: list[dict], which: str = "keepers", size: str = "web", top: int = 50, label: str = "",
                     progress=lambda *a: None) -> dict:
    """Copies of a selection of photos, with their edits, in one new folder with a list of what the app knows about each.
    Made for handing a batch to another tool or a stronger AI model. Originals are only read."""
    import csv
    import json
    from datetime import datetime

    from . import sorting
    if size not in SIZES:
        raise ValueError(f"size must be one of {sorted(SIZES)}")
    chosen = choose(rows, which, top)
    if not chosen:
        raise ValueError("No photos match that choice")
    root = Path(config.load()["photos_root"])
    for r in chosen:
        if r.get("source_root") and root.resolve().is_relative_to(Path(r["source_root"]).resolve()):
            raise ValueError("The Photos folder is on the drive the photos came from. "
                             "Choose a folder on this PC in Settings so the drive stays untouched.")
    name = " ".join(x for x in (f"{datetime.now():%Y-%m-%d %H%M}", WHICH[which].lower(), label) if x)
    out = ingest._free_name(root / "Sets" / "".join(ch for ch in name if ch not in '<>:"/\\|?*').strip()[:90])
    out.mkdir(parents=True, exist_ok=True)
    with db.session() as con:
        shoots = dict(con.execute("SELECT id, name FROM shoots").fetchall())
        sizes = dict(con.execute("SELECT set_id, COUNT(*) FROM clips WHERE set_id IS NOT NULL GROUP BY set_id").fetchall())
    listed, errors = [], []
    for i, r in enumerate(chosen):
        progress(i, len(chosen), f"Exporting {r['src_name']} ({i + 1} of {len(chosen)})")
        try:
            if not Path(r["path"]).exists():
                raise ValueError("the original is not reachable (is its drive connected?)")
            img = _finished(r, size)
            f = ingest._free_name(out / f"{Path(r['src_name']).stem}.jpg")
            if not cv2.imwrite(str(f), img, [cv2.IMWRITE_JPEG_QUALITY, 93 if size == "full" else 88]):
                raise IOError("could not write the file")
        except Exception as e:
            errors.append(f"{r['src_name']}: {str(e)[:100]}")
            continue
        m = r.get("metrics") or {}
        listed.append({
            "file": f.name, "original_name": r["src_name"], "original_path": r["path"], "taken": r["recorded_at"],
            "camera": r.get("camera"), "shoot": shoots.get(r.get("shoot_id")),
            "genre": r.get("user_genre") or r.get("genre"), "place": r.get("place"), "people": m.get("people"),
            "verdict": r.get("user_verdict") or r.get("verdict"), "sharpness_light": r.get("score"), "looks": r.get("aesthetic"),
            "composition": m.get("composition"), "interest": m.get("interest"), "standout": sorting.standout(r),
            "set": r.get("set_id"), "best_of_set": bool(r.get("set_id")) and r["set_id"] == r["id"],
            "set_size": sizes.get(r.get("set_id"), 1) if r.get("set_id") else 1,
            "lat": r.get("lat"), "lon": r.get("lon"), "width": img.shape[1], "height": img.shape[0],
            "notes": "; ".join(r.get("reasons") or [])})
    if not listed:
        raise ValueError("None of the photos could be exported. " + "; ".join(errors[:3]))
    with open(out / "manifest.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=MANIFEST)
        w.writeheader()
        w.writerows(listed)
    (out / "manifest.json").write_text(json.dumps(listed, indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "About these files.txt").write_text(FOR_AI, encoding="utf-8")
    progress(len(chosen), len(chosen), f"Exported {len(listed)} photos")
    return {"exported": len(listed), "errors": errors, "folder": str(out), "which": which, "size": size}


def _words(c: dict, out: Path) -> dict:
    from . import publish
    day = ingest.to_dt(c["recorded_at"]).astimezone()
    h = day.hour
    f = {"title": Path(c["src_name"]).stem, "date": f"{day:%B} {day.day}, {day.year}",
         "time_of_day": "morning" if 5 <= h < 12 else "afternoon" if 12 <= h < 16 else "evening" if 16 <= h < 21 else "night",
         "cameras": [c["camera"]] if c.get("camera") and "Unknown" not in c["camera"] else [],
         "aerial": media.is_drone(c.get("camera")), "aspect": "photo", "seconds": 0, "request": None,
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


ALBUM_GAP_HOURS = 8.0     # a break this long between photos starts a new album
ALBUM_KM = 60.0           # ...and so does moving this far from where the album began
ALBUM_MIN = 3
ALBUM_PICKS = 40


def albums(within: int | None = None) -> list[dict]:
    """The library's photos gathered into albums by when and where they were taken, newest first.

    Photos belong together while they follow one another within eight hours and stay within 60 km of where the
    album began. Each album carries its picks: no rejected photo, one photo from each set of near-duplicates
    (the best one), at most forty, the best-scored first when there are more. The picks are what a video of the
    album is made of."""
    import math
    from collections import Counter

    from . import find, ingest, story
    within = find.read_borrow(within)
    clips = find._all()
    pos = find.positions(clips, within)
    photos = sorted((c for c in clips if c["kind"] == "photo" and c.get("recorded_at")), key=lambda c: ingest.to_dt(c["recorded_at"]).timestamp())
    groups: list[list[dict]] = []
    anchor = None
    last_t = None
    for c in photos:
        t = ingest.to_dt(c["recorded_at"]).timestamp()
        at = pos.get(c["id"])
        far = False
        if anchor and at:
            far = 111.2 * math.hypot(at[0] - anchor[0], (at[1] - anchor[1]) * math.cos(math.radians(at[0]))) > ALBUM_KM
        if not groups or t - last_t > ALBUM_GAP_HOURS * 3600 or far:
            groups.append([])
            anchor = None
        groups[-1].append(c)
        anchor = anchor or (at and (at[0], at[1]))
        last_t = t
    out = []
    for g in groups:
        if len(g) < ALBUM_MIN:
            continue
        good = [c for c in g if story._usable(c) and (c.get("set_id") is None or c["set_id"] == c["id"])]
        picks = sorted(sorted(good, key=lambda c: -(c.get("score") or 0))[:ALBUM_PICKS], key=lambda c: ingest.to_dt(c["recorded_at"]).timestamp())
        a, b = ingest.to_dt(g[0]["recorded_at"]).astimezone(), ingest.to_dt(g[-1]["recorded_at"]).astimezone()
        days = f"{a:%B} {a.day}, {a.year}" if a.date() == b.date() else (
            f"{a:%B} {a.day}–{b.day}, {a.year}" if (a.year, a.month) == (b.year, b.month) else f"{a:%b} {a.day} – {b:%b} {b.day}, {b.year}")
        parks = Counter(c["place"] for c in g if c.get("place"))
        where = parks.most_common(1)[0][0] if parks else None
        if not where:
            spots = [pos[c["id"]] for c in g if c["id"] in pos]
            if spots:
                where = find.nearest_city(sum(x[0] for x in spots) / len(spots), sum(x[1] for x in spots) / len(spots))
        cover = max(picks or g, key=lambda c: c.get("score") or 0)
        out.append({"id": g[0]["id"], "title": f"{where} · {days}" if where else days, "where": where, "in_park": bool(parks),
                    "start": g[0]["recorded_at"], "end": g[-1]["recorded_at"], "count": len(g), "picks": [c["id"] for c in picks],
                    "cover": cover["id"], "similar_left_out": sum(1 for c in g if c.get("set_id") not in (None, c["id"]) or c.get("similar_to")),
                    "rejected": sum(1 for c in g if story._final(c) == "reject")})
    return out[::-1]

