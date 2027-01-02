"""The three labels on every connector tool, which decide when an assistant
asks before it acts, and proof that a tool labelled as reading only reads.

The lists below are the decision, one tool at a time: a new tool, or a tool
that starts doing more, has to be put in the right one here too.
"""

import base64
import re
from datetime import timedelta
from unittest import mock

from django.core import mail
from django.db import connection
from django.test import TestCase, override_settings
from django.utils import timezone

from travel import booking_files, claims, mcp, overlaps
from travel.models import Decision, Profile, Stay, Trip, TripMember

from .factories import make_booking, make_user
from .test_testset import Base as TestsetBase

READS = """
build_claim_packet check_plan get_booking_document
claim_missing compare_travel_history friends_now get_board
get_budget get_claim get_claim_document get_decision get_expense_receipt get_for_others
get_group_costs get_group_trip get_item get_my_details get_overview
get_place_guide get_pot get_season_notes get_settings get_shared_decision get_tips
get_travel_history get_travel_notes get_travelled_together get_trip list_boards
list_adventure_lists get_adventure_list
list_bookings list_bucket_list list_budgets list_changes list_claims list_decisions
list_drafts list_follows list_group_trips list_open_threads list_overlaps list_owed_to_me
list_packing_lists list_partners
list_people list_policies list_pots list_starred_places list_stay_limits list_test_accounts
list_trips list_work_expenses office_account office_demand office_figures office_proposals
office_reports office_team_signups office_waitlist office_partners
place_brief search suggest_places whats_on where_is who_do_i_know
who_is_along who_is_near
"""
CHANGES = """
add_booking add_event add_expense add_visited answer_adventure answer_group_invitation
answer_group_proposal answer_option_suggestion apply_claim_to_expenses ask_for_tips block_person
change_group_stop change_option_stops check_claim_document choose_option close_tip_request
close_todo confirm_draft convert_base_stays create_pot delete_adventure delete_claim
rename_adventure_tag
save_adventure_list save_list_idea vote_list_idea comment_on_list_idea invite_to_adventure_list
answer_list_invitation remove_from_adventure_list plan_list_idea
delete_claim_document delete_group_cost delete_group_message delete_item delete_trip
discard_draft invite_to_adventure join_group_stop join_meetup leave_group_trip
manage_group_member mark_work_expenses move_costs_to_pot plan_adventure plan_stay
post_group_message prefer_option record_loan_repayment remove_budget remove_expense_receipt
remove_booking_document
remove_follow remove_home_base remove_loan remove_named_budget remove_place_list remove_tip
remove_visited remove_whats_on reset_test_accounts save_adventure save_budget save_claim
save_decision save_expense_categories save_finding save_group_cost save_group_idea
save_group_task save_home_base save_loan save_named_budget save_person_notes
office_free_access office_test_ai office_set_lead_status
save_place_brief save_place_guide save_place_list save_policy save_pot_label save_priority
save_rating save_season_notes save_starred_place save_stay_limit save_tip save_trip
set_current_city set_decision_state set_event_kinds set_expense_kind set_follower_access
set_invited_feature set_pot_currency share_decision share_group_booking suggest_option
change_packing_items delete_packing_list save_packing_list
ask_partner answer_partner end_partner choose_edited_together keep_suggested_item
keep_one_stay save_own_note
undo_last_change update_contact update_item update_my_details update_option update_settings
"""
ADDS = """
add_claim_document add_contact add_expense_receipt add_booking_document
add_group_stop add_option add_whats_on
create_drafts get_receipt_upload_link get_test_sign_in_link list_todo log_claim_message
office_mark_done office_propose record_group_payment restore_group_cost save_adventures
start_group_trip tag_adventures link_adventure_places weigh_places
"""
CHANGES_OUTSIDE = """
add_board_card change_board_card choose_board_offer comment_on_board_card follow_someone
invite_to_group_trip replace_board_link research_adventure save_board_offer
save_travel_notes say_arrived set_board_state share_place_list
"""
ADDS_OUTSIDE = """
create_board
"""
# read_only, destructive, open_world
LABELS = {
    **dict.fromkeys(READS.split(), (True, False, False)),
    # Stores something new and does nothing else.
    **dict.fromkeys(ADDS.split(), (False, False, False)),
    **dict.fromkeys(ADDS_OUTSIDE.split(), (False, False, True)),
    # Can delete, overwrite, cancel, take access away, or send what can't be called back.
    **dict.fromkeys(CHANGES.split(), (False, True, False)),
    **dict.fromkeys(CHANGES_OUTSIDE.split(), (False, True, True)),
}
# Kept copies of things looked up elsewhere: nothing of the user's.
CACHES = ("travel_geocodecache", "travel_exchangerate")
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


class LabelTests(TestCase):
    def test_every_tool_has_the_labels_decided_for_it(self):
        self.assertEqual(
            {t.name: (t.read_only, t.destructive, t.open_world) for t in mcp.TOOLS.values()},
            LABELS,
        )

    def test_all_three_are_always_sent_as_true_or_false(self):
        for tool in mcp.TOOLS.values():
            hints = tool.describe()["annotations"]
            for key in ("readOnlyHint", "destructiveHint", "openWorldHint"):
                self.assertIsInstance(hints[key], bool, (tool.name, key))
            self.assertFalse(hints["readOnlyHint"] and hints["destructiveHint"], tool.name)

    def test_each_tool_has_to_say_whether_it_only_reads(self):
        with self.assertRaises(TypeError):
            mcp.Tool("x", "X", "", {}, "read", lambda *a: {})


class IntroductionTests(TestCase):
    """What an assistant is told when it connects."""

    def test_named_vagemo_and_short_enough_to_arrive_whole(self):
        user = make_user("jody")
        said = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"}, user, {"read"})
        said = said["result"]
        self.assertEqual((said["serverInfo"]["name"], said["serverInfo"]["title"]),
                         ("vagemo", "Vagemo"))  # fmt: skip
        self.assertLessEqual(len(said["instructions"]), 1800)
        # What must survive even a shorter cut comes first.
        self.assertLess(said["instructions"].index("Never book, apply or pay"), 250)

    def test_it_names_only_tools_that_exist(self):
        for name in re.findall(r"\b[a-z]+_[a-z_]+\b", mcp.INSTRUCTIONS):
            self.assertTrue(name in mcp.TOOLS or name in ("dry_run", "outside_party"), name)


class Writes:
    def __init__(self):
        self.seen = []

    def __call__(self, execute, sql, params, many, context):
        first = sql.lstrip().split(None, 1)[0].upper()
        if first in ("INSERT", "UPDATE", "DELETE") and not any(c in sql for c in CACHES):
            self.seen.append(sql[:120])
        return execute(sql, params, many, context)


@override_settings(AGENT_ENABLED=True)
class ReadsOnlyReadTests(TestsetBase):
    """Every tool labelled read-only, called with input that works."""

    def setUp(self):
        super().setUp()
        people = self.on()
        self.ana, self.bo = people["test-ana"], people["test-bo"]
        Profile.objects.filter(user=self.ana).update(claims_connector=True)
        self.today = timezone.localdate()

    def do(self, user, tool, /, **arguments):
        reply = mcp.handle(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": tool, "arguments": arguments}},
            user, {"read", "write", "budget", "office"},
        )  # fmt: skip
        result = reply.get("result") or {}
        self.assertTrue(result and not result.get("isError"), (tool, reply))
        return result["structuredContent"]

    def calls(self) -> dict:
        """Input for the tools that need some."""
        start, end = self.today.isoformat(), (self.today + timedelta(days=20)).isoformat()
        stay = Stay.objects.filter(person=self.ana.person).first()
        lisbon = {"place": "Lisbon", "country": "PT", "lat": 38.7, "lng": -9.1}
        trip = self.do(self.ana, "save_trip", title="A plain trip", stay_ids=[])["trip"]["id"]
        group = Trip.objects.get(title="Test trip to Porto").code
        pot = Trip.objects.get(title="Test flat share").code
        self.assertTrue(TripMember.objects.filter(trip__code=pot, user=self.ana).exists())
        expense = self.ana.expenses.first()
        self.do(
            self.ana, "add_expense_receipt", expense_id=expense.pk, filename="r.pdf",
            content_base64=base64.b64encode(PDF).decode(),
        )  # fmt: skip
        booking = make_booking(self.ana)
        booking_files.add(self.ana, booking, "t.pdf", PDF)
        decisions = []
        for user in (self.ana, self.bo):
            row = Decision.objects.create(
                owner=user, title="Where", start_date=self.today, end_date=self.today
                + timedelta(days=9),
            )  # fmt: skip
            option = row.options.create(title="South")
            option.stops.create(place=stay.place, nights=9)
            decisions.append(row.code)
        self.do(self.bo, "share_decision", decision=decisions[1], usernames=["test-ana"])
        claims.save_policy(self.ana, {"template": "general", "insurer": "Sample Cover"})
        claim = claims.save_claim(self.ana, {"title": "Ankle", "country": "PT"})
        visit = claims.add_visit(
            self.ana, claim, {"kind": "clinic", "provider": "Clinic A", "date": start}
        )
        self.assertIsNotNone(visit)
        stored = claims.add_file(self.ana, claim.items.first(), "r.pdf", PDF)
        board = self.do(self.ana, "create_board", name="Flat hunt")
        shared = self.do(self.ana, "save_adventure_list", name="Weekends")["list"]["id"]
        return {
            "get_adventure_list": {"list": shared},
            "search": {"query": "Lisbon"},
            "get_item": {"id": stay.pk, "kind": "stay"},
            "who_is_near": lisbon,
            "who_do_i_know": lisbon,
            "get_trip": {"id": trip},
            "get_place_guide": {"country": "PT", "city": "Lisbon", "season": "mar-may"},
            "place_brief": {"country": "PT", "city": "Lisbon"},
            "get_decision": {"decision": decisions[0]},
            "get_shared_decision": {"decision": decisions[1]},
            "get_group_trip": {"code": group},
            "compare_travel_history": {"username": "test-bo"},
            "get_group_costs": {"code": group},
            "get_pot": {"code": pot},
            "get_expense_receipt": {"receipt_id": expense.receipts.first().pk},
            "get_booking_document": {"document_id": booking.files.first().pk},
            "get_claim": {"claim": claim.code},
            "claim_missing": {"claim": claim.code},
            "get_claim_document": {"file_id": stored.code},
            "build_claim_packet": {"claim": claim.code},
            "suggest_places": {"start": start, "end": end},
            "who_is_along": {"stay_ids": [stay.pk]},
            "get_board": {"board": board["board"]["id"]},
            "whats_on": {**lisbon, "start": start, "end": end},
            "office_account": {"who": "robin"},
        }

    def test_none_of_them_stores_or_sends_anything(self):
        given = self.calls()
        mail.outbox.clear()
        for name in READS.split():
            user = self.owner if name.startswith("office_") or "test_acc" in name else self.ana
            writes = Writes()
            with (
                self.subTest(name),
                connection.execute_wrapper(writes),
                mock.patch("threading.Thread.start") as thread,
                mock.patch("travel.push._post") as push,
            ):
                self.do(user, name, **given.get(name, {}))
                self.assertEqual(writes.seen, [])
                self.assertEqual(mail.outbox, [])
                thread.assert_not_called()
                push.assert_not_called()

    def test_overlaps_read_the_same_whether_stored_or_only_worked_out(self):
        def seen(rows):
            names = ("my_stay_id", "their_stay_id", "kind", "start_date", "end_date",
                     "distance_km", "possible", "together", "changed")  # fmt: skip
            return sorted(tuple(getattr(o, n) for n in names) for o in rows)

        self.assertTrue(overlaps.current(self.ana))
        overlaps.sync(self.ana)
        stored = self.ana.overlaps.all()
        self.assertEqual(seen(overlaps.current(self.ana)), seen(stored))
