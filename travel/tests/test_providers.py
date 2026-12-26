"""Provider accounts, campaign tags and demand totals."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import billing, business, campaign, insights, office, providers, services, whatson
from travel.models import (
    DemandWeek,
    FeaturePurchase,
    Happening,
    HappeningDay,
    NewsletterSubscriber,
    Proposal,
    Subscription,
)

from . import pages
from .factories import follow, make_place, make_stay, make_user


class Base(TestCase):
    def setUp(self):
        self.jody, self.lian, self.sam = make_user("jody"), make_user("lian"), make_user("sam")
        self.boss = get_user_model().objects.create_superuser("boss", "b@example.com", "pw-1234567")
        self.today = timezone.localdate()
        self.lisbon = make_place("Lisbon", 38.72, -9.14, "PT")
        make_stay(self.jody.person, self.lisbon, self.day(10), self.day(20))

    def day(self, n):
        return self.today + timedelta(days=n)

    def found(self, title="Fado night"):
        """An event the research found in Lisbon during jody's stay."""
        return Happening.objects.create(
            title=title,
            title_key=whatson.key(title),
            kind="music",
            city="Lisbon",
            city_key="lisbon",
            country="PT",
            lat=38.72,
            lng=-9.14,
            starts=self.day(12),
            ends=self.day(12),
            url="https://example.com/fado",
        )

    def own(self, user, title="Tile painting class"):
        return whatson.add(
            user,
            self.lisbon,
            {
                "title": title,
                "kind": "arts",
                "starts": self.day(13),
                "url": "https://example.com/c",
            },
        )


class ProviderTests(Base):
    def test_a_providers_events_carry_its_name(self):
        self.client.force_login(self.lian)
        self.assertIsNone(pages.props(self.client, reverse("travel:provider"))["provider"])
        self.client.post(
            reverse("travel:provider"),
            {"do": "register", "name": "Azulejo Studio", "website": "azulejo.example"},
        )
        mine = providers.of(self.lian)
        self.assertEqual((mine.name, mine.website), ("Azulejo Studio", "https://azulejo.example"))
        event = self.own(self.lian)
        self.assertEqual((event.organiser, event.provider), ("Azulejo Studio", mine))
        # A meetup stays a person's own invitation.
        meetup = whatson.add(
            self.lian,
            self.lisbon,
            {"title": "Coffee, anyone?", "kind": "meetup", "starts": self.day(11)},
        )
        self.assertIsNone(meetup.provider)
        page = pages.props(self.client, reverse("travel:provider"))
        self.assertEqual([e["title"] for e in page["provider"]["events"]], ["Tile painting class"])
        self.assertIsNone(page["checkout"])  # featuring isn't on sale here

    def test_shown_and_opened_are_counted_but_not_for_its_owner(self):
        providers.register(self.lian, "Azulejo Studio")
        make_stay(self.lian.person, self.lisbon, self.day(10), self.day(20))
        event = self.own(self.lian)
        url = reverse("travel:whats_on")
        self.client.force_login(self.lian)
        self.client.get(url)
        self.assertFalse(HappeningDay.objects.exists())
        self.client.force_login(self.jody)
        row = next(
            e
            for p in pages.props(self.client, url)["places"]
            for e in p["events"]
            if e["id"] == event.pk
        )
        self.assertEqual(row["organiser"], "Azulejo Studio")
        self.client.get(url)
        response = self.client.get(row["open"])
        self.assertRedirects(response, "https://example.com/c", fetch_redirect_response=False)
        day = HappeningDay.objects.get(happening=event)
        self.assertEqual((day.shown, day.opened), (2, 1))
        stats = providers.page(providers.of(self.lian))["events"][0]
        self.assertEqual((stats["shown"], stats["opened_month"]), (2, 1))
        # Someone who can't see the event can't use its link to count or to leave.
        self.client.force_login(self.sam)
        hidden = self.found("Hidden")
        Happening.objects.filter(pk=hidden.pk).update(hidden=True)
        self.assertEqual(
            self.client.get(reverse("travel:whats_on_open", args=[hidden.pk])).status_code, 404
        )

    def test_a_claim_waits_for_a_person(self):
        providers.register(self.lian, "Casa do Fado")
        make_stay(self.lian.person, self.lisbon, self.day(10), self.day(20))
        event = self.found()
        self.client.force_login(self.jody)  # not a provider: nothing to claim
        self.client.post(reverse("travel:whats_on"), {"do": "claim", "id": event.pk})
        self.assertFalse(Proposal.objects.exists())
        self.client.force_login(self.lian)
        self.client.post(reverse("travel:whats_on"), {"do": "claim", "id": event.pk})
        proposal = Proposal.objects.get()
        self.assertEqual((proposal.kind, proposal.status), ("claim_event", "waiting"))
        event.refresh_from_db()
        self.assertIsNone(event.provider)
        with self.assertRaises(services.ServiceError):
            providers.claim(self.lian, event.pk)  # already asked
        office.decide(self.boss, proposal.pk, True)
        event.refresh_from_db()
        self.assertEqual((event.organiser, event.provider.name), ("Casa do Fado", "Casa do Fado"))
        self.assertFalse(providers.claimable(providers.of(self.lian), event))

    def test_asking_to_feature_while_it_isnt_on_sale(self):
        providers.register(self.lian, "Azulejo Studio")
        event = self.own(self.lian)
        self.client.force_login(self.lian)
        self.client.post(reverse("travel:provider"), {"do": "ask", "id": event.pk})
        proposal = Proposal.objects.get()
        self.assertEqual(proposal.kind, "feature_event")
        office.decide(self.boss, proposal.pk, True)
        event.refresh_from_db()
        self.assertEqual(event.featured_until, self.today + timedelta(days=30))
        # Not someone else's event.
        other = self.found()
        self.assertEqual(
            self.client.post(reverse("travel:provider"), {"do": "ask", "id": other.pk}).status_code,
            404,
        )

    @override_settings(
        BILLING_ENABLED=True, PADDLE_PRICE_FEATURE="pri_feature", PADDLE_CLIENT_TOKEN="test_x"
    )
    def test_a_payment_features_the_event_once(self):
        mine = providers.register(self.lian, "Azulejo Studio")
        event = self.own(self.lian)
        self.client.force_login(self.lian)
        page = pages.props(self.client, reverse("travel:provider"))
        self.assertEqual(page["checkout"]["price"], "pri_feature")
        ref = page["provider"]["events"][0]["ref"]

        def paid(event_id, feature, txn="txn_1"):
            return billing.handle_event(
                {
                    "event_id": event_id,
                    "event_type": "transaction.completed",
                    "data": {
                        "id": txn,
                        "items": [{"price": {"id": "pri_feature"}, "quantity": 1}],
                        "custom_data": {"ref": billing.checkout_ref(self.lian), "feature": feature},
                        "details": {"totals": {"total": "2900", "currency_code": "EUR"}},
                    },
                }
            )

        self.assertEqual(paid("evt_1", ref), f"featured until {self.today + timedelta(days=30)}")
        self.assertEqual(paid("evt_1", ref), "duplicate")
        event.refresh_from_db()
        self.assertTrue(whatson.featured(event))
        bought = FeaturePurchase.objects.get()
        self.assertEqual(
            (bought.provider, str(bought.amount), bought.currency), (mine, "29.00", "EUR")
        )
        # A reference that was tampered with, or for someone else's event, features nothing.
        self.assertEqual(paid("evt_2", ref + "x", "txn_2"), "unknown event")
        other = providers.register(self.sam, "Other")
        self.assertEqual(
            paid("evt_3", providers.feature_ref(other, event), "txn_3"), "unknown event"
        )
        self.assertEqual(FeaturePurchase.objects.count(), 1)
        figures = business.metrics()
        self.assertEqual((figures["providers"], figures["feature_sales_month"]), (2, 1))
        self.assertEqual(figures["feature_revenue_month"], 29.0)


class CampaignTests(Base):
    def setUp(self):
        super().setUp()
        from django.core.cache import cache

        cache.clear()  # the waiting list's hourly limit

    def signup(self, email="new@example.com", username="newbie"):
        return self.client.post(
            reverse("account_signup"),
            {
                "email": email,
                "username": username,
                "password1": "a-long-pass-phrase-9",
                "password2": "a-long-pass-phrase-9",
            },
        )

    @override_settings(SIGNUP_MODE="open")
    def test_the_first_tagged_link_is_kept_at_signup(self):
        self.client.get("/accounts/login/?utm_source=Instagram&utm_campaign=Lisbon Reel!")
        self.client.get("/accounts/login/?utm_source=later")
        self.signup()
        profile = get_user_model().objects.get(username="newbie").profile
        self.assertEqual((profile.source, profile.campaign), ("instagram", "lisbon-reel"))

    @override_settings(SIGNUP_MODE="open", HOME_URL="https://example.com/")
    def test_the_waiting_lists_tag_follows_the_address(self):
        self.client.post(
            reverse("travel:newsletter"),
            {"email": "wait@example.com", "utm_source": "newsletter-swap", "utm_campaign": "dec"},
        )
        listed = NewsletterSubscriber.objects.get()
        self.assertEqual((listed.source, listed.campaign), ("newsletter-swap", "dec"))
        self.signup("wait@example.com")
        self.assertEqual(
            get_user_model().objects.get(username="newbie").profile.source, "newsletter-swap"
        )

    def test_the_funnel_counts_each_step_by_source(self):
        for user, source in ((self.jody, "instagram"), (self.lian, "instagram"), (self.sam, "")):
            user.profile.source = source
            user.profile.save()
        follow(self.lian, self.jody)
        Subscription.objects.create(user=self.jody, status="active", paddle_subscription_id="s1")
        rows = {r["source"]: r for r in campaign.funnel()}
        self.assertEqual(
            rows["instagram"],
            {
                "source": "instagram",
                "campaign": "",
                "signups": 2,
                "started": 1,
                "followed": 1,
                "paying": 1,
            },
        )
        self.assertEqual(rows["direct"]["signups"], 2)  # sam and the owner
        self.assertEqual(business.metrics()["funnel"][0]["signups"], 2)
        self.assertIn("instagram: 2 / 1 / 1 / 1", business.text(business.metrics()))


class DemandTests(Base):
    def setUp(self):
        super().setUp()
        self.tokyo = make_place("Tokyo", 35.68, 139.69, "JP")
        self.others = [make_user(f"t{i}") for i in range(5)]
        for user in self.others[:4]:  # with jody: five heading to Portugal
            make_stay(user.person, self.lisbon, self.day(12), self.day(15))
        make_stay(self.others[0].person, self.tokyo, self.day(40), self.day(50))

    def test_small_groups_are_left_out(self):
        d = insights.demand()
        self.assertEqual([c["name"] for c in d["countries"]], ["Portugal"])
        self.assertEqual((d["countries"][0]["travellers"], d["hidden_countries"]), (5, 1))
        self.assertEqual(d["travellers"], 5)
        self.assertEqual([c["city"] for c in d["cities"]], ["Lisbon"])
        self.assertNotIn("Japan", str(d))
        # A contact's stay (no account) and a past stay count for nothing.
        self.assertEqual(insights.demand(least=6)["countries"], [])

    def test_months_below_the_minimum_are_blank(self):
        d = insights.demand()
        shown = [n for n in d["countries"][0]["months"].values() if n is not None]
        self.assertIn(shown, ([5], []))  # one month of five, unless the stays straddle two
        rows = insights.csv_rows(d)
        self.assertEqual(rows[0][0], "country")
        self.assertEqual(rows[1][:2], ["Portugal", 5])

    def test_change_against_four_weeks_ago(self):
        DemandWeek.objects.create(
            week=self.today - timedelta(days=28), figures={"countries": {"PT": 3}}
        )
        self.assertEqual(insights.demand()["countries"][0]["change"], 2)
        insights.keep()
        self.assertEqual(
            DemandWeek.objects.order_by("-week").first().figures["countries"], {"PT": 5}
        )

    def test_only_for_people_who_run_the_site(self):
        self.client.force_login(self.jody)
        self.assertEqual(self.client.get(reverse("travel:demand")).status_code, 404)
        self.client.force_login(self.boss)
        self.assertEqual(pages.props(self.client, reverse("travel:demand"))["least"], 5)
        response = self.client.get(reverse("travel:demand") + "?format=csv")
        self.assertIn("Portugal,5", response.content.decode())
