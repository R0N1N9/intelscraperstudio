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
