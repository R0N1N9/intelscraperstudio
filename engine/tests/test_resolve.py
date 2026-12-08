"""Export for Resolve: the cut as FCPXML with the original files, a script that sorts the whole trip into bins,
and the same sorting as a list."""
import ast
import csv
import io
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

from fastapi.testclient import TestClient

from iss import db, resolve, server, trip
from tests.conftest import ff
from tests.test_trip import NAMES, journey  # noqa: F401  the made-up trip


def t(s: str) -> Fraction:
    return Fraction(s[:-1])


def _story(home) -> dict:
    plan = trip.plan_trip(shoot_id=1, title="Hawaiʻi", look=False)
    video = home / "Stories" / "2025-03-05 Hawaiʻi.mp4"
    video.parent.mkdir(parents=True, exist_ok=True)
    frames = sum(s["frames"] for sc in plan["scenes"] for s in sc["segments"])
    with db.session() as con:
        con.execute("INSERT INTO stories(id, shoot_id, title, path, duration, track_id, plan) VALUES (1, 1, ?, ?, ?, 1, ?)",
                    ("Hawaiʻi", str(video), frames / 30, db.dumps(plan)))
    return {"plan": plan, "frames": frames, "video": video}


def test_a_story_is_exported_for_resolve(journey, home, monkeypatch):  # noqa: F811
    monkeypatch.setattr(server, "_reveal", lambda p: None)
    made = _story(home)
    c = TestClient(server.app)
    assert c.post("/api/stories/9/export/resolve").status_code == 404
    r = c.post("/api/stories/1/export/resolve").json()
    folder = Path(r["folder"])
    assert folder == made["video"].parent / "2025-03-05 Hawaiʻi - Resolve"
    assert sorted(p.name for p in folder.iterdir()) == ["2025-03-05 Hawaiʻi.fcpxml", "Import 2025-03-05 Hawaiʻi into Resolve.py", "bins.csv"]
    shots = [s for sc in made["plan"]["scenes"] for s in sc["segments"]]
    assert r["clips"] == len(shots) and r["music"] and r["retimed"] == sum(1 for s in shots if s.get("speed"))

    # ---- the timeline
    root = ET.parse(r["path"]).getroot()
    assert root.tag == "fcpxml" and root.get("version") == "1.9"
    res = {x.get("id"): x for x in root.find("resources")}
    assert len(res) == len(list(root.find("resources")))             # no id twice
    seq = root.find("./library/event/project/sequence")
    main = res[seq.get("format")]
    assert (main.get("name"), main.get("frameDuration"), main.get("width"), main.get("height")) == ("FFVideoFormat1080p30", "1/30s", "1920", "1080")
    spine = list(seq.find("spine"))
    assert len(spine) == len(shots)
    at = Fraction(0)
    for el, s in zip(spine, shots):        # one clip a shot, each starting where the last ended, on whole frames
        assert t(el.get("offset")) == at and (t(el.get("duration")) * 30).denominator == 1
        assert t(el.get("duration")) == Fraction(s["frames"], 30)
        at += t(el.get("duration"))
        a = res[el.get("ref")]
        assert a.tag == "asset" and a.find("media-rep").get("src").startswith("file:///") and a.find("media-rep").get("kind") == "original-media"
        assert Path(s["path"]).name in a.find("media-rep").get("src") or "%" in a.find("media-rep").get("src")
        if s["kind"] == "photo":
            assert el.tag == "video" and el.find("adjust-transform").get("scale") == "0.52 0.52"      # a card
            assert res[a.get("format")].get("frameDuration") is None
            continue
        assert el.tag == "asset-clip" and el.get("format") == a.get("format")
        every = t(res[a.get("format")].get("frameDuration"))           # the file's own frame rate
        assert every == (Fraction(1, 30) if s["aerial"] else Fraction(1001, 60000))
        assert (a.get("hasAudio") == "1") == (not s["aerial"])           # the drone records no sound
        sp = Fraction(str(s.get("speed") or 1))
        src = t(el.get("start")) * sp
        assert (src / every).denominator == 1 and abs(float(src) - s["start"]) <= float(every)     # on a frame of the file
        assert src >= 0 and src + t(el.get("duration")) * sp <= t(a.get("duration"))                 # inside the file
        tm = el.find("timeMap")
        if sp == 1:
            assert tm is None
        else:
            pts = [(t(p.get("time")), t(p.get("value"))) for p in tm]
            assert pts == [(0, 0), (t(a.get("duration")) / sp, t(a.get("duration")))]
    assert at == t(seq.get("duration")) == Fraction(made["frames"], 30)        # the whole video, to the frame
    for el in root.iter():
        if el.get("ref"):
            assert el.get("ref") in res and res[el.get("ref")].tag == "asset"
        if el.get("format"):
            assert res[el.get("format")].tag == "format"
    # the song under the cut at full length, the finished video over it and switched off, both hung on the first clip
    hung = [x for x in spine[0] if x.get("lane")]
    assert [x.get("lane") for x in hung] == ["-1", "1"] and all(x.get("offset") == spine[0].get("start") for x in hung)
    song, video = hung
    assert res[song.get("ref")].get("hasAudio") == "1" and res[song.get("ref")].get("hasVideo") is None and t(song.get("duration")) == 104
    assert video.get("enabled") == "0" and t(video.get("duration")) == at and "Hawai" in res[video.get("ref")].get("name")
    assert not any(x.get("lane") for el in spine[1:] for x in el)

    # ---- the list of bins: every file of the trip, once
    rows = list(csv.DictReader(io.open(r["bins"], encoding="utf-8-sig", newline="")))
    with db.session() as con:
        paths = [p for (p,) in con.execute("SELECT path FROM clips WHERE shoot_id = 1")]
    assert sorted(x["path"] for x in rows) == sorted(paths) and len(paths) == len(set(paths)) == r["trip_files"]
    used = {s["path"] for s in shots}
    assert {x["path"] for x in rows if x["in_edit"] == "yes"} == used
    names = sorted({x["bin"] for x in rows})
    assert names == [f"01 Mar 1 · {NAMES['A']}", f"02 Mar 1 · {NAMES['B']}", f"03 Mar 2 · {NAMES['C']}", "04 Mar 4 · " + names[3].split(" · ")[1]]
    where = {Path(x["path"]).name: x for x in rows}
    for key, n in (("A", 0), ("B", 1), ("C", 2)):        # the camera's files by its own clock, the drone's by its own
        assert all(where[f"C{key}{i:02d}.MP4"]["bin"] == names[n] and where[f"C{key}{i:02d}.MP4"]["sub_bin"] == "Video" for i in range(16))
        assert all(where[f"DJI_{key}{i}.MP4"]["bin"] == names[n] and where[f"DJI_{key}{i}.MP4"]["camera"] == "FC3582" for i in range(3))
        assert all(where[f"P{key}{i}.JPG"]["bin"] == names[n] and where[f"P{key}{i}.JPG"]["sub_bin"] == "Photos – keepers" for i in range(4))
    assert where["BURST0.JPG"]["in_edit"] == "no" and where["BURST0.JPG"]["bin"] == names[1] and where["PD4.JPG"]["bin"] == names[3]
    assert where["CA00.MP4"]["time"].startswith("2025-03-0")       # the corrected time: three hours on from the camera's clock
    a, d = where["CA00.MP4"]["time"], where["DJI_A0.MP4"]["time"]
    assert a[:13] == d[:13] and a > d

    # ---- the script
    text = Path(r["script"]).read_text(encoding="utf-8")
    tree = ast.parse(text)
    consts = {n.targets[0].id: ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)}
    assert consts["FOLDER"] == str(folder) and consts["PROJECT"] == "Hawaiʻi" and consts["FCPXML"] == "2025-03-05 Hawaiʻi.fcpxml"
    assert consts["SONG"].endswith("Away.mp3") and consts["BATCH"] == 200 and consts["SKIP_MORE_PHOTOS"] is False
    assert (consts["WIDTH"], consts["HEIGHT"], consts["FPS"]) == (1920, 1080, 30)
    assert '{"timelineName": TIMELINE, "importSourceClips": False}' in text and '"importSourceClips": True' in text and "00 Edit" in text


class _Bin:
    def __init__(self, name):
        self.name, self.subs, self.clips = name, [], []

    def GetName(self):
        return self.name

    def GetSubFolderList(self):
        return self.subs

    def GetClipList(self):
        return [type("C", (), {"GetClipProperty": lambda self, k, p=p: p})() for p in self.clips]


def test_the_script_sorts_the_trip_into_bins(journey, home, monkeypatch):  # noqa: F811
    """The script is run against a stand-in for Resolve: it makes the bins, brings the files in and opens the timeline."""
    made = _story(home)
    with db.session() as con:      # one photo was thrown out by hand: it goes to "more", and can be left out
        con.execute("UPDATE clips SET user_verdict = 'reject' WHERE src_name = 'PA0.JPG'")
        con.execute("UPDATE clips SET recorded_at = '2025-03-09T12:00:00+00:00' WHERE src_name = 'PA1.JPG'")     # days from anything in the cut
    r = resolve.export(1)
    log = {"batches": [], "timeline": [], "settings": {}}
    root = _Bin("Master")

    class Pool:
        now = root

        def GetRootFolder(self):
            return root

        def AddSubFolder(self, parent, name):
            parent.subs.append(_Bin(name))
            return parent.subs[-1]

        def SetCurrentFolder(self, f):
            self.now = f

        def ImportMedia(self, paths):
            log["batches"].append(len(paths))
            self.now.clips += paths
            return paths

        def ImportTimelineFromFile(self, path, opts):
            log["timeline"].append((path, opts))
            return "timeline" if opts["importSourceClips"] else None      # the first try fails: it tries again

    class Project:
        def SetSetting(self, k, v):
            log["settings"][k] = v

        def GetMediaPool(self):
            return Pool()

        def SetCurrentTimeline(self, x):
            log["open"] = x

    class App:
        def GetProjectManager(self):
            return type("M", (), {"CreateProject": lambda s, n: None, "LoadProject": lambda s, n: log.setdefault("project", n) and Project()})()

    code = Path(r["script"]).read_text(encoding="utf-8")
    exec(compile(code.replace("BATCH = 200", "BATCH = 7"), r["script"], "exec"), {"resolve": App(), "__name__": "__main__"})
    assert log["project"] == "Hawaiʻi" and log["settings"]["timelineFrameRate"] == "30" and log["settings"]["timelineResolutionWidth"] == "1920"
    assert [b.name for b in root.subs][0] == "00 Edit" and root.subs[0].clips == [str(home / "trip" / "Artist - Away.mp3")]    # the video is not made yet
    tree = {b.name: {s.name: s.clips for s in b.subs} for b in root.subs[1:]}
    assert sum(len(c) for subs in tree.values() for c in subs.values()) == r["trip_files"] and max(log["batches"]) == 7
    first = next(k for k in tree if k.startswith("01 "))
    assert set(tree[first]) == {"Video", "Photos – keepers", "Photos – more"} and [Path(p).name for p in tree[first]["Photos – more"]] == ["PA0.JPG"]
    assert [Path(p).name for p in tree["99 Unsorted · Mar 9"]["Photos – keepers"]] == ["PA1.JPG"]
    assert [o["importSourceClips"] for _, o in log["timeline"]] == [False, True] and log["open"] == "timeline"
    assert log["timeline"][0][0] == r["path"] and log["timeline"][0][1]["timelineName"] == "Hawaiʻi"
    # run again with the photos that are not keepers left out, into a project that already holds everything: nothing is brought in twice
    before = list(log["batches"])
    exec(compile(code.replace("SKIP_MORE_PHOTOS = False", "SKIP_MORE_PHOTOS = True"), r["script"], "exec"), {"resolve": App(), "__name__": "__main__"})
    assert log["batches"] == before


def test_frame_rates_and_sound_are_read_from_the_file(tmp_path):
    ff(["-f", "lavfi", "-i", "testsrc=s=320x180:r=60000/1001:d=1", "-an", "-pix_fmt", "yuv420p", str(tmp_path / "silent.mp4")])
    ff(["-f", "lavfi", "-i", "testsrc=s=320x180:r=30000/1001:d=1", "-f", "lavfi", "-i", "sine=d=1", "-shortest", "-pix_fmt", "yuv420p", str(tmp_path / "loud.mp4")])
    cache: dict = {}
    a, b = resolve._probe(str(tmp_path / "silent.mp4"), cache), resolve._probe(str(tmp_path / "loud.mp4"), cache)
    assert (a["rate"], a["audio"], a["size"]) == ("60000/1001", False, (320, 180)) and (b["rate"], b["audio"]) == ("30000/1001", True)
    assert resolve._probe(str(tmp_path / "away.mp4"), cache) == {}
    assert resolve.rate_of(None, "60000/1001") == Fraction(60000, 1001) and resolve.rate_of(59.94) == Fraction(60000, 1001)
    assert resolve.rate_of(29.97) == Fraction(30000, 1001) and resolve.rate_of(30.0) == 30 and resolve.rate_of(23.976) == Fraction(24000, 1001)
    assert resolve.rate_of(25, "0/0") == 25 and resolve.sec(Fraction(1001, 60000)) == "1001/60000s" and resolve.sec(4) == "4s"
    assert resolve._uri(r"C:\Users\me\Videos\Hawaiʻi 1.mp4") == "file:///C:/Users/me/Videos/Hawai%CA%BBi%201.mp4"
    st = {"id": 1, "title": "T", "path": str(tmp_path / "out.mp4"), "duration": 1.0, "plan": {"scenes": [{"label": "x", "segments": [
        {"clip_id": 1, "kind": "video", "start": 0.3, "length": 0.5, "speed": 0.5}, {"clip_id": 2, "kind": "video", "start": 0.9, "length": 0.5}]}]}}
    clips = {1: {"id": 1, "kind": "video", "src_name": "silent.mp4", "path": str(tmp_path / "silent.mp4"), "fps": 30.0, "duration": 9, "width": 1, "height": 1},
             2: {"id": 2, "kind": "video", "src_name": "loud.mp4", "path": str(tmp_path / "loud.mp4"), "fps": 59.94, "duration": 9, "width": 1, "height": 1}}
    text, facts = resolve.fcpxml(st, clips)
    root = __import__("xml.etree.ElementTree").etree.ElementTree.fromstring(text.split("<!DOCTYPE fcpxml>")[1])
    res = {x.get("id"): x for x in root.find("resources")}
    one, two = list(root.iter("spine"))[0]
    # what the file says wins over the catalog: its frame rate, its length, whether it has sound
    assert res[res[one.get("ref")].get("format")].get("frameDuration") == "1001/60000s" and res[one.get("ref")].get("hasAudio") is None
    assert res[two.get("ref")].get("hasAudio") == "1" and res[res[two.get("ref")].get("format")].get("width") == "320"
    assert one.get("start") == sec_of(18, 60000, 0.5) and facts == {**facts, "frames": 30, "retimed": 1}
    # the second shot would run past the end of its file: it starts as late as the file allows
    assert t(two.get("start")) + t(two.get("duration")) <= t(res[two.get("ref")].get("duration")) and t(two.get("start")) < Fraction(9, 10)


def sec_of(frame: int, base: int, speed: float) -> str:
    return resolve.sec(Fraction(frame * 1001, base) / Fraction(str(speed)))
