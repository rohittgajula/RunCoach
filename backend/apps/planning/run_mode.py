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


def carry_run_modes(athlete, rows) -> int:
    """A rebuilt plan keeps his per-day choices: a new (unsaved) row on a date where
    the active plan had a switched session takes that session's run_mode, when the new
    session can run by heart rate. Returns how many carried over."""
    from .models import PlannedWorkout

    chosen = dict(PlannedWorkout.objects.filter(
        athlete=athlete, plan__status="active", status=PlannedWorkout.Status.PLANNED,
        kind__in=HR_MODE_KINDS).exclude(run_mode="").values_list("date", "run_mode"))
    carried = 0
    for row in rows:
        mode = chosen.get(row.date)
        if mode and row.kind in HR_MODE_KINDS and not row.run_mode:
            row.run_mode = mode
            carried += 1
    alerts = dict(PlannedWorkout.objects.filter(
        athlete=athlete, plan__status="active", status=PlannedWorkout.Status.PLANNED,
        alert_hr__isnull=False).values_list("date", "alert_hr"))
    for row in rows:
        if alerts.get(row.date) and not row.alert_hr:
            row.alert_hr = alerts[row.date]      # his "buzz above" for that day stays too
    paces = {d: (s, f) for d, s, f in PlannedWorkout.objects.filter(
        athlete=athlete, plan__status="active", status=PlannedWorkout.Status.PLANNED,
        pace_slow_s__isnull=False, pace_fast_s__isnull=False)
        .values_list("date", "pace_slow_s", "pace_fast_s")}
    for row in rows:
        if row.date in paces and not row.pace_slow_s:
            row.pace_slow_s, row.pace_fast_s = paces[row.date]
    return carried


def sync_run_modes_on_accept(previous, plan, today) -> int:
    """At acceptance the active plan's current choices win over what was carried when
    the proposal was built: a day switched (or switched back) after the proposal was
    made must not be lost. Only dates the active plan has a switchable session on are
    touched. Returns how many proposal sessions changed."""
    from .models import PlannedWorkout

    current = {}
    for date, mode in previous.workouts.filter(
            date__gte=today, status=PlannedWorkout.Status.PLANNED,
            kind__in=HR_MODE_KINDS).values_list("date", "run_mode"):
        # Two sessions on one day: a real choice beats the default.
        current[date] = current.get(date) or mode
    alerts = dict(previous.workouts.filter(
        date__gte=today, status=PlannedWorkout.Status.PLANNED, alert_hr__isnull=False
    ).values_list("date", "alert_hr"))
    for row in plan.workouts.filter(date__in=list(alerts), status=PlannedWorkout.Status.PLANNED):
        if row.alert_hr != alerts[row.date]:
            row.alert_hr = alerts[row.date]
            row.save(update_fields=["alert_hr"])
    paces = {d: (s, f) for d, s, f in previous.workouts.filter(
        date__gte=today, status=PlannedWorkout.Status.PLANNED, pace_slow_s__isnull=False
    ).values_list("date", "pace_slow_s", "pace_fast_s")}
    for row in plan.workouts.filter(date__in=list(paces), status=PlannedWorkout.Status.PLANNED):
        if (row.pace_slow_s, row.pace_fast_s) != paces[row.date]:
            row.pace_slow_s, row.pace_fast_s = paces[row.date]
            row.save(update_fields=["pace_slow_s", "pace_fast_s"])
    changed = 0
    for row in plan.workouts.filter(date__in=list(current), status=PlannedWorkout.Status.PLANNED):
        want = current[row.date] if row.kind in HR_MODE_KINDS else ""
        if row.run_mode != want:
            row.run_mode = want
            row.save(update_fields=["run_mode"])
            changed += 1
    return changed
