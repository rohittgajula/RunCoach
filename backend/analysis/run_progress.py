"""Run progress by run type: each run is judged against earlier runs of the SAME type.

A Sunday long run and a short relaxed Wednesday run/walk are different jobs, so
comparing one to the other says nothing. Long runs are about endurance (how long
you hold, how much running in total, how little the heart rate drifts); easy runs
are about the same effort costing less (lower running HR, fewer heartbeats per km,
less time above Zone 2).

Pure: runs come in as plain dicts.
"""

from __future__ import annotations

TYPES = {
    "long": {"label": "Long runs", "one": "Long run",
             "goal": "Endurance: hold longer stretches and more running, with the heart rate "
                     "drifting less."},
    "easy": {"label": "Easy & run/walk", "one": "Easy run",
             "goal": "Efficiency: the same running at a lower heart rate, fewer heartbeats per "
                     "km, little time above Zone 2."},
    "hard": {"label": "Faster sessions", "one": "Faster session",
             "goal": "Controlled speed: the reps at the pace asked, recovering between."},
}
KIND_TYPE = {"LONG": "long", "RUN_WALK": "easy", "EASY": "easy", "RECOVERY": "easy",
             "STRIDES": "easy", "INTERVALS": "hard", "TEMPO": "hard"}
COMPARE_WITH = 4
LONG_FACTOR = 1.4


def run_type(run: dict, others_running_s: list[int]) -> str:
    """The planned kind decides; an unplanned run is "long" when it has at least 1.4×
    the usual running time."""
    kind = run.get("kind")
    if kind in KIND_TYPE:
        return KIND_TYPE[kind]
    usual = sorted(others_running_s)
    if usual:
        median = usual[len(usual) // 2]
        if median and run["running_s"] >= LONG_FACTOR * median:
            return "long"
    return "easy"


def beats_per_km(run: dict) -> float | None:
    hr, pace = run.get("running_hr"), run.get("pace_s")
    if not hr or not pace:
        return None
    return hr * pace / 60


def hard_share(tiz: dict | None) -> float | None:
    if not tiz:
        return None
    total = sum(v for k, v in tiz.items() if k in ("Z1", "Z2", "Z3", "Z4", "Z5"))
    if total <= 0:
        return None
    return (tiz.get("Z3", 0) + tiz.get("Z4", 0) + tiz.get("Z5", 0)) / total


def _avg(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _clock(seconds: float | None) -> str:
    if seconds is None:
        return "–"
    s = int(round(seconds))
    return f"{s // 60}:{s % 60:02d}"


def _point(tone, title, text):
    return {"tone": tone, "title": title, "text": text}


def _compare_long(last: dict, before: list[dict]) -> list[dict]:
    pts = []
    best = max((r["longest_s"] for r in before), default=0)
    if best and last["longest_s"] >= best * 1.15:
        pts.append(_point("good", f"Longest stretch {_clock(last['longest_s'])}",
                          f"Up from your best of {_clock(best)} on earlier long runs."))
    elif best and last["longest_s"] < best * 0.8:
        pts.append(_point("neutral", f"Longest stretch {_clock(last['longest_s'])}",
                          f"Shorter than your best of {_clock(best)}. Fine on a hot or tired day."))
    run_avg = _avg([r["running_s"] for r in before])
    if run_avg:
        d = last["running_s"] / run_avg - 1
        if d >= 0.1:
            pts.append(_point("good", f"{round(last['running_s'] / 60)} min running",
                              f"{round(d * 100)}% more than your recent long runs."))
        elif d <= -0.15:
            pts.append(_point("neutral", f"{round(last['running_s'] / 60)} min running",
                              f"{round(-d * 100)}% less than your recent long runs."))
    drift_avg = _avg([r.get("drift") for r in before])
    if last.get("drift") is not None and drift_avg is not None:
        d = last["drift"] - drift_avg
        if d <= -2:
            pts.append(_point("good", f"Heart-rate drift {last['drift']:.0f}%",
                              f"Down from about {drift_avg:.0f}%: the heart holds steadier late on."))
        elif d >= 2:
            pts.append(_point("bad", f"Heart-rate drift {last['drift']:.0f}%",
                              f"Up from about {drift_avg:.0f}%. Start slower, and drink if it is hot."))
    return pts


def _compare_easy(last: dict, before: list[dict]) -> list[dict]:
    pts = []
    bpk, bpk_avg = beats_per_km(last), _avg([beats_per_km(r) for r in before])
    if bpk and bpk_avg:
        d = bpk / bpk_avg - 1
        if d <= -0.03:
            pts.append(_point("good", f"{round(bpk)} heartbeats per km",
                              f"Down from about {round(bpk_avg)}: each km costs your heart less."))
        elif d >= 0.03:
            pts.append(_point("bad", f"{round(bpk)} heartbeats per km",
                              f"Up from about {round(bpk_avg)}. Heat, tiredness or a faster start."))
    return pts


def _compare_common(last: dict, before: list[dict], kind: str) -> list[dict]:
    pts = []
    hr_avg = _avg([r.get("running_hr") for r in before])
    if last.get("running_hr") and hr_avg:
        d = round(last["running_hr"] - hr_avg)
        if d <= -3:
            pts.append(_point("good", f"Running HR {last['running_hr']}",
                              f"{-d} bpm lower than your recent {TYPES[kind]['label'].lower()}."))
        elif d >= 3:
            pts.append(_point("bad", f"Running HR {last['running_hr']}",
                              f"{d} bpm higher than your recent {TYPES[kind]['label'].lower()}."))
    share = hard_share(last.get("time_in_zone"))
    if share is not None and kind != "hard":
        pct = round(share * 100)
        if share >= 0.35:
            pts.append(_point("bad", f"{pct}% in Zone 3 or higher",
                              "Too much for this kind of run: it should feel easy."))
        elif share <= 0.15:
            pts.append(_point("good", f"Only {pct}% in Zone 3+", "Easy, the way it should be."))
    return pts


def progress(runs: list[dict]) -> dict:
    """`runs`: oldest first, {id, date, kind, running_s, longest_s, running_hr, pace_s,
    drift, time_in_zone}. Returns {latest, types: [...]}."""
    typed = []
    for i, r in enumerate(runs):
        others = [o["running_s"] for j, o in enumerate(runs) if j != i]
        typed.append({**r, "type": run_type(r, others)})
    groups: dict[str, list[dict]] = {}
    for r in typed:
        groups.setdefault(r["type"], []).append(r)

    sections = []
    for kind in ("long", "easy", "hard"):
        rows = groups.get(kind) or []
        if not rows:
            continue
        last, before = rows[-1], rows[-1 - COMPARE_WITH:-1]
        points = []
        if before:
            points = (_compare_long(last, before) if kind == "long" else
                      _compare_easy(last, before) if kind == "easy" else [])
            points += _compare_common(last, before, kind)
        good = sum(p["tone"] == "good" for p in points)
        bad = sum(p["tone"] == "bad" for p in points)
        verdict = ("First one of these: the next one gets compared with it." if not before else
                   "Improving" if good > bad else "Harder than usual" if bad > good else
                   "About the same")
        sections.append({
            "type": kind, "label": TYPES[kind]["label"], "goal": TYPES[kind]["goal"],
            "last": _row(last), "compared_with": len(before), "verdict": verdict,
            "points": points,
            "runs": [_row(r) for r in reversed(rows[-8:])],
        })

    latest = None
    if typed:
        r = typed[-1]
        section = next(s for s in sections if s["type"] == r["type"])
        pts = section["points"]
        bad = [p for p in pts if p["tone"] == "bad"][:1]
        top = [p for p in pts if p not in bad][:2 - len(bad)] + bad
        latest = {"type": r["type"], "label": TYPES[r["type"]]["one"], "date": r["date"],
                  "verdict": section["verdict"], "points": top}
    return {"latest": latest, "types": sections}


def _row(r: dict) -> dict:
    return {"id": r.get("id"), "date": r["date"], "kind": r.get("kind"),
            "running_min": round(r["running_s"] / 60, 1),
            "longest_min": round(r["longest_s"] / 60, 1),
            "running_hr": r.get("running_hr"), "pace_s": r.get("pace_s"),
            "beats_per_km": round(beats_per_km(r)) if beats_per_km(r) else None,
            "drift": round(r["drift"], 1) if r.get("drift") is not None else None,
            "hard_pct": round(hard_share(r.get("time_in_zone")) * 100)
            if hard_share(r.get("time_in_zone")) is not None else None}
