from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import Community, Invitation, Membership


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def join_communities_on_signup(sender, instance, created, **kwargs):
    """New users join the global group. Invitations are resolved in the register view,
    because in versions A and B they wait for the user to accept them."""
    if not created:
        return
    Membership.objects.get_or_create(community=Community.get_global(), user=instance)


def accept_all_invitations(user):
    """Original version: an invitation turns into a membership as soon as the account exists."""
    invitations = Invitation.objects.filter(email__iexact=user.email)
    for inv in invitations:
        Membership.objects.get_or_create(community=inv.community, user=user)
    invitations.delete()
