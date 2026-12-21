from django.core import mail
from django.test import TestCase
from django.urls import reverse

from travel.models import Follow

from .factories import follow, make_user


class FollowFlowTests(TestCase):
    def setUp(self):
        self.josh = make_user("josh")
        self.shan = make_user("shantara")
        self.shan.email = "shan@example.com"
        self.shan.save()
        self.josh.email = "josh@example.com"
        self.josh.save()
        self.client.force_login(self.josh)

    def test_request_by_email_notifies_and_badge_shows(self):
        resp = self.client.post(reverse("travel:follow_request"), {"who": "SHAN@example.com"})
        self.assertRedirects(resp, reverse("travel:people"))
        f = Follow.objects.get()
        self.assertEqual((f.follower, f.followed, f.status), (self.josh, self.shan, "requested"))
        self.assertEqual(mail.outbox[0].to, ["shan@example.com"])
        self.assertIn("josh wants to follow", mail.outbox[0].subject)
        self.client.force_login(self.shan)
        self.assertContains(self.client.get(reverse("travel:people")), 'class="badge"')

    def test_unknown_user_gets_the_same_answer(self):
        known = self.client.post(reverse("travel:follow_request"), {"who": "shantara"}, follow=True)
        unknown = self.client.post(reverse("travel:follow_request"), {"who": "nobody"}, follow=True)
        msg = "If they have an account, they&#x27;ve been sent your request"
        self.assertContains(known, msg)
        self.assertContains(unknown, msg)
        self.assertEqual(Follow.objects.count(), 1)

    def test_cannot_follow_self(self):
        self.client.post(reverse("travel:follow_request"), {"who": "josh"})
        self.assertFalse(Follow.objects.exists())

    def test_approve_with_level_and_notify(self):
        f = follow(self.josh, self.shan, approved=False)
        mail.outbox.clear()
        # Only the followed person can approve.
        resp = self.client.post(reverse("travel:follow_approve", args=[f.pk]), {"level": "details"})
        self.assertEqual(resp.status_code, 404)
        self.client.force_login(self.shan)
        self.client.post(reverse("travel:follow_approve", args=[f.pk]), {"level": "busy"})
        f.refresh_from_db()
        self.assertEqual((f.status, f.level), ("approved", "busy"))
        self.assertIsNotNone(f.approved_at)
        self.assertEqual(mail.outbox[0].to, ["josh@example.com"])
        # Change level later.
        self.client.post(reverse("travel:follow_set_level", args=[f.pk]), {"level": "details"})
        f.refresh_from_db()
        self.assertEqual(f.level, "details")

    def test_follow_back_only_for_followers(self):
        resp = self.client.post(reverse("travel:follow_back", args=[self.shan.pk]))
        self.assertEqual(resp.status_code, 404)
        follow(self.shan, self.josh)
        self.client.post(reverse("travel:follow_back", args=[self.shan.pk]))
        self.assertTrue(Follow.objects.filter(follower=self.josh, followed=self.shan).exists())

    def test_either_side_can_remove(self):
        f = follow(self.josh, self.shan)
        stranger = make_user("eve")
        self.client.force_login(stranger)
        self.assertEqual(
            self.client.post(reverse("travel:follow_remove", args=[f.pk])).status_code, 404
        )
        self.client.force_login(self.shan)
        self.client.post(reverse("travel:follow_remove", args=[f.pk]))
        self.assertFalse(Follow.objects.exists())

    def test_people_page_lists_both_directions(self):
        follow(self.josh, self.shan, "location")
        follow(self.shan, self.josh, "details")
        resp = self.client.get(reverse("travel:people"))
        self.assertContains(resp, "You follow")
        self.assertContains(resp, "Following you")
        self.assertNotContains(resp, "Follow back")  # already following
