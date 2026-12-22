from datetime import timedelta
from io import StringIO

from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import notify
from travel.models import Overlap, Visibility

from .factories import follow, make_place, make_stay, make_user
from .pages import props


def run(cmd, *args):
    out = StringIO()
    call_command(cmd, *args, stdout=out)
    return out.getvalue()


@override_settings(SITE_URL="https://travel.example.com")
class OverlapEmailTests(TestCase):
    def setUp(self):
        self.josh = make_user("josh")
        self.josh.email = "josh@example.com"
        self.josh.save()
        self.anna = make_user("anna")
        self.bxl = make_place("Brussels", 50.85, 4.35, "BE")
        start = timezone.localdate() + timedelta(days=20)
        make_stay(self.josh.person, self.bxl, start=start, end=start + timedelta(days=5))
        self.theirs = make_stay(
            self.anna.person,
            self.bxl,
            start=start + timedelta(days=2),
            end=start + timedelta(days=8),
            title="Anna secret title",
            notes="anna notes",
            visibility=Visibility.FRIENDS,
        )
        self.follow = follow(self.josh, self.anna, "location")

    def set_pref(self, value):
        self.josh.profile.overlap_emails = value
        self.josh.profile.save()

    def test_immediate_once(self):
        self.set_pref("immediate")
        self.assertIn("1 emailed", run("check_overlaps"))
        [msg] = mail.outbox
        self.assertEqual(msg.to, ["josh@example.com"])
        self.assertIn("You'll overlap with anna in Brussels, BE", msg.subject)
        self.assertIn("https://travel.example.com/overlaps/", msg.body)
        self.assertNotIn("Anna secret title", msg.body)
        self.assertNotIn("anna notes", msg.body)
        self.assertIn(
            "https://travel.example.com/notifications/unsubscribe/",
            msg.extra_headers["List-Unsubscribe"],
        )
        self.assertEqual(msg.extra_headers["List-Unsubscribe-Post"], "List-Unsubscribe=One-Click")
        self.assertIsNotNone(Overlap.objects.get().notified_at)
        # Not again.
        run("check_overlaps")
        self.assertEqual(len(mail.outbox), 1)

    def test_material_change_announced_again(self):
        self.set_pref("immediate")
        run("check_overlaps")
        self.theirs.end_date += timedelta(days=3)
        self.theirs.start_date -= timedelta(days=1)
        self.theirs.save()
        run("check_overlaps")
        self.assertEqual(len(mail.outbox), 2)

    def test_details_level_includes_title(self):
        self.set_pref("immediate")
        self.follow.level = "details"
        self.follow.save()
        run("check_overlaps")
        self.assertIn("Anna secret title", mail.outbox[0].body)

    def test_weekly_digest(self):
        self.set_pref("weekly")
        run("check_overlaps")
        self.assertEqual(mail.outbox, [])  # weekly people wait for the digest
        self.assertIn("1 sent", run("send_digests"))
        self.assertIn("This week: 1 new overlap", mail.outbox[0].subject)
        run("send_digests")
        self.assertEqual(len(mail.outbox), 1)

    def test_off_sends_nothing(self):
        self.set_pref("off")
        run("check_overlaps")
        run("send_digests")
        self.assertEqual(mail.outbox, [])

    def test_no_email_address_no_email(self):
        self.set_pref("immediate")
        self.josh.email = ""
        self.josh.save()
        run("check_overlaps")
        self.assertEqual(mail.outbox, [])

    def test_together_not_emailed(self):
        self.set_pref("immediate")
        self.josh.person.stays.get().companions.add(self.anna.person)
        run("check_overlaps")
        self.assertEqual(mail.outbox, [])

    def test_unsubscribe_link(self):
        token = notify.unsubscribe_token(self.josh)
        url = reverse("travel:unsubscribe", args=[token])
        self.assertEqual(props(self.client, url), {"done": False, "what": "emails about overlaps"})
        self.josh.profile.refresh_from_db()
        self.assertEqual(self.josh.profile.overlap_emails, "weekly")  # GET changes nothing
        # One-click POST from a mail client: no session, no CSRF token.
        client = self.client_class(enforce_csrf_checks=True)
        resp = client.post(url, {"List-Unsubscribe": "One-Click"})
        self.assertContains(resp, '"done": true')  # the page says they are off
        self.josh.profile.refresh_from_db()
        self.assertEqual(self.josh.profile.overlap_emails, "off")

    def test_bad_unsubscribe_token(self):
        self.assertEqual(self.client.post("/notifications/unsubscribe/forged/").status_code, 404)
        other = notify.unsubscribe_token(self.anna)
        self.assertEqual(notify.user_id_from_unsubscribe_token(other), self.anna.pk)
        self.assertIsNone(notify.user_id_from_unsubscribe_token(other[:-2] + "xx"))

    def test_lost_access_before_sending(self):
        self.set_pref("immediate")
        run("check_overlaps", "--no-email")
        self.follow.level = "busy"
        self.follow.save()
        # The row is still stored but must not be described.
        from travel import notifications

        notifications.send_pending(self.josh, digest=False)
        self.assertEqual(mail.outbox, [])
