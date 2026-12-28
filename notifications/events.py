"""Creating notifications (version B). Event notifications are written when something
happens (a tip is evaluated, someone reacts…); time-based ones (kick-off soon, favourite
team plays, summaries) are produced lazily by refresh_for() when the user opens the app."""
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from .models import Notification, Preferences


def notify(user, kind, text, url="", key=""):
    prefs = Preferences.objects.filter(user=user).first()
    if prefs and not prefs.wants(kind):
        return None
    if key:
        n, _ = Notification.objects.get_or_create(user=user, key=key, defaults={"kind": kind, "text": text[:300], "url": url})
        return n
    return Notification.objects.create(user=user, kind=kind, text=text[:300], url=url)


def _match_name(m):
    return f"{m.home_team} – {m.away_team}"


def _ordinal(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


# ---------------------------------------------------------------- events
def notify_group_invite(user, community, by):
    who = by.nickname if by else "Someone"
    notify(user, "group", f"{who} invited you to the group “{community.name}”", reverse("communities:list"),
           key=f"inv:{community.pk}")


def notify_member_joined(community, user):
    if community.owner_id and community.owner_id != user.pk:
        notify(community.owner, "group", f"{user.nickname} joined your group “{community.name}”",
               reverse("communities:members", args=[community.pk]), key=f"join:{community.pk}:{user.pk}")


def notify_tip_interaction(prediction, actor, what, text=""):
    if prediction.user_id == actor.pk:
        return
    m = prediction.match
    verb = {"like": "liked", "dislike": "disliked", "comment": "commented on"}[what]
    msg = f"{actor.nickname} {verb} your tip {prediction.score} on {_match_name(m)}"
    if text:
        msg += f": “{text[:80]}”"
    key = "" if what == "comment" else f"react:{prediction.pk}:{actor.pk}:{what}"
    notify(prediction.user, "tip", msg, m.get_absolute_url() + "#my-tip-social", key=key)


def rank_snapshot(user_ids):
    """Ranks of these users in their (non-global) groups, to detect changes after evaluation."""
    from communities.models import Community
    from communities.ranking import community_ranking

    snap = {}
    for g in Community.objects.filter(members__in=user_ids, is_global=False).distinct():
        snap[g] = {row["user"].pk: row["rank"] for row in community_ranking(g)}
    return snap


def notify_evaluation(match, predictions, before):
    url = reverse("matches:my_bets")
    for p in predictions:
        notify(p.user, "result",
               f"+{p.points} point{'s' if p.points != 1 else ''}: {match.home_team} {match.home_score}:{match.away_score} "
               f"{match.away_team} (your tip {p.score})", url, key=f"res:{p.pk}")
    after = rank_snapshot([p.user_id for p in predictions])
    for g, ranks in after.items():
        old = before.get(g, {})
        for uid, rank in ranks.items():
            if uid in old and old[uid] != rank:
                from accounts.models import User
                word = "moved up" if rank < old[uid] else "dropped"
                notify(User.objects.get(pk=uid), "group", f"You {word} to {_ordinal(rank)} place in “{g.name}”",
                       reverse("communities:rankings", args=[g.pk]), key=f"rank:{g.pk}:{match.pk}:{uid}")


# ---------------------------------------------------------------- time-based (lazy)
def refresh_for(user, now=None):
    from communities.models import Attendance, Community
    from communities.ranking import community_ranking
    from matches.models import BetComment, Match, Prediction

    now = now or timezone.now()
    soon = Match.objects.filter(status=Match.SCHEDULED, kickoff__gt=now).select_related("home_team", "away_team", "league")

    # green: a match I tipped starts within 24 hours
    for p in Prediction.objects.filter(user=user, match__in=soon.filter(kickoff__lte=now + timedelta(hours=24))).select_related("match"):
        m = p.match
        notify(user, "match", f"Kick-off {timezone.localtime(m.kickoff):%a %H:%M}: {_match_name(m)} · your tip {p.score}",
               m.get_absolute_url(), key=f"kick:{m.pk}")

    # orange: favourite team plays within 48 h and I have not tipped yet; favourite league: one per day
    fav_names = [n for n in user.favorite_teams.values_list("name", flat=True)]
    tipped = set(Prediction.objects.filter(user=user).values_list("match_id", flat=True))
    window = soon.filter(kickoff__lte=now + timedelta(hours=48))
    for m in window:
        if m.pk in tipped:
            continue
        for side in (m.home_team, m.away_team):
            if side.name in fav_names:
                notify(user, "favourite", f"{side.name} plays {timezone.localtime(m.kickoff):%a %H:%M}: {_match_name(m)} – place your tip",
                       m.get_absolute_url(), key=f"fav:{m.pk}")
    tomorrow = timezone.localdate(now) + timedelta(days=1)
    for league in user.favorite_leagues.all():
        n = soon.filter(league=league, kickoff__date=tomorrow).count()
        if n:
            notify(user, "favourite", f"{n} {league.name} match{'es' if n > 1 else ''} tomorrow",
                   reverse("matches:list") + f"?league={league.code}", key=f"favl:{league.pk}:{tomorrow}")

    # pink: summaries – round = calendar week (Mon–Sun), every 3rd week the last 3 rounds, in January the year
    today = timezone.localdate(now)
    this_monday = today - timedelta(days=today.weekday())
    year, week, _ = (this_monday - timedelta(days=7)).isocalendar()
    _summary(user, this_monday - timedelta(days=7), this_monday, f"sum:w:{year}-{week}", f"Last round (week {week})")
    if week % 3 == 0:
        _summary(user, this_monday - timedelta(days=21), this_monday, f"sum:3w:{year}-{week}", "Last 3 rounds")
    if today.month == 1:
        start = today.replace(year=today.year - 1, month=1, day=1)
        _summary(user, start, start.replace(year=start.year + 1), f"sum:y:{start.year}", f"Your {start.year}")

    # pink: weekly activity of each of my groups (FR4)
    start, end = this_monday - timedelta(days=7), this_monday
    for g in Community.objects.filter(memberships__user=user, is_global=False):
        members = g.members.all()
        tips = Prediction.objects.filter(user__in=members, created_at__date__gte=start, created_at__date__lt=end).count()
        evaluated = Match.objects.filter(predictions__user__in=members, status=Match.FINISHED,
                                         kickoff__date__gte=start, kickoff__date__lt=end).distinct().count()
        comments = BetComment.objects.filter(prediction__user__in=members, created_at__date__gte=start, created_at__date__lt=end).count()
        going = Attendance.objects.filter(user__in=members, going=True, updated_at__date__gte=start, updated_at__date__lt=end).count()
        if not (tips or evaluated or comments or going):
            continue
        rows = community_ranking(g)
        leader = rows[0]["user"].nickname if rows and rows[0]["stats"]["points"] else None
        parts = []
        if tips:
            parts.append(f"{tips} new tip{'s' if tips != 1 else ''}")
        if evaluated:
            parts.append(f"{evaluated} match{'es' if evaluated != 1 else ''} evaluated")
        if comments:
            parts.append(f"{comments} comment{'s' if comments != 1 else ''}")
        if going:
            parts.append(f"{going} going to a match together")
        text = f"“{g.name}” last week: " + ", ".join(parts) + (f". {leader} leads the ranking." if leader else ".")
        notify(user, "summary", text, reverse("communities:rankings", args=[g.pk]), key=f"grp:{g.pk}:{year}-{week}")


def _summary(user, start, end, key, title):
    from communities.models import Community
    from communities.ranking import community_ranking
    from matches.models import Prediction

    if user.date_joined.date() >= end:
        return  # did not exist yet
    preds = Prediction.objects.filter(user=user, match__kickoff__date__gte=start, match__kickoff__date__lt=end)
    tips = preds.count()
    points = sum(p.points or 0 for p in preds)
    exact = sum(1 for p in preds if p.points == 3)
    text = f"{title}: {tips} tip{'s' if tips != 1 else ''}, +{points} point{'s' if points != 1 else ''}"
    if exact:
        text += f", {exact} exact score{'s' if exact != 1 else ''}"
    best = None
    for g in Community.objects.filter(memberships__user=user, is_global=False):
        for row in community_ranking(g):
            if row["user"].pk == user.pk and (best is None or row["rank"] < best[1]):
                best = (g.name, row["rank"])
    if best:
        text += f" · {_ordinal(best[1])} in “{best[0]}”"
    notify(user, "summary", text, reverse("matches:my_bets"), key=key)
