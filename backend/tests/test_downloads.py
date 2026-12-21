"""Downloads: one run (md / csv / fit) and the whole running context (md / csv)."""

from __future__ import annotations

import datetime as dt

from apps.activities.models import ActivityRecord
from tests.r6_helpers import make_activity
from tests.r7_helpers import make_workout


def _run(athlete, day):
    a = make_activity(athlete, day, blocks=[{"kind": "walk", "duration_s": 300},
                                            {"kind": "run", "duration_s": 600, "hr_avg": 130},
                                            {"kind": "walk", "duration_s": 120}])
    ActivityRecord.objects.bulk_create([
        ActivityRecord(activity=a, offset_s=i, distance_m=i * 2.0, heart_rate=110 + i // 30,
                       speed_mps=2.0, cadence_spm=150, altitude_m=580, latitude=18.59,
                       longitude=73.74) for i in range(0, 1020, 5)])
    return a


def test_one_run_as_markdown_csv_and_fit(api, athlete):
    a = _run(athlete, athlete.local_today - dt.timedelta(days=1))
    w = make_workout(athlete, a.local_date)
    w.completed_activity = a
    w.save()
    md = api.get(f"/api/activities/{a.pk}/download/?as=md")
    assert md.status_code == 200 and 'attachment; filename="running-' in md["Content-Disposition"]
    text = md.content.decode()
    for part in ("## The plan for this session", "## Blocks", "## Minute by minute",
                 "Beats per km", w.title):
        assert part in text
    assert "18.59" not in text                                     # no GPS in the file
    body = api.get(f"/api/activities/{a.pk}/download/?as=csv").content.decode()
    assert body.splitlines()[0].startswith("seconds,clock_time,distance_m,doing,heart_rate")
    assert ",run," in body and "18.59" not in body
    assert api.get(f"/api/activities/{a.pk}/download/?as=fit").status_code == 404
    assert api.get(f"/api/activities/{a.pk}/download/?as=x").status_code == 400


def test_whole_history_context(api, athlete):
    today = athlete.local_today
    for d in (20, 10, 3):
        _run(athlete, today - dt.timedelta(days=d))
    make_activity(athlete, today - dt.timedelta(days=5), sport="walking", run_s=0)
    text = api.get("/api/running-context/?as=md").content.decode()
    for part in ("# Running context", "## About the runner", "## Every run", "## Week by week",
                 "## Other activities", "## How to read these numbers"):
        assert part in text, part
    rows = api.get("/api/running-context/?as=csv").content.decode().splitlines()
    assert len(rows) == 5 and rows[0].startswith("date,type,plan_session")


def test_downloads_are_private(api, athlete, other_athlete):
    a = _run(other_athlete, other_athlete.local_today)
    assert api.get(f"/api/activities/{a.pk}/download/").status_code == 404


def test_every_second_of_every_run_in_one_file(api, athlete):
    today = athlete.local_today
    a1 = _run(athlete, today - dt.timedelta(days=4))
    a2 = _run(athlete, today - dt.timedelta(days=2))
    walk = make_activity(athlete, today - dt.timedelta(days=3), sport="walking", run_s=0)
    ActivityRecord.objects.create(activity=walk, offset_s=0, heart_rate=100)
    rows = api.get("/api/running-context/?as=seconds").content.decode().splitlines()
    assert rows[0].startswith("date,activity_id,type,seconds,clock_time")
    ids = {r.split(",")[1] for r in rows[1:]}
    assert ids == {str(a1.pk), str(a2.pk)}                       # runs only
    assert len(rows) == 1 + 2 * a1.records.count()
    assert "18.59" not in "\n".join(rows)


def test_account_export_has_every_second(athlete, tmp_path):
    import zipfile

    from apps.athletes.export import build_zip

    a = _run(athlete, athlete.local_today - dt.timedelta(days=1))
    path = tmp_path / "x.zip"
    build_zip(athlete, path)
    with zipfile.ZipFile(path) as zf:
        names = [n for n in zf.namelist() if n.startswith("seconds/")]
        assert names == [f"seconds/{a.local_date:%Y-%m-%d}-running-{a.pk}.csv"]
        assert zf.read(names[0]).decode().count("\n") == 1 + a.records.count()
