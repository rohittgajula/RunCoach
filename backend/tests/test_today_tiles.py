"""Today tiles (Today + Health merged) and run progress by run type."""

from analysis.run_progress import progress, run_type


def run(day, kind=None, running=720, longest=210, hr=133, pace=660, drift=3.0, z3=0.15):
    tiz = {"Z1": 60, "Z2": round(600 * (1 - z3)), "Z3": round(600 * z3)}
    return {"id": day, "date": f"2026-12-{day:02d}", "kind": kind, "running_s": running,
            "longest_s": longest, "running_hr": hr, "pace_s": pace, "drift": drift,
            "time_in_zone": tiz}


def test_type_from_plan_then_from_length():
    assert run_type({"kind": "LONG", "running_s": 100}, [900]) == "long"
    assert run_type({"kind": "RUN_WALK", "running_s": 3000}, [600]) == "easy"
    assert run_type({"kind": None, "running_s": 1500}, [700, 720, 800]) == "long"
    assert run_type({"kind": None, "running_s": 800}, [700, 720, 800]) == "easy"


def test_long_run_judged_only_against_long_runs():
    runs = [run(1, "LONG", 1500, 580, drift=7), run(2, "RUN_WALK"), run(3, "RUN_WALK"),
            run(6, "LONG", 2340, 1188, hr=140, drift=5, z3=0.48)]
    out = progress(runs)
    long = next(s for s in out["types"] if s["type"] == "long")
    titles = [p["title"] for p in long["points"]]
    assert long["compared_with"] == 1 and long["verdict"] == "Improving"
    assert any(t.startswith("Longest stretch 19:48") for t in titles)
    assert any("min running" in t for t in titles)
    assert any("% in Zone 3 or higher" in t for t in titles)
    # The short run/walks in between never count as "shorter long runs".
    assert out["latest"]["label"] == "Long run"
    assert any(p["tone"] == "bad" for p in out["latest"]["points"])


def test_easy_run_efficiency():
    runs = [run(1, "RUN_WALK", hr=137), run(2, "RUN_WALK", hr=136), run(4, "RUN_WALK", hr=129)]
    easy = progress(runs)["types"][0]
    assert easy["type"] == "easy" and easy["verdict"] == "Improving"
    assert {p["title"].split()[0] for p in easy["points"]} >= {"Running"}
    assert easy["runs"][0]["beats_per_km"] == round(129 * 660 / 60)


def test_first_of_a_type():
    out = progress([run(1, "LONG")])
    assert out["types"][0]["verdict"].startswith("First one")


def test_tiles_api(api, athlete):
    body = api.get("/api/today/tiles/").json()
    keys = [t["key"] for t in body["tiles"]]
    assert keys == ["sleep", "heart", "recovery", "runs", "zones", "load", "activity",
                    "metabolism", "vitals", "stress", "weight", "food", "water", "habits"]
    assert all(t["to"].startswith("/") for t in body["tiles"])
    assert api.get("/api/health/run-progress/").json() == {"latest": None, "types": []}
