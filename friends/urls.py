from django.urls import path

from . import views

app_name = "friends"
urlpatterns = [
    path("", views.friend_list, name="list"),
    path("request/<int:user_id>/", views.send_request, name="request"),
    path("answer/<int:pk>/", views.answer_request, name="answer"),
    path("remove/<int:user_id>/", views.remove, name="remove"),
    path("u/<int:user_id>/", views.profile, name="profile"),
]
