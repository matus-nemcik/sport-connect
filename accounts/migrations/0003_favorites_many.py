"""Favourite league/team: one -> many. Existing single favourites are kept."""

from django.db import migrations, models


def copy_favourites(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    for user in User.objects.exclude(favorite_league=None, favorite_team=None):
        if user.favorite_league_id:
            user.favorite_leagues.add(user.favorite_league_id)
        if user.favorite_team_id:
            user.favorite_teams.add(user.favorite_team_id)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0002_initial"),
        ("matches", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="favorite_leagues",
            field=models.ManyToManyField(blank=True, related_name="fans", to="matches.league"),
        ),
        migrations.AddField(
            model_name="user",
            name="favorite_teams",
            field=models.ManyToManyField(blank=True, related_name="fans", to="matches.team"),
        ),
        migrations.RunPython(copy_favourites, migrations.RunPython.noop),
        migrations.RemoveField(model_name="user", name="favorite_league"),
        migrations.RemoveField(model_name="user", name="favorite_team"),
    ]
