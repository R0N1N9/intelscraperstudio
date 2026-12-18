"""Finding camera cards and drives, and bringing footage into the catalog.

Two ways in:
  * import_source copies a card into the library (and backup) and verifies every copy.
  * index_source catalogs a drive where it sits. Nothing is copied and nothing is written
    to the drive; the catalog just remembers where each file is.

Safety rules:
  * Files on the card or drive are only ever read, never moved, renamed or deleted.
  * Every copy is hashed while writing and (by default) re-read to verify it.
  * Already-imported files are skipped, so importing the same card twice is harmless.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import string
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from . import config, db, media

CHUNK = 8 * 1024 * 1024
SKIP_DIRS = {"SUB", "THMBNL", "$RECYCLE.BIN", "SYSTEM VOLUME INFORMATION", "MISC", "AVF_INFO",
             "TO DELETE - INTELSCRAPERSTUDIO"}  # the last one: photos waiting to be deleted (cleanup.HOLD)

Progress = Callable[[int, int, str], None]


def _noop(done: int, total: int, msg: str) -> None:
    pass


# ---------------------------------------------------------------- sources

def _volume_roots() -> list[Path]:
    if sys.platform.startswith("win"):
        return [Path(f"{d}:\\") for d in string.ascii_uppercase if d not in "AB" and os.path.exists(f"{d}:\\")]
    roots: list[Path] = []
    for base in ("/Volumes", "/media", "/run/media", "/mnt"):
        b = Path(base)
        if not b.is_dir():
            continue
        for p in b.iterdir():
            roots.append(p)
            if p.is_dir() and base in ("/media", "/run/media"):
                roots.extend(c for c in p.iterdir() if c.is_dir())
    return roots


def _volume_label(root: Path) -> str:
    if sys.platform.startswith("win"):
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(261)
            ctypes.windll.kernel32.GetVolumeInformationW(str(root), buf, 261, None, None, None, None, 0)
            if buf.value:
                return buf.value
        except Exception:
            pass
    return root.name or str(root)


def is_camera_card(root: Path) -> bool:
    try:
        return (root / "DCIM").is_dir() or (root / "PRIVATE" / "M4ROOT").is_dir()
    except OSError:
        return False


def scan_media(root: Path) -> list[Path]:
    found: list[Path] = []
    left_out = {str(x).lower() for x in config.load().get("skip_types") or []}  # types you chose to leave out
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d.upper() not in SKIP_DIRS and not d.startswith(".")]
        for f in filenames:
            if f.startswith("."):
                continue
            ext = Path(f).suffix.lower()
            if (ext in media.VIDEO_EXT or ext in media.PHOTO_EXT) and ext not in left_out:
                found.append(Path(dirpath) / f)
    return sorted(found)


def describe_source(root: Path) -> dict:
    files = scan_media(root)
    with db.session() as con:
        known = {(r["src_name"], r["src_size"]) for r in con.execute("SELECT src_name, src_size FROM clips")}
    sizes = [(f, f.stat().st_size) for f in files]
    new = [(f, s) for f, s in sizes if (f.name, s) not in known]
    names = [f.name.upper() for f in files]
    if (root / "PRIVATE" / "M4ROOT").is_dir():
        guess = "Sony camera"
        xml = next((media.sony_sidecar(f) for f in files if media.sony_sidecar(f)), None)
        if xml:
            guess = media.parse_sony_xml(xml).get("camera", guess)
    elif any(n.startswith("DJI_") for n in names):
        guess = "DJI drone"
    else:
        guess = "Camera card"
    return {
        "path": str(root), "label": _volume_label(root), "camera": guess,
        "files": len(files), "videos": sum(1 for f in files if f.suffix.lower() in media.VIDEO_EXT),
        "bytes": sum(s for _, s in sizes), "new_files": len(new), "new_bytes": sum(s for _, s in new),
    }


def _is_internal(root: Path) -> bool:
    """True for volumes that hold this PC's own files rather than plugged-in footage."""
    try:
        res = root.resolve()
        if sys.platform.startswith("win"):
            import ctypes
            if ctypes.windll.kernel32.GetDriveTypeW(str(root)) not in (2, 3):  # removable or fixed only
                return True
            if str(root)[:2].upper() == os.environ.get("SystemDrive", "C:").upper():
                return True
        elif res == Path("/"):
            return True
        cfg = config.load()
        mine = [Path.home(), config.app_dir(), Path(cfg["library_root"]), Path(cfg["stories_root"])]
        if cfg.get("backup_root"):
            mine.append(Path(cfg["backup_root"]))
        return any(m.resolve().is_relative_to(res) for m in mine)
    except OSError:
        return True


def external_drives() -> list[Path]:
    """Plugged-in volumes that are not camera cards. Listing them reads nothing from them."""
    out = []
    for r in _volume_roots():
        try:
            # A real mounted volume, not just a folder that happens to sit under /mnt or /media.
            if os.path.ismount(r) and not is_camera_card(r) and not _is_internal(r):
                out.append(r)
        except OSError:
            continue
    return out


def camera_cards() -> list[Path]:
    """Plugged-in camera cards (a Sony in USB mass storage mode shows up as one). Listing them reads nothing."""
    out = []
    for r in _volume_roots():
        try:
            if is_camera_card(r) and (sys.platform.startswith("win") or os.path.ismount(r)):
                out.append(r)
        except OSError:
            continue
    return out


def describe_drive(root: Path) -> dict:
    with db.session() as con:
        n, size = con.execute("SELECT COUNT(*), COALESCE(SUM(src_size),0) FROM clips WHERE linked=1 AND source_root=?",
                              (str(root),)).fetchone()
    return {"kind": "drive", "path": str(root), "label": _volume_label(root), "camera": "External drive",
            "indexed": n, "indexed_bytes": size}


def find_sources() -> list[dict]:
    out = []
    for r in _volume_roots():
        if is_camera_card(r):
            try:
                out.append({"kind": "card", **describe_source(r)})
            except OSError:
                continue
    out += [describe_drive(r) for r in external_drives()]
    return out


# ---------------------------------------------------------------- copying

def _hash_file(p: Path) -> str:
    h = hashlib.blake2b(digest_size=16)
    with open(p, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _copy_hashed(src: Path, dests: list[Path]) -> str:
    """Copy src to every dest in one read pass, returning the source hash."""
    h = hashlib.blake2b(digest_size=16)
    tmp = [d.with_name(d.name + ".part") for d in dests]
    for d in dests:
        d.parent.mkdir(parents=True, exist_ok=True)
    outs = [open(t, "wb") for t in tmp]
    try:
        with open(src, "rb") as f:
            while chunk := f.read(CHUNK):
                h.update(chunk)
                for o in outs:
                    o.write(chunk)
    finally:
        for o in outs:
            o.close()
    for t, d in zip(tmp, dests):
        os.replace(t, d)
        shutil.copystat(src, d)
    return h.hexdigest()


def _free_name(dest: Path) -> Path:
    if not dest.exists():
        return dest
    i = 2
    while True:
        cand = dest.with_name(f"{dest.stem}_{i}{dest.suffix}")
        if not cand.exists():
            return cand
        i += 1


# ---------------------------------------------------------------- shoots

def to_dt(s: str | None) -> datetime:
    if not s:
        return datetime.now(timezone.utc)
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.astimezone()  # treat as local time
    return dt.astimezone(timezone.utc)


def _assign_shoot(con, rec: str, lat, lon, gap_h: float) -> int:
    t = to_dt(rec)
    gap = timedelta(hours=gap_h)
    for s in con.execute("SELECT * FROM shoots ORDER BY started_at DESC"):
        if to_dt(s["started_at"]) - gap <= t <= to_dt(s["ended_at"]) + gap:
            new_start = min(to_dt(s["started_at"]), t)
            new_end = max(to_dt(s["ended_at"]), t)
            con.execute("UPDATE shoots SET started_at=?, ended_at=?, lat=COALESCE(lat, ?), lon=COALESCE(lon, ?) WHERE id=?",
                        (new_start.isoformat(), new_end.isoformat(), lat, lon, s["id"]))
            return s["id"]
    local = to_dt(rec).astimezone()
    cur = con.execute("INSERT INTO shoots(name, started_at, ended_at, lat, lon) VALUES (?,?,?,?,?)",
                      (f"Shoot · {local:%b} {local.day}, {local.year}", t.isoformat(), t.isoformat(), lat, lon))
    return cur.lastrowid


def _camera_folder(camera: str) -> str:
    return "".join(c for c in camera if c.isalnum() or c in " -_").strip() or "Camera"


def _insert_clip(con, shoot_id: int, digest: str, name: str, size: int, path: Path, backup: Path | None,
                 info: dict, linked: bool = False, source_root: Path | None = None):
    return con.execute(
        """INSERT INTO clips(shoot_id, hash, src_name, src_size, path, backup_path, kind, camera,
           color_profile, duration, width, height, fps, codec, bit_depth, recorded_at, lat, lon, meta, status,
           linked, source_root)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (shoot_id, digest, name, size, str(path), str(backup) if backup else None, info["kind"],
         info["camera"], info.get("color_profile"), info.get("duration"), info.get("width"),
         info.get("height"), info.get("fps"), info.get("codec"), info.get("bit_depth"),
         info["recorded_at"], info.get("lat"), info.get("lon"), db.dumps(info.get("meta", {})),
         "imported", int(linked), str(source_root) if source_root else None))


# ---------------------------------------------------------------- import

def _inspect_many(paths: list[Path], progress: Progress = _noop) -> list[dict]:
    """Read every file's details (length, size, date, place), several files at a time. Same order as `paths`."""
    from concurrent.futures import ThreadPoolExecutor
    if not paths:
        return []
    out: list[dict] = []
    pool = ThreadPoolExecutor(max_workers=min(8, (os.cpu_count() or 2) * 2), thread_name_prefix="inspect")
    try:
        for i, info in enumerate(pool.map(media.inspect, paths)):
            out.append(info)
            if i % 5 == 0 or i == len(paths) - 1:
                progress(i + 1, len(paths), f"Reading {paths[i].name} ({i + 1} of {len(paths)})")
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    media.settle_dji(list(zip(paths, out)))  # files in one folder come from one device
    return out


def set_camera(clip_id: int, camera: str, folder: bool = False) -> dict:
    """Correct which camera made a clip, or every clip that sits in the same folder. Your word then stands."""
    camera = " ".join((camera or "").split())[:60]
    if len(camera) < 2:
        raise ValueError("Type the camera's name")
    with db.session() as con:
        c = db.row(con.execute("SELECT * FROM clips WHERE id=?", (clip_id,)).fetchone())
        if not c:
            raise ValueError("No such clip")
        rows = [c]
        if folder:
            parent = str(Path(c["path"]).parent)
            rows = [r for r in db.rows(con.execute("SELECT * FROM clips WHERE camera IS ?", (c["camera"],)))
                    if str(Path(r["path"]).parent) == parent]
        for r in rows:
            meta = dict(r.get("meta") or {})
            meta["camera_set_by"] = "you"
            con.execute("UPDATE clips SET camera=?, meta=? WHERE id=?", (camera, db.dumps(meta), r["id"]))
    return {"camera": camera, "changed": len(rows), "drone": media.is_drone(camera)}


def recheck_cameras(progress: Progress = _noop) -> dict:
    """Look again at which device made each DJI file, for files that can be reached now.

    Earlier versions called every DJI file a Mavic 3. Names you set yourself are left alone.
    """
    with db.session() as con:
        rows = [r for r in db.rows(con.execute("SELECT id, path, camera, meta, color_profile FROM clips WHERE camera LIKE 'DJI%'"))
                if not (r.get("meta") or {}).get("camera_set_by")]
    there = [r for r in rows if Path(r["path"]).exists()]
    looked = _inspect_many([Path(r["path"]) for r in there], progress)
    changed: dict[str, int] = {}
    with db.session() as con:
        for r, info in zip(there, looked):
            if info.get("camera") and info["camera"] != r["camera"]:
                profile = info.get("color_profile") if r["color_profile"] == "D-Log M (likely)" else r["color_profile"]
                con.execute("UPDATE clips SET camera=?, color_profile=? WHERE id=?", (info["camera"], profile, r["id"]))
                key = f"{r['camera']} → {info['camera']}"
                changed[key] = changed.get(key, 0) + 1
    progress(len(there), len(there), "Cameras checked")
    return {"checked": len(there), "unreachable": len(rows) - len(there), "changed": changed}


def source_times(source: str | Path, limit: int = 20000) -> dict:
    """When the media on a card or folder was made, going by each file's date, for choosing a stretch to take in.
    Quick: nothing is opened. The import itself goes by the time recorded inside each file."""
    files = scan_media(Path(source))
    times = []
    for f in files:
        try:
            times.append(int(f.stat().st_mtime))
        except OSError:
            pass
    times.sort()
    step = max(1, -(-len(times) // limit))
    return {"files": len(files), "times": times[::step]}


def _in_time(info: dict, since: float | None, until: float | None) -> bool:
    if since is None and until is None:
        return True
    t = to_dt(info["recorded_at"]).timestamp()
    return (since is None or t >= since) and (until is None or t <= until)


def import_source(source: str | Path, progress: Progress = _noop, since: float | None = None,
                  until: float | None = None) -> dict:
    """Copy new media from a card or folder into the library. Returns a summary and new clip ids.
    `since` and `until` (seconds since 1970) keep only what was recorded in that stretch."""
    cfg = config.load()
    root = Path(source)
    if not root.is_dir():
        raise FileNotFoundError(f"Folder not found: {root}")
    lib = Path(cfg["library_root"])
    backup = Path(cfg["backup_root"]) if cfg.get("backup_root") else None
    lib.mkdir(parents=True, exist_ok=True)

    files = scan_media(root)
    progress(0, len(files), f"Found {len(files)} media files")
    with db.session() as con:
        known = {(r["src_name"], r["src_size"]) for r in con.execute("SELECT src_name, src_size FROM clips")}
    todo = [f for f in files if (f.name, f.stat().st_size) not in known]
    skipped = len(files) - len(todo)

    # Read metadata first so clips can be grouped into shoots by time.
    looked = _inspect_many(todo, progress)
    infos = [(f, looked[i]) for i, f in enumerate(todo)]
    outside = sum(1 for x in infos if not _in_time(x[1], since, until))
    infos = [x for x in infos if _in_time(x[1], since, until)]
    infos.sort(key=lambda x: to_dt(x[1]["recorded_at"]))

    new_ids: list[int] = []
    copied_bytes = 0
    for i, (f, info) in enumerate(infos):
        progress(i, len(infos), f"Copying {f.name} ({i + 1} of {len(infos)})")
        size = f.stat().st_size
        with db.session() as con:
            shoot_id = _assign_shoot(con, info["recorded_at"], info.get("lat"), info.get("lon"), cfg["shoot_gap_hours"])
            shoot = con.execute("SELECT started_at FROM shoots WHERE id=?", (shoot_id,)).fetchone()
        day = to_dt(shoot["started_at"]).astimezone()
        rel = Path(f"{day:%Y}") / f"{day:%Y-%m-%d}" / _camera_folder(info["camera"])
        dest = _free_name(lib / rel / f.name)
        dests = [dest] + ([_free_name(backup / rel / f.name)] if backup else [])
        digest = _copy_hashed(f, dests)

        with db.session() as con:
            if con.execute("SELECT 1 FROM clips WHERE hash=?", (digest,)).fetchone():
                for d in dests:  # identical file already in the library under another name
                    d.unlink(missing_ok=True)
                skipped += 1
                continue
        if cfg.get("verify_copies", True):
            for d in dests:
                if _hash_file(d) != digest:
                    for x in dests:
                        x.unlink(missing_ok=True)
                    raise IOError(f"Copy of {f.name} did not match the original. Nothing was changed on the card.")
        for sc in info.get("sidecars", []):
            for d in dests:
                shutil.copy2(sc, d.with_name(d.stem + sc.name[len(f.stem):]))
        copied_bytes += size
        with db.session() as con:
            cur = _insert_clip(con, shoot_id, digest, f.name, size, dest, dests[1] if backup else None, info)
            new_ids.append(cur.lastrowid)
    with db.session() as con:  # a shoot created only for duplicates would be empty
        con.execute("DELETE FROM shoots WHERE id NOT IN (SELECT DISTINCT shoot_id FROM clips WHERE shoot_id IS NOT NULL)")
    progress(len(infos), len(infos), f"Imported {len(new_ids)} files")
    return {"imported": len(new_ids), "skipped": skipped, "outside": outside, "bytes": copied_bytes, "clip_ids": new_ids}


# ---------------------------------------------------------------- index in place

FP_BYTES = 256 * 1024


def fingerprint(p: Path, size: int) -> str:
    """Identify a file from its size plus its first and last 256 KB, so a whole drive can be
    indexed without reading every byte. The "q" prefix keeps it apart from full-file hashes."""
    h = hashlib.blake2b(digest_size=16)
    h.update(str(size).encode())
    with open(p, "rb") as f:
        h.update(f.read(FP_BYTES))
        if size > 2 * FP_BYTES:
            f.seek(-FP_BYTES, os.SEEK_END)
            h.update(f.read(FP_BYTES))
    return "q" + h.hexdigest()


def index_source(source: str | Path, progress: Progress = _noop, kinds: list[str] | None = None,
                 since: float | None = None, until: float | None = None) -> dict:
    """Catalog the media on a drive or folder where it sits. Read-only: nothing is copied,
    and no file or folder on the source is created, changed, renamed or deleted.
    `kinds` keeps only files from those sorts of device (media.DEVICE_KINDS); the rest are left for another time."""
    cfg = config.load()
    root = Path(source)
    if not root.is_dir():
        raise FileNotFoundError(f"Folder not found: {root}")
    progress(0, 0, f"Looking through {root}")
    files = scan_media(root)
    with db.session() as con:
        known: dict[tuple, list[dict]] = {}
        for r in con.execute("SELECT id, hash, path, linked, src_name, src_size FROM clips"):
            known.setdefault((r["src_name"], r["src_size"]), []).append(dict(r))

    todo: list[tuple[Path, int, str]] = []
    skipped = relinked = 0
    for i, f in enumerate(files):
        if i % 200 == 0:
            progress(i, len(files), f"Checking {len(files)} media files")
        size = f.stat().st_size
        same = known.get((f.name, size), [])
        if same and not any(r["linked"] for r in same):
            skipped += 1  # a copy of this file was already imported into the library
            continue
        fp = fingerprint(f, size)
        hit = next((r for r in same if r["hash"] == fp), None)
        if hit:
            skipped += 1
            if hit["path"] != str(f) and not Path(hit["path"]).exists():
                # Same drive under a new letter or mount point, or the file was moved: follow it.
                with db.session() as con:
                    con.execute("UPDATE clips SET path=?, source_root=? WHERE id=?", (str(f), str(root), hit["id"]))
                hit["path"] = str(f)
                relinked += 1
            continue
        todo.append((f, size, fp))

    looked = _inspect_many([t[0] for t in todo], progress)
    infos = [(f, size, fp, looked[i]) for i, (f, size, fp) in enumerate(todo)]
    outside = sum(1 for x in infos if not _in_time(x[3], since, until))   # recorded outside the stretch you chose
    infos = [x for x in infos if _in_time(x[3], since, until)]
    left_out: dict[str, int] = {}
    if kinds is not None:
        wanted = set(kinds)
        for x in infos:
            k = media.device_kind(x[3].get("camera"))
            if k not in wanted:
                left_out[k] = left_out.get(k, 0) + 1
        infos = [x for x in infos if media.device_kind(x[3].get("camera")) in wanted]
    infos.sort(key=lambda x: to_dt(x[3]["recorded_at"]))

    new_ids: list[int] = []
    for f, size, fp, info in infos:
        with db.session() as con:
            if con.execute("SELECT 1 FROM clips WHERE hash=?", (fp,)).fetchone():
                skipped += 1  # the same file sits in two folders on the drive
                continue
            shoot_id = _assign_shoot(con, info["recorded_at"], info.get("lat"), info.get("lon"), cfg["shoot_gap_hours"])
            new_ids.append(_insert_clip(con, shoot_id, fp, f.name, size, f, None, info, True, root).lastrowid)
    with db.session() as con:
        con.execute("DELETE FROM shoots WHERE id NOT IN (SELECT DISTINCT shoot_id FROM clips WHERE shoot_id IS NOT NULL)")
    progress(len(infos), len(infos), f"Indexed {len(new_ids)} files in place")
    return {"indexed": len(new_ids), "skipped": skipped, "relinked": relinked, "left_out": left_out, "outside": outside,
            "bytes": sum(x[1] for x in infos), "clip_ids": new_ids}
