"""People in your footage: who shows up, in which clips and photos, on which days.

Runs entirely on this PC with two small open models from OpenCV's model zoo (YuNet finds faces, MIT licence;
SFace tells one face from another, Apache-2.0; about 37 MB, downloaded once). Faces that look like the same
person are grouped; the groups have no names until you type one. Nothing is sent anywhere, and no file of
yours is changed: what is found is kept in the app's own catalog.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from . import config, db, fetch, ingest

FILES = {
    "detect.onnx": ("https://huggingface.co/opencv/face_detection_yunet/resolve/3cc26e7f1014a5ee5d74a42acee58bafc9d0a310/face_detection_yunet_2023mar.onnx",
                    "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"),
    "recognize.onnx": ("https://huggingface.co/opencv/face_recognition_sface/resolve/3d7082438a6e4551e840c9b2bb60b71e8da4b524/face_recognition_sface_2021dec.onnx",
                       "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"),
}
DOWNLOAD_MB = 37
VERSION = 1
SURE = 0.85         # a face the detector is at least this sure of
SMALL = 36          # faces narrower than this (pixels, in the frame looked at) are too small to tell apart
SAME = 0.42         # two faces at least this alike (cosine) are taken for one person; SFace's own line is 0.363
LONG_SIDE = 1280
FRAMES = 3          # frames looked at in each video
READABLE = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp"}

Progress = Callable[[int, int, str], None]

SCHEMA = """
CREATE TABLE IF NOT EXISTS persons (id INTEGER PRIMARY KEY, name TEXT, hidden INTEGER DEFAULT 0, cover TEXT);
CREATE TABLE IF NOT EXISTS faces (id INTEGER PRIMARY KEY, clip_id INTEGER, person_id INTEGER, score REAL, size INTEGER,
    at REAL, vec BLOB);
CREATE INDEX IF NOT EXISTS faces_clip ON faces(clip_id);
CREATE INDEX IF NOT EXISTS faces_person ON faces(person_id);
CREATE TABLE IF NOT EXISTS face_scans (clip_id INTEGER PRIMARY KEY, version INTEGER);
"""


def _tables() -> None:
    with db.session() as con:
        con.executescript(SCHEMA)


def model_dir() -> Path:
    return config.app_dir() / "models" / "faces"


def face_dir() -> Path:
    d = config.app_dir() / "faces"
    d.mkdir(parents=True, exist_ok=True)
    return d


def ready() -> bool:
    return all((model_dir() / n).exists() for n in FILES)


def status() -> dict:
    _tables()
    with db.session() as con:
        total = con.execute("SELECT COUNT(*) FROM clips WHERE status='analyzed'").fetchone()[0]
        done = con.execute("SELECT COUNT(*) FROM face_scans WHERE version=? AND clip_id IN (SELECT id FROM clips WHERE status='analyzed')",
                           (VERSION,)).fetchone()[0]
        people = con.execute("SELECT COUNT(*) FROM persons WHERE hidden=0").fetchone()[0]
    return {"ready": ready(), "download_mb": DOWNLOAD_MB, "files": total, "looked_at": done, "waiting": total - done, "people": people}


def download(progress: Progress = lambda *a: None) -> dict:
    fetch.files(model_dir(), [(n, url, sha) for n, (url, sha) in FILES.items()], DOWNLOAD_MB, "Downloading the face models", progress)
    return status()


def _models():
    d = model_dir()
    det = cv2.FaceDetectorYN.create(str(d / "detect.onnx"), "", (320, 320), SURE, 0.3, 50)
    rec = cv2.FaceRecognizerSF.create(str(d / "recognize.onnx"), "")
    return det, rec


def _frames(c: dict) -> list[tuple[float, np.ndarray]]:
    """The pictures to look at for one file: the photo itself, or a few frames from the good part of a video."""
    out: list[tuple[float, np.ndarray]] = []
    p = Path(c["path"] or "")
    if c["kind"] == "photo":
        img = cv2.imread(str(p)) if p.suffix.lower() in READABLE and p.exists() else None
        if img is None and c.get("thumb") and Path(c["thumb"]).exists():
            img = cv2.imread(c["thumb"])
        return [(0.0, img)] if img is not None else []
    src = next((x for x in (c.get("proxy"), c["path"]) if x and Path(x).exists()), None)
    if src:
        cap = cv2.VideoCapture(str(src))
        try:
            dur = float(c.get("duration") or 0)
            a = float(c.get("best_start") or 0)
            b = float(c.get("best_end") or 0) or dur
            if b <= a:
                a, b = 0.0, dur
            for i in range(FRAMES):
                t = a + (b - a) * (i + 0.5) / FRAMES
                cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
                ok, img = cap.read()
                if ok and img is not None:
                    out.append((t, img))
        finally:
            cap.release()
    if not out and c.get("thumb") and Path(c["thumb"]).exists():
        img = cv2.imread(c["thumb"])
        if img is not None:
            out.append((float(c.get("best_start") or 0), img))
    return out


def faces_in(img: np.ndarray, det, rec) -> list[dict]:
    """Every face in a picture that is clear and large enough to tell apart: where it is, and what it looks like."""
    h, w = img.shape[:2]
    k = LONG_SIDE / max(h, w)
    if k < 1:
        img = cv2.resize(img, (max(1, round(w * k)), max(1, round(h * k))), interpolation=cv2.INTER_AREA)
        h, w = img.shape[:2]
    det.setInputSize((w, h))
    _, found = det.detect(img)
    out = []
    for f in (found if found is not None else []):
        if f[14] < SURE or min(f[2], f[3]) < SMALL:
            continue
        v = rec.feature(rec.alignCrop(img, f)).flatten().astype(np.float32)
        n = float(np.linalg.norm(v))
        if n <= 0:
            continue
        x, y, fw, fh = (int(max(0, round(q))) for q in f[:4])
        out.append({"vec": v / n, "score": float(f[14]), "size": int(min(fw, fh)), "crop": img[y:y + fh, x:x + fw].copy()})
    return out


def _centres() -> dict[int, np.ndarray]:
    with db.session() as con:
        rows = con.execute("SELECT person_id, vec FROM faces WHERE person_id IS NOT NULL").fetchall()
    sums: dict[int, np.ndarray] = {}
    for pid, blob in rows:
        v = np.frombuffer(blob, np.float32)
        sums[pid] = sums.get(pid, 0) + v
    return {pid: v / (np.linalg.norm(v) or 1.0) for pid, v in sums.items()}


def scan(progress: Progress = lambda *a: None, clip_ids: list[int] | None = None) -> dict:
    """Look through every analyzed file not looked at yet and group the faces found into people."""
    if not ready():
        raise ValueError("The face models are not downloaded yet")
    _tables()
    det, rec = _models()
    with db.session() as con:
        clips = db.rows(con.execute("SELECT id, path, proxy, kind, thumb, duration, best_start, best_end FROM clips WHERE status='analyzed' "
                                    "AND id NOT IN (SELECT clip_id FROM face_scans WHERE version=?) ORDER BY recorded_at, id", (VERSION,)))
    if clip_ids is not None:
        clips = [c for c in clips if c["id"] in set(clip_ids)]
    centres = _centres()
    counts: dict[int, int] = {}
    with db.session() as con:
        counts.update({r[0]: r[1] for r in con.execute("SELECT person_id, COUNT(*) FROM faces WHERE person_id IS NOT NULL GROUP BY person_id")})
    found = new = 0
    for i, c in enumerate(clips):
        progress(i, len(clips), f"Looking for people · {i + 1} of {len(clips)}")
        seen: list[dict] = []
        try:
            for t, img in _frames(c):
                for f in faces_in(img, det, rec):
                    # the same person in several frames of one video is one appearance: keep the clearest
                    twin = next((s for s in seen if float(s["vec"] @ f["vec"]) >= SAME), None)
                    if twin is None:
                        seen.append({**f, "at": t})
                    elif f["size"] * f["score"] > twin["size"] * twin["score"]:
                        twin.update({**f, "at": t})
        except cv2.error:
            seen = []
        with db.session() as con:
            for f in seen:
                best, sim = None, SAME
                for pid, v in centres.items():
                    s = float(v @ f["vec"])
                    if s >= sim:
                        best, sim = pid, s
                if best is None:
                    best = con.execute("INSERT INTO persons (name) VALUES (NULL)").lastrowid
                    cover = face_dir() / f"{best}.jpg"
                    cv2.imwrite(str(cover), _square(f["crop"]))
                    con.execute("UPDATE persons SET cover=? WHERE id=?", (str(cover), best))
                    centres[best], counts[best] = f["vec"], 0
                    new += 1
                n = counts.get(best, 0)
                v = centres[best] * n + f["vec"]
                centres[best], counts[best] = v / (np.linalg.norm(v) or 1.0), n + 1
                con.execute("INSERT INTO faces (clip_id, person_id, score, size, at, vec) VALUES (?,?,?,?,?,?)",
                            (c["id"], best, f["score"], f["size"], f["at"], f["vec"].tobytes()))
                found += 1
            con.execute("INSERT OR REPLACE INTO face_scans (clip_id, version) VALUES (?, ?)", (c["id"], VERSION))
    merged = tidy()
    progress(len(clips), len(clips), f"Looked through {len(clips)} files: {found} faces")
    return {**status(), "scanned": len(clips), "faces": found, "new_people": new - merged}


def _square(crop: np.ndarray) -> np.ndarray:
    if crop.size == 0:
        return np.zeros((160, 160, 3), np.uint8)
    return cv2.resize(crop, (160, 160), interpolation=cv2.INTER_AREA)


def tidy() -> int:
    """Join groups that turned out to be the same person once more of them was seen. Returns how many were joined."""
    joined = 0
    while True:
        cs = _centres()
        ids = sorted(cs)
        if len(ids) < 2:
            return joined
        with db.session() as con:
            named = {r[0]: r[1] for r in con.execute("SELECT id, name FROM persons") if r[1]}
        close = np.triu(np.stack([cs[i] for i in ids]) @ np.stack([cs[i] for i in ids]).T >= SAME + 0.08, 1)
        pair = None
        for i, j in np.argwhere(close):
            a, b = ids[int(i)], ids[int(j)]
            if not (a in named and b in named and named[a] != named[b]):    # two people you named apart stay apart
                pair = (a, b)
                break
        if not pair:
            return joined
        try:
            merge(pair[1], pair[0])
        except ValueError:      # one of them was removed while this ran
            return joined
        joined += 1


def merge(person_id: int, into: int) -> dict:
    """These two are the same person: everything of the first becomes the second's."""
    _tables()
    if person_id == into:
        raise ValueError("That is the same person")
    with db.session() as con:
        a = db.row(con.execute("SELECT * FROM persons WHERE id=?", (person_id,)).fetchone())
        b = db.row(con.execute("SELECT * FROM persons WHERE id=?", (into,)).fetchone())
        if not a or not b:
            raise ValueError("No such person")
        con.execute("UPDATE faces SET person_id=? WHERE person_id=?", (into, person_id))
        if a.get("name") and not b.get("name"):
            con.execute("UPDATE persons SET name=? WHERE id=?", (a["name"], into))
        con.execute("DELETE FROM persons WHERE id=?", (person_id,))
    return person(into)


def rename(person_id: int, name: str | None = None, hidden: bool | None = None) -> dict:
    _tables()
    with db.session() as con:
        if not con.execute("SELECT 1 FROM persons WHERE id=?", (person_id,)).fetchone():
            raise ValueError("No such person")
        if name is not None:
            con.execute("UPDATE persons SET name=? WHERE id=?", (name.strip()[:80] or None, person_id))
        if hidden is not None:
            con.execute("UPDATE persons SET hidden=? WHERE id=?", (1 if hidden else 0, person_id))
    return person(person_id)


def _label(p: dict, n: int) -> str:
    return p.get("name") or f"Person {n}"


def people(min_files: int = 1, hidden: bool = False) -> list[dict]:
    """Everyone found, most often seen first."""
    _tables()
    with db.session() as con:
        ps = db.rows(con.execute("SELECT * FROM persons ORDER BY id"))
        seen = db.rows(con.execute("SELECT f.person_id, c.id, c.kind, c.recorded_at FROM faces f JOIN clips c ON c.id=f.clip_id GROUP BY f.person_id, c.id"))
    by: dict[int, list[dict]] = {}
    for r in seen:
        by.setdefault(r["person_id"], []).append(r)
    out = []
    for n, p in enumerate(ps, 1):
        rows = by.get(p["id"], [])
        if len(rows) < min_files or (p["hidden"] and not hidden):
            continue
        dates = sorted(r["recorded_at"] for r in rows if r["recorded_at"])
        out.append({"id": p["id"], "name": p.get("name"), "label": _label(p, n), "hidden": bool(p["hidden"]),
                    "videos": sum(1 for r in rows if r["kind"] == "video"), "photos": sum(1 for r in rows if r["kind"] == "photo"),
                    "first": dates[0] if dates else None, "last": dates[-1] if dates else None})
    return sorted(out, key=lambda p: (-(p["videos"] + p["photos"]), p["id"]))


def person(person_id: int) -> dict:
    """One person: every day they were seen, with how many videos and photos."""
    _tables()
    with db.session() as con:
        p = db.row(con.execute("SELECT * FROM persons WHERE id=?", (person_id,)).fetchone())
        if not p:
            raise ValueError("No such person")
        n = con.execute("SELECT COUNT(*) FROM persons WHERE id<=?", (person_id,)).fetchone()[0]
        rows = db.rows(con.execute("SELECT DISTINCT c.id, c.kind, c.recorded_at FROM faces f JOIN clips c ON c.id=f.clip_id WHERE f.person_id=?", (person_id,)))
    days: dict[str, dict] = {}
    for r in rows:
        day = ingest.to_dt(r["recorded_at"]).astimezone().strftime("%Y-%m-%d") if r["recorded_at"] else ""
        d = days.setdefault(day, {"day": day, "videos": 0, "photos": 0, "ids": []})
        d["videos" if r["kind"] == "video" else "photos"] += 1
        d["ids"].append(r["id"])
    return {"id": p["id"], "name": p.get("name"), "label": _label(p, n), "hidden": bool(p["hidden"]),
            "videos": sum(d["videos"] for d in days.values()), "photos": sum(d["photos"] for d in days.values()),
            "days": sorted(days.values(), key=lambda d: d["day"])}


def clip_ids(person_id: int, since: str | None = None, until: str | None = None, kind: str | None = None) -> list[int]:
    """The files this person is in, oldest first, between two days (YYYY-MM-DD, both included)."""
    for v in (since, until):
        if v:
            datetime.strptime(v, "%Y-%m-%d")
    p = person(person_id)
    ids = [i for d in p["days"] if (not since or d["day"] >= since) and (not until or d["day"] <= until) for i in d["ids"]]
    if not ids:
        return []
    with db.session() as con:
        rows = [r for i in range(0, len(ids), 500) for r in con.execute(
            f"SELECT id, kind, recorded_at FROM clips WHERE id IN ({','.join('?' * len(ids[i:i + 500]))})", ids[i:i + 500])]
    rows = [r for r in rows if kind is None or r["kind"] == kind]
    return [r["id"] for r in sorted(rows, key=lambda r: (ingest.to_dt(r["recorded_at"]).timestamp() if r["recorded_at"] else 0, r["id"]))]


def forget() -> int:
    """Throw away everything found about people. The footage is not touched."""
    _tables()
    with db.session() as con:
        n = con.execute("DELETE FROM faces").rowcount
        con.execute("DELETE FROM persons")
        con.execute("DELETE FROM face_scans")
    for f in face_dir().glob("*.jpg"):
        f.unlink(missing_ok=True)
    return n
