"""Emails carry their text as HTML too, in the look of the site."""

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from travel import notify
from travel.mail import EmailMessage, html, send_mail
from travel.models import NewsletterSubscriber


@override_settings(HOME_URL="https://example.com", SITE_URL="https://app.example.com")
class HtmlEmailTests(TestCase):
    def test_text_becomes_paragraphs_lists_and_links(self):
        page = html(
            "Two overlaps",
            "Hi Jody,\n\nNew this week:\n\n- Eve: same place\n  Lisbon <b>\n- Sam: nearby\n\n"
            "See them all: https://app.example.com/overlaps/\n\n"
            "Stop these emails: https://app.example.com/unsubscribe/x/\n",
        )
        self.assertIn("<h1", page)
        self.assertIn("Two overlaps</h1>", page)
        self.assertIn(">Eve: same place<br>Lisbon &lt;b&gt;</li>", page)
        self.assertEqual(page.count("<li"), 2)
        self.assertIn('<a href="https://app.example.com/overlaps/"', page)
        self.assertIn(">See them all</a>", page)
        self.assertIn(">Stop these emails</a>", page)
        self.assertNotIn("<b>", page)

    def test_a_named_link_is_a_button_and_a_listed_line_a_heading(self):
        page = html(
            "Where to go in May: Porto and more",
            "Where to go in May\n\nPORTO, Portugal\nGood then.\n\nOpen:\nhttps://example.com/x\n",
            buttons={"https://example.com/x": "Take a look"},
            headings=["PORTO, Portugal"],
        )
        self.assertEqual(page.count("Where to go in May"), 2)  # the title, in <title> and <h1>
        self.assertIn(">PORTO, Portugal</h2>", page)
        self.assertIn(">Take a look</a>", page)

    def test_every_email_has_both(self):
        send_mail("[Site] Hello", "Hi,\n\nA line.\n", None, ["a@example.com"])
        message = mail.outbox[0]
        self.assertEqual(message.body, "Hi,\n\nA line.\n\n— Vee, the Travel assistant\n")
        page, kind = message.alternatives[0]
        self.assertEqual(kind, "text/html")
        self.assertIn("A line.", page)
        self.assertIn("— Vee, the Travel assistant", page)

    def test_the_sign_off_goes_above_the_housekeeping_links(self):
        body = "Hi,\n\nNews.\n\nChange these: https://x.test/profile/\nStop: https://x.test/unsubscribe/1/\n"
        send_mail("Hello", body, None, ["a@example.com"])
        text = mail.outbox[0].body
        self.assertLess(text.index("News."), text.index("— Vee"))
        self.assertLess(text.index("— Vee"), text.index("Change these"))
        self.assertTrue(text.endswith("unsubscribe/1/\n"))
        self.assertEqual(text.count("— Vee"), 1)

    def test_the_waiting_list_email_has_a_button_to_confirm(self):
        subscriber = NewsletterSubscriber.objects.create(email="a@example.com")
        self.assertTrue(notify.newsletter_confirm(subscriber))
        page = mail.outbox[0].alternatives[0][0]
        self.assertIn("Confirm my address</a>", page)
        self.assertIn("/newsletter/confirm/", page)

    def test_arabic_reads_right_to_left(self):
        subscriber = NewsletterSubscriber.objects.create(email="a@example.com", language="ar")
        notify.newsletter_confirm(subscriber)
        self.assertIn('dir="rtl"', mail.outbox[0].alternatives[0][0])

    def test_account_emails_have_both_too(self):
        from allauth.account.adapter import get_adapter

        user = get_user_model().objects.create_user("jody", "jody@example.com", "pw")
        message = get_adapter().render_mail(
            "account/email/password_reset_key",
            user.email,
            {"user": user, "password_reset_url": "https://app.example.com/reset/abc/"},
        )
        self.assertEqual(message.alternatives[0][1], "text/html")
        self.assertIn("https://app.example.com/reset/abc/", message.alternatives[0][0])


@override_settings(
    DEFAULT_FROM_EMAIL="Site <notifications@example.com>", EMAIL_REPLY_TO="hello@example.com"
)
class SenderTests(TestCase):
    def test_replies_go_to_the_contact_address(self):
        send_mail("Hi", "Text", None, ["ana@example.com"])
        get_user_model().objects.create_user("ana", "ana@example.com", "pw")
        self.client.post(reverse("account_reset_password"), {"email": "ana@example.com"})
        self.assertEqual(len(mail.outbox), 2)
        for message in mail.outbox:
            self.assertEqual(message.from_email, "Site <notifications@example.com>")
            self.assertEqual(message.reply_to, ["hello@example.com"])

    def test_a_message_with_its_own_keeps_it(self):
        own = EmailMessage("Hi", "Text", to=["a@example.com"], reply_to=["b@example.com"])
        self.assertEqual(own.reply_to, ["b@example.com"])
        with override_settings(EMAIL_REPLY_TO=""):
            self.assertEqual(EmailMessage("Hi", "Text", to=["a@example.com"]).reply_to, [])
