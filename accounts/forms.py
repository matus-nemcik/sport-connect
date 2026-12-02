from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm

from matches.models import League, Team

from .models import User


class LoginForm(AuthenticationForm):
    username = forms.EmailField(label="Email", widget=forms.EmailInput(attrs={"autofocus": True, "autocomplete": "email"}))

    def clean_username(self):
        return self.cleaned_data["username"].lower()


class RegisterForm(UserCreationForm):
    class Meta:
        model = User
        fields = ("nickname", "email")
        labels = {"nickname": "Nickname"}
        help_texts = {"nickname": "Shown to your friends in communities and rankings."}

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email


class ProfileForm(forms.ModelForm):
    favorite_leagues = forms.ModelMultipleChoiceField(
        queryset=League.objects.all(), required=False, widget=forms.CheckboxSelectMultiple,
        label="Favourite leagues",
    )
    # Filled by the type-to-search picker in profile.html (one hidden input per chosen team).
    favorite_teams = forms.ModelMultipleChoiceField(
        queryset=Team.objects.all(), required=False, widget=forms.MultipleHiddenInput,
        label="Favourite teams",
    )

    class Meta:
        model = User
        fields = ("nickname", "location", "favorite_leagues", "favorite_teams")
