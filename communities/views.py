from datetime import timedelta
from urllib.parse import quote

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404, JsonResponse
from django.template.loader import render_to_string
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import User
from matches.cards import annotate_cards, chip_context, chip_filter
from matches.models import League, Match, Prediction, Reaction
from matches.views import _attach_social as attach_social

from . import visits
from .models import Attendance, Community, Invitation, Membership
from .ranking import community_ranking
from notifications.events import notify_group_invite, notify_member_joined
from sportconnect.variants import needs_accept

PRIVACY_CHOICES = [("private", "Private"), ("public", "Public")]


class CommunityForm(forms.ModelForm):
    privacy = forms.ChoiceField(choices=PRIVACY_CHOICES, widget=forms.RadioSelect, initial="private")

    class Meta:
        model = Community
        fields = ("name", "description")
        labels = {"name": "Group name"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.initial["privacy"] = "private" if self.instance.is_private else "public"

    def save(self, commit=True):
        self.instance.is_private = self.cleaned_data["privacy"] == "private"
        return super().save(commit)


class CreateCommunityForm(CommunityForm):
    invite_emails = forms.CharField(
        required=False, label="Invite friends",
        widget=forms.TextInput(attrs={"placeholder": "friend@email.com, another@email.com"}),
        help_text="Optional. You can invite more people later.",
    )

    def clean_invite_emails(self):
        raw = self.cleaned_data["invite_emails"].replace(";", ",").replace(" ", ",")
        emails = [e.strip().lower() for e in raw.split(",") if e.strip()]
        for e in emails:
            try:
                validate_email(e)
            except forms.ValidationError:
                raise forms.ValidationError(f"“{e}” is not a valid email address.")
        return emails


class InviteForm(forms.Form):
    email = forms.EmailField(label="Friend's email", widget=forms.EmailInput(attrs={"placeholder": "friend@email.com"}))


def invite(community, email, invited_by, needs_accept=False):
    """Add an existing user directly (original version) or send them an invitation to accept
    (versions A and B); remember the e-mail for people without an account.

    Returns (status, user): 'added', 'pending', 'already', 'invited' or 'self'.
    """
    email = email.lower()
    user = User.objects.filter(email__iexact=email).first()
    if user:
        if user == invited_by:
            return "self", user
        if community.has_member(user):
            return "already", user
        if needs_accept:
            Invitation.objects.get_or_create(community=community, email=user.email.lower(),
                                             defaults={"invited_by": invited_by})
            notify_group_invite(user, community, invited_by)
            return "pending", user
        Membership.objects.create(community=community, user=user)
        return "added", user
    Invitation.objects.get_or_create(community=community, email=email, defaults={"invited_by": invited_by})
    return "invited", None


def unknown_emails(emails):
    """E-mails that do not belong to any SportConnect account (often a typo)."""
    known = {e.lower() for e in User.objects.filter(email__in=[e.lower() for e in emails]).values_list("email", flat=True)}
    return [e for e in emails if e.lower() not in known]


@login_required
def check_emails(request):
    """Live check while typing invitations: which e-mails have no account?"""
    emails = [e.strip().lower() for e in request.GET.get("emails", "").replace(";", ",").replace(" ", ",").split(",") if "@" in e]
    return JsonResponse({"unknown": unknown_emails(emails[:20])})


def _get_member_community(request, pk):
    community = get_object_or_404(Community, pk=pk)
    is_member = community.has_member(request.user)
    if community.is_private and not is_member:
        raise Http404
    return community, is_member


@login_required
def community_list(request):
    mine = (Community.objects.filter(pk__in=request.user.communities.values("pk"))
            .annotate(n=Count("memberships", distinct=True)))
    q = request.GET.get("q", "").strip()
    public = (Community.objects.filter(is_private=False).exclude(memberships__user=request.user)
              .annotate(n=Count("memberships", distinct=True)))
    if q:
        public = public.filter(name__icontains=q)
    invitations = (Invitation.objects.filter(email__iexact=request.user.email)
                   .select_related("community", "invited_by").annotate(n=Count("community__memberships", distinct=True)))
    return render(request, "communities/list.html", {
        "mine": mine, "public": public.order_by("-n", "name")[:20], "q": q, "nav": "groups",
        "invitations": invitations,
    })


@login_required
@require_POST
def answer_invitation(request, inv_id):
    """Accept or decline an invitation to a group (versions A and B)."""
    inv = get_object_or_404(Invitation, pk=inv_id, email__iexact=request.user.email)
    community = inv.community
    if request.POST.get("answer") == "accept":
        Membership.objects.get_or_create(community=community, user=request.user)
        inv.delete()
        notify_member_joined(community, request.user)
        messages.success(request, f"You joined “{community.name}”")
        return redirect("communities:rankings", pk=community.pk)
    inv.delete()
    messages.info(request, f"Invitation to “{community.name}” declined")
    return redirect("communities:list")


@login_required
def community_create(request):
    form = CreateCommunityForm(request.POST or None)
    unknown = []
    if request.method == "POST" and form.is_valid():
        unknown = unknown_emails(form.cleaned_data["invite_emails"])
        if unknown and request.POST.get("confirm_unknown") != "1":
            # Probably a typo: show the form again so the email can be fixed (or confirmed).
            return render(request, "communities/create.html", {"form": form, "unknown": unknown, "nav": "groups"})
        with transaction.atomic():
            community = form.save(commit=False)
            community.owner = request.user
            community.save()
            Membership.objects.create(community=community, user=request.user)
            results = [invite(community, e, request.user, needs_accept(request))
                       for e in form.cleaned_data["invite_emails"]]
        added = [u.nickname for status, u in results if status == "added"]
        pending = [u.nickname for status, u in results if status == "pending"]
        invited = [e for e, (status, _) in zip(form.cleaned_data["invite_emails"], results) if status == "invited"]
        msg = f"Group “{community.name}” created"
        if added:
            msg += ". Added: " + ", ".join(added)
        if pending:
            msg += ". Invitation sent to: " + ", ".join(pending) + " (they join after accepting)"
        if invited:
            msg += ". Invited (no account yet): " + ", ".join(invited)
        messages.success(request, msg)
        return redirect("communities:rankings", pk=community.pk)
    return render(request, "communities/create.html", {"form": form, "nav": "groups"})


@login_required
def community_detail(request, pk, tab="rankings"):
    community, is_member = _get_member_community(request, pk)
    ctx = {"community": community, "is_member": is_member, "is_owner": community.is_owner(request.user),
           "tab": tab, "nav": "groups"}

    if tab == "members":
        ctx["memberships"] = community.memberships.select_related("user").order_by("joined_at")
        invs = list(community.invitations.all()) if ctx["is_owner"] else []
        accounts = {u.email.lower(): u for u in User.objects.filter(email__in=[i.email for i in invs])}
        for i in invs:
            i.account = accounts.get(i.email.lower())
        ctx["invitations"] = invs
        ctx["invite_form"] = InviteForm()
        ctx["show_invite"] = request.GET.get("invite") == "1"
        ctx["unknown_email"] = request.GET.get("unknown", "")
    elif tab == "rankings":
        ctx["rows"] = community_ranking(community)
    elif tab == "bets":
        ctx.update(_group_bets_context(request, community))
    elif tab == "visits":
        ctx.update(_visits_context(request, community))
    return render(request, "communities/detail.html", ctx)


def _group_bets_context(request, community):
    """Matches tipped by members of the group, as cards; a click shows everyone's tips."""
    user = request.user
    now = timezone.now()
    member_ids = list(community.members.values_list("pk", flat=True))
    matches = list(Match.objects.filter(predictions__user__in=member_ids, kickoff__gte=now - timedelta(days=30))
                   .distinct().select_related("league", "home_team", "away_team").order_by("kickoff"))
    annotate_cards(matches, user)
    code = request.GET.get("league", "")
    chips = chip_context(matches, user, code)
    matches = chip_filter(matches, user, code)
    tips = list(Prediction.objects.filter(match__in=[m.pk for m in matches], user__in=member_ids)
                .select_related("user").order_by("user__nickname")
                .annotate(likes=Count("reactions", filter=Q(reactions__value=Reaction.LIKE)),
                          dislikes=Count("reactions", filter=Q(reactions__value=Reaction.DISLIKE))))
    mine = {r.prediction_id: r.value for r in Reaction.objects.filter(user=user, prediction__in=tips)}
    for p in tips:
        p.my_reaction = mine.get(p.pk)
    attach_social(tips)  # who liked / disliked and the comment threads
    by_match = {}
    for p in tips:
        by_match.setdefault(p.match_id, []).append(p)
    for m in matches:
        m.group_tips = by_match.get(m.pk, [])
    return {
        **chips,
        "bet_upcoming": [m for m in matches if m.status != Match.FINISHED],
        "bet_finished": sorted((m for m in matches if m.status == Match.FINISHED), key=lambda m: m.kickoff, reverse=True),
        "open_match": request.GET.get("match", ""),
        "open_thread": request.GET.get("thread", ""),
    }


VISIT_DAYS = 14


def _visits_context(request, community):
    """Upcoming matches with who of the community is going to watch them together."""
    now = timezone.now()
    user = request.user
    upcoming = (Match.objects.filter(status=Match.SCHEDULED, kickoff__gt=now,
                                     kickoff__lte=now + timedelta(days=VISIT_DAYS))
                .select_related("league", "home_team", "away_team").order_by("kickoff"))
    league_code = request.GET.get("league", "")
    fav_leagues = set(user.favorite_leagues.values_list("pk", flat=True))
    fav_teams = {n.lower() for n in user.favorite_teams.values_list("name", flat=True)}
    leagues = League.objects.filter(matches__in=upcoming).distinct()
    if league_code == "fav":
        team_names = list(user.favorite_teams.values_list("name", flat=True))
        upcoming = upcoming.filter(Q(league_id__in=fav_leagues) | Q(home_team__name__in=team_names)
                                   | Q(away_team__name__in=team_names))
    elif league_code:
        upcoming = upcoming.filter(league__code=league_code)
    q = request.GET.get("q", "").strip()
    if q:
        upcoming = upcoming.filter(Q(home_team__name__icontains=q) | Q(away_team__name__icontains=q)
                                   | Q(home_team__short_name__icontains=q) | Q(away_team__short_name__icontains=q))
    matches = list(upcoming[:120])

    answers = (Attendance.objects.filter(user__in=community.members.all(), match__in=matches)
               .select_related("user").order_by("user__nickname"))
    by_match = {}
    for a in answers:
        entry = by_match.setdefault(a.match_id, {"going": [], "not": [], "mine": None})
        entry["going" if a.going else "not"].append(a.user)
        if a.user_id == user.pk:
            entry["mine"] = a.going
    for m in matches:
        entry = by_match.get(m.pk, {"going": [], "not": [], "mine": None})
        m.going, m.not_going, m.my_answer = entry["going"], entry["not"], entry["mine"]
        m.home_fav = m.home_team.name.lower() in fav_teams
        m.away_fav = m.away_team.name.lower() in fav_teams
        m.local_day = timezone.localtime(m.kickoff).date()
        m.is_favorite = m.home_fav or m.away_fav
    # Matches of favourite clubs on top; the rest by day.
    fav_matches = [m for m in matches if m.is_favorite]
    matches = [m for m in matches if not m.is_favorite]
    return {"visit_matches": matches, "visit_favorites": fav_matches, "visit_q": q,
            "visit_leagues": leagues, "league_code": league_code,
            "has_favorites": bool(fav_leagues or fav_teams), "visit_days": VISIT_DAYS,
            "open_match": request.GET.get("match", "")}


@login_required
@require_POST
def attend(request, pk, match_id):
    """'I'm going' / 'Can't make it' from a group's Visits. The answer is the user's own, so all
    of their groups see it. Clicking the same answer again clears it."""
    community = get_object_or_404(Community, pk=pk)
    if not community.has_member(request.user):
        raise Http404
    match = get_object_or_404(Match, pk=match_id)
    visits.answer(match, request.user, request.POST.get("value") == "going")
    if request.headers.get("X-Requested-With") == "fetch":
        rows = (Attendance.objects.filter(user__in=community.members.all(), match=match)
                .select_related("user").order_by("user__nickname"))
        mine = next((a.going for a in rows if a.user_id == request.user.pk), None)
        return JsonResponse({
            "going": [a.user.nickname for a in rows if a.going],
            "not": [a.user.nickname for a in rows if not a.going],
            "mine": mine,
        })
    url = reverse("communities:visits", args=[pk]) + f"?match={match.pk}"
    if request.POST.get("league"):
        url += f"&league={request.POST['league']}"
    return redirect(url + f"#visit-{match.pk}")


@login_required
@require_POST
def attend_match(request, match_id):
    """One answer for the match from the match detail or the Home panel; returns who of each
    of my groups (and friends in version A) is going."""
    match = get_object_or_404(Match, pk=match_id)
    mine = visits.answer(match, request.user, request.POST.get("value") == "going")
    if request.headers.get("X-Requested-With") == "fetch":
        with_friends = request.variant == "a"
        circles = visits.circles(match, request.user, with_friends=with_friends)
        summary = render_to_string("matches/_going_summary.html",
                                   {"match": match, **visits.summary(match, request.user, with_friends)}, request=request)
        return JsonResponse({"mine": mine, "groups": visits.as_json(circles), "summary": summary})
    nxt = request.POST.get("next", "")
    if nxt.startswith("/") and not nxt.startswith("//"):
        return redirect(nxt)
    return redirect(match.get_absolute_url())


@login_required
@require_POST
def invite_member(request, pk):
    community = get_object_or_404(Community, pk=pk)
    if not community.is_owner(request.user):
        raise Http404
    form = InviteForm(request.POST)
    if form.is_valid() and unknown_emails([form.cleaned_data["email"]]) and request.POST.get("confirm_unknown") != "1":
        email = form.cleaned_data["email"]
        return redirect(reverse("communities:members", args=[pk]) + f"?invite=1&unknown={quote(email)}#invite")
    if form.is_valid():
        status, user = invite(community, form.cleaned_data["email"], request.user, needs_accept(request))
        text = {
            "added": f"{user} added to the group" if user else "",
            "pending": f"Invitation sent to {user}. They join after accepting it." if user else "",
            "already": f"{user} is already a member",
            "invited": f"Invitation saved. {form.cleaned_data['email']} joins after signing up.",
            "self": "You are already a member",
        }[status]
        (messages.success if status in ("added", "pending", "invited") else messages.info)(request, text)
    else:
        messages.error(request, "Enter a valid email address.")
        return redirect(reverse("communities:members", args=[pk]) + "?invite=1")
    return redirect("communities:members", pk=pk)


@login_required
@require_POST
def remove_member(request, pk, user_id):
    community = get_object_or_404(Community, pk=pk)
    if not community.is_owner(request.user) or user_id == request.user.pk:
        raise Http404
    m = get_object_or_404(Membership, community=community, user_id=user_id)
    name = m.user.nickname
    m.delete()
    messages.success(request, f"{name} removed from the group")
    return redirect("communities:members", pk=pk)


@login_required
@require_POST
def cancel_invitation(request, pk, inv_id):
    community = get_object_or_404(Community, pk=pk)
    if not community.is_owner(request.user):
        raise Http404
    Invitation.objects.filter(community=community, pk=inv_id).delete()
    messages.success(request, "Invitation cancelled")
    return redirect("communities:members", pk=pk)


@login_required
@require_POST
def join(request, pk):
    community = get_object_or_404(Community, pk=pk, is_private=False)
    Membership.objects.get_or_create(community=community, user=request.user)
    messages.success(request, f"You joined “{community.name}”")
    return redirect("communities:detail", pk=pk)


@login_required
@require_POST
def leave(request, pk):
    community = get_object_or_404(Community, pk=pk)
    if community.is_owner(request.user):
        messages.error(request, "You own this group. Delete it in Settings instead.")
        return redirect("communities:detail", pk=pk)
    Membership.objects.filter(community=community, user=request.user).delete()
    messages.success(request, f"You left “{community.name}”")
    return redirect("communities:list")


@login_required
def community_settings(request, pk):
    community = get_object_or_404(Community, pk=pk)
    if not community.is_owner(request.user):
        raise Http404
    form = CommunityForm(request.POST or None, instance=community)
    if request.method == "POST":
        if "delete" in request.POST:
            name = community.name
            community.delete()
            messages.success(request, f"Group “{name}” deleted")
            return redirect("communities:list")
        if form.is_valid():
            form.save()
            messages.success(request, "Settings saved")
            return redirect("communities:detail", pk=pk)
    return render(request, "communities/settings.html", {"form": form, "community": community, "nav": "groups"})


@login_required
def ranking_view(request):
    communities = list(request.user.communities.all())
    community = None
    if request.GET.get("community"):
        community = next((c for c in communities if str(c.pk) == request.GET["community"]), None)
    if community is None:
        community = Community.get_global()
    return render(request, "communities/ranking.html", {
        "communities": communities, "community": community, "rows": community_ranking(community),
        "is_member": community.has_member(request.user), "nav": "ranking",
    })
