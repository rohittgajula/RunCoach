"""Scaling one workout down: `cascade_service._scale`.

`test_cascade.py` covers `planning/cascade.py`, which decides how much each week
should come down by. Nothing covered the function that applies that decision to an
actual workout, and that is where the bug was: it read a step key named `seconds`,
which run steps have never had — `duration_s` is the real one, and `seconds`
belongs to strength exercises. So no step was ever scaled, the sum of the scaled
steps was always 0, and `duration_s` fell through to `max(300, duration_s *
factor)`.

The visible result on Rohit's plan was a session titled "45m hard fast repeats"
whose steps added up to 45 minutes and whose `duration_s` said 5, because the
`max(300, ...)` floor caught every one of them.

The assertion that would have caught it, and the one this file is really about:
**a workout's duration_s equals the sum of its steps.** The steps are what the
watch receives and what the workout bar draws; duration_s is what the plan, the
calendar, the weekly totals and the load maths read. When those disagree the app
is showing two different sessions for the same day.
"""

from __future__ import annotations

import pytest

from apps.planning.cascade_service import MIN_STEP_S, WALKING_KINDS, _scale
from planning import edit as rules

from .r7_helpers import make_workout


def steps_of(*pairs):
    return [{"kind": kind, "duration_s": seconds, "intensity": "walk" if kind in
             WALKING_KINDS else "easy", "label": f"{kind} {seconds}s",
             "pace_min_s": None, "pace_max_s": None, "hr_min": None, "hr_max": None}
            for kind, seconds in pairs]


RUN_WALK = (("warmup", 300), ("run", 600), ("walk", 120), ("run", 600),
            ("walk", 120), ("run", 600), ("cooldown", 300))


def workout(athlete, steps=None, title="45m run/walk"):
    w = make_workout(athlete, steps=steps if steps is not None else steps_of(*RUN_WALK))
    w.title = title
    w.save(update_fields=["title"])
    return w


# --- the invariant -----------------------------------------------------------

@pytest.mark.parametrize("factor", [0.9, 0.75, 0.5, 0.25, 0.1, 1.0])
def test_duration_always_equals_the_sum_of_the_steps(athlete, factor):
    """The whole bug, in one assertion, at every factor the cascade can produce."""
    w = workout(athlete)
    _scale(w, factor)
    w.refresh_from_db()
    assert w.duration_s == rules.total_s(w.steps)


def test_the_steps_actually_shrink(athlete):
    """They never did. `seconds` was not a key run steps have, so every step came
    through untouched while the scalar was cut — which is how a 45-minute step
    list ended up filed as a five-minute session."""
    w = workout(athlete)
    before = rules.total_s(w.steps)
    _scale(w, 0.5)
    w.refresh_from_db()
    assert rules.total_s(w.steps) < before


def test_a_small_factor_does_not_hit_a_floor_that_desynchronises_it(athlete):
    """`max(300, ...)` on duration_s was the thing that made the two numbers
    disagree. A heavily scaled session must still add up."""
    w = workout(athlete)
    _scale(w, 0.1)
    w.refresh_from_db()
    assert w.duration_s == rules.total_s(w.steps)
    assert w.duration_s > 0


# --- what scaling keeps ------------------------------------------------------

def test_the_walking_is_not_taken_away(athlete):
    """Shortening the walk breaks of a run/walk is the opposite of making the
    session easier."""
    w = workout(athlete)
    _scale(w, 0.5)
    w.refresh_from_db()
    walks = [s["duration_s"] for s in w.steps if s["kind"] in WALKING_KINDS]
    assert walks == [120, 120]


def test_recovery_between_intervals_counts_as_walking(athlete):
    w = workout(athlete, steps_of(("warmup", 300), ("interval", 120), ("recovery", 60),
                                  ("interval", 120), ("cooldown", 300)))
    _scale(w, 0.5)
    w.refresh_from_db()
    assert [s["duration_s"] for s in w.steps if s["kind"] == "recovery"] == [60]
    assert [s["duration_s"] for s in w.steps if s["kind"] == "interval"] == [60, 60]


def test_no_running_step_is_scaled_into_nothing(athlete):
    w = workout(athlete, steps_of(("run", 90), ("walk", 60), ("run", 90)))
    _scale(w, 0.05)
    w.refresh_from_db()
    assert all(s["duration_s"] >= MIN_STEP_S for s in w.steps if s["kind"] == "run")


def test_the_shape_of_the_session_survives(athlete):
    w = workout(athlete)
    kinds_before = [s["kind"] for s in w.steps]
    _scale(w, 0.5)
    w.refresh_from_db()
    assert [s["kind"] for s in w.steps] == kinds_before
    assert w.adjusted_by == "cascade"


# --- the title ---------------------------------------------------------------

def test_the_title_stops_claiming_the_old_length(athlete):
    """A title reading 45m over a 25m session is the symptom Rohit actually saw."""
    w = workout(athlete, title="45m run/walk")
    _scale(w, 0.5)
    w.refresh_from_db()
    assert w.title == f"{round(w.duration_s / 60)}m run/walk"
    assert "45m" not in w.title


def test_a_title_with_no_minutes_in_it_is_left_alone(athlete):
    w = workout(athlete, title="Intervals 5 × 2:00")
    _scale(w, 0.5)
    w.refresh_from_db()
    assert w.title == "Intervals 5 × 2:00"


# --- the original is kept so it can be undone --------------------------------

def test_the_original_is_recorded_once(athlete):
    w = workout(athlete)
    first = rules.total_s(w.steps)
    _scale(w, 0.5)
    w.refresh_from_db()
    assert w.original["duration_s"] == first

    # Scaling again must not overwrite the record of what it started as.
    _scale(w, 0.5)
    w.refresh_from_db()
    assert w.original["duration_s"] == first


def test_scaling_twice_compounds_on_the_steps_rather_than_the_scalar(athlete):
    """The old code multiplied duration_s by the factor each time while the steps
    stood still, so the two drifted further apart on every pass."""
    w = workout(athlete)
    _scale(w, 0.5)
    w.refresh_from_db()
    _scale(w, 0.5)
    w.refresh_from_db()
    assert w.duration_s == rules.total_s(w.steps)


# --- the edge the scalar fallback exists for ---------------------------------

def test_a_workout_with_no_steps_falls_back_to_scaling_the_number(athlete):
    w = workout(athlete, steps=[])
    w.duration_s = 1800
    w.save(update_fields=["duration_s"])
    _scale(w, 0.5)
    w.refresh_from_db()
    assert w.duration_s == 900


def test_a_step_with_no_duration_is_not_invented(athlete):
    """Built directly rather than through make_workout, which requires every step
    to carry a duration — the point here is a step that does not."""
    from apps.planning.models import PlannedWorkout

    from .r7_helpers import active_plan

    odd = [{"kind": "run", "label": "no duration"}, *steps_of(("run", 600))]
    w = PlannedWorkout.objects.create(
        athlete=athlete, plan=active_plan(athlete), date=athlete.local_today,
        title="10m run", kind="EASY", duration_s=600, load=20.0, steps=odd,
        description="", target_zone="Z2", status="planned",
    )
    _scale(w, 0.5)
    w.refresh_from_db()
    assert "duration_s" not in w.steps[0]
    assert w.duration_s == rules.total_s(w.steps)
