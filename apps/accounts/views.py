"""Separate donor and hospital-staff sign-in, sign-out, and role-based home redirect."""
from __future__ import annotations

from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from .forms import DonorAuthenticationForm, StaffAuthenticationForm

# URL prefixes that belong to the hospital side of the product.
STAFF_PREFIXES = ("/hospital", "/requests", "/insights", "/admin")


def portal_for_path(path: str) -> str:
    return "staff" if path.startswith(STAFF_PREFIXES) else "donor"


class PortalLoginView(auth_views.LoginView):
    """Shared sign-in behaviour. Already-signed-in users may sign in again to switch accounts."""

    template_name = "accounts/login.html"
    redirect_authenticated_user = False
    portal = "donor"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["portal"] = self.portal
        user = self.request.user
        if user.is_authenticated:
            ctx["signed_in_as"] = user.get_username()
            ctx["signed_in_role"] = "hospital staff" if (user.is_staff_member or user.is_superuser) else "donor"
        return ctx

    def get_success_url(self) -> str:
        url = self.get_redirect_url()
        # Only honour ?next= if it belongs to this portal; otherwise go to the portal's home.
        if url and portal_for_path(url) == self.portal:
            return url
        return reverse("hospitals:console") if self.portal == "staff" else reverse("donors:inbox")


class DonorLoginView(PortalLoginView):
    portal = "donor"
    authentication_form = DonorAuthenticationForm


class StaffLoginView(PortalLoginView):
    portal = "staff"
    authentication_form = StaffAuthenticationForm


def login_router(request: HttpRequest) -> HttpResponse:
    """/accounts/login/: send ?next= to the right portal, else let the user choose."""
    nxt = request.GET.get("next", "")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        name = "accounts:login_staff" if portal_for_path(nxt) == "staff" else "accounts:login_donor"
        return redirect(f"{reverse(name)}?next={nxt}")
    return render(request, "accounts/login_choose.html")


@login_required
def home(request: HttpRequest) -> HttpResponse:
    """Send each role to its main screen."""
    if request.user.is_staff_member or request.user.is_superuser:
        return redirect("hospitals:console")
    if hasattr(request.user, "donor"):
        return redirect("donors:inbox")
    return redirect("donors:register")


def csrf_failure(request: HttpRequest, reason: str = "") -> HttpResponse:
    """Friendly handling of stale forms (settings.CSRF_FAILURE_VIEW).

    The usual cause is harmless: the user signed in or out in another tab,
    which rotates the security token, and then submitted a form that was
    already open. Sign-in pages are simply reloaded with a fresh token; other
    forms get a page with a reload button. The protection itself is unchanged.
    """
    from django.contrib import messages

    login_paths = {reverse("accounts:login_donor"), reverse("accounts:login_staff")}
    if request.path in login_paths:
        messages.error(request, "This page had expired because you signed in or out in another tab. Please sign in again.")
        nxt = request.POST.get("next", "")
        target = request.path + (f"?next={nxt}" if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}) else "")
        return redirect(target)
    back = request.META.get("HTTP_REFERER", "")
    if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}):
        back = "/"
    return render(request, "403_csrf.html", {"back": back}, status=403)
