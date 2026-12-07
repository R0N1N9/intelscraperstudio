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

    assert story.clean_speed(None) == 1.0 and story.clean_speed("0.5") == 0.5 and story.clean_speed(9) == 4.0
    assert story.clean_speed(0.01) == 0.25 and story.clean_speed("fast") == 1.0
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
