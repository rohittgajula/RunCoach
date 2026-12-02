"""The long run: one unbroken block of the continuous target, shorter blocks around
it, walks spread out — not all the running cut into target-sized blocks."""

import datetime as dt

import pytest

from planning.generator import Session
from planning.long_relayout import needs_relayout, relayout_long_steps
from planning.workouts import LONG_WALK_GAP_MAX_S, Bands, build_workout

BANDS = Bands(easy_pace=(600, 645), hr_easy=(130, 148))


def _long(run_min, walk_min, target_s):
    return build_workout(Session(dt.date(2026, 12, 6), "LONG", run_min, walk_min, 0, "", "",
                                 continuous_target_s=target_s), BANDS, "BASE")


def test_one_unbroken_block_and_shorter_ones():
    w = _long(21, 32, 630)
    runs = [s.duration_s for s in w.steps if s.kind == "run"]
    walks = [s.duration_s for s in w.steps if s.kind == "walk"]
    assert runs.count(630) == 1 and max(runs) == 630 and runs[0] < 630
    assert sum(runs) == 21 * 60 and sum(s.duration_s for s in w.steps) == 53 * 60
    assert max(walks) <= LONG_WALK_GAP_MAX_S
    assert w.description.startswith("One unbroken 10:30 run")


@pytest.mark.parametrize("run,walk,target", [(23, 19, 690), (30, 25, 900), (43, 35, 1290),
                                             (12, 12, 300), (15, 2, 600), (40, 0, 1200)])
def test_totals_hold_and_target_appears_once(run, walk, target):
    w = _long(run, walk, target)
    runs = [s.duration_s for s in w.steps if s.kind == "run"]
    assert sum(s.duration_s for s in w.steps) == (run + walk) * 60
    assert sum(runs) == run * 60
    assert max(runs) == min(run * 60, target) or len(runs) == 1


OLD = [{"kind": "warmup", "duration_s": 300, "intensity": "walk", "label": "Walk warm-up"},
       {"kind": "run", "duration_s": 630, "intensity": "easy", "label": "Run 10:30",
        "hr_min": 130, "hr_max": 148, "pace_min_s": 600, "pace_max_s": 645},
       {"kind": "walk", "duration_s": 1320, "intensity": "walk", "label": "Walk 22:00",
        "hr_min": None, "hr_max": None},
       {"kind": "run", "duration_s": 630, "intensity": "easy", "label": "Run 10:30",
        "hr_min": 130, "hr_max": 148, "pace_min_s": 600, "pace_max_s": 645},
       {"kind": "cooldown", "duration_s": 300, "intensity": "walk", "label": "Walk cool-down"}]


def test_saved_old_layout_is_relaid_keeping_targets():
    new = relayout_long_steps(OLD)
    assert sum(s["duration_s"] for s in new) == sum(s["duration_s"] for s in OLD)
    runs = [s for s in new if s["kind"] == "run"]
    assert sum(s["duration_s"] for s in runs) == 1260
    assert [s["duration_s"] for s in runs].count(630) == 1
    assert all(s["hr_max"] == 148 and s["pace_max_s"] == 645 for s in runs)
    assert new[0] == OLD[0] and new[-1] == OLD[-1]


def test_short_old_style_and_edited_sessions_are_left_alone():
    short = [OLD[0], dict(OLD[1], duration_s=300), dict(OLD[2], duration_s=360),
             dict(OLD[1], duration_s=300), OLD[4]]
    assert not needs_relayout(short)
    assert relayout_long_steps([OLD[0], dict(OLD[1], target="hr"), OLD[2], OLD[3], OLD[4]]) is None
    assert relayout_long_steps(relayout_long_steps(OLD)) is None   # idempotent
