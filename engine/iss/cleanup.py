"""Clearing out weak photos: the rejects, and the frames of a set that lost to a better shot.

This is the one place in the app that changes your own photo files, so it works in two steps and never on its
own. First the photos you tick are *moved* into a "To delete" folder on the same drive; every one can be put
back where it was. Only from that folder, and only when you confirm, are they deleted for good.

A photo is never offered here if you marked it Keep, exported it, or used it in a video.
"""
from __future__ import annotations

import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from . import config, db

HOLD = "To delete - intelscraperstudio"  # scans skip this folder, so nothing in it is indexed again
CONFIRM = "DELETE"
Progress = Callable[[int, int, str], None]

_FIELDS = ("id, shoot_id, src_name, src_size, path, backup_path, camera, recorded_at, score, verdict, user_verdict, "
           "reasons, similar_to, set_id, exported, linked, source_root, thumb, trashed_at, trash_from")


def _used_in_videos(con) -> set[int]:
    used: set[int] = set()
    for s in db.rows(con.execute("SELECT plan FROM stories")):
        for sc in (s["plan"] or {}).get("scenes", []):
            used.update(int(x["clip_id"]) for x in sc.get("segments", []) if x.get("clip_id") is not None)
    return used


def _why(c: dict) -> tuple[str, str]:
    """(group, sentence): "weak" for a photo judged poor, "similar" for one that lost to a better frame."""
    reasons = c["reasons"] or []
    if c["user_verdict"] == "reject":
        return "weak", "You rejected it"
    if c["verdict"] == "reject" and not c["similar_to"]:
        return "weak", reasons[0] if reasons else "Judged too weak to keep"
    return "similar", next((r for r in reasons if r.startswith(("Very similar to", "Similar to"))), "Similar to a better shot")


def _size(c: dict) -> int:
    try:
        return os.path.getsize(c["path"])
    except OSError:
        return 0


def _row(c: dict) -> dict:
    group, why = _why(c)
    if c["trashed_at"] and (c["trash_from"] or {}).get("why"):  # as it was judged before it was moved
        group, why = c["trash_from"].get("group", group), c["trash_from"]["why"]
    return {"id": c["id"], "shoot_id": c["shoot_id"], "name": c["src_name"], "path": c["path"], "camera": c["camera"],
            "recorded_at": c["recorded_at"], "score": c["score"], "group": group, "why": why,
            "pick": c["similar_to"], "set_id": c["set_id"], "bytes": _size(c), "there": bool(c["path"]) and Path(c["path"]).exists(),
            "has_backup": bool(c["backup_path"]) and Path(c["backup_path"]).exists(), "thumb": bool(c["thumb"]),
            "held_at": c["trashed_at"], "from": (c["trash_from"] or {}).get("path")}


def overview(shoot_id: int | None = None) -> dict:
    """What could go (and why), and what is waiting in the To delete folder."""
    where, args = ("AND shoot_id=?", (shoot_id,)) if shoot_id else ("", ())
    with db.session() as con:
        cs = db.rows(con.execute(f"SELECT {_FIELDS} FROM clips WHERE kind='photo' AND status='analyzed' {where} "
                                 "ORDER BY recorded_at, id", args))
        used = _used_in_videos(con)
        names = dict(con.execute("SELECT id, src_name FROM clips WHERE kind='photo'").fetchall())
    out, held, spared = [], [], {"kept": 0, "exported": 0, "in_video": 0, "missing": 0}
    for c in cs:
        if c["trashed_at"]:
            held.append(_row(c))
            continue
        weak = c["user_verdict"] == "reject" or c["verdict"] == "reject" or c["similar_to"] is not None
        if not weak:
            continue
        if c["user_verdict"] == "keep":
            spared["kept"] += 1
        elif c["exported"]:
            spared["exported"] += 1
        elif c["id"] in used:
            spared["in_video"] += 1
        elif not c["path"] or not Path(c["path"]).exists():
            spared["missing"] += 1  # its drive is not plugged in
        else:
            r = _row(c)
            r["pick_name"] = names.get(c["similar_to"]) if c["similar_to"] else None
            out.append(r)
    folders = sorted({str(_hold_root(Path(h["path"]))) for h in held if _hold_root(Path(h["path"]))})
    return {"candidates": out, "held": held, "spared": spared, "folders": folders, "confirm": CONFIRM,
            "bytes": sum(r["bytes"] for r in out), "held_bytes": sum(r["bytes"] for r in held)}


def _hold_root(p: Path) -> Path | None:
    """The To delete folder a held file sits in."""
    for parent in p.parents:
        if parent.name == HOLD:
            return parent
    return None


def _base(p: Path, c: dict) -> Path:
    """The folder the To delete folder is made in: the top of the drive or library the file belongs to."""
    cfg = config.load()
    for root in (c.get("source_root"), cfg.get("library_root"), cfg.get("backup_root")):
        if root:
            try:
                p.relative_to(root)
                return Path(root)
            except ValueError:
                pass
    return p.parent


def _move(src: Path, dst: Path) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    n, final = 1, dst
    while final.exists():  # never write over another file
        n += 1
        final = dst.with_name(f"{dst.stem} ({n}){dst.suffix}")
    try:
        os.rename(src, final)  # same drive: instant, and the file itself is not rewritten
    except OSError:
        shutil.move(str(src), str(final))
    return final


def _clips(ids: list[int]) -> list[dict]:
    if not ids:
        return []
    with db.session() as con:
        return db.rows(con.execute(f"SELECT {_FIELDS} FROM clips WHERE kind='photo' AND id IN ({','.join('?' * len(ids))})",
                                   [int(i) for i in ids]))


def hold(ids: list[int], progress: Progress = lambda *a: None) -> dict:
    """Move photos into the To delete folder on their own drive. Nothing is deleted; each can be put back."""
    allowed = {r["id"] for r in overview()["candidates"]}
    cs = [c for c in _clips(ids) if c["id"] in allowed]
    moved, failed = 0, []
    for i, c in enumerate(cs):
        progress(i, len(cs), f"Moving {c['src_name']}")
        group, why = _why(c)
        was = {"path": c["path"], "backup": None, "user_verdict": c["user_verdict"], "group": group, "why": why}
        try:
            p = Path(c["path"])
            base = _base(p, c)
            new = _move(p, base / HOLD / p.relative_to(base))
            new_backup = c["backup_path"]
            if c["backup_path"] and Path(c["backup_path"]).exists():  # the second copy goes too, on its own drive
                b = Path(c["backup_path"])
                bbase = _base(b, c)
                was["backup"] = c["backup_path"]
                new_backup = str(_move(b, bbase / HOLD / b.relative_to(bbase)))
        except OSError as e:
            failed.append({"name": c["src_name"], "error": str(e)})
            continue
        with db.session() as con:
            con.execute("UPDATE clips SET path=?, backup_path=?, user_verdict='reject', trashed_at=?, trash_from=? WHERE id=?",
                        (str(new), new_backup, datetime.now(timezone.utc).isoformat(), db.dumps(was), c["id"]))
        moved += 1
    progress(len(cs), len(cs), "Done")
    return {"moved": moved, "failed": failed, "skipped": len(ids) - len(cs)}


def restore(ids: list[int]) -> dict:
    """Put held photos back exactly where they were."""
    back, failed = 0, []
    for c in _clips(ids):
        if not c["trashed_at"]:
            continue
        was = c["trash_from"] or {}
        try:
            path = str(_move(Path(c["path"]), Path(was["path"]))) if Path(c["path"]).exists() else was["path"]
            backup = c["backup_path"]
            if was.get("backup") and backup and Path(backup).exists():
                backup = str(_move(Path(backup), Path(was["backup"])))
        except (OSError, KeyError) as e:
            failed.append({"name": c["src_name"], "error": str(e)})
            continue
        with db.session() as con:
            con.execute("UPDATE clips SET path=?, backup_path=?, user_verdict=?, trashed_at=NULL, trash_from=NULL WHERE id=?",
                        (path, backup, was.get("user_verdict"), c["id"]))
        back += 1
        _tidy(Path(c["path"]))
    return {"restored": back, "failed": failed}


def _tidy(p: Path) -> None:
    """Remove folders left empty inside a To delete folder, and the folder itself once it is empty."""
    root = _hold_root(p)
    if not root:
        return
    d = p.parent
    while True:
        try:
            d.rmdir()  # only ever removes an empty folder
        except OSError:
            return
        if d == root:
            return
        d = d.parent


def purge(ids: list[int], confirm: str, progress: Progress = lambda *a: None) -> dict:
    """Delete held photos for good. Only files inside a To delete folder are ever removed."""
    if confirm != CONFIRM:
        raise ValueError(f"Type {CONFIRM} to delete these photos for good")
    cs = [c for c in _clips(ids) if c["trashed_at"]]
    gone, freed, failed = 0, 0, []
    for i, c in enumerate(cs):
        progress(i, len(cs), f"Deleting {c['src_name']}")
        if not Path(c["path"]).is_file():  # its drive is not plugged in: leave the record alone
            failed.append({"name": c["src_name"], "error": "The file could not be found. Is its drive connected?"})
            continue
        try:
            for f in (c["path"], c["backup_path"]):
                if f and _hold_root(Path(f)) and Path(f).is_file():  # never a file outside the To delete folder
                    freed += os.path.getsize(f)
                    os.remove(f)
                    _tidy(Path(f))
        except OSError as e:
            failed.append({"name": c["src_name"], "error": str(e)})
            continue
        with db.session() as con:
            con.execute("DELETE FROM embeds WHERE clip_id=?", (c["id"],))
            con.execute("UPDATE clips SET similar_to=NULL WHERE similar_to=?", (c["id"],))
            con.execute("DELETE FROM clips WHERE id=?", (c["id"],))
        for cached in (c["thumb"],):
            if cached and Path(cached).is_file() and config.app_dir() in Path(cached).parents:
                os.remove(cached)
        gone += 1
    progress(len(cs), len(cs), "Done")
    return {"deleted": gone, "bytes": freed, "failed": failed}
