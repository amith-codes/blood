"""Role guards for views.

Anonymous users, and users signed in with the wrong kind of account, are
sent to the matching sign-in page (with ?next=) instead of a bare 403.
"""
from __future__ import annotations

from functools import wraps
from urllib.parse import quote

from django.contrib import messages
from django.shortcuts import redirect
from django.urls import reverse


def _to_login(request, url_name: str, message: str | None = None):
    if message:
        messages.error(request, message)
    return redirect(f"{reverse(url_name)}?next={quote(request.get_full_path())}")


def staff_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        user = request.user
        if not user.is_authenticated:
            return _to_login(request, "accounts:login_staff")
        if not (user.is_staff_member or user.is_superuser):
            return _to_login(request, "accounts:login_staff",
                             f"You're signed in as donor “{user.get_username()}”. Sign in with a hospital staff account to continue.")
        return view(request, *args, **kwargs)

    return wrapper


def donor_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        user = request.user
        if not user.is_authenticated:
            return _to_login(request, "accounts:login_donor")
        if not hasattr(user, "donor"):
            return _to_login(request, "accounts:login_donor",
                             f"You're signed in as staff “{user.get_username()}”. Sign in with a donor account to continue.")
        return view(request, *args, **kwargs)

    return wrapper
