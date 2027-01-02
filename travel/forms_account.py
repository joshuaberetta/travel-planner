"""The sign-up form, with a honeypot: a field people never see, which bots
tend to fill in. allauth's own rate limits also apply."""

from allauth.account.forms import SignupForm as BaseSignupForm
from allauth.core import context
from django import forms
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from . import invites


class SignupForm(BaseSignupForm):
    website = forms.CharField(
        required=False,
        label=_l("Leave this empty"),
        widget=forms.TextInput(attrs={"autocomplete": "off", "tabindex": "-1"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The placeholder would only repeat the label above it.
        for name, field in self.fields.items():
            field.widget.attrs.pop("placeholder", None)
            if name in ("username", "password1"):  # templates/account/signup.html
                field.widget.attrs["aria-describedby"] = f"{name}-note"
        self.fields["username"].widget.attrs |= {
            "autocapitalize": "none",
            "autocorrect": "off",
            "spellcheck": "false",
        }
        # An invitation counts as proof of the address it was sent to, and of no
        # other: the account is made with that one, whatever is posted.
        invite = invites.from_session(context.request) if context.request else None
        self.invited = invite is not None
        if invite:
            self.initial["email"] = invite.email
            self.fields["email"].disabled = True
            self.fields["email"].widget.attrs["aria-describedby"] = "email-note"

    def clean(self):
        data = super().clean()
        if self.cleaned_data.get("website"):
            raise forms.ValidationError(_("Something went wrong. Please try again."))
        return data
