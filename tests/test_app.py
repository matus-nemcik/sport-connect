import re
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from communities.models import Community, Invitation, Membership
from communities.ranking import community_ranking
from matches.football_data import import_payload
from matches.models import BetComment, League, Match, Prediction, Reaction, Team
from matches.scoring import points_for


def make_match(days=1, **kw):
    league, _ = League.objects.get_or_create(code="PD", defaults={"name": "La Liga"})
    home, _ = Team.objects.get_or_create(name="FC Barcelona")
    away, _ = Team.objects.get_or_create(name="Real Madrid")
    return Match.objects.create(league=league, home_team=home, away_team=away,
                                kickoff=timezone.now() + timedelta(days=days), **kw)


class ScoringTests(TestCase):
    def test_rules(self):
        self.assertEqual(points_for(3, 1, 3, 1), 3)   # exact
        self.assertEqual(points_for(2, 0, 3, 1), 1)   # right winner
        self.assertEqual(points_for(1, 1, 2, 2), 1)   # right draw
        self.assertEqual(points_for(0, 2, 3, 1), 0)   # wrong

    def test_evaluate_match_awards_points_once(self):
        m = make_match(days=-1)
        u = User.objects.create_user("a@x.sk", "pw", nickname="A")
        Prediction.objects.create(user=u, match=m, home_score=3, away_score=1)
        m.status, m.home_score, m.away_score = Match.FINISHED, 3, 1
        m.save()
        m.evaluate(); m.evaluate()
        self.assertEqual(u.stats()["points"], 3)
        self.assertTrue(Match.objects.get(pk=m.pk).evaluated)


class AccountTests(TestCase):
    def test_register_login_joins_global_and_invited_community(self):
        owner = User.objects.create_user("tondo@x.sk", "pw", nickname="Tondo")
        c = Community.objects.create(name="Experti", owner=owner)
        Invitation.objects.create(community=c, email="pavol@x.sk", invited_by=owner)
        r = self.client.post(reverse("register"), {
            "nickname": "Pavol", "email": "Pavol@x.sk", "password1": "Tipujem-2026!", "password2": "Tipujem-2026!"})
        self.assertRedirects(r, reverse("matches:list"))
        pavol = User.objects.get(email="pavol@x.sk")
        self.assertTrue(Community.get_global().has_member(pavol))
        self.assertTrue(c.has_member(pavol))
        self.assertFalse(Invitation.objects.exists())

    def test_login_with_email(self):
        User.objects.create_user("pavol@x.sk", "secret-pw-1", nickname="Pavol")
        r = self.client.post(reverse("login"), {"username": "pavol@x.sk", "password": "secret-pw-1"})
        self.assertRedirects(r, reverse("matches:list"))

    def test_pages_require_login(self):
        r = self.client.get(reverse("matches:list"))
        self.assertEqual(r.status_code, 302)


class TippingTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("pavol@x.sk", "pw", nickname="Pavol")
        self.client.force_login(self.user)

    def test_save_and_update_tip(self):
        m = make_match()
        url = reverse("matches:detail", args=[m.pk])
        self.client.post(url, {"home_score": 3, "away_score": 1})
        self.client.post(url, {"home_score": 2, "away_score": 2})
        p = Prediction.objects.get(user=self.user, match=m)
        self.assertEqual(p.score, "2:2")

    def test_no_tip_after_kickoff(self):
        m = make_match(days=-1)
        self.client.post(reverse("matches:detail", args=[m.pk]), {"home_score": 1, "away_score": 0})
        self.assertFalse(Prediction.objects.exists())

    def test_list_search_and_league_filter(self):
        make_match()
        r = self.client.get(reverse("matches:list"), {"q": "barc"})
        self.assertContains(r, "FC Barcelona")
        r = self.client.get(reverse("matches:list"), {"league": "PL"})
        self.assertNotContains(r, "Real Madrid")


class CommunityTests(TestCase):
    def setUp(self):
        self.tondo = User.objects.create_user("tondo@x.sk", "pw", nickname="Tondo")
        self.pavol = User.objects.create_user("pavol@x.sk", "pw", nickname="Pavol")
        self.client.force_login(self.tondo)

    def test_create_private_with_invite(self):
        data = {"name": "Futbaloví experti", "privacy": "private", "invite_emails": "pavol@x.sk, new@x.sk"}
        # unknown e-mail (maybe a typo): the form comes back with a warning, nothing is created yet
        r = self.client.post(reverse("communities:create"), data)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["unknown"], ["new@x.sk"])
        self.assertContains(r, "No SportConnect account for")
        self.assertFalse(Community.objects.filter(name="Futbaloví experti").exists())
        # confirmed: created, opened on Rankings with a summary of who was added
        r = self.client.post(reverse("communities:create"), {**data, "confirm_unknown": "1"}, follow=True)
        c = Community.objects.get(name="Futbaloví experti")
        self.assertRedirects(r, reverse("communities:rankings", args=[c.pk]))
        self.assertContains(r, "Added: Pavol")
        self.assertContains(r, "Invited (no account yet): new@x.sk")
        self.assertTrue(c.is_private)
        self.assertTrue(c.has_member(self.pavol))
        self.assertTrue(Invitation.objects.filter(community=c, email="new@x.sk").exists())

    def test_private_community_hidden_from_non_members(self):
        c = Community.objects.create(name="Secret", owner=self.tondo)
        Membership.objects.create(community=c, user=self.tondo)
        self.client.force_login(self.pavol)
        self.assertEqual(self.client.get(reverse("communities:detail", args=[c.pk])).status_code, 404)
        self.client.post(reverse("communities:join", args=[c.pk]))
        self.assertFalse(c.has_member(self.pavol))

    def test_owner_removes_member_and_ranking(self):
        c = Community.objects.create(name="F", owner=self.tondo)
        for u in (self.tondo, self.pavol):
            Membership.objects.create(community=c, user=u)
        m = make_match(days=-1, status=Match.FINISHED, home_score=2, away_score=0)
        Prediction.objects.create(user=self.pavol, match=m, home_score=2, away_score=0)
        Prediction.objects.create(user=self.tondo, match=m, home_score=1, away_score=0)
        m.evaluate()
        rows = community_ranking(c)
        self.assertEqual([r["user"] for r in rows], [self.pavol, self.tondo])
        self.client.post(reverse("communities:remove_member", args=[c.pk, self.pavol.pk]))
        self.assertFalse(c.has_member(self.pavol))


class ImportTests(TestCase):
    PAYLOAD = {
        "competition": {"id": 2014, "name": "Primera Division", "code": "PD", "emblem": ""},
        "matches": [
            {"id": 1, "utcDate": "2026-11-20T20:00:00Z", "status": "FINISHED", "matchday": 13,
             "homeTeam": {"id": 81, "name": "FC Barcelona", "shortName": "Barça", "tla": "FCB", "crest": ""},
             "awayTeam": {"id": 86, "name": "Real Madrid CF", "shortName": "Real Madrid", "tla": "RMA", "crest": ""},
             "score": {"fullTime": {"home": 3, "away": 1}}},
            {"id": 2, "utcDate": "2030-01-01T20:00:00Z", "status": "TIMED",
             "homeTeam": {"id": 86, "name": "Real Madrid CF"}, "awayTeam": {"id": 81, "name": "FC Barcelona"},
             "score": {"fullTime": {"home": None, "away": None}}},
            {"id": 3, "utcDate": "2030-01-02T20:00:00Z", "status": "TIMED",
             "homeTeam": {"id": None}, "awayTeam": {"id": None}, "score": {}},
        ],
    }

    def test_import_and_evaluate(self):
        user = User.objects.create_user("p@x.sk", "pw", nickname="P")
        import_payload({**self.PAYLOAD, "matches": self.PAYLOAD["matches"][1:]})
        future = Match.objects.get(external_id=2)
        self.assertEqual(future.status, Match.SCHEDULED)
        saved, evaluated = import_payload(self.PAYLOAD)
        self.assertEqual((saved, evaluated), (2, 1))
        finished = Match.objects.get(external_id=1)
        Prediction.objects.create(user=user, match=finished, home_score=3, away_score=1)
        finished.evaluated = False
        finished.save()
        import_payload(self.PAYLOAD)
        self.assertEqual(user.stats()["points"], 3)
        self.assertEqual(League.objects.get(code="PD").name, "La Liga")


class ReactionTests(TestCase):
    def test_background_reaction_returns_counts(self):
        a = User.objects.create_user("a@x.sk", "pw", nickname="A")
        b = User.objects.create_user("b@x.sk", "pw", nickname="B")
        p = Prediction.objects.create(user=b, match=make_match(), home_score=1, away_score=0)
        self.client.force_login(a)
        url = reverse("matches:react", args=[p.pk])
        r = self.client.post(url, {"value": "like"}, headers={"X-Requested-With": "fetch"})
        self.assertEqual(r.json(), {"likes": 1, "dislikes": 0, "mine": 1, "likers": ["A"], "dislikers": []})
        r = self.client.post(url, {"value": "like"}, headers={"X-Requested-With": "fetch"})
        self.assertEqual(r.json(), {"likes": 0, "dislikes": 0, "mine": None, "likers": [], "dislikers": []})


class FavouritesTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("f@x.sk", "pw", nickname="F")
        self.client.force_login(self.user)
        self.pl = League.objects.create(code="PL", name="Premier League", order=1)
        self.pd = League.objects.create(code="PD", name="La Liga", order=2)
        self.sa = League.objects.create(code="SA", name="Serie A", order=3)
        t = {n: Team.objects.create(name=n) for n in ["Arsenal", "Chelsea", "Barcelona", "Sevilla", "Inter", "Milan"]}
        self.teams = t
        soon = timezone.now() + timedelta(days=1)
        Match.objects.create(league=self.pl, home_team=t["Arsenal"], away_team=t["Chelsea"], kickoff=soon)
        Match.objects.create(league=self.pd, home_team=t["Barcelona"], away_team=t["Sevilla"], kickoff=soon)
        Match.objects.create(league=self.sa, home_team=t["Inter"], away_team=t["Milan"], kickoff=soon)

    def test_star_toggles_team_and_shows_on_detail(self):
        url = reverse("matches:favorite_team", args=[self.teams["Chelsea"].pk])
        r = self.client.post(url, headers={"X-Requested-With": "fetch"})
        self.assertEqual(r.json()["favorite"], True)
        self.assertTrue(self.user.favorite_teams.filter(name="Chelsea").exists())
        m = Match.objects.get(home_team__name="Arsenal")
        r = self.client.get(reverse("matches:detail", args=[m.pk]))
        self.assertTrue(r.context["match"].away_fav)
        self.assertContains(r, "Remove Chelsea from favourites")
        r = self.client.post(url, headers={"X-Requested-With": "fetch"})
        self.assertEqual(r.json()["favorite"], False)
        self.assertFalse(self.user.favorite_teams.exists())

    def test_profile_no_longer_edits_favourites(self):
        self.user.favorite_leagues.set([self.pd])
        self.client.post(reverse("profile"), {"nickname": "F2", "location": ""})
        self.user.refresh_from_db()
        self.assertEqual(self.user.nickname, "F2")
        self.assertEqual(list(self.user.favorite_leagues.all()), [self.pd])

    def test_match_list_order_favorites_first(self):
        self.user.favorite_leagues.set([self.sa, self.pd])
        self.user.favorite_teams.set([self.teams["Chelsea"]])
        r = self.client.get(reverse("matches:list"))
        self.assertEqual([m.home_team.name for m in r.context["favorites"]], ["Arsenal"])
        # favourite leagues alphabetically (La Liga, Serie A), then the rest
        self.assertEqual([l.name for l, _ in r.context["groups"]], ["La Liga", "Serie A", "Premier League"])

    def test_star_toggles_league(self):
        url = reverse("matches:favorite_league", args=["PL"])
        self.client.post(url)
        self.assertTrue(self.user.favorite_leagues.filter(pk=self.pl.pk).exists())
        self.client.post(url)
        self.assertFalse(self.user.favorite_leagues.exists())


class SocialTests(TestCase):
    def setUp(self):
        self.a = User.objects.create_user("a@x.sk", "pw", nickname="Anna")
        self.b = User.objects.create_user("b@x.sk", "pw", nickname="Boris")
        self.outsider = User.objects.create_user("o@x.sk", "pw", nickname="Out")
        self.c = Community.objects.create(name="Friends", owner=self.a)
        for u in (self.a, self.b):
            Membership.objects.create(community=self.c, user=u)
        self.m = make_match()
        self.tip = Prediction.objects.create(user=self.b, match=self.m, home_score=2, away_score=1)

    def test_comment_and_owner_sees_who_reacted(self):
        self.client.force_login(self.a)
        self.client.post(reverse("matches:react", args=[self.tip.pk]), {"value": "like"})
        r = self.client.post(reverse("matches:comment", args=[self.tip.pk]), {"text": "No way!"},
                             headers={"X-Requested-With": "fetch"})
        self.assertEqual(r.json()["count"], 1)
        self.client.force_login(self.b)
        r = self.client.get(reverse("matches:detail", args=[self.m.pk]))
        self.assertContains(r, "Reactions to your tip")
        self.assertEqual([u.nickname for u in r.context["my_tip"].likers], ["Anna"])
        self.assertContains(r, "No way!")
        # the author can reply under their own tip
        self.client.post(reverse("matches:comment", args=[self.tip.pk]), {"text": "You'll see"})
        self.assertEqual(self.tip.bet_comments.count(), 2)

    def test_outsider_cannot_comment(self):
        # everyone shares the global community; an outsider is someone who left it
        Membership.objects.filter(user=self.outsider).delete()
        self.client.force_login(self.outsider)
        r = self.client.post(reverse("matches:comment", args=[self.tip.pk]), {"text": "hi"})
        self.assertEqual(r.status_code, 404)

    def test_visits_going_toggle(self):
        self.client.force_login(self.a)
        url = reverse("communities:attend", args=[self.c.pk, self.m.pk])
        r = self.client.post(url, {"value": "going"}, headers={"X-Requested-With": "fetch"})
        self.assertEqual(r.json(), {"going": ["Anna"], "not": [], "mine": True})
        r = self.client.post(url, {"value": "going"}, headers={"X-Requested-With": "fetch"})
        self.assertEqual(r.json()["mine"], None)
        r = self.client.get(reverse("communities:visits", args=[self.c.pk]))
        self.assertContains(r, "I'm going")
        self.client.force_login(self.outsider)  # not a member of "Friends"
        self.assertEqual(self.client.post(url, {"value": "going"}).status_code, 404)


class FooterAndPrivacyTests(TestCase):
    def test_footer_on_login_and_privacy_public(self):
        r = self.client.get(reverse("login"))
        self.assertContains(r, "Privacy &amp; Terms")
        self.assertContains(r, "Comenius University Bratislava")
        self.assertContains(r, "Version ")
        self.assertEqual(self.client.get(reverse("privacy")).status_code, 200)

    def test_delete_account_needs_password(self):
        u = User.objects.create_user("d@x.sk", "secret-pw-1", nickname="D")
        self.client.force_login(u)
        self.client.post(reverse("delete_account"), {"password": "wrong"})
        self.assertTrue(User.objects.filter(pk=u.pk).exists())
        self.client.post(reverse("delete_account"), {"password": "secret-pw-1"})
        self.assertFalse(User.objects.filter(pk=u.pk).exists())


class MatchFilterTests(TestCase):
    def test_when_and_untipped_filters(self):
        user = User.objects.create_user("w@x.sk", "pw", nickname="W")
        self.client.force_login(user)
        today = make_match(days=0)
        today.kickoff = timezone.localtime().replace(hour=23, minute=59)
        if today.kickoff <= timezone.now():
            today.kickoff = timezone.now() + timedelta(minutes=1)
        today.save()
        later = make_match(days=3)
        Prediction.objects.create(user=user, match=later, home_score=1, away_score=0)
        r = self.client.get(reverse("matches:list"), {"when": "today"})
        self.assertEqual([m.pk for _, items in r.context["groups"] for m in items], [today.pk])
        r = self.client.get(reverse("matches:list"), {"untipped": "1"})
        self.assertEqual([m.pk for _, items in r.context["groups"] for m in items], [today.pk])
        self.assertEqual(r.context["active_filters"], 1)


class BulkImportTests(TestCase):
    def payload(self, n, status="TIMED", score=None):
        return {
            "competition": {"id": 2021, "name": "Premier League", "code": "PL"},
            "matches": [{
                "id": 1000 + i, "utcDate": "2030-01-01T15:00:00Z", "status": status, "matchday": 1,
                "homeTeam": {"id": 2 * i + 1, "name": f"Home {i}", "tla": "H"},
                "awayTeam": {"id": 2 * i + 2, "name": f"Away {i}", "tla": "A"},
                "score": {"fullTime": {"home": score, "away": score}},
            } for i in range(n)],
        }

    def test_query_count_does_not_grow_with_matches(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as small:
            import_payload(self.payload(2))
        Match.objects.all().delete(); Team.objects.all().delete()
        with CaptureQueriesContext(connection) as big:
            import_payload(self.payload(40))
        self.assertEqual(Match.objects.count(), 40)
        self.assertLessEqual(len(big), len(small) + 2)

    def test_reimport_updates_result_and_evaluates(self):
        import_payload(self.payload(3))
        user = User.objects.create_user("q@x.sk", "pw", nickname="Q")
        m = Match.objects.get(external_id=1000)
        Prediction.objects.create(user=user, match=m, home_score=1, away_score=1)
        saved, evaluated = import_payload(self.payload(3, status="FINISHED", score=1))
        self.assertEqual((saved, evaluated), (3, 3))
        self.assertEqual(user.stats()["points"], 3)
        self.assertEqual(Team.objects.count(), 6)


class CommunityTabsTests(TestCase):
    def test_group_opens_on_rankings_and_members_is_last(self):
        u = User.objects.create_user("t@x.sk", "pw", nickname="T")
        c = Community.objects.create(name="Tabs", owner=u)
        Membership.objects.create(community=c, user=u)
        self.client.force_login(u)
        r = self.client.get(reverse("communities:detail", args=[c.pk]))
        self.assertEqual(r.context["tab"], "rankings")
        html = r.content.decode()
        order = [html.index(f">{t}</a>") for t in ("Rankings", "Bets", "Visits", "Members")]
        self.assertEqual(order, sorted(order))
        self.assertEqual(self.client.get(reverse("communities:members", args=[c.pk])).context["tab"], "members")


class BetListsTests(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("b1@x.sk", "pw", nickname="B1")
        self.v = User.objects.create_user("b2@x.sk", "pw", nickname="B2")
        self.c = Community.objects.create(name="G", owner=self.u)
        for x in (self.u, self.v):
            Membership.objects.create(community=self.c, user=x)
        pl = League.objects.create(code="PL", name="Premier League", order=1)
        self.m1 = make_match()  # La Liga (PD)
        self.m2 = Match.objects.create(league=pl, home_team=Team.objects.create(name="Arsenal"),
                                       away_team=Team.objects.create(name="Chelsea"),
                                       kickoff=timezone.now() + timedelta(days=2))
        Prediction.objects.create(user=self.u, match=self.m1, home_score=1, away_score=0)
        Prediction.objects.create(user=self.u, match=self.m2, home_score=2, away_score=2)
        Prediction.objects.create(user=self.v, match=self.m2, home_score=0, away_score=1)
        self.client.force_login(self.u)

    def test_my_bets_cards_and_league_filter(self):
        r = self.client.get(reverse("matches:my_bets"))
        self.assertEqual({m.pk for m in r.context["upcoming"]}, {self.m1.pk, self.m2.pk})
        self.assertContains(r, 'class="match-card"')
        r = self.client.get(reverse("matches:my_bets"), {"league": "PL"})
        self.assertEqual([m.pk for m in r.context["upcoming"]], [self.m2.pk])
        self.u.favorite_teams.add(self.m1.home_team)
        r = self.client.get(reverse("matches:my_bets"), {"league": "fav"})
        self.assertEqual([m.pk for m in r.context["upcoming"]], [self.m1.pk])

    def test_group_bets_list_with_members_tips(self):
        r = self.client.get(reverse("communities:bets", args=[self.c.pk]), {"league": "PL"})
        [m] = r.context["bet_upcoming"]
        self.assertEqual([p.user.nickname for p in m.group_tips], ["B1", "B2"])
        self.assertNotContains(r, "<select")


class CatchUpTests(TestCase):
    def test_old_unfinished_match_is_fetched_again(self):
        from unittest import mock
        from matches import football_data
        league = League.objects.create(code="CL", name="UEFA Champions League")
        home, away = Team.objects.create(name="A", external_id=1), Team.objects.create(name="B", external_id=2)
        old = Match.objects.create(league=league, home_team=home, away_team=away, external_id=77,
                                   kickoff=timezone.now() - timedelta(days=14))
        user = User.objects.create_user("c@x.sk", "pw", nickname="C")
        Prediction.objects.create(user=user, match=old, home_score=2, away_score=0)
        calls = []

        def fake_fetch(code, start, end, **kw):
            calls.append((code, start, end))
            matches = []
            if start <= timezone.localtime(old.kickoff).date() <= end:
                matches = [{"id": 77, "utcDate": old.kickoff.isoformat().replace("+00:00", "Z"), "status": "FINISHED",
                            "homeTeam": {"id": 1, "name": "A"}, "awayTeam": {"id": 2, "name": "B"},
                            "score": {"fullTime": {"home": 2, "away": 0}}}]
            return {"competition": {"id": 2001, "code": "CL", "name": "UEFA Champions League"}, "matches": matches}

        with mock.patch.object(football_data, "fetch_competition_matches", fake_fetch):
            football_data.sync(competitions=["CL"], pause=0)
        self.assertEqual(len(calls), 2)  # normal window + catch-up for the old match
        old.refresh_from_db()
        self.assertEqual(old.status, Match.FINISHED)
        self.assertEqual(user.stats()["points"], 3)


class ClubPageAndCancelTipTests(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("k@x.sk", "pw", nickname="K")
        self.other = User.objects.create_user("o2@x.sk", "pw", nickname="O")
        self.client.force_login(self.u)
        self.m = make_match()
        self.tip = Prediction.objects.create(user=self.u, match=self.m, home_score=1, away_score=0)

    def test_club_search_and_page(self):
        r = self.client.get(reverse("matches:team_search"), {"q": "fc"})
        self.assertEqual([t["name"] for t in r.json()["results"]], ["FC Barcelona"])
        self.assertEqual(self.client.get(reverse("matches:team_search"), {"q": "f"}).json()["results"], [])
        r = self.client.get(reverse("matches:team", args=[self.m.home_team.pk]))
        self.assertContains(r, "FC Barcelona")
        self.assertEqual([m.pk for m in r.context["upcoming"]], [self.m.pk])

    def test_cancel_tip_deletes_comments_and_reactions(self):
        BetComment.objects.create(prediction=self.tip, user=self.other, text="no way")
        Reaction.objects.create(prediction=self.tip, user=self.other, value=Reaction.DISLIKE)
        self.client.post(reverse("matches:delete_tip", args=[self.m.pk]))
        self.assertFalse(Prediction.objects.exists())
        self.assertFalse(BetComment.objects.exists())
        self.assertFalse(Reaction.objects.exists())

    def test_cannot_cancel_after_kickoff(self):
        self.m.kickoff = timezone.now() - timedelta(minutes=5)
        self.m.save()
        self.client.post(reverse("matches:delete_tip", args=[self.m.pk]))
        self.assertTrue(Prediction.objects.exists())


class Round2ChangesTests(TestCase):
    def setUp(self):
        self.a = User.objects.create_user("a2@x.sk", "pw", nickname="Anna")
        self.b = User.objects.create_user("b2@x.sk", "pw", nickname="Boris")
        self.g = Community.objects.create(name="Friends", owner=self.a)
        for u in (self.a, self.b):
            Membership.objects.create(community=self.g, user=u)
        self.m = make_match(days=10)
        self.client.force_login(self.a)

    def test_wording_is_group_everywhere(self):
        for url in (reverse("communities:create"), reverse("communities:list"),
                    reverse("communities:settings", args=[self.g.pk]), reverse("matches:detail", args=[self.m.pk])):
            html = self.client.get(url).content.decode()
            visible = re.sub(r"<[^>]+>", " ", html)
            self.assertNotRegex(visible, r"\bCommunit(y|ies)\b", url)

    def test_check_emails_and_member_invite_typo(self):
        r = self.client.get(reverse("communities:check_emails"), {"emails": "b2@x.sk, marek@exmaple.com"})
        self.assertEqual(r.json()["unknown"], ["marek@exmaple.com"])
        url = reverse("communities:invite", args=[self.g.pk])
        r = self.client.post(url, {"email": "marek@exmaple.com"})
        self.assertIn("unknown=marek%40exmaple.com", r.url)
        self.assertFalse(Invitation.objects.exists())
        self.client.post(url, {"email": "marek@exmaple.com", "confirm_unknown": "1"})
        self.assertTrue(Invitation.objects.filter(email="marek@exmaple.com").exists())

    def test_visits_14_days_search_and_favourites_on_top(self):
        other = make_match(days=3)
        other.home_team = Team.objects.create(name="Arsenal")
        other.away_team = Team.objects.create(name="Chelsea")
        other.save()
        self.a.favorite_teams.add(self.m.home_team)
        r = self.client.get(reverse("communities:visits", args=[self.g.pk]))
        self.assertEqual([m.pk for m in r.context["visit_favorites"]], [self.m.pk])  # 10 days ahead, favourite
        self.assertEqual([m.pk for m in r.context["visit_matches"]], [other.pk])
        r = self.client.get(reverse("communities:visits", args=[self.g.pk]), {"q": "arsen"})
        self.assertEqual([m.pk for m in r.context["visit_matches"]], [other.pk])
        self.assertEqual(r.context["visit_favorites"], [])

    def test_watching_together_in_match_detail(self):
        r = self.client.get(reverse("matches:detail", args=[self.m.pk]))
        self.assertEqual([g.name for g in r.context["watch_groups"]], ["Friends"])
        nxt = reverse("matches:detail", args=[self.m.pk])
        r = self.client.post(reverse("communities:attend_match", args=[self.m.pk]), {"value": "going", "next": nxt})
        self.assertRedirects(r, nxt)
        r = self.client.get(nxt)
        self.assertEqual([u.nickname for u in r.context["watch_groups"][0].going], ["Anna"])

    def test_new_tip_prefilled_and_group_bets_reactions(self):
        r = self.client.get(reverse("matches:detail", args=[self.m.pk]))
        self.assertEqual((r.context["form"]["home_score"].value(), r.context["form"]["away_score"].value()), (0, 0))
        tip = Prediction.objects.create(user=self.b, match=self.m, home_score=2, away_score=0)
        Reaction.objects.create(prediction=tip, user=self.a, value=Reaction.LIKE)
        BetComment.objects.create(prediction=tip, user=self.a, text="Nice one")
        r = self.client.get(reverse("communities:bets", args=[self.g.pk]))
        [m] = r.context["bet_upcoming"]
        [p] = m.group_tips
        self.assertEqual((p.likes, p.my_reaction, [c.text for c in p.thread]), (1, 1, ["Nice one"]))
        self.assertContains(r, reverse("matches:react", args=[tip.pk]))
        self.assertContains(r, reverse("matches:comment", args=[tip.pk]))


class VariantTests(TestCase):
    """Round 3: original / version A (social network) / version B (notifications)."""

    def setUp(self):
        self.p = User.objects.create_user("p3@x.sk", "pw", nickname="Pavol")
        self.t = User.objects.create_user("t3@x.sk", "pw", nickname="Tondo")
        self.m = make_match(days=1)
        self.client.force_login(self.p)

    def use(self, v):
        self.client.get(reverse("variant", args=[v]))

    def test_switching_and_nav(self):
        r = self.client.get(reverse("matches:list"))
        self.assertTemplateUsed(r, "matches/list.html")
        self.assertNotContains(r, "variant-badge")
        self.use("a")
        r = self.client.get(reverse("matches:list"))
        self.assertTemplateUsed(r, "matches/home.html")
        self.assertContains(r, ">Home</a>".replace("</a>", ""), html=False)
        self.assertContains(r, reverse("friends:list"))
        self.use("b")
        r = self.client.get(reverse("matches:list"))
        self.assertTemplateUsed(r, "matches/list.html")
        self.assertContains(r, 'class="bell')
        self.use("off")
        self.assertEqual(self.client.get(reverse("friends:list")).status_code, 404)
        self.assertEqual(self.client.get(reverse("notifications:list")).status_code, 404)

    def test_invitations_need_accept_in_a_and_b(self):
        g = Community.objects.create(name="G", owner=self.t)
        Membership.objects.create(community=g, user=self.t)
        self.client.force_login(self.t)
        self.use("b")
        self.client.post(reverse("communities:invite", args=[g.pk]), {"email": "p3@x.sk"})
        self.assertFalse(g.has_member(self.p))
        self.client.force_login(self.p)
        r = self.client.get(reverse("communities:list"))
        self.assertContains(r, "Invitations")
        inv = Invitation.objects.get(community=g)
        self.client.post(reverse("communities:answer_invitation", args=[inv.pk]), {"answer": "accept"})
        self.assertTrue(g.has_member(self.p))
        # Tondo (owner) got a group notification that Pavol joined
        self.assertTrue(self.t.notifications.filter(kind="group", text__contains="joined").exists())

    def test_friends_and_profile_privacy(self):
        self.use("a")
        self.client.post(reverse("friends:request", args=[self.t.pk]))
        self.t.profile_visibility = "friends"
        self.t.save()
        r = self.client.get(reverse("friends:profile", args=[self.t.pk]))
        self.assertFalse(r.context["can_see"])
        from friends.models import Friendship
        self.client.force_login(self.t)
        self.use("a")
        fr = Friendship.objects.get()
        self.client.post(reverse("friends:answer", args=[fr.pk]), {"answer": "accept"})
        self.client.force_login(self.p)
        r = self.client.get(reverse("friends:profile", args=[self.t.pk]))
        self.assertTrue(r.context["can_see"])
        self.t.profile_visibility = "private"
        self.t.save()
        self.assertFalse(self.client.get(reverse("friends:profile", args=[self.t.pk])).context["can_see"])

    def test_home_groups_by_day_and_friend_activity(self):
        from friends.models import Friendship
        Friendship.objects.create(from_user=self.p, to_user=self.t, accepted=True)
        quiet = make_match(days=1)
        quiet.kickoff = self.m.kickoff - timedelta(minutes=30)  # earlier, but no friend activity
        quiet.save()
        Prediction.objects.create(user=self.t, match=self.m, home_score=1, away_score=0)
        self.use("a")
        r = self.client.get(reverse("matches:list"))
        [(day, [(league, items)])] = r.context["days"]
        self.assertEqual([m.pk for m in items], [self.m.pk, quiet.pk])  # friends' activity first
        self.assertEqual(items[0].friend_names, ["Tondo"])
        self.assertEqual(items[0].n_tips, 1)
        r = self.client.get(reverse("matches:home_panel", args=[self.m.pk]))
        self.assertContains(r, "Tondo")
        self.assertContains(r, "data-share")

    def test_notifications_events_and_preferences(self):
        tip = Prediction.objects.create(user=self.p, match=self.m, home_score=2, away_score=1)
        self.client.force_login(self.t)
        self.client.post(reverse("matches:react", args=[tip.pk]), {"value": "like"})
        self.assertTrue(self.p.notifications.filter(kind="tip", text__contains="liked").exists())
        self.m.kickoff = timezone.now() - timedelta(hours=2)
        self.m.status, self.m.home_score, self.m.away_score = Match.FINISHED, 2, 1
        self.m.save()
        self.m.evaluate()
        self.assertTrue(self.p.notifications.filter(kind="result", text__startswith="+3").exists())
        self.client.force_login(self.p)
        self.use("b")
        r = self.client.get(reverse("matches:list"))
        self.assertTrue(r.context["unread"]["bets"])
        self.assertContains(r, 'class="bell"')
        # switching every type off hides the bell
        self.client.post(reverse("notifications:settings"), {})
        r = self.client.get(reverse("matches:list"))
        self.assertNotContains(r, 'class="bell')
        n = self.p.notifications.first()
        self.client.post(reverse("notifications:settings"), {k: "on" for k in ("match", "result", "tip", "group", "favourite", "summary")})
        r = self.client.get(reverse("notifications:open", args=[n.pk]))
        n.refresh_from_db()
        self.assertIsNotNone(n.read_at)

    def test_time_based_notifications(self):
        from notifications.events import refresh_for
        self.p.favorite_teams.add(self.m.home_team)
        refresh_for(self.p)
        self.assertTrue(self.p.notifications.filter(kind="favourite").exists())
        Prediction.objects.create(user=self.p, match=self.m, home_score=1, away_score=1)
        refresh_for(self.p)
        self.assertTrue(self.p.notifications.filter(kind="match", text__contains="Kick-off").exists())
        count = self.p.notifications.count()
        refresh_for(self.p)
        self.assertEqual(self.p.notifications.count(), count)  # no duplicates


class Round3FixesTests(TestCase):
    """Counters on Home cards, one visit answer for all groups, Home order by interactions."""

    def setUp(self):
        self.p = User.objects.create_user("p4@x.sk", "pw", nickname="Pavol")
        self.t = User.objects.create_user("t4@x.sk", "pw", nickname="Tondo")
        self.g1 = Community.objects.create(name="Pub", owner=self.p)
        self.g2 = Community.objects.create(name="Work", owner=self.p)
        for g in (self.g1, self.g2):
            Membership.objects.create(community=g, user=self.p)
            Membership.objects.create(community=g, user=self.t)
        self.m = make_match(days=1)
        self.client.force_login(self.p)
        self.client.get(reverse("variant", args=["a"]))

    def test_tip_comment_counts_and_counts_endpoint(self):
        tip = Prediction.objects.create(user=self.t, match=self.m, home_score=1, away_score=0, comment="Easy win")
        r = self.client.get(reverse("matches:counts", args=[self.m.pk]))
        self.assertEqual(r.json()["comments"], 1)
        BetComment.objects.create(prediction=tip, user=self.p, text="No way")
        Reaction.objects.create(prediction=tip, user=self.p, value=Reaction.LIKE)
        n = self.client.get(reverse("matches:counts", args=[self.m.pk])).json()
        self.assertEqual((n["tips"], n["comments"], n["reactions"]), (1, 2, 1))

    def test_one_visit_answer_for_all_groups(self):
        url = reverse("communities:attend_match", args=[self.m.pk])
        r = self.client.post(url, {"value": "going"}, headers={"X-Requested-With": "fetch"})
        groups = r.json()["groups"]
        self.assertEqual(groups[str(self.g1.pk)]["going"], ["Pavol"])
        self.assertEqual(groups[str(self.g2.pk)]["going"], ["Pavol"])
        # answering from one group's Visits changes it everywhere
        self.client.post(reverse("communities:attend", args=[self.g2.pk, self.m.pk]), {"value": "not"})
        r = self.client.get(reverse("communities:visits", args=[self.g1.pk]))
        m = (r.context["visit_matches"] + r.context["visit_favorites"])[0]
        self.assertEqual(([u.nickname for u in m.going], [u.nickname for u in m.not_going]), ([], ["Pavol"]))
        r = self.client.get(reverse("matches:home_panel", args=[self.m.pk]))
        self.assertEqual(r.content.decode().count("I'm going</span>"), 1)

    def test_home_orders_by_interactions_not_friends(self):
        from friends.models import Friendship
        quiet = make_match(days=1)
        busy = make_match(days=1)
        Friendship.objects.create(from_user=self.p, to_user=self.t, accepted=True)
        Prediction.objects.create(user=self.t, match=quiet, home_score=0, away_score=0)  # friend's tip only
        stranger = User.objects.create_user("s4@x.sk", "pw", nickname="Stranger")
        tip = Prediction.objects.create(user=stranger, match=busy, home_score=2, away_score=2)
        Reaction.objects.create(prediction=tip, user=self.p, value=Reaction.LIKE)
        r = self.client.get(reverse("matches:list"))
        order = [m.pk for _, leagues in r.context["days"] for _, ms in leagues for m in ms]
        self.assertEqual(order[0], busy.pk)
        self.assertContains(r, "friends-active")


class GoingPageTests(TestCase):
    def test_people_you_know_going_with_groups(self):
        p = User.objects.create_user("p5@x.sk", "pw", nickname="Pavol")
        t = User.objects.create_user("t5@x.sk", "pw", nickname="Tondo")
        g = Community.objects.create(name="Pub", owner=p)
        Membership.objects.create(community=g, user=p)
        Membership.objects.create(community=g, user=t)
        m = make_match(days=1)
        from communities.models import Attendance
        Attendance.objects.create(match=m, user=t, going=True)
        self.client.force_login(p)
        self.client.get(reverse("variant", args=["a"]))
        r = self.client.get(reverse("matches:home_panel", args=[m.pk]))
        self.assertContains(r, "1 person you know is going")
        r = self.client.get(reverse("matches:going", args=[m.pk]))
        self.assertEqual([(e.user.nickname, e.groups) for e in r.context["known_going"]], [("Tondo", ["Pub"])])


class ProfileUpcomingTests(TestCase):
    def test_profile_shows_upcoming_and_evaluated_tips(self):
        p = User.objects.create_user("p6@x.sk", "pw", nickname="Pavol")
        t = User.objects.create_user("t6@x.sk", "pw", nickname="Tondo", profile_visibility="public")
        soon = make_match(days=2)
        Prediction.objects.create(user=t, match=soon, home_score=1, away_score=0)
        self.client.force_login(p)
        self.client.get(reverse("variant", args=["a"]))
        r = self.client.get(reverse("friends:profile", args=[t.pk]))
        self.assertEqual([m.pk for m in r.context["upcoming"]], [soon.pk])
        self.assertContains(r, "Evaluated tips")


class RemoveFriendTests(TestCase):
    def test_either_side_can_remove(self):
        from friends.models import Friendship, friend_ids
        p = User.objects.create_user("p7@x.sk", "pw", nickname="Pavol")
        t = User.objects.create_user("t7@x.sk", "pw", nickname="Tondo")
        Friendship.objects.create(from_user=t, to_user=p, accepted=True)
        self.client.force_login(p)
        self.client.get(reverse("variant", args=["a"]))
        self.assertContains(self.client.get(reverse("friends:profile", args=[t.pk])), "Remove friend")
        r = self.client.post(reverse("friends:remove", args=[t.pk]), {"next": "/friends/"})
        self.assertRedirects(r, "/friends/", fetch_redirect_response=False)
        self.assertEqual(list(friend_ids(p)), [])
