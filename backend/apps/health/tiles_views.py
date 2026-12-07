"""Today's tile grid (Today + Health merged): GET /api/today/tiles/, and the run-progress
page behind the "Run progress" tile: GET /api/health/run-progress/.

Each tile is a glance — one number, a line, a 7-day sparkline — and a route to the
stat's full page (the old Health sections). Everything here reads data the app
already stores; nothing is computed that a detail page does not already show.
"""

from __future__ import annotations

import datetime as dt

from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from analysis.run_progress import hard_share, progress

DAYS = 7


def _stat(row, key):
    stats = ((row.raw or {}).get("stats") or {}) if row else {}
    value = stats.get(key)
    return value if isinstance(value, (int, float)) else None


def _spark(rows, days, get):
    by_day = {r.metric_date: r for r in rows}
    out = []
    for d in days:
        r = by_day.get(d)
        v = get(r) if r else None
        out.append(round(v, 1) if isinstance(v, float) else v)
    return out


def _avg(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _hm(seconds):
    if not seconds:
        return None
    m = int(round(seconds / 60))
    return f"{m // 60}h {m % 60:02d}m"


def _tile(key, title, to, value=None, unit="", sub="", tone=None, spark=None, rows=None):
    return {"key": key, "title": title, "to": to, "value": value, "unit": unit, "sub": sub,
            "tone": tone, "spark": spark, "rows": rows or []}


def _run_rows(athlete):
    """Recent runs as run_progress dicts, oldest first, with the plan kind they did."""
    from apps.activities.run_log import _runs
    from apps.planning.models import PlannedWorkout

    acts = _runs(athlete)
    kinds = dict(PlannedWorkout.objects.filter(athlete=athlete, completed_activity__in=acts)
                 .values_list("completed_activity_id", "kind"))
    return [{"id": a.pk, "date": a.local_date.isoformat(), "kind": kinds.get(a.pk),
             "running_s": int(a.metrics.run_duration_s or 0),
             "longest_s": int(a.metrics.longest_run_s or 0),
             "running_hr": a.metrics.avg_run_hr,
             "pace_s": round(a.metrics.run_pace_s_per_km) if a.metrics.run_pace_s_per_km else None,
             "drift": a.metrics.hr_drift_percent,
             "time_in_zone": a.metrics.time_in_zone or None} for a in acts]


def build_tiles(athlete) -> list[dict]:
    from apps.diet.models import Meal, WaterLog
    from apps.diet.services import targets_for
    from apps.diet.water import water_target
    from apps.habits.models import HabitLog
    from apps.health.goals import _weights
    from apps.ingest.models import DailyMetrics
    from apps.planning.models import PlannedWorkout

    today = athlete.local_today
    days = [today - dt.timedelta(days=i) for i in range(DAYS - 1, -1, -1)]
    rows = list(DailyMetrics.objects.filter(athlete=athlete, metric_date__gte=days[0],
                                            metric_date__lte=today).order_by("metric_date"))
    now = next((r for r in reversed(rows) if r.metric_date == today), None)
    latest = lambda field: next((getattr(r, field) for r in reversed(rows)  # noqa: E731
                                 if getattr(r, field) is not None), None)
    tiles = []

    # Sleep (today's row = last night).
    sleep = latest("sleep_seconds")
    avg = _avg([r.sleep_seconds for r in rows[:-1]])
    sub = ""
    if sleep and avg:
        d = round((sleep - avg) / 60)
        sub = f"{abs(d)} min {'more' if d >= 0 else 'less'} than your week"
    tiles.append(_tile("sleep", "Sleep", "/health/sleep", _hm(sleep), "", sub,
                       None if not sleep else "good" if sleep >= 7 * 3600 else "bad"
                       if sleep < 6 * 3600 else "neutral",
                       _spark(rows, days, lambda r: round(r.sleep_seconds / 3600, 1)
                              if r.sleep_seconds else None)))

    # Heart: resting HR first (his ask), HRV, VO2 max.
    rhr, rhr_avg = latest("resting_hr"), _avg([r.resting_hr for r in rows[:-1]])
    vo2 = DailyMetrics.objects.filter(athlete=athlete, vo2max__isnull=False) \
        .order_by("-metric_date").values_list("vo2max", flat=True).first()
    tone = None
    if rhr and rhr_avg:
        tone = "bad" if rhr - rhr_avg >= 5 else "good" if rhr_avg - rhr >= 2 else "neutral"
    tiles.append(_tile("heart", "Heart", "/health/hr", rhr, "bpm resting",
                       f"Week average {round(rhr_avg)}" if rhr_avg else "", tone,
                       _spark(rows, days, lambda r: r.resting_hr),
                       [{"label": "HRV", "value": latest("hrv_overnight_avg"), "unit": "ms"},
                        {"label": "VO2 max", "value": vo2, "unit": ""}]))

    # Recovery: Garmin training readiness + Body Battery.
    ready = now.training_readiness if now else None
    tiles.append(_tile("recovery", "Recovery", "/health/day", ready, "/100",
                       (now.training_readiness_level or "").replace("_", " ").capitalize()
                       if now and now.training_readiness_level else "",
                       None if ready is None else "good" if ready >= 60 else "bad"
                       if ready < 35 else "neutral",
                       _spark(rows, days, lambda r: r.training_readiness),
                       [{"label": "Body Battery", "value": now.body_battery_high if now else None,
                         "unit": "high"}]))

    # Run progress by type.
    runs = _run_rows(athlete)
    prog = progress(runs)
    last = prog["latest"]
    if last:
        tiles.append(_tile("runs", "Run progress", "/health/runs", last["label"], "",
                           last["verdict"], "good" if last["verdict"] == "Improving" else
                           "bad" if last["verdict"] == "Harder than usual" else "neutral",
                           rows=[{"label": p["title"], "value": None, "unit": "",
                                  "tone": p["tone"]} for p in last["points"]]))
    else:
        tiles.append(_tile("runs", "Run progress", "/health/runs", None, "", "No runs yet"))

    # Zones: his easy range, and how the last run sat.
    low, high = athlete.easy_hr_band() or (athlete.hr_easy_min, athlete.hr_easy_max)
    share = hard_share(runs[-1]["time_in_zone"]) if runs else None
    tiles.append(_tile("zones", "Zones", "/health/zones", f"{low}–{high}", "easy",
                       f"Last run {round(share * 100)}% in Zone 3+" if share is not None else
                       f"Walk above {athlete.hr_ceiling}",
                       None if share is None else "bad" if share >= 0.35 else "good"
                       if share <= 0.2 else "neutral"))

    # Training load: this week's running against the plan, Garmin's acute load.
    monday = today - dt.timedelta(days=today.weekday())
    week_runs = [r for r in runs if r["date"] >= monday.isoformat()]
    done_min = round(sum(r["running_s"] for r in week_runs) / 60)
    planned = PlannedWorkout.objects.filter(
        athlete=athlete, date__gte=monday, date__lte=monday + dt.timedelta(days=6),
        plan__status="active").exclude(kind__in=("REST", "STRENGTH", "RACE"))
    planned_min = round(sum(sum(int(s.get("duration_s") or 0) for s in (w.steps or [])
                                if s.get("intensity") != "walk") for w in planned) / 60)
    acute, chronic = latest("acute_load"), latest("chronic_load")
    ratio = acute / chronic if acute and chronic else None
    tiles.append(_tile("load", "Training load", "/health/fitness", done_min,
                       f"of {planned_min} min run" if planned_min else "min run this week",
                       f"Load ratio {ratio:.1f}" + (" · high" if ratio and ratio > 1.5 else
                                                     " · low" if ratio and ratio < 0.8 else "")
                       if ratio else (latest("training_status") or "").replace("_", " ").lower(),
                       None if ratio is None else "bad" if ratio > 1.5 else "good"
                       if 0.8 <= ratio <= 1.3 else "neutral",
                       _spark(rows, days, lambda r: r.acute_load)))

    # Activity: steps, active calories.
    steps = now.steps if now else None
    goal = _stat(now, "dailyStepGoal")
    tiles.append(_tile("activity", "Activity", "/health/day", steps, "steps",
                       f"{round(steps / goal * 100)}% of {goal:,}" if steps and goal else "",
                       None, _spark(rows, days, lambda r: r.steps),
                       [{"label": "Active", "value": _stat(now, "activeKilocalories"),
                         "unit": "kcal"}]))

    # Metabolism: total burn and resting (BMR).
    total = _stat(now, "totalKilocalories")
    tiles.append(_tile("metabolism", "Metabolism", "/health/day/trends", total, "kcal",
                       "Burned so far today", None,
                       _spark(rows, days, lambda r: _stat(r, "totalKilocalories")),
                       [{"label": "Resting", "value": _stat(now, "bmrKilocalories"),
                         "unit": "kcal"}]))

    # Vitals: overnight SpO2 and breathing rate.
    spo2 = latest("sleep_spo2_avg") or latest("spo2_avg")
    tiles.append(_tile("vitals", "Vitals", "/health/sleep",
                       round(spo2, 1) if spo2 else None, "% SpO₂", "Overnight",
                       None if not spo2 else "neutral" if spo2 < 94 else "good",
                       _spark(rows, days, lambda r: r.sleep_spo2_avg or r.spo2_avg),
                       [{"label": "Breathing", "value": latest("respiration_sleep_avg"),
                         "unit": "br/min"}]))

    # Stress.
    stress = latest("stress_avg")
    tiles.append(_tile("stress", "Stress", "/health/day/trends", stress, "/100 avg",
                       "Garmin, all day",
                       None if stress is None else "good" if stress <= 25 else "bad"
                       if stress >= 50 else "neutral",
                       _spark(rows, days, lambda r: r.stress_avg)))

    # Weight (Garmin scale + his own weigh-ins).
    weights = _weights(athlete, today - dt.timedelta(days=30))
    w = weights[-1][1] if weights else athlete.weight_kg
    sub = ""
    if len(weights) >= 2:
        d = weights[-1][1] - weights[0][1]
        sub = ("Steady over 30 days" if abs(d) < 0.1 else
               f"{'+' if d > 0 else '−'}{abs(d):.1f} kg in 30 days")
    tiles.append(_tile("weight", "Weight", "/health/body", round(w, 1) if w else None, "kg",
                       sub or "Tap to weigh in", None,
                       [round(v, 1) for _, v in weights[-DAYS:]] or None))

    # Food and water today.
    kcal = round(sum(Meal.objects.filter(athlete=athlete, local_date=today)
                     .values_list("kcal", flat=True)))
    try:
        target = targets_for(athlete, today).kcal
    except Exception:  # noqa: BLE001 — a tile never breaks the page
        target = None
    tiles.append(_tile("food", "Food", "/diet", kcal if kcal else None, "kcal",
                       f"of {target:,} today" if target else "Log a meal",
                       None))
    ml = sum(WaterLog.objects.filter(athlete=athlete, local_date=today)
             .values_list("ml", flat=True))
    try:
        water_goal = water_target(athlete, today)[0]
    except Exception:  # noqa: BLE001
        water_goal = None
    tiles.append(_tile("water", "Water", "/diet", round(ml / 1000, 1) if ml else 0, "L",
                       f"of {water_goal / 1000:.1f} L" if water_goal else "",
                       "good" if water_goal and ml >= water_goal else None))

    # Habits logged today.
    logged = list(HabitLog.objects.filter(athlete=athlete, local_date=today)
                  .values_list("kind", flat=True))
    tiles.append(_tile("habits", "Habits", "/health/habits", len(set(logged)), "logged",
                       ", ".join(sorted({k.replace('_', ' ') for k in logged}))[:60] if logged
                       else "Caffeine, late meal, alcohol…"))
    return tiles


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def today_tiles(request):
    return Response({"tiles": build_tiles(request.user.athlete)})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def run_progress_view(request):
    return Response(progress(_run_rows(request.user.athlete)))
