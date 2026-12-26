from datetime import timedelta
from io import StringIO

from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import known, notify
from travel.models import KnownPerson, KnownPlace, ReachOut, Visibility

from .factories import follow, make_contact, make_place, make_stay, make_user
from .pages import props


def run(*args):
    call_command("check_overlaps", *args, stdout=StringIO())


@override_settings(SITE_URL="https://travel.example.com")
class KnownPeopleTests(TestCase):
    def setUp(self):
        self.jody = make_user("jody")
        self.jody.email = "jody@example.com"
        self.jody.save()
        self.today = timezone.localdate()
        self.nairobi = make_place("Nairobi", -1.29, 36.82, "KE")
        self.athi = make_place("Athi River", -1.45, 36.98, "KE")  # ~25 km
        self.mombasa = make_place("Mombasa", -4.04, 39.67, "KE")  # ~440 km
        self.geneva = make_place("Geneva", 46.2, 6.14, "CH")
        start = self.today + timedelta(days=10)
        self.trip = make_stay(
            self.jody.person, self.athi, start=start, end=start + timedelta(days=5), title="HEAT"
        )
        self.wanjiru = make_contact(self.jody, "Wanjiru")
        self.kp = KnownPerson.objects.create(
            owner=self.jody, person=self.wanjiru, reach_out="wanjiru@example.org", tags="colleague"
        )
        KnownPlace.objects.create(known=self.kp, place=self.nairobi)
        self.client.force_login(self.jody)

    def matches(self):
        return known.matches_for_stays(self.jody, [self.trip]).get(self.trip.pk, [])

    def test_city_match(self):
        [m] = self.matches()
        self.assertEqual((m.where, m.distance_km), ("here", 25))

    def test_nearby_and_country(self):
        self.trip.place = self.mombasa
        self.trip.save()
        [m] = self.matches()
        self.assertEqual(m.where, "country")  # 440 km: beyond nearby, same country
        KnownPlace.objects.all().delete()
        KnownPlace.objects.create(known=self.kp, place=self.mombasa, scope="country")
        self.trip.place = self.nairobi
        self.trip.save()
        self.assertEqual(self.matches()[0].where, "country")

    def test_no_match_elsewhere(self):
        self.trip.place = self.geneva
        self.trip.save()
        self.assertEqual(self.matches(), [])

    def test_muted(self):
        self.kp.muted = True
        self.kp.save()
        self.assertEqual(self.matches(), [])

    def test_stay_page_shows_owner_only(self):
        url = reverse("travel:stay_detail", args=[self.trip.code])
        [match] = props(self.client, url)["known"]
        self.assertEqual(match["person"]["name"], "Wanjiru")
        self.assertIn("wanjiru@example.org", match["reach_out"])
        # A follower at Details level sees the stay, never the known people.
        anna = make_user("anna")
        self.trip.visibility = Visibility.FRIENDS
        self.trip.save()
        follow(anna, self.jody, "details")
        self.client.force_login(anna)
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, "Wanjiru")
        self.assertIsNone(props(self.client, url)["known"])

    def test_overlaps_page_lists_known_people(self):
        [trip] = props(self.client, reverse("travel:overlaps"))["known_trips"]
        self.assertEqual(trip["stay"]["url"], reverse("travel:stay_detail", args=[self.trip.code]))
        self.assertEqual([m["person"]["name"] for m in trip["matches"]], ["Wanjiru"])

    def test_reminder_due_once(self):
        # 3 weeks default, trip in 10 days: due now.
        run()
        [msg] = mail.outbox
        self.assertIn("Reach out to Wanjiru before Athi River?", msg.subject)
        self.assertIn("wanjiru@example.org", msg.body)
        self.assertIn("/notifications/unsubscribe/", msg.extra_headers["List-Unsubscribe"])
        run()
        self.assertEqual(len(mail.outbox), 1)

    def test_reminder_waits_for_lead_time(self):
        self.kp.lead_weeks = 1
        self.kp.save()
        run()
        self.assertEqual(mail.outbox, [])
        self.assertEqual(known.due(self.jody, today=self.today + timedelta(days=2)), [])
        self.assertEqual(len(known.due(self.jody, today=self.today + timedelta(days=3))), 1)

    def test_reminders_off(self):
        self.jody.profile.reach_out_weeks = 0
        self.jody.profile.save()
        run()
        self.assertEqual(mail.outbox, [])

    def post_action(self, action):
        return self.client.post(
            reverse("travel:reach_out_action", args=[self.trip.code, self.kp.pk]),
            {"action": action, "next": "https://evil.example.com/"},
        )

    def test_actions(self):
        resp = self.post_action("skip")
        self.assertRedirects(resp, reverse("travel:stay_detail", args=[self.trip.code]))
        self.assertEqual(ReachOut.objects.get().status, "skipped")
        self.assertEqual(known.due(self.jody), [])
        self.post_action("undo")
        self.assertEqual(len(known.due(self.jody)), 1)
        self.post_action("snooze")
        self.assertEqual(known.due(self.jody), [])
        self.assertEqual(len(known.due(self.jody, today=self.today + timedelta(days=7))), 1)
        self.post_action("met")
        self.kp.refresh_from_db()
        self.assertEqual(self.kp.last_met, self.today)
        self.assertEqual(ReachOut.objects.get().status, "met")

    def test_actions_need_ownership(self):
        eve = make_user("eve")
        self.client.force_login(eve)
        self.assertEqual(self.post_action("skip").status_code, 404)

    def test_edit_page_and_places(self):
        url = reverse("travel:known_edit", args=[self.wanjiru.pk])
        self.assertContains(self.client.get(url), "Nairobi")
        self.client.post(
            url,
            {
                "add_place": "1",
                "kp-place_id": self.geneva.pk,
                "kp-scope": "city",
                "kp-note": "summers",
            },
        )
        self.assertTrue(KnownPlace.objects.filter(known=self.kp, place=self.geneva).exists())
        self.client.post(url, {"k-tags": "colleague, host", "k-how_known": "Northwind"})
        self.kp.refresh_from_db()
        self.assertEqual(self.kp.tag_list, ["colleague", "host"])
        kp = KnownPlace.objects.get(place=self.geneva)
        self.client.post(reverse("travel:known_place_delete", args=[kp.pk]))
        self.assertFalse(KnownPlace.objects.filter(pk=kp.pk).exists())

    def test_notes_on_followed_friend_but_not_strangers_or_self(self):
        anna, eve = make_user("anna"), make_user("eve")
        follow(self.jody, anna, "busy")
        self.assertEqual(
            self.client.get(reverse("travel:known_edit", args=[anna.person.pk])).status_code, 200
        )
        for p in [eve.person, self.jody.person]:
            resp = self.client.get(reverse("travel:known_edit", args=[p.pk]))
            self.assertEqual(resp.status_code, 404)

    def test_people_page_groups_by_country(self):
        [group] = props(self.client, reverse("travel:people"))["known"]
        self.assertEqual(group["country"], "Kenya")
        self.assertEqual([p["name"] for p in group["people"]], ["Wanjiru"])

    def test_others_never_see_your_known_people(self):
        eve = make_user("eve")
        self.client.force_login(eve)
        resp = self.client.get(reverse("travel:people"))
        self.assertNotContains(resp, "Wanjiru")
        self.assertEqual(known.upcoming(eve), {})

    def test_unsubscribe_reach_out(self):
        token = notify.unsubscribe_token(self.jody, "reach_out")
        self.client.post(reverse("travel:unsubscribe", args=[token]))
        self.jody.profile.refresh_from_db()
        self.assertEqual(self.jody.profile.reach_out_weeks, 0)
        self.assertEqual(self.jody.profile.overlap_emails, "weekly")
