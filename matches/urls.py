from django.urls import path

from . import views

app_name = "matches"
urlpatterns = [
    path("", views.match_list, name="list"),
    path("<int:pk>/", views.match_detail, name="detail"),
    path("<int:pk>/panel/", views.home_panel, name="home_panel"),
    path("<int:pk>/counts/", views.match_counts, name="counts"),
    path("<int:pk>/going/", views.going, name="going"),
    path("tips/<int:pk>/react/", views.react, name="react"),
    path("tips/<int:pk>/comment/", views.comment, name="comment"),
    path("my-bets/", views.my_bets, name="my_bets"),
    path("leagues/<str:code>/favourite/", views.toggle_favorite_league, name="favorite_league"),
    path("teams/<int:pk>/favourite/", views.toggle_favorite_team, name="favorite_team"),
    path("teams/<int:pk>/", views.team_page, name="team"),
    path("teams/search/", views.team_search, name="team_search"),
    path("<int:pk>/tip/delete/", views.delete_tip, name="delete_tip"),
]
