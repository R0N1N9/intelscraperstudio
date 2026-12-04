import time
from pathlib import Path

import pytest
from conftest import ff, synth_song

from iss import config, db, prompt, story, style


def make_edit(out: Path, shot: float, shots: int, size: str = "640x360") -> None:
    """A "finished video": hard cuts every `shot` seconds over a 120 BPM song."""
    out.parent.mkdir(parents=True, exist_ok=True)
    song = out.with_suffix(".wav")
    synth_song(song, bpm=120, seconds=shot * shots)
    sources = [f"testsrc2=s={size}:r=30", f"smptebars=s={size}:r=30", f"mandelbrot=s={size}:r=30", f"rgbtestsrc=s={size}:r=30"]
    args, labels = [], ""
    for i in range(shots):
        args += ["-f", "lavfi", "-t", str(shot), "-i", sources[i % len(sources)]]
        labels += f"[{i}:v]"
    ff([*args, "-i", str(song), "-filter_complex", f"{labels}concat=n={shots}:v=1:a=0,format=yuv420p[v]",
        "-map", "[v]", "-map", f"{shots}:a", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(out)])
    song.unlink()


@pytest.fixture(scope="session")
def edits(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("my_videos")
    make_edit(d / "Trip one.mp4", 1.5, 16)
    make_edit(d / "Trip two.mp4", 1.5, 12)
    return d


def test_one_video_is_measured(edits):
    s = style.study_video(edits / "Trip one.mp4")
    assert s["cuts"] == 15 and s["aspect"] == "16:9" and abs(s["duration"] - 24) < 0.3
    assert all(abs(x - 1.5) < 0.1 for x in s["shots"])
    assert s["music"]["on_beat"] >= 0.8 > s["music"]["by_chance"]  # cuts every 1.5 s on a 0.5 s beat
    assert 0 < s["picture"]["saturation"] <= 1 and s["picture"]["contrast"] > 0


def test_profile_from_a_folder(edits, home):
    assert style.profile() is None
    res = style.learn(edits)
    assert res["studied"] == 2 and res["errors"] == 0
    p = res["profile"]
    assert p["videos"] == 2 and abs(p["shot"]["usual"] - 1.5) < 0.1 and p["aspect"] == "16:9"
    assert p["cuts_to_beat"] and abs(p["cuts_per_minute"] - 38) < 3 and abs(p["seconds"] - 21) < 0.5
    assert p["summary"][0].startswith("1.5 s shots")
    assert style.learn(edits)["unchanged"] == 2  # nothing is studied twice
    with pytest.raises(ValueError, match="No videos found"):
        style.learn(edits / "nope")


def test_my_style_changes_the_cut(edits, home, cards, tmp_path):
    import shutil
    drive = tmp_path / "SSD"
    shutil.copytree(cards["sony"], drive / "A7C")
    shutil.copytree(cards["dji"], drive / "Mavic")
    story.drive_pipeline(drive, stories=False)
    config.save({"ollama_url": "http://127.0.0.1:9"})
    prompt._seen["at"] = 0
    with db.session() as con:
        sid = con.execute("SELECT id FROM shoots").fetchone()[0]

    none_yet = story.plan_story(sid, music=False, mode="mine")
    assert none_yet["mode"] == "recommended" and "No editing style has been learned" in none_yet["notes"][0]

    style.learn(edits)
    rec = story.plan_story(sid, music=False, mode="recommended")
    mine = story.plan_story(sid, music=False, mode="mine")
    lengths = lambda plan: [s["length"] for sc in plan["scenes"] for s in sc["segments"]]  # noqa: E731
    assert rec["mode"] == "recommended" and min(lengths(rec)) >= 3
    assert mine["mode"] == "mine" and all(abs(x - 1.5) < 0.05 for x in lengths(mine))
    assert mine["notes"][0].startswith("Cut in your style: 1.5 s shots")
    assert any(s.get("grade") for sc in mine["scenes"] for s in sc["segments"])  # colour moved toward the edits'

    asked = story.plan_story(sid, music=False, mode="mine", request=prompt.interpret("slow, vertical"))
    assert asked["render"]["aspect"] == "9:16" and min(lengths(asked)) >= 3  # a typed request wins over the style
    made = story.render_story(mine)
    assert made["skipped"] == [] and abs(made["duration"] - 4.5) < 0.2


def test_style_through_the_api(edits, home):
    from fastapi.testclient import TestClient
    from iss import server
    with TestClient(server.app) as client:
        assert client.get("/api/style").json() == {"profile": None, "videos": [], "mode": "recommended"}
        jid = client.post("/api/style/learn", json={"path": str(edits)}).json()["id"]
        for _ in range(400):
            j = client.get(f"/api/jobs/{jid}").json()
            if j["status"] in ("done", "error"):
                break
            time.sleep(0.3)
        assert j["status"] == "done", j["error"]
        got = client.get("/api/style").json()
        assert got["profile"]["videos"] == 2 and len(got["videos"]) == 2 and got["videos"][0]["shot_seconds"] == 1.5
        assert client.put("/api/config", json={"story_mode": "mine"}).json()["story_mode"] == "mine"
        assert client.put("/api/config", json={"story_mode": "theirs"}).status_code == 400
        assert client.delete(f"/api/style/videos/{got['videos'][0]['id']}").json()["ok"]
        assert client.get("/api/style").json()["profile"]["videos"] == 1
        assert (edits / "Trip one.mp4").exists()
