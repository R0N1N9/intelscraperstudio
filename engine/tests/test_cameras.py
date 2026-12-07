"""Telling DJI devices apart: every one of them names its files DJI_0001."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from conftest import ff
from fastapi.testclient import TestClient

from iss import db, ingest, media, server


def test_names():
    assert media.dji_model("encoder: DJI OsmoAction3") == "DJI Osmo Action 3"
    assert media.dji_model("DJI Osmo Action 5 Pro") == "DJI Osmo Action 5 Pro"
    assert media.dji_model("OSMO_POCKET_3") == "DJI Osmo Pocket 3"
    assert media.dji_model("DJIMavic3") == "DJI Mavic 3" and media.dji_model("DJI L2D-20c") == "DJI Mavic 3"
    assert media.dji_model("DJI Mavic 3 Cine") == "DJI Mavic 3 Cine" and media.dji_model("MAVIC AIR 2") == "DJI Mavic Air 2"
    assert media.dji_model("DJIMini3Pro") == "DJI Mini 3 Pro" and media.dji_model("DJI AIR 2S") == "DJI Air 2S"
    assert media.dji_model("DJI FC3411") == "DJI Air 2S" and media.dji_model("DJI Avata 2") == "DJI Avata 2"
    assert media.dji_model("DJI") is None and media.dji_model("an action film") is None and media.dji_model("") is None
    for drone in ("DJI Mavic 3", "DJI drone", "DJI Mini 3 Pro", "DJI Air 2S", "DJI Avata", "DJI FC3582", "My drone"):
        assert media.is_drone(drone), drone
    for other in ("DJI Osmo Action 3", "DJI camera", "DJI Osmo Pocket 3", "Sony A7C", "Apple MacBook Air", "Google Pixel 10", None, ""):
        assert not media.is_drone(other), other


@pytest.fixture()
def dji_cards(cards, tmp_path):
    """An action camera's card (sound, no flight log) and a drone's (no sound)."""
    src = cards["dji"] / "DCIM" / "100MEDIA" / "DJI_0001.MP4"
    action = tmp_path / "ACTION" / "DCIM" / "DJI_001"
    drone = tmp_path / "DRONE" / "DCIM" / "100MEDIA"
    named = tmp_path / "NAMED" / "DCIM" / "DJI_001"
    for d in (action, drone, named):
        d.mkdir(parents=True)
    shutil.copy(src, action / "DJI_0001.MP4")                                            # talking to the camera
    ff(["-i", str(src), "-an", "-c:v", "copy", "-metadata", "title=a", str(action / "DJI_0002.MP4")])            # its timelapse: no sound
    ff(["-i", str(src), "-an", "-c:v", "copy", "-metadata", "title=b", str(drone / "DJI_0001.MP4")])
    ff(["-i", str(src), "-c", "copy", "-metadata", "comment=DJI OsmoAction3", str(named / "DJI_0001.MP4")])
    ff(["-i", str(src), "-an", "-c:v", "copy", "-metadata", "title=c", str(named / "DJI_0002.MP4")])
    return {"action": action, "drone": drone, "named": named}


def test_which_device(cards, dji_cards, home):
    # a flight log beside the file: a drone, model unknown
    with_log = media.inspect(cards["dji"] / "DCIM" / "100MEDIA" / "DJI_0001.MP4")
    assert with_log["camera"] == "DJI drone" and media.is_drone(with_log["camera"])
    # sound and no log: not a drone, and no longer called a Mavic 3
    a1 = media.inspect(dji_cards["action"] / "DJI_0001.MP4")
    assert a1["camera"] == "DJI camera" and not media.is_drone(a1["camera"])
    # alone, a silent DJI video looks like a drone's...
    a2 = media.inspect(dji_cards["action"] / "DJI_0002.MP4")
    assert a2["camera"] == "DJI drone"
    # ...but in a folder with a video that has sound it is the same camera's timelapse
    media.settle_dji([(dji_cards["action"] / "DJI_0001.MP4", a1), (dji_cards["action"] / "DJI_0002.MP4", a2)])
    assert a1["camera"] == a2["camera"] == "DJI camera"
    # a file that names its device settles the whole folder
    n1, n2 = media.inspect(dji_cards["named"] / "DJI_0001.MP4"), media.inspect(dji_cards["named"] / "DJI_0002.MP4")
    assert n1["camera"] == "DJI Osmo Action 3" and n2["camera"] == "DJI drone"
    media.settle_dji([(dji_cards["named"] / "DJI_0001.MP4", n1), (dji_cards["named"] / "DJI_0002.MP4", n2)])
    assert n2["camera"] == "DJI Osmo Action 3"
    # a drone's own card stays a drone
    d1 = media.inspect(dji_cards["drone"] / "DJI_0001.MP4")
    media.settle_dji([(dji_cards["drone"] / "DJI_0001.MP4", d1)])
    assert d1["camera"] == "DJI drone"


def test_index_correct_and_recheck(dji_cards, home, tmp_path):
    res = ingest.index_source(tmp_path)
    assert res["indexed"] == 5
    with db.session() as con:
        cams = {(Path(r["path"]).parent.parent.parent.name, r["src_name"]): r["camera"] for r in con.execute("SELECT * FROM clips")}
    assert cams == {("ACTION", "DJI_0001.MP4"): "DJI camera", ("ACTION", "DJI_0002.MP4"): "DJI camera",
                    ("DRONE", "DJI_0001.MP4"): "DJI drone",
                    ("NAMED", "DJI_0001.MP4"): "DJI Osmo Action 3", ("NAMED", "DJI_0002.MP4"): "DJI Osmo Action 3"}

    # as an older version left it: everything a Mavic 3
    with db.session() as con:
        con.execute("UPDATE clips SET camera='DJI Mavic 3'")
        one = con.execute("SELECT id FROM clips WHERE path LIKE '%ACTION%' AND src_name='DJI_0001.MP4'").fetchone()[0]
        lone = con.execute("SELECT id FROM clips WHERE path LIKE '%DRONE%'").fetchone()[0]
    c = TestClient(server.app)
    r = c.post(f"/api/clips/{one}/camera", json={"camera": "  DJI Osmo  Action 3 ", "folder": True})
    assert r.status_code == 200 and r.json() == {"camera": "DJI Osmo Action 3", "changed": 2, "drone": False}
    assert c.post(f"/api/clips/{one}/camera", json={"camera": " "}).status_code == 400
    assert c.post("/api/clips/99999/camera", json={"camera": "X camera"}).status_code == 404
    assert c.post(f"/api/clips/{lone}/camera", json={"camera": "DJI Mavic 3"}).json()["drone"] is True

    out = ingest.recheck_cameras()
    assert out["checked"] == 2 and out["unreachable"] == 0  # the three you named yourself are left alone
    assert out["changed"] == {"DJI Mavic 3 → DJI Osmo Action 3": 2}
    with db.session() as con:
        after = sorted(r["camera"] for r in con.execute("SELECT camera FROM clips"))
    assert after == ["DJI Mavic 3"] + ["DJI Osmo Action 3"] * 4



def test_damaged_jpeg_is_flagged(home, tmp_path):
    from iss import photo
    d = tmp_path / "card"
    d.mkdir()
    whole = d / "IMG_0001.JPG"
    ff(["-f", "lavfi", "-i", "testsrc2=s=1600x1200", "-frames:v", "1", "-q:v", "2", str(whole)])
    data = whole.read_bytes()
    (d / "IMG_0002.JPG").write_bytes(data[: len(data) * 2 // 3])          # stopped part-way through writing
    (d / "IMG_0003.JPG").write_bytes(data + b"\\x00\\x00ftypmp42 a motion clip a phone adds after the picture")
    assert not media.jpeg_cut_short(whole) and not media.jpeg_cut_short(d / "IMG_0003.JPG")
    assert media.jpeg_cut_short(d / "IMG_0002.JPG") and not media.jpeg_cut_short(d / "missing.jpg")
    res = ingest.index_source(d)
    for cid in res["clip_ids"]:
        photo.analyze_photo(cid)
    with db.session() as con:
        got = {r["src_name"]: r for r in db.rows(con.execute("SELECT * FROM clips"))}
    bad = got["IMG_0002.JPG"]
    assert bad["status"] == "analyzed" and bad["verdict"] == "reject" and bad["score"] <= 20
    assert bad["metrics"]["damaged"] is True and bad["reasons"][0] == photo.DAMAGED
    for ok in ("IMG_0001.JPG", "IMG_0003.JPG"):
        assert not got[ok]["metrics"].get("damaged") and photo.DAMAGED not in got[ok]["reasons"]


def test_shaky_clip_with_a_steady_moment(home, tmp_path):
    """Run-and-gun: the camera shakes on the way in, settles for a few seconds, and the take ends."""
    from conftest import make_clip
    from iss import analyze, config
    card = tmp_path / "card"
    still = str(tmp_path / "scene.png")
    ff(["-f", "lavfi", "-i", "testsrc2=s=960x540", "-frames:v", "1", still])
    shake = "crop=640:360:160+60*(random(1)-0.5)*lt(t\\,5):90+44*(random(2)-0.5)*lt(t\\,5)"
    make_clip(card / "C0001.MP4", still, shake, d=8)
    res = ingest.index_source(card)
    analyze.analyze_many(res["clip_ids"])
    with db.session() as con:
        c = db.row(con.execute("SELECT * FROM clips").fetchone())
    m = c["metrics"]
    assert m["steady"] < 60 <= m["best_steady"], m
    assert c["best_start"] >= 4.5 and c["best_end"] <= 8.01 and c["best_end"] - c["best_start"] >= 1.5, (c["best_start"], c["best_end"])
    assert c["verdict"] != "reject" and "Shaky overall, but steady in its best moment" in c["reasons"]
    strict = analyze.judge(m, c["duration"], "whole")
    assert strict[0] < c["score"] and any("shak" in r.lower() for r in strict[2])

    # a catalog scored under the old rule, without the newer measurement
    old = {k: v for k, v in m.items() if k != "best_steady"}
    with db.session() as con:
        con.execute("UPDATE clips SET metrics=?, score=?, verdict=?, reasons=?, user_verdict='reject'",
                    (db.dumps(old), strict[0], strict[1], db.dumps(strict[2])))
    out = analyze.rejudge()
    with db.session() as con:
        again = db.row(con.execute("SELECT * FROM clips").fetchone())
    assert out["clips"] == 1 and again["score"] > strict[0] and again["user_verdict"] == "reject"  # your call stays
    c2 = TestClient(server.app)
    assert c2.put("/api/config", json={"shake_rule": "sideways"}).status_code == 400
    assert c2.put("/api/config", json={"shake_rule": "whole"}).status_code == 200
    with db.session() as con:
        assert con.execute("SELECT score FROM clips").fetchone()[0] == strict[0]
    vids = c2.get("/api/clips/videos").json()
    assert len(vids) == 1 and vids[0]["shoot_name"] and vids[0]["final"] == "reject"

    # export that clip straight from Review: its best moment as a new file, the original untouched
    from iss import jobs
    config.save({"stories_root": str(tmp_path / "Stories")})
    src = Path(c["path"]).read_bytes()

    def wait(job):
        for _ in range(900):
            j = jobs.get(job["id"])
            if j["status"] in jobs.FINISHED:
                return j
            __import__("time").sleep(0.2)

    assert c2.post(f"/api/clips/{c['id']}/export", json={"part": "middle"}).status_code == 400
    assert c2.post("/api/clips/99999/export", json={}).status_code == 404
    j = wait(c2.post(f"/api/clips/{c['id']}/export", json={"part": "best", "aspect": "9:16"}).json())
    assert j["status"] == "done", j
    out = Path(j["result"]["path"])
    assert out.parent == tmp_path / "Stories" / "Clips" and out.name == "C0001 best moment vertical.mp4"
    info = media.inspect(out)
    assert (info["width"], info["height"]) == (1080, 1920)
    assert abs(info["duration"] - (c["best_end"] - c["best_start"])) < 0.3 and abs(j["result"]["seconds"] - info["duration"]) < 0.3
    j = wait(c2.post(f"/api/clips/{c['id']}/export", json={"part": "whole"}).json())
    assert j["status"] == "done" and abs(media.inspect(Path(j["result"]["path"]))["duration"] - 8) < 0.3
    assert c2.post("/api/exports/reveal", json={"path": c["path"]}).status_code == 404   # only the app's own exports
    assert Path(c["path"]).read_bytes() == src


def test_film_first_then_photo_compilations_and_recut(cards, home, tmp_path):
    from iss import config, jobs, music, story
    drive = tmp_path / "SSD"
    shutil.copytree(cards["sony"], drive / "A7C")
    shutil.copytree(cards["dji"], drive / "Mavic")
    pics = drive / "Phone"
    pics.mkdir()
    for i in range(4):  # a photo-only shoot, months earlier
        ff(["-f", "lavfi", "-i", f"testsrc2=s=1600x1200,hue=h={i * 70}", "-frames:v", "1", "-q:v", "2", str(pics / f"IMG_000{i}.JPG")])
        import os
        os.utime(pics / f"IMG_000{i}.JPG", (1750000000 + i * 60, 1750000000 + i * 60))
    song = tmp_path / "music" / "song.wav"
    song.parent.mkdir()
    ff(["-f", "lavfi", "-i", "sine=f=220:d=40", "-af", "volume=0.5*(1+0.9*sin(2*PI*2*t)):eval=frame", str(song)])
    music.import_folder(song.parent)

    res = story.drive_pipeline(drive)
    assert len(res["stories"]) == 1 and res["photo_shoots_waiting"] == 1  # film first: the photo shoot waits
    c = TestClient(server.app)
    assert c.get("/api/stories/photo-reels").json() == {"waiting": 1}
    made = story.photo_reels()
    assert len(made["stories"]) == 1 and c.get("/api/stories/photo-reels").json() == {"waiting": 0}
    with db.session() as con:
        reel = db.row(con.execute("SELECT * FROM stories ORDER BY id DESC").fetchone())
        tid = con.execute("SELECT id FROM tracks").fetchone()[0]
    assert all(s["kind"] == "photo" for sc in reel["plan"]["scenes"] for s in sc["segments"])
    assert not reel["plan"]["render"].get("shutter")

    def wait(job):
        for _ in range(600):
            j = jobs.get(job["id"])
            if j["status"] in jobs.FINISHED:
                return j
            __import__("time").sleep(0.2)

    # the same reel again, with the shutter sound and a cut on every bar
    assert c.post(f"/api/stories/{reel['id']}/recut", json={"sync": "sideways"}).status_code == 400
    assert c.post(f"/api/stories/{reel['id']}/recut", json={"sync": "marks"}).status_code == 400  # no marks tapped yet
    assert c.post("/api/stories/9999/recut", json={}).status_code == 404
    j = wait(c.post(f"/api/stories/{reel['id']}/recut", json={"sync": "bar", "shutter": True}).json())
    assert j["status"] == "done", j
    with db.session() as con:
        again = db.row(con.execute("SELECT * FROM stories ORDER BY id DESC").fetchone())
    p = again["plan"]
    assert again["id"] != reel["id"] and p["render"]["shutter"] is True and p["sync"] == "bar" and p["edited_from"] == reel["id"]
    same = lambda pl: [s["clip_id"] for sc in pl["scenes"] for s in sc["segments"]]
    assert same(p) == same(reel["plan"])
    # on marks you tapped
    music.set_marks(tid, [2.0, 4.5, 6.0, 9.0])
    j = wait(c.post(f"/api/stories/{again['id']}/recut", json={"sync": "marks"}).json())
    assert j["status"] == "done", j
    with db.session() as con:
        marked = db.row(con.execute("SELECT * FROM stories ORDER BY id DESC").fetchone())
    assert marked["plan"]["sync"] == "marks" and marked["plan"]["render"]["shutter"] is True  # kept from before
    cuts = [round(sum(s["length"] for s in [x for sc in marked["plan"]["scenes"] for x in sc["segments"]][:k]), 2) for k in (1, 2, 3)]
    assert cuts == [2.0, 4.5, 6.0], cuts


def test_song_variety_and_change_song(cards, home, tmp_path):
    from iss import jobs, music, story
    # where in a song a video starts: the beginning, unless a later section is clearly livelier or the start is taken
    quiet_then_loud = {"duration": 200, "energy": [0.2] * 60 + [0.9] * 80 + [0.3] * 60,
                       "sections": [{"start": 0}, {"start": 60}, {"start": 140}]}
    even = {"duration": 200, "energy": [0.5] * 200, "sections": [{"start": 0}, {"start": 60}, {"start": 140}]}
    assert story.best_part(quiet_then_loud, 30) == 60
    assert story.best_part(even, 30) == 0 and story.best_part(even, 30, used=[0.4]) in (60, 140)
    assert story.best_part(even, 30, used=[0.4, 60.0]) == 140
    assert story.best_part({"duration": 40, "energy": [0.1] * 20 + [0.9] * 20, "sections": [{"start": 20}]}, 30) == 0  # too short to move
    assert story.tempo_for(1.5) > story.tempo_for(3.0) > story.tempo_for(6.0) and 70 <= story.tempo_for(30) and story.tempo_for(0.2) <= 160

    drive = tmp_path / "SSD"
    shutil.copytree(cards["sony"], drive / "A7C")
    shutil.copytree(cards["dji"], drive / "Mavic")
    songs = tmp_path / "music"
    songs.mkdir()
    for name, hz in (("slow.wav", 1.2), ("fast.wav", 2.2)):
        ff(["-f", "lavfi", "-i", "sine=f=220:d=40", "-af", f"volume=0.5*(1+0.9*sin(2*PI*{hz}*t)):eval=frame", str(songs / name)])
    music.import_folder(songs)
    res = story.drive_pipeline(drive)
    assert len(res["stories"]) == 1
    with db.session() as con:
        first = db.row(con.execute("SELECT * FROM stories").fetchone())
        ids = [r[0] for r in con.execute("SELECT id FROM tracks")]
    used = first["plan"]["track"]["id"]
    assert len(ids) == 2 and story.song_uses() == {used: [first["plan"]["track"]["offset"]]}
    # the next automatic story does not reach for the same song again
    again = story.plan_story(first["shoot_id"])
    assert again["track"]["id"] != used

    c = TestClient(server.app)

    def wait(job):
        for _ in range(600):
            j = jobs.get(job["id"])
            if j["status"] in jobs.FINISHED:
                return j
            __import__("time").sleep(0.2)
    j = wait(c.post(f"/api/stories/{first['id']}/recut", json={"track_id": 0}).json())  # "pick a different one for me"
    assert j["status"] == "done", j
    with db.session() as con:
        new = db.row(con.execute("SELECT * FROM stories ORDER BY id DESC").fetchone())
    assert new["plan"]["track"]["id"] != used and new["plan"]["edited_from"] == first["id"]
    assert [s["clip_id"] for sc in new["plan"]["scenes"] for s in sc["segments"]] == [s["clip_id"] for sc in first["plan"]["scenes"] for s in sc["segments"]]
    assert wait(c.post(f"/api/stories/{first['id']}/recut", json={"track_id": used}).json())["status"] == "done"
    assert c.post(f"/api/stories/{first['id']}/recut", json={"track_id": 99999}).status_code == 400


def test_stories_by_what_they_are_made_of(cards, home, tmp_path):
    """Film only, photos only, or film with photos woven in; and the list says which is which."""
    from iss import analyze, config, jobs, photo, story
    config.save({"stories_root": str(tmp_path / "Stories")})
    card = tmp_path / "mix"
    shutil.copytree(cards["sony"], card / "A7C")
    for i in range(3):
        ff(["-f", "lavfi", "-i", f"testsrc2=s=1600x1200,hue=h={i * 90}", "-frames:v", "1", "-q:v", "2", str(card / f"IMG_000{i}.JPG")])
    res = ingest.index_source(card)
    analyze.analyze_many(res["clip_ids"])
    with db.session() as con:
        con.execute("UPDATE clips SET user_verdict='keep'")
        cs = db.rows(con.execute("SELECT * FROM clips"))
        sid = cs[0]["shoot_id"]
        con.execute("UPDATE clips SET shoot_id=?", (sid,))
    vids = [c for c in cs if c["kind"] == "video"]
    assert len(vids) >= 2 and sum(c["kind"] == "photo" for c in cs) == 3

    def kinds(plan):
        return [s["kind"] for sc in plan["scenes"] for s in sc["segments"]]

    assert set(kinds(story.plan_story(sid, use="video", music=False))) == {"video"}
    assert set(kinds(story.plan_story(sid, use="photos", music=False))) == {"photo"}
    both = story.plan_story(sid, use="both", music=False)
    k = kinds(both)
    assert k[0] == "video" and k[-1] == "video" and "photo" in k, k
    assert story.made_of(both)["made_of"] == "both" and story.made_of(both)["photos"] == k.count("photo")
    # woven: with more clips than photos no two photos touch
    segs = [{"kind": "video", "n": i} for i in range(5)] + [{"kind": "photo", "n": i} for i in range(3)]
    w = [s["kind"][0] for s in story.weave(segs)]
    assert w[0] == "v" and w[-1] == "v" and "pp" not in "".join(w) and w.count("p") == 3, w
    assert [s["n"] for s in story.weave(segs) if s["kind"] == "photo"] == [0, 1, 2]
    with pytest.raises(ValueError):
        story.plan_story(sid, use="sideways")

    c = TestClient(server.app)

    def wait(job):
        for _ in range(900):
            j = jobs.get(job["id"])
            if j["status"] in jobs.FINISHED:
                return j
            __import__("time").sleep(0.2)

    assert c.post(f"/api/shoots/{sid}/story", json={"use": "sideways"}).status_code == 400
    for use in ("both", "photos"):
        j = wait(c.post(f"/api/shoots/{sid}/story", json={"use": use, "music": False}).json())
        assert j["status"] == "done", j
    listed = c.get("/api/stories").json()
    assert [s["made_of"] for s in listed] == ["photos", "both"] and listed[1]["videos"] and listed[1]["photos"]
    with db.session() as con:
        con.execute("UPDATE clips SET user_verdict='reject' WHERE kind='photo'")
    assert c.post(f"/api/shoots/{sid}/story", json={"use": "both"}).status_code == 400   # nothing to weave in


def test_indexing_makes_video_only_stories_unless_told_otherwise(cards, home, tmp_path):
    from iss import config, story
    config.save({"stories_root": str(tmp_path / "Stories")})
    card = tmp_path / "mix"
    shutil.copytree(cards["sony"], card / "A7C")
    shutil.copytree(cards["dji"], card / "DJI")
    for i in range(3):   # photos taken in the same hour as the clips
        f = card / f"IMG_000{i}.JPG"
        ff(["-f", "lavfi", "-i", f"testsrc2=s=1600x1200,hue=h={i * 90}", "-frames:v", "1", "-q:v", "2", str(f)])
    res = story.drive_pipeline(card)
    assert res["stories"], res["story_notes"]
    c = TestClient(server.app)
    listed = c.get("/api/stories").json()
    assert listed and all(s["made_of"] == "video" and not s["photos"] for s in listed)
    assert c.put("/api/config", json={"index_story_use": "sideways"}).status_code == 400
    assert c.put("/api/config", json={"index_story_use": "both"}).status_code == 200
    assert config.load()["index_story_use"] == "both"


def test_device_kinds_and_choosing_what_to_index(cards, dji_cards, home, tmp_path):
    """Phones, drones, action cameras and cameras are told apart; indexing can take only some of them."""
    from iss import find
    kinds = {"Apple iPhone 16 Pro": "phone", "Google Pixel 10": "phone", "samsung SM-S918B": "phone",
             "Sony ILCE-7CM2": "camera", "DJI Mavic 3": "drone", "DJI Osmo Action 3": "action",
             "GoPro HERO12 Black": "action", "Unknown camera": "unknown", None: "unknown", "Canon EOS R5": "camera"}
    assert {n: media.device_kind(n) for n in kinds} == kinds
    drive = tmp_path / "drive"
    shutil.copytree(cards["sony"], drive / "A7C")
    shutil.copytree(dji_cards["action"], drive / "ACTION")
    shutil.copytree(cards["dji"], drive / "DRONE")
    c = TestClient(server.app)
    assert c.post("/api/index", json={"path": str(drive), "kinds": ["boats"]}).status_code == 400
    assert c.post("/api/index", json={"path": str(drive), "kinds": []}).status_code == 400
    assert c.post("/api/index", json={"path": str(drive), "steps": ["polish"]}).status_code == 400
    assert c.post("/api/index", json={"path": str(drive), "steps": []}).status_code == 400
    first = ingest.index_source(drive, kinds=["action"])
    with db.session() as con:
        cams = {r[0] for r in con.execute("SELECT camera FROM clips")}
    assert first["indexed"] and {media.device_kind(x) for x in cams} == {"action"}
    assert first["left_out"] and "action" not in first["left_out"] and sum(first["left_out"].values()) >= 5
    rest = ingest.index_source(drive)   # later, everything else; what is already in is not taken twice
    # (one drone file is a copy of an action-camera file, and a copy is never taken in twice)
    assert sum(first["left_out"].values()) - 1 <= rest["indexed"] <= sum(first["left_out"].values()) and not rest["left_out"]
    over = c.get("/api/find/overview").json()
    assert set(over["device_kinds"]) == set(media.DEVICE_KINDS) and {d["sort"] for d in over["devices"]} >= {"action", "camera"}
    got = c.get("/api/find", params={"sort": "action"}).json()
    assert got["total"] == first["indexed"] and all(media.device_kind(i["camera"]) == "action" for i in got["items"])
    assert find.search(sort="phone")["total"] == 0


def test_device_mix_footage_around_a_subject_and_nearby_footage(cards, home, tmp_path):
    from iss import analyze, config, find, story

    def clip(i, cam, kind="video", score=70):
        return {"id": i, "kind": kind, "camera": cam, "score": score}
    pool = [clip(i, "Sony ILCE-7CM2", score=60 + i) for i in range(1, 9)] + [clip(i, "DJI Mavic 3", score=50 + i) for i in range(11, 21)] \
        + [clip(31, "Apple iPhone 16 Pro"), clip(41, "Sony ILCE-7CM2", kind="photo")]
    kinds = lambda cs: [media.device_kind(c["camera"]) for c in cs if c["kind"] == "video"]  # noqa: E731
    notes = []
    auto = story.apply_mix(pool, {"mode": "auto"}, notes)
    assert kinds(auto).count("camera") == 8 and kinds(auto).count("phone") == 1 and kinds(auto).count("drone") == 2   # a couple of establishing shots
    assert {c["id"] for c in auto if media.device_kind(c["camera"]) == "drone"} == {19, 20} and "Drone shots kept" in notes[0]   # the best two
    assert any(c["kind"] == "photo" for c in auto)                                     # photos are not touched
    assert story.apply_mix(pool, {"mode": "asis"}) == pool and story.apply_mix(pool, None) == auto
    assert set(kinds(story.apply_mix(pool, {"mode": "drone"}))) == {"drone"}
    assert set(kinds(story.apply_mix(pool, {"mode": "phone"}))) == {"phone"}
    half = kinds(story.apply_mix(pool, {"mode": "custom", "weights": {"camera": 50, "drone": 50}}))
    assert half.count("camera") == half.count("drone") == 8 and "phone" not in half
    some = kinds(story.apply_mix(pool, {"mode": "custom", "weights": {"camera": 80, "drone": 20, "action": 50}}))   # no action camera here
    assert some.count("camera") == 8 and some.count("drone") == 2
    only_drone = [c for c in pool if media.device_kind(c["camera"]) == "drone"]
    assert story.apply_mix(only_drone, {"mode": "auto"}) == only_drone                 # a drone trip stays a drone trip
    for bad in ({"mode": "sideways"}, {"mode": "custom", "weights": {}}):
        with pytest.raises(ValueError):
            story.clean_mix(bad)
    with pytest.raises(ValueError):
        story.apply_mix(only_drone, {"mode": "phone"})

    config.save({"stories_root": str(tmp_path / "Stories")})
    drive = tmp_path / "drive"
    shutil.copytree(cards["sony"], drive / "A7C")
    shutil.copytree(cards["dji"], drive / "DRONE")
    res = ingest.index_source(drive)
    analyze.analyze_many(res["clip_ids"])
    with db.session() as con:
        con.execute("UPDATE clips SET user_verdict='keep'")
        cs = db.rows(con.execute("SELECT * FROM clips ORDER BY recorded_at"))
    c = TestClient(server.app)
    assert c.put("/api/config", json={"story_mix": {"mode": "sideways"}}).status_code == 400
    assert c.put("/api/config", json={"story_mix": {"mode": "custom", "weights": {"camera": 60, "drone": 40}}}).status_code == 200
    assert config.load()["story_mix"]["weights"]["drone"] == 40
    config.save({"story_mix": {"mode": "camera"}})
    plan = story.plan_story(cs[0]["shoot_id"], music=False)
    used = {s["clip_id"] for sc in plan["scenes"] for s in sc["segments"]}
    assert used and all(media.device_kind(x["camera"]) == "camera" for x in cs if x["id"] in used)
    picked = story.plan_story(None, music=False, clip_ids=[x["id"] for x in cs])       # hand-picked: used as picked
    assert any(media.is_drone(x["camera"]) for x in cs if x["id"] in {s["clip_id"] for sc in picked["scenes"] for s in sc["segments"]})
    assert c.post("/api/find/story", json={"ids": [x["id"] for x in cs], "mix": {"mode": "boats"}}).status_code == 400

    # a subject, and what was shot around it
    drone = next(x for x in cs if media.is_drone(x["camera"]))
    with db.session() as con:
        con.execute("UPDATE shoots SET name='Sourdough morning' WHERE id=?", (drone["shoot_id"],))
        con.execute("UPDATE clips SET shoot_id=NULL WHERE id!=?", (drone["id"],))
        other = con.execute("INSERT INTO shoots(name, started_at) VALUES ('Kitchen', ?)", (cs[0]["recorded_at"],)).lastrowid
        con.execute("UPDATE clips SET shoot_id=? WHERE id!=?", (other, drone["id"]))
    alone = find.search("sourdough")
    assert alone["total"] == 1 and not alone["around"]
    near = find.search("sourdough", around="60")
    assert near["around"] and near["total"] == len(cs) and near["items"][0]["at"] <= near["items"][-1]["at"]
    assert sum(i["why"].startswith("Shot within") for i in near["items"]) == len(cs) - 1
    assert find.search("sourdough", around="1")["total"] < len(cs)
    assert find.search("sourdough", around="shoot")["total"] == 1                       # nothing else is in that shoot
    assert c.get("/api/find", params={"q": "sourdough", "around": "soon"}).status_code == 400

    # the editor's "more footage": what was shot around a story, from any shoot
    st = story.render_story(story.plan_story(None, music=False, clip_ids=[x["id"] for x in cs if not media.is_drone(x["camera"])][:2]))
    got = c.get(f"/api/stories/{st['id']}/nearby", params={"hours": 2}).json()
    assert 2 < got["total"] <= len(cs) and sum(x["used"] for x in got["clips"]) == 2
    assert "camera" in {x["sort"] for x in got["clips"]} and all(x["usable"] for x in got["clips"])
    assert c.get("/api/stories/99999/nearby").status_code == 404


    # more footage of one kind for a story, from around its time
    more = story.add_footage(st["id"], "drone", count=1)
    ids = [s["clip_id"] for sc in more["scenes"] for s in sc["segments"]]
    assert len(ids) == 3 and len(more["added"]) == 1 and media.is_drone(next(x for x in cs if x["id"] == more["added"][0])["camera"])
    assert "more drone clip added" in more["notes"][0] and more["edited_from"] == st["id"]
    when = {x["id"]: ingest.to_dt(x["recorded_at"]) for x in cs}
    assert [when[i] for i in ids] == sorted(when[i] for i in ids)                        # set where it belongs in time
    assert c.post(f"/api/stories/{st['id']}/more", json={"sort": "phone"}).status_code == 400   # there is none
    assert c.post(f"/api/stories/{st['id']}/more", json={"sort": "boat"}).status_code == 400
    assert c.post("/api/stories/99999/more", json={"sort": "drone"}).status_code == 404
    job = c.post(f"/api/stories/{st['id']}/more", json={"sort": "drone", "count": 2}).json()
    assert job["kind"] == "story"
    from iss import jobs
    for _ in range(900):
        j = jobs.get(job["id"])
        if j["status"] in jobs.FINISHED:
            break
        __import__("time").sleep(0.2)
    assert j["status"] == "done" and j["result"]["clips"] == 4, j


def test_taking_in_only_a_stretch_of_time(cards, home, tmp_path):
    drive = tmp_path / "drive"
    shutil.copytree(cards["sony"], drive / "A7C")
    shutil.copytree(cards["dji"], drive / "DRONE")
    c = TestClient(server.app)
    seen = c.get("/api/source/times", params={"path": str(drive)}).json()
    assert seen["files"] >= len(seen["times"]) >= 2 and seen["times"] == sorted(seen["times"])
    assert c.get("/api/source/times", params={"path": str(tmp_path / "nowhere")}).status_code == 400
    assert c.post("/api/index", json={"path": str(drive), "since": 20, "until": 10}).status_code == 400
    assert c.post("/api/import", json={"path": str(drive), "since": 20, "until": 10}).status_code == 400

    everything = ingest.index_source(drive, since=0, until=1)                        # nothing was recorded in 1970
    assert everything["indexed"] == 0 and everything["outside"] >= 2
    with db.session() as con:
        assert con.execute("SELECT COUNT(*) FROM clips").fetchone()[0] == 0
    first = ingest.index_source(drive)                                               # then everything
    with db.session() as con:
        at = sorted(ingest.to_dt(r[0]).timestamp() for r in con.execute("SELECT recorded_at FROM clips"))
        con.execute("DELETE FROM clips")
        con.execute("DELETE FROM shoots")
    assert first["outside"] == 0 and len(at) == first["indexed"] >= 3
    cut = at[len(at) // 2]
    late = ingest.index_source(drive, since=cut)                                     # the later part only
    assert late["indexed"] == sum(t >= cut for t in at) and late["outside"] == sum(t < cut for t in at)
    rest = ingest.index_source(drive, until=cut - 1)                                 # the rest comes in afterwards
    assert rest["indexed"] == sum(t < cut for t in at) and rest["outside"] == 0

    lib = tmp_path / "lib"
    from iss import config
    config.save({"library_root": str(lib), "backup_root": ""})
    with db.session() as con:
        con.execute("DELETE FROM clips")
        con.execute("DELETE FROM shoots")
    got = ingest.import_source(drive, since=cut)
    assert got["imported"] == late["indexed"] and got["outside"] == late["outside"]


def test_index_analyze_and_make_videos_one_step_at_a_time(home, cards, tmp_path):
    from iss import story
    root = tmp_path / "drive"
    shutil.copytree(cards["sony"], root)
    r = story.drive_pipeline(root, steps=["index"])
    n = r["indexed"]
    assert n >= 3 and r["waiting"] == n and not r["analysis"] and not r["stories"]
    with db.session() as con:
        assert {x[0] for x in con.execute("SELECT status FROM clips")} == {"imported"}
    r = story.drive_pipeline(root, steps=["stories"])       # nothing is analyzed yet, so there is nothing to cut
    assert not r["stories"] and r["waiting"] == n
    r = story.drive_pipeline(root, steps=["analyze"])
    assert r["indexed"] == 0 and len(r["analysis"]) == n and r["waiting"] == 0
    with db.session() as con:
        assert {x[0] for x in con.execute("SELECT status FROM clips")} == {"analyzed"}
        con.execute("UPDATE clips SET user_verdict='keep'")
        assert not con.execute("SELECT 1 FROM stories").fetchone()
    r = story.drive_pipeline(root, steps=["stories"])
    assert len(r["stories"]) == 1 and r["steps"] == ["stories"]
    with pytest.raises(ValueError):
        story.drive_pipeline(root, steps=["polish"])


def test_automatic_videos_over_several_shoots_and_at_a_length(home, cards, tmp_path):
    from iss import config, story
    root = tmp_path / "drive"
    shutil.copytree(cards["sony"], root)
    story.drive_pipeline(root, steps=["index", "analyze"])
    with db.session() as con:
        ids = [r[0] for r in con.execute("SELECT id FROM clips WHERE kind='video' AND status='analyzed' ORDER BY id")]
        con.execute("UPDATE clips SET user_verdict='keep', similar_to=NULL")
        first = con.execute("SELECT shoot_id FROM clips WHERE id=?", (ids[0],)).fetchone()[0]
        con.execute("UPDATE shoots SET started_at='2025-07-04T10:00:00+00:00' WHERE id=?", (first,))
        second = con.execute("INSERT INTO shoots (name, started_at) VALUES ('Later', '2025-07-06T10:00:00+00:00')").lastrowid
        far = con.execute("INSERT INTO shoots (name, started_at) VALUES ('Far', '2025-09-01T10:00:00+00:00')").lastrowid
        con.execute("UPDATE clips SET recorded_at='2025-07-04T10:00:00+00:00'")
        con.execute("UPDATE clips SET shoot_id=?, recorded_at='2025-07-06T10:00:00+00:00' WHERE id IN (?, ?)", (second, ids[-1], ids[-2]))
    assert story.span_groups([far, second, first], 0) == [[first], [second], [far]]
    assert story.span_groups([far, second, first], 1) == [[first], [second], [far]]
    assert story.span_groups([far, second, first], 3) == [[first, second], [far]]
    assert story.span_groups([far, second, first], 90) == [[first, second, far]]
    res = story.stories_for_shoots({first, second}, {}, span_days=3, seconds=6)
    assert len(res["stories"]) == 1 and res["stories"][0]["title"] == "Jul 4 – Jul 6, 2025"
    assert res["stories"][0]["duration"] <= 8
    with db.session() as con:
        plan = db.row(con.execute("SELECT plan FROM stories WHERE id=?", (res["stories"][0]["id"],)).fetchone())["plan"]
    used = {s["clip_id"] for sc in plan["scenes"] for s in sc["segments"]}
    assert used & {ids[-1], ids[-2]} and used - {ids[-1], ids[-2]}        # footage of both shoots
    assert any("2 shoots" in n for n in plan["notes"])
    config.save({"story_span_days": 0, "story_seconds": 0})
    own = story.stories_for_shoots({first, second}, {})                 # the setting: each shoot its own video
    assert all(s["shoot_id"] in (first, second) for s in own["stories"]) and own["stories"]
    c = TestClient(server.app)
    assert c.put("/api/config", json={"story_span_days": 7, "story_seconds": 60}).status_code == 200
    assert config.load()["story_span_days"] == 7 and config.load()["story_seconds"] == 60
    assert c.put("/api/config", json={"story_span_days": -1}).status_code == 400
    assert c.put("/api/config", json={"story_seconds": 2}).status_code == 400
    assert c.post("/api/index", json={"path": str(root), "span_days": 999}).status_code == 400
    assert c.post("/api/index", json={"path": str(root), "use": "paintings"}).status_code == 400
    assert c.put("/api/config", json={"index_story_use": "photos"}).status_code == 200
    none = story.stories_for_shoots({first, second}, {})        # photos only, and these shoots hold no photos
    assert not none["stories"]
    assert story.stories_for_shoots({first}, {}, span_days=0, use="video")["stories"]
    with pytest.raises(ValueError):
        story.stories_for_shoots({first}, {}, use="paintings")
    # shape and style of automatic videos
    assert c.put("/api/config", json={"story_shapes": "round"}).status_code == 400 and c.put("/api/config", json={"story_style": "opera"}).status_code == 400
    assert story.style_amount("vlog") == "little" and story.style_amount("raw") == "none" and story.style_amount("cinematic") in ("breaks", "full", "vary")
    assert c.put("/api/config", json={"story_shapes": "tall", "story_style": "raw", "index_story_use": "video"}).status_code == 200
    upright = story.stories_for_shoots({first}, {}, span_days=0)       # only vertical reels, and this shoot has no vertical film
    assert not upright["stories"] and "vertical" in upright["story_notes"][0]
    assert c.put("/api/config", json={"story_shapes": "wide"}).status_code == 200
    raw = story.stories_for_shoots({first}, {}, span_days=0)["stories"]
    with db.session() as con:
        made = db.row(con.execute("SELECT track_id, plan FROM stories WHERE id=?", (raw[0]["id"],)).fetchone())
    assert made["track_id"] is None and made["plan"]["render"]["music_amount"] == "none"
    assert c.put("/api/config", json={"story_shapes": "both", "story_style": "cinematic"}).status_code == 200

