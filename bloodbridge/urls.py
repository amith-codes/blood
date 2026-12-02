from django.contrib import admin
from django.urls import include, path
from django.views.generic import TemplateView

urlpatterns = [
    path("", TemplateView.as_view(template_name="public/landing.html"), name="landing"),
    path("privacy/", TemplateView.as_view(template_name="public/privacy.html"), name="privacy"),
    path("hospitals/join/", TemplateView.as_view(template_name="public/hospital_join.html"), name="hospital_join"),
    path("accounts/", include("apps.accounts.urls")),
    path("donor/", include("apps.donors.urls")),
    path("hospital/", include("apps.hospitals.urls")),
    path("requests/", include("apps.requests.urls")),
    path("insights/", include("apps.analytics.urls")),
    path("admin/", admin.site.urls),
]

admin.site.site_header = "BloodBridge administration"
admin.site.site_title = "BloodBridge admin"
