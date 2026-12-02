from django.contrib import admin

from .models import BloodRequest, EventLog


@admin.register(BloodRequest)
class BloodRequestAdmin(admin.ModelAdmin):
    list_display = ("id", "hospital", "blood_group_needed", "component", "units_needed", "urgency", "status", "is_simulation", "created_at")
    list_filter = ("status", "urgency", "component", "is_simulation")


@admin.register(EventLog)
class EventLogAdmin(admin.ModelAdmin):
    list_display = ("timestamp", "request", "type", "message")
    list_filter = ("type",)
