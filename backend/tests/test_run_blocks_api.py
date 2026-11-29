"""Run sheet → Run blocks: each block carries where HR started and ended."""

import datetime as dt

import pytest

from apps.activities.models import Segment
from tests.r6_helpers import make_activity


@pytest.mark.django_db
def test_segments_carry_start_and_end_hr(api, athlete):
    a = make_activity(athlete, athlete.local_today - dt.timedelta(days=1),
                      blocks=[{"duration_s": 300, "hr_avg": 130, "hr_max": 139},
                              {"kind": "walk", "duration_s": 120, "hr_avg": 120}])
    Segment.objects.filter(activity=a, index=0).update(hr_start=108, hr_end=137, hr_recovery_60s=22)
    body = api.get(f"/api/activities/{a.pk}/").json()
    first = body["segments"][0]
    assert (first["hr_start"], first["hr_end"], first["hr_max"], first["hr_recovery_60s"]) == (108, 137, 139, 22)
    assert "avg_run_hr" in body["metrics"]
