"""Telling DJI devices apart: every one of them names its files DJI_0001."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from conftest import ff
from fastapi.testclient import TestClient

from iss import db, ingest, media, server


def test_names():
    assert media.dji_model("encoder: DJI OsmoAction3") == "DJI Osmo Action 3"
    assert media.dji_model("DJI Osmo Action 5 Pro") == "DJI Osmo Action 5 Pro"
    assert media.dji_model("OSMO_POCKET_3") == "DJI Osmo Pocket 3"
    assert media.dji_model("DJIMavic3") == "DJI Mavic 3" and media.dji_model("DJI L2D-20c") == "DJI Mavic 3"
    assert media.dji_model("DJI Mavic 3 Cine") == "DJI Mavic 3 Cine" and media.dji_model("MAVIC AIR 2") == "DJI Mavic Air 2"
    assert media.dji_model("DJIMini3Pro") == "DJI Mini 3 Pro" and media.dji_model("DJI AIR 2S") == "DJI Air 2S"
    assert media.dji_model("DJI FC3411") == "DJI Air 2S" and media.dji_model("DJI Avata 2") == "DJI Avata 2"
    assert media.dji_model("DJI") is None and media.dji_model("an action film") is None and media.dji_model("") is None
    for drone in ("DJI Mavic 3", "DJI drone", "DJI Mini 3 Pro", "DJI Air 2S", "DJI Avata", "DJI FC3582", "My drone"):
        assert media.is_drone(drone), drone
    for other in ("DJI Osmo Action 3", "DJI camera", "DJI Osmo Pocket 3", "Sony A7C", "Apple MacBook Air", "Google Pixel 10", None, ""):
        assert not media.is_drone(other), other


@pytest.fixture()
def dji_cards(cards, tmp_path):
    """An action camera's card (sound, no flight log) and a drone's (no sound)."""
    src = cards["dji"] / "DCIM" / "100MEDIA" / "DJI_0001.MP4"
    action = tmp_path / "ACTION" / "DCIM" / "DJI_001"
    drone = tmp_path / "DRONE" / "DCIM" / "100MEDIA"
    named = tmp_path / "NAMED" / "DCIM" / "DJI_001"
    for d in (action, drone, named):
        d.mkdir(parents=True)
    shutil.copy(src, action / "DJI_0001.MP4")                                            # talking to the camera
    ff(["-i", str(src), "-an", "-c:v", "copy", "-metadata", "title=a", str(action / "DJI_0002.MP4")])            # its timelapse: no sound
    ff(["-i", str(src), "-an", "-c:v", "copy", "-metadata", "title=b", str(drone / "DJI_0001.MP4")])
    ff(["-i", str(src), "-c", "copy", "-metadata", "comment=DJI OsmoAction3", str(named / "DJI_0001.MP4")])
    ff(["-i", str(src), "-an", "-c:v", "copy", "-metadata", "title=c", str(named / "DJI_0002.MP4")])
    return {"action": action, "drone": drone, "named": named}


def test_which_device(cards, dji_cards, home):
    # a flight log beside the file: a drone, model unknown
    with_log = media.inspect(cards["dji"] / "DCIM" / "100MEDIA" / "DJI_0001.MP4")
    assert with_log["camera"] == "DJI drone" and media.is_drone(with_log["camera"])
    # sound and no log: not a drone, and no longer called a Mavic 3
    a1 = media.inspect(dji_cards["action"] / "DJI_0001.MP4")
    assert a1["camera"] == "DJI camera" and not media.is_drone(a1["camera"])
    # alone, a silent DJI video looks like a drone's...
    a2 = media.inspect(dji_cards["action"] / "DJI_0002.MP4")
    assert a2["camera"] == "DJI drone"
    # ...but in a folder with a video that has sound it is the same camera's timelapse
    media.settle_dji([(dji_cards["action"] / "DJI_0001.MP4", a1), (dji_cards["action"] / "DJI_0002.MP4", a2)])
    assert a1["camera"] == a2["camera"] == "DJI camera"
    # a file that names its device settles the whole folder
    n1, n2 = media.inspect(dji_cards["named"] / "DJI_0001.MP4"), media.inspect(dji_cards["named"] / "DJI_0002.MP4")
    assert n1["camera"] == "DJI Osmo Action 3" and n2["camera"] == "DJI drone"
    media.settle_dji([(dji_cards["named"] / "DJI_0001.MP4", n1), (dji_cards["named"] / "DJI_0002.MP4", n2)])
    assert n2["camera"] == "DJI Osmo Action 3"
    # a drone's own card stays a drone
    d1 = media.inspect(dji_cards["drone"] / "DJI_0001.MP4")
    media.settle_dji([(dji_cards["drone"] / "DJI_0001.MP4", d1)])
    assert d1["camera"] == "DJI drone"


def test_index_correct_and_recheck(dji_cards, home, tmp_path):
    res = ingest.index_source(tmp_path)
    assert res["indexed"] == 5
    with db.session() as con:
        cams = {(Path(r["path"]).parent.parent.parent.name, r["src_name"]): r["camera"] for r in con.execute("SELECT * FROM clips")}
    assert cams == {("ACTION", "DJI_0001.MP4"): "DJI camera", ("ACTION", "DJI_0002.MP4"): "DJI camera",
                    ("DRONE", "DJI_0001.MP4"): "DJI drone",
                    ("NAMED", "DJI_0001.MP4"): "DJI Osmo Action 3", ("NAMED", "DJI_0002.MP4"): "DJI Osmo Action 3"}

    # as an older version left it: everything a Mavic 3
    with db.session() as con:
        con.execute("UPDATE clips SET camera='DJI Mavic 3'")
        one = con.execute("SELECT id FROM clips WHERE path LIKE '%ACTION%' AND src_name='DJI_0001.MP4'").fetchone()[0]
        lone = con.execute("SELECT id FROM clips WHERE path LIKE '%DRONE%'").fetchone()[0]
    c = TestClient(server.app)
    r = c.post(f"/api/clips/{one}/camera", json={"camera": "  DJI Osmo  Action 3 ", "folder": True})
    assert r.status_code == 200 and r.json() == {"camera": "DJI Osmo Action 3", "changed": 2, "drone": False}
    assert c.post(f"/api/clips/{one}/camera", json={"camera": " "}).status_code == 400
    assert c.post("/api/clips/99999/camera", json={"camera": "X camera"}).status_code == 404
    assert c.post(f"/api/clips/{lone}/camera", json={"camera": "DJI Mavic 3"}).json()["drone"] is True

    out = ingest.recheck_cameras()
    assert out["checked"] == 2 and out["unreachable"] == 0  # the three you named yourself are left alone
    assert out["changed"] == {"DJI Mavic 3 → DJI Osmo Action 3": 2}
    with db.session() as con:
        after = sorted(r["camera"] for r in con.execute("SELECT camera FROM clips"))
    assert after == ["DJI Mavic 3"] + ["DJI Osmo Action 3"] * 4



def test_damaged_jpeg_is_flagged(home, tmp_path):
    from iss import photo
    d = tmp_path / "card"
    d.mkdir()
    whole = d / "IMG_0001.JPG"
    ff(["-f", "lavfi", "-i", "testsrc2=s=1600x1200", "-frames:v", "1", "-q:v", "2", str(whole)])
    data = whole.read_bytes()
    (d / "IMG_0002.JPG").write_bytes(data[: len(data) * 2 // 3])          # stopped part-way through writing
    (d / "IMG_0003.JPG").write_bytes(data + b"\\x00\\x00ftypmp42 a motion clip a phone adds after the picture")
    assert not media.jpeg_cut_short(whole) and not media.jpeg_cut_short(d / "IMG_0003.JPG")
    assert media.jpeg_cut_short(d / "IMG_0002.JPG") and not media.jpeg_cut_short(d / "missing.jpg")
    res = ingest.index_source(d)
    for cid in res["clip_ids"]:
        photo.analyze_photo(cid)
    with db.session() as con:
        got = {r["src_name"]: r for r in db.rows(con.execute("SELECT * FROM clips"))}
    bad = got["IMG_0002.JPG"]
    assert bad["status"] == "analyzed" and bad["verdict"] == "reject" and bad["score"] <= 20
    assert bad["metrics"]["damaged"] is True and bad["reasons"][0] == photo.DAMAGED
    for ok in ("IMG_0001.JPG", "IMG_0003.JPG"):
        assert not got[ok]["metrics"].get("damaged") and photo.DAMAGED not in got[ok]["reasons"]


def test_shaky_clip_with_a_steady_moment(home, tmp_path):
    """Run-and-gun: the camera shakes on the way in, settles for a few seconds, and the take ends."""
    from conftest import make_clip
    from iss import analyze, config
    card = tmp_path / "card"
    still = str(tmp_path / "scene.png")
    ff(["-f", "lavfi", "-i", "testsrc2=s=960x540", "-frames:v", "1", still])
    shake = "crop=640:360:160+60*(random(1)-0.5)*lt(t\\,5):90+44*(random(2)-0.5)*lt(t\\,5)"
    make_clip(card / "C0001.MP4", still, shake, d=8)
    res = ingest.index_source(card)
    analyze.analyze_many(res["clip_ids"])
    with db.session() as con:
        c = db.row(con.execute("SELECT * FROM clips").fetchone())
    m = c["metrics"]
    assert m["steady"] < 60 <= m["best_steady"], m
    assert c["best_start"] >= 4.5 and c["best_end"] <= 8.01 and c["best_end"] - c["best_start"] >= 1.5, (c["best_start"], c["best_end"])
    assert c["verdict"] != "reject" and "Shaky overall, but steady in its best moment" in c["reasons"]
    strict = analyze.judge(m, c["duration"], "whole")
    assert strict[0] < c["score"] and any("shak" in r.lower() for r in strict[2])

    # a catalog scored under the old rule, without the newer measurement
    old = {k: v for k, v in m.items() if k != "best_steady"}
    with db.session() as con:
        con.execute("UPDATE clips SET metrics=?, score=?, verdict=?, reasons=?, user_verdict='reject'",
                    (db.dumps(old), strict[0], strict[1], db.dumps(strict[2])))
    out = analyze.rejudge()
    with db.session() as con:
        again = db.row(con.execute("SELECT * FROM clips").fetchone())
    assert out["clips"] == 1 and again["score"] > strict[0] and again["user_verdict"] == "reject"  # your call stays
    c2 = TestClient(server.app)
    assert c2.put("/api/config", json={"shake_rule": "sideways"}).status_code == 400
    assert c2.put("/api/config", json={"shake_rule": "whole"}).status_code == 200
    with db.session() as con:
        assert con.execute("SELECT score FROM clips").fetchone()[0] == strict[0]
    vids = c2.get("/api/clips/videos").json()
    assert len(vids) == 1 and vids[0]["shoot_name"] and vids[0]["final"] == "reject"
