from fastapi.testclient import TestClient

from iss import db, server, story


def _plan():
    seg = lambda i, n, **kw: {"clip_id": i, "kind": "video", "name": f"c{i}", "start": 1.0, "length": n, "win": [1.0, 1.0 + n], **kw}  # noqa: E731
    return {"title": "t", "shoot_id": None, "scenes": [
        {"label": "A", "segments": [seg(1, 4.0, words=[{"text": "Title", "role": "title", "at": 0.5, "hold": 2.0}]), seg(2, 6.0, speed=0.5)]},
        {"label": "B", "segments": [seg(3, 5.0), seg(4, 8.0, words=[{"text": "End", "role": "credits", "at": 4.0, "hold": None}])]}],
        "track": {"id": 9, "title": "s", "path": "/x.wav", "offset": 2.0},
        "tracks": [{"id": 9, "title": "s", "path": "/x.wav", "offset": 2.0, "start": 0.0, "end": None}], "sfx": [{"key": "whoosh", "at": 1}]}


def test_a_preview_is_the_shots_and_music_of_ten_seconds():
    part = story.preview_plan(_plan(), 3.0)
    segs = [s for sc in part["scenes"] for s in sc["segments"]]
    assert [s["clip_id"] for s in segs] == [1, 2, 3]
    assert [s["length"] for s in segs] == [1.0, 6.0, 3.0] and part["duration"] == 10.0
    assert segs[0]["start"] == 4.0          # three seconds into the first shot
    assert segs[0].get("words") == []       # its title had already gone out by then
    assert segs[1]["start"] == 1.0 and segs[2]["start"] == 1.0
    assert part["tracks"] == [{"id": 9, "title": "s", "path": "/x.wav", "offset": 5.0, "start": 0.0, "end": 10.0}]   # the song from where it was
    assert part["sfx"] == [] and len(part["scenes"]) == 2
    slow = story.preview_plan(_plan(), 6.0, 4.0)        # starts two seconds into a shot playing at half speed
    assert [s for sc in slow["scenes"] for s in sc["segments"]][0]["start"] == 2.0
    tail = story.preview_plan(_plan(), 100.0)           # past the end: the last stretch, never nothing
    last = [s for sc in tail["scenes"] for s in sc["segments"]]
    assert [s["clip_id"] for s in last] == [4] and last[0]["words"][0]["at"] == 0.0


def test_drafts_are_kept_and_the_menu_layout_is_a_setting(home):
    with db.session() as con:
        sid = con.execute("INSERT INTO stories(shoot_id, title, path, duration, track_id, plan) VALUES (NULL, 'Auto', '/nowhere/a.mp4', 10, NULL, ?)",
                          (db.dumps({"draft": True, "scenes": []}),)).lastrowid
    with TestClient(server.app) as c:
        assert c.get("/api/stories").json()[0]["draft"] is True
        assert c.post("/api/stories/999/keep").status_code == 404
        assert c.post(f"/api/stories/{sid}/keep").json() == {"ok": True}
        assert c.get("/api/stories").json()[0]["draft"] is False
        assert c.get("/api/status").json()["config"]["layout"] == "new"
        assert c.put("/api/config", json={"layout": "sideways"}).status_code == 400
        assert c.put("/api/config", json={"layout": "classic"}).status_code == 200
        assert c.get("/api/status").json()["config"]["layout"] == "classic"
        assert c.get(f"/api/stories/{sid}/preview/video").status_code == 404
    plan = {"scenes": []}
    seen = {}
    real = story.render_story
    try:
        story.render_story = lambda p, progress=None: seen.update(p) or {"id": 1}
        story.render_draft(plan)
    finally:
        story.render_story = real
    assert seen["draft"] is True


def test_cuts_stay_varied_and_follow_the_song(home, monkeypatch):
    import json

    from iss import config
    # settings saved before cuts followed the song's energy step up once; a later choice of "on the beat" is kept
    assert config.load()["music_sync"] == "energy"
    raw = json.loads(config.config_path().read_text())
    raw.pop("engage")
    config.config_path().write_text(json.dumps({**raw, "music_sync": "tight"}))
    assert config.load()["music_sync"] == "energy"
    config.save({"music_sync": "tight"})
    assert config.load()["music_sync"] == "tight"
    # two drone shots in a row change places with a later shot; nothing is left out, and pinned shots stay
    drone = {"camera": "FC3582", "kind": "video", "score": 0.5}
    monkeypatch.setattr(story, "_aerial", lambda c: c.get("camera") == "FC3582")
    monkeypatch.setattr(story, "_stored_vectors", lambda ids: {})
    clips = {1: {"kind": "video"}, 2: drone, 3: drone, 4: {"kind": "video"}, 5: {"kind": "video"}}
    segs = [{"clip_id": i, "start": 0.0, "length": 2.0} for i in (1, 2, 3, 4, 5)]
    notes = []
    assert story.set_apart(segs, clips, notes) == 1 and [s["clip_id"] for s in segs] == [1, 2, 4, 3, 5]
    assert set(segs[0]) == {"clip_id", "start", "length"} and "drone" in notes[0]
    held = [{"clip_id": i, "start": 0.0, "length": 2.0, **({"pin": True} if i == 3 else {})} for i in (1, 2, 3, 4, 5)]
    assert story.set_apart(held, clips) == 0 and [s["clip_id"] for s in held] == [1, 2, 3, 4, 5]
    # a scene goes wide, then people, then a detail, when it has them
    kinds = {1: "landscape", 2: "landscape", 3: "detail", 4: "people", 5: "landscape", 6: "people"}
    monkeypatch.setattr(story, "shot_types", lambda cs: {c["id"]: {"type": kinds[c["id"]]} for c in cs})
    monkeypatch.setattr(story, "leaving_scores", lambda cs: {})
    sc = [{"label": "A", "segments": [{"clip_id": i, "kind": "video", "score": 0.5, "length": 2.0, "win": [0.0, 5.0]} for i in range(1, 7)]}]
    said = []
    story.shape_arc(sc, {i: {"id": i, "kind": "video", "recorded_at": None} for i in range(1, 7)}, said)
    assert [s["clip_id"] for s in sc[0]["segments"]][:3] == [1, 4, 3] and "wide to people to a detail" in said[0]


def test_dropped_files_are_copied_in_and_put_to_work(home, monkeypatch):
    from iss import config, ingest, jobs, music
    seen = {}
    monkeypatch.setattr(jobs, "submit", lambda kind, title, fn, **kw: seen.setdefault(kind, (title, fn)) and {"id": kind})
    with TestClient(server.app) as c:
        assert c.put("/api/drop/abc123xy", params={"name": "notes.txt"}, content=b"x").status_code == 400
        assert c.put("/api/drop/../etc", params={"name": "a.mp3"}, content=b"x").status_code in (400, 404, 405)
        assert c.put("/api/drop/abc123xy", params={"name": "empty.mp3"}, content=b"").status_code == 400
        got = c.put("/api/drop/abc123xy", params={"name": "../../My Song.mp3"}, content=b"song bytes").json()
        assert got == {"name": "My Song.mp3", "kind": "music", "size": 10}
        song = config.app_dir() / "Added songs" / "My Song.mp3"
        assert song.read_bytes() == b"song bytes" and not list(song.parent.glob("*.part"))
        assert c.put("/api/drop/abc123xy", params={"name": "C0001.MP4"}, content=b"film").json()["kind"] == "footage"
        hold = config.cache_dir("dropped") / "abc123xy"
        assert (hold / "C0001.MP4").read_bytes() == b"film"
        out = c.post("/api/drop/abc123xy/finish", json={"music": 1, "footage": 1}).json()
        assert set(out) == {"music", "footage"} and seen["music"][0] == "Music · 1 dropped song" and seen["import"][0] == "Importing 1 dropped file"
    took = {}
    monkeypatch.setattr(music, "import_folder", lambda src, p=None: took.setdefault("music", src))
    monkeypatch.setattr(ingest, "import_source", lambda src, p=None: took.setdefault("film", src) and {"clip_ids": []})
    monkeypatch.setattr(server.analyze, "analyze_many", lambda ids, p=None: {})
    seen["music"][1](None)
    seen["import"][1](None)
    assert took == {"music": song.parent, "film": hold} and not hold.exists() and song.exists()    # the holding folder is emptied, the song stays
