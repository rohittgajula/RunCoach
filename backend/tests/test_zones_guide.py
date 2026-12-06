"""Today's zones card: the watch's zones beside the app's, his numbers, focus now."""

import datetime as dt

from analysis.zones import build_percent_max
from analysis.zones_guide import zones_guide
from tests.r6_helpers import make_activity

Z = [{"name": z.name, "low": z.low, "high": z.high} for z in build_percent_max(193).zones]
TARGETS = {"easy_low": 130, "easy_high": 148, "buzz": 145, "ceiling": 155,
           "walk_resume": 125, "run_by_hr": False}
RUNS = [
    {"date": "2026-12-02", "running_hr": 129, "longest_min": 3.5,
     "time_in_zone": {"Z1": 341, "Z2": 1297, "Z3": 231}},
    {"date": "2026-12-04", "running_hr": 132, "longest_min": 3.5,
     "time_in_zone": {"Z1": 396, "Z2": 1159, "Z3": 428}},
    {"date": "2026-12-06", "running_hr": 140, "longest_min": 19.8,
     "time_in_zone": {"Z1": 456, "Z2": 1601, "Z3": 1856, "Z4": 75}},
]


def _guide(**kw):
    args = dict(garmin=Z, app=Z, app_source="percent_of_max", targets=TARGETS, runs=RUNS,
                today={"state": "done"}, next_run=None, rhr=None, rhr_avg=None)
    args.update(kw)
    return zones_guide(**args)


def test_rows_marks_and_why_easy_range_reaches_zone3():
    g = _guide()
    assert g["same"] and [r["name"] for r in g["rows"]] == ["Z1", "Z2", "Z3", "Z4", "Z5"]
    z3 = next(r for r in g["rows"] if r["name"] == "Z3")
    z4 = next(r for r in g["rows"] if r["name"] == "Z4")
    assert any("buzzes (145)" in m for m in z3["marks"]) and any("155" in m for m in z4["marks"])
    assert "goes above Zone 2 (116–134)" in g["explain"][0]


def test_focus_after_a_hard_long_run():
    titles = [p["title"] for p in _guide()["focus"]["points"]]
    assert _guide()["focus"]["title"].startswith("Done")
    assert any("48% in Zone 3" in t for t in titles)
    assert any("New longest stretch: 19.8" in t for t in titles)
    assert any("Running HR 10 bpm above" in t for t in titles)


def test_focus_before_a_run_and_high_resting_hr():
    g = _guide(today={"state": "planned", "title": "Easy run/walk"}, rhr=70, rhr_avg=63)
    titles = [p["title"] for p in g["focus"]["points"]]
    assert g["focus"]["title"] == "Today: Easy run/walk"
    assert titles[0] == "Run at 130–145." and any("Resting HR 70" in t for t in titles)


def test_rest_day_names_the_next_run():
    g = _guide(today={"state": "rest"}, next_run={"title": "Run/walk", "day": "Tuesday"})
    assert g["focus"]["points"][0]["title"] == "Next: Run/walk on Tuesday."


def test_endpoint(api, athlete):
    athlete.max_hr, athlete.resting_hr = 193, 60
    athlete.zones_source = "percent_of_max"
    athlete.save()
    make_activity(athlete, athlete.local_today - dt.timedelta(days=2), zones={"Z2": 900, "Z3": 100})
    body = api.get("/api/zones/guide/").json()
    assert body["available"] and body["same"] and len(body["rows"]) == 5
    assert body["focus"]["title"] and body["numbers"][0]["label"] == "Easy running"
