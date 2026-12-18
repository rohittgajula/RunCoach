"""Activities and their per-second samples.

`ActivityRecord` is the table that makes this project possible. Garmin's activity
summary has no per-second series, so without it segmentation cannot run — and without
segmentation a 2.5 km logged run stays "2.5 km at 8:27/km" rather than "1.0 km run in
five blocks, 1.5 km walked", which is the number a coach actually needs.
"""

from django.db import models

from apps.athletes.models import OwnedByAthlete


class Activity(OwnedByAthlete):
    """One recorded session. Summary fields mirror the FIT `session` message."""

    class Source(models.TextChoices):
        GARMIN_SYNC = "garmin_sync", "Garmin sync"
        FIT_UPLOAD = "fit_upload", "Manual FIT upload"

    garmin_activity_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    source = models.CharField(max_length=20, choices=Source.choices)
    raw_file = models.ForeignKey(
        "ingest.RawFitFile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="activities",
    )

    sport = models.CharField(max_length=40, default="running")
    started_at = models.DateTimeField(db_index=True)
    # Denormalised on purpose. Deriving it at query time would force every "which runs
    # were this week" query to know the athlete's timezone. Written once at ingest from
    # athlete.local_today — never django.utils.timezone.localdate().
    local_date = models.DateField(
        db_index=True, help_text="Calendar date in the athlete's own timezone."
    )

    total_distance_m = models.FloatField(default=0)
    total_timer_s = models.FloatField(default=0)
    total_elapsed_s = models.FloatField(default=0)

    avg_hr = models.PositiveSmallIntegerField(null=True, blank=True)
    max_hr = models.PositiveSmallIntegerField(null=True, blank=True)
    avg_cadence_spm = models.FloatField(null=True, blank=True)
    total_ascent_m = models.FloatField(null=True, blank=True)
    total_descent_m = models.FloatField(null=True, blank=True)
    calories = models.PositiveIntegerField(null=True, blank=True)

    # Which segmentation algorithm produced this activity's derived data. NULL means
    # never processed. An integer rather than a "metrics_current" boolean: a flag tells
    # you a row is stale but never how stale, and it relies on someone remembering to
    # flip every row. This makes "everything before v4" a query, and lets you tell
    # which algorithm produced any given number the first time two runs disagree.
    segmentation_version = models.IntegerField(null=True, blank=True, db_index=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "activities"
        ordering = ["-started_at"]
        constraints = [
            # Conditional on purpose: without the condition, two manual uploads each
            # with a NULL garmin_activity_id would collide.
            models.UniqueConstraint(
                fields=["athlete", "garmin_activity_id"],
                condition=models.Q(garmin_activity_id__isnull=False),
                name="uniq_athlete_garmin_activity",
            )
        ]

    def __str__(self):
        return f"{self.local_date} {self.sport} {self.total_distance_m / 1000:.2f}km"


class ActivityRecord(models.Model):
    """Per-second sample. A 28-minute run is roughly 1,670 rows, written in bulk.

    Every field is nullable, and that matters: running-dynamics fields exist only with
    a compatible sensor, and `None` (not measured) must stay distinguishable from `0`
    (measured as zero). Collapsing the two makes the system report trends in data it
    does not have.
    """

    activity = models.ForeignKey(
        Activity, on_delete=models.CASCADE, related_name="records"
    )
    offset_s = models.FloatField(help_text="Seconds since activity start.")

    distance_m = models.FloatField(null=True)
    speed_mps = models.FloatField(null=True)
    cadence_spm = models.FloatField(null=True, help_text="Full steps/min, both legs.")
    heart_rate = models.PositiveSmallIntegerField(null=True)
    altitude_m = models.FloatField(null=True)
    latitude = models.FloatField(null=True)
    longitude = models.FloatField(null=True)

    # Stored now because the raw file already has them and re-parsing later is free,
    # whereas re-collecting a run is not.
    power_w = models.FloatField(null=True)
    vertical_oscillation_mm = models.FloatField(null=True)
    ground_contact_ms = models.FloatField(null=True)
    stride_length_m = models.FloatField(null=True)
    vertical_ratio = models.FloatField(null=True)
    respiration_rate = models.FloatField(null=True)
    temperature_c = models.FloatField(null=True)

    class Meta:
        ordering = ["offset_s"]
        indexes = [models.Index(fields=["activity", "offset_s"])]

    def __str__(self):
        return f"{self.activity_id}@{self.offset_s:.0f}s"


class Segment(models.Model):
    """A contiguous run / walk / stop block, derived from cadence.

    This is the entity Garmin does not give you: its lap data hides that a "2.65 km
    run" was five short run blocks with walking in between.
    """

    class Kind(models.TextChoices):
        RUN = "run", "Run"
        WALK = "walk", "Walk"
        STOP = "stop", "Stop"

    activity = models.ForeignKey(
        Activity, on_delete=models.CASCADE, related_name="segments"
    )
    index = models.PositiveSmallIntegerField()
    kind = models.CharField(max_length=8, choices=Kind.choices, db_index=True)

    start_offset_s = models.FloatField()
    duration_s = models.FloatField()
    distance_m = models.FloatField()

    avg_pace_s_per_km = models.FloatField(null=True, blank=True)
    avg_cadence_spm = models.FloatField(null=True, blank=True)

    hr_start = models.PositiveSmallIntegerField(null=True, blank=True)
    hr_end = models.PositiveSmallIntegerField(null=True, blank=True)
    hr_avg = models.PositiveSmallIntegerField(null=True, blank=True)
    hr_max = models.PositiveSmallIntegerField(null=True, blank=True)

    # Measured from the HR peak, not the block boundary — cardiac lag keeps HR
    # climbing 15-25s after stopping. Should rise over months as fitness improves.
    hr_recovery_60s = models.SmallIntegerField(null=True, blank=True)
    # How much further HR rose AFTER stopping. Large means that block outran the
    # athlete's aerobic system. Should fall towards zero as base fitness improves.
    hr_overshoot_bpm = models.SmallIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["activity", "index"]
        constraints = [
            models.UniqueConstraint(
                fields=["activity", "index"], name="uniq_activity_segment_index"
            )
        ]

    def __str__(self):
        return f"{self.kind} {self.duration_s:.0f}s {self.distance_m:.0f}m"


class ActivityMetrics(models.Model):
    """Derived numbers for one activity. One row per activity, rebuilt on demand.

    Separate from Activity so that re-deriving is a delete-and-recreate rather than a
    partial update, and so the ingested facts stay clearly distinct from the computed
    ones — a distinction that matters the first time a metric looks wrong.
    """

    activity = models.OneToOneField(
        Activity, on_delete=models.CASCADE, related_name="metrics"
    )

    run_distance_m = models.FloatField()
    walk_distance_m = models.FloatField()
    run_fraction = models.FloatField()

    run_duration_s = models.FloatField()
    walk_duration_s = models.FloatField()
    stop_duration_s = models.FloatField()

    run_block_count = models.PositiveSmallIntegerField()
    # The single most useful progress signal a beginner has.
    longest_run_m = models.FloatField()
    longest_run_s = models.FloatField()

    # Over RUN blocks only. The athlete's real running pace, as opposed to the
    # blended figure the watch shows, which is slower than either component.
    run_pace_s_per_km = models.FloatField(null=True, blank=True)
    walk_pace_s_per_km = models.FloatField(null=True, blank=True)
    blended_pace_s_per_km = models.FloatField(null=True, blank=True)

    avg_run_cadence_spm = models.FloatField(null=True, blank=True)
    avg_run_hr = models.PositiveSmallIntegerField(null=True, blank=True)
    hr_drift_percent = models.FloatField(null=True, blank=True)

    max_run_cadence_spm = models.FloatField(null=True, blank=True)

    # Running dynamics, averaged over RUN blocks only (walking would drag every one of
    # them towards a number that says nothing about running form). NULL without a
    # compatible sensor — never zero.
    avg_stride_length_m = models.FloatField(null=True, blank=True)
    avg_vertical_oscillation_cm = models.FloatField(null=True, blank=True)
    avg_ground_contact_ms = models.FloatField(null=True, blank=True)
    # Whole activity, breaths per minute.
    avg_respiration = models.FloatField(null=True, blank=True)
    # Garmin's own training effect (0-5), from the FIT session message.
    training_effect_aerobic = models.FloatField(null=True, blank=True)
    training_effect_anaerobic = models.FloatField(null=True, blank=True)
    # R13 §3: Garmin's average ground-contact-time balance (% left), from the FIT session
    # message when the watch has a running-dynamics sensor. NULL otherwise.
    gct_balance_left_pct = models.FloatField(null=True, blank=True)

    custom_load = models.FloatField(null=True, blank=True)
    load_formula_version = models.CharField(max_length=8, blank=True)

    # Seconds per zone, keyed Z1..Z5 plus "below". Empty when the athlete has no
    # usable max HR — an empty dict reads as "not computed", a dict of zeros would
    # read as "measured, and you were never in a zone".
    time_in_zone = models.JSONField(default=dict, blank=True)

    algorithm_version = models.IntegerField()
    calculated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "activity metrics"

    def __str__(self):
        return f"{self.run_distance_m:.0f}m run / {self.walk_distance_m:.0f}m walk"


class RunReview(models.Model):
    """R13 §7: the deterministic post-run coach review, built once per run after it is
    segmented. The AI paragraph is optional (AIAnalysis kind run_review)."""

    athlete = models.ForeignKey("athletes.Athlete", on_delete=models.CASCADE,
                                related_name="run_reviews")
    activity = models.OneToOneField(Activity, on_delete=models.CASCADE, related_name="coach_review")
    payload = models.JSONField(default=dict)
    ai_markdown = models.TextField(blank=True, default="")
    ai_generated_at = models.DateTimeField(null=True, blank=True)
    pushed_at = models.DateTimeField(null=True, blank=True)
    # R15 §C: the run-summary push is held here while the athlete's quiet hours last
    # (sent by the reminders beat); cleared once it has been attempted.
    summary_due_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]


class ActivityQuality(models.Model):
    """R17 §2: the bad-data filter's verdict on one activity. The raw records are never
    changed; the cleaned series is recomputed from them with `params` when needed.

    `summary` is analysis.data_quality.Result.summary_dict(). `decision` and `use_choice`
    are the athlete's own choices and survive re-derivation."""

    activity = models.OneToOneField(Activity, on_delete=models.CASCADE, related_name="quality")
    version = models.PositiveSmallIntegerField(default=1)
    score = models.PositiveSmallIntegerField(default=100)
    summary = models.JSONField(default=dict)
    params = models.JSONField(default=dict)          # {max_hr, foot}
    decision = models.CharField(max_length=8, blank=True, default="")      # include|exclude
    use_choice = models.CharField(max_length=8, blank=True, default="")    # cleaned|raw
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def use(self) -> str:
        return self.use_choice or self.summary.get("use_default") or "raw"


class RecoveryLog(OwnedByAthlete):
    """R17 §1: the recovery routine done after one run."""

    activity = models.OneToOneField(Activity, on_delete=models.CASCADE,
                                    related_name="recovery_log")
    done_at = models.DateTimeField()
    skipped = models.JSONField(default=list)
    notified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class RecoveryPush(OwnedByAthlete):
    """R17 §1: "Recovery routine ready" sent once per run (dedupe)."""

    activity = models.OneToOneField(Activity, on_delete=models.CASCADE,
                                    related_name="recovery_push")
    sent_at = models.DateTimeField(auto_now_add=True)


class ActivityTombstone(OwnedByAthlete):
    """R17: an activity the athlete deleted. Later syncs, backfills, reingests and
    re-uploads of the same Garmin id or file never bring it back."""

    class Reason(models.TextChoices):
        USER = "user", "Deleted by the athlete"
        GARMIN = "deleted_in_garmin", "Deleted in Garmin"

    garmin_activity_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    sha256 = models.CharField(max_length=64, blank=True, default="", db_index=True)
    local_date = models.DateField(null=True, blank=True)
    sport = models.CharField(max_length=40, blank=True, default="")
    distance_m = models.FloatField(default=0)
    reason = models.CharField(max_length=20, choices=Reason.choices, default=Reason.USER)
    deleted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-deleted_at", "-id"]


class GarminDeletionCheck(OwnedByAthlete):
    """R17: an activity Garmin no longer lists. Never deleted automatically — a data
    review item until the athlete says remove (delete + tombstone) or keep."""

    activity = models.OneToOneField(Activity, on_delete=models.CASCADE,
                                    related_name="garmin_deletion")
    detected_at = models.DateTimeField(auto_now_add=True)
    decision = models.CharField(max_length=8, blank=True, default="")    # keep
    decided_at = models.DateTimeField(null=True, blank=True)


class Route(OwnedByAthlete):
    """A loop the athlete runs, saved from a past run or suggested from history.

    The start point is kept to recognise later runs on the same loop and never
    leaves the server (the map hides the first and last 200 m for the same reason).
    """

    name = models.CharField(max_length=60)
    lap_m = models.FloatField(help_text="One lap of the loop, in metres.")
    start_lat = models.FloatField(null=True, blank=True)
    start_lon = models.FloatField(null=True, blank=True)
    source_activity = models.ForeignKey(
        Activity, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    # One lap as [[lat, lon], ...], simplified so it can be edited by dragging points.
    # Empty for a route typed in by hand until one is drawn.
    path = models.JSONField(default=list, blank=True)
    # The athlete moved points on the map: lap_m now comes from the path, not the run.
    edited = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.lap_m:.0f} m)"
