"""'Plan not followed': the run is not scored against the plan, and its overview
compares it with his own history instead."""

import datetime as dt

import pytest

from analysis import run_log as rl
from apps.planning.models import PlannedWorkout
from apps.planning.plan_store import accept_plan
from tests.r6_helpers import make_activity


def _row(i, day, longest, total, hr, pace, above):
    return {"id": i, "date": day, "started": f"{day}T07:00:00", "longest_min": longest,
            "running_min": total, "running_hr": hr, "pace": pace, "above_s": above}


HISTORY = [_row(1, "2026-12-02", 3.5, 12.0, 129, 668, 0),
           _row(2, "2026-12-04", 3.5, 12.9, 133, 663, 0)]
TODAY = _row(3, "2026-12-06", 19.8, 38.9, 141, 688, 300)


def test_review_names_the_new_best_and_its_cost():
    blocks = [{"kind": "run", "duration_s": 1188, "hr_start": 129, "hr_end": 150}]
    out = rl.free_run_review(TODAY, HISTORY, 148, blocks)
    titles = " ".join(p["title"] for p in out["positives"])
    assert "19.8 min" in titles and "39 min of running" in titles
    bad = " ".join(n["title"] for n in out["negatives"])
    assert "Running HR 10 bpm above" in bad and "above your ceiling" in bad and "drifted" in bad
    assert out["runs_compared"] == 2 and "cost" in out["verdict"]


def test_review_with_nothing_before():
    assert rl.free_run_review(TODAY, [], 148, [])["runs_compared"] == 0


@pytest.fixture
def done(athlete, proposed_plan):
    plan = accept_plan(proposed_plan)
    w = plan.workouts.order_by("date").first()
    PlannedWorkout.objects.filter(pk=w.pk).update(date=athlete.local_today)
    make_activity(athlete, athlete.local_today - dt.timedelta(days=3), blocks=[{"duration_s": 200}])
    run = make_activity(athlete, athlete.local_today, longest_s=1200,
                        blocks=[{"duration_s": 1200, "hr_max": 150}])
    PlannedWorkout.objects.filter(pk=w.pk).update(status="completed", completed_activity=run)
    w.refresh_from_db()
    return w, run


def test_toggle_drops_the_score_and_adds_the_review(api, done):
    w, run = done
    assert api.get(f"/api/workouts/{w.pk}/").json()["compliance"] is not None
    assert api.get(f"/api/activities/{run.pk}/overview/").json()["free_run_review"] is None

    r = api.post(f"/api/workouts/{w.pk}/free-run/", {"free_run": True}, format="json")
    assert r.status_code == 200 and r.json()["free_run"] is True
    assert api.get(f"/api/workouts/{w.pk}/").json()["compliance"] is None
    ov = api.get(f"/api/activities/{run.pk}/overview/").json()
    assert ov["free_run"] and ov["free_run_review"]["runs_compared"] == 1
    assert api.get(f"/api/activities/{run.pk}/").json()["compliance"] is None
    month = api.get("/api/calendar/month/", {"month": w.date.strftime("%Y-%m")})
    assert month.status_code == 200

    api.post(f"/api/workouts/{w.pk}/free-run/", {"free_run": False}, format="json")
    assert api.get(f"/api/workouts/{w.pk}/").json()["compliance"] is not None
    assert api.post(f"/api/workouts/{w.pk}/free-run/", {"free_run": "yes"},
                    format="json").status_code == 400
