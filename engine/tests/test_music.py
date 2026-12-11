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
    a, b = p["tracks"]
    at = 0.0
    for s in segs:      # the loud clip may be cut from more than once: the gap opens on one of its shots
        if s["clip_id"] == loud["id"] and abs(a["end"] - at) < 0.01:
            break
        at += s["length"]
    assert s["clip_id"] == loud["id"]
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


def test_playlists_from_a_spotify_data_export(tmp_path, home):
    import json
    import zipfile

    from fastapi.testclient import TestClient

    from iss import db, music, playlists, server, story

    assert playlists.norm("Morning Drive (Remastered 2011)") == playlists.norm("morning  drive") == "morning drive"
    assert playlists.link("spotify:track:4uLU6hMCjMI75M1A2tKUQC") == "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC"
    assert playlists.link("https://evil.example/x") is None
    songs = tmp_path / "songs"
    songs.mkdir()
    synth_song(songs / "Morning Drive.wav", bpm=120, seconds=30)
    synth_song(songs / "Other Song.wav", bpm=100, seconds=30)
    music.import_folder(songs)
    export = {"playlists": [{"name": "Idaho trip", "lastModifiedDate": "2025-07-06", "items": [
        {"track": {"trackName": "Morning Drive - Remastered", "artistName": "Somebody", "albumName": "A", "trackUri": "spotify:track:abc123"}, "episode": None, "addedDate": "2025-07-04"},
        {"track": {"trackName": "Not Owned", "artistName": "Nobody", "albumName": "B", "trackUri": "spotify:track:zzz999"}, "episode": None, "addedDate": "2025-07-05"},
        {"track": None, "episode": {"episodeName": "A podcast"}, "addedDate": "2025-07-05"}]},
        {"name": "Winter", "items": [{"track": {"trackName": "Other Song", "artistName": "X", "trackUri": "spotify:track:w1"}, "addedDate": "2024-12-20"}]}]}
    folder = tmp_path / "my_spotify_data" / "Spotify Account Data"
    folder.mkdir(parents=True)
    (folder / "Playlist1.json").write_text(json.dumps(export), encoding="utf-8")
    (folder / "Userdata.json").write_text("{}", encoding="utf-8")
    r = playlists.import_export(tmp_path / "my_spotify_data")
    assert {k: r[k] for k in ("playlists", "songs", "new", "dated", "in_library")} == {"playlists": 2, "songs": 3, "new": 3, "dated": 3, "in_library": 2} and r["source"] == "spotify-export"
    assert playlists.import_export(tmp_path / "my_spotify_data")["new"] == 0          # reading it again adds nothing
    with zipfile.ZipFile(tmp_path / "data.zip", "w") as z:
        z.write(folder / "Playlist1.json", "Spotify Account Data/Playlist1.json")
    assert len(playlists.read_export(tmp_path / "data.zip")) == 3
    july = playlists._ts("2025-07-04")
    near = playlists.around(july, july + 3600)
    assert [s["title"] for s in near] == ["Morning Drive - Remastered", "Not Owned"] and near[1]["link"].endswith("/zzz999") and near[0]["track_id"]
    # a video of footage from that week takes the song added that week; footage from another time does not
    with db.session() as con:
        drive_id = con.execute("SELECT id FROM tracks WHERE title LIKE 'Morning%'").fetchone()[0]
    assert story.pick_track(20, when=(july, july + 3600))["id"] == drive_id
    assert story.pick_track(20, when=(july, july + 3600))["playlist"] == {"name": "Idaho trip", "added_on": "2025-07-04"}
    assert "playlist" not in story.pick_track(20, when=(playlists._ts("2023-01-01"), playlists._ts("2023-01-02")))
    with TestClient(server.app) as c:
        got = c.get("/api/playlists").json()
        assert got["songs"] == 3 and got["in_library"] == 2 and got["playlists"][0]["name"] == "Idaho trip"
        assert c.post("/api/playlists/import", json={"path": str(tmp_path / "nowhere")}).status_code == 400
        assert c.post("/api/playlists/import", json={"path": str(songs)}).status_code == 400    # no Playlist file there
        assert c.post("/api/playlists/around", json={"ids": []}).json() == {"songs": []}
        # songs added while filming: two files shot the day after "Morning Drive" went on the playlist, one a year off
        with db.session() as con:
            for n, (kind, when) in enumerate([("video", "2025-07-05T09:00:00+00:00"), ("photo", "2025-07-05T10:00:00+00:00"), ("video", "2024-07-05T09:00:00+00:00")]):
                con.execute("INSERT INTO clips (hash, path, kind, recorded_at) VALUES (?, ?, ?, ?)", (f"h{n}", f"/nowhere/{n}", kind, when))
        foot = c.get("/api/playlists/footage", params={"days": 1}).json()["songs"]
        mine = next(s for s in foot if s["title"].startswith("Morning Drive"))
        assert mine["videos"] == 1 and mine["photos"] == 1 and mine["track_id"] == drive_id
        assert playlists.footage_ids(mine["id"], 1, photos=False)[1] and len(playlists.footage_ids(mine["id"], 1)[1]) == 2
        assert mine["id"] not in [s["id"] for s in c.get("/api/playlists/footage", params={"days": 0}).json()["songs"]]
        assert c.post("/api/playlists/video", json={"song": 99999}).status_code == 404
        assert c.post("/api/playlists/video", json={"song": mine["id"], "days": 0}).status_code == 400
        assert c.delete("/api/playlists").json() == {"removed": 3} and c.get("/api/playlists").json()["songs"] == 0


def test_playlists_from_soundify(tmp_path, home):
    import json

    from fastapi.testclient import TestClient

    from iss import db, playlists, server, story

    root = tmp_path / "Soundify"
    folder = root / "Idaho trip"
    folder.mkdir(parents=True)
    synth_song(folder / "001 Someone - Morning Drive.wav", bpm=120, seconds=30)
    tracks = [
        {"position": 1, "file": "001 Someone - Morning Drive.wav", "status": "downloaded", "title": "Morning Drive", "artists": ["Someone"],
         "album": "A", "added_at": "2025-07-04T18:30:00Z", "spotify_id": "abc123", "spotify_url": "https://open.spotify.com/track/abc123"},
        {"position": 2, "file": None, "status": "not_downloaded", "title": "Not Here", "artists": ["Nobody", "Else"], "album": "B",
         "added_at": "2025-07-05T09:00:00Z", "spotify_id": "zzz999"},
        {"position": 3, "file": "../../outside.wav", "status": "exists", "title": "Odd", "artists": [], "added_at": None, "spotify_id": "bad id"}]
    (folder / "soundify_playlist.json").write_text(json.dumps({"format": "soundify-playlist", "version": 1, "playlist": {
        "name": "Idaho trip", "added_at_precision": "second"}, "tracks": tracks}))
    rows = playlists.read_soundify(root)
    assert [r["title"] for r in rows] == ["Morning Drive", "Not Here", "Odd"]
    assert rows[0]["file"].endswith("Morning Drive.wav") and rows[0]["added_at"] == "2025-07-04T18:30:00Z" and rows[0]["uri"] == "spotify:track:abc123"
    assert rows[1]["artist"] == "Nobody, Else" and rows[1]["file"] is None and rows[2]["file"] is None and rows[2]["uri"] is None
    assert playlists.read_soundify(tmp_path) is None and playlists.read_soundify(folder)[0]["title"] == "Morning Drive"
    got = playlists.import_export(root)
    assert got["source"] == "soundify" and got["songs"] == 3 and got["exact_times"] == 2 and got["audio_files"] == 1 and got["audio_folder"] == str(root)
    assert playlists.import_export(root)["new"] == 0
    with db.session() as con:
        for n, (kind, when) in enumerate([("video", "2025-07-04T20:00:00+00:00"), ("video", "2025-07-05T08:00:00+00:00"), ("video", "2025-07-03T01:00:00+00:00")]):
            con.execute("INSERT INTO clips (hash, path, kind, recorded_at) VALUES (?, ?, ?, ?)", (f"h{n}", f"/nowhere/{n}", kind, when))
    foot = {s["title"]: s for s in playlists.footage(0)}       # an exact time: twelve hours either side of it
    assert foot["Morning Drive"]["videos"] == 1 and foot["Not Here"]["videos"] == 1 and "Odd" not in foot
    want = playlists.suggest(1)
    assert want[0]["name"] == "Idaho trip" and want[0]["missing_while_filming"] == 2 and want[0]["examples"][0]["title"]
    from iss import music
    music.import_folder(folder)
    playlists.match()
    july = playlists._ts("2025-07-04")
    assert story.pick_track(20, when=(july, july + 86400))["playlist"]["name"] == "Idaho trip"
    assert playlists.suggest(1)[0]["missing_while_filming"] == 1
    with db.session() as con:
        tid = con.execute("SELECT id FROM tracks").fetchone()[0]
        shoot = con.execute("INSERT INTO shoots (name, started_at) VALUES ('Idaho', '2025-07-04T20:00:00+00:00')").lastrowid
        con.execute("UPDATE clips SET shoot_id=? WHERE recorded_at LIKE '2025-07-04%'", (shoot,))
    adds = playlists.for_track(tid, 0)
    assert len(adds) == 1 and adds[0]["playlist"] == "Idaho trip" and adds[0]["videos"] == 1 and adds[0]["exact"]
    assert adds[0]["shoots"] == [{"id": shoot, "name": "Idaho", "videos": 1, "photos": 0, "first": "2025-07-04T20:00:00+00:00"}]
    assert playlists.for_track(tid, 3)[0]["videos"] == 3 and playlists.for_track(99999) == []
    with TestClient(server.app) as c:
        assert c.get("/api/playlists/suggest").json()["playlists"][0]["name"] == "Idaho trip"
        assert c.get(f"/api/music/{tid}/footage", params={"days": 0}).json()["adds"][0]["videos"] == 1
        assert c.get("/api/stories/99999/songs").status_code == 404
        from iss import config
        assert config.load()["music_sync"] == "energy" and config.load()["sync_default"] == 2



def test_song_dates_are_the_first_add_and_copies_count_once(tmp_path, home):
    import json

    from fastapi.testclient import TestClient

    from iss import playlists, server, story

    root = tmp_path / "Soundify"
    one, two = root / "Summer", root / "Favourites"
    one.mkdir(parents=True)
    two.mkdir()
    synth_song(one / "Someone - Morning Drive.wav", bpm=120, seconds=30)
    synth_song(two / "Someone - Morning Drive.wav", bpm=120, seconds=30)      # the same song, saved again for a second playlist
    synth_song(two / "Home.wav", bpm=100, seconds=30)                         # a file that carries no artist

    def song(title, artists, at, f=None):
        return {"file": f, "status": "downloaded" if f else "not_downloaded", "title": title, "artists": artists, "added_at": at, "spotify_id": title.replace(" ", "")}

    (one / "soundify_playlist.json").write_text(json.dumps({"format": "soundify-playlist", "playlist": {"name": "Summer", "added_at_precision": "second"},
        "tracks": [song("Morning Drive", ["Someone"], "2024-06-01T10:00:00Z", "Someone - Morning Drive.wav")]}))
    (two / "soundify_playlist.json").write_text(json.dumps({"format": "soundify-playlist", "playlist": {"name": "Favourites", "added_at_precision": "second"},
        "tracks": [song("Morning Drive", ["Someone"], "2025-09-09T10:00:00Z", "Someone - Morning Drive.wav"),
                   song("Morning Drive", ["Another Band"], "2025-09-10T10:00:00Z"),      # same title, a different song
                   song("Home", ["First"], "2025-09-11T10:00:00Z"), song("Home", ["Second"], "2025-09-12T10:00:00Z")]}))
    music.import_folder(one)
    got = music.import_folder(two)      # adding a music folder reads Soundify's information files by itself
    assert got["playlist_info"]["songs"] == 5 and got["playlist_info"]["playlists"] == 2
    assert music.import_folder(two)["unchanged"] == 2 and playlists.refresh()["new"] == 0
    with db.session() as con:
        ids = {r["path"]: r["id"] for r in con.execute("SELECT id, path FROM tracks")}
        rows = {(r["playlist"], r["title"], r["artist"]): dict(r) for r in con.execute("SELECT * FROM playlist_songs")}
        con.execute("INSERT INTO clips (hash, path, kind, recorded_at) VALUES ('a', '/nowhere/a', 'video', '2025-09-09T12:00:00+00:00')")
        con.execute("INSERT INTO clips (hash, path, kind, recorded_at) VALUES ('b', '/nowhere/b', 'video', '2024-06-01T12:00:00+00:00')")
    first, copy = ids[str(one / "Someone - Morning Drive.wav")], ids[str(two / "Someone - Morning Drive.wav")]
    assert playlists.library_duplicates() == {copy: first}
    # both adds are tied to the copy that is used; another band's song of the same name is tied to nothing
    assert rows[("Summer", "Morning Drive", "Someone")]["track_id"] == first and rows[("Favourites", "Morning Drive", "Someone")]["track_id"] == first
    assert rows[("Favourites", "Morning Drive", "Another Band")]["track_id"] is None
    assert rows[("Favourites", "Home", "First")]["track_id"] is None and rows[("Favourites", "Home", "Second")]["track_id"] is None  # two songs called Home: no guess
    adds = playlists.for_track(first, 0)
    assert len(adds) == 1 and adds[0]["added_on"] == "2024-06-01" and adds[0]["playlist"] == "Summer" and adds[0]["videos"] == 1
    assert adds[0]["also"] == [{"playlist": "Favourites", "added_on": "2025-09-09"}] and adds[0]["matched_by"] == "file"
    assert playlists.for_track(copy, 0) == []
    foot = [s for s in playlists.footage(0) if s["title"] == "Morning Drive" and s["artist"] == "Someone"]
    assert len(foot) == 1 and foot[0]["added_on"] == "2024-06-01"       # the later add is not a second date for the song
    sept = playlists._ts("2025-09-09")
    assert all(r["track_id"] != first for r in playlists.around(sept, sept + 86400, 3))
    assert story.pick_track(20)["id"] != copy
    with TestClient(server.app) as c:
        rep = c.get("/api/music/duplicates").json()
        assert rep["copies"] == 1 and rep["songs"][0]["first_added"] == "2024-06-01T10:00:00Z" and rep["folder"] == str(root)   # known since the songs were added
        assert c.post("/api/playlists/import", json={"path": str(root)}).json()["new"] == 0
        wrote = c.post("/api/music/duplicates/write", json={}).json()
        assert wrote["folder"] == str(root / "duplicates") and "copy:" in (root / "duplicates" / "duplicates.txt").read_text()
        assert json.loads((root / "duplicates" / "duplicates.json").read_text())["copies"] == 1
        assert (two / "Someone - Morning Drive.wav").exists()       # nothing moved
        assert {t["id"]: t["dup_of"] for t in c.get("/api/music").json()}[copy] == first
        # the extra copy can be taken out of the library: the file stays, the video and the cut marks move to the copy kept
        with db.session() as con:
            con.execute("UPDATE tracks SET marks='[1.5]' WHERE id=?", (copy,))
            vid = con.execute("INSERT INTO stories(title, path, duration, track_id, plan) VALUES ('v', '/nowhere/v.mp4', 5, ?, ?)",
                              (copy, db.dumps({"track": {"id": copy, "path": "x"}, "tracks": [{"id": copy, "path": "x"}], "scenes": []}))).lastrowid
        assert c.delete("/api/music/99999").status_code == 404
        assert c.post("/api/music/duplicates/remove").json() == {"removed": 1}
        assert (two / "Someone - Morning Drive.wav").exists()
        assert copy not in {t["id"] for t in c.get("/api/music").json()} and c.get("/api/music/duplicates").json()["copies"] == 0
        with db.session() as con:
            kept = db.row(con.execute("SELECT marks FROM tracks WHERE id=?", (first,)).fetchone())
            v = db.row(con.execute("SELECT track_id, plan FROM stories WHERE id=?", (vid,)).fetchone())
        assert kept["marks"] == [1.5] and v["track_id"] == first
        assert v["plan"]["track"]["id"] == first and v["plan"]["tracks"][0]["path"] == str(one / "Someone - Morning Drive.wav")
        assert [r["path"] for r in c.get("/api/music/removed").json()] == [str(two / "Someone - Morning Drive.wav")]
        music.import_folder(two)                                    # reading the folder again leaves it out
        assert playlists.library_duplicates() == {}
        assert c.post("/api/music/removed/restore", json={}).json() == {"restored": 1}
        music.import_folder(two)                                    # asked back, it comes back
        assert list(playlists.library_duplicates().values()) == [first]
    # a Spotify export item with no date gets no date, and a date an older version made up is taken back
    exp = tmp_path / "Playlist1.json"
    exp.write_text(json.dumps({"playlists": [{"name": "Old", "lastModifiedDate": "2025-09-09", "items": [
        {"track": {"trackName": "Undated", "artistName": "X", "trackUri": "spotify:track:u1"}, "addedDate": None}]}]}))
    with db.session() as con:
        con.execute("INSERT INTO playlist_songs (playlist, title, artist, added_on) VALUES ('Old', 'Undated', 'X', '2025-09-09')")
    playlists.import_export(exp)
    with db.session() as con:
        assert [r[0] for r in con.execute("SELECT added_on FROM playlist_songs WHERE title='Undated'")] == [None]


def test_songs_whose_file_is_gone_are_tidied_and_one_file_is_never_two_copies(tmp_path, home):
    import shutil
    from iss import playlists
    one, two, three = tmp_path / "one", tmp_path / "two", tmp_path / "three"
    for d in (one, two, three):
        d.mkdir()
    synth_song(one / "Band - Song.wav", 100, 12)
    shutil.copy(one / "Band - Song.wav", two / "Band - Song.wav")
    synth_song(one / "Band - Moved.wav", 110, 12)
    synth_song(one / "Band - Lost.wav", 120, 12)
    music.import_folder(one)
    music.import_folder(two)
    with db.session() as con:
        ids = {r["path"]: r["id"] for r in con.execute("SELECT id, path FROM tracks")}
        # the same file also listed under a second spelling of its path: one file, not two copies
        con.execute("INSERT INTO tracks(path, folder, title, duration, tags, status) SELECT ?, folder, title, duration, tags, status FROM tracks WHERE id=?",
                    (str(one / "x" / ".." / "Band - Lost.wav"), ids[str(one / "Band - Lost.wav")]))
    rep = playlists.duplicate_report()
    same = [c for g in rep["songs"] for c in g["copies"] if c["same_file"]]
    assert len(same) == 1 and all(str(one / "Band - Lost.wav") not in g["safe"] and str(one / "x" / ".." / "Band - Lost.wav") not in g["safe"] for g in rep["songs"])
    playlists.write_duplicates(tmp_path)
    assert "same file (do not delete)" in (tmp_path / "duplicates" / "duplicates.txt").read_text()
    # the extra copy is deleted from disk, one song moves to another music folder, one is deleted outright
    (two / "Band - Song.wav").unlink()
    shutil.move(one / "Band - Moved.wav", three / "Band - Moved.wav")
    music.import_folder(three)   # the folder it moved to is one of the music folders
    with db.session() as con:
        con.execute("DELETE FROM tracks WHERE path=?", (str(three / "Band - Moved.wav"),))   # its new place is not in the library yet
    (one / "Band - Lost.wav").unlink()
    got = playlists.missing_songs(fix=True)
    assert [m["path"] for m in got["merged"]] == [str(two / "Band - Song.wav")]
    assert [m["now"] for m in got["relinked"]] == [str(three / "Band - Moved.wav")]
    assert {m["title"] for m in got["lost"]} == {"Band - Lost"} and len(got["lost"]) == 2   # both entries of the one deleted file
    assert (one / "Band - Song.wav").exists()                                        # the copy kept is never touched
    assert playlists.remove_lost() == {"removed": 2}
    with db.session() as con:
        paths = {r["path"] for r in con.execute("SELECT path FROM tracks")}
    assert paths == {str(one / "Band - Song.wav"), str(three / "Band - Moved.wav")}
