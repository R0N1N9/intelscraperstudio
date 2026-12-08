"""The trip vlog: one rule-based edit of a whole trip. A made-up trip to three places and a last day that was only
photographed, on two devices, one with its clock three hours off, cut to a song with a quiet opening, a dropout,
two drops and a breakdown."""
import re
import json
import subprocess
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from fastapi.testclient import TestClient

from iss import config, db, ingest, jobs, places, server, shape, story, trip
from tests.conftest import make_clip, synth_song

PLACES = {"A": (19.72, -155.08, datetime(2025, 3, 1, 10, 0, tzinfo=timezone.utc)),      # Hilo
          "B": (19.42, -155.29, datetime(2025, 3, 1, 15, 0, tzinfo=timezone.utc)),      # the volcano
          "C": (20.89, -156.47, datetime(2025, 3, 2, 11, 0, tzinfo=timezone.utc))}      # Maui, the next day
LAST_DAY = datetime(2025, 3, 4, 12, 0, tzinfo=timezone.utc)     # photographed, never filmed
SKEW = timedelta(hours=3)       # the camera's clock runs this far behind
NAMES = {"A": "Hilo", "B": "Hawai'i Volcanoes National Park", "C": "Kahului"}
# the song, a second at a time: 8 s quiet, 7 s of groove, 1 s of silence, a drop, 8 s of breakdown, a bigger drop
ENERGY = [0.15] * 8 + [0.6] * 7 + [0.0] + [0.9] * 32 + [0.2] * 8 + [1.0] * 48


def _hash(n: int) -> str:
    rng = np.random.default_rng(n)
    return "".join(f"{int(x):x}" for x in rng.integers(0, 16, 16))


@pytest.fixture()
def journey(home):
    """The catalog of that trip. The files are empty stand-ins: the plan is made from the catalog alone."""
    files = home / "trip"
    files.mkdir()
    rows, n = [], 0

    def add(name, kind, camera, when, gps=None, focal=None, same_as=None, steady=0, verdict="keep", dur=12.0, fps=None, score=None):
        nonlocal n
        n += 1
        p = files / name
        p.write_bytes(b"x")
        meta = {"rotation": 0, **({"focal_35mm": focal} if focal else {}), **({"altitude_m": 80} if camera == "FC3582" else {})}
        rows.append((n, 1, f"h{n}", name, str(p), kind, camera, dur if kind == "video" else None, 1920, 1080, when.isoformat(),
                     gps[0] if gps else None, gps[1] if gps else None, json.dumps(meta), "analyzed", score or 70 + n % 7, verdict,
                     json.dumps({"focus": 70 + n % 9, "steady": steady, "light": 60 + n % 11, "movement_px": 0.5}),
                     3.0 if kind == "video" else None, 9.0 if kind == "video" else None, _hash(same_as or n), fps))
        return n

    for key, (lat, lon, at) in PLACES.items():
        for i in range(3):      # the drone: GPS, the right time, 30 frames a second
            add(f"DJI_{key}{i}.MP4", "video", "FC3582", at + timedelta(minutes=20 * i), (lat + 0.001 * i, lon), steady=70 + 9 * i, fps=30.0)
        for i in range(16):     # the camera: no GPS, a clock three hours behind, a steadiness reading of nothing, 60 frames a second
            add(f"C{key}{i:02d}.MP4", "video", "ILCE-7C", at - SKEW + timedelta(minutes=3 + 3 * i), focal=(20, 35, 50, 85, 24, 105, 35, 28)[i % 8],
                verdict="reject" if i == 2 else "keep", fps=59.94)
        for i in range(4):
            add(f"P{key}{i}.JPG", "photo", "ILCE-7C", at - SKEW + timedelta(minutes=5 + 9 * i), focal=35, score=80 + i)
    twin = add("CC_twin.MP4", "video", "ILCE-7C", PLACES["C"][2] - SKEW + timedelta(minutes=52), focal=35, same_as=rows[-5][0], fps=59.94)
    for i in range(6):          # a burst at the volcano: someone walks into the frame, a second a frame
        add(f"BURST{i}.JPG", "photo", "ILCE-7C", PLACES["B"][2] - SKEW + timedelta(minutes=30, seconds=i), focal=24, score=90)
    for i in range(5):          # the last day: photos only
        add(f"PD{i}.JPG", "photo", "ILCE-7C", LAST_DAY - SKEW + timedelta(minutes=10 * i), focal=35, score=75)
    beats = [round(0.5 * i, 3) for i in range(208)]
    song = files / "Artist - Away.mp3"
    song.write_bytes(b"x")
    with db.session() as con:
        con.execute("INSERT INTO shoots(id, name, started_at) VALUES (1, 'Hawaii', ?)", (PLACES["A"][2].isoformat(),))
        con.executemany("""INSERT INTO clips(id, shoot_id, hash, src_name, path, kind, camera, duration, width, height, recorded_at, lat, lon,
                           meta, status, score, verdict, metrics, best_start, best_end, dhash, fps) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", rows)
        con.execute("INSERT INTO tracks(id, path, folder, title, duration, bpm, beats, energy, sections, status, tags) VALUES (1,?,?,?,?,?,?,?,?,'analyzed',?)",
                    (str(song), str(files), "Away", 104.0, 120.0, json.dumps(beats), json.dumps(ENERGY), json.dumps([]),
                     json.dumps({"title": "Away", "artist": "Artist"})))
    return {"twin": twin, "ids": [r[0] for r in rows], "rows": rows}


def _shots(plan):
    return [s for sc in plan["scenes"] for s in sc["segments"]]


def _when(journey, offsets):
    """Each file's true time: what its device wrote, set right by that device's clock offset."""
    return {r[3]: ingest.to_dt(r[10]).timestamp() + offsets.get(r[6], 0.0) for r in journey["rows"]}


def test_a_trip_is_cut_by_the_rules(journey):
    plan = trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False)
    shots = _shots(plan)
    film = [s for s in shots if s["kind"] == "video"]
    assert plan == trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False)       # the same footage, the same edit
    assert plan["style"] == "trip" and plan["render"]["loudness"] == -13.0 and plan["render"]["music_in"] == "quick"
    assert plan["render"]["shutter"] is True and story.photo_style_of(plan) == "card"

    # the song was read for its own shape, and the trip is laid onto it
    song = plan["trip"]["song"]
    assert song["read_from"] == "loudness" and song["intro"] == [0, 16] and [d["beat"] for d in song["drops"]] == [32, 112]
    assert song["breakdowns"] == [[96, 112]] and song["dropouts"] == [[30, 32]]
    assert [(s["role"], s["beats"]) for s in plan["trip"]["sections"]] == [("intro", 16), ("groove", 16), ("drop", 64), ("breakdown", 16), ("drop", 96)]
    assert all(s["filled"] == s["beats"] for s in plan["trip"]["sections"])       # every part of the song is filled exactly
    assert [s["beats"] for s in shots if s["role"] == "intro"] == [16]            # a long hold through the quiet opening
    # a shot that leads into a drop gives its last two beats to four quick cuts
    whole = lambda role: [a["beats"] + (2 if b.get("jump") == 1 else 0) for a, b in zip(film, [*film[1:], {}]) if a["role"] == role and not a.get("jump")]  # noqa: E731
    assert all(n == 8 for n in whole("breakdown")) and all(n == 4 for n in whole("groove"))
    assert all(s["beats"] <= 4 for s in film[:-1] if s["role"] == "drop") and film[-1]["beats"] >= 8      # four beats a shot in a drop; the last is held

    # every cut is on the frame nearest its half-beat, and the frames add up to the song
    assert story.frame_counts([s["length"] for s in shots]) == [s["frames"] for s in shots]
    f = 0
    for s in shots[:-1]:
        f += s["frames"]
        assert min(abs(f / 30 - 0.25 * k) for k in range(417)) <= 1 / 30 + 1e-9
    assert abs(plan["duration"] - 104.0) < 0.04 and sum(s["beats"] for s in shots) == 208

    # the dropout: the shot before it fades to black across the silence, and the next cuts in hard as the music returns
    dipped = [s for s in shots if s.get("dip")]
    assert len(dipped) == 1 and dipped[0]["dip"] == 1.0 and dipped[0]["tone"] == "black" and dipped[0]["section"] == "groove"
    at = lambda s: sum(x["frames"] for x in shots[:shots.index(s)]) / 30  # noqa: E731
    back = shots[shots.index(dipped[0]) + 1]
    assert at(back) == 16.0 and not back.get("rise") and back["section"] == "drop 1"
    # the title is on the first drop, which this song has at beat 32 and not where a section map would put it
    titled = [s for s in shots if any(w["role"] == "title" for w in s.get("words") or [])]
    assert titled == [back] and back["words"][0] == {"text": "Hawaiʻi", "role": "title", "place": "center", "at": 0.0, "hold": 2.0}

    # the camera's clock was three hours behind: found, written down, and everything runs in the order it happened
    assert plan["trip"]["offsets"] == {"FC3582": 0.0, "ILCE-7C": 10800.0}
    assert plan["trip"]["flat_steady"] == ["ILCE-7C"] and any("clock was 3 h behind" in n for n in plan["notes"])
    when = _when(journey, plan["trip"]["offsets"])
    labels = [sc["label"] for sc in plan["scenes"]]
    assert [x for i, x in enumerate(labels) if not i or labels[i - 1] != x][:3] == list(NAMES.values())
    for s in film[:-1]:     # a clip sits with the place it was really filmed at
        assert s["place"] == NAMES[re.search(r"([ABC])[0-9_]", s["name"]).group(1)], s["name"]
    for sc in plan["scenes"][:-1]:
        vids = [s for s in sc["segments"] if s["kind"] == "video"]
        if vids and (sc is plan["scenes"][0] or labels[plan["scenes"].index(sc) - 1] != sc["label"]):
            assert vids[0]["aerial"] and vids[0]["why"].startswith("opens the place")        # each place opens from the air
            vids = vids[1:]
        times = [when[s["name"]] for s in vids]
        assert times == sorted(times), sc["label"]                                           # then strictly as filmed
    order = [when[s["name"]] for s in film[:-1] if not s["why"].startswith("opens the place")]
    assert order == sorted(order)                                                            # and so does the whole vlog

    # a subject is used once, and the same shot taken twice goes in once
    once = [s for s in shots if not s.get("jump")]          # quick cuts show the same shot again, jumped forward
    assert len({s["dup_group"] for s in once}) == len(once) and len({s["clip_id"] for s in once}) == len(once)
    assert not ({"CC_twin.MP4", "CC15.MP4"} <= {s["name"] for s in shots})

    # film is the edit: photos take 5% of the time at most
    mix = plan["trip"]["mix"]
    photos = [s for s in shots if s["kind"] == "photo"]
    assert mix["photo"] <= 0.08 and mix["camera"] > 0.5 and 0.1 <= mix["drone"] <= 0.4 and plan["trip"]["photos"] == len(photos) > 0
    heroes, run = [s for s in photos if s.get("hero")], [s for s in photos if s.get("burst")]
    assert 1 <= len(heroes) <= 3 and len({s["place"] for s in heroes}) == len(heroes) and all(s["beats"] == 2 for s in heroes)
    # the burst of six gave one frame, its middle one (nothing was opened to look), and it is the best photo there is
    assert [s["name"] for s in shots if s["name"].startswith("BURST")] == ["BURST3.JPG"] and "burst of 6" in next(s for s in shots if s["name"] == "BURST3.JPG")["why"]
    assert any("1 burst of photos" in n and "5 other frames left out" in n for n in plan["notes"])
    # the last day was only photographed: its photos run straight before the close, the first and the last held two
    # beats and the ones between half a beat each
    assert len(run) >= 2 and all(s["name"].startswith("PD") for s in run) and run[0]["beats"] == run[-1]["beats"] == 2
    assert shots[-len(run) - 1:-1] == run and all(s["beats"] == 0.5 and s["frames"] in (7, 8) for s in run[1:-1])
    # and the video closes on the strongest shot of the last part that was filmed
    assert shots[-1]["why"].startswith("the close: the strongest shot of the last part of the trip") and shots[-1]["kind"] == "video"
    assert shots[-1]["place"] == NAMES["C"]
    credits = shots[-1]["words"][-1]
    assert credits["role"] == "credits" and "Music: Away — Artist" in credits["text"] and "March 1 – 4, 2025" in credits["text"]

    # slow motion: only film shot at 50 frames a second or more, where the song is quiet, on the first shot of a
    # drop, after the dip and at the close; and the footage it needs lies inside the clip
    fps = {r[3]: r[21] for r in journey["rows"]}
    slowed = [s for s in film if s.get("speed")]
    assert slowed and all(s["speed"] == 0.5 and fps[s["name"]] >= 59.9 for s in slowed) and plan["trip"]["slow"] == len(slowed)
    for s in film:
        quiet = s["role"] in ("intro", "breakdown") or s is back or s is film[-1] or (s["role"] == "drop" and s["section"] != shots[shots.index(s) - 1]["section"])
        assert bool(s.get("speed")) == (quiet and fps[s["name"]] >= 59.9 and not s.get("jump")), s["name"]      # quick cuts play as filmed
        assert s["start"] >= 0 and s["start"] + s["length"] * s.get("speed", 1) <= 12.0 + 1e-6
    assert any(s["role"] == "breakdown" for s in slowed) and not any(s.get("speed") for s in film if s["aerial"])

    # captions name the place, one a scene at most
    for sc in plan["scenes"]:
        assert sum(1 for s in sc["segments"] for w in s.get("words") or [] if w["role"] == "stamp") <= 1
    assert any(w["text"].startswith("Hilo · March 1") for s in shots for w in s.get("words") or [])
    assert plan["trip"]["shots"] == len(shots) < plan["trip"]["files"]         # it curates: most of the footage stays out
    # each shot says why it is in, which subject it is and which part of the song it fills
    assert all(s["why"] and s["dup_group"] and s["section"] and s["frames"] and isinstance(s["score"], (int, float)) for s in shots)


def test_the_pieces_of_the_trip_rules(journey, monkeypatch):
    with db.session() as con:
        clips = db.rows(con.execute("SELECT * FROM clips"))
    flat = trip.flat_steady(clips)
    turned_down = next(c for c in clips if c["src_name"] == "CA02.MP4")
    assert flat == {"ILCE-7C"} and not story._usable(turned_down) and trip.usable(turned_down, flat)
    assert not trip.usable({**turned_down, "user_verdict": "reject"}, flat)          # your own no still stands
    m = turned_down["metrics"]
    assert trip.quality(turned_down, flat) == round((0.42 * m["focus"] + 0.20 * m["light"]) / 0.62, 1)
    assert [trip.scale_of(c) for c in clips if c["src_name"] in ("DJI_A0.MP4", "CA00.MP4", "CA01.MP4", "CA03.MP4")] == [0, 0, 1, 2]
    # a clock that is right is left alone, and a shift is not believed on thin evidence
    drone = [c for c in clips if c["camera"] == "FC3582"]
    assert trip.clock_offsets(drone) == {"FC3582": 0.0}
    assert trip.clock_offsets(drone + [c for c in clips if c["camera"] == "ILCE-7C"][:2])["ILCE-7C"] == 0.0
    # a name for a position, from files that ship with the app
    assert places.nearest(19.72, -155.08)["name"] == "Hilo" and places.nearest(0.0, -30.0) is None
    # a whip-pan and a blur inside the best moment are stepped around, and a slid in-point is checked the same way
    move = np.array([1.0] * 30 + [40.0, 45.0] + [1.0] * 40)
    sharp = np.array([100.0] * 60 + [20.0] * 4 + [100.0] * 8)
    assert list(np.flatnonzero(trip.rough(move, sharp))) == [30, 31, 60, 61, 62, 63]
    monkeypatch.setattr(trip, "probe", lambda path, a, span, rate=6: (move, sharp))
    seen = {}
    clip = {"id": 7, "path": "x", "duration": 12.0, "best_start": 3.0, "best_end": 9.0, "kind": "video"}
    start, bad = trip.calm_start(clip, 4.0, seen=seen)
    assert bad == 0 and (start + 4.0 <= 1.0 + 30 / 6 + 1e-6 or 1.0 + 32 / 6 <= start <= 1.0 + 36 / 6)
    assert trip.stays_calm(clip, start, 4.0, seen) and not trip.stays_calm(clip, 4.0, 4.0, seen)      # 4 to 8 s holds the whip-pan
    assert not trip.stays_calm(clip, 9.0, 4.0, seen) and trip.stays_calm(clip, 2.0, 4.0, None)        # past the end; never looked at
    # too little footage, or no song: it says so, and the standard cut stands in
    with pytest.raises(ValueError, match="too little footage"):
        trip.plan_trip(clip_ids=journey["ids"][:3], look=False)
    with pytest.raises(ValueError, match="of that length"):      # eight clips cannot carry a hundred seconds
        trip.plan_trip(clip_ids=journey["ids"][:8], target=100, look=False)
    got = trip.plan_or(lambda: {"notes": []}, clip_ids=journey["ids"][:3], look=False)
    assert got["notes"] == ["Not cut as a trip vlog: There is too little footage here for a trip vlog. The standard cut was used"]


def test_the_song_gives_the_places_for_shots():
    song = {"n": 208, "intro": [0, 16], "drops": [{"beat": 32, "strength": 1.0}, {"beat": 112, "strength": 3.0}],
            "breakdowns": [[96, 112]], "dropouts": [[30, 32]]}
    slots = trip.slots_of(song, 208)
    assert slots[0] == {"a": 0, "b": 32, "part": "intro", "kind": "intro", "phrase": True, "after_dip": False, "dip": 0}
    assert [(s["a"] // 2, s["b"] // 2) for s in slots[1:5]] == [(16, 20), (20, 24), (24, 28), (28, 32)] and slots[4]["dip"] == 2
    assert slots[5]["part"] == "drop 1" and slots[5]["after_dip"] and slots[5]["phrase"] and not slots[6]["phrase"]
    assert [(s["a"] // 2, s["b"] // 2) for s in slots if s["kind"] == "breakdown"] == [(96, 104), (104, 112)]
    assert slots[-1]["final"] and slots[-1]["b"] == 416 and slots[-1]["b"] - slots[-1]["a"] == 16      # the last shot is held
    assert all(a["b"] == b["a"] for a, b in zip(slots, slots[1:]))
    assert len(trip.slots_of(song, 208, scale=2)) < len(slots)             # twice as long a shot when the footage is thin
    slow = trip.slots_of({"n": 64, "intro": None, "drops": [], "breakdowns": [], "dropouts": []}, 64, period=0.65)
    assert {s["kind"] for s in slow} == {"groove"} and slow[0]["b"] - slow[0]["a"] == 4       # a slow song: two beats a shot in the groove
    assert trip.half_time([0.0, 0.5, 1.0], 3) == 0.75 and trip.half_time([0.0, 0.5, 1.0], 8) == 2.0
    assert trip.share_out([1, 1, 4], [5, 1, 9], 9) == [2, 1, 6] and trip.share_out([1, 1], [1, 1], 5) == [1, 1]


def test_the_biggest_part_of_the_trip_starts_on_the_strongest_drop(journey):
    """The volcano gets far more film than anywhere else. The order of the trip does not change, but the song's
    second, stronger drop is where the volcano starts."""
    with db.session() as con:
        con.execute("DELETE FROM clips WHERE src_name LIKE 'CA%' AND src_name > 'CA05.MP4'")
        con.execute("DELETE FROM clips WHERE src_name LIKE 'CC%' AND src_name > 'CC05.MP4'")
        con.execute("UPDATE clips SET score = 95 WHERE src_name LIKE 'CB%' OR src_name LIKE 'DJI_B%'")
    plan = trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False)
    shots = _shots(plan)
    labels = [sc["label"] for sc in plan["scenes"]]
    assert [x for i, x in enumerate(labels) if not i or labels[i - 1] != x][:3] == list(NAMES.values())     # still in the order it happened
    first_b = next(s for s in shots if s["place"] == NAMES["B"])
    at = sum(x["frames"] for x in shots[:shots.index(first_b)]) / 30
    assert at in (16.0, 56.0) and first_b["aerial"]            # on a drop: 16 s or 56 s in
    assert any("starts on the song's" in n for n in plan["notes"])
    # the last day was only photographed, so the video may close back at the volcano, the trip's strongest moment
    assert plan["scenes"][-1]["label"] == "The close" and shots[-1]["place"] == NAMES["B"]
    assert "back to the strongest moment" in shots[-1]["why"] and shots[-1]["clip_id"] not in {s["clip_id"] for s in shots[:-1]}
    assert any(w["role"] == "credits" for w in shots[-1]["words"])


def test_one_frame_of_a_burst_where_the_person_is_nearest_the_middle():
    def frame(x=None, w=6, blur=False, tall=30):
        f = np.full((60, 160), 120.0) + np.random.default_rng(3).normal(0, 2, (60, 160))
        if x is not None:
            f[max(0, 56 - tall):56, max(0, x):x + w] = 20.0 if not blur else 100.0
            if not blur:
                f[max(0, 56 - tall):56, max(0, x):x + w:2] = 40.0        # detail: a sharp figure
        return f
    walk = [frame(), frame(-3), frame(30), frame(77), frame(120), frame(157), frame()]     # in from the left, across, out to the right
    assert trip.burst_frame(walk) == 3                                    # the frame where they stand in the middle
    assert trip.burst_frame([frame(), frame(-3), frame(157), frame()]) is None             # only ever half in the frame
    assert trip.burst_frame([frame(), frame(77, tall=56), frame(), frame()]) is None       # head off the top: not the whole person
    assert trip.burst_frame([frame(), frame(12), frame(20), frame()]) is None              # whole, but never near the middle
    assert trip.burst_frame([frame(), frame(77, w=3, tall=4), frame(), frame()]) is None   # a speck is not a person
    assert trip.burst_walk(walk) == {"hero": 3, "walk": [2, 3], "way": "in"}               # in to the middle; the half-in frame is not part of it
    assert trip.burst_walk([frame(), frame(77), frame(100), frame(120), frame(140), frame()]) == {"hero": 1, "walk": [1, 2, 3, 4], "way": "out"}
    assert trip.burst_frame([frame(), frame(40, w=100, tall=58), frame(), frame()]) is None      # filling the lens
    assert trip.burst_frame([frame(), frame(60), frame(77, blur=True), frame(100), frame()]) in (1, 3)     # the blurred one is never taken
    assert trip.burst_frame([frame(), frame(), frame()]) is None and trip.burst_frame([frame(77)]) is None
    k = lambda i, t, cam="A": {"id": i, "t": t, "c": {"camera": cam, "path": "x"}}  # noqa: E731
    runs = trip.bursts_of([k(1, 0), k(2, 1), k(3, 2), k(4, 3), k(5, 60), k(6, 61), k(7, 100, "B"), k(8, 101, "B"), k(9, 102, "B"), k(10, 103, "B")])
    assert [[x["id"] for x in r] for r in runs] == [[1, 2, 3, 4], [7, 8, 9, 10]]      # four or more, one device, seconds apart
    assert trip.keep_of_burst(runs[0], look=False)["id"] == 3


def test_raw_photos_stay_out(journey):
    with db.session() as con:
        con.execute("UPDATE clips SET src_name = 'PD0.ARW' WHERE src_name = 'PD0.JPG'")
    plan = trip.plan_trip(shoot_id=1, look=False)
    assert "PD0.ARW" not in {s["name"] for s in _shots(plan)} and "1 RAW photo(s) left out; the developed ones were used" in plan["notes"]
    assert any(s["name"].startswith("PD") for s in _shots(plan))


def test_a_song_that_never_drops_still_gets_its_own_shape(journey):
    with db.session() as con:
        con.execute("UPDATE tracks SET energy = ?", (json.dumps([0.6] * 104),))
    plan = trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False)
    shots = _shots(plan)
    assert [(s["role"], s["beats"]) for s in plan["trip"]["sections"]] == [("groove", 208)] and not plan["trip"]["song"]["drops"]
    assert not any(s.get("dip") for s in shots) and any(w["role"] == "title" for w in shots[0].get("words") or [])
    assert not any(s.get("speed") for s in shots[1:-1])        # nothing quiet to slow down for


def test_trip_vlog_is_the_default_and_jobs_say_when_they_were_lost(journey, monkeypatch):
    assert config.load()["story_style"] == "trip" and list(story.STYLES)[0] == "trip"
    raw = json.loads(config.config_path().read_text())
    raw.pop("trip_style")
    config.config_path().write_text(json.dumps({**raw, "story_style": "cinematic"}))
    assert config.load()["story_style"] == "trip"            # settings saved before the style existed move over once
    config.save({"story_style": "cinematic"})
    assert config.load()["story_style"] == "cinematic"       # chosen again, it stays
    config.save({"story_style": "trip"})
    made = {}
    monkeypatch.setattr(story, "render_story", lambda plan, progress=None: made.setdefault("plan", plan) and {"id": 1})
    monkeypatch.setattr(trip, "calm_start", lambda c, need, look=True, rate=6, seen=None: (1.0, 0))
    with TestClient(server.app) as c:
        assert c.put("/api/config", json={"story_style": "holiday"}).status_code == 400
        assert c.post("/api/find/story", json={"ids": [99999]}).status_code == 400
        job = c.post("/api/find/story", json={"ids": journey["ids"], "title": "Hawaiʻi"}).json()      # planned in the job, not in the request
        for _ in range(200):
            j = c.get(f"/api/jobs/{job['id']}").json()
            if j["status"] in jobs.FINISHED:
                break
            import time
            time.sleep(0.05)
        assert j["status"] == "done", j
        assert made["plan"]["style"] == "trip" and made["plan"]["title"] == "Hawaiʻi"
        made.clear()
        job = c.post("/api/find/story", json={"ids": journey["ids"], "style": "cinematic", "music": False}).json()
        for _ in range(200):
            j = c.get(f"/api/jobs/{job['id']}").json()
            if j["status"] in jobs.FINISHED:
                break
            time.sleep(0.05)
        assert made["plan"].get("style") != "trip"           # the other styles are still there to choose
        # a cut written out shot by shot keeps its scenes
        ids = journey["ids"]
        cut = story.plan_from_edit(None, {"segments": [{"clip_id": ids[0], "start": 3, "length": 2, "scene": "Hilo"},
                                                      {"clip_id": ids[1], "start": 3, "length": 2, "scene": "Hilo"},
                                                      {"clip_id": ids[30], "start": 3, "length": 2, "scene": "The volcano"}]})
        assert [(sc["label"], len(sc["segments"])) for sc in cut["scenes"]] == [("Hilo", 2), ("The volcano", 1)]
        own = story.plan_from_edit(None, {"segments": [{"clip_id": ids[0], "start": 3, "length": 2}, {"clip_id": ids[30], "start": 3, "length": 2}]})
        assert len(own["scenes"]) == 2
        # a job that was going when the app stopped is listed as lost after the restart
        (config.app_dir() / "jobs.json").write_text(json.dumps([{"id": "gone123456", "kind": "story", "title": "Video · Hawaiʻi", "started": 5.0}]))
        jobs._recalled.discard(str(config.app_dir()))
        lost = c.get("/api/jobs/gone123456").json()
        assert lost["status"] == "lost" and "Start it again" in lost["error"]
        assert json.loads((config.app_dir() / "jobs.json").read_text()) == []


def _probe(path, *entries):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries", ":".join(entries),
                          "-of", "json", str(path)], capture_output=True, text=True).stdout
    return json.loads(out)


def test_twenty_cuts_do_not_drift_and_the_mix_is_levelled(home, tmp_path):
    clip = tmp_path / "src.mp4"
    make_clip(clip, "testsrc2=s=640x360:r=30:d=14", d=14)
    song = tmp_path / "song.wav"
    synth_song(song, 112.5, 16)                   # a beat every 16 frames
    segs = [{"clip_id": 1, "name": "src.mp4", "kind": "video", "path": str(clip), "start": round(0.4 * i, 3), "length": 0.533, "log": False}
            for i in range(20)]
    assert story.frame_counts([0.533] * 20) == [16] * 20 and story.frame_counts([0.5, 0.52, 0.52]) == [15, 16, 15]
    plan = {"scenes": [{"label": "A", "segments": segs}], "track": {"id": 1, "title": "s", "path": str(song), "offset": 0.0},
            "tracks": [{"id": 1, "title": "s", "path": str(song), "offset": 0.0, "start": 0.0, "end": None}],
            "render": {"aspect": "16:9", "music_amount": "full", "camera_sound": True, "music_in": "quick", "music_out": "soft", "loudness": -13.0}}
    out = tmp_path / "out.mp4"
    total, n, skipped = story._cut(plan, out)
    got = _probe(out, "stream=nb_read_frames", "format=duration")
    assert n == 20 and not skipped and int(got["streams"][0]["nb_read_frames"]) == 320       # not 340: no frame added at each cut
    assert abs(total - 320 / 30) < 1e-6 and abs(float(got["format"]["duration"]) - 320 / 30) < 0.05
    heard = subprocess.run(["ffmpeg", "-v", "info", "-nostats", "-i", str(out), "-af", "ebur128=peak=true", "-f", "null", "-"],
                           capture_output=True, text=True).stderr
    tail = heard[heard.rindex("Summary:"):]
    loud = float(tail.split("I:")[1].split("LUFS")[0])
    peak = float(tail.split("Peak:")[1].split("dBFS")[0])
    assert -15.5 <= loud <= -10.5 and peak <= -1.0, tail
