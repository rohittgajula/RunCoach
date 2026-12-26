"""Routes (Django half). The rules are in analysis/routes.py (pure).

GET    /routes/                       saved routes + loops worth saving (suggestions)
POST   /routes/                       {name, activity_id} or {name, lap_km}
PATCH  /routes/<id>/                  {name?, path?} — path = the points after editing on the map
DELETE /routes/<id>/
GET    /routes/<id>/history/          every run on this route, compared
GET    /workouts/<id>/route/?route=&laps=&fill=   what the session becomes on that route
POST   /workouts/<id>/route/          {route_id, laps, fill} — fit the session to the route
DELETE /workouts/<id>/route/          back to the session as planned

Fitting goes through the normal workout edit (edit_service): the same validation,
the same watch re-send, and "Undo my edits" still restores the generated session.
The steps as they were before the first route was picked are kept on the workout
(`pre_route`), so another route refits from the plan and "no route" restores it.
"""

from __future__ import annotations

import datetime as dt
import logging

from django.db import transaction
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from analysis import routes as rr
from apps.activities.models import Activity, Route
from planning import edit as rules

from . import edit_service
from .models import PlannedWorkout

logger = logging.getLogger(__name__)

HISTORY_DAYS = 365
SUGGEST_DAYS = 120
MAX_ROUTES = 20
SAMPLE_EVERY = 3          # GPS points read per track: every 3rd second is plenty
FALLBACK_RUN_PACE = 660   # s/km, when there is no history yet
FALLBACK_WALK_PACE = 840


# --- tracks --------------------------------------------------------------------------

def _points(activity: Activity) -> list[tuple]:
    rows = list(activity.records.exclude(latitude=None).order_by("offset_s")
                .values_list("latitude", "longitude", "distance_m"))
    if not rows:
        return []
    sampled = rows[::SAMPLE_EVERY]
    if sampled[-1] != rows[-1]:
        sampled.append(rows[-1])
    return sampled


def _track(activity: Activity) -> rr.Track | None:
    points = _points(activity)
    return rr.read_track(points) if points else None


def _runs(athlete, days: int):
    since = athlete.local_today - dt.timedelta(days=days)
    return (Activity.objects.filter(athlete=athlete, sport__icontains="run",
                                    local_date__gte=since)
            .select_related("metrics").order_by("started_at"))


def paces(athlete) -> tuple[float, float]:
    """(run, walk) s/km this athlete actually moves at, from their history."""
    from .plan_store import practice_baseline

    try:
        base = practice_baseline(athlete, None, None)
        run, walk = base.run_pace_s_per_km, base.walk_pace_s_per_km
    except Exception:  # noqa: BLE001 — a new athlete with no history
        run = walk = None
    return float(run or FALLBACK_RUN_PACE), float(walk or FALLBACK_WALK_PACE)


# --- routes ----------------------------------------------------------------------------

def route_json(route: Route) -> dict:
    return {"id": route.pk, "name": route.name, "lap_m": round(route.lap_m),
            "from_run": route.source_activity_id is not None, "path": route.path or [],
            "edited": route.edited}


def set_path(route: Route, raw) -> Route:
    """New points from the map editor. A route from a run keeps its GPS calibration:
    the lap scales by how much the drawn path grew or shrank, because the simplified
    path is a little shorter than the GPS distance it came from."""
    path = rr.clean_path(raw)
    new_len = rr.path_length(path, closed=rr.is_closed(path))
    old = route.path or []
    old_len = rr.path_length(old, closed=rr.is_closed(old)) if len(old) >= 2 else 0
    if old_len > 0 and route.source_activity_id:
        lap_m = route.lap_m * new_len / old_len
    else:
        lap_m = new_len
    if not 200 <= lap_m <= 42_200:
        raise ValueError("A route is 0.2–42 km.")
    route.path, route.lap_m, route.edited = path, round(lap_m), True
    route.start_lat, route.start_lon = path[0]
    route.save(update_fields=["path", "lap_m", "edited", "start_lat", "start_lon"])
    return route


def suggestions(athlete) -> list[dict]:
    known = [((r.start_lat, r.start_lon), r.lap_m)
             for r in Route.objects.filter(athlete=athlete).exclude(start_lat=None)]
    points, tracks = {}, []
    for a in _runs(athlete, SUGGEST_DAYS):
        pts = _points(a)
        if (t := rr.read_track(pts) if pts else None):
            points[a.pk] = (pts, t)
            tracks.append((a.pk, t))
    dates = dict(Activity.objects.filter(pk__in=list(points))
                 .values_list("pk", "local_date"))
    out = []
    for g in rr.suggest(tracks, known):
        pts, track = points[g["latest_id"]]
        # The latest run's own lap: it is the one "Save" makes the route from.
        out.append({"lap_m": round(track.lap_m), "runs": len(g["activity_ids"]),
                    "activity_id": g["latest_id"],
                    "last_run": dates.get(g["latest_id"]),
                    "path": rr.lap_path(pts, track.lap_m)})
    return out


def create_route(athlete, name: str, activity_id=None, lap_km=None) -> Route:
    name = " ".join(str(name or "").split())[:60]
    if not name:
        raise ValueError("Give the route a name.")
    if Route.objects.filter(athlete=athlete).count() >= MAX_ROUTES:
        raise ValueError(f"You can keep up to {MAX_ROUTES} routes.")
    if activity_id:
        activity = Activity.objects.filter(athlete=athlete, pk=activity_id).first()
        if activity is None:
            raise ValueError("That run was not found.")
        pts = _points(activity)
        track = rr.read_track(pts) if pts else None
        if track is None:
            raise ValueError("That run has no GPS track to make a route from.")
        return Route.objects.create(athlete=athlete, name=name, lap_m=round(track.lap_m),
                                    start_lat=track.start[0], start_lon=track.start[1],
                                    source_activity=activity,
                                    path=rr.lap_path(pts, track.lap_m))
    try:
        lap_m = float(lap_km) * 1000
    except (TypeError, ValueError) as exc:
        raise ValueError("Give the route's length in km.") from exc
    if not 200 <= lap_m <= 42_200:
        raise ValueError("A route is 0.2–42 km.")
    return Route.objects.create(athlete=athlete, name=name, lap_m=round(lap_m))


def _route_runs(athlete, route: Route) -> list[tuple[Activity, float]]:
    """(activity, laps) of every run on this route: the ones a session picked it
    for, plus — for a route with a start point — runs whose GPS matches the loop."""
    picked = dict(PlannedWorkout.objects.filter(athlete=athlete, route=route)
                  .exclude(completed_activity=None)
                  .values_list("completed_activity_id", "route_laps"))
    out = []
    for activity in _runs(athlete, HISTORY_DAYS):
        if activity.pk in picked:
            out.append((activity, float(picked[activity.pk])))
            continue
        if route.start_lat is None:
            continue
        track = _track(activity)
        if track and rr.same_route((route.start_lat, route.start_lon), route.lap_m,
                                   track.start, track.lap_m):
            out.append((activity, track.laps))
    return out


def history(athlete, route: Route) -> dict:
    runs = []
    for activity, laps in _route_runs(athlete, route):
        m = getattr(activity, "metrics", None)
        tiz = (m.time_in_zone or {}) if m else {}
        zone_s = sum(v for k, v in tiz.items() if k.startswith("Z")) or 0
        hard = sum(tiz.get(k, 0) for k in ("Z3", "Z4", "Z5"))
        runs.append(rr.RouteRun(
            activity_id=activity.pk, date=activity.local_date.isoformat(), laps=laps,
            total_s=activity.total_timer_s or 0,
            run_s=m.run_duration_s if m else None,
            run_hr=m.avg_run_hr if m else None,
            run_pace_s=m.run_pace_s_per_km if m else None,
            longest_s=m.longest_run_s if m else None,
            z3_share=round(hard / zone_s, 2) if zone_s else None))
    return {"route": route_json(route), **rr.compare(runs)}


# --- a session on a route ----------------------------------------------------------------

def _base(workout: PlannedWorkout) -> dict:
    """The session as it was before any route: what every fit starts from."""
    if workout.pre_route:
        return workout.pre_route
    return {"steps": workout.steps or [], "title": workout.title}


def _fit(athlete, workout: PlannedWorkout, route: Route, laps: int | None,
         fill: str = "bit") -> dict:
    base = _base(workout)
    if fill not in rr.FILLS:
        raise ValueError("fill is walk, bit, longer or rounds.")
    run_pace, walk_pace = paces(athlete)
    laps = laps or rr.laps_needed(route.lap_m, base["steps"], run_pace, walk_pace)
    if not 1 <= laps <= 10:
        raise ValueError("Laps must be 1–10.")
    fit = rr.fit_to_route(base["steps"], route.lap_m * laps, run_pace, walk_pace, fill)
    steps = [{**s, "label": rules.label_for(s.get("kind"), s.get("intensity"),
                                            s["duration_s"], s.get("note"))}
             for s in fit["steps"]]
    return {**fit, "steps": steps, "laps": laps, "base": base, "fill": fill}


def _option(athlete, workout: PlannedWorkout, route: Route, laps: int, fill: str) -> dict:
    """One way to use the extra distance, in the numbers he picks by."""
    steps = _fit(athlete, workout, route, laps, fill)["steps"]
    runs = [s["duration_s"] for s in steps if s.get("intensity") != "walk"]
    total = sum(s["duration_s"] for s in steps)
    return {"fill": fill, "total_s": total, "run_s": sum(runs),
            "walk_s": total - sum(runs), "runs": runs}


def preview(athlete, workout: PlannedWorkout, route: Route, laps: int | None,
            fill: str = "bit") -> dict:
    fit = _fit(athlete, workout, route, laps, fill)
    before, after = fit["base"]["steps"], fit["steps"]
    return {"route": route_json(route), "laps": fit["laps"],
            "route_m": fit["route_m"], "planned_m": fit["planned_m"],
            "before": edit_service.brief(fit["base"]["title"], before),
            "after": edit_service.brief(fit["base"]["title"], after),
            "run_added_s": fit["run_added_s"], "walk_added_s": fit["walk_added_s"],
            "short_m": fit["short_m"], "too_long": fit["too_long"],
            "fill": fill, "much_more_running": fit["much_more_running"],
            "options": [_option(athlete, workout, route, fit["laps"], f) for f in rr.FILLS],
            "steps": rules.edit_items(after)}


def _title(base_title: str, total_s: int, route: Route | None) -> str:
    title = rules.retitle(base_title, total_s)
    return f"{title} · {route.name}"[:120] if route else title[:120]


def apply(athlete, workout_id: int, route: Route, laps: int | None,
          fill: str = "bit") -> dict:
    with transaction.atomic():
        workout = PlannedWorkout.objects.select_for_update().get(athlete=athlete,
                                                                 pk=workout_id)
        reason = edit_service.editable_reason(workout)
        if reason:
            raise edit_service.NotEditable(edit_service.NOT_EDITABLE_TEXT[reason])
        fit = _fit(athlete, workout, route, laps, fill)
        base = fit["base"]
        workout.pre_route = {**base, "fill": fill}
        workout.save(update_fields=["pre_route"])
    outcome = edit_service.edit_workout(athlete, workout.pk,
                                        {"steps": rules.edit_items(fit["steps"])}, via="app")
    workout.refresh_from_db()
    workout.route, workout.route_laps = route, fit["laps"]
    workout.title = _title(base["title"], workout.duration_s, route)
    workout.save(update_fields=["route", "route_laps", "title"])
    watch = outcome.watch
    if workout.garmin_workout_id:            # the watch shows the route in the name too
        watch = {"was_on_watch": True, **edit_service.push_now(athlete, [workout.pk])
                 .get(workout.pk, {})}
    logger.info("athlete %s put workout %s on route %s x%s", athlete.pk, workout.pk,
                route.pk, fit["laps"])
    return {"workout_id": workout.pk, "title": workout.title,
            "duration_s": workout.duration_s, "laps": fit["laps"], "watch": watch}


def clear(athlete, workout_id: int) -> dict:
    workout = PlannedWorkout.objects.get(athlete=athlete, pk=workout_id)
    if not workout.pre_route:
        return {"workout_id": workout.pk, "title": workout.title, "watch": {}}
    reason = edit_service.editable_reason(workout)
    if reason:
        raise edit_service.NotEditable(edit_service.NOT_EDITABLE_TEXT[reason])
    base = workout.pre_route
    outcome = edit_service.edit_workout(athlete, workout.pk,
                                        {"steps": rules.edit_items(base["steps"])}, via="app")
    workout.refresh_from_db()
    workout.route, workout.route_laps, workout.pre_route = None, 1, None
    workout.title = base["title"][:120]
    workout.save(update_fields=["route", "route_laps", "pre_route", "title"])
    watch = outcome.watch
    if workout.garmin_workout_id:
        watch = {"was_on_watch": True, **edit_service.push_now(athlete, [workout.pk])
                 .get(workout.pk, {})}
    return {"workout_id": workout.pk, "title": workout.title, "watch": watch}


# --- views -----------------------------------------------------------------------------------

def _int(value) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def routes(request):
    athlete = request.user.athlete
    if request.method == "GET":
        return Response({"routes": [route_json(r) for r in
                                    Route.objects.filter(athlete=athlete)],
                         "suggestions": suggestions(athlete)})
    data = request.data if isinstance(request.data, dict) else {}
    try:
        route = create_route(athlete, data.get("name"), _int(data.get("activity_id")),
                             data.get("lap_km"))
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(route_json(route), status=201)


@api_view(["PATCH", "DELETE"])
@permission_classes([IsAuthenticated])
def route_detail(request, pk: int):
    route = Route.objects.filter(athlete=request.user.athlete, pk=pk).first()
    if route is None:
        return Response({"detail": "Not found."}, status=404)
    if request.method == "DELETE":
        # Sessions on it keep their fitted times; only the name leaves their titles.
        suffix = f" · {route.name}"
        for w in PlannedWorkout.objects.filter(athlete=request.user.athlete, route=route):
            if w.title.endswith(suffix):
                w.title = w.title[: -len(suffix)]
                w.save(update_fields=["title"])
        route.delete()
        return Response(status=204)
    data = request.data if isinstance(request.data, dict) else {}
    if "path" in data:
        try:
            set_path(route, data["path"])
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
    if "name" in data:
        name = " ".join(str(data.get("name") or "").split())[:60]
        if not name:
            return Response({"detail": "Give the route a name."}, status=400)
        route.name = name
        route.save(update_fields=["name"])
    return Response(route_json(route))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def route_history(request, pk: int):
    route = Route.objects.filter(athlete=request.user.athlete, pk=pk).first()
    if route is None:
        return Response({"detail": "Not found."}, status=404)
    return Response(history(request.user.athlete, route))


@api_view(["GET", "POST", "DELETE"])
@permission_classes([IsAuthenticated])
def workout_route(request, pk: int):
    athlete = request.user.athlete
    workout = PlannedWorkout.objects.filter(athlete=athlete, pk=pk).first()
    if workout is None:
        return Response({"detail": "Not found."}, status=404)
    try:
        if request.method == "DELETE":
            return Response(clear(athlete, pk))
        source = request.query_params if request.method == "GET" else (request.data or {})
        route = Route.objects.filter(athlete=athlete,
                                     pk=_int(source.get("route") or source.get("route_id"))
                                     ).first()
        if route is None:
            return Response({"detail": "Pick one of your routes."}, status=400)
        laps = _int(source.get("laps"))
        fill = str(source.get("fill") or "bit")
        if request.method == "GET":
            return Response(preview(athlete, workout, route, laps, fill))
        return Response(apply(athlete, pk, route, laps, fill))
    except edit_service.NotEditable as exc:
        return Response({"detail": str(exc)}, status=409)
    except (ValueError, rules.EditError) as exc:
        return Response({"detail": str(exc)}, status=400)
