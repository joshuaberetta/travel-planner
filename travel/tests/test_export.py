"""The account export: everything of the person's, no secrets, and nothing
another person wrote privately. A new kind of record can't be forgotten."""

import json
from datetime import date

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import account_data
from travel.models import AgentAllowance, Follow, Invite, Person
from travel.models_assistant import AssistantChat, AssistantTurn
from travel.models_board import Board, Card, CardComment, Offer
from travel.models_bucket import Adventure
from travel.models_guides import GuideRequest
from travel.models_push import PushSubscription
from travel.models_social import PlaceList, Tip
from travel.models_whatson import (
    AffiliateClick,
    Happening,
    HappeningGoing,
    OnboardingEmail,
    Provider,
)

from .test_wall import person

SECRET = "sekret-"


class NothingForgottenTests(TestCase):
    def test_every_model_that_names_an_account_is_placed(self):
        User = get_user_model()
        named = {
            m.__name__
            for m in apps.get_app_config("travel").get_models()
            if any(
                f.related_model is User
                for f in [*m._meta.concrete_fields, *m._meta.many_to_many]
                if f.is_relation
            )
        }
        placed, left_out = set(account_data.EXPORTED), set(account_data.NOT_EXPORTED)
        missing = named - placed - left_out
        self.assertFalse(
            missing,
            f"{', '.join(sorted(missing))} points at an account. In travel/account_data.py, add "
            "the person's own rows to export() and the model to EXPORTED, with the name it has in "
            "the file; or put it on NOT_EXPORTED with the reason. Never export a token, a hash "
            "of one, a key, a push address, or what someone else wrote privately.",
        )
        self.assertFalse(placed & left_out, "in both EXPORTED and NOT_EXPORTED")
        self.assertFalse((placed | left_out) - named, "no longer points at an account")
        self.assertTrue(all(account_data.NOT_EXPORTED.values()), "each needs its reason")

    def test_each_is_where_the_list_says(self):
        data = account_data.export(person("sam"))
        for model, key in account_data.EXPORTED.items():
            self.assertIn(key, data, model)


class ExportTests(TestCase):
    def setUp(self):
        self.sam, self.jody = person("sam"), person("jody")

    def file(self, user) -> dict:
        self.client.force_login(user)
        response = self.client.post(reverse("travel:account_export"))
        self.assertEqual(response.status_code, 200)
        return json.loads(response.content)

    def test_boards_and_whose_words_they_are(self):
        board = Board.objects.create(
            owner=self.sam, name="Autumn rail", guest_name="Desk", token_hash=SECRET + "board"
        )
        card = Card.objects.create(
            board=board, title="A room", waiting_on="guest", author="owner", via="app"
        )
        Offer.objects.create(
            card=card, vendor="Hotel Example", price=90, currency="EUR",
            asked_on=date(2026, 12, 1), author="guest", via="link",
        )  # fmt: skip
        CardComment.objects.create(card=card, text="They called back", author="guest", via="link")
        CardComment.objects.create(card=card, text="Take it", author="owner", via="app")
        [mine] = self.file(self.sam)["handoff_boards"]
        self.assertEqual((mine["name"], mine["outside_party"]), ("Autumn rail", "Desk"))
        [card] = mine["cards"]
        self.assertFalse(card["outside_party"])
        self.assertEqual(card["offers"][0]["vendor"], "Hotel Example")
        self.assertTrue(card["offers"][0]["outside_party"])
        self.assertEqual(
            [(c["text"], c["outside_party"]) for c in card["comments"]],
            [("They called back", True), ("Take it", False)],
        )
        self.assertEqual(self.file(self.jody)["handoff_boards"], [])

    def test_conversations_with_the_assistant(self):
        chat = AssistantChat.objects.create(user=self.sam, title="Trains")
        AssistantTurn.objects.create(
            chat=chat, asked="Which train?", reply="The early one", status="done",
            context=[{"kind": "trip", "id": 1, "label": "Autumn rail"}],
        )  # fmt: skip
        chat.turns.create(asked="Taken back", status="done", hidden=True)
        old = AssistantChat.objects.create(user=self.sam, closed=True)
        old.turns.create(asked="Cleared", status="done")
        turns = self.file(self.sam)["assistant_conversations"]
        self.assertEqual((turns[0]["asked"], turns[0]["answer"]), ("Which train?", "The early one"))
        self.assertEqual(turns[0]["attached"], ["Autumn rail"])
        # Of what they deleted, only that it was there.
        self.assertEqual([t["deleted"] for t in turns], [False, True, True])
        self.assertEqual(set(turns[1]), {"at", "deleted"})
        self.assertEqual(self.file(self.jody)["assistant_conversations"], [])

    def test_events_put_up_and_joined(self):
        def event(title, by):
            return Happening.objects.create(
                title=title, city="Porto", country="PT", lat=41.1, lng=-8.6, by="person",
                starts=date(2027, 1, 9), ends=date(2027, 1, 9), added_by=by,
            )  # fmt: skip

        event("Morning run", self.sam)
        theirs = event("Board games", self.jody)
        kit = person("kit")
        for user in (self.sam, kit):
            HappeningGoing.objects.create(happening=theirs, user=user)
        data = self.file(self.sam)
        self.assertEqual([e["title"] for e in data["events_added"]], ["Morning run"])
        self.assertEqual([e["title"] for e in data["events_joining"]], ["Board games"])
        self.assertNotIn("kit", json.dumps(data))
        self.assertNotIn("jody", json.dumps(data))

    def test_starred_lists(self):
        tip = Tip.objects.create(author=self.sam, country="PT", city="Porto", title="The bakery")
        found = PlaceList.objects.create(owner=self.sam, name="Porto", token=SECRET + "list")
        found.places.add(tip)
        [mine] = self.file(self.sam)["starred_lists"]
        self.assertEqual((mine["name"], mine["shared_by_link"]), ("Porto", True))
        self.assertEqual(mine["places"], [{"name": "The bakery", "city": "Porto", "country": "PT"}])

    def test_the_small_records(self):
        GuideRequest.objects.create(user=self.sam, country="PT", city="Porto", season="winter")
        AffiliateClick.objects.create(user=self.sam, kind="lodging", partner="Example")
        OnboardingEmail.objects.create(user=self.sam, step="first")
        Provider.objects.create(user=self.sam, name="Example Walks")
        AgentAllowance.objects.create(user=self.sam, monthly_budget_usd=3, note="wrote in twice")
        data = self.file(self.sam)
        self.assertEqual(data["guides_asked_for"][0]["city"], "Porto")
        self.assertEqual(data["partner_links_opened"][0]["partner"], "Example")
        self.assertEqual(data["emails_for_new_accounts"][0]["which"], "first")
        self.assertEqual(data["organiser_account"]["name"], "Example Walks")
        self.assertEqual(data["research_allowance"]["monthly_budget_usd"], "3.00")
        self.assertNotIn("wrote in twice", json.dumps(data))

    def test_no_secrets(self):
        profile = self.sam.profile
        profile.follow_token, profile.calendar_key = SECRET + "follow", SECRET + "calendar"
        profile.save()
        Invite.objects.create(
            inviter=self.sam, email="new@example.com", token_hash=SECRET + "invite"
        )
        Board.objects.create(owner=self.sam, name="B", token_hash=SECRET + "board")
        PlaceList.objects.create(owner=self.sam, name="L", token=SECRET + "list")
        Adventure.objects.create(owner=self.sam, title="A", share_token=SECRET + "adventure")
        PushSubscription.objects.create(
            user=self.sam, endpoint=f"https://push.example.com/{SECRET}", device="Phone",
            p256dh=SECRET + "key", auth=SECRET + "auth",
        )  # fmt: skip
        data = self.file(self.sam)
        self.assertNotIn(SECRET, json.dumps(data))
        self.assertEqual(data["devices_with_notifications"][0]["device"], "Phone")
        self.assertEqual(data["invites_sent"][0]["to"], "new@example.com")

    def test_what_a_friend_keeps_about_the_person_stays_theirs(self):
        now = timezone.now()
        Follow.objects.create(
            follower=self.jody, followed=self.sam, status="approved", approved_at=now
        )
        Person.objects.create(
            owner=self.jody, name="Sam from the ferry", linked_user=self.sam, colour="#123456"
        )
        self.assertNotIn("ferry", json.dumps(self.file(self.sam)))
        self.assertIn("ferry", json.dumps(self.file(self.jody)))
