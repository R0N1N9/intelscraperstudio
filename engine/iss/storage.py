"""What the app has made on this computer, how much room it takes, saving it to a drive, and cleaning it up.

Made by the app and worth keeping: finished videos (with their thumbnails), Resolve folders, timeline files, upload
kits, exports and exported photos, and the library itself (shoots, scores, every edit, saved or not). These are
copied, never moved, into one folder on a drive you choose, sorted into folders by what they are. Saving again
copies only what is new or changed.

Made by the app and made again when needed: editor previews, leftover render files, decoded sound effects, files
waiting after being dropped onto the window, and the small playback copies of video clips. These can be cleaned
up at any time. The thumbnails and photo previews are kept: the library screens and photo edits read them.

Nothing on a drive or in a folder footage was indexed from is ever written to or deleted. Original footage is
never touched: none of it is in any of these folders.
"""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

from . import config, db, jobs

SAVE_DIR = "IntelScraperStudio"
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
TIMELINE_EXT = {".xml", ".fcpxml", ".edl", ".otio", ".drp"}

# What is made in the Videos folder, by kind: (key, name, the folder it goes to on the drive)
OUTPUTS = [("videos", "Finished videos and their thumbnails", "Videos"),
           ("resolve", "DaVinci Resolve folders", "Resolve"),
           ("timelines", "Timeline files (Resolve, Premiere)", "Timelines"),
           ("upload", "Ready-to-upload kits", "Ready to upload"),
           ("exports", "Exports (copies of files, zips)", "Exports"),
           ("other", "Other files in the Videos folder", "Other"),
           ("photos", "Exported photos", "Photos")]
# Made again when needed: (key, name, folder in the app folder, what cleaning it means)
CACHES = [("preview", "Editor previews", "preview", "Made again the next time you press Preview."),
          ("render", "Leftover render files", "render", "Only left over from renders that stopped; cleaned only while nothing is rendering."),
          ("sfx", "Decoded sound effects", "sfx", "Made again when a sound effect is used."),
          ("dropped", "Files dropped on the window, waiting", "dropped", "Only those older than a day."),
          ("proxies", "Small playback copies of video clips", "proxies", "Clips then play from the original files, which needs their drive connected. Analyzing again makes new ones.")]
# Shown, never cleaned here
KEPT = [("library", "The library: shoots, scores, every edit", None, "library.db"),
        ("thumbs", "Thumbnails", "thumbs", None),
        ("previews", "Photo previews (photo edits read them)", "previews", None),
        ("models", "Downloaded models (content search, faces, speech)", "models", None),
        ("songs", "Songs you added", "Added songs", None),
        ("mine", "Fonts, faces, voices, recordings, made music", None, None)]
MINE = ("fonts", "faces", "voices", "recordings", "generated")


def _size(p: Path) -> tuple[int, int]:
    """Bytes and files under a path, not following links."""
    try:
        if p.is_symlink():
            return 0, 0
        if p.is_file():
            return p.stat().st_size, 1
    except OSError:
        return 0, 0
    b = n = 0
    for root, dirs, files in os.walk(p, followlinks=False):
        for f in files:
            try:
                b += (Path(root) / f).lstat().st_size
                n += 1
            except OSError:
                continue
    return b, n


def _files(p: Path) -> list[Path]:
    if p.is_file():
        return [p]
    out = []
    for root, _dirs, files in os.walk(p, followlinks=False):
        out += [Path(root) / f for f in files]
    return out


def _kind_of(entry: Path) -> str:
    """Which kind of output a top-level entry of the Videos folder is."""
    name = entry.name
    if entry.is_dir():
        if name.endswith(" - Resolve") or " - Resolve " in name:
            return "resolve"
        if name in ("For editing", "Rough cuts"):
            return "timelines"
        if name == "Ready to upload":
            return "upload"
        if name == "Exports":
            return "exports"
        return "other"
    if entry.suffix.lower() in TIMELINE_EXT:
        return "timelines"
    return "videos"     # the videos, and the thumbnails and captions saved beside them


def outputs() -> dict[str, list[Path]]:
    """The top-level files and folders the app made, by kind."""
    cfg = config.load()
    out: dict[str, list[Path]] = {k: [] for k, _, _ in OUTPUTS}
    root = Path(cfg["stories_root"])
    if root.is_dir():
        for e in sorted(root.iterdir()):
            if not e.name.startswith("."):
                out[_kind_of(e)].append(e)
    photos = Path(cfg["photos_root"])
    if photos.is_dir():
        out["photos"] = [e for e in sorted(photos.iterdir()) if not e.name.startswith(".")]
    return out


def _dest_of(kind: str, entry: Path, dest: Path) -> Path:
    folder = next(f for k, _, f in OUTPUTS if k == kind)
    if entry.name == folder:        # "Ready to upload", "Exports": their contents go straight into that folder
        return dest / SAVE_DIR / folder
    return dest / SAVE_DIR / folder / entry.name


def _saved(kind: str, entry: Path, dest: Path | None) -> bool:
    """Every file of this entry is on the drive, the same size."""
    if not dest:
        return False
    there = _dest_of(kind, entry, dest)
    try:
        for f in _files(entry):
            g = there / f.relative_to(entry) if entry.is_dir() else there
            if not g.is_file() or g.stat().st_size != f.stat().st_size:
                return False
        return there.exists()
    except OSError:
        return False


def _sources() -> list[Path]:
    with db.session() as con:
        return [Path(r[0]) for r in con.execute("SELECT DISTINCT source_root FROM clips WHERE source_root IS NOT NULL AND source_root != ''")]


def check_dest(folder: str) -> Path:
    """A folder things may be saved in: it exists, can be written, and is not on a drive or in a folder footage was
    indexed from, nor inside the app's own folders."""
    p = Path(folder.strip()).expanduser() if folder and folder.strip() else None
    if not p or not p.is_dir():
        raise ValueError("Choose a folder or drive that is connected")
    rp = p.resolve()
    for r in _sources():
        try:
            if rp.is_relative_to(r.resolve()):
                raise ValueError(f"Footage was indexed from {r}, and the app never writes there. Choose another drive or folder")
        except OSError:
            continue
    cfg = config.load()
    for own in (config.app_dir(), Path(cfg["stories_root"]), Path(cfg["photos_root"])):
        try:
            if rp.is_relative_to(own.resolve()):
                raise ValueError("That folder is one the app saves into already. Choose a drive or a folder elsewhere")
        except OSError:
            continue
    if not os.access(p, os.W_OK):
        raise ValueError("Nothing can be saved there. Choose another drive or folder")
    return p


def drives() -> list[dict]:
    """Connected drives a save could go to, each with whether it can."""
    from . import ingest
    out = []
    for r in ingest.external_drives():
        try:
            check_dest(str(r))
            ok, why = True, ""
        except ValueError as e:
            ok, why = False, str(e)
        try:
            u = shutil.disk_usage(r)
            free, total = u.free, u.total
        except OSError:
            free = total = 0
        out.append({"path": str(r), "label": ingest._volume_label(r), "free": free, "total": total, "ok": ok, "why": why})
    return out


def usage() -> dict:
    """How much room what the app made takes on this computer, by kind, and how much of it is saved to the drive."""
    cfg = config.load()
    dest = None
    if cfg.get("save_root"):
        try:
            dest = Path(cfg["save_root"]) if Path(cfg["save_root"]).is_dir() else None
        except OSError:
            dest = None
    groups = []
    outs = outputs()
    for k, name, folder in OUTPUTS:
        b = n = sb = 0
        items = 0
        saved_items = 0
        for e in outs[k]:
            eb, en = _size(e)
            b += eb
            n += en
            items += 1
            if _saved(k, e, dest):
                sb += eb
                saved_items += 1
        where = cfg["photos_root"] if k == "photos" else cfg["stories_root"]
        groups.append({"key": k, "name": name, "kind": "output", "where": where, "bytes": b, "files": n, "items": items,
                       "saved_bytes": sb, "saved_items": saved_items, "folder": folder})
    app = config.app_dir()
    for k, name, folder, note in CACHES:
        b, n = _size(app / folder)
        groups.append({"key": k, "name": name, "kind": "cache", "where": str(app / folder), "bytes": b, "files": n, "note": note})
    for k, name, folder, file in KEPT:
        if file:
            b, n = _size(app / file)
            for extra in ("-wal", "-shm"):
                eb, _ = _size(app / (file + extra))
                b += eb
        elif k == "mine":
            b = n = 0
            for f in MINE:
                eb, en = _size(app / f)
                b += eb
                n += en
        else:
            b, n = _size(app / folder)
        groups.append({"key": k, "name": name, "kind": "kept", "where": str(app / (folder or file or "")), "bytes": b, "files": n})
    try:
        u = shutil.disk_usage(app)
        disk = {"free": u.free, "total": u.total}
    except OSError:
        disk = None
    return {"groups": groups, "disk": disk, "save_root": cfg.get("save_root") or "", "save_ok": bool(dest),
            "total": sum(g["bytes"] for g in groups)}


def save_all(folder: str, progress=lambda *a: None) -> dict:
    """Copy everything the app made, and a copy of the library, into SAVE_DIR on the drive, by kind. Only what is new or
    changed is copied; nothing on the drive is deleted; nothing here is moved."""
    dest = check_dest(folder)
    config.save({"save_root": str(dest)})
    todo: list[tuple[Path, Path]] = []
    for k, entries in outputs().items():
        for e in entries:
            there = _dest_of(k, e, dest)
            for f in _files(e):
                todo.append((f, there / f.relative_to(e) if e.is_dir() else there))
    need = sum(f.stat().st_size for f, _ in todo if f.exists())
    try:
        free = shutil.disk_usage(dest).free
    except OSError:
        free = 0
    copied = skipped = 0
    moved_bytes = 0
    for i, (f, g) in enumerate(todo):
        progress(i, len(todo) + 1, f"Copying {f.name}")
        try:
            st = f.stat()
            if g.is_file() and g.stat().st_size == st.st_size and abs(g.stat().st_mtime - st.st_mtime) < 2.5:
                skipped += 1
                continue
            if free and st.st_size > free - 64 * 2**20:
                raise ValueError(f"The drive is full: {f.name} does not fit. Free some room on it, or choose another")
            g.parent.mkdir(parents=True, exist_ok=True)
            tmp = g.with_name(g.name + ".part")
            shutil.copy2(f, tmp)
            if tmp.stat().st_size != st.st_size:
                tmp.unlink(missing_ok=True)
                raise ValueError(f"{f.name} did not copy whole. Is the drive still connected?")
            os.replace(tmp, g)
            copied += 1
            moved_bytes += st.st_size
            free -= st.st_size
        except FileNotFoundError:
            continue
    progress(len(todo), len(todo) + 1, "Copying the library")
    lib = dest / SAVE_DIR / "Library"
    lib.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d")
    import sqlite3
    with db.session() as con:      # a consistent copy, even while the app is working
        out = sqlite3.connect(str(lib / f"library {stamp}.db"))
        try:
            con.backup(out)
        finally:
            out.close()
    (dest / SAVE_DIR / "About this folder.txt").write_text(
        "Saved by IntelScraperStudio.\n\nVideos: finished videos and their thumbnails.\nResolve: folders that open in DaVinci "
        "Resolve.\nTimelines: timeline files for Resolve and Premiere Pro.\nReady to upload: upload kits.\nExports: copies "
        "and zips you exported.\nPhotos: exported photos.\nLibrary: a copy of the app's library (shoots, scores and every edit, "
        "saved or not) for each day you saved.\n\nYour original footage is not in here and was not touched.\n", encoding="utf-8")
    return {"copied": copied, "skipped": skipped, "bytes": moved_bytes, "files": len(todo), "need": need,
            "folder": str(dest / SAVE_DIR)}


def _busy() -> bool:
    return any(j["status"] not in jobs.FINISHED for j in jobs.recent(500))      # renders, voiceovers and thumbnails all work in there


def _inside(p: Path, root: Path) -> bool:
    try:
        return p.resolve().is_relative_to(root.resolve()) and p.resolve() != root.resolve()
    except OSError:
        return False


def clean(keys: list[str], only_saved: bool = True) -> dict:
    """Delete what the app made, by kind. Outputs: only those saved to the drive, unless `only_saved` is off. Made-again
    files: all of them (leftover render files only while nothing renders; dropped files only when over a day old).
    Only ever inside the app's own folders; footage drives and original files are never touched."""
    cfg = config.load()
    known = {k for k, _, _ in OUTPUTS} | {k for k, _, _, _ in CACHES}
    bad = [k for k in keys if k not in known]
    if bad:
        raise ValueError(f"These cannot be cleaned up here: {', '.join(bad)}")
    dest = Path(cfg["save_root"]) if cfg.get("save_root") and Path(cfg["save_root"]).is_dir() else None
    if only_saved and any(k in {o for o, _, _ in OUTPUTS} for k in keys) and not dest:
        raise ValueError("Nothing has been saved to a drive yet, or the drive is not connected. Save to a drive first, or "
                         "turn off “only what is saved to the drive”")
    sources = _sources()
    freed = removed = kept = 0
    notes: list[str] = []
    outs = outputs()
    roots = {"photos": Path(cfg["photos_root"])}
    for k in keys:
        if k in outs:
            root = roots.get(k, Path(cfg["stories_root"]))
            for e in outs[k]:
                if not _inside(e, root) or any(_inside(e, s) or e.resolve() == s.resolve() for s in sources):
                    kept += 1
                    continue
                if only_saved and not _saved(k, e, dest):
                    kept += 1
                    continue
                b, _ = _size(e)
                try:
                    shutil.rmtree(e) if e.is_dir() and not e.is_symlink() else e.unlink()
                    freed += b
                    removed += 1
                except OSError as err:
                    notes.append(f"{e.name}: {err.strerror or err}")
            continue
        folder = config.app_dir() / next(f for c, _, f, _ in CACHES if c == k)
        if k == "render" and _busy():
            notes.append("Leftover render files were kept: something is rendering now. Try again when it is done")
            continue
        if not folder.is_dir():
            continue
        for e in folder.iterdir():
            if not _inside(e, folder):
                continue
            if k == "dropped":
                try:
                    if time.time() - e.stat().st_mtime < 86400:
                        kept += 1
                        continue
                except OSError:
                    continue
            b, _ = _size(e)
            try:
                shutil.rmtree(e) if e.is_dir() and not e.is_symlink() else e.unlink()
                freed += b
                removed += 1
            except OSError as err:
                notes.append(f"{e.name}: {err.strerror or err}")
    if "proxies" in keys:
        with db.session() as con:       # the clips play from their originals now
            for cid, p in con.execute("SELECT id, proxy FROM clips WHERE kind='video' AND proxy IS NOT NULL").fetchall():
                if not Path(p).exists():
                    con.execute("UPDATE clips SET proxy=NULL WHERE id=?", (cid,))
    return {"freed": freed, "removed": removed, "kept": kept, "notes": notes[:10]}


def _mount_of(p: Path) -> Path:
    """The volume a path lives on: its drive letter on Windows, its mount point elsewhere."""
    p = p.resolve()
    if os.name == "nt":
        return Path(p.anchor or str(p))
    while not os.path.ismount(p) and p.parent != p:
        p = p.parent
    return p


def _existing(p: Path) -> Path | None:
    """The path itself, or the nearest folder above it that exists."""
    try:
        while not p.exists():
            if p.parent == p:
                return None
            p = p.parent
        return p
    except OSError:
        return None


def capacity(app_bytes: int | None = None, light: bool = False) -> dict:
    """How full each disk is, for the ring gauges in Settings: the disks of this computer that the app keeps things
    on (its own data, the library, the videos it makes, exported photos), and every connected drive. Each gives
    total, used and free, and how much of the used room is the app's files and footage. Reads sizes only."""
    import platform
    cfg = config.load()
    with db.session() as con:
        copied = con.execute("SELECT COALESCE(SUM(src_size), 0) FROM clips WHERE COALESCE(linked, 0)=0").fetchone()[0]
        linked = dict(con.execute("SELECT source_root, COALESCE(SUM(src_size), 0) FROM clips WHERE linked=1 GROUP BY source_root").fetchall())
    if app_bytes is None:       # light: for the sidebar, without measuring the app's folders
        app_bytes = 0 if light else usage()["total"]
    roles = [("app", "the app's data", config.app_dir()), ("library", "the library", Path(cfg["library_root"])),
             ("videos", "the videos it makes", Path(cfg["stories_root"])), ("photos", "exported photos", Path(cfg["photos_root"]))]
    local: dict[str, dict] = {}
    for key, say, p in roles:
        e = _existing(p)
        if not e:
            continue
        m = _mount_of(e)
        try:
            u = shutil.disk_usage(m)
        except OSError:
            continue
        d = local.setdefault(str(m), {"path": str(m), "total": u.total, "used": u.total - u.free, "free": u.free, "roles": [], "app": 0, "footage": 0})
        d["roles"].append(say)
        if key == "app":
            d["app"] += app_bytes
        if key == "library":
            d["footage"] += int(copied or 0)
    disks = list(local.values())
    for d in disks:
        d["footage"] = min(d["footage"], max(0, d["used"] - d["app"]))
    out_drives = []
    for d in drives():
        root = d["path"]
        if root in local:       # the computer's own disk listed as a drive as well: shown once, as this computer's
            continue
        total, free = d["total"], d["free"]
        saved = 0
        if cfg.get("save_root"):
            try:
                sr = Path(cfg["save_root"])
                if not light and sr.is_dir() and _mount_of(sr) == Path(root).resolve():
                    saved = _size(sr / SAVE_DIR)[0]
            except OSError:
                saved = 0
        used = max(0, total - free)
        foot = min(int(linked.get(root) or 0), used)
        with db.session() as con:
            shoots = db.rows(con.execute("SELECT s.id, s.name, COUNT(c.id) AS files FROM shoots s JOIN clips c ON c.shoot_id=s.id "
                                         "WHERE c.source_root=? GROUP BY s.id ORDER BY s.started_at DESC LIMIT 6", (root,)))
            indexed = con.execute("SELECT COUNT(*) FROM clips WHERE source_root=?", (root,)).fetchone()[0]
        out_drives.append({**d, "used": used, "footage": foot, "app": min(saved, max(0, used - foot)), "saved": saved,
                           "shoots": shoots, "indexed": indexed})
    return {"computer": platform.node() or "This computer", "disks": disks, "drives": out_drives}


def open_place(path: str) -> None:
    """Open a disk or drive listed by capacity() in Explorer or Finder. Any other path is refused."""
    import subprocess
    import sys
    cap = capacity(light=True)
    known = {d["path"] for d in cap["disks"]} | {d["path"] for d in cap["drives"]}
    if path not in known:
        raise ValueError("Only a disk or drive listed here can be opened")
    if sys.platform.startswith("win"):
        subprocess.Popen(["explorer", path])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])
