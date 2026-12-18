"""A PlannedWorkout's steps as a Garmin Connect workout (R7 §3). Pure — no Django.

The JSON matches what garminconnect 0.3.10 sends for a typed workout:
`RunningWorkout(...).to_dict()` (pydantic, `exclude_none=True`) posted by
`Garmin.upload_workout` to /workout-service/workout. Shapes and ids come from the
library's own `garminconnect.workout` module (StepType, ConditionType, TargetType),
copied here so this module needs neither Django nor the library.

* warmup -> warmup, cooldown -> cooldown, run / interval / stride -> interval,
  walk / recovery -> recovery. Every step ends on time.
* EVERY step gets a custom heart-rate range — targetType heart.rate.zone (id 4) with
  targetValueOne/Two = the band in bpm — so the watch shows its target screen (gauge
  against the band) for the whole workout, walks included, not just the run blocks.
  The band for a step:
    - non-walk step that carries an HR band (run, easy jog warm-up/cool-down, tempo,
      reps when zones are known): that band, unchanged.
    - walk-intensity step (walk, walk warm-up / cool-down, walk recovery, any kind):
      the GENTLE band. low = max(resting HR + 20, 90); high = the athlete's easy-run
      top (hr_easy_max, else hr_ceiling), lowered to the lowest top of any banded run
      step in the same workout, so a walk band is never higher than a run band and
      never asks for harder effort. If that leaves no room, low = high - 10.
    - non-walk step without a band (strides, reps or a race when no HR zones are
      known): easy -> (hr_easy_min, hr_easy_max), moderate/hard -> (hr_easy_max,
      hr_ceiling) — capped at the athlete's ceiling, never above it.
  The athlete numbers come in `workout["hr"]` ({resting_hr, hr_easy_min, hr_easy_max,
  hr_ceiling}); without them the walk band is derived from the run steps alone (low
  90) and a step with nothing to derive from gets no target.
* R16: a step the athlete edited carries `target`: "hr" -> its own band (walk steps
  too), "pace" -> a pace.zone target (id 6) in m/s, slow edge first, "none" -> no
  target, "auto" -> the rules above. Generated steps have no `target` and are unchanged.
* Consecutive identical blocks (e.g. run 4:00 + walk 2:00, five times) become one
  RepeatGroupDTO with numberOfIterations; labels are ignored when comparing.
"""

from __future__ import annotations

import hashlib
import json

RUNNING = {"sportTypeId": 1, "sportTypeKey": "running", "displayOrder": 1}

STEP_TYPES = {
    "warmup": {"stepTypeId": 1, "stepTypeKey": "warmup", "displayOrder": 1},
    "cooldown": {"stepTypeId": 2, "stepTypeKey": "cooldown", "displayOrder": 2},
    "interval": {"stepTypeId": 3, "stepTypeKey": "interval", "displayOrder": 3},
    "recovery": {"stepTypeId": 4, "stepTypeKey": "recovery", "displayOrder": 4},
    "repeat": {"stepTypeId": 6, "stepTypeKey": "repeat", "displayOrder": 6},
}
KIND_TO_STEP = {"warmup": "warmup", "cooldown": "cooldown", "run": "interval",
                "interval": "interval", "stride": "interval", "walk": "recovery",
                "recovery": "recovery"}

TIME = {"conditionTypeId": 2, "conditionTypeKey": "time", "displayOrder": 2,
        "displayable": True}
# A step that ends when heart rate crosses a value (Garmin condition type 6, listed by
# /workout-service/workout/types). endConditionCompare "gt" = ends when HR rises above
# the value, "lt" = when it falls below it.
HEART_RATE_END = {"conditionTypeId": 6, "conditionTypeKey": "heart.rate", "displayOrder": 6,
                  "displayable": True}
ITERATIONS = {"conditionTypeId": 7, "conditionTypeKey": "iterations", "displayOrder": 7,
              "displayable": False}
NO_TARGET = {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target",
             "displayOrder": 1}
HEART_RATE = {"workoutTargetTypeId": 4, "workoutTargetTypeKey": "heart.rate.zone",
              "displayOrder": 4}
PACE = {"workoutTargetTypeId": 6, "workoutTargetTypeKey": "pace.zone", "displayOrder": 6}

MAX_NAME = 60
GENTLE_FLOOR = 90          # bpm: a walk band never starts below this
GENTLE_ABOVE_RESTING = 20  # bpm above resting HR where the walk band starts
GENTLE_MIN_WIDTH = 10
MAX_PATTERN = 4


def _key(step: dict) -> tuple:
    """What makes two steps the same block on the watch (label excluded). Steps edited
    by the athlete (R16, they carry `target`) also compare target and pace — generated
    steps keep their old key, so their payloads (and hashes) do not change."""
    key = (step.get("kind"), step.get("duration_s"), step.get("intensity"),
           step.get("hr_min"), step.get("hr_max"))
    if "target" in step:
        key += (step.get("target"), step.get("pace_min_s"), step.get("pace_max_s"))
    return key


def group_repeats(steps: list[dict]) -> list[tuple[int, list[dict]]]:
    """[(iterations, block_steps)]: consecutive identical blocks folded together.

    Greedy from the left: at each position take the pattern length (1..4) that
    covers the most steps with at least two repetitions; ties go to the shorter one.
    """
    out: list[tuple[int, list[dict]]] = []
    i = 0
    while i < len(steps):
        best_k, best_n = 1, 1
        for k in range(1, MAX_PATTERN + 1):
            pattern = [_key(s) for s in steps[i:i + k]]
            if len(pattern) < k:
                break
            n = 1
            while [_key(s) for s in steps[i + n * k:i + (n + 1) * k]] == pattern:
                n += 1
            if n >= 2 and n * k > best_n * best_k:
                best_k, best_n = k, n
        out.append((best_n, steps[i:i + best_k]))
        i += best_k * best_n
    return out


def _banded(step: dict) -> bool:
    return step.get("intensity") != "walk" and bool(step.get("hr_min")) \
        and bool(step.get("hr_max")) and step.get("target") not in ("none", "pace")


def gentle_band(hr: dict | None, steps: list[dict]) -> tuple[int, int] | None:
    """The walk / warm-up / cool-down HR band (see module docstring)."""
    hr = hr or {}
    tops = [int(s["hr_max"]) for s in steps if _banded(s)]
    candidates = [v for v in (hr.get("hr_easy_max") or hr.get("hr_ceiling"),) if v] + tops
    if not candidates:
        return None
    high = int(min(candidates))
    resting = hr.get("resting_hr")
    low = max(int(resting) + GENTLE_ABOVE_RESTING if resting else 0, GENTLE_FLOOR)
    if low > high - GENTLE_MIN_WIDTH:
        low = high - GENTLE_MIN_WIDTH
    return low, high


def _fallback_band(step: dict, hr: dict | None) -> tuple[int, int] | None:
    """A non-walk step with no band of its own: the athlete's easy or ceiling range."""
    hr = hr or {}
    easy_min, easy_max, ceiling = hr.get("hr_easy_min"), hr.get("hr_easy_max"), \
        hr.get("hr_ceiling")
    if step.get("intensity") == "easy" and easy_min and easy_max and easy_min < easy_max:
        return int(easy_min), int(easy_max)
    if easy_max and ceiling and easy_max < ceiling:
        return int(easy_max), int(ceiling)
    return None


def step_band(step: dict, gentle: tuple[int, int] | None,
              hr: dict | None) -> tuple[int, int] | None:
    """The (low, high) bpm target the watch shows for one step."""
    target = step.get("target")
    if target in ("none", "pace"):
        return None
    if target == "hr" and step.get("hr_min") and step.get("hr_max"):
        return int(step["hr_min"]), int(step["hr_max"])
    if step.get("intensity") == "walk":
        return gentle
    if _banded(step):
        return int(step["hr_min"]), int(step["hr_max"])
    return _fallback_band(step, hr)


ALERT_FLOOR = 50   # bpm: "only too high" ranges start here — no exercising HR is below it


def high_only_band(band: tuple[int, int] | None, step: dict,
                   hr: dict | None) -> tuple[int, int] | None:
    """The athlete's "buzz only when HR is too high" option: same top, no real bottom,
    so the watch never nags "HR too low" while HR climbs at the start of a run block.
    Walk steps alert only above the ceiling (HR is coming down from the run there)."""
    if not band:
        return None
    hr = hr or {}
    resting = hr.get("resting_hr")
    low = min(ALERT_FLOOR, int(resting) - 10) if resting else ALERT_FLOOR
    high = band[1]
    if hr.get("alert_hr") and step.get("target") != "hr":
        # His own "buzz above" number replaces the top of every generated step's band.
        high = int(hr["alert_hr"])
    if step.get("intensity") == "walk" and step.get("target") != "hr" and hr.get("hr_ceiling"):
        high = max(high, int(hr["hr_ceiling"]))
    return low, high


def add_pace_alert(out: dict, step: dict, pace: list[int]) -> None:
    """Pace warnings on a running step: [fast, slow] s/km. Added as Garmin's SECONDARY
    target so the HR target (and its alerts) stays; a step with no target of its own
    gets pace as the main one. Walks and steps already on a pace target are left alone."""
    if step.get("intensity") == "walk" or step.get("target") == "pace":
        return
    fast, slow = int(pace[0]), int(pace[1])
    speeds = (round(1000 / slow, 4), round(1000 / fast, 4))
    if out["targetType"]["workoutTargetTypeKey"] == "no.target":
        out["targetType"] = dict(PACE)
        out["targetValueOne"], out["targetValueTwo"] = speeds
    else:
        out["secondaryTargetType"] = dict(PACE)
        out["secondaryTargetValueOne"], out["secondaryTargetValueTwo"] = speeds


def pace_speeds(step: dict) -> tuple[float, float] | None:
    """R16: an edited step with a pace target -> (slow, fast) in m/s, as Garmin wants
    (targetValueOne = the slow edge). Pace is s/km, pace_min_s the fast edge."""
    if step.get("target") != "pace" or not step.get("pace_min_s") or not step.get("pace_max_s"):
        return None
    fast, slow = int(step["pace_min_s"]), int(step["pace_max_s"])
    return round(1000 / slow, 4), round(1000 / fast, 4)


def _executable(step: dict, order: int, child_id: int | None,
                band: tuple[int, int] | None = None) -> dict:
    out = {
        "type": "ExecutableStepDTO",
        "stepOrder": order,
        "stepType": dict(STEP_TYPES[KIND_TO_STEP.get(step.get("kind"), "interval")]),
        "endCondition": dict(TIME),
        "endConditionValue": float(step["duration_s"]),
        "targetType": dict(NO_TARGET),
    }
    if step.get("end_hr_above") or step.get("end_hr_below"):
        above = step.get("end_hr_above")
        out["endCondition"] = dict(HEART_RATE_END)
        out["endConditionValue"] = float(above or step["end_hr_below"])
        out["endConditionCompare"] = "gt" if above else "lt"
    if child_id is not None:
        out["childStepId"] = child_id
    speeds = pace_speeds(step)
    if speeds:
        out["targetType"] = dict(PACE)
        out["targetValueOne"] = speeds[0]
        out["targetValueTwo"] = speeds[1]
    elif band:
        out["targetType"] = dict(HEART_RATE)
        out["targetValueOne"] = float(band[0])
        out["targetValueTwo"] = float(band[1])
    if step.get("label"):
        out["description"] = str(step["label"])[:100]
    return out


HR_MODE_KINDS = {"EASY", "RUN_WALK", "LONG"}
HR_MODE_BLOCK_S = 240      # planning estimate of one run-until-HR block
HR_MODE_WALK_S = 150       # ... and of one walk-until-HR recovery
HR_MODE_RUN_CAP = 1.2      # stop running after the plan's running time + 20 %


def hr_mode_plan(steps: list[dict], run_to: int, walk_to: int) -> dict | None:
    """The heart-rate run/walk shape for a planned session, or None when the steps are
    not a plain run/walk (edited steps, strides, intervals).

    {warm_s, cool_s, run_s, run_cap_s, reps, run_to, walk_to}: warm-up and cool-down
    walks stay on time; the running in between becomes `reps` x (run until HR >=
    run_to, walk until HR <= walk_to). reps is sized so the running cap is reachable
    with ~4-minute blocks; he laps out early when the cap or the session time is up.
    """
    # A step the athlete pinned to a target of their own ("hr" band, "pace", "none")
    # is a custom session: leave it on time. "auto" is what every app edit writes for
    # an untouched target, so it still counts as plain run/walk — treating any "target"
    # key as custom silently sent timed blocks to the watch for every edited session
    # (18 Dec 2026: switched to heart rate, the watch still ran 2:30 / 1:30).
    if any(s.get("target", "auto") not in ("auto", None) for s in steps) \
            or any(s.get("kind") in ("stride", "interval") for s in steps):
        return None
    runs = [i for i, s in enumerate(steps) if s.get("intensity") != "walk"]
    if not runs:
        return None
    first, last = runs[0], runs[-1]
    run_s = sum(s["duration_s"] for s in steps if s.get("intensity") != "walk")
    cap = int(run_s * HR_MODE_RUN_CAP)
    return {
        # From the steps, never workout.duration_s: the steps are the truth.
        "total_s": sum(s["duration_s"] for s in steps),
        "warm_s": sum(s["duration_s"] for s in steps[:first]),
        "cool_s": sum(s["duration_s"] for s in steps[last + 1:]),
        "run_s": run_s, "run_cap_s": cap,
        "reps": max(2, -(-cap // HR_MODE_BLOCK_S)),
        "run_to": int(run_to), "walk_to": int(walk_to),
    }


def hr_mode_steps(steps: list[dict], hr_mode: dict) -> list[dict]:
    """Steps for the watch in heart-rate mode (see hr_mode_plan); unchanged if N/A."""
    shape = hr_mode_plan(steps, hr_mode["run_to"], hr_mode["walk_to"])
    if shape is None:
        return steps
    out = []
    if shape["warm_s"]:
        out.append({"kind": "warmup", "duration_s": shape["warm_s"], "intensity": "walk",
                    "label": "Walk warm-up"})
    for _ in range(shape["reps"]):
        out.append({"kind": "run", "duration_s": HR_MODE_BLOCK_S, "intensity": "easy",
                    "label": f"Run until HR {shape['run_to']} (lap = walk now)",
                    "end_hr_above": shape["run_to"]})
        out.append({"kind": "walk", "duration_s": HR_MODE_WALK_S, "intensity": "walk",
                    "label": f"Walk until HR {shape['walk_to']}",
                    "end_hr_below": shape["walk_to"]})
    if shape["cool_s"]:
        out.append({"kind": "cooldown", "duration_s": shape["cool_s"], "intensity": "walk",
                    "label": "Walk cool-down"})
    return out


def build_payload(workout: dict) -> dict:
    """workout = {title, duration_s, steps, description?, hr?, kind?, hr_mode?} -> Garmin
    workout JSON. `hr_mode` ({run_to, walk_to}) is only passed when the athlete runs by
    heart rate; without it the payload (and its hash) is exactly what it always was."""
    steps = [s for s in workout.get("steps") or [] if (s.get("duration_s") or 0) > 0]
    hr_mode = workout.get("hr_mode")
    if hr_mode and workout.get("kind") in HR_MODE_KINDS:
        steps = hr_mode_steps(steps, hr_mode)
    hr = workout.get("hr")
    gentle = gentle_band(hr, steps)

    high_only = (hr or {}).get("alerts") == "high"

    pace_alert = (hr or {}).get("pace_alert")

    def executable(step, order, child):
        band = step_band(step, gentle, hr)
        if high_only:
            band = high_only_band(band, step, hr)
        out = _executable(step, order, child, band)
        if pace_alert:
            add_pace_alert(out, step, pace_alert)
        return out

    order = 0
    child = 0
    out_steps: list[dict] = []
    for iterations, block in group_repeats(steps):
        if iterations == 1:
            order += 1
            out_steps.append(executable(block[0], order, None))
            continue
        order += 1
        child += 1
        group = {
            "type": "RepeatGroupDTO",
            "stepOrder": order,
            "stepType": dict(STEP_TYPES["repeat"]),
            "childStepId": child,
            "numberOfIterations": iterations,
            "workoutSteps": [],
            "endCondition": dict(ITERATIONS),
            "endConditionValue": float(iterations),
            "smartRepeat": False,
        }
        for step in block:
            order += 1
            group["workoutSteps"].append(executable(step, order, child))
        out_steps.append(group)

    payload = {
        "workoutName": (workout.get("title") or "RunCoach workout")[:MAX_NAME],
        "sportType": dict(RUNNING),
        "estimatedDurationInSecs": int(sum(s["duration_s"] for s in steps)),
        "workoutSegments": [{
            "segmentOrder": 1,
            "sportType": dict(RUNNING),
            "workoutSteps": out_steps,
        }],
        "author": {},
    }
    description = (workout.get("description") or "").strip()
    if hr_mode and workout.get("kind") in HR_MODE_KINDS:
        shape = hr_mode_plan([s for s in workout.get("steps") or [] if (s.get("duration_s") or 0) > 0],
                             hr_mode["run_to"], hr_mode["walk_to"])
        if shape:
            # The repeats are open-ended on the watch; the plan's own length is the estimate.
            payload["estimatedDurationInSecs"] = shape["total_s"]
            description = hr_mode_text(shape, shape["total_s"])
    if description:
        payload["description"] = description[:500]
    return payload


def _mins(seconds: int) -> int:
    return max(1, round(seconds / 60))


def hr_mode_text(shape: dict, total_s: int) -> str:
    """The rules, in the words the watch shows under the workout."""
    return (f"Run by heart rate. Run until {shape['run_to']} or until you feel tired, then walk "
            f"until {shape['walk_to']}. Repeat. About {_mins(shape['run_s'])} min of running, "
            f"stop running at {_mins(shape['run_cap_s'])} min. Whole session about "
            f"{_mins(total_s)} min; press lap to skip a step.")


def payload_hash(payload: dict, date: str) -> str:
    """Idempotency key: the exact JSON that would be uploaded, plus its date."""
    blob = json.dumps(payload, sort_keys=True)
    return hashlib.sha256(f"{blob}|{date}".encode()).hexdigest()
