"""The trip vlog: a rule-based cut of a whole trip. A made-up trip of three places filmed by a drone (GPS, right
clock) and a camera (no GPS, clock three hours behind), with photos and a song on a 120 BPM grid."""
import re
import json
import subprocess
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from fastapi.testclient import TestClient

from iss import config, db, ingest, jobs, places, server, story, trip
from tests.conftest import make_clip, synth_song

PLACES = {"A": (19.72, -155.08, datetime(2025, 3, 1, 10, 0, tzinfo=timezone.utc)),      # Hilo
          "B": (19.42, -155.29, datetime(2025, 3, 1, 15, 0, tzinfo=timezone.utc)),      # the volcano
          "C": (20.89, -156.47, datetime(2025, 3, 2, 11, 0, tzinfo=timezone.utc))}      # Maui, the next day
SKEW = timedelta(hours=3)       # the camera's clock runs this far behind


def _hash(n: int) -> str:
    rng = np.random.default_rng(n)
    return "".join(f"{int(x):x}" for x in rng.integers(0, 16, 16))


@pytest.fixture()
def journey(home):
    """The catalog of that trip. The files are empty stand-ins: the plan is made from the catalog alone."""
    files = home / "trip"
    files.mkdir()
    rows, n = [], 0

    def add(name, kind, camera, when, gps=None, focal=None, same_as=None, steady=0, verdict="keep", dur=12.0):
        nonlocal n
        n += 1
        p = files / name
        p.write_bytes(b"x")
        meta = {"rotation": 0, **({"focal_35mm": focal} if focal else {}), **({"altitude_m": 80} if camera == "FC3582" else {})}
        rows.append((n, 1, f"h{n}", name, str(p), kind, camera, dur if kind == "video" else None, 1920, 1080, when.isoformat(),
                     gps[0] if gps else None, gps[1] if gps else None, json.dumps(meta), "analyzed", 70 + n % 7, verdict,
                     json.dumps({"focus": 70 + n % 9, "steady": steady, "light": 60 + n % 11, "movement_px": 0.5}),
                     3.0 if kind == "video" else None, 9.0 if kind == "video" else None, _hash(same_as or n)))
        return n

    for key, (lat, lon, at) in PLACES.items():
        for i in range(3):      # the drone: GPS and the right time
            add(f"DJI_{key}{i}.MP4", "video", "FC3582", at + timedelta(minutes=4 * i), (lat + 0.001 * i, lon), steady=70 + 9 * i)
        for i in range(7):      # the camera: no GPS, a clock three hours behind, and a steadiness reading of nothing
            add(f"C{key}{i}.MP4", "video", "ILCE-7C", at - SKEW + timedelta(minutes=3 + 3 * i), focal=(20, 35, 50, 85, 24, 105, 35)[i],
                verdict="reject" if i == 2 else "keep")
        for i in range(8):
            add(f"P{key}{i}.JPG", "photo", "ILCE-7C", at - SKEW + timedelta(minutes=2 + 3 * i), focal=35)
    twin = add("CC_twin.MP4", "video", "ILCE-7C", PLACES["C"][2] - SKEW + timedelta(minutes=26), focal=35, same_as=rows[-9][0])
    beats = [round(0.5 * i, 3) for i in range(241)]
    secs = [{"name": "Intro", "start": 0, "end": 8, "energy": 0.2}, {"name": "Chorus", "start": 8, "end": 40, "energy": 0.7},
            {"name": "Verse", "start": 40, "end": 72, "energy": 0.5}, {"name": "Drop", "start": 72, "end": 104, "energy": 0.95},
            {"name": "Outro", "start": 104, "end": 120, "energy": 0.3}]
    song = files / "Artist - Away.mp3"
    song.write_bytes(b"x")
    with db.session() as con:
        con.execute("INSERT INTO shoots(id, name, started_at) VALUES (1, 'Hawaii', ?)", (PLACES["A"][2].isoformat(),))
        con.executemany("""INSERT INTO clips(id, shoot_id, hash, src_name, path, kind, camera, duration, width, height, recorded_at, lat, lon,
                           meta, status, score, verdict, metrics, best_start, best_end, dhash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", rows)
        con.execute("INSERT INTO tracks(id, path, folder, title, duration, bpm, beats, energy, sections, status, tags) VALUES (1,?,?,?,?,?,?,?,?,'analyzed',?)",
                    (str(song), str(files), "Away", 121.0, 120.0, json.dumps(beats), json.dumps([0.5] * 121), json.dumps(secs),
                     json.dumps({"title": "Away", "artist": "Artist"})))
    return {"twin": twin, "ids": [r[0] for r in rows]}


def _shots(plan):
    return [s for sc in plan["scenes"] for s in sc["segments"]]


def test_a_trip_is_cut_by_the_rules(journey):
    plan = trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False)
    shots = _shots(plan)
    assert plan == trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False)       # the same footage, the same edit
    assert plan["style"] == "trip" and plan["render"]["loudness"] == -13.0 and plan["render"]["music_in"] == "quick"

    # the camera's clock was three hours behind: found, written down, and the places come in the order they were visited
    assert plan["trip"]["offsets"] == {"FC3582": 0.0, "ILCE-7C": 10800.0}
    assert plan["trip"]["flat_steady"] == ["ILCE-7C"] and any("clock was 3 h behind" in n for n in plan["notes"])
    seen = list(dict.fromkeys(s["place"] for s in shots if s["role"] != "intro" and "close" not in s["why"]))
    assert seen == ["Hilo", "Hawai'i Volcanoes National Park", "Kahului"]
    for s in shots:     # a camera clip sits with the place it was really filmed at
        if s["name"][0] in "CD" and s["role"] != "intro":
            assert s["place"] == {"A": "Hilo", "B": "Hawai'i Volcanoes National Park", "C": "Kahului"}[re.search(r"([ABC])[0-9_]", s["name"]).group(1)], s["name"]

    # every section of the song is filled exactly, and every cut is on the frame nearest its beat
    assert all(s["filled"] == s["beats"] for s in plan["trip"]["sections"])
    assert [s["role"] for s in plan["trip"]["sections"]] == ["intro", "title", "body", "climax", "body"]
    assert story.frame_counts([s["length"] for s in shots]) == [s["frames"] for s in shots]
    f = 0
    for s in shots[:-1]:
        f += s["frames"]
        assert min(abs(f / 30 - 0.5 * k) for k in range(241)) <= 1 / 30 + 1e-9
    assert abs(plan["duration"] - 0.5 * sum(s["beats"] for s in plan["trip"]["sections"])) < 0.04 and 90 <= plan["duration"] <= 120

    # the title is on the first drop, over the drone shot that opens it
    titled = [s for s in shots if any(w["role"] == "title" for w in s.get("words") or [])]
    first_drop = next(s for s in shots if s["role"] == "title")
    assert titled == [first_drop] and first_drop["aerial"] and first_drop["beats"] == 8
    assert first_drop["words"][0] == {"text": "Hawaiʻi", "role": "title", "place": "center", "at": 0.0, "hold": 4.0}
    assert all(s["kind"] == "photo" and s["beats"] == 4 for s in shots if s["role"] == "intro")

    # a subject is used once; only a quick run of photos may repeat one, and no two look-alikes sit together
    plain = [s for s in shots if not s.get("burst")]
    assert len({s["dup_group"] for s in plain}) == len(plain)
    assert all(a["dup_group"] != b["dup_group"] or (a.get("burst") and b.get("burst")) for a, b in zip(shots, shots[1:]))
    assert len({s["clip_id"] for s in shots}) == len(shots)
    used = {s["name"] for s in shots}
    assert not ({"CC_twin.MP4", "CC6.MP4"} <= used)      # the same shot taken twice goes in once

    # a drone shot opens each place, no two drone shots sit together, and the run of photos is 2 beats each
    for sc in plan["scenes"]:
        if sc["role"] != "intro" and sc["label"] != "The close":
            assert sc["segments"][0]["aerial"], sc["label"]
    assert all(not (a["aerial"] and b["aerial"]) for a, b in zip(shots, shots[1:]) if "close" not in b["why"])
    assert all(s["beats"] == 2 for s in shots if s.get("burst")) and any(s.get("burst") for s in shots)
    assert all(s["beats"] in (4, 6, 8, 12, 16) for s in shots if s["source"] == "camera")

    # the mix: camera film is the body, the drone steadies it, photos fill in
    mix = plan["trip"]["mix"]
    assert all(lo <= mix[k] <= hi for k, (lo, hi) in trip.MIX_RANGE.items()), mix
    assert plan["trip"]["shots"] < plan["trip"]["files"]         # it curates: most of the footage stays out

    # captions name the place, one a scene at most; the credits close the last shot
    for sc in plan["scenes"]:
        assert sum(1 for s in sc["segments"] for w in s.get("words") or [] if w["role"] == "stamp") <= 1
    assert any(w["text"].startswith("Hilo · March 1") for s in shots for w in s.get("words") or [])
    credits = shots[-1]["words"][-1]
    assert credits["role"] == "credits" and "Music: Away — Artist" in credits["text"] and "March 1 – 2, 2025" in credits["text"]
    assert "close" in shots[-1]["why"] and shots[-1]["beats"] >= 8
    quiet = trip.plan_trip(shoot_id=1, look=False, captions=False)
    assert not any(w["role"] == "stamp" for s in _shots(quiet) for w in s.get("words") or [])


def test_the_pieces_of_the_trip_rules(journey, monkeypatch):
    with db.session() as con:
        clips = db.rows(con.execute("SELECT * FROM clips"))
    flat = trip.flat_steady(clips)
    turned_down = next(c for c in clips if c["src_name"] == "CA2.MP4")
    assert flat == {"ILCE-7C"} and not story._usable(turned_down) and trip.usable(turned_down, flat)
    assert not trip.usable({**turned_down, "user_verdict": "reject"}, flat)          # your own no still stands
    m = turned_down["metrics"]
    assert trip.quality(turned_down, flat) == round((0.42 * m["focus"] + 0.20 * m["light"]) / 0.62, 1)
    assert [trip.scale_of(c) for c in clips if c["src_name"] in ("DJI_A0.MP4", "CA0.MP4", "CA1.MP4", "CA3.MP4")] == [0, 0, 1, 2]
    # a clock that is right is left alone, and a shift is not believed on thin evidence
    drone = [c for c in clips if c["camera"] == "FC3582"]
    assert trip.clock_offsets(drone) == {"FC3582": 0.0}
    assert trip.clock_offsets(drone + [c for c in clips if c["camera"] == "ILCE-7C"][:2])["ILCE-7C"] == 0.0
    # a name for a position, from files that ship with the app
    assert places.nearest(19.72, -155.08)["name"] == "Hilo" and places.nearest(0.0, -30.0) is None
    # a whip-pan and a blur inside the best moment are stepped around
    move = np.array([1.0] * 30 + [40.0, 45.0] + [1.0] * 40)
    sharp = np.array([100.0] * 60 + [20.0] * 4 + [100.0] * 8)
    assert list(np.flatnonzero(trip.rough(move, sharp))) == [30, 31, 60, 61, 62, 63]
    monkeypatch.setattr(trip, "probe", lambda path, a, span, rate=6: (move, sharp))
    start, bad = trip.calm_start({"path": "x", "duration": 12.0, "best_start": 3.0, "best_end": 9.0, "kind": "video"}, 4.0)
    assert bad == 0 and (start + 4.0 <= 1.0 + 30 / 6 + 1e-6 or 1.0 + 32 / 6 <= start <= 1.0 + 36 / 6)
    # too little footage, or no song: it says so, and the standard cut stands in
    with pytest.raises(ValueError, match="too little footage"):
        trip.plan_trip(clip_ids=journey["ids"][:4], look=False)
    with pytest.raises(ValueError, match="of that length"):      # ten files cannot carry two minutes
        trip.plan_trip(clip_ids=journey["ids"][:10], target=120, look=False)
    got = trip.plan_or(lambda: {"notes": []}, clip_ids=journey["ids"][:4], look=False)
    assert got["notes"] == ["Not cut as a trip vlog: There is too little footage here for a trip vlog. The standard cut was used"]


def test_a_song_with_a_quiet_opening_is_counted_from_its_start():
    track = {"beats": [20.0 + 0.5 * i for i in range(80)], "sections": [{"name": "Intro", "start": 0.0, "end": 20.0, "energy": 0.1},
                                                                           {"name": "Drop", "start": 20.0, "end": 60.0, "energy": 0.8}]}
    beats, secs = trip.song_sections(track, 30.0)
    assert beats[:3] == [0.0, 0.5, 1.0] and len(beats) == 60 and [(s["name"], s["a"], s["b"]) for s in secs] == [("Intro", 0, 40), ("Drop", 40, 60)]


def test_raw_photos_stay_out(journey):
    assert "PB0.JPG" in {s["name"] for s in _shots(trip.plan_trip(shoot_id=1, look=False))}
    with db.session() as con:
        con.execute("UPDATE clips SET src_name = 'PB0.ARW' WHERE src_name = 'PB0.JPG'")
    plan = trip.plan_trip(shoot_id=1, look=False)
    assert "PB0.ARW" not in {s["name"] for s in _shots(plan)} and "1 RAW photo(s) left out; the developed ones were used" in plan["notes"]


def test_a_drone_shot_at_sunset_is_held_longer(journey):
    at = lambda *a: datetime(*a, tzinfo=timezone.utc).timestamp()
    assert abs(trip.sun_height(19.72, -155.08, at(2025, 3, 2, 4, 25))) < 2          # sunset in Hilo
    assert 60 < trip.sun_height(19.72, -155.08, at(2025, 3, 1, 22, 30)) < 65        # and its noon
    with db.session() as con:       # the same trip, 13 h 25 min later in the day: the volcano is now filmed as the sun goes down
        for r in db.rows(con.execute("SELECT id, recorded_at FROM clips")):
            con.execute("UPDATE clips SET recorded_at = ? WHERE id = ?",
                        ((ingest.to_dt(r["recorded_at"]) + timedelta(hours=13, minutes=25)).isoformat(), r["id"]))
    plan = trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False)
    shots = _shots(plan)
    held = [s for s in shots if s["aerial"] and s["beats"] == 12]
    assert held and all("low sun" in s["why"] and s["place"] == "Hawai'i Volcanoes National Park" for s in held)
    assert all(s["beats"] in (8, 16) for s in shots if s["aerial"] and s["place"] != "Hawai'i Volcanoes National Park")
    assert all(s["filled"] == s["beats"] for s in plan["trip"]["sections"])           # the sections still add up


def test_trip_vlog_is_the_default_and_jobs_say_when_they_were_lost(journey, monkeypatch):
    assert config.load()["story_style"] == "trip" and list(story.STYLES)[0] == "trip"
    raw = json.loads(config.config_path().read_text())
    raw.pop("trip_style")
    config.config_path().write_text(json.dumps({**raw, "story_style": "cinematic"}))
    assert config.load()["story_style"] == "trip"            # settings saved before the style existed move over once
    config.save({"story_style": "cinematic"})
    assert config.load()["story_style"] == "cinematic"       # chosen again, it stays
    config.save({"story_style": "trip"})
    made = {}
    monkeypatch.setattr(story, "render_story", lambda plan, progress=None: made.setdefault("plan", plan) and {"id": 1})
    monkeypatch.setattr(trip, "calm_start", lambda c, need, look=True, rate=6: (1.0, 0))
    with TestClient(server.app) as c:
        assert c.put("/api/config", json={"story_style": "holiday"}).status_code == 400
        assert c.post("/api/find/story", json={"ids": [99999]}).status_code == 400
        job = c.post("/api/find/story", json={"ids": journey["ids"], "title": "Hawaiʻi"}).json()      # planned in the job, not in the request
        for _ in range(200):
            j = c.get(f"/api/jobs/{job['id']}").json()
            if j["status"] in jobs.FINISHED:
                break
            import time
            time.sleep(0.05)
        assert j["status"] == "done", j
        assert made["plan"]["style"] == "trip" and made["plan"]["title"] == "Hawaiʻi"
        made.clear()
        job = c.post("/api/find/story", json={"ids": journey["ids"], "style": "cinematic", "music": False}).json()
        for _ in range(200):
            j = c.get(f"/api/jobs/{job['id']}").json()
            if j["status"] in jobs.FINISHED:
                break
            time.sleep(0.05)
        assert made["plan"].get("style") != "trip"           # the other styles are still there to choose
        # a cut written out shot by shot keeps its scenes
        ids = journey["ids"]
        cut = story.plan_from_edit(None, {"segments": [{"clip_id": ids[0], "start": 3, "length": 2, "scene": "Hilo"},
                                                      {"clip_id": ids[1], "start": 3, "length": 2, "scene": "Hilo"},
                                                      {"clip_id": ids[18], "start": 3, "length": 2, "scene": "The volcano"}]})
        assert [(sc["label"], len(sc["segments"])) for sc in cut["scenes"]] == [("Hilo", 2), ("The volcano", 1)]
        own = story.plan_from_edit(None, {"segments": [{"clip_id": ids[0], "start": 3, "length": 2}, {"clip_id": ids[18], "start": 3, "length": 2}]})
        assert len(own["scenes"]) == 2
        # a job that was going when the app stopped is listed as lost after the restart
        (config.app_dir() / "jobs.json").write_text(json.dumps([{"id": "gone123456", "kind": "story", "title": "Video · Hawaiʻi", "started": 5.0}]))
        jobs._recalled.discard(str(config.app_dir()))
        lost = c.get("/api/jobs/gone123456").json()
        assert lost["status"] == "lost" and "Start it again" in lost["error"]
        assert json.loads((config.app_dir() / "jobs.json").read_text()) == []


def _probe(path, *entries):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries", ":".join(entries),
                          "-of", "json", str(path)], capture_output=True, text=True).stdout
    return json.loads(out)


def test_twenty_cuts_do_not_drift_and_the_mix_is_levelled(home, tmp_path):
    clip = tmp_path / "src.mp4"
    make_clip(clip, "testsrc2=s=640x360:r=30:d=14", d=14)
    song = tmp_path / "song.wav"
    synth_song(song, 112.5, 16)                   # a beat every 16 frames
    segs = [{"clip_id": 1, "name": "src.mp4", "kind": "video", "path": str(clip), "start": round(0.4 * i, 3), "length": 0.533, "log": False}
            for i in range(20)]
    assert story.frame_counts([0.533] * 20) == [16] * 20 and story.frame_counts([0.5, 0.52, 0.52]) == [15, 16, 15]
    plan = {"scenes": [{"label": "A", "segments": segs}], "track": {"id": 1, "title": "s", "path": str(song), "offset": 0.0},
            "tracks": [{"id": 1, "title": "s", "path": str(song), "offset": 0.0, "start": 0.0, "end": None}],
            "render": {"aspect": "16:9", "music_amount": "full", "camera_sound": True, "music_in": "quick", "music_out": "soft", "loudness": -13.0}}
    out = tmp_path / "out.mp4"
    total, n, skipped = story._cut(plan, out)
    got = _probe(out, "stream=nb_read_frames", "format=duration")
    assert n == 20 and not skipped and int(got["streams"][0]["nb_read_frames"]) == 320       # not 340: no frame added at each cut
    assert abs(total - 320 / 30) < 1e-6 and abs(float(got["format"]["duration"]) - 320 / 30) < 0.05
    heard = subprocess.run(["ffmpeg", "-v", "info", "-nostats", "-i", str(out), "-af", "ebur128=peak=true", "-f", "null", "-"],
                           capture_output=True, text=True).stderr
    tail = heard[heard.rindex("Summary:"):]
    loud = float(tail.split("I:")[1].split("LUFS")[0])
    peak = float(tail.split("Peak:")[1].split("dBFS")[0])
    assert -15.5 <= loud <= -10.5 and peak <= -1.0, tail
