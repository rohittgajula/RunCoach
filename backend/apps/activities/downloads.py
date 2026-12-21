"""Downloads for analysing runs outside the app (on the phone, in a chat with an AI,
or with a coach).

GET /activities/<id>/download/?as=md|csv|fit   one run
GET /running-context/?as=md|csv|seconds               everything since the first run

* md  — readable on a phone and pasteable into any AI chat: the numbers AND what
        they mean (the glossary travels with the file).
* csv — one row per second (one run) or one row per activity (history).
* fit — the original Garmin file, for any other running app.

No GPS coordinates in md/csv: a file gets forwarded, and the start of a run is
usually home. The FIT is the athlete's own original file and carries them.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import os
from collections import defaultdict

from django.http import FileResponse, HttpResponse
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import Activity, Route

ZONE_KEYS = ("Z1", "Z2", "Z3", "Z4", "Z5")


# --- formatting ------------------------------------------------------------------------

def mmss(seconds) -> str:
    if seconds is None:
        return "–"
    s = int(round(seconds))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def pace(s_per_km) -> str:
    if not s_per_km or s_per_km <= 0 or s_per_km > 3600:
        return "–"
    return f"{mmss(s_per_km)}/km"


def km(metres) -> str:
    return f"{(metres or 0) / 1000:.2f} km"


def num(v, digits=0) -> str:
    if v is None:
        return "–"
    return f"{v:.{digits}f}" if digits else str(int(round(v)))


def beats_per_km(hr, pace_s) -> int | None:
    if not hr or not pace_s:
        return None
    return round(hr * pace_s / 60)


def table(header: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def step_shape(steps: list[dict]) -> dict:
    run = [int(s.get("duration_s") or 0) for s in steps or [] if s.get("intensity") != "walk"]
    return {"total_s": sum(int(s.get("duration_s") or 0) for s in steps or []),
            "run_s": sum(run), "longest_s": max(run, default=0), "blocks": len(run)}


def steps_text(steps: list[dict]) -> str:
    parts = []
    for s in steps or []:
        kind = "walk" if s.get("intensity") == "walk" else "run"
        label = {"warmup": "warm-up walk", "cooldown": "cool-down walk"}.get(s.get("kind"), kind)
        parts.append(f"{label} {mmss(s.get('duration_s'))}")
    return " → ".join(parts)


def _zones(athlete) -> list:
    try:
        z = athlete.zones()
    except Exception:  # noqa: BLE001
        return []
    return list(z.zones) if z else []


def zone_lines(athlete) -> str:
    rows = [[z.name, f"{z.low}–{z.high} bpm", z.label] for z in _zones(athlete)]
    return table(["Zone", "Heart rate", "Meaning"], rows) if rows else "(zones not set)"


def _metrics(activity):
    return getattr(activity, "metrics", None)


def _wellness(athlete, dates):
    from apps.ingest.models import DailyMetrics

    return {d.metric_date: d for d in DailyMetrics.objects.filter(athlete=athlete,
                                                                  metric_date__in=dates)}


def _workout(activity):
    return activity.planned_workouts.select_related("route").first()


def _local(athlete, when: dt.datetime) -> dt.datetime:
    try:
        from zoneinfo import ZoneInfo
        return when.astimezone(ZoneInfo(athlete.timezone or "UTC"))
    except Exception:  # noqa: BLE001
        return when


GLOSSARY = """## How to read these numbers

- **Run/walk blocks**: the app splits every run into running, walking and stopped
  parts from the per-second data (pace + cadence), so "running time" and "running HR"
  are only the running parts — the walks don't blur them.
- **Longest unbroken**: the longest stretch of running without a walk. The main
  measure of progress toward running 5 km without stopping.
- **Beats per km** = running HR × running pace (min/km): heartbeats spent per km of
  running. Lower = the same running costs the heart less = fitter. Compare runs with
  the same structure (walk breaks vs walk breaks); one long unbroken block always
  costs more (heart rate drifts up the longer you go without a break).
- **Z3+ minutes**: time above the easy zones. Easy days should be mostly Z1–Z2.
- **Plan**: easy only right now (no intervals); the watch buzzes above the HR top.
"""


# --- one run --------------------------------------------------------------------------------

def run_markdown(activity: Activity) -> str:
    athlete = activity.athlete
    m = _metrics(activity)
    start = _local(athlete, activity.started_at)
    tiz = (m.time_in_zone or {}) if m else {}
    z3 = sum(tiz.get(k, 0) for k in ("Z3", "Z4", "Z5"))
    lines = [f"# {activity.sport.title()} — {start:%a %d %b %Y, %H:%M}", ""]

    rows = [
        ["Total time", mmss(activity.total_timer_s)],
        ["Distance (watch)", km(activity.total_distance_m)],
        ["Average / max HR (whole session)", f"{num(activity.avg_hr)} / {num(activity.max_hr)}"],
    ]
    if m and m.run_duration_s:
        rows += [
            ["Running time", f"{mmss(m.run_duration_s)} ({km(m.run_distance_m)})"],
            ["Walking time", f"{mmss(m.walk_duration_s)} ({km(m.walk_distance_m)})"],
            ["Run blocks / longest unbroken", f"{m.run_block_count} / {mmss(m.longest_run_s)}"],
            ["Running HR (avg)", num(m.avg_run_hr)],
            ["Running pace / walking pace", f"{pace(m.run_pace_s_per_km)} / {pace(m.walk_pace_s_per_km)}"],
            ["Beats per km (running)", num(beats_per_km(m.avg_run_hr, m.run_pace_s_per_km))],
            ["Cadence while running", f"{num(m.avg_run_cadence_spm)} spm"],
            ["HR drift", f"{num(m.hr_drift_percent, 1)} %" if m.hr_drift_percent is not None else "–"],
        ]
    if tiz:
        rows.append(["Time in zones (min)", ", ".join(
            f"{k} {tiz.get(k, 0) / 60:.1f}" for k in ZONE_KEYS) + f" · Z3+ {z3 / 60:.1f}"])
    if activity.total_ascent_m is not None:
        rows.append(["Climb", f"{num(activity.total_ascent_m)} m"])
    lines += [table(["", ""], rows), ""]

    w = _workout(activity)
    if w:
        shape = step_shape(w.steps)
        lines += ["## The plan for this session", "",
                  f"**{w.title}** — {mmss(shape['total_s'])} total, {mmss(shape['run_s'])} "
                  f"running, longest block {mmss(shape['longest_s'])}.", "",
                  f"Steps: {steps_text(w.steps)}", ""]
        if w.route_id:
            lines.append(f"Route: {w.route.name} × {w.route_laps} ({km(w.route.lap_m * w.route_laps)}).")
        mode = {"hr": "by heart rate", "time": "by time"}.get(w.run_mode, "by time (default)")
        lines.append(f"Run/walk: {mode}. "
                     + ("Marked 'ran it my own way' (not scored against the plan)." if w.free_run else ""))
        lines.append("")

    segs = list(activity.segments.order_by("index"))
    if segs:
        rows = [[i + 1, s.kind, mmss(s.start_offset_s), mmss(s.duration_s), km(s.distance_m),
                 pace(s.avg_pace_s_per_km), num(s.hr_avg), num(s.hr_max), num(s.avg_cadence_spm)]
                for i, s in enumerate(segs)]
        lines += ["## Blocks", "", table(["#", "Kind", "Starts", "Time", "Distance", "Pace",
                                          "HR avg", "HR max", "Cadence"], rows), ""]

    records = list(activity.records.order_by("offset_s").values_list(
        "offset_s", "heart_rate", "speed_mps", "cadence_spm", "altitude_m"))
    if records:
        def kind_at(t):
            for s in segs:
                if s.start_offset_s <= t < s.start_offset_s + s.duration_s:
                    return s.kind
            return ""
        by_min = defaultdict(list)
        for r in records:
            by_min[int(r[0] // 60)].append(r)
        rows = []
        for minute in sorted(by_min):
            rs = by_min[minute]
            hrs = [r[1] for r in rs if r[1]]
            spd = [r[2] for r in rs if r[2]]
            cad = [r[3] for r in rs if r[3]]
            alt = [r[4] for r in rs if r[4] is not None]
            mean_spd = sum(spd) / len(spd) if spd else 0
            rows.append([minute + 1, kind_at(minute * 60 + 30),
                         num(sum(hrs) / len(hrs)) if hrs else "–",
                         pace(1000 / mean_spd) if mean_spd > 0.3 else "–",
                         num(sum(cad) / len(cad)) if cad else "–",
                         num(alt[0]) if alt else "–"])
        lines += ["## Minute by minute", "",
                  table(["Min", "Doing", "HR", "Pace", "Cadence", "Altitude m"], rows), ""]

    well = _wellness(athlete, [activity.local_date]).get(activity.local_date)
    if well:
        lines += ["## Recovery that morning", "", table(["", ""], [
            ["Sleep", f"{(well.sleep_seconds or 0) / 3600:.1f} h (score {num(well.sleep_score)})"],
            ["HRV overnight", f"{num(well.hrv_overnight_avg)} ({well.hrv_status or '–'})"],
            ["Resting HR", num(well.resting_hr)],
            ["Training readiness", num(well.training_readiness)],
            ["Body battery high / stress", f"{num(well.body_battery_high)} / {num(well.stress_avg)}"],
        ]), ""]

    lines += ["## Heart-rate zones", "", zone_lines(athlete), "", GLOSSARY,
              f"_Exported from RunCoach on {athlete.local_today:%d %b %Y}._"]
    return "\n".join(lines) + "\n"


SECOND_FIELDS = ("offset_s", "distance_m", "heart_rate", "speed_mps", "cadence_spm",
                 "altitude_m", "stride_length_m", "vertical_oscillation_mm", "ground_contact_ms",
                 "power_w", "respiration_rate", "temperature_c")
SECOND_HEADER = ["seconds", "clock_time", "distance_m", "doing", "heart_rate", "pace_s_per_km",
                 "speed_mps", "cadence_spm", "altitude_m", "stride_length_m",
                 "vertical_oscillation_mm", "ground_contact_ms", "power_w",
                 "respiration_rate", "temperature_c"]


def _r(v, digits=1):
    return "" if v is None else round(v, digits)


def second_rows(activity: Activity):
    """Every recorded second: what it was (run / walk / stop) and every sensor value."""
    segs = list(activity.segments.order_by("index").values_list(
        "start_offset_s", "duration_s", "kind"))
    start = _local(activity.athlete, activity.started_at)
    i = 0
    for r in activity.records.order_by("offset_s").values_list(*SECOND_FIELDS).iterator(2000):
        t = r[0]
        while i < len(segs) and t >= segs[i][0] + segs[i][1]:
            i += 1
        kind = segs[i][2] if i < len(segs) and segs[i][0] <= t else ""
        spd = r[3]
        yield [round(t, 1), f"{start + dt.timedelta(seconds=t):%H:%M:%S}", _r(r[1]), kind,
               r[2] or "", round(1000 / spd) if spd and spd > 0.3 else "", _r(spd, 2),
               r[4] or "", _r(r[5]), _r(r[6], 2), _r(r[7]), _r(r[8]), _r(r[9], 0),
               _r(r[10]), _r(r[11])]


def run_csv(activity: Activity) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(SECOND_HEADER)
    w.writerows(second_rows(activity))
    return buf.getvalue()


def all_seconds_csv(athlete, runs_only: bool = True) -> str:
    """Every second of every run in one file: date + activity id in front of each row."""
    qs = Activity.objects.filter(athlete=athlete).select_related("athlete").order_by("started_at")
    if runs_only:
        qs = qs.filter(sport__icontains="run")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date", "activity_id", "type"] + SECOND_HEADER)
    for a in qs:
        lead = [a.local_date.isoformat(), a.pk, a.sport]
        w.writerows(lead + row for row in second_rows(a))
    return buf.getvalue()


# --- everything since the start -----------------------------------------------------------

def _run_row(a: Activity) -> dict:
    m = _metrics(a)
    tiz = (m.time_in_zone or {}) if m else {}
    w = _workout(a)
    return {
        "date": a.local_date, "sport": a.sport, "id": a.pk,
        "session": (w.title if w else "Extra (not in plan)") if "run" in a.sport else "",
        "planned_run_s": step_shape(w.steps)["run_s"] if w else None,
        "planned_longest_s": step_shape(w.steps)["longest_s"] if w else None,
        "own_way": bool(w and w.free_run),
        "total_s": a.total_timer_s, "distance_m": a.total_distance_m,
        "run_s": m.run_duration_s if m else None, "walk_s": m.walk_duration_s if m else None,
        "blocks": m.run_block_count if m else None,
        "longest_s": m.longest_run_s if m else None,
        "run_hr": m.avg_run_hr if m else None, "avg_hr": a.avg_hr, "max_hr": a.max_hr,
        "run_pace": m.run_pace_s_per_km if m else None,
        "bpk": beats_per_km(m.avg_run_hr, m.run_pace_s_per_km) if m else None,
        "z3_s": sum(tiz.get(k, 0) for k in ("Z3", "Z4", "Z5")) if tiz else None,
        "cadence": m.avg_run_cadence_spm if m else None,
        "route": f"{w.route.name}" if w and w.route_id else "",
    }


def context_markdown(athlete) -> str:
    from apps.planning.models import PlannedWorkout, TrainingPlan

    today = athlete.local_today
    acts = list(Activity.objects.filter(athlete=athlete).select_related("metrics")
                .prefetch_related("planned_workouts__route").order_by("started_at"))
    runs = [_run_row(a) for a in acts if "run" in a.sport]
    others = [a for a in acts if "run" not in a.sport]
    first = acts[0].local_date if acts else today

    lines = [f"# Running context — {athlete.display_name}", "",
             f"Everything since the first recorded activity ({first:%d %b %Y}) up to "
             f"{today:%d %b %Y}. Written to be read on a phone or pasted into an AI chat "
             f"for analysis.", ""]

    about = [["Age", num(athlete.age)], ["Sex", athlete.sex or "–"],
             ["Height / weight", f"{num(athlete.height_cm)} cm / {num(athlete.weight_kg, 1)} kg"],
             ["Max HR / resting HR (settings)", f"{num(athlete.max_hr)} / {num(athlete.resting_hr)}"],
             ["Easy running HR band", f"{athlete.hr_easy_min}–{athlete.hr_easy_max}"],
             ["Watch buzzes above", num(athlete.watch_alert_hr) if athlete.watch_alert_high_only else "range alerts"],
             ["Run by heart rate (default)", f"{'on' if athlete.run_by_hr else 'off'}; walk until HR ≤ {athlete.hr_walk_resume}"]]
    lines += ["## About the runner", "", table(["", ""], about), "",
              "### Heart-rate zones", "", zone_lines(athlete), ""]

    plan = TrainingPlan.objects.filter(athlete=athlete, status="active").first()
    if plan:
        lines += ["## Current plan", "", f"**{plan.name}**", ""]
        if plan.goal:
            lines += [f"Goal: {plan.goal}", ""]
        phases = list(plan.phases.order_by("order"))
        if phases:
            lines += [table(["Phase", "From", "To", "What it's for"],
                            [[p.name, f"{p.start:%d %b}", f"{p.end:%d %b}",
                              (p.description or "").replace("\n", " ")[:160]] for p in phases]), ""]
        done = PlannedWorkout.objects.filter(athlete=athlete, plan=plan, date__lt=today)
        counts = defaultdict(int)
        for st in done.values_list("status", flat=True):
            counts[st] += 1
        lines += [f"Past sessions in this plan: {counts['completed']} done, "
                  f"{counts['skipped']} skipped, {counts['planned']} missed.", ""]
        upcoming = PlannedWorkout.objects.filter(athlete=athlete, plan=plan, date__gte=today,
                                                 status="planned").order_by("date")
        rows = []
        for w in upcoming:
            sh = step_shape(w.steps)
            rows.append([f"{w.date:%a %d %b}", w.title, mmss(sh["total_s"]), mmss(sh["run_s"]),
                         mmss(sh["longest_s"]), steps_text(w.steps)])
        if rows:
            lines += ["### Upcoming sessions", "", table(
                ["Date", "Session", "Total", "Running", "Longest block", "Steps"], rows), ""]

    if runs:
        rows = [[f"{r['date']:%d %b %y}", r["session"] + (" (own way)" if r["own_way"] else ""),
                 mmss(r["total_s"]), km(r["distance_m"]), mmss(r["run_s"]),
                 mmss(r["planned_run_s"]) if r["planned_run_s"] else "–",
                 mmss(r["longest_s"]), mmss(r["planned_longest_s"]) if r["planned_longest_s"] else "–",
                 num(r["blocks"]), num(r["run_hr"]), num(r["max_hr"]), pace(r["run_pace"]),
                 num(r["bpk"]), f"{r['z3_s'] / 60:.1f}" if r["z3_s"] is not None else "–",
                 num(r["cadence"]), r["route"]]
                for r in runs]
        lines += ["## Every run", "", table(
            ["Date", "Session", "Time", "Distance", "Running", "Planned running", "Longest",
             "Planned longest", "Blocks", "Run HR", "Max HR", "Run pace", "Beats/km",
             "Z3+ min", "Cadence", "Route"], rows), ""]

    if acts:
        dates = sorted({a.local_date for a in acts})
        well = _wellness(athlete, [first + dt.timedelta(days=i)
                                   for i in range((today - first).days + 1)])
        weeks = defaultdict(lambda: {"runs": 0, "run_s": 0.0, "km": 0.0, "longest": 0.0,
                                     "hr": [], "other_min": 0.0})
        for r in runs:
            wk = weeks[r["date"] - dt.timedelta(days=r["date"].weekday())]
            wk["runs"] += 1
            wk["run_s"] += r["run_s"] or 0
            wk["km"] += (r["distance_m"] or 0) / 1000
            wk["longest"] = max(wk["longest"], r["longest_s"] or 0)
            if r["run_hr"]:
                wk["hr"].append(r["run_hr"])
        for a in others:
            weeks[a.local_date - dt.timedelta(days=a.local_date.weekday())]["other_min"] += (a.total_timer_s or 0) / 60
        rows = []
        for start in sorted(weeks):
            wk = weeks[start]
            days = [well.get(start + dt.timedelta(days=i)) for i in range(7)]
            sleep = [d.sleep_seconds / 3600 for d in days if d and d.sleep_seconds]
            rhr = [d.resting_hr for d in days if d and d.resting_hr]
            hrv = [d.hrv_overnight_avg for d in days if d and d.hrv_overnight_avg]
            avg = lambda v, n=0: num(sum(v) / len(v), n) if v else "–"  # noqa: E731
            rows.append([f"{start:%d %b %y}", wk["runs"], mmss(wk["run_s"]), f"{wk['km']:.1f}",
                         mmss(wk["longest"]), avg(wk["hr"]), f"{wk['other_min']:.0f}",
                         avg(sleep, 1), avg(rhr), avg(hrv)])
        lines += ["## Week by week", "", table(
            ["Week of", "Runs", "Running time", "km", "Longest block", "Run HR",
             "Other activity min", "Sleep h", "Resting HR", "HRV"], rows), ""]
        del dates

    if others:
        rows = [[f"{a.local_date:%d %b %y}", a.sport, mmss(a.total_timer_s), km(a.total_distance_m),
                 num(a.avg_hr), num(a.max_hr)] for a in others]
        lines += ["## Other activities (walks, cycling, gym)", "",
                  table(["Date", "Type", "Time", "Distance", "Avg HR", "Max HR"], rows), ""]

    recent = _wellness(athlete, [today - dt.timedelta(days=i) for i in range(14)])
    if recent:
        rows = [[f"{d:%a %d %b}", f"{(w.sleep_seconds or 0) / 3600:.1f}", num(w.sleep_score),
                 num(w.hrv_overnight_avg), num(w.resting_hr), num(w.training_readiness),
                 num(w.body_battery_high), num(w.stress_avg), num(w.steps)]
                for d, w in sorted(recent.items())]
        lines += ["## Recovery, last 14 days", "", table(
            ["Day", "Sleep h", "Sleep score", "HRV", "Resting HR", "Readiness",
             "Body battery", "Stress", "Steps"], rows), ""]

    routes = list(Route.objects.filter(athlete=athlete))
    if routes:
        lines += ["## Saved routes", "", table(["Route", "One lap"],
                                               [[r.name, km(r.lap_m)] for r in routes]), ""]

    lines += [GLOSSARY, f"_Exported from RunCoach on {today:%d %b %Y}._"]
    return "\n".join(lines) + "\n"


def context_csv(athlete) -> str:
    acts = (Activity.objects.filter(athlete=athlete).select_related("metrics")
            .prefetch_related("planned_workouts__route").order_by("started_at"))
    keys = ["date", "sport", "session", "own_way", "total_s", "distance_m", "run_s", "walk_s",
            "planned_run_s", "blocks", "longest_s", "planned_longest_s", "run_hr", "avg_hr",
            "max_hr", "run_pace", "bpk", "z3_s", "cadence", "route"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date", "type", "plan_session", "ran_own_way", "total_s", "distance_m",
                "running_s", "walking_s", "planned_running_s", "run_blocks", "longest_unbroken_s",
                "planned_longest_s", "running_hr", "avg_hr", "max_hr", "running_pace_s_per_km",
                "beats_per_km", "z3_plus_s", "running_cadence", "route"])
    for a in acts:
        r = _run_row(a)
        w.writerow(["" if r[k] is None else (round(r[k], 1) if isinstance(r[k], float) else r[k])
                    for k in keys])
    return buf.getvalue()


# --- views -----------------------------------------------------------------------------------

def _attachment(body: str, name: str, content_type: str) -> HttpResponse:
    resp = HttpResponse(body, content_type=f"{content_type}; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{name}"'
    resp["Cache-Control"] = "no-store"
    return resp


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def activity_download(request, pk: int):
    athlete = request.user.athlete
    activity = (Activity.objects.filter(athlete=athlete, pk=pk)
                .select_related("metrics", "raw_file").first())
    if activity is None:
        return Response({"detail": "Not found."}, status=404)
    fmt = request.query_params.get("as", "md")
    stem = f"{activity.sport}-{activity.local_date:%Y-%m-%d}-{activity.pk}"
    if fmt == "md":
        return _attachment(run_markdown(activity), f"{stem}.md", "text/markdown")
    if fmt == "csv":
        return _attachment(run_csv(activity), f"{stem}.csv", "text/csv")
    if fmt == "fit":
        raw = activity.raw_file
        if raw is None or not raw.file or not os.path.exists(raw.file.path):
            return Response({"detail": "The original Garmin file isn't stored for this one."},
                            status=404)
        resp = FileResponse(open(raw.file.path, "rb"), as_attachment=True,
                            filename=f"{stem}.fit", content_type="application/vnd.ant.fit")
        resp["Cache-Control"] = "no-store"
        return resp
    return Response({"detail": "as= is md, csv or fit."}, status=400)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def running_context(request):
    athlete = request.user.athlete
    fmt = request.query_params.get("as", "md")
    stamp = f"{athlete.local_today:%Y-%m-%d}"
    if fmt == "md":
        return _attachment(context_markdown(athlete), f"running-context-{stamp}.md", "text/markdown")
    if fmt == "csv":
        return _attachment(context_csv(athlete), f"all-activities-{stamp}.csv", "text/csv")
    if fmt == "seconds":
        return _attachment(all_seconds_csv(athlete), f"every-second-all-runs-{stamp}.csv", "text/csv")
    return Response({"detail": "as= is md, csv or seconds."}, status=400)
