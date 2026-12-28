"""Visits ("I'm going" / "Can't make it"): one answer per user and match, shared with every
group the user is in – and, in version A, with their friends too."""
from types import SimpleNamespace

from .models import Attendance, Community


def answer(match, user, going):
    """Save the answer; choosing the same answer again clears it. Returns the new answer (or None)."""
    existing = Attendance.objects.filter(match=match, user=user).first()
    if existing and existing.going == going:
        existing.delete()
        return None
    Attendance.objects.update_or_create(match=match, user=user, defaults={"going": going})
    return going


def my_answer(match, user):
    a = Attendance.objects.filter(match=match, user=user).first()
    return a.going if a else None


def circles(match, user, with_friends=False):
    """Who of each of my groups (and my friends) is going / can't make it."""
    groups = list(Community.objects.filter(memberships__user=user, is_global=False).order_by("name"))
    circles = []
    if with_friends:
        from friends.models import friend_ids
        circles.append(SimpleNamespace(pk="friends", name="Friends", is_friends=True,
                                       member_ids=set(friend_ids(user)) | {user.pk}))
    for g in groups:
        circles.append(SimpleNamespace(pk=g.pk, name=g.name, is_friends=False,
                                       member_ids=set(g.members.values_list("pk", flat=True))))
    everyone = set().union(*[c.member_ids for c in circles]) if circles else set()
    answers = list(Attendance.objects.filter(match=match, user__in=everyone)
                   .select_related("user").order_by("user__nickname"))
    for c in circles:
        c.going = [a.user for a in answers if a.going and a.user_id in c.member_ids]
        c.not_going = [a.user for a in answers if not a.going and a.user_id in c.member_ids]
    return circles


def as_json(circles):
    return {str(c.pk): {"going": [u.nickname for u in c.going], "not": [u.nickname for u in c.not_going]}
            for c in circles}


def known(match, user, with_friends=False):
    """People I know (my groups, and friends in version A) who answered for the match,
    each with where I know them from. Returns (going, not_going) lists of SimpleNamespace."""
    circles_ = circles(match, user, with_friends)
    people = {}
    for c in circles_:
        for kind, users in (("going", c.going), ("not", c.not_going)):
            for u in users:
                if u.pk == user.pk:
                    continue
                entry = people.setdefault(u.pk, SimpleNamespace(user=u, kind=kind, groups=[]))
                entry.groups.append(c.name)
    ordered = sorted(people.values(), key=lambda e: e.user.nickname.lower())
    return [e for e in ordered if e.kind == "going"], [e for e in ordered if e.kind == "not"]


def summary(match, user, with_friends=False):
    going, not_going = known(match, user, with_friends)
    return {"known_going": going, "known_not": not_going, "watch_mine": my_answer(match, user)}
