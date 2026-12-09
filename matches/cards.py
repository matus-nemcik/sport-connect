"""Shared helpers for lists of match cards (Matches, My bets, group Bets)."""
from .models import League, Prediction


def annotate_cards(matches, user):
    """Add my_tip, home_fav, away_fav and is_favorite to each match (used by _card.html)."""
    fav_names = {n.lower() for n in user.favorite_teams.values_list("name", flat=True)}
    tips = {p.match_id: p for p in Prediction.objects.filter(user=user, match__in=[m.pk for m in matches])}
    for m in matches:
        m.my_tip = tips.get(m.pk)
        m.home_fav = m.home_team.name.lower() in fav_names
        m.away_fav = m.away_team.name.lower() in fav_names
        m.is_favorite = m.home_fav or m.away_fav
    return matches


def chip_filter(matches, user, code):
    """Quick filter: '' = all, 'fav' = favourite teams or leagues, otherwise a league code."""
    if code == "fav":
        fav_leagues = set(user.favorite_leagues.values_list("pk", flat=True))
        return [m for m in matches if m.is_favorite or m.league_id in fav_leagues]
    if code:
        return [m for m in matches if m.league.code == code]
    return matches


def chip_context(matches, user, code):
    """Leagues present in the (unfiltered) list and whether the Favourites chip makes sense."""
    league_ids = {m.league_id for m in matches}
    return {
        "chip_leagues": League.objects.filter(pk__in=league_ids),
        "league_code": code,
        "has_favorites": user.favorite_teams.exists() or user.favorite_leagues.exists(),
    }
