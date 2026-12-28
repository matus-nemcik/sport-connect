from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from communities.signals import accept_all_invitations
from sportconnect.variants import needs_accept

from accounts.models import User
from notifications.models import KINDS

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
        if not needs_accept(request):
            accept_all_invitations(user)  # versions A/B: the user accepts them in Groups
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
    return render(request, "accounts/profile.html", {
        "form": form,
        "stats": user.stats(),
        "editing": request.method == "POST" or request.GET.get("edit") == "1",
        "fav_leagues": user.favorite_leagues.all(),
        "fav_teams": user.favorite_teams.all(),
        "visibility_choices": User.VISIBILITY,
        "notification_kinds": list(KINDS.items()),
        "notifications_off": getattr(getattr(user, "notification_prefs", None), "off", []),
        "nav": "profile",
    })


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


@login_required
@require_POST
def profile_visibility(request):
    """Version A, FR4: private / friends only / public."""
    value = request.POST.get("visibility")
    if value in dict(User.VISIBILITY):
        request.user.profile_visibility = value
        request.user.save(update_fields=["profile_visibility"])
        messages.success(request, "Profile visibility saved")
    return redirect("/profile/#visibility")
