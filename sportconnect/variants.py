"""Two experimental directions of the app for round 3 testing, switchable at runtime.

* ``off`` – the app as it was after round 2 (branch ``round2-version`` on GitHub)
* ``a``   – version A, social network (Home, Friends, profile privacy, sharing…)
* ``b``   – version B, notifications (bell, notification centre, summaries…)

The default comes from the APP_VARIANT environment variable. A moderator switches the
current browser by opening /variant/a/, /variant/b/ or /variant/off/ (kept in a cookie,
so it survives signing out and in again).
"""
from functools import wraps

from django.conf import settings
from django.http import Http404
from django.shortcuts import redirect

VARIANTS = {"off": "Original (round 2)", "a": "Version A – social network", "b": "Version B – notifications"}
COOKIE = "sc_variant"


def current(request):
    v = request.COOKIES.get(COOKIE) or settings.APP_VARIANT
    return v if v in VARIANTS else "off"


class VariantMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.variant = current(request)
        return self.get_response(request)


def context(request):
    v = getattr(request, "variant", "off")
    return {"variant": v, "variant_a": v == "a", "variant_b": v == "b",
            "variant_label": VARIANTS[v], "invites_need_accept": v in ("a", "b")}


def switch(request, name):
    """/variant/<name>/ – switch this browser to a version (for moderators)."""
    if name not in VARIANTS:
        raise Http404
    resp = redirect(request.GET.get("next") or "/")
    resp.set_cookie(COOKIE, name, max_age=60 * 60 * 24 * 180, samesite="Lax")
    return resp


def only(*names):
    """View decorator: the page exists only in the given versions."""
    def deco(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if getattr(request, "variant", "off") not in names:
                raise Http404
            return view(request, *args, **kwargs)
        return wrapper
    return deco


def needs_accept(request):
    """In versions A and B a group invitation must be accepted by the invited user."""
    return getattr(request, "variant", "off") in ("a", "b")
