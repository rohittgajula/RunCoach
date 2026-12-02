"""Run log: one row per outdoor run (running parts only), plain-language progress
text, and the after-run overview (checks for odd data + this run against the last
7 / 15 / 30 days).

Pure: rows, records and segments come in as plain dicts, so this is easy to test.
Indoor / treadmill runs are left out by the caller; nothing else is dropped here —
odd data is *flagged*, never removed (the athlete decides what to exclude).
"""

from __future__ import annotations

import datetime as dt
from statistics import mean

WINDOWS = (7, 15, 30)

# A real heart cannot add this many beats in this few seconds at a steady effort.
SPIKE_BPM = 15
SPIKE_WINDOW_S = 8
STEADY_SPEED = 0.10      # speed changed less than 10 %
STEADY_CADENCE = 6       # cadence changed less than 6 steps / min
PAUSE_GAP_S = 45
BLOCK_SETTLE_S = 45      # HR climbs fast, legitimately, in a block's first ~45 s         # a gap this long in the record stream = watch paused
LOCK_BPM = 3             # HR within 3 of cadence …
LOCK_MIN_S = 60          # … for a minute or more = cadence lock


def _pace(sec_per_km: float | None) -> str:
    if not sec_per_km:
        return "--"
    s = int(round(sec_per_km))
    return f"{s // 60}:{s % 60:02d}"


def _mmss(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s // 60}:{s % 60:02d}" if s >= 60 else f"{s} s"


def in_runs(offset: float, runs: list[dict], settle_s: float = 0) -> bool:
    """Inside a run block; `settle_s` skips the start of each block, where HR rises
    quickly for real."""
    return any(r["start"] + settle_s <= offset < r["start"] + r["duration"] for r in runs)


def above_seconds(records: list[dict], runs: list[dict], ceiling: int) -> int | None:
    """Seconds of running with HR above the ceiling (records are ~1 s apart). None
    when there is no second-by-second heart rate to count from."""
    if not runs or not any(r.get("hr") for r in records):
        return None
    total, prev = 0.0, None
    for r in records:
        if prev is not None and r.get("hr") and r["hr"] > ceiling and in_runs(r["t"], runs):
            gap = r["t"] - prev
            if gap <= 5:
                total += gap
        prev = r["t"]
    return int(round(total))


def spikes(records: list[dict], runs: list[dict]) -> list[dict]:
    """Sudden HR jumps while running at an unchanged pace and cadence: almost always
    the wrist sensor, not the heart. One entry per jump (the first sample of it)."""
    out, i, n = [], 0, len(records)
    while i < n:
        a = records[i]
        hit = None
        if a.get("hr") and in_runs(a["t"], runs, BLOCK_SETTLE_S):
            for j in range(i + 1, n):
                b = records[j]
                if b["t"] - a["t"] > SPIKE_WINDOW_S:
                    break
                if b.get("hr") and b["hr"] - a["hr"] >= SPIKE_BPM:
                    hit = j
                    break
        if hit is None:
            i += 1
            continue
        b = records[hit]
        sa, sb = a.get("speed") or 0, b.get("speed") or 0
        ca, cb = a.get("cadence") or 0, b.get("cadence") or 0
        steady = (sa > 0 and abs(sb - sa) / sa < STEADY_SPEED
                  and abs(cb - ca) < STEADY_CADENCE)
        if steady:
            # Top of the jump, over the next few samples.
            peak = max((r["hr"] for r in records[hit:hit + 10] if r.get("hr")), default=b["hr"])
            out.append({"at_s": a["t"], "from": a["hr"], "to": peak,
                        "seconds": round(b["t"] - a["t"]), "speed": round(sa, 2),
                        "cadence": round(ca)})
            # Skip past this jump so one glitch is reported once.
            while i < n and records[i]["t"] < b["t"] + 60:
                i += 1
        else:
            i += 1
    return out


def pauses(records: list[dict]) -> list[dict]:
    out = []
    for a, b in zip(records, records[1:]):
        if b["t"] - a["t"] >= PAUSE_GAP_S:
            out.append({"at_s": a["t"], "duration_s": round(b["t"] - a["t"]),
                        "hr_before": a.get("hr"), "hr_after": b.get("hr")})
    return out


def cadence_lock(records: list[dict], runs: list[dict]) -> int:
    """Longest stretch (s) of running where HR sits on the cadence: the sensor reading
    arm swing instead of the pulse."""
    best = cur = 0.0
    prev = None
    for r in records:
        hr, cad = r.get("hr"), r.get("cadence")
        locked = hr and cad and in_runs(r["t"], runs) and abs(hr - cad) <= LOCK_BPM
        if locked and prev is not None and r["t"] - prev <= 5:
            cur += r["t"] - prev
            best = max(best, cur)
        elif not locked:
            cur = 0.0
        prev = r["t"]
    return int(best)


# --- Comparisons ---------------------------------------------------------------------

def _avg(rows, key):
    vals = [r[key] for r in rows if r.get(key) is not None]
    return round(mean(vals), 1) if vals else None


def window_stats(rows: list[dict]) -> dict:
    return {"runs": len(rows), "running_min": _avg(rows, "running_min"),
            "longest_min": _avg(rows, "longest_min"), "running_hr": _avg(rows, "running_hr"),
            "pace": _avg(rows, "pace"), "above_s": _avg(rows, "above_s")}


def compare_windows(this: dict, history: list[dict]) -> list[dict]:
    """This run against the runs in the N days before it (this run left out)."""
    day = dt.date.fromisoformat(this["date"])
    out = []
    for days in WINDOWS:
        since = day - dt.timedelta(days=days)
        rows = [r for r in history if r["id"] != this["id"]
                and since <= dt.date.fromisoformat(r["date"]) <= day
                and r["started"] < this["started"]]
        out.append({"days": days, **window_stats(rows)})
    return out


def compare_text(this: dict, windows: list[dict]) -> list[dict]:
    """Bullets: the widest window with at least 2 runs, in words."""
    w = next((w for w in reversed(windows) if w["runs"] >= 2), None) or \
        next((w for w in windows if w["runs"]), None)
    if not w:
        return [{"tone": "neutral", "title": "First run to compare against.",
                 "text": "Once you have a few more runs, this compares them here."}]
    items = []
    span = f"your last {w['days']} days ({w['runs']} run{'s' if w['runs'] != 1 else ''})"
    hr, avg_hr = this.get("running_hr"), w.get("running_hr")
    pace, avg_pace = this.get("pace"), w.get("pace")
    if hr and avg_hr:
        d = round(hr - avg_hr)
        if d <= -2:
            items.append({"tone": "good", "title": f"Running HR {abs(d)} bpm lower than {span}.",
                          "text": f"{round(hr)} today against {round(avg_hr)} on average."})
        elif d >= 3:
            items.append({"tone": "bad", "title": f"Running HR {d} bpm higher than {span}.",
                          "text": f"{round(hr)} today against {round(avg_hr)}. Heat, poor sleep "
                                  "or a faster start all push it up; one run is not a trend."})
        else:
            items.append({"tone": "neutral", "title": f"Running HR about the same as {span}.",
                          "text": f"{round(hr)} today against {round(avg_hr)}."})
    if pace and avg_pace and hr and avg_hr:
        faster = avg_pace - pace
        if faster >= 10 and hr <= avg_hr + 1:
            items.append({"tone": "good", "title": "Faster at the same or lower heart rate.",
                          "text": f"{_pace(pace)} /km against {_pace(avg_pace)}. That is what "
                                  "aerobic fitness looks like, though a cool morning can explain some of it."})
        elif faster <= -10 and hr < avg_hr - 1:
            items.append({"tone": "neutral", "title": "Slower, and the heart rate came down with it.",
                          "text": f"{_pace(pace)} /km against {_pace(avg_pace)}. Easy enough is "
                                  "the point at this stage."})
    above, avg_above = this.get("above_s"), w.get("above_s")
    if above is not None and avg_above is not None and (above or avg_above):
        tone = "good" if above <= avg_above else "bad"
        items.append({"tone": tone, "title": f"{_mmss(above)} above your ceiling today.",
                      "text": f"Against {_mmss(avg_above)} on an average run in {span}."})
    return items


def progress_story(rows: list[dict], ceiling: int) -> list[dict]:
    """The "what has improved / what can't be measured yet" text for the Progress tab:
    the first runs against the latest ones."""
    if len(rows) < 4:
        return [{"tone": "neutral", "title": "Not enough runs yet.",
                 "text": "After four outdoor runs this compares your first ones with your latest."}]
    k = 3 if len(rows) < 8 else 4
    early, late = rows[:k], rows[-k:]
    e, l_ = window_stats(early), window_stats(late)
    items = []
    if e["running_hr"] and l_["running_hr"]:
        d = round(e["running_hr"] - l_["running_hr"])
        if d >= 3:
            items.append({"tone": "good", "title": "You’re running at the right effort now.",
                          "text": f"Running HR fell from about {round(e['running_hr'])} in your "
                                  f"first {k} runs to about {round(l_['running_hr'])} in your latest {k}."})
        elif d <= -3:
            items.append({"tone": "bad", "title": "Running HR has crept up.",
                          "text": f"About {round(l_['running_hr'])} lately against "
                                  f"{round(e['running_hr'])} at the start. Slow the run blocks down."})
    if e["above_s"] is not None and l_["above_s"] is not None:
        if e["above_s"] - l_["above_s"] >= 30:
            items.append({"tone": "good", "title": f"Much less time above {ceiling}.",
                          "text": f"From about {_mmss(e['above_s'])} a run to "
                                  f"{_mmss(l_['above_s'])}."})
        elif l_["above_s"] - e["above_s"] >= 30:
            items.append({"tone": "bad", "title": f"More time above {ceiling} lately.",
                          "text": f"About {_mmss(l_['above_s'])} a run against {_mmss(e['above_s'])}."})
    if e["running_min"] and l_["running_min"] and l_["running_min"] - e["running_min"] >= 2:
        items.append({"tone": "good", "title": "You run for longer in total.",
                      "text": f"About {l_['running_min']:.0f} min of running a session, up from "
                              f"{e['running_min']:.0f}."})
    if e["pace"] and l_["pace"] and l_["pace"] - e["pace"] >= 20:
        items.append({"tone": "neutral", "title": "What can’t be measured yet: aerobic fitness.",
                      "text": f"You slowed down on purpose ({_pace(e['pace'])} → {_pace(l_['pace'])} /km) "
                              "to keep the heart rate low, so pace can't show fitness yet. Watch for "
                              "the same pace at a lower HR over the next 4–6 weeks."})
    elif e["pace"] and l_["pace"] and e["running_hr"] and l_["running_hr"] \
            and e["pace"] - l_["pace"] >= 10 and l_["running_hr"] <= e["running_hr"]:
        items.append({"tone": "good", "title": "Faster at a lower heart rate.",
                      "text": f"{_pace(e['pace'])} → {_pace(l_['pace'])} /km. That is aerobic fitness."})
    if not items:
        items.append({"tone": "neutral", "title": "Holding steady.",
                      "text": "No clear change between your first and latest runs yet."})
    return items


def overview_checks(*, spike_list, pause_list, lock_s, above_s, ceiling, blocks) -> list[dict]:
    """What looked unusual in this run, in words. Flags only: nothing is removed."""
    items = []
    for s in spike_list:
        items.append({
            "tone": "warn",
            "title": f"The jump to {s['to']} was almost certainly a sensor glitch.",
            "text": f"At {_mmss(s['at_s'])} your HR went from {s['from']} to {s['to']} in about "
                    f"{s['seconds']} s while pace and cadence (about {s['cadence']} steps a minute) "
                    "stayed the same. A real heart doesn't do that at a steady effort. If it happens "
                    "again, ease off for 20 s: if it drops back fast, it was the watch. Wear it a "
                    "finger's width above the wrist bone, snug.",
        })
    if lock_s >= LOCK_MIN_S:
        items.append({"tone": "warn", "title": "Heart rate may have locked onto your cadence.",
                      "text": f"For {_mmss(lock_s)} the HR matched your step rate. The optical "
                              "sensor sometimes reads arm swing instead of pulse; a snugger strap helps."})
    for p in pause_list:
        hb, ha = p.get("hr_before"), p.get("hr_after")
        items.append({"tone": "neutral", "title": "The pause was fine.",
                      "text": f"The watch was paused for {_mmss(p['duration_s'])} at {_mmss(p['at_s'])}"
                              + (f" and your HR came down from {hb} to {ha}." if hb and ha else ".")
                              + " That only gives the next block a cooler start."})
    if above_s:
        peak_blocks = [b for b in blocks if b["kind"] == "run" and (b.get("hr_max") or 0) > ceiling]
        items.append({"tone": "bad" if above_s > 60 else "neutral",
                      "title": f"{_mmss(above_s)} above {ceiling} while running.",
                      "text": (f"In {len(peak_blocks)} block{'s' if len(peak_blocks) != 1 else ''}. "
                               if peak_blocks else "") + "Slow the start of each block a little."})
    if not items:
        items.append({"tone": "good", "title": "Nothing unusual.",
                      "text": "No sensor jumps, no pauses" + (
                          ", and heart rate stayed under your ceiling." if above_s == 0 else ".")})
    return items
