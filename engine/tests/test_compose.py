"""Composition: horizon tilt, subject placement, and its part in choosing between similar shots."""
from __future__ import annotations

import cv2
import numpy as np
import pytest

from iss import compose, sorting


def sea(tilt: float) -> np.ndarray:
    """Sky over textured water, turned by a known angle (+ = right side lower)."""
    h, w = 480, 720
    base = np.zeros((h * 2, w * 2, 3), np.uint8)
    base[:h] = (235, 190, 140)
    base[h:] = np.clip(np.array((120, 70, 20)) + np.random.default_rng(1).normal(0, 18, (h, w * 2, 3)), 0, 255)
    base = cv2.GaussianBlur(base, (0, 0), 1.2)
    return cv2.warpAffine(base, cv2.getRotationMatrix2D((w, h), -tilt, 1.0), (w * 2, h * 2))[h - 160:h + 320, w - 360:w + 360]


def ball(cx: int, cy: int = 240) -> np.ndarray:
    """A red ball on a plain wall."""
    img = np.full((480, 720, 3), (150, 170, 150), np.float64) + np.random.default_rng(3).normal(0, 4, (480, 720, 3))
    img = np.clip(img, 0, 255).astype(np.uint8)
    cv2.circle(img, (cx, cy), 70, (30, 60, 220), -1)
    cv2.circle(img, (cx - 20, cy - 20), 17, (240, 240, 255), -1)
    return cv2.GaussianBlur(img, (0, 0), 1)


@pytest.mark.parametrize("tilt", [1.5, 3.0, -4.0])
def test_tilted_horizon_is_measured(tilt):
    r = compose.measure(sea(tilt))
    assert abs(r["tilt"] - tilt) <= 0.3
    assert r["bad"] == [f"Horizon tilts {abs(r['tilt']):.1f}° (lower on the {'right' if tilt > 0 else 'left'})"]
    assert r["score"] < compose.NEUTRAL


def test_level_horizon_and_no_horizon():
    level = compose.measure(sea(0))
    assert abs(level["tilt"]) < 0.3 and "Level horizon" in level["good"] and "Horizon on a third" in level["good"]
    assert level["score"] > compose.NEUTRAL > compose.measure(sea(3))["score"] > compose.measure(sea(5))["score"]
    assert "tilt" not in compose.measure(sea(9))        # that steep is a slope or a choice, not a crooked horizon
    plain = compose.measure(ball(360))
    assert "tilt" not in plain                          # a wall has no horizon
    noise = np.random.default_rng(0).integers(0, 255, (300, 450, 3), dtype=np.uint8)
    assert compose.measure(noise) == {"score": compose.NEUTRAL, "notes": [], "good": [], "bad": []}


def test_subject_placement():
    if not compose.subject_model():
        pytest.skip("the subject model needs onnxruntime")
    third, centre, cut, between = (compose.measure(ball(x)) for x in (240, 360, 10, 300))
    assert third["good"] == ["Subject sits on a third"] and abs(third["subject"][0] - 1 / 3) < 0.03
    assert centre["good"] == ["Subject is centred"]
    assert cut["bad"] == ["Subject is cut off at the left edge"]
    assert between["notes"] == [] and between["score"] == compose.NEUTRAL
    assert third["score"] > centre["score"] > between["score"] > cut["score"]


def test_without_the_subject_model(monkeypatch):
    monkeypatch.setattr(compose, "subject_model", lambda: False)
    r = compose.measure(ball(10))
    assert r["notes"] == [] and "subject" not in r      # nothing is guessed
    assert compose.measure(sea(3))["bad"]               # the horizon needs no model


def test_reasons_and_picking():
    m, comp = {}, {"score": 50, "notes": ["Horizon tilts 3.0° (lower on the left)"], "good": [], "bad": ["Horizon tilts 3.0° (lower on the left)"], "tilt": -3.0}
    assert compose.add_to(m, ["Sharp", "Good exposure"], comp) == ["Sharp", "Good exposure", "Horizon tilts 3.0° (lower on the left)"]
    assert m == {"composition": 50, "composition_notes": comp["notes"], "tilt": -3.0}
    assert compose.add_to({}, ["Nothing stands out either way"], comp) == comp["notes"]
    assert compose.add_to({}, ["a", "b", "c"], comp) == ["a", "b", comp["notes"][0]]
    assert compose.add_to({}, ["Sharp"], None) == ["Sharp"]
    assert compose.add_to({}, ["Sharp"], {"score": 70, "notes": [], "good": [], "bad": []}) == ["Sharp"]
    # between two equally sharp, equally pleasing frames, the level one is picked; a blurred one still never wins
    straight = {"score": 80, "aesthetic": 60.0, "metrics": {"composition": 84}}
    crooked = {"score": 80, "aesthetic": 60.0, "metrics": {"composition": 50}}
    blurred = {"score": 30, "aesthetic": 60.0, "metrics": {"composition": 95}}
    assert sorting._pick_value(straight) > sorting._pick_value(crooked) > sorting._pick_value(blurred)
    assert sorting._pick_value({"score": 80, "aesthetic": None, "metrics": {}}) == 80


def test_analysis_records_composition(cards, home, tmp_path):
    import shutil

    from iss import config, db, story
    drive = tmp_path / "SSD"
    shutil.copytree(cards["sony"], drive / "A7C")
    config.save({"story_music": False})
    story.drive_pipeline(drive)
    with db.session() as con:
        cs = db.rows(con.execute("SELECT * FROM clips"))
    seen = [c for c in cs if not c["metrics"]["blocked"]]
    assert seen and all(0 <= c["metrics"]["composition"] <= 100 and "composition_notes" in c["metrics"] for c in seen)
    assert all("composition" not in c["metrics"] for c in cs if c["metrics"]["blocked"])  # nothing to frame in a black clip
    # a library analyzed before this existed is read from the pictures already kept, when photos are sorted
    c = seen[0]
    old = {k: v for k, v in c["metrics"].items() if not k.startswith("composition") and k != "tilt"}
    with db.session() as con:
        con.execute("UPDATE clips SET metrics=? WHERE id=?", (db.dumps(old), c["id"]))
    assert sorting.compose_missing(c["shoot_id"]) == 1 and sorting.compose_missing(c["shoot_id"]) == 0
    with db.session() as con:
        again = db.row(con.execute("SELECT * FROM clips WHERE id=?", (c["id"],)).fetchone())
    assert again["metrics"]["composition"] == c["metrics"]["composition"] and len(again["reasons"]) <= 3
