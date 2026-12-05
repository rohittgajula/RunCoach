"""Auth and profile.

The security of this design is entirely in *where each token lives*:

* **Access token** — 15 minutes, returned in the response body, held in JS memory only
  on the client. Never localStorage (any injected script can read it and exfiltrate a
  valid token) and never a cookie (that would reintroduce CSRF).
* **Refresh token** — 7 days, set as an httpOnly cookie the client cannot read, rotated
  on every use and blacklisted on logout so signing out actually revokes.

The blast radius of a stolen access token is therefore 15 minutes. Stored in
localStorage it would be valid until expiry with no way to revoke it.
"""

from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from .deletion import delete_account
from .invites import registration_mode
from .models import Athlete
from .serializers import AthleteSerializer, RegisterSerializer, UserSerializer


def _set_refresh_cookie(response, refresh: str):
    response.set_cookie(
        settings.REFRESH_COOKIE_NAME,
        refresh,
        httponly=True,                                  # JS cannot read it
        secure=not settings.DEBUG,                      # HTTPS only in production
        samesite="Lax",                                 # not sent on cross-site POSTs
        max_age=int(settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"].total_seconds()),
        path=settings.REFRESH_COOKIE_PATH,              # not attached to every API call
    )
    return response


def _session_payload(athlete: Athlete) -> dict:
    return {
        "user": UserSerializer(athlete.user).data,
        "athlete": AthleteSerializer(athlete).data,
    }


def _issue(athlete: Athlete, http_status=status.HTTP_200_OK):
    """One login/register response: access in the body, refresh in the cookie."""
    refresh = RefreshToken.for_user(athlete.user)
    payload = _session_payload(athlete)
    payload["access"] = str(refresh.access_token)
    response = Response(payload, status=http_status)
    return _set_refresh_cookie(response, str(refresh))


class RegisterView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "register"

    def post(self, request):
        if registration_mode() == "closed":
            return Response(
                {"detail": "Registration is closed."}, status=status.HTTP_403_FORBIDDEN
            )
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        athlete = serializer.save()
        return _issue(athlete, status.HTTP_201_CREATED)


class RegistrationModeView(APIView):
    """`{mode}` so the register form knows whether to ask for an invite code."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        return Response({"mode": registration_mode()})


class LoginView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "login"

    def post(self, request):
        username = (request.data.get("username") or "").strip()
        password = request.data.get("password") or ""

        # Registration rejects duplicates case-INSENSITIVELY, but Django's
        # authenticate() is case-SENSITIVE. Registering as "Rohit" and signing in as
        # "rohit" therefore failed with "incorrect username or password", which is
        # both true and useless. Resolve to the stored spelling first.
        stored = User.objects.filter(username__iexact=username).first()
        user = authenticate(
            request, username=stored.username if stored else username, password=password
        )

        # Deliberately identical for an unknown username and a wrong password.
        # Distinguishing them tells an attacker which usernames exist.
        if user is None or not user.is_active:
            return Response(
                {"detail": "Incorrect username or password."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        athlete = Athlete.objects.filter(user=user).first()
        if athlete is None:
            # Only reachable for a superuser made with createsuperuser, which does not
            # go through RegisterSerializer. Create the row rather than 500 later.
            athlete = Athlete.objects.create(user=user, display_name=user.username)
        return _issue(athlete)


class RefreshView(APIView):
    """Exchange the refresh cookie for a new access token, rotating the cookie."""

    permission_classes = [AllowAny]
    throttle_scope = "refresh"

    def post(self, request):
        raw = request.COOKIES.get(settings.REFRESH_COOKIE_NAME)
        if not raw:
            return Response(
                {"detail": "No refresh token."}, status=status.HTTP_401_UNAUTHORIZED
            )

        serializer = TokenRefreshSerializer(data={"refresh": raw})
        try:
            serializer.is_valid(raise_exception=True)
        except (TokenError, Exception):  # noqa: BLE001 — expired, malformed, blacklisted
            response = Response(
                {"detail": "Refresh token is invalid or expired."},
                status=status.HTTP_401_UNAUTHORIZED,
            )
            response.delete_cookie(
                settings.REFRESH_COOKIE_NAME, path=settings.REFRESH_COOKIE_PATH
            )
            return response

        data = serializer.validated_data
        response = Response({"access": data["access"]})
        # ROTATE_REFRESH_TOKENS is on, so a new refresh comes back and the old one is
        # blacklisted. Move it into the cookie rather than the body.
        if "refresh" in data:
            _set_refresh_cookie(response, data["refresh"])
        return response


class LogoutView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        raw = request.COOKIES.get(settings.REFRESH_COOKIE_NAME)
        if raw:
            try:
                RefreshToken(raw).blacklist()
            except TokenError:
                pass  # already expired or blacklisted; clearing the cookie is enough

        response = Response(status=status.HTTP_204_NO_CONTENT)
        # Both halves matter: blacklisting without clearing leaves a stale cookie that
        # 401s confusingly on the next load; clearing without blacklisting leaves a
        # live token that logout did not actually revoke.
        response.delete_cookie(
            settings.REFRESH_COOKIE_NAME, path=settings.REFRESH_COOKIE_PATH
        )
        return response


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get_throttles(self):
        # Deletion asks for the password, so it gets the login ceiling. Reading /me
        # stays unthrottled — the app calls it on every load.
        if self.request.method == "DELETE":
            self.throttle_scope = "login"
            return super().get_throttles()
        return []

    def delete(self, request):
        """Delete the account, everything it owns, its files, and its sessions."""
        password = request.data.get("password") or ""
        if not password or not request.user.check_password(password):
            return Response(
                {"detail": "Incorrect password."}, status=status.HTTP_400_BAD_REQUEST
            )
        delete_account(request.user)
        response = Response(status=status.HTTP_204_NO_CONTENT)
        response.delete_cookie(
            settings.REFRESH_COOKIE_NAME, path=settings.REFRESH_COOKIE_PATH
        )
        return response

    def get(self, request):
        athlete = Athlete.objects.filter(user=request.user).first()
        if athlete is None:
            athlete = Athlete.objects.create(
                user=request.user, display_name=request.user.username
            )
        return Response(_session_payload(athlete))


#: Profile fields that change the HR targets inside planned workouts.
def _watch_alerts(athlete) -> tuple:
    """Settings that change only the watch copy (not stored steps): a change re-sends."""
    return (athlete.watch_alert_high_only, athlete.watch_alert_hr, athlete.watch_pace_alerts,
            athlete.watch_pace_slow_s, athlete.watch_pace_fast_s)


HR_SETTING_FIELDS = ("hr_easy_custom", "hr_easy_min", "hr_easy_max", "hr_ceiling",
                     "zones_source", "max_hr", "resting_hr", "run_by_hr", "hr_walk_resume",
                     "watch_alert_high_only", "watch_alert_hr",
                     "watch_pace_alerts", "watch_pace_slow_s", "watch_pace_fast_s")

#: The subset that changes the zones themselves (not just the easy-run range).
ZONE_FIELDS = ("zones_source", "max_hr", "resting_hr")


def _queue_rezone(athlete_id: int) -> None:
    from django.db import transaction

    def send():
        try:
            from apps.activities.tasks import rezone_athlete

            rezone_athlete.delay(athlete_id)
        except Exception:  # noqa: BLE001 — no broker in a one-off script
            pass

    transaction.on_commit(send)


class AthleteDetailView(generics.RetrieveUpdateAPIView):
    """The requesting athlete's own profile. There is no lookup by id, by design."""

    serializer_class = AthleteSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        return Athlete.objects.get(user=self.request.user)

    def update(self, request, *args, **kwargs):
        """Save the profile; when the training days change, move the active plan's
        future workouts onto them (apps.planning.reflow), and when the number of runs a
        week must change, re-lay the future weeks (apps.planning.relayout, R8 §A) — in
        the same transaction.

        The response carries `plan_reflow`: {moved, dropped, watch_updated,
        watch_removed, regenerated, notes}, or null when nothing in the plan changed.
        """
        from django.db import transaction

        from apps.ingest.weather_services import refresh_location
        from apps.planning.reflow import reflow_active_plan
        from apps.planning.relayout import relayout_active_plan

        athlete = self.get_object()
        days_before = (athlete.available_days, athlete.long_run_day)
        runs_before = athlete.runs_per_week
        strength_before = athlete.strength_per_week
        from .profile_params import SETTING_KEYS, _column, record_setting_change

        settings_before = {k: _column(athlete, k) for k in SETTING_KEYS}
        hr_before = tuple(getattr(athlete, k) for k in HR_SETTING_FIELDS)
        mode_before = athlete.hr_mode()
        alerts_before = _watch_alerts(athlete)
        zones_before = tuple(getattr(athlete, k) for k in ZONE_FIELDS)
        rebanded = None
        with transaction.atomic():
            response = super().update(request, *args, **kwargs)
            athlete.refresh_from_db()
            # R18: when an explicit setting changed (newer than a memory fact → it wins).
            for key, before in settings_before.items():
                after = _column(athlete, key)
                if after != before:
                    record_setting_change(athlete, key, after)
            if any(_column(athlete, k) != v for k, v in settings_before.items()):
                fresh = self.get_serializer(athlete).data
                response.data.update({k: fresh[k] for k in ("sleep_need", "effective")})
            days_changed = (athlete.available_days, athlete.long_run_day) != days_before
            runs_changed = athlete.runs_per_week != runs_before
            reflowed = reflow_active_plan(athlete) if days_changed else None
            relaid = None
            if runs_changed or (days_changed and athlete.runs_per_week):
                relaid = relayout_active_plan(athlete)
            # HR settings changed: future workouts (and the watch) get the new targets.
            if tuple(getattr(athlete, k) for k in HR_SETTING_FIELDS) != hr_before:
                from apps.planning.reband import reband_future_workouts

                rebanded = reband_future_workouts(
                    athlete, resync_all=athlete.hr_mode() != mode_before
                    or _watch_alerts(athlete) != alerts_before)
            # Zones themselves moved: recount time-in-zone on past runs so history
            # is measured with the same zones as today.
            if tuple(getattr(athlete, k) for k in ZONE_FIELDS) != zones_before:
                _queue_rezone(athlete.pk)
        response.data["hr_reband"] = rebanded
        if athlete.location_source != "city":
            refresh_location(athlete)
            response.data.update({k: getattr(athlete, k) for k in (
                "location_lat", "location_lon", "location_name", "location_source")})
        response.data["plan_reflow"] = _merge_reflow(reflowed, relaid)
        # R13 §4: strength sessions follow the choice and the (maybe moved) runs.
        if athlete.strength_per_week != strength_before or (
                (days_changed or runs_changed) and athlete.strength_per_week):
            from apps.planning.strength_service import place_for

            placed = place_for(athlete)
            if athlete.strength_per_week != strength_before:
                response.data["strength_reflow"] = placed
        return response


def _merge_reflow(reflowed: dict | None, relaid: dict | None) -> dict | None:
    if reflowed is None and relaid is None:
        return None
    merged = {"moved": 0, "dropped": 0, "watch_updated": 0, "watch_removed": 0,
              "regenerated": 0, "notes": []}
    for part in (reflowed, relaid):
        for key, value in (part or {}).items():
            merged[key] = merged[key] + value
    return merged
