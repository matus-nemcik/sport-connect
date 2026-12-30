"""Version A – social network: friends and public profiles."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import User
from matches.models import Prediction
from sportconnect.variants import only

from .models import Friendship, friend_ids, relation


@login_required
@only("a")
def friend_list(request):
    user = request.user
    ids = friend_ids(user)
    friends = User.objects.filter(pk__in=ids).order_by("nickname")
    stats = {}
    if ids:
        from accounts.models import stats_for
        stats = stats_for(friends)
    for f in friends:
        f.s = stats.get(f.pk)
    tab = request.GET.get("tab", "")
    q = request.GET.get("q", "").strip()
    results = []
    if tab == "add" and len(q) >= 2:
        results = list(User.objects.filter(Q(nickname__icontains=q) | Q(email__iexact=q))
                       .exclude(pk=user.pk).order_by("nickname")[:20])
        for r in results:
            r.rel = relation(user, r)
    requests_in = Friendship.objects.filter(to_user=user, accepted=False).select_related("from_user")
    requests_out = Friendship.objects.filter(from_user=user, accepted=False).select_related("to_user")
    return render(request, "friends/list.html", {
        "friends": friends, "tab": tab, "q": q, "results": results,
        "requests_in": requests_in, "requests_out": requests_out, "nav": "friends",
    })


@login_required
@only("a")
@require_POST
def send_request(request, user_id):
    other = get_object_or_404(User, pk=user_id)
    rel = relation(request.user, other)
    if rel is None:
        Friendship.objects.create(from_user=request.user, to_user=other)
        messages.success(request, f"Friend request sent to {other.nickname}")
    elif rel == "received":  # they already asked me: accept
        Friendship.objects.filter(from_user=other, to_user=request.user).update(accepted=True)
        messages.success(request, f"You and {other.nickname} are now friends")
    return redirect(request.POST.get("next") or "friends:list")


@login_required
@only("a")
@require_POST
def answer_request(request, pk):
    fr = get_object_or_404(Friendship, pk=pk, to_user=request.user, accepted=False)
    if request.POST.get("answer") == "accept":
        fr.accepted = True
        fr.save(update_fields=["accepted"])
        messages.success(request, f"You and {fr.from_user.nickname} are now friends")
    else:
        fr.delete()
        messages.info(request, "Friend request declined")
    return redirect(request.POST.get("next") or "/friends/?tab=requests")


@login_required
@only("a")
@require_POST
def remove(request, user_id):
    """Remove a friend, or cancel a sent request. Works for both sides of the friendship."""
    other = get_object_or_404(User, pk=user_id)
    was_friend = relation(request.user, other) == "friends"
    Friendship.objects.filter(Q(from_user=request.user, to_user=other) | Q(from_user=other, to_user=request.user)).delete()
    messages.info(request, f"{other.nickname} was removed from your friends." if was_friend else "Request cancelled.")
    nxt = request.POST.get("next", "")
    return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else "friends:list")


@login_required
@only("a")
def profile(request, user_id):
    """Another user's profile; what is shown depends on their privacy setting (FR4)."""
    other = get_object_or_404(User, pk=user_id)
    rel = relation(request.user, other)
    vis = other.profile_visibility
    can_see = rel == "self" or vis == "public" or (vis == "friends" and rel == "friends")
    history, upcoming = [], []
    if can_see:
        tips = Prediction.objects.filter(user=other).select_related(
            "match", "match__home_team", "match__away_team", "match__league")
        fav_names = {n.lower() for n in request.user.favorite_teams.values_list("name", flat=True)}

        def cards(predictions):  # match cards (crests, result) with this user's tip on the side
            out = []
            for p in predictions:
                m = p.match
                m.my_tip = p
                m.home_fav = m.home_team.name.lower() in fav_names
                m.away_fav = m.away_team.name.lower() in fav_names
                out.append(m)
            return out

        upcoming = cards(tips.filter(points__isnull=True).order_by("match__kickoff")[:20])
        history = cards(tips.filter(points__isnull=False).order_by("-match__kickoff")[:20])
    return render(request, "friends/profile.html", {
        "other": other, "rel": rel, "can_see": can_see, "stats": other.stats() if can_see else None,
        "history": history, "upcoming": upcoming, "nav": "friends",
    })
