from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


@admin.register(User)
class BBUserAdmin(UserAdmin):
    list_display = ("username", "email", "role", "hospital", "is_staff")
    list_filter = ("role", "is_staff")
    fieldsets = UserAdmin.fieldsets + (("BloodBridge", {"fields": ("role", "phone", "hospital")}),)
