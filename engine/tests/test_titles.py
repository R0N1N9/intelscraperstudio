"""Title thumbnails, captions placed around the frame, and imported fonts."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from iss import config, db, fonts, narrate, publish, server, story


@pytest.fixture()
def made(cards, home, tmp_path):
    drive = tmp_path / "SSD"
    shutil.copytree(cards["sony"], drive / "A7C")
    shutil.copytree(cards["dji"], drive / "Mavic")
    config.save({"story_music": False})
    res = story.drive_pipeline(drive)
    assert len(res["stories"]) == 1, res["story_notes"]
    with db.session() as con:
        return db.row(con.execute("SELECT * FROM stories").fetchone())


def gray(path, at: float | None = None, size=(320, 180)) -> np.ndarray:
    cmd = ["ffmpeg", "-v", "error"] + (["-ss", f"{at}"] if at is not None else []) + [
        "-i", str(path), "-frames:v", "1", "-vf", f"scale={size[0]}:{size[1]}", "-pix_fmt", "gray", "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(size[1], size[0]).astype(np.int16)


def where(a: np.ndarray, b: np.ndarray) -> tuple[float, float]:
    """Centre (x, y as 0..1) of what differs between two pictures."""
    d = np.abs(a - b) > 60
    assert d.sum() > 30, "nothing was drawn"
    ys, xs = np.nonzero(d)
    return float(xs.mean() / a.shape[1]), float(ys.mean() / a.shape[0])


def a_font() -> Path | None:
    for root in ("/usr/share/fonts", "/Library/Fonts", "/System/Library/Fonts", "C:/Windows/Fonts"):
        for f in sorted(Path(root).rglob("*.ttf")) if Path(root).exists() else []:
            if fonts.family(f.read_bytes()):
                return f
    return None


def test_title_thumbnail(made):
    sid = made["id"]
    opts = publish.title_frames(sid, "Morning at the lake")
    assert opts["frames"] and opts["best"] is not None and set(opts["styles"]) == {"bold", "banner", "minimal", "cinematic"}
    assert all(0 < f["at"] < made["duration"] for f in opts["frames"])
    at = opts["frames"][0]["at"]
    plain = publish.title_thumbnail(sid, None, "plain", "bottom", at)
    thumb = Path(plain["thumbnail"])
    assert thumb.exists() and plain["thumb"] == {"title": "", "style": "plain", "place": "bottom", "at": at, "font": ""}
    base = gray(thumb)
    top = publish.title_thumbnail(sid, "Morning at the lake", "bold", "top", at)
    assert top["thumb"]["title"] == "Morning at the lake" and top["title"] == plain["title"]  # the post title is not changed
    _, y_top = where(base, gray(thumb))
    publish.title_thumbnail(sid, "Morning at the lake", "banner", "bottom", at)
    _, y_bottom = where(base, gray(thumb))
    assert y_top < 0.4 < 0.6 < y_bottom
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(thumb)],
                         capture_output=True, check=True).stdout.decode().strip()
    assert out == "1280,720"
    with pytest.raises(ValueError):
        publish.title_thumbnail(sid, "x", "neon", "top")
    with pytest.raises(ValueError):
        publish.title_thumbnail(sid, "x", "bold", "left")

    c = TestClient(server.app)
    r = c.get(f"/api/stories/{sid}/thumbnail/options", params={"title": "Lake"})
    assert r.status_code == 200 and r.json()["title"] == "Lake" and r.json()["now"]["style"] == "banner"
    r = c.post(f"/api/stories/{sid}/thumbnail", json={"title": "Lake", "style": "cinematic", "place": "middle"})
    assert r.status_code == 200 and r.json()["thumb"]["style"] == "cinematic"
    assert c.post(f"/api/stories/{sid}/thumbnail", json={"style": "nope"}).status_code == 400
    # saving your own post wording keeps the thumbnail choice
    kept = c.patch(f"/api/stories/{sid}/pack", json={"title": "New title"}).json()
    assert kept["thumb"]["style"] == "cinematic"


def test_captions_placed_around_the_frame(made):
    sid, total = made["id"], made["duration"]
    half = round(total / 2, 2)
    with pytest.raises(ValueError):
        narrate.save(sid, [{"start": 0, "end": half, "text": "Hello", "pos": "upstairs"}])
    sc = narrate.save(sid, [{"start": 0, "end": half, "text": "Hello there"},
                            {"start": half, "end": total, "text": "Goodbye now", "pos": "bottom-right"}])
    assert "pos" not in sc["lines"][0] and sc["lines"][1]["pos"] == "bottom-right"
    burn = narrate.burn_text(sc["lines"], "top-left")
    assert "{\\an7}Hello there" in burn and "{\\an3}Goodbye now" in burn
    assert "{" not in Path(made["path"]).with_suffix(".srt").read_text()  # the subtitle file beside the video stays plain

    res = narrate.render(sid, captions=True, voice=False, place="top-left", size="large")
    with db.session() as con:
        new = db.row(con.execute("SELECT * FROM stories WHERE id=?", (res["id"],)).fetchone())
    t1, t2 = half * 0.5, half + (total - half) * 0.5
    x, y = where(gray(made["path"], t1), gray(new["path"], t1))
    assert x < 0.4 and y < 0.3, (x, y)
    x, y = where(gray(made["path"], t2), gray(new["path"], t2))
    assert x > 0.6 and y > 0.7, (x, y)
    with pytest.raises(ValueError):
        narrate.render(sid, captions=True, place="nowhere")
    c = TestClient(server.app)
    assert c.post(f"/api/stories/{sid}/script/render", json={"captions": True, "place": "nowhere"}).status_code == 400
    assert c.post(f"/api/stories/{sid}/script/render", json={"captions": True, "size": "huge"}).status_code == 400


def test_import_fonts(made):
    c = TestClient(server.app)
    assert c.get("/api/fonts").json()["fonts"] == []
    assert c.put("/api/fonts", params={"name": "notes.txt"}, content=b"hello").status_code == 400
    assert c.put("/api/fonts", params={"name": "fake.ttf"}, content=b"this is not a font at all").status_code == 400
    src = a_font()
    if not src:
        pytest.skip("no TrueType font on this computer to import")
    before = src.read_bytes()
    r = c.put("/api/fonts", params={"name": f"../../{src.name}"}, content=before)
    assert r.status_code == 200, r.text
    fam = r.json()["family"]
    assert fam == fonts.family(before)
    kept = fonts.folder() / src.name
    assert kept.exists() and kept.parent == fonts.folder() and src.read_bytes() == before
    assert [f["family"] for f in c.get("/api/fonts").json()["fonts"]] == [fam]
    assert c.get("/api/fonts/file", params={"family": fam}).content == before
    assert c.get("/api/fonts/file", params={"family": "Nope"}).status_code == 404

    sid = made["id"]
    pack = publish.title_thumbnail(sid, "In my font", "bold", "middle", font=fam)
    assert pack["thumb"]["font"] == fam and Path(pack["thumbnail"]).exists()
    narrate.save(sid, [{"start": 0, "end": 2, "text": "In my font"}])
    assert narrate.render(sid, captions=True, font=fam)["id"]
    with pytest.raises(ValueError):
        publish.title_thumbnail(sid, "x", "bold", "top", font="Bad,Name'")

    assert c.delete("/api/fonts", params={"family": fam}).json()["removed"] == 1
    assert c.get("/api/fonts").json()["fonts"] == [] and src.exists()


def test_fonts_from_a_zip_and_the_web(home, monkeypatch):
    import io
    import zipfile
    src = a_font()
    if not src:
        pytest.skip("no TrueType font on this computer to import")
    data, fam = src.read_bytes(), fonts.family(src.read_bytes())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"Pack/static/{src.name}", data)
        z.writestr("Pack/OFL.txt", "licence")
        z.writestr("Pack/broken.ttf", "not a font")
        z.writestr(f"__MACOSX/Pack/._{src.name}", "junk")
    c = TestClient(server.app)
    r = c.put("/api/fonts", params={"name": "Pack.zip"}, content=buf.getvalue())
    assert r.status_code == 200 and r.json()["families"] == [fam] and r.json()["skipped"] == ["broken.ttf"]
    assert [p.name for p in fonts.folder().iterdir()] == [src.name]  # nothing lands outside the font folder
    empty = io.BytesIO()
    with zipfile.ZipFile(empty, "w") as z:
        z.writestr("readme.txt", "hi")
    assert c.put("/api/fonts", params={"name": "no-fonts.zip"}, content=empty.getvalue()).status_code == 400
    fonts.remove(fam)

    asked = []

    def fake(url, limit):
        asked.append(url)
        if url.startswith(fonts.CSS):
            if "Bebas+Neue" not in url:
                raise ValueError("not found")
            return b"@font-face { src: url(https://evil.example/x.ttf); }\n@font-face { src: url(https://fonts.gstatic.com/s/b/v1/abc.ttf) format('truetype'); }"
        if url == "https://fonts.gstatic.com/s/b/v1/abc.ttf" or url == "https://site.example/dl/pack":
            return data if "gstatic" in url else buf.getvalue()
        return b"<html>a web page</html>"

    monkeypatch.setattr(fonts, "_get", fake)
    r = c.post("/api/fonts/web", json={"text": "  bebas   neue "})
    assert r.status_code == 200 and r.json()["family"] == fam and r.json()["source"] == "Google Fonts"
    assert not any("evil" in u for u in asked)  # only Google's own file host is followed
    fonts.remove(fam)
    assert c.post("/api/fonts/web", json={"text": "https://fonts.google.com/specimen/Bebas+Neue?query=x"}).status_code == 200
    fonts.remove(fam)
    r = c.post("/api/fonts/web", json={"text": "https://site.example/dl/pack"})  # a download link with no file name
    assert r.status_code == 200 and r.json()["source"] == "link" and r.json()["families"] == [fam]
    for bad in ("Nope Font", "https://site.example/page.html", "http://site.example/a.ttf", "", "x; rm"):
        assert c.post("/api/fonts/web", json={"text": bad}).status_code == 400, bad


def test_quit_and_restart(home, monkeypatch):
    import os
    from iss import jobs, lifecycle
    c = TestClient(server.app)
    assert c.get("/api/app").json()["can_stop"] is False  # not started as the app: nothing to stop
    assert c.post("/api/app/quit").status_code == 409

    class Fake:
        should_exit = False
    left = []
    fake = Fake()
    monkeypatch.setattr(lifecycle, "_server", fake)
    monkeypatch.setattr(lifecycle, "_finish", lambda: left.append(lifecycle._code))
    monkeypatch.setattr(lifecycle.time, "sleep", lambda s: None)
    import threading
    gate = threading.Event()
    job = jobs.submit("test", "A long task", lambda progress: (gate.wait(20), progress(1, 2, "x"), {})[2])
    assert c.get("/api/app").json() == {"can_stop": True, "started": lifecycle.started, "running_jobs": 1, "pid": os.getpid()}
    r = c.post("/api/app/restart").json()
    assert r == {"ok": True, "restart": True, "stopped_jobs": 1}
    gate.set()
    for _ in range(200):
        if left and jobs.get(job["id"])["status"] not in ("running", "queued"):
            break
        threading.Event().wait(0.05)
    assert fake.should_exit and left == [lifecycle.RESTART]
    assert jobs.get(job["id"])["status"] == "cancelled"
    assert c.post("/api/app/quit").json()["restart"] is False


def test_usage_meters(home):
    """Processor and memory in use, by the app and the whole computer, for the sidebar."""
    from fastapi.testclient import TestClient
    from iss import server, usage
    with TestClient(server.app) as client:
        r = client.get("/api/usage").json()
    u = r["usage"]
    assert "gpu" in r and u["pc"]["cores"] >= 1 and u["pc"]["ram_total"] > u["app"]["ram"] > 10_000_000
    assert 0 <= u["app"]["cpu"] <= 100 and 0 <= u["pc"]["cpu"] <= 100 and u["app"]["threads"] >= 1
    assert u["jobs"] == {"running": 0, "waiting": 0} and u["app"]["helpers"] == len(usage._procs) - 1
