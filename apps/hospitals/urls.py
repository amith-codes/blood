from django.urls import path

from . import views

app_name = "hospitals"
urlpatterns = [
    path("", views.console, name="console"),
    path("r/<int:pk>/", views.console, name="console_request"),
    path("r/<int:pk>/live/", views.console_live, name="console_live"),
    path("r/<int:pk>/map.json", views.map_data, name="map_data"),
    path("r/<int:pk>/demo/", views.demo_mode, name="demo"),
    path("r/<int:pk>/demo/live/", views.demo_live, name="demo_live"),
    path("r/<int:pk>/widen/", views.widen, name="widen"),
    path("r/<int:pk>/close/", views.close, name="close"),
    path("r/<int:pk>/speed/", views.sim_speed, name="sim_speed"),
    path("simulate/", views.simulate, name="simulate"),
    path("scan/", views.scan, name="scan"),
    path("scan/lookup/", views.scan_lookup, name="scan_lookup"),
    path("scan/<str:token>/screen/", views.record_screening, name="record_screening"),
]
