from django.urls import path

from . import views

app_name = "donors"
urlpatterns = [
    path("register/", views.register, name="register"),
    path("register/self-check/", views.self_check, name="self_check"),
    path("inbox/", views.inbox, name="inbox"),
    path("match/<int:pk>/respond/", views.respond, name="respond"),
    path("match/<int:pk>/pass/", views.donor_pass, name="pass"),
    path("match/<int:pk>/trip/", views.trip_update, name="trip_update"),
    path("match/<int:pk>/pass/live/", views.pass_live, name="pass_live"),
    path("match/<int:pk>/pass/map.json", views.pass_map, name="pass_map"),
    path("request/<int:request_pk>/volunteer/", views.volunteer, name="volunteer"),
    path("profile/", views.profile, name="profile"),
]
