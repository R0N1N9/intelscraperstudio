"""Trip vlog, third round: drone shots that orbit or hold still and never yaw, dronies that start once the drone is
pulling away, slow motion only from 60 frames a second, photos that pause, a quieter title, and a filter for
footage that can be slowed."""
import json

import cv2
import numpy as np

from iss import config, db, drone, find, resolve, shape, story, trip
from tests.test_trip import ENERGY, NAMES, journey  # noqa: F401  the made-up trip

RNG = np.random.default_rng(2)


def _texture(h: int, w: int) -> np.ndarray:
    t = cv2.GaussianBlur(RNG.integers(0, 255, (h, w)).astype(np.float32), (0, 0), 2.5)
    return ((t - t.min()) / (t.max() - t.min()) * 255).astype(np.uint8)


TEX = _texture(108, 2000)


def moving(shift, n: int = 33) -> np.ndarray:
    """Frames whose top, middle and bottom thirds each slide sideways by shift(frame, band) pixels."""
    out = []
    for i in range(n):
        f = np.zeros((108, 192), np.uint8)
        for b in range(3):
            x = 800 + int(round(shift(i, b)))
            f[b * 36:(b + 1) * 36] = TEX[b * 36:(b + 1) * 36, x:x + 192]
        out.append(f)
    return np.stack(out)


def test_a_yaw_is_told_from_an_orbit_by_parallax():
    assert set(drone.classify(moving(lambda i, b: 3 * i))) == {"Y"}                   # the whole picture slides together: the drone turns
    assert set(drone.classify(moving(lambda i, b: (3, 0, -3)[b] * i))) == {"O"}       # top and bottom go opposite ways: it circles
    assert set(drone.classify(moving(lambda i, b: (1, 2, 5)[b] * i))) == {"O"}        # the ground passes faster than the far hills: a truck
    assert set(drone.classify(moving(lambda i, b: 0))) == {"S"}                       # a hover
    jolts = RNG.integers(-9, 9, 40)
    assert set(drone.classify(moving(lambda i, b: jolts[i]))) == {"J"}
    tall = _texture(600, 192)
    assert set(drone.classify(np.stack([tall[100 + 2 * i:208 + 2 * i] for i in range(33)]))) == {"V"}      # a rise
    assert len(drone.classify(moving(lambda i, b: 3 * i))) == 4                       # a letter a second
    # a mixed clip: two seconds of hover, then two of yaw
    assert drone.classify(moving(lambda i, b: 0 if i < 16 else 3 * (i - 16))) == "SSYY"
    # a sky over the ground is a horizon; a frame that is ground all over looks straight down
    sky = moving(lambda i, b: 0).copy()
    sky[:, :36] = 235
    assert drone.top_down(moving(lambda i, b: 0)) and not drone.top_down(sky)


def test_a_stretch_of_a_drone_clip_is_chosen_without_yaw_or_jerk():
    m = "YYSSOOOOVVJ"
    assert drone.clean_runs(m) == [(2, 10)] and drone.room(m, 11.0) == 8.0 and drone.room(m, 11.0, after=5.0) == 5.0
    assert drone.ok(m, 2.0, 8.0) and not drone.ok(m, 1.5, 2.0) and not drone.ok(m, 8.0, 2.5) and drone.ok(None, 0.0, 9.0)
    assert drone.pick(m, 11.0, 3.0, want=0.0) == 3.0            # the earliest stretch that is all orbit and hover
    assert drone.pick(m, 11.0, 2.0, want=9.0) == 6.0            # the orbit before a rise, and never the jerk after it
    assert drone.pick("YVVVVJ", 6.0, 2.0, want=5.0) == 3.0      # a smooth rise is used when that is all there is
    assert drone.pick("YYSYY", 5.0, 3.0, want=0.0) is None and drone.pick(None, 10.0, 3.0, want=4.0) == 4.0
    assert drone.pick(m, 11.0, 3.0, want=0.0, after=4.5) == 4.5  # a dronie: nothing before the drone pulls away
    assert (drone.kind(m, 4.0, 3.0), drone.kind(m, 2.0, 1.5), drone.kind(m, 8.0, 2.0)) == ("orbit", "static", "rise")
    assert resolve.moves_words("OOOOSSY") == "orbit 4 s, static 2 s, yaw pan 1 s" and resolve.moves_words(None) == ""


def _dronie(n: int = 40) -> np.ndarray:
    out = []
    for i in range(n):      # a person fills the middle of the frame, then shrinks as the drone flies back and up
        f = np.full((108, 192), 190, np.uint8) + RNG.integers(0, 8, (108, 192)).astype(np.uint8)
        s = max(4, int(70 * 0.9 ** i))
        f[54 - s // 2:54 + s // 2, 96 - s // 3:96 + s // 3] = 30
        out.append(f)
    return np.stack(out)


def test_a_dronie_starts_once_the_drone_is_pulling_away():
    frames = _dronie()
    start = drone.dronie(frames)
    assert start is not None and start >= 2.0
    first, then = drone._subject(frames[0]), drone._subject(frames[int(start * drone.RATE)])
    assert first > drone.PERSON and then < first / 3            # the close-up is over
    assert drone.dronie(moving(lambda i, b: 0)) is None         # a hover is not a dronie
    held = np.stack([_dronie()[0]] * 40)
    assert drone.dronie(held) is None                           # nor is a close-up that never pulls away


def _moves(con, name: str, **metrics) -> None:
    m = json.loads(con.execute("SELECT metrics FROM clips WHERE src_name=?", (name,)).fetchone()[0])
    con.execute("UPDATE clips SET metrics=? WHERE src_name=?", (json.dumps({**m, **metrics}), name))


def _shots(plan):
    return [s for sc in plan["scenes"] for s in sc["segments"]]


def test_the_planner_never_cuts_in_a_yaw_or_a_jerk(journey):  # noqa: F811
    with db.session() as con:
        _moves(con, "DJI_A0.MP4", drone_moves="YYYYOOOOOOYY")           # an orbit between two turns
        _moves(con, "DJI_A1.MP4", drone_moves="YYYYYYJJYYYY")           # nothing to use
        _moves(con, "DJI_A2.MP4", drone_moves="SSSSSSSSSSSS", top_down=True)
        _moves(con, "DJI_B0.MP4", drone_moves="VVVVVJVVVVVV")
        _moves(con, "DJI_B1.MP4", drone_moves="OOOOOOOOOOYY")
        _moves(con, "DJI_B2.MP4", drone_moves="YOOOOOOOOOOO")
        _moves(con, "DJI_C0.MP4", drone_moves="VVVVVVVVVVVV", dronie=2.2)   # a dronie filmed at 60 frames a second
        con.execute("UPDATE clips SET fps = 59.94, score = 99 WHERE src_name = 'DJI_C0.MP4'")
        _moves(con, "DJI_C1.MP4", drone_moves="SSOOOOOOSSSS")
        _moves(con, "DJI_C2.MP4", drone_moves="OOOOYYYYYYYY")
    plan = trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False)
    shots = _shots(plan)
    air = [s for s in shots if s["aerial"]]
    assert len(air) >= 5 and "DJI_A1.MP4" not in {s["name"] for s in shots}
    assert any("1 drone clip is left out: the drone turns on the spot or jerks all the way through" in n for n in plan["notes"])
    with db.session() as con:
        full = {r[0]: json.loads(r[1])["drone_moves"] for r in con.execute("SELECT src_name, metrics FROM clips WHERE src_name LIKE 'DJI%'")}
    for s in air:
        used = s["length"] * s.get("speed", 1)
        assert not set(s["drone_moves"]) & set("YJ"), s["name"]                         # no yaw, no jerk, anywhere in the shot
        assert s["drone_moves"] == full[s["name"]][int(s["start"]):int(np.ceil(s["start"] + used - 1e-6))]
        assert s["drone"] in ("orbit", "static", "rise") and f": {s['drone']}" in s["why"]
    by = {s["name"]: s for s in air}
    assert by["DJI_A0.MP4"]["start"] >= 4.0 and by["DJI_A0.MP4"]["start"] + by["DJI_A0.MP4"]["length"] <= 10.0 and by["DJI_A0.MP4"]["drone"] == "orbit"
    if "DJI_A2.MP4" in by:
        assert "looking straight down" in by["DJI_A2.MP4"]["why"] and by["DJI_A2.MP4"]["drone"] == "static"      # a hover is kept
    d = by["DJI_C0.MP4"]        # the dronie: after its close-up, and slowed, since it was filmed at 60
    assert d["start"] >= 2.2 and d["speed"] == 0.5 and "a dronie" in d["why"] and d["start"] + d["length"] * 0.5 <= 12.0
    # a cut matched on the camera's move never slides onto a yaw either
    clip = {"id": 9, "kind": "video", "duration": 12.0, "best_start": 0.0, "best_end": 12.0,
            "metrics": {"drone_moves": "YYYYYYSSSSSS", "moves": [[t * 0.5, 0.3, 0.0] for t in range(24)]}}
    lead = {"id": 8, "kind": "video", "duration": 12.0, "metrics": {"moves": [[t * 0.5, 0.3, 0.0] for t in range(24)]}}
    segs = [{"clip_id": 8, "kind": "video", "start": 2.0, "length": 3.0}, {"clip_id": 9, "kind": "video", "start": 7.0, "length": 3.0}]
    story.match_cuts(segs, {8: lead, 9: clip})
    assert segs[1]["start"] >= 6.0


def test_slow_motion_only_from_sixty_frames_a_second(journey):  # noqa: F811
    assert story.SLOW_FPS == 59.9 and story.can_slow({"kind": "video", "fps": 59.94}) and story.can_slow({"kind": "video", "fps": 120.0})
    assert not story.can_slow({"kind": "video", "fps": 29.97}) and not story.can_slow({"kind": "video", "fps": 50.0})
    assert not story.can_slow({"kind": "photo", "fps": 60.0}) and story.speed_idea({"kind": "video", "fps": 50.0, "duration": 5.0}) is None
    assert story.speed_idea({"kind": "video", "fps": 59.94, "duration": 5.0})["speed"] == 0.5
    with db.session() as con:
        fps = dict(con.execute("SELECT id, fps FROM clips WHERE kind = 'video'").fetchall())
        con.execute("UPDATE clips SET duration = 2.6 WHERE src_name IN ('DJI_B0.MP4', 'DJI_B1.MP4')")      # 30 fps clips too short for a long place
    plan = trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False)
    shots = _shots(plan)
    slowed = [s for s in shots if s.get("speed")]
    assert slowed and all(s["speed"] == 0.5 and fps[s["clip_id"]] >= 59.9 for s in slowed)        # never 0.7, never a 30 fps clip
    assert all(s["start"] + s["length"] * s.get("speed", 1) <= 12.0 + 1e-6 for s in shots if s["kind"] == "video")
    assert any("only film whose frame rate allows it (60 frames a second or more)" in n for n in plan["notes"])
    # written out by hand, the speed is yours to set: slower than the frame rate gives, frames are blended and the plan says so
    air, cam = journey["ids"][0], journey["ids"][3]
    made = story.plan_from_edit(None, {"title": "By hand", "segments": [
        {"clip_id": air, "start": 1.0, "length": 3.0, "speed": 0.5}, {"clip_id": cam, "start": 1.0, "length": 3.0, "speed": 0.5},
        {"clip_id": air, "start": 5.0, "length": 2.0, "speed": 0.9}, {"clip_id": air, "start": 8.0, "length": 1.0, "speed": 2.0}]})
    a, b, c, d = _shots(made)
    assert a["speed"] == 0.5 and a["blend"] and c["speed"] == 0.9 and c["blend"] and b["speed"] == 0.5 and "blend" not in b and d["speed"] == 2.0
    assert any(n.startswith("1 clip is slowed further than its frame rate gives (DJI_A0.MP4) in a video of 30 frames a second") for n in made["notes"])


def test_an_automatic_cut_gets_a_little_slow_motion_where_the_film_allows(journey):  # noqa: F811
    with db.session() as con:       # a song that never changes asks for no slow motion anywhere
        con.execute("UPDATE tracks SET energy = ?", (json.dumps([0.6] * 104),))
    plan = trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False)
    slowed = [s for s in _shots(plan) if s.get("speed")]
    assert len(slowed) >= 1 and all(s["speed"] == 0.5 and s["source"] == "camera" for s in slowed)
    assert plan["trip"]["slow"] == len(slowed)
    with db.session() as con:       # and none where nothing was filmed at 60
        con.execute("UPDATE clips SET fps = 29.97 WHERE kind = 'video'")
    assert not [s for s in _shots(trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False)) if s.get("speed")]


def test_photos_pause_at_the_ends_of_a_run_and_on_their_own(journey):  # noqa: F811
    plan = trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False)
    shots = _shots(plan)
    run = [s for s in shots if s.get("burst")]
    assert len(run) >= 3 and [s["name"][:2] for s in run] == ["PD"] * len(run)
    i = shots.index(run[0])
    assert shots[i:i + len(run)] == run                                              # together, in the order taken
    assert run[0]["beats"] == run[-1]["beats"] == 2.0 and all(s["beats"] == 0.5 for s in run[1:-1])
    assert "held 2 beats" in run[0]["why"] and "half a beat" in run[1]["why"]
    heroes = [s for s in shots if s.get("hero")]
    assert 1 <= len(heroes) <= 3 and all(s["beats"] == 2.0 for s in heroes)
    assert len({s["place"] for s in heroes}) == len(heroes) == 3                     # three when the trip has them, each somewhere else
    total = sum(s["frames"] for s in shots)
    assert sum(s["frames"] for s in shots if s["kind"] == "photo") <= 0.08 * total
    assert all(s["beats"] >= 2.0 for s in shots if s["kind"] == "video" and not s.get("jump"))      # the film beside them keeps two beats
    # every cut still lands on the song's half-beats, and the video is as long as before
    at = 0
    for s in shots:
        assert abs(at / 30 * 4 - round(at / 30 * 4)) < 0.14
        at += s["frames"]
    assert at == round(plan["duration"] * 30)
    # a soft or dim photo is never shown on its own
    with db.session() as con:
        for name in ("PA0.JPG", "PA1.JPG", "PA2.JPG", "PA3.JPG"):
            _moves(con, name, focus=20)
    again = [s for s in _shots(trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False)) if s.get("hero")]
    assert NAMES["A"] not in {s["place"] for s in again} and len(again) == 2


def test_the_sharpest_frame_near_the_middle_of_a_burst():
    def frame(x=None, soft=False):
        f = np.full((60, 160), 120.0) + np.random.default_rng(3).normal(0, 2, (60, 160))
        if x is not None:
            f[20:56, x:x + 8] = 20.0
            f[24:56:4, x + 2:x + 6] = 200.0            # detail on the person
            if soft:
                f[20:56, x - 6:x + 14] = cv2.GaussianBlur(f, (0, 0), 3)[20:56, x - 6:x + 14]
        return f
    # someone walks in from the left: frame 3 is the middle and they are centred, but they moved: frame 4 is crisp
    frames = [frame(), frame(20), frame(40), frame(74, soft=True), frame(80), frame(118), frame(150)]
    boxes = {p["i"]: p for p in trip.burst_boxes(frames)}
    assert boxes[3]["sharp"] < 0.6 * boxes[4]["sharp"] and abs(boxes[4]["cx"] - 0.5) <= trip.CENTRED
    assert trip.burst_frame(frames) == 4
    assert trip.burst_frame([frame(), frame(20), frame(40), frame(74), frame(80), frame(118), frame(150)]) == 3     # all sharp: the middle one
    # sharpness can be measured on a larger copy of each frame; the choice follows it
    assert trip.burst_frame(frames, lambda i, box: {3: 9.0, 4: 1.0}.get(i, 5.0)) == 3
    assert trip.sharpness(frames[4], boxes[4]["box"]) == boxes[4]["sharp"] and trip.sharpness(np.zeros((2, 2)), (0, 0, 1, 1)) == 0.0


def test_the_title_is_arial_black_with_a_soft_shadow_and_no_outline(home):
    assert story.TITLE_FONT == "Arial Black" and story.TITLE_SIZES["huge"] == 0.31 and config.load()["title_caps"] is True
    px = story.title_px("HAWAIʻI", 1920, 1080)
    assert px == round(0.86 * 1920 / (0.75 * 7)) and 0.75 * 7 * px <= 0.86 * 1920 + 0.75 * 7      # seven wide letters inside 86% of the width
    assert story.title_px("HI", 1920, 1080) == round(0.31 * 1080)                           # a short one is as large as "huge" goes
    assert story.title_px("HAWAIʻI", 1920, 1080, font="Impact") == round(0.31 * 1080)       # narrower letters need no shrinking
    ass = story._words_ass([{"text": "Hawaiʻi", "role": "title", "place": "center", "at": 0.0, "hold": 4.0}], 1920, 1080, 5.0)
    style = next(ln for ln in ass.splitlines() if ln.startswith("Style: title,")).split(",")
    assert style[1] == "Arial Black" and style[5] == "&HFF000000" and style[6] == "&H73000000" and style[16] == "1"   # an outline nobody sees
    assert f"\\fs{px}\\bord1\\shad{round(px * 0.035)}\\blur{round(px * 0.03)}" in ass and "HAWAIʻI" in ass
    config.save({"title_font": "Impact"})                                                   # still there to choose
    assert "Style: title,Impact," in story._words_ass([{"text": "Hi", "role": "title", "place": "center", "at": 0.0, "hold": 2.0}], 1920, 1080, 3.0)


def test_the_title_goes_on_the_real_drop_at_count_sixteen_or_thirty_two():
    late = shape.read(np.array([0.2] * 16 + [0.55] * 15 + [1.0] * 40))        # gets going at count 17, drops at count 32
    assert shape.first_drop(late) == 31
    early = shape.read(np.array([0.2] * 16 + [1.0] * 60))
    assert shape.first_drop(early) == 16
    assert shape.first_drop(shape.read(np.array([0.3] * 44 + [1.0] * 40))) == 44       # neither: the first drop found anywhere
    assert shape.first_drop(shape.read(np.full(64, 0.5))) is None


def test_footage_that_can_be_slowed_is_found_by_its_frame_rate(journey):  # noqa: F811
    got = find.search(fps=59.9)
    assert got["total"] == 49 and all(i["kind"] == "video" and i["slow"] and i["fps"] == 59.94 for i in got["items"])
    assert any(n.startswith("Only video filmed at 60 frames a second or more") for n in got["notes"])
    assert find.search(fps=30)["total"] == 58 and find.search("slow motion")["total"] == 49 and find.search("60fps drone")["total"] == 0
    assert find.rates() == [{"fps": 30, "videos": 9, "slow": False}, {"fps": 60, "videos": 49, "slow": True}]
    from fastapi.testclient import TestClient

    from iss import server
    c = TestClient(server.app)
    assert c.get("/api/find", params={"slow": "true"}).json()["total"] == 49 and c.get("/api/find", params={"fps": 0}).status_code == 400
    assert c.get("/api/find/overview").json()["rates"][1] == {"fps": 60, "videos": 49, "slow": True}
    rows = resolve.bins({"plan": trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False)},
                        db.rows(db.connect().execute("SELECT * FROM clips")) if hasattr(db, "connect") else _every())
    text = resolve.bins_csv(rows).splitlines()
    assert text[0].endswith(",fps,drone_moves") and any(ln.endswith(",59.94,") for ln in text)


def _every():
    with db.session() as con:
        return db.rows(con.execute("SELECT * FROM clips"))
