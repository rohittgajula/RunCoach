"""One-off: re-lay out upcoming long runs saved with the old equal-blocks layout
(see planning.long_relayout) and re-send the changed ones to the watch.

    python manage.py relayout_long_runs            # dry run
    python manage.py relayout_long_runs --apply
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.athletes.models import Athlete
from apps.planning.garmin_sync import resync_on_garmin
from apps.planning.models import PlannedWorkout
from planning.long_relayout import relayout_description, relayout_long_steps


class Command(BaseCommand):
    help = "Re-lay out upcoming long runs that use the old equal-blocks layout."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, apply=False, **opts):
        for athlete in Athlete.objects.all():
            with transaction.atomic():
                changed = []
                rows = PlannedWorkout.objects.select_for_update().filter(
                    athlete=athlete, kind="LONG", status=PlannedWorkout.Status.PLANNED,
                    date__gte=athlete.local_today, plan__status="active").exclude(edited_by="user")
                for w in rows.order_by("date"):
                    steps = relayout_long_steps(w.steps)
                    if not steps:
                        continue
                    old = [s["duration_s"] for s in w.steps]
                    new = [s["duration_s"] for s in steps]
                    self.stdout.write(f"{athlete.pk} {w.date} {w.title}: {old} -> {new}")
                    if apply:
                        w.steps = steps
                        w.description = relayout_description(steps, w.description)
                        w.save(update_fields=["steps", "description"])
                        changed.append(w.pk)
                watch = resync_on_garmin(athlete, changed) if changed else 0
                if changed:
                    self.stdout.write(f"athlete {athlete.pk}: {len(changed)} updated, "
                                      f"{watch} re-sent to the watch")
