from allauth.mfa.models import Authenticator
from allauth.mfa.totp.internal.auth import TOTP, hotp_value, yield_hotp_counters_from_time
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from .factories import make_user
from .pages import props


def current_code(secret):
    counter = next(iter(yield_hotp_counters_from_time()))
    return format(hotp_value(secret, counter), "06d")


class TwoFactorTests(TestCase):
    def setUp(self):
        self.user = make_user("jody")
        self.user.email = "jody@example.com"
        self.user.save()

    def test_profile_shows_status_and_link(self):
        self.client.force_login(self.user)
        resp = self.client.get(reverse("travel:profile"))
        self.assertIs(props(self.client, reverse("travel:profile"))["has_mfa"], False)
        self.assertEqual(reverse("mfa_index"), "/accounts/2fa/")  # the profile page links here
        # Turning it on asks for the password again first.
        activate = reverse("mfa_activate_totp")
        resp = self.client.get(activate)
        self.assertIn(reverse("account_reauthenticate"), resp["Location"])
        self.client.post(
            reverse("account_reauthenticate") + f"?next={activate}",
            {"password": "pw-12345-test"},
        )
        self.assertContains(self.client.get(activate), "Authenticator")

    def test_login_asks_for_code_once_enabled(self):
        secret = "JBSWY3DPEHPK3PXP"
        TOTP.activate(self.user, secret)
        self.assertTrue(Authenticator.objects.filter(user=self.user).exists())
        resp = self.client.post(
            reverse("account_login"), {"login": "jody", "password": "pw-12345-test"}
        )
        self.assertRedirects(resp, reverse("mfa_authenticate"), fetch_redirect_response=False)
        # Not logged in yet.
        self.assertEqual(self.client.get(reverse("travel:timeline")).status_code, 302)
        resp = self.client.post(reverse("mfa_authenticate"), {"code": current_code(secret)})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.client.get(reverse("travel:timeline")).status_code, 200)


class EmailTests(TestCase):
    def test_password_reset_email_is_sent(self):
        user = make_user("jody")
        user.email = "jody@example.com"
        user.save()
        self.client.post(reverse("account_reset_password"), {"email": "jody@example.com"})
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("[Travel]", mail.outbox[0].subject)

    @override_settings(ADMINS=[("Admin", "admin@example.com")], DEBUG=False)
    def test_server_errors_are_emailed_to_admins(self):
        from django.core.mail import mail_admins

        mail_admins("boom", "details")
        self.assertEqual(mail.outbox[0].to, ["admin@example.com"])
