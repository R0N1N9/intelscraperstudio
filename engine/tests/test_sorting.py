"""Photo EXIF, national parks, genres, the looks score and picking the best of a set."""
from __future__ import annotations

import os
import struct
import time
from pathlib import Path

import numpy as np
import pytest
from conftest import ff

from iss import db, media, places, sorting, story, vision

YOSEMITE = (37.7456, -119.5936)


def _rational(v: float) -> tuple[int, int]:
    return round(v * 10000), 10000


def exif_block(fields: dict, gps: tuple[float, float] | None, big: bool = False) -> bytes:
    """A minimal TIFF/EXIF structure like a camera writes."""
    e = ">" if big else "<"
    ifd0 = [(0x010F, 2, fields.get("make", "SONY")), (0x0110, 2, fields.get("model", "ILCE-7C"))]
    exif = [(0x9003, 2, fields.get("taken", "2026:07:04 18:30:05")), (0x829D, 5, [2.8]), (0x829A, 5, [1 / 250]),
            (0x8827, 3, [100]), (0x920A, 5, [35.0])]
    if "offset" in fields:
        exif.append((0x9011, 2, fields["offset"]))
    gpsd = []
    if gps:
        la, lo = gps

        def dms(v):
            v = abs(v)
            d, m = int(v), int(abs(v) * 60) % 60
            return [d, m, (v - d - m / 60) * 3600]
        gpsd = [(1, 2, "N" if la >= 0 else "S"), (2, 5, dms(la)), (3, 2, "E" if lo >= 0 else "W"), (4, 5, dms(lo))]

    def build(entries, base, links=()):
        n = len(entries) + len(links)
        head = struct.pack(e + "H", n)
        data_at = base + 2 + 12 * n + 4
        body, extra = b"", b""
        for tag, typ, val in entries:
            if typ == 2:
                raw = val.encode() + b"\0"
                count = len(raw)
            elif typ == 5:
                raw = b"".join(struct.pack(e + "II", *_rational(x)) for x in val)
                count = len(val)
            else:
                raw = b"".join(struct.pack(e + "H", x) for x in val)
                count = len(val)
            if len(raw) <= 4:
                body += struct.pack(e + "HHI", tag, typ, count) + raw.ljust(4, b"\0")
            else:
                body += struct.pack(e + "HHII", tag, typ, count, data_at + len(extra))
                extra += raw + (b"\0" if len(raw) % 2 else b"")
        for tag, at in links:
            body += struct.pack(e + "HHII", tag, 4, 1, at)
        return head + body + struct.pack(e + "I", 0) + extra

    # lay out IFD0, then the Exif IFD, then the GPS IFD
    probe = build(ifd0, 8, [(0x8769, 0)] + ([(0x8825, 0)] if gps else []))
    exif_at = 8 + len(probe)
    exif_b = build(exif, exif_at)
    gps_at = exif_at + len(exif_b)
    links = [(0x8769, exif_at)] + ([(0x8825, gps_at)] if gps else [])
    ifd0_b = build(ifd0, 8, links)
    assert len(ifd0_b) == len(probe)
    gps_b = build(gpsd, gps_at) if gps else b""
    return (b"MM" if big else b"II") + struct.pack(e + "HI", 42, 8) + ifd0_b + exif_b + gps_b


def with_exif(jpeg: Path, block: bytes) -> None:
    data = jpeg.read_bytes()
    app1 = b"Exif\0\0" + block
    jpeg.write_bytes(data[:2] + b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 + data[2:])


def test_exif_from_jpeg_both_byte_orders(tmp_path):
    for big in (False, True):
        f = tmp_path / f"DSC0{int(big)}.JPG"
        ff(["-f", "lavfi", "-i", "testsrc2=s=320x240", "-frames:v", "1", str(f)])
        with_exif(f, exif_block({"offset": "-07:00"}, YOSEMITE, big))
        x = media.read_exif(f)
        assert x["camera"] == "Sony A7C"
        assert x["recorded_at"] == "2026-07-04T18:30:05-07:00"
        assert abs(x["lat"] - YOSEMITE[0]) < 1e-4 and abs(x["lon"] - YOSEMITE[1]) < 1e-4
        assert x["meta"]["aperture"] == "f/2.8" and x["meta"]["shutter"] == "1/250" and x["meta"]["iso"] == 100
        info = media.inspect(f)
        assert info["camera"] == "Sony A7C" and info["lat"] == x["lat"] and info["recorded_at"].startswith("2026-07-04")
    # no offset: the camera's clock time is kept as local time; no GPS: no position
    f = tmp_path / "IMG.JPG"
    ff(["-f", "lavfi", "-i", "testsrc2=s=320x240", "-frames:v", "1", str(f)])
    with_exif(f, exif_block({"make": "Canon", "model": "EOS R5"}, None))
    x = media.read_exif(f)
    assert x["recorded_at"] == "2026-07-04T18:30:05" and "lat" not in x and x["camera"] == "Canon EOS R5"
    assert media.read_exif(tmp_path / "nope.jpg") == {}
    (tmp_path / "junk.jpg").write_bytes(b"\xff\xd8\xff\xe1\x00\x10Exif\0\0IIjunk")
    assert media.read_exif(tmp_path / "junk.jpg") == {}  # broken EXIF is ignored, not an error


def test_park_lookup():
    assert places.find(*YOSEMITE)["name"] == "Yosemite National Park"
    assert places.find(36.0617, -112.1077)["name"] == "Grand Canyon National Park"
    assert places.find(62.5, -152.0)["name"] == "Denali National Park"  # the preserve counts as the park
    assert places.find(37.9958, -123.0236)["kind"] == "seashore"         # Point Reyes
    assert places.find(37.7897, -122.4000) is None                       # downtown San Francisco
    assert places.find(None, None) is None
    names = places.names()
    assert sum(u["kind"] == "park" for u in names) == 63


@pytest.fixture()
def trip(home, tmp_path):
    """A day in Yosemite: a drone clip with GPS, an A7C without GPS, a burst, a recomposed shot, a later photo."""
    d = tmp_path / "SSD"
    (d / "DCIM").mkdir(parents=True)
    src = "testsrc2=s=1600x1200"
    shots = {
        "DSC0001.JPG": ("null", "2026-07-04T17:00:00"),
        "DSC0002.JPG": ("eq=brightness=0.02", "2026-07-04T17:00:02"),     # burst of 0001
        "DSC0003.JPG": ("gblur=sigma=3", "2026-07-04T17:00:04"),           # softer burst frame
        "DSC0004.JPG": ("hflip,vflip", "2026-07-04T17:03:00"),            # different shot
        "DSC0005.JPG": ("negate", "2026-07-04T21:00:00"),                 # hours later: no position to borrow
    }
    for name, (vf, when) in shots.items():
        f = d / "DCIM" / name
        ff(["-f", "lavfi", "-i", src, "-vf", vf, "-frames:v", "1", "-q:v", "2", str(f)])
        with_exif(f, exif_block({"taken": when.replace("-", ":").replace("T", " "), "offset": "-07:00"}, None))
    drone = d / "DCIM" / "DJI_0001.JPG"
    ff(["-f", "lavfi", "-i", src, "-vf", "transpose=1,scale=1600:1200", "-frames:v", "1", "-q:v", "2", str(drone)])
    with_exif(drone, exif_block({"make": "DJI", "model": "L2D-20c", "taken": "2026:07:04 17:20:00", "offset": "-07:00"}, YOSEMITE))
    res = story.drive_pipeline(d, stories=False)
    assert res["indexed"] == 6
    with db.session() as con:
        return {c["src_name"]: c for c in db.rows(con.execute("SELECT * FROM clips"))}


def test_sorting_without_the_image_model(trip, monkeypatch):
    c = trip
    assert c["DJI_0001.JPG"]["camera"] == "DJI Mavic 3" and c["DSC0001.JPG"]["camera"] == "Sony A7C"
    # places: the drone photo from its own GPS, the A7C photos borrowed from it, the late one left alone
    assert c["DJI_0001.JPG"]["place"] == "Yosemite National Park" and c["DJI_0001.JPG"]["place_from"] == "gps"
    assert c["DSC0001.JPG"]["place"] == "Yosemite National Park" and c["DSC0001.JPG"]["place_from"] == "near:DJI_0001.JPG"
    assert c["DSC0005.JPG"]["place"] is None
    # genre: only the drone is known without the model
    assert c["DJI_0001.JPG"]["genre"] == "aerial" and c["DSC0001.JPG"]["genre"] is None
    # the burst is one set with the sharpest, best-lit frame picked
    burst = [c[f"DSC000{i}.JPG"] for i in (1, 2, 3)]
    assert len({b["set_id"] for b in burst}) == 1 and burst[0]["set_id"] is not None
    pick = next(b for b in burst if b["set_id"] == b["id"])
    assert pick["src_name"] != "DSC0003.JPG" and pick["reasons"][0] == "Best of 3 similar shots"
    assert all(b["similar_to"] == pick["id"] and b["verdict"] != "keep" for b in burst if b is not pick)
    assert c["DSC0004.JPG"]["set_id"] is None
    # running again changes nothing
    sid = pick["shoot_id"]
    sorting.sort_shoot(sid)
    with db.session() as con:
        again = {r["src_name"]: r for r in db.rows(con.execute("SELECT * FROM clips"))}
    for k in c:
        assert (again[k]["set_id"], again[k]["verdict"], again[k]["reasons"], again[k]["place"]) == \
               (c[k]["set_id"], c[k]["verdict"], c[k]["reasons"], c[k]["place"])


def test_sorting_with_the_image_model(trip, monkeypatch):
    """The model's output is stood in for: genre by nearest description, looks breaking a tie, recomposed shots joined."""
    c = trip
    names = list(sorting.GENRES)
    basis = {g: np.eye(len(names) + 4, dtype=np.float32)[i] for i, g in enumerate(names)}
    vec = {c["DSC0001.JPG"]["id"]: basis["landscape"], c["DSC0002.JPG"]["id"]: basis["landscape"],
           c["DSC0003.JPG"]["id"]: basis["landscape"], c["DSC0005.JPG"]["id"]: basis["wildlife"],
           c["DJI_0001.JPG"]["id"]: basis["landscape"]}
    # DSC0004 is the same view as the burst, recomposed: very close to it
    v4 = basis["landscape"] * 0.95 + np.eye(len(names) + 4, dtype=np.float32)[-1] * 0.31
    vec[c["DSC0004.JPG"]["id"]] = v4 / np.linalg.norm(v4)
    monkeypatch.setattr(vision, "ready", lambda: True)
    monkeypatch.setattr(vision, "embeddings", lambda clips: {k: v for k, v in vec.items() if k in {x["id"] for x in clips}})
    monkeypatch.setattr(sorting, "_genre_vectors", lambda: basis)
    monkeypatch.setattr(sorting, "looks", lambda v: 95.0 if v is vec[c["DSC0004.JPG"]["id"]] else 40.0)
    monkeypatch.setattr(sorting, "people", lambda v: 0.1)
    monkeypatch.setattr(sorting, "interest", lambda v: 50.0)
    r = sorting.sort_shoot(c["DSC0001.JPG"]["shoot_id"])
    assert r["genres"] and r["sets"] == 1
    with db.session() as con:
        s = {x["src_name"]: x for x in db.rows(con.execute("SELECT * FROM clips"))}
    assert s["DSC0001.JPG"]["genre"] == "landscape" and s["DSC0005.JPG"]["genre"] == "wildlife"
    assert s["DJI_0001.JPG"]["genre"] == "aerial"  # drone photos are aerial whatever they show
    group = [s[f"DSC000{i}.JPG"] for i in (1, 2, 3, 4)]
    assert len({g["set_id"] for g in group}) == 1
    assert s["DSC0004.JPG"]["set_id"] == s["DSC0004.JPG"]["id"]  # equally sharp, but it looks better
    assert "looks better" in s["DSC0001.JPG"]["reasons"][0]


def test_photo_library_api(trip):
    from fastapi.testclient import TestClient
    from iss import server
    c = trip
    with TestClient(server.app) as client:
        allp = client.get("/api/photos").json()
        assert allp["total"] == 6 and all("genre_final" in p and "pick" in p for p in allp["photos"])
        parks = client.get("/api/photos", params={"place": "any-park"}).json()
        assert {p["src_name"] for p in parks["photos"]} == {f"DSC000{i}.JPG" for i in (1, 2, 3, 4)} | {"DJI_0001.JPG"}
        assert client.get("/api/photos", params={"place": "Zion National Park"}).json()["total"] == 0
        picks = client.get("/api/photos", params={"picks": True}).json()
        assert picks["total"] == 4  # the burst of three counts once
        assert client.get("/api/photos", params={"genre": "aerial"}).json()["total"] == 1
        summ = client.get("/api/photos/summary").json()
        assert summ["places"][0] == {"name": "Yosemite National Park", "kind": "park", "count": 5, "estimated": 4}
        assert summ["genres"]["aerial"] == 1 and summ["genres"]["unsorted"] == 5 and summ["with_gps"] == 1
        pid = c["DSC0004.JPG"]["id"]
        assert client.put(f"/api/photos/{pid}/genre", json={"genre": "street"}).json()["ok"]
        assert client.get("/api/photos", params={"genre": "street"}).json()["photos"][0]["id"] == pid
        assert client.put(f"/api/photos/{pid}/genre", json={"genre": "selfies"}).status_code == 400
        client.put(f"/api/photos/{pid}/genre", json={"genre": None})
        assert client.get("/api/photos", params={"genre": "street"}).json()["total"] == 0
        j = client.post("/api/photos/sort").json()
        assert j["kind"] == "sort"
        for _ in range(200):
            j = client.get(f"/api/jobs/{j['id']}").json()
            if j["status"] in ("done", "error"):
                break
            time.sleep(0.1)
        assert j["status"] == "done" and j["result"]["photos"] == 6 and j["result"]["in_parks"] == 5, j


def test_people_time_range_standouts_and_set_export(trip, monkeypatch, tmp_path):
    """People are found whatever the genre, photos can be narrowed to a stretch of time and ranked, and a selection
    is exported into one folder with a list for another tool to read."""
    import csv
    from fastapi.testclient import TestClient
    from iss import config, jobs, server
    c = trip
    names = list(sorting.GENRES)
    basis = {g: np.eye(len(names) + 8, dtype=np.float32)[i] for i, g in enumerate(names)}
    order = ["DSC0001.JPG", "DSC0002.JPG", "DSC0003.JPG", "DSC0004.JPG", "DSC0005.JPG", "DJI_0001.JPG"]
    vec = {}
    for i, n in enumerate(order):  # every photo its own picture, so no sets but the burst the frames themselves show
        v = basis["street" if n == "DSC0004.JPG" else "landscape"] * 0.8 + np.eye(len(names) + 8, dtype=np.float32)[len(names) + i] * 0.6
        vec[c[n]["id"]] = v / np.linalg.norm(v)
    who = {c["DSC0004.JPG"]["id"]: 0.7, c["DSC0005.JPG"]["id"]: 0.97}   # a street scene with people, and a picture of a person
    rate = {c[n]["id"]: x for n, x in zip(order, (30, 35, 20, 60, 90, 50))}
    by_vec = lambda table, default: (lambda v: next((table[k] for k, x in vec.items() if x is v and k in table), default))  # noqa: E731
    monkeypatch.setattr(vision, "ready", lambda: True)
    monkeypatch.setattr(vision, "embeddings", lambda clips: {k: v for k, v in vec.items() if k in {x["id"] for x in clips}})
    monkeypatch.setattr(sorting, "_genre_vectors", lambda: basis)
    monkeypatch.setattr(sorting, "looks", lambda v: 60.0)
    monkeypatch.setattr(sorting, "people", by_vec(who, 0.05))
    monkeypatch.setattr(sorting, "interest", by_vec(rate, 50))
    config.save({"photos_root": str(tmp_path / "Out"), "sorted": sorting.VERSION})
    sorting.sort_shoot(c["DSC0001.JPG"]["shoot_id"])
    before = {n: Path(x["path"]).read_bytes() for n, x in c.items()}

    def wait(job):
        for _ in range(600):
            j = jobs.get(job["id"])
            if j["status"] in jobs.FINISHED:
                return j
            time.sleep(0.1)

    with TestClient(server.app) as client:
        ps = {p["src_name"]: p for p in client.get("/api/photos").json()["photos"]}
        assert ps["DSC0005.JPG"]["genre_final"] == "portrait"       # mostly a person: a portrait, whatever else it looked like
        assert ps["DSC0004.JPG"]["genre_final"] == "street"         # a street scene stays one, and still counts as people
        assert ps["DJI_0001.JPG"]["genre_final"] == "aerial"
        with_people = client.get("/api/photos", params={"people": True}).json()
        assert {p["src_name"] for p in with_people["photos"]} == {"DSC0004.JPG", "DSC0005.JPG"}
        assert client.get("/api/photos/summary").json()["people"] == 2

        times = client.get("/api/photos/times").json()["times"]
        assert len(times) == 6 and times == sorted(times) and times[-1] - times[0] == 4 * 3600
        iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))  # noqa: E731  the way a browser writes it
        early = client.get("/api/photos", params={"since": iso(times[0]), "until": iso(times[0] + 600)}).json()
        assert {p["src_name"] for p in early["photos"]} == {"DSC0001.JPG", "DSC0002.JPG", "DSC0003.JPG", "DSC0004.JPG"}
        assert client.get("/api/photos", params={"since": iso(times[-1])}).json()["total"] == 1
        assert client.get("/api/photos/summary", params={"until": iso(times[0] + 600)}).json()["total"] == 4
        assert client.get("/api/photos", params={"since": "soon"}).status_code == 400

        ranked = client.get("/api/photos", params={"sort": "interest"}).json()["photos"]
        assert ranked[0]["src_name"] == "DSC0005.JPG" and ranked[0]["metrics"]["interest"] == 90
        top = client.get("/api/photos", params={"sort": "standout"}).json()["photos"]
        assert top[0]["standout"] >= top[1]["standout"] >= top[-1]["standout"]
        assert client.get("/api/photos", params={"sort": "luck"}).status_code == 400

        assert client.post("/api/photos/export-set", json={"which": "favourites"}).status_code == 400
        assert client.post("/api/photos/export-set", json={"which": "all", "genre": "food"}).status_code == 400
        j = wait(client.post("/api/photos/export-set", json={"which": "picks", "size": "small"}).json())
        assert j["status"] == "done" and not j["result"]["errors"], j
        out = Path(j["result"]["folder"])
        assert out.parent == tmp_path / "Out" / "Sets" and (out / "manifest.json").exists() and (out / "About these files.txt").exists()
        with open(out / "manifest.csv", encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
        picks = client.get("/api/photos", params={"picks": True}).json()["photos"]
        assert len(rows) == j["result"]["exported"] == len([p for p in picks if p["final"] != "reject"]) < 6
        assert all((out / r["file"]).exists() and int(r["width"]) <= 1280 and r["standout"] for r in rows)
        person = next(r for r in rows if r["original_name"] == "DSC0005.JPG")
        assert person["genre"] == "portrait" and float(person["people"]) == 0.97 and person["original_path"] == c["DSC0005.JPG"]["path"]

        j = wait(client.post("/api/photos/export-set", json={"which": "top", "top": 2, "size": "small", "people": True}).json())
        assert j["status"] == "done" and j["result"]["exported"] == 2 and "with people" in Path(j["result"]["folder"]).name
        j = wait(client.post("/api/photos/export-set", json={"which": "all", "until": iso(times[0] + 600)}).json())
        assert j["result"]["exported"] == 4
    assert {n: Path(x["path"]).read_bytes() for n, x in c.items()} == before   # the originals were only read


@pytest.mark.skipif(not os.environ.get("ISS_TEST_CLIP"), reason="set ISS_TEST_CLIP to a folder with the CLIP model files")
def test_real_model_genre_and_looks(tmp_path, monkeypatch):
    """With the real model: a blurred, dark copy of a picture looks worse than the picture."""
    monkeypatch.setattr(vision, "model_dir", lambda: Path(os.environ["ISS_TEST_CLIP"]))
    vision._models.cache_clear()
    f = tmp_path / "a.jpg"
    ff(["-f", "lavfi", "-i", "testsrc2=s=640x480", "-frames:v", "1", str(f)])
    g = tmp_path / "b.jpg"
    ff(["-i", str(f), "-vf", "gblur=sigma=8,eq=brightness=-0.35", str(g)])
    a, b = vision.embed_image(f), vision.embed_image(g)
    assert sorting.looks_raw(a) > sorting.looks_raw(b)
    genre, conf, probs = sorting.classify(a)
    assert set(probs) == set(sorting.GENRES) and 0 < conf <= 1
