from conftest import synth_song

from iss import db, music


def test_tempo_sections_and_vibe(tmp_path, home):
    folder = tmp_path / "Music" / "Edit songs"
    folder.mkdir(parents=True)
    synth_song(folder / "drive.mp3", bpm=120, seconds=64)
    synth_song(folder / "slow.wav", bpm=84, seconds=48)
    (folder / "notes.txt").write_text("not music")

    res = music.import_folder(folder)
    assert res == {"songs": 2, "analyzed": 2, "errors": 0, "unchanged": 0}
    with db.session() as con:
        t = {r["path"].rsplit("/", 1)[-1]: r for r in db.rows(con.execute("SELECT * FROM tracks"))}

    drive = t["drive.mp3"]
    assert abs(drive["bpm"] - 120) < 3, drive["bpm"]
    assert abs(t["slow.wav"]["bpm"] - 84) < 3, t["slow.wav"]["bpm"]
    beats = drive["beats"]
    gaps = [b - a for a, b in zip(beats, beats[1:])]
    assert abs(sorted(gaps)[len(gaps) // 2] - 0.5) < 0.03  # beats every half second
    assert abs(drive["duration"] - 64) < 1
    secs = drive["sections"]
    assert secs[0]["start"] == 0 and abs(secs[-1]["end"] - drive["duration"]) < 1
    assert all(b["start"] == a["end"] for a, b in zip(secs, secs[1:]))
    # quiet first half, loud second half: the louder sections come later
    assert secs[-1]["energy"] > secs[0]["energy"] or any(s["name"] in ("Chorus", "Drop") for s in secs[1:])
    assert drive["vibe"] in music.VIBES and set(drive["vibe_scores"]) == set(music.VIBES)
    assert len(drive["energy"]) >= 60

    again = music.import_folder(folder)
    assert again["unchanged"] == 2 and again["analyzed"] == 0


def test_slow_and_fast_tempos_not_doubled_or_halved(tmp_path):
    for bpm in (72, 140):
        synth_song(tmp_path / f"{bpm}.wav", bpm=bpm, seconds=40)
        got = music.analyze_track(str(tmp_path / f"{bpm}.wav"))["bpm"]
        assert abs(got - bpm) < 5, (bpm, got)


def test_change_octave():
    bpm, beats = music.change_octave(140, [0, 0.43, 0.86, 1.29], "half")
    assert bpm == 70 and beats == [0, 0.86]
    bpm, beats = music.change_octave(70, [0, 0.86], "double")
    assert bpm == 140 and beats == [0, 0.43, 0.86]


def test_song_in_several_categories(tmp_path, home):
    """A song can be moved between categories or filed under several; stories pick from every one it is in."""
    import pytest
    from fastapi.testclient import TestClient

    from iss import db, server, story
    d = tmp_path / "songs"
    d.mkdir()
    synth_song(d / "one.wav", bpm=120, seconds=30)
    synth_song(d / "two.wav", bpm=90, seconds=30)
    music.import_folder(d)
    with db.session() as con:
        one, two = (db.row(r) for r in con.execute("SELECT * FROM tracks ORDER BY title"))
    assert music.categories(one) == [one["vibe"]]
    assert music.set_categories(one["id"], ["chill", "dreamy", "chill"]) == ["chill", "dreamy"]
    music.set_categories(two["id"], ["energetic"])
    assert story.pick_track(20, vibe="dreamy")["id"] == one["id"]      # filed there as well
    assert story.pick_track(20, vibe="chill")["id"] == one["id"]
    assert story.pick_track(20, vibe="energetic")["id"] == two["id"]
    assert story.pick_track(20, vibe="nostalgic")["id"] in (one["id"], two["id"])  # nothing filed there: any song
    for bad in ([], ["loud"], ["chill", "nope"]):
        with pytest.raises(ValueError):
            music.set_categories(one["id"], bad)
    with pytest.raises(ValueError, match="No such"):
        music.set_categories(9999, ["chill"])
    with TestClient(server.app) as client:
        rows = {r["title"]: r for r in client.get("/api/music").json()}
        assert rows[one["title"]]["categories"] == ["chill", "dreamy"] and rows[two["title"]]["categories"] == ["energetic"]
        # move: the main category changes, the other one is kept
        assert client.patch(f"/api/music/{one['id']}", json={"categories": ["adventure", "dreamy"]}).json()["ok"]
        # the older single-vibe call still works and keeps the song's other categories
        assert client.patch(f"/api/music/{one['id']}", json={"vibe": "dreamy"}).json()["ok"]
        assert {r["title"]: r for r in client.get("/api/music").json()}[one["title"]]["categories"] == ["dreamy"]
        assert client.patch(f"/api/music/{one['id']}", json={"vibe": "cinematic"}).json()["ok"]
        assert client.patch(f"/api/music/{one['id']}", json={"categories": ["cinematic", "chill"]}).json()["ok"]
        assert client.patch(f"/api/music/{one['id']}", json={"vibe": "nostalgic"}).json()["ok"]
        assert {r["title"]: r for r in client.get("/api/music").json()}[one["title"]]["categories"] == ["nostalgic", "chill"]
        assert client.patch(f"/api/music/{one['id']}", json={"categories": []}).status_code == 400
        assert client.patch(f"/api/music/{one['id']}", json={"categories": ["loud"]}).status_code == 400
        assert client.patch("/api/music/9999", json={"categories": ["chill"]}).status_code == 404
        # the song file can be played from any point: the server answers a request for part of it
        r = client.get(f"/api/music/{one['id']}/audio", headers={"Range": "bytes=1000-1999"})
        assert r.status_code == 206 and len(r.content) == 1000
    # analyzing the folder again keeps your filing
    music.import_folder(d)
    with db.session() as con:
        again = db.row(con.execute("SELECT * FROM tracks WHERE id=?", (one["id"],)).fetchone())
    assert music.categories(again) == ["nostalgic", "chill"]


def test_tempo_reset_tags_and_search_fields(tmp_path, home):
    """A halved or doubled tempo can be put back to the measured one; artist and album are read from the file."""
    from conftest import ff
    from fastapi.testclient import TestClient

    from iss import db, server
    d = tmp_path / "songs"
    d.mkdir()
    synth_song(d / "plain.wav", bpm=120, seconds=20)
    ff(["-i", str(d / "plain.wav"), "-metadata", "title=Night Drive", "-metadata", "artist=The Testers",
        "-metadata", "album=Road Songs", "-metadata", "date=2021-05-01", str(d / "tagged.flac")])
    music.import_folder(d)
    with db.session() as con:
        t = db.row(con.execute("SELECT * FROM tracks WHERE path LIKE '%plain.wav'").fetchone())
        con.execute("UPDATE tracks SET tags=NULL")  # as in a library imported before tags were kept
    bpm, beats = t["bpm"], t["beats"]
    assert music.set_tempo(t["id"], "reset") == bpm  # nothing to reset yet
    assert music.set_tempo(t["id"], "double") == round(bpm * 2, 1)
    assert music.set_tempo(t["id"], "double") == round(bpm * 4, 1)
    with TestClient(server.app) as client:
        rows = {r["path"].rsplit(".", 1)[1]: r for r in client.get("/api/music").json()}
        assert rows["wav"]["bpm_auto"] == bpm and rows["wav"]["bpm"] == round(bpm * 4, 1) and rows["wav"]["tags"] == {}
        assert rows["flac"]["tags"] == {"title": "Night Drive", "artist": "The Testers", "album": "Road Songs", "year": "2021"}
        assert rows["flac"]["title"] == "Night Drive · The Testers" and rows["flac"]["bpm_auto"] is None
        assert client.patch(f"/api/music/{t['id']}", json={"tempo": "reset"}).json()["ok"]
        back = {r["id"]: r for r in client.get("/api/music").json()}[t["id"]]
        assert back["bpm"] == bpm and back["bpm_auto"] is None
        assert client.patch(f"/api/music/{t['id']}", json={"tempo": "sideways"}).status_code == 400
        assert client.patch("/api/music/9999", json={"tempo": "reset"}).status_code == 404
    with db.session() as con:
        assert db.row(con.execute("SELECT beats FROM tracks WHERE id=?", (t["id"],)).fetchone())["beats"] == beats
    music.set_tempo(t["id"], "half")
    music.set_tempo(t["id"], "double")  # back where it started: nothing left to reset
    with db.session() as con:
        assert con.execute("SELECT bpm_auto FROM tracks WHERE id=?", (t["id"],)).fetchone()[0] is None


def test_the_music_steps_back_for_what_the_camera_heard(tmp_path, home):
    import pytest
    from conftest import ff, synth_song

    from iss import db, media, music, story

    d = tmp_path / "CARD" / "DCIM"
    d.mkdir(parents=True)
    for i in range(1, 9):   # eight clips; the third has something loud going on, the rest are nearly silent
        vol = 0.5 if i == 3 else 0.002
        ff(["-f", "lavfi", "-i", f"testsrc2=s=640x360:r=30:d=9", "-f", "lavfi", "-i", f"sine=f={300 + i * 40}:d=9",
            "-vf", f"hue=h={i * 40}", "-af", f"volume={vol * 8}", "-shortest", "-pix_fmt", "yuv420p", "-c:a", "aac", str(d / f"A00{i}.mp4")])
    story.drive_pipeline(d.parent, stories=False)
    (tmp_path / "songs").mkdir()
    synth_song(tmp_path / "songs" / "song.wav", bpm=120, seconds=90)
    music.import_folder(tmp_path / "songs")
    with db.session() as con:
        con.execute("UPDATE clips SET user_verdict='keep'")
        rows = {r["src_name"]: r for r in db.rows(con.execute("SELECT * FROM clips"))}
        song = con.execute("SELECT id FROM tracks WHERE status='analyzed'").fetchone()
    assert song, "the test song was not taken into the music library"
    loud = rows["A003.mp4"]
    cur = story.sound_curve(loud)
    assert len(cur) == 9 and min(cur) > -20 and max(story.sound_curve(rows["A001.mp4"])) < -30
    ids = [r["id"] for r in rows.values()]
    full = story.plan_story(None, 32, True, song[0], clip_ids=ids, amount="full")
    assert len(full["tracks"]) == 1 and not full.get("lanes")
    p = story.plan_story(None, 32, True, song[0], clip_ids=ids, amount="breaks")
    assert p.get("lanes") and len(p["tracks"]) == 2 and any("steps back" in n for n in p["notes"]), p["notes"]
    segs = [s for sc in p["scenes"] for s in sc["segments"]]
    at = 0.0
    for s in segs:
        if s["clip_id"] == loud["id"]:
            break
        at += s["length"]
    a, b = p["tracks"]
    assert abs(a["end"] - at) < 0.01 and b["start"] - a["end"] >= story.LIVE_MIN - 0.01     # the gap opens on the loud shot
    assert abs((b["offset"] - a["offset"]) - (b["start"] - a["start"])) < 0.01               # the song comes back in place
    assert s["length"] >= 4.0                                                               # and the shot is held to be heard
    # someone talking: the shot starts as they start and stays until it is said, and the music is away for it
    talk = {"lines": [{"start": 2.0, "end": 3.5, "text": "So this is"}, {"start": 3.9, "end": 6.0, "text": "the place I told you about."},
                      {"start": 8.4, "end": 8.8, "text": "Yeah."}]}
    assert story.talk_run({"speech": talk, "duration": 9.0}, 4.0) == (1.75, 6.3) and story.talk_run({"speech": {"lines": talk["lines"][2:]}}) is None
    with db.session() as con:
        con.execute("UPDATE clips SET speech=? WHERE id=?", (db.dumps(talk), rows["A006.mp4"]["id"]))
    t = story.plan_story(None, 32, True, song[0], clip_ids=ids, amount="breaks")
    said = next(x for sc in t["scenes"] for x in sc["segments"] if x["clip_id"] == rows["A006.mp4"]["id"])
    assert said["start"] == 1.75 and abs(said["length"] - 4.55) < 0.01 and any("someone talking" in n for n in t["notes"]), t["notes"]
    with db.session() as con:
        con.execute("UPDATE clips SET speech=NULL WHERE id=?", (rows["A006.mp4"]["id"],))
    little = story.plan_story(None, 32, True, song[0], clip_ids=ids, amount="little")
    assert little.get("lanes") and len(little["tracks"]) == 2 and little["tracks"][0]["start"] == 0
    none = story.plan_story(None, 32, True, song[0], clip_ids=ids, amount="none")
    assert not none["tracks"] and none["render"]["music_amount"] == "none"
    with pytest.raises(ValueError, match="amount must be"):
        story.plan_story(None, 32, clip_ids=ids, amount="loads")
    made = story.render_story(p)
    assert abs(float(media.ffprobe(made["path"])["format"]["duration"]) - p["duration"]) < 0.5

