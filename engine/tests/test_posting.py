"""The video editor, the post queue and schedule, and the static site."""
from __future__ import annotations

import json
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from iss import config, db, posts, site, story


def test_suggested_slots_one_per_platform_per_day():
    after = datetime(2026, 12, 7, 23, 0, tzinfo=timezone.utc)  # a Monday
    got = posts.next_slots("instagram_reel", after, set(), count=3)
    days = [g.astimezone().date() for g in got]
    assert len(got) == 3 and len(set(days)) == 3 and all(g > after for g in got)
    yt = posts.next_slots("youtube", after, set(), count=2)
    assert all(g.astimezone().weekday() in (4, 5, 6) for g in yt)


def test_calendar_text_is_escaped_and_folded():
    line = posts._fold("DESCRIPTION:" + posts._ics_text("Sunset, waves; and a\nnew line — ünïcode " * 6))
    assert all(len(part.encode()) <= 75 for part in line.split("\r\n"))
    assert "\\," in line and "\\;" in line and "\\n" in line


@pytest.fixture()
def shoot(cards, home, tmp_path):
    drive = tmp_path / "SSD"
    shutil.copytree(cards["sony"], drive / "A7C")
    shutil.copytree(cards["dji"], drive / "Mavic")
    config.save({"story_music": False})
    res = story.drive_pipeline(drive)
    assert len(res["stories"]) == 1, res["story_notes"]
    with db.session() as con:
        st = db.row(con.execute("SELECT * FROM stories").fetchone())
        clips = db.rows(con.execute("SELECT * FROM clips WHERE shoot_id=? ORDER BY id", (st["shoot_id"],)))
    return {"drive": drive, "story": st, "clips": clips}


def test_edit_render_queue_schedule_and_site(shoot, home, tmp_path):
    st, clips = shoot["story"], shoot["clips"]
    by_name = {c["src_name"]: c for c in clips}
    segs = [s for sc in st["plan"]["scenes"] for s in sc["segments"]]

    # --- editing: reorder, trim, add a clip the automatic cut left out; everything is checked
    shaky = by_name["C0002.MP4"]
    edit = {"title": "My <cut>", "aspect": "9:16", "look": "warm", "sync": "off",
            "segments": [{"clip_id": s["clip_id"], "start": s["start"], "length": 1.5} for s in reversed(segs)]
            + [{"clip_id": shaky["id"], "start": 99, "length": 50}]}
    plan = story.plan_from_edit(st["id"], edit)
    out = [s for sc in plan["scenes"] for s in sc["segments"]]
    assert [s["clip_id"] for s in out[:-1]] == [s["clip_id"] for s in reversed(segs)]
    assert out[-1]["start"] <= shaky["duration"] - 0.5 and out[-1]["start"] + out[-1]["length"] <= shaky["duration"] + 0.01
    assert plan["render"]["aspect"] == "9:16" and plan["render"]["look"] == "warm" and plan["edited_from"] == st["id"]
    with pytest.raises(ValueError):
        story.plan_from_edit(st["id"], {"segments": []})
    with pytest.raises(ValueError):
        story.plan_from_edit(st["id"], {"segments": [{"clip_id": 99999, "start": 0, "length": 2}]})
    made = story.render_story(plan)
    assert Path(made["path"]).exists() and abs(made["duration"] - sum(s["length"] for s in out)) < 0.3
    with db.session() as con:
        assert con.execute("SELECT COUNT(*) FROM stories").fetchone()[0] == 2  # the original is kept

    # --- the queue: every story with a pack becomes a draft
    queue = posts.listing()
    assert len(queue) == 2 and all(p["status"] == "draft" and p["exists"] for p in queue)
    vertical = next(p for p in queue if p["ref_id"] == made["id"])
    assert vertical["platform"] in ("youtube_short", "instagram_reel")
    other = next(p for p in queue if p["ref_id"] != made["id"])
    with pytest.raises(ValueError):
        posts.update(other["id"], {"title": "", "caption": "", "status": "approved"})
    with pytest.raises(ValueError):
        posts.update(other["id"], {"link": "javascript:alert(1)"})
    with pytest.raises(ValueError):
        posts.update(other["id"], {"platform": "myspace"})
    p = posts.update(other["id"], {"title": "Big Sur <b>&</b> sea", "caption": "Line one\n\nLine two",
                                   "hashtags": ["#Big Sur", "drone", "drone"], "status": "approved"})
    assert p["hashtags"] == ["#bigsur", "#drone"] and p["status"] == "approved"
    posts.update(vertical["id"], {"status": "approved"})

    # --- schedule: suggested times, a hand-picked time, the calendar file
    done = posts.suggest_times()
    assert {d["id"] for d in done} == {other["id"], vertical["id"]}
    posts.update(other["id"], {"scheduled_at": "2030-01-02T09:30"})  # typed in the app: local time
    assert posts.get(other["id"])["scheduled_at"] == datetime(2030, 1, 2, 9, 30).astimezone().astimezone(timezone.utc).isoformat()
    cal = posts.ics()
    assert cal.count("BEGIN:VEVENT") == 2 and "TRIGGER:-PT10M" in cal and cal.endswith("\r\n")
    posts.update(other["id"], {"status": "posted", "link": "https://example.com/watch?v=1&t=2"})
    assert posts.ics().count("BEGIN:VEVENT") == 1 and posts.get(other["id"])["posted_at"]
    assert not any(p["due"] for p in posts.listing())
    posts.remove(vertical["id"])
    assert posts.get(vertical["id"])["status"] == "skipped" and posts.sync() == 0  # not re-added

    # --- the site
    root = tmp_path / "site"
    config.save({"site_root": str(root), "site_title": "Sam's <Films>", "site_intro": "Hello & welcome"})
    posts.update(other["id"], {"in_site": True, "blog": "First paragraph <script>x</script>\n\nSecond"})
    posts.update(vertical["id"], {"in_site": True})  # skipped posts never go on the site
    d = site.draft(posts.get(other["id"]))
    assert d["body"] and "#" not in d["body"]
    r = site.build()
    assert r["posts"] == 1
    index = (root / "index.html").read_text()
    assert "Sam&#x27;s &lt;Films&gt;" in index and "Hello &amp; welcome" in index
    page = next((root / "posts").glob("*.html")).read_text()
    assert "<script>" not in page and "&lt;script&gt;" in page and page.count("<p>") >= 3
    assert 'href="https://example.com/watch?v=1&amp;t=2"' in page
    files = json.loads((root / site.MARKER).read_text())["files"]
    assert all((root / f).exists() for f in files) and any(f.startswith("media/") for f in files)
    (root / "notes.txt").write_text("mine")  # a file the app didn't write
    posts.update(other["id"], {"in_site": False})
    assert site.build()["posts"] == 0
    assert (root / "notes.txt").read_text() == "mine"  # never touched
    assert not any((root / f).exists() for f in files if f.startswith(("media/", "posts/")))
    assert site.resolve("../app/catalog.db") is None and site.resolve("index.html")

    # refuses a folder with other files in it, and a folder on the footage drive
    busy = tmp_path / "busy"
    busy.mkdir()
    (busy / "x.txt").write_text("x")
    config.save({"site_root": str(busy)})
    with pytest.raises(ValueError):
        site.build()
    config.save({"site_root": str(shoot["drive"] / "site")})
    with pytest.raises(ValueError):
        site.build()
    assert not (shoot["drive"] / "site").exists()


def test_posting_api(shoot, home, tmp_path):
    from fastapi.testclient import TestClient
    from iss import server

    def wait(client, jid):
        for _ in range(600):
            j = client.get(f"/api/jobs/{jid}").json()
            if j["status"] in ("done", "error"):
                return j
            time.sleep(0.3)
        raise TimeoutError(jid)

    st = shoot["story"]
    with TestClient(server.app) as client:
        d = client.get(f"/api/stories/{st['id']}/plan").json()
        assert d["plan"]["scenes"] and any(c["usable"] for c in d["clips"])
        assert client.get("/api/stories/999/plan").status_code == 404
        segs = [{"clip_id": s["clip_id"], "start": s["start"], "length": 1.2}
                for sc in d["plan"]["scenes"] for s in sc["segments"]][:2]
        assert client.post(f"/api/stories/{st['id']}/edit", json={"segments": []}).status_code == 400
        j = wait(client, client.post(f"/api/stories/{st['id']}/edit", json={"segments": segs, "title": "Short"}).json()["id"])
        assert j["status"] == "done", j["error"]

        r = client.get("/api/posts").json()
        assert len(r["posts"]) == 2 and "youtube" in r["platforms"]
        pid = r["posts"][0]["id"]
        assert client.get(f"/api/posts/{pid}/thumb").status_code == 200
        assert client.get(f"/api/posts/{pid}/media").status_code == 200
        assert client.patch(f"/api/posts/{pid}", json={"status": "nope"}).status_code == 400
        assert client.patch(f"/api/posts/{pid}", json={"status": "approved"}).json()["status"] == "approved"
        assert client.post("/api/schedule/suggest").json()["scheduled"][0]["id"] == pid
        assert client.patch(f"/api/posts/{pid}", json={"clear_schedule": True}).json()["scheduled_at"] is None
        client.patch(f"/api/posts/{pid}", json={"scheduled_at": "2030-05-01T18:00:00Z"})
        cal = client.get("/api/schedule.ics")
        assert cal.headers["content-type"].startswith("text/calendar") and "BEGIN:VEVENT" in cal.text

        assert client.post(f"/api/posts/{pid}/draft").json()["body"]
        client.put("/api/config", json={"site_root": str(tmp_path / "web")})
        client.patch(f"/api/posts/{pid}", json={"in_site": True})
        assert client.get("/site/index.html").status_code == 404  # not built yet
        j = wait(client, client.post("/api/site/build").json()["id"])
        assert j["status"] == "done" and j["result"]["posts"] == 1, j["error"]
        assert "<html" in client.get("/site/").text
        assert client.get("/site/../../app/catalog.db").status_code == 404
        assert client.delete(f"/api/posts/{pid}").json()["ok"]
