"""Your own fonts, for thumbnail titles and captions.

A font file you import is copied into the app's own folder; the original is not touched. Nothing is downloaded.
"""
from __future__ import annotations

import re
import shutil
import struct
from pathlib import Path

from . import config

TYPES = (".ttf", ".otf")
MAX_BYTES = 20 * 1024 * 1024
MAX_FONTS = 200


def folder() -> Path:
    d = config.app_dir() / "fonts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def family(data: bytes) -> str | None:
    """The family name written inside a TrueType/OpenType font file, or None when this is not such a file."""
    try:
        if data[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
            return None
        tables = struct.unpack(">H", data[4:6])[0]
        at = None
        for i in range(tables):
            tag, _, off, _ = struct.unpack(">4sLLL", data[12 + 16 * i:28 + 16 * i])
            if tag == b"name":
                at = off
                break
        if at is None:
            return None
        _, count, strings = struct.unpack(">HHH", data[at:at + 6])
        found: dict[int, str] = {}
        for i in range(count):
            plat, enc, lang, name_id, length, off = struct.unpack(">6H", data[at + 6 + 12 * i:at + 18 + 12 * i])
            if name_id not in (1, 16):
                continue
            raw = data[at + strings + off:at + strings + off + length]
            if plat == 3 or plat == 0:
                text, rank = raw.decode("utf-16-be", "ignore"), (2 if lang == 0x409 or plat == 0 else 1)
            elif plat == 1 and enc == 0:
                text, rank = raw.decode("mac_roman", "ignore"), 0
            else:
                continue
            text = text.strip().strip("\x00")
            key = name_id * 10 + rank
            if text:
                found[key] = text
        if not found:
            return None
        # the plain family (1) is the name subtitle renderers look fonts up by; 16 is the fallback
        ones = {k: v for k, v in found.items() if k < 20} or found
        return ones[max(ones)]
    except (struct.error, IndexError):
        return None


def _usable(name: str) -> bool:
    return bool(name) and not re.search(r"[,':\\{}\n]", name) and len(name) <= 80


def library() -> list[dict]:
    """Imported fonts, one row per family (a family can have several files: bold, italic...)."""
    seen: dict[str, dict] = {}
    for f in sorted(folder().iterdir(), key=lambda p: p.name.lower()):
        if f.suffix.lower() not in TYPES or not f.is_file():
            continue
        try:
            name = family(f.read_bytes())
        except OSError:
            continue
        if not name or not _usable(name):
            continue
        row = seen.setdefault(name, {"family": name, "files": []})
        row["files"].append(f.name)
    return sorted(seen.values(), key=lambda r: r["family"].lower())


def add(filename: str, data: bytes) -> dict:
    """Keep a copy of a font file. Returns its family name."""
    name = Path(filename or "").name
    if Path(name).suffix.lower() not in TYPES:
        raise ValueError("A font file ends in .ttf or .otf")
    if not data or len(data) > MAX_BYTES:
        raise ValueError("That file is empty or larger than 20 MB")
    fam = family(data)
    if not fam:
        raise ValueError(f"{name} could not be read as a font")
    if not _usable(fam):
        raise ValueError(f"The font's name ({fam[:40]}) has characters the caption renderer cannot use")
    if len(list(folder().iterdir())) >= MAX_FONTS:
        raise ValueError("The font folder is full. Remove some fonts first.")
    safe = re.sub(r"[^A-Za-z0-9._ -]", "_", name)[:120]
    (folder() / safe).write_bytes(data)
    return {"family": fam, "file": safe}


def remove(fam: str) -> int:
    """Remove the app's copies of a family. Your original font files are somewhere else and stay."""
    n = 0
    for row in library():
        if row["family"] == fam:
            for f in row["files"]:
                (folder() / f).unlink(missing_ok=True)
                n += 1
    return n


def file_of(fam: str) -> Path | None:
    for row in library():
        if row["family"] == fam:
            return folder() / row["files"][0]
    return None


def stage(fam: str | None, work: Path) -> str:
    """Put an imported family's files where the renderer can find them. Returns the filter option to add ('' if none).

    A name that is not imported is left to the fonts installed on the computer.
    """
    if not fam:
        return ""
    if not _usable(fam):
        raise ValueError("That font name cannot be used")
    for row in library():
        if row["family"] == fam:
            d = work / "fonts"
            d.mkdir(parents=True, exist_ok=True)
            for f in row["files"]:
                shutil.copyfile(folder() / f, d / f)
            return ":fontsdir=fonts"
    return ""
