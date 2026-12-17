"""Tiers: the suggestion from the scores, your call winning, the stock export with its Adobe Stock CSV, and the
portfolio export into a copy of the portfolio site. Nothing is uploaded or committed anywhere."""
from __future__ import annotations

import csv
import json
import time
from pathlib import Path

import pytest

from conftest import ff


def _add(con, n, path, **kw):
    row = {"shoot_id": 1, "hash": f"h{n}", "src_name": Path(path).name, "src_size": 1, "path": str(path), "kind": "photo",
           "camera": "Sony A7C", "recorded_at": "2026-07-04T18:30:00-07:00", "width": 2400, "height": 1800, "status": "analyzed",
           "score": 80, "verdict": "keep", "aesthetic": 70.0, "genre": "landscape",
           "metrics": json.dumps({"composition": 70, "interest": 70, "people": 0.02, "focus": 80, "light": 80})}
    row.update(kw)
    if row["kind"] == "photo":
        row.setdefault("proxy", str(path))    # the preview the touch-up reads
    cols = ", ".join(row)
    cur = con.execute(f"INSERT INTO clips ({cols}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
    return cur.lastrowid


@pytest.fixture()
def lib(home, tmp_path):
    from iss import db
    src = tmp_path / "Card"
    src.mkdir()
    files = {}
    for name in ("best.jpg", "good.jpg", "person.jpg", "soft.jpg", "dup.jpg", "tiny.jpg", "bad.jpg"):
        f = src / name
        ff(["-f", "lavfi", "-i", "testsrc2=s=2400x1800", "-frames:v", "1", "-q:v", "3", str(f)])
        files[name] = f
    clip = src / "C0001.MP4"
    ff(["-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30:d=6", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(clip)])
    with db.session() as con:
        con.execute("INSERT INTO shoots (id, name) VALUES (1, 'Shoot')")
        ids = {
            "best": _add(con, 1, files["best.jpg"], aesthetic=82.0, metrics=json.dumps({"composition": 85, "interest": 80, "people": 0.0})),
            "good": _add(con, 2, files["good.jpg"], aesthetic=55.0, place="Yosemite National Park", place_kind="park",
                         metrics=json.dumps({"composition": 50, "interest": 45, "people": 0.0})),
            "person": _add(con, 3, files["person.jpg"], aesthetic=55.0, genre="portrait",
                           metrics=json.dumps({"composition": 50, "interest": 50, "people": 0.95})),
            "soft": _add(con, 4, files["soft.jpg"], score=50, verdict="review", aesthetic=50.0,
                         metrics=json.dumps({"composition": 50, "interest": 50})),
            "tiny": _add(con, 6, files["tiny.jpg"], width=1600, height=1200, aesthetic=50.0,
                         metrics=json.dumps({"composition": 50, "interest": 50})),
            "bad": _add(con, 7, files["bad.jpg"], score=20, verdict="reject"),
            "clip": _add(con, 8, clip, kind="video", width=1920, height=1080, duration=6.0, score=70, aesthetic=None,
                         camera="DJI Mavic 3", genre=None, metrics=json.dumps({"composition": 60})),
        }
        ids["dup"] = _add(con, 5, files["dup.jpg"], set_id=ids["best"])
        con.execute("UPDATE clips SET set_id=? WHERE id=?", (ids["best"], ids["best"]))
    return {"ids": ids, "files": files, "clip": clip, "root": tmp_path}


def _wait(job):
    from iss import jobs
    for _ in range(600):
        j = jobs.get(job["id"])
        if j["status"] in jobs.FINISHED:
            return j
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_suggestions_follow_the_scores(lib):
    from iss import tiers
    ids = lib["ids"]
    got = {k: tiers._rows([v])[0]["tier"] for k, v in ids.items()}
    assert got == {"best": "portfolio", "good": "stock", "person": "social", "soft": "social", "tiny": "social",
                   "bad": None, "clip": "stock", "dup": "social"}
    why = tiers._rows([ids["person"]])[0]["tier_why"][0]
    assert "model release" in why


def test_words_for_stock():
    from iss import tiers
    c = {"id": 1, "kind": "photo", "camera": "DJI Mavic 3", "genre": "landscape", "place": "Zion National Park",
         "place_kind": "park", "recorded_at": "2026-07-04T18:30:00-07:00", "metrics": {"people": 0.0}, "width": 4000, "height": 3000}
    d = tiers.describe(c, "Springdale, UT", ["#mountains", "#sunset"])
    assert d["title"].startswith("Aerial view of mountains in Zion National Park") and len(d["title"]) <= 70 and "," not in d["title"]
    assert d["keywords"][:2] == ["mountains", "sunset"] and "utah" in d["keywords"] and "drone" in d["keywords"]
    assert not any(b in " ".join(d["keywords"]) for b in ("dji", "mavic", "sony")) and len(d["keywords"]) <= 49
    assert d["category"] == 11
    long = tiers.describe({**c, "place": "A Very Long National Recreation Area Name That Goes On And On"}, None, ["#mountains"])
    assert len(long["title"]) <= 70


def test_api_confirm_override_and_exports(lib):
    from fastapi.testclient import TestClient
    from iss import config, server
    ids = lib["ids"]
    site = lib["root"] / "roninrecon"
    (site / "content").mkdir(parents=True)
    (site / "media" / "images").mkdir(parents=True)
    (site / "content" / "work.json").write_text(json.dumps([{"title": "Old", "image": "media/images/old.jpg"}]), encoding="utf-8")
    before = {k: Path(f).read_bytes() for k, f in lib["files"].items()}
    with TestClient(server.app) as client:
        res = client.get("/api/photos").json()
        assert res["tiers"]["portfolio"]["count"] == 1 and res["tiers"]["stock"]["count"] == 1
        assert {p["src_name"] for p in client.get("/api/photos", params={"tier": "social"}).json()["photos"]} == \
            {"person.jpg", "soft.jpg", "tiny.jpg", "dup.jpg"}
        assert client.get("/api/photos", params={"tier": "gold"}).status_code == 400

        assert client.post("/api/tiers/confirm", json={"ids": [ids["best"], ids["good"], ids["bad"]]}).json()["confirmed"] == 2
        assert client.post("/api/tiers/set", json={"ids": [ids["tiny"]], "tier": "stock"}).json()["changed"] == 1
        assert client.post("/api/tiers/set", json={"ids": [ids["tiny"]], "tier": "gold"}).status_code == 400
        d = client.get(f"/api/tiers/describe/{ids['tiny']}").json()
        assert d["tier"] == "stock" and d["suggested"] == "social" and d["mine"]

        # stock: the stock ones only, never a portfolio one, with an Adobe Stock CSV beside them
        j = _wait(client.post("/api/tiers/export-stock", json={"ids": [ids["best"], ids["good"], ids["tiny"], ids["clip"]]}).json())
        assert j["status"] == "done", j
        r = j["result"]
        out = Path(r["folder"])
        assert out.parent == Path(config.load()["photos_root"]) / "Stock" and r["exported"] == 3
        assert any("Portfolio" in s for s in r["skipped"])
        with open(out / "adobe_stock.csv", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        assert [k for k in rows[0]] == ["Filename", "Title", "Keywords", "Category", "Releases"]
        assert {x["Filename"] for x in rows} == {"good.jpg", "tiny.jpg", "C0001.mp4"}
        assert all(len(x["Filename"]) <= 30 and len(x["Title"]) <= 70 and x["Keywords"] for x in rows)
        assert all((out / x["Filename"]).exists() for x in rows) and (out / "metadata.csv").exists()
        good = next(x for x in rows if x["Filename"] == "good.jpg")
        assert "Yosemite" in good["Title"] and good["Category"] == "11"
        # a second export leaves out what went already
        assert client.post("/api/tiers/export-stock", json={"ids": [ids["person"]]}).status_code == 400
        j = _wait(client.post("/api/tiers/export-stock", json={"ids": [ids["good"]]}).json())
        assert j["status"] == "error" and "already exported" in j["error"]

        # portfolio: a master, and a tile on the site; the site is only written to
        assert client.post("/api/tiers/export-portfolio", json={"ids": [ids["best"]], "site": str(lib["root"])}).status_code == 400
        j = _wait(client.post("/api/tiers/export-portfolio", json={"ids": [ids["best"], ids["good"]], "site": str(site)}).json())
        assert j["status"] == "done", j
        r = j["result"]
        assert r["exported"] == 1 and len(r["added_to_site"]) == 1 and any("not in Portfolio" in s for s in r["skipped"])
        work = json.loads((site / "content" / "work.json").read_text(encoding="utf-8"))
        assert work[0]["title"] == "Old" and len(work) == 2
        tile = work[1]
        img = site / tile["image"]
        assert img.exists() and img.stat().st_size <= 1_000_000 and tile["category"] == "landscape" and tile["size"] == "normal"
        assert tile["gear"] == "Sony A7C" and tile["video_url"] == ""
        assert config.load()["portfolio_site"] == str(site)
        # again, with the site from Settings: the tile is not added twice
        j = _wait(client.post("/api/tiers/export-portfolio", json={"ids": [ids["best"]]}).json())
        assert j["result"]["added_to_site"] == [] and len(json.loads((site / "content" / "work.json").read_text())) == 2
    assert {k: Path(f).read_bytes() for k, f in lib["files"].items()} == before   # originals only read



class FakeLink:
    sent: list = []

    def __init__(self, key):
        self.key = key

    def put(self, local, remote):
        if remote.startswith("tiny"):
            raise IOError("disk full")
        FakeLink.sent.append((self.key, Path(local).name, remote))

    def look(self):
        pass

    def close(self):
        pass


def test_accounts_and_uploads_are_off_until_switched_on(lib, monkeypatch):
    from fastapi.testclient import TestClient
    from iss import config, server, upload
    ids = lib["ids"]
    FakeLink.sent = []
    monkeypatch.setattr(upload, "available", lambda protocol="sftp": True)
    monkeypatch.setattr(upload, "_connect", lambda key: FakeLink(key))
    with TestClient(server.app) as client:
        acc = {a["key"]: a for a in client.get("/api/stock-accounts").json()["accounts"]}
        assert set(acc) == {"adobe", "shutterstock", "pond5", "amazing_aerial"}
        assert not any(a["enabled"] or a["ready"] or a["has_password"] for a in acc.values())
        assert acc["shutterstock"]["host"] == "ftps.shutterstock.com" and not acc["amazing_aerial"]["can_upload"]
        assert client.put("/api/stock-accounts/amazing_aerial", json={"enabled": True}).status_code == 400
        assert client.put("/api/stock-accounts/getty", json={"enabled": True}).status_code == 400

        lib_stock = client.get("/api/tiers/library-stock").json()
        assert lib_stock["photos"] == 1 and lib_stock["clips"] == 1 and lib_stock["confirmed"] == 0 and "ids" not in lib_stock
        # nothing confirmed yet: a library run takes nothing unless the suggested ones are asked for
        assert client.post("/api/tiers/export-stock", json={"library": True}).status_code == 400
        client.post("/api/tiers/set", json={"ids": [ids["tiny"]], "tier": "stock"})

        # set up but switched off: an export uploads nothing
        assert client.put("/api/stock-accounts/adobe", json={"host": "sftp://x/y"}).status_code == 400
        s = client.put("/api/stock-accounts/adobe", json={"host": "sftp.example.test", "user": "123", "password": "s3cret-pw"}).json()
        assert s["has_password"] and s["set_up"] and not s["enabled"] and not s["ready"] and "password" not in s
        assert "s3cret-pw" not in json.dumps(client.get("/api/status").json()) and "s3cret-pw" not in config.config_path().read_text()
        j = _wait(client.post("/api/tiers/export-stock", json={"library": True, "suggested": True}).json())
        assert j["status"] == "done" and j["result"]["exported"] == 3 and "uploads" not in j["result"] and not FakeLink.sent
        assert j["result"]["touched_up"] == 2    # the two photos had no edit of their own
        out = Path(j["result"]["folder"])
        with open(out / "shutterstock.csv", encoding="utf-8") as fh:
            ss = {r["Filename"]: r for r in csv.DictReader(fh)}
        assert ss["good.jpg"]["Categories"] == "Nature,Parks/Outdoor" and ss["C0001.mp4"]["Categories"] == "Nature"
        assert all(len(r["Description"].split()) >= 5 and len(r["Keywords"].split(",")) >= 7 for r in ss.values())
        with open(out / "pond5_footage.csv", encoding="utf-8") as fh:
            p5 = list(csv.DictReader(fh))
        assert [r["originalfilename"] for r in p5] == ["C0001.mp4"] and p5[0]["datecreated"] == "2026-07-04"
        assert (out / "amazing_aerial.txt").read_text().split() == ["C0001.mp4"]

        # switched on: Adobe gets every file, Pond5 only the clip; a failed file is reported and can be sent again
        assert client.put("/api/stock-accounts/adobe", json={"enabled": True}).json()["ready"]
        client.put("/api/stock-accounts/pond5", json={"user": "me", "password": "ftp-only-pw", "enabled": True})
        j = _wait(client.post("/api/tiers/export-stock", json={"library": True, "suggested": True, "again": True}).json())
        ups = {u["agency"]: u for u in j["result"]["uploads"]}
        assert ups["Adobe Stock"]["uploaded"] == 2 and "tiny" in ups["Adobe Stock"]["errors"][0] and ups["Pond5"]["uploaded"] == 1
        assert sorted(FakeLink.sent) == [("adobe", "C0001.mp4", "C0001.mp4"), ("adobe", "good.jpg", "good.jpg"), ("pond5", "C0001.mp4", "C0001.mp4")]
        acc = {a["key"]: a for a in client.get("/api/stock-accounts").json()["accounts"]}
        assert (acc["adobe"]["exported"], acc["adobe"]["uploaded"], acc["adobe"]["waiting"]) == (3, 2, 1)
        assert (acc["pond5"]["exported"], acc["pond5"]["uploaded"]) == (1, 1) and acc["shutterstock"]["uploaded"] == 0
        FakeLink.sent = []
        j = _wait(client.post("/api/stock-accounts/adobe/send", json={}).json())      # the newest export, again
        assert j["result"]["uploaded"] == 0 and j["result"]["already"] == 2 and not FakeLink.sent
        assert client.post("/api/stock-accounts/shutterstock/send", json={}).status_code == 400   # not set up
        j = _wait(client.post("/api/stock-accounts/adobe/send", json={"folder": str(lib["root"] / "Card")}).json())
        assert j["status"] == "error" and "not a stock export" in j["error"]
        assert not client.put("/api/stock-accounts/adobe", json={"password": ""}).json()["has_password"]
