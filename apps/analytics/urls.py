from django.urls import path

from . import views

app_name = "analytics"
urlpatterns = [
    path("analytics/", views.analytics, name="analytics"),
    path("forecast/", views.forecast, name="forecast"),
    path("forecast/pre-alert/", views.pre_alert, name="pre_alert"),
]
