"""Recent changes on the profile: a page at a time, so a deleted stay can
still be put back after a lot of packing."""

from django.test import TestCase
from django.urls import reverse

from travel import packing, services
from travel.models import Change, Stay
from travel.views import CHANGES_SHOWN

from . import pages
from .factories import make_stay, make_user


class RecentChangesTests(TestCase):
    def setUp(self):
        self.ana = make_user("ana")
        self.client.force_login(self.ana)
        self.url = reverse("travel:profile")

    def busy(self):
        """A stay deleted, then thirty things taken off a packing list."""
        stay = make_stay(self.ana.person)
        services.delete(self.ana, stay)
        made = packing.create(self.ana, name="Beach")
        packing.add(self.ana, made.code, [{"name": f"Thing {n}"} for n in range(30)])
        for row in packing.full(self.ana, made.code)["rows"]:
            packing.remove(self.ana, made.code, [row["id"]])

    def test_a_stay_deleted_before_many_packing_items_can_be_put_back(self):
        self.busy()
        seen, url, pages_seen = [], self.url, 0
        while url:
            props = pages.props(self.client, url)
            self.assertLessEqual(len(props["changes"]), CHANGES_SHOWN)
            seen += props["changes"]
            url, pages_seen = (props["changes_pager"] or {}).get("next"), pages_seen + 1
        self.assertGreater(pages_seen, 1)
        mine = Change.objects.filter(user=self.ana).values_list("pk", flat=True)
        self.assertEqual([c["id"] for c in seen], list(mine))
        change = Change.objects.get(user=self.ana, kind="stay", action="delete")
        [row] = [c for c in seen if c["id"] == change.pk]
        self.client.post(row["undo"])
        self.assertEqual(Stay.objects.filter(person=self.ana.person).count(), 1)

    def test_everyone_sees_only_their_own(self):
        self.busy()
        self.client.force_login(make_user("bo"))
        for asked in ("", "?changes=2", "?changes=x"):
            props = pages.props(self.client, self.url + asked)
            self.assertEqual((props["changes"], props["changes_pager"]), ([], None))
