"""Finding by date, subject and device; a story from any selection; job control; photo touch-up."""
import os
from pathlib import Path
import time
from datetime import date, datetime

import cv2
import numpy as np
import pytest
from conftest import ff
from fastapi.testclient import TestClient
from test_compose import sea

from iss import compose, db, find, jobs, media, photo, server, story

TODAY = date(2026, 12, 7)


@pytest.mark.parametrize("text, start, end, label, rest", [
    ("Dec 2024", "2024-12-01", "2025-01-01", "December 2024", ""),
    ("show me everything from December 2024", "2024-12-01", "2025-01-01", "December 2024", "show me everything"),
    ("mavic sunsets 2023", "2023-01-01", "2024-01-01", "2023", "mavic sunsets"),
    ("photos from 2024-03-05", "2024-03-05", "2024-03-06", "March 5, 2024", "photos"),
    ("5th of July 2025 fireworks", "2025-07-05", "2025-07-06", "July 5, 2025", "fireworks"),
    ("Jan 2024 to Mar 2024 hiking", "2024-01-01", "2024-04-01", "January 2024 to March 2024", "hiking"),
    ("between June 2023 and August 2023", "2023-06-01", "2023-09-01", "June 2023 to August 2023", ""),
    ("surfing last summer", "2026-06-01", "2026-09-01", "Summer 2026", "surfing"),
    ("winter 2024", "2024-12-01", "2025-03-01", "Winter 2024–25", ""),
    ("last 3 months", "2026-09-08", "2026-12-08", "The last 3 months", ""),
    ("last month", "2026-11-01", "2026-12-01", "November 2026", ""),
    ("this year drone footage", "2026-01-01", "2027-01-01", "2026", "drone footage"),
    ("october", "2026-10-01", "2026-11-01", "October 2026", ""),
    ("12/2024", "2024-12-01", "2025-01-01", "December 2024", ""),
])
def test_times_are_read(text, start, end, label, rest):
    w = find.parse_when(text, TODAY)
    assert (w["start"], w["end"], w["label"], w["rest"]) == (start, end, label, rest)


def test_no_time_named():
    for text in ("waterfalls", "the long march", "may I see the dogs", "Feb 31 2024", ""):
        w = find.parse_when(text, TODAY)
        assert w is None or w["label"] == "2024"  # an impossible day falls back to its year


def test_device_names():
    assert media.device_name("Google", "Pixel 10") == "Google Pixel 10"
    assert media.device_name("Apple", "iPhone 16 Pro") == "Apple iPhone 16 Pro"
    assert media.device_name("SONY", "ILCE-7C") == "Sony ILCE-7C"
    assert media.device_name("samsung", "Samsung Galaxy S25") == "Samsung Galaxy S25"
    assert media.device_name(None, None, "PXL_20250101_120000.mp4") == "Google Pixel"
    assert media.device_name(None, None, "clip.mp4") == "Unknown camera"


@pytest.fixture()
def library(home, tmp_path):
    """Photos from three months, shot on three devices. One has a horizon that tilts 3 degrees."""
    d = tmp_path / "SSD" / "photos"
    d.mkdir(parents=True)
    for name, vf, when in (("beach_01.JPG", "null", "2024-12-05T10:00:00"), ("beach_02.JPG", "hue=h=90", "2024-12-20T16:00:00"),
                           ("city_01.JPG", "negate", "2025-06-10T12:00:00")):
        ff(["-f", "lavfi", "-i", "testsrc2=s=1600x1200", "-vf", vf, "-frames:v", "1", "-q:v", "2", str(d / name)])
        t = datetime.fromisoformat(when).timestamp()
        os.utime(d / name, (t, t))
    cv2.imwrite(str(d / "sea_tilt.JPG"), sea(3.0), [cv2.IMWRITE_JPEG_QUALITY, 95])
    t = datetime.fromisoformat("2025-06-11T09:00:00").timestamp()
    os.utime(d / "sea_tilt.JPG", (t, t))
    assert story.drive_pipeline(d.parent, stories=False)["indexed"] == 4
    with db.session() as con:
        con.execute("UPDATE clips SET camera='DJI Mavic 3' WHERE src_name LIKE 'beach%'")
        con.execute("UPDATE clips SET camera='Google Pixel 10' WHERE src_name LIKE 'city%'")
        con.execute("UPDATE clips SET camera='Sony A7C' WHERE src_name LIKE 'sea%'")
        return {c["src_name"]: c for c in db.rows(con.execute("SELECT * FROM clips"))}


def test_find_by_time_subject_and_device(library):
    names = lambda r: sorted(i["name"] for i in r["items"])  # noqa: E731
    r = find.search("Dec 2024", today=TODAY)
    assert names(r) == ["beach_01.JPG", "beach_02.JPG"] and r["title"] == "December 2024" and r["photos"] == 2
    assert names(find.search("everything from june 2025", today=TODAY)) == ["city_01.JPG", "sea_tilt.JPG"]
    assert find.search("2019", today=TODAY)["total"] == 0
    r = find.search("beaches", today=TODAY)  # no content search here: matched by name, plural or not
    assert names(r) == ["beach_01.JPG", "beach_02.JPG"] and r["items"][0]["why"].startswith("Named") and r["notes"]
    assert find.search("giraffes", today=TODAY)["total"] == 0
    r = find.search("pixel", today=TODAY)
    assert r["devices"] == ["Google Pixel 10"] and names(r) == ["city_01.JPG"] and r["subject"] is None
    r = find.search("drone photos from 2024", today=TODAY)
    assert r["devices"] == ["DJI Mavic 3"] and r["kind"] == "photo" and r["total"] == 2 and r["subject"] is None
    assert find.search("videos from 2024", today=TODAY)["total"] == 0
    r = find.search("", start="2025-06-01", end="2025-07-01", device="Sony A7C")  # the filters, with nothing typed
    assert names(r) == ["sea_tilt.JPG"] and r["when"]["label"] == "June 2025" and r["title"] == "June 2025 · Sony A7C"
    assert find.search("")["total"] == 4
    assert [(m["month"], m["photos"]) for m in find.timeline()] == [("2025-06", 2), ("2024-12", 2)]
    assert {d["name"]: d["photos"] for d in find.devices()} == {"DJI Mavic 3": 2, "Google Pixel 10": 1, "Sony A7C": 1}


def test_story_from_a_selection(library):
    ids = [library["beach_01.JPG"]["id"], library["beach_02.JPG"]["id"], library["city_01.JPG"]["id"]]
    plan = story.plan_story(None, music=False, clip_ids=ids, title="Beach and city")
    used = [s["clip_id"] for sc in plan["scenes"] for s in sc["segments"]]
    assert plan["title"] == "Beach and city" and used == ids and plan["started_at"].startswith("2024-12-05")
    assert len(plan["scenes"]) == 3  # months apart: three scenes
    with pytest.raises(ValueError, match="library"):
        story.plan_story(None, clip_ids=[98765])
    with TestClient(server.app) as client:
        assert client.get("/api/find", params={"q": "Dec 2024"}).json()["total"] == 2
        over = client.get("/api/find/overview").json()
        assert len(over["months"]) == 2 and len(over["devices"]) == 3
        assert client.post("/api/find/story", json={"ids": []}).status_code == 400
        assert client.post("/api/find/index").status_code == 400  # content search is not installed here
        j = client.post("/api/find/story", json={"ids": ids[:2], "title": "December beaches", "music": False}).json()
        for _ in range(240):
            j = client.get(f"/api/jobs/{j['id']}").json()
            if j["status"] in jobs.FINISHED:
                break
            time.sleep(0.25)
        assert j["status"] == "done", j
        st = client.get("/api/stories").json()[0]
        assert st["title"] == "December beaches" and st["clips"] == 2 and st["exists"]
        # a story made from several shoots can still be re-cut in the editor
        full = client.get(f"/api/stories/{st['id']}/plan").json()
        assert {c["id"] for c in full["clips"]} >= set(ids[:2]) and len(full["plan"]["scenes"]) == 2


def test_jobs_can_be_cancelled_and_removed(home):
    def slow(progress):
        for i in range(400):
            progress(i, 400, "Working")
            time.sleep(0.02)
        return {}
    a = jobs.submit("demo", "First", slow, pool="music")
    b = jobs.submit("demo", "Second", slow, pool="music")
    time.sleep(0.2)
    assert jobs.get(a["id"])["status"] == "running" and jobs.get(b["id"])["status"] == "queued"
    with pytest.raises(ValueError):
        jobs.remove(a["id"])  # still going
    assert jobs.cancel(b["id"])["status"] == "cancelled"  # never starts
    assert jobs.cancel(a["id"])["stopping"] is True
    for _ in range(100):
        if jobs.get(a["id"])["status"] == "cancelled":
            break
        time.sleep(0.05)
    a, b = jobs.get(a["id"]), jobs.get(b["id"])
    assert a["status"] == "cancelled" and a["finished"] and b["run_started"] is None
    assert jobs.cancel("nope") is None and jobs.cancel(a["id"])["status"] == "cancelled"  # cancelling twice is harmless
    with TestClient(server.app) as client:
        assert client.post("/api/jobs/nope/cancel").status_code == 404
        assert client.delete(f"/api/jobs/{a['id']}").json() == {"ok": True}
        assert client.delete(f"/api/jobs/{a['id']}").status_code == 404
        assert client.delete("/api/jobs").json()["removed"] >= 1
        assert all(j["id"] not in (a["id"], b["id"]) for j in client.get("/api/jobs").json())
    c = jobs.submit("demo", "Third", lambda p: {"ok": 1}, pool="music")  # the queue still works afterwards
    for _ in range(100):
        if jobs.get(c["id"])["status"] == "done":
            break
        time.sleep(0.05)
    assert jobs.get(c["id"])["status"] == "done"


def test_grain_is_measured_where_the_picture_is_flat():
    rng = np.random.default_rng(0)
    clean = sea(0)
    busy = clean.astype(np.float32)
    busy[200:] += np.kron(rng.normal(0, 40, (35, 90, 1)), np.ones((8, 8, 1)))  # hard-edged detail below a plain sky
    busy = np.clip(busy, 0, 255).astype(np.uint8)
    noisy = np.clip(clean + rng.normal(0, 8, clean.shape), 0, 255).astype(np.uint8)
    assert photo.noise_level(clean) < photo.GRAIN_OK and photo.noise_level(busy) < photo.GRAIN_OK  # detail is not grain
    assert photo.noise_level(noisy) > photo.GRAIN_OK * 2
    fixed = photo.apply_edit(noisy, {**photo.DEFAULT_EDIT, "auto": False, "denoise": 0.8})
    assert photo.noise_level(fixed) < photo.GRAIN_OK


def test_touch_up_levels_the_horizon_and_reports(library):
    c = library["sea_tilt.JPG"]
    assert abs(c["metrics"]["tilt"] - 3.0) < 0.5
    r = photo.touch_up(c["id"])
    e = r["edit"]
    assert abs(e["straighten"] - 3.0) < 0.5 and e["auto"] and [x["key"] for x in r["changes"]] == ["auto", "straighten", "sharpen"] and "Horizon levelled" in r["changes"][1]["title"]
    after = photo.apply_edit(photo.load(c["path"]), e)
    assert after.shape[0] < 480 and after.shape[1] < 720  # trimmed to fit, no empty corners
    assert abs(compose.measure(after).get("tilt", 0)) < 0.6
    assert photo._clip(c["id"])["edit"] == e  # kept as the photo's edit; the file is untouched
    checks = {k["name"]: k for k in r["stock"]["checks"]}
    assert checks["Size"]["ok"] is False and "megapixels" in checks["Size"]["note"]  # a 720 x 480 test picture
    assert checks["Horizon"]["ok"] is True and checks["People"]["ok"] is None and r["stock"]["ready"] is False
    assert photo.stock_report(c, photo.DEFAULT_EDIT)["checks"][4]["ok"] is False  # without the edit, the horizon tilts
    # a picture that is already fine gets the gentle fix and nothing else
    plain = photo.touch_up(library["beach_01.JPG"]["id"], save=False)
    assert plain["edit"]["straighten"] == 0 and plain["edit"]["exposure"] == 0 and [x["key"] for x in plain["changes"]] == ["auto", "sharpen"] and all(x["about"] for x in plain["changes"])
    with TestClient(server.app) as client:
        pid = library["city_01.JPG"]["id"]
        mine = client.put(f"/api/photos/{pid}/edit", json={"exposure": 0.3, "straighten": 2.0, "denoise": 0.5}).json()
        assert mine["straighten"] == 2.0 and mine["denoise"] == 0.5
        assert client.get(f"/api/photos/{pid}/preview", params={"straighten": 4, "denoise": 0.3}).status_code == 200
        assert client.post("/api/photos/999/touchup").status_code == 404
        assert client.post(f"/api/photos/{c['id']}/touchup").json()["edit"]["straighten"] == e["straighten"]
        assert [k["name"] for k in client.get(f"/api/photos/{c['id']}/stock").json()["checks"]][:4] == ["Size", "Focus", "Exposure", "Grain"]
    done = photo.touch_up_keepers()
    with db.session() as con:
        rows = db.rows(con.execute("SELECT id, verdict, user_verdict, edit FROM clips"))
    keep = [x for x in rows if (x["user_verdict"] or x["verdict"]) == "keep"]
    assert done["touched"] + done["left_alone"] == len(keep) and not done["errors"]
    assert next(x for x in rows if x["id"] == pid)["edit"]["exposure"] == 0.3  # your own edit is left alone


def test_photo_reel_with_shutter_sound_and_edits(library, tmp_path):
    """Picked photos become a short video: each held as long as asked, a shutter click on every cut, edits applied."""
    import subprocess

    from iss import config
    ids = [library[n]["id"] for n in ("beach_01.JPG", "beach_02.JPG", "city_01.JPG")]
    photo.save_edit(ids[1], {"bw": True})
    plan = story.plan_story(None, music=False, clip_ids=ids, title="Reel", photo_seconds=2.0, shutter=True)
    segs = [s for sc in plan["scenes"] for s in sc["segments"]]
    assert [s["length"] for s in segs] == [2.0, 2.0, 2.0] and plan["render"]["shutter"] and plan["duration"] == 6.0
    assert segs[1]["edit"]["bw"] is True and segs[0]["edit"] is None
    # a long selection is used whole unless a length is asked for
    many = story.plan_story(None, music=False, clip_ids=ids, photo_seconds=10, target=None)
    assert many["duration"] == 30.0 and story.plan_story(None, 12, False, clip_ids=ids, photo_seconds=10)["duration"] <= 14
    made = story.render_story(plan)
    assert abs(made["duration"] - 6.0) < 0.05 and made["clips"] == 3
    wav, png = tmp_path / "a.wav", tmp_path / "f.png"
    ff(["-i", made["path"], "-ac", "1", "-ar", "8000", str(wav)])
    import wave
    with wave.open(str(wav)) as w:
        a = np.abs(np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32))
    loud = lambda t: float(a[int((t - 0.1) * 8000):int((t + 0.12) * 8000)].max())  # noqa: E731
    assert min(loud(2.0), loud(4.0)) > 3000 and max(loud(1.0), loud(3.0), loud(5.0)) < 200  # clicks on the cuts only
    ff(["-ss", "3.0", "-i", made["path"], "-frames:v", "1", str(png)])
    mid = cv2.imread(str(png)).astype(np.int16)
    assert np.abs(mid[..., 0] - mid[..., 2]).mean() < 4  # the second photo is shown in black and white, as edited
    assert (config.app_dir() / "render").exists() and not any((config.app_dir() / "render").iterdir())  # nothing left behind
    del subprocess


def test_generated_music(home):
    from iss import compose_music, music
    a, info = compose_music.song("chill", 20, seed=1)
    b, _ = compose_music.song("chill", 20, seed=2)
    again, _ = compose_music.song("chill", 20, seed=1)
    assert a.ndim == 2 and a.shape[1] == 2 and 15 < info["seconds"] < 40 and info["bpm"] == 86 and info["key"] == "C major"
    assert np.abs(a).max() <= 0.9 + 1e-6 and float((a ** 2).mean() ** 0.5) > 0.05  # audible, never clipped
    assert np.array_equal(a, again) and not np.array_equal(a, b)  # each new track differs; the same one is repeatable
    assert set(compose_music.PRESETS) == set(music.VIBES)
    click = compose_music.shutter()
    assert 0.1 < len(click) / 48000 < 0.3 and np.abs(click).max() <= 0.8 + 1e-6
    made = music.generate("dreamy", 20)
    with db.session() as con:
        t = db.row(con.execute("SELECT * FROM tracks WHERE id=?", (made["id"],)).fetchone())
    assert t["status"] == "analyzed" and t["vibe"] == "dreamy" and t["bpm"] == 70 and t["title"] == "Generated · Dreamy 1"
    assert t["beats"][:3] == [0.0, 0.857, 1.714] and t["sections"] and t["tags"]["artist"] == "Generated in the app"
    assert music.generate("dreamy", 20)["title"] == "Generated · Dreamy 2"
    assert story.pick_track(15, vibe="dreamy")["vibe"] == "dreamy"
    with pytest.raises(ValueError):
        music.generate("polka")
    with TestClient(server.app) as client:
        assert client.post("/api/music/generate", json={"vibe": "polka"}).status_code == 400
        assert client.post("/api/find/story", json={"ids": [1], "generate": "polka"}).status_code == 400
        j = client.post("/api/music/generate", json={"vibe": "adventure", "seconds": 20}).json()
        for _ in range(240):
            j = client.get(f"/api/jobs/{j['id']}").json()
            if j["status"] in jobs.FINISHED:
                break
            time.sleep(0.25)
        assert j["status"] == "done" and j["result"]["bpm"] == 108, j
        assert any(x["title"] == "Generated · Adventure 1" for x in client.get("/api/music").json())


def test_reel_with_a_composed_track(library):
    ids = [library[n]["id"] for n in ("beach_01.JPG", "beach_02.JPG", "city_01.JPG")]
    with TestClient(server.app) as client:
        j = client.post("/api/find/story", json={"ids": ids, "title": "Chill reel", "photo_seconds": 2.5, "shutter": True,
                                                 "generate": "chill"}).json()
        for _ in range(400):
            j = client.get(f"/api/jobs/{j['id']}").json()
            if j["status"] in jobs.FINISHED:
                break
            time.sleep(0.25)
        assert j["status"] == "done", j
        st = client.get("/api/stories").json()[0]
        assert st["title"] == "Chill reel" and st["track"] == "Generated · Chill 1" and st["clips"] == 3 and 5 < st["duration"] < 10


def test_cuts_on_your_marks(library):
    """Marks tapped on a song are kept with it, and a video can put its cuts exactly on them."""
    from iss import config, music, prompt
    song, plain = music.generate("chill", 30), music.generate("dreamy", 30)
    ids = [library[n]["id"] for n in ("beach_01.JPG", "beach_02.JPG", "city_01.JPG")]
    with TestClient(server.app) as client:
        base = f"/api/music/{song['id']}"
        assert all(t["marks"] == [] for t in client.get("/api/music").json())
        # taps arrive in any order; doubles, the very start and anything past the end are dropped
        assert client.patch(base, json={"marks": [7.5, 2.0, 2.1, -1, 0.0, 999, 4.5]}).json()["marks"] == [2.0, 4.5, 7.5]
        assert [t["marks"] for t in client.get("/api/music").json() if t["id"] == song["id"]] == [[2.0, 4.5, 7.5]]
        beats = client.get(base + "/beats").json()["beats"]
        assert len(beats) > 20 and client.get("/api/music/9999/beats").status_code == 404
        bars = client.patch(f"/api/music/{plain['id']}", json={"fill": "bar"}).json()["marks"]
        assert len(bars) >= 5
        grid = client.get(f"/api/music/{plain['id']}/beats").json()["beats"]
        assert bars[:3] == [round(b, 3) for b in grid[4:13:4]]
        assert len(client.patch(f"/api/music/{plain['id']}", json={"fill": "sections"}).json()["marks"]) >= 1
        assert client.patch(f"/api/music/{plain['id']}", json={"fill": "waltz"}).status_code == 400
        assert client.patch("/api/music/9999", json={"marks": [1.0]}).status_code == 404
        assert client.patch(f"/api/music/{plain['id']}", json={"marks": []}).json()["marks"] == []  # cleared
        assert client.post("/api/find/story", json={"ids": ids, "sync": "polka"}).status_code == 400
        was = config.load()["music_sync"]
        assert client.put("/api/config", json={"music_sync": "polka"}).status_code == 400
        assert client.put("/api/config", json={"music_sync": "marks"}).status_code == 200
        # with "on my marks" as the default, a song that has marks is the one picked
        assert story.plan_story(None, music=True, clip_ids=ids, photo_seconds=3)["track"]["id"] == song["id"]
        client.put("/api/config", json={"music_sync": was})

    plan = story.plan_story(None, music=True, track_id=song["id"], clip_ids=ids, photo_seconds=3, sync="marks")
    segs = [s for sc in plan["scenes"] for s in sc["segments"]]
    assert [s["length"] for s in segs] == [2.0, 2.5, 3.0] and plan["sync"] == "marks" and plan["track"]["offset"] == 0.0
    assert any("2 of 2 cuts landed on a mark" in n for n in plan["notes"])
    typed = story.plan_story(None, music=True, track_id=song["id"], clip_ids=ids, photo_seconds=3,
                             request={"directives": prompt.parse_rules("cut it on my marks"), "notes": []})
    assert [s["length"] for sc in typed["scenes"] for s in sc["segments"]][:2] == [2.0, 2.5]
    # the music library shows which part of a song each finished video plays
    made = story.render_story(plan)
    with TestClient(server.app) as client:
        used = {t["id"]: t["used"] for t in client.get("/api/music").json()}
    assert used[plain["id"]] == [] and len(used[song["id"]]) == 1
    assert used[song["id"]][0]["start"] == 0.0 and abs(used[song["id"]][0]["end"] - made["duration"]) < 0.05
    # a song without marks: say so and fall back to the beat
    bare = story.plan_story(None, music=True, track_id=plain["id"], clip_ids=ids, photo_seconds=3, sync="marks")
    assert any("has no cut marks yet" in n for n in bare["notes"])
    # presets: a cut every bar
    bar = story.plan_story(None, music=True, track_id=song["id"], clip_ids=ids, photo_seconds=3, sync="bar")
    lens = [s["length"] for sc in bar["scenes"] for s in sc["segments"]]
    period = 60 / 86
    assert all(abs(x - 4 * period) < 0.02 for x in lens[:2]) and any("a cut every 4 beats" in n for n in bar["notes"])
    with pytest.raises(ValueError, match="sync must be"):
        story.plan_story(None, music=True, clip_ids=ids, sync="polka")

    # clips too short to reach a mark keep their length, and the cut after them lands on it
    segs = [{"win": [0, 2.0], "length": 2.0}, {"win": [0, 8.0], "length": 3.0}, {"win": [0, 8.0], "length": 3.0},
            {"win": [0, 8.0], "length": 3.0}, {"win": [0, 8.0], "length": 3.0}]
    assert story.cut_on_marks(segs, [5.0, 5.1, 9.0]) == 2
    assert [round(s["length"], 2) for s in segs] == [2.0, 3.0, 4.0, 3.0, 3.0]  # cuts at 2 (own), 5 and 9 (marks), then as planned
    sliver = [{"win": [0, 2.9], "length": 2.9}, {"win": [0, 8.0], "length": 3.0}, {"win": [0, 8.0], "length": 3.0}]
    story.cut_on_marks(sliver, [3.0])
    assert [round(s["length"], 2) for s in sliver] == [2.4, 0.6, 3.0]  # no 0.1 s flash before the mark


def test_jobs_can_be_paused_and_resumed(home):
    seen = []

    def count(progress):
        for i in range(40):
            progress(i, 40, f"step {i}")
            seen.append(i)
            time.sleep(0.02)
        return {"n": len(seen)}

    def wait(jid, ok):
        for _ in range(300):
            j = jobs.get(jid)
            if ok(j):
                return j
            time.sleep(0.02)
        raise AssertionError(jobs.get(jid))

    a = jobs.submit("demo", "Counting", count, pool="music")
    b = jobs.submit("demo", "Behind it", lambda p: {"ok": 1}, pool="music")
    wait(a["id"], lambda j: j["done"] >= 3)
    with TestClient(server.app) as client:
        assert client.post(f"/api/jobs/{a['id']}/pause").json()["paused"] is True
        held = wait(a["id"], lambda j: j["held"])
        at = len(seen)
        time.sleep(0.4)
        assert len(seen) == at and held["status"] == "running" and jobs.get(b["id"])["status"] == "queued"  # nothing moves
        assert client.post("/api/jobs/nope/pause").status_code == 404 and client.post("/api/jobs/nope/resume").status_code == 404
        assert client.post(f"/api/jobs/{a['id']}/resume").json()["paused"] is False
    done = wait(a["id"], lambda j: j["status"] == "done")
    assert done["result"] == {"n": 40} and seen == list(range(40)) and done["paused_for"] >= 0.35 and not done["held"]
    wait(b["id"], lambda j: j["status"] == "done")
    # a paused job can still be stopped, and a waiting job paused before its turn holds until resumed
    c = jobs.submit("demo", "Again", count, pool="music")
    d = jobs.submit("demo", "Waits", lambda p: {"ok": 2}, pool="music")
    jobs.pause(d["id"])
    jobs.pause(c["id"])
    wait(c["id"], lambda j: j["held"])
    jobs.cancel(c["id"])
    assert wait(c["id"], lambda j: j["status"] == "cancelled")["held"] is False
    assert wait(d["id"], lambda j: j["held"])["result"] is None
    jobs.pause(d["id"], False)
    assert wait(d["id"], lambda j: j["status"] == "done")["result"] == {"ok": 2}
    assert jobs.pause(d["id"])["paused"] is False  # nothing to pause once it is finished


def test_file_types_can_be_left_out(home, tmp_path):
    """Unticked file types are skipped by imports and indexing; everything else is as before."""
    from iss import config, ingest, music
    src = tmp_path / "card"
    src.mkdir()
    for n in ("a.JPG", "b.tif", "c.DNG", "d.mp4", "e.mov", "notes.txt", "s.mp3", "t.wav"):
        (src / n).write_bytes(b"x")
    names = lambda: [f.name for f in ingest.scan_media(src)]  # noqa: E731
    assert names() == ["a.JPG", "b.tif", "c.DNG", "d.mp4", "e.mov"]
    with TestClient(server.app) as client:
        ft = client.get("/api/filetypes").json()
        assert ".mp4" in ft["video"] and ".dng" in ft["photo"] and ".mp3" in ft["audio"] and ft["skip"] == []
        assert client.put("/api/config", json={"skip_types": [".exe"]}).status_code == 400
        assert client.put("/api/config", json={"skip_types": [".TIF", ".dng", ".mov", ".wav"]}).status_code == 200
        assert client.get("/api/filetypes").json()["skip"] == [".dng", ".mov", ".tif", ".wav"]
        assert names() == ["a.JPG", "d.mp4"] and [f.name for f in music.scan_folder(src)] == ["s.mp3"]
        assert ingest.describe_source(src)["files"] == 2
        assert client.put("/api/config", json={"skip_types": []}).status_code == 200
    assert len(names()) == 5 and len(music.scan_folder(src)) == 2 and config.load()["skip_types"] == []


def test_weak_photos_go_to_a_folder_first_and_are_deleted_only_when_confirmed(library, tmp_path):
    from iss import cleanup, ingest
    ssd = tmp_path / "SSD"
    best, dup, weak, kept = (library[n] for n in ("beach_01.JPG", "beach_02.JPG", "city_01.JPG", "sea_tilt.JPG"))
    with db.session() as con:
        con.execute("UPDATE clips SET similar_to=?, set_id=?, verdict='review' WHERE id=?", (best["id"], best["id"], dup["id"]))
        con.execute("UPDATE clips SET set_id=?, verdict='keep' WHERE id=?", (best["id"], best["id"]))
        con.execute("UPDATE clips SET verdict='reject', reasons=? WHERE id=?", (db.dumps(["Out of focus"]), weak["id"]))
        con.execute("UPDATE clips SET verdict='reject', user_verdict='keep' WHERE id=?", (kept["id"],))
    o = cleanup.overview()
    assert {(r["name"], r["group"]) for r in o["candidates"]} == {("beach_02.JPG", "similar"), ("city_01.JPG", "weak")}
    assert o["spared"]["kept"] == 1 and o["held"] == [] and o["bytes"] > 0
    assert next(r for r in o["candidates"] if r["group"] == "similar")["pick_name"] == "beach_01.JPG"
    assert next(r for r in o["candidates"] if r["group"] == "weak")["why"] == "Out of focus"

    # step 1: a move, never a delete. Photos you kept or that are not weak cannot be moved even if asked.
    r = cleanup.hold([dup["id"], weak["id"], kept["id"], best["id"]])
    assert r == {"moved": 2, "failed": [], "skipped": 2}
    hold = ssd / cleanup.HOLD
    assert sorted(p.name for p in hold.rglob("*.JPG")) == ["beach_02.JPG", "city_01.JPG"]
    assert (hold / "photos" / "city_01.JPG").read_bytes() and not Path(weak["path"]).exists()
    assert Path(best["path"]).exists() and Path(kept["path"]).exists()
    assert sorted(f.name for f in ingest.scan_media(ssd)) == ["beach_01.JPG", "sea_tilt.JPG"]  # not indexed again
    o = cleanup.overview()
    assert o["candidates"] == [] and len(o["held"]) == 2 and o["folders"] == [str(hold)]
    assert all(h["from"] and h["there"] for h in o["held"])
    assert {h["why"] for h in o["held"]} == {"Out of focus", "Similar to a better shot"}  # still says why it was weak

    # put one back: same place, same verdict as before
    assert cleanup.restore([weak["id"]]) == {"restored": 1, "failed": []}
    with db.session() as con:
        back = db.row(con.execute("SELECT path, user_verdict, trashed_at FROM clips WHERE id=?", (weak["id"],)).fetchone())
    assert back == {"path": weak["path"], "user_verdict": None, "trashed_at": None} and Path(weak["path"]).exists()

    # step 2: for good, only with the word, only what is in the folder
    with pytest.raises(ValueError):
        cleanup.purge([dup["id"]], "yes")
    with TestClient(server.app) as client:
        assert client.post("/api/cleanup/delete", json={"ids": [dup["id"]], "confirm": "delete"}).status_code == 400
        assert client.post("/api/cleanup/hold", json={"ids": []}).status_code == 400
        assert len(client.get("/api/cleanup").json()["held"]) == 1
    r = cleanup.purge([dup["id"], best["id"], weak["id"]], cleanup.CONFIRM)
    assert r["deleted"] == 1 and r["bytes"] > 0 and r["failed"] == []
    assert not hold.exists()  # emptied, so the folder itself is tidied away
    assert Path(best["path"]).exists() and Path(weak["path"]).exists() and not Path(dup["path"]).exists()
    with db.session() as con:
        assert {r["id"] for r in con.execute("SELECT id FROM clips")} == {best["id"], weak["id"], kept["id"]}
    # a held photo whose drive is unplugged is not forgotten
    cleanup.hold([weak["id"]])
    moved = next(hold.rglob("city_01.JPG"))
    moved.rename(tmp_path / "elsewhere.JPG")
    r = cleanup.purge([weak["id"]], cleanup.CONFIRM)
    assert r["deleted"] == 0 and "drive" in r["failed"][0]["error"] and len(cleanup.overview()["held"]) == 1


def test_story_in_the_order_given(cards, home, tmp_path):
    """Another program plans the video: its clips play in the order it gives, each from where it says."""
    import shutil
    from iss import analyze, ingest, music
    drive = tmp_path / "drive"
    shutil.copytree(cards["sony"], drive / "A7C")
    shutil.copytree(cards["dji"], drive / "DRONE")
    analyze.analyze_many(ingest.index_source(drive)["clip_ids"])
    with db.session() as con:
        by = {c["src_name"]: c for c in db.rows(con.execute("SELECT * FROM clips"))}
    steady, take, aerial, pan = (by[n]["id"] for n in ("C0001.MP4", "C0005.MP4", "DJI_0001.MP4", "DJI_0002.MP4"))
    shots = lambda plan: [s for sc in plan["scenes"] for s in sc["segments"]]  # noqa: E731
    used = lambda plan: [s["clip_id"] for s in shots(plan)]  # noqa: E731

    # without `ordered`, nothing changes: the selection is arranged by when it was shot, whatever order it came in
    was = story.plan_story(None, music=False, clip_ids=[pan, steady, aerial])
    assert was == story.plan_story(None, music=False, clip_ids=[aerial, pan, steady], ordered=False)
    assert used(was) != [pan, steady, aerial] and sorted(used(was)) == sorted([pan, steady, aerial])
    both_takes = story.plan_story(None, music=False, clip_ids=[steady, take])
    assert len(used(both_takes)) == 1  # the weaker duplicate take is left out

    # in the order given: no aerial opener, no strongest clip last, one scene
    plan = story.plan_story(None, music=False, clip_ids=[pan, steady, aerial], ordered=True, title="Plan")
    assert used(plan) == [pan, steady, aerial] and len(plan["scenes"]) == 1
    best = {s["clip_id"]: (s["start"], s["length"]) for s in shots(plan)}
    assert all(by_id["best_start"] <= best[by_id["id"]][0] <= by_id["best_end"] for by_id in by.values() if by_id["id"] in best)
    # a shot may come back, and both takes of a shot can be used
    again = story.plan_story(None, music=False, clip_ids=[steady, pan, steady, take], ordered=True)
    assert used(again) == [steady, pan, steady, take]
    # a set length does not reorder or drop anything
    assert used(story.plan_story(None, 3, False, clip_ids=[pan, steady, aerial], ordered=True)) == [pan, steady, aerial]

    # a start and a length per clip, clamped to the clip like the editor's in and out points
    long = float(by["DJI_0001.MP4"]["duration"])
    cut = story.plan_story(None, music=False, clip_ids=[pan, steady, aerial, steady], ordered=True, cuts=[
        {"id": steady, "start": 1.0, "seconds": 2.0}, {"id": aerial, "start": 99, "seconds": 99},
        {"id": steady, "start": -3, "seconds": 0.1}])
    got = [(s["start"], s["length"]) for s in shots(cut)]
    assert got[0] == best[pan]                                   # no cut given: its best moment
    assert got[1] == (1.0, 2.0)
    assert got[2] == (round(long - 0.5, 3), 0.5)                 # past the end: the last half second
    assert got[3] == (0.0, 0.5)                                  # the second time the clip comes, its second cut
    only_len = shots(story.plan_story(None, music=False, clip_ids=[steady, pan], ordered=True,
                                      cuts=[{"id": steady, "seconds": 4.5, "start": None}]))[0]
    assert only_len["length"] == 4.5 and 0 <= only_len["start"] <= float(by["C0001.MP4"]["duration"]) - 4.5 + 1e-6
    loose = story.plan_story(None, music=False, clip_ids=[pan, steady, aerial], cuts=[{"id": steady, "start": 1.0, "seconds": 2.0}])
    assert used(loose) == used(was)  # cuts without `ordered`: arranged as always, with that clip cut as asked
    assert [(s["start"], s["length"]) for s in shots(loose) if s["clip_id"] == steady] == [(1.0, 2.0)]
    with pytest.raises(ValueError, match="not in ids"):
        story.plan_story(None, music=False, clip_ids=[steady], ordered=True, cuts=[{"id": pan, "start": 0, "seconds": 1}])

    # beat sync still moves the cuts: a given length lands on a beat near it, and the given start stays
    song = music.generate("chill", 30)
    cuts = [{"id": i, "start": 0.5, "seconds": 1.3} for i in (pan, steady, aerial)]
    on = story.plan_story(None, music=True, track_id=song["id"], clip_ids=[pan, steady, aerial], ordered=True, cuts=cuts, sync="tight")
    assert used(on) == [pan, steady, aerial] and all(s["start"] == 0.5 for s in shots(on))
    assert any("2 of 2 cuts landed on a beat" in n for n in on["notes"])
    assert all(0.6 < s["length"] < 2.0 and s["length"] != 1.3 for s in shots(on)[:2])
    off = story.plan_story(None, music=True, track_id=song["id"], clip_ids=[pan, steady, aerial], ordered=True, cuts=cuts, sync="off")
    assert [s["length"] for s in shots(off)] == [1.3, 1.3, 1.3]

    with TestClient(server.app) as client:
        body = {"ids": [pan, steady, aerial], "ordered": True, "music": False, "title": "From a plan",
                "cuts": [{"id": steady, "start": 1.0, "seconds": 2.0}]}
        job = client.post("/api/find/story", json=body).json()
        for _ in range(600):
            j = client.get(f"/api/jobs/{job['id']}").json()
            if j["status"] in jobs.FINISHED:
                break
            time.sleep(0.2)
        assert j["status"] == "done", j["error"]
        made = client.get(f"/api/stories/{j['result']['id']}/plan").json()["plan"]
        assert used(made) == [pan, steady, aerial] and (shots(made)[1]["start"], shots(made)[1]["length"]) == (1.0, 2.0)
        assert client.post("/api/find/story", json={"ids": [steady], "cuts": [{"id": pan}]}).status_code == 400
