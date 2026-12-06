"""Plan → "Refresh plan": read the last runs, propose changes to the next two weeks.

Pure — no Django. The athlete sees every proposed change before anything is saved,
can switch each one off and adjust its running time, and the app applies the rest
through the normal workout edit (validation, "Undo my edits", watch re-send).

What the last runs decide (`assess`):

* **ease**: a bad pain report, or two or more missed runs in the last fortnight →
  the next fortnight's runs get shorter (85 % of the running) and hard sessions
  become easy ones.
* **hold**: the runs are going too hot (35 %+ of the time in Zone 3 or higher, or
  running HR above the easy range), a pain worth watching, or the last run went far
  past the plan → lengths stay as planned; hard sessions become easy + strides,
  because the base is not ready for them.
* **progress**: the last three runs were all easy, complete and in range → the next
  week's run/walk and easy sessions get 10 % more running.
* **on_track**: none of the above → nothing to change.

Sessions the athlete edited are never touched (they are listed as kept).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from planning import edit as rules

from .garmin_workout import group_repeats

WINDOW_DAYS = 14
PROGRESS_DAYS = 7
HARD_KINDS = frozenset({"INTERVALS", "TEMPO"})
CHANGEABLE = frozenset({"EASY", "RUN_WALK", "LONG"}) | HARD_KINDS
EXTENDABLE = frozenset({"EASY", "RUN_WALK"})

HOT_SHARE = 0.35
EASY_SHARE = 0.20
COMPLETE = 0.90
OVERSHOOT = 1.4
MISSED_EASE = 2
PROGRESS = 0.10
EASE = 0.85
GRID = 30

SWAP_REPS = 4
STRIDES = 4
STRIDE_S = 20
STRIDE_WALK_S = 70
SWAP_WALK_S = 90
SWAP_MIN_S = 8 * 60
SWAP_MAX_S = 25 * 60


@dataclass(frozen=True)
class Run:
    date: dt.date
    running_s: int
    longest_s: int
    running_hr: int | None = None
    hard_share: float | None = None       # time in Z3+ / all zoned time
    planned_run_s: int | None = None      # the plan session it completed, if any
    free_run: bool = False


@dataclass(frozen=True)
class Session:
    id: int
    date: dt.date
    kind: str
    title: str
    steps: list
    edited: bool = False


@dataclass(frozen=True)
class Context:
    easy_low: int
    easy_high: int
    ceiling: int
    pain: str | None = None               # None | "watch" | "bad"
    pain_label: str | None = None
    missed: int = 0                       # run sessions missed in the last 14 days


def _mins(seconds: float) -> str:
    return rules.clock(int(round(seconds)))


def _grid(seconds: float) -> int:
    return int(round(seconds / GRID)) * GRID


# --- what the last runs say ----------------------------------------------------------

def _good(run: Run, ctx: Context) -> bool:
    if run.hard_share is None or run.hard_share > EASY_SHARE:
        return False
    if run.running_hr and run.running_hr > ctx.easy_high:
        return False
    if run.planned_run_s and not run.free_run and run.running_s < COMPLETE * run.planned_run_s:
        return False
    return True


def assess(runs: list[Run], ctx: Context) -> dict:
    """{state, headline, findings: [{tone, title, text}]}. `runs` newest last."""
    findings: list[dict] = []
    last = runs[-1] if runs else None
    recent = runs[-2:]
    hot_runs = [r for r in recent if (r.hard_share or 0) >= HOT_SHARE
                or (r.running_hr and r.running_hr > ctx.easy_high)]
    overshoot = bool(last and last.planned_run_s
                     and last.running_s > OVERSHOOT * last.planned_run_s)

    if last:
        before = [r.longest_s for r in runs[:-1]]
        best = max(before) if before else 0
        if best and last.longest_s > best * 1.15:
            findings.append({"tone": "good", "title": f"Longest unbroken run: {_mins(last.longest_s)}",
                             "text": f"Up from {_mins(best)} before. Your legs and heart can "
                                     "already hold more than most planned blocks."})
        if last.hard_share is not None:
            pct = round(last.hard_share * 100)
            if last.hard_share >= HOT_SHARE:
                findings.append({"tone": "bad", "title": f"Last run: {pct}% in Zone 3 or higher",
                                 "text": "Too hot for base building. The fitness you want comes "
                                         f"from running at {ctx.easy_low}–{ctx.easy_high}."})
            elif last.hard_share <= EASY_SHARE:
                findings.append({"tone": "good", "title": f"Last run stayed easy ({pct}% Zone 3+)",
                                 "text": "That is the mix that builds a base."})
        hrs = [r.running_hr for r in runs[:-1] if r.running_hr]
        if last.running_hr and hrs:
            d = round(last.running_hr - sum(hrs) / len(hrs))
            if d >= 5:
                findings.append({"tone": "bad", "title": f"Running HR {d} bpm above your recent runs",
                                 "text": "Usually a faster pace or a longer stretch."})
            elif d <= -3:
                findings.append({"tone": "good", "title": f"Running HR {-d} bpm below your recent runs",
                                 "text": "Same effort costing less: the base is building."})
        if overshoot:
            findings.append({"tone": "neutral",
                             "title": f"Last run: {_mins(last.running_s)} running, plan had "
                                      f"{_mins(last.planned_run_s)}",
                             "text": "A big jump. The next sessions stay as planned so it can "
                                     "sink in, rather than adding more."})
    if ctx.missed:
        findings.append({"tone": "bad" if ctx.missed >= MISSED_EASE else "neutral",
                         "title": f"{ctx.missed} run{'s' if ctx.missed > 1 else ''} missed "
                                  "in the last two weeks",
                         "text": "The plan should match what you are actually managing."})
    if ctx.pain:
        findings.append({"tone": "bad", "title": f"Pain reported: {ctx.pain_label or 'yes'}",
                         "text": "Running less for a while is the safe call."})

    if ctx.pain == "bad" or ctx.missed >= MISSED_EASE:
        state, headline = "ease", "Ease off for two weeks"
    elif hot_runs or overshoot or ctx.pain == "watch":
        state, headline = "hold", "Hold the lengths, keep it easy"
    elif len(runs) >= 3 and all(_good(r, ctx) for r in runs[-3:]):
        state, headline = "progress", "Ready for a little more"
        findings.append({"tone": "good", "title": "Last three runs easy and complete",
                         "text": "Your run/walk sessions next week get 10% more running."})
    else:
        state, headline = "on_track", "Your plan fits"
    if not runs and state != "ease":
        state, headline = "on_track", "No recent runs to go on"
    advice = {
        "ease": "Shorter sessions for two weeks. Easy effort only; stop if the pain comes back.",
        "hold": f"Run the next sessions as planned, but slower: stay at {ctx.easy_low}–"
                f"{ctx.easy_high} and walk if you pass {ctx.ceiling}. Longer blocks come "
                "once the same runs sit lower.",
        "progress": f"Keep the same easy effort ({ctx.easy_low}–{ctx.easy_high}) for the "
                    "extra minutes.",
        "on_track": "Keep running the plan as it is.",
    }[state]
    return {"state": state, "headline": headline, "advice": advice, "findings": findings}


# --- the changes ----------------------------------------------------------------------

def swap_steps(run_total: int, ctx: Context) -> list[dict]:
    """An easy run/walk with `run_total` seconds of running, then strides (edit items)."""
    block = max(60, _grid(run_total / SWAP_REPS))
    easy = {"kind": "run", "intensity": "easy", "duration_s": block,
            "hr_low": ctx.easy_low, "hr_high": ctx.easy_high}
    return [
        {"kind": "warmup", "intensity": "walk", "duration_s": 300},
        {"repeat": SWAP_REPS, "steps": [easy, {"kind": "walk", "duration_s": SWAP_WALK_S}]},
        {"repeat": STRIDES, "steps": [
            {"kind": "strides", "duration_s": STRIDE_S, "target": "none",
             "note": "quick and relaxed, not a sprint"},
            {"kind": "walk", "duration_s": STRIDE_WALK_S}]},
        {"kind": "cooldown", "intensity": "walk", "duration_s": 180},
    ]


def _step_text(step: dict) -> str:
    label = str(step.get("label") or "").split(" · ")[0] or "Step"
    if not any(ch.isdigit() for ch in label):
        label = f"{label} {rules.clock(int(step.get('duration_s') or 0))}"
    return label


def describe(steps: list[dict]) -> str:
    """"Walk warm-up 5:00 · 4 × (Run 3:30 + Walk 1:30) · Walk cool-down 3:00"."""
    parts = []
    for n, block in group_repeats([s for s in steps if (s.get("duration_s") or 0) > 0]):
        labels = [_step_text(s) for s in block]
        inner = " + ".join(labels)
        parts.append(inner if n == 1 else f"{n} × ({inner})" if len(labels) > 1 else f"{n} × {inner}")
    return " · ".join(parts)


def _brief(title: str, steps: list[dict]) -> dict:
    return {"title": title, "duration_s": rules.total_s(steps), "run_s": rules.run_s(steps),
            "summary": describe(steps)}


def build(session: Session, action: str, value_s: int, ctx: Context) -> tuple[list[dict], str, str]:
    """(stored steps, new title, new kind) for one change at `value_s` running seconds.
    Raises rules.EditError when the steps can't be made."""
    if action == "swap_easy":
        steps = rules.expand(swap_steps(value_s, ctx), rules.Limits())
        return steps, f"{round(rules.total_s(steps) / 60)}m run/walk + strides", "RUN_WALK"
    delta = _grid(value_s - rules.run_s(session.steps))
    steps = rules.add_seconds(session.steps, delta, "run") if delta else list(session.steps)
    return steps, rules.retitle(session.title, rules.total_s(steps)), session.kind


def _bounds(action: str, run_now: int) -> tuple[int, int]:
    if action == "swap_easy":
        return SWAP_MIN_S, SWAP_MAX_S
    return max(5 * 60, _grid(run_now * 0.5)), _grid(run_now * 1.3)


def change_for(session: Session, state: str, ctx: Context, today: dt.date,
               value_s: int | None = None) -> dict | None:
    """The proposed change for one session (or None). `value_s` = the athlete's own
    running time for it, clamped to the allowed range."""
    run_now = rules.run_s(session.steps)
    if session.kind in HARD_KINDS and state != "progress":
        action = "swap_easy"
        proposed = min(SWAP_MAX_S, max(SWAP_MIN_S, _grid(max(run_now, 12 * 60))))
        reason = ("Hard repeats while your easy runs still go into Zone 3 add strain without "
                  "building base. Easy running plus four short strides keeps some speed.")
    elif state == "ease" and session.kind in CHANGEABLE and run_now >= 6 * 60:
        action = "shorten"
        proposed = _grid(run_now * EASE)
        reason = "Shorter while you get back on track."
    elif (state == "progress" and session.kind in EXTENDABLE
          and (session.date - today).days <= PROGRESS_DAYS and run_now > 0):
        action = "lengthen"
        proposed = _grid(run_now * (1 + PROGRESS))
        if proposed - run_now < 60:
            proposed = run_now + 60
        reason = "Your last three runs were easy and complete, so a little more running."
    else:
        return None
    low, high = _bounds(action, run_now)
    chosen = proposed if value_s is None else min(high, max(low, _grid(value_s)))
    try:
        steps, title, kind = build(session, action, chosen, ctx)
    except rules.EditError:
        return None
    if steps == session.steps and kind == session.kind:
        return None
    return {"workout_id": session.id, "date": session.date.isoformat(), "kind": session.kind,
            "new_kind": kind, "action": action, "reason": reason,
            "proposed_s": proposed, "value_s": chosen, "min_s": low, "max_s": high,
            "before": _brief(session.title, session.steps), "after": _brief(title, steps),
            "steps": steps}


def propose(sessions: list[Session], state: str, ctx: Context, today: dt.date,
            values: dict[int, int] | None = None) -> dict:
    """{changes, kept}: what Refresh would change in the window, and what it leaves.
    `values`: {workout_id: running seconds} the athlete chose (previewed, clamped)."""
    changes, kept = [], []
    end = today + dt.timedelta(days=WINDOW_DAYS)
    for s in sorted(sessions, key=lambda s: s.date):
        if not (today < s.date <= end) or s.kind not in CHANGEABLE:
            continue
        if s.edited:
            if s.kind in HARD_KINDS or state in ("ease", "progress"):
                kept.append({"workout_id": s.id, "date": s.date.isoformat(), "title": s.title,
                             "reason": "You edited this one, so Refresh leaves it."})
            continue
        c = change_for(s, state, ctx, today, (values or {}).get(s.id))
        if c:
            changes.append(c)
    return {"changes": changes, "kept": kept,
            "window": {"start": (today + dt.timedelta(days=1)).isoformat(),
                       "end": end.isoformat()}}
