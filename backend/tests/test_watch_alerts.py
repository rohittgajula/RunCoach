"""Watch alerts only when HR is too high: same tops, no real bottom; walks alert
only above the ceiling. Off = payload (and hash) unchanged."""

import pytest

from planning.garmin_workout import build_payload, payload_hash
from tests.r7_helpers import make_workout, tomorrow
from tests.test_hr_run_walk import HR, LONG


def _bands(p):
    out = []
    for s in p["workoutSegments"][0]["workoutSteps"]:
        for x in s.get("workoutSteps", [s]):
            out.append((x["stepType"]["stepTypeKey"], x.get("targetValueOne"), x.get("targetValueTwo")))
    return out


def test_high_only_drops_the_low_edge():
    base = {"title": "Long run", "duration_s": 2160, "steps": LONG, "hr": HR}
    normal = _bands(build_payload(base))
    quiet = _bands(build_payload({**base, "hr": {**HR, "alerts": "high"}}))
    assert ("interval", 130.0, 145.0) in normal
    assert ("interval", 50.0, 145.0) in quiet          # same top, no "too low"
    walks = [b for b in quiet if b[0] in ("recovery", "warmup", "cooldown")]
    assert walks and all(lo == 50.0 and hi == 155.0 for _, lo, hi in walks)


def test_off_is_unchanged():
    base = {"title": "Long run", "duration_s": 2160, "steps": LONG, "hr": HR}
    assert payload_hash(build_payload(base), "2026-12-04") == payload_hash(
        build_payload({**base, "hr": dict(HR)}), "2026-12-04")


@pytest.mark.django_db
def test_setting_is_saved_and_reaches_the_payload(api, athlete):
    from apps.planning.presenters import _garmin_source

    w = make_workout(athlete, tomorrow(athlete), kind="RUN_WALK", steps=LONG)
    assert "alerts" not in _garmin_source(w)["hr"]
    r = api.patch("/api/athlete/", {"watch_alert_high_only": True}, format="json")
    assert r.status_code == 200 and r.json()["watch_alert_high_only"] is True
    w.refresh_from_db()
    assert _garmin_source(w)["hr"]["alerts"] == "high"


def test_own_number_replaces_the_top():
    base = {"title": "Long run", "duration_s": 2160, "steps": LONG,
            "hr": {**HR, "alerts": "high", "alert_hr": 150}}
    bands = _bands(build_payload(base))
    assert ("interval", 50.0, 150.0) in bands
    assert all(hi == 155.0 for k, _, hi in bands if k in ("recovery", "warmup", "cooldown"))


@pytest.mark.django_db
def test_own_number_is_validated_and_sent(api, athlete):
    from apps.planning.presenters import _garmin_source

    assert api.patch("/api/athlete/", {"watch_alert_hr": 90}, format="json").status_code == 400
    r = api.patch("/api/athlete/", {"watch_alert_high_only": True, "watch_alert_hr": 150},
                  format="json")
    assert r.status_code == 200 and r.json()["watch_alert_hr"] == 150
    athlete.refresh_from_db()
    w = make_workout(athlete, tomorrow(athlete), kind="RUN_WALK", steps=LONG)
    assert _garmin_source(w)["hr"]["alert_hr"] == 150


@pytest.mark.django_db
def test_one_day_buzz_above(api, athlete):
    from apps.planning.presenters import _garmin_source

    w = make_workout(athlete, tomorrow(athlete), kind="LONG", steps=LONG)
    other = make_workout(athlete, tomorrow(athlete, 2), kind="LONG", steps=LONG)
    assert api.post(f"/api/workouts/{w.pk}/alert-hr/", {"alert_hr": 99}, format="json").status_code == 400
    r = api.post(f"/api/workouts/{w.pk}/alert-hr/", {"alert_hr": 145}, format="json")
    assert r.status_code == 200 and r.json()["alert_hr"] == 145
    w.refresh_from_db()
    assert _garmin_source(w)["hr"]["alert_hr"] == 145        # on even with the setting off
    assert "alerts" not in _garmin_source(other)["hr"]
    r = api.post(f"/api/workouts/{w.pk}/alert-hr/", {"alert_hr": None}, format="json")
    assert r.json()["alert_hr"] is None


@pytest.mark.django_db
def test_day_number_survives_a_rebuilt_plan(athlete):
    from apps.planning.models import PlannedWorkout, TrainingPlan
    from apps.planning.run_mode import carry_run_modes

    w = make_workout(athlete, tomorrow(athlete, 2), kind="LONG", steps=LONG)
    w.alert_hr = 150
    w.save()
    plan = TrainingPlan.objects.create(athlete=athlete, name="Re", status="proposed",
                                       generator_version="g1")
    row = PlannedWorkout(athlete=athlete, plan=plan, date=w.date, kind="LONG", title="x",
                         duration_s=600, load=1, steps=LONG)
    carry_run_modes(athlete, [row])
    assert row.alert_hr == 150
