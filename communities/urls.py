from django.urls import path

from . import views

app_name = "communities"
urlpatterns = [
    path("", views.community_list, name="list"),
    path("new/", views.community_create, name="create"),
    path("check-emails/", views.check_emails, name="check_emails"),
    path("invitations/<int:inv_id>/", views.answer_invitation, name="answer_invitation"),
    path("<int:pk>/", views.community_detail, name="detail"),  # opens on Rankings
    path("<int:pk>/rankings/", views.community_detail, {"tab": "rankings"}, name="rankings"),
    path("<int:pk>/members/", views.community_detail, {"tab": "members"}, name="members"),
    path("<int:pk>/bets/", views.community_detail, {"tab": "bets"}, name="bets"),
    path("<int:pk>/visits/", views.community_detail, {"tab": "visits"}, name="visits"),
    path("<int:pk>/visits/<int:match_id>/", views.attend, name="attend"),
    path("visits/match/<int:match_id>/", views.attend_match, name="attend_match"),
    path("<int:pk>/settings/", views.community_settings, name="settings"),
    path("<int:pk>/invite/", views.invite_member, name="invite"),
    path("<int:pk>/members/<int:user_id>/remove/", views.remove_member, name="remove_member"),
    path("<int:pk>/invitations/<int:inv_id>/cancel/", views.cancel_invitation, name="cancel_invitation"),
    path("<int:pk>/join/", views.join, name="join"),
    path("<int:pk>/leave/", views.leave, name="leave"),
]
