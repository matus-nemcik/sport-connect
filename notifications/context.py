import time

from django.db.models import Q

from .models import KINDS, Preferences

REFRESH_SECONDS = 600


def badges(request):
    """Red dots and the bell (versions A/B): pending invitations, friend requests, unread notifications."""
    user = getattr(request, "user", None)
    variant = getattr(request, "variant", "off")
    if not user or not user.is_authenticated or variant == "off":
        return {}
    from communities.models import Invitation

    out = {"pending_invites": Invitation.objects.filter(email__iexact=user.email).count()}
    if variant == "a":
        from friends.models import Friendship
        out["friend_requests"] = Friendship.objects.filter(to_user=user, accepted=False).count()
    if variant == "b":
        from .events import refresh_for
        if time.time() - request.session.get("notif_refresh", 0) > REFRESH_SECONDS:
            try:
                refresh_for(user)
            finally:
                request.session["notif_refresh"] = time.time()
        prefs = Preferences.objects.filter(user=user).first()
        unread = user.notifications.filter(read_at__isnull=True)
        if prefs and prefs.off:
            unread = unread.exclude(kind__in=prefs.off)
        kinds = set(unread.values_list("kind", flat=True))
        out["unread"] = {section: any(KINDS[k][2] == section for k in kinds) for section in ("matches", "bets", "groups", "profile")}
        out["unread_total"] = unread.count()
        out["bell_enabled"] = not (prefs and prefs.all_off)
    return out
