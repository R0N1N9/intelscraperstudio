"""Sound effects, music that fades in and out, and more than one song in a video."""
import time
import wave

import numpy as np
import pytest
from conftest import ff
from fastapi.testclient import TestClient
from test_find import library  # noqa: F401  (a fixture)

from iss import compose_music, config, music, server, sfx, story


def heard(video, tmp_path):
    """The sound of a video as samples at 8 kHz, and a function for how loud it is around a moment."""
    wav = tmp_path / f"{time.time_ns()}.wav"
    ff(["-i", str(video), "-ac", "1", "-ar", "8000", str(wav)])
    with wave.open(str(wav)) as w:
        a = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32)
    return lambda t, d=0.4: float(np.sqrt((a[int(max(0, t - d) * 8000):int((t + d) * 8000)] ** 2).mean()))


def test_built_in_sounds(home):
    lib = sfx.library()
    assert len(lib) == 13 and {x["kind"] for x in lib} == {"ambience", "oneshot"} and not any(x["own"] for x in lib)
    for x in lib:
        s = sfx.samples(x["key"])
        assert s.dtype == np.float32 and np.isfinite(s).all() and np.abs(s).max() <= 0.81, x["key"]
        assert float(np.sqrt((s ** 2).mean())) > 0.01, x["key"]  # there is something to hear
        if x["kind"] == "oneshot":
            assert 0.1 < len(s) / sfx.SR < 3
    for key in ("wind", "waves", "birds"):
        long = sfx.samples(key, 60)  # longer than one loop
        assert len(long) == 60 * sfx.SR and abs(long[0]) < 1e-3 and abs(long[-1]) < 1e-3  # faded ends
        loop = int(sfx.LOOP * sfx.SR)
        jump = np.abs(np.diff(long[loop - 200:loop + 200])).max()
        assert jump < 4 * np.abs(np.diff(long[1000:loop - 1000])).max() + 1e-3  # no click where the loop repeats
    assert np.array_equal(sfx.samples("whoosh"), sfx.samples("whoosh"))
    with pytest.raises(ValueError):
        sfx.samples("kazoo")


def test_your_own_sound_files(home, tmp_path):
    d = tmp_path / "my sounds"
    d.mkdir()
    compose_music.write_wav(d / "Door slam.wav", (0.5 * np.sin(np.arange(48000) * 0.05)).astype(np.float32), 48000)
    compose_music.write_wav(d / "Harbour.wav", (0.3 * np.sin(np.arange(48000 * 12) * 0.03)).astype(np.float32), 48000)
    (d / "notes.txt").write_text("x")
    with TestClient(server.app) as client:
        assert client.put("/api/config", json={"sfx_root": str(tmp_path / "nowhere")}).status_code == 400
        assert client.put("/api/config", json={"sfx_root": str(d)}).status_code == 200
        got = client.get("/api/sfx").json()
        own = {x["key"]: x for x in got["sounds"] if x["own"]}
        assert got["folder"] == str(d) and set(own) == {"file:Door slam.wav", "file:Harbour.wav"}
        assert own["file:Door slam.wav"]["kind"] == "oneshot" and own["file:Harbour.wav"]["kind"] == "ambience"
        assert client.get("/api/sfx/audio", params={"key": "file:Door slam.wav"}).content[:4] == b"RIFF"
        assert client.get("/api/sfx/audio", params={"key": "whoosh"}).content[:4] == b"RIFF"
        assert client.get("/api/sfx/audio", params={"key": "kazoo"}).status_code == 404
    assert len(sfx.samples("file:Harbour.wav", 20)) == 20 * sfx.SR
    ok = sfx.clean([{"key": "file:Door slam.wav", "at": 1}, {"key": "rain", "at": 2, "length": 99, "volume": 9}], 10)
    assert ok[0]["volume"] == 0.5 and "length" not in ok[0] and ok[1] == {"key": "rain", "name": "Rain", "at": 2.0, "volume": 1.5, "auto": False, "length": 8.0}
    for bad in ([{"key": "kazoo", "at": 1}], [{"key": "rain", "at": -1}]):
        with pytest.raises(ValueError):
            sfx.clean(bad, 10)
    assert sfx.clean([{"key": "rain", "at": 10}], 10) == []   # placed after the end (the video was made shorter): left out


def test_effects_are_placed_where_they_fit(monkeypatch):
    monkeypatch.setattr(sfx, "atmosphere_for", lambda clips: {c["id"]: {1: "waves", 2: "waves", 4: "birds", 5: "wind"}[c["id"]]
                                                               for c in clips if c["id"] in (1, 2, 4, 5)})
    segs, t = [], 0.0
    for cid, kind, scene in ((1, "photo", 0), (2, "photo", 0), (3, "video", 0), (4, "photo", 1), (5, "video", 1), (6, "video", 1)):
        segs.append({"clip_id": cid, "kind": kind, "aerial": cid == 5, "at": t, "length": 4.0, "scene": scene})
        t += 4.0
    clips = {i: {"id": i} for i in range(1, 7)}
    got = sfx.suggest(segs, clips, camera_sound=True)
    air = [(e["key"], e["at"], e["length"]) for e in got if "length" in e]
    # sea under the two beach photos as one stretch, birds under the forest photo, wind under the drone shot;
    # the ground clips keep their own sound
    assert air == [("waves", 0.0, 8.0), ("birds", 12.0, 4.0), ("wind", 16.0, 4.0)]
    assert [(e["key"], e["at"]) for e in got if "length" not in e] == [("whoosh", 11.6)] and all(e["auto"] for e in got)
    # the song lifts at 20.4 s: the cut at 20 gets a riser into an impact
    lift = sfx.suggest(segs, clips, True, [{"start": 0, "energy": 0.3}, {"start": 21.4, "energy": 0.8}], song_offset=1.0)
    assert [(e["key"], e["at"]) for e in lift if e["key"] in ("riser", "impact")] == [("riser", 17.5), ("impact", 20.0)]
    # with the camera sound off, every shot may get an atmosphere
    assert sfx.suggest(segs, clips, camera_sound=False)[0]["length"] == 8.0
    assert sfx.suggest(segs[2:3], clips, True) == []


def test_effects_and_fades_are_heard(library, tmp_path, monkeypatch):  # noqa: F811
    ids = [library[n]["id"] for n in ("beach_01.JPG", "beach_02.JPG", "city_01.JPG")]
    monkeypatch.setattr(sfx, "atmosphere_for", lambda clips: {c["id"]: "waves" for c in clips})
    silent = story.plan_story(None, music=False, clip_ids=ids, photo_seconds=3)
    assert silent["sfx"] == [] and silent["tracks"] == []
    plan = story.plan_story(None, music=False, clip_ids=ids, photo_seconds=3, sfx=True)
    assert [(e["key"], e["at"], e["length"]) for e in plan["sfx"] if "length" in e] == [("waves", 0.0, 9.0)]
    assert any(n.startswith("Sound effects: ocean waves") for n in plan["notes"])
    loud = heard(story.render_story(plan)["path"], tmp_path)
    quiet = heard(story.render_story(silent)["path"], tmp_path)
    assert loud(4.5) > 300 and quiet(4.5) < 20

    # effects placed by hand in the editor, on top of a finished story
    made = story.render_story(silent)
    segs = [{"clip_id": i, "start": 0, "length": 3} for i in ids]
    edit = story.plan_from_edit(made["id"], {"segments": segs, "sfx": [{"key": "impact", "at": 3.0, "volume": 0.9}]})
    assert edit["sfx"] == [{"key": "impact", "name": "Impact", "at": 3.0, "volume": 0.9, "auto": False}]
    hit = heard(story.render_story(edit)["path"], tmp_path)
    assert hit(3.3, 0.3) > 500 and hit(1.5, 0.3) < 20
    assert story.plan_from_edit(made["id"], {"segments": segs, "sfx": [{"key": "impact", "at": 30}]})["sfx"] == []   # after the end: left out
    both = story.plan_from_edit(made["id"], {"segments": segs, "sfx": [{"key": "chime", "at": 1}], "sfx_auto": True})
    assert {e["key"] for e in both["sfx"]} >= {"chime", "waves"}

    # the music comes in softly or straight away, and goes out slowly or quickly
    song = music.generate("energetic", 30)
    slow = story.plan_story(None, music=True, track_id=song["id"], clip_ids=ids, photo_seconds=3, sync="tight", music_in="slow", music_out="slow")
    fast = story.plan_story(None, music=True, track_id=song["id"], clip_ids=ids, photo_seconds=3, sync="tight", music_in="quick", music_out="quick")
    assert slow["render"]["music_in"] == "slow" and fast["render"]["music_out"] == "quick"
    a, b = heard(story.render_story(slow)["path"], tmp_path), heard(story.render_story(fast)["path"], tmp_path)
    assert a(0.6) < 0.45 * b(0.6) and a(7.6) < 0.6 * b(7.6) and abs(a(4.5) - b(4.5)) < 0.25 * b(4.5)
    with pytest.raises(ValueError):
        story.plan_story(None, music=True, clip_ids=ids, music_in="sudden")
    with TestClient(server.app) as client:
        assert client.put("/api/config", json={"music_in": "sudden"}).status_code == 400
        assert client.put("/api/config", json={"music_songs": "many"}).status_code == 400
        assert client.put("/api/config", json={"music_in": "soft", "music_songs": "several", "story_sfx": True}).status_code == 200
        assert config.load()["story_sfx"] is True
        assert client.post("/api/find/story", json={"ids": ids, "songs": "many"}).status_code == 400
        client.put("/api/config", json={"music_in": "quick", "music_songs": "one", "story_sfx": False})


def test_more_than_one_song(library, tmp_path):  # noqa: F811
    first, calm, lively = music.generate("chill", 60), music.generate("dreamy", 60), music.generate("energetic", 60)
    track = story.pick_track(0, first["id"])

    def scenes(lengths):
        return [[{"win": [0.0, 9.0], "length": float(n)} for _ in range(k)] for k, n in lengths]

    # a short video, or one scene, keeps one song
    one, _ = story.lay_music(scenes([(5, 5)]), dict(track), "tight", 2, 8, several=True)
    assert len(one) == 1 and one[0]["end"] is None
    # four scenes over two minutes, the last one cut fastest: three songs, the liveliest under the fastest part
    groups = scenes([(5, 6), (5, 6), (12, 2.5), (12, 2.5)])
    tracks, notes = story.lay_music(groups, dict(track), "tight", 1.5, 8, several=True)
    segs = [s for g in groups for s in g]
    cuts = np.cumsum([0.0] + [s["length"] for s in segs])
    assert [t["id"] for t in tracks] == [first["id"], calm["id"], lively["id"]] and "3 songs" in notes[0]
    assert tracks[0]["start"] == 0.0 and tracks[0]["end"] == tracks[1]["start"] and tracks[2]["end"] is None
    assert abs(cuts[5] - tracks[1]["start"]) < 0.01 and abs(cuts[22] - tracks[2]["start"]) < 0.01  # handovers on scene changes
    beats = np.array(story.pick_track(0, lively["id"])["beats"])
    late = [c - tracks[2]["start"] + tracks[2]["offset"] for c in cuts[23:-1]]
    assert all(np.abs(beats - x).min() < 0.03 for x in late)  # cuts in the last part are on the last song's beats
    two, _ = story.lay_music(scenes([(5, 6), (10, 3)]), dict(track), "loose", 1.5, 8, several=True)
    assert [t["id"] for t in two] == [first["id"], lively["id"]]

    # rendered: each song is heard in its part, and both are marked as used in the music library
    ids = [library[n]["id"] for n in ("beach_01.JPG", "beach_02.JPG", "city_01.JPG")]
    plan = story.plan_story(None, music=True, track_id=first["id"], clip_ids=ids, photo_seconds=4, sync="off")
    second = story.pick_track(0, lively["id"])
    plan["tracks"] = [{**plan["tracks"][0], "end": 6.0}, {"id": second["id"], "title": second["title"], "path": second["path"], "offset": 0.0, "start": 6.0, "end": None}]
    made = story.render_story(plan)
    loud = heard(made["path"], tmp_path)
    assert abs(made["duration"] - 12.0) < 0.05 and loud(3.0) > 200 and loud(9.0) > 200 and loud(6.5) > 150
    with TestClient(server.app) as client:
        used = {t["id"]: t["used"] for t in client.get("/api/music").json()}
        assert [(u["start"], u["end"]) for u in used[first["id"]]] == [(plan["tracks"][0]["offset"], plan["tracks"][0]["offset"] + 6.0)]
        assert [(u["start"], u["end"]) for u in used[lively["id"]]] == [(0.0, 6.0)] and used[calm["id"]] == []
        assert client.get("/api/stories").json()[0]["track"] == f"{first['title']} → {lively['title']}"
