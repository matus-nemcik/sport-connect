from datetime import timedelta
from itertools import groupby

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from communities import visits
from communities.models import Attendance, Community

from notifications.events import notify_tip_interaction

from sportconnect.variants import only

from .cards import annotate_cards, chip_context, chip_filter
from .football_data import sync_if_stale
from .models import BetComment, League, Match, Prediction, Reaction, Team


class PredictionForm(forms.Form):
    home_score = forms.IntegerField(min_value=0, max_value=20)
    away_score = forms.IntegerField(min_value=0, max_value=20)
    comment = forms.CharField(max_length=140, required=False)


def _visible_matches(tab):
    now = timezone.now()
    qs = Match.objects.select_related("league", "home_team", "away_team")
    if tab == "closed":
        return qs.filter(
            Q(status__in=[Match.FINISHED, Match.LIVE]) | Q(kickoff__lte=now),
            kickoff__gte=now - timedelta(days=14),
        ).exclude(status=Match.CANCELLED).order_by("-kickoff")
    return qs.filter(status=Match.SCHEDULED, kickoff__gt=now, kickoff__lte=now + timedelta(days=21))


def _day_range(offset_days, length_days=1):
    def rng():
        start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=offset_days)
        return start, start + timedelta(days=length_days)
    return rng


WHEN_RANGES = {"today": _day_range(0), "tomorrow": _day_range(1), "week": _day_range(0, 7)}
WHEN_CHOICES = [("", "Any time"), ("today", "Today"), ("tomorrow", "Tomorrow"), ("week", "Next 7 days")]


@login_required
def match_list(request):
    try:
        sync_if_stale()
    except Exception:  # never break the page because the external API failed
        pass
    tab = "closed" if request.GET.get("tab") == "closed" else "upcoming"
    q = request.GET.get("q", "").strip()
    league_code = request.GET.get("league", "")
    user = request.user

    fav_league_ids = set(user.favorite_leagues.values_list("pk", flat=True))
    # Compare teams by name too: the same club may exist twice (demo data vs. API).
    fav_team_names = {n.lower() for n in user.favorite_teams.values_list("name", flat=True)}

    matches = _visible_matches(tab)
    if q:
        matches = matches.filter(Q(home_team__name__icontains=q) | Q(away_team__name__icontains=q)
                                 | Q(home_team__short_name__icontains=q) | Q(away_team__short_name__icontains=q))
    if league_code and league_code != "fav":
        matches = matches.filter(league__code=league_code)
    when = request.GET.get("when", "") if tab == "upcoming" else ""
    if when in WHEN_RANGES:
        start, end = WHEN_RANGES[when]()
        matches = matches.filter(kickoff__gte=start, kickoff__lt=end)
    else:
        when = ""
    untipped = tab == "upcoming" and request.GET.get("untipped") == "1"
    if untipped:
        matches = matches.exclude(predictions__user=user)

    matches = list(matches)
    tips = {p.match_id: p for p in Prediction.objects.filter(user=user, match__in=matches)}
    for m in matches:
        m.my_tip = tips.get(m.pk)
        m.home_fav = m.home_team.name.lower() in fav_team_names
        m.away_fav = m.away_team.name.lower() in fav_team_names
        m.is_favorite = m.home_fav or m.away_fav
    if league_code == "fav":
        matches = [m for m in matches if m.is_favorite or m.league_id in fav_league_ids]

    # Matches of favourite teams first ("Favorites"); they also stay in their league below.
    favorites = [m for m in matches if m.is_favorite]

    # Favourite leagues first (alphabetically), then the others in the usual order.
    def league_key(m):
        if m.league_id in fav_league_ids:
            return (0, m.league.name.lower(), 0)
        return (1, m.league.order, m.league.name.lower())

    groups = [(league, list(items)) for league, items in
              groupby(sorted(matches, key=league_key), key=lambda m: m.league)]

    leagues = League.objects.filter(matches__in=_visible_matches(tab)).distinct()
    if request.variant == "a":
        return _home(request, matches, fav_league_ids, {
            "tab": tab, "q": q, "league_code": league_code, "leagues": leagues,
            "when": when, "untipped": untipped, "when_choices": WHEN_CHOICES,
            "active_filters": sum(map(bool, (league_code, when, untipped))),
            "has_favorites": bool(fav_league_ids or fav_team_names), "nav": "matches",
        })
    return render(request, "matches/list.html", {
        "groups": groups, "favorites": favorites, "fav_league_ids": fav_league_ids,
        "tab": tab, "q": q, "league_code": league_code, "leagues": leagues,
        "when": when, "untipped": untipped, "when_choices": WHEN_CHOICES,
        "active_filters": sum(map(bool, (league_code, when, untipped))),
        "has_favorites": bool(fav_league_ids or fav_team_names), "nav": "matches",
    })


def _interactions(matches, user):
    """Version A, FR2: counts shown on each Home card and what my friends did.
    Comments = comments written with a tip + comments under tips; reactions = likes + dislikes;
    going = people who said "I'm going". interactions = reactions + comments + going."""
    from friends.models import friend_ids

    ids = [m.pk for m in matches]
    friends = friend_ids(user)
    tips = dict(Prediction.objects.filter(match__in=ids).values_list("match").annotate(n=Count("pk")))
    tip_notes = dict(Prediction.objects.filter(match__in=ids).exclude(comment="").values_list("match").annotate(n=Count("pk")))
    comments = dict(BetComment.objects.filter(prediction__match__in=ids).values_list("prediction__match").annotate(n=Count("pk")))
    reactions = dict(Reaction.objects.filter(prediction__match__in=ids).values_list("prediction__match").annotate(n=Count("pk")))
    going = dict(Attendance.objects.filter(match__in=ids, going=True).values_list("match").annotate(n=Count("pk")))
    activity = {}
    if friends:
        rows = list(Prediction.objects.filter(match__in=ids, user__in=friends).values_list("match", "user__nickname"))
        rows += list(BetComment.objects.filter(prediction__match__in=ids, user__in=friends).values_list("prediction__match", "user__nickname"))
        rows += list(Reaction.objects.filter(prediction__match__in=ids, user__in=friends).values_list("prediction__match", "user__nickname"))
        rows += list(Attendance.objects.filter(match__in=ids, user__in=friends, going=True).values_list("match", "user__nickname"))
        for mid, nick in rows:
            activity.setdefault(mid, []).append(nick)
    for m in matches:
        m.n_tips = tips.get(m.pk, 0)
        m.n_comments = comments.get(m.pk, 0) + tip_notes.get(m.pk, 0)
        m.n_reactions = reactions.get(m.pk, 0)
        m.n_going = going.get(m.pk, 0)
        m.n_interactions = m.n_reactions + m.n_comments + m.n_going
        acts = activity.get(m.pk, [])
        m.friend_score = len(acts)  # only colours the card, does not move it
        m.friend_names = sorted(set(acts))
    return matches


@login_required
def match_counts(request, pk):
    """Fresh numbers for one Home card after a like, comment, tip or visit in its panel."""
    m = get_object_or_404(Match, pk=pk)
    _interactions([m], request.user)
    return JsonResponse({"tips": m.n_tips, "comments": m.n_comments, "reactions": m.n_reactions,
                         "going": m.n_going, "friends": m.friend_names})


def _home(request, matches, fav_league_ids, ctx):
    """Version A, FR1 + FR7: Home – by day first, then league; inside a league the matches
    with the most interactions come first. A tap unrolls the match in place."""
    _interactions(matches, request.user)
    desc = ctx["tab"] == "closed"

    def day(m):
        return timezone.localtime(m.kickoff).date()

    days = []
    for d, items in groupby(sorted(matches, key=lambda m: (day(m), m.kickoff), reverse=desc), key=day):
        items = list(items)
        leagues = []
        for league, ms in groupby(sorted(items, key=lambda m: (m.league_id not in fav_league_ids, m.league.order, m.league.name)),
                                  key=lambda m: m.league):
            # most interactions (reactions + comments + going) first; friends only change the colour
            ms = sorted(ms, key=lambda m: (-m.n_interactions, -m.n_tips, m.kickoff))
            leagues.append((league, ms))
        days.append((d, leagues))
    return render(request, "matches/home.html", {**ctx, "days": days, "fav_league_ids": fav_league_ids})


@login_required
@only("a")
def home_panel(request, pk):
    """The part that unrolls under a match on Home: my tip, tips of my groups and friends, visits."""
    from friends.models import friend_ids

    match = get_object_or_404(Match.objects.select_related("league", "home_team", "away_team"), pk=pk)
    user = request.user
    my_tip = Prediction.objects.filter(user=user, match=match).first()
    communities = list(user.communities.all())
    people = set(friend_ids(user))
    for c in communities:
        if not c.is_global:
            people.update(c.members.values_list("pk", flat=True))
    people.discard(user.pk)
    bets = list(Prediction.objects.filter(match=match, user__in=people).select_related("user")
                .annotate(likes=Count("reactions", filter=Q(reactions__value=Reaction.LIKE)),
                          dislikes=Count("reactions", filter=Q(reactions__value=Reaction.DISLIKE)))
                .order_by("user__nickname"))
    mine = {r.prediction_id: r.value for r in Reaction.objects.filter(user=user, prediction__in=bets)}
    for b in bets:
        b.my_reaction = mine.get(b.pk)
    _attach_social(bets + ([my_tip] if my_tip else []))
    return render(request, "matches/_home_panel.html", {
        "match": match, "my_tip": my_tip, "bets": bets, **_watch_groups(request, match),
        **visits.summary(match, user, with_friends=True),
        "community": None,
    })


@login_required
def going(request, pk):
    """Who of the people I know is going to watch the match, and from which group I know them."""
    match = get_object_or_404(Match.objects.select_related("league", "home_team", "away_team"), pk=pk)
    return render(request, "matches/going.html", {
        "match": match, **visits.summary(match, request.user, with_friends=request.variant == "a"),
        "nav": "matches",
    })


@login_required
def match_detail(request, pk):
    match = get_object_or_404(Match.objects.select_related("league", "home_team", "away_team"), pk=pk)
    user = request.user
    my_tip = Prediction.objects.filter(user=user, match=match).first()
    fav_names = {n.lower() for n in user.favorite_teams.values_list("name", flat=True)}
    match.home_fav = match.home_team.name.lower() in fav_names
    match.away_fav = match.away_team.name.lower() in fav_names
    match.league_fav = user.favorite_leagues.filter(pk=match.league_id).exists()
    editing = match.is_open and (my_tip is None or request.GET.get("edit") == "1")

    if request.method == "POST":
        if not match.is_open:
            messages.error(request, "Tips are closed, the match has already started.")
            return redirect("matches:detail", pk=pk)
        form = PredictionForm(request.POST)
        if form.is_valid():
            Prediction.objects.update_or_create(user=user, match=match, defaults=form.cleaned_data)
            messages.success(request, "Prediction saved" if my_tip is None else "Prediction updated")
            url = f"{match.get_absolute_url()}"
            if request.GET.get("community"):
                url += f"?community={request.GET['community']}"
            return redirect(url)
        editing = True
    else:
        initial = ({"home_score": my_tip.home_score, "away_score": my_tip.away_score, "comment": my_tip.comment}
                   if my_tip else {"home_score": 0, "away_score": 0})  # new tip starts at 0:0
        form = PredictionForm(initial=initial)

    # Community bets (members' tips with reactions)
    communities = list(user.communities.all())
    community = None
    cid = request.GET.get("community")
    if cid:
        community = next((c for c in communities if str(c.pk) == cid), None)
    if community is None:
        community = next((c for c in communities if not c.is_global), communities[0] if communities else None)
    bets = []
    if community:
        bets = list(
            Prediction.objects.filter(match=match, user__in=community.members.all()).exclude(user=user)
            .select_related("user")
            .annotate(likes=Count("reactions", filter=Q(reactions__value=Reaction.LIKE)),
                      dislikes=Count("reactions", filter=Q(reactions__value=Reaction.DISLIKE)))
            .order_by("user__nickname")
        )
        mine = {r.prediction_id: r.value for r in Reaction.objects.filter(user=user, prediction__in=bets)}
        for b in bets:
            b.my_reaction = mine.get(b.pk)
        _attach_social(bets)
    if my_tip:
        _attach_social([my_tip])

    return render(request, "matches/detail.html", {
        "match": match, "my_tip": my_tip, "form": form, "editing": editing,
        "communities": communities, "community": community, "bets": bets, "nav": "matches",
        "open_thread": request.GET.get("thread", ""),
        **_watch_groups(request, match),
    })


def _watch_groups(request, match):
    """'Watching together': my one answer for the match and who of each of my groups
    (and my friends in version A) is going. Nothing once the match is over."""
    if match.status == Match.FINISHED or match.kickoff < timezone.now() - timedelta(hours=3):
        return {"watch_groups": [], "watch_mine": None}
    circles = visits.circles(match, request.user, with_friends=request.variant == "a")
    return {"watch_groups": circles, "watch_mine": visits.my_answer(match, request.user)}


def _attach_social(predictions):
    """Who liked / disliked each tip and its comment thread (newest last)."""
    ids = [p.pk for p in predictions]
    reactions = Reaction.objects.filter(prediction__in=ids).select_related("user").order_by("user__nickname")
    comments = BetComment.objects.filter(prediction__in=ids).select_related("user")
    by_pred = {p.pk: p for p in predictions}
    for p in predictions:
        p.likers, p.dislikers, p.thread = [], [], []
    for r in reactions:
        (by_pred[r.prediction_id].likers if r.value == Reaction.LIKE else by_pred[r.prediction_id].dislikers).append(r.user)
    for c in comments:
        by_pred[c.prediction_id].thread.append(c)


def _can_interact(user, prediction):
    """The tip's author, or anyone who shares a community with them."""
    if prediction.user_id == user.pk:
        return True
    return Community.objects.filter(memberships__user=user).filter(memberships__user=prediction.user_id).exists()


def _back_to_match(prediction, post, anchor="#community-bets", thread=None):
    url = prediction.match.get_absolute_url()
    params = []
    if post.get("community"):
        params.append(f"community={post['community']}")
    if thread:
        params.append(f"thread={thread}")
    if params:
        url += "?" + "&".join(params)
    return redirect(url + anchor)


@login_required
@require_POST
def react(request, pk):
    prediction = get_object_or_404(Prediction.objects.select_related("match"), pk=pk)
    if prediction.user_id == request.user.pk or not _can_interact(request.user, prediction):
        raise Http404
    value = Reaction.LIKE if request.POST.get("value") == "like" else Reaction.DISLIKE
    existing = Reaction.objects.filter(prediction=prediction, user=request.user).first()
    if existing and existing.value == value:
        existing.delete()  # clicking the same reaction again removes it
    else:
        Reaction.objects.update_or_create(prediction=prediction, user=request.user, defaults={"value": value})
        notify_tip_interaction(prediction, request.user, "like" if value == Reaction.LIKE else "dislike")
    if request.headers.get("X-Requested-With") == "fetch":
        # Background request from app.js: the page is not reloaded, so an unsaved tip stays.
        counts = prediction.reactions.aggregate(
            likes=Count("pk", filter=Q(value=Reaction.LIKE)), dislikes=Count("pk", filter=Q(value=Reaction.DISLIKE)))
        mine = Reaction.objects.filter(prediction=prediction, user=request.user).values_list("value", flat=True).first()
        _attach_social([prediction])
        return JsonResponse({**counts, "mine": mine,
                             "likers": [u.nickname for u in prediction.likers],
                             "dislikers": [u.nickname for u in prediction.dislikers]})
    return _back_to_match(prediction, request.POST)


@login_required
@require_POST
def comment(request, pk):
    """Comment on a tip (FR: community bets). Works with and without JavaScript."""
    prediction = get_object_or_404(Prediction.objects.select_related("match"), pk=pk)
    if not _can_interact(request.user, prediction):
        raise Http404
    text = request.POST.get("text", "").strip()[:280]
    is_fetch = request.headers.get("X-Requested-With") == "fetch"
    if not text:
        if is_fetch:
            return JsonResponse({"error": "Write something first."}, status=400)
        return _back_to_match(prediction, request.POST, f"#bet-{pk}", thread=pk)
    c = BetComment.objects.create(prediction=prediction, user=request.user, text=text)
    notify_tip_interaction(prediction, request.user, "comment", text)
    if is_fetch:
        return JsonResponse({
            "id": c.pk, "nickname": request.user.nickname, "initial": request.user.initial, "text": c.text,
            "when": "just now", "count": prediction.bet_comments.count(),
        })
    return _back_to_match(prediction, request.POST, f"#bet-{pk}", thread=pk)


@login_required
def my_bets(request):
    user = request.user
    code = request.GET.get("league", "")
    matches = list(Match.objects.filter(predictions__user=user)
                   .select_related("league", "home_team", "away_team").order_by("kickoff"))
    annotate_cards(matches, user)
    ctx = chip_context(matches, user, code)
    matches = chip_filter(matches, user, code)
    upcoming = [m for m in matches if m.is_open]
    in_play = [m for m in matches if not m.is_open and m.my_tip.points is None]
    finished = sorted((m for m in matches if m.my_tip.points is not None), key=lambda m: m.kickoff, reverse=True)
    return render(request, "matches/my_bets.html", {
        **ctx, "upcoming": upcoming, "in_play": in_play, "finished": finished,
        "stats": user.stats(), "nav": "bets",
    })


def _same_club(team):
    """The club may exist twice (demo data vs. API), so match teams by name."""
    return Q(home_team__name__iexact=team.name) | Q(away_team__name__iexact=team.name)


@login_required
def team_search(request):
    """Club suggestions for the Matches search box (2+ characters)."""
    q = request.GET.get("q", "").strip()
    if len(q) < 2:
        return JsonResponse({"results": []})
    now = timezone.now()
    teams = (Team.objects.filter(Q(name__icontains=q) | Q(short_name__icontains=q) | Q(tla__iexact=q))
             .annotate(upcoming=Count("home_matches", filter=Q(home_matches__kickoff__gt=now), distinct=True)
                       + Count("away_matches", filter=Q(away_matches__kickoff__gt=now), distinct=True))
             .order_by("-upcoming", "name")[:30])
    results, seen = [], set()
    for t in teams:
        if t.name.lower() in seen:
            continue
        seen.add(t.name.lower())
        results.append({"id": t.pk, "name": t.name, "crest": t.crest_url, "tla": t.tla or t.name[:3].upper(),
                        "upcoming": t.upcoming, "url": reverse("matches:team", args=[t.pk])})
        if len(results) == 8:
            break
    return JsonResponse({"results": results})


@login_required
def team_page(request, pk):
    """A club: crest, name, favourite star and only its matches."""
    team = get_object_or_404(Team, pk=pk)
    user = request.user
    now = timezone.now()
    matches = list(Match.objects.filter(_same_club(team), kickoff__gte=now - timedelta(days=30))
                   .exclude(status=Match.CANCELLED)
                   .select_related("league", "home_team", "away_team").order_by("kickoff"))
    annotate_cards(matches, user)
    upcoming = [m for m in matches if m.status != Match.FINISHED and m.kickoff > now - timedelta(hours=3)]
    results = sorted((m for m in matches if m not in upcoming), key=lambda m: m.kickoff, reverse=True)
    leagues = sorted({m.league.name for m in matches})
    is_fav = user.favorite_teams.filter(name__iexact=team.name).exists()
    return render(request, "matches/team.html", {
        "team": team, "upcoming": upcoming, "results": results, "leagues": leagues,
        "is_fav": is_fav, "nav": "matches",
    })


@login_required
@require_POST
def delete_tip(request, pk):
    """Cancel my tip before kickoff; its comments and reactions go with it."""
    match = get_object_or_404(Match, pk=pk)
    tip = Prediction.objects.filter(user=request.user, match=match).first()
    if tip is None:
        return redirect(match.get_absolute_url())
    if not match.is_open:
        messages.error(request, "The match has started, the tip can no longer be cancelled.")
        return redirect(match.get_absolute_url())
    tip.delete()  # cascades to BetComment and Reaction
    messages.success(request, "Tip cancelled")
    return redirect(match.get_absolute_url())


def _favourite_response(request, is_fav, label):
    if request.headers.get("X-Requested-With") == "fetch":
        return JsonResponse({"favorite": is_fav,
                             "message": f"{label} {'added to' if is_fav else 'removed from'} favourites"})
    return redirect(request.POST.get("next") or "matches:list")


@login_required
@require_POST
def toggle_favorite_league(request, code):
    league = get_object_or_404(League, code=code)
    favs = request.user.favorite_leagues
    is_fav = not favs.filter(pk=league.pk).exists()
    (favs.add if is_fav else favs.remove)(league)
    return _favourite_response(request, is_fav, league.name)


@login_required
@require_POST
def toggle_favorite_team(request, pk):
    team = get_object_or_404(Team, pk=pk)
    favs = request.user.favorite_teams
    same_club = favs.filter(name__iexact=team.name)  # the club may exist twice (demo vs. API data)
    if same_club.exists():
        favs.remove(*same_club)
        is_fav = False
    else:
        favs.add(team)
        is_fav = True
    return _favourite_response(request, is_fav, team.name)
