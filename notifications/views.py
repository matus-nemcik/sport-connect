from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from sportconnect.variants import only

from .models import KINDS, Notification, Preferences


@login_required
@only("b")
def notification_list(request):
    prefs = Preferences.objects.filter(user=request.user).first()
    items = request.user.notifications.all()
    if prefs and prefs.off:
        items = items.exclude(kind__in=prefs.off)
    items = list(items[:100])
    today = timezone.localdate()
    for n in items:
        n.is_today = timezone.localtime(n.created_at).date() == today
    return render(request, "notifications/list.html", {"items": items, "kinds": KINDS, "nav": "notifications"})


@login_required
@only("b")
def open_notification(request, pk):
    n = get_object_or_404(Notification, pk=pk, user=request.user)
    if not n.read_at:
        n.read_at = timezone.now()
        n.save(update_fields=["read_at"])
    return redirect(n.url or "notifications:list")


@login_required
@only("b")
@require_POST
def mark_all_read(request):
    request.user.notifications.filter(read_at__isnull=True).update(read_at=timezone.now())
    return redirect("notifications:list")


@login_required
@only("b")
@require_POST
def save_preferences(request):
    prefs, _ = Preferences.objects.get_or_create(user=request.user)
    prefs.off = [k for k in KINDS if request.POST.get(k) != "on"]
    prefs.save()
    messages.success(request, "Notification settings saved")
    return redirect("/profile/#notifications")
