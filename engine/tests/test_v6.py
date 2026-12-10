"""Musicality and frame rate: a video made at 24, 30 or 60 frames a second with slow motion only where the frame
rate allows, quick cuts that are answered by a held shot, a cut generator with three levels, and a say in where
photos and views from the air go."""
import pytest
from fastapi.testclient import TestClient

from iss import config, cuts, db, server, story, trip
from tests.test_trip import journey  # noqa: F401  the made-up trip


def _shots(plan):
    return [s for sc in plan["scenes"] for s in sc["segments"]]


def _song():
    beats = [0.5 * i for i in range(200)]
    energy = [0.2] * 16 + [0.6] * 32 + [1.0] * 48 + [0.3] * 24 + [1.0] * 80
    return {"id": None, "beats": beats, "energy": energy, "duration": 100.0}


def test_slow_motion_follows_the_frame_rate_of_the_video():
    v = lambda fps: {"kind": "video", "fps": fps}  # noqa: E731
    assert story.slow_floor(v(59.94), 30) == 0.501 and story.slow_floor(v(29.97), 24) == 0.801 and story.slow_floor({"kind": "photo"}, 24) == 1.0
    # a video of 30: only film shot at 60 or more; a video of 24: film shot at 30 too, at 80%, and 60 at 40%
    assert story.can_slow(v(59.94), 30) and not story.can_slow(v(29.97), 30) and not story.can_slow(v(50.0), 30)
    assert story.can_slow(v(29.97), 24) and story.can_slow(v(59.94), 24) and not story.can_slow(v(23.976), 24)
    assert not story.can_slow(v(59.94), 60) and story.can_slow(v(119.88), 60)
    assert [story.slow_speed(v(f), o) for f, o in ((59.94, 30), (29.97, 24), (59.94, 24), (119.88, 24), (29.97, 30), (59.94, 60))] == [0.5, 0.8, 0.4, 0.4, 1.0, 1.0]
    assert story.clean_speed(0.125) == 0.125 and story.clean_speed(8) == 8.0 and story.clean_speed(0.01) == 0.125
    assert story.frame_counts([1.0, 0.5, 0.25], 24) == [24, 12, 6] and story.frame_counts([1.0], 60) == [60]
    assert story.out_fps({"fps": 24}) == 24 and story.out_fps({"fps": 25}) == story.out_fps()


def test_a_trip_vlog_at_24_frames_a_second(journey):  # noqa: F811
    with db.session() as con:
        fps = dict(con.execute("SELECT id, fps FROM clips WHERE kind = 'video'").fetchall())
    plan = trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False, fps=24)
    shots = _shots(plan)
    assert plan["render"]["fps"] == 24 and plan["trip"]["fps"] == 24
    assert abs(sum(s["frames"] for s in shots) / 24 - plan["duration"]) < 0.01
    slowed = [s for s in shots if s.get("speed")]
    assert slowed and all((s["speed"], fps[s["clip_id"]]) in ((0.4, 59.94), (0.8, 30.0)) for s in slowed)
    assert all(s["start"] + s["length"] * s.get("speed", 1) <= 12.0 + 1e-6 for s in shots if s["kind"] == "video")
    config.save({"story_fps": 60})          # the setting is the default; at 60 nothing here can be slowed
    plan = trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False)
    assert plan["render"]["fps"] == 60 and not [s for s in _shots(plan) if s.get("speed")]


def test_quick_cuts_lead_into_a_drop_and_a_held_shot_answers_them(journey):  # noqa: F811
    plan = trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False, musicality="balanced")
    shots = _shots(plan)
    runs = [i for i, s in enumerate(shots) if s.get("jump") == 1]
    assert runs and plan["trip"]["bursts"] == len(runs) and plan["trip"]["musicality"] == "balanced"
    for i in runs:
        head, burst, after = shots[i - 1], shots[i:i + trip.JUMPS], shots[i + trip.JUMPS]
        assert [s["jump"] for s in burst] == [1, 2, 3, 4] and all(s["beats"] == 0.5 and s["clip_id"] == head["clip_id"] for s in burst)
        assert head["source"] == "camera" and not any("speed" in s for s in burst)          # never a view from the air; the quick cuts play as filmed
        at = head["start"] + head["length"] * head.get("speed", 1)
        for s in burst:     # each cut shows a later moment of the same clip, and stays inside it
            assert s["start"] >= at + trip.JUMP_SKIP - 0.05 and s["start"] + s["length"] <= 12.0 + 1e-6
            at = s["start"] + s["length"]
        assert after["held"] and after["role"] == "drop" and after["beats"] >= 4 and "held after the quick cuts" in after["why"]
    assert any("quick cuts" in n for n in plan["notes"])
    # every cut still falls on the song: the frames add up to the same video
    assert abs(sum(s["frames"] for s in shots) / 30 - plan["duration"]) < 0.01
    calm = trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False, musicality="calm")
    assert not any(s.get("jump") for s in _shots(calm)) and abs(calm["duration"] - plan["duration"]) < 0.05


def test_the_cut_generator_has_three_levels_and_variations():
    song = _song()
    made = {lv: cuts.generate(song, level=lv, look=False) for lv in cuts.LEVELS}
    n = {lv: len(m["cuts"]) for lv, m in made.items()}
    assert n["calm"] < n["balanced"] < n["lively"]
    assert not any(c["kind"] for c in made["calm"]["cuts"]) and made["calm"]["bursts"] == 0
    for lv in ("balanced", "lively"):
        cs = made[lv]["cuts"]
        assert made[lv]["bursts"] >= 1 and all(b["t"] - a["t"] >= cuts.MIN_GAP for a, b in zip(cs, cs[1:]))
        for a, b in zip(cs, cs[1:]):        # a run of quick cuts always ends on a held shot, on a drop or where the song picks up
            if a["kind"] == "jump" and b["kind"] != "jump":
                assert b["kind"] == "hold"
        holds = [i for i, c in enumerate(cs) if c["kind"] == "hold"]
        assert holds and all(cs[i + 1]["t"] - cs[i]["t"] >= 4 * 0.5 - 1e-6 for i in holds if i + 1 < len(cs))      # held four beats
    drop = next(p["start"] for p in made["balanced"]["parts"] if p["kind"] == "drop")
    assert [c["t"] for c in made["balanced"]["cuts"] if c["kind"] == "jump"][-4:] == [drop - 1.0, drop - 0.75, drop - 0.5, drop - 0.25] or made["balanced"]["bursts"] > 1
    assert cuts.generate(song, level="balanced", look=False) == made["balanced"]                    # the same every time
    others = [cuts.generate(song, level="balanced", variation=v, look=False)["cuts"] for v in range(1, 6)]
    assert any(o != made["balanced"]["cuts"] for o in others)
    part = cuts.generate(song, a=40.0, b=60.0, level="lively", look=False)["cuts"]
    assert part and all(40.5 < c["t"] < 59.5 for c in part)
    with pytest.raises(ValueError):
        cuts.generate(song, level="frantic", look=False)


def test_cuts_on_your_marks_place_photos_and_quick_cuts_where_asked(journey):  # noqa: F811
    ids = journey["ids"]
    with db.session() as con:
        kind = dict(con.execute("SELECT id, kind FROM clips").fetchall())
        cam = dict(con.execute("SELECT id, camera FROM clips").fetchall())
    marks = [{"t": 4.0}, {"t": 8.0}, {"t": 9.0, "kind": "jump"}, {"t": 9.25, "kind": "jump"}, {"t": 9.5, "kind": "jump"}, {"t": 9.75, "kind": "jump"},
             {"t": 10.0, "kind": "hold"}, {"t": 14.0}, {"t": 18.0}]

    def cut(**kw):
        plan = story.plan_on_cuts(ids, marks, [{"start": 0, "end": 22, "track_id": 1, "offset": 0}], total=22, title="Marks", **kw)
        shots, at, out = _shots(plan), 0.0, []
        for s in shots:
            out.append((round(at, 2), s))
            at += s["length"]
        assert abs(at - 22) < 0.05
        return plan, out

    # no photos: the quick cuts are the shot before them, jumped forward, and the held shot after is film
    plan, shots = cut(photos="none")
    assert all(s["kind"] == "video" for _, s in shots)
    burst = [s for t, s in shots if 8.9 < t < 9.9]
    head = next(s for t, s in shots if t == 8.0)
    assert len(burst) == 4 and all(s["clip_id"] == head["clip_id"] for s in burst)
    assert all(b["start"] >= a["start"] + a["length"] + story.JUMP_SKIP - 0.01 for a, b in zip([head, *burst], burst))
    held = next(s for t, s in shots if t == 10.0)
    assert held["clip_id"] != head["clip_id"] and held["length"] == 4.0 and any("Quick cuts: 4 jump forward" in n for n in plan["notes"])
    # photos in the quick cuts: a run of photos there, film everywhere paced
    plan, shots = cut(photos="fast")
    assert all((s["kind"] == "photo") == (s["length"] <= story.FAST_CUT) for _, s in shots)
    assert len({s["clip_id"] for t, s in shots if 8.9 < t < 9.9}) == 4 and any("Photos take the quick cuts" in n for n in plan["notes"])
    # and the same when the shot before the quick cuts is a long one: it stays film, the quick cuts are photos
    long_head = [m for m in marks if m["t"] != 8.0]
    plan = story.plan_on_cuts(ids, long_head, [{"start": 0, "end": 22, "track_id": 1, "offset": 0}], total=22, title="Marks", photos="fast")
    got = _shots(plan)
    assert got[1]["kind"] == "video" and got[1]["length"] == 5.0 and [s["kind"] for s in got[2:6]] == ["photo"] * 4 and got[6]["kind"] == "video"
    assert len({s["clip_id"] for s in got[2:6]}) == 4
    # one half each
    plan, shots = cut(photos="second")
    assert all((s["kind"] == "photo") == (t + s["length"] / 2 >= 11.0) for t, s in shots if s["length"] > story.FAST_CUT)
    plan, shots = cut(photos="first")
    assert shots[0][1]["kind"] == "photo" and shots[-1][1]["kind"] == "video"
    # from the air first, or from the ground first
    from iss import media
    air = [media.is_drone(cam[s["clip_id"]]) for _, s in cut(photos="none", air="air")[1]]
    ground = [media.is_drone(cam[s["clip_id"]]) for _, s in cut(photos="none", air="ground")[1]]
    assert sum(air) > sum(ground) and sum(ground) == 0 and kind
    with pytest.raises(ValueError):
        story.plan_on_cuts(ids, marks, [], total=22, photos="sometimes")


def test_speed_by_hand_down_to_an_eighth_and_the_frame_rate_of_an_edit(journey):  # noqa: F811
    air, cam = journey["ids"][0], journey["ids"][3]         # 30 and 59.94 frames a second
    edit = {"title": "By hand", "fps": 24, "segments": [
        {"clip_id": air, "start": 1.0, "length": 2.0, "speed": 0.8}, {"clip_id": cam, "start": 1.0, "length": 2.0, "speed": 0.4},
        {"clip_id": cam, "start": 5.0, "length": 2.0, "speed": 0.125}, {"clip_id": air, "start": 5.0, "length": 2.0, "speed": 0.25}]}
    plan = story.plan_from_edit(None, edit)
    a, b, c, d = _shots(plan)
    assert plan["render"]["fps"] == 24 and [s["speed"] for s in (a, b, c, d)] == [0.8, 0.4, 0.125, 0.25]
    assert "blend" not in a and "blend" not in b and c["blend"] and d["blend"]     # 30 → 24 and 60 → 24 are real frames; slower is blended
    assert any("frames are blended" in n and "24 frames a second" in n for n in plan["notes"])
    at30 = story.plan_from_edit(None, {**edit, "fps": 30})
    assert at30["render"]["fps"] == 30 and _shots(at30)[0]["blend"] and _shots(at30)[1]["blend"]


def test_exports_count_frames_at_the_rate_of_the_video():
    from iss import resolve, timeline
    assert resolve._frame_counts([{"length": 1.0}, {"length": 0.5}], 24) == [24, 12]
    assert resolve._frame_counts([{"length": 1.0, "frames": 31}], 24) == [31]
    timeline._NOW.set(24)
    assert timeline._frames(2.0) == 48
    timeline._NOW.set(timeline.FPS)


def test_the_api_generates_cuts_and_keeps_the_new_settings(journey):  # noqa: F811
    c = TestClient(server.app)
    r = c.get("/api/music/1/cuts", params={"level": "lively", "variation": 2, "a": 10, "b": 60})
    assert r.status_code == 200 and r.json()["cuts"] and all(10 < x["t"] < 60 for x in r.json()["cuts"])
    assert c.get("/api/music/1/cuts", params={"level": "frantic"}).status_code == 400 and c.get("/api/music/999/cuts").status_code == 404
    assert c.put("/api/config", json={"story_fps": 24, "story_musicality": "lively"}).status_code == 200
    assert config.load()["story_fps"] == 24 and config.load()["story_musicality"] == "lively"
    assert c.put("/api/config", json={"story_fps": 25}).status_code == 400 and c.put("/api/config", json={"story_musicality": "wild"}).status_code == 400


def test_a_title_can_be_left_off_and_top_down_shots_asked_for(journey):  # noqa: F811
    plan = trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False)
    titles = [w for s in _shots(plan) for w in s.get("words") or [] if w.get("role") == "title"]
    assert len(titles) == 1 and titles[0]["place"] == "center"                  # by default: in the centre, on the first drop
    bare = trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False, titled=False, captions=False)
    assert not [w for s in _shots(bare) for w in s.get("words") or [] if w.get("role") in ("title", "stamp")]
    clips = [{"id": 1, "kind": "video", "recorded_at": "2026-01-01T10:00:00", "metrics": {"top_down": True}},
             {"id": 2, "kind": "video", "recorded_at": "2026-01-01T11:00:00", "metrics": {}}]
    notes: list[str] = []
    assert [c["id"] for c in story._apply_request(clips, {"about": ["top-down beach shot"]}, notes)] == [1]
    assert notes == ["1 top-down drone shot kept, as asked"]
    notes = []
    assert len(story._apply_request(clips[1:], {"about": ["shots from above"]}, notes)) == 1 and "No drone clip here" in notes[0]


def test_film_until_it_runs_out_then_photos_and_only_the_best_of_look_alikes(journey):  # noqa: F811
    from iss import find
    with db.session() as con:
        vids = [r[0] for r in con.execute("SELECT id FROM clips WHERE kind='video' AND verdict='keep' ORDER BY recorded_at LIMIT 4")]
        pics = [r[0] for r in con.execute("SELECT id FROM clips WHERE src_name LIKE 'PD%' OR src_name LIKE 'BURST%' ORDER BY id")]
        con.execute("UPDATE clips SET dhash='00000000000000ff', score=60 WHERE src_name LIKE 'BURST%'")       # six stills of one subject
        con.execute("UPDATE clips SET score=95 WHERE src_name='BURST2.JPG'")
        best = con.execute("SELECT id FROM clips WHERE src_name='BURST2.JPG'").fetchone()[0]
        burst = {r[0] for r in con.execute("SELECT id FROM clips WHERE src_name LIKE 'BURST%'")}
    plan = story.plan_on_cuts(vids + pics, [{"t": float(t)} for t in range(3, 30, 3)], [{"start": 0, "end": 30, "track_id": 1, "offset": 0}],
                              total=30, title="Then photos", photos="after")
    shots = _shots(plan)
    kinds = [s["kind"] for s in shots]
    first_photo = kinds.index("photo")
    assert first_photo == 4 and set(kinds[:4]) == {"video"} and set(kinds[4:]) == {"photo"}      # every clip once, then photos to the end
    assert {s["clip_id"] for s in shots[:4]} == set(vids)
    assert {s["clip_id"] for s in shots if s["clip_id"] in burst} == {best}                        # of the look-alikes, only the best
    assert any("look like another are kept for runs of quick cuts only" in n for n in plan["notes"]) and any("then photos to the end" in n for n in plan["notes"])
    items = {i["id"]: i for i in find.search(limit=500)["items"]}
    assert len({items[i]["alike"] for i in burst}) == 1 and items[best]["alike"] is not None and items[vids[0]]["alike"] is None


def test_a_series_of_one_subject_plays_only_in_a_run_of_quick_cuts(journey):  # noqa: F811
    with db.session() as con:
        vids = [r[0] for r in con.execute("SELECT id FROM clips WHERE kind='video' AND verdict='keep' ORDER BY recorded_at LIMIT 6")]
        pics = [r[0] for r in con.execute("SELECT id FROM clips WHERE kind='photo' ORDER BY id")]
        con.execute("UPDATE clips SET dhash='00000000000000ff' WHERE src_name LIKE 'BURST%'")       # six stills of one subject
        burst = [r[0] for r in con.execute("SELECT id FROM clips WHERE src_name LIKE 'BURST%' ORDER BY recorded_at, id")]
    lanes = [{"start": 0, "end": 30, "track_id": 1, "offset": 0}]
    quick = [{"t": 4.0}, {"t": 8.0, "kind": "jump"}, {"t": 8.25, "kind": "jump"}, {"t": 8.5, "kind": "jump"}, {"t": 8.75, "kind": "jump"},
             {"t": 9.0, "kind": "hold"}, {"t": 13.0}, {"t": 17.0}, {"t": 21.0}, {"t": 25.0}]
    plan = story.plan_on_cuts(vids + pics, quick, lanes, total=30, title="Series", photos="fast")
    shots = _shots(plan)
    run = [s["clip_id"] for s in shots if s["length"] <= 0.3]
    assert len(run) == 4 and set(run) <= set(burst) and run == sorted(run, key=burst.index)       # the series, in the order it was taken
    assert not [s for s in shots if s["length"] > 0.3 and s["clip_id"] in burst]
    # paced cuts only: one of the series at most, and the photos move on through the day they were taken
    paced = story.plan_on_cuts(pics, [{"t": float(t)} for t in range(3, 30, 3)], lanes, total=30, title="Paced")
    shown = [s["clip_id"] for s in _shots(paced)]
    assert len([i for i in shown if i in burst]) <= 1 and len(set(shown)) == len(shown)


def test_a_set_someone_walks_through_keeps_the_whole_person_and_plays_as_the_walk(journey, monkeypatch):  # noqa: F811
    import numpy as np

    def frame(x=None, tall=30):
        f = np.full((60, 160), 120.0) + np.random.default_rng(3).normal(0, 2, (60, 160))
        if x is not None:
            f[56 - tall:56, max(0, x):x + 6] = 20.0
            f[56 - tall:56, max(0, x):x + 6:2] = 40.0
        return f
    with db.session() as con:
        vids = [r[0] for r in con.execute("SELECT id FROM clips WHERE kind='video' AND verdict='keep' ORDER BY recorded_at LIMIT 6")]
        con.execute("UPDATE clips SET dhash='00000000000000ff' WHERE src_name LIKE 'BURST%'")
        burst = {r[1]: r[0] for r in con.execute("SELECT id, src_name FROM clips WHERE src_name LIKE 'BURST%'")}
        paths = {r[0]: r[1] for r in con.execute("SELECT path, src_name FROM clips WHERE src_name LIKE 'BURST%'")}
    # nobody yet, half in at the edge, walking in, in the middle, then two with the head off the top of the frame
    seen = {"BURST0.JPG": frame(), "BURST1.JPG": frame(-3), "BURST2.JPG": frame(30), "BURST3.JPG": frame(50),
            "BURST4.JPG": frame(77), "BURST5.JPG": frame(100, tall=56)}
    monkeypatch.setattr(trip, "_small", lambda path: seen.get(paths.get(path)))
    monkeypatch.setattr(trip, "_half_sharp", lambda path, box: None)
    lanes = [{"start": 0, "end": 30, "track_id": 1, "offset": 0}]
    quick = [{"t": 4.0}, {"t": 8.0, "kind": "jump"}, {"t": 8.25, "kind": "jump"}, {"t": 8.5, "kind": "jump"},
             {"t": 9.0, "kind": "hold"}, {"t": 13.0}, {"t": 17.0}, {"t": 21.0}, {"t": 25.0}]
    plan = story.plan_on_cuts(vids + list(burst.values()), quick, lanes, total=30, title="Walk", photos="fast")
    run = [s["clip_id"] for s in _shots(plan) if s["length"] <= 0.5 and s["clip_id"] in burst.values()]
    assert run == [burst["BURST2.JPG"], burst["BURST3.JPG"], burst["BURST4.JPG"]]       # walking in, ending in the middle
    assert any("whole person" in n for n in plan["notes"])
    # the person never wholly in the frame: the set is left out altogether
    for k in ("BURST2.JPG", "BURST3.JPG", "BURST4.JPG"):
        seen[k] = frame(-3)
    gone = story.plan_on_cuts(vids + list(burst.values()), quick, lanes, total=30, title="Walk", photos="fast")
    assert not [s for s in _shots(gone) if s["clip_id"] in burst.values()] and any("left out" in n for n in gone["notes"])


def test_the_photo_shown_for_a_set_comes_from_its_middle_and_is_well_composed():
    from iss import sorting

    def p(i, score=80, comp=60, notes=()):
        return {"id": i, "recorded_at": f"2026-01-01T10:00:{i:02d}", "score": score, "aesthetic": None,
                "metrics": {"composition": comp, "composition_notes": list(notes)}}
    # the best-scored frames are the first and the last: neither is taken while a middle one will do
    g = [p(1, 95), p(2), p(3), p(4), p(5), p(6, 95)]
    assert sorting.set_pick(g)["id"] in (3, 4) and [c["id"] for c in sorting.middle_of(g)] == [2, 3, 4, 5]
    assert sorting.set_pick([p(1, 95), p(2), p(3, 95)])["id"] == 2
    # in the middle, the better composed one wins, and one with the subject cut off never does
    assert sorting.set_pick([p(1), p(2), p(3, comp=90), p(4, comp=40), p(5), p(6)])["id"] == 3
    assert sorting.set_pick([p(1), p(2), p(3, 99, 99, ["Subject is cut off at the left edge"]), p(4), p(5), p(6)])["id"] == 4
    # a blurred middle gives way to a sharp frame elsewhere in the set
    assert sorting.set_pick([p(1), p(2, 30), p(3, 30), p(4)])["id"] in (1, 4)
    assert sorting.set_pick([p(1), p(2, 90)])["id"] == 2


def test_the_same_shots_cut_to_another_song(journey):  # noqa: F811
    with db.session() as con:
        vids = db.rows(con.execute("SELECT id, kind, duration, score FROM clips WHERE kind='video' AND verdict='keep' ORDER BY recorded_at LIMIT 10"))
        pic = db.row(con.execute("SELECT id, kind, duration, score FROM clips WHERE kind='photo' LIMIT 1").fetchone())
    clips = {c["id"]: c for c in vids + [pic]}
    segs = [{"clip_id": c["id"], "start": 0.0, "length": 3.1, "speed": 1, "pin": i == 2, "words": [{"text": "Hi"}] if i == 0 else None} for i, c in enumerate(vids)]
    segs.insert(4, {"clip_id": pic["id"], "start": 0, "length": 2.3, "speed": 1})
    was = sum(s["length"] for s in segs)
    r = cuts.refit(segs, clips, _song())
    out = r["segments"]
    order = [s["clip_id"] for s in out]
    seen = [i for k, i in enumerate(order) if k == 0 or order[k - 1] != i]
    asked = [s["clip_id"] for s in segs]
    assert seen == [i for i in asked if i in seen] and vids[2]["id"] in seen                  # the same order; the pinned shot stays
    assert abs(r["total"] - was) < 0.5 and r["level"] in cuts.LEVELS and "BPM" in r["notes"][0]
    assert out[0].get("words") and all(s["length"] >= 0.2 for s in out)
    period = 0.5                                                                                 # the made-up song has a beat every half second
    t, on = 0.0, 0
    for s in out[:-1]:
        t += s["length"]
        beats = t / period
        on += abs(beats - round(beats * 2) / 2) < 0.12                                           # on a beat or a half beat of the new song
    assert on >= 0.8 * (len(out) - 1)
    for s in out:                                                                                # never past the end of its clip
        c = clips[s["clip_id"]]
        assert c["kind"] != "video" or s["start"] + s["length"] * s["speed"] <= float(c["duration"]) + 0.05
    c = TestClient(server.app)
    got = c.post("/api/stories/1/refit", json={"segments": [{"clip_id": s["clip_id"], "start": s["start"], "length": s["length"]} for s in segs], "track_id": 1})
    assert got.status_code == 200 and got.json()["segments"] and c.post("/api/stories/1/refit", json={"segments": [], "track_id": 1}).status_code == 400
    assert c.post("/api/stories/1/refit", json={"segments": [], "track_id": 999}).status_code == 404


def test_a_selection_goes_to_resolve_as_every_good_moment_under_the_cut(journey, tmp_path):  # noqa: F811
    import xml.etree.ElementTree as ET
    from iss import resolve
    with db.session() as con:
        ids = [r[0] for r in con.execute("SELECT id FROM clips ORDER BY recorded_at")]
    plan = trip.plan_trip(clip_ids=ids, target=30, title="Coast", look=False)
    res = resolve.export_selection(ids, "Coast: day/one", plan, tmp_path / "out")
    cut = _shots(plan)
    assert res["clips"] == len(cut) and res["selects"] > len({s["clip_id"] for s in cut}) and res["select_seconds"] > res["cut_seconds"]
    root = ET.parse(res["path"]).getroot()
    spine = root.find(".//spine")
    lower = list(spine)                                                    # V1, the B track: the selects, end to end, in the order filmed
    assert len(lower) == res["selects"] and all(x.get("lane") is None for x in lower)
    upper = [x for x in lower[0] if x.get("lane") == "1"]                  # V2, the A track: the cut, hung on the first select
    assert len(upper) == len(cut) and all(x.tag in ("asset-clip", "video") for x in upper)
    song = [x for x in lower[0] if x.get("lane") == "-1"]
    assert len(song) == 1 and song[0].get("audioRole") == "music"
    frac = lambda v: eval(v.rstrip("s")) if v else 0.0  # noqa: E731, S307
    base = frac(lower[0].get("start"))
    at = [frac(x.get("offset")) - base for x in upper]
    assert abs(at[0]) < 1e-6 and at == sorted(at) and abs(at[-1] + frac(upper[-1].get("duration")) - res["cut_seconds"]) < 0.1
    assert frac(root.find(".//sequence").get("duration")) >= res["select_seconds"] - 0.1
    names = [x.name for x in (tmp_path / "out").iterdir()]
    assert "bins.csv" in names and any(n.endswith(".fcpxml") for n in names) and any(n.endswith(".py") for n in names)
    # the moments of one clip do not overlap, and none runs past its clip
    with db.session() as con:
        long_ = {r[0]: r[1] for r in con.execute("SELECT id, duration FROM clips WHERE kind='video'")}
        sel = resolve.selects_of(db.rows(con.execute("SELECT * FROM clips")))
    for s in sel:
        assert s["clip_id"] not in long_ or s["start"] + s["length"] <= long_[s["clip_id"]] + 0.05
    c = TestClient(server.app)
    assert c.post("/api/find/resolve", json={"ids": []}).status_code == 400 and c.post("/api/find/resolve", json={"ids": [10 ** 9]}).status_code == 400


def test_an_automatic_cut_can_follow_the_videos_you_finished_yourself(journey, monkeypatch):  # noqa: F811
    from iss import style
    assert style.level_for(None) is None and style.level_for({"shot": {"usual": 5.0}}) == "calm"
    assert style.level_for({"shot": {"usual": 1.2}}) == "lively" and style.level_for({"shot": {"usual": 3.0}}) == "balanced"
    plain = trip.plan_trip(shoot_id=1, look=False, musicality="mine")           # nothing learned yet: balanced, and it says so
    assert plain["trip"]["musicality"] == "balanced" and any("Learn from my style" in n for n in plain["notes"])
    monkeypatch.setattr(style, "profile", lambda: {"videos": 3, "seconds": 40.0, "shot": {"usual": 1.4}})
    mine = trip.plan_trip(shoot_id=1, look=False, musicality="mine")
    assert mine["trip"]["musicality"] == "lively" and any("your own 3 finished" in n for n in mine["notes"])
    assert abs(mine["duration"] - 40) < 8 and abs(trip.plan_trip(shoot_id=1, look=False, musicality="mine", target=25)["duration"] - 25) < 8
    c = TestClient(server.app)
    assert c.put("/api/config", json={"story_musicality": "mine"}).status_code == 200 and config.load()["story_musicality"] == "mine"
    c.put("/api/config", json={"story_musicality": "balanced"})


def test_chosen_files_are_copied_into_a_zip_and_the_originals_left_alone(journey, tmp_path):  # noqa: F811
    import zipfile
    from pathlib import Path
    with db.session() as con:
        rows = db.rows(con.execute("SELECT id, src_name, path FROM clips ORDER BY recorded_at LIMIT 5"))
        con.execute("UPDATE clips SET src_name=? WHERE id=?", (rows[0]["src_name"], rows[1]["id"]))      # two files with one name
    before = {r["path"]: (Path(r["path"]).stat().st_size, Path(r["path"]).stat().st_mtime) for r in rows}
    res = server.zip_clips([r["id"] for r in rows] + [10 ** 9], "Beach: day/1", folder=tmp_path)
    assert res["files"] == 5 and res["missing"] == 0 and Path(res["path"]).name == "Beach_ day_1.zip"
    with zipfile.ZipFile(res["path"]) as z:
        names = z.namelist()
        assert len(names) == 5 == len(set(names)) and any(" (2)" in n for n in names) and z.testzip() is None
        assert sum(i.file_size for i in z.infolist()) == res["bytes"] == sum(v[0] for v in before.values())
    assert before == {p: (Path(p).stat().st_size, Path(p).stat().st_mtime) for p in before}
    assert Path(server.zip_clips([rows[0]["id"]], "Beach: day/1", folder=tmp_path)["path"]).name == "Beach_ day_1 2.zip"     # never written over
    assert not list(tmp_path.glob("*.part"))
    with pytest.raises(ValueError):
        server.zip_clips([10 ** 9], "x", folder=tmp_path)
    assert TestClient(server.app).post("/api/clips/zip", json={"ids": []}).status_code == 400
    # or the files themselves, side by side in a new folder
    got = server.copy_clips([r["id"] for r in rows], "Beach: day/1", folder=tmp_path)
    kept = sorted(x.name for x in Path(got["path"]).iterdir())
    assert got["files"] == 5 == len(kept) and Path(got["path"]).name == "Beach_ day_1" and any(" (2)" in n for n in kept)
    assert sum((Path(got["path"]) / n).stat().st_size for n in kept) == got["bytes"] and got["how"] == "files"
    assert Path(server.copy_clips([rows[0]["id"]], "Beach: day/1", folder=tmp_path)["path"]).name == "Beach_ day_1 2"
    assert before == {p: (Path(p).stat().st_size, Path(p).stat().st_mtime) for p in before}
    assert TestClient(server.app).post("/api/clips/zip", json={"ids": [rows[0]["id"]], "how": "tar"}).status_code == 400
    # a folder of your choosing: it must exist, and never be where footage was indexed from
    assert server.zip_folder(None) is None and server.zip_folder(str(tmp_path)) == tmp_path
    with pytest.raises(ValueError):
        server.zip_folder(str(tmp_path / "nowhere"))
    src = tmp_path / "card"
    (src / "DCIM").mkdir(parents=True)
    with db.session() as con:
        con.execute("UPDATE clips SET source_root=? WHERE id=?", (str(src), rows[0]["id"]))
    with pytest.raises(ValueError, match="never writes there"):
        server.zip_folder(str(src / "DCIM"))
    c = TestClient(server.app)
    assert c.post("/api/clips/zip", json={"ids": [rows[0]["id"]], "folder": str(src)}).status_code == 400
    assert c.post("/api/clips/zip", json={"ids": [rows[0]["id"]], "folder": str(tmp_path / "nowhere")}).status_code == 400


def test_cuts_follow_the_songs_own_musicality(journey):  # noqa: F811
    song = _song()
    got = cuts.generate(song, 0, None, "song")
    ts = [c["t"] for c in got["cuts"]]
    gaps = [round((b - a) / 0.5) for a, b in zip(ts, ts[1:])]                    # in beats: the made-up song has one every half second
    assert got["read"] and len(set(gaps)) >= 2                                   # quick and slow, not one length throughout
    assert got == cuts.generate(song, 0, None, "song")                           # the same song, the same cuts
    assert not any(x == y == z for x, y, z in zip(gaps, gaps[8:], gaps[16:])) or len(set(gaps)) >= 3
    with db.session() as con:
        vids = db.rows(con.execute("SELECT id, kind, duration, score FROM clips WHERE kind='video' AND verdict='keep' ORDER BY recorded_at LIMIT 6"))
    clips = {c["id"]: c for c in vids}
    segs = [{"clip_id": c["id"], "start": 0.0, "length": 5.0, "speed": 1} for c in vids]
    r = cuts.refit(segs, clips, song, level="song")
    order = [s["clip_id"] for s in r["segments"]]
    assert [i for k, i in enumerate(order) if k == 0 or order[k - 1] != i] == [c["id"] for c in vids]   # every shot kept, in order
    assert r["level"] == "song" and "own musicality" in r["notes"][0] and abs(r["total"] - 30) < 0.5
    for s in r["segments"]:
        assert s["start"] + s["length"] * s["speed"] <= float(clips[s["clip_id"]]["duration"]) + 0.05
    with pytest.raises(ValueError):
        cuts.refit(segs, clips, song, level="wild")
    c = TestClient(server.app)
    body = {"segments": [{"clip_id": s["clip_id"], "start": 0, "length": 5} for s in segs], "track_id": 1}
    assert c.post("/api/stories/1/refit", json={**body, "level": "song"}).json()["level"] == "song"
    assert c.post("/api/stories/1/refit", json={**body, "level": "wild"}).status_code == 400


def test_slow_motion_for_short_fast_clips_and_sprinkled(journey):  # noqa: F811
    clips = {1: {"id": 1, "kind": "video", "duration": 2.0, "fps": 60, "score": 70, "metrics": {"movement_px": 1.0}},
             2: {"id": 2, "kind": "video", "duration": 20.0, "fps": 60, "score": 70, "metrics": {"movement_px": 9.0}},
             3: {"id": 3, "kind": "video", "duration": 20.0, "fps": 30, "score": 90, "metrics": {"movement_px": 20.0}},
             4: {"id": 4, "kind": "video", "duration": 20.0, "fps": 60, "score": 70, "metrics": {"movement_px": 8.0}},
             5: {"id": 5, "kind": "photo", "duration": 0, "fps": None, "score": 70, "metrics": {}}}
    segs = [{"clip_id": i, "start": 0.0, "length": 2.0, "speed": 1} for i in (1, 2, 4, 3, 5, 2, 1, 4)]
    got = cuts.sprinkle(segs, clips, 30)
    at = [x["i"] for x in got]
    assert at and len(at) < 6 and all(b - a > 1 for a, b in zip(at, at[1:]))          # a few, never two in a row
    assert all(clips[segs[i]["clip_id"]]["fps"] == 60 and x["speed"] == 0.5 for i, x in zip(at, got))  # only what was filmed fast
    assert 1 in at or 5 in at                                                          # the one with most movement is in
    assert cuts.sprinkle([{"clip_id": 3, "start": 0, "length": 2.0}], clips, 30) == []
    r = cuts.refit([{"clip_id": 1, "start": 0.0, "length": 3.0, "speed": 1}, {"clip_id": 2, "start": 0.0, "length": 3.0, "speed": 1},
                    {"clip_id": 3, "start": 0.0, "length": 3.0, "speed": 1}], clips, _song(), fps=30)
    by = {s["clip_id"]: s["speed"] for s in r["segments"]}
    assert by[1] <= 0.5 and by[2] == 1 and by[3] == 1 and any("slow motion" in n for n in r["notes"])   # only the very short one


def test_a_photo_intro_takes_sixteen_counts_before_the_video(journey):  # noqa: F811
    song = _song()                                           # a beat every half second
    got = cuts.intro(song, 20.0)
    assert got["before"] and abs(sum(got["lengths"]) - 8.0) < 0.05 and abs(got["offset"] - 12.0) < 0.05   # sixteen counts, ending where the video began
    assert got["lengths"][0] > got["lengths"][-1] and all(abs(x / 0.5 - round(x / 0.5)) < 0.1 for x in got["lengths"])   # held first, quick last, on the beat
    early = cuts.intro(song, 1.0)
    assert not early["before"] and abs(sum(early["lengths"]) - 8.0) < 0.05
    c = TestClient(server.app)
    assert c.post("/api/stories/1/intro", json={"track_id": 1, "offset": 20}).json()["before"] is True
    assert c.post("/api/stories/1/intro", json={"track_id": 999}).status_code == 404


def test_an_intro_leads_into_the_first_drop_and_a_title_can_run_across_cuts(journey, monkeypatch):  # noqa: F811
    from iss import shape
    song = _song()
    monkeypatch.setattr(shape, "parts", lambda s, n=None: [{"kind": "intro", "a": 0, "b": 48}, {"kind": "drop", "a": 48, "b": 96}])
    got = cuts.intro(song, 0.0, to_drop=True)
    assert got["to"] == "drop" and abs(got["drop"] - 24.0) < 0.05 and abs(got["offset"] - 16.0) < 0.05 and abs(sum(got["lengths"]) - 8.0) < 0.05
    monkeypatch.setattr(shape, "parts", lambda s, n=None: [{"kind": "groove", "a": 0, "b": 96}])
    assert cuts.intro(song, 20.0, to_drop=True)["to"] == "start"        # no drop: the sixteen counts before the first shot
    w = story.clean_words([{"text": "Lisbon", "role": "title", "size": "huge", "carry": "out", "at": 1, "hold": None}, {"text": "x", "size": "nope", "carry": "sideways"}])
    assert w[0]["size"] == "huge" and w[0]["carry"] == "out" and "size" not in w[1] and "carry" not in w[1]
    ass = story._words_ass(w[:1], 1920, 1080, 3.0)
    assert "\\fad(120,0)" in ass                                         # it does not fade out at a cut it runs across
    c = TestClient(server.app)
    r = c.post("/api/stories/1/song-parts", json={"track_id": 1, "offset": 0, "total": 30})
    if r.status_code == 200:
        assert len(r.json()["beats"]) > 8 and r.json()["first"] == 0


def test_the_same_shots_fitted_to_a_chosen_stretch_of_the_song():
    clips = {i: {"id": i, "kind": "video", "duration": 30.0, "score": 0.5, "fps": 30.0} for i in range(1, 7)}
    segs = [{"clip_id": i, "start": 0.0, "length": 3.0, "speed": 1, "mute": i == 2} for i in range(1, 7)]
    r = cuts.refit(segs, clips, _song(), offset=10.0, level="balanced", length=40.0)
    assert abs(r["total"] - 40.0) < 0.3 and abs(r["offset"] - 10.0) < 0.01 and abs(sum(s["length"] for s in r["segments"]) - 40.0) < 0.3
    assert all(s.get("mute") for s in r["segments"] if s["clip_id"] == 2) and not any(s.get("mute") for s in r["segments"] if s["clip_id"] != 2)
    whole = cuts.refit(segs, clips, _song(), offset=0.0, level="balanced", length=1000.0)
    assert abs(whole["total"] - 100.0) < 0.3                                # never past the end of the song


def test_the_finest_points_of_a_song_are_its_builds_and_its_top(monkeypatch):
    from iss import shape
    song = _song()
    monkeypatch.setattr(shape, "parts", lambda s, n=None: [{"kind": "intro", "a": 0, "b": 48}, {"kind": "drop", "a": 48, "b": 96}, {"kind": "breakdown", "a": 96, "b": 128}, {"kind": "drop", "a": 128, "b": 200}])
    got = cuts.peaks(song, 0.0, 100.0)
    builds = [s for s in got["spans"] if s["kind"] == "build"]
    assert [round(s["start"], 1) for s in builds] == [22.0, 62.0] and all(abs(s["end"] - s["start"] - 2.0) < 0.05 for s in builds)
    assert any(s["kind"] == "peak" and abs(s["start"] - 24.0) < 0.05 for s in got["spans"])     # the top of the first drop
    assert not any(s["start"] >= 48.0 and s["end"] <= 62.0 for s in got["spans"])               # never the breakdown
    late = cuts.peaks(song, 20.0, 10.0)                                                        # in the video's time
    assert all(0 <= s["start"] < s["end"] <= 10.0 for s in late["spans"]) and late["spans"][0]["kind"] == "build" and abs(late["spans"][0]["start"] - 2.0) < 0.05


def test_cuts_follow_the_instruments_and_phrases_of_a_song(monkeypatch):
    import numpy as np
    from iss import shape
    feat = {"kick": np.array([0.0] * 64 + [1.0] * 64 + [0.0] * 32 + [1.0] * 40), "drums": np.array([0.0] * 64 + [1.0] * 64 + [0.0] * 32 + [1.0] * 40),
            "bass": np.array([0.0] * 32 + [1.0] * 168), "melody": np.array([1.0] * 100 + [0.0] * 20 + [1.0] * 80),
            "busy": np.array([0.1] * 64 + [0.5] * 32 + [1.0] * 32 + [0.1] * 32 + [1.0] * 40)}
    lay = shape.read_layers(feat)
    assert lay["on"]["kick"] == [[64, 128], [160, 200]] and lay["on"]["bass"] == [[32, 200]] and lay["on"]["melody"] == [[0, 100], [120, 200]]
    song = _song()
    monkeypatch.setattr(shape, "parts", lambda s, n=None: [{"kind": "groove", "a": 0, "b": 200}])
    monkeypatch.setattr(shape, "layers_of", lambda t: lay)
    got = cuts.generate(song, 0.0, 100.0, "layers")
    ts = [c["t"] for c in got["cuts"]]
    gaps = lambda a, b: [y - x for x, y in zip([t for t in ts if a <= t <= b], [t for t in ts if a <= t <= b][1:])]  # noqa: E731
    assert min(gaps(0, 12)) >= 3.9 and min(gaps(12, 16)) <= 2.1      # the voice alone: long, steady shots, and a change after three phrases
    assert max(gaps(34, 62)) <= 2.1 and min(gaps(48, 62)) <= 0.5      # the drums in: quick, on the beat where they are busiest
    for change in (16.0, 32.0, 50.0, 60.0, 64.0, 80.0):  # bass in, drums in, melody out and back, drums out and back: a cut on each
        assert any(abs(t - change) < 0.01 for t in ts), change
    jumps = [c["t"] for c in got["cuts"] if c["kind"] == "jump"]
    assert 31.0 in jumps and 31.5 in jumps               # the drums come in on two quick cuts
    assert "voice and melody" in got["read"] and "comes in or drops out" in got["read"]
    assert [c["t"] for c in cuts.generate(song, 0.0, 100.0, "layers", 1)["cuts"]] != ts      # another take
    clips = {i: {"id": i, "kind": "video", "duration": 30.0, "score": 0.5, "fps": 30.0} for i in range(1, 21)}
    r = cuts.refit([{"clip_id": i, "start": 0.0, "length": 5.0, "speed": 1} for i in range(1, 21)], clips, song, offset=0.0, level="layers")
    assert abs(r["total"] - 100.0) < 0.3 and "instruments and phrases" in r["notes"][0]
    # the balance: eight clips and six photos on a song that asks for far more cuts
    mix = {**{i: {"id": i, "kind": "video", "duration": 40.0, "score": 0.5, "fps": 60.0 if i % 2 else 30.0, "metrics": {"movement_px": 5.0 * i}} for i in range(1, 9)},
           **{i: {"id": i, "kind": "photo", "duration": 0, "score": 0.5} for i in range(9, 15)}}
    order = [1, 2, 3, 9, 4, 10, 5, 11, 12, 6, 13, 7, 14, 8]
    segs = [{"clip_id": i, "start": 0.0, "length": 100.0 / len(order), "speed": 1} for i in order]
    b = cuts.refit(segs, mix, song, offset=0.0, level="layers")
    out = b["segments"]
    assert abs(b["total"] - 100.0) < 0.3 and sorted({s["clip_id"] for s in out}) == sorted(order)
    runs, last = [], None
    for s in out:
        if s["clip_id"] == last:
            runs[-1] += 1
        else:
            runs.append(1)
        last = s["clip_id"]
    assert max(runs) <= cuts.MAX_PIECES                                  # no clip chopped into micro segments
    assert sum(1 for s in out if s["length"] >= cuts.STEADY) >= 4        # steady shots stay
    slow = [i for i, s in enumerate(out) if s["speed"] < 1]
    assert slow and all(mix[out[i]["clip_id"]]["fps"] == 60.0 for i in slow) and not any(y - x == 1 for x, y in zip(slow, slow[1:]))
    kinds = "".join("p" if mix[s["clip_id"]]["kind"] == "photo" else "v" for s in out)
    assert "pp" in kinds and max(s["length"] for s in out) <= cuts.HOLD_MAX + 0.01 and any(n.startswith("The balance:") for n in b["notes"])
    ph = [s for s in out if mix[s["clip_id"]]["kind"] == "photo"]
    assert [s["clip_id"] for s in ph] == sorted(s["clip_id"] for s in ph)       # photos stay in the order taken
    again = cuts.refit(out, mix, song, offset=0.0, level="layers")              # pressed again on its own result: nothing piles up
    assert len(again["segments"]) <= len(out) + 2 and abs(again["total"] - 100.0) < 0.3


def test_storage_saved_to_a_drive_and_cleaned(journey, tmp_path):  # noqa: F811
    from iss import config, storage
    cfg = config.load()
    stories, photos = tmp_path / "Stories", tmp_path / "Photos"
    for d in (stories / "Trip - Resolve", stories / "Rough cuts", stories / "Ready to upload" / "Trip (3)", photos):
        d.mkdir(parents=True)
    (stories / "Trip.mp4").write_bytes(b"v" * 1000)
    (stories / "Trip.jpg").write_bytes(b"j" * 10)
    (stories / "Trip - Resolve" / "Trip.fcpxml").write_text("<x/>")
    (stories / "Rough cuts" / "Trip.xml").write_text("<x/>")
    (stories / "Ready to upload" / "Trip (3)" / "caption.txt").write_text("hi")
    (photos / "IMG_1.jpg").write_bytes(b"p" * 50)
    config.save({"stories_root": str(stories), "photos_root": str(photos)})
    try:
        c = TestClient(server.app)
        u = c.get("/api/storage").json()
        by = {g["key"]: g for g in u["groups"]}
        assert by["videos"]["bytes"] == 1010 and by["resolve"]["items"] == 1 and by["timelines"]["items"] == 1 and by["photos"]["bytes"] == 50
        assert by["library"]["kind"] == "kept" and by["preview"]["kind"] == "cache"
        drive = tmp_path / "Drive"
        drive.mkdir()
        assert c.post("/api/storage/save", json={"folder": str(stories)}).status_code == 400       # never into its own folders
        assert c.post("/api/storage/save", json={"folder": str(tmp_path / "nope")}).status_code == 400
        with db.session() as con:
            src = con.execute("SELECT source_root FROM clips WHERE source_root IS NOT NULL LIMIT 1").fetchone()
        if src:
            assert c.post("/api/storage/save", json={"folder": src[0]}).status_code == 400          # never onto a footage drive
        got = storage.save_all(str(drive))
        top = drive / storage.SAVE_DIR
        assert (top / "Videos" / "Trip.mp4").stat().st_size == 1000 and (top / "Resolve" / "Trip - Resolve" / "Trip.fcpxml").exists()
        assert (top / "Timelines" / "Rough cuts" / "Trip.xml").exists() and (top / "Ready to upload" / "Trip (3)" / "caption.txt").exists()
        assert (top / "Photos" / "IMG_1.jpg").exists() and list((top / "Library").glob("library *.db")) and got["copied"] == 6
        assert storage.save_all(str(drive))["copied"] == 0                                         # again: nothing new
        (stories / "New.mp4").write_bytes(b"n" * 5)                                                 # made after the save
        by = {g["key"]: g for g in c.get("/api/storage").json()["groups"]}
        assert by["videos"]["saved_items"] == 2 and by["videos"]["items"] == 3
        r = c.post("/api/storage/clean", json={"keys": ["videos", "resolve"]}).json()
        assert r["removed"] == 3 and r["kept"] == 1 and (stories / "New.mp4").exists() and not (stories / "Trip.mp4").exists()
        assert (top / "Videos" / "Trip.mp4").exists()                                               # the drive keeps its copy
        assert c.post("/api/storage/clean", json={"keys": ["library"]}).status_code == 400
        pv = config.cache_dir("preview") / "x.mp4"
        pv.write_bytes(b"x" * 10)
        assert c.post("/api/storage/clean", json={"keys": ["preview"]}).json()["freed"] >= 10 and not pv.exists()
    finally:
        config.save({"stories_root": cfg["stories_root"], "photos_root": cfg["photos_root"], "save_root": cfg.get("save_root", "")})


def test_best_parts_of_each_clip(journey):  # noqa: F811
    from iss import story
    q = [0.2] * 30 + [0.9] * 10 + [0.2] * 20          # 60 points over 60 s: the picture is best from 30 to 40 s
    clips = {1: {"id": 1, "kind": "video", "duration": 60.0, "metrics": {"quality_curve": q}},
             2: {"id": 2, "kind": "video", "duration": 60.0, "best_start": 10.0, "best_end": 14.0, "metrics": {"quality_curve": [0.5] * 60}},
             3: {"id": 3, "kind": "photo"}, 4: {"id": 4, "kind": "video", "duration": 2.0}}
    got = story.best_parts([{"clip_id": 1, "length": 4.0, "speed": 1}, {"clip_id": 2, "length": 2.0, "speed": 1},
                            {"clip_id": 3, "length": 2.0}, {"clip_id": 4, "length": 3.0, "speed": 1}], clips)
    assert got[0]["from"] in ("quality", "good") and 29.5 <= got[0]["start"] <= 36.5
    assert got[1]["from"] == "best" and 10.0 <= got[1]["start"] <= 12.0          # inside the best moment, not cut
    it = [0.0] * 40 + [0.9] * 4 + [0.0] * 16                 # sharp all through, but something happens at 40-44 s
    act = {5: {"id": 5, "kind": "video", "duration": 60.0, "metrics": {"quality_curve": [0.6] * 60, "interest_curve": it}}}
    part = story.best_parts([{"clip_id": 5, "length": 4.0, "speed": 1}], act)[0]
    assert 39.5 <= part["start"] <= 40.5
    assert got[2]["from"] == "photo" and got[3] == {"start": 0.0, "from": "whole"}
    twice = story.best_parts([{"clip_id": 2, "length": 2.0, "speed": 1}, {"clip_id": 2, "length": 2.0, "speed": 1}], clips)
    assert abs(twice[0]["start"] - twice[1]["start"]) >= 1.0                       # a clip used twice: two parts
    other = story.best_parts([{"clip_id": 2, "length": 2.0, "speed": 1}], clips, taken=[{"clip_id": 2, "start": 11.0, "length": 2.0}])
    assert abs(other[0]["start"] - 11.0) >= 1.0
    slow = story.best_parts([{"clip_id": 1, "length": 4.0, "speed": 0.5}], clips)[0]      # half speed: 2 s of film
    assert 29.5 <= slow["start"] <= 38.5
    c = TestClient(server.app)
    r = c.post("/api/clips/best-parts", json={"shots": [{"clip_id": 999999, "length": 2}]}).json()
    assert r["parts"][0]["from"] == "photo"


def test_sound_effects_after_the_end_are_left_out():
    from iss import sfx
    key = sfx.library()[0]["key"]
    gone: list = []
    got = sfx.clean([{"key": key, "at": 2.0}, {"key": key, "at": 30.0}], 10.0, gone)
    assert [e["at"] for e in got] == [2.0] and len(gone) == 1 and "30.0" in gone[0]
    assert sfx.clean([{"key": key, "at": 30.0}], 10.0) == []
    import pytest
    with pytest.raises(ValueError):
        sfx.clean([{"key": key, "at": -1.0}], 10.0)


def test_a_new_video_laid_out_for_the_editor_from_a_span_of_days(journey):  # noqa: F811
    c = TestClient(server.app)
    months = c.get("/api/footage/months").json()["months"]
    with db.session() as con:
        n_all = con.execute("SELECT COUNT(*) FROM clips WHERE recorded_at IS NOT NULL").fetchone()[0]
    assert months == sorted(months, key=lambda m: m["month"]) and sum(m["videos"] + m["photos"] for m in months) == n_all
    every = c.get("/api/find/map").json()
    none = c.get("/api/find/map", params={"start": "1999-01-01", "end": "1999-01-02"}).json()
    assert none["placed"] == 0 and none["unplaced"] == 0 and every["placed"] + every["unplaced"] > 0
    assert c.get("/api/find/map", params={"start": "soon"}).status_code == 400
    assert c.post("/api/stories/start", json={"since": "2000-01-01", "until": "2030-01-01", "track_id": 99999}).status_code in (400, 404)
    with db.session() as con:
        rows = db.rows(con.execute("SELECT id, recorded_at FROM clips WHERE kind='video' AND recorded_at IS NOT NULL ORDER BY recorded_at"))
    from iss import ingest
    days = sorted({ingest.to_dt(r["recorded_at"]).astimezone().date().isoformat() for r in rows})
    r = c.post("/api/stories/start", json={"since": days[0], "until": days[-1]})
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["clips"] >= 2 and got["from"] >= got["clips"]
    plan = c.get(f"/api/stories/{got['id']}/plan").json()
    assert plan["plan"]["unrendered"] and plan["plan"]["window"] == [days[0], days[-1]]
    listed = next(s for s in c.get("/api/stories").json() if s["id"] == got["id"])
    assert listed["unrendered"] and not listed["exists"]
    assert c.get(f"/api/stories/{got['id']}/video").status_code == 404
    assert c.post("/api/stories/start", json={"since": "1990-01-01"}).status_code == 400            # nothing shot then
    assert c.post("/api/stories/start", json={}).status_code == 400
    # the editor's changes are saved as they are made, and come back
    with db.session() as con:
        sid = con.execute("SELECT id FROM stories ORDER BY id DESC LIMIT 1").fetchone()[0]
    st = {"segs": [{"clip_id": 1, "start": 1.5, "length": 2.0, "speed": 1}], "title": "Kept"}
    assert c.put(f"/api/stories/{sid}/work", json={"state": st}).json()["saved_at"]
    assert c.get(f"/api/stories/{sid}/plan").json()["plan"]["work"]["state"] == st
    assert [s for s in c.get("/api/stories").json() if s["id"] == sid][0]["work_at"]
    assert c.put(f"/api/stories/{sid}/work", json={"state": {"segs": "x"}}).status_code == 400
    assert c.put("/api/stories/999999/work", json={"state": st}).status_code == 404
    c.delete(f"/api/stories/{sid}/work")
    assert "work" not in c.get(f"/api/stories/{sid}/plan").json()["plan"]


def test_a_set_of_photos_as_a_walk_with_the_person_whole(journey, monkeypatch):  # noqa: F811
    import numpy as np
    from iss import trip

    def frame(x=None, w=6, tall=30):
        f = np.full((60, 160), 120.0) + np.random.default_rng(3).normal(0, 2, (60, 160))
        if x is not None:
            f[max(0, 56 - tall):56, max(0, x):x + w] = 20.0
            f[max(0, 56 - tall):56, max(0, x):x + w:2] = 40.0
        return f
    with db.session() as con:
        ids = [r["id"] for r in db.rows(con.execute("SELECT id FROM clips WHERE kind='photo' ORDER BY id LIMIT 6"))]
    assert len(ids) == 6
    seen = dict(zip(ids, [frame(), frame(77), frame(100), frame(120), frame(140), frame()]))   # out from the middle to the right
    with db.session() as con:
        paths = {r["path"]: r["id"] for r in db.rows(con.execute(f"SELECT id, path FROM clips WHERE id IN ({','.join('?' * 6)})", ids))}
    monkeypatch.setattr(trip, "_small", lambda path: seen.get(paths.get(path)))
    c = TestClient(server.app)
    got = c.post("/api/photos/walk", json={"sets": [ids, ids[:2], [ids[0], ids[5], ids[0]]]}).json()["sets"]
    assert got[0] == {"walk": ids[1:5], "hero": ids[1], "way": "out"}        # only the frames the person is whole in, in order
    assert got[1] is None and got[2] is None                                 # too few frames; nobody in them


def test_a_muted_shot_keeps_its_mark_and_plays_without_camera_sound(journey):  # noqa: F811
    with db.session() as con:
        vids = db.rows(con.execute("SELECT id FROM clips WHERE kind='video' AND verdict='keep' ORDER BY recorded_at LIMIT 3"))
        sid = con.execute("INSERT INTO stories(shoot_id, title, path, duration, track_id, plan) VALUES (NULL, 'M', '/nowhere/m.mp4', 5, NULL, ?)",
                          (db.dumps({"title": "M", "scenes": [{"label": "A", "segments": [{"clip_id": vids[0]["id"], "start": 0, "length": 1.5}]}]}),)).lastrowid
    edit = {"segments": [{"clip_id": v["id"], "start": 0.0, "length": 1.5, "mute": i == 1} for i, v in enumerate(vids)]}
    plan = story.plan_from_edit(sid, edit)
    shots = _shots(plan)
    assert [bool(s.get("mute")) for s in shots] == [False, True, False]


def test_recommended_chapters_are_laid_out_for_the_editor(journey):  # noqa: F811
    from iss import recommend
    c = TestClient(server.app)
    chs = c.get("/api/recommend").json()["chapters"]
    assert chs, "the journey library holds at least one trip"
    assert chs == sorted(chs, key=lambda x: x["since"], reverse=True)
    for ch in chs:
        assert ch["since"] <= ch["until"] and 1 <= ch["days"] <= recommend.MAX_DAYS and ch["videos"] >= 2
    assert c.post("/api/recommend/make", json={"key": "1999-01-01_1999-01-02"}).status_code == 404
    if chs:
        got = c.post("/api/recommend/make", json={"key": chs[0]["key"], "music": False}).json()
        assert got["id"] and got["title"] == chs[0]["title"]
        again = {x["key"]: x for x in c.get("/api/recommend").json()["chapters"]}[chs[0]["key"]]
        assert [m["id"] for m in again["made"]] == [got["id"]] and not again["made"][0]["rendered"]


def test_capacity_rings_and_opening_only_listed_drives(journey):  # noqa: F811
    c = TestClient(server.app)
    cap = c.get("/api/storage/capacity").json()
    assert cap["disks"], "the disk the app keeps its data on is always listed"
    for d in cap["disks"]:
        assert d["total"] > 0 and 0 <= d["used"] <= d["total"] and d["app"] + d["footage"] <= d["used"]
    light = c.get("/api/storage/capacity?light=1").json()
    assert light["disks"][0]["path"] == cap["disks"][0]["path"] and light["disks"][0]["app"] == 0
    assert c.post("/api/storage/open", json={"path": "/definitely/not/a/drive"}).status_code == 400


def test_render_estimate_learns_from_renders_made_here(journey):  # noqa: F811
    import json
    from iss import config, story
    f = config.app_dir() / "render_times.json"
    f.unlink(missing_ok=True)
    first = story.render_estimate(60, 10)
    assert first["renders"] == 0 and first["low"] < first["seconds"] < first["high"] and "first guess" in first["basis"]
    f.write_text(json.dumps([{"seconds": 60, "shots": 10, "wall": 64, "px": 1920 * 1080, "fps": 30, "gpu": first["basis"].find("graphics") >= 0}] * 3))
    learnt = story.render_estimate(60, 10)
    assert learnt["renders"] == 3 and abs(learnt["seconds"] - 64) <= 2 and "last 3 renders" in learnt["basis"]
    assert story.render_estimate(120, 10)["seconds"] > learnt["seconds"] and story.render_estimate(60, 40)["seconds"] > learnt["seconds"]
    r = TestClient(server.app).post("/api/render/estimate", json={"seconds": 60, "shots": 10}).json()
    assert r["seconds"] == learnt["seconds"]
    f.unlink()
