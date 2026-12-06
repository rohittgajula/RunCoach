"""Plan → "Refresh plan" (Django half). Rules: planning/refresh.py (pure).

GET  /plan/refresh/        what the last runs say + the changes it would make (nothing saved)
POST /plan/refresh/apply/  {changes: [{workout_id, value_s?}]} — only the ones the athlete
                           kept, each at the running time they chose

Changes go through the normal workout edit (apps/planning/edit_service.py): the same
validation, "Undo my edits" restores the generated session, and a session already on
the watch is re-sent.
"""

from __future__ import annotations

import datetime as dt
import logging

from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from analysis.zones_guide import _hard_share
from planning import edit as rules
from planning import refresh

from . import edit_service
from .models import INACTIVE_STATUSES, PlannedWorkout, TrainingPlan

logger = logging.getLogger(__name__)

RUN_KINDS = ("EASY", "RUN_WALK", "LONG", "INTERVALS", "TEMPO", "STRIDES")
MISSED_DAYS = 14
RECENT = 6

SWAP_TEXT = ("{run} of easy running in {reps} blocks at {lo}–{hi}, walk 1:30 between. "
             "Then 4 × 20 s strides: quick and relaxed, not a sprint, with a full walk "
             "after each.")
SWAP_PURPOSE = ("Easy base running, plus short strides for leg speed without the fatigue "
                "of hard intervals.")


def _context(athlete, today: dt.date) -> refresh.Context:
    from apps.health.injury import pain_signal

    low, high = athlete.easy_hr_band() or (athlete.hr_easy_min, athlete.hr_easy_max)
    signal = pain_signal(athlete, today)
    missed = PlannedWorkout.objects.filter(
        athlete=athlete, kind__in=RUN_KINDS, date__gte=today - dt.timedelta(days=MISSED_DAYS),
        date__lt=today, completed_activity__isnull=True,
        status__in=(PlannedWorkout.Status.PLANNED, PlannedWorkout.Status.SKIPPED),
        plan__status=TrainingPlan.Status.ACTIVE).count()
    return refresh.Context(
        easy_low=low, easy_high=high, ceiling=athlete.hr_ceiling,
        pain=signal["status"] if signal else None,
        pain_label=signal["label"].lower() if signal else None, missed=missed)


def _runs(athlete) -> list[refresh.Run]:
    from apps.activities.run_log import _runs as history

    acts = history(athlete)[-RECENT:]
    plans = {w.completed_activity_id: w for w in PlannedWorkout.objects.filter(
        athlete=athlete, completed_activity__in=acts)}
    out = []
    for a in acts:
        m, w = a.metrics, plans.get(a.pk)
        out.append(refresh.Run(
            date=a.local_date, running_s=int(m.run_duration_s or 0),
            longest_s=int(m.longest_run_s or 0), running_hr=m.avg_run_hr,
            hard_share=_hard_share(m.time_in_zone),
            planned_run_s=rules.run_s(w.steps) if w else None,
            free_run=bool(w and w.free_run)))
    return out


def _sessions(athlete, today: dt.date) -> list[refresh.Session]:
    plan = TrainingPlan.objects.filter(athlete=athlete,
                                       status=TrainingPlan.Status.ACTIVE).first()
    if plan is None:
        return []
    rows = (PlannedWorkout.objects.filter(
        athlete=athlete, plan=plan, date__gt=today,
        date__lte=today + dt.timedelta(days=refresh.WINDOW_DAYS),
        completed_activity__isnull=True)
        .exclude(status__in=INACTIVE_STATUSES).exclude(status=PlannedWorkout.Status.COMPLETED))
    return [refresh.Session(id=w.pk, date=w.date, kind=w.kind, title=w.title,
                            steps=w.steps or [], edited=w.user_edited) for w in rows]


def _public(change: dict) -> dict:
    return {k: v for k, v in change.items() if k != "steps"}


def parse_values(raw: str | None) -> dict[int, int]:
    """"639:840,643:900" -> {639: 840, 643: 900}; anything malformed is ignored."""
    out: dict[int, int] = {}
    for part in (raw or "").split(",")[:50]:
        wid, _, secs = part.partition(":")
        if wid.strip().isdigit() and secs.strip().isdigit():
            out[int(wid)] = int(secs)
    return out


def review(athlete, values: dict[int, int] | None = None) -> dict:
    today = athlete.local_today
    ctx = _context(athlete, today)
    verdict = refresh.assess(_runs(athlete), ctx)
    plan = refresh.propose(_sessions(athlete, today), verdict["state"], ctx, today, values)
    return {"has_plan": TrainingPlan.objects.filter(
                athlete=athlete, status=TrainingPlan.Status.ACTIVE).exists(),
            **verdict, "window": plan["window"], "kept": plan["kept"],
            "changes": [_public(c) for c in plan["changes"]]}


def _apply_one(athlete, change: dict) -> edit_service.Outcome:
    items = rules.edit_items(change["steps"])
    outcome = edit_service.edit_workout(athlete, change["workout_id"], {"steps": items},
                                        via="app")
    if change["action"] == "swap_easy":
        w = PlannedWorkout.objects.get(pk=change["workout_id"], athlete=athlete)
        easy_s = rules.run_s(change["steps"]) - refresh.STRIDES * refresh.STRIDE_S
        w.kind = change["new_kind"]
        w.title = change["after"]["title"][:120]
        w.target_zone = "Z2"
        w.description = SWAP_TEXT.format(run=rules.clock(easy_s), reps=refresh.SWAP_REPS,
                                         lo=change["lo"], hi=change["hi"])
        w.purpose = SWAP_PURPOSE
        w.save(update_fields=["kind", "title", "target_zone", "description", "purpose"])
        if w.garmin_workout_id:            # re-send so the watch shows the new name too
            outcome.watch = {"was_on_watch": True,
                             **edit_service.push_now(athlete, [w.pk]).get(w.pk, {})}
    return outcome


def apply(athlete, picks: list[dict]) -> dict:
    today = athlete.local_today
    ctx = _context(athlete, today)
    verdict = refresh.assess(_runs(athlete), ctx)
    sessions = {s.id: s for s in _sessions(athlete, today)}
    applied, failed = [], []
    watch = {"updated": 0, "pending": 0, "failed": 0}
    for pick in picks:
        try:
            wid = int(pick.get("workout_id"))
        except (TypeError, ValueError):
            continue
        session = sessions.get(wid)
        value = pick.get("value_s")
        value = int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) \
            else None
        change = refresh.change_for(session, verdict["state"], ctx, today, value) \
            if session and not session.edited else None
        if change is None:
            failed.append({"workout_id": wid, "detail": "This session no longer needs this "
                                                       "change. Refresh again to see why."})
            continue
        change.update(lo=ctx.easy_low, hi=ctx.easy_high)
        try:
            outcome = _apply_one(athlete, change)
        except (edit_service.NotEditable, rules.EditError, PlannedWorkout.DoesNotExist) as exc:
            failed.append({"workout_id": wid, "detail": str(exc) or "Could not change it."})
            continue
        status = (outcome.watch or {}).get("status")
        if status in watch:
            watch[status] += 1
        applied.append(_public(change))
    if applied:
        logger.info("athlete %s refreshed plan: %s", athlete.pk,
                    ", ".join(f"{c['workout_id']}:{c['action']}" for c in applied))
    return {"applied": applied, "failed": failed, "watch": watch}


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def plan_refresh(request):
    """?values=<id>:<seconds>,… previews the athlete's own running times."""
    return Response(review(request.user.athlete, parse_values(request.query_params.get("values"))))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def plan_refresh_apply(request):
    data = request.data if isinstance(request.data, dict) else {}
    picks = data.get("changes")
    if not isinstance(picks, list) or not picks or not all(isinstance(p, dict) for p in picks):
        return Response({"detail": "Send changes: [{workout_id, value_s}]."}, status=400)
    return Response(apply(request.user.athlete, picks))
