"""Import of leagues, teams, fixtures and results from football-data.org (API v4).

The free tier allows 10 requests per minute; one sync makes one request per
competition listed in settings.FOOTBALL_COMPETITIONS.
"""
import logging
import threading
import time
from datetime import timedelta

import requests
from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import League, Match, SyncState, Team

log = logging.getLogger(__name__)

API_URL = "https://api.football-data.org/v4"

# football-data.org status -> our status
STATUS_MAP = {
    "SCHEDULED": Match.SCHEDULED,
    "TIMED": Match.SCHEDULED,
    "IN_PLAY": Match.LIVE,
    "PAUSED": Match.LIVE,
    "LIVE": Match.LIVE,
    "FINISHED": Match.FINISHED,
    "AWARDED": Match.FINISHED,
    "POSTPONED": Match.POSTPONED,
    "SUSPENDED": Match.POSTPONED,
    "CANCELLED": Match.CANCELLED,
}

# Names shown in the app when the API uses a different one.
LEAGUE_NAMES = {"PD": "La Liga"}

LEAGUE_ORDER = {"PL": 1, "PD": 2, "SA": 3, "BL1": 4, "FL1": 5, "CL": 6}


class FootballDataError(Exception):
    pass


def fetch_competition_matches(code, date_from, date_to, token=None, timeout=8):
    token = token or settings.FOOTBALL_DATA_TOKEN
    if not token:
        raise FootballDataError("FOOTBALL_DATA_TOKEN is not set")
    resp = requests.get(
        f"{API_URL}/competitions/{code}/matches",
        params={"dateFrom": date_from.isoformat(), "dateTo": date_to.isoformat()},
        headers={"X-Auth-Token": token},
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise FootballDataError(f"{code}: HTTP {resp.status_code} {resp.text[:200]}")
    return resp.json()


def _team_fields(data):
    return {
        "name": data.get("name") or data.get("shortName") or "Unknown",
        "short_name": (data.get("shortName") or "")[:40],
        "tla": (data.get("tla") or "")[:5],
        "crest_url": (data.get("crest") or "")[:200],
    }


MATCH_FIELDS = ["league", "home_team", "away_team", "kickoff", "venue", "matchday", "status",
                "home_score", "away_score"]


@transaction.atomic
def import_payload(payload):
    """Store one /competitions/{code}/matches response. Returns (saved, evaluated).

    Uses a handful of bulk queries instead of several queries per match, because the
    app server and the database may be far apart (every round trip costs time).
    """
    comp = payload.get("competition") or {}
    area = (payload.get("area") or {}) or (comp.get("area") or {})
    rows = [m for m in payload.get("matches", [])
            if (m.get("homeTeam") or {}).get("id") and (m.get("awayTeam") or {}).get("id")]
    if not rows:
        return 0, 0

    # League (one per payload)
    c = rows[0].get("competition") or comp
    league, _ = League.objects.update_or_create(
        code=c.get("code") or comp.get("code"),
        defaults={
            "external_id": c.get("id"),
            "name": LEAGUE_NAMES.get(c.get("code")) or (c.get("name") or c.get("code"))[:80],
            "emblem_url": (c.get("emblem") or "")[:200],
            "country": ((rows[0].get("area") or area).get("name") or "")[:60],
            "order": LEAGUE_ORDER.get(c.get("code"), 50),
        },
    )

    # Teams: create missing, update changed
    team_data = {}
    for m in rows:
        for t in (m["homeTeam"], m["awayTeam"]):
            team_data[t["id"]] = _team_fields(t)
    teams = {t.external_id: t for t in Team.objects.filter(external_id__in=team_data)}
    new_teams = [Team(external_id=ext, **f) for ext, f in team_data.items() if ext not in teams]
    if new_teams:
        Team.objects.bulk_create(new_teams)
        teams.update({t.external_id: t for t in Team.objects.filter(external_id__in=[t.external_id for t in new_teams])})
    changed_teams = []
    for ext, f in team_data.items():
        t = teams[ext]
        if any(getattr(t, k) != v for k, v in f.items()):
            for k, v in f.items():
                setattr(t, k, v)
            changed_teams.append(t)
    if changed_teams:
        Team.objects.bulk_update(changed_teams, list(_team_fields({}).keys()))

    # Matches: create missing, update changed
    existing = {m.external_id: m for m in Match.objects.filter(external_id__in=[r["id"] for r in rows])}
    to_create, to_update = [], []
    for r in rows:
        full = (r.get("score") or {}).get("fullTime") or {}
        values = {
            "league": league,
            "home_team": teams[r["homeTeam"]["id"]],
            "away_team": teams[r["awayTeam"]["id"]],
            "kickoff": parse_datetime(r["utcDate"]),
            "venue": (r.get("venue") or "")[:100],
            "matchday": r.get("matchday"),
            "status": STATUS_MAP.get(r.get("status"), Match.SCHEDULED),
            "home_score": full.get("home"),
            "away_score": full.get("away"),
        }
        match = existing.get(r["id"])
        if match is None:
            to_create.append(Match(external_id=r["id"], **values))
        elif any(getattr(match, k) != v for k, v in values.items()):
            for k, v in values.items():
                setattr(match, k, v)
            to_update.append(match)
    if to_create:
        Match.objects.bulk_create(to_create)
    if to_update:
        Match.objects.bulk_update(to_update, MATCH_FIELDS)

    evaluated = 0
    for match in Match.objects.filter(external_id__in=[r["id"] for r in rows], status=Match.FINISHED,
                                      evaluated=False, home_score__isnull=False, away_score__isnull=False):
        match.evaluate()
        evaluated += 1
    return len(rows), evaluated


CATCH_UP_DAYS = 60     # look this far back for matches that never got their result
API_PAUSE_SECONDS = 6.5  # free tier: 10 requests per minute


def _stale_ranges(codes, before):
    """Per competition: (first, last) date of past matches still without a final result.

    Happens when the app was not opened (no sync) during the days after a match,
    so the result fell out of the normal "last 3 days" window.
    """
    now = timezone.now()
    stale = (Match.objects.filter(league__code__in=codes, external_id__isnull=False,
                                  kickoff__lt=now - timedelta(hours=3),
                                  kickoff__gte=now - timedelta(days=CATCH_UP_DAYS))
             .exclude(status__in=[Match.FINISHED, Match.CANCELLED]))
    ranges = {}
    for code, kickoff in stale.values_list("league__code", "kickoff"):
        day = timezone.localtime(kickoff).date()
        if day >= before:
            continue  # covered by the normal window
        first, last = ranges.get(code, (day, day))
        ranges[code] = (min(first, day), max(last, day))
    return ranges


def sync(days_back=3, days_ahead=14, competitions=None, pause=API_PAUSE_SECONDS):
    """Fetch recent results and upcoming fixtures for all configured competitions,
    plus older results that are still missing (catch-up)."""
    today = timezone.localdate()
    date_from, date_to = today - timedelta(days=days_back), today + timedelta(days=days_ahead)
    codes = list(competitions or settings.FOOTBALL_COMPETITIONS)
    requests_plan = [(code, date_from, date_to) for code in codes]
    for code, (first, last) in _stale_ranges(codes, date_from).items():
        requests_plan.append((code, first, min(last + timedelta(days=1), date_from)))

    total_saved = total_eval = 0
    errors = []
    for i, (code, start, end) in enumerate(requests_plan):
        if i and pause:
            time.sleep(pause)  # stay under the API rate limit
        try:
            saved, ev = import_payload(fetch_competition_matches(code, start, end))
            total_saved += saved
            total_eval += ev
        except Exception as exc:  # noqa: BLE001 - record it and continue with the next league
            log.warning("football-data sync failed for %s (%s..%s): %s", code, start, end, exc)
            errors.append(f"{code} {start}..{end}: {exc}")
    # Safety net: evaluate finished matches entered by hand in the admin.
    for match in Match.objects.filter(status=Match.FINISHED, evaluated=False):
        if match.has_result:
            match.evaluate()
            total_eval += 1
    SyncState.objects.update_or_create(
        key="football-data", defaults={"last_run": timezone.now(), "last_error": "\n".join(errors)}
    )
    if total_saved:  # last time fresh data really arrived (shown in the footer)
        SyncState.objects.update_or_create(key="football-data-ok", defaults={"last_run": timezone.now()})
    return total_saved, total_eval, errors


def sync_if_stale():
    """Called from the match list; refreshes data at most every FOOTBALL_SYNC_MINUTES.

    Runs in a background thread so the page never waits for the external API.
    """
    if not (settings.FOOTBALL_SYNC_ON_REQUEST and settings.FOOTBALL_DATA_TOKEN):
        return False
    state, _ = SyncState.objects.get_or_create(key="football-data")
    limit = timezone.now() - timedelta(minutes=settings.FOOTBALL_SYNC_MINUTES)
    # Claim the slot first so parallel requests don't all hit the API.
    stale = Q(last_run__isnull=True) | Q(last_run__lt=limit)
    claimed = SyncState.objects.filter(pk=state.pk).filter(stale).update(last_run=timezone.now())
    if claimed:
        threading.Thread(target=_background_sync, name="football-data-sync", daemon=True).start()
    return bool(claimed)


def _background_sync():
    try:
        saved, evaluated, errors = sync()
        log.info("football-data sync: %s matches saved, %s evaluated, %s errors", saved, evaluated, len(errors))
    except Exception as exc:  # noqa: BLE001
        log.exception("football-data sync crashed")
        SyncState.objects.filter(key="football-data").update(last_error=f"crashed: {exc}")
    finally:
        connection.close()  # this thread's own database connection
