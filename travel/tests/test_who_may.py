"""Checks on who may do what that nothing else would notice missing. Each test
here was seen to fail with its check taken out."""

from travel import costs, group, sharing
from travel.models import Audience, Booking, ShareOverride, Stay
from travel.models_group import TripMember, TripMessage

from .factories import follow, make_booking, make_group_trip, make_stay, make_stop
from .test_costs import Base as CostBase
from .test_group import Base


class PlansTests(Base):
    def test_only_the_owner_of_a_plan_sets_who_sees_it(self):
        stay = make_stay(self.maya.person, self.marrakesh)
        theirs = Audience.objects.create(owner=self.ines, name="Family")
        theirs.members.add(follow(self.sam, self.ines))
        said = {f"group_{theirs.pk}": "full"}
        self.assertFalse(sharing.save_levels(self.ines, stay, said))
        self.assertFalse(sharing.save_levels(self.ines, self.trip, said))
        self.assertFalse(ShareOverride.objects.exists())
        self.assertTrue(
            sharing.save_levels(self.ines, make_stay(self.ines.person, self.marrakesh), said)
        )


class SharedCostTests(CostBase):
    def test_who_may_no_longer_add_can_no_longer_change_their_own(self):
        cost = self.add(user=self.ines)
        self.assertTrue(costs.can_change(self.ines, cost))
        for change in ({"role": "viewer"}, {"role": "member", "status": "left"}):
            TripMember.objects.filter(pk=self.m["ines"].pk).update(**change)
            cost = type(cost).objects.get(pk=cost.pk)
            self.assertFalse(costs.can_change(self.ines, cost), change)
            with self.assertRaises(group.Denied):
                costs.delete_cost(self.ines, cost)


class GroupTripTests(Base):
    def test_the_trip_goes_only_to_someone_who_joined(self):
        for user in (self.ivan, self.lena):  # invited, and left
            with self.assertRaises(group.GroupError):
                group.hand_over(self.maya, self.fresh(), self.member(user))
            self.assertEqual(self.fresh().owner, self.maya)

    def test_only_ones_own_stay_is_linked_to_a_stop(self):
        stop = make_stop(self.trip, self.marrakesh)
        theirs = make_stay(self.ines.person, self.marrakesh)
        with self.assertRaises(group.Denied):
            group.link_stay(self.maya, stop, theirs)
        self.assertIsNone(Stay.objects.get(pk=theirs.pk).trip_stop)

    def test_a_reply_belongs_to_a_message_on_the_same_trip(self):
        other = make_group_trip(self.sam, members=[self.maya])
        there = group.post(self.sam, other, "Only for this trip")
        with self.assertRaises(group.GroupError):
            group.post(self.maya, self.fresh(), "Yes", there)
        self.assertFalse(TripMessage.objects.filter(parent=there).exists())

    def shared(self, owner) -> Booking:
        booking = make_booking(owner, self.trip, shared_with_group=True)
        booking.travellers.set([self.member(self.ines)])
        return booking

    def test_a_booking_taken_off_the_group_trip_stops_being_shared(self):
        booking = self.shared(self.tomas)
        booking.trip = None
        booking.save()
        group.clean_booking_sharing(booking)
        self.assertFalse(Booking.objects.get(pk=booking.pk).shared_with_group)
        self.assertFalse(booking.travellers.exists())

    def test_a_booking_leaves_a_trip_its_owner_is_not_on(self):
        booking = make_booking(self.sam, self.trip)
        group.clean_booking_sharing(booking)
        self.assertIsNone(Booking.objects.get(pk=booking.pk).trip)
        # On the owner's own trip it stays, shared with a group or not.
        mine = make_booking(self.maya, self.trip)
        group.clean_booking_sharing(mine)
        self.assertEqual(Booking.objects.get(pk=mine.pk).trip, self.trip)
