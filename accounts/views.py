from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from matches.models import Team

from .forms import LoginForm, ProfileForm, RegisterForm


class SignInView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True


def register(request):
    if request.user.is_authenticated:
        return redirect("matches:list")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, f"Welcome to SportConnect, {user.nickname}!")
        return redirect("matches:list")
    return render(request, "accounts/register.html", {"form": form})


@login_required
def profile(request):
    user = request.user
    form = ProfileForm(request.POST or None, instance=user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Profile saved")
        return redirect("profile")
    if request.method == "POST":
        chosen_teams = Team.objects.filter(pk__in=request.POST.getlist("favorite_teams"))
    else:
        chosen_teams = user.favorite_teams.all()
    return render(request, "accounts/profile.html", {
        "form": form,
        "stats": user.stats(),
        "editing": request.method == "POST" or request.GET.get("edit") == "1",
        "fav_leagues": user.favorite_leagues.all(),
        "fav_teams": user.favorite_teams.all(),
        "chosen_teams": chosen_teams,
        "nav": "profile",
    })


@login_required
def team_search(request):
    """Type-to-search for favourite teams (at least 3 characters)."""
    q = request.GET.get("q", "").strip()
    if len(q) < 3:
        return JsonResponse({"results": []})
    teams = (Team.objects.filter(Q(name__icontains=q) | Q(short_name__icontains=q) | Q(tla__iexact=q))
             .annotate(n=Count("home_matches", distinct=True) + Count("away_matches", distinct=True))
             .order_by("-n", "name")[:30])
    results, seen = [], set()
    for t in teams:  # the same club can exist twice (demo data); show it once
        key = t.name.lower()
        if key in seen:
            continue
        seen.add(key)
        results.append({"id": t.pk, "name": t.name, "crest": t.crest_url, "tla": t.tla or t.name[:3].upper()})
        if len(results) == 10:
            break
    return JsonResponse({"results": results})


@login_required
@require_POST
def delete_account(request):
    """GDPR-style self-service deletion; the user confirms with their password."""
    user = request.user
    if not user.check_password(request.POST.get("password", "")):
        messages.error(request, "Wrong password, your account was not deleted.")
        return redirect("/profile/#delete-account")
    logout(request)
    user.delete()
    messages.success(request, "Your account and all its data were deleted.")
    return redirect("login")
