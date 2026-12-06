"""Scripts, subtitles and voiceover for stories."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from conftest import ff

from iss import config, db, narrate, prompt, story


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


def probe(path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                         capture_output=True, check=True).stdout
    return json.loads(out)


def loudness(path, start: float, length: float) -> float:
    """Mean volume in dB of a stretch of a file's audio."""
    err = subprocess.run(["ffmpeg", "-v", "info", "-ss", str(start), "-t", str(length), "-i", str(path), "-vn",
                          "-af", "volumedetect", "-f", "null", "-"], capture_output=True).stderr.decode()
    return float(err.split("mean_volume:")[1].split("dB")[0])


def test_srt_format():
    text = narrate.srt_text([{"start": 0, "end": 2.5, "text": "One"}, {"start": 3661.2, "end": 3662, "text": "Two"}])
    assert text == "1\n00:00:00,000 --> 00:00:02,500\nOne\n\n2\n01:01:01,200 --> 01:01:02,000\nTwo\n\n"


def test_draft_edit_and_subtitles(made, monkeypatch):
    sl = narrate.slots(made)
    assert sl and sl[0]["start"] == 0 and abs(sl[-1]["end"] - made["duration"]) < 0.05
    assert all(a["end"] <= b["start"] + 0.01 for a, b in zip(sl, sl[1:])) and all(s["words"] >= 3 for s in sl)

    # no local model: the template writes one line per slot from the facts it has
    monkeypatch.setattr(prompt, "local_model", lambda *a, **k: None)
    script = narrate.draft(made["id"])
    assert script["writer"] == "template" and len(script["lines"]) == len(sl)
    assert "November 14, 2026" in script["lines"][0]["text"]
    srt = Path(made["path"]).with_suffix(".srt")
    assert srt.read_text().startswith("1\n00:00:00,000 --> ")

    # a local model: its lines are used when there is one per slot, and cut to fit the slot
    monkeypatch.setattr(prompt, "local_model", lambda *a, **k: "tinymodel:latest")
    seen = {}

    def fake(system, user, model, schema=None):
        seen["user"] = user
        return {"lines": ["A quiet evening over the coast. " + "word " * 80] + ["Short line."] * (len(sl) - 1)}
    monkeypatch.setattr(prompt, "ask_json", fake)
    script = narrate.draft(made["id"], tone="vlog", brief="A weekend on the coast")
    assert script["writer"] == "tinymodel:latest (local)" and script["tone"] == "vlog"
    assert "A weekend on the coast" in seen["user"] and "Slot 1: at most" in seen["user"]
    assert len(script["lines"][0]["text"].split()) <= sl[0]["words"] + 2
    monkeypatch.setattr(prompt, "ask_json", lambda *a, **k: {"lines": ["only one"]} if len(sl) > 1 else {"lines": []})
    assert narrate.draft(made["id"])["writer"] == "template"  # a wrong-shaped answer falls back

    # your edits: checked, saved, and the .srt follows
    edited = narrate.save(made["id"], [{"start": 0, "end": 2, "text": "  Hello   there  "}, {"start": 2, "end": 99, "text": "Bye"},
                                       {"start": 1, "end": 1.9, "text": ""}])
    assert [ln["text"] for ln in edited["lines"]] == ["Hello there", "Bye"]
    assert edited["lines"][1]["end"] == round(made["duration"], 2) and "edited by you" in edited["writer"]
    assert "Hello there" in srt.read_text()
    with pytest.raises(ValueError):
        narrate.save(made["id"], [{"start": 0, "end": 3, "text": "a"}, {"start": 2, "end": 4, "text": "b"}])
    with pytest.raises(ValueError):
        narrate.save(made["id"], [{"start": 1, "end": 1.2, "text": "too brief"}])


def test_narrated_version_with_captions_and_voice(made, monkeypatch):
    monkeypatch.setattr(prompt, "local_model", lambda *a, **k: None)
    with pytest.raises(ValueError):
        narrate.render(made["id"])  # no script yet
    d = made["duration"]
    narrate.save(made["id"], [{"start": 0.5, "end": 2.5, "text": "The first line."},
                              {"start": d - 2.5, "end": d - 0.5, "text": "The last line."}])
    src = Path(made["path"])
    before = hashlib.sha256(src.read_bytes()).hexdigest()

    # captions only: the picture changes where a line is shown, the sound is kept
    cap = narrate.render(made["id"], captions=True, voice=False)
    out = Path(cap["path"])
    assert out.exists() and out != src and out.with_suffix(".srt").exists() and cap["title"].endswith("(narrated)")
    info = probe(out)
    assert abs(float(info["format"]["duration"]) - d) < 0.3
    assert {s["codec_type"] for s in info["streams"]} == {"video", "audio"}

    def frame(path, t):
        return subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(path), "-frames:v", "1", "-vf", "scale=320:180",
                               "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    import numpy as np
    a, b = (np.frombuffer(frame(p, 1.5), np.uint8).reshape(180, 320).astype(int) for p in (src, out))
    assert np.abs(a - b)[120:].max() > 60 and np.abs(a - b)[:60].mean() < 8  # text low in the frame, the rest untouched

    # voiceover: a stand-in voice (a tone) is mixed in at each line's time
    def tone(text, wav):
        ff(["-f", "lavfi", "-i", "sine=f=880:d=1.2", "-ar", "22050", "-ac", "1", str(wav)])
    monkeypatch.setattr(narrate, "speak", tone)
    monkeypatch.setattr(narrate, "voice_status", lambda: {"engine": "piper", "why": None})
    vo = narrate.render(made["id"], captions=False, voice=True)
    spoken = Path(vo["path"])
    assert spoken.exists() and spoken not in (src, out)
    assert loudness(spoken, 0.6, 1.0) > loudness(src, 0.6, 1.0) + 3     # the voice is there during a line
    assert abs(loudness(spoken, 4.0, 1.0) - loudness(src, 4.0, 1.0)) < 2.5  # and the bed is back between lines
    assert hashlib.sha256(src.read_bytes()).hexdigest() == before        # the original video is untouched
    with db.session() as con:
        rows = db.rows(con.execute("SELECT * FROM stories ORDER BY id"))
    assert len(rows) == 3 and rows[2]["plan"]["narrated_from"] == made["id"] and rows[2]["pack"]

    monkeypatch.setattr(narrate, "voice_status", lambda: {"engine": None, "why": "needs a voice"})
    with pytest.raises(ValueError, match="needs a voice"):
        narrate.render(made["id"], captions=False, voice=True)


def test_script_api(made, monkeypatch):
    from fastapi.testclient import TestClient
    from iss import server
    monkeypatch.setattr(prompt, "local_model", lambda *a, **k: None)
    with TestClient(server.app) as client:
        g = client.get(f"/api/stories/{made['id']}/script").json()
        assert g["script"] is None and g["slots"] and "documentary" in g["tones"] and "engine" in g["voice"]
        assert client.get("/api/stories/999/script").status_code == 404
        assert client.post(f"/api/stories/{made['id']}/script/render", json={}).status_code == 400  # nothing written
        s = client.post(f"/api/stories/{made['id']}/script/draft", json={"tone": "poetic"}).json()
        assert s["lines"] and s["tone"] == "poetic"
        s = client.put(f"/api/stories/{made['id']}/script", json={"lines": [{"start": 0, "end": 3, "text": "Mine"}]}).json()
        assert s["lines"][0]["text"] == "Mine"
        assert client.put(f"/api/stories/{made['id']}/script", json={"lines": [{"start": 0, "end": 0.1, "text": "x"}]}).status_code == 400
        assert client.post(f"/api/stories/{made['id']}/script/render", json={"captions": False, "voice": False}).status_code == 400
        j = client.post(f"/api/stories/{made['id']}/script/render", json={"captions": True}).json()
        for _ in range(400):
            j = client.get(f"/api/jobs/{j['id']}").json()
            if j["status"] in ("done", "error"):
                break
            time.sleep(0.3)
        assert j["status"] == "done", j["error"]
        assert len(client.get("/api/stories").json()) == 2


@pytest.mark.skipif(not os.environ.get("ISS_TEST_VOICE"), reason="set ISS_TEST_VOICE to a folder with the Piper voice files")
def test_real_voice(home, tmp_path, monkeypatch):
    pytest.importorskip("piper")
    monkeypatch.setattr(narrate, "voice_dir", lambda: Path(os.environ["ISS_TEST_VOICE"]))
    assert narrate.voice_status()["engine"] == "piper"
    wav = tmp_path / "line.wav"
    narrate.speak("The valley opens up below as the light turns gold.", wav)
    assert 1.5 < float(probe(wav)["format"]["duration"]) < 8


def test_timeline_for_resolve(made, tmp_path):
    import xml.etree.ElementTree as ET
    from urllib.parse import unquote, urlparse

    from conftest import synth_song
    from iss import music, timeline
    res = timeline.export(made["id"])
    out = Path(res["path"])
    assert out.suffix == ".xml" and out.parent == Path(made["path"]).parent and not res["missing"] and not res["music"]
    root = ET.fromstring(out.read_text().split("<!DOCTYPE xmeml>")[1])
    seq = root.find("sequence")
    segs = [s for sc in made["plan"]["scenes"] for s in sc["segments"]]
    items = seq.findall("media/video/track/clipitem")
    assert len(items) == len(segs) and seq.findtext("rate/timebase") == "30"
    at = 0
    for it, s in zip(items, segs):
        length = round(s["length"] * 30)
        assert int(it.findtext("start")) == at and int(it.findtext("end")) == at + length
        assert int(it.findtext("in")) == round(s["start"] * 30) and int(it.findtext("out")) - int(it.findtext("in")) == length
        at += length
    assert int(seq.findtext("duration")) == at
    # every file is declared once in full, points at a real original clip, and audio reuses it by id
    full = [f for f in seq.iter("file") if f.find("pathurl") is not None]
    assert len(full) == len({s["clip_id"] for s in segs})
    for f in full:
        p = Path(unquote(urlparse(f.findtext("pathurl")).path))
        assert p.exists() and "SSD" in p.parts  # the clip on the drive, not a proxy or the rendered story
    audio = seq.findall("media/audio/track")
    assert len(audio) == 1 and len(audio[0].findall("clipitem")) == len(segs)

    # with a song: it gets its own audio track, starting at the offset the story used
    d = tmp_path / "music"
    d.mkdir()
    synth_song(d / "song.wav", bpm=120, seconds=40)
    music.import_folder(d)
    config.save({"story_music": True})
    with_song = story.build_story(made["shoot_id"])
    res = timeline.export(with_song["id"])
    seq = ET.fromstring(Path(res["path"]).read_text().split("<!DOCTYPE xmeml>")[1]).find("sequence")
    tracks = seq.findall("media/audio/track")
    assert res["music"] and len(tracks) == 2 and tracks[1].find("clipitem/name").text
    m = tracks[1].find("clipitem")
    assert int(m.findtext("end")) == int(seq.findtext("duration"))
    assert unquote(urlparse(m.findtext("file/pathurl")).path).endswith("song.wav")
    with pytest.raises(ValueError):
        timeline.export(9999)
