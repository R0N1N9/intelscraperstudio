from fastapi.testclient import TestClient

from iss import db, people, server, story


def _song():
    beats = [round(i * 0.5, 3) for i in range(400)]
    return {"title": "x", "beats": beats, "energy": [0.2] * 20 + [0.9] * 20 + [0.5] * 20 + [0.9] * 200}


def test_photos_follow_the_music_with_quick_runs_and_long_holds():
    segs = [{"kind": "photo", "win": [0.0, 4.0], "length": 2.5, "clip_id": i} for i in range(40)]
    said = story.follow_song(segs, _song(), "loose", 2.0, 6.0, None, True)
    lens = [s["length"] for s in segs[:-1]]
    assert said.startswith("Photos follow the music")
    assert min(lens) <= 1.0 and max(lens) >= 4.0 and len({round(x, 2) for x in lens}) >= 3      # fast and slow, not one pace
    assert all(abs(sum(lens[:i + 1]) * 2 - round(sum(lens[:i + 1]) * 2)) < 1e-6 for i in range(len(lens)))  # every cut on a beat
    assert sum(lens[:4]) / 4 > sum(lens[8:16]) / 8      # held longer in the quiet opening than in the loud part after it
    assert all(s["win"][1] >= s["length"] for s in segs)

    plain = [{"kind": "photo", "win": [0.0, 4.0], "length": 2.5, "clip_id": i} for i in range(12)]
    story.follow_song(plain, _song(), "loose", 2.0, 6.0)       # a time you set yourself: left as it was, on the nearest beat
    assert {round(s["length"], 2) for s in plain} == {2.5}

    film = [{"kind": "video", "win": [0.0, 9.0], "length": 4.0, "clip_id": i} for i in range(12)]
    story.follow_song(film, _song(), "energy", 2.0, 6.0, None, True)
    loud = [s["length"] for s in film[4:-1]]
    assert max(loud) >= min(loud) * 1.4     # short and long shots take turns


def test_footage_brought_into_a_video_is_shot_the_same_way():
    wide = {"id": 1, "kind": "video", "width": 1920, "height": 1080, "meta": {"rotation": 0}}
    tall = {"id": 2, "kind": "video", "width": 1080, "height": 1920, "meta": {"rotation": 0}}
    turned = {"id": 3, "kind": "video", "width": 1920, "height": 1080, "meta": {"rotation": 90}}     # a phone held upright
    square = {"id": 4, "kind": "video", "width": 1080, "height": 1080, "meta": {"rotation": 0}}
    photo = {"id": 5, "kind": "photo", "width": 3000, "height": 4000, "meta": {}}
    fit = story.shape_fit([wide, wide, tall])
    assert [fit(c) for c in (wide, tall, turned, square, photo)] == [True, False, False, True, True]
    fit = story.shape_fit([tall, turned])
    assert [fit(c) for c in (wide, tall, turned, square, photo)] == [False, True, True, True, True]
    assert all(story.shape_fit([photo])(c) for c in (wide, tall))      # nothing to go by: anything may join


def test_the_calendar_counts_each_day_by_camera(home):
    rows = [("video", "2025-07-04T10:00:00+00:00", "ILCE-7C", 12.0), ("video", "2025-07-04T11:00:00+00:00", "ILCE-7C", 8.0),
            ("photo", "2025-07-04T12:00:00+00:00", "iPhone 15", None), ("photo", "2025-07-09T12:00:00+00:00", None, None)]
    with db.session() as con:
        for i, (kind, when, cam, dur) in enumerate(rows, 1):
            con.execute("INSERT INTO clips (id, hash, path, kind, recorded_at, camera, duration, status) VALUES (?,?,?,?,?,?,?,'analyzed')",
                        (i, f"h{i}", f"/nowhere/{i}", kind, when, cam, dur))
    with TestClient(server.app) as c:
        days = c.get("/api/calendar").json()["days"]
    assert [d["day"] for d in days] == ["2025-07-04", "2025-07-09"]
    first = days[0]
    assert (first["videos"], first["photos"], first["seconds"]) == (2, 1, 20)
    assert first["sources"]["ILCE-7C"]["videos"] == 2 and first["sources"]["iPhone 15"]["photos"] == 1
    assert days[1]["sources"]["Unknown camera"]["photos"] == 1


def test_people_you_named_apart_are_not_joined(home, monkeypatch):
    import numpy as np
    people._tables()
    v = np.zeros(128, np.float32)
    v[0] = 1.0
    with db.session() as con:
        cols = {r[1] for r in con.execute("PRAGMA table_info(faces)")}
        for pid, name in ((1, "Ana"), (2, "Bea")):
            con.execute("INSERT INTO persons (id, name) VALUES (?, ?)", (pid, name))
            con.execute("INSERT INTO clips (id, hash, path, kind, status) VALUES (?,?,?,'photo','analyzed')", (pid, f"h{pid}", f"/nowhere/{pid}"))
            con.execute(f"INSERT INTO faces (clip_id, person_id, vec{', score' if 'score' in cols else ''}) VALUES (?, ?, ?{', 0.9' if 'score' in cols else ''})",
                        (pid, pid, v.tobytes()))
    assert people.tidy() == 0       # the same face to the app, but you said they are two people
    with db.session() as con:
        con.execute("UPDATE persons SET name=NULL WHERE id=2")
    assert people.tidy() == 1
