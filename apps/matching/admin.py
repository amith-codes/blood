from django.contrib import admin

from .models import DonorMatch, PagingWave, ScreeningRecord


@admin.register(PagingWave)
class PagingWaveAdmin(admin.ModelAdmin):
    list_display = ("request", "wave_number", "sent_at", "donor_count", "predicted_units", "radius_km")


@admin.register(DonorMatch)
class DonorMatchAdmin(admin.ModelAdmin):
    list_display = ("request", "donor", "status", "match_score", "show_up_probability", "eta_minutes", "channel")
    list_filter = ("status", "channel")


@admin.register(ScreeningRecord)
class ScreeningRecordAdmin(admin.ModelAdmin):
    list_display = ("match", "outcome", "verified_by_staff", "timestamp")
