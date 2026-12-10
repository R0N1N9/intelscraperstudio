from datetime import datetime, timedelta, timezone
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient

from iss import cleanup, db, photo, series, server


def _photo(con, path: Path, when: datetime, score: int = 75, verdict: str = "keep", camera: str = "ILCE-7M4",
           metrics: dict | None = None, similar_to: int | None = None, root: Path | None = None) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * 1000)
    con.execute("INSERT OR IGNORE INTO shoots (id, name) VALUES (1, 'Shoot')")
    return con.execute("INSERT INTO clips (hash, path, src_name, kind, camera, recorded_at, score, verdict, status, metrics, "
                       "similar_to, source_root, shoot_id, thumb) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,'t')",
                       (str(path), str(path), path.name, "photo", camera, when.isoformat(), score, verdict, "analyzed",
                        db.dumps(metrics or {"focus": 80, "light": 80}), similar_to, str(root) if root else None)).lastrowid


def _interval(home, tmp_path, n=30, beat=2.0, both=True):
    root = tmp_path / "SSD"
    d = root / "DCIM" / "100MSDCF"
    t0 = datetime(2026, 11, 20, 18, 0, tzinfo=timezone.utc)
    ids = {}
    with db.session() as con:
        for i in range(n):
            at = t0 + timedelta(seconds=beat * i)
            weak = i in (5, 17)
            m = {"focus": 20 if weak else 80, "light": 80}
            score = 30 if weak else 70 + (i % 7)
            ids[i] = _photo(con, d / f"DSC{i:05d}.JPG", at, score, "reject" if weak else "keep", metrics=m, root=root)
            if both:
                ids[(i, "raw")] = _photo(con, d / f"DSC{i:05d}.ARW", at, score, "reject" if weak else "keep", metrics=m, root=root)
        # some ordinary shooting afterwards: not part of the run
        for k, gap in enumerate((300, 900, 2000)):
            _photo(con, d / f"DSC9{k:04d}.JPG", t0 + timedelta(seconds=beat * n + gap), 70, root=root)
    return ids, d


def test_raw_and_jpeg_files_of_one_press_are_twins(home, tmp_path):
    ids, d = _interval(home, tmp_path, n=3)
    assert series.twin_of(ids[0]) == ids[(0, "raw")] and series.twin_of(ids[(0, "raw")]) == ids[0]
    with db.session() as con:
        lone = _photo(con, d / "DSC77777.JPG", datetime(2026, 1, 1, tzinfo=timezone.utc))
    assert series.twin_of(lone) is None
    assert series.with_twins([ids[1], ids[2]]) == [ids[1], ids[(1, "raw")], ids[2], ids[(2, "raw")]]
    assert series.fmt("a.ARW") == "raw" and series.fmt("a.heic") == "jpeg" and series.fmt("a.png") == "other"


def test_an_interval_shoot_is_found_with_its_duds_and_best_frames(home, tmp_path):
    ids, d = _interval(home, tmp_path)
    got = series.find_series()
    assert len(got) == 1
    s = got[0]
    assert s["count"] == 30 and s["pairs"] == 30 and s["files"] == 60 and abs(s["beat"] - 2.0) < 0.01
    assert set(s["duds"]) == {ids[5], ids[17]}                       # shown by their JPEG
    assert 1 <= len(s["best"]) <= series.PICKS_MAX and not set(s["best"]) & set(s["duds"])
    best_at = sorted(next(f["at"] for f in s["frames"] if f["id"] == b) for b in s["best"])
    assert best_at[0] < s["frames"][15]["at"] < best_at[-1] or len(best_at) == 1   # spread across the run
    assert series.dud_ids() == {ids[5], ids[(5, "raw")], ids[17], ids[(17, "raw")]}
    # a burst is not an interval shoot
    assert series._runs([{"_t": i * 0.1} for i in range(20)]) == []


def test_deleting_a_dud_takes_its_twin_and_a_kept_twin_spares_both(home, tmp_path):
    ids, d = _interval(home, tmp_path)
    with db.session() as con:
        con.execute("UPDATE clips SET user_verdict='keep' WHERE id=?", (ids[(17, "raw")],))   # its RAW is kept
    with TestClient(server.app) as c:
        assert len(c.get("/api/photos/series").json()["series"]) == 1
    duds = {f["id"]: f["dud"] for s in series.find_series() for f in s["frames"] if f["dud"]}
    r = cleanup.hold([ids[5], ids[17]], extra=duds)
    assert r["moved"] == 2                                   # the pair of frame 5; frame 17 is spared with its kept RAW
    assert not (d / "DSC00005.JPG").exists() and not (d / "DSC00005.ARW").exists()
    assert (d / "DSC00017.JPG").exists() and (d / "DSC00017.ARW").exists()
    held = cleanup.overview()["held"]
    assert {h["name"] for h in held} == {"DSC00005.JPG", "DSC00005.ARW"} and all(h["group"] == "interval" for h in held)
    assert cleanup.restore([ids[5]])["restored"] == 2          # putting one back puts back both
    assert (d / "DSC00005.ARW").exists()
    cleanup.hold([ids[(5, "raw")]], extra=duds)
    got = cleanup.purge([ids[(5, "raw")]], cleanup.CONFIRM)     # deleting the RAW deletes its JPEG
    assert got["deleted"] == 2
    with db.session() as con:
        assert con.execute("SELECT COUNT(*) FROM clips WHERE id IN (?,?)", (ids[5], ids[(5, "raw")])).fetchone()[0] == 0


def test_a_jpeg_similar_only_to_its_raw_is_not_a_weak_photo(home, tmp_path):
    root = tmp_path / "SSD"
    t = datetime(2026, 5, 1, tzinfo=timezone.utc)
    with db.session() as con:
        raw = _photo(con, root / "p" / "DSC1.ARW", t, root=root)
        jpg = _photo(con, root / "p" / "DSC1.JPG", t, verdict="review", similar_to=raw, root=root)
        other = _photo(con, root / "p" / "DSC2.JPG", t + timedelta(seconds=1), verdict="review", similar_to=raw, root=root)
    names = {r["name"]: r for r in cleanup.overview()["candidates"]}
    assert "DSC1.JPG" not in names and "DSC2.JPG" in names
    with TestClient(server.app) as c:
        assert c.post(f"/api/clips/{jpg}/verdict", json={"verdict": "keep"}).status_code == 200
        with db.session() as con:
            assert con.execute("SELECT user_verdict FROM clips WHERE id=?", (raw,)).fetchone()[0] == "keep"
        lib = {p["id"]: p for p in c.get("/api/photos").json()["photos"]}
        assert lib[jpg]["fmt"] == "pair" and lib[jpg]["twin"] == raw and lib[other]["fmt"] == "jpeg"


def test_grades_by_mood_and_setting_and_where_an_edit_changed_the_picture(home, tmp_path):
    rng = np.random.default_rng(1)
    img = np.clip(np.tile(np.linspace(30, 220, 320, dtype=np.float32), (240, 1))[..., None] + rng.normal(0, 3, (240, 320, 3)), 0, 255).astype(np.uint8)
    img[:, :, 1] = np.clip(img[:, :, 1].astype(int) + 20, 0, 255)
    plain = photo.apply_edit(img, {"auto": False})
    assert {g["for"] for g in photo.grades()} == {"mood", "setting"} and len(photo.grades()) >= 10
    for g in photo.GRADES:
        out = photo.apply_edit(img, {"auto": False, "grade": g})
        assert out.shape == img.shape and np.abs(out.astype(int) - plain).mean() > 1, g
    bw = photo.apply_edit(img, {"auto": False, "grade": "bw", "grade_amount": 1})
    assert np.abs(bw[..., 0].astype(int) - bw[..., 2]).max() <= 2
    gold = photo.apply_edit(img, {"auto": False, "grade": "golden"})
    assert gold[..., 2].mean() - gold[..., 0].mean() > plain[..., 2].mean() - plain[..., 0].mean() + 5   # warmer
    half = photo.apply_edit(img, {"auto": False, "grade": "moody", "grade_amount": 0.4})
    full = photo.apply_edit(img, {"auto": False, "grade": "moody", "grade_amount": 1})
    assert np.abs(half.astype(int) - plain).mean() < np.abs(full.astype(int) - plain).mean()
    assert photo.clean_edit({"grade": "nonsense", "grade_amount": 7})["grade"] == "none"
    assert photo.clean_edit({"grade_amount": 7})["grade_amount"] == 1.0
    # where an edit changed the picture, from the photo's preview
    prev = tmp_path / "prev.jpg"
    cv2.imwrite(str(prev), img)
    with db.session() as con:
        cid = _photo(con, tmp_path / "SSD" / "a.JPG", datetime(2026, 1, 1, tzinfo=timezone.utc))
        jid = _photo(con, tmp_path / "SSD" / "a.ARW", datetime(2026, 1, 1, tzinfo=timezone.utc))
        con.execute("UPDATE clips SET proxy=? WHERE id=?", (str(prev), cid))
    data, s = photo.changes(cid, {"auto": False, "exposure": 0.5})
    assert data[:2] == b"\xff\xd8" and s["brighter"] > 0.5 and s["darker"] == 0
    _, s = photo.changes(cid, {"auto": False, "exposure": -0.5})
    assert s["darker"] > 0.5 and s["brighter"] == 0
    _, s = photo.changes(cid, {"auto": False})
    assert s["untouched"] > 0.99
    with TestClient(server.app) as c:
        assert c.get(f"/api/photos/{cid}/changes?auto=false&grade=golden&info=true").json()["colour"] + \
            c.get(f"/api/photos/{cid}/changes?auto=false&grade=golden&info=true").json()["brighter"] > 0.2
        assert c.get(f"/api/photos/{cid}/changes?grade=moody").headers["content-type"] == "image/jpeg"
        assert c.put(f"/api/photos/{cid}/edit", json={"grade": "forest", "grade_amount": 0.5}).json()["grade"] == "forest"
        with db.session() as con:       # the edit is on its RAW too
            assert db.row(con.execute("SELECT edit FROM clips WHERE id=?", (jid,)).fetchone())["edit"]["grade"] == "forest"
        assert any(g["key"] == "alpine" for g in c.get("/api/photos/grades").json()["grades"])


def test_photos_worth_a_touch_up(home, tmp_path):
    t = datetime(2026, 3, 1, tzinfo=timezone.utc)
    with db.session() as con:
        dark = _photo(con, tmp_path / "s" / "dark.JPG", t, metrics={"focus": 80, "light": 50, "brightness": 0.2})
        _photo(con, tmp_path / "s" / "fine.JPG", t, metrics={"focus": 80, "light": 90, "brightness": 0.5})
        _photo(con, tmp_path / "s" / "bad.JPG", t, verdict="reject", metrics={"focus": 10, "light": 50, "brightness": 0.2})
        tilt = _photo(con, tmp_path / "s" / "tilt.JPG", t, score=90, metrics={"focus": 80, "light": 90, "brightness": 0.5, "tilt": 3.0})
    got = photo.touchup_list()
    assert [g["id"] for g in got] == [tilt, dark] and "Horizon" in got[0]["why"][0] and "Dark" in got[1]["why"][0]
    photo.save_edit(dark, {"exposure": 0.3})
    assert [g["id"] for g in photo.touchup_list()] == [tilt]


def test_an_interval_shoot_stays_one_run_after_its_duds_are_moved(home, tmp_path):
    ids, d = _interval(home, tmp_path)
    duds = {f["id"]: f["dud"] for s in series.find_series() for f in s["frames"] if f["dud"]}
    assert cleanup.hold(list(duds), extra=duds)["moved"] == 4
    got = series.find_series()
    assert len(got) == 1 and got[0]["count"] == 28 and got[0]["duds"] == []
