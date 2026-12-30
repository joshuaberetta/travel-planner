"""Beside another person's name a tool's answer says how to speak of them."""

import json

from travel import assistant, refer

from .factories import make_contact, make_stay, share
from .test_assistant import Base


class ReferTests(Base):
    def run_tool(self, name, **arguments):
        said, failed = assistant._run_tool(self.ann, name, arguments, "assistant")
        self.assertFalse(failed, said)
        return said

    def test_it_stands_beside_the_name_once(self):
        share(self.bob, self.ann, "full")
        bob = self.bob.person.name
        make_stay(self.bob.person, self.lisbon, visibility="friends")
        said = self.run_tool("list_people")
        self.assertEqual(said.count(f"{bob} or they"), 1)
        self.assertNotIn(f"{self.ann.person.name} or they", said)

    def test_people_only_and_only_those_one_deals_with(self):
        make_contact(self.ann, "Kit")
        rows = [
            {"person": {"id": 1, "name": "Kit"}},
            {"name": "Kit", "country": "PT"},  # a town of that name
            {"who": "Kit"},
            {"name": "Somebody Else"},
        ]
        marked = json.loads(refer.mark(self.ann, json.dumps({"rows": rows})))["rows"]
        self.assertEqual(marked[0]["person"][refer.FIELD], "Kit or they")
        self.assertEqual(marked[1:], rows[1:])
        self.assertEqual(refer.mark(self.ann, "not json"), "not json")
