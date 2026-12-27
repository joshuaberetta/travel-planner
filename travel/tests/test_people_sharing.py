"""Following each other shows nothing while stays are "Only me": said, with a way out."""

from datetime import date

from django.test import TestCase
from django.urls import reverse

from travel.models import Follow, Stay

from . import pages
from .factories import follow, make_place, make_stay, make_user


class OnlyMeTests(TestCase):
    def setUp(self):
        self.fay, self.bo = make_user("fay"), make_user("bo")
        self.lisbon = make_place("Lisbon", 38.72, -9.14, "PT")
        self.mine = make_stay(self.fay.person, self.lisbon, date(2027, 2, 6), date(2027, 2, 20))
        make_stay(self.fay.person, self.lisbon, date(2026, 1, 1), date(2026, 1, 5))  # over
        self.client.force_login(self.fay)
        self.people = reverse("travel:people")

    def test_approving_a_follower_says_what_they_cannot_see_and_offers_to_share(self):
        self.assertEqual(pages.props(self.client, self.people)["only_me"], 0)  # nobody follows
        asked = follow(self.bo, self.fay, level="location", approved=False)
        self.assertEqual(pages.props(self.client, self.people)["only_me"], 1)
        answer = self.client.post(
            reverse("travel:follow_approve", args=[asked.pk]), {"level": "location"}, follow=True
        )
        said = " ".join(str(m) for m in answer.context["messages"]) if answer.context else ""
        said = said or answer.content.decode()
        self.assertIn("Only me", said)
        self.assertEqual(Follow.objects.get(pk=asked.pk).status, Follow.Status.APPROVED)
        self.client.post(reverse("travel:stays_share"))
        self.mine.refresh_from_db()
        self.assertEqual(self.mine.visibility, "friends")
        self.assertEqual(Stay.objects.filter(visibility="private").count(), 1)  # the past one
        self.assertEqual(pages.props(self.client, self.people)["only_me"], 0)

    def test_an_overlap_says_when_the_other_person_cannot_see_it(self):
        theirs = make_stay(
            self.bo.person, self.lisbon, date(2027, 2, 10), date(2027, 2, 14), visibility="friends"
        )
        follow(self.fay, self.bo, level="location")
        follow(self.bo, self.fay, level="location")
        page = reverse("travel:overlaps")
        rows = pages.props(self.client, page)["friends"][0]["overlaps"]
        self.assertEqual(rows[0]["unseen"], "private")
        self.assertTrue(theirs.pk)
        self.client.post(reverse("travel:stays_share"))
        rows = pages.props(self.client, page)["friends"][0]["overlaps"]
        self.assertNotIn("unseen", rows[0])
