import os
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import pytest
from conftest import ff

from iss import config, db, photo, story


def shot_at(path: Path, when: str) -> None:
    t = datetime.fromisoformat(when).timestamp()
    os.utime(path, (t, t))


@pytest.fixture()
def roll(home, tmp_path):
    """A drive with photos: a sharp one, a burst copy of it, a blurred one, a black one, a dark one."""
    d = tmp_path / "SSD" / "photos"
    d.mkdir(parents=True)
    src = "testsrc2=s=1600x1200"
    for name, vf, when in (
        ("IMG_0001.JPG", "null", "2026-11-14T17:00:00-08:00"),
        ("IMG_0002.JPG", "eq=brightness=0.02", "2026-11-14T17:00:03-08:00"),
        ("IMG_0003.JPG", "gblur=sigma=14", "2026-11-14T17:05:00-08:00"),
        ("IMG_0004.JPG", "null", "2026-11-14T17:06:00-08:00"),
        ("IMG_0005.JPG", "hflip,eq=brightness=-0.3:contrast=0.7", "2026-11-14T17:10:00-08:00"),
    ):
        ff(["-f", "lavfi", "-i", "color=c=black:s=1600x1200" if name == "IMG_0004.JPG" else src, "-vf", vf,
            "-frames:v", "1", "-q:v", "2", str(d / name)])
        shot_at(d / name, when)
    res = story.drive_pipeline(d.parent, stories=False)
    assert res["indexed"] == 5
    with db.session() as con:
        return {c["src_name"]: c for c in db.rows(con.execute("SELECT * FROM clips"))}, d


def test_photos_are_scored_and_bursts_grouped(roll):
    c, d = roll
    sharp, burst, blurry, black, dark = (c[f"IMG_000{i}.JPG"] for i in range(1, 6))
    for x in c.values():
        assert x["status"] == "analyzed", x["error"]
        assert Path(x["thumb"]).exists() and Path(x["proxy"]).exists()
        assert not Path(x["thumb"]).is_relative_to(d.parent)  # nothing written beside the photos
    assert sharp["metrics"]["focus"] > blurry["metrics"]["focus"] + 30
    assert blurry["verdict"] == "reject" and "focus" in blurry["reasons"][0].lower()
    assert black["verdict"] == "reject" and "accidental" in black["reasons"][0]
    assert {sharp["verdict"], burst["verdict"]} == {"keep", "review"}  # one of the burst is held back
    assert (burst["similar_to"] == sharp["id"]) != (sharp["similar_to"] == burst["id"])
    assert dark["similar_to"] is None and dark["metrics"]["brightness"] < sharp["metrics"]["brightness"]
    assert dark["metrics"]["focus"] > blurry["metrics"]["focus"] + 30  # dark is not the same as blurred


def test_edits_change_the_picture_not_the_file(roll):
    c, d = roll
    dark = c["IMG_0005.JPG"]
    before = (d / "IMG_0005.JPG").read_bytes()
    img = photo.load(dark["path"])
    plain = photo.apply_edit(img, {"auto": False})
    assert np.array_equal(plain, img)  # everything off = untouched pixels
    auto = photo.apply_edit(img, {"auto": True})
    assert auto.std() > img.std() + 5  # the flat, dark frame gets its range back
    brighter = photo.apply_edit(img, {"auto": False, "exposure": 0.5})
    assert brighter.mean() > img.mean() + 10
    bw = photo.apply_edit(img, {"auto": False, "bw": True})
    assert np.abs(bw[..., 0].astype(int) - bw[..., 2]).max() <= 1
    warm = photo.apply_edit(img, {"auto": False, "warmth": 1})
    assert warm[..., 2].mean() > img[..., 2].mean() and warm[..., 0].mean() < img[..., 0].mean()
    assert photo.apply_edit(img, {"auto": False, "crop": "4:5"}).shape[:2] == (1200, 960)
    assert photo.clean_edit({"exposure": 9, "crop": "weird", "auto": "yes"}) == {**photo.DEFAULT_EDIT, "exposure": 1.0}
    assert (d / "IMG_0005.JPG").read_bytes() == before


def test_export_writes_a_new_file_with_words(roll):
    c, d = roll
    pid = c["IMG_0001.JPG"]["id"]
    photo.save_edit(pid, {"auto": True, "crop": "4:5", "bw": True})
    out = photo.export(pid, "instagram")  # 960 px wide after the crop: small photos are never enlarged
    img = cv2.imread(out["path"])
    assert img.shape[:2] == (1200, 960) and Path(config.load()["photos_root"]) in Path(out["path"]).parents
    assert np.abs(img[..., 0].astype(int) - img[..., 2]).max() <= 2
    assert "#photography" in out["hashtags"] and "November 14, 2026" in out["caption"]
    assert Path(out["text_file"]).read_text().startswith("CAPTION")
    assert photo.export(pid, "full")["width"] == 960
    assert sorted(p.name for p in d.iterdir()) == [f"IMG_000{i}.JPG" for i in range(1, 6)]  # source folder unchanged

    config.save({"photos_root": str(d.parent / "Edited")})
    with pytest.raises(ValueError, match="stays untouched"):
        photo.export(pid)
    assert not (d.parent / "Edited").exists()


def test_photo_screen_api(roll):
    from fastapi.testclient import TestClient
    from iss import server
    c, d = roll
    pid = c["IMG_0005.JPG"]["id"]
    with TestClient(server.app) as client:
        shoot = client.get("/api/shoots").json()[0]
        assert shoot["photos"] == 5 and shoot["photo_keep"] >= 1 and shoot["cover"]
        assert client.get(f"/api/clips/{pid}/thumb").status_code == 200
        saved = client.get(f"/api/photos/{pid}/preview").content
        tried = client.get(f"/api/photos/{pid}/preview", params={"auto": False, "exposure": 0.8}).content
        assert saved[:2] == b"\xff\xd8" and saved != tried
        assert client.put(f"/api/photos/{pid}/edit", json={"exposure": 0.8, "auto": False}).json()["exposure"] == 0.8
        assert client.get(f"/api/photos/{pid}/preview").content == tried  # the saved edit is now the default view
        assert client.post(f"/api/clips/{pid}/verdict", json={"verdict": "keep"}).json()["ok"]
        out = client.post(f"/api/photos/{pid}/export", json={"size": "web"}).json()
        assert Path(out["path"]).exists() and out["width"] == 1600
        assert client.post(f"/api/photos/{pid}/export", json={"size": "huge"}).status_code == 400
        jid = client.post(f"/api/shoots/{shoot['id']}/photos/export").json()["id"]
        for _ in range(200):
            j = client.get(f"/api/jobs/{jid}").json()
            if j["status"] in ("done", "error"):
                break
            time.sleep(0.2)
        assert j["status"] == "done" and j["result"]["exported"] >= 2 and j["result"]["errors"] == []
        assert client.get("/api/photos/9999/preview").status_code == 404


def test_photos_gather_into_albums_and_an_album_becomes_a_video(tmp_path, home):
    import os
    import time
    from datetime import datetime

    from conftest import ff
    from fastapi.testclient import TestClient

    from iss import db, jobs, photo, server, story

    d = tmp_path / "CARD" / "DCIM"
    d.mkdir(parents=True)
    # four photos one morning in Yellowstone, three two days later near Boise, one stray
    shots = [("2025-07-04T09:00:00", 0), ("2025-07-04T09:20:00", 1), ("2025-07-04T10:00:00", 2), ("2025-07-04T11:30:00", 3),
             ("2025-07-06T15:00:00", 4), ("2025-07-06T15:10:00", 5), ("2025-07-06T16:00:00", 6), ("2025-09-01T12:00:00", 7)]
    for when, i in shots:
        f = d / f"IMG_{i:04d}.JPG"
        ff(["-f", "lavfi", "-i", f"testsrc2=s=1200x800", "-vf", f"hue=h={i * 45},drawbox=x={i * 100}:y=100:w=300:h=300:color=white:t=fill", "-frames:v", "1", str(f)])
        ts = datetime.fromisoformat(when + "-06:00").timestamp()
        os.utime(f, (ts, ts))
    story.drive_pipeline(d.parent, stories=False)
    with db.session() as con:
        rows = {r["src_name"]: r["id"] for r in db.rows(con.execute("SELECT id, src_name FROM clips"))}
        con.execute("UPDATE clips SET verdict='keep', similar_to=NULL, set_id=NULL, lat=NULL, lon=NULL")
        con.execute("UPDATE shoots SET lat=NULL, lon=NULL")
        for i in range(4):
            con.execute("UPDATE clips SET lat=44.46, lon=-110.83, place='Yellowstone National Park', place_kind='park' WHERE id=?", (rows[f"IMG_{i:04d}.JPG"],))
        for i in range(4, 7):
            con.execute("UPDATE clips SET lat=43.615, lon=-116.202 WHERE id=?", (rows[f"IMG_{i:04d}.JPG"],))
        con.execute("UPDATE clips SET user_verdict='reject' WHERE id=?", (rows["IMG_0001.JPG"],))                      # rejected
        con.execute("UPDATE clips SET set_id=?, similar_to=? WHERE id=?", (rows["IMG_0002.JPG"], rows["IMG_0002.JPG"], rows["IMG_0003.JPG"]))  # a near-duplicate
        con.execute("UPDATE clips SET set_id=? WHERE id=?", (rows["IMG_0002.JPG"], rows["IMG_0002.JPG"]))
    got = photo.albums()
    assert len(got) == 2                       # the stray photo is no album
    boise, park = got                          # newest first
    assert park["title"] == "Yellowstone National Park · July 4, 2025" and park["in_park"] and park["count"] == 4
    assert park["picks"] == [rows["IMG_0000.JPG"], rows["IMG_0002.JPG"]] and park["rejected"] == 1 and park["similar_left_out"] >= 1
    assert boise["title"].startswith("Boise") and boise["count"] == 3 and len(boise["picks"]) == 3 and not boise["in_park"]
    with TestClient(server.app) as c:
        assert len(c.get("/api/photos/albums").json()["albums"]) == 2
        assert c.post("/api/photos/albums/video", json={"ids": []}).status_code == 400
        assert c.post("/api/photos/albums/video", json={"ids": boise["picks"], "music": "loud"}).status_code == 400
        c.post("/api/photos/albums/video", json={"ids": boise["picks"], "title": boise["title"], "music": "none", "shutter": True, "hold": 1})
        for _ in range(400):
            if all(x["status"] in jobs.FINISHED for x in c.get("/api/jobs").json()):
                break
            time.sleep(0.25)
        made = [s for s in c.get("/api/stories").json() if s["title"] == boise["title"]]
        assert len(made) == 1 and abs(made[0]["duration"] - 3) < 0.6 and made[0]["photos"] == 3
    with db.session() as con:
        plan = db.rows(con.execute("SELECT plan FROM stories"))[0]["plan"]
    assert plan["render"]["shutter"] and not plan["tracks"]

