from django.conf import settings
from django.db import models
from django.db.models import Q


class Friendship(models.Model):
    """A friend request; once accepted the two users are friends (version A)."""

    from_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="friend_requests_sent")
    to_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="friend_requests_received")
    accepted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["from_user", "to_user"], name="one_request_per_pair")]


def friend_ids(user):
    rows = Friendship.objects.filter(Q(from_user=user) | Q(to_user=user), accepted=True).values_list("from_user", "to_user")
    return {b if a == user.pk else a for a, b in rows}


def relation(user, other):
    """'self', 'friends', 'sent', 'received' or None."""
    if user.pk == other.pk:
        return "self"
    f = Friendship.objects.filter(Q(from_user=user, to_user=other) | Q(from_user=other, to_user=user)).first()
    if not f:
        return None
    if f.accepted:
        return "friends"
    return "sent" if f.from_user_id == user.pk else "received"
