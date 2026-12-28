from django.conf import settings
from django.db import models

# kind -> (label, colour name, section of the bottom bar that gets the red dot)
KINDS = {
    "match": ("Matches", "green", "matches"),          # a tipped match kicks off soon
    "result": ("Match results", "blue", "bets"),        # a tip was evaluated
    "tip": ("Reactions to my tips", "yellow", "bets"),  # like / dislike / comment on my tip
    "group": ("Groups", "purple", "groups"),            # invited, joined, ranking changed
    "favourite": ("Favourite teams & leagues", "orange", "matches"),
    "summary": ("Summaries", "pink", "profile"),        # round / 3 rounds / year + group activity
}
KIND_CHOICES = [(k, v[0]) for k, v in KINDS.items()]


class Notification(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=12, choices=KIND_CHOICES)
    text = models.CharField(max_length=300)
    url = models.CharField(max_length=300, blank=True)
    key = models.CharField(max_length=80, blank=True, help_text="Prevents the same notification twice.")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["user", "key"], condition=~models.Q(key=""),
                                               name="one_notification_per_key")]

    def __str__(self):
        return f"{self.user}: {self.text}"

    @property
    def color(self):
        return KINDS[self.kind][1]

    @property
    def section(self):
        return KINDS[self.kind][2]


class Preferences(models.Model):
    """Which kinds of notifications a user wants. Everything is on by default (FR1)."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notification_prefs")
    off = models.JSONField(default=list, blank=True)

    def wants(self, kind):
        return kind not in self.off

    @property
    def all_off(self):
        return all(k in self.off for k in KINDS)
