"""Routes: save a loop, fit the day's session to it, compare runs on it.

Rohit picks his loop on the morning of the run, and the plan was 20 min while the
loop takes 25. The extra time is split between running and walking, the running
part capped at 20% of the planned running; a shorter loop only takes walking off.
"""

from __future__ import annotations

import datetime as dt
import math

import pytest

from analysis import routes as rr
from apps.activities.models import ActivityRecord, Route
from apps.planning.models import PlannedWorkout
from tests.r6_helpers import make_activity
from tests.r7_helpers import make_workout, tomorrow

CENTRE = (18.59, 73.74)
RUN_PACE, WALK_PACE = 660.0, 840.0


def loop_points(lap_m: float, laps: float = 1.0, start=CENTRE, every_m: float = 10.0):
    """A circular loop of `lap_m`, run `laps` times, starting on its edge."""
    radius = lap_m / (2 * math.pi)
    deg = radius / 111_000
    pts, dist = [], 0.0
    while dist <= lap_m * laps:
        angle = 2 * math.pi * (dist / lap_m)
        pts.append((start[0] + deg - deg * math.cos(angle),
                    start[1] + deg * math.sin(angle) / math.cos(math.radians(start[0])),
                    dist))
        dist += every_m
    return pts


def steps(*runs, warm=300, cool=300, walk=120):
    out = [{"kind": "warmup", "duration_s": warm, "intensity": "walk"}]
    for i, s in enumerate(runs):
        if i:
            out.append({"kind": "walk", "duration_s": walk, "intensity": "walk"})
        out.append({"kind": "run", "duration_s": s, "intensity": "easy"})
    out.append({"kind": "cooldown", "duration_s": cool, "intensity": "walk"})
    return out


def run_s(st):
    return sum(s["duration_s"] for s in st if s["intensity"] != "walk")


# --- pure: tracks ----------------------------------------------------------------------

def test_one_lap_of_a_loop():
    t = rr.read_track(loop_points(2200))
    assert t.is_loop and abs(t.lap_m - 2200) < 30 and t.laps == 1.0


def test_a_repeated_loop_reads_as_laps():
    t = rr.read_track(loop_points(2200, laps=2.5))
    assert abs(t.lap_m - 2200) < 30 and t.laps == 2.5


def test_same_route_needs_the_same_start_and_lap():
    assert rr.same_route(CENTRE, 2200, (CENTRE[0] + 0.001, CENTRE[1]), 2300)
    assert not rr.same_route(CENTRE, 2200, (CENTRE[0] + 0.01, CENTRE[1]), 2200)   # ~1.1 km off
    assert not rr.same_route(CENTRE, 2200, CENTRE, 3000)


def test_suggestions_skip_one_offs_and_saved_routes():
    a = rr.read_track(loop_points(2200))
    b = rr.read_track(loop_points(2250))
    c = rr.read_track(loop_points(3500))
    groups = rr.suggest([(1, a), (2, b), (3, c)], known=[])
    assert len(groups) == 1 and groups[0]["activity_ids"] == [1, 2]
    assert rr.suggest([(1, a), (2, b)], known=[(CENTRE, 2200)]) == []


# --- pure: fitting ----------------------------------------------------------------------

def test_a_longer_route_splits_the_extra_and_caps_the_running():
    plan = steps(150, 150, 150, cool=300)                  # 7:30 running
    planned = rr.covered_m(plan, RUN_PACE, WALK_PACE)
    fit = rr.fit_to_route(plan, planned + 600, RUN_PACE, WALK_PACE)
    assert fit["run_added_s"] <= max(rr.MIN_RUN_ADD_S, 450 * rr.RUN_ADD_SHARE)
    assert fit["run_added_s"] > 0 and fit["walk_added_s"] > 0
    assert rr.covered_m(fit["steps"], RUN_PACE, WALK_PACE) >= planned + 600 - 30
    assert all(s["duration_s"] % 30 == 0 for s in fit["steps"])


def test_a_small_gap_is_split_evenly():
    plan = steps(600, 600, 600)                            # 30 min running: cap is 6 min
    planned = rr.covered_m(plan, RUN_PACE, WALK_PACE)
    fit = rr.fit_to_route(plan, planned + 200, RUN_PACE, WALK_PACE)
    assert abs(fit["run_added_s"] - fit["walk_added_s"]) <= 60


def test_a_shorter_route_never_takes_running_off():
    plan = steps(240, 240, 240)
    planned = rr.covered_m(plan, RUN_PACE, WALK_PACE)
    fit = rr.fit_to_route(plan, planned - 300, RUN_PACE, WALK_PACE)
    assert run_s(fit["steps"]) == run_s(plan)
    assert fit["walk_added_s"] < 0
    warm, cool = fit["steps"][0]["duration_s"], fit["steps"][-1]["duration_s"]
    assert warm >= rr.MIN_EDGE_WALK_S and cool >= rr.MIN_EDGE_WALK_S


def test_a_much_shorter_route_reports_what_is_left():
    plan = steps(240, 240, 240)
    fit = rr.fit_to_route(plan, 800, RUN_PACE, WALK_PACE)
    assert fit["short_m"] > 0


def test_laps_default_to_the_closest_count():
    plan = steps(150, 150, 150)
    planned = rr.covered_m(plan, RUN_PACE, WALK_PACE)
    assert rr.laps_needed(planned / 2, plan, RUN_PACE, WALK_PACE) == 2
    assert rr.laps_needed(planned * 1.5, plan, RUN_PACE, WALK_PACE) == 1
    assert rr.laps_needed(planned / 1.3, plan, RUN_PACE, WALK_PACE) == 1     # 1.3 laps: one
    assert rr.laps_needed(planned / 1.7, plan, RUN_PACE, WALK_PACE) == 2


# --- pure: comparing ----------------------------------------------------------------------

def _rr(i, day, hr, pace):
    return rr.RouteRun(activity_id=i, date=day, laps=1, total_s=1500, run_s=600,
                       run_hr=hr, run_pace_s=pace, longest_s=300, z3_share=0.1)


def test_compare_needs_four_runs_and_calls_a_real_change():
    runs = [_rr(1, "2026-11-01", 140, 660), _rr(2, "2026-11-08", 140, 660),
            _rr(3, "2026-11-15", 140, 660)]
    assert rr.compare(runs)["trend"] == "not_enough"
    runs.append(_rr(4, "2026-12-01", 126, 620))
    out = rr.compare(runs)
    assert out["runs"][0]["date"] == "2026-12-01"
    assert out["trend"] == "better" and out["change_pct"] < 0


# --- API --------------------------------------------------------------------------------

def gps_run(athlete, day, lap_m=2200, laps=1.0, start=CENTRE):
    activity = make_activity(athlete, day)
    ActivityRecord.objects.bulk_create([
        ActivityRecord(activity=activity, offset_s=i, distance_m=d, latitude=lat,
                       longitude=lon)
        for i, (lat, lon, d) in enumerate(loop_points(lap_m, laps, start, every_m=5))])
    return activity


@pytest.fixture
def loops(athlete):
    today = athlete.local_today
    return [gps_run(athlete, today - dt.timedelta(days=d)) for d in (9, 6, 3)]


def test_save_a_route_from_a_run_and_see_suggestions(api, athlete, loops):
    body = api.get("/api/routes/").json()
    assert body["routes"] == [] and body["suggestions"][0]["runs"] == 3
    made = api.post("/api/routes/", {"name": "Park loop", "activity_id": loops[-1].pk},
                    format="json")
    assert made.status_code == 201 and abs(made.json()["lap_m"] - 2200) < 40
    body = api.get("/api/routes/").json()
    assert [r["name"] for r in body["routes"]] == ["Park loop"]
    assert body["suggestions"] == []


def test_route_by_hand_and_bad_input(api, athlete):
    assert api.post("/api/routes/", {"name": "Track", "lap_km": 0.4},
                    format="json").status_code == 201
    assert api.post("/api/routes/", {"name": "", "lap_km": 2}, format="json").status_code == 400
    assert api.post("/api/routes/", {"name": "x", "lap_km": 99}, format="json").status_code == 400


def test_history_matches_runs_by_gps(api, athlete, loops):
    route = Route.objects.create(athlete=athlete, name="Park loop", lap_m=2200,
                                 start_lat=CENTRE[0], start_lon=CENTRE[1])
    gps_run(athlete, athlete.local_today - dt.timedelta(days=1),
            start=(CENTRE[0] + 0.02, CENTRE[1]))                     # elsewhere
    body = api.get(f"/api/routes/{route.pk}/history/").json()
    assert len(body["runs"]) == 3


def test_fit_preview_apply_and_clear(api, athlete):
    route = Route.objects.create(athlete=athlete, name="Park loop", lap_m=3000)
    w = make_workout(athlete, tomorrow(athlete))
    planned_run = run_s(w.steps)

    preview = api.get(f"/api/workouts/{w.pk}/route/?route={route.pk}").json()
    assert preview["laps"] == 1 and preview["after"]["duration_s"] > preview["before"]["duration_s"]

    done = api.post(f"/api/workouts/{w.pk}/route/", {"route_id": route.pk}, format="json")
    assert done.status_code == 200 and done.json()["title"].endswith("· Park loop")
    w.refresh_from_db()
    assert w.route_id == route.pk and w.pre_route
    assert planned_run < run_s(w.steps) <= planned_run * 1.2 + 60
    body = api.get(f"/api/workouts/{w.pk}/").json()
    assert body["route"]["name"] == "Park loop"

    # Another route refits from the plan, not from the last fit.
    short = Route.objects.create(athlete=athlete, name="Block", lap_m=500)
    api.post(f"/api/workouts/{w.pk}/route/", {"route_id": short.pk, "laps": 4}, format="json")
    w.refresh_from_db()
    assert w.route_laps == 4 and w.pre_route["title"] == "23m run/walk"

    assert api.delete(f"/api/workouts/{w.pk}/route/").status_code == 200
    w.refresh_from_db()
    assert w.route is None and w.pre_route is None and run_s(w.steps) == planned_run
    assert w.title == "23m run/walk"


def test_undo_my_edits_also_drops_the_route(api, athlete):
    route = Route.objects.create(athlete=athlete, name="Park loop", lap_m=3000)
    w = make_workout(athlete, tomorrow(athlete))
    api.post(f"/api/workouts/{w.pk}/route/", {"route_id": route.pk}, format="json")
    assert api.post(f"/api/workouts/{w.pk}/edit/undo/").status_code == 200
    w.refresh_from_db()
    assert w.route is None and w.pre_route is None


def test_a_past_or_done_session_cannot_take_a_route(api, athlete):
    route = Route.objects.create(athlete=athlete, name="Park loop", lap_m=3000)
    w = make_workout(athlete, athlete.local_today - dt.timedelta(days=1))
    r = api.post(f"/api/workouts/{w.pk}/route/", {"route_id": route.pk}, format="json")
    assert r.status_code == 409
    assert PlannedWorkout.objects.get(pk=w.pk).route is None


def test_routes_are_private(api, athlete, other_athlete):
    route = Route.objects.create(athlete=other_athlete, name="Theirs", lap_m=2000)
    assert api.get(f"/api/routes/{route.pk}/history/").status_code == 404
    w = make_workout(athlete, tomorrow(athlete))
    assert api.post(f"/api/workouts/{w.pk}/route/", {"route_id": route.pk},
                    format="json").status_code == 400


# --- the path: map, edit ------------------------------------------------------------------

def test_lap_path_is_one_simplified_lap():
    path = rr.lap_path(loop_points(2200, laps=2), 2200)
    assert 4 <= len(path) <= rr.PATH_POINTS
    assert abs(rr.path_length(path, closed=True) - 2200) < 150


def test_clean_path_refuses_junk():
    with pytest.raises(ValueError):
        rr.clean_path([[1, 2]])
    with pytest.raises(ValueError):
        rr.clean_path([[18.59, 73.74], [18.70, 73.74]])          # 12 km jump
    assert rr.clean_path([["18.59", 73.74], [18.591, 73.74]]) == [[18.59, 73.74], [18.591, 73.74]]


def test_saved_route_has_a_path_and_editing_rescales_the_lap(api, athlete, loops):
    made = api.post("/api/routes/", {"name": "Park loop", "activity_id": loops[-1].pk},
                    format="json").json()
    assert len(made["path"]) >= 4 and made["edited"] is False
    assert api.get("/api/routes/").json()["routes"][0]["path"] == made["path"]
    # Stretch the loop: push every point 10% further from the first one.
    p0 = made["path"][0]
    bigger = [[p0[0] + (p[0] - p0[0]) * 1.1, p0[1] + (p[1] - p0[1]) * 1.1] for p in made["path"]]
    out = api.patch(f"/api/routes/{made['id']}/", {"path": bigger}, format="json").json()
    assert out["edited"] is True
    assert 1.07 < out["lap_m"] / made["lap_m"] < 1.13
    assert api.patch(f"/api/routes/{made['id']}/", {"path": [[0, 0]]},
                     format="json").status_code == 400


def test_drawing_a_path_on_a_hand_made_route_sets_its_length(api, athlete):
    r = api.post("/api/routes/", {"name": "Track", "lap_km": 0.4}, format="json").json()
    path = [[p[0], p[1]] for p in loop_points(1000, every_m=50)]
    out = api.patch(f"/api/routes/{r['id']}/", {"path": path}, format="json").json()
    assert abs(out["lap_m"] - 1000) < 60


def test_suggestions_carry_a_path_to_show(api, athlete, loops):
    s = api.get("/api/routes/").json()["suggestions"][0]
    assert len(s["path"]) >= 4


def test_deleting_a_route_drops_its_name_from_sessions(api, athlete):
    route = Route.objects.create(athlete=athlete, name="Park loop", lap_m=3000)
    w = make_workout(athlete, tomorrow(athlete))
    api.post(f"/api/workouts/{w.pk}/route/", {"route_id": route.pk}, format="json")
    assert api.delete(f"/api/routes/{route.pk}/").status_code == 204
    w.refresh_from_db()
    assert "Park loop" not in w.title and w.route is None and w.pre_route


def test_a_short_loop_run_five_times_is_one_short_lap():
    """21 Aug 2026: a ~500 m loop run five times read as one 980 m lap."""
    t = rr.read_track(loop_points(500, laps=5))
    assert abs(t.lap_m - 500) < 25 and t.laps == 5.0


def test_passing_the_start_early_is_not_a_lap():
    """25 Nov 2026: a 2.1 km loop that passes back by its start 300 m in."""
    out_and_back = loop_points(300) + [(lat, lon, 300 + d) for lat, lon, d in loop_points(1800)]
    t = rr.read_track(out_and_back)
    assert t.lap_m > 1500


# --- what the extra distance becomes ------------------------------------------------------

def test_what_the_extra_distance_becomes():
    """27 Dec 2026: a 29 min long run (4/7/4) on two 2.4 km laps. He picks how much of
    the extra is running, and no choice may make a run block shorter than a milder one."""
    plan = steps(240, 420, 240)
    fits = {f: rr.fit_to_route(plan, 4766, 622, 770, f) for f in rr.FILLS}
    runs = {f: [s["duration_s"] for s in v["steps"] if s["intensity"] != "walk"]
            for f, v in fits.items()}
    assert runs["walk"] == [240, 420, 240]
    assert runs["bit"] == [300, 510, 270]
    assert sum(runs["longer"]) == 1440 and len(runs["longer"]) == 3
    assert runs["rounds"][:3] == runs["bit"] and len(runs["rounds"]) > 3
    assert all(a <= b for a, b in zip(runs["bit"], runs["longer"]))
    assert max(runs["rounds"]) == 510                     # more blocks, none longer
    for fit in fits.values():
        assert abs(rr.covered_m(fit["steps"], 622, 770) - 4766) < 60
        assert fit["run_added_s"] == run_s(fit["steps"]) - 900
    assert fits["longer"]["much_more_running"] and not fits["bit"]["much_more_running"]


def test_rounds_change_nothing_on_a_shorter_route():
    plan = steps(240, 420, 240)
    assert rr.fit_to_route(plan, 1900, 622, 770, "rounds") == rr.fit_to_route(plan, 1900, 622, 770)


def test_a_continuous_run_gets_short_rounds():
    plan = steps(1800)
    fit = rr.fit_to_route(plan, 7000, 622, 770, "rounds")
    added = [s for s in fit["steps"] if s["intensity"] != "walk"][1:]
    assert added and all(s["duration_s"] == rr.ROUND_RUN_MAX_S for s in added)


def test_fill_is_saved_changed_and_cleared(api, athlete):
    route = Route.objects.create(athlete=athlete, name="Loop", lap_m=2383)
    w = make_workout(athlete, tomorrow(athlete))
    original = w.steps
    url = f"/api/workouts/{w.pk}/route/"
    shown = api.get(f"{url}?route={route.pk}&laps=2&fill=longer").json()
    options = {o["fill"]: o for o in shown["options"]}
    assert list(options) == ["walk", "bit", "longer", "rounds"]
    assert options["longer"]["run_s"] == shown["after"]["run_s"] == sum(options["longer"]["runs"])
    api.post(url, {"route_id": route.pk, "laps": 2, "fill": "longer"}, format="json")
    w.refresh_from_db()
    assert run_s(w.steps) == shown["after"]["run_s"]
    assert api.get(f"/api/workouts/{w.pk}/").json()["route"]["fill"] == "longer"
    api.post(url, {"route_id": route.pk, "laps": 2, "fill": "walk"}, format="json")
    w.refresh_from_db()
    assert run_s(w.steps) < shown["after"]["run_s"]        # refitted from the plan
    assert api.get(f"{url}?route={route.pk}&fill=x").status_code == 400
    api.delete(url)
    w.refresh_from_db()
    assert [s["duration_s"] for s in w.steps] == [s["duration_s"] for s in original]
