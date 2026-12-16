"""Goal and practice plans for a beginner: easy only, a long run that can hold the
goal, nothing after the goal date, and notes that follow the steps.

From an independent coach's review of Rohit's 5 km non-stop plan (16 Dec 2026):
17 interval sessions he did not need, a long run stuck at 78 minutes with a 21:30
unbroken block for nine weeks (5 km takes him about 53), a hard session two days
after his goal date, and session notes that still described the steps from before
an edit.
"""

from __future__ import annotations

import datetime as dt

from apps.planning import edit_service
from apps.planning.models import TrainingPlan
from planning import edit as rules
from planning.generator import PHASE_SHAPE, Baseline, generate_plan
from planning.practice import generate_goal, generate_practice
from tests.r7_helpers import make_workout, run_walk_steps, tomorrow

START = dt.date(2026, 11, 18)
TARGET = dt.date(2027, 4, 30)
HARD = {"INTERVALS", "TEMPO"}


def beginner() -> Baseline:
    """Close to Rohit in November: ~4.5 km a week, 6:36 unbroken, 10:40/km."""
    return Baseline(run_km_per_week=4.5, longest_run_s=396, run_pace_s_per_km=640,
                    walk_pace_s_per_km=900,
                    available_days={"2": True, "4": True, "6": True}, long_run_day=6,
                    runs_per_week=3, demonstrated_longest_s=834)


def sessions(plan):
    return [s for w in plan.weeks for s in w.sessions]


# --- easy only ----------------------------------------------------------------------

def test_a_goal_plan_has_no_hard_sessions():
    plan, _ = generate_goal(START, TARGET, 5.0, beginner())
    assert not {s.kind for s in sessions(plan)} & HARD


def test_a_run_walk_goal_plan_has_no_hard_sessions():
    plan, _ = generate_goal(START, TARGET, 5.0, beginner(), style="run_walk")
    assert not {s.kind for s in sessions(plan)} & HARD


def test_a_practice_plan_has_no_hard_sessions():
    plan = generate_practice(START, beginner(), weeks=16)
    assert not {s.kind for s in sessions(plan)} & HARD


def test_a_race_plan_keeps_its_quality_sessions():
    """Easy-only is for goal and practice plans; a race build is unchanged."""
    plan = generate_plan(START, dt.date(2027, 3, 14), 10.0, beginner())
    assert {s.kind for s in sessions(plan)} & HARD


# --- the long run can hold the goal --------------------------------------------------

def test_a_nonstop_goal_leaves_room_for_the_long_run_to_cover_the_distance():
    """Before: the ceiling came from the milestone ladder alone (11.5 km a week), so
    the long run topped out near 47 min of running against the 53 the goal takes."""
    base = beginner()
    plan, verdict = generate_goal(START, TARGET, 5.0, base)
    assert plan.peak_run_km >= 5.0 / PHASE_SHAPE["AEROBIC"]["long_share"] - 0.05
    longest_long_run = max(s.run_minutes for s in sessions(plan) if s.kind == "LONG")
    assert longest_long_run * 60 >= verdict.needs_s


# --- nothing after the date -----------------------------------------------------------

def test_no_session_lands_after_the_goal_date():
    for target in (TARGET, TARGET + dt.timedelta(days=2), TARGET + dt.timedelta(days=5)):
        plan, _ = generate_goal(START, target, 5.0, beginner())
        assert max(s.date for s in sessions(plan)) <= target


def test_a_goal_plan_stops_movers_at_its_date(athlete):
    plan = TrainingPlan.objects.create(
        athlete=athlete, name="5 km", status="proposed", generator_version="g1",
        summary={"kind": "goal", "target_date": "2027-04-30"})
    assert plan.last_session_date() == TARGET


def test_a_practice_plan_has_no_last_date(athlete):
    plan = TrainingPlan.objects.create(athlete=athlete, name="Practice", status="proposed",
                                       generator_version="g1", summary={"kind": "practice"})
    assert plan.last_session_date() is None


# --- notes follow the steps -----------------------------------------------------------

def _steps(*runs, walk=120):
    out = [{"kind": "warmup", "duration_s": 300, "intensity": "walk"}]
    for i, seconds in enumerate(runs):
        if i:
            out.append({"kind": "walk", "duration_s": walk, "intensity": "walk"})
        out.append({"kind": "run", "duration_s": seconds, "intensity": "easy"})
    return out


def test_summary_for_the_three_shapes():
    assert rules.summary_for(_steps(600)) == "One continuous 10:00 run."
    assert rules.summary_for(_steps(180, 180, 180)) == \
        "3 run blocks of about 3:00 with walks between."
    assert rules.summary_for(_steps(210, 390, 180)) == \
        "One unbroken 6:30 run, plus 2 shorter blocks with walks between."


def test_only_a_generated_opening_is_rewritten():
    steps = _steps(150, 150, 150)
    assert rules.refresh_description(
        "3 run blocks of about 3:00 with walks between. Effort: Easy.", steps) == \
        "3 run blocks of about 2:30 with walks between. Effort: Easy."
    assert rules.refresh_description("My own words.", steps) == "My own words."
    assert rules.refresh_description("", steps) == ""


def test_an_edit_rewrites_the_notes_and_undo_restores_them(athlete):
    w = make_workout(athlete, tomorrow(athlete), steps=run_walk_steps(blocks=3))
    w.description = "3 run blocks of about 4:00 with walks between. Effort: Easy."
    w.save(update_fields=["description"])

    edit_service.edit_workout(athlete, w.pk, {"steps": rules.edit_items(_steps(150, 150))},
                              via="app")
    w.refresh_from_db()
    assert w.description == "2 run blocks of about 2:30 with walks between. Effort: Easy."

    edit_service.undo_edit(athlete, w.pk)
    w.refresh_from_db()
    assert w.description.startswith("3 run blocks of about 4:00")
