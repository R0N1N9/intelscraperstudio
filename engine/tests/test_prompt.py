import json
import shutil
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from conftest import ff
from test_story import probe

from iss import config, db, prompt, story, vision


@pytest.mark.parametrize("text, want", [
    ("60 second vertical reel, fast cuts, drone only, no music",
     {"seconds": 60, "aspect": "9:16", "pace": "fast", "only": "aerial", "music": False}),
    ("A calm 2 minute edit with chill music, no drone shots and no photos",
     {"seconds": 120, "pace": "slow", "vibe": "chill", "only": "ground", "photos": "none"}),
    ("black and white highlights, 1:30, mute the camera audio",
     {"look": "bw", "order": "best_first", "seconds": 90, "camera_sound": False}),
    ("just the sunset shots with the dog, no people, square",
     {"time_of_day": "evening", "about": ["dog"], "avoid": ["people"], "aspect": "1:1"}),
    ("short teaser of the waves", {"seconds": 30, "about": ["waves"]}),
    ("30 second reel, energetic music, only the shots of colorful boats",
     {"seconds": 30, "aspect": "9:16", "vibe": "energetic", "about": ["colorful boats"]}),
    ("make it nice", {}),
])
def test_rules_read_common_requests(text, want):
    assert prompt.parse_rules(text) == want


def test_clean_drops_anything_unexpected():
    got = prompt.clean({"seconds": "9999", "pace": "ludicrous", "aspect": "9:16", "music": "yes",
                        "about": "a dog", "shell": "rm -rf", "look": None})
    assert got == {"seconds": 900.0, "aspect": "9:16", "about": ["a dog"]}
    assert prompt.clean("not a dict") == {} and prompt.clean({"seconds": -5}) == {}


@pytest.fixture()
def ollama(home):
    """A stand-in for a local Ollama server."""
    answers = {"content": "{}", "calls": []}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, body):
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self._send({"models": [{"name": "nomic-embed-text:latest"}, {"name": "tinymodel:latest"}]})

        def do_POST(self):
            answers["calls"].append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self._send({"message": {"content": answers["content"]}})

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    config.save({"ollama_url": f"http://127.0.0.1:{srv.server_port}"})
    prompt._seen["at"] = 0
    yield answers
    srv.shutdown()
    prompt._seen["at"] = 0


def test_local_model_reads_free_form_requests(ollama):
    ollama["content"] = json.dumps({"seconds": 45, "pace": "slow", "vibe": "dreamy", "aspect": "9:16",
                                    "about": ["fog rolling over the hills"], "look": "sepia", "music": None})
    got = prompt.interpret("something moody for instagram, the fog rolling over the hills, 20 seconds")
    assert got["reader"] == "tinymodel:latest (local)"  # the embedding model is skipped
    d = got["directives"]
    assert d["seconds"] == 20  # a number in the text beats the model's guess
    assert d["pace"] == "slow" and d["vibe"] == "dreamy" and d["about"] == ["fog rolling over the hills"]
    assert "look" not in d  # not an allowed value
    assert "vertical 9:16" in got["understood"]
    assert ollama["calls"][0]["model"] == "tinymodel:latest" and ollama["calls"][0]["options"]["temperature"] == 0

    ollama["content"] = json.dumps({"seconds": 60, "pace": "fast"})
    assert "seconds" not in prompt.interpret("make it snappy")["directives"]  # length was never mentioned

    ollama["content"] = "sorry, I cannot"
    got = prompt.interpret("fast cuts, no music")
    assert got["reader"] == "built-in rules" and got["directives"] == {"pace": "fast", "music": False}
    assert "built-in rules instead" in got["notes"][0]


def test_without_ollama_the_rules_are_used(home):
    config.save({"ollama_url": "http://127.0.0.1:9"})
    prompt._seen["at"] = 0
    got = prompt.interpret("30 seconds, drone only")
    assert got["reader"] == "built-in rules" and got["directives"] == {"seconds": 30, "only": "aerial"}


@pytest.fixture()
def shoot(cards, home, tmp_path):
    drive = tmp_path / "SSD"
    shutil.copytree(cards["sony"], drive / "A7C")
    shutil.copytree(cards["dji"], drive / "Mavic")
    story.drive_pipeline(drive, stories=False)
    config.save({"ollama_url": "http://127.0.0.1:9"})
    prompt._seen["at"] = 0
    with db.session() as con:
        return con.execute("SELECT id FROM shoots").fetchone()[0]


def names(plan):
    return [s["name"] for sc in plan["scenes"] for s in sc["segments"]]


def test_request_shapes_the_plan(shoot):
    plan = story.plan_story(shoot, request=prompt.interpret("drone only, fast cuts, 5 seconds, no music"))
    assert all(n.startswith("DJI_") for n in names(plan)) and len(names(plan)) == 2
    assert plan["track"] is None and plan["duration"] <= 5.5
    assert all(s["length"] <= 3.5 for sc in plan["scenes"] for s in sc["segments"])
    assert plan["understood"] == ["5 seconds long", "fast cuts", "drone footage only", "no music"]

    ground = story.plan_story(shoot, request=prompt.interpret("no drone"))
    assert not any(n.startswith("DJI_") for n in names(ground))

    best = story.plan_story(shoot, request=prompt.interpret("highlights"))
    scores = [s["score"] for s in best["scenes"][0]["segments"]]
    assert best["scenes"][0]["label"] == "Highlights" and scores == sorted(scores, reverse=True)

    with pytest.raises(ValueError, match="Nothing in this shoot matches"):
        story.plan_story(shoot, request=prompt.interpret("morning shots only"))  # all shot in the evening

    off = story.plan_story(shoot, request=prompt.interpret("clips of the ocean"))
    assert "Content search is not turned on" in off["notes"][0] and len(names(off)) == 3


def test_content_search_picks_matching_clips(shoot, monkeypatch):
    with db.session() as con:
        ids = {r["src_name"]: r["id"] for r in con.execute("SELECT id, src_name FROM clips")}
    monkeypatch.setattr(vision, "ready", lambda: True)
    monkeypatch.setattr(vision, "scores", lambda clips, phrases: {
        c["id"]: (0.30 if c["id"] == ids["DJI_0002.MP4"] else 0.21) for c in clips})
    plan = story.plan_story(shoot, request=prompt.interpret("only the coastline"))
    assert names(plan) == ["DJI_0002.MP4"]
    assert plan["notes"] == ["1 of 3 clips matched “coastline”"]


def test_vertical_black_and_white_render(shoot):
    req = prompt.interpret("vertical, black and white, 5 seconds, no music, mute the camera sound")
    made = story.render_story(story.plan_story(shoot, request=req))
    assert made["path"].endswith(" vertical.mp4") and "black and white" in made["understood"]
    info = probe(made["path"])
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"]) == (1080, 1920)
    frame = made["path"] + ".png"
    ff(["-ss", "1", "-i", made["path"], "-frames:v", "1", frame])
    import cv2
    b, g, r = cv2.split(cv2.imread(frame).astype(int))
    assert abs(b - g).mean() < 3 and abs(g - r).mean() < 3  # no colour left
    assert b.mean() > 20  # the frame is filled, not black bars


def test_prompt_through_the_api(shoot):
    import time
    from fastapi.testclient import TestClient
    from iss import server
    with TestClient(server.app) as client:
        st = client.get("/api/prompt/status").json()
        assert st["model"] is None and st["vision"]["packages"] and not st["vision"]["ready"]
        read = client.post("/api/prompt/read", json={"prompt": "square, slow, 6 seconds"}).json()
        assert read["understood"] == ["6 seconds long", "slow, longer holds", "square 1:1"]
        jid = client.post(f"/api/shoots/{shoot}/story", json={"prompt": "square, 6 seconds, no music"}).json()["id"]
        for _ in range(400):
            j = client.get(f"/api/jobs/{jid}").json()
            if j["status"] in ("done", "error"):
                break
            time.sleep(0.3)
        assert j["status"] == "done", j["error"]
        s = client.get("/api/stories").json()[0]
        assert s["aspect"] == "1:1" and s["prompt"] == "square, 6 seconds, no music" and s["reader"] == "built-in rules"
        jid = client.post(f"/api/shoots/{shoot}/story", json={"prompt": "morning only"}).json()["id"]
        for _ in range(100):
            j = client.get(f"/api/jobs/{jid}").json()
            if j["status"] in ("done", "error"):
                break
            time.sleep(0.2)
        assert j["status"] == "error" and "Nothing in this shoot matches" in j["error"]


def test_post_pack_is_made_and_editable(shoot, ollama, monkeypatch):
    from pathlib import Path
    from fastapi.testclient import TestClient
    from iss import publish, server
    ollama["content"] = json.dumps({"title": "Evening over the coast #wow", "caption": "Last light from above. #nofilter"})
    monkeypatch.setattr(publish, "picture_tags", lambda ids, limit=5: ["ocean", "sunset"])
    made = story.render_story(story.plan_story(shoot, music=False, request={"directives": {"aspect": "9:16", "seconds": 6}}))
    pack = made["pack"]
    assert pack["title"] == "Evening over the coast wow" and pack["caption"] == "Last light from above."
    assert pack["writer"] == "tinymodel:latest (local)" and pack["fits"] == ["Instagram Reel", "YouTube Short"]
    assert pack["hashtags"][:4] == ["#ocean", "#sunset", "#drone", "#aerial"] and "#sonya7c" in pack["hashtags"]
    thumb = Path(pack["thumbnail"])
    assert thumb.exists() and thumb.with_suffix(".mp4").exists()
    import cv2
    assert cv2.imread(str(thumb)).shape[:2] == (1920, 1080)
    assert "Last light from above." in Path(pack["text_file"]).read_text()

    with TestClient(server.app) as client:
        s = client.get("/api/stories").json()[0]
        assert s["pack"]["title"] == pack["title"]
        assert client.get(f"/api/stories/{s['id']}/thumbnail").status_code == 200
        new = client.patch(f"/api/stories/{s['id']}/pack", json={"caption": "My own words", "hashtags": ["Big Sur", "#drone"]}).json()
        assert new["caption"] == "My own words" and new["hashtags"] == ["#bigsur", "#drone"]
        assert "My own words" in Path(new["text_file"]).read_text()


def test_post_pack_without_any_model(shoot):
    made = story.render_story(story.plan_story(shoot, music=False, target=6))
    pack = made["pack"]
    assert pack["writer"] == "template" and pack["fits"] == ["YouTube video"]
    assert "Sony A7C" in pack["caption"] and "November 14, 2026" in pack["caption"]
    assert "#goldenhour" in pack["hashtags"]


@pytest.mark.parametrize("text, want", [
    ("cut on the beat", {"sync": "tight"}),
    ("follow the energy of the music, 40 seconds", {"sync": "energy", "seconds": 40}),
    ("don't cut to the beat", {"sync": "off"}),
    ("cut every bar", {"every": 4}),
    ("change shots every 2 beats, energetic", {"every": 2, "vibe": "energetic"}),
    ("every half bar", {"every": 2}),
])
def test_rules_read_music_requests(text, want):
    assert prompt.parse_rules(text) == want


def fake_track(seconds=60.0, bpm=120.0):
    period = 60 / bpm
    beats = [round(i * period, 3) for i in range(int(seconds / period))]
    return {"beats": beats, "energy": [0.1 if t < seconds / 2 else 1.0 for t in range(int(seconds))]}


def fake_segs(n, length=3.3, room=8.0):
    return [{"length": length, "win": [0.0, room]} for _ in range(n)]


def cut_times(segs):
    out, t = [], 0.0
    for s in segs[:-1]:
        t += s["length"]
        out.append(round(t, 3))
    return out


def on_grid(times, period=0.5):
    return all(abs(t / period - round(t / period)) < 1e-6 for t in times)


def test_cuts_follow_the_music():
    track = fake_track()
    loose = fake_segs(8)
    assert story.cut_to_music(loose, track, "loose", 2, 6) == 7 and on_grid(cut_times(loose))
    assert all(abs(s["length"] - 3.3) <= 0.25 for s in loose[:-1])  # only nudged

    off = fake_segs(8)
    assert story.cut_to_music(off, track, "off", 2, 6) == 0 and not on_grid(cut_times(off))

    bars = fake_segs(8)
    story.cut_to_music(bars, track, "tight", 2, 6, every=4)
    assert [s["length"] for s in bars[:-1]] == [2.0] * 7  # four beats at 120 BPM

    energy = fake_segs(14)
    story.cut_to_music(energy, track, "energy", 2, 6)
    t, quiet, loud = 0.0, [], []
    for s in energy[:-1]:
        (quiet if t < 30 else loud).append(s["length"])
        t += s["length"]
    assert on_grid(cut_times(energy)) and loud and min(quiet) > max(loud)  # long holds, then quick cuts
    assert max(loud) <= 2.5 and min(quiet) >= 5

    tiny = fake_segs(4, length=1.0, room=1.2)  # clips too short for a four-beat hold still cut on a beat
    assert story.cut_to_music(tiny, track, "tight", 1, 6, every=4) == 3 and on_grid(cut_times(tiny))


def test_music_request_reaches_the_plan(shoot, tmp_path):
    from conftest import synth_song
    from iss import music
    (tmp_path / "music").mkdir()
    synth_song(tmp_path / "music" / "song.wav", bpm=120, seconds=40)
    music.import_folder(tmp_path / "music")
    plan = story.plan_story(shoot, request=prompt.interpret("cut every 4 beats"))
    lengths = [s["length"] for sc in plan["scenes"] for s in sc["segments"]]
    assert plan["sync"] == "tight" and all(abs(x - 2.0) < 0.08 for x in lengths[:-1]), lengths
    assert plan["notes"][-1].startswith("Music: every cut on a beat (2 of 2")
    assert story.plan_story(shoot, request=prompt.interpret("ignore the beat"))["sync"] == "off"
