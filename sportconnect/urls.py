from django.contrib import admin
from django.contrib.auth.views import LogoutView
from django.urls import include, path
from django.views.generic import RedirectView, TemplateView

from accounts import views as accounts_views
from sportconnect import variants
from communities import views as community_views

urlpatterns = [
    path("", RedirectView.as_view(pattern_name="matches:list", permanent=False)),
    path("login/", accounts_views.SignInView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("register/", accounts_views.register, name="register"),
    path("profile/", accounts_views.profile, name="profile"),
    path("profile/delete/", accounts_views.delete_account, name="delete_account"),
    path("profile/visibility/", accounts_views.profile_visibility, name="profile_visibility"),
    path("privacy/", TemplateView.as_view(template_name="privacy.html"), name="privacy"),
    path("ranking/", community_views.ranking_view, name="ranking"),
    path("matches/", include("matches.urls")),
    path("groups/", include("communities.urls")),
    path("variant/<str:name>/", variants.switch, name="variant"),
    path("notifications/", include("notifications.urls")),
    path("friends/", include("friends.urls")),
    path("admin/", admin.site.urls),
]
