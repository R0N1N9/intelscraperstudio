import numpy as np
import pytest
from fastapi.testclient import TestClient

from iss import db, people, server


def _vec(i, wobble=0.0):
    v = np.zeros(128, np.float32)
    v[i] = 1.0
    v[(i + 1) % 128] = wobble
    return v / np.linalg.norm(v)


def test_people_are_grouped_and_listed_by_day(home, monkeypatch):
    # who is "in" each file: stand-ins for what the face models would find
    who = {1: [(0, 0.0)], 2: [(0, 0.2), (1, 0.0)], 3: [(1, 0.1)], 4: [], 5: [(0, 0.1)]}
    with db.session() as con:
        for cid, (kind, when) in enumerate([("video", "2025-07-04T10:00:00+00:00"), ("video", "2025-07-04T15:00:00+00:00"),
                                            ("photo", "2025-07-06T10:00:00+00:00"), ("video", "2025-07-07T10:00:00+00:00"),
                                            ("photo", "2025-08-01T10:00:00+00:00")], 1):
            con.execute("INSERT INTO clips (id, hash, path, kind, recorded_at, status) VALUES (?,?,?,?,?,'analyzed')", (cid, f"h{cid}", f"/nowhere/{cid}", kind, when))
    monkeypatch.setattr(people, "ready", lambda: True)
    monkeypatch.setattr(people, "_models", lambda: (None, None))
    monkeypatch.setattr(people, "_frames", lambda c: [(0.0, c["id"])])
    monkeypatch.setattr(people, "faces_in", lambda img, det, rec: [
        {"vec": _vec(i, w), "score": 0.95, "size": 80, "crop": np.zeros((40, 40, 3), np.uint8)} for i, w in who[img]])
    got = people.scan()
    assert got["scanned"] == 5 and got["faces"] == 5 and got["new_people"] == 2 and got["waiting"] == 0
    assert people.scan()["scanned"] == 0                                  # nothing is looked at twice
    ps = people.people()
    assert [(p["videos"], p["photos"]) for p in ps] == [(2, 1), (1, 1)] and ps[0]["label"] == "Person 1"
    a, b = ps[0]["id"], ps[1]["id"]
    assert (people.face_dir() / f"{a}.jpg").exists()
    days = people.person(a)["days"]
    assert [(d["day"], d["videos"], d["photos"]) for d in days] == [("2025-07-04", 2, 0), ("2025-08-01", 0, 1)]
    assert people.clip_ids(a) == [1, 2, 5] and people.clip_ids(a, "2025-07-01", "2025-07-31") == [1, 2]
    assert people.clip_ids(a, kind="photo") == [5] and people.clip_ids(b, "2025-07-05", None) == [3]
    with pytest.raises(ValueError):
        people.clip_ids(a, "July")
    with TestClient(server.app) as c:
        assert c.get("/api/tribute").json()["status"]["people"] == 2
        assert c.put(f"/api/tribute/people/{a}", json={"name": "  Sam "}).json()["label"] == "Sam"
        assert c.get(f"/api/tribute/people/{a}/face").status_code == 200 and c.get("/api/tribute/people/999").status_code == 404
        assert c.post("/api/tribute/video", json={"person": a, "kind": "gallery"}).status_code == 400      # one photo is not a gallery
        assert c.post("/api/tribute/video", json={"person": a, "kind": "film"}).status_code == 400
        assert c.post("/api/tribute/video", json={"person": 999}).status_code == 404
        assert c.put(f"/api/tribute/people/{b}", json={"hidden": True}).json()["hidden"] is True
        assert [p["id"] for p in c.get("/api/tribute").json()["people"]] == [a]
        assert len(c.get("/api/tribute", params={"hidden": True}).json()["people"]) == 2
        joined = c.put(f"/api/tribute/people/{b}", json={"same_as": a}).json()        # they were one person after all
        assert joined["id"] == a and joined["name"] == "Sam" and joined["videos"] == 2 and joined["photos"] == 2
        assert c.put(f"/api/tribute/people/{a}", json={"same_as": a}).status_code == 400
        assert c.delete("/api/tribute").json()["faces"] == 5 and c.get("/api/tribute").json()["people"] == []
    assert people.status()["waiting"] == 5


def test_one_story_from_several_shoots_needs_shoots_and_clips(home):
    with db.session() as con:
        a = con.execute("INSERT INTO shoots (name, started_at) VALUES ('A', '2025-07-04T10:00:00+00:00')").lastrowid
    with TestClient(server.app) as c:
        assert c.post("/api/shoots/story", json={"shoot_ids": []}).status_code == 400
        assert c.post("/api/shoots/story", json={"shoot_ids": [a, 999]}).status_code == 404
        assert c.post("/api/shoots/story", json={"shoot_ids": [a]}).status_code == 400       # no clips in it
        assert c.get("/api/shoots").json()[0]["seconds"] == 0
        assert c.post("/api/dictate", content=b"").status_code in (400, 409)     # nothing recorded, or no speech model yet
        assert c.post("/api/playlists/refresh").json()["folders"] == 0


def test_a_song_whose_file_is_gone_is_stood_in_for_by_its_copy(tmp_path, home):
    from conftest import synth_song

    from iss import music, playlists, story

    a, b = tmp_path / "one", tmp_path / "two"
    a.mkdir()
    b.mkdir()
    synth_song(a / "Someone - Morning Drive.wav", bpm=120, seconds=20)
    synth_song(b / "Someone - Morning Drive.wav", bpm=120, seconds=20)
    music.import_folder(a)
    music.import_folder(b)
    with db.session() as con:
        ids = {r["path"]: r["id"] for r in con.execute("SELECT id, path FROM tracks")}
    first, copy = ids[str(a / "Someone - Morning Drive.wav")], ids[str(b / "Someone - Morning Drive.wav")]
    assert playlists.library_duplicates() == {copy: first}
    (a / "Someone - Morning Drive.wav").rename(tmp_path / "moved.wav")       # the first copy's file goes away
    assert playlists.library_duplicates() == {first: copy}                   # the copy that is still there is the one used
    assert story.pick_track(0, first)["id"] == copy and story.pick_track(10)["id"] == copy
    with TestClient(server.app) as c:
        import time
        for _ in range(100):     # the tidy-up runs just after the app starts
            rows = {t["id"]: t for t in c.get("/api/music").json()}
            if first not in rows:
                break
            time.sleep(0.1)
        # starting the app tidies up: the copy whose file is gone is taken off the list, the one still there stays
        assert first not in rows and rows[copy]["missing"] is False and rows[copy]["dup_of"] is None
