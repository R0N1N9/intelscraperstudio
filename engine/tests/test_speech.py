"""A-roll and B-roll: listening, sorting, finding footage for a topic, and the rough cut for Resolve."""
from __future__ import annotations

import os
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote, urlparse

import pytest
from conftest import ff

from iss import config, db, narrate, prompt, speech, story, timeline, vision

# what the stand-in "speech model" hears in each file
SAID = {
    "C0001.MP4": [(0.2, 2.4, "The glacier has been retreating for a hundred years."),
                  (2.6, 4.8, "Every summer the ice melts a little further up the valley.")],
    "C0002.MP4": [(0.5, 2.0, "We parked the van by the river."), (2.2, 4.6, "Dinner tonight is rice and beans again, sadly.")],
    "C0003.MP4": [(1.0, 1.6, "Okay.")],  # a word in passing is not A-roll
    "DJI_0001.MP4": [(0.2, 4.8, "Wind noise the model mistook for a long sentence about glaciers and ice and snow.")],
}


@pytest.fixture()
def heard(cards, home, tmp_path, monkeypatch):
    drive = tmp_path / "SSD"
    shutil.copytree(cards["sony"], drive / "A7C")
    shutil.copytree(cards["dji"], drive / "Mavic")
    config.save({"story_music": False})
    res = story.drive_pipeline(drive)
    monkeypatch.setattr(speech, "status", lambda: {"ready": True, "model": True, "packages": True, "download_mb": 145, "why": None})
    monkeypatch.setattr(speech, "audio", lambda path: Path(path).name)
    monkeypatch.setattr(speech, "transcribe", lambda name: {
        "lines": [{"start": a, "end": b, "text": t} for a, b, t in SAID.get(name, [])], "language": "en"})
    monkeypatch.setattr(prompt, "local_model", lambda *a, **k: None)
    monkeypatch.setattr(vision, "ready", lambda: False)
    out = speech.listen()
    with db.session() as con:
        clips = {c["src_name"]: c for c in db.rows(con.execute("SELECT * FROM clips WHERE kind='video'"))}
    return {"res": res, "listen": out, "clips": clips}


def test_judge():
    talk = {"lines": [{"start": 0, "end": 4, "text": "one two three four five six seven eight nine"}]}
    assert speech.judge(talk, 10) == ("a", 0.4)
    assert speech.judge(talk, 60)[0] == "b"                       # a few words in a long clip
    assert speech.judge(talk, 10, drone=True)[0] == "b"           # a drone has nobody talking to it
    assert speech.judge({"lines": [{"start": 0, "end": 4, "text": "hey"}]}, 5)[0] == "b"
    assert speech.judge({"lines": []}, 5) == ("b", 0.0)


def test_listen_sorts_a_from_b(heard):
    cs = heard["clips"]
    assert heard["listen"]["listened"] == len(cs) and heard["listen"]["a"] == 2 and not heard["listen"]["missing"]
    assert {n for n, c in cs.items() if c["roll"] == "a"} == {"C0001.MP4", "C0002.MP4"}
    assert cs["C0003.MP4"]["roll"] == "b" and cs["DJI_0001.MP4"]["roll"] == "b"
    assert cs["C0001.MP4"]["speech"]["lines"][0]["text"].startswith("The glacier") and cs["C0001.MP4"]["speech"]["share"] > 0.8
    assert speech.listen()["listened"] == 0  # already listened to: nothing is done twice
    assert speech.listen(again=True)["listened"] == len(cs)


def test_find_for_a_topic(heard, monkeypatch):
    cs = heard["clips"]
    everything = speech.find()
    assert {p["name"] for p in everything["a"]} == {"C0001.MP4", "C0002.MP4"} and everything["counts"]["a"] == 2
    assert all(b["roll"] == "b" for b in everything["b"]) and "C0004.MP4" not in {b["name"] for b in everything["b"]}  # rejects are left out

    f = speech.find("glaciers")
    assert [p["name"] for p in f["a"]] == ["C0001.MP4"]  # "glacier" is found from "glaciers"; the drone's noise is B-roll
    assert f["a"][0]["start"] == 0.2 and f["a"][0]["end"] == 2.4 and "retreating" in f["a"][0]["text"]
    assert any("content search" in n for n in f["notes"]) and f["b"] and f["b"][0]["match"] is None
    f = speech.find("melting ice")  # both lines of the clip match: one passage
    assert len(f["a"]) == 1 and f["a"][0]["end"] == 4.8
    monkeypatch.setitem(SAID, "C0001.MP4", [(0.2, 1.5, "The glacier has been"), (1.5, 2.4, "retreating for years."), (2.6, 4.8, "Lunch.")])
    speech.listen(again=True)
    whole = speech.find("retreating")["a"][0]  # a match in half a sentence brings the whole sentence
    assert (whole["start"], whole["end"], whole["text"]) == (0.2, 2.4, "The glacier has been retreating for years.")
    monkeypatch.setitem(SAID, "C0001.MP4", [(0.2, 2.4, "The glacier has been retreating for a hundred years."),
                                            (2.6, 4.8, "Every summer the ice melts a little further up the valley.")])
    speech.listen(again=True)
    assert speech.find("volcano")["a"] == [] and any("Nobody says" in n for n in speech.find("volcano")["notes"])
    assert [p["name"] for p in speech.find("dinner", shoot_id=cs["C0002.MP4"]["shoot_id"])["a"]] == ["C0002.MP4"]

    # a local model widens the words searched; the pictures rank the B-roll
    monkeypatch.setattr(prompt, "local_model", lambda *a, **k: "tiny:latest")
    monkeypatch.setattr(prompt, "ask_json", lambda *a, **k: {"words": ["beans", "rice"]})
    f = speech.find("food")
    assert [p["name"] for p in f["a"]] == ["C0002.MP4"] and "Dinner" in f["a"][0]["text"] and any("related words" in n for n in f["notes"])
    monkeypatch.setattr(prompt, "local_model", lambda *a, **k: None)
    monkeypatch.setattr(vision, "ready", lambda: True)
    drone = cs["DJI_0002.MP4"]["id"]
    monkeypatch.setattr(vision, "scores", lambda clips, phrases: {c["id"]: 0.31 if c["id"] == drone else 0.2 for c in clips})
    f = speech.find("glacier")
    assert [b["id"] for b in f["b"]] == [drone] and f["b"][0]["match"] == 0.31

    # your call wins over the app's
    speech.set_roll(cs["C0002.MP4"]["id"], "b")
    speech.set_roll(cs["DJI_0001.MP4"]["id"], "a")
    f = speech.find()
    assert {p["name"] for p in f["a"]} == {"C0001.MP4", "DJI_0001.MP4"} and f["counts"]["a"] == 2
    assert "DJI_0001.MP4" not in {b["name"] for b in f["b"]}
    speech.set_roll(cs["C0002.MP4"]["id"], None)
    assert "C0002.MP4" in {p["name"] for p in speech.find()["a"]}
    with pytest.raises(ValueError):
        speech.set_roll(cs["C0002.MP4"]["id"], "c")
    with pytest.raises(ValueError):
        speech.set_roll(99999, "a")


def test_rough_cut_for_resolve(heard, tmp_path):
    cs = heard["clips"]
    with pytest.raises(ValueError):
        timeline.rough_cut("volcano")
    res = timeline.rough_cut("glacier ice")
    out = Path(res["path"])
    assert out.parent == tmp_path / "Stories" / "Rough cuts" and out.suffix == ".xml" and not res["missing"]
    assert res["passages"] == 1 and res["cutaways"] == 1
    seq = ET.fromstring(out.read_text().split("<!DOCTYPE xmeml>")[1]).find("sequence")
    v1, v2 = seq.findall("media/video/track")
    a1, = seq.findall("media/audio/track")
    talk, = v1.findall("clipitem")
    # the passage (0.2 to 4.8 s) with a breath either side, picture and sound together
    assert talk.findtext("name") == "C0001.MP4" and int(talk.findtext("in")) == 0 and int(talk.findtext("start")) == 0
    assert int(talk.findtext("out")) == int(seq.findtext("duration")) == round(5.0 * 30)
    sound, = a1.findall("clipitem")
    assert (sound.findtext("in"), sound.findtext("out")) == (talk.findtext("in"), talk.findtext("out"))
    # the cutaway sits over the talking, after the speaker has been seen, and is not an A-roll clip
    cut, = v2.findall("clipitem")
    assert cs[cut.findtext("name")]["roll"] == "b" and int(cut.findtext("start")) == 45
    assert int(cut.findtext("end")) <= int(talk.findtext("end")) - 30 + 1
    for f in seq.iter("file"):
        if f.find("pathurl") is not None:
            p = Path(unquote(urlparse(f.findtext("pathurl")).path))
            assert p.exists() and "SSD" in p.parts
    everything = timeline.rough_cut()
    assert everything["passages"] == 2 and Path(everything["path"]).name == "Rough cut - all A-roll.xml"


def test_subtitles_from_spoken_words(heard):
    st_id = heard["res"]["stories"][0]["id"]
    with db.session() as con:
        st = db.row(con.execute("SELECT * FROM stories WHERE id=?", (st_id,)).fetchone())
    lines = speech.story_lines(st)
    segs = [s for sc in st["plan"]["scenes"] for s in sc["segments"]]
    names = {c["id"]: n for n, c in heard["clips"].items()}
    assert any(names[s["clip_id"]] in ("C0001.MP4", "C0002.MP4") for s in segs)
    assert lines and all(b["start"] >= a["end"] for a, b in zip(lines, lines[1:])) and lines[-1]["end"] <= st["duration"] + 0.05
    said = {t for v in SAID.values() for _, _, t in v}
    assert all(ln["text"] in said for ln in lines)
    # a line sits where its clip sits in the story
    at = 0.0
    for s in segs:
        if names[s["clip_id"]] == "C0001.MP4" and s["start"] <= 0.2 and s["start"] + s["length"] >= 2.4:
            first = next(ln for ln in lines if ln["text"].startswith("The glacier"))
            assert abs(first["start"] - (at + 0.2 - s["start"])) < 0.02
        at += s["length"]
    script = narrate.save(st_id, lines, writer="the words spoken in the clips")
    assert script["lines"] and Path(st["path"]).with_suffix(".srt").exists()


def test_roll_api(heard, monkeypatch):
    from fastapi.testclient import TestClient
    from iss import server
    monkeypatch.setattr(server, "_reveal", lambda p: None)
    cs = heard["clips"]
    st_id = heard["res"]["stories"][0]["id"]
    with TestClient(server.app) as client:
        d = client.get("/api/roll", params={"topic": "glacier"}).json()
        assert [p["name"] for p in d["a"]] == ["C0001.MP4"] and d["speech"]["ready"] and d["counts"]["heard"] == len(cs)
        assert client.put(f"/api/clips/{cs['C0003.MP4']['id']}/roll", json={"roll": "a"}).json() == {"ok": True}
        assert client.put(f"/api/clips/{cs['C0003.MP4']['id']}/roll", json={"roll": "x"}).status_code == 400
        assert client.put("/api/clips/99999/roll", json={"roll": "a"}).status_code == 404
        assert "C0003.MP4" in {p["name"] for p in client.get("/api/roll").json()["a"]}
        r = client.post("/api/roll/rough-cut", json={"topic": "glacier"})
        assert r.status_code == 200 and Path(r.json()["path"]).exists()
        assert client.post("/api/roll/rough-cut", json={"topic": "volcano"}).status_code == 400
        g = client.get(f"/api/stories/{st_id}/script").json()
        assert g["spoken"] > 0
        s = client.post(f"/api/stories/{st_id}/script/speech").json()
        assert len(s["lines"]) == g["spoken"] and s["writer"] == "the words spoken in the clips"
        assert client.post("/api/stories/999/script/speech").status_code == 404
        j = client.post("/api/speech/listen", json={"again": True}).json()
        for _ in range(200):
            j = client.get(f"/api/jobs/{j['id']}").json()
            if j["status"] in ("done", "error"):
                break
            time.sleep(0.2)
        assert j["status"] == "done" and j["result"]["listened"] == len(cs)
        monkeypatch.setattr(speech, "status", lambda: {"ready": False, "model": False, "packages": False, "download_mb": 145, "why": "needs its package"})
        assert client.post("/api/speech/listen").status_code == 400 and client.post("/api/speech/install").status_code == 400


@pytest.mark.skipif(not (os.environ.get("ISS_TEST_SPEECH") and os.environ.get("ISS_TEST_VOICE")),
                    reason="set ISS_TEST_SPEECH (Whisper model folder) and ISS_TEST_VOICE (Piper voice folder)")
def test_real_speech_model(home, tmp_path, monkeypatch):
    pytest.importorskip("faster_whisper")
    monkeypatch.setattr(speech, "model_dir", lambda: Path(os.environ["ISS_TEST_SPEECH"]))
    monkeypatch.setattr(narrate, "voice_dir", lambda: Path(os.environ["ISS_TEST_VOICE"]))
    speech._model.cache_clear()
    assert speech.ready()
    wav = tmp_path / "say.wav"
    narrate.speak("The glaciers in this valley have been retreating for a hundred years. Today we hike up to see what is left.", wav)
    talking = tmp_path / "talk.mp4"
    ff(["-f", "lavfi", "-i", "testsrc2=s=320x180:r=30", "-i", str(wav), "-shortest", "-c:v", "libx264", "-preset", "ultrafast",
        "-pix_fmt", "yuv420p", "-c:a", "aac", str(talking)])
    sp = speech.transcribe(speech.audio(talking))
    text = " ".join(ln["text"] for ln in sp["lines"]).lower()
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(talking)],
                               capture_output=True, text=True).stdout)
    # the exact words vary a little from run to run ("a hundred" or "100"), so check the gist
    assert "glacier" in text and "valley" in text and ("hundred" in text or "100" in text), text
    assert sp["language"] == "en" and len(sp["lines"]) >= 2, sp
    assert speech.judge(sp, dur)[0] == "a" and all(0 <= ln["start"] < ln["end"] <= dur + 0.5 for ln in sp["lines"])
    quiet = tmp_path / "broll.mp4"
    ff(["-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=6", "-f", "lavfi", "-i", "anoisesrc=d=6:c=pink:a=0.1", "-shortest",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(quiet)])
    assert speech.judge(speech.transcribe(speech.audio(quiet)), 6)[0] == "b"
    silent = tmp_path / "mute.mp4"
    ff(["-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=2", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(silent)])
    assert speech.transcribe(speech.audio(silent)) == {"lines": [], "language": None}
