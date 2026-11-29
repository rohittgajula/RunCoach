"""Repair workouts whose duration_s stopped matching their steps.

`cascade_service._scale` read a step key called `seconds`. Run steps have never
had one — theirs is `duration_s`, and `seconds` belongs to strength exercises. So
no step was ever scaled, the sum of the "scaled" steps was always 0, and
duration_s fell through to `max(300, duration_s * factor)`.

The result was a workout whose steps added up to 45 minutes, whose title said
"45m hard fast repeats", and whose duration_s said 300. The steps are what the
watch receives and what the workout bar draws; duration_s is what the plan, the
calendar, the weekly totals and the load maths read, so every one of those
disagreed with the session the athlete could actually see.

This sets duration_s back to the sum of the steps and rewrites any minutes in the
title to match. The steps are treated as the truth because they are what was
shown, what was sent to the watch, and what `load` was computed from — `_scale`
never touched load, so load already agrees with the full steps.

Note what this does NOT do: it does not apply the reduction the cascade intended.
That reduction never happened to the steps, so these sessions have always really
been full length. Making the number honest is a repair; quietly shortening the
sessions now would be a change to someone's training plan, which is not a
migration's business. If the athlete wants the cascade's reduction, it can be
re-run against the fixed code.

Scoped to adjusted_by="cascade" because that is exactly the set this bug touched:
at the time of writing, 44 of 309 workouts with step durations disagreed, all 44
of them cascade-adjusted and all still "planned". Nothing completed is rewritten.

The regex is inlined rather than imported from planning/edit.retitle, so this
migration keeps doing what it did today even if that helper changes later.
"""

from __future__ import annotations

import re

from django.db import migrations

MINUTES = re.compile(r"\b\d+m\b")


def _retitle(title: str, total_s: int) -> str:
    """Same rule as planning.edit.retitle: only rewrite an unambiguous single
    "45m", never a title like "Intervals 5 x 2:00" with no minute figure, and
    never one with two (which would leave it ambiguous which was the length)."""
    found = MINUTES.findall(title or "")
    if len(found) != 1:
        return title
    return MINUTES.sub(f"{round(total_s / 60)}m", title, count=1)


def repair(apps, schema_editor):
    PlannedWorkout = apps.get_model("planning", "PlannedWorkout")
    fixed = []
    for workout in PlannedWorkout.objects.filter(adjusted_by="cascade").only(
        "id", "duration_s", "steps", "title"
    ):
        total = sum(int(s.get("duration_s") or 0) for s in (workout.steps or []))
        # A workout with no step durations has nothing truer to fall back on, so
        # it keeps whatever it has rather than being set to zero.
        if not total or total == workout.duration_s:
            continue
        workout.duration_s = total
        workout.title = _retitle(workout.title, total)[:120]
        fixed.append(workout)
    if fixed:
        PlannedWorkout.objects.bulk_update(fixed, ["duration_s", "title"])


def noop(apps, schema_editor):
    """Nothing to undo. The previous values were wrong, and the originals they
    were derived from are still in each row's `original` field."""


class Migration(migrations.Migration):
    dependencies = [("planning", "0014_r22_drop_exercise_library")]
    operations = [migrations.RunPython(repair, noop)]
