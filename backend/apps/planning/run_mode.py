"""Heart-rate run/walk, per session.

The athlete's setting (Athlete.run_by_hr) is the default; a single session or a whole
week can be switched either way (PlannedWorkout.run_mode "hr" / "time"; "" = default).
Only easy, long and run/walk sessions can run by heart rate.
"""

from __future__ import annotations

from planning.garmin_workout import HR_MODE_KINDS

MODES = ("hr", "time", "")


def numbers(athlete) -> dict:
    return {"run_to": athlete.hr_easy_max, "walk_to": athlete.hr_walk_resume}


def workout_hr_mode(workout) -> dict | None:
    """{run_to, walk_to} when this session runs by heart rate, else None."""
    if workout.kind not in HR_MODE_KINDS:
        return None
    mode = getattr(workout, "run_mode", "") or ""
    if mode == "time":
        return None
    if mode == "hr" or workout.athlete.run_by_hr:
        return numbers(workout.athlete)
    return None


def can_switch(workout, today) -> bool:
    return (workout.kind in HR_MODE_KINDS and workout.status == "planned"
            and workout.date >= today)
