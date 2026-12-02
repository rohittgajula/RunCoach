"""Run log endpoints: the Progress tab's run-by-run table and the after-run overview
on Today. The maths is in analysis.run_log; this file only reads the database."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from analysis import run_log as rl
from analysis.improving import is_indoor

from .models import Activity, ActivityRecord

HISTORY_DAYS = 365
MAX_ROWS = 150
CACHE_S = 60 * 60 * 24 * 7


def ceiling_for(athlete) -> int:
    band = athlete.easy_hr_band()
    return int(band[1]) if band else int(athlete.hr_easy_max)


def _run_segments(activity) -> list[dict]:
    return [{"start": s.start_offset_s, "duration": s.duration_s}
            for s in activity.segments.all() if s.kind == "run"]


def _records(activity) -> list[dict]:
    return [{"t": t, "hr": hr, "speed": sp, "cadence": cad} for t, hr, sp, cad in
            ActivityRecord.objects.filter(activity=activity).order_by("offset_s")
            .values_list("offset_s", "heart_rate", "speed_mps", "cadence_spm")]


def _above_s(activity, ceiling: int) -> int | None:
    key = f"runlog:above:{activity.pk}:{activity.segmentation_version}:{ceiling}"
    value = cache.get(key)
    if value is None:
        value = rl.above_seconds(_records(activity), _run_segments(activity), ceiling)
        cache.set(key, -1 if value is None else value, CACHE_S)
    return None if value == -1 else value


def _runs(athlete):
    since = athlete.local_today - dt.timedelta(days=HISTORY_DAYS)
    qs = (Activity.objects.filter(athlete=athlete, sport__icontains="run", local_date__gte=since)
          .exclude(quality__decision="exclude")
          .select_related("metrics").prefetch_related("segments").order_by("-started_at"))
    acts = [a for a in qs[:MAX_ROWS * 2] if not is_indoor(a.sport)
            and getattr(a, "metrics", None) and a.metrics.run_block_count > 0][:MAX_ROWS]
    acts.reverse()
    return acts


def row_for(activity, ceiling: int) -> dict:
    m = activity.metrics
    return {
        "id": activity.pk, "date": activity.local_date.isoformat(),
        "started": activity.started_at.isoformat(),
        "running_min": round(m.run_duration_s / 60, 1),
        "longest_min": round(m.longest_run_s / 60, 1),
        "running_hr": m.avg_run_hr,
        "pace": round(m.run_pace_s_per_km) if m.run_pace_s_per_km else None,
        "above_s": _above_s(activity, ceiling),
    }


def _label_rows(rows: list[dict], acts, tz: str) -> None:
    """"10 Nov am" / "10 Nov pm" when two runs share a day."""
    by_day: dict[str, int] = {}
    for r in rows:
        by_day[r["date"]] = by_day.get(r["date"], 0) + 1
    for r, a in zip(rows, acts):
        r["part"] = ("am" if a.started_at.astimezone(ZoneInfo(tz)).hour < 12 else "pm") if by_day[r["date"]] > 1 else ""


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def run_log_view(request):
    athlete = request.user.athlete
    ceiling = ceiling_for(athlete)
    acts = _runs(athlete)
    rows = [row_for(a, ceiling) for a in acts]
    _label_rows(rows, acts, athlete.timezone or "UTC")
    return Response({"ceiling": ceiling, "rows": rows,
                     "story": rl.progress_story(rows, ceiling)})


def overview_for(athlete, activity) -> dict:
    ceiling = ceiling_for(athlete)
    records, runs = _records(activity), _run_segments(activity)
    this = row_for(activity, ceiling)
    history = [row_for(a, ceiling) for a in _runs(athlete)
               if a.local_date >= activity.local_date - dt.timedelta(days=max(rl.WINDOWS))]
    blocks = [{"kind": s.kind, "duration_s": round(s.duration_s), "hr_start": s.hr_start,
               "hr_end": s.hr_end, "hr_max": s.hr_max,
               "pace": round(s.avg_pace_s_per_km) if s.avg_pace_s_per_km else None}
              for s in activity.segments.all().order_by("index") if s.duration_s >= 20]
    windows = rl.compare_windows(this, history)
    return {
        "available": True, "activity_id": activity.pk, "date": this["date"], "ceiling": ceiling,
        "this_run": this, "blocks": blocks, "windows": windows,
        "checks": rl.overview_checks(spike_list=rl.spikes(records, runs), pause_list=rl.pauses(records),
                                     lock_s=rl.cadence_lock(records, runs), above_s=this["above_s"],
                                     ceiling=ceiling, blocks=blocks),
        "compared": rl.compare_text(this, windows),
    }


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def run_overview_view(request, pk: int):
    athlete = request.user.athlete
    activity = get_object_or_404(Activity, pk=pk, athlete=athlete)
    if is_indoor(activity.sport) or not getattr(activity, "metrics", None) \
            or activity.metrics.run_block_count <= 0:
        return Response({"available": False})
    return Response(overview_for(athlete, activity))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def latest_run_overview_view(request):
    """Today: the newest outdoor run from today, if any."""
    athlete = request.user.athlete
    act = (Activity.objects.filter(athlete=athlete, sport__icontains="run",
                                   local_date=athlete.local_today)
           .select_related("metrics").order_by("-started_at").first())
    if not act or is_indoor(act.sport) or not getattr(act, "metrics", None) \
            or act.metrics.run_block_count <= 0:
        return Response({"available": False})
    return Response(overview_for(athlete, act))
