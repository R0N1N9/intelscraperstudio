import json
import subprocess
import time
from pathlib import Path

from conftest import ff, synth_song
from iss import analyze, config, db, ingest, story


def snapshot(root: Path) -> dict:
    return {str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns) for p in sorted(root.rglob("*"))}


def probe(path: str) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
                         capture_output=True, check=True).stdout
    return json.loads(out)


def clip(minute: float, lat=None, lon=None, duration=5.0) -> dict:
    h, m = divmod(int(minute), 60)
    return {"recorded_at": f"2026-11-14T{10 + h:02d}:{m:02d}:00+00:00", "lat": lat, "lon": lon, "duration": duration}


def test_scenes_split_on_time_and_place():
    here, far = (36.371, -121.902), (36.400, -121.902)  # about 3 km apart
    clips = [clip(0, *here), clip(5, *here), clip(10, *far), clip(12), clip(60), clip(61, *far)]
    scenes = story.split_scenes(clips, gap_minutes=20)
    assert [len(s) for s in scenes] == [2, 2, 2]
    assert story.distance_m(*here, *far) > 3000


def test_index_in_place_leaves_the_drive_untouched(cards, home):
    drive = cards["sony"].parent  # both cards, as folders on one "drive"
    before = snapshot(drive)
    res = ingest.index_source(drive)
    assert res["indexed"] == 7
    with db.session() as con:
        clips = db.rows(con.execute("SELECT * FROM clips"))
        assert con.execute("SELECT COUNT(*) FROM shoots").fetchone()[0] == 1
    assert all(c["linked"] and c["path"].startswith(str(drive)) and c["hash"].startswith("q") for c in clips)
    assert not Path(config.load()["library_root"]).exists()  # nothing was copied
    again = ingest.index_source(drive)
    assert again["indexed"] == 0 and again["skipped"] == 7
    analyze.analyze_many(res["clip_ids"])
    assert snapshot(drive) == before  # no thumbnails, previews or sidecars written next to the footage


def test_index_follows_a_drive_that_moved(cards, home, tmp_path):
    import shutil
    a, b = tmp_path / "E", tmp_path / "F"
    shutil.copytree(cards["dji"], a)
    assert ingest.index_source(a)["indexed"] == 2
    a.rename(b)  # same drive, new letter
    res = ingest.index_source(b)
    assert res["indexed"] == 0 and res["relinked"] == 2
    with db.session() as con:
        assert all(r["path"].startswith(str(b)) for r in con.execute("SELECT path FROM clips"))


def test_story_from_a_drive(cards, home, tmp_path):
    drive = cards["sony"].parent
    before = snapshot(drive)
    music_dir = tmp_path / "music"
    music_dir.mkdir()
    synth_song(music_dir / "song.wav", bpm=120, seconds=40)
    from iss import music
    music.import_folder(music_dir)

    res = story.drive_pipeline(drive)
    assert res["indexed"] == 7 and len(res["stories"]) == 1, res["story_notes"]
    made = res["stories"][0]
    out = Path(made["path"])
    assert out.exists() and Path(config.load()["stories_root"]) in out.parents
    assert snapshot(drive) == before

    with db.session() as con:
        row = db.row(con.execute("SELECT * FROM stories").fetchone())
    plan = row["plan"]
    names = [s["name"] for sc in plan["scenes"] for s in sc["segments"]]
    assert names[0].startswith("DJI_")  # opens on the aerial
    assert not {"C0002.MP4", "C0003.MP4", "C0004.MP4"} & set(names)  # shaky, blurry, accidental
    assert len({"C0001.MP4", "C0005.MP4"} & set(names)) == 1  # one of the duplicate takes
    assert plan["track"]["title"]

    info = probe(str(out))
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"]) == (1920, 1080)
    assert any(s["codec_type"] == "audio" for s in info["streams"])
    assert abs(float(info["format"]["duration"]) - made["duration"]) < 0.3
    assert abs(made["duration"] - sum(s["length"] for sc in plan["scenes"] for s in sc["segments"])) < 0.05

    # Running again makes no duplicate story.
    assert story.drive_pipeline(drive)["stories"] == []


def test_story_fits_target_and_includes_photos(cards, home, tmp_path):
    import shutil
    drive = tmp_path / "SSD"
    shutil.copytree(cards["dji"], drive / "trip" / "drone")
    ff(["-f", "lavfi", "-i", "testsrc2=s=1200x1600", "-frames:v", "1", str(drive / "trip" / "IMG_0001.JPG")])
    import os
    from datetime import datetime
    shot = datetime.fromisoformat("2026-11-14T18:26:00-08:00").timestamp()  # between the two drone clips
    os.utime(drive / "trip" / "IMG_0001.JPG", (shot, shot))
    res = story.drive_pipeline(drive, stories=False)
    assert res["indexed"] == 3 and res["stories"] == []
    with db.session() as con:
        sid = con.execute("SELECT id FROM shoots").fetchone()[0]
    plan = story.plan_story(sid, target=6, music=False)
    kinds = [s["kind"] for sc in plan["scenes"] for s in sc["segments"]]
    assert "photo" in kinds and plan["duration"] <= 6.6
    made = story.render_story(plan)
    assert made["skipped"] == [] and abs(float(probe(made["path"])["format"]["duration"]) - made["duration"]) < 0.3


def test_stories_never_land_on_the_source_drive(cards, home, tmp_path):
    import pytest
    import shutil
    drive = tmp_path / "SSD"
    shutil.copytree(cards["dji"], drive / "DCIM")
    story.drive_pipeline(drive, stories=False)
    config.save({"stories_root": str(drive / "Stories")})
    with db.session() as con:
        sid = con.execute("SELECT id FROM shoots").fetchone()[0]
    with pytest.raises(ValueError, match="stays untouched"):
        story.build_story(sid, music=False)
    assert not (drive / "Stories").exists()


def test_story_api_and_auto_on_plug_in(cards, home, tmp_path, monkeypatch):
    import shutil
    from fastapi.testclient import TestClient
    from iss import server
    drive = tmp_path / "SSD"
    shutil.copytree(cards["sony"], drive / "A7C")
    shutil.copytree(cards["dji"], drive / "Mavic")

    def wait(client, jid):
        for _ in range(600):
            j = client.get(f"/api/jobs/{jid}").json()
            if j["status"] in ("done", "error"):
                return j
            time.sleep(0.3)
        raise TimeoutError(jid)

    plugged: list[Path] = []
    monkeypatch.setattr(ingest, "external_drives", lambda: list(plugged))
    with TestClient(server.app) as client:
        seen: set[str] = set()
        plugged.append(drive)
        assert server.drive_tick(seen) == []  # off by default: a new drive is only listed
        src = client.get("/api/sources").json()
        assert src[-1]["kind"] == "drive" and src[-1]["indexed"] == 0

        client.put("/api/config", json={"auto_drive_stories": True, "story_music": False})
        seen.clear()
        started = server.drive_tick(seen)
        assert len(started) == 1 and server.drive_tick(seen) == []  # once per plug-in
        j = wait(client, started[0]["id"])
        assert j["status"] == "done", j["error"]
        assert j["result"]["indexed"] == 7 and len(j["result"]["stories"]) == 1

        stories = client.get("/api/stories").json()
        assert stories[0]["exists"] and stories[0]["scenes"] and stories[0]["clips"] >= 2
        assert client.get(f"/api/stories/{stories[0]['id']}/video").status_code == 200
        assert client.get("/api/sources").json()[-1]["indexed"] == 7

        sid = stories[0]["shoot_id"]
        assert client.get(f"/api/shoots/{sid}/story-plan").json()["scenes"]
        j = wait(client, client.post(f"/api/shoots/{sid}/story", json={"seconds": 8}).json()["id"])
        assert j["status"] == "done", j["error"]
        assert j["result"]["duration"] <= 8.6
        assert client.post("/api/shoots/999/story").status_code == 404
        assert client.delete(f"/api/stories/{stories[0]['id']}").json()["ok"]
        assert Path(stories[0]["path"]).exists()  # forgetting a story keeps the file



def test_variety_keeps_look_alike_and_drone_shots_apart():
    import numpy as np
    from iss import story

    def seg(i, aerial=False, score=50, kind="video"):
        return {"clip_id": i, "kind": kind, "aerial": aerial, "score": score, "length": 3.0}
    a, b = np.array([1, 0, 0], np.float32), np.array([0, 1, 0], np.float32)
    twin = np.array([0.999, 0.04, 0], np.float32)
    twin /= np.linalg.norm(twin)
    # two drone shots in a row: the second changes places with the next ground shot
    sc = [{"segments": [seg(1, True), seg(2, True), seg(3), seg(4)]}]
    notes = []
    assert story.vary(sc, vecs={}, notes=notes) == {"moved": 1, "dropped": 0}
    assert [s["clip_id"] for s in sc[0]["segments"]] == [1, 3, 2, 4] and notes[0].startswith("Variety: 1 shot moved")
    # look-alikes are set apart
    sc = [{"segments": [seg(1), seg(2), seg(3), seg(4)]}]
    story.vary(sc, vecs={1: a, 2: a, 3: b, 4: b})
    assert [s["clip_id"] for s in sc[0]["segments"]] == [1, 3, 2, 4]
    # the same shot taken twice with nothing to set between: the weaker goes
    sc = [{"segments": [seg(1, score=40), seg(2, score=80), seg(3, score=60)]}]
    assert story.vary(sc, vecs={1: b, 2: a, 3: twin})["dropped"] == 1
    assert [s["clip_id"] for s in sc[0]["segments"]] == [1, 2]
    # the closer stays where it is, and a scene does not open on a repeat of the last shot of the scene before
    end = seg(9, True)
    sc = [{"segments": [seg(1), seg(2, True)]}, {"segments": [seg(3), seg(4, True), end]}]
    story.vary(sc, {id(end)}, vecs={})
    assert sc[1]["segments"][-1] is end and [s["clip_id"] for s in sc[1]["segments"]] == [3, 4, 9]
    # nothing alike: nothing changes; photos and film are never compared
    sc = [{"segments": [seg(1), seg(2, kind="photo"), seg(3)]}]
    assert story.vary(sc, vecs={1: a, 2: a, 3: b}) == {"moved": 0, "dropped": 0}



def test_a_long_clip_gives_more_than_one_cut():
    from iss import story

    q = [0.2] * 60
    for a in (5, 30, 50):                      # three good stretches in a two-minute clip
        q[a:a + 4] = [0.9] * 4
    long = {"id": 1, "kind": "video", "duration": 120.0, "metrics": {"quality_curve": q}}
    seg = {"clip_id": 1, "kind": "video", "win": [10.0, 18.0], "length": 4.0, "score": 80, "aerial": False}
    more = story.more_moments(long, seg)
    assert [round(s["win"][0]) for s in more] == [60, 100] and all(s["again"] and s["length"] == 4.0 for s in more)
    assert story.more_moments(long, seg, want=1)[0]["win"][0] in (60.0, 100.0)
    assert story.more_moments({**long, "duration": 9.0}, seg) == []                 # too short to cut twice
    flat = {**long, "metrics": {"quality_curve": [0.9] * 4 + [0.1] * 56}}
    assert story.more_moments(flat, {**seg, "win": [0.0, 8.0]}) == []                # nothing else is good enough
    other = {"clip_id": 2, "kind": "video", "win": [0.0, 3.0], "length": 3.0, "score": 50, "aerial": False}
    third = {**other, "clip_id": 3}
    scenes = [{"segments": [seg, other, third]}]
    notes = []
    assert story.add_recuts(scenes, {1: long, 2: {"id": 2, "kind": "video", "duration": 3.0}}, 6.0, notes) == 2
    got = [(s["clip_id"], round(s["win"][0])) for s in scenes[0]["segments"]]
    assert got == [(1, 10), (2, 0), (1, 60), (3, 0), (1, 100)] and "2 more cuts" in notes[0]   # in order, with shots between
    assert story.add_recuts([{"segments": [dict(seg)]}], {1: long}, 0, []) == 0      # long enough already



def test_slow_motion_speed_ups_and_stretches_without_music(tmp_path, cards, home):
    import subprocess

    from conftest import ff
    from fastapi.testclient import TestClient

    import shutil

    import pytest

    from iss import analyze, config, db, ingest, media, music, server, story

    assert story.clean_speed(None) == 1.0 and story.clean_speed("0.5") == 0.5 and story.clean_speed(9) == 8.0
    assert story.clean_speed(0.01) == 0.125 and story.clean_speed("fast") == 1.0
    v = {"kind": "video", "fps": 30.0, "duration": 8.0, "metrics": {"steady": 90, "movement_px": 2}, "camera": "Sony"}
    assert story.speed_idea(v) is None and story.speed_idea({**v, "kind": "photo"}) is None
    assert story.speed_idea({**v, "fps": 59.94})["speed"] == 0.5 and story.speed_idea({**v, "fps": 120})["speed"] == 0.25
    assert story.speed_idea({**v, "duration": 30.0})["speed"] == 2.0 and story.speed_idea({**v, "duration": 90.0})["speed"] == 4.0
    assert story.speed_idea({**v, "duration": 30.0, "metrics": {"steady": 40}}) is None            # shaky: left alone

    def seg(i, score=50):
        return {"clip_id": i, "kind": "video", "win": [10.0, 16.0], "length": 3.0, "score": score, "aerial": False}
    clips = {i: {**v, "id": i, "fps": 60.0} for i in range(1, 9)}
    clips[9] = {**v, "id": 9, "duration": 40.0}
    scenes = [{"segments": [seg(i, 50 + i) for i in range(1, 10)]}]
    notes = []
    done = story.apply_speed(scenes, clips, 6.0, notes)
    slowed = [s["clip_id"] for s in scenes[0]["segments"] if s.get("speed") == 0.5]
    assert done == {"slow": 2, "fast": 1} and slowed == [6, 8]                                     # the best, never side by side
    fast = scenes[0]["segments"][-1]
    assert fast["speed"] == 2.0 and fast["win"][1] - fast["win"][0] == 12.0 and "Timing: 2 shots in slow motion, 1 shot sped up" in notes

    config.save({"stories_root": str(tmp_path / "Stories")})
    drive = tmp_path / "drive"
    shutil.copytree(cards["sony"], drive / "A7C")
    shutil.copytree(cards["dji"], drive / "DRONE")
    res = ingest.index_source(drive)
    analyze.analyze_many(res["clip_ids"])
    songs = tmp_path / "songs"
    songs.mkdir()
    synth_song(songs / "tone.wav", seconds=30)
    music.import_folder(songs)
    with db.session() as con:
        ids = [r[0] for r in con.execute("SELECT id FROM clips WHERE kind='video' AND status='analyzed' AND best_end IS NOT NULL ORDER BY id LIMIT 3")]
        tid = con.execute("SELECT id FROM tracks").fetchone()[0]
        con.execute("UPDATE clips SET fps=59.94 WHERE id=?", (ids[0],))      # half speed is only for film shot at 60 frames a second
    edit = {"title": "By hand", "segments": [{"clip_id": ids[0], "start": 0, "length": 2.0, "speed": 0.5},
                                              {"clip_id": ids[1], "start": 0, "length": 2.0},
                                              {"clip_id": ids[2], "start": 0, "length": 1.0, "speed": 2.0}],
            "music": [{"start": 0, "end": 2.0, "track_id": tid}, {"start": 3.5, "end": None, "track_id": tid}]}
    plan = story.plan_from_edit(None, edit)
    shots = [s for sc in plan["scenes"] for s in sc["segments"]]
    assert [s.get("speed", 1) for s in shots] == [0.5, 1, 2.0] and plan["lanes"] and plan["shoot_id"] is None
    assert [(x["start"], x["end"], x["offset"]) for x in plan["tracks"]] == [(0.0, 2.0, 0.0), (3.5, 5.0, 3.5)]   # the song carries on
    assert any("camera's own sound" in n for n in plan["notes"])
    out = story.render_story(plan)
    assert abs(float(probe(out["path"])["format"]["duration"]) - 5.0) < 0.3 and out["clips"] == 3
    assert story.plan_from_edit(None, {**edit, "music": []})["tracks"] == []                        # no music anywhere
    with pytest.raises(ValueError):
        story.plan_from_edit(None, {**edit, "music": [{"start": 0, "end": 3, "track_id": 99999}]})
    c = TestClient(server.app)
    assert c.post("/api/cut", json={"segments": []}).status_code == 400
    assert c.post("/api/cut", json={"segments": [{"clip_id": 99999}]}).status_code == 400

    # one video cut where you said: your marks, your songs where you put them, footage chosen to fit
    with db.session() as con:
        every = [r[0] for r in con.execute("SELECT id FROM clips WHERE kind='video' ORDER BY id")]
        cam = {r["id"]: r["camera"] for r in con.execute("SELECT id, camera FROM clips")}
    plan = story.plan_on_cuts(every, [{"t": 2.0}, {"t": 5.0, "kind": "drone"}, {"t": 7.5}], [{"start": 0, "end": 5, "track_id": tid, "offset": 4.0}], total=30, title="On my cuts")
    shots = [s for sc in plan["scenes"] for s in sc["segments"]]
    at, edges = 0.0, []
    for s in shots:
        edges.append(round(at, 2))
        at += s["length"]
    assert edges[:4] == [0.0, 2.0, 5.0, 7.5] and abs(at - 30) < 0.05                    # the cuts fall where they were put
    assert media.is_drone(cam[shots[2]["clip_id"]])                                     # the shot you asked to be a drone shot
    assert all(a["clip_id"] != b["clip_id"] for a, b in zip(shots, shots[1:]))          # no clip follows itself
    with db.session() as con:
        rate = {r["id"]: float(r["fps"] or 0) for r in con.execute("SELECT id, fps FROM clips")}
    assert all(rate[s["clip_id"]] >= 59.9 for s in shots if s.get("speed", 1) < 1)      # only film shot at 60 frames a second is slowed
    assert plan["tracks"][0]["offset"] == 4.0 and plan["tracks"][0]["end"] == 5.0 and plan["lanes"] and plan["mode"] == "cuts"
    assert any("stretches you left open" in n for n in plan["notes"]) and plan["notes"][0] == "Cut on 3 of your marks"
    assert all(s["length"] <= story.AUTO_GAP + 0.01 for s in shots)
    none = story.plan_on_cuts(every[:2], total=12)                                      # nothing marked, no music
    assert none["tracks"] == [] and none["notes"][0].startswith("No cuts were marked")
    with pytest.raises(ValueError):
        story.plan_on_cuts([], total=10)
    with pytest.raises(ValueError):
        story.plan_on_cuts(every, [{"t": 3, "kind": "boat"}], total=10)
    assert c.post("/api/find/cuts", json={"ids": []}).status_code == 400
    assert c.get(f"/api/music/{tid}/part", params={"seconds": 10}).json()["offset"] >= 0
    assert c.get("/api/music/99999/part").status_code == 404
    job = c.post("/api/find/cuts", json={"ids": every, "total": 8, "cuts": [{"t": 3.0, "kind": "drone"}], "lanes": [{"start": 4, "end": 8, "track_id": tid}]}).json()
    from iss import jobs
    for _ in range(900):
        j = jobs.get(job["id"])
        if j["status"] in jobs.FINISHED:
            break
        time.sleep(0.2)
    assert j["status"] == "done" and abs(j["result"]["duration"] - 8) < 0.3, j


def test_cuts_on_matching_camera_moves_and_a_new_length(tmp_path, home):
    import time

    import numpy as np
    import pytest
    from conftest import ff
    from fastapi.testclient import TestClient

    from iss import analyze, db, jobs, server, story

    # the curve: the picture sliding left is the camera panning right; an unreadable frame takes its neighbour's move
    vel = np.array([[0, 0], [-40, 0], [0, 0], [-40, 0], [0, 12]], np.float32)
    conf = np.array([1, 1, 0, 1, 1], np.float32)
    assert analyze.move_curve(vel, conf, 8.0, 320)[2][0] > 0.5
    still = [[0.0, 0.0]] * 8

    def clip(i, moves, dur=8.0, score=60):
        return {"id": i, "kind": "video", "duration": dur, "score": score, "metrics": {"moves": moves}}

    def seg(i):
        return {"clip_id": i, "kind": "video", "win": [2.0, 6.0], "length": 3.0, "score": 60}
    out_right = clip(1, still * 3 + [[0.9, 0.0]] * 4 + still[:1])          # 32 points over 8 s: pans right from 6 to 7 s
    in_right = clip(2, [[0.8, 0.1]] * 4 + still * 3 + still[:4])            # arrives panning right in the first second
    in_up = clip(3, [[0.0, -0.8]] * 4 + still * 3 + still[:4])
    plain = clip(4, still * 4)
    assert story.move_ends(out_right) == {"out": {"t": 6.375, "dir": "right"}} or story.move_ends(out_right)["out"]["dir"] == "right"
    assert story.move_ends(in_right)["in"]["dir"] == "right" and story.move_ends(in_up)["in"]["dir"] == "up"
    assert story.move_ends(plain) == {} and story.move_ends({**plain, "metrics": {}}) == {}
    clips = {c["id"]: c for c in (out_right, in_right, in_up, plain)}
    scenes = [{"segments": [seg(1), seg(3), seg(4), seg(2), seg(4)]}]
    notes = []
    assert story.match_moves(scenes, clips, 6.0, notes) == 1
    a, b = scenes[0]["segments"][0], scenes[0]["segments"][1]
    assert (a["clip_id"], b["clip_id"]) == (1, 2)                           # the partner moved up beside it
    assert a["hold"] == "end" and a["win"][1] == story.move_ends(out_right)["out"]["t"] and abs(a["win"][1] - a["win"][0] - a["length"]) < 0.01
    assert b["hold"] == "start" and b["join"] == "right" and b["win"][0] == story.move_ends(in_right)["in"]["t"]
    assert "matching camera move" in notes[0]
    assert story.match_moves([{"segments": [seg(1), seg(3), seg(4)]}], clips) == 0   # no pan the same way: left alone

    # a real library: two clips, the first panning right at its end, the second at its start
    d = tmp_path / "CARD" / "DCIM"
    d.mkdir(parents=True)
    pan = "crop=640:360:x='{}':y=60"
    ff(["-f", "lavfi", "-i", "testsrc2=s=2400x480:r=30:d=6", "-vf", pan.format("if(lt(t,4.5),200,200+(t-4.5)*900)"), "-pix_fmt", "yuv420p", str(d / "A001.mp4")])
    ff(["-f", "lavfi", "-i", "mandelbrot=s=2400x480:r=30", "-t", "6", "-vf", pan.format("if(lt(t,1.5),t*900,1350)"), "-pix_fmt", "yuv420p", str(d / "A002.mp4")])
    ff(["-f", "lavfi", "-i", "testsrc=s=640x360:r=30:d=6", "-pix_fmt", "yuv420p", str(d / "A003.mp4")])
    assert story.drive_pipeline(d.parent, stories=False)["indexed"] == 3
    with db.session() as con:
        con.execute("UPDATE clips SET user_verdict='keep', score=CASE src_name WHEN 'A003.mp4' THEN 99 ELSE 60 END")   # A003 closes the story
        rows = {c["src_name"]: c for c in db.rows(con.execute("SELECT * FROM clips"))}
    assert story.move_ends(rows["A001.mp4"]).get("out", {}).get("dir") == "right", rows["A001.mp4"]["metrics"]["moves"]
    assert story.move_ends(rows["A002.mp4"]).get("in", {}).get("dir") == "right", rows["A002.mp4"]["metrics"]["moves"]
    plan = story.plan_story(rows["A001.mp4"]["shoot_id"], music=False)
    segs = [s for sc in plan["scenes"] for s in sc["segments"]]
    i = next(k for k, s in enumerate(segs) if s["clip_id"] == rows["A001.mp4"]["id"])
    assert segs[i + 1]["clip_id"] == rows["A002.mp4"]["id"] and segs[i + 1].get("join") == "right"
    assert abs(segs[i]["start"] + segs[i]["length"] - story.move_ends(rows["A001.mp4"])["out"]["t"]) < 0.01
    assert segs[i + 1]["start"] == story.move_ends(rows["A002.mp4"])["in"]["t"] and any("matching camera move" in n for n in plan["notes"])

    # clips analyzed before moves were kept are measured on request
    with db.session() as con:
        m = {k: v for k, v in rows["A003.mp4"]["metrics"].items() if k != "moves"}
        con.execute("UPDATE clips SET metrics=? WHERE id=?", (db.dumps(m), rows["A003.mp4"]["id"]))
    assert analyze.moves_waiting() == 1 and analyze.measure_moves() == {"measured": 1, "not_read": 0} and analyze.moves_waiting() == 0

    # a new length: shorter drops and trims, longer brings in footage from around that time
    two = story.plan_story(None, music=False, clip_ids=[rows["A001.mp4"]["id"], rows["A003.mp4"]["id"]], title="Two")
    made = story.render_story(two)
    with pytest.raises(ValueError, match="already that long"):
        story.resize(made["id"], made["duration"])
    longer = story.resize(made["id"], made["duration"] + 3)
    used = [s["clip_id"] for sc in longer["scenes"] for s in sc["segments"]]
    assert rows["A002.mp4"]["id"] in used and longer["duration"] > made["duration"] + 2 and longer["notes"][0].startswith("Made longer")
    assert "1 more shot added from around that time" in longer["notes"]
    much = story.resize(made["id"], 60)
    assert much["duration"] <= 18.5 and any("only enough footage" in n for n in much["notes"])
    # footage from days away is only reached for when asked, and the note says so
    room = story.length_room(made["id"])
    assert [w["clips"] for w in room["within"]] == [1, 1, 1, 1, 1]
    with db.session() as con:
        con.execute("UPDATE clips SET recorded_at=datetime(recorded_at, '+2 days') WHERE id=?", (rows["A002.mp4"]["id"],))
    assert [w["clips"] for w in story.length_room(made["id"])["within"]] == [0, 0, 1, 1, 1]
    close = story.resize(made["id"], made["duration"] + 3, wider=False)
    assert rows["A002.mp4"]["id"] not in [s["clip_id"] for sc in close["scenes"] for s in sc["segments"]]
    far = story.resize(made["id"], made["duration"] + 3)
    assert rows["A002.mp4"]["id"] in [s["clip_id"] for sc in far["scenes"] for s in sc["segments"]]
    assert any("up to three days away" in n for n in far["notes"]), far["notes"]
    assert rows["A002.mp4"]["id"] in [s["clip_id"] for sc in story.resize(made["id"], made["duration"] + 3, hours=72, wider=False)["scenes"] for s in sc["segments"]]
    with db.session() as con:
        con.execute("UPDATE clips SET recorded_at=? WHERE id=?", (rows["A002.mp4"]["recorded_at"], rows["A002.mp4"]["id"]))
    # where more footage may come from: one side of the video only, or days chosen by hand
    in_ = lambda p: rows["A002.mp4"]["id"] in [s["clip_id"] for sc in p["scenes"] for s in sc["segments"]]  # noqa: E731
    day = story.ingest.to_dt(rows["A002.mp4"]["recorded_at"]).astimezone().date()
    sides = [in_(story.resize(made["id"], made["duration"] + 3, wider=False, side=sd)) for sd in ("before", "after")]
    assert sides in ([True, False], [False, True], [False, False])     # A002 lies on one side of the video at most
    picked = story.resize(made["id"], made["duration"] + 3, hours=0, wider=False, since=day.isoformat(), until=day.isoformat())
    assert in_(picked) and any(n.startswith("Footage taken from") for n in picked["notes"])
    assert not in_(story.resize(made["id"], made["duration"] + 3, since="2001-01-01", until="2001-01-02"))
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        story.resize(made["id"], 30, since="last week")
    with pytest.raises(ValueError, match="side must be"):
        story.resize(made["id"], 30, side="sideways")
    shorter = story.resize(made["id"], 5)
    assert abs(shorter["duration"] - 5) < 0.6 and shorter["notes"][0].startswith("Made shorter") and "Shots trimmed to fit" in shorter["notes"]
    # cuts tapped in the editor: five shots from a story of two clips, so the third clip is brought in
    filled = story.fill_cuts(made["id"], [{"t": 2.0}, {"t": 4.0, "kind": "drone"}, {"t": 6.0}, {"t": 8.0}], total=10)
    assert [round(s["length"], 1) for s in filled["segments"]] == [2.0, 2.0, 2.0, 2.0, 2.0] and filled["total"] == 10
    assert filled["added"] == [rows["A002.mp4"]["id"]] and any("brought in" in n for n in filled["notes"])
    assert all(a["clip_id"] != b["clip_id"] for a, b in zip(filled["segments"], filled["segments"][1:]))
    with pytest.raises(ValueError, match="No such video"):
        story.fill_cuts(9999, [])
    with TestClient(server.app) as c:
        assert c.get("/api/moves").json() == {"waiting": 0} and c.post("/api/moves").status_code == 400
        got = c.post(f"/api/stories/{made['id']}/cuts", json={"cuts": [{"t": 3}], "total": 6}).json()
        assert len(got["segments"]) == 2 and {x["id"] for x in got["clips"]} == {s["clip_id"] for s in got["segments"]} and not got["added"]
        assert c.post("/api/stories/9999/cuts", json={"cuts": []}).status_code == 404
        assert c.post("/api/stories/9999/length", json={"seconds": 30}).status_code == 404
        near = c.get(f"/api/stories/{made['id']}/nearby", params={"since": day.isoformat(), "until": day.isoformat()}).json()
        assert rows["A002.mp4"]["id"] in [k["id"] for k in near["clips"]]
        assert not c.get(f"/api/stories/{made['id']}/nearby", params={"since": "2001-01-01", "until": "2001-01-02"}).json()["clips"]
        assert c.get(f"/api/stories/{made['id']}/nearby", params={"since": "soon"}).status_code == 400
        ids3 = [r["id"] for r in rows.values()]
        assert c.post("/api/find/story", json={"ids": ids3, "since": "2001-01-01", "until": "2001-01-02"}).status_code == 400
        assert c.post("/api/find/story", json={"ids": ids3, "until": "yesterday"}).status_code == 400
        assert c.get("/api/stories/9999/length").status_code == 404 and len(c.get(f"/api/stories/{made['id']}/length").json()["within"]) == 5
        j = c.post(f"/api/stories/{made['id']}/length", json={"seconds": 5}).json()
        for _ in range(240):
            j = c.get(f"/api/jobs/{j['id']}").json()
            if j["status"] in jobs.FINISHED:
                break
            time.sleep(0.25)
        assert j["status"] == "done" and abs(j["result"]["duration"] - 5) < 0.6, j


def test_a_clip_has_several_good_moments_and_takes_yours_first(home):
    import pytest
    from fastapi.testclient import TestClient

    from iss import db, server, story

    q = [0.1] * 10 + [0.8] * 8 + [0.1] * 12 + [0.9] * 10 + [0.1] * 10 + [0.7] * 2 + [0.1] * 8     # 60 points over 30 s
    c = {"id": 1, "kind": "video", "duration": 30.0, "best_start": 15.0, "best_end": 20.0, "score": 70, "src_name": "a.mp4",
         "path": "/x/a.mp4", "color_profile": None, "camera": "Sony", "metrics": {"quality_curve": q}}
    assert story.auto_moments(c) == [[5.0, 9.0], [15.0, 20.0], [25.0, 26.0]] and story.auto_moments({**c, "kind": "photo"}) == []
    ms = story.clip_moments(c)
    assert ms == {"mine": [], "best": [15.0, 20.0], "auto": [[5.0, 9.0], [25.0, 26.0]]}                # the best one is not listed twice
    assert story.clean_moments([[12, 10], [11, 13.5], [29, 40], [3, 3.2]], 30.0) == [[10.0, 13.5], [29.0, 30.0]]
    with pytest.raises(ValueError):
        story.clean_moments([[i * 2, i * 2 + 1] for i in range(13)], 30.0)
    seg = story._segment(c)
    assert seg["win"] == [15.0, 20.0]
    again = story.more_moments(c, seg)
    assert [s["win"] for s in again] == [[5.0, 9.0], [25.0, 26.0]] and again[1]["length"] == 1.0 and all(s["again"] for s in again)
    yours = {**c, "moments": [[1.0, 3.0], [22.0, 24.5]]}
    seg = story._segment(yours)
    assert seg["win"] == [1.0, 3.0] and seg["length"] == 2.0                                          # your moment is the main cut
    assert [s["win"] for s in story.more_moments(yours, seg, 2)] == [[5.0, 9.0], [22.0, 24.5]] or \
        [s["win"] for s in story.more_moments(yours, seg, 2)][0] == [22.0, 24.5]

    with db.session() as con:
        sid = con.execute("INSERT INTO shoots (name) VALUES ('s')").lastrowid
        ids = [con.execute("INSERT INTO clips (shoot_id, kind, src_name, path, duration, status, verdict, best_start, best_end, metrics) "
                           "VALUES (?, 'video', ?, ?, 30, 'analyzed', 'review', 15, 20, ?)", (sid, f"{n}.mp4", f"/x/{n}.mp4", db.dumps({"quality_curve": q}))).lastrowid
               for n in "abc"]
    with TestClient(server.app) as cl:
        got = cl.get(f"/api/clips/{ids[0]}/moments").json()
        assert got["best"] == [15.0, 20.0] and got["mine"] == [] and len(got["auto"]) == 2 and len(got["quality_curve"]) == 60
        got = cl.put(f"/api/clips/{ids[0]}/moments", json={"moments": [[22, 24.5], [1, 3], [2.5, 4]]}).json()
        assert got["mine"] == [[1.0, 4.0], [22.0, 24.5]]
        got = cl.put(f"/api/clips/{ids[0]}/moments", json={"moments": [[1, 3, 0.5], [22, 24.5, 9], [10, 12, 1]]}).json()
        assert got["mine"] == [[1.0, 3.0, 0.5], [10.0, 12.0], [22.0, 24.5, 4.0]]                      # a speed for each moment of yours
        assert cl.put(f"/api/clips/{ids[0]}/moments", json={"moments": []}).json()["mine"] == []
        assert cl.get("/api/clips/9999/moments").status_code == 404
        assert cl.post("/api/clips/verdicts", json={"ids": ids[:2], "verdict": "keep"}).json()["changed"] == 2
        assert cl.post("/api/clips/verdicts", json={"ids": ids, "verdict": "maybe"}).status_code == 400
    with db.session() as con:
        assert [r[0] for r in con.execute("SELECT user_verdict FROM clips ORDER BY id")] == ["keep", "keep", None]
    slow = story._segment({**c, "moments": [[1.0, 3.0, 0.5], [22.0, 24.0, 2]]})
    assert slow["speed"] == 0.5 and slow["length"] == 4.0                                             # 2 s at half speed fill 4 s
    more = story.more_moments({**c, "moments": [[1.0, 3.0, 0.5], [22.0, 24.0, 2]]}, slow, 1)
    assert more[0]["win"] == [22.0, 24.0] and more[0]["speed"] == 2 and more[0]["length"] == 1.0


def test_vertical_and_horizontal_film_make_their_own_videos(tmp_path, home):
    import time

    import pytest
    from conftest import ff
    from fastapi.testclient import TestClient

    from iss import db, jobs, media, server, story

    assert media._rotation({"side_data_list": [{"rotation": -90}]}) == 270 and media._rotation({"tags": {"rotate": "90"}}) == 90
    assert media._rotation({}) == 0
    c = {"kind": "video", "width": 1920, "height": 1080, "meta": {"rotation": 0}}
    assert story.orient(c) == "wide" and story.orient({**c, "meta": {"rotation": 270}}) == "tall"       # a phone held upright
    assert story.orient({**c, "width": 1080, "height": 1920}) == "tall" and story.orient({**c, "height": 1920}) == "square"
    d = tmp_path / "CARD" / "DCIM"
    d.mkdir(parents=True)
    for i, size in enumerate(("640x360", "640x360", "360x640", "360x640"), 1):
        ff(["-f", "lavfi", "-i", f"testsrc2=s={size}:r=30:d=5", "-vf", f"hue=h={i * 60}", "-pix_fmt", "yuv420p", str(d / f"A00{i}.mp4")])
    res = story.drive_pipeline(d.parent, stories=False)
    assert res["indexed"] == 4
    with db.session() as con:
        con.execute("UPDATE clips SET user_verdict='keep'")     # test patterns look alike; say they are all wanted
        rows = {r["src_name"]: r for r in db.rows(con.execute("SELECT * FROM clips"))}
    story.stories_for_shoots({r["shoot_id"] for r in rows.values()}, res)
    ids = [r["id"] for r in rows.values()]
    tall = {rows["A003.mp4"]["id"], rows["A004.mp4"]["id"]}
    assert story.shapes_of(list(rows.values())) == {"wide": 2, "tall": 2}
    # indexing made two videos: the wide one from the horizontal clips, a vertical one from the upright clips
    made = {s["title"]: s for s in res["stories"]}
    vert = next(s for t, s in made.items() if t.endswith("(vertical)"))
    wide = next(s for t, s in made.items() if not t.endswith("(vertical)"))
    with db.session() as con:
        plans = {r["id"]: r["plan"] for r in db.rows(con.execute("SELECT id, plan FROM stories"))}
    used = lambda p: {s["clip_id"] for sc in p["scenes"] for s in sc["segments"]}  # noqa: E731
    assert used(plans[vert["id"]]) == tall and plans[vert["id"]]["render"]["aspect"] == "9:16"
    assert used(plans[wide["id"]]) == set(ids) - tall and plans[wide["id"]]["render"]["aspect"] == "16:9"
    info = media.run([media.tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", vert["path"]])
    assert info.strip() == "1080,1920"
    # mixing stays possible, and each way round on its own
    assert used(story.plan_story(None, music=False, clip_ids=ids, shape="mix")) == set(ids)
    p = story.plan_story(None, music=False, clip_ids=ids, shape="tall")
    assert used(p) == tall and any("Vertical film only" in n for n in p["notes"])
    with pytest.raises(ValueError, match="no vertical film"):
        story.plan_story(None, music=False, clip_ids=sorted(set(ids) - tall), shape="tall")
    with TestClient(server.app) as cl:
        assert cl.post("/api/find/story", json={"ids": ids, "shape": "sideways"}).status_code == 400
        before = len(cl.get("/api/stories").json())
        j = cl.post("/api/find/story", json={"ids": ids, "title": "Both ways", "music": False, "shape": "split"}).json()
        for _ in range(400):
            js = cl.get("/api/jobs").json()
            if all(x["status"] in jobs.FINISHED for x in js):
                break
            time.sleep(0.25)
        new = cl.get("/api/stories").json()
        assert len(new) == before + 2 and {s["title"] for s in new} >= {"Both ways", "Both ways (vertical)"}, j
        assert {i["name"]: i["shape"] for i in cl.get("/api/find").json()["items"]}["A003.mp4"] == "tall"




def test_a_drone_moment_leaves_the_twitch_out_and_a_moment_follows_the_move():
    from iss import story

    still, glide = [0.0, 0.0], [0.2, 0.0]
    # 24 s, 240 points: the drone is nudged at 1 s and again at 2 s, then glides without a hitch
    moves = [still] * 10 + [[0.3, 0.1]] + [still] * 9 + [[-0.25, 0.0]] + [glide] * 219
    q = [0.8] * 60
    drone = {"id": 1, "kind": "video", "camera": "DJI Mavic 3", "duration": 24.0, "best_start": 0.5, "best_end": 6.5,
             "metrics": {"moves": moves, "quality_curve": q}, "src_name": "D.mp4", "path": "/x", "score": 80, "color_profile": None}
    assert story.smooth_device(drone) and not story.smooth_device({"camera": "Sony A7C"})
    assert story.smooth_device({"camera": "DJI Osmo Pocket 3"})
    a, b = story.best_window(drone)
    assert a >= 2.3 and b - a >= 15 and b <= 24      # past both nudges, and the whole glide (up to 20 s) is kept
    assert story._segment(drone)["win"] == [a, b] and story.clip_moments(drone)["best"] == [a, b]
    assert all(m[0] >= 2.3 or m[1] <= 1.0 for m in story.auto_moments(drone))
    # the same clip from a camera in the hand: that much shake is allowed, the moment stays and runs on with the move
    wobble = [glide] * 10 + [[0.26, 0.03]] + [glide] * 229      # small enough for a hand
    hand = {**drone, "camera": "Sony A7C", "metrics": {"moves": wobble, "quality_curve": q}}
    a2, b2 = story.best_window(hand)
    assert a2 <= 0.5 and b2 >= 14.0 and b2 - a2 <= story.FOLLOW_MAX + 0.01
    # where the picture goes soft, the moment stops there
    soft = {**hand, "metrics": {"moves": [glide] * 240, "quality_curve": [0.8] * 25 + [0.1] * 35}, "best_start": 2.0, "best_end": 6.0}
    assert story.best_window(soft) == (0.0, 10.0)
    # a real jolt in the hand ends it, and a clip never measured is left as it was
    jolt = {**hand, "metrics": {"moves": [glide] * 80 + [[0.9, 0.4]] + [glide] * 159, "quality_curve": q}, "best_start": 2.0, "best_end": 6.0}
    assert story.best_window(jolt)[1] <= 8.0
    assert story.best_window({**hand, "metrics": {}}) == (0.5, 6.5)



def test_a_shaky_start_moves_to_a_steady_one_and_a_smooth_one_stays():
    from iss import story

    glide = [0.2, 0.0]
    # 24 s, 240 points (0.1 s each), a camera in the hand: it jolts back and forth from 5 s to 6 s, then glides on
    jolts = [[0.2 + (0.4 if k % 2 else -0.4), 0.0] for k in range(10)]
    moves = [glide] * 50 + jolts + [glide] * 180
    clip = {"id": 7, "kind": "video", "camera": "Sony A7C", "duration": 24.0, "best_start": 4.0, "best_end": 10.0,
            "metrics": {"moves": moves, "quality_curve": [0.8] * 60}, "src_name": "H.mp4", "path": "/x", "score": 70,
            "color_profile": None}
    per, curve = story.shake_curve(clip)
    assert per == 0.1 and max(curve[:40]) < 1 and min(curve[52:58]) == 1.0 and max(curve[70:]) < 1
    # a shot that opens in the jolt moves to the nearest start where it is steady, and stays close by
    r = story.steady_start(clip, 5.2, 3.0)
    assert r["moved"] and r["why"] == "steadier" and 6.3 <= r["start"] <= 7.0, r
    # a shot that already opens steady is left exactly where it was
    assert story.steady_start(clip, 9.0, 3.0) == {"start": 9.0, "moved": False, "why": "smooth"}
    # where the picture is much worse, it does not move there
    soft = {**clip, "metrics": {**clip["metrics"], "quality_curve": [0.8] * 15 + [0.1] * 45}}
    assert not story.steady_start(soft, 5.2, 1.0)["moved"] or story.steady_start(soft, 5.2, 1.0)["start"] < 5.0
    # a clip used twice: the second shot does not move onto the part the first one shows
    two = story.steady_starts([{"clip_id": 7, "start": 7.0, "length": 3.0}, {"clip_id": 7, "start": 5.2, "length": 3.0}], {7: clip})
    assert two[0] == {"start": 7.0, "moved": False, "why": "smooth"}
    assert two[1]["start"] + 3.0 <= 7.0 + 1.5 or two[1]["start"] >= 10.0 - 1.5
    # shaky all the way through: nowhere better, it stays; never measured or a photo: left alone
    rough = {**clip, "metrics": {"moves": [[0.2 + (0.4 if k % 2 else -0.4), 0.0] for k in range(240)]}}
    assert story.steady_start(rough, 5.0, 3.0) == {"start": 5.0, "moved": False, "why": "none"}
    assert story.steady_start({**clip, "metrics": {}}, 5.0, 3.0)["why"] == "unmeasured"
    assert story.steady_starts([{"clip_id": 9, "start": 0, "length": 2}], {9: {"id": 9, "kind": "photo"}})[0]["why"] == "photo"
    # a drone is held to far less shake than a camera in the hand
    nudge = [glide] * 50 + [[0.25, 0.0]] + [glide] * 189
    assert story.steady_start({**clip, "metrics": {"moves": nudge}}, 4.8, 2.0)["why"] == "smooth"
    assert story.steady_start({**clip, "camera": "DJI Mavic 3", "metrics": {"moves": nudge}}, 4.8, 2.0)["moved"]


def test_words_on_the_picture(tmp_path, home):
    import pytest
    from conftest import ff

    from iss import db, media, story

    assert story.clean_words([{"text": "  Boise   Idaho ", "role": "big", "place": "moon", "hold": "2"}, {"text": ""}, "x"]) == [
        {"text": "Boise Idaho", "role": "title", "place": "center", "at": 0.0, "hold": 2.0}]
    ass = story._words_ass(story.clean_words([{"text": "A {long} title for the opening", "place": "left", "at": 0.5, "hold": 2},
                                              {"text": "Boise · July 4, 2025", "role": "stamp"}]), 1920, 1080, 4.0)
    assert "Dialogue: 0,0:00:00.50,0:00:02.50,title,,0,960,0,," in ass and "A (LONG) TITLE" in ass and "\\an4" in ass       # a title is in capitals unless that is turned off
    assert "Dialogue: 0,0:00:00.00,0:00:04.00,stamp,,0,0,0,,{\\an1" in ass
    d = tmp_path / "CARD" / "DCIM"
    d.mkdir(parents=True)
    for i in range(1, 4):
        ff(["-f", "lavfi", "-i", f"testsrc2=s=640x360:r=30:d=6", "-vf", f"hue=h={i * 90}", "-pix_fmt", "yuv420p", str(d / f"A00{i}.mp4")])
    story.drive_pipeline(d.parent, stories=False)
    with db.session() as con:
        con.execute("UPDATE clips SET user_verdict='keep', place='Boise, Idaho'")
        rows = db.rows(con.execute("SELECT * FROM clips ORDER BY id"))
    ids = [r["id"] for r in rows]
    assert story.stamp_text(rows[0]).startswith("Boise · ") and story.stamp_text({"recorded_at": None}) == ""
    plain = story.plan_story(None, music=False, clip_ids=ids, title="Idaho")
    assert not any(s.get("words") for sc in plain["scenes"] for s in sc["segments"])
    p = story.plan_story(None, music=False, clip_ids=ids, title="Idaho", words="both")
    first = p["scenes"][0]["segments"][0]["words"]
    assert [w["role"] for w in first] == ["title", "stamp"] and first[0]["text"] == "Idaho" and first[1]["text"].startswith("Boise · ")
    assert first[0]["place"] in ("center", "left", "right") and first[0]["hold"] <= p["scenes"][0]["segments"][0]["length"]
    assert any(n.startswith("Words on the picture") for n in p["notes"])
    with pytest.raises(ValueError, match="words must be"):
        story.plan_story(None, clip_ids=ids, words="lots")
    made = story.render_story(p)

    def frame(path, at):
        import numpy as np
        raw = media.run([media.tool("ffmpeg"), "-v", "error", "-ss", str(at), "-i", path, "-frames:v", "1", "-vf", "scale=320:180,format=gray",
                         "-f", "rawvideo", "-"], binary=True)
        return np.frombuffer(raw, np.uint8).astype(int)
    bare = story.render_story(plain)
    import numpy as np
    diff = np.abs(frame(made["path"], 1.0) - frame(bare["path"], 1.0))
    assert (diff > 60).mean() > 0.005      # the title and the stamp are drawn on the opening shot
    # the editor keeps words set by hand on any shot
    edit = story.plan_from_edit(made["id"], {"title": "Idaho", "segments": [
        {"clip_id": ids[0], "start": 1, "length": 3, "words": [{"text": "The end", "role": "title", "place": "right", "at": 0.5, "hold": 1.5}]},
        {"clip_id": ids[1], "start": 1, "length": 2}]})
    kept = [s.get("words") for sc in edit["scenes"] for s in sc["segments"]]
    assert kept[0] == [{"text": "The end", "role": "title", "place": "right", "at": 0.5, "hold": 1.5}] and not kept[1]
    # an outro (dates, and music credits when there is a song), cinema bars, and the title's colour and font
    from iss import config
    o = story.plan_story(None, music=False, clip_ids=ids, title="Idaho", words="title", outro=True, bars=True)
    last = o["scenes"][-1]["segments"][-1]
    credits = [w for w in last["words"] if w["role"] == "credits"]
    assert len(credits) == 1 and credits[0]["text"].startswith("Boise · ") and credits[0]["place"] == "bottom" and o["render"]["bars"] is True
    assert any(n.startswith("Outro") for n in o["notes"]) and not plain["render"]["bars"]
    assert story.clean_words(credits) == credits
    config.save({"title_color": "#E02424", "title_font": "Impact"})
    ass = story._words_ass(story.clean_words([{"text": "Idaho"}, {"text": "July 4, 2025\nMusic: Song — Band", "role": "credits"}]), 1920, 1080, 4.0)
    assert "Style: title,Impact," in ass and "&H002424E0" in ass and "July 4, 2025\\NMusic: Song — Band" in ass
    config.save({"title_color": "", "title_font": ""})
    assert story.title_look() == ("Arial", "&H00FFFFFF")
    # the title lands where the song opens up
    song = {"offset": 10.0, "bpm": 120, "beats": [i * 0.5 for i in range(200)],
            "sections": [{"name": "intro", "start": 0, "end": 18, "energy": 0.2}, {"name": "drop", "start": 18.1, "end": 60, "energy": 0.8}]}
    assert story.title_moment(song, 60) == 8.0 and story.title_moment(None, 60) is None
    assert story.title_moment({**song, "sections": [], "energy": [0.2] * 30 + [0.9] * 30}, 60) == 20.0
    assert story.title_moment({**song, "sections": [], "energy": [0.5] * 60}, 60) is None
    scenes = [{"segments": [{"clip_id": ids[0], "length": 6.0}, {"clip_id": ids[1], "length": 10.0}, {"clip_id": ids[2], "length": 10.0}]}]
    story.add_words(scenes, {r["id"]: r for r in rows}, "Idaho", "title", song, [])
    placed = [s.get("words") for s in scenes[0]["segments"]]
    assert not placed[0] and placed[1][0]["at"] == 2.0 and not placed[2]         # 8 s in: two seconds into the second shot



def test_a_video_is_shaped_as_a_story(monkeypatch):
    from iss import story

    kinds = {1: "people", 2: "people", 3: "people", 4: "landscape", 5: "detail", 6: "people", 7: "people", 8: "landscape"}
    monkeypatch.setattr(story, "shot_types", lambda cs: {c["id"]: {"type": kinds[c["id"]], "moving": False} for c in cs})
    monkeypatch.setattr(story, "leaving_scores", lambda cs: {6: 0.05, 7: 0.01})
    clips = {i: {"id": i, "kind": "video", "recorded_at": f"2025-07-04T10:{i:02d}:00"} for i in kinds}
    clips[8]["recorded_at"] = "2025-07-04T11:30:00"      # a wide shot, but filmed an hour and a half later

    def seg(i, score=50):
        return {"clip_id": i, "kind": "video", "score": score, "length": 3.0, "win": [0.0, 8.0]}
    scenes = [{"label": "a", "segments": [seg(1), seg(2), seg(3), seg(4), seg(5)]}, {"label": "b", "segments": [seg(6), seg(7, 90), seg(8)]}]
    notes: list[str] = []
    assert story.shape_arc(scenes, clips, notes) >= 3
    order = [[s["clip_id"] for s in sc["segments"]] for sc in scenes]
    assert order[0][0] == 4                                   # the scene opens on its wide shot
    assert order[0][1:4] != [1, 2, 3] and 5 in order[0][1:4]  # the close-up breaks up three people shots in a row
    assert order[1][-1] == 6                                  # it ends on the people walking away
    assert order[1][0] == 7                                   # the late wide shot was not pulled to the front: the light would not match
    assert notes and notes[0].startswith("Shaped as a story") and "walking away" in notes[0]
    # nothing known about the shots: nothing moves
    monkeypatch.setattr(story, "shot_types", lambda cs: {c["id"]: {"type": "other", "moving": False} for c in cs})
    monkeypatch.setattr(story, "leaving_scores", lambda cs: {})
    plain = [{"label": "a", "segments": [seg(1), seg(2), seg(3), seg(4)]}]
    assert story.shape_arc(plain, clips, []) == 0 and [s["clip_id"] for s in plain[0]["segments"]] == [1, 2, 3, 4]


def test_a_story_is_regenerated_in_the_order_it_was_shot(home, cards, tmp_path):
    import shutil
    import pytest
    from fastapi.testclient import TestClient
    from iss import server
    drive = tmp_path / "drive"
    shutil.copytree(cards["sony"], drive)
    story.drive_pipeline(drive, stories=False)
    with db.session() as con:
        con.execute("UPDATE clips SET user_verdict='keep', similar_to=NULL")
        ids = [r[0] for r in con.execute("SELECT id FROM clips WHERE kind='video' ORDER BY id")]
        for n, i in enumerate(ids):     # ten minutes apart, in id order
            con.execute("UPDATE clips SET recorded_at=? WHERE id=?", (f"2025-07-04T10:{n * 10:02d}:00+00:00", i))
    first = story.render_story(story.plan_from_edit(None, {"title": "Day", "segments": [
        {"clip_id": ids[2], "start": 0, "length": 2}, {"clip_id": ids[0], "start": 0, "length": 2}]}))
    sid = first["id"]
    plan = story.refresh(sid, "cuts")
    shots = [s for sc in plan["scenes"] for s in sc["segments"]]
    assert [s["clip_id"] for s in shots] == [ids[0], ids[2]]                 # earlier footage first
    assert abs(plan["duration"] - 4) < 1.0 and plan["notes"][0].startswith("Freshened up")
    assert "Shots put in the order they were filmed" in plan["notes"]
    more = story.refresh(sid, "more")
    got = [s["clip_id"] for sc in more["scenes"] for s in sc["segments"]]
    assert len(got) > 2 and got == sorted(got) and more["duration"] > 4
    with db.session() as con:
        con.execute("UPDATE clips SET recorded_at='2024-01-01T00:00:00+00:00' WHERE id NOT IN (?, ?)", (ids[0], ids[2]))
    with pytest.raises(ValueError):
        story.refresh(sid, "more")
    assert len([s for sc in story.refresh(sid, "both")["scenes"] for s in sc["segments"]]) == 2
    with pytest.raises(ValueError):
        story.refresh(sid, "sideways")
    c = TestClient(server.app)
    assert c.post(f"/api/stories/{sid}/refresh", json={"how": "sideways"}).status_code == 400
    assert c.post("/api/stories/99999/refresh", json={}).status_code == 404
    assert c.get("/api/stories").json()[0]["songs"] == []


def test_a_story_is_touched_up(home, cards, tmp_path):
    import shutil

    import numpy as np
    import pytest
    from fastapi.testclient import TestClient

    from iss import analyze as an
    from iss import server
    drive = tmp_path / "drive"
    shutil.copytree(cards["sony"], drive)
    story.drive_pipeline(drive, stories=False)
    with db.session() as con:
        ids = [r[0] for r in con.execute("SELECT id FROM clips WHERE kind='video' AND status='analyzed' ORDER BY id")]
    first = story.render_story(story.plan_from_edit(None, {"title": "Day", "segments": [
        {"clip_id": ids[0], "start": 0, "length": 2, "words": [{"text": "Hello", "role": "title"}]}, {"clip_id": ids[2], "start": 0.5, "length": 1.5}]}))
    import cv2
    with db.session() as con:   # make one clip's picture flat and grey, as a dull phone shot beside a punchy one
        thumb = con.execute("SELECT thumb FROM clips WHERE id=?", (ids[2],)).fetchone()[0]
    cv2.imwrite(thumb, np.full((180, 320, 3), 120, np.uint8) + np.random.default_rng(1).integers(0, 6, (180, 320, 3), dtype=np.uint8))
    plan = story.touch_up(first["id"], "moody", True, True)
    shots = [s for sc in plan["scenes"] for s in sc["segments"]]
    assert [(s["clip_id"], s["start"], s["length"]) for s in shots] == [(ids[0], 0, 2), (ids[2], 0.5, 1.5)] and shots[0]["words"]
    assert plan["render"]["look"] == "moody" and plan["render"]["bars"] and plan["render"]["even"]
    assert plan["notes"][0].startswith("Touched up") and "Mood: Moody" in plan["notes"] and any("Cinema bars" in n for n in plan["notes"])
    assert any(s.get("grade") for s in shots)      # the blurred clip is flatter than the other: one is nudged
    made = story.render_story(plan)

    def top_and_middle(path):   # brightness of the top rows and of the middle, half a second in
        f, _ = an.read_frames(path, 64, 36, 1.0)
        h = f.shape[1]
        return float(np.mean(f[2][: h // 12])), float(np.mean(f[2][h // 3: 2 * h // 3]))
    top, mid = top_and_middle(made["path"])
    assert top < 20 and mid > 40                       # black bars over a picture that is still there
    assert top_and_middle(first["path"])[0] > 40
    keep = story.touch_up(made["id"])                   # nothing asked: everything stays as it was
    assert keep["render"]["look"] == "moody" and keep["render"]["bars"]
    calm = story.touch_up(first["id"], steady=True)     # smoother starts: shots that already start steady stay
    assert [(s["clip_id"], s["start"]) for sc in calm["scenes"] for s in sc["segments"]] == [(ids[0], 0), (ids[2], 0.5)]
    assert any("start" in n and "steady" in n for n in calm["notes"]), calm["notes"]
    off = story.touch_up(made["id"], "", False, False)
    assert off["render"]["look"] is None and not off["render"]["bars"] and not off["render"]["even"]
    with pytest.raises(ValueError):
        story.touch_up(first["id"], "sepia-ish")
    c = TestClient(server.app)
    assert c.post(f"/api/stories/{first['id']}/touchup", json={"mood": "nope"}).status_code == 400
    assert c.post("/api/stories/99999/touchup", json={}).status_code == 404
    got = c.post("/api/clips/steady-starts", json={"shots": [{"clip_id": ids[0], "start": 0, "length": 2}], "taken": [{"clip_id": ids[2], "start": 0.5, "length": 1.5}]}).json()
    assert len(got["parts"]) == 1 and got["parts"][0]["start"] == 0
    assert isinstance(c.get(f"/api/clips/{ids[0]}/moments").json()["shake_curve"], list)
    assert {"key": "golden", "name": story.MOODS["golden"]} in c.get("/api/moods").json()



def test_a_length_asked_for_is_reached_and_a_vlog_takes_turns():
    from iss import story

    clips = {i: {"id": i, "duration": 30.0, "kind": "video"} for i in range(1, 7)}
    scenes = [{"segments": [{"clip_id": i, "kind": "video", "length": 4.0, "win": [10.0, 14.0], "found": 4.0} for i in range(1, 7)]}]
    notes = []
    assert round(story.stretch(scenes, clips, 36.0, notes)) == 36
    segs = scenes[0]["segments"]
    assert round(sum(s["length"] for s in segs)) == 60 and all(s["win"][1] - s["win"][0] >= s["length"] - 0.01 and s["win"][1] <= 30 for s in segs)
    assert "found" not in segs[0] and any("longer" in n for n in notes)
    assert story.stretch(scenes, clips, 500.0) < 61 and all(s["length"] <= story.HOLD_LONG for s in segs)     # never past what a clip holds
    twice = [{"segments": [{"clip_id": 1, "kind": "video", "length": 4.0, "win": [0.0, 4.0]}, {"clip_id": 1, "kind": "video", "length": 4.0, "win": [8.0, 12.0]}]}]
    assert story.stretch(twice, clips, 20.0) == 0.0
    # a vlog: music, then the camera alone, then music again
    scenes = [{"segments": [{"clip_id": i % 6 + 1, "kind": "video", "length": 4.0, "win": [0.0, 4.0]} for i in range(12)]}]
    notes = []
    parts, broke = story.lay_breaks(scenes, [{"id": 1, "title": "S", "path": "s.wav", "offset": 0.0, "start": 0.0, "end": None}], clips, "turns", None, notes)
    assert broke and [(x["start"], x["end"]) for x in parts] == [(0.0, 8.0), (16.0, 24.0), (32.0, 40.0), (44.0, 48.0)]
    assert parts[1]["offset"] == 16.0 and "take turns" in notes[0]
    assert story.style_amount("vlog") == "turns"
