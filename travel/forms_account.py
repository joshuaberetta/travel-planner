"""The sign-up form, with a honeypot: a field people never see, which bots
tend to fill in. allauth's own rate limits also apply."""

from allauth.account.forms import SignupForm as BaseSignupForm
from django import forms


class SignupForm(BaseSignupForm):
    website = forms.CharField(
        required=False,
        label="Leave this empty",
        widget=forms.TextInput(attrs={"autocomplete": "off", "tabindex": "-1"}),
    )

    def clean(self):
        data = super().clean()
        if self.cleaned_data.get("website"):
            raise forms.ValidationError("Something went wrong. Please try again.")
        return data
