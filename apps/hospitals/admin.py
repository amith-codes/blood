from django.contrib import admin

from .models import Hospital


@admin.register(Hospital)
class HospitalAdmin(admin.ModelAdmin):
    list_display = ("name", "area_name", "registration_id", "is_verified")
    list_filter = ("is_verified",)
