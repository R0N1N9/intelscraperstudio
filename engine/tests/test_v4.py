"""The look of a cut: photo cards on white, a shot's own fades to black or white, the size of the title, and the
small rules of a hand edit."""
import json
import subprocess

import numpy as np
import pytest

from iss import config, db, story
from tests.conftest import ff, make_clip


def _frame(path, at: float, w: int = 64, h: int = 36) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{at:.3f}", "-i", str(path), "-frames:v", "1", "-vf", f"scale={w}:{h}",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(h, w).astype(float)


@pytest.fixture()
def shots(home, tmp_path):
    clip = tmp_path / "film.mp4"
    make_clip(clip, "color=c=0x204080:s=640x360:r=30:d=6", d=6)       # a dark blue picture
    pic = tmp_path / "pic.jpg"
    ff(["-f", "lavfi", "-i", "color=c=0x802020:s=600x800", "-frames:v", "1", str(pic)])     # a dark red upright photo
    v = lambda **kw: {"clip_id": 1, "name": "film.mp4", "kind": "video", "path": str(clip), "start": 0.0, "length": 2.0, "log": False, **kw}  # noqa: E731
    p = lambda **kw: {"clip_id": 2, "name": "pic.jpg", "kind": "photo", "path": str(pic), "start": 0.0, "length": 0.5, "log": False, **kw}  # noqa: E731
    return v, p


def _plan(segs, **render):
    return {"scenes": [{"label": "A", "segments": segs}], "track": None, "tracks": [],
            "render": {"aspect": "16:9", "camera_sound": True, **render}}


def test_a_photo_among_film_is_a_card_on_white(shots, tmp_path):
    v, p = shots
    assert config.load()["photo_style"] == "card"
    plan = _plan([v(), p(), p(), v()])
    assert story.photo_style_of(plan) == "card" and story.photo_style_of(_plan([p(), p()])) is None
    assert story.photo_style_of(_plan([v(), p()], photo_style="full")) == "full"
    fades = story.shot_fades([v(), p(), p(), v()], [0, 0, 0, 0], "card")
    assert fades[0][1:] == (0.35, ("black", "white")) and fades[1][:2] == (0, 0) and fades[2][:2] == (0, 0)
    assert fades[3][0] == 0.35 and fades[3][2][0] == "white"
    out = tmp_path / "card.mp4"
    total, n, skipped = story._cut(plan, out)
    assert n == 4 and not skipped and abs(total - 5.0) < 1e-6
    card = _frame(out, 2.25)
    assert card[2, 2] > 225 and card[-3, -3] > 225 and card[18, 2] > 225       # white all round it
    assert card[18, 32] < 120                                                  # the photo in the middle, whole
    width = np.count_nonzero(card[18] < 200) / 64
    height = np.count_nonzero(card[:, 32] < 200) / 36
    assert height <= 0.66 and width <= 0.58 and height > 0.5                   # inside 56% by 62% of the frame, not filling it
    assert _frame(out, 1.97).mean() > 190 and _frame(out, 1.0).mean() < 90     # the film before it fades to white
    assert _frame(out, 3.03).mean() > 190 and _frame(out, 4.0).mean() < 90     # and the film after comes back from it
    assert abs(_frame(out, 2.05) - _frame(out, 2.45)).max() < 6               # no zoom or pan on the card

    full = tmp_path / "full.mp4"
    story._cut(_plan([v(), p(), v()], photo_style="full"), full)
    filled = _frame(full, 2.25)
    assert filled.max() < 140 and filled[2, 2] < 140 and filled[18, 2] < 140   # the photo fills the frame: no white, no bars


def test_a_shot_fades_to_black_or_white_when_asked(shots, tmp_path):
    v, p = shots
    segs = [v(dip=1.0, tone="white"), v(rise=0.5, dip=1.9), v()]
    fades = story.shot_fades(segs, [0, 0, 0], None, hard=True)
    assert fades[0] == (0.6, 1.0, ("white", "white")) and fades[1] == (0.5, 1.5, ("black", "black")) and fades[2] == (0, 0.9, ("black", "black"))
    assert story.shot_fades([v(), v()], [0, 1], None)[0][1] == story.SCENE_FADE and story.shot_fades([v(), v()], [0, 1], None, hard=True)[0][1] == 0
    assert story.shot_fades([v(), v(dip=5.0)], [0, 0], None)[1][1] == 1.8             # at most nine tenths of the shot
    out = tmp_path / "dips.mp4"
    story._cut({**_plan(segs), "style": "trip"}, out)
    assert _frame(out, 1.95).mean() > 200          # dipped to white
    assert _frame(out, 3.95).mean() < 25           # dipped to black
    assert _frame(out, 4.05).mean() > 40           # and the next shot cuts in hard


def test_shutter_sounds_are_thinned_only_under_a_third_of_a_second():
    assert story.CLICK_GAP == 0.3 and story.MAX_SEGMENTS == 400
    p, v = {"kind": "photo"}, {"kind": "video"}
    # half a beat at 92 BPM is 0.326 s, ten frames: every photo of such a run clicks
    assert story.click_times([30, 10, 10, 10, 30], [v, p, p, p, v]) == [1.0, 1.3333, 1.6667]
    # six frames apart (0.2 s) is a rattle: every other one
    assert story.click_times([6, 6, 6, 6], [p, p, p, p]) == [0.0, 0.4]
    assert story.click_times([10, 10], [p, {"kind": "photo", "skipped": "x"}]) == [0.0]


def test_the_title_is_large_fits_the_width_and_is_in_capitals(home):
    assert config.load()["title_size"] == "huge" and config.load()["title_caps"] is True
    assert story.title_px("HAWAIʻI", 1920, 1080) == round(0.86 * 1920 / (0.75 * 7))   # huge would be 335: held to 86% of the width
    assert story.title_px("HI", 1920, 1080) == 335 and story.title_px("HI", 1920, 1080, size="normal") == 113
    assert story.title_px("HI", 1920, 1080, size="big") == 184
    assert story.title_px("A WEEK ON THE BIG ISLAND", 1920, 1080) == round(0.86 * 1920 / (0.75 * 24))
    ass = story._words_ass([{"text": "Hawaiʻi", "role": "title", "place": "center", "at": 0.0, "hold": 4.0},
                            {"text": "Hilo · March 1", "role": "stamp", "place": "corner", "at": 0.0, "hold": 3.0}], 1920, 1080, 5.0)
    px = story.title_px("HAWAIʻI", 1920, 1080)
    assert "HAWAIʻI" in ass and "Hilo · March 1" in ass and "Style: title,Arial Black," in ass
    assert f"\\fs{px}\\bord1\\shad{round(px * 0.035)}\\blur{round(px * 0.03)}" in ass
    config.save({"title_caps": False, "title_size": "normal", "title_font": "Georgia"})
    ass = story._words_ass([{"text": "Hawaiʻi", "role": "title", "place": "center", "at": 0.0, "hold": 4.0}], 1920, 1080, 5.0)
    assert "Hawaiʻi" in ass and "\\fs113\\" in ass and "Style: title,Georgia," in ass


def test_a_hand_edit_keeps_dips_short_photos_and_says_when_credits_go(shots, home, tmp_path):
    v, p = shots
    with db.session() as con:
        con.execute("INSERT INTO shoots(id, name, started_at) VALUES (1, 'S', '2025-03-01T10:00:00+00:00')")
        for cid, s in ((1, v()), (2, p())):
            con.execute("INSERT INTO clips(id, shoot_id, hash, src_name, path, kind, duration, width, height, recorded_at, status, score, verdict, "
                        "best_start, best_end, metrics, meta) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (cid, 1, f"h{cid}", s["name"], s["path"], s["kind"], 6.0 if cid == 1 else None, 640, 360, f"2025-03-01T10:0{cid}:00+00:00",
                         "analyzed", 70, "keep", 0.0 if cid == 1 else None, 6.0 if cid == 1 else None, json.dumps({}), json.dumps({})))
    edit = {"segments": [{"clip_id": 1, "start": 0, "length": 2, "dip": 0.8, "tone": "white"},
                         {"clip_id": 2, "length": 0.01},
                         {"clip_id": 1, "start": 2, "length": 2, "rise": 0.4, "tone": "purple",
                          "words": [{"text": "Mine\nall mine", "role": "credits"}]}]}
    plan = story.plan_from_edit(None, edit)
    a, b, c = [s for sc in plan["scenes"] for s in sc["segments"]]
    assert (a["dip"], a["tone"]) == (0.8, "white") and c["rise"] == 0.4 and "tone" not in c and "dip" not in b
    assert abs(b["length"] - 1 / 30) < 1e-3                                    # a photo may be as short as one frame
    assert not c.get("words") and any(n.startswith("Credits set by hand were taken off: turn on") for n in plan["notes"])
    plan = story.plan_from_edit(None, {**edit, "style": "trip"})              # a trip vlog closes on its credits unless told not to
    last = [s for sc in plan["scenes"] for s in sc["segments"]][-1]
    assert plan["style"] == "trip" and any(w["role"] == "credits" for w in last["words"])
    assert any("written afresh over the last shot" in n for n in plan["notes"])
    plan = story.plan_from_edit(None, {**edit, "style": "trip", "outro": False})
    assert not [s for sc in plan["scenes"] for s in sc["segments"]][-1].get("words")
    with pytest.raises(ValueError, match="at most 400"):
        story.plan_from_edit(None, {"segments": [{"clip_id": 1, "start": 0, "length": 1}] * 401})


def _moving(dur, parts, rate=20):
    """A clip whose camera moves as `parts` says: [(seconds, x, y)], measured `rate` times a second."""
    pts = [[x, y] for secs, x, y in parts for _ in range(int(secs * rate))]
    return {"kind": "video", "duration": dur, "metrics": {"moves": pts}, "best_start": 0.0, "best_end": dur}


def test_cuts_are_matched_on_the_cameras_move():
    still = _moving(8, [(8, 0.0, 0.0)])
    pans = _moving(8, [(4, 0.0, 0.0), (4, 0.2, 0.0)])                      # holds, then pans right
    late = _moving(8, [(3, -0.2, 0.0), (2, 0.0, 0.3), (3, 0.2, 0.01)])     # pans left, tilts down, pans right from 5 s
    shaky = _moving(8, [(0.1, 0.2, 0.0), (0.1, -0.2, 0.0)] * 40)           # a long lens held by hand
    drift = _moving(8, [(8, 0.2, 0.0)], rate=3)                            # measured too coarsely to see shake
    assert story.move_at(still, 1, 1.5) is None and story.move_at(pans, 1, 1.5) is None and story.move_at(pans, 5, 5.5) == "right"
    assert [story.move_at(late, t, t + 0.5) for t in (1, 3.5, 6)] == ["left", "down", "right"]
    assert story.move_at(_moving(8, [(8, 0.0, -0.1)]), 2, 2.5) == "up"
    assert story.move_at(shaky, 2, 2.5) is None and story.move_at(drift, 2, 2.5) == "right"
    assert story.move_at({"kind": "video", "duration": 8, "metrics": {}}, 1, 2) is None

    clips = {1: pans, 2: late, 3: still}
    seg = lambda cid, start, length=2.0, **kw: {"clip_id": cid, "kind": "video", "start": start, "length": length, **kw}  # noqa: E731
    segs, notes = [seg(1, 5.0), seg(2, 0.5), seg(3, 1.0), seg(2, 1.0)], []
    assert story.match_cuts(segs, clips, notes=notes) == 1
    assert segs[1]["start"] == 5.0 and segs[1]["length"] == 2.0 and segs[1]["move"] == "right"     # slid to where it pans the same way
    assert segs[3]["start"] == 1.0                                        # after a still shot nothing is matched or moved
    assert notes == ["1 cut matches on the camera's move (a pan into a pan the same way); 1 in-point was moved to get there"]
    segs = [seg(1, 5.0), seg(2, 0.5, pin=True)]
    assert story.match_cuts(segs, clips) == 0 and segs[1]["start"] == 0.5     # a pinned shot stays where it was put
    segs = [seg(1, 5.0), seg(2, 0.5)]
    assert story.match_cuts(segs, clips, slide=1.5) == 0 and segs[1]["start"] == 0.5      # too far to slide a hand-set in-point
    segs = [seg(1, 5.0), seg(2, 4.0)]
    assert story.match_cuts(segs, clips, slide=1.5) == 1 and segs[1]["start"] == 5.0
    segs = [seg(1, 5.0), seg(2, 0.5)]
    assert story.match_cuts(segs, clips, ok=lambda s, t: t >= 5.5) == 1 and segs[1]["start"] == 5.5
    segs = [seg(1, 5.0, speed=0.5, length=4.0), seg(2, 6.0)]              # a slowed shot ends where its footage ends
    assert story.match_cuts(segs, clips) == 1 and segs[1]["start"] == 6.0
    for s in ([seg(1, 5.0), {**seg(2, 0.5), "kind": "photo"}], [seg(1, 5.0), seg(1, 0.5)]):
        assert story.match_cuts(s, clips) == 0


def test_old_clips_get_their_camera_moves_measured_once(home, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from iss import analyze, jobs, server
    clip = tmp_path / "pan.mp4"
    make_clip(clip, "testsrc2=s=320x180:r=30:d=3", d=3)
    with db.session() as con:
        con.execute("INSERT INTO shoots(id, name) VALUES (1, 'S')")
        for cid in (1, 2):
            con.execute("INSERT INTO clips(id, shoot_id, hash, src_name, path, kind, duration, width, height, status, metrics) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (cid, 1, f"h{cid}", f"c{cid}.mp4", str(clip), "video", 3.0, 320, 180, "analyzed", json.dumps({"focus": 50})))
    assert analyze.moves_waiting() == 2 and config.load()["moves_v"] == 0
    assert analyze.measure_moves(ids=[2]) == {"measured": 1, "not_read": 0} and analyze.moves_waiting() == 1
    import time
    t0 = time.time() - 1
    with TestClient(server.app) as client:        # starting the app measures the rest, once
        for _ in range(200):
            mine = [j for j in client.get("/api/jobs").json() if j["title"] == "Measuring camera moves (once, so cuts can match)"
                    and j["started"] >= t0]     # not one an earlier test in the same run left in the list
            if mine and mine[0]["status"] in jobs.FINISHED:
                break
            time.sleep(0.1)
        assert mine[0]["status"] == "done" and mine[0]["result"] == {"measured": 1, "not_read": 0}
    assert analyze.moves_waiting() == 0 and config.load()["moves_v"] == 1
    with db.session() as con:
        m = db.row(con.execute("SELECT metrics FROM clips WHERE id=1").fetchone())["metrics"]
    assert m["focus"] == 50 and len(m["moves"]) > 10
