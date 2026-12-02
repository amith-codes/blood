from django.contrib import admin

from .models import Deferral, Donor


class DeferralInline(admin.TabularInline):
    model = Deferral
    extra = 0


@admin.register(Donor)
class DonorAdmin(admin.ModelAdmin):
    list_display = ("anon_code", "blood_group", "rh", "is_bombay_phenotype", "area_name", "response_rate", "is_active", "consent_given")
    list_filter = ("blood_group", "rh", "is_bombay_phenotype", "is_active", "preferred_language", "preferred_channel")
    search_fields = ("anon_code", "area_name")
    inlines = [DeferralInline]
