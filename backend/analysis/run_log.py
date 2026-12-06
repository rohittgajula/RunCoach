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


def free_run_review(this: dict, history: list[dict], ceiling: int, blocks: list[dict]) -> dict:
    """A run he took his own way ("plan not followed"): what was better and what was
    worse than his own runs so far. `history` = earlier runs only (this one left out)."""
    before = [r for r in history if r["id"] != this["id"] and r["started"] < this["started"]]
    positives, negatives = [], []
    if not before:
        return {"positives": [], "negatives": [], "runs_compared": 0,
                "verdict": "Nothing earlier to compare with yet."}
    avg = window_stats(before)
    n = len(before)
    span = f"your {n} earlier run{'s' if n != 1 else ''}"

    longest, best = this.get("longest_min") or 0, max((r["longest_min"] or 0) for r in before)
    if longest > best:
        positives.append({"title": f"Longest run without a walk: {longest:.1f} min.",
                          "text": f"Your best before was {best:.1f} min. That is the number the "
                                  "whole plan is building, and you moved it yourself."})
    elif avg["longest_min"] and longest >= avg["longest_min"] * 1.3:
        positives.append({"title": f"A long unbroken stretch: {longest:.1f} min.",
                          "text": f"Your usual longest stretch is {avg['longest_min']:.1f} min."})

    total = this.get("running_min") or 0
    if avg["running_min"] and total >= avg["running_min"] * 1.2:
        positives.append({"title": f"{total:.0f} min of running in total.",
                          "text": f"About {avg['running_min']:.0f} min is usual for {span}."})
    elif avg["running_min"] and total <= avg["running_min"] * 0.7:
        negatives.append({"title": f"Only {total:.0f} min of running.",
                          "text": f"About {avg['running_min']:.0f} min is usual."})

    hr, avg_hr = this.get("running_hr"), avg["running_hr"]
    pace, avg_pace = this.get("pace"), avg["pace"]
    if hr and avg_hr:
        d = round(hr - avg_hr)
        if d >= 4:
            negatives.append({"title": f"Running HR {d} bpm above your usual ({round(hr)} vs {round(avg_hr)}).",
                              "text": "Longer stretches cost more: HR keeps rising the longer you run "
                                      "without a break. Fine now and then; not every run."})
        elif d <= -2:
            positives.append({"title": f"Running HR {abs(d)} bpm below your usual.",
                              "text": f"{round(hr)} against {round(avg_hr)}."})
    if pace and avg_pace and hr and avg_hr:
        if avg_pace - pace >= 10 and hr <= avg_hr + 2:
            positives.append({"title": f"Faster ({_pace(pace)} /km vs {_pace(avg_pace)}) at about the same HR.",
                              "text": "Same effort, more speed: that is fitness arriving."})
        elif pace - avg_pace >= 15 and hr >= avg_hr:
            negatives.append({"title": f"Slower ({_pace(pace)} /km vs {_pace(avg_pace)}) at the same or higher HR.",
                              "text": "Usually tiredness, heat or a short night, not lost fitness."})

    above, avg_above = this.get("above_s"), avg["above_s"]
    if above is not None and avg_above is not None:
        if above - avg_above >= 60:
            negatives.append({"title": f"{_mmss(above)} above your ceiling of {ceiling}.",
                              "text": f"Your usual is {_mmss(avg_above)}. Most of it comes late in "
                                      "long stretches; slow down a little as HR nears the ceiling."})
        elif above <= avg_above and above < 60:
            positives.append({"title": f"Hardly any time above {ceiling}.",
                              "text": f"{_mmss(above)} today."})

    runs = [b for b in blocks if b.get("kind") == "run"]
    long_block = max(runs, key=lambda b: b["duration_s"], default=None)
    if long_block and long_block["duration_s"] >= 300 and long_block.get("hr_start") \
            and long_block.get("hr_end"):
        climb = long_block["hr_end"] - long_block["hr_start"]
        mins = long_block["duration_s"] / 60
        if long_block["hr_end"] > ceiling:
            negatives.append({"title": f"HR drifted {long_block['hr_start']}→{long_block['hr_end']} "
                                       f"over the {mins:.0f}-min stretch.",
                              "text": f"It ended above {ceiling}. That climb is normal (cardiac drift); "
                                      "to keep the stretch easy, slow down as it rises rather than stopping."})
        elif climb <= 15:
            positives.append({"title": f"HR stayed steady over the {mins:.0f}-min stretch.",
                              "text": f"{long_block['hr_start']}→{long_block['hr_end']}: a well-judged pace."})

    if positives and not negatives:
        verdict = "Better than your usual on every count that changed."
    elif positives and negatives:
        verdict = "A step forward, with a cost. Both are below."
    elif negatives:
        verdict = "Harder than your usual runs, without a gain to show for it this time."
    else:
        verdict = "Much like your usual runs."
    return {"positives": positives, "negatives": negatives, "runs_compared": n, "verdict": verdict}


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


# --- Coach notes: what happened block by block, what came before, what to change ----

PACE_JUMP = 0.07          # a run block 7 %+ faster than the first one
MIN_BLOCK_S = 90          # blocks shorter than this are not compared
CLIMB_BPM = 3             # last 30 s this much above the 30 s before = still climbing
SPORT_WORD = {"cycling": "cycled", "road_biking": "cycled", "indoor_cycling": "cycled",
              "strength_training": "did strength work", "hiking": "hiked",
              "swimming": "swam", "walking": "walked"}


def block_climbing(records: list[dict], start: float, duration: float) -> bool:
    end = start + duration
    last = [r["hr"] for r in records if r.get("hr") and end - 30 <= r["t"] < end]
    before = [r["hr"] for r in records if r.get("hr") and end - 60 <= r["t"] < end - 30]
    return bool(last and before) and mean(last) - mean(before) >= CLIMB_BPM


def coach_notes(runs: list[dict], ceiling: int, context: dict) -> dict:
    """runs: [{n, duration_s, pace, cadence, hr_start, hr_end, hr_max, climbing}] in
    order. context: {prev: {sport, minutes, hours_before, max_hr} | None, start_hour,
    bb_high, sleep_s, awake_s, sleep_score, rhr, rhr_avg}. -> {notes, tips}."""
    notes, tips = [], []
    timed = [r for r in runs if r["duration_s"] >= MIN_BLOCK_S and r.get("pace")]
    ref = timed[0] if timed else None
    jumps = []
    if ref:
        for r in timed[1:]:
            faster = (ref["pace"] - r["pace"]) / ref["pace"]
            if faster >= PACE_JUMP:
                jumps.append((faster, r))
    if jumps:
        faster, r = max(jumps, key=lambda j: j[0])
        cad = ""
        if ref.get("cadence") and r.get("cadence") and abs(r["cadence"] - ref["cadence"]) >= 4:
            cad = f", with quicker steps ({round(ref['cadence'])} → {round(r['cadence'])} a minute)"
        others = [f"Run {j[1]['n']}" for j in jumps if j[1] is not r]
        more = (f" {' and '.join(others)} {'was' if len(others) == 1 else 'were'} faster too."
                if others else "")
        notes.append({
            "tone": "warn",
            "title": f"Run {r['n']} was {round(faster * 100)}% faster than Run {ref['n']}.",
            "text": f"{_pace(ref['pace'])} → {_pace(r['pace'])} per km{cad}, and HR ended at "
                    f"{r['hr_end']} against {ref['hr_end']}.{more} The faster blocks are where "
                    "legs tire first; after a warm-up, running feels easier than it is.",
        })
        tips.append({"title": f"Hold Run {ref['n']}'s speed in every block.",
                     "text": "If it feels too easy, that's correct. Speed isn't the goal right "
                             "now; time on your feet is."})
    steady = [r for r in timed if r.get("hr_end") and r["hr_end"] <= ceiling - 8
              and not r.get("climbing")]
    if steady and (jumps or len(timed) > 1):
        best = min(steady, key=lambda r: (r["hr_end"] - (r["hr_start"] or r["hr_end"]), r["hr_end"]))
        notes.append({"tone": "good", "title": f"Run {best['n']} is the effort to copy.",
                      "text": f"HR {best['hr_start']} → {best['hr_end']} at {_pace(best['pace'])} "
                              "per km, settled rather than climbing. That's exactly right."})
    climbing = [r for r in timed if r.get("climbing") and (r.get("hr_end") or 0) >= ceiling - 10]
    if climbing:
        r = climbing[0]
        notes.append({"tone": "warn", "title": f"HR was still climbing when Run {r['n']} ended.",
                      "text": f"It reached {r['hr_end']}. A block where HR keeps rising is a "
                              "block run a little too fast for today."})
    peak = max((r.get("hr_max") or 0 for r in runs), default=0)
    if peak and peak <= ceiling - 3:
        notes.append({"tone": "neutral",
                      "title": f"Your HR never went above {peak}.",
                      "text": f"That's under your {ceiling} top, so your heart and lungs weren't "
                              "at their limit. If the run felt hard, it was your legs. That's "
                              "normal at this stage: heart and lungs adapt in weeks, legs, "
                              "tendons and bones in months."})

    # Before the run
    prev = context.get("prev")
    if prev:
        word = SPORT_WORD.get(prev["sport"], f"did {prev['sport'].replace('_', ' ')}")
        hr = f", HR up to {prev['max_hr']}" if prev.get("max_hr") else ""
        notes.append({"tone": "neutral",
                      "title": f"You {word} {prev['minutes']} min about {prev['hours_before']} h before.",
                      "text": f"{prev['minutes']} min{hr}. Your legs started this run "
                              "already worked."})
        if prev["sport"] != "walking":
            tips.append({"title": f"Don't {'cycle' if word == 'cycled' else 'train'} the evening before a run.",
                         "text": "Keep it for rest days."})
    bb = context.get("bb_high")
    hour = context.get("start_hour")
    if bb is not None and hour is not None and hour < 11 and bb < 50:
        notes.append({"tone": "warn", "title": f"Body Battery only reached {bb} before the run.",
                      "text": "You started the day half-charged."})
        tips.append({"title": "If Body Battery is under about 30 on a run morning, cut the run "
                              "short or walk it.", "text": ""})
    sleep_s, awake = context.get("sleep_s"), context.get("awake_s") or 0
    score = context.get("sleep_score")
    if sleep_s and ((score is not None and score < 75) or awake >= 45 * 60 or sleep_s < 6.5 * 3600):
        h, m = divmod(round(sleep_s / 60), 60)
        bits = [f"{h} h {m:02d} min"]
        if awake >= 30 * 60:
            bits.append(f"{round(awake / 60)} min of it awake")
        if score is not None:
            bits.append(f"score {score}")
        notes.append({"tone": "neutral", "title": "Sleep was short or broken.",
                      "text": ", ".join(bits) + "."})
    rhr, avg = context.get("rhr"), context.get("rhr_avg")
    if rhr and avg and rhr - avg >= 3:
        notes.append({"tone": "neutral", "title": f"Resting HR was {rhr}, {round(rhr - avg)} above your normal.",
                      "text": "A small sign your body was still recovering."})
    if hour is not None and hour < 7:
        tips.append({"title": "Have a small snack 30–45 minutes before early runs,",
                     "text": "like a banana or toast, if you usually go out without eating."})
    return {"notes": notes, "tips": tips}
