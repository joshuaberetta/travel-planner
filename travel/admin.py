from django.contrib import admin

from .models import Event, Follow, GeocodeCache, Invite, Overlap, Person, Place, Profile, Stay


@admin.register(Place)
class PlaceAdmin(admin.ModelAdmin):
    list_display = ["name", "city", "country", "lat", "lng", "source"]
    search_fields = ["name", "city", "country"]
    list_filter = ["country", "source"]


@admin.register(Person)
class PersonAdmin(admin.ModelAdmin):
    list_display = ["name", "user", "owner", "colour"]
    search_fields = ["name"]


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ["user", "home_base"]


@admin.register(Follow)
class FollowAdmin(admin.ModelAdmin):
    list_display = ["follower", "followed", "status", "level", "created"]
    list_filter = ["status", "level"]


class EventInline(admin.TabularInline):
    model = Event
    extra = 0
    fields = ["title", "start_date", "end_date", "category", "link"]


@admin.register(Stay)
class StayAdmin(admin.ModelAdmin):
    list_display = ["person", "label", "place", "start_date", "end_date", "category", "status"]
    list_filter = ["person", "category", "status", "visibility"]
    search_fields = ["title", "place__name", "notes"]
    date_hierarchy = "start_date"
    autocomplete_fields = ["place", "companions"]
    inlines = [EventInline]

    def save_formset(self, request, form, formset, change):
        for obj in formset.save(commit=False):
            obj.person = form.instance.person
            obj.save()
        formset.save_m2m()
        for obj in formset.deleted_objects:
            obj.delete()


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ["title", "person", "start_date", "end_date", "category", "stay"]
    list_filter = ["person", "category"]
    autocomplete_fields = ["place"]


@admin.register(GeocodeCache)
class GeocodeCacheAdmin(admin.ModelAdmin):
    list_display = ["query", "created"]
    search_fields = ["query"]


@admin.register(Invite)
class InviteAdmin(admin.ModelAdmin):
    list_display = ["email", "inviter", "created", "accepted_at", "accepted_by"]
    search_fields = ["email", "inviter__username"]
    readonly_fields = ["token_hash", "created", "accepted_at", "accepted_by"]


@admin.register(Overlap)
class OverlapAdmin(admin.ModelAdmin):
    list_display = ["viewer", "my_stay", "their_stay", "kind", "start_date", "end_date"]
    list_filter = ["kind", "possible"]
    raw_id_fields = ["my_stay", "their_stay"]
