"""Run log: Progress tab table + story, and the after-run overview on Today."""

import datetime as dt

import pytest

from analysis import run_log as rl
from apps.activities.models import ActivityRecord
from tests.r6_helpers import make_activity

RUNS = [{"start": 100, "duration": 300}]


def _steady(hr_at, t0=0, t1=500, speed=1.6, cad=168):
    return [{"t": t, "hr": hr_at(t), "speed": speed, "cadence": cad} for t in range(t0, t1)]


def test_sudden_jump_at_steady_pace_is_a_glitch():
    rec = _steady(lambda t: 120 if t < 250 else 149)
    found = rl.spikes(rec, RUNS)
    assert len(found) == 1 and found[0]["from"] == 120 and found[0]["to"] == 149


def test_block_start_rise_and_gradual_rise_are_not_glitches():
    # Fast rise in the first 45 s of the block: real.
    assert rl.spikes(_steady(lambda t: 110 if t < 110 else 130), RUNS) == []
    # 1 bpm every 3 s: real.
    assert rl.spikes(_steady(lambda t: 110 + t // 3 if t < 400 else 140), RUNS) == []


def test_jump_with_a_pace_change_is_not_flagged():
    rec = [{"t": t, "hr": 120 if t < 250 else 149, "speed": 1.6 if t < 250 else 2.4,
            "cadence": 168} for t in range(500)]
    assert rl.spikes(rec, RUNS) == []


def test_pause_and_above_ceiling():
    rec = _steady(lambda t: 117, 0, 200) + _steady(lambda t: 155, 420, 460)
    assert rl.pauses(rec) == [{"at_s": 199, "duration_s": 221, "hr_before": 117, "hr_after": 155}]
    assert rl.above_seconds(_steady(lambda t: 151), RUNS, 148) == 300


def test_compare_windows_leave_this_run_out():
    def row(i, day, hr):
        return {"id": i, "date": day, "started": f"{day}T07:00", "running_min": 10,
                "longest_min": 4, "running_hr": hr, "pace": 660, "above_s": 0}
    this = row(9, "2026-12-02", 129)
    hist = [row(1, "2026-11-24", 135), row(2, "2026-11-29", 135), row(3, "2026-11-10", 147), this]
    by = {w["days"]: w for w in rl.compare_windows(this, hist)}
    assert by[7]["runs"] == 1 and by[15]["runs"] == 2 and by[30]["runs"] == 3
    assert by[30]["running_hr"] == pytest.approx(139)
    text = rl.compare_text(this, list(by.values()))
    assert text[0]["tone"] == "good" and "10 bpm lower" in text[0]["title"]


def test_story_says_effort_improved_and_fitness_not_yet():
    rows = [{"running_hr": hr, "above_s": ab, "pace": p, "running_min": 10, "longest_min": 4}
            for hr, ab, p in [(143, 249, 591), (147, 256, 594), (137, 82, 564), (142, 117, 610),
                              (135, 32, 582), (138, 82, 624), (135, 6, 702), (129, 0, 668)]]
    story = rl.progress_story(rows, 150)
    titles = " ".join(i["title"] for i in story)
    assert "right effort" in titles and "can’t be measured" in titles


def test_checks_say_nothing_unusual_when_clean():
    out = rl.overview_checks(spike_list=[], pause_list=[], lock_s=0, above_s=0, ceiling=148, blocks=[])
    assert out[0]["title"] == "Nothing unusual."


@pytest.mark.django_db
def test_run_log_and_overview_endpoints(api, athlete):
    today = athlete.local_today
    for d in (20, 10, 3):
        make_activity(athlete, today - dt.timedelta(days=d), blocks=[{"duration_s": 300}])
    make_activity(athlete, today - dt.timedelta(days=5), sport="treadmill_running",
                  blocks=[{"duration_s": 300}])
    act = make_activity(athlete, today, blocks=[{"kind": "walk", "duration_s": 100},
                                                {"duration_s": 300, "hr_max": 149}])
    ActivityRecord.objects.bulk_create([
        ActivityRecord(activity=act, offset_s=t, heart_rate=120 if t < 250 else 149,
                       speed_mps=1.6, cadence_spm=168) for t in range(0, 400)])
    body = api.get("/api/progress/runs/").json()
    assert len(body["rows"]) == 4             # treadmill left out
    assert body["rows"][-1]["above_s"] > 0 and body["story"]
    ov = api.get("/api/runs/today/overview/").json()
    assert ov["available"] and [w["days"] for w in ov["windows"]] == [7, 15, 30]
    assert [w["runs"] for w in ov["windows"]] == [1, 2, 3]
    assert any("sensor glitch" in c["title"] for c in ov["checks"])
    assert api.get(f"/api/activities/{act.pk}/overview/").json()["activity_id"] == act.pk
