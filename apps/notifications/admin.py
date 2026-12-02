from django.contrib import admin

from .models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("created_at", "user", "channel", "kind", "language", "title", "status")
    list_filter = ("channel", "kind", "language")
