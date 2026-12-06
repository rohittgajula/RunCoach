"""Today → "Your heart-rate zones": the watch's zones next to the app's, what each one
does, where his own RunCoach numbers sit, and what to focus on right now — built from
his latest runs, today's session and this morning's resting HR.

Pure: zones, targets, runs and the day come in as plain dicts.
"""

from __future__ import annotations

ORDER = ("Z1", "Z2", "Z3", "Z4", "Z5")

FEEL = {
    "Z1": "Walking or very easy. You could sing.",
    "Z2": "Easy. You can talk in full sentences.",
    "Z3": "Comfortably hard. Short sentences only.",
    "Z4": "Hard. A few words at a time, breathing heavily.",
    "Z5": "All out. You cannot talk.",
}
DOES = {
    "Z1": "Recovery and blood flow. Almost no training cost.",
    "Z2": "Builds the base: a stronger heart, more blood vessels and mitochondria in the "
          "legs, better fat burning. This is what makes running feel easy over months.",
    "Z3": "Some fitness, but it tires you far more than Z2 for less base. Easy runs drift "
          "here without you noticing.",
    "Z4": "Raises the pace you can hold for a long time. High cost, needs days to recover.",
    "Z5": "Top speed and max effort, in very short bursts.",
}
STAGE = {
    "Z1": "Your walks and warm-ups.",
    "Z2": "Most of your running should be here.",
    "Z3": "Fine in small doses. Not where easy runs should live.",
    "Z4": "Not needed at this stage.",
    "Z5": "Not needed at this stage.",
}


def _zone_of(zones: list[dict], hr: int | None) -> str | None:
    if hr is None:
        return None
    for z in zones:
        if z["low"] <= hr <= z["high"]:
            return z["name"]
    return zones[-1]["name"] if zones and hr > zones[-1]["high"] else None


def _hard_share(tiz: dict | None) -> float | None:
    if not tiz:
        return None
    total = sum(v for k, v in tiz.items() if k in ORDER)
    if total <= 0:
        return None
    return (tiz.get("Z3", 0) + tiz.get("Z4", 0) + tiz.get("Z5", 0)) / total


def zones_guide(*, garmin: list[dict], app: list[dict], app_source: str, targets: dict,
                runs: list[dict], today: dict, next_run: dict | None,
                rhr: int | None, rhr_avg: float | None) -> dict:
    """`runs`: newest last, {date, running_hr, longest_min, time_in_zone}.
    `today`: {state: "planned" | "done" | "rest", title, kind}.
    `targets`: easy_low, easy_high, buzz (or None), ceiling, walk_resume, run_by_hr."""
    same = [(z["low"], z["high"]) for z in garmin] == [(z["low"], z["high"]) for z in app]
    by_name = {z["name"]: z for z in app}
    marks: dict[str, list[str]] = {n: [] for n in ORDER}

    def mark(hr, text):
        name = _zone_of(app, hr)
        if name:
            marks[name].append(text)

    lo, hi, buzz, ceiling = (targets["easy_low"], targets["easy_high"], targets.get("buzz"),
                             targets["ceiling"])
    mark(lo, f"Easy range starts ({lo})")
    mark(hi, f"Easy range ends ({hi})")
    if buzz:
        mark(buzz, f"Watch buzzes ({buzz})")
    mark(ceiling, f"Walk above this ({ceiling})")

    rows = []
    for name in ORDER:
        g = next((z for z in garmin if z["name"] == name), None)
        a = by_name.get(name)
        if not g and not a:
            continue
        rows.append({"name": name, "garmin": [g["low"], g["high"]] if g else None,
                     "app": [a["low"], a["high"]] if a else None,
                     "feel": FEEL[name], "does": DOES[name], "stage": STAGE[name],
                     "marks": marks[name]})

    numbers = [{"label": "Easy running", "value": f"{lo}–{hi}",
                "text": "The heart-rate range the plan sends to your watch for run blocks."}]
    if buzz:
        numbers.append({"label": "Watch buzzes above", "value": str(buzz),
                        "text": "Your slow-down signal. Ease off until it stops."})
    numbers.append({"label": "Walk above", "value": str(ceiling),
                    "text": "If HR goes past this in a run block, walk."})
    if targets.get("run_by_hr"):
        numbers.append({"label": "Run again below", "value": str(targets["walk_resume"]),
                        "text": "In heart-rate mode, walk until HR falls to this."})

    z2 = by_name.get("Z2")
    explain = []
    if z2 and hi > z2["high"]:
        explain.append(
            f"Your easy range ({lo}–{hi}) goes above Zone 2 ({z2['low']}–{z2['high']}) into "
            f"Zone 3. That is on purpose for now: at a slow jog your HR sits around 130–145, "
            f"so a strict {z2['high']} cap would mean walking almost all the time. As your "
            "base grows, the same pace will drop into Zone 2, and the top can come down.")
    explain.append("Same zones as your watch." if same else
                   f"RunCoach uses its own zones ({app_source.replace('_', ' ')}). Your "
                   "watch uses % of max HR, so the two can differ by a few beats.")

    # --- what to focus on, right now -----------------------------------------------
    focus_top = min(hi, buzz) if buzz else hi
    points = []
    state = today.get("state")
    if state == "planned":
        title = f"Today: {today.get('title') or 'run'}"
        points.append({"tone": "neutral", "title": f"Run at {lo}–{focus_top}.",
                       "text": "Start slower than feels right. HR takes 1–3 minutes to catch up "
                               "with your speed."})
        points.append({"tone": "neutral", "title": f"Walk if you pass {ceiling}.",
                       "text": "Walk slowly enough that HR really drops, then run again."})
    elif state == "done":
        title = "Done for today: recover"
        z1 = by_name.get("Z1")
        points.append({"tone": "neutral",
                       "title": f"Easy walking only, under {z1['high'] if z1 else lo - 15}.",
                       "text": "Today's training is in. Recovery is where it turns into fitness."})
    else:
        title = "Rest day"
        if next_run:
            points.append({"tone": "neutral",
                           "title": f"Next: {next_run['title']} on {next_run['day']}.",
                           "text": f"Plan to run it at {lo}–{focus_top}."})

    if rhr and rhr_avg and rhr - rhr_avg >= 5:
        points.append({"tone": "bad", "title": f"Resting HR {rhr}, {round(rhr - rhr_avg)} above your usual.",
                       "text": "Poor sleep, stress or a cold coming. Keep today very easy, "
                               "or walk instead."})

    last = runs[-1] if runs else None
    share = _hard_share(last.get("time_in_zone")) if last else None
    if share is not None:
        pct = round(share * 100)
        if share >= 0.4:
            points.append({"tone": "bad", "title": f"Last run: {pct}% in Zone 3 or higher.",
                           "text": "Too much for an easy run. Next time slow down as soon as "
                                   f"HR passes {focus_top - 5}, before the buzz."})
        elif share <= 0.2:
            points.append({"tone": "good", "title": f"Last run stayed easy: only {pct}% in Zone 3+.",
                           "text": "That is the mix that builds a base. Keep it like that."})
        else:
            points.append({"tone": "neutral", "title": f"Last run: {pct}% in Zone 3+.",
                           "text": "Close. Aim for under 20% on easy and long runs."})

    if last and len(runs) >= 2:
        best_before = max((r["longest_min"] or 0) for r in runs[:-1])
        if (last["longest_min"] or 0) > best_before * 1.3 and best_before > 0:
            points.append({"tone": "good",
                           "title": f"New longest stretch: {last['longest_min']:.1f} min.",
                           "text": "Hold it for a week or two before going longer. The next step "
                                   "is the same stretch at a lower heart rate."})
        hrs = [r["running_hr"] for r in runs[:-1] if r.get("running_hr")]
        if last.get("running_hr") and hrs:
            avg = sum(hrs) / len(hrs)
            d = round(last["running_hr"] - avg)
            if d >= 5:
                points.append({"tone": "bad", "title": f"Running HR {d} bpm above your recent runs.",
                               "text": f"{last['running_hr']} against about {round(avg)}. "
                                       "Usually a faster pace or a longer stretch; slow down a little."})
            elif d <= -3:
                points.append({"tone": "good", "title": f"Running HR {abs(d)} bpm below your recent runs.",
                               "text": "Same effort costing less: the base is building."})

    return {"rows": rows, "same": same, "numbers": numbers, "explain": explain,
            "focus": {"title": title, "points": points}}
