from freedom import worth
from travel.tests import pages

from .base import Base


class AccountTests(Base):
    def names(self, **which):
        return [h.name for h in worth.holdings(self.robin, **which)]

    def test_add_change_order_close_and_remove(self):
        for name in ("One", "Two", "Three"):
            self.client.post("/worth/account/", {"name": name, "currency": "EUR", "counts": "on"})
        two = worth.holdings(self.robin)[1]
        self.client.post("/worth/account/", {"do": "up", "code": two.code})
        self.assertEqual(self.names(), ["Two", "One", "Three"])
        self.client.post("/worth/account/", {"do": "down", "code": two.code})
        self.client.post("/worth/account/", {"do": "down", "code": two.code})
        self.client.post("/worth/account/", {"do": "down", "code": two.code})
        self.assertEqual(self.names(), ["One", "Three", "Two"])
        self.client.post(
            "/worth/account/",
            {"code": two.code, "name": "Second", "currency": "CHF", "kind": "locked"},
        )
        row = pages.props(self.client, "/worth/")["holdings"][2]
        self.assertEqual(
            (row["name"], row["currency"], row["kind"], row["counts"]),
            ("Second", "CHF", "locked", False),
        )
        self.client.post("/worth/account/", {"do": "close", "code": two.code})
        self.assertEqual(self.names(closed=False), ["One", "Three"])
        self.client.post("/worth/account/", {"do": "remove", "code": two.code})
        self.assertEqual(self.names(), ["One", "Three"])

    def test_what_is_refused(self):
        worth.save(self.robin, name="One")
        for given in (
            {"name": " "},
            {"name": "one"},
            {"name": "Two", "currency": "XXQ"},
            {"name": "Two", "kind": "gold"},
            {"name": "Two", "locked_until": "soon"},
        ):
            with self.subTest(given), self.assertRaises(worth.WorthError):
                worth.save(self.robin, **given)
        self.assertEqual(self.names(), ["One"])

    def test_the_tools_do_the_same(self):
        dry = self.data(self.robin, "save_net_worth_account", name="Pension", dry_run=True)
        self.assertNotIn("code", dry["account"])
        self.assertEqual(self.names(), [])
        kept = self.data(
            self.robin, "save_net_worth_account", name="Pension", kind="locked", currency="chf"
        )["account"]
        self.assertFalse(kept["counts_towards_goal"])
        changed = self.data(
            self.robin, "save_net_worth_account", code=kept["code"], counts_towards_goal=True
        )["account"]
        self.assertEqual((changed["name"], changed["currency"]), ("Pension", "CHF"))
        self.assertTrue(changed["counts_towards_goal"])
        self.assertEqual(self.data(self.robin, "get_net_worth")["accounts"], [changed])
