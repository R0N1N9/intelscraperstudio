"""Today: the shoot brief (light, forecast, season, library gaps, Adobe counts), the phone alert, importing a
camera the moment it is plugged in, and the review that must come before anything goes to a stock agency.
Nothing here reaches the network: the forecast, Adobe and ntfy are stood in for."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from test_tiers import _wait, lib  # noqa: F401 - the shared library of tiered photos


def _brief(monkeypatch, wx=None, when="2026-12-18T05:30:00-08:00", **cfg):
    from iss import config, shootday
    config.save({"shoot_lat": 36.6, "shoot_lon": -121.9, "my_lenses": ["FE 28-60mm F4-5.6", "FE 85mm F1.8"], **cfg})
    monkeypatch.setattr(shootday, "weather", lambda d, la, lo: wx or {"ok": False, "note": "No forecast"})
    return shootday.build(datetime.fromisoformat(when))


def test_light_times_are_where_the_sun_is():
    from iss import shootday
    rise = shootday.sun_time(date(2026, 12, 18), 36.6, -121.9, 90.833, True)
    sset = shootday.sun_time(date(2026, 12, 18), 36.6, -121.9, 90.833, False)
    # Monterey, 18 December: sunrise about 07:13 PST (15:13 UTC), sunset about 16:54 PST (00:54 UTC the next day)
    assert abs((rise - datetime(2026, 12, 18, 15, 13, tzinfo=timezone.utc)).total_seconds()) < 300
    assert abs((sset - datetime(2026, 12, 19, 0, 54, tzinfo=timezone.utc)).total_seconds()) < 300
    assert shootday.sun_time(date(2026, 6, 21), 78.2, 15.6, 90.833, True) is None    # midnight sun in Svalbard


def test_holidays_and_the_two_to_three_month_window():
    from iss import shootday
    days = {k: d for k, _, d in shootday.holidays(2027)}
    assert days["easter"] == date(2027, 3, 28) and days["thanksgiving"] == date(2027, 11, 25)
    up = {h["key"]: h for h in shootday.upcoming(date(2026, 12, 18))}
    assert up["st_patricks"]["window"] and up["st_patricks"]["days"] == 89
    assert not up["christmas"]["window"] and up["christmas"]["days"] == 7


def test_lenses_are_matched_to_the_shot():
    from iss import shootday
    mine = [{"name": "FE 28-60mm", "lo": 28, "hi": 60}, {"name": "FE 85mm F1.8", "lo": 85, "hi": 85}]
    assert shootday.lens_for((24, 70), mine) == {"lens": "FE 28-60mm", "focal": "28 to 60 mm", "fits": True}
    assert shootday.lens_for((50, 105), mine)["lens"] == "FE 85mm F1.8"
    wide = shootday.lens_for((14, 24), mine)
    assert wide["fits"] is False and "28 mm" in wide["note"]


def test_brief_without_a_forecast_sends_you_out_for_nothing_that_needs_weather(home, monkeypatch):
    b = _brief(monkeypatch)
    keys = [s["key"] for s in b["shots"]]
    assert len(keys) == 3 and len({s["genre"] for s in b["shots"]}) == 3
    from iss import shootday
    assert not any(shootday.SUBJECT[k]["needs"] for k in keys)       # no fog, rain or snow on a guess
    stp = next(s for s in b["shots"] if s["key"] == "spring-green")    # St Patrick's is inside Adobe's window
    assert any("two to three months" in w for w in stp["why"])
    for s in b["shots"]:
        assert s["why"] and s["angles"] and s["video"]["clips"] and s["orientation"]
        assert s["lens"]["lens"] in ("FE 28-60mm F4-5.6", "FE 85mm F1.8")
        assert any("4K" in x for x in s["video"]["settings"])
    assert b["sun"]["sunrise"].startswith("2026-12-18T07:1")
    assert Path(home / "app" / "shootday" / "2026-12-18.json").exists()
    text = json.dumps(b)
    assert "%" not in text.replace("% rain", "")    # no made-up percentages anywhere


def test_rain_on_the_forecast_brings_rain_subjects(home, monkeypatch):
    wet = {"cond": "rain", "text": "Rain Showers", "rain_chance": 80, "temp": "52°F", "wind": "10 mph"}
    b = _brief(monkeypatch, {"ok": True, "source": "test", "morning": wet, "midday": wet, "evening": wet})
    keys = {s["key"] for s in b["shots"]} | ({b["backup"]["key"]} if b["backup"] else set())
    assert keys & {"rain-window", "rain-street"}
    assert "city-skyline-golden" not in keys and "coast-sunrise" not in keys    # they need clear skies


def test_a_light_that_is_over_is_not_suggested(home, monkeypatch):
    b = _brief(monkeypatch, when="2026-12-18T12:00:00-08:00")
    assert all(s["key"] not in ("coast-sunrise", "fog-forest", "snow-scene", "flowers-spring") for s in b["shots"])


def test_library_gaps_count(home, monkeypatch, lib):  # noqa: F811
    from iss import shootday
    counts = shootday.library_counts()
    assert counts["landscape"]["photo"] >= 1
    b = _brief(monkeypatch)
    land = [w for s in b["shots"] if s["genre"] == "landscape" for w in s["why"]]
    assert not any("no Stock-tier landscape" in w for w in land)


def test_adobe_counts_are_looked_up_once_a_week(home, monkeypatch):
    from iss import shootday
    calls = []

    def fake(url, headers=None, timeout=12):
        calls.append((url, headers))
        return {"nb_results": 12345, "files": [{"creation_date": "2026-10-01 10:00:00"}] * 4 + [{"creation_date": "2019-01-01 10:00:00"}] * 26}
    monkeypatch.setattr(shootday, "_get", fake)
    assert shootday.adobe_signal(shootday.SUBJECT["coast-sunrise"], "video", date(2026, 12, 18)) is None   # no key, no call
    shootday.set_adobe_key("abc123")
    sig = shootday.adobe_signal(shootday.SUBJECT["coast-sunrise"], "video", date(2026, 12, 18))
    assert sig["total"] == 12345 and sig["recent"] == 4 and sig["top"] == 30
    assert "order%5D=nb_downloads" in calls[0][0] and calls[0][1]["x-api-key"] == "abc123"
    shootday.adobe_signal(shootday.SUBJECT["coast-sunrise"], "video", date(2026, 12, 20))
    assert len(calls) == 1
    assert shootday.set_adobe_key("") == {"adobe_key": False}


def test_phone_alert_needs_a_topic_and_goes_once_a_day(home, monkeypatch):
    from iss import config, shootday
    assert shootday.notify("x", "y") == {"sent": False, "why": "No ntfy topic set"}
    sent = []

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr(shootday.urllib.request, "urlopen", lambda req, timeout=10: sent.append(req) or R())
    monkeypatch.setattr(shootday, "weather", lambda d, la, lo: {"ok": False, "note": "No forecast"})
    config.save({"ntfy_topic": "my-long-topic-123", "brief_alert": True, "brief_hour": 6, "shoot_lat": 36.6, "shoot_lon": -121.9})
    assert shootday.daily_tick(datetime.fromisoformat("2026-12-18T05:00:00-08:00")) is None     # before the hour
    assert shootday.daily_tick(datetime.fromisoformat("2026-12-18T06:01:00-08:00")) == {"sent": True}
    assert shootday.daily_tick(datetime.fromisoformat("2026-12-18T09:00:00-08:00")) is None     # once a day
    assert sent[0].full_url == "https://ntfy.sh/my-long-topic-123" and b"1." in sent[0].data


def test_settings_check_what_they_are_given(home):
    from fastapi.testclient import TestClient
    from iss import server
    with TestClient(server.app) as c:
        assert c.put("/api/today/settings", json={"shoot_lat": 120, "shoot_lon": 0}).status_code == 400
        assert c.put("/api/today/settings", json={"my_lenses": ["kit lens"]}).status_code == 400
        assert c.put("/api/today/settings", json={"ntfy_server": "http://plain.example"}).status_code == 400
        assert c.put("/api/today/settings", json={"ntfy_topic": "a b"}).status_code == 400
        r = c.put("/api/today/settings", json={"shoot_lat": 36.6, "shoot_lon": -121.9, "my_lenses": ["FE 28-60mm F4-5.6", ""],
                                               "adobe_key": "secret-key", "auto_import_cards": True}).json()
        assert r["my_lenses"] == ["FE 28-60mm F4-5.6"] and r["adobe_key"] is True and r["auto_import_cards"] is True
        assert "secret-key" not in json.dumps(c.get("/api/today/settings").json())
        assert c.post("/api/today/test-alert").status_code == 400      # no topic yet


def test_camera_plugged_in_is_imported_scored_and_announced(home, cards, monkeypatch):
    from iss import config, ingest, server, shootday
    alerts = []
    monkeypatch.setattr(shootday, "notify", lambda title, msg, tags="", priority=3: alerts.append((title, msg)) or {"sent": True})
    plugged: list[Path] = []
    monkeypatch.setattr(ingest, "camera_cards", lambda: list(plugged))
    monkeypatch.setattr(ingest, "external_drives", lambda: [])
    seen: set[str] = set()
    plugged.append(cards["sony"])
    assert server.drive_tick(seen) == []          # off by default
    config.save({"auto_import_cards": True})
    seen.clear()
    started = server.drive_tick(seen)
    assert len(started) == 1 and server.drive_tick(seen) == []     # once per plug-in
    j = _wait(started[0])
    assert j["status"] == "done", j["error"]
    assert j["result"]["imported"] == 5 and j["result"]["review"]["imported"] == 5
    assert alerts and "Nothing is sent until you approve" in alerts[0][1]
    assert j["result"].get("uploads") is None      # nothing exported or uploaded by plugging in


def test_review_then_send_keeps_portfolio_off_microstock(home, lib, monkeypatch):  # noqa: F811
    from fastapi.testclient import TestClient
    from iss import server, upload
    sent = []
    monkeypatch.setattr(upload, "send_all", lambda folder, p=None: sent.append(folder) or [])
    ids = lib["ids"]
    with TestClient(server.app) as c:
        r = c.get("/api/today/review").json()
        stock = {x["id"] for x in r["stock"]}
        assert stock == {ids["good"], ids["clip"]} and r["portfolio_total"] == 1 and r["portfolio"][0]["id"] == ids["best"]
        assert all(x["title"] and x["keywords"] for x in r["stock"])
        assert c.post("/api/today/send", json={"ids": [ids["best"]]}).status_code == 400    # Portfolio alone: refused
        job = c.post("/api/today/send", json={"ids": [ids["best"], ids["good"]]}).json()
        j = _wait(job)
        assert j["status"] == "done", j["error"]
        assert j["result"]["exported"] == 1 and sent
        folder = Path(j["result"]["folder"])
        assert [p.name for p in folder.glob("*.jpg")] == ["good.jpg"]
        left = c.get("/api/today/review").json()
        assert {x["id"] for x in left["stock"]} == {ids["clip"]}
        from iss import tiers
        assert tiers._rows([ids["good"]])[0]["user_tier"] == "stock" and tiers._rows([ids["best"]])[0]["user_tier"] is None
