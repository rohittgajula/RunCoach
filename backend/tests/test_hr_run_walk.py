"""Heart-rate run/walk: run until HR reaches the easy top, walk until it falls back,
repeat. The plan's minutes stay; on the watch they become HR-ended steps and a cap."""

import datetime as dt

import pytest

from analysis.compliance import evaluate
from apps.planning.models import PlannedWorkout
from planning.garmin_workout import build_payload, hr_mode_plan, payload_hash
from tests.r7_helpers import make_workout, tomorrow

# 29 Nov "Long run 36m": walk 5, run 5, walk 6, run 4:30, walk 6, run 4:30, walk 5.
LONG = [
    {"kind": "warmup", "duration_s": 300, "intensity": "walk", "label": "Walk warm-up"},
    {"kind": "run", "duration_s": 300, "intensity": "easy", "label": "Run 5:00", "hr_min": 130, "hr_max": 145},
    {"kind": "walk", "duration_s": 360, "intensity": "walk", "label": "Walk 6:00"},
    {"kind": "run", "duration_s": 270, "intensity": "easy", "label": "Run 4:30", "hr_min": 130, "hr_max": 145},
    {"kind": "walk", "duration_s": 360, "intensity": "walk", "label": "Walk 6:00"},
    {"kind": "run", "duration_s": 270, "intensity": "easy", "label": "Run 4:30", "hr_min": 130, "hr_max": 145},
    {"kind": "cooldown", "duration_s": 300, "intensity": "walk", "label": "Walk cool-down"},
]
MODE = {"run_to": 148, "walk_to": 125}
HR = {"resting_hr": 61, "hr_easy_min": 135, "hr_easy_max": 148, "hr_ceiling": 155}


def test_shape_keeps_warm_cool_and_caps_running():
    shape = hr_mode_plan(LONG, 148, 125)
    assert shape == {"total_s": 2160, "warm_s": 300, "cool_s": 300, "run_s": 840, "run_cap_s": 1008,
                     "reps": 5, "run_to": 148, "walk_to": 125}


def test_payload_runs_until_and_walks_until_heart_rate():
    p = build_payload({"title": "Long run 36m", "duration_s": 2160, "steps": LONG,
                       "kind": "LONG", "hr_mode": MODE, "hr": HR})
    steps = p["workoutSegments"][0]["workoutSteps"]
    assert [s["type"] for s in steps] == ["ExecutableStepDTO", "RepeatGroupDTO", "ExecutableStepDTO"]
    group = steps[1]
    assert group["numberOfIterations"] == 5
    run, walk = group["workoutSteps"]
    assert run["endCondition"]["conditionTypeKey"] == "heart.rate"
    assert (run["endConditionValue"], run["endConditionCompare"]) == (148.0, "gt")
    assert (walk["endConditionValue"], walk["endConditionCompare"]) == (125.0, "lt")
    assert (run["targetValueOne"], run["targetValueTwo"]) == (135.0, 148.0)
    assert steps[0]["endCondition"]["conditionTypeKey"] == "time"
    assert p["estimatedDurationInSecs"] == 2160


def test_estimate_comes_from_steps_not_a_wrong_stored_duration():
    # A cascade-adjusted workout can carry duration_s = 300 over 36 min of steps.
    p = build_payload({"title": "Long run", "duration_s": 300, "steps": LONG,
                       "kind": "LONG", "hr_mode": MODE, "hr": HR})
    assert p["estimatedDurationInSecs"] == 2160 and "about 36 min" in p["description"]
    assert "Run until 148" in p["description"] and "stop running at 17 min" in p["description"]


def test_without_mode_payload_is_unchanged():
    base = {"title": "Long run 36m", "duration_s": 2160, "steps": LONG, "hr": HR}
    assert payload_hash(build_payload(base), "2026-11-29") == payload_hash(
        build_payload({**base, "kind": "LONG"}), "2026-11-29")
    assert "endConditionCompare" not in str(build_payload(base))


def test_intervals_and_edited_steps_stay_on_time():
    edited = [dict(LONG[1], target="hr")]
    assert hr_mode_plan(edited, 148, 125) is None
    p = build_payload({"title": "x", "duration_s": 600, "steps": LONG, "kind": "INTERVALS",
                       "hr_mode": MODE, "hr": HR})
    assert "endConditionCompare" not in str(p)


# 29 Nov as run: 46 min, 25 min running, peaks 139/142/151/148, walks back to ~114-128.
ACTUAL = {
    "duration_s": 2747, "run_duration_s": 1506, "longest_run_s": 558, "time_in_zone": None,
    "run_blocks": [{"duration_s": 300, "hr_max": 139}, {"duration_s": 264, "hr_max": 142},
                   {"duration_s": 558, "hr_max": 151}, {"duration_s": 378, "hr_max": 148}],
    "walk_blocks": [{"between": False, "hr_end": 108}, {"between": True, "hr_end": 114},
                    {"between": True, "hr_end": 117}, {"between": True, "hr_end": 128},
                    {"between": False, "hr_end": 125}],
}
PLANNED = {"kind": "LONG", "duration_s": 2160, "target_zone": "Z2", "steps": LONG}


def test_score_in_heart_rate_mode_is_about_cap_top_and_recovery():
    result = evaluate(PLANNED, ACTUAL, 155, hr_mode=MODE)
    by = {c["key"]: c["status"] for c in result["checks"]}
    assert result["mode"] == "heart_rate"
    assert by == {"duration": "hit", "run_cap": "missed", "hr_top": "hit", "walk_recovery": "hit"}
    assert "continuous_block" not in by and "run_time" not in by


def test_time_mode_score_unchanged():
    by = {c["key"] for c in evaluate(PLANNED, ACTUAL, 155)["checks"]}
    assert "run_time" in by and "continuous_block" in by


@pytest.mark.django_db
def test_setting_turns_it_on_and_resyncs(api, athlete):
    athlete.hr_easy_max = 148
    athlete.hr_easy_min, athlete.hr_ceiling = 135, 155
    athlete.save()
    w = make_workout(athlete, tomorrow(athlete), kind="LONG", steps=LONG)
    assert api.get(f"/api/workouts/{w.pk}/").json().get("hr_mode") is None
    r = api.patch("/api/athlete/", {"run_by_hr": True, "hr_walk_resume": 125}, format="json")
    assert r.status_code == 200, r.content
    body = api.get(f"/api/workouts/{w.pk}/").json()
    assert body["hr_mode"]["reps"] == 5 and body["hr_mode"]["run_to"] == 148
    # The plan's minutes are unchanged (only the HR targets follow the new settings).
    stored = PlannedWorkout.objects.get(pk=w.pk).steps
    assert [(s["kind"], s["duration_s"]) for s in stored] == [(s["kind"], s["duration_s"]) for s in LONG]


@pytest.mark.django_db
def test_resume_must_sit_well_below_the_top(api, athlete):
    athlete.hr_easy_max = 148
    athlete.save()
    r = api.patch("/api/athlete/", {"run_by_hr": True, "hr_walk_resume": 145}, format="json")
    assert r.status_code == 400 and "hr_walk_resume" in r.json()


# --- Per day and per week ------------------------------------------------------------

@pytest.mark.django_db
def test_one_day_by_heart_rate_while_setting_is_off(api, athlete):
    athlete.hr_easy_max, athlete.hr_walk_resume = 148, 125
    athlete.save()
    w = make_workout(athlete, tomorrow(athlete), kind="LONG", steps=LONG)
    other = make_workout(athlete, tomorrow(athlete, 2), kind="LONG", steps=LONG)
    r = api.post(f"/api/workouts/{w.pk}/run-mode/", {"mode": "hr"}, format="json")
    assert r.status_code == 200, r.content
    assert r.json()["run_mode"] == "hr" and r.json()["hr_mode"]["run_to"] == 148
    assert api.get(f"/api/workouts/{other.pk}/").json()["hr_mode"] is None


@pytest.mark.django_db
def test_one_day_by_time_while_setting_is_on(api, athlete):
    athlete.run_by_hr, athlete.hr_easy_max, athlete.hr_walk_resume = True, 148, 125
    athlete.save()
    w = make_workout(athlete, tomorrow(athlete), kind="LONG", steps=LONG)
    body = api.post(f"/api/workouts/{w.pk}/run-mode/", {"mode": "time"}, format="json").json()
    assert body["run_mode"] == "time" and body["hr_mode"] is None
    body = api.post(f"/api/workouts/{w.pk}/run-mode/", {"mode": "default"}, format="json").json()
    assert body["run_mode"] == "" and body["hr_mode"] is not None


@pytest.mark.django_db
def test_week_switch_only_touches_upcoming_easy_sessions(api, athlete):
    athlete.hr_easy_max, athlete.hr_walk_resume = 148, 125
    athlete.save()
    today = athlete.local_today
    easy = [make_workout(athlete, tomorrow(athlete, d), kind="RUN_WALK", steps=LONG) for d in (1, 3)]
    hard = make_workout(athlete, tomorrow(athlete, 2), kind="INTERVALS", steps=LONG)
    past = make_workout(athlete, today - dt.timedelta(days=1), kind="RUN_WALK", steps=LONG)
    r = api.post("/api/plans/active/run-mode/", {"start": str(today - dt.timedelta(days=2)),
                                                 "end": str(today + dt.timedelta(days=4)),
                                                 "mode": "hr"}, format="json")
    assert r.status_code == 200 and r.json()["updated"] == 2
    modes = dict(PlannedWorkout.objects.values_list("pk", "run_mode"))
    assert [modes[w.pk] for w in easy] == ["hr", "hr"]
    assert modes[hard.pk] == "" and modes[past.pk] == ""


@pytest.mark.django_db
def test_cannot_switch_a_hard_or_past_session(api, athlete):
    hard = make_workout(athlete, tomorrow(athlete), kind="INTERVALS", steps=LONG)
    assert api.post(f"/api/workouts/{hard.pk}/run-mode/", {"mode": "hr"}, format="json").status_code == 400


@pytest.mark.django_db
def test_per_day_choice_survives_a_rebuilt_plan(athlete):
    from apps.planning.models import TrainingPlan
    from apps.planning.run_mode import carry_run_modes

    hr_day, time_day = tomorrow(athlete, 2), tomorrow(athlete, 4)
    for day, mode in ((hr_day, "hr"), (time_day, "time")):
        w = make_workout(athlete, day, kind="RUN_WALK", steps=LONG)
        w.run_mode = mode
        w.save()
    new_plan = TrainingPlan.objects.create(athlete=athlete, name="Rebuilt", status="proposed",
                                           generator_version="g1")
    rows = [PlannedWorkout(athlete=athlete, plan=new_plan, date=hr_day, kind="LONG", title="x",
                           duration_s=600, load=1, steps=LONG),
            PlannedWorkout(athlete=athlete, plan=new_plan, date=time_day, kind="INTERVALS",
                           title="y", duration_s=600, load=1, steps=LONG),
            PlannedWorkout(athlete=athlete, plan=new_plan, date=tomorrow(athlete, 5),
                           kind="RUN_WALK", title="z", duration_s=600, load=1, steps=LONG)]
    assert carry_run_modes(athlete, rows) == 1
    assert [r.run_mode for r in rows] == ["hr", "", ""]   # intervals can't run by HR


@pytest.mark.django_db
def test_choice_changed_after_proposal_survives_acceptance(athlete):
    """Proposal built (carrying nothing), then he switches days on the active plan,
    then accepts: the new plan has his latest choices, including a switch back."""
    from apps.planning.models import TrainingPlan
    from apps.planning.plan_store import accept_plan

    hr_day, back_day, hard_day = tomorrow(athlete, 2), tomorrow(athlete, 3), tomorrow(athlete, 4)
    for day in (hr_day, back_day, hard_day):
        make_workout(athlete, day, kind="RUN_WALK", steps=LONG)
    proposal = TrainingPlan.objects.create(athlete=athlete, name="Rebuilt", status="proposed",
                                           generator_version="g1")
    mk = lambda day, kind, mode="": PlannedWorkout.objects.create(  # noqa: E731
        athlete=athlete, plan=proposal, date=day, kind=kind, title="x", duration_s=600,
        load=1, steps=LONG, run_mode=mode)
    new_hr, new_back, new_hard = mk(hr_day, "LONG"), mk(back_day, "EASY", "hr"), mk(hard_day, "INTERVALS")
    # After the proposal: hr_day → HR, back_day reset to default, hard_day → HR (new one is intervals).
    PlannedWorkout.objects.filter(plan__status="active", date__in=[hr_day, hard_day]).update(run_mode="hr")
    accept_plan(proposal)
    modes = dict(PlannedWorkout.objects.filter(plan=proposal).values_list("pk", "run_mode"))
    assert (modes[new_hr.pk], modes[new_back.pk], modes[new_hard.pk]) == ("hr", "", "")


def test_app_edited_steps_with_auto_targets_still_run_by_heart_rate():
    """18 Dec 2026: every session rebuilt through the editor carries target "auto";
    switched to heart rate, the watch still got the timed blocks."""
    edited = [dict(s, target="auto") for s in LONG]
    assert hr_mode_plan(edited, 145, 125) is not None
    p = build_payload({"title": "x", "duration_s": 2160, "steps": edited, "kind": "RUN_WALK",
                       "hr_mode": MODE, "hr": HR})
    assert "endConditionCompare" in str(p)
    assert hr_mode_plan([dict(LONG[1], target="pace")], 145, 125) is None
