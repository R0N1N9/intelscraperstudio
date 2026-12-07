"""Your own fonts, for thumbnail titles and captions.

A font file you import is copied into the app's own folder; the original is not touched. A font is fetched from
the web only when you ask for one by name or link.
"""
from __future__ import annotations

import io
import re
import shutil
import struct
import urllib.error
import urllib.parse
import urllib.request
import zipfile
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


def add_any(filename: str, data: bytes) -> dict:
    """Import a font file, or every font inside a .zip (how most font sites hand them out)."""
    if Path(filename or "").suffix.lower() != ".zip" and data[:4] != b"PK\x03\x04":
        got = add(filename, data)
        return {"family": got["family"], "families": [got["family"]], "added": 1, "skipped": []}
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError("That .zip could not be opened")
    families, skipped, added = [], [], 0
    with z:
        inside = [i for i in z.infolist() if not i.is_dir() and Path(i.filename).suffix.lower() in TYPES
                  and not Path(i.filename).name.startswith("._") and "__MACOSX" not in i.filename]
        if not inside:
            raise ValueError("There is no .ttf or .otf font inside that .zip")
        for i in inside[:60]:
            if i.file_size > MAX_BYTES:
                skipped.append(Path(i.filename).name)
                continue
            try:
                got = add(Path(i.filename).name, z.read(i))
            except ValueError:
                skipped.append(Path(i.filename).name)
                continue
            added += 1
            if got["family"] not in families:
                families.append(got["family"])
    if not added:
        raise ValueError("None of the fonts in that .zip could be read")
    return {"family": families[0], "families": families, "added": added, "skipped": skipped}


CSS = "https://fonts.googleapis.com/css2?family="
FILES = "https://fonts.gstatic.com/"
WEB_MAX = 60 * 1024 * 1024


def _get(url: str, limit: int) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "font-import"})  # a plain client is given .ttf files
    try:
        with urllib.request.urlopen(req, timeout=45) as r:
            data = r.read(limit + 1)
    except urllib.error.HTTPError as e:
        raise ValueError("not found" if e.code in (400, 404) else f"the site answered {e.code}")
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ValueError("offline")
    if len(data) > limit:
        raise ValueError("That download is larger than 60 MB")
    return data


def from_web(text: str) -> dict:
    """Fetch a font you asked for: a Google Fonts name (or its page link), or a direct https link to a
    .ttf, .otf or .zip. Only that one request is made, and only when you ask."""
    text = " ".join((text or "").split())
    if not text:
        raise ValueError("Type a font's name or paste a link to it")
    m = re.match(r"https://fonts\.google\.com/(?:specimen|noto/specimen)/([^/?#]+)", text)
    if m:
        text = urllib.parse.unquote_plus(m.group(1))
    if re.match(r"https?://", text, re.I):
        if not text.lower().startswith("https://"):
            raise ValueError("The link must start with https://")
        name = Path(urllib.parse.unquote(urllib.parse.urlparse(text).path)).name or "font"
        try:
            data = _get(text, WEB_MAX)
        except ValueError as e:
            raise ValueError({"offline": "That link could not be reached. Check the connection and the link.",
                              "not found": "Nothing was found at that link."}.get(str(e), str(e)))
        if data[:4] == b"PK\x03\x04" and not name.lower().endswith(".zip"):
            name += ".zip"
        elif Path(name).suffix.lower() not in (*TYPES, ".zip"):
            name += ".otf" if data[:4] == b"OTTO" else ".ttf"
        try:
            return {**add_any(name, data), "source": "link"}
        except ValueError:
            raise ValueError("That link did not lead to a .ttf, .otf or .zip font file. On a font site, copy the link of the download button itself, or download the file and use Import font files.")
    if not re.fullmatch(r"[A-Za-z0-9 ]{2,60}", text):
        raise ValueError("A font name has only letters, numbers and spaces")
    try:
        try:
            css = _get(CSS + urllib.parse.quote_plus(text), 1 << 20).decode("utf-8", "ignore")
        except ValueError as e:
            if str(e) != "not found" or text == text.title():
                raise
            text = text.title()  # "bebas neue" is listed as "Bebas Neue"
            css = _get(CSS + urllib.parse.quote_plus(text), 1 << 20).decode("utf-8", "ignore")
    except ValueError as e:
        if str(e) == "not found":
            raise ValueError(f"Google Fonts has no font called {text}. Check the spelling at fonts.google.com (capital letters matter).")
        raise ValueError("Google Fonts could not be reached. Check the internet connection." if str(e) == "offline" else str(e))
    urls = [u for u in re.findall(r"url\((https://[^)\s]+)\)", css) if u.startswith(FILES) and u.lower().endswith(TYPES)]
    if not urls:
        raise ValueError(f"Google Fonts did not offer a file for {text}")
    try:
        data = _get(urls[0], MAX_BYTES)
    except ValueError:
        raise ValueError("The font file could not be downloaded. Try again.")
    got = add(re.sub(r"\s+", "", text) + "-GoogleFonts" + Path(urls[0]).suffix.lower(), data)
    return {"family": got["family"], "families": [got["family"]], "added": 1, "skipped": [], "source": "Google Fonts"}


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
