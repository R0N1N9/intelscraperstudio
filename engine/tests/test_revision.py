"""Tests for the Phase 1-3 revisions: .cube LUTs, smart crop, cached parallel render,
loudnorm/ducking, Style DNA + closed-loop feedback, and UI integrity."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import cv2
import numpy as np

from iss import compose, config, db, luts, media, story, style


def _make_video(path: Path, seconds: float = 2.0, w: int = 320, h: int = 180, audio: bool = True) -> Path:
    cmd = [media.tool("ffmpeg"), "-v", "error", "-y",
           "-f", "lavfi", "-i", f"testsrc2=size={w}x{h}:rate=30:duration={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    if audio:
        cmd += ["-c:a", "aac", "-shortest"]
    cmd.append(str(path))
    subprocess.run(cmd, check=True)
    return path


def _make_song(path: Path, seconds: float = 6.0) -> Path:
    subprocess.run([media.tool("ffmpeg"), "-v", "error", "-y",
                    "-f", "lavfi", "-i", f"sine=frequency=220:duration={seconds}",
                    "-c:a", "pcm_s16le", str(path)], check=True)
    return path


import pytest


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("ISS_HOME", str(tmp_path / "iss_home"))


def test_luts_generation_override_and_render(tmp_path):
    assert luts.profile_key("S-Log3") == "slog3"
    assert luts.profile_key("D-Log M (likely)") == "dlogm"
    assert luts.profile_key("Standard") is None

    p = luts.lut_path("S-Log3")
    assert p is not None and p.is_file()
    txt = p.read_text(encoding="utf-8")
    assert "LUT_3D_SIZE 17" in txt
    assert len([ln for ln in txt.splitlines() if ln and not ln.startswith(("#", "TITLE", "LUT_", "DOMAIN_"))]) == 17 ** 3

    # User .cube override takes precedence
    custom_dir = tmp_path / "my_luts"
    custom_dir.mkdir()
    custom = custom_dir / "slog3.cube"
    luts.write_cube(custom, "slog3", size=5)
    config.save({"lut_root": str(custom_dir)})
    assert luts.lut_path("S-Log3") == custom

    # Verify FFmpeg lut3d executes cleanly on a real log segment
    clip = _make_video(tmp_path / "slog.mp4", seconds=1.2)
    out = tmp_path / "out.mkv"
    seg = {"clip_id": 1, "name": "slog.mp4", "kind": "video", "path": str(clip),
           "start": 0.0, "length": 1.0, "log": True, "color_profile": "S-Log3"}
    story._render_segment(seg, out, 0.0, 0.0, {"aspect": "16:9", "fps": 30}, frames=30)
    assert out.is_file() and out.stat().st_size > 1000


def test_smart_crop_and_compose_subject_persistence():
    # compose.add_to persists subject coordinates
    m: dict = {}
    compose.add_to(m, [], {"score": 82, "notes": ["Subject sits on a third"],
                           "good": ["Subject sits on a third"], "bad": [], "subject": [0.25, 0.45]})
    assert m["subject"] == [0.25, 0.45]

    # _fit_filter uses subject coordinates for 9:16 and 1:1
    vf_vert = story._fit_filter(1080, 1920, [0.25, 0.5])
    assert "clip(iw*0.2500-1080/2,0,iw-1080)" in vf_vert
    vf_center = story._fit_filter(1080, 1920, None)
    assert "crop=1080:1920,setsar=1" in vf_center


def test_segment_cache_and_audio_mix(tmp_path, monkeypatch):
    c1 = _make_video(tmp_path / "a.mp4", seconds=2.0)
    c2 = _make_video(tmp_path / "b.mp4", seconds=2.0)
    song = _make_song(tmp_path / "song.wav", seconds=6.0)
    plan = {
        "title": "CacheTest",
        "started_at": "2025-06-01T12:00:00+00:00",
        "scenes": [{"label": "Scene 1", "segments": [
            {"clip_id": 1, "name": "a.mp4", "kind": "video", "path": str(c1), "start": 0.0, "length": 1.0, "log": False, "subject": [0.3, 0.5]},
            {"clip_id": 2, "name": "b.mp4", "kind": "video", "path": str(c2), "start": 0.0, "length": 1.0, "log": False},
        ]}],
        "track": {"id": 1, "title": "Song", "path": str(song), "offset": 0.0},
        "render": {"aspect": "9:16", "fps": 30, "camera_sound": True},
    }
    calls = 0
    orig = story._render_segment

    def counted(*args, **kwargs):
        nonlocal calls
        calls += 1
        return orig(*args, **kwargs)

    monkeypatch.setattr(story, "_render_segment", counted)
    out1 = tmp_path / "render1.mp4"
    total1, n1, skipped1 = story._cut(plan, out1)
    assert n1 == 2 and not skipped1 and out1.is_file() and calls == 2

    # Second render of the exact same plan hits segcache (0 new _render_segment calls)
    out2 = tmp_path / "render2.mp4"
    total2, n2, skipped2 = story._cut(plan, out2)
    assert n2 == 2 and not skipped2 and out2.is_file() and calls == 2
    assert abs(total1 - total2) < 0.01


def test_style_feedback_and_warmth_grade(tmp_path):
    db.init()
    assert style.profile() is None
    before = {"scenes": [{"segments": [{"length": 4.0, "kind": "video"} for _ in range(4)]}]}
    after = {
        "scenes": [{"segments": [
            {"length": 1.5, "kind": "video", "speed": 0.5},
            {"length": 1.8, "kind": "video", "speed": 1.0},
            {"length": 1.4, "kind": "video", "speed": 0.5},
            {"length": 2.2, "kind": "video", "speed": 1.0},
        ]}],
        "render": {"aspect": "9:16", "look": "golden", "bars": True, "photo_style": "full", "fps": 24},
        "sync": "energy",
    }
    fb = style.record_edit_feedback(before, after, story_id=1)
    assert fb is not None and fb["aspect"] == "9:16"
    prof = style.profile()
    assert prof is not None
    assert prof["edits_learned"] == 1
    assert prof["aspect"] == "9:16"
    assert prof["prefs"]["look"] == "golden"
    assert prof["prefs"]["bars"] is True
    assert prof["prefs"]["fps"] == 24
    assert prof["prefs"]["slow_rate"] >= 0.4

    # Warmth + gamma grading in grade_for()
    img = np.full((64, 64, 3), (180, 120, 90), dtype=np.uint8)  # cool/blueish frame
    pic = tmp_path / "frame.jpg"
    cv2.imwrite(str(pic), img)
    gf = style.grade_for(str(pic), {"picture": {"saturation": 0.45, "contrast": 0.25, "brightness": 0.55, "warmth": 0.25}})
    assert gf is not None and "colorbalance=" in gf and "eq=" in gf


def test_web_index_has_no_duplicate_ids():
    html = (Path(__file__).resolve().parents[2] / "web" / "index.html").read_text(encoding="utf-8")
    ids = re.findall(r'\bid="([^"]+)"', html)
    dups = {x for x in ids if ids.count(x) > 1}
    assert not dups, f"Duplicate DOM IDs in web/index.html: {dups}"


def test_plan_takes_generates_three_distinct_cuts(tmp_path):
    from iss import render as render_mod
    assert story._cut is render_mod._cut
    db.init()
    c1 = _make_video(tmp_path / "t1.mp4", seconds=4.0)
    c2 = _make_video(tmp_path / "t2.mp4", seconds=4.0)
    c3 = _make_video(tmp_path / "t3.mp4", seconds=4.0)
    with db.session() as con:
        sid = con.execute("INSERT INTO shoots(name, started_at) VALUES (?,?)", ("Coast", "2025-07-01T10:00:00+00:00")).lastrowid
        ids = []
        for idx, p in enumerate((c1, c2, c3)):
            cid = con.execute(
                "INSERT INTO clips(shoot_id, hash, src_name, src_size, path, kind, camera, color_profile, duration, width, height, fps, recorded_at, status, score, verdict, best_start, best_end, metrics) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (sid, f"h{idx}", p.name, p.stat().st_size, str(p), "video", "Sony A7C", "Standard",
                 4.0, 320, 180, 60.0, f"2025-07-01T10:0{idx}:00+00:00", "analyzed", 80, "keep", 0.2, 3.8, "{}"),
            ).lastrowid
            ids.append(cid)
        plan = {
            "shoot_id": sid, "title": "Coast", "started_at": "2025-07-01T10:00:00+00:00",
            "scenes": [{"label": "Morning", "segments": [{"clip_id": cid, "start": 0.2, "length": 2.0, "kind": "video"} for cid in ids]}],
            "render": {"aspect": "16:9", "fps": 30},
        }
        story_id = con.execute(
            "INSERT INTO stories(shoot_id, title, path, duration, plan) VALUES (?,?,?,?,?)",
            (sid, "Coast", "", 6.0, db.dumps(plan)),
        ).lastrowid
    res = story.plan_takes(story_id)
    assert len(res["takes"]) == 3
    keys = [t["key"] for t in res["takes"]]
    assert keys == ["mine", "lively", "calm"]
    calm = next(t for t in res["takes"] if t["key"] == "calm")
    assert calm["fps"] == 24 and calm["bars"] is True and calm["look"] == "polish"
    assert len(res["clips"]) == 3



def test_fixes_after_review(tmp_path):
    """What a review of the revision turned up: each of these was wrong or failed outright."""
    # the log curves have no step in them and keep highlights: S-Log3 at 70% of the file's range is not yet white
    g = np.linspace(0, 1, 2001)
    ramp = np.stack([g, g, g], -1)
    for key in ("slog3", "slog2", "dlog", "dlogm", "log"):
        y = luts._TRANSFORMS[key](ramp)[:, 1]
        d = np.diff(y)
        assert d.min() >= 0 and d.max() < 0.004, key
    assert luts._slog3_to_rec709(np.array([[0.7, 0.7, 0.7]]))[0, 1] < 0.97
    assert abs(luts._slog3_to_rec709(np.array([[(420 - 64) / 876] * 3]))[0, 1] - 0.41) < 0.03   # mid grey, as FFmpeg hands it over
    assert luts._slog3_to_rec709(np.array([[(110 - 64) / 876] * 3]))[0, 1] > 0.002              # shadows just over black are kept

    # a silent video under three seconds renders (one-pass loudnorm failed on it), and a mix is set to the level
    config.save({"stories_root": str(tmp_path / "Stories")})
    db.init()
    clip = _make_video(tmp_path / "quiet.mp4", seconds=2.5, audio=False)
    seg = {"clip_id": 1, "name": "quiet.mp4", "kind": "video", "path": str(clip), "start": 0.0, "length": 2.0, "log": False}
    plan = {"scenes": [{"label": "A", "segments": [seg]}], "render": {}, "track": None}
    out = tmp_path / "quiet_out.mp4"
    total, n, skipped = story._cut(plan, out)
    assert out.is_file() and n == 1 and not skipped and abs(total - 2.0) < 0.1
    from iss import render
    loud = tmp_path / "loud.wav"
    subprocess.run([media.tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=300:duration=6",
                    "-af", "volume=-30dB", "-ac", "2", str(loud)], check=True)
    gain, over = render._loud_gain(loud, -14.0)
    assert 0 < gain <= render.LOUD_BOOST and not over
    quiet = tmp_path / "none.wav"
    subprocess.run([media.tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-t", "2", "-i", "anullsrc=r=48000:cl=stereo", str(quiet)], check=True)
    assert render._loud_gain(quiet, -14.0) == (0.0, False) and render.level_filter(quiet, -14.0) == ""

    # a cut rendered as the app made it teaches nothing; an edit of an edit counts once
    same = {"scenes": [{"segments": [{"clip_id": i, "length": 3.0, "kind": "video"} for i in range(4)]}], "render": {}}
    assert style.record_edit_feedback(same, {**same}, story_id=5) is None
    mine = {"scenes": [{"segments": [{"clip_id": i, "length": 1.2, "kind": "video"} for i in range(4)]}], "render": {}}
    assert style.record_edit_feedback(same, mine, story_id=6, source_id=5) is not None
    again = {"scenes": [{"segments": [{"clip_id": i, "length": 1.0, "kind": "video"} for i in range(4)]}], "render": {}}
    assert style.record_edit_feedback(mine, again, story_id=7, source_id=6) is not None
    assert style.profile()["edits_learned"] == 1


def test_what_the_review_left_open(tmp_path):
    """Your pacing per part of a song is used, the music dips for talking only, and old clips get their subject noted."""
    from iss import render
    # pacing: quiet parts take your intro and breakdown lengths, loud parts your drop length, the middle in between
    pace = {"intro": 5.0, "breakdown": 4.0, "groove": 2.5, "drop": 1.0}
    assert story._paced(pace, 0.05) == 4.5 and story._paced(pace, 0.5) == 2.5 and story._paced(pace, 0.95) == 1.0
    assert 1.0 < story._paced(pace, 0.7) < 2.5 and story._paced({}, 0.5) is None and story._paced({"drop": 1.0}, 0.5) is None
    beats = [round(i * 0.5, 3) for i in range(120)]
    def cut(p):
        segs = [{"kind": "video", "length": 3.0, "win": [0.0, 9.0]} for _ in range(8)]
        story.cut_to_music(segs, {"beats": beats, "energy": [0.95] * 70}, "energy", 2.0, 6.0, pace=p)
        return [s["length"] for s in segs[:-1]]
    assert max(cut(pace)) <= 1.01 < min(cut(None))      # a loud song: your one-second drop shots, not the usual two

    # talking: only the lines heard in shots that play with their sound, at the speed they were filmed
    db.init()
    talk = {"lines": [{"start": 2.0, "end": 3.5, "text": "So this is"}, {"start": 8.0, "end": 9.0, "text": "later"}]}
    with db.session() as con:
        con.execute("INSERT INTO shoots(id, name) VALUES (1, 'S')")
        for cid, sp in ((1, talk), (2, None)):
            con.execute("INSERT INTO clips(id, shoot_id, hash, src_name, path, kind, duration, status, speech, thumb, metrics) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (cid, 1, f"h{cid}", f"c{cid}.mp4", "x", "video", 10.0, "analyzed", db.dumps(sp) if sp else None, None, "{}"))
    segs = [{"clip_id": 2, "kind": "video", "start": 0, "length": 2.0}, {"clip_id": 1, "kind": "video", "start": 1.0, "length": 4.0},
            {"clip_id": 1, "kind": "video", "start": 1.0, "length": 4.0, "speed": 0.5}, {"clip_id": 1, "kind": "video", "start": 1.0, "length": 4.0, "mute": True}]
    assert render.talk_spans(segs, [60, 120, 120, 120], 30) == [(2.85, 4.8)]
    assert render.talk_spans(segs[:1], [60], 30) == []      # nobody talks: the music is left alone

    # the subject of clips analyzed before it was kept is read from the small picture the app already has
    img = np.full((360, 640, 3), 30, np.uint8)
    cv2.circle(img, (470, 180), 70, (240, 240, 240), -1)
    thumb = tmp_path / "t.jpg"
    cv2.imwrite(str(thumb), img)
    with db.session() as con:
        con.execute("UPDATE clips SET thumb=? WHERE id=1", (str(thumb),))
    if compose.subject_model():
        assert compose.subjects_waiting() == 1
        got = compose.find_subjects()
        assert got["looked_at"] == 1 and compose.subjects_waiting() == 0
        with db.session() as con:
            m = db.row(con.execute("SELECT metrics FROM clips WHERE id=1").fetchone())["metrics"]
        assert m["subject_v"] == 1 and ("subject" not in m or m["subject"][0] > 0.55)
