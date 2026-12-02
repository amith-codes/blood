"""Role-specific sign-in forms."""
from __future__ import annotations

from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.urls import reverse
from django.utils.html import format_html


class RoleAuthenticationForm(AuthenticationForm):
    """AuthenticationForm that only admits accounts of the given portal's roles."""

    portal: str = "donor"  # "donor" or "staff"

    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "That username and password don't match. Check both and try again.",
    }

    def confirm_login_allowed(self, user) -> None:
        super().confirm_login_allowed(user)
        is_staff_account = user.is_staff_member or user.is_superuser
        if self.portal == "staff" and not is_staff_account:
            raise forms.ValidationError(
                format_html('This is a donor account. Use <a class="font-semibold underline" href="{}">donor sign-in</a> instead.', reverse("accounts:login_donor")),
                code="wrong_portal",
            )
        if self.portal == "donor" and is_staff_account:
            raise forms.ValidationError(
                format_html('This is a hospital staff account. Use <a class="font-semibold underline" href="{}">hospital sign-in</a> instead.', reverse("accounts:login_staff")),
                code="wrong_portal",
            )
        if self.portal == "donor" and not hasattr(user, "donor"):
            raise forms.ValidationError("This account has no donor profile yet.", code="no_profile")


class DonorAuthenticationForm(RoleAuthenticationForm):
    portal = "donor"


class StaffAuthenticationForm(RoleAuthenticationForm):
    portal = "staff"
