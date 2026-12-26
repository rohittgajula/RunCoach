"""Routes: the loops an athlete actually runs, and what a session becomes on one.

Pure — no Django.

Rohit picks his route on the morning of the run, and the loop rarely matches the
session to the minute: "the plan was 20 min but the route takes 25". Three things
live here:

- **Reading a track.** Where it started, how far one lap is (a long day repeats the
  same loop), and whether two runs were on the same loop.
- **Fitting a session to a route.** The planned running stays the plan's; the gap
  is split between a little more running and more walking, with the running increase
  capped so a long route never turns into a jump in load.
- **Comparing runs on one route.** Same distance, same turns, same hills: the
  fairest comparison there is, and the one an independent coach asked for.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .route import douglas_peucker, haversine, project

#: Two runs start at the same place within this.
SAME_START_M = 200.0
#: Two laps are the same loop within this share of their length.
SAME_LAP_SHARE = 0.12
#: Back within this of the start = a lap is complete.
LAP_CLOSE_M = 60.0
#: A "lap" shorter than this is a GPS wobble near the start, not a loop.
MIN_LAP_M = 300.0    # a 400 m track counts; Aug 21 was a 500 m loop read as 980 m at 600
#: A track whose end is further than this from its start is out-and-something,
#: not a loop: its whole distance is the route.
LOOP_END_M = 150.0

#: Fitting a session to a route: running may grow by at most this share of the
#: planned running (never less than MIN_RUN_ADD_S); the rest of the gap is walking.
RUN_ADD_SHARE = 0.20
MIN_RUN_ADD_S = 60
GRID_S = 30
#: Warm-up and cool-down walks never shrink below this when a route is short.
MIN_EDGE_WALK_S = 120
#: Past this much added walking the route is too long for the day: say so.
TOO_MUCH_WALK_S = 20 * 60

RUN_KINDS = {"run", "interval", "stride"}


# --- reading a track -----------------------------------------------------------------

@dataclass(frozen=True)
class Track:
    start: tuple[float, float]
    distance_m: float
    lap_m: float              # one lap of the loop (= distance_m when not repeated)
    laps: float
    is_loop: bool


def read_track(points: list[tuple[float, float, float | None]]) -> Track | None:
    """`points` = (lat, lon, distance_m) in time order. None without enough GPS."""
    pts = [p for p in points if p[0] is not None and p[1] is not None]
    if len(pts) < 10:
        return None
    start = (pts[0][0], pts[0][1])
    total = max((p[2] or 0.0) for p in pts) or 0.0
    if total <= 0:
        return None
    end_gap = haversine(start[0], start[1], pts[-1][0], pts[-1][1])
    # The lap ends at the CLOSEST pass by the start, not the first point inside the
    # circle: entering it 60 m early made every lap read 2-3% short.
    lap, best = None, None
    for lat, lon, dist in pts:
        if dist is None or dist < MIN_LAP_M:
            continue
        gap = haversine(start[0], start[1], lat, lon)
        if gap <= LAP_CLOSE_M:
            if best is None or gap < best:
                lap, best = dist, gap
        elif best is not None:
            break
    is_loop = end_gap <= LOOP_END_M or lap is not None
    # A real lap goes everywhere the run goes. A route that only passes near its
    # start early on (25 Nov: 326 m into a 2.1 km loop) never gets as far out in
    # that "lap" as the whole run does — so it is not a lap.
    if lap:
        far_all = max(haversine(start[0], start[1], p[0], p[1]) for p in pts)
        far_lap = max((haversine(start[0], start[1], p[0], p[1]) for p in pts
                       if (p[2] or 0) <= lap), default=0.0)
        if far_lap < 0.8 * far_all:
            lap = None
    lap_m = lap if lap and lap < total * 0.9 else total
    return Track(start=start, distance_m=total, lap_m=lap_m,
                 laps=round(total / lap_m, 1) if lap_m else 1.0, is_loop=is_loop)


def same_route(start: tuple[float, float], lap_m: float,
               other_start: tuple[float, float], other_lap_m: float) -> bool:
    if haversine(start[0], start[1], other_start[0], other_start[1]) > SAME_START_M:
        return False
    longer = max(lap_m, other_lap_m) or 1.0
    return abs(lap_m - other_lap_m) / longer <= SAME_LAP_SHARE


def suggest(tracks: list[tuple[int, Track]], known: list[tuple[tuple[float, float], float]],
            min_runs: int = 2) -> list[dict]:
    """Loops run at least `min_runs` times that are not a saved route yet.

    `tracks` = [(activity_id, Track)], newest last. `known` = saved routes as
    (start, lap_m). Returns [{lap_m, start, activity_ids, latest_id}], most-run first.
    """
    groups: list[dict] = []
    for activity_id, track in tracks:
        for g in groups:
            if same_route(g["start"], g["lap_m"], track.start, track.lap_m):
                g["members"].append((activity_id, track))
                break
        else:
            groups.append({"start": track.start, "lap_m": track.lap_m,
                           "members": [(activity_id, track)]})
    out = []
    for g in groups:
        if len(g["members"]) < min_runs:
            continue
        laps = sorted(t.lap_m for _, t in g["members"])
        lap_m = laps[len(laps) // 2]
        if any(same_route(g["start"], lap_m, s, m) for s, m in known):
            continue
        out.append({"lap_m": round(lap_m), "start": g["start"],
                    "activity_ids": [a for a, _ in g["members"]],
                    "latest_id": g["members"][-1][0]})
    return sorted(out, key=lambda g: -len(g["activity_ids"]))


# --- a route's path ---------------------------------------------------------------------

#: Points kept for a route's path: few enough to drag on a phone, enough for the turns.
PATH_POINTS = 60
PATH_EPSILON_M = 8.0
MAX_PATH_POINTS = 300


def lap_path(points: list[tuple[float, float, float | None]], lap_m: float) -> list[list[float]]:
    """One lap of a track, simplified to a handful of draggable points ([lat, lon])."""
    pts = [p for p in points if p[0] is not None and p[1] is not None]
    lap = [p for p in pts if (p[2] or 0) <= lap_m + 1] or pts
    latlon = [(p[0], p[1]) for p in lap]
    if len(latlon) < 2:
        return [[round(a, 6), round(b, 6)] for a, b in latlon]
    xy = project(latlon)
    eps = PATH_EPSILON_M
    keep = douglas_peucker(xy, eps)
    while len(keep) > PATH_POINTS:
        eps *= 1.5
        keep = douglas_peucker(xy, eps)
    return [[round(latlon[i][0], 6), round(latlon[i][1], 6)] for i in keep]


def path_length(path: list[list[float]], closed: bool = False) -> float:
    """Metres along a path; `closed` adds the hop from the last point back to the first."""
    total = sum(haversine(a[0], a[1], b[0], b[1]) for a, b in zip(path, path[1:]))
    if closed and len(path) > 2:
        total += haversine(path[-1][0], path[-1][1], path[0][0], path[0][1])
    return total


def clean_path(raw) -> list[list[float]]:
    """A path sent by the app, validated: 2-300 [lat, lon] pairs, no jump over 2 km."""
    if not isinstance(raw, list) or not 2 <= len(raw) <= MAX_PATH_POINTS:
        raise ValueError("A route needs 2–300 points.")
    out = []
    for p in raw:
        try:
            lat, lon = float(p[0]), float(p[1])
        except (TypeError, ValueError, IndexError) as exc:
            raise ValueError("Each point is [lat, lon].") from exc
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("A point is off the map.")
        out.append([round(lat, 6), round(lon, 6)])
    for a, b in zip(out, out[1:]):
        if haversine(a[0], a[1], b[0], b[1]) > 2000:
            raise ValueError("Two points are more than 2 km apart — add points between them.")
    return out


def is_closed(path: list[list[float]]) -> bool:
    """A loop: the path ends back near its start."""
    return len(path) > 2 and haversine(path[0][0], path[0][1], path[-1][0], path[-1][1]) <= LOOP_END_M


# --- fitting a session to a route ------------------------------------------------------

def covered_m(steps: list[dict], run_pace_s: float, walk_pace_s: float) -> float:
    """How far a session goes: running at run pace, walking at walk pace."""
    metres = 0.0
    for s in steps:
        seconds = int(s.get("duration_s") or 0)
        pace = walk_pace_s if s.get("intensity") == "walk" else run_pace_s
        metres += seconds / pace * 1000 if pace else 0.0
    return metres


def laps_needed(route_m: float, steps: list[dict], run_pace_s: float,
                walk_pace_s: float) -> int:
    """The lap count closest to the session's distance. Going over adds time; coming
    under only takes walking off — so a tie goes to fewer laps."""
    need = covered_m(steps, run_pace_s, walk_pace_s)
    if route_m <= 0:
        return 1
    under = max(1, math.floor(need / route_m))
    over = under + 1
    return under if need - under * route_m <= over * route_m - need else over


def _grid_down(seconds: float) -> int:
    return int(seconds // GRID_S) * GRID_S


def _grid_up(seconds: float) -> int:
    return int(math.ceil(seconds / GRID_S)) * GRID_S


def _edges(steps: list[dict]) -> tuple[int | None, int | None]:
    """Indexes of the warm-up walk and the cool-down walk, when there are any."""
    warm = next((i for i, s in enumerate(steps)
                 if s.get("kind") == "warmup" and s.get("intensity") == "walk"), None)
    cool = next((i for i in range(len(steps) - 1, -1, -1)
                 if steps[i].get("kind") == "cooldown"
                 and steps[i].get("intensity") == "walk"), None)
    return warm, cool


def _spread_runs(steps: list[dict], add_s: int) -> list[int]:
    """New durations: `add_s` spread over the easy run blocks by length, on the grid."""
    durations = [int(s.get("duration_s") or 0) for s in steps]
    runs = [i for i, s in enumerate(steps)
            if s.get("intensity") == "easy" and s.get("kind") == "run"]
    if not runs or add_s <= 0:
        return durations
    total = sum(durations[i] for i in runs) or 1
    units = add_s // GRID_S
    shares = {i: units * durations[i] / total for i in runs}
    alloc = {i: int(shares[i]) for i in runs}
    for i in sorted(runs, key=lambda i: -(shares[i] - alloc[i]))[:units - sum(alloc.values())]:
        alloc[i] += 1
    for i in runs:
        durations[i] += alloc[i] * GRID_S
    return durations


#: What a longer route's extra distance becomes, mildest first: how much the planned run
#: blocks may grow. "walk": not at all. "bit": a fifth. "longer": well past the plan.
#: "rounds": a fifth, then more walk + run rounds. The rest is walked at the edges, and
#: a run block is never shorter than the plan's.
FILLS = {"walk": 0.0, "bit": RUN_ADD_SHARE, "longer": 0.60, "rounds": RUN_ADD_SHARE}
ROUND_RUN_MAX_S = 300     # an added run block is never longer than this ...
ROUND_WALK_S = 120        # ... and gets this much walking when the plan has no breaks
#: Past this many times the planned running, say so before it is saved.
MUCH_MORE_RUNNING = 1.5


def add_rounds(steps: list[dict], gap_m: float, run_pace_s: float,
               walk_pace_s: float) -> list[dict]:
    """`steps` with as many walk + run rounds after the last run as fit in `gap_m`. A
    round repeats the session's own shortest run block and its walk break, so the
    longest unbroken run stays what it was."""
    runs = [i for i, s in enumerate(steps)
            if s.get("intensity") == "easy" and s.get("kind") == "run"]
    if not runs:
        return list(steps)
    run = dict(min((steps[i] for i in runs), key=lambda s: int(s["duration_s"])))
    run["duration_s"] = min(int(run["duration_s"]), ROUND_RUN_MAX_S)
    walk = next((dict(s) for s in steps[runs[0]:runs[-1]] if s.get("intensity") == "walk"),
                {"kind": "walk", "intensity": "walk", "duration_s": ROUND_WALK_S})
    round_m = covered_m([walk, run], run_pace_s, walk_pace_s)
    rounds = max(0, int(gap_m // round_m)) if round_m > 0 else 0
    added = [dict(s) for _ in range(rounds) for s in (walk, run)]
    return steps[:runs[-1] + 1] + added + steps[runs[-1] + 1:]


def fit_to_route(steps: list[dict], route_m: float, run_pace_s: float,
                 walk_pace_s: float, fill: str = "bit") -> dict:
    """A session refitted to a route `route_m` long (laps already multiplied in).

    Longer route: the extra time is split evenly between running and walking, the
    running part capped at the `fill`'s share of the planned running (see FILLS;
    MIN_RUN_ADD_S at least, except for "walk"). "rounds" then adds run/walk rounds.
    What is left is walked, on the warm-up and cool-down.

    Shorter route: only walking comes off (warm-up and cool-down, down to
    MIN_EDGE_WALK_S each); the planned running never shrinks. Whatever is still
    short is reported, to be walked out at the end or covered with another lap.

    Returns {steps, run_added_s, walk_added_s, planned_m, route_m, short_m, too_long,
    much_more_running}.
    """
    planned = steps
    planned_m = covered_m(steps, run_pace_s, walk_pace_s)
    gap_m = route_m - planned_m
    share = FILLS[fill]
    durations = [int(s.get("duration_s") or 0) for s in steps]
    run_s = sum(d for d, s in zip(durations, steps) if s.get("intensity") != "walk")
    warm, cool = _edges(steps)
    walk_added = 0
    short_m = 0.0

    if gap_m > 0:
        both = gap_m / 1000 / (1 / run_pace_s + 1 / walk_pace_s)
        cap = max(MIN_RUN_ADD_S, run_s * share) if share else 0
        durations = _spread_runs(steps, _grid_down(min(both, cap)))
        steps = [{**s, "duration_s": d} for s, d in zip(steps, durations)]
        left_m = route_m - covered_m(steps, run_pace_s, walk_pace_s)
        if fill == "rounds":
            steps = add_rounds(steps, left_m, run_pace_s, walk_pace_s)
            left_m = route_m - covered_m(steps, run_pace_s, walk_pace_s)
            durations = [int(s["duration_s"]) for s in steps]
            warm, cool = _edges(steps)
        walk_added = _grid_up(max(0.0, left_m) / 1000 * walk_pace_s)
        if walk_added:
            if warm is not None and cool is not None and warm != cool:
                to_warm = _grid_down(walk_added / 2)
                durations[warm] += to_warm
                durations[cool] += walk_added - to_warm
            elif cool is not None:
                durations[cool] += walk_added
            elif warm is not None:
                durations[warm] += walk_added
            else:
                durations.append(walk_added)
    elif gap_m < 0:
        take_s = _grid_down(-gap_m / 1000 * walk_pace_s)
        for i in (cool, warm):
            if i is None or take_s <= 0:
                continue
            spare = max(0, durations[i] - MIN_EDGE_WALK_S)
            cut = min(spare, take_s)
            durations[i] -= cut
            take_s -= cut
            walk_added -= cut
        short_m = max(0.0, take_s / walk_pace_s * 1000) if walk_pace_s else 0.0

    new_steps = [{**s, "duration_s": d} for s, d in zip(steps, durations)]
    if len(durations) > len(steps):
        new_steps.append({"kind": "cooldown", "duration_s": durations[-1],
                          "intensity": "walk"})
    def seconds(items, walking):
        return sum(int(s.get("duration_s") or 0) for s in items
                   if (s.get("intensity") == "walk") == walking)

    planned_run = seconds(planned, False)
    run_added = seconds(new_steps, False) - planned_run
    walk_added = seconds(new_steps, True) - seconds(planned, True)
    return {"steps": new_steps, "run_added_s": run_added, "walk_added_s": walk_added,
            "planned_m": round(planned_m), "route_m": round(route_m),
            "short_m": round(short_m), "too_long": walk_added > TOO_MUCH_WALK_S,
            "much_more_running": planned_run + run_added > planned_run * MUCH_MORE_RUNNING}


# --- comparing runs on one route -------------------------------------------------------

@dataclass(frozen=True)
class RouteRun:
    activity_id: int
    date: str
    laps: float
    total_s: float
    run_s: float | None
    run_hr: float | None
    run_pace_s: float | None
    longest_s: float | None
    z3_share: float | None


def beats_per_km(hr: float | None, pace_s: float | None) -> int | None:
    """Running HR × minutes per km: heartbeats spent per kilometre of running."""
    if not hr or not pace_s:
        return None
    return round(hr * pace_s / 60)


def compare(runs: list[RouteRun]) -> dict:
    """Every run on one route, newest first, with the trend in beats per km.

    The trend compares the average of the latest three against the three before,
    and only says "better" or "worse" on a change of 3% or more — less than that is
    weather, sleep and GPS."""
    rows = []
    for r in sorted(runs, key=lambda r: r.date, reverse=True):
        rows.append({"activity_id": r.activity_id, "date": r.date, "laps": r.laps,
                     "total_s": round(r.total_s), "run_s": round(r.run_s or 0),
                     "run_hr": r.run_hr, "run_pace_s": round(r.run_pace_s) if r.run_pace_s
                     else None, "longest_s": round(r.longest_s or 0),
                     "z3_share": r.z3_share,
                     "beats_per_km": beats_per_km(r.run_hr, r.run_pace_s)})
    values = [row["beats_per_km"] for row in rows if row["beats_per_km"]]
    trend, change = "not_enough", None
    if len(values) >= 4:
        recent = values[:3]
        before = values[3:6]
        a, b = sum(recent) / len(recent), sum(before) / len(before)
        change = round((a - b) / b * 100, 1)
        trend = "better" if change <= -3 else "worse" if change >= 3 else "steady"
    best = min(values) if values else None
    return {"runs": rows, "trend": trend, "change_pct": change, "best_beats_per_km": best}
