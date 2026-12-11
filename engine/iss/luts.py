"""Camera Log-to-Rec.709 3D LUTs (.cube) for FFmpeg lut3d rendering.

Generates and caches accurate 17x17x17 .cube 3D LUTs for Sony S-Log3 / S-Log2 and
DJI D-Log M / D-Log, with optional user .cube overrides from `config["lut_root"]`.
"""
from __future__ import annotations

import threading
import uuid
from pathlib import Path

import numpy as np

from . import config, media

LUT_SIZE = 17
LUT_VERSION = "v2"
_MAKING = threading.Lock()   # shots render side by side: only one of them writes a table that is not there yet


def profile_key(color_profile: str | None) -> str | None:
    """Map a clip's detected color_profile to a canonical LUT key, or None if not log."""
    if not media.is_log(color_profile):
        return None
    low = (color_profile or "").lower().replace("_", " ").replace("-", " ")
    if "s log3" in low or "slog3" in low:
        return "slog3"
    if "s log2" in low or "slog2" in low:
        return "slog2"
    if "d log m" in low or "dlog m" in low or "dlogm" in low:
        return "dlogm"
    if "d log" in low or "dlog" in low:
        return "dlog"
    return "log"


WHITE = 12.0      # scene light this many times a white card still has detail (about six stops over mid grey)
EXPOSURE = 1.25   # mid grey (18%) lands near 41% on the screen, where a standard picture has it


def _file_code(rgb: np.ndarray) -> np.ndarray:
    """FFmpeg hands the filter full-range RGB: a camera file's video range (64 to 940 of 1023) stretched to 0..1.
    The log curves are written for the values in the file, so the stretch is taken back first."""
    return (np.clip(rgb, 0.0, 1.0) * 876.0 + 64.0) / 1023.0


def _rec709_oetf(lin: np.ndarray) -> np.ndarray:
    """Scene light to the screen: one smooth curve with a shoulder, so highlights roll off up to WHITE instead of
    clipping a couple of stops over grey, and there is no step anywhere in it."""
    x = np.clip(lin, 0.0, None) * EXPOSURE
    x = np.clip(x * (1.0 + x / (WHITE * WHITE)) / (1.0 + x), 0.0, 1.0)
    return np.where(x < 0.018, 4.5 * x, 1.099 * np.power(np.maximum(x, 0.018), 0.45) - 0.099)


def _slog3_to_rec709(rgb: np.ndarray) -> np.ndarray:
    c = _file_code(rgb) * 1023.0
    lin = np.where(
        c >= 171.2102946929,
        np.power(10.0, (c - 420.0) / 261.5) * 0.19 - 0.01,
        (c - 95.0) * 0.01125 / (171.2102946929 - 95.0),
    )
    # S-Gamut3.Cine -> Rec.709 matrix
    mat = np.array([
        [1.8468, -0.5259, -0.3209],
        [-0.1444, 1.2550, -0.1106],
        [0.0009, -0.0972, 1.0963],
    ], dtype=np.float32)
    out = np.clip(lin @ mat.T, 0.0, None)
    return np.clip(_rec709_oetf(out), 0.0, 1.0)


def _slog2_to_rec709(rgb: np.ndarray) -> np.ndarray:
    # Sony S-Log2 inverse transfer curve
    c = np.clip(rgb, 0.0, 1.0)   # already (code - 64) / 876: the stretch FFmpeg applied is the one this curve wants
    lin = np.where(
        c >= 0.030001222851889303,
        (np.power(10.0, (c - 0.616596 - 0.03) / 0.432699) - 0.037584) * 0.9,
        (c - 0.030001222851889303) / 3.53881278538813 * 0.9,
    )
    return np.clip(_rec709_oetf(np.clip(lin, 0.0, None)), 0.0, 1.0)


def _dlog_to_rec709(rgb: np.ndarray) -> np.ndarray:
    x = _file_code(rgb)
    lin = np.where(x <= 0.14, (x - 0.0929) / 6.025, (np.power(10.0, 3.89616 * x - 2.27752) - 0.0108) / 0.9892)
    return np.clip(_rec709_oetf(np.clip(lin, 0.0, None)), 0.0, 1.0)


def _dlogm_to_rec709(rgb: np.ndarray) -> np.ndarray:
    # DJI D-Log M is a gentle 10-bit log curve: lift shadows cleanly, expand midtone contrast,
    # add natural saturation, and roll off highlights without clipping skies.
    x = np.clip((rgb - 0.045) / 0.91, 0.0, 1.0)
    # Smooth S-curve in display space
    s = x * x * (3.0 - 2.0 * x)
    y = 0.58 * x + 0.42 * s
    # Gentle saturation boost around Rec.709 luma
    luma = 0.2126 * y[..., 0:1] + 0.7152 * y[..., 1:2] + 0.0722 * y[..., 2:3]
    y = luma + (y - luma) * 1.24
    return np.clip(y, 0.0, 1.0)


def _generic_log_to_rec709(rgb: np.ndarray) -> np.ndarray:
    x = np.clip((rgb - 0.06) / 0.88, 0.0, 1.0)
    s = x * x * (3.0 - 2.0 * x)
    y = 0.45 * x + 0.55 * s
    luma = 0.2126 * y[..., 0:1] + 0.7152 * y[..., 1:2] + 0.0722 * y[..., 2:3]
    y = luma + (y - luma) * 1.32
    return np.clip(y, 0.0, 1.0)


_TRANSFORMS = {
    "slog3": _slog3_to_rec709,
    "slog2": _slog2_to_rec709,
    "dlogm": _dlogm_to_rec709,
    "dlog": _dlog_to_rec709,
    "log": _generic_log_to_rec709,
}


def write_cube(path: Path, key: str, size: int = LUT_SIZE) -> Path:
    """Generate a standard Adobe .cube 3D LUT file at `path`."""
    fn = _TRANSFORMS.get(key, _generic_log_to_rec709)
    axis = np.linspace(0.0, 1.0, size, dtype=np.float32)
    # .cube order: R varies fastest, then G, then B
    b, g, r = np.meshgrid(axis, axis, axis, indexing="ij")
    grid = np.stack([r, g, b], axis=-1).reshape(-1, 3)
    out = fn(grid)
    lines = [
        f"# intelscraperstudio {key} to Rec.709 ({LUT_VERSION})",
        f"TITLE \"ISS {key.upper()} to Rec.709\"",
        f"LUT_3D_SIZE {size}",
        "DOMAIN_MIN 0.0 0.0 0.0",
        "DOMAIN_MAX 1.0 1.0 1.0",
    ]
    lines += [f"{row[0]:.6f} {row[1]:.6f} {row[2]:.6f}" for row in out]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def _user_lut(key: str) -> Path | None:
    root = (config.load().get("lut_root") or "").strip()
    if not root:
        return None
    d = Path(root)
    if not d.is_dir():
        return None
    exact = d / f"{key}.cube"
    if exact.is_file():
        return exact
    for p in sorted(d.glob("*.cube")):
        stem = p.stem.lower().replace("-", "").replace("_", "").replace(" ", "")
        if key in stem:
            return p
    return None


def _builtin_lut(key: str, cache_dir_str: str) -> Path:
    p = Path(cache_dir_str) / f"{key}_{LUT_VERSION}.cube"   # checked every time: the cache folder can be emptied while the app runs
    with _MAKING:
        if not p.is_file() or p.stat().st_size < 1000:
            write_cube(p, key)
    return p


def lut_path(color_profile: str | None) -> Path | None:
    """Return the .cube LUT path for `color_profile` (user override first, else built-in)."""
    key = profile_key(color_profile)
    if not key:
        return None
    user = _user_lut(key)
    if user:
        return user
    return _builtin_lut(key, str(config.cache_dir("luts")))


def _escape_ffmpeg_path(p: Path) -> str:
    s = str(p).replace("\\", "/")
    return s.replace(":", "\\:").replace("'", "\\'")


def ffmpeg_filter(color_profile: str | None) -> str | None:
    """FFmpeg lut3d filter string for `color_profile`, or None if not a log profile."""
    p = lut_path(color_profile)
    if not p:
        return None
    return f"lut3d=file='{_escape_ffmpeg_path(p)}'"
