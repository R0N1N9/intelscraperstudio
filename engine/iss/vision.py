"""Content search: find clips by what is in the picture ("sunset", "the dog", "waves").

Runs entirely on this PC with a small open model (CLIP ViT-B/32, MIT licence, about 155 MB,
downloaded once). Each clip is represented by the thumbnail the analyzer already made, so
searching never decodes footage again. Nothing is sent anywhere.
"""
from __future__ import annotations

import functools
import hashlib
import os
import urllib.request
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from . import config, db

REPO = "Xenova/clip-vit-base-patch32"
REVISION = "6b7c523703ae26e39be4b03774966f8571c7f523"
# name -> (path in the repo, sha256 or None)
FILES = {
    "vision.onnx": ("onnx/vision_model_quantized.onnx", "583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299"),
    "text.onnx": ("onnx/text_model_quantized.onnx", "73baab855d406190da9faa498cfedf65f15cf309f4cc7385b7b032e6d08e5c3a"),
    "tokenizer.json": ("tokenizer.json", None),
}
DOWNLOAD_MB = 155
MEAN = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)
READABLE = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}

Progress = Callable[[int, int, str], None]


def model_dir() -> Path:
    return config.app_dir() / "models" / "clip-vit-b32"


def _packages() -> bool:
    try:
        import onnxruntime  # noqa: F401
        import tokenizers  # noqa: F401
        return True
    except ImportError:
        return False


def status() -> dict:
    model = all((model_dir() / n).exists() for n in FILES)
    import sys
    supported = (3, 11) <= sys.version_info[:2] <= (3, 14)
    why = None
    if not _packages():
        why = ("Content search needs its packages: run the launcher again." if supported else
               f"Content search isn't available for Python {sys.version_info[0]}.{sys.version_info[1]} yet "
               "(it needs Python 3.11 to 3.14). Everything else works.")
    return {"ready": model and _packages(), "model": model, "packages": _packages(), "download_mb": DOWNLOAD_MB,
            "why": why}


def ready() -> bool:
    return status()["ready"]


def download(progress: Progress = lambda *a: None) -> dict:
    """Fetch the model files once. Each large file is checked against its published hash."""
    d = model_dir()
    d.mkdir(parents=True, exist_ok=True)
    for i, (name, (path, sha)) in enumerate(FILES.items()):
        dest = d / name
        if dest.exists():
            continue
        progress(i, len(FILES), f"Downloading the image model ({i + 1} of {len(FILES)})")
        tmp = dest.with_name(name + ".part")
        h = hashlib.sha256()
        with urllib.request.urlopen(f"https://huggingface.co/{REPO}/resolve/{REVISION}/{path}", timeout=60) as r, \
                open(tmp, "wb") as f:
            while chunk := r.read(1 << 20):
                h.update(chunk)
                f.write(chunk)
        if sha and h.hexdigest() != sha:
            tmp.unlink(missing_ok=True)
            raise IOError(f"{name} did not match its published checksum. Nothing was installed; try again.")
        os.replace(tmp, dest)
    _models.cache_clear()
    progress(len(FILES), len(FILES), "Content search is ready")
    return status()


@functools.lru_cache(maxsize=1)
def _models():
    import onnxruntime as ort
    from tokenizers import Tokenizer
    d = model_dir()
    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    vis = ort.InferenceSession(str(d / "vision.onnx"), opts, providers=["CPUExecutionProvider"])
    txt = ort.InferenceSession(str(d / "text.onnx"), opts, providers=["CPUExecutionProvider"])
    tok = Tokenizer.from_file(str(d / "tokenizer.json"))
    tok.no_padding()
    tok.enable_truncation(max_length=77)
    return vis, txt, tok


def _unit(v: np.ndarray) -> np.ndarray:
    return v / max(float(np.linalg.norm(v)), 1e-9)


def embed_image(path: str | Path) -> np.ndarray | None:
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if img is None:
        return None
    h, w = img.shape[:2]
    s = 224 / min(h, w)
    img = cv2.resize(img, (max(224, round(w * s)), max(224, round(h * s))), interpolation=cv2.INTER_AREA)
    h, w = img.shape[:2]
    y, x = (h - 224) // 2, (w - 224) // 2
    rgb = cv2.cvtColor(img[y:y + 224, x:x + 224], cv2.COLOR_BGR2RGB).astype(np.float32) / 255
    px = ((rgb - MEAN) / STD).transpose(2, 0, 1)[None]
    vis = _models()[0]
    return _unit(vis.run(None, {vis.get_inputs()[0].name: px})[0][0].astype(np.float32))


@functools.lru_cache(maxsize=256)
def embed_text(text: str) -> np.ndarray:
    _, txt, tok = _models()
    ids = np.array([tok.encode(text).ids], np.int64)
    feeds = {i.name: (ids if i.name == "input_ids" else np.ones_like(ids)) for i in txt.get_inputs()}
    return _unit(txt.run(None, feeds)[0][0].astype(np.float32))


def _picture(c: dict) -> str | None:
    if c.get("thumb") and Path(c["thumb"]).exists():
        return c["thumb"]  # every analyzed file has one, raw photos included
    if c["kind"] == "video":
        return None
    return c["path"] if Path(c["path"]).suffix.lower() in READABLE and Path(c["path"]).exists() else None


def embeddings(clips: list[dict]) -> dict[int, np.ndarray]:
    """One vector per clip, computed once and kept in the catalog."""
    ids = [c["id"] for c in clips]
    out: dict[int, np.ndarray] = {}
    with db.session() as con:
        for r in con.execute(f"SELECT clip_id, vec FROM embeds WHERE clip_id IN ({','.join('?' * len(ids))})", ids):
            out[r["clip_id"]] = np.frombuffer(r["vec"], np.float32)
    for c in clips:
        if c["id"] in out or not (pic := _picture(c)):
            continue
        v = embed_image(pic)
        if v is None:
            continue
        out[c["id"]] = v
        with db.session() as con:
            con.execute("INSERT OR REPLACE INTO embeds(clip_id, vec) VALUES (?,?)", (c["id"], v.tobytes()))
    return out


def scores(clips: list[dict], phrases: list[str]) -> dict[int, float]:
    """How well each clip matches any of the phrases (cosine similarity; higher is closer)."""
    vecs = embeddings(clips)
    qs = [embed_text(f"a photo of {p}") for p in phrases]
    return {cid: max(float(v @ q) for q in qs) for cid, v in vecs.items()}


def select(clips: list[dict], about: list[str], avoid: list[str]) -> tuple[list[dict], list[str]]:
    """Keep the clips that match `about` and drop the ones that match `avoid`.

    CLIP scores are relative, so a clip is judged against the rest of the shoot: it matches
    when it is close to the best match, or clearly above the shoot's average.
    """
    notes: list[str] = []
    kept = clips

    def matching(pool: list[dict], phrases: list[str]) -> set[int] | None:
        s = scores(pool, phrases)
        if len(s) < 2:
            return None
        vals = np.array(list(s.values()))
        top, mean, std = float(vals.max()), float(vals.mean()), float(vals.std())
        if top - mean < 0.008:
            return None  # every clip looks alike for this phrase
        return {cid for cid, v in s.items() if v >= top - 0.025 or v > mean + 0.5 * std}

    if about:
        hit = matching(kept, about)
        words = ", ".join(about)
        if hit is None:
            notes.append(f"Could not tell the clips apart for “{words}”, so all of them were considered")
        else:
            kept = [c for c in kept if c["id"] in hit]
            notes.append(f"{len(kept)} of {len(clips)} clips matched “{words}”")
    if avoid:
        hit = matching(kept, avoid)
        if hit and len(hit) < len(kept):
            kept = [c for c in kept if c["id"] not in hit]
            notes.append(f"Left out {len(hit)} clips that looked like “{', '.join(avoid)}”")
    return kept, notes
