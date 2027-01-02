"""Welcome after sign-up, export and account deletion (milestone F)."""

import json

from django import forms
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.views.decorators.http import require_http_methods, require_POST

from . import account_data, billing, dashboard, forms_json, language
from .models import Subscription
from .pages import render_page


@login_required
def welcome(request):
    steps = dashboard.first_steps(request.user)
    return render_page(request, "account/Welcome", {"first_steps": steps}, title=_("Welcome"))


@login_required
@require_POST
def export(request):
    data = account_data.export(request.user)
    stamp = timezone.localdate().isoformat()
    response = HttpResponse(
        json.dumps(data, indent=2, default=str), content_type="application/json"
    )
    response["Content-Disposition"] = f'attachment; filename="travel-{stamp}.json"'
    return response


class DeleteForm(forms.Form):
    username = forms.CharField(label=_l("Type your username to confirm"))

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_username(self):
        value = self.cleaned_data["username"].strip()
        if value != self.user.username:
            raise forms.ValidationError(_("That isn't your username."))
        return value


@login_required
@require_http_methods(["GET", "POST"])
def delete_account(request):
    user = request.user
    sub = Subscription.objects.filter(user=user, status__in=billing.PAID).first()
    form = DeleteForm(request.POST or None, user=user)
    if request.method == "POST" and form.is_valid() and sub is None:
        account_data.delete_account(user)
        logout(request)
        messages.success(request, _("Your account and everything in it is deleted."))
        # Their choice of language went with the profile: the next page keeps to it.
        return language.remember(redirect("account_login"), language.current())
    return render_page(
        request,
        "account/Delete",
        {
            "form": forms_json.describe(form),
            "subscription": sub.get_status_display().lower() if sub else "",
        },
        title=_("Delete account"),
        status=422 if form.is_bound else 200,
    )
