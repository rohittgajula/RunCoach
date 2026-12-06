"""Plan → "Refresh plan": the pure rules and the preview / apply API."""

import datetime as dt

from apps.planning.models import PlannedWorkout
from planning import edit as rules
from planning import refresh
from tests.r7_helpers import make_workout, run_walk_steps, tomorrow

CTX = refresh.Context(easy_low=130, easy_high=148, ceiling=155)
TODAY = dt.date(2026, 12, 6)


def run(day, *, share=0.1, hr=135, longest=600, running=1200, planned=1200, free=False):
    return refresh.Run(date=TODAY - dt.timedelta(days=day), running_s=running,
                       longest_s=longest, running_hr=hr, hard_share=share,
                       planned_run_s=planned, free_run=free)


def interval_steps():
    return [{"kind": "warmup", "duration_s": 300, "intensity": "walk", "label": "Walk warm-up"},
            {"kind": "run", "duration_s": 300, "intensity": "easy", "label": "Easy jog 5:00",
             "hr_min": 130, "hr_max": 148},
            {"kind": "interval", "duration_s": 90, "intensity": "hard", "label": "Rep 1/3",
             "hr_min": 155, "hr_max": 173},
            {"kind": "recovery", "duration_s": 120, "intensity": "walk", "label": "Walk 2:00"},
            {"kind": "interval", "duration_s": 90, "intensity": "hard", "label": "Rep 2/3",
             "hr_min": 155, "hr_max": 173},
            {"kind": "cooldown", "duration_s": 270, "intensity": "easy", "label": "Easy jog 4:30",
             "hr_min": 130, "hr_max": 148}]


def session(i, days, kind="RUN_WALK", steps=None, edited=False):
    return refresh.Session(id=i, date=TODAY + dt.timedelta(days=days), kind=kind,
                           title="23m run/walk", steps=steps or run_walk_steps(), edited=edited)


# --- assess ------------------------------------------------------------------------------

def test_hot_runs_hold_and_overshoot_is_noted():
    v = refresh.assess([run(5), run(3), run(0, share=0.48, hr=141, longest=1188,
                                           running=2334, planned=1260)], CTX)
    assert v["state"] == "hold"
    titles = [f["title"] for f in v["findings"]]
    assert any("48% in Zone 3" in t for t in titles)
    assert any(t.startswith("Longest unbroken run: 19:48") for t in titles)
    assert any("plan had 21:00" in t for t in titles)


def test_three_easy_complete_runs_progress():
    v = refresh.assess([run(6), run(4), run(2)], CTX)
    assert v["state"] == "progress"


def test_incomplete_run_is_not_progress_but_free_run_counts():
    assert refresh.assess([run(6), run(4), run(2, running=900)], CTX)["state"] == "on_track"
    assert refresh.assess([run(6), run(4), run(2, running=900, free=True)], CTX)["state"] \
        == "progress"


def test_missed_runs_or_bad_pain_ease():
    ctx = refresh.Context(easy_low=130, easy_high=148, ceiling=155, missed=2)
    assert refresh.assess([], ctx)["state"] == "ease"
    ctx = refresh.Context(easy_low=130, easy_high=148, ceiling=155, pain="bad", pain_label="calf")
    assert refresh.assess([run(2)], ctx)["state"] == "ease"


def test_no_runs_is_on_track():
    assert refresh.assess([], CTX)["headline"] == "No recent runs to go on"


# --- propose -----------------------------------------------------------------------------

def test_hold_swaps_intervals_for_easy_and_strides():
    out = refresh.propose([session(1, 3), session(2, 5, "INTERVALS", interval_steps())],
                          "hold", CTX, TODAY)
    assert [c["workout_id"] for c in out["changes"]] == [2]
    c = out["changes"][0]
    assert c["action"] == "swap_easy" and c["new_kind"] == "RUN_WALK"
    assert c["value_s"] == 750 and (c["min_s"], c["max_s"]) == (480, 1500)
    assert "4 × (Run 3:00 + Walk 1:30)" in c["after"]["summary"]
    assert "4 × (Stride 20s + Walk 1:10)" in c["after"]["summary"]
    assert c["after"]["title"].endswith("run/walk + strides")
    assert all(s.get("hr_max") in (None, 148) for s in c["steps"] if s["kind"] == "run")


def test_progress_lengthens_next_week_only_and_keeps_intervals():
    out = refresh.propose([session(1, 2), session(2, 9), session(3, 4, "INTERVALS",
                                                                 interval_steps())],
                          "progress", CTX, TODAY)
    assert [c["workout_id"] for c in out["changes"]] == [1]
    c = out["changes"][0]
    assert c["action"] == "lengthen" and c["after"]["run_s"] == c["value_s"] > 720


def test_ease_shortens_and_edited_sessions_are_kept():
    out = refresh.propose([session(1, 2), session(2, 4, edited=True)], "ease", CTX, TODAY)
    assert [c["action"] for c in out["changes"]] == ["shorten"]
    assert out["changes"][0]["after"]["run_s"] < 720
    assert out["kept"][0]["workout_id"] == 2


def test_outside_window_and_today_are_left():
    out = refresh.propose([session(1, 0), session(2, 15)], "ease", CTX, TODAY)
    assert out["changes"] == []


def test_on_track_changes_nothing():
    assert refresh.propose([session(1, 2)], "on_track", CTX, TODAY)["changes"] == []


def test_athlete_value_is_clamped():
    s = session(2, 5, "INTERVALS", interval_steps())
    c = refresh.change_for(s, "hold", CTX, TODAY, value_s=60 * 60)
    assert c["value_s"] == refresh.SWAP_MAX_S
    c = refresh.change_for(s, "hold", CTX, TODAY, value_s=10 * 60)
    assert c["value_s"] == 600 and "Run 2:30" in c["after"]["summary"]


# --- API ----------------------------------------------------------------------------------

def test_preview_saves_nothing(api, athlete):
    w = make_workout(athlete, tomorrow(athlete, 2), kind="INTERVALS", steps=interval_steps())
    body = api.get("/api/plan/refresh/").json()
    assert body["has_plan"] is True and body["state"] in ("on_track", "hold")
    assert [c["workout_id"] for c in body["changes"]] == [w.pk]
    assert "steps" not in body["changes"][0]
    w.refresh_from_db()
    assert w.kind == "INTERVALS" and w.edited_by == ""


def test_apply_swaps_with_chosen_time_and_undo_restores(api, athlete):
    w = make_workout(athlete, tomorrow(athlete, 2), kind="INTERVALS", steps=interval_steps())
    r = api.post("/api/plan/refresh/apply/", {"changes": [{"workout_id": w.pk, "value_s": 840}]},
                 format="json")
    assert r.status_code == 200, r.json()
    assert [c["workout_id"] for c in r.json()["applied"]] == [w.pk] and not r.json()["failed"]
    w.refresh_from_db()
    assert w.kind == "RUN_WALK" and w.edited_by == "user" and w.target_zone == "Z2"
    assert rules.run_s(w.steps) == 840 + refresh.STRIDES * refresh.STRIDE_S
    assert w.pre_edit["kind"] == "INTERVALS" and w.title.endswith("+ strides")
    assert "130–148" in w.description or "130" in w.description
    # The edit is an ordinary one: "Undo my edits" brings the intervals back.
    assert api.post(f"/api/workouts/{w.pk}/edit/undo/").status_code == 200
    w.refresh_from_db()
    assert w.kind == "INTERVALS" and w.steps == interval_steps()


def test_apply_refuses_edited_or_unknown(api, athlete):
    w = make_workout(athlete, tomorrow(athlete, 2), kind="INTERVALS", steps=interval_steps())
    PlannedWorkout.objects.filter(pk=w.pk).update(edited_by="user")
    body = api.post("/api/plan/refresh/apply/",
                    {"changes": [{"workout_id": w.pk}, {"workout_id": 999999}]},
                    format="json").json()
    assert body["applied"] == [] and len(body["failed"]) == 2


def test_apply_needs_a_list(api, athlete):
    assert api.post("/api/plan/refresh/apply/", {"changes": []}, format="json").status_code == 400
    assert api.post("/api/plan/refresh/apply/", {}, format="json").status_code == 400


def test_other_athletes_session_is_not_touched(api, athlete, django_user_model):
    from apps.athletes.models import Athlete

    other_user = django_user_model.objects.create_user(username="other", password="x" * 12)
    other = Athlete.objects.get(user=other_user) if Athlete.objects.filter(user=other_user) \
        .exists() else Athlete.objects.create(user=other_user)
    w = make_workout(other, tomorrow(other, 2), kind="INTERVALS", steps=interval_steps())
    body = api.post("/api/plan/refresh/apply/", {"changes": [{"workout_id": w.pk}]},
                    format="json").json()
    assert body["applied"] == []
    w.refresh_from_db()
    assert w.kind == "INTERVALS"


def test_preview_with_chosen_values(api, athlete):
    w = make_workout(athlete, tomorrow(athlete, 2), kind="INTERVALS", steps=interval_steps())
    body = api.get(f"/api/plan/refresh/?values={w.pk}:600,x:y").json()
    c = body["changes"][0]
    assert c["value_s"] == 600 and c["proposed_s"] == 750
    assert "4 × (Run 2:30 + Walk 1:30)" in c["after"]["summary"]
