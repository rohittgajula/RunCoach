"""The coaching service.

The order of operations is the design:

    safety gate  ->  cache  ->  model  ->  validation  ->  store

The gate runs BEFORE the model, not after. A gate that only filters output is one you
have already walked through: by then the model has been asked to justify a harder
session and the answer is on the page.
"""

from __future__ import annotations

import json
import logging

from django.conf import settings

from apps.athletes.models import Athlete
from apps.activities.models import Activity

from .client import AIUnavailable, canonical_hash, complete, model_for, provider_for
from .context import athlete_state, recent_runs, run_summary, weekly_rollup
from .models import AIAnalysis, AIRequestLog
from .prompts import (
    GUIDANCE_USER, INSIGHTS_USER, JOURNAL_USER, PROMPT_VERSION, REVIEW_USER, RUN_USER,
    SESSION_USER, SYSTEM, WEEKLY_USER,
)
from .schemas import (
    DescribedSession, Guidance, InsightsSummary, JournalFacts, RunAnalysis, WeeklyReview,
    WorkoutReview,
)
from .validators import prose_of, validate

logger = logging.getLogger(__name__)

# Per-athlete monthly ceiling. Not a rate limit — a money limit. Every registered
# athlete spends the same prepaid balance, so this is what stops one person's
# enthusiasm emptying it for everyone. See docs/HOSTING.md. AI_MONTHLY_CALL_BUDGET in env.
MONTHLY_CALL_BUDGET = settings.AI_MONTHLY_CALL_BUDGET


class BudgetExceeded(AIUnavailable):
    """This athlete has used their share for the month."""


def budget_for(athlete: Athlete) -> int:
    """R14 §14: the admin's per-athlete budget, else the default (read at call time so
    tests can patch MONTHLY_CALL_BUDGET)."""
    custom = getattr(athlete, "ai_call_budget", None)
    return MONTHLY_CALL_BUDGET if custom is None else int(custom)


def _spent_this_month(athlete: Athlete) -> int:
    start = athlete.local_today.replace(day=1)
    return AIRequestLog.objects.filter(
        athlete=athlete, created_at__date__gte=start,
        status__in=[AIRequestLog.Status.OK, AIRequestLog.Status.INVALID],
    ).count()


def check_budget(athlete: Athlete, operation: str, model: str) -> None:
    """Raise BudgetExceeded (and log the refusal) once the monthly ceiling is hit."""
    _refuse_over_budget(athlete, operation, model)


def _refuse_over_budget(athlete: Athlete, operation: str, model: str) -> None:
    budget = budget_for(athlete)
    if _spent_this_month(athlete) >= budget:
        AIRequestLog.objects.create(
            athlete=athlete, operation=operation, provider=provider_for(operation),
            model=model, prompt_version=PROMPT_VERSION,
            status=AIRequestLog.Status.REFUSED,
            error=f"Monthly budget of {budget} calls reached.",
        )
        raise BudgetExceeded(
            f"You have used your {budget} coaching requests for this month."
        )


def log_attempts(athlete: Athlete | None, operation: str, attempts: list[dict],
                 prompt_version: str = PROMPT_VERSION, last_is_error: bool = False) -> None:
    """R15: one row per failed route. A failed primary that was followed by a fallback
    is `fallback`; when nothing answered, the last one is `error`."""
    for i, a in enumerate(attempts):
        status = (AIRequestLog.Status.ERROR if last_is_error and i == len(attempts) - 1
                  else AIRequestLog.Status.FALLBACK)
        AIRequestLog.objects.create(
            athlete=athlete, operation=operation, provider=a.get("provider") or "",
            model=a.get("model") or "", prompt_version=prompt_version, status=status,
            error=(a.get("error") or "")[:500], error_kind=a.get("error_kind") or "other",
            latency_ms=a.get("latency_ms") or 0, retry_count=a.get("retry_count") or 0)


def log_failure(athlete: Athlete | None, operation: str, model: str, error: Exception,
                prompt_version: str = PROMPT_VERSION, retry_count: int = 0,
                provider: str | None = None, status: str | None = None,
                latency_ms: int = 0) -> None:
    from .client import classify

    attempts = getattr(error, "attempts", None)
    if attempts:
        log_attempts(athlete, operation, attempts, prompt_version, last_is_error=True)
        return
    AIRequestLog.objects.create(
        athlete=athlete, operation=operation, provider=provider or provider_for(operation),
        model=model, prompt_version=prompt_version,
        status=status or AIRequestLog.Status.ERROR, error=str(error)[:500],
        error_kind=classify(error), retry_count=retry_count, latency_ms=latency_ms)


def log_call(
    athlete: Athlete, operation: str, stats: dict | None, error: Exception | None,
    prompt_version: str = PROMPT_VERSION,
) -> None:
    """One AIRequestLog row per model call, failures included — they are billed too.
    R15: a failed primary route is its own `fallback` row."""
    stats = dict(stats or {})
    model = stats.pop("model", "") or ""
    provider = stats.pop("provider", "") or provider_for(operation)
    failed = stats.pop("failed_attempts", None)
    if error is not None:
        status = stats.get("status")
        log_failure(athlete, operation, model, error, prompt_version,
                    retry_count=stats.get("retry_count", 0), provider=provider,
                    status=AIRequestLog.Status.FALLBACK if status == "fallback" else None,
                    latency_ms=stats.get("latency_ms", 0))
        return
    if failed:
        log_attempts(athlete, operation, failed, prompt_version)
    AIRequestLog.objects.create(
        athlete=athlete, operation=operation, provider=provider,
        model=model, prompt_version=prompt_version, status=AIRequestLog.Status.OK,
        **{k: v for k, v in stats.items() if k in {
            "input_tokens", "output_tokens", "latency_ms", "estimated_cost_usd", "retry_count",
        }},
    )


def _run(
    athlete: Athlete,
    *,
    kind: str,
    operation: str,
    payload: dict,
    user_prompt: str,
    schema,
    activity: Activity | None = None,
):
    """One cached, logged, validated call."""
    model = model_for(operation)
    digest = canonical_hash(payload, PROMPT_VERSION, model)

    cached = AIAnalysis.objects.filter(
        athlete=athlete, kind=kind, input_hash=digest
    ).first()
    if cached:
        # Deliberately not logged as a request: it cost nothing, and counting it
        # would make the cost log lie in the direction of looking worse.
        return schema.model_validate(cached.result), True

    _refuse_over_budget(athlete, operation, model)

    try:
        result, stats = complete(
            operation=operation, system=SYSTEM, user=user_prompt, schema=schema
        )
    except Exception as exc:
        log_failure(athlete, operation, model, exc)
        raise

    # Validate before storing. Structured Outputs guarantees the shape; nothing
    # guarantees the content, and an invented figure is the one failure that breaks
    # the whole promise of this system.
    flags = payload.get("state", payload).get("reported_by_athlete", {}) if isinstance(payload, dict) else {}
    checked = validate(
        prose_of(result),
        payload,
        flags_set=bool(flags.get("pain") or flags.get("illness")),
    )
    if not checked.ok:
        logger.warning(
            "ai %s produced %d finding(s): %s",
            operation, len(checked.findings),
            "; ".join(f.detail for f in checked.findings),
        )

    stats = dict(stats)
    provider = stats.pop("provider", "") or provider_for(operation)
    failed = stats.pop("failed_attempts", None)
    if failed:
        log_attempts(athlete, operation, failed)
    AIRequestLog.objects.create(
        athlete=athlete, operation=operation, provider=provider,
        prompt_version=PROMPT_VERSION,
        # A response with findings is still logged as OK: it was billed and it was
        # returned. INVALID is reserved for one that could not be parsed at all.
        status=AIRequestLog.Status.OK,
        error="; ".join(f.detail for f in checked.findings)[:500],
        **stats,
    )
    AIAnalysis.objects.update_or_create(
        athlete=athlete, kind=kind, input_hash=digest,
        defaults={
            "activity": activity,
            "prompt_version": PROMPT_VERSION,
            "model": stats["model"],
            # mode="json" so dates and enums become primitives. A plain
            # model_dump() puts date objects in a JSONField and the write dies
            # AFTER the paid call has already been made.
            "result": result.model_dump(mode="json"),
            "findings": checked.as_list(),
        },
    )
    return result, False


def guidance_for(athlete: Athlete) -> tuple[Guidance, bool]:
    """Where the athlete stands, and what to do about it."""
    state = athlete_state(athlete)
    return _run(
        athlete,
        kind=AIAnalysis.Kind.GUIDANCE,
        operation="guidance",
        payload=state,
        user_prompt=GUIDANCE_USER.format(state=json.dumps(state, indent=2, default=str)),
        schema=Guidance,
    )


def analyse_run(athlete: Athlete, activity: Activity) -> tuple[RunAnalysis, bool]:
    run = run_summary(activity)
    recent = recent_runs(athlete, limit=8)
    payload = {"run": run, "recent": recent}
    return _run(
        athlete,
        kind=AIAnalysis.Kind.RUN,
        operation="run_analysis",
        payload=payload,
        user_prompt=RUN_USER.format(
            run=json.dumps(run, indent=2, default=str),
            recent=json.dumps(recent, indent=2, default=str),
        ),
        schema=RunAnalysis,
        activity=activity,
    )


def weekly_review(athlete: Athlete) -> tuple[WeeklyReview, bool]:
    weeks = weekly_rollup(athlete)
    state = athlete_state(athlete)
    payload = {"weeks": weeks, "state": state}
    return _run(
        athlete,
        kind=AIAnalysis.Kind.WEEKLY,
        operation="weekly_review",
        payload=payload,
        user_prompt=WEEKLY_USER.format(
            weeks=json.dumps(weeks, indent=2, default=str),
            state=json.dumps(state, indent=2, default=str),
        ),
        schema=WeeklyReview,
    )


def extract_journal(athlete: Athlete, text: str, written_on) -> tuple[JournalFacts, bool]:
    payload = {"text": text, "written_on": str(written_on)}
    return _run(
        athlete,
        kind=AIAnalysis.Kind.JOURNAL,
        operation="journal_extract",
        payload=payload,
        user_prompt=JOURNAL_USER.format(text=text, written_on=written_on),
        schema=JournalFacts,
    )


def describe_session(
    athlete: Athlete, text: str, context: dict | None = None,
) -> tuple[DescribedSession, bool]:
    """One run, written from the athlete's own sentence about it.

    "i need to have a easy run basically in zone 2 for 30 min ie run/walk
    stratagy" is a complete specification and the app could not read it — the
    only way to put a session on a day was to accept one the generator wrote.

    The model reads; it does not prescribe. Its output is passed straight to
    `planning.edit.expand`, the validator the manual editor uses, which is what
    actually enforces step lengths, the total, and heart-rate bands against
    this athlete's own floor and ceiling. A model asked to respect a numeric
    limit mostly will, and mostly is not a safety rule.

    The athlete's own bands go IN, so "zone 2" resolves to their zone 2 rather
    than a textbook's.
    """
    zones = athlete.zones()
    zone_lines = ""
    if zones:
        zone_lines = "- Their zones: " + ", ".join(
            f"{name} {zones.band(name).low}-{zones.band(name).high}"
            for name in ("Z1", "Z2", "Z3", "Z4", "Z5")
            if zones.band(name)
        )
    payload = {
        "text": text,
        "easy_low": athlete.easy_pace_min, "easy_high": athlete.easy_pace_max,
        "hr_easy_low": athlete.hr_easy_min, "hr_easy_high": athlete.hr_easy_max,
        "hr_ceiling": athlete.hr_ceiling, "zones": zone_lines,
        # The days either side. Part of the payload, so it is part of the cache
        # key too: the same sentence on a week that has changed is a different
        # question and must not be answered from the old reply.
        "context": json.dumps(context or {}, sort_keys=True, default=str),
    }
    return _run(
        athlete,
        kind=AIAnalysis.Kind.SESSION,
        operation="session_describe",
        payload=payload,
        user_prompt=SESSION_USER.format(**payload),
        schema=DescribedSession,
    )


def review_activity(athlete: Athlete, activity: Activity, workout=None) -> tuple[WorkoutReview, bool]:
    """R6 §3. Cached by input hash: the same session, plan and notes never pay twice."""
    from apps.journal.models import JournalEntry
    from apps.planning.actuals import actual_json, compliance_json

    actual = actual_json(activity)
    actual.pop("steps", None)            # the segments are summarised above; noise here
    notes = [
        {"date": str(e.applies_to_date), "said": (e.extracted or {}).get("notes_summary")
         or e.text[:300], "rpe": e.rpe}
        for e in JournalEntry.objects.filter(athlete=athlete).filter(
            models_q_activity_or_day(activity)).order_by("-created_at")[:4]
    ]
    payload = {
        "sport": activity.sport,
        "date": str(activity.local_date),
        "planned": {
            "title": workout.title, "kind": workout.kind,
            "duration_min": round(workout.duration_s / 60),
            "target_zone": workout.target_zone, "purpose": workout.purpose,
        } if workout else None,
        "actual": actual,
        "compliance": compliance_json(workout, activity) if workout else None,
        # He ran it his own way on purpose: judge it against his history, not the plan.
        "plan_not_followed": bool(workout and workout.free_run),
        "hr_ceiling_bpm": athlete.hr_ceiling,
        "athlete_notes": notes,
    }
    return _run(
        athlete, kind=AIAnalysis.Kind.REVIEW, operation="workout_review", payload=payload,
        user_prompt=REVIEW_USER.format(payload=json.dumps(payload, indent=2, default=str)),
        schema=WorkoutReview, activity=activity,
    )


def models_q_activity_or_day(activity: Activity):
    from django.db.models import Q

    return Q(activity=activity) | Q(applies_to_date=activity.local_date)


def insights_overview(athlete: Athlete, payload: dict) -> tuple[InsightsSummary, bool]:
    """R6 §5. `payload` includes today's date, so the cache is per day (and range)."""
    clean = {k: v for k, v in payload.items() if k != "summary"}
    return _run(
        athlete, kind=AIAnalysis.Kind.INSIGHTS, operation="insights_summary",
        payload=clean,
        user_prompt=INSIGHTS_USER.format(payload=json.dumps(clean, indent=2, default=str)),
        schema=InsightsSummary,
    )


def checkin_explain_payload(today_payload: dict) -> dict:
    """What the explanation is written from — and its cache key (it contains the date)."""
    return {
        "date": str(today_payload["date"]),
        "verdict": today_payload["verdict"],
        "headline": today_payload["headline"],
        # R13: a pain report's body location never goes to the model (no diagnosis).
        "signals": [{"signal": r["signal"], "status": r["status"],
                     "label": "Pain reported" if r["signal"] == "pain" else r["label"]}
                    for r in today_payload["reasons"]],
        "signals_missing": today_payload["signals_missing"],
        # As planned, so applying the change does not invalidate the explanation.
        "planned": ((today_payload["workout"] or {}).get("original") or {}).get("title")
        or (today_payload["workout"] or {}).get("title"),
        "changed_to": (today_payload["adjusted"] or {}).get("title"),
    }


def cached_checkin_explanation(athlete: Athlete, payload: dict) -> str | None:
    """Today's stored explanation for exactly these inputs, without a model call."""
    from .prompts import PROMPT_VERSION as version

    try:
        model = model_for("checkin_explain")
    except AIUnavailable:
        return None
    digest = canonical_hash(payload, version, model)
    row = AIAnalysis.objects.filter(athlete=athlete, kind=AIAnalysis.Kind.CHECKIN,
                                    input_hash=digest).first()
    return (row.result or {}).get("text") if row else None


def checkin_explanation(athlete: Athlete, payload: dict) -> str:
    """R7 §1, lite tier. Cached per day by input hash; budget-checked in _run."""
    from .prompts import CHECKIN_USER
    from .schemas import CheckinExplanation

    result, _cached = _run(
        athlete, kind=AIAnalysis.Kind.CHECKIN, operation="checkin_explain", payload=payload,
        user_prompt=CHECKIN_USER.format(payload=json.dumps(payload, indent=2, default=str)),
        schema=CheckinExplanation,
    )
    return result.text


FACT_PARAMS_USER = (
    "A runner's coach memory holds this fact:\n\"{text}\"\n\n"
    "List the lasting profile settings it states, if any: sleep need, usual run time, "
    "loop/route distance, the days they can run, their long-run day, runs per week. "
    "Only what the fact says; nothing else. A one-off event (\"slept 5 h last night\") is "
    "not a setting — give it confidence below 0.5. Empty list when nothing applies.")


def extract_fact_params(athlete: Athlete, text: str):
    """R18: AI fallback for memory facts the parser could not read (lite tier, cached per
    fact text through AIAnalysis)."""
    from .schemas import FactParams

    return _run(
        athlete,
        kind=AIAnalysis.Kind.MEMORY_PARAM,
        operation="memory_params",
        payload={"fact": text},
        user_prompt=FACT_PARAMS_USER.format(text=text),
        schema=FactParams,
    )


COMPARE_USER = """These runs belong to one athlete. Python has already computed every
number and every change below — your job is to read them, not to recompute them.

Runs, oldest first:
{rows}

What changed, each against the oldest:
{metrics}

Direction tells you which way is better: 1 means higher is better, -1 means lower is
better, 0 means neither. A pace that fell is an improvement. A heart rate that fell at
a similar pace is an improvement. Distance falling is not, on its own, a problem.

Every distance here is RUN distance — what the athlete actually ran, with the walking
excluded. Do not describe it as the distance they covered.

Be specific to these figures. Do not restate every number; name the one that matters
and say what to do about it. If nothing genuinely improved, say so rather than
finding something."""


def compare_runs(athlete: Athlete, rows: list[dict], metrics: list[dict]) -> dict:
    """The model's read of a comparison Python has already computed.

    Cached on the figures themselves, so ticking the same four runs twice costs
    once. The comparison is deterministic; only the prose is bought.
    """
    import json

    from .schemas import RunComparison

    review, cached = _run(
        athlete,
        kind=AIAnalysis.Kind.REVIEW,
        operation="compare_runs",
        payload={"rows": rows, "metrics": metrics},
        user_prompt=COMPARE_USER.format(
            rows=json.dumps(rows, indent=2, default=str),
            metrics=json.dumps(metrics, indent=2, default=str),
        ),
        schema=RunComparison,
    )
    return {"available": True, "cached": cached, **review.model_dump(mode="json")}
