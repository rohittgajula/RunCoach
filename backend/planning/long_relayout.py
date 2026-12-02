"""Re-lay out long runs saved with the old layout: all the running split into equal
blocks of the continuous target, so 21 min became 10:30 + 22 min walk + 10:30.

Pure: works on stored step dicts. Totals, warm-up, cool-down and every step's HR and
pace targets are kept; only the run / walk blocks in the middle are rearranged with
the same layout new plans get (planning.workouts._long_blocks)."""

from __future__ import annotations

from .workouts import BLOCK_GRID_S, LONG_WALK_GAP_MAX_S, Bands, _Builder, _long_blocks, _m


def needs_relayout(steps: list[dict]) -> bool:
    runs = [s for s in steps if s.get("kind") == "run"]
    mids = [s for s in steps if s.get("kind") == "walk"]
    if len(runs) < 2 or any(s.get("target") for s in steps):
        return False
    if any(s.get("kind") not in ("warmup", "run", "walk", "cooldown") for s in steps):
        return False
    sizes = [s["duration_s"] for s in runs]
    equal = max(sizes) - min(sizes) <= BLOCK_GRID_S
    return equal and (max(sizes) >= 600 or max(s["duration_s"] for s in mids) > LONG_WALK_GAP_MAX_S)


def relayout_long_steps(steps: list[dict]) -> list[dict] | None:
    """New steps, or None when this session doesn't have the old layout."""
    if not needs_relayout(steps):
        return None
    runs = [s for s in steps if s["kind"] == "run"]
    run_s = sum(s["duration_s"] for s in runs)
    mid = sum(s["duration_s"] for s in steps if s["kind"] == "walk")
    target = max(s["duration_s"] for s in runs)
    b = _Builder(Bands(easy_pace=None))
    left = _long_blocks(b, run_s, mid, target)
    run_tpl = {k: v for k, v in runs[0].items() if k not in ("duration_s", "label")}
    walk_tpl = {k: v for k, v in next(s for s in steps if s["kind"] == "walk").items()
                if k not in ("duration_s", "label")}
    middle = [{**(run_tpl if s.kind == "run" else walk_tpl),
               "duration_s": s.duration_s, "label": s.label} for s in b.steps]
    head = [s for s in steps if s["kind"] == "warmup"]
    tail = [dict(s) for s in steps if s["kind"] == "cooldown"]
    if left and tail:
        tail[-1]["duration_s"] += left
    return [dict(s) for s in head] + middle + tail


def relayout_description(steps: list[dict], old: str) -> str:
    runs = [s for s in steps if s["kind"] == "run"]
    long = next((s for s in runs if s["label"].endswith("unbroken")), None)
    if not long:
        return old
    first = (f"One unbroken {_m(long['duration_s'])} run, plus {len(runs) - 1} shorter block"
             + ("s" if len(runs) > 2 else "") + " with walks between.")
    effort = old[old.find("Effort:"):] if "Effort:" in old else ""
    return " ".join(p for p in (first, effort) if p)
