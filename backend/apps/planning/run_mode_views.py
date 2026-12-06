"""Switch one session, or every eligible session in a date range, between running by
heart rate and running to the clock. Changed sessions already on the watch are re-sent."""

from __future__ import annotations

import datetime as dt

from django.db import transaction
from rest_framework import status as http
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.athletes.models import Athlete
from planning.garmin_workout import HR_MODE_KINDS

from .garmin_sync import resync_on_garmin
from .models import PlannedWorkout
from .presenters import workout_json
from .run_mode import MODES, can_switch

WORD = {"default": "", "hr": "hr", "time": "time"}


def _mode(request):
    mode = WORD.get(str(request.data.get("mode", "")))
    return mode if mode in MODES else None


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def workout_run_mode(request, pk: int):
    """POST {mode: "hr" | "time" | "default"} -> the workout."""
    athlete = Athlete.objects.get(user=request.user)
    mode = _mode(request)
    if mode is None:
        return Response({"mode": "Use hr, time or default."}, status=http.HTTP_400_BAD_REQUEST)
    with transaction.atomic():
        w = PlannedWorkout.objects.select_for_update().filter(athlete=athlete, pk=pk).first()
        if w is None:
            return Response(status=http.HTTP_404_NOT_FOUND)
        if not can_switch(w, athlete.local_today):
            return Response({"detail": "Only upcoming easy, long and run/walk sessions can switch."},
                            status=http.HTTP_400_BAD_REQUEST)
        if w.run_mode != mode:
            w.run_mode = mode
            w.save(update_fields=["run_mode"])
            resync_on_garmin(athlete, [w.pk])
    return Response(workout_json(w))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def workout_alert_hr(request, pk: int):
    """POST {alert_hr: 100-200 | null} -> the workout. The watch buzzes only when HR goes
    above it for this session; null goes back to the athlete's setting."""
    athlete = Athlete.objects.get(user=request.user)
    value = request.data.get("alert_hr")
    if value in ("", None):
        value = None
    else:
        try:
            value = int(value)
        except (TypeError, ValueError):
            value = -1
        if not 100 <= value <= 200:
            return Response({"alert_hr": "Pick a number between 100 and 200 bpm."},
                            status=http.HTTP_400_BAD_REQUEST)
    with transaction.atomic():
        w = PlannedWorkout.objects.select_for_update().filter(athlete=athlete, pk=pk).first()
        if w is None:
            return Response(status=http.HTTP_404_NOT_FOUND)
        if w.status != PlannedWorkout.Status.PLANNED or w.date < athlete.local_today:
            return Response({"detail": "Only upcoming sessions can change."},
                            status=http.HTTP_400_BAD_REQUEST)
        if w.alert_hr != value:
            w.alert_hr = value
            w.save(update_fields=["alert_hr"])
            resync_on_garmin(athlete, [w.pk])
    return Response(workout_json(w))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def workout_pace_alert(request, pk: int):
    """POST {slow_s, fast_s} (s/km) or both null -> the workout. Pace warnings on this
    session's run blocks, on top of its HR alerts; null goes back to the setting."""
    from apps.athletes.serializers import pace_range_problem

    athlete = Athlete.objects.get(user=request.user)
    slow, fast = request.data.get("slow_s"), request.data.get("fast_s")
    if slow in ("", None) and fast in ("", None):
        slow = fast = None
    else:
        try:
            slow, fast = int(slow), int(fast)
        except (TypeError, ValueError):
            return Response({"slow_s": "Set both paces, or clear both."},
                            status=http.HTTP_400_BAD_REQUEST)
        problem = pace_range_problem(slow, fast)
        if problem:
            return Response({"slow_s": problem}, status=http.HTTP_400_BAD_REQUEST)
    with transaction.atomic():
        w = PlannedWorkout.objects.select_for_update().filter(athlete=athlete, pk=pk).first()
        if w is None:
            return Response(status=http.HTTP_404_NOT_FOUND)
        if w.status != PlannedWorkout.Status.PLANNED or w.date < athlete.local_today:
            return Response({"detail": "Only upcoming sessions can change."},
                            status=http.HTTP_400_BAD_REQUEST)
        if (w.pace_slow_s, w.pace_fast_s) != (slow, fast):
            w.pace_slow_s, w.pace_fast_s = slow, fast
            w.save(update_fields=["pace_slow_s", "pace_fast_s"])
            resync_on_garmin(athlete, [w.pk])
    return Response(workout_json(w))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def range_run_mode(request):
    """POST {start, end, mode} -> {updated, watch_updated}: every upcoming easy, long and
    run/walk session in [start, end] switches."""
    athlete = Athlete.objects.get(user=request.user)
    mode = _mode(request)
    try:
        start = dt.date.fromisoformat(str(request.data.get("start")))
        end = dt.date.fromisoformat(str(request.data.get("end")))
    except ValueError:
        return Response({"detail": "start and end must be dates."}, status=http.HTTP_400_BAD_REQUEST)
    if mode is None or end < start or (end - start).days > 31:
        return Response({"detail": "Give a mode and a range of up to a month."},
                        status=http.HTTP_400_BAD_REQUEST)
    with transaction.atomic():
        rows = list(PlannedWorkout.objects.select_for_update().filter(
            athlete=athlete, status=PlannedWorkout.Status.PLANNED, kind__in=HR_MODE_KINDS,
            date__gte=max(start, athlete.local_today), date__lte=end).exclude(run_mode=mode))
        for w in rows:
            w.run_mode = mode
            w.save(update_fields=["run_mode"])
        watch = resync_on_garmin(athlete, [w.pk for w in rows]) if rows else 0
    return Response({"updated": len(rows), "watch_updated": watch})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def workout_free_run(request, pk: int):
    """POST {free_run: bool} -> the workout. On: the run is not scored against the plan,
    and its overview compares it with his own history instead."""
    athlete = Athlete.objects.get(user=request.user)
    value = request.data.get("free_run")
    if not isinstance(value, bool):
        return Response({"free_run": "Send true or false."}, status=http.HTTP_400_BAD_REQUEST)
    w = PlannedWorkout.objects.filter(athlete=athlete, pk=pk).first()
    if w is None:
        return Response(status=http.HTTP_404_NOT_FOUND)
    if w.free_run != value:
        w.free_run = value
        w.save(update_fields=["free_run"])
    return Response(workout_json(w))
