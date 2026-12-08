"""A song's shape is read from its sound: the quiet opening, the drops, the breakdowns and the beats of silence."""
import numpy as np
import soundfile as sf

from iss import db, music, shape

# (beats, level, with a kick): a quiet opening, a groove, one beat of silence, a drop, a breakdown that ends on two
# beats of silence, a bigger drop, and a quieter close
SONG = [(16, 0.08, False), (15, 0.55, True), (1, 0.0, False), (32, 0.8, True), (16, 0.12, False), (2, 0.0, False),
        (32, 1.0, True), (16, 0.5, True)]


def shaped_song(path, bpm: float = 120.0, sr: int = 22050, song=SONG) -> list[float]:
    period = 60.0 / bpm
    rng = np.random.default_rng(1)
    out = []
    for beats, level, kick in song:
        for _ in range(beats):
            n = int(period * sr)
            t = np.arange(n) / sr
            x = level * 0.4 * np.sin(2 * np.pi * 440 * t) + level * 0.15 * rng.standard_normal(n)
            if kick:
                x += level * 0.9 * np.sin(2 * np.pi * 60 * t) * np.exp(-t * 18)
            out.append(x)
    sf.write(str(path), np.clip(np.concatenate(out), -1, 1).astype(np.float32), sr)
    return [round(i * period, 3) for i in range(sum(b for b, _, _ in song))]


def test_the_shape_of_a_song_is_read_from_its_sound(tmp_path):
    beats = shaped_song(tmp_path / "s.wav")
    f = shape.features(music.decode(str(tmp_path / "s.wav")), music.SR, beats)
    assert len(f["rms"]) == len(f["low"]) == len(f["high"]) == 130
    assert f["low"][40] > 5 * f["low"][70] and f["rms"][31] < 0.02 * f["rms"][32]      # the kick is in the low band; silence is silent
    s = shape.read(f["rms"], f["low"], f["high"])
    assert s["intro"] == [0, 16]
    assert [d["beat"] for d in s["drops"]] == [32, 82]                 # not at the groove's start: that is not a drop
    assert s["drops"][1]["strength"] > s["drops"][0]["strength"]       # the second is the big one
    assert s["breakdowns"] == [[64, 82]] and s["dropouts"] == [[31, 32], [80, 82]]
    assert len(s["loud"]) == 130 and max(s["loud"]) == 1.0
    assert [(p["kind"], p["a"], p["b"]) for p in shape.parts(s)] == [
        ("intro", 0, 16), ("groove", 16, 32), ("drop", 32, 64), ("breakdown", 64, 82), ("drop", 82, 130)]
    assert [(p["kind"], p["a"], p["b"]) for p in shape.parts(s, 70)][-1] == ("breakdown", 64, 70)


def test_two_songs_two_shapes():
    """Nothing comes from a fixed map: a song that starts loud and never drops reads as just that."""
    flat = shape.read(np.full(96, 0.5))
    assert flat["intro"] is None and not flat["drops"] and not flat["breakdowns"] and not flat["dropouts"]
    assert [(p["kind"], p["a"], p["b"]) for p in shape.parts(flat)] == [("groove", 0, 96)]
    late = shape.read(np.array([0.3] * 31 + [0.9] * 40 + [0.3] * 12 + [0.9] * 20))
    assert [d["beat"] for d in late["drops"]] == [31, 83] and late["intro"] == [0, 31] and late["breakdowns"] == [[71, 83]]
    assert shape.read(np.zeros(40))["n"] == 40 and shape.read(np.ones(8))["drops"] == []


def test_beats_are_counted_through_a_quiet_opening_and_close():
    assert shape.grid([4.0, 4.5, 5.0, 5.5], 8.0) == [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0, 6.5, 7.0, 7.5]
    assert shape.grid([0.25, 0.75, 1.25]) == [0.25, 0.75, 1.25] and shape.grid([]) == []
    assert list(shape.from_energy([0.1, 0.9], [0.0, 0.5, 1.0, 1.5, 2.5])) == [0.1, 0.1, 0.9, 0.9, 0.9]


def test_the_shape_is_kept_with_the_song(home, tmp_path):
    beats = shaped_song(tmp_path / "s.wav")
    with db.session() as con:
        con.execute("INSERT INTO tracks(id, path, title, duration, bpm, beats, energy, status) VALUES (1,?,?,?,?,?,?,'analyzed')",
                    (str(tmp_path / "s.wav"), "S", 65.0, 120.0, db.dumps(beats), db.dumps([0.5] * 65)))
    got = shape.of_track({"id": 1})
    assert got["from"] == "sound" and [d["beat"] for d in got["drops"]] == [32, 82] and got["beats"] == beats
    with db.session() as con:
        kept = db.row(con.execute("SELECT shape FROM tracks WHERE id=1").fetchone())["shape"]
    assert kept["v"] == shape.VERSION and kept["dropouts"] == [[31, 32], [80, 82]] and "beats" not in kept
    (tmp_path / "s.wav").unlink()
    assert shape.of_track({"id": 1})["from"] == "sound"        # read once: the file is not opened again
    with db.session() as con:       # a song whose file cannot be read: from the loudness kept with it, a second at a time
        con.execute("INSERT INTO tracks(id, path, title, duration, bpm, beats, energy, status) VALUES (2,?,?,?,?,?,?,'analyzed')",
                    (str(tmp_path / "gone.wav"), "G", 40.0, 120.0, db.dumps([0.5 * i for i in range(80)]), db.dumps([0.2] * 16 + [0.9] * 24)))
    rough = shape.of_track({"id": 2})
    assert rough["from"] == "loudness" and [d["beat"] for d in rough["drops"]] == [32] and rough["intro"] == [0, 32]
    with db.session() as con:
        assert con.execute("SELECT shape FROM tracks WHERE id=2").fetchone()[0] is None
