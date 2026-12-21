"""Welcome after sign-up, export and account deletion (milestone F)."""

import json

from django import forms
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from . import account_data, billing
from .models import Subscription


@login_required
def welcome(request):
    return render(request, "travel/welcome.html")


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
    username = forms.CharField(label="Type your username to confirm")

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_username(self):
        value = self.cleaned_data["username"].strip()
        if value != self.user.username:
            raise forms.ValidationError("That isn't your username.")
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
        messages.success(request, "Your account and everything in it is deleted.")
        return redirect("account_login")
    return render(request, "travel/account_delete.html", {"form": form, "sub": sub})
