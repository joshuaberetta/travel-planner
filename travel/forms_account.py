"""The sign-up form, with a honeypot: a field people never see, which bots
tend to fill in. allauth's own rate limits also apply."""

from allauth.account.forms import SignupForm as BaseSignupForm
from django import forms
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l


class SignupForm(BaseSignupForm):
    website = forms.CharField(
        required=False,
        label=_l("Leave this empty"),
        widget=forms.TextInput(attrs={"autocomplete": "off", "tabindex": "-1"}),
    )

    def clean(self):
        data = super().clean()
        if self.cleaned_data.get("website"):
            raise forms.ValidationError(_("Something went wrong. Please try again."))
        return data
